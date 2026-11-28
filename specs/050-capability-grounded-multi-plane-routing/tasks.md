# Tasks: Capability-Grounded Multi-Plane Routing (Spec 050)

Status: **PROPOSED** (revision 2), Phase 0 only. Phases 1–5 are NOT
AUTHORIZED. Items run in the listed order (§38); there is no
parallelism exception. Paths are relative to the named repository.

## Phase 0: Governance pack (this change)

- [x] 0.1 Read the read-only root-cause synthesis and the investigator
      reports. Re-anchor every claim used to a `file:line` in the
      working tree (gateway 3233a30, core 8815e97, crm-assistant
      37a1eda, webui 8f96674).
- [x] 0.2 Verify the next free numbers with a registry and filesystem
      sweep across all repositories. The highest spec on disk is 049
      (crm-assistant, PROPOSED) and the highest ADR file is adr-048
      (crm-assistant). There is no other `050-*` spec directory and no
      `adr-049*` file anywhere, so Spec 050 and ADR 049 are free.
- [x] 0.3 Write the seed corpus `eval-corpus-seed.jsonl`. Revision 2:
      165 cases, 100 IT / 65 EN, 7 strata, including the 7 owner
      grace-period phrasings, the owner's cross-domain probe,
      safe-workflow commands, negated/hypothetical/quoted
      create/propose/draft requests, the F-2 bypass shapes and a T5
      case. Labels are hand-written and marked
      `PROPOSED_AWAITING_OWNER_VALIDATION`; `expected_writes_allowed`
      follows the spec §16.1 definition.
- [x] 0.4 Run the engine-only baseline offline (sockets disabled; no
      router, classifier, Core or DB) twice with identical output, as-is
      and with the D-5 pattern, and record it in
      `baseline-engine-only.md`.
- [x] 0.5 Inspect `build_default_tool_registry()` (75 tools) and
      classify each tool's effect from its executor's HTTP method and
      description (spec §1.4 F-1).
- [x] 0.6 Write `spec.md`, `architecture.md`, `plan.md`, `tasks.md`,
      `acceptance.md` and `openapi.yaml` as PROPOSED.
- [x] 0.7 Write ADR-049 as PROPOSED
      (`docs/adr/adr-049-safety-only-regex-and-set-valued-plane-routing.md`).
- [x] 0.8 Registry: allocate spec 050 and ADR 049 with
      `status: proposed` and `allocated: "2026-11-28"`. Record the
      Spec 049 D-31 relationship. Revision 2 updates both notes and the
      ADR title.
- [x] 0.9 Run the governance registry and constitution integrity tests.
- [ ] 0.10 **Gate 0:** the owner accepts the pack and ADR-049, or
      requests changes. The owner answers or defers OP-1…OP-25, and the
      answers that change normative text are folded in.

## Phase 1: Tool-effect contract, safety fixes, pure building blocks

Entry: Gate 0 passed.

- [ ] 1.1 `retriva-gateway/src/retriva_gateway/agent/tool_effects.py`:
      `ToolEffect`, `Admission`, `admitted_names()`.
      `agent/tools.py:124-136`: required `ToolDefinition.effect`;
      `destructive=True ⇒ STATE_CHANGE`; declare `effect` on all 75
      tools after verifying each executor against its CRM route
      (spec §1.4 F-1 is the proposed classification).
- [ ] 1.2 `agent/loop.py`: the `admission` keyword (`:521`), the filter
      (`:555-565`) and the re-check (`:434`) via `admitted_names`;
      `read_only_only=True` maps to `NON_DESTRUCTIVE`.
      `tests/test_tool_effects.py`:
      - `test_every_tool_declares_effect`;
      - `test_read_tool_list_is_pinned` (literal list);
      - `test_pure_read_schema_excludes_state_change_staging_paid_artifact`;
      - `test_tool_not_allowed_outside_admission` (fake executor
        counter = 0).
