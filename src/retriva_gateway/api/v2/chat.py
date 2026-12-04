# Copyright (C) 2026 Andrea Marson (am.dev.75@gmail.com)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse, JSONResponse
from retriva_gateway.core.client import core_client
from retriva_gateway.core.filters import FilterManager
from loguru import logger
from typing import Any, Dict, List, Optional
import contextvars
import datetime
import hashlib
import json
import re
import time

from retriva_gateway.core.models import ChatRequest
from retriva_gateway.core.context import get_correlation_id
from retriva_gateway.config import settings
from retriva_gateway.core.routing.metrics import routing_metrics
from retriva_gateway.core.system_kb import effective_kb_ids, rag_kb_ids

router = APIRouter(tags=["chat"])


def _build_routing_context(request: ChatRequest, corr_id: str):
    """Build the server-only trusted routing context for one turn."""
    from retriva_gateway.core.context import get_principal
    from retriva_gateway.core.routing import (
        TrustedRoutingContext,
        get_workflow_context_registry,
    )
    from retriva_gateway.core.routing.context import WorkflowContextKey

    key = WorkflowContextKey(
        tenant_id=settings.DEFAULT_TENANT_ID,
        session_id=request.session_id or f"sess_{corr_id}",
        kb_id=request.kb_ids[0] if request.kb_ids else "default")
    routing = TrustedRoutingContext(
        registry=get_workflow_context_registry(),
        key=key,
        principal_id=get_principal().id)
    return routing, key


def _run_agent_mode(request: ChatRequest, corr_id: str,
                    hint: str = "auto") -> Optional[JSONResponse]:
    """Decide whether this request should run the tool-calling agent loop.

    Agent mode runs when: tools are enabled in config, the request is
    non-streaming, and EITHER the client explicitly opted in
    (``tools_enabled`` + ``session_id`` — the qualification/import
    surfaces) OR the message matches a deterministic CRM-workflow
    intent (company-intelligence workflows cannot be answered by the
    knowledge-base pipeline; routing them to plain RAG produces the
    generic grounding refusal).  Routing is intent detection only —
    never authorization; the tools and the trusted principal decide
    what may run.

    Spec 001 / ADR-0002 (Phase B): ``AGENT_INTENT_ROUTER_MODE`` selects
    the router.  ``off`` (default, rollback state) keeps the legacy
    single-regex path below with exact legacy behavior, including the
    documented D1-D5 defects.  ``shadow``/``active`` route non-streaming
    messages through the new deterministic pipeline (Phase B subset: no
    classifier until Phase D).  Streaming is NOT handled by the new
    pipeline in Phase B — it keeps the legacy passthrough in every mode
    (the typed 409 arrives in Phase E).
    """
    if not settings.AGENT_TOOLS_ENABLED:
        return None
    if (settings.AGENT_PLANE_HINT_ENABLED
            or settings.AGENT_PLANE_ROUTER_MODE == "active"):
        # Spec 050 §10: hinted turns and attachment turns (``hint`` is the
        # normalized preference; "auto" when the hint flag is off).
        handled = _hinted_route(request, corr_id, hint)
        if handled is not _UNHANDLED:
            return handled
    if request.tools_enabled and request.session_id:
        if request.stream:
            # Agent mode is non-streaming in v1; fall back to plain chat.
            logger.warning(f"[{corr_id}] agent mode requested with stream=True; using plain chat")
            return None
        return _AGENT_SENTINEL
    if getattr(request, "force_deterministic", False):
        # User-facing routing override: run the deterministic safety
        # layer first and keep every terminal outcome; only non-terminal
        # turns are forced onto the Company Intelligence plane.  The
        # override is non-streaming only (streaming keeps its existing
        # policy), so a streaming request falls through below.
        return _forced_agent_route(request, corr_id)
    if request.stream:
        # Spec 001 §Streaming policy (Phase E): mode off bypasses this
        # gate and preserves legacy streaming EXACTLY.  In shadow and
        # active the gate uses the deterministic engine ONLY — never
        # the classifier, never the registry, never the agent loop,
        # never a tool; it never claims a mutation occurred.
        if settings.AGENT_INTENT_ROUTER_MODE == "off":
            return None
        return _stream_gate_response(request, corr_id)
    if settings.AGENT_INTENT_ROUTER_MODE == "off":
        # Legacy router — authoritative path in off (Spec 001 §Activation
        # model); do not reimplement legacy behavior in the new engine.
        from retriva_gateway.core.intent import IntentDetector
        if IntentDetector.is_crm_workflow(
                request.message or "",
                session_key=request.session_id):
            logger.info(
                f"[{corr_id}] Chat routing: CRM workflow intent → "
                f"agent loop")
            return _AGENT_SENTINEL
        return None
    # New deterministic pipeline (shadow/active; Phase B subset +
    # Phase C typed workflow-context participation).
    from retriva_gateway.core.routing import (
        classifier_bypass_reason,
        eligible_for_classification,
        route_non_streaming,
    )
    routing, key = _build_routing_context(request, corr_id)
    routed = route_non_streaming(request.message or "", routing=routing)
    decision = routed.decision
    if settings.AGENT_PLANE_ROUTER_MODE != "off":
        # Spec 050: the plane router (v3).  ``active`` decides the served
        # plane (awaited by the endpoint); ``shadow`` records only and the
        # path below serves exactly what it serves today.
        from retriva_gateway.core.routing.safety import safety_verdict
        verdict = safety_verdict(routed, path="auto")
        if settings.AGENT_PLANE_ROUTER_MODE == "active":
            return _PlaneEligible(routed=routed, verdict=verdict)
        _shadow_v3(request, routed, verdict, corr_id)
    # Spec 040 Phase C: when enabled, the semantic router supersedes the
    # Phase D advisory window on its exact input band.  Safety outcomes
    # and out-of-band turns keep the deterministic behavior below.
    if settings.AGENT_SEMANTIC_ROUTER_ENABLED:
        from retriva_gateway.core.routing.semantic import in_semantic_band
        if in_semantic_band(routed):
            return _SemanticEligible(
                routed=routed, message=request.message or "", key=key)
        routing_metrics().inc("router_bypass_total", reason="out_of_band")
    # Phase D (Spec 001): eligible deterministic ambiguity only, and
    # only when the (advisory, untrusted) classifier is enabled.  The
    # SINGLE authorized call site lives in the endpoint's
    # _resolve_classification (this function stays synchronous); the
    # deterministic result stands unchanged on any classifier failure.
    if (settings.AGENT_INTENT_CLASSIFIER_ENABLED
            and eligible_for_classification(routed)):
        return _ClassifierEligible(
            routed=routed, message=request.message or "", key=key)
    # The classifier is NOT invoked for this turn: the deterministic
    # engine/guard pipeline is authoritative and the message is outside
    # the accepted eligibility window.  Record exactly one highest-
    # precedence closed bypass reason (E-D2).  Mode off never reaches
    # this path (the legacy router above returns first), so the mode_off
    # reason stays reserved for the mode-off invariant and is not emitted
    # here.
    if not settings.AGENT_INTENT_CLASSIFIER_ENABLED:
        routing_metrics().inc(
            "classifier_bypass_total", reason="classifier_disabled")
    else:
        routing_metrics().inc(
            "classifier_bypass_total",
            reason=classifier_bypass_reason(routed))
    if routed.route.value == "AGENT_LOOP":
        logger.info(
            f"[{corr_id}] Chat routing: deterministic pipeline → agent "
            f"loop (intent={decision.intent.value}, "
            f"reasons={[r.value for r in decision.reason_codes]})")
        if routed.claimed is not None or routed.resolved is not None:
            # Phase C: carry the server-only claimed execution context /
            # ordinary resolved reference into the loop admission.
            return _AgentAdmission(
                claimed=routed.claimed, resolved=routed.resolved)
        return _AGENT_SENTINEL
    if routed.route.value == "CLARIFY":
        logger.info(
            f"[{corr_id}] Chat routing: deterministic pipeline → "
            f"clarification (intent={decision.intent.value}, "
            f"reasons={[r.value for r in decision.reason_codes]})")
        return JSONResponse(content={
            "id": f"msg_{datetime.datetime.now().timestamp()}",
            "role": "assistant",
            "content": _localized_clarification(routed, request.message),
            "timestamp": datetime.datetime.now().isoformat(),
            "citations": [],
        })
    return None


