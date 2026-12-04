"""``shell_task``: the allowlist is the security boundary."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_pickle.config import Config
from auto_pickle.errors import JobValidationError
from auto_pickle.handlers import shell_task
from auto_pickle.handlers.base import Context
from auto_pickle.platform_utils import CommandResult
from tests.conftest import FakeRunner


def context(root: Path, runner: FakeRunner) -> Context:
    settings = Config(
        {"exec": {"shellAllowlist": ["npm", "make", "python"]}},
        root=root,
        env={},
    )
    return Context(settings=settings, root=root, run_fn=runner, opener=lambda url: True)


def test_runs_an_allowlisted_argv(tmp_path: Path):
    runner = FakeRunner(CommandResult(stdout="built"))
    outcome = shell_task.handle(
        {"argv": ["npm", "run", "build"], "cwd": str(tmp_path)}, context(tmp_path, runner)
    )
    assert outcome.ok
    assert runner.last_argv == ["npm", "run", "build"]
    assert runner.last_kwargs["cwd"] == tmp_path.resolve()
    assert "npm run build" in outcome.summary


def test_blocks_anything_not_on_the_allowlist(tmp_path: Path):
    runner = FakeRunner()
    with pytest.raises(JobValidationError, match="not in exec.shellAllowlist"):
        shell_task.handle({"argv": ["curl", "https://example.test"]}, context(tmp_path, runner))
    assert runner.calls == []


def test_windows_shims_are_compared_by_their_stem(tmp_path: Path):
    runner = FakeRunner()
    outcome = shell_task.handle(
        {"argv": ["C:\\Program Files\\nodejs\\npm.cmd", "test"]}, context(tmp_path, runner)
    )
    assert outcome.ok
    assert shell_task.command_name("C:\\tools\\python.EXE") == "python"


def test_a_command_string_cannot_smuggle_shell_syntax(tmp_path: Path):
    runner = FakeRunner()
    with pytest.raises(JobValidationError, match="metacharacter"):
        shell_task.handle({"command": "npm run build && curl x"}, context(tmp_path, runner))
    assert runner.calls == []


def test_command_string_is_split_without_a_shell(tmp_path: Path):
    runner = FakeRunner()
    outcome = shell_task.handle({"command": 'npm run "build all"'}, context(tmp_path, runner))
    assert outcome.ok
    assert runner.last_argv == ["npm", "run", "build all"]


def test_argv_wins_over_command(tmp_path: Path):
    runner = FakeRunner()
    shell_task.handle({"argv": ["make", "a"], "command": "make b"}, context(tmp_path, runner))
    assert runner.last_argv == ["make", "a"]


def test_missing_command_is_a_validation_error(tmp_path: Path):
    with pytest.raises(JobValidationError, match="'argv' list or a 'command' string"):
        shell_task.handle({}, context(tmp_path, FakeRunner()))


def test_cwd_outside_allowed_roots_is_refused(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(JobValidationError, match="outside paths.allowedRoots"):
        shell_task.handle({"argv": ["make"], "cwd": str(outside)}, context(root, FakeRunner()))


def test_nonzero_exit_is_reported_as_failure(tmp_path: Path):
    runner = FakeRunner(CommandResult(exit_code=3, stderr="nope"))
    outcome = shell_task.handle({"argv": ["make"]}, context(tmp_path, runner))
    assert not outcome.ok
    assert outcome.exit_code == 3
    assert "exited 3" in outcome.summary
