"""Tests for the settings model and the fail-fast entry point."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from pydantic_settings import SettingsError

from app import DISTRIBUTION
from app.__main__ import load_settings, settings_errors
from app.settings import Settings
from tests.support.repository import pyproject

ANONYMOUS = {"AUTH_ENABLED": "false"}


def run_entry_point(tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run `python -m app` with only the given variables, outside the repository."""
    base = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "SYSTEMROOT")}
    return subprocess.run(
        [sys.executable, "-m", "app"], cwd=tmp_path, env={**base, **env}, capture_output=True, text=True, timeout=30
    )


@pytest.mark.parametrize(
    ("env", "named"),
    [
        ({**ANONYMOUS, "PORT": "not-a-number"}, "PORT"),
        ({"AUTH_ENABLED": "true", "OIDC_AUDIENCE": "x"}, "OIDC_ISSUER"),
        ({**ANONYMOUS, "OTEL_EXPORTER_OTLP_PROTOCOL": "grpc"}, "OTEL_EXPORTER_OTLP_PROTOCOL"),
        ({**ANONYMOUS, "AUTH_ALGORITHMS": "RS256,none"}, "AUTH_ALGORITHMS"),
        ({**ANONYMOUS, "HEALTH_DEPENDENCY_URLS": "ftp://a.test"}, "HEALTH_DEPENDENCY_URLS"),
        ({**ANONYMOUS, "PORT": "70000"}, "PORT"),
    ],
)
def test_should_refuse_to_start_and_name_the_variable(tmp_path: Path, env: dict[str, str], named: str) -> None:
    # given an invalid or missing setting / when the service starts
    result = run_entry_point(tmp_path, **env)
    # then it exits 2, names the variable and prints no traceback
    assert result.returncode == 2, result.stderr
    assert f"invalid setting {named}:" in result.stderr, result.stderr
    assert "Traceback" not in result.stderr, "no traceback should be printed"


def test_should_name_both_missing_identity_settings(tmp_path: Path) -> None:
    result = run_entry_point(tmp_path, AUTH_ENABLED="true")
    assert "invalid setting OIDC_ISSUER:" in result.stderr, result.stderr
    assert "invalid setting OIDC_AUDIENCE:" in result.stderr, result.stderr


def test_should_report_an_unparsable_value_by_name() -> None:
    error = SettingsError('error parsing value for field "auth_algorithms" from source "EnvSettingsSource"')
    assert settings_errors(error) == ["invalid setting AUTH_ALGORITHMS: the value cannot be parsed"]


def test_should_report_an_unknown_settings_error_generically() -> None:
    assert settings_errors(SettingsError("boom")) == ["invalid setting SETTINGS: the value cannot be parsed"]


def test_should_return_nothing_from_load_settings_on_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PORT", "x")
    assert load_settings() is None, "invalid settings load as None"
    assert "invalid setting PORT" in capsys.readouterr().err, "the problem is printed"


def test_should_read_comma_separated_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.setenv("AUTH_ALGORITHMS", "RS256, ES256")
    monkeypatch.setenv("HEALTH_DEPENDENCY_URLS", "http://a.test/health,http://b.test/health,")
    settings = Settings()
    assert settings.auth_algorithms == ["RS256", "ES256"], "two algorithms"
    assert settings.health_dependency_urls == ["http://a.test/health", "http://b.test/health"], "two URLs"


def test_should_read_a_local_env_file(tmp_path: Path) -> None:
    # given a .env file in the working directory (the autouse fixture moved us to tmp_path)
    (tmp_path / ".env").write_text("AUTH_ENABLED=false\nPORT=9090\n")
    settings = Settings()
    assert settings.port == 9090, ".env values are read"
    assert settings.auth_enabled is False, ".env values are read"


def test_should_default_identity_from_the_distribution() -> None:
    settings = Settings(auth_enabled=False)
    assert settings.app_name == DISTRIBUTION, "APP_NAME defaults to the distribution name"
    assert settings.app_description == pyproject()["project"]["description"], "APP_DESCRIPTION is the Summary"


def test_should_require_identity_settings_with_auth() -> None:
    with pytest.raises(ValidationError) as caught:
        Settings(auth_enabled=True, oidc_issuer=None, oidc_audience="aud")
    assert caught.value.errors()[0]["loc"] == ("oidc_issuer",), "the error names oidc_issuer"


def test_should_normalise_the_log_level() -> None:
    assert Settings(auth_enabled=False, log_level="warn").log_level == "WARNING", "WARN is WARNING"
    with pytest.raises(ValidationError):
        Settings(auth_enabled=False, log_level="LOUD")


def test_should_treat_a_blank_endpoint_as_unset() -> None:
    assert Settings(auth_enabled=False, otel_exporter_otlp_endpoint=" ").otel_exporter_otlp_endpoint is None