def _stream_gate_response(request: ChatRequest, corr_id: str):
    """The deterministic streaming gate (Spec 001 Phase E), engine only:
    never the classifier, never the registry, never the agent loop,
    never a tool.  Returns the typed 409 (7.2), the neutral streamed
    clarification (7.3), or ``None`` for the unchanged cited SSE RAG
    passthrough (7.1 and non-adjacent ambiguity)."""
    from retriva_gateway.core.routing.pipeline import (
        StreamingDecision,
        classify_streaming_message,
    )
    decision, family, engine_result = classify_streaming_message(
        request.message or "")
    if decision is StreamingDecision.REFUSE_STREAM:
        # 7.2: deterministic workflow command over streaming —
        # typed 409, no SSE start, no tool, no execution claim.
        routing_metrics().inc(
            "routing_decision_total", route="REFUSE_STREAM",
            source="deterministic")
        return _streaming_refusal(family, corr_id, request.message)
    if decision is StreamingDecision.STREAM_CLARIFY:
        # 7.3: workflow-adjacent ambiguity — neutral streamed
        # clarification (no classifier call, no retrieval, no
        # tools); the classifier is structurally bypassed here.
        routing_metrics().inc(
            "classifier_bypass_total", reason="streaming")
        routing_metrics().inc(
            "routing_decision_total", route="STREAM_CLARIFY",
            source="deterministic")
        return _streaming_clarification(corr_id, engine_result,
                                        request.message)
    # 7.1 / non-adjacent ambiguity: the unchanged cited SSE RAG
    # passthrough.
    return None


# Sentinel returned by _run_agent_mode when the agent path should run.
_AGENT_SENTINEL = object()

#: Spec 050 (§10): the hinted-plane router did not handle the turn; the
#: existing path decides.
_UNHANDLED = object()


# --- the turn's routing state and record (Spec 050 §12) --------------------------------
#
# One content-free dict per request, held in a context variable so the
# routing helpers can note what they decided without threading arguments.
# The record and the metrics are emitted once, where the turn is served.

_turn_ctx: "contextvars.ContextVar[Optional[dict]]" = contextvars.ContextVar(
    "plane_turn", default=None)

_ENGINE_SOURCE_TO_RECORD = {"engine": "safety", "router": "router",
                            "hint": "hint", "attachment": "attachment",
                            "fallback": "fallback", "legacy": "legacy",
                            "safety": "safety"}


def _turn_begin(request: ChatRequest, corr_id: str, hint: str) -> None:
    path = ("stream" if request.stream else
            "attachment" if (request.tools_enabled and request.session_id)
            else "nonstream")
    _turn_ctx.set({
        "corr_id": corr_id, "started": time.perf_counter(), "path": path,
        "plane_hint": request.plane_hint or "auto", "effective_hint": hint,
        "hint_requested": bool(request.plane_hint or
                               request.force_deterministic),
        "emitted": False,
    })


def _turn_note(**fields) -> None:
    turn = _turn_ctx.get()
    if turn is not None:
        turn.update(fields)


def _note_verdict(verdict) -> None:
    _turn_note(
        safety_class=("none" if verdict.safety_class.value == "non-terminal"
                      else verdict.safety_class.value),
        writes_allowed=bool(verdict.writes_allowed),
        write_suspected=bool(verdict.write_suspected),
        vetoed=bool(verdict.vetoed),
        quoted_masked=bool(verdict.quoted_spans_masked))


def _flags_050_on(path: str) -> bool:
    """The record and metrics are written when a Spec 050 flag is on, and
    always on the attachment path (§10.3 step 6, a content-free log line
    and counter only)."""
    return (path == "attachment"
            or settings.AGENT_PLANE_ROUTER_MODE != "off"
            or settings.AGENT_PLANE_HINT_ENABLED
            or settings.AGENT_KB_TOOL_ENABLED)


def _planes_label(planes) -> str:
    planes = set(planes or ())
    return ("DATA+KB" if planes == {"DATA", "KB"} else
            "KB" if planes == {"KB"} else
            "DATA" if planes == {"DATA"} else "NONE")


def _turn_emit(*, admission: str, planes_served=(), evidence_classes=()):
    """Emit the turn's routing record and its closed metrics, once."""
    from retriva_gateway.core.routing import routing_record as rr
    turn = _turn_ctx.get()
    if (turn is None or turn["emitted"]
            or not _flags_050_on(turn["path"])):
        return None
    turn["emitted"] = True
    source = _ENGINE_SOURCE_TO_RECORD.get(
        turn.get("plane_source", "legacy"), "legacy")
    try:
        record = rr.build_record(
            corr_id=turn["corr_id"], path=turn["path"],
            plane_hint=turn["plane_hint"],
            effective_hint=turn["effective_hint"],
            safety_class=turn.get("safety_class", "none"),
            writes_allowed=turn.get("writes_allowed"),
            write_suspected=turn.get("write_suspected"),
            admission=admission,
            attachment_referenced=turn.get("attachment_referenced"),
            router_schema=turn.get("router_schema", "none"),
            router_prompt_version=turn.get("router_prompt_version", "none"),
            catalog_digest=turn.get("catalog_digest", "none"),
            kb_card_digest=turn.get("kb_card_digest", "none"),
            router_outcome=turn.get("router_outcome", "not_called"),
            planes_routed=turn.get("planes_routed", ()),
            families_routed=turn.get("families_routed", ()),
            confidence=turn.get("confidence"),
            planes_served=planes_served, plane_source=source,
            evidence_classes=evidence_classes,
            router_latency_ms=turn.get("router_latency_ms"),
            latency_ms=int((time.perf_counter() - turn["started"]) * 1000),
            change_sets=settings.CHANGE_SETS_ENABLED)
        rr.emit(record)
        metrics = routing_metrics()
        metrics.inc("plane_decision_total",
                    planes=_planes_label(planes_served), source=source)
        metrics.inc("admission_total", level=admission, path=turn["path"])
        if turn["path"] == "attachment":
            metrics.inc("attachment_route_total", admission=admission)
        if turn["hint_requested"]:
            metrics.inc("plane_hint_total", hint=turn["effective_hint"],
                        path=turn["path"],
                        honored=str(settings.AGENT_PLANE_HINT_ENABLED
                                    ).lower())
        failure = turn.get("router_failure")
        if failure:
            metrics.inc("plane_router_failure_total", category=failure)
        if source == "fallback":
            metrics.inc("plane_fallback_total", reason=(
                "below_threshold"
                if turn.get("router_outcome") == "below_threshold"
                else "router_failure"))
        for constraint, present in (
                ("vetoed", turn.get("vetoed")),
                ("write_suspected", turn.get("write_suspected")),
                ("quoted_masked", turn.get("quoted_masked"))):
            if present:
                metrics.inc("safety_constraint_total", constraint=constraint)
        return record
    except ValueError:
        logger.warning(f"[{turn['corr_id']}] routing record rejected")
        return None


def _assistant_json(text: str) -> JSONResponse:
    """A closed assistant message with no citations (a clarification)."""
    return JSONResponse(content={
        "id": f"msg_{datetime.datetime.now().timestamp()}",
        "role": "assistant",
        "content": text,
        "timestamp": datetime.datetime.now().isoformat(),
        "citations": [],
    })


def _route_message(request: ChatRequest, corr_id: str):
    """Deterministic routing of one non-streaming message.  Mode off keeps
    its rollback invariant: no workflow-context registry is constructed
    or read."""
    from retriva_gateway.core.routing import route_non_streaming
    if settings.AGENT_INTENT_ROUTER_MODE == "off":
        return route_non_streaming(request.message or "")
    routing, _key = _build_routing_context(request, corr_id)
    return route_non_streaming(request.message or "", routing=routing)


