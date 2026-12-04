# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 2 (§6, §8, §10.3; D-6, D-10, D-16, D-18): the v3 router
call and what the chat endpoint serves in ``shadow`` and ``active`` mode.
The Core transport is faked; nothing leaves the process."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from retriva_gateway.api.v2 import chat as chat_mod
from retriva_gateway.api.v2.chat import (
    _AGENT_SENTINEL,
    _ForcedReadAdmission,
    _PlaneEligible,
    _resolve_plane,
    _run_agent_mode,
)
from retriva_gateway.config import settings
from retriva_gateway.core.models import ChatRequest
from retriva_gateway.core.routing import router_v3 as r3
from retriva_gateway.core.routing.safety import (
    SafetyClass,
    SafetyVerdict,
)

QUESTION = "What is the return policy in the documentation?"
WORKFLOW = "Crea la campagna 2026-ZERO-EU."
COMMAND = "Approva la versione ACP acpver_123."
NEGATED = "Non attivare acpver_2."
CATALOG = {"families": [{"family": "CAMPAIGN", "tools": [
    {"name": "list_campaigns", "description": "List campaigns."}]}]}


def decision(planes=("DATA",), *, confidence=0.9, write=False,
             attachment=False, clarify=False, reason=None, families=()):
    return {"schema_version": "3", "prompt_version": "3",
            "planes": list(planes), "families": list(families),
            "confidence": confidence, "write_requested": write,
            "attachment_referenced": attachment, "clarify": clarify,
            "clarify_reason": reason, "language": "en", "reason_codes": []}


@pytest.fixture(autouse=True)
def active(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "active")
    monkeypatch.setattr(settings, "AGENT_PLANE_ROUTER_MODE", "active")
    monkeypatch.setattr(settings, "AGENT_KB_TOOL_ENABLED", True)
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", False)
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", False)
    monkeypatch.setattr(settings, "AGENT_SEMANTIC_ROUTER_ENABLED", False)
    monkeypatch.setattr(settings, "AGENT_INTENT_CLASSIFIER_ENABLED", False)
    r3.reset_kb_card_cache_for_tests()
    r3.shadow_ring_v3().clear()
    chat_mod._plane_memory_singleton = None


@pytest.fixture
def router(monkeypatch):
    """Fake Core: returns the payload set on ``router.payload``; counts
    calls and keeps the requests."""
    fake = AsyncMock()
    fake.payload = decision()
    fake.requests = []

    async def classify(self, request):
        fake.requests.append(request)
        if isinstance(fake.payload, Exception):
            raise fake.payload
        return fake.payload

    monkeypatch.setattr(r3.CoreEndpointRouterV3, "classify", classify)

    async def no_kbs():
        return {"kbs": [{"kb_id": "cust_0007", "name": "Customer docs",
                         "description": "Policies and manuals"}]}

    monkeypatch.setattr("retriva_gateway.core.client.core_client.list_kbs",
                        no_kbs)
    return fake


def req(message, *, attach=False, session="sess_1", stream=False):
    return ChatRequest(message=message, kb_ids=["cust_0007"],
                       session_id=session, stream=stream,
                       tools_enabled=attach)


def serve(request, corr="corr"):
    outcome = _run_agent_mode(request, corr)
    if isinstance(outcome, _PlaneEligible):
        return asyncio.run(_resolve_plane(request, outcome, corr))
    return outcome


def text(response):
    return json.loads(response.body)["content"]


# --- the request ---------------------------------------------------------------------

