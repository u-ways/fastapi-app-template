"""Tests on the real kustomize and occ output that `just check-manifests` writes to build/manifests/."""

from typing import Any

import pytest

from tests.manifests.conftest import find, output_path
from tests.support.platform import admission_problems, probe_problems

Renders = dict[str, list[dict[str, Any]]]
VARIANTS = ("base", "monitoring", "canary", "prefixed")


def test_should_render_the_base_with_three_plain_objects(renders: Renders) -> None:
    kinds = sorted(o["kind"] for o in renders["base"])
    assert kinds == ["Deployment", "Service", "ServiceAccount"], "one ServiceAccount, Deployment and Service"
    for obj in renders["base"]:
        assert "namespace" not in obj["metadata"], f"{obj['kind']} sets no namespace"


@pytest.mark.parametrize("variant", VARIANTS)
def test_should_meet_the_admission_rules_after_rendering(renders: Renders, variant: str) -> None:
    path = output_path(f"{variant}.yaml")
    problems = [p for obj in renders[variant] for p in admission_problems(path, obj) + probe_problems(path, obj)]
    assert problems == [], f"{variant} meets the admission rules and the probe contract"


@pytest.mark.parametrize("variant", VARIANTS)
def test_should_stamp_the_image_and_commit_sha(renders: Renders, facts: dict[str, str], variant: str) -> None:
    (deployment,) = find(renders[variant], "Deployment")
    image = deployment["spec"]["template"]["spec"]["containers"][0]["image"]
    assert image == f"{facts['repository']}:{facts['sha']}", "the image is <repository>:<full sha>"
    assert deployment["metadata"]["annotations"]["commit-sha"] == facts["sha"], "the Deployment's commit-sha"
    pod = deployment["spec"]["template"]["metadata"]
    assert pod["annotations"]["commit-sha"] == facts["sha"], "the pod template's commit-sha"
    for rollout in find(renders[variant], "Rollout"):
        assert rollout["metadata"]["annotations"]["commit-sha"] == facts["sha"], "the Rollout's commit-sha"


def test_should_add_the_podmonitor(renders: Renders) -> None:
    for variant in ("monitoring", "canary", "prefixed"):
        assert len(find(renders[variant], "PodMonitor")) == 1, f"{variant} has the PodMonitor"
    assert find(renders["base"], "PodMonitor") == [], "the base has none"


def test_should_render_the_canary(renders: Renders, facts: dict[str, str]) -> None:
    objects = renders["canary"]
    (deployment,), (rollout,), (template,) = (find(objects, k) for k in ("Deployment", "Rollout", "AnalysisTemplate"))
    assert deployment["spec"]["replicas"] == 0, "the canary component scales the Deployment to 0"
    assert rollout["spec"]["workloadRef"]["name"] == deployment["metadata"]["name"] == facts["app"], "workloadRef"
    analysis = rollout["spec"]["strategy"]["canary"]["analysis"]
    assert analysis["templates"] == [{"templateName": template["metadata"]["name"]}], "the analysis template"
    assert template["metadata"]["name"] == "success-rate", "the template keeps its name"
    assert {m["name"] for m in template["spec"]["metrics"]} == {"canary-scraped", "success-rate"}, "both metrics"


def test_should_keep_references_in_a_prefixed_overlay(renders: Renders, facts: dict[str, str]) -> None:
    objects = renders["prefixed"]
    (deployment,), (rollout,), (template,) = (find(objects, k) for k in ("Deployment", "Rollout", "AnalysisTemplate"))
    prefix = facts["prefix"]
    assert deployment["metadata"]["name"] == f"{prefix}{facts['app']}", "the Deployment is renamed"
    assert rollout["spec"]["workloadRef"]["name"] == deployment["metadata"]["name"], "workloadRef follows the rename"
    (reference,) = rollout["spec"]["strategy"]["canary"]["analysis"]["templates"]
    assert reference["templateName"] == template["metadata"]["name"] == f"{prefix}success-rate", "templateName follows"


def test_should_convert_the_workload(workload: dict[str, Any], facts: dict[str, str]) -> None:
    assert workload["apiVersion"] == "openchoreo.dev/v1alpha1", "an OpenChoreo resource"
    assert workload["kind"] == "Workload", "a Workload"
    http = workload["spec"]["endpoints"]["http"]
    assert (http["type"], http["port"], http["visibility"]) == ("HTTP", 8080, ["external"]), (
        "one external HTTP endpoint"
    )
    assert workload["spec"]["container"]["image"] == f"{facts['repository']}:{facts['sha']}", "the release image"
    env = {entry["key"]: entry.get("value") for entry in workload["spec"]["container"]["env"]}
    expected = {"FAULT_EVERY": "0", "METRICS_ENABLED": "true", "OIDC_AUDIENCE": facts["app"]}
    assert expected.items() <= env.items(), f"the env entries use key and carry the switches: {env}"
