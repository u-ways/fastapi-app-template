# ADR 006: Bootstrap generated repositories with a first-run workflow

| Status | Date | Owner | Deciders | Ticket |
|---|---|---|---|---|
| Accepted | 2026-12-01 | @u-ways | @u-ways | Issue 2 in the template repository |

## Problem Statement

A repository created with GitHub's "Use this template" button is a byte-for-byte copy: it carries the
template's name, owner, description, version and template-only files. It must become a correctly
named project that is green on its first push, with no manual edits and no tool on the user's machine.

## Decision

- The template stays a real, working project with its own identity; there are no placeholder tokens.
- `.github/template/bootstrap.json` lists what to replace, render, delete and reset, and which
  leftovers are allowed. `scripts/bootstrap.py` (standard library only) applies it in a fixed order,
  re-exports the OpenAPI document, checks the lockfile and fails on any unexpected leftover.
- The `Bootstrap` workflow runs it on the first push of a generated repository (never in the template or
  a fork) and commits through the GraphQL `createCommitOnBranch` mutation, so the commit is verified
  and fails if `main` moved. It only deletes workflow files, which the job token may do, and then
  dispatches `CI`. CI publishes nothing until the bootstrap commit exists.
- `just bootstrap-template` runs the same script on a local clone.
- The `Template Bootstrap` check bootstraps a copy on every pull request and runs `just check` and
  `just build-image test-image` on it; a `Managed: Template Checks` ruleset requires it.

## Reasons

| Option | Why not chosen |
|---|---|
| Placeholder tokens rendered by an external tool | Placeholders break the template's own build, and the tool would live outside the template. |
| copier or cookiecutter | Need a tool on the user's machine and do not work with "Use this template". |
| A test-only flag that skips the post-steps | Test-only code paths in production code; stubbing `uv` on `PATH` tests the real path. |

## Consequences

**Positive:** a generated repository is named, documented and green without manual edits, and the
template proves that on every change.

**Negative:** every file that names the template must be in the manifest, or the leftover scan fails
the pull request that added it.

**Neutral:** the platform CLI creates repositories through the same workflow.

## Work needed

- Add new files that name the template to `replace_in`, or keep them free of the name.

## Related documents

- [Template and customisation](../TEMPLATE.md), [ADR 000](000-service-baseline.md)
