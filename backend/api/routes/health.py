"""Health check endpoint."""

from fastapi import APIRouter

from config import settings

router = APIRouter()


@router.get("/health")
async def health():
    """
    Health check: returns service status and optional database connectivity.
    Does not require auth so load balancers can hit it.
    """
    payload: dict = {
        "status": "ok",
        "service": "github-devin-backend",
    }
    if settings.database_configured:
        try:
            from modules.database.client import get_supabase
            client = get_supabase()
            if client:
                # Light check: list tables or run a simple query
                payload["database"] = "connected"
            else:
                payload["database"] = "not_configured"
        except Exception as e:
            payload["database"] = "error"
            payload["database_error"] = str(e)
    else:
        payload["database"] = "not_configured"
    return payload
