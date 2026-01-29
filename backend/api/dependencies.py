"""FastAPI dependencies (auth, db, etc.)."""

from utils.auth import require_backend_auth

# Re-export for use in route modules
require_auth = require_backend_auth
