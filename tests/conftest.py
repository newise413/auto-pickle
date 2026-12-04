"""Shared fixtures.

Nothing here touches the network, the real browser, or the user's git config:
handlers take their runner and opener by injection precisely so the tests can
prove behaviour without side effects.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from auto_pickle.config import Config
from auto_pickle.platform_utils import CommandResult


@pytest.fixture
def settings(tmp_path: Path) -> Config:
    """A bridge rooted in ``tmp_path`` with the queue layout created."""
    (tmp_path / "dispatch" / "pending").mkdir(parents=True, exist_ok=True)
    (tmp_path / "dispatch" / "done").mkdir(parents=True, exist_ok=True)
    (tmp_path / "dispatch" / "archive").mkdir(parents=True, exist_ok=True)
    return Config({"repo": {"autoPull": False, "commitResults": False}}, root=tmp_path, env={})


class FakeRunner:
    """Records every argv and returns one canned result."""

    def __init__(self, result: CommandResult | None = None) -> None:
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.result = result or CommandResult(exit_code=0, stdout="ok", stderr="")

    def __call__(self, argv: list[str], **kwargs: Any) -> CommandResult:
        self.calls.append((list(argv), dict(kwargs)))
        return self.result

    @property
    def last_argv(self) -> list[str]:
        assert self.calls, "runner was never called"
        return self.calls[-1][0]

    @property
    def last_kwargs(self) -> dict[str, Any]:
        assert self.calls, "runner was never called"
        return self.calls[-1][1]


def write_job(directory: Path, job_id: str, payload: dict[str, Any]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{job_id}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def read_json(path: Path) -> dict[str, Any]:
    parsed = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    return parsed
