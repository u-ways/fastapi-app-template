"""Turn a repository created from the template into a correctly named project.

Usage (key=value pairs, or --key value; booleans as key=true or --flag):
    python scripts/bootstrap.py name=<repository> owner=<owner> [description=<text>] [code-owner=<login>]
                                [dry-run=true] [commit-to-github=true]

Steps, in order: validate the inputs; exit 0 when the manifest is gone (already bootstrapped); replace
the template identity in the manifest's files; strip template-only blocks; point CODEOWNERS at the code
owner; add the owner's copyright line; reset .project-version; render the README; delete the
template-only files; run the post-steps (re-export the OpenAPI document, check the lockfile); scan for
leftovers. With commit-to-github, the result is committed to the current branch through the GitHub
GraphQL API (`createCommitOnBranch`), so the commit is signed by GitHub.

Standard library only; it runs on the project's Python through `uv run --no-project`. It never creates
or edits files under .github/workflows/; it only deletes the template's own workflows.
"""

import base64
import datetime
import fnmatch
import json
import os
import re
import shutil
import string
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path(".github/template/bootstrap.json")
COMMIT_HEADLINE = "chore: bootstrap from fastapi-app-template"
OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
APP = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
MAX_DESCRIPTION = 350
BLOCKS = (
    re.compile(r"^[ \t]*# >>> template-only[ \t]*\n.*?^[ \t]*# <<< template-only[ \t]*\n\n?", re.MULTILINE | re.DOTALL),
    re.compile(
        r"^[ \t]*<!-- >>> template-only -->[ \t]*\n.*?^[ \t]*<!-- <<< template-only -->[ \t]*\n\n?", re.M | re.S
    ),
)
FLAGS = ("dry-run", "commit-to-github")
# Written by the post-steps from the renamed sources, so the scan before applying skips them.
REGENERATED = (Path("docs/api/openapi.json"),)
RESTORE_HINT = "The tree is half bootstrapped; restore it with `git checkout -- .`, fix the problem and run again."
KEYS = ("name", "owner", "description", "code-owner")


class BootstrapError(Exception):
    """A problem that stops the bootstrap; the message says what to fix."""


@dataclass
class Inputs:
    name: str
    owner: str
    description: str
    code_owner: str
    app: str
    dry_run: bool = False
    commit_to_github: bool = False

    @property
    def repo(self) -> str:
        return f"{self.owner}/{self.name}"


@dataclass
class Plan:
    """Everything the bootstrap will write and delete, computed before any file changes."""

    writes: dict[Path, str] = field(default_factory=dict)
    deletes: list[Path] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def say(message: str) -> None:
    sys.stdout.write(message + "\n")


