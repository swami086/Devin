"""
Individual scoring rules: clarity and risk heuristics.
Rule names match seed data for confidence_rules table.
"""

import re
from typing import Any, Optional

from modules.scoring.models import RuleResult


def _text(issue_body: Optional[str], issue_title: Optional[str]) -> str:
    body = (issue_body or "").strip()
    title = (issue_title or "").strip()
    return f"{title}\n{body}"


# --- Clarity rules (each contributes up to 0.25) ---

def rule_description_length(
    issue_body: Optional[str],
    issue_title: Optional[str],
    weight: float = 0.25,
    config: Optional[dict[str, Any]] = None,
) -> RuleResult:
    """Description length >100 chars: +0.25."""
    text = _text(issue_body, issue_title)
    min_len = (config or {}).get("min_length", 100)
    passed = len(text) > min_len
    return RuleResult(
        rule_name="description_length",
        rule_type="clarity",
        passed=passed,
        weight=weight,
        contribution=weight if passed else 0.0,
        message=f"Description length {len(text)} chars (min {min_len})",
    )


def rule_acceptance_criteria(
    issue_body: Optional[str],
    issue_title: Optional[str],
    weight: float = 0.25,
    config: Optional[dict[str, Any]] = None,
) -> RuleResult:
    """Has acceptance criteria or checklist: +0.25."""
    text = _text(issue_body, issue_title).lower()
    # Common patterns: - [ ], [x], * [ ], acceptance criteria, AC:, etc.
    patterns = [
        r"acceptance criteria",
        r"ac:\s",
        r"^\s*[-*]\s*\[[\sx]\]",  # checklist
        r"^\s*-\s+\[[\sx]\]",
        r"\[[\sx]\]\s+",  # [ ] or [x] at start of line
    ]
    passed = any(re.search(p, text, re.MULTILINE | re.IGNORECASE) for p in patterns)
    return RuleResult(
        rule_name="acceptance_criteria",
        rule_type="clarity",
        passed=passed,
        weight=weight,
        contribution=weight if passed else 0.0,
        message="Has acceptance criteria or checklist" if passed else "No acceptance criteria found",
    )


def rule_code_references(
    issue_body: Optional[str],
    issue_title: Optional[str],
    weight: float = 0.25,
    config: Optional[dict[str, Any]] = None,
) -> RuleResult:
    """Contains code references or file paths: +0.25."""
    text = _text(issue_body, issue_title)
    # File paths: path/to/file.ext, src/..., *.py, `file.py`
    path_patterns = [
        r"[a-zA-Z0-9_\-./]+\.[a-zA-Z]{2,4}",  # file.ext
        r"src/",
        r"lib/",
        r"`[^`]+\.(py|ts|tsx|js|jsx|json|md|yaml|yml)`",
    ]
    passed = any(re.search(p, text) for p in path_patterns)
    return RuleResult(
        rule_name="code_references",
        rule_type="clarity",
        passed=passed,
        weight=weight,
        contribution=weight if passed else 0.0,
        message="Contains file/code references" if passed else "No code/file references",
    )


def rule_reproduction_steps(
    issue_body: Optional[str],
    issue_title: Optional[str],
    weight: float = 0.25,
    config: Optional[dict[str, Any]] = None,
    is_bug: Optional[bool] = None,
) -> RuleResult:
    """Has reproduction steps (for bugs): +0.25. If not a bug, treat as passed (no penalty)."""
    if is_bug is None:
        text = _text(issue_body, issue_title).lower()
        is_bug = "bug" in text or "repro" in text or "steps to reproduce" in text
    if not is_bug:
        return RuleResult(
            rule_name="reproduction_steps",
            rule_type="clarity",
            passed=True,
            weight=weight,
            contribution=weight,
            message="Not a bug; N/A",
        )
    text = (issue_body or "").lower()
    patterns = [
        r"steps to reproduce",
        r"reproduction steps",
        r"repro steps",
        r"1\.\s+",  # numbered steps
        r"step 1",
    ]
    passed = any(re.search(p, text) for p in patterns)
    return RuleResult(
        rule_name="reproduction_steps",
        rule_type="clarity",
        passed=passed,
        weight=weight,
        contribution=weight if passed else 0.0,
        message="Has reproduction steps" if passed else "Missing reproduction steps (bug)",
    )


# --- Risk rules (each adds risk +0.25) ---

