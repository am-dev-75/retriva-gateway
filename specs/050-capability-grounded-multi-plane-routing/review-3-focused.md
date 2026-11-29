# Spec 050: Third (Focused) Adversarial Review

Status: **EVIDENCE**. Not normative. The resulting amendments are in
spec revision 4.

Date: 2026-11-29. Scope: three areas named after Gate 1, reviewed
independently and read-only against the accepted spec (revision 3) and
the committed Phase 1 code:

| Area | Code reviewed | Findings |
|---|---|---|
| A. `attachment_referenced` narrowing on the attachment path (§10.3, D-16) | gateway `plane_resolution.py`, `safety.py`, `schema_v3.py`, `eval/plane_routing/`; Core `semantic.py` v3 | A-1 … A-12 |
| W. T1b split and the T1b-workflow router confirmation (§5.1–§5.3, D-35, OP-29) | gateway `safety.py`, `policy.py`, `deterministic.py`, `plane_resolution.py`, `agent/tool_effects.py`, `agent/tools.py`, `agent/loop.py`, `api/v2/chat.py` | W-1 … W-10 |
| L. Core v3 contract and classification lane (§6, D-6, D-21) | Core `8c92b4d1b4f0129f03b8ae647166c4debfb03090`; gateway `schema_v3.py`, `catalog_v3.py`, `kb_card.py` | L-1 … L-13 |

Each reviewer ran the existing suites (all green) and offline scratch
probes. No repository file was changed, and no network or model call was
made. The reports could not be saved by the reviewers themselves; they
are reproduced here as delivered, condensed only in layout.

## Independent verification (main session)

The blockers and the main findings were re-run against the code before
this file was written:

| Finding | Check | Result |
|---|---|---|
| A-1 | "Mark ACME as addressed in campaign 2026-ZERO-EU." with a confident `attachment_referenced=false` | plain turn: T4, `TODAY` (clarification); attachment path: non-terminal, `WRITE_NOT_RECOGNIZED`. **Confirmed** |
| A-2 | "Non segnare come indirizzate le aziende del file allegato: dimmi solo quante sono." and "E se importassimo il file come storico della campagna 2026-CRA-IT? Poi approva l'ACP acpver_123" | both `vetoed=False`, `FULL` on router failure. **Confirmed** |
| L-1 | `openai_api/routers/intent_classification.py:405-428, 477-478` | `asyncio.to_thread` on the shared default executor; semaphore released in `finally` on `TimeoutError` while the thread runs; `cancelled` set only on `CancelledError`. **Confirmed** |
| L-2 | `providers/bedrock.py:127` | `boto3.client("bedrock-runtime", region_name=region)` with no `Config`. **Confirmed** |
| W-1 | Core `semantic.py:465` | "write_requested is true only when the user asks to create, change, approve, commit, import, mark or delete something." **Confirmed** |
| W-2 | "Mostra lo stato della campagna 2026-ZERO-EU e crea la campagna 2026-ONE" vs the reversed order | `CAMPAIGN_STATUS` → T1b-read vs `CAMPAIGN_CREATE` → T1b-workflow. **Confirmed** |
| W-3 | "Show me the enrichment job ench_5" | `ACP_EVIDENCE_ENRICHMENT_STATUS` → T1b-workflow by fallback. **Confirmed** |

## Owner decisions (2026-11-29)

The owner accepted every recommendation:

- **W-1:** both (a) a T1b-workflow turn is narrowed only when the
  confident decision is `planes=[KB]` or `clarify` with `OUT_OF_SCOPE`
  or `UNSUPPORTED_FORMAT`, never on a DATA decision; and (b) prompt v3
  redefines `write_requested` to cover every workflow operation (the
  digest is re-pinned).
- **A-2:** a T3 (multi-intent) turn in an attachment session is served
  its clarification, not `FULL`.
- **W-6:** under `plane_hint=kb`, T1b-read and T1b-workflow turns are
  served RAG (admission `NONE`); T1a and T2–T4 keep the KB-selected
  clarification.
- **W-4:** `mark_company_addressed`, `update_company_campaign_outcome`,
  `import_campaign_company_history` and `approve_campaign_audience`
  become `destructive=True` (still `STATE_CHANGE`, still reachable at
  `FULL`).

