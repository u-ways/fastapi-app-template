# Spec Delta: quality-gates

## Purpose

Defines the one command surface and the checks every change to the template, or to a repository
generated from it, must pass locally and in CI. A green local run then predicts a green pipeline.

## ADDED Requirements

### Requirement: just is the only command surface
The repository SHALL provide a `justfile` as its only task runner. Running `just` with no arguments
SHALL list the recipes with their descriptions. Every public recipe name SHALL be `default`, `setup`,
`check` or match `[verb]-[noun]`: lower-case words joined by hyphens, starting with an allowed verb.

#### Scenario: Listing recipes
- **WHEN** a contributor runs `just` in the repository root
- **THEN** the recipe list is printed and no recipe is executed

#### Scenario: Naming convention enforced
- **WHEN** a recipe named `lint` or `buildImage` is added to the justfile and the contract tests run
- **THEN** the contract tests fail and name the offending recipe

### Requirement: Recipe verbs are allow-listed
The allowed verbs SHALL be listed once in the contract tests and documented in
`docs/CONTRIBUTING.md`. The list starts as `apply`, `bootstrap`, `build`, `check`, `configure`,
`deploy`, `export`, `format`, `install`, `load`, `mint`, `promote`, `publish`, `report`, `render`,
`run`, `save`, `set`, `show`, `test`, `undeploy` and `verify`. A change that needs a new verb SHALL
add it in both places.

#### Scenario: Unknown verb
- **WHEN** a recipe named `lint-code` is added to the justfile and the contract tests run
- **THEN** the contract tests fail, name the recipe and point at the verb list in `docs/CONTRIBUTING.md`

### Requirement: Standard recipe set
The justfile SHALL provide at least these recipes: `setup`, `check`, `install-git-hooks`,
`build-app`, `run-app`, `test-app`, `test-integration-app`, `format-code`, `check-format`,
`check-lint`, `check-types`, `export-openapi`, `check-openapi`, `build-image`,
`run-image-container`, `test-image`, `deploy-app`, `undeploy-app` and `mint-token`. Each recipe that
takes parameters SHALL pass them to the shell only as quoted values.

#### Scenario: Standard recipe removed
- **WHEN** the `run-app` recipe is deleted and the contract tests run
- **THEN** the contract tests fail and name `run-app`

#### Scenario: Building the app
- **WHEN** a contributor runs `just build-app`
- **THEN** `build/dist/` holds exactly one wheel for the project's distribution

#### Scenario: Running from source
- **WHEN** a contributor runs `just run-app`
- **THEN** the local stub OIDC server and dashboard containers are running and `GET http://127.0.0.1:8080/health` answers 200 from the source tree with reload enabled

#### Scenario: Unquoted recipe parameter
- **WHEN** a recipe body interpolates a parameter as `"{{msg}}"` instead of `{{quote(msg)}}` and the contract tests run
- **THEN** the contract tests fail and name the recipe

### Requirement: One-time setup is idempotent
`just setup` SHALL check for uv and git. For each one that is missing it SHALL print an install link
and exit non-zero. A missing container runtime (docker or podman) SHALL produce a warning that names
the recipes that need one, not a failure. Setup SHALL then install the Python version from
`.python-version` through uv, sync the locked dependencies and install the git hooks. A second run
SHALL change nothing.

#### Scenario: Fresh machine without system Python
- **WHEN** a contributor with uv, git and docker but no Python runs `just setup`
- **THEN** a uv-managed interpreter matching `.python-version` and a `.venv` are created and the hooks are installed

#### Scenario: Missing prerequisite
- **WHEN** `uv` is not on `PATH` and a contributor runs `just setup`
- **THEN** the recipe exits non-zero and prints where to install uv

#### Scenario: No container runtime
- **WHEN** neither docker nor podman is on `PATH` and a contributor runs `just setup`
- **THEN** setup completes, and prints a warning that the image, integration and local stack recipes need a container runtime

#### Scenario: Re-run
- **WHEN** `just setup` runs twice in a row
- **THEN** the second run succeeds and leaves `git status` unchanged

### Requirement: Setup refuses an outdated uv or a pre-release interpreter
`just setup` SHALL exit non-zero and print `uv self update` when uv is older than the minor version
that the `Dockerfile` pins, because older uv releases may resolve `.python-version` to a release
candidate. It SHALL also fail when the interpreter it installed is not a final release.

#### Scenario: Outdated uv
- **WHEN** a contributor with uv 0.12.6 runs `just setup` while the `Dockerfile` pins uv 0.13.10
- **THEN** the recipe exits non-zero and prints `uv self update`

