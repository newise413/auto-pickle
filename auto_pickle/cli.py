"""Command line interface.

    auto-pickle init                       create the queue layout and a config
    auto-pickle doctor                     check this machine
    auto-pickle run                        poll forever (what the service runs)
    auto-pickle run --once                 process the queue once and exit
    auto-pickle submit --kind ... --file   queue a job from this machine
    auto-pickle status                     counts, lock, last result
    auto-pickle list                       recent results
    auto-pickle config                     print the effective configuration

Exit codes: 0 success, 1 failures found, 2 bad usage or a held lock.
"""

from __future__ import annotations

import argparse
import getpass
import json
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import __version__, auth, doctor, platform_utils, queue
from .config import DEFAULT_CONFIG, Config
from .errors import BridgeError, JobValidationError, LockError
from .handlers import KNOWN_KINDS
from .log import Log
from .redact import redact
from .worker import Worker

EXIT_OK = 0
EXIT_FAILURES = 1
EXIT_USAGE = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="auto-pickle",
        description="Run queued jobs from a GitHub repository on your own machine.",
    )
    parser.add_argument("--version", action="version", version=f"auto-pickle {__version__}")
    parser.add_argument("--root", default=None, help="bridge root (default: current directory)")
    parser.add_argument("--config", default=None, help="path to config.json")
    parser.add_argument("--log-level", default="info", choices=["debug", "info", "warn", "error"])
    sub = parser.add_subparsers(dest="command")

    init = sub.add_parser("init", help="create dispatch/ directories and a config.json")
    init.add_argument("--force", action="store_true", help="overwrite an existing config.json")

    doc = sub.add_parser("doctor", help="check python, git, claude, playwright, queue")
    doc.add_argument("--json", action="store_true", dest="as_json")

    run = sub.add_parser("run", help="poll the queue and execute jobs")
    run.add_argument("--once", action="store_true", help="one tick, then exit")
    run.add_argument("--max-ticks", type=int, default=None, help="stop after N ticks")
    run.add_argument("--interval", type=float, default=None, help="override worker.pollSeconds")
    run.add_argument("--json", action="store_true", dest="as_json", help="print each tick as JSON")

    submit = sub.add_parser("submit", help="write a job into dispatch/pending")
    submit.add_argument("--file", default=None, help="path to a job JSON file")
    submit.add_argument("--json", dest="json_text", default=None, help="job JSON as a string")
    submit.add_argument("--kind", choices=list(KNOWN_KINDS), default=None)
    submit.add_argument("--title", default=None)
    submit.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="extra field, JSON-decoded when possible (repeatable)",
    )
    submit.add_argument("--id", default=None, help="job id (default: timestamp + title)")
    submit.add_argument("--push", action="store_true", help="git commit and push the job")

    listing = sub.add_parser("list", help="recent done results")
    listing.add_argument("--limit", type=int, default=10)
    listing.add_argument("--json", action="store_true", dest="as_json")

    login = sub.add_parser(
        "login", help="save a long-lived Claude token so unattended jobs stay signed in"
    )
    login.add_argument("--forget", action="store_true", help="delete the saved token")
    login.add_argument(
        "--skip-setup", action="store_true", help="do not run `claude setup-token` first"
    )
    login.add_argument("--no-verify", action="store_true", help="do not test the token")

    sub.add_parser("status", help="queue counts, lock and last result")
    sub.add_parser("config", help="print the effective configuration as JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not args.command:
        parser.print_help()
        return EXIT_USAGE

    root = Path(args.root).expanduser() if args.root else Path.cwd()
    try:
        settings = Config.load(args.config, root=root)
    except ValueError as exc:
        print(f"auto-pickle: {exc}", file=sys.stderr)
        return EXIT_USAGE

    handlers = {
        "init": _cmd_init,
        "doctor": _cmd_doctor,
        "run": _cmd_run,
        "submit": _cmd_submit,
        "list": _cmd_list,
        "login": _cmd_login,
        "status": _cmd_status,
        "config": _cmd_config,
    }
    return handlers[args.command](args, settings)


# ---------------------------------------------------------------- commands
def _cmd_init(args: argparse.Namespace, settings: Config) -> int:
    worker = Worker(settings)
    worker.ensure_layout()
    config_path = settings.root / "config.json"
    if config_path.exists() and not args.force:
        print(f"config.json already exists at {config_path} (use --force to replace)")
    else:
        config_path.write_text(
            json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"wrote {config_path}")
    gitignore = settings.root / ".gitignore"
    additions = ["# auto-pickle local state", ".auto-pickle/", "*.tmp"]
    existing = gitignore.read_text(encoding="utf-8") if gitignore.is_file() else ""
    missing = [line for line in additions if line not in existing]
    if missing:
        with gitignore.open("a", encoding="utf-8") as handle:
            if existing and not existing.endswith("\n"):
                handle.write("\n")
            handle.write("\n".join(missing) + "\n")
        print(f"updated {gitignore}")
    print(
        "\nnext steps:\n"
        "  1. auto-pickle doctor\n"
        "  2. auto-pickle submit --kind claude_task --title hello "
        "--set prompt='say hello' --push\n"
        "  3. auto-pickle run --once"
    )
    return EXIT_OK


def _cmd_doctor(args: argparse.Namespace, settings: Config) -> int:
    checks = doctor.run_checks(settings)
    print(doctor.report_json(checks) if args.as_json else doctor.format_report(checks))
    return EXIT_FAILURES if any(check.status == doctor.FAIL for check in checks) else EXIT_OK


def _cmd_login(args: argparse.Namespace, settings: Config) -> int:
    """Run ``claude setup-token``, then keep the token for the worker.

    The token is typed into a hidden prompt on this computer. It is never printed,
    logged or written anywhere but ``.auto-pickle/claude-token``.
    """
    root = settings.root
    if args.forget:
        print("deleted the saved token" if auth.forget_token(root) else "no saved token")
        return EXIT_OK

    binary = settings.string("exec.claudeBin", "claude")
    executable = platform_utils.resolve_executable(binary)
    if not executable:
        print(
            f"auto-pickle: '{binary}' was not found. Install the Claude Code command line first\n"
            "  Windows (PowerShell): irm https://claude.ai/install.ps1 | iex\n"
            "  macOS / Linux:        curl -fsSL https://claude.ai/install.sh | bash\n"
            "then open a new terminal and run `auto-pickle login` again.",
            file=sys.stderr,
        )
        return EXIT_FAILURES

    if not args.skip_setup:
        print(
            "1/3  브라우저가 열리면 클로드 계정으로 승인하세요. 끝나면 긴 토큰이 한 줄 나옵니다.\n"
            "     (A browser opens. Approve with your Claude account; a long token is printed.)\n"
        )
        try:
            subprocess.run([executable, "setup-token"], check=False)
        except OSError as exc:
            print(f"auto-pickle: could not run `claude setup-token`: {exc}", file=sys.stderr)
            return EXIT_FAILURES

    print(
        "\n2/3  방금 나온 토큰을 복사해 아래에 붙여 넣고 Enter 를 누르세요.\n"
        "     붙여 넣은 글자는 화면에 보이지 않습니다.\n"
        "     (Paste the token below and press Enter. It is not shown.)"
    )
    try:
        token = getpass.getpass("토큰 (token): ")
    except (EOFError, KeyboardInterrupt):
        print("\n취소했습니다 (cancelled).")
        return EXIT_USAGE
    try:
        path = auth.save_token(root, token)
    except ValueError as exc:
        print(f"auto-pickle: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(f"저장했습니다 (saved): {path}")

    if args.no_verify:
        return EXIT_OK
    print("\n3/3  저장한 토큰으로 클로드를 한 번 불러 확인합니다 (testing the token)...")
    result = platform_utils.run(
        [executable, "-p", "Reply with the single word: ok"],
        cwd=root,
        timeout=120,
        env=auth.child_env(root, env={}),
    )
    if result.ok:
        print("확인됐습니다. 이제 에이전트봇의 로그인이 풀리지 않습니다 (signed in).")
        return EXIT_OK
    print(
        "토큰으로 로그인하지 못했습니다. `auto-pickle login` 을 다시 실행해 주세요.\n"
        + redact(platform_utils.tail(result.stdout or result.stderr, 400), [token.strip()]),
        file=sys.stderr,
    )
    return EXIT_FAILURES


def _cmd_run(args: argparse.Namespace, settings: Config) -> int:
    log = Log(settings.root / "logs" / "auto-pickle.log", level=args.log_level)
    worker = Worker(settings, log=log)
    if args.interval:
        worker.poll_seconds = max(1.0, args.interval)
        worker.jitter_seconds = 0.0

    lock = worker.lock()
    try:
        lock.acquire()
    except LockError as exc:
        print(f"auto-pickle: {exc}", file=sys.stderr)
        return EXIT_USAGE

    exit_code = EXIT_OK
    try:
        if args.once or args.max_ticks:
            ticks = 1 if args.once else int(args.max_ticks or 1)
            for index in range(ticks):
                report = worker.tick()
                _print_tick(report, as_json=args.as_json)
                if report.failures:
                    exit_code = EXIT_FAILURES
                if index + 1 < ticks:
                    time.sleep(worker.poll_seconds)
        else:
            print(
                f"auto-pickle {__version__} watching {worker.pending_dir} "
                f"every {worker.poll_seconds:g}s"
            )
            try:
                while True:
                    report = worker.tick()
                    _print_tick(report, as_json=args.as_json)
            except KeyboardInterrupt:
                print("\nstopped")
    finally:
        lock.release()
    return exit_code


def _cmd_submit(args: argparse.Namespace, settings: Config) -> int:
    try:
        data = _compose_job(args)
        job = queue.validate_job(data, allowed_kinds=KNOWN_KINDS)
    except (ValueError, JobValidationError) as exc:
        print(f"auto-pickle: invalid job: {exc}", file=sys.stderr)
        return EXIT_USAGE

    job_id = args.id or queue.build_job_id(str(job["kind"]), str(job.get("title") or ""))
    pending_dir = settings.path("queue.pendingDir") or (settings.root / "dispatch" / "pending")
    pending_dir.mkdir(parents=True, exist_ok=True)
    target = pending_dir / f"{job_id}.json"
    target.write_text(json.dumps(job, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"queued {target}")

    if args.push:
        worker = Worker(settings)
        outcome = worker.git.commit_and_push(
            f"auto-pickle: queue {job_id}",
            paths=[str(pending_dir)],
            push=settings.flag("repo.pushResults", True),
        )
        print(f"git: {outcome.detail}")
        if not outcome.ok:
            return EXIT_FAILURES
    return EXIT_OK


def _cmd_list(args: argparse.Namespace, settings: Config) -> int:
    done_dir = settings.path("queue.doneDir") or (settings.root / "dispatch" / "done")
    rows = queue.list_results(done_dir, limit=max(1, args.limit))
    if args.as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return EXIT_OK
    if not rows:
        print("no results yet")
        return EXIT_OK
    for row in rows:
        mark = "ok  " if row.get("ok") else "fail"
        summary = str(row.get("summary") or "").replace("\n", " ")[:70]
        print(f"{mark} {row.get('id', '?'):40s} {summary}")
    return EXIT_OK


def _cmd_status(args: argparse.Namespace, settings: Config) -> int:
    worker = Worker(settings)
    counts = worker.counts()
    holder = worker.lock().holder()
    print(f"auto-pickle {__version__} · {platform_utils.platform_label()}")
    print(f"root      {settings.root}")
    print(f"config    {settings.source or 'defaults'}")
    print(
        f"queue     {counts['pending']} pending · {counts['done']} done · "
        f"{counts['archive']} archived"
    )
    print(f"worker    {'running, pid ' + str(holder.get('pid')) if holder else 'not running'}")
    rows = queue.list_results(worker.done_dir, limit=1)
    if rows:
        last = rows[0]
        mark = "ok" if last.get("ok") else "fail"
        print(f"last      {mark} · {last.get('id')} · {last.get('summary')}")
    return EXIT_OK


def _cmd_config(args: argparse.Namespace, settings: Config) -> int:
    print(json.dumps(settings.as_dict(), ensure_ascii=False, indent=2))
    return EXIT_OK


# ----------------------------------------------------------------- helpers
def _compose_job(args: argparse.Namespace) -> dict[str, Any]:
    if args.file:
        raw = Path(args.file).expanduser().read_text(encoding="utf-8")
        data = json.loads(raw)
    elif args.json_text:
        data = json.loads(args.json_text)
    elif args.kind:
        data = {"kind": args.kind}
        if args.title:
            data["title"] = args.title
    else:
        raise ValueError("give --file, --json, or --kind")

    if not isinstance(data, dict):
        raise ValueError("job must be a JSON object")

    for item in args.set:
        if "=" not in item:
            raise ValueError(f"--set expects KEY=VALUE, got {item!r}")
        key, _, raw_value = item.partition("=")
        data[key.strip()] = _decode(raw_value)
    return data


def _decode(value: str) -> Any:
    text = value.strip()
    if not text:
        return ""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return value


def _print_tick(report: Any, *, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(report.as_dict(), ensure_ascii=False))
        return
    counts = f"{report.ran} ran, {report.failures} failed"
    if not report.ran:
        counts = "nothing to do"
    print(f"{report.at} · {counts} · pull: {report.pulled} · commit: {report.commit}")
    for item in report.processed:
        mark = "ok  " if item.get("ok") else "fail"
        print(f"  {mark} {item.get('id')} — {item.get('summary')}")


if __name__ == "__main__":  # pragma: no cover
    try:
        raise SystemExit(main())
    except BridgeError as error:
        print(f"auto-pickle: {error}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE) from error
