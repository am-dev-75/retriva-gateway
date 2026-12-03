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

from fastapi import APIRouter
from retriva_gateway.api.v2 import health, capabilities, chat, kbs, documents, ingestion, artifacts, speech, metadata, system, sources, sessions, crm
from retriva_gateway.api.internal import sources as internal_sources
from retriva_gateway.api.internal_routing import router as internal_routing_router

# Legacy/internal router
api_router = APIRouter(prefix="/gateway")
api_router.include_router(health.router)
api_router.include_router(capabilities.router)
api_router.include_router(chat.router)
api_router.include_router(kbs.router)
api_router.include_router(documents.router)
api_router.include_router(ingestion.router)
api_router.include_router(artifacts.router)
api_router.include_router(speech.router)
api_router.include_router(metadata.router)
api_router.include_router(system.router)
api_router.include_router(sources.router)
api_router.include_router(internal_sources.router)
api_router.include_router(internal_routing_router)

# Public v2 router (matches Core structure)
api_v2_router = APIRouter(prefix="/api/v2")
api_v2_router.include_router(documents.router)
api_v2_router.include_router(metadata.router)
api_v2_router.include_router(ingestion.router)
api_v2_router.include_router(artifacts.router)
api_v2_router.include_router(capabilities.router)
api_v2_router.include_router(speech.router)
api_v2_router.include_router(sources.router)
api_v2_router.include_router(sessions.router)
api_v2_router.include_router(crm.router)
# Spec 052: change sets (answers 404 unless CHANGE_SETS_ENABLED).
from retriva_gateway.api.v2 import change_sets as _change_sets  # noqa: E402
api_v2_router.include_router(_change_sets.router)

# Root-level STT router — the /execute spec requires POST /stt/transcribe
# to be reachable without any prefix.
stt_router = speech.router