def test_request_is_closed_and_content_free(router):
    serve(req(QUESTION))
    body = router.requests[0]
    assert set(body) == {"schema_version", "prompt_id", "prompt_version",
                         "message", "hints", "catalog", "purpose",
                         "correlation_id"}
    assert body["schema_version"] == "3" and body["prompt_version"] == "3"
    assert body["purpose"] == "intent-classification"
    assert body["message"] == QUESTION
    # The untrusted and categorical parts carry no identity (the trusted
    # catalog's tool descriptions are product text, not identity).
    untrusted = json.dumps({k: v for k, v in body.items()
                            if k != "catalog"})
    kb_cards = json.dumps(body["catalog"].get("kb_cards"))
    for forbidden in ("cust_0007", "sess_1", "principal"):
        assert forbidden not in untrusted + kb_cards
    hints = body["hints"]
    assert hints["writes_allowed"] is True
    assert hints["attachment_present"] is False
    kb = body["catalog"].get("kb_cards")
    assert kb and kb[0]["kb_ref"] == "kb1"
    assert kb[0]["name"] == "Customer docs"


def test_router_v3_input_is_message_hints_and_catalog_only(router,
                                                            monkeypatch):
    """Acceptance B.5: exactly the message, the categorical hints of §6.1
    and the catalog; no KB ids (positional kb_ref only), tenant,
    principal, session, attachment, history text or tool results; with no
    KB metadata (OP-7 declined) there are no kb_cards."""
    serve(req("What is the return policy?", attach=False, session="sess_9"))
    body = router.requests[0]
    assert set(body) - {"schema_version", "prompt_id", "prompt_version",
                        "purpose", "correlation_id"} == {
        "message", "hints", "catalog"}
    assert set(body["hints"]) <= {
        "language", "engine_topic", "ambiguity_class", "writes_allowed",
        "write_suspected", "previous_planes", "previous_families",
        "attachment_present", "workflow_context_present",
        "pending_confirmation_present"}
    assert set(body["catalog"]) <= {"families", "kb_cards"}
    for card in body["catalog"]["kb_cards"]:
        assert set(card) == {"kb_ref", "name", "description"}
        assert card["kb_ref"].startswith("kb")
    untrusted = json.dumps({"message": body["message"],
                            "hints": body["hints"],
                            "kb": body["catalog"]["kb_cards"]})
    for forbidden in ("cust_0007", "sess_9", "attachment_id", "tool_result"):
        assert forbidden not in untrusted

    async def no_metadata():
        return {"kbs": []}
    monkeypatch.setattr("retriva_gateway.core.client.core_client.list_kbs",
                        no_metadata)
    r3.reset_kb_card_cache_for_tests()
    serve(req("What is the return policy?"))
    assert "kb_cards" not in router.requests[1]["catalog"]


def test_request_without_kb_metadata_degrades_to_no_cards(router, monkeypatch):
    async def boom():
        raise RuntimeError("registry down")
    monkeypatch.setattr("retriva_gateway.core.client.core_client.list_kbs",
                        boom)
    serve(req(QUESTION))
    assert "kb_cards" not in router.requests[0]["catalog"]


def test_kb_cards_are_cached(router, monkeypatch):
    calls = []

    async def counting():
        calls.append(1)
        return {"kbs": []}
    monkeypatch.setattr("retriva_gateway.core.client.core_client.list_kbs",
                        counting)
    serve(req(QUESTION))
    serve(req(QUESTION))
    assert len(calls) == 1


# --- the call never raises ------------------------------------------------------------

@pytest.mark.parametrize("payload, expected", [
    (r3.RouterV3Error("router_timeout"), "router_timeout"),
    (r3.RouterV3Error("router_unavailable"), "router_unavailable"),
    (RuntimeError("boom"), "router_unavailable"),
    ({"schema_version": "3"}, "router_schema_mismatch"),
    ("not json", "router_schema_mismatch"),
    (decision(families=("NOWHERE",)), "router_unknown_family"),
    (decision(attachment=True), "router_invalid_output"),
])
def test_failures_are_typed_and_never_raise(payload, expected):
    class Fake:
        async def classify(self, request):
            if isinstance(payload, Exception):
                raise payload
            return payload

    outcome = asyncio.run(r3.call_router_v3(
        {"correlation_id": "c"}, transport=Fake(),
        catalog_families=("CAMPAIGN",), attachment_present=False))
    assert outcome.decision is None and outcome.failure == expected


