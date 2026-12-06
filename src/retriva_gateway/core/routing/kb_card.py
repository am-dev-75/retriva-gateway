# SPDX-License-Identifier: Apache-2.0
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
        position = len(cards) + 1
        # Revision 4 (L-8): never fall back to the real KB id; a KB without
        # a usable name gets a neutral positional name.
        name = _bounded(meta.get("name"), MAX_NAME) or \
            f"Knowledge base {position}"
        cards.append({"kb_ref": f"kb{position}", "name": name,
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


#: Core's v3 lane byte limit (``INTENT_CLASSIFIER_PLANE_V3_MAX_REQUEST_BYTES``).
V3_MAX_REQUEST_BYTES = 65536
_DESCRIPTION_STEPS = (300, 150, 60, 0)


def _json_bytes(value) -> int:
    return len(json.dumps(value, ensure_ascii=True).encode("utf-8"))


def fit_kb_cards(kb_cards: Sequence[dict], *, fixed_bytes: int,
                 limit: int = V3_MAX_REQUEST_BYTES) -> Optional[Tuple[dict, ...]]:
    """Keep the v3 request body within Core's v3 byte limit (revision 4,
    L-5).

    ``fixed_bytes`` is the size of the request without its ``kb_cards``.
    KB-card descriptions are trimmed first (300, 150, 60, then 0
    characters); if the cards still do not fit they are dropped and the
    caller sends ``kb_cards: null`` (the generic KB description).
    """
    for step in _DESCRIPTION_STEPS:
        trimmed = tuple(
            {**card, "description": _bounded(card.get("description"), step)
             if step else ""}
            for card in kb_cards)
        if fixed_bytes + _json_bytes(list(trimmed)) <= limit:
            return trimmed
    return None
