# Proposal: rebuild the template from scratch

## Why

The template was a first iteration from April 2024 and no longer works as a starting point: Python 3.11
with Poetry, black and flake8; 16 open Dependabot alerts (two critical) in its lockfile; a committed
`.env` with a typo so the contact email is never read; a root container on port 80 with no
`HEALTHCHECK`; CI that runs twice per PR and pushes `:latest` to GHCR from every branch; no logging,
settings model, type checker, coverage, authentication, telemetry or security scanning. Issue #2 is
the owner's own backlog for a practical, production-grade remake. The oss-platform IDP now needs a
golden-path service template that a CLI can stamp out and that is green on its first push, so the
rebuild has to happen before any platform work can consume it.

## What Changes

- **BREAKING** Replace the whole repository on a fresh git history. The rebuild is built and
  reviewed on a side branch, and `main` is switched over in one step once it is green, so the public
  template keeps working until then. The old history is kept only in a local `git bundle` backup.
  Tags and releases `0.1.0` and `0.1.1`, the stale
  `2-remake-as-a-practical-project-instead-of-a-generic-template` branch and, once Pages deploys
  from Actions, the `gh-pages` branch are deleted. Issue #2 is closed with each item addressed or
  explicitly descoped.
- **BREAKING** Replace the runtime contract. `GET /` readiness and the old `/health` body go.
  The new contract is `GET`/`HEAD /health` (UP/WARN/DOWN, version, checks, build metadata),
  `GET /health/liveness`, Prometheus `/metrics` and an authenticated demo resource.
- New service runtime on the latest stable Python (3.15) and FastAPI, managed by uv with a
  `src/app` layout:
  - 12-factor settings with pydantic-settings;
  - JWT bearer authentication against a JWKS, on by default, with an anonymous allow-list for health,
    metrics and docs;
  - OpenTelemetry traces, metrics and logs over OTLP, using FastAPI's native instrumentation, with
    health, metrics and docs excluded;
  - one structured wide-event log line per request;
  - an opt-in deterministic fault injector for canary drills;
  - graceful shutdown.
- Quality gates behind one command surface. `just` recipes are named `[verb]-[noun]`. The project uses
  ruff for formatting and linting, mypy in strict mode, and pytest with a unit tier (coverage gate 85%)
  and a black-box integration tier against a stub OIDC server. It also has an OpenAPI drift check,
  repository contract tests and version-controlled git hooks.
- A container image built from a uv multi-stage `Dockerfile`. It runs as non-root UID 65534 on port
  8080 and works with a read-only root filesystem. It carries OCI labels and a `HEALTHCHECK`, and is tagged with the git
  SHA plus `.project-version`.
- A delivery pipeline in which a thin `CI.yml` calls just recipes and
  `u-ways/oss-security-workflows` `security.yml`, pinned to a release and gated on its `Result`
  job. The image is built once, scanned, and then pushed to GHCR only from `main`. Releases are
  `vX.Y.Z` tags that promote the existing image without a rebuild. OpenAPI docs go to GitHub Pages
  through `actions/deploy-pages`.
- Repository hygiene. This adds Dependabot (uv, Docker, Compose, Actions), CODEOWNERS, PR and issue
  templates, `SECURITY.md`, `docs/CONTRIBUTING.md`, `docs/RELEASING.md`, ADRs under `docs/adr/`, a
  README that follows the project's template README structure, and rulesets kept as code in
  `.github/rulesets/`. The rulesets replace the classic branch protection and make release tags
  immutable. A weekly onboarding check runs `just setup` and `just check` on Ubuntu 22.04 without
  Python and on macOS.
- Template bootstrap. A first-run workflow in a generated repository renames the placeholders (app
  name, description, owner), adds the new owner's copyright line while keeping the template's, removes
  the template-only files, commits through the signed GraphQL API and re-dispatches CI, so the new
  repository is green with no manual edits. The same script also runs locally through
  `just bootstrap-template`, for anyone who bootstraps a clone before pushing it. The `osp` CLI
  uses the GitHub path.

## Capabilities

### New Capabilities

- `service-runtime`: the HTTP contract and runtime behaviour of a generated service. It covers health,
  liveness, metrics, settings, JWT authentication, telemetry, wide-event logs, fault injection,
  docs serving and graceful shutdown.
