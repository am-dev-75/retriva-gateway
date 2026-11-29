# Plan: Capability-Grounded Multi-Plane Routing (Spec 050)

**Status:** PROPOSED (revision 3). Only Phase 0, this governance pack,
is complete. Phases 1–5 are **NOT AUTHORIZED** until the owner accepts
this pack and ADR-049 (Constitution §42, OD-4).

Phases run in strict sequence under §38, and so do the work items
inside each phase. There is **no** parallelism exception. Each gate
names its baseline failures (§40). A phase that leaves a new failure
does not pass its gate.

**Ordering with Spec 049 (D-30).** Spec 049 has landed: it is
ACCEPTED, implemented (Phases 1–3 at gateway 35bbb62, ae440a1,
7fe922e), owner-signed at Phase 4, amended by its revision 3, and
enabled on `cust_0007`. 050 is the second lander and rebases on 7fe922e
or later. Its Phase 1 declares `effect="READ"` on the two 049 tools and
keeps `effect` at the `_with_presence_tools` copy sites; its Phase 2
composes the KB rule inside `agent_system_prompt()` and re-runs the
049 × 050 flag matrix (acceptance §D.9). The shared files are listed
in `architecture.md` §8.

## Phase 0: Governance (this change)

1. Write the pack: `spec.md`, `architecture.md`, `plan.md`, `tasks.md`,
   `acceptance.md`, `openapi.yaml`, `eval-corpus-seed.jsonl` and
   `baseline-engine-only.md`.
2. Write ADR-049 with status PROPOSED.
3. Allocate Spec 050 and ADR 049 in the registry as `proposed`, after a
   filesystem sweep across every repository.
4. Run the engine-only baseline offline (sockets disabled, no router,
   no classifier), as-is and with the D-5 pattern.
5. Inspect the tool registry and classify every tool's effect (F-1).
6. Run `retriva-core/tests/test_governance_registry.py` and
   `tests/test_constitution_integrity.py`. Both must be green.
7. Revision 2: answer the first adversarial review.
8. Revision 3: answer the second adversarial review and rebase on the
   implemented Spec 049 (this revision); re-run the baseline and the
   governance tests.

**Gate 0** is owner acceptance of the pack and ADR-049. OP-1…OP-29 must
be answered or explicitly deferred. Answers to OP-2, OP-3, OP-4, OP-5,
OP-7, OP-8, OP-11, OP-22, OP-23, OP-24, OP-26, OP-28 and OP-29 change
normative text and are folded in before Phase 1. Seed-label validation (OP-1) may run in
parallel with Phase 1 but must finish before Gate 4.

## Phase 1: Tool-effect contract, safety fixes, pure building blocks

Phase 1 contains the only unflagged served changes (spec §13.4 U-1…U-4,
U-6). They come first because every later phase depends on them.

Order:

1. **Tool-effect contract** (D-31, D-34): `agent/tool_effects.py`; the
   required `ToolDefinition.effect`; the declaration on all 75 tools
   (77 with the Spec 049 flag on), verified per executor against its
   CRM route, including the two 049 tools and the `_with_presence_tools`
   copy sites (`dataclasses.replace`); the `admission` keyword
   (`PURE_READ`, `READ_ARTIFACT`, `NON_DESTRUCTIVE`, `FULL`) in
   `run_agent_loop` and `_execute_tool`; the pinned `READ` list test
   parametrized on the 049 flag, and the completeness test.
2. **Conformance fix** (D-32, per the OP-22 and OP-26 answers): the v2
   `FAMILY` call (`chat.py:889`) uses `READ_ARTIFACT`; the forced marker
   (`:222`, `:291`, `:319`, `:955`) becomes a typed admission
   (`PURE_READ` when vetoed, `NON_DESTRUCTIVE` for T1b-workflow,
   `READ_ARTIFACT` otherwise). Strengthen the Spec 040 §9 invariant 1
   test and the forced-routing admission assertions. Add the
   write-reachability table test (spec §8.2).
