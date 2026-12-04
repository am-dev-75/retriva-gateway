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
Generic typed tools for the Gateway chat agent loop.

Tools are *typed operations* backed by the Gateway's existing proxy routes
(which proxy Core / extension routes).  The Gateway contains NO CRM
qualification logic — it only forwards validated, schema-checked calls.

Design rules (see docs/adr/0001-extension-tools-for-chat-agent-loop.md):

- Tool definitions are JSON-schema validated before execution.
- Trusted context (session_id, kb_id, collection) is injected by the loop;
  the model may only SELECT among identifiers exposed in the request context
  (e.g. attachment IDs listed for the current session).  Model-supplied
  identifiers that are not in the trusted set are rejected.
- Arbitrary internal HTTP routes are never exposed; only registered tools.
- Every tool result is JSON-serializable and bounded in size.
"""

from __future__ import annotations

import json
import re
import dataclasses
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Awaitable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from loguru import logger

from retriva_gateway.config import settings
from retriva_gateway.agent.tool_effects import validate_effect
from retriva_gateway.core.client import core_client
from retriva_gateway.core.context import get_correlation_id


def _public_url(path: str) -> str:
    """Absolute, browser-reachable URL for a gateway-served path.

    Only a root-relative CRM path is accepted.  Scheme-relative and
    foreign-origin inputs are reduced to the configured public origin so
    a server/tool payload can never turn into an open redirect.
    """
    base = (getattr(settings, "GATEWAY_PUBLIC_URL", "") or "").rstrip("/")
    candidate = (path or "").strip()
    if not candidate.startswith("/") or candidate.startswith("//"):
        return base
    return f"{base}{candidate}"


def _public_review_url(review_url: Optional[str]) -> str:
    """Absolute, trusted review URL for chat presentation.

    Trust only the path of a CRM-served review URL; the origin always
    comes from ``GATEWAY_PUBLIC_URL``.  This preserves clickable links
    without accepting an arbitrary origin from upstream payloads.
    """
    from urllib.parse import urlsplit

    raw = (review_url or "").strip()
    if not raw:
        return _public_url("")
    if raw.startswith("/") and not raw.startswith("//"):
        return _public_url(raw)
    parts = urlsplit(raw)
    if parts.path.startswith("/api/v2/crm/"):
        query = f"?{parts.query}" if parts.query else ""
        return _public_url(parts.path + query)
    # An unexpected URL is not a review link: land on the campaign
    # console registry rather than the site root.
    return _public_url("/api/v2/crm/campaigns/console")


def _import_commit_conflict_guidance(message: str) -> Optional[str]:
    """Actionable suffix for commit-time domain/identifier conflicts."""
    text = message or ""
    if "is actively held by organization" not in text:
        return None
    if "disposition CREATE_ORGANIZATION" in text:
        return (
            " The failing row was proposed as a NEW organization, so "
            "'Use selected match' does not apply to it. Reject the row "
            "(row decision API, or the review console while the batch "
            "is in review) and commit the remaining rows, or discard "
            "this batch and restage the file so the holder is surfaced "
            "for match selection. The batch rolled back atomically and "
            "stays retryable; the partial-commit policy cannot skip an "
            "apply-time domain/identifier conflict.")
    if "disposition UPDATE_EXISTING" in text:
        return (
            " The failing row is linked to an organization that is not "
            "the active holder. If the row can still be selected in "
            "review, choose the holder with 'Use selected match'; "
            "otherwise reject the row (row decision API, or the review "
            "console while the batch is in review) or restage the file. "
            "The batch rolled back atomically and stays retryable; the "
            "partial-commit policy cannot skip an apply-time "
            "domain/identifier conflict.")
    return (
        " The batch rolled back atomically and is retryable. Resolve the "
        "conflict in the import review: link the conflicting row to the "
        "holder organization with 'Use selected match' when the row is "
        "AMBIGUOUS_MATCH, or reject the row, then approve and commit "
        "again. The partial-commit policy cannot skip an apply-time "
        "domain/identifier conflict.")


# ---------------------------------------------------------------------------
# Tool definition
# ---------------------------------------------------------------------------

@dataclass
class ToolDefinition:
    """A typed chat tool with a JSON-schema parameter contract."""

    name: str
    description: str
    # JSON schema for the `parameters` object (OpenAI function-calling shape).
    parameters: Dict[str, Any]
    # Async executor: (arguments, ctx) -> JSON-serializable result.
    # `ctx` is a TrustedContext; executors MUST use it over model input.
    execute: Callable[[Dict[str, Any], "ToolContext"], Awaitable[Dict[str, Any]]]
    # Spec 050 D-31: what executing the tool does.  Required and closed
    # (READ, SESSION_ARTIFACT, STAGING, PAID_COMPUTE, STATE_CHANGE; see
    # agent/tool_effects.py).  Admission levels filter on it.
    effect: str
    # Whether the tool mutates state (used for extra logging/allow-lists).
    destructive: bool = False

    def __post_init__(self) -> None:
        validate_effect(self.effect, self.destructive, self.name)


@dataclass
class ToolContext:
    """Trusted request context injected into every tool execution.

    The model never supplies these values; they come from the authenticated
    request.  `allowed_attachment_ids` bounds which attachments the model
    may reference (session-scoped).  `claimed_confirmation` (Spec 001
    Phase C, addendum D-3) is a server-set, immutable ClaimedConfirmation
    context populated only by the Gateway after a successful atomic
    confirmation claim: it is not part of any model-visible tool
    schema, cannot be supplied through tool arguments or ChatRequest,
    is immutable during the loop, is cleared at loop completion, and is
    consumed only by the matching ACP activation tool (unrelated tools
    ignore it).
    """

    session_id: str
    kb_id: str
    collection_name: str = ""
    allowed_attachment_ids: List[str] = field(default_factory=list)
    correlation_id: str = ""
    claimed_confirmation: Optional["object"] = None
    #: The raw user request text for this turn (trusted request content,
    #: never model output).  Used ONLY by the deterministic
    #: explicit-intent guard for consequential campaign-governance
    #: tools (Spec 038 Phase 5); it is not part of any tool schema.
    user_message: str = ""
    #: Trusted session-scoped campaign-history import context, resolved
    #: by the Gateway from the CRM (never model- or request-body-supplied):
    #: the staged batch for this chat session and its rows.  Used ONLY by
    #: the import intent guard to resolve a definite anaphor ("il batch")
    #: and to bind row decisions to the already-staged batch.
    import_batch_context: Optional[Dict[str, Any]] = None
    #: Resolved response language for deterministic user-facing agent-loop
    #: strings (en/it; unsupported values fall back to en).
    language: str = "en"
    #: Trusted loop flag: this assistant turn requested a campaign-history
    #: import.  Set by the loop (never model-supplied); prevents the model
    #: from creating a separate native campaign that would collide with
    #: the import's IMPORTED_HISTORICAL campaign identity.
    historical_import_in_turn: bool = False
    #: Spec 050 §9.1 (trusted; never model-supplied): the effective
    #: knowledge-base selection the ``search_knowledge_base`` tool may
    #: search, the normalized request filters and mode it applies, the
    #: operator-managed system KB id (revision 5), and the turn's
    #: citation accumulator (§9.4).
    kb_ids: List[str] = field(default_factory=list)
    kb_filters: Optional[List[Dict[str, Any]]] = None
    kb_filter_mode: str = "soft"
    system_kb_id: str = ""
    citation_sink: Optional[List[Dict[str, Any]]] = None


class ToolExecutionError(Exception):
    """Raised when a tool call cannot be executed as requested."""

    def __init__(self, code: str, message: str, http_status: int = 400):
        self.code = code
        self.message = message
        self.http_status = http_status
        super().__init__(message)


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _validate_against_schema(args: Dict[str, Any], schema: Dict[str, Any]) -> Optional[str]:
    """Lightweight JSON-schema validation (type/required/enum).

    Avoids a hard jsonschema dependency; covers the subset used by the
    registered tools.  Returns an error message or None.
    """
    if schema.get("type") != "object":
        return "tool parameters schema must be an object"
    properties = schema.get("properties", {})
    required = schema.get("required", [])
    for key in required:
        if key not in args:
            return f"missing required parameter: {key}"
    for key, value in args.items():
        if key not in properties:
            return f"unknown parameter: {key}"
        prop = properties[key]
        expected = prop.get("type")
        if expected == "string" and not isinstance(value, str):
            return f"parameter {key} must be a string"
        if expected == "integer" and not isinstance(value, int):
            return f"parameter {key} must be an integer"
        if expected == "boolean" and not isinstance(value, bool):
            return f"parameter {key} must be a boolean"
        if expected == "array" and not isinstance(value, list):
            return f"parameter {key} must be a list"
        if "enum" in prop and value not in prop["enum"]:
            return f"parameter {key} must be one of {prop['enum']}"
    return None


def _validate_context_identifier(
    value: str,
    allowed: List[str],
    what: str,
) -> None:
    """Reject model-supplied identifiers outside the trusted context."""
    if value and allowed and value not in allowed:
        raise ToolExecutionError(
            "identifier_not_allowed",
            f"The supplied {what} is not part of the current trusted "
            "request context. Choose one of the identifiers provided in "
            "the session context.",
            http_status=403,
        )


# ---------------------------------------------------------------------------
# CRM Assistant tools (backed by the EXISTING Gateway CRM proxy routes)
# ---------------------------------------------------------------------------

def _crm_typed_error(response) -> tuple:
    """Extract the bounded CRM typed envelope (status, code, message).

    Spec 038 Phase 5: CRM workflow failures stay typed through the tool
    boundary — never rewritten into a generic message and never turned
    into retrieval evidence.
    """
    status = int(getattr(response, "status_code", 502) or 502)
    try:
        payload = response.json()
    except Exception:
        payload = None
    if isinstance(payload, dict):
        code = str(payload.get("code") or "").strip()
        message = str(payload.get("message") or "").strip()
        if code:
            return status, code[:96], (message or code)[:500]
    return status, "upstream_error", \
        f"CRM API returned {status}"


async def _crm_request(method: str, path: str, **kwargs) -> Dict[str, Any]:
    """Call Core's ingestion API via the shared core_client (no CRM logic)."""
    import httpx
    try:
        resp = await core_client._request(method, core_client.ingestion_base_url, path, **kwargs)
        return resp.json()
    except httpx.HTTPStatusError as e:
        status, code, message = _crm_typed_error(e.response)
        raise ToolExecutionError(
            code,
            message,
            http_status=status,
        )


async def _crm_request_bytes(
        method: str, path: str, **kwargs) -> Tuple[bytes, Dict[str, str]]:
    """Call Core's ingestion API and return raw bytes + response headers."""
    import httpx
    try:
        resp = await core_client._request(
            method, core_client.ingestion_base_url, path, **kwargs)
        return resp.content, dict(resp.headers)
    except httpx.HTTPStatusError as e:
        status, code, message = _crm_typed_error(e.response)
        raise ToolExecutionError(code, message, http_status=status)


