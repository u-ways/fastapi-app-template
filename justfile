# The only command surface of this repository. Run `just` to list the recipes.
# Recipe names follow [verb]-[noun]; the allowed verbs are listed in docs/CONTRIBUTING.md.
# Recipe parameters reach the shell only as {{quote(param)}} or through positional arguments.

set shell := ["bash", "-euo", "pipefail", "-c"]

app_name := "fastapi-app-template"
version := env("VERSION", "DEV-SNAPSHOT")
# Registry paths must be lower case; the default tag keeps the version as written (DEV-SNAPSHOT).
image_id := if env("IMAGE_ID", "") == "" { lowercase(app_name) + ":" + version } else { lowercase(env("IMAGE_ID")) }
uvr := "uv run --locked"
# docker, or podman when docker is missing; CONTAINER_RUNTIME overrides both.
runtime := env("CONTAINER_RUNTIME", `command -v docker >/dev/null 2>&1 && echo docker || echo podman`)

# Tool images for the platform recipes, pinned by tag and digest (verified 2026-12-01). Bump deliberately
# and re-run `just check-manifests`: occ must match the platform's OpenChoreo release (docs/PLATFORM.md).
kustomize_image := "registry.k8s.io/kustomize/kustomize:v5.8.3@sha256:429eda4a1c76a7de458d0c4ca3ded9b5d764899ff6bdaeccc1d98b1b6ee873e4"
kubeconform_image := "ghcr.io/yannh/kubeconform:v0.8.0@sha256:faffaf43f95aa6425306e1ab8d6fcad72acb9049158f38e574c085ea1ec0f64e"
occ_image := "ghcr.io/openchoreo/openchoreo-cli:v1.3.3@sha256:998b3c763ceeb982b1e4ce0773ea4a37bfb7ce69dc7a7eab022ce07c30aff9a1"
promtool_image := "quay.io/prometheus/prometheus:v3.15.1@sha256:fa3302279710be2f21a8301ec17a8b4f2301fd829bd113839b3b6b02b6f191a2"
# Schemas for kubeconform, pinned to commits: Kubernetes, and the CRD catalogue (Argo Rollouts, Prometheus Operator).
k8s_schema_version := "1.34.12"
k8s_schema_url := "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/e62c03bd5a52fd34ff6ac28d083e2a300e0ae7c1/{{.NormalizedKubernetesVersion}}-standalone{{.StrictSuffix}}/{{.ResourceKind}}{{.KindSuffix}}.json"
crd_schema_url := "https://raw.githubusercontent.com/datreeio/CRDs-catalog/b50f3fbc45169a14b6d2d3f767b32fd96ef4a3fa/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json"
# The pins and the container runtime, as the environment of scripts/platform_integration.
platform_tools := "CONTAINER_RUNTIME=" + quote(runtime) + " KUSTOMIZE_IMAGE=" + quote(kustomize_image) + " KUBECONFORM_IMAGE=" + quote(kubeconform_image) + " OCC_IMAGE=" + quote(occ_image) + " PROMTOOL_IMAGE=" + quote(promtool_image) + " K8S_SCHEMA_VERSION=" + quote(k8s_schema_version) + " K8S_SCHEMA_URL=" + quote(k8s_schema_url) + " CRD_SCHEMA_URL=" + quote(crd_schema_url)

# List the recipes.
default:
    @just --list

