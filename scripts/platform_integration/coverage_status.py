"""Record the unit tier's coverage for a commit, and publish it as the commit status `coverage`.

Usage:
    python -m scripts.platform_integration.coverage_status report [sha=<40-hex sha>]   (just report-coverage)
    python3 -I scripts/platform_integration/coverage_status.py publish                 (just publish-coverage)

`report` reads build/reports/coverage.json and the gate in pyproject.toml, writes
build/reports/coverage-record.json and prints `recorded=true` (for $GITHUB_OUTPUT); messages go to stderr.
`publish` posts the record to the GitHub commit statuses API with GH_TOKEN. It uses only the standard
library and imports nothing else, so CI runs it with no project dependencies installed while the token
is in the environment. The record comes from a job that ran the tests, so `publish` trusts only its
figure: the commit and repository come from the runner (EXPECTED_SHA, GITHUB_REPOSITORY) and must match
the record, and the minimum comes from the checked-out pyproject.toml.
"""

import datetime
import json
import os
import re
import sys
import tomllib
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REPORT = Path("build/reports/coverage.json")
RECORD = Path("build/reports/coverage-record.json")
SCHEMA_VERSION = 1
CONTEXT = "coverage"
FULL_SHA = re.compile(r"[0-9a-f]{40}")
SLUG = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")


