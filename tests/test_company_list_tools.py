# SPDX-License-Identifier: Apache-2.0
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
    _tool_stage_campaign_company_list_attachment,
    build_default_tool_registry,
)

TOOL_NAME = "resolve_campaign_company_list_attachment"
STAGING_TOOL_NAME = "stage_campaign_company_list_attachment"


@pytest.fixture(autouse=True)
def _presence_flag_off(monkeypatch):
    """Spec 049 D-14: the pinned strings in this module are the flag-off
    contract; set the flag explicitly so the pin cannot drift."""
    from retriva_gateway.config import settings
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", False)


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
         "row_count": 2,
         "verdict": {
             "code": "NO_RECORDED_MATCH",
             "policy_dependent": False,
             "canonical_eligibility": False,
             "statement": (
                 "No canonical organization matches this entry's "
                 "identity keys; therefore no recorded address history "
                 "can exist for this entry under those keys, and from "
                 "recorded data no grace-period violation is "
                 "attributable to this entry under any policy window."),
             "caveats": [
                 "Unmatched is NOT proven absence: aliasing, spelling, "
                 "legal-form variants (e.g. S.R.L. vs SRL) or different "
                 "identifiers can hide a real match.",
                 "This is NOT a canonical eligibility verdict.",
                 "If the entry actually corresponds to an existing "
                 "organization under a different identity that was "
                 "recently addressed, this verdict would not reflect "
                 "that.",
             ],
         }},
    ],
    "truncated": False,
    "row_limit": 5000,
    "read_only": True,
}


MIXED = {
    "attachment": {"filename": "mixed.csv",
                   "content_type": "text/csv"},
    "counters": {
        "rows_read": 3,
        "rows_skipped_blank": 0,
        "rows_truncated": 0,
        "unique_candidates": 3,
        "duplicate_rows": 0,
        "name_variants_merged": 0,
        "resolved_organizations": 1,
        "resolved_name_only": 0,
        "ambiguous_candidates": 1,
        "unresolved_candidates": 1,
        "no_recorded_match_candidates": 1,
    },
    "resolved": [
        {"organization_id": "org_1", "canonical_legal_name": "Alpha Srl",
         "match_methods": ["VAT_ID"], "score": 1.0,
         "review_required": False, "row_count": 1,
         "input_names": ["Alpha Srl"]},
    ],
    "ambiguous": [
        {"input_name": "Gamma Srl",
         "reason": "multiple canonical candidates",
         "row_count": 1,
         "candidates": [
             {"organization_id": "org_2",
              "canonical_legal_name": "Gamma Srl",
              "match_method": "NAME_ONLY", "score": 0.5,
              "strong_identifier_matched": False},
             {"organization_id": "org_3",
              "canonical_legal_name": "Gamma Srl",
              "match_method": "NAME_ONLY", "score": 0.5,
              "strong_identifier_matched": False},
         ]},
    ],
    "unresolved": [
        {"input_name": "Unknown Widgets Ltd",
         "reason": "no canonical organization matched",
         "row_count": 1,
         "verdict": {
             "code": "NO_RECORDED_MATCH",
             "policy_dependent": False,
             "canonical_eligibility": False,
             "statement": (
                 "No canonical organization matches this entry's "
                 "identity keys; therefore no recorded address history "
                 "can exist for this entry under those keys, and from "
                 "recorded data no grace-period violation is "
                 "attributable to this entry under any policy window."),
             "caveats": [
                 "Unmatched is NOT proven absence: aliasing, spelling, "
                 "legal-form variants (e.g. S.R.L. vs SRL) or different "
                 "identifiers can hide a real match.",
                 "This is NOT a canonical eligibility verdict.",
                 "If the entry actually corresponds to an existing "
                 "organization under a different identity that was "
                 "recently addressed, this verdict would not reflect "
                 "that.",
             ],
         }},
    ],
    "truncated": False,
    "row_limit": 5000,
    "read_only": True,
}


