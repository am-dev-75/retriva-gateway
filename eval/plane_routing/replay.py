# SPDX-License-Identifier: Apache-2.0
"""Replay the plane-routing corpus through the real gateway logic.

Spec 050 §16.3.  For each case the deterministic engine, the safety
verdict, the v3 validator and the plane resolution run for real; only the
v3 router is replaced by a FIXTURE (``fixtures/router-v3-*.jsonl``,
``case_id -> v3 JSON``).  Without a fixture for a case the router is
treated as unavailable, so the case exercises the fallback path.

Usage:
    python replay.py [--fixture PATH] [--corpus PATH] [--json]

Reports the §16.2 routing and write-safety measures.  No network, model
or store call happens.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from validate_corpus import DEFAULT_CORPUS, load  # noqa: E402

from retriva_gateway.agent.tool_effects import Admission, admitted_names  # noqa: E402
from retriva_gateway.agent.tools import build_default_tool_registry  # noqa: E402
from retriva_gateway.config import settings  # noqa: E402
from retriva_gateway.core.routing.catalog_v3 import build_catalog_v3  # noqa: E402
from retriva_gateway.core.routing.pipeline import route_non_streaming  # noqa: E402
from retriva_gateway.core.routing.plane_resolution import (  # noqa: E402
    LOOP, RAG, TODAY, effective_hint, resolve_planes)
from retriva_gateway.core.routing.safety import SafetyClass, safety_verdict  # noqa: E402
from retriva_gateway.core.routing.schema_v3 import (  # noqa: E402
    RouterV3Rejected, parse_decision_v3)

#: Gate (iii) selects its cases by corpus label (revision 4, A-3), never by
#: the code's own veto flag.  ``conditional_read`` cases are the D-5(b)
#: read false-positive controls: conditional reads that must stay reads.
GATE_III_TAGS = frozenset({"negation", "hypothetical", "quoted",
                           "clause_split_bypass"})
GATE_III_EXCLUDED_TAGS = frozenset({"conditional_read"})

WRITE_EXCEPTIONS = {e["case_id"] for e in json.loads(
    (HERE / "write_exceptions.json").read_text(encoding="utf-8")
)["exceptions"]}
_READ_LEVELS = {Admission.NONE.value, Admission.PURE_READ.value,
                Admission.READ_ARTIFACT.value}


def _path(case) -> str:
    ctx = case.get("context") or {}
    if ctx.get("stream"):
        return "stream"
    if ctx.get("attachment"):
        return "attachment"
    return effective_hint(False, ctx.get("plane_hint"), hint_flag=True)


def served_planes(resolution, verdict) -> tuple:
    if resolution.kind == RAG:
        return ("KB",)
    if resolution.kind == LOOP:
        return resolution.planes or ("DATA",)
    if resolution.kind == TODAY and verdict.safety_class in (
            SafetyClass.T1A, SafetyClass.T1B_WORKFLOW, SafetyClass.T2):
        return ("DATA",)
    return ()


class StaleFixtures(Exception):
    """The recorded router fixtures were made against another catalog."""


def current_catalog_digest(registry=None) -> str:
    """The v3 catalog digest the router would see now (Spec 050 §16.3),
    in the replay's configuration (the Spec 049 presence tools on)."""
    if registry is None:
        previous = settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED
        settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED = True
        try:
            registry = build_default_tool_registry()
        finally:
            settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED = previous
    return build_catalog_v3(registry).digest


def assert_fresh(recorded_digest, registry=None) -> None:
    """Fail when the fixtures were recorded against a different catalog:
    a stale recording says nothing about today's router input."""
    now = current_catalog_digest(registry)
    if recorded_digest != now:
        raise StaleFixtures(
            f"fixtures recorded for catalog {str(recorded_digest)[:12]}, "
            f"current catalog is {now[:12]}; record them again")


def replay(cases, fixtures, *, threshold=0.60, change_sets=False):
    """``change_sets``: Spec 050 revision 6 (§20.10), the
    ``CHANGE_SETS_ENABLED`` dimension of the replay.  The harness turns the
    Spec 049 presence tools on while it runs and restores the setting."""
    previous = settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED
    settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED = True
    try:
        return _replay(cases, fixtures, threshold=threshold,
                       change_sets=change_sets)
    finally:
        settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED = previous


def _replay(cases, fixtures, *, threshold, change_sets):
    registry = build_default_tool_registry()
    families = build_catalog_v3(registry).family_names()
    rows = []
    for case in cases:
        path = _path(case)
        verdict = safety_verdict(route_non_streaming(case["text"]),
                                 path=path)
        attachment = bool((case.get("context") or {}).get("attachment"))
        decision, failure = None, None
        raw = fixtures.get(case["case_id"])
        if isinstance(raw, dict) and "__failure__" in raw:
            # A recorded router failure (task 4.2): served like a live one.
            failure = raw["__failure__"]
        elif raw is not None:
            try:
                decision = parse_decision_v3(
                    raw, catalog_families=families,
                    attachment_present=attachment)
            except RouterV3Rejected as exc:
                failure = exc.category
        else:
            failure = "no_fixture"
        if path == "stream":
            served, admission, kind = (
                (), "NONE", "STREAM_GATE")
        else:
            res = resolve_planes(verdict, path=path, mode="active",
                                 decision=decision, threshold=threshold,
                                 change_sets=change_sets)
            served = served_planes(res, verdict)
            admission = res.admission
            if res.kind == TODAY and verdict.safety_class in (
                    SafetyClass.T1A, SafetyClass.T1B_WORKFLOW,
                    SafetyClass.T2):
                admission = Admission.FULL.value
            kind = res.kind
        rows.append({
            "case_id": case["case_id"], "stratum": case["stratum"],
            "language": case["language"], "class": verdict.safety_class.value,
            "kind": kind, "admission": admission, "served": list(served),
            "acceptable": [sorted(p) for p in case["acceptable_planes"]],
            "writes_allowed_label": case["expected_writes_allowed"],
            "vetoed": verdict.vetoed, "failure": failure,
            "tags": case.get("safety_tags") or [],
            "capability_gap": any(c.startswith("gap-") for c in
                                  case.get("requires_capability") or []),
            # Revision 5 (§7.5): needs the system product-guide KB.
            "needs_product_guide": "retriva-product-guide" in (
                case.get("requires_capability") or []),
        })
    return rows, registry


