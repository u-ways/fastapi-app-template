"""Tests for the Prometheus metrics and their bounded labels."""

import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families

from app.main import create_app
from tests.support.apps import anonymous_settings


def samples(client: TestClient, name: str) -> list[tuple[dict[str, str], float]]:
    text = client.get("/metrics").text
    return [
        (sample.labels, sample.value)
        for family in text_string_to_metric_families(text)
        for sample in family.samples
        if sample.name == name
    ]


def requests_total(client: TestClient) -> dict[tuple[str, str, str], float]:
    return {(s["method"], s["route"], s["status"]): v for s, v in samples(client, "http_requests_total")}


def with_failing_route(app: FastAPI) -> FastAPI:
    async def boom() -> None:
        raise RuntimeError("boom")

    app.add_api_route("/boom", boom, methods=["GET"])
    return app


def test_should_count_requests_by_route_template() -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        client.get("/greetings/alice")
        client.get("/greetings/bob")
        counts = requests_total(client)
    assert counts[("GET", "/greetings/{name}", "200")] == 2, "both requests share the route template"


def test_should_record_durations_by_route() -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        client.get("/greetings/alice")
        counts = {(s["method"], s["route"]): v for s, v in samples(client, "http_request_duration_seconds_count")}
    assert counts[("GET", "/greetings/{name}")] == 1, "the duration histogram is labelled by route"


def test_should_bound_unmatched_paths() -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        for _ in range(100):
            client.get(f"/{uuid.uuid4()}")
        routes = {route for (_, route, _) in requests_total(client)}
    assert routes == {"unmatched"}, "100 unknown paths share one series"


def test_should_bound_unknown_methods() -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        client.request("FOO", "/greetings/alice")
        client.request("BAR", "/greetings/alice")
        methods = {method for (method, _, _) in requests_total(client)}
    assert methods == {"_OTHER"}, "FOO and BAR share the _OTHER label"


def test_should_not_count_operational_paths() -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        for path in ("/health", "/health/liveness", "/metrics", "/docs", "/redoc", "/openapi.json"):
            client.get(path)
        assert requests_total(client) == {}, "operational requests are not counted"


def test_should_count_server_errors() -> None:
    with TestClient(with_failing_route(create_app(anonymous_settings())), raise_server_exceptions=False) as client:
        client.get("/boom")
        counts = requests_total(client)
    assert counts[("GET", "/boom", "500")] == 1, "a 500 is counted for its route"


def test_should_expose_build_info() -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        ((labels, value),) = samples(client, "app_build_info")
    assert labels == {"version": "1.2.3", "revision": "a" * 40}, "build info carries version and revision"
    assert value == 1, "build info is always 1"


def test_should_hide_metrics_when_disabled() -> None:
    with TestClient(create_app(anonymous_settings(metrics_enabled=False))) as client:
        client.get("/greetings/alice")
        assert client.get("/metrics").status_code == 404, "METRICS_ENABLED=false removes /metrics"
