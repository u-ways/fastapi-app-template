"""OpenAPI document and viewers served by the running service."""

import os

import httpx

from tests.support.stack import Service


def test_should_serve_the_document_anonymously(service: Service) -> None:
    response = httpx.get(f"{service.base_url}/openapi.json")
    document = response.json()
    assert response.status_code == 200, response.text
    assert "bearerAuth" in document["components"]["securitySchemes"], "the security scheme is declared"
    assert document["info"]["version"] == os.environ.get("EXPECTED_VERSION", "DEV-SNAPSHOT"), "BUILD_VERSION"


def test_should_serve_the_viewers_with_pinned_assets(service: Service) -> None:
    swagger = httpx.get(f"{service.base_url}/docs")
    redoc = httpx.get(f"{service.base_url}/redoc")
    assert swagger.status_code == 200, "Swagger UI is served"
    assert "swagger-ui-dist@5.36.0" in swagger.text, "Swagger UI is pinned"
    assert redoc.status_code == 200, "ReDoc is served"
    assert "redoc@2.5.4" in redoc.text, "ReDoc is pinned"