# Check prerequisites, install Python and the locked dependencies, and enable the git hooks.
[group('development')]
setup:
    #!/usr/bin/env bash
    set -euo pipefail
    command -v git >/dev/null 2>&1 || { echo "error: git is required: https://git-scm.com/downloads" >&2; exit 1; }
    command -v uv >/dev/null 2>&1 || { echo "error: uv is required: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
    want=$(sed -n 's|^FROM ghcr.io/astral-sh/uv:\([0-9][0-9.]*\)@.*|\1|p' Dockerfile)
    have=$(uv --version | awk '{print $2}')
    IFS=. read -r want_major want_minor _ <<< "$want"
    IFS=. read -r have_major have_minor _ <<< "$have"
    if [ "$have_major" -lt "$want_major" ] || { [ "$have_major" -eq "$want_major" ] && [ "$have_minor" -lt "$want_minor" ]; }; then
        echo "error: uv $have is older than $want_major.$want_minor (pinned $want); run: uv self update" >&2
        exit 1
    fi
    if ! command -v docker >/dev/null 2>&1 && ! command -v podman >/dev/null 2>&1; then
        echo "warning: no docker or podman found; build-image, run-image-container, test-image, test-integration-app, run-app, deploy-app and mint-token need a container runtime" >&2
    fi
    uv python install --quiet
    uv sync --locked --quiet
    if ! uv run --locked python -c 'import sys; sys.exit(sys.version_info.releaselevel != "final")'; then
        echo "error: $(uv run --locked python -V) is a pre-release; run: uv self update, then just setup" >&2
        exit 1
    fi
    just install-git-hooks
    echo "setup complete: $(uv run --locked python -V), uv $have"

# Enable the version-controlled git hooks in .githooks/ (leaves a custom core.hooksPath alone).
[group('development')]
install-git-hooks:
    #!/usr/bin/env bash
    set -euo pipefail
    if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        echo "warning: not a git work tree; hooks not installed" >&2
        exit 0
    fi
    current=$(git config --get core.hooksPath || true)
    if [ -z "$current" ]; then
        git config core.hooksPath .githooks
        echo "git hooks enabled (core.hooksPath=.githooks)"
    elif [ "$current" = ".githooks" ]; then
        echo "git hooks already enabled"
    else
        echo "warning: core.hooksPath is already '$current'; leaving it unchanged" >&2
    fi

# Format the code and apply the linter's safe fixes.
[group('development')]
format-code:
    {{uvr}} ruff format src tests scripts
    {{uvr}} ruff check --fix src tests scripts

# Fail when any Python file is not formatted.
[group('development')]
check-format:
    {{uvr}} ruff format --check src tests scripts

# Lint Python with ruff and shell scripts and hooks with shellcheck.
[group('development')]
check-lint:
    {{uvr}} ruff check src tests scripts
    {{uvr}} shellcheck scripts/*.sh .githooks/*

# Type-check src, tests and scripts with mypy in strict mode.
[group('development')]
check-types:
    {{uvr}} mypy

# Check a Conventional Commit message (first line).
[group('development')]
check-commit-message msg:
    scripts/check-commit-message.sh {{quote(msg)}}

# Run every local gate: format, lint, types, OpenAPI drift and the unit tier with coverage.
[group('development')]
check: check-format check-lint check-types check-openapi test-app

# Build the wheel into build/dist/.
[group('application')]
build-app:
    uv sync --locked --quiet
    rm -rf build/dist
    uv build --wheel --out-dir build/dist

# Start the stub OIDC provider and dashboard, then run the service from source with reload on 127.0.0.1:${APP_PORT:-8080}.
[group('application')]
run-app:
    {{runtime}} compose up --detach --wait oidc dashboard
    OIDC_ISSUER="${OIDC_ISSUER:-http://127.0.0.1:${OIDC_PORT:-8085}/default}" \
    OIDC_AUDIENCE="${OIDC_AUDIENCE:-{{app_name}}}" \
    OTEL_EXPORTER_OTLP_ENDPOINT="${OTEL_EXPORTER_OTLP_ENDPOINT:-http://127.0.0.1:${OTLP_HTTP_PORT:-4318}}" \
    {{uvr}} uvicorn app.main:create_app --factory --reload --no-access-log --host 127.0.0.1 --port "${APP_PORT:-8080}"

# Run the unit tier with branch coverage (gate 85%) and write reports to build/reports/.
[group('application')]
test-app:
    mkdir -p build/reports
    {{uvr}} pytest tests/unit --cov=app --cov-branch --cov-report=term-missing --cov-report=xml:build/reports/coverage.xml --cov-report=json:build/reports/coverage.json --junitxml=build/reports/junit-unit.xml

# Run the integration tier against the service as a host process (needs docker or podman).
[group('application')]
test-integration-app:
    mkdir -p build/reports
    {{uvr}} pytest tests/integration --target=process --junitxml=build/reports/junit-integration.xml

# Write the OpenAPI document generated from the code to docs/api/openapi.json.
[group('application')]
export-openapi:
    {{uvr}} python scripts/openapi.py export

# Fail with a diff when docs/api/openapi.json differs from the code.
[group('application')]
check-openapi:
    {{uvr}} python scripts/openapi.py check

# Build the static API reference (ReDoc) for GitHub Pages into build/site/.
[group('application')]
build-docs:
    {{uvr}} python scripts/openapi.py site build/site

# Build the image IMAGE_ID (default <app>:DEV-SNAPSHOT) with OCI labels from the current commit.
[group('image')]
build-image:
    #!/usr/bin/env bash
    set -euo pipefail
    project() { uv run --no-project --quiet python -c "import sys, tomllib; p = tomllib.load(open('pyproject.toml', 'rb'))['project']; print(p['description'] if sys.argv[1] == 'description' else p.get('urls', {}).get('Repository', ''))" "$1" 2>/dev/null || true; }
    description=$(project description)
    if [ -n "${GITHUB_REPOSITORY:-}" ]; then
        source_url="https://github.com/${GITHUB_REPOSITORY}"
    else
        source_url=$(project repository)
    fi
    sha=$(git rev-parse HEAD 2>/dev/null || echo unknown)
    created=$(TZ=UTC git log -1 --date=format-local:%Y-%m-%dT%H:%M:%SZ --format=%cd 2>/dev/null || echo unknown)
    {{runtime}} build \
        --tag {{quote(image_id)}} \
        --build-arg APP_NAME={{quote(app_name)}} \
        --build-arg APP_DESCRIPTION="${description:-unknown}" \
        --build-arg SOURCE_URL="${source_url:-unknown}" \
        --build-arg BUILD_VERSION={{quote(version)}} \
        --build-arg BUILD_SHA="$sha" \
        --build-arg BUILD_DATE="${created:-unknown}" \
        .
    echo "built {{image_id}} ($sha)"

# Run the image in the foreground on 127.0.0.1:${APP_PORT:-8080}, hardened, removed on exit (reads .env).
[group('image')]
run-image-container:
    #!/usr/bin/env bash
    set -euo pipefail
    env_file=()
    if [ -f .env ]; then env_file=(--env-file .env); fi
    {{runtime}} run --rm --read-only --cap-drop ALL --security-opt no-new-privileges \
        --publish "127.0.0.1:${APP_PORT:-8080}:8080" "${env_file[@]+"${env_file[@]}"}" \
        --env AUTH_ENABLED --env OIDC_ISSUER --env OIDC_AUDIENCE --env OIDC_JWKS_URL --env LOG_LEVEL \
        {{quote(image_id)}}

# Run the integration tier against a container of IMAGE_ID, plus the image-only tests.
[group('image')]
test-image:
    mkdir -p build/reports
    IMAGE_ID={{quote(image_id)}} {{uvr}} pytest tests/integration --target=image --junitxml=build/reports/junit-image.xml

# Save IMAGE_ID to build/images/image.tar.
[group('image')]
save-image:
    mkdir -p build/images
    {{runtime}} save --output build/images/image.tar {{quote(image_id)}}

# Load build/images/image.tar and fail unless its image ID is EXPECTED_IMAGE_ID (and SCANNED_IMAGE_ID when passed).
[group('image')]
load-image:
    #!/usr/bin/env bash
    set -euo pipefail
    expected="${EXPECTED_IMAGE_ID:-$({{runtime}} image inspect --format '{{{{.Id}}' {{quote(image_id)}} 2>/dev/null || true)}"
    if [ -z "$expected" ]; then
        echo "error: set EXPECTED_IMAGE_ID to the image ID the tar must hold" >&2
        exit 1
    fi
    # CI passes SCANNED_IMAGE_ID from the security workflow; empty there means the scanned ID is unknown.
    if [ -n "${SCANNED_IMAGE_ID+passed}" ] && [ -z "$SCANNED_IMAGE_ID" ]; then
        echo "error: SCANNED_IMAGE_ID is empty, so the scanned image cannot be compared; check the security workflow's image-id output" >&2
        exit 1
    fi
    {{runtime}} load --input build/images/image.tar
    loaded=$({{runtime}} image inspect --format '{{{{.Id}}' {{quote(image_id)}})
    for want in "$expected" "${SCANNED_IMAGE_ID:-}"; do
        if [ -n "$want" ] && [ "$want" != "$loaded" ]; then
            echo "error: loaded image $loaded is not the expected $want" >&2
            exit 1
        fi
    done
    echo "loaded {{image_id}} ($loaded)"

# Start the local stack (app image, stub OIDC provider, dashboard), wait until the app is healthy and print the URLs.
[group('deployment')]
deploy-app:
    IMAGE_ID={{quote(image_id)}} {{runtime}} compose up --detach --force-recreate --remove-orphans --wait
    @echo "app:       http://127.0.0.1:${APP_PORT:-8080}/health"
    @echo "docs:      http://127.0.0.1:${APP_PORT:-8080}/docs"
    @echo "dashboard: http://127.0.0.1:${DASHBOARD_PORT:-18888}"
    @echo "tokens:    http://127.0.0.1:${OIDC_PORT:-8085}/default/token (or: just mint-token)"

# Stop and remove the local stack.
[group('deployment')]
undeploy-app:
    {{runtime}} compose down --remove-orphans

# Print an access token from the local stub OIDC provider that the local app accepts.
[group('deployment')]
mint-token:
    #!/usr/bin/env bash
    set -euo pipefail
    response=$(curl --fail --silent --show-error --request POST "http://127.0.0.1:${OIDC_PORT:-8085}/default/token" \
        --data grant_type=client_credentials --data client_id=local-dev --data client_secret=local-dev \
        --data scope={{quote(app_name)}})
    token=$(printf '%s' "$response" | tr -d '\r\n' | sed -nE 's/.*"access_token" *: *"([^"]+)".*/\1/p')
    if [ -z "$token" ]; then
        echo "error: no access_token in the response; is the stack running? (just deploy-app)" >&2
        exit 1
    fi
    printf '%s\n' "$token"

# Print `image-id=<id>` for IMAGE_ID (for $GITHUB_OUTPUT).
[group('image')]
show-image-id:
    @echo "image-id=$({{runtime}} image inspect --format '{{{{.Id}}' {{quote(image_id)}})"

# Print the unit coverage total: `coverage=<pct>`, or a Markdown line with format=markdown; nothing without a report.
[group('delivery')]
show-coverage format="output":
    #!/usr/bin/env bash
    set -euo pipefail
    report=build/reports/coverage.json
    [ -f "$report" ] || exit 0
    total=$(sed -n 's/.*"totals": *{[^}]*"percent_covered": *\([0-9.]*\).*/\1/p' "$report" | head -n 1)
    [ -n "$total" ] || exit 0
    rounded=$(awk -v value="$total" 'BEGIN { printf "%.1f", int(value * 10) / 10 }')
    if [ {{quote(format)}} = markdown ]; then
        echo "### Coverage: ${rounded}% of src/app (branch coverage, unit tier; gate 85%)"
    else
        echo "coverage=${rounded}"
    fi

# Print the CI build information: bootstrap-pending, image-name, image-ref and version (for $GITHUB_OUTPUT).
[group('delivery')]
show-build-info:
    #!/usr/bin/env bash
    set -euo pipefail
    repository="${GITHUB_REPOSITORY:-}"
    if [ -z "$repository" ]; then
        repository=$(sed -n 's|^Repository = "https://github.com/\(.*\)"$|\1|p' pyproject.toml)
    fi
    pending=false
    manifest=.github/template/bootstrap.json
    if [ -f "$manifest" ] && [ -n "${GITHUB_REPOSITORY:-}" ]; then
        template=$(sed -n 's/.*"template_repository": *"\([^"]*\)".*/\1/p' "$manifest")
        [ "$GITHUB_REPOSITORY" = "$template" ] || pending=true
    fi
    name="ghcr.io/$(printf '%s' "$repository" | tr '[:upper:]' '[:lower:]')"
    echo "bootstrap-pending=$pending"
    echo "image-name=$name"
    echo "image-ref=$name:${GITHUB_SHA:-$(git rev-parse HEAD)}"
    echo "version=$(cat .project-version)"

# Print the Pages source as `source=workflow|legacy|none`, with a notice when Pages is not built by Actions.
[group('delivery')]
show-pages-source:
    #!/usr/bin/env bash
    set -euo pipefail
    repository="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
    if output=$(gh api "repos/$repository/pages" --jq .build_type 2>&1); then
        source="$output"
    elif printf '%s' "$output" | grep -q 'HTTP 404'; then
        source=none
    else
        echo "error: reading the Pages settings failed: $output" >&2
        exit 1
    fi
    if [ "$source" != workflow ]; then
        echo "::notice title=Docs::Pages is not built by GitHub Actions (source: $source), so nothing was deployed. Enable it with: just configure-repository" >&2
    fi
    echo "source=$source"

# Push the loaded image as :<sha>, and as :<.project-version> unless that release exists (CI only).
[group('delivery')]
publish-image:
    scripts/publish-image.sh

# Check a release tag against .project-version, main and the published :<sha> image.
[group('delivery')]
verify-release tag:
    scripts/release.sh verify {{quote(tag)}}

# Point the :X.Y.Z image tag at the released commit's :<sha> image.
[group('delivery')]
promote-image tag:
    scripts/release.sh promote {{quote(tag)}}

# Create the GitHub release with a Deployment section and generated notes.
[group('delivery')]
publish-release tag:
    scripts/release.sh publish {{quote(tag)}}

# Create or update the rulesets in .github/rulesets/ by name (repository admin, gh login).
[group('repository')]
apply-rulesets:
    scripts/apply-rulesets.sh

# Apply the repository settings, then the rulesets (repository admin, gh login).
[group('repository')]
configure-repository:
    scripts/configure-repository.sh

# Print the OpenChoreo Workload that workload.yaml converts to (pinned occ, offline): just render-workload [image=<ref>].
[group('platform')]
[positional-arguments]
render-workload *args:
    @{{platform_tools}} {{uvr}} python -m scripts.platform_integration.render workload "$@"

# Render every manifest combination and the Workload into build/manifests/, then kubeconform, promtool and tests/manifests (needs a container runtime and network).
[group('platform')]
check-manifests:
    @{{platform_tools}} {{uvr}} python -m scripts.platform_integration.render check

# Print the Kubernetes manifests for a release: just render-manifests sha=<40-hex sha> [components=monitoring,canary] [repository=<image repository>].
[group('platform')]
[positional-arguments]
render-manifests *args:
    @{{platform_tools}} {{uvr}} python -m scripts.platform_integration.render manifests "$@"

# Set the owning team and the default code owners: just set-owner team=<team> owners="<login> [<login> ...]".
[group('platform')]
[positional-arguments]
set-owner *args:
    {{uvr}} python -m scripts.platform_integration.ownership "$@"

# Write build/reports/coverage-record.json for a commit from the unit coverage, and print `recorded=true` (for $GITHUB_OUTPUT).
[group('platform')]
[positional-arguments]
report-coverage *args:
    @{{uvr}} python -m scripts.platform_integration.coverage_status report "$@"

# Publish the coverage record as the commit status `coverage` (CI only; standard library; needs GH_TOKEN, GITHUB_REPOSITORY, EXPECTED_SHA).
[group('platform')]
publish-coverage:
    python3 -I scripts/platform_integration/coverage_status.py publish

# >>> template-only
# Bootstrap this template in place: just bootstrap-template name=<repo> owner=<owner> description=<text> code-owner=<login>.
[group('template')]
[positional-arguments]
bootstrap-template *args:
    uv run --no-project python scripts/bootstrap.py "$@"
# <<< template-only