class TestFullyUnresolvedOutcome:
    @pytest.mark.asyncio
    async def test_summary_relays_the_policy_independent_verdict(self):
        request = AsyncMock(return_value=dict(ZERO_RESOLUTION))
        with patch("retriva_gateway.agent.tools._crm_request", request):
            result = await _tool_resolve_campaign_company_list_attachment(
                {"attachment_id": "att_list"}, _ctx())
        summary = result["chat_summary"]
        assert "NO_RECORDED_MATCH" in summary
        assert "policy-independent" in summary
        assert "no recorded address history" in summary
        assert "no grace-period violation is attributable" in summary
        assert "NOT proven absence" in summary
        assert "NOT a canonical eligibility verdict" in summary
        assert "would not reflect that" in summary
        assert "never call it proof of absence" in summary
        assert "never extend it to matched or ambiguous entries" in summary
        # The unmatched verdict must not become an absence claim.
        assert "absent from the CRM" not in summary


class TestMixedOutcomeSummary:
    @pytest.mark.asyncio
    async def test_matched_and_ambiguous_entries_keep_their_own_rules(self):
        request = AsyncMock(return_value=dict(MIXED))
        with patch("retriva_gateway.agent.tools._crm_request", request):
            result = await _tool_resolve_campaign_company_list_attachment(
                {"attachment_id": "att_list"}, _ctx())
        summary = result["chat_summary"]
        assert "canonical organization(s) resolved" in summary
        assert "ambiguous entry/entries" in summary
        assert "present the candidates; never guess" in summary
        assert "NO_RECORDED_MATCH" in summary
        assert "evaluate_campaign_eligibility" in summary
        assert "configuration-blocked" in summary
        assert "never report 'no violation' or 'eligible' for them" in \
            summary
        assert "never extend it to matched or ambiguous entries" in summary


STAGING = {
    "status": "ANALYZED",
    "import_batch_id": "ibth_stage_1",
    "profile": "GENERIC_ORGANIZATION_IMPORT_V1",
    "review_url": "/api/v2/crm/imports/batches/ibth_stage_1/review",
    "counters": {
        "rows_received": 3,
        "new_organizations_proposed": 2,
        "exact_matches": 1,
        "probable_or_ambiguous": 0,
    },
    "reused": False,
    "normalized_rows": 3,
    "duplicates_collapsed": 1,
}


class TestStageCompanyListTool:
    def test_tool_is_registered_read_only_with_closed_schema(self):
        registry = build_default_tool_registry()
        assert STAGING_TOOL_NAME in registry.names()
        tool = registry.get(STAGING_TOOL_NAME)
        assert tool.destructive is False
        schema = tool.parameters
        assert schema["additionalProperties"] is False
        assert schema["required"] == ["attachment_id"]
        assert set(schema["properties"]) == {"attachment_id", "row_limit"}

    @pytest.mark.asyncio
    async def test_missing_attachment_is_rejected(self):
        with pytest.raises(ToolExecutionError) as exc:
            await _tool_stage_campaign_company_list_attachment(
                {"attachment_id": "att_list"}, _ctx(attachments=()))
        assert exc.value.code == "missing_attachment"

    @pytest.mark.asyncio
    async def test_foreign_attachment_is_rejected_403(self):
        with pytest.raises(ToolExecutionError) as exc:
            await _tool_stage_campaign_company_list_attachment(
                {"attachment_id": "att_foreign"}, _ctx())
        assert exc.value.code == "identifier_not_allowed"
        assert exc.value.http_status == 403

    @pytest.mark.asyncio
    async def test_stages_without_committing(self):
        request = AsyncMock(return_value=dict(STAGING))
        with patch("retriva_gateway.agent.tools._crm_request", request):
            result = await _tool_stage_campaign_company_list_attachment(
                {"attachment_id": "att_list", "row_limit": 100}, _ctx())
        request.assert_awaited_once()
        args, kwargs = request.await_args
        assert args == (
            "POST", "/api/v2/crm/campaigns/stage-company-list")
        assert kwargs["json"] == {
            "session_id": "sess_list",
            "attachment_id": "att_list",
            "row_limit": 100,
        }
        summary = result["chat_summary"]
        assert "review page" in summary
        assert "NOT changed until a human reviews, approves and " \
               "commits" in summary
        assert "Never commit the import automatically" in summary
        assert "commit only after an explicit user request" in \
            summary.lower()
        # The handler only calls the staging route, never a commit route.
        assert "/commit" not in args[1]


