"""Webhook receivers: GitHub and Devin."""

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Request, Response, status

from config import settings
from modules.database.repositories import (
    get_issue_by_id,
    get_implementation_job_by_devin_session_id,
    get_scoping_job,
    get_scoping_job_by_devin_session_id,
    insert_webhook_event,
    list_confidence_rules,
    seed_confidence_rules_if_empty,
    update_implementation_job,
    update_scoping_job,
    update_webhook_event_processed,
    upsert_issue,
)
from modules.devin.webhooks import (
    parse_scoping_output,
    parse_webhook_payload,
    verify_devin_signature,
)
from modules.github.client import (
    fetch_pull_request,
    parse_pr_number_from_url,
    parse_repo_full_name,
)
from modules.github.webhooks import (
    verify_signature,
    parse_issue_event,
    parse_pull_request_event,
    fetch_issue_from_github,
)
from modules.scoring.engine import score_issue_from_issue_row
from modules.scoring.request_more_info import post_request_more_info_comment_only

router = APIRouter()
logger = logging.getLogger(__name__)


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


@router.post("/webhooks/github")
async def github_webhook(request: Request):
    """
    Receive GitHub events. Validates X-Hub-Signature-256, logs to webhook_events,
    and for issues events fetches full issue from GitHub and upserts into issues table.
    """
    body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256")
    if not verify_signature(body, signature):
        return Response(status_code=status.HTTP_401_UNAUTHORIZED, content="Invalid signature")

    event_type = request.headers.get("X-GitHub-Event", "unknown")
    try:
        import json
        payload = json.loads(body.decode("utf-8"))
    except Exception:
        payload = {}

    # Log to webhook_events for audit (before processing)
    try:
        if settings.database_configured:
            row = insert_webhook_event(
                source="github",
                event_type=event_type,
                payload=payload,
                processed=False,
            )
            event_id = row.get("id")
        else:
            event_id = None
    except Exception as e:
        logger.exception("Failed to insert webhook_events: %s", e)
        return Response(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content="Failed to log event")

    # Process issues and pull_request events: fetch from GitHub and upsert
    if event_type == "issues":
        parsed = parse_issue_event(payload)
        if parsed:
            repo_full, issue_number = parsed
            try:
                if settings.github_configured:
                    gh = fetch_issue_from_github(repo_full, issue_number)
                    upsert_issue(gh)
            except Exception as e:
                logger.exception("Failed to sync issue from webhook: %s", e)
    elif event_type == "pull_request":
        parsed = parse_pull_request_event(payload)
        if parsed:
            repo_full, issue_number = parsed
            try:
                if settings.github_configured:
                    gh = fetch_issue_from_github(repo_full, issue_number)
                    upsert_issue(gh)
            except Exception as e:
                logger.exception("Failed to sync pull_request from webhook: %s", e)
    if event_id and settings.database_configured:
        try:
            from uuid import UUID
            update_webhook_event_processed(UUID(str(event_id)))
        except Exception as e:
            logger.warning("Failed to mark webhook_events processed: %s", e)

    return {"ok": True}


