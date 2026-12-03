# SPDX-License-Identifier: Apache-2.0
"""Spec 052 Phase 2 (§7, §8; acceptance A.2, C): propose tools generated
from Core declarations, the coverage of direct write tools, the public
change-set API and flag-off byte identity.  Core is stubbed."""

from __future__ import annotations

import asyncio
import hashlib
import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from retriva_gateway.agent import change_set_tools as cst
from retriva_gateway.agent.tools import (
    ToolContext,
    ToolExecutionError,
    build_crm_tools,
    build_default_tool_registry,
)
from retriva_gateway.config import settings
from retriva_gateway.core.change_sets import ChangeSetUpstreamError
from retriva_gateway.core.routing.cards import catalog_digest, derive_cards
from retriva_gateway.main import app

from test_presence_tools import HEAD_CATALOG_DIGEST, HEAD_TOOLS_SHA256

client = TestClient(app)

DECL = {
    "operation_id": "crm.update_organization_domain",
    "effect": "STATE_CHANGE", "destructive": False,
    "permission": "crm:EDIT_ORGANIZATION",
    "target_identity": "RESOLVED_ID", "reversibility": "REVERSIBLE",
    "params_schema": {"type": "object", "additionalProperties": False,
                      "required": ["organization", "domain"],
                      "properties": {"organization": {"type": "string"},
                                     "domain": {"type": "string"}}},
    "title": "Update an organization's domain",
    "description": "Change the web domain recorded for one organization.",
}
CS_ID = "cs_" + "a" * 32
ITEM_ID = "ci_" + "b" * 32
HASH = "c" * 64
CHANGE_SET = {
    "change_set_id": CS_ID, "status": "OPEN", "preview_hash": HASH,
    "expires_at": "2026-12-04T12:00:00+00:00",
    "items": [{"item_id": ITEM_ID, "title": "Set the domain",
               "preview": {"before": "old.example", "after": "new.example"},
               "warnings": [], "can_commit": True,
               "required_permission": "crm:EDIT_ORGANIZATION",
               "result": "PENDING"}],
}


def _fingerprint(registry):
    tools = [registry.get(n) for n in registry.names()]
    return hashlib.sha256(json.dumps(
        [[t.name, t.description, t.parameters, t.destructive]
         for t in tools], sort_keys=True).encode()).hexdigest()


@pytest.fixture
def catalog(monkeypatch):
    fresh = cst.OperationCatalog()
    fresh.set([DECL])
    monkeypatch.setattr(cst, "operation_catalog", fresh)
    return fresh


@pytest.fixture
def flag_on(monkeypatch):
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", True)


def _ctx():
    return ToolContext(session_id="sess_1", kb_id="default")


# --- flag off ------------------------------------------------------------------

def test_flag_defaults_off():
    from retriva_gateway.config import Settings
    assert Settings.model_fields["CHANGE_SETS_ENABLED"].default is False


def test_flag_off_registry_is_byte_identical(catalog, monkeypatch):
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", False)
    registry = build_default_tool_registry()
    assert not any(n.startswith(cst.TOOL_PREFIX + "crm__")
                   for n in registry.names())
    assert _fingerprint(registry) == HEAD_TOOLS_SHA256
    assert catalog_digest(derive_cards(registry)) == HEAD_CATALOG_DIGEST


def test_flag_off_routes_answer_404(monkeypatch):
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", False)
    with patch("retriva_gateway.api.v2.change_sets.change_set_client") as c:
        assert client.get("/api/v2/change-sets/current?session_id=s"
                          ).status_code == 404
        assert client.post(f"/api/v2/change-sets/{CS_ID}/commit",
                           json={"preview_hash": HASH}).status_code == 404
        assert not c.method_calls


# --- coverage (acceptance A.2) -------------------------------------------------

def test_every_direct_write_tool_is_migrated_or_pending():
    governed = {t.name for t in build_crm_tools()
                if t.effect in cst.GOVERNED_EFFECTS}
    covered = set(cst.MIGRATED_TOOLS) | cst.PENDING_MIGRATION
    assert governed - covered == set(), "unclassified write tools"
    assert not set(cst.MIGRATED_TOOLS) & cst.PENDING_MIGRATION
    assert cst.PENDING_MIGRATION <= governed, "stale pending entries"


def test_phase3_crm_operations_are_migrated(catalog, flag_on, monkeypatch):
    expected = {
        "commit_company_import": "crm.commit_company_import",
        "create_campaign": "crm.create_campaign",
        "mark_company_addressed": "crm.mark_company_addressed",
        "approve_acp": "crm.approve_acp",
        "activate_acp": "crm.activate_acp",
    }
    assert cst.MIGRATED_TOOLS == expected
    assert len(cst.PENDING_MIGRATION) == 34
    declared = [dict(DECL, operation_id=op) for op in expected.values()]
    monkeypatch.setattr(cst, "operation_catalog", cst.OperationCatalog())
    cst.operation_catalog.set(declared)
    names = set(build_default_tool_registry().names())
    assert not set(expected) & names                 # direct tools gone
    assert {cst.tool_name(op) for op in expected.values()} <= names
    assert "rollback_acp_activation" in names        # still pending


