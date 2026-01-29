"""Database/SQL models - Pydantic models for DB entities."""

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class Issue(BaseModel):
    id: UUID
    github_issue_id: int  # GitHub global id; DB column is bigint (can exceed 2^31)
    github_repo: str
    title: str
    body: Optional[str] = None
    state: str
    labels: Optional[dict[str, Any]] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    synced_at: datetime


class ScopingJob(BaseModel):
    id: UUID
    issue_id: UUID
    devin_session_id: Optional[str] = None
    status: str
    scoping_result: Optional[dict[str, Any]] = None
    confidence_score: Optional[float] = None
    confidence_factors: Optional[dict[str, Any]] = None
    created_at: datetime
    completed_at: Optional[datetime] = None


class ImplementationJob(BaseModel):
    id: UUID
    scoping_job_id: UUID
    devin_session_id: Optional[str] = None
    status: str
    pr_url: Optional[str] = None
    pr_number: Optional[int] = None
    created_at: datetime
    completed_at: Optional[datetime] = None


class ConfidenceRule(BaseModel):
    id: UUID
    rule_name: str
    rule_type: str
    weight: float
    enabled: bool = True
    config: Optional[dict[str, Any]] = None
    created_at: datetime


class WebhookEvent(BaseModel):
    id: UUID
    source: str
    event_type: str
    payload: dict[str, Any]
    processed: bool = False
    created_at: datetime
