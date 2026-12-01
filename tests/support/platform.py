"""Readers and rule checks for the platform-facing files, shared by the unit tier and tests/manifests.

Names come from the files themselves (the app name from `catalog-info.yaml`), never from the template,
so the checks stay valid after the bootstrap renames a generated repository.
"""

import json
import re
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


def env_problems(descriptor: dict[str, Any]) -> list[str]:
    """Only environment-independent literals; secrets through secretKeyRef; the fixed switches."""
    problems = []
    for entry in env_entries(descriptor):
        name, value = str(entry.get("name")), entry.get("value")
        if name.endswith(SECRET_SUFFIXES) and "valueFrom" not in entry:
            problems.append(f"{DESCRIPTOR}: {name} is a secret; give it valueFrom.secretKeyRef, not a literal value")
        if not isinstance(value, str):
            continue
        if URL_RULE.match(value):
            problems.append(
                f"{DESCRIPTOR}: {name} holds a URL ({value}); the URL rule keeps URLs out of the descriptor"
            )
        elif HOST_RULE.match(value):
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
    if not (owner.startswith(OWNER_PREFIX) and TEAM.match(owner.removeprefix(OWNER_PREFIX))):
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
        if not (owner.startswith("@") and OWNER.match(owner[1:]))
    ]
    return problems
