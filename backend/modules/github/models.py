"""GitHub API data models."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class GitHubLabel(BaseModel):
    id: Optional[int] = None
    name: str
    color: Optional[str] = None
    description: Optional[str] = None


class GitHubUser(BaseModel):
    login: str
    id: Optional[int] = None
    avatar_url: Optional[str] = None


class GitHubIssue(BaseModel):
    """GitHub API issue response (subset we use)."""

    id: int
    number: int
    title: str
    body: Optional[str] = None
    state: str  # open, closed
    labels: list[Any] = Field(default_factory=list)  # list of label objects or names
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    html_url: Optional[str] = None
    repository_url: Optional[str] = None
    user: Optional[GitHubUser] = None

    def repo_full_name(self) -> str:
        """Extract owner/repo from repository_url or default."""
        if self.repository_url:
            # e.g. https://api.github.com/repos/owner/repo
            parts = self.repository_url.rstrip("/").split("/")
            if len(parts) >= 2:
                return f"{parts[-2]}/{parts[-1]}"
        return "unknown/unknown"

    def labels_as_dict_list(self) -> list[dict[str, Any]]:
        """Normalize labels to list of dicts for JSONB."""
        out: list[dict[str, Any]] = []
        for L in self.labels or []:
            if isinstance(L, dict):
                out.append(L)
            elif hasattr(L, "model_dump"):
                out.append(getattr(L, "model_dump")())
            else:
                out.append({"name": str(L)})
        return out


class GitHubComment(BaseModel):
    """Request body for creating an issue comment."""

    body: str
