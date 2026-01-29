"""GitHub webhook handlers: signature validation and event processing."""

import hashlib
import hmac
import logging
from typing import Any, Optional

from config import settings
from modules.github.client import fetch_issue_by_number, parse_repo_full_name
from modules.github.models import GitHubIssue

logger = logging.getLogger(__name__)


def verify_signature(payload_body: bytes, signature_header: Optional[str]) -> bool:
    """
    Verify GitHub webhook signature (X-Hub-Signature-256).
    Signature is HMAC-SHA256 of body using GITHUB_WEBHOOK_SECRET, prefixed with 'sha256='.
    """
    if not settings.github_webhook_secret:
        logger.warning("GITHUB_WEBHOOK_SECRET not set; skipping signature verification")
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = signature_header
    digest = hmac.new(
        settings.github_webhook_secret.encode("utf-8"),
        payload_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(f"sha256={digest}", expected)


def parse_issue_event(payload: dict[str, Any]) -> Optional[tuple[str, int]]:
    """
    From GitHub 'issues' event payload, return (repo_full_name, issue_number).
    Returns None for unsupported actions. (PRs are handled by parse_pull_request_event.)
    """
    action = payload.get("action")
    if action not in ("opened", "edited", "closed", "reopened"):
        return None
    issue = payload.get("issue")
    if not issue:
        return None
    if payload.get("pull_request") is not None:
        return None
    repo = payload.get("repository") or {}
    full_name = repo.get("full_name") or ""
    number = issue.get("number")
    if not full_name or number is None:
        return None
    return full_name, number


def parse_pull_request_event(payload: dict[str, Any]) -> Optional[tuple[str, int]]:
    """
    From GitHub 'pull_request' event payload, return (repo_full_name, issue_number).
    PRs are issues in GitHub; we sync them into the same issues table.
    """
    action = payload.get("action")
    if action not in ("opened", "edited", "closed", "reopened", "synchronize"):
        return None
    pr = payload.get("pull_request")
    if not pr:
        return None
    repo = payload.get("repository") or {}
    full_name = repo.get("full_name") or ""
    number = pr.get("number")
    if not full_name or number is None:
        return None
    return full_name, number


def parse_repository_from_payload(payload: dict[str, Any]) -> Optional[str]:
    """Extract repository full_name from webhook payload."""
    repo = payload.get("repository") or {}
    return repo.get("full_name")


def fetch_issue_from_github(repo_full: str, issue_number: int) -> GitHubIssue:
    """Fetch full issue data from GitHub API (for upsert after webhook)."""
    owner, repo = parse_repo_full_name(repo_full)
    return fetch_issue_by_number(owner, repo, issue_number)