def _serve_resolution(res, routed, request: ChatRequest, corr_id: str):
    """Turn a plane :class:`Resolution` (Spec 050 §8.1) into what the
    endpoint serves: ``None`` (Core RAG), a loop admission, or a closed
    clarification response."""
    from retriva_gateway.agent.tool_effects import Admission
    from retriva_gateway.core.routing import plane_resolution as pr
    from retriva_gateway.core.routing.clarifications import (
        attachment_write_unclear,
        kb_selected_clarification,
        write_not_recognized,
    )
    from retriva_gateway.core.routing.messages import detect_language

    message = request.message or ""
    language = detect_language(message)
    kind = res.kind
    _turn_note(plane_source=res.plane_source, notice=res.notice)
    logger.info(f"[{corr_id}] Chat routing: plane resolution "
                f"(kind={kind}, admission={res.admission}, "
                f"source={res.plane_source})")
    if kind == pr.RAG:
        return None
    if kind == pr.LOOP:
        if res.admission == Admission.FULL.value:
            if routed.claimed is not None or routed.resolved is not None:
                return _AgentAdmission(
                    claimed=routed.claimed, resolved=routed.resolved)
            return _AGENT_SENTINEL
        return _ForcedReadAdmission(
            res.admission, planes=res.planes, families=res.families,
            plane_source=res.plane_source, notice=res.notice)
    if kind == pr.TODAY:
        return _deterministic_outcome(routed, corr_id, message)
    if kind == pr.CLARIFY_CONSEQUENTIAL:
        return _assistant_json(_localized_clarification(routed, message))
    if kind == pr.CLARIFY_KB_SELECTED:
        return _assistant_json(kb_selected_clarification(language))
    if kind == pr.CLARIFY_TEMPLATE:
        from retriva_gateway.core.routing.clarifications import (
            capability_clarification,
        )
        return _assistant_json(capability_clarification(
            res.clarify_reason or "AMBIGUOUS_PLANE", language))
    if kind == pr.WRITE_NOT_RECOGNIZED:
        return _assistant_json(write_not_recognized(language))
    if kind == pr.ATTACHMENT_WRITE_UNCLEAR:
        return _assistant_json(attachment_write_unclear(language))
    raise ValueError(f"unservable resolution kind: {kind!r}")


def _hinted_route(request: ChatRequest, corr_id: str, hint: str):
    """Spec 050 §10.2-§10.4, with ``AGENT_PLANE_HINT_ENABLED`` on.

    Handles every hinted turn (``kb``, ``data`` and the legacy
    ``force_deterministic`` alias) and every non-streaming attachment
    turn; an ``auto`` turn without an attachment is left to the existing
    path (``_UNHANDLED``).  The deterministic safety layer always runs
    first and its terminal outcomes win.
    """
    from retriva_gateway.core.routing import plane_resolution as pr
    from retriva_gateway.core.routing.safety import safety_verdict

    hint_on = settings.AGENT_PLANE_HINT_ENABLED
    if hint_on and hint == "auto" and request.force_deterministic:
        hint = "data"                  # the legacy alias (§10.1)
    attachment = bool(request.tools_enabled and request.session_id)
    hinted = hint_on and (hint != "auto" or request.force_deterministic)

    if request.stream:
        if not hinted:
            return _UNHANDLED
        # F-3: the streaming gate first, whatever the hint.
        gate = _stream_gate_response(request, corr_id)
        if gate is not None:
            return gate
        if request.plane_hint == "data":
            # Explicit ``data``: typed 409 with the existing retry
            # contract.  The legacy alias falls through to SSE RAG.
            return _streaming_refusal(
                None, corr_id, request.message,
                reason="plane_hint_data_requires_non_streaming")
        return None

    if attachment:
        if hint == "kb":
            # The attachment is not used (OP-8); answer from the documents.
            return None
        routed = _route_message(request, corr_id)
        verdict = safety_verdict(routed, path="attachment")
        _note_verdict(verdict)
        plain = safety_verdict(routed, path="auto")
        mode = settings.AGENT_PLANE_ROUTER_MODE
        if pr.router_call_needed(verdict, "attachment", mode):
            # §10.3 step 4: one router call, awaited by the endpoint.
            return _PlaneEligible(routed=routed, verdict=verdict,
                                  path="attachment", plain_verdict=plain)
        res = pr.resolve_planes(
            verdict, path="attachment", mode=mode, plain_verdict=plain,
            change_sets=settings.CHANGE_SETS_ENABLED)
        return _serve_resolution(res, routed, request, corr_id)

    if hint == "kb":
        routed = _route_message(request, corr_id)
        _note_verdict(safety_verdict(routed, path="auto"))
        res = pr.resolve_planes(
            safety_verdict(routed, path="auto"), path="kb",
            mode=settings.AGENT_PLANE_ROUTER_MODE,
            change_sets=settings.CHANGE_SETS_ENABLED)
        return _serve_resolution(res, routed, request, corr_id)

    if hint == "data":
        # The addendum matrix (no router call): safety first, then the
        # read admission of Spec 050 §5.1.
        return _forced_agent_route(request, corr_id)

    return _UNHANDLED


class _PlaneEligible:
    """A turn whose served plane the v3 router decides (Spec 050 §8, mode
    ``active``).  Returned by the synchronous ``_run_agent_mode`` and
    resolved by ``_resolve_plane``, the single awaited call site."""

    def __init__(self, *, routed, verdict, path: str = "auto",
                 plain_verdict=None):
        self.routed = routed
        self.verdict = verdict
        self.path = path
        self.plain_verdict = plain_verdict


_plane_memory_singleton = None


def _plane_memory():
    global _plane_memory_singleton
    if _plane_memory_singleton is None:
        from retriva_gateway.core.routing.plane_memory import PlaneMemory
        _plane_memory_singleton = PlaneMemory()
    return _plane_memory_singleton


def _plane_memory_key(request: ChatRequest):
    """Tenant + authenticated principal + session (never request-supplied
    identity, D-18).  ``None`` without a session id: no memory."""
    if not request.session_id:
        return None
    from retriva_gateway.core.context import get_principal
    from retriva_gateway.core.routing.plane_memory import PlaneMemory
    return PlaneMemory.key(settings.DEFAULT_TENANT_ID, get_principal().id,
                           request.session_id)


def _remember_planes(request: ChatRequest, res) -> None:
    """Record the served planes and families (categorical only)."""
    from retriva_gateway.core.routing import plane_resolution as pr
    key = _plane_memory_key(request)
    if key is None or res.kind not in (pr.LOOP, pr.RAG):
        return
    planes = set(res.planes) & {"DATA", "KB"}
    if not planes:
        return
    try:
        _plane_memory().record(key, planes, res.families)
    except ValueError:
        pass                       # a malformed value is never stored


async def _router_v3_outcome(request: ChatRequest, verdict, corr_id: str,
                             *, attachment: bool, note: bool = True):
    """The ONE v3 router call of a turn (Spec 050 §6, D-6).  ``note``
    records the catalog digests on the turn (off for shadow calls, which
    run after the request and never touch its record)."""
    from retriva_gateway.agent.tools import build_default_tool_registry
    from retriva_gateway.core.routing import router_v3 as r3
    from retriva_gateway.core.routing.catalog_v3 import build_catalog_v3
    from retriva_gateway.core.routing.messages import detect_language

    message = request.message or ""
    registry = build_default_tool_registry(
        allow_list=settings.AGENT_TOOL_ALLOWLIST or None)
    cards = await r3.kb_cards_for(effective_kb_ids(request.kb_ids))
    catalog = build_catalog_v3(registry, kb_cards=cards)
    if note:
        _turn_note(
            router_schema="3", router_prompt_version="3",
            catalog_digest=catalog.digest[:12],
            kb_card_digest=(hashlib.sha256(json.dumps(
                list(cards), sort_keys=True).encode("utf-8")).hexdigest()[:12]
                if cards else "none"))
    key = _plane_memory_key(request)
    body = r3.build_v3_request(
        message, language=detect_language(message), verdict=verdict,
        catalog_payload=catalog.payload(), correlation_id=corr_id,
        previous=_plane_memory().previous(key) if key else None,
        attachment_present=attachment)
    transport = r3.CoreEndpointRouterV3(
        timeout_seconds=settings.AGENT_PLANE_ROUTER_HTTP_TIMEOUT_SECONDS)
    return await r3.call_router_v3(
        body, transport=transport, catalog_families=catalog.family_names(),
        attachment_present=attachment)


