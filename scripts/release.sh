#!/usr/bin/env bash
# Release steps for a pushed vX.Y.Z tag; nothing is rebuilt.
#   release.sh verify  <tag>   the tag equals v<.project-version>, its commit is on main, and :<sha> exists
#   release.sh promote <tag>   point :X.Y.Z at the :<sha> image
#   release.sh publish <tag>   create the GitHub release with a Deployment section and generated notes
# Environment: GITHUB_REPOSITORY, GH_TOKEN (publish), CONTAINER_RUNTIME (default docker).
set -euo pipefail

command="${1:?usage: release.sh verify|promote|publish <tag>}"
tag="${2:?usage: release.sh verify|promote|publish <tag>}"
: "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
runtime="${CONTAINER_RUNTIME:-docker}"
repository="ghcr.io/$(printf '%s' "$GITHUB_REPOSITORY" | tr '[:upper:]' '[:lower:]')"

fail() {
    printf '::error title=Release::%s\n' "$1" >&2
    exit 1
}

if ! [[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    fail "$tag is not a vX.Y.Z tag"
fi
version="${tag#v}"
sha=$(git rev-parse --verify --quiet "$tag^{commit}") || fail "tag $tag does not exist"

case "$command" in
    verify)
        declared=$(git show "$sha:.project-version" 2>/dev/null || true)
        [ "$declared" = "$version" ] || fail "tag $tag does not match .project-version ($declared) at $sha"
        git merge-base --is-ancestor "$sha" origin/main 2>/dev/null || fail "commit $sha is not on main"
        "$runtime" buildx imagetools inspect "$repository:$sha" >/dev/null || fail "image $repository:$sha does not exist"
        echo "verified: $tag is $sha on main, and $repository:$sha exists"
        ;;
    promote)
        "$runtime" buildx imagetools create --tag "$repository:$version" "$repository:$sha"
        echo "promoted: $repository:$version -> $repository:$sha"
        ;;
    publish)
        digest=$("$runtime" buildx imagetools inspect "$repository:$version" --format '{{.Manifest.Digest}}')
        owner="${GITHUB_REPOSITORY%%/*}"
        name="${GITHUB_REPOSITORY#*/}"
        notes=$(mktemp)
        trap 'rm -f "$notes"' EXIT
        {
            echo "## Deployment"
            echo
            echo "- Image: \`$repository@$digest\` (also tagged \`$version\` and \`$sha\`)"
            echo "- API docs: https://$(printf '%s' "$owner" | tr '[:upper:]' '[:lower:]').github.io/$name/"
            echo
        } >"$notes"
        gh release create "$tag" --verify-tag --title "$tag" --generate-notes --notes-file "$notes"
        ;;
    *)
        fail "unknown command $command"
        ;;
esac
