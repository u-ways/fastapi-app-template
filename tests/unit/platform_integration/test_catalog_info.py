"""catalog-info.yaml is a well-formed Backstage Component owned by a team that follows the team name rule."""

import copy
from typing import Any

import pytest

from tests.support.platform import catalog_problems, load_yaml
from tests.support.repository import ROOT, pyproject, read_text

APP = load_yaml(ROOT / "workload.yaml")["metadata"]["name"]


def slug() -> str:
    """The repository slug from pyproject.toml, which the bootstrap renames like catalog-info.yaml."""
    url: str = pyproject()["project"]["urls"]["Repository"]
    return url.removeprefix("https://github.com/")


@pytest.fixture
def entity() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(ROOT / "catalog-info.yaml")
    return copy.deepcopy(data)


def test_should_be_a_well_formed_entity(entity: dict[str, Any]) -> None:
    assert catalog_problems(entity, APP, slug()) == [], "catalog-info.yaml meets the contract"


def test_should_name_the_app_in_the_justfile(entity: dict[str, Any]) -> None:
    assert f'app_name := "{entity["metadata"]["name"]}"' in read_text("justfile"), "the justfile's app name"


@pytest.mark.parametrize(
    "owner",
    [
        "group:default/Payments_Team",
        "group:default/a",
        "group:default/1team",
        "group:default/pay--ments",
        "group:default/" + "a" * 25,
        "group:default/payments-",
        "payments",
        "group:other/payments",
    ],
)
def test_should_reject_an_invalid_owner(entity: dict[str, Any], owner: str) -> None:
    entity["spec"]["owner"] = owner
    problems = catalog_problems(entity, APP, slug())
    assert any("spec.owner" in p and "2 to 24 characters" in p for p in problems), problems


@pytest.mark.parametrize("team", ["platform", "ab", "payments-2", "a" * 24])
def test_should_accept_a_valid_owner(entity: dict[str, Any], team: str) -> None:
    entity["spec"]["owner"] = f"group:default/{team}"
    assert catalog_problems(entity, APP, slug()) == [], f"{team} follows the rule"


def test_should_reject_an_unknown_lifecycle(entity: dict[str, Any]) -> None:
    entity["spec"]["lifecycle"] = "beta"
    problems = catalog_problems(entity, APP, slug())
    assert any("spec.lifecycle" in p and "experimental, production, deprecated" in p for p in problems), problems


def test_should_reject_a_description(entity: dict[str, Any]) -> None:
    entity["metadata"]["description"] = "Orders API: v2"
    assert any("metadata.description" in p for p in catalog_problems(entity, APP, slug()))


def test_should_reject_another_name_or_slug(entity: dict[str, Any]) -> None:
    entity["metadata"]["name"] = "other-app"
    entity["metadata"]["annotations"]["github.com/project-slug"] = "example-org/other-app"
    problems = catalog_problems(entity, APP, slug())
    assert any("metadata.name" in p for p in problems), problems
    assert any("github.com/project-slug" in p for p in problems), problems


def test_should_reject_another_kind(entity: dict[str, Any]) -> None:
    entity["kind"] = "API"
    assert any("Component" in p for p in catalog_problems(entity, APP, slug()))
