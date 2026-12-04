"""Shared types and path rules for job handlers."""

from __future__ import annotations

import webbrowser
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import platform_utils
from ..config import Config
from ..errors import JobValidationError


@dataclass
class HandlerOutcome:
    """What one handler did, in the shape the done-file needs."""

    ok: bool
    summary: str
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Context:
    """Everything a handler may use. Injected, so tests never touch the network."""

    settings: Config
    root: Path
    run_fn: Callable[..., platform_utils.CommandResult] = platform_utils.run
    opener: Callable[[str], bool] = webbrowser.open
    log: Any = None

    @property
    def timeout(self) -> float:
        return self.settings.number("exec.defaultTimeoutSeconds", 600)

    @property
    def hide_window(self) -> bool:
        return self.settings.flag("exec.hideWindowOnWindows", True)


def job_timeout(job: Mapping[str, Any], ctx: Context) -> float:
    """Per-job timeout, clamped to a sane maximum."""
    raw = job.get("timeoutSeconds")
    if raw is None:
        return max(1.0, ctx.timeout)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise JobValidationError("'timeoutSeconds' must be a number") from None
    return min(max(1.0, value), 86_400.0)


def allowed_roots(ctx: Context) -> list[Path]:
    """Resolve ``paths.allowedRoots`` (default: the bridge root)."""
    configured = ctx.settings.items("paths.allowedRoots", ["."])
    roots: list[Path] = []
    for item in configured or ["."]:
        candidate = Path(item).expanduser()
        if not candidate.is_absolute():
            candidate = ctx.root / candidate
        roots.append(candidate.resolve())
    return roots or [ctx.root]


def ensure_allowed(path: Path, ctx: Context) -> Path:
    """Refuse any path outside the allow-listed roots.

    A job file is data, but the bridge acts on it with the user's own
    permissions. This keeps a typo (or a malicious pull request) from pointing a
    deploy script at ``~/.ssh`` or ``C:\\Windows``.
    """
    resolved = Path(path).expanduser().resolve()
    roots = allowed_roots(ctx)
    if not any(platform_utils.is_within(resolved, root) for root in roots):
        raise JobValidationError(
            f"{resolved} is outside paths.allowedRoots ({', '.join(str(r) for r in roots)})"
        )
    return resolved


def resolve_dir(job: Mapping[str, Any], ctx: Context, key: str = "cwd") -> Path:
    """Resolve the working directory a job asks for, or the configured default."""
    raw = job.get(key)
    if raw is None:
        raw = ctx.settings.string("exec.defaultWorkdir", ".")
    candidate = Path(str(raw)).expanduser()
    if not candidate.is_absolute():
        candidate = ctx.root / candidate
    resolved = ensure_allowed(candidate, ctx)
    if not resolved.is_dir():
        raise JobValidationError(f"working directory does not exist: {resolved}")
    return resolved


def resolve_repo(job: Mapping[str, Any], ctx: Context) -> Path:
    """Resolve ``job["repo"]``.

    Accepted, in order: an absolute or relative path, a key in the ``repos`` map
    in the config, or a directory with that name under one of ``paths.searchRoots``.
    """
    raw = job.get("repo")
    if not raw:
        return resolve_dir(job, ctx)
    text = str(raw).strip()

    mapped = ctx.settings.get(f"repos.{text}")
    if isinstance(mapped, str) and mapped:
        return ensure_allowed(Path(mapped).expanduser(), ctx)

    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        candidate = ctx.root / candidate
    if candidate.is_dir():
        return ensure_allowed(candidate, ctx)

    for root_text in ctx.settings.items("paths.searchRoots", []):
        search_root = Path(root_text).expanduser()
        if not search_root.is_absolute():
            search_root = ctx.root / search_root
        for possible in (search_root / text, search_root / text / text):
            if possible.is_dir():
                return ensure_allowed(possible, ctx)

    raise JobValidationError(
        f"repository {text!r} not found; add it to the 'repos' map in config.json"
    )


def resolve_script(raw: object, ctx: Context) -> Path:
    """Resolve a script path, defaulting to ``browser.scriptDir`` for bare names."""
    if not isinstance(raw, (str, Path)) or not str(raw).strip():
        raise JobValidationError("'script' must be a non-empty path")
    candidate = Path(str(raw)).expanduser()
    if not candidate.is_absolute():
        base = ctx.settings.path("browser.scriptDir") or ctx.root
        by_script_dir = base / candidate
        candidate = by_script_dir if by_script_dir.exists() else ctx.root / candidate
    resolved = ensure_allowed(candidate, ctx)
    if not resolved.is_file():
        raise JobValidationError(f"script not found: {resolved}")
    return resolved


def string_list(value: object, *, key: str = "args") -> list[str]:
    """Accept a list of strings (or numbers) and reject anything else."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    raise JobValidationError(f"'{key}' must be a list of strings")