def _shadow_v3(request: ChatRequest, routed, verdict, corr_id: str) -> None:
    """Shadow mode (§8.4): the same call, fire-and-forget; the served
    outcome is whatever the unchanged path serves."""
    from retriva_gateway.core.routing import plane_resolution as pr
    from retriva_gateway.core.routing.router_v3 import shadow_dispatcher
    if not pr.router_call_needed(verdict, "auto", "active"):
        return

    async def call():
        return await _router_v3_outcome(request, verdict, corr_id,
                                        attachment=False, note=False)

    shadow_dispatcher().dispatch(
        call, correlation_id=corr_id,
        safety_class=verdict.safety_class.value, served=routed.route.value)


async def _resolve_plane(request: ChatRequest, eligible: "_PlaneEligible",
                         corr_id: str):
    """Mode ``active``: at most one router call, then the §5-§8 outcome."""
    from retriva_gateway.core.routing import plane_resolution as pr

    from retriva_gateway.core.routing.routing_record import (
        FAILURE_TO_OUTCOME,
    )

    mode = settings.AGENT_PLANE_ROUTER_MODE
    decision = None
    _note_verdict(eligible.verdict)
    if pr.router_call_needed(eligible.verdict, eligible.path, mode):
        outcome = await _router_v3_outcome(
            request, eligible.verdict, corr_id,
            attachment=eligible.path == "attachment")
        decision = outcome.decision
        logger.info(
            f"[{corr_id}] plane router v3: ok={outcome.ok} "
            f"failure={outcome.failure} "
            f"latency={outcome.latency_seconds:.2f}s")
        threshold = settings.AGENT_PLANE_ROUTER_MIN_CONFIDENCE
        if decision is not None:
            below = decision.confidence < threshold
            _turn_note(
                router_outcome="below_threshold" if below else "ok",
                router_failure="router_below_threshold" if below else None,
                planes_routed=tuple(decision.planes),
                families_routed=tuple(decision.families),
                confidence=decision.confidence,
                attachment_referenced=(decision.attachment_referenced
                                       if eligible.path == "attachment"
                                       else None))
        else:
            _turn_note(router_outcome=FAILURE_TO_OUTCOME[outcome.failure],
                       router_failure=outcome.failure)
        _turn_note(router_latency_ms=int(outcome.latency_seconds * 1000))
    res = pr.resolve_planes(
        eligible.verdict, path=eligible.path, mode=mode, decision=decision,
        threshold=settings.AGENT_PLANE_ROUTER_MIN_CONFIDENCE,
        plain_verdict=eligible.plain_verdict,
        change_sets=settings.CHANGE_SETS_ENABLED)
    _remember_planes(request, res)
    return _serve_resolution(res, eligible.routed, request, corr_id)


class _AgentAdmission:
    """Phase C agent-loop admission carrying server-only routing
    context (a claimed execution context or an ordinary resolved
    reference) into the bounded loop.  Never model-visible, never
    request-body-settable; constructed only by ``_run_agent_mode``."""

    def __init__(self, *, claimed=None, resolved=None):
        self.claimed = claimed
        self.resolved = resolved


class _ForcedReadAdmission:
    """A user-forced turn served by the agent loop at a typed read
    admission (Spec 050 D-32 / D-35, conformance fix of the 2026-11-09
    addendum item 4 and the 2026-11-11 addendum).

    Constructed only by ``_forced_agent_route``.  ``admission`` is
    ``PURE_READ`` when the turn is vetoed (negated, hypothetical, quoted,
    suspected write, non-consequential multi-intent), ``NON_DESTRUCTIVE``
    for an engine T1b-workflow route (today's admission, kept), and
    ``READ_ARTIFACT`` otherwise (T1b-read, the adjacent-ambiguity class,
    informational and ambiguous turns).
    """

    def __init__(self, admission: str, *, planes=(), families=(),
                 plane_source: str = "engine", notice=None):
        self.admission = admission
        # Spec 050 §9.3, §12: the routed planes and families and where
        # the decision came from (content-free, closed values); used for
        # the routing context line and the routing record.
        self.planes = tuple(planes)
        self.families = tuple(families)
        self.plane_source = plane_source
        self.notice = notice


def _family_admission() -> str:
    """The v2 semantic FAMILY path's admission: READ_ARTIFACT (Spec 050
    D-32), or PROPOSE with change sets on (revision 6, §20.3)."""
    from retriva_gateway.agent.tool_effects import Admission
    if settings.CHANGE_SETS_ENABLED:
        return Admission.PROPOSE.value
    return Admission.READ_ARTIFACT.value


def _forced_read_admission(routed) -> "_ForcedReadAdmission":
    from retriva_gateway.agent.tool_effects import Admission
    from retriva_gateway.core.routing.safety import (
        SafetyClass,
        safety_verdict,
    )

    verdict = safety_verdict(routed, path="data")
    _note_verdict(verdict)
    _turn_note(plane_source="hint", planes_routed=())
    if verdict.safety_class is SafetyClass.T1B_WORKFLOW:
        return _ForcedReadAdmission(Admission.NON_DESTRUCTIVE.value)
    if settings.CHANGE_SETS_ENABLED:
        # Spec 050 revision 6 (§20.3): read paths may propose; a suspected
        # write becomes a proposal too; vetoed turns stay PURE_READ.
        if verdict.vetoed:
            return _ForcedReadAdmission(Admission.PURE_READ.value)
        if (verdict.safety_class is SafetyClass.T1B_READ
                or verdict.writes_allowed or verdict.write_suspected):
            return _ForcedReadAdmission(Admission.PROPOSE.value)
        return _ForcedReadAdmission(Admission.PURE_READ.value)
    if verdict.safety_class is SafetyClass.T1B_READ:
        return _ForcedReadAdmission(Admission.READ_ARTIFACT.value)
    if not verdict.writes_allowed:
        return _ForcedReadAdmission(Admission.PURE_READ.value)
    return _ForcedReadAdmission(Admission.READ_ARTIFACT.value)


def _is_pure_adjacent_ambiguity(routed) -> bool:
    """Spec 040 addendum 2026-11-11 closed predicate.

    The forced override changes plane selection only.  The pure
    workflow-adjacent-ambiguity class is therefore non-terminal: a
    company-conditioned data question that merely mentions a family noun
    must reach the read-only agent loop instead of the coverage
    clarification.

    Every safety-terminal clarify class stays terminal.  The exact
    reason-set equality excludes consequential candidates, multi-intent,
    guard failures, unavailable vocabulary, follow-up context, and every
    veto-added reason.  The explicit engine checks are defense-in-depth.
    """
    from retriva_gateway.core.routing import Intent, ReasonCode

    decision = routed.decision
    if decision.intent not in (Intent.CLARIFICATION_REQUIRED,
                               Intent.AMBIGUOUS):
        return False
    if routed.claimed is not None or routed.resolved is not None:
        return False
    engine = routed.engine_result
    if engine is not None:
        if getattr(engine, "consequential_operations", ()):
            return False
        if getattr(engine, "unavailable_vocabulary", False):
            return False
    reasons = set(decision.reason_codes)
    return reasons == {ReasonCode.NO_DETERMINISTIC_MATCH,
                       ReasonCode.WORKFLOW_ADJACENT}


