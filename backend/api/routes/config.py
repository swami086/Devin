"""Configuration endpoints: scoring rules."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from api.dependencies import require_auth
from modules.database.repositories import (
    get_confidence_rule,
    list_confidence_rules,
    seed_confidence_rules_if_empty,
    update_confidence_rule,
)

router = APIRouter(prefix="/config", dependencies=[Depends(require_auth)])


@router.get("/rules")
async def get_rules(enabled_only: bool = True):
    """
    Return active scoring rules. If enabled_only=True (default), only enabled rules.
    Seeds default rules if table is empty.
    """
    seed_confidence_rules_if_empty()
    rules = list_confidence_rules(enabled_only=enabled_only)
    return {"rules": rules}


class UpdateRuleBody(BaseModel):
    rule_name: str | None = None
    rule_type: str | None = None
    weight: float | None = None
    enabled: bool | None = None
    config: dict | None = None


@router.put("/rules/{rule_id}")
async def update_rule(rule_id: str, body: UpdateRuleBody):
    """Update a confidence rule (weight, enabled, config, etc.)."""
    try:
        uid = UUID(rule_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid rule_id")
    existing = get_confidence_rule(uid)
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    updated = update_confidence_rule(
        uid,
        rule_name=body.rule_name,
        rule_type=body.rule_type,
        weight=body.weight,
        enabled=body.enabled,
        config=body.config,
    )
    return updated or existing
