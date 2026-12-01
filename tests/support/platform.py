"""Readers and rule checks for the platform-facing files, shared by the unit tier and tests/manifests.

Names come from the files themselves (the app name from `catalog-info.yaml`), never from the template,
so the checks stay valid after the bootstrap renames a generated repository.
"""

import json
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from tests.support.repository import ROOT

DESCRIPTOR = "workload.yaml"
DESCRIPTOR_SCHEMA = ROOT / "tests" / "unit" / "platform_integration" / "schemas" / "workload-descriptor.schema.json"
URL_RULE = re.compile(r"^[a-z][a-z0-9+.-]*://")
HOST_RULE = re.compile(r"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+:[0-9]{1,5}$")
SECRET_SUFFIXES = ("_TOKEN", "_PASSWORD", "_SECRET")
SERVICE_PORT = 8080


def load_yaml(path: Path) -> Any:
    """Parse one YAML document."""
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_documents(path: Path) -> list[dict[str, Any]]:
    """Parse every non-empty YAML document of a file."""
    return [doc for doc in yaml.safe_load_all(path.read_text(encoding="utf-8")) if doc]


def app_name(root: Path = ROOT) -> str:
    """The app name: `metadata.name` of `catalog-info.yaml`."""
    name = load_yaml(root / "catalog-info.yaml")["metadata"]["name"]
    assert isinstance(name, str), "catalog-info.yaml metadata.name is a string"
    return name


def env_entries(descriptor: dict[str, Any]) -> list[dict[str, Any]]:
    """The descriptor's `configurations.env` entries."""
    entries = (descriptor.get("configurations") or {}).get("env") or []
    return [e for e in entries if isinstance(e, dict)]


def env_value(descriptor: dict[str, Any], name: str) -> Any:
    """The literal value of a descriptor env entry, or None when it is absent."""
    return next((e.get("value") for e in env_entries(descriptor) if e.get("name") == name), None)


def _where(path: Iterator[Any] | Any) -> str:
    parts = [str(p) for p in path]
    return ".".join(parts) if parts else "the top level"


def schema_problems(descriptor: Any) -> list[str]:
    """Check the descriptor against the transcribed upstream schema, naming unknown keys."""
    validator = Draft202012Validator(json.loads(DESCRIPTOR_SCHEMA.read_text()))
    problems = []
    for error in sorted(validator.iter_errors(descriptor), key=lambda e: list(e.absolute_path)):
        where = _where(error.absolute_path)
        if error.validator == "additionalProperties" and isinstance(error.instance, dict):
            allowed = set(error.schema.get("properties", {}))
            for key in sorted(k for k in error.instance if k not in allowed):
                problems.append(f"{DESCRIPTOR}: unknown key '{key}' at {where} (not in the descriptor format)")
        else:
            problems.append(f"{DESCRIPTOR}: {error.message} at {where}")
    return problems


def endpoint_problems(descriptor: dict[str, Any]) -> list[str]:
    """Exactly one endpoint: `http`, type `HTTP`, port 8080, `external`, no different `targetPort`."""
    endpoints = descriptor.get("endpoints") or []
    if len(endpoints) != 1:
        return [f"{DESCRIPTOR}: expected exactly one endpoint, found {len(endpoints)}"]
    (endpoint,) = endpoints
    expected = {"name": "http", "type": "HTTP", "port": SERVICE_PORT}
    problems = [
        f"{DESCRIPTOR}: endpoint {key} is {endpoint.get(key)!r}, expected {value!r}"
        for key, value in expected.items()
        if endpoint.get(key) != value
    ]
    if "external" not in (endpoint.get("visibility") or []):
        problems.append(f"{DESCRIPTOR}: endpoint visibility must include 'external'")
    if endpoint.get("targetPort", endpoint.get("port")) != endpoint.get("port"):
        problems.append(f"{DESCRIPTOR}: endpoint targetPort must be absent or equal to port")
    return problems


def duplicate_problems(descriptor: dict[str, Any]) -> list[str]:
    """Each variable once: occ keeps every entry and Kubernetes applies the last, which the checks never see."""
    counts = Counter(str(entry.get("name")) for entry in env_entries(descriptor))
    return [
        f"{DESCRIPTOR}: {name} is declared {count} times; declare each variable once"
        for name, count in sorted(counts.items())
        if count > 1
    ]


