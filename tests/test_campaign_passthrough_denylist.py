# SPDX-License-Identifier: Apache-2.0
"""Spec 049 §8.6 / D-16 / ADR-048 Decision 6: the public campaign
passthrough never forwards the read-only presence check or the
organization directory to Core (unconditional, both flag states)."""

from __future__ import annotations

import pytest

from retriva_gateway.config import settings


# ---------------------------------------------------------------------------
# Campaign-passthrough denylist (§8.6): unconditional
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("flag", [False, True])
@pytest.mark.parametrize("path", [
    "addressed-history/presence", "addressed-history/presence/",
    "Addressed-History/Presence", "organizations/directory",
    "organizations/directory/x",
])
def test_passthrough_denylist_both_flag_states(monkeypatch, flag, path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from retriva_gateway.api.v2 import crm as crm_api

    monkeypatch.setattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", flag)
    called = []

    async def upstream(*a, **k):
        called.append(a)
        raise AssertionError("Core must not be contacted")

    monkeypatch.setattr(crm_api.core_client, "_request", upstream)
    app = FastAPI()
    app.include_router(crm_api.router, prefix="/api/v2")
    client = TestClient(app)
    for method in ("GET", "POST"):
        response = client.request(method, f"/api/v2/crm/campaigns/{path}",
                                  json={"entries": [{"name": "x"}]})
        assert response.status_code == 404, (method, path)
        assert response.json() == {
            "code": "NOT_FOUND",
            "message": "the requested campaign path is not available"}
    assert called == []


def test_denylist_does_not_block_neighbouring_routes():
    from retriva_gateway.api.v2.crm import _campaign_path_denied
    for allowed in ("organizations/search", "organizations/org_1/history",
                    "resolve-company-list", "grace-policy",
                    "addressed-history", "organizations/directory-x"):
        assert not _campaign_path_denied(allowed), allowed
