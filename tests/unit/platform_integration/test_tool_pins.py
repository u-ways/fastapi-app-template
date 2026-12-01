"""The platform recipes' tool images and schema locations are pinned exactly, in one block of the justfile."""

import re

from tests.support.repository import read_text

_ASSIGNMENT = re.compile(r'^(?P<name>[a-z][a-z0-9_]*) := "(?P<value>[^"]*)"$', re.MULTILINE)
_PINNED_IMAGE = re.compile(r"^[^@\s:]+(?::[0-9]+)?(?:/[^@\s:]+)*:[^@\s:/]+@sha256:[0-9a-f]{64}$")
_COMMIT_URL = re.compile(r"^https://[^/]+/[^/]+/[^/]+/[0-9a-f]{40}/")
TOOLS = ("kustomize_image", "kubeconform_image", "occ_image", "promtool_image")
SCHEMAS = ("k8s_schema_url", "crd_schema_url")


def pins(justfile: str) -> dict[str, str]:
    return {m.group("name"): m.group("value") for m in _ASSIGNMENT.finditer(justfile)}


def pin_problems(justfile: str) -> list[str]:
    """Return one message per tool image or schema location that is not pinned exactly."""
    values = pins(justfile)
    problems = []
    for name in TOOLS:
        value = values.get(name)
        if value is None:
            problems.append(f"justfile: {name} is missing from the tool pins")
        elif not _PINNED_IMAGE.match(value):
            problems.append(f"justfile: {name} = {value} is not pinned as name:tag@sha256:<64 hex>")
    for name in SCHEMAS:
        value = values.get(name)
        if value is None:
            problems.append(f"justfile: {name} is missing from the tool pins")
        elif not _COMMIT_URL.match(value):
            problems.append(f"justfile: {name} = {value} is not pinned to a 40-hex commit")
    if not re.fullmatch(r"\d+\.\d+\.\d+", values.get("k8s_schema_version", "")):
        problems.append("justfile: k8s_schema_version must be an exact X.Y.Z Kubernetes version")
    return problems


def test_should_pin_every_tool_image_and_schema() -> None:
    assert pin_problems(read_text("justfile")) == [], "every platform tool is pinned exactly"


def test_should_reject_a_tag_only_image_pin() -> None:
    justfile = re.sub(r'(occ_image := "[^"@]+)@sha256:[0-9a-f]{64}"', r'\1"', read_text("justfile"))
    problems = pin_problems(justfile)
    assert any("occ_image" in p and "name:tag@sha256" in p for p in problems), problems


def test_should_reject_a_schema_url_on_a_branch() -> None:
    justfile = re.sub(r"(kubernetes-json-schema/)[0-9a-f]{40}/", r"\1master/", read_text("justfile"))
    assert any("k8s_schema_url" in p for p in pin_problems(justfile)), "a branch is not a pin"


def test_should_pass_every_pin_to_the_platform_scripts() -> None:
    tools = pins(read_text("justfile"))
    environment = re.search(r"^platform_tools := (.+)$", read_text("justfile"), re.MULTILINE)
    assert environment is not None, "platform_tools carries the pins to scripts/platform_integration"
    for name in (*TOOLS, *SCHEMAS, "k8s_schema_version"):
        assert name in tools, f"{name} is pinned"
        assert f"quote({name})" in environment.group(1), f"platform_tools passes {name}"
    assert "quote(runtime)" in environment.group(1), "platform_tools passes the container runtime"
