"""FastAPI application entry point."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes import config, health, issues, scoping, webhooks
from config import settings

app = FastAPI(
    title="GitHub Issues + Devin Integration API",
    description="Backend for issue scoping and implementation automation",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url] if settings.frontend_url else ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router, prefix="/api")
app.include_router(issues.router, prefix="/api")
app.include_router(scoping.router, prefix="/api")
app.include_router(webhooks.router, prefix="/api")
app.include_router(config.router, prefix="/api")


@app.get("/")
async def root():
    """Root redirect to health for convenience."""
    return {"message": "GitHub Issues + Devin API", "docs": "/docs"}