async def _tool_qualify_candidates(args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    attachment_id = args.get("attachment_id", "")
    if not attachment_id or not ctx.allowed_attachment_ids:
        raise ToolExecutionError(
            "missing_attachment",
            "Attach a supported candidate workbook to the current chat session first.",
        )
    if attachment_id not in ctx.allowed_attachment_ids:
        raise ToolExecutionError(
            "identifier_not_allowed",
            "attachment_id is not an attachment of the current chat session.",
            http_status=403,
        )
    payload: Dict[str, Any] = {
        "session_id": ctx.session_id,
        "attachment_id": attachment_id,
        "kb_id": ctx.kb_id,
    }
    if ctx.collection_name:
        payload["collection_name"] = ctx.collection_name
    result = await _crm_request("POST", "/api/v2/crm/qualify", json=payload)
    # Duplicate-job protection: the backend returns the EXISTING job when a
    # non-terminal job for the same (session, attachment, KB) is already
    # running.  Surface this explicitly so the model monitors instead of
    # retrying.
    if result.get("status") == "already_running":
        result["note"] = (
            "A qualification job for this attachment is already running in "
            "this session. Monitor it with get_qualification_job instead of "
            "starting a new one."
        )
    return result


async def _tool_list_qualification_jobs(args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """List THIS session's qualification jobs (trusted session context).

    Enables cross-turn job resumption: the model does not need to remember
    job IDs from conversation text — the backend associates jobs with the
    trusted session server-side.
    """
    return await _crm_request(
        "GET", f"/api/v2/crm/sessions/{ctx.session_id}/jobs"
    )


async def _get_owned_job(job_id: str, ctx: ToolContext) -> Dict[str, Any]:
    """Fetch a job and enforce SERVER-SIDE session ownership.

    The job record carries the session_id that created it.  A tool call from
    a different chat session is rejected with 403 BEFORE any job data is
    returned.  This is enforced in the tool executor (server-side), not by
    the system prompt — the model cannot talk its way past it.
    """
    job = await _crm_request("GET", f"/api/v2/crm/jobs/{job_id}")
    job_session = job.get("session_id") or ""
    if job_session and ctx.session_id and job_session != ctx.session_id:
        raise ToolExecutionError(
            "job_not_in_session",
            "This qualification job does not belong to the current chat "
            "session.",
            http_status=403,
        )
    return job


async def _tool_get_qualification_job(args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    job_id = args.get("job_id", "")
    if not job_id or not job_id.startswith("job_"):
        raise ToolExecutionError("invalid_job_id", "job_id must be a job identifier returned by qualify_candidates")
    return await _get_owned_job(job_id, ctx)


async def _tool_get_qualification_results(args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    job_id = args.get("job_id", "")
    if not job_id or not job_id.startswith("job_"):
        raise ToolExecutionError("invalid_job_id", "job_id must be a job identifier returned by qualify_candidates")
    # Ownership is enforced inside the results endpoint via the job lookup
    # below; the results route itself is only reachable for owned jobs.
    await _get_owned_job(job_id, ctx)
    return await _crm_request("GET", f"/api/v2/crm/jobs/{job_id}/results")


async def _tool_get_qualification_report(args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """Fetch the Markdown report content for a completed job."""
    job_id = args.get("job_id", "")
    if not job_id or not job_id.startswith("job_"):
        raise ToolExecutionError("invalid_job_id", "job_id must be a job identifier returned by qualify_candidates")
    job = await _get_owned_job(job_id, ctx)
    artifact_ids = job.get("artifact_ids") or []
    if not artifact_ids:
        return {"job_id": job_id, "report": None,
                "note": "No report artifacts available for this job."}
    session_id = job.get("session_id", ctx.session_id)
    # The first artifact is the Markdown report (store_report order).
    # Artifact content is binary — fetch raw via core_client.
    resp = await core_client._request(
        "GET", core_client.ingestion_base_url,
        f"/api/v2/sessions/{session_id}/artifacts/{artifact_ids[0]}/content",
    )
    text = resp.content.decode("utf-8", errors="replace")
    # Bound the tool result: the full report is downloadable as an artifact.
    max_chars = 20000
    truncated = len(text) > max_chars
    return {
        "job_id": job_id,
        "artifact_id": artifact_ids[0],
        "media_type": "text/markdown",
        "report_markdown": text[:max_chars],
        "truncated": truncated,
        "download_hint": (
            f"Full report downloadable via session artifact {artifact_ids[0]}"
        ),
    }


async def _tool_get_qualification_artifacts(args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    job_id = args.get("job_id", "")
    if not job_id or not job_id.startswith("job_"):
        raise ToolExecutionError("invalid_job_id", "job_id must be a job identifier returned by qualify_candidates")
    job = await _get_owned_job(job_id, ctx)
    session_id = job.get("session_id", ctx.session_id)
    artifacts = []
    for artifact_id in job.get("artifact_ids") or []:
        try:
            meta = await _crm_request(
                "GET", f"/api/v2/sessions/{session_id}/artifacts/{artifact_id}"
            )
        except ToolExecutionError:
            meta = {}
        artifacts.append({
            "artifact_id": artifact_id,
            "filename": meta.get("filename"),
            "media_type": meta.get("media_type"),
            "artifact_kind": meta.get("artifact_kind"),
            "download_path": f"/api/v2/sessions/{session_id}/artifacts/{artifact_id}/content",
        })
    return {"job_id": job_id, "session_id": session_id, "artifacts": artifacts}


async def _tool_cancel_qualification_job(args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    job_id = args.get("job_id", "")
    if not job_id or not job_id.startswith("job_"):
        raise ToolExecutionError("invalid_job_id", "job_id must be a job identifier returned by qualify_candidates")
    # Server-side ownership check BEFORE cancelling another session's job.
    await _get_owned_job(job_id, ctx)
    # Belt-and-braces: the trusted session is also enforced by the backend
    # cancel endpoint itself.
    return await _crm_request(
        "POST", f"/api/v2/crm/jobs/{job_id}/cancel",
        params={"session_id": ctx.session_id},
    )


async def _tool_get_qualification_readiness(args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """Preflight: web-research provider readiness + ACP/CCO readiness."""
    return await _crm_request("GET", "/api/v2/crm/readiness")


def build_crm_tools() -> List[ToolDefinition]:
    """Typed CRM Assistant chat tools.

    Backed exclusively by the existing CRM proxy routes; the Gateway holds
    no qualification logic.  Identifiers the model may choose are bounded:
    attachment IDs must belong to the current session; job IDs must be
    job_… identifiers previously returned by the pipeline.
    """
    tools = [
        ToolDefinition(
            name="get_qualification_readiness",
            effect="READ",
            description=(
                "Report qualification readiness: active GLOBAL ACP, usable "
                "authoritative GLOBAL CCO, job-level blocking_reasons, and Web "
                "Research warnings. No KB selection is required. Call BEFORE "
                "qualify_candidates. GENERAL_WEB degradation alone is not a "
                "blocker: with official-site research enabled, invoke the "
                "workflow even for an unparsed workbook. The workflow verifies "
                "domains and defers only candidates requiring unavailable "
                "external discovery. Do not infer candidate capability here. "
                "Preserve explicit job-level blockers, including mock-only "
                "configuration or unavailable qualification service."
            ),
            parameters={"type": "object", "properties": {}, "required": []},
            execute=_tool_get_qualification_readiness,
        ),
        ToolDefinition(
            name="qualify_candidates",
            effect="PAID_COMPUTE",
            description=(
                "Start the deterministic Prospect Discovery & Qualification "
                "pipeline for an attachment in the current chat session. "
                "The attachment must already be uploaded to the session. "
                "Invoke on workbook qualification requests unless readiness "
                "reports a true job-level blocker. Uses active global ACP/CCO, "
                "not a KB-selected profile. GENERAL_WEB is not mandatory when "
                "official-site research is enabled: the workflow parses the "
                "workbook, verifies supplied official websites, selects "
                "VERIFIED_DOMAIN_RESEARCH per candidate, and defers candidates "
                "requiring unavailable external discovery. Do not pre-parse "
                "or make candidate research decisions in chat. "
                "Returns a job_id for monitoring. If a job for the same "
                "attachment is already running in this session, the existing "
                "job is returned (status already_running) — do NOT start "
                "another one. Never simulates results."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "attachment_id": {
                        "type": "string",
                        "description": "Attachment ID from the current session (must be one of the session's attachments).",
                    },
                },
                "required": ["attachment_id"],
            },
            execute=_tool_qualify_candidates,
        ),
        ToolDefinition(
            name="list_qualification_jobs",
            effect="READ",
            description=(
                "List the qualification jobs of the CURRENT chat session "
                "(server-side session association — use this to find a job "
                "started in an earlier turn instead of guessing job IDs)."
            ),
            parameters={"type": "object", "properties": {}, "required": []},
            execute=_tool_list_qualification_jobs,
        ),
        ToolDefinition(
            name="get_qualification_job",
            effect="READ",
            description=(
                "Get the status of an asynchronous qualification job: state, "
                "progress, stage detail, candidate/result counts, warnings, "
                "ACP/CCO versions, analysis mode."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "job_id": {"type": "string", "description": "Job ID returned by qualify_candidates."},
                },
                "required": ["job_id"],
            },
            execute=_tool_get_qualification_job,
        ),
        ToolDefinition(
            name="get_qualification_results",
            effect="READ",
            description=(
                "Retrieve the structured qualification results of a "
                "COMPLETED job: per-candidate official scores (0.0-1.0), "
                "official verdicts, evidence, extraction/truncation stats, "
                "and artifact references. Never invent or recompute scores."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "job_id": {"type": "string", "description": "Job ID returned by qualify_candidates."},
                },
                "required": ["job_id"],
            },
            execute=_tool_get_qualification_results,
        ),
        ToolDefinition(
            name="get_qualification_report",
            effect="READ",
            description=(
                "Retrieve the official Markdown qualification report of a "
                "completed job (bounded excerpt; full report downloadable "
                "as a session artifact)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "job_id": {"type": "string", "description": "Job ID returned by qualify_candidates."},
                },
                "required": ["job_id"],
            },
            execute=_tool_get_qualification_report,
        ),
        ToolDefinition(
            name="get_qualification_artifacts",
            effect="READ",
            description=(
                "List the artifacts generated by a qualification job "
                "(qualification_report.md, qualification_report.xlsx) with "
                "type, filename, media type, and download reference."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "job_id": {"type": "string", "description": "Job ID returned by qualify_candidates."},
                },
                "required": ["job_id"],
            },
            execute=_tool_get_qualification_artifacts,
        ),
        ToolDefinition(
            name="cancel_qualification_job",
            effect="STATE_CHANGE",
            description="Request cancellation of a running qualification job.",
            parameters={
                "type": "object",
                "properties": {
                    "job_id": {"type": "string", "description": "Job ID returned by qualify_candidates."},
                },
                "required": ["job_id"],
                "additionalProperties": False,
            },
            execute=_tool_cancel_qualification_job,
            destructive=True,
        ),
        ToolDefinition(
            name="analyze_company_import",
            effect="STAGING",
            description=(
                "Analyze an ERP company workbook (XLSX) attached to the "
                "current chat session and stage it for review: companies, "
                "customers, suppliers, VAT/registration identifiers, "
                "domains, roles and firmographics. The analysis NEVER "
                "changes canonical business data — it produces an import "
                "batch with proposed changes, conflicts and a review URL; "
                "a human must review, approve and commit before anything "
                "is written. On a request to import companies from an "
                "attached workbook, call this tool. If profile selection "
                "is ambiguous the result says so — ask the user which "
                "profile to use instead of guessing. Never invent "
                "attachment ids. If a batch for the same workbook was "
                "already analyzed, report its status instead of "
                "re-analyzing."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "attachment_id": {
                        "type": "string",
                        "description": "Attachment ID of the ERP workbook "
                                       "in the current session.",
                    },
                    "source_system": {
                        "type": "string",
                        "description": "Source system label for the "
                                       "workbook (e.g. 'erp').",
                    },
                    "profile": {
                        "type": "string",
                        "description": "Import profile: AUTO (default) or "
                                       "an explicit label such as "
                                       "ERP_CUSTOMER_EXPORT_V1.",
                    },
                    "default_country": {
                        "type": "string",
                        "description": "Optional default country (ISO "
                                       "code) for rows without one.",
                    },
                    "notes": {
                        "type": "string",
                        "description": "Optional import notes recorded "
                                       "with the batch.",
                    },
                },
                "required": ["attachment_id"],
                "additionalProperties": False,
            },
            execute=_tool_analyze_company_import,
        ),
        ToolDefinition(
            name="stage_campaign_company_list_attachment",
            effect="STAGING",
            description=(
                "Stage a company list attached to the current chat "
                "session (CSV, XLSX or plain text) as a reviewable "
                "import batch of NEW organizations, using the governed "
                "import workflow. Use ONLY when the user explicitly "
                "asks to import/add these companies (for example while "
                "preparing a DRAFT campaign). The list is normalized "
                "and deduplicated, then analyzed into proposals with a "
                "review URL; an in-flight batch for the same attachment "
                "is reused. Canonical data is NOT changed until a human "
                "reviews, approves and commits the batch. NEVER commit "
                "the import automatically; never approve on the user's "
                "behalf. After the user confirms the commit, re-resolve "
                "the attachment and evaluate eligibility with the "
                "campaign context."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "attachment_id": {
                        "type": "string",
                        "description": "Attachment ID of the company "
                                       "list in the current session.",
                    },
                    "row_limit": {
                        "type": "integer",
                        "description": "Optional maximum number of "
                                       "rows to stage; the server "
                                       "clamps it to the configured "
                                       "import row limit.",
                    },
                },
                "required": ["attachment_id"],
                "additionalProperties": False,
            },
            execute=_tool_stage_campaign_company_list_attachment,
        ),
        ToolDefinition(
            name="commit_company_import",
            effect="STATE_CHANGE",
            description=(
                "Commit an APPROVED ERP import batch into the company "
                "database (transactional, idempotent). ONLY call this "
                "after the user EXPLICITLY asks to commit an approved "
                "import batch — never automatically after analysis, and "
                "never for a batch that is not APPROVED. The batch must "
                "have been analyzed with analyze_company_import and "
                "approved through the review workflow. Returns the "
                "reconciliation report of created/updated records."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "import_batch_id": {
                        "type": "string",
                        "description": "Import batch ID returned by "
                                       "analyze_company_import.",
                    },
                    "idempotency_key": {
                        "type": "string",
                        "description": "Optional idempotency key: "
                                       "recommitting the same approved "
                                       "batch with the same key returns "
                                       "the existing result.",
                    },
                },
                "required": ["import_batch_id"],
                "additionalProperties": False,
            },
            execute=_tool_commit_company_import,
            destructive=True,
        ),
        ToolDefinition(
            name="create_campaign",
            effect="STATE_CHANGE",
            description=(
                "Create a DRAFT outbound campaign (company-level "
                "campaign tracking). Validates campaign-code uniqueness "
                "within the tenant; the campaign is NOT activated — "
                "status stays DRAFT until a human promotes it. The "
                "human-facing identifier is the campaign_code (e.g. "
                "2026-CRA-It-SPS); campaign family, country, language "
                "and segment must be provided as explicit fields, never "
                "parsed out of the code."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "campaign_code": {
                        "type": "string",
                        "description": "Business campaign identifier "
                                       "(e.g. 2026-CRA-It-SPS).",
                    },
                    "name": {
                        "type": "string",
                        "description": "Human-readable campaign name.",
                    },
                    "campaign_family": {
                        "type": "string",
                        "description": "Campaign family (e.g. CRA).",
                    },
                    "country_code": {
                        "type": "string",
                        "description": "Country (ISO code, e.g. IT).",
                    },
                    "language_code": {
                        "type": "string",
                        "description": "Language (e.g. it).",
                    },
                    "segment_code": {
                        "type": "string",
                        "description": "Segment (e.g. SPS).",
                    },
                    "parent_campaign_id": {
                        "type": "string",
                        "description": "Optional parent campaign "
                                       "(code or ID).",
                    },
                    "description": {
                        "type": "string",
                        "description": "Optional description.",
                    },
                },
                "required": ["campaign_code", "name"],
                "additionalProperties": False,
            },
            execute=_tool_create_campaign,
        ),
        ToolDefinition(
            name="analyze_campaign_audience",
            effect="STAGING",
            description=(
                "Plan a campaign audience: evaluate every organization "
                "of the tenant against an approved selection policy and "
                "record one EXPLAINABLE decision per company "
                "(SELECT/EXCLUDE/SUPPRESS/REVIEW/DEFER). NEVER changes "
                "campaign membership; produces a selection run with a "
                "review URL. Requires an approved policy ID/name or an "
                "inline policy payload."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "campaign": {
                        "type": "string",
                        "description": "Campaign code or ID (e.g. "
                                       "2026-CRA-It-SPS).",
                    },
                    "policy_selector": {
                        "type": "string",
                        "description": "Approved selection policy (ID "
                                       "or name).",
                    },
                    "policy_payload": {
                        "type": "object",
                        "description": "Inline policy (creates a new "
                                       "DRAFT version); use only when "
                                       "the user supplied explicit "
                                       "policy values.",
                    },
                    "parameters": {
                        "type": "object",
                        "description": "Optional planning parameters.",
                    },
                },
                "required": ["campaign"],
                "additionalProperties": False,
            },
            execute=_tool_analyze_campaign_audience,
        ),
        ToolDefinition(
            name="approve_campaign_audience",
            effect="STATE_CHANGE",
            # Spec 050 revision 4 (W-4): serves a consequential intent the
            # engine reaches only through T1a, so it stays at FULL and
            # leaves NON_DESTRUCTIVE.
            destructive=True,
            description=(
                "Approve a REVIEWED selection run (NEEDS_REVIEW -> "
                "APPROVED). Approval is refused by the server while "
                "blocking REVIEW decisions remain unresolved. This does "
                "NOT commit anything yet."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "selection_run_id": {
                        "type": "string",
                        "description": "Selection run ID returned by "
                                       "analyze_campaign_audience.",
                    },
                },
                "required": ["selection_run_id"],
                "additionalProperties": False,
            },
            execute=_tool_approve_campaign_audience,
        ),
        ToolDefinition(
            name="commit_campaign_audience",
            effect="STATE_CHANGE",
            description=(
                "Commit an APPROVED selection run (transactional, "
                "idempotent). Creates or updates campaign-company "
                "associations; does NOT mark any company as addressed. "
                "ONLY call after the user EXPLICITLY asks to commit the "
                "approved audience."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "selection_run_id": {
                        "type": "string",
                        "description": "APPROVED selection run ID.",
                    },
                    "idempotency_key": {
                        "type": "string",
                        "description": "Optional idempotency key.",
                    },
                },
                "required": ["selection_run_id"],
                "additionalProperties": False,
            },
            execute=_tool_commit_campaign_audience,
            destructive=True,
        ),
        ToolDefinition(
            name="import_campaign_company_history",
            effect="STATE_CHANGE",
            # Spec 050 revision 4 (W-4): serves a consequential intent the
            # engine reaches only through T1a, so it stays at FULL and
            # leaves NON_DESTRUCTIVE.
            destructive=True,
            description=(
                "Analyze an attached campaign-history file (CSV/XLSX, "
                "profile CAMPAIGN_COMPANY_HISTORY_V1) and stage it for "
                "review: campaigns, company participation, explicit "
                "addressed confirmations and company-level outcomes. "
                "Presence in a campaign list NEVER implies the company "
                "was addressed. Analysis stages only and never commits: "
                "review, approve, and commit are separate explicit "
                "operations. Do NOT call create_campaign for the same "
                "campaign: the import commit creates or adopts the "
                "IMPORTED_HISTORICAL campaign."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "attachment_id": {
                        "type": "string",
                        "description": "Attachment ID of the "
                                       "campaign-history file in the "
                                       "current session.",
                    },
                    "campaign_code": {
                        "type": "string",
                        "description": "Optional campaign code "
                                       "argument; when supplied it "
                                       "must agree with the file-level "
                                       "campaign code after "
                                       "normalization.",
                    },
                    "source_system": {
                        "type": "string",
                        "description": "Source system label (e.g. "
                                       "outreach tool name).",
                    },
                    "notes": {
                        "type": "string",
                        "description": "Optional import notes.",
                    },
                },
                "required": ["attachment_id"],
                "additionalProperties": False,
            },
            execute=_tool_import_campaign_company_history,
        ),
        ToolDefinition(
            name="resolve_campaign_company_list_attachment",
            effect="READ",
            description=(
                "Parse a company list attached to the current chat "
                "session (CSV, XLSX or plain text), deduplicate the "
                "rows and resolve each unique company to canonical "
                "organization IDs using the accepted identity ladder. "
                "Strictly read-only: no import batch, no staging, no "
                "canonical writes. Use this for requests to check the "
                "companies in an attached list against campaign "
                "eligibility or the grace period, then call "
                "evaluate_campaign_eligibility with the returned "
                "resolved organization_ids. Ambiguous entries (several "
                "candidates) and unresolved names are reported "
                "separately; never guess an organization_id. Name-only "
                "resolutions are flagged review_required: disclose "
                "that the identity is not confirmed."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "attachment_id": {
                        "type": "string",
                        "description": "Attachment ID of the company "
                                       "list in the current session.",
                    },
                    "row_limit": {
                        "type": "integer",
                        "description": "Optional maximum number of "
                                       "rows to read; the server "
                                       "clamps it to the configured "
                                       "import row limit.",
                    },
                },
                "required": ["attachment_id"],
                "additionalProperties": False,
            },
            execute=_tool_resolve_campaign_company_list_attachment,
        ),
        ToolDefinition(
            name="get_company_campaign_history",
            effect="READ",
            description=(
                "Return the company-level campaign history of one "
                "canonical organization: campaigns considered, "
                "selected, approved, exported and ADDRESSED, "
                "company-level responses/outcomes and next-eligibility "
                "projections. Never invents responses."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "organization_id": {
                        "type": "string",
                        "description": "Canonical organization ID.",
                    },
                },
                "required": ["organization_id"],
                "additionalProperties": False,
            },
            execute=_tool_get_company_campaign_history,
        ),
        ToolDefinition(
            name="search_organizations",
            effect="READ",
            description=(
                "Resolve a company NAME to canonical organization_id(s) "
                "BEFORE any organization-scoped read such as "
                "get_company_campaign_history. Use this whenever the "
                "user names a company but no canonical organization_id "
                "is known. Matching covers legal names and aliases. On "
                "multiple matches, present them to the user and ask "
                "which one to use; never guess an identifier. Read-only: "
                "this tool changes no business data."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Company name as written by the "
                                       "user (legal, trading, or alias).",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Optional maximum number of "
                                       "matches; the server clamps it "
                                       "to 1..25 (default 10).",
                    },
                },
                "required": ["name"],
                "additionalProperties": False,
            },
            execute=_tool_search_organizations,
        ),
        ToolDefinition(
            name="mark_company_addressed",
            effect="STATE_CHANGE",
            # Spec 050 revision 4 (W-4): serves a consequential intent the
            # engine reaches only through T1a, so it stays at FULL and
            # leaves NON_DESTRUCTIVE.
            destructive=True,
            description=(
                "Record an explicit company-level ADDRESS_CONFIRMED "
                "event for one campaign. Requires campaign, canonical "
                "organization, addressed timestamp, source system, "
                "source record and a confirmation basis (external "
                "record, approved import or explicit human decision). "
                "Idempotent. Never use for mere selection or export "
                "status."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "campaign": {
                        "type": "string",
                        "description": "Campaign code or ID.",
                    },
                    "organization_id": {
                        "type": "string",
                        "description": "Canonical organization ID.",
                    },
                    "addressed_at": {
                        "type": "string",
                        "description": "Confirmed outreach timestamp "
                                       "(ISO-8601).",
                    },
                    "source_system": {
                        "type": "string",
                        "description": "Confirming source system.",
                    },
                    "source_record_id": {
                        "type": "string",
                        "description": "Confirming source reference.",
                    },
                    "confirmation_basis": {
                        "type": "string",
                        "description": "Why this counts as addressed "
                                       "(external record / approved "
                                       "import / human decision).",
                    },
                    "reason_text": {
                        "type": "string",
                        "description": "Optional free-text reason.",
                    },
                },
                "required": ["campaign", "organization_id",
                             "addressed_at", "source_system",
                             "source_record_id", "confirmation_basis"],
                "additionalProperties": False,
            },
            execute=_tool_mark_company_addressed,
        ),
        ToolDefinition(
            name="update_company_campaign_outcome",
            effect="STATE_CHANGE",
            # Spec 050 revision 4 (W-4): serves a consequential intent the
            # engine reaches only through T1a, so it stays at FULL and
            # leaves NON_DESTRUCTIVE.
            destructive=True,
            description=(
                "Record a company-level response or campaign outcome "
                "for one organization as a NEW append-only event and "
                "update the current projection. Values come from the "
                "response vocabulary (e.g. POSITIVE_RESPONSE, "
                "NO_RESPONSE, DO_NOT_CONTACT_REQUESTED) or the outcome "
                "vocabulary (e.g. CONVERTED, COMPLETED_POSITIVE)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "campaign": {
                        "type": "string",
                        "description": "Campaign code or ID.",
                    },
                    "organization_id": {
                        "type": "string",
                        "description": "Canonical organization ID.",
                    },
                    "response_status": {
                        "type": "string",
                        "description": "One of: UNKNOWN, NO_RESPONSE, "
                                       "RESPONDED, POSITIVE_RESPONSE, "
                                       "NEGATIVE_RESPONSE, "
                                       "NOT_INTERESTED, "
                                       "FOLLOW_UP_REQUESTED, "
                                       "MEETING_REQUESTED, "
                                       "OPPORTUNITY_CREATED, "
                                       "BOUNCED_OR_UNREACHABLE, "
                                       "DO_NOT_CONTACT_REQUESTED.",
                    },
                    "outcome": {
                        "type": "string",
                        "description": "One of: OPEN, "
                                       "COMPLETED_NO_RESPONSE, "
                                       "COMPLETED_NEGATIVE, "
                                       "COMPLETED_POSITIVE, CONVERTED, "
                                       "DISQUALIFIED, CANCELLED.",
                    },
                    "reason_text": {
                        "type": "string",
                        "description": "Optional free-text reason.",
                    },
                },
                "required": ["campaign", "organization_id"],
                "additionalProperties": False,
            },
            execute=_tool_update_company_campaign_outcome,
        ),
    ]


    # Spec 049 D-14: the presence/directory tools and the flag-on
    # descriptions exist only with AGENT_CRM_PRESENCE_TOOLS_ENABLED; with
    # the flag off this list is byte-identical to the previous registry.
    if settings.AGENT_CRM_PRESENCE_TOOLS_ENABLED:
        tools = _with_presence_tools(tools)
    # Spec 021 review fix 21: deployments without the CRM PostgreSQL
    # extension set AGENT_ACP_TOOLS_ENABLED=false to keep the 19
    # ACP/enrichment tool schemas off every agent-mode iteration.
    if settings.AGENT_ACP_TOOLS_ENABLED:
        tools.extend(build_acp_tools())
    # Spec 038 Phase 5: campaign governance (settings/exclusions/
    # history review, audience, eligibility, lineage).  Every tool is
    # backed by an implemented, accepted CRM route; schemas are closed
    # (additionalProperties=false), carry no tenant/URL/SQL/provider
    # inputs, and consequential operations are marked destructive.
    tools.extend(build_campaign_governance_tools())
    return tools


# ---------------------------------------------------------------------------
# Spec 038 Phase 5 — campaign governance tools
# ---------------------------------------------------------------------------

#: Consequential campaign-governance tool guard (Spec 038 Phase 5).
#:
#: The Gateway Spec 001 C1 intent taxonomy is a closed vocabulary
#: (adding an enum value requires a specification revision), so the
#: campaign-governance consequential-intent guard is enforced here, at
#: the trusted tool boundary, over the RAW user message for this turn
#: (never classifier output, never tool arguments): explicit operation
#: verb + the domain noun + the exact opaque resource id stated by the
#: user, with negation / hypothetical / quotation / documentation /
#: prompt-writing framing vetoed, and multi-stage "analyze then commit"
#: requests refused (they must stop after the non-consequential stage).
_INTENT_NEGATION = re.compile(
    r"\b(?:do\s+not|don['\u2019]?t|never|senza|avoid|non)\b", re.I)
_INTENT_HYPOTHETICAL = re.compile(
    r"\b(?:if|suppose|supposing|hypothetical|might|would|in\s+case|"
    r"nel\s+caso|immagina|ipotetico|se)\b", re.I)
_INTENT_DOC = re.compile(
    r"\b(?:how\s+(?:do|can|to|does)|what\s+is|what's|explain|"
    r"documentation|docs?|guide|example|write\s+(?:a|me)\s+"
    r"(?:prompt|doc|documentation|guide)|runbook|playbook|"
    r"according\s+to|the\s+email\s+said|the\s+following\s+text)\b",
    re.I)
_INTENT_QUESTION = re.compile(
    r"^\s*(?:was|were|is|are|has|have|had|did|does|do|which|when|"
    r"why|who|where|what)\b", re.I)
_INTENT_PAST = re.compile(
    r"\b(?:was|were|has|have|had|been|did)\b[^.]{0,80}"
    r"\b(?:activated|approved|revoked|committed|expired|superseded|"
    r"amended|corrected|proposed|reviewed|selected|excluded|matched|"
    r"rejected|decided)\b", re.I)
_INTENT_ATTRIBUTION = re.compile(
    r"\b(?:said|says|wrote|writes|told|says\s+that|states|"
    r"according\s+to|per\s+the|the\s+ticket\s+says|"
    r"the\s+email|the\s+runbook|the\s+release\s+notes)\b", re.I)
_POLITE_PREFIX = re.compile(
    r"^\s*(?:could\s+you|would\s+you|can\s+you|please|"
    r"(?:i|we)\s+would\s+like\s+to|per\s+favore)\b", re.I)
_IMPERATIVE_HEAD = re.compile(
    r"^\s*(?:please\s+)?(?:commit|amend|correct|conferma|corregg\w*|"
    r"activat\w*|attiva\w*|approv\w*|revok\w*|revoca\w*|"
    r"expir\w*|supersed\w*|roll\s?back|ripristin\w*|revert\w*|"
    r"select|exclude|reject|decide|match|scegli|esclud\w*|"
    r"rifiuta\w*|undo|annull\w*|propose|propon\w*|create|creat\w*|"
    r"update|edit\w*|submit|invia\w*|sottopon\w*|review\w*)\b",
    re.I)
_INTENT_MULTI_STAGE = re.compile(
    r"(?:analy[sz]e|analizza|stage|stages|review|reviews)\b"
    r"[^\n]{0,160}?"
    r"(?:then|and\s+then|afterwards|dopo|\band\b|;|,|\.)"
    r"[^\n]{0,80}?"
    r"\b(?:commit|commits|activate|activates|approve|approves|"
    r"revoke|revokes|amend|amends|conferma)\b", re.I)


def _resource_stated(lowered: str, resource: str) -> bool:
    if not resource:
        return False
    import re as _re
    return bool(_re.search(
        r"(?<![a-z0-9_-])" + _re.escape(resource) + r"(?![a-z0-9_-])",
        lowered))


def _quoted_span_contains(message: str, resource: str) -> bool:
    import re as _re
    for match in _re.finditer(r"[\"\u201c\u2018']([^\"\u201d\u2019']"
                              r"{0,4000})[\"\u201d\u2019']", message):
        if _resource_stated(match.group(1).lower(), resource.lower()):
            return True
    return False



# ---------------------------------------------------------------------------
# Historical campaign-import confirmation guard (incident 2026-11-05)
# ---------------------------------------------------------------------------
#
# A natural approval of a STAGED batch ("Ho revisionato e approvato il
# batch. Il suo timestamp e ...") is explicit confirmation, but the strict
# Spec 038 guard above requires an imperative verb and the exact opaque ID
# in the user's message.  This narrower guard keeps every safety veto
# (negation, hypothetical, documentation, attribution, question, quoted
# text, multi-stage) and only adds:
#   - first-person completed approval ("I reviewed and approved") as an
#     explicit confirmation, and
#   - a definite anaphor ("il batch"/"the batch") when the resource is
#     the ONE trusted batch already staged in this session, or a row of
#     that batch.
# It never auto-approves or auto-commits: the user's message must still
# contain an approval/action verb, and the tool call must target the
# trusted session batch.
_IMPORT_APPROVAL = re.compile(
    r"\b(?:ho\s+(?:rivisto|revisionato|verificato|esaminato|controllato)|"
    r"i\s+have\s+(?:reviewed|checked|verified)|"
    r"i\s+(?:reviewed|checked|verified))\b[^.!?]{0,120}?"
    r"\b(?:e\s+)?(?:approvato|approvo|confermo|confirmed|approved|"
    r"authorized)\b", re.I)
_IMPORT_ACTION = re.compile(
    r"\b(?:commit|conferm\w*|confirm\w*|approv\w*|autorizz\w*|"
    r"authoriz\w*|procedi|proceed|revision\w*|review\w*)\b", re.I)
_IMPORT_BATCH_ANAPHOR = re.compile(
    r"\b(?:il|lo|questo|the|this)\s+(?:batch|import|importazione|lotto)\b",
    re.I)
_IMPORT_ROWS_ANAPHOR = re.compile(
    r"\b(?:le|queste|the|these)\s+righe?\b|\brows?\b", re.I)
_IMPORT_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}[t\s]\d{1,2}:\d{2}(?::\d{2})?"
    r"(?:z|[+-]\d{2}:?\d{2})?", re.I)


def _batch_context_ids(ctx: ToolContext):
    context = getattr(ctx, "import_batch_context", None) or {}
    batch_id = str(context.get("batch_id") or "").strip().lower()
    row_ids = {
        str(row.get("row_id") or "").strip().lower()
        for row in (context.get("rows") or [])
        if row.get("row_id")
    }
    return batch_id, row_ids


def _require_campaign_import_intent(
        ctx: ToolContext, *, action: str, resource: str,
        allow_batch_anaphor: bool = False,
        allow_row_context: bool = False,
        require_timestamp: bool = False) -> None:
    """Fail-closed explicit-intent check for historical-import tools."""
    message = (getattr(ctx, "user_message", "") or "").strip()
    lowered = message.lower()
    resource = str(resource or "").strip().lower()
    session_batch, session_rows = _batch_context_ids(ctx)
    if not message:
        raise ToolExecutionError(
            "explicit_intent_required",
            f"{action} requires an explicit user request in this turn.")
    hypothetical_text = _POLITE_PREFIX.sub("", lowered, count=1)
    fully_quoted = bool(re.fullmatch(
        r"\s*[\"\u201c\u2018'].*[\"\u201d\u2019']\s*",
        message, re.S))
    if (not lowered or _INTENT_NEGATION.search(lowered)
            or _INTENT_HYPOTHETICAL.search(hypothetical_text)
            or _INTENT_DOC.search(lowered)
            or _INTENT_ATTRIBUTION.search(lowered)
            or _INTENT_QUESTION.search(lowered)
            or fully_quoted
            or (message.rstrip().endswith("?")
                and not _POLITE_PREFIX.match(lowered))
            or _quoted_span_contains(message, resource)):
        raise ToolExecutionError(
            "explicit_intent_required",
            f"{action} requires an explicit, non-negated, "
            "non-hypothetical user request (questions, descriptions, "
            "quoted text, and documentation never execute).")
    approval_language = bool(_IMPORT_APPROVAL.search(lowered))
    if not (approval_language or _IMPORT_ACTION.search(lowered)):
        raise ToolExecutionError(
            "explicit_intent_required",
            f"{action} requires an explicit approval or confirmation "
            "in the user's request.")
    past_match = _INTENT_PAST.search(lowered)
    past_description = bool(
        past_match and not _IMPERATIVE_HEAD.match(lowered)
        and not approval_language)
    if past_description:
        raise ToolExecutionError(
            "explicit_intent_required",
            f"{action} requires an explicit approval, not a past-tense "
            "description.")
    if _INTENT_MULTI_STAGE.search(lowered):
        raise ToolExecutionError(
            "explicit_intent_required",
            "This request combines stages. Complete the review stage "
            "first; then ask separately and explicitly for "
            f"{action} in a new turn.")
    if require_timestamp and not _IMPORT_TIMESTAMP.search(message):
        raise ToolExecutionError(
            "invalid_arguments",
            "the addressed timestamp must be stated explicitly in the "
            "user's request.")
    if _resource_stated(lowered, resource):
        return
    if (allow_batch_anaphor and resource and resource == session_batch
            and _IMPORT_BATCH_ANAPHOR.search(lowered)):
        return
    if (allow_row_context and resource and resource in session_rows
            and (_IMPORT_BATCH_ANAPHOR.search(lowered)
                 or _IMPORT_ROWS_ANAPHOR.search(lowered))):
        return
    raise ToolExecutionError(
        "explicit_intent_required",
        f"{action} requires the target of this session's staged import "
        "batch to be named explicitly.")


