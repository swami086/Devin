"""Devin API client wrapper with authentication.

Supports both v1 (apk_ / apk_user_ keys) and v3 (cog_ Service User keys).
v3 keys require DEVIN_ORG_ID. See https://docs.devin.ai/api-reference/authentication
"""

import logging
from typing import Any, Optional

import httpx

from config import settings
from modules.devin.models import (
    CreateSessionResponse,
    SessionDetailResponse,
)

logger = logging.getLogger(__name__)

DEVIN_V1_BASE = "https://api.devin.ai/v1"
DEVIN_V3_BASE = "https://api.devin.ai/v3beta1"


def _headers() -> dict[str, str]:
    """Authorization and content-type headers."""
    return {
        "Authorization": f"Bearer {settings.devin_api_key}",
        "Content-Type": "application/json",
    }


# Cache for v3 org_id fetched from Self (avoids requiring DEVIN_ORG_ID when using cog_ key).
_v3_org_id_cache: Optional[str] = None


async def _v3_org_id() -> str:
    """Org ID for v3 API: from DEVIN_ORG_ID, v3 Self, or v3 List Organizations."""
    global _v3_org_id_cache
    org_id = (settings.devin_org_id or "").strip()
    if org_id:
        return org_id
    if _v3_org_id_cache:
        return _v3_org_id_cache

    async with httpx.AsyncClient(timeout=15.0) as client:
        # 1) Try v3 Self (returns org_id for the service user's org).
        try:
            r = await client.get(
                f"{DEVIN_V3_BASE}/enterprise/self",
                headers=_headers(),
            )
            r.raise_for_status()
            data = r.json()
            _v3_org_id_cache = (data.get("org_id") or "").strip()
            if _v3_org_id_cache:
                return _v3_org_id_cache
        except httpx.HTTPStatusError as e:
            if e.response.status_code != 403:
                raise
            logger.debug("v3 Self returned 403, trying list organizations.")

        # 2) Fallback: list organizations and use the first (requires ManageOrganizations or similar).
        try:
            r = await client.get(
                f"{DEVIN_V3_BASE}/enterprise/organizations",
                headers=_headers(),
                params={"first": 1},
            )
            r.raise_for_status()
            data = r.json()
            items = data.get("items") or []
            if items and isinstance(items[0], dict):
                _v3_org_id_cache = (items[0].get("org_id") or "").strip()
                if _v3_org_id_cache:
                    return _v3_org_id_cache
        except httpx.HTTPStatusError as e:
            if e.response.status_code != 403:
                raise
            logger.debug("v3 List organizations returned 403.")

    raise RuntimeError(
        "When using a v3 Service User key (cog_), set DEVIN_ORG_ID in .env. "
        "Get it from app.devin.ai → switch to your org → URL or Settings → API/Developer."
    )


async def create_session(
    prompt: str,
    *,
    title: Optional[str] = None,
    tags: Optional[list[str]] = None,
    snapshot_id: Optional[str] = None,
) -> CreateSessionResponse:
    """
    Create a new Devin session (scoping or implementation).
    Uses v1 API for apk_/apk_user_ keys, v3 API for cog_ (Service User) keys.
    """
    if not settings.devin_configured:
        raise RuntimeError("Devin API key not configured")

    payload: dict[str, Any] = {"prompt": prompt}
    if title is not None:
        payload["title"] = title
    if tags is not None:
        payload["tags"] = tags
    if snapshot_id is not None:
        payload["snapshot_id"] = snapshot_id

    if settings.devin_use_v3():
        org_id = await _v3_org_id()
        url = f"{DEVIN_V3_BASE}/organizations/{org_id}/sessions"
    else:
        url = f"{DEVIN_V1_BASE}/sessions"

    async with httpx.AsyncClient(timeout=60.0) as client:
        r = await client.post(url, headers=_headers(), json=payload)
    r.raise_for_status()
    data = r.json()
    return CreateSessionResponse(
        session_id=data.get("session_id", ""),
        url=data.get("url", ""),
        is_new_session=data.get("is_new_session"),
    )


async def get_session(session_id: str) -> SessionDetailResponse:
    """
    Retrieve session details (for polling status and structured_output).
    Uses v1 or v3 endpoint depending on API key type.
    """
    if not settings.devin_configured:
        raise RuntimeError("Devin API key not configured")

    if settings.devin_use_v3():
        org_id = await _v3_org_id()
        url = f"{DEVIN_V3_BASE}/organizations/{org_id}/sessions/{session_id}"
    else:
        url = f"{DEVIN_V1_BASE}/sessions/{session_id}"

    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(url, headers=_headers())
    r.raise_for_status()
    data = r.json()
    # v3 returns pull_requests (array); v1 returns pull_request (object)
    pr = data.get("pull_request")
    if pr is None and isinstance(data.get("pull_requests"), list) and data["pull_requests"]:
        pr = data["pull_requests"][0]
    return SessionDetailResponse(
        session_id=data.get("session_id", session_id),
        status=data.get("status", ""),
        created_at=data.get("created_at"),
        updated_at=data.get("updated_at"),
        status_enum=data.get("status_enum"),
        title=data.get("title"),
        playbook_id=data.get("playbook_id"),
        snapshot_id=data.get("snapshot_id"),
        tags=data.get("tags"),
        pull_request={"url": pr.get("url")} if isinstance(pr, dict) and pr else None,
        structured_output=data.get("structured_output"),
        messages=data.get("messages"),
    )
