"""Plane resolution (Spec 050 §8, §10.1-§10.3; D-9, D-10, D-11, D-15,
D-16, D-35; ADR-049).

Pure: a safety verdict, the path, the router mode and (optionally) a
validated v3 decision go in; the served outcome comes out.  No model,
network or store call happens here.

Invariants (spec §5.3, §8.1):
- the semantic path is always a read admission (PURE_READ or
  READ_ARTIFACT), whatever the router says;
- ``writes_allowed=false`` => PURE_READ;
- router output can never raise an admission level; it can only narrow,
  with one relaxation (a confident ``write_requested=false`` downgrades a
  ``write_suspected`` clarification to a PURE_READ read);
- a router failure on a non-terminal turn gives the read fallback, never
  a closed clarification (D-10); on a T1b-workflow or attachment turn it
  keeps today's FULL admission (D-35, D-16).
"""

from __future__ import annotations

from dataclasses import dataclass, field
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
        if verdict.vetoed or cls in (SafetyClass.T1A, SafetyClass.T2):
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


def resolve_planes(verdict: SafetyVerdict, *, path: str, mode: str,
                   decision=None, threshold: float = 0.60) -> Resolution:
    """The served outcome for one turn.

    ``path`` is the effective hint (``auto`` / ``kb`` / ``data``) or
    ``attachment``.  ``decision`` is a validated v3 decision, or ``None``
    when the router was not called, failed, timed out or was rejected.
    """
    if mode not in MODES:
        raise ValueError(f"unknown router mode: {mode!r}")
    cls = verdict.safety_class

    if path == "kb":
        if verdict.terminal and cls is not SafetyClass.T5:
            return Resolution(CLARIFY_KB_SELECTED, plane_source="hint")
        return Resolution(RAG, planes=("KB",), plane_source="hint")

    if path == "data":
        if cls is SafetyClass.T1A or cls in (SafetyClass.T2,
                                              SafetyClass.T3,
                                              SafetyClass.T4,
                                              SafetyClass.T5):
            return Resolution(TODAY, plane_source="hint")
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
        if cls in (SafetyClass.T1A, SafetyClass.T2) or mode != "active":
            return Resolution(LOOP, Admission.FULL.value, planes=("DATA",),
                              plane_source="attachment")
        if (_confident(decision, threshold)
                and decision.attachment_referenced is False):
            # Served exactly like the same message without an attachment.
            served = resolve_planes(verdict, path="auto", mode=mode,
                                    decision=decision, threshold=threshold)
            return Resolution(served.kind, served.admission, served.planes,
                              served.families, plane_source="router",
                              notice=served.notice,
                              clarify_reason=served.clarify_reason)
        return Resolution(LOOP, Admission.FULL.value, planes=("DATA",),
                          plane_source="attachment")

    if path != "auto":
        raise ValueError(f"unknown path: {path!r}")

    # ``auto``: with v3 off or in shadow, the served path is today's.
    if mode != "active":
        return Resolution(TODAY, plane_source="engine")
    if cls in (SafetyClass.T1A, SafetyClass.T2, SafetyClass.T3,
               SafetyClass.T4, SafetyClass.T5):
        return Resolution(TODAY, plane_source="engine")
    if cls is SafetyClass.T1B_READ:
        return Resolution(LOOP, Admission.READ_ARTIFACT.value,
                          planes=("DATA",), plane_source="engine")
    if cls is SafetyClass.T1B_WORKFLOW:
        # D-35: one router call can only narrow; failure keeps FULL.
        if (_confident(decision, threshold)
                and decision.write_requested is False):
            return _non_terminal(verdict, decision, threshold)
        return Resolution(TODAY, Admission.FULL.value, plane_source="engine")
    return _non_terminal(verdict, decision, threshold)
