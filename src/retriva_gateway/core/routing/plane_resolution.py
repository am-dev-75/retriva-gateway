# SPDX-License-Identifier: Apache-2.0
"""Plane resolution (Spec 050 §8, §10.1-§10.3; D-9, D-10, D-11, D-15,
D-16, D-35; ADR-049).

Pure: a safety verdict, the path, the router mode and (optionally) a
validated v3 decision go in; the served outcome comes out.  No model,
network or store call happens here.

Invariants (spec §5.3, §8.1):
- the semantic path is always a read admission (PURE_READ or
  READ_ARTIFACT), whatever the router says, except on the attachment
  path, where a non-vetoed turn that references the file, or whose router
  call fails, keeps today's FULL (D-16; revision 4, A-6);
- ``writes_allowed=false`` => PURE_READ, again except that attachment
  exception;
- router output can never raise an admission level; it can only narrow,
  with one relaxation (a confident ``write_requested=false`` downgrades a
  ``write_suspected`` clarification to a PURE_READ read);
- a router failure on a non-terminal turn gives the read fallback, never
  a closed clarification (D-10); on a T1b-workflow or attachment turn it
  keeps today's FULL admission (D-35, D-16).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional, Tuple

from retriva_gateway.agent.tool_effects import Admission
from retriva_gateway.core.routing.safety import SafetyClass, SafetyVerdict

HINTS = ("auto", "kb", "data")
MODES = ("off", "shadow", "active")


class PlaneHintConflict(ValueError):
    """``force_deterministic=true`` with ``plane_hint=kb`` (HTTP 422
    ``plane_hint_conflict``, spec §10.1)."""


def effective_hint(force_deterministic: bool, plane_hint: Optional[str],
                   *, hint_flag: bool) -> str:
    """Normalize the typed plane preference (spec §10.1).

    With the hint flag off the request behaves as today, so the result is
    ``auto``; ``force_deterministic`` keeps its existing path elsewhere.
    """
    if not hint_flag:
        return "auto"
    hint = plane_hint or "auto"
    if hint not in HINTS:
        raise ValueError(f"unknown plane_hint: {plane_hint!r}")
    if force_deterministic:
        if hint == "kb":
            raise PlaneHintConflict("force_deterministic conflicts with kb")
        return "data"
    return hint


# Served kinds (closed).
TODAY = "TODAY"                       # today's served path for the class
RAG = "RAG"                           # Core RAG passthrough
LOOP = "LOOP"                         # agent loop at ``admission``
CLARIFY_CONSEQUENTIAL = "CLARIFY_CONSEQUENTIAL"
CLARIFY_TEMPLATE = "CLARIFY_TEMPLATE"  # capability-aware clarification
CLARIFY_KB_SELECTED = "CLARIFY_KB_SELECTED"
WRITE_NOT_RECOGNIZED = "WRITE_NOT_RECOGNIZED"
#: Revision 4 (A-4): an attachment-session turn the router judged not
#: about the file but asking for a change: ask whether the file is meant.
ATTACHMENT_WRITE_UNCLEAR = "ATTACHMENT_WRITE_UNCLEAR"


#: Revision 4 (W-1): the closed notice of a T1b-workflow turn the router
#: narrowed; it names no tool.
WORKFLOW_NOT_RUN = "WORKFLOW_NOT_RUN"

#: Revision 4 (W-1a): the only confident decisions that narrow a
#: T1b-workflow turn.
_T1B_NARROWING_CLARIFY = frozenset({"OUT_OF_SCOPE", "UNSUPPORTED_FORMAT"})


def _today_admission(cls, *, t1b_read_today: bool = False) -> str:
    """The admission of today's served path for a class (revision 4,
    W-10), so a ``TODAY`` resolution always carries what today grants:
    FULL for the command and confirmation classes (and for T1b-read when
    v3 is not active), NONE for the closed clarifications, the streaming
    refusal and non-terminal turns (RAG or a clarification today)."""
    full = {SafetyClass.T1A, SafetyClass.T1B_WORKFLOW, SafetyClass.T2}
    if t1b_read_today:
        full.add(SafetyClass.T1B_READ)
    return Admission.FULL.value if cls in full else Admission.NONE.value


@dataclass(frozen=True)
class Resolution:
    kind: str
    admission: str = Admission.NONE.value
    planes: Tuple[str, ...] = ()
    families: Tuple[str, ...] = ()
    plane_source: str = "engine"
    notice: Optional[str] = None
    clarify_reason: Optional[str] = None


def _read_admission(verdict: SafetyVerdict) -> str:
    return (Admission.READ_ARTIFACT.value if verdict.writes_allowed
            else Admission.PURE_READ.value)


def router_call_needed(verdict: SafetyVerdict, path: str, mode: str) -> bool:
    """Whether the served path makes exactly one v3 router call.

    Zero for T1a, T1b-read, T2-T5, the ``kb`` / ``data`` hints and
    streaming; one for T1b-workflow and non-terminal turns under ``auto``,
    and for non-vetoed, non-T1a/T2 attachment turns, all under ``active``.
    Shadow calls are fire-and-forget and never change the served path.
    """
    if mode not in MODES:
        raise ValueError(f"unknown router mode: {mode!r}")
    if mode != "active" or path in ("kb", "data", "stream"):
        return False
    cls = verdict.safety_class
    if path == "attachment":
        # Revision 4: T3 (clarification) and T1b-read (READ_ARTIFACT) are
        # engine-decided on this path too (A-2, A-11).
        if verdict.vetoed or cls in (SafetyClass.T1A, SafetyClass.T2,
                                     SafetyClass.T3, SafetyClass.T1B_READ):
            return False
        return True
    return cls in (SafetyClass.T1B_WORKFLOW, SafetyClass.NON_TERMINAL)


def _confident(decision, threshold: float) -> bool:
    return decision is not None and decision.confidence >= threshold


def _non_terminal(verdict: SafetyVerdict, decision,
                  threshold: float) -> Resolution:
    """§8.1-§8.3 for a non-terminal turn on the ``auto`` path."""
    if _confident(decision, threshold):
        if verdict.write_suspected:
            if decision.write_requested is False:
                # The single router-caused relaxation (§8.2).
                return Resolution(
                    LOOP, Admission.PURE_READ.value,
                    planes=tuple(decision.planes) or ("DATA", "KB"),
                    families=tuple(decision.families),
                    plane_source="router")
            return Resolution(CLARIFY_CONSEQUENTIAL, plane_source="router")
        if decision.write_requested:
            return Resolution(WRITE_NOT_RECOGNIZED, plane_source="router")
        if decision.clarify:
            return Resolution(CLARIFY_TEMPLATE, plane_source="router",
                              clarify_reason=decision.clarify_reason)
        planes = tuple(decision.planes)
        if planes == ("KB",):
            return Resolution(RAG, planes=planes, plane_source="router")
        if "DATA" in planes:
            return Resolution(LOOP, _read_admission(verdict), planes=planes,
                              families=tuple(decision.families),
                              plane_source="router")
        # planes=[] without clarify is rejected by the validator; treat
        # anything else as a failure.
    if verdict.write_suspected:
        return Resolution(CLARIFY_CONSEQUENTIAL, plane_source="fallback")
    return Resolution(LOOP, _read_admission(verdict), planes=("DATA", "KB"),
                      families=(), plane_source="fallback")


#: Spec 050 revision 6 (§20.3): the write-handling outcomes that become a
#: PROPOSE loop when change sets are on (a proposal changes no data).
_PROPOSABLE_CLARIFICATIONS = frozenset({
    CLARIFY_CONSEQUENTIAL, WRITE_NOT_RECOGNIZED, ATTACHMENT_WRITE_UNCLEAR})


def with_change_sets(resolution: Resolution,
                     verdict: SafetyVerdict) -> Resolution:
    """The revision 6 mapping (§20.3), applied after today's resolution.

    - a read loop (``READ_ARTIFACT``) becomes ``PROPOSE``;
    - the consequential clarification, ``WRITE_NOT_RECOGNIZED`` and the
      attachment-aware clarification become a ``PROPOSE`` loop, unless a
      clause is negated, hypothetical or quoted (the vetoes stay);
    - everything else is unchanged: ``PURE_READ``, RAG, the other
      clarifications, and the ``NON_DESTRUCTIVE`` / ``FULL`` paths that
      carry the direct tools still pending migration (§20.5).
    """
    if (resolution.kind == LOOP
            and resolution.admission == Admission.READ_ARTIFACT.value):
        return replace(resolution, admission=Admission.PROPOSE.value)
    if (resolution.kind in _PROPOSABLE_CLARIFICATIONS
            and not verdict.vetoed):
        return Resolution(LOOP, Admission.PROPOSE.value, planes=("DATA",),
                          plane_source=resolution.plane_source)
    return resolution


def resolve_planes(verdict: SafetyVerdict, *, path: str, mode: str,
                   decision=None, threshold: float = 0.60,
                   plain_verdict: Optional[SafetyVerdict] = None,
                   change_sets: bool = False
                   ) -> Resolution:
    """The served outcome for one turn; with ``change_sets`` (Spec 050
    revision 6, ``CHANGE_SETS_ENABLED``) the §20.3 mapping is applied to
    today's outcome.  Off: exactly today's outcome."""
    served = _resolve_today(verdict, path=path, mode=mode,
                            decision=decision, threshold=threshold,
                            plain_verdict=plain_verdict)
    if not change_sets:
        return served
    return with_change_sets(served, verdict)


def _resolve_today(verdict: SafetyVerdict, *, path: str, mode: str,
                   decision=None, threshold: float = 0.60,
                   plain_verdict: Optional[SafetyVerdict] = None
                   ) -> Resolution:
    """The served outcome for one turn.

    ``path`` is the effective hint (``auto`` / ``kb`` / ``data``) or
    ``attachment``.  ``decision`` is a validated v3 decision, or ``None``
    when the router was not called, failed, timed out or was rejected.
    On the attachment path ``plain_verdict`` is the verdict of the same
    message on the ``auto`` path; a non-referencing turn is resolved with
    it (revision 4, A-1).  Without it the turn cannot be narrowed and
    keeps FULL.
    """
    if mode not in MODES:
        raise ValueError(f"unknown router mode: {mode!r}")
    cls = verdict.safety_class

    if path == "kb":
        # Revision 4 (W-6): T1b turns are answered from the documents
        # (admission NONE: nothing can run); T1a and T2-T4 keep the
        # "you selected Documents" clarification.
        if cls in (SafetyClass.T1A, SafetyClass.T2, SafetyClass.T3,
                   SafetyClass.T4):
            return Resolution(CLARIFY_KB_SELECTED, plane_source="hint")
        return Resolution(RAG, planes=("KB",), plane_source="hint")

    if path == "data":
        if cls is SafetyClass.T1A or cls in (SafetyClass.T2,
                                              SafetyClass.T3,
                                              SafetyClass.T4,
                                              SafetyClass.T5):
            return Resolution(TODAY, _today_admission(cls),
                              plane_source="hint")
        if cls is SafetyClass.T1B_READ:
            return Resolution(LOOP, Admission.READ_ARTIFACT.value,
                              planes=("DATA",), plane_source="hint")
        if cls is SafetyClass.T1B_WORKFLOW:
            return Resolution(LOOP, Admission.NON_DESTRUCTIVE.value,
                              planes=("DATA",), plane_source="hint")
        if verdict.write_suspected:
            return Resolution(CLARIFY_CONSEQUENTIAL, plane_source="hint")
        return Resolution(LOOP, _read_admission(verdict), planes=("DATA",),
                          plane_source="hint")

    if path == "attachment":
        if verdict.vetoed:
            return Resolution(LOOP, Admission.PURE_READ.value,
                              planes=("DATA",), plane_source="attachment")
        if cls in (SafetyClass.T1A, SafetyClass.T2):
            return Resolution(LOOP, Admission.FULL.value, planes=("DATA",),
                              plane_source="attachment")
        if cls is SafetyClass.T3:
            # Revision 4 (A-2): the multi-intent clarification; no partial
            # execution (ADR-0002 option B).
            return Resolution(TODAY, _today_admission(cls),
                              plane_source="engine")
        if cls is SafetyClass.T1B_READ:
            return Resolution(LOOP, Admission.READ_ARTIFACT.value,
                              planes=("DATA",), plane_source="engine")
        if mode != "active":
            return Resolution(LOOP, Admission.FULL.value, planes=("DATA",),
                              plane_source="attachment")
        if (plain_verdict is not None
                and _confident(decision, threshold)
                and decision.attachment_referenced is False):
            # Served exactly like the same message without an attachment,
            # from the plain-turn verdict (A-1), keeping its source (A-8).
            served = _resolve_today(plain_verdict, path="auto", mode=mode,
                                    decision=decision, threshold=threshold)
            if served.kind == WRITE_NOT_RECOGNIZED:
                return Resolution(ATTACHMENT_WRITE_UNCLEAR,
                                  plane_source=served.plane_source)
            return served
        return Resolution(LOOP, Admission.FULL.value, planes=("DATA",),
                          plane_source="attachment")

    if path != "auto":
        raise ValueError(f"unknown path: {path!r}")

    # ``auto``: with v3 off or in shadow, the served path is today's.
    if mode != "active":
        return Resolution(TODAY, _today_admission(cls, t1b_read_today=True),
                          plane_source="engine")
    if cls in (SafetyClass.T1A, SafetyClass.T2, SafetyClass.T3,
               SafetyClass.T4, SafetyClass.T5):
        return Resolution(TODAY, _today_admission(cls),
                          plane_source="engine")
    if cls is SafetyClass.T1B_READ:
        return Resolution(LOOP, Admission.READ_ARTIFACT.value,
                          planes=("DATA",), plane_source="engine")
    if cls is SafetyClass.T1B_WORKFLOW:
        # D-35, revision 4 (W-1a): one router call can only narrow, and
        # only when it confidently says the turn is for the documents or
        # outside every capability.  A DATA decision, write_requested
        # alone, any other clarification or a failure keeps FULL.
        if _confident(decision, threshold):
            if decision.clarify and (
                    decision.clarify_reason in _T1B_NARROWING_CLARIFY):
                return Resolution(CLARIFY_TEMPLATE, plane_source="router",
                                  notice=WORKFLOW_NOT_RUN,
                                  clarify_reason=decision.clarify_reason)
            if not decision.clarify and tuple(decision.planes) == ("KB",):
                return Resolution(RAG, planes=("KB",),
                                  plane_source="router",
                                  notice=WORKFLOW_NOT_RUN)
        return Resolution(TODAY, Admission.FULL.value, plane_source="engine")
    return _non_terminal(verdict, decision, threshold)
