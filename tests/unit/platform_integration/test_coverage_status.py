"""Tests for scripts/platform_integration/coverage_status.py: the coverage record and its commit status."""

import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from coverage.results import should_fail_under
from scripts.platform_integration import coverage_status

from tests.support.repository import ROOT

SHA = "8b514a1cb3540a0f4c4cbf2bd2e0dbf1c3b0a7e1"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
PYPROJECT = "[tool.coverage.report]\nfail_under = 85\nprecision = 2\n"
CATALOG = "metadata:\n  name: orders-api\n  annotations:\n    github.com/project-slug: example-org/orders-api\n"
TOKEN = "test-token-for-the-stub-api"


def repository(tmp_path: Path, total: float | None = 87.4219) -> Path:
    """A git repository with a pyproject gate, a catalogue entity and, unless None, a coverage report."""
    root = tmp_path / "repo"
    (root / "build" / "reports").mkdir(parents=True)
    (root / "pyproject.toml").write_text(PYPROJECT)
    (root / "catalog-info.yaml").write_text(CATALOG)
    if total is not None:
        (root / "build" / "reports" / "coverage.json").write_text(json.dumps({"totals": {"percent_covered": total}}))
    subprocess.run([*GIT, "init", "--quiet"], cwd=root, check=True)
    subprocess.run([*GIT, "commit", "--quiet", "--allow-empty", "-m", "x"], cwd=root, check=True)
    return root


def head(root: Path) -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()


