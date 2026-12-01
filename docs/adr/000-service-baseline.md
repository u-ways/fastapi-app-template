# ADR 000: Provide a common service baseline

| Status | Date | Owner | Deciders | Ticket |
|---|---|---|---|---|
| Accepted | 2026-12-01 | @u-ways | @u-ways | Issue 2 in the template repository |

## Problem Statement

Every service needs the same operational contract before it carries business logic: probes,
configuration, authentication, telemetry, logs, a container image and a delivery pipeline. Rebuilding
those per service is slow and leads to drift that platforms cannot rely on.

## Decision

Every service generated from this template provides:

- `GET`/`HEAD /health` (UP, WARN or DOWN with version and build metadata) and `GET /health/liveness`;
- 12-factor settings from the environment, failing fast with the variable's name;
- JWT bearer authentication against a JWKS, on by default, with an anonymous allow-list for
  operational paths;
- OpenTelemetry over OTLP/HTTP, Prometheus `/metrics` and one wide-event JSON log line per request;
- a non-root (UID 65534) image on port 8080 with OCI labels and a `HEALTHCHECK`, built once and
  promoted by tag;
- one command surface (`just`) and a CI pipeline that calls a shared security workflow.

<!-- >>> template-only -->
Template maintainers keep this baseline working in generated repositories: the `Template Bootstrap`
check bootstraps a copy on every pull request and runs `just check` and `just build-image test-image`
on it.
<!-- <<< template-only -->

## Reasons

| Option | Why not chosen |
|---|---|
| A minimal template with only a route | Every team would add probes, auth and telemetry differently, and the platform could not rely on any of them. |
| A shared runtime library | Couples every service's release cycle to the library and hides the code people need to change. |
| A scaffolding tool (copier, cookiecutter) | Needs a tool on every machine and does not work with GitHub's "Use this template" button. |

## Consequences

**Positive:** a new service is deployable on day one, and the platform can rely on the same probe
paths, metric names and image properties everywhere.

**Negative:** the template carries code that a very small service may not need, such as the demo
routes and dependency checks.

**Neutral:** services can change anything; the baseline is a starting point, not a framework.

## Work needed

- Keep the contracts above stable; changing one is a breaking change for platforms.

## Related documents

- [ADR 001](001-use-uv-and-just.md), [Configuration](../CONFIGURATION.md)
