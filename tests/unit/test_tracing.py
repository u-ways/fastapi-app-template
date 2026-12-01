"""Tests for tracing: trace context, one server span per request, exclusions and outbound propagation."""

import logging

import pytest
import respx
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from app.main import create_app
from app.paths import OPERATIONAL_PATHS
from app.telemetry import configure_telemetry
from tests.support.apps import anonymous_settings
from tests.support.telemetry import traced_app

TRACE_ID = "0af7651916cd43dd8448eb211c80319c"
TRACEPARENT = f"00-{TRACE_ID}-b7ad6b7169203331-01"
UPSTREAM = "http://upstream.test/resource"


def test_should_continue_the_callers_trace() -> None:
    traced = traced_app(anonymous_settings())
    with TestClient(traced.app) as client:
        response = client.get("/greetings/alice", headers={"traceparent": TRACEPARENT})
    (span,) = traced.server_spans()
    assert format(span.context.trace_id, "032x") == TRACE_ID, "the server span continues the caller's trace"
    assert response.headers["traceresponse"].startswith(f"00-{TRACE_ID}-"), "traceresponse carries the trace id"


def test_should_record_exactly_one_server_span_with_the_route() -> None:
    traced = traced_app(anonymous_settings())
    with TestClient(traced.app) as client:
        response = client.get("/greetings/alice")
    spans = traced.server_spans()
    assert len(spans) == 1, f"one server span, got {[s.name for s in spans]}"
    assert spans[0].attributes is not None
    assert spans[0].attributes["http.route"] == "/greetings/{name}", "the span carries the route template"
    assert "traceresponse" in response.headers, "a new trace is returned to the caller"


@pytest.mark.parametrize("path", sorted(OPERATIONAL_PATHS))
def test_should_not_trace_operational_paths(path: str) -> None:
    traced = traced_app(anonymous_settings())
    with TestClient(traced.app) as client:
        client.get(path)
        if path == "/health":
            client.head(path)
    assert traced.spans.get_finished_spans() == (), f"{path} produces no span of any kind"


def test_should_propagate_trace_context_on_the_shared_client() -> None:
    traced = traced_app(anonymous_settings())
    with respx.mock(assert_all_called=True) as mock, TestClient(traced.app) as client:
        route = mock.get(UPSTREAM).respond(200)
        provider = traced.app.state.telemetry.tracer_provider

        async def call() -> str:
            with provider.get_tracer("test").start_as_current_span("manual") as span:
                await traced.app.state.clients.client.get(UPSTREAM)
                return format(span.get_span_context().trace_id, "032x")

        assert client.portal is not None, "the client runs inside its lifespan"
        trace_id = client.portal.call(call)
    assert trace_id in route.calls.last.request.headers["traceparent"], "the outbound call carries traceparent"


def test_should_not_trace_health_dependency_probes() -> None:
    traced = traced_app(anonymous_settings(health_dependency_urls=[UPSTREAM]))
    with respx.mock(assert_all_called=True) as mock, TestClient(traced.app) as client:
        route = mock.get(UPSTREAM).respond(200)
        client.get("/health")
    assert "traceparent" not in route.calls.last.request.headers, "the probe sends no traceparent"
    assert traced.spans.get_finished_spans() == (), "the probe creates no span"


def test_should_configure_no_exporters_without_an_endpoint() -> None:
    telemetry = configure_telemetry(anonymous_settings())
    assert telemetry.tracer_provider is not None, "trace context stays active"
    processors = telemetry.tracer_provider._active_span_processor._span_processors
    assert processors == (), "no span exporter without an endpoint"
    assert telemetry.meter_provider is None, "no OTLP metrics without an endpoint"
    assert telemetry.logger_provider is None, "no OTLP logs without an endpoint"


def test_should_export_over_otlp_http_with_an_endpoint() -> None:
    telemetry = configure_telemetry(anonymous_settings(otel_exporter_otlp_endpoint="http://127.0.0.1:9/"))
    try:
        assert telemetry.tracer_provider is not None
        (processor,) = telemetry.tracer_provider._active_span_processor._span_processors
        assert isinstance(processor, BatchSpanProcessor), "spans are batched"
        assert telemetry.meter_provider is not None, "metrics are exported"
        assert telemetry.logger_provider is not None, "logs are exported"
        assert telemetry.log_handler is not None, "the root logger is bridged"
    finally:
        assert telemetry.log_handler is not None
        logging.getLogger().removeHandler(telemetry.log_handler)


def test_should_configure_nothing_when_the_sdk_is_disabled() -> None:
    settings = anonymous_settings(otel_sdk_disabled=True)
    telemetry = configure_telemetry(settings)
    assert not telemetry.enabled, "telemetry is off"
    assert telemetry.tracer_provider is None, "no tracer provider"
    assert telemetry.fastapi_config()["tracing"] is False, "FastAPI tracing is off"
    with TestClient(create_app(settings)) as client:
        response = client.get("/greetings/alice")
    assert "traceresponse" not in response.headers, "no trace context at all"


def test_should_honour_otel_service_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_SERVICE_NAME", "renamed")
    telemetry = configure_telemetry(anonymous_settings())
    assert telemetry.service_name == "renamed", "OTEL_SERVICE_NAME overrides APP_NAME"
    assert telemetry.tracer_provider is not None
    assert telemetry.tracer_provider.resource.attributes["service.name"] == "renamed", "in the resource too"
