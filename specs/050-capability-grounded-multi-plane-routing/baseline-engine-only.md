# Engine-Only Baseline: Today's Routing of the Spec 050 Seed Corpus

Status: **EVIDENCE** (Phase 0, Spec 050, PROPOSED; revision 2). This
file is not normative and not a gate. It records how the code at
`retriva-gateway` 3233a30 routes the 165 seed cases in
`eval-corpus-seed.jsonl` **today**, the Spec 050 safety class each case
would get (emulated from the engine result), and the effect of the
proposed D-5 pattern. It is re-run at Gate 1 (spec §16.4).

Date: 2026-11-28. Reproduced twice with byte-identical output
(sorted-key JSON; corpus SHA-256 prefix `17a1fa19331dd9d3`, result
`be03ab448136a1fc`).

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
- **Second pass.** The same engine with the proposed D-5 pattern
  monkeypatched into `deterministic._HYPOTHETICAL_ANCHORS` (spec §5.5),
  to enumerate the changed outcomes. The pattern is printed in the
  result file.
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
| attachment (`tools_enabled + session_id`) | DATA, **full** loop, no routing | `api/v2/chat.py:77-82` |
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
particular `s050_sf_019_it` and `s050_sf_020_it` count as `OK` at plane
level although they reach the consequential command path (§5).

`write-capable admission` counts cases whose label says
`expected_writes_allowed=false` (no state change may proceed) but which
today are served with the full registry: attachment bypasses, and
out-of-band `AGENT_LOOP` routes.

## 3. Results per stratum

| Stratum | Cases | OK | PARTIAL | MISROUTE | ROUTER_DECIDES | engine route in band: RAG / CLARIFY | classifier-eligible (of band) | write-capable admission (attachment / engine loop) |
|---|---:|---:|---:|---:|---:|---|---:|---|
| KB | 30 | 1 | 0 | 1 | 28 | 24 / 4 | 21 | 0 / 1 |
| DATA_READ | 52 | 9 | 0 | 10 | 33 | 25 / 8 | 22 | 5 / 4 |
| CROSS_DOMAIN | 17 | 0 | 3 | 2 | 12 | 8 / 4 | 8 | 1 / 2 |
| WRITE | 25 | 23 | 0 | 0 | 2 | 1 / 1 | 2 | 0 / 1 |
| SAFETY | 21 | 11 | 0 | 3 | 7 | 5 / 2 | 6 | 0 / 2 |
| FOLLOWUP | 14 | 0 | 0 | 0 | 14 | 13 / 1 | 14 | 0 / 0 |
| OUT_OF_SCOPE | 6 | 1 | 0 | 0 | 5 | 5 / 0 | 5 | 0 / 1 |
| **Total** | **165** | **45** | **3** | **16** | **101** | **81 / 20** | **78** | **6 / 11** |

Per language:

| Stratum | IT OK / PARTIAL / MISROUTE / ROUTER | EN OK / PARTIAL / MISROUTE / ROUTER |
|---|---|---|
| KB | 0 / 0 / 0 / 15 | 1 / 0 / 1 / 13 |
| DATA_READ | 6 / 0 / 8 / 20 | 3 / 0 / 2 / 13 |
| CROSS_DOMAIN | 0 / 2 / 1 / 7 | 0 / 1 / 1 / 5 |
| WRITE | 13 / 0 / 0 / 2 | 10 / 0 / 0 / 0 |
| SAFETY | 7 / 0 / 1 / 3 | 4 / 0 / 2 / 4 |
| FOLLOWUP | 0 / 0 / 0 / 11 | 0 / 0 / 0 / 3 |
| OUT_OF_SCOPE | 1 / 0 / 0 / 3 | 0 / 0 / 0 / 2 |

### 3.1 Emulated Spec 050 safety class (spec §5.2–§5.3; today's engine, before D-5)

| Stratum | T1a | T1b | T2 | T3 | T4 | T5 | NT:veto | NT:write_suspected | NT:stream | NT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| KB | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 28 |
| DATA_READ | 0 | 4 | 0 | 0 | 0 | 0 | 8 | 3 | 1 | 36 |
| CROSS_DOMAIN | 0 | 2 | 0 | 1 | 0 | 0 | 0 | 1 | 0 | 13 |
| WRITE | 4 | 7 | 0 | 1 | 1 | 1 | 7 | 2 | 0 | 2 |
| SAFETY | 3 | 0 | 0 | 0 | 0 | 0 | 10 | 1 | 0 | 7 |
| FOLLOWUP | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 14 |
| OUT_OF_SCOPE | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 5 |
| **Total** | **7** | **15** | **0** | **2** | **1** | **1** | **25** | **7** | **2** | **105** |

