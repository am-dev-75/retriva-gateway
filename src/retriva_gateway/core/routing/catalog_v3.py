# SPDX-License-Identifier: Apache-2.0
"""Catalog v3 for the plane router (Spec 050 §7.1, §7.3, D-7, D-28).

Pure: derived from the tool registry (the source of truth) and the
optional KB cards.  The v3 catalog lists only the tools a routed turn can
reach, i.e. the ``READ_ARTIFACT`` set (``READ`` and ``SESSION_ARTIFACT``,
OP-26); command capabilities are reached only through T1 and T2.

Router families come from card families through the closed, versioned
``ROUTER_FAMILY_MAP_V1``.  ``ORGANIZATION`` is split out of ``CAMPAIGN``
for the organization lookup tools; ``COMPANY_IMPORT`` has no read card and
is therefore not a v3 router family (§7.4).  This does not touch
``Topic``, the v2 family enum or ``cards._TOOL_FAMILY_OVERRIDES``.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from retriva_gateway.agent.tool_effects import ToolEffect
from retriva_gateway.core.routing.cards import _PLANE_TOOLS, family_for_tool

ROUTER_FAMILY_MAP_VERSION = "router-family-map-v1"

#: Card family -> router family.  Families absent from the map are not v3
#: router families.
ROUTER_FAMILY_MAP_V1: Dict[str, str] = {
    "ACP": "ACP",
    "QUALIFICATION": "QUALIFICATION",
    "CAMPAIGN": "CAMPAIGN",
    "COMPANY_IMPORT": "COMPANY_IMPORT",
}
#: Tool-level overrides of the router family (D-28).
ROUTER_TOOL_OVERRIDES_V1: Dict[str, str] = {
    "search_organizations": "ORGANIZATION",
    "search_organization_directory": "ORGANIZATION",
}

#: Effects a routed turn can reach (the READ_ARTIFACT set, §5.1).
ROUTABLE_EFFECTS = frozenset({ToolEffect.READ.value,
                              ToolEffect.SESSION_ARTIFACT.value})

MAX_FAMILIES = 16
MAX_TOOLS_PER_FAMILY = 80
MAX_TOOL_NAME = 128
MAX_TOOL_DESCRIPTION = 300


def _bounded(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[:limit - 1] + "…"


def router_family_for_tool(name: str) -> Optional[str]:
    override = ROUTER_TOOL_OVERRIDES_V1.get(name)
    if override is not None:
        return override
    topic = family_for_tool(name)
    if topic is None:
        return None
    return ROUTER_FAMILY_MAP_V1.get(topic.value)


@dataclass(frozen=True)
class CatalogV3:
    families: Tuple[dict, ...]
    kb_cards: Optional[Tuple[dict, ...]]
    digest: str

    def family_names(self) -> Tuple[str, ...]:
        return tuple(f["family"] for f in self.families)

    def payload(self) -> dict:
        body = {"families": [dict(f) for f in self.families]}
        if self.kb_cards is not None:
            body["kb_cards"] = [dict(k) for k in self.kb_cards]
        return body


def build_catalog_v3(registry, *,
                     kb_cards: Optional[Sequence[dict]] = None) -> CatalogV3:
    """Build the v3 catalog from the registry and optional KB cards.

    ``kb_cards`` is ``None`` when the owner declined KB cards (OP-7); the
    Core prompt then describes the KB plane generically.
    """
    grouped: Dict[str, List[dict]] = {}
    for name in registry.names():
        tool = registry.get(name)
        if tool is None or name in _PLANE_TOOLS:
            continue
        if tool.effect not in ROUTABLE_EFFECTS:
            continue
        family = router_family_for_tool(name)
        if family is None:
            continue
        grouped.setdefault(family, []).append({
            "name": _bounded(name, MAX_TOOL_NAME),
            "description": _bounded(tool.description, MAX_TOOL_DESCRIPTION),
        })
    families = tuple(
        {"family": family,
         "tools": sorted(tools, key=lambda t: t["name"])[
             :MAX_TOOLS_PER_FAMILY]}
        for family, tools in sorted(grouped.items()))
    if len(families) > MAX_FAMILIES:
        raise ValueError("catalog v3 exceeds the family bound")
    kb = tuple(dict(k) for k in kb_cards) if kb_cards is not None else None
    body = {"families": [dict(f) for f in families]}
    if kb is not None:
        body["kb_cards"] = [dict(k) for k in kb]
    digest = hashlib.sha256(json.dumps(
        {"map": ROUTER_FAMILY_MAP_VERSION, **body}, sort_keys=True,
        ensure_ascii=True).encode("utf-8")).hexdigest()
    return CatalogV3(families=families, kb_cards=kb, digest=digest)
