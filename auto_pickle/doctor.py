"""``auto-pickle doctor`` — check the things that actually break on a new machine.

Every check states what it found and what to do about it. Three of these cause
almost every support question in practice: git installed but no ``user.email``,
``claude`` missing from ``PATH`` on Windows (it is a ``.cmd`` shim), and Playwright
installed but its Chromium download never run.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import __version__, auth, platform_utils
from .config import Config
from .git_sync import Git
from .lock import WorkerLock

OK = "ok"
WARN = "warn"
FAIL = "fail"


@dataclass
class Check:
    name: str
    status: str
    detail: str
    fix: str = ""

    @property
    def ok(self) -> bool:
        return self.status != FAIL

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status, "detail": self.detail, "fix": self.fix}


def run_checks(
    settings: Config,
    *,
    which: Callable[..., str | None] | None = None,
    module_finder: Callable[[str], object] | None = None,
) -> list[Check]:
    """Collect every check. Nothing here writes to the repository."""
    root = settings.root
    checks: list[Check] = []

    version = sys.version_info
    checks.append(
        Check(
            "python",
            OK if version >= (3, 10) else FAIL,
            f"{platform_utils.python_version()} on {platform_utils.platform_label()}",
            "" if version >= (3, 10) else "install Python 3.10 or newer (python.org or pyenv)",
        )
    )

    root_fix = "" if root.is_dir() else "run `auto-pickle init` in the repository holding the queue"
    checks.append(Check("bridge-root", OK if root.is_dir() else FAIL, str(root), root_fix))

    git = Git(root, git_bin=settings.string("repo.gitBin", "git"))
    git_path = platform_utils.resolve_executable(git.git_bin, which=which)
    is_repo = (root / ".git").exists()
    checks.append(
        Check(
            "git-binary",
            OK if git_path else FAIL,
            git_path or "not found on PATH",
            "" if git_path else "install git: https://git-scm.com/downloads",
        )
    )
    repo_detail = "queue repository detected" if is_repo else "no git repo (results stay local)"
    repo_fix = "" if is_repo else "git init && git remote add origin <your private repo>"
    checks.append(Check("git-repo", OK if is_repo else WARN, repo_detail, repo_fix))
    if is_repo and git_path:
        identity = git.has_identity()
        identity_detail = (
            "user.name and user.email configured"
            if identity
            else "no git identity; commits use auto-pickle@localhost"
        )
        identity_fix = ""
        if not identity:
            identity_fix = (
                'git config user.name "Your Name" && git config user.email "you@example.com"'
            )
        checks.append(
            Check("git-identity", OK if identity else WARN, identity_detail, identity_fix)
        )

    queue_dir = settings.path("queue.pendingDir") or (root / "dispatch" / "pending")
    try:
        Path(queue_dir).mkdir(parents=True, exist_ok=True)
        probe = Path(queue_dir) / ".doctor-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        writable = True
        detail = str(queue_dir)
    except OSError as exc:
        writable = False
        detail = f"{queue_dir}: {exc}"
    checks.append(
        Check(
            "queue-writable",
            OK if writable else FAIL,
            detail,
            "" if writable else "check permissions, or set queue.pendingDir somewhere writable",
        )
    )

    claude = settings.string("exec.claudeBin", "claude")
    claude_path = platform_utils.resolve_executable(claude, which=which)
    checks.append(
        Check(
            "claude-cli",
            OK if claude_path else WARN,
            claude_path or f"'{claude}' not found (only needed for claude_task)",
            "" if claude_path else "npm i -g @anthropic-ai/claude-code, or set exec.claudeBin",
        )
    )

    sign_in = auth.source(settings.root)
    checks.append(
        Check(
            "claude-login",
            OK if sign_in != "interactive" else WARN,
            {
                "env": "long-lived token from CLAUDE_CODE_OAUTH_TOKEN",
                "file": "long-lived token saved by `auto-pickle login`",
                "interactive": "interactive sign-in only: it expires and unattended jobs then fail",
            }[sign_in],
            "" if sign_in != "interactive" else "run `auto-pickle login` once on this computer",
        )
    )

    finder = module_finder or importlib.util.find_spec
    has_playwright = _has_module(finder, "playwright")
    checks.append(
        Check(
            "playwright",
            OK if has_playwright else WARN,
            "importable" if has_playwright else "not installed (only needed for browser scripts)",
            "" if has_playwright else "pip install playwright && playwright install chromium",
        )
    )

    script_dir = settings.path("browser.scriptDir")
    if script_dir is not None:
        scripts_ok = script_dir.is_dir()
        checks.append(
            Check(
                "browser-scripts",
                OK if scripts_ok else WARN,
                str(script_dir),
                "" if scripts_ok else "create it, or point browser.scriptDir at your scripts",
            )
        )

    webhook = settings.resolve_secret(settings.string("notify.webhookUrl"))
    if settings.flag("notify.enabled", False):
        checks.append(
            Check(
                "notify",
                OK if webhook else WARN,
                "webhook configured" if webhook else "enabled but notify.webhookUrl is empty",
                "" if webhook else "set AUTO_PICKLE_WEBHOOK_URL in .env",
            )
        )

    lock_path = settings.path("worker.lockFile") or (root / ".auto-pickle" / "worker.lock")
    holder = WorkerLock(lock_path).holder()
    lock_detail = (
        "free"
        if holder is None
        else f"held by pid {holder.get('pid')} since {holder.get('startedAt')}"
    )
    lock_fix = ""
    if holder is not None:
        lock_fix = "stop that worker, or delete the lock if its process is gone"
    checks.append(Check("worker-lock", OK if holder is None else WARN, lock_detail, lock_fix))
    return checks


def format_report(checks: Sequence[Check]) -> str:
    """Plain text a person can read in a terminal or paste into a chat."""
    lines = [f"auto-pickle {__version__} · doctor", ""]
    marks = {OK: "[ok]  ", WARN: "[warn]", FAIL: "[fail]"}
    for check in checks:
        lines.append(f"{marks.get(check.status, '[?]   ')} {check.name:16s} {check.detail}")
        if check.fix and check.status != OK:
            lines.append(f"         -> {check.fix}")
    failures = sum(1 for check in checks if check.status == FAIL)
    warnings = sum(1 for check in checks if check.status == WARN)
    lines.append("")
    lines.append(f"{len(checks)} checks · {failures} failed · {warnings} warnings")
    return "\n".join(lines)


def report_json(checks: Sequence[Check]) -> str:
    return json.dumps(
        {
            "version": __version__,
            "platform": platform_utils.platform_label(),
            "checks": [check.as_dict() for check in checks],
        },
        ensure_ascii=False,
        indent=2,
    )


def _has_module(finder: Callable[[str], object], name: str) -> bool:
    try:
        return finder(name) is not None
    except (ImportError, ValueError, AttributeError, ModuleNotFoundError):
        return False


def _which_env() -> dict[str, str]:
    return dict(os.environ)
