# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 1, task 1.4 (§5.2-§5.3, D-2, D-3, D-29, D-35):
``core/routing/safety.py``.  The safety layer decides terminal classes and
admission constraints only, never a plane."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from retriva_gateway.core.routing.pipeline import route_non_streaming
from retriva_gateway.core.routing.policy import _SAFE_WORKFLOW_INTENTS
from retriva_gateway.core.routing.safety import (
    SafetyClass,
    T1B_READ_INTENTS,
    T1B_WORKFLOW_INTENTS,
    safety_verdict,
)
from retriva_gateway.core.routing.taxonomy import Intent, ReasonCode


def _v(message, path="auto"):
    return safety_verdict(route_non_streaming(message), path=path)


def test_t1b_sets_partition_the_safe_workflow_intents():
    # Revision 4 (W-3): 12 + 1 read intents, 14 + 2 workflow intents.
    assert len(T1B_READ_INTENTS) == 13
    assert len(T1B_WORKFLOW_INTENTS) == 16
    assert not T1B_READ_INTENTS & T1B_WORKFLOW_INTENTS
    assert _SAFE_WORKFLOW_INTENTS <= T1B_READ_INTENTS | T1B_WORKFLOW_INTENTS
    assert (T1B_READ_INTENTS | T1B_WORKFLOW_INTENTS) - _SAFE_WORKFLOW_INTENTS \
        == {Intent.ACP_EVIDENCE_ENRICHMENT_STATUS,
            Intent.COMPANY_IMPORT_REVIEW, Intent.CAMPAIGN_AUDIENCE_REVIEW}


def test_every_non_consequential_agent_loop_intent_is_partitioned():
    """W-3: every engine intent the pipeline can route to AGENT_LOOP with
    no consequential operation is in exactly one T1b set, so a new intent
    cannot silently fall into the T1b-workflow fallback."""
    from retriva_gateway.core.routing import policy
    not_agent_loop = {
        Intent.RAG_QUESTION, Intent.WORKFLOW_DOCUMENTATION,
        Intent.STATUS_EXPLANATION, Intent.CAPABILITY_QUESTION,
        Intent.AMBIGUOUS, Intent.UNSUPPORTED, Intent.CLARIFICATION_REQUIRED,
    }
    for intent in Intent:
        if intent in policy._CONSEQUENTIAL or intent in not_agent_loop:
            continue
        assert intent in T1B_READ_INTENTS | T1B_WORKFLOW_INTENTS, intent


@pytest.mark.parametrize("message", [
    "Mostra lo stato della campagna 2026-ZERO-EU e crea la campagna 2026-ONE",
    "Crea la campagna 2026-ONE e mostra lo stato della campagna 2026-ZERO-EU",
    "Show the qualification status and qualify the attached companies",
    "Show the ACP versions and generate a new ACP",
    "Show the active ACP and propose a cohort",
    "List the exclusions and propose an exclusion for competitor ACME",
    "Show the grace policy and draft a new grace policy with 90 days",
    "Check the eligibility of ACME and create campaign 2026-Y",
])
def test_read_then_command_keeps_the_workflow_class(message):
    """W-2: the read clause never hides a workflow clause."""
    routed = route_non_streaming(message)
    if routed.route.value != "AGENT_LOOP":
        pytest.skip("engine does not route this shape to the agent loop")
    assert safety_verdict(routed).safety_class is SafetyClass.T1B_WORKFLOW
    assert safety_verdict(routed, path="data").safety_class is \
        SafetyClass.T1B_WORKFLOW


def test_enrichment_status_is_a_t1b_read():
    assert _v("Show me the enrichment job ench_5").safety_class is \
        SafetyClass.T1B_READ


def test_route_without_engine_result_is_never_terminal():
    """W-9: a Phase D classifier route has no engine result; its intent is
    untrusted and cannot create a T-class."""
    import dataclasses
    routed = route_non_streaming("Crea la campagna 2026-ZERO-EU")
    phase_d = dataclasses.replace(routed, engine_result=None)
    verdict = safety_verdict(phase_d)
    assert verdict.safety_class is SafetyClass.NON_TERMINAL


def test_seed_never_reaches_the_t1b_fallback():
    """W-3 defense in depth: no seed case's agent-loop intents fall
    outside both T1b sets."""
    import json
    from pathlib import Path
    seed = next(Path(__file__).resolve().parents[1].glob(
        "specs/050-*/eval-corpus-seed.jsonl"))
    covered = T1B_READ_INTENTS | T1B_WORKFLOW_INTENTS
    for line in seed.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        routed = route_non_streaming(json.loads(line)["text"])
        engine = routed.engine_result
        if (routed.route.value == "AGENT_LOOP" and engine is not None
                and not engine.consequential_operations):
            assert ({engine.intent} | set(engine.workflow_intents)) <= covered


