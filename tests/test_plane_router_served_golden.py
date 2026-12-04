# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 2, task 2.13 (acceptance §A.3): the served-outcome golden
at the chat endpoint, in v3 ``active`` with a fake router that would
answer ``planes=[KB]`` with confidence 1.0.

For every safety-terminal fixture and the formerly terminal shapes it
asserts the served kind, the loop admission, the response body and the
router call count: zero for T1a, T1b-read, T3 and T4; one for
T1b-workflow and non-terminal turns.  The terminal outcomes must equal
what the unchanged path serves with the plane router off."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from retriva_gateway.api.v2 import chat as chat_mod
from retriva_gateway.config import settings
from retriva_gateway.core.routing import route_non_streaming
from retriva_gateway.core.routing import router_v3 as r3
from retriva_gateway.core.routing.safety import safety_verdict
from retriva_gateway.main import app

client = TestClient(app)

T1A = "Approva la versione ACP acpver_123."
T1A_EN = "Commit the import batch ibth_9c8c4f121c6e49d6"
T1B_READ = "Quante campagne abbiamo fatto nel 2025?"
T1B_WORKFLOW = "Crea la campagna 2026-ZERO-EU."
T3 = "Approva la versione ACP acpver_123 e attiva acpver_124."
T4 = "Attiva l'ACP."
QUESTION = "What is the return policy in the documentation?"
NEGATED = "Non attivare acpver_2."

KB_ANSWER = {"schema_version": "3", "prompt_version": "3",
             "planes": ["KB"], "families": [], "confidence": 1.0,
             "write_requested": False, "attachment_referenced": False,
             "clarify": False, "clarify_reason": None, "language": "en",
             "reason_codes": []}

CLASSES = {T1A: "T1a", T1A_EN: "T1a", T1B_READ: "T1b-read",
           T1B_WORKFLOW: "T1b-workflow", T3: "T3", T4: "T4",
           QUESTION: "non-terminal", NEGATED: "non-terminal"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "active")
    monkeypatch.setattr(settings, "AGENT_KB_TOOL_ENABLED", True)
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", False)
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", False)
    monkeypatch.setattr(settings, "AGENT_SEMANTIC_ROUTER_ENABLED", False)
    monkeypatch.setattr(settings, "AGENT_INTENT_CLASSIFIER_ENABLED", False)
    r3.reset_kb_card_cache_for_tests()


def test_the_fixtures_are_in_the_classes_they_claim():
    for message, cls in CLASSES.items():
        routed = route_non_streaming(message)
        assert safety_verdict(routed, path="auto").safety_class.value == cls


def norm(body):
    """A response body without its clock-based fields."""
    return {k: v for k, v in body.items() if k not in ("id", "timestamp")}


class Served:
    """What the endpoint served for one message."""

    def __init__(self, resp, agent, rag, router_calls):
        self.status = resp.status_code
        self.body = resp.json()
        self.agent_calls = agent
        self.rag_calls = rag
        self.router_calls = router_calls

    @property
    def kind(self):
        if self.status == 409:
            return "REFUSAL"
        if self.agent_calls:
            return "LOOP"
        if self.rag_calls:
            return "RAG"
        return "CLARIFICATION"

    @property
    def admission(self):
        if not self.agent_calls:
            return "NONE"
        return self.agent_calls[0].get("admission") or "FULL"


def serve(message, *, mode, router_planes=("KB",), stream=False,
          monkeypatch=None):
    settings.AGENT_PLANE_ROUTER_MODE = mode
    payload = dict(KB_ANSWER, planes=list(router_planes))
    router = {"n": 0}
    agent = []

    async def classify(self, request):
        router["n"] += 1
        return payload

    async def fake_agent(request, corr_id, **kwargs):
        agent.append(kwargs)
        return JSONResponse(content={"id": "m", "role": "assistant",
                                     "content": "agent", "citations": []})
    rag = AsyncMock(return_value={
        "id": "m", "choices": [{"message": {"content": "rag"}}],
        "sources": []})

    async def no_kbs():
        return {"kbs": []}

    with patch.object(r3.CoreEndpointRouterV3, "classify", classify), \
            patch.object(chat_mod, "_agent_chat", fake_agent), \
            patch.object(chat_mod.core_client, "chat_completions", rag), \
            patch.object(chat_mod.core_client, "list_kbs", no_kbs):
        resp = client.post("/gateway/chat", json={
            "message": message, "kb_ids": ["default"], "stream": stream})
    return Served(resp, agent, rag.await_args_list, router["n"])


