"""Token validation for frontend-to-backend authentication."""

from fastapi import Header, HTTPException, status

from config import settings


def require_backend_auth(authorization: str | None = Header(default=None)) -> None:
    """
    Validate BACKEND_AUTH_KEY from Authorization header.
    Expects: Authorization: Bearer <BACKEND_AUTH_KEY>
    """
    if not settings.backend_auth_key:
        return  # Auth disabled when key not set (e.g. local dev)
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header",
        )
    token = authorization.removeprefix("Bearer ").strip()
    if token != settings.backend_auth_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
        )
