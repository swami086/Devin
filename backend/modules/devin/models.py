"""Devin API and webhook data models."""

from typing import Any, Optional

from pydantic import BaseModel, Field


# --- Session API ---

class CreateSessionRequest(BaseModel):
    """Request body for POST /v1/sessions."""

    prompt: str
    title: Optional[str] = None
    tags: Optional[list[str]] = None
    snapshot_id: Optional[str] = None
    idempotent: bool = False
    knowledge_ids: Optional[list[str]] = None
    max_acu_limit: Optional[int] = None
    playbook_id: Optional[str] = None
    secret_ids: Optional[list[str]] = None
    unlisted: bool = False


class CreateSessionResponse(BaseModel):
    """Response from POST /v1/sessions."""

    session_id: str
    url: str
    is_new_session: Optional[bool] = None


class PullRequestInfo(BaseModel):
    """Pull request info in session details."""

    url: Optional[str] = None


class SessionDetailResponse(BaseModel):
    """Response from GET /v1/sessions/{session_id}."""

    session_id: str
    status: str
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    status_enum: Optional[str] = None  # working, blocked, expired, finished, ...
    title: Optional[str] = None
    playbook_id: Optional[str] = None
    snapshot_id: Optional[str] = None
    tags: Optional[list[str]] = None
    pull_request: Optional[PullRequestInfo] = None
    structured_output: Optional[Any] = None
    messages: Optional[list[Any]] = None


# --- Scoping output (parsed from Devin structured_output or messages) ---

class ParsedScopingOutput(BaseModel):
    """Structured scoping result parsed from Devin output."""

    summary: Optional[str] = None
    steps: Optional[list[str]] = None
    files_affected: Optional[list[str]] = None
    risks: Optional[list[str]] = None
    confidence_score: Optional[float] = None  # from Devin if provided
    confidence_factors: Optional[dict[str, Any]] = None  # from Devin if provided
    raw: Optional[dict[str, Any]] = None


# --- Webhook payloads ---

class DevinWebhookPayload(BaseModel):
    """Generic Devin webhook payload (event_type + data)."""

    event_type: Optional[str] = Field(None, alias="event_type")
    event: Optional[str] = None  # some APIs use "event"
    session_id: Optional[str] = None
    status: Optional[str] = None
    structured_output: Optional[Any] = None
    pull_request: Optional[dict[str, Any]] = None
    data: Optional[dict[str, Any]] = None

    class Config:
        populate_by_name = True
