# Spec Delta: container-image

## Purpose

Defines how the service is packaged and run as a container. Any orchestrator, including the
oss-platform's admission policies, can rely on a small, non-root, labelled and self-describing image
that is built once and identified by the commit it was built from.

## ADDED Requirements

### Requirement: Minimal runtime image
The image SHALL be built in stages from a committed `Dockerfile`. Its final stage SHALL hold only
the Python interpreter, the project's installed runtime dependencies and the app package. It SHALL
NOT hold uv, compilers, dev dependencies, tests, the source tree, `.git` or any `.env` file.

#### Scenario: No build tooling at runtime
- **WHEN** the image-only tests inspect a container of the built image
- **THEN** `uv` is not on `PATH`, `pytest` cannot be imported and no `.env` file exists anywhere in the filesystem

### Requirement: Non-root, read-only friendly runtime
The image SHALL run as user and group 65534. The service SHALL start and serve requests when the
container runs with a read-only root filesystem, all capabilities dropped and `no-new-privileges`.

#### Scenario: Image user
- **WHEN** `docker image inspect` reads the built image
- **THEN** `.Config.User` is `65534:65534`

#### Scenario: Hardened run
- **WHEN** the image runs with `--read-only --cap-drop ALL --security-opt no-new-privileges`
- **THEN** `GET /health/liveness` answers 200 and the process inside runs with UID 65534

### Requirement: Fixed port and zero-argument start
The image SHALL declare `EXPOSE 8080`, set `HOST=0.0.0.0` and `PORT=8080`, and start the service
when run with no command or arguments.

#### Scenario: Plain run
- **WHEN** the image runs with only `-p 127.0.0.1:8080:8080` and `AUTH_ENABLED=false`
- **THEN** `GET http://127.0.0.1:8080/health` answers 200

### Requirement: OCI labels describe the build
The image SHALL carry these labels, set from build arguments:
- `org.opencontainers.image.title`: the app name;
- `org.opencontainers.image.description`;
- `org.opencontainers.image.version`: the build version;
- `org.opencontainers.image.revision`: the full git SHA;
- `org.opencontainers.image.created`: the commit timestamp as RFC 3339 UTC;
- `org.opencontainers.image.source`: the repository URL;
- `org.opencontainers.image.licenses`.

#### Scenario: Labels after a local build
- **WHEN** `just build-image` runs on a clean checkout and the image is inspected
- **THEN** `org.opencontainers.image.revision` equals `git rev-parse HEAD`, `org.opencontainers.image.version` equals `DEV-SNAPSHOT`, and all seven labels are non-empty

### Requirement: Source label works without a git remote
The `org.opencontainers.image.source` label SHALL come from `GITHUB_REPOSITORY` when it is set,
otherwise from the `Repository` entry of `[project.urls]` in `pyproject.toml`, otherwise it SHALL be
`unknown`. A build SHALL never fail for lack of a git remote.

#### Scenario: Build in a copy without a remote
- **WHEN** `just build-image` runs in a fresh `git init` copy with no `origin` remote and no `GITHUB_REPOSITORY`
- **THEN** the build succeeds and `org.opencontainers.image.source` equals the `Repository` URL from `pyproject.toml`

### Requirement: Build metadata reaches the runtime
The image SHALL set `BUILD_VERSION`, `BUILD_SHA` and `BUILD_DATE` from the same build arguments as
the labels, so that `/health` reports them without extra configuration.

#### Scenario: Health shows the image's build
- **WHEN** a container of an image built from commit `abc…` runs and a client sends `GET /health`
- **THEN** `metadata.buildSha` equals the full SHA of that commit and `version` equals the image's version label

### Requirement: Container health check
The image SHALL declare a `HEALTHCHECK` that probes `/health/liveness` on the configured port
without a shell or extra binaries. A healthy container SHALL report `healthy` within 30 seconds of
starting.

#### Scenario: Container becomes healthy
- **WHEN** the image starts with default settings and `AUTH_ENABLED=false`
- **THEN** `docker inspect --format '{{.State.Health.Status}}'` reports `healthy` within 30 seconds

### Requirement: Graceful container stop
A container of the image SHALL exit with code 0 when it is stopped with the default stop signal and a
timeout longer than `SHUTDOWN_GRACE_SECONDS`. This SHALL hold whether the service runs as PID 1 or
under an init process.

