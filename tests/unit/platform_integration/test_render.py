"""Tests for scripts/platform_integration/render.py: container commands and recipe arguments, no containers."""

from pathlib import Path
from typing import IO

import pytest
import yaml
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


# --- manifests ----------------------------------------------------------------------------------------


@pytest.fixture
def kustomize(monkeypatch: pytest.MonkeyPatch, captured: list[list[str]]) -> list[list[str]]:
    monkeypatch.setenv("KUSTOMIZE_IMAGE", PIN)
    return captured


def copy_repository(tmp_path: Path) -> Path:
    """A minimal repository: catalogue entity and the component directories, for overlay tests."""
    root = tmp_path / "repo"
    (root / "deploy" / "kubernetes" / "base").mkdir(parents=True)
    for name in ("canary", "monitoring"):
        (root / "deploy" / "kubernetes" / "components" / name).mkdir(parents=True)
        (root / "deploy" / "kubernetes" / "components" / name / "kustomization.yaml").write_text("kind: Component\n")
    (root / "catalog-info.yaml").write_text(
        "metadata:\n  name: orders-api\n  annotations:\n    github.com/project-slug: Example-Org/Orders-API\n"
    )
    return root


def test_should_generate_the_overlay(tmp_path: Path, kustomize: list[list[str]]) -> None:
    root = copy_repository(tmp_path)
    assert render.render_manifests(root, {"sha": SHA, "components": "monitoring,canary"}) == 0, "renders"
    written = yaml.safe_load((root / "build" / "render" / "kustomization.yaml").read_text())
    assert written == {
        "apiVersion": "kustomize.config.k8s.io/v1beta1",
        "kind": "Kustomization",
        "resources": ["../../deploy/kubernetes/base"],
        "components": ["../../deploy/kubernetes/components/monitoring", "../../deploy/kubernetes/components/canary"],
        "images": [{"name": "app-image", "newName": "ghcr.io/example-org/orders-api", "newTag": SHA}],
        "commonAnnotations": {"commit-sha": SHA},
    }, "the overlay names the base, the components, the lower-cased image and the annotation"
    (command,) = kustomize
    assert joined(command).endswith(f"{PIN} build /work/build/render"), "kustomize builds the overlay"


def test_should_render_the_base_alone_by_default(tmp_path: Path, kustomize: list[list[str]]) -> None:
    root = copy_repository(tmp_path)
    render.render_manifests(root, {"sha": SHA})
    written = yaml.safe_load((root / "build" / "render" / "kustomization.yaml").read_text())
    assert "components" not in written, "no component unless asked"


def test_should_use_a_given_repository(tmp_path: Path, kustomize: list[list[str]]) -> None:
    root = copy_repository(tmp_path)
    render.render_manifests(root, {"sha": SHA, "repository": "registry.example.org/team/orders-api"})
    written = yaml.safe_load((root / "build" / "render" / "kustomization.yaml").read_text())
    assert written["images"][0]["newName"] == "registry.example.org/team/orders-api", "the given repository"


def test_should_add_a_name_prefix_in_another_directory(tmp_path: Path, kustomize: list[list[str]]) -> None:
    root = copy_repository(tmp_path)
    render.render_manifests(root, {"sha": SHA}, directory=Path("build/render/prefixed"), name_prefix="demo-")
    written = yaml.safe_load((root / "build" / "render" / "prefixed" / "kustomization.yaml").read_text())
    assert written["namePrefix"] == "demo-", "the prefix"
    assert written["resources"] == ["../../../deploy/kubernetes/base"], "paths are relative to the overlay"


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"sha": "8b514a1cb354"}, "full 40-character"),
        ({}, "sha=<value> is required"),
        ({"sha": SHA, "components": "blue-green"}, "available components: canary, monitoring"),
        ({"sha": SHA, "repository": "registry.example.org/Team/app"}, "lower-case image repository"),
        ({"sha": SHA, "repository": "ghcr.io/example-org/app:1.0"}, "without a tag or digest"),
    ],
)
def test_should_refuse_bad_render_input(
    tmp_path: Path, kustomize: list[list[str]], values: dict[str, str], message: str
) -> None:
    root = copy_repository(tmp_path)
    with pytest.raises(common.PlatformError, match=message):
        render.render_manifests(root, values)
    assert kustomize == [], "no container starts"
    assert not (root / "build").exists(), "nothing is written"


def test_should_run_kustomize_hardened_offline() -> None:
    command = joined(render.kustomize_command("docker", PIN, Path("/repo"), Path("build/render"), "1000:1000"))
    for flag in (*HARDENED, "--network none", "-u 1000:1000", "-v /repo:/work:ro"):
        assert flag in command, f"kustomize runs with {flag}"


def test_should_refuse_a_short_sha_through_the_recipe(tmp_path: Path) -> None:
    result = run_recipe(tmp_path, "render-manifests", "sha=8b514a1cb354")
    assert result.returncode != 0, "a short SHA fails"
    assert "a full 40-character lower-case SHA is required" in result.stderr, result.stderr
    assert not result.runtime_called, "before any container starts"


def test_should_pass_both_keys_through_the_recipe(tmp_path: Path) -> None:
    # sha and components reach the script as separate values: only the component is refused.
    result = run_recipe(tmp_path, "render-manifests", f"sha={SHA}", "components=blue-green")
    assert result.returncode != 0, "an unknown component fails"
    assert "unknown component blue-green; available components: canary, monitoring" in result.stderr, result.stderr
    assert not result.runtime_called, "before any container starts"
