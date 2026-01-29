"""Scoping workflow endpoints."""

import logging
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from api.dependencies import require_auth
from config import settings
from modules.database.repositories import (
    create_implementation_job,
    create_scoping_job,
    get_implementation_job,
    get_implementation_job_by_scoping_job_id,
    get_issue_by_id,
    get_scoping_job,
    get_scoping_job_by_devin_session_id,
    list_confidence_rules,
    list_scoping_jobs_by_issue,
    seed_confidence_rules_if_empty,
    update_implementation_job,
    update_scoping_job,
)
from modules.devin.client import create_session, get_session
from modules.github.client import (
    fetch_pull_request,
    parse_pr_number_from_url,
    parse_repo_full_name,
)
from modules.devin.webhooks import parse_scoping_output
from modules.scoring.engine import score_issue_from_issue_row
from modules.scoring.request_more_info import (
    post_request_more_info_comment_only,
    post_request_more_info_and_set_needs_refinement,
)

router = APIRouter(dependencies=[Depends(require_auth)])
logger = logging.getLogger(__name__)


class TriggerScopingBody(BaseModel):
    issue_id: str


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


@router.post("/scoping/trigger")
async def trigger_scoping(body: TriggerScopingBody):
    """
    Create a scoping job for an issue and trigger Devin scoping session.
    Body: { "issue_id": "uuid" }.
    """
    try:
        uid = UUID(body.issue_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid issue_id")
    issue = get_issue_by_id(uid)
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    if not settings.devin_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Devin API not configured",
        )
    # Mark any existing in_progress/pending jobs for this issue as failed so user can re-trigger
    existing = list_scoping_jobs_by_issue(uid, limit=50)
    for j in existing:
        if j.get("status") in ("pending", "in_progress"):
            update_scoping_job(UUID(j["id"]), status="failed")
    job_row = create_scoping_job(uid, status="pending")
    job_id = job_row["id"]
    title = issue.get("title") or "Issue"
    body = issue.get("body") or ""
    repo = issue.get("github_repo") or ""
    issue_body_text = issue.get("body") or ""
    structured_format = (
        ' Output format (update structured output as you scope): { "summary": "1-2 sentence scope summary", '
        '"steps": ["step 1", "step 2", ...], "files_affected": ["path/to/file", ...], "risks": ["risk 1", ...], '
        '"confidence_score": 0.0 to 1.0 (your confidence in this scope; optional). }'
    )
    prompt = (
        f"Scope this GitHub issue for implementation.\n\nRepository: {repo}\n\nTitle: {title}\n\nDescription:\n{issue_body_text}"
        f"\n\n{structured_format}"
    )
    try:
        session_resp = await create_session(
            prompt,
            title=f"Scoping: {title[:80]}",
            tags=[f"issue:{str(uid)}", "scoping"],
        )
    except Exception as e:
        logger.exception("Devin create_session failed: %s", e)
        update_scoping_job(UUID(job_id), status="failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to start Devin session",
        )
    update_scoping_job(
        UUID(job_id),
        devin_session_id=session_resp.session_id,
        status="in_progress",
    )
    return {
        "id": job_id,
        "issue_id": str(uid),
        "devin_session_id": session_resp.session_id,
        "status": "in_progress",
        "url": session_resp.url,
    }


@router.post("/scoping/{job_id}/approve")
async def approve_scoping(job_id: str):
    """
    Approve scoping and trigger Devin implementation session.
    Creates implementation_job and starts Devin session with scoping context.
    """
    try:
        job_uid = UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid job_id")
    job = get_scoping_job(job_uid)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scoping job not found")
    if job.get("status") not in ("completed", "needs_refinement", "failed"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Scoping must be completed, needs_refinement, or failed with results before approval",
        )
    if job.get("status") == "failed" and not job.get("scoping_result"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Scoping produced no results; cannot start implementation",
        )
    existing_impl = get_implementation_job_by_scoping_job_id(job_uid)
    if existing_impl:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Implementation already started for this scoping job",
        )
    if not settings.devin_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Devin API not configured",
        )
    issue = get_issue_by_id(UUID(job["issue_id"])) if job.get("issue_id") else None
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    impl_row = create_implementation_job(job_uid, status="pending")
    impl_id = impl_row["id"]
    title = issue.get("title") or "Issue"
    body = issue.get("body") or ""
    scoping_result = job.get("scoping_result") or {}
    scope_summary = scoping_result.get("summary") or str(scoping_result)[:500]
    prompt = f"Implement this GitHub issue. Use the following scoping summary.\n\nTitle: {title}\n\nIssue description:\n{body}\n\nScoping summary:\n{scope_summary}"
    try:
        session_resp = await create_session(
            prompt,
            title=f"Implementation: {title[:80]}",
            tags=[f"scoping_job:{job_id}", "implementation"],
        )
    except Exception as e:
        logger.exception("Devin create_session (implementation) failed: %s", e)
        update_implementation_job(UUID(impl_id), status="failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to start Devin implementation session",
        )
    update_implementation_job(
        UUID(impl_id),
        devin_session_id=session_resp.session_id,
        status="in_progress",
    )
    return {
        "implementation_job_id": impl_id,
        "scoping_job_id": job_id,
        "devin_session_id": session_resp.session_id,
        "status": "in_progress",
        "url": session_resp.url,
    }


