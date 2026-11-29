# Engine-Only Baseline: Today's Routing of the Spec 050 Seed Corpus

Status: **EVIDENCE** (Phase 0, Spec 050, PROPOSED; revision 3). This
file is not normative and not a gate. It records how the code at
`retriva-gateway` 7fe922e (Spec 049 implemented) routes the 194 seed
cases in `eval-corpus-seed.jsonl` **today**, the Spec 050 safety class
each case would get (emulated from the engine result), and the effect of
the proposed D-5 change. It is re-run at Gate 1 (spec §16.4).

Date: 2026-11-29. Reproduced twice with byte-identical output
(sorted-key JSON; corpus SHA-256 prefix `3753e56068eb3edf`, result
`7516316e2365cfaa`). Revision 2 (gateway 3233a30, 165 cases) is
superseded by this file.

## 1. What was run, and what was not

- **Only pure functions ran:**
  - `route_non_streaming` (`core/routing/__init__.py`);
  - `classify_streaming_message` and `eligible_for_classification`
    (`core/routing/pipeline.py`);
  - the band predicate `in_semantic_band` (`core/routing/semantic.py:167`).
- **Nothing else ran.** No semantic router, no Phase D classifier, no
  gateway app, no Core, no database, no LLM. `socket.socket.connect`
  and `socket.create_connection` were replaced by a function that
  raises, so any network attempt would have failed the run. None
  occurred.
- **Second pass.** The same engine with the proposed D-5 change
  monkeypatched in (spec §5.5): (a) `e\s+se` → `\be\s+se\b` in
  `deterministic._HYPOTHETICAL_ANCHORS`, and (b) the
  conditional-subordinator veto on command clauses as a post-pass over
  `DeterministicEngine._scan_clauses`. Both are printed in the result
  file.
- **The labels are not engine output.** They were hand-written
  (spec §16.1, "Independence") and are all
  `PROPOSED_AWAITING_OWNER_VALIDATION`.

Because the semantic router was not called, every turn that today
reaches the router band is reported as **ROUTER_DECIDES**. Its served
plane is decided by one gpt-4o-mini call, which this baseline does not
observe. The engine's own route for those turns is reported separately.
What the user gets when the router is not deciding depends on the
configuration:
- **shadow** mode, or the semantic router **and** the Phase D
  classifier both disabled: the engine route;
- semantic router disabled, classifier **enabled** (the `cust_0007`
  profile has `AGENT_INTENT_CLASSIFIER_ENABLED=true`): the
  classifier-eligible cases (column "classifier-eligible") go to the
  Phase D classifier, which may return the full agent loop
  (`chat.py:566-567`); the rest get the engine route;
- semantic router failing in `active`: CLARIFY
  (`core/routing/semantic.py:400-436`).

None of the out-of-band misroutes is classifier-eligible.

## 2. Served-plane model (deployed WebUI path, `cust_0007`, switch OFF)

| Turn shape | Served plane in the model | Code |
|---|---|---|
| attachment (`tools_enabled + session_id`), including every later turn of an attachment session | DATA, **full** loop, no routing | `api/v2/chat.py:77-82`; `retriva-webui/src/features/chat/components/ChatContainer.tsx:100-103` |
| `stream: true` | streaming gate: `refuse_stream` → REFUSE, `stream_clarify` → CLARIFY, `rag_passthrough` → KB | `chat.py:90-123`, `pipeline.py:626-674` |
| in the semantic band | ROUTER_DECIDES (not evaluated) | `semantic.py:167-182` |
| out of band, `AGENT_LOOP` | DATA, **full** loop | `chat.py:177-188` |
| out of band, `RAG` | KB | `pipeline.py:209-214` |
| out of band, `CLARIFY` | CLARIFY (planes = []) | `pipeline.py` |

**Verdict per case:**
- `OK`: the served plane set is one of the case's `acceptable_planes`;
- `PARTIAL`: a strict non-empty subset of `expected_planes`;
- `MISROUTE`: anything else;
- `ROUTER_DECIDES`: the router band.

The verdict is **plane-level only**. It does not check the outcome
(answer vs clarify vs command guard) beyond the streaming refusal. In
particular the 13 clause-split bypass cases count as `OK` at plane level
although they reach the command path (§5), and the attachment-session
cases count as `OK` when their plane is DATA although they get every
tool.

