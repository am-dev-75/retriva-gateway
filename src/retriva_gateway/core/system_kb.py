# SPDX-License-Identifier: Apache-2.0
"""The system product-guide KB at the gateway (Spec 051 §10; ADR-050).

Core is the authority for read-only enforcement.  The gateway mirrors the
refusals before calling Core, so the WebUI gets the same typed error even
with a stale list, and tells Spec 050's effective KB selection whether the
guide exists in the request's collection.

KB membership of a document is client-supplied ``user_metadata.kb_ids``
(and the legacy ``kb_id``), so every KB id a request names is checked, not
only an explicit ``kb_id``.
"""

from __future__ import annotations

import re
import threading
import time
from collections import Counter
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

from fastapi import HTTPException, status

SYSTEM_KB_ID = "retriva-product-guide"
SYSTEM_KB_NAME = "Retriva — guida del prodotto / product guide"
READ_ONLY_CODE = "system_kb_read_only"
RESERVED_IDENTITY_CODE = "reserved_kb_identity"
_READ_ONLY_MESSAGE = "The Retriva product guide is read-only."

_lock = threading.Lock()
_counters: Counter = Counter()


def counters() -> Dict[str, int]:
    """In-process counters: ``refusal:<route>`` and
    ``system_kb_missing_total:<reason>``."""
    with _lock:
        return dict(_counters)


def _count(key: str) -> None:
    with _lock:
        _counters[key] += 1


def is_system_kb(core_kb: Mapping[str, Any]) -> bool:
    """A Core ``KBResponse`` dict for the system KB."""
    settings = core_kb.get("settings") or {}
    return (core_kb.get("kb_id") == SYSTEM_KB_ID
            or settings.get("system") is True)


def kb_ids_named(kb_id: Optional[str] = None,
                 metadata: Optional[Mapping[str, Any]] = None) -> List[str]:
    out: List[str] = [kb_id] if kb_id else []
    for key in ("kb_ids", "kb_id"):
        value = (metadata or {}).get(key)
        if isinstance(value, str) and value:
            out.append(value)
        elif isinstance(value, list):
            out.extend(v for v in value if isinstance(v, str) and v)
    return out


def refuse_read_only(route: str) -> None:
    _count(f"refusal:{route}")
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": READ_ONLY_CODE, "message": _READ_ONLY_MESSAGE})


def refuse_if_targets_system_kb(route: str, kb_ids: Iterable[str]) -> None:
    if SYSTEM_KB_ID in set(kb_ids):
        refuse_read_only(route)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")


def refuse_reserved_identity(kb_id: Optional[str], name: Optional[str]) -> None:
    reserved = (kb_id == SYSTEM_KB_ID
                or (name or "").strip().casefold() == SYSTEM_KB_NAME.casefold()
                or (bool(name) and _slug(name) == SYSTEM_KB_ID))
    if reserved:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": RESERVED_IDENTITY_CODE,
                    "message": "This knowledge base name is reserved."})


class SystemKbPresence:
    """Whether the system KB exists in a collection (Spec 051 §10).

    Cached per collection for ``ttl`` seconds.  A missing KB, or a Core
    failure, means "absent": Spec 050 then omits it from the effective
    selection and ``system_kb_missing_total{reason}`` is incremented.
    """

    def __init__(self, fetch: Callable[[], Any], *, ttl: float = 300.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._fetch = fetch
        self._ttl = float(ttl)
        self._clock = clock
        self._cache: Dict[str, tuple] = {}

    async def present(self, collection: str) -> bool:
        now = self._clock()
        hit = self._cache.get(collection)
        if hit is not None and now - hit[0] < self._ttl:
            return hit[1]
        try:
            core_kb = await self._fetch()
            found = bool(core_kb) and is_system_kb(core_kb)
            reason = None if found else "missing"
        except Exception as exc:  # noqa: BLE001 — absence is the safe answer
            status_code = getattr(getattr(exc, "response", None),
                                  "status_code", None)
            found = False
            reason = "missing" if status_code == 404 else "unavailable"
        if reason:
            _count(f"system_kb_missing_total:{reason}")
        self._cache[collection] = (now, found)
        return found


# ---------------------------------------------------------------------------
# Spec 050 revision 5 (§7.5, D-37): the effective KB selection.
# ---------------------------------------------------------------------------

def effective_kb_ids(request_kb_ids: Optional[Iterable[str]]) -> List[str]:
    """The operator-managed system KB first, then the request's KBs
    without duplicates (§7.5).  A request cannot remove it.  With
    ``AGENT_SYSTEM_KB_ID`` empty (the default) the request's own list is
    returned, which is exactly today's behavior."""
    from retriva_gateway.config import settings
    system = (settings.AGENT_SYSTEM_KB_ID or "").strip()
    ids = [k for k in (request_kb_ids or []) if k]
    if not system:
        return ids
    return [system] + [k for k in ids if k != system]


def rag_kb_ids(request_kb_ids: Optional[Iterable[str]]) -> List[str]:
    """The KB list plain RAG forwards: the effective selection for a
    non-empty request selection; an empty selection keeps today's meaning
    (no KB filter), so the system KB never narrows an existing search."""
    ids = list(request_kb_ids or [])
    return effective_kb_ids(ids) if ids else ids
