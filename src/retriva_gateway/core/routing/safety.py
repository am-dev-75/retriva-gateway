# SPDX-License-Identifier: Apache-2.0
"""Safety verdict over the deterministic engine (Spec 050 §5.2-§5.3, D-2,
D-3, D-29, D-35; ADR-049).

The deterministic layer keeps deciding only what is safety-relevant:

- the closed **terminal** classes T1a, T1b-read, T1b-workflow, T2, T3, T4
  and T5 (§5.2);
- for every other outcome, **admission constraints**
  (``writes_allowed``, ``write_suspected``, ``quoted_spans_masked``) and
  categorical hints, never a plane (§5.3).

Pure and deterministic: it reads a routed turn and never calls a model,
the network or a store.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Optional

from retriva_gateway.core.routing.taxonomy import Intent, ReasonCode

PATHS = ("auto", "data", "attachment", "stream")


class SafetyClass(str, Enum):
    T1A = "T1a"
    T1B_READ = "T1b-read"
    T1B_WORKFLOW = "T1b-workflow"
    T2 = "T2"
    T3 = "T3"
    T4 = "T4"
    T5 = "T5"
    NON_TERMINAL = "non-terminal"


#: T1b-read: engine status or read routes (closed set, spec §5.2, D-35).
T1B_READ_INTENTS = frozenset({
    Intent.ACP_STATUS, Intent.ACP_LINEAGE, Intent.QUALIFICATION_STATUS,
    Intent.COMPANY_IMPORT_STATUS, Intent.CAMPAIGN_STATUS,
    Intent.CAMPAIGN_COUNT, Intent.CAMPAIGN_SETTINGS_STATUS,
    Intent.CAMPAIGN_EXCLUSION_LIST, Intent.CAMPAIGN_EXCLUSION_IMPACT,
    Intent.CAMPAIGN_HISTORY_STATUS, Intent.CAMPAIGN_ELIGIBILITY,
    Intent.CAMPAIGN_LINEAGE,
    # Revision 4 (W-3): a pure job-status read the engine routes to the
    # agent loop outside _SAFE_WORKFLOW_INTENTS.
    Intent.ACP_EVIDENCE_ENRICHMENT_STATUS,
})

#: T1b-workflow: every other safe-workflow intent (spec §5.2), and the
#: two review intents the engine routes to the agent loop outside
#: _SAFE_WORKFLOW_INTENTS (revision 4, W-3).
T1B_WORKFLOW_INTENTS = frozenset({
    Intent.ACP_COHORT_PROPOSAL, Intent.ACP_COHORT_REVIEW,
    Intent.ACP_GENERATION, Intent.ACP_REVIEW, Intent.QUALIFICATION_REQUEST,
    Intent.QUALIFICATION_REVIEW, Intent.COMPANY_IMPORT_ANALYSIS,
    Intent.CAMPAIGN_CREATE, Intent.CAMPAIGN_AUDIENCE_ANALYSIS,
    Intent.CAMPAIGN_SETTINGS_DRAFT, Intent.CAMPAIGN_SETTINGS_SUBMIT,
    Intent.CAMPAIGN_SETTINGS_REVIEW, Intent.CAMPAIGN_EXCLUSION_PROPOSAL,
    Intent.CAMPAIGN_EXCLUSION_REVIEW,
    Intent.COMPANY_IMPORT_REVIEW, Intent.CAMPAIGN_AUDIENCE_REVIEW,
})

#: Reason codes that make a clause negated, hypothetical or quoted.
VETO_REASONS = frozenset({
    ReasonCode.NEGATION, ReasonCode.HYPOTHETICAL,
    ReasonCode.QUOTED_EXAMPLE, ReasonCode.CODE_BLOCK,
})
QUOTE_REASONS = frozenset({ReasonCode.QUOTED_EXAMPLE, ReasonCode.CODE_BLOCK})
CANDIDATE_REASONS = frozenset({
    ReasonCode.CONSEQUENTIAL_CANDIDATE, ReasonCode.CONSEQUENTIAL_UNAVAILABLE,
})
_HINT_REASONS = (
    ReasonCode.WORKFLOW_ADJACENT, ReasonCode.NON_ADJACENT_AMBIGUITY,
    ReasonCode.DOC_FRAMING, ReasonCode.FOLLOWUP_CONTEXT,
    ReasonCode.UNSUPPORTED_OPERATION, ReasonCode.CAPABILITY_QUESTION,
    ReasonCode.STATUS_QUESTION,
)


@dataclass(frozen=True)
class SafetyVerdict:
    safety_class: SafetyClass
    writes_allowed: bool
    write_suspected: bool = False
    quoted_spans_masked: bool = False
    hints: Dict[str, Optional[str]] = field(default_factory=dict)
    #: A clause is negated, hypothetical or quoted (the attachment path
    #: serves such a turn PURE_READ with no router call, spec §10.3).
    vetoed: bool = False

    @property
    def terminal(self) -> bool:
        return self.safety_class is not SafetyClass.NON_TERMINAL


def _value(x) -> Optional[str]:
    return getattr(x, "value", x) if x is not None else None


def safety_verdict(routed, path: str = "auto") -> SafetyVerdict:
    """Classify one routed turn (a ``PhaseBChatRoute``).

    ``path`` is ``auto``, ``data`` (the plane preference / forced
    switch), ``attachment`` or ``stream``.
    """
    if path not in PATHS:
        raise ValueError(f"unknown routing path: {path!r}")
    decision = routed.decision
    engine = routed.engine_result
    reasons = set(decision.reason_codes)
    if engine is not None:
        reasons |= set(engine.reason_codes)
    ops = tuple(getattr(engine, "consequential_operations", ()) or ())
    route = _value(routed.route)
    intent = engine.intent if engine is not None else decision.intent
    hints = {
        "engine_topic": _value(getattr(engine, "topic", None)),
        "engine_rule": getattr(engine, "rule", None),
        "ambiguity_class": next((r.value for r in _HINT_REASONS
                                 if r in reasons), None),
    }
    quoted = bool(reasons & QUOTE_REASONS)

    if route == "REFUSE_STREAM":
        return SafetyVerdict(SafetyClass.T5, False, hints=hints)
    if routed.claimed is not None or routed.resolved is not None:
        return SafetyVerdict(SafetyClass.T2, True, hints=hints)
    if path == "attachment":
        # Revision 4 (A-2): the attachment veto sees every clause, whatever
        # rule won (a hypothetical clause inside a multi-intent message, a
        # negated D-31 write verb), and is decided before the T1/T3/T4
        # classes.  It can only narrow the turn to PURE_READ.
        clause_vetoes = set(getattr(engine, "clause_vetoes", ()) or ())
        if (reasons & VETO_REASONS) or clause_vetoes:
            return SafetyVerdict(SafetyClass.NON_TERMINAL, False,
                                 quoted_spans_masked=quoted, hints=hints,
                                 vetoed=True)
    if route == "AGENT_LOOP" and engine is not None:
        if ops:
            return SafetyVerdict(SafetyClass.T1A, True, hints=hints)
        # Revision 4 (W-2): T1b-read only when every non-consequential
        # intent matched in any clause is a read intent, so a
        # read-then-command message keeps its workflow tools.
        intents = {intent} | set(getattr(engine, "workflow_intents", ()))
        if intents <= T1B_READ_INTENTS:
            return SafetyVerdict(SafetyClass.T1B_READ, True, hints=hints)
        # T1b-workflow; the fallback for an intent outside both sets is
        # defense in depth only (W-3: a test proves no seed case hits it).
        return SafetyVerdict(SafetyClass.T1B_WORKFLOW, True, hints=hints)
    if route == "CLARIFY" and ops:
        if ReasonCode.MULTI_INTENT in reasons:
            return SafetyVerdict(SafetyClass.T3, False, hints=hints)
        if ReasonCode.EXPLICIT_ACTION_VERB in reasons:
            if path != "attachment":
                return SafetyVerdict(SafetyClass.T4, False, hints=hints)
            hints = {**hints, "ambiguity_class": "T4_ON_ATTACHMENT"}
            return SafetyVerdict(SafetyClass.NON_TERMINAL, True,
                                 quoted_spans_masked=quoted, hints=hints)

    # Non-terminal: constraints and hints only (§5.3).  Revision 4 (A-3):
    # a negated or hypothetical clause anywhere in the message vetoes
    # writes, whichever rule won; it can only narrow READ_ARTIFACT to
    # PURE_READ.
    vetoed = bool(reasons & VETO_REASONS) or bool(
        getattr(engine, "clause_vetoes", ()) or ())
    write_suspected = bool(reasons & CANDIDATE_REASONS) and (
        ReasonCode.EXPLICIT_ACTION_VERB not in reasons)
    multi = ReasonCode.MULTI_INTENT in reasons
    writes_allowed = not (vetoed or write_suspected or multi or ops)
    return SafetyVerdict(SafetyClass.NON_TERMINAL, writes_allowed,
                         write_suspected=write_suspected,
                         quoted_spans_masked=quoted, hints=hints,
                         vetoed=vetoed)
