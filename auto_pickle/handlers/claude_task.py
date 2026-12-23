"""``claude_task`` — run the local Claude Code CLI with a prompt.

This is the "wake up the coding agent on my desk" job. The remote side writes a
prompt; the machine that owns the repository runs it where the code, the branch
and the credentials already live.

    {
      "kind": "claude_task",
      "title": "nightly docs pass",
      "repo": "my-site",
      "prompt": "Update README screenshots and commit the change.",
      "timeoutSeconds": 1800
    }
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .. import auth, platform_utils
from ..errors import HandlerError, JobValidationError
from .base import Context, HandlerOutcome, job_timeout, resolve_repo, string_list


def build_argv(settings: Any, prompt: str, extra: list[str]) -> tuple[list[str], str]:
    """Build ``claude``'s argv from the configured template.

    ``exec.claudeArgs`` defaults to ``["-p", "{prompt}", "--permission-mode", "acceptEdits"]``.
    ``{prompt}`` is substituted; if the template has no placeholder the prompt is
    appended, so a custom template never silently drops the instruction.
    """
    template = settings.items(
        "exec.claudeArgs", ["-p", "{prompt}", "--permission-mode", "acceptEdits"]
    )
    argv: list[str] = []
    placed = False
    for part in template:
        if "{prompt}" in part:
            argv.append(part.replace("{prompt}", prompt))
            placed = True
        else:
            argv.append(part)
    if not placed:
        argv.append(prompt)
    argv.extend(extra)
    binary = settings.string("exec.claudeBin", "claude")
    return argv, binary


def handle(job: Mapping[str, Any], ctx: Context) -> HandlerOutcome:
    prompt = str(job.get("prompt") or "").strip()
    if not prompt:
        raise JobValidationError("claude_task requires a non-empty 'prompt'")

    binary = ctx.settings.string("exec.claudeBin", "claude")
    executable = platform_utils.resolve_executable(binary)
    if not executable:
        raise HandlerError(
            f"'{binary}' was not found on PATH. Install Claude Code "
            "(npm i -g @anthropic-ai/claude-code) or set exec.claudeBin to its full path."
        )

    target = resolve_repo(job, ctx)
    args, _ = build_argv(ctx.settings, prompt, string_list(job.get("args")))
    argv = [executable, *args]

    extra_env = auth.child_env(ctx.root)
    result = ctx.run_fn(
        argv,
        cwd=target,
        timeout=job_timeout(job, ctx),
        hide_window=ctx.hide_window,
        **({"env": extra_env} if extra_env else {}),
    )
    summary = (
        f"claude finished in {target.name}"
        if result.ok
        else f"claude {result.describe()} in {target.name}"
    )
    if not result.ok and auth.looks_like_auth_failure(result.stdout, result.stderr):
        summary = auth.LOGIN_HINT
    return HandlerOutcome(
        ok=result.ok,
        summary=summary,
        stdout=platform_utils.tail(result.stdout),
        stderr=platform_utils.tail(result.stderr, 2000),
        exit_code=result.exit_code,
        meta={
            "repo": str(target),
            "promptChars": len(prompt),
            "signIn": auth.source(ctx.root),
        },
    )