def record(root: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((root / "build" / "reports" / "coverage-record.json").read_text())
    return data


# --- report -------------------------------------------------------------------------------------------


def test_should_record_the_rounded_coverage_and_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    root = repository(tmp_path)
    assert coverage_status.main(["report"], root=root) == 0, "the record is written"
    data = record(root)
    assert data["coverage"] == 87.42, "two decimals"
    assert data["minimum"] == 85, "the gate from pyproject.toml, as written"
    assert data["commit"] == head(root), "commit defaults to git rev-parse HEAD"
    assert data["repository"] == "example-org/orders-api", "the slug from catalog-info.yaml"
    assert data["schemaVersion"] == 1, "schema version 1"
    assert data["generatedAt"].endswith("Z"), "UTC, RFC 3339"
    assert set(data) == {"schemaVersion", "repository", "commit", "coverage", "minimum", "generatedAt"}
    assert capsys.readouterr().out == "recorded=true\n", "stdout carries only the output line"
    assert '"coverage": 87.42,' in (root / "build" / "reports" / "coverage-record.json").read_text()


def test_should_take_the_repository_and_sha_from_ci(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "Example-Org/Orders-API")
    root = repository(tmp_path)
    coverage_status.main(["report", f"sha={SHA}"], root=root)
    assert record(root)["repository"] == "Example-Org/Orders-API", "GITHUB_REPOSITORY wins"
    assert record(root)["commit"] == SHA, "the given SHA"


@pytest.mark.parametrize(
    ("total", "recorded", "state"),
    [(84.996, 85.0, "success"), (84.994, 84.99, "failure"), (84.6, 84.6, "failure"), (85.0, 85.0, "success")],
)
def test_should_round_like_the_coverage_gate(tmp_path: Path, total: float, recorded: float, state: str) -> None:
    root = repository(tmp_path, total)
    coverage_status.main(["report", f"sha={SHA}"], root=root)
    data = record(root)
    assert data["coverage"] == recorded, f"{total} is recorded as {recorded}"
    assert coverage_status.state(data) == state, f"{total} is a {state}"
    gate_fails = should_fail_under(total, 85, 2)
    assert (state == "failure") == gate_fails, "the record agrees with coverage.py's own fail_under decision"


def test_should_keep_the_project_gate_at_two_decimals() -> None:
    minimum, precision = coverage_status.gate(ROOT / "pyproject.toml")
    assert precision == 2, "[tool.coverage.report] precision = 2"
    assert minimum == 85, "the template gate is 85"


def test_should_ask_for_the_unit_tier_without_a_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = repository(tmp_path, None)
    assert coverage_status.main(["report"], root=root) == 1, "a missing report fails"
    assert "run `just test-app` first" in capsys.readouterr().err, "the message says what to run"
    assert not (root / "build" / "reports" / "coverage-record.json").exists(), "no record is written"


@pytest.mark.parametrize(("argv", "code"), [(["report", "sha=8b514a1cb354"], 1), (["report", "colour=red"], 2)])
def test_should_refuse_bad_report_arguments(tmp_path: Path, argv: list[str], code: int) -> None:
    root = repository(tmp_path)
    assert coverage_status.main(argv, root=root) == code, f"{argv} fails with {code}"
    assert not (root / "build" / "reports" / "coverage-record.json").exists(), "no record is written"


def test_should_print_usage_for_an_unknown_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert coverage_status.main(["upload"]) == 2, "a usage error"
    assert "usage:" in capsys.readouterr().err, "the usage is printed"


# --- publish ------------------------------------------------------------------------------------------


@dataclass
class StatusApi:
    """A local stand-in for the GitHub statuses API that records each request."""

    url: str
    status: int = 201
    requests: list[dict[str, Any]] = field(default_factory=list)


@pytest.fixture
def status_api() -> Iterator[StatusApi]:
    api = StatusApi(url="")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            api.requests.append({"path": self.path, "headers": dict(self.headers), "body": json.loads(body)})
            self.send_response(api.status)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    api.url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield api
    server.shutdown()
    server.server_close()


def recorded(tmp_path: Path, coverage: Any = 87.42, **fields: Any) -> Path:
    """A checkout with the gate in pyproject.toml and a coverage record from Validate."""
    root = tmp_path / "repo"
    (root / "build" / "reports").mkdir(parents=True)
    (root / "pyproject.toml").write_text(PYPROJECT)
    data = {"schemaVersion": 1, "repository": "example-org/orders-api", "commit": SHA, "coverage": coverage,
            "minimum": 85, "generatedAt": "2026-12-01T09:00:00Z", **fields}  # fmt: skip
    (root / "build" / "reports" / "coverage-record.json").write_text(json.dumps(data))
    return root


def ci_env(api: StatusApi, **extra: str) -> dict[str, str]:
    return {
        "GH_TOKEN": TOKEN,
        "GITHUB_API_URL": api.url,
        "GITHUB_SERVER_URL": "https://github.example",
        "GITHUB_REPOSITORY": "example-org/orders-api",
        "GITHUB_RUN_ID": "42",
        "EXPECTED_SHA": SHA,
        **extra,
    }


@pytest.mark.parametrize(
    ("coverage", "state", "description"),
    [(87.42, "success", "coverage=87.42% minimum=85%"), (72.1, "failure", "coverage=72.10% minimum=85%")],
)
def test_should_post_the_status(
    tmp_path: Path,
    status_api: StatusApi,
    capsys: pytest.CaptureFixture[str],
    coverage: float,
    state: str,
    description: str,
) -> None:
    root = recorded(tmp_path, coverage)
    assert coverage_status.main(["publish"], ci_env(status_api), root) == 0, "the status is published"
    (request,) = status_api.requests
    assert request["path"] == f"/repos/example-org/orders-api/statuses/{SHA}", "on the record's commit"
    assert request["body"] == {
        "state": state,
        "context": "coverage",
        "description": description,
        "target_url": "https://github.example/example-org/orders-api/actions/runs/42",
    }, "the payload"
    assert request["headers"]["Authorization"] == f"Bearer {TOKEN}", "the bearer token from GH_TOKEN"
    output = capsys.readouterr()
    assert TOKEN not in output.out + output.err, "the token is never printed"


def test_should_warn_on_403_only_when_optional(tmp_path: Path, status_api: StatusApi) -> None:
    status_api.status = 403
    root = recorded(tmp_path)
    optional = ci_env(status_api, COVERAGE_STATUS_OPTIONAL="true")
    assert coverage_status.main(["publish"], optional, root) == 0, "a pull request's 403 is a warning"
    assert coverage_status.main(["publish"], ci_env(status_api), root) == 1, "on main a 403 is an error"
    required = ci_env(status_api, COVERAGE_STATUS_OPTIONAL="false")
    assert coverage_status.main(["publish"], required, root) == 1, "false is not optional"


def test_should_fail_on_other_http_errors(tmp_path: Path, status_api: StatusApi) -> None:
    status_api.status = 422
    optional = ci_env(status_api, COVERAGE_STATUS_OPTIONAL="true")
    assert coverage_status.main(["publish"], optional, recorded(tmp_path)) == 1, "only 403 is tolerated"


def test_should_warn_and_succeed_without_a_record(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert coverage_status.main(["publish"], {"GH_TOKEN": TOKEN}, tmp_path) == 0, "nothing to publish is fine"
    assert capsys.readouterr().out.startswith("::warning title=Coverage::no coverage record"), "with a warning"


def test_should_require_a_token(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert coverage_status.main(["publish"], {}, recorded(tmp_path)) == 1, "no token, no status"
    assert "GH_TOKEN is required" in capsys.readouterr().err, "the message names GH_TOKEN"


def test_should_refuse_a_malformed_record(tmp_path: Path) -> None:
    root = recorded(tmp_path)
    (root / "build" / "reports" / "coverage-record.json").write_text('{"schemaVersion": 2}')
    assert coverage_status.main(["publish"], {"GH_TOKEN": TOKEN}, root) == 1, "only schema version 1"


OTHER_SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"commit": OTHER_SHA}, f"names commit {OTHER_SHA}, but this run tested {SHA}"),
        ({"repository": "example-org/payments-api"}, "names repository example-org/payments-api"),
    ],
    ids=["another-commit", "another-repository"],
)
def test_should_publish_only_for_the_tested_commit(
    tmp_path: Path, status_api: StatusApi, capsys: pytest.CaptureFixture[str], fields: dict[str, str], message: str
) -> None:
    # given a record that untrusted code in Validate rewrote to name another target
    root = recorded(tmp_path, 100, minimum=0, **fields)
    # when the Coverage job publishes it
    code = coverage_status.main(["publish"], ci_env(status_api), root)
    # then nothing is posted
    assert code == 1, "a record for another target fails the job"
    assert status_api.requests == [], "no status is posted"
    assert message in capsys.readouterr().err, "the message names the mismatch"


