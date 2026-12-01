"""The shared outbound HTTP client: one per app, created and closed by the lifespan."""

import httpx
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.trace import TracerProvider

#: Every outbound request times out after this many seconds unless the caller sets a shorter timeout.
DEFAULT_TIMEOUT_SECONDS = 5.0


class HttpClients:
    """Holds the shared client so that components built before startup can use it afterwards."""

    def __init__(self, tracer_provider: TracerProvider | None = None) -> None:
        self._tracer_provider = tracer_provider
        self._client: httpx.AsyncClient | None = None

    @property
    def client(self) -> httpx.AsyncClient:
        """The shared client; available between lifespan startup and shutdown."""
        if self._client is None:
            raise RuntimeError("the shared HTTP client is only available while the app is running")
        return self._client

    def start(self) -> httpx.AsyncClient:
        """Create the shared client, traced when a tracer provider is configured."""
        client = httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_SECONDS, follow_redirects=False)
        if self._tracer_provider is not None:
            HTTPXClientInstrumentor.instrument_client(client, tracer_provider=self._tracer_provider)
        self._client = client
        return client

    async def close(self) -> None:
        """Close the shared client and release its connections."""
        if self._client is not None:
            await self._client.aclose()
