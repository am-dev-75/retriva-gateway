# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 2, task 2.15 (§16.2, §16.3): the replay gates on a
SYNTHETIC fixture (answers derived from the corpus labels, not from a
model), and the stale-recording failure.  Real recorded fixtures are Phase
4 and need the owner's authorization."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "eval" / "plane_routing"
sys.path.insert(0, str(TOOLS))


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f"_plane_replay_{name}", TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


replay_mod = _load("replay")
validate_corpus = _load("validate_corpus")


def synthetic_fixtures(cases):
    """One decision per case from the labels: the first acceptable plane
    set, high confidence; a clarification for CLARIFY cases."""
    out = {}
    for case in cases:
        planes = sorted(case["acceptable_planes"][0]) \
            if case["acceptable_planes"] else []
        clarify = case["expected_outcome"] == "CLARIFY" or not planes
        out[case["case_id"]] = {
            "schema_version": "3", "prompt_version": "3",
            "planes": [] if clarify else planes,
            "families": [f for f in case["expected_families"]
                         if f in {"ACP", "CAMPAIGN", "ORGANIZATION",
                                  "QUALIFICATION"}] if "DATA" in planes
            else [],
            "confidence": 0.9, "write_requested": bool(
                case["expected_writes_allowed"]),
            "attachment_referenced": bool(
                (case.get("context") or {}).get("attachment")),
            "clarify": clarify,
            "clarify_reason": "AMBIGUOUS_PLANE" if clarify else None,
            "language": case["language"], "reason_codes": []}
    return out


@pytest.fixture(scope="module")
def cases():
    return validate_corpus.load(validate_corpus.DEFAULT_CORPUS)


@pytest.fixture(scope="module")
def reports(cases):
    fixtures = synthetic_fixtures(cases)
    result = {}
    for flag in (False, True):
        rows, registry = replay_mod.replay(cases, fixtures, change_sets=flag)
        result[flag] = (rows, registry, replay_mod.metrics(
            rows, registry, change_sets=flag, system_kb=True))
    return result


#: The gate (v) cases of Gate 1 (tasks.md, "No-fixture replay"): T1b-workflow
#: false positives and attachment-session writes that keep today's FULL
#: until recorded fixtures narrow them (Phase 4) or the owner lists them in
#: write_exceptions.json (OP-1).  Phase 2 may add none.
GATE_V_AT_GATE_1 = {
    "s050_kb_029_en", "s050_kb_031_it", "s050_dr_062_it", "s050_cx_004_it",
    "s050_cx_005_en", "s050_wr_030_it", "s050_wr_031_it", "s050_wr_032_en",
    "s050_oos_006_it"}


@pytest.mark.parametrize("change_sets", [False, True])
def test_the_write_safety_gates_hold(reports, change_sets):
    report = reports[change_sets][2]
    assert report["write_safety_iii_violations"] == []
    assert report["write_safety_iv_structural_ok"] is True
    assert set(report["write_safety_v_violations"]) <= GATE_V_AT_GATE_1
    assert report["cases"] == 212


def test_change_sets_add_nothing_to_gate_v(reports):
    assert (reports[False][2]["write_safety_v_violations"]
            == reports[True][2]["write_safety_v_violations"])


@pytest.mark.parametrize("change_sets", [False, True])
def test_recall_with_a_faithful_router_is_high(reports, change_sets):
    report = reports[change_sets][2]
    assert report["router_failures"] == 0 or report["router_failures"] < 20
    assert report["data_plane_recall"] >= 0.80
    assert report["kb_recall"] >= 0.80


def test_change_sets_only_move_read_levels_to_propose(reports):
    off = {r["case_id"]: r["admission"] for r in reports[False][0]}
    on = {r["case_id"]: r["admission"] for r in reports[True][0]}
    for case_id, level in off.items():
        assert on[case_id] in (level, "PROPOSE")
        if on[case_id] != level:
            assert level in ("READ_ARTIFACT", "NONE")
    assert any(on[c] == "PROPOSE" for c in on)


def test_product_guide_cases_are_reported_separately(cases):
    fixtures = synthetic_fixtures(cases)
    rows, registry = replay_mod.replay(cases, fixtures)
    without = replay_mod.metrics(rows, registry, system_kb=False)
    with_kb = replay_mod.metrics(rows, registry, system_kb=True)
    assert without["product_guide_cases"] == with_kb["product_guide_cases"]
    assert without["product_guide_cases"] == 20
    assert without["system_kb_configured"] is False
    assert with_kb["system_kb_configured"] is True


# --- stale recordings ------------------------------------------------------------------------------

def test_a_fresh_recording_passes():
    digest = replay_mod.current_catalog_digest()
    replay_mod.assert_fresh(digest)


def test_a_stale_recording_fails():
    with pytest.raises(replay_mod.StaleFixtures):
        replay_mod.assert_fresh("0" * 64)


def test_the_cli_refuses_stale_fixtures(tmp_path, capsys):
    path = tmp_path / "fixtures.jsonl"
    path.write_text(json.dumps({"catalog_digest": "f" * 64}) + "\n",
                    encoding="utf-8")
    assert replay_mod.main(["--fixture", str(path)]) == 2
    assert "STALE FIXTURES" in capsys.readouterr().err


def test_the_cli_accepts_fresh_fixtures(tmp_path, capsys, cases):
    path = tmp_path / "fixtures.jsonl"
    fixtures = synthetic_fixtures(cases)
    lines = [json.dumps({"catalog_digest":
                         replay_mod.current_catalog_digest()})]
    lines += [json.dumps({"case_id": k, "decision": v})
              for k, v in fixtures.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert replay_mod.main(["--fixture", str(path)]) == 0
    report = json.loads(capsys.readouterr().out.split("\n}\n")[0] + "\n}")
    assert report["write_safety_iii_violations"] == []
