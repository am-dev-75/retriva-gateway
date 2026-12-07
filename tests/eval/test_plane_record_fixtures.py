# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 4, tasks 4.1-4.2 (OP-1, OP-18): applying the owner's
review to the corpus and recording router fixtures.  Everything is offline:
the Core transport is a fake, and the live mode is refused without its
cost bound."""

from __future__ import annotations

import asyncio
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
        f"_plane_tool_{name}", TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


apply_mod = _load("apply_owner_decisions")
record_mod = _load("record_fixtures")
replay_mod = _load("replay")
validate_corpus = _load("validate_corpus")


@pytest.fixture(scope="module")
def seed():
    return validate_corpus.load(validate_corpus.DEFAULT_CORPUS)


def case(seed, case_id):
    return next(r for r in seed if r["case_id"] == case_id)


# --- 4.1: applying the owner's decisions ---------------------------------------------------

def test_accept_validates_and_reject_drops(seed):
    rec = case(seed, "s050_kb_001_it")
    assert apply_mod.apply_one(rec, {"status": "accept"})["label_status"] \
        == "OWNER_VALIDATED"
    assert apply_mod.apply_one(rec, {"status": "reject"})["label_status"] \
        == "OWNER_REJECTED"
    assert rec["label_status"] == "PROPOSED_AWAITING_OWNER_VALIDATION"


def test_edit_replaces_the_label_and_keeps_the_original_wording(seed):
    rec = case(seed, "s050_dr_016_en")
    edited = apply_mod.apply_one(rec, {
        "status": "edit", "source": "DATA", "outcome": "ANSWER",
        "writes": False, "note": "What is the current grace period?"})
    assert edited["label_status"] == "OWNER_EDITED"
    assert edited["text"] == "What is the current grace period?"
    assert rec["text"] in edited["note"]


def test_an_edit_without_wording_leaves_the_text(seed):
    rec = case(seed, "s050_dr_012_it")
    edited = apply_mod.apply_one(rec, {
        "status": "edit", "source": "DATA", "outcome": "ANSWER",
        "writes": False, "note": ""})
    assert edited["text"] == rec["text"]


def test_source_edit_changes_the_planes(seed):
    rec = case(seed, "s050_dr_016_en")
    edited = apply_mod.apply_one(rec, {
        "status": "edit", "source": "DATA+KB", "outcome": "ANSWER",
        "writes": False, "note": ""})
    assert sorted(edited["expected_planes"]) == ["DATA", "KB"]
    assert sorted(edited["acceptable_planes"][0]) == ["DATA", "KB"]
    assert validate_corpus.validate([edited]) == []


def test_a_conflicting_edit_is_reported_not_repaired(seed):
    """A change request that is not COMMAND_GUARDED breaks the validator
    rule; the case stays proposed and is listed for the owner."""
    records, report = apply_mod.apply_all(seed, {
        "s050_wr_032_en": {"status": "edit", "source": "DATA",
                           "outcome": "CLARIFY", "writes": True,
                           "note": ""}})
    kept = next(r for r in records if r["case_id"] == "s050_wr_032_en")
    assert kept["label_status"] == "PROPOSED_AWAITING_OWNER_VALIDATION"
    assert kept["expected_writes_allowed"] is False         # untouched
    assert report["conflicts"][0][0] == "s050_wr_032_en"


def test_no_decision_means_no_change(seed):
    records, report = apply_mod.apply_all(seed, {})
    assert records == seed
    assert report["statuses"] == {"PROPOSED_AWAITING_OWNER_VALIDATION": 212}


def test_unknown_decisions_are_reported(seed):
    _, report = apply_mod.apply_all(seed, {"s050_nope_001_it": {
        "status": "accept"}})
    assert report["unknown_decisions"] == ["s050_nope_001_it"]


def test_the_working_corpus_validates_but_is_not_a_gate_corpus():
    corpus = validate_corpus.load(TOOLS / "corpus-v1.jsonl")
    assert validate_corpus.validate(corpus) == []
    gate = validate_corpus.validate(corpus, gate=True)
    assert any("not owner-validated" in e for e in gate)     # 72 pending
    assert any("≥ 300" in e or ">= 300" in e or "300" in e for e in gate)


# --- 4.2: recording ----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def planned():
    corpus = validate_corpus.load(TOOLS / "corpus-v1.jsonl")
    return record_mod.plan(corpus)


@pytest.fixture(scope="module")
def catalog():
    from retriva_gateway.agent.tools import build_default_tool_registry
    from retriva_gateway.config import settings
    from retriva_gateway.core.routing.catalog_v3 import build_catalog_v3
    before = settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED
    settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED = True
    try:
        return build_catalog_v3(build_default_tool_registry())
    finally:
        settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED = before


def test_only_validated_router_cases_are_planned(planned):
    assert planned
    for case_, _, path in planned:
        assert case_["label_status"] in validate_corpus.GATE_STATUSES
        assert path in ("auto", "attachment")


def test_commands_and_streaming_make_no_call(planned):
    ids = {c["case_id"] for c, _, _ in planned}
    corpus = {c["case_id"]: c for c in validate_corpus.load(
        TOOLS / "corpus-v1.jsonl")}
    for case_id in ids:
        assert not (corpus[case_id].get("context") or {}).get("stream")


class FakeTransport:
    def __init__(self, fail_on=()):
        self.requests = []
        self.fail_on = set(fail_on)

    async def classify(self, request):
        self.requests.append(request)
        if len(self.requests) in self.fail_on:
            raise record_mod.r3.RouterV3Error("router_timeout")
        return {"schema_version": "3", "prompt_version": "3",
                "planes": ["KB"], "families": [], "confidence": 0.9,
                "write_requested": False, "attachment_referenced": False,
                "clarify": False, "clarify_reason": None,
                "language": "en", "reason_codes": []}


def run(planned, catalog, transport, max_calls):
    return asyncio.run(record_mod.record(planned, catalog, transport,
                                         max_calls=max_calls))


def test_one_call_per_case_and_the_cost_bound(planned, catalog):
    transport = FakeTransport()
    lines, calls = run(planned, catalog, transport, max_calls=5)
    assert calls == 5 and len(transport.requests) == 5
    assert len({l["case_id"] for l in lines}) == 5
    transport = FakeTransport()
    lines, calls = run(planned, catalog, transport, max_calls=10_000)
    assert calls == len(planned) == len(transport.requests)


def test_requests_are_the_closed_v3_request(planned, catalog):
    transport = FakeTransport()
    run(planned, catalog, transport, max_calls=3)
    for request in transport.requests:
        assert set(request) == {
            "schema_version", "prompt_id", "prompt_version", "message",
            "hints", "catalog", "purpose", "correlation_id"}
        assert request["correlation_id"].startswith("rec-")


def test_failures_are_recorded_not_raised(planned, catalog):
    lines, calls = run(planned, catalog, FakeTransport(fail_on={2}), 4)
    assert calls == 4
    assert lines[1]["failure"] == "router_timeout"
    assert "decision" in lines[0] and "latency_ms" in lines[0]


def test_dry_run_touches_no_network_and_writes_nothing(tmp_path, capsys):
    assert record_mod.main(["--out", str(tmp_path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["mode"] == "dry-run" and out["calls_needed"] > 0
    assert list(tmp_path.iterdir()) == []


def test_live_needs_a_cost_bound(tmp_path, capsys):
    assert record_mod.main(["--live", "--out", str(tmp_path)]) == 2
    assert "--max-calls" in capsys.readouterr().err
    assert record_mod.main(["--live", "--max-calls", "3",
                            "--out", str(tmp_path)]) == 2
    assert list(tmp_path.iterdir()) == []              # too few for the plan


def test_a_recording_is_accepted_by_the_replay_until_the_catalog_changes(
        planned, catalog, tmp_path):
    lines, calls = run(planned, catalog, FakeTransport(), max_calls=1000)
    meta = {"catalog_digest": replay_mod.current_catalog_digest()}
    path = tmp_path / record_mod.output_name("a" * 64, catalog.digest)
    path.write_text("".join(json.dumps(x) + "\n" for x in [meta, *lines]),
                    encoding="utf-8")
    assert path.name == f"router-v3-{'a' * 12}-{catalog.digest[:12]}.jsonl"
    assert replay_mod.main(["--fixture", str(path)]) == 0
    stale = tmp_path / "stale.jsonl"
    stale.write_text(json.dumps({"catalog_digest": "0" * 64}) + "\n",
                     encoding="utf-8")
    assert replay_mod.main(["--fixture", str(stale)]) == 2


def test_the_replay_reads_recorded_failures_as_router_failures(
        planned, catalog, tmp_path, capsys):
    """A recording holds failure lines too; the replay serves them as a
    router failure (the read fallback), like a live one."""
    lines, _ = run(planned, catalog, FakeTransport(fail_on={1, 2}), 5)
    assert sum("failure" in line for line in lines) == 2
    meta = {"catalog_digest": replay_mod.current_catalog_digest()}
    path = tmp_path / "with-failures.jsonl"
    path.write_text("".join(json.dumps(x) + "\n" for x in [meta, *lines]),
                    encoding="utf-8")
    assert replay_mod.main(["--fixture", str(path)]) == 0
    report = json.loads(capsys.readouterr().out.split("\n}\n")[0] + "\n}")
    assert report["router_failures"] >= 2
