# ADR 007: Start the rebuild on a fresh history

| Status | Date | Owner | Deciders | Ticket |
|---|---|---|---|---|
| Accepted | 2026-12-01 | @u-ways | @u-ways | Issue 2 in the template repository |

## Problem Statement

The first template (April 2024) used Python 3.11, Poetry, black and flake8, ran as root on port 80,
pushed `:latest` from every branch and carried 16 Dependabot alerts in its lockfile. Every file is
replaced by the rebuild, and generated repositories inherit the template's history.

## Decision

The rebuild starts on a new root commit. The old history is kept only in an off-repository
`git bundle` backup, together with the metadata of the `0.1.0` and `0.1.1` releases. The old tags,
releases and stale branches are deleted when `main` switches to the new history, and releases
restart at `v1.0.0` with `v`-prefixed tags.

## Reasons

| Option | Why not chosen |
|---|---|
| Rewrite in place on top of the old history | Generated repositories would inherit commits for code that no longer exists, and the old unprefixed tags would clash with the `v` scheme. |
| A new repository | Loses the template's name, stars and links, and the platform already points at this one. |

## Consequences

**Positive:** generated repositories start from a short, relevant history, and release tags follow
one scheme.

**Negative:** links to old commits break. The backup bundle is the only record of the first iteration.

**Neutral:** the old GHCR package `fastapi-microservice-py` is left untouched.

## Work needed

- Restore from the bundle with `git push --force origin <bundle-ref>:main` if the switch-over has to
  be rolled back.

## Related documents

- [ADR 000](000-service-baseline.md)
