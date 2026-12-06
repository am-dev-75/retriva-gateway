# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 1, task 1.11 (§7, D-7, D-28): catalog v3, the KB card,
and the plane-tool exclusion from v2 cards."""

from __future__ import annotations

import json
import pytest

from retriva_gateway.agent.tools import (
    ToolDefinition,
    ToolRegistry,
    build_default_tool_registry,
)
from retriva_gateway.config import settings
from retriva_gateway.core.routing.cards import (
    _PLANE_TOOLS,
    catalog_digest,
    derive_cards,
)
from retriva_gateway.core.routing.catalog_v3 import (
    ROUTABLE_EFFECTS,
    ROUTER_FAMILY_MAP_V1,
    build_catalog_v3,
    router_family_for_tool,
)
from retriva_gateway.core.routing.kb_card import (
    KbCardCache,
    build_kb_card,
)


@pytest.fixture(params=[False, True], ids=["049-off", "049-on"])
def presence_flag(request, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED",
                        request.param)
    return request.param


def test_router_families(presence_flag):
    catalog = build_catalog_v3(build_default_tool_registry())
    assert catalog.family_names() == ("ACP", "CAMPAIGN", "ORGANIZATION",
                                      "QUALIFICATION")
    organization = dict((f["family"], f) for f in catalog.families)[
        "ORGANIZATION"]
    names = {t["name"] for t in organization["tools"]}
    assert names == ({"search_organizations",
                      "search_organization_directory"} if presence_flag
                     else {"search_organizations"})


def test_only_routable_cards(presence_flag):
    reg = build_default_tool_registry()
    catalog = build_catalog_v3(reg)
    for family in catalog.families:
        for tool in family["tools"]:
            assert reg.get(tool["name"]).effect in ROUTABLE_EFFECTS
    listed = {t["name"] for f in catalog.families for t in f["tools"]}
    assert "create_campaign" not in listed
    assert "mark_company_addressed" not in listed
    assert "export_campaign_companies" in listed  # SESSION_ARTIFACT (OP-26)


def test_every_v3_router_family_has_a_routable_card(presence_flag):
    catalog = build_catalog_v3(build_default_tool_registry())
    for family in catalog.families:
        assert family["tools"], family["family"]
    assert "COMPANY_IMPORT" not in catalog.family_names()


def test_presence_tool_stays_campaign():
    assert router_family_for_tool(
        "check_addressed_history_presence") == "CAMPAIGN"
    assert router_family_for_tool("search_organizations") == "ORGANIZATION"
    assert ROUTER_FAMILY_MAP_V1["CAMPAIGN"] == "CAMPAIGN"


def test_catalog_digest_is_stable(presence_flag):
    a = build_catalog_v3(build_default_tool_registry())
    b = build_catalog_v3(build_default_tool_registry())
    assert a.digest == b.digest and len(a.digest) == 64


def test_catalog_without_kb_cards_omits_them():
    catalog = build_catalog_v3(build_default_tool_registry(), kb_cards=None)
    assert "kb_cards" not in catalog.payload()
    with_kb = build_catalog_v3(
        build_default_tool_registry(),
        kb_cards=[{"kb_ref": "kb1", "name": "Policies",
                   "description": "x"}])
    assert with_kb.payload()["kb_cards"][0]["kb_ref"] == "kb1"
    assert with_kb.digest != catalog.digest


# ---------------------------------------------------------------------------
# Plane tools are excluded from v2 cards (§7.1)
# ---------------------------------------------------------------------------

async def _noop(args, ctx):
    return {}


def test_plane_tools_declaration_is_closed():
    assert _PLANE_TOOLS == {"search_knowledge_base": "KB"}


def test_v2_digest_unchanged_with_kb_tool_registered():
    base = build_default_tool_registry()
    with_kb = ToolRegistry()
    for name in base.names():
        with_kb.register(base.get(name))
    with_kb.register(ToolDefinition(
        name="search_knowledge_base", description="KB search",
        parameters={"type": "object", "properties": {}, "required": []},
        execute=_noop, effect="READ"))
    assert catalog_digest(derive_cards(with_kb)) == \
        catalog_digest(derive_cards(base))
    assert "search_knowledge_base" not in {
        t["name"] for f in build_catalog_v3(with_kb).families
        for t in f["tools"]}


# ---------------------------------------------------------------------------
# KB card (§7.2)
# ---------------------------------------------------------------------------

def test_kb_card_is_positional_bounded_and_id_free():
    ids = [f"tenant-kb-{i}" for i in range(25)]
    meta = {kb: {"name": f"N{i}" + "x" * 200,
                 "description": "d" * 400} for i, kb in enumerate(ids)}
    card = build_kb_card(ids, meta)
    assert len(card.kb_cards) == 20
    assert [c["kb_ref"] for c in card.kb_cards[:3]] == ["kb1", "kb2", "kb3"]
    for entry in card.kb_cards:
        assert set(entry) == {"kb_ref", "name", "description"}
        assert len(entry["name"]) <= 128
        assert len(entry["description"]) <= 300
    assert "tenant-kb-" not in str(card.kb_cards)


def test_kb_card_covers_only_request_kbs():
    card = build_kb_card(["a"], {"a": {"name": "A", "description": ""},
                                 "b": {"name": "B", "description": ""}})
    assert [c["name"] for c in card.kb_cards] == ["A"]


def test_kb_card_cache_ttl_and_failure():
    calls, now = [], [0.0]

    def fetch(ids):
        calls.append(ids)
        return {"a": {"name": "A", "description": "docs"}}

    cache = KbCardCache(fetch, ttl=300, clock=lambda: now[0])
    first = cache.get(["a"])
    cache.get(["a"])
    assert len(calls) == 1
    now[0] = 301.0
    cache.get(["a"])
    assert len(calls) == 2
    assert first.unavailable is False

    def broken(ids):
        raise RuntimeError("registry down")
    failed = KbCardCache(broken).get(["a"])
    assert failed.unavailable is True and failed.kb_cards == ()


# ---------------------------------------------------------------------------
# Spec 050 revision 4 (L-8, L-5)
# ---------------------------------------------------------------------------

def test_kb_card_never_falls_back_to_the_kb_id():
    """L-8: an empty or whitespace-only name becomes a neutral positional
    name, never the real KB id (and never an empty string Core rejects)."""
    from retriva_gateway.core.routing.kb_card import build_kb_card
    card = build_kb_card(["kb-uuid-123", "kb-uuid-456"], {
        "kb-uuid-123": {"name": "", "description": "Policies"},
        "kb-uuid-456": {"name": "   ", "description": None},
    })
    assert [c["name"] for c in card.kb_cards] == [
        "Knowledge base 1", "Knowledge base 2"]
    assert "kb-uuid" not in json.dumps(card.kb_cards)


def test_fit_kb_cards_trims_descriptions_then_drops_cards():
    """L-5: the v3 body stays within Core's v3 byte limit."""
    from retriva_gateway.core.routing.kb_card import (
        V3_MAX_REQUEST_BYTES, fit_kb_cards)
    cards = tuple({"kb_ref": f"kb{i}", "name": "è" * 128,
                   "description": "à" * 300} for i in range(1, 21))
    assert fit_kb_cards(cards, fixed_bytes=1000) == cards
    trimmed = fit_kb_cards(cards, fixed_bytes=V3_MAX_REQUEST_BYTES - 40000)
    assert trimmed is not None
    assert all(len(c["description"]) < 300 for c in trimmed)
    assert [c["kb_ref"] for c in trimmed] == [c["kb_ref"] for c in cards]
    assert fit_kb_cards(cards, fixed_bytes=V3_MAX_REQUEST_BYTES - 100) \
        is None
