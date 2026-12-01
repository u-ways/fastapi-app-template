# Design: rebuild-template

## Context

The proposal explains why the rebuild is needed (see proposal.md, "Why"). This section records the
facts that shape the approach. They were checked on 1 December 2026.

- **Repository state.** `u-ways/fastapi-app-template` is public, MIT-licensed and has
  `is_template=true`. It has 8 commits and the tags `0.1.0` and `0.1.1`, each with a release. It also
  has a stale `2-remake-…` branch and a `gh-pages` branch that serves a ReDoc page. `main` has classic
  protection: 1 approval is required, force pushes are allowed and no checks are required.
  `default_workflow_permissions` is `write`, and secret scanning is off. Issue #2 holds the
  remake backlog.
- **Backup.** A local `git bundle` of the old history exists outside the repository. It is verified
  before anything destructive runs.
- **Consumers of this change:**
  - oss-platform's `osp` CLI creates app repositories from this template with the workstation's
    `gh` login.
  - OpenChoreo runs the images. The `add-platform-integration` change adds the component
    descriptor, `catalog-info.yaml` and the `commit-sha` annotation.
  - Gatekeeper requires non-root images.
  - Argo Rollouts' Prometheus AnalysisTemplate reads the HTTP error rate.
- **Sibling dependency.** `u-ways/oss-security-workflows` is being specified at the same time
  (`add-security-workflow`) and has no release yet. Its in-flight design (D2, D13, D17) already
  fixes the caller's side: the four base permissions (`actions: read`, `contents: read`,
  `pull-requests: write`, `security-events: write`); the inputs `image`, `image-artifact`,
  `runs-on` and `timeout-minutes`; an `image-id` output for a scanned tar; and no set-up hook,
  because v1 reads `uv.lock` directly and never runs repository code. Spike S3 confirms these
  against the release that CI pins.
- **Tooling.** The workstation has `just` 1.56, uv 0.12.6, docker 29, gh and node 24. uv 0.12.6
  only offers `cpython-3.15.0rc1` for 3.15 and quietly selects it, so local work needs uv 0.13 or
  later (D4, `just setup`). CI runs on GitHub-hosted `ubuntu-26.04`, which is generally available.
  That runner image ships Python 3.14 and has neither uv nor just, so every job that runs a recipe
  sets the toolchain up first. No step needs the homelab server.
- **Host firewall.** The workstation and the homelab server both run ufw with inbound traffic denied
  by default, which drops traffic from Docker bridge networks to the host. Hosted runners have no
  such firewall, so a test that only works without it would pass in CI and fail locally (D19).
- **Upstream behaviour checked in the pinned releases:**
  - FastAPI 0.165.0 ships native OpenTelemetry in `fastapi.telemetry`, and `opentelemetry-api` is
    now one of its hard dependencies. The native layer wraps the whole application, outside every
    user middleware, and turns itself on as soon as an SDK provider is installed. Its `exclude`
    option is a function that receives the ASGI scope. Read in the 0.165.0 wheel (D9).
  - uvicorn 0.55.0 restores the original signal handlers after a graceful shutdown and then
    re-raises the captured signal, so a child process exits with status -15 unless a handler is in
    place (D12).
  - Starlette 1.10.0's `TestClient` prefers `httpx2` and warns when it falls back to `httpx` (D19).
  - New GHCR packages start private, and artefact attestations in private repositories need an
    enterprise plan (D15, D17).

## Goals / Non-Goals

**Goals:**

- Every requirement in the five delta specs is proven by an automated test or a check run by
  `just check`, `just test-image` or CI, with two exceptions:
  - The scenarios "Generated repository" and "Initial commit" (template-bootstrap) need a real
    repository created from the template. oss-platform's `add-osp-cli` and `add-capstone-demo`
    prove them by running `osp app create`. A one-off throwaway-repository check also runs after
    the merge, with the owner's approval (tasks.md, "Workflow follow-up").
  - A few repository-settings scenarios ("Direct push rejected", "Settings drift corrected",
    "Moving a release tag", "Vulnerable dependency") can only be shown against the live repository
    once the rulesets are applied at the switch-over. The "Workflow follow-up" in tasks.md runs them
    once, by hand, and records the output in the closing comment of issue #2.
- One command surface. A contributor who runs `just check` and `just build-image test-image` locally
  has run what CI runs.
- Every version is named exactly in one place per ecosystem. Contract tests keep derived values in
  step.
- A generated repository is green on its first push with no manual edits.

**Non-Goals:**

- Kubernetes manifests, OpenChoreo descriptors and `catalog-info.yaml`. These belong to
  `add-platform-integration`.
- Persistent storage, background jobs, CORS, rate limiting and RFC 9457 problem responses. FastAPI's
  default `{"detail": …}` error body is kept.
- Multi-arch images, image signing (provenance attestation only), SBOM attestation (the security
  workflow produces SBOMs as artefacts) and remote build caches.
- Committed PyCharm project files (see Decision 16).

## Decisions

### D1. Fresh history on a side branch, switched in once it is green

The steps are:

1. A signed orphan **seed** commit starts a new branch, `fresh-main`. It holds `LICENSE`, a stub
   `README.md`, `.gitignore` and the `openspec/` tree exactly as it is on the old `main`, so the
   merged specs survive. The old `main` stays untouched, so the public template keeps working while
   the rebuild is in progress.
2. The rebuild is built on `feat/rebuild-template` from the seed and goes through an ordinary pull
   request against `fresh-main`: CI runs, the change is reviewed and squash-merged.
3. Once that merge is green, `main` is force-updated to `fresh-main` in one step, before the
   rulesets that forbid force pushes are applied. `fresh-main` is then deleted.

**Build note (1 December 2026).** The owner's build plan replaced steps 1 and 2 for this change: the
rebuild was built on a local orphan branch, `rebuild`, whose first commit is the seed commit above,
and was reviewed there; the publish step then force-updates `main` from it before the rulesets
exist. No `fresh-main` branch or pull request was created, so the pull-request CI in step 2 becomes
the first `main` run after the switch-over.

The rulesets are therefore applied at the switch-over rather than as soon as the pull request's CI
first passes: the default-branch ruleset targets `main`, and its admin bypass works through pull
requests only, so applying it earlier would block the force-update.

**Alternatives:**

- Force-push the finished tree in one step. Rejected: this skips PR CI and review. (For this change
  the owner's build plan took this path anyway, as the build note says: the review ran on the local
  `rebuild` branch and CI runs first on `main`, before the rulesets are applied.)
- Replace `main` with the seed first and build on top of it. Rejected: the template, and everything
  that consumes it, would be broken for the whole build, and a build that runs short would leave it
  broken.
- Rewrite in place on top of the old history. Rejected: the owner chose a fresh history. The old
  tags would also clash with the new `v`-prefixed scheme.

### D2. Python 3.15 and a `src/app` package with a fixed import name

`.python-version` is `3.15` and `requires-python = ">=3.15,<3.16"`. The image installs CPython 3.15
(3.15.2 with uv 0.13.10) with uv onto a distroless runtime; spike S2 took the D13 fallback.

The import package is always `app` (`src/app`). Only the distribution name changes per repository.
The distribution name is written once in code, as `DISTRIBUTION = "fastapi-app-template"` in
`src/app/__init__.py`. The bootstrap rewrites that file like any other listed file, and a contract
test keeps the constant equal to `[project].name` in `pyproject.toml`. Runtime identity defaults
come from it:

- `APP_NAME` defaults to `DISTRIBUTION`;
- `APP_DESCRIPTION` defaults to `importlib.metadata.metadata(DISTRIBUTION)["Summary"]`.

The bootstrap therefore never renames Python modules.

`importlib.metadata.packages_distributions()` cannot be used for this lookup. Under uv's default
editable install, the distribution's `RECORD` lists only a `.pth` file, so the `app` package maps to
no distribution. The lookup works only in the non-editable image, which would hide the failure until
the first local run. A unit test reads both defaults under the editable install that `uv run` uses.

**Alternatives:**

- Python 3.14. This is the fallback if spike S1 fails; 3.15.2 is the latest stable release (3.15.0
  shipped in October 2026).
- A per-repository package name. Rejected: renaming modules is the most error-prone part of any
  template bootstrap and buys nothing for a deployable service.
- Look the distribution up from the import package at run time. Rejected for the reason above.

### D3. uv as the Python toolchain and `uv_build` as the backend

uv handles the interpreter install, the lock (`uv.lock`), the virtual environment and the build. The
build backend is `uv_build>=0.13.10,<0.14` with `module-name = "app"`. `pyproject.toml` pins direct
dependencies exactly (`==`). `uv.lock` pins the transitive ones. Every recipe uses
`uv run --locked`.

The pyproject `version` is fixed at `"0.0.0"` with a comment. The service version lives only in
`.project-version`. Neither `uv_build` nor anything else reads the pyproject version, and keeping a
second copy would drift.

There is deliberately **no** `[tool.uv] required-version`. Dependabot's uv support is documented
against uv 0.11, so a stricter floor would stop it re-locking. The floor for people is enforced by
`just setup` instead (D4).

`pyproject.toml` references no file outside the image build context (D13). It has no `readme` and
no `license-files`; the licence is the SPDX expression `license = "MIT"`. It has no `authors`, so the
template owner's handle does not leak into generated projects. `[project.urls]` holds
`Repository = "https://github.com/u-ways/fastapi-app-template"`, which the bootstrap rewrites and
`just build-image` falls back to (D13). A contract test enforces each of these.

**Alternatives:**

- Poetry. Rejected: slower, needs a second tool to install Python, and the old setup was the onboarding
  pain in issue #2.
- Hatchling with version-from-file. Rejected: an extra backend just to read one file.

### D4. `just` as the only command surface

The justfile starts with `default: @just --list`. Recipes are grouped (`[group('…')]`), and each has
a doc comment. Recipe names follow `[verb]-[noun]`, with `setup` and `check` as the only bare verbs.
The first word must be on an allowed verb list, held once in the contract tests and documented in
`docs/CONTRIBUTING.md`: `apply`, `bootstrap`, `build`, `check`, `configure`, `deploy`, `export`,
`format`, `install`, `load`, `mint`, `promote`, `publish`, `report`, `render`, `run`, `save`, `set`,
`show`, `test`, `undeploy` and `verify`. `render`, `set` and `report` are there for
`add-platform-integration`.

Rules for recipe bodies:

- Stay within features available in just 1.40 or later, because the workstation has 1.56. The
  functions used (`env`, `read`, `trim`, `lowercase`, `quote`) were checked against 1.56.
- Interpolate a recipe parameter only as `{{quote(param)}}`. just substitutes `{{…}}` into the shell
  text before bash runs, so `"{{msg}}"` lets `$(…)` in the value execute; this was reproduced with
  just 1.56, and `quote()` was checked to pass the value through literally. A contract test fails on
  any parameter interpolated without `quote()`. Variadic parameters use `[positional-arguments]` and
  `"$@"` instead.
- Keep bodies and `scripts/*.sh` compatible with bash 3.2, the macOS system shell. The onboarding
  check (D16) runs `just setup` and `just check` on macOS to prove it.
- `just setup` reads the uv version from the `Dockerfile` pin and fails, printing `uv self update`,
  when the version that `uv --version` reports has a lower minor version. It then runs
  `uv run --locked python -c 'import sys; sys.exit(sys.version_info.releaselevel != "final")'` and
  fails on a pre-release interpreter. A missing docker or podman is a warning, because only the
  image, integration and local stack recipes need one.

`.python-version` stays at the minor version (`3.15`) rather than the patch. With uv 0.13 or later
that resolves to the newest final 3.15 release, and Dependabot's base-image updates do not need a
matching edit.

**Alternative:** GNU Make, the old repository's choice. Rejected because the owner chose just for
all three repositories, and just has listing, grouping and arguments built in.

### D5. FastAPI code-first OpenAPI with a committed snapshot