#### Scenario: docker stop
- **WHEN** a running container is stopped with `docker stop --time 20`
- **THEN** its exit code is 0

#### Scenario: Stop under an init process
- **WHEN** a container started with `docker run --init` is stopped with `docker stop --time 20`
- **THEN** its exit code is 0

### Requirement: Image tags
Local builds SHALL be tagged `<app-name>:DEV-SNAPSHOT` unless `IMAGE_ID` overrides this. Published
images SHALL be tagged `ghcr.io/<owner>/<repo>:<full git SHA>`, with the repository path
lower-cased. Where the matching release does not exist yet, they SHALL also be tagged
`ghcr.io/<owner>/<repo>:<.project-version>`. Image tags never carry the `v` prefix that git release
tags use. Once release `v<X.Y.Z>` exists, the image tag `<X.Y.Z>` SHALL stay on the released image.

#### Scenario: Default local tag
- **WHEN** `just build-image` runs with no `IMAGE_ID` set
- **THEN** the image `<app-name>:DEV-SNAPSHOT` exists locally

#### Scenario: Mixed-case owner
- **WHEN** CI builds for the repository `Example-Org/My-Service`
- **THEN** the image path is `ghcr.io/example-org/my-service`

### Requirement: Pinned base images
Every `FROM` in the `Dockerfile` SHALL name its image by tag and `sha256` digest. The Python minor
version that the image installs SHALL equal the one in `.python-version`.

#### Scenario: Unpinned base rejected
- **WHEN** a `FROM python:3.15-slim` line without a digest is committed and `just check` runs
- **THEN** the repository contract tests fail

### Requirement: Clean build context
The build context SHALL be an allow-list: only `pyproject.toml`, `uv.lock` and `src/` are sent to the
builder. Local `.env` files, `.venv`, `build/` and `.git` SHALL never be part of it. `pyproject.toml`
SHALL NOT reference any file outside that allow-list, for example through `readme` or
`license-files`.

#### Scenario: Local secrets stay local
- **WHEN** a developer has a `.env` with secrets in the working tree and runs `just build-image`
- **THEN** no layer of the resulting image contains that file

#### Scenario: Project metadata points outside the context
- **WHEN** `readme = "README.md"` is added to `pyproject.toml` and `just check` runs
- **THEN** the repository contract tests fail and name the field

### Requirement: Run the image locally
`just run-image-container` SHALL run the local image in the foreground with the service port
published on `127.0.0.1` only. The container SHALL be removed on exit.

#### Scenario: Local port binding
- **WHEN** `just run-image-container` is running
- **THEN** the service answers on `127.0.0.1:8080` and the published port is not bound to `0.0.0.0`

### Requirement: Local stack with identity and telemetry
`just deploy-app` SHALL start three services with compose: the local image, a stub OIDC server and
an OpenTelemetry dashboard, with every port bound to `127.0.0.1`. The dashboard SHALL receive OTLP
over HTTP only. Every published host port SHALL be overridable through an environment variable. The
recipe SHALL wait until the app is healthy, then print the app, docs, dashboard and token URLs.
`just undeploy-app` SHALL stop and remove them.

#### Scenario: Stack comes up
- **WHEN** a developer runs `just build-image` and then `just deploy-app`
- **THEN** the recipe exits 0 once the app container is healthy, and the printed URLs answer on 127.0.0.1

#### Scenario: Tear down
- **WHEN** a developer runs `just undeploy-app`
- **THEN** no container from the stack is left running

#### Scenario: Default ports already taken
- **WHEN** a developer runs `just deploy-app` with `APP_PORT`, `OIDC_PORT`, `DASHBOARD_PORT` and `OTLP_HTTP_PORT` set to free ports
- **THEN** the stack comes up on those ports and `just mint-token` still returns a token the app accepts

### Requirement: Local tokens for manual testing
`just mint-token` SHALL print an access token from the local stub OIDC server that the locally
deployed app accepts. The token SHALL be printed as the only line on stdout, so it can be used in
`curl` or in Swagger UI's Authorize dialog.

#### Scenario: Calling a protected route locally
- **WHEN** the stack is deployed and a developer runs `curl -H "Authorization: Bearer $(just mint-token)" http://127.0.0.1:8080/greetings/ada`
- **THEN** the response is 200

#### Scenario: Telemetry visible locally
- **WHEN** the stack is deployed and the developer makes an authenticated request
- **THEN** the dashboard shows a trace and a structured log for that request under the app's service name
