"""The queue: validation, scanning, atomic results, archiving."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from auto_pickle import queue
from auto_pickle.errors import JobValidationError
from tests.conftest import read_json, write_job

KINDS = ("claude_task", "deploy_task", "local_browser_task", "shell_task")


def test_validate_requires_a_kind():
    with pytest.raises(JobValidationError, match="'kind'"):
        queue.validate_job({"prompt": "hi"}, allowed_kinds=KINDS)


def test_validate_rejects_unknown_kind_with_the_supported_list():
    with pytest.raises(JobValidationError, match="unknown kind 'rm_rf'"):
        queue.validate_job({"kind": "rm_rf"}, allowed_kinds=KINDS)


def test_validate_accepts_bytes_and_checks_size():
    payload = json.dumps({"kind": "claude_task", "prompt": "hi"}).encode()
    assert queue.validate_job(payload, allowed_kinds=KINDS)["prompt"] == "hi"
    with pytest.raises(JobValidationError, match="over the"):
        queue.validate_job(payload, allowed_kinds=KINDS, max_bytes=5)
    with pytest.raises(JobValidationError, match="valid UTF-8 JSON"):
        queue.validate_job(b"{broken", allowed_kinds=KINDS)


@pytest.mark.parametrize("timeout", [0, -1, True, "soon", 90000])
def test_validate_rejects_bad_timeouts(timeout):
    with pytest.raises(JobValidationError):
        queue.validate_job({"kind": "shell_task", "timeoutSeconds": timeout}, allowed_kinds=KINDS)


def test_validate_requires_an_object():
    with pytest.raises(JobValidationError, match="JSON object"):
        queue.validate_job(["not", "an", "object"], allowed_kinds=KINDS)


def test_scan_orders_jobs_and_skips_done_and_junk(tmp_path: Path):
    pending = tmp_path / "pending"
    done = tmp_path / "done"
    done.mkdir()
    write_job(pending, "20260101-000001-b", {"kind": "shell_task", "command": "make"})
    write_job(pending, "20260101-000002-a", {"kind": "shell_task", "command": "make"})
    write_job(pending, "20260101-000003-c", {"kind": "shell_task", "command": "make"})
    (pending / "notes.txt").write_text("ignore me", encoding="utf-8")
    (pending / ".hidden.json").write_text("{}", encoding="utf-8")
    (done / "20260101-000003-c.json").write_text("{}", encoding="utf-8")

    scan = queue.scan_pending(pending, done, allowed_kinds=KINDS, max_jobs=10)
    assert [job.job_id for job in scan.jobs] == ["20260101-000001-b", "20260101-000002-a"]
    assert scan.skipped == [
        {"id": "20260101-000003-c", "file": "20260101-000003-c.json", "reason": "already-done"}
    ]
    assert scan.errors == []


def test_scan_reports_unreadable_and_invalid_jobs(tmp_path: Path):
    pending = tmp_path / "pending"
    done = tmp_path / "done"
    (pending).mkdir(parents=True)
    (done).mkdir()
    (pending / "broken.json").write_text("{nope", encoding="utf-8")
    write_job(pending, "bad-kind", {"kind": "nonsense"})
    write_job(pending, "good", {"kind": "shell_task", "argv": ["make"]})

    scan = queue.scan_pending(pending, done, allowed_kinds=KINDS, max_jobs=10)
    assert [job.job_id for job in scan.jobs] == ["good"]
    reasons = {item["id"]: item["reason"] for item in scan.errors}
    assert "unreadable" in reasons["broken"]
    assert "unknown kind" in reasons["bad-kind"]


def test_scan_caps_the_batch(tmp_path: Path):
    pending = tmp_path / "pending"
    done = tmp_path / "done"
    (done).mkdir()
    for index in range(5):
        write_job(pending, f"job-{index}", {"kind": "shell_task", "argv": ["make"]})
    scan = queue.scan_pending(pending, done, allowed_kinds=KINDS, max_jobs=2)
    assert len(scan.jobs) == 2


def test_scan_of_a_missing_directory_is_empty(tmp_path: Path):
    scan = queue.scan_pending(tmp_path / "nope", tmp_path / "done", allowed_kinds=KINDS)
    assert scan.empty


def test_write_result_is_atomic_and_round_trips_unicode(tmp_path: Path):
    payload = {"id": "job-1", "ok": True, "summary": "완료 — ok ✓", "stdoutTail": "줄\n둘"}
    path = queue.write_result(tmp_path / "done", "job-1", payload)
    assert path.name == "job-1.json"
    assert not list((tmp_path / "done").glob("*.tmp"))
    assert read_json(path) == payload
    assert queue.read_result(tmp_path / "done", "job-1") == payload
    assert queue.read_result(tmp_path / "done", "missing") is None


def test_archive_moves_the_request_out_of_pending(tmp_path: Path):
    pending = tmp_path / "pending"
    source = write_job(pending, "job-1", {"kind": "shell_task", "argv": ["make"]})
    archived = queue.archive_job(source, tmp_path / "archive")
    assert not source.exists()
    assert archived == tmp_path / "archive" / "job-1.json"
    assert read_json(archived)["kind"] == "shell_task"


def test_build_job_id_is_sortable_and_readable():
    stamp = datetime(2026, 12, 5, 1, 5, tzinfo=timezone.utc)
    job_id = queue.build_job_id("claude_task", "Naver 로그인 확인!!", now=stamp)
    assert job_id.startswith("20261205-010500-")
    assert job_id.endswith("naver") or "-naver-" in job_id
    assert queue.build_job_id("shell_task", now=stamp) == "20261205-010500-shell-task"


def test_list_results_returns_newest_first(tmp_path: Path, monkeypatch):
    done = tmp_path / "done"
    for job_id in ("a", "b", "c"):
        queue.write_result(done, job_id, {"id": job_id, "ok": True})
    rows = queue.list_results(done, limit=2)
    assert [row["id"] for row in rows] == ["c", "b"]