def _forced_agent_route(request: ChatRequest, corr_id: str):
    """User-facing routing override (Company Intelligence plane).

    The deterministic safety layer runs FIRST and unchanged: its terminal
    CLARIFY outcomes are returned verbatim, and consequential commands
    keep the existing agent command/confirmation semantics (never downgraded
    to read-only).  Only non-terminal, non-consequential turns are forced
    into the agent loop with read-only admission.  The override is
    non-streaming only; a streaming request falls through to the existing
    streaming policy.
    """
    if request.stream:
        return None
    from retriva_gateway.core.routing import route_non_streaming

    if settings.AGENT_INTENT_ROUTER_MODE == "off":
        # Mode off keeps its rollback invariant: the deterministic
        # safety layer runs without constructing or reading the Phase C
        # workflow-context registry.
        routed = route_non_streaming(request.message or "")
    else:
        routing, _key = _build_routing_context(request, corr_id)
        routed = route_non_streaming(request.message or "", routing=routing)
    safety_route = routed.route.value
    decision = routed.decision

    if safety_route == "CLARIFY":
        if _is_pure_adjacent_ambiguity(routed):
            # Spec 040 addendum 2026-11-11: the pure
            # workflow-adjacent-ambiguity class is a coverage clarify,
            # not a safety-terminal one.  The override changes plane
            # selection only, so the turn enters the read-only loop.
            served_route = "AGENT_LOOP"
            outcome = _forced_read_admission(routed)
        else:
            # Terminal safety outcome: keep the existing deterministic
            # clarification (guards/vetoes were authoritative).
            served_route = "CLARIFY"
            outcome = JSONResponse(content={
                "id": f"msg_{datetime.datetime.now().timestamp()}",
                "role": "assistant",
                "content": _localized_clarification(routed,
                                                    request.message),
                "timestamp": datetime.datetime.now().isoformat(),
                "citations": [],
            })
    elif safety_route == "AGENT_LOOP" and (
            bool(getattr(routed.engine_result,
                         "consequential_operations", ()) or ())
            or routed.claimed is not None
            or routed.resolved is not None):
        # A write/command turn keeps the normal (non-read-only) command
        # and confirmation semantics; the override never loosens or
        # bypasses them.
        served_route = "AGENT_LOOP"
        outcome = _AgentAdmission(
            claimed=routed.claimed, resolved=routed.resolved)
    else:
        # Informational, ambiguous-non-adjacent, vetoed or safe-workflow
        # turn: force the Company Intelligence plane at a typed read
        # admission (Spec 050 D-32 / D-35).
        served_route = "AGENT_LOOP"
        outcome = _forced_read_admission(routed)

    routing_metrics().inc(
        "routing_decision_total", route=served_route,
        source="forced_override")
    logger.info(
        f"[{corr_id}] Chat routing: forced override "
        f"(served_route={served_route}, safety_route={safety_route}, "
        f"intent={decision.intent.value}, "
        f"reasons={[r.value for r in decision.reason_codes]})")
    return outcome


class _ClassifierEligible:
    """Phase D internal marker: an eligible deterministic ambiguity the
    (untrusted, advisory) classifier may be consulted for.  Returned
    only when the classifier is ENABLED and mode is shadow/active (the
    legacy/off path never constructs it); the async endpoint resolves
    it through the SINGLE authorized call site."""

    def __init__(self, *, routed, message, key):
        self.routed = routed
        self.message = message
        self.key = key


class _SemanticEligible:
    """Spec 040 Phase C internal marker: a deterministic outcome inside
    the semantic-router input band.  Resolved by the async endpoint
    through the SINGLE semantic call site; shadow records only."""

    def __init__(self, *, routed, message, key):
        self.routed = routed
        self.message = message
        self.key = key


#: The retry contract's closed endpoint reference (the Gateway's own
#: chat route; Spec 001 C5 — machine-readable, content-free).
_CHAT_ENDPOINT_PATH = "/api/v2/chat"

#: Narrow trigger for the read-only session import-context lookup: only
#: turns that can plausibly continue a staged historical import pay for
#: the extra CRM read.  Qualification/ACP turns are unaffected.
_IMPORT_CONTEXT_HINT = re.compile(
    r"\b(?:batch|import|importazione|lotto|timestamp)\b", re.I)


#: Closed reason code for the streaming refusal (C5: safe reason).
_STREAM_REFUSAL_REASON = "streaming_workflow_command"


def _streaming_refusal(family, corr_id: str,
                       message: str = "",
                       reason: str = _STREAM_REFUSAL_REASON) -> JSONResponse:
    """7.2 (Spec 001 C5): the typed 409 with the machine-readable
    retry contract.  No SSE starts; no tool; the Gateway performs no
    automatic retry; the body never contains the raw message, tool
    arguments, model output, confirmation data, resource IDs, tenant or
    principal identity, or internal details."""
    detail = {
        "code": "workflow_stream_unsupported",
        "message": _streaming_refusal_text(message),
        "retry": {
            "mode": "non_streaming",
            "action": "resend_without_stream",
            "endpoint": _CHAT_ENDPOINT_PATH,
        },
        "correlation_id": corr_id,
        "reason": reason,
    }
    # workflow_family only when safely known deterministically.
    if family:
        detail["workflow_family"] = family
    return JSONResponse(status_code=409, content={"detail": detail})


def _streaming_refusal_text(message: str) -> str:
    from retriva_gateway.core.routing.messages import (
        detect_language,
        template,
    )
    return template(detect_language(message), "streaming_refusal")


def _streaming_clarification(corr_id: str, result, message: str = ""):
    """7.3 (Spec 001): the neutral streamed clarification — SSE opens,
    emits the deterministic clarification text, closes.  No classifier
    call, no retrieval, no tools, no execution; no new SSE event types
    (the established `data: {chunk}` shape)."""
    from fastapi.responses import StreamingResponse
    from retriva_gateway.core.routing.clarifications import (
        build_clarification,
    )

    from retriva_gateway.core.routing.messages import detect_language

    text = build_clarification(
        result, language=detect_language(message))

    async def _generator():
        first = {"id": f"chatcmpl-clarify-{corr_id}",
                 "object": "chat.completion.chunk",
                 "choices": [{"index": 0,
                              "delta": {"role": "assistant"}}]}
        yield f"data: {json.dumps(first)}\n\n".encode("utf-8")
        body = {"id": f"chatcmpl-clarify-{corr_id}",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0,
                             "delta": {"content": text}}]}
        yield f"data: {json.dumps(body)}\n\n".encode("utf-8")
        done = {"id": f"chatcmpl-clarify-{corr_id}",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {}}]}
        yield f"data: {json.dumps(done)}\n\n".encode("utf-8")
        yield b"data: [DONE]\n\n"
    return StreamingResponse(_generator(), media_type="text/event-stream")


