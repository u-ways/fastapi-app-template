"""The raw manifests under deploy/kubernetes/ meet the platform's admission rules and probe contract."""

import copy
from pathlib import Path
from typing import Any

import pytest

from tests.support.platform import (
    admission_problems,
    app_name,
    load_documents,
    manifest_documents,
    pod_templates,
    probe_problems,
)
from tests.support.repository import ROOT

BASE = ROOT / "deploy" / "kubernetes" / "base"


def base_object(kind: str) -> dict[str, Any]:
    for path in sorted(BASE.glob("*.yaml")):
        for document in load_documents(path):
            if document.get("kind") == kind:
                return copy.deepcopy(document)
    raise AssertionError(f"the base has no {kind}")


def test_should_meet_the_admission_rules_everywhere() -> None:
    problems = [p for path, doc in manifest_documents() for p in admission_problems(path, doc)]
    assert problems == [], "every pod template meets the admission rules"


def test_should_check_at_least_the_base_deployment() -> None:
    checked = [doc for _, doc in manifest_documents() if pod_templates(doc)]
    assert any(doc["kind"] == "Deployment" for doc in checked), "the base Deployment has a pod template"


def test_should_probe_the_health_contract() -> None:
    problems = [p for path, doc in manifest_documents() for p in probe_problems(path, doc)]
    assert problems == [], "every container probes the health contract"


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (lambda c, p: c["securityContext"].pop("allowPrivilegeEscalation"), "securityContext.allowPrivilegeEscalation"),
        (lambda c, p: c["securityContext"].update(privileged=True), "securityContext.privileged"),
        (lambda c, p: c["securityContext"].pop("readOnlyRootFilesystem"), "securityContext.readOnlyRootFilesystem"),
        (lambda c, p: c["securityContext"]["capabilities"].update(drop=["NET_RAW"]), "capabilities.drop"),
        (lambda c, p: c["resources"].pop("limits"), "resources.limits.cpu"),
        (lambda c, p: p["securityContext"].update(runAsUser=0), "securityContext.runAsUser"),
        (lambda c, p: p["securityContext"].pop("seccompProfile"), "seccompProfile.type"),
        (lambda c, p: p.pop("automountServiceAccountToken"), "automountServiceAccountToken"),
    ],
)
def test_should_name_the_file_resource_container_and_field(change: Any, field: str) -> None:
    deployment = base_object("Deployment")
    pod = deployment["spec"]["template"]["spec"]
    change(pod["containers"][0], pod)
    path = Path("deploy/kubernetes/base/deployment.yaml")
    problems = admission_problems(path, deployment)
    assert any(p.startswith(f"{path}: Deployment/{app_name()}") and field in p for p in problems), problems
    if field == "securityContext.allowPrivilegeEscalation":
        assert any("container app" in p for p in problems), "the container is named"


def test_should_name_a_probe_on_the_wrong_path() -> None:
    deployment = base_object("Deployment")
    deployment["spec"]["template"]["spec"]["containers"][0]["readinessProbe"]["httpGet"]["path"] = "/ready"
    problems = probe_problems(Path("deployment.yaml"), deployment)
    expected = f"Deployment/{app_name()} container app: readinessProbe must be an httpGet of /health on port http"
    assert problems == [f"deployment.yaml: {expected}"], problems


def test_should_render_only_plain_objects_in_the_base() -> None:
    kinds = sorted(doc["kind"] for path, doc in manifest_documents() if path.parts[2] == "base")
    assert kinds == ["Deployment", "Service", "ServiceAccount"], "the base holds plain objects only"
    for path, doc in manifest_documents():
        assert "namespace" not in doc.get("metadata", {}), f"{path} sets no namespace"


def test_should_wire_the_base_together() -> None:
    deployment, service, account = (base_object(k) for k in ("Deployment", "Service", "ServiceAccount"))
    pod = deployment["spec"]["template"]["spec"]
    assert pod["serviceAccountName"] == account["metadata"]["name"], "the pod runs as the ServiceAccount"
    assert account["automountServiceAccountToken"] is False, "the ServiceAccount mounts no token"
    assert pod["containers"][0]["image"] == "app-image", "the image is the logical name app-image"
    assert service["spec"]["type"] == "ClusterIP", "a ClusterIP Service"
    assert service["spec"]["ports"] == [{"name": "http", "port": 80, "targetPort": "http"}], "80 -> http"
    labels = deployment["spec"]["template"]["metadata"]["labels"]
    assert service["spec"]["selector"].items() <= labels.items(), "the Service selects the pods"
    assert deployment["spec"]["selector"]["matchLabels"].items() <= labels.items(), "the Deployment selects them"
    assert pod["terminationGracePeriodSeconds"] > 15, "longer than SHUTDOWN_GRACE_SECONDS"
    readiness = pod["containers"][0]["readinessProbe"]
    assert readiness["timeoutSeconds"] >= 3, "/health can take about 2 s with a slow dependency"
    config = {ref["configMapRef"]["name"] for ref in pod["containers"][0]["envFrom"] if "configMapRef" in ref}
    assert config == {f"{app_name()}-config"}, "the optional ConfigMap is named after the app"
