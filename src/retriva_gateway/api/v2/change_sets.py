# SPDX-License-Identifier: Apache-2.0
"""Public change-set API (Spec 052 §8, openapi.yaml; Phase 2).

The WebUI's pending-changes panel and API clients review and commit
change sets here.  This is the only gateway path to Core's commit, and
it acts as the authenticated person of the request; the assistant has
no route to it.  With ``CHANGE_SETS_ENABLED`` off every route answers
404 as if it did not exist.
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from retriva_gateway.config import settings
from retriva_gateway.core.change_sets import (
    ChangeSetUpstreamError,
    change_set_client,
    opaque_id,
)
from retriva_gateway.core.models import ErrorDetail, ErrorResponse

router = APIRouter(prefix="/change-sets", tags=["change-sets"])


class CommitBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    item_ids: Optional[List[str]] = Field(default=None, max_length=50)
    destructive_confirmation: List[str] = Field(default_factory=list,
                                                max_length=50)


def _enabled() -> None:
    if not settings.CHANGE_SETS_ENABLED:
        raise HTTPException(status_code=404, detail="Not Found")


def _ids(change_set_id: str, item_id: Optional[str] = None) -> None:
    try:
        opaque_id(change_set_id, "cs")
        if item_id is not None:
            opaque_id(item_id, "ci")
    except ValueError:
        raise HTTPException(status_code=404, detail={
            "code": "change_set_not_found", "message": "no such change set"})


def _upstream(exc: ChangeSetUpstreamError) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, dict) else {}
    extra = {"status_code": exc.status}
    if isinstance(detail.get("item_ids"), list):
        extra["item_ids"] = detail["item_ids"]
    return JSONResponse(status_code=exc.status, content=ErrorResponse(
        error=ErrorDetail(
            code=str(detail.get("code") or "change_set_error"),
            message=str(detail.get("message") or "change-set request failed"),
            details=extra)).model_dump())


@router.get("/current")
async def current(session_id: str = Query(min_length=1, max_length=128)):
    _enabled()
    try:
        return await change_set_client.current(session_id)
    except ChangeSetUpstreamError as exc:
        return _upstream(exc)


@router.get("")
async def list_change_sets(limit: int = Query(default=50, ge=1, le=200)):
    _enabled()
    try:
        return await change_set_client.list_sets(limit)
    except ChangeSetUpstreamError as exc:
        return _upstream(exc)


@router.get("/{change_set_id}")
async def get_change_set(change_set_id: str):
    _enabled()
    _ids(change_set_id)
    try:
        return await change_set_client.get(change_set_id)
    except ChangeSetUpstreamError as exc:
        return _upstream(exc)


@router.delete("/{change_set_id}/items/{item_id}", status_code=204)
async def remove_item(change_set_id: str, item_id: str):
    _enabled()
    _ids(change_set_id, item_id)
    try:
        await change_set_client.remove_item(change_set_id, item_id)
    except ChangeSetUpstreamError as exc:
        return _upstream(exc)
    return Response(status_code=204)


@router.post("/{change_set_id}/discard")
async def discard(change_set_id: str):
    _enabled()
    _ids(change_set_id)
    try:
        return await change_set_client.discard(change_set_id)
    except ChangeSetUpstreamError as exc:
        return _upstream(exc)


@router.post("/{change_set_id}/commit")
async def commit(change_set_id: str, body: CommitBody):
    _enabled()
    _ids(change_set_id)
    try:
        return await change_set_client.commit(
            change_set_id, body.model_dump(exclude_none=True))
    except ChangeSetUpstreamError as exc:
        return _upstream(exc)
