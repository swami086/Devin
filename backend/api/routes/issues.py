"""Issue management endpoints: list, get, sync from GitHub."""

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

logger = logging.getLogger(__name__)

from api.dependencies import require_auth
from config import settings
from modules.database.repositories import (
    get_issue_by_id,
    get_latest_scoping_job_per_issue,
    list_issues,
    list_scoping_jobs_by_issue,
    upsert_issue,
)
from modules.github.client import (
    fetch_issues,
    normalize_repo_input,
    parse_repo_full_name,
    create_issue_comment as gh_create_comment,
)

router = APIRouter(dependencies=[Depends(require_auth)])


def _enrich_issue_row(row: dict[str, Any]) -> dict[str, Any]:
    """Add html_url and other enriched fields for API responses."""
    out = dict(row)
    repo = out.get("github_repo")
    number = out.get("github_issue_number")
    if repo and number is not None:
        out["html_url"] = f"https://github.com/{repo}/issues/{number}"
    return out


def _github_token_from_request(request: Request) -> Optional[str]:
    """Optional GitHub token from X-GitHub-Token header (for UI override)."""
    return request.headers.get("X-GitHub-Token") or None


@router.get("/issues")
async def list_issues_endpoint(
    request: Request,
    repo: Optional[str] = Query(None, description="Repo full name (owner/repo). If provided and GitHub configured, fetch from GitHub and upsert, then return from DB."),
    state: Optional[str] = Query("open", description="State filter: open, closed (used for DB filter or GitHub fetch)"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    expand: Optional[str] = Query(None, description="Set to 'latest_scoping' to attach latest scoping job per issue."),
):
    """
    List issues. Returns from database (synced data). If repo is provided and GitHub is configured,
    fetches issues from GitHub, upserts into DB, then returns enriched data from DB.
    Repo can be 'owner/repo' or a full GitHub URL (e.g. https://github.com/owner/repo).
    Optional X-GitHub-Token header overrides server GITHUB_TOKEN for GitHub API calls.
    """
    from uuid import UUID

    repo_normalized = normalize_repo_input(repo) if repo else None
    github_token = _github_token_from_request(request)
    if repo_normalized and (settings.github_configured or github_token):
        try:
            owner, repo_name = parse_repo_full_name(repo_normalized)
            page = (offset // limit) + 1 if limit else 1
            gh_list = fetch_issues(
                owner, repo_name, state=state or "open", per_page=limit, page=page, token_override=github_token
            )
            for gh in gh_list:
                try:
                    upsert_issue(gh)
                except Exception:
                    pass
        except Exception:
            pass
    rows = list_issues(repo=repo_normalized or repo, state=state, limit=limit, offset=offset)
    enriched = [_enrich_issue_row(r) for r in rows]
    if expand == "latest_scoping" and enriched:
        issue_ids = [UUID(r["id"]) for r in enriched if r.get("id")]
        latest_map = get_latest_scoping_job_per_issue(issue_ids)
        for r in enriched:
            r["latest_scoping_job"] = latest_map.get(UUID(r["id"])) if r.get("id") else None
        # Confidence score only from completed Devin scoping (not computed from issue)
        for r in enriched:
            job = r.get("latest_scoping_job")
            if job and job.get("confidence_score") is not None:
                r["confidence_score"] = job["confidence_score"]
                r["confidence_factors"] = job.get("confidence_factors")
                r["confidence_source"] = "scoping"
            else:
                r["confidence_score"] = None
                r["confidence_factors"] = None
                r["confidence_source"] = None
    return {"issues": enriched, "count": len(enriched)}


@router.get("/issues/{issue_id}")
async def get_issue(issue_id: str):
    """Get issue by UUID (database id)."""
    from uuid import UUID
    try:
        uid = UUID(issue_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid issue id")
    row = get_issue_by_id(uid)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    return _enrich_issue_row(row)


@router.get("/issues/{issue_id}/scoping-jobs")
async def list_issue_scoping_jobs(issue_id: str):
    """List scoping jobs for an issue, newest first."""
    from uuid import UUID
    try:
        uid = UUID(issue_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid issue id")
    row = get_issue_by_id(uid)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    jobs = list_scoping_jobs_by_issue(uid, limit=20)
    return {"scoping_jobs": jobs}


@router.post("/issues/sync")
async def sync_issues(
    request: Request,
    repo: str = Query(..., description="Repository full name (owner/repo) or full GitHub URL"),
    state: str = Query("open", description="open or closed"),
):
    """
    Manually trigger GitHub sync: fetch issues from GitHub and upsert into database.
    Repo can be 'owner/repo' or a full GitHub URL (e.g. https://github.com/owner/repo).
    Optional X-GitHub-Token header overrides server GITHUB_TOKEN.
    """
    github_token = _github_token_from_request(request)
    if not settings.github_configured and not github_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub integration not configured (set GITHUB_TOKEN or provide token in UI)",
        )
    repo_normalized = normalize_repo_input(repo)
    try:
        owner, repo_name = parse_repo_full_name(repo_normalized)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    try:
        gh_issues = fetch_issues(
            owner, repo_name, state=state, per_page=100, token_override=github_token
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"GitHub API error: {e}",
        )
    synced: list[dict] = []
    for gh in gh_issues:
        try:
            row = upsert_issue(gh)
            synced.append(_enrich_issue_row(row))
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Upsert failed for issue {gh.number}: {e}",
            )
    return {"synced": len(synced), "issues": synced}


@router.post("/issues/{issue_id}/comments")
async def post_issue_comment(
    issue_id: str,
    body: dict,
):
    """
    Post a comment to a GitHub issue.
    body: { "body": "comment text" }
    Issue id is our database UUID; we use github_repo and github_issue_number from DB.
    """
    if not settings.github_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub integration not configured (GITHUB_TOKEN)",
        )
    from uuid import UUID
    try:
        uid = UUID(issue_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid issue id")
    row = get_issue_by_id(uid)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    comment_body = (body or {}).get("body") or (body or {}).get("content")
    if not comment_body:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="body.body or body.content required")
    number = row.get("github_issue_number")
    if number is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Issue missing repo-local number; trigger a sync for this repo to populate it",
        )
    try:
        owner, repo_name = parse_repo_full_name(row["github_repo"])
        result = gh_create_comment(owner, repo_name, number, comment_body)
        return result
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"GitHub API error: {e}")
