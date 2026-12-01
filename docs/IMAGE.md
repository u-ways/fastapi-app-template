# Container image

- [How it is built](#how-it-is-built)
- [What it guarantees](#what-it-guarantees)
- [Tags](#tags)
- [Checking an image](#checking-an-image)
- [Running it](#running-it)
- [The local stack](#the-local-stack)
- [Reaching the stack from another machine](#reaching-the-stack-from-another-machine)
- [GHCR visibility](#ghcr-visibility)

## How it is built

`just build-image` builds the `Dockerfile` in three stages:

| Stage | Base (pinned by digest) | What happens |
|---|---|---|
| `uv` | `ghcr.io/astral-sh/uv:0.13.10` | provides the pinned uv binary; this line is the single source of the uv version |
| `builder` | `debian:trixie-slim` | uv installs CPython `PYTHON_VERSION` (3.15, checksum-verified), drops the parts a service never uses (tests, Tk, pip, headers), and syncs the locked runtime dependencies and the project into `/opt/venv` with bytecode compiled |
| `runtime` | `gcr.io/distroless/cc-debian13` | copies `/opt/python` and `/opt/venv` onto a base with glibc and the C/C++ runtime, and no shell or package manager |

The build context is an allow-list (`.dockerignore`): only `pyproject.toml`, `uv.lock` and `src/` are
sent, so a local `.env`, `.venv`, `build/` or `.git` never reaches a layer.

All three bases are multi-architecture, and the builder finds the interpreter without naming an
architecture, so `just build-image` works on `amd64` and `arm64` hosts (an Apple Silicon Mac, for
example). CI builds and publishes `linux/amd64` only.

> [!NOTE]
> The runtime is distroless because the Debian slim Python base carried 82 high-severity findings
> (none fixable) against the platform's admission limit of at most 3. The distroless base brings that
> down to 18, all in Debian base packages marked `wont-fix`, with no critical findings. Images that
> must pass a stricter admission gate need a time-boxed exclusion or a newer base digest; Dependabot
> proposes base updates weekly.

## What it guarantees

| Property | Value |
|---|---|
| User | `65534:65534`, and it works with a read-only root filesystem, all capabilities dropped and `no-new-privileges` |
| Port | `EXPOSE 8080`, `HOST=0.0.0.0`, `PORT=8080`; starts with no arguments |
| Health check | `python -m app.probe` against `/health/liveness`; healthy within about 10 seconds |
| Stop | exits 0 on `docker stop` (SIGTERM) within `SHUTDOWN_GRACE_SECONDS` (15), as PID 1 or under `--init` |
| Contents | the interpreter, the runtime dependencies and the `app` package; no uv, compilers, tests, dev dependencies or `.env` |
| Labels | `org.opencontainers.image.{title,description,version,revision,created,source,licenses}` |
| Runtime metadata | `BUILD_VERSION`, `BUILD_SHA` and `BUILD_DATE` match the labels, so `/health` reports them |

`created` is the commit time in UTC, not the build time, so rebuilding a commit gives the same labels.
`source` comes from `GITHUB_REPOSITORY`, else the `Repository` URL in `pyproject.toml`, else `unknown`;
a build never depends on a git remote.

## Tags

| Where | Tag | Moves? |
|---|---|---|
| local build | `<app>:DEV-SNAPSHOT`, or `IMAGE_ID` | yes |
| every `main` build | `ghcr.io/<owner>/<repo>:<full git sha>` | never |
| every `main` build until released | `ghcr.io/<owner>/<repo>:<.project-version>` | yes, until `v<version>` exists |
| release `vX.Y.Z` | `ghcr.io/<owner>/<repo>:X.Y.Z` re-points to the released commit's image | never after the release |

Image tags never carry the `v` that git release tags use. Deploy by SHA or digest, never by the
moving version tag. The repository path is lower-cased (`Example-Org/My-Service` becomes
`ghcr.io/example-org/my-service`).

## Checking an image

```sh
just build-image
docker image inspect fastapi-app-template:DEV-SNAPSHOT --format '{{.Config.User}}'          # 65534:65534
docker image inspect fastapi-app-template:DEV-SNAPSHOT --format '{{json .Config.Labels}}'   # the seven OCI labels
git rev-parse HEAD                                                                          # equals the revision label
just test-image                                                                             # the full image test suite
```

## Running it

```sh
just run-image-container   # foreground, hardened, on 127.0.0.1:8080; reads .env when present
```

The recipe runs `--read-only --cap-drop ALL --security-opt no-new-privileges` and publishes the
port on `127.0.0.1` only. Without an identity provider, put `AUTH_ENABLED=false` in `.env`, or use the
local stack below.

## The local stack

`just deploy-app` starts three containers with compose and waits until the app is healthy:

| Service | Host port (override) | What |
|---|---|---|
| `app` | `127.0.0.1:8080` (`APP_PORT`) | the image (`IMAGE_ID`), hardened, exporting OTLP to the dashboard |
| `oidc` | `127.0.0.1:8085` (`OIDC_PORT`) | [mock-oauth2-server](https://github.com/navikt/mock-oauth2-server), the stub identity provider |
| `dashboard` | `127.0.0.1:18888` (`DASHBOARD_PORT`), OTLP/HTTP on `127.0.0.1:4318` (`OTLP_HTTP_PORT`) | the [Aspire dashboard](https://aspiredashboard.com/) for traces, logs and metrics |

```sh
just build-image deploy-app                                                       # build and start the stack
curl -H "Authorization: Bearer $(just mint-token)" http://127.0.0.1:8080/greetings/ada   # call a protected route
just undeploy-app                                                                 # stop and remove it
```

When a default port is taken, set the override variables for both `deploy-app` and `mint-token`, for
example `export APP_PORT=18081 OIDC_PORT=18086`.

## Reaching the stack from another machine

Ports are never published beyond `127.0.0.1`. Use SSH local forwarding with **identical** local and
remote port numbers:

```sh
ssh -L 8080:127.0.0.1:8080 -L 8085:127.0.0.1:8085 -L 18888:127.0.0.1:18888 <host>
```

> [!WARNING]
> The stub identity provider writes the URL it was called on into the token's `iss`. A token minted
> through a different local port carries an issuer the app rejects with `401`.

## GHCR visibility

New GHCR packages start private, even in public repositories. Platforms that pull anonymously need the
package to be public: *Package settings → Change visibility → Public*, once, after the first publish.
The `Release` workflow logs in before it checks the image, so releases work either way.

___

[Back to the README](../README.md) · [ADR 005](adr/005-build-the-image-once-and-promote-it.md)
