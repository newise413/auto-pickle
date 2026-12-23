"""The worker: pull, run what is queued, write results, push, tell someone.

One tick looks like this::

    git pull --ff-only
      dispatch/pending/*.json  ->  handler  ->  dispatch/done/*.json
                                       |
                                       +--> dispatch/archive/*.json (the request)
      git add / commit / pull --rebase / push
      optional webhook

Every step is defensive. A pull that fails (offline laptop) still lets already
fetched jobs run; a push that fails still leaves the result on disk; a webhook
that fails is logged and forgotten. The one thing that must never happen is a job
that half-runs and reports success, so results are written only after a process
actually exits.
"""

from __future__ import annotations

import json
import random
import time
import traceback
import webbrowser
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__, platform_utils, queue
from .config import Config
from .errors import BridgeError, JobValidationError
from .git_sync import Git
from .handlers import KNOWN_KINDS, Context, HandlerOutcome, get_handler
from .lock import WorkerLock
from .log import Log
from .notify import Notifier
from .redact import redact


@dataclass
class TickReport:
    """What one pass did — returned by :meth:`Worker.tick` and shown by the CLI."""

    at: str = ""
    pulled: str = "skipped"
    processed: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    commit: str = "skipped"

    @property
    def ran(self) -> int:
        return len(self.processed)

    @property
    def failures(self) -> int:
        return sum(1 for item in self.processed if not item.get("ok"))

    def as_dict(self) -> dict[str, Any]:
        return {
            "at": self.at,
            "pulled": self.pulled,
            "ran": self.ran,
            "failures": self.failures,
            "processed": self.processed,
            "skipped": self.skipped,
            "errors": self.errors,
            "commit": self.commit,
        }


