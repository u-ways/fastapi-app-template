"""Tests for the application lifespan and the shared HTTP client."""

import pytest
from fastapi.testclient import TestClient

from app.clients import DEFAULT_TIMEOUT_SECONDS, HttpClients
from app.main import create_app
from app.settings import Settings


def test_should_create_and_close_the_shared_client() -> None:
    app = create_app(Settings(auth_enabled=False))
    clients: HttpClients = app.state.clients
    with TestClient(app):
        client = clients.client
        assert not client.is_closed, "the client is open while the app runs"
        assert client.timeout.read == DEFAULT_TIMEOUT_SECONDS, "outbound calls time out after 5 seconds"
    assert client.is_closed, "the client is closed on shutdown"


def test_should_refuse_the_client_outside_the_lifespan() -> None:
    with pytest.raises(RuntimeError):
        _ = HttpClients().client


def test_should_answer_liveness() -> None:
    with TestClient(create_app(Settings(auth_enabled=False))) as client:
        response = client.get("/health/liveness")
    assert response.status_code == 200, "liveness answers 200"
    assert response.content == b"", "with an empty body"
