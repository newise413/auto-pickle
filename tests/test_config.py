"""Configuration: defaults, file merge, environment overrides, secrets."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_pickle.config import Config, deep_merge, load_dotenv


def test_defaults_are_cross_platform_and_sane(tmp_path: Path):
    config = Config({}, root=tmp_path, env={})
    assert config.path("queue.pendingDir") == (tmp_path / "dispatch" / "pending").resolve()
    assert config.flag("repo.autoPull") is True
    assert config.integer("queue.maxPerTick") == 5
    assert config.string("exec.claudeBin") == "claude"
    assert config.items("notify.on") == ["done", "failed"]


def test_file_overrides_defaults_and_merges_deeply(tmp_path: Path):
    (tmp_path / "config.json").write_text(
        json.dumps({"worker": {"pollSeconds": 15}, "repo": {"branch": "trunk"}}), encoding="utf-8"
    )
    config = Config.load(root=tmp_path, env={})
    assert config.integer("worker.pollSeconds") == 15
    assert config.string("repo.branch") == "trunk"
    # untouched defaults survive the merge
    assert config.integer("worker.jitterSeconds") == 5
    assert config.string("repo.remote") == "origin"


def test_environment_variables_win_over_the_file(tmp_path: Path):
    (tmp_path / "config.json").write_text(
        json.dumps({"worker": {"pollSeconds": 15}}), encoding="utf-8"
    )
    config = Config.load(
        root=tmp_path,
        env={
            "AUTO_PICKLE_POLL_SECONDS": "7",
            "AUTO_PICKLE_WEBHOOK_URL": "https://example.test/hook",
        },
    )
    assert config.integer("worker.pollSeconds") == 7
    assert config.string("notify.webhookUrl") == "https://example.test/hook"


def test_env_reference_is_resolved_from_dotenv(tmp_path: Path):
    (tmp_path / ".env").write_text(
        "# comment\nAUTO_PICKLE_WEBHOOK_URL=https://hooks.slack.com/services/T/B/x\n",
        encoding="utf-8",
    )
    (tmp_path / "config.json").write_text(
        json.dumps({"notify": {"webhookUrl": "env:AUTO_PICKLE_WEBHOOK_URL"}}), encoding="utf-8"
    )
    config = Config.load(root=tmp_path, env={})
    assert config.string("notify.webhookUrl") == "env:AUTO_PICKLE_WEBHOOK_URL"
    assert config.resolve_secret("env:AUTO_PICKLE_WEBHOOK_URL").endswith("/T/B/x")
    assert config.resolve_secret("${AUTO_PICKLE_WEBHOOK_URL}").startswith("https://")
    assert config.resolve_secret("https://plain.example") == "https://plain.example"
    assert config.resolve_secret("env:NOT_SET") == ""


def test_missing_config_uses_defaults(tmp_path: Path):
    config = Config.load(root=tmp_path, env={})
    assert config.source is None
    assert config.string("repo.dir") == "."


def test_invalid_config_file_raises_a_readable_error(tmp_path: Path):
    (tmp_path / "config.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        Config.load(root=tmp_path, env={})


def test_relative_paths_resolve_against_the_root(tmp_path: Path):
    config = Config({"browser": {"profileDir": "state/profile"}}, root=tmp_path, env={})
    assert config.path("browser.profileDir") == (tmp_path / "state" / "profile").resolve()
    assert config.path("browser.missing") is None


def test_items_accepts_a_comma_separated_string(tmp_path: Path):
    config = Config({"exec": {"shellAllowlist": "npm, pnpm ,make"}}, root=tmp_path, env={})
    assert config.items("exec.shellAllowlist") == ["npm", "pnpm", "make"]


def test_flags_and_numbers_are_coerced(tmp_path: Path):
    config = Config(
        {"repo": {"autoPull": "false"}, "worker": {"pollSeconds": "30"}}, root=tmp_path, env={}
    )
    assert config.flag("repo.autoPull") is False
    assert config.number("worker.pollSeconds") == 30.0
    assert config.number("worker.nope", 3) == 3.0


def test_deep_merge_does_not_mutate_inputs():
    base = {"a": {"b": 1, "c": 2}}
    override = {"a": {"c": 3}}
    merged = deep_merge(base, override)
    assert merged == {"a": {"b": 1, "c": 3}}
    assert base == {"a": {"b": 1, "c": 2}}


def test_dotenv_parser_ignores_junk_and_strips_quotes(tmp_path: Path):
    path = tmp_path / ".env"
    path.write_text("A=1\n# c\nexport B=\"two\"\nnotaline\nC='three'\n", encoding="utf-8")
    assert load_dotenv(path) == {"A": "1", "B": "two", "C": "three"}
    assert load_dotenv(tmp_path / "nope.env") == {}