async def _resolve_classification(eligible, corr_id):
    """Spec 001 §Phase E — the SINGLE authorized classifier call site.

    Builds the minimal privacy-safe request (current normalized
    truncated message + categorical presence hints + prompt identity +
    trace correlation ONLY), calls the dedicated Core endpoint adapter,
    strictly re-validates the untrusted C2 response, times the call, and
    applies the accepted deterministic policy (pipeline.apply_
    classification).  On ANY failure the deterministic routed result
    stands (fail_mode=clarify): shadow records the failure for the
    diagnostic ring; active applies only the narrow prerequisites.
    Recursion is impossible: this flow never touches chat, RAG, the
    agent loop, tools, the reranker, or another routing pass.
    """
    import time as _time

    from retriva_gateway.core.routing.classifier import (
        CoreEndpointClassifier,
        IntentClassificationError,
        build_classification_request,
        classifier_config_from_settings,
        validate_classification,
    )
    from retriva_gateway.core.routing.pipeline import (
        apply_classification,
        apply_shadow,
        classification_context_hints,
    )
    from retriva_gateway.core.routing import (
        Route,
        get_workflow_context_registry,
        is_consequential_candidate,
        routing_metrics,
    )

    routed = eligible.routed
    # E-D1 final defense-in-depth assertion at the single classifier call
    # site: no recognized consequential operation or consequential
    # candidate may reach the classifier.  The deterministic engine and
    # guard pipeline are authoritative; this fails closed to
    # clarification WITHOUT invoking the classifier, never raises an
    # unhandled error, and does not create a second call site.
    if is_consequential_candidate(routed):
        metrics = routing_metrics()
        metrics.inc(
            "classifier_bypass_total", reason="consequential_candidate")
        return JSONResponse(content={
            "id": f"msg_{datetime.datetime.now().timestamp()}",
            "role": "assistant",
            "content": _localized_clarification(routed, eligible.message),
            "timestamp": datetime.datetime.now().isoformat(),
            "citations": [],
        })
    config = classifier_config_from_settings()
    # Privacy-safe categorical hints from the Phase C registry
    # (presence booleans + closed family hint ONLY).
    hints = classification_context_hints(
        get_workflow_context_registry(), eligible.key)
    request_payload = build_classification_request(
        eligible.message,
        max_input_chars=config.max_input_chars,
        ambiguity_class="WORKFLOW_ADJACENT",
        workflow_family_hint=hints["workflow_family_hint"],
        workflow_context_present=hints["workflow_context_present"],
        pending_confirmation_present=hints[
            "pending_confirmation_present"],
        correlation_id=corr_id)
    classifier = CoreEndpointClassifier(
        timeout_seconds=float(
            settings.AGENT_INTENT_CLASSIFIER_HTTP_TIMEOUT_SECONDS))
    metrics = routing_metrics()
    started = _time.perf_counter()
    failure_category = ""
    try:
        payload = await classifier.classify(request_payload)
        classification = validate_classification(payload)
    except IntentClassificationError as exc:
        failure_category = exc.category.value
        logger.info(
            f"[{corr_id}] intent_classification failed "
            f"category={failure_category}")
        classification = None
    except Exception:  # noqa: BLE001 — fail closed, no detail
        failure_category = "classifier_unavailable"
        logger.info(
            f"[{corr_id}] intent_classification failed "
            f"category={failure_category}")
        classification = None
    latency_s = _time.perf_counter() - started

    if classification is None:
        # Deterministic degradation: the routed (clarifying) result
        # stands exactly as the deterministic pipeline produced it.
        # Metrics record the failed call; shadow preserves the ring.
        metrics.inc("classifier_call_total", provider="core",
                    outcome="error")
        metrics.inc("classifier_failure_total", category=failure_category)
        metrics.observe_latency(latency_s)
        if failure_category == "regional_policy_rejected":
            metrics.inc("regional_policy_rejection_total")
        if settings.AGENT_INTENT_ROUTER_MODE == "shadow":
            apply_shadow(routed, None, failure_category=failure_category,
                         latency_s=latency_s)
        return JSONResponse(content={
            "id": f"msg_{datetime.datetime.now().timestamp()}",
            "role": "assistant",
            "content": _localized_clarification(routed, eligible.message),
            "timestamp": datetime.datetime.now().isoformat(),
            "citations": [],
        })
    logger.info(
        f"[{corr_id}] intent_classification ok "
        f"intent={classification.intent.value} "
        f"confidence={classification.confidence:.2f}")
    metrics.inc("classifier_call_total", provider="core", outcome="ok")
    metrics.observe_latency(latency_s)
    final = apply_classification(
        routed, classification,
        mode=settings.AGENT_INTENT_ROUTER_MODE, config=config)
    decision = final.decision
    metrics.inc("routing_decision_total", route=final.route.value,
                source="classifier")
    if final.route is Route.RAG:
        # Active narrow scope: ambiguous informational recommendation
        # may resolve to RAG — the request falls through to the plain
        # knowledge pipeline below (never a workflow, never the loop).
        return None
    if final.route is Route.AGENT_LOOP:
        # Active narrow scope: ambiguous SAFE-workflow recommendation
        # only — the guards and the tool boundary remain authoritative.
        return _AGENT_SENTINEL
    return JSONResponse(content={
        "id": f"msg_{datetime.datetime.now().timestamp()}",
        "role": "assistant",
        "content": final.clarification,
        "timestamp": datetime.datetime.now().isoformat(),
        "citations": [],
    })



async def _classify_and_apply(message, routed, routing, corr_id):
    """Phase D (Spec 001): the SINGLE authorized classifier call site.

    Builds the minimal privacy-safe request (the current normalized
    truncated message + categorical presence hints + prompt identity +
    trace correlation; NEVER history, tool results, domain payloads,
    resource IDs, tenant/principal/session/KB identity, confirmation
    data, or transport selection), calls the dedicated Core endpoint
    adapter, strictly re-validates the untrusted C2 response, and
    applies the accepted deterministic policy (pipeline.apply_
    classification).  On ANY failure the deterministic routed result
    stands unchanged (fail_mode=clarify); no failure may invoke
    another model, provider, endpoint, region, the reranker, RAG, or
    the agent loop.  Shadow keeps the deterministic route; active
    applies only the accepted narrow prerequisites.
    """
    from retriva_gateway.core.routing.classifier import (
        CoreEndpointClassifier,
        IntentClassificationError,
        build_classification_request,
        classifier_config_from_settings,
        validate_classification,
    )
    from retriva_gateway.core.routing.pipeline import (
        apply_classification,
        classification_context_hints,
    )
    config = classifier_config_from_settings()
    hints = classification_context_hints(
        routing.registry, routing.key)
    request_payload = build_classification_request(
        message,
        max_input_chars=config.max_input_chars,
        ambiguity_class="WORKFLOW_ADJACENT",
        workflow_family_hint=hints["workflow_family_hint"],
        workflow_context_present=hints[
            "workflow_context_present"],
        pending_confirmation_present=hints[
            "pending_confirmation_present"],
        correlation_id=corr_id)
    classifier = CoreEndpointClassifier(
        timeout_seconds=float(
            settings.AGENT_INTENT_CLASSIFIER_HTTP_TIMEOUT_SECONDS))
    try:
        payload = await classifier.classify(request_payload)
        classification = validate_classification(payload)
    except IntentClassificationError as exc:
        # Deterministic degradation: the routed (clarifying) result
        # stands; content-free log only (never the payload, the
        # message, or provider detail).
        logger.info(
            f"[{corr_id}] intent_classification failed "
            f"category={exc.category.value}")
        return routed
    except Exception:  # noqa: BLE001 — fail closed, no detail
        logger.info(
            f"[{corr_id}] intent_classification failed "
            f"category=classifier_unavailable")
        return routed
    logger.info(
        f"[{corr_id}] intent_classification ok "
        f"intent={classification.intent.value} "
        f"confidence={classification.confidence:.2f} "
        f"shadow={settings.AGENT_INTENT_ROUTER_MODE == 'shadow'}")
    return apply_classification(
        routed, classification,
        mode=settings.AGENT_INTENT_ROUTER_MODE, config=config)


