"""A tiny logger: readable lines on stderr, JSON lines in a file.

Services capture stderr; humans read the file. Both get the same redacted text so
a token in a subprocess error never ends up in ``logs/`` either.
"""

from __future__ import annotations

import contextlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

from .redact import redact

LEVELS = {"debug": 10, "info": 20, "warn": 30, "error": 40}


class Log:
    """Level-filtered logger with optional JSON-lines file sink."""

    def __init__(
        self,
        path: Path | str | None = None,
        *,
        level: str = "info",
        stream: TextIO | None = None,
        secrets: object = (),
    ) -> None:
        self.path = Path(path) if path else None
        self.level = LEVELS.get(level.lower(), 20)
        self.stream = stream if stream is not None else sys.stderr
        self.secrets = secrets
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def debug(self, name: str, **fields: Any) -> None:
        self._write("debug", name, fields)

    def info(self, name: str, **fields: Any) -> None:
        self._write("info", name, fields)

    def warn(self, name: str, **fields: Any) -> None:
        self._write("warn", name, fields)

    def error(self, name: str, **fields: Any) -> None:
        self._write("error", name, fields)

    def bind(self, **fields: Any) -> Log:
        """Return a child logger that adds fixed fields to every line."""
        child = Log(self.path, level=_name_of(self.level), stream=self.stream, secrets=self.secrets)
        child._fixed = fields  # noqa: SLF001 - same class
        return child

    def _write(self, level: str, name: str, fields: dict[str, Any]) -> None:
        if LEVELS[level] < self.level:
            return
        payload = {**getattr(self, "_fixed", {}), **fields}
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        clean = {key: _clean(value) for key, value in payload.items()}
        text = " ".join(f"{key}={value}" for key, value in clean.items() if value != "")
        line = f"{stamp} {level.upper():5s} {name}"
        if text:
            line = f"{line} {text}"
        with contextlib.suppress(OSError, ValueError):
            print(redact(line, self.secrets), file=self.stream, flush=True)
        if self.path:
            record = {"ts": stamp, "level": level, "event": name, **clean}
            text_record = redact(json.dumps(record, ensure_ascii=False), self.secrets)
            with (
                contextlib.suppress(OSError),
                self.path.open("a", encoding="utf-8") as handle,
            ):
                handle.write(text_record + "\n")


def _clean(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, Path):
        return str(value)
    return str(value)


def _name_of(level: int) -> str:
    for name, value in LEVELS.items():
        if value == level:
            return name
    return "info"
