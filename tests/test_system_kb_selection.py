# SPDX-License-Identifier: Apache-2.0
"""Spec 050 revision 5, tasks 2.R5.2-2.R5.4 (§7.5, D-37): the effective KB
selection.  The operator-managed system product-guide KB is always
searched, first, and a client cannot remove it; with it unset every path
is today's."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from retriva_gateway.agent.tools import ToolContext, build_default_tool_registry
from retriva_gateway.api.v2 import chat as chat_mod
from retriva_gateway.config import settings
from retriva_gateway.core.client import core_client
from retriva_gateway.core.models import ChatRequest
from retriva_gateway.core.routing import router_v3 as r3
from retriva_gateway.core.system_kb import (
    SYSTEM_KB_ID,
    effective_kb_ids,
    rag_kb_ids,
)
from retriva_gateway.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def base(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    monkeypatch.setattr(settings, "AGENT_KB_TOOL_ENABLED", True)
    monkeypatch.setattr(settings, "AGENT_PLANE_ROUTER_MODE", "off")
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "off")
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", False)
    r3.reset_kb_card_cache_for_tests()


@pytest.fixture
def system(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_SYSTEM_KB_ID", SYSTEM_KB_ID)


# --- the helpers ----------------------------------------------------------------------------

def test_unset_means_todays_lists():
    assert effective_kb_ids(["a", "b"]) == ["a", "b"]
    assert effective_kb_ids([]) == [] and effective_kb_ids(None) == []
    assert rag_kb_ids(["a"]) == ["a"] and rag_kb_ids([]) == []


@pytest.mark.parametrize("requested, expected", [
    (["a", "b"], [SYSTEM_KB_ID, "a", "b"]),
    ([], [SYSTEM_KB_ID]),                      # the system KB alone
    ([SYSTEM_KB_ID], [SYSTEM_KB_ID]),
    (["a", SYSTEM_KB_ID, "b"], [SYSTEM_KB_ID, "a", "b"]),   # first, no dup
    (["a", "a"], [SYSTEM_KB_ID, "a", "a"]),                 # only the system
])
def test_effective_selection(system, requested, expected):
    got = effective_kb_ids(requested)
    # The request's own duplicates are not our business; the system KB
    # appears exactly once, first.
    assert got[0] == SYSTEM_KB_ID and got.count(SYSTEM_KB_ID) == 1
    assert [k for k in got if k != SYSTEM_KB_ID] == [
        k for k in requested if k != SYSTEM_KB_ID]


def test_a_client_cannot_remove_it(system):
    for requested in (["a"], ["x", "y"], ["a", "b", "c"]):
        assert SYSTEM_KB_ID in effective_kb_ids(requested)


def test_rag_keeps_an_empty_selection_as_it_is(system):
    assert rag_kb_ids([]) == []                    # no KB filter, as today
    assert rag_kb_ids(["a"]) == [SYSTEM_KB_ID, "a"]


# --- plain RAG ------------------------------------------------------------------------------------

def rag_payload(kb_ids):
    core = {"id": "m", "choices": [{"message": {"content": "x"}}],
            "sources": []}
    fake = AsyncMock(return_value=core)
    with patch.object(chat_mod.core_client, "chat_completions", fake):
        resp = client.post("/gateway/chat", json={
            "message": "What is the return policy?", "kb_ids": kb_ids})
    assert resp.status_code == 200
    return fake.await_args.args[0]["kb_ids"]


def test_plain_rag_forwards_the_effective_selection(system):
    assert rag_payload(["cust"]) == [SYSTEM_KB_ID, "cust"]
    assert rag_payload([]) == []


def test_plain_rag_is_unchanged_when_unset():
    assert rag_payload(["cust"]) == ["cust"]
    assert rag_payload([]) == []


# --- the KB tool --------------------------------------------------------------------------------------

def search(kb_ids, args=None, system_kb=SYSTEM_KB_ID, monkeypatch=None):
    tool = build_default_tool_registry().get("search_knowledge_base")
    ctx = ToolContext(session_id="s", kb_id="k", kb_ids=kb_ids,
                      system_kb_id=system_kb, citation_sink=[])
    out = asyncio.run(tool.execute(args or {"query": "q"}, ctx))
    return out, ctx


def test_the_tool_searches_the_system_kb_alone_for_an_empty_selection(
        system, monkeypatch):
    core = AsyncMock(return_value={"chunks": [{
        "text": "How to upload.", "doc_id": "g1", "filename": "upload.md",
        "kb_id": SYSTEM_KB_ID}]})
    monkeypatch.setattr(core_client, "retrieval_query", core)
    ids = effective_kb_ids([])
    out, ctx = search(ids)
    assert core.await_args.args[0]["kb_ids"] == [SYSTEM_KB_ID]
    assert out["status"] == "OK"
    assert ctx.citation_sink[0]["evidence_class"] == "PRODUCT_GUIDE"


def test_the_tool_may_not_search_outside_the_effective_selection(
        system, monkeypatch):
    from retriva_gateway.agent.tools import ToolExecutionError
    monkeypatch.setattr(core_client, "retrieval_query",
                        AsyncMock(return_value={"chunks": []}))
    ids = effective_kb_ids(["cust"])
    search(ids, {"query": "q", "kb_ids": [SYSTEM_KB_ID]})        # allowed
    with pytest.raises(ToolExecutionError):
        search(ids, {"query": "q", "kb_ids": ["other"]})


def test_customer_chunks_are_not_the_product_guide(system, monkeypatch):
    monkeypatch.setattr(core_client, "retrieval_query", AsyncMock(
        return_value={"chunks": [
            {"text": "Customer policy.", "doc_id": "c1",
             "filename": "p.md", "kb_id": "cust"},
            {"text": "Guide text.", "doc_id": "g1", "filename": "g.md",
             "kb_id": SYSTEM_KB_ID}]}))
    _, ctx = search(effective_kb_ids(["cust"]))
    assert [c["evidence_class"] for c in ctx.citation_sink] == [
        "KNOWLEDGE_BASE", "PRODUCT_GUIDE"]


# --- the KB card -----------------------------------------------------------------------------------------

def test_the_kb_card_shows_the_system_kb_first(system, monkeypatch):
    async def listing():
        return {"kbs": [
            {"kb_id": "cust", "name": "Customer docs", "description": "d"},
            {"kb_id": SYSTEM_KB_ID, "name": "Retriva product guide",
             "description": "How Retriva works"}]}
    monkeypatch.setattr(core_client, "list_kbs", listing)
    cards = asyncio.run(r3.kb_cards_for(effective_kb_ids(["cust"])))
    assert [c["kb_ref"] for c in cards] == ["kb1", "kb2"]
    assert cards[0]["name"] == "Retriva product guide"
    assert SYSTEM_KB_ID not in str(cards)                # never a KB id


def test_the_kb_card_is_bounded_to_twenty(system, monkeypatch):
    async def listing():
        return {"kbs": [{"kb_id": f"k{i}", "name": f"KB {i}"}
                        for i in range(30)] + [
            {"kb_id": SYSTEM_KB_ID, "name": "Guide"}]}
    monkeypatch.setattr(core_client, "list_kbs", listing)
    cards = asyncio.run(r3.kb_cards_for(
        effective_kb_ids([f"k{i}" for i in range(30)])))
    assert len(cards) == 20 and cards[0]["name"] == "Guide"


def test_the_router_request_gets_the_system_kb_card_first(system,
                                                          monkeypatch):
    from retriva_gateway.api.v2.chat import _router_v3_outcome
    from retriva_gateway.core.routing.safety import (
        SafetyClass, SafetyVerdict)
    seen = {}

    async def classify(self, request):
        seen["request"] = request
        raise r3.RouterV3Error("router_unavailable")

    async def listing():
        return {"kbs": [
            {"kb_id": SYSTEM_KB_ID, "name": "Guide", "description": "g"},
            {"kb_id": "cust", "name": "Customer", "description": "c"}]}
    monkeypatch.setattr(r3.CoreEndpointRouterV3, "classify", classify)
    monkeypatch.setattr(core_client, "list_kbs", listing)
    request = ChatRequest(message="How do I upload a document?",
                          kb_ids=["cust"])
    verdict = SafetyVerdict(SafetyClass.NON_TERMINAL, True)
    asyncio.run(_router_v3_outcome(request, verdict, "c", attachment=False,
                                   note=False))
    cards = seen["request"]["catalog"]["kb_cards"]
    assert [c["name"] for c in cards] == ["Guide", "Customer"]
    assert cards[0]["kb_ref"] == "kb1"
