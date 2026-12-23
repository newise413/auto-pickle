"""``deploy_task`` — pull a repository, then run its deploy script.

    {
      "kind": "deploy_task",
      "title": "ship the landing page",
      "repo": "my-site",
      "script": "scripts/deploy.sh",
      "pull": true
    }

The pull is fast-forward only. If the local checkout has diverged, the job fails
loudly instead of merging two histories behind your back — a deploy is the worst
moment to discover a merge commit nobody reviewed.

Scripts are started with the interpreter that matches their suffix (see
:func:`auto_pickle.platform_utils.script_argv`), so the same job file works on
macOS, Linux and Windows.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .. import platform_utils
from ..errors import JobValidationError
from ..git_sync import Git
from .base import Context, HandlerOutcome, ensure_allowed, job_timeout, resolve_repo, string_list


def handle(job: Mapping[str, Any], ctx: Context) -> HandlerOutcome:
    target = resolve_repo(job, ctx)
    pull = job.get("pull")
    pull_requested = ctx.settings.flag("deploy.pull", True) if pull is None else bool(pull)

    pull_detail = "skipped"
    if pull_requested and (target / ".git").exists():
        git = Git(
            target,
            git_bin=ctx.settings.string("repo.gitBin", "git"),
            branch=str(job.get("branch") or ctx.settings.string("repo.branch", "main")),
            remote=ctx.settings.string("repo.remote", "origin"),
            run_fn=ctx.run_fn,
            hide_window=ctx.hide_window,
        )
        outcome = git.pull()
        pull_detail = outcome.detail
        if not outcome.ok:
            return HandlerOutcome(
                ok=False,
                summary=f"deploy aborted: could not fast-forward {target.name} ({outcome.detail})",
                stderr=outcome.stderr,
                meta={"repo": str(target), "pull": pull_detail},
            )

    argv = _build_argv(job, ctx, target)
    result = ctx.run_fn(
        argv,
        cwd=target,
        timeout=job_timeout(job, ctx),
        hide_window=ctx.hide_window,
    )
    title = str(job.get("title") or f"deploy {target.name}")
    summary = f"{title}: ok" if result.ok else f"{title}: {result.describe()}"
    return HandlerOutcome(
        ok=result.ok,
        summary=summary,
        stdout=platform_utils.tail(result.stdout, 3000),
        stderr=platform_utils.tail(result.stderr, 2000),
        exit_code=result.exit_code,
        meta={"repo": str(target), "argv": argv, "pull": pull_detail},
    )


def _build_argv(job: Mapping[str, Any], ctx: Context, target) -> list[str]:
    args = string_list(job.get("args"))
    script = job.get("script")
    if script:
        path = ensure_allowed(target / str(script), ctx)
        if not path.is_file():
            raise JobValidationError(f"deploy script not found: {path}")
        try:
            return platform_utils.script_argv(path, args=args)
        except FileNotFoundError as exc:
            raise JobValidationError(str(exc)) from exc

    argv = string_list(job.get("argv"), key="argv")
    if argv:
        return argv + args

    command = job.get("command")
    if isinstance(command, str) and command.strip():
        try:
            return platform_utils.split_command(command) + args
        except ValueError as exc:
            raise JobValidationError(str(exc)) from exc

    raise JobValidationError("deploy_task needs 'script', 'argv' or 'command'")
