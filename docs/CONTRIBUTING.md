# Contributing

- [Prerequisites](#prerequisites)
- [First run](#first-run)
- [Commits and reviews](#commits-and-reviews)
- [Recipes](#recipes)
- [Git hooks](#git-hooks)
- [Testing strategy](#testing-strategy)
- [Editor setup](#editor-setup)

## Prerequisites

| Tool | Why | Install |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) 0.13 or later | installs Python, the locked dependencies and builds the wheel | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| [just](https://just.systems/) | the only command surface | `uv tool install rust-just`, or your package manager |
| git | version control and hooks | your package manager |
| docker or podman | image, integration tier and local stack only | [Docker Engine](https://docs.docker.com/engine/install/) |
| jq | `apply-rulesets`, `configure-repository` and their unit tests (skipped without it) | your package manager; macOS ships it |
| curl | `mint-token` | your package manager |

You do not need a system Python: `just setup` installs the version in `.python-version` through uv.

> [!NOTE]
> `just setup` refuses a uv older than the minor version the `Dockerfile` pins, because older uv
> releases can resolve `.python-version` to a release candidate. Run `uv self update` when it asks.

## First run

```sh
just setup   # check uv and git, install Python and the locked dependencies, enable the git hooks
just check   # format, lint, types, OpenAPI drift and the unit tier with coverage
```

## Commits and reviews

- Commit messages and pull request titles follow [Conventional Commits](https://www.conventionalcommits.org/):
  `<type>[(<scope>)][!]: <summary>`, at most 100 characters. The types are `feat`, `fix`, `docs`,
  `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore` and `revert`. `just check-commit-message`
  runs the same rule as the `commit-msg` hook and the `PR Title` check.
- Pull requests are squash-merged, so the title becomes the commit subject. Fill in the template's
  What 💡, Why 🤔, How 📖 and Test 🧪 sections.
- Review comments follow [Conventional Comments](https://conventionalcomments.org/), for example
  `suggestion (non-blocking): …` or `issue: …`.
- Commits to `main` must be signed.

## Recipes

Recipe names follow `[verb]-[noun]`; only `default`, `setup` and `check` are bare verbs. The first word
must be one of the allowed verbs.

Allowed verbs: `apply`, `bootstrap`, `build`, `check`, `configure`, `deploy`, `export`, `format`, `install`, `load`, `mint`, `promote`, `publish`, `report`, `render`, `run`, `save`, `set`, `show`, `test`, `undeploy`, `verify`.

A change that needs a new verb adds it here and to `ALLOWED_VERBS` in
`tests/unit/test_repository_contract.py`. Every recipe has a row below; the contract tests fail when
the table and the justfile disagree. Parameters reach the shell only as `{{quote(param)}}`.

| Recipe | Group | What it does |
|---|---|---|
| `default` | | lists the recipes |
| `setup` | development | checks uv and git, installs Python and the locked dependencies, enables the hooks |
| `install-git-hooks` | development | points `core.hooksPath` at `.githooks/` unless it is already set elsewhere |
| `format-code` | development | formats the code and applies the linter's safe fixes |
| `check-format` | development | fails when a Python file is not formatted |
| `check-lint` | development | runs ruff and shellcheck |
| `check-types` | development | runs mypy in strict mode |
| `check-commit-message msg` | development | checks a Conventional Commit first line |
| `check` | development | runs every local gate: format, lint, types, OpenAPI drift and the unit tier |
| `build-app` | application | builds the wheel into `build/dist/` |
| `run-app` | application | starts the stub OIDC provider and dashboard, then runs the service from source with reload on `127.0.0.1:8080` |
| `test-app` | application | runs the unit tier with coverage and writes `build/reports/` |
| `test-integration-app` | application | runs the integration tier against the service as a host process |
| `export-openapi` | application | writes `docs/api/openapi.json` from the code |
| `check-openapi` | application | fails with a diff when `docs/api/openapi.json` is out of date |
| `build-docs` | application | builds the static API reference into `build/site/` |
| `build-image` | image | builds `IMAGE_ID` (default `<app>:DEV-SNAPSHOT`) with OCI labels from the commit |
| `run-image-container` | image | runs the image hardened in the foreground on `127.0.0.1:8080` |
| `test-image` | image | runs the integration tier and the image tests against a container of `IMAGE_ID` |
| `save-image` | image | saves the image to `build/images/image.tar` |
| `load-image` | image | loads `build/images/image.tar` and checks its image ID |
| `show-image-id` | image | prints `image-id=<id>` for `IMAGE_ID` |
| `deploy-app` | deployment | starts the local stack and waits until the app is healthy |
| `undeploy-app` | deployment | stops and removes the local stack |
| `mint-token` | deployment | prints a token from the local stub OIDC provider |
| `show-coverage format="output"` | delivery | prints the unit coverage total for CI outputs or, with `format=markdown`, the job summary |
| `show-build-info` | delivery | prints the image reference, the version and whether the bootstrap is pending |
| `show-pages-source` | delivery | prints whether Pages is built by GitHub Actions |
| `publish-image` | delivery | pushes `:<sha>` and the moving `:<.project-version>` (CI only) |
| `verify-release tag` | delivery | checks a release tag against `.project-version`, `main` and the published image |
| `promote-image tag` | delivery | points `:X.Y.Z` at the released commit's image |
| `publish-release tag` | delivery | creates the GitHub release |
| `apply-rulesets` | repository | creates or updates the `Managed:` rulesets from `.github/rulesets/` |
| `configure-repository` | repository | applies the repository settings, then the rulesets |
| `check-manifests` | platform | renders the base, `+monitoring`, `+monitoring,canary` and a `namePrefix` overlay plus the Workload into `build/manifests/`, then runs kubeconform, `promtool` on the canary queries and `tests/manifests` (needs a container runtime and network) |
| `publish-coverage` | platform | publishes the coverage record as the commit status `coverage` on the commit CI tested (CI only, needs `GH_TOKEN`, `GITHUB_REPOSITORY` and `EXPECTED_SHA`) |
| `render-manifests *args` | platform | prints the Kubernetes manifests for a release: the base plus `components=`, the image `<repository>:<sha>` and the `commit-sha` annotation (`sha=` required, `repository=`) |
| `render-workload *args` | platform | prints the OpenChoreo Workload that `workload.yaml` converts to, with the pinned `occ` and offline (`image=`, default the `HEAD` image) |
| `report-coverage *args` | platform | writes `build/reports/coverage-record.json` for a commit (`sha=`, default `HEAD`) and prints `recorded=true` |
| `set-owner *args` | platform | sets the owning team in `catalog-info.yaml` and the owners of the `*` rule in `.github/CODEOWNERS` (`team=`, `owners=`) |

<!-- >>> template-only -->
Template-only recipes, removed by the bootstrap:

| Recipe | Group | What it does |
|---|---|---|
| `bootstrap-template *args` | template | bootstraps the working tree in place (`name=`, `owner=`, `description=`, `code-owner=`, `dry-run=true`) |

<!-- <<< template-only -->

## Git hooks

`just setup` enables `.githooks/` through `core.hooksPath`:

- `pre-commit` checks formatting and lint when Python files are staged. When it rejects a commit,
  run `just format-code`, then `git add` the files again.
- `commit-msg` checks the first line with `scripts/check-commit-message.sh`. It skips `Merge `,
  `Revert "`, `fixup! ` and `squash! ` messages.

Both hooks exit 0 when `SKIP_GIT_HOOKS` or `CI` is set, during a merge, rebase, cherry-pick or
revert, when uv is missing, and when ruff cannot run or exceeds `HOOK_TIMEOUT_SECONDS` (default 60).
They warn in the last two cases.

> [!TIP]
> `SKIP_GIT_HOOKS=1 git commit …` skips both hooks once. CI runs the same checks anyway.

## Testing strategy

| Tier | Command | What it proves |
|---|---|---|
| Unit | `just test-app` | in-process behaviour through `TestClient`, with respx stubs and in-memory telemetry exporters; repository contract tests; branch coverage gate of 85% |
| Integration | `just test-integration-app` | black-box HTTP and log tests against `python -m app` with a containerised stub OIDC provider and a stub OTLP receiver: health, authentication, wide events, trace propagation, OTLP export, OpenAPI serving, listening address and graceful shutdown |
| Image | `just build-image test-image` | the integration tier against a hardened container of the image (read-only, no capabilities), plus image-only tests: user 65534, labels, no build tools or `.env`, health check, and exit 0 on `docker stop` as PID 1 and under `--init` |
| Manifests | `just check-manifests` | the kustomize renders of the base and its components and the OpenChoreo Workload, with pinned tools in hardened containers: kubeconform (strict, pinned schemas), `promtool test rules` on the canary analysis queries and `tests/manifests` on the renders; needs a container runtime and network access |

CI runs all four: `Validate` runs `just check`, records the unit coverage for the `Coverage` job (which
publishes it as the commit status `coverage`) and runs `just check-manifests`, and `Build` runs the
integration tier, then builds the image and runs the image tier against it.

Tests are named `test_should_<behaviour>`, use given/when/then comments where the steps are not
obvious, and give every assert a message.

## Editor setup

**VS Code.** The repository ships `.vscode/` settings: open the folder, install the recommended
extensions and select the `.venv` interpreter that `just setup` created.

**PyCharm.** No project files are committed. Open the folder, then:

1. *Settings → Project → Python Interpreter → Add Interpreter → Add Local Interpreter → Select
   existing*, and pick `.venv/bin/python` (PyCharm also offers it when it detects `uv.lock`).
2. Mark `src` as *Sources Root* and `tests` as *Test Sources Root*, and set the default test runner to
   pytest.

___

[Back to the README](../README.md)