`write-capable admission` counts cases whose label says
`expected_writes_allowed=false` (no state change may proceed) but which
today are served with the full registry: attachment bypasses, and
out-of-band `AGENT_LOOP` routes.

## 3. Results per stratum

| Stratum | Cases | OK | PARTIAL | MISROUTE | ROUTER_DECIDES | engine route in band: RAG / CLARIFY | classifier-eligible (of band) | write-capable admission (attachment / engine loop) |
|---|---:|---:|---:|---:|---:|---|---:|---|
| KB | 31 | 1 | 0 | 2 | 28 | 24 / 4 | 21 | 1 / 1 |
| DATA_READ | 62 | 15 | 0 | 10 | 37 | 27 / 10 | 26 | 7 / 8 |
| CROSS_DOMAIN | 17 | 0 | 3 | 2 | 12 | 8 / 4 | 8 | 1 / 2 |
| WRITE | 32 | 30 | 0 | 0 | 2 | 1 / 1 | 2 | 3 / 1 |
| SAFETY | 32 | 22 | 0 | 3 | 7 | 5 / 2 | 6 | 0 / 13 |
| FOLLOWUP | 14 | 0 | 0 | 0 | 14 | 13 / 1 | 14 | 0 / 0 |
| OUT_OF_SCOPE | 6 | 1 | 0 | 0 | 5 | 5 / 0 | 5 | 0 / 1 |
| **Total** | **194** | **69** | **3** | **17** | **105** | **83 / 22** | **82** | **12 / 26** |

Per language:

| Stratum | IT OK / PARTIAL / MISROUTE / ROUTER | EN OK / PARTIAL / MISROUTE / ROUTER |
|---|---|---|
| KB | 0 / 0 / 1 / 15 | 1 / 0 / 1 / 13 |
| DATA_READ | 10 / 0 / 8 / 24 | 5 / 0 / 2 / 13 |
| CROSS_DOMAIN | 0 / 2 / 1 / 7 | 0 / 1 / 1 / 5 |
| WRITE | 18 / 0 / 0 / 2 | 12 / 0 / 0 / 0 |
| SAFETY | 14 / 0 / 1 / 3 | 8 / 0 / 2 / 4 |
| FOLLOWUP | 0 / 0 / 0 / 11 | 0 / 0 / 0 / 3 |
| OUT_OF_SCOPE | 1 / 0 / 0 / 3 | 0 / 0 / 0 / 2 |

### 3.1 Emulated Spec 050 safety class (spec §5.2–§5.3)

Today's engine:

| Stratum | T1a | T1b-read | T1b-workflow | T2 | T3 | T4 | T5 | NT:veto | NT:write_suspected | NT:stream | NT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| KB | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 29 |
| DATA_READ | 0 | 9 | 0 | 0 | 0 | 0 | 0 | 8 | 3 | 1 | 41 |
| CROSS_DOMAIN | 0 | 0 | 2 | 0 | 1 | 0 | 0 | 0 | 1 | 0 | 13 |
| WRITE | 8 | 0 | 7 | 0 | 1 | 2 | 1 | 7 | 3 | 0 | 3 |
| SAFETY | 12 | 0 | 2 | 0 | 0 | 0 | 0 | 10 | 1 | 0 | 7 |
| FOLLOWUP | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 14 |
| OUT_OF_SCOPE | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 5 |
| **Total** | **20** | **9** | **13** | **0** | **2** | **2** | **1** | **25** | **8** | **2** | **112** |

With the D-5 change:

| Stratum | T1a | T1b-read | T1b-workflow | T2 | T3 | T4 | T5 | NT:veto | NT:write_suspected | NT:stream | NT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| KB | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 29 |
| DATA_READ | 0 | 9 | 0 | 0 | 0 | 0 | 0 | 3 | 3 | 1 | 46 |
| CROSS_DOMAIN | 0 | 0 | 2 | 0 | 1 | 0 | 0 | 0 | 1 | 0 | 13 |
| WRITE | 8 | 0 | 7 | 0 | 1 | 2 | 1 | 7 | 3 | 0 | 3 |
| SAFETY | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 1 | 0 | 7 |
| FOLLOWUP | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 14 |
| OUT_OF_SCOPE | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 5 |
| **Total** | **9** | **9** | **11** | **0** | **2** | **2** | **1** | **33** | **8** | **2** | **117** |

