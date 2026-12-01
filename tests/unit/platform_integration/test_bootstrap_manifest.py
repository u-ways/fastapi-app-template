"""The bootstrap renames every platform-facing file (template only: generated repositories have no manifest)."""

import json
from pathlib import Path

import pytest

from tests.support.repository import MANIFEST, ROOT, is_template
from tests.support.scripts import load_script

pytestmark = pytest.mark.skipif(not is_template(), reason="only the template has the bootstrap manifest")

PLATFORM_FILES = ("catalog-info.yaml", "workload.yaml")


def unmatched(files: list[Path], patterns: list[str]) -> list[str]:
    """Return the files that no replace_in glob of the manifest matches."""
    bootstrap = load_script("bootstrap")
    return [f.as_posix() for f in files if not any(bootstrap.matches(f, pattern) for pattern in patterns)]


def platform_files() -> list[Path]:
    return [Path(name) for name in PLATFORM_FILES]


def test_should_rename_every_platform_file() -> None:
    # given the manifest's replace_in globs / when the platform files are matched / then none is missed
    patterns = json.loads(MANIFEST.read_text())["replace_in"]
    missing = unmatched(platform_files(), patterns)
    assert missing == [], f"add these files to replace_in in {MANIFEST.relative_to(ROOT)}: {missing}"


def test_should_name_a_platform_file_the_globs_miss() -> None:
    patterns = [p for p in json.loads(MANIFEST.read_text())["replace_in"] if p != "catalog-info.yaml"]
    assert unmatched([Path("catalog-info.yaml")], patterns) == ["catalog-info.yaml"], "the missed file is named"
