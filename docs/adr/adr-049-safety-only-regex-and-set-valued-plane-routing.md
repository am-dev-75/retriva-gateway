# ADR-049: Safety-only deterministic patterns, a typed tool-effect contract, set-valued plane routing, a pure-read default, a knowledge-base tool, and a typed plane preference

- **Status:** ACCEPTED by the owner on 2026-11-29 (revision 3), with the
  Spec 050 open points accepted at their proposed defaults.
  Implementation of Spec 050 is authorized through its gates.
- **Date:** 2026-11-28 (revision 3: 2026-11-29)
- **Deciders:** the Retriva owner. OD-1 and OD-4 were given by direct
  owner answers on 2026-11-28. The owner accepted this ADR on 2026-11-29.
- **Scope:**
  - `retriva-gateway`: routing, plane resolution, agent-loop admission
    and the tool-effect contract, the knowledge-base tool, the typed
    plane preference, observability;
  - `retriva-core`: an additive router prompt and schema v3 on the
    existing internal classification endpoint, with v3-only timeout
    settings, and a retrieval log sanitization;
  - `retriva-webui`: the preference control and a capability-gated
    session id;
  - `retriva-local-containerized-deployment`: flags and the timeout
    budget.
- **Spec pack:** `retriva-gateway/specs/050-capability-grounded-multi-plane-routing/`
- **Registry:** ADR 049 was allocated in
  `retriva-core/docs/governance/spec-adr-registry.yaml` on 2026-11-28,
  before its first presentation (Constitution §43).
- **Governing authority:** `retriva-core/.agent/rules/retriva-constitution.md`
  v1.2, especially §5, §6, §8, §9, §11, §12, §18, §29, §30, §31, §33,
  §37–§44.