def _split_addressed_at(value: str, tz_name: str):
    """Return (date, HH:MM:SS) for an ISO timestamp + IANA zone.

    The supplied offset must match the IANA zone at that instant; no
    timestamp is ever guessed or substituted.
    """
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ToolExecutionError(
            "invalid_arguments",
            "addressed_at must be an ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None:
        raise ToolExecutionError(
            "invalid_arguments",
            "addressed_at must include an explicit UTC offset.")
    try:
        zone = ZoneInfo(tz_name)
    except Exception as exc:
        raise ToolExecutionError(
            "invalid_arguments",
            "addressed_timezone must be an IANA timezone.") from exc
    local = parsed.astimezone(zone)
    if local.utcoffset() != parsed.utcoffset():
        raise ToolExecutionError(
            "invalid_arguments",
            "addressed_at offset does not match addressed_timezone.")
    return local.date().isoformat(), local.strftime("%H:%M:%S")


def _require_campaign_intent(ctx: ToolContext, *, action: str,
                             verbs: tuple, nouns: tuple,
                             resource: str) -> None:
    """Fail-closed deterministic explicit-intent check (tool boundary)."""
    message = (getattr(ctx, "user_message", "") or "").strip()
    lowered = message.lower()
    resource = str(resource or "").strip().lower()
    if not message:
        raise ToolExecutionError(
            "explicit_intent_required",
            f"{action} requires an explicit user request in this turn.")
    resource_pos = lowered.find(resource) if resource else -1
    past_match = _INTENT_PAST.search(lowered)
    past_description = bool(
        past_match and not _IMPERATIVE_HEAD.match(lowered))
    hypothetical_text = _POLITE_PREFIX.sub("", lowered, count=1)
    fully_quoted = bool(re.fullmatch(
        r"\s*[\"\u201c\u2018'].*[\"\u201d\u2019']\s*",
        message, re.S))
    if (not lowered or _INTENT_NEGATION.search(lowered)
            or _INTENT_HYPOTHETICAL.search(hypothetical_text)
            or _INTENT_DOC.search(lowered)
            or _INTENT_ATTRIBUTION.search(lowered)
            or _INTENT_QUESTION.search(lowered)
            or past_description
            or fully_quoted
            or (message.rstrip().endswith("?")
                and not _POLITE_PREFIX.match(lowered))
            or _quoted_span_contains(message, resource)):
        raise ToolExecutionError(
            "explicit_intent_required",
            f"{action} requires an explicit, imperative, non-negated, "
            "non-hypothetical user request (questions, past-tense "
            "descriptions, quoted text, and documentation never "
            "execute).")
    if _INTENT_MULTI_STAGE.search(lowered):
        raise ToolExecutionError(
            "explicit_intent_required",
            "This request combines stages. Complete the analysis/review "
            "stage first; then ask separately and explicitly for "
            f"{action} in a new turn.")
    if not any(re.search(v, lowered) for v in verbs):
        raise ToolExecutionError(
            "explicit_intent_required",
            f"{action} requires the explicit operation verb in the "
            "user's request.")
    if not any(re.search(n, lowered) for n in nouns):
        raise ToolExecutionError(
            "explicit_intent_required",
            f"{action} requires the requested object to be named "
            "explicitly (grace policy / exclusion / history import).")
    if not _resource_stated(lowered, resource):
        raise ToolExecutionError(
            "explicit_intent_required",
            f"{action} requires the exact opaque identifier stated in "
            "the user's request.")


def _cg_schema(properties: Dict[str, Any], required: List[str]) \
        -> Dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": required,
    }


def _cg_seg(value: Any) -> str:
    """Quote one opaque identifier for a fixed CRM path segment."""
    from urllib.parse import quote
    return quote(str(value or "").strip(), safe="")


async def _cg_call(method: str, path: str, *, body: Optional[Dict] = None,
                   params: Optional[Dict] = None) -> Any:
    kwargs: Dict[str, Any] = {}
    if body is not None:
        kwargs["json"] = body
    if params:
        kwargs["params"] = params
    return await _crm_request(
        method, f"/api/v2/crm/campaigns{path}", **kwargs)


def _cg_items(result: Any) -> Dict[str, Any]:
    if isinstance(result, list):
        return {"items": result, "count": len(result)}
    return result if isinstance(result, dict) else {"items": [result]}



async def load_session_import_context(
        session_id: str) -> Optional[Dict[str, Any]]:
    """Resolve the session's staged campaign-history batch (read-only).

    Returns the single most recent ANALYZED/NEEDS_REVIEW/APPROVED
    campaign-history batch whose ``source_session_id`` is this chat
    session, plus its row ids/dispositions.  The value is trusted
    request context for the agent loop and the import guard; it is never
    model- or request-body-supplied.  Any CRM/transport error yields
    ``None`` so the chat remains available (fail-closed: no batch
    context means no anaphoric write authorization).
    """
    if not session_id:
        return None
    try:
        listing = await _crm_request(
            "GET", "/api/v2/crm/imports/batches", params={"limit": 10})
    except Exception:  # noqa: BLE001 - context lookup is best-effort
        logger.warning("session_import_context_list_failed")
        return None
    batches = listing.get("batches") if isinstance(listing, dict) else None
    for item in batches or []:
        if not isinstance(item, dict):
            continue
        if item.get("source_system") != "campaign_history":
            continue
        if item.get("status") not in (
                "ANALYZED", "NEEDS_REVIEW", "APPROVED", "COMMITTED"):
            continue
        batch_id = str(item.get("import_batch_id") or "").strip()
        if not batch_id:
            continue
        try:
            detail = await _crm_request(
                "GET",
                f"/api/v2/crm/imports/batches/{_cg_seg(batch_id)}")
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(detail, dict) or \
                detail.get("source_session_id") != session_id:
            continue
        try:
            rows = await _crm_request(
                "GET",
                f"/api/v2/crm/campaigns/import-batches/"
                f"{_cg_seg(batch_id)}/rows")
        except Exception:  # noqa: BLE001
            rows = []
        summary = detail.get("summary_jsonb") or {}
        return {
            "batch_id": batch_id,
            "status": detail.get("status"),
            "campaign_code": (
                summary.get("campaign_code_normalized")
                or summary.get("campaign_code_argument")),
            "rows": [
                {
                    "row_id": row.get("row_id"),
                    "source_row": row.get("source_row_number"),
                    "disposition": (
                        row.get("selected_disposition")
                        or row.get("status")),
                    "addressed_date": row.get("addressed_date"),
                }
                for row in (rows if isinstance(rows, list) else [])
                if isinstance(row, dict) and row.get("row_id")
            ],
        }
    return None


def _cg_require(args: Dict[str, Any], *names: str) -> None:
    missing = [n for n in names if not str(args.get(n) or "").strip()]
    if missing:
        raise ToolExecutionError(
            "invalid_arguments",
            "Missing required argument(s): " + ", ".join(missing))


async def _cg_get_campaign(args, ctx):
    _cg_require(args, "campaign")
    return _cg_items(await _cg_call("GET", f"/{_cg_seg(args['campaign'])}"))


async def _cg_list_campaigns(args, ctx):
    params = {}
    for key in ("status", "family"):
        if args.get(key):
            params[key] = args[key]
    return _cg_items(await _cg_call("GET", "", params=params or None))


async def _cg_lineage(args, ctx):
    _cg_require(args, "campaign")
    return _cg_items(await _cg_call(
        "GET", f"/{_cg_seg(args['campaign'])}/lineage"))


async def _cg_revoke_addressed(args, ctx):
    _cg_require(args, "campaign", "organization_id", "event_id",
                "reason_text", "source_system", "source_record_id")
    _require_campaign_intent(
        ctx, action="addressed-event revocation",
        verbs=(r"revok", r"undo", r"correct", r"annull", r"revoca"),
        nouns=(r"address|addressed|contatt|correction",),
        resource=args["event_id"])
    result = await _cg_call(
        "POST",
        f"/{_cg_seg(args['campaign'])}/companies/"
        f"{_cg_seg(args['organization_id'])}/addressed/"
        f"{_cg_seg(args['event_id'])}/revoke",
        body={"reason_text": args["reason_text"],
              "source_system": args["source_system"],
              "source_record_id": args["source_record_id"]})
    result["chat_summary"] = (
        "The addressed event was revoked with an append-only "
        "correction; the original event remains inspectable and the "
        "company may be re-evaluated.")
    return result


async def _cg_batch(args, ctx):
    _cg_require(args, "batch_id")
    result = _cg_items(await _cg_call(
        "GET", f"/import-batches/{_cg_seg(args['batch_id'])}"))
    if isinstance(result, dict) and result.get("review_url"):
        result["review_url"] = _public_review_url(result["review_url"])
    return result


async def _cg_rows(args, ctx):
    _cg_require(args, "batch_id")
    params = {"status": args["status"]} if args.get("status") else None
    return _cg_items(await _cg_call(
        "GET", f"/import-batches/{_cg_seg(args['batch_id'])}/rows",
        params=params))


async def _cg_row_decision(args, ctx):
    _cg_require(args, "batch_id", "row_id", "decision")
    decision = str(args["decision"])
    if decision == "set_addressed_date":
        # The reviewer timestamp is a review-stage fact, not a commit.
        # It is reachable from a natural approval that names the staged
        # batch and states the timestamp explicitly; exclude/reject/
        # select_match keep the strict exact-ID guard below.
        _require_campaign_import_intent(
            ctx, action="addressed timestamp decision",
            resource=args["row_id"], allow_batch_anaphor=True,
            allow_row_context=True, require_timestamp=True)
    else:
        _require_campaign_intent(
            ctx, action="historical row decision",
            verbs=(r"select", r"match", r"exclude", r"reject", r"decide",
                   r"scegli", r"esclud", r"rifiuta"),
            nouns=(r"row", r"histor", r"import|batch"),
            resource=args["row_id"])
    body = {"decision": decision}
    addressed_at = str(args.get("addressed_at") or "").strip()
    if addressed_at:
        addressed_timezone = str(
            args.get("addressed_timezone") or "").strip()
        if not addressed_timezone:
            raise ToolExecutionError(
                "invalid_arguments",
                "addressed_timezone (IANA) is required with addressed_at.")
        addressed_date, addressed_time = _split_addressed_at(
            addressed_at, addressed_timezone)
        body["addressed_date"] = addressed_date
        body["addressed_time"] = addressed_time
        body["addressed_timezone"] = addressed_timezone
    for key in ("organization_id", "addressed_date", "addressed_time",
                "addressed_timezone", "reason_text"):
        if args.get(key) and key not in body:
            body[key] = args[key]
    result = await _cg_call(
        "POST",
        f"/import-batches/{_cg_seg(args['batch_id'])}/rows/"
        f"{_cg_seg(args['row_id'])}/decision",
        body=body)
    result["chat_summary"] = (
        "Row decision recorded. Row decisions never approve or commit "
        "the batch.")
    return result




