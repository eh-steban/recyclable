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
    # Mounts the website's routes and the API docs. They have no rate limit,
    # so a server hosted for MCP alone leaves them off (D104).
    web_api_enabled: bool = False
    # Marks the database as a copy that publishing may replace (D103).
    hosted_copy: bool = False
    # An https form or page where callers can reach the owner. Empty leaves
    # the contact section off the front page.
    contact_url: str = ""
    # The header the hosting edge sets to the caller's address and
    # overwrites on every request (Railway: X-Real-IP). Empty keys the
    # MCP rate limit on the socket peer, as in local dev.
    client_ip_header: str = ""
    # An OpenTelemetry collector that ingestion sends its traces and logs to.
    # Empty sends nothing.
    otel_exporter_otlp_endpoint: str = ""
    # Sign-in for `find_drop_off` (D78): all four, or none to leave the tool
    # out. `public_url` is this server's own address; the key is a Fernet key.
    public_url: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    sign_in_key: str = ""


settings = Settings()
