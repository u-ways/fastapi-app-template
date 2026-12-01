# ADR 004: Export telemetry over OTLP and expose Prometheus metrics

| Status | Date | Owner | Deciders | Ticket |
|---|---|---|---|---|
| Accepted | 2026-12-01 | @u-ways | @u-ways | Issue 2 in the template repository |

## Problem Statement

Operators need traces, logs and metrics from every service without per-service set-up, and the
platform's progressive delivery needs a stable error-rate metric it can query. Telemetry must not
fail a service that has no collector, and operational traffic must not drown real requests.

## Decision

- An OpenTelemetry SDK set up in code: a tracer provider is always installed (so `traceparent` is
  honoured and log lines carry ids), and OTLP/HTTP exporters for traces, metrics and logs are added
  only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set.
- Server spans come from FastAPI's native telemetry with `exclude` set to the exact operational
  paths; FastAPI's own exception logs are off because the wide event records each failure once.
- Logs are standard-library JSON lines with one wide event per request, bridged to OTLP.
- Prometheus `/metrics` with `http_requests_total`, `http_request_duration_seconds` and
  `app_build_info`, with bounded `route` and `method` labels.

## Reasons

| Option | Why not chosen |
|---|---|
| `opentelemetry-instrumentation-fastapi` | Beta, classifiers stop at Python 3.14, and its URL exclusions match full URLs, so anchored path rules never match. |
| Zero-code `opentelemetry-instrument` | Hard to test; exclusions and shutdown become implicit. |
| The gRPC exporter | An extra native dependency; every target here accepts OTLP/HTTP. |
| The OTel Prometheus exporter | Beta, and semantic-convention metric names would tie platform queries to convention migrations. |
| OTLP metrics only | The platform's Prometheus scrapes pods, so rollout analysis would need a collector hop. |
| structlog | Another dependency for about 60 lines of standard-library code. |

## Consequences

**Positive:** a service exports nothing until configured, yet always propagates trace context; the
metric contract is small, bounded and stable; unit tests pin the span and exclusion behaviour.

**Negative:** HTTP metrics exist twice (OTLP and Prometheus) when a collector is configured.

**Neutral:** the logs SDK sits under an underscore module in OpenTelemetry 1.45; it is imported in one
place only.

## Work needed

- Keep the metric names and labels stable; renaming one breaks platform queries and alerts.

## Related documents

- [Observability](../OBSERVABILITY.md), [ADR 000](000-service-baseline.md)
