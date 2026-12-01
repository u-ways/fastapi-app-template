"""Wide events, trace context, OTLP export and forwarded headers, seen from outside."""

import base64
import secrets
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.resource.v1.resource_pb2 import Resource

from tests.support.stack import Service, Stack


def wait_for_event(service: Service, predicate: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        for event in service.wide_events():
            if predicate(event):
                return event
        time.sleep(0.2)
    raise AssertionError("no matching wide event was logged")


def test_should_write_a_wide_event_for_each_request(service: Service, token: str) -> None:
    name = uuid.uuid4().hex
    httpx.get(f"{service.base_url}/greetings/{name}", headers={"Authorization": f"Bearer {token}"})
    event = wait_for_event(service, lambda e: e["http.path"] == f"/greetings/{name}")
    assert event["http.route"] == "/greetings/{name}", "the route template"
    assert event["http.status_code"] == 200, "the status"
    assert event["success"] is True, "a success"
    assert event["user.id"] == "local-dev", "the token's sub"
    assert event["level"] == "INFO", "INFO for 2xx"
    assert event["service.name"] == "fastapi-app-template", "the service name"


def test_should_map_the_callers_trace_to_the_wide_event(service: Service, token: str) -> None:
    trace_id = secrets.token_hex(16)
    response = httpx.get(
        f"{service.base_url}/greetings/trace",
        headers={"Authorization": f"Bearer {token}", "traceparent": f"00-{trace_id}-b7ad6b7169203331-01"},
    )
    assert response.headers["traceresponse"].startswith(f"00-{trace_id}-"), "traceresponse carries the trace"
    event = wait_for_event(service, lambda e: e.get("trace.id") == trace_id)
    assert event["http.path"] == "/greetings/trace", "the wide event carries the caller's trace id"


def service_names(resource: Resource) -> set[str]:
    return {a.value.string_value for a in resource.attributes if a.key == "service.name"}


def test_should_export_spans_logs_and_metrics_over_otlp(service: Service, stack: Stack, token: str) -> None:
    httpx.get(f"{service.base_url}/greetings/otlp", headers={"Authorization": f"Bearer {token}"})
    deadline = time.monotonic() + 30
    found: dict[str, bool] = {"traces": False, "logs": False, "metrics": False}
    while time.monotonic() < deadline and not all(found.values()):
        records = stack.records()
        for body in records["/v1/traces"]:
            traces = ExportTraceServiceRequest.FromString(base64.b64decode(body))
            for resource_spans in traces.resource_spans:
                names = {s.name for scope in resource_spans.scope_spans for s in scope.spans}
                if "fastapi-app-template" in service_names(resource_spans.resource) and names:
                    found["traces"] = True
        for body in records["/v1/logs"]:
            logs = ExportLogsServiceRequest.FromString(base64.b64decode(body))
            for resource_logs in logs.resource_logs:
                count = sum(len(scope.log_records) for scope in resource_logs.scope_logs)
                if "fastapi-app-template" in service_names(resource_logs.resource) and count:
                    found["logs"] = True
        for body in records["/v1/metrics"]:
            metrics = ExportMetricsServiceRequest.FromString(base64.b64decode(body))
            for resource_metrics in metrics.resource_metrics:
                names = {m.name for scope in resource_metrics.scope_metrics for m in scope.metrics}
                if "fastapi-app-template" in service_names(resource_metrics.resource) and (
                    "http.server.request.duration" in names
                ):
                    found["metrics"] = True
        time.sleep(1)
    assert found == {"traces": True, "logs": True, "metrics": True}, f"OTLP export received: {found}"


@pytest.mark.process_only
def test_should_ignore_forwarded_headers_from_untrusted_peers(
    start_service: Callable[..., Service], token: str
) -> None:
    untrusting = start_service(FORWARDED_ALLOW_IPS="192.0.2.1")
    httpx.get(
        f"{untrusting.base_url}/greetings/forwarded",
        headers={"Authorization": f"Bearer {token}", "X-Forwarded-For": "203.0.113.9"},
    )
    event = wait_for_event(untrusting, lambda e: e["http.path"] == "/greetings/forwarded")
    assert event["client.ip"] == "127.0.0.1", "an untrusted peer's X-Forwarded-For is ignored"


@pytest.mark.process_only
def test_should_honour_forwarded_headers_from_the_default_proxy(service: Service, token: str) -> None:
    httpx.get(
        f"{service.base_url}/greetings/proxied",
        headers={"Authorization": f"Bearer {token}", "X-Forwarded-For": "203.0.113.9"},
    )
    event = wait_for_event(service, lambda e: e["http.path"] == "/greetings/proxied")
    assert event["client.ip"] == "203.0.113.9", "127.0.0.1 is trusted by default"
