"""The application factory: `create_app(settings)` wires settings, logging, the shared client and routes."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.auth import AuthenticationMiddleware, JwksCache, TokenVerifier, install_security_schema
from app.clients import HttpClients
from app.greetings.router import router as greetings_router
from app.health.checks import AuthenticationCheck, FaultInjectionCheck, HealthCheck, HttpDependencyCheck
from app.health.router import router as health_router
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
    checks: list[HealthCheck] = [
        AuthenticationCheck(settings.auth_enabled),
        FaultInjectionCheck(settings.fault_every),
        *(HttpDependencyCheck(url, clients) for url in settings.health_dependency_urls),
    ]
    app.state.settings = settings
    app.state.clients = clients
    app.state.health_checks = checks
    verifier = TokenVerifier(settings, JwksCache(settings, clients)) if settings.auth_enabled else None
    app.state.token_verifier = verifier
    app.add_middleware(AuthenticationMiddleware, verifier=verifier)
    app.include_router(health_router)
    app.include_router(greetings_router)
    install_security_schema(app)
    return app
