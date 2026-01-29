"""Devin webhook handlers: signature validation and payload parsing."""

import hashlib
import hmac
import json
import logging
from typing import Any, Optional

from config import settings
from modules.devin.models import ParsedScopingOutput

logger = logging.getLogger(__name__)


def verify_devin_signature(body: bytes, signature: Optional[str]) -> bool:
    """
    Verify Devin webhook signature using DEVIN_WEBHOOK_SECRET.
    If no secret is configured, accept any request (no verification).
    If secret is set but no signature header, reject.
    Assumes Devin sends HMAC-SHA256 in a header (e.g. X-Devin-Signature-256).
    """
    secret = (settings.devin_webhook_secret or "").strip()
    if not secret:
        return True
    if not signature or not signature.strip():
        return False
    # Strip "sha256=" prefix if present
    sig = signature.strip()
    if sig.lower().startswith("sha256="):
        sig = sig[7:].strip()
    expected = hmac.new(
        secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(sig, expected)


def parse_scoping_output(raw: Any) -> ParsedScopingOutput:
    """
    Parse Devin scoping output (structured_output or messages) into ParsedScopingOutput.
    """
    if raw is None:
        return ParsedScopingOutput(raw={})
    if isinstance(raw, dict):
        cs = raw.get("confidence_score")
        if cs is not None and not isinstance(cs, (int, float)):
            cs = None
        elif cs is not None:
            cs = float(cs)
            if cs < 0 or cs > 1:
                cs = None
        cf = raw.get("confidence_factors")
        if cf is not None and not isinstance(cf, dict):
            cf = None
        return ParsedScopingOutput(
            summary=raw.get("summary"),
            steps=raw.get("steps") if isinstance(raw.get("steps"), list) else None,
            files_affected=raw.get("files_affected") if isinstance(raw.get("files_affected"), list) else None,
            risks=raw.get("risks") if isinstance(raw.get("risks"), list) else None,
            confidence_score=cs,
            confidence_factors=cf,
            raw=raw,
        )
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
            return parse_scoping_output(data)
        except json.JSONDecodeError:
            return ParsedScopingOutput(summary=raw, raw={"text": raw})
    return ParsedScopingOutput(raw={"value": raw})


def parse_webhook_payload(body: bytes) -> tuple[str, dict[str, Any]]:
    """
    Parse raw webhook body into (event_type, payload).
    Returns ("unknown", {}) on parse failure.
    """
    try:
        data = json.loads(body.decode("utf-8"))
        if isinstance(data, dict):
            event = data.get("event_type") or data.get("event") or "session.update"
            return (str(event), data)
        return ("unknown", {})
    except Exception:
        return ("unknown", {})