def test_staging_stays_outside_change_sets():
    staging = {t.name for t in build_crm_tools() if t.effect == "STAGING"}
    assert staging and not staging & cst.PENDING_MIGRATION


def test_migrated_tool_leaves_the_registry(catalog, flag_on, monkeypatch):
    monkeypatch.setitem(cst.MIGRATED_TOOLS, "create_campaign",
                        DECL["operation_id"])
    names = build_default_tool_registry().names()
    assert "create_campaign" not in names
    monkeypatch.setattr(settings, "CHANGE_SETS_ENABLED", False)
    assert "create_campaign" in build_default_tool_registry().names()


def test_undeclared_migration_keeps_the_direct_tool(catalog, flag_on,
                                                    monkeypatch):
    monkeypatch.setitem(cst.MIGRATED_TOOLS, "create_campaign",
                        "crm.not_declared")
    assert "create_campaign" in build_default_tool_registry().names()
    # Core without the CRM operations: every direct tool stays.
    assert "approve_acp" in build_default_tool_registry().names()


# --- propose tools ---------------------------------------------------------------

def test_flag_on_adds_one_propose_tool_per_declaration(catalog, flag_on):
    registry = build_default_tool_registry()
    tool = registry.get("propose_crm__update_organization_domain")
    assert tool is not None
    assert tool.effect == "SESSION_ARTIFACT" and tool.destructive is False
    assert tool.parameters == DECL["params_schema"]
    assert "nothing changes until a person commits it" in tool.description
    derive_cards(registry)          # the KB card accepts the new tools


def test_propose_tool_names_are_distinct_from_direct_tools():
    assert cst.is_propose_tool("propose_crm__update_organization_domain")
    assert not any(cst.is_propose_tool(t.name) for t in build_crm_tools())


def test_malformed_declarations_produce_no_tool():
    bad_schema = dict(DECL, operation_id="crm.open_schema",
                      params_schema={"type": "object"})
    too_long = dict(DECL, operation_id="crm." + "x" * 64)
    assert cst.build_propose_tools([bad_schema, too_long]) == []
    assert cst.tool_name("crm.a") == "propose_crm__a"


def test_propose_tool_prepares_and_reports():
    fake = AsyncMock()
    fake.propose.return_value = {"item_id": ITEM_ID,
                                 "change_set": CHANGE_SET}
    tool = cst.build_propose_tool(DECL, client=fake)
    out = asyncio.run(tool.execute({"organization": "org_1",
                                    "domain": "new.example"}, _ctx()))
    fake.propose.assert_awaited_once_with(
        "sess_1", DECL["operation_id"],
        {"organization": "org_1", "domain": "new.example"})
    assert out["status"] == "PREPARED" and out["pending_changes"] == 1
    assert out["preview"]["after"] == "new.example"
    assert "pending-changes panel" in out["message"]
    assert not fake.commit.called


def test_propose_tool_reports_ambiguity_and_invalid():
    fake = AsyncMock()
    fake.propose.side_effect = ChangeSetUpstreamError(409, {
        "code": "target_ambiguous", "message": "two",
        "candidates": [{"id": "a"}, {"id": "b"}]})
    tool = cst.build_propose_tool(DECL, client=fake)
    out = asyncio.run(tool.execute({"organization": "Beta",
                                    "domain": "x.example"}, _ctx()))
    assert out["status"] == "TARGET_AMBIGUOUS" and len(out["candidates"]) == 2
    fake.propose.side_effect = ChangeSetUpstreamError(422, {
        "code": "change_invalid", "message": "unknown organization"})
    out = asyncio.run(tool.execute({"organization": "Nope",
                                    "domain": "x.example"}, _ctx()))
    assert out == {"status": "INVALID", "message": "unknown organization"}
    fake.propose.side_effect = ChangeSetUpstreamError(503, None)
    with pytest.raises(ToolExecutionError):
        asyncio.run(tool.execute({"organization": "o", "domain": "d"},
                                 _ctx()))


def test_propose_tool_tells_when_the_user_cannot_commit():
    fake = AsyncMock()
    denied = json.loads(json.dumps(CHANGE_SET))
    denied["items"][0]["can_commit"] = False
    fake.propose.return_value = {"item_id": ITEM_ID, "change_set": denied}
    out = asyncio.run(cst.build_propose_tool(DECL, client=fake).execute(
        {"organization": "o", "domain": "d"}, _ctx()))
    assert "do not hold the permission" in out["message"]


