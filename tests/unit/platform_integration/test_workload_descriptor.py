"""workload.yaml is a valid OpenChoreo workload descriptor that holds only environment-independent values."""

import copy
import json
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from tests.support.platform import DESCRIPTOR, DESCRIPTOR_SCHEMA, descriptor_problems, load_yaml
from tests.support.repository import ROOT


@pytest.fixture
def descriptor() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(ROOT / DESCRIPTOR)
    return copy.deepcopy(data)


def set_env(descriptor: dict[str, Any], name: str, value: str) -> dict[str, Any]:
    entries = descriptor["configurations"]["env"]
    entries[:] = [e for e in entries if e["name"] != name] + [{"name": name, "value": value}]
    return descriptor


def test_should_keep_a_valid_schema() -> None:
    Draft202012Validator.check_schema(json.loads(DESCRIPTOR_SCHEMA.read_text()))


def test_should_meet_every_descriptor_rule(descriptor: dict[str, Any]) -> None:
    assert descriptor_problems(descriptor) == [], f"{DESCRIPTOR} meets the contract"


def test_should_reject_an_unknown_top_level_key(descriptor: dict[str, Any]) -> None:
    descriptor["probes"] = {"liveness": "/health/liveness"}
    problems = descriptor_problems(descriptor)
    assert any(DESCRIPTOR in p and "unknown key 'probes'" in p for p in problems), problems


def test_should_reject_an_unknown_nested_key(descriptor: dict[str, Any]) -> None:
    descriptor["endpoints"][0]["protocol"] = "http"
    assert any("unknown key 'protocol' at endpoints.0" in p for p in descriptor_problems(descriptor))


def test_should_reject_an_unknown_visibility(descriptor: dict[str, Any]) -> None:
    descriptor["endpoints"][0]["visibility"] = ["public"]
    assert any("'public' is not one of" in p for p in descriptor_problems(descriptor))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["endpoints"].append(dict(d["endpoints"][0], name="admin")), "exactly one endpoint, found 2"),
        (lambda d: d.update(endpoints=[]), "exactly one endpoint, found 0"),
        (lambda d: d["endpoints"][0].update(name="api"), "endpoint name is 'api', expected 'http'"),
        (lambda d: d["endpoints"][0].update(type="gRPC"), "endpoint type is 'gRPC', expected 'HTTP'"),
        (lambda d: d["endpoints"][0].update(port=9090), "endpoint port is 9090, expected 8080"),
        (lambda d: d["endpoints"][0].update(visibility=["project"]), "visibility must include 'external'"),
        (lambda d: d["endpoints"][0].update(targetPort=9090), "targetPort must be absent or equal to port"),
    ],
)
def test_should_require_one_http_endpoint_on_8080(descriptor: dict[str, Any], change: Any, message: str) -> None:
    change(descriptor)
    problems = descriptor_problems(descriptor)
    assert any(message in p for p in problems), problems


@pytest.mark.parametrize("value", ["https://idp.example.org", "postgres://db:5432/app"])
def test_should_reject_a_url(descriptor: dict[str, Any], value: str) -> None:
    problems = descriptor_problems(set_env(descriptor, "UPSTREAM", value))
    assert any("UPSTREAM" in p and "URL rule" in p for p in problems), problems


@pytest.mark.parametrize("value", ["db.internal:5432", " db.internal:5432\n"])
def test_should_reject_a_host_and_port(descriptor: dict[str, Any], value: str) -> None:
    problems = descriptor_problems(set_env(descriptor, "DB_ADDRESS", value))
    assert any("DB_ADDRESS" in p and "host rule" in p for p in problems), problems


@pytest.mark.parametrize("value", ["8080", "info", "orders.read orders.write", "1.5"])
def test_should_accept_plain_values(descriptor: dict[str, Any], value: str) -> None:
    assert descriptor_problems(set_env(descriptor, "PLAIN", value)) == [], f"{value} is environment-independent"


