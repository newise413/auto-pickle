"""Long-lived Claude sign-in for unattended jobs."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_pickle import auth
from auto_pickle.config import Config
from auto_pickle.handlers import claude_task
from auto_pickle.handlers.base import Context
from auto_pickle.platform_utils import CommandResult

TOKEN = "sk-ant-oat01-" + "a" * 40


def test_save_and_read_token(tmp_path: Path):
    path = auth.save_token(tmp_path, f"  {TOKEN}\n")
    assert path == tmp_path / ".auto-pickle" / "claude-token"
    assert auth.read_token(tmp_path) == TOKEN
    assert auth.source(tmp_path, env={}) == "file"
    assert auth.child_env(tmp_path, env={}) == {auth.ENV_NAME: TOKEN}
    assert auth.forget_token(tmp_path)
    assert auth.source(tmp_path, env={}) == "interactive"


def test_short_token_is_rejected(tmp_path: Path):
    with pytest.raises(ValueError):
        auth.save_token(tmp_path, "oops")


def test_environment_variable_wins(tmp_path: Path):
    auth.save_token(tmp_path, TOKEN)
    env = {auth.ENV_NAME: "from-the-environment-000000"}
    assert auth.child_env(tmp_path, env=env) == {}
    assert auth.source(tmp_path, env=env) == "env"


def test_auth_failure_is_recognised():
    message = "Failed to authenticate: this login reached its time limit. Run `claude auth login`"
    assert auth.looks_like_auth_failure(message, "")
    assert not auth.looks_like_auth_failure("tests failed: 3 errors", None)


class _Runner:
    def __init__(self, result: CommandResult):
        self.result = result
        self.calls: list[dict] = []

    def __call__(self, argv, **kwargs):
        self.calls.append({"argv": list(argv), **kwargs})
        return self.result


def _result(ok: bool, stdout: str = "") -> CommandResult:
    return CommandResult(
        argv=["claude"], exit_code=0 if ok else 1, stdout=stdout, stderr="", duration_ms=1
    )


def _context(root: Path, runner) -> Context:
    return Context(settings=Config({}, root=root, env={}), root=root, run_fn=runner)


def test_claude_task_passes_the_saved_token(tmp_path: Path, monkeypatch):
    monkeypatch.delenv(auth.ENV_NAME, raising=False)
    monkeypatch.setattr(claude_task.platform_utils, "resolve_executable", lambda name: name)
    auth.save_token(tmp_path, TOKEN)
    runner = _Runner(_result(True, "done"))
    outcome = claude_task.handle({"prompt": "hello"}, _context(tmp_path, runner))
    assert outcome.ok
    assert runner.calls[0]["env"] == {auth.ENV_NAME: TOKEN}
    assert outcome.meta["signIn"] == "file"
    assert TOKEN not in str(outcome.meta) + outcome.stdout + outcome.summary


def test_claude_task_explains_an_expired_login(tmp_path: Path, monkeypatch):
    monkeypatch.delenv(auth.ENV_NAME, raising=False)
    monkeypatch.setattr(claude_task.platform_utils, "resolve_executable", lambda name: name)
    runner = _Runner(_result(False, "Failed to authenticate: this login reached its time limit"))
    outcome = claude_task.handle({"prompt": "hello"}, _context(tmp_path, runner))
    assert not outcome.ok
    assert "auto-pickle login" in outcome.summary
    assert "env" not in runner.calls[0]
