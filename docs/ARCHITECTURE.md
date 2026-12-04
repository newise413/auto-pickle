# Architecture

`auto-pickle` is deliberately small: a poll loop, a file protocol, and a handful of
handlers. This document explains why it is shaped that way, what each module owns,
and which invariants the tests protect.

```
                    ┌──────────────────────────────────────────────┐
   git pull ───────▶│ worker.tick()                                │
                    │  1. pull      git_sync.Git                   │
                    │  2. scan      queue.scan_pending             │
                    │  3. execute   handlers.REGISTRY[kind]        │
                    │  4. write     queue.write_result (atomic)    │
                    │  5. archive   queue.archive_job              │
                    │  6. commit    git_sync.Git.commit_and_push   │
                    │  7. notify    notify.Notifier                │
                    └──────────────────────────────────────────────┘
```

## Modules

| Module | Responsibility | Does not |
|---|---|---|
| `cli.py` | argument parsing, exit codes, wiring | execute jobs itself |
| `config.py` | defaults, file + env merge, `env:` secret resolution | validate job content |
| `queue.py` | job validation, scanning, atomic result writing, archiving | know what a handler does |
| `worker.py` | the tick, per-job payload, error containment, commit batching | run processes directly |
| `handlers/*` | one job kind each: validation + argv building + execution | write files or push |
| `platform_utils.py` | OS detection, executable resolution, argv building, `run()` | know about jobs |
| `git_sync.py` | pull / commit / push, identity fallback | decide *when* to sync |
| `lock.py` | pid lock with staleness | guard queue files |
| `notify.py` | webhook payload shaping and delivery | retry |
| `redact.py` | token-shaped secret masking | guarantee secrecy |
| `doctor.py` | read-only environment checks | mutate anything |

The dependency graph is acyclic and points inward: `cli → worker → handlers → platform_utils`.
`queue` and `handlers` meet only in `worker`, and `queue._known_kinds()` imports the registry
lazily to keep that direction one-way.

## The file protocol

```
dispatch/
  pending/20261205-090000-naver.json   request   (written by anyone with push access)
  done/   20261205-090000-naver.json   result    (written by the worker)
  archive/20261205-090000-naver.json   the original request, kept forever
```

Why plain files instead of a service or a database:

- **Reviewable.** A request is a diff. It can be reviewed, reverted, and blamed.
- **Portable.** Any agent that can commit a file can enqueue work.
- **Crash-safe.** No broker to be down; the state is the working tree.
- **Auditable.** `git log dispatch/` is the complete history of what ran.

The filename is the job id and the id is the filename. `build_job_id` produces
`YYYYMMDD-HHMMSS-slug`, so lexical order is chronological order.

### Atomicity

`write_result` writes `.<name>.tmp` in the same directory and then `os.replace` onto the
target. On Windows and POSIX alike, `os.replace` is atomic within a volume, so a reader can
never observe a half-written JSON. Combined with the `done` existence check during scan, a
crash at any point is safe: either the job ran and has a result, or it did not and will run
on the next tick.

## The tick, in invariants

1. **A pull failure never blocks local work.** Offline laptops keep processing what they
   already have.
2. **A result is written before any git operation.** Losing the network does not lose the work.
3. **A job either produces a result or is reported as invalid — never both silently.**
   Invalid JSON and unknown kinds still get a `done` file with `meta.rejected: true`, and the
   request moves to `archive`, so a broken file cannot loop forever.
4. **A handler exception becomes a failed result.** `Worker.execute_job` catches
   `JobValidationError`, `BridgeError` and then everything else, so one bad job cannot kill
   the batch.
5. **At most one worker per root.** `WorkerLock` stores pid and start time; a lock whose pid
   is gone (or is older than `worker.lockStaleSeconds`) is taken over automatically.
6. **Only one commit per tick.** The commit is batched after all jobs, with their ids in the
   message.

## Process execution

All execution goes through `platform_utils.run()`, which:

- passes an argv list with `shell=False` — there is no shell to inject into;
- sets `stdin=subprocess.DEVNULL` so a service-mode job cannot block on a prompt;
- forces `encoding="utf-8", errors="replace"` — Windows consoles default to legacy code
  pages, and a long-running service must not die on a stray byte;
- tells Python children to speak UTF-8 (`PYTHONIOENCODING`, `PYTHONUTF8`), because otherwise
  a job that prints Korean crashes on a cp949 console before the bridge ever reads its output;