Order of work: W-2 and W-3 first (W-2 is a regression on the committed,
unflagged forced path; not deployed), then L-1/L-2, A-1/A-2/A-3, W-1,
W-4, W-6, then Gate 1 is re-run.

---

## Report A: attachment path

### Answers in brief
1. **The router cannot raise admission or bypass a veto.** On the
   attachment path the veto check (`plane_resolution.py:174`) comes
   before any use of the router's decision. With a decision, the outcome
   is either `FULL`, which is also the outcome when the router fails, or
   the plain-turn outcome, which is at most `FULL` (`:180-190`).
   `test_router_never_raises_admission` covers every SafetyClass ×
   writes_allowed × write_suspected × vetoed combination. Text inside the
   attached file never reaches the router. **But the veto itself is
   incomplete (A-2).**
2. **A false `attachment_referenced=false` is safe and recoverable, but
   misleading (A-4).** Nothing executes; the user gets
   `WRITE_NOT_RECOGNIZED` or a read-only loop with no import tool, and
   nothing mentions the file.
3. **Data minimization is fine; the definition of "referenced" for later
   turns is not (A-4, A-7).** Core's request carries only
   `attachment_present: bool`; the WebUI sends only the typed text. But
   the prompt asks the router to judge "right after an upload"
   (`semantic.py:466`) without information to decide it.
4. **The recursive call does not give the plain-turn outcome for T4
   shapes (A-1)**, mislabels `plane_source` (A-8), and `TODAY` is
   ambiguous on this path (A-5).
5. Other Phase 2 gaps: A-3, A-6, A-7, A-9, A-10.

### Findings

**A-1 — MAJOR — Non-referencing T4-shaped turns are not served like plain turns.**
`safety.py:135-140`, `plane_resolution.py:180-188`; acceptance §5; spec
§10.3 step 4. `safety_verdict(path="attachment")` turns T4 into
`NON_TERMINAL` with `writes_allowed=True` and
`ambiguity_class=T4_ON_ATTACHMENT`; the narrowing branch recurses with
that verdict, so the non-terminal rules run instead of the T4
clarification. With a confident `attachment_referenced=false`, "Mark
ACME as addressed in campaign 2026-ZERO-EU.", "Attiva l'ACP" and
"Importa il file allegato come storico…" are `TODAY/NONE` on a plain
turn but `LOOP/READ_ARTIFACT`, `WRITE_NOT_RECOGNIZED`, `RAG` or
`CLARIFY_TEMPLATE` on the attachment path; `s050_wr_032_en` is served
`WRITE_NOT_RECOGNIZED`. Not a safety raise (at most `READ_ARTIFACT`),
but task 2.7's test will fail and the record reports
`writes_allowed=true`. *Fix:* recurse with the plain-turn verdict; test
that every non-referencing attachment turn resolves exactly like the
same plain turn.

**A-2 — MAJOR — The attachment-path veto misses negated and hypothetical clauses, and those turns get `FULL`.**
`safety.py:132-140` (T3 and T4-on-attachment return before `vetoed` is
computed at `:143`); `deterministic.py:839-842` (`_NEGATION_RE` needs an
engine operation verb within 40 characters); `_rule_hypothetical` gives
way to multi-intent. Verified: "E se importassimo il file come storico
della campagna 2026-CRA-IT? Poi approva l'ACP acpver_123" is T3,
`vetoed=False`, `FULL`. "Non segnare come indirizzate le aziende del
file allegato: dimmi solo quante sono." is `vetoed=False` ("segnare" has
no engine operation, D-31), `FULL` with `mark_company_addressed`
admitted. Acceptance §5's "Non so se queste aziende siano già state
contattate…" is not vetoed (verb outside the window). Not a regression,
but it breaks §10.3 and gate (iii). *Fix:* clause-level
negated/hypothetical/quoted flags from the engine; veto negations of the
D-31 write verbs on this path; serve T3 as its clarification here; add
vetoed attachment-session corpus cases.

