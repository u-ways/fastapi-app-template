# The only command surface of this repository. Run `just` to list the recipes.
# Recipe names follow [verb]-[noun]; the allowed verbs are listed in docs/CONTRIBUTING.md.
# Recipe parameters reach the shell only as {{quote(param)}} or through positional arguments.

set shell := ["bash", "-euo", "pipefail", "-c"]

app_name := "fastapi-app-template"
version := env("VERSION", "DEV-SNAPSHOT")
image_id := lowercase(env("IMAGE_ID", app_name + ":" + version))
uvr := "uv run --locked"

# The uv floor until the Dockerfile pins uv; `setup` refuses anything older.
uv_floor := "0.13.10"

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
    want="{{uv_floor}}"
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

# Run the service from source with reload on 127.0.0.1:${APP_PORT:-8080} (reads .env).
[group('application')]
run-app:
    {{uvr}} uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port "${APP_PORT:-8080}"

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
