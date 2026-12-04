"""``local_browser_task`` — drive the browser that lives on this machine.

Two shapes:

* ``{"kind": "local_browser_task", "url": "https://..."}`` opens the site in the
  user's everyday browser, with the everyday profile and its cookies. Zero
  automation: perfect for "just open the page where I am already logged in".
* ``{"kind": "local_browser_task", "script": "naver_login_check.py"}`` runs a
  Playwright script through the bridge interpreter with a persistent profile
  directory handed to it in ``AUTO_PICKLE_PROFILE_DIR``.

Either way the request travels through git and executes on the residential
connection, which is the entire point: no datacenter IP, no fresh browser
fingerprint, no cookie jar that has never seen the site.
"""

from __future__ import annotations

import urllib.parse
from collections.abc import Mapping
from typing import Any

from .. import platform_utils
from ..errors import HandlerError, JobValidationError
from .base import Context, HandlerOutcome, job_timeout, resolve_script, string_list

_ALIASES = {"local_browser_task", "playwright_script", "browser_task"}


def handle(job: Mapping[str, Any], ctx: Context) -> HandlerOutcome:
    url = str(job.get("url") or "").strip()
    script = job.get("script")

    if url and not script:
        return _open_url(url, job, ctx)
    if not script:
        raise JobValidationError("local_browser_task needs either 'script' or 'url'")

    script_path = resolve_script(script, ctx)
    profile_name = str(job.get("profile") or "default")
    profile_root = ctx.settings.path("browser.profileDir") or (
        ctx.root / ".auto-pickle" / "browser-profile"
    )
    profile_dir = profile_root / profile_name
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HandlerError(f"cannot create browser profile at {profile_dir}: {exc}") from exc

    headless = job.get("headless")
    if headless is None:
        headless = ctx.settings.flag("browser.headless", False)

    env = {
        "AUTO_PICKLE_PROFILE_DIR": str(profile_dir),
        "AUTO_PICKLE_HEADLESS": "1" if headless else "0",
        "AUTO_PICKLE_CHANNEL": ctx.settings.string("browser.channel", "chrome"),
        "AUTO_PICKLE_BRIDGE_ROOT": str(ctx.root),
        "AUTO_PICKLE_JOB_ID": str(job.get("id") or ""),
    }
    argv = platform_utils.script_argv(script_path, args=string_list(job.get("args")))

    result = ctx.run_fn(
        argv,
        cwd=script_path.parent,
        env=env,
        timeout=job_timeout(job, ctx),
        hide_window=ctx.hide_window,
    )

    label = job.get("title") or f"browser script {script_path.name}"
    summary = f"{label}: ok" if result.ok else f"{label}: {result.describe()}"

    return HandlerOutcome(
        ok=result.ok,
        summary=str(summary),
        stdout=platform_utils.tail(result.stdout),
        stderr=platform_utils.tail(result.stderr, 2000),
        exit_code=result.exit_code,
        meta={
            "script": str(script_path),
            "profile": profile_name,
            "profileDir": str(profile_dir),
            "channel": env["AUTO_PICKLE_CHANNEL"],
        },
    )


def _open_url(url: str, job: Mapping[str, Any], ctx: Context) -> HandlerOutcome:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise JobValidationError("'url' must start with http:// or https://")

    opened = bool(ctx.opener(url))
    if not opened:
        raise HandlerError(
            f"no application would open {url}; set a default browser for this user session"
        )
    return HandlerOutcome(
        ok=True,
        summary=str(job.get("title") or f"opened {parsed.netloc} in the local browser"),
        meta={"url": url},
    )


def is_browser_kind(kind: str) -> bool:
    return kind in _ALIASES
