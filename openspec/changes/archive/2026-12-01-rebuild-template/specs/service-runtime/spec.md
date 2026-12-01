# Spec Delta: service-runtime

## Purpose

Defines the HTTP contract and runtime behaviour of every service generated from the template. This
covers health, metrics, configuration, authentication, telemetry, request logging, fault injection,
API docs and shutdown, so that platforms and operators can rely on them without reading the code.

## ADDED Requirements

### Requirement: Health endpoint reports status, version and build metadata
The service SHALL answer `GET /health` with a JSON body holding `status` (`UP`, `WARN` or `DOWN`),
`version`, `checks` (a list of objects with `name`, `description` and `status`) and `metadata`
(an object with `buildSha` and `buildDate`). It SHALL return HTTP 200 when the status is `UP` or
`WARN` and HTTP 503 when it is `DOWN`.

#### Scenario: All checks pass
- **WHEN** every registered health check reports `UP` and a client sends `GET /health`
- **THEN** the response is 200 with `"status": "UP"`
- **AND** `version` equals the `BUILD_VERSION` setting and `metadata.buildSha` and `metadata.buildDate` equal `BUILD_SHA` and `BUILD_DATE`

#### Scenario: A check warns
- **WHEN** one check reports `WARN`, the others report `UP` and a client sends `GET /health`
- **THEN** the response is 200 with `"status": "WARN"` and the warning check is listed with `"status": "WARN"`

#### Scenario: A check is down
- **WHEN** one check reports `DOWN` and a client sends `GET /health`
- **THEN** the response is 503 with `"status": "DOWN"`

### Requirement: Overall health is the worst check status
The service SHALL derive the overall health status from the most severe check, ranked
`DOWN` > `WARN` > `UP`. With no checks registered the status SHALL be `UP`. Checks SHALL run
concurrently, each with a 2-second budget, so `GET /health` answers within about 2 seconds even
when a check hangs. A check that raises an error or exceeds its budget SHALL count as `DOWN` for
that check.

#### Scenario: Mixed results
- **WHEN** the checks report `UP`, `WARN` and `DOWN`
- **THEN** the overall status is `DOWN`

#### Scenario: Failing check implementation
- **WHEN** a check raises an exception during `GET /health`
- **THEN** that check is reported as `DOWN` and the response is 503 instead of 500

#### Scenario: Hanging check
- **WHEN** a registered check never returns and a client sends `GET /health`
- **THEN** the response arrives within 2.5 seconds, the check is reported as `DOWN` and the status code is 503

### Requirement: HEAD on the health endpoint returns status only
The service SHALL answer `HEAD /health` with the same status code that `GET /health` would return
at that moment, and with an empty body.

#### Scenario: Healthy HEAD request
- **WHEN** all checks are `UP` and a client sends `HEAD /health`
- **THEN** the response is 200 with an empty body

#### Scenario: Unhealthy HEAD request
- **WHEN** a check reports `DOWN` and a client sends `HEAD /health`
- **THEN** the response is 503 with an empty body

### Requirement: Liveness endpoint ignores dependencies
The service SHALL answer `GET /health/liveness` with HTTP 200 and an empty body whenever the process
can serve HTTP, without running any health check.

#### Scenario: Liveness while a dependency is down
- **WHEN** a health check reports `DOWN` and a client sends `GET /health/liveness`
- **THEN** the response is 200 with an empty body

### Requirement: Built-in health checks surface risky configuration
The service SHALL register an `authentication` check that reports `WARN` when authentication is
disabled and `UP` otherwise, and a `fault-injection` check that reports `WARN` when fault injection
is enabled and `UP` otherwise.

#### Scenario: Authentication disabled
- **WHEN** the service starts with `AUTH_ENABLED=false` and a client sends `GET /health`
- **THEN** the response is 200 with `"status": "WARN"` and the `authentication` check reports `WARN`

#### Scenario: Fault injection enabled
- **WHEN** the service starts with `FAULT_EVERY=3` and a client sends `GET /health`
- **THEN** the `fault-injection` check reports `WARN`

