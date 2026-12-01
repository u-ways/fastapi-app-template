# ADR 010: Publish coverage evidence as a commit status keyed by the full SHA

| Status | Date | Owner | Deciders | Ticket |
|---|---|---|---|---|
| Accepted | 2026-12-01 | @u-ways | @u-ways | OpenSpec change `add-platform-integration` of the template |

## Problem Statement

The oss-platform admits a release to staging and production only when its `commit-sha` annotation
names a commit with enough unit coverage. The platform cannot reach GitHub Actions, and the server must
hold no GitHub credentials, so it needs a release identity it can derive from the image and a coverage
figure it can read for that identity, both stable over time.

## Decision

- The release identity is the full 40-character commit SHA: the image tag, the OCI revision label,
  the `commit-sha` annotation and `/health` `metadata.buildSha` carry the same value. Nothing accepts a
  short SHA.
- `[tool.coverage.report] precision = 2`, so coverage.py's gate and the published figure round alike.
- `Validate` writes `build/reports/coverage-record.json` (`schemaVersion` 1, repository, commit,
  coverage, minimum, generation time) with `just report-coverage`, even when the gate fails, and keeps
  it in the `test-reports` artefact.
- A separate `Coverage` job, the only job with `statuses: write`, installs only `just` and publishes
  the record with a standard-library script as the commit status `coverage`
  (`coverage=NN.NN% minimum=MM%`, `success` or `failure`). Forks and merge groups publish nothing.
- `Validate` runs untrusted code (tests and dev dependencies), so `Coverage` takes only the figure
  from the record: the commit and repository come from its own run and must match the record, and the
  minimum comes from the checkout. Readers accept only statuses that `github-actions[bot]` posted from
  a `CI.yml` run for the same SHA.

## Reasons

| Option | Why not chosen |
|---|---|
| A 12-character SHA | Ambiguous over time and different from the tag and the label, so lookups need two key formats. |
| An OCI label with the coverage | `Build` and `Validate` run in parallel; a label would serialise them and tie the image to one test run. |
| An OCI referrer artefact | An extra pinned tool on both sides for one number. |
| The workflow artefact only | Downloads need a token and artefacts expire after 90 days; it stays as the second path. |
| JSON on GitHub Pages | Each deployment replaces the whole site, so history is lost. |
| A check run | Needs `checks: write` and a richer API for no gain. |

## Consequences

**Positive:** anyone can read a commit's coverage without a token, for as long as the commit exists;
the figure matches `just check` exactly.

**Negative:** anonymous reads are limited to 60 requests an hour; GitHub keeps every status, so a
re-run adds a newer one that readers must prefer. The figure is measured by the run's own tests, so a
compromised test run could still overstate the coverage of the commit it tested, though of no other.

**Neutral:** the template gate (85%) and the platform minimum (80%) differ; each side applies its own
to the same figure.

## Work needed

- None in this repository; the platform reads the status or the artefact into its coverage data.

## Related documents

- [Platform integration](../PLATFORM.md#release-evidence), [Releasing](../RELEASING.md),
  [ADR 005](005-build-the-image-once-and-promote-it.md)
