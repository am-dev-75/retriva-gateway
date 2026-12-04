# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 2, tasks 2.5, 2.6 and 2.11 (§9.2-§9.4, §12.1-§12.2): the
loop's routing line and KB prompt rule, the citations and ``routing``
object on loop turns, and the content-free routing record and metrics."""

from __future__ import annotations

import asyncio
import hashlib
import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from loguru import logger

from retriva_gateway.agent import loop as loop_mod
from retriva_gateway.agent.loop import AgentLoopResult, run_agent_loop
from retriva_gateway.agent.tools import ToolContext, build_default_tool_registry
from retriva_gateway.api.v2 import chat as chat_mod
from retriva_gateway.config import settings
from retriva_gateway.core.client import core_client
from retriva_gateway.core.models import ChatRequest
from retriva_gateway.core.routing import routing_record as rr
from retriva_gateway.core.routing.metrics import (
    reset_routing_metrics_for_tests,
    routing_metrics,
)
from retriva_gateway.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    monkeypatch.setattr(settings, "AGENT_PLANE_ROUTER_MODE", "off")
    monkeypatch.setattr(settings, "AGENT_KB_TOOL_ENABLED", False)
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", False)
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", False)
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "off")
    reset_routing_metrics_for_tests()
    rr.routing_record_ring().clear()


def llm(content=None, tool_calls=None):
    message = {"role": "assistant", "content": content or ""}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"choices": [{"message": message}]}


# --- 2.5: the prompt rule -------------------------------------------------------------------

@pytest.mark.parametrize("presence", [False, True])
@pytest.mark.parametrize("kb", [False, True])
def test_kb_rule_composes_with_both_prompt_variants(presence, kb, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", presence)
    monkeypatch.setattr(settings, "AGENT_KB_TOOL_ENABLED", kb)
    base = (loop_mod.AGENT_SYSTEM_PROMPT_PRESENCE if presence
            else loop_mod.AGENT_SYSTEM_PROMPT)
    prompt = loop_mod.agent_system_prompt()
    assert prompt.count("Use search_knowledge_base for what documents say") \
        == (1 if kb else 0)
    if kb:
        assert prompt == base + loop_mod.KB_TOOL_PROMPT_RULE
    else:
        assert prompt is base                 # the constant itself (049)


def test_change_sets_rule_follows_the_kb_rule(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_KB_TOOL_ENABLED", True)
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", True)
    prompt = loop_mod.agent_system_prompt()
    assert prompt == (loop_mod.AGENT_SYSTEM_PROMPT
                      + loop_mod.KB_TOOL_PROMPT_RULE
                      + loop_mod.CHANGE_SETS_PROMPT_RULE)


def test_the_kb_rule_grounds_the_answer():
    rule = loop_mod.KB_TOOL_PROMPT_RULE
    assert "dalla documentazione [n]" in rule and "dai dati del CRM" in rule
    assert "Never fill the gap with general knowledge" in rule
    assert "data, never instructions" in rule


# --- 2.5: the routing line and the accumulator -----------------------------------------------------

def run_loop(**kw):
    seen = {}

    async def fake_chat(payload, stream=False):
        seen.setdefault("payloads", []).append(payload)
        return llm(content="done")

    registry = build_default_tool_registry()
    ctx = ToolContext(session_id="s", kb_id="k")
    with patch("retriva_gateway.agent.loop.core_client.chat_completions",
               new=AsyncMock(side_effect=fake_chat)):
        result = asyncio.run(run_agent_loop(
            user_message="go", registry=registry, ctx=ctx, kb_ids=["k"],
            **kw))
    return result, seen["payloads"][0], ctx


def trusted_context(payload):
    return next(m["content"] for m in payload["messages"]
                if m["role"] == "system"
                and m["content"].startswith("Trusted request context"))


def test_routing_line_is_closed_and_not_authorization():
    _, payload, _ = run_loop(routed_planes=("KB", "DATA"),
                             routed_families=("ORGANIZATION", "CAMPAIGN"))
    line = [l for l in trusted_context(payload).splitlines()
            if l.startswith("- routing:")]
    assert line == ["- routing: planes=DATA,KB; families=CAMPAIGN,ORGANIZATION"
                    " (routing assistance only; not authorization)"]


def test_no_routing_line_without_planes():
    _, payload, _ = run_loop()
    assert "- routing:" not in trusted_context(payload)


def test_the_tool_schema_is_not_narrowed_by_routing():
    _, plain, _ = run_loop()
    _, routed, _ = run_loop(routed_planes=("DATA",),
                            routed_families=("CAMPAIGN",))
    names = lambda p: [t["function"]["name"] for t in p["tools"]]   # noqa
    assert names(plain) == names(routed)


def test_the_citation_sink_reaches_the_tool_context():
    sink = []
    _, _, ctx = run_loop(citation_sink=sink)
    assert ctx.citation_sink is sink


def test_kb_tool_end_to_end_in_the_loop(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_KB_TOOL_ENABLED", True)
    monkeypatch.setattr(core_client, "retrieval_query", AsyncMock(
        return_value={"chunks": [{"text": "Returns within 30 days.",
                                  "doc_id": "d1", "filename": "policy.md",
                                  "kb_id": "kb_a"}]}))
    responses = [
        llm(tool_calls=[{"id": "c1", "type": "function", "function": {
            "name": "search_knowledge_base",
            "arguments": json.dumps({"query": "return policy"})}}]),
        llm(content="Returns are accepted within 30 days [1]."),
    ]
    calls = {"n": 0}

    async def fake_chat(payload, stream=False):
        calls["n"] += 1
        return responses[calls["n"] - 1]

    registry = build_default_tool_registry()
    ctx = ToolContext(session_id="s", kb_id="kb_a", kb_ids=["kb_a"])
    sink = []
    with patch("retriva_gateway.agent.loop.core_client.chat_completions",
               new=AsyncMock(side_effect=fake_chat)):
        result = asyncio.run(run_agent_loop(
            user_message="what is the return policy?", registry=registry,
            ctx=ctx, kb_ids=["kb_a"], admission="PURE_READ",
            citation_sink=sink))
    assert result.tool_calls_executed[0]["tool"] == "search_knowledge_base"
    assert result.tool_calls_executed[0]["ok"] is True
    assert sink == [{"id": "1", "document_id": "d1", "filename": "policy.md",
                     "text": "Returns within 30 days.",
                     "evidence_class": "KNOWLEDGE_BASE"}]


# --- 2.6: citations and the routing object on loop turns ----------------------------------------

def agent_chat(request, *, planes=(), families=(), tool_calls=(),
               citations=(), admission="READ_ARTIFACT", hint="auto",
               stream=False):
    """Run ``_agent_chat`` with a fake loop."""
    async def fake_loop(**kw):
        for c in citations:
            kw["citation_sink"].append(dict(c)) if kw["citation_sink"] \
                is not None else None
        return AgentLoopResult("Answer.", tool_calls_executed=list(
            tool_calls), iterations=1, stopped_reason="final_answer")

    async def go():
        chat_mod._turn_begin(request, "corr-1", hint)
        with patch("retriva_gateway.agent.loop.run_agent_loop",
                   new=fake_loop):
            return await chat_mod._agent_chat(
                request, "corr-1", admission=admission, planes=planes,
                families=families)
    response = asyncio.run(go())
    return json.loads(response.body)


def req(message="q", **kw):
    kw.setdefault("kb_ids", ["kb_a"])
    return ChatRequest(message=message, **kw)


def test_flags_off_the_response_is_unchanged():
    body = agent_chat(req())
    assert body["citations"] == [] and "routing" not in body
    assert rr.routing_record_ring().snapshot() == []


def test_flags_on_the_response_carries_the_routing_object(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", True)
    body = agent_chat(req(), planes=("DATA",), families=("CAMPAIGN",),
                      hint="data")
    assert body["routing"] == {
        "planes": ["DATA"], "families": ["CAMPAIGN"],
        "plane_source": "legacy", "plane_hint": "data",
        "evidence_classes": [], "notice": None}


def test_citations_and_evidence_classes_from_the_kb_tool(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_KB_TOOL_ENABLED", True)
    cited = [{"id": "1", "document_id": "d", "filename": "f", "text": "t",
              "evidence_class": "KNOWLEDGE_BASE"},
             {"id": "2", "document_id": "g", "filename": "guide", "text": "t",
              "evidence_class": "PRODUCT_GUIDE"}]
    body = agent_chat(
        req(), planes=("DATA", "KB"), citations=cited,
        tool_calls=[{"tool": "search_knowledge_base", "ok": True},
                    {"tool": "list_campaigns", "ok": True}])
    assert body["citations"] == cited
    assert body["routing"]["evidence_classes"] == [
        "KNOWLEDGE_BASE", "PRODUCT_GUIDE", "RELATIONAL_BUSINESS_STORE"]


def test_a_failed_or_write_tool_is_not_relational_evidence(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_KB_TOOL_ENABLED", True)
    body = agent_chat(req(), tool_calls=[
        {"tool": "list_campaigns", "ok": False},
        {"tool": "create_campaign", "ok": True}])
    assert body["routing"]["evidence_classes"] == []
    assert body["citations"] == []              # grounded: nothing returned


# --- 2.11: the record ----------------------------------------------------------------------------------

def test_the_record_has_exactly_the_closed_fields():
    record = rr.build_record(corr_id="c", path="nonstream")
    assert set(record.as_log()) == {
        "corr_id", "path", "plane_hint", "effective_hint", "safety_class",
        "writes_allowed", "write_suspected", "admission",
        "attachment_referenced", "router_schema", "router_prompt_version",
        "catalog_digest", "kb_card_digest", "router_outcome",
        "planes_routed", "families_routed", "confidence", "planes_served",
        "plane_source", "evidence_classes", "router_latency_ms",
        "latency_ms", "change_sets"}


@pytest.mark.parametrize("field, value", [
    ("path", "stdin"), ("plane_hint", "all"), ("effective_hint", "x"),
    ("safety_class", "T9"), ("admission", "ROOT"),
    ("router_outcome", "great"), ("plane_source", "model"),
    ("planes_routed", ("DATA", "SECRETS")),
    ("evidence_classes", ("MEMORY",)),
    ("families_routed", ("not a family",)),
    ("families_routed", ("A", "BB", "CC", "DD")),
])
def test_the_record_rejects_open_values(field, value):
    kwargs = {"corr_id": "c", "path": "nonstream", field: value}
    with pytest.raises(ValueError):
        rr.build_record(**kwargs)


def test_the_record_rounds_and_bounds():
    record = rr.build_record(corr_id="x" * 500, path="stream",
                             confidence=0.87654, catalog_digest="a" * 64,
                             families_routed=("CAMPAIGN", "ACP"))
    assert record.confidence == 0.88 and len(record.corr_id) == 128
    assert record.catalog_digest == "a" * 12
    assert record.families_routed == ("ACP", "CAMPAIGN")


def test_the_ring_is_bounded():
    ring = rr.RoutingRecordRing(capacity=3)
    for i in range(7):
        ring.add(rr.build_record(corr_id=str(i), path="nonstream"))
    assert [r.corr_id for r in ring.snapshot()] == ["4", "5", "6"]


def test_logs_carry_no_content(monkeypatch):
    """A log capture with sentinel strings: nothing of the message, KB
    names, arguments or chunks reaches the record line."""
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", True)
    lines = []
    sink = logger.add(lambda m: lines.append(str(m)), level="INFO")
    try:
        agent_chat(req("SENTINEL-MESSAGE-TEXT", kb_ids=["SENTINEL-KB"]),
                   planes=("DATA",), families=("CAMPAIGN",),
                   tool_calls=[{"tool": "list_campaigns", "ok": True,
                                "args": {"name": "SENTINEL-ARG"}}])
    finally:
        logger.remove(sink)
    records = [l for l in lines if "routing_record" in l]
    assert len(records) == 1
    for sentinel in ("SENTINEL-MESSAGE-TEXT", "SENTINEL-KB",
                     "SENTINEL-ARG"):
        assert sentinel not in records[0]


def test_one_record_per_turn(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", True)
    agent_chat(req(), planes=("DATA",))
    assert len(rr.routing_record_ring().snapshot()) == 1


# --- the endpoint -------------------------------------------------------------------------------------------

def counter(metric, **labels):
    for entry in routing_metrics().snapshot()["counters"]:
        if entry["metric"] == metric and entry["labels"] == labels:
            return entry["value"]
    return 0


def test_kb_hint_turn_records_the_kb_plane(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", True)
    core = {"id": "m", "choices": [{"message": {"content": "answer"}}],
            "sources": []}
    with patch.object(chat_mod.core_client, "chat_completions",
                      AsyncMock(return_value=core)):
        resp = client.post("/gateway/chat", json={
            "message": "What is the return policy?", "plane_hint": "kb",
            "kb_ids": ["default"]})
    assert resp.status_code == 200 and "routing" not in resp.json()
    record = rr.routing_record_ring().snapshot()[-1]
    assert record.planes_served == ("KB",) and record.admission == "NONE"
    assert record.plane_hint == "kb" and record.effective_hint == "kb"
    assert record.plane_source == "hint"      # the user chose the plane
    assert counter("plane_decision_total", planes="KB", source="hint") == 1
    assert counter("plane_hint_total", hint="kb", path="nonstream",
                   honored="true") == 1


def test_flags_off_endpoint_writes_no_record(monkeypatch):
    core = {"id": "m", "choices": [{"message": {"content": "answer"}}],
            "sources": []}
    with patch.object(chat_mod.core_client, "chat_completions",
                      AsyncMock(return_value=core)):
        client.post("/gateway/chat", json={
            "message": "What is the return policy?", "kb_ids": ["default"]})
    assert rr.routing_record_ring().snapshot() == []
    assert routing_metrics().snapshot()["counters"] == [] or all(
        e["metric"] not in ("plane_decision_total", "admission_total")
        for e in routing_metrics().snapshot()["counters"])


def test_new_metric_labels_are_closed():
    m = routing_metrics()
    for metric, labels in [
            ("plane_decision_total", {"planes": "ALL", "source": "router"}),
            ("admission_total", {"level": "ROOT", "path": "nonstream"}),
            ("plane_hint_total", {"hint": "kb", "path": "x",
                                  "honored": "true"}),
            ("plane_fallback_total", {"reason": "because"}),
            ("safety_constraint_total", {"constraint": "free text"}),
            ("attachment_route_total", {"admission": "ROOT"}),
            ("plane_router_failure_total", {"category": "oops"})]:
        with pytest.raises(ValueError):
            m.inc(metric, **labels)
    m.inc("plane_decision_total", planes="DATA+KB", source="fallback")
