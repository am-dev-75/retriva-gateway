# Copyright (C) 2026 Andrea Marson (am.dev.75@gmail.com)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Spec 041 — stubbed-LLM by-name campaign-history sequence.

The model resolves a synthetic company name through
``search_organizations`` and then reads the company-level history with
the returned canonical ``organization_id``.  No live LLM, CRM, or
database call is made.
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from retriva_gateway.agent import tools as tools_mod
from retriva_gateway.agent.loop import run_agent_loop
from retriva_gateway.agent.tools import (
    ToolContext,
    build_default_tool_registry,
)


def _llm_response(content="", tool_calls=None):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"choices": [{"message": message, "finish_reason": "stop"}]}


def _call(call_id, name, arguments):
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": name,
            "arguments": json.dumps(arguments),
        },
    }


@pytest.mark.asyncio
async def test_by_name_pattern_search_then_history(monkeypatch):
    upstream = []

    async def fake_crm(method, path, **kwargs):
        upstream.append((method, path, kwargs))
        if path.endswith("/organizations/search"):
            return {
                "query": "Demo Acme S.r.l.",
                "normalized_query": "demo acme s r l",
                "limit": 10,
                "count": 1,
                "truncated": False,
                "matches": [{
                    "organization_id": "org_demo_acme",
                    "canonical_legal_name": "Demo Acme S.r.l.",
                    "country_code": "IT",
                    "organization_status": "ACTIVE",
                    "matched_name": "Demo Acme S.r.l.",
                    "match_type": "LEGAL_NAME",
                    "match_quality": "EXACT",
                }],
            }
        if path.endswith(
                "/organizations/org_demo_acme/history"):
            return {
                "organization_id": "org_demo_acme",
                "campaigns": [{
                    "campaign_code": "2026-DEMO-IT",
                    "events": [{"event_type": "ADDRESS_CONFIRMED"}],
                }],
            }
        raise AssertionError(f"unexpected upstream path: {path}")

    monkeypatch.setattr(tools_mod, "_crm_request", fake_crm)
    responses = [
        _llm_response(tool_calls=[_call(
            "call_search", "search_organizations",
            {"name": "Demo Acme S.r.l."})]),
        _llm_response(tool_calls=[_call(
            "call_history", "get_company_campaign_history",
            {"organization_id": "org_demo_acme"})]),
        _llm_response(
            content="Demo Acme S.r.l. was included in 1 past campaign; "
                    "explicitly addressed in 1."),
    ]

    async def fake_chat(payload, stream=False):
        # One model turn per call: search, then history, then answer.
        index = len(llm_calls)
        llm_calls.append(payload)
        return responses[min(index, 2)]

    llm_calls = []
    with patch(
        "retriva_gateway.agent.loop.core_client.chat_completions",
        new=AsyncMock(side_effect=fake_chat),
    ):
        result = await run_agent_loop(
            user_message=(
                "L'azienda Demo Acme S.r.l. è già stata inclusa in una "
                "delle campagne passate?"),
            registry=build_default_tool_registry(),
            ctx=ToolContext(session_id="session-1", kb_id="default"),
            kb_ids=["default"],
            read_only_only=True,
        )

    assert result.stopped_reason == "final_answer"
    assert [c["tool"] for c in result.tool_calls_executed] == [
        "search_organizations", "get_company_campaign_history"]
    assert result.tool_calls_executed[0]["args"] == {
        "name": "Demo Acme S.r.l."}
    assert result.tool_calls_executed[1]["args"] == {
        "organization_id": "org_demo_acme"}
    assert all(c["ok"] for c in result.tool_calls_executed)
    assert upstream[0][1].endswith(
        "/api/v2/crm/campaigns/organizations/search")
    assert upstream[1][1].endswith(
        "/api/v2/crm/campaigns/organizations/org_demo_acme/history")


@pytest.mark.parametrize("flag", [False, True])
@pytest.mark.asyncio
async def test_spec049_loop_prompt_tools_and_projection(monkeypatch, flag):
    """Spec 049 §8: both flag states through the real loop.

    Flag off: the base prompt and no presence tools.  Flag on: the 16d-P
    variant, both new tools in the schema, and the model sees the
    bounded projection (never the raw CRM entries).
    """
    from retriva_gateway.agent import loop as loop_mod
    from retriva_gateway.config import settings
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", flag)

    async def fake_crm(method, path, **kwargs):
        assert path.endswith("/addressed-history/presence")
        return {
            "read_only": True,
            "counters": {"unique_entries": 1, "would_violate": 0,
                         "no_recorded_address_history": 1},
            "evidence_scope": {
                "evidence_class": "RELATIONAL_BUSINESS_STORE",
                "grace_policy": {"policy_source": "CRM_DEFAULT",
                                 "grace_days": 60}},
            "entries": [{"entry_index": 0, "input_label": "Delta Foods",
                         "grace_verdict": "NO_RECORDED_ADDRESS_HISTORY",
                         "matches": [], "possible_matches": [],
                         "applicable_caveats": [],
                         "raw_marker": "RAW_PAYLOAD_ONLY"}],
        }

    monkeypatch.setattr(tools_mod, "_crm_request", fake_crm)
    llm_calls = []
    responses = [
        _llm_response(tool_calls=[_call(
            "call_presence", "check_addressed_history_presence",
            {"entries": [{"name": "Delta Foods"}]})]),
        _llm_response(content="Nessuna violazione del grace period."),
    ]

    async def fake_chat(payload, stream=False):
        index = len(llm_calls)
        llm_calls.append(payload)
        return responses[min(index, 1)] if flag else _llm_response(
            content="ok")

    with patch(
        "retriva_gateway.agent.loop.core_client.chat_completions",
        new=AsyncMock(side_effect=fake_chat),
    ):
        result = await run_agent_loop(
            user_message="Delta Foods violerebbe il grace period?",
            registry=build_default_tool_registry(),
            ctx=ToolContext(session_id="session-1", kb_id="default"),
            kb_ids=["default"],
            read_only_only=True,
        )

    first = llm_calls[0]
    system = first["messages"][0]["content"]
    schema_names = {t["function"]["name"] for t in first.get("tools") or []}
    new = {"check_addressed_history_presence",
           "search_organization_directory"}
    if not flag:
        assert system == loop_mod.AGENT_SYSTEM_PROMPT
        assert not new & schema_names
        return
    assert system == loop_mod.AGENT_SYSTEM_PROMPT_PRESENCE
    assert new <= schema_names
    assert result.stopped_reason == "final_answer"
    tool_messages = [m for m in llm_calls[1]["messages"]
                     if m.get("role") == "tool"]
    assert tool_messages
    content = tool_messages[-1]["content"]
    assert "RAW_PAYLOAD_ONLY" not in content
    assert '"no_recorded_history"' in content
    assert '"chat_summary"' in content
