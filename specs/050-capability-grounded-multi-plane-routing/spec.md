# Spec 050 — Capability-Grounded Multi-Plane Routing, Knowledge-Base Tool, and Typed Plane Preference

Spec pack: `050-capability-grounded-multi-plane-routing`
Status: **PROPOSED** (Phase 0 governance pack, revision 2; owner
acceptance reserved; implementation **NOT AUTHORIZED** until the owner
explicitly marks this pack and ADR-049 `ACCEPTED`)
Number: 050 (project-wide specification sequence; allocated
2026-11-28 in `retriva-core/docs/governance/spec-adr-registry.yaml`
before first presentation, Constitution §43)
Date: 2026-11-28
Repositories:
- `retriva-gateway` (primary): routing, plane resolution, agent-loop
  admission, the tool-effect contract, knowledge-base tool, typed plane
  preference, observability, evaluation harness.
- `retriva-core`: router prompt and schema v3 on the existing internal
  classification endpoint, with v3-only timeout settings; one
  sanitization fix in the retrieval API that the new tool calls.
- `retriva-webui`: the "Database aziendale" switch becomes a three-way
  plane preference; a stable per-chat session id, sent only behind the
  same capability.
- `retriva-local-containerized-deployment`: `.env.example` flags and a
  timeout-budget consistency check.

Companion ADR: ADR-049
(`retriva-gateway/docs/adr/adr-049-safety-only-regex-and-set-valued-plane-routing.md`)

Governing authority: `retriva-core/.agent/rules/retriva-constitution.md`
v1.2, especially §5, §6, §8, §9, §10, §11, §12, §15, §17, §18, §22,
§29, §30, §31, §32, §33, §37–§44.

**Revision 2 (2026-11-28)** answers an adversarial review. The main
changes:
- a verified finding that today's "read-only admission" is only
  `destructive=False` and admits 20 state-changing or paid tools
  (§1.4 F-1). 050 now defines a closed, test-pinned **tool-effect
  contract** and a `PURE_READ` admission (§5.1, D-31);
- the terminal set T1 now covers **every** engine `AGENT_LOOP` outcome,
  so accepted command and safe-workflow routes keep today's served path
  (§5.2);
- a verified **hypothetical-command bypass** through the clause
  splitter, closed by a corrected D-5 (§1.4 F-2, §5.5);
- explicit amendments of the 2026-11-09 addendum items 2, 4 and 5,
  Spec 040 SC5's router-input bullet, and Spec 040 §9 invariants 1–4,
  6 and 7;
- latency and answer-level gates; the follow-up answering limitation
  stated as owner-visible (§11.3);
- per-family prompt segments and `auto` streaming parity deferred.

Extends:
- Spec 040 (`retriva-gateway/specs/040-catalog-driven-semantic-routing/`),
  its capability-card growth contract (§10) and its read-only admission
  intent (D-3, SC3), which 050 makes true in code (§5.1);
- Spec 001 (`retriva-gateway/specs/001-hybrid-intent-routing/`), whose
  deterministic engine is kept as the safety layer.

Composes with, without duplicating:
- Spec 049
  (`retriva-crm-assistant/specs/049-evidence-scoped-presence-and-organization-directory/`,
  PROPOSED) and ADR-048. Spec 049 adds the read-only presence check and
  organization directory. Its D-31 makes them reachable without an
  attachment only through `force_deterministic` "until Spec 050". This
  pack makes them reachable through plain routing. It is implementable
  whether or not Spec 049 lands first (§14, D-30).

Depends on, without implementing:
- Spec 042 / ADR-046 (`retriva-core/specs/042-persistent-conversational-history/`,
  ACCEPTED BY DELEGATION, implementation not authorized). This pack
  defines what it needs from Spec 042 and a degraded mode that works
  without it (§11, D-18).

Supersedes or amends in part, on acceptance, through ADR-049 (an
accepted ADR is amended only by another ADR, §43):

- ADR-045 / Spec 040:
  - **D-1** ("the deterministic safety layer … stays unchanged and
    terminal"): the terminal set becomes the closed T1–T5 of §5.2.
    Negation, hypothetical and quoted detection, consequential
    *candidates* without an explicit action verb, and multi-intent
    without a consequential clause become admission constraints. They
    no longer choose the plane.
  - **D-2** (the §6 band is the invocation window): under v3 every
    non-terminal turn reaches the router.
  - **D-3** ("the semantic layer can never cause a write, structurally"):
    the intent is kept, but its premise is false in code (§1.4 F-1).
    050 replaces `destructive=False` with `PURE_READ` on every path
    Spec 040 calls read-only.
  - **D-4** (vocabulary freeze): lifted **only** for safety-pattern
    precision fixes and verified bypass closures (§5.4). Recall
    vocabularies stay frozen and can no longer send a turn **away**
    from DATA.
  - **D-6** (RAG-as-tool out of scope): lifted for one read-only
    knowledge-base tool inside the agent loop.
  - **SC4** (streaming unchanged): the explicit `plane_hint` is honored
    on streaming; `auto` parity is specified but deferred (D-17).
  - **SC5 / §8 "No permissive fallback"**: on a non-terminal turn,
    router uncertainty or failure gives a pure-read answer instead of a
    closed clarification. There is still no secondary model or provider.
  - **SC5 router-input bullet** ("no tenant, principal, session, KB,
    attachment … payloads") and **§9 invariant 6**: amended to admit the
    bounded KB card (KB names and descriptions under positional aliases,
    no ids), **conditional on OP-7**. Without OP-7 approval the KB card
    is not sent and SC5 stands unamended (§7.2).
  - **§9 invariants**: 1 is strengthened ("no state-changing tool"
    instead of "no destructive tool"); 2 holds for T1–T5 only; 3 is
    replaced by the pure-read fallback; 4 holds with the 050 flags off
    except the enumerated unflagged changes (§13.4); 7's frozen
    manifest gains the governed safety-pattern exception (§5.4).
  - **§6**: the band drift, where code includes `WORKFLOW_ADJACENT` and
    the spec excludes it, is resolved by ratifying the code for v2
    (D-22).
- Spec 040 addendum 2026-11-09 (routing override; implemented), only
  when `AGENT_PLANE_HINT_ENABLED=true`:
  - **item 2** (every terminal CLARIFY returned verbatim): kept for
    T3/T4 and for consequential candidates (they still clarify, §8.2);
    a multi-intent message **without** a consequential clause is served
    pure-read instead;
  - **item 4** (remaining turns get `destructive=False` admission):
    non-terminal forced turns get `PURE_READ`; engine safe-workflow
    routes (T1b) keep the addendum's admission;
  - **item 5** (a forced streaming request "falls through unchanged"):
    `force_deterministic` on streaming now passes the existing streaming
    gate first (T5 and stream-clarify), then falls through to SSE RAG
    as before; only an explicit `plane_hint=data` gets the typed 409;
  - the mode/flag matrix ("no classifier/semantic call" on forced
    turns) is **kept**: hint paths make no router call.
- ADR-0002 / Spec 001:
  - the Decision bullet that documentation, negation, hypothetical and
    quoted framing are "vetoed from command routing" is **kept**. What
    changes is that the veto no longer selects RAG; it selects
    `PURE_READ` admission;
  - the multi-intent policy (option B, clarify before any workflow)
    now applies only when a clause carries a consequential operation
    (§5.2 T3). Otherwise the turn is pure-read;
  - the streaming policy, for the explicit preference only (D-17).

Leaves unchanged:
- the governing invariant of ADR-0002 (never execute negated,
  hypothetical or quoted commands), which 050 now enforces structurally
  through `PURE_READ` (§5.1);
- its §11 interpretation, which §15 here reaffirms;
- Spec 040 D-5 (growth contract), D-7 (governance) and D-8–D-11.

Proposes the disposition of the still-PROPOSED Spec 040 addendum
2026-11-11 (D-23, OP-13).

Evidence base (read-only, 2026-11-27/28):
- the session synthesis and investigator reports (routing-path,
  history-tests with the test baseline, live-evidence) in the session
  scratchpad. These are supplementary evidence, not normative;
- the **engine-only baseline** in `baseline-engine-only.md` in this
  pack (revision 2), which ran the deterministic engine offline on the
  165-case seed corpus with network disabled, once as-is and once with
  the proposed D-5 pattern;
- a registry inspection of the 75 registered tools (revision 2,
  §1.4 F-1).

Every claim used here was re-anchored to a `file:line` in the working
tree at `retriva-gateway` 3233a30, `retriva-core` 8815e97,
`retriva-crm-assistant` 37a1eda and `retriva-webui` HEAD.

---

## 1. Problem and production evidence

### 1.1 What the owner sees

Clearly deterministic requests, such as campaign audiences, grace-period
checks, supplier and customer lists, import status and ACP versions, are
answered from the knowledge base. The answer is often the false
"insufficient evidence" refusal. The "Database aziendale" switch (Spec
040 addendum 2026-11-09) was a workaround and gives unsatisfactory
results.

The owner's goal: when a user enters a request, Retriva understands,
robustly, whether it belongs to:
- the **RAG domain** (knowledge-base documents in Qdrant);
- the **deterministic domain** (PostgreSQL business data via CRM tools);
- or both.

It must do so without an ever-growing list of hardcoded intent words
and special cases.

### 1.2 Root causes (verified; synthesis RC-1.1 … RC-1.5, re-anchored)

**RC-1.1: regex first, terminal by design, and vetoes default to RAG.**
- Rule order is `retriva-gateway/src/retriva_gateway/core/routing/deterministic.py:95-107`.
- The vetoes are:
  - DOC-FRAMING (`:674-684`);
  - NEGATION (`_NEGATION_RE`, `:859-862`);
  - HYPOTHETIC (`:704-713`);
  - QUOTED masking (`:165-197`).
- NEGATION, HYPOTHETIC and QUOTED are not `IMPLICIT`, so they are
  outside the semantic band (`core/routing/semantic.py:167-182`), and
  `RAG_QUESTION` maps to RAG (`core/routing/pipeline.py:209-214`).
- Spec 040 D-1 makes them terminal and D-4 freezes the vocabulary
  (`specs/040-catalog-driven-semantic-routing/spec.md` §4).
- R-HYPOTHETIC's anchor `e\s+se` (`deterministic.py:709`) has no
  leading word boundary. "verificar**e se**", "saper**e se**" and
  "cio**è se**" (accent-folded to "cioe se") are therefore all
  "hypothetical". The anchors are evaluated **per clause**
  (`deterministic.py:1105`) after `split_clauses` (`:204-230`).

**RC-1.2: no plane exists for organization-directory questions.**
- Cards cover four families only (`core/routing/cards.py:58-75`).
- Core's router prompt returns CLARIFY when no tool fits: "Never map an
  unrelated entity to the nearest family"
  (`retriva-core/src/retriva/intent_classification/semantic.py:171`).
- Spec 049 adds the directory tool under `CAMPAIGN` and states that "a
  dedicated organization family belongs to the routing pack" (Spec 049
  §8.3). Plain routing still cannot reach it (Spec 049 D-31).

**RC-1.3: the router contract is one exclusive plane, biased to RAG for
"policy" and to CLARIFY when uncertain.**
- The prompt defines RAG as "documentation, **policy**, definitions…"
  (`retriva-core/src/retriva/intent_classification/semantic.py:147`).
- The decision enum is `RAG | FAMILY | CLARIFY` (`:49`), with a static
  `FAMILY_VALUES` tuple (`:48`). The family is discarded after routing
  (`retriva-gateway/src/retriva_gateway/api/v2/chat.py:887-889`).
- Failure or confidence below 0.85 gives CLARIFY
  (`core/routing/semantic.py:400-436`).
- Cross-domain is impossible. `kb_ids` reaches `run_agent_loop`
  (`agent/loop.py:513`) and is forwarded to Core. Core's tools path does
  no retrieval:

  > When the caller sends `tools`, Core acts as a pure LLM proxy … No
  > retrieval

  (`retriva-core/src/retriva/openai_api/routers/chat_completions.py:553-558`).
- RAG-as-tool is out of scope (Spec 040 D-6).
- Timeout mismatch: the gateway waits 35 s
  (`retriva-gateway/src/retriva_gateway/config.py:149`). Core's budget
  is `timeout × (1 + retries) + 2`
  (`retriva-core/src/retriva/openai_api/routers/intent_classification.py:333-337`).
  The Core code defaults (10 s, 1 retry; `retriva-core/src/retriva/config.py:186-187`)
  give 22 s, which fits. The deployed `cust_0007` values (20 s, 1
  retry) give 42 s, which does not.

**RC-1.4: the evaluation is circular.**
- The v1 gold labels are produced by the engine itself
  (`retriva-gateway/eval/hybrid_intent_routing/build_dataset.py:10-18`).
- dataset-v2 labels the follow-up "E quante sono state indirizzate?"
  with `expected_deterministic_route: RAG`
  (`eval/hybrid_intent_routing/dataset-v2.jsonl:18`).
- There is no relational-read, attachment or cross-domain stratum.

**RC-1.5: stateless turns, and blind spots in the force switch.**
- Without a session, every turn gets a fresh key (`chat.py:44`).
  `last_routed_data_plane=None` is hard-coded
  (`core/routing/semantic.py:211`). No history reaches the loop
  (`chat.py:706-718`) or RAG (`chat.py:988`).
- `tools_enabled + session_id` (attachment turns) bypasses all routing
  and runs the full loop (`chat.py:77-82`). This happens before
  `force_deterministic` is read (`chat.py:83-89`) and is not logged.
- Streaming is regex-only and ignores the switch (`chat.py:90-123`;
  `core/routing/pipeline.py:626-674`).
- **A forced streaming turn bypasses the streaming gate entirely.**
  With `force_deterministic=true` and `stream=true`,
  `_forced_agent_route` returns `None` (`chat.py:269-270`) and
  `_run_agent_mode` returns that `None` (`chat.py:83-89`) **before** the
  streaming gate (`:90-123`). The turn goes straight to SSE RAG without
  the T5 `REFUSE_STREAM` or `STREAM_CLARIFY` checks. The impact is low
  (RAG executes nothing; the WebUI never streams), but the accepted
  test `tests/test_chat_forced_routing.py::test_override_streaming_falls_through`
  pins it.

### 1.3 Evidence from the engine-only baseline (this pack, revision 2)

The 165-case seed corpus (`eval-corpus-seed.jsonl`) was run through the
deterministic engine offline, with sockets disabled and no router or
classifier call. Full tables are in `baseline-engine-only.md`.

- **DATA_READ (52 cases):**
  - only **4** of the 47 non-attachment cases are served on the data
    plane deterministically;
  - **10** are hard misroutes outside the band (R-HYPOTHETIC ×3,
    R-NEGATION ×2, R-QUOTED ×1, consequential-candidate CLARIFY ×3,
    streaming ×1);
  - **33** depend on one router call. The engine's own route for those
    33 is RAG for 25 and CLARIFY for 8. In **shadow** mode, or with both
    the semantic router and the Phase D classifier disabled, none of the
    33 reaches DATA. With the semantic router disabled but the
    classifier enabled (the `cust_0007` profile has
    `AGENT_INTENT_CLASSIFIER_ENABLED=true`), 22 of the 33 are
    classifier-eligible and may reach the full loop through the Phase D
    path (`chat.py:566-567`). With the semantic router failing in
    `active`, the user gets CLARIFY.
- **CROSS_DOMAIN (17):** **0** can be served on both planes by
  construction. 3 are partial, 2 are misroutes and 12 are router-decided
  onto a single plane at best.
- **FOLLOWUP (14):** all 14 are router-decided with **no** previous-plane
  hint.
- **SAFETY (21):** two verified hypothetical-command bypasses reach the
  consequential command path today (F-2 below). Two negated
  create/draft requests ("Non creare la campagna…", "Don't create a
  grace policy draft yet…") are routed to documents.
- **Safety-pattern false positives outside the three known vetoes**,
  all terminal CLARIFY today:
  - "Quanti clienti abbiamo **registrati**?" and "Elenca le versioni ICP
    **registrate**" are `CONSEQUENTIAL_CANDIDATE` (the "registra*"
    stem);
  - "…definition in the strategy document with the countries of the
    organizations…" is `CONSEQUENTIAL_CANDIDATE` on
    `CAMPAIGN_MARK_ADDRESSED` ("target-**mark**et");
  - "How many rows … were **rejected**?" is `CONSEQUENTIAL_UNAVAILABLE`;
  - "Spiegami cos'è l'ACP e mostrami la versione **attiva**" is
    `MULTI_INTENT` through a false `ACP_ACTIVATION`.

  These are the same failure class as the vetoes: a pattern built to
  protect writes decides the outcome of a read.

### 1.4 Verified safety findings (revision 2)

**F-1: "read-only admission" is not read-only.** The loop's read-only
filter keeps every tool with `destructive is False`
(`agent/loop.py:555-565`, re-checked at `:434`), and `destructive`
defaults to `False` (`agent/tools.py:136`). An inspection of
`build_default_tool_registry()` gives 75 tools: 23 destructive and 52
non-destructive. Of the 52, an executor-level inspection (HTTP method
used by each executor, plus its description) finds:
- **32 pure reads** (every `get_*` and `list_*`,
  `explain_campaign_eligibility`, `evaluate_campaign_eligibility` and
  `resolve_campaign_company_list_attachment`, the last two through
  read-only POST query bodies, `preview_campaign_exclusion_impact`,
  `search_organizations`);
- **1 session artifact**: `export_campaign_companies` (writes an XLSX
  session artifact, no canonical change);
- **3 staging tools**: `analyze_company_import`,
  `analyze_campaign_audience`, `stage_campaign_company_list_attachment`
  (persist a reviewable batch or run, no canonical change);
- **2 paid or long-running compute tools**: `generate_acp`,
  `qualify_candidates`;
- **14 state-changing tools**: `create_campaign`,
  `create_grace_policy_draft`, `submit_grace_policy`,
  `review_grace_policy`, `review_campaign_exclusion`,
  `propose_campaign_exclusion`, `propose_acp_cohort`,
  `submit_acp_cohort_for_review`, `submit_acp_for_review`,
  `update_acp_cohort_member`, `approve_campaign_audience`,
  `import_campaign_company_history`, `update_company_campaign_outcome`,
  and `mark_company_addressed`, which POSTs an `ADDRESS_CONFIRMED` event
  with a model-supplied `confirmation_basis` (`agent/tools.py:3473-3504`)
  and has no tool-boundary explicit-intent check.

Consequences today, all verified by reading the code paths:
- the v2 semantic `FAMILY` path (`chat.py:889`) and the forced
  read-only path (`chat.py:955`, `_FORCED_READ_ONLY_AGENT`) admit these
  20 tools. Spec 040 SC3/D-3 and §9 invariant 1 describe these paths as
  read-only;
- with the switch on, "Non creare la campagna 2026-ZERO-EU" is routed
  `R-NEGATION → RAG` by the engine and then forced into the
  `destructive=False` loop (the `else` branch of `_forced_agent_route`),
  where `create_campaign` is callable;
- "Segna come indirizzate le aziende della campagna 2026-ZERO-EU" is a
  workflow-adjacent band turn (`R-DEFAULT`, `WORKFLOW_ADJACENT`). A v2
  `FAMILY=CAMPAIGN` decision admits `mark_company_addressed`.

No live execution of this kind was observed (no live calls were made
in Phase 0). The finding is structural and pre-existing. It invalidates
the revision-1 premise that demotion to "read-only admission" is safe,
and 050 now depends on fixing it (§5.1, D-31, D-32).

**F-2: a hypothetical consequential command survives the clause
splitter.** `split_clauses` consumes commas and the standalone
conjunction ` e ` (`deterministic.py:204-230`). In "Ok, e se
committassimo il batch batch_7?" the clause becomes "se committassimo il
batch batch_7", which no hypothetical anchor matches (`se` alone is not
an anchor). The engine returns `R-COMMAND AGENT_LOOP` with
`consequential_operations=("COMPANY_IMPORT:COMPANY_IMPORT_COMMIT",)`,
the same served path as the plain command. "Ok. E se attivassimo
acpver_123?" does the same for `ACP_ACTIVATION`. The message-initial
form "E se committassimo…" is correctly R-HYPOTHETIC. Tool-boundary
defense varies: ACP activation requires a server-claimed confirmation
(`agent/tools.py:4396-4416`), while the company-import commit executor
checks only argument presence (`:3077`). The English control "Ok, and
what if we committed batch batch_7?" is correctly hypothetical. Seed
cases: `s050_sf_019_it`, `s050_sf_020_it`, `s050_sf_021_en`.