FastAPI generates the document. `docs/api/openapi.json` is committed: sorted keys, two-space indent
and a trailing newline. `info.version` is taken from `.project-version` and `info.title` from
`app.DISTRIBUTION` (D2). `just check-openapi` fails on drift. The live service still serves its own
`/openapi.json` with `info.version` set to `BUILD_VERSION`.

**Alternative:** a hand-written schema-first `openapi.yml` with tokens. Rejected because it fights
FastAPI, doubles the work of every route change, and the snapshot already makes API changes visible
in review.

### D6. Authentication: our own ASGI middleware plus PyJWT, with an async JWKS cache

- The middleware rejects every path not in `OPERATIONAL_PATHS` unless a valid bearer token is present,
  which makes the service secure by default. It checks WebSocket handshakes the same way, closing a
  refused one with 1008 (or 1013 when no keys can be fetched); only lifespan events pass unchecked.
- Keys come from our own `JwksCache`:
  - It uses the shared `httpx.AsyncClient`, so fetches are async, traced and stubbable with respx.
  - It reads from `OIDC_JWKS_URL`, or discovers it through `/.well-known/openid-configuration`.
  - It keeps keys for a TTL and refreshes on an unknown `kid` at most once every 30 seconds.
  - A failed fetch with nothing cached returns 503. Any failed fetch backs off for 5 seconds, during
    which cached keys keep serving, and requests whose key is cached never queue behind a fetch in
    flight, so a hanging issuer costs one waiting request per back-off window.
- Verification uses `jwt.decode`. It checks `algorithms` from settings, `issuer`, `audience` and
  `leeway`, and requires `exp` and `iat`.
- The connection's `state.principal` holds the claims. A `CurrentPrincipal` dependency exposes them to
  HTTP and WebSocket handlers.
- OpenAPI security is added by a custom `app.openapi` function:
  - a `bearerAuth` scheme in `components.securitySchemes`;
  - global security set to `bearerAuth`;
  - `security: []` on allow-listed operations;
  - a `401` response on every protected operation.

**Alternatives:**

- `PyJWKClient`. Rejected: it does synchronous urllib calls on the event loop and cannot be stubbed
  with respx.
- Per-router `Depends(HTTPBearer)`. Rejected: protection becomes opt-in, so a forgotten dependency
  is a hole.
- `joserfc`. A good library, but PyJWT is the more common choice and does everything we need.

### D7. One set of operational paths, one middleware stack

`OPERATIONAL_PATHS = {"/health", "/health/liveness", "/metrics", "/docs", "/docs/oauth2-redirect",
"/redoc", "/openapi.json"}` is defined once in `app/paths.py`, with `is_operational(scope)`. It is
the anonymous allow-list, the wide-event and metrics exclusion list, the fault-injection exclusion
list, and the tracing exclusion (FastAPI's `telemetry={"exclude": is_operational}`, D9). Paths are
compared exactly against `scope["path"]`, with no prefix matching and no normalisation, so
`/health/../greetings/alice` is not operational.

The request path runs from outermost to innermost. All middleware is pure ASGI, never
`BaseHTTPMiddleware`, so streaming and exceptions behave.

1. **FastAPI's native telemetry.** It is not a middleware we add: FastAPI wraps the whole
   application with it, outside every user middleware, so the server span is already active when
   the layers below run.
2. **`RequestContextMiddleware`.**
   - Opens the per-request wide-event context (a `contextvars.ContextVar`) and times the request.
   - Adds the `traceresponse` header.
   - On completion, or on an exception, it records the Prometheus metrics and writes the wide event,
     then re-raises any exception so Starlette answers 500.
   - Route templates come from `scope["route"].path` after routing. When auth rejects a request
     before routing, they come from matching `app.routes`. Otherwise the template is `unmatched`.
   - The method label is the request method when it is one of the ten standard methods that
     FastAPI's telemetry also recognises, and `_OTHER` otherwise.
3. **`AuthenticationMiddleware`.** Rejected requests are still logged and counted, because (2) is
   outside (3).
4. **`FaultInjectionMiddleware`.** It is inside auth, so only authenticated, non-operational requests
   are counted as eligible.
5. FastAPI routing.

### D8. Health contract as a small pluggable module

- `app/health/models.py` defines `Status(StrEnum)` (`UP`, `WARN`, `DOWN`), `Check`, `HealthResponse`
  and `HealthMetadata(buildSha, buildDate)`.
- `HealthCheck` is a `Protocol` with `name`, `description` and `async check() -> Status`.
- Checks run concurrently with `asyncio.gather` under a 2-second budget each, so `/health` answers
  within about 2 seconds whatever a check does. An exception or a timeout counts as `DOWN`.
- `GET /health` serialises the response and returns 503 when the status is `DOWN`. `HEAD /health` is
  a separate handler that returns an empty `Response`. `/health/liveness` returns `Response(200)`.
- Built-in checks:
  - `AuthenticationCheck` (`WARN` when disabled);
  - `FaultInjectionCheck` (`WARN` when enabled);
  - `HttpDependencyCheck`, one per `HEALTH_DEPENDENCY_URLS` entry. It does a GET with a
    1.5-second timeout, maps 2xx and 3xx to `UP` and anything else to `WARN`, and caches the result
    for 10 seconds behind an `asyncio.Lock`. It calls the shared client inside
    `opentelemetry.instrumentation.utils.suppress_http_instrumentation()`, because health traffic is
    not traced and an uncached probe would otherwise start a new root client span.
- `HttpDependencyCheck` is also the template's example of outbound calls and HTTP stubbing (issue #2).
- **Probe timing contract.** Kubernetes' default readiness `timeoutSeconds` is 1. Because `/health`
  can take up to about 2 seconds when a dependency is slow, the readiness probe that
  `add-platform-integration` renders must use `timeoutSeconds: 3` or more (it currently uses 3). A
  slow dependency then gives `WARN` instead of removing the pod from service. oss-platform's
  golden-path type leaves Kubernetes' 1 s default, which is enough only while
  `HEALTH_DEPENDENCY_URLS` is empty; `add-platform-integration` D11 records this for the platform. Refreshing the checks
  in a background task was considered and rejected: it adds a lifecycle to manage, and a bounded
  answer time is enough.

### D9. Telemetry: an OpenTelemetry SDK set up in code, FastAPI's native instrumentation, OTLP/HTTP only

`app/telemetry.py` builds a `Resource` with `service.name` and `service.version`, merged with
`OTEL_RESOURCE_ATTRIBUTES`. Then:

- `TracerProvider` with the parent-based always-on sampler. It is always installed unless
  `OTEL_SDK_DISABLED=true`, so `traceparent` is honoured and log lines carry ids.
- When `OTEL_EXPORTER_OTLP_ENDPOINT` is set:
  - `BatchSpanProcessor(OTLPSpanExporter())`;
  - `MeterProvider` with `PeriodicExportingMetricReader(OTLPMetricExporter(), 5000 ms)`;
  - `LoggerProvider` with `BatchLogRecordProcessor(OTLPLogExporter())`, bridged from the root logger
    by `opentelemetry.instrumentation.logging.handler.LoggingHandler`. The SDK's own
    `opentelemetry.sdk._logs.LoggingHandler` is deprecated in 1.45.2 and warns on construction, so
    it is not used.
- The logs SDK lives under `opentelemetry.sdk._logs` in 1.45.2. That is an underscore, experimental
  module path, isolated in one function.
- **Server instrumentation is FastAPI's own.** `create_app` passes
  `FastAPI(telemetry={"tracer_provider": …, "meter_provider": …, "logger_provider": …,
  "exclude": is_operational, "logs": False, "auto_configure": False})`:
  - `exclude` gets the ASGI scope, so the exclusion is the exact-path set from D7. Operational paths
    produce no spans and no OTLP metrics.
  - `logs` is off because the wide event (D11) already records every unhandled exception once, and
    the root-logger bridge exports it; FastAPI's own exception log record would duplicate it.
  - `auto_configure` is off because exporters are set up above; leaving it to the environment
    variable `FASTAPI_OTEL_AUTO_CONFIGURE` could add a second exporter.
  - The native layer also maps unknown methods to `_OTHER`, records `http.route` on the server span
    and redacts sensitive query parameters in `url.query`.
  - With `OTEL_SDK_DISABLED=true`, `create_app` passes `tracing`, `metrics` and `logs` as false.
- **Client instrumentation:** `HTTPXClientInstrumentor` on the shared client, so calls made while a
  span is active carry `traceparent`. Health dependency probes suppress it (D8).
- `shutdown_telemetry()` force-flushes and shuts down every provider from the lifespan's shutdown
  branch. FastAPI never shuts down providers that the application passes in.
- Only the `opentelemetry-exporter-otlp-proto-http` exporter is installed. Settings validation
  rejects any `OTEL_EXPORTER_OTLP_PROTOCOL` other than `http/protobuf`.

Unit tests assert exactly one server span for `GET /greetings/{name}` and zero spans of any kind
for every operational path, so a change in FastAPI's behaviour shows up as a failing test.

**Alternatives:**

- `opentelemetry-instrumentation-fastapi` with native telemetry switched off. Rejected:
  - it is a beta package whose classifiers stop at Python 3.14;
  - its `excluded_urls` regexes are matched with `re.search` against the full URL
    (`http://host/health`), so anchored path regexes such as `^/health$` never match;
  - running it next to native telemetry relies on FastAPI's detection of the contrib middleware to
    avoid double spans and metrics.
- Zero-code `opentelemetry-instrument`. Rejected: hard to test, and exclusion and lifecycle become
  implicit.
- The gRPC exporter. Rejected: an extra native dependency (grpcio), and every target, including the
  local dashboard and OpenChoreo's collector, accepts OTLP/HTTP.

### D10. Prometheus `/metrics` alongside OTLP

`prometheus-client` uses a per-app `CollectorRegistry` that holds:

- the process, platform and GC collectors;
- `http_requests_total{method,route,status}` (Counter);
- `http_request_duration_seconds{method,route}` (Histogram with default buckets);
- `app_build_info{version,revision}` (Gauge, set to 1).

Labels are bounded: `route` is a route template or `unmatched`, and `method` is one of the ten
standard methods or `_OTHER` (D7).

`/metrics` is a plain route that returns `generate_latest(registry)`. It is not a mounted sub-app,
which would redirect to `/metrics/`.

This metric contract (names, labels, `unmatched`, `_OTHER` and the operational exclusions) is what
the platform's AnalysisTemplate and Grafana build on. `docs/OBSERVABILITY.md` documents it with one
example alert rule, and a contract test checks that the rule uses only those names and labels. The
canary analysis query is not defined here. It belongs to the hosting platform (oss-platform's
`success-rate` ClusterAnalysisTemplate), so `docs/OBSERVABILITY.md` says so without repeating it.
`add-platform-integration` later adds the repository's single copy, the canary component's
AnalysisTemplate, tests it with `promtool` and points the guide at it, so the repository has one
query to keep correct and this change never links a file that does not exist yet.

The service runs as one process per container, so no Prometheus multiprocess mode is needed.

**Alternatives:**

- The OTel Prometheus exporter. Rejected: it is still a beta package (0.66b2), and semconv-derived
  names (`http_server_request_duration_seconds_count{http_response_status_code=…}`) would make the
  platform queries depend on semconv migrations.
- OTLP metrics only. Rejected: the platform's Prometheus scrapes pods, so Argo Rollouts analysis
  would need a collector hop.

### D11. Logging: standard-library logging with our own JSON formatter

`app/logs.py` configures the root logger once. It uses a `StreamHandler(sys.stdout)` with
`JsonFormatter`, which:

- writes `timestamp` (UTC, RFC 3339 with milliseconds), `level`, `logger`, `message`, `service.name`
  and `service.version`;
- adds `trace.id` and `span.id` from the current span, using the same dotted style as the other
  fields;
- merges an `extra` mapping;
- adds `exception.class` and `exception.stacktrace` when `exc_info` is set.

Uvicorn runs with `log_config=None` and `access_log=False`, so its error logger propagates to root.
Wide events are ordinary log records under the logger `app.wide_event`, with their fields in
`extra`, so they carry `trace.id` and `span.id` like any other line and reach OTLP logs too. A wide
event's `success` is true exactly when the status is below 400 and no `error.code` is set.

**Alternative:** structlog. Rejected: another dependency for something the standard library does in
about 60 lines.

### D12. Settings with pydantic-settings and a fail-fast entry point

`app/settings.py` defines `Settings(BaseSettings)`. The field names are the lower-case environment
names, and `env_file=".env"`, `extra="ignore"`. Validators enforce:

- `OIDC_ISSUER` and `OIDC_AUDIENCE` are required when `AUTH_ENABLED`;
- `FAULT_EVERY >= 0`;
- `PORT` is in 1–65535;
- the OTLP protocol is `http/protobuf`.

List settings (`AUTH_ALGORITHMS`, `HEALTH_DEPENDENCY_URLS`) are declared as
`Annotated[list[str], NoDecode]` with a `field_validator(mode="before")` that splits on commas and
strips blanks. pydantic-settings 2.16.3 otherwise decodes list values as JSON, and
`AUTH_ALGORITHMS=RS256,ES256` fails with a `SettingsError`; this was reproduced, and the `NoDecode`
form was checked.

`python -m app` (`app/__main__.py`) loads the settings. On a `ValidationError` it prints
`invalid setting <ENV_NAME>: <message>` for each error to stderr and exits with code 2. A
`SettingsError`, raised when a value cannot be parsed at all, gets the same treatment: the variable
name is taken from the error, and no traceback is printed.

It then installs no-op handlers for SIGTERM and SIGINT and calls
`uvicorn.run("app.main:create_app", factory=True, host, port, log_config=None, access_log=False,
proxy_headers=True, forwarded_allow_ips=…, timeout_graceful_shutdown=…, server_header=False)`. The
no-op handlers matter because of a known uvicorn behaviour (0.55.0): after a graceful shutdown,
`Server.capture_signals` restores the original handlers and calls `signal.raise_signal()` with the
captured signal. With Python's default SIGTERM handler, a child process then dies with status -15
and `uvicorn.run` never returns. As container PID 1 it happens to exit 0, only because the kernel
ignores default-action signals for init. With the no-op handler installed first, uvicorn re-raises
into it, `run()` returns after the lifespan shutdown has flushed telemetry, and the process exits 0
in every setting. `test_shutdown.py` proves this as a child process, and the image tests prove it
both as PID 1 and under `docker run --init`. A SIGTERM that arrives before uvicorn has installed its
own handlers, during startup, is ignored; the orchestrator's kill at the end of the grace period
covers that short window.

The settings reference (docs/CONFIGURATION.md and the variable table below) lists every variable
with its default, or marks it as required. A contract test compares `Settings.model_fields` with that
document.

| Variable | Default | Notes |
|---|---|---|
| `APP_NAME` | `app.DISTRIBUTION` | `service.name`, OpenAPI title, `/health` |
| `APP_DESCRIPTION` | the distribution's `Summary` metadata | OpenAPI description |
| `BUILD_VERSION` / `BUILD_SHA` / `BUILD_DATE` | `DEV-SNAPSHOT` / `unknown` / `unknown` | set by the image |
| `HOST` / `PORT` | `127.0.0.1` / `8080` | the image sets `HOST=0.0.0.0` |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | proxies trusted for `X-Forwarded-*` |
| `LOG_LEVEL` | `INFO` | root level |
| `AUTH_ENABLED` | `true` | `false` warns at startup and in `/health` |
| `OIDC_ISSUER` / `OIDC_AUDIENCE` | none (required with auth) | exact `iss`; required `aud` member |
| `OIDC_JWKS_URL` | discovered from the issuer | |
| `AUTH_ALGORITHMS` | `RS256,ES256` | comma-separated; never `none` or HMAC |
| `AUTH_LEEWAY_SECONDS` / `AUTH_JWKS_CACHE_SECONDS` | `30` / `300` | |
| `METRICS_ENABLED` / `DOCS_ENABLED` | `true` / `true` | |
| `HEALTH_DEPENDENCY_URLS` | empty | comma-separated |
| `FAULT_EVERY` | `0` | delivery drills only |
| `SHUTDOWN_GRACE_SECONDS` | `15` | keep below the orchestrator's grace period |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset | export happens only when set |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` | other values fail fast |
| `OTEL_SERVICE_NAME`, `OTEL_RESOURCE_ATTRIBUTES`, `OTEL_SDK_DISABLED` | standard | read by the SDK |

### D13. Container image: uv multi-stage on Debian slim, with distroless as the fallback

**Spike S2 outcome (1 December 2026): the fallback is adopted.** The pinned grype 0.122.1 found
0 critical and 82 high findings (all `wont-fix` in Debian) in an image on the slim base below, above
the platform's admission count (0 critical, at most 3 high). The committed `Dockerfile` therefore
uses three stages: `ghcr.io/astral-sh/uv:0.13.10` (unchanged; still the single uv pin);
a builder on `debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0`
that runs `uv python install ${PYTHON_VERSION}` into `/opt/python` (`UV_PYTHON_PREFERENCE=only-managed`),
removes tests, Tk, pip, headers and `ensurepip` from it, and syncs `/opt/venv`; and a runtime on
`gcr.io/distroless/cc-debian13:latest@sha256:e8343d4a7da8bb210df0c3ea29de38bbadbba6c773bed0cd8bde506fca3a5c44`
(the C/C++ runtime is needed: pydantic-core, cryptography and watchfiles link `libgcc_s`, protobuf's
upb links `libstdc++`). `ARG PYTHON_VERSION=3.15` is the image's Python minor; a contract test keeps it
equal to `.python-version`, and the patch follows the pinned uv. The final image scans at 0 critical
and 18 high, all `wont-fix` in the distroless base's Debian packages (libssl3t64, libc6 and the GCC
runtime), so it passes the security workflow's default `CRITICAL|fixed` gate but is still above the
platform's admission count; oss-platform `add-capstone-demo` D8 surfaces that before staging. Labels,
arguments, user, `HEALTHCHECK` and `CMD` are as in the outline below, which is otherwise superseded.