### Requirement: Optional HTTP dependency checks
For each URL in `HEALTH_DEPENDENCY_URLS` (comma-separated, empty by default) the service SHALL
register a check that reports `UP` when the URL answers a GET with a 2xx or 3xx status within 1.5
seconds and `WARN` otherwise. Each result SHALL be cached for at most 10 seconds. Dependency probes
SHALL NOT create spans, because health traffic is not traced.

#### Scenario: Reachable dependency
- **WHEN** a configured dependency URL answers 200 and a client sends `GET /health`
- **THEN** the dependency's check reports `UP`

#### Scenario: Unreachable dependency
- **WHEN** a configured dependency URL times out and a client sends `GET /health`
- **THEN** the dependency's check reports `WARN` and the response is 200

#### Scenario: Cached result
- **WHEN** two `GET /health` requests arrive within 10 seconds
- **THEN** the dependency URL receives at most one request

#### Scenario: Dependency probe is not traced
- **WHEN** a client sends `GET /health` and a dependency check calls its URL
- **THEN** no span of any kind is recorded and the outbound request carries no `traceparent` header

### Requirement: Outbound HTTP calls carry trace context and time out
Every outbound HTTP request that the service makes through its shared HTTP client while a span is
active SHALL carry a W3C `traceparent` header for that span's trace. Every outbound request SHALL
time out after 5 seconds unless the caller sets a shorter timeout.

#### Scenario: Trace propagation from an active span
- **WHEN** code calls a URL through the shared client inside an active span
- **THEN** the outbound request carries a `traceparent` header with that span's trace id

### Requirement: Prometheus metrics endpoint
When `METRICS_ENABLED` is true, which is the default, the service SHALL expose Prometheus text-format
metrics at `GET /metrics`. They SHALL include `http_requests_total{method,route,status}`,
`http_request_duration_seconds{method,route}` and `app_build_info{version,revision}`. When
`METRICS_ENABLED` is false, `/metrics` SHALL return 404.

#### Scenario: Request counted by route template
- **WHEN** an authenticated client sends `GET /greetings/alice` and then scrapes `/metrics`
- **THEN** `http_requests_total{method="GET",route="/greetings/{name}",status="200"}` is at least 1

#### Scenario: Server errors are counted
- **WHEN** a request to a non-excluded route returns 500
- **THEN** `http_requests_total` has a sample with `status="500"` for that route

#### Scenario: Operational endpoints are not counted
- **WHEN** a client requests `/health`, `/health/liveness`, `/metrics` and `/docs`
- **THEN** none of those requests changes `http_requests_total`

### Requirement: Metric labels are bounded
Clients SHALL NOT be able to create new metric series. The `route` label SHALL be the matched route
template, or `unmatched` for any path that matches no route. The `method` label SHALL be one of
`CONNECT`, `DELETE`, `GET`, `HEAD`, `OPTIONS`, `PATCH`, `POST`, `PUT`, `QUERY` and `TRACE`, or
`_OTHER` for any other method.

#### Scenario: Unmatched paths do not create new series
- **WHEN** a client requests 100 different unknown paths
- **THEN** all of them are counted under the single label value `route="unmatched"`

#### Scenario: Unknown methods do not create new series
- **WHEN** a client sends requests with the methods `FOO` and `BAR`
- **THEN** both are counted under the single label value `method="_OTHER"`

### Requirement: Configuration comes only from the environment
The service SHALL read every setting from environment variables. Each variable SHALL be documented
with its default or marked as required. An optional, git-ignored `.env` file SHALL be read for local
runs. List settings SHALL be plain comma-separated values. On an invalid value, a value that cannot
be parsed or a missing required value, the service SHALL refuse to start, exit non-zero and name
the offending variable without printing a traceback.

#### Scenario: Invalid value
- **WHEN** the service starts with `PORT=not-a-number`
- **THEN** the process exits with a non-zero code and its error output names `PORT`

