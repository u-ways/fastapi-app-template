"""Contract tests for the repository's conventions: recipes, versions and project metadata."""

import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.main import create_app
from app.settings import Settings
from tests.support.repository import ROOT, is_template, parse_justfile, pyproject, read_text, recipes
from tests.support.scripts import load_script

# The allowed recipe verbs. docs/CONTRIBUTING.md documents the same list; a new verb goes in both.
ALLOWED_VERBS = (
    "apply",
    "bootstrap",
    "build",
    "check",
    "configure",
    "deploy",
    "export",
    "format",
    "install",
    "load",
    "mint",
    "promote",
    "publish",
    "report",
    "render",
    "run",
    "save",
    "set",
    "show",
    "test",
    "undeploy",
    "verify",
)
BARE_NAMES = ("default", "setup", "check")
_NAME = re.compile(r"^[a-z]+(?:-[a-z0-9]+)+$")
_INTERPOLATION = re.compile(r"\{\{(.*?)\}\}")
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")


def naming_problems(text: str) -> list[str]:
    """Return one message per recipe whose name breaks the [verb]-[noun] rule."""
    problems = []
    for recipe in parse_justfile(text):
        if recipe.name in BARE_NAMES:
            continue
        if not _NAME.match(recipe.name):
            problems.append(f"recipe '{recipe.name}' does not follow [verb]-[noun]")
        elif recipe.name.split("-")[0] not in ALLOWED_VERBS:
            problems.append(
                f"recipe '{recipe.name}' starts with a verb that is not on the allowed list "
                "(see the verb list in docs/CONTRIBUTING.md)"
            )
    return problems


def quoting_problems(text: str) -> list[str]:
    """Return one message per recipe that interpolates a parameter without quote()."""
    problems = []
    for recipe in parse_justfile(text):
        for line in recipe.body:
            for expression in _INTERPOLATION.findall(line):
                expression = expression.strip()
                used = set(_IDENTIFIER.findall(expression)) & set(recipe.params)
                for param in sorted(used):
                    if expression != f"quote({param})":
                        problems.append(
                            f"recipe '{recipe.name}' interpolates '{param}' without quote(): {{{{{expression}}}}}"
                        )
    return problems


def test_should_name_every_recipe_verb_noun() -> None:
    # given the justfile / when names are checked / then none breaks the rule
    assert naming_problems(read_text("justfile")) == [], "recipe names must follow [verb]-[noun]"


@pytest.mark.parametrize("bad", ["lint", "lint-code", "buildImage"])
def test_should_name_the_offending_recipe(bad: str) -> None:
    # given a justfile with a badly named recipe
    text = read_text("justfile") + f"\n{bad}:\n    echo nope\n"
    # when the naming rule runs / then it names the recipe
    assert any(f"'{bad}'" in p for p in naming_problems(text)), f"{bad} should be reported"


def test_should_point_unknown_verbs_at_the_verb_list() -> None:
    text = read_text("justfile") + "\nlint-code:\n    echo nope\n"
    assert any("docs/CONTRIBUTING.md" in p for p in naming_problems(text)), "the message should name the verb list"


def test_should_quote_every_recipe_parameter() -> None:
    assert quoting_problems(read_text("justfile")) == [], "parameters must be interpolated as {{quote(param)}}"


def test_should_report_an_unquoted_parameter() -> None:
    text = read_text("justfile") + '\nshow-message msg:\n    echo "{{msg}}"\n'
    assert any("'show-message'" in p for p in quoting_problems(text)), "unquoted parameter should be reported"


def test_should_list_recipes_by_default() -> None:
    names = [r.name for r in recipes()]
    assert names[0] == "default", "the first recipe should be default"
    assert recipes()[0].body == ["@just --list"], "default should only list recipes"


def test_should_keep_distribution_equal_to_project_name() -> None:
    init = read_text("src/app/__init__.py")
    match = re.search(r'^DISTRIBUTION = "([^"]+)"$', init, re.MULTILINE)
    assert match is not None, "src/app/__init__.py must define DISTRIBUTION"
    assert match.group(1) == pyproject()["project"]["name"], "DISTRIBUTION must equal [project].name"


def test_should_agree_on_the_python_version() -> None:
    minor = read_text(".python-version").strip()
    assert re.fullmatch(r"3\.\d+", minor), ".python-version holds a minor version"
    major, number = minor.split(".")
    expected = f">={minor},<{major}.{int(number) + 1}"
    assert pyproject()["project"]["requires-python"] == expected, (
        f"pyproject.toml requires-python should be {expected} to match .python-version"
    )


def build_context_problems(project: dict[str, object]) -> list[str]:
    """Return fields of [project] that would reference files outside the image build context."""
    return [
        f"pyproject.toml [project].{key} points outside the build context"
        for key in ("readme", "license-files")
        if key in project
    ]


def test_should_keep_pyproject_inside_the_build_context() -> None:
    project = pyproject()["project"]
    assert build_context_problems(project) == [], "pyproject.toml must not reference files outside the context"
    assert "authors" not in project, "pyproject.toml must not name authors"
    assert project["license"] == "MIT", "the licence is the SPDX expression MIT"
    assert project["urls"]["Repository"].startswith("https://github.com/"), "Repository URL is required"
    assert project["version"] == "0.0.0", "the version lives in .project-version"


def test_should_name_readme_as_outside_the_context() -> None:
    project = tomllib.loads(read_text("pyproject.toml") + "")["project"]
    project["readme"] = "README.md"
    assert build_context_problems(project) == ["pyproject.toml [project].readme points outside the build context"]


