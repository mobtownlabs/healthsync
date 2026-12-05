"""Runtime settings, read from environment variables prefixed HEALTHSYNC_."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HEALTHSYNC_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://healthsync:healthsync@localhost:5432/healthsync"
    timezone: str = "UTC"

    # Where OAuth tokens live: "file" for local development, "ssm" on AWS.
    token_store: str = "file"
    token_dir: str = "~/.healthsync/tokens"
    ssm_prefix: str = "/healthsync"
    aws_region: str = "us-east-1"

    oura_client_id: str = ""
    oura_client_secret: str = ""
    oura_redirect_uri: str = "http://localhost:8080/oauth/oura/callback"


@lru_cache
def get_settings() -> Settings:
    return Settings()