@router.get("/scoping/{job_id}")
async def get_scoping_job_route(job_id: str):
    """Get scoping job status and results."""
    try:
        uid = UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid job_id")
    job = get_scoping_job(uid)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scoping job not found")
    return job


@router.post("/scoping/{job_id}/reject")
async def reject_scoping(job_id: str):
    """
    Reject scoping: analyze failed rules, post structured "request more info" comment to GitHub,
    and set scoping job status to needs_refinement.
    """
    try:
        job_uid = UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid job_id")
    job = get_scoping_job(job_uid)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scoping job not found")
    if job.get("status") not in ("completed", "needs_refinement", "failed"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Can only reject a completed or failed scoping job that has results",
        )
    if job.get("status") == "failed" and not job.get("scoping_result"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Scoping produced no results; nothing to reject",
        )
    issue = get_issue_by_id(UUID(job["issue_id"])) if job.get("issue_id") else None
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")

    rule_results: list[dict] = []
    factors = job.get("confidence_factors") or {}
    raw_results = factors.get("rule_results") or []
    for r in raw_results:
        if isinstance(r, dict):
            rule_results.append(r)
        elif hasattr(r, "model_dump"):
            rule_results.append(r.model_dump())
        else:
            rule_results.append({"rule_name": getattr(r, "rule_name", ""), "passed": getattr(r, "passed", True), "message": getattr(r, "message", None)})
    if not rule_results:
        seed_confidence_rules_if_empty()
        rules = list_confidence_rules(enabled_only=True)
        if issue and rules:
            scored = score_issue_from_issue_row(
                issue,
                rules,
                scoping_result=job.get("scoping_result"),
            )
            rule_results = [r.model_dump() for r in scored.rule_results]

    comment_posted = post_request_more_info_and_set_needs_refinement(job_uid, job, issue, rule_results)
    return {"ok": True, "comment_posted": comment_posted}


@router.post("/scoping/{job_id}/poll")
async def poll_scoping_job(job_id: str):
    """
    Manually poll Devin for session status and update scoping job.
    If session is finished, store structured_output and compute confidence score.
    """
    try:
        job_uid = UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid job_id")
    job = get_scoping_job(job_uid)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scoping job not found")
    devin_session_id = job.get("devin_session_id")
    if not devin_session_id:
        return {**job, "message": "No Devin session linked yet"}
    if not settings.devin_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Devin API not configured",
        )
    try:
        session_detail = await get_session(devin_session_id)
    except Exception as e:
        logger.exception("Devin get_session failed: %s", e)
        return {**job, "error": "Failed to fetch session"}
    status_enum = session_detail.status_enum or session_detail.status
    if status_enum in ("finished", "completed", "expired", "blocked"):
        # Treat finished/completed as completed; others we mark as failed
        completed = status_enum in ("finished", "completed")
        raw_output = session_detail.structured_output
        parsed = parse_scoping_output(raw_output)
        scoping_result = parsed.model_dump(exclude_none=True)
        if parsed.raw:
            scoping_result["raw"] = parsed.raw
        # Load issue and rules, compute confidence
        from modules.database.repositories import list_confidence_rules, seed_confidence_rules_if_empty

        seed_confidence_rules_if_empty()
        rules = list_confidence_rules(enabled_only=True)
        issue = get_issue_by_id(UUID(job["issue_id"])) if job.get("issue_id") else None
        confidence_score: Optional[float] = None
        confidence_factors: Optional[dict[str, Any]] = None
        if issue and rules:
            factors = score_issue_from_issue_row(issue, rules, scoping_result=scoping_result)
            confidence_score = factors.confidence_score
            confidence_factors = factors.factors
            rule_results = [r.model_dump() for r in factors.rule_results]
            if completed and factors.confidence_score < settings.confidence_threshold:
                update_scoping_job(
                    job_uid,
                    status="needs_refinement",
                    scoping_result=scoping_result,
                    confidence_score=confidence_score,
                    confidence_factors=confidence_factors,
                    completed_at=_now_utc(),
                )
                if settings.github_configured:
                    post_request_more_info_comment_only(issue, rule_results)
            else:
                update_scoping_job(
                    job_uid,
                    status="completed" if completed else "failed",
                    scoping_result=scoping_result,
                    confidence_score=confidence_score,
                    confidence_factors=confidence_factors,
                    completed_at=_now_utc(),
                )
        else:
            # No rules or issue: use Devin's confidence from structured_output or default so UI shows a score
            if parsed.confidence_score is not None:
                confidence_score = parsed.confidence_score
                confidence_factors = parsed.confidence_factors
            else:
                confidence_score = 0.5
                confidence_factors = {"rule_results": [], "clarity_score": 0.5, "risk_score": 0.5}
            update_scoping_job(
                job_uid,
                status="completed" if completed else "failed",
                scoping_result=scoping_result,
                confidence_score=confidence_score,
                confidence_factors=confidence_factors,
                completed_at=_now_utc(),
            )
        job = get_scoping_job(job_uid) or job
    return job


