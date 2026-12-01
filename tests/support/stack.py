"""The integration tier's moving parts: the stub OIDC provider, the stubs and the service under test.

Where things run, so that no host firewall rule is ever needed:

- process target: the service is a host subprocess; the OIDC container is published on 127.0.0.1 and
  the stubs run in a thread on 127.0.0.1, so the service only talks to loopback;
- image target: the service, the OIDC container and a second container of the image under test
  running the stubs share one Docker network and reach each other by alias; the host reaches them
  through ports published on 127.0.0.1 only.
"""

import json
import os
import signal
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import yaml
from testcontainers.core.container import DockerContainer
from testcontainers.core.network import Network

from app import DISTRIBUTION
from tests.support.repository import ROOT
from tests.support.stub_server import StubServer, serve

AUDIENCE = DISTRIBUTION
STUB_SCRIPT = ROOT / "tests" / "support" / "stub_server.py"
#: Inherited variables with these prefixes are dropped, so a developer's settings never leak into a test.
SETTINGS_PREFIXES = (
    *("APP_", "BUILD_", "HOST", "PORT", "FORWARDED_", "LOG_LEVEL", "AUTH_", "OIDC_", "METRICS_"),
    *("DOCS_", "HEALTH_", "FAULT_", "SHUTDOWN_", "OTEL_", "FASTAPI_"),
)


def compose_image(service: str) -> str:
    """The pinned image of a compose.yaml service, so tests and the local stack share one pin."""
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text())
    return str(compose["services"][service]["image"])


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def on_loopback(container: DockerContainer, port: int) -> DockerContainer:
    """Publish `port` on 127.0.0.1 only, at a random host port (docker-py accepts an (ip, port) tuple)."""
    bindings: dict[str, Any] = container.ports
    bindings[f"{port}/tcp"] = ("127.0.0.1", None)
    return container


def wait_for(url: str, timeout: float = 30.0, expect: Callable[[httpx.Response], bool] | None = None) -> None:
    deadline = time.monotonic() + timeout
    last: object = None
    while time.monotonic() < deadline:
        try:
            response = httpx.get(url, timeout=2.0)
            if (expect or (lambda r: r.status_code == 200))(response):
                return
            last = response.status_code
        except httpx.HTTPError as exc:
            last = exc
        time.sleep(0.2)
    raise TimeoutError(f"{url} did not become ready within {timeout}s (last: {last})")


def parse_json_lines(text: str) -> list[dict[str, Any]]:
    lines = []
    for line in text.splitlines():
        if line.startswith("{"):
            try:
                lines.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return lines


@dataclass
class Service:
    """A running service under test."""

    base_url: str
    port: int
    _logs: Callable[[], str]
    _terminate: Callable[[float], int]
    _kill: Callable[[], None]
    stopped: bool = False

    def logs(self) -> list[dict[str, Any]]:
        """The JSON lines the service wrote to stdout so far."""
        return parse_json_lines(self._logs())

    def wide_events(self) -> list[dict[str, Any]]:
        return [line for line in self.logs() if line.get("event.type") == "wide_event"]

    def terminate(self, timeout: float = 30.0) -> int:
        """Send SIGTERM and return the exit code."""
        self.stopped = True
        return self._terminate(timeout)

    def kill(self) -> None:
        if not self.stopped:
            self.stopped = True
            self._kill()


