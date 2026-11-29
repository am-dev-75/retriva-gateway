"""KB card for the plane router (Spec 050 §7.2; OP-7 approved).

Pure builder plus a small TTL cache with an injected fetcher and clock
(no network in this module).  The card covers ONLY the request's
``kb_ids``, under positional aliases (``kb1``, ``kb2``, ...): real KB ids
never reach the router.  It carries only the admin-authored KB name and
description: no document titles, chunks or content (§29, §33; OP-6).
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Callable, Dict, Mapping, Optional, Sequence, Tuple

MAX_KB_CARDS = 20
MAX_NAME = 128
MAX_DESCRIPTION = 300
CACHE_TTL_SECONDS = 300.0


def _bounded(text: Optional[str], limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


@dataclass(frozen=True)
class KbCard:
    kb_cards: Tuple[dict, ...]
    unavailable: bool
    digest: str


def build_kb_card(kb_ids: Sequence[str],
                  metadata: Mapping[str, Mapping[str, Optional[str]]]
                  ) -> KbCard:
    """Positional, bounded KB card for the request's ``kb_ids``.

    ``metadata`` maps a KB id to ``{"name", "description"}``.  KBs without
    metadata are skipped; at most 20 entries, names ≤ 128 and descriptions
    ≤ 300 characters.
    """
    cards = []
    for kb_id in kb_ids:
        if len(cards) >= MAX_KB_CARDS:
            break
        meta = metadata.get(kb_id)
        if not meta:
            continue
        name = _bounded(meta.get("name") or kb_id, MAX_NAME)
        cards.append({"kb_ref": f"kb{len(cards) + 1}", "name": name,
                      "description": _bounded(meta.get("description"),
                                              MAX_DESCRIPTION)})
    digest = hashlib.sha256(json.dumps(cards, sort_keys=True,
                                       ensure_ascii=True).encode(
        "utf-8")).hexdigest()
    return KbCard(kb_cards=tuple(cards), unavailable=False, digest=digest)


class KbCardCache:
    """Per-process cache keyed by the request's ``kb_ids`` (300 s TTL).

    A registry failure yields an empty card with ``unavailable=True``; the
    router still runs and KB stays a valid plane.
    """

    def __init__(self, fetch: Callable[[Sequence[str]], Mapping],
                 *, ttl: float = CACHE_TTL_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._fetch = fetch
        self._ttl = float(ttl)
        self._clock = clock
        self._entries: Dict[Tuple[str, ...], Tuple[float, KbCard]] = {}

    def get(self, kb_ids: Sequence[str]) -> KbCard:
        key = tuple(kb_ids)
        now = self._clock()
        hit = self._entries.get(key)
        if hit is not None and now - hit[0] < self._ttl:
            return hit[1]
        try:
            card = build_kb_card(key, self._fetch(key))
        except Exception:  # noqa: BLE001 — a registry failure degrades
            return KbCard(kb_cards=(), unavailable=True,
                          digest=hashlib.sha256(b"[]").hexdigest())
        self._entries[key] = (now, card)
        return card
