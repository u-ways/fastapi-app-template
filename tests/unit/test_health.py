"""Tests for the health contract: status aggregation, the check budget, HEAD and liveness."""

import time

import pytest
from fastapi.testclient import TestClient

from app.health.models import Status
from app.main import create_app
from tests.support.apps import StaticCheck, anonymous_settings


def client_with(*checks: StaticCheck, **settings: object) -> TestClient:
    app = create_app(anonymous_settings(**settings))
    app.state.health_checks = list(checks)
    return TestClient(app)


def test_should_report_up_with_version_and_build_metadata() -> None:
    with client_with(StaticCheck("a"), StaticCheck("b")) as client:
        response = client.get("/health")
    body = response.json()
    assert response.status_code == 200, "UP answers 200"
    assert body["status"] == "UP", "every check is UP"
    assert body["version"] == "1.2.3", "version is BUILD_VERSION"
    assert body["metadata"] == {"buildSha": "a" * 40, "buildDate": "2026-12-01T00:00:00Z"}, "build metadata"
    assert [c["name"] for c in body["checks"]] == ["a", "b"], "every check is listed"


def test_should_report_warn_with_200() -> None:
    with client_with(StaticCheck("a"), StaticCheck("b", Status.WARN)) as client:
        response = client.get("/health")
    assert response.status_code == 200, "WARN still answers 200"
    assert response.json()["status"] == "WARN", "the worst status is WARN"
    assert response.json()["checks"][1]["status"] == "WARN", "the warning check is listed as WARN"


def test_should_report_down_with_503() -> None:
    with client_with(StaticCheck("a", Status.DOWN)) as client:
        response = client.get("/health")
    assert response.status_code == 503, "DOWN answers 503"
    assert response.json()["status"] == "DOWN", "the status is DOWN"


def test_should_take_the_worst_status() -> None:
    checks = (StaticCheck("a"), StaticCheck("b", Status.WARN), StaticCheck("c", Status.DOWN))
    with client_with(*checks) as client:
        assert client.get("/health").json()["status"] == "DOWN", "DOWN > WARN > UP"


def test_should_be_up_without_checks() -> None:
    with client_with() as client:
        response = client.get("/health")
    assert response.json()["status"] == "UP", "no checks means UP"
    assert response.json()["checks"] == [], "and an empty list"


def test_should_count_an_exception_as_down() -> None:
    with client_with(StaticCheck("broken", error=RuntimeError("boom"))) as client:
        response = client.get("/health")
    assert response.status_code == 503, "a failing check gives 503, not 500"
    assert response.json()["checks"][0]["status"] == "DOWN", "the failing check is DOWN"


def test_should_answer_within_the_budget_when_a_check_hangs() -> None:
    with client_with(StaticCheck("hangs", hang=True), StaticCheck("fine")) as client:
        started = time.monotonic()
        response = client.get("/health")
        elapsed = time.monotonic() - started
    assert elapsed < 2.5, f"answered in {elapsed:.2f}s"
    assert response.status_code == 503, "the hanging check is DOWN"
    assert response.json()["checks"][0]["status"] == "DOWN", "the hanging check is reported DOWN"


@pytest.mark.parametrize(("status", "code"), [(Status.UP, 200), (Status.WARN, 200), (Status.DOWN, 503)])
def test_should_answer_head_with_the_status_only(status: Status, code: int) -> None:
    with client_with(StaticCheck("a", status)) as client:
        response = client.head("/health")
    assert response.status_code == code, "HEAD returns the GET status code"
    assert response.content == b"", "HEAD has an empty body"


def test_should_answer_liveness_without_running_checks() -> None:
    down = StaticCheck("down", Status.DOWN)
    with client_with(down) as client:
        response = client.get("/health/liveness")
    assert response.status_code == 200, "liveness ignores dependencies"
    assert response.content == b"", "liveness has an empty body"
    assert down.calls == 0, "liveness runs no checks"


def test_should_warn_when_authentication_is_disabled() -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        body = client.get("/health").json()
    assert body["status"] == "WARN", "disabled auth is a warning"
    assert {c["name"]: c["status"] for c in body["checks"]}["authentication"] == "WARN", "auth check WARN"


def test_should_warn_when_fault_injection_is_enabled() -> None:
    with TestClient(create_app(anonymous_settings(fault_every=3))) as client:
        body = client.get("/health").json()
    assert {c["name"]: c["status"] for c in body["checks"]}["fault-injection"] == "WARN", "fault check WARN"


def test_should_be_up_with_auth_and_no_faults() -> None:
    settings = anonymous_settings(auth_enabled=True, oidc_issuer="http://issuer.test", oidc_audience="aud")
    with TestClient(create_app(settings)) as client:
        body = client.get("/health").json()
    assert body["status"] == "UP", "the built-in checks are UP"
