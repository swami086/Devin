"""Data access layer: issues upsert, webhook_events insert, list issues."""

from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID

from modules.database.client import get_supabase
from modules.github.models import GitHubIssue


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def upsert_issue(gh: GitHubIssue) -> dict[str, Any]:
    """
    Idempotent upsert into issues table by github_issue_id + github_repo.
    Returns the row (with id) as dict.
    """
    client = get_supabase()
    if not client:
        raise RuntimeError("Database not configured")
    repo = gh.repo_full_name()
    synced_at = _now_utc()
    row = {
        "github_issue_id": gh.id,
        "github_repo": repo,
        "github_issue_number": gh.number,
        "title": gh.title,
        "body": gh.body,
        "state": gh.state,
        "labels": gh.labels_as_dict_list() if gh.labels else None,
        "updated_at": synced_at,
        "synced_at": synced_at,
    }
    # Supabase upsert: use on_conflict on (github_issue_id, github_repo) - but Supabase
    # doesn't support composite unique. Our schema has github_issue_id UNIQUE, so we need
    # to handle: one github_issue_id can only exist once globally. So we upsert by github_issue_id.
    # Check: schema says "github_issue_id": "integer UNIQUE NOT NULL" - so one id per table.
    # Different repos can have same issue number but different github_issue_id (GitHub's global id).
    # So upsert on github_issue_id is correct.
    r = client.table("issues").upsert(
        row,
        on_conflict="github_issue_id",
        returning="representation",
    ).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    # Insert if upsert didn't return (older client)
    r = client.table("issues").insert(row).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    raise RuntimeError("Upsert issue failed")


def get_issue_by_id(issue_id: UUID) -> Optional[dict[str, Any]]:
    """Get issue by primary key id."""
    client = get_supabase()
    if not client:
        return None
    r = client.table("issues").select("*").eq("id", str(issue_id)).limit(1).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    return None


def get_issue_by_github_id(github_issue_id: int) -> Optional[dict[str, Any]]:
    """Get issue by github_issue_id."""
    client = get_supabase()
    if not client:
        return None
    r = client.table("issues").select("*").eq("github_issue_id", github_issue_id).limit(1).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    return None