def env_problems(descriptor: dict[str, Any]) -> list[str]:
    """Each variable once; only environment-independent literals; secrets through secretKeyRef; the switches."""
    problems = duplicate_problems(descriptor)
    for entry in env_entries(descriptor):
        name, value = str(entry.get("name")), entry.get("value")
        secret_ref = (entry.get("valueFrom") or {}).get("secretKeyRef")
        if name.endswith(SECRET_SUFFIXES) and ("value" in entry or not secret_ref):
            problems.append(f"{DESCRIPTOR}: {name} is a secret; give it valueFrom.secretKeyRef, not a literal value")
        if not isinstance(value, str):
            continue
        if URL_RULE.match(value.strip()):
            problems.append(
                f"{DESCRIPTOR}: {name} holds a URL ({value}); the URL rule keeps URLs out of the descriptor"
            )
        elif HOST_RULE.match(value.strip()):
            problems.append(
                f"{DESCRIPTOR}: {name} holds a host and port ({value}); the host rule keeps them out of the descriptor"
            )
    for name, expected in (("FAULT_EVERY", "0"), ("METRICS_ENABLED", "true")):
        if env_value(descriptor, name) != expected:
            problems.append(f'{DESCRIPTOR}: {name} must be declared with value "{expected}"')
    app = (descriptor.get("metadata") or {}).get("name")
    if env_value(descriptor, "OIDC_AUDIENCE") != app:
        problems.append(f"{DESCRIPTOR}: OIDC_AUDIENCE must be declared with the app name {app!r}")
    return problems


def schema_file_problems(descriptor: dict[str, Any], root: Path) -> list[str]:
    return [
        f"{DESCRIPTOR}: schemaFile {e['schemaFile']} does not exist"
        for e in descriptor.get("endpoints") or []
        if isinstance(e, dict) and e.get("schemaFile") and not (root / e["schemaFile"]).is_file()
    ]


def descriptor_problems(descriptor: Any, root: Path = ROOT) -> list[str]:
    """Every rule the workload descriptor must meet."""
    problems = schema_problems(descriptor)
    if not isinstance(descriptor, dict):
        return problems
    return problems + endpoint_problems(descriptor) + env_problems(descriptor) + schema_file_problems(descriptor, root)


LIFECYCLES = ("experimental", "production", "deprecated")


def catalog_problems(entity: Any, app: str, slug: str) -> list[str]:
    """Check the Backstage entity in catalog-info.yaml: kind, name, lifecycle, owner and project slug."""
    from scripts.platform_integration.ownership import OWNER_PREFIX, TEAM, TEAM_RULE

    where = "catalog-info.yaml"
    if not isinstance(entity, dict):
        return [f"{where} is not a YAML mapping"]
    metadata, spec = entity.get("metadata") or {}, entity.get("spec") or {}
    problems = []
    if entity.get("apiVersion") != "backstage.io/v1alpha1" or entity.get("kind") != "Component":
        problems.append(f"{where}: the entity must be a backstage.io/v1alpha1 Component")
    if metadata.get("name") != app:
        problems.append(f"{where}: metadata.name is {metadata.get('name')!r}, expected the app name {app!r}")
    if "description" in metadata:
        problems.append(f"{where}: remove metadata.description; the bootstrap cannot write it safely as YAML")
    if spec.get("type") != "service":
        problems.append(f"{where}: spec.type must be service")
    if spec.get("lifecycle") not in LIFECYCLES:
        problems.append(
            f"{where}: spec.lifecycle is {spec.get('lifecycle')!r}; allowed values: {', '.join(LIFECYCLES)}"
        )
    owner = str(spec.get("owner"))
    if not (owner.startswith(OWNER_PREFIX) and TEAM.fullmatch(owner.removeprefix(OWNER_PREFIX))):
        problems.append(f"{where}: spec.owner {owner!r} must be {OWNER_PREFIX}<team>, where {TEAM_RULE}")
    actual_slug = (metadata.get("annotations") or {}).get("github.com/project-slug")
    if actual_slug != slug:
        problems.append(f"{where}: github.com/project-slug is {actual_slug!r}, expected {slug!r}")
    return problems


def codeowners_problems(text: str, where: str = ".github/CODEOWNERS") -> list[str]:
    """The first rule is `*` with one or more owners, each `@login` or `@org/team`."""
    from scripts.platform_integration.ownership import OWNER

    rules = [
        (number, line.split("#", 1)[0].split())
        for number, line in enumerate(text.splitlines(), start=1)
        if line.strip() and not line.strip().startswith("#")
    ]
    if not rules or rules[0][1][0] != "*":
        return [f"{where}: the first rule must be the default rule '*'"]
    number, (_, *owners) = rules[0]
    problems = [] if owners else [f"{where}:{number}: the '*' rule lists no owner"]
    problems += [
        f"{where}:{number}: '{owner}' is not an @login or @org/team owner"
        for owner in owners
        if not (owner.startswith("@") and OWNER.fullmatch(owner[1:]))
    ]
    return problems


