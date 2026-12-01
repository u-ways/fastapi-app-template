"""The first rule of .github/CODEOWNERS is the default rule `*`, with valid owners."""

import pytest

from tests.support.platform import codeowners_problems
from tests.support.repository import read_text


def test_should_start_with_a_valid_default_rule() -> None:
    assert codeowners_problems(read_text(".github/CODEOWNERS")) == [], "the default rule comes first"


def test_should_explain_who_rewrites_the_default_rule() -> None:
    comments = [line for line in read_text(".github/CODEOWNERS").splitlines() if line.startswith("#")]
    assert any("just set-owner" in line for line in comments), "the comment names just set-owner"
    assert any("osp app owner set" in line for line in comments), "the comment names osp app owner set"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("# owners\n* alice\n", ".github/CODEOWNERS:2: 'alice' is not an @login or @org/team owner"),
        ("* @-alice\n", ".github/CODEOWNERS:1: '@-alice' is not an @login or @org/team owner"),
        ("* @alice @bob-\n", ".github/CODEOWNERS:1: '@bob-' is not an @login or @org/team owner"),
        ("*\n", ".github/CODEOWNERS:1: the '*' rule lists no owner"),
        ("/docs/ @writers\n* @alice\n", ".github/CODEOWNERS: the first rule must be the default rule '*'"),
        ("# only comments\n", ".github/CODEOWNERS: the first rule must be the default rule '*'"),
    ],
)
def test_should_name_the_line_and_the_malformed_owner(text: str, message: str) -> None:
    assert message in codeowners_problems(text), codeowners_problems(text)


@pytest.mark.parametrize("owners", ["@alice", "@alice @example-org/payments-team", "@a1 @b-2  # team"])
def test_should_accept_logins_and_teams(owners: str) -> None:
    assert codeowners_problems(f"# c\n* {owners}\n/docs/ @writers\n") == [], owners