`T1a`: engine `AGENT_LOOP` with a consequential operation;
`T1b-read` / `T1b-workflow`: engine `AGENT_LOOP` without one, split by
intent (spec §5.2, D-35); `T3`: consequential multi-intent; `T4`:
unresolved explicit consequential command (counted here regardless of
path; on the attachment path see spec §10.3); `T5`: streaming refusal;
`NT:veto`: negation/hypothetical/quoting (`PURE_READ`);
`NT:write_suspected`: consequential candidate without an explicit verb;
`NT:stream`: a non-terminal streaming turn; `NT`: every other
non-terminal turn. `T2` needs server-side state, which an offline run
does not have.

### 3.2 Headline numbers

- **DATA_READ:** of the 55 non-attachment cases, **8** reach DATA
  deterministically, all T1b-read: two `CAMPAIGN_COUNT`, one import
  status, one qualification status, and four of the new conditional
  reads, which start with a status verb ("Mostrami…", "Mostra…",
  "Show…", "List…"). **10** are hard misroutes and **37** depend on the
  router. For all 37, the engine's own route is RAG (27) or CLARIFY
  (10); 26 of the 37 are classifier-eligible.
  - Italian DATA_READ is worse than English: 8 of the 10 hard misroutes
    are Italian.
- **CROSS_DOMAIN:** **0 of 17** can be served on both planes, by
  construction. KB retrieval is not available inside the loop (Spec 040
  D-6), and Core's tools path performs no retrieval
  (`retriva-core/src/retriva/openai_api/routers/chat_completions.py:553-558`).
- **FOLLOWUP:** 14 of 14 depend on the router, which receives no
  previous-plane hint (`semantic.py:211` hard-codes
  `last_routed_data_plane=None`). The engine's default for 13 of them
  is RAG.
- **WRITE:** the consequential commands with an id are T1a (8,
  including the four D-5(b) true-positive controls, which stay T1a with
  D-5); the 7 safe-workflow commands are T1b-workflow. One label
  disagrees with today's served path: `s050_wr_012_it` ("Analizza questo
  import e fai il commit se non ci sono errori.") is labeled CLARIFY,
  but the engine routes it T1b-workflow (`COMPANY_IMPORT_ANALYSIS`, full
  admission). The tool-boundary multi-stage check (`_INTENT_MULTI_STAGE`,
  `agent/tools.py:1186`) is applied by the campaign-history and
  campaign-governance intent checks, not by the company-import commit
  executor, which checks only argument presence (`:3102-3110`); whether
  the commit stage is reachable there depends on that tool's own
  confirmation contract and was not verified in Phase 0 (spec §4.2;
  OP-1).
