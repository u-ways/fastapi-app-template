"""Tests for bearer authentication: the JWKS cache, token validation and the middleware."""

import asyncio
import base64
import json
import time
from collections.abc import Iterator
from typing import Any

import httpx
import jwt
import pytest
import respx
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send
from starlette.websockets import WebSocketDisconnect

from app.auth import (
    FAILED_FETCH_BACKOFF_SECONDS,
    WS_POLICY_VIOLATION,
    WS_TRY_AGAIN_LATER,
    AuthenticationMiddleware,
    CurrentPrincipal,
    JwksCache,
)
from app.clients import HttpClients
from app.main import create_app
from app.settings import Settings
from tests.support.apps import anonymous_settings
from tests.support.tokens import (
    AUDIENCE,
    DISCOVERY_URL,
    EC_KEY,
    ISSUER,
    JWKS_URL,
    ROTATED_KEY,
    RSA_KEY,
    jwks,
    mint,
)


def auth_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"oidc_issuer": ISSUER, "oidc_audience": AUDIENCE, "oidc_jwks_url": JWKS_URL}
    values.update(overrides)
    return anonymous_settings(auth_enabled=True, **values)


@pytest.fixture
def idp() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(JWKS_URL).respond(json=jwks(RSA_KEY, EC_KEY))
        yield mock


@pytest.fixture
def client(idp: respx.MockRouter) -> Iterator[TestClient]:
    with TestClient(create_app(auth_settings())) as test_client:
        yield test_client


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_should_reject_a_missing_token(client: TestClient) -> None:
    response = client.get("/greetings/alice")
    assert response.status_code == 401, "no token is 401"
    assert response.headers["www-authenticate"] == "Bearer", "the challenge names the scheme"


@pytest.mark.parametrize("key", [RSA_KEY, EC_KEY])
def test_should_accept_a_valid_token(client: TestClient, key: Any) -> None:
    response = client.get("/greetings/alice", headers=bearer(mint(key)))
    assert response.status_code == 200, response.text


def _unsigned(claims: dict[str, Any]) -> str:
    def part(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'none', 'typ': 'JWT'})}.{part(claims)}."


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(mint(exp=int(time.time()) - 120), id="expired"),
        pytest.param(mint(aud="someone-else"), id="wrong-audience"),
        pytest.param(mint(iss="https://evil.test"), id="wrong-issuer"),
        pytest.param(mint(iat=None), id="missing-iat"),
        pytest.param(jwt.encode({"iss": ISSUER, "aud": AUDIENCE, "exp": 9999999999, "iat": 1}, "s" * 32), id="hs256"),
        pytest.param(_unsigned({"iss": ISSUER, "aud": AUDIENCE, "exp": 9999999999, "iat": 1}), id="alg-none"),
        pytest.param("not-a-jwt", id="malformed"),
        pytest.param(mint(RSA_KEY, kid="ec-1"), id="key-mismatch"),
    ],
)
def test_should_reject_an_invalid_token(client: TestClient, token: str) -> None:
    response = client.get("/greetings/alice", headers=bearer(token))
    assert response.status_code == 401, "an invalid token is 401"
    assert response.headers["www-authenticate"] == 'Bearer error="invalid_token"', "invalid_token challenge"


def test_should_accept_a_token_within_the_leeway(client: TestClient) -> None:
    response = client.get("/greetings/alice", headers=bearer(mint(exp=int(time.time()) - 10)))
    assert response.status_code == 200, "10 seconds past exp is inside the 30-second leeway"


def test_should_accept_a_rotated_key_after_one_refresh(idp: respx.MockRouter) -> None:
    route = idp.get(JWKS_URL).mock(
        side_effect=[httpx.Response(200, json=jwks(RSA_KEY)), httpx.Response(200, json=jwks(RSA_KEY, ROTATED_KEY))]
    )
    with TestClient(create_app(auth_settings())) as client:
        assert client.get("/greetings/a", headers=bearer(mint())).status_code == 200, "first key"
        response = client.get("/greetings/a", headers=bearer(mint(ROTATED_KEY)))
    assert response.status_code == 200, "the rotated key is accepted"
    assert route.call_count == 2, "one load plus one refresh"


