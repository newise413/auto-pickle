"""Webhook payloads and token redaction."""

from __future__ import annotations

import urllib.error

import pytest

from auto_pickle.config import Config
from auto_pickle.notify import Notifier, build_payload, post_json
from auto_pickle.redact import MASK, redact


class FakeResponse:
    def __init__(self, status: int = 204) -> None:
        self.status = status

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None


def test_payload_shape_follows_the_service():
    assert build_payload("https://hooks.slack.com/services/x", "hi") == {"text": "hi"}
    assert build_payload("https://discord.com/api/webhooks/1/2", "hi") == {"content": "hi"}
    generic = build_payload("https://ntfy.sh/topic", "hi")
    assert generic["text"] == "hi" and generic["content"] == "hi"


def test_post_json_reports_success_and_http_errors():
    captured: dict[str, object] = {}

    def opener(request, timeout=None):
        captured["url"] = request.full_url
        captured["body"] = request.data
        captured["timeout"] = timeout
        return FakeResponse(204)

    assert post_json("https://example.test/hook", {"text": "hi"}, opener=opener).ok
    assert captured["url"] == "https://example.test/hook"
    assert b'"hi"' in captured["body"]

    def failing(request, timeout=None):
        raise urllib.error.HTTPError("https://example.test", 500, "boom", {}, None)

    result = post_json("https://example.test/hook", {"text": "hi"}, opener=failing)
    assert not result.ok
    assert "500" in result.detail


def test_notifier_is_disabled_by_default(tmp_path):
    notifier = Notifier(Config({}, root=tmp_path, env={}))
    assert notifier.enabled is False
    assert notifier.send({"ok": True, "id": "x"}).detail == "disabled"


def test_notifier_posts_when_enabled(tmp_path):
    sent: list[str] = []

    def opener(request, timeout=None):
        sent.append(request.data.decode("utf-8"))
        return FakeResponse(200)

    config = Config(
        {"notify": {"enabled": True, "webhookUrl": "https://hooks.slack.com/services/T/B/x"}},
        root=tmp_path,
        env={},
    )
    notifier = Notifier(config, opener=opener)
    result = notifier.send({"ok": True, "id": "job-1", "summary": "완료"}, event="done")
    assert result.ok
    assert "완료" in sent[0]


def test_notifier_respects_the_event_filter(tmp_path):
    config = Config(
        {"notify": {"enabled": True, "webhookUrl": "https://example.test", "on": ["failed"]}},
        root=tmp_path,
        env={},
    )
    notifier = Notifier(config)
    assert "not subscribed" in notifier.send({"ok": True}, event="done").detail


def test_webhook_url_can_come_from_the_environment(tmp_path):
    config = Config(
        {"notify": {"enabled": True, "webhookUrl": "env:AUTO_PICKLE_WEBHOOK_URL"}},
        root=tmp_path,
        env={"AUTO_PICKLE_WEBHOOK_URL": "https://example.test/hook"},
    )
    notifier = Notifier(config)
    assert notifier.enabled
    assert "REDACTED" not in notifier.url


def test_format_marks_success_and_failure(tmp_path):
    notifier = Notifier(Config({}, root=tmp_path, env={}))
    assert "완료" in notifier.format({"ok": True, "id": "a"})
    assert "실패" in notifier.format({"ok": False, "id": "a", "summary": "boom"})


@pytest.mark.parametrize(
    "secret",
    [
        "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "sk-ant-api03-abcdefghijklmnopqrstuvwxyz",
        "xoxb-1234567890-abcdefghij",
        "AKIAIOSFODNN7EXAMPLE",
        "sk_live_abcdefghijklmnop",
    ],
)
def test_token_shapes_are_masked(secret):
    out = redact(f"using {secret} now")
    assert secret not in out
    assert MASK in out


def test_key_value_pairs_and_flags_are_masked():
    assert "hunter2hunter2" not in redact("password=hunter2hunter2")
    assert "abcd1234abcd" not in redact("--token abcd1234abcd")
    assert "Bearer abcdefghijklmnopqrstuvwxyz" not in redact(
        "Authorization: Bearer abcdefghijklmnopqrstuvwxyz"
    )


def test_extra_secrets_are_masked_and_empty_input_is_safe():
    assert redact("hook https://hooks.slack.com/T/B/xyz", ["https://hooks.slack.com/T/B/xyz"]) == (
        "hook " + MASK
    )
    assert redact("") == ""
    assert redact(None) == ""
