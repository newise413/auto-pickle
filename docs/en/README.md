<p align="center">
  <img src="../../assets/hero.jpg" alt="auto-pickle — a bridge from your repository to your own machine" width="100%" />
</p>

<h1 align="center">auto-pickle</h1>

<p align="center"><strong>Queue work in GitHub. Your own computer runs it.</strong><br />
A cross-platform bridge for jobs that need your IP, your browser profile, or your local CLI.</p>

<p align="center">
  <a href="../../README.md">한국어</a> ·
  <a href="README.md">English</a> ·
  <a href="../ARCHITECTURE.md">Architecture</a> ·
  <a href="../TROUBLESHOOTING.md">Troubleshooting</a>
</p>

<p align="center">
  <a href="https://github.com/newise413/auto-pickle/actions/workflows/ci.yml"><img src="https://github.com/newise413/auto-pickle/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="../../LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license" /></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Windows%20%7C%20Linux-4EAA25" alt="macOS, Windows, Linux" />
</p>

---

## What it is

A browser in a datacenter gets blocked by sites that check **where** you are and **what** you
are using: a cloud IP, an empty cookie jar, a headless fingerprint, a UTC clock.

`auto-pickle` does the opposite. Commands travel through git; execution happens on your machine.

```
phone / web / another agent ──(commit job.json)──▶ GitHub repo ──(pull)──▶ worker on your PC
                                                                              │
                                                ┌─────────────────────────────┤
                                                │  claude CLI · your Chrome profile · deploy scripts · allowlisted commands
                                                └─────────────────────────────┤
                                                                              ▼
                   result ◀──(commit + push done.json)── worker ──(optional) webhook
```

- **Zero runtime dependencies.** Standard library only; Playwright is optional.
- **No shell.** Every command runs as an argv list with `shell=False`.
- **Same code on macOS, Windows and Linux.** `pathlib`, `shutil.which`, `sys.executable`, UTF-8.
- **The queue is the audit log.** Every request and result stays in git history.

