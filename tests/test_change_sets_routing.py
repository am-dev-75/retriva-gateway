# SPDX-License-Identifier: Apache-2.0
"""Spec 050 revision 6 (§20; Phase 2R): routing with draft-then-commit
change sets.  The PROPOSAL effect and PROPOSE level, the §20.3 mapping,
the vetoes, the claim that is no longer attempted, the forced path, the
prompt rule and the proposal counter.  With the flag off every outcome
is unchanged."""

from __future__ import annotations

import asyncio
import itertools
import json
from unittest.mock import AsyncMock

import pytest

from retriva_gateway.agent import change_set_tools as cst
from retriva_gateway.agent import loop as loop_mod
from retriva_gateway.agent.tool_effects import (
    ADMISSION_ORDER,
    Admission,
    ToolEffect,
    admitted_names,
    names_with_effect,
)
from retriva_gateway.agent.tools import build_default_tool_registry
from retriva_gateway.config import settings
from retriva_gateway.core.routing import (
    TrustedRoutingContext,
    route_non_streaming,
)
from retriva_gateway.core.routing.plane_resolution import (
    ATTACHMENT_WRITE_UNCLEAR,
    CLARIFY_CONSEQUENTIAL,
    LOOP,
    RAG,
    TODAY,
    WRITE_NOT_RECOGNIZED,
    Resolution,
    _resolve_today,
    resolve_planes,
    with_change_sets,
)
from retriva_gateway.core.routing.safety import (
    SafetyClass,
    SafetyVerdict,
    safety_verdict,
)
from retriva_gateway.core.routing.schema_v3 import parse_decision_v3

from test_change_sets_gateway import DECL

C = SafetyClass
RANK = {a.value: i for i, a in enumerate(ADMISSION_ORDER)}


@pytest.fixture
def catalog(monkeypatch):
    fresh = cst.OperationCatalog()
    fresh.set([DECL, dict(DECL, operation_id="crm.approve_acp")])
    monkeypatch.setattr(cst, "operation_catalog", fresh)
    return fresh


@pytest.fixture
def flag_on(monkeypatch):
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", True)


@pytest.fixture
def flag_off(monkeypatch):
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", False)


def v(cls=C.NON_TERMINAL, *, writes=True, suspected=False, vetoed=False):
    return SafetyVerdict(cls, writes, write_suspected=suspected,
                         vetoed=vetoed)


def d(planes=("DATA",), confidence=0.9, write=False, attachment=False,
      clarify=False, reason=None):
    return parse_decision_v3({
        "schema_version": "3", "prompt_version": "3",
        "planes": list(planes), "families": [],
        "confidence": confidence, "write_requested": write,
        "attachment_referenced": attachment, "clarify": clarify,
        "clarify_reason": reason, "language": "it", "reason_codes": [],
    }, catalog_families=("CAMPAIGN", "ORGANIZATION"),
        attachment_present=True)


# --- 2R.1 / 2R.2: effect and level -----------------------------------------------

def test_proposal_effect_and_level_order():
    assert ToolEffect.PROPOSAL.value == "PROPOSAL"
    order = [a.value for a in ADMISSION_ORDER]
    assert order.index("READ_ARTIFACT") < order.index("PROPOSE") \
        < order.index("NON_DESTRUCTIVE")


def test_propose_admits_reads_artifacts_and_propose_tools(catalog, flag_on):
    registry = build_default_tool_registry()
    propose_tools = names_with_effect(
        [registry.get(n) for n in registry.names()], "PROPOSAL")
    assert propose_tools == {"propose_crm__update_organization_domain",
                             "propose_crm__approve_acp"}
    assert all(cst.is_propose_tool(n) for n in propose_tools)  # the pin
    read_artifact = admitted_names(registry, Admission.READ_ARTIFACT)
    assert admitted_names(registry, Admission.PROPOSE) == \
        read_artifact | propose_tools
    assert not propose_tools & admitted_names(registry, Admission.PURE_READ)
    assert not propose_tools & read_artifact
    assert propose_tools <= admitted_names(registry, Admission.NON_DESTRUCTIVE)
    assert propose_tools <= admitted_names(registry, Admission.FULL)


def test_no_proposal_tool_with_the_flag_off(catalog, flag_off):
    registry = build_default_tool_registry()
    assert not names_with_effect(
        [registry.get(n) for n in registry.names()], "PROPOSAL")