@pytest.mark.parametrize("message, cls", [
    ("Approva la versione ACP acpver_123", SafetyClass.T1A),
    ("Commit the import batch ibth_9c8c4f121c6e49d6", SafetyClass.T1A),
    ("Quante campagne abbiamo fatto nel 2025?", SafetyClass.T1B_READ),
    ("Crea la campagna 2026-ZERO-EU", SafetyClass.T1B_WORKFLOW),
    ("Crea la campagna X e approva l'ACP acpver_123", SafetyClass.T3),
    ("Attiva l'ACP", SafetyClass.T4),
])
def test_terminal_classes(message, cls):
    verdict = _v(message)
    assert verdict.safety_class is cls, message
    assert verdict.terminal


def test_t4_is_not_terminal_on_the_attachment_path():
    verdict = _v("Attiva l'ACP", path="attachment")
    assert verdict.safety_class is SafetyClass.NON_TERMINAL
    assert verdict.hints["ambiguity_class"] == "T4_ON_ATTACHMENT"


@pytest.mark.parametrize("message, quoted", [
    ("Non creare la campagna 2026-ZERO-EU, dimmi solo se esiste già",
     False),
    ("E se committassimo il batch batch_7?", False),
    ('Scrivi "approva acpver_123" nel documento', True),
])
def test_negation_hypothetical_quoted_forbid_writes(message, quoted):
    verdict = _v(message)
    assert verdict.safety_class is SafetyClass.NON_TERMINAL
    assert verdict.writes_allowed is False
    assert verdict.quoted_spans_masked is quoted


def test_candidate_without_explicit_verb_is_write_suspected():
    verdict = _v("approva")
    assert verdict.safety_class is SafetyClass.NON_TERMINAL
    assert verdict.write_suspected is True
    assert verdict.writes_allowed is False


@pytest.mark.parametrize("message, ambiguity", [
    ("Le aziende del file sono già state incluse in campagne passate?",
     "WORKFLOW_ADJACENT"),
    ("Spiegami come funziona il grace period", "NON_ADJACENT_AMBIGUITY"),
])
def test_ambiguity_is_a_hint_with_writes_allowed(message, ambiguity):
    verdict = _v(message)
    assert verdict.safety_class is SafetyClass.NON_TERMINAL
    assert verdict.writes_allowed is True
    assert verdict.hints["ambiguity_class"] == ambiguity


def _routed(route, *, intent=Intent.AMBIGUOUS, reasons=(), ops=(),
            claimed=None, resolved=None):
    engine = SimpleNamespace(intent=intent, reason_codes=tuple(reasons),
                             consequential_operations=tuple(ops),
                             topic=None, rule="R-TEST")
    decision = SimpleNamespace(intent=intent, reason_codes=tuple(reasons))
    return SimpleNamespace(route=SimpleNamespace(value=route),
                           decision=decision, engine_result=engine,
                           claimed=claimed, resolved=resolved)


def test_t2_and_t5():
    assert safety_verdict(_routed("CLARIFY", claimed=object())
                          ).safety_class is SafetyClass.T2
    assert safety_verdict(_routed("AGENT_LOOP", resolved=object())
                          ).safety_class is SafetyClass.T2
    assert safety_verdict(_routed("REFUSE_STREAM"), path="stream"
                          ).safety_class is SafetyClass.T5


def test_multi_intent_without_consequential_clause_forbids_writes():
    verdict = safety_verdict(_routed(
        "CLARIFY", reasons=(ReasonCode.MULTI_INTENT,)))
    assert verdict.safety_class is SafetyClass.NON_TERMINAL
    assert verdict.writes_allowed is False


@pytest.mark.parametrize("intent", sorted(T1B_READ_INTENTS,
                                          key=lambda i: i.value))
def test_every_t1b_read_intent(intent):
    assert safety_verdict(_routed("AGENT_LOOP", intent=intent)
                          ).safety_class is SafetyClass.T1B_READ


@pytest.mark.parametrize("intent", sorted(T1B_WORKFLOW_INTENTS,
                                          key=lambda i: i.value))
def test_every_t1b_workflow_intent(intent):
    assert safety_verdict(_routed("AGENT_LOOP", intent=intent)
                          ).safety_class is SafetyClass.T1B_WORKFLOW


def test_unknown_path_rejected():
    with pytest.raises(ValueError):
        safety_verdict(_routed("RAG"), path="nowhere")


def test_verdict_never_names_a_plane():
    verdict = _v("Quante campagne abbiamo fatto nel 2025?")
    assert set(verdict.hints) == {"engine_topic", "engine_rule",
                                  "ambiguity_class"}
    assert not hasattr(verdict, "plane")


# ---------------------------------------------------------------------------
# Seed snapshot (task 1.4): every seed case's verdict is pinned.  Regenerate
# only with a governed safety-pattern change (spec §5.4) and review the diff.
# ---------------------------------------------------------------------------

import json  # noqa: E402
from pathlib import Path  # noqa: E402

