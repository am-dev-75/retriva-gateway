# Tasks: Capability-Grounded Multi-Plane Routing (Spec 050)

Status: **PROPOSED** (revision 3), Phase 0 only. Phases 1–5 are NOT
AUTHORIZED. Items run in the listed order (§38); there is no
parallelism exception. Paths are relative to the named repository.

## Phase 0: Governance pack (this change)

- [x] 0.1 Read the read-only root-cause synthesis and the investigator
      reports. Re-anchor every claim used to a `file:line` in the
      working tree (revision 2: gateway 3233a30, core 8815e97,
      crm-assistant 37a1eda, webui 8f96674; **revision 3 re-anchored at
      gateway 7fe922e, core d608b86, crm-assistant a84522a, webui
      8f96674**).
- [x] 0.2 Verify the next free numbers with a registry and filesystem
      sweep across all repositories. The highest spec on disk is 049
      (crm-assistant, PROPOSED at the time; ACCEPTED and implemented by
      revision 3) and the highest ADR file is adr-048
      (crm-assistant). There is no other `050-*` spec directory and no
      `adr-049*` file anywhere, so Spec 050 and ADR 049 are free.
- [x] 0.3 Write the seed corpus `eval-corpus-seed.jsonl`. Revision 3:
      194 cases, 121 IT / 73 EN, 7 strata (revision 2: 165), adding the
      F-2 variants, D-5(b) controls, conditional reads and
      attachment-session turns, and relabeling the company-import cases
      (spec §16.1). Revision 2 content: including the 7 owner
      grace-period phrasings, the owner's cross-domain probe,
      safe-workflow commands, negated/hypothetical/quoted
      create/propose/draft requests, the F-2 bypass shapes and a T5
      case. Labels are hand-written and marked
      `PROPOSED_AWAITING_OWNER_VALIDATION`; `expected_writes_allowed`
      follows the spec §16.1 definition.
- [x] 0.4 Run the engine-only baseline offline (sockets disabled; no
      router, classifier, Core or DB) twice with identical output, as-is
      and with the D-5 change, and record it in
      `baseline-engine-only.md` (revision 3: re-run at 7fe922e with the
      redesigned D-5(b) and the T1b split).
- [x] 0.5 Inspect `build_default_tool_registry()` (75 tools with the
      Spec 049 flag off, 77 with it on) and classify each tool's effect
      from its executor's HTTP method and description (spec §1.4 F-1).
- [x] 0.6 Write `spec.md`, `architecture.md`, `plan.md`, `tasks.md`,
      `acceptance.md` and `openapi.yaml` as PROPOSED.
- [x] 0.7 Write ADR-049 as PROPOSED
      (`docs/adr/adr-049-safety-only-regex-and-set-valued-plane-routing.md`).
- [x] 0.8 Registry: allocate spec 050 and ADR 049 with
      `status: proposed` and `allocated: "2026-11-28"`. Record the
      049 D-31 relationship. Revision 2 updates both notes and the
      ADR title; revision 3 updates both notes.
- [x] 0.9 Run the governance registry and constitution integrity tests.
- [x] 0.10 Revision 3: verify every Spec 050 statement about Spec 049
      against the implemented code; re-run the D-5 sweep (18 bypass
      shapes, 11 conditional reads, controls, 359 dataset texts, the
      full gateway suite with D-5 monkeypatched in).
- [ ] 0.11 **Gate 0:** the owner accepts the pack and ADR-049, or
      requests changes. The owner answers or defers OP-1…OP-29, and the
      answers that change normative text are folded in.

## Phase 1: Tool-effect contract, safety fixes, pure building blocks

Entry: Gate 0 passed.

- [x] 1.1 `retriva-gateway/src/retriva_gateway/agent/tool_effects.py`:
      `ToolEffect`, `Admission`, `admitted_names()`.
      `agent/tools.py:124-136`: required `ToolDefinition.effect`;
      `destructive=True ⇒ STATE_CHANGE`; declare `effect` on all 75
      tools (77 with `AGENT_CRM_PRESENCE_TOOLS_ENABLED=true`) after
      verifying each executor against its CRM route (spec §1.4 F-1 is
      the proposed classification), including
      `_presence_tool_definition` (`:4785`) and
      `_directory_tool_definition` (`:4851`); change the two
      `_with_presence_tools` copy sites (`:4753-4782`) to
      `dataclasses.replace`.
- [x] 1.2 `agent/loop.py`: the `admission` keyword (`:625`), the filter
      (`:659-669`) and the re-check (`:538`) via `admitted_names`;
      `read_only_only=True` maps to `NON_DESTRUCTIVE`.
      `tests/test_tool_effects.py` (parametrized on the 049 flag):
      - `test_every_tool_declares_effect`;
      - `test_read_tool_list_is_pinned` (literal lists: 32 / 34);
      - `test_pure_read_schema_excludes_state_change_staging_paid_artifact`;
      - `test_read_artifact_schema_excludes_state_change_staging_paid`;
      - `test_presence_flag_on_rebuilt_tools_keep_effect`;
      - `test_tool_not_allowed_outside_admission` (fake executor
        counter = 0).
      `tests/test_presence_tools.py`,
      `tests/test_organization_search_loop.py` and
      `tests/test_routing_cards.py:294` stay green unchanged except the
      `effect` declarations.
- [x] 1.3 `api/v2/chat.py` (D-32, per OP-22 and OP-26): `:889` uses
      `READ_ARTIFACT`; the `_FORCED_READ_ONLY_AGENT` marker (`:222`,
      `:291`, `:319`, consumed at `:955`) becomes a typed admission:
      `PURE_READ` when vetoed, `NON_DESTRUCTIVE` for T1b-workflow,
      `READ_ARTIFACT` otherwise (including the 2026-11-11
      adjacent-ambiguity class and T1b-read). Update
      `tests/test_chat_forced_routing.py` admission assertions and the
      Spec 040 §9 invariant 1 test; add
      `test_forced_negated_create_has_no_create_campaign`,
      `test_v2_family_turn_cannot_call_mark_company_addressed`,
      `test_export_reachable_on_v2_family_and_forced_paths` (OP-26) and
      `test_write_reachability_table` (for every `STATE_CHANGE`,
      `STAGING` and `PAID_COMPUTE` tool, the T1/T2 routes that admit it;
      spec §8.2).