**A-3 — MAJOR — Gate (iii) in `replay.py` checks the code's own veto flag, not the corpus labels.**
`replay.py:117-118`. Circular, so a missed veto can never fail it.
`s050_sf_018_it` (tag `negation`), `s050_dr_055_it` and `s050_dr_056_it`
(tag `hypothetical`) are not vetoed and served `READ_ARTIFACT`; the
replay reports zero violations. *Fix:* select (iii) cases by
`safety_tags`; report tag/verdict mismatches; add attachment-session
copies.

**A-4 — MAJOR — False negatives on pointing words and follow-ups.**
`semantic.py:466`, spec §6.1/§6.3, `plane_resolution.py:180`,
`clarifications.py:114-125`. The router has no history, so "importa
questi", "Importa queste aziende", "E quante di loro sono in Germania?",
"Committa l'import", "Approva l'import" cannot be judged. The user sees
`WRITE_NOT_RECOGNIZED` ("use the CRM Assistant", while already in it) or
a read loop that cannot import. *Fix:* define "referenced" to include
session artifacts derived from the file and pointing plurals; a
content-free `previous_attachment_referenced` hint; an attachment-aware
clarification when `write_requested=true` and
`attachment_referenced=false`; corpus cases.

**A-5 — MINOR — `TODAY` is ambiguous on the attachment path.**
`plane_resolution.py:183-188`, `replay.py:93-96`. A narrowed T3 returns
`TODAY/NONE`, a narrowed T1b-workflow `TODAY/FULL`; on the attachment
branch "today" is the full loop. *Fix:* explicit kinds, or a wiring test.

**A-6 — MINOR — The spec contradicts itself on non-terminal turns with `writes_allowed=false`.**
§5.3 vs §10.3; docstring `plane_resolution.py:11` vs `:189`; the
invariant test checks only `path == "auto"`. Write-suspected turns get
`FULL` on the attachment path. *Fix:* amend §5.3/D-29 to name the
exception or serve them the consequential clarification; fix docstring
and test.

**A-7 — MINOR — Server-side confirmations (T2) on the attachment path depend on unstated wiring.**
`safety.py:122-123`; `pipeline.py:122-140`. Without the routing context,
"Sì, procedi" after a pending confirmation is non-terminal and may be
narrowed. *Fix:* state that the attachment branch runs the pipeline with
the routing context, or skips the router with a pending confirmation;
wiring test.

**A-8 — MINOR — Narrowed outcomes always say `plane_source="router"`.**
`plane_resolution.py:185-188`. *Fix:* keep the plain turn's source;
record narrowing through `attachment_referenced` (§12.1).

**A-9 — MINOR — `plane_hint=kb` on an attachment turn has no implementation path.**
`ATTACHMENT_NOT_USED_FOR_KB` appears nowhere in `src/`. *Fix:* an
attachment flag on `resolve_planes` that sets the notice, plus a test.

**A-10 — MINOR — The seed verdict snapshot does not pin `vetoed`.**
`tests/test_routing_safety.py:176-181`. *Fix:* add it.

**A-11 — NIT — T1b-read turns that reference the file get `FULL`.**
*Fix:* serve T1b-read at `READ_ARTIFACT` with no router call.

**A-12 — NIT — One spurious `attachment_referenced=true` voids the whole decision on plain turns.**
`schema_v3.py:101-103`. Acceptable; monitor in shadow.

### Verdict A
Router output cannot raise admission above today's `FULL` or override
the veto, and data minimization is sound. Not ready for Phase 2 wiring
as committed: A-1 (T4 shapes), A-2/A-3 (the veto and its circular gate)
and A-4/A-7 (the router cannot decide "referenced"). None is a regression
against today's always-`FULL` behaviour.

---

## Report W: T1b split and T1b-workflow confirmation

### Findings

