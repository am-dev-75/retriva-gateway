# SPDX-License-Identifier: Apache-2.0
"""One content-free routing record per turn (Spec 050 §12.1; D-19; Spec 050
revision 6 §20.8).

A ``logger.info`` line plus a bounded diagnostics ring, with only the
closed fields below.  Never message text, KB names or descriptions, tool
arguments, chunks, prompts, model output, or ids beyond the correlation id.
Every value is validated against a closed vocabulary: an unknown value
raises at the call site rather than leaking into a log.
"""

from __future__ import annotations

import json
import threading
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Deque, List, Optional, Tuple

from loguru import logger

PATHS = ("nonstream", "attachment", "stream")
HINTS = ("auto", "kb", "data")
SAFETY_CLASSES = ("T1a", "T1b-read", "T1b-workflow", "T2", "T3", "T4", "T5",
                  "none")
ADMISSIONS = ("NONE", "PURE_READ", "READ_ARTIFACT", "PROPOSE",
              "NON_DESTRUCTIVE", "FULL")
ROUTER_OUTCOMES = ("ok", "below_threshold", "invalid", "timeout",
                   "unavailable", "not_called", "shadow_skipped")
PLANE_SOURCES = ("router", "hint", "attachment", "safety", "fallback",
                 "legacy")
PLANES = ("DATA", "KB")
EVIDENCE_CLASSES = ("KNOWLEDGE_BASE", "PRODUCT_GUIDE",
                    "RELATIONAL_BUSINESS_STORE")

#: router failure category (router_v3.FAILURES) -> record outcome.
FAILURE_TO_OUTCOME = {
    "router_timeout": "timeout",
    "router_unavailable": "unavailable",
    "router_invalid_output": "invalid",
    "router_schema_mismatch": "invalid",
    "router_unknown_family": "invalid",
    "router_below_threshold": "below_threshold",
}


def _closed(name: str, value, allowed) -> None:
    if value not in allowed:
        raise ValueError(f"routing record: unknown {name}")


def _closed_set(name: str, values, allowed, limit: int) -> Tuple[str, ...]:
    out = tuple(sorted(set(values or ())))
    if len(out) > limit or not set(out) <= set(allowed):
        raise ValueError(f"routing record: invalid {name}")
    return out


@dataclass(frozen=True)
class RoutingRecord:
    corr_id: str
    path: str
    plane_hint: str
    effective_hint: str
    safety_class: str
    writes_allowed: Optional[bool]
    write_suspected: Optional[bool]
    admission: str
    attachment_referenced: Optional[bool]
    router_schema: str
    router_prompt_version: str
    catalog_digest: str
    kb_card_digest: str
    router_outcome: str
    planes_routed: Tuple[str, ...]
    families_routed: Tuple[str, ...]
    confidence: Optional[float]
    planes_served: Tuple[str, ...]
    plane_source: str
    evidence_classes: Tuple[str, ...]
    router_latency_ms: Optional[int]
    latency_ms: Optional[int]
    change_sets: bool = False

    def as_log(self) -> dict:
        return asdict(self)


def build_record(*, corr_id: str, path: str, plane_hint: str = "auto",
                 effective_hint: str = "auto", safety_class: str = "none",
                 writes_allowed: Optional[bool] = None,
                 write_suspected: Optional[bool] = None,
                 admission: str = "NONE",
                 attachment_referenced: Optional[bool] = None,
                 router_schema: str = "none",
                 router_prompt_version: str = "none",
                 catalog_digest: str = "none", kb_card_digest: str = "none",
                 router_outcome: str = "not_called",
                 planes_routed=(), families_routed=(),
                 confidence: Optional[float] = None, planes_served=(),
                 plane_source: str = "legacy", evidence_classes=(),
                 router_latency_ms: Optional[int] = None,
                 latency_ms: Optional[int] = None,
                 change_sets: bool = False) -> RoutingRecord:
    _closed("path", path, PATHS)
    _closed("plane_hint", plane_hint, HINTS)
    _closed("effective_hint", effective_hint, HINTS)
    _closed("safety_class", safety_class, SAFETY_CLASSES)
    _closed("admission", admission, ADMISSIONS)
    _closed("router_outcome", router_outcome, ROUTER_OUTCOMES)
    _closed("plane_source", plane_source, PLANE_SOURCES)
    families = tuple(sorted(set(families_routed or ())))[:3]
    for name in families:                    # family names are catalog data
        if not (2 <= len(name) <= 32 and name.replace("_", "").isalnum()
                and name.upper() == name):
            raise ValueError("routing record: invalid family")
    return RoutingRecord(
        corr_id=str(corr_id)[:128], path=path, plane_hint=plane_hint,
        effective_hint=effective_hint, safety_class=safety_class,
        writes_allowed=writes_allowed, write_suspected=write_suspected,
        admission=admission, attachment_referenced=attachment_referenced,
        router_schema=router_schema[:8],
        router_prompt_version=router_prompt_version[:8],
        catalog_digest=catalog_digest[:12], kb_card_digest=kb_card_digest[:12],
        router_outcome=router_outcome,
        planes_routed=_closed_set("planes_routed", planes_routed, PLANES, 2),
        families_routed=families,
        confidence=(round(float(confidence), 2)
                    if confidence is not None else None),
        planes_served=_closed_set("planes_served", planes_served, PLANES, 2),
        plane_source=plane_source,
        evidence_classes=_closed_set("evidence_classes", evidence_classes,
                                     EVIDENCE_CLASSES, 3),
        router_latency_ms=router_latency_ms, latency_ms=latency_ms,
        change_sets=bool(change_sets))


class RoutingRecordRing:
    def __init__(self, capacity: int = 256) -> None:
        self._records: Deque[RoutingRecord] = deque(maxlen=capacity)
        self._lock = threading.Lock()

    def add(self, record: RoutingRecord) -> None:
        with self._lock:
            self._records.append(record)

    def snapshot(self) -> List[RoutingRecord]:
        with self._lock:
            return list(self._records)

    def clear(self) -> None:
        with self._lock:
            self._records.clear()


_ring = RoutingRecordRing()


def routing_record_ring() -> RoutingRecordRing:
    return _ring


def emit(record: RoutingRecord) -> RoutingRecord:
    """Log the record (one line, closed fields) and keep it in the ring."""
    _ring.add(record)
    logger.info("routing_record " + json.dumps(record.as_log(),
                                               sort_keys=True))
    return record