def test_transport_uses_the_v3_lane_and_maps_errors(monkeypatch):
    import httpx
    seen = {}

    class Client:
        def __init__(self, **kw):
            seen["timeout"] = kw.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, content=None, headers=None):
            seen.update(url=url, headers=headers, body=json.loads(content))
            if seen.get("raise"):
                raise seen["raise"]
            return httpx.Response(seen.get("status", 200),
                                  json=decision())

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    transport = r3.CoreEndpointRouterV3(service_auth_token="tok",
                                        timeout_seconds=7)
    out = asyncio.run(transport.classify({"correlation_id": "c1"}))
    assert out["planes"] == ["DATA"]
    assert seen["url"].endswith("/v1/intent/classification")
    assert seen["headers"]["X-Retriva-Classification-Lane"] == "plane-v3"
    assert seen["headers"]["X-Retriva-Internal-Purpose"] == \
        "intent-classification"
    assert seen["headers"]["X-Service-Token"] == "tok"
    assert seen["timeout"] == 7
    seen["raise"] = httpx.ReadTimeout("t")
    with pytest.raises(r3.RouterV3Error) as err:
        asyncio.run(transport.classify({}))
    assert err.value.category == "router_timeout"
    seen["raise"], seen["status"] = None, 503
    with pytest.raises(r3.RouterV3Error) as err:
        asyncio.run(transport.classify({}))
    assert err.value.category == "router_unavailable"
    with pytest.raises(r3.RouterV3Error):                # no credential
        asyncio.run(r3.CoreEndpointRouterV3().classify({}))


# --- active: served outcomes -----------------------------------------------------------

def test_data_plane_runs_the_loop_at_the_read_admission(router):
    router.payload = decision(("DATA",), families=("CAMPAIGN",))
    out = serve(req(QUESTION))
    assert isinstance(out, _ForcedReadAdmission)
    assert out.admission == "READ_ARTIFACT"
    assert out.planes == ("DATA",) and out.families == ("CAMPAIGN",)
    assert out.plane_source == "router"


def test_kb_plane_is_rag_with_no_loop(router):
    router.payload = decision(("KB",))
    assert serve(req(QUESTION)) is None


def test_both_planes_run_the_loop(router):
    router.payload = decision(("DATA", "KB"))
    out = serve(req(QUESTION))
    assert isinstance(out, _ForcedReadAdmission) and out.planes == (
        "DATA", "KB")


def test_with_change_sets_a_data_turn_may_propose(router, monkeypatch):
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", True)
    router.payload = decision(("DATA",))
    assert serve(req(QUESTION)).admission == "PROPOSE"


@pytest.mark.parametrize("reason, needle", [
    ("OUT_OF_SCOPE", "outside what I can do"),
    ("AMBIGUOUS_ENTITY", "which company"),
    ("UNSUPPORTED_FORMAT", "not supported"),
    ("AMBIGUOUS_PLANE", "which source"),
])
def test_clarify_serves_the_closed_capability_text(router, reason, needle):
    router.payload = decision((), clarify=True, reason=reason)
    out = serve(req(QUESTION))
    assert needle in text(out)
    assert QUESTION not in text(out)


def test_write_requested_without_an_operation_is_closed(router):
    router.payload = decision(("DATA",), write=True)
    assert "seems to change CRM data" in text(serve(req(QUESTION)))
    router.payload = decision(("DATA",), write=True)
    chat_mod.settings.CHANGE_SETS_ENABLED = True
    try:
        out = serve(req(QUESTION))
    finally:
        chat_mod.settings.CHANGE_SETS_ENABLED = False
    assert isinstance(out, _ForcedReadAdmission)
    assert out.admission == "PROPOSE"