class CoverageError(Exception):
    """A problem that stops the command; the message says what to fix."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


def gate(pyproject: Path) -> tuple[float, int]:
    """The coverage gate and precision from [tool.coverage.report] (coverage.py's defaults: 0 and 0)."""
    settings = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("tool", {}).get("coverage", {})
    report = settings.get("report", {})
    minimum = report.get("fail_under", 0)
    return (int(minimum) if float(minimum).is_integer() else float(minimum)), int(report.get("precision", 0))


def gate_precision(minimum: float, precision: int) -> int:
    """The digits coverage.py compares with: the precision, or more when the gate itself has more."""
    if float(minimum).is_integer():
        return precision
    exponent = Decimal(str(minimum)).as_tuple().exponent
    return max(precision, -int(exponent)) if isinstance(exponent, int) else precision


def passes(total: float, minimum: float, precision: int) -> bool:
    """coverage.py's fail_under rule: the rounded total meets the gate, and 100 means exactly 100."""
    if minimum == 100 and total != 100:
        return False
    return round(total, gate_precision(minimum, precision)) >= minimum


def state(record: dict[str, Any]) -> str:
    return "success" if passes(record["coverage"], record["minimum"], 2) else "failure"


def describe(record: dict[str, Any]) -> str:
    """The status description, for example `coverage=87.42% minimum=85%`."""
    minimum = record["minimum"]
    shown = f"{int(minimum)}" if float(minimum).is_integer() else f"{minimum}"
    return f"coverage={record['coverage']:.2f}% minimum={shown}%"


def build_record(total: float, minimum: float, precision: int, repository: str, commit: str) -> dict[str, Any]:
    now = datetime.datetime.now(tz=datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "schemaVersion": SCHEMA_VERSION,
        "repository": repository,
        "commit": commit,
        "coverage": round(total, precision),
        "minimum": minimum,
        "generatedAt": now,
    }


def report(root: Path, argv: list[str]) -> int:
    """Write the coverage record for a commit from the unit tier's coverage report."""
    # Imported here, not at the top: publish must load with the standard library alone.
    from scripts.platform_integration import common

    try:
        values = common.parse_arguments(argv, ("sha",))
        path = root / REPORT
        if not path.is_file():
            raise CoverageError(f"no coverage report at {REPORT}: run `just test-app` first")
        total = float(json.loads(path.read_text(encoding="utf-8"))["totals"]["percent_covered"])
        minimum, precision = gate(root / "pyproject.toml")
        repository = os.environ.get("GITHUB_REPOSITORY") or common.project_slug(root)
        commit = common.check_sha(values["sha"].strip()) if values.get("sha") else common.head_sha(root)
    except common.PlatformError as error:
        raise CoverageError(str(error), error.code) from error
    record = build_record(total, minimum, max(precision, 2), repository, commit)
    (root / RECORD).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    sys.stderr.write(f"{describe(record)} ({state(record)}) for {repository}@{commit}: wrote {RECORD}\n")
    sys.stdout.write("recorded=true\n")
    return 0


def _refuse_constant(name: str) -> Any:
    raise ValueError(f"{name} is not a number")


def _percentage(value: Any) -> bool:
    """A finite number from 0 to 100 (not a boolean, which JSON would also give as a number)."""
    return isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value <= 100


def load_record(path: Path) -> dict[str, Any]:
    """Read and check the record; NaN, Infinity and figures outside 0 to 100 are refused."""
    try:
        record: Any = json.loads(path.read_text(encoding="utf-8"), parse_constant=_refuse_constant)
    except ValueError as error:
        raise CoverageError(f"{RECORD} is not valid JSON: {error}") from error
    valid = (
        isinstance(record, dict)
        and record.get("schemaVersion") == SCHEMA_VERSION
        and isinstance(record.get("repository"), str)
        and SLUG.fullmatch(record["repository"])
        and isinstance(record.get("commit"), str)
        and FULL_SHA.fullmatch(record["commit"])
        and _percentage(record.get("coverage"))
        and _percentage(record.get("minimum"))
    )
    if not valid:
        raise CoverageError(f"{RECORD} is not a schemaVersion {SCHEMA_VERSION} coverage record")
    return dict(record)


def trusted_target(record: dict[str, Any], env: dict[str, str]) -> tuple[str, str]:
    """The repository and commit this run tested, from the runner; the record must name the same."""
    repository, commit = env.get("GITHUB_REPOSITORY", ""), env.get("EXPECTED_SHA", "")
    if not SLUG.fullmatch(repository) or not FULL_SHA.fullmatch(commit):
        raise CoverageError("GITHUB_REPOSITORY and EXPECTED_SHA (the full SHA this run tested) are required")
    if record["repository"].lower() != repository.lower():
        raise CoverageError(f"{RECORD} names repository {record['repository']}, but this run is for {repository}")
    if record["commit"] != commit:
        raise CoverageError(f"{RECORD} names commit {record['commit']}, but this run tested {commit}")
    return repository, commit


def publish(root: Path, argv: list[str], env: dict[str, str]) -> int:
    """Post the record as the commit status `coverage`; a 403 is only a warning when it is optional."""
    if argv:
        raise CoverageError(f"publish takes no arguments, got {argv}", 2)
    path = root / RECORD
    if not path.is_file():
        sys.stdout.write(f"::warning title=Coverage::no coverage record at {RECORD}; nothing published\n")
        return 0
    record = load_record(path)
    token = env.get("GH_TOKEN", "")
    if not token:
        raise CoverageError("GH_TOKEN is required to publish the coverage status")
    repository, commit = trusted_target(record, env)
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file():
        raise CoverageError("pyproject.toml is missing: publish reads the coverage gate from the checkout")
    record["minimum"] = gate(pyproject)[0]  # the gate as checked out here, never the record's copy
    payload: dict[str, str] = {"state": state(record), "context": CONTEXT, "description": describe(record)}
    if env.get("GITHUB_RUN_ID", "").isdigit():
        server = env.get("GITHUB_SERVER_URL") or "https://github.com"
        payload["target_url"] = f"{server}/{repository}/actions/runs/{env['GITHUB_RUN_ID']}"
    api = (env.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
    url = f"{api}/repos/{repository}/statuses/{commit}"
    request = urllib.request.Request(  # noqa: S310 (the API URL comes from the runner's environment)
        url,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "coverage-status",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    where = f"{repository}@{commit}"
    try:
        with urllib.request.urlopen(request, timeout=30):  # noqa: S310 (see above)
            pass
    except urllib.error.HTTPError as error:
        if error.code == 403 and env.get("COVERAGE_STATUS_OPTIONAL", "").lower() == "true":
            sys.stdout.write(f"::warning title=Coverage::HTTP 403 publishing the status on {where}; skipped\n")
            return 0
        raise CoverageError(f"publishing the status on {where} failed with HTTP {error.code}") from error
    except urllib.error.URLError as error:
        raise CoverageError(f"publishing the status on {where} failed: {error.reason}") from error
    sys.stdout.write(f"published {CONTEXT}={payload['state']} ({payload['description']}) on {where}\n")
    return 0


def main(argv: list[str], env: dict[str, str] | None = None, root: Path = ROOT) -> int:
    if not argv or argv[0] not in ("report", "publish"):
        sys.stderr.write("usage: coverage_status.py report [sha=<sha>] | coverage_status.py publish\n")
        return 2
    try:
        if argv[0] == "report":
            return report(root, argv[1:])
        return publish(root, argv[1:], dict(os.environ) if env is None else env)
    except CoverageError as error:
        sys.stderr.write(f"error: {error}\n")
        return error.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