#### Scenario: Missing identity settings
- **WHEN** the service starts with `AUTH_ENABLED=true` and no `OIDC_ISSUER`
- **THEN** the process exits with a non-zero code and its error output names `OIDC_ISSUER`

#### Scenario: Comma-separated lists
- **WHEN** the service starts with `AUTH_ALGORITHMS=RS256,ES256` and `HEALTH_DEPENDENCY_URLS=http://a.test/health,http://b.test/health`
- **THEN** each setting is read as a two-item list and the service starts

#### Scenario: Defaults are enough for an anonymous probe
- **WHEN** the service starts with `AUTH_ENABLED=false` and no other variables set
- **THEN** `GET /health` answers 200

### Requirement: Bearer authentication is on by default
With authentication enabled, the service SHALL reject every request whose path is not on the
anonymous allow-list unless it carries a valid `Authorization: Bearer <JWT>`. A missing token SHALL
return 401 with `WWW-Authenticate: Bearer`. An invalid token SHALL return 401 with
`WWW-Authenticate: Bearer error="invalid_token"`.

#### Scenario: Missing token
- **WHEN** a client sends `GET /greetings/alice` with no `Authorization` header
- **THEN** the response is 401 with a `WWW-Authenticate` header that starts with `Bearer`

#### Scenario: Valid token
- **WHEN** a client sends `GET /greetings/alice` with a valid token from the configured issuer
- **THEN** the response is 200

#### Scenario: New routes are protected without extra code
- **WHEN** a developer adds a route that is not on the allow-list and a client calls it without a token
- **THEN** the response is 401

#### Scenario: WebSocket handshake without a token
- **WHEN** a developer adds a WebSocket route and a client opens it without a valid token
- **THEN** the handshake is closed before it is accepted, with code 1008 (or 1013 when no signing keys can be fetched)

### Requirement: Tokens are validated against the issuer's keys and claims
The service SHALL accept a token only if all of the following hold:
- it is signed by a key from the issuer's JWKS, selected by `kid`;
- its algorithm is in `AUTH_ALGORITHMS` (default `RS256,ES256`);
- `iss` equals `OIDC_ISSUER`;
- `aud` contains `OIDC_AUDIENCE`;
- `exp` and `iat` are present and valid, with `AUTH_LEEWAY_SECONDS` of leeway (default 30).

#### Scenario: Expired token
- **WHEN** a client presents a token whose `exp` is more than the leeway in the past
- **THEN** the response is 401 with `error="invalid_token"`

#### Scenario: Wrong audience or issuer
- **WHEN** a client presents a token whose `aud` lacks `OIDC_AUDIENCE` or whose `iss` differs from `OIDC_ISSUER`
- **THEN** the response is 401

#### Scenario: Disallowed algorithm
- **WHEN** a client presents a token signed with `HS256` or with `alg` set to `none`
- **THEN** the response is 401

#### Scenario: Rotated signing key
- **WHEN** the issuer starts signing with a new key whose `kid` is not yet cached
- **THEN** the service refreshes the JWKS once and accepts the token

### Requirement: JWKS location is configurable or discovered
The service SHALL fetch signing keys from `OIDC_JWKS_URL` when it is set. Otherwise it SHALL read
`jwks_uri` from `<OIDC_ISSUER>/.well-known/openid-configuration`. Keys SHALL be cached for
`AUTH_JWKS_CACHE_SECONDS` (default 300). Refreshes caused by an unknown `kid` SHALL be limited to
one per 30 seconds.

#### Scenario: Discovery
- **WHEN** `OIDC_JWKS_URL` is unset and a valid token arrives
- **THEN** the service reads the discovery document once, fetches `jwks_uri` and accepts the token

#### Scenario: Unknown key flood
- **WHEN** 50 tokens with random unknown `kid` values arrive within 30 seconds
- **THEN** the JWKS endpoint receives at most one refresh request

