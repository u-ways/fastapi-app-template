"""CI records coverage in Validate and publishes it from a separate job that alone may write statuses."""

import re
from pathlib import Path
from typing import Any

import yaml

from tests.support.repository import ROOT

WORKFLOWS = ROOT / ".github" / "workflows"
SETUP_ENV = ROOT / ".github" / "actions" / "setup-env" / "action.yml"


def workflow(name: str) -> dict[str, Any]:
    data: dict[Any, Any] = yaml.safe_load((WORKFLOWS / name).read_text())
    if True in data:  # YAML 1.1 reads the `on` key as a boolean
        data["on"] = data.pop(True)
    return data


def condition(job: dict[str, Any]) -> str:
    return " ".join(str(job.get("if", "")).split())


def test_should_give_statuses_write_to_the_coverage_job_only() -> None:
    writers = [
        f"{path.name}:{job_id}"
        for path in sorted(WORKFLOWS.glob("*.yml"))
        for job_id, job in workflow(path.name)["jobs"].items()
        if (job.get("permissions") or {}).get("statuses") == "write"
    ]
    assert writers == ["CI.yml:coverage"], "only Coverage may write commit statuses"
    assert workflow("CI.yml")["jobs"]["coverage"]["permissions"] == {"contents": "read", "statuses": "write"}


def test_should_publish_only_recorded_coverage_and_never_for_forks_or_merge_groups() -> None:
    job = workflow("CI.yml")["jobs"]["coverage"]
    text = condition(job)
    assert job["needs"] == ["validate"], "Coverage follows Validate"
    assert "!cancelled()" in text, "a failed gate still publishes its failure"
    assert "needs.validate.outputs.coverage-record == 'true'" in text, "only when a record exists"
    assert "github.event_name != 'merge_group'" in text, "never for merge groups"
    assert "github.event.pull_request.head.repo.full_name == github.repository" in text, "never for forks"
    assert job["timeout-minutes"] == 5, "a short time limit"
    assert job["name"] == "Coverage", "the job name"


def test_should_install_only_just_while_the_token_can_write() -> None:
    steps = workflow("CI.yml")["jobs"]["coverage"]["steps"]
    (setup,) = [s for s in steps if s.get("uses") == "./.github/actions/setup-env"]
    assert setup["with"] == {"install-uv": "false"}, "no uv, no Python packages"
    (publish,) = [s for s in steps if "run" in s]
    assert publish["run"] == "just publish-coverage", "one just call"
    assert publish["env"]["GH_TOKEN"] == "${{ github.token }}", "the job token"
    expected = "${{ github.event.pull_request.head.sha || github.sha }}"
    assert publish["env"]["EXPECTED_SHA"] == expected, "the commit this run tested, not the record's"
    record = next(s for s in workflow("CI.yml")["jobs"]["validate"]["steps"] if s.get("id") == "coverage-record")
    assert record["env"]["COVERAGE_SHA"] == expected, "Validate records the same commit"
    assert publish["env"]["COVERAGE_STATUS_OPTIONAL"] == "${{ github.event_name == 'pull_request' }}", "PR 403s warn"
    download = next(s for s in steps if str(s.get("uses", "")).startswith("actions/download-artifact@"))
    assert download["with"] == {"name": "test-reports", "path": "build/reports"}, "the record from Validate"


def test_should_record_coverage_before_uploading_and_check_manifests_after() -> None:
    job = workflow("CI.yml")["jobs"]["validate"]
    steps = job["steps"]
    names = [s.get("id") or s.get("run") or s.get("uses") for s in steps]
    record = names.index("coverage-record")
    upload = next(i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("actions/upload-artifact@"))
    manifests = names.index("just check-manifests")
    assert names.index("just check") < record < upload < manifests, "check, record, upload, then manifests"
    step = steps[record]
    assert step["run"] == 'just report-coverage "sha=$COVERAGE_SHA" >> "$GITHUB_OUTPUT"', "one just call"
    assert step["env"]["COVERAGE_SHA"] == "${{ github.event.pull_request.head.sha || github.sha }}", "the head SHA"
    assert step["if"] == "${{ !cancelled() && hashFiles('build/reports/coverage.json') != '' }}", "after a report"
    assert steps[upload]["if"] == "${{ !cancelled() }}", "the reports are uploaded after a failed gate too"
    assert job["outputs"]["coverage-record"] == "${{ steps.coverage-record.outputs.recorded }}", "the job output"


def test_should_install_just_alone_with_install_uv_false() -> None:
    action = yaml.safe_load(SETUP_ENV.read_text())
    assert action["inputs"]["install-uv"]["default"] == "true", "uv is installed by default"
    for step in action["runs"]["steps"]:
        if step["name"] == "Install just":
            assert "if" not in step, "just is always installed"
        else:
            assert "inputs.install-uv == 'true'" in step.get("if", ""), f"{step['name']} needs install-uv"


def test_should_pin_the_just_version_in_setup_env_only() -> None:
    version = re.search(r'JUST_VERSION: "([0-9.]+)"', SETUP_ENV.read_text())
    assert version is not None, "setup-env pins just"
    holders = [
        path.relative_to(ROOT).as_posix()
        for path in sorted((ROOT / ".github").rglob("*.yml"))
        if version.group(1) in path.read_text() or "JUST_VERSION" in path.read_text()
    ]
    assert holders == [Path(SETUP_ENV).relative_to(ROOT).as_posix()], "one source for the just pin"