- `quality-gates`: the local and CI checks every change must pass. They cover the just command
  surface, formatting, linting, types, the unit and integration tiers, the coverage gate, the
  OpenAPI drift check, repository contract tests and git hooks.
- `container-image`: how the service is packaged. It covers the build stages, the non-root user,
  labels, the health check, the tags, the local run and the local compose stack.
- `delivery-pipeline`: how changes flow from a pull request to a published image, a release and API
  docs. It covers the CI workflow, the security gate, build-once promotion, releases, Pages,
  Dependabot and rulesets as code.
- `template-bootstrap`: how a repository generated from the template becomes a correctly named,
  green project on its first push, and how the template proves that this keeps working.

### Modified Capabilities

None. `openspec/specs/` is empty.

## Impact

- **Code:** every file in the repository is replaced. Python moves from 3.11 to 3.15. Poetry, black,
  flake8, python-dotenv, prometheus-fastapi-instrumentator and the Makefile are removed. uv,
  ruff, mypy, pytest-cov, respx, httpx2 (test client only), testcontainers, PyJWT, OpenTelemetry,
  prometheus-client and just are added.
- **API consumers:** the endpoints change (see the BREAKING items above). The repository has no
  known external consumers.
- **GitHub settings:**
  - Pages switches from the `gh-pages` branch to the GitHub Actions source.
  - The default workflow token becomes read-only.
  - Secret scanning, push protection, private vulnerability reporting and Dependabot security updates
    are enabled.
  - Merges are squash only, and head branches are deleted on merge.
  - The classic protection on `main` is replaced by the `Managed: Default Branch` ruleset.
    `Managed: Release Tag Creation` and `Managed: Release Tags Immutable` protect `v*` tags, and
    `Managed: Template Checks` requires the `Template Bootstrap` check in the template only.
  - Generated repositories may be private. Attestations, Pages and the paid security settings are
    then skipped with a notice instead of failing.
- **Registry:** the image moves to `ghcr.io/u-ways/fastapi-app-template`. The old
  `fastapi-microservice-py` package is left untouched.
- **Dependencies on other repositories:**
  - `u-ways/oss-security-workflows` must publish `security.yml` before CI can be pinned to a release.
    The fallback is a commit SHA on its `main`.
  - `add-platform-integration` (next change here) and oss-platform's `add-osp-cli`,
    `add-progressive-delivery` and `add-capstone-demo` build on these contracts: port 8080,
    `/health`, `/health/liveness`, `/metrics` metric names, `FAULT_EVERY`, the image tags, the
    `CI.yml` and `BOOTSTRAP.yml` workflow and job names, and the bootstrap commit.
  - oss-platform's `add-osp-cli` and `add-capstone-demo` prove, by running `osp app create`, that a
    repository generated from the template is green on its first push. This change proves the
    bootstrap on a local copy in CI and once on a throwaway repository after the merge.

### Out of scope

- OpenChoreo component descriptors, `catalog-info.yaml`, the owning team and the `commit-sha`
  annotation. These belong to the next change, `add-platform-integration`.
- Kubernetes or Helm manifests and any GitOps deploy lane. The platform owns deployment.
- A database or any persistent state. The demo resource is stateless.
- Multi-architecture images. Only linux/amd64 is pushed.
- Committed PyCharm project files. PyCharm setup is documented, and VS Code settings are committed.
- Deleting or migrating the old GHCR package `fastapi-microservice-py`.

### Public sources

- Python release status: <https://devguide.python.org/versions/>
- FastAPI release notes: <https://fastapi.tiangolo.com/release-notes/>
- uv documentation (Docker integration, build backend): <https://docs.astral.sh/uv/>
- OpenTelemetry Python: <https://opentelemetry.io/docs/languages/python/>
- W3C Trace Context: <https://www.w3.org/TR/trace-context/>
- OCI image annotations: <https://github.com/opencontainers/image-spec/blob/main/annotations.md>
- GitHub rulesets REST API: <https://docs.github.com/en/rest/repos/rules>
- GitHub Pages custom workflows: <https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages>
- Dependabot options reference: <https://docs.github.com/en/code-security/dependabot/working-with-dependabot/dependabot-options-reference>
- mock-oauth2-server (MIT): <https://github.com/navikt/mock-oauth2-server>
