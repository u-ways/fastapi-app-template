"""Authentication against a real token issuer (the stub OIDC provider)."""

from collections.abc import Callable

import httpx
import pytest

from tests.support.stack import Service, Stack


def test_should_accept_a_token_from_the_issuer(service: Service, token: str) -> None:
    response = httpx.get(f"{service.base_url}/greetings/ada", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    assert response.json() == {"greeting": "Hello, ada!", "style": "casual"}, "the demo answers"


def test_should_reject_a_request_without_a_token(service: Service) -> None:
    response = httpx.get(f"{service.base_url}/greetings/ada")
    assert response.status_code == 401, "no token is 401"
    assert response.headers["www-authenticate"] == "Bearer", "the challenge names the scheme"


def test_should_reject_a_token_for_another_audience(service: Service, stack: Stack) -> None:
    other = stack.mint_token(audience="another-service")
    response = httpx.get(f"{service.base_url}/greetings/ada", headers={"Authorization": f"Bearer {other}"})
    assert response.status_code == 401, "the wrong audience is 401"


@pytest.mark.process_only
def test_should_discover_the_keys_from_the_issuer(start_service: Callable[..., Service], token: str) -> None:
    # The issuer in tokens is the host-mapped URL, so discovery works only for a host process.
    discovering = start_service(OIDC_JWKS_URL=None)
    response = httpx.get(f"{discovering.base_url}/greetings/ada", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
