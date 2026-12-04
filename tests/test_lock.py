"""The lock file that keeps two workers off one queue."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from auto_pickle.errors import LockError
from auto_pickle.lock import WorkerLock


def test_acquire_and_release(tmp_path: Path):
    lock = WorkerLock(tmp_path / ".auto-pickle" / "worker.lock")
    info = lock.acquire()
    assert info.pid > 0
    assert lock.path.is_file()
    assert lock.holder() is not None
    lock.release()
    assert not lock.path.exists()
    assert lock.holder() is None


def test_a_second_acquire_is_refused(tmp_path: Path):
    path = tmp_path / "worker.lock"
    first = WorkerLock(path)
    first.acquire()
    try:
        with pytest.raises(LockError, match="another worker is running"):
            WorkerLock(path).acquire()
    finally:
        first.release()


def test_a_dead_pid_is_treated_as_stale(tmp_path: Path):
    path = tmp_path / "worker.lock"
    path.write_text(
        json.dumps({"pid": 999999, "startedAt": "2026-01-01T00:00:00+00:00"}), encoding="utf-8"
    )
    lock = WorkerLock(path)
    assert lock.holder() is None
    assert lock.acquire().pid > 0


def test_an_old_lock_is_treated_as_stale(tmp_path: Path):
    path = tmp_path / "worker.lock"
    old = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    path.write_text(json.dumps({"pid": 1, "startedAt": old}), encoding="utf-8")
    lock = WorkerLock(path, stale_seconds=60, pid_alive=lambda pid: True)
    assert lock.holder() is None


def test_garbage_lock_content_is_stale(tmp_path: Path):
    path = tmp_path / "worker.lock"
    path.write_text("not json", encoding="utf-8")
    assert WorkerLock(path).holder() is None


def test_release_leaves_another_process_lock_alone(tmp_path: Path):
    path = tmp_path / "worker.lock"
    path.write_text(
        json.dumps({"pid": 424242, "startedAt": "2026-01-01T00:00:00+00:00"}), encoding="utf-8"
    )
    WorkerLock(path).release()
    assert path.exists()


def test_context_manager_releases(tmp_path: Path):
    path = tmp_path / "worker.lock"
    with WorkerLock(path):
        assert path.exists()
    assert not path.exists()
