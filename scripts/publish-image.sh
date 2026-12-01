#!/usr/bin/env bash
# Push the loaded image as :<sha>, then point :<version> at it unless release v<version> exists.
# Prints `digest=<sha256:...>` on stdout (for $GITHUB_OUTPUT); notices go to stderr and the step summary.
#
# Environment: IMAGE_ID (ghcr.io/<owner>/<repo>:<sha>), VERSION (.project-version), GITHUB_REPOSITORY,
# GH_TOKEN (the job token), VISIBILITY (public, private or internal), CONTAINER_RUNTIME (default docker).
# Release tags are looked up through the API, so no fetched tags are needed and private repositories work.
set -euo pipefail

: "${IMAGE_ID:?IMAGE_ID is required}" "${VERSION:?VERSION is required}" "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
runtime="${CONTAINER_RUNTIME:-docker}"
repository="${IMAGE_ID%:*}"

notice() {
    printf '::notice title=Publish::%s\n' "$1" >&2
    if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
        printf '%s\n\n' "$1" >>"$GITHUB_STEP_SUMMARY"
    fi
}

# Called as an `if` condition, where set -e does not apply, so every failure exits explicitly.
release_exists() {
    local count
    count=$(gh api "repos/$GITHUB_REPOSITORY/git/matching-refs/tags/v$VERSION" \
        --jq "[.[] | select(.ref == \"refs/tags/v$VERSION\")] | length") || {
        echo "error: looking up the release tag v$VERSION failed" >&2
        exit 1
    }
    if ! [[ $count =~ ^[0-9]+$ ]]; then
        echo "error: looking up the release tag v$VERSION returned '$count', not a count" >&2
        exit 1
    fi
    [ "$count" -gt 0 ]
}

"$runtime" push "$IMAGE_ID" >&2
digest=$("$runtime" buildx imagetools inspect "$IMAGE_ID" --format '{{.Manifest.Digest}}')
printf 'digest=%s\n' "$digest"

if release_exists; then
    notice "Release v$VERSION already exists, so :$VERSION was left on the released image. Bump .project-version for the next release."
else
    "$runtime" buildx imagetools create --tag "$repository:$VERSION" "$repository@$digest" >&2
    if release_exists; then
        released=$(gh api "repos/$GITHUB_REPOSITORY/commits/v$VERSION" --jq .sha)
        "$runtime" buildx imagetools create --tag "$repository:$VERSION" "$repository:$released" >&2
        notice "Release v$VERSION appeared while publishing; :$VERSION points at the released commit $released again."
    fi
fi

if [ "${VISIBILITY:-public}" != "public" ]; then
    notice "Provenance attestation skipped: GitHub offers artifact attestations for ${VISIBILITY} repositories only on enterprise plans."
fi
