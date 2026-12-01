"""The application factory: `create_app(settings)` wires settings, telemetry, logging, middleware and routes."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.auth import AuthenticationMiddleware, JwksCache, TokenVerifier, install_security_schema
from app.clients import HttpClients
from app.context import RequestContextMiddleware
from app.docs import OPENAPI_URL, install_docs
from app.faults import FaultInjectionMiddleware
from app.greetings.router import router as greetings_router
from app.health.checks import AuthenticationCheck, FaultInjectionCheck, HealthCheck, HttpDependencyCheck
from app.health.router import router as health_router
from app.logs import configure_logging
from app.metrics import HttpMetrics
from app.settings import Settings
from app.telemetry import Telemetry, configure_telemetry

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, telemetry: Telemetry | None = None) -> FastAPI:
    """Build the FastAPI application from settings (read from the environment when omitted)."""
    settings = settings or Settings()
    telemetry = telemetry or configure_telemetry(settings)
    configure_logging(settings.log_level, telemetry.service_name, settings.build_version)
    clients = HttpClients(telemetry.tracer_provider)
    metrics = HttpMetrics(settings) if settings.metrics_enabled else None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        clients.start()
        if not settings.auth_enabled:
            logger.warning("authentication is disabled (AUTH_ENABLED=false): every route is anonymous")
        if settings.fault_every > 0:
            logger.warning("fault injection is enabled: every %sth eligible request answers 500", settings.fault_every)
        try:
            yield
        finally:
            await clients.close()
            telemetry.shutdown()

    app = FastAPI(
        title=settings.app_name,
        description=settings.app_description,
        version=settings.build_version,
        lifespan=lifespan,
        telemetry=telemetry.fastapi_config(),
        docs_url=None,
        redoc_url=None,
        openapi_url=OPENAPI_URL if settings.docs_enabled else None,
    )
    verifier = TokenVerifier(settings, JwksCache(settings, clients)) if settings.auth_enabled else None
    app.state.settings = settings
    app.state.telemetry = telemetry
    app.state.clients = clients
    app.state.metrics = metrics
    app.state.token_verifier = verifier
    checks: list[HealthCheck] = [
        AuthenticationCheck(settings.auth_enabled),
        FaultInjectionCheck(settings.fault_every),
        *(HttpDependencyCheck(url, clients) for url in settings.health_dependency_urls),
    ]
    app.state.health_checks = checks

    # Added innermost first: the request passes RequestContext, then Authentication, then FaultInjection.
    app.add_middleware(FaultInjectionMiddleware, every=settings.fault_every)
    app.add_middleware(AuthenticationMiddleware, verifier=verifier)
    app.add_middleware(RequestContextMiddleware, metrics=metrics)

    app.include_router(health_router)
    if metrics is not None:
        metrics.install(app)
    app.include_router(greetings_router)
    if settings.docs_enabled:
        install_docs(app)
    install_security_schema(app)
    return app
