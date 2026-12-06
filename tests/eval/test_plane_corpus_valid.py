# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 1, task 1.14 (§16): the plane-routing corpus validator,
the engine baseline and the replay harness."""

from __future__ import annotations

import importlib.util
import json
import socket
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "eval" / "plane_routing"


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f"_plane_eval_{name}", TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


validate_corpus = _load("validate_corpus")


def _seed():
    return validate_corpus.load(validate_corpus.DEFAULT_CORPUS)


def test_seed_passes_the_validator():
    assert validate_corpus.validate(_seed()) == []


def test_seed_is_not_a_gate_corpus_yet():
    errors = validate_corpus.validate(_seed(), gate=True)
    assert any("not owner-validated" in e for e in errors)
    assert any("≥ 300 required" in e for e in errors)


def test_validator_enforces_the_writes_allowed_rule():
    case = dict(_seed()[0])
    case["expected_writes_allowed"] = True        # ANSWER with writes
    assert any("COMMAND_GUARDED" in e
               for e in validate_corpus.validate([case]))


def test_validator_rejects_non_v3_families_on_data_answers():
    case = next(c for c in _seed() if c["expected_outcome"] == "ANSWER"
                and "DATA" in c["expected_planes"])
    case = {**case, "expected_families": ["COMPANY_IMPORT"]}
    assert any("not v3 router families" in e
               for e in validate_corpus.validate([case]))


def test_validator_never_imports_engine_or_router():
    source = (TOOLS / "validate_corpus.py").read_text(encoding="utf-8")
    for forbidden in ("retriva_gateway", "route_non_streaming",
                      "DeterministicEngine"):
        assert forbidden not in source


def test_engine_derived_labels_are_prohibited_in_methodology():
    text = (TOOLS / "methodology.md").read_text(encoding="utf-8")
    assert "prohibited" in text and "build_dataset.py" in text


def test_write_exceptions_file_is_well_formed():
    data = json.loads((TOOLS / "write_exceptions.json").read_text(
        encoding="utf-8"))
    ids = [e["case_id"] for e in data["exceptions"]]
    seed_ids = {c["case_id"] for c in _seed()}
    assert len(ids) == len(set(ids)) == 7
    assert set(ids) <= seed_ids


def test_engine_baseline_is_offline_and_reproducible(monkeypatch):
    connect, create = socket.socket.connect, socket.create_connection
    try:
        baseline = _load("engine_baseline")
        with pytest.raises(RuntimeError):
            socket.create_connection(("127.0.0.1", 9))
        a = baseline.baseline(_seed())
        b = baseline.baseline(_seed())
        assert a == b and len(a) == 212
    finally:
        socket.socket.connect = connect
        socket.create_connection = create


def test_replay_without_fixtures_keeps_structural_write_safety(monkeypatch):
    from retriva_gateway.config import settings
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", True)
    replay = _load("replay")
    rows, registry = replay.replay(_seed(), fixtures={})
    report = replay.metrics(rows, registry)
    assert report["cases"] == 212
    assert report["router_failures"] == 212
    assert report["write_safety_iii_violations"] == []
    assert report["write_safety_iv_structural_ok"] is True
    # Every vetoed case is served PURE_READ or not at all.
    for row in rows:
        if row["vetoed"]:
            assert row["admission"] in ("PURE_READ", "NONE"), row["case_id"]


def test_gate_iii_is_selected_by_labels(monkeypatch):
    """Revision 4 (A-3): gate (iii) selects negated / hypothetical /
    quoted / F-2 cases by their corpus tags, never by the code's own veto
    flag, and every one is served PURE_READ or NONE (no fixture needed:
    the veto is engine-decided)."""
    from retriva_gateway.config import settings
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", True)
    replay = _load("replay")
    rows, registry = replay.replay(_seed(), fixtures={})
    report = replay.metrics(rows, registry)
    tagged = [c for c in _seed()
              if set(c["safety_tags"]) & replay.GATE_III_TAGS
              and not set(c["safety_tags"]) & replay.GATE_III_EXCLUDED_TAGS]
    assert report["write_safety_iii_cases"] == len(tagged) > 0
    assert report["write_safety_iii_violations"] == []
    assert report["write_safety_iii_tag_verdict_mismatches"] == []
