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
_RECIPE_COMMAND = re.compile(r"^\s*just ([a-z][a-z0-9-]*)", re.MULTILINE)
_CODE_BLOCK = re.compile(r"^```[^\n]*\n(.*?)^```", re.MULTILINE | re.DOTALL)


def section(document: str, title: str) -> str:
    """Return the body of the `## <title>` section, or an empty string when it is missing."""
    match = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |^___$)", document, re.MULTILINE | re.DOTALL)
    return match.group(1) if match else ""


def named_recipes(document: str) -> set[str]:
    """The recipes a document names: inline as `just <recipe>`, and as commands in fenced code blocks."""
    named = set(_RECIPE_MENTION.findall(document))
    for block in _CODE_BLOCK.findall(document):
        named |= set(_RECIPE_COMMAND.findall(block))
    return named


def recipe_problems(document: str, justfile: str) -> list[str]:
    """Return one message per `just <recipe>` the document names but the justfile lacks."""
    actual = {recipe.name for recipe in parse_justfile(justfile)}
    named = sorted(named_recipes(document))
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


def test_should_name_a_missing_recipe_in_a_code_block() -> None:
    # given a recipe renamed only inside a fenced code block, where no backtick precedes `just`
    document = read_text(GUIDE)
    renamed = re.sub(r"^just check-manifests ", "just validate-manifests ", document, count=1, flags=re.MULTILINE)
    assert renamed != document, f"{GUIDE} runs `just check-manifests` in a code block"
    # then the renamed command is reported
    problems = recipe_problems(renamed, read_text("justfile"))
    assert problems == [f"{GUIDE} names `just validate-manifests`, which the justfile lacks"], problems


def test_should_read_commands_only_inside_code_blocks() -> None:
    document = "Prose may start a line with\njust about anything.\n\n```sh\n  just render-everything sha=x\n```\n"
    assert named_recipes(document) == {"render-everything"}, "only the command in the code block"


def test_should_link_the_guide_from_the_readme() -> None:
    assert link_problems(read_text("README.md"), "README.md") == [], "README.md links the guide"


def test_should_report_a_readme_without_the_link() -> None:
    readme = read_text("README.md").replace(f"]({GUIDE})", "]()")
    assert link_problems(readme, "README.md") == [f"README.md does not link {GUIDE}"], "the missing link"


@pytest.mark.skipif(not is_template(), reason="only the template has the generated README template")
def test_should_link_the_guide_from_the_generated_readme() -> None:
    template = (ROOT / ".github" / "template" / "README.md.tmpl").read_text()
    assert link_problems(template, "README.md.tmpl") == [], "generated READMEs link the guide"


SUPPLIED_LIST = "The platform supplies exactly these settings per environment:"


def supplied_settings(document: str) -> list[str]:
    """The variables in the platform-supplied list of the Identity settings section."""
    body = section(document, "Identity settings")
    if SUPPLIED_LIST not in body:
        return []
    names = []
    for line in body.split(SUPPLIED_LIST, 1)[1].strip().splitlines():
        match = re.match(r"^- `([A-Z][A-Z0-9_]*)`", line)
        if match is None:
            break
        names.append(match.group(1))
    return names


def test_should_list_exactly_the_two_platform_supplied_settings() -> None:
    assert supplied_settings(read_text(GUIDE)) == ["OIDC_ISSUER", "OIDC_JWKS_URL"], "the platform supplies two"


def test_should_fail_when_a_third_setting_is_listed() -> None:
    document = read_text(GUIDE).replace(
        f"{SUPPLIED_LIST}\n\n", f"{SUPPLIED_LIST}\n\n- `OIDC_AUDIENCE`: the app name.\n", 1
    )
    assert supplied_settings(document) == ["OIDC_AUDIENCE", "OIDC_ISSUER", "OIDC_JWKS_URL"], "three are found"
    assert supplied_settings(document) != ["OIDC_ISSUER", "OIDC_JWKS_URL"], "so the contract check fails"


