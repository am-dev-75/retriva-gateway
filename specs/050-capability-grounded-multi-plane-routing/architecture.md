# Architecture: Capability-Grounded Multi-Plane Routing (Spec 050)

Status: **PROPOSED** (Phase 0, revision 2). The normative contract is
in `spec.md`. This document maps that contract onto modules, data flow
and seams. Where they disagree, `spec.md` wins.

Code anchors are at `retriva-gateway` 3233a30, `retriva-core` 8815e97
and `retriva-webui` 8f96674.

## 1. Topology (all 050 flags on)

```
WebUI (three-way control Auto | Documenti | Database aziendale;
       stable session_id, both only when capabilities.plane_routing)
  └─▶ POST /gateway/chat  (= /api/v2/chat; api/v2/chat.py:912 chat())
        │  ChatRequest + plane_hint (additive) + force_deterministic (alias)
        ▼
   effective_hint()  ── 422 plane_hint_conflict on force_deterministic + kb
        │
        ├─ stream=true ─────────▶ streaming gate (pipeline.py:626-674) ALWAYS first
        │                         (closes F-3 for forced/hinted turns)
        │                         then: kb / legacy alias → SSE RAG;
        │                               explicit data → typed 409
        │                         (auto parity: specified, deferred)
        │
        ├─ attachment turn ─────▶ route_non_streaming → safety_verdict(path=attachment)
        │  (tools_enabled+session)  veto (neg/hyp/quoted) → PURE_READ, else FULL (today)
        │                           KB tool available; NO router call;
        │                           routing record ALWAYS written (D-16, D-19)
        │
        └─ non-streaming ───────▶ route_non_streaming() (deterministic.py; D-5 patch only)
                                   │
                                   ▼
                          safety_verdict()  [core/routing/safety.py, pure]
                           ├─ T1 engine AGENT_LOOP ─▶ today's served path for this
                           │   (T1a / T1b)             path (auto: FULL; data: addendum)
                           ├─ T2 claimed/resolved ──▶ Phase C path (FULL)
                           ├─ T3 / T4 ──────────────▶ existing closed clarification
                           └─ non-terminal + constraints
                                   │
                    plane_hint=kb ─┼─▶ Core RAG passthrough (chat.py:986-1015)
                  plane_hint=data ─┼─▶ write_suspected? consequential clarify
                                   │   else PURE_READ loop (NO router call)
                     plane_hint=auto
                                   ▼
                     v3 router call (Core /v1/intent/classification, schema "3")
                       input: message + categorical hints + catalog v3
                       (READ tool cards + KB card if OP-7 + v3 family view)
                                   │
                                   ▼
                     resolve_planes()  [core/routing/plane_resolution.py, pure]
                       [KB]        ─▶ Core RAG passthrough (citations as today)
                       [DATA]      ─▶ PURE_READ loop + routed_families line
                       [DATA,KB]   ─▶ PURE_READ loop + search_knowledge_base
                       clarify     ─▶ closed capability-aware clarification
                       write_*     ─▶ consequential clarification
                       fail/low    ─▶ pure-read fallback: PURE_READ loop + KB tool
                                   │
                                   ▼
                     PlaneMemory.write(tenant, principal, session → planes, families)
                     routing record (log + ring) + metrics
```

Inside the loop:

```
run_agent_loop(admission=PURE_READ|NON_DESTRUCTIVE|FULL, routed_families=[...], …)   agent/loop.py:508
  ├─ system prompt  = AGENT_SYSTEM_PROMPT (unchanged)
  │                   [+ Spec 049 variant when its flag is on]
  │                   + KB rule (only when the KB tool is registered)
  ├─ trusted context line: "- routing: planes=…; families=… (routing assistance only; not authorization)"
  ├─ tools: registry filtered by admission level on ToolDefinition.effect
  │         (PURE_READ = effect READ only; schema NOT narrowed by family)
  │         _execute_tool re-checks the level (loop.py:434) → tool_not_allowed
  └─ search_knowledge_base ──▶ core_client.retrieval_query (client.py:225)
                                 └─▶ Core POST /api/v2/retrieval/query (v2_retrieval.py:35)
                                      retrieval_mode="vector"; filters normalized as RAG
                                      (Core owns search, rerank, visibility)
        citation accumulator ──▶ response.citations[] (+ evidence_class)
                                 response.routing.evidence_classes
```

