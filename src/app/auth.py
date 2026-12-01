"""Bearer authentication: a JWKS cache, token verification, the middleware and the OpenAPI security scheme."""

import asyncio
import json
import logging
import math
import time
from collections.abc import Callable
from typing import Annotated, Any

import httpx
import jwt
from fastapi import Depends, FastAPI
from fastapi.openapi.utils import get_openapi
from starlette.datastructures import Headers
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Receive, Scope, Send

from app.clients import HttpClients
from app.context import add_fields
from app.paths import OPERATIONAL_PATHS, is_operational
from app.settings import Settings

logger = logging.getLogger(__name__)

Principal = dict[str, Any]

#: Refreshes triggered by an unknown key id happen at most once per this many seconds.
UNKNOWN_KID_REFRESH_SECONDS = 30.0
#: After a failed fetch, the next attempt waits this long. Meanwhile requests use the cached keys, or
#: answer 503 when nothing is cached.
FAILED_FETCH_BACKOFF_SECONDS = 5.0


class JwksUnavailableError(Exception):
    """Signing keys cannot be fetched and none are cached."""


class InvalidTokenError(Exception):
    """The bearer token is not acceptable."""


class JwksCache:
    """Signing keys from `OIDC_JWKS_URL` or the issuer's discovery document, cached with a TTL."""

    def __init__(self, settings: Settings, clients: HttpClients, clock: Callable[[], float] = time.monotonic) -> None:
        self._settings = settings
        self._clients = clients
        self.clock = clock
        self._jwks_uri = settings.oidc_jwks_url
        self._keys: dict[str | None, jwt.PyJWK] = {}
        self._fetched_at = -math.inf
        self._unknown_refresh_at = -math.inf
        self._retry_at = -math.inf
        self._lock = asyncio.Lock()

    async def key_for(self, kid: str | None) -> jwt.PyJWK:
        """Return the key for `kid`, fetching or refreshing the key set when needed."""
        if self._lock.locked():
            # A fetch is in flight: a cached key serves now instead of queueing behind a slow issuer.
            cached = self._lookup(kid)
            if cached is not None:
                return cached
        async with self._lock:
            now = self.clock()
            if now - self._fetched_at >= self._settings.auth_jwks_cache_seconds:
                await self._refresh(now)
            key = self._lookup(kid)
            if key is None and now - self._unknown_refresh_at >= UNKNOWN_KID_REFRESH_SECONDS:
                self._unknown_refresh_at = now
                await self._refresh(now)
                key = self._lookup(kid)
        if key is None:
            raise InvalidTokenError("unknown signing key")
        return key

    def _lookup(self, kid: str | None) -> jwt.PyJWK | None:
        if kid is None and len(self._keys) == 1:
            return next(iter(self._keys.values()))
        return self._keys.get(kid)

    async def _refresh(self, now: float) -> None:
        if now < self._retry_at:
            if not self._keys:
                raise JwksUnavailableError("signing keys are unavailable")
            return  # backing off after a failed fetch: the cached keys keep working
        try:
            keys = await self._fetch()
        except (httpx.HTTPError, ValueError, jwt.PyJWTError) as exc:
            logger.warning("fetching the signing keys failed: %s", exc.__class__.__name__)
            self._retry_at = now + FAILED_FETCH_BACKOFF_SECONDS
            if not self._keys:
                raise JwksUnavailableError("signing keys are unavailable") from exc
            return
        self._keys = keys
        self._fetched_at = now
        self._retry_at = -math.inf

    async def _fetch(self) -> dict[str | None, jwt.PyJWK]:
        client = self._clients.client
        if self._jwks_uri is None:
            issuer = str(self._settings.oidc_issuer).rstrip("/")
            response = await client.get(f"{issuer}/.well-known/openid-configuration")
            response.raise_for_status()
            jwks_uri = response.json().get("jwks_uri")
            if not isinstance(jwks_uri, str):
                raise ValueError("the discovery document has no jwks_uri")
            self._jwks_uri = jwks_uri
        response = await client.get(self._jwks_uri)
        response.raise_for_status()
        key_set = jwt.PyJWKSet.from_dict(response.json())
        return {key.key_id: key for key in key_set.keys}