### Requirement: Identity provider outages are not reported as bad credentials
When signing keys cannot be fetched and none are cached, the service SHALL answer a request that
needs authentication with 503 and SHALL NOT answer 401. When keys are cached, they SHALL keep
serving during an outage, and after a failed fetch the next attempt SHALL wait 5 seconds.

#### Scenario: JWKS unreachable
- **WHEN** the JWKS endpoint is unreachable, no keys are cached and a client presents a token
- **THEN** the response is 503

#### Scenario: Outage with stale keys
- **WHEN** the cached keys are older than `AUTH_JWKS_CACHE_SECONDS`, the JWKS endpoint is unreachable and 20 valid tokens arrive within 5 seconds
- **THEN** every request is answered 200 and the JWKS endpoint receives one request

### Requirement: Anonymous allow-list for operational endpoints
The service SHALL serve these exact paths without authentication: `/health`, `/health/liveness`,
`/metrics`, `/docs`, `/docs/oauth2-redirect`, `/redoc` and `/openapi.json`. No other path SHALL be
anonymous unless authentication is disabled.

#### Scenario: Probe without a token
- **WHEN** a client without a token sends `GET /health`, `GET /health/liveness` or `GET /metrics`
- **THEN** each request is answered without a 401

#### Scenario: Lookalike path
- **WHEN** a client without a token sends `GET /health/../greetings/alice` or `GET /healthz`
- **THEN** the response is 401 or 404 and never 200

### Requirement: Authentication can be disabled explicitly
When `AUTH_ENABLED=false`, the service SHALL serve every route without a token. It SHALL log a
`WARN` line at startup saying that authentication is disabled, and the `authentication` health check
SHALL report `WARN`.

#### Scenario: Local run without identity provider
- **WHEN** the service starts with `AUTH_ENABLED=false` and a client sends `GET /greetings/alice` with no token
- **THEN** the response is 200 and the startup log contains a `WARN` line about disabled authentication

### Requirement: Authenticated caller identity is available to handlers
For an authenticated request, the service SHALL make the token's `sub` claim available to request
handlers. It SHALL record that claim as `user.id` in the request's wide event.

#### Scenario: Caller recorded
- **WHEN** a client with a token whose `sub` is `client-a` sends `GET /greetings/alice`
- **THEN** the wide event for that request has `user.id` equal to `client-a`

### Requirement: Stateless demo resource
The service SHALL serve two authenticated example routes:
- `GET /greetings/{name}` returns 200 with `{"greeting": "Hello, <name>!", "style": "casual"}`.
- `POST /greetings` with `{"name": <1-64 chars>, "style": "casual"|"formal"}` returns 201 with
  the greeting in that style.

Invalid input SHALL return 422. The routes SHALL keep no state between requests.

#### Scenario: Formal greeting
- **WHEN** an authenticated client posts `{"name": "Ada", "style": "formal"}` to `/greetings`
- **THEN** the response is 201 with `{"greeting": "Good day, Ada.", "style": "formal"}`

#### Scenario: Invalid name
- **WHEN** an authenticated client posts `{"name": ""}` to `/greetings`
- **THEN** the response is 422

### Requirement: OpenAPI document declares security accurately
The served OpenAPI document SHALL declare a `bearerAuth` HTTP bearer security scheme. It SHALL apply
that scheme to every operation that requires authentication and document a 401 response for each
one. Every operation on the anonymous allow-list SHALL declare `security: []`.

#### Scenario: Spec matches behaviour
- **WHEN** a test walks every operation in `/openapi.json` and calls it without a token
- **THEN** every operation that declares `bearerAuth` answers 401 and every operation that declares `security: []` does not

### Requirement: API docs can be switched off
When `DOCS_ENABLED` is true, which is the default, the service SHALL serve Swagger UI at `/docs`,
ReDoc at `/redoc` and the OpenAPI document at `/openapi.json`. When it is false, all three paths
SHALL return 404.

#### Scenario: Docs disabled
- **WHEN** the service starts with `DOCS_ENABLED=false` and a client requests `/docs`, `/redoc` or `/openapi.json`
- **THEN** each response is 404