## 2. Gateway modules

### 2.1 New modules (`src/retriva_gateway/core/routing/` unless stated)

| Module | Content | Purity |
|---|---|---|
| `agent/tool_effects.py` | `ToolEffect` literal; `Admission` enum (`NONE`, `PURE_READ`, `NON_DESTRUCTIVE`, `FULL`); `admitted_names(registry, admission)` | pure |
| `safety.py` | `SafetyVerdict` (frozen dataclass); `safety_verdict(routed, path) -> SafetyVerdict`; `SAFETY_TERMINAL_CLASSES = ("T1a", "T1b", "T2", "T3", "T4", "T5")` | pure |
| `schema_v3.py` | `SemanticRouteDecisionV3` (pydantic, `extra="forbid"`), `PLANE_VALUES`, `CLARIFY_REASONS_V3`, `REASON_CODES_V3`; `validate_v3(raw, catalog_families) -> SemanticRouteDecisionV3 \| RouterFailure` | pure |
| `catalog_v3.py` | `ROUTER_FAMILY_MAP_V1`; `router_families(cards)`; `build_catalog_v3(cards, kb_card) -> (payload, digest)` (READ cards only); `_PLANE_TOOLS` is imported from `cards.py` | pure |
| `kb_card.py` | `KBCard`; `build_kb_card(kb_records, kb_ids)` (pure; positional `kb_ref`, bounded fields, digest); `KBCardCache` (300 s TTL, keyed by sorted `kb_ids`); `fetch_kb_card(core_client, kb_ids)` (async, failure → empty card + `kb_card_unavailable`). Not called when OP-7 is declined | pure + one I/O seam |
| `plane_resolution.py` | `effective_hint(request) -> Hint \| Conflict`; `resolve_planes(verdict, decision_or_failure, hint, threshold, path) -> ServedPlan`. `ServedPlan` = `{kind ∈ RAG\|LOOP\|CLARIFY\|CONSEQUENTIAL_CLARIFY\|TERMINAL\|STREAM_409\|SSE_RAG, admission, planes, families, plane_source, kb_tool}` | pure |
| `plane_memory.py` | `PlaneMemory` (bounded LRU 2 000, TTL 1 800 s, categorical record, `record_version=1`); key `(tenant_id, principal_id, session_id)` | in-process state |
| `routing_record.py` | `RoutingRecord` (closed field set, spec §12.1); `emit(record)` → `logger.info` + diagnostics ring; `ShadowRingV3`; `ShadowDispatcher` (fire-and-forget, semaphore 4, skip-and-count when saturated) | pure + logging |

The decision logic is pure (`safety_verdict`, `validate_v3`,
`resolve_planes`, `admitted_names`). The corpus replay harness
therefore exercises the exact production logic with a fake router
(spec §16.3).

### 2.2 Changed modules (`retriva-gateway`)