@router.get("/scoping/{job_id}/implementation")
async def get_implementation_by_scoping_job(job_id: str):
    """Get implementation job for a scoping job (if any)."""
    try:
        scoping_uid = UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid job_id")
    job = get_scoping_job(scoping_uid)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scoping job not found")
    impl = get_implementation_job_by_scoping_job_id(scoping_uid)
    if not impl:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No implementation job for this scoping job")
    return impl


@router.get("/implementation/{job_id}")
async def get_implementation_job_route(job_id: str):
    """Get implementation job status and results."""
    try:
        uid = UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid job_id")
    job = get_implementation_job(uid)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Implementation job not found")
    return job


@router.post("/implementation/{job_id}/poll")
async def poll_implementation_job(job_id: str):
    """
    Manually poll Devin for session status and update implementation job.
    If session is finished, set status completed/failed and store PR URL/number if present.
    """
    try:
        job_uid = UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid job_id")
    job = get_implementation_job(job_uid)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Implementation job not found")
    devin_session_id = job.get("devin_session_id")
    if not devin_session_id:
        return {**job, "message": "No Devin session linked yet"}
    if not settings.devin_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Devin API not configured",
        )
    try:
        session_detail = await get_session(devin_session_id)
    except Exception as e:
        logger.exception("Devin get_session failed: %s", e)
        return {**job, "error": "Failed to fetch session"}
    status_enum = (session_detail.status_enum or session_detail.status or "").strip().lower()
    # Treat various Devin terminal statuses: finished/completed/complete/done = success; expired/blocked/failed/error = failed
    terminal_completed = status_enum in ("finished", "completed", "complete", "done")
    terminal_failed = status_enum in ("expired", "blocked", "failed", "error", "cancelled")
    if terminal_completed or terminal_failed:
        completed = terminal_completed
        pr_url = session_detail.pull_request.url if session_detail.pull_request else None
        pr_number = parse_pr_number_from_url(pr_url) if pr_url else None
        pr_metadata = None
        if settings.github_configured and (pr_number or pr_url):
            scoping_job = get_scoping_job(UUID(job["scoping_job_id"])) if job.get("scoping_job_id") else None
            issue = get_issue_by_id(UUID(scoping_job["issue_id"])) if scoping_job and scoping_job.get("issue_id") else None
            repo_full = issue.get("github_repo") if issue else None
            if repo_full:
                try:
                    owner, repo = parse_repo_full_name(repo_full)
                    num = pr_number or parse_pr_number_from_url(pr_url)
                    if num:
                        pr_details = fetch_pull_request(owner, repo, num)
                        if pr_details:
                            pr_url = pr_details.get("pr_url") or pr_url
                            pr_number = pr_details.get("pr_number") or pr_number
                            pr_metadata = {
                                "title": pr_details.get("title"),
                                "state": pr_details.get("state"),
                                "head_ref": pr_details.get("head_ref"),
                            }
                except Exception as e:
                    logger.warning("Failed to fetch PR details from GitHub: %s", e)
        update_implementation_job(
            job_uid,
            status="completed" if completed else "failed",
            completed_at=_now_utc(),
            pr_url=pr_url,
            pr_number=pr_number,
            pr_metadata=pr_metadata,
        )
        job = get_implementation_job(job_uid) or job
    return job