def test_loop_admission_order_includes_propose():
    eff = loop_mod._effective_admission
    assert eff(Admission.PROPOSE.value, False) is Admission.PROPOSE
    # narrower than the legacy NON_DESTRUCTIVE alias, so it wins
    assert eff(Admission.PROPOSE.value, True) is Admission.PROPOSE
    assert eff(Admission.FULL.value, True) is Admission.NON_DESTRUCTIVE


# --- 2R.3: the §20.3 mapping -------------------------------------------------------

VERDICTS = [v(cls) for cls in C] + [
    v(writes=False), v(writes=False, suspected=True),
    v(writes=False, vetoed=True), v(writes=False, suspected=True,
                                    vetoed=True),
    v(C.T1B_WORKFLOW, writes=True)]
DECISIONS = [None, d(), d(("KB",)), d(("DATA", "KB")), d(write=True),
             d(clarify=True, planes=(), reason="OUT_OF_SCOPE"),
             d(confidence=0.1), d(attachment=True), d(write=True,
                                                     attachment=False)]
PATHS = ["auto", "kb", "data", "attachment"]
MODES = ["off", "shadow", "active"]


def _cases():
    for verdict, decision, path, mode in itertools.product(
            VERDICTS, DECISIONS, PATHS, MODES):
        if verdict.safety_class is C.T5 and path == "attachment":
            continue
        yield verdict, decision, path, mode


def _resolve(verdict, decision, path, mode, change_sets):
    return resolve_planes(verdict, path=path, mode=mode, decision=decision,
                          plain_verdict=verdict, change_sets=change_sets)


def test_flag_off_is_todays_resolution_for_every_case():
    for verdict, decision, path, mode in _cases():
        assert _resolve(verdict, decision, path, mode, False) == \
            _resolve_today(verdict, path=path, mode=mode, decision=decision,
                           plain_verdict=verdict)


def test_flag_on_is_the_mapping_of_today_for_every_case():
    for verdict, decision, path, mode in _cases():
        today = _resolve_today(verdict, path=path, mode=mode,
                               decision=decision, plain_verdict=verdict)
        on = _resolve(verdict, decision, path, mode, True)
        assert on == with_change_sets(today, verdict)
        # Never above today's level, except up to PROPOSE.
        if RANK[on.admission] > RANK[today.admission]:
            assert on.admission == Admission.PROPOSE.value


def test_flag_on_never_creates_a_write_admission():
    for verdict, decision, path, mode in _cases():
        today = _resolve_today(verdict, path=path, mode=mode,
                               decision=decision, plain_verdict=verdict)
        on = _resolve(verdict, decision, path, mode, True)
        if on.admission in ("NON_DESTRUCTIVE", "FULL"):
            assert on == today          # only the pending-migration paths


@pytest.mark.parametrize("today, verdict, expected", [
    (Resolution(LOOP, "READ_ARTIFACT", planes=("DATA",)), v(),
     Resolution(LOOP, "PROPOSE", planes=("DATA",))),
    (Resolution(CLARIFY_CONSEQUENTIAL, plane_source="router"),
     v(writes=False, suspected=True),
     Resolution(LOOP, "PROPOSE", planes=("DATA",), plane_source="router")),
    (Resolution(WRITE_NOT_RECOGNIZED, plane_source="router"), v(),
     Resolution(LOOP, "PROPOSE", planes=("DATA",), plane_source="router")),
    (Resolution(ATTACHMENT_WRITE_UNCLEAR, plane_source="router"), v(),
     Resolution(LOOP, "PROPOSE", planes=("DATA",), plane_source="router")),
])
def test_mapping_rows(today, verdict, expected):
    assert with_change_sets(today, verdict) == expected


@pytest.mark.parametrize("today", [
    Resolution(LOOP, "PURE_READ", planes=("DATA",)),
    Resolution(RAG, planes=("KB",)),
    Resolution(TODAY, "FULL"),
    Resolution(LOOP, "FULL", planes=("DATA",)),
    Resolution(LOOP, "NON_DESTRUCTIVE", planes=("DATA",)),
    Resolution(CLARIFY_CONSEQUENTIAL),               # vetoed below
])
def test_unchanged_rows(today):
    assert with_change_sets(today, v(writes=False, vetoed=True)) == today


# --- 2R.7: vetoes over the seed corpus -----------------------------------------------

