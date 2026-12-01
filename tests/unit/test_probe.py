"""Tests for the container probe `python -m app.probe`."""

import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from app import probe


class _Liveness(BaseHTTPRequestHandler):
    codes: ClassVar[list[int]] = []

    def do_GET(self) -> None:
        self.send_response(self.codes.pop(0) if self.path == "/health/liveness" else 404)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        """Keep test output quiet."""


@pytest.fixture
def server() -> Iterator[HTTPServer]:
    httpd = HTTPServer(("127.0.0.1", 0), _Liveness)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()


def test_should_exit_0_on_200_and_1_on_500(server: HTTPServer) -> None:
    _Liveness.codes = [200, 500]
    port = server.server_address[1]
    assert probe.probe(port) == 0, "200 means healthy"
    assert probe.probe(port) == 1, "500 means unhealthy"


def test_should_exit_1_when_nothing_listens() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    assert probe.probe(port, timeout=0.5) == 1, "a refused connection is unhealthy"


def test_should_read_the_port_from_the_environment(server: HTTPServer, monkeypatch: pytest.MonkeyPatch) -> None:
    _Liveness.codes = [200]
    monkeypatch.setenv("PORT", str(server.server_address[1]))
    assert probe.main() == 0, "PORT selects the port"
    monkeypatch.setenv("PORT", "not-a-port")
    assert probe.main() == 1, "an invalid PORT is unhealthy"