def test_below_threshold_and_failure_give_the_read_fallback(router):
    router.payload = decision(("KB",), confidence=0.2)
    out = serve(req(QUESTION))
    assert isinstance(out, _ForcedReadAdmission)
    assert out.admission == "READ_ARTIFACT" and out.planes == ("DATA", "KB")
    assert out.plane_source == "fallback"
    router.payload = r3.RouterV3Error("router_timeout")
    out = serve(req(QUESTION))
    assert out.admission == "READ_ARTIFACT"


def test_threshold_is_the_setting(router, monkeypatch):
    router.payload = decision(("KB",), confidence=0.7)
    assert serve(req(QUESTION)) is None                     # 0.7 >= 0.60
    monkeypatch.setattr(settings, "AGENT_PLANE_ROUTER_MIN_CONFIDENCE", 0.9)
    assert serve(req(QUESTION)) is not None                 # 0.7 < 0.90


def test_vetoed_turn_is_pure_read(router):
    router.payload = decision(("DATA",))
    out = serve(req(NEGATED))
    assert isinstance(out, _ForcedReadAdmission)
    assert out.admission == "PURE_READ"


def test_commands_make_no_router_call(router):
    out = serve(req(COMMAND))
    assert router.requests == []
    assert out is _AGENT_SENTINEL or hasattr(out, "claimed") or \
        hasattr(out, "body")


def test_workflow_turn_is_narrowed_only_by_a_confident_kb(router):
    router.payload = decision(("KB",))
    assert serve(req(WORKFLOW)) is None                     # RAG
    router.payload = decision(("DATA",))
    assert serve(req(WORKFLOW)) is _AGENT_SENTINEL          # FULL kept
    router.payload = decision(("KB",), confidence=0.1)
    assert serve(req(WORKFLOW)) is _AGENT_SENTINEL
    router.payload = r3.RouterV3Error("router_unavailable")
    assert serve(req(WORKFLOW)) is _AGENT_SENTINEL


def test_one_router_call_per_turn(router):
    for message in (QUESTION, WORKFLOW, NEGATED):
        router.requests.clear()
        serve(req(message))
        assert len(router.requests) <= 1


# --- attachment turns (§10.3) --------------------------------------------------------------

def test_attachment_not_referenced_is_served_like_a_plain_turn(router):
    router.payload = decision(("KB",), attachment=False)
    assert serve(req(QUESTION, attach=True)) is None
    assert router.requests[0]["hints"]["attachment_present"] is True


def test_attachment_referenced_or_failure_keeps_full(router):
    router.payload = decision(("DATA",), attachment=True)
    assert serve(req("Qualifica le aziende del file allegato.",
                     attach=True)) is _AGENT_SENTINEL
    router.payload = r3.RouterV3Error("router_timeout")
    assert serve(req(QUESTION, attach=True)) is _AGENT_SENTINEL


def test_attachment_vetoed_and_commands_make_no_call(router):
    assert serve(req(NEGATED, attach=True)).admission == "PURE_READ"
    serve(req(COMMAND, attach=True))
    assert router.requests == []


# --- plane memory (D-18) ---------------------------------------------------------------------

def test_served_planes_are_remembered_per_session(router):
    router.payload = decision(("DATA",), families=("CAMPAIGN",))
    serve(req(QUESTION, session="sess_a"))
    router.payload = decision(("DATA",))
    serve(req("Quante aziende ha la campagna?", session="sess_a"))
    hints = router.requests[1]["hints"]
    assert hints["previous_planes"] == ["DATA"]
    assert hints["previous_families"] == ["CAMPAIGN"]
    serve(req(QUESTION, session="sess_b"))                  # another session
    assert "previous_planes" not in router.requests[2]["hints"]
    serve(req(QUESTION, session=None))                       # no session
    assert "previous_planes" not in router.requests[3]["hints"]


# --- shadow (§8.4) ----------------------------------------------------------------------------