- adds `CREATE_NO_WINDOW` on Windows when `exec.hideWindowOnWindows` is on;
- converts `FileNotFoundError` (127), `TimeoutExpired` (124) and `OSError` (126) into a
  `CommandResult` instead of raising.

Executable resolution mirrors a shell without using one: absolute paths are checked
directly, bare names go through `shutil.which`, and on Windows the `PATHEXT` extensions are
tried so `claude` finds `claude.cmd` (the npm shim) and `npm` finds `npm.cmd`.

### Script interpreters

| Suffix | Interpreter | Why |
|---|---|---|
| `.py` | `sys.executable` | the same interpreter that runs the bridge, so its dependencies exist |
| `.sh` | `bash` (error on Windows without Git Bash) | `sh` is not guaranteed |
| `.ps1` | `powershell -NoProfile -ExecutionPolicy Bypass -File` | works on stock Windows |
| `.cmd`, `.bat` | `cmd /c` | the only way to run them |
| other | the file itself | native binaries |

## Security model

Trust is placed in **repository write access**, not in job content. Anyone who can push to
`dispatch/pending` can run code as the local user — that is the feature, and it is why the
queue repository must be private.

Inside that boundary, the bridge still defends against accidents and mistakes:

| Control | Where | What it stops |
|---|---|---|
| kind whitelist | `queue.validate_job` | typos and unknown formats |
| job size cap | `queue.maxJobBytes` | accidental 50 MB prompts in git |
| timeout cap | `validate_job` / `job_timeout` | jobs that hang forever (max 24 h) |
| path allow-list | `handlers.base.ensure_allowed` | a typo pointing at `~/.ssh` |
| shell allow-list | `handlers/shell_task` | arbitrary binaries via `shell_task` |
| no shell | `platform_utils.run` | `&&`, `|`, `$()` |
| metacharacter rejection | `split_command` | "string command" smuggling |
| redaction | `redact.redact` | tokens in results and logs |
| secret indirection | `config.resolve_secret` | webhooks in `config.json` |

`redact` is a net, not a wall. It matches common shapes (`ghp_`, `sk-`, `xoxb-`, `AKIA`,
`Bearer`, `key=value`), but nothing should intentionally print a secret.

## Failure matrix

| Failure | Detected by | User sees | Recovery |
|---|---|---|---|
| pull rejected (diverged) | `Git.pull` non-zero | `report.pulled` detail, log warning | fix the branch; next tick retries |
| push rejected | `Git.commit_and_push` | `report.commit` detail | result already on disk; retried next tick |
| command non-zero | `CommandResult.ok` | `ok: false`, `exitCode` | depends on the job |
| timeout | `TimeoutExpired` | `exitCode: 124`, `summary` | raise `timeoutSeconds` |
| binary missing | `FileNotFoundError` / resolver | `exitCode: 127`, install hint | install it or fix `exec.claudeBin` |
| invalid job | `validate_job` | `ok: false`, `meta.rejected` | fix the file; it is archived |
| lock held | `WorkerLock.acquire` | CLI exit 2 | stop the other worker |
| webhook down | `post_json` | log line only | nothing; jobs are unaffected |

## Extending

1. Add `auto_pickle/handlers/my_kind.py` with `handle(job, ctx) -> HandlerOutcome`.
2. Register it in `handlers/__init__.py` `REGISTRY` (and therefore `KNOWN_KINDS`).
3. Inject everything: `ctx.run_fn`, `ctx.opener`, `ctx.settings`. No module-level network or
   subprocess calls — that is what makes the tests fast and OS-independent.
4. Add tests for: happy path, validation failure, non-zero exit, timeout, path escape.
5. Document it in the README table and add an `examples/*.json`.

## Testing strategy

- **Injection over patching.** Handlers take `run_fn` and `opener`, so tests assert the exact
  argv, cwd, env and timeout that would reach the OS — without starting a process.
- **Real subprocesses where it matters.** `platform_utils.run` is tested against
  `sys.executable` for UTF-8, environment passing and timeouts.
- **Real git, local remote.** `tests/test_git_sync.py` builds a bare repository and a clone in
  `tmp_path`, then asserts commit, push, fast-forward pull, divergence and the identity
  fallback.
- **Windows paths on Linux CI.** `resolve_executable` and `command_name` accept an injected
  `system`/`which`, so the Windows branches are covered on every runner.