async def _agent_chat(request: ChatRequest, corr_id: str, *,
                      legacy_error_body: bool = False,
                      claimed=None, resolved=None,
                      read_only_only: bool = False,
                      admission: Optional[str] = None,
                      planes=(), families=()) -> JSONResponse:
    """Run the bounded agent loop (async; called from the chat endpoint).

    ``legacy_error_body`` preserves the exact legacy qualification-
    specific 503 body (mode ``off`` — the D5 rollback contract); the new
    pipeline (shadow/active) uses the generic family-neutral body (the
    D5 fix, Spec 001 Phase B).

    Phase C: ``claimed`` (server-only ClaimedConfirmationContext) is
    set on the trusted ToolContext for exactly this loop execution and
    cleared at its completion; ``resolved`` is an ordinary-context
    resource resolution exposed as a closed trusted-context line.  The
    workflow-context registry participates only in shadow/active (mode
    off never constructs, reads, or writes registry state).
    """
    from retriva_gateway.agent.loop import (
        AgentLoopError,
        run_agent_loop,
    )
    from retriva_gateway.agent.tools import (
        ToolContext,
        build_default_tool_registry,
        load_session_import_context,
    )
    from retriva_gateway.core.routing import get_workflow_context_registry

    if settings.CHANGE_SETS_ENABLED:
        # Spec 052: the propose tools come from Core's declarations
        # (cached for a minute; a failed refresh keeps the last list).
        from retriva_gateway.agent.change_set_tools import operation_catalog
        await operation_catalog.refresh_if_stale()
    registry = build_default_tool_registry(
        allow_list=settings.AGENT_TOOL_ALLOWLIST or None
    )
    ctx = ToolContext(
        # Workflow-intent routing may enter agent mode without a
        # client session; attribute the turn to a synthesized
        # session derived from the correlation id.
        session_id=request.session_id or f"sess_{corr_id}",
        kb_id=request.kb_ids[0] if request.kb_ids else "default",
        allowed_attachment_ids=list(request.attachment_ids or []),
        correlation_id=corr_id,
        claimed_confirmation=claimed,
        user_message=request.message or "",
    )
    from retriva_gateway.core.routing.messages import detect_language
    ctx.language = detect_language(request.message or "")
    # Spec 050 §9.1, §9.4: the trusted knowledge-base context and the
    # turn's citation accumulator, only when the KB tool is registered.
    from retriva_gateway.agent.kb_tool import KB_TOOL_NAME
    citation_sink = None
    if KB_TOOL_NAME in registry.names():
        citation_sink = []
        ctx.kb_ids = effective_kb_ids(request.kb_ids)
        ctx.system_kb_id = (settings.AGENT_SYSTEM_KB_ID or "").strip()
        try:
            ctx.kb_filter_mode = FilterManager.validate_mode(
                request.metadata_filter_mode)
            ctx.kb_filters = await FilterManager.normalize_v2(
                request.metadata_filters or request.filters or [])
        except ValueError:
            ctx.kb_filters = []
    # Trusted session import context: resolve the staged campaign-history
    # batch for this session so a natural follow-up approval can continue
    # the governed review/approve/commit flow without restating opaque
    # IDs.  Read-only and fail-closed: a lookup failure simply means no
    # anaphoric write authorization.
    if (request.session_id
            and _IMPORT_CONTEXT_HINT.search(request.message or "")):
        try:
            ctx.import_batch_context = await load_session_import_context(
                ctx.session_id)
        except Exception:  # noqa: BLE001 - context lookup is best-effort
            logger.warning(
                f"[{corr_id}] session import context lookup failed")
    try:
        result = await run_agent_loop(
            user_message=request.message,
            registry=registry,
            ctx=ctx,
            kb_ids=request.kb_ids,
            metadata_filters=[f.model_dump() for f in (request.metadata_filters or [])],
            metadata_filter_mode=request.metadata_filter_mode.value,
            context_registry=(
                None if settings.AGENT_INTENT_ROUTER_MODE == "off"
                else get_workflow_context_registry()),
            resolved_reference=resolved,
            read_only_only=read_only_only,
            admission=admission,
            routed_planes=tuple(planes or ()),
            routed_families=tuple(families or ()),
            citation_sink=citation_sink,
        )
    except AgentLoopError as e:
        if legacy_error_body:
            from retriva_gateway.core.routing.messages import (
                detect_language,
                template,
            )
            return JSONResponse(status_code=503, content={
                "detail": template(
                    detect_language(request.message), "qualification_error",
                    error=str(e))
            })
        from retriva_gateway.core.routing.messages import (
            detect_language,
            template,
        )
        return JSONResponse(status_code=503, content={
            "detail": template(
                detect_language(request.message), "agent_error",
                error=str(e))
        })
    except Exception as e:  # noqa: BLE001
        logger.exception(f"[{corr_id}] agent loop failed")
        return JSONResponse(status_code=502, content={
            "detail": f"Agent loop failed: {e}",
        })
    finally:
        # Phase C (addendum D-3): the server-only claimed context is
        # scoped to ONE agent-loop execution — cleared when the loop
        # ends, on every path (normal, typed-error, exception).
        ctx.claimed_confirmation = None
    body = {
        "id": f"msg_{datetime.datetime.now().timestamp()}",
        "role": "assistant",
        "content": result.content,
        "timestamp": datetime.datetime.now().isoformat(),
        # Spec 050 §9.4: populated from search_knowledge_base results when
        # that tool ran; [] as before otherwise.
        "citations": list(citation_sink or []),
        "agent": {
            "iterations": result.iterations,
            "stopped_reason": result.stopped_reason,
            "tool_calls": result.tool_calls_executed,
        },
    }
    turn = _turn_ctx.get()
    if turn is not None and _flags_050_on(turn["path"]):
        # Spec 050 §9.4, §10.2: the categorical routing object, only when
        # a 050 flag is on (the response is byte-identical otherwise).
        evidence = {c.get("evidence_class") for c in (citation_sink or [])
                    if c.get("evidence_class")}
        for call in result.tool_calls_executed:
            tool = registry.get(call.get("tool", ""))
            if (call.get("ok") and tool is not None
                    and call["tool"] != KB_TOOL_NAME
                    and tool.effect == "READ"):
                evidence.add("RELATIONAL_BUSINESS_STORE")
                break
        served = tuple(sorted(set(planes or ()) or {"DATA"}))
        from retriva_gateway.agent.loop import _effective_admission
        level = _effective_admission(admission, read_only_only).value
        record = _turn_emit(admission=level, planes_served=served,
                            evidence_classes=tuple(sorted(evidence)))
        body["routing"] = {
            "planes": list(served),
            "families": sorted(set(families or ())),
            "plane_source": (record.plane_source if record is not None
                             else "legacy"),
            "plane_hint": turn["effective_hint"],
            "evidence_classes": sorted(evidence),
            "notice": None,
        }
    return JSONResponse(content=body)


def _transform_citations(core_sources: list) -> list:
    citations = []
    for idx, src in enumerate(core_sources):
        source_dict = src.get("source", {})
        name = source_dict.get("name", "Unknown")
        source_url = source_dict.get("url", "")
        doc_snippets = src.get("document", [])
        meta_list = src.get("metadata", [])
        doc_id = meta_list[0].get("source", "") if meta_list else ""
        text = "\n".join(doc_snippets)[:500]
        citation = {
            "id": str(idx + 1),
            "document_id": doc_id,
            "filename": name,
            "text": text,
        }
        if source_url:
            citation["source_url"] = source_url
        citations.append(citation)
    return citations



#: Closed, capability-aware deterministic clarification templates for
#: the semantic router are localized in core/routing/messages.py and
#: rendered by ``router_clarify``/``build_clarification``.  Free-form
#: model text never executes.


def _localized_clarification(routed, message: str) -> str:
    """Re-render a deterministic clarify in the user's language."""
    from retriva_gateway.core.routing.clarifications import (
        build_clarification,
    )
    from retriva_gateway.core.routing.messages import detect_language

    result = getattr(routed, "engine_result", None)
    if result is None:
        return routed.clarification
    return build_clarification(
        result, tuple(routed.decision.reason_codes),
        language=detect_language(message))


def _deterministic_outcome(routed, corr_id: str, message: str = ""):
    """The unchanged deterministic route outcome (used by shadow)."""
    decision = routed.decision
    if routed.route.value == "AGENT_LOOP":
        logger.info(
            f"[{corr_id}] Chat routing: deterministic pipeline → agent "
            f"loop (intent={decision.intent.value}, "
            f"reasons={[r.value for r in decision.reason_codes]})")
        if routed.claimed is not None or routed.resolved is not None:
            return _AgentAdmission(
                claimed=routed.claimed, resolved=routed.resolved)
        return _AGENT_SENTINEL
    if routed.route.value == "CLARIFY":
        logger.info(
            f"[{corr_id}] Chat routing: deterministic pipeline → "
            f"clarification (intent={decision.intent.value}, "
            f"reasons={[r.value for r in decision.reason_codes]})")
        return JSONResponse(content={
            "id": f"msg_{datetime.datetime.now().timestamp()}",
            "role": "assistant",
            "content": _localized_clarification(routed, message),
            "timestamp": datetime.datetime.now().isoformat(),
            "citations": [],
        })
    return None