### Requirement: Locked dependencies
The repository SHALL commit `uv.lock`. Every recipe that installs or runs Python code SHALL use the
lockfile without updating it. A lockfile that is out of date with `pyproject.toml` SHALL fail the
recipe.

#### Scenario: Stale lockfile
- **WHEN** a dependency is added to `pyproject.toml` without re-locking and `just check` runs
- **THEN** the run fails and reports that the lockfile needs updating

### Requirement: Formatting is checked and can be applied
`just check-format` SHALL fail when any Python file differs from the formatter's output and SHALL
list those files. `just format-code` SHALL rewrite the files into the formatted form and apply the
linter's safe automatic fixes.

#### Scenario: Unformatted file
- **WHEN** a contributor commits a badly formatted Python file and runs `just check-format`
- **THEN** the recipe exits non-zero and names the file
- **AND** after `just format-code` the same check passes

### Requirement: Linting
`just check-lint` SHALL run the configured lint rule set over `src`, `tests` and `scripts` and fail on
any finding. Each suppression SHALL be inline and name its rule code: blanket and unused lint
suppressions SHALL be lint findings, and type-checker ignores without an error code SHALL be type
errors.

#### Scenario: Lint finding
- **WHEN** a module contains an unused import and `just check-lint` runs
- **THEN** the recipe exits non-zero and reports the file, line and rule code

#### Scenario: Blanket suppression
- **WHEN** a line carries a bare `# noqa` and `just check-lint` runs
- **THEN** the recipe exits non-zero and reports the suppression

#### Scenario: Type ignore without a code
- **WHEN** a line carries a bare `# type: ignore` and `just check-types` runs
- **THEN** the recipe exits non-zero and reports the line

### Requirement: Static typing in strict mode
`just check-types` SHALL type-check `src` and `tests` in strict mode and fail on any error.

#### Scenario: Untyped function
- **WHEN** a function in `src/app` lacks a return annotation and `just check-types` runs
- **THEN** the recipe exits non-zero and reports the function

### Requirement: Unit tier with a coverage gate
`just test-app` SHALL run the tests under `tests/unit` without network or container access. Tests that
exercise scripts which call `gh`, `docker` or `podman`, or which call `uv` for anything other than
`uv run --locked` in the already-synced environment, SHALL put recording stubs for those commands on
`PATH`. The tier SHALL measure branch coverage of `src/app` and fail when total coverage is below
85%. It SHALL write JUnit XML and coverage XML and JSON reports under `build/reports/`.

#### Scenario: Coverage below the gate
- **WHEN** coverage drops to 84% and `just test-app` runs
- **THEN** the recipe exits non-zero and prints the total and the missing lines

#### Scenario: Reports written
- **WHEN** `just test-app` completes, passing or failing
- **THEN** `build/reports/junit-unit.xml`, `build/reports/coverage.xml` and `build/reports/coverage.json` exist

### Requirement: Black-box integration tier
`just test-integration-app` SHALL run `tests/integration` against the service started as a separate
process, using a containerised stub OIDC server. The tests SHALL go through HTTP and the process's log
output only. They SHALL cover the health contract, authentication flows, wide-event fields, trace
propagation, OpenAPI serving and graceful shutdown.

#### Scenario: Authentication against a real token issuer
- **WHEN** `just test-integration-app` runs
- **THEN** a token minted by the stub OIDC server is accepted and a request without a token is rejected with 401

#### Scenario: Same suite against the image
- **WHEN** `just test-image` runs with `IMAGE_ID` naming a built image
- **THEN** the same integration tests run against a container of that image, plus the image-only tests, except the tests marked as process-only

### Requirement: Image-mode stubs share the container network
When the integration suite targets the image, every stub the service calls SHALL run as a container
on the service's network, so that no host firewall rule is needed. Tests that cannot work this way,
such as issuer discovery through a host-mapped URL, SHALL be marked as process-only.

#### Scenario: Host firewall enabled
- **WHEN** the host firewall drops traffic from Docker bridge networks to the host and `just test-image` runs
- **THEN** the suite passes, because the service reaches its stubs over the container network

### Requirement: OpenAPI document drift is detected
The repository SHALL commit the generated OpenAPI document at `docs/api/openapi.json`.
`just check-openapi` SHALL fail when the document generated from the code differs from the committed
file, and SHALL tell the contributor to run `just export-openapi`.

#### Scenario: Route changed without exporting
- **WHEN** a contributor adds a query parameter to a route and runs `just check-openapi` without exporting
- **THEN** the recipe exits non-zero and prints a diff and the `just export-openapi` hint

