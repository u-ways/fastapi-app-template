"""Tests for HttpDependencyCheck: status mapping, timeouts and caching, with respx stubs."""

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.clients import HttpClients
from app.health.checks import HttpDependencyCheck
from app.health.models import Status
from app.main import create_app
from tests.support.apps import anonymous_settings

URL = "http://dependency.test/health"


def dependency_status(body: dict[str, object]) -> str:
    checks = body["checks"]
    assert isinstance(checks, list)
    return str(next(c["status"] for c in checks if c["name"].startswith("dependency:")))


@pytest.mark.parametrize(("code", "expected"), [(200, "UP"), (204, "UP"), (302, "UP"), (404, "WARN"), (500, "WARN")])
def test_should_map_the_dependency_status(code: int, expected: str) -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(URL).respond(code)
        with TestClient(create_app(anonymous_settings(health_dependency_urls=[URL]))) as client:
            response = client.get("/health")
    assert dependency_status(response.json()) == expected, f"{code} maps to {expected}"
    assert response.status_code == 200, "a dependency never makes the service DOWN"


def test_should_warn_when_the_dependency_times_out() -> None:
    with respx.mock(assert_all_called=True) as mock:
        mock.get(URL).mock(side_effect=httpx.ConnectTimeout("slow"))
        with TestClient(create_app(anonymous_settings(health_dependency_urls=[URL]))) as client:
            response = client.get("/health")
    assert dependency_status(response.json()) == "WARN", "a timeout is a warning"
    assert response.status_code == 200, "and the response is 200"


def test_should_call_the_dependency_once_for_two_health_requests() -> None:
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(URL).respond(200)
        with TestClient(create_app(anonymous_settings(health_dependency_urls=[URL]))) as client:
            client.get("/health")
            client.get("/health")
    assert route.call_count == 1, "the result is cached for 10 seconds"


@pytest.mark.anyio
async def test_should_probe_again_after_the_cache_expires() -> None:
    now = [100.0]
    clients = HttpClients()
    clients.start()
    check = HttpDependencyCheck(URL, clients, clock=lambda: now[0])
    try:
        with respx.mock(assert_all_called=True) as mock:
            route = mock.get(URL).respond(200)
            assert await check.check() == Status.UP, "first probe"
            now[0] += 9.9
            assert await check.check() == Status.UP, "cached"
            now[0] += 0.2
            await check.check()
        assert route.call_count == 2, "a second probe after 10 seconds"
    finally:
        await clients.close()


def test_should_keep_credentials_out_of_the_check_description() -> None:
    check = HttpDependencyCheck("https://user:secret@api.test:8443/ping?token=x", HttpClients())
    assert "secret" not in check.description, "no password in the description"
    assert "token" not in check.description, "no query string in the description"
    assert check.name == "dependency:api.test:8443/ping", "the name is host, port and path"