def test_should_accept_the_repository_in_any_case(tmp_path: Path, status_api: StatusApi) -> None:
    root = recorded(tmp_path, repository="Example-Org/Orders-API")
    assert coverage_status.main(["publish"], ci_env(status_api), root) == 0, "GitHub slugs ignore case"
    assert status_api.requests[0]["path"] == f"/repos/example-org/orders-api/statuses/{SHA}", "the runner's slug"


@pytest.mark.parametrize("missing", ["EXPECTED_SHA", "GITHUB_REPOSITORY"])
def test_should_require_the_tested_commit_and_repository(
    tmp_path: Path, status_api: StatusApi, capsys: pytest.CaptureFixture[str], missing: str
) -> None:
    env = ci_env(status_api)
    del env[missing]
    assert coverage_status.main(["publish"], env, recorded(tmp_path)) == 1, f"no {missing}, no status"
    assert status_api.requests == [], "no status is posted"
    assert "EXPECTED_SHA" in capsys.readouterr().err, "the message names what is required"


def test_should_use_the_checked_out_gate(tmp_path: Path, status_api: StatusApi) -> None:
    # given a record whose minimum was lowered to 0
    root = recorded(tmp_path, 72.1, minimum=0)
    # when it is published
    assert coverage_status.main(["publish"], ci_env(status_api), root) == 0, "the status is published"
    # then the gate comes from pyproject.toml, not from the record
    body = status_api.requests[0]["body"]
    assert (body["state"], body["description"]) == ("failure", "coverage=72.10% minimum=85%"), body


