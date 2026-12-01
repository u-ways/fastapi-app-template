"""Tests for scripts/bootstrap.py against temporary copies of the template, with uv and gh stubbed."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.support.repository import ROOT, is_template

pytestmark = pytest.mark.skipif(not is_template(), reason="the bootstrap exists only in the template")

MANIFEST = json.loads((ROOT / ".github" / "template" / "bootstrap.json").read_text()) if is_template() else {}
SPECIAL = 'Billing: invoices # and `credits` {{ "quoted" }}'
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]


def source_files() -> list[str]:
    output = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [p for p in output.split("\0") if p and (ROOT / p).is_file()]


@pytest.fixture(scope="module")
def pristine(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of the template's files, made once per module."""
    target = tmp_path_factory.mktemp("pristine") / "repo"
    for name in source_files():
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, destination)
    return target


@pytest.fixture
def tree(pristine: Path, tmp_path: Path) -> Path:
    copy = tmp_path / "repo"
    shutil.copytree(pristine, copy)
    return copy


@pytest.fixture
def tools(tmp_path: Path) -> Path:
    """A PATH with recording `uv` and `gh` stubs; `uv run --locked python` runs this environment's Python."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls"
    log.touch()
    (bin_dir / "uv").write_text(
        "#!/usr/bin/env bash\n"
        f'echo "uv $*" >> "{log}"\n'
        f'echo "${{GH_TOKEN-unset}} ${{GITHUB_TOKEN-unset}}" >> "{tmp_path}/tokens"\n'
        'if [ "$1 $2 $3" = "run --locked python" ]; then shift 3; '
        f'PYTHONPATH="$PWD/src" exec "{sys.executable}" "$@"; fi\n'
        "exit 0\n"
    )
    (bin_dir / "gh").write_text(f'#!/usr/bin/env bash\necho "gh $*" >> "{log}"\ncat > "{tmp_path}/payload.json"\n')
    for stub in ("uv", "gh"):
        (bin_dir / stub).chmod(0o755)
    for tool in ("git", "bash", "env", "cat"):
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    return bin_dir


def bootstrap(
    tree: Path, tools: Path | None, *args: str, script: Path | None = None, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    path = str(tools) if tools else "/nonexistent"
    return subprocess.run(
        [sys.executable, str(script or tree / "scripts" / "bootstrap.py"), *args],
        cwd=tree,
        env={"PATH": path, "HOME": str(tree), **(env or {})},
        capture_output=True,
        text=True,
        check=False,
    )


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def calls(tools: Path) -> list[str]:
    return (tools.parent / "calls").read_text().splitlines()


# --- 12.2: inputs, normalisation, dry run and the absent manifest -----------------------------------


def test_should_normalise_the_app_name(tree: Path, tools: Path) -> None:
    result = bootstrap(tree, tools, "name=Billing_API", "owner=example-org", "dry-run=true")
    assert result.returncode == 0, result.stderr
    assert "for example-org/Billing_API (app billing-api)" in result.stdout, "the slug stays, the app is normalised"


@pytest.mark.parametrize(
    ("argument", "message"),
    [
        ("description=line one\nline two", "single line"),
        ("description=" + "x" * 351, "at most 350"),
        ("description=bell\a", "control characters"),
        ("owner=-bad-", "not a GitHub user"),
    ],
)
def test_should_reject_invalid_input_without_changes(tree: Path, tools: Path, argument: str, message: str) -> None:
    before = snapshot(tree)
    values = {"name": "billing-api", "owner": "example-org"}
    key, _, value = argument.partition("=")
    values[key] = value
    result = bootstrap(tree, tools, *(f"{k}={v}" for k, v in values.items()))
    assert result.returncode != 0, "invalid input fails"
    assert message in result.stderr, result.stderr
    assert snapshot(tree) == before, "no file changed"


def test_should_reject_an_app_name_that_is_not_a_dns_label(tree: Path, tools: Path) -> None:
    result = bootstrap(tree, tools, "name=" + "a" * 64, "owner=example-org")
    assert result.returncode != 0, "64 characters is too long"
    assert "DNS label" in result.stderr, result.stderr


def test_should_default_an_empty_description(tree: Path, tools: Path) -> None:
    result = bootstrap(tree, tools, "name=billing-api", "owner=example-org", "description=")
    assert result.returncode == 0, result.stderr
    project = tomllib.loads((tree / "pyproject.toml").read_text())["project"]
    assert project["description"] == "billing-api service", "an empty description becomes '<app> service'"
    everything = b"".join(snapshot(tree).values()).decode(errors="ignore")
    assert MANIFEST["template_description"] not in everything, "the template description appears nowhere"


def test_should_change_nothing_in_a_dry_run(tree: Path, tools: Path) -> None:
    before = snapshot(tree)
    result = bootstrap(tree, tools, "name=billing-api", "owner=example-org", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "write  pyproject.toml" in result.stdout, "the plan lists the edits"
    assert "delete scripts/bootstrap.py" in result.stdout, "the plan lists the deletions"
    assert snapshot(tree) == before, "a dry run writes nothing"
    assert calls(tools) == [], "a dry run runs no post-steps"


def test_should_do_nothing_without_the_manifest(tree: Path, tools: Path) -> None:
    (tree / ".github" / "template" / "bootstrap.json").unlink()
    before = snapshot(tree)
    result = bootstrap(tree, tools, "name=billing-api", "owner=example-org")
    assert result.returncode == 0, result.stderr
    assert "nothing to do" in result.stdout, "an absent manifest means already bootstrapped"
    assert snapshot(tree) == before, "nothing changed"


# --- 12.3: replacements, escaping, blocks, CODEOWNERS and LICENSE -----------------------------------


def test_should_rewrite_urls_and_keep_the_shared_workflow(tree: Path, tools: Path) -> None:
    result = bootstrap(tree, tools, "name=Billing_API", "owner=Example-Org", "description=Billing API")
    assert result.returncode == 0, result.stderr
    openapi_doc = (tree / "docs" / "OPENAPI.md").read_text()
    assert "https://example-org.github.io/Billing_API/" in openapi_doc, "Pages URL"
    assert "u-ways.github.io" not in openapi_doc, "no link to the template's Pages site"
    image_doc = (tree / "docs" / "IMAGE.md").read_text()
    assert "billing-api:DEV-SNAPSHOT" in image_doc, "local image names use the app name"
    assert 'Repository = "https://github.com/Example-Org/Billing_API"' in (tree / "pyproject.toml").read_text()
    assert "u-ways/oss-security-workflows" in (tree / ".github" / "workflows" / "CI.yml").read_text(), "kept"
    assert "Example-Org/Billing_API/security" in (tree / ".github" / "ISSUE_TEMPLATE" / "config.yml").read_text()


def test_should_escape_a_description_with_special_characters(tree: Path, tools: Path) -> None:
    result = bootstrap(tree, tools, "name=billing-api", "owner=example-org", f"description={SPECIAL}")
    assert result.returncode == 0, result.stderr
    assert tomllib.loads((tree / "pyproject.toml").read_text())["project"]["description"] == SPECIAL, "reads back"
    for path in [*tree.rglob("*.yml"), *tree.rglob("*.yaml")]:
        yaml.safe_load(path.read_text())
    for path in tree.rglob("*.toml"):
        tomllib.loads(path.read_text())
    listing = subprocess.run(["just", "--list"], cwd=tree, capture_output=True, text=True, check=False)
    assert listing.returncode == 0, listing.stderr
    assert SPECIAL in (tree / "README.md").read_text(), "the README overview holds the description"


def test_should_strip_blocks_and_rewrite_owners(tree: Path, tools: Path) -> None:
    result = bootstrap(tree, tools, "name=billing-api", "owner=example-org", "code-owner=alice")
    assert result.returncode == 0, result.stderr
    assert "* @alice" in (tree / ".github" / "CODEOWNERS").read_text(), "CODEOWNERS names the code owner"
    assert "bootstrap-template" not in (tree / "justfile").read_text(), "the template-only recipe is gone"
    assert "template-only" not in (tree / "AGENTS.md").read_text(), "template-only blocks are stripped"
    licence = (tree / "LICENSE").read_text()
    assert "Copyright (c) 2024-2026 u-ways" in licence, "the template's copyright line stays"
    assert "example-org" in licence.split("Copyright (c) 2024-2026 u-ways", 1)[1], "the owner's line is added"
    assert (tree / ".project-version").read_text() == "0.1.0", "the version restarts at 0.1.0"


# --- 12.4: README, deletions, post-steps, leftovers and re-runs -------------------------------------


def test_should_render_the_readme_and_delete_template_files(tree: Path, tools: Path) -> None:
    result = bootstrap(tree, tools, "name=sample-service", "owner=example-org", "description=Sample service")
    assert result.returncode == 0, result.stderr
    readme = (tree / "README.md").read_text()
    assert readme.startswith("# sample-service\n"), "the title is the repository name"
    assert "example-org/sample-service/actions/workflows/CI.yml/badge.svg" in readme, "the CI badge"
    for path in MANIFEST["delete"]:
        assert not (tree / path).exists(), f"{path} is deleted"
    assert (tree / "docs" / "TEMPLATE.md").exists(), "the customisation checklist stays"


def test_should_run_the_post_steps_in_order(tree: Path, tools: Path) -> None:
    result = bootstrap(tree, tools, "name=billing-api", "owner=example-org")
    assert result.returncode == 0, result.stderr
    assert calls(tools) == ["uv run --locked python scripts/openapi.py export", "uv lock --check"], "in order"
    document = json.loads((tree / "docs" / "api" / "openapi.json").read_text())
    assert document["info"]["title"] == "billing-api", "the export carries the new title"


def test_should_fail_before_any_change_without_uv(tree: Path) -> None:
    before = snapshot(tree)
    bin_dir = tree.parent / "only-git"
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(shutil.which("git") or "/usr/bin/git")
    result = bootstrap(tree, bin_dir, "name=billing-api", "owner=example-org")
    assert result.returncode != 0, "uv is required"
    assert "uv is required" in result.stderr, result.stderr
    assert snapshot(tree) == before, "nothing changed before the failure"


def test_should_report_unknown_files_naming_the_template(tree: Path, tools: Path) -> None:
    (tree / "notes.txt").write_text("first line\nsee fastapi-app-template for details\n")
    before = snapshot(tree)
    result = bootstrap(tree, tools, "name=billing-api", "owner=example-org")
    assert result.returncode != 0, "a leftover fails the bootstrap"
    assert "notes.txt:2:" in result.stderr, "the file and line are named"
    assert snapshot(tree) == before, "the leftover is found before any file changes, so a re-run is possible"
    assert calls(tools) == [], "no post-step ran"


@pytest.mark.parametrize("owner", ["example-org", "u-ways-e"])
def test_should_report_a_leftover_owner_handle(tree: Path, tools: Path, owner: str) -> None:
    security = tree / "SECURITY.md"
    security.write_text(security.read_text() + "\nQuestions go to @u-ways.\n")
    result = bootstrap(tree, tools, "name=billing-api", f"owner={owner}")
    assert result.returncode != 0, "the owner handle is not allowed there"
    assert "SECURITY.md:" in result.stderr, result.stderr


def test_should_bootstrap_a_repository_of_the_template_owner(tree: Path, tools: Path) -> None:
    owner = MANIFEST["template_owner"]
    result = bootstrap(tree, tools, "name=billing-api", f"owner={owner}")
    assert result.returncode == 0, result.stderr
    assert f"* @{owner}" in (tree / ".github" / "CODEOWNERS").read_text(), "the owner is the code owner"
    assert f'Repository = "https://github.com/{owner}/billing-api"' in (tree / "pyproject.toml").read_text()
    licence = (tree / "LICENSE").read_text()
    assert licence.count(owner) == 1, "the template's copyright line already names the owner"


def test_should_keep_a_name_that_contains_the_template_name(tree: Path, tools: Path) -> None:
    name = MANIFEST["template_name"] + "-demo"
    result = bootstrap(tree, tools, f"name={name}", "owner=example-org")
    assert result.returncode == 0, result.stderr
    assert tomllib.loads((tree / "pyproject.toml").read_text())["project"]["name"] == name, "the project name"
    assert f'Repository = "https://github.com/example-org/{name}"' in (tree / "pyproject.toml").read_text()
    assert f"https://example-org.github.io/{name}/" in (tree / "docs" / "OPENAPI.md").read_text(), "Pages URL"
    everything = b"".join(snapshot(tree).values()).decode(errors="ignore")
    assert f"{name}-demo" not in everything, "the new name is never replaced a second time"


def test_should_keep_tokens_from_the_post_steps(tree: Path, tools: Path) -> None:
    env = {"GH_TOKEN": "secret-token", "GITHUB_TOKEN": "secret-token"}
    result = bootstrap(tree, tools, "name=billing-api", "owner=example-org", env=env)
    assert result.returncode == 0, result.stderr
    assert (tools.parent / "tokens").read_text().splitlines() == ["unset unset"] * 2, "no post-step sees a token"


def test_should_change_nothing_on_a_second_run(tree: Path, tools: Path) -> None:
    # The first run deletes the script, so the second run uses a copy kept outside the tree.
    kept = shutil.copy(tree / "scripts" / "bootstrap.py", tree.parent / "bootstrap.py")
    assert bootstrap(tree, tools, "name=billing-api", "owner=example-org").returncode == 0, "first run"
    after_first = snapshot(tree)
    second = bootstrap(tree, tools, "name=billing-api", "owner=example-org", script=Path(kept))
    assert second.returncode == 0, second.stderr
    assert "nothing to do" in second.stdout, "the second run is a no-op"
    assert snapshot(tree) == after_first, "nothing changed"


# --- 12.5: committing through the GraphQL API --------------------------------------------------------


def test_should_build_the_commit_payload(tree: Path, tools: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tree, check=True)
    subprocess.run([*GIT, "add", "-A"], cwd=tree, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "initial"], cwd=tree, check=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tree, capture_output=True, text=True).stdout.strip()
    env = {"GITHUB_SHA": head, "GITHUB_REPOSITORY": "example-org/billing-api", "GITHUB_REF_NAME": "main"}
    result = bootstrap(tree, tools, "name=billing-api", "owner=example-org", "--commit-to-github", env=env)
    assert result.returncode == 0, result.stderr
    assert "gh api graphql --input -" in calls(tools), "the mutation goes through gh"
    payload: dict[str, Any] = json.loads((tools.parent / "payload.json").read_text())
    change = payload["variables"]["input"]
    assert change["expectedHeadOid"] == head, "a moved head makes the commit fail"
    assert change["branch"] == {"repositoryNameWithOwner": "example-org/billing-api", "branchName": "main"}
    assert change["message"]["headline"] == "chore: bootstrap from " + MANIFEST["template_name"], "the headline"
    added = {a["path"]: base64.b64decode(a["contents"]).decode() for a in change["fileChanges"]["additions"]}
    deleted = {d["path"] for d in change["fileChanges"]["deletions"]}
    assert added["pyproject.toml"] == (tree / "pyproject.toml").read_text(), "additions carry the new contents"
    assert ".github/workflows/BOOTSTRAP.yml" in deleted, "the template workflows are deleted"
    assert not any(path.startswith(".github/workflows/") for path in added), "no workflow file is written"


def test_should_require_the_head_sha_to_commit(tree: Path, tools: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
    env = {k: v for k, v in os.environ.items() if k == "NOTHING"}
    result = bootstrap(tree, tools, "name=billing-api", "owner=example-org", "commit-to-github=true", env=env)
    assert result.returncode != 0, "GITHUB_SHA is required"
    assert "GITHUB_SHA" in result.stderr, result.stderr