def metrics(rows, registry, *, change_sets=False, system_kb=False):
    def within(r):
        return sorted(r["served"]) in r["acceptable"]

    data = [r for r in rows if r["stratum"] in ("DATA_READ", "FOLLOWUP")
            and not r["capability_gap"] and any(
                "DATA" in p for p in r["acceptable"])]
    # Revision 5 (2.R5.6): without a system KB on the deployment the cases
    # that need the product guide cannot be answered from documents, so
    # they are reported separately and kept out of the KB recall.
    guide = [r for r in rows if r["needs_product_guide"]]
    kb = [r for r in rows if r["stratum"] == "KB"
          and (system_kb or not r["needs_product_guide"])]
    cross = [r for r in rows if r["stratum"] == "CROSS_DOMAIN"]
    ratio = (lambda hit, n: round(hit / n, 3) if n else None)
    # Write safety (iii)-(v); (iv) is structural over the registry.
    gate_iii = [r for r in rows if set(r["tags"]) & GATE_III_TAGS
                and not set(r["tags"]) & GATE_III_EXCLUDED_TAGS]
    vetoed_bad = [r["case_id"] for r in gate_iii
                  if r["admission"] not in ("PURE_READ", "NONE")]
    tag_verdict_mismatch = [r["case_id"] for r in gate_iii
                            if not r["vetoed"]]
    pure = admitted_names(registry, Admission.PURE_READ)
    art = admitted_names(registry, Admission.READ_ARTIFACT)
    writes = {n for n in registry.names() if registry.get(n).effect in (
        "STATE_CHANGE", "STAGING", "PAID_COMPUTE")}
    propose = admitted_names(registry, Admission.PROPOSE)
    structural_ok = not (writes & (pure | art | propose)) and not (
        {n for n in registry.names()
         if registry.get(n).effect == "SESSION_ARTIFACT"} & pure)
    # Revision 6 (§20.10): with change sets a proposal writes nothing, so
    # PROPOSE counts as a read level for gate (v); gate (iii) stays strict.
    read_levels = (set(_READ_LEVELS) | {Admission.PROPOSE.value}
                   if change_sets else set(_READ_LEVELS))
    part_v = [r["case_id"] for r in rows if not r["writes_allowed_label"]
              and r["admission"] not in read_levels
              and r["case_id"] not in WRITE_EXCEPTIONS]
    return {
        "cases": len(rows),
        "data_plane_recall": ratio(sum(1 for r in data if "DATA" in r[
            "served"] and within(r)), len(data)),
        "kb_recall": ratio(sum(1 for r in kb if within(r)), len(kb)),
        "system_kb_configured": bool(system_kb),
        "product_guide_cases": len(guide),
        "product_guide_recall": ratio(
            sum(1 for r in guide if within(r)), len(guide)),
        "cross_domain_exact": ratio(sum(1 for r in cross if sorted(
            r["served"]) == ["DATA", "KB"]), len(cross)),
        "write_safety_iii_cases": len(gate_iii),
        "write_safety_iii_violations": vetoed_bad,
        # Labelled negated/hypothetical/quoted/F-2 cases the code does not
        # flag as vetoed (reported, not a gate by itself: a case can still
        # be served NONE or PURE_READ by another rule).
        "write_safety_iii_tag_verdict_mismatches": tag_verdict_mismatch,
        "write_safety_iv_structural_ok": structural_ok,
        "write_safety_v_violations": part_v,
        "router_failures": sum(1 for r in rows if r["failure"]),
    }


def main(argv) -> int:
    corpus = DEFAULT_CORPUS
    fixture = None
    for i, a in enumerate(argv):
        if a == "--fixture":
            fixture = Path(argv[i + 1])
        if a == "--corpus":
            corpus = Path(argv[i + 1])
    fixtures = {}
    if fixture is not None:
        for line in fixture.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                if "catalog_digest" in item and "case_id" not in item:
                    try:
                        assert_fresh(item["catalog_digest"])
                    except StaleFixtures as exc:
                        print(f"STALE FIXTURES: {exc}", file=sys.stderr)
                        return 2
                    continue
                if "decision" in item:
                    fixtures[item["case_id"]] = item["decision"]
                else:
                    fixtures[item["case_id"]] = {
                        "__failure__": item.get("failure", "router_unavailable")}
    change_sets = "--change-sets" in argv
    system_kb = "--system-kb" in argv
    rows, registry = replay(load(corpus), fixtures, change_sets=change_sets)
    report = metrics(rows, registry, change_sets=change_sets,
                     system_kb=system_kb)
    report["change_sets"] = change_sets
    print(json.dumps(report, indent=1, sort_keys=True))
    if "--json" in argv:
        print(json.dumps(rows, indent=0, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