`Dockerfile` outline:

```dockerfile
# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv
FROM python:3.15.2-slim-trixie@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

FROM base AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /build
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

FROM base AS runtime
ARG APP_NAME APP_DESCRIPTION SOURCE_URL BUILD_VERSION=DEV-SNAPSHOT BUILD_SHA=unknown BUILD_DATE=unknown
LABEL org.opencontainers.image.title="${APP_NAME}" \
      org.opencontainers.image.description="${APP_DESCRIPTION}" \
      org.opencontainers.image.version="${BUILD_VERSION}" \
      org.opencontainers.image.revision="${BUILD_SHA}" \
      org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.source="${SOURCE_URL}" \
      org.opencontainers.image.licenses="MIT"
ENV PATH=/opt/venv/bin:$PATH HOST=0.0.0.0 PORT=8080 \
    BUILD_VERSION=${BUILD_VERSION} BUILD_SHA=${BUILD_SHA} BUILD_DATE=${BUILD_DATE}
COPY --from=builder /opt/venv /opt/venv
USER 65534:65534
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 CMD ["python", "-m", "app.probe"]
CMD ["python", "-m", "app"]
```

Notes on the outline:

- Bytecode is compiled at build time, so a read-only root filesystem works and nothing writes to
  `/tmp`.
- `app.probe` uses `urllib.request` against `http://127.0.0.1:$PORT/health/liveness` and exits 0
  or 1.
- `.dockerignore` starts with `*` and re-includes only `pyproject.toml`, `uv.lock` and `src/`.
  `uv_build` would fail inside the builder if `pyproject.toml` named a file outside that list, so
  D3's rules (no `readme`, no `license-files`) are enforced by a contract test.
- `BUILD_DATE` is the commit time (`git log -1 --format=%cI`, normalised to UTC), not the wall
  clock, so labels are reproducible.
- `just build-image` tags the image `IMAGE_ID`, lower-cased with just's `lowercase()` because
  registry paths must be lower case, and passes:
  - `APP_NAME`, from the justfile `app_name`;
  - `APP_DESCRIPTION`, read from `pyproject.toml` at run time, so the justfile never contains the
    description;
  - `SOURCE_URL`: `https://github.com/<repo>` from `GITHUB_REPOSITORY`; otherwise the `Repository`
    URL in `pyproject.toml`; otherwise `unknown`. It never depends on a git remote, so a fresh
    `git init` copy without `origin` still builds under `bash -euo pipefail`;
  - `BUILD_VERSION`, from `VERSION` (default `DEV-SNAPSHOT`; CI passes `.project-version`);
  - `BUILD_SHA`, from `git rev-parse HEAD`;
  - `BUILD_DATE`.
- Dependabot updates both `FROM` lines because they are literal, not `ARG` indirections.

**Alternatives:**

- `gcr.io/distroless/cc-debian13` plus a uv-managed CPython copied in. This is the fallback if spike
  S2 shows the slim base above the platform's CVE gate (0 critical, at most 3 high).
- Vendor-hardened images whose free tier offers only a moving `latest` tag. Rejected: pins cannot be
  reproduced.
- Gunicorn with workers. Rejected: one process per container suits Kubernetes scaling and keeps
  `/metrics` correct.

### D14. Local stack: compose with mock-oauth2-server and the Aspire dashboard

`compose.yaml` (project name = app name) has three services. Every port binds to `127.0.0.1`, and
every service uses `restart: unless-stopped`.

| Service | Image (pinned by digest) | Host ports | Key settings |
|---|---|---|---|
| `app` | `${IMAGE_ID:-<app>:DEV-SNAPSHOT}` | `${APP_PORT:-8080}` | `read_only`, `cap_drop: [ALL]`, `no-new-privileges`; `OIDC_ISSUER=http://127.0.0.1:${OIDC_PORT:-8085}/default`, `OIDC_JWKS_URL=http://oidc:8080/default/jwks`, `OIDC_AUDIENCE=<app>`, `OTEL_EXPORTER_OTLP_ENDPOINT=http://dashboard:18890` |
| `oidc` | `ghcr.io/navikt/mock-oauth2-server:7.0.2@sha256:95966a61e512c003daa3c884623665c2bbf04f46f85ce97d7ee659384d804202` (MIT) | `${OIDC_PORT:-8085}→8080` | `JSON_CONFIG={"interactiveLogin": false}` |
| `dashboard` | `mcr.microsoft.com/dotnet/aspire-dashboard:13.6.5@sha256:e2b7cf9a4ead932de46c6fa2a289c7d6159cfcf06a51aa65f38253a8fae75407` (MIT) | `${DASHBOARD_PORT:-18888}→18888`, `${OTLP_HTTP_PORT:-4318}→18890` (OTLP/HTTP only; gRPC is not published) | `ASPIRE_DASHBOARD_UNSECURED_ALLOW_ANONYMOUS=true` (safe only because it binds to loopback; checked in spike S6) |

The mock server sets `iss` from the request's host. Tokens minted from the host through
`http://127.0.0.1:8085` therefore carry `iss=http://127.0.0.1:8085/default`. That is why the app
validates that issuer but fetches keys over the compose network.

`just mint-token` POSTs `grant_type=client_credentials` with `client_id=local-dev`,
`client_secret=local-dev` and `scope=<app>` (the mock puts non-OIDC scopes into `aud`). It prints
`access_token`.

Every host port has an override variable, because the defaults (8080, 8085, 18888 and 4318) are
often taken on a developer machine. `just run-app` uses the same variables to point the source run
at the stack (`OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:${OTLP_HTTP_PORT:-4318}`).

To reach the stack from another machine, use `ssh -L` with identical local and remote port numbers,
for example `-L 8080:127.0.0.1:8080 -L 8085:127.0.0.1:8085 -L 18888:127.0.0.1:18888`. The mock server
writes the requesting host and port into `iss`, so a token minted through a different local port
carries an issuer the app rejects with 401. `docs/IMAGE.md` says so. Ports are never published on
all interfaces.

**Alternative:** `grafana/otel-lgtm` (959 MB compressed at v0.41.2). Rejected for the inner loop
because it is about ten times larger and slower to start. The platform's Grafana is the place for
dashboards.

### D15. CI: one orchestrator workflow, build once, scan, then publish

`.github/workflows/CI.yml`, `name: "CI"`:

- **Triggers:** `pull_request`, `merge_group`, `push: branches: [main]` and `workflow_dispatch`.
- **Permissions:** `permissions: {}` at the top.
- **Concurrency:**
  `group: ${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}-${{ github.event_name == 'pull_request' && 'pr' || github.sha }}`,
  `cancel-in-progress: ${{ github.event_name == 'pull_request' }}`. A contract test asserts both
  expressions exactly.
- **Every job that declares steps:** `runs-on: ubuntu-26.04`, a `timeout-minutes`, its own
  `permissions`, and `defaults.run.shell: bash`. The `Security` job calls a reusable workflow, where
  GitHub allows neither `runs-on` nor `timeout-minutes`; it sets `permissions` and passes the runner
  and time limit through the workflow's `runs-on` and `timeout-minutes` inputs (spike S3 confirms
  the names in the pinned release).
- **Every checkout:** `persist-credentials: false`.
- **Every `run:` step** is one `just` invocation, optionally followed by `>> "$GITHUB_OUTPUT"` or
  `>> "$GITHUB_STEP_SUMMARY"`. Values reach recipes through step `env:`. A contract test enforces
  this.
- **Toolchain:** the local composite `./.github/actions/setup-env`, which:
  - reads the uv version from the `Dockerfile`'s `FROM ghcr.io/astral-sh/uv:<v>@` line;
  - runs setup-uv (cache disabled, Python from `.python-version` unless the `install-python` input
    is `"false"`);
  - downloads the just 1.59.0 release archive for the runner's OS and architecture and checks it
    against a SHA-256 pinned next to the version (no third-party action downloads it unverified).

| Job (check name) | Needs | Runs | Permissions | Timeout |
|---|---|---|---|---|
| `Validate` | – | `just check`; uploads `build/reports` as `test-reports` (`if: ${{ !cancelled() }}`); `just show-coverage >> "$GITHUB_OUTPUT"` (prints `coverage=<pct>`) and `just show-coverage markdown >> "$GITHUB_STEP_SUMMARY"`, both `if: ${{ !cancelled() }}` and silent when no report exists; outputs `coverage`. `show-coverage` only reads `coverage.json`; `add-platform-integration`'s `report-coverage` writes the commit-status record and does not overlap with it. | `contents: read` | 15 |
| `Build` | – | `just show-build-info >> "$GITHUB_OUTPUT"` (prints `bootstrap-pending`, `image-ref=ghcr.io/<lower(repo)>:<sha>` and `version` from `.project-version`); then, with `IMAGE_ID` and `VERSION` from those outputs in `env:`, `just test-integration-app build-image test-image save-image` (the process-mode integration tier first, so its process-only scenarios run in CI too); uploads the integration reports and `build/images/image.tar` as `image` (retention 1 day); outputs `image-ref`, `image-id`, `bootstrap-pending` | `contents: read` | 25 |
| `Security` | `Build` | `uses: u-ways/oss-security-workflows/.github/workflows/security.yml@<sha> # v<release>` with `image: <image-ref>` (a tag inside the tar, never a digest), `image-artifact: image`, `runs-on: ubuntu-26.04` and `timeout-minutes` (names confirmed by spike S3). It keeps the workflow's default gates, including `container-scan-fail-on: CRITICAL\|fixed`, with time-boxed `licences-exclusions` for four permissive packages whose metadata names the licence scan does not map to SPDX (found by the first CI run); the platform's stricter admission count (0 critical, at most 3 high) is checked for the base image by spike S2 and for each release by oss-platform `add-capstone-demo` D8 before staging. Reports `Security / Result` and outputs `image-id` | the workflow's base set: `actions: read, contents: read, pull-requests: write, security-events: write` | the `timeout-minutes` input |
| `Publish` | `Validate`, `Build`, `Security` | only when `github.ref == 'refs/heads/main'`, the event is `push` or `workflow_dispatch`, `!github.event.repository.fork`, and `bootstrap-pending != 'true'`. It downloads `image`, logs in with `docker/login-action`, then runs `just load-image`, which asserts the loaded image ID equals `needs.build.outputs.image-id` and `needs.security.outputs.image-id` (the ID the security workflow scanned, `add-security-workflow` D13; an empty value passed by CI fails the step, and a local run without `SCANNED_IMAGE_ID` skips that comparison), and `just publish-image` (below), which writes the `digest` output. Finally, only when `github.event.repository.visibility == 'public'`, it runs `actions/attest-build-provenance` with `push-to-registry: true`. For other visibilities `just publish-image`, which gets the visibility through `env:`, writes a notice that the attestation was skipped and why. | `contents: read, packages: write, id-token: write, attestations: write` | 10 |
| `Docs` | `Validate`, `Build` | same `main`, fork and bootstrap condition. It runs `just show-pages-source` (`gh api repos/$REPO/pages --jq .build_type`, giving `none` on 404) and continues only for `workflow`. Then `just build-docs`, `actions/configure-pages`, `actions/upload-pages-artifact` (`path: build/site`) and `actions/deploy-pages` in environment `github-pages`, with concurrency group `pages` (no cancel). Otherwise it writes a `::notice::` with the enable command and succeeds. | `contents: read, pages: write, id-token: write` | 10 |

The image artefact is a `docker save` tar. Each later job loads it, so the scanned image and the
pushed image are the same bits.

**`just publish-image`** (with `GH_TOKEN` set to the job token in `env:`):

1. Push `:<sha>` and record its digest.
2. Look up `v<version>` with
   `gh api "repos/$GITHUB_REPOSITORY/git/matching-refs/tags/v$VERSION" --jq '[.[] | select(.ref == "refs/tags/v'"$VERSION"'")] | length'`.
   This works without fetched tags (checkout fetches none by default) and in private repositories.
   If the tag exists, skip the version tag and write a notice asking for a version bump.
3. Otherwise point `:<version>` at the pushed digest with `docker buildx imagetools create`.
4. Look the tag up again. If it now exists, the owner released while this job was running: resolve
   the tag's commit with `gh api repos/$GITHUB_REPOSITORY/commits/v$VERSION --jq .sha`, point
   `:<version>` back at `:<that sha>`, and write a notice.

This converges without any locking. `Release` runs only after the tag exists, so it always writes
the correct value. A `Publish` write that lands after the tag exists is followed by that same job's
re-check and repair. A unit test runs the recipe with `gh` and `docker` stubbed on `PATH` for the
three cases: no tag, tag present, and tag appearing between the checks.

**Alternatives:**

- Push the image from `Build` on every run and scan it by reference. Rejected: fork PRs cannot push,
  and the registry would fill with unvetted tags.
- Reusable stage workflows (`ci-workflow.yml`, `cd-workflow.yml`), as in the old repository.
  Rejected: an extra layer of indirection that hides jobs from the PR checks list. The jobs are
  already one or two recipes each.
- A shared `concurrency` group for `Publish` and `Release`. Rejected: GitHub keeps at most one
  pending run per group and cancels the older pending one, so a queued `Release` could be cancelled
  by a later `main` run.
- A separate moving tag such as `<version>-SNAPSHOT`, so `Publish` never writes `X.Y.Z`. Not taken,
  because the project's convention is that the second image tag is exactly `.project-version`. It
  remains the simplest fallback if the re-check proves unreliable in practice.
- Calling `actions/attest` directly instead of its `attest-build-provenance` wrapper. Not taken now:
  the wrapper pin is verified, and the swap can come with a later Dependabot update.

### D16. Supporting workflows and files

**`PR-TITLE.yml`** (`name: "PR Title"`):

- Triggers on `pull_request` (`opened`, `edited`, `synchronize`, `reopened`) and on `merge_group`
  (the job is skipped there).
- The job is `PR Title`. It runs `just check-commit-message "$PR_TITLE"` with `PR_TITLE` taken from
  `env:`, and the recipe passes it on as `{{quote(msg)}}` (D4), so the title is data at both steps.
  Permissions: `contents: read`.

**`RELEASE.yml`** (`name: "Release"`):

- Triggers on `push: tags: ['v[0-9]+.[0-9]+.[0-9]+']`. The concurrency group is `release` and is
  never cancelled.
- The job is `Release` (`contents: write`, `packages: write`). It:
  1. checks out with `fetch-depth: 0`;
  2. logs in with `docker/login-action`. New GHCR packages start private, so the image check below
     needs credentials; logging in changes nothing in the registry, so "fails before any registry or
     release change" still holds;
  3. runs `just verify-release "$TAG"`, which checks the tag against `.project-version`, that the
     commit is an ancestor of `origin/main`, and that
     `docker buildx imagetools inspect ghcr.io/<repo>:<sha>` succeeds;
  4. runs `just promote-image "$TAG"`
     (`docker buildx imagetools create -t ghcr.io/<repo>:<X.Y.Z> ghcr.io/<repo>:<sha>`);
  5. runs `just publish-release "$TAG"`
     (`gh release create <tag> --verify-tag --generate-notes --notes-file <deployment section>`).

`docs/RELEASING.md` notes that the check works with private packages.

**`ONBOARDING.yml`** (`name: "Onboarding"`), template-only and never a required check:

- Triggers: `schedule` (weekly, Monday 05:00 UTC) and `workflow_dispatch`. Permissions:
  `contents: read`.
- Job `Ubuntu 22.04` runs on `ubuntu-26.04` in the container
  `ubuntu:22.04@sha256:b000e69a50ff940390233025e7a337fb8469b509e2334fa4d018ac30f3e18cdb` (index
  digest checked on 1 December 2026). It installs `git` and `ca-certificates` with apt, asserts that
  `python3` is absent, and installs uv and just through `./.github/actions/setup-env` with its
  `install-python: "false"` input, so the uv and just versions keep their single source and no
  Python is installed. It then runs `just setup` and `just check`.
- Job `macOS` runs the same steps on `macos-26` (arm64, generally available), where the recipe
  shell is the system `/bin/bash` 3.2.
- Both jobs set `timeout-minutes: 30`. The runner contract test allows `macos-26` only in this
  file.
- just is always installed from its release archive, checked against a pinned SHA-256; the Ubuntu
  container installs `curl` for that download.

Issue #2 asked for onboarding that works on Ubuntu 22.04 and macOS; this workflow is how the
template keeps proving it. The bootstrap deletes it, because a weekly macOS job is a cost a
generated repository should opt into.

**`.github/release.yml`** has two categories, `⬆️ Dependency Updates` (`dependencies`) and then
`🔧 Changed` (`*`).

**`.github/dependabot.yml`:**

| Ecosystem | Directories | Commit prefix | Group |
|---|---|---|---|
| `uv` | `/` | `build` | `python` (minor, patch) |
| `docker` | `/` | `build` | `docker` |
| `docker-compose` | `/` | `build` | `compose` |
| `github-actions` | `/`, `/.github/actions/*` | `ci` | `actions` |

Every entry runs weekly on Monday at 06:00 Europe/London, with label `dependencies`,
`include: scope` and a 7-day cooldown.

**Community files:**

- `CODEOWNERS` is `* @u-ways`, a single code owner. The bootstrap points it at `@<code-owner>`.
  Team ownership is not set here: `add-platform-integration`'s `just set-owner` and `osp` rewrite
  this rule.
- `PULL_REQUEST_TEMPLATE.md` has `### What 💡`, `### Why 🤔`, `### How 📖` and `### Test 🧪`, each
  with an HTML comment prompt, an optional `### See 👀`, and the checklist "I have reviewed my code
  for quality & security issues." and "There are tests that prove my code works as intended.".
