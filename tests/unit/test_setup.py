"""Tests for `just setup` with stubbed tools on PATH, so no network or container runtime is used."""

import shutil
import subprocess
from pathlib import Path

from tests.support.repository import ROOT


def run_setup(tmp_path: Path, uv_version: str, with_docker: bool) -> subprocess.CompletedProcess[str]:
    """Run `just setup` in a copy of the justfile with a recording uv stub and no real container runtime."""
    work = tmp_path / "work"
    work.mkdir()
    for name in ("justfile", "Dockerfile"):
        if (ROOT / name).exists():
            shutil.copy(ROOT / name, work / name)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("bash", "git", "awk", "sed", "just", "env", "cat", "grep", "head", "tr"):
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    log = tmp_path / "uv.log"
    stub = bin_dir / "uv"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        f'echo "$*" >> "{log}"\n'
        f'if [ "$1" = "--version" ]; then echo "uv {uv_version}"; fi\n'
        'if [ "$1" = "run" ] && [ "$4" = "-V" ]; then echo "Python 3.15.2"; fi\n'
        "exit 0\n"
    )
    stub.chmod(0o755)
    if with_docker:
        (bin_dir / "docker").symlink_to(shutil.which("true") or "/bin/true")
    return subprocess.run(
        ["just", "setup"], cwd=work, env={"PATH": str(bin_dir), "HOME": str(tmp_path)}, capture_output=True, text=True
    )


def test_should_refuse_an_outdated_uv(tmp_path: Path) -> None:
    result = run_setup(tmp_path, "0.12.6", with_docker=True)
    assert result.returncode != 0, "uv 0.12.6 is older than the pinned minor"
    assert "uv self update" in result.stderr, "setup should tell the contributor how to update uv"


def test_should_warn_without_a_container_runtime(tmp_path: Path) -> None:
    result = run_setup(tmp_path, "0.13.10", with_docker=False)
    assert result.returncode == 0, result.stderr
    assert "no docker or podman" in result.stderr, "setup should warn about the container runtime"
    assert "build-image" in result.stderr, "the warning should name the recipes that need one"
    calls = (tmp_path / "uv.log").read_text()
    assert "python install" in calls, "setup installs Python through uv"
    assert "sync --locked" in calls, "setup syncs the locked dependencies"
