# ADR 002: Commit a generated OpenAPI document

| Status | Date | Owner | Deciders | Ticket |
|---|---|---|---|---|
| Accepted | 2026-12-01 | @u-ways | @u-ways | Issue 2 in the template repository |

## Problem Statement

Consumers need a stable, reviewable API description, and a published reference that matches the
released code. Hand-written schemas drift from the code; schemas only available at run time make API
changes invisible in review.

## Decision

- FastAPI generates the document from the code (code-first).
- `docs/api/openapi.json` is committed, rendered deterministically: sorted keys, two-space indent,
  trailing newline, `info.title` from the distribution name and `info.version` from
  `.project-version`. Settings such as `BUILD_VERSION` or `AUTH_ENABLED` never change it.
- `just check-openapi`, part of `just check`, fails with a diff and the `just export-openapi` hint
  when the committed file is stale.
- CI publishes a static ReDoc page of the committed file to GitHub Pages from `main`.

## Reasons

| Option | Why not chosen |
|---|---|
| A hand-written, schema-first `openapi.yml` | Fights FastAPI, doubles the work of every route change and drifts silently. |
| Generate only at run time | API changes would not show up in pull requests, and Pages would need a running service. |
| Generate in CI without committing | Reviewers would not see the change, and the published reference could differ from what was reviewed. |

## Consequences

**Positive:** every API change is visible in review as a diff of `docs/api/openapi.json`; the published
reference matches `main`.

**Negative:** contributors must run `just export-openapi` after API changes; the check tells them when.

**Neutral:** the live `/openapi.json` reports `BUILD_VERSION` instead of `.project-version`.

## Work needed

- None beyond running `just export-openapi` with API changes.

## Related documents

- [OpenAPI](../OPENAPI.md), [ADR 000](000-service-baseline.md)
