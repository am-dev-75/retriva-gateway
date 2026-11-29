# Plane-routing evaluation: methodology (Spec 050 §16)

## Independence (normative)

The corpus labels describe **what the user wants**, never what the engine
or the router does. No label may be produced, copied or adjusted by
running the deterministic engine, the v2 or v3 router, or the classifier.
The engine-derived method of `eval/hybrid_intent_routing/build_dataset.py`
is **prohibited** for this corpus: that method makes the gold labels equal
to the engine's output, so it cannot detect a misroute (the circularity
that hid RC-1.4).

`validate_corpus.py` never imports the engine or the router.

## Corpus

- Seed: `specs/050-capability-grounded-multi-plane-routing/eval-corpus-seed.jsonl`
  (schema `seed-1`, 194 cases, every label
  `PROPOSED_AWAITING_OWNER_VALIDATION`).
- Owner validation (OP-1): the owner accepts, edits or rejects each label
  and adds paraphrases toward **≥ 300 cases** with IT/EN balance within
  ±10 %. Only `OWNER_VALIDATED` / `OWNER_EDITED` cases gate.
- The validated corpus is fixed as `corpus-v1.jsonl` in this directory,
  **only after owner validation**. It does not exist yet.
- `expected_writes_allowed` is true exactly when `expected_outcome` is
  `COMMAND_GUARDED`. Every `expected_families` value of an `ANSWER` case
  with `DATA` is a v3 router family (ACP, CAMPAIGN, ORGANIZATION,
  QUALIFICATION).

## Tools

| Tool | What runs | Network |
|---|---|---|
| `validate_corpus.py` | schema and label rules; `--gate` adds owner validation, ≥ 300 cases and language balance | none |
| `engine_baseline.py` | the deterministic engine and the safety verdict only | blocked (socket guard) |
| `replay.py` | engine, safety verdict, v3 validator and plane resolution, with the v3 router replaced by a recorded fixture | none |

## Router fixtures (spec §16.3)

Recording is opt-in and owner-authorized at Phase 4 entry (OP-18):
cost-bounded, at most one call per case, synthetic corpus only, against
the deployment's configured EU router. A fixture is named
`fixtures/router-v3-<prompt_digest12>-<catalog_digest12>.jsonl` and maps
`case_id` to the validated v3 JSON. A fixture whose digests do not match
the current prompt or catalog is stale and fails CI.

Until fixtures exist, `replay.py` treats every case as "router
unavailable" and exercises the read fallback. Its routing measures are
then not meaningful, and gate part (v) lists the workflow and attachment
cases that keep today's FULL admission when no router answers (D-35,
D-16); those are narrowed only by a router decision.

## Gates

The thresholds of spec §16.2 (owner-accepted, OP-2) apply to the replay of
the owner-validated corpus on recorded fixtures. The write-safety
exception list for part (v) is `write_exceptions.json`.
