# SPDX-License-Identifier: Apache-2.0
"""Typed tool-effect contract and agent-loop admission levels.

Spec 050 §5.1 / D-31 / D-34
(``retriva-gateway/specs/050-capability-grounded-multi-plane-routing/``),
ADR-049.

Every ``ToolDefinition`` declares a required, closed ``effect``.  An
admission level decides which effects a loop may see and execute:

- ``NONE``: no loop (RAG and clarifications);
- ``PURE_READ``: ``READ`` only;
- ``READ_ARTIFACT``: ``READ`` and ``SESSION_ARTIFACT`` (the Excel export);
- ``NON_DESTRUCTIVE``: ``destructive is False``, the pre-Spec-050
  "read-only" filter, kept only where the spec keeps it (forced
  T1b-workflow);
- ``FULL``: the whole registry.

"Read-only" now means an explicit set of effects, not "not flagged
destructive": before Spec 050 the read-only filter admitted 20
non-destructive tools that change state, stage data, write an artifact
or spend money (Spec 050 §1.4 F-1).
"""

from __future__ import annotations

from enum import Enum
from typing import Iterable, Optional, Set


class ToolEffect(str, Enum):
    """What executing a tool does (closed set)."""

    READ = "READ"
    SESSION_ARTIFACT = "SESSION_ARTIFACT"
    STAGING = "STAGING"
    PAID_COMPUTE = "PAID_COMPUTE"
    STATE_CHANGE = "STATE_CHANGE"
    #: Spec 050 revision 6 (§20.2): writes only the session's change set
    #: (Spec 052), never business data and never a paid call.  Declared
    #: by the generated propose tools only.
    PROPOSAL = "PROPOSAL"


TOOL_EFFECTS = frozenset(e.value for e in ToolEffect)


class Admission(str, Enum):
    """Which tools an agent-loop turn may see and execute."""

    NONE = "NONE"
    PURE_READ = "PURE_READ"
    READ_ARTIFACT = "READ_ARTIFACT"
    #: Spec 050 revision 6 (§20.2): reads plus every propose tool.
    PROPOSE = "PROPOSE"
    NON_DESTRUCTIVE = "NON_DESTRUCTIVE"
    FULL = "FULL"


#: Effects admitted by the effect-based levels.
_EFFECTS_FOR = {
    Admission.PURE_READ: frozenset({ToolEffect.READ.value}),
    Admission.READ_ARTIFACT: frozenset({ToolEffect.READ.value,
                                        ToolEffect.SESSION_ARTIFACT.value}),
    Admission.PROPOSE: frozenset({ToolEffect.READ.value,
                                  ToolEffect.SESSION_ARTIFACT.value,
                                  ToolEffect.PROPOSAL.value}),
}

#: Narrow-to-wide order of the levels (revision 6 adds PROPOSE).
ADMISSION_ORDER = (Admission.NONE, Admission.PURE_READ,
                   Admission.READ_ARTIFACT, Admission.PROPOSE,
                   Admission.NON_DESTRUCTIVE, Admission.FULL)


def validate_effect(effect: str, destructive: bool, name: str) -> None:
    """Raise ``ValueError`` for an unknown effect or a destructive non-write."""
    if effect not in TOOL_EFFECTS:
        raise ValueError(
            f"tool {name!r} declares unknown effect {effect!r}; expected one "
            f"of {sorted(TOOL_EFFECTS)}")
    if destructive and effect != ToolEffect.STATE_CHANGE.value:
        raise ValueError(
            f"tool {name!r} is destructive and must declare "
            f"effect='STATE_CHANGE', not {effect!r}")


def coerce_admission(admission: Optional[str]) -> Admission:
    if isinstance(admission, Admission):
        return admission
    try:
        return Admission(str(admission))
    except ValueError as exc:
        raise ValueError(f"unknown admission level: {admission!r}") from exc


def tool_admitted(tool, admission) -> bool:
    """Whether ``tool`` (a ToolDefinition) is admitted at ``admission``."""
    level = coerce_admission(admission)
    if level is Admission.NONE:
        return False
    if level is Admission.FULL:
        return True
    if level is Admission.NON_DESTRUCTIVE:
        return tool.destructive is False
    return tool.effect in _EFFECTS_FOR[level]


def admitted_names(registry, admission) -> Set[str]:
    """Names of the registered tools admitted at ``admission``."""
    out: Set[str] = set()
    for name in registry.names():
        tool = registry.get(name)
        if tool is not None and tool_admitted(tool, admission):
            out.add(name)
    return out


def names_with_effect(tools: Iterable, effect: str) -> Set[str]:
    return {t.name for t in tools if t.effect == effect}