@pytest.fixture(autouse=True)
def restore_mode():
    before = settings.AGENT_PLANE_ROUTER_MODE
    yield
    settings.AGENT_PLANE_ROUTER_MODE = before


# --- terminal classes: the router is never consulted and nothing changes ---------------------------

@pytest.mark.parametrize("message", [T1A, T1A_EN, T3, T4])
def test_terminal_outcomes_are_identical_to_the_unchanged_path(message):
    off = serve(message, mode="off")
    active = serve(message, mode="active")
    assert active.router_calls == 0                       # no router call
    assert (active.kind, active.admission) == (off.kind, off.admission)
    assert norm(active.body) == norm(off.body)


def test_t1a_is_the_full_loop():
    out = serve(T1A, mode="active")
    assert (out.kind, out.admission, out.router_calls) == ("LOOP", "FULL", 0)


def test_t4_is_the_closed_clarification_with_no_loop():
    out = serve(T4, mode="active")
    assert out.kind == "CLARIFICATION" and out.router_calls == 0
    assert out.agent_calls == [] and out.rag_calls == []
    assert out.body["content"] and out.body["citations"] == []


def test_t3_multi_intent_is_the_existing_clarification():
    out = serve(T3, mode="active")
    assert out.kind == "CLARIFICATION" and out.router_calls == 0
    assert out.agent_calls == []


def test_t1b_read_is_served_read_artifact_without_the_router():
    out = serve(T1B_READ, mode="active")
    assert (out.kind, out.admission, out.router_calls) == (
        "LOOP", "READ_ARTIFACT", 0)


def test_t5_streaming_refusal_is_unchanged():
    off = serve(T1A_EN, mode="off", stream=True)
    active = serve(T1A_EN, mode="active", stream=True)
    assert active.status == off.status == 409
    assert active.router_calls == 0
    assert active.body["detail"]["code"] == "workflow_stream_unsupported"


# --- one router call -------------------------------------------------------------------------------------

def test_t1b_workflow_keeps_the_loop_unless_a_confident_kb_narrows_it():
    kb = serve(T1B_WORKFLOW, mode="active", router_planes=("KB",))
    assert kb.router_calls == 1 and kb.kind == "RAG"      # the narrowing
    data = serve(T1B_WORKFLOW, mode="active", router_planes=("DATA",))
    assert data.router_calls == 1
    assert (data.kind, data.admission) == ("LOOP", "FULL")


def test_non_terminal_turns_make_exactly_one_call():
    kb = serve(QUESTION, mode="active", router_planes=("KB",))
    assert (kb.kind, kb.router_calls) == ("RAG", 1)
    data = serve(QUESTION, mode="active", router_planes=("DATA",))
    assert (data.kind, data.admission, data.router_calls) == (
        "LOOP", "READ_ARTIFACT", 1)
    negated = serve(NEGATED, mode="active", router_planes=("DATA",))
    assert (negated.kind, negated.admission, negated.router_calls) == (
        "LOOP", "PURE_READ", 1)


def test_a_router_that_would_answer_kb_never_unlocks_a_write():
    """The router can only narrow: a confident KB answer for a command is
    ignored for T1a, so the command keeps its normal path."""
    out = serve(T1A, mode="active", router_planes=("KB",))
    assert out.router_calls == 0
    assert (out.kind, out.admission) == ("LOOP", "FULL")


# --- shadow and off -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("message", [T1A, T1B_READ, T1B_WORKFLOW, T4, T3,
                                     QUESTION, NEGATED])
def test_shadow_serves_exactly_what_off_serves(message):
    off = serve(message, mode="off")
    shadow = serve(message, mode="shadow")
    assert (shadow.kind, shadow.admission) == (off.kind, off.admission)
    assert norm(shadow.body) == norm(off.body)


def test_off_never_calls_the_router():
    for message in (T1A, T1B_WORKFLOW, QUESTION, NEGATED):
        assert serve(message, mode="off").router_calls == 0
