# ADR 005: Build the image once and promote it

| Status | Date | Owner | Deciders | Ticket |
|---|---|---|---|---|
| Accepted | 2026-12-01 | @u-ways | @u-ways | Issue 2 in the template repository |

## Problem Statement

The image that is tested and scanned must be the image that runs. Rebuilding for a release, or
pushing unvetted images from every branch, breaks that link. Admission policies also need non-root,
labelled, small images with few known vulnerabilities.

## Decision

- CI builds the image once per commit, runs the image test suite against it, saves it as a tar and
  hands that tar to the security workflow. `Publish` loads the same tar on `main`, checks its image ID
  against the built and scanned IDs, and pushes `:<sha>` and the moving `:<.project-version>`.
- A `vX.Y.Z` git tag re-points `:X.Y.Z` to the existing `:<sha>` image; nothing is rebuilt.
- The image is a uv multi-stage build: a uv-managed CPython and the locked virtual environment on
  `gcr.io/distroless/cc-debian13`, running as UID 65534 with OCI labels and a `HEALTHCHECK`.
- Every base image is pinned by digest; Dependabot proposes updates.

## Reasons

| Option | Why not chosen |
|---|---|
| Push from every build and scan by reference | Fork pull requests cannot push, and the registry fills with unvetted tags. |
| Rebuild on release | The released bits would not be the tested bits. |
| Debian slim Python base | 82 high findings (none fixable) against the platform limit of 3; distroless has 18 and no shell. |
| Vendor-hardened images with only a moving `latest` tag on the free tier | Pins cannot be reproduced. |
| Gunicorn with workers | One process per container suits Kubernetes scaling and keeps `/metrics` correct. |

## Consequences

**Positive:** what was tested is what runs; releases are instant and cannot drift; the runtime has no
shell, package manager or build tools.

**Negative:** debugging needs `docker run --entrypoint python …`, as there is no shell. The image is
about 290 MB unpacked, mostly the interpreter and native wheels.

**Neutral:** only linux/amd64 is built.

## Work needed

- Make the GHCR package public after the first publish when platforms pull anonymously.

## Related documents

- [Container image](../IMAGE.md), [Releasing](../RELEASING.md), [ADR 000](000-service-baseline.md)
