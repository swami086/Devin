"""Environment variables and application settings."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # App
    backend_auth_key: str = ""
    frontend_url: str = "http://localhost:3000"

    # Supabase
    supabase_url: str = ""
    supabase_key: str = ""

    # GitHub (env: GITHUB_TOKEN, GITHUB_WEBHOOK_SECRET)
    github_token: str = ""
    github_webhook_secret: str = ""

    # Devin (env: DEVIN_API_KEY, DEVIN_WEBHOOK_SECRET, DEVIN_ORG_ID)
    devin_api_key: str = ""
    devin_webhook_secret: str = ""
    # Required when using a v3 Service User key (prefix cog_). Get from app.devin.ai → org URL or Settings.
    devin_org_id: str = ""

    # Scoping: when confidence_score < this, auto "request more info" (env: CONFIDENCE_THRESHOLD)
    confidence_threshold: float = 0.6

    @property
    def database_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_key)

    @property
    def github_configured(self) -> bool:
        return bool(self.github_token)

    @property
    def devin_configured(self) -> bool:
        return bool(self.devin_api_key)

    def devin_use_v3(self) -> bool:
        """True if API key is a v3 Service User credential (cog_); requires DEVIN_ORG_ID."""
        return self.devin_api_key.strip().lower().startswith("cog_")


settings = Settings()