def list_issues(
    repo: Optional[str] = None,
    state: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """List issues with optional repo and state filters."""
    client = get_supabase()
    if not client:
        return []
    q = client.table("issues").select("*").order("updated_at", desc=True).range(offset, offset + limit - 1)
    if repo:
        q = q.eq("github_repo", repo)
    if state:
        q = q.eq("state", state)
    r = q.execute()
    return [dict(row) for row in (r.data or [])]


def insert_webhook_event(source: str, event_type: str, payload: dict[str, Any], processed: bool = False) -> dict[str, Any]:
    """Insert into webhook_events for audit."""
    client = get_supabase()
    if not client:
        raise RuntimeError("Database not configured")
    row = {
        "source": source,
        "event_type": event_type,
        "payload": payload,
        "processed": processed,
    }
    r = client.table("webhook_events").insert(row).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    raise RuntimeError("Insert webhook_event failed")


def update_webhook_event_processed(event_id: UUID) -> None:
    """Mark webhook_events row as processed."""
    client = get_supabase()
    if not client:
        return
    client.table("webhook_events").update({"processed": True}).eq("id", str(event_id)).execute()


# --- Scoping jobs ---


def create_scoping_job(issue_id: UUID, status: str = "pending") -> dict[str, Any]:
    """Create a scoping job for an issue. Returns row with id."""
    client = get_supabase()
    if not client:
        raise RuntimeError("Database not configured")
    row = {
        "issue_id": str(issue_id),
        "status": status,
    }
    r = client.table("scoping_jobs").insert(row).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    raise RuntimeError("Insert scoping_job failed")


def get_scoping_job(job_id: UUID) -> Optional[dict[str, Any]]:
    """Get scoping job by id."""
    client = get_supabase()
    if not client:
        return None
    r = client.table("scoping_jobs").select("*").eq("id", str(job_id)).limit(1).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    return None


def get_scoping_job_by_devin_session_id(devin_session_id: str) -> Optional[dict[str, Any]]:
    """Get scoping job by devin_session_id."""
    client = get_supabase()
    if not client:
        return None
    r = client.table("scoping_jobs").select("*").eq("devin_session_id", devin_session_id).limit(1).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    return None


def update_scoping_job(
    job_id: UUID,
    *,
    devin_session_id: Optional[str] = None,
    status: Optional[str] = None,
    scoping_result: Optional[dict[str, Any]] = None,
    confidence_score: Optional[float] = None,
    confidence_factors: Optional[dict[str, Any]] = None,
    completed_at: Optional[str] = None,
) -> None:
    """Update scoping job fields."""
    client = get_supabase()
    if not client:
        raise RuntimeError("Database not configured")
    updates: dict[str, Any] = {}
    if devin_session_id is not None:
        updates["devin_session_id"] = devin_session_id
    if status is not None:
        updates["status"] = status
    if scoping_result is not None:
        updates["scoping_result"] = scoping_result
    if confidence_score is not None:
        updates["confidence_score"] = confidence_score
    if confidence_factors is not None:
        updates["confidence_factors"] = confidence_factors
    if completed_at is not None:
        updates["completed_at"] = completed_at
    if not updates:
        return
    client.table("scoping_jobs").update(updates).eq("id", str(job_id)).execute()


def list_scoping_jobs_by_issue(issue_id: UUID, limit: int = 20) -> list[dict[str, Any]]:
    """List scoping jobs for an issue, newest first."""
    client = get_supabase()
    if not client:
        return []
    r = (
        client.table("scoping_jobs")
        .select("*")
        .eq("issue_id", str(issue_id))
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    return [dict(row) for row in (r.data or [])]


def get_latest_scoping_job_per_issue(issue_ids: list[UUID]) -> dict[UUID, dict[str, Any]]:
    """
    For each issue_id in issue_ids, return the latest scoping job (by created_at).
    Returns dict mapping issue_id -> job row; missing if no job.
    """
    if not issue_ids:
        return {}
    client = get_supabase()
    if not client:
        return {}
    # Fetch all scoping jobs for these issues, ordered by created_at desc.
    # Supabase .in_() with list of UUIDs
    ids_str = [str(i) for i in issue_ids]
    r = (
        client.table("scoping_jobs")
        .select("*")
        .in_("issue_id", ids_str)
        .order("created_at", desc=True)
        .execute()
    )
    result: dict[UUID, dict[str, Any]] = {}
    for row in (r.data or []):
        d = dict(row)
        iid = d.get("issue_id")
        if iid and iid not in result:
            try:
                result[UUID(iid)] = d
            except (ValueError, TypeError):
                pass
    return result


# --- Implementation jobs ---


def create_implementation_job(scoping_job_id: UUID, status: str = "pending") -> dict[str, Any]:
    """Create an implementation job for a scoping job."""
    client = get_supabase()
    if not client:
        raise RuntimeError("Database not configured")
    row = {
        "scoping_job_id": str(scoping_job_id),
        "status": status,
    }
    r = client.table("implementation_jobs").insert(row).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    raise RuntimeError("Insert implementation_job failed")


def get_implementation_job(job_id: UUID) -> Optional[dict[str, Any]]:
    """Get implementation job by id."""
    client = get_supabase()
    if not client:
        return None
    r = client.table("implementation_jobs").select("*").eq("id", str(job_id)).limit(1).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    return None


def get_implementation_job_by_scoping_job_id(scoping_job_id: UUID) -> Optional[dict[str, Any]]:
    """Get implementation job by scoping_job_id (newest first)."""
    client = get_supabase()
    if not client:
        return None
    r = (
        client.table("implementation_jobs")
        .select("*")
        .eq("scoping_job_id", str(scoping_job_id))
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    return None


def get_implementation_job_by_devin_session_id(devin_session_id: str) -> Optional[dict[str, Any]]:
    """Get implementation job by devin_session_id."""
    client = get_supabase()
    if not client:
        return None
    r = (
        client.table("implementation_jobs")
        .select("*")
        .eq("devin_session_id", devin_session_id)
        .limit(1)
        .execute()
    )
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    return None


def update_implementation_job(
    job_id: UUID,
    *,
    devin_session_id: Optional[str] = None,
    status: Optional[str] = None,
    pr_url: Optional[str] = None,
    pr_number: Optional[int] = None,
    pr_metadata: Optional[dict[str, Any]] = None,
    completed_at: Optional[str] = None,
) -> None:
    """Update implementation job fields. pr_metadata can store title, state, head_ref from GitHub PR."""
    client = get_supabase()
    if not client:
        raise RuntimeError("Database not configured")
    updates: dict[str, Any] = {}
    if devin_session_id is not None:
        updates["devin_session_id"] = devin_session_id
    if status is not None:
        updates["status"] = status
    if pr_url is not None:
        updates["pr_url"] = pr_url
    if pr_number is not None:
        updates["pr_number"] = pr_number
    if pr_metadata is not None:
        updates["pr_metadata"] = pr_metadata
    if completed_at is not None:
        updates["completed_at"] = completed_at
    if not updates:
        return
    client.table("implementation_jobs").update(updates).eq("id", str(job_id)).execute()


# --- Confidence rules ---


def list_confidence_rules(enabled_only: bool = True) -> list[dict[str, Any]]:
    """List confidence scoring rules. Optionally filter to enabled only."""
    client = get_supabase()
    if not client:
        return []
    q = client.table("confidence_rules").select("*").order("rule_type").order("rule_name")
    if enabled_only:
        q = q.eq("enabled", True)
    r = q.execute()
    return [dict(row) for row in (r.data or [])]


def get_confidence_rule(rule_id: UUID) -> Optional[dict[str, Any]]:
    """Get a single confidence rule by id."""
    client = get_supabase()
    if not client:
        return None
    r = client.table("confidence_rules").select("*").eq("id", str(rule_id)).limit(1).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    return None


def update_confidence_rule(
    rule_id: UUID,
    *,
    rule_name: Optional[str] = None,
    rule_type: Optional[str] = None,
    weight: Optional[float] = None,
    enabled: Optional[bool] = None,
    config: Optional[dict[str, Any]] = None,
) -> Optional[dict[str, Any]]:
    """Update a confidence rule. Returns updated row or None."""
    client = get_supabase()
    if not client:
        return None
    updates: dict[str, Any] = {}
    if rule_name is not None:
        updates["rule_name"] = rule_name
    if rule_type is not None:
        updates["rule_type"] = rule_type
    if weight is not None:
        updates["weight"] = weight
    if enabled is not None:
        updates["enabled"] = enabled
    if config is not None:
        updates["config"] = config
    if not updates:
        return get_confidence_rule(rule_id)
    r = client.table("confidence_rules").update(updates).eq("id", str(rule_id)).execute()
    if r.data and len(r.data) > 0:
        return dict(r.data[0])
    return None


def seed_confidence_rules_if_empty() -> int:
    """
    Insert default confidence rules if table is empty. Returns number inserted.
    Default rules match ticket: clarity (4 x 0.25), risk (4 x 0.25).
    """
    client = get_supabase()
    if not client:
        return 0
    r = client.table("confidence_rules").select("id").limit(1).execute()
    if r.data and len(r.data) > 0:
        return 0
    defaults = [
        {"rule_name": "description_length", "rule_type": "clarity", "weight": 0.25, "enabled": True, "config": {"min_length": 100}},
        {"rule_name": "acceptance_criteria", "rule_type": "clarity", "weight": 0.25, "enabled": True, "config": None},
        {"rule_name": "code_references", "rule_type": "clarity", "weight": 0.25, "enabled": True, "config": None},
        {"rule_name": "reproduction_steps", "rule_type": "clarity", "weight": 0.25, "enabled": True, "config": None},
        {"rule_name": "refactor_migration", "rule_type": "risk", "weight": 0.25, "enabled": True, "config": None},
        {"rule_name": "multi_file_impact", "rule_type": "risk", "weight": 0.25, "enabled": True, "config": None},
        {"rule_name": "external_dependencies", "rule_type": "risk", "weight": 0.25, "enabled": True, "config": None},
        {"rule_name": "lacks_test_coverage_info", "rule_type": "risk", "weight": 0.25, "enabled": True, "config": None},
    ]
    for row in defaults:
        client.table("confidence_rules").insert(row).execute()
    return len(defaults)
