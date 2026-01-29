"""
Confidence scoring engine: load rules, apply heuristics, compute final score.
Formula: (clarity_score + (1.0 - risk_score)) / 2
"""

from typing import Any, Callable, Optional

from modules.scoring.models import ConfidenceFactors, RuleResult
from modules.scoring.rules import apply_rule


def score_issue(
    issue_body: Optional[str],
    issue_title: Optional[str],
    rules: list[dict[str, Any]],
    *,
    scoping_result: Optional[dict[str, Any]] = None,
    is_bug: Optional[bool] = None,
) -> ConfidenceFactors:
    """
    Evaluate issue clarity and risk using loaded rules; return confidence score and breakdown.
    rules: list of dicts with keys rule_name, rule_type, weight, enabled, config.
    """
    clarity_total = 0.0
    risk_total = 0.0
    results: list[RuleResult] = []
    for r in rules:
        if not r.get("enabled", True):
            continue
        rule_name = r.get("rule_name") or ""
        rule_type = (r.get("rule_type") or "").lower()
        weight = float(r.get("weight", 0.25))
        config = r.get("config")
        res = apply_rule(
            rule_name,
            rule_type,
            weight,
            issue_body,
            issue_title,
            config=config,
            scoping_result=scoping_result,
            is_bug=is_bug,
        )
        if res is None:
            continue
        results.append(res)
        if rule_type == "clarity":
            clarity_total += res.contribution
        elif rule_type == "risk":
            risk_total += res.contribution
    # Clamp to [0, 1]
    clarity_score = min(1.0, clarity_total)
    risk_score = min(1.0, risk_total)
    confidence_score = (clarity_score + (1.0 - risk_score)) / 2.0
    factors = {
        "clarity_score": clarity_score,
        "risk_score": risk_score,
        "rule_results": [x.model_dump() for x in results],
    }
    return ConfidenceFactors(
        clarity_score=clarity_score,
        risk_score=risk_score,
        confidence_score=confidence_score,
        rule_results=results,
        factors=factors,
    )


def score_issue_from_issue_row(
    issue: dict[str, Any],
    rules: list[dict[str, Any]],
    scoping_result: Optional[dict[str, Any]] = None,
) -> ConfidenceFactors:
    """Convenience: score from DB issue row (body, title, labels)."""
    body = issue.get("body")
    title = issue.get("title")
    labels = issue.get("labels") or []
    label_names = [
        str(l.get("name", l)).lower()
        for l in (labels if isinstance(labels, list) else [])
        if isinstance(l, dict) or isinstance(l, str)
    ]
    is_bug = "bug" in label_names or "bug" in (title or "").lower()
    return score_issue(
        body,
        title,
        rules,
        scoping_result=scoping_result,
        is_bug=is_bug,
    )