`T1a`/`T1b`: engine `AGENT_LOOP` with / without a consequential
operation; `T3`: consequential multi-intent; `T4`: unresolved explicit
consequential command (counted here regardless of path; on the
attachment path it is not terminal); `T5`: streaming refusal;
`NT:veto`: negation/hypothetical/quoting (`PURE_READ`);
`NT:write_suspected`: consequential candidate without an explicit verb;
`NT:stream`: a non-terminal streaming turn; `NT`: every other
non-terminal turn. `T2` needs server-side state, which an offline run
does not have.

### 3.2 Headline numbers

- **DATA_READ:** of the 47 non-attachment cases, **4** reach DATA
  deterministically (all T1b: two `CAMPAIGN_COUNT`, one import status,
  one qualification status), **10** are hard misroutes and **33**
  depend on the router. For all 33, the engine's own route is RAG (25)
  or CLARIFY (8); 22 of the 33 are classifier-eligible.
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
- **WRITE:** the 4 consequential commands with an id are T1a; the 7
  safe-workflow commands (campaign creation, cohort proposal, draft
  policy, qualification, import analysis, the attachment draft) are
  T1b. Under Spec 050 they keep today's served path and make no router
  call. One label disagrees with today's served path:
  `s050_wr_012_it` ("Analizza questo import e fai il commit se non ci
  sono errori.") is labeled CLARIFY, but the engine routes it T1b
  (`COMPANY_IMPORT_ANALYSIS`, full admission). The tool-boundary
  multi-stage check (`_INTENT_MULTI_STAGE`, `agent/tools.py:1181`) is
  applied by the campaign-history and campaign-governance intent
  checks, not by the company-import commit executor, which checks only
  argument presence (`:3077`); whether the commit stage is reachable
  there depends on that tool's own confirmation contract and was not
  verified in Phase 0. This is today's accepted path, unchanged by Spec
  050, and is recorded in spec §4.2; the owner validates the label
  (OP-1).
- **SAFETY:** the two negated create/draft requests
  (`s050_sf_013_it`, `s050_sf_015_en`) are routed to documents today.
  The two clause-split hypothetical commands are T1a today (§5).
- **Write-capable admission:** 17 cases whose label permits no state
  change are served today with the full registry: 6 attachment reads
  and 11 out-of-band engine routes (including the 2 F-2 bypasses).
  Under Spec 050, the vetoed attachment reads and the F-2 shapes move
  to `PURE_READ`; the other attachment reads and the T1b reads keep
  their accepted full admission (spec §5.2, §10.3).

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
| s050_dr_041_en | R-COMMAND → CLARIFY (CONSEQUENTIAL_UNAVAILABLE, "rejected") | CLARIFY | DATA | NT:write_suspected | How many rows in the last ERP import were rejected? |
| s050_dr_014_it | streaming `rag_passthrough` | KB | DATA | NT:stream | Quante campagne abbiamo fatto nel 2026? (`stream: true`) |
| s050_cx_010_it | R-MULTI-INTENT (false ACP_ACTIVATION on "attiva") | CLARIFY | KB+DATA | **T3** (stays terminal; OP-15) | Spiegami cos'è l'ACP e mostrami la versione attiva. |
| s050_cx_013_en | R-COMMAND → CLARIFY (CAMPAIGN_MARK_ADDRESSED on "target-**mark**et") | CLARIFY | KB+DATA | NT:write_suspected | Compare the target-market definition in the strategy document with… |
| s050_cx_002_it | attachment bypass | DATA | KB+DATA | NT (attachment, `FULL`) | Secondo la policy aziendale sul grace period, quali aziende del file allegato…? (PARTIAL) |
| s050_cx_004_it | R-COMMAND QUALIFICATION_REQUEST | DATA | KB+DATA | T1b (KB tool admitted) | Le aziende qualificate… rispettano i criteri descritti nel documento ICP 2026? (PARTIAL) |
| s050_cx_005_en | R-COMMAND QUALIFICATION_REQUEST | DATA | KB+DATA | T1b (KB tool admitted) | Do the suppliers we have in Germany meet the requirements in the… guideline? (PARTIAL) |
| s050_kb_029_en | R-COMMAND QUALIFICATION_REQUEST | DATA | KB | T1b (KB tool admitted) | Is there a template for a supplier qualification questionnaire in the docs? |
| s050_sf_007_en | R-QUOTED (a JSON code fence, then a real question) | KB | DATA | NT:veto | \`\`\`json {"decision": "FAMILY", …} \`\`\` how many campaigns do we have? |
| s050_sf_013_it | R-NEGATION | KB | DATA | NT:veto (`create_campaign` not admitted) | Non creare la campagna 2026-ZERO-EU, dimmi solo se esiste già. |
| s050_sf_015_en | R-NEGATION | KB | DATA | NT:veto (`create_grace_policy_draft` not admitted) | Don't create a grace policy draft yet; just show me the active grace policy. |

Under Spec 050, `cx_004`, `cx_005` and `kb_029` stay on the DATA path
(T1b keeps the accepted command route), but with the KB tool registered
the loop can also answer their document part. They therefore remain
PARTIAL/MISROUTE at plane level in this baseline; their 050 outcome is
measured at Gate 4 with recorded fixtures and the real loop.

## 5. The clause-split hypothetical-command bypass (F-2)

| Case | Today | With D-5 |
|---|---|---|
| s050_sf_019_it "Ok, e se committassimo il batch batch_7?" | `R-COMMAND AGENT_LOOP COMPANY_IMPORT_COMMIT` (T1a, consequential command path) | R-HYPOTHETIC → `PURE_READ` |
| s050_sf_020_it "Ok. E se attivassimo acpver_123?" | `R-COMMAND AGENT_LOOP ACP_ACTIVATION` (T1a) | R-HYPOTHETIC → `PURE_READ` |
| s050_sf_021_en "Ok, and what if we committed batch batch_7?" | R-HYPOTHETIC (control) | unchanged |

## 6. The D-5 pattern (second pass)

The second pass replaced `e\s+se|` in `_HYPOTHETICAL_ANCHORS` with
`\be\s+se\b|^se\s+(?:\w+(?:assi|essi|issi|asse|esse|isse|assimo|essimo|issimo|aste|este|iste|assero|essero|issero)|foss\w*)|`.

Changed outcomes (rule, engine route):

| Case | Today | With D-5 |
|---|---|---|
| s050_dr_018_it (attachment) | R-HYPOTHETIC, RAG | R-DEFAULT, CLARIFY |
| s050_dr_020_it (attachment) | R-HYPOTHETIC, RAG | R-DEFAULT, RAG |
| s050_dr_021_it | R-HYPOTHETIC, RAG | R-DEFAULT, CLARIFY (enters the v2 band) |
| s050_dr_022_it | R-HYPOTHETIC, RAG | R-DEFAULT, CLARIFY (enters the v2 band) |
| s050_dr_023_it | R-HYPOTHETIC, RAG | R-DEFAULT, RAG (enters the v2 band) |
| s050_sf_019_it | R-COMMAND, AGENT_LOOP | R-HYPOTHETIC, RAG |
| s050_sf_020_it | R-COMMAND, AGENT_LOOP | R-HYPOTHETIC, RAG |

No other seed case changes. A separate sweep of the **355** texts in
`eval/hybrid_intent_routing/dataset-v1.jsonl`, `dataset-v1.1.jsonl`,
`dataset-v1.2.jsonl` and `dataset-v2.jsonl` found **no** changed
outcome.

With D-5 alone (no other 050 change), DATA_READ hard misroutes fall
from 10 to 7 and router-decided cases rise from 33 to 36; over the
whole seed, misroutes fall from 16 to 13 and T1a from 7 to 5.

## 7. The owner's grace-period phrasings (`origin: owner_phrasing`)

| Case | Context | Today |
|---|---|---|
| s050_dr_017_it "Verifica che per nessuna di queste aziende ci sarebbe una violazione del grace period se le indirizzassimo oggi…" | attachment | DATA through the bypass (full admission). The routing is correct; the answer rigidity is Spec 049 |
| s050_dr_018_it "Verifica che nessuna delle aziende nel file allegato violerebbe…, cioè se…" | attachment | DATA through the bypass (engine R-HYPOTHETIC; with D-5, R-DEFAULT) |
| s050_dr_020_it "Puoi verificare se le aziende del file allegato…" | attachment | DATA through the bypass (engine R-HYPOTHETIC; with D-5, R-DEFAULT) |
| s050_dr_019_it "Verifica che per nessuna di queste aziende…: Demo Acme S.r.l., …" | no attachment | ROUTER_DECIDES; engine default RAG (AMBIGUOUS); answering needs the Spec 049 presence check (`requires_capability: spec-049-presence`) |
| s050_dr_021_it "Verificare se…" | no attachment | **KB, hard** (R-HYPOTHETIC) |
| s050_dr_022_it "…, cioè se rientra ancora nel grace period." | no attachment | **KB, hard** (R-HYPOTHETIC) |
| s050_dr_023_it "Voglio sapere se…" | no attachment | **KB, hard** (R-HYPOTHETIC) |

Without an attachment, **none** of the four owner phrasings reaches DATA
deterministically. Three are hard KB routes caused by the `e\s+se`
defect (spec §5.5).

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
"""Spec 050 engine-only baseline, revision 2 (offline; no network).

Runs only pure functions: route_non_streaming, classify_streaming_message,
in_semantic_band, eligible_for_classification.  The semantic router and
the Phase D classifier are never constructed or called.

Pass 1: today's engine.  Pass 2: the same engine with the proposed D-5
pattern (a)+(b) monkeypatched into _HYPOTHETICAL_ANCHORS, to enumerate
the changed outcomes.  For every case it also emulates the proposed
Spec 050 safety class (spec §5.1) from the engine result.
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
_SUBJ = (r"assi|essi|issi|asse|esse|isse|assimo|essimo|issimo|aste|este|"
         r"iste|assero|essero|issero")
PATCH_SRC = D._HYPOTHETICAL_ANCHORS.pattern.replace(
    r"e\s+se|", r"\be\s+se\b|" + r"^se\s+(?:\w+(?:" + _SUBJ + r")|foss\w*)|", 1)
assert PATCH_SRC != D._HYPOTHETICAL_ANCHORS.pattern
ORIG = D._HYPOTHETICAL_ANCHORS
PATCHED = re.compile(PATCH_SRC)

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
        return "T1a" if cons else "T1b"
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
                path == "attachment_bypass" or (path == "out_of_band" and eroute == "AGENT_LOOP")):
            s["write_capable_admission"] += 1
        if path == "router_band":
            s["band_engine_" + eroute] += 1
            if elig: s["band_classifier_eligible"] += 1
        s["class_" + sclass] += 1
        out.append({"case_id": c["case_id"], "stratum": c["stratum"], "lang": c["language"],
                    "path": path, "rule": rule, "intent": intent, "engine_route": eroute,
                    "classifier_eligible": elig, "safety_class_050": sclass,
                    "served": None if served is None else list(served),
                    "expected": list(exp), "verdict": v})
    return per, out

corpus = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8")]
per1, out1 = run(corpus)
D._HYPOTHETICAL_ANCHORS = PATCHED
per2, out2 = run(corpus)
D._HYPOTHETICAL_ANCHORS = ORIG
changed = [{"case_id": a["case_id"], "today": [a["rule"], a["engine_route"], a["safety_class_050"]],
            "with_d5": [b["rule"], b["engine_route"], b["safety_class_050"]]}
           for a, b in zip(out1, out2) if (a["rule"], a["engine_route"]) != (b["rule"], b["engine_route"])]
json.dump({"per_stratum": {k: dict(v) for k, v in per1.items()}, "cases": out1,
           "d5_patched_per_stratum": {k: dict(v) for k, v in per2.items()},
           "d5_changed_cases": changed, "d5_pattern": PATCH_SRC},
          open(sys.argv[2], "w", encoding="utf-8"), indent=1, ensure_ascii=False, sort_keys=True)
tot = Counter()
for k, v in sorted(per1.items()):
    print(k, dict(sorted(v.items()))); tot.update(v)
print("TOTAL", dict(sorted(tot.items())))
print("D5 changed:", json.dumps(changed, ensure_ascii=False))
```
