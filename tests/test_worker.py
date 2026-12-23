"""The worker loop: scan, execute, report, archive, commit, notify."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from auto_pickle.config import Config
from auto_pickle.errors import LockError
from auto_pickle.git_sync import Git
from auto_pickle.notify import NotifyResult
from auto_pickle.platform_utils import CommandResult
from auto_pickle.worker import Worker
from tests.conftest import FakeRunner, read_json, write_job

KINDS = ("claude_task", "deploy_task", "local_browser_task", "shell_task")


class FakeNotifier:
    def __init__(self) -> None:
        self.sent: list[tuple[dict, str]] = []

    def send(self, summary, event="done"):  # noqa: ANN001 - duck-typed for the test
        self.sent.append((dict(summary), event))
        return NotifyResult(ok=True, detail="sent")


def make_worker(settings: Config, runner: FakeRunner, notifier=None, **overrides) -> Worker:
    if overrides:
        data = settings.as_dict()
        for dotted, value in overrides.items():
            node = data
            parts = dotted.split("__")
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value
        settings = Config(data, root=settings.root, env={})
    return Worker(settings, run_fn=runner, opener=lambda url: True, notifier=notifier)


def shell_job(root: Path, job_id: str = "job-1", **extra) -> Path:
    payload = {"kind": "shell_task", "argv": ["make", "build"], "cwd": str(root)}
    payload.update(extra)
    return write_job(root / "dispatch" / "pending", job_id, payload)


def test_tick_with_empty_queue_does_nothing(settings: Config):
    worker = make_worker(settings, FakeRunner())
    report = worker.tick()
    assert report.ran == 0
    assert report.commit == "skipped"
    assert not list((settings.root / "dispatch" / "done").glob("*.json"))


def test_tick_runs_a_job_writes_the_result_and_archives_it(settings: Config):
    source = shell_job(settings.root)
    runner = FakeRunner(CommandResult(exit_code=0, stdout="built ✓"))
    worker = make_worker(settings, runner)

    report = worker.tick()

    assert report.ran == 1
    assert report.failures == 0
    assert runner.last_argv == ["make", "build"]
    assert runner.last_kwargs["cwd"] == settings.root
    result = read_json(settings.root / "dispatch" / "done" / "job-1.json")
    assert result["ok"] is True
    assert result["kind"] == "shell_task"
    assert "built" in result["stdoutTail"]
    assert result["bridge"]["platform"]
    assert not source.exists()
    assert (settings.root / "dispatch" / "archive" / "job-1.json").exists()


def test_a_failing_command_is_recorded_not_raised(settings: Config):
    shell_job(settings.root, "job-fail")
    runner = FakeRunner(CommandResult(exit_code=2, stdout="", stderr="boom"))
    worker = make_worker(settings, runner)

    report = worker.tick()

    assert report.failures == 1
    result = read_json(settings.root / "dispatch" / "done" / "job-fail.json")
    assert result["ok"] is False
    assert result["exitCode"] == 2
    assert result["stderrTail"] == "boom"
    assert "exited 2" in result["summary"]


def test_invalid_job_gets_a_result_and_is_archived_once(settings: Config):
    bad = write_job(settings.root / "dispatch" / "pending", "job-bad", {"kind": "nope"})
    worker = make_worker(settings, FakeRunner())

    first = worker.tick()
    second = worker.tick()

    assert first.ran == 1
    assert second.ran == 0
    result = read_json(settings.root / "dispatch" / "done" / "job-bad.json")
    assert result["ok"] is False
    assert result["meta"]["rejected"] is True
    assert "unknown kind" in result["summary"]
    assert not bad.exists()
    assert (settings.root / "dispatch" / "archive" / "job-bad.json").exists()


def test_already_finished_jobs_are_skipped(settings: Config):
    shell_job(settings.root, "job-done")
    write_job(
        settings.root / "dispatch" / "done",
        "job-done",
        {"id": "job-done", "ok": True, "summary": "previous run"},
    )
    runner = FakeRunner()
    report = make_worker(settings, runner).tick()

    assert report.ran == 0
    assert report.skipped[0]["reason"] == "already-done"
    assert runner.calls == []


def test_a_crashing_handler_does_not_stop_the_batch(settings: Config):
    write_job(settings.root / "dispatch" / "pending", "job-a", {"kind": "local_browser_task"})
    shell_job(settings.root, "job-b")
    worker = make_worker(settings, FakeRunner())

    report = worker.tick()

    assert report.ran == 2
    assert report.failures == 1
    assert read_json(settings.root / "dispatch" / "done" / "job-b.json")["ok"] is True


def test_stdout_is_redacted_before_it_reaches_git(settings: Config):
    shell_job(settings.root, "job-secret")
    leaked = "token ghp_abcdefghijklmnopqrstuvwxyz0123456789 printed"
    worker = make_worker(settings, FakeRunner(CommandResult(stdout=leaked)))

    worker.tick()

    result = read_json(settings.root / "dispatch" / "done" / "job-secret.json")
    assert "ghp_ab" not in result["stdoutTail"]
    assert "REDACTED" in result["stdoutTail"]


def test_notifications_follow_the_result(settings: Config):
    shell_job(settings.root, "job-ok", argv=["make", "ok"])
    shell_job(settings.root, "job-fail", argv=["make", "fail"])

    class PickyRunner(FakeRunner):
        def __call__(self, argv, **kwargs):
            self.calls.append((list(argv), dict(kwargs)))
            code = 1 if "fail" in argv else 0
            return CommandResult(exit_code=code, stdout="", stderr="boom" if code else "")

    notifier = FakeNotifier()
    worker = make_worker(settings, PickyRunner(), notifier=notifier)

    worker.tick()

    events = sorted(event for _, event in notifier.sent)
    assert events == ["done", "failed"]


def test_commit_message_lists_the_job_ids(settings: Config):
    shell_job(settings.root, "20261205-010000-one")
    worker = make_worker(settings, FakeRunner(), repo__commitResults=True)
    report = worker.tick()
    assert "20261205-010000-one" in report.commit or report.commit == "not-a-git-repo"


def test_the_lock_allows_only_one_worker(settings: Config):
    worker = make_worker(settings, FakeRunner())
    lock = worker.lock()
    lock.acquire()
    try:
        with pytest.raises(LockError, match="another worker is running"):
            worker.lock().acquire()
    finally:
        lock.release()
    worker.lock().acquire()
    worker.lock().release()


def test_run_forever_stops_after_max_ticks(settings: Config):
    worker = make_worker(settings, FakeRunner())
    reports = worker.run_forever(max_ticks=1)
    assert len(reports) == 1


def test_status_counts(settings: Config):
    shell_job(settings.root, "job-1")
    worker = make_worker(settings, FakeRunner())
    assert worker.counts()["pending"] == 1
    worker.tick()
    counts = worker.counts()
    assert counts["pending"] == 0
    assert counts["done"] == 1
    assert counts["archive"] == 1


def test_ensure_layout_writes_a_local_gitignore(settings: Config):
    worker = make_worker(settings, FakeRunner())
    worker.ensure_layout()
    ignore = settings.root / ".auto-pickle" / ".gitignore"
    assert ignore.is_file()
    assert "*" in ignore.read_text(encoding="utf-8")


def test_json_payload_is_serialisable(settings: Config):
    shell_job(settings.root, "job-json")
    make_worker(settings, FakeRunner()).tick()
    text = (settings.root / "dispatch" / "done" / "job-json.json").read_text(encoding="utf-8")
    assert json.loads(text)["id"] == "job-json"


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_tick_refuses_to_work_inside_an_unfinished_rebase(tmp_path: Path):
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tmp_path, check=True)
    (tmp_path / ".git" / "rebase-merge").mkdir()
    (tmp_path / "dispatch" / "pending").mkdir(parents=True)
    (tmp_path / "dispatch" / "done").mkdir()
    write_job(tmp_path / "dispatch" / "pending", "job-1", {"kind": "shell_task", "argv": ["make"]})

    runner = FakeRunner()
    worker = Worker(Config({}, root=tmp_path, env={}), run_fn=runner, opener=lambda url: True)
    # Jobs use the fake runner; the git probe must talk to the real repository.
    worker.git = Git(tmp_path)
    report = worker.tick()

    assert report.ran == 0
    assert "rebase" in report.pulled
    assert runner.calls == []
    assert (tmp_path / "dispatch" / "pending" / "job-1.json").exists()


def test_git_calls_hide_the_console_window_by_default(settings: Config):
    # pythonw 예약 작업에서 git.exe 가 매번 터미널 창을 띄우던 문제 (2026-12-21)
    runner = FakeRunner()
    worker = make_worker(settings, runner)
    worker.git.run("status", "--porcelain")
    assert runner.calls[-1][1]["hide_window"] is True


def test_git_window_hiding_follows_the_exec_setting(settings: Config):
    runner = FakeRunner()
    worker = make_worker(settings, runner, exec__hideWindowOnWindows=False)
    worker.git.run("status", "--porcelain")
    assert runner.calls[-1][1]["hide_window"] is False
