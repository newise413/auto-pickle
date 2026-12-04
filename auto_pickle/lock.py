"""A pid lock so two workers never process the same queue.

Two workers racing on one queue is not fatal — ``done`` files are written
atomically and the second worker skips them — but it doubles the git pushes and
can run a deploy twice. The lock makes that impossible.

A stale lock (process gone, or older than ``worker.lockStaleSeconds``) is taken
over automatically: after a crash or a reboot nobody should have to delete a file
by hand before the bridge starts again.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .errors import LockError
from .platform_utils import pid_alive as default_pid_alive


@dataclass(frozen=True)
class LockInfo:
    path: Path
    pid: int
    started_at: str


class WorkerLock:
    """Exclusive-ish lock file with pid and timestamp."""

    def __init__(
        self,
        path: Path | str,
        *,
        stale_seconds: float = 3600,
        pid_alive: Callable[[int], bool] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.path = Path(path)
        self.stale_seconds = stale_seconds
        self._pid_alive = pid_alive or default_pid_alive
        self._now = now or (lambda: datetime.now(timezone.utc))

    def read(self) -> dict[str, object] | None:
        try:
            parsed = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return parsed if isinstance(parsed, dict) else None

    def holder(self) -> dict[str, object] | None:
        """Return the current lock payload when it is still live, else ``None``."""
        data = self.read()
        if data is None:
            return None
        try:
            pid = int(data.get("pid") or 0)
        except (TypeError, ValueError):
            return None
        if pid <= 0:
            return None
        if not self._pid_alive(pid):
            return None
        started = _parse_time(data.get("startedAt"))
        if started is not None:
            age = (self._now() - started).total_seconds()
            if age > self.stale_seconds:
                return None
        return data

    def acquire(self) -> LockInfo:
        """Take the lock or raise :class:`LockError` naming the holder."""
        live = self.holder()
        if live is not None:
            raise LockError(
                f"another worker is running (pid {live.get('pid')}, "
                f"since {live.get('startedAt')}); stop it or delete {self.path}"
            )
        started = self._now().isoformat(timespec="seconds")
        payload = {"pid": os.getpid(), "startedAt": started}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(f".{self.path.name}.tmp")
        temp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(temp, self.path)
        return LockInfo(path=self.path, pid=os.getpid(), started_at=started)

    def release(self) -> None:
        data = self.read()
        if data is not None and int(data.get("pid") or 0) not in {0, os.getpid()}:
            return
        self.path.unlink(missing_ok=True)

    def __enter__(self) -> WorkerLock:
        self.acquire()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.release()


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed
