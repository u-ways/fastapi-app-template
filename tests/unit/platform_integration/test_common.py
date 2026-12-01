"""Tests for the shared helpers of the platform recipes."""

import subprocess
from pathlib import Path

import pytest
from scripts.platform_integration import common

from tests.support.repository import ROOT

CATALOG = """\
apiVersion: backstage.io/v1alpha1
kind: Component
metadata:
  name: orders-api
  annotations:
    github.com/project-slug: Example-Org/Orders-API
spec:
  type: service
  lifecycle: experimental
  owner: group:default/payments
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "catalog-info.yaml").write_text(CATALOG)
    return tmp_path


def test_should_read_the_app_name_and_slug(repo: Path) -> None:
    assert common.app_name(repo) == "orders-api", "metadata.name is the app name"
    assert common.project_slug(repo) == "Example-Org/Orders-API", "the slug is kept as written"


def test_should_lower_case_the_image_repository(repo: Path) -> None:
    assert common.image_repository(repo) == "ghcr.io/example-org/orders-api", "registry paths are lower case"


def test_should_read_this_repository_identity() -> None:
    name = common.app_name(ROOT)
    assert common.image_repository(ROOT).endswith("/" + name), "the image is named after the app"


def test_should_fail_without_a_catalogue_entity(tmp_path: Path) -> None:
    with pytest.raises(common.PlatformError, match=r"catalog-info\.yaml is missing"):
        common.app_name(tmp_path)


def test_should_fail_without_a_project_slug(tmp_path: Path) -> None:
    (tmp_path / "catalog-info.yaml").write_text("metadata:\n  name: orders-api\n")
    with pytest.raises(common.PlatformError, match=r"github\.com/project-slug"):
        common.project_slug(tmp_path)


def test_should_accept_a_full_sha() -> None:
    sha = "8b514a1cb3540a0f4c4cbf2bd2e0dbf1c3b0a7e1"
    assert common.check_sha(sha) == sha, "a full SHA passes"


@pytest.mark.parametrize(
    "sha",
    [
        "8b514a1cb354",
        "8B514A1CB3540A0F4C4CBF2BD2E0DBF1C3B0A7E1",
        "8b514a1cb3540a0f4c4cbf2bd2e0dbf1c3b0a7e1\n",
        "",
        "latest",
    ],
)
def test_should_refuse_anything_but_a_full_sha(sha: str) -> None:
    with pytest.raises(common.PlatformError, match="full 40-character"):
        common.check_sha(sha)


def test_should_read_head_from_git(tmp_path: Path) -> None:
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "init", "--quiet"], cwd=tmp_path, check=True)
    subprocess.run([*git, "commit", "--quiet", "--allow-empty", "-m", "x"], cwd=tmp_path, check=True)
    expected = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout
    assert common.head_sha(tmp_path) == expected.strip(), "HEAD's full SHA"


def test_should_fail_outside_a_git_repository(tmp_path: Path) -> None:
    with pytest.raises(common.PlatformError, match="sha="):
        common.head_sha(tmp_path)


def test_should_parse_key_value_words() -> None:
    values = common.parse_arguments(["team=payments", "owners=alice bob"], ("team", "owners"))
    assert values == {"team": "payments", "owners": "alice bob"}, "values may contain spaces and '='"
    assert common.parse_arguments(["image=a=b"], ("image",)) == {"image": "a=b"}, "split at the first '='"


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["payments"], "expected key=value, got 'payments'"),
        (["=payments"], "expected key=value, got '=payments'"),
        (["team=a", "team=b"], "duplicate key 'team'"),
        (["colour=red"], "unknown key 'colour'"),
    ],
)
def test_should_refuse_bad_arguments_with_exit_2_and_the_accepted_keys(argv: list[str], message: str) -> None:
    with pytest.raises(common.PlatformError) as raised:
        common.parse_arguments(argv, ("team", "owners"))
    assert message in str(raised.value), f"the problem is named: {raised.value}"
    assert "accepted keys: team, owners" in str(raised.value), "the accepted keys are listed"
    assert raised.value.code == 2, "a usage error exits 2"


def test_should_require_keys() -> None:
    with pytest.raises(common.PlatformError, match="sha=<value> is required") as raised:
        common.require({"sha": " "}, "sha")
    assert raised.value.code == 2, "a missing key is a usage error"


def test_should_read_tool_settings_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCC_IMAGE", "example.org/occ:1@sha256:" + "0" * 64)
    assert common.tool("OCC_IMAGE").startswith("example.org/occ:1"), "the recipe's value is used"
    monkeypatch.delenv("OCC_IMAGE")
    with pytest.raises(common.PlatformError, match="just recipe"):
        common.tool("OCC_IMAGE")


def test_should_run_as_the_calling_user() -> None:
    uid, gid = common.container_user().split(":")
    assert uid.isdigit(), "a numeric user id"
    assert gid.isdigit(), "a numeric group id"


def test_should_exit_with_the_error_code(capsys: pytest.CaptureFixture[str]) -> None:
    def failing(argv: list[str]) -> int:
        raise common.PlatformError("broken", 2)

    with pytest.raises(SystemExit) as raised:
        common.main(failing, [])
    assert raised.value.code == 2, "the error's code"
    assert capsys.readouterr().err == "error: broken\n", "the message goes to stderr"