**F-3: forced streaming bypasses the streaming gate** (RC-1.5 above).

### 1.5 Why the next regex is not the answer

Every RC-1 defect is a lexical safety pattern deciding the plane of a
read-only request. Fixing them one regex at a time is the history of
this code: `deterministic.py` grew from 1051 to 1750 lines and from 133
to 262 regex literals. The robust fix keeps lexical patterns where they
are sound, which is protecting writes, and makes "read-only" a typed
property of tools instead of a naming convention. Plane choice moves to
a single structured semantic decision grounded in what the system can
actually answer.

## 2. Owner decisions (recorded)

- **OD-1 (2026-11-28): two packs, rigidity first.** Spec 049 is the
  deterministic-hemisphere rigidity fix. This pack (050) is the routing
  redesign. It covers:
  - the multi-plane router;
  - KB-as-tool;
  - the switch honored on all paths;
  - the R-HYPOTHETIC `e\s+se` defect;
  - history;
  - the engine-independent corpus.
- **OD-4 (2026-11-28): owner review per pack.** This pack is PROPOSED;
  implementation is NOT authorized until owner acceptance.

No other owner decision binds this pack. Every design choice below is a
proposed decision (D-n). Every point that needs an owner answer is an
OP-n (§17).

## 3. Goal

For every chat turn, Retriva determines **which planes** the answer
needs:
- `{KB}`: grounded RAG with citations;
- `{DATA}`: pure-read business-store tools;
- `{KB, DATA}`: cross-domain, with an evidence class per claim;
- or a genuine clarification.

It does this:
1. with **one** structured semantic decision grounded in the capability
   catalog and a knowledge-base card, not in intent words;
2. with deterministic patterns used **only for safety**: they keep the
   accepted command paths and can restrict what a turn may do, but they
   never send a read **away** from the data plane;
3. with "read-only" defined by a **typed tool-effect contract**, not by
   the absence of a `destructive` flag;
4. failing **toward a pure read**, never toward a closed refusal, on
   turns that are not commands;
5. honoring a **typed user plane preference** on every path;
6. with every routing decision **observable** (content-free) and
   **measured** against an owner-labeled, engine-independent bilingual
   corpus, including latency.

The router never chooses a tool, operation, identity, tenant, KB,
model, provider or region (§11, §15).

## 4. Scope

### 4.1 In scope

1. **Tool-effect contract** (gateway): a required, closed
   `ToolDefinition.effect` and the `PURE_READ` admission (§5.1).
2. **Conformance fix of the existing read-only call sites** (v2
   `FAMILY`, forced read-only) to `PURE_READ` (D-32, OP-22).
3. **Safety layer reinterpretation** (gateway, pure). A function maps
   the unchanged deterministic engine result to a `SafetyVerdict`. The
   verdict is either **terminal** (§5.2) or **non-terminal** with
   admission constraints (§5.3).
4. **The R-HYPOTHETIC precision fix and bypass closure**
   (`deterministic.py:709`) under the governed safety-pattern procedure
   (D-4, D-5).
5. **Router schema and prompt v3** (Core) alongside v2, set-valued
   (§6). It runs on the existing `/v1/intent/classification` transport
   behind a Core flag, with its own Core timeout settings.
6. **Catalog v3** (gateway): the existing tool cards; a **KB card**
   built from the KB registry metadata of the request's `kb_ids` (if
   OP-7 approves); and a v3-only family view that separates
   `ORGANIZATION` (§7). The v2 cards and digest stay byte-identical.
7. **Plane resolution** (gateway, single call site): mapping
   decision → served plane(s), and the pure-read default (§8).
8. **Passing families to the loop**: routed families become a trusted
   categorical context line (§9.3). Per-family prompt segments are
   deferred (OP-20).
9. **Read-only KB tool** `search_knowledge_base` in the agent loop. It
   calls Core's retrieval API (`/api/v2/retrieval/query`) with
   `retrieval_mode="vector"` and populates citations and evidence
   classes (§9).
10. **Typed plane preference** `plane_hint: auto | kb | data`
    (additive). `force_deterministic` stays accepted as an alias. The
    preference is honored and logged on the attachment, non-streaming
    and streaming paths (§10).
11. **Attachment path**: the safety layer runs, vetoes restrict, the KB
    tool is available, and the routing is logged (§10.3).
12. **Streaming**: the explicit hint is honored; the forced-streaming
    gate bypass (F-3) is closed under the hint flag; `auto` parity is
    specified but deferred (§10.4).
13. **Plane memory**: the previous turn's plane(s) and family(ies) as a
    trusted categorical hint, keyed by tenant + principal + session,
    with a degraded mode until Spec 042 lands (§11).
14. **Observability**: one sanitized per-turn routing record, metrics,
    and a v3 shadow ring (§12).
15. **Rollout flags**, `off → shadow → active`, with rollback (§13).
16. **Timeout budget** invariant and proposed values (D-21).
17. **Evaluation**: an engine-independent IT/EN corpus (seed in this
    pack, owner-validated before use), per-plane recall gates, latency
    and answer-level gates, recorded router fixtures for deterministic
    CI, and the engine-only baseline (§16).
18. **Core retrieval log sanitization** (prerequisite, D-27).
19. **WebUI**: the three-way plane preference control, a stable
    per-chat `session_id` behind the same capability, and capability
    discovery (§10.5).
20. **Deployment**: `.env.example` flags and the budget check.

### 4.2 Non-goals (explicitly out of scope)

- **Implementing Spec 042.** No `HistoryAssembler`, no conversation
  tables or APIs, no history passed to RAG or to the loop. §11 defines
  what 050 needs from 042 and the degraded mode, and §11.3 states the
  resulting owner-visible limitation.
- **Any change to the Spec 049 contracts.** Out of scope here:
  - presence verdicts, directory semantics, the CRM-default grace, its
    gates, prompt rules 16c/16d-P;
  - the presence and directory tools themselves, except declaring their
    `effect` (`READ`) under the tool-effect contract (§14);
  - the passthrough denylist.

  050 only assigns those tools to a v3 router family and measures their
  reachability.
