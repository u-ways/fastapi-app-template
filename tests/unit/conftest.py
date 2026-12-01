"""Shared fixtures for the unit tier: a clean environment for every test."""

import logging
import os
from pathlib import Path

import pytest

from app.settings import Settings

#: Environment variables that would leak a developer's configuration into the tests.
SETTING_VARIABLES = (
    *(name.upper() for name in Settings.model_fields),
    "OTEL_SERVICE_NAME",
    "OTEL_RESOURCE_ATTRIBUTES",
    "FASTAPI_OTEL_AUTO_CONFIGURE",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Run each test without inherited settings and outside the repository, so no .env is read."""
    for name in SETTING_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    # The test client (httpx2) logs every URL it calls; that is test output, not the service's logs.
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    assert "AUTH_ENABLED" not in os.environ, "the environment is clean"
