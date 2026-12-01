"""Render the platform artefacts with the justfile's pinned tool images, in hardened containers.

Usage (through the recipes, which pass the pins and the container runtime as environment variables):
    python -m scripts.platform_integration.render workload [image=<image reference>]
    python -m scripts.platform_integration.render manifests sha=<40-hex sha> [components=<a,b>] [repository=<repo>]
    python -m scripts.platform_integration.render check

`workload` converts `workload.yaml` with the pinned OpenChoreo CLI, offline, and prints the Workload.
`manifests` writes a generated overlay to build/render/ (the base, the named components, the image
`<repository>:<sha>` and the `commit-sha` annotation) and prints what the pinned kustomize builds from it.
`check` (behind `just check-manifests`) renders every combination into build/manifests/, validates them
with kubeconform, unit-tests the canary queries with promtool and runs tests/manifests on the output.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import IO, Any

import yaml

from scripts.platform_integration import common

BASE = Path("deploy/kubernetes/base")
COMPONENTS = Path("deploy/kubernetes/components")
RENDER = Path("build/render")
OUTPUT = Path("build/manifests")
CANARY_TEMPLATE = Path("deploy/kubernetes/components/canary/analysistemplate.yaml")
# name, components, name prefix: every combination check-manifests renders and validates.
VARIANTS = (
    ("base", (), ""),
    ("monitoring", ("monitoring",), ""),
    ("canary", ("monitoring", "canary"), ""),
    ("prefixed", ("monitoring", "canary"), "demo-"),
)
# Argument values for the promtool cases; the template's own defaults fill in the rest.
TEST_ARGUMENTS = {"namespace": "demo", "canary-hash": "canary1"}
PLACEHOLDER = re.compile(r"\{\{args\.([A-Za-z0-9_-]+)\}\}")
# A lower-case image repository without tag or digest: registry[:port]/path.
REPOSITORY = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*(?::[0-9]+)?(?:/[a-z0-9]+(?:[._-]+[a-z0-9]+)*)*$")

# A tmpfs inside the tool container (occ and promtool write there), never a host path.
CONTAINER_TMP = "/tmp"  # noqa: S108
IMAGE_REFERENCE = re.compile(
    r"^[a-z0-9]+(?:[._-][a-z0-9]+)*(?::[0-9]+)?(?:/[a-z0-9]+(?:[._-]+[a-z0-9]+)*)*"
    r"(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?(?:@sha256:[0-9a-f]{64})?$"
)


def hardened(user: str, *, network: bool = False, tmp: bool = False) -> list[str]:
    """`run` flags shared by every tool container: removed on exit, read-only, unprivileged, as the caller."""
    flags = ["run", "--rm", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "-u", user]
    if not network:
        flags += ["--network", "none"]
    if tmp:
        flags += ["--tmpfs", CONTAINER_TMP]
    return flags


def occ_command(runtime: str, occ_image: str, root: Path, app: str, image: str, user: str) -> list[str]:
    """Convert workload.yaml with occ: no API call is made without --mode, so no network is needed."""
    return [
        runtime,
        *hardened(user, tmp=True),
        "-e",
        f"HOME={CONTAINER_TMP}",
        "-v",
        f"{root}:/work:ro",
        "-w",
        "/work",
        occ_image,
        "workload",
        "create",
        "--descriptor",
        "workload.yaml",
        "-n",
        "default",
        "-p",
        app,
        "-c",
        app,
        "--image",
        image,
    ]


def check_image(image: str) -> str:
    if not IMAGE_REFERENCE.fullmatch(image):
        raise common.PlatformError(f"image '{image}' is not an image reference such as ghcr.io/<owner>/<repo>:<sha>")
    return image


def execute(command: list[str], output: IO[str] | None = None) -> int:
    """Run a tool container, showing the command on stderr; stdout goes to `output` (default: ours)."""
    common.say("+ " + " ".join(command))
    sys.stdout.flush()
    return subprocess.run(command, stdout=output, check=False).returncode


def render_workload(root: Path, image: str | None, output: IO[str] | None = None) -> int:
    """Print the Workload that workload.yaml converts to, for `image` (default: the image of HEAD)."""
    app = common.app_name(root)
    reference = check_image(image) if image else f"{common.image_repository(root)}:{common.head_sha(root)}"
    command = occ_command(
        common.tool("CONTAINER_RUNTIME"), common.tool("OCC_IMAGE"), root, app, reference, common.container_user()
    )
    return execute(command, output)


def available_components(root: Path) -> list[str]:
    """The kustomize components under deploy/kubernetes/components/, by directory name."""
    directory = root / COMPONENTS
    return sorted(p.parent.name for p in directory.glob("*/kustomization.yaml")) if directory.is_dir() else []


def check_components(text: str, root: Path) -> list[str]:
    """Split a comma-separated component list and refuse names that are not components."""
    names = list(dict.fromkeys(name.strip() for name in text.split(",") if name.strip()))
    available = available_components(root)
    unknown = [name for name in names if name not in available]
    if unknown:
        raise common.PlatformError(
            f"unknown component {', '.join(unknown)}; available components: {', '.join(available) or 'none'}"
        )
    return names


def check_repository(repository: str) -> str:
    if not REPOSITORY.fullmatch(repository):
        raise common.PlatformError(
            f"repository '{repository}' must be a lower-case image repository without a tag or digest, "
            "such as registry.example.org/team/orders-api"
        )
    return repository


def overlay(
    root: Path, directory: Path, sha: str, components: list[str], repository: str, name_prefix: str = ""
) -> dict[str, Any]:
    """The generated kustomization: the base, the components, the image and the commit-sha annotation."""

    def relative(target: Path) -> str:
        return Path(os.path.relpath(root / target, root / directory)).as_posix()

    document: dict[str, Any] = {
        "apiVersion": "kustomize.config.k8s.io/v1beta1",
        "kind": "Kustomization",
        "resources": [relative(BASE)],
    }
    if components:
        document["components"] = [relative(COMPONENTS / name) for name in components]
    if name_prefix:
        document["namePrefix"] = name_prefix
    document["images"] = [{"name": "app-image", "newName": repository, "newTag": sha}]
    document["commonAnnotations"] = {"commit-sha": sha}
    return document


def write_overlay(root: Path, directory: Path, document: dict[str, Any]) -> None:
    target = root / directory
    target.mkdir(parents=True, exist_ok=True)
    header = "# Generated by `just render-manifests`; do not edit.\n"
    text = header + yaml.safe_dump(document, sort_keys=False, default_flow_style=False)
    (target / "kustomization.yaml").write_text(text, encoding="utf-8")


def kustomize_command(runtime: str, kustomize_image: str, root: Path, directory: Path, user: str) -> list[str]:
    """Build an overlay with kustomize: offline, read-only, the repository mounted read-only."""
    return [
        runtime,
        *hardened(user),
        "-v",
        f"{root}:/work:ro",
        kustomize_image,
        "build",
        f"/work/{directory.as_posix()}",
    ]


def render_manifests(
    root: Path,
    values: dict[str, str],
    output: IO[str] | None = None,
    directory: Path = RENDER,
    name_prefix: str = "",
) -> int:
    """Validate the arguments, write the overlay and print the kustomize build of it."""
    common.require(values, "sha")
    sha = common.check_sha(values["sha"].strip())
    components = check_components(values.get("components", ""), root)
    repository = check_repository(values["repository"].strip()) if values.get("repository") else None
    document = overlay(root, directory, sha, components, repository or common.image_repository(root), name_prefix)
    write_overlay(root, directory, document)
    runtime, image = common.tool("CONTAINER_RUNTIME"), common.tool("KUSTOMIZE_IMAGE")
    return execute(kustomize_command(runtime, image, root, directory, common.container_user()), output)


def kubeconform_command(
    runtime: str, kubeconform_image: str, output: Path, files: list[str], user: str, schemas: dict[str, str]
) -> list[str]:
    """Validate rendered files strictly against the pinned schemas; network only to fetch the schemas."""
    return [
        runtime,
        *hardened(user, network=True),
        "-v",
        f"{output}:/manifests:ro",
        kubeconform_image,
        "-strict",
        "-summary",
        "-kubernetes-version",
        schemas["version"],
        "-schema-location",
        schemas["kubernetes"],
        "-schema-location",
        schemas["crds"],
        *(f"/manifests/{name}" for name in files),
    ]


def promtool_command(runtime: str, promtool_image: str, output: Path, test_file: str, user: str) -> list[str]:
    """Run `promtool test rules` from the pinned Prometheus image, offline."""
    return [
        runtime,
        *hardened(user, tmp=True),
        "-w",
        CONTAINER_TMP,
        "-v",
        f"{output}:/manifests:ro",
        "--entrypoint",
        "/bin/promtool",
        promtool_image,
        "test",
        "rules",
        f"/manifests/{test_file}",
    ]


def resolve(query: str, arguments: dict[str, str]) -> str:
    """Substitute `{{args.<name>}}` placeholders as Argo Rollouts does, failing on an unknown argument."""

    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in arguments:
            raise common.PlatformError(f"the query uses {{{{args.{name}}}}}, which has no value")
        return arguments[name]

    return PLACEHOLDER.sub(value, query)


def analysis_queries(template: dict[str, Any]) -> dict[str, str]:
    """Each metric's query from an AnalysisTemplate, with the test argument values substituted."""
    arguments = {a["name"]: a["value"] for a in template["spec"].get("args") or [] if "value" in a}
    arguments.update(TEST_ARGUMENTS)
    return {
        metric["name"]: resolve(metric["provider"]["prometheus"]["query"], arguments).strip()
        for metric in template["spec"]["metrics"]
        if "prometheus" in (metric.get("provider") or {})
    }