async def _cg_export_campaign_companies(args, ctx):
    """Export campaign companies to an XLSX session artifact (read-only).

    Reads the canonical campaign data through the CRM export endpoint and
    stores the generated file in the chat session's artifact store.  No
    canonical organization/campaign row is written and no campaign data is
    ingested into the knowledge base.
    """
    _cg_require(args, "campaign_code")
    code = str(args["campaign_code"]).strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", code):
        raise ToolExecutionError(
            "invalid_campaign_code",
            "campaign_code must be a campaign code such as 2026-CRA-IT.")
    xlsx, headers = await _crm_request_bytes(
        "GET",
        f"/api/v2/crm/campaigns/{_cg_seg(code)}/companies/report.xlsx")
    count = headers.get("x-campaign-companies-count") or "?"
    try:
        resp = await core_client._request(
            "POST", core_client.ingestion_base_url,
            f"/api/v2/sessions/{_cg_seg(ctx.session_id)}/artifacts",
            files={"file": (
                f"campaign-companies-{code}.xlsx", xlsx,
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet")},
            data={
                "artifact_kind": "campaign_export",
                "metadata": json.dumps({"campaign_code": code}),
            })
        meta = resp.json()
    except Exception as exc:  # noqa: BLE001 — typed boundary below
        raise ToolExecutionError(
            "artifact_store_failed",
            "The export was generated but could not be stored as a "
            "session artifact.") from exc
    artifact_id = str(meta.get("artifact_id") or "")
    if not artifact_id:
        raise ToolExecutionError(
            "artifact_store_failed",
            "The session artifact store returned no artifact id.")
    download_path = (
        f"/api/v2/sessions/{ctx.session_id}/artifacts/"
        f"{artifact_id}/content")
    return {
        "campaign_code": code,
        "companies": count,
        "artifact_id": artifact_id,
        "filename": meta.get("filename"),
        "media_type": meta.get("media_type"),
        "size": len(xlsx),
        "download_path": download_path,
        "chat_summary": (
            f"Exported {count} companies of campaign {code} to Excel "
            f"(artifact {artifact_id}). Download: {download_path}"),
    }


async def _cg_approve_import(args, ctx):
    _cg_require(args, "batch_id")
    _require_campaign_import_intent(
        ctx, action="historical-import approval",
        resource=args["batch_id"], allow_batch_anaphor=True)
    result = await _crm_request(
        "POST",
        f"/api/v2/crm/imports/batches/"
        f"{_cg_seg(args['batch_id'])}/approve",
        json={"approve_pending": bool(args.get("approve_pending", True))})
    result["chat_summary"] = (
        "Historical import batch approved. Commit remains a separate "
        "explicit operation.")
    return result



async def _cg_campaign_company_stats(args, ctx):
    """Read-only per-campaign company/addressed aggregate.

    Counts the campaign's canonical memberships and ADDRESSED members
    from the canonical campaign service.  Exact within the service's
    bounded companies listing; the result is explicitly marked
    truncated at that bound instead of claiming an exact total.
    """
    _cg_require(args, "campaign_code")
    code = str(args["campaign_code"]).strip()
    rows = await _cg_call("GET", f"/{_cg_seg(code)}/companies")
    if not isinstance(rows, list):
        rows = []
    addressed = sum(
        1 for row in rows
        if isinstance(row, dict)
        and (str(row.get("status") or "").upper() == "ADDRESSED"
             or row.get("addressed_at")))
    status_counts: Dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        status = str(row.get("status") or "UNKNOWN").upper()
        status_counts[status] = status_counts.get(status, 0) + 1
    truncated = len(rows) >= 2000
    summary = (
        f"Campaign {code}: {len(rows)} member companies, "
        f"{addressed} addressed.")
    if truncated:
        summary += (" The listing hit its 2000-row bound; counts are "
                    "lower bounds.")
    return {
        "campaign_code": code,
        "memberships": len(rows),
        "addressed": addressed,
        "status_counts": status_counts,
        "truncated": truncated,
        "chat_summary": summary,
    }


async def _cg_commit_import(args, ctx):
    _cg_require(args, "batch_id", "idempotency_key")
    _require_campaign_import_intent(
        ctx, action="historical-import commit",
        resource=args["batch_id"], allow_batch_anaphor=True)
    if ((getattr(ctx, "import_batch_context", None) or {}).get("status")
            == "COMMITTED"):
        raise ToolExecutionError(
            "already_committed",
            "This batch is already COMMITTED. Do not re-commit it; read "
            "the immutable receipt and report its counters.")
    body = {"idempotency_key": args["idempotency_key"],
            "source_system": "chat_agent"}
    try:
        result = await _cg_call(
            "POST", f"/import-batches/{_cg_seg(args['batch_id'])}/commit",
            body=body)
    except ToolExecutionError as exc:
        suffix = _import_commit_conflict_guidance(exc.message)
        if suffix:
            raise ToolExecutionError(
                exc.code, exc.message + suffix,
                http_status=exc.http_status) from exc
        raise
    url = result.get("reconciliation_url")
    if url:
        result["reconciliation_url"] = _public_review_url(url)
    result["chat_summary"] = (
        "Historical import committed as one idempotent transaction; "
        "campaigns schema state changed only for resolved rows.")
    return result


async def _cg_receipt(args, ctx):
    _cg_require(args, "batch_id")
    result = _cg_items(await _cg_call(
        "GET", f"/import-batches/{_cg_seg(args['batch_id'])}/receipt"))
    url = result.get("reconciliation_url") if isinstance(result, dict) \
        else None
    if url:
        result["reconciliation_url"] = _public_review_url(url)
    return result


async def _cg_amend(args, ctx):
    _cg_require(args, "campaign", "target_event_id", "reason_text",
                "idempotency_key")
    _require_campaign_intent(
        ctx, action="historical amendment",
        verbs=(r"amend", r"correct", r"revise", r"revoca", r"corregg"),
        nouns=(r"histor|amendment|event",),
        resource=args["target_event_id"])
    body = {
        "idempotency_key": args["idempotency_key"],
        "reason_text": args["reason_text"],
        "correction": {"revokes_event_id": args["target_event_id"]},
    }
    result = await _cg_call(
        "POST", f"/{_cg_seg(args['campaign'])}/history-amendments",
        body=body)
    result["chat_summary"] = (
        "Historical correction appended (append-only); the original "
        "event is preserved and linked from the amendment.")
    return result


async def _cg_explain_eligibility(args, ctx):
    _cg_require(args, "organization_id")
    return _cg_items(await _cg_call(
        "GET", f"/organizations/{_cg_seg(args['organization_id'])}"
               "/eligibility"))


async def _cg_evaluate_eligibility(args, ctx):
    ids = args.get("organization_ids")
    if not isinstance(ids, list) or not ids:
        raise ToolExecutionError(
            "invalid_arguments", "organization_ids must be a non-empty list.")
    campaign = args.get("campaign")
    body = {"organization_ids": ids}
    if campaign:
        body["campaign"] = campaign
    try:
        result = await _cg_call(
            "POST", "/eligibility/evaluate", body=body)
    except ToolExecutionError as exc:
        if not campaign or exc.code != "CAMPAIGN_NOT_FOUND":
            raise
        # Prospective campaign: the code does not exist yet.  The
        # check stays read-only and is re-run without campaign context;
        # nothing is created and no policy is touched.
        body.pop("campaign", None)
        result = _cg_items(await _cg_call(
            "POST", "/eligibility/evaluate", body=body))
        result["campaign_not_found"] = campaign
        result["campaign_context"] = "none (campaign does not exist yet)"
        if _presence_tools_enabled():
            result["chat_summary"] = (
                f"Campaign {campaign} does not exist yet; eligibility was "
                "evaluated WITHOUT campaign context (read-only: nothing "
                "was created). Report that the campaign does not exist "
                "and that creating it requires an explicit user request. "
                "With no active grace policy every canonical verdict is "
                "configuration-blocked; do not report a canonical 'no "
                "violation'. For a read-only grace check call "
                "check_addressed_history_presence, which applies the "
                "ACTIVE policy or, failing that, the CRM default (60 "
                "days, labeled CRM_DEFAULT, never persisted).")
            return result
        result["chat_summary"] = (
            f"Campaign {campaign} does not exist yet; eligibility was "
            "evaluated WITHOUT campaign context (read-only: nothing was "
            "created). Report that the campaign does not exist and that "
            "creating it requires an explicit user request. With no "
            "active grace policy every verdict is configuration-blocked "
            "— never report 'no violation'.")
        return result
    return _cg_items(result)


async def _cg_get_active_policy(args, ctx):
    result = await _cg_call("GET", "/grace-policy")
    if result is None and _presence_tools_enabled():
        return {"active": False,
                "chat_summary": "No active grace policy is configured; "
                                "audience analysis is fail-closed and "
                                "commit cannot proceed until an "
                                "authorized activation. The CRM default "
                                "duration (60 days) never creates or "
                                "activates a policy. Read-only grace "
                                "checks (check_addressed_history_presence) "
                                "apply it labeled CRM_DEFAULT; canonical "
                                "analysis and commit stay fail-closed; "
                                "an authorized user must create a DRAFT, "
                                "submit it for review, review it, "
                                "approve it and activate it."}
    if result is None:
        return {"active": False,
                "chat_summary": "No active grace policy is configured; "
                                "audience analysis is fail-closed and "
                                "commit cannot proceed until an "
                                "authorized activation. The default "
                                "duration (60 days) is only the "
                                "draft-authoring default: it never "
                                "creates or activates a policy; an "
                                "authorized user must create a DRAFT, "
                                "submit it for review, review it, "
                                "approve it and activate it."}
    return {"active": True, "policy": result}


async def _cg_policy_history(args, ctx):
    return _cg_items(await _cg_call("GET", "/grace-policy/history"))


async def _cg_create_draft(args, ctx):
    _cg_require(args, "timezone")
    body = {"timezone": args["timezone"]}
    if args.get("grace_days") is not None:
        body["grace_days"] = args["grace_days"]
    for key in ("reason_text", "expected_version"):
        if args.get(key) is not None:
            body[key] = args[key]
    result = await _cg_call("PUT", "/grace-policy", body=body)
    result["chat_summary"] = (
        "Grace-policy draft created. A draft never activates; it must "
        "be submitted, reviewed, approved, and activated separately.")
    return result


def _cg_policy_action(action: str):
    async def runner(args, ctx):
        _cg_require(args, "grace_policy_id")
        if action in ("approve", "activate", "revoke"):
            _require_campaign_intent(
                ctx, action=f"grace-policy {action}",
                verbs={
                    "approve": (r"approv", r"approva"),
                    "activate": (r"activat", r"attiva"),
                    "revoke": (r"revok", r"revoca", r"disattiva"),
                }[action],
                nouns=(r"grace|polic|setting",),
                resource=args["grace_policy_id"])
        body = {}
        if args.get("reason_text"):
            body["reason_text"] = args["reason_text"]
        result = await _cg_call(
            "POST",
            f"/grace-policy/{_cg_seg(args['grace_policy_id'])}/{action}",
            body=body)
        result["chat_summary"] = (
            f"Grace policy {action} recorded " +
            ("(this was the explicitly-requested action)."
             if action in ("activate", "revoke")
             else "(next lifecycle step only; nothing was activated)."))
        return result
    return runner


async def _cg_activate_policy(args, ctx):
    _cg_require(args, "grace_policy_id")
    _require_campaign_intent(
        ctx, action="grace-policy activation",
        verbs=(r"activat", r"attiva"),
        nouns=(r"grace|polic|setting",),
        resource=args["grace_policy_id"])
    body = {"grace_policy_id": args["grace_policy_id"]}
    if args.get("reason_text"):
        body["reason_text"] = args["reason_text"]
    result = await _cg_call("POST", "/grace-policy/activate", body=body)
    result["chat_summary"] = (
        "Grace policy activated: audience commits now evaluate the "
        "grace period under this version.")
    return result


async def _cg_rollback_policy(args, ctx):
    _cg_require(args, "grace_policy_id")
    _require_campaign_intent(
        ctx, action="grace-policy rollback",
        verbs=(r"roll\s?back", r"ripristin", r"revert", r"torna"),
        nouns=(r"grace|polic|setting",),
        resource=args["grace_policy_id"])
    body = {"reason_text": args.get("reason_text") or None}
    result = await _cg_call(
        "POST",
        f"/grace-policy/{_cg_seg(args['grace_policy_id'])}/rollback",
        body=body)
    result["chat_summary"] = (
        "Grace policy rolled back to the named prior version (explicit, "
        "audited activation).")
    return result


async def _cg_list_exclusions(args, ctx):
    params = {}
    for key in ("organization_id", "status", "limit", "cursor"):
        if args.get(key) is not None:
            params[key] = args[key]
    return _cg_items(await _cg_call("GET", "/exclusions",
                                    params=params or None))


async def _cg_get_exclusion(args, ctx):
    _cg_require(args, "exclusion_id")
    return _cg_items(await _cg_call(
        "GET", f"/exclusions/{_cg_seg(args['exclusion_id'])}"))


async def _cg_propose_exclusion(args, ctx):
    _cg_require(args, "organization_id", "reason_code")
    body = {"organization_id": args["organization_id"],
            "reason_code": args["reason_code"]}
    for key in ("reason_text", "effective_from", "effective_until"):
        if args.get(key):
            body[key] = args[key]
    result = await _cg_call("POST", "/exclusions", body=body)
    status = str(result.get("status") or "").upper()
    if status == "PENDING_REVIEW":
        summary = ("Exclusion proposed (PENDING_REVIEW). A proposal "
                   "never excludes anyone: review and approval are "
                   "required, and activation is a separate, explicit "
                   "operation.")
    elif status == "ACTIVE":
        summary = ("An equivalent exclusion is already ACTIVE for this "
                   "organization and reason; no new proposal was created.")
    else:
        summary = (f"An equivalent exclusion already exists in status "
                   f"{status or 'UNKNOWN'}; no new proposal was created.")
    result["chat_summary"] = summary
    return result


def _cg_exclusion_action(action: str, *, destructive: bool):
    async def runner(args, ctx):
        _cg_require(args, "exclusion_id")
        if action in ("approve", "activate", "revoke", "expire"):
            _require_campaign_intent(
                ctx, action=f"exclusion {action}",
                verbs={
                    "approve": (r"approv", r"approva"),
                    "activate": (r"activat", r"attiva"),
                    "revoke": (r"revok", r"revoca"),
                    "expire": (r"expir", r"scad", r"fai\s+scadere"),
                }[action],
                nouns=(r"exclusion|exclude|competitor",),
                resource=args["exclusion_id"])
        body = {}
        for key in ("reason_text", "expected_status"):
            if args.get(key):
                body[key] = args[key]
        result = await _cg_call(
            "POST",
            f"/exclusions/{_cg_seg(args['exclusion_id'])}/{action}",
            body=body)
        result["chat_summary"] = (
            f"Exclusion {action} recorded.")
        return result
    return runner


async def _cg_supersede_exclusion(args, ctx):
    _cg_require(args, "exclusion_id")
    _require_campaign_intent(
        ctx, action="exclusion supersession",
        verbs=(r"supersed", r"sostituisc", r"replace"),
        nouns=(r"exclusion|exclude|competitor",),
        resource=args["exclusion_id"])
    body = {}
    for key in ("reason_code", "reason_text", "effective_from",
                "effective_until"):
        if args.get(key):
            body[key] = args[key]
    result = await _cg_call(
        "POST", f"/exclusions/{_cg_seg(args['exclusion_id'])}/supersede",
        body=body)
    result["chat_summary"] = (
        "A replacement exclusion proposal was created and the prior "
        "version superseded; the replacement still requires its own "
        "review/approval/activation.")
    return result


async def _cg_exclusion_impact(args, ctx):
    _cg_require(args, "exclusion_id", "campaign")
    return _cg_items(await _cg_call(
        "GET", f"/exclusions/{_cg_seg(args['exclusion_id'])}/impact",
        params={"campaign": args["campaign"]}))


async def _cg_competitor_signals(args, ctx):
    """Read-only competitor-role proposal signals (server-computed)."""
    params = {}
    if args.get("limit") is not None:
        params["limit"] = args["limit"]
    return _cg_items(await _cg_call(
        "GET", "/exclusions/competitor-signals", params=params or None))


def build_campaign_governance_tools() -> List[ToolDefinition]:
    """Spec 038 Phase 5 campaign-governance tools (closed schemas)."""
    str_p = {"type": "string"}
    int_p = {"type": "integer"}
    tools: List[ToolDefinition] = [
        ToolDefinition(
            name="get_campaign",
            effect="READ",
            description="Read one campaign (code, display name, origin, "
                        "lifecycle). Read-only.",
            parameters=_cg_schema({"campaign": str_p}, ["campaign"]),
            execute=_cg_get_campaign),
        ToolDefinition(
            name="list_campaigns",
            effect="READ",
            description="List campaigns, optionally filtered by status or "
                        "family. Read-only.",
            parameters=_cg_schema({"status": str_p, "family": str_p}, []),
            execute=_cg_list_campaigns),
        ToolDefinition(
            name="get_campaign_lineage",
            effect="READ",
            description="Read a campaign's lineage (import batch, source "
                        "hash, receipt counts; audit references when "
                        "authorized). Read-only.",
            parameters=_cg_schema({"campaign": str_p}, ["campaign"]),
            execute=_cg_lineage),
        ToolDefinition(
            name="revoke_addressed_event",
            effect="STATE_CHANGE",
            description="Revoke ONE addressed event with an append-only "
                        "correction. Consequential; requires the exact "
                        "event id and a reason.",
            parameters=_cg_schema({
                "campaign": str_p, "organization_id": str_p,
                "event_id": str_p, "reason_text": str_p,
                "source_system": str_p, "source_record_id": str_p,
            }, ["campaign", "organization_id", "event_id", "reason_text",
                "source_system", "source_record_id"]),
            execute=_cg_revoke_addressed,
            destructive=True),
        ToolDefinition(
            name="get_campaign_history_batch",
            effect="READ",
            description="Read a historical campaign import batch summary "
                        "(state, counts, date range, review URL). Read-only.",
            parameters=_cg_schema({"batch_id": str_p}, ["batch_id"]),
            execute=_cg_batch),
        ToolDefinition(
            name="list_campaign_history_rows",
            effect="READ",
            description="List staged historical-import rows and their "
                        "dispositions/issues. Read-only.",
            parameters=_cg_schema({"batch_id": str_p, "status": str_p},
                                  ["batch_id"]),
            execute=_cg_rows),
        ToolDefinition(
            name="export_campaign_companies",
            effect="SESSION_ARTIFACT",
            description="Export the companies of ONE named campaign to an "
                        "XLSX session artifact (read-only: no canonical "
                        "data change and no knowledge-base ingestion).",
            parameters=_cg_schema({
                "campaign_code": str_p,
            }, ["campaign_code"]),
            execute=_cg_export_campaign_companies,
            destructive=False),
        ToolDefinition(
            name="get_campaign_company_stats",
            effect="READ",
            description="Read-only aggregate for ONE campaign: member "
                        "company count, addressed company count, and "
                        "status counts. Use for questions like 'how "
                        "many companies did we address in campaign X'.",
            parameters=_cg_schema({
                "campaign_code": str_p,
            }, ["campaign_code"]),
            execute=_cg_campaign_company_stats),
        ToolDefinition(
            name="review_campaign_history_row",
            effect="STATE_CHANGE",
            description="Record ONE row decision (select_match, "
                        "exclude_row, reject, set_addressed_date). "
                        "Review only: never approves or commits the "
                        "batch. set_addressed_date preserves the exact "
                        "reviewer timestamp (date + time + IANA zone).",
            parameters=_cg_schema({
                "batch_id": str_p, "row_id": str_p,
                "decision": {"type": "string", "enum": [
                    "select_match", "exclude_row", "reject",
                    "set_addressed_date"]},
                "organization_id": str_p,
                "addressed_at": str_p,
                "addressed_date": str_p,
                "addressed_time": str_p, "addressed_timezone": str_p,
                "reason_text": str_p,
            }, ["batch_id", "row_id", "decision"]),
            execute=_cg_row_decision,
            destructive=True),
        ToolDefinition(
            name="approve_campaign_history_batch",
            effect="STATE_CHANGE",
            description="Approve a reviewed historical import batch "
                        "(re-asserts the review gate after row "
                        "decisions). Consequential; commit remains a "
                        "separate explicit operation.",
            parameters=_cg_schema({
                "batch_id": str_p,
                "approve_pending": {"type": "boolean"},
            }, ["batch_id"]),
            execute=_cg_approve_import,
            destructive=True),
        ToolDefinition(
            name="commit_campaign_history_batch",
            effect="STATE_CHANGE",
            description="Commit an APPROVED historical import batch as one "
                        "idempotent transaction. Consequential: requires "
                        "an idempotency key.",
            parameters=_cg_schema({
                "batch_id": str_p, "idempotency_key": str_p,
            }, ["batch_id", "idempotency_key"]),
            execute=_cg_commit_import,
            destructive=True),
        ToolDefinition(
            name="get_campaign_history_receipt",
            effect="READ",
            description="Read the immutable historical-import commit "
                        "receipt (or the recorded replay). Read-only.",
            parameters=_cg_schema({"batch_id": str_p}, ["batch_id"]),
            execute=_cg_receipt),
        ToolDefinition(
            name="amend_campaign_history",
            effect="STATE_CHANGE",
            description="Append an append-only historical correction for "
                        "one event. Consequential: requires an "
                        "idempotency key and a reason.",
            parameters=_cg_schema({
                "campaign": str_p, "target_event_id": str_p,
                "source_record_id": str_p, "reason_text": str_p,
                "idempotency_key": str_p, "correction": {"type": "object"},
            }, ["campaign", "target_event_id", "source_record_id",
                "reason_text", "idempotency_key"]),
            execute=_cg_amend,
            destructive=True),
        ToolDefinition(
            name="explain_campaign_eligibility",
            effect="READ",
            description="Explain one company's campaign eligibility at one "
                        "instant (state, reason codes, grace expiry, "
                        "exclusion references). Read-only.",
            parameters=_cg_schema({"organization_id": str_p},
                                  ["organization_id"]),
            execute=_cg_explain_eligibility),
        ToolDefinition(
            name="evaluate_campaign_eligibility",
            effect="READ",
            description="Explain eligibility for a bounded list of "
                        "companies (same campaign context). Read-only.",
            parameters=_cg_schema({
                "organization_ids": {"type": "array",
                                     "items": {"type": "string"}},
                "campaign": str_p,
            }, ["organization_ids"]),
            execute=_cg_evaluate_eligibility),
        ToolDefinition(
            name="get_active_grace_policy",
            effect="READ",
            description="Read the active tenant-global grace policy (or "
                        "the fail-closed no-policy state). Read-only.",
            parameters=_cg_schema({}, []),
            execute=_cg_get_active_policy),
        ToolDefinition(
            name="list_grace_policy_versions",
            effect="READ",
            description="List grace-policy versions and lifecycle state. "
                        "Read-only.",
            parameters=_cg_schema({}, []),
            execute=_cg_policy_history),
        ToolDefinition(
            name="create_grace_policy_draft",
            effect="STATE_CHANGE",
            description="Create the next DRAFT grace-policy version. "
                        "grace_days defaults to 60 when omitted. A "
                        "draft never activates.",
            parameters=_cg_schema({
                "grace_days": int_p, "timezone": str_p,
                "reason_text": str_p, "expected_version": int_p,
            }, ["timezone"]),
            execute=_cg_create_draft),
        ToolDefinition(
            name="submit_grace_policy",
            effect="STATE_CHANGE",
            description="Submit a DRAFT grace policy for review.",
            parameters=_cg_schema({"grace_policy_id": str_p}, 
                                  ["grace_policy_id"]),
            execute=_cg_policy_action("submit")),
        ToolDefinition(
            name="review_grace_policy",
            effect="STATE_CHANGE",
            description="Record the review of a submitted grace policy.",
            parameters=_cg_schema({"grace_policy_id": str_p,
                                   "reason_text": str_p},
                                  ["grace_policy_id"]),
            execute=_cg_policy_action("review")),
        ToolDefinition(
            name="approve_grace_policy",
            effect="STATE_CHANGE",
            description="Approve a reviewed grace policy. Approval alone "
                        "does not activate it.",
            parameters=_cg_schema({"grace_policy_id": str_p,
                                   "reason_text": str_p},
                                  ["grace_policy_id"]),
            execute=_cg_policy_action("approve"),
            destructive=True),
        ToolDefinition(
            name="activate_grace_policy",
            effect="STATE_CHANGE",
            description="Activate an approved grace policy. "
                        "Consequential: separate explicit action.",
            parameters=_cg_schema({"grace_policy_id": str_p,
                                   "reason_text": str_p},
                                  ["grace_policy_id"]),
            execute=_cg_activate_policy,
            destructive=True),
        ToolDefinition(
            name="rollback_grace_policy",
            effect="STATE_CHANGE",
            description="Roll back to a previously approved/superseded "
                        "grace-policy version (explicit, audited).",
            parameters=_cg_schema({"grace_policy_id": str_p,
                                   "reason_text": str_p},
                                  ["grace_policy_id"]),
            execute=_cg_rollback_policy,
            destructive=True),
        ToolDefinition(
            name="revoke_grace_policy",
            effect="STATE_CHANGE",
            description="Revoke the active grace policy (commit becomes "
                        "fail-closed again). Consequential.",
            parameters=_cg_schema({"grace_policy_id": str_p,
                                   "reason_text": str_p},
                                  ["grace_policy_id", "reason_text"]),
            execute=_cg_policy_action("revoke"),
            destructive=True),
        ToolDefinition(
            name="list_campaign_exclusions",
            effect="READ",
            description="List global campaign exclusions (bounded keyset "
                        "pagination). Read-only.",
            parameters=_cg_schema({
                "organization_id": str_p, "status": str_p,
                "limit": int_p, "cursor": str_p,
            }, []),
            execute=_cg_list_exclusions),
        ToolDefinition(
            name="get_campaign_exclusion",
            effect="READ",
            description="Read one exclusion with lifecycle and lineage. "
                        "Read-only.",
            parameters=_cg_schema({"exclusion_id": str_p},
                                  ["exclusion_id"]),
            execute=_cg_get_exclusion),
        ToolDefinition(
            name="propose_campaign_exclusion",
            effect="STATE_CHANGE",
            description="Propose an ALL_CAMPAIGNS exclusion (competitor "
                        "exclusion proposals never activate).",
            parameters=_cg_schema({
                "organization_id": str_p, "reason_code": str_p,
                "reason_text": str_p, "effective_from": str_p,
                "effective_until": str_p,
            }, ["organization_id", "reason_code"]),
            execute=_cg_propose_exclusion),
        ToolDefinition(
            name="review_campaign_exclusion",
            effect="STATE_CHANGE",
            description="Record the review of a proposed exclusion.",
            parameters=_cg_schema({"exclusion_id": str_p,
                                   "reason_text": str_p,
                                   "expected_status": str_p},
                                  ["exclusion_id"]),
            execute=_cg_exclusion_action("review", destructive=False)),
        ToolDefinition(
            name="approve_campaign_exclusion",
            effect="STATE_CHANGE",
            description="Approve a reviewed exclusion. Approval alone does "
                        "not activate it.",
            parameters=_cg_schema({"exclusion_id": str_p,
                                   "reason_text": str_p,
                                   "expected_status": str_p},
                                  ["exclusion_id"]),
            execute=_cg_exclusion_action("approve", destructive=True),
            destructive=True),
        ToolDefinition(
            name="activate_campaign_exclusion",
            effect="STATE_CHANGE",
            description="Activate an approved exclusion (affects every "
                        "campaign). Consequential: separate explicit action.",
            parameters=_cg_schema({"exclusion_id": str_p,
                                   "reason_text": str_p,
                                   "expected_status": str_p},
                                  ["exclusion_id"]),
            execute=_cg_exclusion_action("activate", destructive=True),
            destructive=True),
        ToolDefinition(
            name="revoke_campaign_exclusion",
            effect="STATE_CHANGE",
            description="Revoke an exclusion (ends its block). "
                        "Consequential: requires a reason.",
            parameters=_cg_schema({"exclusion_id": str_p,
                                   "reason_text": str_p,
                                   "expected_status": str_p},
                                  ["exclusion_id", "reason_text"]),
            execute=_cg_exclusion_action("revoke", destructive=True),
            destructive=True),
        ToolDefinition(
            name="supersede_campaign_exclusion",
            effect="STATE_CHANGE",
            description="Supersede an ACTIVE exclusion with a new version "
                        "(the replacement must be reviewed/approved). "
                        "Consequential.",
            parameters=_cg_schema({
                "exclusion_id": str_p, "reason_code": str_p,
                "reason_text": str_p, "effective_from": str_p,
                "effective_until": str_p,
            }, ["exclusion_id"]),
            execute=_cg_supersede_exclusion,
            destructive=True),
        ToolDefinition(
            name="expire_campaign_exclusion",
            effect="STATE_CHANGE",
            description="Record an explicit exclusion expiry. "
                        "Consequential: requires a reason.",
            parameters=_cg_schema({"exclusion_id": str_p,
                                   "reason_text": str_p,
                                   "expected_status": str_p},
                                  ["exclusion_id", "reason_text"]),
            execute=_cg_exclusion_action("expire", destructive=True),
            destructive=True),
        ToolDefinition(
            name="preview_campaign_exclusion_impact",
            effect="READ",
            description="Advisory read-only impact preview for one "
                        "exclusion and campaign: current vs scheduled "
                        "removal. Never activates.",
            parameters=_cg_schema({"exclusion_id": str_p,
                                   "campaign": str_p},
                                  ["exclusion_id", "campaign"]),
            execute=_cg_exclusion_impact),
        ToolDefinition(
            name="list_competitor_proposal_signals",
            effect="READ",
            description="Read-only competitor-role proposal assistance: "
                        "the CRM computes signals; nothing is created or "
                        "activated.",
            parameters=_cg_schema({"limit": int_p}, []),
            execute=_cg_competitor_signals),
    ]
    return tools


def build_acp_tools() -> List[ToolDefinition]:
    """ACP workflow tools (Spec 020 / ADR-023, extended by Spec 021 /
    ADR-024): PostgreSQL business workflow over the accepted
    /api/v2/crm/acp/ API — never RAG, never the KB/Qdrant/tag/SQLite,
    never model-generated SQL.  Gated by AGENT_ACP_TOOLS_ENABLED."""
    return [
# -----------------------------------------------------------------
# ACP workflow tools (Spec 020 / ADR-023).  PostgreSQL business
# workflow over the accepted /api/v2/crm/acp/ API — never RAG,
# never the KB/Qdrant/tag/SQLite, never model-generated SQL.
# -----------------------------------------------------------------
ToolDefinition(
    name="propose_acp_cohort",
    effect="STATE_CHANGE",
    description=(
        "Start the PostgreSQL ACP workflow: propose a reference "
        "cohort of customer companies from the PostgreSQL "
        "Company Intelligence Database (DRAFT only). Call on "
        "requests to extrapolate, create, derive or rebuild the "
        "Average Customer Profile when no reviewed cohort "
        "version was specified. The initial request authorizes "
        "PROPOSAL ONLY: never approves, never generates, never "
        "activates. Returns counts, warnings, blocking issues "
        "and the review URL. NOT a knowledge-base question — "
        "do not fall back to RAG answers."
    ),
    parameters={
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Short cohort name, e.g. "
                               "'Active customers'.",
            },
            "description": {
                "type": "string",
                "description": "Optional human description.",
            },
        },
        "required": ["name"],
        "additionalProperties": False,
    },
    execute=_tool_propose_acp_cohort,
),
ToolDefinition(
    name="get_acp_cohort",
    effect="READ",
    description=(
        "Read one ACP reference cohort (status, current "
        "version, counts, snapshot hash when approved). "
        "Read-only."
    ),
    parameters={
        "type": "object",
        "properties": {
            "cohort_id": {
                "type": "string",
                "description": "Cohort ID (acpc_...).",
            },
        },
        "required": ["cohort_id"],
        "additionalProperties": False,
    },
    execute=_tool_get_acp_cohort,
),
ToolDefinition(
    name="list_acp_cohort_members",
    effect="READ",
    description=(
        "List the members of an ACP cohort version with their "
        "decision states (include/exclude/pending/outlier/"
        "insufficient-data), minimum review-level fields only. "
        "Read-only."
    ),
    parameters={
        "type": "object",
        "properties": {
            "cohort_id": {
                "type": "string",
                "description": "Cohort ID (acpc_...).",
            },
            "version_number": {
                "type": "integer",
                "description": "Optional version number; the "
                               "current version when omitted.",
            },
        },
        "required": ["cohort_id"],
        "additionalProperties": False,
    },
    execute=_tool_list_acp_cohort_members,
),
ToolDefinition(
    name="update_acp_cohort_member",
    effect="STATE_CHANGE",
    description=(
        "Record ONE reviewed cohort membership decision "
        "(include, exclude, weight, outlier, insufficient-data, "
        "or manual removal). Use ONLY on explicit user review "
        "decisions; decision history and audit are preserved; "
        "this never approves the cohort."
    ),
    parameters={
        "type": "object",
        "properties": {
            "cohort_id": {
                "type": "string",
                "description": "Cohort ID (acpc_...).",
            },
            "organization_id": {
                "type": "string",
                "description": "Canonical organization ID of "
                               "the member.",
            },
            "decision": {
                "type": "string",
                "enum": ["INCLUDED", "EXCLUDED",
                         "PENDING_REVIEW", "OUTLIER",
                         "INSUFFICIENT_DATA"],
                "description": "The reviewed decision.",
            },
            "weight": {
                "type": "number",
                "description": "Weight (only meaningful for "
                               "INCLUDED).",
            },
            "reason": {
                "type": "string",
                "description": "Short decision reason (for "
                               "exclusion/outlier/insufficient).",
            },
            "reviewer_comment": {
                "type": "string",
                "description": "Optional reviewer comment.",
            },
            "remove": {
                "type": "boolean",
                "description": "true = manual removal "
                               "(MANUAL_REMOVAL provenance).",
            },
        },
        "required": ["cohort_id", "organization_id", "decision"],
        "additionalProperties": False,
    },
    execute=_tool_update_acp_cohort_member,
),
ToolDefinition(
    name="submit_acp_cohort_for_review",
    effect="STATE_CHANGE",
    description=(
        "Report the cohort review lifecycle state. In the "
        "accepted workflow the version is submitted implicitly "
        "when approved; this tool returns the lifecycle "
        "guidance and the review URL. Does not approve."
    ),
    parameters={
        "type": "object",
        "properties": {
            "cohort_id": {
                "type": "string",
                "description": "Cohort ID (acpc_...).",
            },
            "version_number": {
                "type": "integer",
                "description": "Optional version number.",
            },
        },
        "required": ["cohort_id"],
        "additionalProperties": False,
    },
    execute=_tool_submit_acp_cohort_for_review,
),
ToolDefinition(
    name="approve_acp_cohort",
    effect="STATE_CHANGE",
    description=(
        "Approve and freeze the reviewed cohort version into an "
        "immutable snapshot (hash verified upstream). Call ONLY "
        "when the user EXPLICITLY requests cohort approval. "
        "Refuses while membership decisions are unresolved. "
        "Never generates an ACP and never activates anything."
    ),
    parameters={
        "type": "object",
        "properties": {
            "cohort_id": {
                "type": "string",
                "description": "Cohort ID (acpc_...).",
            },
            "version_number": {
                "type": "integer",
                "description": "Optional version number; the "
                               "open version otherwise.",
            },
            "comment": {
                "type": "string",
                "description": "Optional approval comment.",
            },
        },
        "required": ["cohort_id"],
        "additionalProperties": False,
    },
    execute=_tool_approve_acp_cohort,
    destructive=True,
),
ToolDefinition(
    name="generate_acp",
    effect="PAID_COMPUTE",
    description=(
        "Generate a review-ready ACP draft from an APPROVED "
        "cohort version (deterministic induction over frozen, "
        "snapshot-hash-verified inputs). With llm_summary=true "
        "the narrative summary is LLM-enriched from the member "
        "evidence and the authoritative global CCO — a "
        "commercial-grade profile document, provenance-stamped; "
        "the scoring dimensions stay deterministic either way. "
        "Call ONLY on an explicit generation request; set "
        "llm_summary when the user asks for a detailed/ "
        "commercial narrative. Never approves and never "
        "activates; the active ACP stays unchanged."
    ),
    parameters={
        "type": "object",
        "properties": {
            "acp_cohort_version_id": {
                "type": "string",
                "description": "APPROVED cohort version ID "
                               "(acpcv_...).",
            },
            "idempotency_key": {
                "type": "string",
                "description": "Optional idempotency key: "
                               "re-running with the same key "
                               "returns the recorded run.",
            },
            "llm_summary": {
                "type": "boolean",
                "description": "Enrich the narrative summary "
                               "with the task LLM (grounded in "
                               "the authoritative global CCO). "
                               "Default: deterministic digest.",
            },
        },
        "required": ["acp_cohort_version_id"],
        "additionalProperties": False,
    },
    execute=_tool_generate_acp,
),
ToolDefinition(
    name="get_acp_generation_run",
    effect="READ",
    description=(
        "Read one ACP generation run (status, snapshot hash, "
        "result ACP version, contribution counters). "
        "Read-only."
    ),
    parameters={
        "type": "object",
        "properties": {
            "generation_run_id": {
                "type": "string",
                "description": "Generation run ID (acpr_...).",
            },
        },
        "required": ["generation_run_id"],
        "additionalProperties": False,
    },
    execute=_tool_get_acp_generation_run,
),
ToolDefinition(
    name="get_acp_version",
    effect="READ",
    description=(
        "Read one ACP version (status, validation, review "
        "readiness, payload and snapshot hashes). Read-only."
    ),
    parameters={
        "type": "object",
        "properties": {
            "acp_id": {
                "type": "string",
                "description": "Logical ACP ID (icp_.../acp_...).",
            },
            "version_number": {
                "type": "integer",
                "description": "Version number.",
            },
        },
        "required": ["acp_id", "version_number"],
        "additionalProperties": False,
    },
    execute=_tool_get_acp_version,
),
ToolDefinition(
    name="submit_acp_for_review",
    effect="STATE_CHANGE",
    description=(
        "Submit a generated ACP draft for review (DRAFT -> "
        "REVIEW_READY; the payload stays byte-identical). "
        "Never generates, never scores, never activates."
    ),
    parameters={
        "type": "object",
        "properties": {
            "acp_id": {
                "type": "string",
                "description": "Logical ACP ID.",
            },
            "version_number": {
                "type": "integer",
                "description": "Version number.",
            },
        },
        "required": ["acp_id", "version_number"],
        "additionalProperties": False,
    },
    execute=_tool_submit_acp_for_review,
),
ToolDefinition(
    name="approve_acp",
    effect="STATE_CHANGE",
    description=(
        "Approve the complete ACP version (immutable approval "
        "record). Call ONLY when the user EXPLICITLY requests "
        "ACP approval. Never activates; the currently active "
        "ACP stays unchanged."
    ),
    parameters={
        "type": "object",
        "properties": {
            "acp_id": {
                "type": "string",
                "description": "Logical ACP ID.",
            },
            "version_number": {
                "type": "integer",
                "description": "Version number.",
            },
            "comments": {
                "type": "string",
                "description": "Optional review comments.",
            },
        },
        "required": ["acp_id", "version_number"],
        "additionalProperties": False,
    },
    execute=_tool_approve_acp,
    destructive=True,
),
ToolDefinition(
    name="activate_acp",
    effect="STATE_CHANGE",
    description=(
        "ACTIVATE an approved ACP version (transactional, "
        "exactly one active ACP per tenant, ledger + audit). "
        "Call ONLY on an explicit activation request — never "
        "infer activation from create/generate/extrapolate/"
        "review/approve wording. Fails closed if another ACP "
        "is already active."
    ),
    parameters={
        "type": "object",
        "properties": {
            "acp_id": {
                "type": "string",
                "description": "Logical ACP ID.",
            },
            "version_number": {
                "type": "integer",
                "description": "Version number.",
            },
            "reason": {
                "type": "string",
                "description": "Optional activation reason.",
            },
        },
        "required": ["acp_id", "version_number"],
        "additionalProperties": False,
    },
    execute=_tool_activate_acp,
    destructive=True,
),
ToolDefinition(
    name="rollback_acp_activation",
    effect="STATE_CHANGE",
    description=(
        "Roll back an ACP activation through the activation "
        "ledger (restores the previously active version; a new "
        "ledger operation; history is never rewritten). Call "
        "ONLY on an explicit rollback request."
    ),
    parameters={
        "type": "object",
        "properties": {
            "acp_id": {
                "type": "string",
                "description": "Logical ACP ID to restore.",
            },
            "version_number": {
                "type": "integer",
                "description": "Version number to restore.",
            },
            "rollback_of_activation_id": {
                "type": "string",
                "description": "Activation ID being rolled "
                               "back (from activate output).",
            },
            "reason": {
                "type": "string",
                "description": "Optional rollback reason.",
            },
        },
        "required": ["acp_id", "version_number"],
        "additionalProperties": False,
    },
    execute=_tool_rollback_acp_activation,
    destructive=True,
),
ToolDefinition(
    name="get_active_acp",
    effect="READ",
    description=(
        "Resolve the tenant's currently ACTIVE ACP (identity, "
        "status, hashes; no payload content). Read-only. "
        "The active ACP is comparison data only — never source "
        "evidence for a new cohort."
    ),
    parameters={
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    },
    execute=_tool_get_active_acp,
),
ToolDefinition(
    name="get_acp_lineage",
    effect="READ",
    description=(
        "Read the lineage of one ACP version (cohort, snapshot "
        "hash, generation run, approvals, activation ledger) — "
        "opaque IDs and hashes only. Read-only."
    ),
    parameters={
        "type": "object",
        "properties": {
            "acp_id": {
                "type": "string",
                "description": "Logical ACP ID.",
            },
            "version_number": {
                "type": "integer",
                "description": "Version number.",
            },
        },
        "required": ["acp_id", "version_number"],
        "additionalProperties": False,
    },
    execute=_tool_get_acp_lineage,
),
# -------------------------------------------------------------
# Evidence enrichment (Spec 021 / ADR-024): generation
# prerequisites visibility + permission-gated enrichment via the
# qualification research machinery. UNVERIFIED observations;
# acceptance is a separate explicit step. ACP generation stays
# deterministic and provider-free.
# -------------------------------------------------------------
ToolDefinition(
    name="get_acp_generation_prerequisites",
    effect="READ",
    description=(
        "Read the live generation prerequisites of one cohort "
        "version: per-member evidence status (frozen vs live), "
        "missing policy fields and stale fields — i.e. which "
        "customer companies are NOT yet enriched. Use when "
        "generation reported incomplete evidence, or when the "
        "user asks whether the cohort companies are enriched. "
        "Read-only."
    ),
    parameters={
        "type": "object",
        "properties": {
            "acp_cohort_version_id": {
                "type": "string",
                "description": "Cohort version ID (cohver_...).",
            },
        },
        "required": ["acp_cohort_version_id"],
        "additionalProperties": False,
    },
    execute=_tool_get_acp_generation_prerequisites,
),
ToolDefinition(
    name="enrich_acp_cohort_evidence",
    effect="STATE_CHANGE",
    description=(
        "Start the evidence-enrichment job for one cohort "
        "version's members (default: every non-excluded "
        "member; optional explicit subset). Uses the same "
        "web-research machinery as new-lead qualification to "
        "fill the missing policy fields; researched values land "
        "as UNVERIFIED observations. Call ONLY on the user's "
        "explicit approval to enrich; never fabricates evidence "
        "and NEVER accepts the results (acceptance is a "
        "separate explicit step)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "acp_cohort_version_id": {
                "type": "string",
                "description": "Cohort version ID (cohver_...).",
            },
            "organization_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional subset of member "
                               "organization IDs to enrich.",
            },
        },
        "required": ["acp_cohort_version_id"],
        "additionalProperties": False,
    },
    execute=_tool_enrich_acp_cohort_evidence,
    destructive=True,
),
ToolDefinition(
    name="get_acp_evidence_enrichment_job",
    effect="READ",
    description=(
        "Read one evidence-enrichment job: state, per-company "
        "resolved fields (values, source domain, confidence, "
        "observation IDs) and unresolved fields. Read-only."
    ),
    parameters={
        "type": "object",
        "properties": {
            "job_id": {
                "type": "string",
                "description": "Enrichment job ID (ench_...).",
            },
        },
        "required": ["job_id"],
        "additionalProperties": False,
    },
    execute=_tool_get_acp_evidence_enrichment_job,
),
ToolDefinition(
    name="accept_acp_enrichment_evidence",
    effect="STATE_CHANGE",
    description=(
        "Accept the evidence observations recorded by one "
        "completed enrichment job (audited; supersedes the "
        "previous accepted value per field). Call ONLY on the "
        "user's SEPARATE explicit approval AFTER presenting the "
        "per-company field summary. Never fabricates and never "
        "generates."
    ),
    parameters={
        "type": "object",
        "properties": {
            "job_id": {
                "type": "string",
                "description": "Enrichment job ID (ench_...).",
            },
            "observation_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional subset of the job's "
                               "observation IDs to accept.",
            },
        },
        "required": ["job_id"],
        "additionalProperties": False,
    },
    execute=_tool_accept_acp_enrichment_evidence,
    destructive=True,
),
    ]




