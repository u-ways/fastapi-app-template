"""Tests for the OpenAPI document: security declarations match behaviour."""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import respx
from fastapi.testclient import TestClient
from openapi_spec_validator import validate

from app import DISTRIBUTION, docs
from app.main import create_app
from tests.support.apps import anonymous_settings
from tests.support.repository import ROOT
from tests.support.scripts import load_script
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


def test_should_serve_docs_with_pinned_assets() -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        swagger = client.get("/docs").text
        redoc = client.get("/redoc").text
        redirect = client.get("/docs/oauth2-redirect")
    assert docs.SWAGGER_JS_URL in swagger, "Swagger UI loads the pinned bundle"
    assert docs.SWAGGER_CSS_URL in swagger, "Swagger UI loads the pinned stylesheet"
    assert "swagger-ui-dist@5.36.0" in swagger, "Swagger UI is pinned to 5.36.0"
    assert docs.REDOC_JS_URL in redoc, "ReDoc loads the pinned bundle"
    assert "redoc@2.5.4" in redoc, "ReDoc is pinned to 2.5.4"
    assert "fonts.googleapis.com" not in redoc, "no third-party fonts"
    assert redirect.status_code == 200, "the OAuth2 redirect page is served"
    assert "persistAuthorization" not in swagger, "a pasted token is not kept in the browser's storage"


def test_should_load_every_asset_with_subresource_integrity() -> None:
    with TestClient(create_app(anonymous_settings())) as client:
        pages = {"/docs": client.get("/docs").text, "/redoc": client.get("/redoc").text}
    pages["site"] = docs.redoc_page("API", "openapi.json")
    loaded = {url for page in pages.values() for url in re.findall(r'(?:src|href)="(https://[^"]+)"', page)}
    assert loaded == set(docs.ASSET_INTEGRITY), "every external asset has a pinned hash, and every hash is used"
    for name, page in pages.items():
        for url in re.findall(r'(?:src|href)="(https://[^"]+)"', page):
            digest = docs.ASSET_INTEGRITY[url]
            assert f'"{url}" integrity="{digest}" crossorigin="anonymous"' in page, f"{name} checks {url}"
    for url, digest in docs.ASSET_INTEGRITY.items():
        assert re.fullmatch(r"sha384-[A-Za-z0-9+/]{64}", digest), f"{url} has a SHA-384 hash"
        assert f"@{docs.SWAGGER_UI_VERSION}/" in url or f"@{docs.REDOC_VERSION}/" in url, f"{url} is pinned"


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_should_hide_docs_when_disabled(path: str) -> None:
    with TestClient(create_app(anonymous_settings(docs_enabled=False))) as client:
        assert client.get(path).status_code == 404, f"DOCS_ENABLED=false removes {path}"


def test_should_export_the_same_document_whatever_the_settings() -> None:
    openapi = load_script("openapi")
    first = openapi.generate(anonymous_settings(build_version="9.9.9", otel_sdk_disabled=True))
    second = openapi.generate(
        anonymous_settings(
            auth_enabled=True, oidc_issuer=ISSUER, oidc_audience=AUDIENCE, build_version="1.0.0", otel_sdk_disabled=True
        )
    )
    assert first == second, "BUILD_VERSION and AUTH_ENABLED do not change the export"
    assert first == (ROOT / "docs" / "api" / "openapi.json").read_text(), "the committed document is current"


def test_should_commit_a_valid_openapi_document() -> None:
    document = json.loads((ROOT / "docs" / "api" / "openapi.json").read_text())
    validate(document)
    assert document["info"]["title"] == DISTRIBUTION, "the title is the distribution name"
    assert document["info"]["version"] == (ROOT / ".project-version").read_text(), "the version is .project-version"


def test_should_describe_the_health_contract() -> None:
    schemas = json.loads((ROOT / "docs" / "api" / "openapi.json").read_text())["components"]["schemas"]
    assert schemas["Status"]["enum"] == ["UP", "WARN", "DOWN"], "Status is UP, WARN or DOWN"
    assert set(schemas["Check"]["properties"]) == {"name", "description", "status"}, "Check fields"
    assert set(schemas["HealthResponse"]["properties"]) == {"status", "version", "checks", "metadata"}, "fields"
    assert set(schemas["HealthMetadata"]["properties"]) == {"buildSha", "buildDate"}, "metadata uses camelCase"


def test_should_report_drift_with_the_export_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    openapi = load_script("openapi")
    stale = tmp_path / "openapi.json"
    stale.write_text(openapi.generate().replace('"summary": "Greet someone"', '"summary": "Old"'))
    monkeypatch.setattr(openapi, "DOCUMENT", stale)
    assert openapi.check() == 1, "a stale document fails the check"
    captured = capsys.readouterr()
    assert "just export-openapi" in captured.err, "the error names the fix"
    assert '+        "summary": "Greet someone",' in captured.out, "a diff is printed"


def test_should_build_the_pages_site(tmp_path: Path) -> None:
    openapi = load_script("openapi")
    assert openapi.main(["site", str(tmp_path / "site")]) == 0, "the site builds"
    assert (tmp_path / "site" / "openapi.json").read_text() == (ROOT / "docs" / "api" / "openapi.json").read_text()
    assert docs.REDOC_JS_URL in (tmp_path / "site" / "index.html").read_text(), "the page loads pinned ReDoc"
    assert openapi.main(["nonsense"]) == 2, "unknown commands print usage"