def _series(metric: str, hash_value: str, values: str, **labels: str) -> dict[str, str]:
    selector = {"namespace": TEST_ARGUMENTS["namespace"], "rollouts_pod_template_hash": hash_value, **labels}
    text = ",".join(f'{key}="{value}"' for key, value in selector.items())
    return {"series": f"{metric}{{{text}}}", "values": values}


def promtool_tests(queries: dict[str, str]) -> dict[str, Any]:
    """The `promtool test rules` cases for both canary metrics, as a document to write as YAML."""
    canary, stable = TEST_ARGUMENTS["canary-hash"], "stable1"
    requests = "http_requests_total"
    ok = {"method": "GET", "route": "/greetings/{name}", "status": "200"}
    error = {**ok, "status": "500"}
    moving, flat = "0+60x40", "100+0x40"
    success_cases = [
        ("no series", [], 1),
        ("flat counters", [_series(requests, canary, flat, **ok), _series(requests, canary, flat, **error)], 1),
        ("canary half 5xx", [_series(requests, canary, moving, **ok), _series(requests, canary, moving, **error)], 0.5),
        ("canary only 5xx", [_series(requests, canary, moving, **error)], 0),
        (
            "only the stable hash failing",
            [_series(requests, stable, moving, **error), _series(requests, canary, moving, **ok)],
            1,
        ),
    ]
    guard_cases = [
        ("canary up 1", [_series("up", canary, "1x40"), _series("up", stable, "1x40")], 1),
        ("canary up 0", [_series("up", canary, "0x40"), _series("up", stable, "1x40")], 0),
        ("no up series for the canary hash", [_series("up", stable, "1x40")], 0),
    ]
    tests = []
    for metric, cases in (("success-rate", success_cases), ("canary-scraped", guard_cases)):
        for name, series, expected in cases:
            tests.append(
                {
                    "name": f"{metric}: {name}",
                    "interval": "15s",
                    "input_series": series,
                    "promql_expr_test": [
                        {
                            "expr": queries[metric],
                            "eval_time": "5m",
                            "exp_samples": [{"labels": "{}", "value": expected}],
                        }
                    ],
                }
            )
    return {"rule_files": [], "evaluation_interval": "1m", "tests": tests}


