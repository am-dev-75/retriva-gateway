# SPDX-License-Identifier: Apache-2.0
"""Spec 049 Phase 3 (§8): gateway presence/directory tools, the model-facing
projection, the flag-on prompt variant, the capability cards and the
campaign-passthrough denylist.

``AGENT_CRM_PRESENCE_TOOLS_ENABLED`` defaults to false.  Flag-off
fingerprints below were computed from the pre-Spec-049 source
(retriva-gateway 3233a30, exported with ``git archive``) and must stay
byte-identical.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from retriva_gateway.agent import loop as loop_mod
from retriva_gateway.agent import tools as tools_mod
from retriva_gateway.agent.tools import (
    PRESENCE_PROJECTION_MAX_CHARS,
    ToolContext,
    ToolExecutionError,
    _project_presence_for_model,
    build_default_tool_registry,
)
from retriva_gateway.config import settings
from retriva_gateway.core.routing.cards import (
    catalog_digest,
    derive_cards,
    family_for_tool,
)
from retriva_gateway.core.routing.taxonomy import Topic

HEAD_PROMPT_SHA256 = (
    "913bdd9a89d7494e429c8df8e3b366a2e54eff7d1a089c26d01593487f27f289")
# Re-pinned by Spec 050 revision 4 (W-4): four consequential write tools
# became destructive=True, which is part of the tool fingerprint and of the
# v2 capability-card payload.  Before: tools f2b8d77d…, catalog addd28ba….
HEAD_TOOLS_SHA256 = (
    "67219caeb1440683d83b7839819c594956c0433d38c029364b156b77cded9f46")
HEAD_CATALOG_DIGEST = (
    "be29f67cbb9a074779262e7efcdbb019ca624536f78165b9fcfc98a2cbecdb6a")
NEW_TOOLS = {"check_addressed_history_presence",
             "search_organization_directory"}
SPEC045_STRINGS = ("NOT proven absence", "NOT a canonical eligibility",
                   "would not reflect that", "never call it proof of absence")


@pytest.fixture()
def flag_off(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", False)


@pytest.fixture()
def flag_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", True)


def _ctx(attachments=("att_list",)):
    return ToolContext(session_id="sess_1", kb_id="default",
                       allowed_attachment_ids=list(attachments))


def _tools_fingerprint(registry):
    tools = [registry.get(n) for n in registry.names()]
    return hashlib.sha256(json.dumps(
        [[t.name, t.description, t.parameters, t.destructive]
         for t in tools], sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------------------
# Flag off: byte-identical (D-14)
# ---------------------------------------------------------------------------

def test_flag_defaults_off():
    from retriva_gateway.config import Settings
    assert Settings.model_fields[
        "AGENT_CRM_PRESENCE_TOOLS_ENABLED"].default is False


def test_flag_off_prompt_registry_and_catalog_are_byte_identical(flag_off):
    assert hashlib.sha256(
        loop_mod.AGENT_SYSTEM_PROMPT.encode()).hexdigest() == \
        HEAD_PROMPT_SHA256
    assert loop_mod.agent_system_prompt() is loop_mod.AGENT_SYSTEM_PROMPT
    registry = build_default_tool_registry()
    assert len(registry.names()) == 75
    assert not NEW_TOOLS & set(registry.names())
    assert _tools_fingerprint(registry) == HEAD_TOOLS_SHA256
    assert catalog_digest(derive_cards(registry)) == HEAD_CATALOG_DIGEST


# ---------------------------------------------------------------------------
# Flag on: registry, descriptions, cards
# ---------------------------------------------------------------------------

def test_flag_on_registers_tools_read_only_and_closed(flag_on):
    registry = build_default_tool_registry()
    assert NEW_TOOLS <= set(registry.names())
    order = [t.name for t in tools_mod.build_crm_tools()]
    assert order.index("check_addressed_history_presence") == \
        order.index("resolve_campaign_company_list_attachment") + 1
    assert order.index("search_organization_directory") == \
        order.index("search_organizations") + 1
    for name in NEW_TOOLS:
        tool = registry.get(name)
        assert tool.destructive is False
        assert tool.parameters["additionalProperties"] is False
    entries = registry.get("check_addressed_history_presence").parameters[
        "properties"]["entries"]
    assert entries["maxItems"] == 200
    assert entries["items"]["additionalProperties"] is False
    assert catalog_digest(derive_cards(registry)) != HEAD_CATALOG_DIGEST


def test_flag_on_resolve_and_search_descriptions(flag_on):
    registry = build_default_tool_registry()
    resolve = registry.get("resolve_campaign_company_list_attachment")
    assert "against campaign eligibility or the grace period" not in \
        resolve.description
    assert "call check_addressed_history_presence instead" in \
        resolve.description
    assert "draft-campaign preparation flow (rule 16e)" in \
        resolve.description
    search = registry.get("search_organizations")
    assert search.description.endswith(
        "use search_organization_directory (fuzzy) or "
        "check_addressed_history_presence and report near-misses.")


def test_cards_resolve_new_tools_to_campaign():
    assert family_for_tool("check_addressed_history_presence") == \
        Topic.CAMPAIGN
    assert family_for_tool("search_organization_directory") == \
        Topic.CAMPAIGN


# ---------------------------------------------------------------------------
# Prompt variant (§8.2)
# ---------------------------------------------------------------------------

def test_flag_on_prompt_variant(flag_on):
    variant = loop_mod.agent_system_prompt()
    assert variant is loop_mod.AGENT_SYSTEM_PROMPT_PRESENCE
    assert "16d-P." in variant and "16d. Attached" not in variant
    assert "Call `check_addressed_history_presence`\n    FIRST" in variant
    assert "ONE scope line" in variant
    assert "predefinito del CRM Assistant" in variant
    assert "are stated directly with their scope line" in variant
    assert "do not ask for the exact legal name first" in variant
    assert "read-only grace assessment from" in variant
    for s in SPEC045_STRINGS:
        assert s not in variant
    # Everything outside the four items is unchanged.
    base = loop_mod.AGENT_SYSTEM_PROMPT
    head = base[:base.index("8. Distinguish clearly")]
    assert variant.startswith(head)
    tail = base[base.index("17. PRESERVE THE DISTINCTIONS"):]
    assert variant.endswith(tail)


def test_prompt_variant_fails_on_missing_marker():
    with pytest.raises(RuntimeError):
        loop_mod._presence_prompt_variant("a prompt without the markers")


def test_loop_uses_variant_only_with_flag(monkeypatch):
    # The loop builds its system message from agent_system_prompt().
    import inspect
    source = inspect.getsource(loop_mod.run_agent_loop)
    assert '"content": agent_system_prompt()' in source
    for flag, expected in ((False, loop_mod.AGENT_SYSTEM_PROMPT),
                           (True, loop_mod.AGENT_SYSTEM_PROMPT_PRESENCE)):
        monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED",
                            flag)
        assert loop_mod.agent_system_prompt() == expected


# ---------------------------------------------------------------------------
# Presence executor
# ---------------------------------------------------------------------------

def _presence_tool():
    return build_default_tool_registry().get(
        "check_addressed_history_presence")


def _payload(entries, counters=None, policy_source="CRM_DEFAULT"):
    verdicts = {}
    for e in entries:
        verdicts[e["grace_verdict"]] = verdicts.get(e["grace_verdict"],
                                                    0) + 1
    base_counters = {
        "unique_entries": len(entries),
        "would_violate": verdicts.get("WOULD_VIOLATE", 0),
        "possible_violation": verdicts.get("POSSIBLE_VIOLATION", 0),
        "grace_not_determinable": verdicts.get("GRACE_NOT_DETERMINABLE",
                                               0),
        "outside_grace": verdicts.get("OUTSIDE_GRACE", 0),
        "matched_not_addressed": verdicts.get("MATCHED_NOT_ADDRESSED", 0),
        "no_recorded_address_history": verdicts.get(
            "NO_RECORDED_ADDRESS_HISTORY", 0),
        "not_checkable_verdict": verdicts.get("NOT_CHECKABLE", 0),
    }
    base_counters.update(counters or {})
    return {
        "read_only": True,
        "counters": base_counters,
        "evidence_scope": {
            "evidence_class": "RELATIONAL_BUSINESS_STORE",
            "campaigns_searched": [{"campaign_code": "2026-CRA-IT"}],
            "campaigns_searched_total": 1,
            "grace_policy": {"policy_source": policy_source,
                             "grace_days": 60, "timezone": "UTC",
                             "grace_policy_version": None,
                             "persisted": False},
            "scope_line_en": "Checked …",
        },
        "entries": entries,
    }


def _entry(i, verdict, label=None, state=None, group="matches"):
    entry = {"entry_index": i, "input_label": label or f"Company {i}",
             "input_domain": None, "grace_verdict": verdict,
             "matches": [], "possible_matches": [],
             "applicable_caveats": []}
    if state:
        entry[group] = [{
            "organization_id": f"org_{i}",
            "canonical_legal_name": f"Org {i} Srl",
            "matched_by": ["LEGAL_NAME"],
            "organization_state": state,
            "addressed_history": {"campaign_codes": ["2026-CRA-IT"],
                                  "last_addressed_at":
                                      "2026-10-29T09:00:00Z"},
            "grace": {"last_addressed_at": "2026-10-29T09:00:00Z",
                      "grace_expires_at": "2026-12-28T09:00:00Z"},
        }]
    return entry


@pytest.mark.asyncio
async def test_presence_attachment_guards(flag_on):
    tool = _presence_tool()
    with pytest.raises(ToolExecutionError) as exc:
        await tool.execute({"attachment_id": "att_list"}, _ctx(()))
    assert exc.value.code == "missing_attachment"
    with pytest.raises(ToolExecutionError) as exc:
        await tool.execute({"attachment_id": "att_other"}, _ctx())
    assert exc.value.code == "identifier_not_allowed"
    assert exc.value.http_status == 403
    for bad in ({}, {"attachment_id": "att_list",
                     "entries": [{"name": "x"}]},
                {"entries": []}, {"entries": [{}]},
                {"entries": [{"name": f"n{i}"} for i in range(201)]}):
        with pytest.raises(ToolExecutionError) as exc:
            await tool.execute(bad, _ctx())
        assert exc.value.code == "invalid_arguments"


@pytest.mark.asyncio
async def test_presence_posts_trusted_payload_and_projects(flag_on,
                                                           monkeypatch):
    calls = []

    async def fake(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return _payload([_entry(0, "NO_RECORDED_ADDRESS_HISTORY")])

    monkeypatch.setattr(tools_mod, "_crm_request", fake)
    result = await _presence_tool().execute(
        {"attachment_id": "att_list", "target_campaign_code": "2026-ZERO-EU"},
        _ctx())
    assert calls == [("POST",
                      "/api/v2/crm/campaigns/addressed-history/presence",
                      {"json": {"session_id": "sess_1",
                                "attachment_id": "att_list",
                                "target_campaign_code": "2026-ZERO-EU"}})]
    assert list(result) == [
        "counters", "evidence_scope", "violations", "violations_truncated",
        "other_findings", "other_findings_truncated",
        "no_recorded_history", "chat_summary"]
    assert "entries" not in result
    assert result["no_recorded_history"] == {
        "count": 1, "labels": ["Company 0"], "labels_truncated": False}
    summary = result["chat_summary"]
    assert "1 no recorded address history" in summary
    assert "0 would violate the grace period" in summary
    assert "CRM Assistant default, 60 days, no active policy" in summary
    for s in SPEC045_STRINGS:
        assert s not in json.dumps(result)

    calls.clear()
    await _presence_tool().execute(
        {"entries": [{"name": " Acme ", "domain": ""}, {"domain": "x.at"}]},
        _ctx(()))
    assert calls[0][2]["json"] == {"entries": [{"name": "Acme"},
                                               {"domain": "x.at"}]}


def test_projection_rows_and_order():
    entries = [
        _entry(3, "NO_RECORDED_ADDRESS_HISTORY"),
        _entry(2, "POSSIBLE_VIOLATION", state="WITHIN_GRACE",
               group="possible_matches"),
        _entry(1, "OUTSIDE_GRACE", state="OUTSIDE_GRACE"),
        _entry(0, "WOULD_VIOLATE", state="WITHIN_GRACE"),
        {**_entry(4, "NOT_CHECKABLE", label=""), "input_domain": None},
    ]
    projection = _project_presence_for_model(_payload(entries))
    assert [r["grace_verdict"] for r in projection["violations"]] == [
        "WOULD_VIOLATE", "POSSIBLE_VIOLATION"]
    row = projection["violations"][0]
    assert row == {
        "entry_index": 0, "input_label": "Company 0",
        "grace_verdict": "WOULD_VIOLATE", "organization_id": "org_0",
        "canonical_legal_name": "Org 0 Srl", "matched_by": ["LEGAL_NAME"],
        "last_addressed_on": "2026-10-29", "campaign_code": "2026-CRA-IT",
        "grace_expires_at": "2026-12-28T09:00:00Z", "caveats": []}
    assert projection["violations"][1]["organization_id"] == "org_2"
    assert [r["grace_verdict"] for r in projection["other_findings"]] == [
        "OUTSIDE_GRACE", "NOT_CHECKABLE"]


def test_projection_budget_keeps_violators_and_counts():
    # 1 200 entries with the violators at the very end of the input.
    entries = [_entry(i, "NO_RECORDED_ADDRESS_HISTORY",
                      label="Some Long Company Name " + "x" * 50 + str(i))
               for i in range(1080)]
    entries += [_entry(i, "OUTSIDE_GRACE", state="OUTSIDE_GRACE",
                       label="Outside " + "y" * 70 + str(i))
                for i in range(1080, 1140)]
    entries += [_entry(i, "WOULD_VIOLATE", state="WITHIN_GRACE",
                       label="Violator " + "z" * 70 + str(i))
                for i in range(1140, 1200)]
    projection = _project_presence_for_model(_payload(entries))
    size = len(json.dumps(projection, default=str))
    assert size <= PRESENCE_PROJECTION_MAX_CHARS
    assert projection["counters"]["would_violate"] == 60
    assert projection["counters"]["unique_entries"] == 1200
    assert projection["no_recorded_history"]["count"] == 1080
    assert len(projection["violations"]) == 60
    assert projection["violations_truncated"] is False
    assert {r["entry_index"] for r in projection["violations"]} == set(
        range(1140, 1200))
    assert projection["other_findings_truncated"] is True
    assert projection["no_recorded_history"]["labels_truncated"] is True
    assert "60 would violate the grace period" in projection["chat_summary"]
    assert "truncated" in projection["chat_summary"]


def test_projection_budget_shrinks_violations_last_and_flags_them():
    entries = [_entry(i, "WOULD_VIOLATE", state="WITHIN_GRACE",
                      label="V" * 80) for i in range(500)]
    projection = _project_presence_for_model(_payload(entries))
    assert len(json.dumps(projection, default=str)) <= \
        PRESENCE_PROJECTION_MAX_CHARS
    assert 0 < len(projection["violations"]) <= 100
    assert projection["violations_truncated"] is True
    assert projection["counters"]["would_violate"] == 500
    assert "500 would violate the grace period" in \
        projection["chat_summary"]
    assert "violations list is truncated" in projection["chat_summary"]


def test_projection_is_deterministic():
    entries = [_entry(i, v, state=s) for i, (v, s) in enumerate([
        ("WOULD_VIOLATE", "WITHIN_GRACE"),
        ("OUTSIDE_GRACE", "OUTSIDE_GRACE"),
        ("NO_RECORDED_ADDRESS_HISTORY", None)])]
    a = _project_presence_for_model(_payload(entries))
    b = _project_presence_for_model(_payload(list(reversed(entries))))
    assert a == b


# ---------------------------------------------------------------------------
# Directory executor
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_directory_executor(flag_on, monkeypatch):
    calls = []

    async def fake(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {"count": 2, "total_matching": 2, "truncated": False,
                "total_matching_is_lower_bound": False,
                "applicable_caveats": [{"code": "COUNTRY_UNRECORDED",
                                        "count": 479}],
                "matches": [{}, {}]}

    monkeypatch.setattr(tools_mod, "_crm_request", fake)
    tool = build_default_tool_registry().get("search_organization_directory")
    result = await tool.execute({"country": "Germania", "role": "SUPPLIER",
                                 "limit": 5}, _ctx(()))
    assert calls == [("GET", "/api/v2/crm/campaigns/organizations/directory",
                      {"params": {"country": "Germania", "role": "SUPPLIER",
                                  "limit": 5}})]
    assert "2 of 2 matching" in result["chat_summary"]
    assert "479 organization(s) in the CRM have no recorded country" in \
        result["chat_summary"]
    with pytest.raises(ToolExecutionError):
        await tool.execute({"status": "ACTIVE"}, _ctx(()))
