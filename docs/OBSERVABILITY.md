# Observability

- [Health](#health)
- [Logs and wide events](#logs-and-wide-events)
- [Traces](#traces)
- [Metrics](#metrics)
- [Example alert rule](#example-alert-rule)
- [Fault injection for delivery drills](#fault-injection-for-delivery-drills)
- [Local dashboard](#local-dashboard)

## Health

| Endpoint | Answers | Use it for |
|---|---|---|
| `GET /health` | `200` when the worst check is `UP` or `WARN`, `503` when it is `DOWN`; JSON with `status`, `version`, `checks` and `metadata` (`buildSha`, `buildDate`) | readiness |
| `HEAD /health` | the same status code, empty body | cheap readiness polls |
| `GET /health/liveness` | `200`, empty body, without running any check | liveness |

Checks run concurrently with a 2-second budget each; a check that fails or runs out of time is
`DOWN`. Built-in checks: `authentication` (`WARN` when disabled), `fault-injection` (`WARN` when
enabled) and one `dependency:<host><path>` check per `HEALTH_DEPENDENCY_URLS` entry (`UP` for 2xx or
3xx within 1.5 seconds, otherwise `WARN`, cached for 10 seconds).

> [!IMPORTANT]
> Because `/health` can take up to about 2 seconds while a dependency is slow, give the readiness
> probe a `timeoutSeconds` of 3 or more. A slow dependency then reports `WARN` instead of taking the
> pod out of service. The container `HEALTHCHECK` uses liveness and needs no tuning.

## Logs and wide events

Every line on stdout is one JSON object with `timestamp` (RFC 3339, UTC, milliseconds), `level`,
`logger`, `message`, `service.name` and `service.version`, plus `trace.id` and `span.id` while a span
is active. Uvicorn's access log is off; instead each request, except the operational paths, writes
exactly one **wide event** (logger `app.wide_event`):

| Field | Meaning |
|---|---|
| `event.type` | always `wide_event` |
| `http.method`, `http.path`, `http.route` | the method, the path without its query string, the route template or `unmatched` |
| `http.status_code`, `http.status_class` | for example `404` and `4xx` |
| `duration_ms` | time spent in the service |
| `success` | `true` exactly when the status is below 400 and no `error.code` is set |
| `client.ip` | the peer, or the `X-Forwarded-For` client when the peer is in `FORWARDED_ALLOW_IPS` |
| `user.id` | the token's `sub` |
| `feature`, `operation`, `business.*`, `error.code` | added by handlers with `app.context.add_fields` |
| `error.message`, `exception.class`, `exception.stacktrace` | on failures; `error.message` is cut at 500 characters |

The message is `<METHOD> <path> -> <status>`, at `INFO` for 1xx–3xx, `WARN` for 4xx and `ERROR` for
5xx. Wide events never contain the `Authorization` header, tokens, query values or bodies.

## Traces

The service continues an incoming W3C `traceparent`, or starts a new trace, and returns a
`traceresponse` header. FastAPI's native telemetry records exactly one server span per request (named
after the route, with `http.route`), and nothing at all for `/health`, `/health/liveness`, `/metrics`
and the docs paths. The shared HTTP client adds `traceparent` to outbound calls; health dependency
probes are not traced.

Traces, OTLP metrics and logs are exported over OTLP/HTTP only when `OTEL_EXPORTER_OTLP_ENDPOINT` is
set. `OTEL_SDK_DISABLED=true` turns telemetry off completely.

## Metrics

`GET /metrics` serves the Prometheus text format (unless `METRICS_ENABLED=false`). Platforms build on
these names and labels, so treat them as a contract:

| Metric | Type | Labels |
|---|---|---|
| `http_requests_total` | counter | `method`, `route`, `status` |
| `http_request_duration_seconds` | histogram | `method`, `route` |
| `app_build_info` | gauge, always 1 | `version`, `revision` |

Labels are bounded, so clients cannot create new series: `route` is a route template or `unmatched`,
and `method` is one of `CONNECT`, `DELETE`, `GET`, `HEAD`, `OPTIONS`, `PATCH`, `POST`, `PUT`, `QUERY`
and `TRACE`, or `_OTHER`. Operational paths are not counted. The process, platform and garbage
collector collectors are included as well.

> [!NOTE]
> The canary analysis query that decides a progressive rollout belongs to the hosting platform, which
> defines it once for every service; it is not repeated here. It reads `http_requests_total` with a
> `status=~"5.."` error filter. The repository's only copy, for clusters without the platform, is
> [`deploy/kubernetes/components/canary/analysistemplate.yaml`](../deploy/kubernetes/components/canary/analysistemplate.yaml);
> see [Platform integration](PLATFORM.md#canary-drills).

## Example alert rule

```yaml
groups:
  - name: fastapi-app-template
    rules:
      - alert: HighServerErrorRate
        expr: |
          sum by (route) (rate(http_requests_total{status=~"5.."}[5m]))
            / sum by (route) (rate(http_requests_total[5m])) > 0.05
        for: 10m
        labels:
          severity: page
        annotations:
          summary: More than 5% of requests to a route fail with 5xx.
```

## Fault injection for delivery drills

`FAULT_EVERY=N` answers every Nth authenticated, non-operational request with `500` and sets
`error.code=FAULT_INJECTED` in its wide event. Counting is per process and deterministic, so a canary
analysis sees a predictable error rate. Probes are never faulted. The service logs a warning at
startup and `/health` reports the `fault-injection` check as `WARN` while it is enabled.

> [!CAUTION]
> Use `FAULT_EVERY` only in delivery drills; never leave it set in a shared environment.

## Local dashboard

`just deploy-app` starts the [Aspire dashboard](https://aspiredashboard.com/) on
`http://127.0.0.1:18888` and points the app's OTLP export at it, so traces, structured logs and
metrics for every request appear under the app's service name.

___

[Back to the README](../README.md) · [ADR 004](adr/004-export-telemetry-over-otlp-and-expose-prometheus-metrics.md)
