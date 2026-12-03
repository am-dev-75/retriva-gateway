# SPDX-License-Identifier: Apache-2.0
"""Propose tools generated from Core's operation declarations
(Spec 052 §7, Phase 2; ADR-051).

A propose tool calls Core's ``prepare`` through ``POST /proposals`` and
tells the user what was prepared.  It never applies anything: the commit
is a separate, authenticated step outside the conversation (§8), and
this module has no access to it.

Coverage (acceptance A.2): every direct assistant tool whose effect is
``STATE_CHANGE`` or ``PAID_COMPUTE`` is either *migrated* (mapped to a
declared operation, and removed from the registry when change sets are
on) or *pending migration* (unchanged until its module declares the
operation; CRM in Phase 3).  ``STAGING`` stays outside change sets
(OP-5).
"""

from __future__ import annotations

import re
import threading
import time
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from retriva_gateway.agent.tool_effects import ToolEffect

#: Direct tool → the operation that replaces it.  Filled as modules
#: migrate (Phase 3); a migrated tool leaves the registry when change
#: sets are on and its operation is declared.
MIGRATED_TOOLS: Dict[str, str] = {
    # Spec 052 Phase 3 (OP-8): the five most frequent CRM write requests.
    "commit_company_import": "crm.commit_company_import",
    "create_campaign": "crm.create_campaign",
    "mark_company_addressed": "crm.mark_company_addressed",
    "approve_acp": "crm.approve_acp",
    "activate_acp": "crm.activate_acp",
}

#: Direct tools that still change data themselves, until their module
#: declares the operation.  The coverage test fails if a new
#: STATE_CHANGE or PAID_COMPUTE tool appears in neither table.
PENDING_MIGRATION = frozenset({
    "qualify_candidates", "cancel_qualification_job",
    "approve_campaign_audience", "commit_campaign_audience",
    "import_campaign_company_history",
    "update_company_campaign_outcome", "propose_acp_cohort",
    "update_acp_cohort_member", "submit_acp_cohort_for_review",
    "approve_acp_cohort", "generate_acp", "submit_acp_for_review",
    "rollback_acp_activation",
    "enrich_acp_cohort_evidence", "accept_acp_enrichment_evidence",
    "revoke_addressed_event", "review_campaign_history_row",
    "approve_campaign_history_batch", "commit_campaign_history_batch",
    "amend_campaign_history", "create_grace_policy_draft",
    "submit_grace_policy", "review_grace_policy", "approve_grace_policy",
    "activate_grace_policy", "rollback_grace_policy",
    "revoke_grace_policy", "propose_campaign_exclusion",
    "review_campaign_exclusion", "approve_campaign_exclusion",
    "activate_campaign_exclusion", "revoke_campaign_exclusion",
    "supersede_campaign_exclusion", "expire_campaign_exclusion",
})

#: Effects that must go through change sets (OP-5: PAID_COMPUTE yes,
#: STAGING no).
GOVERNED_EFFECTS = frozenset({ToolEffect.STATE_CHANGE.value,
                              ToolEffect.PAID_COMPUTE.value})

TOOL_PREFIX = "propose_"
_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_CATALOG_TTL_SECONDS = 60.0

PROPOSE_SUFFIX = (
    " This only prepares the change for review: nothing changes until a "
    "person commits it in the pending-changes panel. Use it whenever the "
    "user asks for this change, even if they may lack the permission; the "
    "preview tells them whether they can commit it.")


def is_propose_tool(name: str) -> bool:
    """A generated propose tool (``propose_<module>__<operation>``); the
    double underscore tells it apart from direct tools such as
    ``propose_acp_cohort``."""
    return name.startswith(TOOL_PREFIX) and "__" in name[len(TOOL_PREFIX):]


def tool_name(operation_id: str) -> Optional[str]:
    """``crm.update_domain`` → ``propose_crm__update_domain`` (None when
    the name would exceed the 64-character function-name limit)."""
    name = TOOL_PREFIX + operation_id.replace(".", "__")
    return name if _NAME_RE.match(name) else None


class OperationCatalog:
    """Core's declarations, refreshed at most once a minute.  A failed
    refresh keeps the last good list (empty at first): the assistant then
    simply has no propose tools."""

    def __init__(self, ttl: float = _CATALOG_TTL_SECONDS) -> None:
        self._ttl = ttl
        self._declarations: List[Dict[str, Any]] = []
        self._loaded_at: float = 0.0

    def declarations(self) -> List[Dict[str, Any]]:
        return list(self._declarations)

    def set(self, declarations: List[Dict[str, Any]]) -> None:
        self._declarations = [d for d in declarations if _well_formed(d)]
        self._loaded_at = time.monotonic()

    async def refresh_if_stale(self, client=None) -> None:
        if (self._loaded_at
                and time.monotonic() - self._loaded_at < self._ttl):
            return
        if client is None:
            from retriva_gateway.core.change_sets import change_set_client
            client = client or change_set_client
        try:
            self.set(await client.operations())
        except Exception as exc:  # noqa: BLE001 — keep the last good list
            logger.warning("change_set_catalog_refresh_failed "
                           f"error={type(exc).__name__}")
            self._loaded_at = time.monotonic()


