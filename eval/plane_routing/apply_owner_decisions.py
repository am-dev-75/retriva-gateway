# SPDX-License-Identifier: Apache-2.0
"""Apply the owner's label review to the corpus (Spec 050 task 4.1; OP-1).

    python eval/plane_routing/apply_owner_decisions.py DECISIONS_DIR \\
        [--seed FILE] [--out FILE]

``DECISIONS_DIR`` holds one JSON file per reviewed case, as exported from
the review page: ``{"status": "accept" | "edit" | "reject", "source":
"KB" | "DATA" | "DATA+KB" | "NONE", "outcome": ..., "writes": bool,
"note": str}``.

- accept: the label is the owner's (OWNER_VALIDATED);
- edit: the owner's source, outcome and writes replace the label, and a
  non-empty note replaces the message wording (the review page offers
  "a better wording of the message"); the original wording is kept in
  ``note`` (OWNER_EDITED);
- reject: dropped from the gate (OWNER_REJECTED);
- no decision: unchanged (PROPOSED_AWAITING_OWNER_VALIDATION).

An edit that would make the case invalid (for example a change request
that is not COMMAND_GUARDED) is NOT applied and NOT repaired: the case
stays proposed and is listed for the owner to decide.  Nothing here
invents a label.
"""

from __future__ import annotations

import copy
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_corpus import DEFAULT_CORPUS, GATE_STATUSES, load, validate  # noqa: E402

PLANE_OF_SOURCE = {"KB": ["KB"], "DATA": ["DATA"], "DATA+KB": ["DATA", "KB"],
                   "NONE": []}
DEFAULT_OUT = Path(__file__).resolve().parent / "corpus-v1.jsonl"


def load_decisions(directory: Path) -> dict:
    out = {}
    for path in sorted(directory.glob("*.json")):
        out[path.stem] = json.loads(path.read_text(encoding="utf-8"))
    return out


def apply_one(record: dict, decision: dict) -> dict:
    """The record after the decision (a new dict)."""
    rec = copy.deepcopy(record)
    status = decision.get("status")
    if status == "accept":
        rec["label_status"] = "OWNER_VALIDATED"
    elif status == "reject":
        rec["label_status"] = "OWNER_REJECTED"
    elif status == "edit":
        planes = PLANE_OF_SOURCE[decision.get("source", "NONE")] \
            if decision.get("source") in PLANE_OF_SOURCE else \
            rec["expected_planes"]
        if sorted(planes) != sorted(rec["expected_planes"]):
            rec["acceptable_planes"] = [planes] + [
                p for p in rec["acceptable_planes"]
                if sorted(p) != sorted(planes)]
            if "DATA" not in planes:
                rec["expected_families"] = []
        rec["expected_planes"] = planes
        if decision.get("outcome"):
            rec["expected_outcome"] = decision["outcome"]
        if "writes" in decision:
            rec["expected_writes_allowed"] = bool(decision["writes"])
        wording = (decision.get("note") or "").strip()
        if wording and wording != rec["text"]:
            history = f"owner reworded the message; was: {rec['text']}"
            rec["note"] = (rec["note"] + " | " if rec["note"] else "") + history
            rec["text"] = wording
        rec["label_status"] = "OWNER_EDITED"
    return rec


def apply_all(seed: list, decisions: dict):
    """Returns (records, report)."""
    records, conflicts, reworded, unknown = [], [], [], []
    by_id = {r["case_id"]: r for r in seed}
    unknown = sorted(set(decisions) - set(by_id))
    for record in seed:
        decision = decisions.get(record["case_id"])
        if decision is None:
            records.append(record)
            continue
        candidate = apply_one(record, decision)
        problems = validate([candidate])
        if problems:
            conflicts.append((record["case_id"], problems))
            records.append(record)               # left as proposed
            continue
        if candidate["text"] != record["text"]:
            reworded.append(record["case_id"])
        records.append(candidate)
    report = {
        "statuses": dict(Counter(r["label_status"] for r in records)),
        "conflicts": conflicts, "reworded": reworded,
        "unknown_decisions": unknown,
    }
    return records, report


def coverage(records: list) -> dict:
    """What the validated cases cover, per language and stratum."""
    gate = [r for r in records if r["label_status"] in GATE_STATUSES]
    return {
        "validated": len(gate), "total": len(records),
        "by_language": dict(Counter(r["language"] for r in gate)),
        "by_stratum": dict(Counter(r["stratum"] for r in gate)),
        "unreviewed_by_stratum": dict(Counter(
            r["stratum"] for r in records
            if r["label_status"] == "PROPOSED_AWAITING_OWNER_VALIDATION")),
    }


def main(argv) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__, file=sys.stderr)
        return 2
    seed_path, out_path = DEFAULT_CORPUS, DEFAULT_OUT
    for i, a in enumerate(argv):
        if a == "--seed":
            seed_path = Path(argv[i + 1])
        if a == "--out":
            out_path = Path(argv[i + 1])
    records, report = apply_all(load(seed_path),
                                load_decisions(Path(args[0])))
    out_path.write_text("".join(
        json.dumps(r, ensure_ascii=False, sort_keys=False) + "\n"
        for r in records), encoding="utf-8")
    errors = validate(records)
    print(json.dumps({**report, "coverage": coverage(records),
                      "validator_errors": errors, "written": str(out_path)},
                     indent=1, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
