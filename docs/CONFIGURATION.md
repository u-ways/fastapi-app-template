# Configuration

- [How settings are read](#how-settings-are-read)
- [Variables](#variables)
- [Failing fast](#failing-fast)

## How settings are read

The service reads every setting from environment variables, following the
[twelve-factor](https://12factor.net/config) approach. For local runs from source it also reads an
optional, git-ignored `.env` file in the working directory; `.env.example` shows the usual entries.
The `.env` file is never part of the image (see [IMAGE.md](IMAGE.md)).

List settings are plain comma-separated values, for example `AUTH_ALGORITHMS=RS256,ES256`.

## Variables

| Variable | Default | Notes |
|---|---|---|
| `APP_NAME` | `fastapi-app-template` (the distribution name) | `service.name`, the OpenAPI title and `/health` |
| `APP_DESCRIPTION` | the distribution's `Summary` metadata | the OpenAPI description |
| `BUILD_VERSION` | `DEV-SNAPSHOT` | set by the image; reported by `/health` and `app_build_info` |
| `BUILD_SHA` | `unknown` | set by the image; the full git SHA |
| `BUILD_DATE` | `unknown` | set by the image; the commit time in RFC 3339 UTC |
| `HOST` | `127.0.0.1` | the image sets `0.0.0.0` |
| `PORT` | `8080` | 1–65535 |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | proxies trusted for `X-Forwarded-*` headers (comma-separated, or `*`) |
| `LOG_LEVEL` | `INFO` | root log level: `DEBUG`, `INFO`, `WARN`, `ERROR` or `CRITICAL` |
| `AUTH_ENABLED` | `true` | `false` serves every route anonymously, logs a warning at startup and reports `WARN` in `/health` |
| `OIDC_ISSUER` | required when `AUTH_ENABLED` is `true` | must equal the token's `iss` exactly |
| `OIDC_AUDIENCE` | required when `AUTH_ENABLED` is `true` | must be a member of the token's `aud` |
| `OIDC_JWKS_URL` | unset: discovered from `<OIDC_ISSUER>/.well-known/openid-configuration` | where signing keys are fetched |
| `AUTH_ALGORITHMS` | `RS256,ES256` | comma-separated; asymmetric algorithms only, never `none` or HMAC |
| `AUTH_LEEWAY_SECONDS` | `30` | clock skew allowed for `exp` and `iat` |
| `AUTH_JWKS_CACHE_SECONDS` | `300` | how long fetched keys are kept |
| `METRICS_ENABLED` | `true` | `false` makes `/metrics` return 404 |
| `DOCS_ENABLED` | `true` | `false` makes `/docs`, `/redoc` and `/openapi.json` return 404 |
| `HEALTH_DEPENDENCY_URLS` | unset (empty) | comma-separated http(s) URLs checked by `/health` |
| `FAULT_EVERY` | `0` | delivery drills only: every Nth eligible request answers 500 |
| `SHUTDOWN_GRACE_SECONDS` | `15` | how long in-flight requests may finish after SIGTERM; keep below the orchestrator's grace period |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset | OTLP/HTTP base URL; telemetry is exported only when set |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` | any other value fails fast |
| `OTEL_SDK_DISABLED` | `false` | `true` turns telemetry off completely |
| `OTEL_SERVICE_NAME` | unset (`APP_NAME` is used) | standard OpenTelemetry variable; overrides `service.name` in telemetry and logs |
| `OTEL_RESOURCE_ATTRIBUTES` | unset | standard OpenTelemetry variable; extra resource attributes such as `deployment.environment.name=dev` |

> [!IMPORTANT]
> `AUTH_ENABLED=false` is for local experiments only. The `authentication` health check reports
> `WARN` while it is set, so a deployment never runs that way unnoticed.

## Failing fast

`python -m app` validates every setting before it starts the server. For each invalid, unparsable or
missing value it prints `invalid setting <VARIABLE>: <reason>` to stderr, without a traceback, and
exits with code 2:

```console
$ PORT=not-a-number AUTH_ENABLED=false python -m app
invalid setting PORT: Input should be a valid integer, unable to parse string as an integer
```

___

[Back to the README](../README.md)
