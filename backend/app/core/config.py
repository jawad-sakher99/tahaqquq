from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BeforeValidator, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _use_psycopg(url: str) -> str:
    """Hosting providers give postgres:// or postgresql://, SQLAlchemy needs the driver name."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


# Public, because it is in .env.example.
_EXAMPLE_SECRET_KEY = "local-development-only-change-me-everywhere-else"  # noqa: S105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore", hide_input_in_errors=True)

    environment: Literal["development", "test", "production"] = "development"
    database_url: Annotated[str, BeforeValidator(_use_psycopg)]
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Signs access tokens and encrypts webhook secrets. Changing it signs everyone out.
    secret_key: Annotated[SecretStr, Field(min_length=32)]
    # Where people open the web app. Used in emailed links and to check the origin of WebSockets.
    public_url: str = "http://localhost:25173"
    cookie_secure: bool = True
    # Proxies in front of the API that add to X-Forwarded-For. 0 ignores the header, because anyone can send it.
    trusted_proxy_count: Annotated[int, Field(ge=0)] = 0
    # Folder of the built web app, for hosting with a single service. Unset: nginx serves it.
    static_dir: Path | None = None

    smtp_host: str = "localhost"
    smtp_port: int = 21025
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_starttls: bool = False
    email_from: str = "Tahaqquq <no-reply@tahaqquq.example>"

    # Runs the worker inside the API process, for hosting that offers a single service.
    worker_embedded: bool = False
    # The public live demo: one shared account, synthetic data that is deleted every night, no emails.
    # Never turn it on for a database with real data.
    demo_mode: bool = False

    # Prometheus metrics on their own port, never published. 0 turns them off.
    metrics_port: Annotated[int, Field(ge=0, le=65535)] = 0
    # Set by the image build and shown in the metrics.
    app_version: str = "dev"

    # Lets webhooks reach local addresses and plain http, to try a receiver on your own computer.
    webhook_allow_private: bool = False

    @model_validator(mode="after")
    def _refuse_development_settings(self) -> Self:
        if self.environment == "production":
            if self.webhook_allow_private:
                raise ValueError("WEBHOOK_ALLOW_PRIVATE is for development only")
            if self.secret_key.get_secret_value() == _EXAMPLE_SECRET_KEY:
                raise ValueError("SECRET_KEY is the public example. Make your own, see .env.example")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
