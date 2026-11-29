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

"""Spec 041 — gateway organization-name lookup tool (deterministic).

Synthetic names only; no live CRM or provider calls.
"""

from __future__ import annotations

import pytest

from retriva_gateway.agent import tools as tools_mod
from retriva_gateway.agent.tools import (
    ToolContext,
    ToolExecutionError,
    build_default_tool_registry,
)

CTX = ToolContext(session_id="session-1", kb_id="default")


def _tool():
    tool = build_default_tool_registry().get("search_organizations")
    assert tool is not None
    return tool


async def _call(monkeypatch, args, response):
    calls = []

    async def fake_crm(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return response

    monkeypatch.setattr(tools_mod, "_crm_request", fake_crm)
    result = await _tool().execute(args, CTX)
    return result, calls


@pytest.mark.asyncio
async def test_tool_forwards_trimmed_name_and_default_limit(monkeypatch):
    result, calls = await _call(
        monkeypatch, {"name": "  Demo Acme S.r.l.  "},
        {"matches": []})
    assert calls == [(
        "GET",
        "/api/v2/crm/campaigns/organizations/search",
        {"params": {"name": "Demo Acme S.r.l.", "limit": 10}},
    )]
    assert result["chat_summary"]
    assert "No canonical organization" in result["chat_summary"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("requested", "expected"), [
    (0, 1),
    (-5, 1),
    (999, 25),
    (7, 7),
])
async def test_tool_clamps_limit(monkeypatch, requested, expected):
    _result, calls = await _call(
        monkeypatch, {"name": "Demo Acme", "limit": requested},
        {"matches": []})
    assert calls[0][2]["params"]["limit"] == expected


@pytest.mark.asyncio
async def test_tool_rejects_empty_name(monkeypatch):
    async def fake_crm(*args, **kwargs):
        raise AssertionError("must not call upstream")

    monkeypatch.setattr(tools_mod, "_crm_request", fake_crm)
    with pytest.raises(ToolExecutionError) as exc:
        await _tool().execute({"name": "   "}, CTX)
    assert exc.value.code == "invalid_arguments"


@pytest.mark.asyncio
async def test_tool_rejects_non_integer_limit(monkeypatch):
    async def fake_crm(*args, **kwargs):
        raise AssertionError("must not call upstream")

    monkeypatch.setattr(tools_mod, "_crm_request", fake_crm)
    with pytest.raises(ToolExecutionError) as exc:
        await _tool().execute({"name": "Demo Acme", "limit": "many"}, CTX)
    assert exc.value.code == "invalid_arguments"


@pytest.mark.asyncio
async def test_tool_preserves_typed_upstream_error(monkeypatch):
    async def fake_crm(*args, **kwargs):
        raise ToolExecutionError(
            "CAMPAIGN_PERMISSION_DENIED",
            "the trusted principal is not authorized",
            http_status=403)

    monkeypatch.setattr(tools_mod, "_crm_request", fake_crm)
    with pytest.raises(ToolExecutionError) as exc:
        await _tool().execute({"name": "Demo Acme"}, CTX)
    assert exc.value.code == "CAMPAIGN_PERMISSION_DENIED"
    assert exc.value.http_status == 403


@pytest.mark.asyncio
async def test_tool_summary_for_one_and_many_matches(monkeypatch):
    one = {
        "matches": [{
            "organization_id": "org_demo",
            "canonical_legal_name": "Demo Acme S.r.l.",
            "country_code": "IT",
        }]}

    async def fake_one(method, path, **kwargs):
        return one

    monkeypatch.setattr(tools_mod, "_crm_request", fake_one)
    result = await _tool().execute({"name": "Demo Acme"}, CTX)
    assert "One canonical organization" in result["chat_summary"]
    assert "org_demo" in result["chat_summary"]

    many = {"matches": [
        {"organization_id": "org_1", "canonical_legal_name": "Demo One"},
        {"organization_id": "org_2", "canonical_legal_name": "Demo Two"},
    ]}

    async def fake_many(method, path, **kwargs):
        return many

    monkeypatch.setattr(tools_mod, "_crm_request", fake_many)
    result = await _tool().execute({"name": "Demo"}, CTX)
    assert "2 canonical organizations" in result["chat_summary"]
    assert "ask" in result["chat_summary"].lower()
    assert "never guess" in result["chat_summary"].lower()


def test_tool_is_campaign_card_and_prompted():
    from retriva_gateway.agent.loop import AGENT_SYSTEM_PROMPT
    from retriva_gateway.core.routing.cards import (
        derive_card_map,
        family_for_tool,
    )
    from retriva_gateway.core.routing.taxonomy import Topic

    registry = build_default_tool_registry()
    registered = registry.get("search_organizations")
    assert registered is not None
    assert registered.destructive is False
    assert registered.parameters["required"] == ["name"]
    assert set(registered.parameters["properties"]) == {"name", "limit"}
    assert "organization_id" in registered.description
    assert "never guess" in registered.description.lower()
    # The read-only admission filter keeps every destructive=False tool.
    read_only_names = {
        name for name in registry.names()
        if registry.get(name).destructive is False}
    assert "search_organizations" in read_only_names

    assert family_for_tool("search_organizations") is Topic.CAMPAIGN
    card = derive_card_map()["CAMPAIGN"]
    assert any(tool.name == "search_organizations" for tool in card.tools)
    lowered = " ".join(AGENT_SYSTEM_PROMPT.lower().split())
    assert "search_organizations" in lowered
    assert "never guess" in lowered



@pytest.mark.parametrize("flag", [False, True])
def test_search_organizations_description_both_flag_states(monkeypatch, flag):
    """Spec 049 §8.1: the near-miss pointer exists only with the flag."""
    from retriva_gateway.config import settings
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", flag)
    tool = build_default_tool_registry().get("search_organizations")
    pointer = "use search_organization_directory (fuzzy)"
    assert (pointer in tool.description) is flag
    assert tool.parameters["required"] == ["name"]
