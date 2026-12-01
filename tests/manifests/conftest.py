"""Fixtures for the rendered-manifest tests: the output of `just check-manifests` in build/manifests/."""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.support.repository import ROOT

OUTPUT = ROOT / "build" / "manifests"


@pytest.fixture(scope="session")
def facts() -> dict[str, str]:
    """The SHA, image repository, app name and prefix the renders used."""
    path = OUTPUT / "render.json"
    if not path.is_file():
        pytest.fail("build/manifests/ is missing: run `just check-manifests`, which renders and then runs these tests")
    data: dict[str, str] = json.loads(path.read_text())
    return data


def documents(name: str) -> list[dict[str, Any]]:
    """The objects of one rendered file, for example `base.yaml`."""
    return [doc for doc in yaml.safe_load_all((OUTPUT / name).read_text()) if doc]


@pytest.fixture(scope="session")
def renders(facts: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    """Every rendered combination by name: base, monitoring, canary and prefixed."""
    return {name: documents(f"{name}.yaml") for name in ("base", "monitoring", "canary", "prefixed")}


@pytest.fixture(scope="session")
def workload(facts: dict[str, str]) -> dict[str, Any]:
    """The OpenChoreo Workload occ converted from workload.yaml."""
    (document,) = documents("workload.yaml")
    return document


def find(objects: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [o for o in objects if o.get("kind") == kind]


def output_path(name: str) -> Path:
    return (OUTPUT / name).relative_to(ROOT)
