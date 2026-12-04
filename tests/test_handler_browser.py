"""``local_browser_task``: the reason this project exists."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from auto_pickle.config import Config
from auto_pickle.errors import HandlerError, JobValidationError
from auto_pickle.handlers import browser_task
from auto_pickle.handlers.base import Context
from auto_pickle.platform_utils import CommandResult
from tests.conftest import FakeRunner


def make_context(root: Path, runner: FakeRunner, **config) -> Context:
    settings = Config(config or {"browser": {"scriptDir": "scripts/browser"}}, root=root, env={})
    return Context(settings=settings, root=root, run_fn=runner, opener=lambda url: True)


def test_opening_a_url_uses_the_local_browser(tmp_path: Path):
    opened: list[str] = []
    context = Context(
        settings=Config({}, root=tmp_path, env={}),
        root=tmp_path,
        run_fn=FakeRunner(),
        opener=lambda url: opened.append(url) or True,
    )
    outcome = browser_task.handle({"url": "https://blog.naver.com/PostList.naver"}, context)
    assert outcome.ok
    assert opened == ["https://blog.naver.com/PostList.naver"]


def test_url_scheme_is_restricted(tmp_path: Path):
    with pytest.raises(JobValidationError, match="http"):
        browser_task.handle({"url": "file:///etc/passwd"}, make_context(tmp_path, FakeRunner()))


def test_an_opener_that_fails_is_reported(tmp_path: Path):
    context = Context(
        settings=Config({}, root=tmp_path, env={}),
        root=tmp_path,
        run_fn=FakeRunner(),
        opener=lambda url: False,
    )
    with pytest.raises(HandlerError, match="default browser"):
        browser_task.handle({"url": "https://example.test"}, context)


def test_script_runs_with_a_persistent_profile(tmp_path: Path):
    scripts = tmp_path / "scripts" / "browser"
    scripts.mkdir(parents=True)
    script = scripts / "naver_check.py"
    script.write_text("print('login ok')\n", encoding="utf-8")

    runner = FakeRunner(CommandResult(stdout="login ok"))
    context = make_context(
        tmp_path, runner, browser={"scriptDir": "scripts/browser", "channel": "chrome"}
    )

    outcome = browser_task.handle(
        {"script": "naver_check.py", "args": ["--wait", "30"], "profile": "naver"}, context
    )

    assert outcome.ok
    argv = runner.last_argv
    assert argv[0] == sys.executable
    assert argv[-2:] == ["--wait", "30"]
    env = runner.last_kwargs["env"]
    assert Path(env["AUTO_PICKLE_PROFILE_DIR"]).name == "naver"
    assert (
        Path(env["AUTO_PICKLE_PROFILE_DIR"]).parent
        == (tmp_path / ".auto-pickle" / "browser-profile").resolve()
    )
    assert env["AUTO_PICKLE_HEADLESS"] == "0"
    assert env["AUTO_PICKLE_CHANNEL"] == "chrome"
    assert Path(runner.last_kwargs["cwd"]) == scripts.resolve()
    assert outcome.meta["profile"] == "naver"


def test_headless_can_be_forced_per_job(tmp_path: Path):
    scripts = tmp_path / "scripts" / "browser"
    scripts.mkdir(parents=True)
    (scripts / "shot.py").write_text("print('ok')\n", encoding="utf-8")
    runner = FakeRunner()
    browser_task.handle({"script": "shot.py", "headless": True}, make_context(tmp_path, runner))
    assert runner.last_kwargs["env"]["AUTO_PICKLE_HEADLESS"] == "1"


def test_missing_script_is_reported(tmp_path: Path):
    with pytest.raises(JobValidationError, match="script not found"):
        browser_task.handle({"script": "ghost.py"}, make_context(tmp_path, FakeRunner()))


def test_neither_url_nor_script_is_rejected(tmp_path: Path):
    with pytest.raises(JobValidationError, match="'script' or 'url'"):
        browser_task.handle({"profile": "x"}, make_context(tmp_path, FakeRunner()))


def test_a_failing_script_keeps_its_stderr(tmp_path: Path):
    scripts = tmp_path / "scripts" / "browser"
    scripts.mkdir(parents=True)
    (scripts / "fail.py").write_text("raise SystemExit(9)\n", encoding="utf-8")
    runner = FakeRunner(CommandResult(exit_code=9, stderr="login wall"))
    outcome = browser_task.handle({"script": "fail.py"}, make_context(tmp_path, runner))
    assert not outcome.ok
    assert outcome.exit_code == 9
    assert "login wall" in outcome.stderr
