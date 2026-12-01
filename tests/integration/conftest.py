"""Fixtures for the black-box integration tier: `--target=process` (default) or `--target=image`."""

import os
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

# The reaper container would be an extra, unpinned image; every fixture here cleans up after itself.
os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")

from tests.support.stack import Service, Stack


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--target",
        choices=("process", "image"),
        default="process",
        help="run the service as a host process or as a container of IMAGE_ID",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    target = config.getoption("--target")
    for item in items:
        item.add_marker(pytest.mark.integration)
        if target == "process" and item.get_closest_marker("image"):
            item.add_marker(pytest.mark.skip(reason="needs --target=image"))
        if target == "image" and item.get_closest_marker("process_only"):
            item.add_marker(pytest.mark.skip(reason="only meaningful with --target=process"))


@pytest.fixture(scope="session")
def target(pytestconfig: pytest.Config) -> str:
    return str(pytestconfig.getoption("--target"))


@pytest.fixture(scope="session")
def image_id(target: str) -> str | None:
    if target == "image" and not os.environ.get("IMAGE_ID"):
        pytest.fail("--target=image needs IMAGE_ID (run: just build-image test-image)")
    return os.environ.get("IMAGE_ID") if target == "image" else None


@pytest.fixture(scope="session")
def expected_version(image_id: str | None) -> str:
    """The version the service reports: the image's version label, or DEV-SNAPSHOT for a source run."""
    if image_id is None:
        return "DEV-SNAPSHOT"  # the process target drops every inherited BUILD_* variable
    label = '{{index .Config.Labels "org.opencontainers.image.version"}}'
    result = subprocess.run(
        ["docker", "image", "inspect", "--format", label, image_id], capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


@pytest.fixture(scope="session")
def stack(target: str, image_id: str | None, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    """The stub OIDC provider and the stubs (OTLP receiver and slow dependency)."""
    started = Stack(target=target, image_id=image_id, work_dir=tmp_path_factory.mktemp("stack")).start()
    yield started
    started.stop()


@pytest.fixture(scope="session")
def service(stack: Stack) -> Iterator[Service]:
    """The service under test with default settings, shared by the session."""
    running = stack.start_service()
    yield running
    running.kill()


@pytest.fixture
def start_service(stack: Stack) -> Iterator[Callable[..., Service]]:
    """Start an extra service with overridden settings; it is stopped after the test."""
    started: list[Service] = []

    def start(**overrides: str | None) -> Service:
        running = stack.start_service(**overrides)
        started.append(running)
        return running

    yield start
    for running in started:
        running.kill()


@pytest.fixture
def service_logs(service: Service) -> Callable[[], list[dict[str, object]]]:
    """Read the shared service's JSON log lines."""
    return service.logs


@pytest.fixture(scope="session")
def token(stack: Stack) -> str:
    """A client-credentials token from the stub OIDC provider for the service's audience."""
    return stack.mint_token()


@pytest.fixture(scope="session")
def work_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("work")