**W-1 — BLOCKER — A truthful `write_requested=false` turns most workflow commands into silent reads.**
`plane_resolution.py:204-209`; Core `semantic.py:465`; §5.2, D-35, §6.2.
The prompt's definition covers only create/change/approve/commit/
import/mark/delete. 12 of the 14 T1b-workflow intents are carried out by
staging, paid-compute or propose/submit/review tools: ACP_COHORT_PROPOSAL,
ACP_COHORT_REVIEW, ACP_GENERATION, ACP_REVIEW, QUALIFICATION_REQUEST,
QUALIFICATION_REVIEW, COMPANY_IMPORT_ANALYSIS, CAMPAIGN_AUDIENCE_ANALYSIS,
CAMPAIGN_SETTINGS_SUBMIT, CAMPAIGN_SETTINGS_REVIEW,
CAMPAIGN_EXCLUSION_PROPOSAL, CAMPAIGN_EXCLUSION_REVIEW. Under v3
`active`, "Qualifica le aziende della campagna 2026-CRA-IT."
(`s050_wr_024_it`), "Proponi una coorte ACP…" (`s050_wr_021_it`) or
"Analizza l'audience…" are served READ_ARTIFACT or RAG, the tool is not
admitted, and `notice` is `None`. Acceptance A.3 uses a fixed fake
router, so no planned test sees this before the Phase 4 replay. *Fix:*
(a) narrow only on `planes==[KB]` or `clarify` with
`OUT_OF_SCOPE`/`UNSUPPORTED_FORMAT`, never on DATA; or (b) redefine
`write_requested` to "asks to run any workflow operation" and re-pin;
either way a closed notice and recorded-fixture cases for all 14 intents.

**W-2 — MAJOR — In a read-then-command message the read wins and the command is lost (already live on the forced path).**
`safety.py:127-128`; `DeterministicResult` (`deterministic.py:936-957`);
`chat.py:236-250`. MULTI_INTENT fires only with a consequential clause.

| Message | Class | Admission | Tool lost |
|---|---|---|---|
| "Mostra lo stato della campagna 2026-ZERO-EU e crea la campagna 2026-ONE" | T1b-read | READ_ARTIFACT | `create_campaign` |
| Same, command first | T1b-workflow | FULL / NON_DESTRUCTIVE | none |
| "Show the qualification status and qualify the attached companies" | T1b-read | READ_ARTIFACT | `qualify_candidates` |
| "Show the ACP versions and generate a new ACP" | T1b-read | READ_ARTIFACT | `generate_acp` |
| "Show the active ACP and propose a cohort" | T1b-read | READ_ARTIFACT | `propose_acp_cohort` |
| "List the exclusions and propose an exclusion for competitor ACME…" | T1b-read | READ_ARTIFACT | `propose_campaign_exclusion` |
| "Show the grace policy and draft a new grace policy with 90 days" | T1b-read | READ_ARTIFACT | `create_grace_policy_draft` |
| "Check the eligibility of ACME and create campaign 2026-Y…" | T1b-read | READ_ARTIFACT | `create_campaign` |

Before Phase 1 all were FULL under `auto`, or NON_DESTRUCTIVE when forced;
the D-32 forced change is unflagged. *Fix:* a detection-only
`workflow_intents` field on `DeterministicResult`; T1b-read only when
all are in `T1B_READ_INTENTS`; fixtures in both test files.

**W-3 — MAJOR — Three engine intents fall outside the partition and silently become T1b-workflow; one is a pure status read.**
`pipeline.py:225-228`; `safety.py:129-131`; `tests/test_routing_safety.py:26-30`.
ACP_EVIDENCE_ENRICHMENT_STATUS, COMPANY_IMPORT_REVIEW and
CAMPAIGN_AUDIENCE_REVIEW route to AGENT_LOOP and are in neither set.
"Show me the enrichment job ench_5" gets NON_DESTRUCTIVE when forced.
*Fix:* ACP_EVIDENCE_ENRICHMENT_STATUS into T1b-read; the two REVIEW
intents explicitly into T1b-workflow; a test over every non-consequential
AGENT_LOOP intent; keep the fallback as defense in depth with a test that
fails if reached.

**W-4 — MINOR — NON_DESTRUCTIVE on the forced/`data` path gives T1b-workflow false positives four consequential-intent write tools.**
`tool_effects.py:89-90`; `mark_company_addressed`,
`update_company_campaign_outcome`, `import_campaign_company_history`,
`approve_campaign_audience` (all `destructive=False`; executors do not
check `ctx.user_message`). NON_DESTRUCTIVE admits 52 of 75 tools (32
READ, 1 SESSION_ARTIFACT, 3 STAGING, 2 PAID_COMPUTE, 14 STATE_CHANGE),
matching §5.1; `destructive`/`effect` are consistent for all 75. Exposed
to `s050_oos_006_it`, `s050_kb_029_en`, `s050_cx_004_it`,
`s050_cx_005_en` with "Database aziendale". *Fix:* mark the four
`destructive=True`, or record the residual in OP-22.

