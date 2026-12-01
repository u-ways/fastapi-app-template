"""Settings read from environment variables (and an optional local .env file)."""

import importlib.metadata
from typing import Annotated, Any, Self
from urllib.parse import urlsplit

from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_core import InitErrorDetails, PydanticCustomError
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app import DISTRIBUTION

#: Signing algorithms the service accepts at most. Symmetric (HS*) algorithms and `none` are never allowed.
ASYMMETRIC_ALGORITHMS = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"}
)
LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "WARN", "ERROR", "CRITICAL"})


def _summary() -> str:
    """Return the distribution's one-line summary, the default service description."""
    try:
        return importlib.metadata.metadata(DISTRIBUTION)["Summary"] or DISTRIBUTION
    except importlib.metadata.PackageNotFoundError:
        return DISTRIBUTION


def _split(value: object) -> object:
    """Split a comma-separated environment value into a list, dropping blanks."""
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return value


class Settings(BaseSettings):
    """Every setting the service reads. Field names are the lower-case environment variable names."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = DISTRIBUTION
    app_description: str = Field(default_factory=_summary)
    build_version: str = "DEV-SNAPSHOT"
    build_sha: str = "unknown"
    build_date: str = "unknown"
    host: str = "127.0.0.1"
    port: int = Field(default=8080, ge=1, le=65535)
    forwarded_allow_ips: str = "127.0.0.1"
    log_level: str = "INFO"
    auth_enabled: bool = True
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_jwks_url: str | None = None
    auth_algorithms: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["RS256", "ES256"])
    auth_leeway_seconds: int = Field(default=30, ge=0)
    auth_jwks_cache_seconds: int = Field(default=300, ge=0)
    metrics_enabled: bool = True
    docs_enabled: bool = True
    health_dependency_urls: Annotated[list[str], NoDecode] = Field(default_factory=list)
    fault_every: int = Field(default=0, ge=0)
    shutdown_grace_seconds: int = Field(default=15, ge=0)
    otel_exporter_otlp_endpoint: str | None = None
    otel_exporter_otlp_protocol: str = "http/protobuf"
    otel_sdk_disabled: bool = False

    @field_validator("auth_algorithms", "health_dependency_urls", mode="before")
    @classmethod
    def _comma_list(cls, value: object) -> object:
        return _split(value)

    @field_validator("auth_algorithms")
    @classmethod
    def _asymmetric_only(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("at least one algorithm is required")
        unsupported = [alg for alg in value if alg not in ASYMMETRIC_ALGORITHMS]
        if unsupported:
            raise ValueError(f"unsupported algorithms {unsupported}; use asymmetric ones such as RS256 or ES256")
        return value

    @field_validator("health_dependency_urls")
    @classmethod
    def _http_urls(cls, value: list[str]) -> list[str]:
        for url in value:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise ValueError(f"'{url}' is not an http or https URL")
        return value

    @field_validator("log_level")
    @classmethod
    def _log_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in LOG_LEVELS:
            raise ValueError(f"use one of {sorted(LOG_LEVELS)}")
        return "WARNING" if level == "WARN" else level

    @field_validator("otel_exporter_otlp_protocol")
    @classmethod
    def _http_protobuf_only(cls, value: str) -> str:
        if value != "http/protobuf":
            raise ValueError("only http/protobuf is supported")
        return value

    @field_validator("oidc_issuer", "oidc_jwks_url", "otel_exporter_otlp_endpoint", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def _identity_required_with_auth(self) -> Self:
        if not self.auth_enabled:
            return self
        missing: list[InitErrorDetails] = [
            InitErrorDetails(
                type=PydanticCustomError("required_with_auth", "required when AUTH_ENABLED is true"),
                loc=(field,),
                input=None,
            )
            for field in ("oidc_issuer", "oidc_audience")
            if not getattr(self, field)
        ]
        if missing:
            raise ValidationError.from_exception_data(type(self).__name__, missing)
        return self


def env_name(location: tuple[Any, ...]) -> str:
    """Map a validation error location to the environment variable it came from."""
    return str(location[0]).upper() if location else "SETTINGS"
