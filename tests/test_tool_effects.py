# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 1 (tasks 1.1-1.2; §5.1, D-31, D-34): the typed
tool-effect contract and the agent-loop admission levels.

Parametrized on the Spec 049 flag (``AGENT_CRM_PRESENCE_TOOLS_ENABLED``):
32 READ tools with it off, 34 with it on.  Adding a tool or reclassifying
one as READ fails ``test_read_tool_list_is_pinned`` until the literal list
below is edited in the same change.
"""

from __future__ import annotations

import pytest

from retriva_gateway.agent import loop as loop_mod
from retriva_gateway.agent.tool_effects import (
    Admission,
    TOOL_EFFECTS,
    admitted_names,
    tool_admitted,
)
from retriva_gateway.agent.tools import (
    ToolContext,
    ToolDefinition,
    build_crm_tools,
    build_default_tool_registry,
)
from retriva_gateway.config import settings

READ_TOOLS_FLAG_OFF = frozenset({
    "evaluate_campaign_eligibility", "explain_campaign_eligibility",
    "get_acp_cohort", "get_acp_evidence_enrichment_job",
    "get_acp_generation_prerequisites", "get_acp_generation_run",
    "get_acp_lineage", "get_acp_version", "get_active_acp",
    "get_active_grace_policy", "get_campaign", "get_campaign_company_stats",
    "get_campaign_exclusion", "get_campaign_history_batch",
    "get_campaign_history_receipt", "get_campaign_lineage",
    "get_company_campaign_history", "get_qualification_artifacts",
    "get_qualification_job", "get_qualification_readiness",
    "get_qualification_report", "get_qualification_results",
    "list_acp_cohort_members", "list_campaign_exclusions",
    "list_campaign_history_rows", "list_campaigns",
    "list_competitor_proposal_signals", "list_grace_policy_versions",
    "list_qualification_jobs", "preview_campaign_exclusion_impact",
    "resolve_campaign_company_list_attachment", "search_organizations",
})
READ_TOOLS_FLAG_ON = READ_TOOLS_FLAG_OFF | {
    "check_addressed_history_presence", "search_organization_directory",
}
SESSION_ARTIFACT_TOOLS = frozenset({"export_campaign_companies"})
STAGING_TOOLS = frozenset({
    "analyze_company_import", "analyze_campaign_audience",
    "stage_campaign_company_list_attachment",
})
PAID_COMPUTE_TOOLS = frozenset({"generate_acp", "qualify_candidates"})
#: Non-destructive tools that change state (Spec 050 §1.4 F-1).
#: Revision 4 (W-4): approve_campaign_audience,
#: import_campaign_company_history, update_company_campaign_outcome and
#: mark_company_addressed became destructive (consequential intents, T1a
#: only), so they left this set and NON_DESTRUCTIVE.
NON_DESTRUCTIVE_STATE_CHANGE = frozenset({
    "create_campaign", "create_grace_policy_draft", "submit_grace_policy",
    "review_grace_policy", "review_campaign_exclusion",
    "propose_campaign_exclusion", "propose_acp_cohort",
    "submit_acp_cohort_for_review", "submit_acp_for_review",
    "update_acp_cohort_member",
})
W4_DESTRUCTIVE = frozenset({
    "approve_campaign_audience", "import_campaign_company_history",
    "update_company_campaign_outcome", "mark_company_addressed",
})

assert len(READ_TOOLS_FLAG_OFF) == 32
assert len(NON_DESTRUCTIVE_STATE_CHANGE) == 10


@pytest.fixture(params=[False, True], ids=["049-off", "049-on"])
def presence_flag(request, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED",
                        request.param)
    return request.param


def _registry():
    return build_default_tool_registry()


def _tools():
    reg = _registry()
    return [reg.get(n) for n in reg.names()]


def test_every_tool_declares_effect(presence_flag):
    tools = _tools()
    assert len(tools) == (77 if presence_flag else 75)
    for tool in tools:
        assert tool.effect in TOOL_EFFECTS, tool.name
        if tool.destructive:
            assert tool.effect == "STATE_CHANGE", tool.name


def test_read_tool_list_is_pinned(presence_flag):
    read = {t.name for t in _tools() if t.effect == "READ"}
    assert read == (READ_TOOLS_FLAG_ON if presence_flag
                    else READ_TOOLS_FLAG_OFF)


def test_other_effects_are_pinned(presence_flag):
    tools = _tools()
    by = lambda e: {t.name for t in tools if t.effect == e}  # noqa: E731
    assert by("SESSION_ARTIFACT") == SESSION_ARTIFACT_TOOLS
    assert by("STAGING") == STAGING_TOOLS
    assert by("PAID_COMPUTE") == PAID_COMPUTE_TOOLS
    non_destructive_writes = {t.name for t in tools
                              if t.effect == "STATE_CHANGE"
                              and not t.destructive}
    assert non_destructive_writes == NON_DESTRUCTIVE_STATE_CHANGE
    assert len(by("STATE_CHANGE")) == 37


def test_effect_is_required_and_closed():
    async def noop(args, ctx):
        return {}
    with pytest.raises(TypeError):
        ToolDefinition(name="x", description="", parameters={},
                       execute=noop)  # no effect
    with pytest.raises(ValueError):
        ToolDefinition(name="x", description="", parameters={},
                       execute=noop, effect="WRITE")
    with pytest.raises(ValueError):
        ToolDefinition(name="x", description="", parameters={},
                       execute=noop, effect="READ", destructive=True)


def _schema_names(registry, admission):
    return {t["function"]["name"]
            for t in registry.openai_schema(
                admitted_names(registry, admission))}


def test_pure_read_schema_excludes_state_change_staging_paid_artifact(
        presence_flag):
    reg = _registry()
    names = _schema_names(reg, Admission.PURE_READ)
    assert names == (READ_TOOLS_FLAG_ON if presence_flag
                     else READ_TOOLS_FLAG_OFF)
    assert not names & (SESSION_ARTIFACT_TOOLS | STAGING_TOOLS
                        | PAID_COMPUTE_TOOLS | NON_DESTRUCTIVE_STATE_CHANGE)


def test_read_artifact_schema_excludes_state_change_staging_paid(
        presence_flag):
    reg = _registry()
    names = _schema_names(reg, Admission.READ_ARTIFACT)
    expected = (READ_TOOLS_FLAG_ON if presence_flag
                else READ_TOOLS_FLAG_OFF) | SESSION_ARTIFACT_TOOLS
    assert names == expected
    assert not names & (STAGING_TOOLS | PAID_COMPUTE_TOOLS
                        | NON_DESTRUCTIVE_STATE_CHANGE)


def test_non_destructive_is_todays_read_only_filter(presence_flag):
    reg = _registry()
    names = admitted_names(reg, Admission.NON_DESTRUCTIVE)
    assert names == {n for n in reg.names()
                     if reg.get(n).destructive is False}
    assert NON_DESTRUCTIVE_STATE_CHANGE <= names
    assert not W4_DESTRUCTIVE & names                       # W-4
    assert W4_DESTRUCTIVE <= admitted_names(reg, Admission.FULL)
    assert admitted_names(reg, Admission.FULL) == set(reg.names())
    assert admitted_names(reg, Admission.NONE) == set()


def test_presence_flag_on_rebuilt_tools_keep_effect(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", True)
    by_name = {t.name: t for t in build_crm_tools()}
    for name in ("resolve_campaign_company_list_attachment",
                 "search_organizations", "check_addressed_history_presence",
                 "search_organization_directory"):
        assert by_name[name].effect == "READ", name
    # The rebuilt descriptions are the flag-on ones (dataclasses.replace
    # kept every other field).
    assert "check_addressed_history_presence instead" in by_name[
        "resolve_campaign_company_list_attachment"].description


@pytest.mark.asyncio
@pytest.mark.parametrize("admission, expect_run", [
    (Admission.PURE_READ, False),
    (Admission.READ_ARTIFACT, False),
    (Admission.NON_DESTRUCTIVE, True),
    (Admission.FULL, True),
])
async def test_tool_not_allowed_outside_admission(admission, expect_run):
    calls = []

    async def execute(args, ctx):
        calls.append(args)
        return {"ok": True}

    tool = ToolDefinition(
        name="create_probe", description="test-only state change",
        parameters={"type": "object", "properties": {}, "required": []},
        execute=execute, effect="STATE_CHANGE")
    ctx = ToolContext(session_id="s", kb_id="default")
    result = await loop_mod._execute_tool(
        tool, {"args": {}}, ctx, tool_timeout=1.0, admission=admission)
    assert (len(calls) == 1) is expect_run
    if not expect_run:
        assert result["error"]["code"] == "tool_not_allowed"


@pytest.mark.asyncio
async def test_read_artifact_executes_session_artifact():
    calls = []

    async def execute(args, ctx):
        calls.append(args)
        return {"ok": True}

    tool = ToolDefinition(
        name="export_probe", description="test-only artifact",
        parameters={"type": "object", "properties": {}, "required": []},
        execute=execute, effect="SESSION_ARTIFACT")
    ctx = ToolContext(session_id="s", kb_id="default")
    await loop_mod._execute_tool(tool, {"args": {}}, ctx, tool_timeout=1.0,
                                 admission=Admission.READ_ARTIFACT)
    result = await loop_mod._execute_tool(
        tool, {"args": {}}, ctx, tool_timeout=1.0,
        admission=Admission.PURE_READ)
    assert len(calls) == 1
    assert result["error"]["code"] == "tool_not_allowed"


def test_effective_admission_takes_the_narrower_level():
    """Revision 4 (W-10): an explicit admission never widens the deprecated
    read_only_only=True alias."""
    assert loop_mod._effective_admission("FULL", True) is \
        Admission.NON_DESTRUCTIVE
    assert loop_mod._effective_admission("READ_ARTIFACT", True) is \
        Admission.READ_ARTIFACT
    assert loop_mod._effective_admission("FULL", False) is Admission.FULL


def test_effective_admission_defaults_and_alias():
    assert loop_mod._effective_admission(None, False) is Admission.FULL
    assert loop_mod._effective_admission(None, True) is \
        Admission.NON_DESTRUCTIVE
    assert loop_mod._effective_admission("PURE_READ", True) is \
        Admission.PURE_READ
    with pytest.raises(ValueError):
        loop_mod._effective_admission("READ_ONLY", False)


def test_tool_admitted_matrix():
    async def noop(args, ctx):
        return {}

    def tool(effect, destructive=False):
        return ToolDefinition(name="t", description="", parameters={},
                              execute=noop, effect=effect,
                              destructive=destructive)
    assert tool_admitted(tool("READ"), Admission.PURE_READ)
    assert not tool_admitted(tool("SESSION_ARTIFACT"), Admission.PURE_READ)
    assert tool_admitted(tool("SESSION_ARTIFACT"), Admission.READ_ARTIFACT)
    for effect in ("STAGING", "PAID_COMPUTE", "STATE_CHANGE"):
        assert not tool_admitted(tool(effect), Admission.READ_ARTIFACT)
        assert tool_admitted(tool(effect), Admission.NON_DESTRUCTIVE)
    assert not tool_admitted(tool("STATE_CHANGE", True),
                             Admission.NON_DESTRUCTIVE)
    assert tool_admitted(tool("STATE_CHANGE", True), Admission.FULL)
    assert not tool_admitted(tool("READ"), Admission.NONE)
