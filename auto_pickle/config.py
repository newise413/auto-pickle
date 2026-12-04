"""Configuration: one JSON file, environment overrides, and a ``.env`` for secrets.

Precedence (later wins):

1. the defaults in this module,
2. ``config.json`` (or ``.auto-pickle/config.json``) in the bridge root,
3. a handful of ``AUTO_PICKLE_*`` environment variables,
4. ``.env`` values, read only so ``"env:NAME"`` references can be resolved.

Keeping the schema in one place means a job can never invent a setting, and
``auto-pickle config show`` can print exactly what the worker will use.
"""

from __future__ import annotations

import copy
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

CONFIG_FILENAMES = ("config.json", "auto-pickle.config.json", ".auto-pickle/config.json")

DEFAULT_CONFIG: dict[str, Any] = {
    "repo": {
        "dir": ".",
        "branch": "main",
        "remote": "origin",
        "autoPull": True,
        "commitResults": True,
        "pushResults": True,
        "gitBin": "git",
    },
    "queue": {
        "pendingDir": "dispatch/pending",
        "doneDir": "dispatch/done",
        "archiveDir": "dispatch/archive",
        "archiveProcessed": True,
        "maxPerTick": 5,
        "maxJobBytes": 262144,
    },
    "worker": {
        "pollSeconds": 60,
        "jitterSeconds": 5,
        "lockFile": ".auto-pickle/worker.lock",
        "lockStaleSeconds": 3600,
        "stopOnError": False,
    },
    "exec": {
        "defaultTimeoutSeconds": 600,
        "defaultWorkdir": ".",
        "claudeBin": "claude",
        "claudeArgs": ["-p", "{prompt}", "--permission-mode", "acceptEdits"],
        "hideWindowOnWindows": True,
        "shellAllowlist": ["make", "npm", "pnpm", "yarn", "python", "python3", "pytest", "node"],
    },
    "browser": {
        "scriptDir": "scripts/browser",
        "profileDir": ".auto-pickle/browser-profile",
        "channel": "chrome",
        "headless": False,
    },
    "notify": {
        "enabled": False,
        "webhookUrl": "",
        "on": ["done", "failed"],
        "timeoutSeconds": 10,
    },
    "paths": {
        "allowedRoots": ["."],
        "searchRoots": [],
    },
    "repos": {},
}

ENV_OVERRIDES: dict[str, str] = {
    "AUTO_PICKLE_REPO_DIR": "repo.dir",
    "AUTO_PICKLE_BRANCH": "repo.branch",
    "AUTO_PICKLE_CONFIG": "",  # handled by the loader, not a setting
    "AUTO_PICKLE_POLL_SECONDS": "worker.pollSeconds",
    "AUTO_PICKLE_WEBHOOK_URL": "notify.webhookUrl",
    "AUTO_PICKLE_CLAUDE_BIN": "exec.claudeBin",
}


def deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    """Recursively merge ``override`` into a copy of ``base``."""
    merged: dict[str, Any] = copy.deepcopy(dict(base))
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def load_dotenv(path: Path) -> dict[str, str]:
    """Read a simple ``KEY=VALUE`` file. Missing files are not an error."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export ") :].strip()
        if key:
            values[key] = value.strip().strip('"').strip("'")
    return values


def coerce_scalar(value: str) -> Any:
    """Turn an environment string into a bool/number when it clearly is one."""
    lowered = value.strip().lower()
    if lowered in {"true", "yes", "on"}:
        return True
    if lowered in {"false", "no", "off"}:
        return False
    try:
        return int(value)
    except (TypeError, ValueError):
        pass
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


class Config:
    """Resolved bridge settings with dot-path access."""

    def __init__(
        self,
        data: Mapping[str, Any],
        *,
        root: Path | str = ".",
        env: Mapping[str, str] | None = None,
        source: Path | None = None,
    ) -> None:
        self._data = deep_merge(DEFAULT_CONFIG, data)
        self.root = Path(root).expanduser().resolve()
        self.env = dict(os.environ if env is None else env)
        self.source = source

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(
        cls,
        path: Path | str | None = None,
        *,
        root: Path | str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> Config:
        """Load configuration from disk, falling back to the defaults."""
        env_map = dict(os.environ if env is None else env)
        root_path = Path(root).expanduser() if root else Path.cwd()
        env_root = env_map.get("AUTO_PICKLE_REPO_DIR")
        if env_root:
            root_path = Path(env_root).expanduser()

        candidate = path or env_map.get("AUTO_PICKLE_CONFIG")
        data: dict[str, Any] = {}
        source: Path | None = None
        if candidate:
            source = Path(candidate).expanduser()
            if not source.is_absolute():
                source = (root_path / source).resolve()
            data = _read_json(source)
        else:
            for name in CONFIG_FILENAMES:
                possible = (root_path / name).expanduser()
                if possible.is_file():
                    data = _read_json(possible)
                    source = possible
                    break

        dotenv = load_dotenv(root_path / ".env")
        merged_env = {**dotenv, **env_map}
        # Only real process environment variables override the file. Values from
        # .env exist to resolve "env:NAME" references, not to silently win here.
        data = deep_merge(data, _env_settings(env_map))
        return cls(data, root=root_path, env=merged_env, source=source)

    # ------------------------------------------------------------------- access
    def get(self, dotted: str, default: Any = None) -> Any:
        """Read ``"repo.autoPull"`` style paths."""
        node: Any = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def string(self, dotted: str, default: str = "") -> str:
        value = self.get(dotted, default)
        return "" if value is None else str(value)

    def number(self, dotted: str, default: float = 0) -> float:
        value = self.get(dotted, default)
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)

    def integer(self, dotted: str, default: int = 0) -> int:
        return int(self.number(dotted, default))

    def flag(self, dotted: str, default: bool = False) -> bool:
        value = self.get(dotted, default)
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)

    def items(self, dotted: str, default: list[str] | None = None) -> list[str]:
        value = self.get(dotted, default or [])
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        if isinstance(value, (list, tuple)):
            return [str(part) for part in value]
        return []

    def path(self, dotted: str, default: str | None = None) -> Path | None:
        """Resolve a configured path relative to the bridge root."""
        raw = self.get(dotted, default)
        if raw is None or raw == "":
            return None
        candidate = Path(str(raw)).expanduser()
        if not candidate.is_absolute():
            candidate = self.root / candidate
        return candidate

    def resolve_secret(self, value: str, default: str = "") -> str:
        """Resolve ``"env:NAME"`` or ``"${NAME}"`` references, else return as-is."""
        text = (value or default or "").strip()
        if text.startswith("env:"):
            return self.env.get(text[4:].strip(), "")
        if text.startswith("${") and text.endswith("}"):
            return self.env.get(text[2:-1].strip(), "")
        return text

    def as_dict(self) -> dict[str, Any]:
        """A copy of the effective settings (secrets stay as references)."""
        return copy.deepcopy(self._data)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return parsed


def _env_settings(env: Mapping[str, str]) -> dict[str, Any]:
    """Map the documented environment variables onto config paths."""
    patch: dict[str, Any] = {}
    for env_name, dotted in ENV_OVERRIDES.items():
        if not dotted or env_name not in env:
            continue
        parts = dotted.split(".")
        node = patch
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = coerce_scalar(env[env_name])
    return patch
