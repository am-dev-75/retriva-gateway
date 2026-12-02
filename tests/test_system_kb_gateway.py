# SPDX-License-Identifier: Apache-2.0
"""Spec 051 Phase 3 (§10; ADR-050): the gateway side of the read-only system
product-guide KB.  The Core client is stubbed; nothing reaches Core."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from retriva_gateway.core import system_kb
from retriva_gateway.core.system_kb import (
    SYSTEM_KB_ID,
    SYSTEM_KB_NAME,
    SystemKbPresence,
)
from retriva_gateway.main import app

client = TestClient(app)

SYSTEM_CORE_KB = {"kb_id": SYSTEM_KB_ID, "collection_name": "t1",
                  "name": SYSTEM_KB_NAME, "description": "Guide",
                  "settings": {"system": True, "managed_by": "operator"},
                  "document_count": 12}
ORDINARY_CORE_KB = {"kb_id": "eng", "collection_name": "t1",
                    "name": "Engineering", "settings": {},
                    "document_count": 3}


def _read_only(resp):
    assert resp.status_code == 403, resp.text
    body = resp.json()["error"]
    assert body["code"] == "system_kb_read_only"
    assert body["message"] == "The Retriva product guide is read-only."


def test_kb_list_marks_the_system_kb():
    with patch("retriva_gateway.api.v2.kbs.core_client.list_kbs",
               AsyncMock(return_value={"kbs": [SYSTEM_CORE_KB,
                                               ORDINARY_CORE_KB]})):
        items = client.get("/gateway/kbs").json()
    by_id = {kb["id"]: kb for kb in items}
    assert by_id[SYSTEM_KB_ID]["system"] is True
    assert by_id[SYSTEM_KB_ID]["read_only"] is True
    assert by_id["eng"]["system"] is False and by_id["eng"]["read_only"] is False


def test_patch_and_delete_of_the_system_kb_never_reach_core():
    update = AsyncMock()
    delete = AsyncMock()
    with patch("retriva_gateway.api.v2.kbs.core_client.update_kb", update), \
         patch("retriva_gateway.api.v2.kbs.core_client.delete_kb", delete):
        _read_only(client.patch(f"/gateway/kbs/{SYSTEM_KB_ID}",
                                json={"description": "x"}))
        _read_only(client.delete(f"/gateway/kbs/{SYSTEM_KB_ID}"))
    assert update.await_count == 0 and delete.await_count == 0


def test_a_kb_marked_system_by_core_is_also_refused():
    renamed = {**SYSTEM_CORE_KB, "kb_id": "guide-copy"}
    delete = AsyncMock()
    with patch("retriva_gateway.api.v2.kbs.core_client.get_kb",
               AsyncMock(return_value=renamed)), \
         patch("retriva_gateway.api.v2.kbs.core_client.delete_kb", delete):
        _read_only(client.delete("/gateway/kbs/guide-copy"))
    assert delete.await_count == 0


def test_ordinary_kb_delete_is_forwarded():
    delete = AsyncMock()
    with patch("retriva_gateway.api.v2.kbs.core_client.get_kb",
               AsyncMock(return_value=ORDINARY_CORE_KB)), \
         patch("retriva_gateway.api.v2.kbs.core_client.delete_kb", delete):
        resp = client.delete("/gateway/kbs/eng")
    assert resp.status_code == 200 and delete.await_count == 1


@pytest.mark.parametrize("body", [
    {"kb_id": SYSTEM_KB_ID, "name": "Anything"},
    {"name": SYSTEM_KB_NAME},
    {"name": "Retriva Product Guide"},
])
def test_reserved_identity_is_refused_before_core(body):
    create = AsyncMock()
    with patch("retriva_gateway.api.v2.kbs.core_client.create_kb", create):
        resp = client.post("/gateway/kbs", json=body)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "reserved_kb_identity"
    assert create.await_count == 0


def test_ingestion_tagged_with_the_system_kb_is_refused():
    _read_only(client.post("/gateway/ingestion/batches",
                           json={"metadata": {"kb_ids": [SYSTEM_KB_ID]}}))
    batch = client.post("/gateway/ingestion/batches",
                        json={"metadata": {"kb_ids": ["eng"]}}).json()
    upload = AsyncMock()
    with patch("retriva_gateway.api.v2.ingestion.core_client."
               "upload_file_to_batch", upload):
        resp = client.post(
            f"/gateway/ingestion/batches/{batch['batch_id']}/files",
            files={"file": ("x.txt", b"hello", "text/plain")},
            data={"source_path": "x.txt",
                  "user_metadata": '{"kb_ids": ["retriva-product-guide"]}'})
    _read_only(resp)
    assert upload.await_count == 0


def test_core_typed_errors_are_unwrapped():
    """A Core 403 ``{"detail": {"code", "message"}}`` reaches the WebUI as a
    code and a string message, never as an object."""
    request = httpx.Request("DELETE", "http://core/api/v2/documents/d1")
    response = httpx.Response(403, request=request, json={
        "detail": {"code": "system_kb_read_only",
                   "message": "The Retriva product guide is read-only."}})
    error = httpx.HTTPStatusError("403", request=request, response=response)
    with patch("retriva_gateway.api.v2.documents.core_client.delete_document",
               AsyncMock(side_effect=error)):
        resp = client.delete("/gateway/documents/d1")
    _read_only(resp)


def test_presence_is_cached_and_counts_missing():
    now = [0.0]
    fetch = AsyncMock(return_value=SYSTEM_CORE_KB)
    presence = SystemKbPresence(fetch, ttl=300, clock=lambda: now[0])
    assert asyncio.run(presence.present("t1")) is True
    assert asyncio.run(presence.present("t1")) is True
    assert fetch.await_count == 1
    before = system_kb.counters().get("system_kb_missing_total:missing", 0)
    request = httpx.Request("GET", "http://core/api/v2/kbs/x")
    missing = httpx.HTTPStatusError(
        "404", request=request,
        response=httpx.Response(404, request=request))
    absent = SystemKbPresence(AsyncMock(side_effect=missing))
    assert asyncio.run(absent.present("t2")) is False
    assert system_kb.counters()["system_kb_missing_total:missing"] == before + 1
    down = SystemKbPresence(AsyncMock(side_effect=httpx.ConnectError("x")))
    assert asyncio.run(down.present("t3")) is False
    assert system_kb.counters()["system_kb_missing_total:unavailable"] >= 1
