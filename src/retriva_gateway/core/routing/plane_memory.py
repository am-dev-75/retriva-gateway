# SPDX-License-Identifier: Apache-2.0
"""Plane memory, the degraded mode before Spec 042 (Spec 050 §11.1, D-18).

In-process, bounded (2 000 entries), TTL'd (30 minutes), LRU.  Keyed by
``(tenant_id, principal_id, session_id)``, with the principal taken from
the trusted context, never from the request.  It stores categorical
values only (served planes and families): no text, ids or results.  It
is read as the ``previous_planes`` / ``previous_families`` hints for the
v3 router and never authorizes, confirms or resolves anything.  It is
lost on restart; the only effect is a missing hint.
"""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from typing import Callable, Optional, Sequence, Tuple

MAX_ENTRIES = 2000
TTL_SECONDS = 1800.0
RECORD_VERSION = 1
_PLANES = frozenset({"DATA", "KB"})
_FAMILY_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,31}$")
MAX_FAMILIES = 3

Key = Tuple[str, str, str]


class PlaneMemory:
    def __init__(self, *, max_entries: int = MAX_ENTRIES,
                 ttl: float = TTL_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._max = int(max_entries)
        self._ttl = float(ttl)
        self._clock = clock
        self._entries: "OrderedDict[Key, dict]" = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def key(tenant_id: str, principal_id: str, session_id: str) -> Key:
        for part in (tenant_id, principal_id, session_id):
            if not isinstance(part, str) or not part:
                raise ValueError("plane memory key parts are required")
        return (tenant_id, principal_id, session_id)

    def record(self, key: Key, planes: Sequence[str],
               families: Sequence[str]) -> None:
        planes_t = tuple(sorted(set(planes)))
        families_t = tuple(sorted(set(families)))[:MAX_FAMILIES]
        if not set(planes_t) <= _PLANES:
            raise ValueError("plane memory holds categorical planes only")
        for name in families_t:
            if not _FAMILY_RE.match(name):
                raise ValueError("plane memory holds family names only")
        with self._lock:
            self._entries.pop(key, None)
            self._entries[key] = {
                "planes_served": planes_t, "families": families_t,
                "served_at": self._clock(), "record_version": RECORD_VERSION,
            }
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)

    def previous(self, key: Key
                 ) -> Optional[Tuple[Tuple[str, ...], Tuple[str, ...]]]:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if self._clock() - entry["served_at"] >= self._ttl:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return entry["planes_served"], entry["families"]

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)
