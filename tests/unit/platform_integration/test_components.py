"""The opt-in kustomize components: monitoring (PodMonitor) and canary (Rollout plus analysis)."""

import copy
import re
from typing import Any

import pytest
import yaml

from tests.support.platform import (
    CANARY,
    MONITORING,
    analysis_queries,
    app_name,
    collapse,
    load_documents,
    load_yaml,
    platform_query,
)

METRICS = ("canary-scraped", "success-rate")


def only(path: Any) -> dict[str, Any]:
    (document,) = load_documents(path)
    return copy.deepcopy(document)


# --- monitoring --------------------------------------------------------------------------------------


def podmonitor_problems(monitor: dict[str, Any]) -> list[str]:
    problems = []
    if monitor.get("apiVersion") != "monitoring.coreos.com/v1" or monitor.get("kind") != "PodMonitor":
        problems.append("podmonitor.yaml must be a monitoring.coreos.com/v1 PodMonitor")
    spec = monitor.get("spec") or {}
    if (spec.get("selector") or {}).get("matchLabels") != {"app.kubernetes.io/name": app_name()}:
        problems.append("the PodMonitor must select app.kubernetes.io/name: <app>")
    if spec.get("podTargetLabels") != ["rollouts-pod-template-hash"]:
        problems.append("the PodMonitor must copy podTargetLabels [rollouts-pod-template-hash]")
    expected = {"port": "http", "path": "/metrics", "interval": "15s"}
    endpoints = spec.get("podMetricsEndpoints") or []
    if len(endpoints) != 1 or any(endpoints[0].get(k) != v for k, v in expected.items()):
        problems.append(f"the PodMonitor must scrape one endpoint {expected}")
    return problems


def test_should_be_a_component_with_one_podmonitor() -> None:
    component = load_yaml(MONITORING / "kustomization.yaml")
    assert component["kind"] == "Component", "monitoring is a kustomize Component"
    assert component["resources"] == ["podmonitor.yaml"], "it adds the PodMonitor"


def test_should_scrape_every_pod_on_http_every_15_seconds() -> None:
    assert podmonitor_problems(only(MONITORING / "podmonitor.yaml")) == [], "the PodMonitor contract"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda m: m["spec"]["podMetricsEndpoints"][0].update(interval="60s"), "one endpoint"),
        (lambda m: m["spec"]["podMetricsEndpoints"][0].update(port="metrics"), "one endpoint"),
        (lambda m: m["spec"].pop("podTargetLabels"), "podTargetLabels"),
        (lambda m: m["spec"]["selector"].update(matchLabels={"app": "x"}), "select"),
    ],
)
def test_should_fail_on_a_changed_podmonitor(change: Any, message: str) -> None:
    monitor = only(MONITORING / "podmonitor.yaml")
    change(monitor)
    assert any(message in p for p in podmonitor_problems(monitor)), podmonitor_problems(monitor)


# --- canary ------------------------------------------------------------------------------------------


def test_should_scale_the_deployment_to_zero_and_keep_references() -> None:
    component = load_yaml(CANARY / "kustomization.yaml")
    assert component["kind"] == "Component", "canary is a kustomize Component"
    assert sorted(component["resources"]) == ["analysistemplate.yaml", "rollout.yaml"], "Rollout and analysis"
    (patch,) = component["patches"]
    assert patch["target"] == {"group": "apps", "version": "v1", "kind": "Deployment", "name": app_name()}
    assert yaml.safe_load(patch["patch"]) == [{"op": "replace", "path": "/spec/replicas", "value": 0}], "0 replicas"
    assert component["configurations"] == ["kustomizeconfig.yaml"], "the name references follow renames"


