"""Tests for apply-rulesets and configure-repository, with gh stubbed on PATH (jq is used for real)."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tests.support.repository import ROOT
from tests.support.stubs import Stubs

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="the ruleset scripts need jq")

REPO = "example-org/billing-api"


def run(stubs: Stubs, script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(ROOT / "scripts" / script)],
        cwd=ROOT,
        env=stubs.env(GITHUB_REPOSITORY=REPO),
        capture_output=True,
        text=True,
        check=False,
    )


def recorded(name: str, ruleset_id: int) -> dict[str, Any]:
    """GitHub's copy of a ruleset file: the same values plus server-side fields and defaults."""
    data: dict[str, Any] = json.loads((ROOT / ".github" / "rulesets" / name).read_text())
    data["rules"] = list(reversed(data["rules"]))
    for rule in data["rules"]:
        if rule["type"] == "pull_request":
            rule["parameters"]["required_reviewers"] = []
            rule["parameters"]["automatic_copilot_code_review_enabled"] = False
    data.update(
        {
            "id": ruleset_id,
            "node_id": "RRS_x",
            "source": REPO,
            "source_type": "Repository",
            "_links": {"self": {"href": "https://api.github.com/x"}},
            "current_user_can_bypass": "pull_requests_only",
            "created_at": "2026-12-01T00:00:00Z",
        }
    )
    return data


def managed_files() -> list[str]:
    return sorted(p.name for p in (ROOT / ".github" / "rulesets").glob("*.json"))


@pytest.fixture
def stubs(tmp_path: Path) -> Stubs:
    return Stubs(tmp_path)


def test_should_report_recorded_rulesets_as_unchanged(stubs: Stubs) -> None:
    listing = []
    for number, name in enumerate(managed_files(), start=1):
        data = recorded(name, number)
        listing.append({"id": number, "name": data["name"]})
        stubs.answer("GET", f"repos/{REPO}/rulesets/{number}", data)
    listing.append({"id": 99, "name": "Hand-made ruleset"})
    stubs.answer("GET", f"repos/{REPO}/rulesets", listing)
    result = run(stubs, "apply-rulesets.sh")
    assert result.returncode == 0, result.stderr
    assert result.stdout.count("unchanged: ") == len(managed_files()), result.stdout
    assert not any("--method PUT" in c or "--method POST" in c for c in stubs.calls()), "nothing is written"
    assert not any("rulesets/99" in c for c in stubs.calls()), "unmanaged rulesets are never touched"


def test_should_create_missing_and_update_drifted_rulesets(stubs: Stubs) -> None:
    drifted = recorded("default-branch.json", 1)
    rules = drifted["rules"]
    assert isinstance(rules, list)
    for rule in rules:
        if rule["type"] == "pull_request":
            rule["parameters"]["allowed_merge_methods"] = ["merge", "squash"]
    stubs.answer("GET", f"repos/{REPO}/rulesets", [{"id": 1, "name": "Managed: Default Branch"}])
    stubs.answer("GET", f"repos/{REPO}/rulesets/1", drifted)
    result = run(stubs, "apply-rulesets.sh")
    assert result.returncode == 0, result.stderr
    assert "updated: Managed: Default Branch" in result.stdout, result.stdout
    assert "created: Managed: Release Tag Creation" in result.stdout, result.stdout
    assert any(c.startswith(f"gh api --method PUT repos/{REPO}/rulesets/1") for c in stubs.calls()), "PUT by id"


def test_should_skip_unsupported_settings_on_a_private_free_repository(stubs: Stubs) -> None:
    stubs.answer(
        "GET",
        f"repos/{REPO}",
        {
            "visibility": "private",
            "owner": {"login": "example-org", "type": "Organization"},
            "allow_squash_merge": True,
            "allow_merge_commit": True,
            "allow_rebase_merge": True,
            "delete_branch_on_merge": False,
            "allow_auto_merge": False,
            "squash_merge_commit_title": "COMMIT_OR_PR_TITLE",
            "squash_merge_commit_message": "COMMIT_MESSAGES",
        },
    )
    stubs.answer("GET", "orgs/example-org", {"plan": {"name": "free"}})
    stubs.answer("GET", f"repos/{REPO}/actions/permissions/workflow", {"default_workflow_permissions": "write"})
    stubs.not_found("GET", f"repos/{REPO}/vulnerability-alerts")
    stubs.answer("GET", f"repos/{REPO}/rulesets", [])
    result = run(stubs, "configure-repository.sh")
    assert result.returncode == 0, result.stderr
    for reason in ("secret scanning and push protection", "private vulnerability reporting", "GitHub Pages"):
        assert f"skipped: {reason} (" in result.stdout, f"{reason} is skipped with a reason"
    assert "changed: allow_merge_commit true -> false" in result.stdout, "drift is reported"
    calls = stubs.calls()
    assert not any("security_and_analysis" in c for c in calls), "no paid security settings are sent"
    assert not any("pages" in c for c in calls), "Pages is not touched"
    assert not any("private-vulnerability-reporting" in c for c in calls), "reporting is not touched"
    assert any(c.startswith(f"gh api --method PATCH repos/{REPO}") for c in calls), "merge settings are applied"