| File | Change | Flag-off behavior |
|---|---|---|
| `src/retriva_gateway/agent/tools.py` | `ToolDefinition` (`:124-136`) gains the **required** `effect`; all 75 tools declare it per spec §1.4 F-1; `destructive=True` requires `STATE_CHANGE`. `build_kb_tools()` → `search_knowledge_base` (`effect="READ"`). `ToolContext` (`:140-180`) gets an additive `kb_ids: List[str] = []`. `build_default_tool_registry` (`:4622`) appends KB tools only when `AGENT_KB_TOOL_ENABLED` | declaration only (U-4); KB tool absent |
| `src/retriva_gateway/agent/loop.py` | `run_agent_loop` (`:508-522`) gets additive `admission: Admission` (default `FULL`; `read_only_only=True` maps to `NON_DESTRUCTIVE`), `routed_families: Optional[List[str]] = None`, `citation_sink: Optional[list] = None`. The filter at `:555-565` and the re-check at `:434` use `admitted_names`. The KB rule and the routing context line are appended | `AGENT_SYSTEM_PROMPT` (`:59`) unchanged; no line |
| `src/retriva_gateway/api/v2/chat.py` | `_run_agent_mode` (`:53-123`): the attachment branch (`:77-82`) calls `safety_verdict` and emits the record; the forced branch (`:83-89`) and the streaming branch (`:90-123`) apply `effective_hint`, with the streaming gate first. `_forced_agent_route` (`:259-345`): its read-only marker becomes `PURE_READ`, except T1b which keeps `NON_DESTRUCTIVE` (D-32). `_resolve_semantic` (`:834-910`): the v2 `FAMILY` call (`:889`) uses `PURE_READ` (D-32) and delegates to `resolve_planes` when `AGENT_PLANE_ROUTER_MODE != off`. `_agent_chat` (`:647-761`) gains `admission`, `routed_families` and `kb_tool` and fills `citations` and `routing` from the loop result | with the 050 flags off: today's code paths, plus U-3 (`PURE_READ` on `:889`/`:955`) and U-5 (attachment record) |
| `src/retriva_gateway/core/routing/deterministic.py:709` | (a) `e\s+se` → `\be\s+se\b`; (b) the clause-initial subjunctive alternative (spec §5.5) | U-1, U-2 per OP-3 |
| `src/retriva_gateway/core/routing/cards.py` | `_PLANE_TOOLS = {"search_knowledge_base": "KB"}`. `derive_cards` (`:185-215`) skips plane tools before the unmapped-tool check (`:205-213`) | v2 payload and digest byte-identical |
| `src/retriva_gateway/core/routing/semantic.py` | none for v2. `in_semantic_band` (`:167-182`) and the band (`:156-164`) are ratified as-is (D-22) | unchanged |
| `src/retriva_gateway/core/routing/metrics.py` | 9 new names in `METRIC_NAMES` (spec §12.2), with bounded label sets | counters exist but stay at 0 (except `attachment_route_total`, U-5) |
| `src/retriva_gateway/core/routing/classifier.py` / the transport used by the semantic router | an additive `schema_version="3"` request builder reusing the same HTTP client and failure taxonomy, with its own timeout setting | v2 requests byte-identical |
| `src/retriva_gateway/core/models.py:50-73` | `ChatRequest.plane_hint: Literal["auto","kb","data"] = "auto"`. `CapabilitiesResponse` (`:31-39`) gets an additive `plane_routing: bool = False` | the field is accepted and ignored; `plane_routing=false` |
| `src/retriva_gateway/config.py` | 5 settings (spec §13.1), defaults off. A `_validate_plane_router_policy` model validator after `_validate_semantic_router_policy` (`:228-247`) | defaults reproduce today |
| `src/retriva_gateway/api/v2/capabilities.py:21` | report `plane_routing = AGENT_PLANE_HINT_ENABLED` | `false` |
| `docs/openapi.yaml` | `ChatRequest` documents the existing `session_id`, `tools_enabled`, `attachment_ids` and `force_deterministic` (a documentation correction), plus `plane_hint`. The chat response gets `routing` and `citations[].evidence_class`. `CapabilitiesResponse.plane_routing` | documentation only |

### 2.3 Request path state machine (non-streaming, no attachment)

```
engine = route_non_streaming(msg, ctx)            # unchanged except D-5
v = safety_verdict(engine, path="nonstream")
hint = effective_hint(request)                    # only if AGENT_PLANE_HINT_ENABLED
if v.terminal:                 → today's served path for (v.class, hint)   # no router call
if hint == "kb":               → Core RAG
if hint == "data":             → consequential clarify if v.write_suspected
                                 else loop(admission=PURE_READ)           # no router call
mode = settings.AGENT_PLANE_ROUTER_MODE
if mode == "off":              → today's code (v2 band etc., with D-32)
if mode == "shadow":           ShadowDispatcher.submit(v3_router(...))    # fire-and-forget
                               → today's code
hints = categorical(v, PlaneMemory.get(key), ctx flags)
catalog = build_catalog_v3(read_cards, kb_card if OP-7 else None)
out = await v3_router(msg, hints, catalog)        # exactly one call, bounded
plan = resolve_planes(v, out, hint="auto", threshold)
serve(plan); PlaneMemory.put(key, plan); emit(RoutingRecord)
```

