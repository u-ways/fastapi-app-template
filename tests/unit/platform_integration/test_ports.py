"""Every declaration of the listening port agrees on 8080."""

import re
from pathlib import Path
from typing import Any

from app.settings import Settings
from tests.support.platform import DESCRIPTOR, SERVICE_PORT, load_yaml, manifest_documents, pod_templates
from tests.support.repository import ROOT


def container_ports(root: Path = ROOT) -> dict[str, Any]:
    """The `http` container port of every pod template under deploy/kubernetes/."""
    found: dict[str, Any] = {}
    for path, document in manifest_documents(root):
        for pod in pod_templates(document):
            for container in pod.get("containers") or []:
                ports = {p.get("name"): p.get("containerPort") for p in container.get("ports") or []}
                where = f"{path} {document['kind']} container {container.get('name')} port http"
                found[where] = ports.get("http")
    return found


def declarations(root: Path = ROOT, descriptor: Any = None, dockerfile: str | None = None) -> dict[str, Any]:
    """Every place that declares the service port, with the value it declares."""
    dockerfile = dockerfile if dockerfile is not None else (root / "Dockerfile").read_text()
    descriptor = descriptor if descriptor is not None else load_yaml(root / DESCRIPTOR)
    expose = re.search(r"^EXPOSE (\S+)$", dockerfile, re.MULTILINE)
    env_port = re.search(r"^\s+PORT=(\S+?)\s*\\?$", dockerfile, re.MULTILINE)
    endpoints = descriptor.get("endpoints") or [{}]
    return {
        "PORT setting default (src/app/settings.py)": Settings.model_fields["port"].default,
        "Dockerfile EXPOSE": int(expose.group(1)) if expose else None,
        "Dockerfile ENV PORT": int(env_port.group(1)) if env_port else None,
        f"{DESCRIPTOR} endpoint http port": endpoints[0].get("port"),
        **container_ports(root),
    }


def port_problems(found: dict[str, Any]) -> list[str]:
    """One message listing every declaration when any of them is not 8080."""
    if all(value == SERVICE_PORT for value in found.values()):
        return []
    listing = "; ".join(f"{where} = {value}" for where, value in found.items())
    return [f"the port declarations disagree (all must be {SERVICE_PORT}): {listing}"]


def test_should_declare_port_8080_everywhere() -> None:
    assert port_problems(declarations()) == [], "every port declaration is 8080"


def test_should_list_every_declaration_when_the_descriptor_drifts() -> None:
    descriptor = load_yaml(ROOT / DESCRIPTOR)
    descriptor["endpoints"][0]["port"] = 9090
    (problem,) = port_problems(declarations(descriptor=descriptor))
    assert f"{DESCRIPTOR} endpoint http port = 9090" in problem, problem
    for where in declarations():
        assert where in problem, f"{where} is listed"


def test_should_include_the_kubernetes_container_port() -> None:
    assert any("deploy/kubernetes/base/deployment.yaml" in where for where in declarations()), "the base port"


def test_should_list_every_declaration_when_the_image_drifts() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text().replace("EXPOSE 8080", "EXPOSE 8000")
    (problem,) = port_problems(declarations(dockerfile=dockerfile))
    assert "Dockerfile EXPOSE = 8000" in problem, problem
    assert "Dockerfile ENV PORT = 8080" in problem, "the agreeing declarations are listed too"
