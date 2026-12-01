"""Tests for the version-controlled git hooks in .githooks/, run in throwaway repositories."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support.repository import ROOT

GIT = ["git", "-c", "user.name=hook-test", "-c", "user.email=hook-test@example.invalid", "-c", "commit.gpgsign=false"]


def make_repository(tmp_path: Path, uv_on_path: bool = True) -> tuple[Path, dict[str, str]]:
    """Create a repository using the hooks, with a uv stub that runs ruff from this environment."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "check-commit-message.sh", repo / "scripts")
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "core.hooksPath", str(ROOT / ".githooks")], check=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("git", "bash", "tr", "dirname", "timeout", "env"):
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    if uv_on_path:
        stub = bin_dir / "uv"
        # `uv run --locked ruff ...` becomes `ruff ...` from the already-synced environment.
        stub.write_text(f'#!/usr/bin/env bash\nshift 2\nexec "{Path(sys.executable).parent}/$@"\n')
        stub.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("CI", "SKIP_GIT_HOOKS", "GIT_DIR")}
    env["PATH"] = str(bin_dir)
    return repo, env


def commit(repo: Path, env: dict[str, str], message: str = "feat: add a file") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*GIT, "-C", str(repo), "commit", "-q", "-m", message], env=env, capture_output=True, text=True, check=False
    )


def stage(repo: Path, env: dict[str, str], name: str, content: str) -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    subprocess.run([*GIT, "-C", str(repo), "add", name], env=env, check=True)


def test_should_reject_an_unformatted_python_file_with_the_fix(tmp_path: Path) -> None:
    repo, env = make_repository(tmp_path)
    stage(repo, env, "src/bad.py", "x = {  'a':1 }\n")
    result = commit(repo, env)
    assert result.returncode != 0, "the commit should be rejected"
    assert "just format-code" in result.stderr, "the hook should print the fix"
    assert "git add" in result.stderr, "the hook should tell the contributor to re-stage"


def test_should_skip_the_formatter_when_only_markdown_is_staged(tmp_path: Path) -> None:
    repo, env = make_repository(tmp_path)
    stage(repo, env, "src/bad.py", "x = {  'a':1 }\n")
    subprocess.run([*GIT, "-C", str(repo), "reset", "-q"], env=env, check=True)
    stage(repo, env, "notes.md", "# notes\n")
    result = commit(repo, env, "docs: add notes")
    assert result.returncode == 0, result.stderr


def test_should_skip_every_check_with_skip_git_hooks(tmp_path: Path) -> None:
    repo, env = make_repository(tmp_path)
    stage(repo, env, "src/bad.py", "x = {  'a':1 }\n")
    result = commit(repo, {**env, "SKIP_GIT_HOOKS": "1"}, "not conventional")
    assert result.returncode == 0, result.stderr


def test_should_warn_and_allow_the_commit_without_uv(tmp_path: Path) -> None:
    repo, env = make_repository(tmp_path, uv_on_path=False)
    stage(repo, env, "src/bad.py", "x = {  'a':1 }\n")
    result = commit(repo, env)
    assert result.returncode == 0, result.stderr
    assert "warning: uv not found" in result.stderr, "the hook should warn that the check was skipped"


@pytest.mark.parametrize("message", ["Added stuff", "wip"])
def test_should_reject_a_non_conventional_message(tmp_path: Path, message: str) -> None:
    repo, env = make_repository(tmp_path)
    stage(repo, env, "notes.md", "# notes\n")
    result = commit(repo, env, message)
    assert result.returncode != 0, f"{message!r} should be rejected by commit-msg"


@pytest.mark.parametrize("message", ["fixup! feat: earlier", "squash! feat: earlier", "Merge branch 'x'"])
def test_should_skip_generated_messages(tmp_path: Path, message: str) -> None:
    repo, env = make_repository(tmp_path)
    stage(repo, env, "notes.md", "# notes\n")
    result = commit(repo, env, message)
    assert result.returncode == 0, result.stderr
