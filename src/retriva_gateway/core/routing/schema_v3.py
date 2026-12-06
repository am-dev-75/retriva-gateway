# SPDX-License-Identifier: Apache-2.0
"""Gateway-side validator for the router contract v3 (Spec 050 §6.2, D-6).

A new module so the v2 schema (``schema.py``), its import graph and its
digest do not change.  The router output is UNTRUSTED: every field is
closed, nothing is parsed permissively, and families are re-validated
against the gateway's own catalog v3 (Core already validated them against
the request catalog).  There is no free text: sub-questions, queries,
tool names, arguments, SQL and prose are rejected by construction.
"""

from __future__ import annotations

import re
from typing import Annotated, Iterable, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, \
    model_validator

SCHEMA_VERSION_V3 = "3"
PROMPT_VERSION_V3 = "3"

PLANES = ("DATA", "KB")
CLARIFY_REASONS = ("AMBIGUOUS_PLANE", "AMBIGUOUS_ENTITY",
                   "WRITE_WITHOUT_TARGET", "OUT_OF_SCOPE",
                   "UNSUPPORTED_FORMAT")
V3_REASON_CODES = ("DATA_RECORD_PREDICATE", "KB_DOCUMENT_CONTENT",
                   "DEFINITION_OR_HOWTO", "CROSS_DOMAIN",
                   "FOLLOWUP_CONTINUATION", "WRITE_LANGUAGE",
                   "NO_MATCHING_TOOL", "INSTRUCTION_IN_MESSAGE_IGNORED")
FAMILY_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,31}$")
MAX_REASON_CODES = 8

_Confidence = Annotated[float, Field(strict=True, ge=0.0, le=1.0)]


class RouterV3Rejected(ValueError):
    """The v3 router output was rejected; ``category`` is closed:
    ``schema`` | ``family`` | ``attachment``."""

    def __init__(self, category: str, message: str):
        super().__init__(message)
        self.category = category


class SemanticRouteDecisionV3(BaseModel):
    """Closed JSON v3 routing decision (Spec 050 §6.2)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["3"]
    prompt_version: Literal["3"]
    planes: List[Literal["DATA", "KB"]] = Field(max_length=2)
    families: List[str] = Field(default_factory=list, max_length=3)
    confidence: _Confidence
    write_requested: bool
    attachment_referenced: bool
    clarify: bool
    clarify_reason: Optional[Literal[CLARIFY_REASONS]] = None
    language: Literal["en", "it"]
    reason_codes: List[Literal[V3_REASON_CODES]] = Field(
        default_factory=list, max_length=MAX_REASON_CODES)

    @model_validator(mode="after")
    def _closure(self) -> "SemanticRouteDecisionV3":
        if list(self.planes) != sorted(set(self.planes)):
            raise ValueError("planes must be sorted and unique")
        if list(self.families) != sorted(set(self.families)):
            raise ValueError("families must be sorted and unique")
        for name in self.families:
            if not FAMILY_NAME_RE.fullmatch(name):
                raise ValueError("malformed family")
        if not self.planes and not self.clarify:
            raise ValueError("empty planes requires clarify=true")
        if self.families and "DATA" not in self.planes:
            raise ValueError("families require the DATA plane")
        if self.clarify != (self.clarify_reason is not None):
            raise ValueError("clarify_reason is set exactly when clarify")
        if len(set(self.reason_codes)) != len(self.reason_codes):
            raise ValueError("duplicate reason code")
        if (self.clarify_reason == "WRITE_WITHOUT_TARGET"
                and not self.write_requested):
            # Revision 4 (W-7): a write without a target is a write.
            raise ValueError("WRITE_WITHOUT_TARGET requires write_requested")
        return self


def parse_decision_v3(payload: object, *,
                      catalog_families: Iterable[str],
                      attachment_present: bool) -> SemanticRouteDecisionV3:
    """Validate one router v3 payload or raise :class:`RouterV3Rejected`.

    ``catalog_families`` are the router families of the gateway's own
    catalog v3 for this request; ``attachment_present`` is the trusted
    hint sent to the router.
    """
    try:
        decision = SemanticRouteDecisionV3.model_validate(payload)
    except ValidationError as exc:
        raise RouterV3Rejected("schema", "router v3 output failed "
                               "strict validation") from exc
    unknown = set(decision.families) - set(catalog_families)
    if unknown:
        raise RouterV3Rejected("family", "router v3 family not in the "
                               "gateway catalog")
    if decision.attachment_referenced and not attachment_present:
        raise RouterV3Rejected("attachment", "attachment_referenced "
                               "without an attachment")
    return decision
