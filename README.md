# fastapi-app-template

[![CI](https://github.com/u-ways/fastapi-app-template/actions/workflows/CI.yml/badge.svg)](https://github.com/u-ways/fastapi-app-template/actions/workflows/CI.yml)
[![Python 3.15](https://img.shields.io/badge/python-3.15-blue)](.python-version)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green)](LICENSE)

A GitHub template for production-ready Python FastAPI services that are green on their first push.

## Overview

Every service created from this template starts with:

- a health contract: `GET`/`HEAD /health` (UP, WARN or DOWN, with version and build metadata) and
  `GET /health/liveness`;
- JWT bearer authentication against your identity provider's keys, on by default, with an anonymous
  allow-list for the operational paths;
- OpenTelemetry traces, metrics and logs over OTLP, Prometheus `/metrics` with bounded labels, and one
  structured wide-event log line per request;
- 12-factor settings that fail fast with the variable's name;
- a non-root, distroless container image with OCI labels and a health check, built once and promoted
  by tag;
- one command surface (`just`), a unit tier with an 85% branch coverage gate, a black-box integration
  tier, and CI that calls a shared security workflow before anything is published;
- rulesets and repository settings kept as code.

It uses Python 3.15, FastAPI, uv, ruff, mypy in strict mode and pytest.

## How to create a new service from this template

1. Select **Use this template**, or run
   `gh repo create <owner>/<name> --template u-ways/fastapi-app-template --public`.
2. Wait for the `Bootstrap` workflow: it renames the project, removes the template-only files in one
   verified commit, and starts `CI`, which goes green.
3. Clone the new repository and run `just setup`.
4. Run `just configure-repository` once, as the owner, to apply the repository settings and rulesets.
5. Work through [docs/TEMPLATE.md](docs/TEMPLATE.md).

## Project customisation checklist

- Rename or remove the `greetings` demo resource.
- Point `OIDC_ISSUER` and `OIDC_AUDIENCE` at your identity provider.
- Review the rulesets in `.github/rulesets/` and the required checks.
- Make the GHCR package public if your platform pulls images anonymously.

The full checklist is in [docs/TEMPLATE.md](docs/TEMPLATE.md).

## Quick start

You need [uv](https://docs.astral.sh/uv/), [just](https://just.systems/), git and, for the image and
integration recipes, docker.

```sh
just setup                  # install Python and the locked dependencies, enable the git hooks
just check                  # format, lint, types, OpenAPI drift and the unit tier
just test-integration-app   # black-box tests against the service and a stub identity provider
just build-image test-image # build the image and run the integration tier against it
just deploy-app             # start the app, a stub identity provider and a telemetry dashboard
just mint-token             # print a token the local app accepts
just undeploy-app           # stop the local stack
```

Then call a protected route:

```sh
curl -H "Authorization: Bearer $(just mint-token)" http://127.0.0.1:8080/greetings/ada
```

Run `just` to list every recipe.

## API documentation

- Published reference: <https://u-ways.github.io/fastapi-app-template/>, built from the committed
  [docs/api/openapi.json](docs/api/openapi.json) on every push to `main`.
- Live docs of a local run: `http://127.0.0.1:8080/docs` (Swagger UI, with **Authorize** for a token
  from `just mint-token`) and `http://127.0.0.1:8080/redoc`.

## Project structure

```text
.
├── src/app/                 the service
│   ├── main.py              application factory: settings, telemetry, middleware and routes
│   ├── settings.py          every environment variable, validated
│   ├── auth.py              bearer authentication and the JWKS cache
│   ├── context.py           the per-request wide event
│   ├── telemetry.py         OpenTelemetry providers and OTLP export
│   ├── metrics.py           Prometheus metrics
│   ├── health/              the health contract and checks
│   └── greetings/           the demo resource
├── tests/
│   ├── unit/                in-process tests and repository contract tests
│   ├── integration/         black-box tests against a process or the image
│   └── manifests/           tests on the rendered Kubernetes manifests and Workload
├── scripts/                 scripts the recipes call
├── deploy/kubernetes/       kustomize base plus the monitoring and canary components
├── docs/                    guides, ADRs and the committed OpenAPI document
├── .github/                 workflows, the toolchain action, rulesets and community files
├── Dockerfile               the image build
├── compose.yaml             the local stack
├── workload.yaml            the OpenChoreo workload descriptor
├── catalog-info.yaml        the catalogue entity and its owning team
└── justfile                 the command surface
```

## Testing approach

- **Unit tier** (`just test-app`): in-process tests through FastAPI's test client, with HTTP stubs and
  in-memory telemetry exporters, plus contract tests that keep the repository's conventions (recipe
  names, pins, workflow permissions, docs) in step. Branch coverage must stay at 85% or more.
- **Integration tier** (`just test-integration-app`): black-box tests against `python -m app` with a
  stub identity provider in a container and a stub OTLP receiver, through HTTP and the log output only.
- **Image tier** (`just build-image test-image`): the same integration tests against a hardened
  container of the image, plus image-only checks (user, labels, no build tools, health check, graceful
  stop).
- **Manifests** (`just check-manifests`): renders the Kubernetes manifests and the OpenChoreo Workload
  with pinned tools in hardened containers, then validates them with kubeconform, tests the canary
  analysis queries with `promtool` and runs `tests/manifests` on the renders. It needs a container
  runtime and network access to the pinned schemas.

CI runs exactly these recipes: `Validate` runs `just check` and `just check-manifests`, and `Build` the
integration and image tiers. See [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md#testing-strategy).

## Documentation

| Document | What it covers |
|---|---|
| [TEMPLATE.md](docs/TEMPLATE.md) | what the bootstrap does and the customisation checklist |
| [CONTRIBUTING.md](docs/CONTRIBUTING.md) | prerequisites, conventions, recipes, hooks and editor set-up |
| [CONFIGURATION.md](docs/CONFIGURATION.md) | every environment variable |
| [AUTHENTICATION.md](docs/AUTHENTICATION.md) | bearer tokens, keys and local tokens |
| [OBSERVABILITY.md](docs/OBSERVABILITY.md) | health, logs, traces and metrics |
| [OPENAPI.md](docs/OPENAPI.md) | the committed API document and GitHub Pages |
| [IMAGE.md](docs/IMAGE.md) | the container image and the local stack |
| [RELEASING.md](docs/RELEASING.md) | versions, tags and releases |
| [PLATFORM.md](docs/PLATFORM.md) | the platform contract: OpenChoreo, ownership, Kubernetes manifests, coverage evidence and canary drills |
| [adr/](docs/adr/README.md) | architecture decision records |

## Releasing

Every `main` build publishes `ghcr.io/u-ways/fastapi-app-template:<sha>`. Pushing a `vX.Y.Z` tag
promotes that image to `:X.Y.Z` and creates a GitHub release, without rebuilding. See
[docs/RELEASING.md](docs/RELEASING.md).

## Contributing

Contributions are welcome. Read [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md), use Conventional Commits
and fill in the pull request template. Report vulnerabilities privately, as [SECURITY.md](SECURITY.md)
explains.

## Licence

[MIT](LICENSE)
