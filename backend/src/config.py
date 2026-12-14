"""Application configuration loaded from environment variables."""

from typing import ClassVar

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = SettingsConfigDict(
        env_file=".env", extra="ignore"
    )

    database_url: str = ""
    log_level: str = "INFO"
    anthropic_api_key: str = ""
    typesafe_api_key: str = ""
    # Source discovery's web search (D4).
    exa_api_key: str = ""
    # Mounts the admin routes; only the local compose stack sets it
    # (INV-AUTH-003, D16).
    admin_enabled: bool = False


settings = Settings()