def test_should_follow_renames_for_both_rollout_references() -> None:
    config = load_yaml(CANARY / "kustomizeconfig.yaml")
    references = {
        (entry["kind"], entry.get("group"), spec["path"], spec["kind"])
        for entry in config["nameReference"]
        for spec in entry["fieldSpecs"]
    }
    assert references == {
        ("Deployment", "apps", "spec/workloadRef/name", "Rollout"),
        ("AnalysisTemplate", "argoproj.io", "spec/strategy/canary/analysis/templates/templateName", "Rollout"),
    }, "workloadRef.name and the analysis templateName are name references"


def rollout_problems(rollout: dict[str, Any]) -> list[str]:
    problems = []
    spec = rollout["spec"]
    labels = {"app.kubernetes.io/name": app_name()}
    if spec.get("selector") != {"matchLabels": labels}:
        problems.append("the Rollout needs the explicit selector app.kubernetes.io/name: <app>")
    expected_ref = {"apiVersion": "apps/v1", "kind": "Deployment", "name": app_name(), "scaleDown": "never"}
    if spec.get("workloadRef") != expected_ref:
        problems.append(f"the Rollout's workloadRef must be {expected_ref}")
    if "template" in spec:
        problems.append("the Rollout takes its pod template from the Deployment, not its own")
    if spec.get("replicas") != 4:
        problems.append("the Rollout runs 4 replicas, so each 25% step moves a whole pod")
    canary = (spec.get("strategy") or {}).get("canary") or {}
    steps = [
        {"setWeight": 25},
        {"pause": {}},
        {"setWeight": 50},
        {"pause": {"duration": "30s"}},
        {"setWeight": 75},
        {"pause": {"duration": "30s"}},
    ]
    if canary.get("steps") != steps:
        problems.append(f"the canary steps must be {steps}")
    analysis = canary.get("analysis") or {}
    if analysis.get("templates") != [{"templateName": "success-rate"}]:
        problems.append("the background analysis must use the template success-rate")
    if analysis.get("startingStep") != 1:
        problems.append("the background analysis starts at step 1")
    args = {a["name"]: a.get("valueFrom") for a in analysis.get("args") or []}
    if args != {
        "canary-hash": {"podTemplateHashValue": "Latest"},
        "namespace": {"fieldRef": {"fieldPath": "metadata.namespace"}},
    }:
        problems.append("the analysis args are canary-hash (Latest pod-template hash) and namespace (fieldRef)")
    return problems


def test_should_run_the_platform_canary_shape() -> None:
    assert rollout_problems(only(CANARY / "rollout.yaml")) == [], "the Rollout contract"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda r: r["spec"]["workloadRef"].update(name="other"), "workloadRef"),
        (lambda r: r["spec"].pop("selector"), "selector"),
        (lambda r: r["spec"]["strategy"]["canary"]["steps"].pop(1), "steps"),
        (lambda r: r["spec"]["strategy"]["canary"]["analysis"].update(startingStep=0), "step 1"),
        (
            lambda r: r["spec"]["strategy"]["canary"]["analysis"]["templates"][0].update(templateName="x"),
            "success-rate",
        ),
    ],
)
def test_should_fail_on_a_changed_rollout(change: Any, message: str) -> None:
    rollout = only(CANARY / "rollout.yaml")
    change(rollout)
    assert any(message in p for p in rollout_problems(rollout)), rollout_problems(rollout)