def test_should_refresh_at_most_once_for_a_flood_of_unknown_keys(idp: respx.MockRouter) -> None:
    route = idp.get(JWKS_URL).respond(json=jwks(RSA_KEY))
    with TestClient(create_app(auth_settings())) as client:
        client.get("/greetings/a", headers=bearer(mint()))
        codes = {client.get("/greetings/a", headers=bearer(mint(kid=f"random-{n}"))).status_code for n in range(50)}
    assert codes == {401}, "unknown keys are rejected"
    assert route.call_count == 2, "one load plus at most one refresh in 30 seconds"


def test_should_refetch_after_the_cache_ttl(idp: respx.MockRouter) -> None:
    route = idp.get(JWKS_URL).respond(json=jwks(RSA_KEY))
    app = create_app(auth_settings(auth_jwks_cache_seconds=300))
    now = [1000.0]
    cache: JwksCache = app.state.token_verifier.cache
    cache.clock = lambda: now[0]
    with TestClient(app) as client:
        client.get("/greetings/a", headers=bearer(mint()))
        now[0] += 299
        client.get("/greetings/a", headers=bearer(mint()))
        now[0] += 2
        client.get("/greetings/a", headers=bearer(mint()))
    assert route.call_count == 2, "keys are cached for AUTH_JWKS_CACHE_SECONDS"


def test_should_discover_the_jwks_url_once(idp: respx.MockRouter) -> None:
    discovery = idp.get(DISCOVERY_URL).respond(json={"issuer": ISSUER, "jwks_uri": JWKS_URL})
    with TestClient(create_app(auth_settings(oidc_jwks_url=None))) as client:
        assert client.get("/greetings/a", headers=bearer(mint())).status_code == 200, "discovered keys work"
        client.get("/greetings/a", headers=bearer(mint(kid="unknown")))
    assert discovery.call_count == 1, "the discovery document is read once"


def test_should_answer_503_when_the_keys_are_unreachable(idp: respx.MockRouter) -> None:
    idp.get(JWKS_URL).mock(side_effect=httpx.ConnectError("down"))
    with TestClient(create_app(auth_settings())) as client:
        response = client.get("/greetings/a", headers=bearer(mint()))
        again = client.get("/greetings/a", headers=bearer(mint()))
    assert response.status_code == 503, "an IdP outage is not a credentials problem"
    assert again.status_code == 503, "requests during the back-off also get 503"


def test_should_keep_stale_keys_when_a_refresh_fails(idp: respx.MockRouter) -> None:
    idp.get(JWKS_URL).mock(side_effect=[httpx.Response(200, json=jwks(RSA_KEY)), httpx.ConnectError("down")])
    app = create_app(auth_settings())
    now = [0.0]
    app.state.token_verifier.cache.clock = lambda: now[0]
    with TestClient(app) as client:
        client.get("/greetings/a", headers=bearer(mint()))
        now[0] += 1000
        response = client.get("/greetings/a", headers=bearer(mint()))
    assert response.status_code == 200, "cached keys keep working during an outage"


def test_should_back_off_between_failed_refreshes(idp: respx.MockRouter) -> None:
    route = idp.get(JWKS_URL).mock(
        side_effect=[httpx.Response(200, json=jwks(RSA_KEY)), *[httpx.ConnectError("down")] * 5]
    )
    app = create_app(auth_settings(auth_jwks_cache_seconds=300))
    now = [0.0]
    app.state.token_verifier.cache.clock = lambda: now[0]
    with TestClient(app) as client:
        client.get("/greetings/a", headers=bearer(mint()))
        now[0] += 301  # the keys are stale and the issuer is down
        codes = [client.get("/greetings/a", headers=bearer(mint())).status_code for _ in range(20)]
        assert route.call_count == 2, "one failed refresh, then the stale keys serve without fetching"
        now[0] += FAILED_FETCH_BACKOFF_SECONDS
        codes += [client.get("/greetings/a", headers=bearer(mint())).status_code for _ in range(20)]
    assert codes == [200] * 40, "every request is served with the stale keys"
    assert route.call_count == 3, "at most one fetch per back-off window"


