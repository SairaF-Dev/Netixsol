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


@lru_cache
def get_settings() -> Settings:
    return Settings()