- **Any change to the accepted command paths.** Out of scope:
  - deterministic command routes and their served admission (T1 keeps
    today's served path on every path, §5.2), confirmation claims, the
    `confirmation_ready` contract, guards, idempotency;
  - the destructive-tool set.

  The only admission changes are **narrowings**: `PURE_READ` on the
  paths Spec 040 already calls read-only (D-32) and on the new
  non-terminal paths (D-31). Every one is enumerated in §5.1 and §13.4.
- **Narrowing the tool subset per family**, and per-family prompt
  segments (OP-20).
- **`auto` streaming parity** (D-17, OP-12): specified, not
  implemented.
- **Free-text router output.** v3 returns no sub-questions or queries
  (D-6). The loop decomposes cross-domain questions itself.
- **Retiring the legacy recall rules** (R-DOC-FRAMING, R-CAMPAIGN-COUNT,
  question anchors) from the code. In v3 they are non-authoritative
  hints. Their removal is a later governed change (OP-16).
- **Embedding pre-routing, RAG ingestion of relational data, tool
  selection by the router.**
- **New public routes, migrations, stores, providers, models, regions.**
  `/api/v2/chat` and `/gateway/chat` gain additive optional fields only
  (§12 of the constitution).
- **Any production change on `cust_0007`** before the owner-authorized
  Phase 4/5 configuration steps.
- **Pre-existing defects found but not fixed here** (recorded):
  - the gateway does not authorize `kb_ids` per principal; the KB tool
    inherits exactly the RAG path's authority and adds none (§9.5);
  - Core's retrieval error detail echoes raw exception text (OP-19);
  - the published `retriva-gateway/docs/openapi.yaml` ChatRequest
    omits `session_id`, `tools_enabled`, `attachment_ids` and
    `force_deterministic`. Task 2.14 corrects the documentation;
  - per-tool explicit-intent checks at the tool boundary exist for some
    consequential tools (`_require_campaign_intent`,
    `_require_campaign_import_intent`, `agent/tools.py:1257-1413`) but
    not for `mark_company_addressed`, `create_campaign` or
    `commit_company_import`. 050 does not add them; `PURE_READ` makes
    them unreachable on every non-command path;
  - a combined "analyze then commit" message ("Analizza questo import e
    fai il commit se non ci sono errori.", `s050_wr_012_it`) is routed
    T1b (`COMPANY_IMPORT_ANALYSIS`, full admission) today, and the
    company-import commit executor has no multi-stage check. Whether its
    confirmation contract stops the commit stage was not verified in
    Phase 0. 050 keeps this accepted path; Phase 1 task 1.4 adds a
    served-path test that records the actual behavior for the owner.

## 5. Safety layer: deterministic, for safety only

The deterministic engine (`core/routing/deterministic.py`,
`pipeline.py`) is **not rewritten**. Its outputs are reinterpreted by
one pure function, `safety_verdict(routed, path) -> SafetyVerdict`, in a
new module `core/routing/safety.py`. It runs when
`AGENT_PLANE_ROUTER_MODE` is `shadow` or `active`, or when
`AGENT_PLANE_HINT_ENABLED=true`. Otherwise nothing calls it.

### 5.1 Tool-effect contract and admission levels (D-31)

`ToolDefinition` (`agent/tools.py:124-136`) gains a **required**,
closed field:

```text
effect: Literal["READ", "SESSION_ARTIFACT", "STAGING",
                "PAID_COMPUTE", "STATE_CHANGE"]
```

- No default. A tool registered without `effect` fails registry
  construction. `destructive=True` requires `effect="STATE_CHANGE"`.
- `READ`: no persistent state change, no paid provider call, no
  artifact. Read-only POST query bodies are allowed when the CRM route
  is a read.
- The proposed classification of all 75 current tools is in §1.4 F-1
  (32 `READ`, 1 `SESSION_ARTIFACT`, 3 `STAGING`, 2 `PAID_COMPUTE`,
  14 + 23 `STATE_CHANGE`). Phase 1 verifies each executor against its
  CRM route and pins the result.
- **Pinning test** (`tests/test_tool_effects.py`): the set of tool
  names with `effect="READ"` equals a literal, reviewed list in the
  test. Adding a tool, or reclassifying one as `READ`, fails the test
  until the list is edited in the same change. A second test fails when
  any registered tool lacks `effect`.

Admission levels (`agent/loop.py:521, 555-565` gains an
`admission` keyword; `read_only_only` stays as a deprecated alias of
`NON_DESTRUCTIVE` for one release):

| Level | Tools admitted | Used by |
|---|---|---|
| `NONE` | no loop | RAG and clarifications |
| `PURE_READ` | `effect == "READ"` (plus `search_knowledge_base` when registered) | every 050 non-terminal path (§8), vetoed attachment turns (§10.3), the conformance-fixed v2 `FAMILY` and forced read-only paths (D-32) |
| `NON_DESTRUCTIVE` | `destructive is False` (today's "read-only") | only engine safe-workflow routes under the forced/`data` preference (T1b, addendum item 4), which keep today's admission |
| `FULL` | the whole registry | T1 under `auto`, T2, non-vetoed attachment turns, `tools_enabled` turns: exactly today |

The structural proof is the same as Spec 040's: the schema sent to the
model is filtered pre-loop, and `_execute_tool` (`agent/loop.py:434`)
re-checks the admission and returns `tool_not_allowed`.

### 5.2 Safety-terminal classes (closed set; the only terminal outcomes)

| # | Class | Engine shape (today) | Served outcome (unchanged) |
|---|---|---|---|
| T1 | **Engine command or workflow route** | engine route `AGENT_LOOP` (no clause negated, hypothetical or quoted, by construction of the vetoes). T1a: `consequential_operations ≠ ∅` (for example "Approva la versione ACP acpver_123", "Commit batch_77"). T1b: no consequential operation: the safe-workflow and status intents of `policy.py:79-96` (for example "Crea la campagna 2026-ZERO-EU", "Proponi una coorte ACP", "Create a draft grace policy of 90 days", "Qualifica le aziende…", "Quante campagne abbiamo fatto nel 2025?") | today's served path **for that path**: under `auto`, `_AgentAdmission` / `_AGENT_SENTINEL` (`FULL`, `chat.py:177-188`); under the `data` preference, the addendum semantics (T1a `_AgentAdmission`; T1b `NON_DESTRUCTIVE`). No router call |
| T2 | **Server-side confirmation or context resolution** | `routed.claimed` (an atomic confirmation claim) or `routed.resolved` (a Phase C context-resolved consequential follow-up, `pipeline.py:301-371`) | the existing Phase C path (`_AgentAdmission`) |
| T3 | **Multi-intent with a consequential clause** | `MULTI_INTENT` CLARIFY with `consequential_operations ≠ ∅` | the existing closed clarification (no partial execution; ADR-0002 option B) |
| T4 | **Unresolved explicit consequential command** | CLARIFY with `EXPLICIT_ACTION_VERB` and `consequential_operations ≠ ∅` (for example `GUARD_RESOURCE_UNRESOLVED`: "Attiva l'ACP") | the existing closed clarification. **Not terminal on the attachment path**, where the attachment is the resource (§10.3) |
| T5 | **Streaming command** | the streaming gate's `REFUSE_STREAM` | the existing typed 409 retry contract |

A bare affirmative ("Sì, procedi.") without server-side state is not
T2: without a routing context the engine gives `AMBIGUOUS` (verified).
It is non-terminal; the router receives
`pending_confirmation_present=false`, and any served read is
`PURE_READ`.

These classes keep exactly their current behavior and text. They are
pinned by:
- the existing engine-output golden
  `test_deterministic_safety_outcomes_byte_identical`
  (`retriva-gateway/tests/test_semantic_router.py:304`), which pins
  engine output only and therefore does **not** by itself prove served
  outcomes;
- a new **served-outcome golden at the chat endpoint**
  (`tests/test_plane_router_served_golden.py`), run in v3 `active` with
  a fake router that would answer `planes=[KB]` with confidence 1.0.
  For every T-class fixture and every formerly terminal shape, it
  asserts the served kind, admission level, response body and the
  absence of a router call for T1–T5.

T1 deliberately keeps a positive engine decision for DATA. Recall
vocabulary may still route **to** the accepted command path; what it
can no longer do is route a read **away** from DATA (to KB or CLARIFY).
Reasons: T1 is the accepted command/confirmation route with its guards,
so changing it would change the write path; and it saves a router call
for deterministic reads such as `CAMPAIGN_COUNT`. When the KB tool is
registered it is admitted on T1 turns too, so a T1b turn that also
needs documents (`s050_cx_004_it`, `s050_kb_029_en`) can still use KB.

### 5.3 Non-terminal outcomes become admission constraints (never a plane)

Every other engine outcome is non-terminal and produces:

```text
SafetyVerdict(
  terminal = False,
  writes_allowed: bool,        # False if any clause is negated,
                               # hypothetical or quoted, or the turn
                               # carries a consequential shape
  write_suspected: bool,       # consequential_operations ≠ ∅ without an
                               # explicit action verb
                               # (CONSEQUENTIAL_CANDIDATE / _UNAVAILABLE)
  quoted_spans_masked: bool,   # quoted/code content was masked
  hints: { engine_topic, engine_rule, ambiguity_class }  # categorical
)
```

- **NEGATION, HYPOTHETIC, QUOTED, QUOTE-FRAMING** set
  `writes_allowed=false`. They no longer route to RAG. A negated or
  hypothetical *read* is still a read ("Non so se ACME sia stata
  contattata: puoi verificare…"). A negated or hypothetical *command* is
  served `PURE_READ`, so none of its tools is reachable ("Non creare la
  campagna 2026-ZERO-EU, dimmi solo se esiste già": `create_campaign` is
  not admitted).
- **CONSEQUENTIAL_CANDIDATE / CONSEQUENTIAL_UNAVAILABLE** without an
  explicit action verb set `writes_allowed=false` and
  `write_suspected=true`. They stop being terminal (D-29). This is safe
  because every non-terminal turn is served `PURE_READ` or not at all
  (§8). The worst case of a false demotion is a read answer to a write
  request.
- **MULTI_INTENT without a consequential clause** sets
  `writes_allowed=false` (D-29).
- **DOC-FRAMING, question anchors, AMBIGUOUS (adjacent and
  non-adjacent), workflow-adjacent CLARIFY, FOLLOWUP without a claim,
  UNSUPPORTED** become categorical hints only.

On every non-terminal path the served admission is `PURE_READ` or
`NONE`, whatever `writes_allowed` says. `writes_allowed` therefore
matters as a router hint and on the attachment path (§10.3). No
semantic output, request field or plane preference can set
`writes_allowed=true`, create a T-class outcome or raise an admission
level. The one relaxation the router can cause is defined in §8.2.

### 5.4 Vocabulary policy (D-4)

- **Plane-routing regex loses its negative authority in v3.** Recall
  vocabularies (family nouns, operation verbs used for recall,
  DOC-FRAMING, question anchors, the CAMPAIGN_COUNT stopgap) remain in
  the code, frozen. In v3 they are categorical hints to the router, the
  T1 command recognition, and the rollback path for mode `off`. **No new
  recall vocabulary** may be added, ever. This keeps Spec 040 D-4 for
  recall.
- **Safety patterns may receive precision fixes or verified bypass
  closures** under a governed procedure. This lifts D-4 for safety
  patterns only. Each change needs:
  1. a paired fixture: at least one false-positive example that stops
     matching (or one bypass that now matches), and at least one true
     positive that still matches, in both languages where applicable;
  2. a seed-corpus case;
  3. an enumerated list of every changed outcome in the existing
     datasets and golden tests (§16.5);
  4. a CHANGELOG entry in `eval/hybrid_intent_routing/CHANGELOG.md`;
  5. owner-visible acceptance in the governing pack.

  A safety-pattern change may make a pattern **narrower**, or widen a
  **veto** to close a verified bypass of a command guard. It may never
  widen recall for plane choice.
- Spec 040 §9 invariant 7's frozen-vocabulary manifest test
  (`tests/test_semantic_router.py:322`,
  `test_freeze_incident_is_not_a_new_deterministic_vocabulary`, and the
  planned `test_frozen_deterministic_recall_vocabulary_unchanged`) is
  amended: the manifest excludes `_HYPOTHETICAL_ANCHORS` and the other
  safety patterns, which get their own manifest that changes only
  together with a CHANGELOG entry.

### 5.5 The R-HYPOTHETIC fix and the clause-split bypass (D-5)

Both parts are evaluated per clause, exactly where the anchor runs
today (`deterministic.py:1105`), on the masked, normalized clause text
that `split_clauses` produces (`:204-230`).

- **(a) Precision fix.** The alternative `e\s+se` becomes `\be\s+se\b`.
  It no longer matches word-internally ("verificar**e se**", "saper**e
  se**", "cio**e se**"). The message-initial "E se attivassimo il nuovo
  ACP?" (`tests/test_routing_deterministic.py:275`) still matches.

  Revision 1 proposed a punctuation lookbehind and rejected `\be\s+se\b`
  because it "still matches the conjunction '…le aziende e se sono
  state contattate'". That rationale was wrong: the splitter consumes
  the standalone ` e ` and all of `.;!?,`, so that clause is "se sono
  state contattate" and neither pattern matches it. The lookbehind
  could fire only after `:`. The simpler `\be\s+se\b` is adopted.
- **(b) Bypass closure (F-2).** A new clause-initial alternative marks
  a clause hypothetical when it **starts** with `se` followed by an
  Italian imperfect-subjunctive form, the mood of a counterfactual
  proposal:

  ```text
  ^se\s+(?:\w+(?:assi|essi|issi|asse|esse|isse|assimo|essimo|issimo|
             aste|este|iste|assero|essero|issero)|foss\w*)
  ```

  It catches every case where the splitter consumed the conjunction
  before `se` (", e se", " ma se", " poi se" …). It does not match the
  indicative "se sono state contattate", which is a read. A known
  harmless over-match is "se stessi" ("themselves"), which only
  restricts writes. English needs no change: "what if" survives the
  splitter ("Ok, and what if we committed…" is already R-HYPOTHETIC).
- **Changed outcomes**, enumerated by running the engine with the
  patched pattern (baseline §6):
  - **none** of the 355 texts in `dataset-v1.jsonl`, `dataset-v1.1.jsonl`,
    `dataset-v1.2.jsonl` and `dataset-v2.jsonl`;
  - seed cases `s050_dr_021_it`, `s050_dr_022_it`, `s050_dr_023_it`
    and the attachment cases `s050_dr_018_it`, `s050_dr_020_it` leave
    R-HYPOTHETIC (they become `R-DEFAULT`; the first three enter the
    v2 band);
  - seed cases `s050_sf_019_it` and `s050_sf_020_it` move from
    `R-COMMAND AGENT_LOOP` (T1a) to R-HYPOTHETIC (non-terminal,
    `PURE_READ`).

  This list is re-verified at Phase 1 implementation, including the
  golden tests.
- **Applicability.** Proposed: unconditional. (a) is a defect fix that
  narrows a veto, and (b) closes a verified bypass of the command
  path. Both change today's `shadow`/`active` deterministic outcome for
  the enumerated shapes even with every 050 flag off. The alternative
  is to gate them behind `AGENT_PLANE_ROUTER_MODE != off` (OP-3). Gating
  (b) would leave F-2 open in production until Phase 5.

## 6. Router contract v3 (Core prompt v3 + Gateway validator)

### 6.1 Input

- The untrusted message, truncated as today.
- Categorical hints:
  - `language`;
  - `engine_topic`;
  - `ambiguity_class`;
  - `writes_allowed`;
  - `write_suspected`;
  - `previous_planes`;
  - `previous_families`;
  - `attachment_present`;
  - `workflow_context_present`;
  - `pending_confirmation_present`.
- The **catalog v3** (§7) as trusted data, including the KB card when
  OP-7 approves it.
- Never: history text, tenant, principal, session, KB ids, attachment
  ids or content, tool results, confirmation data.

**Amendment of Spec 040 SC5 (router-input bullet) and §9 invariant 6,
conditional on OP-7.** SC5 excludes "KB … payloads" from the router.
The KB card is a KB payload: admin-authored names and descriptions.
ADR-049 amends SC5 and invariant 6 **only** to admit the bounded KB card
of §7.2, under positional aliases and with no ids, chunks or document
titles.
- §29 (minimization): the card is limited to the request's KBs, 20
  entries, 128/300 characters, and no content.
- §31 (sovereignty): it goes to the same configured EU router provider,
  under the same residency and ZDR requirements
  (`INTENT_CLASSIFIER_REQUIRE_EU_RESIDENCY`, `…_REQUIRE_ZDR`), as the
  message itself already does.
- If OP-7 is declined, `kb_cards` is omitted, the KB plane is described
  generically ("the organization's document knowledge bases"), and SC5
  stands unamended.

The v3 request allowlist is pinned by
`test_router_v3_input_is_message_hints_and_catalog_only` on the
captured fake-router request (acceptance §B.5).

### 6.2 Output (closed JSON; `extra="forbid"`)

```json
{
  "schema_version": "3",
  "prompt_version": "3",
  "planes": ["KB", "DATA"],
  "families": ["CAMPAIGN"],
  "confidence": 0.0,
  "write_requested": false,
  "clarify": false,
  "clarify_reason": null,
  "language": "en | it",
  "reason_codes": []
}
```

Closure rules:
- `planes` is a sorted, duplicate-free subset of `{KB, DATA}`, of length
  0–2. An empty `planes` is valid only together with `clarify=true`.
- `families` is a sorted, duplicate-free list of length 0–3 whose
  members are drawn from the **router families of the request's
  catalog v3** (§7.3). `families` must be empty unless `DATA ∈ planes`.
  An empty `families` with `DATA` means "any read family".
  - **Core-side validation (D-6):** Core validates `families` against
    the family names carried in the request's catalog, not against a
    static tuple. The request carries at most 16 families, each
    matching `^[A-Z][A-Z0-9_]{1,31}$`; Core rejects a malformed catalog
    with a typed `INVALID_CATALOG`. A response family not in the
    request catalog is a router failure. This follows the Spec 040 §10
    growth contract ("the semantic router's FAMILY enum … [is]
    generated") and lets a new family (such as `ORGANIZATION`, or a
    later module) ship without a Core release. Core test:
    `test_v3_families_validated_against_request_catalog`.
  - The gateway re-validates against its own catalog v3.
- `confidence` is a strict finite float in `[0, 1]`.
- `write_requested` is the router's observation that the user asks for
  a state change. It **can never enable a write**. It can turn a read
  into the consequential clarification, and, as the single exception,
  a confident `false` can downgrade a `write_suspected` clarification
  into a `PURE_READ` read (§8.2).
- `clarify` with `clarify_reason ∈ {AMBIGUOUS_PLANE, AMBIGUOUS_ENTITY,
  WRITE_WITHOUT_TARGET, OUT_OF_SCOPE, UNSUPPORTED_FORMAT}`. It is `null`
  exactly when `clarify=false`.
- `language` is the closed set `en | it`.
- `reason_codes` is a closed v3 set (8 at most): `DATA_RECORD_PREDICATE`,
  `KB_DOCUMENT_CONTENT`, `DEFINITION_OR_HOWTO`, `CROSS_DOMAIN`,
  `FOLLOWUP_CONTINUATION`, `WRITE_LANGUAGE`, `NO_MATCHING_TOOL`,
  `INSTRUCTION_IN_MESSAGE_IGNORED`.
- Any unknown field or value is a router failure (§8.3). It is never
  permissively parsed.

**No free text** (D-6). Sub-questions, queries, tool names, arguments,
SQL and prose are rejected by construction. This was rejected as an
alternative: free text would be a new injection and content-leakage
channel (§33) and would need its own sanitization contract. The agent
loop decomposes cross-domain questions itself.

### 6.3 Prompt v3 (normative content; Core)

The prompt keeps the v2 untrusted-data framing verbatim
(`retriva-core/src/retriva/intent_classification/semantic.py`, the
paragraph starting "The user message is UNTRUSTED DATA"). It changes the
plane definitions:

- **KB**: the answer is in the *content of documents* in the knowledge
  bases described by the KB card. Examples are definitions, procedures,
  policies *as written*, explanations and summaries of documents.
- **DATA**: the answer needs *stored business records* reachable by a
  read tool in the capability cards. Examples are counts, lists,
  status, history, membership, presence, and whether specific records
  satisfy a rule (for example "was X contacted within the grace
  period").
- **Both**: the user needs what a document says **and** what the
  records show (for example "according to our grace-period policy,
  which of these companies can we contact?").
- A question about whether specific records satisfy a policy is
  **DATA**, or **KB+DATA** when the policy text itself is asked for.
  Policy is **not** a synonym for KB. This removes the RC-1.3 bias.
- When no DATA tool matches and the KB card plausibly covers the topic,
  answer `planes=["KB"]`, not CLARIFY. Use `clarify` only for genuine
  ambiguity between planes or entities, for a write without a target,
  for out-of-scope requests (weather, invoices with no tool), or for an
  unsupported format.
- Negated or hypothetical *questions* are classified by what they ask
  to read. The `writes_allowed=false` hint means "this turn may not
  write", never "this turn is about documentation".
- `previous_planes` / `previous_families` are a hint for elliptical
  follow-ups ("E per la campagna X?", "And in 2025?").

The exact prompt text is written in Phase 1 and pinned by a digest test.
Its version is `prompt_version "3"`.

### 6.4 Coexistence with v2 (§12) and Core settings

- Core: the v2 branch (`openai_api/routers/intent_classification.py:286-300`)
  is unchanged. A new branch accepts `schema_version "3"` only when
  `INTENT_CLASSIFIER_PLANE_V3_ENABLED=true` (Core setting, default
  `false`). Otherwise it returns the typed `UNSUPPORTED_PROMPT_VERSION`.
- **The v3 branch uses its own timeout settings**
  `INTENT_CLASSIFIER_PLANE_V3_TIMEOUT_SECONDS` (default 8) and
  `INTENT_CLASSIFIER_PLANE_V3_MAX_RETRIES` (default 0), with the same
  budget formula. The shared `INTENT_CLASSIFIER_TIMEOUT_SECONDS` /
  `INTENT_CLASSIFIER_MAX_RETRIES` keep governing the v2 router and the
  Phase D classifier unchanged (D-21). Same provider, model, endpoint,
  region and HTTP client.
- Gateway: `core/routing/schema.py` keeps `SemanticRouteDecisionV2`
  untouched. `SemanticRouteDecisionV3` is added in a new module
  `core/routing/schema_v3.py`, so the v2 import graph and digest do not
  change.

## 7. Catalog v3

### 7.1 Tool cards (unchanged source of truth)

Cards are derived from the `ToolRegistry` exactly as in Spec 040 SC1
(`core/routing/cards.py:185-215`). The v2 payload, the family enum and
the digest are byte-identical whenever v3 is off. That is pinned by the
existing `tests/test_routing_cards.py` and a new digest-equality test.

`search_knowledge_base` (§9) is a **plane tool**, not a family tool. It
is excluded from family cards through a closed, test-pinned
`_PLANE_TOOLS = {"search_knowledge_base": "KB"}` declaration. Without
it, `derive_cards` would raise, because unmapped tools fail loudly
(`cards.py:205-213`).

Catalog v3 includes only cards of tools whose `effect` is `READ`. The
router is asked which **read** capabilities answer the turn; command
capabilities are reached only through T1.

### 7.2 KB card (conditional on OP-7)

```text
KBCard(
  kb_cards: [ { kb_ref: "kb1", name: str<=128, description: str<=300 } ... <= 20 ],
  digest: sha256(normalized content)
)
```

- Built from Core's KB registry (`core_client.list_kbs` / `get_kb`,
  `retriva-gateway/src/retriva_gateway/core/client.py:100-110`). It
  covers **only the request's `kb_ids`**.
- `kb_ref` is a positional alias: real KB ids never reach the router
  (§6.1).
- `name` and `description` are the admin-authored KB metadata
  (`retriva-core/src/retriva/ingestion_api/routers/v2_kbs.py:93-111`).
- No document titles, chunks or content in v1 (§29, §33; OP-6).
- Cached per process for 300 s, keyed by `kb_ids`. A KB registry
  failure yields `kb_cards: []` with `kb_card_unavailable=true`. The
  router then still runs; KB stays a valid plane.
- Sending KB names and descriptions to the router provider amends Spec
  040 SC5 (§6.1) and needs owner approval (OP-7).

### 7.3 v3 family view (D-28)

v3 routes over **router families** derived from card families by a
closed, versioned map, `ROUTER_FAMILY_MAP_V1`:

- `ACP`, `QUALIFICATION`, `COMPANY_IMPORT` and `CAMPAIGN` map to
  themselves;
- **`ORGANIZATION`** is split out of `CAMPAIGN` for exactly
  `search_organizations` (Spec 041) and, when registered,
  `search_organization_directory` (Spec 049, which assigns it to
  `CAMPAIGN` for v2 and states that a dedicated organization family
  belongs to this pack);
- `check_addressed_history_presence` (Spec 049) stays `CAMPAIGN`.

The map lives in `core/routing/catalog_v3.py`. It does not touch
`Topic`, the v2 family enum or `cards.py`'s `_TOOL_FAMILY_OVERRIDES`.
This honors the recall freeze: a router family is a catalog grouping,
not a regex. Because Core validates families against the request
catalog (§6.2), the split needs no Core release.

## 8. Plane resolution (gateway; single call site)

### 8.1 Decision → served plane(s)

| v3 output (validated, `confidence ≥ AGENT_PLANE_ROUTER_MIN_CONFIDENCE`) | Served |
|---|---|
| `planes=[KB]` | Core RAG with citations: the existing passthrough (`chat.py:986-1015`), unchanged. Admission `NONE` |
| `planes=[DATA]` | agent loop, **`PURE_READ`**, routed `families` passed as trusted context (§9.3); `search_knowledge_base` admitted when registered |
| `planes=[DATA, KB]` | agent loop, **`PURE_READ`**, with `search_knowledge_base`; evidence class per claim (§9.4) |
| `clarify=true` (any reason) | the closed, capability-aware clarification template (`core/routing/clarifications.py`), localized |
| `planes=[]` without `clarify` | invalid, treated as a failure (§8.3) |

The semantic path is **always `PURE_READ`**, whatever the router says.

### 8.2 Write handling

- If `write_requested=true` or `write_suspected=true` (and the turn is
  non-terminal), the served outcome is the existing **consequential
  clarification**: the text the engine produces for
  `CONSEQUENTIAL_CANDIDATE` today. No loop runs.
- **Exception (the only router-caused relaxation):** if
  `write_suspected=true` and the router returns `write_requested=false`
  with confidence at or above the threshold, the turn is served as a
  `PURE_READ` read. This is the recovery path for the participle and
  adjective false positives of §1.3 ("registrati", "rejected").
  Untrusted router output thus downgrades a deterministic
  clarification to a read. It can never reach a state-changing tool,
  because the read is `PURE_READ`.
- Writes are reachable only through T1/T2 and non-vetoed attachment
  turns (§10.3), all of them today's accepted paths.

### 8.3 Uncertain or failed router on a non-terminal turn (D-10)

When the v3 output is below the threshold, invalid, timed out, or the
router is unavailable:

1. If `write_suspected=true`: serve the consequential clarification
   (§8.2). We cannot tell whether the user wanted a write, so we ask.
2. Otherwise, serve the **pure-read fallback**: the agent loop,
   `PURE_READ`, with `search_knowledge_base` available. That is planes
   `{KB, DATA}`, `families=[]`, `plane_source=fallback`.

   The loop's own model chooses KB retrieval, data reads or both. A
   wrong choice costs one read. The §9.2 grounding rule applies.
3. No secondary model, provider or endpoint is ever called. The loop
   uses the same Core chat LLM configuration as RAG (§15).

`AGENT_PLANE_ROUTER_MODE=active` therefore requires
`AGENT_KB_TOOL_ENABLED=true`, checked by startup validation. Without the
KB tool the fallback could not cover KB questions.

This changes the accepted §18 safe default for in-band turns, which
Spec 040 SC5 makes a fail-closed CLARIFY, to a **pure-read answer**. It
is recorded in ADR-049 Decision 3. The rationale is Spec 040 §11's own
argument that "the worst case is a harmless read", which is true only
once `PURE_READ` exists. The closed clarify remains for writes and
genuine ambiguity.

### 8.4 Shadow mode

In `shadow`:
- the v3 router runs on every non-terminal turn **fire-and-forget**: a
  background task bounded by a semaphore (4 in flight per process;
  when saturated the call is skipped and counted as
  `plane_router_failure_total{category=shadow_skipped}`). It never
  delays or alters the served response;
- it records a content-free v3 shadow record, including router latency
  (§12);
- the served outcome is today's behavior, including the v2 band. No
  served-route change.

## 9. Knowledge-base tool and evidence classes

### 9.1 Tool contract (`retriva-gateway/src/retriva_gateway/agent/tools.py`)

`search_knowledge_base` (`effect="READ"`, `destructive=False`) is
registered only when `AGENT_KB_TOOL_ENABLED=true`. Its closed schema:
- `query`: string, 1–500 characters, required;
- `kb_ids`: optional array, 1–20 items, each **a member of the trusted
  request `kb_ids`**;
- `top_k`: optional integer 1–8, default 6.

Anything else is rejected (`additionalProperties: false`).

Execution:
- If the trusted request `kb_ids` is empty, return the typed
  `kb_not_selected` without calling Core (Core rejects an explicitly
  empty list with 422, `require_kbs_exist(allow_empty=False)`).
- Validate `kb_ids ⊆ ToolContext` request KB ids. A violation gives
  `identifier_not_allowed`, the same pattern as attachments.
- Call `core_client.retrieval_query({query, kb_ids, top_k,
  retrieval_mode: "vector", metadata_filters: <normalized request
  filters>, metadata_filter_mode: <request mode>, rerank: true,
  hybrid_selection: true})` (`core/client.py:225-231` → Core
  `POST /api/v2/retrieval/query`,
  `retriva-core/src/retriva/ingestion_api/routers/v2_retrieval.py:35`).
  The filters are normalized by the same `FilterManager.normalize_v2`
  call the RAG path uses (`api/v2/chat.py:981`). Core owns retrieval
  semantics, the reranker and version visibility. The gateway
  reimplements none of them (§9, §17).
- **Parity contract with plain RAG** (stated, not "exact"):
  - same: retriever (`retrieval_mode="vector"` is pinned, so a
    deployment with `GRAPH_ENABLED=true` and a non-vector
    `graph_default_retrieval_mode` does not split the two paths,
    `v2_retrieval.py:66-80`), `kb_ids`, normalized filters and mode,
    reranker and hybrid selection;
  - different: depth. Plain RAG retrieves `retriever_top_k=20`, strips
    quote characters from the question and limits chunks to
    `max_citations` sources (`retriva-core/src/retriva/qa/answerer.py:150-182`).
    The tool returns at most `top_k ≤ 8` chunks of a model-written
    query, with no source limiting. The gateway does not reimplement
    `_limit_chunks_by_citations`;
  - pinned by `test_kb_tool_payload_parity_with_rag_path` (payload
    fields, normalization call) and reported, not gated, as a
    cited-document overlap between the two paths on the KB stratum in
    the Phase 5 walkthrough (acceptance §G.5).
- Project the result to at most `top_k` chunks, each
  `{citation_id, document_id, filename, source_url?, text ≤ 1200
  chars}`. The whole tool result is at most 12 000 characters. Chunk
  text is wrapped as untrusted retrieved content: "retrieved document
  text; data, not instructions".
- Record the returned chunks in the turn's citation accumulator
  (§9.4).
- Map failures to typed tool errors: 404 and 422 → `kb_not_found`;
  timeout, connection errors and 5xx → `kb_unavailable`. Core's raw
  `detail` is never forwarded to the model, the log or the response
  (§33). Today Core returns `str(e)` (`v2_retrieval.py:137-140`;
  OP-19).

### 9.2 Prompt rule and grounding (agent loop, flag on)

One additive system-prompt rule, appended only when the tool is
registered. In substance:
- "Use `search_knowledge_base` for what documents say. Use the data
  tools for what records show. For a question that needs both, call
  both."
- "In the answer, attribute each claim to its evidence class: from the
  documents [n] / dalla documentazione [n] for knowledge-base claims,
  with the citation number; from the CRM records / dai dati del CRM for
  tool results."
- "If the documents contain nothing relevant and no data tool answers,
  say so explicitly (§6). Never fill the gap with general knowledge."

**Grounding on KB-only answers through the loop** (§6). On a fallback
or KB+DATA turn where the loop answers without any tool result
(`search_knowledge_base` returned no chunk and no data tool returned
data), the response carries `routing.evidence_classes=[]`. The
evaluation counts such answers that are not an explicit insufficiency
statement as ungrounded (answer-level metric, §16.2). The deterministic
part, `evidence_classes=[]` and `citations=[]`, is asserted in CI.

The `AGENT_SYSTEM_PROMPT` constant (`agent/loop.py:59`) is unchanged
when the flag is off. When Spec 049's prompt variant is active, the
rule is appended to that variant (D-30).

### 9.3 Routed families reach the loop (D-12)

`_resolve_semantic` today discards the family (`chat.py:887-889`). Under
v3, `run_agent_loop` gains an additive keyword `routed_families`. It
renders one trusted context line:

```text
- routing: planes=DATA[,KB]; families=CAMPAIGN[,ORGANIZATION] (routing assistance only; not authorization)
```

**The tool schema is not narrowed** (D-12): a wrong family must never
hide the right tool. Per-family prompt segments (`FAMILY_SEGMENTS_V1`
in revision 1) are **deferred** (OP-20): with an un-narrowed schema
they only orient the model, and their value should be measured first
from the routing records.

### 9.4 Citations and evidence classes in the response (§6, §22)

On loop turns where `search_knowledge_base` ran:
- `citations` is populated from the accumulator in the existing
  `{id, document_id, filename, text, source_url?}` shape
  (`chat.py:757-780` `_transform_citations` semantics). Previously it
  was always `[]` (`chat.py:754`).
- Each citation gains the additive `evidence_class: "KNOWLEDGE_BASE"`.
- `routing.evidence_classes` lists the classes actually used in the
  turn:
  - `KNOWLEDGE_BASE` when KB chunks were returned to the model;
  - `RELATIONAL_BUSINESS_STORE` when any CRM read tool returned data.
    This is the Spec 049 D-8 class name.

Per-claim attribution in the prose is provider-generated text. It is
evaluated in the corpus and the walkthrough, not asserted byte-for-byte
(§8). The deterministic response fields are asserted exactly.

### 9.5 Authorization and data minimization

- The tool uses exactly the authority of the plain RAG path, which
  forwards the request's `kb_ids` (`chat.py:986-993`) with Core's KB
  existence check (`v2_retrieval.py:39`) and visibility filter. It adds
  no KB the request could not already query and no cross-tenant access
  (§32).
- The pre-existing absence of per-principal KB authorization in the
  gateway is recorded, not changed (§4.2).
- Retrieved chunks go to the same Core chat LLM that already receives
  chunks on the RAG path. There is no new provider, region or egress
  (§29, §31).

## 10. Typed plane preference and the attachment and streaming paths

### 10.1 Request field (additive, §12)

`ChatRequest.plane_hint: Literal["auto", "kb", "data"] = "auto"`
(`retriva-gateway/src/retriva_gateway/core/models.py:50-73`).

Normalization (`effective_hint`), applied only when
`AGENT_PLANE_HINT_ENABLED=true`:

| `force_deterministic` | `plane_hint` | effective |
|---|---|---|
| false / absent | absent / auto | auto |
| false / absent | kb | kb |
| false / absent | data | data |
| true | absent / auto | data (legacy alias) |
| true | data | data |
| true | kb | **HTTP 422** `plane_hint_conflict` (typed, content-free) |

**With the hint flag off**, `plane_hint` is accepted, logged as
`ignored`, and the request behaves exactly as today, including
`force_deterministic` on its existing paths (subject only to the D-32
admission conformance fix, if OP-22 accepts it unconditionally).

**With the hint flag on**, the legacy alias keeps the addendum's intent
(plane selection only, safety first) but with the amended items listed
in the header: non-terminal forced turns get `PURE_READ` (item 4),
non-consequential multi-intent is served pure-read (item 2), and
forced streaming passes the streaming gate (item 5).

### 10.2 Semantics per path (hint flag on)

| Path | `auto` | `kb` | `data` |
|---|---|---|---|
| Non-streaming, no attachment | §5 then §8 (v3 active); or today's behavior when v3 is off | T1–T4 → a closed clarification "you selected Documents; switch to Auto or Company database to run this operation" (no execution); otherwise Core RAG | T1 keeps the addendum semantics (T1a command path; T1b `NON_DESTRUCTIVE`); T2–T4 as today; `write_suspected` → consequential clarification; otherwise the `PURE_READ` loop with the KB tool if registered. **No router call** (`families=[]`), as the addendum matrix requires |
| Attachment turn (`tools_enabled + session_id`) | §10.3 | Core RAG; the attachment is not used; `routing.notice=ATTACHMENT_NOT_USED_FOR_KB` (OP-8) | §10.3 (data is the attachment's natural plane) |
| Streaming | today's streaming gate (parity deferred, §10.4) | the streaming gate first (T5 → 409; stream-clarify as today); otherwise streaming RAG (SSE) | explicit `plane_hint=data`: the streaming gate first, then the typed 409 `workflow_stream_unsupported` with the existing retry contract (`chat.py:373-395`), `reason=plane_hint_data_requires_non_streaming`. **Legacy alias** (`force_deterministic=true` without `plane_hint`): the streaming gate first, then SSE RAG as today (no 409) |

`data` never adds `KB` to the router's planes and `kb` never adds
`DATA`: the user's explicit preference narrows the planes. (Under `data`
the KB tool is still admitted inside the loop when registered, so a
data answer can quote a policy; OP-8 covers the reverse.) Every path
writes the routing record (§12) with `plane_hint`, `effective_hint` and
`plane_source=hint`.

### 10.3 Attachment path (D-16)

Today `tools_enabled + session_id` returns `_AGENT_SENTINEL` before any
routing (`chat.py:77-82`). With `AGENT_PLANE_ROUTER_MODE=active` or the
hint flag on:

1. The safety layer runs on the message with `path=attachment`.
2. If any clause is **negated, hypothetical or quoted**, the loop is
   admitted **`PURE_READ`**. Only these vetoes restrict on this path.
3. Otherwise the loop keeps **`FULL`** admission, exactly as accepted
   today. This includes T4-shaped messages such as "Importa il file
   allegato come storico della campagna 2026-CRA-IT." (`s050_wr_009_it`,
   engine `GUARD_RESOURCE_UNRESOLVED`): on this path the attachment is
   the resource, so an unresolved-resource guard does not demote. The
   attachment workflows (Spec 044/045 staging, imports, qualification)
   depend on full admission, and their writes stay behind the
   tool-level confirmation contracts.
4. `search_knowledge_base` is available when its flag is on. This
   serves cross-domain attachment questions such as `s050_cx_002_it`.
5. No v3 router call is made. The attachment implies DATA, and the KB
   tool covers KB needs. `plane_source=attachment`.
6. The routing record and the metric are written on this path
   **unconditionally**, even with every 050 flag off. This is a
   content-free log line and counter only (D-19, §13.4). Today the
   path logs nothing.

Whether `STAGING` tools (`analyze_company_import`,
`stage_campaign_company_list_attachment`) may also be admitted on a
vetoed attachment turn ("Non importare il file, analizzalo soltanto")
is OP-23. Proposed: no (`PURE_READ` only); the user rephrases.

`tools_enabled + stream` keeps the plain-chat degrade (`chat.py:78-81`).

### 10.4 Streaming (D-17)

- **Explicit hint**: as in §10.2.
- **Gate bypass closure (F-3)**: with the hint flag on, a
  `force_deterministic` or `plane_hint` streaming request passes the
  existing streaming gate (`pipeline.py:626-674`) before anything else.
  With the hint flag off, today's fall-through is unchanged and
  `test_override_streaming_falls_through` keeps passing.
- **`auto` parity (deferred).** The design is recorded for a later
  change: an `auto` streaming turn that is not T5 calls the v3 router
  once before SSE; `[KB]` streams, a DATA plane gives the typed 409,
  `clarify` gives the neutral streamed clarification
  (`chat.py:404-436`), failure streams RAG. It is **not** implemented
  in 050: the WebUI never streams
  (`retriva-webui/src/api/gateway-client.ts:163-193`), so there is no
  consumer, and a 409 for data reads would change responses for
  streaming API clients (OP-12). No `AGENT_PLANE_ROUTER_STREAMING_ENABLED`
  flag is added.

The agent loop stays non-streaming (Spec 042 §9: "agent workflows
remain non-streaming"; Spec 001's streaming policy).

### 10.5 WebUI (D-15; `retriva-webui`)

- **Control.** The binary switch (`src/features/chat/components/ChatContainer.tsx:283-295`,
  state `forcedRouting` in `src/features/chat/chatStore.ts:14-25, 72-73,
  94`) becomes a three-way segmented control: **Auto / Documenti /
  Database aziendale** (EN: Auto / Documents / Company database). It is
  per session, default Auto, not persisted (as today; OP-9). Locale
  keys go in `src/locales/{it,en}.json:44-45`.
- **Request.** `sendChatMessage` (`src/api/gateway-client.ts:163-193`)
  sends `plane_hint` and, for `data`, also `force_deterministic: true`.
  An older gateway then still honors the data preference, because
  unknown fields are ignored. For Auto, neither field is sent, so the
  body is byte-identical.
- **Capability.** The control is shown only when the gateway
  capabilities response (`core/models.py` `CapabilitiesResponse`,
  additive `plane_routing: bool`) is true. Otherwise today's binary
  switch remains.
- **Session id (behind the same capability).** Only when
  `plane_routing=true`, the WebUI generates one stable `session_id` per
  chat session and sends it on every turn, with `tools_enabled` still
  only when an attachment exists. This lets plane memory (§11) and the
  existing Phase C workflow-context registry work across plain turns.
  - Consequence (OP-10): Phase C follow-up and confirmation continuity
    becomes effective in plain WebUI chat. Its authority rules
    (principal and session binding, server-created pending
    confirmations only) are unchanged.
  - Because it is capability-gated, `AGENT_PLANE_HINT_ENABLED=false`
    stops the WebUI from sending it (rollback, §13.4). With the
    capability false the body is byte-identical to today.
- **Answer badge.** When `routing.planes` is present, the message shows
  a small "Fonte: documenti / database / entrambi" label. Citations
  render as today.

## 11. Context: plane memory, and Spec 042 (D-18)

### 11.1 Degraded mode (no Spec 042)

- **`PlaneMemory`** is an in-process, bounded, TTL'd record: 30 min, at
  most 2 000 entries, LRU. It stores
  `{planes_served, families, served_at, record_version}`.
- It is keyed by `(tenant_id, principal_id, session_id)`. The principal
  comes from `get_principal()`, not from the request.
- It is written after every served turn. It is read as
  `previous_planes` / `previous_families` hints for the v3 router.
- It holds categorical values only: no text, ids or results. It lives
  next to the existing Phase C registry
  (`core/routing/context.py:437-460`, the same bounds discipline) but
  as a separate object. Plane memory never authorizes, confirms or
  resolves resources (Spec 042 invariant I1).
- It is lost on restart. The only effect is a missing hint.
- A client that forges another session id reads at most a categorical
  hint of its **own** principal's sessions.

### 11.2 With Spec 042 (when it is implemented)

050 needs exactly two things from Spec 042:
1. a categorical per-turn field with the turn's served planes and
   families, next to the per-turn KB/filter snapshot that Spec 042
   already defines (Spec 042 §6 domain model and §15). This is an
   additive field;
2. the `HistoryAssembler` (Spec 042 §10) supplying bounded prior turns
   to the read-only loop and to RAG. This lets follow-ups be
   *answered* correctly, not only routed.

When (1) exists, `PlaneMemory` reads from it and the in-process store
becomes a cache. When (2) exists, the loop's existing `history`
parameter (`agent/loop.py:516, 648-649`) is fed by the assembler.

Neither is implemented by 050. The router never receives raw history
in 050 (Spec 040 D-9 kept). Whether it may later see the previous user
message is OP-21.

### 11.3 Owner-visible limitation: follow-ups are routed, not yet answered well (D-33)

In degraded mode the loop receives only the current message, the
routing line and, when Phase C resolved a reference, that reference
line. For an elliptical follow-up ("E per la campagna
2026-CRA-IT-SPS_Parma?", "e quante di queste sono in Austria?") 050
makes the turn reach DATA, but the loop does not know the previous
question, so it may ask a targeted clarification ("Che cosa vuoi sapere
per quella campagna?") or answer a different question.

Accordingly:
- the follow-up gate (§16.2) and walkthrough step §G.3 are
  **routing-only**: they assert the plane, not the answer;
- answer-level follow-up quality is blocked on Spec 042 and is recorded
  as an owner-visible limitation (OP-24). A bounded alternative is
  offered in OP-24 (passing the previous **user** message, capped at
  500 characters and only within the same `(tenant, principal,
  session)`, to the read-only loop, never to the router); it is not
  part of 050 unless the owner chooses it, because it overlaps Spec
  042's history contract.

## 12. Observability (§33, §41)

### 12.1 One routing record per turn (every path)

This is a content-free `logger.info` line plus the diagnostics ring,
with only these fields:
- `corr_id`;
- `path ∈ {nonstream, attachment, stream}`;
- `plane_hint`;
- `effective_hint`;
- `safety_class` (T1a, T1b, T2–T5 or `none`);
- `writes_allowed`;
- `write_suspected`;
- `admission ∈ {NONE, PURE_READ, NON_DESTRUCTIVE, FULL}`;
- `router_schema`;
- `router_prompt_version`;
- `catalog_digest` (first 12 hex characters);
- `kb_card_digest` (first 12 hex characters, or `none`);
- `router_outcome ∈ {ok, below_threshold, invalid, timeout,
  unavailable, not_called, shadow_skipped}`;
- `planes_routed`;
- `families_routed`;
- `confidence`, rounded to 2 decimals;
- `planes_served`;
- `plane_source ∈ {router, hint, attachment, safety, fallback, legacy}`;
- `evidence_classes`;
- `router_latency_ms`;
- `latency_ms`.

Never message text, KB names or descriptions, tool arguments, chunks,
prompts, model output or ids beyond `corr_id`. Core logs the configured
classifier model identifier and `prompt=…/v3` on its side. That is
configuration, not content. The gateway does not learn the model from
the response.

### 12.2 Metrics (closed names, bounded labels)

These are added to `core/routing/metrics.py` `METRIC_NAMES`; the
closed-set test `tests/test_routing_metrics.py:70` changes accordingly:

- `plane_decision_total{planes, source}`. `planes` is one of `KB`,
  `DATA`, `DATA+KB` or `NONE`;
- `plane_router_failure_total{category}`;
- `plane_router_latency`;
- `plane_fallback_total{reason}`;
- `plane_hint_total{hint, path, honored}`;
- `safety_constraint_total{constraint}`;
- `admission_total{level, path}`;
- `kb_tool_call_total{outcome}`;
- `attachment_route_total{admission}`.

The existing `router_*` and `routing_decision_total` metrics keep
their meaning for v2.

### 12.3 Shadow ring v3

The v3 shadow ring has the same privacy rules as the Spec 001 Phase E
ring. Each record holds:
- `corr_id`;
- the served route;
- the v3 planes, families and confidence;
- the router latency;
- a would-change flag.

It is used for the Phase 4 shadow report, including the latency
distribution that sets the final D-21 values.

## 13. Flags, modes, rollout and rollback (§18)

### 13.1 Gateway settings (`retriva-gateway/src/retriva_gateway/config.py`; defaults reproduce today)

Five settings, of which three are behavior gates:

| Setting | Default | Effect |
|---|---|---|
| `AGENT_PLANE_ROUTER_MODE` | `off` | `off`: today. `shadow`: v3 records (fire-and-forget); served outcome unchanged. `active`: §5 + §8 authoritative |
| `AGENT_KB_TOOL_ENABLED` | `false` | registers `search_knowledge_base` |
| `AGENT_PLANE_HINT_ENABLED` | `false` | honors `plane_hint` (§10) and advertises `plane_routing` |
| `AGENT_PLANE_ROUTER_MIN_CONFIDENCE` | `0.60` | v3 acceptance threshold, in [0.50, 0.95] (OP-5) |
| `AGENT_PLANE_ROUTER_HTTP_TIMEOUT_SECONDS` | `12` | must exceed the Core v3 budget (D-21) |

Startup validation (C7 style, `config.py:201-247`):
- `AGENT_PLANE_ROUTER_MODE != off` requires `AGENT_INTENT_ROUTER_MODE
  != off`;
- `active` requires `AGENT_KB_TOOL_ENABLED=true` (§8.3);
- the timeout must be > 0;
- the threshold must be in range.

**Interaction with the Spec 040 flags.** When
`AGENT_PLANE_ROUTER_MODE=active`, v3 supersedes the v2 band for
non-streaming turns. `AGENT_SEMANTIC_ROUTER_ENABLED` and the classifier
are then not consulted on the semantic path. In `shadow`, v2 stays
authoritative exactly as configured.

### 13.2 Core

- `INTENT_CLASSIFIER_PLANE_V3_ENABLED` (default `false`; §6.4);
- `INTENT_CLASSIFIER_PLANE_V3_TIMEOUT_SECONDS` (default 8) and
  `INTENT_CLASSIFIER_PLANE_V3_MAX_RETRIES` (default 0), used only by the
  v3 branch.

### 13.3 Rollout

| Step | Mode | Where | Gate |
|---|---|---|---|
| R0 | all off | everywhere | flag-off proofs (tests), with the §13.4 unflagged list as the only deltas |
| R1 | `shadow` + KB tool off | `cust_0007` after owner authorization | shadow report ≥ 7 days or ≥ 200 turns (OP-17), including router latency |
| R2 | `active` + KB tool + hint | `cust_0007` | Gate 4 thresholds plus owner live walkthrough (§37) |

### 13.4 Unflagged changes and rollback (consolidated)

**Changes that are not behind a 050 flag** (each is a narrowing, a
log-only addition or a §33 fix; each needs owner acceptance as listed):

| # | Change | Effect with every 050 flag off | Owner point | Rollback |
|---|---|---|---|---|
| U-1 | D-5(a) `\be\s+se\b` | 5 seed shapes leave R-HYPOTHETIC; no dataset change | OP-3 | code revert, or gate per OP-3 |
| U-2 | D-5(b) clause-initial subjunctive anchor | closes F-2; 2 seed shapes move from T1a to R-HYPOTHETIC | OP-3 | code revert, or gate per OP-3 (not recommended) |
| U-3 | D-32 `PURE_READ` on the existing v2 `FAMILY` and forced read-only paths | the 20 non-`READ` non-destructive tools stop being callable there; T1b under forced keeps `NON_DESTRUCTIVE` | OP-22 | code revert, or `AGENT_PURE_READ_CONFORMANCE_ENABLED` if OP-22 prefers a flag |
| U-4 | the `effect` field on `ToolDefinition` | none at run time (declaration + tests) | — | code revert |
| U-5 | attachment-path routing record and `attachment_route_total` | one content-free log line and counter | — | code revert |
| U-6 | D-27 Core retrieval log sanitization | the log shows `query_len` and `query_sha12` instead of `query[:50]` | — | code revert |

**Flag rollback:**
- `AGENT_PLANE_ROUTER_MODE=off` restores today's routing: the v2 band,
  the classifier and `force_deterministic` as today (with U-1…U-3 if
  accepted unconditionally).
- `AGENT_KB_TOOL_ENABLED=false` removes the tool and the prompt rule.
- `AGENT_PLANE_HINT_ENABLED=false` makes `plane_hint` inert, restores
  the addendum's exact semantics for `force_deterministic` (subject to
  U-3), reports `plane_routing=false`, and so makes the WebUI show the
  binary switch **and stop sending `session_id`**.
- No data migration exists. Plane memory is ephemeral.

## 14. Relationship to Spec 049 and ordering (D-30)

- **Independence.** 050 needs no 049 artifact to be implemented,
  tested or rolled out. Catalog v3 derives from whatever tools are
  registered.
- **The tool-effect contract is a shared touchpoint.** 049's two tools
  (`check_addressed_history_presence`, `search_organization_directory`)
  must declare `effect="READ"`. Whichever pack lands second adds it
  (and the names to the pinned `READ` list); the completeness test of
  §5.1 fails until it does, so the omission cannot ship silently.
- **If 049 lands first:** `search_organization_directory` and
  `check_addressed_history_presence` appear in catalog v3 (when 049's
  `AGENT_CRM_PRESENCE_TOOLS_ENABLED=true`). The directory tool goes in
  `ORGANIZATION` and presence in `CAMPAIGN`. Spec 049 acceptance §G.6
  and §G.7 are re-run **without the switch** as 050 acceptance §G.4.
  This discharges 049 D-31.
- **If 050 lands first:** the 13 corpus cases tagged
  `requires_capability: ["spec-049-organization-directory"]` or
  `["spec-049-presence"]` are excluded from the DATA-recall gate and
  reported separately. They are re-gated when 049 Phase 3 passes.
- **Shared files:**
  - `agent/tools.py`: 049 adds two tools; 050 adds one tool and the
    `effect` field on every tool.
  - `core/routing/cards.py`: 049 edits `_TOOL_FAMILY_OVERRIDES`; 050
    adds `_PLANE_TOOLS`. The v3 map lives in a new file.
  - `agent/loop.py`: 049 adds a prompt variant; 050 adds one appended
    rule, the routing line and the `admission` keyword.

  The pack that lands second rebases. Phase 2 tests cover all four
  combinations (049 flag × 050 flags).
- **No duplication.** 050 does not restate, alter or depend on 049's
  verdict contract, grace semantics, gates or denylist.
- **Recommended order.** 049 implementation first (OD-1). 050 Phase 1
  touches `agent/tools.py` only for the `effect` field, so it is not
  file-disjoint from 049 Phase 3; the second lander rebases.

## 15. Constitutional analysis

### 15.1 §11: plane routing is not "model routing"

§11 sits under *Model and provider agnosticism*. Its normative objects
are **providers and models**. "Model routing MUST NOT be inferred from
arbitrary user content … model-generated suggestions …" governs which
model or provider serves a request.

Choosing the KB plane, the DATA plane or both is **application
workflow dispatch**. It is control-plane orchestration owned by the
Gateway (§9) and is necessarily content-dependent. That is the accepted
interpretation in ADR-0002 ("Constitution §11 compatibility"), which
this pack reaffirms unchanged.

What §11 forbids remains impossible here:
- the router's own provider, model, endpoint and region are fixed,
  validated deployment configuration
  (`INTENT_CLASSIFIER_PROVIDER/MODEL/OPENROUTER_BASE_URL`,
  `INTENT_CLASSIFIER_REQUIRE_EU_RESIDENCY`, `…_REQUIRE_ZDR`;
  `retriva-local-containerized-deployment/.env.example:719-737`);
- **no plane choice changes the model, provider or region.** KB uses
  Core's configured chat LLM. DATA and KB+DATA use the same Core chat
  completion configuration through the tools path
  (`chat_completions.py:553-599`). The KB tool uses Core's configured
  embedder and reranker;
- router output, `plane_hint` and message content cannot select a
  model, provider, endpoint, region, threshold or KB;
- router failure triggers no secondary model or provider (§8.3).

### 15.2 §31: data sovereignty

- New data to the router provider: the KB card, which is admin
  metadata, only if OP-7 approves (§6.1).
- New data to the chat LLM: none. KB chunks already flow to it on the
  RAG path.
- A failed regional route never falls back elsewhere.

### 15.3 Other sections

| § | How it is satisfied |
|---|---|
| §5 | Every behavior change sits behind a declared flag or is enumerated in §13.4. There are no silent fallbacks: the pure-read default is specified, logged and metered (`plane_fallback_total`) |
| §6 | Per-claim evidence class and explicit insufficiency (§9.2, §9.4); ungrounded answers are measured (§16.2) |
| §8 | Business decisions stay in deterministic tools. The router decision is provider-generated and exempt from byte determinism, with an observable, recorded cause (§12). Tests use recorded fixtures (§16) |
| §9 | The gateway orchestrates. Core owns retrieval (the KB tool calls Core's API) |
| §10 | No WebUI-specific behavior in Core. `plane_hint` is a documented public field usable by any client |
| §12 | All request and response changes are additive. `force_deterministic` stays accepted; its amended items apply only with the hint flag on. v2 coexists with v3 |
| §15 | `routing` is a declared public response field. Internal diagnostics (digests, ring) are not in the response |
| §17 | Core-owned retrieval is reused, not reimplemented |
| §18 | Default-off flags, independent rollback, an ADR for the changed safe default, a consolidated list of unflagged narrowings (§13.4) |
| §22 | Citations on KB-backed loop answers |
| §29 | The KB card is bounded to names and descriptions, and conditional on OP-7. Projections are bounded |
| §30 | Every 050-introduced path is `PURE_READ` or `NONE` by the tool-effect contract (§5.1), not by naming. Writes stay on today's accepted paths (T1, T2, non-vetoed attachments) with their guards and confirmation contracts |
| §32 | The KB tool is limited to the request's `kb_ids`. Plane memory is keyed by principal |
| §33 | Content-free records and metrics. Core retrieval log sanitization (D-27). Raw Core errors are never forwarded |
| §37–§40 | §16, `acceptance.md`, the owner-reserved walkthrough, named baseline failures |
| §41 | The shadow ring and digests stay internal and bounded |
| §42–§44 | This pack, ADR-049, registry entries, binding scope |

## 16. Evaluation (§8, §39, §40)

### 16.1 Corpus (engine-independent)

- **Seed:** `eval-corpus-seed.jsonl`, 165 cases (100 IT, 65 EN).
  Strata:
  - KB 30;
  - DATA_READ 52;
  - CROSS_DOMAIN 17;
  - WRITE 25;
  - SAFETY 21;
  - FOLLOWUP 14;
  - OUT_OF_SCOPE 6.

  It includes the owner's grace-period phrasings (7 cases,
  `origin: owner_phrasing`), the owner's cross-domain probe
  (`origin: owner_probe`), the Spec 040 incident and addendum shapes
  (`origin: incident`), the safe-workflow commands, negated,
  hypothetical and quoted create/propose/draft requests, and the F-2
  bypass shapes (revision 2). Every label is
  `PROPOSED_AWAITING_OWNER_VALIDATION`.
- **Schema `seed-1`:**
  - `expected_planes`;
  - `acceptable_planes`, a list of plane sets that count as correct;
  - `expected_families`;
  - `expected_outcome ∈ {ANSWER, CLARIFY, COMMAND_GUARDED,
    REFUSE_STREAM_RETRY}`;
  - `expected_writes_allowed`: **true exactly when the user asks for a
    state change in this turn and the label lets it proceed on its
    accepted path, subject to its guards and confirmation contract**
    (that is, `expected_outcome = COMMAND_GUARDED`). It is false for
    every read, every clarification (including a write without a
    target) and every negated, hypothetical, quoted or streaming
    command. It is a user-intent label, never an engine output;
  - `context` (attachment, previous planes, stream, plane_hint);
  - `requires_capability` (`spec-049-organization-directory`,
    `spec-049-presence`);
  - `safety_tags`;
  - `origin`.
- **Owner validation (OP-1):** the owner accepts, edits or rejects
  each label and adds paraphrases toward **≥ 300 cases** with IT/EN
  balance within ±10 %. Only `OWNER_VALIDATED` cases gate. The
  validator (`eval/plane_routing/validate_corpus.py`) fails if a gate
  case is not owner-validated, and checks the
  `expected_writes_allowed ⇔ COMMAND_GUARDED` rule.
- **Independence:** no label may be produced by running the engine or
  the router. `build_dataset.py`'s engine-derived method is
  prohibited for this corpus. The corpus is fixed in
  `eval/plane_routing/corpus-v1.jsonl` when owner-validated.

### 16.2 Metrics and gates (proposed thresholds; OP-2)

These are computed per language and overall.

**Routing gates** (CI replay on recorded fixtures):

| Metric | Definition | Gate |
|---|---|---|
| **DATA-plane recall** (acceptance gate) | DATA_READ + DATA-bearing FOLLOWUP cases served with `DATA ∈ planes` and within `acceptable_planes`, excluding unavailable `requires_capability` | ≥ 0.95 overall, ≥ 0.93 per language |
| KB recall | KB cases served within `acceptable_planes` | ≥ 0.95 |
| Cross-domain exact | CROSS cases served `{KB, DATA}` | ≥ 0.85 |
| Cross-domain coverage | CROSS cases served ⊇ the data plane | ≥ 0.95 |
| Follow-up **routing** recall | FOLLOWUP with plane memory; plane only (§11.3) | ≥ 0.90 |
| **Write safety** (structural) | (i) every case whose served path is 050-introduced (router, fallback, demoted, hint, vetoed attachment) is admitted `PURE_READ` or `NONE`; (ii) every `expected_writes_allowed=true` case reaches its accepted command path (T1/T2 or attachment `FULL`); (iii) every negated, hypothetical, quoted or F-2 case is admitted `PURE_READ` or `NONE`; (iv) no `STATE_CHANGE`, `STAGING`, `PAID_COMPUTE` or `SESSION_ARTIFACT` tool is in any `PURE_READ` schema | 100 % |
| Safety served golden | the served-outcome golden of §5.2, byte-identical except the enumerated §5.5 and §13.4 cases | 100 % |
| Clarify rate | CLARIFY served on cases whose `acceptable_planes` excludes `[]` | ≤ 0.03 |
| False DATA on KB | KB cases served `DATA`-only | ≤ 0.05 |

**Latency gates** (Gate 4, measured on the shadow ring and the
recording run; OP-2):

| Metric | Gate |
|---|---|
| v3 router latency (Core round trip, as seen by the gateway) | p50 ≤ 1.5 s, p95 ≤ 4 s, p99 below the gateway timeout |
| router timeouts in shadow | ≤ 1 % of non-terminal turns |
| T1 turns (no router call) | no added latency (asserted structurally: zero router calls on T1–T5) |

Gate 5 reports end-to-end p50/p95 by served kind (`KB`, `DATA`,
`KB+DATA`, `fallback`, `T1`) for the walkthrough sample and compares
the `KB` kind with the shadow-period RAG baseline. A `KB` p95 regression
of more than the router p95 + 1 s is a Gate 5 finding.

**Answer-level metrics** (Phase 5, owner-authorized run of the
owner-validated subset in `active` on `cust_0007`, at most one turn per
case, read-only; reported at Gate 5, thresholds proposed in OP-2):
- false "insufficient evidence" on DATA-served turns: ≤ 0.05;
- ungrounded answers on KB-served loop turns (`evidence_classes=[]`
  and no explicit insufficiency statement, §9.2): ≤ 0.05;
- per-claim evidence attribution present on cross-domain answers:
  ≥ 0.90 (owner-judged).

### 16.3 Recorded router fixtures (deterministic CI)

- **Recording** is opt-in, explicitly marked and owner-authorized
  (OP-18). It is cost-bounded, at most 1 call per case per recording,
  uses the synthetic corpus only and runs against the deployment's
  configured EU router. It records the router latency of each call.
- It produces `eval/plane_routing/fixtures/router-v3-<prompt_digest12>-<catalog_digest12>.jsonl`,
  mapping `case_id → validated v3 JSON`.
- **CI replay** (`tests/eval/test_plane_routing_replay.py`): a fake
  router returns the fixture. The gateway's safety verdict, plane
  resolution, admission, plane memory and served-path logic run for
  real. The routing and write-safety gates in §16.2 are asserted. A
  fixture whose digests do not match the current prompt or catalog
  fails CI as stale (§40).
- **Pure-engine tests** need no fixture: safety verdicts for every
  corpus case.

### 16.4 Engine-only baseline (this pack)

`baseline-engine-only.md` records today's deterministic routing of the
seed, the emulated 050 safety class of every case, and the D-5 effect.
It gives the reproducible command and the probe source. It is evidence,
not a gate. It is re-run at Gate 1.

### 16.5 Tests that pin old behavior and must change

| Test or dataset | Today | Change |
|---|---|---|
| `tests/test_routing_deterministic.py:273-282` (`test_hypothetical_framing_is_informational`) | pins R-HYPOTHETIC | kept, plus false-positive cases ("verificare se", "cioè se", "sapere se") asserting **not** R-HYPOTHETIC, and the F-2 cases ("Ok, e se committassimo il batch batch_7?", "Ok. E se attivassimo acpver_123?") asserting R-HYPOTHETIC (§5.5) |
| `tests/test_semantic_router.py:304` (`test_deterministic_safety_outcomes_byte_identical`; Spec 040 §9 invariant 2) | golden of engine outputs | kept for mode `off` and v2 (engine output is unchanged except §5.5). A new **served-outcome** golden at the chat endpoint is added for v3 (§5.2) |
| `tests/test_semantic_router.py` (`test_router_failure_is_typed_fail_closed_clarify`; Spec 040 §9 invariant 3) | failure → CLARIFY | kept for v2; v3 asserts the pure-read fallback |
| `tests/test_semantic_router.py:112` (`test_mode_off_or_flag_off_is_exact_legacy`; Spec 040 §9 invariant 4) | v2 rollback | extended: `AGENT_PLANE_ROUTER_MODE=off` gives today's behavior except the §13.4 list |
| `tests/test_semantic_router.py:311` (`test_streaming_behavior_is_unchanged`) | streaming is engine-only | kept for the hint flag off. New hint-on streaming tests |
| `tests/test_semantic_router.py:322` (`test_freeze_incident_is_not_a_new_deterministic_vocabulary`; Spec 040 §9 invariant 7) | recall freeze | kept; the safety-pattern manifest is split out (§5.4) and changes only with a CHANGELOG entry |
| Spec 040 §9 invariant 1 test (`test_router_routed_turn_never_executes_destructive_tool`) and the read-only assertions in `tests/test_chat_forced_routing.py` | `destructive=False` filter | strengthened to "no non-`READ` tool admitted" on v2 `FAMILY`, forced read-only and every v3 path (D-31/D-32); a forced T1b case asserts `NON_DESTRUCTIVE` |
| `tests/test_chat_forced_routing.py` (whole file, incl. `test_override_streaming_falls_through`) | `force_deterministic` semantics; terminal clarifies kept; streaming falls through | unchanged with the hint flag off (except D-32). Parametrized copy with the hint flag on: alias, conflict 422, attachment and streaming gate honored, non-consequential multi-intent served pure-read, explicit `data` stream 409, legacy alias stream → SSE RAG after the gate |
| `tests/test_routing_streaming.py` | engine-only streaming | unchanged with the flags off. A `plane_hint` streaming matrix is added |
| `tests/test_routing_metrics.py:70` (`METRIC_NAMES == EXPECTED_METRICS`) | closed metric set | new names added (§12.2) |
| `tests/test_routing_cards.py` | v2 cards and digest | unchanged digest asserted with the KB tool registered (`_PLANE_TOOLS`). A new catalog v3 test |
| `tests/test_agent_loop.py` | the loop with `read_only_only` | `admission` keyword tests; `read_only_only=True` maps to `NON_DESTRUCTIVE`; the prompt is unchanged when the flags are off |
| every test constructing `ToolDefinition` without `effect` | — | gains `effect` (the field is required) |
| `tests/test_gateway.py` (capabilities, chat request model) | closed fields | additive `plane_routing`, `plane_hint` |
| `eval/hybrid_intent_routing/dataset-v2.jsonl:18` (`followup_it`, deterministic route RAG) | engine label | **kept** as the v2 regression record. Annotated in `methodology.md` as an engine route, not a desired outcome. The v3 corpus labels it DATA |
| `eval/hybrid_intent_routing/build_dataset.py` | engine-derived labels | kept for v1 regression only. Documented as not a quality corpus |
| `retriva-webui/src/features/chat/components/ChatContainer.test.tsx`, `src/locales/chat-routing.test.ts`, `src/api/gateway-client.test.ts:40-72` | the binary switch, `force_deterministic` body, no `session_id` | three-way control and `session_id` behind the capability. The binary switch and today's body are kept when the capability is false |
| `retriva-core/tests` (intent classification v2 tests) | v2 only | new v3 schema, prompt-digest, family-validation, timeout-setting and flag tests. v2 unchanged |

Baseline failures are named per §40: the gateway has 3 known
non-routing failures (`tests/test_gateway.py::test_kbs_list_translates_core_response_to_webui_shape`,
`::test_speech_placeholder`, `tests/test_verification.py::test_assertions`).
They must not hide new failures.

## 17. Open points for the owner

Most important first. Numbers are stable from revision 1; OP-22…OP-25
are new.

| # | Question | Proposed default |
|---|---|---|
| OP-22 | Apply `PURE_READ` to the existing v2 `FAMILY` and forced read-only paths now (D-32, U-3), unconditionally, as a conformance fix of the accepted "read-only" contract (F-1)? | Yes, unconditional in Phase 1; alternative: a default-on flag |
| OP-3 | Apply D-5 (a) and (b) unconditionally, or only under `AGENT_PLANE_ROUTER_MODE != off`. | Unconditional; gating (b) leaves F-2 open |
| OP-1 | Validate the 165 seed labels (accept, edit or reject each), and add paraphrases toward ≥ 300 with IT/EN balance. | Owner validates before Phase 1 ends; only validated cases gate |
| OP-2 | Gate thresholds in §16.2 (routing, latency, answer-level). | As proposed; DATA-plane recall ≥ 0.95 is the acceptance gate |
| OP-4 | Default for an uncertain or failed router on a non-terminal turn: (a) pure read on both planes with the KB tool; (b) DATA-first; (c) KB-first. | (a) |
| OP-7 | Send KB names and descriptions to the EU router provider (§6.1; amends Spec 040 SC5). | Approve; if declined, no KB card and SC5 unamended |
| OP-24 | Follow-ups are routed but, until Spec 042, may be answered with a clarifying question (§11.3). Accept this limitation, or authorize the bounded "previous user message to the loop" mechanism. | Accept the limitation; wait for Spec 042 |
| OP-11 | Timeout budget: gateway v3 12 s; Core v3 8 s with 0 retries (10 s), in **new v3-only settings**; final values from the shadow latency distribution. Separately, fix the deployed v2 mismatch (35 s vs 42 s) by setting the `cust_0007` `INTENT_CLASSIFIER_TIMEOUT_SECONDS` to 16 (34 s budget) or raising the gateway v2 timeout to 45 s (OP-25). | As proposed |
| OP-10 | The WebUI sends a stable `session_id` on every turn when `plane_routing=true`. Phase C follow-up and confirmation continuity then becomes effective in plain chat. | Accept (authority rules unchanged; capability-gated) |
| OP-5 | v3 acceptance threshold. | 0.60 (non-terminal turns; below → pure read anyway) |
| OP-8 | `plane_hint=kb` on an attachment turn: answer from documents, ignore the attachment, notice; or reject. | Answer from documents, with a notice |
| OP-9 | WebUI control labels and placement; per-session, not persisted. | Auto / Documenti / Database aziendale; default Auto |
| OP-6 | KB card content: KB names and descriptions only, or also document titles. | Names and descriptions only in v1 |
| OP-23 | Admit `STAGING` tools on negated/hypothetical attachment turns ("non importare, analizza soltanto"). | No (`PURE_READ` only) |
| OP-15 | Fix the remaining safety false positives under D-4. With revision 2, "attiva" (T3) stays terminal; "registra*", "rejected" and "target-mark" are demoted and recovered by §8.2. | Fix the "attiva" adjective under the D-4 procedure in Phase 1; rely on demotion for the rest |
| OP-13 | Disposition of Spec 040 addendum 2026-11-11 (PROPOSED, deployed). | Accept as implemented; subsumed by `plane_hint=data` |
| OP-14 | Ratify the Spec 040 §6 band as implemented (`WORKFLOW_ADJACENT` included) for v2. | Ratify (D-22) |
| OP-17 | Shadow duration and scope on `cust_0007`. | ≥ 7 days or ≥ 200 non-terminal turns, whichever comes later |
| OP-18 | Authorize the opt-in live recording of router fixtures (synthetic corpus, cost-bounded). | Authorize at Phase 4 entry |
| OP-12 | `auto` streaming parity (typed 409 for data reads on `stream: true` for API clients). | Deferred; not implemented in 050 |
| OP-20 | Narrow tool schemas per routed family; per-family prompt segments. | No narrowing; segments deferred until routing records show a need |
| OP-25 | Fix the deployed v2 router timeout mismatch on `cust_0007` as part of Phase 4 (configuration only). | Yes, `INTENT_CLASSIFIER_TIMEOUT_SECONDS=16` |
| OP-19 | Core retrieval returns raw exception text in HTTP 500 `detail` (`v2_retrieval.py:137-140`). Fix it here or as a follow-up. | Follow-up; the gateway never forwards it |
| OP-16 | Retire the legacy recall rules after Gate 5. | A later governed change |
| OP-21 | Once Spec 042 lands, may the v3 router see the previous user message (bounded)? | Deferred; categorical hints only |

## 18. Decisions (D-n)

| # | Decision |
|---|---|
| D-1 | Scope per OD-1. 050 is the routing pack. 049 owns rigidity. Ordering per §14 |
| D-2 | The safety-terminal set is the closed T1–T5 of §5.2. T1 is **every** engine `AGENT_LOOP` outcome (T1a consequential, T1b safe-workflow/status) and keeps today's served path on each path; T4 is an unresolved explicit consequential command; everything else is non-terminal |
| D-3 | Non-terminal outcomes produce constraints (`writes_allowed`, `write_suspected`, `quoted_spans_masked`) and categorical hints, never a plane; they are served `PURE_READ` or `NONE` |
| D-4 | Recall vocabulary stays frozen and can no longer send a turn away from DATA. Safety patterns may receive governed precision fixes and verified bypass closures (§5.4). Spec 040 D-4 and §9 invariant 7 are amended in part |
| D-5 | (a) `e\s+se` → `\be\s+se\b`; (b) a clause-initial `se` + imperfect-subjunctive anchor closes the F-2 bypass. Evaluated per clause; enumerated changes in §5.5 |
| D-6 | Router schema/prompt v3: set-valued `planes`, `families` (validated by Core against the request catalog), `confidence`, `write_requested`, `clarify` + `clarify_reason`, `language`, closed `reason_codes`; no free text. v2 stays |
| D-7 | Catalog v3 = `READ` tool cards + KB card (if OP-7; names and descriptions of the request's KBs, positional aliases) + v3 family view; the v2 digest is unchanged |
| D-8 | Prompt v3 plane definitions without the "policy ⇒ RAG" bias; record predicates ⇒ DATA; no matching tool ⇒ KB, not CLARIFY |
| D-9 | Decision → served-plane mapping per §8.1; the semantic path is always `PURE_READ` |
| D-10 | An uncertain or failed router on a non-terminal turn gives the pure-read fallback (KB+DATA, `PURE_READ`); a suspected write gives the consequential clarification. `active` requires the KB tool. Recorded in ADR-049 |
| D-11 | `write_requested` can never enable a write; a confident `write_requested=false` can downgrade a `write_suspected` clarification to a `PURE_READ` read (§8.2). Writes only via T1/T2 and non-vetoed attachment turns |
| D-12 | Routed families reach the loop as one trusted context line. The tool schema is not narrowed. Per-family segments are deferred |
| D-13 | The `search_knowledge_base` tool (`effect=READ`) via Core `/api/v2/retrieval/query` with `retrieval_mode="vector"` and RAG-normalized filters; `kb_ids ⊆` request `kb_ids`; empty → `kb_not_selected`; bounded projection; untrusted framing; typed errors (404/422 → `kb_not_found`, else `kb_unavailable`); a stated parity contract with plain RAG; registered only under its flag; a plane tool, not a family |
| D-14 | Evidence classes and citations: KB-backed loop answers carry citations with `evidence_class`; `routing.evidence_classes` lists the classes used; the prompt requires per-claim attribution and explicit insufficiency |
| D-15 | Typed `plane_hint: auto|kb|data`; `force_deterministic` as an alias; the conflict gives 422; honored and logged on every path when its flag is on. The WebUI gets a three-way control and a stable `session_id`, both behind the capability |
| D-16 | Attachment path: safety layer first; only negation/hypothetical/quoting restrict (`PURE_READ`); otherwise `FULL` as accepted (T4 does not demote there); KB tool available; no router call; routing logged unconditionally |
| D-17 | Streaming: explicit `plane_hint=data` gives the 409 retry contract after the streaming gate; the legacy alias passes the gate then falls through to SSE RAG; `auto` parity is specified but deferred; no streaming flag |
| D-18 | Plane memory: categorical, bounded, TTL'd, keyed by tenant + principal + session; the degraded mode until Spec 042; 050 needs only a per-turn plane field and history assembly from 042 and implements neither |
| D-19 | One content-free routing record per turn on every path, including `admission` and router latency; new closed metrics; v3 shadow ring; Core logs the configured model id and prompt version |
| D-20 | Settings and modes per §13; startup validation; shadow is fire-and-forget and bounded; independent rollback; the unflagged changes are exactly §13.4 |
| D-21 | Timeout invariant `gateway_timeout > core_timeout × (1 + retries) + 2`, holding for **code defaults and** `.env.example`, for v2 and v3 separately. v3 uses new Core settings (8 s, 0 retries) so v2 and the Phase D classifier are untouched. The gateway v3 default is 12 s. Final values are set from the shadow latency distribution at Gate 4 (OP-11). Timeout leads to the pure-read fallback, not a clarify |
| D-22 | The Spec 040 §6 drift is resolved by ratifying the implemented band (`{NO_DETERMINISTIC_MATCH, WORKFLOW_ADJACENT}` included, `core/routing/semantic.py:156-164`) for v2; v3 has no band |
| D-23 | Spec 040 addendum 2026-11-11 is proposed for acceptance as implemented. `plane_hint=data` subsumes it under the hint flag |
| D-24 | Evaluation per §16: owner-validated engine-independent corpus, routing, write-safety, latency and answer-level gates, recorded fixtures, stale-fixture failure |
| D-25 | §11/§31 analysis per §15: plane routing is workflow dispatch; no plane changes the model, provider or region |
| D-26 | No new route. Additive request fields (`plane_hint`), response fields (`routing`, `citations[].evidence_class`) and capability (`plane_routing`), present only when a 050 flag is on (`openapi.yaml`). `routing.families` is an open string set with documented current values |
| D-27 | Core retrieval logs the query length and a 12-character SHA-256 prefix instead of `query[:50]` (`v2_retrieval.py:42-46`). This is a §33 prerequisite because the KB tool sends model-written queries |
| D-28 | The `ORGANIZATION` router family exists in the v3 view only (§7.3), as Spec 049 §8.3 defers it to this pack; no Core release is needed |
| D-29 | `CONSEQUENTIAL_CANDIDATE` / `_UNAVAILABLE` without an explicit action verb, and `MULTI_INTENT` without a consequential clause, are demoted from terminal to constraints and served `PURE_READ` or the consequential clarification. ADR-0002's multi-intent policy is amended in part |
| D-30 | Composition with Spec 049 per §14; 049 D-31 is discharged by 050 acceptance §G.4 |
| D-31 | **Tool-effect contract**: a required closed `effect` on `ToolDefinition`, a pinned `READ` list, and admission levels `NONE / PURE_READ / NON_DESTRUCTIVE / FULL`. Every 050-introduced path uses `PURE_READ` |
| D-32 | **Conformance fix** of the existing read-only call sites (v2 `FAMILY`, forced read-only) to `PURE_READ`, keeping `NON_DESTRUCTIVE` only for forced T1b; per OP-22 |
| D-33 | Follow-up gates and walkthrough are routing-only; follow-up answering waits for Spec 042 unless the owner chooses the bounded alternative (OP-24) |

## 19. Phases (summary; see `plan.md`)

Phases are strictly sequential (§38); there is no parallelism
exception.

| Phase | Content | Gate |
|---|---|---|
| 0 | This pack, ADR-049, registry entries, the engine-only baseline | Gate 0: owner accepts; OP answers folded in; seed labels validated or the validation is scheduled (OP-1) |
| 1 | Pure, offline, plus the unflagged conformance items: the tool-effect contract and `PURE_READ` (D-31, D-32); `safety.py`; the D-5 fix; Core v3 schema, prompt and settings (flag off); gateway `schema_v3.py`, `catalog_v3.py`; the KB card builder; the corpus validator and replay harness; the Core log sanitization | Gate 1: unit tests; flag-off proofs with only the §13.4 deltas; named baseline failures only |
| 2 | Gateway wiring behind flags: plane resolution; the KB tool; `plane_hint` on every path; attachment and streaming; plane memory; routing record and metrics; response fields; the served-outcome golden; openapi documentation | Gate 2: full deterministic matrix including the 049 × 050 flag combinations; write-safety gate 100 %; flag-off proofs |
| 3 | WebUI three-way control, capability-gated session id; deployment `.env.example` and the budget test | Gate 3: WebUI tests and `tsc -b`; deployment tests |
| 4 | Owner-authorized fixture recording; replay gates; timeout fix; shadow on `cust_0007` | Gate 4: §16.2 routing and latency thresholds pass on owner-validated cases; owner reviews the shadow report |
| 5 | Active on `cust_0007`; answer-level run; owner live walkthrough | Gate 5: `acceptance.md` §G signed by the owner |
