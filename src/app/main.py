"""The application factory: `create_app(settings)` wires settings, logging, the shared client and routes."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response

from app.clients import HttpClients
from app.logs import configure_logging
from app.settings import Settings

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application from settings (read from the environment when omitted)."""
    settings = settings or Settings()
    configure_logging(settings.log_level, settings.app_name, settings.build_version)
    clients = HttpClients()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        clients.start()
        if not settings.auth_enabled:
            logger.warning("authentication is disabled (AUTH_ENABLED=false): every route is anonymous")
        try:
            yield
        finally:
            await clients.close()

    app = FastAPI(
        title=settings.app_name,
        description=settings.app_description,
        version=settings.build_version,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.clients = clients

    @app.get("/health/liveness", include_in_schema=False)
    async def liveness() -> Response:
        return Response(status_code=200)

    return app
