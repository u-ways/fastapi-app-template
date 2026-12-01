# OpenAPI

- [Where the document comes from](#where-the-document-comes-from)
- [Keeping it current](#keeping-it-current)
- [Published reference](#published-reference)
- [Live docs](#live-docs)

## Where the document comes from

FastAPI generates the OpenAPI 3.1 document from the code: routes, Pydantic models, summaries and
docstrings. A custom step adds the `bearerAuth` security scheme, `security: []` on the anonymous
operational paths and a `401` response on every protected operation
([AUTHENTICATION.md](AUTHENTICATION.md)).

The generated document is committed at `docs/api/openapi.json` with sorted keys, a two-space
indent and a trailing newline. Its `info.title` is the distribution name and its `info.version` is
`.project-version`, so the file changes only when the API or the version changes, and API changes
show up in code review.

## Keeping it current

```sh
just export-openapi   # regenerate docs/api/openapi.json after changing a route or model
just check-openapi    # fail with a diff when the committed document is out of date (part of just check)
```

> [!TIP]
> When `just check` fails on `check-openapi`, read the printed diff: it is the API change your code
> makes. If it is intended, run `just export-openapi` and commit the result with the code.

## Published reference

On every push to `main`, CI runs `just build-docs`, which writes a static [ReDoc](https://redocly.com/redoc)
page and a copy of the committed document to `build/site/`, and deploys it to GitHub Pages:

- <https://u-ways.github.io/fastapi-app-template/>
- <https://u-ways.github.io/fastapi-app-template/openapi.json>

```sh
just build-docs   # build the same site locally into build/site/
```

The Pages source must be GitHub Actions; `just configure-repository` sets it. Until then the `Docs`
job succeeds with a notice and deploys nothing.

## Live docs

A running service serves its own document and two viewers, all anonymous:

| Path | What |
|---|---|
| `/openapi.json` | the live document; `info.version` is `BUILD_VERSION` |
| `/docs` | Swagger UI 5.36.0, with **Authorize** for a bearer token |
| `/redoc` | ReDoc 2.5.4 |

The viewers load their pinned assets from jsDelivr with Subresource Integrity: the hashes sit next to
the versions in `src/app/docs.py`, and the browser refuses an asset that differs. Swagger UI does not
keep a pasted token after the page is closed or reloaded. `DOCS_ENABLED=false` removes all three
paths where a CDN dependency or a public schema is unwanted.

___

[Back to the README](../README.md) · [ADR 002](adr/002-commit-a-generated-openapi-document.md)
