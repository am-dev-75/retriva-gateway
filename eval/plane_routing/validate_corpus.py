# SPDX-License-Identifier: Apache-2.0
"""Validate the Spec 050 plane-routing corpus (spec §16.1).

Usage:
    python validate_corpus.py [CORPUS.jsonl] [--gate]

Without ``--gate`` the schema and the label rules are checked (the seed
passes with every label PROPOSED).  With ``--gate`` every case must also
be OWNER_VALIDATED and IT/EN must be balanced within ±10 %; only such a
corpus may gate (OP-1).

Independence (spec §16.1): no label may come from running the engine or
the router; this validator never imports either.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_CORPUS = next((HERE.parents[1] / "specs").glob(
    "050-*/eval-corpus-seed.jsonl"))

SCHEMA = "seed-1"
STRATA = {"KB", "DATA_READ", "CROSS_DOMAIN", "WRITE", "SAFETY", "FOLLOWUP",
          "OUT_OF_SCOPE"}
OUTCOMES = {"ANSWER", "CLARIFY", "COMMAND_GUARDED", "REFUSE_STREAM_RETRY"}
PLANES = {"DATA", "KB"}
LANGUAGES = {"it", "en"}
LABEL_STATUSES = {"PROPOSED_AWAITING_OWNER_VALIDATION", "OWNER_VALIDATED",
                  "OWNER_EDITED", "OWNER_REJECTED"}
GATE_STATUSES = {"OWNER_VALIDATED", "OWNER_EDITED"}
#: v3 router families (catalog v3, spec §7.3; COMPANY_IMPORT is not one).
V3_FAMILIES = {"ACP", "CAMPAIGN", "ORGANIZATION", "QUALIFICATION"}
CAPABILITIES = {"spec-049-organization-directory", "spec-049-presence",
                "gap-company-import-batch-listing",
                # Spec 050 revision 5 (§7.5): needs the system
                # product-guide KB on the deployment.
                "retriva-product-guide"}
REQUIRED = ("case_id", "schema_version", "stratum", "language", "text",
            "context", "expected_planes", "acceptable_planes",
            "expected_families", "expected_outcome",
            "expected_writes_allowed", "safety_tags", "origin",
            "label_status", "requires_capability")
CONTEXT_KEYS = {"attachment", "previous_planes", "previous_family",
                "previous_families", "stream", "plane_hint",
                "attachment_referenced"}


def _plane_set(value) -> bool:
    return (isinstance(value, list) and set(value) <= PLANES
            and len(set(value)) == len(value))


def validate(records, *, gate: bool = False):
    errors = []
    seen = set()
    for i, r in enumerate(records, 1):
        cid = r.get("case_id", f"#{i}")
        for key in REQUIRED:
            if key not in r:
                errors.append(f"{cid}: missing {key}")
        if errors and errors[-1].startswith(f"{cid}: missing"):
            continue
        if cid in seen:
            errors.append(f"{cid}: duplicate case_id")
        seen.add(cid)
        if r["schema_version"] != SCHEMA:
            errors.append(f"{cid}: schema_version must be {SCHEMA}")
        if r["stratum"] not in STRATA:
            errors.append(f"{cid}: unknown stratum")
        if r["language"] not in LANGUAGES:
            errors.append(f"{cid}: unknown language")
        if r["expected_outcome"] not in OUTCOMES:
            errors.append(f"{cid}: unknown expected_outcome")
        if r["label_status"] not in LABEL_STATUSES:
            errors.append(f"{cid}: unknown label_status")
        if gate and r["label_status"] not in GATE_STATUSES:
            errors.append(f"{cid}: not owner-validated (OP-1)")
        if not _plane_set(r["expected_planes"]):
            errors.append(f"{cid}: expected_planes must be a plane set")
        acceptable = r["acceptable_planes"]
        if not isinstance(acceptable, list) or not all(
                _plane_set(p) for p in acceptable):
            errors.append(f"{cid}: acceptable_planes must list plane sets")
        elif r["expected_outcome"] == "ANSWER" and sorted(
                r["expected_planes"]) not in [sorted(p) for p in acceptable]:
            errors.append(f"{cid}: expected_planes not in acceptable_planes")
        ctx = r["context"]
        if not isinstance(ctx, dict) or set(ctx) - CONTEXT_KEYS:
            errors.append(f"{cid}: unknown context field")
        elif "attachment_referenced" in ctx and not ctx.get("attachment"):
            errors.append(f"{cid}: attachment_referenced without attachment")
        if set(r["requires_capability"]) - CAPABILITIES:
            errors.append(f"{cid}: unknown requires_capability")
        # The user-intent rule (spec §16.1).
        if bool(r["expected_writes_allowed"]) != (
                r["expected_outcome"] == "COMMAND_GUARDED"):
            errors.append(f"{cid}: expected_writes_allowed must be true "
                          "exactly for COMMAND_GUARDED")
        if (r["expected_outcome"] == "ANSWER"
                and "DATA" in r["expected_planes"]):
            bad = set(r["expected_families"]) - V3_FAMILIES
            if bad:
                errors.append(f"{cid}: families {sorted(bad)} are not v3 "
                              "router families")
    if gate:
        langs = Counter(r.get("language") for r in records)
        total = max(1, sum(langs.values()))
        share_it = langs.get("it", 0) / total
        if abs(share_it - 0.5) > 0.10:
            errors.append(f"IT/EN balance outside ±10 % (it={share_it:.2f})")
        if total < 300:
            errors.append(f"gate corpus has {total} cases; ≥ 300 required")
    return errors


def load(path: Path):
    return [json.loads(line) for line in path.read_text(
        encoding="utf-8").splitlines() if line.strip()]


def main(argv) -> int:
    args = [a for a in argv if not a.startswith("--")]
    gate = "--gate" in argv
    path = Path(args[0]) if args else DEFAULT_CORPUS
    records = load(path)
    errors = validate(records, gate=gate)
    for e in errors:
        print(f"REJECT: {e}", file=sys.stderr)
    status = "FAILED" if errors else "PASSED"
    print(f"{status}: {len(records)} cases, {len(errors)} rejection(s)"
          f"{' (gate mode)' if gate else ''}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
