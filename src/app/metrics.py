"""Prometheus metrics with bounded labels, served at `/metrics`."""

from fastapi import FastAPI, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    GCCollector,
    Histogram,
    PlatformCollector,
    ProcessCollector,
    generate_latest,
)

from app.settings import Settings

#: Methods that keep their own label value; everything else is `_OTHER`, like FastAPI's telemetry.
STANDARD_METHODS = frozenset({"CONNECT", "DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT", "QUERY", "TRACE"})
#: The route label for paths that match no route.
UNMATCHED = "unmatched"


def method_label(method: str) -> str:
    """Bound the method label to the standard methods plus `_OTHER`."""
    return method if method in STANDARD_METHODS else "_OTHER"


class HttpMetrics:
    """A per-app registry with the HTTP request metrics and build info."""

    def __init__(self, settings: Settings) -> None:
        self.registry = CollectorRegistry()
        ProcessCollector(registry=self.registry)
        PlatformCollector(registry=self.registry)
        GCCollector(registry=self.registry)
        self.requests = Counter(
            "http_requests",
            "HTTP requests by method, route template and status code.",
            ["method", "route", "status"],
            registry=self.registry,
        )
        self.duration = Histogram(
            "http_request_duration_seconds",
            "HTTP request duration by method and route template.",
            ["method", "route"],
            registry=self.registry,
        )
        self.build_info = Gauge(
            "app_build_info",
            "Build metadata of the running service; always 1.",
            ["version", "revision"],
            registry=self.registry,
        )
        self.build_info.labels(version=settings.build_version, revision=settings.build_sha).set(1)

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        """Count one request and record its duration."""
        self.requests.labels(method=method, route=route, status=str(status)).inc()
        self.duration.labels(method=method, route=route).observe(seconds)

    def install(self, app: FastAPI) -> None:
        """Serve the registry at `/metrics`."""

        async def metrics(request: Request) -> Response:
            return Response(generate_latest(self.registry), media_type=CONTENT_TYPE_LATEST)

        app.add_api_route(
            "/metrics",
            metrics,
            methods=["GET"],
            response_class=Response,
            tags=["operations"],
            summary="Prometheus metrics",
            responses={200: {"description": "Metrics in the Prometheus text format.", "content": {"text/plain": {}}}},
        )
