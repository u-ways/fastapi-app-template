"""Readers for the repository's own files, shared by the contract tests."""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / ".github" / "template" / "bootstrap.json"

_HEADER = re.compile(r"^@?(?P<name>[A-Za-z_][A-Za-z0-9_-]*)(?P<params>(?:\s+[^:]*?)?)\s*:(?!=)")
_PARAM = re.compile(r"(?P<prefix>[*+]?\$?)(?P<name>[A-Za-z_][A-Za-z0-9_-]*)(?:=(?:\"[^\"]*\"|'[^']*'|\S+))?")
_NOT_RECIPE = ("set ", "export ", "alias ", "import ", "mod ", "#", "[")


@dataclass
class Recipe:
    """A recipe read from the justfile: its name, parameter names, attributes and body lines."""

    name: str
    params: list[str]
    attributes: list[str]
    body: list[str] = field(default_factory=list)


def read_text(relative: str) -> str:
    """Return the text of a repository file."""
    return (ROOT / relative).read_text(encoding="utf-8")


def pyproject() -> dict[str, Any]:
    """Return the parsed pyproject.toml."""
    return tomllib.loads(read_text("pyproject.toml"))


def is_template() -> bool:
    """Return whether this tree is the template itself (the bootstrap manifest is present)."""
    return MANIFEST.exists()


def parse_justfile(text: str) -> list[Recipe]:
    """Parse recipes (name, parameters, attributes and body) from justfile text."""
    recipes: list[Recipe] = []
    attributes: list[str] = []
    current: Recipe | None = None
    for line in text.splitlines():
        if line.startswith((" ", "\t")):
            if current is not None:
                current.body.append(line.strip())
            continue
        current = None
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            attributes.append(stripped)
            continue
        if not stripped or stripped.startswith(_NOT_RECIPE) or ":=" in stripped:
            if not stripped.startswith("#"):
                attributes = []
            continue
        match = _HEADER.match(line)
        if match is None:
            continue
        params = [m.group("name") for m in _PARAM.finditer(match.group("params"))]
        current = Recipe(name=match.group("name"), params=params, attributes=attributes)
        recipes.append(current)
        attributes = []
    return recipes


def recipes() -> list[Recipe]:
    """Return the recipes of the repository's justfile."""
    return parse_justfile(read_text("justfile"))