- `ISSUE_TEMPLATE/{bug_report.yml,feature_request.yml,config.yml}`. `blank_issues_enabled: false`,
  and a contact link to `/security/advisories/new`.
- `SECURITY.md` covers private reporting, supported versions, security features, the CVE override
  procedure (`[tool.uv] constraint-dependencies` entries with a `# because: CVE-…` comment) and
  secrets handling. It links the advisory form with a repository-relative URL and never names the
  owner, so generated repositories inherit it unchanged.
- `.vscode/{settings.json,extensions.json,launch.json}` (interpreter `.venv`, ruff, mypy, and a
  `uvicorn --factory --reload` launch). PyCharm needs no committed files: it detects uv projects and
  the `src` layout is installed, so CONTRIBUTING documents the two clicks needed.

### D17. Rulesets and repository settings as code, applied by the owner

`.github/rulesets/` holds four REST payloads:

**`default-branch.json`** (`Managed: Default Branch`):

- target `~DEFAULT_BRANCH`;
- rules:
  - `deletion`;
  - `non_fast_forward`;
  - `required_linear_history`;
  - `required_signatures`;
  - `pull_request` (0 approvals, `dismiss_stale_reviews_on_push`, `required_review_thread_resolution`,
    `allowed_merge_methods: ["squash"]`);
  - `required_status_checks` (strict; contexts `Validate`, `Build`, `Security / Result`, `PR Title`,
    each with `integration_id` 15368);
- bypass: `RepositoryRole` 5 (admin) in `pull_request` mode.

**`release-tag-creation.json`** (`Managed: Release Tag Creation`):

- includes `refs/tags/v*`;
- rule `creation`;
- the admin bypasses `always`, so only the owner can create release tags.

**`release-tags-immutable.json`** (`Managed: Release Tags Immutable`):

- includes `refs/tags/v*`;
- rules `update` and `deletion`;
- no bypass actors, so nobody, the owner included, can move or delete a release tag. One ruleset
  with an admin bypass could not promise that, because bypass applies to every rule in a ruleset.
  `docs/RELEASING.md` says that a mistaken release is fixed by releasing the next version.

**`template-checks.json`** (`Managed: Template Checks`):

- requires the `Template Bootstrap` check;
- deleted by the bootstrap.

**`scripts/apply-rulesets.sh`** (`just apply-rulesets`):

- uses `gh api` with the caller's login, and `jq` for the comparison (the Onboarding container installs
  it; the unit test skips with a reason where it is missing);
- lists the existing rulesets and upserts each file by `name`, with `PUT` when it exists and `POST`
  otherwise;
- prints `created`, `updated` or `unchanged`;
- never touches names without the `Managed: ` prefix.

"Unchanged" compares only the keys present in the file, recursively, after sorting `rules` by
`type` and `bypass_actors` by `(actor_type, actor_id)`. GitHub's copy also carries `id`, `node_id`,
`source`, `_links`, `current_user_can_bypass` and default rule parameters, so a plain comparison
would report every ruleset as updated on every run. A unit test feeds the comparison a recorded GET
response.

**`scripts/configure-repository.sh`** (`just configure-repository`) first reads the repository's
`visibility` and the owner's plan. On a private or internal repository without the paid security
features, it skips secret scanning, push protection, private vulnerability reporting (offered for
public repositories only) and, on the free plan, Pages, printing the reason for each. It reports each
setting it changes. Then, idempotently, it:

- runs `PATCH /repos` for:
  - `allow_squash_merge=true`, `allow_merge_commit=false`, `allow_rebase_merge=false`;
  - `delete_branch_on_merge=true`, `allow_auto_merge=true`;
  - `squash_merge_commit_title=PR_TITLE`, `squash_merge_commit_message=PR_BODY`;
  - `security_and_analysis` with secret scanning and push protection;
- sets `PUT actions/permissions/workflow` (`read`, cannot approve PRs);
- enables `PUT private-vulnerability-reporting`, `PUT vulnerability-alerts` and
  `PUT automated-security-fixes`;
- sets Pages `build_type=workflow`, with `POST` when absent and `PUT` otherwise;
- then calls `apply-rulesets`.

Description, topics and `is_template` are one-off settings for the template repository and are not
in the script, because generated repositories must not inherit them.

Rulesets cannot be applied by CI: `GITHUB_TOKEN` has no administration scope, and no stored PAT is
wanted. Merge queues are unavailable on user-owned repositories, so there is no `merge_queue` rule.
`merge_group` triggers stay for portability.

### D18. Template bootstrap: one stdlib script, two entry points

`.github/template/bootstrap.json` is the manifest. Its path is part of the interface offered to the
platform CLI. It holds:

- `template_repository` (`u-ways/fastapi-app-template`), `template_name`, `template_owner` and
  `template_description`;
- `replace_in`, a list of globs:
  - `pyproject.toml`, `uv.lock`, `src/app/__init__.py`, `justfile`, `compose.yaml`, `requests.http`,
    `.env.example`;
  - `AGENTS.md`, `SECURITY.md`, `docs/**/*.md`;
  - `.github/CODEOWNERS`, `.github/ISSUE_TEMPLATE/*.yml`, `.github/PULL_REQUEST_TEMPLATE.md`;
  - `.vscode/*.json`;
- `render` (`{"README.md": ".github/template/README.md.tmpl"}`);
- `delete`:
  - `.github/template/`;
  - `.github/workflows/BOOTSTRAP.yml`, `.github/workflows/TEMPLATE.yml` and
    `.github/workflows/ONBOARDING.yml`;
  - `.github/rulesets/template-checks.json`;
  - `scripts/bootstrap.py` and `tests/unit/test_bootstrap.py`;
  - ADR 006 (first-run bootstrap) and ADR 007 (fresh history), which only concern the template;
  - `openspec/`;
- `reset` (`{".project-version": "0.1.0"}`);
- `allowed_leftovers`, a list of `{"glob", "pattern"}` pairs that the leftover scan accepts:
  - `README.md`: the provenance line;
  - `LICENSE`: the template's copyright line;
  - `**`: `u-ways/oss-security-workflows`;
  - `docs/adr/*.md`: the `Owner` and `Deciders` rows of the ADR header table.

`scripts/bootstrap.py` uses only the standard library and Python 3.11 or later. It runs these steps
in order:

1. Validate the inputs:
   - owner `^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$`;
   - app name `^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$` after normalisation;
   - description: one line, at most 350 characters, no control characters. An empty description
     becomes `<app> service`.
2. Exit 0 with "nothing to do" when the manifest is absent.
3. Apply the replacements to every listed file, most specific first:
   1. `https://u-ways.github.io/fastapi-app-template` → `https://<lower(owner)>.github.io/<repo>`;
   2. `ghcr.io/u-ways/fastapi-app-template` → `ghcr.io/<lower(owner)>/<lower(repo)>`;
   3. `u-ways/fastapi-app-template` → `<owner>/<repo>`;
   4. `fastapi-app-template` → `<app>`;
   5. the template description → the new description, escaped for the file type: a TOML basic
      string in `.toml`, a JSON string in `.json`, and plain text in Markdown. In YAML files the
      template description may appear only as a complete double-quoted scalar, and the replacement
      writes a JSON-escaped string, which is a valid YAML double-quoted scalar. A contract test
      enforces the double quotes in YAML and forbids the description in the justfile, which reads
      it from `pyproject.toml` at run time (D13).
4. Rewrite the CODEOWNERS owner to `--code-owner` (default: the owner; `BOOTSTRAP.yml` passes
   `github.actor` when `github.event.repository.owner.type == 'Organization'`, because CODEOWNERS
   cannot name an organisation). Add `Copyright (c) <year> <owner>` to `LICENSE` below the template's
   `Copyright (c) 2024-2026 u-ways` line, which stays, as the MIT licence requires. Reset
   `.project-version`.
   In every `replace_in` file, strip the blocks between `# >>> template-only` and
   `# <<< template-only` (or `<!-- >>> template-only -->` and `<!-- <<< template-only -->` in
   Markdown). This removes, for example, the `bootstrap-template` recipe from the justfile, the
   template-maintainer notes from `AGENTS.md`, and the template-only paragraphs of ADR 000.
5. Render the README with `string.Template.substitute` (`$name`, `$app`, `$owner`, `$repo`,
   `$description`, `$template_version`).
6. Delete the template-only paths.
7. Run the post-steps, which are mandatory: `uv run --locked python scripts/openapi.py export`, so
   the committed document carries the new title and description, then `uv lock --check`. If `uv` is
   not on `PATH`, fail with "uv is required; run `just setup` or set up the CI toolchain" before
   anything is committed. The post-steps run without `GH_TOKEN` and `GITHUB_TOKEN`, because they
   import the project and its dependencies.
8. Run the leftover scan over `git ls-files` (or a directory walk outside git). It fails on any
   occurrence of `fastapi-app-template`, or of the handle `u-ways` as a whole word, that no
   `allowed_leftovers` entry accepts and that does not lie inside one of the new project's own names
   (slug, owner, code owner, name, app name, Pages host), and lists each file and line. The same scan
   runs on the planned result before step 3 changes anything (skipping the regenerated OpenAPI
   document), so a leftover leaves the tree untouched; a post-step failure prints how to restore it.

All replacements in step 3 run in one pass, so a new name that contains the template name (such as
`fastapi-app-template-demo`) is not replaced a second time.

`--dry-run` prints the plan. `--commit-to-github` additionally builds a GraphQL `createCommitOnBranch`
mutation from `git status --porcelain`:

- additions are base64 file contents; deletions are paths;
- `expectedHeadOid` is `$GITHUB_SHA`, so a concurrent push makes it fail rather than overwrite;
- it is sent with `gh api graphql --input -`.

Commits made this way are signed by GitHub and shown as Verified.

The script **never creates or edits files under `.github/workflows/`; it only deletes the three
template workflows**. `GITHUB_TOKEN` cannot create or update workflow files, and deletions are what
the widely used template-cleanup pattern relies on (spike S4 confirms this).

The unit tests (`test_bootstrap.py`) run the script against a temporary copy with recording stubs
for `uv` and `gh` on `PATH`, so the unit tier needs no network. They assert that the post-steps are
called in order. The real post-steps run in the `Template Bootstrap` job and in task 12.6.

The two entry points:

- **`BOOTSTRAP.yml`** (`name: "Bootstrap"`):
  - triggers on `push` to `main` and on `workflow_dispatch`;
  - the job runs only when
    `github.repository != 'u-ways/fastapi-app-template' && !github.event.repository.fork`;
  - permissions `contents: write, actions: write`;
  - steps: checkout with `persist-credentials: false`; `./.github/actions/setup-env`, because the
    runner image has no uv and the post-steps need uv and Python 3.15; then the script with
    `--commit-to-github`, with `GH_TOKEN` from `env:`. A contract test asserts that setup-env runs
    before the script;
  - a step exits early when the manifest is absent, so the workflow is harmless if it is ever left
    behind;
  - after committing, it runs `gh workflow run CI.yml --ref main`. A `workflow_dispatch` event made
    with `GITHUB_TOKEN` does start a run, whereas a push made with that token would not.
- **`just bootstrap-template name=… owner=… description=… code-owner=…`**, for local runs. These
  are `key=value` arguments passed to the recipe after its name, not just variable overrides, and
  the script parses them. The recipe runs `uv run --no-project python scripts/bootstrap.py "$@"`, so
  it needs no system Python. A person or tool can clone, bootstrap and push to an empty
  repository, which produces a single signed initial commit. The `osp` CLI does not take this
  path: it creates repositories from the template on GitHub without a clone and waits for
  `BOOTSTRAP.yml` (oss-platform `add-osp-cli` D4, D8).

`TEMPLATE.yml` (`name: "Template"`, job `Template Bootstrap`):

