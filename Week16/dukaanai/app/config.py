"""All settings come from environment variables (or a local .env file).

Secrets (database passwords, the JWT signing key) are never written in the code.
In development they live in .env, which git ignores; .env.example shows the names with fake values.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # The app connects as a LIMITED database user (dukaan_app). It cannot skip
    # row-level security, so one shop can never read another shop's rows.
    database_url: str = "postgresql+psycopg://dukaan_app:app_dev_password@localhost:5433/dukaanai"
    # Migrations (creating tables and security rules) run as the admin user.
    admin_database_url: str = "postgresql+psycopg://dukaan_admin:admin_dev_password@localhost:5433/dukaanai"

    jwt_secret: str = "change-me-in-.env"
    jwt_expire_minutes: int = 60 * 12
    environment: str = "dev"

    # Gemini (ADR 0005). The key lives only in .env (name: Gemini_Api_Key or GEMINI_API_KEY).
    # Models are settings, not code: names change often, so they can be swapped without a release.
    gemini_api_key: str = ""
    # Flash-Lite read bills as accurately as Flash in our test (docs/bill_eval.md), ~6x faster and cheaper.
    llm_vision_model: str = "gemini-3.5-flash-lite"  # bills and price-list photos
    llm_fast_model: str = "gemini-3.5-flash-lite"  # cheap text tasks (column mapping, captions)
    llm_compare_model: str = "gemini-3.5-flash"  # only for tools/bill_eval.py (model comparison)
    llm_agent_model: str = "gemini-3.5-flash-lite"  # WhatsApp sales agent (several calls per message)

    # Address customers use to reach the app (payment links in chats). In Codespaces: the public URL.
    public_base_url: str = "http://localhost:8016"
    llm_timeout_seconds: int = 60

    # Uploaded bill photos are stored here, one folder per shop.
    upload_dir: str = "var/uploads"


@lru_cache
def get_settings() -> Settings:
    return Settings()
