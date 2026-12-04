"""The queue on disk: read ``pending``, write ``done``, archive what was handled.

A job is one JSON file. The filename is the job id. The queue is deliberately
plain files in git: they diff, they review, they survive a reboot, and every
person and every agent already knows how to write one.

Layout::

    dispatch/
      pending/   20261205-101500-naver-login.json   <- work to do
      done/      20261205-101500-naver-login.json   <- result, written by the bridge
      archive/   20261205-101500-naver-login.json   <- the original request, kept for audit

Writes are atomic (temp file + ``os.replace``) so a crash mid-write can never
leave a half-written result that a later reader mistakes for a finished job.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .errors import JobValidationError

DEFAULT_MAX_JOB_BYTES = 262_144  # 256 KiB is generous for a prompt and a few paths
_SLUG_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class Job:
    """One queued unit of work, already parsed."""

    job_id: str
    path: Path
    data: Mapping[str, Any]

    @property
    def kind(self) -> str:
        return str(self.data.get("kind", "")).strip()

    @property
    def title(self) -> str:
        return str(self.data.get("title") or self.job_id)


@dataclass
class ScanResult:
    """What one pass over ``dispatch/pending`` found."""

    jobs: list[Job] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.jobs or self.skipped or self.errors)


def job_id_from_filename(path: Path | str) -> str:
    return Path(path).stem


def build_job_id(kind: str, title: str | None = None, now: datetime | None = None) -> str:
    """``20261205-101500-naver-login`` — sorts chronologically, reads like a title."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%d-%H%M%S")
    slug = slugify(title or kind)
    return f"{stamp}-{slug}" if slug else stamp


def slugify(value: str, limit: int = 40) -> str:
    slug = _SLUG_RE.sub("-", (value or "").lower()).strip("-")
    return slug[:limit].strip("-")


def validate_job(
    data: object,
    *,
    allowed_kinds: Iterable[str] | None = None,
    max_bytes: int = DEFAULT_MAX_JOB_BYTES,
    size_bytes: int | None = None,
) -> dict[str, Any]:
    """Return the job as a dict, or raise :class:`JobValidationError`.

    Validation is intentionally strict about shape and lenient about extras: an
    unknown key is ignored by the handler, but a missing ``kind`` or an absurd
    size is refused before anything runs.
    """
    if isinstance(data, bytes):
        size_bytes = len(data) if size_bytes is None else size_bytes
        try:
            data = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise JobValidationError(f"job is not valid UTF-8 JSON: {exc}") from exc

    if not isinstance(data, Mapping):
        raise JobValidationError("job must be a JSON object")

    if size_bytes is not None and size_bytes > max_bytes:
        raise JobValidationError(
            f"job is {size_bytes} bytes, over the {max_bytes} byte limit; "
            "put large payloads in a file and reference its path"
        )

    kind = data.get("kind")
    if not isinstance(kind, str) or not kind.strip():
        raise JobValidationError("job is missing a non-empty string 'kind'")

    known = set(allowed_kinds) if allowed_kinds is not None else set(_known_kinds())
    if known and kind not in known:
        raise JobValidationError(
            f"unknown kind {kind!r}; supported kinds: {', '.join(sorted(known))}"
        )

    timeout = data.get("timeoutSeconds")
    if timeout is not None:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise JobValidationError("'timeoutSeconds' must be a number")
        if timeout <= 0:
            raise JobValidationError("'timeoutSeconds' must be greater than zero")
        if timeout > 86_400:
            raise JobValidationError("'timeoutSeconds' may not exceed 86400 (24h)")

    return dict(data)


def scan_pending(
    pending_dir: Path,
    done_dir: Path,
    *,
    allowed_kinds: Iterable[str] | None = None,
    max_jobs: int = 5,
    max_job_bytes: int = DEFAULT_MAX_JOB_BYTES,
) -> ScanResult:
    """Collect runnable jobs, newest filename last, capped at ``max_jobs``.

    Files that already have a result in ``done`` are reported as skipped rather
    than run twice — the bridge may restart at any point and re-scan.
    """
    result = ScanResult()
    pending = Path(pending_dir)
    if not pending.is_dir():
        return result

    for path in sorted(pending.glob("*.json")):
        if len(result.jobs) >= max_jobs:
            break
        if not path.is_file() or path.name.startswith("."):
            continue

        job_id = job_id_from_filename(path)
        if (Path(done_dir) / path.name).exists():
            result.skipped.append({"id": job_id, "file": path.name, "reason": "already-done"})
            continue

        try:
            size = path.stat().st_size
            raw = path.read_text(encoding="utf-8")
            data = validate_job(
                json.loads(raw),
                allowed_kinds=allowed_kinds,
                max_bytes=max_job_bytes,
                size_bytes=size,
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            result.errors.append({"id": job_id, "file": path.name, "reason": f"unreadable: {exc}"})
            continue
        except JobValidationError as exc:
            result.errors.append({"id": job_id, "file": path.name, "reason": str(exc)})
            continue

        result.jobs.append(Job(job_id=job_id, path=path, data=data))
    return result


def write_result(done_dir: Path, job_id: str, payload: Mapping[str, Any]) -> Path:
    """Atomically write ``done/<job_id>.json`` and return its path."""
    target_dir = Path(done_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{job_id}.json"
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    temp = target.with_name(f".{target.name}.tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, target)
    return target


def read_result(done_dir: Path, job_id: str) -> dict[str, Any] | None:
    """Read a finished result, or ``None`` when it does not exist yet."""
    path = Path(done_dir) / f"{job_id}.json"
    if not path.is_file():
        return None
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def archive_job(job_path: Path, archive_dir: Path) -> Path:
    """Move a handled request out of ``pending`` into ``archive``."""
    source = Path(job_path)
    target_dir = Path(archive_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / source.name
    try:
        os.replace(source, target)
    except OSError:
        # Windows cannot replace across devices; copy-then-remove is enough here.
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        source.unlink(missing_ok=True)
    return target


def list_results(done_dir: Path, limit: int = 20) -> list[dict[str, Any]]:
    """Most recent results first, for ``auto-pickle list``."""
    directory = Path(done_dir)
    if not directory.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            rows.append(data)
        if len(rows) >= limit:
            break
    return rows


def _known_kinds() -> tuple[str, ...]:
    from .handlers import KNOWN_KINDS  # noqa: PLC0415 - avoids a circular import

    return KNOWN_KINDS
