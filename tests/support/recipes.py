"""Run the repository's just recipes from tests, with a container runtime that must never be called."""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from tests.support.repository import ROOT


@dataclass
class RecipeRun:
    """The outcome of a recipe run, and whether the stub container runtime was called."""

    returncode: int
    stdout: str
    stderr: str
    runtime_called: bool


def run_recipe(tmp_path: Path, *words: str, cwd: Path = ROOT) -> RecipeRun:
    """Run `just <words>` in `cwd` with CONTAINER_RUNTIME pointing at a stub that records any call."""
    just = shutil.which("just")
    assert just is not None, "just is on PATH (setup-env installs it in CI)"
    marker = tmp_path / "runtime-called"
    stub = tmp_path / "container-runtime"
    stub.write_text(f'#!/usr/bin/env bash\necho "$@" > "{marker}"\nexit 97\n')
    stub.chmod(0o755)
    env = {**os.environ, "CONTAINER_RUNTIME": str(stub)}
    result = subprocess.run(
        [just, "--justfile", str(cwd / "justfile"), "--working-directory", str(cwd), *words],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    return RecipeRun(result.returncode, result.stdout, result.stderr, marker.exists())