@router.post("/webhooks/devin")
async def devin_webhook(request: Request):
    """
    Receive Devin webhooks. Validates signature with DEVIN_WEBHOOK_SECRET.
    On session completion: update scoping_job with results and confidence score.
    """
    body = await request.body()
    signature = request.headers.get("X-Devin-Signature-256") or request.headers.get("X-Devin-Signature")
    if not verify_devin_signature(body, signature):
        return Response(status_code=status.HTTP_401_UNAUTHORIZED, content="Invalid signature")

    event_type, payload = parse_webhook_payload(body)
    try:
        if settings.database_configured:
            row = insert_webhook_event(
                source="devin",
                event_type=event_type,
                payload=payload,
                processed=False,
            )
            event_id = row.get("id")
        else:
            event_id = None
    except Exception as e:
        logger.exception("Failed to insert webhook_events (devin): %s", e)
        return Response(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content="Failed to log event")

    session_id = payload.get("session_id")
    if session_id and event_type in ("session.completed", "session.finished", "session.update"):
        status_enum = payload.get("status_enum") or payload.get("status")
        structured_output = payload.get("structured_output")
        if status_enum in ("finished", "completed") and settings.database_configured:
            job = get_scoping_job_by_devin_session_id(session_id)
            if job:
                parsed = parse_scoping_output(structured_output)
                scoping_result = parsed.model_dump(exclude_none=True)
                if parsed.raw:
                    scoping_result["raw"] = parsed.raw
                seed_confidence_rules_if_empty()
                rules = list_confidence_rules(enabled_only=True)
                issue = get_issue_by_id(UUID(job["issue_id"])) if job.get("issue_id") else None
                if issue and rules:
                    factors = score_issue_from_issue_row(issue, rules, scoping_result=scoping_result)
                    if factors.confidence_score < settings.confidence_threshold:
                        update_scoping_job(
                            UUID(job["id"]),
                            status="needs_refinement",
                            scoping_result=scoping_result,
                            confidence_score=factors.confidence_score,
                            confidence_factors=factors.factors,
                            completed_at=_now_utc(),
                        )
                        if settings.github_configured:
                            post_request_more_info_comment_only(
                                issue,
                                [r.model_dump() for r in factors.rule_results],
                            )
                    else:
                        update_scoping_job(
                            UUID(job["id"]),
                            status="completed",
                            scoping_result=scoping_result,
                            confidence_score=factors.confidence_score,
                            confidence_factors=factors.factors,
                            completed_at=_now_utc(),
                        )
                else:
                    # No rules or issue: use Devin's confidence from structured_output or default
                    cs = parsed.confidence_score
                    cf = parsed.confidence_factors
                    if cs is None:
                        cs = 0.5
                        cf = {"rule_results": [], "clarity_score": 0.5, "risk_score": 0.5} if cf is None else cf
                    update_scoping_job(
                        UUID(job["id"]),
                        status="completed",
                        scoping_result=scoping_result,
                        confidence_score=cs,
                        confidence_factors=cf,
                        completed_at=_now_utc(),
                    )
        elif status_enum in ("expired", "blocked") and settings.database_configured:
            job = get_scoping_job_by_devin_session_id(session_id)
            if job:
                parsed = parse_scoping_output(structured_output)
                scoping_result = parsed.model_dump(exclude_none=True)
                if parsed.raw:
                    scoping_result["raw"] = parsed.raw
                seed_confidence_rules_if_empty()
                rules = list_confidence_rules(enabled_only=True)
                issue = get_issue_by_id(UUID(job["issue_id"])) if job.get("issue_id") else None
                if issue and rules:
                    factors = score_issue_from_issue_row(issue, rules, scoping_result=scoping_result)
                    update_scoping_job(
                        UUID(job["id"]),
                        status="failed",
                        scoping_result=scoping_result,
                        confidence_score=factors.confidence_score,
                        confidence_factors=factors.factors,
                        completed_at=_now_utc(),
                    )
                else:
                    cs = parsed.confidence_score
                    cf = parsed.confidence_factors
                    if cs is None:
                        cs = 0.5
                        cf = {"rule_results": [], "clarity_score": 0.5, "risk_score": 0.5} if cf is None else cf
                    update_scoping_job(
                        UUID(job["id"]),
                        status="failed",
                        scoping_result=scoping_result,
                        confidence_score=cs,
                        confidence_factors=cf,
                        completed_at=_now_utc(),
                    )
        # Implementation job: only update when session reached a terminal status (completed or failed)
        status_normalized = (status_enum or "").strip().lower() if isinstance(status_enum, str) else ""
        impl_completed = status_normalized in ("finished", "completed", "complete", "done")
        impl_failed = status_normalized in ("expired", "blocked", "failed", "error", "cancelled")
        if session_id and settings.database_configured and (impl_completed or impl_failed):
            impl_job = get_implementation_job_by_devin_session_id(session_id)
            if impl_job:
                pr_info = payload.get("pull_request") or {}
                pr_url = pr_info.get("url") if isinstance(pr_info, dict) else None
                pr_number = pr_info.get("number") if isinstance(pr_info, dict) else None
                if pr_number is not None and not isinstance(pr_number, int):
                    try:
                        pr_number = int(pr_number)
                    except (TypeError, ValueError):
                        pr_number = None
                if pr_number is None and pr_url:
                    pr_number = parse_pr_number_from_url(pr_url)
                pr_metadata = None
                if settings.github_configured and (pr_number or pr_url):
                    scoping_job = get_scoping_job(UUID(impl_job["scoping_job_id"])) if impl_job.get("scoping_job_id") else None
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
                    UUID(impl_job["id"]),
                    status="completed" if impl_completed else "failed",
                    completed_at=_now_utc(),
                    pr_url=pr_url,
                    pr_number=pr_number,
                    pr_metadata=pr_metadata,
                )
    if event_id and settings.database_configured:
        try:
            update_webhook_event_processed(UUID(str(event_id)))
        except Exception as e:
            logger.warning("Failed to mark webhook_events processed: %s", e)

    return {"ok": True}
