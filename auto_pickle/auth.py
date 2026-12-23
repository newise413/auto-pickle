"""Keeping ``claude`` signed in for unattended jobs.

An interactive ``claude auth login`` expires after a while, and a worker that runs
from a scheduled task cannot renew it: every ``claude_task`` then fails with
"Failed to authenticate". ``claude setup-token`` issues a long-lived token meant
for exactly this case. ``auto-pickle login`` walks the owner through it once and
stores the token in ``.auto-pickle/claude-token`` (git-ignored, owner-only), and
``claude_task`` passes it to ``claude`` as ``CLAUDE_CODE_OAUTH_TOKEN``.

The token never goes into config.json, the queue, logs or done-files.
"""

from __future__ import annotations

import contextlib
import os
import re
from collections.abc import Mapping
from pathlib import Path

ENV_NAME = "CLAUDE_CODE_OAUTH_TOKEN"
TOKEN_FILE = "claude-token"

_AUTH_FAILURE = re.compile(
    r"failed to authenticate|claude auth login|claude setup-token|invalid api key"
    r"|please run /login|not logged in|oauth token (has )?expired|authentication_error",
    re.IGNORECASE,
)

LOGIN_HINT = (
    "클로드 로그인이 풀려 실행하지 못했습니다. 이 컴퓨터의 터미널에서 "
    "`auto-pickle login` 을 한 번 실행해 주세요 (claude sign-in expired; run `auto-pickle login`)."
)


def token_path(root: Path | str) -> Path:
    return Path(root) / ".auto-pickle" / TOKEN_FILE


def read_token(root: Path | str) -> str:
    """The saved token, or ``""`` when there is none."""
    try:
        return token_path(root).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def save_token(root: Path | str, token: str) -> Path:
    """Store the token with owner-only permissions. Raises ``ValueError`` if it looks wrong."""
    cleaned = "".join(token.split())
    if len(cleaned) < 20:
        raise ValueError("that does not look like a token (too short)")
    path = token_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(cleaned + "\n", encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)
    return path


def forget_token(root: Path | str) -> bool:
    try:
        token_path(root).unlink()
        return True
    except OSError:
        return False


def child_env(root: Path | str, env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Extra environment for ``claude``. An existing variable wins over the saved file."""
    source = os.environ if env is None else env
    if source.get(ENV_NAME):
        return {}
    token = read_token(root)
    return {ENV_NAME: token} if token else {}


def source(root: Path | str, env: Mapping[str, str] | None = None) -> str:
    """Where the sign-in comes from: ``"env"``, ``"file"`` or ``"interactive"``."""
    lookup = os.environ if env is None else env
    if lookup.get(ENV_NAME):
        return "env"
    return "file" if read_token(root) else "interactive"


def looks_like_auth_failure(*texts: str | None) -> bool:
    return any(_AUTH_FAILURE.search(text) for text in texts if text)
