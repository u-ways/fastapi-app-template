"""Tests for the wide event: one structured log line per request."""

from collections.abc import Iterator
from typing import Any

import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.context import add_fields
from app.main import create_app
from tests.support.apps import anonymous_settings, wide_events
from tests.support.tokens import AUDIENCE, ISSUER, JWKS_URL, RSA_KEY, jwks, mint

REQUIRED = (
    "http.method",
    "http.path",
    "http.route",
    "http.status_code",
    "http.status_class",
    "duration_ms",
    "success",
    "client.ip",
    "trace.id",
    "span.id",
)


def with_failing_route(app: FastAPI, message: str = "kaboom") -> FastAPI:
    async def boom() -> None:
        raise RuntimeError(message)

    app.add_api_route("/boom", boom, methods=["GET"])
    return app


@pytest.fixture
def secured() -> Iterator[TestClient]:
    settings = anonymous_settings(auth_enabled=True, oidc_issuer=ISSUER, oidc_audience=AUDIENCE, oidc_jwks_url=JWKS_URL)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(JWKS_URL).respond(json=jwks(RSA_KEY))
        with TestClient(with_failing_route(create_app(settings)), raise_server_exceptions=False) as client:
            yield client


def only_event(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    events = wide_events(capsys.readouterr().out)
    assert len(events) == 1, f"exactly one wide event, got {len(events)}"
    return events[0]


def test_should_write_one_event_with_the_required_fields(
    secured: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    secured.get("/greetings/alice", headers={"Authorization": f"Bearer {mint()}"})
    event = only_event(capsys)
    for field in REQUIRED:
        assert field in event, f"the wide event has {field}"
    assert event["message"] == "GET /greetings/alice -> 200", "the message is METHOD path -> status"
    assert event["level"] == "INFO", "2xx is INFO"
    assert event["http.route"] == "/greetings/{name}", "the route template"
    assert event["http.status_class"] == "2xx", "the status class"
    assert event["success"] is True, "200 is a success"
    assert event["user.id"] == "client-a", "user.id is the token's sub"
    assert event["feature"] == "greetings", "the demo sets feature"
    assert event["operation"] == "get-greeting", "the demo sets operation"


def test_should_log_a_rejected_request_at_warn(secured: TestClient, capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()
    secured.get("/greetings/alice")
    event = only_event(capsys)
    assert event["http.status_code"] == 401, "the 401 is logged"
    assert event["level"] == "WARN", "4xx is WARN"
    assert event["http.route"] == "/greetings/{name}", "the route is matched even before routing"
    assert event["success"] is False, "401 is not a success"


def test_should_mark_a_404_as_unsuccessful(capsys: pytest.CaptureFixture[str]) -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        capsys.readouterr()
        client.get("/nowhere")
    event = only_event(capsys)
    assert event["success"] is False, "404 is not a success"
    assert event["http.route"] == "unmatched", "unknown paths are unmatched"
    assert "trace.id" in event, "trace.id is set"
    assert "span.id" in event, "span.id is set"


def test_should_log_an_unhandled_exception_at_error(secured: TestClient, capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()
    response = secured.get("/boom", headers={"Authorization": f"Bearer {mint()}"})
    event = only_event(capsys)
    assert response.status_code == 500, "an unhandled exception is 500"
    assert event["level"] == "ERROR", "5xx is ERROR"
    assert event["exception.class"] == "RuntimeError", "exception.class names the exception"
    assert event["error.message"] == "kaboom", "error.message holds the message"


def test_should_truncate_the_error_message(capsys: pytest.CaptureFixture[str]) -> None:
    app = with_failing_route(create_app(anonymous_settings()), "x" * 1000)
    with TestClient(app, raise_server_exceptions=False) as client:
        capsys.readouterr()
        client.get("/boom")
    assert len(only_event(capsys)["error.message"]) == 500, "error.message is truncated to 500 characters"


def test_should_stay_silent_for_excluded_paths(capsys: pytest.CaptureFixture[str]) -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        capsys.readouterr()
        for path in ("/health", "/health/liveness", "/metrics", "/docs", "/redoc", "/openapi.json"):
            client.get(path)
    assert wide_events(capsys.readouterr().out) == [], "operational paths write no wide event"


def test_should_never_log_tokens_or_query_values(secured: TestClient, capsys: pytest.CaptureFixture[str]) -> None:
    token = mint()
    capsys.readouterr()
    secured.get("/greetings/alice?secret=xyz", headers={"Authorization": f"Bearer {token}"})
    output = capsys.readouterr().out
    assert token not in output, "the token is never logged"
    assert "xyz" not in output, "query values are never logged"
    assert wide_events(output)[0]["http.path"] == "/greetings/alice", "the path is logged without the query"


def test_should_record_the_create_operation(secured: TestClient, capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()
    secured.post("/greetings", json={"name": "Ada"}, headers={"Authorization": f"Bearer {mint()}"})
    event = only_event(capsys)
    assert (event["feature"], event["operation"]) == ("greetings", "create-greeting"), "the demo enrichment"
    assert event["http.status_code"] == 201, "201 Created"


def test_should_refuse_unknown_enrichment_fields() -> None:
    with pytest.raises(ValueError, match="not allowed"):
        add_fields({"password": "x"})


def test_should_ignore_enrichment_outside_a_request() -> None:
    add_fields({"business.order_id": "o-1"})
