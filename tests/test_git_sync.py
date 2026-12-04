"""Git plumbing against real repositories (no network, everything local)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from auto_pickle.git_sync import Git

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

IDENTITY = ("-c", "user.name=test", "-c", "user.email=test@example.com")


def git(cwd: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path]:
    """A bare remote plus a working clone of it."""
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "--bare", "-b", "main", str(remote))

    seed = tmp_path / "seed"
    git(tmp_path, "init", "-b", "main", str(seed))
    (seed / "README.md").write_text("hello\n", encoding="utf-8")
    git(seed, "add", ".")
    git(seed, *IDENTITY, "commit", "-m", "init")
    git(seed, "remote", "add", "origin", str(remote))
    git(seed, "push", "-u", "origin", "main")

    work = tmp_path / "work"
    git(tmp_path, "clone", str(remote), str(work))
    return remote, work


def test_is_worktree(tmp_path: Path):
    assert not Git(tmp_path).is_worktree()
    (tmp_path / ".git").mkdir()
    assert Git(tmp_path).is_worktree()


def test_commit_and_push_lands_on_the_remote(pair):
    remote, work = pair
    (work / "result.json").write_text('{"ok": true}\n', encoding="utf-8")

    outcome = Git(work).commit_and_push("auto-pickle: 1 job(s) ok")

    assert outcome.ok, outcome.detail
    assert outcome.detail == "pushed"
    assert outcome.files
    assert "auto-pickle: 1 job(s) ok" in git(remote, "log", "--oneline")
    assert "result.json" in git(remote, "show", "--stat", "HEAD")


def test_nothing_to_commit_is_success(pair):
    _, work = pair
    outcome = Git(work).commit_and_push("noop")
    assert outcome.ok
    assert outcome.detail == "nothing-to-commit"


def test_pull_fast_forwards(pair):
    remote, work = pair
    seed = remote.parent / "seed"
    (seed / "second.txt").write_text("from elsewhere\n", encoding="utf-8")
    git(seed, "add", ".")
    git(seed, *IDENTITY, "commit", "-m", "second")
    git(seed, "push", "origin", "main")

    outcome = Git(work).pull()

    assert outcome.ok, outcome.detail
    assert (work / "second.txt").is_file()


def test_pull_reports_a_diverged_history(pair):
    remote, work = pair
    seed = remote.parent / "seed"
    (seed / "remote.txt").write_text("remote\n", encoding="utf-8")
    git(seed, "add", ".")
    git(seed, *IDENTITY, "commit", "-m", "remote change")
    git(seed, "push", "origin", "main")

    (work / "local.txt").write_text("local\n", encoding="utf-8")
    git(work, "add", ".")
    git(work, *IDENTITY, "commit", "-m", "local change")

    outcome = Git(work).pull()

    assert not outcome.ok
    assert outcome.detail


def test_push_can_be_disabled(pair):
    remote, work = pair
    (work / "local-only.json").write_text("{}\n", encoding="utf-8")
    outcome = Git(work).commit_and_push("local only", push=False)
    assert outcome.ok
    assert outcome.detail == "committed"
    assert "local-only.json" not in git(remote, "ls-tree", "-r", "--name-only", "HEAD")


def test_head_and_branch(pair):
    _, work = pair
    repo = Git(work)
    assert repo.current_branch() == "main"
    assert repo.head() and len(repo.head()) == 40
    assert repo.executable()


def test_missing_identity_falls_back_to_the_bridge_identity(pair, monkeypatch):
    _, work = pair
    # Hide any global identity so the fallback path is exercised deterministically.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(work / "absent.gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (work / "file.txt").write_text("x\n", encoding="utf-8")
    outcome = Git(work).commit_and_push("fallback identity")
    assert outcome.ok, outcome.detail


def test_operation_in_progress_detects_a_leftover_rebase(pair):
    _, work = pair
    (work / ".git" / "rebase-merge").mkdir()
    repo = Git(work)
    detail = repo.operation_in_progress()
    assert detail and "git rebase --abort" in detail
    outcome = repo.pull()
    assert not outcome.ok
    assert outcome.detail == detail


def test_failed_rebase_is_aborted_and_leaves_a_clean_tree(pair):
    remote, work = pair
    seed = remote.parent / "seed"
    # Both sides edit README.md, so the rebase conflicts for certain.
    (seed / "README.md").write_text("remote version\n", encoding="utf-8")
    git(seed, "add", ".")
    git(seed, *IDENTITY, "commit", "-m", "remote change")
    git(seed, "push", "origin", "main")

    (work / "README.md").write_text("local version\n", encoding="utf-8")
    head_before = git(work, "rev-parse", "HEAD").strip()

    outcome = Git(work).commit_and_push("result", paths=["README.md"])

    assert not outcome.ok
    assert "aborted" in outcome.detail
    assert not (work / ".git" / "rebase-merge").exists()
    assert not (work / ".git" / "rebase-apply").exists()
    # The commit survived the aborted rebase and the tree is usable again.
    assert git(work, "status", "--porcelain").strip() == ""
    assert git(work, "rev-parse", "HEAD~1").strip() == head_before


def test_commit_refuses_when_a_different_branch_is_checked_out(pair):
    _, work = pair
    git(work, "checkout", "-b", "feature")
    outcome = Git(work).commit_and_push("wrong branch")
    assert not outcome.ok
    assert "checked out branch 'feature'" in outcome.detail