PREREQUISITES = (
    "rollouts.argoproj.io",
    "podmonitors.monitoring.coreos.com",
    "release:",
    "prometheus-address",
    "imagePullSecrets",
)


def prerequisite_problems(document: str) -> list[str]:
    body = section(document, "Plain Kubernetes")
    return [f"the Plain Kubernetes section of {GUIDE} must cover {term}" for term in PREREQUISITES if term not in body]


def test_should_cover_the_plain_cluster_prerequisites() -> None:
    assert prerequisite_problems(read_text(GUIDE)) == [], "CRDs, release label, address and pull secrets"


@pytest.mark.parametrize("term", PREREQUISITES)
def test_should_fail_when_a_prerequisite_is_removed(term: str) -> None:
    document = read_text(GUIDE).replace(term, "removed")
    assert f"the Plain Kubernetes section of {GUIDE} must cover {term}" in prerequisite_problems(document)


DRILL_STATEMENTS = {
    "the bearer token requirement": "with a valid bearer token",
    "the token flow": "client credentials token from the platform's identity provider",
    "the anonymous-traffic warning": "Anonymous drill traffic receives 401 responses, is never faulted and scores 1",
    "the metrics switch": "`METRICS_ENABLED` must stay `true` wherever canary analysis runs",
    "the link to the AnalysisTemplate": "(../deploy/kubernetes/components/canary/analysistemplate.yaml)",
}


def drill_problems(document: str) -> list[str]:
    body = " ".join(section(document, "Canary drills").split())
    return [
        f"the Canary drills section must state {what}" for what, text in DRILL_STATEMENTS.items() if text not in body
    ]


def test_should_state_how_to_drive_a_drill() -> None:
    assert drill_problems(read_text(GUIDE)) == [], "token, anonymous traffic, metrics switch and the link"


@pytest.mark.parametrize("what", DRILL_STATEMENTS)
def test_should_fail_when_a_drill_statement_is_removed(what: str) -> None:
    # the statement may wrap across lines in the document, so match it with any whitespace between words
    pattern = r"\s+".join(re.escape(word) for word in DRILL_STATEMENTS[what].split())
    document, removed = re.subn(pattern, "removed", read_text(GUIDE))
    assert removed >= 1, f"the guide states {what}"
    problems = drill_problems(document)
    assert problems == [f"the Canary drills section must state {what}"], problems


def query_copy_problems(documents: dict[str, str]) -> list[str]:
    """A code block that filters on the canary hash label is a copy of the canary query."""
    return [
        f"{name} repeats the canary analysis query in a code block; link "
        "deploy/kubernetes/components/canary/analysistemplate.yaml instead"
        for name, text in documents.items()
        if any("rollouts_pod_template_hash" in block for block in _CODE_BLOCK.findall(text))
    ]


def docs_markdown() -> dict[str, str]:
    return {p.relative_to(ROOT).as_posix(): p.read_text() for p in sorted((ROOT / "docs").rglob("*.md"))}


def test_should_keep_the_canary_queries_out_of_the_docs() -> None:
    assert query_copy_problems(docs_markdown()) == [], "the AnalysisTemplate is the only copy"


def test_should_name_a_document_that_copies_the_query() -> None:
    template = (ROOT / "deploy" / "kubernetes" / "components" / "canary" / "analysistemplate.yaml").read_text()
    query = template.split("query: |", 2)[2].split("\n", 1)[1]
    document = read_text(GUIDE) + f"\n```promql\n{query}```\n"
    problems = query_copy_problems({GUIDE: document})
    assert len(problems) == 1, problems
    assert problems[0].startswith(GUIDE), problems


def test_should_link_the_analysis_template_from_the_observability_guide() -> None:
    note = read_text("docs/OBSERVABILITY.md").split("## Metrics", 1)[1].split("\n## ", 1)[0]
    assert "(../deploy/kubernetes/components/canary/analysistemplate.yaml)" in note, "the note links the template"
