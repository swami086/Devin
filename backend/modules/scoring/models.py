"""Scoring data models: confidence factors and rule results."""

from typing import Any, Optional

from pydantic import BaseModel, Field


class RuleResult(BaseModel):
    """Single rule evaluation result."""

    rule_name: str
    rule_type: str  # clarity | risk
    passed: bool
    weight: float
    contribution: float  # weight if passed else 0
    message: Optional[str] = None


class ConfidenceFactors(BaseModel):
    """
    Breakdown of confidence score: which rules passed/failed.
    clarity_score and risk_score are in [0.0, 1.0].
    Final confidence = (clarity_score + (1.0 - risk_score)) / 2.
    """

    clarity_score: float = 0.0
    risk_score: float = 0.0
    confidence_score: float = 0.0
    rule_results: list[RuleResult] = Field(default_factory=list)
    factors: Optional[dict[str, Any]] = None  # optional human-readable breakdown
