"""Handler registry — the only place that maps a ``kind`` string to code."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from ..errors import JobValidationError
from . import browser_task, claude_task, deploy_task, shell_task
from .base import Context, HandlerOutcome

Handler = Callable[[Mapping[str, Any], Context], HandlerOutcome]

REGISTRY: dict[str, Handler] = {
    "claude_task": claude_task.handle,
    "local_browser_task": browser_task.handle,
    "playwright_script": browser_task.handle,
    "browser_task": browser_task.handle,
    "deploy_task": deploy_task.handle,
    "shell_task": shell_task.handle,
}

KNOWN_KINDS: tuple[str, ...] = tuple(sorted(REGISTRY))

__all__ = ["KNOWN_KINDS", "REGISTRY", "Context", "HandlerOutcome", "get_handler"]


def get_handler(kind: str) -> Handler:
    """Return the handler for ``kind`` or raise a validation error."""
    try:
        return REGISTRY[kind]
    except KeyError:
        raise JobValidationError(
            f"unknown kind {kind!r}; supported kinds: {', '.join(KNOWN_KINDS)}"
        ) from None