> ⚠️ **Read this first.** A queued job runs **on your machine, with your permissions**.
> Keep the queue repository **private** and review what goes into `dispatch/pending`.
> See the [security checklist](../../README.md#security).

---

## Quick start

Requires Python 3.10+, git, and optionally the Claude Code CLI and Playwright.

**macOS / Linux**

```bash
git clone https://github.com/newise413/auto-pickle.git
cd auto-pickle
./scripts/install.sh --browser
source .venv/bin/activate
auto-pickle doctor
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/newise413/auto-pickle.git
cd auto-pickle
.\scripts\install.ps1 -Browser
.\.venv\Scripts\auto-pickle.exe doctor
```

Then create your own **private** queue repository and start the worker:

```bash
gh repo create my-bridge --private --clone
cd my-bridge
auto-pickle init
git add . && git commit -m "init queue" && git push -u origin main

auto-pickle run           # or: run --once
```

Queue a job from anywhere — the GitHub web UI, your phone, or the CLI:

```bash
auto-pickle submit --kind claude_task --title "nightly docs" \
  --set 'repo="my-site"' --set 'prompt="Update CHANGELOG.md and commit"' --push
```

The worker picks it up within `worker.pollSeconds`, writes `dispatch/done/<id>.json`,
commits and pushes. Read it with `auto-pickle list` or `auto-pickle status`.

---

## Job kinds

| kind | What it runs | Typical use |
|---|---|---|
| `claude_task` | the local `claude` CLI with `-p <prompt>` | code and docs work in a repo you already have |
| `local_browser_task` | a Playwright script with your persistent profile, or a URL in your default browser | Naver login checks, intranet tools, screenshots |
| `deploy_task` | `git pull --ff-only`, then a deploy script | static sites, Vercel, internal deploys |
| `shell_task` | an **allowlisted** command as argv | build, test, lint |
| `playwright_script`, `browser_task` | aliases of `local_browser_task` | |

```json
{
  "kind": "local_browser_task",
  "title": "check the Naver session",
  "script": "naver_login_check.py",
  "profile": "naver",
  "headless": false
}
```

Browser scripts receive `AUTO_PICKLE_PROFILE_DIR`, `AUTO_PICKLE_HEADLESS`,
`AUTO_PICKLE_CHANNEL` and `AUTO_PICKLE_JOB_ID`.

---

## Why a local bridge?

| Signal a site checks | Cloud browser | Your machine |
|---|---|---|
| IP | datacenter range, often foreign | your home or office connection |
| Cookies / session | a brand new profile every run | log in once by hand, reuse forever |
| Browser fingerprint | headless, no GPU, thin fonts | real Chrome/Edge, real GPU and fonts |
| Locale / timezone | UTC, `en-US` | whatever your system is |

One manual login in a persistent profile is usually the whole fix. See
[examples/browser/naver_login_check.py](../../examples/browser/naver_login_check.py) and
[Troubleshooting → Naver](../TROUBLESHOOTING.md#naver).

Respect each site's terms of service, use your own account, and keep volumes human.

---

## How a tick works

1. `git pull --ff-only` — a failure does not stop already-fetched jobs.
2. Scan `dispatch/pending/*.json` in filename order; skip anything with a result.
3. Execute with an injected runner: no shell, paths confined to `paths.allowedRoots`.
4. Write `dispatch/done/<id>.json` atomically.
5. Move the request to `dispatch/archive/`.
6. Commit and push (`pull --rebase` first). A push failure is not a job failure.
7. Optionally POST a one-line summary to your webhook.

Failures are data, not exceptions: non-zero exit, timeout (`exitCode: 124`), missing binary
(`127`), invalid JSON (`meta.rejected`). A crashing handler cannot stop the batch.

---

## CLI

| Command | Purpose |
|---|---|
| `init` | create the queue layout, `config.json` and `.gitignore` |
| `doctor` | check python, git, identity, queue permissions, claude, playwright, lock |
| `run` | poll and execute (`--once`, `--max-ticks`, `--interval`) |
| `submit` | write a job into `pending` (`--file`, `--json`, `--kind`, `--set`, `--push`) |
| `list` / `status` | recent results / counts, lock and last result |
| `config` | print the effective configuration |

Exit codes: `0` ok · `1` a job failed · `2` usage error or a held lock.

---

## Configuration

Everything lives in `config.json` next to the queue; see
[config.example.json](../../config.example.json) for the full set with defaults.
Paths are relative to the bridge root.

Highlights:

- `paths.allowedRoots` — the sandbox boundary for every job path.
- `exec.shellAllowlist` — which binaries `shell_task` may start.
- `exec.claudeArgs` — the argv template for `claude_task` (`{prompt}` is substituted).
- `browser.profileDir` — where persistent profiles live (git-ignored).
- `notify.webhookUrl` — use `env:AUTO_PICKLE_WEBHOOK_URL` so the secret stays in `.env`.

---

## Background service

| OS | Mechanism | Command |
|---|---|---|
| macOS | launchd agent | `./scripts/install-launchd.sh "$PWD"` |
| Linux | systemd user unit | `./scripts/install-systemd.sh "$PWD"` |
| Windows | Scheduled Task (`run --once` every N minutes) | `.\scripts\install-scheduled-task.ps1 -Root $PWD` |

Templates live in [templates/](../../templates). launchd and Task Scheduler do not read your
shell profile: if `claude` is not found there, set `exec.claudeBin` to an absolute path.

---

## Development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
ruff check . && ruff format --check .
```

CI runs the same suite on Ubuntu, macOS and Windows with Python 3.11 and 3.12, plus an
end-to-end smoke test that queues a job, runs one tick and asserts the result.

See [CONTRIBUTING.md](../../CONTRIBUTING.md) and [ARCHITECTURE.md](../ARCHITECTURE.md).

---

## License

[MIT](../../LICENSE) · © 2026 auto-pickle contributors