async def _resolve_semantic(request: ChatRequest, eligible, corr_id: str):
    """The SINGLE semantic-router call site (Spec 040 SC3).

    Shadow: record diagnostics only and serve the deterministic outcome.
    Active: RAG falls through, FAMILY enters the read-only loop, and
    every other decision/failure returns a closed clarify template.
    """
    from retriva_gateway.core.routing import (
        get_workflow_context_registry,
        routing_metrics,
    )
    from retriva_gateway.core.routing.pipeline import (
        classification_context_hints,
    )
    from retriva_gateway.core.routing.semantic import (
        CoreEndpointSemanticRouter,
        SemanticHints,
        hints_for,
        route_semantic,
        semantic_config_from_settings,
    )

    config = semantic_config_from_settings()
    context = classification_context_hints(
        get_workflow_context_registry(), eligible.key)
    base = hints_for(eligible.routed, message=eligible.message)
    hints = SemanticHints(
        ambiguity_class=base.ambiguity_class,
        workflow_family_hint=context["workflow_family_hint"],
        last_routed_data_plane=base.last_routed_data_plane,
        last_family=context["workflow_family_hint"],
        workflow_context_present=context["workflow_context_present"],
        pending_confirmation_present=context[
            "pending_confirmation_present"],
        language=base.language,
    )
    router = CoreEndpointSemanticRouter(
        timeout_seconds=float(config.timeout_seconds))
    shadow = settings.AGENT_INTENT_ROUTER_MODE == "shadow"
    result = await route_semantic(
        eligible.message, hints=hints, router=router, config=config,
        correlation_id=corr_id, shadow=shadow,
        route_served=eligible.routed.route.value)
    logger.info(
        f"[{corr_id}] semantic_router decision={result.decision} "
        f"family={result.family or '-'} "
        f"confidence={result.confidence if result.confidence is not None else '-'} "
        f"failure={result.failure_category or '-'} shadow={shadow}")
    if shadow:
        return _deterministic_outcome(
            eligible.routed, corr_id, eligible.message)
    if result.decision == "RAG":
        return None
    if result.decision == "FAMILY":
        # Spec 050 D-32 (OP-22, OP-26): the semantic FAMILY path is a read
        # admission (READ and SESSION_ARTIFACT tools only), no longer
        # "not destructive".  Band turns are never vetoed.
        return await _agent_chat(
            request, corr_id, admission=_family_admission())
    from retriva_gateway.core.routing.messages import (
        detect_language,
        normalize_language,
    )
    from retriva_gateway.core.routing.clarifications import router_clarify

    language = normalize_language(
        result.language or hints.language
        or detect_language(eligible.message))
    action = "EXPLICIT_ACTION_VERB" in result.reason_codes
    content = router_clarify(
        language, failure=bool(result.failure_category), action=action,
        family=result.family or hints.workflow_family_hint)
    return JSONResponse(content={
        "id": f"msg_{datetime.datetime.now().timestamp()}",
        "role": "assistant",
        "content": content,
        "timestamp": datetime.datetime.now().isoformat(),
        "citations": [],
    })


@router.post("/chat")
async def chat(request: ChatRequest):
    corr_id = get_correlation_id() or "unknown"
    kb_ids = request.kb_ids
    message = request.message
    stream = request.stream

    # Agent mode: bounded tool-calling loop over typed extension tools.
    # Only when explicitly requested (tools_enabled + session_id) and
    # enabled in config; plain chat otherwise (backward compatible).
    # Spec 001 Phase B: mode off keeps the legacy router (and the exact
    # legacy D5 503 body); shadow/active use the deterministic pipeline
    # (generic family-neutral 503 body) and may return a typed
    # clarification instead of entering the loop.
    hint = "auto"
    if settings.AGENT_PLANE_HINT_ENABLED:
        # Spec 050 §10.1: normalize the typed preference; a conflict is a
        # typed, content-free 422.
        from retriva_gateway.core.routing.plane_resolution import (
            PlaneHintConflict,
            effective_hint,
        )
        try:
            hint = effective_hint(request.force_deterministic,
                                  request.plane_hint, hint_flag=True)
        except PlaneHintConflict:
            raise HTTPException(status_code=422, detail={
                "code": "plane_hint_conflict",
                "message": ("force_deterministic cannot be combined with "
                            "plane_hint=kb"),
            })
    elif request.plane_hint is not None:
        logger.info(f"[{corr_id}] plane_hint ignored "
                    "(AGENT_PLANE_HINT_ENABLED is off)")
    _turn_begin(request, corr_id, hint)
    agent_result = _run_agent_mode(request, corr_id, hint=hint)
    if isinstance(agent_result, _PlaneEligible):
        # Spec 050 mode ``active``: the single awaited router call site.
        agent_result = await _resolve_plane(request, agent_result, corr_id)
    if isinstance(agent_result, _SemanticEligible):
        agent_result = await _resolve_semantic(
            request, agent_result, corr_id)
        if agent_result is None:
            pass
        else:
            return agent_result
    if isinstance(agent_result, _ClassifierEligible):
        # Phase D: the SINGLE authorized classifier call site (async —
        # this function is async; _run_agent_mode stays synchronous).
        agent_result = await _resolve_classification(
            agent_result, corr_id)
        if agent_result is None:
            # Active narrow scope resolved to RAG: fall through to the
            # plain knowledge pipeline below.
            pass
        else:
            return agent_result
    if agent_result is _AGENT_SENTINEL:
        return await _agent_chat(
            request, corr_id,
            legacy_error_body=(settings.AGENT_INTENT_ROUTER_MODE == "off"))
    if isinstance(agent_result, _ForcedReadAdmission):
        # User-forced Company Intelligence turn at its typed read
        # admission (Spec 050 D-32); filtered pre-loop, at dispatch and at
        # execution.
        return await _agent_chat(
            request, corr_id, legacy_error_body=False,
            admission=agent_result.admission,
            planes=agent_result.planes, families=agent_result.families)
    if isinstance(agent_result, _AgentAdmission):
        # Phase C: agent-loop admission carrying the server-only
        # claimed execution context and/or the ordinary resolved
        # reference (never model-visible; set only by the Gateway).
        return await _agent_chat(
            request, corr_id,
            legacy_error_body=False,
            claimed=agent_result.claimed,
            resolved=agent_result.resolved)
    if agent_result is not None:
        # A closed clarification, a typed refusal or another served
        # response: nothing ran (Spec 050 §12.1).
        _turn_emit(admission="NONE", planes_served=())
        return agent_result

    # Plain RAG (Core): the KB plane, admission NONE.
    _turn_emit(admission="NONE", planes_served=("KB",))

    # Priority: metadata_filters (list) > filters (dict)
    explicit_filters = request.metadata_filters or request.filters or []
    mode = request.metadata_filter_mode

    try:
        metadata_filter_mode = FilterManager.validate_mode(mode)
    except ValueError as e:
        logger.error(f"[{corr_id}] Invalid metadata_filter_mode: {mode}")
        return JSONResponse(status_code=400, content={"detail": str(e)})

    # As per SDD architectural revision: No inference. 
    # Use explicit filters provided by the UI only.
    try:
        normalized_filters = await FilterManager.normalize_v2(explicit_filters)
    except ValueError as e:
        logger.error(f"[{corr_id}] Filter normalization failed: {e}")
        return JSONResponse(status_code=400, content={"detail": str(e)})
    
    core_payload = {
        "model": "retriva",
        "messages": [{"role": "user", "content": message}],
        "kb_ids": rag_kb_ids(kb_ids),
        "metadata_filters": normalized_filters,
        "metadata_filter_mode": metadata_filter_mode,
        "stream": stream
    }

    logger.info(f"[{corr_id}] Chat routing: direct RAG. mode={metadata_filter_mode}, filters={normalized_filters}")

    try:
        if stream:
            gen = await core_client.chat_completions(core_payload, stream=True)
            return StreamingResponse(gen, media_type="text/event-stream")
        else:
            core_response = await core_client.chat_completions(core_payload, stream=False)
            choice = core_response.get("choices", [{}])[0]
            choice_message = choice.get("message", {})
            raw_sources = core_response.get("sources", [])
            citations = _transform_citations(raw_sources)
            
            web_ui_message = {
                "id": core_response.get("id", f"msg_{datetime.datetime.now().timestamp()}"),
                "role": "assistant",
                "content": choice_message.get("content", ""),
                "timestamp": datetime.datetime.now().isoformat(),
                "citations": citations
            }
            return JSONResponse(content=web_ui_message)
    except Exception as e:
        logger.error(f"[{corr_id}] Chat forwarding failed: {e}")
        raise
