"""Tests for scripts/platform_integration/render.py: container commands and recipe arguments, no containers."""

from pathlib import Path
from typing import IO

import pytest
from scripts.platform_integration import common, render

from tests.support.recipes import run_recipe
from tests.support.repository import ROOT

SHA = "8b514a1cb3540a0f4c4cbf2bd2e0dbf1c3b0a7e1"
PIN = "example.org/tool:v1@sha256:" + "0" * 64
HARDENED = ("--read-only", "--cap-drop ALL", "--security-opt no-new-privileges")


def joined(command: list[str]) -> str:
    return " ".join(command)


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Record the container commands instead of running them."""
    commands: list[list[str]] = []

    def fake(command: list[str], output: IO[str] | None = None) -> int:
        commands.append(command)
        return 0

    monkeypatch.setattr(render, "execute", fake)
    for name in ("CONTAINER_RUNTIME", "OCC_IMAGE"):
        monkeypatch.setenv(name, "docker" if name == "CONTAINER_RUNTIME" else PIN)
    return commands


def test_should_run_occ_hardened_offline_as_the_caller() -> None:
    command = joined(render.occ_command("docker", PIN, Path("/repo"), "orders-api", f"img:{SHA}", "1000:1000"))
    for flag in (*HARDENED, "--network none", "--tmpfs /tmp", "-u 1000:1000", "-v /repo:/work:ro"):
        assert flag in command, f"occ runs with {flag}"
    assert command.endswith(
        f"{PIN} workload create --descriptor workload.yaml -n default -p orders-api -c orders-api --image img:{SHA}"
    ), command


def test_should_render_the_head_image_by_default(captured: list[list[str]]) -> None:
    assert render.render_workload(ROOT, None) == 0, "the render succeeds"
    (command,) = captured
    expected = f"{common.image_repository(ROOT)}:{common.head_sha(ROOT)}"
    assert command[-1] == expected, "the default image is the HEAD image"
    assert command[0] == "docker", "the runtime comes from the recipe"
    assert command[command.index("-u") + 1] == common.container_user(), "the calling user"


def test_should_render_a_given_image(captured: list[list[str]]) -> None:
    render.run(["workload", f"image=ghcr.io/example-org/orders-api:{SHA}"])
    assert captured[0][-1] == f"ghcr.io/example-org/orders-api:{SHA}", "the given image"


@pytest.mark.parametrize("image", ["--help", "ghcr.io/Example/app:1", "a b", "ghcr.io/x/y:"])
def test_should_refuse_a_malformed_image(captured: list[list[str]], image: str) -> None:
    with pytest.raises(common.PlatformError, match="not an image reference"):
        render.run(["workload", f"image={image}"])
    assert captured == [], "no container starts"


def test_should_refuse_an_unknown_subcommand() -> None:
    with pytest.raises(common.PlatformError, match="usage") as raised:
        render.run(["deploy"])
    assert raised.value.code == 2, "a usage error"


def test_should_reject_an_unknown_key_through_the_recipe(tmp_path: Path) -> None:
    # given the real recipe and a container runtime that must not be called
    result = run_recipe(tmp_path, "render-workload", "colour=red")
    # then the parser rejects the key before any container starts
    assert result.returncode == 2, result.stderr
    assert "unknown key 'colour'; accepted keys: image" in result.stderr, result.stderr
    assert not result.runtime_called, "no container runtime was called"


def test_should_execute_with_the_given_output(tmp_path: Path) -> None:
    output = tmp_path / "out.txt"
    with output.open("w") as handle:
        assert render.execute(["bash", "-c", "echo rendered"], handle) == 0, "the command runs"
    assert output.read_text() == "rendered\n", "stdout goes to the output"