def run_shadow(message, payload, router):
    router.payload = payload

    async def go():
        outcome = _run_agent_mode(req(message), "corr-shadow")
        for _ in range(50):
            await asyncio.sleep(0)
        return outcome
    return asyncio.run(go())


def test_shadow_never_changes_what_is_served(router, monkeypatch):
    served = {}
    for mode in ("off", "shadow"):
        monkeypatch.setattr(settings, "AGENT_PLANE_ROUTER_MODE", mode)
        monkeypatch.setattr(settings, "AGENT_KB_TOOL_ENABLED", True)
        for message in (QUESTION, WORKFLOW, COMMAND, NEGATED):
            out = run_shadow(message, decision(("KB",)), router)
            served[(mode, message)] = type(out).__name__
    for message in (QUESTION, WORKFLOW, COMMAND, NEGATED):
        assert served[("off", message)] == served[("shadow", message)]


def test_shadow_records_a_content_free_ring_entry(router, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_PLANE_ROUTER_MODE", "shadow")
    run_shadow(QUESTION, decision(("KB",), confidence=0.8), router)
    records = r3.shadow_ring_v3().snapshot()
    assert len(records) == 1
    record = records[0]
    assert record.correlation_id == "corr-shadow"
    assert record.planes == ("KB",) and record.confidence == 0.8
    assert record.failure is None and record.latency_seconds >= 0
    assert QUESTION not in repr(record)


def test_shadow_records_failures_and_skips_unneeded_turns(router,
                                                          monkeypatch):
    monkeypatch.setattr(settings, "AGENT_PLANE_ROUTER_MODE", "shadow")
    run_shadow(QUESTION, r3.RouterV3Error("router_timeout"), router)
    assert r3.shadow_ring_v3().snapshot()[0].failure == "router_timeout"
    router.requests.clear()
    run_shadow(COMMAND, decision(), router)           # T1a: no call
    assert router.requests == []


def test_shadow_dispatch_is_bounded_and_never_raises():
    ring = r3.ShadowRingV3(capacity=2)
    dispatcher = r3.ShadowDispatcher(max_in_flight=1, ring=ring)
    gate = asyncio.Event

    async def go():
        release = gate()

        async def slow():
            await release.wait()
            return r3.V3Outcome(None, "router_timeout", 0.1)

        assert dispatcher.dispatch(slow, correlation_id="a",
                                   safety_class="NON_TERMINAL",
                                   served="RAG") is True
        assert dispatcher.dispatch(slow, correlation_id="b",
                                   safety_class="NON_TERMINAL",
                                   served="RAG") is False      # dropped
        release.set()
        for _ in range(20):
            await asyncio.sleep(0)

        async def boom():
            raise RuntimeError("x")
        dispatcher.dispatch(boom, correlation_id="c",
                            safety_class="NON_TERMINAL", served="RAG")
        for _ in range(20):
            await asyncio.sleep(0)

    asyncio.run(go())
    assert dispatcher.dropped == 1
    assert [r.correlation_id for r in ring.snapshot()] == ["a"]


def test_ring_is_bounded():
    ring = r3.ShadowRingV3(capacity=3)
    for i in range(10):
        ring.add(r3.ShadowRecordV3(str(i), "NON_TERMINAL", "RAG", (), (),
                                   None, None, None, None, 0.0))
    assert [r.correlation_id for r in ring.snapshot()] == ["7", "8", "9"]


# --- off ---------------------------------------------------------------------------------------

def test_mode_off_never_calls_the_router(router, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_PLANE_ROUTER_MODE", "off")
    for message in (QUESTION, WORKFLOW, COMMAND):
        _run_agent_mode(req(message), "corr")
    assert router.requests == []


def test_verdict_type_used_by_resolution_is_a_safety_verdict(router):
    out = _run_agent_mode(req(QUESTION), "corr")
    assert isinstance(out, _PlaneEligible)
    assert isinstance(out.verdict, SafetyVerdict)
    assert out.verdict.safety_class is SafetyClass.NON_TERMINAL
