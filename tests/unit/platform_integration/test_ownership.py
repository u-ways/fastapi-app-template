"""Tests for scripts/platform_integration/ownership.py against the shared vectors in fixtures/ownership/."""

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
from scripts.platform_integration import common, ownership

from tests.support.recipes import run_recipe
from tests.support.repository import ROOT

VECTORS = Path(__file__).parent / "fixtures" / "ownership"
FILES = {"catalog-info.yaml": Path("catalog-info.yaml"), "CODEOWNERS": Path(".github/CODEOWNERS")}


def vectors() -> list[str]:
    return sorted(p.name for p in VECTORS.iterdir() if p.is_dir())


def arguments(case: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((VECTORS / case / "arguments.json").read_text())
    return data


def checkout(case: str, root: Path) -> Path:
    """A repository holding the case's input files."""
    for name, relative in FILES.items():
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(VECTORS / case / "input" / name, root / relative)
    return root


def contents(root: Path) -> dict[str, bytes]:
    return {name: (root / relative).read_bytes() for name, relative in FILES.items()}


@pytest.mark.parametrize("case", vectors())
def test_should_produce_the_expected_files(case: str, tmp_path: Path) -> None:
    root = checkout(case, tmp_path)
    before = contents(root)
    data = arguments(case)
    if "error" in data:
        with pytest.raises(common.PlatformError, match=re.escape(data["error"])):
            ownership.run(data["argv"], root)
        assert contents(root) == before, "a refused edit writes neither file"
        return
    assert ownership.run(data["argv"], root) == 0, "the edit succeeds"
    for name, relative in FILES.items():
        expected = (VECTORS / case / "expected" / name).read_bytes()
        assert (root / relative).read_bytes() == expected, f"{case}: {name} matches the expected bytes"


@pytest.mark.parametrize("case", [c for c in vectors() if "error" not in arguments(c)])
def test_should_change_nothing_on_a_second_run(case: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = checkout(case, tmp_path)
    ownership.run(arguments(case)["argv"], root)
    first = contents(root)
    capsys.readouterr()
    ownership.run(arguments(case)["argv"], root)
    assert contents(root) == first, "the second run changes nothing"
    assert capsys.readouterr().out.startswith("unchanged: "), "and says so"


def test_should_keep_the_vectors_in_step_with_the_spec() -> None:
    transfer = (VECTORS / "transfer" / "expected" / "CODEOWNERS").read_text()
    assert "* @alice @bob\n" in transfer, "the transfer scenario of the spec"
    assert "* @alice @bob\n" in (VECTORS / "duplicate-owners" / "expected" / "CODEOWNERS").read_text()
    missing = (VECTORS / "missing-default-rule" / "expected" / "CODEOWNERS").read_text()
    assert missing.index("* @alice") < missing.index("/docs/ @writers"), "inserted before the first rule"


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["team=Payments_Team", "owners=alice"], "team 'Payments_Team' is invalid"),
        (["team=a", "owners=alice"], "team 'a' is invalid"),
        (["team=1team", "owners=alice"], "team '1team' is invalid"),
        (["team=pay--ments", "owners=alice"], "team 'pay--ments' is invalid"),
        (["team=" + "a" * 25, "owners=alice"], "is invalid: a team name is 2 to 24 characters"),
        (["team=payments", "owners=not a login!"], "owner 'login!' is invalid"),
        (["team=payments", "owners=" + " ".join(f"user{i}" for i in range(11))], "11 owners given"),
        (["team=payments", "owners="], "owners=<value> is required"),
        (["owners=alice"], "team=<value> is required"),
    ],
)
def test_should_refuse_invalid_input_before_writing(argv: list[str], message: str, tmp_path: Path) -> None:
    root = checkout("transfer", tmp_path)
    before = contents(root)
    with pytest.raises(common.PlatformError, match=message):
        ownership.run(argv, root)
    assert contents(root) == before, "neither file is modified"


def test_should_accept_ten_owners(tmp_path: Path) -> None:
    root = checkout("transfer", tmp_path)
    owners = " ".join(f"user{i}" for i in range(10))
    assert ownership.run(["team=payments", f"owners={owners}"], root) == 0, "ten owners are allowed"


def test_should_leave_both_files_when_writing_the_second_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = checkout("transfer", tmp_path)
    before = contents(root)
    real = ownership.write_temporary
    calls: list[Path] = []

    def failing(path: Path, text: str) -> Path:
        calls.append(path)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(path, text)

    monkeypatch.setattr(ownership, "write_temporary", failing)
    with pytest.raises(OSError, match="disk full"):
        ownership.run(["team=payments", "owners=alice"], root)
    assert len(calls) == 2, "the second file failed"
    assert contents(root) == before, "the first file is unchanged too"
    leftovers = [p.name for p in root.rglob("*.tmp")]
    assert leftovers == [], f"no temporary files remain: {leftovers}"


def test_should_report_a_missing_file(tmp_path: Path) -> None:
    root = checkout("transfer", tmp_path)
    (root / ".github" / "CODEOWNERS").unlink()
    with pytest.raises(common.PlatformError, match=r"\.github/CODEOWNERS is missing"):
        ownership.run(["team=payments", "owners=alice"], root)


def test_should_report_an_entity_without_spec(tmp_path: Path) -> None:
    root = checkout("transfer", tmp_path)
    (root / "catalog-info.yaml").write_text("kind: Component\n")
    with pytest.raises(common.PlatformError, match="no spec mapping"):
        ownership.run(["team=payments", "owners=alice"], root)


def test_should_add_a_missing_owner_round_trip(tmp_path: Path) -> None:
    root = checkout("transfer", tmp_path)
    text = (root / "catalog-info.yaml").read_text().replace("  owner: group:default/platform\n", "")
    (root / "catalog-info.yaml").write_text(text)
    ownership.run(["team=payments", "owners=alice"], root)
    assert (root / "catalog-info.yaml").read_text() == text + "  owner: group:default/payments\n", "appended"


def test_should_append_the_rule_to_a_file_without_rules(tmp_path: Path) -> None:
    root = checkout("transfer", tmp_path)
    (root / ".github" / "CODEOWNERS").write_text("# no rules yet")
    ownership.run(["team=payments", "owners=alice"], root)
    assert (root / ".github" / "CODEOWNERS").read_text() == "# no rules yet\n* @alice\n", "appended last"


def test_should_reject_an_unknown_key_through_the_recipe(tmp_path: Path) -> None:
    watched = [ROOT / relative for relative in FILES.values()]
    before = [path.read_bytes() for path in watched]
    result = run_recipe(tmp_path, "set-owner", "team=payments", "owners=alice", "colour=red")
    assert result.returncode == 2, result.stderr
    assert "unknown key 'colour'; accepted keys: team, owners" in result.stderr, result.stderr
    assert [path.read_bytes() for path in watched] == before, "no file changed"
