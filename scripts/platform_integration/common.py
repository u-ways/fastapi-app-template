"""Shared helpers for the platform recipes: repository identity, SHA checks and `key=value` arguments.

The app name and project slug come from `catalog-info.yaml`, which the template bootstrap renames, so
nothing here names the template.
"""

import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, NoReturn

import yaml

ROOT = Path(__file__).resolve().parents[2]
CATALOG = Path("catalog-info.yaml")
SLUG_ANNOTATION = "github.com/project-slug"
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
USAGE_ERROR = 2


class PlatformError(Exception):
    """A problem the user must fix; the message says what. `code` is the exit status."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


def say(message: str) -> None:
    """Write a progress message to stderr, so stdout carries only the result."""
    sys.stderr.write(message + "\n")


def parse_arguments(argv: Sequence[str], accepted: Iterable[str]) -> dict[str, str]:
    """Parse `key=value` words. A bare word, a duplicate key or an unknown key is a usage error (exit 2)."""
    keys = tuple(accepted)
    listing = ", ".join(keys) if keys else "none"
    values: dict[str, str] = {}
    for word in argv:
        key, separator, value = word.partition("=")
        if not separator or not key:
            raise PlatformError(f"expected key=value, got '{word}'; accepted keys: {listing}", USAGE_ERROR)
        if key not in keys:
            raise PlatformError(f"unknown key '{key}'; accepted keys: {listing}", USAGE_ERROR)
        if key in values:
            raise PlatformError(f"duplicate key '{key}'; accepted keys: {listing}", USAGE_ERROR)
        values[key] = value
    return values


def require(values: dict[str, str], *keys: str) -> None:
    """Fail with a usage error when a required key is missing or empty."""
    for key in keys:
        if not values.get(key, "").strip():
            raise PlatformError(f"{key}=<value> is required", USAGE_ERROR)


def load_catalog(root: Path = ROOT) -> dict[str, Any]:
    """Return the parsed `catalog-info.yaml`."""
    path = root / CATALOG
    if not path.is_file():
        raise PlatformError(f"{CATALOG} is missing; it names the app and its repository")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise PlatformError(f"{CATALOG} is not a YAML mapping")
    return data


def app_name(root: Path = ROOT) -> str:
    """The app name: `metadata.name` of `catalog-info.yaml`."""
    name = (load_catalog(root).get("metadata") or {}).get("name")
    if not isinstance(name, str) or not name:
        raise PlatformError(f"{CATALOG} has no metadata.name")
    return name


def project_slug(root: Path = ROOT) -> str:
    """The `<owner>/<repo>` slug from the `github.com/project-slug` annotation of `catalog-info.yaml`."""
    annotations = (load_catalog(root).get("metadata") or {}).get("annotations") or {}
    slug = annotations.get(SLUG_ANNOTATION)
    if not isinstance(slug, str) or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", slug):
        raise PlatformError(f"{CATALOG} needs the annotation {SLUG_ANNOTATION}: <owner>/<repo>")
    return slug


def image_repository(root: Path = ROOT) -> str:
    """The image repository CI publishes to: `ghcr.io/` plus the lower-cased project slug."""
    return f"ghcr.io/{project_slug(root).lower()}"


def check_sha(sha: str) -> str:
    """Return `sha` when it is a full 40-character lower-case commit SHA, otherwise fail."""
    if not FULL_SHA.fullmatch(sha):
        raise PlatformError(f"'{sha}' is not a commit SHA: a full 40-character lower-case SHA is required")
    return sha


def head_sha(root: Path = ROOT) -> str:
    """The full SHA of HEAD."""
    result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise PlatformError("cannot read HEAD with git rev-parse; pass sha=<40-hex sha>")
    return check_sha(result.stdout.strip())


def container_user() -> str:
    """The calling user as `uid:gid`, so tool containers never run as root and write nothing as root."""
    getuid = getattr(os, "getuid", None)
    getgid = getattr(os, "getgid", None)
    if getuid is None or getgid is None:
        return "65534:65534"
    return f"{getuid()}:{getgid()}"


def tool(name: str) -> str:
    """The value of a tool setting the recipe passes as an environment variable (for example OCC_IMAGE)."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise PlatformError(f"{name} is not set; run this through its just recipe")
    return value


def main(run: Callable[[list[str]], int], argv: Sequence[str]) -> NoReturn:
    """Run `run(argv)` and exit with its status, turning a PlatformError into a message and its code."""
    try:
        code = run(list(argv))
    except PlatformError as error:
        sys.stderr.write(f"error: {error}\n")
        sys.exit(error.code)
    sys.exit(code)