def analysis_problems(template: dict[str, Any]) -> list[str]:
    """The AnalysisTemplate's arguments, both metrics' timing and conditions, and the query shapes."""
    problems = []
    if template.get("kind") != "AnalysisTemplate" or template["metadata"]["name"] != "success-rate":
        problems.append("the template is the namespaced AnalysisTemplate success-rate")
    args = {a["name"]: a.get("value") for a in template["spec"].get("args") or []}
    expected_args = {
        "namespace": None,
        "canary-hash": None,
        "requests-metric": "http_requests_total",
        "error-filter": 'status=~"5.."',
    }
    for name, value in expected_args.items():
        if name not in args or args[name] != value:
            problems.append(f"argument {name} must default to {value!r}")
    if not str(args.get("prometheus-address", "")).startswith("http"):
        problems.append("argument prometheus-address needs a default URL")
    metrics = {m["name"]: m for m in template["spec"].get("metrics") or []}
    if sorted(metrics) != sorted(METRICS):
        problems.append(f"the template must run exactly the metrics {list(METRICS)}")
    conditions = {"canary-scraped": "result[0] >= 1", "success-rate": "result[0] >= 0.95"}
    for name, metric in metrics.items():
        timing: tuple[tuple[str, object], ...] = (("initialDelay", "60s"), ("interval", "30s"), ("failureLimit", 1))
        for field, setting in timing:
            if metric.get(field) != setting:
                problems.append(f"metric {name}: {field} must be {setting}")
        if metric.get("successCondition") != conditions.get(name):
            problems.append(f"metric {name}: successCondition must be {conditions.get(name)}")
        if (metric.get("provider") or {}).get("prometheus", {}).get("address") != "{{args.prometheus-address}}":
            problems.append(f"metric {name}: the Prometheus address must be the prometheus-address argument")
    queries = {name: collapse(query) for name, query in analysis_queries(template).items()}
    success = queries.get("success-rate", "")
    for part, why in (
        ("or vector(0))", "the numerator falls back to vector(0)"),
        ("> 0) or vector(1))", "the denominator turns 0 into an empty vector, replaced by vector(1)"),
        ('rollouts_pod_template_hash="{{args.canary-hash}}"', "only the canary's series count"),
    ):
        if part not in success:
            problems.append(f"success-rate query: {why} ({part!r} is missing)")
    if not re.search(r"== 1\) or vector\(0\)$", queries.get("canary-scraped", "")):
        problems.append("canary-scraped query: count the canary's up == 1 targets, or vector(0)")
    return problems


def test_should_keep_the_analysis_contract() -> None:
    assert analysis_problems(only(CANARY / "analysistemplate.yaml")) == [], "the AnalysisTemplate contract"


@pytest.mark.parametrize("metric", METRICS)
def test_should_equal_the_platform_query(metric: str) -> None:
    ours = collapse(analysis_queries(only(CANARY / "analysistemplate.yaml"))[metric])
    theirs = collapse(platform_query(metric))
    assert ours == theirs, f"{metric} drifted from the platform's query:\n  ours:     {ours}\n  platform: {theirs}"


def test_should_fail_without_the_vector_1_fallback() -> None:
    template = only(CANARY / "analysistemplate.yaml")
    metric = next(m for m in template["spec"]["metrics"] if m["name"] == "success-rate")
    query = metric["provider"]["prometheus"]["query"]
    naive = query.replace("((sum(", "(sum(").replace("> 0) or vector(1))", ")")
    metric["provider"]["prometheus"]["query"] = naive
    assert any("vector(1)" in p for p in analysis_problems(template)), "the shape test fails"
    assert collapse(naive) != collapse(platform_query("success-rate")), "and so does the fixture comparison"


def test_should_fail_without_the_scrape_guard() -> None:
    template = only(CANARY / "analysistemplate.yaml")
    template["spec"]["metrics"] = [m for m in template["spec"]["metrics"] if m["name"] != "canary-scraped"]
    assert any("exactly the metrics" in p for p in analysis_problems(template)), analysis_problems(template)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda m: m.update(initialDelay="30s"), "initialDelay"),
        (lambda m: m.update(failureLimit=3), "failureLimit"),
        (lambda m: m.update(successCondition="result[0] >= 0.9"), "successCondition"),
    ],
)
def test_should_fail_on_changed_metric_settings(change: Any, message: str) -> None:
    template = only(CANARY / "analysistemplate.yaml")
    change(template["spec"]["metrics"][0])
    assert any(message in p for p in analysis_problems(template)), analysis_problems(template)
