# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **`auto-pickle login`** — unattended `claude_task` jobs failed with `Failed to authenticate` once the
  interactive `claude auth login` expired. The new command runs `claude setup-token`, takes the
  long-lived token through a hidden prompt and stores it in `.auto-pickle/claude-token`;
  `claude_task` passes it to `claude` as `CLAUDE_CODE_OAUTH_TOKEN`. `doctor` gains a `claude-login`
  check, and a job that fails on sign-in now says so in its summary instead of `claude exited 1`.

### Fixed

- **Git calls no longer flash a terminal window on Windows** — `Git.run` did not pass
  `hide_window`, so `exec.hideWindowOnWindows` covered job commands but not the worker's own
  git calls. Under a windowless scheduled task (`pythonw`) with Windows Terminal as the default
  terminal, every tick opened a terminal window per git call (about 11 every 5 minutes). The
  worker and `deploy_task` now pass the setting to `Git`.

## [0.1.0] - 2026-12-05

The first release: a file-based queue, four job kinds, and installers for all three desktop
operating systems.

### Added

- **Queue protocol** — `dispatch/pending` → `dispatch/done` → `dispatch/archive`, with atomic
  result writes (`os.replace`) and idempotent scanning.
- **Worker** — pull, scan, execute, write, archive, commit/push and optional webhook, with a
  pid lock and a per-job timeout ceiling.
- **Job kinds**
  - `claude_task` — runs the local `claude` CLI with a configurable argv template
  - `local_browser_task` — a Playwright script with a persistent profile, or a URL in the
    default browser (`playwright_script` and `browser_task` are aliases)
  - `deploy_task` — fast-forward pull, then a deploy script with the right interpreter
  - `shell_task` — allowlisted binaries only, argv first, no shell
- **Cross-platform core** — `pathlib` paths, `PATHEXT`-aware executable resolution,
  `sys.executable` for scripts, UTF-8 forced on every subprocess, `CREATE_NO_WINDOW` on Windows.
- **Safety rails** — kind whitelist, job size and timeout caps, `paths.allowedRoots`, shell
  metacharacter rejection, token redaction in results and logs, no force push.
- **CLI** — `init`, `doctor`, `run` (`--once`, `--max-ticks`), `submit`, `list`, `status`, `config`.
- **Installers** — `scripts/install.sh` (macOS/Linux) and `scripts/install.ps1` (Windows), both
  with `--dry-run`; launchd, systemd and Task Scheduler registration scripts and templates.
- **Notifications** — Slack, Discord and generic JSON webhooks, with `env:` secret indirection.
- **Docs** — Korean README, English README, architecture notes, troubleshooting guide including
  the "remote browser is blocked" problem this project was written for.
- **CI** — Ubuntu, macOS and Windows × Python 3.11/3.12, ruff lint and format, an end-to-end
  smoke test, and an installer dry-run on each OS.

### Known limitations

- One worker per repository root; two machines on the same queue are not coordinated.
- Jobs run sequentially within a tick.
- No retry policy: a failed job stays failed until you queue it again.

[unreleased]: https://github.com/newise413/auto-pickle/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/newise413/auto-pickle/releases/tag/v0.1.0
