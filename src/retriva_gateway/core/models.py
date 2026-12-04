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

from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List, Literal
from enum import Enum

class MetadataFilterMode(str, Enum):
    SOFT = "soft"
    HARD = "hard"

class ErrorDetail(BaseModel):
    code: str
    message: Any
    details: Optional[Dict[str, Any]] = Field(default_factory=dict)

class ErrorResponse(BaseModel):
    error: ErrorDetail

class CapabilitiesResponse(BaseModel):
    chat: bool
    knowledge_bases: bool
    documents: bool
    ingestion: bool
    artifacts: bool
    folder_upload: bool
    speech_input: bool
    auth: bool
    # Spec 050 (additive): present, and true, only when
    # AGENT_PLANE_HINT_ENABLED is on.  The WebUI then shows the three-way
    # plane preference instead of the binary switch.
    plane_routing: Optional[bool] = None

class HealthResponse(BaseModel):
    status: str = "healthy"
    version: str = "0.1.0"

class MetadataFilter(BaseModel):
    field: str
    operator: str
    value: Optional[Any] = None

class ChatRequest(BaseModel):
    message: str
    kb_ids: List[str] = ["default"]
    metadata_filters: Optional[List[MetadataFilter]] = None
    metadata_filter_mode: MetadataFilterMode = MetadataFilterMode.SOFT
    stream: bool = False
    filters: Optional[Dict[str, Any]] = None # Legacy support
    # --- Agent mode (optional; plain chat when absent) ---
    # Chat session owning any candidate attachments. When set together with
    # tools_enabled, the Gateway runs the bounded tool-calling agent loop.
    session_id: Optional[str] = None
    # Explicit opt-in for the tool-calling agent loop.
    tools_enabled: bool = False
    # Attachment IDs the model may reference (must belong to session_id).
    # Empty = no attachments available to the agent.
    attachment_ids: Optional[List[str]] = None
    # --- Per-turn routing override (optional; additive) -------------------
    # When true, the turn is forced onto the Company Intelligence
    # (agent-loop) plane AFTER the deterministic safety layer has run
    # unchanged: any terminal deterministic outcome still wins. RAG-style
    # turns enter the loop with read-only tool admission (destructive=False);
    # consequential commands keep their existing command/confirmation
    # semantics. Absent/false preserves the current behavior byte-identically.
    force_deterministic: bool = False
    # Spec 050 §10.1 (additive): the typed plane preference.  Honored only
    # when AGENT_PLANE_HINT_ENABLED is on; ``force_deterministic`` stays as
    # the alias of ``data``.  ``force_deterministic=true`` with
    # ``plane_hint="kb"`` is a 422 ``plane_hint_conflict``.
    plane_hint: Optional[Literal["auto", "kb", "data"]] = None

class SearchRequest(BaseModel):
    query: str
    kb_ids: List[str] = ["default"]
    metadata_filters: Optional[List[MetadataFilter]] = None
    metadata_filter_mode: MetadataFilterMode = MetadataFilterMode.SOFT
    limit: int = 50
    is_discovery: bool = False
    case_sensitive: bool = False
    filters: Optional[Dict[str, Any]] = None # Legacy support

class TranscribeResponse(BaseModel):
    text: str
    language: Optional[str] = None
    duration_ms: Optional[int] = None
    model: Optional[str] = None
