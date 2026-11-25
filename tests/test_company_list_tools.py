"""Company-list attachment resolution: chat tool + prompt guidance.

Read-only target-list resolution (Spec 043): the model can now parse a
session-attached company list (CSV/XLSX/plain text) to canonical
organization IDs before running campaign eligibility.  Tests cover the
closed schema, trusted-attachment guards, the model-facing summary, the
prospective-campaign (unknown code) fallback and the prompt guidance.
No live services are contacted.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from retriva_gateway.agent.loop import AGENT_SYSTEM_PROMPT
from retriva_gateway.agent.tools import (
    ToolContext,
    ToolExecutionError,
    _cg_evaluate_eligibility,
    _tool_resolve_campaign_company_list_attachment,
    build_default_tool_registry,
)

TOOL_NAME = "resolve_campaign_company_list_attachment"


def _ctx(attachments=("att_list",)):
    return ToolContext(
        session_id="sess_list",
        kb_id="default",
        allowed_attachment_ids=list(attachments),
        correlation_id="corr_list",
    )


RESOLUTION = {
    "attachment": {"filename": "companies.csv",
                   "content_type": "text/csv"},
    "counters": {
        "rows_read": 5,
        "rows_skipped_blank": 0,
        "rows_truncated": 0,
        "unique_candidates": 3,
        "duplicate_rows": 2,
        "name_variants_merged": 0,
        "resolved_organizations": 2,
        "resolved_name_only": 1,
        "ambiguous_candidates": 0,
        "unresolved_candidates": 1,
    },
    "resolved": [
        {"organization_id": "org_1", "canonical_legal_name": "Alpha Srl",
         "match_methods": ["VAT_ID"], "score": 1.0,
         "review_required": False, "row_count": 2,
         "input_names": ["Alpha Srl"]},
        {"organization_id": "org_2", "canonical_legal_name": "Beta Srl",
         "match_methods": ["NAME_ONLY"], "score": 0.5,
         "review_required": True, "row_count": 1,
         "input_names": ["Beta Srl"]},
    ],
    "ambiguous": [],
    "unresolved": [
        {"input_name": "Gamma Srl", "reason": "no canonical organization "
         "matched the row's identity keys", "row_count": 1},
    ],
    "truncated": False,
    "row_limit": 5000,
    "read_only": True,
}


class TestRegistry:
    def test_tool_is_registered_read_only_with_closed_schema(self):
        registry = build_default_tool_registry()
        assert TOOL_NAME in registry.names()
        tool = registry.get(TOOL_NAME)
        assert tool is not None
        assert tool.destructive is False
        schema = tool.parameters
        assert schema["additionalProperties"] is False
        assert schema["required"] == ["attachment_id"]
        assert set(schema["properties"]) == {"attachment_id", "row_limit"}

    def test_existing_tools_untouched(self):
        registry = build_default_tool_registry()
        for name in ("search_organizations",
                     "evaluate_campaign_eligibility",
                     "import_campaign_company_history"):
            assert name in registry.names()


class TestAttachmentGuards:
    @pytest.mark.asyncio
    async def test_missing_attachment_is_rejected(self):
        with pytest.raises(ToolExecutionError) as exc:
            await _tool_resolve_campaign_company_list_attachment(
                {"attachment_id": "att_list"}, _ctx(attachments=()))
        assert exc.value.code == "missing_attachment"

    @pytest.mark.asyncio
    async def test_foreign_attachment_is_rejected_403(self):
        with pytest.raises(ToolExecutionError) as exc:
            await _tool_resolve_campaign_company_list_attachment(
                {"attachment_id": "att_foreign"}, _ctx())
        assert exc.value.code == "identifier_not_allowed"
        assert exc.value.http_status == 403


class TestHappyPath:
    @pytest.mark.asyncio
    async def test_calls_crm_resolver_and_returns_model_summary(self):
        request = AsyncMock(return_value=dict(RESOLUTION))
        with patch("retriva_gateway.agent.tools._crm_request", request):
            result = await _tool_resolve_campaign_company_list_attachment(
                {"attachment_id": "att_list", "row_limit": 100},
                _ctx())
        request.assert_awaited_once()
        args, kwargs = request.await_args
        assert args == (
            "POST", "/api/v2/crm/campaigns/resolve-company-list")
        assert kwargs["json"] == {
            "session_id": "sess_list",
            "attachment_id": "att_list",
            "row_limit": 100,
        }
        assert result["counters"]["duplicate_rows"] == 2
        summary = result["chat_summary"]
        assert "evaluate_campaign_eligibility" in summary
        assert "name only" in summary
        assert "unresolved" in summary
        assert "duplicate row" in summary
        assert "configuration-blocked" in summary
        assert "no violation" in summary


class TestProspectiveCampaign:
    @pytest.mark.asyncio
    async def test_unknown_campaign_is_retried_without_context(self):
        calls = []

        async def fake_call(method, path, *, body=None, params=None):
            calls.append(dict(body or {}))
            if len(calls) == 1:
                raise ToolExecutionError(
                    "CAMPAIGN_NOT_FOUND", "campaign not found",
                    http_status=404)
            return [{"organization_id": "org_1",
                     "state": "CONFIGURATION_BLOCKED"}]

        with patch("retriva_gateway.agent.tools._cg_call", fake_call):
            result = await _cg_evaluate_eligibility(
                {"organization_ids": ["org_1"],
                 "campaign": "2026-ZERO-EU"},
                ToolContext(session_id="s", kb_id="default"))
        assert len(calls) == 2
        assert calls[0]["campaign"] == "2026-ZERO-EU"
        assert "campaign" not in calls[1]
        assert result["campaign_not_found"] == "2026-ZERO-EU"
        assert "does not exist" in result["chat_summary"]
        assert "configuration-blocked" in result["chat_summary"]

    @pytest.mark.asyncio
    async def test_unknown_campaign_without_campaign_arg_is_not_retried(self):
        evaluate = AsyncMock(side_effect=ToolExecutionError(
            "CAMPAIGN_NOT_FOUND", "campaign not found", http_status=404))
        with patch("retriva_gateway.agent.tools._cg_call", evaluate):
            with pytest.raises(ToolExecutionError) as exc:
                await _cg_evaluate_eligibility(
                    {"organization_ids": ["org_1"]},
                    ToolContext(session_id="s", kb_id="default"))
        assert exc.value.code == "CAMPAIGN_NOT_FOUND"
        assert evaluate.await_count == 1


ZERO_RESOLUTION = {
    "attachment": {"filename": "addressed_companies.xlsx",
                   "content_type": "application/"
                                 "vnd.openxmlformats-officedocument."
                                 "spreadsheetml.sheet"},
    "counters": {
        "rows_read": 136,
        "rows_skipped_blank": 0,
        "rows_truncated": 0,
        "unique_candidates": 87,
        "duplicate_rows": 49,
        "name_variants_merged": 0,
        "resolved_organizations": 0,
        "resolved_name_only": 0,
        "ambiguous_candidates": 0,
        "unresolved_candidates": 87,
    },
    "resolved": [],
    "ambiguous": [],
    "unresolved": [
        {"input_name": "Example Srl",
         "reason": "no canonical organization matched the row's "
                   "identity keys",
         "row_count": 2},
    ],
    "truncated": False,
    "row_limit": 5000,
    "read_only": True,
}


class TestFullyUnresolvedOutcome:
    @pytest.mark.asyncio
    async def test_summary_forbids_absence_and_no_violation_inference(self):
        request = AsyncMock(return_value=dict(ZERO_RESOLUTION))
        with patch("retriva_gateway.agent.tools._crm_request", request):
            result = await _tool_resolve_campaign_company_list_attachment(
                {"attachment_id": "att_list"}, _ctx())
        summary = result["chat_summary"]
        assert "does NOT prove absence" in summary
        assert "never conclude that these companies were not " \
               "addressed" in summary
        assert "even after the companies are resolved or imported" in \
            summary
        assert "configuration-blocked" in summary
        assert "never report 'no violation'" in summary


def test_prompt_guidance_covers_attached_lists_and_fail_closed():
    prompt = " ".join(AGENT_SYSTEM_PROMPT.split())
    assert "resolve_campaign_company_list_attachment" in prompt
    assert "Attached company-list eligibility checks" in prompt
    assert "no active campaign grace policy is configured" in prompt
    assert 'never report "no violation"' in prompt
    assert "never ask the user to paste names" in prompt
    assert 'never "absent from the CRM"' in prompt
    assert "even after the companies are resolved or imported" in prompt
    assert "S.R.L." in prompt