MANIFESTS = ROOT / "deploy" / "kubernetes"
WORKLOAD_KINDS = ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job", "Rollout")
EXPECTED_PROBES = {
    "livenessProbe": "/health/liveness",
    "readinessProbe": "/health",
    "startupProbe": "/health/liveness",
}


def manifest_documents(root: Path = ROOT) -> list[tuple[Path, dict[str, Any]]]:
    """Every Kubernetes object under deploy/kubernetes/ (kustomize's own files excluded), with its file."""
    found = []
    for path in sorted((root / "deploy" / "kubernetes").rglob("*.yaml")):
        for document in load_documents(path):
            if not str(document.get("apiVersion", "")).startswith("kustomize.config.k8s.io/"):
                found.append((path.relative_to(root), document))
    return found


def pod_templates(document: dict[str, Any]) -> list[dict[str, Any]]:
    """The pod spec of a workload: a Pod's spec, or `spec.template.spec` (Rollouts with workloadRef have none)."""
    if document.get("kind") == "Pod":
        return [document.get("spec") or {}]
    if document.get("kind") in WORKLOAD_KINDS:
        template = (document.get("spec") or {}).get("template")
        if isinstance(template, dict):
            return [template.get("spec") or {}]
    return []


def _resource(document: dict[str, Any]) -> str:
    return f"{document.get('kind')}/{(document.get('metadata') or {}).get('name')}"


def admission_problems(path: Path, document: dict[str, Any]) -> list[str]:
    """The platform's admission rules (restricted pod profile, requests and limits) for one object."""
    where = f"{path}: {_resource(document)}"
    problems = []
    for pod in pod_templates(document):
        security = pod.get("securityContext") or {}
        expected_pod = {"runAsNonRoot": True, "runAsUser": 65534, "runAsGroup": 65534}
        for field, value in expected_pod.items():
            if security.get(field) != value:
                problems.append(f"{where}: pod securityContext.{field} must be {value}")
        if (security.get("seccompProfile") or {}).get("type") != "RuntimeDefault":
            problems.append(f"{where}: pod securityContext.seccompProfile.type must be RuntimeDefault")
        if pod.get("automountServiceAccountToken") is not False:
            problems.append(f"{where}: pod automountServiceAccountToken must be false")
        for container in (pod.get("initContainers") or []) + (pod.get("containers") or []):
            at = f"{where} container {container.get('name')}"
            context = container.get("securityContext") or {}
            for field, value in (("allowPrivilegeEscalation", False), ("privileged", False)):
                if context.get(field) is not value:
                    problems.append(f"{at}: securityContext.{field} must be {str(value).lower()}")
            if context.get("readOnlyRootFilesystem") is not True:
                problems.append(f"{at}: securityContext.readOnlyRootFilesystem must be true")
            if "ALL" not in ((context.get("capabilities") or {}).get("drop") or []):
                problems.append(f"{at}: securityContext.capabilities.drop must include ALL")
            resources = container.get("resources") or {}
            for kind in ("requests", "limits"):
                for name in ("cpu", "memory"):
                    if not (resources.get(kind) or {}).get(name):
                        problems.append(f"{at}: resources.{kind}.{name} is missing")
    return problems


def probe_problems(path: Path, document: dict[str, Any]) -> list[str]:
    """Liveness and start-up on /health/liveness, readiness on /health, all HTTP on port `http`."""
    problems = []
    for pod in pod_templates(document):
        for container in pod.get("containers") or []:
            at = f"{path}: {_resource(document)} container {container.get('name')}"
            for probe, expected in EXPECTED_PROBES.items():
                get = (container.get(probe) or {}).get("httpGet") or {}
                if get.get("path") != expected or get.get("port") != "http":
                    problems.append(f"{at}: {probe} must be an httpGet of {expected} on port http")
    return problems


CANARY = ROOT / "deploy" / "kubernetes" / "components" / "canary"
MONITORING = ROOT / "deploy" / "kubernetes" / "components" / "monitoring"
QUERY_FIXTURES = ROOT / "tests" / "unit" / "platform_integration" / "fixtures"


def collapse(query: str) -> str:
    """A PromQL query with comment lines dropped and every run of whitespace collapsed to one space."""
    lines = [line for line in query.splitlines() if not line.lstrip().startswith("#")]
    return " ".join(" ".join(lines).split())


def analysis_queries(template: dict[str, Any]) -> dict[str, str]:
    """The Prometheus query of each metric of an AnalysisTemplate, by metric name."""
    return {
        metric["name"]: metric["provider"]["prometheus"]["query"]
        for metric in template["spec"]["metrics"]
        if "prometheus" in (metric.get("provider") or {})
    }


def platform_query(metric: str) -> str:
    """The platform's query for `metric`, from its verbatim fixture copy."""
    return (QUERY_FIXTURES / f"platform-{metric}.promql").read_text()
