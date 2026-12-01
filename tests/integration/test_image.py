"""Image-only tests: user, labels, hardened run, absent tooling, health check and graceful stop."""

import json
import os
import re
import subprocess
import time
import uuid
from collections.abc import Iterator

import httpx
import pytest

from tests.support.repository import ROOT
from tests.support.stack import free_port, wait_for

pytestmark = pytest.mark.image

LABELS = ("title", "description", "version", "revision", "created", "source", "licenses")
HARDENED = ["--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]


def docker(*args: str, check: bool = True) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True, check=False, timeout=120)
    if check and result.returncode != 0:
        raise AssertionError(f"docker {' '.join(args)} failed: {result.stderr}")
    return result.stdout.strip()


@pytest.fixture(scope="module")
def image() -> str:
    image_id = os.environ.get("IMAGE_ID")
    if not image_id:
        pytest.fail("IMAGE_ID is required for the image tests")
    return image_id


@pytest.fixture
def run(image: str) -> Iterator[list[str]]:
    """Start containers of the image; every one is removed after the test."""
    names: list[str] = []
    yield names
    for name in names:
        docker("rm", "--force", name, check=False)


def start(image: str, names: list[str], *options: str) -> tuple[str, int]:
    name = f"image-test-{uuid.uuid4().hex[:8]}"
    port = free_port()
    names.append(name)
    docker(
        "run", "--detach", "--name", name, "--publish", f"127.0.0.1:{port}:8080",
        "--env", "AUTH_ENABLED=false", *options, image,
    )  # fmt: skip
    return name, port


def python_in(image: str, code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "run", "--rm", "--entrypoint", "python", image, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_should_run_as_user_65534(image: str) -> None:
    assert docker("image", "inspect", "--format", "{{.Config.User}}", image) == "65534:65534", "non-root user"


def test_should_carry_the_oci_labels(image: str) -> None:
    labels = json.loads(docker("image", "inspect", "--format", "{{json .Config.Labels}}", image))
    for name in LABELS:
        assert labels.get(f"org.opencontainers.image.{name}"), f"org.opencontainers.image.{name} is set"
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False)
    if head.returncode == 0:
        assert labels["org.opencontainers.image.revision"] == head.stdout.strip(), "revision is the commit SHA"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", labels["org.opencontainers.image.created"]), "UTC"


def test_should_serve_hardened_as_65534(image: str, run: list[str]) -> None:
    name, port = start(image, run, *HARDENED)
    wait_for(f"http://127.0.0.1:{port}/health/liveness")
    uid = docker("exec", name, "python", "-c", "print(open('/proc/1/status').read().split('Uid:')[1].split()[0])")
    assert uid == "65534", "the process runs with UID 65534"
    health = httpx.get(f"http://127.0.0.1:{port}/health").json()
    labels = json.loads(docker("image", "inspect", "--format", "{{json .Config.Labels}}", image))
    assert health["metadata"]["buildSha"] == labels["org.opencontainers.image.revision"], "the image's commit"
    assert health["version"] == labels["org.opencontainers.image.version"], "the image's version"


def test_should_ship_no_build_tooling_or_env_files(image: str) -> None:
    assert python_in(image, "import shutil, sys; sys.exit(shutil.which('uv') is not None)").returncode == 0, "no uv"
    no_pytest = "import importlib.util, sys; sys.exit(importlib.util.find_spec('pytest') is not None)"
    assert python_in(image, no_pytest).returncode == 0, "pytest cannot be imported"
    walk = (
        "import os, sys\n"
        "found = [os.path.join(r, '.env') for r, ds, fs in os.walk('/') if '.env' in fs]\n"
        "for skip in ('/proc', '/sys', '/dev'):\n"
        "    found = [f for f in found if not f.startswith(skip)]\n"
        "print(found); sys.exit(bool(found))"
    )
    result = python_in(image, walk)
    assert result.returncode == 0, f"no .env file in the image: {result.stdout}"


def test_should_become_healthy_within_30_seconds(image: str, run: list[str]) -> None:
    name, _ = start(image, run, *HARDENED)
    deadline = time.monotonic() + 30
    status = ""
    while time.monotonic() < deadline:
        status = docker("inspect", "--format", "{{.State.Health.Status}}", name)
        if status == "healthy":
            break
        time.sleep(1)
    assert status == "healthy", f"the container reported {status}"


@pytest.mark.parametrize("init", [False, True], ids=["pid-1", "under-init"])
def test_should_exit_0_on_docker_stop(image: str, run: list[str], init: bool) -> None:
    name, port = start(image, run, *(["--init"] if init else []))
    wait_for(f"http://127.0.0.1:{port}/health/liveness")
    docker("stop", "--time", "20", name)
    assert docker("inspect", "--format", "{{.State.ExitCode}}", name) == "0", "a graceful stop exits 0"
