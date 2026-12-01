"""Tests for the package's identity."""

import app


def test_should_name_the_distribution() -> None:
    assert app.DISTRIBUTION == "fastapi-app-template", "DISTRIBUTION names the project's distribution"
