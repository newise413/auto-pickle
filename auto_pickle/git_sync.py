"""Git plumbing — pull before working, commit results after.

Everything goes through argv lists and ``git -C``, so a path with spaces or a
Windows drive letter never needs quoting. Failures are returned, not raised: a
bridge that cannot push should still finish the job and tell you, because the
work itself already happened.

The identity fallback matters on a fresh machine: if ``user.email`` is unset,
``git commit`` fails with advice the user cannot act on at 3am. In that case the
bridge passes ``-c user.name=auto-pickle`` for that one commit instead of
rewriting the user's git config.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from . import platform_utils


@dataclass
class GitOutcome:
    """Result of one git invocation."""

    ok: bool
    detail: str = ""
    stdout: str = ""
    stderr: str = ""
    returncode: int = 0
    files: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return self.ok


class Git:
    """A thin wrapper around the git binary for one repository."""

    def __init__(
        self,
        repo: Path | str,
        *,
        git_bin: str = "git",
        branch: str = "main",
        remote: str = "origin",
        run_fn: Callable[..., platform_utils.CommandResult] | None = None,
        system: str | None = None,
        hide_window: bool = False,
    ) -> None:
        self.repo = Path(repo)
        self.git_bin = git_bin
        self.branch = branch
        self.remote = remote
        self._run = run_fn or platform_utils.run
        self.system = system
        self.hide_window = hide_window

    # ------------------------------------------------------------------ helpers
    def executable(self) -> str | None:
        return platform_utils.resolve_executable(self.git_bin, system=self.system)

    def is_worktree(self) -> bool:
        return (self.repo / ".git").exists()

    def run(self, *args: str, timeout: float = 60) -> platform_utils.CommandResult:
        argv = [self.executable() or self.git_bin, *args]
        return self._run(argv, cwd=self.repo, timeout=timeout, hide_window=self.hide_window)

    def current_branch(self) -> str | None:
        result = self.run("rev-parse", "--abbrev-ref", "HEAD", timeout=15)
        if result.exit_code != 0:
            return None
        name = result.stdout.strip()
        return name or None

    def head(self) -> str | None:
        result = self.run("rev-parse", "HEAD", timeout=15)
        return result.stdout.strip() if result.exit_code == 0 else None

    def changed_files(self) -> list[str]:
        result = self.run("status", "--porcelain", timeout=20)
        if result.exit_code != 0:
            return []
        return [line for line in result.stdout.splitlines() if line.strip()]

    def has_identity(self) -> bool:
        name = self.run("config", "--get", "user.name", timeout=10)
        email = self.run("config", "--get", "user.email", timeout=10)
        return (
            name.exit_code == 0
            and bool(name.stdout.strip())
            and (email.exit_code == 0 and bool(email.stdout.strip()))
        )

    # ---------------------------------------------------------------- recovery
    def operation_in_progress(self) -> str | None:
        """Name the unfinished git operation, if any.

        A failed ``pull --rebase`` leaves ``.git/rebase-merge`` behind and the
        working tree checked out at a temporary commit. A worker that keeps going
        in that state would re-run jobs it already finished, so the tick refuses
        to start until a human (or :meth:`abort_rebase`) clears it.
        """
        for name, hint in (
            ("rebase-merge", "rebase"),
            ("rebase-apply", "rebase"),
            ("MERGE_HEAD", "merge"),
            ("CHERRY_PICK_HEAD", "cherry-pick"),
            ("REVERT_HEAD", "revert"),
        ):
            result = self.run("rev-parse", "--git-path", name, timeout=10)
            if result.exit_code != 0:
                continue
            location = Path(result.stdout.strip())
            if not location.is_absolute():
                location = self.repo / location
            if location.exists():
                return f"an unfinished git {hint} is in progress; run `git {hint} --abort`"
        return None

    def abort_rebase(self) -> bool:
        """Return the working tree to the commit before a failed rebase."""
        if self.operation_in_progress() is None:
            return False
        result = self.run("rebase", "--abort", timeout=60)
        return result.exit_code == 0

    # --------------------------------------------------------------------- pull
    def pull(self, *, ff_only: bool = True) -> GitOutcome:
        """Fast-forward only by default: the bridge should never merge for you."""
        if not self.is_worktree():
            return GitOutcome(ok=True, detail="not-a-git-repo")
        busy = self.operation_in_progress()
        if busy:
            return GitOutcome(ok=False, detail=busy)
        args = ["pull"] + (["--ff-only"] if ff_only else []) + [self.remote, self.branch]
        result = self.run(*args, timeout=120)
        if result.exit_code != 0:
            return _outcome(result, ok=False, detail=_first_line(result.stderr or result.stdout))
        return _outcome(result, ok=True, detail="pulled")

    # ------------------------------------------------------------------- commit
    def commit_and_push(
        self,
        message: str,
        paths: Sequence[str] | None = None,
        *,
        push: bool = True,
        rebase: bool = True,
    ) -> GitOutcome:
        """Stage ``paths`` (or everything), commit, then push.

        ``nothing to commit`` is success: that means the job changed no files,
        which happens for read-only jobs such as a browser screenshot check.
        """
        if not self.is_worktree():
            return GitOutcome(ok=True, detail="not-a-git-repo")

        busy = self.operation_in_progress()
        if busy:
            return GitOutcome(ok=False, detail=busy)

        current = self.current_branch()
        if current is not None and current != self.branch:
            return GitOutcome(
                ok=False,
                detail=(
                    f"checked out branch '{current}' but repo.branch is '{self.branch}'; "
                    "check out the right branch or change repo.branch"
                ),
            )

        add_args = ["add", "--"] + list(paths or ["-A"])
        if not paths:
            add_args = ["add", "-A", "--", "."]
        add = self.run(*add_args, timeout=30)
        if add.exit_code != 0:
            return _outcome(add, ok=False, detail=f"git add failed: {_first_line(add.stderr)}")

        status = self.changed_files()
        if not status:
            return GitOutcome(ok=True, detail="nothing-to-commit", stdout="", files=[])

        commit_args = ["commit", "-m", message]
        if not self.has_identity():
            commit_args = [
                "-c",
                "user.name=auto-pickle",
                "-c",
                "user.email=auto-pickle@localhost",
                *commit_args,
            ]
        commit = self.run(*commit_args, timeout=45)
        if commit.exit_code != 0:
            blob = f"{commit.stdout}\n{commit.stderr}".lower()
            if "nothing to commit" in blob or "no changes added" in blob:
                return GitOutcome(ok=True, detail="nothing-to-commit")
            return _outcome(
                commit,
                ok=False,
                detail=f"git commit failed: {_first_line(commit.stderr)}",
            )

        if not push:
            return _outcome(commit, ok=True, detail="committed", files=status)

        if rebase:
            pull = self.run("pull", "--rebase", self.remote, self.branch, timeout=120)
            if pull.exit_code != 0:
                self.abort_rebase()
                return _outcome(
                    pull,
                    ok=False,
                    detail=(
                        "committed locally but could not rebase onto the remote branch; "
                        f"the rebase was aborted: {_first_line(pull.stderr or pull.stdout)}"
                    ),
                    files=status,
                )

        pushed = self.run("push", self.remote, f"HEAD:{self.branch}", timeout=120)
        if pushed.exit_code != 0:
            return _outcome(
                pushed,
                ok=False,
                detail=f"committed locally but push failed: {_first_line(pushed.stderr)}",
                files=status,
            )
        return _outcome(pushed, ok=True, detail="pushed", files=status)


def _outcome(
    result: platform_utils.CommandResult,
    *,
    ok: bool,
    detail: str,
    files: list[str] | None = None,
) -> GitOutcome:
    return GitOutcome(
        ok=ok,
        detail=detail.strip()[:500],
        stdout=result.stdout,
        stderr=result.stderr,
        returncode=result.exit_code,
        files=files or [],
    )


def _first_line(text: str) -> str:
    """The line worth putting in a result summary.

    git's first line is often ``From /path`` (informational), while the reason is
    a later ``fatal:`` or ``error:`` line. Prefer those, then the last non-empty
    line, and never report the fetch banner as the failure.
    """
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    for line in lines:
        if line.lower().startswith(("fatal:", "error:", "hint:")):
            return line[:300]
    for line in reversed(lines):
        if not line.startswith(("From ", " * branch", "Already")):
            return line[:300]
    return ""