@dataclass
class Stack:
    """The OIDC provider and stubs for one test session, plus a factory for services."""

    target: str
    image_id: str | None
    work_dir: Path
    oidc_host_port: int = 0
    stubs_host_url: str = ""
    _stub_server: StubServer | None = None
    _containers: list[DockerContainer] = field(default_factory=list)
    _network: Network | None = None

    @property
    def issuer(self) -> str:
        """The issuer in minted tokens: the mock writes the URL it was called on."""
        return f"http://127.0.0.1:{self.oidc_host_port}/default"

    @property
    def stubs_url(self) -> str:
        """The stubs as the service sees them."""
        return "http://stubs:8080" if self.target == "image" else self.stubs_host_url

    def start(self) -> Stack:
        oidc = DockerContainer(compose_image("oidc")).with_env("JSON_CONFIG", '{"interactiveLogin": false}')
        on_loopback(oidc, 8080)
        if self.target == "image":
            self._network = Network()
            self._network.create()
            oidc.with_network(self._network).with_network_aliases("oidc")
            assert self.image_id, "--target=image needs IMAGE_ID"
            stubs = (
                DockerContainer(self.image_id)
                .with_network(self._network)
                .with_network_aliases("stubs")
                .with_volume_mapping(str(STUB_SCRIPT), "/stubs/stub_server.py", "ro")
                .with_command(["python", "/stubs/stub_server.py", "--host", "0.0.0.0", "--port", "8080"])  # noqa: S104
            )
            on_loopback(stubs, 8080)
            self._containers.append(stubs.start())
            self.stubs_host_url = f"http://127.0.0.1:{stubs.get_exposed_port(8080)}"
        else:
            self._stub_server = serve("127.0.0.1", 0)
            self.stubs_host_url = f"http://127.0.0.1:{self._stub_server.server_address[1]}"
        self._containers.append(oidc.start())
        self.oidc_host_port = oidc.get_exposed_port(8080)
        wait_for(f"{self.issuer}/.well-known/openid-configuration", timeout=60)
        wait_for(f"{self.stubs_host_url}/health")
        return self

    def stop(self) -> None:
        for container in reversed(self._containers):
            container.stop()
        if self._network is not None:
            self._network.remove()
        if self._stub_server is not None:
            self._stub_server.shutdown()

    def mint_token(self, audience: str = AUDIENCE) -> str:
        response = httpx.post(
            f"{self.issuer}/token",
            data={
                "grant_type": "client_credentials",
                "client_id": "local-dev",
                "client_secret": "local-dev",
                "scope": audience,
            },
            timeout=10,
        )
        response.raise_for_status()
        return str(response.json()["access_token"])

    def records(self) -> dict[str, list[str]]:
        result: dict[str, list[str]] = httpx.get(f"{self.stubs_host_url}/records", timeout=5).json()
        return result

    def service_environment(self, **overrides: str | None) -> dict[str, str]:
        jwks = "http://oidc:8080/default/jwks" if self.target == "image" else f"{self.issuer}/jwks"
        env: dict[str, str | None] = {
            "AUTH_ENABLED": "true",
            "OIDC_ISSUER": self.issuer,
            "OIDC_AUDIENCE": AUDIENCE,
            "OIDC_JWKS_URL": jwks,
            "OTEL_EXPORTER_OTLP_ENDPOINT": self.stubs_url,
            "LOG_LEVEL": "INFO",
        }
        env.update(overrides)
        return {key: value for key, value in env.items() if value is not None}

    def start_service(self, **overrides: str | None) -> Service:
        env = self.service_environment(**overrides)
        if self.target == "image":
            return self._start_container(env)
        return self._start_process(env)

    def _start_process(self, env: dict[str, str]) -> Service:
        port = free_port()
        inherited = {k: v for k, v in os.environ.items() if not k.startswith(SETTINGS_PREFIXES)}
        log_path = self.work_dir / f"service-{uuid.uuid4().hex[:8]}.log"
        log_file = log_path.open("w")
        process = subprocess.Popen(
            [sys.executable, "-m", "app"],
            cwd=self.work_dir,
            env={**inherited, **env, "HOST": "127.0.0.1", "PORT": str(port)},
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )

        def terminate(timeout: float) -> int:
            process.send_signal(signal.SIGTERM)
            code = process.wait(timeout=timeout)
            log_file.close()
            return code

        def kill() -> None:
            process.kill()
            process.wait(timeout=10)
            log_file.close()

        service = Service(f"http://127.0.0.1:{port}", port, log_path.read_text, terminate, kill)
        try:
            wait_for(f"{service.base_url}/health/liveness")
        except TimeoutError:
            service.kill()
            raise
        return service

    def _start_container(self, env: dict[str, str]) -> Service:
        assert self.image_id, "--target=image needs IMAGE_ID"
        assert self._network is not None
        # The suite runs against a hardened container: read-only root, no capabilities, no privilege gain.
        container = (
            DockerContainer(self.image_id)
            .with_network(self._network)
            .with_kwargs(read_only=True, cap_drop=["ALL"], security_opt=["no-new-privileges"])
        )
        for key, value in env.items():
            container.with_env(key, value)
        on_loopback(container, 8080)
        container.start()
        port = container.get_exposed_port(8080)

        def logs() -> str:
            stdout, _ = container.get_logs()
            return stdout.decode()

        def terminate(timeout: float) -> int:
            wrapped = container.get_wrapped_container()
            wrapped.stop(timeout=int(timeout))
            code = int(wrapped.wait(timeout=timeout)["StatusCode"])
            container.stop()
            return code

        service = Service(f"http://127.0.0.1:{port}", port, logs, terminate, container.stop)
        try:
            wait_for(f"{service.base_url}/health/liveness")
        except TimeoutError:
            container.stop()
            raise
        return service