def test_should_keep_project_version_without_trailing_newline() -> None:
    version = (ROOT / ".project-version").read_bytes()
    assert re.fullmatch(rb"\d+\.\d+\.\d+", version), ".project-version holds X.Y.Z with no trailing newline"


def test_should_know_whether_this_is_the_template() -> None:
    assert isinstance(is_template(), bool), "is_template() answers"


_TABLE_RECIPE = re.compile(r"^\| `(?P<name>[a-z][a-z0-9-]*)(?: [^`]*)?` \|", re.MULTILINE)
_ADR_SECTIONS = (
    "## Problem Statement",
    "## Decision",
    "## Reasons",
    "## Consequences",
    "## Work needed",
    "## Related documents",
)


def recipe_table_problems(contributing: str, justfile: str) -> list[str]:
    """Compare the recipe table in CONTRIBUTING with the justfile, both ways."""
    section = contributing.split("## Recipes", 1)[1].split("\n## ", 1)[0]
    documented = set(_TABLE_RECIPE.findall(section))
    actual = {r.name for r in parse_justfile(justfile)}
    problems = [
        f"recipe '{name}' is missing from the docs/CONTRIBUTING.md recipe table" for name in sorted(actual - documented)
    ]
    problems += [
        f"docs/CONTRIBUTING.md documents '{name}', which the justfile lacks" for name in sorted(documented - actual)
    ]
    return problems


def documented_verbs(contributing: str) -> tuple[str, ...]:
    line = next(line for line in contributing.splitlines() if line.startswith("Allowed verbs:"))
    return tuple(re.findall(r"`([a-z]+)`", line))


def test_should_document_every_recipe_in_contributing() -> None:
    problems = recipe_table_problems(read_text("docs/CONTRIBUTING.md"), read_text("justfile"))
    assert problems == [], "the CONTRIBUTING recipe table and the justfile must agree"


def test_should_fail_when_a_recipe_is_undocumented() -> None:
    justfile = read_text("justfile") + "\nshow-something:\n    echo hi\n"
    problems = recipe_table_problems(read_text("docs/CONTRIBUTING.md"), justfile)
    assert any("'show-something'" in p for p in problems), "an undocumented recipe should be reported"


def test_should_document_the_same_verb_list() -> None:
    assert documented_verbs(read_text("docs/CONTRIBUTING.md")) == ALLOWED_VERBS, (
        "the verb list in docs/CONTRIBUTING.md must equal ALLOWED_VERBS"
    )


def adr_files() -> list[str]:
    return sorted(p.name for p in (ROOT / "docs" / "adr").glob("[0-9][0-9][0-9]-*.md"))


@pytest.mark.parametrize("name", adr_files())
def test_should_keep_each_adr_short_complete_and_indexed(name: str) -> None:
    text = read_text(f"docs/adr/{name}")
    assert len(text.splitlines()) < 100, f"{name} must be under 100 lines"
    assert re.match(rf"# ADR {name[:3]}: \S", text), f"{name} must start with '# ADR {name[:3]}: <decision>'"
    assert "| Status | Date | Owner | Deciders | Ticket |" in text, f"{name} needs the header table"
    positions = [text.find(section) for section in _ADR_SECTIONS]
    assert all(p >= 0 for p in positions), f"{name} lacks a required section"
    assert positions == sorted(positions), f"{name} has its sections out of order"
    for part in ("**Positive:**", "**Negative:**", "**Neutral:**"):
        assert part in text, f"{name} Consequences needs {part}"
    assert f"]({name})" in read_text("docs/adr/README.md"), f"{name} must be listed in docs/adr/README.md"


def configuration_problems(document: str) -> list[str]:
    """Return one message per Settings field missing from docs/CONFIGURATION.md or without its default."""
    rows = {}
    for line in document.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0].startswith("`"):
            for name in re.findall(r"`([A-Z][A-Z0-9_]+)`", cells[0]):
                rows[name] = cells[1]
    problems = []
    for field, info in Settings.model_fields.items():
        name = field.upper()
        if name not in rows:
            problems.append(f"{name} is not documented in docs/CONFIGURATION.md")
            continue
        default = info.get_default(call_default_factory=True) if info.default_factory is None else None
        cell = rows[name]
        if isinstance(default, bool | int) or (isinstance(default, str) and default):
            if str(default).lower() not in cell.lower():
                problems.append(f"{name} documents '{cell}' but defaults to {default!r}")
        elif not cell:
            problems.append(f"{name} has no default or 'required' note")
    return problems


def test_should_document_every_setting() -> None:
    assert configuration_problems(read_text("docs/CONFIGURATION.md")) == [], "every setting is documented"


def test_should_fail_when_a_setting_row_is_removed() -> None:
    document = "\n".join(line for line in read_text("docs/CONFIGURATION.md").splitlines() if "`PORT`" not in line)
    assert "PORT is not documented in docs/CONFIGURATION.md" in configuration_problems(document)


def test_should_parse_the_vscode_files_and_match_run_app() -> None:
    for name in ("settings.json", "extensions.json", "launch.json"):
        json.loads(read_text(f".vscode/{name}"))
    (launch,) = json.loads(read_text(".vscode/launch.json"))["configurations"]
    run_app = next(r for r in recipes() if r.name == "run-app")
    command = " ".join(line for line in run_app.body if "uvicorn" in line)
    assert launch["module"] == "uvicorn", "the launch configuration runs uvicorn"
    for argument in launch["args"]:
        if argument not in ("8080",):
            assert argument in command, f"run-app should pass {argument} like the launch configuration"
    assert "--port" in launch["args"], "the port is explicit"


