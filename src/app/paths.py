"""The operational paths: anonymous, untraced, uncounted and never fault-injected."""

from collections.abc import MutableMapping
from typing import Any

OPERATIONAL_PATHS = frozenset(
    {"/health", "/health/liveness", "/metrics", "/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}
)


def is_operational(scope: MutableMapping[str, Any]) -> bool:
    """Return whether the request path is exactly an operational path (no prefixes, no normalisation)."""
    return scope.get("path") in OPERATIONAL_PATHS
