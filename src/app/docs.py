"""API docs: Swagger UI and ReDoc with pinned asset versions, switched off by `DOCS_ENABLED=false`."""

from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html, get_swagger_ui_oauth2_redirect_html
from fastapi.responses import HTMLResponse

SWAGGER_UI_VERSION = "5.36.0"
REDOC_VERSION = "2.5.4"
SWAGGER_JS_URL = f"https://cdn.jsdelivr.net/npm/swagger-ui-dist@{SWAGGER_UI_VERSION}/swagger-ui-bundle.js"
SWAGGER_CSS_URL = f"https://cdn.jsdelivr.net/npm/swagger-ui-dist@{SWAGGER_UI_VERSION}/swagger-ui.css"
REDOC_JS_URL = f"https://cdn.jsdelivr.net/npm/redoc@{REDOC_VERSION}/bundles/redoc.standalone.js"
#: Subresource Integrity hashes of the pinned assets: the SHA-384 of each file in its npm package, which
#: jsDelivr serves unchanged. The browser refuses an asset that differs. Update them with the versions:
#: openssl dgst -sha384 -binary <file> | base64
ASSET_INTEGRITY = {
    SWAGGER_JS_URL: "sha384-fUpRgC19yPykTqzdrUbdAg8NTiu16NEKf9U12J+IJWCg8/1mEI8f2+PEIz60Wyd+",
    SWAGGER_CSS_URL: "sha384-z/AtSaOHGn5MJ5auAHXUypohywlIWLBZo1jeGmhdpVIbCnFhxAH92cwdV41oyINc",
    REDOC_JS_URL: "sha384-w447zOpYfw/1Tv/5AK9NfHTlQIqE3RVR6KY62jCyy9zNDgO64cMwGGP1Fj0zJVf5",
}
OPENAPI_URL = "/openapi.json"


def with_integrity(html: str) -> str:
    """Add `integrity` and `crossorigin` to the tag of every pinned asset the page loads."""
    for url, digest in ASSET_INTEGRITY.items():
        html = html.replace(f'"{url}"', f'"{url}" integrity="{digest}" crossorigin="anonymous"')
    return html


def _html(response: HTMLResponse) -> HTMLResponse:
    return HTMLResponse(with_integrity(bytes(response.body).decode()))


def install_docs(app: FastAPI) -> None:
    """Serve `/docs`, `/docs/oauth2-redirect` and `/redoc` with the pinned assets."""

    async def swagger_ui(request: Request) -> HTMLResponse:
        # The pasted token is not persisted, so it never outlives the page in the browser's storage.
        return _html(
            get_swagger_ui_html(
                openapi_url=OPENAPI_URL,
                title=f"{app.title} - Swagger UI",
                swagger_js_url=SWAGGER_JS_URL,
                swagger_css_url=SWAGGER_CSS_URL,
                swagger_favicon_url="",
                oauth2_redirect_url="/docs/oauth2-redirect",
            )
        )

    async def oauth2_redirect(request: Request) -> HTMLResponse:
        return get_swagger_ui_oauth2_redirect_html()

    async def redoc(request: Request) -> HTMLResponse:
        return _html(
            get_redoc_html(
                openapi_url=OPENAPI_URL,
                title=f"{app.title} - ReDoc",
                redoc_js_url=REDOC_JS_URL,
                redoc_favicon_url="",
                with_google_fonts=False,
            )
        )

    app.add_route("/docs", swagger_ui, include_in_schema=False)
    app.add_route("/docs/oauth2-redirect", oauth2_redirect, include_in_schema=False)
    app.add_route("/redoc", redoc, include_in_schema=False)


def redoc_page(title: str, openapi_url: str) -> str:
    """A standalone ReDoc page for the static Pages site."""
    html = get_redoc_html(
        openapi_url=openapi_url,
        title=title,
        redoc_js_url=REDOC_JS_URL,
        redoc_favicon_url="",
        with_google_fonts=False,
    )
    return with_integrity(bytes(html.body).decode())