**Ordering invariant.** In mode `active` the v2 semantic call and the
Phase D classifier are **not** called for the same turn. There is at
most one router call per turn, and none for T1–T5 or hint paths. In
`shadow` the v3 call is an additional, content-free, cost-bounded call
that never delays the response.

## 3. Core modules (`retriva-core`)

| File | Change |
|---|---|
| `src/retriva/intent_classification/semantic.py` | `_SEMANTIC_SYSTEM_PROMPT_TEMPLATE_V3` and `PROMPT_VERSION_V3 = "3"` (new constants; the v2 `_SEMANTIC_SYSTEM_PROMPT_TEMPLATE` at `:142` and `PROMPT_VERSION = "2"` at `:45` are unchanged); `DECISION_SCHEMA_V3`; `build_messages_v3(message, hints, catalog)`; a strict v3 parse mirroring the v2 one, whose `families` enum is **built per request from the catalog's family names** (bounded: ≤ 16 names matching `^[A-Z][A-Z0-9_]{1,31}$`; malformed catalog → `INVALID_CATALOG`). The v2 `DECISION_VALUES` (`:49`) and `FAMILY_VALUES` (`:48`) are untouched |
| `src/retriva/openai_api/routers/intent_classification.py` | a new `schema_version == "3"` branch beside the v2 branch (`:286-300`), behind `INTENT_CLASSIFIER_PLANE_V3_ENABLED`; otherwise typed `UNSUPPORTED_PROMPT_VERSION`. The same budget formula (`:333-337`) over the **v3 settings**. Log line: `model=<configured id> prompt=semantic/v3 outcome=<category> latency_ms=` (no content) |
| `src/retriva/config.py` (next to `intent_classifier_timeout_seconds` at `:186-187`) | `intent_classifier_plane_v3_enabled: bool = False`; `intent_classifier_plane_v3_timeout_seconds: float = 8.0`; `intent_classifier_plane_v3_max_retries: int = 0`. The shared v2/Phase D settings are unchanged |
| `src/retriva/ingestion_api/routers/v2_retrieval.py:42-46` | log `query_len` and `query_sha12` instead of `query[:50]` (D-27). The `:137-140` raw `detail` is left as-is (OP-19); the gateway never forwards it |

Core owns retrieval. The KB tool adds **no** Core retrieval route and
**no** retrieval semantics (§9, §17). It pins `retrieval_mode="vector"`
on the existing route, so the graph branch (`v2_retrieval.py:66-80`) is
not taken. Core's `chat_completions.py:553-558` tools path ("pure LLM
proxy … No retrieval") is unchanged.

## 4. WebUI (`retriva-webui`)

| File | Change |
|---|---|
| `src/features/chat/chatStore.ts:14-25, 72-73, 94` | `forcedRouting: boolean` → `planePreference: "auto" \| "kb" \| "data"` (kept per session and reset on a new chat, as today). A `setForcedRouting` compatibility wrapper maps true → data and false → auto. A per-chat `sessionId` (crypto random), created on a new chat |
| `src/features/chat/components/ChatContainer.tsx:35, 283-295` | a segmented control when `capabilities.plane_routing`, else today's switch. A source badge from `routing.planes` |
| `src/api/gateway-client.ts:163-193` | the body adds `plane_hint` when not auto, plus `force_deterministic: true` when data (back-compatible with an older gateway). Auto sends neither. **`session_id` is sent on every turn only when `plane_routing=true`**; otherwise the body is byte-identical to today. `tools_enabled` stays attachment-only |
| `src/locales/{it,en}.json:44-45` | labels and tooltip |
| tests | `src/api/gateway-client.test.ts:40-72`, `ChatContainer.test.tsx`, `src/locales/chat-routing.test.ts` |

## 5. Deployment (`retriva-local-containerized-deployment`)

- `.env.example`: the five gateway settings and the three Core settings,
  commented out with their defaults, next to the Spec 040 block
  (`:702-707`) and the classifier block (`:719-737`).
