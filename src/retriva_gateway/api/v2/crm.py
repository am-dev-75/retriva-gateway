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

"""
Gateway proxy routes for the CRM Assistant extension.

Forwards requests to Retriva Core's ingestion API (port 8000), which hosts
the CRM Assistant extension router at /api/v2/crm/*.

The Gateway is a thin pass-through.
"""

from typing import Optional
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import Response
from pydantic import BaseModel
from loguru import logger
import httpx

from retriva_gateway.config import settings
from retriva_gateway.core.client import core_client

router = APIRouter(prefix="/crm", tags=["crm-assistant"])


class QualifyRequest(BaseModel):
    session_id: str
    attachment_id: str
    kb_id: str = "default"
    collection_name: Optional[str] = None
    # Request-level approved-store reuse policy, passed through to the
    # CRM extension (PREFER_APPROVED | FORCE_REQUALIFICATION |
    # COMPARE_WITH_APPROVED | ...).
    reuse_policy: Optional[str] = None


@router.get("/health")
async def crm_health():
    try:
        resp = await core_client._request("GET", core_client.ingestion_base_url, "/api/v2/crm/health")
        return resp.json()
    except Exception as e:
        return {"status": "unavailable", "error": str(e)}


@router.get("/readiness")
async def crm_readiness():
    """Structured qualification preflight/readiness (proxied from Core).

    Reports web-research provider readiness (mock-only detection), ACP/CCO
    readiness semantics, and whether qualification can proceed.  Consumed by
    the chat agent preflight tool.
    """
    try:
        resp = await core_client._request("GET", core_client.ingestion_base_url, "/api/v2/crm/readiness")
        return resp.json()
    except Exception as e:
        return {"status": "unavailable", "error": str(e)}


