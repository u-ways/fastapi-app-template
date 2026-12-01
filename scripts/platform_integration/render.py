"""Render the platform artefacts with the justfile's pinned tool images, in hardened containers.

Usage (through the recipes, which pass the pins and the container runtime as environment variables):
    python -m scripts.platform_integration.render workload [image=<image reference>]

`workload` converts `workload.yaml` with the pinned OpenChoreo CLI, offline, and prints the Workload.
"""

import re
import subprocess
import sys
from pathlib import Path
from typing import IO

from scripts.platform_integration import common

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


def run(argv: list[str]) -> int:
    if not argv or argv[0] not in ("workload",):
        raise common.PlatformError("usage: render workload [image=<ref>]", common.USAGE_ERROR)
    command, arguments = argv[0], argv[1:]
    if command == "workload":
        values = common.parse_arguments(arguments, ("image",))
        return render_workload(common.ROOT, values.get("image"))
    return common.USAGE_ERROR


if __name__ == "__main__":
    common.main(run, sys.argv[1:])