### Requirement: Incoming trace context is honoured
The service SHALL continue the trace of an incoming W3C `traceparent` header, or start a new trace
when there is none. Each request that is not on the anonymous allow-list SHALL produce exactly one
server span, which carries `http.route` when a route matched. The service SHALL return a
`traceresponse` header that carries the trace id. Requests to `/health`, `/health/liveness`, `/metrics` and the docs paths SHALL
NOT produce spans of any kind.

#### Scenario: Caller trace continued
- **WHEN** a client sends `traceparent: 00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01` to an authenticated route
- **THEN** the response's `traceresponse` header and the request's wide event both carry trace id `0af7651916cd43dd8448eb211c80319c`

#### Scenario: One server span per request
- **WHEN** an authenticated client sends `GET /greetings/alice`
- **THEN** exactly one server span is recorded for that request, with `http.route` `/greetings/{name}`

#### Scenario: Operational paths are not traced
- **WHEN** a client requests each path on the anonymous allow-list
- **THEN** no span of any kind is recorded for those requests

### Requirement: Telemetry is exported over OTLP only when configured
When `OTEL_EXPORTER_OTLP_ENDPOINT` is set, the service SHALL export traces, metrics and logs over
OTLP/HTTP with protobuf encoding. Any `OTEL_EXPORTER_OTLP_PROTOCOL` other than `http/protobuf` SHALL
fail fast at startup. When the endpoint is unset, the service SHALL keep trace context active but
make no export attempts. `OTEL_SDK_DISABLED=true` SHALL turn telemetry off completely.

#### Scenario: Exporting to a collector
- **WHEN** the service runs with `OTEL_EXPORTER_OTLP_ENDPOINT` pointing at an OTLP receiver and serves an authenticated request
- **THEN** the receiver gets a span, a log record and HTTP server metrics whose `service.name` is the app name

#### Scenario: No collector configured
- **WHEN** the service runs without `OTEL_EXPORTER_OTLP_ENDPOINT` and serves requests for 30 seconds
- **THEN** it logs no export errors and responses still carry a `traceresponse` header

#### Scenario: Unsupported protocol
- **WHEN** the service starts with `OTEL_EXPORTER_OTLP_PROTOCOL=grpc`
- **THEN** the process exits with a non-zero code and its error output names `OTEL_EXPORTER_OTLP_PROTOCOL`

### Requirement: Logs are single-line JSON
Every log line the service writes to stdout SHALL be one JSON object. Each object SHALL hold at least
`timestamp` (RFC 3339, UTC), `level`, `logger`, `message`, `service.name` and `service.version`.
Lines written while a span is active SHALL also carry `trace.id` and `span.id`. Per-request access
logs from the HTTP server SHALL be off.

#### Scenario: Log line inside a request
- **WHEN** a handler logs a message while serving a traced request
- **THEN** stdout holds one parseable JSON line with that message and the request's `trace.id`

### Requirement: One wide event per request
For each request whose path is not excluded, the service SHALL write exactly one log line with
`event.type` = `wide_event`, `http.method`, `http.path`, `http.route` (route template, or `unmatched`),
`http.status_code`, `http.status_class`, `duration_ms`, `success` and `client.ip`. The message SHALL be
`<METHOD> <path> -> <status>`, at INFO for 1xx-3xx, WARN for 4xx and ERROR for 5xx.

#### Scenario: Successful request
- **WHEN** an authenticated client sends `GET /greetings/alice`
- **THEN** exactly one wide event is written, at INFO, with `http.route` `/greetings/{name}`, `http.status_code` 200 and `success` true

#### Scenario: Rejected request is still logged
- **WHEN** a client without a token sends `GET /greetings/alice`
- **THEN** exactly one wide event is written, at WARN, with `http.status_code` 401

#### Scenario: Unhandled exception
- **WHEN** a handler raises an unexpected exception
- **THEN** the response is 500 and exactly one wide event is written, at ERROR, with `exception.class` and `error.message` set