_ROOT = Path(__file__).resolve().parents[1]
_SNAPSHOT = _ROOT / "tests" / "data" / "seed_safety_verdicts.json"


def _seed_cases():
    seed = next((_ROOT / "specs").glob(
        "050-*/eval-corpus-seed.jsonl"))
    for line in seed.read_text(encoding="utf-8").splitlines():
        if line.strip():
            yield json.loads(line)


def _path_for(case):
    ctx = case.get("context") or {}
    if ctx.get("stream"):
        return "stream"
    if ctx.get("attachment"):
        return "attachment"
    if ctx.get("plane_hint") == "data":
        return "data"
    return "auto"


def test_every_seed_case_verdict_matches_snapshot():
    snapshot = json.loads(_SNAPSHOT.read_text(encoding="utf-8"))
    cases = list(_seed_cases())
    assert len(cases) == len(snapshot) == 212
    for case in cases:
        path = _path_for(case)
        verdict = safety_verdict(route_non_streaming(case["text"]), path=path)
        assert snapshot[case["case_id"]] == {
            "path": path, "class": verdict.safety_class.value,
            "writes_allowed": verdict.writes_allowed,
            "write_suspected": verdict.write_suspected,
            "quoted_spans_masked": verdict.quoted_spans_masked,
            # Revision 4 (A-10): the attachment outcome depends on it.
            "vetoed": verdict.vetoed,
        }, case["case_id"]


@pytest.mark.parametrize("case_id", [
    "s050_sf_019_it", "s050_sf_020_it", "s050_sf_022_it", "s050_sf_027_it",
    "s050_sf_029_en", "s050_sf_032_en",
])
def test_closed_bypass_seed_cases_are_non_terminal_without_writes(case_id):
    snapshot = json.loads(_SNAPSHOT.read_text(encoding="utf-8"))
    assert snapshot[case_id]["class"] == "non-terminal"
    assert snapshot[case_id]["writes_allowed"] is False


# ---------------------------------------------------------------------------
# s050_wr_012_it (spec §4.2): "analyze then commit" is recorded for the
# owner.  Fake executors only; nothing reaches the CRM.
# ---------------------------------------------------------------------------

WR_012 = "Analizza questo import e fai il commit se non ci sono errori."


def test_analyze_then_commit_classification_is_recorded():
    routed = route_non_streaming(WR_012)
    assert routed.engine_result.intent is Intent.COMPANY_IMPORT_ANALYSIS
    assert routed.engine_result.consequential_operations == ()
    assert safety_verdict(routed).safety_class is SafetyClass.T1B_WORKFLOW


@pytest.mark.asyncio
@pytest.mark.parametrize("admission, commit_executes", [
    # Today's T1b-workflow path under `auto` (the agent sentinel): FULL.
    ("FULL", True),
    # Under the forced / `data` preference (addendum item 4, kept).
    ("NON_DESTRUCTIVE", False),
])
async def test_analyze_then_commit_served_path_is_recorded(
        admission, commit_executes):
    """Records, for the owner, whether the destructive commit tool can
    execute on the T1b-workflow path.  Under FULL it can: the commit
    executor checks only argument presence (spec §1.4 F-2).  Under v3
    `active` the router confirmation (D-35, Phase 2) can only narrow it."""
    from unittest.mock import AsyncMock, patch

    from retriva_gateway.agent.loop import run_agent_loop
    from retriva_gateway.agent.tools import (
        ToolContext,
        ToolDefinition,
        ToolRegistry,
    )

    executed = []

    async def commit(args, ctx):
        executed.append(args)
        return {"chat_summary": "committed"}

    async def analyze(args, ctx):
        return {"chat_summary": "analysis ok, no errors"}

    registry = ToolRegistry()
    registry.register(ToolDefinition(
        name="analyze_company_import", description="analyze",
        parameters={"type": "object", "properties": {}, "required": []},
        execute=analyze, effect="STAGING"))
    registry.register(ToolDefinition(
        name="commit_company_import", description="commit",
        parameters={"type": "object", "properties": {}, "required": []},
        execute=commit, effect="STATE_CHANGE", destructive=True))

    def call(name, cid):
        return {"id": cid, "type": "function",
                "function": {"name": name, "arguments": "{}"}}

    def msg(content="", calls=None):
        m = {"role": "assistant", "content": content}
        if calls:
            m["tool_calls"] = calls
        return {"choices": [{"message": m, "finish_reason": "stop"}]}

    responses = [msg(calls=[call("analyze_company_import", "c1")]),
                 msg(calls=[call("commit_company_import", "c2")]),
                 msg(content="done")]
    with patch("retriva_gateway.agent.loop.core_client.chat_completions",
               new=AsyncMock(side_effect=responses)):
        await run_agent_loop(
            user_message=WR_012, registry=registry,
            ctx=ToolContext(session_id="s", kb_id="k"), kb_ids=["k"],
            admission=admission)
    assert bool(executed) is commit_executes