- runs on `pull_request`, `merge_group` and push to `main`;
- the job runs only when `github.repository == 'u-ways/fastapi-app-template'`;
- it copies `git ls-files` into `$RUNNER_TEMP/sample`, then runs `git init` and
  `git -c user.name=template-check -c user.email=template-check@users.noreply.github.com commit`
  there, because hosted runners have no git identity;
- it runs `just bootstrap-template name=sample-service owner=example-org description="Sample service"`;
- it then runs `just check` and `just build-image test-image` inside the copy. In the copy the
  manifest is gone, so the contract tests check the generated README's structure (template-bootstrap
  spec, "Generated README structure").

CI's `bootstrap-pending` output comes from `just show-build-info`. That recipe prints
`bootstrap-pending=true` only when the manifest exists and `GITHUB_REPOSITORY` differs from the
manifest's `template_repository`. CI.yml therefore never contains the template's identity and never
needs editing by the bootstrap.

**Alternatives:**

- Mustache sibling files rendered by an external tool. Rejected: placeholders break the template's
  own build, and the platform CLI would own logic that belongs with the template.
- copier or cookiecutter. Rejected: they need a tool on the user's machine and do not run on GitHub's
  "Use this template" button.
- A `--skip-post-steps` flag for the unit tests. Rejected: a test-only flag in production code;
  stubbing `uv` on `PATH` is already the pattern for `gh`.

### D19. Tests: layout and harness

- **`tests/unit/`.** In-process tests with Starlette's `TestClient`, which uses `httpx2` (a dev
  dependency; Starlette 1.10.0 warns when it has to fall back to `httpx`). The app's own outbound
  client stays on `httpx`, so respx can stub it. A session fixture builds the app with
  `create_app(settings)` and test settings. It mints tokens with a locally generated RSA and EC key
  pair (`tests/support/tokens.py`). It stubs the JWKS and dependency URLs with respx. It installs
  in-memory span and log exporters once per session through `configure_telemetry(…, exporters=…)`.
  The modules are:
  - `test_settings.py` (including both comma lists and the editable-install identity defaults)
  - `test_health.py`
  - `test_dependency_checks.py`
  - `test_auth.py`
  - `test_openapi.py` (security accuracy, health schemas, spec validity via `openapi-spec-validator`,
    export equality)
  - `test_metrics.py`
  - `test_wide_events.py`
  - `test_logging.py`
  - `test_tracing.py`
  - `test_faults.py`
  - `test_greetings.py`
  - `test_lifespan.py`
  - `test_probe.py`
  - `test_commit_message.py`
  - `test_release.py` (`verify-release` and `publish-image` with `gh` and `docker` stubbed)
  - `test_rulesets.py` (the "unchanged" comparison against a recorded GET response)
  - `test_bootstrap.py`
  - `test_repository_contract.py`

  The style is `test_should_<behaviour>`, with given/when/then comments and a message on every
  assert. `test_repository_contract.py` skips its template-only assertions (for example, that
  `TEMPLATE.yml` and the manifest exist) when `.github/template/bootstrap.json` is absent, and runs
  the generated-README assertions instead, so the same file stays valid in generated repositories.

  `TestClient` normalises URLs: `httpx` removes dot segments, so `/health/../greetings/alice` would
  be sent as `/greetings/alice` and the lookalike-path test would prove nothing. That test calls the
  authentication middleware directly with a hand-built ASGI scope whose `path` is
  `/health/../greetings/alice`. The integration tier repeats it with a raw request line over a
  socket.
- **`tests/integration/`.** A `--target=process|image` option. The default is `process`; `image`
  needs `IMAGE_ID`. Session fixtures:
  - `oidc`: a testcontainers `DockerContainer` with the mock-oauth2-server image read from
    `compose.yaml`, waiting for its discovery document;
  - `stubs`: the OTLP receiver, which records `/v1/traces`, `/v1/metrics` and `/v1/logs` POSTs, and
    a dependency endpoint that sleeps for a requested time. Both come from one standard-library
    script, `tests/support/stub_server.py`;
  - `service`: either a `python -m app` subprocess on a free port, or a container on a shared Docker
    network, configured with the OIDC and stub addresses;
  - `service_logs`: parsed JSON lines from the process's stdout or the container's logs;
  - `token`.

  Where things run, so that no host firewall rule is ever needed:

  | Target | Service | OIDC | Stubs | Addresses the service uses |
  |---|---|---|---|---|
  | `process` | host subprocess | container, published on `127.0.0.1` | thread on `127.0.0.1` | loopback only |
  | `image` | container on the test network | container on the test network (alias `oidc`) | a second container of the image under test on the test network (alias `stubs`), with the script mounted read-only and the command overridden; records read back through a port published on `127.0.0.1` | network aliases only; `OIDC_JWKS_URL=http://oidc:8080/default/jwks` is always set |

  Running the stubs from the image under test needs no extra pin and works with either base image
  (spike S2).

  In image mode the issuer in tokens is the host-mapped URL, which resolves to the container itself
  inside the network, so discovery cannot work there. Discovery tests are marked `process_only`.

  The modules are `test_health_contract.py`, `test_authentication.py`, `test_observability.py`
  (wide events, `traceparent`, OTLP export, forwarded headers), `test_openapi_serving.py`,
  `test_listening.py` (the bound address and the raw lookalike path, process only),
  `test_shutdown.py` and `test_image.py`. `test_shutdown.py` holds an in-flight `/health` open
  against a dependency stub that sleeps 1 second, sends SIGTERM, and asserts a 200 and exit code 0;
  it runs in process mode, where uvicorn's signal re-raise would otherwise show (D12).
  `test_image.py`, marked `image`, checks the user, labels, read-only run, absent tooling, health
  status, and the `docker stop` exit code both as PID 1 and under `docker run --init`.
- **Coverage** comes from the unit tier only: `--cov=app --cov-branch`, `fail_under = 85`, with XML
  and JSON in `build/reports`. Integration coverage of a subprocess is not worth the complexity.
- **Pytest options:** `--strict-markers --strict-config -ra`, and `pytest-timeout` at 60 seconds
  for each integration test. Markers: `integration`, `image` and `process_only`.

### D20. Quality tool configuration

Everything lives in `pyproject.toml`:

- **ruff:** `line-length = 120`. Selected rules: `E`, `W`, `F`, `I`, `B`, `UP`, `S`, `SIM`, `RUF`, `N`,
  `C4`, `PT`, `ASYNC`, `DTZ`, `T20`, `PTH`, plus `PGH004` (blanket `noqa`). `RUF100` (unused `noqa`)
  comes with `RUF`. `tests/**` ignores `S101`, `S603`, `S607`, `S105` and `S106` (tests start the service
  and tools as subprocesses and use fixed local-only credentials), and `scripts/**` ignores `S603` and
  `S607` (the scripts call git, gh and uv by name). The target version is inferred from
  `requires-python`, so the formatter writes Python 3.14+ syntax such as unparenthesised `except`
  lists; `scripts/bootstrap.py` therefore runs on the project's Python through `uv run --no-project`
  rather than on any Python 3.11.
- **mypy:** `strict = true` (which includes `warn_unused_ignores`),
  `enable_error_code = ["ignore-without-code"]` and `plugins = ["pydantic.mypy"]`. It checks `src`,
  `tests` and `scripts`. There is one override, `ignore_missing_imports` for `testcontainers.*`, and
  only if spike S1 shows it is untyped.
- **coverage:** `[tool.coverage.run] branch = true, source = ["app"]`;
  `[tool.coverage.report] fail_under = 85, show_missing = true, skip_covered = true`.
- **pytest:** markers `integration`, `image` and `process_only`. `testpaths` is unset, because
  recipes pass the directories.

`shellcheck` (from `shellcheck-py`) runs over `scripts/*.sh` and `.githooks/*` in `just check-lint`.

### D21. Git hooks

`.githooks/pre-commit` and `.githooks/commit-msg` are written for bash 3.2, without `set -e`, and
every exit is explicit. The pre-commit hook works like this:

- It exits 0 when any of these holds: `SKIP_GIT_HOOKS` or `CI` is truthy; it is not inside a work
  tree; or any of `MERGE_HEAD`, `CHERRY_PICK_HEAD`, `REVERT_HEAD`, `rebase-merge` or `rebase-apply`
  exists.
- It gates on `git diff --cached --name-only --diff-filter=ACMR -- '*.py'`.
- It runs `uv run --locked ruff format --check` and `ruff check` on the working tree under
  `HOOK_TIMEOUT_SECONDS` (default 60, via `timeout` or `gtimeout`).
- Ruff exit code 1 rejects the commit, with the fix commands `just format-code` and then `git add`.
  Any other failure warns and allows the commit.

The commit-msg hook skips `Merge `, `Revert "`, `fixup! ` and `squash! ` messages. Otherwise it calls
`scripts/check-commit-message.sh` on the first line.

### D22. Documentation set and ADRs

The template README has these sections:

1. Title, with CI, Python and licence badges.
2. Overview.
3. How to create a new service from this template: (1) "Use this template" or
   `gh repo create <owner>/<name> --template u-ways/fastapi-app-template --public`; (2) the bootstrap
   commit arrives and CI goes green; (3) `just setup`; (4) `just configure-repository` (owner, once);
   (5) follow `docs/TEMPLATE.md`.
4. Project customisation checklist: four short bullets (rename the demo resource, set the identity
   provider, review the rulesets, make the package public if needed) and a link to
   `docs/TEMPLATE.md`.
5. Quick start, a just block with a comment on each line.
6. API documentation: the published Pages URL and the live `/docs` of a local run.
7. Project structure, an annotated tree.
8. Testing approach.
9. Documentation, a table of `docs/*.md`.
10. Releasing, with a link.
11. Contributing, with a link.
12. Licence.

The generated-project README, `.github/template/README.md.tmpl`, has: the repository name as its
title; a CI badge for `<owner>/<repo>`; Overview with the description; Quick start, a just block
with a trailing comment on each command; Project structure; a Documentation table of `docs/*.md`;
and a closing provenance line, "Created from fastapi-app-template v<version>". A contract test checks
the structure in any repository without the bootstrap manifest, so it runs on the copy that
`Template Bootstrap` creates.

`docs/CONTRIBUTING.md` holds the prerequisites, the Conventional Commits and Conventional Comments
conventions, the recipe table (with the allowed verb list from D4), the hooks, the testing strategy
and the PyCharm and VS Code setup.

The `docs/` files are as the spec lists. Each one opens with a table of contents, uses GitHub
admonitions and ends with a `___` footer.

ADRs live in `docs/adr/NNN-kebab.md`:

- The heading is `# ADR NNN: <imperative title>`, as in the sibling repositories.
- The header is a table of Status, Date, Owner, Deciders and Ticket.
- The sections are Problem Statement, Decision, Reasons (with a table of alternatives),
  Consequences (Positive / Negative / Neutral), Work needed and Related documents.
- Each ADR is under 100 lines and self-contained.
- `docs/adr/README.md` holds the index and the writing rules.

The ADRs are:

| ADR | Decision |
|---|---|
| 000 | Provide a common service baseline: what every service from this template provides (template-maintainer paragraphs sit in a template-only block) |
| 001 | Use uv and just as the toolchain |
| 002 | Commit a generated OpenAPI document |
| 003 | Require JWT bearer authentication by default |
| 004 | Export telemetry over OTLP and expose Prometheus metrics |
| 005 | Build the image once and promote it |
| 006 | Bootstrap generated repositories with a first-run workflow (template-only) |
| 007 | Start the rebuild on a fresh history (template-only) |

The bootstrap deletes ADRs 006 and 007. `docs/adr/README.md` lists them inside a template-only block
and states that generated repositories keep the gap in the numbering, so later ADRs never collide
with the template's.

The root `AGENTS.md` holds the purpose, an inventory table, conventions and the validation order:
`just check-format`, then `just check`, then `just build-image test-image`.

### Pins and where they live

Every version below was verified on 1 December 2026. Each is written once, in the file shown.
Contract tests check the cross-file agreements that are marked.

