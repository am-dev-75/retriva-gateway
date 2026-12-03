# SPDX-License-Identifier: Apache-2.0
"""Gateway client for Core's change-set routes (Spec 052 Phase 2).

Every request carries the acting person in ``X-Retriva-User`` (also when
a service principal is configured), because change sets record who
proposed and who committed each change.

The propose tools use :meth:`ChangeSetClient.operations` and
:meth:`ChangeSetClient.propose` only; ``commit`` is called from the
public API route, never from the agent.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import httpx

from retriva_gateway.core.client import core_client
from retriva_gateway.core.context import get_principal

BASE = "/api/v2/change-sets"


class ChangeSetUpstreamError(Exception):
    """Core answered with an error; ``detail`` is Core's typed body."""

    def __init__(self, status: int, detail: Any):
        self.status = status
        self.detail = detail
        super().__init__(f"change-set request failed ({status})")


class ChangeSetClient:
    async def _call(self, method: str, path: str, **kwargs) -> httpx.Response:
        headers = {"X-Retriva-User": get_principal().id}
        try:
            return await core_client._request(
                method, core_client.ingestion_base_url, BASE + path,
                headers=headers, **kwargs)
        except httpx.HTTPStatusError as exc:
            try:
                detail = exc.response.json().get("detail")
            except ValueError:
                detail = None
            raise ChangeSetUpstreamError(exc.response.status_code,
                                         detail) from exc

    async def operations(self) -> List[Dict[str, Any]]:
        return (await self._call("GET", "/operations")).json()

    async def propose(self, session_id: str, operation_id: str,
                      args: Dict[str, Any]) -> Dict[str, Any]:
        return (await self._call("POST", "/proposals", json={
            "session_id": session_id, "operation_id": operation_id,
            "args": args})).json()

    async def current(self, session_id: str) -> Dict[str, Any]:
        return (await self._call("GET", "/current",
                                 params={"session_id": session_id})).json()

    async def list_sets(self, limit: int = 50) -> List[Dict[str, Any]]:
        return (await self._call("GET", "", params={"limit": limit})).json()

    async def get(self, change_set_id: str) -> Dict[str, Any]:
        return (await self._call("GET", f"/{change_set_id}")).json()

    async def remove_item(self, change_set_id: str, item_id: str) -> None:
        await self._call("DELETE", f"/{change_set_id}/items/{item_id}")

    async def discard(self, change_set_id: str) -> Dict[str, Any]:
        return (await self._call("POST", f"/{change_set_id}/discard")).json()

    async def commit(self, change_set_id: str, body: Dict[str, Any]
                     ) -> Dict[str, Any]:
        return (await self._call("POST", f"/{change_set_id}/commit",
                                 json=body)).json()


change_set_client = ChangeSetClient()


def opaque_id(value: Optional[str], prefix: str) -> str:
    """Path ids are opaque Core ids; refuse anything else before it
    reaches a URL."""
    import re
    if not value or not re.fullmatch(prefix + r"_[0-9a-f]{32}", value):
        raise ValueError("invalid id")
    return value
