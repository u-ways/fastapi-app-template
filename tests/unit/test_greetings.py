"""Tests for the greetings demo resource."""

from collections.abc import Iterator

import pytest
import respx
from fastapi.testclient import TestClient

from app.main import create_app
from tests.support.apps import anonymous_settings
from tests.support.tokens import AUDIENCE, ISSUER, JWKS_URL, RSA_KEY, jwks, mint


@pytest.fixture
def client() -> Iterator[TestClient]:
    settings = anonymous_settings(auth_enabled=True, oidc_issuer=ISSUER, oidc_audience=AUDIENCE, oidc_jwks_url=JWKS_URL)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(JWKS_URL).respond(json=jwks(RSA_KEY))
        with TestClient(create_app(settings), headers={"Authorization": f"Bearer {mint()}"}) as test_client:
            yield test_client


def test_should_greet_casually(client: TestClient) -> None:
    response = client.get("/greetings/alice")
    assert response.status_code == 200, response.text
    assert response.json() == {"greeting": "Hello, alice!", "style": "casual"}, "a casual greeting"


def test_should_create_a_formal_greeting(client: TestClient) -> None:
    response = client.post("/greetings", json={"name": "Ada", "style": "formal"})
    assert response.status_code == 201, response.text
    assert response.json() == {"greeting": "Good day, Ada.", "style": "formal"}, "a formal greeting"


def test_should_default_to_casual(client: TestClient) -> None:
    assert client.post("/greetings", json={"name": "Ada"}).json()["style"] == "casual", "casual by default"


@pytest.mark.parametrize("body", [{"name": ""}, {"name": "x" * 65}, {"name": "Ada", "style": "rude"}, {}])
def test_should_reject_invalid_input(client: TestClient, body: dict[str, str]) -> None:
    assert client.post("/greetings", json=body).status_code == 422, f"{body} is invalid"


def test_should_require_a_token(client: TestClient) -> None:
    response = client.get("/greetings/alice", headers={"Authorization": ""})
    assert response.status_code == 401, "no token is 401"