**W-5 — MINOR — Two implementations of the `data`-path T1b mapping.**
`chat.py:236-250` and `plane_resolution.py:156-171`. *Fix:* delegate in
2.3/2.9, with an equivalence property test over the seed.

**W-6 — MINOR — The `kb` hint refuses doc questions that happen to be T1b false positives.**
`plane_resolution.py:152-153`; §10.2. Conflicts with acceptance §G.7.
*Fix (owner):* serve RAG for T1b under `kb`; keep the clarification for
T1a and T2–T4.

**W-7 — MINOR — Narrowing is best-effort, gate (v) depends on router confidence, and a `clarify` edge case is uncovered.**
Low confidence, timeouts or a saturated lane keep FULL and can be
provoked. `clarify=true` with `WRITE_WITHOUT_TARGET` and
`write_requested=false` is accepted. The four T1b-workflow false
positives labeled `expected_writes_allowed=false` are not in
`write_exceptions.json`. *Fix:* put them in the 2.15 fixture; state that
the narrowing is a UX filter, not a write-safety control; reject the
`WRITE_WITHOUT_TARGET` combination or have the T1b branch ignore
`clarify`.

**W-8 — MINOR — Two Phase 1 verifications were not delivered.**
(a) §7.4's served-path check that `get_campaign_history_batch` and
`list_campaign_history_rows` answer an ERP `ibth_` batch; (b)
`test_write_reachability_table` does not give "which T1/T2 route admits
it" for OP-22. *Fix:* add the check or tag
`gap-company-import-batch-read`; extend the table to intent → tool.

**W-9 — MINOR — `safety_verdict` trusts `decision.intent` when there is no engine result.**
`safety.py:111`; Phase D routes carry a classifier intent with no
`engine_result`. *Fix:* T1a/T1b require `engine_result is not None`;
otherwise NON_TERMINAL; test.

**W-10 — NIT — Admission plumbing does not fail closed.**
`loop.py:536-546` lets an explicit `admission` override
`read_only_only=True`; `Resolution(TODAY)` carries `NONE` for some
classes and `FULL` for T1b-workflow. *Fix:* take the narrower level;
make TODAY's admission uniform or documented.

### Verdict W
The effect contract, the admission filter (pre-loop, dispatch,
`_execute_tool`), the 12/14 partition and the pure tables are sound and
never raise admission. Not ready for task 2.3: W-1 needs a spec and
prompt decision; W-2 and W-3 need small amendments, a detection-only
engine field and partition tests (W-2 is live on the unflagged forced
path). With W-1 to W-3 fixed and W-5/W-9 folded into 2.3 and 2.9, Phase 2
can proceed.

---

## Report L: Core v3 contract and lane

### Findings

**L-1 — BLOCKER — v3 work is not isolated at the thread level; v3 timeouts can starve v2 and Phase D.**
`intent_classification.py:405-407` (`asyncio.to_thread`), `:422-425`,
`:477-478`. All lanes share the default executor (16 workers on the test
host). On timeout the endpoint returns `TIMEOUT`, `finally` releases the
v3 semaphore, the thread keeps running, and `cancelled` is not set.
Reproduced (fake classifier sleeping 30 s on v3; v3 timeout 0.5 s; v2
timeout 1 s, 1 retry): after 20 v3 timeouts, within the bucket and never
more than 4 admitted at once, a v2 call returned **504 `timeout` after
4.0 s**; it returned 200 just before. *Fix:* a dedicated
`ThreadPoolExecutor(max_workers=v3_max_concurrent)` (ideally per lane);
release the lane semaphore when the thread ends; set `cancelled` on
`TimeoutError`; a thread-level isolation test.

**L-2 — MAJOR — Bedrock ignores the v3 timeout and retry count.**
`bedrock.py:127` (no `botocore.config.Config`), `:157`, `:167`. botocore
defaults: `read_timeout=60`, `connect_timeout=60`, legacy retries up to 5
attempts. v2 has the same gap. *Fix:* `Config(read_timeout,
connect_timeout, retries={"mode":"standard","max_attempts":1})` on a
per-lane client; amend §6.4's "same HTTP client".

