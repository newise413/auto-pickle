"""Best-effort redaction for anything that leaves the machine.

Job output is copied into ``dispatch/done`` and therefore into git history, which
is exactly the wrong place for a leaked API key. These patterns catch the common
shapes (GitHub, OpenAI/Anthropic, Slack, AWS, Stripe, generic bearer tokens and
``--token=...`` flags). They are a safety net, not a guarantee: never echo a
secret on purpose and assume something will slip through.
"""

from __future__ import annotations

import re

MASK = "***REDACTED***"

_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b"),
    re.compile(r"\bsk-proj-[A-Za-z0-9_\-]{20,}\b"),
    re.compile(r"\bxox[abpsr]-[A-Za-z0-9\-]{10,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bASIA[0-9A-Z]{16}\b"),
    re.compile(r"\b(sk|pk)_(live|test)_[A-Za-z0-9]{10,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{16,}"),
    re.compile(
        r"(?i)\b(api[_-]?key|token|secret|password|passwd|pwd)\b\s*[=:]\s*[\"']?([^\s\"']{8,})"
    ),
    re.compile(r"(--?(?:token|api-key|apikey|password|secret)[= ])([^\s\"']{8,})"),
)


def redact(text: str | None, extra_secrets: object = ()) -> str:
    """Mask token-shaped strings, plus any explicitly known secret values."""
    if not text:
        return ""
    result = str(text)
    for secret in _known(extra_secrets):
        if secret and len(secret) >= 6:
            result = result.replace(secret, MASK)
    for pattern in _PATTERNS:
        result = pattern.sub(_replace, result)
    return result


def _replace(match: re.Match[str]) -> str:
    groups = match.groups()
    if len(groups) == 2 and groups[0] is not None and groups[1] is not None:
        return f"{groups[0]}{MASK}"
    if len(groups) == 1 and groups[0] is not None:
        return f"{groups[0]}{MASK}"
    return MASK


def _known(extra: object) -> list[str]:
    if not extra:
        return []
    if isinstance(extra, str):
        return [extra]
    try:
        return [str(item) for item in extra]  # type: ignore[union-attr]
    except TypeError:
        return []
