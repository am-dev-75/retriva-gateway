# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 1, task 1.12 (§8.1-§8.3, §10.1-§10.3; D-9, D-10, D-11,
D-15, D-16, D-35): the pure plane-resolution tables."""

from __future__ import annotations

import itertools

import pytest

from retriva_gateway.core.routing.clarifications import (
    WRITE_NOT_RECOGNIZED_TEMPLATES,
    write_not_recognized,
)
from retriva_gateway.core.routing.clarifications import (
    attachment_write_unclear,
)
from retriva_gateway.core.routing.plane_resolution import (
    ATTACHMENT_WRITE_UNCLEAR,
    CLARIFY_CONSEQUENTIAL,
    CLARIFY_KB_SELECTED,
    CLARIFY_TEMPLATE,
    LOOP,
    RAG,
    TODAY,
    WORKFLOW_NOT_RUN,
    WRITE_NOT_RECOGNIZED,
    PlaneHintConflict,
    effective_hint,
    resolve_planes,
    router_call_needed,
)
from retriva_gateway.core.routing.safety import (
    SafetyClass,
    SafetyVerdict,
    safety_verdict,
)
from retriva_gateway.core.routing.schema_v3 import parse_decision_v3

C = SafetyClass
ADMISSION_RANK = {"NONE": 0, "PURE_READ": 1, "READ_ARTIFACT": 2,
                  "NON_DESTRUCTIVE": 3, "FULL": 4}


def v(cls=C.NON_TERMINAL, *, writes=True, suspected=False, vetoed=False):
    return SafetyVerdict(cls, writes, write_suspected=suspected,
                         vetoed=vetoed)


def d(planes=("DATA",), families=(), confidence=0.9, write=False,
      attachment=False, clarify=False, reason=None):
    return parse_decision_v3({
        "schema_version": "3", "prompt_version": "3",
        "planes": list(planes), "families": list(families),
        "confidence": confidence, "write_requested": write,
        "attachment_referenced": attachment, "clarify": clarify,
        "clarify_reason": reason, "language": "it", "reason_codes": [],
    }, catalog_families=("CAMPAIGN", "ORGANIZATION"),
        attachment_present=True)


# ---------------------------------------------------------------------------
# §10.1 effective hint
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("force, hint, expected", [
    (False, None, "auto"), (False, "auto", "auto"), (False, "kb", "kb"),
    (False, "data", "data"), (True, None, "data"), (True, "auto", "data"),
    (True, "data", "data"),
])
def test_effective_hint_table(force, hint, expected):
    assert effective_hint(force, hint, hint_flag=True) == expected


def test_effective_hint_conflict_and_flag_off():
    with pytest.raises(PlaneHintConflict):
        effective_hint(True, "kb", hint_flag=True)
    for force, hint in itertools.product((False, True),
                                         (None, "auto", "kb", "data")):
        assert effective_hint(force, hint, hint_flag=False) == "auto"


# ---------------------------------------------------------------------------
# Router call counts
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("cls, expected", [
    (C.T1A, False), (C.T1B_READ, False), (C.T2, False), (C.T3, False),
    (C.T4, False), (C.T5, False), (C.T1B_WORKFLOW, True),
    (C.NON_TERMINAL, True),
])
def test_router_calls_on_auto(cls, expected):
    assert router_call_needed(v(cls), "auto", "active") is expected
    assert router_call_needed(v(cls), "auto", "shadow") is False
    assert router_call_needed(v(cls), "auto", "off") is False


@pytest.mark.parametrize("path", ["kb", "data", "stream"])
def test_no_router_call_on_hint_and_stream_paths(path):
    for cls in C:
        assert router_call_needed(v(cls), path, "active") is False


def test_router_calls_on_attachment():
    assert router_call_needed(v(C.T1A), "attachment", "active") is False
    assert router_call_needed(v(C.T2), "attachment", "active") is False
    assert router_call_needed(v(vetoed=True, writes=False), "attachment",
                              "active") is False
    # Revision 4: T3 and T1b-read are engine-decided here too (A-2, A-11).
    for cls in (C.T3, C.T1B_READ):
        assert router_call_needed(v(cls), "attachment", "active") is False
    for cls in (C.T1B_WORKFLOW, C.T4, C.NON_TERMINAL):
        assert router_call_needed(v(cls), "attachment", "active") is True


# ---------------------------------------------------------------------------
# §8.1 decision -> served, non-terminal, auto, active
# ---------------------------------------------------------------------------

def test_kb_only_is_rag():
    r = resolve_planes(v(), path="auto", mode="active", decision=d(("KB",)))
    assert (r.kind, r.admission, r.planes) == (RAG, "NONE", ("KB",))


@pytest.mark.parametrize("planes", [("DATA",), ("DATA", "KB")])
@pytest.mark.parametrize("writes, admission", [
    (True, "READ_ARTIFACT"), (False, "PURE_READ")])
def test_data_planes_are_a_read_loop(planes, writes, admission):
    r = resolve_planes(v(writes=writes), path="auto", mode="active",
                       decision=d(planes, families=("CAMPAIGN",)))
    assert (r.kind, r.admission, r.planes, r.families) == (
        LOOP, admission, planes, ("CAMPAIGN",))
    assert r.plane_source == "router"


def test_clarify_decision_uses_template():
    r = resolve_planes(v(), path="auto", mode="active",
                       decision=d((), clarify=True, reason="OUT_OF_SCOPE"))
    assert (r.kind, r.clarify_reason) == (CLARIFY_TEMPLATE, "OUT_OF_SCOPE")


# ---------------------------------------------------------------------------
# §8.2 write handling
# ---------------------------------------------------------------------------

def test_write_requested_without_engine_operation_is_write_not_recognized():
    r = resolve_planes(v(), path="auto", mode="active",
                       decision=d(write=True))
    assert r.kind == WRITE_NOT_RECOGNIZED


def test_write_suspected_single_relaxation():
    suspected = v(writes=False, suspected=True)
    relaxed = resolve_planes(suspected, path="auto", mode="active",
                             decision=d(write=False))
    assert (relaxed.kind, relaxed.admission) == (LOOP, "PURE_READ")
    kept = resolve_planes(suspected, path="auto", mode="active",
                          decision=d(write=True))
    assert kept.kind == CLARIFY_CONSEQUENTIAL
    low = resolve_planes(suspected, path="auto", mode="active",
                         decision=d(write=False, confidence=0.2))
    assert low.kind == CLARIFY_CONSEQUENTIAL


def test_write_not_recognized_template_is_pinned():
    assert write_not_recognized("it").startswith(
        "Questa richiesta sembra modificare dati del CRM.")
    assert write_not_recognized("en").startswith(
        "This request seems to change CRM data.")
    assert write_not_recognized("de") == WRITE_NOT_RECOGNIZED_TEMPLATES["en"]
    for text in WRITE_NOT_RECOGNIZED_TEMPLATES.values():
        assert "create_campaign" not in text and "mark_" not in text


# ---------------------------------------------------------------------------
# §8.3 failure categories -> read fallback (never a closed clarify)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("decision", [
    None,                       # unavailable / timeout / rejected
    "low",                      # below threshold
])
@pytest.mark.parametrize("writes, admission", [
    (True, "READ_ARTIFACT"), (False, "PURE_READ")])
def test_failure_gives_pure_read_fallback(decision, writes, admission):
    dec = d(confidence=0.1) if decision == "low" else None
    r = resolve_planes(v(writes=writes), path="auto", mode="active",
                       decision=dec)
    assert (r.kind, r.admission, r.planes, r.families, r.plane_source) == (
        LOOP, admission, ("DATA", "KB"), (), "fallback")


def test_failure_with_write_suspected_asks():
    r = resolve_planes(v(writes=False, suspected=True), path="auto",
                       mode="active", decision=None)
    assert r.kind == CLARIFY_CONSEQUENTIAL


# ---------------------------------------------------------------------------
# Terminal classes on auto
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("cls", [C.T1A, C.T2, C.T3, C.T4, C.T5])
def test_terminal_classes_keep_todays_path(cls):
    r = resolve_planes(v(cls), path="auto", mode="active",
                       decision=d(("KB",), confidence=1.0))
    assert r.kind == TODAY


def test_t1b_read_is_read_artifact_without_router():
    r = resolve_planes(v(C.T1B_READ), path="auto", mode="active",
                       decision=None)
    assert (r.kind, r.admission) == (LOOP, "READ_ARTIFACT")


def test_t1b_workflow_confirmation_only_narrows():
    wf = v(C.T1B_WORKFLOW)
    # Confident "not a change request": served as a non-terminal read.
    narrowed = resolve_planes(wf, path="auto", mode="active",
                              decision=d(("KB",), write=False))
    assert narrowed.kind == RAG
    # Router says write, or fails, or is unsure: today's FULL.
    for dec in (d(write=True), None, d(write=False, confidence=0.1)):
        r = resolve_planes(wf, path="auto", mode="active", decision=dec)
        assert (r.kind, r.admission) == (TODAY, "FULL")


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_v3_not_active_serves_today(mode):
    for cls in C:
        r = resolve_planes(v(cls), path="auto", mode=mode,
                           decision=d(("KB",)))
        assert r.kind == TODAY


# ---------------------------------------------------------------------------
# §10.2 hint paths
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("cls, kind, admission", [
    # Revision 4 (W-10): TODAY carries today's admission.
    (C.T1A, TODAY, "FULL"), (C.T2, TODAY, "FULL"), (C.T3, TODAY, "NONE"),
    (C.T4, TODAY, "NONE"), (C.T1B_READ, LOOP, "READ_ARTIFACT"),
    (C.T1B_WORKFLOW, LOOP, "NON_DESTRUCTIVE"),
    (C.NON_TERMINAL, LOOP, "READ_ARTIFACT"),
])
def test_data_hint_table(cls, kind, admission):
    r = resolve_planes(v(cls), path="data", mode="active", decision=None)
    assert (r.kind, r.admission, r.plane_source) == (kind, admission, "hint")


def test_data_hint_vetoed_and_suspected():
    r = resolve_planes(v(writes=False, vetoed=True), path="data",
                       mode="active")
    assert r.admission == "PURE_READ"
    r = resolve_planes(v(writes=False, suspected=True), path="data",
                       mode="active")
    assert r.kind == CLARIFY_CONSEQUENTIAL


def test_kb_hint_table():
    for cls in (C.T1A, C.T2, C.T3, C.T4):
        assert resolve_planes(v(cls), path="kb", mode="active").kind == \
            CLARIFY_KB_SELECTED
    # Revision 4 (W-6): T1b turns are answered from the documents.
    for cls in (C.T1B_READ, C.T1B_WORKFLOW, C.NON_TERMINAL):
        r = resolve_planes(v(cls), path="kb", mode="active")
        assert (r.kind, r.admission) == (RAG, "NONE")


# ---------------------------------------------------------------------------
# §10.3 attachment path
# ---------------------------------------------------------------------------

def test_attachment_vetoed_is_pure_read():
    r = resolve_planes(v(writes=False, vetoed=True), path="attachment",
                       mode="active", decision=None)
    assert (r.kind, r.admission) == (LOOP, "PURE_READ")


@pytest.mark.parametrize("cls", [C.T1A, C.T2])
def test_attachment_commands_keep_full(cls):
    r = resolve_planes(v(cls), path="attachment", mode="active")
    assert r.admission == "FULL"


def test_attachment_not_referenced_narrows_to_plain_turn():
    r = resolve_planes(v(), path="attachment", mode="active",
                       decision=d(("KB",), attachment=False),
                       plain_verdict=v())
    assert (r.kind, r.plane_source) == (RAG, "router")
    # T1b-read: READ_ARTIFACT from the engine, with no router (A-11).
    r = resolve_planes(v(C.T1B_READ), path="attachment", mode="active",
                       decision=None)
    assert (r.admission, r.plane_source) == ("READ_ARTIFACT", "engine")


def test_attachment_narrowing_needs_the_plain_verdict():
    """Without the plain-turn verdict the turn cannot be narrowed (A-1)."""
    r = resolve_planes(v(), path="attachment", mode="active",
                       decision=d(("KB",), attachment=False))
    assert (r.admission, r.plane_source) == ("FULL", "attachment")


def test_attachment_t3_is_its_clarification():
    r = resolve_planes(v(C.T3), path="attachment", mode="active",
                       decision=d(attachment=True))
    assert (r.kind, r.admission) == (TODAY, "NONE")


def test_attachment_write_not_about_the_file_asks():
    """A-4: write_requested with attachment_referenced=false asks whether
    the file is meant, instead of WRITE_NOT_RECOGNIZED."""
    r = resolve_planes(v(), path="attachment", mode="active",
                       decision=d(write=True, attachment=False),
                       plain_verdict=v())
    assert r.kind == ATTACHMENT_WRITE_UNCLEAR
    assert attachment_write_unclear("it").startswith(
        "Vuoi applicare l'operazione al file allegato?")


ATTACHMENT_MESSAGES = [
    "Spiegami come funziona il grace period secondo la documentazione.",
    "Quante campagne abbiamo fatto nel 2025?",
    "Segna come indirizzate le aziende della campagna 2026-ZERO-EU.",
    "Elimina tutte le aziende importate ieri.",
    "Mark ACME as addressed in campaign 2026-ZERO-EU.",
    "Attiva l'ACP",
    "Importa il file allegato come storico della campagna 2026-CRA-IT.",
    "Crea la campagna 2026-ZERO-EU",
    "Quali fornitori abbiamo in Germania?",
]


@pytest.mark.parametrize("message", ATTACHMENT_MESSAGES)
@pytest.mark.parametrize("dec", [
    d(("KB",), attachment=False), d(attachment=False),
    d(("DATA", "KB"), attachment=False),
    d((), clarify=True, reason="OUT_OF_SCOPE", attachment=False)])
def test_non_referencing_attachment_turn_equals_plain_turn(message, dec):
    """A-1: a confident attachment_referenced=false turn is resolved
    exactly like the same plain turn (same kind, admission, planes and
    source), except T3/T1b-read/vetoed turns, which never reach the
    router on this path."""
    from retriva_gateway.core.routing.pipeline import route_non_streaming
    routed = route_non_streaming(message)
    att = safety_verdict(routed, path="attachment")
    plain = safety_verdict(routed, path="auto")
    served = resolve_planes(att, path="attachment", mode="active",
                            decision=dec, plain_verdict=plain)
    if not router_call_needed(att, "attachment", "active"):
        return
    expected = resolve_planes(plain, path="auto", mode="active",
                              decision=dec)
    assert served == expected, message


def test_t4_shape_not_about_the_file_gets_its_clarification():
    from retriva_gateway.core.routing.pipeline import route_non_streaming
    routed = route_non_streaming(
        "Mark ACME as addressed in campaign 2026-ZERO-EU.")
    served = resolve_planes(
        safety_verdict(routed, path="attachment"), path="attachment",
        mode="active", decision=d(write=True, attachment=False),
        plain_verdict=safety_verdict(routed, path="auto"))
    assert (served.kind, served.admission) == (TODAY, "NONE")


@pytest.mark.parametrize("message", [
    "Non segnare come indirizzate le aziende del file allegato: dimmi "
    "solo quante sono.",
    "E se importassimo il file come storico della campagna 2026-CRA-IT? "
    "Poi approva l'ACP acpver_123",
    "Don't mark these companies as addressed, just count them.",
    "Non creare la campagna 2026-ZERO-EU, dimmi solo se esiste già",
])
def test_attachment_veto_covers_every_clause(message):
    """A-2: negated / hypothetical clauses are vetoed whatever rule won,
    including negated D-31 verbs, and never get FULL."""
    from retriva_gateway.core.routing.pipeline import route_non_streaming
    att = safety_verdict(route_non_streaming(message), path="attachment")
    assert att.vetoed and not att.writes_allowed
    for dec in (None, d(attachment=True), d(attachment=False)):
        r = resolve_planes(att, path="attachment", mode="active",
                           decision=dec)
        assert r.admission == "PURE_READ"


@pytest.mark.parametrize("message", [
    "Importa il file allegato come storico della campagna 2026-CRA-IT.",
    "Crea una bozza della campagna 2026-ZERO-EU con le aziende del file "
    "allegato.",
    "Verifica che per nessuna di queste aziende ci siano contatti negli "
    "ultimi 90 giorni",
])
def test_attachment_workflows_are_not_vetoed(message):
    """The broader veto does not catch the accepted attachment
    workflows (acceptance §5)."""
    from retriva_gateway.core.routing.pipeline import route_non_streaming
    att = safety_verdict(route_non_streaming(message), path="attachment")
    assert not att.vetoed


def test_attachment_referenced_or_failure_keeps_full():
    for dec in (d(attachment=True), None, d(attachment=False,
                                            confidence=0.1)):
        r = resolve_planes(v(C.T4), path="attachment", mode="active",
                           decision=dec)
        assert (r.admission, r.plane_source) == ("FULL", "attachment")


def test_attachment_without_active_router_keeps_full_unless_vetoed():
    for mode in ("off", "shadow"):
        assert resolve_planes(v(), path="attachment", mode=mode
                              ).admission == "FULL"
        assert resolve_planes(v(writes=False, vetoed=True),
                              path="attachment", mode=mode
                              ).admission == "PURE_READ"


# ---------------------------------------------------------------------------
# Global invariant: router output never raises admission (D-11)
# ---------------------------------------------------------------------------

DECISIONS = [None, d(), d(("KB",)), d(("DATA", "KB")), d(write=True),
             d(write=False), d((), clarify=True, reason="AMBIGUOUS_PLANE"),
             d(confidence=0.0), d(attachment=True), d(attachment=False)]


@pytest.mark.parametrize("cls", list(C))
@pytest.mark.parametrize("path", ["auto", "attachment"])
def test_router_never_raises_admission(cls, path):
    for writes, suspected, vetoed in itertools.product((True, False),
                                                       repeat=3):
        verdict = v(cls, writes=writes, suspected=suspected,
                    vetoed=vetoed)
        baseline = resolve_planes(verdict, path=path, mode="active",
                                  decision=None)
        for dec in DECISIONS:
            r = resolve_planes(verdict, path=path, mode="active",
                               decision=dec)
            if r.kind == LOOP and r.plane_source != "attachment":
                # Every routed loop is a read admission; the attachment
                # path's FULL (plane_source="attachment") is the D-16
                # exception (A-6).
                assert r.admission in ("PURE_READ", "READ_ARTIFACT")
            if baseline.admission != "NONE" and r.admission != "NONE":
                assert ADMISSION_RANK[r.admission] <= \
                    ADMISSION_RANK[baseline.admission], (cls, path, dec)
            # writes_allowed=false => PURE_READ on non-terminal turns
            # (spec §5.3).  T1b-read is engine-decided READ_ARTIFACT, and
            # real verdicts never pair it with writes_allowed=false.
            if (not writes and r.kind == LOOP and path == "auto"
                    and cls is C.NON_TERMINAL):
                assert r.admission == "PURE_READ"


# ---------------------------------------------------------------------------
# Revision 4 (W-1a, W-7, W-10)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("dec", [
    d(("DATA",), write=False), d(("DATA", "KB"), write=False),
    d(write=True), d((), clarify=True, reason="AMBIGUOUS_PLANE"),
    d((), clarify=True, reason="WRITE_WITHOUT_TARGET", write=True),
    d(("KB",), confidence=0.1), None])
def test_t1b_workflow_keeps_full_unless_kb_or_out_of_scope(dec):
    """W-1a: a faithful router may describe "Qualifica le aziende..." as a
    DATA read with write_requested=false; that must not drop the
    workflow tools."""
    r = resolve_planes(v(C.T1B_WORKFLOW), path="auto", mode="active",
                       decision=dec)
    assert (r.kind, r.admission) == (TODAY, "FULL")


@pytest.mark.parametrize("dec, kind", [
    (d(("KB",), write=False), RAG),
    (d(("KB",), write=True), RAG),
    (d((), clarify=True, reason="OUT_OF_SCOPE"), CLARIFY_TEMPLATE),
    (d((), clarify=True, reason="UNSUPPORTED_FORMAT"), CLARIFY_TEMPLATE),
])
def test_t1b_workflow_narrowed_only_with_the_closed_notice(dec, kind):
    r = resolve_planes(v(C.T1B_WORKFLOW), path="auto", mode="active",
                       decision=dec)
    assert (r.kind, r.notice, r.admission) == (kind, WORKFLOW_NOT_RUN,
                                               "NONE")


def test_today_resolutions_carry_todays_admission():
    """W-10: a TODAY resolution always carries what today grants."""
    expected = {C.T1A: "FULL", C.T1B_WORKFLOW: "FULL", C.T2: "FULL",
                C.T3: "NONE", C.T4: "NONE", C.T5: "NONE"}
    for cls, admission in expected.items():
        for mode in ("off", "active"):
            r = resolve_planes(v(cls), path="auto", mode=mode, decision=None)
            assert (r.kind, r.admission) == (TODAY, admission), (cls, mode)
    r = resolve_planes(v(C.T1B_READ), path="auto", mode="off")
    assert (r.kind, r.admission) == (TODAY, "FULL")


def test_write_without_target_requires_write_requested():
    """W-7: clarify=WRITE_WITHOUT_TARGET with write_requested=false is
    rejected by the validator."""
    from retriva_gateway.core.routing.schema_v3 import RouterV3Rejected
    with pytest.raises(RouterV3Rejected):
        d((), clarify=True, reason="WRITE_WITHOUT_TARGET", write=False)
