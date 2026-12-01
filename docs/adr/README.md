# Architecture decision records

- [Index](#index)
- [Writing an ADR](#writing-an-adr)

## Index

| ADR | Decision | Status |
|---|---|---|
| [000](000-service-baseline.md) | Provide a common service baseline: what every service from this template provides | Accepted |
| [001](001-use-uv-and-just.md) | Use uv and just as the toolchain | Accepted |
| [002](002-commit-a-generated-openapi-document.md) | Commit a generated OpenAPI document | Accepted |
| [003](003-require-jwt-bearer-authentication.md) | Require JWT bearer authentication by default | Accepted |
| [004](004-export-telemetry-over-otlp-and-expose-prometheus-metrics.md) | Export telemetry over OTLP and expose Prometheus metrics | Accepted |
| [005](005-build-the-image-once-and-promote-it.md) | Build the image once and promote it | Accepted |
| [008](008-openchoreo-workload-descriptor-only.md) | Carry only the OpenChoreo workload descriptor | Accepted |
| [009](009-kustomize-base-with-canary-component.md) | Deploy with a kustomize base and an opt-in canary component | Accepted |
| [010](010-coverage-evidence-as-commit-status.md) | Publish coverage evidence as a commit status keyed by the full SHA | Accepted |

<!-- >>> template-only -->
Template-only ADRs:

| ADR | Decision | Status |
|---|---|---|
| [006](006-bootstrap-generated-repositories-with-a-first-run-workflow.md) | Bootstrap generated repositories with a first-run workflow | Accepted |
| [007](007-start-on-a-fresh-history.md) | Start the rebuild on a fresh history | Accepted |

> [!NOTE]
> ADRs 006 and 007 concern the template itself and are removed by the bootstrap. Generated
> repositories keep the gap in the numbering, so their own ADRs never collide with the template's.
<!-- <<< template-only -->

## Writing an ADR

- Copy the shape of an existing ADR into `docs/adr/NNN-kebab-title.md`, with the next free number.
- The heading is `# ADR NNN: <the decision as an imperative>`, for example `# ADR 008: Store orders in
  PostgreSQL`.
- The header is a table of Status, Date, Owner, Deciders and Ticket.
- The sections are, in order: Problem Statement, Decision, Reasons (with a table of the alternatives
  and why they lost), Consequences (Positive / Negative / Neutral), Work needed and Related documents.
- Keep it under 100 lines and self-contained: a reader should not need the pull request.
- Add a row to the index above. The contract tests check the heading, the sections, the length and
  the index.
- Supersede rather than rewrite: set the old ADR's status to `Superseded by NNN`.

___

[Back to the README](../../README.md)