class TokenVerifier:
    """Verifies a bearer token's signature, algorithm, issuer, audience and lifetime."""

    def __init__(self, settings: Settings, cache: JwksCache) -> None:
        self._settings = settings
        self.cache = cache

    async def verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
        except (jwt.PyJWTError, json.JSONDecodeError) as exc:
            raise InvalidTokenError("malformed token") from exc
        algorithm = header.get("alg")
        if algorithm not in self._settings.auth_algorithms:
            raise InvalidTokenError("algorithm not allowed")
        key = await self.cache.key_for(header.get("kid"))
        try:
            claims: Principal = jwt.decode(
                token,
                key=key,
                algorithms=[algorithm],
                audience=self._settings.oidc_audience,
                issuer=self._settings.oidc_issuer,
                leeway=self._settings.auth_leeway_seconds,
                options={"require": ["exp", "iat"]},
            )
        except jwt.PyJWTError as exc:
            raise InvalidTokenError(exc.__class__.__name__) from exc
        return claims


#: WebSocket close codes for a refused handshake: policy violation, and try again later.
WS_POLICY_VIOLATION = 1008
WS_TRY_AGAIN_LATER = 1013


async def _reject(scope: Scope, send: Send, status: int, detail: str, headers: dict[str, str]) -> None:
    if scope["type"] == "websocket":
        # Closing before accepting refuses the handshake; the client sees HTTP 403.
        code = WS_TRY_AGAIN_LATER if status == 503 else WS_POLICY_VIOLATION
        await send({"type": "websocket.close", "code": code, "reason": detail})
        return
    body = json.dumps({"detail": detail}).encode()
    raw = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    raw += [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    await send({"type": "http.response.start", "status": status, "headers": raw})
    await send({"type": "http.response.body", "body": body})


class AuthenticationMiddleware:
    """Rejects every non-operational HTTP request and WebSocket handshake without a valid bearer token
    (pure ASGI). Only lifespan events pass through unchecked."""

    def __init__(self, app: ASGIApp, verifier: TokenVerifier | None) -> None:
        self.app = app
        self.verifier = verifier

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or self.verifier is None or is_operational(scope):
            await self.app(scope, receive, send)
            return
        authorization = Headers(scope=scope).get("authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            await _reject(scope, send, 401, "Not authenticated", {"WWW-Authenticate": "Bearer"})
            return
        try:
            principal = await self.verifier.verify(token.strip())
        except JwksUnavailableError:
            await _reject(scope, send, 503, "Signing keys are unavailable", {"Retry-After": "5"})
            return
        except InvalidTokenError:
            await _reject(scope, send, 401, "Invalid token", {"WWW-Authenticate": 'Bearer error="invalid_token"'})
            return
        scope.setdefault("state", {})["principal"] = principal
        if isinstance(principal.get("sub"), str):
            add_fields({"user.id": principal["sub"]})
        await self.app(scope, receive, send)


def current_principal(connection: HTTPConnection) -> Principal | None:
    """The verified token claims of a request or WebSocket, or None when authentication is disabled."""
    principal: Principal | None = getattr(connection.state, "principal", None)
    return principal


CurrentPrincipal = Annotated[Principal | None, Depends(current_principal)]


def install_security_schema(app: FastAPI) -> None:
    """Declare `bearerAuth` globally, `security: []` on operational paths and 401 on protected operations."""

    def openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
        schemes = schema.setdefault("components", {}).setdefault("securitySchemes", {})
        schemes["bearerAuth"] = {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
        schema["security"] = [{"bearerAuth": []}]
        for path, item in schema.get("paths", {}).items():
            for operation in item.values():
                if path in OPERATIONAL_PATHS:
                    operation["security"] = []
                else:
                    operation.setdefault("responses", {})["401"] = {"description": "Missing or invalid bearer token."}
        app.openapi_schema = schema
        return schema

    app.openapi = openapi  # type: ignore[method-assign]