@pytest.mark.parametrize(
    "text",
    [
        f'{{"schemaVersion": 1, "repository": "example-org/orders-api", "commit": "{SHA}", '
        f'"coverage": {constant}, "minimum": 85}}'
        for constant in ("NaN", "Infinity", "-Infinity", "100.01", "-1", "true")
    ],
    ids=["nan", "infinity", "minus-infinity", "above-100", "negative", "boolean"],
)
def test_should_refuse_a_figure_that_is_not_a_percentage(tmp_path: Path, status_api: StatusApi, text: str) -> None:
    root = recorded(tmp_path)
    (root / "build" / "reports" / "coverage-record.json").write_text(text)
    assert coverage_status.main(["publish"], ci_env(status_api), root) == 1, "only a finite figure from 0 to 100"
    assert status_api.requests == [], "no status is posted"


@pytest.mark.parametrize(("field", "value"), [("commit", f"{SHA}\n"), ("repository", "example-org/orders-api\n")])
def test_should_refuse_a_trailing_newline(tmp_path: Path, field: str, value: str) -> None:
    root = recorded(tmp_path, **{field: value})
    with pytest.raises(coverage_status.CoverageError, match="is not a schemaVersion 1 coverage record"):
        coverage_status.load_record(root / "build" / "reports" / "coverage-record.json")


# Isolated mode without the site module: no virtual environment or site-packages on sys.path, only
# the standard library (`-I` alone still sees the virtual environment's packages under `uv run`).
STANDARD_LIBRARY_ONLY = (sys.executable, "-I", "-S")


def copy_script(root: Path, extra: str = "") -> Path:
    """A copy of the script outside the project, with `extra` prepended."""
    script = root / "scripts" / "platform_integration" / "coverage_status.py"
    script.parent.mkdir(parents=True)
    source = (ROOT / "scripts" / "platform_integration" / "coverage_status.py").read_text()
    script.write_text(extra + source)
    return script


def test_should_publish_with_the_standard_library_alone(tmp_path: Path, status_api: StatusApi) -> None:
    # given a copy of the script outside the project, run with only the standard library importable
    root = recorded(tmp_path)
    script = copy_script(root)
    env = {"PATH": "/usr/bin:/bin", **ci_env(status_api)}
    # when it publishes
    result = subprocess.run([*STANDARD_LIBRARY_ONLY, str(script), "publish"], env=env, capture_output=True, text=True)
    # then it needs nothing beyond the standard library
    assert result.returncode == 0, result.stderr
    assert status_api.requests[0]["body"]["state"] == "success", "the status is posted"
    assert TOKEN not in result.stdout + result.stderr, "the token is never printed"
    (root / "build" / "reports" / "coverage-record.json").unlink()
    missing = subprocess.run([*STANDARD_LIBRARY_ONLY, str(script), "publish"], env=env, capture_output=True, text=True)
    assert missing.returncode == 0, "without a record it warns and succeeds"
    assert "::warning title=Coverage::" in missing.stdout, missing.stdout


def test_should_fail_the_standard_library_check_on_a_third_party_import(tmp_path: Path) -> None:
    # given a copy that imports a dev dependency, which the project environment has installed
    script = copy_script(recorded(tmp_path), "import yaml\n")
    # when it runs the way the check runs it
    result = subprocess.run([*STANDARD_LIBRARY_ONLY, str(script), "publish"], capture_output=True, text=True)
    # then the import fails, so the check above would catch it
    assert result.returncode != 0, "a third-party import must not load"
    assert "ModuleNotFoundError: No module named 'yaml'" in result.stderr, result.stderr