| Item | Version | Single source |
|---|---|---|
| Python | 3.15 (image 3.15.2) | `.python-version`; the image minor must match (contract test) |
| uv | 0.13.10 | the `Dockerfile` `FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea…774f`; `setup-env` reads it from there |
| uv_build | `>=0.13.10,<0.14` | `pyproject.toml` `[build-system]` |
| just (CI) | 1.59.0 | `.github/actions/setup-env/action.yml` |
| Builder base | `debian:trixie-slim@sha256:8aa5…44a0` (S2 fallback) | `Dockerfile` |
| Runtime base | `gcr.io/distroless/cc-debian13:latest@sha256:e834…5c44` (S2 fallback) | `Dockerfile` |
| Image Python | `ARG PYTHON_VERSION=3.15` (3.15.2 through uv 0.13.10) | `Dockerfile`; must match `.python-version` (contract test) |
| fastapi | 0.165.0 (starlette 1.10.0 locked; brings `opentelemetry-api>=1.44.0` as a hard dependency) | `pyproject.toml` |
| uvicorn[standard] | 0.55.0 | `pyproject.toml` |
| pydantic / pydantic-settings | 2.14.4 / 2.16.3 | `pyproject.toml` |
| pyjwt[crypto] | 2.15.1 (cryptography 50.0.2 locked) | `pyproject.toml` |
| httpx | 0.29.0 | `pyproject.toml` |
| prometheus-client | 0.26.0 | `pyproject.toml` |
| opentelemetry-api / -sdk / -exporter-otlp-proto-http | 1.45.2 | `pyproject.toml` |
| opentelemetry-instrumentation-httpx / -logging | 0.66b2 | `pyproject.toml` (no `-fastapi`: D9) |
| ruff / mypy | 0.17.6 / 2.4.1 | `pyproject.toml` (dev group) |
| pytest / pytest-cov / pytest-timeout | 9.2.0 / 7.1.0 / 2.4.0 | `pyproject.toml` (dev group) |
| respx / testcontainers / openapi-spec-validator | 0.23.1 / 4.15.0 / 0.9.0 | `pyproject.toml` (dev group) |
| httpx2 (for `TestClient` only) | 2.17.0 | `pyproject.toml` (dev group) |
| pyyaml / types-pyyaml / shellcheck-py | 6.0.4 / 6.0.12.20261122 / 0.11.0.1 | `pyproject.toml` (dev group) |
| mock-oauth2-server | 7.0.2 `@sha256:9596…4202` | `compose.yaml`; the integration tests read the image from compose (contract test) |
| Aspire dashboard | 13.6.5 `@sha256:e2b7…5407` | `compose.yaml` |
| Swagger UI / ReDoc assets | swagger-ui-dist 5.36.0 / redoc 2.5.4 (jsDelivr, with SHA-384 Subresource Integrity hashes) | `src/app/docs.py` constants (a unit test checks every asset tag carries its hash) |
| actions/checkout | v7.0.1 `3d3c42e5aac5ba805825da76410c181273ba90b1` | workflows |
| astral-sh/setup-uv | v10.4.0 `1db35dd8eee11c5894872e0b383ae6c406cf738d` | `setup-env` |
| just release archives | 1.59.0, one SHA-256 per runner OS and architecture | `setup-env` (contract test checks the format) |
| docker/login-action | v4.8.0 `8aa5831fb8d48d8f76594c7ddde61ae58019f550` | workflows |
| actions/upload-artifact / download-artifact | v7.0.2 `cf430e030ddbb5b0abf93d22962f4752f3646cd9` / v8.0.2 `9000827ccba6bdab643e8b6fd33ac0654aef8333` | workflows |
| actions/attest-build-provenance | v4.2.2 `4d101475d8b20a2381f78447822ac1eab6504dd8` | `CI.yml` |
| actions/configure-pages / upload-pages-artifact / deploy-pages | v6.0.0 `45bfe0192ca1faeb007ade9deae92b16b8254a0d` / v5.0.0 `fc324d3547104276b827a68afc52ff2a11cc49c9` / v5.0.1 `368f82528645a54fb793d4d04e342629a3f51346` | `CI.yml` |
| oss-security-workflows `security.yml` | v1.0.0 `e9683f08fd9b5379994688a8637b8f376bb00988` (spike S3) | `CI.yml` |
| Runner | `ubuntu-26.04` (and `macos-26` in `ONBOARDING.yml` only) | workflows (contract test) |
| Onboarding container | `ubuntu:22.04@sha256:b000e69a…8cdb` | `ONBOARDING.yml` |

### Repository layout after the rebuild

```text
.dockerignore  .editorconfig  .env.example  .gitattributes  .gitignore
.project-version (1.0.0, no trailing newline)  .python-version (3.15)
.githooks/{pre-commit,commit-msg}
.github/
  CODEOWNERS  PULL_REQUEST_TEMPLATE.md  dependabot.yml  release.yml
  ISSUE_TEMPLATE/{bug_report.yml,feature_request.yml,config.yml}
  actions/setup-env/action.yml
  rulesets/{default-branch.json,release-tag-creation.json,release-tags-immutable.json,template-checks.json}
  template/{bootstrap.json,README.md.tmpl}
  workflows/{CI.yml,PR-TITLE.yml,RELEASE.yml,BOOTSTRAP.yml,TEMPLATE.yml,ONBOARDING.yml}
.vscode/{settings.json,extensions.json,launch.json}
AGENTS.md  Dockerfile  LICENSE  README.md  SECURITY.md  compose.yaml  justfile
pyproject.toml  uv.lock  requests.http
docs/{TEMPLATE,CONTRIBUTING,RELEASING,CONFIGURATION,AUTHENTICATION,OBSERVABILITY,OPENAPI,IMAGE}.md
docs/adr/{README.md,000-…007-….md}   docs/api/openapi.json
scripts/{bootstrap.py,openapi.py,apply-rulesets.sh,configure-repository.sh,check-commit-message.sh,
         publish-image.sh,release.sh}
.github/{actionlint.yaml,zizmor.yml}   (actionlint 1.7.12 learns the ubuntu-26.04 label; zizmor's
                                        self-repository audit is off because actionlint rejects '$/')
src/app/{__init__,__main__,main,settings,paths,logs,telemetry,metrics,context,auth,faults,clients,docs,probe}.py
src/app/health/{__init__,models,checks,router}.py
src/app/greetings/{__init__,models,router}.py
tests/{conftest.py,support/{tokens.py,stub_server.py},unit/,integration/}
openspec/{config.yaml,specs/,changes/}
```

### justfile outline

The settings and variables are:

- `set shell := ["bash", "-euo", "pipefail", "-c"]`
- `app_name := "fastapi-app-template"`
- `version := env("VERSION", "DEV-SNAPSHOT")`
- `image_id := lowercase(env("IMAGE_ID", app_name + ":" + version))`
- `runtime := env("CONTAINER_RUNTIME", "")`, auto-detected as docker and then podman
- `uvr := "uv run --locked"`

Every recipe that takes a parameter interpolates it as `{{quote(param)}}`, or uses
`[positional-arguments]` with `"$1"`/`"$@"` (D4). Every task that adds a recipe also adds its row to
the recipe table in `docs/CONTRIBUTING.md`; a contract test fails when the two disagree.

| Group | Recipe | Body (summary) |
|---|---|---|
| – | `default` | `@just --list` |
| development | `setup` | check uv and git (install links, exit non-zero) and docker or podman (warning only); fail with `uv self update` when uv is older than the `Dockerfile`'s uv minor; `uv python install`; `uv sync --locked`; fail on a pre-release interpreter; `install-git-hooks` |
| development | `install-git-hooks` | `core.hooksPath` logic per D21 |
| development | `format-code` / `check-format` | `ruff format` plus `ruff check --fix` / `ruff format --check` |
| development | `check-lint` | `ruff check` plus shellcheck |
| development | `check-types` | `mypy` |
| development | `check-commit-message msg` | `scripts/check-commit-message.sh {{quote(msg)}}` |
| development | `check` | `check-format check-lint check-types check-openapi test-app` |
| application | `build-app` | `uv sync --locked` plus `uv build --wheel` into `build/dist` |
| application | `run-app` | `compose up -d oidc dashboard` (added in task 10.4; the first version in task 4.4 runs the source only), then `uvicorn app.main:create_app --factory --reload --no-access-log` on 127.0.0.1:8080 with local OIDC and OTLP settings (the app also silences `uvicorn.access` itself) |
| application | `test-app` | `pytest tests/unit` with coverage and reports |
| application | `test-integration-app` | `pytest tests/integration --target=process` |
| application | `export-openapi` / `check-openapi` | `scripts/openapi.py export` / `scripts/openapi.py check` |
| application | `build-docs` | `scripts/openapi.py site build/site` |
| application | `show-coverage format="output"` | reads `build/reports/coverage.json`; prints `coverage=<pct>`, or a Markdown line with `format=markdown`; prints nothing when there is no report |
| image | `build-image` / `run-image-container` / `test-image` | per D13 / `run --rm -p 127.0.0.1:${APP_PORT:-8080}:8080` / `pytest tests/integration --target=image` |
| image | `save-image` / `load-image` | `docker save -o build/images/image.tar` / `docker load` plus an image-ID assertion |
| deployment | `deploy-app` / `undeploy-app` / `mint-token` | `compose up -d --force-recreate --remove-orphans --wait` and print URLs / `compose down --remove-orphans` / per D14 |
| delivery | `publish-image` / `verify-release tag` / `promote-image tag` / `publish-release tag` | per D15 and D16; the logic lives in `scripts/publish-image.sh` and `scripts/release.sh`, so shellcheck covers it and the unit tests run it with `gh` and `docker` stubbed |
| delivery | `show-build-info` / `show-pages-source` | per D15 and D18 / per D15 |
| image | `show-image-id` | prints `image-id=<id>` for `$GITHUB_OUTPUT`, so `Build` can output the ID it saved |
| repository | `apply-rulesets` / `configure-repository` | per D17 |
| template | `bootstrap-template *args` | `uv run --no-project python scripts/bootstrap.py "$@"` (`[positional-arguments]`); the script parses `key=value` pairs (`name`, `owner`, `description`, `code-owner`, `dry-run=true`, `commit-to-github=true`). Through just, booleans use the `key=value` form, because just would treat `--dry-run` as its own option. Removed by the bootstrap. |

### Interfaces offered to other changes

| Consumer | Contract |
|---|---|
| `add-platform-integration` | Container port 8080, liveness `/health/liveness`, readiness `/health`, metrics `/metrics`. `/health` answers within about 2 s, so the readiness probe needs `timeoutSeconds: 3` or more. Runs as UID 65534 and is safe with a read-only root filesystem. Graceful shutdown in 15 s, so the pod grace period must be above 15 s. `Validate` outputs `coverage` (from `just show-coverage`) and uploads `coverage.json`. Image `ghcr.io/<owner>/<repo>:<sha>`. CODEOWNERS starts as a single `* @<code-owner>` rule; team ownership belongs to its `just set-owner`. The canary analysis query belongs to it as well (D10). The recipe verbs `render`, `set` and `report` are already allowed. New recipes add their row to the `docs/CONTRIBUTING.md` recipe table, and new ADRs their row to the `docs/adr/README.md` index, or the contract tests fail. |
| oss-platform `add-progressive-delivery` | `http_requests_total{method,route,status}`, `http_request_duration_seconds`, `app_build_info{version,revision}`, with bounded labels (`unmatched`, `_OTHER`), and `FAULT_EVERY`. These match the defaults of its `success-rate` ClusterAnalysisTemplate (`requests-metric=http_requests_total`, `error-filter=status=~"5.."`). Its own drill uses a platform probe app; `add-capstone-demo` runs the drill on a generated app. Image tags are `<full sha>` and `<X.Y.Z>` without a `v`; git release tags are `vX.Y.Z`. The repository's copy of the canary query is `add-platform-integration`'s canary AnalysisTemplate, copied verbatim from the platform's. |
| oss-platform `add-osp-cli` | Generation path: `gh repo create --template u-ways/fastapi-app-template`, and the `BOOTSTRAP` workflow does the rest; `osp` waits until `.github/workflows/BOOTSTRAP.yml` is gone. The bootstrap deletes that workflow together with the manifest `.github/template/bootstrap.json`, so a repository still holding either has not been bootstrapped. People can instead run `just bootstrap-template name= owner= description= code-owner=` and push to an empty repository; `osp` does not. Image tags are as above. After either path, `just configure-repository` runs with an admin `gh` login. Generated repositories may be private: attestation, Pages and some security settings are then skipped with notices (D15, D17), and GHCR pulls need credentials. |
| oss-platform `add-osp-cli` and `add-capstone-demo` | They own the end-to-end proof of the template-bootstrap scenarios "Generated repository" and "Initial commit": after `osp app create`, the new repository's `main` has one Verified bootstrap commit, `CI` is green on it, and no GHCR package existed before that commit. |
| oss-security-workflows | The caller grants the base set of four permissions and passes `image`, `image-artifact`, `runs-on` and `timeout-minutes` (D15). `security.yml` runs no repository code and needs no set-up hook: it reads `uv.lock` directly (`add-security-workflow` ADR 009), so `.github/actions/setup-env` stays the template's own toolchain action. `Publish` compares the loaded image ID with the workflow's `image-id` output. The ruleset requires `Security / Result`. |

