"""Set the owning team in catalog-info.yaml and the owners of the default rule in .github/CODEOWNERS.

Usage (through `just set-owner`):
    python -m scripts.platform_integration.ownership team=<team> owners="<owner> [<owner> ...]"

It makes the same edit as the platform's `osp app owner set`, apart from the project slug, which only
`osp` maintains: `spec.owner` becomes `group:default/<team>`, and the owners of the first rule, which
must be `*`, become the given GitHub logins or `org/team` names. Everything else in both files is kept,
byte for byte. Both files are validated and written to temporary siblings before either is replaced.
"""

import io
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.util import load_yaml_guess_indent

from scripts.platform_integration import common

CATALOG = Path("catalog-info.yaml")
CODEOWNERS = Path(".github/CODEOWNERS")
TEAM = re.compile(r"^(?=.{2,24}$)[a-z](?:-?[a-z0-9])+$")
TEAM_RULE = (
    "a team name is 2 to 24 characters of lowercase letters, digits and single hyphens, "
    "starting with a letter and ending with a letter or digit"
)
_LOGIN = r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}"
OWNER = re.compile(rf"^{_LOGIN}(?:/[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?)?$")
OWNER_RULE = (
    "an owner is a GitHub login (up to 39 letters, digits and single hyphens, not starting or ending "
    "with a hyphen), optionally with @, or an org/team name"
)
MAX_OWNERS = 10
OWNER_PREFIX = "group:default/"


def check_team(team: str) -> str:
    if not TEAM.fullmatch(team):
        raise common.PlatformError(f"team '{team}' is invalid: {TEAM_RULE}")
    return team


def parse_owners(text: str) -> list[str]:
    """Split, validate and de-duplicate owners case-insensitively, keeping the first spelling."""
    owners: list[str] = []
    seen: set[str] = set()
    for word in text.replace(",", " ").split():
        owner = word.removeprefix("@")
        if not OWNER.fullmatch(owner):
            raise common.PlatformError(f"owner '{word}' is invalid: {OWNER_RULE}")
        if owner.lower() not in seen:
            seen.add(owner.lower())
            owners.append(owner)
    if not 1 <= len(owners) <= MAX_OWNERS:
        raise common.PlatformError(
            f"{len(owners)} owners given; a team has 1 to {MAX_OWNERS} code owners after de-duplication"
        )
    return owners


def _round_trip(text: str) -> tuple[YAML, Any]:
    """Parse with ruamel's round-trip mode, which builds only plain YAML types and keeps comments."""
    editor = YAML(typ="rt")
    editor.preserve_quotes = True
    editor.width = 4096
    editor.explicit_start = text.lstrip().startswith("---")
    _, guessed_indent, guessed_offset = load_yaml_guess_indent(text)
    indent, offset = guessed_indent or 2, guessed_offset or 0
    editor.indent(mapping=indent, sequence=indent + offset, offset=offset)
    return editor, editor.load(text)


def _scalar_end(line: str, start: int) -> int | None:
    """The end of the single-line scalar that starts at `start`, or None when it does not end on this line."""
    quote = line[start : start + 1]
    if quote in ("'", '"'):
        at = start + 1
        while at < len(line):
            if quote == '"' and line[at] == "\\":
                at += 2
                continue
            if line[at] == quote:
                if quote == "'" and line[at + 1 : at + 2] == "'":
                    at += 2
                    continue
                return at + 1
            at += 1
        return None
    match = re.match(r"[^\r\n]*?(?=[ \t]+#|[ \t]*(?:\r?\n)?$)", line[start:])
    return start + match.end() if match else None


def edit_catalog(text: str, team: str) -> str:
    """Set `spec.owner`: a round-trip parse finds the value, and only that value's characters change.

    When `spec.owner` is missing or spans lines, the entity is dumped round-trip instead, which keeps
    comments, key order and quoting.
    """
    editor, data = _round_trip(text)
    spec = data.get("spec") if isinstance(data, CommentedMap) else None
    if not isinstance(spec, CommentedMap):
        raise common.PlatformError(f"{CATALOG} has no spec mapping to hold the owner")
    owner = f"{OWNER_PREFIX}{team}"
    if isinstance(spec.get("owner"), str):
        number, column = spec.lc.value("owner")
        lines = text.splitlines(keepends=True)
        end = _scalar_end(lines[number], column)
        quote = lines[number][column] if lines[number][column] in ("'", '"') else ""
        # Splice only when the text is exactly the parsed value (no escapes, no continuation lines).
        if end is not None and lines[number][column:end] == quote + spec["owner"] + quote:
            lines[number] = lines[number][:column] + quote + owner + quote + lines[number][end:]
            return "".join(lines)
    spec["owner"] = owner
    buffer = io.StringIO()
    editor.dump(data, buffer)
    return buffer.getvalue()


