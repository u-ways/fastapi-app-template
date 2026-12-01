"""Health checks: a small protocol, concurrent evaluation under a time budget, and the built-in checks."""

import asyncio
import logging
import time
from collections.abc import Callable, Sequence
from typing import Protocol
from urllib.parse import urlsplit

import httpx
from opentelemetry.instrumentation.utils import suppress_http_instrumentation

from app.clients import HttpClients
from app.health.models import SEVERITY, Check, Status

logger = logging.getLogger(__name__)

#: Each check gets this many seconds; a slower or failing check counts as DOWN.
CHECK_BUDGET_SECONDS = 2.0


class HealthCheck(Protocol):
    """A health check: a stable name, a description and an async status."""

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    async def check(self) -> Status: ...


async def _evaluate(check: HealthCheck) -> Check:
    try:
        async with asyncio.timeout(CHECK_BUDGET_SECONDS):
            status = await check.check()
    except Exception:
        logger.warning("health check %s failed or timed out", check.name, exc_info=True)
        status = Status.DOWN
    return Check(name=check.name, description=check.description, status=status)


async def run_checks(checks: Sequence[HealthCheck]) -> list[Check]:
    """Run every check concurrently, each within its budget."""
    return list(await asyncio.gather(*(_evaluate(check) for check in checks)))


def overall_status(checks: Sequence[Check]) -> Status:
    """Return the worst status, ranked DOWN > WARN > UP; UP when there are no checks."""
    return max((check.status for check in checks), key=SEVERITY.__getitem__, default=Status.UP)


class AuthenticationCheck:
    """Reports WARN while bearer authentication is disabled."""

    name = "authentication"
    description = "Bearer authentication is enabled"

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    async def check(self) -> Status:
        return Status.UP if self.enabled else Status.WARN


class FaultInjectionCheck:
    """Reports WARN while deterministic fault injection is enabled."""

    name = "fault-injection"
    description = "Fault injection is off"

    def __init__(self, every: int) -> None:
        self.every = every

    async def check(self) -> Status:
        return Status.WARN if self.every > 0 else Status.UP


class HttpDependencyCheck:
    """GETs a dependency URL: 2xx or 3xx within 1.5 seconds is UP, anything else WARN. Cached for 10 seconds."""

    timeout_seconds = 1.5
    cache_seconds = 10.0

    def __init__(self, url: str, clients: HttpClients, clock: Callable[[], float] = time.monotonic) -> None:
        parts = urlsplit(url)
        self.url = url
        self.name = f"dependency:{parts.hostname}{f':{parts.port}' if parts.port else ''}{parts.path}"
        self.description = f"GET {parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path} answers 2xx or 3xx"
        self._clients = clients
        self._clock = clock
        self._lock = asyncio.Lock()
        self._cached: tuple[float, Status] | None = None

    async def check(self) -> Status:
        async with self._lock:
            now = self._clock()
            if self._cached is not None and now - self._cached[0] < self.cache_seconds:
                return self._cached[1]
            status = await self._probe()
            self._cached = (now, status)
            return status

    async def _probe(self) -> Status:
        try:
            # Health traffic is not traced: no client span and no traceparent on the probe.
            with suppress_http_instrumentation():
                response = await self._clients.client.get(self.url, timeout=self.timeout_seconds)
        except httpx.HTTPError:
            return Status.WARN
        return Status.UP if 200 <= response.status_code < 400 else Status.WARN