def head_or_placeholder(root: Path) -> str:
    try:
        return common.head_sha(root)
    except common.PlatformError:
        return "0" * 40


def step(title: str) -> None:
    common.say(f"==> {title}")


def check(root: Path) -> int:
    """Render every combination and the Workload, then kubeconform, promtool and tests/manifests."""
    output = root / OUTPUT
    shutil.rmtree(output, ignore_errors=True)
    output.mkdir(parents=True)
    sha, repository = head_or_placeholder(root), common.image_repository(root)
    for name, components, prefix in VARIANTS:
        parts = " + ".join(("base", *components)) + (f" with namePrefix {prefix}" if prefix else "")
        step(f"render {name}: {parts}")
        with (output / f"{name}.yaml").open("w", encoding="utf-8") as handle:
            values = {"sha": sha, "components": ",".join(components)}
            if render_manifests(root, values, handle, directory=RENDER / name, name_prefix=prefix):
                raise common.PlatformError(f"kustomize could not render {name}")
    step("render the OpenChoreo Workload")
    with (output / "workload.yaml").open("w", encoding="utf-8") as handle:
        if render_workload(root, f"{repository}:{sha}", handle):
            raise common.PlatformError("occ could not convert workload.yaml")
    facts = {"sha": sha, "repository": repository, "app": common.app_name(root), "prefix": VARIANTS[-1][2]}
    (output / "render.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
    runtime, user = common.tool("CONTAINER_RUNTIME"), common.container_user()
    step("kubeconform (strict, pinned schemas)")
    schemas = {
        "version": common.tool("K8S_SCHEMA_VERSION"),
        "kubernetes": common.tool("K8S_SCHEMA_URL"),
        "crds": common.tool("CRD_SCHEMA_URL"),
    }
    files = [f"{name}.yaml" for name, _, _ in VARIANTS]
    if execute(kubeconform_command(runtime, common.tool("KUBECONFORM_IMAGE"), output, files, user, schemas)):
        raise common.PlatformError("kubeconform rejected the rendered manifests")
    step("promtool test rules (canary analysis queries)")
    (template,) = [
        doc
        for doc in yaml.safe_load_all((output / "canary.yaml").read_text())
        if doc and doc["kind"] == "AnalysisTemplate"
    ]
    tests = promtool_tests(analysis_queries(template))
    (output / "analysis-test.yml").write_text(yaml.safe_dump(tests, sort_keys=False, width=4096), encoding="utf-8")
    if execute(promtool_command(runtime, common.tool("PROMTOOL_IMAGE"), output, "analysis-test.yml", user)):
        raise common.PlatformError("promtool: the canary analysis queries gave unexpected results")
    step("pytest tests/manifests")
    pytest = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/manifests"]
    if subprocess.run(pytest, cwd=root, check=False).returncode:
        raise common.PlatformError("tests/manifests failed on the rendered output")
    common.say(f"check-manifests: all checks passed ({output.relative_to(root)})")
    return 0


def run(argv: list[str]) -> int:
    usage = (
        "usage: render workload [image=<ref>] | render manifests sha=<sha> [components=<a,b>] [repository=<repo>]"
        " | render check"
    )
    if not argv or argv[0] not in ("workload", "manifests", "check"):
        raise common.PlatformError(usage, common.USAGE_ERROR)
    command, arguments = argv[0], argv[1:]
    if command == "workload":
        values = common.parse_arguments(arguments, ("image",))
        return render_workload(common.ROOT, values.get("image"))
    if command == "check":
        common.parse_arguments(arguments, ())
        return check(common.ROOT)
    values = common.parse_arguments(arguments, ("sha", "components", "repository"))
    return render_manifests(common.ROOT, values)


if __name__ == "__main__":
    common.main(run, sys.argv[1:])
