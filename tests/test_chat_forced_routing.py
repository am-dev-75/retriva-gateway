# Copyright (C) 2026 Andrea Marson (am.dev.75@gmail.com)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""User-facing forced-routing override (WebUI "company database" switch).

The override changes plane selection only.  The deterministic safety layer
runs first and keeps its terminal outcomes; consequential commands keep the
existing command/confirmation semantics; informational turns enter the agent
loop with the read-only admission subset.
"""

import json

import pytest

from retriva_gateway.agent.loop import _execute_tool
from retriva_gateway.agent.tools import ToolContext, ToolDefinition
from retriva_gateway.api.v2.chat import (
    _AGENT_SENTINEL,
    _AgentAdmission,
    _ForcedReadAdmission,
    _run_agent_mode,
)
from retriva_gateway.config import settings
from retriva_gateway.core.models import ChatRequest
from retriva_gateway.core.routing.metrics import (
    reset_routing_metrics_for_tests,
    routing_metrics,
)

INCIDENT_IT = (
    "Sto per approvare il batch ibth_9c8c4f121c6e49d6. Ci sono alcune "
    "aziende la cui Disposition è AMBIGUOUS_MATCH. Pe runa di queste, ad "
    "esempio, la reason è \"name-only match on ASEM; human review required "
    "before any canonical write\". Cosa significa? Perché la disposition "
    "non è CREATE_ORGANIZATION come per le altre?"
)
RAG_QUESTION = "What is the return policy in the documentation?"
COMMIT_COMMAND = "Commit the import batch ibth_9c8c4f121c6e49d6"
CLARIFY_COMMAND = "Esegui il commit del batch ibth_9c8c4f121c6e49d6"


def _request(message: str, *, force: bool = True, stream: bool = False
             ) -> ChatRequest:
    return ChatRequest(
        message=message,
        session_id="session-1",
        tools_enabled=False,
        kb_ids=["cust_0007"],
        stream=stream,
        force_deterministic=force,
    )


def test_request_field_is_optional_and_defaults_false():
    assert ChatRequest(message="hello").force_deterministic is False
    assert ChatRequest(
        message="hello", force_deterministic=True
    ).force_deterministic is True


@pytest.mark.parametrize("mode", ["off", "shadow", "active"])
def test_override_forces_read_only_agent_for_plain_question(mode, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", mode)
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    outcome = _run_agent_mode(_request(RAG_QUESTION), "corr")
    assert isinstance(outcome, _ForcedReadAdmission)
    assert outcome.admission == "READ_ARTIFACT"


@pytest.mark.parametrize("mode", ["off", "shadow", "active"])
def test_override_preserves_terminal_safety_clarification(mode, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", mode)
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    outcome = _run_agent_mode(_request(CLARIFY_COMMAND), "corr")
    # A deterministic guard/veto terminal outcome is returned as the
    # existing clarification, never converted into an agent turn.
    assert not isinstance(outcome, _ForcedReadAdmission)
    assert outcome is not _AGENT_SENTINEL
    assert not isinstance(outcome, _AgentAdmission)
    body = json.loads(outcome.body)
    assert body["role"] == "assistant"
    assert body["citations"] == []
    assert body["content"]


def test_override_keeps_consequential_command_on_normal_path(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "active")
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    outcome = _run_agent_mode(_request(COMMIT_COMMAND), "corr")
    # The write command is NOT downgraded to the read-only subset: it
    # keeps the established agent command/confirmation semantics.
    assert isinstance(outcome, _AgentAdmission)
    assert not isinstance(outcome, _ForcedReadAdmission)
    assert outcome.claimed is None


def test_flag_absent_keeps_current_behavior(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "off")
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    assert _run_agent_mode(_request(RAG_QUESTION, force=False),
                           "corr") is None
    # The incident question is informational in the active pipeline
    # (out of the semantic band) and stays on RAG when the flag is absent.
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "active")
    assert _run_agent_mode(_request(INCIDENT_IT, force=False),
                           "corr") is None


def test_override_emits_content_free_metric(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "active")
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    metrics = reset_routing_metrics_for_tests()
    _run_agent_mode(_request(RAG_QUESTION), "corr")
    counters = routing_metrics().snapshot()["counters"]
    forced = [
        c for c in counters
        if c["metric"] == "routing_decision_total"
        and c["labels"].get("source") == "forced_override"
    ]
    assert forced
    assert forced[0]["labels"]["route"] == "AGENT_LOOP"
    # The snapshot never carries the message or any identifier.
    assert RAG_QUESTION not in json.dumps(metrics.snapshot())


def test_override_streaming_falls_through(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "off")
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    assert _run_agent_mode(_request(RAG_QUESTION, stream=True),
                           "corr") is None


def test_override_off_mode_never_builds_routing_context(monkeypatch):
    import importlib

    chat_mod = importlib.import_module("retriva_gateway.api.v2.chat")
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "off")
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)

    def explode(*args, **kwargs):
        raise AssertionError("mode off built the workflow-context registry")

    monkeypatch.setattr(chat_mod, "_build_routing_context", explode)
    outcome = _run_agent_mode(_request(RAG_QUESTION), "corr")
    assert isinstance(outcome, _ForcedReadAdmission)
    assert outcome.admission == "READ_ARTIFACT"


@pytest.mark.asyncio
async def test_chat_dispatch_uses_read_only_admission(monkeypatch):
    import importlib
    from unittest.mock import AsyncMock

    from fastapi.responses import JSONResponse

    chat_mod = importlib.import_module("retriva_gateway.api.v2.chat")
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "active")
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    fake = AsyncMock(return_value=JSONResponse(content={"ok": True}))
    monkeypatch.setattr(chat_mod, "_agent_chat", fake)

    response = await chat_mod.chat(_request(RAG_QUESTION))
    assert response.status_code == 200
    fake.assert_awaited_once()
    # Spec 050 D-32: a typed read admission, not "not destructive".
    assert fake.await_args.kwargs.get("admission") == "READ_ARTIFACT"
    assert fake.await_args.kwargs.get("read_only_only") is not True


@pytest.mark.asyncio
async def test_chat_dispatch_write_command_is_not_read_only(monkeypatch):
    import importlib
    from unittest.mock import AsyncMock

    from fastapi.responses import JSONResponse

    chat_mod = importlib.import_module("retriva_gateway.api.v2.chat")
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "active")
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    fake = AsyncMock(return_value=JSONResponse(content={"ok": True}))
    monkeypatch.setattr(chat_mod, "_agent_chat", fake)

    response = await chat_mod.chat(_request(COMMIT_COMMAND))
    assert response.status_code == 200
    fake.assert_awaited_once()
    assert fake.await_args.kwargs.get("read_only_only") is not True
    assert fake.await_args.kwargs.get("admission") is None


@pytest.mark.asyncio
async def test_read_only_admission_blocks_destructive_tool():
    calls = []

    async def execute(args, ctx):
        calls.append(args)
        return {"ok": True}

    tool = ToolDefinition(
        name="destructive_probe",
        description="test-only destructive tool",
        parameters={"type": "object", "properties": {},
                    "required": []},
        execute=execute,
        effect="STATE_CHANGE",
        destructive=True,
    )
    ctx = ToolContext(session_id="s", kb_id="default",
                      correlation_id="corr", user_message="commit")
    result = await _execute_tool(
        tool, {"args": {}}, ctx, tool_timeout=1.0, read_only_only=True)
    assert result["error"]["code"] == "tool_not_allowed"
    assert calls == []


# ---------------------------------------------------------------------------
# Spec 040 addendum 2026-11-11 — pure adjacent ambiguity is non-terminal
# ---------------------------------------------------------------------------

INCIDENT_CLASS_IT = (
    "L'azienda Demo Acme S.r.l. è già stata inclusa in una delle "
    "campagne passate?"
)
INCIDENT_CLASS_EN = (
    "Has Demo Acme S.r.l. already been included in one of the past "
    "campaigns?"
)


def test_incident_class_classification_is_pinned():
    """Synthetic reproduction of the production incident class.

    Pins the engine's closed classification so a future vocabulary or
    taxonomy change cannot silently move this turn out of the amended
    predicate.
    """
    from retriva_gateway.core.routing.clarifications import (
        build_clarification,
    )
    from retriva_gateway.core.routing.pipeline import route_non_streaming

    routed = route_non_streaming(INCIDENT_CLASS_IT)
    decision = routed.decision
    assert decision.intent.value == "CLARIFICATION_REQUIRED"
    assert {r.value for r in decision.reason_codes} == {
        "NO_DETERMINISTIC_MATCH", "WORKFLOW_ADJACENT"}
    assert {f.value for f in routed.engine_result.families} == {
        "CAMPAIGN"}
    assert routed.route.value == "CLARIFY"
    text = build_clarification(
        routed.engine_result, tuple(decision.reason_codes), language="it")
    assert text == (
        "Vuoi una panoramica del monitoraggio campagne, oppure vuoi "
        "analizzare il pubblico di una campagna?")


@pytest.mark.parametrize("mode", ["off", "shadow", "active"])
@pytest.mark.parametrize("message", [INCIDENT_CLASS_IT, INCIDENT_CLASS_EN])
def test_incident_class_enters_read_only_agent(mode, message, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", mode)
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    outcome = _run_agent_mode(_request(message), "corr")
    assert isinstance(outcome, _ForcedReadAdmission)
    assert outcome.admission == "READ_ARTIFACT"


@pytest.mark.parametrize("message", [
    "Commit the batch.",
    "Commit the import batch.",
    "Commit the import batch ibth_9c8c4f121c6e49d6 and show the "
    "campaign history",
    "Deactivate the ACP version acpver_123.",
    "Conferma",
])
def test_safety_terminal_classes_stay_terminal(message, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "active")
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    outcome = _run_agent_mode(_request(message), "corr")
    assert not isinstance(outcome, _ForcedReadAdmission)
    assert outcome is not _AGENT_SENTINEL
    assert not isinstance(outcome, _AgentAdmission)
    body = json.loads(outcome.body)
    assert body["role"] == "assistant"
    assert body["content"]


def test_incident_class_with_flag_absent_stays_on_deterministic_path(
        monkeypatch):
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "active")
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    outcome = _run_agent_mode(_request(INCIDENT_CLASS_IT, force=False),
                              "corr")
    # Switch OFF: the same question still clarifies (Spec 040 Phase C/D
    # concern, explicitly out of scope for the forced-override fix).
    assert not isinstance(outcome, _ForcedReadAdmission)
    assert outcome is not _AGENT_SENTINEL
    body = json.loads(outcome.body)
    assert body["role"] == "assistant"
    assert body["content"]


def test_incident_class_streaming_falls_through(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", "active")
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    assert _run_agent_mode(
        _request(INCIDENT_CLASS_IT, stream=True), "corr") is None



# ---------------------------------------------------------------------------
# Spec 050 Phase 1, task 1.3 (D-32, D-35, OP-22, OP-26): typed admissions
# on the forced and v2 FAMILY paths.
# ---------------------------------------------------------------------------

from retriva_gateway.agent.tool_effects import Admission, admitted_names  # noqa: E402
from retriva_gateway.agent.tools import build_default_tool_registry  # noqa: E402


def _forced(message, monkeypatch, mode="active"):
    monkeypatch.setattr(settings, "AGENT_INTENT_ROUTER_MODE", mode)
    monkeypatch.setattr(settings, "AGENT_TOOLS_ENABLED", True)
    return _run_agent_mode(_request(message), "corr")


@pytest.mark.parametrize("message, admission", [
    # vetoed (negated / hypothetical / quoted): PURE_READ
    ("Non creare la campagna 2026-ZERO-EU, dimmi solo se esiste già",
     "PURE_READ"),
    ("E se committassimo il batch batch_7?", "PURE_READ"),
    ('Scrivi "approva acpver_123" nel documento', "PURE_READ"),
    # T1b-read (status / count): READ_ARTIFACT
    ("Quante campagne abbiamo fatto nel 2025?", "READ_ARTIFACT"),
    # T1b-workflow: today's admission is kept (addendum item 4)
    ("Crea la campagna 2026-ZERO-EU", "NON_DESTRUCTIVE"),
    # adjacent ambiguity (2026-11-11 addendum) and informational
    ("Le aziende del file sono già state incluse in campagne passate?",
     "READ_ARTIFACT"),
    ("Spiegami come funziona il grace period", "READ_ARTIFACT"),
    # Revision 4 (W-2): a read followed by a workflow command keeps the
    # command's admission in either order; (W-3) a job-status read is
    # read-only.
    ("Mostra lo stato della campagna 2026-ZERO-EU e crea la campagna "
     "2026-ONE", "NON_DESTRUCTIVE"),
    ("Crea la campagna 2026-ONE e mostra lo stato della campagna "
     "2026-ZERO-EU", "NON_DESTRUCTIVE"),
    ("Show the grace policy and draft a new grace policy with 90 days",
     "NON_DESTRUCTIVE"),
    ("Check the eligibility of ACME and create campaign 2026-Y",
     "NON_DESTRUCTIVE"),
    ("Show me the enrichment job ench_5", "READ_ARTIFACT"),
])
def test_forced_turn_gets_its_typed_admission(message, admission,
                                              monkeypatch):
    outcome = _forced(message, monkeypatch)
    assert isinstance(outcome, _ForcedReadAdmission), message
    assert outcome.admission == admission, message


def test_forced_negated_create_has_no_create_campaign(monkeypatch):
    outcome = _forced(
        "Non creare la campagna 2026-ZERO-EU, dimmi solo se esiste già",
        monkeypatch)
    names = admitted_names(build_default_tool_registry(), outcome.admission)
    assert "create_campaign" not in names
    assert "get_campaign" in names
    # Before Spec 050 the same turn was served "not destructive", which
    # admitted create_campaign.
    assert "create_campaign" in admitted_names(
        build_default_tool_registry(), Admission.NON_DESTRUCTIVE)


def test_v2_family_turn_cannot_call_mark_company_addressed():
    names = admitted_names(build_default_tool_registry(),
                           Admission.READ_ARTIFACT)
    for tool in ("mark_company_addressed", "create_campaign",
                 "approve_campaign_audience", "generate_acp",
                 "qualify_candidates", "stage_campaign_company_list_attachment"):
        assert tool not in names, tool


@pytest.mark.asyncio
async def test_v2_family_path_passes_read_artifact(monkeypatch):
    import importlib
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from fastapi.responses import JSONResponse

    chat_mod = importlib.import_module("retriva_gateway.api.v2.chat")
    fake = AsyncMock(return_value=JSONResponse(content={"ok": True}))
    monkeypatch.setattr(chat_mod, "_agent_chat", fake)
    source = __import__("inspect").getsource(chat_mod._resolve_semantic)
    assert "admission=_family_admission()" in source
    assert "read_only_only=True" not in source
    # Flag off: READ_ARTIFACT (D-32); on: PROPOSE (Spec 050 revision 6).
    from retriva_gateway.config import settings as _settings
    monkeypatch.setattr(_settings, "CHANGE_SETS_ENABLED", False)
    assert chat_mod._family_admission() == Admission.READ_ARTIFACT.value
    monkeypatch.setattr(_settings, "CHANGE_SETS_ENABLED", True)
    assert chat_mod._family_admission() == Admission.PROPOSE.value


@pytest.mark.parametrize("admission", [Admission.READ_ARTIFACT])
def test_export_reachable_on_v2_family_and_forced_paths(admission):
    # OP-26: the Excel export (SESSION_ARTIFACT) stays callable on read
    # paths; it is not callable on PURE_READ (vetoed) turns.
    reg = build_default_tool_registry()
    assert "export_campaign_companies" in admitted_names(reg, admission)
    assert "export_campaign_companies" not in admitted_names(
        reg, Admission.PURE_READ)


def test_write_reachability_table(monkeypatch):
    """Spec 050 §8.2: every STATE_CHANGE, STAGING and PAID_COMPUTE tool is
    reachable only at NON_DESTRUCTIVE or FULL admission, i.e. on the T1
    (T1a / T1b-workflow), T2 and attachment routes, never on a routed read
    path (PURE_READ, READ_ARTIFACT)."""
    for flag in (False, True):
        monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED",
                            flag)
        reg = build_default_tool_registry()
        writes = {n for n in reg.names()
                  if reg.get(n).effect in ("STATE_CHANGE", "STAGING",
                                           "PAID_COMPUTE")}
        read_paths = (admitted_names(reg, Admission.PURE_READ)
                      | admitted_names(reg, Admission.READ_ARTIFACT))
        assert not writes & read_paths
        full = admitted_names(reg, Admission.FULL)
        non_destructive = admitted_names(reg, Admission.NON_DESTRUCTIVE)
        table = {n: ("FULL" if n not in non_destructive
                     else "NON_DESTRUCTIVE+FULL") for n in sorted(writes)}
        assert set(table) == writes and writes <= full
        # destructive tools only at FULL (T1a / T2 / attachment)
        for n, levels in table.items():
            assert (levels == "FULL") is reg.get(n).destructive, n


def test_forced_consequential_candidate_still_clarifies(monkeypatch):
    # The D-29 demotion of CONSEQUENTIAL_CANDIDATE is a flagged v3 /
    # plane-hint behavior (Phase 2), not one of the unflagged Phase 1
    # changes: on today's forced path it stays the terminal clarification.
    outcome = _forced("approva", monkeypatch)
    assert not isinstance(outcome, _ForcedReadAdmission)
    assert json.loads(outcome.body)["content"]