#### Scenario: Excluded paths
- **WHEN** a client requests `/health`, `/health/liveness`, `/metrics` or a docs path
- **THEN** no wide event is written for those requests

### Requirement: Wide event outcome and trace fields
A wide event's `success` field SHALL be true exactly when the status code is below 400 and no
`error.code` is set. When a span is active, the wide event SHALL also carry `trace.id` and `span.id`,
the same names that ordinary log lines use.

#### Scenario: Client error is not a success
- **WHEN** an authenticated client sends a request that is answered with 404
- **THEN** the wide event has `success` false, and `trace.id` and `span.id` are set

### Requirement: Wide events never leak credentials or payloads
Wide events SHALL NOT contain the `Authorization` header, token contents, query-string values,
request bodies or response bodies. `error.message` SHALL be truncated to 500 characters.

#### Scenario: Token never logged
- **WHEN** a client sends a request with a bearer token and the query string `?secret=xyz`
- **THEN** no log line contains the token or the string `xyz`

### Requirement: Handlers can enrich the wide event
The service SHALL let request handlers add `feature`, `operation`, `business.*` and `error.code`
fields to the current request's wide event. The demo routes SHALL set `feature` to `greetings` and
`operation` to `get-greeting` or `create-greeting`.

#### Scenario: Demo enrichment
- **WHEN** an authenticated client posts a valid greeting
- **THEN** the wide event has `feature` `greetings` and `operation` `create-greeting`

### Requirement: Deterministic fault injection for delivery drills
When `FAULT_EVERY` is N > 0, the service SHALL answer every Nth eligible request with 500 and set
`error.code` to `FAULT_INJECTED` in its wide event. A request is eligible when it passed
authentication and is not on the anonymous allow-list, and eligible requests are counted per process.
The default SHALL be 0 (off), and enabling it SHALL log a `WARN` line at startup.

#### Scenario: Every second request fails
- **WHEN** the service runs with `FAULT_EVERY=2` and an authenticated client sends four `GET /greetings/alice` requests
- **THEN** exactly the second and fourth responses are 500 and `http_requests_total` records two 500s

#### Scenario: Probes unaffected
- **WHEN** the service runs with `FAULT_EVERY=1` and a client sends `GET /health/liveness`
- **THEN** the response is 200

### Requirement: Graceful shutdown
On SIGTERM the service SHALL stop accepting new connections. It SHALL let in-flight requests finish
for up to `SHUTDOWN_GRACE_SECONDS` (default 15), flush buffered telemetry and exit with code 0,
whether or not it runs as PID 1.

#### Scenario: In-flight request completes
- **WHEN** the service runs as a child process and SIGTERM arrives while a request is being served that will finish within the grace period
- **THEN** that request completes successfully and the process exits with code 0, not with a signal status

### Requirement: Listening address
The service SHALL listen on `HOST`:`PORT`. The defaults SHALL be `127.0.0.1` and `8080` when run
from source. The container image SHALL set `HOST=0.0.0.0`. The service SHALL honour forwarded
headers only from addresses in `FORWARDED_ALLOW_IPS`.

#### Scenario: Source run is local only
- **WHEN** a developer starts the service from source with no `HOST` set
- **THEN** it listens on 127.0.0.1:8080 and not on any other interface

#### Scenario: Forwarded header from an untrusted peer
- **WHEN** the service runs with `FORWARDED_ALLOW_IPS=192.0.2.1` and a client connecting from 127.0.0.1 sends `X-Forwarded-For: 203.0.113.9`
- **THEN** the request's wide event has `client.ip` equal to `127.0.0.1`

#### Scenario: Forwarded header from a trusted proxy
- **WHEN** the service runs with the default `FORWARDED_ALLOW_IPS` and a client connecting from 127.0.0.1 sends `X-Forwarded-For: 203.0.113.9`
- **THEN** the request's wide event has `client.ip` equal to `203.0.113.9`
