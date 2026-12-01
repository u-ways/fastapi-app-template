# Releasing

- [Versions and tags](#versions-and-tags)
- [What happens on main](#what-happens-on-main)
- [Cutting a release](#cutting-a-release)
- [What Release checks](#what-release-checks)
- [Fixing a mistaken release](#fixing-a-mistaken-release)
- [Rolling back a deployment](#rolling-back-a-deployment)

## Versions and tags

`.project-version` holds the next version, `X.Y.Z` with no trailing newline. Git release tags are
`vX.Y.Z`; image tags never carry the `v`.

## What happens on main

Every push to `main` runs `CI`. After `Validate`, `Build` and `Security` pass, `Publish` pushes the
scanned image as `ghcr.io/<owner>/<repo>:<sha>` and moves `:<.project-version>` to it, so the version
tag always points at the newest build of the unreleased version. Deploy by SHA or digest, never by the
moving version tag. When the release `v<.project-version>` already exists, `Publish` leaves the version
tag alone and asks for a version bump in the job summary.

## Cutting a release

1. Make sure `.project-version` on `main` holds the version to release, and that `CI` on that commit is
   green (so `:<sha>` was published).
2. Tag that commit and push the tag (only repository admins may create `v*` tags):

   ```sh
   git switch main && git pull --ff-only
   git tag --sign "v$(cat .project-version)" -m "v$(cat .project-version)"
   git push origin "v$(cat .project-version)"
   ```

3. The `Release` workflow runs `just verify-release`, `just promote-image` and `just publish-release`.
4. Bump `.project-version` in the next pull request.

## What Release checks

`Release` logs in to GHCR first, so it works with private packages, then `just verify-release <tag>`
fails before any registry or release change unless:

- the tag is `v` followed by `.project-version` at the tagged commit;
- the commit is reachable from `main`;
- `ghcr.io/<owner>/<repo>:<sha>` exists.

`just promote-image <tag>` then points `:X.Y.Z` at that image without rebuilding, and
`just publish-release <tag>` creates the GitHub release. Its body starts with a `## Deployment`
section linking the image by digest and the API docs, followed by GitHub's generated notes grouped by
`.github/release.yml` (⬆️ Dependency Updates, then 🔧 Changed).

## Fixing a mistaken release

Release tags are immutable: the `Managed: Release Tags Immutable` ruleset blocks moving or deleting
`v*` tags for everyone, the owner included. Fix a mistaken release by releasing the next version
(`X.Y.Z+1`) with the correction.

## Rolling back a deployment

Images are never rebuilt or overwritten once released, so rolling back means re-pointing the
deployment at an earlier image by SHA (or digest), for example `ghcr.io/<owner>/<repo>:<previous sha>`.

___

[Back to the README](../README.md) · [ADR 005](adr/005-build-the-image-once-and-promote-it.md)
