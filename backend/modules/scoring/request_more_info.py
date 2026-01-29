"""
Request More Info: build GitHub comment from failed confidence rules.
Used when user rejects scoping or when confidence_score is below threshold.
"""

import logging
from typing import Any
from uuid import UUID

from modules.database.repositories import update_scoping_job
from modules.github.client import create_issue_comment, parse_repo_full_name

logger = logging.getLogger(__name__)

# rule_name -> (human label for "missing", example/template text)
RULE_LABELS_AND_EXAMPLES: dict[str, tuple[str, str]] = {
    "description_length": (
        "Description too short",
        "Please add more detail (at least 100 characters). Example: describe the goal, context, and expected outcome.",
    ),
    "acceptance_criteria": (
        "Missing acceptance criteria",
        "Example acceptance criteria:\n- [ ] User can login\n- [ ] Error message shown for invalid credentials",
    ),
    "code_references": (
        "No code or file references",
        "Example: mention files like `src/auth/login.ts` or components affected.",
    ),
    "reproduction_steps": (
        "Missing reproduction steps (for bugs)",
        "Example: 1. Go to X 2. Click Y 3. See error",
    ),
    "refactor_migration": (
        "Mentions refactor/migration",
        "Consider adding scope and impact (e.g. which modules, rollback plan).",
    ),
    "multi_file_impact": (
        "Affects multiple files/components",
        "Consider listing affected files or areas.",
    ),
    "external_dependencies": (
        "External dependencies mentioned",
        "Consider documenting API keys, env vars, or third-party services required.",
    ),
    "lacks_test_coverage_info": (
        "No test/coverage information",
        "Consider specifying how this change should be tested or covered.",
    ),
}

REQUEST_MORE_INFO_HEADER = (
    "⚠️ This issue needs more information before scoping can proceed:\n\n"
)


def build_request_more_info_comment(rule_results: list[dict[str, Any]]) -> str:
    """
    Build a structured GitHub comment from failed rule results.
    rule_results: list of dicts with keys rule_name, passed, message (e.g. from confidence_factors.rule_results).
    Only includes rules where passed is False.
    """
    lines = [REQUEST_MORE_INFO_HEADER]
    for r in rule_results:
        if r.get("passed") is True:
            continue
        rule_name = r.get("rule_name") or ""
        label_and_example = RULE_LABELS_AND_EXAMPLES.get(rule_name)
        if label_and_example:
            label, example = label_and_example
            lines.append(f"❌ **{label}**\n{example}\n")
        else:
            message = r.get("message") or rule_name or "Missing information"
            lines.append(f"❌ {message}\n")
    if len(lines) == 1:
        lines.append("Please add more detail so we can scope this issue reliably.\n")
    return "\n".join(lines).strip()


def post_request_more_info_comment_only(
    issue: dict[str, Any],
    rule_results: list[dict[str, Any]],
) -> bool:
    """
    Build "request more info" comment from failed rules and post to GitHub only.
    Does not update scoping job. Returns True if comment was posted.
    """
    comment_body = build_request_more_info_comment(rule_results)
    repo_full = issue.get("github_repo") or ""
    issue_number = issue.get("github_issue_number")
    if not repo_full or issue_number is None:
        logger.warning("Cannot post request-more-info comment: missing github_repo or github_issue_number")
        return False
    try:
        owner, repo = parse_repo_full_name(repo_full)
        create_issue_comment(owner, repo, int(issue_number), comment_body)
        return True
    except Exception as e:
        logger.exception("Failed to post request-more-info comment to GitHub: %s", e)
        return False


def post_request_more_info_and_set_needs_refinement(
    job_id: UUID,
    job: dict[str, Any],
    issue: dict[str, Any],
    rule_results: list[dict[str, Any]],
) -> bool:
    """
    Build "request more info" comment from failed rules, post to GitHub, set job status to needs_refinement.
    Returns True if comment was posted.
    """
    posted = post_request_more_info_comment_only(issue, rule_results)
    update_scoping_job(job_id, status="needs_refinement")
    return posted