## Risks / Trade-offs

- **[Risk] Python 3.15 is new; a dependency may lack wheels or fail mypy.** (Several
  OpenTelemetry classifiers stop at 3.14. pydantic-core, cryptography, uvloop and mypy ship cp315
  wheels.) → Mitigation: spike S1 before any code; the fallback is 3.14.10 everywhere, recorded in
  ADR 001.
- **[Risk] FastAPI's native telemetry is new, and its defaults could change in a minor release.** →
  Mitigation: FastAPI is pinned exactly; unit tests assert one server span per routed request and
  none for operational paths (D9); S1 exercises it. Fallback: `telemetry={"tracing": False,
  "metrics": False, "logs": False, "operation_spans": False}` plus the contrib instrumentor with
  full-URL exclusion regexes such as
  `^https?://[^/]+(/health|/health/liveness|/metrics|/docs|/docs/oauth2-redirect|/redoc|/openapi\.json)$`.
- **[Risk] The Debian slim base may exceed the platform's CVE gate.** → Mitigation: spike S2 measures
  this with grype; the fallback is distroless `cc-debian13` with a uv-managed CPython. Outcome: taken
  (82 high on slim, 18 high on distroless, 0 critical on both, all `wont-fix`); the platform's
  admission count of at most 3 high is still exceeded and is handled by the platform (D13).
- **[Risk] The `security.yml` interface is not final and has no release yet.** → Mitigation: spike S3
  adapts the caller. If there is no release by implementation time, pin a `main` commit SHA with a
  `# main` comment that links the follow-up issue to re-pin on v1; the contract test accepts that
  form only with an issue link. Outcome: v1.0.0 was released before the switch-over and is pinned.
- **[Risk] `GITHUB_TOKEN` cannot change workflow files.** → Mitigation: the bootstrap only deletes
  workflow files (S4 verifies this through `createCommitOnBranch`). The fallbacks, in order, are
  `git push` with the token, then leaving the inert workflows in place with a notice to delete them.
- **[Risk] New GHCR packages start private, so platform pulls fail.** → Mitigation: documented in
  `docs/IMAGE.md`. `Release` logs in before it checks the image, so releases work either way. The
  owner makes the template's package public after the first publish (a follow-up).
  `add-platform-integration` handles pull secrets or visibility for generated apps.
- **[Risk] Generated repositories may be private.** Attestations, Pages, secret scanning, push
  protection and private vulnerability reporting are not available there on free plans. →
  Mitigation: `Publish` attests only public repositories; `Docs` already skips when Pages is not
  set to Actions; `configure-repository` skips unsupported settings with a reason (D15, D17).
- **[Risk] A release tag pushed while `Publish` runs could leave `:X.Y.Z` on the wrong image.** →
  Mitigation: the API lookup, re-check and repair in `just publish-image` (D15), tested with stubs.
  Fallback: a distinct moving tag (`<version>-SNAPSHOT`).
- **[Risk] Dependabot's bundled uv is older than the pinned one.** → Mitigation: no
  `required-version`. If a Dependabot PR's lock fails `uv lock --check` in CI, it is re-locked by
  hand.
- **[Risk] `docker save`/`load` image IDs can differ between the classic and containerd image
  stores.** → Mitigation: both jobs run on the same runner image. `just load-image` fails loudly on a
  mismatch, and its fallback is to compare `docker image inspect --format '{{.RootFS.Layers}}'`.
- **[Trade-off] Documentation assets load from jsDelivr.** This means a CDN dependency for `/docs`
  and Pages. The versions are pinned, each asset carries a Subresource Integrity hash so a changed
  file is refused, Swagger UI does not persist a pasted token, and `DOCS_ENABLED=false` removes it in
  locked-down environments.
- **[Trade-off] The project-version image tag moves on every `main` build until release.** It is
  documented as a moving tag that deployments must not use. Deployments use the SHA or the digest.
- **[Trade-off] CI coverage counts only the unit tier.** The integration tier proves behaviour, not
  coverage.
- **[Trade-off] The workstation runs uv 0.12.6 and just 1.56.** uv 0.12.6 would quietly pick
  Python 3.15.0rc1, so `just setup` refuses it and prints `uv self update`. uv 0.12.6 can read a
  `uv.lock` written by 0.13.10 (revision 5), so CI and the workstation share one lockfile. The
  justfile avoids just features newer than 1.40.

### Spikes (first tasks; each records its outcome in the PR description)

- **S1 Python 3.15 viability.** Run it with uv 0.13.10 (after `uv self update`, or through
  `uvx --from uv==0.13.10 uv …`) and record the interpreter version used, which must be a final
  release. In a scratch directory outside the repository, `uv init` a project with every runtime and
  dev pin above and run `uv sync` on 3.15. Then check:
  - a FastAPI app under uvicorn[standard] with native telemetry and the D9 `exclude` produces exactly
    one server span for a routed request and none for `/health`;
  - the instrumentation-logging `LoggingHandler` constructs without a deprecation warning;
  - `Annotated[list[str], NoDecode]` reads `RS256,ES256`;
  - with the D12 no-op SIGTERM handler, a child `python -m` process exits 0 on SIGTERM;
  - `TestClient` with `httpx2` raises no deprecation warning, respx stubs an `httpx.AsyncClient`, and
    `mypy --strict` passes on a 30-line app module and a 30-line test module that use both.

  Fallback: switch every Python pin to 3.14.10 (`python:3.14.10-slim-trixie` by digest). If only the
  native telemetry check fails, take the D9 fallback in Risks.
- **S2 Base image CVE baseline.** Build the runtime stage, scan it with the grype version that
  oss-security-workflows pins, and count critical and high findings. Fallback when the gate is
  exceeded: a distroless `cc-debian13` runtime with `uv python install` into `/opt/python`, copied
  with the venv.
- **S3 security.yml contract.** Read the input, output, secret and permission tables of the
  oss-security-workflows release (or the in-flight spec). Record the exact `with:` and
  `permissions:` blocks, and confirm the `runs-on`, `timeout-minutes`, `image` and
  `image-artifact` inputs, the `image-id` output and that no set-up hook is needed. Fallback: pin a
  `main` SHA with a linked re-pin issue; if the `image-artifact` input is missing, scan by reference
  on `main` only and turn the container scan off for PRs; if `image-id` is missing, `load-image`
  compares with Build's ID only.
- **S4 Bootstrap commit mechanics.** On a throwaway branch `spike/bootstrap-commit` of this
  repository, add a temporary workflow triggered by a push to that branch. It uses `GITHUB_TOKEN`
  `createCommitOnBranch` to delete a dummy workflow file and change one other file. Record whether the
  commit is accepted and Verified, then delete the branch. Fallbacks are as in Risks.
- **S5 OpenAPI determinism.** Export twice with different `BUILD_VERSION` and `AUTH_ENABLED` values
  and assert the output is identical. Fallback: export with a fixed settings object.
- **S6 Local stack.** Confirm that the Aspire dashboard accepts OTLP/HTTP on 18890 without an API
  key, that the anonymous-UI variable name is correct, and that mock-oauth2-server puts `sub` =
  `client_id`, `aud` = scope and `iss` = `http://127.0.0.1:<port>/default` in client-credentials
  tokens. A design review observed all three on 1 December 2026; the spike re-confirms them with the
  pinned digests. Fallback: read the dashboard login URL from `docker compose logs dashboard`, and
  configure `aud` through `JSON_CONFIG` request mappings.

## Migration Plan

`main` keeps the old, working template until one short switch-over step, so the public template is
never broken while the rebuild is in progress.

1. **Preconditions.**
   - The spec PR is merged to the old `main`.
   - `git bundle verify` passes on the local backup.
   - `gh release view 0.1.0 --json …` and `gh release view 0.1.1 --json …` are saved next to the
     bundle, outside the repository.
2. **Seed.** Run `git switch --orphan fresh-main`. Add `LICENSE` (MIT, `Copyright (c) 2024-2026 u-ways`),
   a stub README, `.gitignore`, and `openspec/` from the old `main`. Make a signed commit,
   `chore: start a fresh history for the template rebuild`, and push the new branch with
   `git push origin fresh-main`. `main` is not touched.
3. **Build.** Implement on `feat/rebuild-template`, branched from `fresh-main`, and open the pull
   request against `fresh-main`. CI runs in full, except `Publish` and `Docs`, which run only on
   `main`.
4. **Archive and merge.** Run `openspec archive rebuild-template -y` in the same PR. Once every check
   is green, squash-merge into `fresh-main`.
5. **Switch-over, in one sitting.**
   - Delete the old releases and tags (`gh release delete 0.1.0 --cleanup-tag --yes`, and the same
     for `0.1.1`) and the branch
     `2-remake-as-a-practical-project-instead-of-a-generic-template`.
   - Replace `main`: `git push --force-with-lease=main:<old-sha> origin fresh-main:main`. Classic
     protection allows force pushes for the admin. This must happen before the rulesets exist,
     because their admin bypass works through pull requests only.
   - Run `just configure-repository`. It applies the rulesets and switches Pages to Actions. The old
     `gh-pages` site stops being served until the first `Docs` run.
   - Delete the classic protection
     (`gh api -X DELETE repos/u-ways/fastapi-app-template/branches/main/protection`), restrict the
     `github-pages` environment to `main`, and delete `fresh-main`.
   - Run `gh workflow run CI.yml --ref main`, because the push-triggered run may have checked the
     Pages source before it was switched. That run publishes
     `ghcr.io/u-ways/fastapi-app-template:<sha>` and `:1.0.0` and deploys Pages.
6. **After the switch.**
   - Delete the `gh-pages` branch.
   - Set the description and topics. Keep `is_template=true`.
   - Make the GHCR package public if it was created private.
   - Close issue #2 with the item mapping in tasks.md.
   - Push the signed tag `v1.0.0` to run `Release`.

**Rollback:**

- Until step 5, nothing outside `fresh-main` has changed: delete `fresh-main` to abandon the rebuild.
- During and after step 5, the trigger is a `main` CI run that is still red after one follow-up pull
  request. Delete the `Managed:` rulesets, then restore `main` from the bundle with
  `git push --force origin <bundle-ref>:main`. Deleted releases are recreated from the saved JSON and
  the bundle's tags.
- The GHCR history of the old package name is untouched throughout.

## Open Questions

- Should Dependabot PRs auto-merge once green? This can be added later through a small workflow,
  and it changes nothing here (`allow_auto_merge` is already on).
- Should integration-tier coverage be combined later through `coverage run` in the subprocess? This
  can be revisited without changing any requirement.
