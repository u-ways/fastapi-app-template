"""The per-request wide event: one structured log line per request, enriched by handlers."""

from collections.abc import Mapping
from contextvars import ContextVar
from typing import Any

_ALLOWED = frozenset({"feature", "operation", "error.code", "error.message", "user.id"})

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