@router.post("/qualify", status_code=status.HTTP_202_ACCEPTED)
async def crm_qualify(request: QualifyRequest):
    """Start a CRM qualification job."""
    try:
        resp = await core_client._request(
            "POST", core_client.ingestion_base_url, "/api/v2/crm/qualify",
            json=request.model_dump(),
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.get("/jobs/{job_id}")
async def crm_get_job(job_id: str):
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url, f"/api/v2/crm/jobs/{job_id}",
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.get("/jobs/{job_id}/results")
async def crm_get_job_results(job_id: str):
    """Proxy the structured per-candidate results of a completed job.

    Pure transport: mirrors the CRM extension's /jobs/{job_id}/results
    (409 until COMPLETED*, 410 after eviction). The E2E harness uses this
    for acceptance checks and ACP/CCO binding verification.
    """
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url,
            f"/api/v2/crm/jobs/{job_id}/results",
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.get("/sessions/{session_id}/jobs")
async def crm_list_session_jobs(session_id: str):
    """Proxy the session-scoped job listing.

    Enables clients (E2E harness, cross-turn chat resumption) to discover
    the jobs of THEIR OWN session without relying on LLM-remembered job IDs.
    """
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url,
            f"/api/v2/crm/sessions/{session_id}/jobs",
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.post("/jobs/{job_id}/cancel", status_code=status.HTTP_202_ACCEPTED)
async def crm_cancel_job(job_id: str):
    try:
        resp = await core_client._request(
            "POST", core_client.ingestion_base_url, f"/api/v2/crm/jobs/{job_id}/cancel",
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.get("/portfolio/{kb_id}")
async def crm_get_portfolio(kb_id: str, collection_name: Optional[str] = None):
    params = {"collection_name": collection_name} if collection_name else None
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url, f"/api/v2/crm/portfolio/{kb_id}",
            params=params,
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.post("/portfolio/{kb_id}/rebuild")
async def crm_rebuild_portfolio(kb_id: str, collection_name: Optional[str] = None):
    params = {"collection_name": collection_name} if collection_name else None
    try:
        resp = await core_client._request(
            "POST", core_client.ingestion_base_url, f"/api/v2/crm/portfolio/{kb_id}/rebuild",
            params=params,
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


# ---------------------------------------------------------------------------
# ACP reference cohorts (Spec 019 Phase 2): explicit single-segment
# proxies for the canonical workflow paths (the legacy KB-scoped ACP
# text proxies were removed by Slice E1 with the legacy ACP authority).
# Multi-segment workflow paths (versions, decisions, approve, console)
# are covered by the catch-all at the end of this module.  The CRM
# extension enforces all tenant scoping, permissions and snapshot
# immutability.
# ---------------------------------------------------------------------------

@router.get("/acp/generation-runs")
async def crm_list_generation_runs_placeholder():
    """Legacy-route guard: GET /acp/generation-runs is a Phase 3
    workflow path; the list lives on the POST handler's sibling catch-
    all.  This explicit route prevents the legacy /acp/{kb_id} from
    capturing the path (it forwards to the cohort API 404 body)."""
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url,
            "/api/v2/crm/acp/generation-runs",
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.get("/acp/active")
async def crm_get_active_acp():
    """Resolve the ACTIVE ACP for the request tenant (Spec 019
    resolution surface; the CRM enforces tenancy)."""
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url,
            "/api/v2/crm/acp/active",
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.get("/acp/cohorts")
async def crm_list_acp_cohorts(status: Optional[str] = None):
    params = {"status": status} if status else None
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url, "/api/v2/crm/acp/cohorts",
            params=params,
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.get("/acp/versions")
async def crm_list_acp_versions(acp_id: Optional[str] = None,
                                status: Optional[str] = None):
    """Legacy-route guard (Spec 021 follow-up defect): GET /acp/versions
    is the PostgreSQL ACP version list the ACP console consumes — a
    single-segment path, so the legacy /acp/{kb_id} route captured it
    and answered with the bound ACP's legacy payload (the console
    showed only the ACTIVE legacy ACP and no generated drafts).  The
    CRM extension enforces tenancy and permissions."""
    params = {k: v for k, v in (("acp_id", acp_id), ("status", status))
              if v}
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url, "/api/v2/crm/acp/versions",
            params=params or None,
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.get("/acp/editor-state")
async def crm_get_acp_editor_state():
    """Legacy-route guard (ACP authority transition Slice C): GET
    /acp/editor-state is the canonical editor-state read the WebUI
    consumes — a single-segment path, so the legacy /acp/{kb_id} route
    below would capture it and answer with the bound ACP's legacy
    payload.  The CRM extension enforces tenancy, permissions and the
    no-legacy-fallback rule."""
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url,
            "/api/v2/crm/acp/editor-state",
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


# Slice E1 (2026-10-12): the legacy KB-scoped ACP text proxies
# (``GET /acp/{kb_id}``, ``GET|PUT /acp/{kb_id}/text``,
# ``POST /acp/{kb_id}/update``) were removed with the legacy ACP
# authority.  GET/POST requests to those paths now fall through to the
# canonical catch-all and receive the backend's standard 404; PUT is a
# plain gateway 404.  No redirect, alias or compatibility wrapper
# exists.


@router.get("/cco/{kb_id}/text")
async def crm_get_cco_text(kb_id: str):
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url, f"/api/v2/crm/cco/{kb_id}/text",
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.put("/cco/{kb_id}/text")
async def crm_save_cco_text(kb_id: str, body: dict):
    try:
        resp = await core_client._request(
            "PUT", core_client.ingestion_base_url, f"/api/v2/crm/cco/{kb_id}/text",
            json=body,
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.post("/cco/{kb_id}/update")
async def crm_update_cco(kb_id: str, collection_name: Optional[str] = None):
    params = {"collection_name": collection_name} if collection_name else None
    try:
        resp = await core_client._request(
            "POST", core_client.ingestion_base_url, f"/api/v2/crm/cco/{kb_id}/update",
            params=params,
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.get("/qualification-settings")
async def crm_get_qualification_settings():
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url,
            "/api/v2/crm/qualification-settings",
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.put("/qualification-settings")
async def crm_save_qualification_settings(body: dict):
    try:
        resp = await core_client._request(
            "PUT", core_client.ingestion_base_url,
            "/api/v2/crm/qualification-settings", json=body,
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.get("/ideal-customer-profile/{kb_id}/text")
async def crm_get_icp_text(kb_id: str):
    try:
        resp = await core_client._request(
            "GET", core_client.ingestion_base_url,
            f"/api/v2/crm/ideal-customer-profile/{kb_id}/text",
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)


@router.put("/ideal-customer-profile/{kb_id}/text")
async def crm_save_icp_text(kb_id: str, body: dict):
    try:
        resp = await core_client._request(
            "PUT", core_client.ingestion_base_url,
            f"/api/v2/crm/ideal-customer-profile/{kb_id}/text", json=body,
        )
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)

# ---------------------------------------------------------------------------
# Human-approved Company Intelligence Store (review API pass-through).
# Pure transport: mirrors the CRM extension's /intelligence/* endpoints
# (qualification review queue, approval/rejection/revocation, history,
# comparison, metrics, schema status and the review UI page).
# ---------------------------------------------------------------------------

_INTEL_PATHS = {
    ("GET", "/intelligence/assessments"),
    ("POST", "/intelligence/assessments"),
    ("GET", "/intelligence/assessments/{assessment_id}"),
    ("POST", "/intelligence/assessments/{assessment_id}/submit-review"),
    ("POST", "/intelligence/assessments/{assessment_id}/approve"),
    ("GET", "/intelligence/companies/{identity_id}/history"),
    ("GET", "/intelligence/companies/{identity_id}/latest-approved"),
    ("GET", "/intelligence/assessments/{a_id}/compare/{b_id}"),
    ("GET", "/intelligence/metrics"),
    ("GET", "/intelligence/schema"),
    ("GET", "/intelligence/review"),
    ("GET", "/intelligence/assessments/{assessment_id}/report"),
    ("GET", "/intelligence/qualification-runs"),
    ("GET", "/intelligence/apollo/readiness"),
    ("POST", "/intelligence/request-research"),
    ("GET", "/intelligence/research-requests/{request_id}"),
    ("POST", "/intelligence/research-requests/{request_id}/execute"),
}


async def _proxy_intelligence(method: str, sub_path: str, body=None):
    try:
        kwargs = {}
        if body is not None:
            kwargs["json"] = body
        resp = await core_client._request(
            method, core_client.ingestion_base_url,
            f"/api/v2/crm/intelligence{sub_path}", **kwargs)
        return Response(
            content=resp.content,
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type"),
        )
    except httpx.HTTPStatusError as e:
        raise HTTPException(
            status_code=e.response.status_code,
            detail=e.response.text)


@router.get("/intelligence/assessments")
async def intel_list_assessments(status_filter: Optional[str] = None,
                                  awaiting_review: bool = False):
    return await _proxy_intelligence(
        "GET",
        f"/assessments?status_filter={status_filter or ''}"
        f"&awaiting_review={'true' if awaiting_review else 'false'}")


@router.post("/intelligence/assessments")
async def intel_create_assessment(body: dict):
    return await _proxy_intelligence("POST", "/assessments", body)


@router.get("/intelligence/assessments/{assessment_id}")
async def intel_get_assessment(assessment_id: str):
    return await _proxy_intelligence(
        "GET", f"/assessments/{assessment_id}")


@router.post(
    "/intelligence/assessments/{assessment_id}/submit-review")
async def intel_submit_review(assessment_id: str):
    return await _proxy_intelligence(
        "POST", f"/assessments/{assessment_id}/submit-review", {})


@router.post("/intelligence/assessments/{assessment_id}/approve")
async def intel_approve(assessment_id: str, body: dict):
    return await _proxy_intelligence(
        "POST", f"/assessments/{assessment_id}/approve", body)


@router.get("/intelligence/companies/{identity_id}/history")
async def intel_company_history(identity_id: str):
    return await _proxy_intelligence(
        "GET", f"/companies/{identity_id}/history")


@router.get(
    "/intelligence/companies/{identity_id}/latest-approved")
async def intel_latest_approved(identity_id: str):
    return await _proxy_intelligence(
        "GET", f"/companies/{identity_id}/latest-approved")


@router.get("/intelligence/qualification-runs")
async def intel_qualification_runs(
        company_identity_id: Optional[str] = None,
        job_id: Optional[str] = None,
        candidate_id: Optional[str] = None,
        limit: int = 200):
    query = urlencode({
        key: value for key, value in {
            "company_identity_id": company_identity_id,
            "job_id": job_id,
            "candidate_id": candidate_id,
            "limit": limit,
        }.items() if value is not None
    })
    return await _proxy_intelligence(
        "GET", f"/qualification-runs?{query}")


@router.get("/intelligence/assessments/{a_id}/compare/{b_id}")
async def intel_compare(a_id: str, b_id: str):
    return await _proxy_intelligence("GET", f"/assessments/{a_id}/compare/{b_id}")


@router.get("/intelligence/metrics")
async def intel_metrics():
    return await _proxy_intelligence("GET", "/metrics")


@router.get("/intelligence/schema")
async def intel_schema():
    return await _proxy_intelligence("GET", "/schema")


@router.get("/intelligence/review")
async def intel_review_page():
    return await _proxy_intelligence("GET", "/review")


# ---------------------------------------------------------------------------
# Durable Completed-Job Archive (Milestone A) — pass-through mirrors of the
# CRM extension's /archive/* endpoints: archived jobs, candidate results,
# assessment drafts (incl. approve/reject/request-research), artifacts,
# retry lineage, retry-from-archive and schema status.
# ---------------------------------------------------------------------------

async def _proxy_archive(method: str, sub_path: str, body=None,
                         params: Optional[dict] = None):
    """Forward to Core's /api/v2/crm/archive/* (pure transport)."""
    try:
        kwargs = {}
        if body is not None:
            kwargs["json"] = body
        if params:
            kwargs["params"] = {k: v for k, v in params.items()
                                if v is not None}
        resp = await core_client._request(
            method, core_client.ingestion_base_url,
            f"/api/v2/crm/archive{sub_path}", **kwargs)
        return Response(
            content=resp.content,
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type"),
        )
    except httpx.HTTPStatusError as e:
        raise HTTPException(
            status_code=e.response.status_code, detail=e.response.text)


@router.get("/archive/jobs")
async def archive_list_jobs(session_id: Optional[str] = None,
                            state: Optional[str] = None,
                            limit: int = 50,
                            offset: int = 0,
                            order: str = "desc"):
    return await _proxy_archive(
        "GET", "/jobs", params={
            "session_id": session_id, "state": state, "limit": limit,
            "offset": offset, "order": order})


@router.get("/archive/jobs/{job_id}")
async def archive_get_job(job_id: str):
    return await _proxy_archive("GET", f"/jobs/{job_id}")


@router.get("/archive/jobs/{job_id}/results")
async def archive_get_results(job_id: str):
    return await _proxy_archive("GET", f"/jobs/{job_id}/results")


@router.get("/archive/jobs/{job_id}/candidates/{candidate_id}")
async def archive_get_candidate(job_id: str, candidate_id: str):
    return await _proxy_archive(
        "GET", f"/jobs/{job_id}/candidates/{candidate_id}")


@router.get("/archive/jobs/{job_id}/lineage")
async def archive_get_lineage(job_id: str):
    return await _proxy_archive("GET", f"/jobs/{job_id}/lineage")


@router.get("/archive/jobs/{job_id}/drafts")
async def archive_list_drafts(job_id: str,
                              review_status: Optional[str] = None,
                              limit: int = 100,
                              offset: int = 0):
    return await _proxy_archive(
        "GET", f"/jobs/{job_id}/drafts", params={
            "review_status": review_status, "limit": limit,
            "offset": offset})


@router.get("/archive/jobs/{job_id}/artifacts")
async def archive_list_artifacts(job_id: str):
    return await _proxy_archive("GET", f"/jobs/{job_id}/artifacts")


@router.post("/archive/jobs/{job_id}/retry")
async def archive_retry_job(job_id: str, body: dict):
    return await _proxy_archive("POST", f"/jobs/{job_id}/retry", body)


@router.get("/archive/drafts")
async def archive_list_all_drafts(review_status: Optional[str] = None,
                                 limit: int = 100,
                                 offset: int = 0):
    return await _proxy_archive(
        "GET", "/drafts", params={
            "review_status": review_status, "limit": limit,
            "offset": offset})


@router.get("/archive/drafts/{draft_id}")
async def archive_get_draft(draft_id: str):
    return await _proxy_archive("GET", f"/drafts/{draft_id}")


@router.post("/archive/drafts/{draft_id}/approve")
async def archive_approve_draft(draft_id: str, body: dict):
    return await _proxy_archive("POST", f"/drafts/{draft_id}/approve", body)


@router.post("/archive/drafts/{draft_id}/reject")
async def archive_reject_draft(draft_id: str, body: dict):
    return await _proxy_archive("POST", f"/drafts/{draft_id}/reject", body)


@router.post("/archive/drafts/{draft_id}/request-research")
async def archive_request_research(draft_id: str, body: dict):
    return await _proxy_archive(
        "POST", f"/drafts/{draft_id}/request-research", body)


@router.get("/archive/research-requests")
async def archive_list_research_requests(status_filter: Optional[str] = None,
                                         limit: int = 100):
    return await _proxy_archive(
        "GET", "/research-requests", params={
            "status_filter": status_filter, "limit": limit})


@router.get("/archive/artifacts/{artifact_id}/content")
async def archive_read_artifact(artifact_id: str):
    return await _proxy_archive("GET", f"/artifacts/{artifact_id}/content")


@router.get("/archive/schema")
async def archive_schema():
    return await _proxy_archive("GET", "/schema")


@router.get("/intelligence/assessments/{assessment_id}/report")
async def intel_assessment_report(assessment_id: str):
    return await _proxy_intelligence(
        "GET", f"/assessments/{assessment_id}/report")


@router.get("/intelligence/apollo/readiness")
async def intel_apollo_readiness():
    """Zero-credit Apollo auth readiness (proxied from Core)."""
    return await _proxy_intelligence("GET", "/apollo/readiness")


@router.post("/intelligence/request-research")
async def intel_request_research(body: dict):
    return await _proxy_intelligence(
        "POST", "/request-research", body)


@router.get("/intelligence/research-requests/{request_id}")
async def intel_research_request_status(request_id: str):
    return await _proxy_intelligence("GET", f"/research-requests/{request_id}")


@router.post("/intelligence/research-requests/{request_id}/execute")
async def intel_research_request_execute(request_id: str):
    # Pure transport: the Core enforces the trusted service principal.
    return await _proxy_intelligence(
        "POST", f"/research-requests/{request_id}/execute")


# ---------------------------------------------------------------------------
# ERP import workflow (Phase 3 of the PostgreSQL Business Intelligence
# program): thin passthrough subtree.  The CRM extension enforces all
# semantics (tenant scoping, permissions, staging, approval, commit).
# ---------------------------------------------------------------------------

@router.api_route("/imports/{path:path}", methods=["GET", "POST"])
async def crm_imports_passthrough(path: str, request: Request):
    """Forward /api/v2/crm/imports/* to Core (body passthrough)."""
    try:
        kwargs: dict = {}
        body = await request.body()
        if body:
            kwargs["content"] = body
            content_type = request.headers.get("content-type")
            if content_type:
                kwargs["headers"] = {"Content-Type": content_type}
        resp = await core_client._request(
            request.method, core_client.ingestion_base_url,
            f"/api/v2/crm/imports/{path}", **kwargs)
        return Response(
            content=resp.content,
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type"),
        )
    except httpx.HTTPStatusError as e:
        raise HTTPException(
            status_code=e.response.status_code,
            detail=e.response.text)


# ---------------------------------------------------------------------------
# Company-level campaign tracking + audience planning + Phase 5 campaign
# governance: thin passthrough subtree.  The CRM extension enforces all
# semantics (tenant scoping, permissions, trusted principal, addressed
# invariant, selection/exclusion/settings lifecycles).
#
# Transport bounds and trust rules (Spec 038 Phase 5):
# - identity headers are rebuilt from scratch by ``core_client`` from the
#   authenticated Gateway principal (client-supplied ``X-Retriva-User`` /
#   ``X-Service-Principal`` values are never forwarded); only Content-Type
#   is merged here;
# - fixed CRM origin and fixed path prefix only (no arbitrary downstream
#   URL/host/path), with traversal/control characters refused;
# - request/response size and timeout bounds;
# - CRM typed status codes and ``{"code","message"}`` envelopes are
#   preserved verbatim (never rewritten, never turned into a generic
#   HTTPException detail or a RAG fallback).
# ---------------------------------------------------------------------------

CAMPAIGN_PROXY_MAX_BODY = 1_048_576          # 1 MiB JSON/upload ceiling
CAMPAIGN_PROXY_MAX_RESPONSE = 5_242_880      # 5 MiB response ceiling
CAMPAIGN_PROXY_TIMEOUT = 30.0                # seconds

_CAMPAIGN_PATH_FORBIDDEN = ("..", "://", "\\", "\x00", "\n", "\r")

#: Spec 049 §8.6 / D-16 / ADR-048 Decision 6: CRM subpaths that are never
#: public gateway API in v1.  The read-only presence check and the
#: organization directory are reached only by the gateway chat tools (via
#: the ingestion base URL, with the tools' trusted-attachment guards).
#: Unconditional: independent of AGENT_CRM_PRESENCE_TOOLS_ENABLED.
_CAMPAIGN_PROXY_DENIED_PREFIXES = ("addressed-history/presence",
                                   "organizations/directory")


def _campaign_path_denied(path: str) -> bool:
    """True when the canonical campaign subpath is on the denylist."""
    canonical = (path or "").rstrip("/").lower()
    return any(canonical == prefix or canonical.startswith(prefix + "/")
               for prefix in _CAMPAIGN_PROXY_DENIED_PREFIXES)


def _campaign_path_safe(path: str) -> bool:
    """Reject traversal, separators, query/fragment injection and
    residual percent-encoding before the path is forwarded.

    ASGI decodes the request target once; a client can therefore send
    ``%252e`` and leave ``%2e`` in ``scope["path"]``.  Validate the
    decoded value repeatedly so the forwarded path cannot be decoded a
    second time by Core into ``..``.
    """
    from urllib.parse import unquote

    candidate = path or ""
    decoded = candidate
    for _ in range(4):
        if any(token in decoded for token in _CAMPAIGN_PATH_FORBIDDEN):
            return False
        if decoded.startswith("/") or "//" in decoded:
            return False
        if "?" in decoded or "#" in decoded:
            return False
        lowered = decoded.lower()
        if any(token in lowered for token in ("%2e", "%2f", "%5c")):
            return False
        next_value = unquote(decoded)
        if next_value == decoded:
            return True
        decoded = next_value
    return False


def _gateway_error(status_code: int, code: str, message: str) -> Response:
    """Bounded, content-free Gateway transport error envelope."""
    import json as _json
    return Response(
        content=_json.dumps({"code": code, "message": message}),
        status_code=status_code,
        media_type="application/json",
    )


@router.get("/campaign-governance/health")
async def campaign_governance_health():
    """Bounded registration/dependency status (Spec 038 Phase 5).

    No tenant/user/resource ids, no origins, no config secrets, no raw
    errors.  Read-only: never registers routes, grants, or state.
    """
    required = {
        "get_campaign", "list_campaigns", "get_campaign_lineage",
        "revoke_addressed_event", "get_campaign_history_batch",
        "list_campaign_history_rows", "review_campaign_history_row",
        "commit_campaign_history_batch", "get_campaign_history_receipt",
        "amend_campaign_history", "explain_campaign_eligibility",
        "evaluate_campaign_eligibility", "get_active_grace_policy",
        "list_grace_policy_versions", "create_grace_policy_draft",
        "submit_grace_policy", "review_grace_policy",
        "approve_grace_policy", "activate_grace_policy",
        "rollback_grace_policy", "revoke_grace_policy",
        "list_campaign_exclusions", "get_campaign_exclusion",
        "propose_campaign_exclusion", "review_campaign_exclusion",
        "approve_campaign_exclusion", "activate_campaign_exclusion",
        "revoke_campaign_exclusion", "supersede_campaign_exclusion",
        "expire_campaign_exclusion",
        "preview_campaign_exclusion_impact",
        "list_competitor_proposal_signals",
    }
    try:
        from retriva_gateway.agent.tools import (
            build_campaign_governance_tools,
        )
        names = {t.name for t in build_campaign_governance_tools()}
        tool_count = len(names)
        tools_ok = required <= names
    except Exception:
        tool_count = 0
        tools_ok = False
    proxy_routes = [r for r in router.routes
                    if getattr(r, "path", "").endswith(
                        "/campaigns/{path:path}")]
    # Consoles are CRM-served pages proxied by the campaigns subtree.
    console_surfaces = "crm_served_via_campaign_proxy"
    auth_mode = ("trusted" if settings.GATEWAY_ENABLE_AUTH
                 else "none_attribution_only")
    return {
        "status": "ok" if tools_ok and proxy_routes else "degraded",
        "campaign_proxy_registered": bool(proxy_routes),
        "campaign_tool_count": tool_count,
        "campaign_tools_ok": tools_ok,
        "console_surfaces": console_surfaces,
        "permission_vocabulary_expected": "final_v1",
        "interim_mapping_expected_absent": True,
        "auth_mode": auth_mode,
    }


@router.api_route("/campaigns", methods=["GET", "POST", "PUT", "PATCH"])
@router.api_route("/campaigns/", methods=["GET", "POST", "PUT", "PATCH"])
async def crm_campaigns_root(request: Request):
    """Forward the campaign collection root without the slash-redirect loop.

    Core declares the collection at ``/campaigns`` (no trailing slash).
    Forwarding ``/campaigns/`` makes Core answer 307 back to the
    slash-less path, which the proxy would return to the client as an
    unusable redirect.  The root route therefore forwards the canonical
    upstream path explicitly.
    """
    return await crm_campaigns_passthrough("", request)


@router.api_route("/campaigns/{path:path}", methods=["GET", "POST",
                                                    "PUT", "PATCH"])
async def crm_campaigns_passthrough(path: str, request: Request):
    """Forward /api/v2/crm/campaigns/* to Core (body/query passthrough)."""
    if not _campaign_path_safe(path):
        return _gateway_error(
            400, "INVALID_PROXY_PATH",
            "the requested campaign path is not allowed")
    if _campaign_path_denied(path):
        return _gateway_error(
            404, "NOT_FOUND",
            "the requested campaign path is not available")
    body = await request.body()
    if len(body) > CAMPAIGN_PROXY_MAX_BODY:
        return _gateway_error(
            413, "REQUEST_TOO_LARGE",
            "the campaign request body exceeds the proxy limit")
    try:
        from urllib.parse import parse_qsl
        kwargs: dict = {"timeout": CAMPAIGN_PROXY_TIMEOUT}
        if body:
            kwargs["content"] = body
            content_type = request.headers.get("content-type")
            if content_type:
                # Only the content type is merged; identity headers are
                # reconstructed by core_client from the trusted principal.
                kwargs["headers"] = {"Content-Type": content_type}
        # Preserve ordering/duplicates and blank values exactly.
        params = parse_qsl(request.url.query, keep_blank_values=True)
        # Child paths use the canonical slash-less Core route.  Only the
        # collection root is special because Core declares it without a
        # trailing slash; stripping a child's final slash prevents a
        # second upstream 307 back to the same proxy path.
        canonical_path = (path or "").rstrip("/")
        upstream_path = "/api/v2/crm/campaigns" + (
            f"/{canonical_path}" if canonical_path else "")
        resp = await core_client._request(
            request.method, core_client.ingestion_base_url,
            upstream_path,
            params=params or None,
            **kwargs)
        if len(resp.content) > CAMPAIGN_PROXY_MAX_RESPONSE:
            return _gateway_error(
                502, "UPSTREAM_RESPONSE_TOO_LARGE",
                "the campaign response exceeds the proxy limit")
        return Response(
            content=resp.content,
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type"),
        )
    except httpx.HTTPStatusError as e:
        # Preserve the CRM typed status code and envelope verbatim.
        return Response(
            content=e.response.content,
            status_code=e.response.status_code,
            media_type=e.response.headers.get("content-type")
            or "application/json")
    except (httpx.TimeoutException, httpx.TransportError):
        return _gateway_error(
            504, "UPSTREAM_TIMEOUT",
            "the campaign service did not answer within the bound")


# ---------------------------------------------------------------------------
# ERP customer identity: thin passthrough subtree (source-system
# registry, ERP customer-code lookup, merge-safe resolution,
# hierarchical TXT export staging).  The CRM extension enforces all
# tenant scoping, permissions and privacy semantics.
# ---------------------------------------------------------------------------

@router.api_route("/erp/{path:path}", methods=["GET", "POST"])
async def crm_erp_passthrough(path: str, request: Request):
    """Forward /api/v2/crm/erp/* to Core (body passthrough)."""
    try:
        kwargs: dict = {}
        body = await request.body()
        if body:
            kwargs["content"] = body
            content_type = request.headers.get("content-type")
            if content_type:
                kwargs["headers"] = {"Content-Type": content_type}
        query = request.url.query
        resp = await core_client._request(
            request.method, core_client.ingestion_base_url,
            f"/api/v2/crm/erp/{path}",
            params=dict(kv.split("=", 1) for kv in query.split("&")
                        if kv) or None,
            **kwargs)
        return Response(
            content=resp.content,
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type"),
        )
    except httpx.HTTPStatusError as e:
        raise HTTPException(
            status_code=e.response.status_code,
            detail=e.response.text)


# ---------------------------------------------------------------------------
# ACP reference cohorts: thin passthrough subtree (Spec 019 cohort
# lifecycle — proposal, review, approval, immutable snapshots).  The
# CRM extension enforces all tenant scoping, permissions, snapshot
# immutability and audit semantics.
# ---------------------------------------------------------------------------

@router.api_route("/acp/{path:path}", methods=["GET", "POST"])
async def crm_acp_passthrough(path: str, request: Request):
    """Forward /api/v2/crm/acp/* workflow paths to Core (body
    passthrough).  Legacy single- and two-segment /acp/{kb_id}[/text|
    /update] routes above keep precedence for their exact paths."""
    try:
        kwargs: dict = {}
        body = await request.body()
        if body:
            kwargs["content"] = body
            content_type = request.headers.get("content-type")
            if content_type:
                kwargs["headers"] = {"Content-Type": content_type}
        query = request.url.query
        resp = await core_client._request(
            request.method, core_client.ingestion_base_url,
            f"/api/v2/crm/acp/{path}",
            params=dict(kv.split("=", 1) for kv in query.split("&")
                        if kv) or None,
            **kwargs)
        return Response(
            content=resp.content,
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type"),
        )
    except httpx.HTTPStatusError as e:
        raise HTTPException(
            status_code=e.response.status_code,
            detail=e.response.text)
