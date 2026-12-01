"""Tests for the package's identity."""

import app
from tests.support.repository import pyproject


def test_should_name_the_distribution() -> None:
    assert pyproject()["project"]["name"] == app.DISTRIBUTION, "DISTRIBUTION names the project's distribution"
