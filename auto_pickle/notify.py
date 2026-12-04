"""Optional webhook ping when a job finishes.

No dependencies: ``urllib.request`` with a JSON body, which every chat service
accepts. Slack wants ``{"text": ...}``, Discord wants ``{"content": ...}`` and
everything else (ntfy, Mattermost, a tiny FastAPI route) gets both keys, which is
harmless for the ones that only read one.

The webhook URL is a secret. It is stored as ``"env:AUTO_PICKLE_WEBHOOK_URL"`` in
the example config and read from ``.env``, never committed, and redacted from
logs. A notification failure is never allowed to fail the job.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .config import Config


@dataclass
class NotifyResult:
    ok: bool
    detail: str = ""

    def __bool__(self) -> bool:
        return self.ok


def build_payload(url: str, text: str) -> dict[str, Any]:
    """Pick the body shape the receiving service expects."""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if "slack" in host:
        return {"text": text}
    if "discord" in host:
        return {"content": text[:1900]}
    return {"text": text, "content": text}


def post_json(
    url: str,
    payload: Mapping[str, Any],
    *,
    timeout: float = 10,
    opener: Callable[..., Any] | None = None,
) -> NotifyResult:
    """POST ``payload`` as JSON. Returns a result instead of raising."""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "auto-pickle"},
        method="POST",
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            if 200 <= int(status) < 300:
                return NotifyResult(ok=True, detail=f"http {status}")
            return NotifyResult(ok=False, detail=f"http {status}")
    except urllib.error.HTTPError as exc:
        return NotifyResult(ok=False, detail=f"http {exc.code}")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return NotifyResult(ok=False, detail=str(exc)[:200])


class Notifier:
    """Sends the one-line summary people actually read on their phone."""

    def __init__(
        self,
        config: Config,
        *,
        opener: Callable[..., Any] | None = None,
        proxy: Callable[[str], NotifyResult] | None = None,
    ) -> None:
        self.config = config
        self.opener = opener
        self.proxy = proxy
        self.url = config.resolve_secret(config.string("notify.webhookUrl"))
        self.enabled = config.flag("notify.enabled", False) and bool(self.url)
        self.timeout = config.number("notify.timeoutSeconds", 10)
        self.events = set(config.items("notify.on", ["done", "failed"]))

    def format(self, summary: Mapping[str, Any]) -> str:
        mark = "완료" if summary.get("ok") else "실패"
        title = summary.get("title") or summary.get("id") or "job"
        body = summary.get("summary") or ""
        return f"[auto-pickle {mark}] {title}\n{body}".strip()

    def send(self, summary: Mapping[str, Any], event: str = "done") -> NotifyResult:
        """Send unless disabled, unless the event is filtered out, or unless proxied."""
        if not self.enabled:
            return NotifyResult(ok=False, detail="disabled")
        if self.events and event not in self.events:
            return NotifyResult(ok=False, detail=f"event {event} not subscribed")
        text = self.format(summary)
        if self.proxy is not None:
            return self.proxy(text)
        return post_json(
            self.url,
            build_payload(self.url, text),
            timeout=self.timeout,
            opener=self.opener,
        )
