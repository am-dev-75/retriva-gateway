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
    assert len(T1B_READ_INTENTS) == 12
    assert len(T1B_WORKFLOW_INTENTS) == 14
    assert not T1B_READ_INTENTS & T1B_WORKFLOW_INTENTS
    assert T1B_READ_INTENTS | T1B_WORKFLOW_INTENTS == _SAFE_WORKFLOW_INTENTS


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