class Worker:
    """Polls the queue and executes jobs with local privileges."""

    def __init__(
        self,
        settings: Config,
        *,
        run_fn: Callable[..., platform_utils.CommandResult] | None = None,
        opener: Callable[[str], bool] | None = None,
        notifier: Notifier | None = None,
        log: Log | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings
        self.root = settings.root
        self.pending_dir = settings.path("queue.pendingDir") or (self.root / "dispatch" / "pending")
        self.done_dir = settings.path("queue.doneDir") or (self.root / "dispatch" / "done")
        self.archive_dir = settings.path("queue.archiveDir") or (self.root / "dispatch" / "archive")
        self.max_per_tick = max(1, settings.integer("queue.maxPerTick", 5))
        self.max_job_bytes = settings.integer("queue.maxJobBytes", queue.DEFAULT_MAX_JOB_BYTES)
        self.archive_processed = settings.flag("queue.archiveProcessed", True)
        self.poll_seconds = max(5.0, settings.number("worker.pollSeconds", 60))
        self.jitter_seconds = max(0.0, settings.number("worker.jitterSeconds", 5))
        self.git = Git(
            self.root,
            git_bin=settings.string("repo.gitBin", "git"),
            branch=settings.string("repo.branch", "main"),
            remote=settings.string("repo.remote", "origin"),
            run_fn=run_fn,
            hide_window=settings.flag("exec.hideWindowOnWindows", True),
        )
        self.ctx = Context(
            settings=settings,
            root=self.root,
            run_fn=run_fn or platform_utils.run,
            opener=opener or _default_opener(),
            log=log,
        )
        self.log = log or Log()
        self.notifier = notifier if notifier is not None else Notifier(settings)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._secrets = [settings.resolve_secret(settings.string("notify.webhookUrl"))]

    # ------------------------------------------------------------------ set-up
    def ensure_layout(self) -> None:
        """Create the queue directories and a ``.gitignore`` for local state."""
        for directory in (self.pending_dir, self.done_dir, self.archive_dir):
            Path(directory).mkdir(parents=True, exist_ok=True)
        local = self.root / ".auto-pickle"
        local.mkdir(parents=True, exist_ok=True)
        ignore = local / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n!.gitignore\n", encoding="utf-8")

    def lock(self) -> WorkerLock:
        path = self.settings.path("worker.lockFile") or (self.root / ".auto-pickle" / "worker.lock")
        return WorkerLock(
            path,
            stale_seconds=self.settings.number("worker.lockStaleSeconds", 3600),
        )

    # ------------------------------------------------------------------- ticks
    def tick(self) -> TickReport:
        report = TickReport(at=self.clock().isoformat(timespec="seconds"))
        self.ensure_layout()

        if self.git.is_worktree():
            busy = self.git.operation_in_progress()
            if busy:
                self.log.error("repo-busy", detail=busy)
                report.pulled = busy
                report.errors.append({"id": "-", "reason": busy})
                return report

        if self.settings.flag("repo.autoPull", True) and self.git.is_worktree():
            pull = self.git.pull()
            report.pulled = pull.detail or ("ok" if pull.ok else "failed")
            if not pull.ok:
                self.log.warn("pull-failed", detail=pull.detail)

        scan = queue.scan_pending(
            self.pending_dir,
            self.done_dir,
            allowed_kinds=KNOWN_KINDS,
            max_jobs=self.max_per_tick,
            max_job_bytes=self.max_job_bytes,
        )
        report.skipped.extend(scan.skipped)

        for bad in scan.errors:
            self.log.warn("job-invalid", id=bad["id"], reason=bad["reason"])
            payload = self._invalid_payload(bad["id"], bad["reason"])
            self._finish(report, payload, self.pending_dir / bad["file"])

        for job in scan.jobs:
            payload = self.execute_job(job)
            self._finish(report, payload, job.path)

        if self.settings.flag("repo.commitResults", True) and report.ran:
            report.commit = self._commit(report)
        return report

    def execute_job(self, job: queue.Job) -> dict[str, Any]:
        """Run one job and return the done-file payload (never raises)."""
        data = dict(job.data)
        data.setdefault("id", job.job_id)
        started = self.clock()
        began = time.monotonic()
        self.log.info("job-start", id=job.job_id, kind=job.kind, title=job.title)

        outcome: HandlerOutcome
        try:
            handler = get_handler(job.kind)
            outcome = handler(data, self.ctx)
        except JobValidationError as exc:
            outcome = HandlerOutcome(ok=False, summary=f"rejected: {exc}", meta={"rejected": True})
        except BridgeError as exc:
            outcome = HandlerOutcome(ok=False, summary=str(exc), meta={"error": type(exc).__name__})
        except Exception as exc:  # noqa: BLE001 - a bad job must not kill the worker
            self.log.error("job-crashed", id=job.job_id, detail=redact(str(exc), self._secrets))
            outcome = HandlerOutcome(
                ok=False,
                summary=f"internal error: {type(exc).__name__}: {exc}",
                stderr=platform_utils.tail(traceback.format_exc(), 2000),
                meta={"error": type(exc).__name__},
            )

        finished = self.clock()
        payload = {
            "id": job.job_id,
            "kind": job.kind,
            "title": job.title,
            "ok": bool(outcome.ok),
            "summary": redact(outcome.summary, self._secrets),
            "startedAt": started.isoformat(timespec="seconds"),
            "finishedAt": finished.isoformat(timespec="seconds"),
            "durationMs": int((time.monotonic() - began) * 1000),
            "exitCode": outcome.exit_code,
            "stdoutTail": redact(outcome.stdout, self._secrets),
            "stderrTail": redact(outcome.stderr, self._secrets),
            "meta": _jsonable(outcome.meta),
            "bridge": {
                "version": __version__,
                "platform": platform_utils.platform_label(),
                "python": platform_utils.python_version(),
            },
        }
        self.log.info(
            "job-end",
            id=job.job_id,
            ok=payload["ok"],
            ms=payload["durationMs"],
            summary=payload["summary"],
        )
        return payload

    # ---------------------------------------------------------------- finishing
    def _finish(
        self,
        report: TickReport,
        payload: dict[str, Any],
        job_path: Path | None,
    ) -> None:
        job_id = str(payload.get("id") or "job")
        try:
            queue.write_result(self.done_dir, job_id, payload)
        except OSError as exc:
            self.log.error("result-write-failed", id=job_id, detail=str(exc))
            report.errors.append({"id": job_id, "reason": f"could not write result: {exc}"})
            return

        report.processed.append(
            {"id": job_id, "ok": payload.get("ok"), "summary": payload.get("summary")}
        )

        if job_path is not None and self.archive_processed:
            try:
                queue.archive_job(job_path, self.archive_dir)
            except OSError as exc:
                self.log.warn("archive-failed", id=job_id, detail=str(exc))
                report.errors.append({"id": job_id, "reason": f"could not archive: {exc}"})

        self._notify(payload)

    def _notify(self, payload: Mapping[str, Any]) -> None:
        event = "done" if payload.get("ok") else "failed"
        try:
            outcome = self.notifier.send(payload, event=event)
        except Exception as exc:  # noqa: BLE001 - notifications are best effort
            self.log.warn("notify-crashed", detail=str(exc))
            return
        if outcome.detail != "disabled":
            self.log.info("notify", event=event, result=outcome.detail)

    def _commit(self, report: TickReport) -> str:
        ids = ", ".join(str(item["id"]) for item in report.processed[:5])
        suffix = "" if report.ran <= 5 else f" +{report.ran - 5}"
        status = "ok" if report.failures == 0 else f"{report.failures} failed"
        message = f"auto-pickle: {report.ran} job(s) {status}\n\n{ids}{suffix}"
        outcome = self.git.commit_and_push(
            message,
            paths=[str(self.pending_dir), str(self.done_dir), str(self.archive_dir)],
            push=self.settings.flag("repo.pushResults", True),
        )
        if not outcome.ok:
            self.log.warn("commit-failed", detail=outcome.detail)
        return outcome.detail or ("ok" if outcome.ok else "failed")

    def _invalid_payload(self, job_id: str, reason: str) -> dict[str, Any]:
        stamp = self.clock().isoformat(timespec="seconds")
        return {
            "id": job_id,
            "kind": None,
            "ok": False,
            "summary": f"invalid job: {reason}",
            "startedAt": stamp,
            "finishedAt": stamp,
            "durationMs": 0,
            "exitCode": None,
            "stdoutTail": "",
            "stderrTail": "",
            "meta": {"rejected": True},
            "bridge": {"version": __version__, "platform": platform_utils.platform_label()},
        }

    # -------------------------------------------------------------- the loop
    def run_forever(self, *, max_ticks: int | None = None) -> list[TickReport]:
        """Blocking loop with jitter. ``max_ticks`` exists for tests and cron."""
        reports: list[TickReport] = []
        ticks = 0
        while max_ticks is None or ticks < max_ticks:
            ticks += 1
            reports.append(self.tick())
            if max_ticks is not None and ticks >= max_ticks:
                break
            time.sleep(self.poll_seconds + random.uniform(0, self.jitter_seconds))  # noqa: S311
        return reports

    # ------------------------------------------------------------------ status
    def counts(self) -> dict[str, int]:
        def _count(directory: Path) -> int:
            return len(list(Path(directory).glob("*.json"))) if Path(directory).is_dir() else 0

        return {
            "pending": _count(self.pending_dir),
            "done": _count(self.done_dir),
            "archive": _count(self.archive_dir),
        }


def _default_opener() -> Callable[[str], bool]:
    return webbrowser.open


def _jsonable(value: Any) -> Any:
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        if isinstance(value, Mapping):
            return {str(key): str(item) for key, item in dict(value).items()}
        return str(value)
    return value