- Proposed timeout values per OP-11, with the budget comment.
- A new test (`tests/test_plane_router_budget.py`) parses `.env.example`
  **and the code defaults** (imported from both settings modules). It
  asserts:
  - v3: `AGENT_PLANE_ROUTER_HTTP_TIMEOUT_SECONDS > INTENT_CLASSIFIER_PLANE_V3_TIMEOUT_SECONDS × (1 + INTENT_CLASSIFIER_PLANE_V3_MAX_RETRIES) + 2`
    (code defaults: 12 > 8 × 1 + 2 = 10);
  - v2: the same inequality for `AGENT_SEMANTIC_ROUTER_HTTP_TIMEOUT_SECONDS`
    over the shared settings (code defaults: 35 > 10 × 2 + 2 = 22).

  The `cust_0007` profile fails the v2 inequality today (35 < 20 × 2 +
  2 = 42). The profile fix is an owner-authorized Phase 4 configuration
  step (OP-25), not a pack change.

## 6. Data and trust boundaries

| Datum | Source | Trust | Sent to router provider | Sent to chat LLM | Logged |
|---|---|---|---|---|---|
| message | user | untrusted | yes (truncated, untrusted framing) | yes (as today) | no |
| safety hints | engine | trusted, categorical | yes | no | yes (categorical) |
| tool cards (READ only) | ToolRegistry | trusted | yes (as v2) | no | digest only |
| KB card (name, description) | Core KB registry, admin-authored | trusted, bounded | **yes, new, only if OP-7** | no | digest only |
| previous planes/families | PlaneMemory | trusted, categorical | yes | as the routing line | yes |
| KB ids | request | trusted | **no** (positional `kb_ref`) | no | no |
| KB chunks | Core retrieval | untrusted content | no | yes (as on the RAG path) | no |
| router output | router | provider-generated; validated; cannot raise admission | n/a | as the routing line only | categorical fields |

## 7. Failure modes

| Failure | Behavior | Metric |
|---|---|---|
| router timeout / 5xx / invalid JSON / unknown value | pure-read fallback (or the consequential clarification if `write_suspected`) | `plane_router_failure_total{category}`, `plane_fallback_total{reason}` |
| confidence below threshold | the same | `plane_fallback_total{reason=below_threshold}` |
| shadow dispatcher saturated | shadow call skipped; served path unaffected | `plane_router_failure_total{category=shadow_skipped}` |
| KB registry unavailable | empty KB card; the router still runs | `plane_router_failure_total{category=kb_card_unavailable}` |
| request has no `kb_ids` | the tool returns `kb_not_selected` without calling Core | `kb_tool_call_total{outcome=not_selected}` |
| retrieval 404/422 | typed `kb_not_found` | `kb_tool_call_total{outcome=not_found}` |
| retrieval timeout/5xx | typed `kb_unavailable`; the loop continues with data tools; the answer must state the gap (§6) | `kb_tool_call_total{outcome=error}` |
| `kb_ids` outside the request | `identifier_not_allowed` | `kb_tool_call_total{outcome=rejected}` |
| a model calls a tool outside its admission | `tool_not_allowed` (`loop.py:434`) | `admission_total{level, path}` plus the existing tool counters |
| a tool registered without `effect` | registry construction fails at startup | n/a (CI test) |
| PlaneMemory miss or restart | no hint | none |
| Core v3 flag off while the gateway is active | `UNSUPPORTED_PROMPT_VERSION` → router failure → pure-read fallback. Startup cannot check this; the Phase 4 readiness check does | `plane_router_failure_total{category=unsupported_prompt_version}` |

## 8. Composition with Spec 049 (file-level)

| File | Spec 049 | Spec 050 | Conflict handling |
|---|---|---|---|
| `agent/tools.py` | two tools, presence summary, resolver description variant | `effect` on every tool (including 049's two: `READ`), `build_kb_tools`, `ToolContext.kb_ids` | the second lander adds `effect` to the other pack's tools; the completeness test fails until it does |
| `core/routing/cards.py` | `_TOOL_FAMILY_OVERRIDES` entries | `_PLANE_TOOLS` | different constants |
| `agent/loop.py` | prompt variant (16c/16d-P) | appended KB rule, routing line, `admission` | the 050 additions append to whichever prompt variant is active |
| `core/routing/catalog_v3.py` | none | `ROUTER_FAMILY_MAP_V1` names the 049 tools **by name**; a missing tool is simply absent | no import dependency |
| `tests/test_tool_effects.py` | — | the pinned `READ` list | lists 049's tools only once they are registered |
