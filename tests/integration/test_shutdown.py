"""Graceful shutdown: an in-flight request completes and the process exits 0."""

import threading
import time
from collections.abc import Callable

import httpx
import pytest

from tests.support.stack import Service, Stack


@pytest.mark.process_only
def test_should_finish_in_flight_requests_and_exit_0(start_service: Callable[..., Service], stack: Stack) -> None:
    # given a service whose /health waits about a second for a dependency
    running = start_service(HEALTH_DEPENDENCY_URLS=f"{stack.stubs_url}/delay?seconds=1")
    results: list[httpx.Response] = []
    request = threading.Thread(target=lambda: results.append(httpx.get(f"{running.base_url}/health", timeout=10)))
    # when SIGTERM arrives while /health is in flight
    request.start()
    time.sleep(0.3)
    code = running.terminate()
    request.join(timeout=10)
    # then the request completes and the process exits 0, not -15
    assert results, "the in-flight request got a response"
    assert results[0].status_code == 200, results[0].text
    assert code == 0, f"the process exited with {code}"
