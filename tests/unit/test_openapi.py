"""Tests for the OpenAPI document: security declarations match behaviour."""

from collections.abc import Iterator
from typing import Any

import pytest
import respx
from fastapi.testclient import TestClient

from app.main import create_app
from tests.support.apps import anonymous_settings
from tests.support.tokens import AUDIENCE, ISSUER, JWKS_URL, RSA_KEY, jwks


@pytest.fixture
def client() -> Iterator[TestClient]:
    settings = anonymous_settings(auth_enabled=True, oidc_issuer=ISSUER, oidc_audience=AUDIENCE, oidc_jwks_url=JWKS_URL)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(JWKS_URL).respond(json=jwks(RSA_KEY))
        with TestClient(create_app(settings)) as test_client:
            yield test_client


def operations(schema: dict[str, Any]) -> Iterator[tuple[str, str, dict[str, Any]]]:
    for path, item in schema["paths"].items():
        for method, operation in item.items():
            yield path, method, operation


def test_should_declare_the_bearer_scheme(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert schema["components"]["securitySchemes"]["bearerAuth"] == {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }, "bearerAuth is an HTTP bearer scheme"
    assert schema["security"] == [{"bearerAuth": []}], "bearerAuth applies globally"


def test_should_answer_401_exactly_where_bearer_auth_is_declared(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    checked = 0
    for path, method, operation in operations(schema):
        url = path.replace("{name}", "alice")
        response = client.request(method.upper(), url)
        protected = operation.get("security", schema["security"]) != []
        if protected:
            assert response.status_code == 401, f"{method.upper()} {path} declares bearerAuth"
            assert "401" in operation["responses"], f"{method.upper()} {path} documents 401"
        else:
            assert response.status_code != 401, f"{method.upper()} {path} declares security: []"
        checked += 1
    assert checked >= 5, "every operation was walked"
