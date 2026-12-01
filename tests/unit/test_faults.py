"""Tests for deterministic fault injection."""

import json

import pytest
import respx
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families

from app.main import create_app
from tests.support.apps import anonymous_settings, wide_events
from tests.support.tokens import AUDIENCE, ISSUER, JWKS_URL, RSA_KEY, jwks, mint


def test_should_fail_exactly_every_second_request(capsys: pytest.CaptureFixture[str]) -> None:
    settings = anonymous_settings(
        auth_enabled=True, oidc_issuer=ISSUER, oidc_audience=AUDIENCE, oidc_jwks_url=JWKS_URL, fault_every=2
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.get(JWKS_URL).respond(json=jwks(RSA_KEY))
        with TestClient(create_app(settings), headers={"Authorization": f"Bearer {mint()}"}) as client:
            capsys.readouterr()
            codes = [client.get("/greetings/alice").status_code for _ in range(4)]
            metrics = client.get("/metrics").text
    assert codes == [200, 500, 200, 500], "the 2nd and 4th requests fail"
    events = wide_events(capsys.readouterr().out)
    assert [e.get("error.code") for e in events] == [None, "FAULT_INJECTED", None, "FAULT_INJECTED"], "error.code"
    assert [e["success"] for e in events] == [True, False, True, False], "injected faults are failures"
    counts = {
        (s.labels["route"], s.labels["status"]): s.value
        for family in text_string_to_metric_families(metrics)
        for s in family.samples
        if s.name == "http_requests_total"
    }
    assert counts[("/greetings/{name}", "500")] == 2, "two 500s are counted"


def test_should_not_count_unauthenticated_requests() -> None:
    settings = anonymous_settings(
        auth_enabled=True, oidc_issuer=ISSUER, oidc_audience=AUDIENCE, oidc_jwks_url=JWKS_URL, fault_every=1
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.get(JWKS_URL).respond(json=jwks(RSA_KEY))
        with TestClient(create_app(settings)) as client:
            assert client.get("/greetings/alice").status_code == 401, "rejected before the injector"


def test_should_leave_probes_alone() -> None:
    with TestClient(create_app(anonymous_settings(fault_every=1))) as client:
        assert client.get("/health/liveness").status_code == 200, "liveness is never faulted"
        assert client.get("/health").status_code == 200, "health is never faulted"


def test_should_warn_at_startup_and_in_health(capsys: pytest.CaptureFixture[str]) -> None:
    with TestClient(create_app(anonymous_settings(fault_every=3))) as client:
        checks = {c["name"]: c["status"] for c in client.get("/health").json()["checks"]}
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert any(line["level"] == "WARN" and "fault injection" in line["message"] for line in lines), "startup WARN"
    assert checks["fault-injection"] == "WARN", "the health check warns"
