"""Render the platform artefacts with the justfile's pinned tool images, in hardened containers.

Usage (through the recipes, which pass the pins and the container runtime as environment variables):
    python -m scripts.platform_integration.render workload [image=<image reference>]
    python -m scripts.platform_integration.render manifests sha=<40-hex sha> [components=<a,b>] [repository=<repo>]

`workload` converts `workload.yaml` with the pinned OpenChoreo CLI, offline, and prints the Workload.
`manifests` writes a generated overlay to build/render/ (the base, the named components, the image
`<repository>:<sha>` and the `commit-sha` annotation) and prints what the pinned kustomize builds from it.
"""

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import IO, Any

import yaml

from scripts.platform_integration import common

BASE = Path("deploy/kubernetes/base")
COMPONENTS = Path("deploy/kubernetes/components")
RENDER = Path("build/render")
# A lower-case image repository without tag or digest: registry[:port]/path.
REPOSITORY = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*(?::[0-9]+)?(?:/[a-z0-9]+(?:[._-]+[a-z0-9]+)*)*$")

# A tmpfs inside the tool container (occ and promtool write there), never a host path.
CONTAINER_TMP = "/tmp"  # noqa: S108
IMAGE_REFERENCE = re.compile(
    r"^[a-z0-9]+(?:[._-][a-z0-9]+)*(?::[0-9]+)?(?:/[a-z0-9]+(?:[._-]+[a-z0-9]+)*)*"
    r"(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?(?:@sha256:[0-9a-f]{64})?$"
)


def hardened(user: str, *, network: bool = False, tmp: bool = False) -> list[str]:
    """`run` flags shared by every tool container: removed on exit, read-only, unprivileged, as the caller."""
    flags = ["run", "--rm", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "-u", user]
    if not network:
        flags += ["--network", "none"]
    if tmp:
        flags += ["--tmpfs", CONTAINER_TMP]
    return flags


def occ_command(runtime: str, occ_image: str, root: Path, app: str, image: str, user: str) -> list[str]:
    """Convert workload.yaml with occ: no API call is made without --mode, so no network is needed."""
    return [
        runtime,
        *hardened(user, tmp=True),
        "-e",
        f"HOME={CONTAINER_TMP}",
        "-v",
        f"{root}:/work:ro",
        "-w",
        "/work",
        occ_image,
        "workload",
        "create",
        "--descriptor",
        "workload.yaml",
        "-n",
        "default",
        "-p",
        app,
        "-c",
        app,
        "--image",
        image,
    ]


def check_image(image: str) -> str:
    if not IMAGE_REFERENCE.match(image):
        raise common.PlatformError(f"image '{image}' is not an image reference such as ghcr.io/<owner>/<repo>:<sha>")
    return image


def execute(command: list[str], output: IO[str] | None = None) -> int:
    """Run a tool container, showing the command on stderr; stdout goes to `output` (default: ours)."""
    common.say("+ " + " ".join(command))
    sys.stdout.flush()
    return subprocess.run(command, stdout=output, check=False).returncode


def render_workload(root: Path, image: str | None, output: IO[str] | None = None) -> int:
    """Print the Workload that workload.yaml converts to, for `image` (default: the image of HEAD)."""
    app = common.app_name(root)
    reference = check_image(image) if image else f"{common.image_repository(root)}:{common.head_sha(root)}"
    command = occ_command(
        common.tool("CONTAINER_RUNTIME"), common.tool("OCC_IMAGE"), root, app, reference, common.container_user()
    )
    return execute(command, output)


def available_components(root: Path) -> list[str]:
    """The kustomize components under deploy/kubernetes/components/, by directory name."""
    directory = root / COMPONENTS
    return sorted(p.parent.name for p in directory.glob("*/kustomization.yaml")) if directory.is_dir() else []


def check_components(text: str, root: Path) -> list[str]:
    """Split a comma-separated component list and refuse names that are not components."""
    names = list(dict.fromkeys(name.strip() for name in text.split(",") if name.strip()))
    available = available_components(root)
    unknown = [name for name in names if name not in available]
    if unknown:
        raise common.PlatformError(
            f"unknown component {', '.join(unknown)}; available components: {', '.join(available) or 'none'}"
        )
    return names


def check_repository(repository: str) -> str:
    if not REPOSITORY.match(repository):
        raise common.PlatformError(
            f"repository '{repository}' must be a lower-case image repository without a tag or digest, "
            "such as registry.example.org/team/orders-api"
        )
    return repository


def overlay(
    root: Path, directory: Path, sha: str, components: list[str], repository: str, name_prefix: str = ""
) -> dict[str, Any]:
    """The generated kustomization: the base, the components, the image and the commit-sha annotation."""

    def relative(target: Path) -> str:
        return Path(os.path.relpath(root / target, root / directory)).as_posix()

    document: dict[str, Any] = {
        "apiVersion": "kustomize.config.k8s.io/v1beta1",
        "kind": "Kustomization",
        "resources": [relative(BASE)],
    }
    if components:
        document["components"] = [relative(COMPONENTS / name) for name in components]
    if name_prefix:
        document["namePrefix"] = name_prefix
    document["images"] = [{"name": "app-image", "newName": repository, "newTag": sha}]
    document["commonAnnotations"] = {"commit-sha": sha}
    return document


def write_overlay(root: Path, directory: Path, document: dict[str, Any]) -> None:
    target = root / directory
    target.mkdir(parents=True, exist_ok=True)
    header = "# Generated by `just render-manifests`; do not edit.\n"
    text = header + yaml.safe_dump(document, sort_keys=False, default_flow_style=False)
    (target / "kustomization.yaml").write_text(text, encoding="utf-8")


def kustomize_command(runtime: str, kustomize_image: str, root: Path, directory: Path, user: str) -> list[str]:
    """Build an overlay with kustomize: offline, read-only, the repository mounted read-only."""
    return [
        runtime,
        *hardened(user),
        "-v",
        f"{root}:/work:ro",
        kustomize_image,
        "build",
        f"/work/{directory.as_posix()}",
    ]


def render_manifests(
    root: Path,
    values: dict[str, str],
    output: IO[str] | None = None,
    directory: Path = RENDER,
    name_prefix: str = "",
) -> int:
    """Validate the arguments, write the overlay and print the kustomize build of it."""
    common.require(values, "sha")
    sha = common.check_sha(values["sha"].strip())
    components = check_components(values.get("components", ""), root)
    repository = check_repository(values["repository"].strip()) if values.get("repository") else None
    document = overlay(root, directory, sha, components, repository or common.image_repository(root), name_prefix)
    write_overlay(root, directory, document)
    runtime, image = common.tool("CONTAINER_RUNTIME"), common.tool("KUSTOMIZE_IMAGE")
    return execute(kustomize_command(runtime, image, root, directory, common.container_user()), output)


def run(argv: list[str]) -> int:
    usage = "usage: render workload [image=<ref>] | render manifests sha=<sha> [components=<a,b>] [repository=<repo>]"
    if not argv or argv[0] not in ("workload", "manifests"):
        raise common.PlatformError(usage, common.USAGE_ERROR)
    command, arguments = argv[0], argv[1:]
    if command == "workload":
        values = common.parse_arguments(arguments, ("image",))
        return render_workload(common.ROOT, values.get("image"))
    values = common.parse_arguments(arguments, ("sha", "components", "repository"))
    return render_manifests(common.ROOT, values)


if __name__ == "__main__":
    common.main(run, sys.argv[1:])
