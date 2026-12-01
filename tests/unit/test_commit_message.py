"""Tests for scripts/check-commit-message.sh, the Conventional Commit rule."""

import subprocess

import pytest

from tests.support.repository import ROOT

SCRIPT = ROOT / "scripts" / "check-commit-message.sh"


def check(message: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(SCRIPT), message], capture_output=True, text=True, check=False)


@pytest.mark.parametrize(
    "message",
    [
        "feat(health): add dependency checks",
        "fix: handle an empty JWKS",
        "chore(deps)!: drop Python 3.14",
        "docs: explain the bootstrap\n\nWith a body.",
        "revert: feat(health): add dependency checks",
    ],
)
def test_should_accept_conventional_messages(message: str) -> None:
    result = check(message)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "message",
    ["Added stuff", "feat:missing space", "feature: not a type", "fixup! feat: x", "", "feat(): empty scope"],
)
def test_should_reject_other_messages_with_the_expected_form(message: str) -> None:
    result = check(message)
    assert result.returncode != 0, f"{message!r} should be rejected"
    assert "<type>[(<scope>)][!]: <summary>" in result.stderr, "the error should show the expected form"


def test_should_reject_a_first_line_over_100_characters() -> None:
    result = check("feat: " + "x" * 95)
    assert result.returncode != 0, "101 characters should be rejected"
    assert "100" in result.stderr, "the error should name the limit"


@pytest.mark.parametrize("message", ["$(echo INJECTED >&2; echo x)", 'feat: "quoted" `echo INJECTED >&2`'])
def test_should_treat_the_message_as_data(message: str) -> None:
    # given a message holding shell syntax / when checked / then nothing in it runs
    result = check(message)
    assert "INJECTED" not in result.stderr.replace(message, ""), "the message must never be executed"


def test_should_quote_the_message_through_just() -> None:
    # given the recipe that CI and the PR title check call
    result = subprocess.run(
        ["just", "check-commit-message", "$(echo INJECTED >&2; echo x)"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    # then it fails and prints the value only as data
    assert result.returncode != 0, "the message is not conventional"
    assert "INJECTED\n" not in result.stderr.replace("$(echo INJECTED >&2; echo x)", ""), "nothing ran"