3. **`core/routing/safety.py`** with `SafetyVerdict`, `safety_verdict()`
   and the T1b-read / T1b-workflow split (D-35). Unit tests over every
   engine shape and the T-class fixtures. Also run it over every seed
   case: each case gets the expected class and constraints (snapshot).
4. **The D-5 change** (per the OP-3 answer): (a) `\be\s+se\b`, (b) the
   conditional-subordinator veto on command clauses (spec §5.5). Paired
   fixtures: the 18 F-2 shapes closed (IT and EN), the true-positive
   controls kept, the 11 conditional reads unchanged, the two known
   over-matches pinned; clause-split fixtures; the separate
   safety-pattern manifest.
5. **Sweep** `dataset-v1*.jsonl`, `dataset-v2.jsonl` (359 texts at
   7fe922e) and every golden test for changed outcomes. Add a
   `CHANGELOG.md` entry. Expected from Phase 0: no dataset or golden
   change; the 18 seed cases of spec §5.5.
6. **Core v3** (`retriva-core`): the prompt v3 constant, the strict
   schema and parse with request-catalog family validation and the
   `attachment_referenced` field, the router branch behind
   `INTENT_CLASSIFIER_PLANE_V3_ENABLED=false`, the v3-only timeout
   settings, the **v3 lane** (header-selected semaphore and rate bucket,
   lane/schema match), the v3 prompt digest test, the lane-isolation
   test, and v2-unchanged tests.
7. **Gateway `schema_v3.py`** with the validator and a table of
   accepted and rejected payloads.
8. **`catalog_v3.py` and `kb_card.py`**, both pure. Add `_PLANE_TOOLS`
   in `cards.py`, and prove the v2 digest is unchanged with
   `search_knowledge_base` registered.
9. **`plane_resolution.py`** (pure): `effective_hint` and
   `resolve_planes`, with the exhaustive table tests of spec §8.1–§8.3
   and §10.1–§10.2.
10. **`plane_memory.py`**: bounds, TTL, key isolation (tenant ×
    principal × session) and categorical-only content.
11. **Core retrieval log sanitization** (D-27), with a log-capture test.
12. **Evaluation tooling** (`eval/plane_routing/`):
    - `validate_corpus.py`: schema `seed-1`, label status, the
      independence marker, the `expected_writes_allowed ⇔
      COMMAND_GUARDED` rule, IT/EN balance;
    - `replay.py`: a fake router from fixtures, running the real
      `safety_verdict`, `resolve_planes` and admission logic;
    - `engine_baseline.py`: the probe from `baseline-engine-only.md`;
    - `methodology.md`;
    - the seed copied to `corpus-v1.jsonl` only after owner validation.

**Gate 1:**
- unit tests green;
- gateway and Core full suites show only the named baseline failures;
- every flag-off path proven identical to today except U-1…U-6;
- the engine-only baseline re-run, with its delta limited to the
  enumerated §5.5 cases.

## Phase 2: Gateway wiring behind flags

Order:

1. Settings and startup validation (`config.py`).
2. `plane_hint` on `ChatRequest`, `effective_hint`, the 422 conflict,
   and `plane_routing` in capabilities.
3. Non-streaming wiring in `chat.py`: `safety_verdict` → hint → mode
   switch → v3 call → `resolve_planes` → serve. Shadow mode with the
   fire-and-forget dispatcher and the v3 ring.
4. `search_knowledge_base`: tool, `ToolContext.kb_ids`, the vector
   pin and RAG filter normalization, the per-call timeout, the
   projection, the untrusted framing, typed errors, the citation
   accumulator.
5. The loop: `routed_families`, the routing context line, the KB rule
   inside `agent_system_prompt()` (both 049 variants).
6. Response fields `routing` and `citations[].evidence_class` on loop
   turns.
7. The attachment path (D-16): vetoes, T1a/T2, the router call with
   `attachment_referenced` under `active`, and the unconditional routing
   record. The T1b-workflow router confirmation (D-35). The
   `WRITE_NOT_RECOGNIZED` template.