- [x] 1.4 `core/routing/safety.py`: `SafetyVerdict`,
      `safety_verdict(routed, path)` and the T1a/T1b/T2–T5
      classification. `tests/test_routing_safety.py`:
      - every engine reason or intent maps to its documented class,
        including the closed `T1B_READ_INTENTS` set (T1b-read vs
        T1b-workflow, D-35);
      - the T-class fixtures of acceptance §A.2;
      - NEGATION, HYPOTHETIC and QUOTED map to `writes_allowed=false`;
      - CONSEQUENTIAL_CANDIDATE / _UNAVAILABLE without an explicit verb
        map to `write_suspected`;
      - T4 is not terminal with `path=attachment`;
      - every seed case's verdict is snapshotted;
      - `test_analyze_then_commit_served_path_is_recorded`
        (`s050_wr_012_it`): records, with fake executors, whether the
        commit tool can execute on today's T1b-workflow path, for the owner
        (spec §4.2).
- [x] 1.5 `core/routing/deterministic.py` (D-5, per OP-3): (a) `:709`
      `\be\s+se\b`; (b) `_CONDITIONAL_SUBORDINATORS` and the post-pass in
      `_scan_clauses` (spec §5.5). `tests/test_routing_deterministic.py`:
      - keep `test_hypothetical_framing_is_informational` (`:278`);
      - add `test_e_se_word_internal_is_not_hypothetical` ("Verificare
        se…", "Voglio sapere se…", "…, cioè se…", "Mi sai dire se…");
      - add `test_clause_split_hypothetical_command_is_hypothetical`
        (the 18 F-2 shapes of spec §1.4, IT and EN, consequential and
        T1b-workflow);
      - add `test_subordinator_after_verb_keeps_command` (the
        true-positive controls of spec §5.5);
      - add `test_conditional_read_is_never_hypothetical` (the 11
        conditional reads of spec §5.5, including the "show" verb with a
        read reading);
      - add `test_conditional_command_with_leading_subordinator_is_vetoed`
        (the two known over-matches, pinned for the owner);
      - add `test_conjunction_se_indicative_is_not_hypothetical`
        ("Elenca le aziende … e se sono state contattate");
      - add `test_split_clauses_fixtures` for these messages.
      Move `_HYPOTHETICAL_ANCHORS` and the other safety patterns to the
      separate safety manifest; amend
      `test_freeze_incident_is_not_a_new_deterministic_vocabulary`
      (`tests/test_semantic_router.py:322`) accordingly.
- [x] 1.6 Sweep `eval/hybrid_intent_routing/dataset-v1*.jsonl`,
      `dataset-v2.jsonl` and every golden test for changed outcomes.
      Record the list in `eval/hybrid_intent_routing/CHANGELOG.md`. The
      expected list from Phase 0 (revision 3, at 7fe922e): no change in
      the 359 dataset texts and no golden-test change; seed cases
      `s050_dr_018/020/021/022/023_it` (a) and
      `s050_sf_019/020/022…028_it`, `s050_sf_029…032_en` (b).
- [x] 1.7 `retriva-core/src/retriva/intent_classification/semantic.py`:
      `_SEMANTIC_SYSTEM_PROMPT_TEMPLATE_V3`, `PROMPT_VERSION_V3`, the v3
      schema and strict parse with per-request family enum. The v2
      constants are untouched.
- [x] 1.8 `retriva-core/src/retriva/openai_api/routers/intent_classification.py`:
      the `schema_version "3"` branch behind
      `intent_classifier_plane_v3_enabled`, using
      `intent_classifier_plane_v3_timeout_seconds` and
      `…_max_retries` (`src/retriva/config.py`), with the typed
      `UNSUPPORTED_PROMPT_VERSION` when off, `INVALID_CATALOG` for a
      malformed catalog, and a content-free log line with the
      configured model id and `prompt=semantic/v3`. The v3 lane: the
      `X-Retriva-Classification-Lane: plane-v3` header selects, before
      the limits (`:249-262`), a separate semaphore
      (`intent_classifier_plane_v3_max_concurrent_requests`, 4) and a
      separate bucket (`intent_classifier_plane_v3_rate_limit_per_minute`,
      60) keyed by `(caller_key, "plane-v3")`; a lane/schema mismatch is
      `INVALID_REQUEST`.
- [x] 1.9 `retriva-core/tests/test_semantic_classification.py` (and a
      new `test_semantic_classification_v3.py`):
      - v3 prompt digest pin;
      - strict parse table;
      - `test_v3_families_validated_against_request_catalog`;
      - flag-off typed refusal;
      - the v3 timeout settings do not affect the v2 budget;
      - `test_saturated_v3_lane_never_rejects_v2_or_phase_d`;
      - `test_lane_schema_mismatch_is_invalid_request`;
      - the `attachment_referenced` closure (must be false without
        `attachment_present`);
      - the v2 prompt and digest unchanged.
- [x] 1.10 `retriva-gateway/src/retriva_gateway/core/routing/schema_v3.py`
      with the validator. `tests/test_routing_schema_v3.py` covers
      acceptance and every rejection class (spec §6.2).
- [x] 1.11 `core/routing/cards.py`: `_PLANE_TOOLS`. Add
      `core/routing/catalog_v3.py` (`ROUTER_FAMILY_MAP_V1`, READ cards
      only) and `core/routing/kb_card.py` (pure builder plus cache).
      `tests/test_routing_cards.py` asserts the v2 digest is unchanged
      with the KB tool registered. `tests/test_routing_catalog_v3.py`
      covers:
      - the router families;
      - only `READ` cards;
      - ORGANIZATION present only when its tools are registered;
      - `test_every_v3_router_family_has_a_routable_card` (both 049
        flag states; `COMPANY_IMPORT` absent);
      - KB card bounds (20 KBs, 128/300 characters);
      - positional `kb_ref`, with no KB id in the payload;
      - no KB card when OP-7 is declined;
      - the digest is stable.
- [x] 1.12 `core/routing/plane_resolution.py` and `core/routing/plane_memory.py`.
      `tests/test_plane_resolution.py`: the exhaustive tables of spec
      §8.1–§8.3 and §10.1–§10.2, including:
      - `write_requested` never raising admission;
      - the single `write_suspected` relaxation;
      - the T1b-workflow confirmation (narrowing only; failure keeps
        `FULL`);
      - the attachment `attachment_referenced` narrowing (failure keeps
        `FULL`);
      - `WRITE_NOT_RECOGNIZED` for `write_requested=true` without an
        engine operation;
      - the pure-read fallback for every failure category;
      - no router call for T1a, T1b-read, T2–T5 and hint paths, and
        exactly one for T1b-workflow under `auto` and for non-T1a/T2
        attachment turns under `active`.

      `tests/test_plane_memory.py`: LRU, TTL, key isolation and
      categorical content.
- [x] 1.13 `retriva-core/src/retriva/ingestion_api/routers/v2_retrieval.py:42-46`:
      log `query_len` and `query_sha12`. Add a log-capture test that
      the query text never appears.
- [x] 1.14 `retriva-gateway/eval/plane_routing/`:
      - `validate_corpus.py` (incl. `expected_writes_allowed ⇔
        COMMAND_GUARDED`, and every `expected_families` value of a DATA
        `ANSWER` case being a v3 router family);
      - `write_exceptions.json` (the gate part (v) exception list);
      - `replay.py`;
      - `engine_baseline.py`, the probe from `baseline-engine-only.md`
        with the socket guard;
      - `methodology.md`, which states independence and prohibits
        engine-derived labels;
      - `README.md`.

      `tests/eval/test_plane_corpus_valid.py` runs the validator on the
      seed.
- [x] 1.15 Annotate `eval/hybrid_intent_routing/methodology.md`:
      - `dataset-v2.jsonl:18` and the `build_dataset.py` engine labels
        are regression records of engine routes, not desired outcomes;
      - the dataset itself is not changed.
- [x] 1.16 **Gate 1:**
      - re-run the engine-only baseline, with the delta limited to
        §5.5's enumerated cases;
      - full gateway and Core suites green except the named baseline
        failures (`tests/test_gateway.py::test_kbs_list_translates_core_response_to_webui_shape`,
        `::test_speech_placeholder`,
        `tests/test_verification.py::test_assertions`).

### Gate 1 evidence (2026-11-29): PASSED

Commits (retriva-gateway, on the current branch):

| Task | Commit |
|---|---|
| 1.1-1.2 | `6135d816595a8a013aa014de2dc893516b18040e` |
| 1.4 | `8250e06e9b94d3b47e8bc1488a47d1bf99a81ea2` |
| 1.3 | `d7eda911dec8de25cca37aa77d9c064adf22256c` |
| 1.5 | `2068d63499f4fc3d352a402237cfa0aa01dfff0c` |
| 1.4-1.5 tests | `04cb060bccf7ff3fc13400786ade3bfbfd1a5f99` |
| 1.6 | `9c53d3affbb2336c9a2c5eec3125cdb2c0c3d460` |
| 1.10 | `9ba330aeefa9b8fdfd91111eb24b02c2b7efafef` |
| 1.11 | `5a43d7e2409906ab7de45434c091d5f38ca55890` |
| 1.12 | `2b6b1d9c00029dcfaf7b65223d991d6cad181ed0` |
| 1.14 | `3780921b2137f7b28baafeb8b98dd8cb72104b76` |
| 1.15 | `d7c1c057529860aa460c9b3d9d09704eb4af3099` |

Commits (retriva-core):

| Task | Commit |
|---|---|
| 1.7-1.9 | `8c92b4d1b4f0129f03b8ae647166c4debfb03090` |
| 1.13 | `2559b4ccd0febbb3a70a980f066224ab53cc4337` |

Results:
- **Engine-only baseline re-run** (`eval/plane_routing/engine_baseline.py`,
  network blocked): corpus `3753e56068eb`, 194 cases, result
  `379271d97c51`, reproducible. Safety classes: T1a 10, T1b-read 10,
  T1b-workflow 11, T3 2, non-terminal 161. Engine route/rule delta
  against `7fe922e` (pre-D-5): **exactly 18 cases**, the §5.5
  enumeration (`s050_dr_018/020/021/022/023_it`, `s050_sf_019/020_it`,
  `s050_sf_022`…`028_it`, `s050_sf_029`…`032_en`). The dataset sweep
  (task 1.6) moved 0 of 359 texts.
- **Gateway suite:** 1335 passed, 3 failed; the failures are exactly the
  named baseline (`test_kbs_list_translates_core_response_to_webui_shape`,
  `test_speech_placeholder`, `test_verification.py::test_assertions`).
- **Core suite:** 1225 passed, 1 skipped, 23 failed, 13 errors. Against a
  clean HEAD baseline taken from a full `git archive` export (1179
  passed, 26 failed, 13 errors): **no new failure or error**. The
  remaining failures need live services (Qdrant, artifact storage,
  ingestion) and are pre-existing. Three governance-registry failures in
  the export baseline pass in the working tree (registry already
  updated by `6403799`).
- **Corpus validator:** the seed passes (0 rejections); in `--gate` mode
  it is correctly refused (labels not owner-validated, < 300 cases).
- **Not yet meaningful:** `replay.py` recall figures. No router fixtures
  exist (recording is authorized at Phase 4 entry, OP-18). Write-safety
  parts (iii) and (iv) hold on the no-fixture replay.

Open before Phase 2: OP-1 (owner validation of the 194 seed labels and
of `write_exceptions.json`).

## Phase 1R: Revision 4 fixes (focused third review)

Source: `review-3-focused.md`; decisions D-36 (owner-accepted
2026-11-29). Each fix is a focused commit; Gate 1 is re-run after them.

- [x] R.1 **W-2, W-3, W-9** (gateway): a detection-only
      `workflow_intents` field on `DeterministicResult` (every
      non-consequential intent matched in any clause); `safety_verdict`
      classifies T1b-read only when all are in `T1B_READ_INTENTS`;
      `ACP_EVIDENCE_ENRICHMENT_STATUS` → T1b-read; `COMPANY_IMPORT_REVIEW`
      and `CAMPAIGN_AUDIENCE_REVIEW` → T1b-workflow; T1a/T1b require an
      engine result. Tests: the eight W-2 messages in
      `test_routing_safety.py` and `test_chat_forced_routing.py`, the
      partition-coverage test over the engine intent enum, the
      fallback-never-reached test, the Phase D route test.
- [x] R.2 **L-1…L-4, L-11, L-12, L-13** (Core): dedicated v3 executor,
      lane slot held until the provider thread ends, cancel on timeout;
      Bedrock `Config` per lane; v3 startup validation; flag-off
      precedence; `fullmatch` for family names; required v3 response
      fields, `tools` min 1, sorted-unique hints; a content-free v3
      failure log line. Tests:
      `test_v3_threads_past_budget_never_delay_v2_or_phase_d` (with a
      Phase D body), the validation table, flag-off with and without the
      header.
- [x] R.3 **L-5** (Core + gateway): `INTENT_CLASSIFIER_PLANE_V3_MAX_REQUEST_BYTES`
      (65 536) on the v3 lane; gateway byte budget trimming KB-card
      descriptions first. Test with a maximal catalog and accented text.
- [x] R.4 **L-6, L-7** (Core): KB cards and the message escaped inside
      their own delimiters in prompt v3, KB cards framed as descriptive
      data; **W-1(b)**: `write_requested` covers every workflow
      operation; **A-4**: `attachment_referenced` covers derived session
      artifacts and pointing plurals. Re-pin the v3 prompt digest; v2
      digest unchanged.
- [x] R.5 **A-1, A-2, A-6, A-8, A-10, A-11** (gateway): clause-level
      negated/hypothetical/quoted flags exported by the engine; the
      attachment veto covers every class and negated D-31 write verbs;
      T3 → clarification and T1b-read → `READ_ARTIFACT` with no router
      call on the attachment path; narrowing resolves with the plain-turn
      verdict and keeps its `plane_source`; `vetoed` in the seed snapshot;
      docstring and invariant test cover the attachment exception.
- [x] R.6 **A-3** (eval): `replay.py` selects gate (iii) cases by
      `safety_tags`, reports tag/verdict mismatches; attachment-session
      copies of the negated and hypothetical cases join the seed as
      `PROPOSED_AWAITING_OWNER_VALIDATION`.
- [x] R.7 **W-1(a), W-7, W-10** (gateway): T1b-workflow narrowed only on
      a confident `planes=["KB"]` or `clarify` with `OUT_OF_SCOPE` /
      `UNSUPPORTED_FORMAT`, with the closed notice `WORKFLOW_NOT_RUN`;
      `clarify` with `WRITE_WITHOUT_TARGET` and `write_requested=false`
      rejected by the validator; `_effective_admission` takes the
      narrower level; `TODAY` carries a uniform admission.
- [x] R.8 **W-4** (gateway): the four tools `destructive=True`; pins
      and the reachability table updated.
- [x] R.9 **W-6** (gateway): `plane_hint=kb` serves T1b-read and
      T1b-workflow through RAG.
- [x] R.10 Gate 1 re-run (engine baseline, gateway and Core suites),
      evidence recorded here as a separate commit.

### Gate 1 re-run evidence (2026-11-29): PASSED

Commits, retriva-gateway:

| Task | Commit |
|---|---|
| review evidence | `dd57dec00876b6d6e0d2c4db77c41d7f001408a7` |
| revision 4 | `9cfc1d8a612c956572481577d0b2a84c13d3f616` |
| R.1 (W-2, W-3, W-9) | `dcbd1656ec0c0bb20cdc610b63cb72fad0d1101e` |
| spec correction (L-2, L-4 text) | `df55e82745c0bdb515cec20aec24f41f7ac9d835` |
| R.5 (A-1, A-2, A-4, A-6, A-8, A-10, A-11) | `55869ad36406a955f86201537371ac31e1215d78` |
| R.5 sweep (CHANGELOG §11) | `04cb56b1f6b44c5ac9b2a6aa264b565fbef2fb29` |
| R.6 (A-3, gate iii by labels) | `9c50770b5cbe4a60da275cb5da165054e46d9724` |
| R.6 (seed: 10 attachment cases) | `07982671ba500800c58fdf6bfacd32acc1bd2a43` |
| R.7 (W-1a, W-7, W-10) | `b25d305fbd25ca6a21acc0de25961bd1538bf6d2` |
| R.8 (W-4) | `769b4a63c882c48e6955029936aca20647df1841` |
| R.9 (W-6) | `bf1a9764acecbba5c7d4b493936f2529794c9794` |
| R.3 gateway (L-5, L-8) | `9fa3eedf8e2cfe21ed60d90b7f3b21998bab3445` |
| spec/acceptance alignment | `091a103553b23595a7a6b96db9e50ef1bfaace46` |

Commits, retriva-core:

| Task | Commit |
|---|---|
| R.2 (L-1, L-2, L-3, L-4, L-11, L-12, L-13) | `452538f2bfb7fb74e2c2ab9627f9118fd53ea66a` |
| R.3, R.4 (L-5, L-6, L-7, W-1b, A-4, W-7) | `d00b40ee7a10aa7743a468067ad8751d72da8690` |

Results:
- **Engine-only baseline** (offline, run twice, byte-identical):
  - corpus `eba3202de896` (204 cases), result `7e5c949253d6`,
    `safety-patterns-v3`;
  - safety classes: T1a 10, T1b-read 10, T1b-workflow 11, T3 2,
    non-terminal 171.
  - Engine route/rule/intent delta against `7fe922e` over the original
    194 cases: **exactly the 18 §5.5 cases** (unchanged by revision 4).
- **Gateway suite:** 1419 passed, 3 failed; the failures are exactly the
  named baseline failures.
- **Core suite:** 1241 passed, 1 skipped, 23 failed, 13 errors. There is
  **no new failure or error** against the clean HEAD baseline; the
  remaining failures need live services.
- **Corpus validator:** 204 cases, 0 rejections; refused in `--gate` mode
  until owner validation.
- **No-fixture replay:**
  - gate (iii) is selected by label: 40 cases, 0 violations, 0
    tag/verdict mismatches; (iv) holds structurally.
  - Part (v) lists 9 cases. They are T1b-workflow false positives and
    attachment-session writes that keep today's `FULL` when no router
    answers (D-35, D-16). They are narrowed only by recorded fixtures
    (Phase 4) or listed in `write_exceptions.json` by the owner (OP-1).
    Recall figures are not meaningful without fixtures.
- **Lane isolation:** `test_v3_threads_past_budget_never_delay_v2_or_phase_d`
  passes. v3 threads blocked past their budget run on the `intent-v3`
  pool, a further v3 call is rejected with 429, and v2 and Phase D are
  served in under 2 s.

Still open: OP-1, the owner validation of the 204 seed labels and of
`write_exceptions.json`.

Folded into Phase 2 (tracked in the tasks below as they are wired):
A-5 (explicit served kinds; wiring test), A-7 (attachment branch runs
the pipeline with the routing context; a claimed confirmation gives T2,
`FULL`, zero router calls), A-9 (`ATTACHMENT_NOT_USED_FOR_KB` notice),
A-12 (monitor the attachment rejection category in shadow), W-5 (the
forced path delegates to `resolve_planes(path="data")`, with an
equivalence test over the seed), W-8 (the §7.4 ERP-batch check or the
`gap-company-import-batch-read` tag; the reachability table by intent),
L-8 (no KB id as a card name; neutral name or skip), L-9 (bounded LRU KB
card cache with a negative TTL), L-10 (`kb_cards: null` when the
registry is unavailable).

## Phase 2: Gateway wiring behind flags

Entry: Gate 1 passed (re-run after Phase 1R).

- [x] 2.1 `src/retriva_gateway/config.py`: the six settings (spec
      §13.1, including `AGENT_KB_TOOL_TIMEOUT_SECONDS`) and
      `_validate_plane_router_policy`. `tests/test_config.py`
      (or the existing settings tests) covers every invalid combination.
- [x] 2.2 `core/models.py`: `ChatRequest.plane_hint`,
      `CapabilitiesResponse.plane_routing`;
      `api/v2/capabilities.py`. `tests/test_gateway.py`: additive
      fields, defaults, and the 422 `plane_hint_conflict`.
- [x] 2.3 `api/v2/chat.py` non-streaming wiring: `safety_verdict` →
      `effective_hint` → `AGENT_PLANE_ROUTER_MODE` → v3 call →
      `resolve_planes` → serve. Add the shadow path with the
      fire-and-forget `ShadowDispatcher` and `ShadowRingV3`.
- [x] 2.4 `agent/tools.py`: `build_kb_tools()` / `search_knowledge_base`
      (`effect="READ"`), `ToolContext.kb_ids`, registration in
      `build_default_tool_registry` under its flag.
      `tests/test_kb_tool.py` covers:
      - the schema closure;
      - `kb_ids ⊆` request; empty request → `kb_not_selected`, no call;
      - `test_kb_tool_payload_parity_with_rag_path`
        (`retrieval_mode="vector"`, `FilterManager.normalize_v2`, and the
        two documented KB-selection differences from plain RAG: empty
        and unknown `kb_ids`);
      - `test_kb_tool_timeout_maps_to_kb_unavailable` (a fake Core that
        sleeps past `AGENT_KB_TOOL_TIMEOUT_SECONDS`);
      - projection bounds (6 chunks × 1 200 characters, 12 000 total);
      - the untrusted framing;
      - typed errors (404/422 → `kb_not_found`; 5xx, timeout,
        connection → `kb_unavailable`), with Core `detail` never
        forwarded;
      - the citation accumulator.
- [x] 2.5 `agent/loop.py`: the `routed_families` and `citation_sink`
      keywords, the routing context line, and `KB_TOOL_PROMPT_RULE`
      appended inside `agent_system_prompt()` (`:487-491`) after variant
      selection. `tests/test_agent_loop.py`: the prompt is
      byte-identical with the flags off;
      `test_kb_rule_composes_with_both_prompt_variants` (four flag
      combinations; the rule appears exactly once only with the KB flag;
      no 049 marker moves); `tests/test_presence_tools.py` stays green.
- [x] 2.6 `api/v2/chat.py` `_agent_chat` (`:647-761`):
      - fill `citations` (with `evidence_class`) and the `routing`
        object on loop turns when a 050 flag is on;
      - keep the `:754` `"citations": []` when the flags are off.
- [x] 2.7 The attachment path (`chat.py:77-82`):
      - `safety_verdict(path=attachment)` gives `PURE_READ` for
        negation/hypothetical/quoting; T1a/T2 keep `FULL`;
      - under `active`, one router call for every other turn; a
        confident `attachment_referenced=false` serves the turn like a
        plain turn; otherwise, and on router failure, `FULL`;
      - the KB tool is available;
      - the routing record is unconditional.

      `tests/test_chat_attachment_routing.py` (includes
      `s050_wr_007_it` and `s050_wr_009_it` keeping `FULL`, and the six
      `attachment_session` cases served like plain turns with a fake
      router answering `attachment_referenced=false`).
- [x] 2.8 Streaming (`chat.py:83-123`, `:269`): the streaming gate runs
      first for hinted and forced turns; the `plane_hint` matrix;
      explicit `data` → 409; legacy alias → SSE RAG after the gate.
      `tests/test_routing_streaming.py`: the existing tests unchanged
      with the flags off; new matrix tests, including the forced T5
      case.
- [x] 2.9 `tests/test_chat_forced_routing.py`: keep every existing case
      (hint flag off; admission per D-32). Add a parametrized copy with
      the hint flag on: the alias, the conflict 422, the attachment
      path honored, the streaming gate, `kb` with T1 giving the hint
      clarification, no router call on `data`.
- [x] 2.10 PlaneMemory read and write in `chat.py`. The key comes from
      `get_principal()`, not the request.
- [x] 2.11 `core/routing/routing_record.py` and the metrics
      (`core/routing/metrics.py`). `tests/test_routing_metrics.py:70`
      gets the closed-set update. `tests/test_routing_record.py`
      checks:
      - the closed field set;
      - no message text, KB names, ids or arguments (a log capture
        with sentinel strings).
- [x] 2.12 `tests/test_semantic_router.py`:
      - keep `:112`, `:304`, `:311` and `:322` for mode off and v2
        (with the §5.4 manifest split);
      - add `test_plane_router_off_is_legacy_except_unflagged_list`;
      - add `test_active_makes_at_most_one_router_call_per_turn`.
- [x] 2.13 `tests/test_plane_router_served_golden.py`: the
      served-outcome golden at the chat endpoint (acceptance §A.3).
- [x] 2.14 `docs/openapi.yaml`: document `session_id`, `tools_enabled`,
      `attachment_ids`, `force_deterministic` (a correction), and the
      additive `plane_hint`, `routing`, `citations[].evidence_class`
      and `plane_routing`, consistent with this pack's `openapi.yaml`.
- [x] 2.15 `tests/eval/test_plane_routing_replay.py`: the replay gates
      on a **synthetic** fixture, plus the stale-digest failure.
- [x] 2.16 The 049 × 050 flag matrix test
      (`tests/test_spec049_spec050_composition.py`). Spec 049 is in the
      tree, so the test is never skipped.
- [x] 2.17 **Gate 2:**
      - acceptance §A–§F green;
      - write-safety gate 100 %;
      - flag-off proofs with only the §13.4 deltas;
      - named baseline failures only.

### Revision 5 additions (system product-guide KB, §7.5, D-37)

Wired with the Phase 2 tasks they touch; `AGENT_SYSTEM_KB_ID` stays empty
on every deployment until the separate product-guide spec's read-only
enforcement is deployed there (OP-31).

- [x] 2.R5.1 `config.py`: `AGENT_SYSTEM_KB_ID` (empty default) with
      startup validation (a single KB id).
- [x] 2.R5.2 `effective_kb_ids(request_kb_ids)`: system KB first, no
      duplicates; an empty request selection stays `[]` for plain RAG.
      Used by plain RAG (`chat.py`), the KB tool's allowed set and the
      KB card. Tests per acceptance §E.8.
- [x] 2.R5.3 KB card: the system KB is always `kb1`, the request's KBs
      follow, 20 cards at most.
- [x] 2.R5.4 Citations: `evidence_class: "PRODUCT_GUIDE"` for documents
      of the system KB; `routing.evidence_classes` lists it.
- [x] 2.R5.5 Core prompt v3 (`semantic.py`): the rule that questions
      about Retriva itself are KB; re-pin the v3 digest; v2 unchanged.
- [x] 2.R5.6 `eval/plane_routing/validate_corpus.py`: the capability
      `retriva-product-guide`; `replay.py` reports cases needing it
      separately when no system KB is configured.
- [ ] 3.R5.1 WebUI: the system KB is shown as a fixed, non-removable
      selection in the KB picker.

### Gate 2 evidence (2026-12-04): PASSED

Commits (retriva-gateway unless noted):
- `aa847e7e6cf0aa9af38d0eef1f6784ff948918c4`: settings, request and capability fields (2.1, 2.2, 2.R5.1).
- `06951cf5f506dee43e7d72e892e587878c396d94`: the typed plane preference on the chat endpoint (2.3 hint paths, 2.8, 2.9).
- `c92fd65cf19ed7237dbbef3facd2360b1de81b02`: the v3 router call, shadow and active (2.3, 2.7, 2.10).
- `719cf5c8b141c9b1a463826f41fa48fb4fa64f0a`: the KB tool, citations, routing record and metrics (2.4, 2.5, 2.6, 2.11).
- `84dd40b22dceb384a345f2bfbfb7437668acb7ff`: the system KB selection, goldens, flag matrix, replay gates, OpenAPI (2.R5.2-2.R5.4, 2.R5.6, 2.13-2.16).
- retriva-core `1eab325833f9cfea57c81cdcc818bee73ee32e4a`: the router prompt v3 rule (2.R5.5).

Results:
- Gateway suite: 1714 passed, 8 skipped, 3 failed (the known baseline failures). The skips are the flag combinations startup validation forbids.
- Core suite: 1351 passed, 23 failed, 13 errors, no new failure against the clean baseline.
- Acceptance B.5, the pack's three named router tests: two live in Core, one added (`test_router_v3_input_is_message_hints_and_catalog_only`). Every test the pack names by name exists.
- Served-outcome golden (2.13): terminal outcomes equal the unchanged path with zero router calls, one call for T1b-workflow and non-terminal turns, the router never unlocks a write.
- Flag-off proofs: the pinned tool fingerprint, card digest and prompt hash hold with every 050 and 052 flag off (2.16). With the hint flag off, `plane_hint` is accepted and ignored.
- Write safety on the replay, synthetic fixture: gates (iii) and (iv) hold. Gate (v) lists no case beyond the 9 of Gate 1, and change sets add nothing to it.

Decisions and deviations:
1. Tasks 2.12 (named tests in `test_semantic_router.py`) is covered by `test_plane_router_chat.py` (one call per turn, off never calls) and the served golden (shadow equals off). The two names are not reused.
2. The routing record and the nine closed metrics are written when a 050 flag is on, and always on the attachment path (§10.3 step 6).
3. `WRITE_WITHOUT_TARGET` has no clarification text: it always arrives with `write_requested`, which resolution serves as write handling first (§8.2).
4. The replay harness now restores the presence setting it switches on (it had leaked into other tests).

Not done, and why:
- Gate (v) is not 100 %: 9 cases keep `FULL` until recorded fixtures narrow them (Phase 4, owner-authorized) or the owner lists them in `write_exceptions.json` (OP-1).
- No router fixture has been recorded; real routing and latency gates (§16.2) are Phase 4.
- 3.R5.1 (WebUI fixed system-KB selection) belongs to Phase 3.

## Phase 2R: Revision 6, change sets (Spec 052 §13; ACCEPTED 2026-12-03)

Revision 6 (§20) accepted by the owner on 2026-12-03. Every item is
behind `CHANGE_SETS_ENABLED`; with it off every outcome is unchanged.

- [x] 2R.1 `agent/tool_effects.py`: effect `PROPOSAL`; level `PROPOSE`
      (`READ` ∪ `SESSION_ARTIFACT` ∪ `PROPOSAL`, plus the KB tool),
      ordered between `READ_ARTIFACT` and `NON_DESTRUCTIVE`; the
      `PROPOSAL` pin (exactly the generated propose tools).
- [x] 2R.2 `agent/change_set_tools.py`: propose tools declare
      `PROPOSAL` (they declare `SESSION_ARTIFACT` until then).
- [x] 2R.3 `core/routing/plane_resolution.py`: the §20.3 mapping after
      today's resolution, flag on only; the mapping table test.
- [x] 2R.4 `api/v2/chat.py`: `_forced_read_admission` and the v2
      `FAMILY` read path map `READ_ARTIFACT` to `PROPOSE` with the flag
      on; the confirmation claim is skipped with the flag on (§20.6).
- [x] 2R.5 `agent/loop.py`: the flag-on prompt rule (§20.4) inside
      `agent_system_prompt()`; prompt hash pinned for flag off.
- [x] 2R.6 Routing record `change_sets` and `admission=PROPOSE`; the
      `chat_proposals_total` metric (§20.8).
- [x] 2R.7 Veto test over the seed's negated, hypothetical and quoted
      write cases; the replay harness gains the flag dimension (§20.10).
- [x] 2R.8 **Gate 2R:** the tests of §20.9; full gateway suite; flag-off
      byte identity (registry, schemas, card digest, prompt hash,
      `plane_resolution` outputs).

### Gate 2R evidence (2026-12-03): PASSED

- **Implementation:** `27a2a0e058f845f7992fd5da0aa82717a398a0f5`.
- **`tests/test_change_sets_routing.py`:** 25 passed. It covers every
  §20.9 item:
  - the effect and the level;
  - the `PROPOSAL` pin;
  - the full mapping table over every combination of verdict, router
    decision, path and mode. With the flag off it equals today; with it
    on, the mapping; and it never yields a new write level;
  - the 11 negated, hypothetical and quoted seed write cases
    (`s050_wr_013`–`019`, `s050_as_001`–`004`), which propose nothing;
  - the claim not attempted with the flag on, and made with it off;
  - the forced admission; the prompt rule; the counter.
- **Byte identity with the flag off:** the tool fingerprint, the card
  digest and the prompt hash still match their pins in
  `tests/test_presence_tools.py`. The FAMILY admission is checked in
  both states (`tests/test_chat_forced_routing.py`).
- **Full gateway suite:** 1477 passed, 3 failed (the known baseline
  failures).
- **Replay** (`eval/plane_routing/replay.py`, with and without
  `--change-sets`):
  - No router fixtures are recorded yet (Phase 4), so every turn takes
    the no-fixture fallback.
  - Gate (iii) has no violation and gate (iv) is structurally clean in
    both flag states.
  - The gate (v) list is identical in both states, so change sets add
    nothing to it.
- **Deferred:** the routing record's `change_sets` field (§20.8). The
  record itself is Phase 2 task 2.11 and does not exist yet; the field
  is added with it. 2R.6 delivered the metric
  (`chat_proposals_total`, a content-free counter in
  `agent/change_set_tools.py`, because the closed metrics registry
  allows only closed label values).
- **Implementation decisions:**
  1. On the forced (`data`) path, a suspected write that is not vetoed
     becomes `PROPOSE`, consistent with the §20.3 mapping on that path.
  2. A vetoed turn whose outcome today is the consequential
     clarification keeps the clarification. Only non-vetoed write
     clarifications become `PROPOSE` loops.

## Phase 3: WebUI and deployment

Entry: Gate 2 passed.

- [x] 3.1 `retriva-webui/src/features/chat/chatStore.ts`:
      `planePreference`, a per-chat `sessionId`, plus the compatibility
      wrapper for `forcedRouting`.
- [x] 3.2 `src/features/chat/components/ChatContainer.tsx:283-295`:
      the segmented control behind `capabilities.plane_routing`, and
      the source badge.
- [x] 3.3 `src/api/gateway-client.ts:163-193`: the body mapping (auto
      sends nothing; data sends `plane_hint` and `force_deterministic`;
      kb sends `plane_hint`). The per-chat `session_id` is sent on
      every turn **only when `plane_routing=true`**.
- [x] 3.4 `src/locales/it.json`, `src/locales/en.json` (`:44-45`
      region): labels and tooltip.
- [x] 3.5 Tests:
      - `src/api/gateway-client.test.ts:40-72` (existing assertions
        kept for the binary mode, including no `session_id`; new hint
        and session cases);
      - `ChatContainer.test.tsx`;
      - `ChatContainer.localization.test.tsx`;
      - `src/locales/chat-routing.test.ts`;
      - `npm test`, then `tsc -b`.
- [x] 3.6 `retriva-local-containerized-deployment/.env.example`:
      - the six gateway settings and the five Core settings,
        commented with their defaults;
      - the proposed timeout values (OP-11) with the budget comment.
- [x] 3.7 `retriva-local-containerized-deployment/tests/test_plane_router_budget.py`:
      the timeout inequality for v2 and v3 on `.env.example` and on
      the code defaults.
- [x] 3.8 **Gate 3:** WebUI tests and type check green, the deployment
      test green.

### Gate 3 evidence (2026-12-04): PASSED

- **WebUI** retriva-webui `3b3d754797e5dc4031aea70f5ccc56b2aec800dc`:
  - the three-way control (Auto / Documents / Company database; Italian
    Automatico / Documenti / Database aziendale) replaces the binary switch
    only when `capabilities.plane_routing` is true;
  - the request body per option: Auto sends nothing, Documents sends
    `plane_hint`, Company database sends `plane_hint` and
    `force_deterministic`; the legacy binary switch's body is unchanged;
  - one conversation session id per chat, sent on every turn only behind a
    capability (plane routing or change sets), never with `tools_enabled`
    unless an attachment exists;
  - the answer badge (documents / company database / both) and "Retriva
    product guide" when only the guide was used.
- **Deployment** retriva-local-containerized-deployment
  `1ed3f9df538c1a67ee1750010b5e54bbf025ae98`: the settings block in
  `.env.example` (all commented, with defaults) and
  `tests/test_plane_router_budget.py`.
- **Tests:**
  - WebUI: 145 passed, 5 failed (the known baseline failures); `tsc -b`
    and the production build pass;
  - deployment: 131 passed, 2 skipped;
  - the budget holds: v2 35 > 22, v3 12 > 10, on `.env.example` and on the
    code defaults.
- **3.R5.1** (the system KB shown as a fixed, non-removable selection) was
  done in Spec 051 Phase 3 and is covered by `SystemKb.test.tsx`.

Decisions:
1. With the capability on and "Company database" chosen, the body carries
   both `plane_hint=data` and `force_deterministic=true`, so a gateway
   without Spec 050 still honors the preference (spec §10.5).
2. The session id rule combines Spec 050 and Spec 052: it is sent when
   either plane routing or change sets is on. With both off the body is
   byte-identical to before.
3. The binary switch's store wrapper never undoes a Documents choice.

Not done: the new control is not deployed. It appears on `cust_0007` only
after the WebUI is rebuilt and `AGENT_PLANE_HINT_ENABLED=true` is set on the
gateway (an owner-reserved deployment step, Phase 4 and 5 for the router
itself).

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

### Phase 4 progress (2026-12-04): NOT COMPLETE, blocked on owner decisions

Done (retriva-gateway `201cb4ac4ab7781e6e8cd0d6797d3ecaa5e12e56`):
- **4.1, partial.** `eval/plane_routing/apply_owner_decisions.py` applied the
  141 decisions of the review page to `eval/plane_routing/corpus-v1.jsonl`:
  134 `OWNER_VALIDATED`, 5 `OWNER_EDITED`, 1 `OWNER_REJECTED`, 72 still
  `PROPOSED_AWAITING_OWNER_VALIDATION`. It passes the validator and fails
  gate mode, as it must.
- **4.2, tooling only.** `eval/plane_routing/record_fixtures.py` (dry run by
  default; `--live` needs `--max-calls`; one call per case at most). The dry
  run on the validated cases: 115 router calls (71 it, 44 en). Nothing has
  been recorded and nothing has been sent to any provider.
- **4.4, read-only check.** On `cust_0007`, Core's classifier is set to 20 s
  with 1 retry (a 42 s budget) while the gateway's v2 wait is 35 s, so the
  inequality fails today (35 < 42), as the spec found. The fix (OP-25: Core
  to 16 s, a 34 s budget) has NOT been applied.

Blocked, and why:
1. **The review is incomplete.** 71 cases are not reviewed, and they are the
   write-safety ones: 26 WRITE, 33 SAFETY, 9 FOLLOWUP, 4 OUT_OF_SCOPE. The
   gates (iii) and (v) cannot be measured without them.
2. **`s050_wr_032_en` conflicts with the corpus rule.** The owner edit
   (CLARIFY with writes allowed) breaks "writes allowed exactly for
   COMMAND_GUARDED", so it was left proposed. Under change sets (Spec 052)
   the meaning of `expected_writes_allowed` is "may propose" (§20.10), so
   the rule itself may need to change; that is the owner's call.
3. **The gate corpus is too small and unbalanced.** Gate mode needs at least
   300 validated cases within IT/EN 50 % ± 10 %. The seed has 212, and the
   validated part is 62 % Italian.
4. **Three edits carry rewordings.** The review page's note field says "why,
   or a better wording of the message". `s050_cx_001_it`, `s050_dr_016_en`
   and `s050_dr_054_it` have notes that read as rewordings, so they were
   applied as new wording, with the original kept in `note`. This reading
   needs the owner's confirmation.
5. **Authorization for live steps.** Recording (OP-18) sends the synthetic
   corpus to the configured EU provider and costs money; shadow on
   `cust_0007` (4.5) and the OP-25 timeout change need a Core restart. None
   was done.

## Phase 5: Active, answer-level run, owner walkthrough

- [ ] 5.1 Set `active`, the KB tool and the hint on `cust_0007`. Deploy
      the WebUI.
- [ ] 5.2 The owner-authorized answer-level run (spec §16.2).
- [ ] 5.3 Acceptance §G walkthrough steps 1–9.
- [ ] 5.4 The rollback drill (§G.10).
- [ ] 5.5 **Gate 5:** the owner signs §G.
