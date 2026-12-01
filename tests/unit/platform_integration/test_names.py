"""The app name is the same in every platform-facing declaration."""

import re
from pathlib import Path
from typing import Any

from tests.support.platform import DESCRIPTOR, env_value, load_documents, load_yaml
from tests.support.repository import ROOT


def declarations(root: Path = ROOT, descriptor: Any = None) -> dict[str, Any]:
    """Every place that names the app, with the name it uses."""
    descriptor = descriptor if descriptor is not None else load_yaml(root / DESCRIPTOR)
    justfile = re.search(r'^app_name := "([^"]+)"$', (root / "justfile").read_text(), re.MULTILINE)
    return {
        "justfile app_name": justfile.group(1) if justfile else None,
        "catalog-info.yaml metadata.name": load_yaml(root / "catalog-info.yaml")["metadata"]["name"],
        f"{DESCRIPTOR} metadata.name": (descriptor.get("metadata") or {}).get("name"),
        f"{DESCRIPTOR} OIDC_AUDIENCE": env_value(descriptor, "OIDC_AUDIENCE"),
        **base_names(root),
    }


def base_names(root: Path = ROOT) -> dict[str, Any]:
    """The names of the base's ServiceAccount, Deployment and Service, and the pod's service account."""
    found: dict[str, Any] = {}
    for name in ("serviceaccount", "deployment", "service"):
        for document in load_documents(root / "deploy" / "kubernetes" / "base" / f"{name}.yaml"):
            found[f"deploy/kubernetes/base {document['kind']} name"] = document["metadata"]["name"]
            if document["kind"] == "Deployment":
                pod = document["spec"]["template"]["spec"]
                found["deploy/kubernetes/base Deployment serviceAccountName"] = pod["serviceAccountName"]
    return found


def name_problems(found: dict[str, Any]) -> list[str]:
    """One message listing every declaration when they do not all agree."""
    if len(set(found.values())) == 1:
        return []
    listing = "; ".join(f"{where} = {value}" for where, value in found.items())
    return [f"the app name differs between declarations: {listing}"]


def test_should_use_one_app_name() -> None:
    assert name_problems(declarations()) == [], "every declaration names the same app"


def test_should_list_every_declaration_when_the_descriptor_drifts() -> None:
    descriptor = load_yaml(ROOT / DESCRIPTOR)
    descriptor["metadata"]["name"] = "renamed-app"
    (problem,) = name_problems(declarations(descriptor=descriptor))
    assert f"{DESCRIPTOR} metadata.name = renamed-app" in problem, problem
    for where in declarations():
        assert where in problem, f"{where} is listed"
