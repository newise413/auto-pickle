"""CLI end to end: init, submit, list, status, doctor, run --once."""

from __future__ import annotations

import json
from pathlib import Path

from auto_pickle.cli import main


def base(tmp_path: Path) -> list[str]:
    return ["--root", str(tmp_path)]


def test_no_command_prints_help(tmp_path: Path, capsys):
    assert main(base(tmp_path)) == 2
    assert "usage" in capsys.readouterr().out.lower()


def test_init_creates_layout_and_config(tmp_path: Path, capsys):
    assert main([*base(tmp_path), "init"]) == 0
    assert (tmp_path / "config.json").is_file()
    assert (tmp_path / "dispatch" / "pending").is_dir()
    assert (tmp_path / "dispatch" / "done").is_dir()
    assert ".auto-pickle/" in (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert "next steps" in capsys.readouterr().out


def test_init_keeps_an_existing_config(tmp_path: Path, capsys):
    (tmp_path / "config.json").write_text('{"repo": {"branch": "trunk"}}', encoding="utf-8")
    assert main([*base(tmp_path), "init"]) == 0
    assert json.loads((tmp_path / "config.json").read_text(encoding="utf-8")) == {
        "repo": {"branch": "trunk"}
    }
    assert "already exists" in capsys.readouterr().out


def test_submit_writes_a_job_into_pending(tmp_path: Path, capsys):
    code = main(
        [
            *base(tmp_path),
            "submit",
            "--kind",
            "local_browser_task",
            "--title",
            "naver login",
            "--set",
            "url=https://blog.naver.com/MyBlog.naver",
            "--set",
            "timeoutSeconds=120",
            "--id",
            "job-1",
        ]
    )
    assert code == 0
    job = json.loads((tmp_path / "dispatch" / "pending" / "job-1.json").read_text(encoding="utf-8"))
    assert job == {
        "kind": "local_browser_task",
        "title": "naver login",
        "url": "https://blog.naver.com/MyBlog.naver",
        "timeoutSeconds": 120,
    }
    assert "queued" in capsys.readouterr().out


def test_submit_rejects_an_invalid_job(tmp_path: Path, capsys):
    code = main(
        [
            *base(tmp_path),
            "submit",
            "--kind",
            "shell_task",
            "--set",
            "timeoutSeconds=-3",
            "--id",
            "job-x",
        ]
    )
    assert code == 2
    assert "invalid job" in capsys.readouterr().err


def test_submit_from_a_file(tmp_path: Path):
    job_file = tmp_path / "job.json"
    job_file.write_text(json.dumps({"kind": "shell_task", "argv": ["make"]}), encoding="utf-8")
    assert main([*base(tmp_path), "submit", "--file", str(job_file), "--id", "from-file"]) == 0
    assert (tmp_path / "dispatch" / "pending" / "from-file.json").is_file()


def test_list_and_status_on_an_empty_bridge(tmp_path: Path, capsys):
    assert main([*base(tmp_path), "list"]) == 0
    assert "no results" in capsys.readouterr().out
    assert main([*base(tmp_path), "status"]) == 0
    out = capsys.readouterr().out
    assert "0 pending" in out
    assert "not running" in out


def test_doctor_json_is_machine_readable(tmp_path: Path, capsys):
    assert main([*base(tmp_path), "doctor", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    names = {check["name"] for check in report["checks"]}
    assert {"python", "git-binary", "queue-writable"} <= names
    assert report["version"]


def test_config_prints_the_effective_settings(tmp_path: Path, capsys):
    assert main([*base(tmp_path), "config"]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["queue"]["pendingDir"] == "dispatch/pending"
    assert settings["exec"]["claudeBin"] == "claude"


def test_run_once_reports_a_queued_shell_job(tmp_path: Path, capsys):
    (tmp_path / "config.json").write_text(
        json.dumps(
            {
                "exec": {"shellAllowlist": ["python"]},
                "repo": {"autoPull": False, "commitResults": False},
            }
        ),
        encoding="utf-8",
    )
    job = {
        "kind": "shell_task",
        "argv": ["python", "-c", "print('hello from the bridge')"],
        "cwd": str(tmp_path),
    }
    (tmp_path / "dispatch" / "pending").mkdir(parents=True)
    (tmp_path / "dispatch" / "pending" / "job-1.json").write_text(json.dumps(job), encoding="utf-8")

    code = main([*base(tmp_path), "run", "--once"])

    assert code == 0
    out = capsys.readouterr().out
    assert "1 ran" in out
    assert "hello from the bridge" in out
    result = json.loads((tmp_path / "dispatch" / "done" / "job-1.json").read_text(encoding="utf-8"))
    assert result["ok"] is True