def _is_rule(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith("#")


def _pattern(line: str) -> str:
    return line.split()[0]


def _rewrite_default_rule(line: str, owners: list[str]) -> str:
    body = line.rstrip("\r\n")
    eol = line[len(body) :]
    match = re.match(r"^(?P<indent>[ \t]*)\*(?P<rest>.*)$", body)
    if match is None:
        raise common.PlatformError(f"{CODEOWNERS}: cannot read the '*' rule '{body}'")
    rest, hash_mark, comment = match.group("rest").partition("#")
    separator = re.match(r"^[ \t]*", rest)
    sep = separator.group(0) if separator and separator.group(0) else " "
    trailing = rest[len(rest.rstrip()) :] if hash_mark else ""
    new = match.group("indent") + "*" + sep + sep.join(f"@{owner}" for owner in owners)
    if hash_mark:
        new += (trailing or " ") + "#" + comment
    return new + eol


def edit_codeowners(text: str, owners: list[str]) -> str:
    """Give the first rule, `*`, the owners; insert it after the leading comments when it is missing."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    rules = [i for i, line in enumerate(lines) if _is_rule(line)]
    defaults = [i for i in rules if _pattern(lines[i]) == "*"]
    if len(defaults) > 1:
        raise common.PlatformError(
            f"{CODEOWNERS} has a second '*' rule on line {defaults[1] + 1}; keep one '*' rule, as the first rule"
        )
    if defaults and defaults[0] != rules[0]:
        raise common.PlatformError(
            f"{CODEOWNERS}: the '*' rule on line {defaults[0] + 1} is not the first rule (line {rules[0] + 1}); "
            "move it first by hand, because moving it changes which owners apply"
        )
    if defaults:
        lines[defaults[0]] = _rewrite_default_rule(lines[defaults[0]], owners)
        return "".join(lines)
    rule = "* " + " ".join(f"@{owner}" for owner in owners) + newline
    if rules:
        lines.insert(rules[0], rule)
    else:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
        lines.append(rule)
    return "".join(lines)


def write_temporary(path: Path, text: str) -> Path:
    """Write `text` to a temporary sibling of `path` with the same mode, and return its path."""
    handle, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as file:
            file.write(text)
        shutil.copymode(path, temporary)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return temporary


def replace_all(changes: dict[Path, str]) -> None:
    """Write every file to a temporary sibling first, then rename them, so a failure changes nothing."""
    written: dict[Path, Path] = {}
    try:
        for path, text in changes.items():
            written[path] = write_temporary(path, text)
    except BaseException:
        for temporary in written.values():
            temporary.unlink(missing_ok=True)
        raise
    for path, temporary in written.items():
        temporary.replace(path)


def read(root: Path, relative: Path) -> str:
    path = root / relative
    if not path.is_file():
        raise common.PlatformError(f"{relative} is missing")
    with path.open(encoding="utf-8", newline="") as file:
        return file.read()


def run(argv: Sequence[str], root: Path = common.ROOT) -> int:
    values = common.parse_arguments(argv, ("team", "owners"))
    common.require(values, "team", "owners")
    team = check_team(values["team"].strip())
    owners = parse_owners(values["owners"])
    originals = {CATALOG: read(root, CATALOG), CODEOWNERS: read(root, CODEOWNERS)}
    updated = {
        CATALOG: edit_catalog(originals[CATALOG], team),
        CODEOWNERS: edit_codeowners(originals[CODEOWNERS], owners),
    }
    changes = {root / path: text for path, text in updated.items() if text != originals[path]}
    replace_all(changes)
    summary = f"owner {OWNER_PREFIX}{team}; CODEOWNERS * " + " ".join(f"@{o}" for o in owners)
    sys.stdout.write(f"{'updated' if changes else 'unchanged'}: {summary}\n")
    return 0


if __name__ == "__main__":
    common.main(run, sys.argv[1:])
