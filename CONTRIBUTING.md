# Contributing

Thanks for taking a look. This project is small on purpose, and keeping it that way is part of
the design.

## Before you start

- For anything larger than a typo, open an issue first. It is cheaper than a rejected PR.
- Security problems go to [SECURITY.md](SECURITY.md), never a public issue.

## Set up

```bash
git clone https://github.com/newise413/auto-pickle.git
cd auto-pickle
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest -q
ruff check . && ruff format .
```

The suite is fast (a couple of seconds) and needs no network, no browser and no Claude CLI.
If your change needs any of those to test, inject a fake instead — see `tests/conftest.py`.

## What we are looking for

**Good contributions**

- A bug with a test that fails before your fix and passes after.
- A new handler that follows the existing shape (`handle(job, ctx) -> HandlerOutcome`) with
  tests for success, validation failure, non-zero exit and path escape.
- A platform fix: something that genuinely breaks on Windows, macOS or a non-English locale.
- Documentation that would have saved you an hour.

**Please avoid**

- New runtime dependencies. The core is standard library only; Playwright stays optional.
- `shell=True`. Ever. It defeats the entire security model.
- Behaviour that only works on your OS. Use `platform_utils` and keep `system=` injectable.
- Broad `except Exception: pass`. The worker converts errors into results on purpose.
- Renaming public CLI flags or job fields without a deprecation path.

## Style

- `ruff check .` and `ruff format --check .` must pass (line length 100).
- Type hints on public functions; `from __future__ import annotations` at the top.
- Docstrings explain *why*, not *what*. If a guard looks paranoid, say what it prevents.
- Comments and identifiers in English; user-facing documentation is Korean (README) and English
  (`docs/en`).

## Tests

Every behavioural change needs a test. The patterns already in `tests/`:

| Pattern | Example |
|---|---|
| Canned process results | `FakeRunner` in `tests/conftest.py` |
| Ordered multi-call sequences | `SeqRunner` in `tests/test_handler_deploy.py` |
| Real subprocess, tiny payload | `test_run_captures_utf8_output` |
| Real git with a local bare remote | `tests/test_git_sync.py` |
| Windows behaviour on any OS | `resolve_executable(..., system=WINDOWS, which=fake)` |

CI runs Ubuntu, macOS and Windows on Python 3.11 and 3.12. A PR that passes on one OS and
fails on another will not merge.

## Commit messages

Short imperative subject, then why:

```
handlers: keep stderr on a browser script failure

A failing Playwright script only printed the exit code, which made a
login-wall failure look identical to a crash.
```

## Adding a job kind

1. `auto_pickle/handlers/<name>.py` with `handle(job, ctx)`.
2. Register it in `handlers/__init__.py` (`REGISTRY`), which updates `KNOWN_KINDS`.
3. Tests: happy path, validation error, non-zero exit, timeout, path escape.
4. An `examples/<name>.json` and a README row.
5. If it runs a new interpreter, extend `platform_utils.script_argv` rather than branching on
   `os.name` in the handler.

## Documentation

- Korean README is the main entry point; keep `docs/en/README.md` in sync for structural changes.
- Fixes to `docs/TROUBLESHOOTING.md` are especially welcome — real failure modes are the most
  valuable documentation this project can have.