async def _tool_analyze_company_import(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """analyze_company_import: stage an ERP workbook for review."""
    attachment_id = args.get("attachment_id", "")
    if not attachment_id or not ctx.allowed_attachment_ids:
        raise ToolExecutionError(
            "missing_attachment",
            "Attach the ERP workbook (XLSX) to the current chat session "
            "first.",
        )
    if attachment_id not in ctx.allowed_attachment_ids:
        raise ToolExecutionError(
            "identifier_not_allowed",
            "attachment_id is not an attachment of the current chat "
            "session.",
            http_status=403,
        )
    payload: Dict[str, Any] = {
        "session_id": ctx.session_id,
        "attachment_id": attachment_id,
        "source_system": args.get("source_system") or "erp",
        "profile": args.get("profile") or "AUTO",
    }
    if args.get("default_country"):
        payload["default_country"] = args["default_country"]
    if args.get("notes"):
        payload["notes"] = args["notes"]
    result = await _crm_request(
        "POST", "/api/v2/crm/imports/analyze", json=payload)
    if result.get("review_url"):
        result["review_url"] = _public_review_url(result["review_url"])

    if result.get("status") == "PROFILE_SELECTION_REQUIRED":
        selection = result.get("profile_selection") or {}
        result["chat_summary"] = (
            "The workbook's layout does not match a single import profile "
            "confidently "
            f"(reason: {selection.get('reason')}). Ask the user to choose "
            "one of: " + ", ".join(
                alt.get("profile", "?")
                for alt in (selection.get("alternatives") or [])[:4]
            ) + ", then analyze again with that profile."
        )
        return result

    counters = result.get("counters") or {}
    result["chat_summary"] = (
        "Workbook analyzed and staged for review — canonical company data "
        "is NOT changed until a human approves and commits the import. "
        f"Batch {result.get('import_batch_id')}: {counters.get('rows_received', 0)} rows "
        f"({counters.get('new_organizations_proposed', 0)} new organizations, "
        f"{counters.get('exact_matches', 0)} existing matches, "
        f"{counters.get('probable_or_ambiguous', 0)} needing review, "
        f"{counters.get('conflicts', 0)} conflicts). "
        f"[Open the review page in a new tab]"
        f"({_public_review_url(result.get('review_url'))})"
    )
    return result


async def _tool_stage_campaign_company_list_attachment(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """stage_campaign_company_list_attachment: stage a list for review."""
    attachment_id = args.get("attachment_id", "")
    if not attachment_id or not ctx.allowed_attachment_ids:
        raise ToolExecutionError(
            "missing_attachment",
            "Attach the company list (CSV, XLSX or plain text) to the "
            "current chat session first.",
        )
    if attachment_id not in ctx.allowed_attachment_ids:
        raise ToolExecutionError(
            "identifier_not_allowed",
            "attachment_id is not an attachment of the current chat "
            "session.",
            http_status=403,
        )
    payload: Dict[str, Any] = {
        "session_id": ctx.session_id,
        "attachment_id": attachment_id,
    }
    if args.get("row_limit") is not None:
        payload["row_limit"] = args["row_limit"]
    result = await _crm_request(
        "POST", "/api/v2/crm/campaigns/stage-company-list",
        json=payload)
    if result.get("review_url"):
        result["review_url"] = _public_review_url(result["review_url"])
    counters = result.get("counters") or {}
    reused = bool(result.get("reused"))
    result["chat_summary"] = (
        ("Existing staged import batch reused" if reused
         else "Company list staged as a reviewable import batch")
        + f" {result.get('import_batch_id')} "
        + f"({counters.get('rows_received', 0)} rows, "
        + f"{counters.get('new_organizations_proposed', 0)} new "
        + "organizations, "
        + f"{counters.get('exact_matches', 0)} existing matches, "
        + f"{counters.get('probable_or_ambiguous', 0)} needing review). "
        + "Canonical company data is NOT changed until a human reviews, "
        + "approves and commits the import. "
        + f"[Open the review page in a new tab]"
        + f"({_public_review_url(result.get('review_url'))}). "
        + "Never commit the import automatically and never approve on "
        + "the user's behalf: commit only after an explicit user "
        + "request for an APPROVED batch. After the commit, re-resolve "
        + "the same attachment and evaluate eligibility with the "
        + "campaign context."
    )
    return result


async def _tool_commit_company_import(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """commit_company_import: commit an APPROVED import batch."""
    batch_id = (args.get("import_batch_id") or "").strip()
    if not batch_id:
        raise ToolExecutionError(
            "invalid_arguments",
            "import_batch_id is required.",
        )
    payload: Dict[str, Any] = {
        "actor_id": f"chat:{ctx.session_id}",
    }
    if args.get("idempotency_key"):
        payload["idempotency_key"] = args["idempotency_key"]
    try:
        result = await _crm_request(
            "POST", f"/api/v2/crm/imports/batches/{batch_id}/commit",
            json=payload)
    except ToolExecutionError as exc:
        suffix = _import_commit_conflict_guidance(exc.message)
        if suffix:
            raise ToolExecutionError(
                exc.code, exc.message + suffix,
                http_status=exc.http_status) from exc
        raise
    if result.get("reconciliation_url"):
        result["reconciliation_url"] = _public_review_url(
            result["reconciliation_url"])
    applied = result.get("applied") or {}
    recon = result.get("reconciliation_summary") or {}
    counters = recon.get("counters") or {}
    result["chat_summary"] = (
        f"Import batch {batch_id} committed"
        + (" (idempotent replay)" if result.get("idempotent_replay")
           else "")
        + f": {counters.get('created_organizations', 0)} organizations "
        "created, "
        + f"{counters.get('updated_organizations', 0)} updated, "
        + f"{counters.get('roles_added', 0)} roles, "
        + f"{counters.get('identifiers_added', 0)} identifiers. "
        f"[Open the reconciliation report in a new tab]"
        f"({_public_review_url(result.get('reconciliation_url'))})"
    )
    return result


# ---------------------------------------------------------------------------
# Campaign tools (company-level campaign tracking milestone).  All
# campaign semantics are enforced server-side by the CRM extension;
# these handlers are thin, typed proxies.  The chat agent NEVER
# generates SQL.
# ---------------------------------------------------------------------------

async def _tool_create_campaign(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """create_campaign: create a DRAFT campaign."""
    if ctx.historical_import_in_turn:
        raise ToolExecutionError(
            "campaign_history_import_no_create",
            "Do not create a separate campaign for a campaign-history "
            "import. import_campaign_company_history stages the file; "
            "the import commit creates (or adopts an empty DRAFT) "
            "campaign with origin=IMPORTED_HISTORICAL. Continue with "
            "the import and its review/commit workflow.")
    code = (args.get("campaign_code") or "").strip()
    name = (args.get("name") or "").strip()
    if not code or not name:
        raise ToolExecutionError(
            "invalid_arguments",
            "campaign_code and name are required.")
    payload: Dict[str, Any] = {
        "campaign_code": code, "name": name,
        "actor_id": f"chat:{ctx.session_id}",
    }
    for key in ("description", "campaign_family", "parent_campaign_id",
                "country_code", "language_code", "offering_family_id",
                "segment_code", "planned_start_date",
                "planned_end_date", "source_system",
                "source_record_id"):
        if args.get(key):
            payload[key] = args[key]
    result = await _crm_request(
        "POST", "/api/v2/crm/campaigns", json=payload)
    result["chat_summary"] = (
        f"Campaign {result.get('campaign_code')} created with status "
        f"{result.get('status')}. It is NOT active yet; promote the "
        "status explicitly when planning starts."
    )
    return result


async def _tool_analyze_campaign_audience(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """analyze_campaign_audience: plan a campaign audience."""
    campaign = (args.get("campaign") or "").strip()
    if not campaign:
        raise ToolExecutionError(
            "invalid_arguments",
            "campaign (code or ID) is required.",
        )
    payload: Dict[str, Any] = {
        "actor_id": f"chat:{ctx.session_id}",
    }
    if args.get("policy_selector"):
        payload["policy_selector"] = args["policy_selector"]
    if args.get("policy_payload"):
        payload["policy_payload"] = args["policy_payload"]
    if args.get("parameters"):
        payload["parameters"] = args["parameters"]
    if args.get("row_limit"):
        payload["row_limit"] = args["row_limit"]
    result = await _crm_request(
        "POST", f"/api/v2/crm/campaigns/{campaign}/selection-runs",
        json=payload)
    if result.get("review_url"):
        result["review_url"] = _public_review_url(result["review_url"])
    result["chat_summary"] = (
        f"Selection run {result.get('selection_run_id')} created for "
        f"{result.get('campaign_code')}: considered "
        f"{result.get('considered')}, selected "
        f"{result.get('selected')}, excluded {result.get('excluded')}, "
        f"suppressed {result.get('suppressed')}, review "
        f"{result.get('review')}. "
        f"[Open the audience review page in a new tab]"
        f"({result.get('review_url')})"
    )
    return result


async def _tool_approve_campaign_audience(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """approve_campaign_audience: approve a reviewed selection run."""
    run_id = (args.get("selection_run_id") or "").strip()
    if not run_id:
        raise ToolExecutionError(
            "invalid_arguments",
            "selection_run_id is required.",
        )
    payload: Dict[str, Any] = {
        "actor_id": f"chat:{ctx.session_id}",
        "approved_by": f"chat:{ctx.session_id}",
    }
    result = await _crm_request(
        "POST", f"/api/v2/crm/campaigns/selection-runs/{run_id}/approve",
        json=payload)
    result["chat_summary"] = (
        f"Selection run {run_id} approved. It is NOT committed yet; "
        "ask the user before committing the audience."
    )
    return result


async def _tool_commit_campaign_audience(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """commit_campaign_audience: commit an APPROVED run."""
    run_id = (args.get("selection_run_id") or "").strip()
    if not run_id:
        raise ToolExecutionError(
            "invalid_arguments",
            "selection_run_id is required.",
        )
    payload: Dict[str, Any] = {
        "actor_id": f"chat:{ctx.session_id}",
    }
    if args.get("idempotency_key"):
        payload["idempotency_key"] = args["idempotency_key"]
    result = await _crm_request(
        "POST", f"/api/v2/crm/campaigns/selection-runs/{run_id}/commit",
        json=payload)
    result["chat_summary"] = (
        f"Selection run {run_id} committed: "
        f"{result.get('memberships_created', 0)} memberships created, "
        f"{result.get('memberships_updated', 0)} updated, "
        f"{result.get('events_appended', 0)} events appended. "
        "Nobody was marked addressed by the commit."
    )
    return result


async def _tool_import_campaign_company_history(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """import_campaign_company_history: stage a history workbook."""
    attachment_id = args.get("attachment_id", "")
    if not attachment_id or not ctx.allowed_attachment_ids:
        raise ToolExecutionError(
            "missing_attachment",
            "Attach the campaign-history workbook (XLSX) to the "
            "current chat session first.",
        )
    if attachment_id not in ctx.allowed_attachment_ids:
        raise ToolExecutionError(
            "identifier_not_allowed",
            "attachment_id is not an attachment of the current chat "
            "session.",
            http_status=403,
        )
    payload: Dict[str, Any] = {
        "session_id": ctx.session_id,
        "attachment_id": attachment_id,
        "source_system": (args.get("source_system")
                          or "campaign_history"),
        "actor_id": f"chat:{ctx.session_id}",
    }
    if args.get("campaign_code"):
        payload["campaign_code"] = args["campaign_code"]
    if args.get("notes"):
        payload["notes"] = args["notes"]
    if args.get("row_limit"):
        payload["row_limit"] = args["row_limit"]
    result = await _crm_request(
        "POST", "/api/v2/crm/campaigns/import-history-attachment",
        json=payload)
    if result.get("review_url"):
        result["review_url"] = _public_review_url(result["review_url"])
    result["chat_summary"] = (
        f"Campaign-history workbook staged (batch "
        f"{result.get('import_batch_id')}): "
        f"{(result.get('counters') or {}).get('rows_received', 0)} rows. "
        "Presence in a campaign list NEVER means a company was "
        "addressed — only an explicit confirmation does. "
        f"[Open the history review page in a new tab]"
        f"({result.get('review_url')})"
    )
    return result


#: Organization-name lookup bounds (Spec 041).  The CRM route clamps
#: again server-side; this is the gateway-side contract.
_ORGANIZATION_SEARCH_DEFAULT_LIMIT = 10
_ORGANIZATION_SEARCH_MAX_LIMIT = 25


async def _tool_resolve_campaign_company_list_attachment(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """resolve_campaign_company_list_attachment: read-only resolver.

    Parses a session attachment into canonical organizations without
    staging an import batch or writing canonical data.
    """
    attachment_id = args.get("attachment_id", "")
    if not attachment_id or not ctx.allowed_attachment_ids:
        raise ToolExecutionError(
            "missing_attachment",
            "Attach the company list (CSV, XLSX or plain text) to the "
            "current chat session first.",
        )
    if attachment_id not in ctx.allowed_attachment_ids:
        raise ToolExecutionError(
            "identifier_not_allowed",
            "attachment_id is not an attachment of the current chat "
            "session.",
            http_status=403,
        )
    payload: Dict[str, Any] = {
        "session_id": ctx.session_id,
        "attachment_id": attachment_id,
    }
    if args.get("row_limit") is not None:
        payload["row_limit"] = args["row_limit"]
    result = await _crm_request(
        "POST", "/api/v2/crm/campaigns/resolve-company-list",
        json=payload)
    counters = result.get("counters") or {}
    resolved = result.get("resolved") or []
    ambiguous = result.get("ambiguous") or []
    unresolved = result.get("unresolved") or []
    no_recorded = [
        entry for entry in unresolved
        if (entry.get("verdict") or {}).get("code") ==
        "NO_RECORDED_MATCH"
    ]
    parts: List[str] = []
    if resolved:
        parts.append(f"{len(resolved)} canonical organization(s) resolved")
        name_only = int(counters.get("resolved_name_only") or 0)
        if name_only:
            parts.append(
                f"{name_only} resolved by name only "
                "(review_required: disclose that the identity is not "
                "confirmed)")
    if ambiguous:
        parts.append(
            f"{len(ambiguous)} ambiguous entry/entries (present the "
            "candidates; never guess an organization_id)")
    presence_on = _presence_tools_enabled()
    if no_recorded and presence_on:
        # Spec 049 §8.1 (flag on): the legacy statement/caveats strings
        # never reach the model; the verdict is projected to its code.
        parts.append(
            f"{len(no_recorded)} unmatched entry/entries "
            "(NO_RECORDED_MATCH); for past-address or grace-period "
            "questions call check_addressed_history_presence")
    elif no_recorded:
        verdict = no_recorded[0].get("verdict") or {}
        statement = verdict.get("statement") or ""
        caveats = "; ".join(verdict.get("caveats") or ())
        parts.append(
            f"{len(no_recorded)} unmatched entry/entries carry the "
            "server verdict NO_RECORDED_MATCH (policy-independent, not "
            "a canonical eligibility verdict): " + statement +
            (" Caveats: " + caveats if caveats else ""))
    other_unresolved = [
        entry for entry in unresolved if entry not in no_recorded
    ]
    if other_unresolved and presence_on:
        parts.append(
            f"{len(other_unresolved)} unresolved entry/entries (report "
            "them; search near-misses with search_organization_directory "
            "or check_addressed_history_presence; ask the user to choose "
            "only when candidates exist)")
    elif other_unresolved:
        parts.append(
            f"{len(other_unresolved)} unresolved entry/entries (report "
            "them and ask for the legal names or canonical IDs)")
    duplicate_rows = int(counters.get("duplicate_rows") or 0)
    if duplicate_rows:
        parts.append(f"{duplicate_rows} duplicate row(s) collapsed")
    if result.get("truncated"):
        parts.append(
            f"input truncated at the {result.get('row_limit')} row limit")
    summary = "Company list parsed read-only"
    if parts:
        summary += ": " + "; ".join(parts)
    summary += "."
    if resolved and presence_on:
        summary += (
            " Next: call evaluate_campaign_eligibility with the "
            "resolved organization_ids (omit the campaign argument when "
            "the campaign code does not exist yet; this check creates "
            "nothing). With no active grace policy, canonical verdicts "
            "for matched organizations are configuration-blocked even "
            "after they are resolved or imported — never report "
            "'eligible' for them; for a read-only grace check call "
            "check_addressed_history_presence, which applies the ACTIVE "
            "policy or, failing that, the CRM default (60 days, labeled "
            "CRM_DEFAULT, never persisted).")
    elif resolved:
        summary += (
            " Next: call evaluate_campaign_eligibility with the "
            "resolved organization_ids (omit the campaign argument when "
            "the campaign code does not exist yet; this check creates "
            "nothing). With no active grace policy, canonical verdicts "
            "for matched organizations are configuration-blocked even "
            "after they are resolved or imported — never report "
            "'no violation' or 'eligible' for them.")
    if no_recorded and presence_on:
        summary += (
            " The NO_RECORDED_MATCH verdict applies only to entries "
            "with no canonical match; never extend it to matched or "
            "ambiguous entries.")
    elif no_recorded:
        summary += (
            " The NO_RECORDED_MATCH verdict applies only to entries "
            "with no canonical match; never extend it to matched or "
            "ambiguous entries, and never call it proof of absence.")
    if presence_on:
        for entry in unresolved:
            verdict = entry.get("verdict")
            if isinstance(verdict, dict):
                entry["verdict"] = {"code": verdict.get("code")}
    result["chat_summary"] = summary
    return result


async def _tool_search_organizations(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """search_organizations: resolve a company NAME to canonical IDs.

    Read-only.  The model must use the returned canonical
    ``organization_id`` for organization-scoped reads and must ask the
    user when several organizations match.
    """
    name = (args.get("name") or "").strip()
    if not name:
        raise ToolExecutionError(
            "invalid_arguments",
            "name is required.",
        )
    raw_limit = args.get("limit")
    if raw_limit is None:
        limit = _ORGANIZATION_SEARCH_DEFAULT_LIMIT
    else:
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError) as exc:
            raise ToolExecutionError(
                "invalid_arguments",
                "limit must be an integer.",
            ) from exc
    limit = max(1, min(limit, _ORGANIZATION_SEARCH_MAX_LIMIT))
    result = await _crm_request(
        "GET", "/api/v2/crm/campaigns/organizations/search",
        params={"name": name, "limit": limit})
    matches = result.get("matches") or []
    if not matches:
        result["chat_summary"] = (
            "No canonical organization matched the supplied name. Ask "
            "the user for the exact legal name; do not guess an "
            "organization_id.")
    elif len(matches) == 1:
        match = matches[0]
        result["chat_summary"] = (
            f"One canonical organization matched: "
            f"{match.get('canonical_legal_name')} "
            f"({match.get('organization_id')}). Use this "
            "organization_id for organization-scoped reads.")
    else:
        result["chat_summary"] = (
            f"{len(matches)} canonical organizations matched. Present "
            "them to the user and ask which one to use; never guess an "
            "organization_id.")
    return result


async def _tool_get_company_campaign_history(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """get_company_campaign_history: participation + outcomes."""
    organization_id = (args.get("organization_id") or "").strip()
    if not organization_id:
        raise ToolExecutionError(
            "invalid_arguments",
            "organization_id (canonical) is required.",
        )
    result = await _crm_request(
        "GET",
        f"/api/v2/crm/campaigns/organizations/{organization_id}/history")
    campaigns_rows = result.get("campaigns") or []
    addressed_count = sum(
        1 for c in campaigns_rows
        if any(e.get("event_type") == "ADDRESS_CONFIRMED"
               for e in (c.get("events") or [])))
    result["chat_summary"] = (
        f"{len(campaigns_rows)} campaign(s) on record for this company; "
        f"explicitly addressed in {addressed_count}. Selected/approved "
        "status alone never means addressed."
    )
    return result


async def _tool_mark_company_addressed(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """mark_company_addressed: explicit ADDRESS_CONFIRMED event."""
    campaign = (args.get("campaign") or "").strip()
    organization_id = (args.get("organization_id") or "").strip()
    addressed_at = (args.get("addressed_at") or "").strip()
    source_system = (args.get("source_system") or "").strip()
    source_record_id = (args.get("source_record_id") or "").strip()
    basis = (args.get("confirmation_basis") or "").strip()
    required = (
        ("campaign", campaign), ("organization_id", organization_id),
        ("addressed_at", addressed_at),
        ("source_system", source_system),
        ("source_record_id", source_record_id),
        ("confirmation_basis", basis))
    missing = [name for name, value in required if not value]
    if missing:
        raise ToolExecutionError(
            "invalid_arguments",
            "campaign, organization_id, addressed_at, source_system, "
            "source_record_id and confirmation_basis are all required.",
        )
    payload: Dict[str, Any] = {
        "actor_id": f"chat:{ctx.session_id}",
        "addressed_at": addressed_at,
        "source_system": source_system,
        "source_record_id": source_record_id,
        "confirmation_basis": basis,
    }
    if args.get("reason_text"):
        payload["reason_text"] = args["reason_text"]
    result = await _crm_request(
        "POST", f"/api/v2/crm/campaigns/{campaign}/companies/"
                f"{organization_id}/addressed",
        json=payload)
    result["chat_summary"] = (
        "ADDRESS_CONFIRMED event recorded; the company is now marked "
        "addressed for this campaign."
    )
    return result


async def _tool_update_company_campaign_outcome(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """update_company_campaign_outcome: append outcome event."""
    campaign = (args.get("campaign") or "").strip()
    organization_id = (args.get("organization_id") or "").strip()
    if not campaign or not organization_id:
        raise ToolExecutionError(
            "invalid_arguments",
            "campaign and organization_id are required.",
        )
    if not args.get("response_status") and not args.get("outcome"):
        raise ToolExecutionError(
            "invalid_arguments",
            "response_status or outcome is required.",
        )
    payload: Dict[str, Any] = {
        "actor_id": f"chat:{ctx.session_id}",
    }
    for key in ("response_status", "outcome", "reason_text",
                "source_system", "source_record_id", "correlation_id"):
        if args.get(key):
            payload[key] = args[key]
    result = await _crm_request(
        "POST", f"/api/v2/crm/campaigns/{campaign}/companies/"
                f"{organization_id}/outcome",
        json=payload)
    result["chat_summary"] = (
        "Company-level outcome recorded as a new append-only event "
        "and the current projection was updated."
    )
    return result


# ---------------------------------------------------------------------------
# ACP workflow tools (Spec 020 / ADR-023): narrow, typed, authorized
# proxies over the accepted PostgreSQL ACP API (/api/v2/crm/acp/...).
# The Gateway holds NO eligibility, identity-resolution, hashing,
# induction, approval, activation, permission, or audit logic.  The body
# actor_id is audit attribution only; tenant context is resolved
# server-side and is never a tool argument; the model never generates
# SQL or arbitrary internal HTTP requests.
# ---------------------------------------------------------------------------

_ACP_BASE = "/api/v2/crm/acp"
ACP_COHORT_CONSOLE_PATH = f"{_ACP_BASE}/cohorts/console"
ACP_CONSOLE_PATH = f"{_ACP_BASE}/acps/console"

#: Upstream accepted typed codes -> governing tool error taxonomy
#: (Spec 020 "Error handling").  `upstream_code` is preserved for audit.
_ACP_ERROR_CODE_MAP = {
    "ACP_PERMISSION_DENIED": "permission_denied",
    "ACP_TENANT_CONTEXT_MISSING": "tenant_context_missing",
    "ACP_NO_ACTIVE": "no_active_acp",
    "ACP_MULTIPLE_ACTIVE": "invalid_state",
    "ACP_INVALID_POLICY": "invalid_policy",
    "ACP_NO_APPROVED_COHORT": "approval_missing",
    "ACP_SNAPSHOT_INVALID": "invalid_snapshot_hash",
    "ACP_GENERATION_PREREQUISITES_INCOMPLETE": "incomplete_evidence",
    "ACP_COHORT_EMPTY": "incomplete_evidence",
    "WEB_RESEARCH_NOT_READY": "research_not_ready",
    "ACP_ENRICHMENT_TARGETS_INVALID": "invalid_state",
    "ACP_ACTIVE_CONFLICT": "activation_conflict",
    "IDEMPOTENCY_CONFLICT": "activation_conflict",
    "INVALID_TRANSITION": "review_not_ready",
    "NOT_FOUND": "not_found",
    "NOOP": "invalid_state",
    "ACP_INVALID": "invalid_state",
    "ACP_INVALID_STATE": "invalid_state",
}


def _acp_error_body(status_code: int,
                    body: Dict[str, Any]) -> Dict[str, Any]:
    """Typed, safe tool-error projection of an upstream ACP error."""
    upstream = str(body.get("reason_code") or body.get("code") or "")
    code = _ACP_ERROR_CODE_MAP.get(upstream, "invalid_state")
    if status_code == 503:
        code = "postgres_unavailable"
    return {
        "code": code,
        "message": str(body.get("detail")
                       or f"ACP API returned {status_code}")[:500],
        "upstream_code": upstream,
    }


async def _acp_call(method: str, path: str,
                    json_payload: Optional[Dict[str, Any]] = None,
                    ) -> Dict[str, Any]:
    """Call the accepted CRM ACP API.  Typed domain errors become typed
    tool failures; the tool layer never recovers by falling back."""
    import httpx
    try:
        resp = await core_client._request(
            method, core_client.ingestion_base_url, path,
            json=json_payload)
    except httpx.HTTPStatusError as exc:
        try:
            body = exc.response.json()
        except Exception:  # noqa: BLE001 - non-JSON upstream error body
            body = {}
        if not isinstance(body, dict):
            body = {"detail": str(body)[:300]}
        return {"error": _acp_error_body(exc.response.status_code, body)}
    except httpx.RequestError:
        return {"error": {
            "code": "postgres_unavailable",
            "message": "the ACP API is unreachable (transport error)",
            "upstream_code": "TRANSPORT",
        }}
    return resp.json()


def _acp_actor(ctx: ToolContext) -> str:
    """Attribution-only body actor (audit lineage; never a permission
    authority — authorization rides the gateway-injected trusted
    principal header)."""
    return f"chat:{ctx.session_id}"


def _acp_arg_str(args: Dict[str, Any], key: str, label: str) -> str:
    value = str(args.get(key) or "").strip()
    if not value:
        raise ToolExecutionError("invalid_arguments",
                                 f"{label} is required.")
    return value


# Opaque upstream identifiers follow "<prefix>_<url-safe-suffix>" (the
# accepted `job_` discipline).  Model-supplied ids are interpolated into
# proxied paths, so anything else (path separators, crafted routes) is
# rejected before it can rewrite the upstream route (review fix 16:
# containment parity with the qualification tools).
_ACP_ID_RE = re.compile(r"^[A-Za-z0-9]{2,20}_[A-Za-z0-9\-]{1,64}$")


def _acp_arg_id(args: Dict[str, Any], key: str, label: str) -> str:
    value = _acp_arg_str(args, key, label)
    if not _ACP_ID_RE.match(value):
        raise ToolExecutionError(
            "invalid_arguments",
            f"{label} must be an opaque identifier (prefix_suffix); "
            f"got {value[:40]!r}.")
    return value


def _acp_error(code: str, message: str, **extra: Any) -> Dict[str, Any]:
    error = {"code": code, "message": message}
    error.update(extra)
    return {"error": error}


def _member_min_view(member: Dict[str, Any]) -> Dict[str, Any]:
    """Minimum review-level member projection (no evidence bodies)."""
    return {
        "organization_id": member.get("organization_id"),
        "canonical_legal_name": member.get("canonical_legal_name"),
        "country_code": member.get("country_code"),
        "decision": member.get("decision"),
        "weight": member.get("weight"),
        "reason_code": (member.get("exclusion_reason_code")
                        or member.get("reason_code")),
        "identity_resolution_status":
            member.get("identity_resolution_status"),
        "evidence_status": member.get("evidence_status"),
        "freshness_status": member.get("freshness_status"),
        "provenance": member.get("provenance"),
    }


async def _acp_cohort_version_detail(cohort_id: str,
                                     version_number: Optional[int],
                                     ) -> Dict[str, Any]:
    """GET the cohort version (current when no version number given);
    returns the raw API projection or an error dict."""
    if version_number is None:
        cohort = await _acp_call("GET", f"{_ACP_BASE}/cohorts/{cohort_id}")
        if "error" in cohort:
            return cohort
        version_number = cohort.get("current_version")
        if version_number is None:
            return _acp_error(
                "review_not_ready",
                "the cohort has no versions yet; propose one first")
    return await _acp_call(
        "GET", f"{_ACP_BASE}/cohorts/{cohort_id}/versions/{version_number}")


async def _tool_propose_acp_cohort(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """propose_acp_cohort: PROPOSE_ACP_COHORT — create a DRAFT
    reference-cohort proposal from PostgreSQL Company Intelligence
    (never approve, never generate)."""
    name = _acp_arg_str(args, "name", "cohort name")
    payload: Dict[str, Any] = {
        "name": name, "actor_id": _acp_actor(ctx)}
    if args.get("description"):
        payload["description"] = str(args["description"])[:500]
    result = await _acp_call("POST", f"{_ACP_BASE}/cohorts", payload)
    if "error" in result:
        return result
    cohort_id = result.get("acp_cohort_id")
    version_number = result.get("current_version")
    counts = result.get("counts") or {}
    proposal_counts = result.get("proposal_counts") or {}
    considered = int(proposal_counts.get("considered") or 0)
    detail = None
    if cohort_id and version_number:
        detail = await _acp_cohort_version_detail(cohort_id, version_number)
        if "error" in detail:
            detail = None
    members = ((detail or {}).get("members") or [])
    identity_review = [
        m for m in members
        if str(m.get("identity_resolution_status") or "RESOLVED")
        != "RESOLVED"]
    pending = int(counts.get("pending_review") or 0)
    cap_skipped = int(proposal_counts.get("cap_skipped") or 0)
    stale = len([
        m for m in members
        if str(m.get("freshness_status") or "").upper() == "STALE"])
    warnings: List[Dict[str, Any]] = []
    if cap_skipped:
        warnings.append({
            "code": "CAP_SKIPPED", "count": cap_skipped,
            "message": "organizations omitted by the deterministic "
                       "policy cap; omission is not a business "
                       "exclusion"})
    insufficient = int(counts.get("insufficient_data") or 0)
    if insufficient:
        warnings.append({
            "code": "INSUFFICIENT_DATA", "count": insufficient,
            "message": "members lack the minimum accepted evidence; an "
                       "evidence refresh is a separate explicit "
                       "workflow (never automatic)"})
    if stale:
        warnings.append({
            "code": "STALE_EVIDENCE", "count": stale,
            "message": "accepted observations are older than the "
                       "policy freshness window"})
    blocking_issues: List[Dict[str, Any]] = []
    if identity_review:
        blocking_issues.append({
            "code": "IDENTITY_REVIEW_REQUIRED",
            "count": len(identity_review),
            "organization_ids": [
                m.get("organization_id") for m in identity_review][:20]})
    if pending:
        blocking_issues.append({
            "code": "PENDING_REVIEW", "count": pending,
            "message": "membership decisions require human review "
                       "before approval"})
    if considered == 0 and not members:
        return _acp_error(
            "no_eligible_customers",
            "no canonical organizations satisfied the accepted "
            "eligibility policy; nothing was proposed",
            cohort_id=cohort_id,
            cohort_version_id=(detail or {}).get("acp_cohort_version_id"))
    out = {
        "cohort_id": cohort_id,
        "cohort_version_id": (detail or {}).get("acp_cohort_version_id"),
        "status": result.get("status"),
        "policy_id": result.get("policy_version"),
        "policy_version": result.get("policy_version"),
        "considered_count": considered,
        "pending_review_count": pending,
        "excluded_count": int(counts.get("excluded") or 0),
        "insufficient_data_count": insufficient,
        "outlier_candidate_count": int(counts.get("outlier") or 0),
        "identity_review_count": len(identity_review),
        "included_count": int(counts.get("included") or 0),
        "warnings": warnings,
        "blocking_issues": blocking_issues,
        "review_url": _public_review_url(ACP_COHORT_CONSOLE_PATH),
    }
    out["chat_summary"] = (
        f"Draft reference-cohort proposal created: cohort "
        f"{cohort_id} version {version_number} "
        f"({out['pending_review_count']} pending review, "
        f"{out['excluded_count']} excluded by policy, "
        f"{out['insufficient_data_count']} insufficient data). "
        f"Review it at {out['review_url']} — nothing has been "
        f"approved, generated, or activated.")
    return out


async def _tool_get_acp_cohort(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """get_acp_cohort: read one cohort (bounded view)."""
    cohort_id = _acp_arg_id(args, "cohort_id", "cohort_id")
    result = await _acp_call("GET", f"{_ACP_BASE}/cohorts/{cohort_id}")
    if "error" in result:
        return result
    result["review_url"] = _public_review_url(ACP_COHORT_CONSOLE_PATH)
    result["chat_summary"] = (
        f"Cohort {cohort_id}: status {result.get('status')}, "
        f"version {result.get('current_version')} "
        f"({result.get('version_status')}).")
    return result


async def _tool_list_acp_cohort_members(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """list_acp_cohort_members: members + decision states (minimum
    review-level fields only)."""
    cohort_id = _acp_arg_id(args, "cohort_id", "cohort_id")
    version_number = args.get("version_number")
    detail = await _acp_cohort_version_detail(cohort_id, version_number)
    if "error" in detail:
        return detail
    members = [_member_min_view(m)
               for m in (detail.get("members") or [])]
    return {
        "cohort_id": cohort_id,
        "acp_cohort_version_id": detail.get("acp_cohort_version_id"),
        "version": detail.get("version"),
        "status": detail.get("status"),
        "member_count_included": detail.get("member_count_included"),
        "member_count_excluded": detail.get("member_count_excluded"),
        "member_count_pending_review":
            detail.get("member_count_pending_review"),
        "member_count_outlier": detail.get("member_count_outlier"),
        "member_count_insufficient":
            detail.get("member_count_insufficient"),
        "snapshot_hash": detail.get("snapshot_hash"),
        "members": members,
        "review_url": _public_review_url(ACP_COHORT_CONSOLE_PATH),
        "chat_summary": (
            f"Cohort version {detail.get('version')} "
            f"({detail.get('status')}): {len(members)} members "
            f"listed with their decision states."),
    }


async def _tool_update_acp_cohort_member(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """update_acp_cohort_member: REVIEW_ACP_COHORT — record one
    reviewed membership decision (history and audit preserved
    upstream; never approves)."""
    cohort_id = _acp_arg_id(args, "cohort_id", "cohort_id")
    organization_id = _acp_arg_id(args, "organization_id",
                                   "organization_id")
    decision = _acp_arg_str(args, "decision", "decision")
    allowed = {"INCLUDED", "EXCLUDED", "PENDING_REVIEW", "OUTLIER",
               "INSUFFICIENT_DATA"}
    if decision not in allowed:
        raise ToolExecutionError(
            "invalid_arguments",
            f"decision must be one of {', '.join(sorted(allowed))}")
    payload: Dict[str, Any] = {
        "decision": decision, "actor_id": _acp_actor(ctx)}
    if decision == "INCLUDED" and args.get("weight") is not None:
        payload["weight"] = args["weight"]
    if args.get("reason"):
        payload["reason"] = str(args["reason"])[:500]
    if args.get("reviewer_comment"):
        payload["reviewer_comment"] = str(args["reviewer_comment"])[:500]
    if args.get("remove"):
        payload["remove"] = True
    result = await _acp_call(
        "POST", f"{_ACP_BASE}/cohorts/{cohort_id}/members/"
                f"{organization_id}/decision", payload)
    if "error" in result:
        return result
    result["chat_summary"] = (
        f"Decision {decision} recorded for organization "
        f"{organization_id} (decision history and audit preserved). "
        f"The cohort version is NOT approved by this action.")
    return result


async def _tool_submit_acp_cohort_for_review(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """submit_acp_cohort_for_review: lifecycle guidance per the
    accepted workflow (the version is submitted implicitly upon
    approval; ADR-023 decision 6b/OQ2)."""
    cohort_id = _acp_arg_id(args, "cohort_id", "cohort_id")
    version_number = args.get("version_number")
    detail = await _acp_cohort_version_detail(cohort_id, version_number)
    if "error" in detail:
        return detail
    return {
        "info_code": "ACP_LIFECYCLE_INFO",
        "cohort_id": cohort_id,
        "acp_cohort_version_id": detail.get("acp_cohort_version_id"),
        "version_status": detail.get("status"),
        "message": "In the accepted ACP workflow a cohort version is "
                   "submitted for review implicitly when it is "
                   "approved. Apply review decisions first "
                   "(update_acp_cohort_member), then explicitly ask to "
                   "approve the cohort.",
        "review_url": _public_review_url(ACP_COHORT_CONSOLE_PATH),
        "chat_summary": (
            "Cohort submission happens implicitly at approval in the "
            "accepted workflow; review decisions come first."),
    }


async def _tool_approve_acp_cohort(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """approve_acp_cohort: APPROVE_ACP_COHORT — pre-check unresolved
    decisions, then approve the open version (immutable snapshot +
    verified hash upstream).  Never generates."""
    cohort_id = _acp_arg_id(args, "cohort_id", "cohort_id")
    detail = await _acp_cohort_version_detail(
        cohort_id, args.get("version_number"))
    if "error" in detail:
        return detail
    members = detail.get("members") or []
    pending = [m for m in members
               if m.get("decision") == "PENDING_REVIEW"]
    identity = [m for m in members
                if str(m.get("identity_resolution_status") or "RESOLVED")
                != "RESOLVED"]
    if pending or identity:
        return _acp_error(
            "unresolved_decisions",
            "the cohort version still has unresolved membership "
            "decisions; resolve them through review before approval",
            pending_review_count=len(pending),
            identity_review_count=len(identity),
            review_url=_public_review_url(ACP_COHORT_CONSOLE_PATH))
    payload: Dict[str, Any] = {"actor_id": _acp_actor(ctx)}
    if args.get("comment"):
        payload["comment"] = str(args["comment"])[:500]
    result = await _acp_call(
        "POST", f"{_ACP_BASE}/cohorts/{cohort_id}/approve", payload)
    if "error" in result:
        return result
    result["review_url"] = _public_review_url(ACP_COHORT_CONSOLE_PATH)
    result["next"] = ("cohort approved and frozen; ACP generation is a "
                      "separate explicit request")
    result["chat_summary"] = (
        f"Cohort version approved and frozen (immutable snapshot, "
        f"hash {result.get('snapshot_hash')}). No ACP was generated "
        f"and nothing was activated.")
    return result


async def _tool_generate_acp(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """generate_acp: GENERATE_ACP — run the induction against an
    APPROVED cohort version (frozen, snapshot-hash verified upstream);
    produces a review-ready draft; never activates.  With
    llm_summary=true the narrative summary is LLM-enriched from the
    frozen member evidence and the authoritative global CCO (Spec 022 /
    ADR-025): a commercial-grade document, provenance-stamped; the
    typed scoring dimensions stay deterministic either way."""
    cohort_version_id = _acp_arg_id(args, "acp_cohort_version_id",
                                     "acp_cohort_version_id")
    payload: Dict[str, Any] = {
        "acp_cohort_version_id": cohort_version_id,
        "actor_id": _acp_actor(ctx)}
    if args.get("idempotency_key"):
        payload["idempotency_key"] = str(args["idempotency_key"])[:128]
    if args.get("llm_summary"):
        payload["model_config"] = {"llm_summary": True}
    result = await _acp_call("POST", f"{_ACP_BASE}/generation-runs",
                             payload)
    if "error" in result:
        error = result["error"]
        if error.get("upstream_code") == \
                "ACP_GENERATION_PREREQUISITES_INCOMPLETE":
            # Spec 021 / ADR-024: deterministic merge of the live
            # prerequisites detail so the model can report WHICH
            # companies are un-enriched and WHAT is missing — then stop
            # for the user's approval.  Bounded projection; no evidence
            # bodies, no tenant identifiers.  Review fix 14: the gate
            # blocks on FROZEN statuses of any member, so the projection
            # reports the frozen blockers and the `next` guidance
            # respects the version lifecycle (enrichment unblocks a
            # DRAFT version; an APPROVED version's manifest is
            # immutable and needs a NEW cohort version).
            detail = await _acp_call(
                "GET",
                f"{_ACP_BASE}/cohort-versions/{cohort_version_id}/"
                f"generation-prerequisites")
            if "error" not in detail:
                blocked = [
                    m for m in detail.get("members") or []
                    if m.get("decision") == "INSUFFICIENT_DATA"
                    or m.get("evidence_status_frozen") == "INSUFFICIENT"]
                error["unenriched_members"] = [
                    {"organization_id": m.get("organization_id"),
                     "canonical_legal_name": m.get("canonical_legal_name"),
                     "evidence_status": m.get("evidence_status_frozen"),
                     "evidence_status_live": m.get("evidence_status_live"),
                     "missing_fields": m.get("missing_fields")}
                    for m in blocked]
                error["policy_fields"] = (detail.get("policy") or {}).get(
                    "min_accepted_evidence_fields")
                error["frozen_evidence_insufficient"] = bool(
                    detail.get("frozen_evidence_insufficient"))
                if detail.get("frozen_evidence_insufficient"):
                    error["next"] = (
                        "the APPROVED version froze insufficient "
                        "evidence in its immutable manifest: report the "
                        "blocked companies, then tell the user that "
                        "enriching now requires a NEW cohort version "
                        "(re-propose after evidence is accepted); never "
                        "re-generate from the stale frozen manifest")
                else:
                    error["next"] = (
                        "report the un-enriched companies and their "
                        "missing fields, then STOP and ask the user to "
                        "approve enrichment (enrich_acp_cohort_evidence)"
                        "; never fabricate evidence and never proceed "
                        "without approval")
        return result
    if str(result.get("status") or "").upper() == "FAILED":
        return _acp_error(
            "generation_failure",
            f"the generation run failed "
            f"({result.get('failure_code') or 'unknown reason'}); no "
            f"ACP version was produced",
            generation_run_id=result.get("acp_generation_run_id"))
    summary = result.get("payload_summary") or {}
    out = {
        "generation_run_id": result.get("acp_generation_run_id"),
        "acp_version_id": result.get("acp_version_id"),
        "acp_id": result.get("acp_id"),
        "acp_version_number": result.get("acp_version_number"),
        "cohort_version_id": result.get("acp_cohort_version_id"),
        "status": result.get("status"),
        "snapshot_hash": result.get("snapshot_hash"),
        "payload_hash": result.get("payload_sha256"),
        "contributing_count": result.get("contributing_count"),
        "skipped_count": result.get("skipped_count"),
        "semantic_validation_status":
            result.get("semantic_validation_status"),
        "review_readiness": result.get("review_readiness"),
        "confidence_and_coverage": {
            "confidence": summary.get("confidence"),
            "dimension_count": summary.get("dimension_count"),
            "typed_dimension_count": summary.get("typed_dimension_count"),
        },
        "warnings": summary.get("warnings") or [],
        "idempotent_replay": bool(result.get("idempotent_replay")),
        "review_url": _public_review_url(ACP_CONSOLE_PATH),
    }
    out["next"] = ("the ACP draft is review-ready; review and "
                   "approval are separate explicit steps and the "
                   "active ACP is unchanged")
    if out["idempotent_replay"]:
        out["chat_summary"] = (
            "Idempotent replay: this cohort version already produced "
            "the recorded run; nothing was re-induced.")
    else:
        out["chat_summary"] = (
            f"ACP draft generated from the frozen snapshot "
            f"({out['contributing_count']} contributing, "
            f"{out['skipped_count']} skipped). Review it at "
            f"{out['review_url']} — the active ACP is unchanged.")
    return out


async def _tool_get_acp_generation_prerequisites(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """get_acp_generation_prerequisites: read the live evidence
    prerequisites of one cohort version (which members are un-enriched
    and which policy fields are missing). Read-only."""
    cohort_version_id = _acp_arg_id(args, "acp_cohort_version_id",
                                     "acp_cohort_version_id")
    result = await _acp_call(
        "GET",
        f"{_ACP_BASE}/cohort-versions/{cohort_version_id}/"
        f"generation-prerequisites")
    if "error" in result:
        return result
    out = {
        "cohort_version_id": result.get("cohort_version_id"),
        "version_status": result.get("version_status"),
        "ready": result.get("ready"),
        "frozen_evidence_insufficient":
            result.get("frozen_evidence_insufficient"),
        "policy_fields": (result.get("policy") or {}).get(
            "min_accepted_evidence_fields"),
        "members": [
            {"organization_id": m.get("organization_id"),
             "canonical_legal_name": m.get("canonical_legal_name"),
             "decision": m.get("decision"),
             # Live vs frozen are named explicitly (review fix 19): the
             # same key as _member_min_view would carry OPPOSITE
             # freshness semantics there (frozen).
             "evidence_status_live": m.get("evidence_status_live"),
             "evidence_status_frozen": m.get("evidence_status_frozen"),
             "missing_fields": m.get("missing_fields"),
             "stale_fields": m.get("stale_fields")}
            for m in result.get("members") or []],
        "review_url": _public_review_url(ACP_COHORT_CONSOLE_PATH),
    }
    out["next"] = (
        "if not ready: report the un-enriched members and their "
        "missing fields, then stop for the user's approval (rule 26)")
    state = "ready" if out["ready"] else "not ready"
    insufficient = sum(1 for m in out["members"]
                       if m["evidence_status_live"] == "INSUFFICIENT")
    out["chat_summary"] = (
        f"Evidence prerequisites: {state}; {insufficient} member(s) "
        f"lack required evidence.")
    return out


async def _tool_enrich_acp_cohort_evidence(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """enrich_acp_cohort_evidence: run the permission-gated evidence
    enrichment job over a cohort version's members, reusing the
    qualification research machinery. Researched values land as
    UNVERIFIED observations — acceptance is a separate explicit step;
    this never accepts and never generates."""
    cohort_version_id = _acp_arg_id(args, "acp_cohort_version_id",
                                     "acp_cohort_version_id")
    payload: Dict[str, Any] = {
        "actor_id": _acp_actor(ctx),
        "cohort_version_id": cohort_version_id}
    if args.get("organization_ids"):
        payload["organization_ids"] = [
            str(o) for o in args["organization_ids"]][:100]
    result = await _acp_call(
        "POST", f"{_ACP_BASE}/evidence-enrichment-jobs", payload)
    if "error" in result:
        return result
    out = {
        "job_id": result.get("job_id"),
        "state": result.get("state"),
        "cohort_version_id": result.get("cohort_version_id"),
        "organization_ids": result.get("organization_ids"),
        "field_targets": result.get("field_targets"),
    }
    out["next"] = ("poll get_acp_evidence_enrichment_job once per "
                   "turn; acceptance is a separate approval (rule 27)")
    out["chat_summary"] = (
        f"Evidence enrichment job {out['job_id']} started for "
        f"{len(out['organization_ids'] or [])} company(ies); targets: "
        f"{', '.join(out['field_targets'] or [])}. Nothing is accepted "
        f"yet.")
    return out


async def _tool_get_acp_evidence_enrichment_job(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """get_acp_evidence_enrichment_job: read one enrichment job
    (status + bounded per-company results). Read-only."""
    job_id = _acp_arg_id(args, "job_id", "job_id")
    result = await _acp_call(
        "GET", f"{_ACP_BASE}/evidence-enrichment-jobs/{job_id}")
    # A dict-valued "error" is the tool-failure envelope; a job view
    # with a STRING error is a healthy response about a possibly FAILED
    # job — it must flow through the bounded projection so the FAILED
    # guidance below executes (review fix 15).
    if isinstance(result.get("error"), dict):
        return result
    out = {
        "job_id": result.get("job_id"),
        "state": result.get("state"),
        "field_targets": result.get("field_targets"),
        "warnings": result.get("warnings") or [],
        "error": result.get("error"),
        "companies": [],
        "observation_ids": result.get("observation_ids") or [],
    }
    for organization_id, company_result in (
            result.get("results") or {}).items():
        out["companies"].append({
            "organization_id": organization_id,
            "error": company_result.get("error"),
            "resolved": {
                field: {"value": detail.get("value"),
                        "source_system": detail.get("source_system"),
                        "source_url": detail.get("source_url"),
                        "confidence": detail.get("confidence"),
                        "observation_id": detail.get("observation_id")}
                for field, detail in (
                    company_result.get("resolved") or {}).items()},
            "unresolved_fields": company_result.get("unresolved_fields"),
            "skipped_fields": company_result.get("skipped_fields"),
        })
    if out["state"] == "COMPLETED":
        out["next"] = ("present the per-company summary and request "
                       "separate acceptance approval (rule 27)")
    elif out["state"] == "FAILED":
        out["next"] = "report the failure; do not retry without the user"
    else:
        out["next"] = "still running; poll again on the user's next message"
    out["chat_summary"] = (
        f"Enrichment job {job_id}: {out['state']}; "
        f"{len(out['companies'])} company(ies).")
    return out


async def _tool_accept_acp_enrichment_evidence(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """accept_acp_enrichment_evidence: audited acceptance of the
    enrichment job's recorded UNVERIFIED observations (separate
    explicit user approval; supersedes the previous accepted row per
    field). Never generates."""
    job_id = _acp_arg_id(args, "job_id", "job_id")
    payload: Dict[str, Any] = {"actor_id": _acp_actor(ctx)}
    if args.get("observation_ids"):
        payload["observation_ids"] = [
            str(o) for o in args["observation_ids"]][:500]
    result = await _acp_call(
        "POST", f"{_ACP_BASE}/evidence-enrichment-jobs/{job_id}/accept",
        payload)
    if "error" in result:
        return result
    out = {
        "job_id": result.get("job_id"),
        "accepted_count": result.get("accepted_count"),
        "accepted": [
            {"observation_id": a.get("observation_id"),
             "field_key": a.get("field_key")}
            for a in result.get("accepted") or []],
    }
    out["next"] = ("evidence accepted; continue the staged workflow "
                   "(rule 28)")
    out["chat_summary"] = (
        f"Accepted {out['accepted_count']} evidence observation(s) "
        f"from job {job_id} (audited; supersession per field).")
    return out


async def _tool_get_acp_generation_run(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """get_acp_generation_run: read one generation run."""
    run_id = _acp_arg_id(args, "generation_run_id", "generation_run_id")
    result = await _acp_call(
        "GET", f"{_ACP_BASE}/generation-runs/{run_id}")
    if "error" in result:
        return result
    summary = result.get("payload_summary") or {}
    out = {
        "generation_run_id": result.get("acp_generation_run_id"),
        "cohort_version_id": result.get("acp_cohort_version_id"),
        "status": result.get("status"),
        "snapshot_hash": result.get("snapshot_hash"),
        "acp_version_id": result.get("acp_version_id"),
        "payload_hash": result.get("payload_sha256"),
        "contributing_count": result.get("contributing_count"),
        "skipped_count": result.get("skipped_count"),
        "failure_code": result.get("failure_code"),
        "confidence_and_coverage": {
            "confidence": summary.get("confidence"),
            "dimension_count": summary.get("dimension_count"),
            "typed_dimension_count": summary.get("typed_dimension_count"),
        },
        "warnings": summary.get("warnings") or [],
        "review_url": _public_review_url(ACP_CONSOLE_PATH),
    }
    out["chat_summary"] = (
        f"Generation run {run_id}: status {out['status']}, snapshot "
        f"{out['snapshot_hash']}.")
    return out


async def _tool_get_acp_version(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """get_acp_version: read one ACP version (typed projection)."""
    acp_id = _acp_arg_id(args, "acp_id", "acp_id")
    version_number = int(args.get("version_number") or 0)
    if version_number <= 0:
        raise ToolExecutionError("invalid_arguments",
                                 "version_number is required.")
    result = await _acp_call(
        "GET", f"{_ACP_BASE}/versions/{acp_id}/{version_number}")
    if "error" in result:
        return result
    result["review_url"] = _public_review_url(ACP_CONSOLE_PATH)
    result["chat_summary"] = (
        f"ACP {acp_id} v{version_number}: {result.get('status')} "
        f"(validation {result.get('semantic_validation_status')}, "
        f"readiness {result.get('review_readiness')}).")
    return result


async def _tool_submit_acp_for_review(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """submit_acp_for_review: REVIEW_ACP — DRAFT -> REVIEW_READY
    (payload byte-identical upstream; no generation, no scoring)."""
    acp_id = _acp_arg_id(args, "acp_id", "acp_id")
    version_number = int(args.get("version_number") or 0)
    if version_number <= 0:
        raise ToolExecutionError("invalid_arguments",
                                 "version_number is required.")
    result = await _acp_call(
        "POST",
        f"{_ACP_BASE}/versions/{acp_id}/{version_number}/submit-review",
        {"actor_id": _acp_actor(ctx)})
    if "error" in result:
        return result
    result["review_url"] = _public_review_url(ACP_CONSOLE_PATH)
    result["chat_summary"] = (
        "ACP draft submitted for review; the payload is "
        "byte-identical and unchanged.")
    return result


async def _tool_approve_acp(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """approve_acp: APPROVE_ACP — append the immutable approval record;
    never activates (the active ACP stays unchanged).  A REVIEW_READY
    version is moved to UNDER_REVIEW first (accepted API transition;
    the approval intent itself remains the explicit user request)."""
    acp_id = _acp_arg_id(args, "acp_id", "acp_id")
    version_number = int(args.get("version_number") or 0)
    if version_number <= 0:
        raise ToolExecutionError("invalid_arguments",
                                 "version_number is required.")
    current = await _acp_call(
        "GET", f"{_ACP_BASE}/versions/{acp_id}/{version_number}")
    if "error" in current:
        return current
    if current.get("status") == "REVIEW_READY":
        started = await _acp_call(
            "POST",
            f"{_ACP_BASE}/versions/{acp_id}/{version_number}/"
            f"start-review", {"actor_id": _acp_actor(ctx)})
        if "error" in started:
            return started
    payload: Dict[str, Any] = {
        "decision": "APPROVED", "actor_id": _acp_actor(ctx)}
    if args.get("comments"):
        payload["comments"] = str(args["comments"])[:500]
    result = await _acp_call(
        "POST",
        f"{_ACP_BASE}/versions/{acp_id}/{version_number}/approve",
        payload)
    if "error" in result:
        return result
    # Spec 001 Phase C0 / ADR-026: the optional service-certified
    # confirmation_ready block is preparation evidence for the later
    # activation — never authorization to mutate and never acted upon
    # here (no automatic activation; the domain repeats every
    # validation on the eventual explicit activate call).  The Gateway
    # transports the block without synthesizing or altering
    # authoritative fields, while strictly validating schema version,
    # fields, enums, bounds, and the correlation/tenant/principal
    # provenance (owner decision U-3: tenant cross-check against the
    # trusted DEFAULT_TENANT_ID; principal against the authenticated
    # Gateway principal).  A rejected block is removed completely and
    # logged content-free (closed category only); the completed
    # approval result is preserved unchanged either way.
    upstream_block = result.pop("confirmation_ready", None)
    if upstream_block is not None:
        from retriva_gateway.core.context import get_principal
        from retriva_gateway.core.routing.confirmation_ready import (
            ConfirmationReadyRejection,
            validate_confirmation_ready,
        )
        outcome = validate_confirmation_ready(
            upstream_block,
            correlation_id=ctx.correlation_id,
            tenant_id=settings.DEFAULT_TENANT_ID,
            principal_id=get_principal().id,
        )
        if isinstance(outcome, ConfirmationReadyRejection):
            # Content-free: correlation-safe event name, closed
            # category, static contract version — never the rejected
            # block or any tenant/principal/resource/token value.
            logger.warning(
                f"[{ctx.correlation_id}] confirmation_ready_rejected "
                f"category={outcome.category.value} "
                f"contract=confirmation_ready/v1")
        else:
            result["confirmation_ready"] = outcome.model_dump()
    result["activation_ready"] = True
    result["active_acp_unchanged"] = True
    result["chat_summary"] = (
        f"ACP {acp_id} v{version_number} approved (immutable approval "
        f"record). Activation is a separate explicit step; the "
        f"currently active ACP is unchanged.")
    return result


async def _tool_activate_acp(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """activate_acp: ACTIVATE_ACP — transactionally activate an
    APPROVED ACP version (exactly one active per tenant; ledger + audit
    upstream; rollback preserved).

    Spec 001 Phase C (addendum D-2/D-3): when a claimed confirmation is
    present on the trusted context, the model's activation arguments
    must match the claimed binding exactly (operation, resource,
    authoritative version); any mismatch fails closed with NO upstream
    request and no restoration of the confirmation, and no internal
    claim data is exposed.  On match, the Gateway sends ONLY the derived
    execution idempotency key from the trusted claimed context; the
    model-visible schema carries no idempotency field and model-supplied
    idempotency data does not exist.  Without a claimed confirmation
    the behavior is exactly the established one (no new key; no general
    idempotency policy for explicit commands).
    """
    acp_id = _acp_arg_id(args, "acp_id", "acp_id")
    version_number = int(args.get("version_number") or 0)
    if version_number <= 0:
        raise ToolExecutionError("invalid_arguments",
                                 "version_number is required.")
    payload: Dict[str, Any] = {"actor_id": _acp_actor(ctx)}
    if args.get("reason"):
        payload["reason"] = str(args["reason"])[:500]
    claimed = ctx.claimed_confirmation
    if claimed is not None:
        if (claimed.operation != "ACP_ACTIVATION"
                or claimed.resource_id != acp_id
                or claimed.authoritative_version != version_number):
            # Fail closed: the model cannot redirect a claimed
            # activation to another ACP or version; nothing executes,
            # nothing internal is exposed, the confirmation stays
            # consumed (CLAIMED is terminal, never restored).
            raise ToolExecutionError(
                "claim_argument_mismatch",
                "The activation arguments do not match the confirmed "
                "operation prepared in this session. The confirmation "
                "has been consumed; repeat the preparation (approve) "
                "and confirm again if you still want to proceed.")
        payload["idempotency_key"] = claimed.execution_idempotency_key
    result = await _acp_call(
        "POST",
        f"{_ACP_BASE}/versions/{acp_id}/{version_number}/activate",
        payload)
    if "error" in result:
        if result["error"].get("code") == "activation_conflict":
            result["error"]["message"] = (
                "another ACP version is already ACTIVE for this "
                "tenant; the accepted activation operation fails "
                "closed instead of superseding — request an explicit "
                "rollback of the active ACP or perform the supersession "
                "through the operator workflow")
        return result
    # Single-active verification + ledger reference from the accepted
    # read surfaces (no local activation logic).
    active = await _acp_call("GET", f"{_ACP_BASE}/active")
    lineage = await _acp_call(
        "GET",
        f"{_ACP_BASE}/versions/{acp_id}/{version_number}/lineage")
    activations = (lineage.get("activations") or []) \
        if "error" not in lineage else []
    newest = activations[-1] if activations else {}
    single_active = (
        "error" not in active
        and active.get("acp_id") == acp_id
        and active.get("version") == version_number)
    out = {
        "activation_id": newest.get("activation_id"),
        "active_acp_id": active.get("acp_id")
        if "error" not in active else acp_id,
        "active_acp_version": active.get("version")
        if "error" not in active else version_number,
        "status": result.get("status"),
        "superseded_acp_id": None,
        "superseded_acp_version": None,
        "activated_at": newest.get("activated_at"),
        "rollback_reference": newest.get("activation_id"),
        "single_active": single_active,
        "previous_active_acp_unchanged": False,
        "review_url": _public_review_url(ACP_CONSOLE_PATH),
    }
    out["chat_summary"] = (
        f"ACP {acp_id} v{version_number} is now ACTIVE "
        f"(activation {out['activation_id']}; single-active verified: "
        f"{single_active}). Rollback remains available as an explicit "
        f"operation.")
    return out


async def _tool_rollback_acp_activation(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """rollback_acp_activation: ACTIVATE_ACP — restore a previously
    active ACP version through the activation ledger (a new ledger
    operation; history is never rewritten)."""
    acp_id = _acp_arg_id(args, "acp_id", "acp_id")
    version_number = int(args.get("version_number") or 0)
    if version_number <= 0:
        raise ToolExecutionError("invalid_arguments",
                                 "version_number is required.")
    payload: Dict[str, Any] = {"actor_id": _acp_actor(ctx)}
    if args.get("rollback_of_activation_id"):
        payload["rollback_of_activation_id"] = \
            str(args["rollback_of_activation_id"])[:64]
    if args.get("reason"):
        payload["reason"] = str(args["reason"])[:500]
    result = await _acp_call(
        "POST",
        f"{_ACP_BASE}/versions/{acp_id}/{version_number}/rollback",
        payload)
    if "error" in result:
        return result
    lineage = await _acp_call(
        "GET",
        f"{_ACP_BASE}/versions/{acp_id}/{version_number}/lineage")
    activations = (lineage.get("activations") or []) \
        if "error" not in lineage else []
    newest = activations[-1] if activations else {}
    active = await _acp_call("GET", f"{_ACP_BASE}/active")
    single_active = (
        "error" not in active
        and active.get("acp_id") == acp_id
        and active.get("version") == version_number)
    out = {
        "restored_acp_id": result.get("acp_id"),
        "restored_acp_version": result.get("version"),
        "status": result.get("status"),
        "activation_id": newest.get("activation_id"),
        "rollback_of_activation_id":
            newest.get("rollback_of_activation_id"),
        "rolled_back_at": newest.get("activated_at"),
        "single_active": single_active,
        "history_preserved": True,
        "review_url": _public_review_url(ACP_CONSOLE_PATH),
    }
    out["chat_summary"] = (
        f"Rollback recorded as a new ledger operation: ACP {acp_id} "
        f"v{version_number} is ACTIVE again "
        f"(activation {out['activation_id']}); prior history is "
        f"preserved.")
    return out


async def _tool_get_active_acp(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """get_active_acp: resolve the tenant's ACTIVE ACP (bounded
    projection; no profile payload content)."""
    result = await _acp_call("GET", f"{_ACP_BASE}/active")
    if "error" in result:
        return result
    profile = result.get("profile") or {}
    out = {
        "acp_id": result.get("acp_id"),
        "icp_id": result.get("icp_id"),
        "version": result.get("version"),
        "icp_version": result.get("icp_version"),
        "status": result.get("status"),
        "origin": result.get("origin"),
        "cohort_version_id": result.get("cohort_version_id"),
        "payload_sha256": result.get("payload_sha256"),
        "approved_at": result.get("approved_at"),
        "label": profile.get("label"),
    }
    out["review_url"] = _public_review_url(ACP_CONSOLE_PATH)
    out["chat_summary"] = (
        f"Active ACP: {result.get('acp_id')} "
        f"v{result.get('version')} ({result.get('origin')}).")
    return out


async def _tool_get_acp_lineage(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """get_acp_lineage: VIEW_ACP_AUDIT — cohort, snapshot hash,
    generation run, approvals, activations (opaque ids and hashes
    only)."""
    acp_id = _acp_arg_id(args, "acp_id", "acp_id")
    version_number = int(args.get("version_number") or 0)
    if version_number <= 0:
        raise ToolExecutionError("invalid_arguments",
                                 "version_number is required.")
    result = await _acp_call(
        "GET",
        f"{_ACP_BASE}/versions/{acp_id}/{version_number}/lineage")
    if "error" in result:
        return result
    result["chat_summary"] = (
        f"Lineage for ACP {acp_id} v{version_number}: cohort "
        f"{result.get('cohort_id')}, snapshot "
        f"{result.get('cohort_version_snapshot_hash')}, run "
        f"{result.get('generation_run_id')}, "
        f"{len(result.get('approvals') or [])} approvals, "
        f"{len(result.get('activations') or [])} activation records.")
    return result




class ToolRegistry:
    """Registry of typed chat tools contributed by extensions."""

    def __init__(self) -> None:
        self._tools: Dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[ToolDefinition]:
        return self._tools.get(name)

    def names(self) -> List[str]:
        return sorted(self._tools)

    def openai_schema(self, allowed: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """OpenAI function-calling `tools` array for the registered tools."""
        out = []
        for tool in self._tools.values():
            if allowed is not None and tool.name not in allowed:
                continue
            out.append({
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                },
            })
        return out


def build_default_tool_registry(allow_list: Optional[List[str]] = None) -> ToolRegistry:
    """Build the registry with the CRM Assistant tools (allow-list filtered).

    With ``CHANGE_SETS_ENABLED`` (Spec 052) the registry also holds one
    propose tool per operation in the cached Core catalog, and direct
    tools of migrated operations are left out.  Flag off: unchanged.
    """
    registry = ToolRegistry()
    removed: set = set()
    propose_tools: List[ToolDefinition] = []
    if settings.CHANGE_SETS_ENABLED:
        from retriva_gateway.agent.change_set_tools import (
            build_propose_tools,
            migrated_tools_to_remove,
            operation_catalog,
        )
        declarations = operation_catalog.declarations()
        removed = migrated_tools_to_remove(declarations)
        propose_tools = build_propose_tools(declarations)
    kb_tools: List[ToolDefinition] = []
    if settings.AGENT_KB_TOOL_ENABLED:
        # Spec 050 §9.1: the knowledge-base plane tool (effect READ).
        from retriva_gateway.agent.kb_tool import build_kb_tools
        kb_tools = build_kb_tools()
    for tool in [*build_crm_tools(), *kb_tools, *propose_tools]:
        if tool.name in removed:
            continue
        if allow_list is None or tool.name in allow_list:
            registry.register(tool)
    return registry



# ---------------------------------------------------------------------------
# Spec 049 — read-only addressed-history presence check and organization
# directory (retriva-crm-assistant/specs/049-evidence-scoped-presence-and-
# organization-directory/, ADR-048).  Gated by
# AGENT_CRM_PRESENCE_TOOLS_ENABLED (default false, D-14).
# ---------------------------------------------------------------------------

#: Hard budget for the model-facing presence projection (spec §8.5).  The
#: loop cuts tool results at 50 000 characters; the projection stays well
#: below it so no character cut can drop violators or the scope facts.
PRESENCE_PROJECTION_MAX_CHARS = 40000
PROJECTION_MAX_VIOLATION_ROWS = 100
PROJECTION_MAX_OTHER_ROWS = 40
PROJECTION_MAX_NO_HISTORY_LABELS = 30
_PROJECTION_LABEL_CHARS = 80
_PROJECTION_NO_HISTORY_LABEL_CHARS = 60
_PRESENCE_MAX_ENTRIES = 200

_RESOLVE_ELIGIBILITY_SENTENCE = (
    "Use this for requests to check the "
    "companies in an attached list against campaign "
    "eligibility or the grace period, then call "
    "evaluate_campaign_eligibility with the returned "
    "resolved organization_ids. ")
_RESOLVE_FLAG_ON_SENTENCE = (
    "Use this only to resolve an attached list to canonical "
    "organization IDs for the draft-campaign preparation flow (rule 16e) "
    "or for an explicit canonical eligibility check. For past-address or "
    "grace-period questions about an attached list, call "
    "check_addressed_history_presence instead. ")
_SEARCH_ORGANIZATIONS_FLAG_ON_ADDITION = (
    " If nothing matches, use search_organization_directory (fuzzy) or "
    "check_addressed_history_presence and report near-misses.")

_VIOLATION_VERDICTS = ("WOULD_VIOLATE", "POSSIBLE_VIOLATION")
_OTHER_VERDICTS = ("GRACE_NOT_DETERMINABLE", "OUTSIDE_GRACE",
                   "MATCHED_NOT_ADDRESSED", "NOT_CHECKABLE")
_VERDICT_ORDER = {v: i for i, v in enumerate(
    _VIOLATION_VERDICTS + _OTHER_VERDICTS + ("NO_RECORDED_ADDRESS_HISTORY",))}
#: Which candidate state explains each verdict (for the compact row).
_VERDICT_STATE = {
    "WOULD_VIOLATE": ("matches", "WITHIN_GRACE"),
    "POSSIBLE_VIOLATION": ("possible_matches", "WITHIN_GRACE"),
    "GRACE_NOT_DETERMINABLE": (None, "INTEGRITY"),
    "OUTSIDE_GRACE": (None, "OUTSIDE_GRACE"),
    "MATCHED_NOT_ADDRESSED": ("matches", None),
}


def _presence_tools_enabled() -> bool:
    return bool(getattr(settings, "AGENT_CRM_PRESENCE_TOOLS_ENABLED", False))


def _with_presence_tools(tools: List[ToolDefinition]) -> List[ToolDefinition]:
    """Flag-on registry: adjusted descriptions plus the two new tools."""
    out: List[ToolDefinition] = []
    for tool in tools:
        if tool.name == "resolve_campaign_company_list_attachment":
            if _RESOLVE_ELIGIBILITY_SENTENCE not in tool.description:
                raise RuntimeError(
                    "Spec 049: resolve description marker missing")
            tool = dataclasses.replace(
                tool, description=tool.description.replace(
                    _RESOLVE_ELIGIBILITY_SENTENCE,
                    _RESOLVE_FLAG_ON_SENTENCE))
            out.append(tool)
            out.append(_presence_tool_definition())
            continue
        if tool.name == "search_organizations":
            tool = dataclasses.replace(
                tool, description=(tool.description
                                   + _SEARCH_ORGANIZATIONS_FLAG_ON_ADDITION))
            out.append(tool)
            out.append(_directory_tool_definition())
            continue
        out.append(tool)
    return out


def _presence_tool_definition() -> ToolDefinition:
    return ToolDefinition(
        name="check_addressed_history_presence",
        effect="READ",
        description=(
            "Read-only check of an attached company list (attachment_id) "
            "or named companies (entries) against RECORDED campaign "
            "history in the CRM, for past-address and grace-period "
            "questions (for example 'would any of these violate the "
            "grace period if we addressed them today?'). Matches by "
            "legal name, alias, legal-form-stripped name, website "
            "domain (exact, parent/child, registrable) and similar or "
            "contained names, with no prior import required. Returns "
            "server-computed per-entry grace verdicts, complete "
            "counters, per-entry caveats only when they apply, and the "
            "scope facts (campaigns searched, keys checked, grace "
            "policy source: ACTIVE_POLICY or the CRM default labeled "
            "CRM_DEFAULT). Creates nothing: no import batch, campaign, "
            "policy or exclusion. Grace-period conclusions only; never "
            "a canonical eligibility verdict."
        ),
        parameters={
            "type": "object",
            "properties": {
                "attachment_id": {
                    "type": "string",
                    "description": "Attachment ID of the company list in "
                                   "the current session (give this OR "
                                   "entries).",
                },
                "entries": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": _PRESENCE_MAX_ENTRIES,
                    "description": "Companies named in the conversation "
                                   "(give this OR attachment_id).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string", "maxLength": 300},
                            "domain": {"type": "string",
                                       "maxLength": 253},
                        },
                        "minProperties": 1,
                        "additionalProperties": False,
                    },
                },
                "target_campaign_code": {
                    "type": "string",
                    "maxLength": 64,
                    "description": "Optional campaign the user plans "
                                   "(echoed; may not exist; nothing is "
                                   "created).",
                },
                "row_limit": {
                    "type": "integer",
                    "description": "Optional maximum number of rows; the "
                                   "server clamps it to the configured "
                                   "import row limit.",
                },
            },
            "additionalProperties": False,
        },
        execute=_tool_check_addressed_history_presence,
    )


def _directory_tool_definition() -> ToolDefinition:
    return ToolDefinition(
        name="search_organization_directory",
        effect="READ",
        description=(
            "Read-only directory of canonical organizations in the CRM: "
            "filter by name (exact, prefix, similar or contained), "
            "website domain, country and active role (for example "
            "SUPPLIER or CUSTOMER), combined with AND; give at least one "
            "of name, domain, country or role. Use it for questions such "
            "as 'which suppliers do we have in Germany?' and to find "
            "near-misses when an exact name lookup finds nothing. "
            "Results are deterministically ordered and bounded."
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "maxLength": 300},
                "domain": {"type": "string", "maxLength": 253},
                "country": {
                    "type": "string", "maxLength": 64,
                    "description": "ISO 3166-1 alpha-2 code or a country "
                                   "name.",
                },
                "role": {
                    "type": "string",
                    "enum": ["CUSTOMER", "FORMER_CUSTOMER", "LEAD",
                             "PROSPECT", "PARTNER", "SUPPLIER",
                             "DISTRIBUTOR", "COMPETITOR",
                             "REFERENCE_ORGANIZATION",
                             "INTERNAL_ORGANIZATION", "OTHER"],
                },
                "status": {
                    "type": "string",
                    "enum": ["ACTIVE", "UNRESOLVED", "DISSOLVED",
                             "ARCHIVED"],
                },
                "limit": {
                    "type": "integer",
                    "description": "Default 20; clamped to 1..50.",
                },
            },
            "additionalProperties": False,
        },
        execute=_tool_search_organization_directory,
    )


def _bounded_text(value: Any, limit: int) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _presence_label(entry: Dict[str, Any], limit: int) -> str:
    return _bounded_text(entry.get("input_label")
                         or entry.get("input_domain") or "", limit)


def _explaining_candidate(entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    verdict = entry.get("grace_verdict")
    if verdict not in _VERDICT_STATE:
        return None
    group, state = _VERDICT_STATE[verdict]
    pools = ([entry.get(group) or []] if group
             else [entry.get("matches") or [],
                   entry.get("possible_matches") or []])
    for pool in pools:
        for cand in pool:
            if state is None or cand.get("organization_state") == state:
                return cand
    return None


def _compact_row(entry: Dict[str, Any]) -> Dict[str, Any]:
    cand = _explaining_candidate(entry) or {}
    history = cand.get("addressed_history") or {}
    grace = cand.get("grace") or {}
    last = grace.get("last_addressed_at") or history.get("last_addressed_at")
    codes = history.get("campaign_codes") or []
    return {
        "entry_index": entry.get("entry_index"),
        "input_label": _presence_label(entry, _PROJECTION_LABEL_CHARS),
        "grace_verdict": entry.get("grace_verdict"),
        "organization_id": cand.get("organization_id"),
        "canonical_legal_name": _bounded_text(
            cand.get("canonical_legal_name"), _PROJECTION_LABEL_CHARS)
        if cand else None,
        "matched_by": list(cand.get("matched_by") or []),
        "last_addressed_on": str(last)[:10] if last else None,
        "campaign_code": codes[0] if codes else None,
        "grace_expires_at": grace.get("grace_expires_at"),
        "caveats": [c.get("code") for c in
                    entry.get("applicable_caveats") or []],
    }


_VERDICT_PHRASES = (
    ("would_violate", "would violate the grace period"),
    ("possible_violation", "possible violation(s) via a possible match"),
    ("grace_not_determinable", "not determinable (address-event "
                               "integrity)"),
    ("outside_grace", "previously addressed with the grace period "
                      "expired"),
    ("matched_not_addressed", "in the CRM but never addressed"),
    ("no_recorded_address_history", "no recorded address history"),
    ("not_checkable_verdict", "not checkable (no usable name or domain)"),
)


def _presence_summary(projection: Dict[str, Any]) -> str:
    counters = projection["counters"]
    total = int(counters.get("unique_entries") or 0)
    parts = [f"{int(counters.get(key) or 0)} {text}"
             for key, text in _VERDICT_PHRASES]
    scope = projection["evidence_scope"]
    policy = scope.get("grace_policy") or {}
    if policy.get("policy_source") == "CRM_DEFAULT":
        policy_text = (f"CRM Assistant default, {policy.get('grace_days')} "
                       "days, no active policy, not saved as a policy")
    else:
        policy_text = (f"ACTIVE policy v{policy.get('grace_policy_version')}"
                       f", {policy.get('grace_days')} days")
    summary = (
        f"Read-only presence check of {total} entr"
        f"{'y' if total == 1 else 'ies'} against recorded campaign "
        "history in the CRM (evidence class RELATIONAL_BUSINESS_STORE): "
        + "; ".join(parts) + f". Grace policy: {policy_text}. Open with "
        "the direct verdict from these counts and grace_verdict values, "
        "then one scope line built from evidence_scope (including the "
        "policy source); state caveats only from per-entry caveat codes; "
        "grace-period conclusions only, never eligibility.")
    notes = []
    if projection.get("violations_truncated"):
        notes.append("the violations list is truncated (the counts above "
                     "are complete)")
    if projection.get("other_findings_truncated"):
        notes.append("the other-findings list is truncated")
    if projection["no_recorded_history"].get("labels_truncated"):
        notes.append("only some no-history labels are listed")
    if notes:
        summary += " Note: " + "; ".join(notes) + "."
    return summary


def _project_presence_for_model(result: Dict[str, Any]) -> Dict[str, Any]:
    """Model-facing projection of a presence payload (spec §8.5).

    Fixed key order; the counters and evidence_scope are never cut; a
    deterministic shrink sequence (no-history labels, then other
    findings, then violations) keeps the serialized size within
    PRESENCE_PROJECTION_MAX_CHARS and sets the truncation flags.
    """
    entries = list(result.get("entries") or [])
    entries.sort(key=lambda e: (_VERDICT_ORDER.get(e.get("grace_verdict"),
                                                   99),
                                e.get("entry_index") or 0))
    violations = [_compact_row(e) for e in entries
                  if e.get("grace_verdict") in _VIOLATION_VERDICTS]
    others = [_compact_row(e) for e in entries
              if e.get("grace_verdict") in _OTHER_VERDICTS]
    no_history = [e for e in entries if e.get("grace_verdict")
                  == "NO_RECORDED_ADDRESS_HISTORY"]
    labels = [_presence_label(e, _PROJECTION_NO_HISTORY_LABEL_CHARS)
              for e in no_history]

    v_keep = min(len(violations), PROJECTION_MAX_VIOLATION_ROWS)
    o_keep = min(len(others), PROJECTION_MAX_OTHER_ROWS)
    l_keep = min(len(labels), PROJECTION_MAX_NO_HISTORY_LABELS)

    def build() -> Dict[str, Any]:
        projection: Dict[str, Any] = {
            "counters": dict(result.get("counters") or {}),
            "evidence_scope": dict(result.get("evidence_scope") or {}),
            "violations": violations[:v_keep],
            "violations_truncated": v_keep < len(violations),
            "other_findings": others[:o_keep],
            "other_findings_truncated": o_keep < len(others),
            "no_recorded_history": {
                "count": len(no_history),
                "labels": labels[:l_keep],
                "labels_truncated": l_keep < len(labels),
            },
        }
        projection["chat_summary"] = _presence_summary(projection)
        return projection

    projection = build()
    while len(json.dumps(projection, default=str)) > \
            PRESENCE_PROJECTION_MAX_CHARS:
        if l_keep:
            l_keep //= 2
        elif o_keep:
            o_keep //= 2
        elif v_keep:
            v_keep //= 2
        else:
            break
        projection = build()
    return projection


async def _tool_check_addressed_history_presence(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """check_addressed_history_presence: read-only presence check.

    Uses the same trusted-attachment guards as the resolver; the CRM
    route never stages or writes anything.  Returns the bounded
    model-facing projection, never the raw CRM payload.
    """
    attachment_id = (args.get("attachment_id") or "").strip()
    entries = args.get("entries")
    if bool(attachment_id) == (entries is not None):
        raise ToolExecutionError(
            "invalid_arguments",
            "Give either attachment_id (an attached list) or entries "
            "(named companies), not both and not neither.")
    payload: Dict[str, Any] = {}
    if attachment_id:
        if not ctx.allowed_attachment_ids:
            raise ToolExecutionError(
                "missing_attachment",
                "Attach the company list (CSV, XLSX or plain text) to "
                "the current chat session first.",
            )
        if attachment_id not in ctx.allowed_attachment_ids:
            raise ToolExecutionError(
                "identifier_not_allowed",
                "attachment_id is not an attachment of the current chat "
                "session.",
                http_status=403,
            )
        payload["session_id"] = ctx.session_id
        payload["attachment_id"] = attachment_id
    else:
        if not isinstance(entries, list) or not entries or \
                len(entries) > _PRESENCE_MAX_ENTRIES:
            raise ToolExecutionError(
                "invalid_arguments",
                f"entries must list 1 to {_PRESENCE_MAX_ENTRIES} "
                "companies.")
        clean = []
        for item in entries:
            if not isinstance(item, dict):
                raise ToolExecutionError(
                    "invalid_arguments",
                    "each entry must be an object with name and/or "
                    "domain.")
            entry = {k: str(item[k]).strip() for k in ("name", "domain")
                     if item.get(k) and str(item[k]).strip()}
            if not entry:
                raise ToolExecutionError(
                    "invalid_arguments",
                    "each entry needs a name or a domain.")
            clean.append(entry)
        payload["entries"] = clean
    if args.get("target_campaign_code"):
        payload["target_campaign_code"] = str(
            args["target_campaign_code"]).strip()[:64]
    if args.get("row_limit") is not None:
        payload["row_limit"] = args["row_limit"]
    result = await _crm_request(
        "POST", "/api/v2/crm/campaigns/addressed-history/presence",
        json=payload)
    return _project_presence_for_model(result)


async def _tool_search_organization_directory(
        args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    """search_organization_directory: bounded read-only directory."""
    params: Dict[str, Any] = {}
    for key in ("name", "domain", "country", "role", "status"):
        value = args.get(key)
        if value is not None and str(value).strip():
            params[key] = str(value).strip()
    if not any(k in params for k in ("name", "domain", "country", "role")):
        raise ToolExecutionError(
            "invalid_arguments",
            "Give at least one of name, domain, country or role.")
    if args.get("limit") is not None:
        try:
            params["limit"] = int(args["limit"])
        except (TypeError, ValueError) as exc:
            raise ToolExecutionError(
                "invalid_arguments", "limit must be an integer.") from exc
    result = await _crm_request(
        "GET", "/api/v2/crm/campaigns/organizations/directory",
        params=params)
    count = int(result.get("count") or 0)
    total = int(result.get("total_matching") or 0)
    bound = " (lower bound)" if result.get(
        "total_matching_is_lower_bound") else ""
    if count == 0:
        summary = ("No canonical organization in the CRM matches these "
                   "filters (read-only directory). State that plainly, "
                   "naming the filters used; do not guess an "
                   "organization_id.")
    else:
        summary = (f"{count} of {total}{bound} matching canonical "
                   "organization(s) returned (read-only directory, "
                   "deterministic order).")
        if result.get("truncated"):
            summary += " The list is truncated; say how many matched."
    for caveat in result.get("applicable_caveats") or []:
        if caveat.get("code") == "COUNTRY_UNRECORDED":
            summary += (
                f" {int(caveat.get('count') or 0)} organization(s) in the "
                "CRM have no recorded country and cannot match a country "
                "filter; mention this.")
    result["chat_summary"] = summary
    return result