@pytest.mark.parametrize("name", ["DB_PASSWORD", "API_TOKEN", "SIGNING_SECRET"])
def test_should_require_secret_key_refs_for_secrets(descriptor: dict[str, Any], name: str) -> None:
    problems = descriptor_problems(set_env(descriptor, name, "hunter2"))
    assert any(name in p and "secretKeyRef" in p for p in problems), problems


def test_should_accept_a_secret_key_ref(descriptor: dict[str, Any]) -> None:
    descriptor["configurations"]["env"].append(
        {"name": "DB_PASSWORD", "valueFrom": {"secretKeyRef": {"name": "db", "key": "password"}}}
    )
    assert descriptor_problems(descriptor) == [], "a secretKeyRef is accepted"


@pytest.mark.parametrize(
    "entry",
    [
        {"name": "DB_PASSWORD", "value": "hunter2", "valueFrom": {}},
        {"name": "DB_PASSWORD", "valueFrom": {}},
        {"name": "DB_PASSWORD", "valueFrom": {"path": "/etc/secrets/db"}},
        {"name": "DB_PASSWORD", "value": "hunter2", "valueFrom": {"secretKeyRef": {"name": "db", "key": "password"}}},
    ],
    ids=["literal-with-empty-value-from", "empty-value-from", "path", "literal-with-secret-key-ref"],
)
def test_should_require_a_secret_key_ref_and_no_literal(descriptor: dict[str, Any], entry: dict[str, Any]) -> None:
    # given a secret that names a source other than a secretKeyRef, or a literal next to one
    descriptor["configurations"]["env"].append(entry)
    # then the secret rule still applies
    problems = descriptor_problems(descriptor)
    assert any("DB_PASSWORD" in p and "secretKeyRef" in p for p in problems), problems


@pytest.mark.parametrize(
    ("name", "value"), [("FAULT_EVERY", "2"), ("METRICS_ENABLED", "false"), ("OIDC_AUDIENCE", "something-else")]
)
def test_should_reject_a_variable_declared_twice(descriptor: dict[str, Any], name: str, value: str) -> None:
    # given a second entry after the valid one: occ keeps both and Kubernetes applies the last
    descriptor["configurations"]["env"].append({"name": name, "value": value})
    # then the duplicate is reported, so the first entry cannot hide the second
    problems = descriptor_problems(descriptor)
    assert f"{DESCRIPTOR}: {name} is declared 2 times; declare each variable once" in problems, problems


@pytest.mark.parametrize(("name", "value"), [("FAULT_EVERY", "2"), ("METRICS_ENABLED", "false")])
def test_should_fix_the_delivery_switches(descriptor: dict[str, Any], name: str, value: str) -> None:
    problems = descriptor_problems(set_env(descriptor, name, value))
    assert any(name in p and "must be declared" in p for p in problems), problems


def test_should_require_the_audience_to_be_the_app_name(descriptor: dict[str, Any]) -> None:
    name = descriptor["metadata"]["name"]
    problems = descriptor_problems(set_env(descriptor, "OIDC_AUDIENCE", "something-else"))
    assert f"{DESCRIPTOR}: OIDC_AUDIENCE must be declared with the app name {name!r}" in problems, problems


def test_should_require_the_audience(descriptor: dict[str, Any]) -> None:
    entries = descriptor["configurations"]["env"]
    entries[:] = [e for e in entries if e["name"] != "OIDC_AUDIENCE"]
    assert any("OIDC_AUDIENCE" in p for p in descriptor_problems(descriptor)), "a missing audience is reported"


def test_should_require_the_schema_file_to_exist(descriptor: dict[str, Any]) -> None:
    descriptor["endpoints"][0]["schemaFile"] = "docs/api/missing.json"
    problems = descriptor_problems(descriptor)
    assert f"{DESCRIPTOR}: schemaFile docs/api/missing.json does not exist" in problems, problems
