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

import json
from typing import Annotated, Any, List, Literal

from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from pydantic import BeforeValidator, computed_field, model_validator

VERSION = "1.8.0"


def _parse_string_list(value: Any) -> list[str]:
    """Parse env list values from JSON arrays or comma-separated strings."""
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        if raw.startswith("["):
            parsed = json.loads(raw)
            if not isinstance(parsed, list):
                raise ValueError("expected a JSON array")
            return [str(item).strip() for item in parsed if str(item).strip()]
        return [item.strip() for item in raw.split(",") if item.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return value


StringList = Annotated[List[str], NoDecode, BeforeValidator(_parse_string_list)]

class Settings(BaseSettings):
    GATEWAY_HOST: str = "0.0.0.0"
    GATEWAY_PORT: int = 8002
    
    # Retriva Core URLs
    # We allow separate URLs for ingestion and chat to match docker-compose setup
    RETRIVA_CORE_INGESTION_URL: str = "http://localhost:8000"
    RETRIVA_CORE_CHAT_URL: str = "http://localhost:8001"

    # Browser-reachable base URL of this gateway (used to build absolute,
    # clickable links the chat presents to human reviewers).  Defaults to
    # the locally published port; deployments behind a reverse proxy or a
    # non-localhost host should override it.
    GATEWAY_PUBLIC_URL: str = "http://localhost:8002"
    
    # --- Authentication ---
    # Which auth provider to use. "none" = no authentication (default).
    # Other values (e.g. "entra") require the corresponding Retriva Pro package.
    RETRIVA_AUTH_PROVIDER: str = "none"
    # Paths that bypass authentication (prefix match).
    RETRIVA_AUTH_EXEMPT_PATHS: StringList = ["/health", "/ready", "/capabilities"]
    GATEWAY_ENABLE_ARTIFACTS: bool = True
    GATEWAY_ENABLE_FOLDER_UPLOAD: bool = True
    GATEWAY_ENABLE_SPEECH_INPUT: bool = False
    GATEWAY_MAX_UPLOAD_MB: int = 500
    GATEWAY_UPLOAD_TMP_DIR: str = "/tmp/retriva-gateway-uploads"
    GATEWAY_CORS_ORIGINS: StringList = ["http://localhost:5173", "http://localhost:3000", "http://localhost:5174"]
    
    # --- Speech-to-Text (Whisper) ---
    STT_ENABLED: bool = True
    WHISPER_SERVER_URL: str = "http://127.0.0.1:8080/inference"
    STT_MAX_AUDIO_BYTES: int = 20_971_520          # 20 MiB
    STT_REQUEST_TIMEOUT_SECONDS: int = 120

    # --- Dynamic Ingestion (Connected Sources) ---
    DYNAMIC_INGESTION_ENABLED: bool = True
    DYNAMIC_INGESTION_DATA_DIR: str = "/tmp/retriva-gateway-dynamic-sources"
    ALLOWED_CONNECTOR_TYPES: StringList = ["mediawiki", "email_agent"]
    DEFAULT_TENANT_ID: str = "internal-company"
    # Default Qdrant collection when auth is disabled or principal has no
    # collection claim.  Matches Core's RETRIVA_DEFAULT_COLLECTION in
    # single-tenant deployments.
    RETRIVA_DEFAULT_COLLECTION: str = "retriva_chunks"
    GATEWAY_INTERNAL_SERVICE_TOKEN: str = ""  # Empty = auth disabled for internal endpoints

    # --- Chat agent loop (typed extension tools) ---
    # Master switch: when False, /gateway/chat behaves exactly as before
    # (plain RAG passthrough) even when session_id/tools_enabled are sent.
    AGENT_TOOLS_ENABLED: bool = True
    # Allow-list of tool names the model may invoke. Empty = all registered.
    AGENT_TOOL_ALLOWLIST: StringList = []
    # Spec 021 review fix 21: the 19 ACP/enrichment tool schemas re-send
    # on every agent-mode iteration.  Deployments without the CRM
    # PostgreSQL extension set this false so the schemas (and their
    # token cost) disappear; the tools also all fail typed there.
    AGENT_ACP_TOOLS_ENABLED: bool = True
    # Spec 049 D-14 (§18 model-facing gate): the read-only
    # check_addressed_history_presence and search_organization_directory
    # chat tools, their model-facing projection, the flag-on tool
    # descriptions/summaries and the 16d-P prompt variant.  Default off:
    # the registry, cards, catalog digest, system prompt, descriptions
    # and summaries are byte-identical to the pre-Spec-049 behavior.
    # Enabling it is the governed Phase 4 deployment step (together with
    # CRM_PRESENCE_CHECK_ENABLED on the CRM side).
    AGENT_CRM_PRESENCE_TOOLS_ENABLED: bool = False
    # Spec 052 (ADR-051): draft-then-commit change sets.  When True the
    # assistant gets one propose tool per operation declared in Core,
    # direct tools of migrated operations leave the registry, and the
    # /api/v2/change-sets routes answer.  Default off: the registry,
    # tool schemas and routes are byte-identical to before.  Core's
    # CHANGE_SETS_ENABLED must be on too.
    CHANGE_SETS_ENABLED: bool = False
    # Max LLM<->tool iterations per chat request (recursion protection).
    AGENT_MAX_TOOL_ITERATIONS: int = 6
    # Per-tool-call timeout in seconds.
    AGENT_TOOL_TIMEOUT_SECONDS: float = 120.0

    # --- Hybrid intent routing (Spec 001 / ADR-0002, Phase B) ---
    # off (default) = the legacy single-regex router: exact legacy
    # externally observable behavior, including the documented D1-D5
    # defects, and the exact legacy qualification-specific 503 body.
    # off is the rollback state.  shadow / active activate the new
    # deterministic pipeline and its D1-D5 fixes; Phase B implements the
    # deterministic subset only (no classifier until Phase D, so active
    # grants no classifier influence yet).  Strict closed set: any other
    # value fails startup validation (never silently coerced).
    AGENT_INTENT_ROUTER_MODE: Literal["off", "shadow", "active"] = "off"

    # --- Gateway classifier policy (Spec 001 Phase D; C7).  Process-
    # global, startup-validated; never varying by tenant/principal/
    # user/session/KB/message/metadata/classifier or model output.
    # The classifier is UNTRUSTED advisory input; mode off never
    # invokes it; streaming never invokes it (Phase E owns streaming
    # behavior).  The transport (provider/model/endpoint/region/
    # credentials) is Core's deployment-global configuration — the
    # Gateway never selects it per request. ---
    AGENT_INTENT_CLASSIFIER_ENABLED: bool = False
    # Minimum accepted confidence for any active-mode recommendation
    # (accepted range [0.50, 1.00]).
    AGENT_INTENT_CLASSIFIER_MIN_CONFIDENCE: float = 0.85
    # Minimum accepted confidence for active-mode SAFE-workflow
    # recommendations (>= MIN_CONFIDENCE; accepted range [0.50,1.00]).
    AGENT_INTENT_CLASSIFIER_SAFE_WORKFLOW_MIN_CONFIDENCE: float = 0.90
    # Deterministic truncation bound for the classification message.
    AGENT_INTENT_CLASSIFIER_MAX_INPUT_CHARS: int = 2000
    # Categorical context bound (Phase D hints: presence + family).
    AGENT_INTENT_CLASSIFIER_MAX_CONTEXT_TURNS: int = 4
    # Fail mode: 'clarify' is the only permitted value (Spec 001 C7).
    AGENT_INTENT_CLASSIFIER_FAIL_MODE: Literal["clarify"] = "clarify"
    # Dedicated internal service credential for the Core
    # classification endpoint (never reused from another service;
    # secret reference only).
    AGENT_INTENT_CLASSIFIER_SERVICE_AUTH_TOKEN: str = ""
    # Per-attempt HTTP timeout for the classification call.
    AGENT_INTENT_CLASSIFIER_HTTP_TIMEOUT_SECONDS: float = 35.0

    # --- Catalog-driven semantic router (Spec 040 Phase C; SC3) ---
    # Safe by default: off.  Distinct authority from the Phase D
    # classifier, so the two capabilities roll back independently.
    AGENT_SEMANTIC_ROUTER_ENABLED: bool = False
    AGENT_SEMANTIC_ROUTER_MIN_CONFIDENCE: float = 0.85
    AGENT_SEMANTIC_ROUTER_FAMILY_MIN_CONFIDENCE: float = 0.85
    AGENT_SEMANTIC_ROUTER_HTTP_TIMEOUT_SECONDS: float = 35.0
    AGENT_SEMANTIC_ROUTER_MAX_INPUT_CHARS: int = 2000

    # --- Capability-grounded multi-plane routing (Spec 050 §13.1) ---
    # Defaults reproduce today's behavior exactly.
    # off: today.  shadow: the v3 router records, fire-and-forget; the
    # served outcome is unchanged.  active: Spec 050 §5 + §8 decide.
    AGENT_PLANE_ROUTER_MODE: Literal["off", "shadow", "active"] = "off"
    # Registers the ``search_knowledge_base`` tool (effect READ).
    AGENT_KB_TOOL_ENABLED: bool = False
    # Honors the typed ``plane_hint`` (auto | kb | data) and advertises
    # ``capabilities.plane_routing`` (the WebUI then shows the three-way
    # preference instead of the binary switch).
    AGENT_PLANE_HINT_ENABLED: bool = False
    # v3 acceptance threshold, within [0.50, 0.95] (OP-5).
    AGENT_PLANE_ROUTER_MIN_CONFIDENCE: float = 0.60
    # Must exceed the Core v3 budget (D-21).
    AGENT_PLANE_ROUTER_HTTP_TIMEOUT_SECONDS: float = 12.0
    # Per-call retrieval timeout of ``search_knowledge_base`` (§9.1).
    AGENT_KB_TOOL_TIMEOUT_SECONDS: float = 10.0
    # Revision 5 (§7.5, D-37): the operator-managed, read-only system
    # product-guide KB id.  Empty (the default) = none is configured, and
    # every path behaves as before.  Stays empty on a deployment until
    # the read-only enforcement of Spec 051 is deployed there (OP-31).
    AGENT_SYSTEM_KB_ID: str = ""

    # --- Workflow-context registry (Spec 001 Phase C; addendum D-5) ---
    # Process-global, startup-validated bounds — they cannot vary by
    # tenant, principal, session, KB, request, metadata, message,
    # classifier, or model.  No environment-template change.
    AGENT_WORKFLOW_CONTEXT_MAX_ENTRIES: int = 200
    AGENT_WORKFLOW_CONTEXT_TTL_SECONDS: int = 1800
    # Hard cap on the service-provided confirmation lifetime (seconds).
    AGENT_CONFIRMATION_MAX_LIFETIME_SECONDS: int = 900

    # --- Trusted service principal (Spec 021 review fix: actor fidelity) ---
    # When auth is DISABLED (RETRIVA_AUTH_PROVIDER=none) the gateway is the
    # trusted machine caller: present this principal to the CRM extension
    # (X-Service-Principal) so the CRM honors declared body actor ids for
    # attribution (chat:sess_..., console reviewer ids) instead of collapsing
    # every action to "anonymous".  Must match the CRM's
    # CRM_EXECUTOR_SERVICE_PRINCIPAL; empty keeps the legacy anonymous
    # behavior.  With auth ENABLED the authenticated user header stays
    # authoritative and this value is never sent.
    RETRIVA_SERVICE_PRINCIPAL: str = ""

    LOG_LEVEL: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @computed_field
    @property
    def GATEWAY_ENABLE_AUTH(self) -> bool:
        """Auth is enabled when a real provider is configured."""
        return self.RETRIVA_AUTH_PROVIDER != "none"

    @model_validator(mode="after")
    def _sync_speech_flag(self) -> "Settings":
        """Keep the capability flag in sync: if STT is enabled, advertise speech_input."""
        if self.STT_ENABLED:
            self.GATEWAY_ENABLE_SPEECH_INPUT = True
        return self

    @model_validator(mode="after")
    def _validate_phase_c_registry_bounds(self) -> "Settings":
        """Startup validation of the Phase C registry bounds (addendum
        D-5): positive entries/TTL; confirmation lifetime within
        1..900 seconds.  Fails startup on any violation."""
        if self.AGENT_WORKFLOW_CONTEXT_MAX_ENTRIES <= 0:
            raise ValueError(
                "AGENT_WORKFLOW_CONTEXT_MAX_ENTRIES must be positive")
        if self.AGENT_WORKFLOW_CONTEXT_TTL_SECONDS <= 0:
            raise ValueError(
                "AGENT_WORKFLOW_CONTEXT_TTL_SECONDS must be positive")
        if not 1 <= self.AGENT_CONFIRMATION_MAX_LIFETIME_SECONDS <= 900:
            raise ValueError(
                "AGENT_CONFIRMATION_MAX_LIFETIME_SECONDS must be within "
                "1..900 seconds")
        return self

    @model_validator(mode="after")
    def _validate_phase_d_classifier_policy(self) -> "Settings":
        """Startup validation of the Phase D classifier policy settings
        (Spec 001 C7): thresholds within [0.50, 1.00];
        SAFE_WORKFLOW_MIN_CONFIDENCE >= MIN_CONFIDENCE.  Fails startup
        on any violation."""
        for name in ("AGENT_INTENT_CLASSIFIER_MIN_CONFIDENCE",
                     "AGENT_INTENT_CLASSIFIER_SAFE_WORKFLOW_MIN_CONFIDENCE"):
            if not 0.50 <= getattr(self, name) <= 1.00:
                raise ValueError(f"{name} must be within [0.50, 1.00]")
        if (self.AGENT_INTENT_CLASSIFIER_SAFE_WORKFLOW_MIN_CONFIDENCE
                < self.AGENT_INTENT_CLASSIFIER_MIN_CONFIDENCE):
            raise ValueError(
                "AGENT_INTENT_CLASSIFIER_SAFE_WORKFLOW_MIN_CONFIDENCE "
                "must be >= AGENT_INTENT_CLASSIFIER_MIN_CONFIDENCE")
        if self.AGENT_INTENT_CLASSIFIER_HTTP_TIMEOUT_SECONDS <= 0:
            raise ValueError(
                "AGENT_INTENT_CLASSIFIER_HTTP_TIMEOUT_SECONDS must be "
                "positive")
        return self

    @model_validator(mode="after")
    def _validate_plane_router_policy(self) -> "Settings":
        """Startup validation of the Spec 050 flags (§13.1): fails
        startup on any violation."""
        if (self.AGENT_PLANE_ROUTER_MODE != "off"
                and self.AGENT_INTENT_ROUTER_MODE == "off"):
            raise ValueError(
                "AGENT_PLANE_ROUTER_MODE != off requires "
                "AGENT_INTENT_ROUTER_MODE != off")
        if (self.AGENT_PLANE_ROUTER_MODE == "active"
                and not self.AGENT_KB_TOOL_ENABLED):
            raise ValueError(
                "AGENT_PLANE_ROUTER_MODE=active requires "
                "AGENT_KB_TOOL_ENABLED=true")
        if not 0.50 <= self.AGENT_PLANE_ROUTER_MIN_CONFIDENCE <= 0.95:
            raise ValueError(
                "AGENT_PLANE_ROUTER_MIN_CONFIDENCE must be within "
                "[0.50, 0.95]")
        if self.AGENT_PLANE_ROUTER_HTTP_TIMEOUT_SECONDS <= 0:
            raise ValueError(
                "AGENT_PLANE_ROUTER_HTTP_TIMEOUT_SECONDS must be positive")
        if not 0 < self.AGENT_KB_TOOL_TIMEOUT_SECONDS < (
                self.AGENT_TOOL_TIMEOUT_SECONDS):
            raise ValueError(
                "AGENT_KB_TOOL_TIMEOUT_SECONDS must be > 0 and below "
                "AGENT_TOOL_TIMEOUT_SECONDS")
        kb_id = self.AGENT_SYSTEM_KB_ID.strip()
        if kb_id and (len(kb_id) > 64 or any(
                c.isspace() or c == "," for c in kb_id)):
            raise ValueError(
                "AGENT_SYSTEM_KB_ID must be a single KB id (no spaces or "
                "commas, at most 64 characters)")
        return self

    @model_validator(mode="after")
    def _validate_semantic_router_policy(self) -> "Settings":
        """Startup validation of the Spec 040 semantic-router flags
        (SC3): thresholds within [0.50, 1.00], FAMILY >= MIN, positive
        timeout/input bound.  Fails startup on any violation."""
        for name in ("AGENT_SEMANTIC_ROUTER_MIN_CONFIDENCE",
                     "AGENT_SEMANTIC_ROUTER_FAMILY_MIN_CONFIDENCE"):
            if not 0.50 <= getattr(self, name) <= 1.00:
                raise ValueError(f"{name} must be within [0.50, 1.00]")
        if (self.AGENT_SEMANTIC_ROUTER_FAMILY_MIN_CONFIDENCE
                < self.AGENT_SEMANTIC_ROUTER_MIN_CONFIDENCE):
            raise ValueError(
                "AGENT_SEMANTIC_ROUTER_FAMILY_MIN_CONFIDENCE must be "
                ">= AGENT_SEMANTIC_ROUTER_MIN_CONFIDENCE")
        if self.AGENT_SEMANTIC_ROUTER_HTTP_TIMEOUT_SECONDS <= 0:
            raise ValueError(
                "AGENT_SEMANTIC_ROUTER_HTTP_TIMEOUT_SECONDS must be "
                "positive")
        if self.AGENT_SEMANTIC_ROUTER_MAX_INPUT_CHARS <= 0:
            raise ValueError(
                "AGENT_SEMANTIC_ROUTER_MAX_INPUT_CHARS must be positive")
        return self

settings = Settings()