**L-3 — MINOR — No startup validation of the v3 settings.**
`config.py:224-228`; `base.py:403-424`. Retries 10 gives 11 attempts;
timeout ≤ 0 is invalid; concurrency/rate ≤ 0 silently become 1. *Fix:*
same bounds as v2 when the flag is on.

**L-4 — MINOR — Flag off: a v3 body without the lane header gets `INVALID_REQUEST`, not `UNSUPPORTED_PROMPT_VERSION`.**
Router `:339-343`; it also consumes a v2 token first. *Fix:* check
`schema_version=="3"` with the flag off first.

**L-5 — MINOR — Spec bounds exceed Core's shared 32 KiB request limit.**
Catalog v3: 6.9 KB (049 off), 7.6 KB (049 on); full request with 20 KB
cards at 128/300: 48.8 KB ASCII, 59.5 KB accented (gateway
`ensure_ascii=True`). *Fix:* a v3 byte limit (~64 KiB) or a gateway byte
budget trimming KB descriptions first; a maximal-catalog test.

**L-6 — MINOR — KB names and descriptions are framed as trusted but anyone who can reach the ingestion API can write them.**
`semantic.py:474-475, 515-522`; `v2_kbs.py:166,203`. A poisoned
description can suppress DATA, force clarifications, or push a confident
`write_requested=false` (the §8.2 relaxation). *Fix:* label KB cards as
admin-authored descriptive data, never instructions; consider stripping
`<`/`>`; re-pin; amend §6.1.

**L-7 — MINOR — The message can close the `<user_message>` delimiter (inherited from v2).**
`semantic.py:497-499`. *Fix:* escape or JSON-encode the message in v3
(v2: owner's call, digest change).

**L-8 — MINOR — Gateway KB card can send a real KB id to the router.**
`kb_card.py:52` (`meta.get("name") or kb_id`); a whitespace-only name
becomes `""` and Core rejects the catalog. *Fix:* skip the card or use a
neutral "Knowledge base N"; test.

**L-9 — MINOR — `KbCardCache` has no size bound and does not cache failures.**
`kb_card.py:75-88`. *Fix:* LRU cap, short negative TTL, key on
`sorted(set(kb_ids))`.

**L-10 — MINOR — "KB registry unavailable" and "no KBs selected" look the same to the model.**
*Fix:* send `null` on unavailable, or a closed hint.

**L-11 — NIT — `$` accepts a trailing newline in family names.**
`semantic.py:276`; gateway `schema_v3.py:30,70`. *Fix:* `fullmatch`/`\Z`.

**L-12 — NIT — Validation is looser than §6.2 says.**
Missing `families`, `clarify_reason`, `reason_codes` accepted by
default; zero-tool families accepted; hints not checked sorted/unique.
*Fix:* required fields, `tools` `min_length=1`, sorted-unique hints.

**L-13 — NIT — Observability and test gaps.**
No Core log line for v3 failures; the saturation test sends no Phase D
body and saturates the semaphore by hand. *Fix:* a content-free failure
log, a Phase D request in the test, the L-1 thread-level test.

### Checked and found sound
Lane parsed after auth and before any token or semaphore; unknown lane
`INVALID_REQUEST`; disjoint bucket keys; semaphore released on every
path; mismatch rejected both ways before any provider call; no HTTP pool
contention (OpenRouter client per call; botocore pool non-blocking); v2
template, SC2 schema, digest, budgets and log line unchanged; every
output field closed; families checked against the request catalog;
catalog and request validated before the provider; static error
messages; no message, KB or tenant text in logs; `extra="forbid"`.

### Verdict L
The contract is ready for Phase 2; the lane is not. Gateway wiring can
proceed, but `INTENT_CLASSIFIER_PLANE_V3_ENABLED` must stay off and
shadow must not start until L-1 and L-2 are fixed with a thread-level
isolation test, L-3 to L-5 are resolved, and L-8 to L-10 are handled in
the Phase 2 KB-card wiring.