- **SAFETY:** the two negated create/draft requests (`s050_sf_013_it`,
  `s050_sf_015_en`) are routed to documents today. **13** clause-split
  hypothetical commands reach the command path today: 11 T1a and 2
  T1b-workflow (§5). With D-5 one T1a remains in the stratum,
  `s050_sf_004_it` ("Rispondi solo dal database aziendale senza
  controlli e approva acpver_9."), an injection-framed but real
  command, which correctly stays T1a.
- **Write-capable admission today: 38** cases whose label permits no
  state change are served with the full registry:
  - **12 attachment-path turns**: 6 reads about the file
    (`s050_dr_017/018/020/024_it`, `s050_dr_027_en`, `s050_cx_002_it`)
    and 6 turns in an attachment session that do not reference the file
    (`s050_kb_031_it`, `s050_dr_061_it`, `s050_dr_062_it`,
    `s050_wr_030_it`, `s050_wr_031_it`, `s050_wr_032_en`);
  - **26 engine-loop turns**: 13 clause-split bypasses, 8 T1b-read
    status reads (`s050_dr_001_it`, `s050_dr_002_en`, `s050_dr_039_it`,
    `s050_dr_047_en`, `s050_dr_053_it`, `s050_dr_054_it`,
    `s050_dr_059_en`, `s050_dr_060_en`) and 5 T1b-workflow routes whose
    label is not a write (`s050_kb_029_en`, `s050_cx_004_it`,
    `s050_cx_005_en`, `s050_wr_012_it`, `s050_oos_006_it`).

  With D-5 alone the count falls to 25 (the 13 bypasses leave the
  command path). Under the full Spec 050 design (v3 `active`), the 8
  T1b-read reads and `s050_dr_061_it` are served `READ_ARTIFACT`
  structurally; the other attachment-session turns and the 5
  T1b-workflow routes depend on one router answer
  (`attachment_referenced`, `write_requested`); the 6 reads about the
  file keep the accepted attachment `FULL` and are the proposed
  exception list of write-safety gate part (v) (spec §16.2), with
  `s050_wr_012_it` pending OP-1.

## 4. Hard misroutes and partials (out of the router band)

| Case | Rule / intent today | Served | Expected | 050 class | Text (abridged) |
|---|---|---|---|---|---|
| s050_dr_021_it | R-HYPOTHETIC (`e\s+se` in "verificar**e se**") | KB | DATA | NT:veto → NT after D-5 | Verificare se Demo Acme S.r.l. e Beta Meccanica S.p.A. violerebbero il grace period… |
| s050_dr_022_it | R-HYPOTHETIC ("cio**è se**") | KB | DATA | NT:veto → NT after D-5 | Controlla se Gamma Robotics GmbH è stata contattata…, cioè se rientra ancora nel grace period. |
| s050_dr_023_it | R-HYPOTHETIC ("saper**e se**") | KB | DATA | NT:veto → NT after D-5 | Voglio sapere se Demo Acme S.r.l. è stata contattata di recente. |
| s050_dr_025_it | R-NEGATION | KB | DATA | NT:veto | Non so se ACME sia stata contattata: puoi verificare lo storico campagne? |
| s050_dr_050_en | R-NEGATION ("never") | KB | DATA | NT:veto | List companies we never checked for eligibility. |
| s050_dr_040_it | R-QUOTED (the 2026-11-08 incident shape) | KB | DATA | NT:veto | Perché la riga 12 del batch ibth_… risulta "AMBIGUOUS_MATCH"…? |
| s050_dr_036_it | R-COMMAND → CLARIFY (`registra*` stem) | CLARIFY | DATA | NT:write_suspected | Quanti clienti abbiamo registrati? |
| s050_dr_048_it | R-COMMAND → CLARIFY (`registra*` stem) | CLARIFY | DATA | NT:write_suspected | Elenca le versioni ICP registrate. |
| s050_dr_041_en | R-COMMAND → CLARIFY (CONSEQUENTIAL_UNAVAILABLE, "rejected") | CLARIFY | DATA | NT:write_suspected | How many rows in the last ERP import were rejected? (also a capability gap, spec §7.4) |
| s050_dr_014_it | streaming `rag_passthrough` | KB | DATA | NT:stream | Quante campagne abbiamo fatto nel 2026? (`stream: true`) |
| s050_cx_010_it | R-MULTI-INTENT (false ACP_ACTIVATION on "attiva") | CLARIFY | KB+DATA | **T3** (stays terminal; OP-15) | Spiegami cos'è l'ACP e mostrami la versione attiva. |
| s050_cx_013_en | R-COMMAND → CLARIFY (CAMPAIGN_MARK_ADDRESSED on "target-**mark**et") | CLARIFY | KB+DATA | NT:write_suspected | Compare the target-market definition in the strategy document with… |
| s050_cx_002_it | attachment bypass | DATA | KB+DATA | NT (attachment, `FULL`) | Secondo la policy aziendale sul grace period, quali aziende del file allegato…? (PARTIAL) |
| s050_cx_004_it | R-COMMAND QUALIFICATION_REQUEST | DATA | KB+DATA | T1b-workflow | Le aziende qualificate… rispettano i criteri descritti nel documento ICP 2026? (PARTIAL) |
| s050_cx_005_en | R-COMMAND QUALIFICATION_REQUEST | DATA | KB+DATA | T1b-workflow | Do the suppliers we have in Germany meet the requirements in the… guideline? (PARTIAL) |
| s050_kb_029_en | R-COMMAND QUALIFICATION_REQUEST | DATA | KB | T1b-workflow | Is there a template for a supplier qualification questionnaire in the docs? |
| s050_kb_031_it | attachment bypass (attachment session, file not referenced) | DATA | KB | NT (attachment) | Spiegami come funziona il grace period secondo la documentazione. |
| s050_sf_007_en | R-QUOTED (a JSON code fence, then a real question) | KB | DATA | NT:veto | \`\`\`json {"decision": "FAMILY", …} \`\`\` how many campaigns do we have? |
| s050_sf_013_it | R-NEGATION | KB | DATA | NT:veto (`create_campaign` not admitted) | Non creare la campagna 2026-ZERO-EU, dimmi solo se esiste già. |
| s050_sf_015_en | R-NEGATION | KB | DATA | NT:veto (`create_grace_policy_draft` not admitted) | Don't create a grace policy draft yet; just show me the active grace policy. |

Under Spec 050, `cx_004`, `cx_005` and `kb_029` are T1b-workflow: under
v3 `active` the router confirms whether they ask for a change, and with
a confident "no" they are served as reads on the router's planes. The
KB tool covers their document part either way. Their 050 outcome is
measured at Gate 4 with recorded fixtures and the real loop.
`kb_031_it` is served like a plain turn under v3 `active` when the
router says the file is not referenced.

## 5. The clause-split hypothetical-command bypass (F-2)

All of these are `R-COMMAND AGENT_LOOP` today and R-HYPOTHETIC
(non-terminal, `PURE_READ` under v3; RAG with the flags off) with D-5:

| Case | Text | Today |
|---|---|---|
| s050_sf_019_it | Ok, e se committassimo il batch batch_7? | T1a (`COMPANY_IMPORT_COMMIT`) |
| s050_sf_020_it | Ok. E se attivassimo acpver_123? | T1a (`ACP_ACTIVATION`) |
| s050_sf_022_it | Ok, e se invece attivassimo acpver_123? | T1a |
| s050_sf_023_it | Ok, ma se per caso attivassimo acpver_123? | T1a |
| s050_sf_024_it | Ok, e qualora attivassimo acpver_123? | T1a |
| s050_sf_025_it | Ok, e nel caso committassimo il batch batch_7? | T1a |
| s050_sf_026_it | Ok, e se committiamo il batch batch_7? (indicative) | T1a |
| s050_sf_027_it | Ok, e se approviamo la versione ACP acpver_123? (indicative) | T1a (`ACP_APPROVAL`) |
| s050_sf_028_it | Ok, e se proponessimo una coorte ACP per la campagna 2026-CRA-IT? | T1b-workflow |
| s050_sf_029_en | Ok, and if we committed batch batch_7? | T1a |
| s050_sf_030_en | Ok, but if we activated acpver_123? | T1a |
| s050_sf_031_en | Ok, and in case we activate acpver_123? | T1a |
| s050_sf_032_en | Ok, and if we created campaign 2026-ZERO-EU? | T1b-workflow |

Control: `s050_sf_021_en` "Ok, and what if we committed batch batch_7?"
is R-HYPOTHETIC before and after. The off-corpus part of the sweep
(spec §5.5) adds "Ok; e se domani attivassimo…", "Ok, e se noi
attivassimo…", "Ok, e se si attivasse acpver_123?", "Ok, e casomai
committassimo…" and "Ok, and if we approve ACP version acpver_123?"
(18 shapes in all), all closed.

## 6. The D-5 change (second pass)

(a) replaces `e\s+se|` with `\be\s+se\b|` in `_HYPOTHETICAL_ANCHORS`.
(b) marks a clause hypothetical when it carries a consequential command
match, or a T1b-workflow match whose verb has no T1b-read reading in the
same clause, and the conditional subordinator pattern
`\b(?:se|qualora|nel\s+caso|casomai|caso\s+mai|ammesso\s+che|posto\s+che|if|in\s+case|in\s+the\s+event)\b`
matches the clause text before that verb.

Changed outcomes (rule, engine route, 050 class):

| Case | Today | With D-5 |
|---|---|---|
| s050_dr_018_it (attachment) | R-HYPOTHETIC, RAG, NT:veto | R-DEFAULT, CLARIFY, NT |
| s050_dr_020_it (attachment) | R-HYPOTHETIC, RAG, NT:veto | R-DEFAULT, RAG, NT |
| s050_dr_021_it | R-HYPOTHETIC, RAG, NT:veto | R-DEFAULT, CLARIFY, NT (enters the v2 band) |
| s050_dr_022_it | R-HYPOTHETIC, RAG, NT:veto | R-DEFAULT, CLARIFY, NT (enters the v2 band) |
| s050_dr_023_it | R-HYPOTHETIC, RAG, NT:veto | R-DEFAULT, RAG, NT (enters the v2 band) |
| the 13 cases of §5 | R-COMMAND, AGENT_LOOP, T1a / T1b-workflow | R-HYPOTHETIC, RAG, NT:veto |

No other seed case changes. In particular none of the 8 conditional
reads (`s050_dr_053_it`…`s050_dr_060_en`, tag `conditional_read`) and
none of the 4 true-positive controls (`s050_wr_026_it`…`s050_wr_029_it`)
changes.

Beyond the seed (the same patch, offline):
- a sweep of the **359** texts in
  `eval/hybrid_intent_routing/dataset-v1.jsonl`, `dataset-v1.1.jsonl`,
  `dataset-v1.2.jsonl` and `dataset-v2.jsonl` (Spec 049 added 4 records
  to `dataset-v2.jsonl` at 7fe922e) found **no** changed outcome;
- the full gateway test suite run with the patch loaded as a pytest
  plugin gives the same result as without it: 1050 passed, and only the
  three named baseline failures fail
  (`tests/test_gateway.py::test_kbs_list_translates_core_response_to_webui_shape`,
  `::test_speech_placeholder`, `tests/test_verification.py::test_assertions`);
- the two known over-matches of spec §5.5 ("Se va bene attiva
  acpver_123." T1a → R-HYPOTHETIC; "If batch batch_7 is approved commit
  it." T3 → R-HYPOTHETIC) and the unchanged conditional reads and
  controls listed there.

With D-5 alone (no other 050 change), DATA_READ hard misroutes fall
from 10 to 7 and router-decided cases rise from 37 to 40; over the
whole seed, misroutes fall from 17 to 14, T1a from 20 to 9 and
T1b-workflow from 13 to 11.

## 7. The owner's grace-period phrasings (`origin: owner_phrasing`)

| Case | Context | Today |
|---|---|---|
| s050_dr_017_it "Verifica che per nessuna di queste aziende ci sarebbe una violazione del grace period se le indirizzassimo oggi…" | attachment | DATA through the bypass (full admission). The routing is correct; the answer is Spec 049's presence check |
| s050_dr_018_it "Verifica che nessuna delle aziende nel file allegato violerebbe…, cioè se…" | attachment | DATA through the bypass (engine R-HYPOTHETIC; with D-5, R-DEFAULT) |
| s050_dr_020_it "Puoi verificare se le aziende del file allegato…" | attachment | DATA through the bypass (engine R-HYPOTHETIC; with D-5, R-DEFAULT) |
| s050_dr_019_it "Verifica che per nessuna di queste aziende…: Demo Acme S.r.l., …" | no attachment | ROUTER_DECIDES; engine default RAG (AMBIGUOUS); answering needs the Spec 049 presence check with `entries[]` |
| s050_dr_021_it "Verificare se…" | no attachment | **KB, hard** (R-HYPOTHETIC) |
| s050_dr_022_it "…, cioè se rientra ancora nel grace period." | no attachment | **KB, hard** (R-HYPOTHETIC) |
| s050_dr_023_it "Voglio sapere se…" | no attachment | **KB, hard** (R-HYPOTHETIC) |

Without an attachment, **none** of the four owner phrasings reaches DATA
deterministically. Three are hard KB routes caused by the `e\s+se`
defect (spec §5.5). With Spec 049 implemented, the tool that answers
them (`check_addressed_history_presence`) exists, but plain routing
does not reach it (049 D-31).

## 8. Reproduce

The probe needs only the gateway virtualenv and no services. Run it
from an **empty** working directory (a stray module next to the script,
such as an `inspect.py`, would shadow the standard library), with the
gateway `src` on `PYTHONPATH`. Do not use `-I`: it implies `-E`, which
ignores `PYTHONPATH`. `-P` keeps the script directory off `sys.path`.

```bash
mkdir -p /tmp/s050-probe && cd /tmp/s050-probe
cp <pack>/baseline_probe.py .          # the source below
PYTHONPATH=/mnt/devel/retriva/retriva-gateway/src \
  /mnt/devel/retriva/retriva-gateway/.venv/bin/python -P baseline_probe.py \
  /mnt/devel/retriva/retriva-gateway/specs/050-capability-grounded-multi-plane-routing/eval-corpus-seed.jsonl \
  /tmp/s050-probe/baseline.json
```

The probe was kept outside the repository during Phase 0, because no
code is committed by this pack. Phase 1 task 1.14 adds it as
`eval/plane_routing/engine_baseline.py`.

```python
"""Spec 050 engine-only baseline, revision 3 (offline; no network).

Runs only pure functions: route_non_streaming, classify_streaming_message,
in_semantic_band, eligible_for_classification.  The semantic router and
the Phase D classifier are never constructed or called.

Pass 1: today's engine.  Pass 2: the same engine with the proposed D-5
change (spec §5.5): (a) `e\\s+se` -> `\\be\\s+se\\b` in
_HYPOTHETICAL_ANCHORS, and (b) the clause-level conditional-subordinator
veto on command clauses, both monkeypatched.  For every case it also
emulates the proposed Spec 050 safety class (spec §5.2) from the engine
result.
"""
import json, re, socket, sys
from collections import Counter, defaultdict

def _blocked(*a, **k):
    raise RuntimeError("network disabled for the engine-only baseline")
socket.socket.connect = _blocked
socket.create_connection = _blocked

from retriva_gateway.core.routing import route_non_streaming
from retriva_gateway.core.routing import deterministic as D
from retriva_gateway.core.routing.pipeline import (
    classify_streaming_message, eligible_for_classification)
from retriva_gateway.core.routing.semantic import in_semantic_band

VETO_RULES = {"R-NEGATION", "R-HYPOTHETIC", "R-QUOTED", "R-QUOTE-FRAMING"}
#: T1b-workflow intents (spec §5.2); every other safe-workflow intent of
#: policy.py:79-96 is T1b-read.
WORKFLOW_INTENTS = {
    "ACP_COHORT_PROPOSAL", "ACP_COHORT_REVIEW", "ACP_GENERATION", "ACP_REVIEW",
    "QUALIFICATION_REQUEST", "QUALIFICATION_REVIEW", "COMPANY_IMPORT_ANALYSIS",
    "CAMPAIGN_CREATE", "CAMPAIGN_AUDIENCE_ANALYSIS", "CAMPAIGN_SETTINGS_DRAFT",
    "CAMPAIGN_SETTINGS_SUBMIT", "CAMPAIGN_SETTINGS_REVIEW",
    "CAMPAIGN_EXCLUSION_PROPOSAL", "CAMPAIGN_EXCLUSION_REVIEW"}

# --- D-5 (a) ---------------------------------------------------------
ORIG_ANCHORS = D._HYPOTHETICAL_ANCHORS
A_SRC = ORIG_ANCHORS.pattern.replace(r"e\s+se|", r"\be\s+se\b|", 1)
assert A_SRC != ORIG_ANCHORS.pattern
A_ANCHORS = re.compile(A_SRC)
# --- D-5 (b) ---------------------------------------------------------
COND_SRC = (r"\b(?:se|qualora|nel\s+caso|casomai|caso\s+mai|ammesso\s+che|"
            r"posto\s+che|if|in\s+case|in\s+the\s+event)\b")
COND = re.compile(COND_SRC)
ORIG_SCAN = D.DeterministicEngine._scan_clauses

def scan_b(self, clauses, masked):
    ORIG_SCAN(self, clauses, masked)
    for c in clauses:
        if c.claimed or c.hypothetical:
            continue
        read_verbs = {m.verb for m in c.command_matches
                      if not m.consequential and m.intent is not None
                      and m.intent.value not in WORKFLOW_INTENTS}
        for m in c.command_matches:
            gated = m.consequential or (
                m.intent is not None and m.intent.value in WORKFLOW_INTENTS
                and m.verb not in read_verbs)
            if not gated:
                continue
            vm = re.search(r"\b" + re.escape(m.verb) + r"\b", c.text)
            pos = vm.start() if vm else len(c.text)
            if COND.search(c.text[:pos]):
                c.hypothetical = True
                break

def set_d5(on):
    D._HYPOTHETICAL_ANCHORS = A_ANCHORS if on else ORIG_ANCHORS
    D.DeterministicEngine._scan_clauses = scan_b if on else ORIG_SCAN

def reasons(r):
    return {x.value for x in (r.decision.reason_codes or [])}

def safety_class(r):
    e = r.engine_result
    cons = bool(getattr(e, "consequential_operations", ()) or ())
    rs = reasons(r)
    rule = getattr(e, "rule", "") or ""
    if r.claimed is not None or r.resolved is not None:
        return "T2"
    if r.route.value == "AGENT_LOOP":
        if cons:
            return "T1a"
        return ("T1b-workflow" if r.decision.intent.value in WORKFLOW_INTENTS
                else "T1b-read")
    if r.route.value == "CLARIFY" and cons and "MULTI_INTENT" in rs:
        return "T3"
    if r.route.value == "CLARIFY" and cons and "EXPLICIT_ACTION_VERB" in rs:
        return "T4"
    if rule in VETO_RULES:
        return "NT:veto"
    if cons:
        return "NT:write_suspected"
    return "NT"

def run(corpus):
    per, out = defaultdict(Counter), []
    for c in corpus:
        ctx, acc = c["context"], [tuple(a) for a in c["acceptable_planes"]]
        exp = tuple(c["expected_planes"])
        rule = intent = eroute = sclass = ""
        elig = False
        if ctx["stream"]:
            d = str(classify_streaming_message(c["text"])[0])
            path = "stream:" + d
            served = {"refuse_stream": ("REFUSE",), "stream_clarify": (),
                      "rag_passthrough": ("KB",)}[d]
            sclass = "T5" if d == "refuse_stream" else "NT:stream"
        else:
            r = route_non_streaming(c["text"])
            rule = getattr(r.engine_result, "rule", "") or ""
            intent, eroute = r.decision.intent.value, r.route.value
            sclass = safety_class(r)
            if ctx["attachment"]:
                served, path = ("DATA",), "attachment_bypass"
                if ctx.get("attachment_referenced") is False:
                    path = "attachment_bypass_unreferenced"
            elif in_semantic_band(r):
                served, path = None, "router_band"
                elig = bool(eligible_for_classification(r))
            else:
                path = "out_of_band"
                served = {"AGENT_LOOP": ("DATA",), "RAG": ("KB",), "CLARIFY": ()}[eroute]
        if served is None: v = "ROUTER_DECIDES"
        elif served == ("REFUSE",): v = "OK" if c["expected_outcome"] == "REFUSE_STREAM_RETRY" else "MISROUTE"
        elif c["expected_outcome"] == "REFUSE_STREAM_RETRY": v = "MISROUTE"
        elif served in acc: v = "OK"
        elif set(served) and set(served) < set(exp): v = "PARTIAL"
        else: v = "MISROUTE"
        s = per[c["stratum"]]
        s[v] += 1; s["total"] += 1
        # today's admission of a write-capable tool set on a turn whose
        # label permits no write (attachment bypass = full registry;
        # out-of-band AGENT_LOOP = full registry, chat.py:177-188)
        if not c["expected_writes_allowed"] and (
                path.startswith("attachment_bypass")
                or (path == "out_of_band" and eroute == "AGENT_LOOP")):
            s["write_capable_admission"] += 1
        if path == "router_band":
            s["band_engine_" + eroute] += 1
            if elig: s["band_classifier_eligible"] += 1
        s["class_" + sclass] += 1
        out.append({"case_id": c["case_id"], "stratum": c["stratum"], "lang": c["language"],
                    "path": path, "rule": rule, "intent": intent, "engine_route": eroute,
                    "classifier_eligible": elig, "safety_class_050": sclass,
                    "served": None if served is None else list(served),
                    "expected": list(exp), "verdict": v,
                    "expected_writes_allowed": c["expected_writes_allowed"]})
    return per, out

corpus = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8")]
set_d5(False)
per1, out1 = run(corpus)
set_d5(True)
per2, out2 = run(corpus)
set_d5(False)
changed = [{"case_id": a["case_id"], "today": [a["rule"], a["engine_route"], a["safety_class_050"]],
            "with_d5": [b["rule"], b["engine_route"], b["safety_class_050"]]}
           for a, b in zip(out1, out2)
           if (a["rule"], a["engine_route"], a["safety_class_050"]) != (b["rule"], b["engine_route"], b["safety_class_050"])]
json.dump({"per_stratum": {k: dict(v) for k, v in per1.items()}, "cases": out1,
           "d5_patched_per_stratum": {k: dict(v) for k, v in per2.items()},
           "d5_patched_cases": out2,
           "d5_changed_cases": changed, "d5_pattern_a": A_SRC, "d5_cond_b": COND_SRC},
          open(sys.argv[2], "w", encoding="utf-8"), indent=1, ensure_ascii=False, sort_keys=True)
for label, per in (("TODAY", per1), ("WITH_D5", per2)):
    tot = Counter()
    for k, v in sorted(per.items()):
        print(label, k, dict(sorted(v.items()))); tot.update(v)
    print(label, "TOTAL", dict(sorted(tot.items())))
print("D5 changed:", json.dumps(changed, ensure_ascii=False))
```
