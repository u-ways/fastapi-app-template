"""Tests for publish-image and the release recipes, with gh and docker stubbed on PATH."""

import subprocess
from pathlib import Path

import pytest

from tests.support.repository import ROOT
from tests.support.stubs import Stubs

REPO = "Example-Org/Billing_API"
IMAGE = "ghcr.io/example-org/billing_api"
SHA = "a" * 40
REFS = f"repos/{REPO}/git/matching-refs/tags/v1.2.0"
TAG_REF = [{"ref": "refs/tags/v1.2.0"}]


def publish(stubs: Stubs, tmp_path: Path, visibility: str = "public") -> subprocess.CompletedProcess[str]:
    summary = tmp_path / "summary.md"
    env = stubs.env(
        IMAGE_ID=f"{IMAGE}:{SHA}", VERSION="1.2.0", GITHUB_REPOSITORY=REPO, VISIBILITY=visibility,
        GITHUB_STEP_SUMMARY=str(summary),
    )  # fmt: skip
    return subprocess.run(
        ["bash", str(ROOT / "scripts" / "publish-image.sh")], env=env, capture_output=True, text=True, check=False
    )


@pytest.fixture
def stubs(tmp_path: Path) -> Stubs:
    created = Stubs(tmp_path)
    (created.dir / "digest").write_text("sha256:" + "d" * 64)
    return created


def test_should_push_both_tags_without_a_release(stubs: Stubs, tmp_path: Path) -> None:
    stubs.answer("GET", REFS, [])
    result = publish(stubs, tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"digest=sha256:{'d' * 64}\n", "the digest is the only stdout line"
    calls = stubs.calls()
    assert f"docker push {IMAGE}:{SHA}" in calls, "the SHA tag is pushed"
    assert f"docker buildx imagetools create --tag {IMAGE}:1.2.0 {IMAGE}@sha256:{'d' * 64}" in calls, "version tag"


def test_should_leave_a_released_version_alone(stubs: Stubs, tmp_path: Path) -> None:
    stubs.answer("GET", REFS, TAG_REF)
    result = publish(stubs, tmp_path)
    assert result.returncode == 0, result.stderr
    assert not any("imagetools create" in call for call in stubs.calls()), "only the SHA tag is pushed"
    assert "Bump .project-version" in (tmp_path / "summary.md").read_text(), "the summary asks for a bump"


def test_should_repair_the_version_tag_when_a_release_appears(stubs: Stubs, tmp_path: Path) -> None:
    released = "b" * 40
    stubs.answer("GET", REFS, [], call=1)
    stubs.answer("GET", REFS, TAG_REF, call=2)
    stubs.answer("GET", f"repos/{REPO}/commits/v1.2.0", {"sha": released})
    result = publish(stubs, tmp_path)
    assert result.returncode == 0, result.stderr
    creates = [call for call in stubs.calls() if "imagetools create" in call]
    assert creates[-1] == f"docker buildx imagetools create --tag {IMAGE}:1.2.0 {IMAGE}:{released}", "re-pointed"
    assert "appeared while publishing" in result.stderr, "a notice explains the repair"


def test_should_note_the_skipped_attestation_for_private_repositories(stubs: Stubs, tmp_path: Path) -> None:
    stubs.answer("GET", REFS, [])
    result = publish(stubs, tmp_path, visibility="private")
    assert result.returncode == 0, result.stderr
    assert "attestation skipped" in (tmp_path / "summary.md").read_text(), "the notice explains why"


def git(repo: Path, *args: str) -> str:
    command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    command += ["-c", "tag.gpgsign=false", "-C", str(repo), *args]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    """A repository with a bare origin, `main` at version 1.2.0, and a side branch at 1.2.1."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    repo = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
    git(repo, "checkout", "-q", "-b", "main")
    (repo / ".project-version").write_text("1.2.0")
    git(repo, "add", ".project-version")
    git(repo, "commit", "-q", "-m", "chore: release 1.2.0")
    git(repo, "push", "-q", "origin", "main")
    git(repo, "tag", "v1.2.0")
    git(repo, "tag", "v1.3.0")
    git(repo, "checkout", "-q", "-b", "side")
    (repo / ".project-version").write_text("1.2.1")
    git(repo, "commit", "-q", "-am", "chore: side change")
    git(repo, "tag", "v1.2.1")
    git(repo, "fetch", "-q", "origin")
    return repo


def verify(stubs: Stubs, repo: Path, tag: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(ROOT / "scripts" / "release.sh"), "verify", tag],
        cwd=repo,
        env=stubs.env(GITHUB_REPOSITORY=REPO),
        capture_output=True,
        text=True,
        check=False,
    )


def test_should_verify_a_matching_tag_on_main(stubs: Stubs, repository: Path) -> None:
    result = verify(stubs, repository, "v1.2.0")
    assert result.returncode == 0, result.stderr
    sha = git(repository, "rev-parse", "v1.2.0")
    assert f"docker buildx imagetools inspect {IMAGE}:{sha}" in stubs.calls(), "the SHA image is checked"


def test_should_refuse_a_tag_that_differs_from_the_version_file(stubs: Stubs, repository: Path) -> None:
    result = verify(stubs, repository, "v1.3.0")
    assert result.returncode != 0, "v1.3.0 does not match .project-version 1.2.0"
    assert "does not match .project-version" in result.stderr, result.stderr
    assert not any("imagetools" in call for call in stubs.calls()), "fails before any registry call"


def test_should_refuse_a_commit_off_main(stubs: Stubs, repository: Path) -> None:
    result = verify(stubs, repository, "v1.2.1")
    assert result.returncode != 0, "the side branch is not on main"
    assert "is not on main" in result.stderr, result.stderr


def test_should_refuse_a_missing_image(stubs: Stubs, repository: Path) -> None:
    (stubs.dir / "missing-image").touch()
    result = verify(stubs, repository, "v1.2.0")
    assert result.returncode != 0, "the image must exist"
    assert "does not exist" in result.stderr, result.stderr


def test_should_publish_the_release_with_a_deployment_section(stubs: Stubs, repository: Path) -> None:
    result = subprocess.run(
        ["bash", str(ROOT / "scripts" / "release.sh"), "publish", "v1.2.0"],
        cwd=repository,
        env=stubs.env(GITHUB_REPOSITORY=REPO),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    (create,) = [call for call in stubs.calls() if call.startswith("gh release create")]
    assert "--verify-tag" in create, "the release uses the pushed tag"
    assert "--generate-notes" in create, "GitHub generates the notes"
    notes = (stubs.dir / "notes").read_text()
    assert notes.startswith("## Deployment"), "the body starts with the Deployment section"
    assert f"{IMAGE}@sha256:{'d' * 64}" in notes, "the image is linked by digest"
    assert "https://example-org.github.io/Billing_API/" in notes, "the Pages URL is linked"
