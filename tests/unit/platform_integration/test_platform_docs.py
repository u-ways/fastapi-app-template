"""docs/PLATFORM.md documents the platform contract with real recipes, and both READMEs link it."""

import re

import pytest

from tests.support.repository import ROOT, is_template, parse_justfile, read_text

GUIDE = "docs/PLATFORM.md"
SECTIONS = (
    "OpenChoreo",
    "Identity settings",
    "Ownership",
    "Plain Kubernetes",
    "Release evidence",
    "Canary drills",
    "Upgrading tool pins",
)
_RECIPE_MENTION = re.compile(r"`just ([a-z][a-z0-9-]*)")


def section(document: str, title: str) -> str:
    """Return the body of the `## <title>` section, or an empty string when it is missing."""
    match = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |^___$)", document, re.MULTILINE | re.DOTALL)
    return match.group(1) if match else ""


def recipe_problems(document: str, justfile: str) -> list[str]:
    """Return one message per `just <recipe>` the document names but the justfile lacks."""
    actual = {recipe.name for recipe in parse_justfile(justfile)}
    named = sorted(set(_RECIPE_MENTION.findall(document)))
    return [f"{GUIDE} names `just {name}`, which the justfile lacks" for name in named if name not in actual]


def link_problems(readme: str, where: str) -> list[str]:
    return [] if f"]({GUIDE})" in readme else [f"{where} does not link {GUIDE}"]


def test_should_have_every_contract_section() -> None:
    document = read_text(GUIDE)
    for title in SECTIONS:
        assert f"\n## {title}\n" in document, f"{GUIDE} needs the section '## {title}'"


def test_should_name_only_existing_recipes() -> None:
    assert recipe_problems(read_text(GUIDE), read_text("justfile")) == [], "every recipe named exists"


def test_should_name_a_missing_recipe() -> None:
    document = read_text(GUIDE) + "\nRun `just render-everything` first.\n"
    problems = recipe_problems(document, read_text("justfile"))
    assert problems == [f"{GUIDE} names `just render-everything`, which the justfile lacks"], problems


def test_should_link_the_guide_from_the_readme() -> None:
    assert link_problems(read_text("README.md"), "README.md") == [], "README.md links the guide"


def test_should_report_a_readme_without_the_link() -> None:
    readme = read_text("README.md").replace(f"]({GUIDE})", "]()")
    assert link_problems(readme, "README.md") == [f"README.md does not link {GUIDE}"], "the missing link"


@pytest.mark.skipif(not is_template(), reason="only the template has the generated README template")
def test_should_link_the_guide_from_the_generated_readme() -> None:
    template = (ROOT / ".github" / "template" / "README.md.tmpl").read_text()
    assert link_problems(template, "README.md.tmpl") == [], "generated READMEs link the guide"
