# ADR 001: Use uv and just as the toolchain

| Status | Date | Owner | Deciders | Ticket |
|---|---|---|---|---|
| Accepted | 2026-12-01 | @u-ways | @u-ways | Issue 2 in the template repository |

## Problem Statement

Contributors need one way to install Python, lock dependencies, build, test and run the service on
Linux and macOS, without a system Python and without memorising tool flags. CI must run exactly what
contributors run.

## Decision

- **uv** installs the interpreter from `.python-version` (`3.15`), manages `uv.lock` and the
  virtual environment, and builds the wheel with the `uv_build` backend. Every recipe uses
  `uv run --locked`, so a stale lockfile fails instead of being rewritten.
- **just** is the only command surface. Recipes are `[verb]-[noun]` from an allowed verb list, and
  CI steps are single recipe calls.
- The uv version is pinned once, in the `Dockerfile`'s `FROM ghcr.io/astral-sh/uv:<version>@…`
  line. `just setup` refuses an older uv minor and the CI toolchain action reads the same line.

## Reasons

| Option | Why not chosen |
|---|---|
| Poetry | Slower, needs a second tool to install Python, and was the onboarding pain this rebuild removes. |
| pip and venv | No lockfile with hashes for every platform and no interpreter management. |
| GNU Make | No built-in listing, grouping or argument handling; awkward quoting; just was chosen for every related repository. |
| Python 3.14 | The fallback if 3.15 had failed its spike; 3.15.2 is the latest stable release and every dependency ships wheels for it. |

## Consequences

**Positive:** `just setup && just check` works on a machine with only uv, git and just, and the same
recipes run in CI.

**Negative:** contributors install two small tools. uv releases older than the pinned minor are
refused, which asks people to run `uv self update` more often.

**Neutral:** Dependabot keeps `uv.lock` current; a lock it cannot regenerate is re-locked by hand.

## Work needed

- Bump the uv pin in the `Dockerfile` when Dependabot proposes it; nothing else names the version.

## Related documents

- [Contributing](../CONTRIBUTING.md), [ADR 000](000-service-baseline.md)
