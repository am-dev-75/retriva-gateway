# SPDX-License-Identifier: Apache-2.0
"""The plane router v3 call (Spec 050 §6, §8.3, §8.4; D-6, D-10, D-19,
D-21).

One call per turn to Core's internal classification endpoint on the
``plane-v3`` lane.  The request carries the untrusted message, categorical
hints and the trusted catalog only (never history, tenant, principal,
session or KB ids).  Every failure is typed and content-free, and none
raises: the caller serves the read fallback of §8.3.

Shadow mode (§8.4) runs the same call fire-and-forget, bounded, and keeps
a content-free ring of what the router would have decided; the served
outcome never changes.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Deque, Dict, List, Optional, Tuple

from loguru import logger

from retriva_gateway.core.routing.kb_card import fit_kb_cards, V3_MAX_REQUEST_BYTES
from retriva_gateway.core.routing.schema_v3 import (
    RouterV3Rejected,
    SemanticRouteDecisionV3,
    parse_decision_v3,
)

LANE_HEADER = "X-Retriva-Classification-Lane"
LANE_PLANE_V3 = "plane-v3"
PURPOSE = "intent-classification"
MAX_MESSAGE_CHARS = 2000

#: Closed failure categories (content-free).
FAILURES = frozenset({
    "router_timeout", "router_unavailable", "router_invalid_output",
    "router_schema_mismatch", "router_unknown_family",
    "router_below_threshold",
})

_REJECT_TO_FAILURE = {
    "schema": "router_schema_mismatch",
    "family": "router_unknown_family",
    "attachment": "router_invalid_output",
}


class RouterV3Error(Exception):
    """A typed transport failure (``category`` is one of :data:`FAILURES`)."""

    def __init__(self, category: str):
        assert category in FAILURES
        self.category = category
        super().__init__(category)


@dataclass(frozen=True)
class V3Outcome:
    """The result of one router call: a validated decision, or a closed
    failure category, plus the latency."""

    decision: Optional[SemanticRouteDecisionV3]
    failure: Optional[str]
    latency_seconds: float

    @property
    def ok(self) -> bool:
        return self.decision is not None


# --- request ---------------------------------------------------------------------

def build_v3_request(message: str, *, language: str, verdict,
                     catalog_payload: Dict[str, Any],
                     correlation_id: str,
                     previous: Optional[Tuple[Tuple[str, ...],
                                              Tuple[str, ...]]] = None,
                     attachment_present: bool = False,
                     workflow_context_present: bool = False,
                     pending_confirmation_present: bool = False
                     ) -> Dict[str, Any]:
    """The closed v3 request (Core's ``SemanticV3Request``).
    ``catalog_payload`` is ``CatalogV3.payload()``: the families and, when
    available, the KB cards (trimmed or dropped to fit Core's byte limit,
    revision 4 L-5)."""
    normalized = " ".join((message or "").split())[:MAX_MESSAGE_CHARS]
    hints_in = getattr(verdict, "hints", None) or {}
    hints: Dict[str, Any] = {
        "language": language if language in ("en", "it") else "en",
        "writes_allowed": bool(verdict.writes_allowed),
        "write_suspected": bool(verdict.write_suspected),
        "attachment_present": bool(attachment_present),
        "workflow_context_present": bool(workflow_context_present),
        "pending_confirmation_present": bool(pending_confirmation_present),
    }
    if hints_in.get("engine_topic"):
        hints["engine_topic"] = hints_in["engine_topic"]
    if hints_in.get("ambiguity_class"):
        hints["ambiguity_class"] = hints_in["ambiguity_class"]
    if previous is not None:
        planes, families = previous
        if planes:
            hints["previous_planes"] = sorted(set(planes))
        if families:
            hints["previous_families"] = sorted(set(families))
    catalog = {"families": [dict(f) for f in catalog_payload["families"]]}
    request = {
        "schema_version": "3", "prompt_id": "retriva-intent-classification",
        "prompt_version": "3", "message": normalized or " ",
        "hints": hints, "catalog": catalog,
        "purpose": PURPOSE, "correlation_id": (correlation_id or "x")[:128],
    }
    cards = catalog_payload.get("kb_cards")
    if cards:
        fixed = len(json.dumps(request, ensure_ascii=True).encode("utf-8"))
        fitted = fit_kb_cards(cards, fixed_bytes=fixed,
                              limit=V3_MAX_REQUEST_BYTES)
        if fitted is not None:
            request["catalog"]["kb_cards"] = [dict(c) for c in fitted]
    return request


# --- transport -------------------------------------------------------------------

class CoreEndpointRouterV3:
    """The production transport: Core's ``/v1/intent/classification`` on
    the ``plane-v3`` lane, with the dedicated service credential and the
    accepted purpose marker.  No provider, model, endpoint, region or
    credential field is request-selectable."""

    def __init__(self, *, service_auth_token: str = "",
                 timeout_seconds: float = 12.0) -> None:
        self._token = service_auth_token
        self._timeout = timeout_seconds

    async def classify(self, request: Dict[str, Any]) -> Dict[str, Any]:
        import httpx
        from retriva_gateway.config import settings
        from retriva_gateway.core.client import core_client

        token = self._token or (
            settings.AGENT_INTENT_CLASSIFIER_SERVICE_AUTH_TOKEN or "")
        if not token:
            raise RouterV3Error("router_unavailable")
        url = (f"{core_client.chat_base_url.rstrip('/')}"
               f"/v1/intent/classification")
        headers = {
            "X-Service-Token": token,
            "X-Retriva-Internal-Purpose": PURPOSE,
            LANE_HEADER: LANE_PLANE_V3,
            "X-Correlation-ID": request.get("correlation_id", ""),
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(
                    timeout=float(self._timeout)) as client:
                response = await client.post(
                    url, content=json.dumps(request).encode("utf-8"),
                    headers=headers)
        except httpx.TimeoutException:
            raise RouterV3Error("router_timeout") from None
        except httpx.TransportError:
            raise RouterV3Error("router_unavailable") from None
        if response.status_code >= 400:
            raise RouterV3Error("router_unavailable")
        try:
            return response.json()
        except Exception:  # noqa: BLE001
            raise RouterV3Error("router_invalid_output") from None


# --- KB cards (§7.2) -------------------------------------------------------------

KB_CARD_TTL_SECONDS = 300.0
_kb_card_cache: Dict[Tuple[str, ...], Tuple[float, Optional[Tuple[dict, ...]]]] = {}


async def kb_cards_for(kb_ids, *, fetch: Optional[Callable[[], Awaitable[Dict]]] = None,
                       clock: Callable[[], float] = time.monotonic
                       ) -> Optional[Tuple[dict, ...]]:
    """Positional, bounded KB cards (names and descriptions only; never a
    KB id) for the request's KBs, cached per selection.  ``None`` when the
    registry cannot be read or no KB has metadata: the router then sees
    the generic KB description and still runs."""
    from retriva_gateway.core.routing.kb_card import build_kb_card
    key = tuple(kb_ids or ())
    now = clock()
    hit = _kb_card_cache.get(key)
    if hit is not None and now - hit[0] < KB_CARD_TTL_SECONDS:
        return hit[1]
    try:
        if fetch is None:
            from retriva_gateway.core.client import core_client
            fetch = core_client.list_kbs
        listing = await fetch()
        metadata = {}
        for item in (listing or {}).get("kbs", []):
            kb_id = item.get("kb_id") or item.get("id")
            if kb_id:
                metadata[kb_id] = {"name": item.get("name"),
                                   "description": item.get("description")}
        card = build_kb_card(key, metadata)
        cards = card.kb_cards or None
    except Exception:  # noqa: BLE001 — a registry failure degrades
        cards = None
    _kb_card_cache[key] = (now, cards)
    if len(_kb_card_cache) > 256:
        _kb_card_cache.pop(next(iter(_kb_card_cache)))
    return cards


def reset_kb_card_cache_for_tests() -> None:
    _kb_card_cache.clear()


# --- the call --------------------------------------------------------------------

async def call_router_v3(request: Dict[str, Any], *, transport,
                         catalog_families, attachment_present: bool,
                         clock: Callable[[], float] = time.perf_counter
                         ) -> V3Outcome:
    """One router call.  Never raises: a failure is a closed category.
    The confidence threshold is applied by the caller (plane resolution)."""
    started = clock()
    try:
        payload = await transport.classify(request)
    except RouterV3Error as exc:
        return V3Outcome(None, exc.category, clock() - started)
    except asyncio.TimeoutError:
        return V3Outcome(None, "router_timeout", clock() - started)
    except Exception:  # noqa: BLE001 — fail closed, no detail
        return V3Outcome(None, "router_unavailable", clock() - started)
    latency = clock() - started
    try:
        decision = parse_decision_v3(
            payload, catalog_families=catalog_families,
            attachment_present=attachment_present)
    except RouterV3Rejected as exc:
        return V3Outcome(None, _REJECT_TO_FAILURE.get(
            exc.category, "router_invalid_output"), latency)
    return V3Outcome(decision, None, latency)


# --- shadow (§8.4) -----------------------------------------------------------------

@dataclass(frozen=True)
class ShadowRecordV3:
    """Content-free: ids are correlation ids, everything else is closed."""

    correlation_id: str
    safety_class: str
    served: str                       # what the unchanged path served
    planes: Tuple[str, ...]
    families: Tuple[str, ...]
    confidence: Optional[float]
    write_requested: Optional[bool]
    clarify: Optional[bool]
    failure: Optional[str]
    latency_seconds: float


class ShadowRingV3:
    """Bounded ring of shadow records (default 256)."""

    def __init__(self, capacity: int = 256) -> None:
        self._records: Deque[ShadowRecordV3] = deque(maxlen=capacity)
        self._lock = threading.Lock()

    def add(self, record: ShadowRecordV3) -> None:
        with self._lock:
            self._records.append(record)

    def snapshot(self) -> List[ShadowRecordV3]:
        with self._lock:
            return list(self._records)

    def clear(self) -> None:
        with self._lock:
            self._records.clear()


_ring = ShadowRingV3()


def shadow_ring_v3() -> ShadowRingV3:
    return _ring


class ShadowDispatcher:
    """Fire-and-forget shadow calls: at most ``max_in_flight`` at a time
    (extra turns are dropped, never queued), nothing awaited by the
    request, nothing raised into it."""

    def __init__(self, *, max_in_flight: int = 4,
                 ring: Optional[ShadowRingV3] = None) -> None:
        self._max = max_in_flight
        self._in_flight = 0
        self._ring = ring or _ring
        self.dropped = 0
        self._tasks: set = set()

    def dispatch(self, coro_factory: Callable[[], Awaitable[V3Outcome]], *,
                 correlation_id: str, safety_class: str, served: str
                 ) -> bool:
        if self._in_flight >= self._max:
            self.dropped += 1
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        self._in_flight += 1

        async def run() -> None:
            try:
                outcome = await coro_factory()
                d = outcome.decision
                self._ring.add(ShadowRecordV3(
                    correlation_id=correlation_id,
                    safety_class=safety_class, served=served,
                    planes=tuple(d.planes) if d else (),
                    families=tuple(d.families) if d else (),
                    confidence=d.confidence if d else None,
                    write_requested=d.write_requested if d else None,
                    clarify=d.clarify if d else None,
                    failure=outcome.failure,
                    latency_seconds=outcome.latency_seconds))
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[{correlation_id}] shadow v3 failed "
                               f"error={type(exc).__name__}")
            finally:
                self._in_flight -= 1

        task = loop.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return True


_dispatcher = ShadowDispatcher()


def shadow_dispatcher() -> ShadowDispatcher:
    return _dispatcher