8. The streaming hint and the streaming-gate-first rule (D-17).
9. PlaneMemory read and write on every served turn.
10. The routing record, metrics and v3 shadow ring.
11. The served-outcome golden at the chat endpoint (spec §5.2).
12. The replay harness wired as a CI test with a **synthetic** fixture
    (hand-written v3 outputs). Real recorded fixtures come in Phase 4.
13. `docs/openapi.yaml` documentation, including the correction of the
    previously undocumented `ChatRequest` fields.

**Gate 2:**
- the full deterministic matrix of acceptance §A–§F green;
- the 049 × 050 flag combinations green;
- the write-safety gate at 100 % (no tool outside the read admissions on
  any 050-introduced path; part (v) with its exception list);
- flag-off proofs with only the §13.4 deltas;
- named baseline failures only.

## Phase 3: WebUI and deployment

1. WebUI: `planePreference` store state, the segmented control behind
   `plane_routing`, the request body mapping, the capability-gated
   per-chat `session_id`, the source badge, IT/EN locale keys, tests,
   `tsc -b`.
2. Deployment: `.env.example` settings and the timeout-budget test over
   `.env.example` and the code defaults.

**Gate 3:**
- WebUI tests and type check green;
- the deployment test green;
- the binary switch still rendered, and no `session_id` sent, when
  `plane_routing=false`.

## Phase 4: Fixtures, replay gates, timeouts, shadow (owner-authorized)

Entry requires all of:
- the OP-1 seed validation is complete;
- OP-18 (recording) is authorized;
- the owner authorizes the `cust_0007` configuration change.

1. Record the v3 fixtures. Use the owner-validated synthetic corpus
   only, with at most one call per case, against the configured EU
   router, with the Core v3 flag on in a non-production profile or
   with explicit owner authorization. Record each call's latency.
2. Replay gates (spec §16.2) in CI on the recorded fixtures.
3. Fix the `cust_0007` v2 timeout budget per OP-25 (a configuration
   step).
4. `AGENT_PLANE_ROUTER_MODE=shadow` on `cust_0007`, with the KB tool
   off, for at least OP-17's duration.
5. Shadow report:
   - content-free;
   - would-change rate by v2 route;
   - v3 plane distribution;
   - failure and skip categories;
   - router latency p50/p95/p99, and the proposed final D-21 values
     (Core v3 timeout ≥ 1.5 × observed p99; gateway = Core budget + 2 s
     margin).

**Gate 4:**
- replay routing and write-safety thresholds pass on owner-validated
  cases, per language and overall;
- the latency gates of spec §16.2 pass on the shadow ring, including
  the v2 rejection-rate gate (the v3 lane does not consume the live
  limits);
- the owner reviews the shadow report, sets the D-21 values and
  authorizes `active`.

## Phase 5: Active, answer-level run, owner live walkthrough

1. `AGENT_PLANE_ROUTER_MODE=active`, `AGENT_KB_TOOL_ENABLED=true` and
   `AGENT_PLANE_HINT_ENABLED=true` on `cust_0007`. Rebuild and recreate
   the gateway and Core. Deploy the WebUI.
2. The owner-authorized answer-level run (spec §16.2), read-only, at
   most one turn per owner-validated case.
3. The owner live walkthrough (acceptance §G).
4. The rollback drill (acceptance §G.10).

**Gate 5:** the owner signs acceptance §G as PASSED or
CHANGES_REQUESTED. After Gate 5, OP-16 (retiring the legacy recall
rules) and the deferred items (`auto` streaming parity, family
segments) may be proposed as separate governed changes.

## Rollback (any phase)

Set `AGENT_PLANE_ROUTER_MODE=off`, `AGENT_KB_TOOL_ENABLED=false` and
`AGENT_PLANE_HINT_ENABLED=false`. This restores today's behavior
except the enumerated unflagged changes (spec §13.4 U-1…U-6), each of
which reverts by code revert or by the gate chosen in OP-3 / OP-22.
There is no data migration.
