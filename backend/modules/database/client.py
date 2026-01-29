"""Supabase connection client."""

from typing import Optional

from supabase import Client, create_client

from config import settings

_client: Optional[Client] = None


def get_supabase() -> Optional[Client]:
    """Return Supabase client; None if not configured."""
    global _client
    if not settings.database_configured:
        return None
    if _client is None:
        _client = create_client(settings.supabase_url, settings.supabase_key)
    return _client