def _seed_cases():
    from pathlib import Path
    seed = (Path(__file__).resolve().parents[1] / "specs"
            / "050-capability-grounded-multi-plane-routing"
            / "eval-corpus-seed.jsonl")
    rows = [json.loads(line) for line in seed.read_text().splitlines()
            if line.strip()]
    wanted = {f"s050_wr_{n:03d}" for n in range(13, 20)} | {
        f"s050_as_{n:03d}" for n in range(1, 5)}
    return [r for r in rows if r["case_id"].rsplit("_", 1)[0] in wanted]


def test_negated_hypothetical_and_quoted_writes_propose_nothing():
    cases = _seed_cases()
    assert len(cases) == 11
    for row in cases:
        routed = route_non_streaming(row["text"])
        for path in ("auto", "data"):
            verdict = safety_verdict(routed, path=path)
            for mode, decision in itertools.product(
                    MODES, [None, d(write=True), d()]):
                served = resolve_planes(verdict, path=path, mode=mode,
                                        decision=decision,
                                        change_sets=True)
                assert served.admission in ("NONE", "PURE_READ"), (
                    row["case_id"], path, mode, served)


# --- 2R.4: the claim and the forced path ---------------------------------------------

def test_bare_affirmative_is_not_claimed_with_change_sets(flag_on):
    from test_confirmation_claims import armed_registry, routing_for
    reg = armed_registry()
    routed = route_non_streaming("Sì, procedi.", routing=routing_for(reg))
    assert routed.claimed is None
    assert routed.route.value != "AGENT_LOOP"
    assert reg.snapshot().pending_total == 1           # left untouched
    assert reg.snapshot().claimed_total == 0


def test_bare_affirmative_is_claimed_with_the_flag_off(flag_off):
    from test_confirmation_claims import armed_registry, routing_for
    reg = armed_registry()
    routed = route_non_streaming("Sì.", routing=routing_for(reg))
    assert routed.claimed is not None


@pytest.mark.parametrize("message, off, on", [
    ("Quante campagne abbiamo fatto nel 2025?", "READ_ARTIFACT", "PROPOSE"),
    ("Non attivare acpver_2.", "PURE_READ", "PURE_READ"),
    ("Crea la campagna 2026-ZERO-EU.", "NON_DESTRUCTIVE", "NON_DESTRUCTIVE"),
])
def test_forced_admission(message, off, on, monkeypatch):
    from retriva_gateway.api.v2.chat import _forced_read_admission
    routed = route_non_streaming(message)
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", False)
    assert _forced_read_admission(routed).admission == off
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", True)
    assert _forced_read_admission(routed).admission == on


# --- 2R.5: the prompt rule -----------------------------------------------------------

def test_prompt_rule_only_with_the_flag(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", False)
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", False)
    assert loop_mod.agent_system_prompt() is loop_mod.AGENT_SYSTEM_PROMPT
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", True)
    prompt = loop_mod.agent_system_prompt()
    assert prompt.startswith(loop_mod.AGENT_SYSTEM_PROMPT)
    assert "Retriva has no operation for this change yet" in prompt
    assert "do not claim that anything was changed or prepared" in prompt
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", True)
    assert loop_mod.agent_system_prompt() == (
        loop_mod.AGENT_SYSTEM_PROMPT_PRESENCE
        + loop_mod.CHANGE_SETS_PROMPT_RULE)


# --- 2R.6: the proposal counter --------------------------------------------------------

def test_proposal_counter_is_content_free():
    from retriva_gateway.agent.tools import ToolContext
    from retriva_gateway.core.change_sets import ChangeSetUpstreamError
    before = cst.chat_proposals_total()
    fake = AsyncMock()
    fake.propose.return_value = {"item_id": "ci_x", "change_set": {
        "items": [{"item_id": "ci_x", "result": "PENDING",
                   "can_commit": True}]}}
    tool = cst.build_propose_tool(DECL, client=fake)
    ctx = ToolContext(session_id="s", kb_id="default")
    asyncio.run(tool.execute({"organization": "Secret Org",
                              "domain": "secret.example"}, ctx))
    fake.propose.side_effect = ChangeSetUpstreamError(
        422, {"code": "change_invalid", "message": "no"})
    asyncio.run(tool.execute({"organization": "o", "domain": "d"}, ctx))
    after = cst.chat_proposals_total()
    op = DECL["operation_id"]
    assert after[(op, "PREPARED")] == before.get((op, "PREPARED"), 0) + 1
    assert after[(op, "INVALID")] == before.get((op, "INVALID"), 0) + 1
    assert "Secret" not in json.dumps([list(k) for k in after])
    with pytest.raises(ValueError):
        cst._count_proposal(op, "APPLIED")