@pytest.mark.anyio
async def test_should_serve_cached_keys_while_a_refresh_is_in_flight(idp: respx.MockRouter) -> None:
    release = asyncio.Event()
    hanging = asyncio.Event()
    fetches: list[httpx.Request] = []

    async def issuer(request: httpx.Request) -> httpx.Response:
        fetches.append(request)
        if len(fetches) > 1:
            hanging.set()
            await release.wait()  # the second fetch hangs until released
        return httpx.Response(200, json=jwks(RSA_KEY))

    idp.get(JWKS_URL).mock(side_effect=issuer)
    clients = HttpClients()
    clients.start()
    cache = JwksCache(auth_settings(auth_jwks_cache_seconds=300), clients, clock=lambda: now[0])
    now = [0.0]
    try:
        await cache.key_for(RSA_KEY.kid)
        now[0] += 301
        refresh = asyncio.create_task(cache.key_for(RSA_KEY.kid))
        await asyncio.wait_for(hanging.wait(), timeout=1)
        key = await asyncio.wait_for(cache.key_for(RSA_KEY.kid), timeout=1)
        assert key.key_id == RSA_KEY.kid, "the cached key answers without waiting for the slow fetch"
        release.set()
        await refresh
    finally:
        await clients.close()


def websocket_app(**overrides: Any) -> FastAPI:
    app = create_app(auth_settings(**overrides))

    @app.websocket("/ws")
    async def echo(websocket: WebSocket, principal: CurrentPrincipal) -> None:
        await websocket.accept()
        await websocket.send_text(str((principal or {}).get("sub")))
        await websocket.close()

    return app


def test_should_refuse_a_websocket_without_a_token(idp: respx.MockRouter) -> None:
    with TestClient(websocket_app()) as client:
        with pytest.raises(WebSocketDisconnect) as refused, client.websocket_connect("/ws"):
            pass
        with pytest.raises(WebSocketDisconnect) as invalid, client.websocket_connect("/ws", headers=bearer("x")):
            pass
    assert refused.value.code == WS_POLICY_VIOLATION, "no token closes the handshake as a policy violation"
    assert invalid.value.code == WS_POLICY_VIOLATION, "an invalid token too"


def test_should_accept_a_websocket_with_a_valid_token(idp: respx.MockRouter) -> None:
    with TestClient(websocket_app()) as client, client.websocket_connect("/ws", headers=bearer(mint())) as ws:
        assert ws.receive_text() == "client-a", "the handler sees the principal"


def test_should_ask_websockets_to_retry_when_the_keys_are_unreachable(idp: respx.MockRouter) -> None:
    idp.get(JWKS_URL).mock(side_effect=httpx.ConnectError("down"))
    with (
        TestClient(websocket_app()) as client,
        pytest.raises(WebSocketDisconnect) as refused,
        client.websocket_connect("/ws", headers=bearer(mint())),
    ):
        pass
    assert refused.value.code == WS_TRY_AGAIN_LATER, "an IdP outage asks the client to try again later"


@pytest.mark.parametrize("path", ["/healthz", "/health/", "/metricsx", "/greetings/alice"])
def test_should_protect_every_other_path(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401, f"{path} is not on the allow-list"


@pytest.mark.parametrize("path", ["/health", "/health/liveness", "/openapi.json", "/docs", "/redoc"])
def test_should_serve_operational_paths_anonymously(client: TestClient, path: str) -> None:
    assert client.get(path).status_code != 401, f"{path} is anonymous"


@pytest.mark.anyio
async def test_should_reject_a_dot_segment_lookalike_path() -> None:
    # TestClient removes dot segments, so the middleware is called with a hand-built ASGI scope.
    called: list[str] = []

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        called.append(scope["path"])

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    async def receive() -> Message:
        return {"type": "http.request", "body": b""}

    middleware = AuthenticationMiddleware(downstream, verifier=create_app(auth_settings()).state.token_verifier)
    scope: Scope = {"type": "http", "method": "GET", "path": "/health/../greetings/alice", "headers": []}
    await middleware(scope, receive, send)
    assert called == [], "the request never reaches the app"
    assert sent[0]["status"] == 401, "the lookalike path needs a token"


def test_should_serve_routes_anonymously_when_disabled(capsys: pytest.CaptureFixture[str]) -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        response = client.get("/greetings/alice")
    assert response.status_code == 200, "disabled auth serves every route"
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    warnings = [line for line in lines if line["level"] == "WARN" and "authentication is disabled" in line["message"]]
    assert warnings, "a WARN line says authentication is disabled"