def test_should_only_request_real_paths_in_requests_http() -> None:

    schema = create_app(Settings(auth_enabled=False)).openapi()
    templates = [re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$") for path in schema["paths"]]
    requested = re.findall(
        r"^(?:GET|HEAD|POST|PUT|PATCH|DELETE) \{\{baseUrl\}\}(\S+)$", read_text("requests.http"), re.M
    )
    assert requested, "requests.http holds requests"
    for path in requested:
        assert any(t.match(path) for t in templates), f"requests.http requests {path}, which no route serves"


DOCUMENTED_METRICS = {"http_requests_total", "http_request_duration_seconds", "app_build_info"}
DOCUMENTED_LABELS = {"method", "route", "status", "version", "revision", "le"}
_PROMQL_FUNCTIONS = {"sum", "rate", "by", "without", "histogram_quantile", "increase", "avg", "max", "min"}


def alert_rule_problems(document: str) -> list[str]:
    """Check the example alert rule uses only the documented metric names and labels."""
    block = document.split("## Example alert rule", 1)[1].split("```yaml", 1)[1].split("```", 1)[0]
    rule = yaml.safe_load(block)["groups"][0]["rules"][0]
    expr = rule["expr"]
    metrics = set(re.findall(r"\b([a-z_][a-z0-9_]*)\s*[\{\[]", expr)) - _PROMQL_FUNCTIONS
    labels = set(re.findall(r"([a-z_][a-z0-9_]*)\s*(?:=~|!~|!=|=)", expr))
    for grouping in re.findall(r"\b(?:by|without)\s*\(([^)]*)\)", expr):
        labels |= {label.strip() for label in grouping.split(",") if label.strip()}
    known = DOCUMENTED_METRICS | {f"http_request_duration_seconds_{s}" for s in ("bucket", "sum", "count")}
    problems = [f"the alert rule uses undocumented metric {m}" for m in sorted(metrics - known)]
    problems += [f"the alert rule uses undocumented label {label}" for label in sorted(labels - DOCUMENTED_LABELS)]
    return problems


def test_should_alert_only_on_documented_metrics() -> None:
    assert alert_rule_problems(read_text("docs/OBSERVABILITY.md")) == [], "the example rule follows the contract"


def test_should_report_an_undocumented_metric_in_the_alert_rule() -> None:
    document = read_text("docs/OBSERVABILITY.md").replace("rate(http_requests_total[5m])", "rate(requests_count[5m])")
    assert "the alert rule uses undocumented metric requests_count" in alert_rule_problems(document)


_FROM = re.compile(r"^FROM\s+(?P<image>\S+?)(?:\s+AS\s+\S+)?$", re.MULTILINE | re.IGNORECASE)
_PINNED_IMAGE = re.compile(r"^[^@\s]+:[^@\s]+@sha256:[0-9a-f]{64}$")


def dockerfile_problems(dockerfile: str, python_version: str) -> list[str]:
    """Every FROM is pinned by tag and digest, and the image's Python minor equals .python-version."""
    problems = [
        f"Dockerfile: FROM {m.group('image')} is not pinned by tag and sha256 digest"
        for m in _FROM.finditer(dockerfile)
        if not _PINNED_IMAGE.match(m.group("image"))
    ]
    match = re.search(r"^ARG PYTHON_VERSION=(\S+)$", dockerfile, re.MULTILINE)
    if match is None or match.group(1) != python_version:
        found = match.group(1) if match else "nothing"
        problems.append(f"Dockerfile installs Python {found} but .python-version says {python_version}")
    return problems


def test_should_pin_every_base_image_and_match_the_python_version() -> None:
    problems = dockerfile_problems(read_text("Dockerfile"), read_text(".python-version").strip())
    assert problems == [], "every FROM is pinned and the Python minor matches"


def test_should_reject_an_unpinned_from_line() -> None:
    dockerfile = read_text("Dockerfile").replace("FROM debian:trixie-slim@sha256:", "FROM debian:trixie-slim#", 1)
    dockerfile += "\nFROM python:3.15-slim AS extra\n"
    problems = dockerfile_problems(dockerfile, read_text(".python-version").strip())
    assert "Dockerfile: FROM python:3.15-slim is not pinned by tag and sha256 digest" in problems


def test_should_name_both_files_on_a_python_mismatch() -> None:
    problems = dockerfile_problems(read_text("Dockerfile"), "3.14")
    assert any("Dockerfile" in p and ".python-version" in p for p in problems), "both files are named"


def test_should_read_the_uv_pin_from_the_dockerfile() -> None:
    match = re.search(r"^FROM ghcr\.io/astral-sh/uv:(\d+\.\d+\.\d+)@sha256:", read_text("Dockerfile"), re.MULTILINE)
    assert match is not None, "the Dockerfile pins uv; setup and setup-env read the version from it"


def test_should_keep_the_build_context_an_allow_list() -> None:
    lines = [line for line in read_text(".dockerignore").splitlines() if line and not line.startswith("#")]
    assert lines[0] == "*", ".dockerignore starts by excluding everything"
    allowed = {line[1:].rstrip("/") for line in lines if line.startswith("!")}
    assert allowed == {"pyproject.toml", "uv.lock", "src"}, "only the metadata, lockfile and source are sent"


STANDARD_RECIPES = (
    "setup",
    "check",
    "install-git-hooks",
    "build-app",
    "run-app",
    "test-app",
    "test-integration-app",
    "format-code",
    "check-format",
    "check-lint",
    "check-types",
    "export-openapi",
    "check-openapi",
    "build-image",
    "run-image-container",
    "test-image",
    "deploy-app",
    "undeploy-app",
    "mint-token",
)


def missing_recipes(justfile: str) -> list[str]:
    names = {r.name for r in parse_justfile(justfile)}
    return [f"standard recipe '{name}' is missing" for name in STANDARD_RECIPES if name not in names]


def test_should_provide_the_standard_recipe_set() -> None:
    assert missing_recipes(read_text("justfile")) == [], "every standard recipe exists"


def test_should_name_a_removed_standard_recipe() -> None:
    justfile = read_text("justfile").replace("\nrun-app:", "\nrun-something-else:")
    assert "standard recipe 'run-app' is missing" in missing_recipes(justfile)


def test_should_publish_compose_ports_on_loopback_only() -> None:
    compose = yaml.safe_load(read_text("compose.yaml"))
    for name, service in compose["services"].items():
        for port in service.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"compose service {name} publishes {port} beyond loopback"
        image = str(service["image"])
        if not image.startswith("${IMAGE_ID"):
            assert _PINNED_IMAGE.match(image), f"compose service {name} must pin its image by digest"


# --- Workflows, actions, rulesets and community files -------------------------------------------------

WORKFLOWS = ROOT / ".github" / "workflows"
_SHA_PIN = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
# An unreleased dependency may pin a main commit, but only with a link to the issue that tracks re-pinning.
_MAIN_WITH_ISSUE = re.compile(r"^main\b.*(?:/issues/\d+|#\d+)")
# One just call: bare words, or a double-quoted `"key=$NAME"` that passes a step's env value as data.
_JUST_STEP = re.compile(
    r'^just [a-z][a-z0-9-]*(?: (?:[A-Za-z0-9_.=-]+|"[a-z][a-z0-9-]*=\$[A-Z][A-Z0-9_]*"))*'
    r'(?: >> "\$GITHUB_(?:OUTPUT|STEP_SUMMARY)")?$'
)
CONCURRENCY_GROUP = (
    "${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}-"
    "${{ github.event_name == 'pull_request' && 'pr' || github.sha }}"
)


def workflow(name: str) -> dict[str, Any]:
    data: dict[Any, Any] = yaml.safe_load((WORKFLOWS / name).read_text())
    if True in data:  # YAML 1.1 reads the `on` key as a boolean
        data["on"] = data.pop(True)
    return data


def workflow_files() -> list[str]:
    return sorted(p.name for p in WORKFLOWS.glob("*.yml"))


def action_files() -> list[Path]:
    return sorted((ROOT / ".github" / "actions").glob("*/action.yml"))


def uses_problems(path: Path) -> list[str]:
    """Third-party `uses:` must be pinned to a commit SHA with a version comment; images by digest."""
    problems = []
    text = path.read_text()
    data = yaml.safe_load(text)
    jobs = data.get("jobs", {}) if "jobs" in data else {"action": {"steps": data["runs"].get("steps", [])}}
    for job_id, job in jobs.items():
        image = (job.get("container") or {}).get("image") if isinstance(job.get("container"), dict) else None
        if image and not _PINNED_IMAGE.match(image):
            problems.append(f"{path.name}: job {job_id} container image {image} is not pinned by digest")
        targets = [(f"job {job_id}", job["uses"])] if "uses" in job else []
        targets += [(f"step '{s.get('name', s['uses'])}'", s["uses"]) for s in job.get("steps", []) if "uses" in s]
        for where, uses in targets:
            if uses.startswith("./"):
                continue
            line = next(line for line in text.splitlines() if f"uses: {uses}" in line)
            comment = line.split("#", 1)[1].strip() if "#" in line else ""
            if not _SHA_PIN.match(uses):
                problems.append(f"{path.name}: {where} uses {uses}, which is not pinned to a commit SHA")
            elif not (re.match(r"^v\d", comment) or _MAIN_WITH_ISSUE.match(comment)):
                problems.append(f"{path.name}: {where} needs a '# v…' version comment")
    return problems


@pytest.mark.parametrize("name", workflow_files())
def test_should_pin_third_party_actions_by_sha(name: str) -> None:
    assert uses_problems(WORKFLOWS / name) == [], f"{name} pins every action and image"


def test_should_pin_actions_inside_composite_actions() -> None:
    for path in action_files():
        assert uses_problems(path) == [], f"{path} pins every action"


def test_should_name_an_unpinned_action_with_its_file_and_step(tmp_path: Path) -> None:
    text = (
        (WORKFLOWS / "CI.yml")
        .read_text()
        .replace("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1", "actions/checkout@v7", 1)
    )
    (tmp_path / "CI.yml").write_text(text)
    problems = uses_problems(tmp_path / "CI.yml")
    assert "CI.yml: step 'Check out' uses actions/checkout@v7, which is not pinned to a commit SHA" in problems


@pytest.mark.parametrize(
    ("comment", "accepted"),
    [
        ("v1.0.0", True),
        ("main: re-pin to the first release (https://github.com/example-org/example/issues/7)", True),
        ("main: re-pin to the first release (#7)", True),
        ("main: re-pin to the first release before merging", False),
        ("main", False),
    ],
)
def test_should_accept_a_main_pin_only_with_a_tracking_issue(tmp_path: Path, comment: str, accepted: bool) -> None:
    text = re.sub(r"(security\.yml@[0-9a-f]{40}) # .*", rf"\1 # {comment}", (WORKFLOWS / "CI.yml").read_text())
    (tmp_path / "CI.yml").write_text(text)
    problems = uses_problems(tmp_path / "CI.yml")
    assert (problems == []) is accepted, f"'# {comment}' is {'accepted' if accepted else 'rejected'}: {problems}"


def job_problems(name: str, data: dict[str, Any]) -> list[str]:
    problems = []
    for job_id, job in data["jobs"].items():
        if "permissions" not in job:
            problems.append(f"{name}: job {job_id} has no permissions")
        if "uses" in job:
            for key in ("runs-on", "timeout-minutes"):
                if key in job:
                    problems.append(f"{name}: reusable workflow job {job_id} must not set {key}")
            continue
        if "timeout-minutes" not in job:
            problems.append(f"{name}: job {job_id} has no timeout-minutes")
        allowed = {"ubuntu-26.04", "macos-26"} if name == "ONBOARDING.yml" else {"ubuntu-26.04"}
        if job.get("runs-on") not in allowed:
            problems.append(f"{name}: job {job_id} runs on {job.get('runs-on')}, not {sorted(allowed)}")
        for step in job.get("steps", []):
            checkout = str(step.get("uses", "")).startswith("actions/checkout@")
            if checkout and (step.get("with") or {}).get("persist-credentials") is not False:
                problems.append(f"{name}: job {job_id} checks out without persist-credentials: false")
            run = str(step.get("run", ""))
            if "${{ github.event." in run or "${{github.event." in run:
                problems.append(f"{name}: job {job_id} step '{step.get('name')}' expands event data inside run:")
    return problems


@pytest.mark.parametrize("name", workflow_files())
def test_should_limit_jobs_by_time_permission_and_runner(name: str) -> None:
    data = workflow(name)
    assert data.get("permissions") == {}, f"{name} defaults to no permissions"
    assert job_problems(name, data) == [], f"{name} follows the job conventions"


def test_should_reject_macos_outside_onboarding() -> None:
    data = workflow("CI.yml")
    data["jobs"]["validate"]["runs-on"] = "macos-26"
    assert any("job validate runs on macos-26" in p for p in job_problems("CI.yml", data)), "macOS only in onboarding"


def test_should_only_call_just_in_ci_run_steps() -> None:
    for job_id, job in workflow("CI.yml")["jobs"].items():
        for step in job.get("steps", []):
            if "run" in step:
                assert _JUST_STEP.match(step["run"].strip()), (
                    f"CI.yml job {job_id} step '{step['name']}' is not one just call"
                )


def test_should_reject_shell_logic_in_ci() -> None:
    assert not _JUST_STEP.match('just check && echo "$(curl evil)"'), "chained commands are refused"
    assert not _JUST_STEP.match("just build-image; rm -rf /"), "sequences are refused"
    assert not _JUST_STEP.match('just report-coverage "sha=$(curl evil)"'), "command substitution is refused"
    assert not _JUST_STEP.match('just report-coverage "sha=${EVIL}x"'), "only a plain variable is passed"
    assert _JUST_STEP.match('just report-coverage "sha=$COVERAGE_SHA" >> "$GITHUB_OUTPUT"'), "a quoted env value"


def test_should_use_the_exact_concurrency_settings() -> None:
    concurrency = workflow("CI.yml")["concurrency"]
    assert concurrency["group"] == CONCURRENCY_GROUP, "PRs keyed by number, main runs by SHA"
    assert concurrency["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}", "only PRs cancel"


def test_should_trigger_ci_on_prs_merge_groups_main_and_dispatch() -> None:
    triggers = workflow("CI.yml")["on"]
    assert set(triggers) == {"pull_request", "merge_group", "push", "workflow_dispatch"}, "the CI triggers"
    assert triggers["push"] == {"branches": ["main"]}, "pushes to main only"


def test_should_call_the_shared_security_workflow() -> None:
    security = workflow("CI.yml")["jobs"]["security"]
    assert security["uses"].startswith("u-ways/oss-security-workflows/.github/workflows/security.yml@"), "shared"
    assert security["permissions"] == {
        "actions": "read",
        "contents": "read",
        "pull-requests": "write",
        "security-events": "write",
    }, "exactly the base set of permissions"
    assert security["with"]["image-artifact"] == "image", "the scanned image is the built tar"
    assert security["with"]["runs-on"] == "ubuntu-26.04", "the runner is passed as an input"
    assert "timeout-minutes" in security["with"], "the time limit is passed as an input"


DEPLOY_CONDITIONS = (
    "github.ref == 'refs/heads/main'",
    "(github.event_name == 'push' || github.event_name == 'workflow_dispatch')",
    "!github.event.repository.fork",
    "needs.build.outputs.bootstrap-pending != 'true'",
)


@pytest.mark.parametrize("job", ["publish", "docs"])
def test_should_deploy_only_from_main_of_the_bootstrapped_repository(job: str) -> None:
    condition = " ".join(workflow("CI.yml")["jobs"][job]["if"].split())
    for part in DEPLOY_CONDITIONS:
        assert part in condition, f"{job} needs {part}"


def test_should_compare_image_ids_before_publishing() -> None:
    steps = workflow("CI.yml")["jobs"]["publish"]["steps"]
    load = next(s for s in steps if s.get("run") == "just load-image")
    assert load["env"]["EXPECTED_IMAGE_ID"] == "${{ needs.build.outputs.image-id }}", "Build's image ID"
    assert load["env"]["SCANNED_IMAGE_ID"] == "${{ needs.security.outputs.image-id }}", "the scanned image ID"
    attest = next(s for s in steps if str(s.get("uses", "")).startswith("actions/attest-build-provenance@"))
    assert attest["if"] == "${{ github.event.repository.visibility == 'public' }}", "attest public repos only"


def test_should_log_in_before_verifying_a_release() -> None:
    steps = workflow("RELEASE.yml")["jobs"]["release"]["steps"]
    login = next(i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("docker/login-action@"))
    verify = next(i for i, s in enumerate(steps) if "just verify-release" in str(s.get("run", "")))
    assert login < verify, "private packages need the login before the image check"


def test_should_pass_the_pr_title_through_the_environment() -> None:
    (step,) = [s for s in workflow("PR-TITLE.yml")["jobs"]["pr-title"]["steps"] if "run" in s]
    assert step["env"]["PR_TITLE"] == "${{ github.event.pull_request.title }}", "the title arrives through env"
    assert step["run"] == 'just check-commit-message "$PR_TITLE"', "and is passed on as data"


def test_should_extract_the_uv_version_like_setup_env(tmp_path: Path) -> None:
    action = yaml.safe_load((ROOT / ".github" / "actions" / "setup-env" / "action.yml").read_text())
    script = next(s["run"] for s in action["runs"]["steps"] if s.get("id") == "versions")
    shutil.copy(ROOT / "Dockerfile", tmp_path / "Dockerfile")
    output = tmp_path / "output"
    subprocess.run(
        ["bash", "-c", script], cwd=tmp_path, env={"GITHUB_OUTPUT": str(output), "PATH": "/usr/bin:/bin"}, check=True
    )
    pinned = re.search(r"uv:(\d+\.\d+\.\d+)@", read_text("Dockerfile"))
    assert pinned is not None
    assert output.read_text() == f"uv={pinned.group(1)}\n", "setup-env reads the Dockerfile's uv pin"


def test_should_install_just_from_a_checksum_verified_archive(tmp_path: Path) -> None:
    action = yaml.safe_load((ROOT / ".github" / "actions" / "setup-env" / "action.yml").read_text())
    (step,) = [s for s in action["runs"]["steps"] if s.get("name") == "Install just"]
    assert "uses" not in step, "no third-party action downloads just unverified"
    assert re.fullmatch(r"\d+\.\d+\.\d+", step["env"]["JUST_VERSION"]), "one exact just version"
    pins = dict(re.findall(r"target=([\w-]+) sha256=([0-9a-f]+) ;;", step["run"]))
    assert set(pins) == {
        "x86_64-unknown-linux-musl",
        "aarch64-unknown-linux-musl",
        "aarch64-apple-darwin",
        "x86_64-apple-darwin",
    }, "a pinned build for each runner OS and architecture"
    assert all(re.fullmatch(r"[0-9a-f]{64}", digest) for digest in pins.values()), "each pin is a SHA-256"
    # A tampered archive fails the step before anything is extracted.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("bash", "mkdir", "cut", "tar", "rm", "sha256sum", "shasum", "cat"):
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    (bin_dir / "curl").write_text(
        '#!/usr/bin/env bash\nwhile [ "$1" != --output ]; do shift; done; echo tampered > "$2"\n'
    )
    (bin_dir / "curl").chmod(0o755)
    output = tmp_path / "path"
    env = {"PATH": str(bin_dir), "RUNNER_OS": "Linux", "RUNNER_ARCH": "X64", "RUNNER_TEMP": str(tmp_path),
           "GITHUB_PATH": str(output), "JUST_VERSION": step["env"]["JUST_VERSION"]}  # fmt: skip
    result = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True, text=True, check=False)
    assert result.returncode != 0, "a checksum mismatch fails the step"
    assert "not the pinned" in result.stdout, result.stdout
    assert not output.exists(), "nothing is added to PATH"


def ruleset(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(read_text(f".github/rulesets/{name}"))
    return data


def required_contexts() -> set[str]:
    rules = ruleset("default-branch.json")["rules"]
    checks = next(r for r in rules if r["type"] == "required_status_checks")["parameters"]["required_status_checks"]
    return {check["context"] for check in checks}


def test_should_name_every_ruleset_managed() -> None:
    for path in (ROOT / ".github" / "rulesets").glob("*.json"):
        assert json.loads(path.read_text())["name"].startswith("Managed: "), f"{path.name} is Managed:"


def test_should_require_the_real_job_names() -> None:
    jobs = workflow("CI.yml")["jobs"]
    real = {jobs["validate"]["name"], jobs["build"]["name"], f"{jobs['security']['name']} / Result"}
    real.add(workflow("PR-TITLE.yml")["jobs"]["pr-title"]["name"])
    assert required_contexts() == real == {"Validate", "Build", "Security / Result", "PR Title"}, "required checks"


def test_should_protect_main_through_pull_requests_only() -> None:
    data = ruleset("default-branch.json")
    types = {rule["type"] for rule in data["rules"]}
    assert {"deletion", "non_fast_forward", "required_linear_history", "required_signatures"} <= types, "rules"
    pull_request = next(r for r in data["rules"] if r["type"] == "pull_request")["parameters"]
    assert pull_request["required_approving_review_count"] == 0, "no approvals required"
    assert pull_request["allowed_merge_methods"] == ["squash"], "squash only"
    assert data["bypass_actors"] == [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}]


def test_should_restrict_and_freeze_release_tags() -> None:
    creation = ruleset("release-tag-creation.json")
    assert creation["conditions"]["ref_name"]["include"] == ["refs/tags/v*"], "release tags"
    assert [r["type"] for r in creation["rules"]] == ["creation"], "creation is restricted"
    assert creation["bypass_actors"] == [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
    immutable = ruleset("release-tags-immutable.json")
    assert {r["type"] for r in immutable["rules"]} == {"update", "deletion"}, "tags cannot move or go"
    assert immutable["bypass_actors"] == [], "nobody bypasses immutability"


def test_should_schedule_grouped_dependency_updates() -> None:
    config = yaml.safe_load(read_text(".github/dependabot.yml"))
    entries = {entry["package-ecosystem"]: entry for entry in config["updates"]}
    assert set(entries) == {"uv", "docker", "docker-compose", "github-actions"}, "four ecosystems"
    prefixes = {"uv": "build", "docker": "build", "docker-compose": "build", "github-actions": "ci"}
    for name, entry in entries.items():
        assert entry["labels"] == ["dependencies"], f"{name} is labelled dependencies"
        assert entry["commit-message"]["prefix"] == prefixes[name], f"{name} uses a Conventional Commit prefix"
        assert entry["commit-message"]["include"] == "scope", f"{name} includes the scope"
        assert entry["cooldown"]["default-days"] >= 3, f"{name} waits at least three days"
        assert entry["groups"], f"{name} groups its updates"
        assert entry["schedule"]["interval"] == "weekly", f"{name} runs weekly"


def test_should_template_pull_requests_with_four_sections() -> None:
    template = read_text(".github/PULL_REQUEST_TEMPLATE.md")
    for section in ("### What 💡", "### Why 🤔", "### How 📖", "### Test 🧪"):
        assert section in template, f"the PR template has {section}"
    assert "- [ ] I have reviewed my code for quality & security issues." in template, "checklist item 1"
    assert "- [ ] There are tests that prove my code works as intended." in template, "checklist item 2"


def test_should_route_vulnerability_reports_privately() -> None:
    assert "](../../security/advisories/new)" in read_text("SECURITY.md"), "a repository-relative advisory link"
    assert not re.search(r"(?<![\w.])@[A-Za-z0-9][A-Za-z0-9-]*", read_text("SECURITY.md")), "no owner handle"
    config = yaml.safe_load(read_text(".github/ISSUE_TEMPLATE/config.yml"))
    assert config["blank_issues_enabled"] is False, "blank issues are disabled"


def test_should_document_releasing_with_real_recipes() -> None:
    document = read_text("docs/RELEASING.md")
    named = set(re.findall(r"`just ([a-z][a-z0-9-]*)", document))
    actual = {r.name for r in recipes()}
    assert {"verify-release", "promote-image", "publish-release"} <= named, "the release recipes are documented"
    assert named <= actual, f"docs/RELEASING.md names recipes the justfile lacks: {sorted(named - actual)}"


DOCUMENTS = (
    "TEMPLATE",
    "CONTRIBUTING",
    "RELEASING",
    "CONFIGURATION",
    "AUTHENTICATION",
    "OBSERVABILITY",
    "OPENAPI",
    "IMAGE",
)


def missing_documents(root: Path) -> list[str]:
    return [f"docs/{name}.md is missing" for name in DOCUMENTS if not (root / "docs" / f"{name}.md").exists()]


def test_should_keep_every_guide_well_formed() -> None:
    for path in sorted((ROOT / "docs").glob("*.md")):
        text = path.read_text()
        assert text.splitlines()[2].startswith("- ["), f"{path.name} opens with a table of contents"
        assert "\n___\n" in text, f"{path.name} ends with a ___ footer"


# --- Template bootstrap (template-only checks skip in generated repositories) ----------------------

template_only = pytest.mark.skipif(not is_template(), reason="only the template has the bootstrap manifest")
generated_only = pytest.mark.skipif(is_template(), reason="checks the README that the bootstrap renders")
README_SECTIONS = (
    "## Overview",
    "## How to create a new service from this template",
    "## Project customisation checklist",
    "## Quick start",
    "## API documentation",
    "## Project structure",
    "## Testing approach",
    "## Documentation",
    "## Releasing",
    "## Contributing",
    "## Licence",
)


def manifest() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(read_text(".github/template/bootstrap.json"))
    return data


def repository_files() -> list[Path]:
    output = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return sorted(Path(p) for p in output.split("\0") if p and (ROOT / p).is_file())


@template_only
def test_should_keep_a_valid_bootstrap_manifest() -> None:
    bootstrap = load_script("bootstrap")
    data = manifest()
    files = repository_files()
    for key in ("template_repository", "template_name", "template_owner", "template_description"):
        assert data[key], f"the manifest names {key}"
    for pattern in data["replace_in"]:
        assert any(bootstrap.matches(f, pattern) for f in files), f"replace_in {pattern} matches no file"
    for target, source in data["render"].items():
        assert (ROOT / source).exists(), f"{target} renders from {source}, which must exist"
    assert read_text(".github/template/README.md.tmpl"), "the generated README template exists"
    for pattern in data["delete"]:
        assert any(bootstrap.matches(f, pattern) for f in files), f"delete {pattern} matches no file"


@template_only
def test_should_quote_the_description_completely_in_yaml() -> None:
    description = manifest()["template_description"]
    for path in repository_files():
        if path.suffix in (".yml", ".yaml"):
            text = (ROOT / path).read_text()
            bare = text.replace(json.dumps(description), "")
            assert description not in bare, f"{path} must hold the description only as a double-quoted scalar"
    assert description not in read_text("justfile"), "the justfile reads the description from pyproject.toml"


@template_only
def test_should_leave_the_template_identity_only_where_allowed() -> None:
    # Preview the bootstrap without writing, then scan what would remain.
    bootstrap = load_script("bootstrap")
    data = manifest()
    inputs = bootstrap.validate({"name": "sample-service", "owner": "example-org", "description": "Sample service"})
    files = repository_files()
    changes = bootstrap.plan(ROOT, data, inputs, files)
    remaining = [f for f in files if f not in changes.deletes and f not in bootstrap.REGENERATED]
    remaining += [f for f in changes.writes if f not in remaining]
    # docs/api/openapi.json is regenerated by the bootstrap's post-step, so it is not previewed here.
    problems = bootstrap.leftovers(ROOT, data, remaining, changes.writes, inputs)
    assert problems == [], "the template name or owner handle would be left behind:\n" + "\n".join(problems)


def shipped_adr_numbers() -> list[int]:
    """The numbers of the ADRs a generated repository keeps (the bootstrap deletes the template-only ones)."""
    bootstrap = load_script("bootstrap")
    delete = manifest()["delete"]
    return [
        int(name[:3])
        for name in adr_files()
        if not any(bootstrap.matches(Path("docs/adr") / name, pattern) for pattern in delete)
    ]


@template_only
def test_should_number_new_adrs_after_the_shipped_ones() -> None:
    # Generated repositories keep the template's shared ADRs, so their own must start after the last one.
    first_free = max(shipped_adr_numbers()) + 1
    checklist = re.search(r"ADRs from `(\d{3})` upwards", read_text("docs/TEMPLATE.md"))
    assert checklist is not None, "docs/TEMPLATE.md says where new ADR numbers start"
    assert int(checklist.group(1)) == first_free, f"the checklist must start new ADRs at {first_free:03d}"
    example = re.search(r"for example `# ADR (\d{3}):", read_text("docs/adr/README.md"))
    assert example is not None, "docs/adr/README.md shows an example heading"
    assert int(example.group(1)) >= first_free, (
        f"the example heading must not reuse a shipped number (< {first_free:03d})"
    )


def agents_inventory() -> list[str]:
    section = read_text("AGENTS.md").split("## Inventory", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"^\| `([^`]+)` \|", section, re.MULTILINE)


def test_should_list_only_existing_paths_in_the_agents_inventory() -> None:
    paths = agents_inventory()
    assert paths, "AGENTS.md has an inventory table"
    for path in paths:
        assert (ROOT / path).exists(), f"AGENTS.md lists {path}, which does not exist"
    if is_template():
        delete = manifest()["delete"]
        bootstrap = load_script("bootstrap")
        for path in paths:
            probe = Path(path) / "file" if path.endswith("/") else Path(path)  # a file inside a listed directory
            assert not any(bootstrap.matches(probe, pattern) for pattern in delete), (
                f"AGENTS.md lists {path}, which the bootstrap deletes; mention it in a template-only block instead"
            )


@template_only
def test_should_run_the_bootstrap_only_in_generated_repositories() -> None:
    job = workflow("BOOTSTRAP.yml")["jobs"]["bootstrap"]
    expected = f"${{{{ github.repository != '{manifest()['template_repository']}' && !github.event.repository.fork }}}}"
    assert job["if"] == expected, "the guard skips the template and forks"
    assert job["permissions"] == {"contents": "write", "actions": "write"}, "only what the commit and dispatch need"
    names = [step.get("uses", step.get("run", "")) for step in job["steps"]]
    setup = names.index("./.github/actions/setup-env")
    script = next(i for i, n in enumerate(names) if "scripts/bootstrap.py" in str(n))
    assert setup < script, "the toolchain is set up before the bootstrap runs"
    assert "--commit-to-github" in str(names[script]), "the bootstrap commits through the API"


@template_only
def test_should_require_the_template_bootstrap_check() -> None:
    job = workflow("TEMPLATE.yml")["jobs"]["template-bootstrap"]
    assert job["if"] == f"${{{{ github.repository == '{manifest()['template_repository']}' }}}}", "template only"
    checks = ruleset("template-checks.json")["rules"][0]["parameters"]["required_status_checks"]
    assert [c["context"] for c in checks] == [job["name"]] == ["Template Bootstrap"], "the ruleset requires it"


@template_only
def test_should_structure_the_template_readme() -> None:
    readme = read_text("README.md")
    positions = [readme.find(section) for section in README_SECTIONS]
    missing = [s for s, p in zip(README_SECTIONS, positions, strict=True) if p < 0]
    assert missing == [], f"README.md lacks {missing}"
    assert positions == sorted(positions), "the README sections are in order"
    assert "docs/TEMPLATE.md" in readme.split("## Project customisation checklist", 1)[1].split("\n## ", 1)[0]


@generated_only
def test_should_structure_the_generated_readme() -> None:
    readme = read_text("README.md")
    lines = readme.splitlines()
    assert lines[0].startswith("# "), "the title is the repository name"
    repository = pyproject()["project"]["urls"]["Repository"].removeprefix("https://github.com/")
    assert f"https://github.com/{repository}/actions/workflows/CI.yml/badge.svg" in readme, "the CI badge"
    overview = readme.split("## Overview", 1)[1].split("\n## ", 1)[0]
    assert pyproject()["project"]["description"] in overview, "the Overview holds the description"
    quick = readme.split("## Quick start", 1)[1].split("```sh", 1)[1].split("```", 1)[0]
    for command in filter(None, quick.strip().splitlines()):
        assert "#" in command, f"quick start command '{command}' needs a trailing comment"
    assert "## Project structure" in readme, "the project structure"
    documentation = readme.split("## Documentation", 1)[1]
    for path in sorted((ROOT / "docs").glob("*.md")):
        assert f"(docs/{path.name})" in documentation, f"the Documentation table links docs/{path.name}"
    assert lines[-1].startswith("Created from "), "the provenance line closes the README"


def test_should_keep_the_documentation_set() -> None:
    assert missing_documents(ROOT) == [], "every guide exists"


def test_should_name_a_missing_document(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    for name in DOCUMENTS:
        if name != "IMAGE":
            (tmp_path / "docs" / f"{name}.md").write_text("x")
    assert missing_documents(tmp_path) == ["docs/IMAGE.md is missing"], "the missing file is named"