- **Amends in part (on acceptance).** These are accepted ADRs and
  specs, so they are amended here, not edited in place (§43):
  - **ADR-045 / Spec 040**
    (`retriva-gateway/docs/adr/adr-045-catalog-driven-semantic-routing.md`,
    `retriva-gateway/specs/040-catalog-driven-semantic-routing/spec.md`
    §4, §8, §9):
    - **D-1:** "the deterministic safety layer … stays unchanged and
      terminal". The engine is unchanged, but its **terminal set**
      becomes the five classes of Decision 1, with T1 split into T1a,
      T1b-read and T1b-workflow.
    - **D-2:** the §6 band as the invocation window. Under v3 every
      non-terminal turn reaches the router.
    - **D-3 / SC3** ("the semantic layer can never cause a write,
      structurally"): the intent is kept and its **premise is corrected**.
      The implemented filter is `destructive=False`, which admits 20
      state-changing, staging, artifact or paid tools (Spec 050 §1.4
      F-1). Decision 2 makes the property true.
    - **D-4:** the vocabulary freeze is lifted **only** for governed
      precision fixes and verified bypass closures of safety patterns.
      Recall vocabularies stay frozen and lose the authority to send a
      read away from the data plane.
    - **D-6:** "RAG-as-tool is not part of this program". It is lifted
      for one read-only knowledge-base tool (Decision 5).
    - **SC5 / §8:** "Router failure is typed and fail-closed … →
      deterministic CLARIFY. No permissive fallback". On a non-terminal
      turn, uncertainty or failure gives a **pure read** (Decision 4).
      The prohibition on any secondary model or provider stays.
    - **SC5 router-input bullet and §9 invariant 6** ("no tenant,
      principal, session, KB, attachment … payloads"): amended **only**
      to admit the bounded KB card, and **only if** the owner approves
      Spec 050 OP-7. Otherwise they stand unamended.
    - **§9 invariants:** 1 is strengthened to "no state-changing,
      staging or paid tool admitted"; 2 holds for T1a and T2–T5; 3 is replaced
      by the pure-read fallback; 4 holds with the 050 flags off except
      the enumerated unflagged changes (Rollback); 7's frozen manifest
      excludes safety patterns, which get their own governed manifest.
    - **SC4** (streaming unchanged): the explicit plane preference is
      honored on streaming (Decision 6).
  - **Spec 040 addendum 2026-11-09 item 4 and addendum 2026-11-11,
    unconditionally** (with every Spec 050 flag off), conditional only
    on owner point OP-22 (Spec 050 U-3, D-32). Item 4 gives the
    remaining forced turns `destructive=False` admission, and the
    still-PROPOSED 2026-11-11 addendum sends its adjacent-ambiguity
    class into that same admission (`api/v2/chat.py:286-291`). The
    forced read-only admission (`_FORCED_READ_ONLY_AGENT`, `chat.py:291`,
    `:319`, consumed at `:955`) becomes `READ_ARTIFACT`, or `PURE_READ`
    when a clause is negated, hypothetical or quoted; forced T1b-read
    routes get `READ_ARTIFACT`; only forced **T1b-workflow** routes keep
    `destructive=False`. If OP-22 chooses a default-on flag instead, the
    entry applies while that flag is on.
  - **Spec 040 addendum 2026-11-09**, further, only when
    `AGENT_PLANE_HINT_ENABLED=true`:
    - **item 2** (every terminal CLARIFY returned verbatim): kept for
      consequential multi-intent, unresolved explicit consequential
      commands and consequential candidates; a non-consequential
      multi-intent message is served `PURE_READ`;
    - **item 4**: beyond the unconditional entry above, non-terminal
      `data` turns get the read admissions of Decision 2;
    - **item 5** (a forced streaming request "falls through
      unchanged"): it now passes the existing streaming gate first,
      then falls through to SSE RAG; only an explicit `plane_hint=data`
      gets the typed 409;
    - the mode/flag matrix ("no classifier/semantic call" on forced
      turns) is **kept**.
  - **ADR-0002 / Spec 001** (`retriva-gateway/docs/adr/0002-hybrid-intent-routing.md`):
    - **Decision bullet "vetoed from command routing":** kept. What
      changes is that a veto no longer **selects RAG**. It selects the
      `PURE_READ` admission.
    - **Multi-intent policy (option B):** a closed clarification is
      still required whenever a clause carries a consequential
      operation. Without one, the turn is served `PURE_READ`. The
      invariant "never execute their consequential portion" is
      unchanged and is now structural.
    - **Streaming policy:** the explicit plane preference (Decision 6).
- **Leaves in force:**
  - ADR-0002's governing invariant (never execute negated, hypothetical
    or quoted commands) and its "Constitution §11 compatibility"
    interpretation, reaffirmed below. Decision 2 enforces the invariant
    structurally, and Decision 1 closes a verified clause-splitting
    bypass of it;
  - Spec 040 D-5 (growth contract), D-7 and D-8–D-11;
  - every accepted command and confirmation path: engine command and
    safe-workflow routes, Phase C confirmation claims, guards,
    `confirmation_ready`, the destructive set.
- **Composes with:** ADR-048 / Spec 049, both **ACCEPTED**. Spec 049
  is implemented (Phases 1–3, gateway 35bbb62, ae440a1, 7fe922e),
  deployed on `cust_0007` with `AGENT_CRM_PRESENCE_TOOLS_ENABLED=true`,
  owner-signed at Phase 4, and amended by its revision 3. Its tools
  `check_addressed_history_presence` and `search_organization_directory`
  exist behind that flag, with the 16d-P prompt variant selected by
  `agent_system_prompt()`. **049 D-31** makes them reachable without an
  attachment only through `force_deterministic` "until Spec 050". This
  ADR's Decision 3 removes that limitation. Spec 050 lands **second**:
  its Phase 1 declares `effect="READ"` on both tools and keeps `effect`
  at the `_with_presence_tools` copy sites (Decision 2), and its KB
  prompt rule composes inside `agent_system_prompt()` without editing
  either base prompt (Spec 050 §9.2, §14). In this ADR an unprefixed
  "D-n" is a Spec 050 decision; Spec 049 decisions are written
  "049 D-n".
- **Depends on, without implementing:** Spec 042 / ADR-046
  (persistent conversational history). A degraded mode applies until it
  lands (Spec 050 §11), with an owner-visible limitation on follow-up
  answering (Spec 050 §11.3).

## Context

The owner observes that clearly deterministic requests, such as
campaign audiences, grace-period checks, supplier and customer lists,
import status and ACP versions, are answered from the knowledge base,
often with a false "insufficient evidence" refusal. The "Database
aziendale" switch was a workaround with unsatisfactory results. The
owner's goal is for Retriva to tell, robustly, whether a request
belongs to the knowledge base, to business data, or to both, **without
an ever-growing list of intent words and special cases**.

The verified root causes are in Spec 050 §1.2:

1. **Lexical safety vetoes choose the plane.** NEGATION, HYPOTHETIC
   and QUOTED are terminal and map to RAG
   (`core/routing/deterministic.py:95-107`, `:704-713`, `:859-862`,
   `:165-197`; `core/routing/semantic.py:167-182`;
   `core/routing/pipeline.py:209-214`). A negated or hypothetical
   *read* is routed to documents. The R-HYPOTHETIC alternative `e\s+se`
   (`deterministic.py:709`) has no leading word boundary, so
   "verificar**e se**", "saper**e se**" and "cio**è se**" are
   "hypothetical".
2. **The router is single-plane and biased.**
   - The prompt defines RAG as "documentation, **policy**, …"
     (`retriva-core/src/retriva/intent_classification/semantic.py:147`).
   - It returns CLARIFY when no tool fits.
   - The decision is `RAG | FAMILY | CLARIFY` (`:49`).
   - Failure or confidence below 0.85 gives CLARIFY.
   - The family is discarded (`api/v2/chat.py:887-889`).
3. **Cross-domain is impossible by construction.** RAG-as-tool is out
   of scope (Spec 040 D-6). `kb_ids` reaches the loop, but Core's tools
   path does no retrieval
   (`retriva-core/src/retriva/openai_api/routers/chat_completions.py:553-558`).
4. **The switch has blind spots.**
   - Attachment turns bypass all routing before the switch is read
     (`chat.py:77-82`).
   - Streaming ignores the switch, and a forced streaming turn skips
     the streaming gate entirely (`chat.py:83-89`, `:269-270`).
   - Nothing is logged.
5. **The evaluation is circular.**
   - v1 labels come from the engine
     (`eval/hybrid_intent_routing/build_dataset.py:10-18`).
   - dataset-v2 encodes misroutes as expected outcomes.

Two verified safety findings (Spec 050 §1.4) shape this decision:

- **F-1: "read-only admission" is not read-only.** The loop filter is
  `destructive is False` (`agent/loop.py:659-669`, gateway 7fe922e), and
  `destructive` defaults to `False` (`agent/tools.py:136`). The registry
  has 75 tools with the Spec 049 flag off (52 non-destructive) and 77
  with it on (54 non-destructive; the two 049 tools are pure reads). Of
  the 52 non-destructive tools present in both states, only 32 are pure
  reads. The others create campaigns and
  drafts, submit and review policies, propose cohorts and exclusions,
  record outcomes, import history, stage batches, export artifacts,
  run paid generation, or POST an `ADDRESS_CONFIRMED` event
  (`mark_company_addressed`). The v2 `FAMILY` path and the forced
  read-only path admit all of them today. With the switch on, "Non
  creare la campagna 2026-ZERO-EU" reaches a loop where
  `create_campaign` is callable.
- **F-2: a hypothetical command survives the clause splitter.**
  `split_clauses` consumes ", e " (and " ma ", " and ", " but ") before
  the anchor runs, so "Ok, e se committassimo il batch batch_7?" is
  routed as the plain consequential command (`R-COMMAND AGENT_LOOP`).
  Revision 3 verified 18 such shapes, in Italian and English, with an
  adverb, pronoun or clitic between "se" and the verb, with "qualora" or
  "nel caso", with an indicative verb, and on safe-workflow commands
  ("Ok, and if we created campaign 2026-ZERO-EU?").

The engine-only baseline of the Spec 050 seed corpus
(`baseline-engine-only.md`, 194 cases, revision 3) quantifies today's
behavior. It was run offline with no router or classifier call.
- Of 55 non-attachment data-read questions, **8** reach DATA
  deterministically (all engine status routes), **10** are hard
  misroutes, and **37** depend on a single router call whose engine
  default is RAG or CLARIFY in every case.
- 38 cases whose label permits no state change are served today with
  every tool admitted: 12 attachment-path turns (6 in an attachment
  session that does not reference the file) and 26 engine-loop turns
  (13 clause-split bypasses, 8 status reads, 5 safe-workflow routes).
- **0 of 17** cross-domain questions can be served on both planes.
- **None** of the owner's four grace-period phrasings without an
  attachment reaches DATA deterministically. Three are hard KB routes
  caused by the `e\s+se` defect.
- Safety-pattern false positives turn ordinary reads into terminal
  clarifications: the `registra*` participle, "rejected", the adjective
  "attiva", and "target-**mark**et".

`deterministic.py` grew from 1051 to 1750 lines and from 133 to 262
regex literals as each incident received its own special case. Another
regex would repeat the pattern that produced these defects.

## Decision

### Decision 1: deterministic patterns decide safety, never send a read away from data

The deterministic engine is kept unchanged as the safety layer. A pure
reinterpretation, `safety_verdict()`, classifies its result.

- **Safety-terminal, closed set:**
  - T1: every engine `AGENT_LOOP` outcome. **T1a** (consequential
    commands) keeps its exact served behavior with no router call.
    **T1b-read** (status, count, list, lineage, eligibility and impact
    intents, such as campaign counts) is served read-only
    (`READ_ARTIFACT`) with no router call, because a status question
    needs no write tool and recall false positives must not receive
    every tool. **T1b-workflow** (campaign creation, cohort proposals,
    draft policies, qualification requests, analyses) keeps today's
    admission; under v3 `active` one router call confirms that the user
    asks for a change, and a confident "no change" narrows the turn to
    a read. A router failure keeps today's path;
  - T2: a server-side confirmation claim or context-resolved
    consequential follow-up;
  - T3: a multi-intent message with a consequential clause;
  - T4: an unresolved explicit consequential command (not on the
    attachment path, where the attachment is the resource);
  - T5: a streaming command.
- **Everything else is non-terminal** and produces constraints
  (`writes_allowed`, `write_suspected`) plus categorical hints:
  - negation, hypothetical and quoting;
  - consequential candidates without an explicit action verb;
  - multi-intent without a consequential clause;
  - documentation framing, question anchors;
  - ambiguity, workflow-adjacent clarifications, follow-ups.
- Non-terminal turns are served at a read admission (Decision 2) or not
  at all. No semantic output, request field or preference can relax a
  constraint, raise an admission level or create a terminal class. The
  router can narrow (a T1b-workflow confirmation, a non-referencing
  attachment turn), and its only relaxation is downgrading a
  deterministic write-suspected clarification into a `PURE_READ` read
  (Decision 3).
- **Vocabulary policy.** Recall vocabularies stay frozen. No new one is
  ever added, and in v3 they are only hints and T1 command
  recognition. Safety patterns may get **precision fixes** (narrower
  patterns) and **verified bypass closures** under a governed
  procedure:
  - a paired fixture;
  - a corpus case;
  - an enumerated list of changed outcomes;
  - a changelog entry;
  - owner-visible acceptance.

  The first such change, evaluated per clause where the anchor runs
  today:
  - (a) `e\s+se` → `\be\s+se\b`, which removes the word-internal
    matches ("verificare se", "sapere se", "cioè se"). Revision 1
    rejected this pattern, believing it still matched "…le aziende e se
    sono state contattate". That was wrong: the clause splitter already
    removes the conjunction, so neither pattern matches;
  - (b) revision 3: a clause that carries a **command match** (a
    consequential operation, or a safe-workflow intent whose verb has no
    read reading in that clause) is hypothetical when a closed
    conditional subordinator (`se`, `qualora`, `nel caso`, `casomai`,
    `ammesso che`, `posto che`, `if`, `in case`, `in the event`)
    precedes its verb. This closes all 18 verified F-2 shapes. It never
    touches a clause without a command match, so no read can become
    hypothetical through it. Revision 2 keyed (b) to the imperfect
    subjunctive; that missed most shapes and would have turned
    conditional reads into RAG.

  On the 359 texts of the existing datasets and on every gateway golden
  test, neither part changes an outcome. Two conditional commands with
  the subordinator before the verb and no comma ("Se va bene attiva
  acpver_123.") are a known, owner-visible narrowing (OP-3).

### Decision 2: "read-only" is a typed tool property

`ToolDefinition` gains a **required**, closed
`effect ∈ {READ, SESSION_ARTIFACT, STAGING, PAID_COMPUTE, STATE_CHANGE}`.
A test, parametrized on the Spec 049 flag, pins the exact list of `READ`
tools (32 with the flag off, 34 with it on), and registration fails for
a tool without `effect`. Spec 049's `_with_presence_tools` copy sites
use `dataclasses.replace` so the rebuilt tools keep their `effect`.
Admission levels are `NONE`, `PURE_READ` (`effect == READ` only),
`READ_ARTIFACT` (`READ` plus `SESSION_ARTIFACT`, that is the Excel
export), `NON_DESTRUCTIVE` (today's `destructive=False`) and `FULL`.

- A turn whose `writes_allowed` is false (negated, hypothetical or
  quoted clauses, a relaxed write suspicion, non-consequential
  multi-intent) gets `PURE_READ` on every path.
- Every other path that Spec 040 or Spec 050 calls read-only uses
  `READ_ARTIFACT`: the v3 semantic path, the fallback, the `data`
  preference for non-terminal turns, T1b-read routes, non-referencing
  attachment-session turns, and (as a conformance fix of the accepted
  contract, owner point OP-22) the existing v2 `FAMILY` and forced
  read-only paths. Whether the export may stay on read paths is OP-26.
- `NON_DESTRUCTIVE` survives only for T1b-workflow routes under the
  forced/`data` preference, which is what the 2026-11-09 addendum
  specifies for them.
- `FULL` stays where it is today for T1a, T2, T1b-workflow under
  `auto` (confirmed by the router under v3 `active`), and attachment
  turns that reference the file and are not vetoed.

### Decision 3: one set-valued semantic plane decision grounded in capabilities

For every non-terminal turn, one structured call to the existing
internal classifier transport, with **schema and prompt v3** next to
the unchanged v2, returns:
- `planes ⊆ {KB, DATA}`;
- `families[]`, validated by Core against the families named in the
  request's catalog (not a static tuple), so a new family needs no Core
  release. The v3 view adds `ORGANIZATION`, which Spec 049 defers to
  this pack;
- `confidence`;
- `write_requested`, which can never enable a write. It can turn a
  read into a closed write clarification (for a write the engine does
  not recognize, a new closed `WRITE_NOT_RECOGNIZED` template); a
  confident `false` confirms a T1b-workflow turn as a read and can
  downgrade a write-suspected clarification into a `PURE_READ` read;
- `attachment_referenced`, which can only narrow: on the attachment
  path a confident `false` routes the turn like a plain turn;
- `clarify` with a closed reason;
- closed reason codes.

No free text is allowed. The catalog lists the routable tool cards
(`READ` and `SESSION_ARTIFACT`; `COMPANY_IMPORT` therefore has no v3
family, a recorded capability gap) and, if
the owner approves OP-7, a **KB card**: the names and descriptions of
the request's knowledge bases, under positional aliases, with no ids
and no content.

The prompt defines the planes by **what answers the question**:
- KB is document content;
- DATA is stored records;
- a question about whether records satisfy a policy is DATA (or both).

"Policy" is no longer a synonym for KB. When no tool matches and the KB
plausibly covers the topic, the answer is KB, not CLARIFY.

The routed families reach the agent loop as one trusted context line.
The tool schema is not narrowed. Per-family prompt segments are
deferred.

### Decision 4: an uncertain non-terminal turn gets a pure read, not a closed clarification

This changes the accepted §18 safe default of Spec 040 SC5.

When the router is below threshold, invalid, timed out or unavailable,
and the turn carries no write suspicion, the gateway serves the
**read agent loop with the knowledge-base tool available**
(`READ_ARTIFACT`, or `PURE_READ` when `writes_allowed` is false). That
is planes `{KB, DATA}`, `plane_source=fallback`. The loop's model
chooses retrieval, data reads or both, and must state insufficiency
explicitly when neither answers.

When a write is suspected, the existing consequential clarification is
served. No secondary model, provider or endpoint is ever called. Mode
`active` requires the KB tool.

**Rationale.**
- Spec 040 §11 already bounds the worst case of a wrong route to "a
  harmless read". That bound holds only once "read" means a typed read
  admission (Decision 2); with `destructive=False` it did not.
- A closed clarification on a read is the user-visible failure the
  owner reports.
- Writes remain reachable only through today's accepted paths (T1a,
  T1b-workflow, T2, attachment turns that reference the file and are
  not vetoed), with their guards and confirmation contracts.
- The fallback is declared, logged and metered. It is not silent (§5).

### Decision 5: knowledge-base retrieval as a read-only tool in the agent loop

`search_knowledge_base(query, kb_ids?, top_k?)` (`effect=READ`) calls
Core's existing retrieval API (`POST /api/v2/retrieval/query`) through
the gateway Core client, with `retrieval_mode="vector"` pinned and the
request filters normalized exactly as on the RAG path. Core keeps all
retrieval semantics: search, rerank, version visibility (§9, §17).

- `kb_ids` must be a subset of the request's `kb_ids`. An empty request
  selection returns a typed `kb_not_selected` without a Core call, and
  an unknown id gives `kb_not_found`. The tool never has more authority
  than the plain RAG path and is deliberately narrower: plain RAG goes
  through Core chat completions, where an unknown KB yields no chunks
  and an explicit empty list searches every KB.
- A per-call timeout (`AGENT_KB_TOOL_TIMEOUT_SECONDS`, 10 s) maps a slow
  retrieval to `kb_unavailable` instead of holding the loop for the
  120 s per-tool bound.
- The stated parity with plain RAG is the same retriever, KBs,
  filters and reranker. The difference is depth: at most 8 chunks of a
  model-written query, with no `max_citations` source limiting.
- Results are bounded and framed as untrusted retrieved content. 404 and
  422 map to `kb_not_found`, other failures to `kb_unavailable`, and
  Core's raw detail is never forwarded.
- They populate response citations with an additive
  `evidence_class: KNOWLEDGE_BASE`.
- The loop prompt requires per-claim attribution to the documents or to
  the CRM records, and an explicit statement when nothing relevant was
  found (§6, §22).

This is what makes cross-domain answers possible. It supersedes Spec
040 D-6 in part.

### Decision 6: a typed plane preference honored and logged on every path

`plane_hint: auto | kb | data` is an additive request field.
`force_deterministic` stays accepted as an alias of `data`. The
combination `force_deterministic` + `kb` is a typed 422.

The preference is honored on:
- the non-streaming path, with no router call;
- the attachment path;
- the streaming path. The existing streaming gate always runs first.
  Then an explicit `data` gives the typed 409 retry contract, and the
  legacy alias falls through to SSE RAG as before.

It always runs **after** the safety layer. It can only narrow the
planes, and it never raises an admission level.

**The attachment path** stops bypassing everything. In the WebUI every
turn of a chat after an upload is an attachment turn, until the list is
removed, so the path must tell turns about the file from other turns:
- the safety layer runs;
- negated, hypothetical or quoted attachment questions are admitted
  `PURE_READ`;
- T1a and T2 keep full admission;
- under v3 `active`, every other turn makes one router call; when the
  router confidently says the message does not reference the file, the
  turn is routed like a plain turn;
- otherwise (the message is about the file, or the router failed) the
  accepted full admission stays, because the attachment workflows
  depend on it and their writes stay behind the tool-level confirmation
  contracts. An unresolved-resource guard does not demote there,
  because the attachment is the resource;
- the knowledge-base tool is available;
- a content-free routing record is written unconditionally.

The WebUI's binary switch becomes a three-way control behind a
capability flag. Behind the same capability, it sends a stable per-chat
`session_id`, so that categorical plane memory and the existing Phase C
context work across plain turns. `auto` streaming parity is specified
but deferred, because no client needs it.

### Decision 7: observability, evaluation and rollout

- **Observability.** One content-free routing record per turn on every
  path. It holds categorical fields, the admission level, digests, the
  outcome category and the router and turn latency. Core logs the
  configured classifier model id and `prompt=semantic/v3`. There are
  new closed metrics and a v3 shadow ring. Shadow calls are
  fire-and-forget and bounded, and every v3 call runs in its own Core
  concurrency and rate lane (selected by a closed header before the
  limits), so shadow and active traffic cannot consume the limits of
  the live v2 router or the Phase D classifier. A shadow gate compares
  v2 rejection rates with the pre-shadow baseline.
- **Evaluation.**
  - An owner-labeled, engine-independent IT/EN corpus, seeded in the
    pack and validated by the owner before it gates.
  - Per-plane gates. **DATA-plane recall is the acceptance gate.** A
    structural write-safety gate (no tool outside the read admissions on
    any new path, and no non-write case served with write tools except
    an enumerated owner-accepted list),
    latency gates (router p50/p95) and answer-level metrics (false
    insufficiency, ungrounded answers, attribution) complete it.
  - Follow-up gates are routing-only until Spec 042.
  - Recorded router fixtures replayed in CI against the real gateway
    decision logic, with stale-digest detection.
- **Rollout.** Default-off flags, then `off → shadow → active`, with
  independent rollback.
- **Timeout budget.** The invariant must hold for code defaults and
  deployment profiles, for v2 and v3 separately. v3 gets its own Core
  timeout settings, so the v2 router and the Phase D classifier are
  untouched; the knowledge-base tool has its own 10 s per-call timeout. Today the gateway waits 35 s while Core may take
  20 s × 2 + 2 = 42 s on `cust_0007`.
- **Spec 040 §6 drift.** It is resolved by ratifying the implemented
  v2 band, `WORKFLOW_ADJACENT` included.
- **Spec 040 addendum 2026-11-11.** Still PROPOSED although deployed.
  It is proposed for acceptance with its admission amended by U-3 (its
  adjacent-ambiguity class enters the forced `READ_ARTIFACT` loop
  instead of `destructive=False`), and is subsumed by `plane_hint=data`
  under the hint flag.

## Constitution §11 and §31: why this is not "model routing"

§11 sits under *Model and provider agnosticism*. "Model routing MUST
NOT be inferred from arbitrary user content … model-generated
suggestions" governs **which model or provider** serves a request.
Choosing the knowledge-base plane, the data plane or both is
application workflow dispatch owned by the gateway (§9). It is
necessarily content-dependent. That is the interpretation accepted in
ADR-0002 ("Constitution §11 compatibility"), which this ADR reaffirms.

What §11 forbids remains impossible:
- The router's provider, model, endpoint and region are fixed,
  validated deployment configuration (EU residency and ZDR required).
- **No plane changes the model, provider or region.** KB and DATA both
  use Core's configured chat LLM, and the KB tool uses Core's
  configured embedder and reranker.
- Router output, `plane_hint` and message content cannot select a
  model, provider, endpoint, region, threshold or KB.
- Router failure triggers no secondary model or provider.

Under §29 and §31, the only new data class sent to the router provider
is the KB card, and only with owner approval (OP-7). It is admin-
authored KB names and descriptions, bounded to the request's KBs (20
entries, 128/300 characters), with positional aliases and no ids or
content. It goes to the same EU-resident, ZDR-required provider that
already receives the message. KB chunks reach only the chat LLM that
already receives them on the RAG path.

## Consequences

**Positive:**
- Data questions phrased with negation, hypotheticals, quotes,
  participles or "verificare se" stop being routed to documents or to
  closed clarifications.
- "Read-only" becomes a tested property. The pre-existing exposure of
  state-changing tools on the v2 semantic and forced paths is closed.
- The clause-splitting bypass of the hypothetical veto is closed.
- Organization-directory questions become reachable without the switch
  (discharging Spec 049 D-31).
- Cross-domain questions get both evidence classes, with citations.
- The switch becomes a typed, logged preference that works on every
  path.
- Routing quality becomes measurable against labels the engine did not
  produce.
- Growth follows capabilities (tool cards, KB card), not vocabulary.

**Negative and accepted:**
- One router call per non-terminal turn, per T1b-workflow turn and per
  non-commanding attachment-session turn under v3 `active`. Today only
  band turns pay it. Consequential commands and deterministic status
  reads pay nothing. Latency and cost
  are bounded by the timeout budget, gated in shadow and metered.
- On uncertain turns the pure read may answer from the "wrong" plane.
  The cost is one read, and the answer names its evidence class.
- Narrowing the v2 `FAMILY` and forced paths to the read admissions
  (OP-22) removes tools that those paths could call today. Commands
  still work through T1. Writes that the engine does not recognize (the
  Italian "Segna come indirizzate…", "Proponi un'esclusione…") then work
  only when rephrased as a recognized command or inside an attachment
  session that references the file; elsewhere the user gets a closed
  "write not recognized" answer.
- Company-import batch listings have no read tool and stay a reported
  gap (OP-27).
- On a negated or hypothetical attachment turn, staging tools are not
  admitted (OP-23).
- Follow-ups are routed correctly, but until Spec 042 they may be
  answered with a clarifying question (Spec 050 OP-24).
- A model-written KB query is a new input to Core retrieval. Core logs
  are sanitized first (Spec 050 D-27).
- Sending a stable `session_id` from the WebUI activates Phase C
  continuity in plain chat (Spec 050 OP-10). The authority rules are
  unchanged.

**Neutral:**
- The legacy recall rules remain in code as hints, T1 recognition and
  the mode-`off` rollback path. Retiring them is a later governed
  change.

## Rejected alternatives

1. **Keep regex plane routing and fix each false positive.** This
   repeats the history that produced the defects, contradicts Spec 040
   D-4, and cannot express cross-domain.
2. **Route every non-veto turn, including engine commands, through the
   router.** That would change the accepted write path (safe-workflow
   commands would become clarifications or read-only turns), add
   latency to deterministic reads, and buy nothing: a positive engine
   decision is already the accepted command route with its guards.
3. **Keep `destructive=False` as "read-only".** It admits 20
   state-changing, staging, artifact or paid tools (F-1). Demotion and a
   permissive fallback are safe only with a typed pure-read set.
4. **Free-text router output (sub-questions, queries).** It would be a
   new injection and content-leakage channel (§33) that needs its own
   sanitization contract. The loop decomposes questions itself.
5. **Keep the closed CLARIFY default for uncertain non-terminal
   turns.** This is the user-visible failure the owner reports. With
   the typed read admissions it buys no safety.
6. **Narrow the tool schema per routed family.** A wrong family would
   hide the right tool.
7. **Reimplement retrieval in the gateway, or ingest relational data
   into the KB.** That would violate §9/§17 (Core owns retrieval) and
   create a second source of truth for business records.
8. **Embedding pre-routing.** It is a cost optimization, not a
   correctness fix. It is left as future work, as in Spec 040.
9. **Route everything to the agent loop with both planes.** It is
   simple, but it pays loop latency and tool tokens on pure document
   questions, which the RAG path answers better with native citations.
   It also removes the measurable plane decision.
10. **A punctuation-lookbehind `e\s+se` (revision 1).** Equivalent in
    practice to `^e\s+se`, because the splitter consumes the
    punctuation, and it leaves the F-2 bypass open.
11. **A mood-keyed anchor, `^se` + imperfect subjunctive (revision 2).**
    It missed every shape with a word between "se" and the verb, with
    "qualora"/"nel caso", with an indicative verb, and in English, and
    it matched conditional reads ("…, e se fossero già state contattate
    dimmi quando"), which modes `off` and `shadow` would send to RAG.
12. **Keep the consumed conjunction on the clause, or match the anchors
    on the unsplit text.** "…, e se fossero già state contattate dimmi
    quando" would then match `\be\s+se\b` and the whole message would
    become R-HYPOTHETIC, the read misroute this ADR removes. Keying the
    veto to command clauses closes the bypass without touching reads.
13. **Keep `FULL` for every engine safe-workflow and status route
    (revision 2).** Recall false positives ("Is there a template for a
    supplier qualification questionnaire in the docs?") then receive
    every tool, which contradicts Decision 1.

## Rollback

With `AGENT_PLANE_ROUTER_MODE=off`, `AGENT_KB_TOOL_ENABLED=false` and
`AGENT_PLANE_HINT_ENABLED=false`, today's behavior is restored
**except** for these unflagged changes, each enumerated in Spec 050
§13.4 and each a narrowing, a log-only addition or a §33 fix:
- U-1, U-2: the D-5 safety-pattern change (owner point OP-3 may gate
  it); (a) stops sending "verificare se"-style reads to documents, and
  (b) never changes a read;
- U-3: the typed read admissions on the existing v2 `FAMILY` and forced
  read-only paths, which amends addendum 2026-11-09 item 4 and addendum
  2026-11-11 (OP-22 may put it behind a default-on flag);
- U-4: the `effect` declaration on every tool (no run-time effect);
- U-5: the attachment-path routing record and counter;
- U-6: the Core retrieval log sanitization.

Also:
- `AGENT_PLANE_HINT_ENABLED=false` makes the capability false. The
  WebUI then shows the binary switch and stops sending `session_id`.
- No data migration exists. Plane memory is ephemeral.
- Each unflagged change reverts by code revert.

## References

- Spec 050 pack: `retriva-gateway/specs/050-capability-grounded-multi-plane-routing/`
  (`spec.md`, `architecture.md`, `plan.md`, `tasks.md`, `acceptance.md`,
  `openapi.yaml`, `eval-corpus-seed.jsonl`, `baseline-engine-only.md`)
- ADR-045 and Spec 040, with addenda 2026-11-09 and 2026-11-11
- ADR-0002 and Spec 001
- ADR-048 and Spec 049 (`retriva-crm-assistant`)
- ADR-046 and Spec 042 (`retriva-core`)
- `retriva-core/docs/governance/spec-adr-registry.yaml`
