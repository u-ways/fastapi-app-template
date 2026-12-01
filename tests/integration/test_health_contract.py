"""The health contract, seen from outside."""

import os

import httpx

from tests.support.stack import Service


def test_should_report_health_with_build_metadata(service: Service) -> None:
    response = httpx.get(f"{service.base_url}/health")
    body = response.json()
    assert response.status_code == 200, response.text
    assert body["status"] == "UP", "authentication on, no faults, no dependencies"
    assert body["version"] == os.environ.get("EXPECTED_VERSION", "DEV-SNAPSHOT"), "the build version"
    assert set(body["metadata"]) == {"buildSha", "buildDate"}, "build metadata"
    assert {c["name"] for c in body["checks"]} == {"authentication", "fault-injection"}, "built-in checks"


def test_should_answer_head_and_liveness_without_bodies(service: Service) -> None:
    head = httpx.head(f"{service.base_url}/health")
    liveness = httpx.get(f"{service.base_url}/health/liveness")
    assert (head.status_code, head.content) == (200, b""), "HEAD /health"
    assert (liveness.status_code, liveness.content) == (200, b""), "GET /health/liveness"
