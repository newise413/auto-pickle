"""``claude_task``: argv construction and the "binary missing" message."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_pickle import platform_utils
from auto_pickle.config import Config
from auto_pickle.errors import HandlerError, JobValidationError
from auto_pickle.handlers import claude_task
from auto_pickle.handlers.base import Context
from auto_pickle.platform_utils import CommandResult
from tests.conftest import FakeRunner


def make_context(root: Path, runner: FakeRunner, **config) -> Context:
    settings = Config(config, root=root, env={})
    return Context(settings=settings, root=root, run_fn=runner, opener=lambda url: True)


def test_build_argv_substitutes_the_prompt():
    settings = Config({}, root=".", env={})
    argv, binary = claude_task.build_argv(settings, "fix the tests", ["--verbose"])
    assert argv == ["-p", "fix the tests", "--permission-mode", "acceptEdits", "--verbose"]
    assert binary == "claude"


def test_build_argv_appends_the_prompt_when_the_template_has_no_placeholder():
    settings = Config(
        {"exec": {"claudeArgs": ["--dangerously-skip-permissions"]}}, root=".", env={}
    )
    argv, _ = claude_task.build_argv(settings, "hello", [])
    assert argv == ["--dangerously-skip-permissions", "hello"]


def test_missing_prompt_is_rejected(tmp_path: Path):
    with pytest.raises(JobValidationError, match="non-empty 'prompt'"):
        claude_task.handle({"prompt": "   "}, make_context(tmp_path, FakeRunner()))


def test_missing_claude_binary_explains_how_to_install_it(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(platform_utils, "resolve_executable", lambda name, **kwargs: None)
    with pytest.raises(HandlerError, match="npm i -g @anthropic-ai/claude-code"):
        claude_task.handle({"prompt": "hi"}, make_context(tmp_path, FakeRunner()))


def test_runs_in_the_configured_repository(tmp_path: Path, monkeypatch):
    repo = tmp_path / "my-site"
    repo.mkdir()
    monkeypatch.setattr(platform_utils, "resolve_executable", lambda name, **kwargs: "/opt/claude")
    runner = FakeRunner(CommandResult(stdout="done"))
    context = Context(
        settings=Config({"repos": {"my-site": str(repo)}}, root=tmp_path, env={}),
        root=tmp_path,
        run_fn=runner,
        opener=lambda url: True,
    )

    outcome = claude_task.handle({"prompt": "add a test", "repo": "my-site"}, context)

    assert outcome.ok
    assert runner.last_argv[:3] == ["/opt/claude", "-p", "add a test"]
    assert runner.last_kwargs["cwd"] == repo.resolve()
    assert outcome.meta["repo"] == str(repo.resolve())


def test_unknown_repository_is_a_validation_error(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(platform_utils, "resolve_executable", lambda name, **kwargs: "/opt/claude")
    with pytest.raises(JobValidationError, match="not found"):
        claude_task.handle({"prompt": "hi", "repo": "ghost"}, make_context(tmp_path, FakeRunner()))


def test_failure_is_reported_with_the_exit_code(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(platform_utils, "resolve_executable", lambda name, **kwargs: "/opt/claude")
    runner = FakeRunner(CommandResult(exit_code=1, stderr="no such file"))
    outcome = claude_task.handle({"prompt": "x"}, make_context(tmp_path, runner))
    assert not outcome.ok
    assert "exited 1" in outcome.summary
    assert outcome.stderr == "no such file"
