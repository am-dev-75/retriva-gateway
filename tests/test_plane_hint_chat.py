# SPDX-License-Identifier: Apache-2.0
"""Spec 050 Phase 2 (§10.1-§10.4; D-15, D-16, D-17): the typed plane
preference on the chat endpoint.  ``kb`` answers from the documents,
``data`` is the company-database plane, the legacy ``force_deterministic``
is its alias, attachment turns are judged by the safety layer, and
streaming passes the gate first.  Core is stubbed."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from retriva_gateway.api.v2 import chat as chat_mod
from retriva_gateway.api.v2.chat import (
    _AGENT_SENTINEL,
    _ForcedReadAdmission,
    _run_agent_mode,
)
from retriva_gateway.config import settings
from retriva_gateway.core.models import ChatRequest
from retriva_gateway.main import app

client = TestClient(app)

QUESTION = "What is the return policy in the documentation?"
COUNT = "Quante campagne abbiamo fatto nel 2025?"
COMMAND = "Approva la versione ACP acpver_123."
NEGATED = "Non attivare acpver_2."
IMPORT_CMD = "Commit the import batch ibth_9c8c4f121c6e49d6"


@pytest.fixture(autouse=True)
def flags(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "off")
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", True)
    monkeypatch.setattr(settings, "AGENT_PLANE_ROUTER_MODE", "off")
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", False)


def req(message, *, hint=None, force=False, stream=False, attach=False):
    return ChatRequest(
        message=message, plane_hint=hint, force_deterministic=force,
        stream=stream, kb_ids=["cust_0007"],
        session_id="sess_1" if attach else None, tools_enabled=attach)


def run(request, hint="auto"):
    return _run_agent_mode(request, "corr", hint=hint)


def body(response):
    return json.loads(response.body)


# --- kb --------------------------------------------------------------------------

@pytest.mark.parametrize("message", [QUESTION, COUNT])
def test_kb_answers_reads_from_the_documents(message):
    assert run(req(message, hint="kb"), "kb") is None      # Core RAG


@pytest.mark.parametrize("message, needle", [
    (COMMAND, "Automatico"), (IMPORT_CMD, "Auto or Company database")])
def test_kb_never_runs_a_command_and_says_how_to(message, needle):
    out = run(req(message, hint="kb"), "kb")
    assert out is not None and not isinstance(out, _ForcedReadAdmission)
    text = body(out)["content"]
    assert needle in text
    assert "acpver_123" not in text and "ibth_9c8c" not in text   # no echo
    assert body(out)["citations"] == []


# --- data and the alias --------------------------------------------------------------

def test_data_runs_the_loop_at_the_read_admission():
    out = run(req(QUESTION, hint="data"), "data")
    assert isinstance(out, _ForcedReadAdmission)
    assert out.admission == "READ_ARTIFACT"


def test_alias_equals_data_for_every_message():
    for message in (QUESTION, COUNT, COMMAND, NEGATED, IMPORT_CMD):
        explicit = run(req(message, hint="data"), "data")
        alias = run(req(message, force=True), "auto")
        assert type(explicit) is type(alias)
        if isinstance(explicit, _ForcedReadAdmission):
            assert explicit.admission == alias.admission
        elif hasattr(explicit, "body"):
            assert body(explicit)["content"] == body(alias)["content"]


def test_auto_without_attachment_is_todays_path():
    for message in (QUESTION, COUNT, COMMAND):
        with_flag = run(req(message), "auto")
        monkey = settings.AGENT_PLANE_HINT_ENABLED
        settings.AGENT_PLANE_HINT_ENABLED = False
        try:
            without = run(req(message), "auto")
        finally:
            settings.AGENT_PLANE_HINT_ENABLED = monkey
        assert type(with_flag) is type(without)


# --- 422 and the flag -----------------------------------------------------------------

def test_conflict_is_a_typed_422():
    resp = client.post("/gateway/chat", json={
        "message": QUESTION, "force_deterministic": True,
        "plane_hint": "kb"})
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "plane_hint_conflict"
    assert QUESTION not in json.dumps(resp.json())


def test_unknown_hint_is_a_422_by_validation():
    resp = client.post("/gateway/chat", json={"message": "x",
                                              "plane_hint": "everything"})
    assert resp.status_code == 422


def test_hint_is_ignored_with_the_flag_off(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", False)
    core = {"id": "m", "choices": [{"message": {"content": "answer"}}],
            "sources": []}
    with patch.object(chat_mod.core_client, "chat_completions",
                      AsyncMock(return_value=core)):
        resp = client.post("/gateway/chat", json={
            "message": QUESTION, "plane_hint": "kb",
            "force_deterministic": True, "kb_ids": ["default"]})
    # No conflict, no hint semantics: the request behaves as today.
    assert resp.status_code != 422
    # ... and the hint changes nothing: the same outcome as without it.
    for message in (QUESTION, COUNT, COMMAND):
        hinted = run(req(message, hint="kb"), "auto")
        plain = run(req(message), "auto")
        assert type(hinted) is type(plain)


# --- streaming ------------------------------------------------------------------------

def test_kb_streaming_passes_the_gate_then_streams_rag():
    assert run(req(QUESTION, hint="kb", stream=True), "kb") is None
    refused = run(req(IMPORT_CMD, hint="kb", stream=True), "kb")
    assert refused.status_code == 409
    assert body(refused)["detail"]["code"] == "workflow_stream_unsupported"
    assert body(refused)["detail"]["reason"] == "streaming_workflow_command"


def test_explicit_data_streaming_is_a_typed_409():
    out = run(req(QUESTION, hint="data", stream=True), "data")
    assert out.status_code == 409
    detail = body(out)["detail"]
    assert detail["code"] == "workflow_stream_unsupported"
    assert detail["reason"] == "plane_hint_data_requires_non_streaming"
    assert detail["retry"]["action"] == "resend_without_stream"
    assert QUESTION not in json.dumps(body(out))


def test_alias_streaming_passes_the_gate_then_streams_rag():
    assert run(req(QUESTION, force=True, stream=True), "auto") is None
    refused = run(req(IMPORT_CMD, force=True, stream=True), "auto")
    assert refused.status_code == 409                  # the gate came first
    assert body(refused)["detail"]["reason"] == "streaming_workflow_command"


def test_unhinted_streaming_is_unchanged():
    assert run(req(QUESTION, stream=True), "auto") is None


# --- attachment turns -------------------------------------------------------------------

def test_attachment_vetoed_turn_is_pure_read():
    out = run(req(NEGATED, attach=True), "auto")
    assert isinstance(out, _ForcedReadAdmission)
    assert out.admission == "PURE_READ"


def test_attachment_command_and_other_turns_keep_full():
    for message in (COMMAND, "Importa il file allegato come storico."):
        assert run(req(message, attach=True), "auto") is _AGENT_SENTINEL


def test_attachment_with_the_kb_hint_answers_from_the_documents():
    assert run(req(QUESTION, hint="kb", attach=True), "kb") is None


def test_attachment_unchanged_with_the_hint_flag_off(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_PLANE_HINT_ENABLED", False)
    assert run(req(NEGATED, attach=True), "auto") is _AGENT_SENTINEL


# --- change sets ---------------------------------------------------------------------------

def test_kb_with_change_sets_still_runs_nothing(monkeypatch):
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", True)
    out = run(req(COMMAND, hint="kb"), "kb")
    assert not isinstance(out, _ForcedReadAdmission)    # a clarification
    assert body(out)["content"]
