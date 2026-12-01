"""The per-request wide event: one structured log line per request, enriched by handlers."""

import logging
from collections.abc import Mapping
from contextvars import ContextVar
from time import perf_counter
from types import TracebackType
from typing import Any

from fastapi.routing import iter_route_contexts
from opentelemetry import trace
from starlette.datastructures import MutableHeaders
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.metrics import UNMATCHED, HttpMetrics, method_label
from app.paths import is_operational

logger = logging.getLogger("app.wide_event")

_ALLOWED = frozenset({"feature", "operation", "error.code", "error.message", "user.id"})
MAX_ERROR_MESSAGE = 500

_event: ContextVar[dict[str, Any] | None] = ContextVar("wide_event", default=None)


def _allowed(key: str) -> bool:
    return key in _ALLOWED or key.startswith("business.")


def add_fields(fields: Mapping[str, Any]) -> None:
    """Add `feature`, `operation`, `business.*`, `error.code` or `user.id` to the current request's event."""
    unknown = sorted(key for key in fields if not _allowed(key))
    if unknown:
        raise ValueError(f"wide event fields {unknown} are not allowed; use feature, operation, business.*, error.code")
    event = _event.get()
    if event is not None:
        event.update(fields)


def current_event() -> dict[str, Any] | None:
    """Return the current request's event fields, or None outside a request."""
    return _event.get()


def route_template(scope: Scope) -> str:
    """The matched route template; matched against the app's routes when a middleware answered first."""
    route = scope.get("route")
    if route is not None and isinstance(getattr(route, "path", None), str):
        return str(route.path)
    routes = getattr(scope.get("app"), "routes", None)
    if routes:
        # iter_route_contexts flattens included routers into the routes they serve.
        for candidate in iter_route_contexts(routes):
            match, _ = candidate.matches(scope)
            if match != Match.NONE and candidate.path:
                return candidate.path
    return UNMATCHED


def _level(status: int) -> int:
    if status >= 500:
        return logging.ERROR
    if status >= 400:
        return logging.WARNING
    return logging.INFO


class RequestContextMiddleware:
    """Opens the wide event, adds `traceresponse`, then records metrics and writes the event (pure ASGI)."""

    def __init__(self, app: ASGIApp, metrics: HttpMetrics | None) -> None:
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or is_operational(scope):
            await self.app(scope, receive, send)
            return
        event: dict[str, Any] = {}
        token = _event.set(event)
        started = perf_counter()
        statuses: list[int] = []

        async def send_with_context(message: Message) -> None:
            if message["type"] == "http.response.start":
                statuses.append(message["status"])
                context = trace.get_current_span().get_span_context()
                if context.is_valid:
                    value = f"00-{context.trace_id:032x}-{context.span_id:016x}-{int(context.trace_flags):02x}"
                    MutableHeaders(scope=message).append("traceresponse", value)
            await send(message)

        error: Exception | None = None
        try:
            await self.app(scope, receive, send_with_context)
        except Exception as exc:
            error = exc
            raise
        finally:
            _event.reset(token)
            self._finish(scope, event, statuses[0] if statuses else 500, perf_counter() - started, error)

    def _finish(
        self, scope: Scope, event: dict[str, Any], status: int, seconds: float, error: Exception | None
    ) -> None:
        method = str(scope.get("method", ""))
        route = route_template(scope)
        if self.metrics is not None:
            self.metrics.observe(method_label(method), route, status, seconds)
        client = scope.get("client")
        fields: dict[str, Any] = {
            "event.type": "wide_event",
            "http.method": method,
            "http.path": scope.get("path", ""),
            "http.route": route,
            "http.status_code": status,
            "http.status_class": f"{status // 100}xx",
            "duration_ms": round(seconds * 1000, 3),
            "client.ip": client[0] if client else None,
            **event,
        }
        exc_info: tuple[type[BaseException], BaseException, TracebackType | None] | None = None
        if error is not None:
            exc_info = (type(error), error, error.__traceback__)
            fields.setdefault("error.message", str(error) or type(error).__name__)
        if "error.message" in fields:
            fields["error.message"] = str(fields["error.message"])[:MAX_ERROR_MESSAGE]
        fields["success"] = status < 400 and "error.code" not in fields
        logger.log(_level(status), "%s %s -> %s", method, fields["http.path"], status, extra=fields, exc_info=exc_info)