def test_prompt_guidance_covers_attached_lists_and_fail_closed():
    prompt = " ".join(AGENT_SYSTEM_PROMPT.split())
    assert "resolve_campaign_company_list_attachment" in prompt
    assert "Attached company-list eligibility checks" in prompt
    assert "no active campaign grace policy is configured" in prompt
    assert "NO_RECORDED_MATCH" in prompt
    assert "policy-independent" in prompt
    assert "NOT proven absence" in prompt
    assert 'never report "no violation" or "eligible" for matched' in \
        prompt
    assert "absent from the CRM" in prompt
    assert "never ask the user to paste names" in prompt
    assert "S.R.L." in prompt
    assert "stage_campaign_company_list_attachment" in prompt
    assert "Draft-campaign preparation with an attached list" in prompt
    assert "NEVER approve or commit the import" in prompt
    assert "commit only on an explicit user request for an APPROVED" in \
        prompt
    assert "Riprova con questo nuovo file" in prompt
    assert "Retry with this new file" in prompt
    assert "ask which workflow to retry" in prompt
    assert "Never default such a request to qualification" in prompt
    assert "draft-authoring default" in prompt
    assert "60 days" in prompt


class TestSpec049FlagOn:
    """Spec 049 §8.1 (flag on): resolver projection and summary literals."""

    @pytest.fixture(autouse=True)
    def _flag_on(self, monkeypatch):
        from retriva_gateway.config import settings
        monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED",
                            True)

    def test_resolve_description_points_to_presence_check(self):
        tool = build_default_tool_registry().get(TOOL_NAME)
        assert "check_addressed_history_presence instead" in \
            tool.description
        assert "against campaign eligibility or the grace period" not in \
            tool.description

    @pytest.mark.asyncio
    async def test_unmatched_verdict_projected_to_code(self):
        request = AsyncMock(return_value=dict(ZERO_RESOLUTION))
        with patch("retriva_gateway.agent.tools._crm_request", request):
            result = await _tool_resolve_campaign_company_list_attachment(
                {"attachment_id": "att_list"}, _ctx())
        summary = result["chat_summary"]
        assert "(NO_RECORDED_MATCH); for past-address or grace-period " \
            "questions call check_addressed_history_presence" in summary
        for legacy in ("NOT proven absence",
                       "NOT a canonical eligibility verdict",
                       "would not reflect that",
                       "never call it proof of absence",
                       "no grace-period violation is attributable"):
            assert legacy not in summary
        for entry in result["unresolved"]:
            if "verdict" in entry:
                assert entry["verdict"] == {"code": "NO_RECORDED_MATCH"}
        assert "never extend it to matched or ambiguous entries." in summary

    @pytest.mark.asyncio
    async def test_matched_summary_keeps_fail_closed_and_points_to_presence(
            self):
        request = AsyncMock(return_value=dict(MIXED))
        with patch("retriva_gateway.agent.tools._crm_request", request):
            result = await _tool_resolve_campaign_company_list_attachment(
                {"attachment_id": "att_list"}, _ctx())
        summary = result["chat_summary"]
        assert "configuration-blocked" in summary
        assert "never report 'eligible' for them" in summary
        assert "never report 'no violation'" not in summary
        assert "labeled CRM_DEFAULT, never persisted" in summary

    @pytest.mark.asyncio
    async def test_other_unresolved_point_to_near_miss_search(self):
        request = AsyncMock(return_value=dict(RESOLUTION))
        with patch("retriva_gateway.agent.tools._crm_request", request):
            result = await _tool_resolve_campaign_company_list_attachment(
                {"attachment_id": "att_list"}, _ctx())
        summary = result["chat_summary"]
        assert "search near-misses with search_organization_directory" in \
            summary
        assert "ask for the legal names or canonical IDs" not in summary

    @pytest.mark.asyncio
    async def test_unknown_campaign_retry_summary(self):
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
        summary = result["chat_summary"]
        assert "every canonical verdict is configuration-blocked; do not " \
            "report a canonical 'no violation'" in summary
        assert "call check_addressed_history_presence" in summary
        assert "CRM default (60 days, labeled CRM_DEFAULT, never " \
            "persisted)" in summary

    def test_flag_on_prompt_replaces_16d(self):
        from retriva_gateway.agent.loop import agent_system_prompt
        prompt = agent_system_prompt()
        assert "16d-P." in prompt
        assert "NOT proven absence" not in prompt