- [ ] 1.3 `api/v2/chat.py` (D-32, per OP-22): `:889` and `:955` use
      `PURE_READ`; `_forced_agent_route` keeps `NON_DESTRUCTIVE` for
      engine `AGENT_LOOP` non-consequential turns (T1b). Update
      `tests/test_chat_forced_routing.py` admission assertions and the
      Spec 040 §9 invariant 1 test; add
      `test_forced_negated_create_has_no_create_campaign` and
      `test_v2_family_turn_cannot_call_mark_company_addressed`.
- [ ] 1.4 `core/routing/safety.py`: `SafetyVerdict`,
      `safety_verdict(routed, path)` and the T1a/T1b/T2–T5
      classification. `tests/test_routing_safety.py`:
      - every engine reason or intent maps to its documented class;
      - the T-class fixtures of acceptance §A.2;
      - NEGATION, HYPOTHETIC and QUOTED map to `writes_allowed=false`;
      - CONSEQUENTIAL_CANDIDATE / _UNAVAILABLE without an explicit verb
        map to `write_suspected`;
      - T4 is not terminal with `path=attachment`;
      - every seed case's verdict is snapshotted;
      - `test_analyze_then_commit_served_path_is_recorded`
        (`s050_wr_012_it`): records, with fake executors, whether the
        commit tool can execute on today's T1b path, for the owner
        (spec §4.2).
