"""``deploy_task``: pull first, abort on divergence, run the right interpreter."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from auto_pickle.config import Config
from auto_pickle.errors import JobValidationError
from auto_pickle.handlers import deploy_task
from auto_pickle.handlers.base import Context
from auto_pickle.platform_utils import CommandResult


class SeqRunner:
    """Returns one canned result per call, answering git's probes for free."""

    def __init__(self, *results: CommandResult) -> None:
        self.results = list(results)
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        if "rev-parse" in argv and "--git-path" in argv:
            return CommandResult(stdout=".git/nonexistent")
        return self.results.pop(0) if self.results else CommandResult(exit_code=0)


def make_context(root: Path, runner, **config) -> Context:
    settings = Config(config, root=root, env={})
    return Context(settings=settings, root=root, run_fn=runner, opener=lambda url: True)


def test_pulls_then_runs_the_python_script(tmp_path: Path):
    repo = tmp_path / "site"
    (repo / ".git").mkdir(parents=True)
    script = repo / "scripts" / "deploy.py"
    script.parent.mkdir()
    script.write_text("print('deployed')\n", encoding="utf-8")

    runner = SeqRunner(CommandResult(exit_code=0), CommandResult(stdout="deployed"))
    outcome = deploy_task.handle(
        {"repo": "site", "script": "scripts/deploy.py"}, make_context(tmp_path, runner)
    )

    assert outcome.ok
    pull_call = next(call for call in runner.calls if "pull" in call)
    assert Path(pull_call[0]).name in {"git", "git.exe"}
    assert pull_call[1:] == ["pull", "--ff-only", "origin", "main"]
    assert runner.calls[-1] == [sys.executable, str(script.resolve())]
    assert outcome.meta["pull"] == "pulled"
    assert "deployed" in outcome.stdout


def test_a_diverged_checkout_aborts_before_deploying(tmp_path: Path):
    repo = tmp_path / "site"
    (repo / ".git").mkdir(parents=True)
    (repo / "deploy.py").write_text("print('x')\n", encoding="utf-8")

    runner = SeqRunner(CommandResult(exit_code=1, stderr="fatal: Not possible to fast-forward"))
    outcome = deploy_task.handle(
        {"repo": "site", "script": "deploy.py"}, make_context(tmp_path, runner)
    )

    assert not outcome.ok
    assert "aborted" in outcome.summary
    assert [call for call in runner.calls if "pull" in call]
    assert not any("deploy.py" in arg for call in runner.calls for arg in call)


def test_pull_can_be_skipped(tmp_path: Path):
    repo = tmp_path / "site"
    (repo / ".git").mkdir(parents=True)
    (repo / "deploy.py").write_text("print('x')\n", encoding="utf-8")
    runner = SeqRunner(CommandResult())
    outcome = deploy_task.handle(
        {"repo": "site", "script": "deploy.py", "pull": False}, make_context(tmp_path, runner)
    )
    assert outcome.ok
    assert runner.calls[0][0] == sys.executable


def test_missing_script_is_rejected(tmp_path: Path):
    repo = tmp_path / "site"
    repo.mkdir()
    with pytest.raises(JobValidationError, match="deploy script not found"):
        deploy_task.handle(
            {"repo": "site", "script": "nope.sh"}, make_context(tmp_path, runner=SeqRunner())
        )


def test_command_string_is_accepted_without_a_shell(tmp_path: Path):
    repo = tmp_path / "site"
    repo.mkdir()
    runner = SeqRunner()
    outcome = deploy_task.handle(
        {"repo": "site", "command": "npx vercel --prod"}, make_context(tmp_path, runner)
    )
    assert outcome.ok
    assert runner.calls[0] == ["npx", "vercel", "--prod"]


def test_no_command_is_rejected(tmp_path: Path):
    repo = tmp_path / "site"
    repo.mkdir()
    with pytest.raises(JobValidationError, match="'script', 'argv' or 'command'"):
        deploy_task.handle({"repo": "site"}, make_context(tmp_path, SeqRunner()))