### Requirement: One aggregate gate
`just check` SHALL run `check-format`, `check-lint`, `check-types`, `check-openapi` and `test-app`,
which includes the repository contract tests. It SHALL exit non-zero if any of them fails. It SHALL
need neither network access beyond the package index nor a container runtime.

#### Scenario: One failing step fails the gate
- **WHEN** only the type check fails and `just check` runs
- **THEN** `just check` exits non-zero

### Requirement: Repository contract tests
The unit tier SHALL include tests that assert the repository's workflow conventions:
- third-party `uses:` references are pinned to a 40-character commit SHA, and workflow container
  images are pinned by digest;
- every job that declares steps sets `timeout-minutes` and `permissions`, and every job that calls a
  reusable workflow sets `permissions`;
- every `run:` step in `CI.yml` is a single `just` invocation;
- ruleset required checks match real job names.

#### Scenario: Unpinned action
- **WHEN** a workflow step uses `actions/checkout@v7` and `just check` runs
- **THEN** the contract tests fail and name the workflow file and step

#### Scenario: Required check renamed
- **WHEN** the `Validate` job is renamed but `.github/rulesets/default-branch.json` still requires `Validate`
- **THEN** the contract tests fail

### Requirement: Build and tooling contract tests
The unit tier SHALL include tests that assert the repository's build and tooling conventions:
- recipe parameters reach the shell only through `quote()`;
- compose ports bind to `127.0.0.1`;
- the Python version agrees across `.python-version`, `pyproject.toml` and the `Dockerfile`;
- `pyproject.toml` references no file outside the image build context.

#### Scenario: Python version mismatch
- **WHEN** `.python-version` says `3.14` while the `Dockerfile` runtime base is Python 3.15 and `just check` runs
- **THEN** the contract tests fail and name both files

### Requirement: Onboarding is checked on Ubuntu 22.04 and macOS
In the template repository, an `Onboarding` workflow SHALL run weekly and on manual dispatch. It SHALL
install only uv and just, then run `just setup` and `just check`, in two jobs: one in a clean
`ubuntu:22.04` container without Python, and one on a GitHub-hosted macOS runner, whose system bash
is 3.2. It SHALL NOT be a required check, and the bootstrap SHALL remove it from generated
repositories.

#### Scenario: Machine without Python
- **WHEN** the Ubuntu 22.04 job runs
- **THEN** `python3` is not on `PATH` before setup, and `just setup` and `just check` both succeed

#### Scenario: macOS with the system shell
- **WHEN** the macOS job runs
- **THEN** `just setup` and `just check` succeed with `/bin/bash` 3.2 as the recipe shell

### Requirement: Conventional Commit messages
`just check-commit-message "<message>"` SHALL accept a first line of the form
`<type>[(<scope>)][!]: <summary>`. The type SHALL be one of `feat`, `fix`, `docs`, `style`,
`refactor`, `perf`, `test`, `build`, `ci`, `chore` or `revert`, and the line SHALL be at most 100
characters. Any other first line SHALL be rejected with an example of the expected form.

#### Scenario: Valid message
- **WHEN** the message is `feat(health): add dependency checks`
- **THEN** the recipe exits 0

#### Scenario: Invalid message
- **WHEN** the message is `Added stuff`
- **THEN** the recipe exits non-zero and prints the expected form

### Requirement: Version-controlled git hooks
The repository SHALL keep its git hooks in `.githooks/`. `just install-git-hooks` SHALL enable them
through `core.hooksPath`, unless that setting already points elsewhere, in which case it SHALL warn
and leave it unchanged. The `pre-commit` hook SHALL check formatting and lint only when Python files
are staged. The `commit-msg` hook SHALL run the Conventional Commit check.

#### Scenario: Badly formatted staged file
- **WHEN** a contributor stages an unformatted Python file and commits
- **THEN** the commit is rejected and the hook prints `just format-code` followed by `git add` as the fix

#### Scenario: Nothing relevant staged
- **WHEN** only Markdown files are staged
- **THEN** the pre-commit hook exits 0 without running the formatter

### Requirement: Hooks fail open on infrastructure problems
The hooks SHALL exit 0 when any of these holds:
- `SKIP_GIT_HOOKS` is truthy;
- `CI` is truthy;
- a merge, rebase, cherry-pick or revert is in progress;
- the check tool is missing or exits with an error that is not a finding;
- the check exceeds its timeout.

In the last two cases the hook SHALL print a warning.

#### Scenario: Tool missing
- **WHEN** uv is not installed and a contributor commits a staged Python file
- **THEN** the commit succeeds and the hook prints a warning that the check was skipped

#### Scenario: Explicit skip
- **WHEN** a contributor commits with `SKIP_GIT_HOOKS=1`
- **THEN** no hook check runs