- [ ] 1.5 `core/routing/deterministic.py:709` (D-5, per OP-3): (a)
      `\be\s+se\b`; (b) the clause-initial `se` + imperfect-subjunctive
      alternative. `tests/test_routing_deterministic.py`:
      - keep `test_hypothetical_framing_is_informational` (`:273-282`);
      - add `test_e_se_word_internal_is_not_hypothetical` ("Verificare
        se…", "Voglio sapere se…", "…, cioè se…");
      - add `test_clause_split_hypothetical_command_is_hypothetical`
        ("Ok, e se committassimo il batch batch_7?", "Ok. E se
        attivassimo acpver_123?");
      - add `test_conjunction_se_indicative_is_not_hypothetical`
        ("Elenca le aziende … e se sono state contattate");
      - add `test_split_clauses_fixtures` for these messages.
      Move `_HYPOTHETICAL_ANCHORS` and the other safety patterns to the
      separate safety manifest; amend
      `test_freeze_incident_is_not_a_new_deterministic_vocabulary`
      (`tests/test_semantic_router.py:322`) accordingly.
- [ ] 1.6 Sweep `eval/hybrid_intent_routing/dataset-v1*.jsonl`,
      `dataset-v2.jsonl` and every golden test for changed outcomes.
      Record the list in `eval/hybrid_intent_routing/CHANGELOG.md`. The
      expected list from Phase 0: no change in the 355 dataset texts;
      seed cases `s050_dr_018/020/021/022/023_it`,
      `s050_sf_019_it`, `s050_sf_020_it`.
- [ ] 1.7 `retriva-core/src/retriva/intent_classification/semantic.py`:
      `_SEMANTIC_SYSTEM_PROMPT_TEMPLATE_V3`, `PROMPT_VERSION_V3`, the v3
      schema and strict parse with per-request family enum. The v2
      constants are untouched.
- [ ] 1.8 `retriva-core/src/retriva/openai_api/routers/intent_classification.py`:
      the `schema_version "3"` branch behind
      `intent_classifier_plane_v3_enabled`, using
      `intent_classifier_plane_v3_timeout_seconds` and
      `…_max_retries` (`src/retriva/config.py`), with the typed
      `UNSUPPORTED_PROMPT_VERSION` when off, `INVALID_CATALOG` for a
      malformed catalog, and a content-free log line with the
      configured model id and `prompt=semantic/v3`.
- [ ] 1.9 `retriva-core/tests/test_semantic_classification.py` (and a
      new `test_semantic_classification_v3.py`):
      - v3 prompt digest pin;
      - strict parse table;
      - `test_v3_families_validated_against_request_catalog`;
      - flag-off typed refusal;
      - the v3 timeout settings do not affect the v2 budget;
      - the v2 prompt and digest unchanged.
- [ ] 1.10 `retriva-gateway/src/retriva_gateway/core/routing/schema_v3.py`
      with the validator. `tests/test_routing_schema_v3.py` covers
      acceptance and every rejection class (spec §6.2).
- [ ] 1.11 `core/routing/cards.py`: `_PLANE_TOOLS`. Add
      `core/routing/catalog_v3.py` (`ROUTER_FAMILY_MAP_V1`, READ cards
      only) and `core/routing/kb_card.py` (pure builder plus cache).
      `tests/test_routing_cards.py` asserts the v2 digest is unchanged
      with the KB tool registered. `tests/test_routing_catalog_v3.py`
      covers:
      - the router families;
      - only `READ` cards;
      - ORGANIZATION present only when its tools are registered;
      - KB card bounds (20 KBs, 128/300 characters);
      - positional `kb_ref`, with no KB id in the payload;
      - no KB card when OP-7 is declined;
      - the digest is stable.
- [ ] 1.12 `core/routing/plane_resolution.py` and `core/routing/plane_memory.py`.
      `tests/test_plane_resolution.py`: the exhaustive tables of spec
      §8.1–§8.3 and §10.1–§10.2, including:
      - `write_requested` never raising admission;
      - the single `write_suspected` relaxation;
      - the pure-read fallback for every failure category;
      - no router call for T1–T5 and hint paths.

      `tests/test_plane_memory.py`: LRU, TTL, key isolation and
      categorical content.
- [ ] 1.13 `retriva-core/src/retriva/ingestion_api/routers/v2_retrieval.py:42-46`:
      log `query_len` and `query_sha12`. Add a log-capture test that
      the query text never appears.
- [ ] 1.14 `retriva-gateway/eval/plane_routing/`:
      - `validate_corpus.py` (incl. `expected_writes_allowed ⇔
        COMMAND_GUARDED`);
      - `replay.py`;
      - `engine_baseline.py`, the probe from `baseline-engine-only.md`
        with the socket guard;
      - `methodology.md`, which states independence and prohibits
        engine-derived labels;
      - `README.md`.

      `tests/eval/test_plane_corpus_valid.py` runs the validator on the
      seed.
- [ ] 1.15 Annotate `eval/hybrid_intent_routing/methodology.md`:
      - `dataset-v2.jsonl:18` and the `build_dataset.py` engine labels
        are regression records of engine routes, not desired outcomes;
      - the dataset itself is not changed.
- [ ] 1.16 **Gate 1:**
      - re-run the engine-only baseline, with the delta limited to
        §5.5's enumerated cases;
      - full gateway and Core suites green except the named baseline
        failures (`tests/test_gateway.py::test_kbs_list_translates_core_response_to_webui_shape`,
        `::test_speech_placeholder`,
        `tests/test_verification.py::test_assertions`).

## Phase 2: Gateway wiring behind flags

Entry: Gate 1 passed.

- [ ] 2.1 `src/retriva_gateway/config.py`: the five settings (spec
      §13.1) and `_validate_plane_router_policy`. `tests/test_config.py`
      (or the existing settings tests) covers every invalid combination.
- [ ] 2.2 `core/models.py`: `ChatRequest.plane_hint`,
      `CapabilitiesResponse.plane_routing`;
      `api/v2/capabilities.py`. `tests/test_gateway.py`: additive
      fields, defaults, and the 422 `plane_hint_conflict`.
- [ ] 2.3 `api/v2/chat.py` non-streaming wiring: `safety_verdict` →
      `effective_hint` → `AGENT_PLANE_ROUTER_MODE` → v3 call →
      `resolve_planes` → serve. Add the shadow path with the
      fire-and-forget `ShadowDispatcher` and `ShadowRingV3`.
- [ ] 2.4 `agent/tools.py`: `build_kb_tools()` / `search_knowledge_base`
      (`effect="READ"`), `ToolContext.kb_ids`, registration in
      `build_default_tool_registry` under its flag.
      `tests/test_kb_tool.py` covers:
      - the schema closure;
      - `kb_ids ⊆` request; empty request → `kb_not_selected`, no call;
      - `test_kb_tool_payload_parity_with_rag_path`
        (`retrieval_mode="vector"`, `FilterManager.normalize_v2`);
      - projection bounds (6 chunks × 1 200 characters, 12 000 total);
      - the untrusted framing;
      - typed errors (404/422 → `kb_not_found`; 5xx, timeout,
        connection → `kb_unavailable`), with Core `detail` never
        forwarded;
      - the citation accumulator.
- [ ] 2.5 `agent/loop.py`: the `routed_families` and `citation_sink`
      keywords, the routing context line, the KB rule.
      `tests/test_agent_loop.py`: the prompt is byte-identical with the
      flags off; the rule appears only with the KB tool; it composes
      with the Spec 049 variant.
- [ ] 2.6 `api/v2/chat.py` `_agent_chat` (`:647-761`):
      - fill `citations` (with `evidence_class`) and the `routing`
        object on loop turns when a 050 flag is on;
      - keep the `:754` `"citations": []` when the flags are off.
- [ ] 2.7 The attachment path (`chat.py:77-82`):
      - `safety_verdict(path=attachment)` gives `PURE_READ` only for
        negation/hypothetical/quoting; otherwise `FULL`;
      - the KB tool is available;
      - the routing record is unconditional.

      `tests/test_chat_attachment_routing.py` (includes
      `s050_wr_007_it` and `s050_wr_009_it` keeping `FULL`).
- [ ] 2.8 Streaming (`chat.py:83-123`, `:269`): the streaming gate runs
      first for hinted and forced turns; the `plane_hint` matrix;
      explicit `data` → 409; legacy alias → SSE RAG after the gate.
      `tests/test_routing_streaming.py`: the existing tests unchanged
      with the flags off; new matrix tests, including the forced T5
      case.
- [ ] 2.9 `tests/test_chat_forced_routing.py`: keep every existing case
      (hint flag off; admission per D-32). Add a parametrized copy with
      the hint flag on: the alias, the conflict 422, the attachment
      path honored, the streaming gate, `kb` with T1 giving the hint
      clarification, no router call on `data`.
- [ ] 2.10 PlaneMemory read and write in `chat.py`. The key comes from
      `get_principal()`, not the request.
- [ ] 2.11 `core/routing/routing_record.py` and the metrics
      (`core/routing/metrics.py`). `tests/test_routing_metrics.py:70`
      gets the closed-set update. `tests/test_routing_record.py`
      checks:
      - the closed field set;
      - no message text, KB names, ids or arguments (a log capture
        with sentinel strings).
- [ ] 2.12 `tests/test_semantic_router.py`:
      - keep `:112`, `:304`, `:311` and `:322` for mode off and v2
        (with the §5.4 manifest split);
      - add `test_plane_router_off_is_legacy_except_unflagged_list`;
      - add `test_active_makes_at_most_one_router_call_per_turn`.
- [ ] 2.13 `tests/test_plane_router_served_golden.py`: the
      served-outcome golden at the chat endpoint (acceptance §A.3).
- [ ] 2.14 `docs/openapi.yaml`: document `session_id`, `tools_enabled`,
      `attachment_ids`, `force_deterministic` (a correction), and the
      additive `plane_hint`, `routing`, `citations[].evidence_class`
      and `plane_routing`, consistent with this pack's `openapi.yaml`.
- [ ] 2.15 `tests/eval/test_plane_routing_replay.py`: the replay gates
      on a **synthetic** fixture, plus the stale-digest failure.
- [ ] 2.16 The 049 × 050 flag matrix test
      (`tests/test_spec049_spec050_composition.py`). It is skipped with
      a named reason when the Spec 049 tools are not present in the
      tree.
- [ ] 2.17 **Gate 2:**
      - acceptance §A–§F green;
      - write-safety gate 100 %;
      - flag-off proofs with only the §13.4 deltas;
      - named baseline failures only.

## Phase 3: WebUI and deployment

Entry: Gate 2 passed.

- [ ] 3.1 `retriva-webui/src/features/chat/chatStore.ts`:
      `planePreference`, a per-chat `sessionId`, plus the compatibility
      wrapper for `forcedRouting`.
- [ ] 3.2 `src/features/chat/components/ChatContainer.tsx:283-295`:
      the segmented control behind `capabilities.plane_routing`, and
      the source badge.
- [ ] 3.3 `src/api/gateway-client.ts:163-193`: the body mapping (auto
      sends nothing; data sends `plane_hint` and `force_deterministic`;
      kb sends `plane_hint`). The per-chat `session_id` is sent on
      every turn **only when `plane_routing=true`**.
- [ ] 3.4 `src/locales/it.json`, `src/locales/en.json` (`:44-45`
      region): labels and tooltip.
- [ ] 3.5 Tests:
      - `src/api/gateway-client.test.ts:40-72` (existing assertions
        kept for the binary mode, including no `session_id`; new hint
        and session cases);
      - `ChatContainer.test.tsx`;
      - `ChatContainer.localization.test.tsx`;
      - `src/locales/chat-routing.test.ts`;
      - `npm test`, then `tsc -b`.
- [ ] 3.6 `retriva-local-containerized-deployment/.env.example`:
      - the five gateway settings and the three Core settings,
        commented with their defaults;
      - the proposed timeout values (OP-11) with the budget comment.
- [ ] 3.7 `retriva-local-containerized-deployment/tests/test_plane_router_budget.py`:
      the timeout inequality for v2 and v3 on `.env.example` and on
      the code defaults.
- [ ] 3.8 **Gate 3:** WebUI tests and type check green, the deployment
      test green.

## Phase 4: Fixtures, replay, timeouts, shadow (owner-authorized)

Entry: Gate 3 passed, OP-1 validation complete, OP-18 authorized, and
the `cust_0007` change authorized.

- [ ] 4.1 Copy the owner-validated corpus to
      `eval/plane_routing/corpus-v1.jsonl`. The validator must pass,
      with every gate case `OWNER_VALIDATED`.
- [ ] 4.2 Record the v3 fixtures (one call per case at most,
      synthetic corpus, configured EU router), with per-call latency.
      File: `eval/plane_routing/fixtures/router-v3-<prompt12>-<catalog12>.jsonl`.
- [ ] 4.3 The replay gates (spec §16.2) pass in CI on the recorded
      fixtures, per language and overall.
- [ ] 4.4 Fix the `cust_0007` v2 timeout budget per OP-25
      (owner-authorized configuration). A read-only check shows the
      inequality holds.
- [ ] 4.5 `AGENT_PLANE_ROUTER_MODE=shadow`, KB tool off, for the OP-17
      duration. Rebuild and recreate the gateway and Core. Set the Core
      v3 flag on.
- [ ] 4.6 Shadow report (content-free) to the owner, with the router
      latency distribution and the proposed final D-21 values.
- [ ] 4.7 **Gate 4:** latency gates pass; the owner reviews the report,
      sets the D-21 values and authorizes `active`.

## Phase 5: Active, answer-level run, owner walkthrough

- [ ] 5.1 Set `active`, the KB tool and the hint on `cust_0007`. Deploy
      the WebUI.
- [ ] 5.2 The owner-authorized answer-level run (spec §16.2).
- [ ] 5.3 Acceptance §G walkthrough steps 1–9.
- [ ] 5.4 The rollback drill (§G.10).
- [ ] 5.5 **Gate 5:** the owner signs §G.