def _well_formed(decl: Dict[str, Any]) -> bool:
    try:
        schema = decl["params_schema"]
        return (isinstance(decl["operation_id"], str)
                and tool_name(decl["operation_id"]) is not None
                and isinstance(decl["description"], str)
                and schema.get("type") == "object"
                and schema.get("additionalProperties") is False)
    except (KeyError, TypeError, AttributeError):
        return False


operation_catalog = OperationCatalog()

#: ``chat_proposals_total{operation_id, outcome}`` (Spec 050 revision 6
#: §20.8): content-free; the operation id is a declared one and the
#: outcome is closed.
PROPOSAL_OUTCOMES = ("PREPARED", "TARGET_AMBIGUOUS", "INVALID")
_proposals: Counter = Counter()
_proposals_lock = threading.Lock()


def _count_proposal(operation_id: str, outcome: str) -> None:
    if outcome not in PROPOSAL_OUTCOMES:
        raise ValueError(f"unknown proposal outcome: {outcome!r}")
    with _proposals_lock:
        _proposals[(operation_id, outcome)] += 1


def chat_proposals_total() -> Dict[Tuple[str, str], int]:
    with _proposals_lock:
        return dict(_proposals)


def _summarize(change_set: Dict[str, Any], item_id: str) -> Dict[str, Any]:
    item = next((i for i in change_set.get("items", [])
                 if i.get("item_id") == item_id), {})
    pending = sum(1 for i in change_set.get("items", [])
                  if i.get("result") == "PENDING")
    return {
        "status": "PREPARED",
        "title": item.get("title"),
        "preview": item.get("preview"),
        "warnings": item.get("warnings", []),
        "can_commit": item.get("can_commit"),
        "required_permission": item.get("required_permission"),
        "pending_changes": pending,
        "message": ("Prepared, not applied. Tell the user what was "
                    "prepared and that they can review and commit it in "
                    "the pending-changes panel."
                    + ("" if item.get("can_commit") else
                       " They do not hold the permission to commit it; "
                       "someone who does can.")),
    }


def build_propose_tool(decl: Dict[str, Any], client=None):
    from retriva_gateway.agent.tools import ToolDefinition, ToolExecutionError
    from retriva_gateway.core.change_sets import ChangeSetUpstreamError

    operation_id = decl["operation_id"]

    async def execute(args: Dict[str, Any], ctx) -> Dict[str, Any]:
        from retriva_gateway.core.change_sets import change_set_client
        api = client or change_set_client
        try:
            out = await api.propose(ctx.session_id, operation_id, dict(args))
        except ChangeSetUpstreamError as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            code = detail.get("code")
            if code == "target_ambiguous":
                _count_proposal(operation_id, "TARGET_AMBIGUOUS")
                return {"status": "TARGET_AMBIGUOUS",
                        "candidates": detail.get("candidates", []),
                        "message": ("More than one record matches. Ask the "
                                    "user which one they mean; nothing was "
                                    "prepared.")}
            if code == "change_invalid":
                _count_proposal(operation_id, "INVALID")
                return {"status": "INVALID",
                        "message": detail.get("message", "")}
            raise ToolExecutionError(
                code or "change_set_unavailable",
                "the change could not be prepared",
                http_status=exc.status)
        _count_proposal(operation_id, "PREPARED")
        return _summarize(out.get("change_set", {}), out.get("item_id"))

    return ToolDefinition(
        name=tool_name(operation_id),
        description=decl["description"].rstrip() + PROPOSE_SUFFIX,
        parameters=decl["params_schema"],
        execute=execute,
        # Proposing writes only the session's change set, never business
        # data (Spec 052 §7; Spec 050 revision 6 §20.2).
        effect=ToolEffect.PROPOSAL.value,
        destructive=False,
    )


def build_propose_tools(declarations: List[Dict[str, Any]], client=None):
    return [build_propose_tool(d, client) for d in declarations
            if _well_formed(d)]


def migrated_tools_to_remove(declarations: List[Dict[str, Any]]) -> set:
    declared = {d.get("operation_id") for d in declarations}
    return {tool for tool, op in MIGRATED_TOOLS.items() if op in declared}
