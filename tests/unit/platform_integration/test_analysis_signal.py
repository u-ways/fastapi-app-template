"""The service's request metrics yield exactly the success rate the platform's canary analysis computes.

The analysis computes 1 - sum(5xx requests) / sum(all requests) over `http_requests_total`; here that
ratio is taken from one scrape of one in-process app, after probe and scrape traffic that must not count.
"""

from typing import Any

import pytest
import respx
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families

from app.main import create_app
from tests.support.apps import anonymous_settings
from tests.support.tokens import AUDIENCE, ISSUER, JWKS_URL, RSA_KEY, jwks, mint

REQUESTS = 20
PROBES = 10
OPERATIONAL = ("/health", "/health/liveness", "/metrics")


def success_rate(exposition: str) -> float:
    """1 minus the 5xx share of http_requests_total, as the analysis query computes it."""
    samples = [
        s
        for family in text_string_to_metric_families(exposition)
        for s in family.samples
        if s.name == "http_requests_total"
    ]
    total = sum(s.value for s in samples)
    errors = sum(s.value for s in samples if s.labels["status"].startswith("5"))
    return 1 - (errors / total if total > 0 else 0)


def drive(fault_every: int, auth: bool, token: bool) -> tuple[list[int], float]:
    """Send the drill traffic plus probes and scrapes, then return the statuses and the scraped rate."""
    overrides: dict[str, Any] = {"auth_enabled": auth, "fault_every": fault_every}
    if auth:
        overrides |= {"oidc_issuer": ISSUER, "oidc_audience": AUDIENCE, "oidc_jwks_url": JWKS_URL}
    headers = {"Authorization": f"Bearer {mint()}"} if token else {}
    with respx.mock(assert_all_called=False) as mock:
        mock.get(JWKS_URL).respond(json=jwks(RSA_KEY))
        with TestClient(create_app(anonymous_settings(**overrides))) as client:
            statuses = []
            for _ in range(REQUESTS):
                statuses.append(client.get("/greetings/alice", headers=headers).status_code)
            for _ in range(PROBES):
                for path in OPERATIONAL:
                    assert client.get(path).status_code == 200, f"{path} is never faulted or refused"
            return statuses, success_rate(client.get("/metrics").text)


def test_should_score_half_for_a_faulty_release_with_authenticated_traffic() -> None:
    statuses, rate = drive(fault_every=2, auth=True, token=True)
    assert statuses.count(500) == REQUESTS // 2, "every second authenticated request is faulted"
    assert rate == 0.5, "the analysis sees exactly 0.5"


def test_should_never_fault_anonymous_drill_traffic() -> None:
    statuses, rate = drive(fault_every=2, auth=True, token=False)
    assert statuses == [401] * REQUESTS, "every anonymous request is refused"
    assert 500 not in statuses, "and none is faulted"
    assert rate == 1, "so the analysis scores 1 and a faulty release would be promoted"


def test_should_score_half_with_authentication_disabled() -> None:
    statuses, rate = drive(fault_every=2, auth=False, token=False)
    assert statuses.count(500) == REQUESTS // 2, "every second request is faulted"
    assert rate == 0.5, "the analysis sees exactly 0.5"


def test_should_score_one_for_a_healthy_release() -> None:
    statuses, rate = drive(fault_every=0, auth=True, token=True)
    assert statuses == [200] * REQUESTS, "no fault"
    assert rate == 1, "the analysis sees exactly 1"


@pytest.mark.parametrize(
    ("exposition", "expected"),
    [
        ("", 1),
        ('http_requests_total{method="GET",route="/x",status="200"} 3\n', 1),
        ('http_requests_total{method="GET",route="/x",status="503"} 1\n', 0),
    ],
)
def test_should_compute_the_rate_like_the_query(exposition: str, expected: float) -> None:
    assert success_rate(exposition) == expected, "no traffic scores 1, only errors score 0"
