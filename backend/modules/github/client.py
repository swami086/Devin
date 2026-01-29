"""GitHub API wrapper with auth, retry, and rate limit handling."""

import re
import logging
import time
from typing import Any, Optional

import httpx

from config import settings
from modules.github.models import GitHubIssue

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"
DEFAULT_HEADERS = {
    "Accept": "application/vnd.github.v3+json",
    "X-GitHub-Api-Version": "2022-11-28",
}
MAX_RETRIES = 3
INITIAL_BACKOFF = 1.0  # seconds


def _auth_headers(token_override: Optional[str] = None) -> dict[str, str]:
    h = dict(DEFAULT_HEADERS)
    token = (token_override or "").strip() or settings.github_token
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _parse_issue(raw: dict[str, Any]) -> GitHubIssue:
    """Build GitHubIssue from API response; handle nested labels."""
    labels = raw.get("labels") or []
    label_objs = []
    for L in labels:
        if isinstance(L, dict):
            label_objs.append(L)
        else:
            label_objs.append({"name": str(L)})
    raw = {**raw, "labels": label_objs}
    return GitHubIssue.model_validate(raw)


def _handle_rate_limit(response: httpx.Response) -> None:
    """Optionally sleep if we hit rate limit (420 or 403 with X-RateLimit-Remaining: 0)."""
    remaining = response.headers.get("X-RateLimit-Remaining")
    if remaining is not None and int(remaining) == 0:
        reset = response.headers.get("X-RateLimit-Reset")
        if reset:
            wait = max(0, int(reset) - time.time())
            if wait > 0:
                logger.warning("GitHub rate limit hit; sleeping %s seconds", wait)
                time.sleep(min(wait, 60))


def _request_with_retry(
    method: str,
    url: str,
    *,
    json: Optional[dict] = None,
    params: Optional[dict] = None,
    token_override: Optional[str] = None,
) -> httpx.Response:
    """Execute request with exponential backoff (3 attempts)."""
    last_error: Optional[Exception] = None
    backoff = INITIAL_BACKOFF
    for attempt in range(MAX_RETRIES):
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.request(
                    method,
                    url,
                    headers=_auth_headers(token_override=token_override),
                    json=json,
                    params=params,
                )
            _handle_rate_limit(resp)
            if resp.status_code == 403 and "rate limit" in (resp.text or "").lower():
                if attempt < MAX_RETRIES - 1:
                    time.sleep(backoff)
                    backoff *= 2
                    continue
            resp.raise_for_status()
            return resp
        except httpx.HTTPStatusError as e:
            last_error = e
            if e.response.status_code in (502, 503, 504) and attempt < MAX_RETRIES - 1:
                time.sleep(backoff)
                backoff *= 2
                continue
            raise
        except Exception as e:
            last_error = e
            if attempt < MAX_RETRIES - 1:
                time.sleep(backoff)
                backoff *= 2
                continue
            raise
    if last_error:
        raise last_error
    raise RuntimeError("Retry loop ended without response")


def fetch_issues(
    owner: str,
    repo: str,
    state: str = "open",
    per_page: int = 30,
    page: int = 1,
    token_override: Optional[str] = None,
) -> list[GitHubIssue]:
    """
    Fetch issues for a repository.
    GET /repos/{owner}/{repo}/issues (includes PRs by default; we filter by pull_request absent).
    """
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/issues"
    params: dict[str, Any] = {
        "state": state,
        "per_page": min(100, per_page),
        "page": page,
    }
    resp = _request_with_retry("GET", url, params=params, token_override=token_override)
    data = resp.json()
    issues: list[GitHubIssue] = []
    repo_full = f"{owner}/{repo}"
    for item in data or []:
        if item.get("pull_request") is not None:
            continue
        item["repository_url"] = item.get("repository_url") or f"https://api.github.com/repos/{repo_full}"
        issues.append(_parse_issue(item))
    return issues


def fetch_issue_by_number(
    owner: str, repo: str, number: int, token_override: Optional[str] = None
) -> GitHubIssue:
    """GET /repos/{owner}/{repo}/issues/{number}."""
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/issues/{number}"
    resp = _request_with_retry("GET", url, token_override=token_override)
    data = resp.json()
    data["repository_url"] = data.get("repository_url") or f"https://api.github.com/repos/{owner}/{repo}"
    return _parse_issue(data)


def create_issue_comment(
    owner: str, repo: str, number: int, body: str, token_override: Optional[str] = None
) -> dict[str, Any]:
    """POST /repos/{owner}/{repo}/issues/{number}/comments."""
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/issues/{number}/comments"
    resp = _request_with_retry("POST", url, json={"body": body}, token_override=token_override)
    return resp.json()


def normalize_repo_input(repo_input: str) -> str:
    """
    Accept 'owner/repo' or full GitHub URL and return 'owner/repo'.
    e.g. https://github.com/owner/repo -> owner/repo
         https://github.com/owner/repo/issues -> owner/repo
    """
    s = repo_input.strip()
    if not s:
        return s
    # Full URL: https://github.com/owner/repo or .../owner/repo/issues or .../owner/repo/
    m = re.match(r"https?://(?:www\.)?github\.com/([^/]+)/([^/]+?)(?:/issues)?/?$", s, re.IGNORECASE)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    return s


def parse_repo_full_name(repo_full: str) -> tuple[str, str]:
    """Return (owner, repo) from 'owner/repo'. Accepts full GitHub URL via normalize_repo_input."""
    normalized = normalize_repo_input(repo_full)
    parts = normalized.split("/", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ValueError(f"Invalid repo format: {repo_full}")
    return parts[0], parts[1]


def fetch_pull_request(owner: str, repo: str, pull_number: int) -> Optional[dict[str, Any]]:
    """
    GET /repos/{owner}/{repo}/pulls/{pull_number}.
    Returns a dict with pr_url (html_url), pr_number, title, state, head_ref (head branch name),
    or None on error/404.
    """
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/pulls/{pull_number}"
    try:
        resp = _request_with_retry("GET", url)
        data = resp.json()
        head = data.get("head") or {}
        head_ref = head.get("ref") if isinstance(head, dict) else None
        return {
            "pr_url": data.get("html_url"),
            "pr_number": data.get("number"),
            "title": data.get("title"),
            "state": data.get("state"),
            "head_ref": head_ref,
        }
    except Exception as e:
        logger.warning("Failed to fetch PR %s/%s #%s: %s", owner, repo, pull_number, e)
        return None


def parse_pr_number_from_url(pr_url: Optional[str]) -> Optional[int]:
    """
    Extract PR number from GitHub PR URL.
    Supports https://github.com/owner/repo/pull/123 and .../pulls/123.
    """
    if not pr_url or not isinstance(pr_url, str):
        return None
    match = re.search(r"/pull[s]?/(\d+)(?:[/?#]|$)", pr_url.strip())
    if match:
        try:
            return int(match.group(1))
        except (ValueError, TypeError):
            pass
    return None