def rule_refactor_migration(
    issue_body: Optional[str],
    issue_title: Optional[str],
    weight: float = 0.25,
    config: Optional[dict[str, Any]] = None,
) -> RuleResult:
    """Mentions refactor/migration: +0.25 risk."""
    text = _text(issue_body, issue_title).lower()
    passed = "refactor" in text or "migration" in text or "migrate" in text
    return RuleResult(
        rule_name="refactor_migration",
        rule_type="risk",
        passed=passed,
        weight=weight,
        contribution=weight if passed else 0.0,
        message="Mentions refactor/migration" if passed else "No refactor/migration mention",
    )


def rule_multi_file_impact(
    issue_body: Optional[str],
    issue_title: Optional[str],
    weight: float = 0.25,
    config: Optional[dict[str, Any]] = None,
    scoping_result: Optional[dict[str, Any]] = None,
) -> RuleResult:
    """Affects multiple files/components: +0.25 risk. Uses scoping_result if available."""
    if scoping_result:
        files = scoping_result.get("files_affected") or scoping_result.get("files") or []
        if isinstance(files, list):
            passed = len(files) > 1
        else:
            passed = False
    else:
        text = _text(issue_body, issue_title).lower()
        passed = "multiple file" in text or "multiple component" in text or "several file" in text
    return RuleResult(
        rule_name="multi_file_impact",
        rule_type="risk",
        passed=passed,
        weight=weight,
        contribution=weight if passed else 0.0,
        message="Affects multiple files/components" if passed else "Single or unknown scope",
    )


def rule_external_dependencies(
    issue_body: Optional[str],
    issue_title: Optional[str],
    weight: float = 0.25,
    config: Optional[dict[str, Any]] = None,
) -> RuleResult:
    """Has external dependencies: +0.25 risk."""
    text = _text(issue_body, issue_title).lower()
    patterns = [
        r"dependency",
        r"third.?party",
        r"external (api|service|lib)",
        r"api key",
        r"environment variable",
        r"env var",
        r"\.env",
    ]
    passed = any(re.search(p, text) for p in patterns)
    return RuleResult(
        rule_name="external_dependencies",
        rule_type="risk",
        passed=passed,
        weight=weight,
        contribution=weight if passed else 0.0,
        message="References external dependencies" if passed else "No external dependencies",
    )


def rule_lacks_test_coverage_info(
    issue_body: Optional[str],
    issue_title: Optional[str],
    weight: float = 0.25,
    config: Optional[dict[str, Any]] = None,
) -> RuleResult:
    """Lacks test coverage info: +0.25 risk (passed = risk present)."""
    text = _text(issue_body, issue_title).lower()
    has_test_info = any(
        phrase in text
        for phrase in [
            "test",
            "unit test",
            "coverage",
            "testing",
            "pytest",
            "jest",
            "spec",
        ]
    )
    passed = not has_test_info  # "passed" for this rule means "risk applies"
    return RuleResult(
        rule_name="lacks_test_coverage_info",
        rule_type="risk",
        passed=passed,
        weight=weight,
        contribution=weight if passed else 0.0,
        message="No test/coverage mentioned" if passed else "Test/coverage mentioned",
    )


# Registry: rule_name -> callable (issue_body, issue_title, weight, config, **kwargs)
RULE_FUNCS: dict[str, Any] = {
    "description_length": rule_description_length,
    "acceptance_criteria": rule_acceptance_criteria,
    "code_references": rule_code_references,
    "reproduction_steps": rule_reproduction_steps,
    "refactor_migration": rule_refactor_migration,
    "multi_file_impact": rule_multi_file_impact,
    "external_dependencies": rule_external_dependencies,
    "lacks_test_coverage_info": rule_lacks_test_coverage_info,
}


def apply_rule(
    rule_name: str,
    rule_type: str,
    weight: float,
    issue_body: Optional[str],
    issue_title: Optional[str],
    config: Optional[dict[str, Any]] = None,
    scoping_result: Optional[dict[str, Any]] = None,
    is_bug: Optional[bool] = None,
) -> Optional[RuleResult]:
    """Apply a single rule by name. Returns None if rule unknown."""
    func = RULE_FUNCS.get(rule_name)
    if not func:
        return None
    kwargs: dict[str, Any] = {}
    if rule_name == "reproduction_steps":
        kwargs["is_bug"] = is_bug
    if rule_name == "multi_file_impact":
        kwargs["scoping_result"] = scoping_result
    return func(
        issue_body,
        issue_title,
        weight=weight,
        config=config,
        **kwargs,
    )