def test_agent_tools_cannot_reach_commit():
    """Trust boundary (D-3): the agent's modules never call commit."""
    import inspect
    from retriva_gateway.agent import loop as loop_mod
    from retriva_gateway.agent import tools as tools_mod
    source = inspect.getsource(cst)
    assert ".commit(" not in source and "/commit" not in source
    for module in (tools_mod, loop_mod):
        source = inspect.getsource(module)
        assert "change_set_client" not in source
        assert "change-sets" not in source


def test_catalog_refresh_keeps_the_last_good_list():
    catalog = cst.OperationCatalog(ttl=0)
    good = AsyncMock()
    good.operations.return_value = [DECL]
    asyncio.run(catalog.refresh_if_stale(good))
    broken = AsyncMock()
    broken.operations.side_effect = RuntimeError("down")
    asyncio.run(catalog.refresh_if_stale(broken))
    assert [d["operation_id"] for d in catalog.declarations()] == \
        [DECL["operation_id"]]


def test_catalog_is_cached_between_turns():
    catalog = cst.OperationCatalog(ttl=60)
    fake = AsyncMock()
    fake.operations.return_value = [DECL]
    asyncio.run(catalog.refresh_if_stale(fake))
    asyncio.run(catalog.refresh_if_stale(fake))
    assert fake.operations.await_count == 1


# --- public API ------------------------------------------------------------------

def _patched(**methods):
    target = "retriva_gateway.api.v2.change_sets.change_set_client"
    fake = AsyncMock()
    for name, value in methods.items():
        getattr(fake, name).return_value = value
    return patch(target, fake), fake


def test_current_and_commit_forward_to_core(flag_on):
    p, fake = _patched(current=CHANGE_SET,
                       commit=dict(CHANGE_SET, status="COMMITTED"))
    with p:
        got = client.get("/api/v2/change-sets/current?session_id=sess_1")
        assert got.status_code == 200 and got.json()["preview_hash"] == HASH
        done = client.post(f"/api/v2/change-sets/{CS_ID}/commit",
                           json={"preview_hash": HASH,
                                 "item_ids": [ITEM_ID]})
    assert done.json()["status"] == "COMMITTED"
    fake.commit.assert_awaited_once_with(
        CS_ID, {"preview_hash": HASH, "item_ids": [ITEM_ID],
                "destructive_confirmation": []})


def test_commit_body_is_closed_and_validated(flag_on):
    p, fake = _patched()
    with p:
        extra = client.post(f"/api/v2/change-sets/{CS_ID}/commit",
                            json={"preview_hash": HASH, "force": True})
        short = client.post(f"/api/v2/change-sets/{CS_ID}/commit",
                            json={"preview_hash": "abc"})
    assert extra.status_code == 422 and short.status_code == 422
    assert not fake.commit.called


def test_ids_are_checked_before_reaching_core(flag_on):
    p, fake = _patched()
    with p:
        resp = client.post("/api/v2/change-sets/..%2Fadmin/discard")
        bad_item = client.delete(
            f"/api/v2/change-sets/{CS_ID}/items/not-an-item")
    assert resp.status_code == 404 and bad_item.status_code == 404
    assert not fake.method_calls


def test_core_errors_keep_their_code_and_item_ids(flag_on):
    p, fake = _patched()
    fake.commit.side_effect = ChangeSetUpstreamError(409, {
        "code": "target_confirmation_required",
        "message": "name the target", "item_ids": [ITEM_ID]})
    with p:
        resp = client.post(f"/api/v2/change-sets/{CS_ID}/commit",
                           json={"preview_hash": HASH})
    assert resp.status_code == 409
    body = resp.json()["error"]
    assert body["code"] == "target_confirmation_required"
    assert body["details"]["item_ids"] == [ITEM_ID]


def test_remove_discard_and_list(flag_on):
    p, fake = _patched(discard=dict(CHANGE_SET, status="DISCARDED"),
                       list_sets=[{"change_set_id": CS_ID}],
                       remove_item=None)
    with p:
        assert client.delete(f"/api/v2/change-sets/{CS_ID}/items/{ITEM_ID}"
                             ).status_code == 204
        assert client.post(f"/api/v2/change-sets/{CS_ID}/discard"
                           ).json()["status"] == "DISCARDED"
        assert client.get("/api/v2/change-sets").json()[0][
            "change_set_id"] == CS_ID


def test_client_sends_the_acting_person():
    from retriva_gateway.core import change_sets as mod
    response = AsyncMock()
    response.json = lambda: []
    with patch.object(mod.core_client, "_request",
                      AsyncMock(return_value=response)) as req:
        asyncio.run(mod.ChangeSetClient().operations())
    headers = req.await_args.kwargs["headers"]
    assert headers["X-Retriva-User"]
    assert req.await_args.args[2] == "/api/v2/change-sets/operations"