def parse_arguments(argv: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    items = list(argv)
    while items:
        item = items.pop(0)
        if item.startswith("--"):
            key, _, value = item[2:].partition("=")
            if key in FLAGS and not _:
                value = "true"
            elif not _:
                if not items:
                    raise BootstrapError(f"--{key} needs a value")
                value = items.pop(0)
        else:
            key, separator, value = item.partition("=")
            if not separator:
                raise BootstrapError(f"expected key=value, got '{item}'")
        if key not in KEYS + FLAGS:
            raise BootstrapError(f"unknown argument '{key}'; use {', '.join(KEYS + FLAGS)}")
        values[key] = value
    return values


def validate(values: dict[str, str]) -> Inputs:
    name = values.get("name", "").strip()
    owner = values.get("owner", "").strip()
    if not name:
        raise BootstrapError("name is required: the repository name, for example name=billing-api")
    if not OWNER.match(owner):
        raise BootstrapError(f"owner '{owner}' is not a GitHub user or organisation name")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        raise BootstrapError(f"name '{name}' is not a GitHub repository name")
    app = name.lower().replace("_", "-").replace(".", "-")
    if not APP.match(app):
        raise BootstrapError(f"the app name '{app}' (from '{name}') must be a DNS label of at most 63 characters")
    description = values.get("description", "")
    if "\n" in description or "\r" in description:
        raise BootstrapError("description must be a single line")
    if any(ord(c) < 32 or ord(c) == 127 for c in description):
        raise BootstrapError("description must not contain control characters")
    description = description.strip()
    if len(description) > MAX_DESCRIPTION:
        raise BootstrapError(f"description must be at most {MAX_DESCRIPTION} characters")
    code_owner = values.get("code-owner", "").strip().lstrip("@") or owner
    if not OWNER.match(code_owner):
        raise BootstrapError(f"code-owner '{code_owner}' is not a GitHub login")
    return Inputs(
        name=name,
        owner=owner,
        description=description or f"{app} service",
        code_owner=code_owner,
        app=app,
        dry_run=values.get("dry-run", "false").lower() == "true",
        commit_to_github=values.get("commit-to-github", "false").lower() == "true",
    )


def tracked_files(root: Path) -> list[Path]:
    """The repository's files, relative to root: `git ls-files` plus untracked ones, or a directory walk."""
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return sorted(Path(p) for p in result.stdout.split("\0") if p and (root / p).is_file())
    skip = {".git", ".venv", "build", "__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache"}
    return sorted(
        p.relative_to(root) for p in root.rglob("*") if p.is_file() and not skip.intersection(p.relative_to(root).parts)
    )


def matches(path: Path, pattern: str) -> bool:
    text = path.as_posix()
    if pattern.endswith("/"):
        return text.startswith(pattern)
    if pattern == "**":
        return True
    if "**/" in pattern:
        prefix, _, rest = pattern.partition("**/")
        return text.startswith(prefix) and fnmatch.fnmatchcase(text[len(prefix) :].rsplit("/", 1)[-1], rest)
    return fnmatch.fnmatchcase(text, pattern) and text.count("/") == pattern.count("/")


def escape_description(text: str, path: Path) -> str:
    """Escape the description for the file type it is written into (without surrounding quotes)."""
    if path.suffix in (".toml", ".lock"):
        return json.dumps(text, ensure_ascii=False)[1:-1]
    if path.suffix == ".json":
        return json.dumps(text, ensure_ascii=False)[1:-1]
    return text


def replace_identity(text: str, path: Path, manifest: dict[str, Any], inputs: Inputs) -> str:
    """Replace the template identity in one pass, so a new name that contains the template name is never
    replaced again (`billing` in `owner/fastapi-app-template-billing` stays as written)."""
    owner, name = manifest["template_owner"], manifest["template_name"]
    template_repo = manifest["template_repository"]
    old = manifest["template_description"]
    if path.suffix in (".yml", ".yaml"):
        description = {json.dumps(old): json.dumps(inputs.description, ensure_ascii=False)}
    else:
        description = {old: escape_description(inputs.description, path)}
    # The most specific first: at each position the first alternative that matches wins.
    replacements = {
        f"https://{owner}.github.io/{name}": f"https://{inputs.owner.lower()}.github.io/{inputs.name}",
        f"ghcr.io/{template_repo}": f"ghcr.io/{inputs.owner.lower()}/{inputs.name.lower()}",
        template_repo: inputs.repo,
        **description,
        name: inputs.app,
    }
    pattern = re.compile("|".join(re.escape(key) for key in replacements))
    return pattern.sub(lambda found: replacements[found.group(0)], text)


def strip_template_only(text: str) -> str:
    for block in BLOCKS:
        text = block.sub("", text)
    return text


def plan(root: Path, manifest: dict[str, Any], inputs: Inputs, files: list[Path]) -> Plan:
    result = Plan()
    deleted = [f for f in files if any(matches(f, pattern) for pattern in manifest["delete"])]
    for path in files:
        if path in deleted or not any(matches(path, pattern) for pattern in manifest["replace_in"]):
            continue
        original = (root / path).read_text(encoding="utf-8")
        updated = strip_template_only(replace_identity(original, path, manifest, inputs))
        if path.as_posix() == ".github/CODEOWNERS":
            updated = re.sub(rf"@{re.escape(manifest['template_owner'])}\b", f"@{inputs.code_owner}", updated)
        if updated != original:
            result.writes[path] = updated
    licence = root / "LICENSE"
    if licence.exists():
        line = f"Copyright (c) {datetime.datetime.now(tz=datetime.UTC).year} {inputs.owner}"
        text = licence.read_text(encoding="utf-8")
        holders = [lt.split()[-1].lower() for lt in text.splitlines() if lt.startswith("Copyright (c)")]
        if line not in text and inputs.owner.lower() not in holders:
            template_line = next(lt for lt in text.splitlines() if lt.startswith("Copyright (c)"))
            result.writes[Path("LICENSE")] = text.replace(template_line, f"{template_line}\n{line}", 1)
    for target, value in manifest["reset"].items():
        result.writes[Path(target)] = value
    for target, source in manifest["render"].items():
        template = string.Template((root / source).read_text(encoding="utf-8"))
        version = (root / ".project-version").read_text(encoding="utf-8").strip()
        result.writes[Path(target)] = template.substitute(
            name=inputs.name,
            app=inputs.app,
            owner=inputs.owner,
            repo=inputs.repo,
            description=inputs.description,
            template_version=version,
        )
    result.deletes = deleted
    for path in result.writes:
        if path.as_posix().startswith(".github/workflows/"):
            raise BootstrapError(f"the bootstrap must never write workflow files ({path})")
    return result


def apply(root: Path, changes: Plan) -> None:
    for path, text in changes.writes.items():
        (root / path).write_text(text, encoding="utf-8")
    for path in changes.deletes:
        (root / path).unlink(missing_ok=True)
    for directory in sorted({(root / p).parent for p in changes.deletes}, key=lambda p: len(p.parts), reverse=True):
        while directory != root and directory.exists() and not any(directory.iterdir()):
            directory.rmdir()
            directory = directory.parent


def post_steps(root: Path) -> None:
    # The post-steps import the project and its dependencies, so they never see a token.
    env = {key: value for key, value in os.environ.items() if key not in ("GH_TOKEN", "GITHUB_TOKEN")}
    for command in (["uv", "run", "--locked", "python", "scripts/openapi.py", "export"], ["uv", "lock", "--check"]):
        result = subprocess.run(command, cwd=root, env=env, check=False)
        if result.returncode != 0:
            raise BootstrapError(f"post-step failed: {' '.join(command)}\n{RESTORE_HINT}")


def own_names(inputs: Inputs) -> tuple[str, ...]:
    """The new project's own names, which may contain the template's owner handle or name."""
    return (
        inputs.repo,
        f"{inputs.owner.lower()}/{inputs.name.lower()}",
        f"{inputs.owner.lower()}.github.io/{inputs.name}",
        inputs.owner,
        inputs.owner.lower(),
        inputs.code_owner,
        inputs.name,
        inputs.app,
    )


def inside_own_name(line: str, start: int, end: int, names: tuple[str, ...]) -> bool:
    """Whether line[start:end] lies inside an occurrence of one of the project's own names.

    The owner `u-ways-e` covers the `u-ways` in `u-ways-e`, but a leftover `u-ways` elsewhere is still
    reported; likewise the app `fastapi-app-template-demo` covers only itself.
    """
    for name in names:
        at = line.find(name)
        while at != -1:
            if at <= start and end <= at + len(name):
                return True
            at = line.find(name, at + 1)
    return False


def leftovers(
    root: Path,
    manifest: dict[str, Any],
    files: list[Path],
    contents: dict[Path, str] | None = None,
    inputs: Inputs | None = None,
) -> list[str]:
    """Every occurrence of the template name or owner handle that no allowed_leftovers entry accepts.

    `contents` overrides what is on disk, so a bootstrap can be checked before anything is written.
    With `inputs`, the new project's own names are not reported, even when they contain the template's.
    """
    forbidden = re.compile(rf"{re.escape(manifest['template_name'])}|\b{re.escape(manifest['template_owner'])}\b")
    own = own_names(inputs) if inputs else ()
    problems = []
    for path in files:
        try:
            text = contents[path] if contents and path in contents else (root / path).read_text(encoding="utf-8")
        except UnicodeDecodeError, FileNotFoundError:
            continue
        lines = text.splitlines()
        allowed = [re.compile(e["pattern"]) for e in manifest["allowed_leftovers"] if matches(path, e["glob"])]
        for number, line in enumerate(lines, start=1):
            remaining = line
            for pattern in allowed:
                remaining = pattern.sub("", remaining)
            if any(not inside_own_name(remaining, f.start(), f.end(), own) for f in forbidden.finditer(remaining)):
                problems.append(f"{path}:{number}: {line.strip()}")
    return problems


def changed_files(root: Path) -> tuple[list[str], list[str]]:
    """Paths added or modified, and paths deleted, according to git."""
    output = subprocess.run(
        ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    additions: list[str] = []
    deletions: list[str] = []
    for entry in filter(None, output.split("\0")):
        status, path = entry[:2], entry[3:]
        (deletions if "D" in status else additions).append(path)
    return sorted(additions), sorted(deletions)


def commit_to_github(root: Path, inputs: Inputs) -> None:
    repository = os.environ.get("GITHUB_REPOSITORY", inputs.repo)
    head = os.environ.get("GITHUB_SHA")
    if not head:
        raise BootstrapError("GITHUB_SHA is required to commit through the API")
    branch = os.environ.get("GITHUB_REF_NAME", "main")
    additions, deletions = changed_files(root)
    if any(path.startswith(".github/workflows/") for path in additions):
        raise BootstrapError("refusing to commit an added or changed workflow file")
    payload = {
        "query": (
            "mutation($input: CreateCommitOnBranchInput!) "
            "{ createCommitOnBranch(input: $input) { commit { oid url } } }"
        ),
        "variables": {
            "input": {
                "branch": {"repositoryNameWithOwner": repository, "branchName": branch},
                "message": {
                    "headline": COMMIT_HEADLINE,
                    "body": f"Bootstrap {inputs.repo} ({inputs.app}): rename, reset and remove template-only files.",
                },
                "expectedHeadOid": head,
                "fileChanges": {
                    "additions": [
                        {"path": p, "contents": base64.b64encode((root / p).read_bytes()).decode()} for p in additions
                    ],
                    "deletions": [{"path": p} for p in deletions],
                },
            }
        },
    }
    result = subprocess.run(
        ["gh", "api", "graphql", "--input", "-"], input=json.dumps(payload), cwd=root, text=True, check=False
    )
    if result.returncode != 0:
        raise BootstrapError("the bootstrap commit was rejected (did main move while bootstrapping?)")


def run(root: Path, argv: list[str]) -> int:
    inputs = validate(parse_arguments(argv))
    manifest_path = root / MANIFEST
    if not manifest_path.exists():
        say(f"nothing to do: {MANIFEST} is absent, so this repository is already bootstrapped")
        return 0
    manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = tracked_files(root)
    changes = plan(root, manifest, inputs, files)
    if inputs.dry_run:
        say(f"bootstrap plan for {inputs.repo} (app {inputs.app}): {inputs.description}")
        for path in sorted(changes.writes):
            say(f"  write  {path}")
        for path in changes.deletes:
            say(f"  delete {path}")
        return 0
    if shutil.which("uv") is None:
        raise BootstrapError("uv is required; run `just setup` or set up the CI toolchain")
    # Scan the planned result first, so a leftover fails the bootstrap before any file changes.
    remaining = [f for f in files if f not in changes.deletes and f not in REGENERATED]
    problems = leftovers(root, manifest, remaining, contents=changes.writes, inputs=inputs)
    if problems:
        raise BootstrapError("template identity would be left behind:\n" + "\n".join(f"  {p}" for p in problems))
    apply(root, changes)
    post_steps(root)
    problems = leftovers(root, manifest, tracked_files(root), inputs=inputs)
    if problems:
        listed = "\n".join(f"  {p}" for p in problems)
        raise BootstrapError(f"template identity left behind by the post-steps:\n{listed}\n{RESTORE_HINT}")
    say(f"bootstrapped {inputs.repo} as {inputs.app}")
    if inputs.commit_to_github:
        commit_to_github(root, inputs)
        say(f"committed '{COMMIT_HEADLINE}'")
    return 0


def main(argv: list[str]) -> int:
    try:
        return run(Path.cwd(), argv)
    except BootstrapError as error:
        sys.stderr.write(f"error: {error}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
