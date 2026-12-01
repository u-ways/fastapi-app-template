"""Where a source run listens, and what a raw lookalike path gets. Process target only."""

import re
import socket

import pytest

from tests.support.stack import Service

pytestmark = pytest.mark.process_only


def test_should_name_the_loopback_address_in_the_startup_log(service: Service) -> None:
    messages = [str(line.get("message", "")) for line in service.logs()]
    assert any(f"http://127.0.0.1:{service.port}" in m for m in messages), "uvicorn logs the bound address"


def non_loopback_address() -> str | None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))  # no packet is sent for UDP connect
        except OSError:
            return None
        address = str(sock.getsockname()[0])
    return None if address.startswith("127.") else address


def test_should_refuse_connections_on_other_interfaces(service: Service) -> None:
    address = non_loopback_address()
    if address is None:
        pytest.skip("this host has no non-loopback IPv4 address")
    with pytest.raises(ConnectionRefusedError), socket.create_connection((address, service.port), timeout=2):
        pass


def test_should_not_serve_a_raw_dot_segment_path(service: Service) -> None:
    request = b"GET /health/../greetings/alice HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
    with socket.create_connection(("127.0.0.1", service.port), timeout=5) as sock:
        sock.sendall(request)
        status_line = sock.makefile("rb").readline().decode()
    match = re.match(r"HTTP/1\.1 (\d{3})", status_line)
    assert match is not None, status_line
    assert int(match.group(1)) in (401, 404), f"the lookalike path got {status_line.strip()}"
