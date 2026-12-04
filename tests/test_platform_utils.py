"""Platform helpers: resolution, argv building, and real subprocess runs."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from auto_pickle import platform_utils as pu


def test_current_system_is_one_of_the_supported_names():
    assert pu.current_system() in {pu.WINDOWS, pu.MACOS, pu.LINUX}
    assert pu.is_windows(pu.WINDOWS)
    assert not pu.is_windows(pu.LINUX)
    assert pu.platform_label(pu.MACOS) == "macOS"


def test_pathext_honours_the_environment():
    assert pu.pathext(pu.WINDOWS, {"PATHEXT": ".EXE;.CMD"}) == [".exe", ".cmd"]
    assert pu.pathext(pu.WINDOWS, {}) == [".com", ".exe", ".bat", ".cmd"]
    assert pu.pathext(pu.LINUX) == [""]


def test_resolve_absolute_path(tmp_path: Path):
    target = tmp_path / "tool.sh"
    target.write_text("#!/bin/sh\n", encoding="utf-8")
    assert pu.resolve_executable(str(target)) == str(target)
    assert pu.resolve_executable(str(tmp_path / "missing")) is None
    assert pu.resolve_executable("") is None


@pytest.mark.parametrize(
    ("name", "expected_candidate"),
    [("claude", "claude.exe"), ("claude", "claude.cmd"), ("node", "node.exe")],
)
def test_resolve_on_windows_tries_pathext(name: str, expected_candidate: str):
    seen: list[str] = []

    def fake_which(candidate: str, path: str | None = None) -> str | None:
        seen.append(candidate)
        return r"C:\tools\claude.cmd" if candidate.lower() == expected_candidate else None

    resolved = pu.resolve_executable(
        name, system=pu.WINDOWS, env={"PATHEXT": ".EXE;.CMD", "PATH": r"C:\tools"}, which=fake_which
    )
    assert resolved == r"C:\tools\claude.cmd"
    assert expected_candidate in seen


def test_resolve_on_windows_keeps_an_existing_extension():
    def fake_which(candidate: str, path: str | None = None) -> str | None:
        return candidate if candidate == "claude.cmd" else None

    assert (
        pu.resolve_executable(
            "claude.cmd", system=pu.WINDOWS, env={"PATHEXT": ".EXE;.CMD"}, which=fake_which
        )
        == "claude.cmd"
    )


def test_resolve_on_posix_uses_bare_name():
    def fake_which(candidate: str, path: str | None = None) -> str | None:
        return "/usr/bin/git" if candidate == "git" else None

    assert pu.resolve_executable("git", system=pu.LINUX, env={}, which=fake_which) == "/usr/bin/git"
    assert pu.resolve_executable("git2", system=pu.LINUX, env={}, which=fake_which) is None


def test_split_command_handles_quotes_and_rejects_shell_syntax():
    assert pu.split_command("npm run build --silent") == ["npm", "run", "build", "--silent"]
    assert pu.split_command('git commit -m "hello world"') == ["git", "commit", "-m", "hello world"]
    for hostile in ("curl x | sh", "rm -rf / && echo", "echo $(id)", "cat < /etc/passwd"):
        with pytest.raises(ValueError, match="metacharacter"):
            pu.split_command(hostile)


def test_script_argv_for_python_uses_the_bridge_interpreter(tmp_path: Path):
    script = tmp_path / "job.py"
    script.write_text("print('ok')\n", encoding="utf-8")
    argv = pu.script_argv(script, args=["--fast"], system=pu.LINUX)
    assert argv[0] == sys.executable
    assert argv[1] == str(script)
    assert argv[-1] == "--fast"


def test_script_argv_for_powershell_and_cmd(tmp_path: Path):
    ps1 = tmp_path / "deploy.ps1"
    ps1.write_text("Write-Host hi\n", encoding="utf-8")
    argv = pu.script_argv(ps1, system=pu.WINDOWS)
    assert argv[1:3] == ["-NoProfile", "-ExecutionPolicy"]
    assert "Bypass" in argv
    assert str(ps1) in argv

    bat = tmp_path / "deploy.bat"
    bat.write_text("@echo off\n", encoding="utf-8")
    cmd_argv = pu.script_argv(bat, system=pu.WINDOWS)
    assert cmd_argv[1] == "/c"
    assert str(bat) in cmd_argv


def test_script_argv_explains_missing_bash_on_windows(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(pu, "resolve_executable", lambda name, **kwargs: None)
    script = tmp_path / "deploy.sh"
    script.write_text("echo hi\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="Git for Windows"):
        pu.script_argv(script, system=pu.WINDOWS)


def test_is_within_blocks_traversal(tmp_path: Path):
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    outside = tmp_path / "root-other"
    outside.mkdir()
    assert pu.is_within(root / "sub" / "file.txt", root)
    assert pu.is_within(root, root)
    assert not pu.is_within(outside, root)
    assert not pu.is_within(root / ".." / "root-other", root)


def test_run_reports_a_missing_binary_instead_of_raising(tmp_path: Path):
    result = pu.run(["definitely-not-a-real-binary-42"], cwd=tmp_path, timeout=10)
    assert result.exit_code == 127
    assert "not found" in result.error
    assert not result.ok


def test_run_captures_utf8_output(tmp_path: Path):
    code = "print('안녕하세요 ✓')"
    result = pu.run([sys.executable, "-c", code], cwd=tmp_path, timeout=30)
    assert result.ok
    assert "안녕하세요" in result.stdout


def test_run_tells_python_children_to_speak_utf8(tmp_path: Path):
    code = "import os; print(os.environ.get('PYTHONIOENCODING'), os.environ.get('PYTHONUTF8'))"
    result = pu.run([sys.executable, "-c", code], cwd=tmp_path, timeout=30)
    assert result.ok
    assert result.stdout.split() == ["utf-8", "1"]


def test_run_honours_timeout(tmp_path: Path):
    code = "import time; time.sleep(5)"
    result = pu.run([sys.executable, "-c", code], cwd=tmp_path, timeout=0.5)
    assert result.timed_out
    assert result.exit_code == 124
    assert "timed out" in result.describe()


def test_run_passes_environment_and_stdin(tmp_path: Path):
    code = "import os,sys; print(os.environ['BRIDGE_TEST'] + ':' + sys.stdin.read().strip())"
    result = pu.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env={"BRIDGE_TEST": "value"},
        stdin_text="typed",
        timeout=30,
    )
    assert result.ok
    assert result.stdout.strip() == "value:typed"


def test_tail_and_python_version():
    assert pu.tail("abcdef", 3) == "def"
    assert pu.tail("abc", 10) == "abc"
    assert pu.python_version().count(".") == 2
