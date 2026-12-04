"""Small, dependency-free platform helpers.

Everything in this module exists so the rest of the bridge never has to ask
"which OS is this?" again. The rules it encodes:

* **Executables are resolved, never assumed.** ``claude`` is ``claude.exe`` or a
  ``claude.cmd`` shim on Windows and needs ``shutil.which`` to be found at all.
* **Shells are never used.** ``subprocess`` runs every command with
  ``shell=False`` and an argv list, so quoting, ``&&`` and ``$VAR`` cannot turn a
  job file into arbitrary shell code.
* **Text is always UTF-8.** Windows consoles default to a legacy code page; the
  bridge forces UTF-8 on both ends and tolerates undecodable bytes instead of
  crashing a long-running service.
* **Paths are ``pathlib.Path``.** No string concatenation, no ``/`` assumptions.

The functions take ``system``, ``env`` and ``which`` arguments so the Windows
code paths can be unit-tested on Linux CI — and vice versa.
"""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

WINDOWS = "Windows"
MACOS = "Darwin"
LINUX = "Linux"

_PATH_EXTENSIONS = (".com", ".exe", ".bat", ".cmd")

# Every child inherits these unless the caller or the environment says otherwise.
# Without them a Python job that prints Korean crashes on a Windows console code
# page long before we get to decode its output as UTF-8.
_CHILD_ENV_DEFAULTS = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
_SCRIPT_SUFFIXES = {".exe": "exe", ".cmd": "cmd", ".bat": "cmd", ".ps1": "powershell"}

# Characters that only matter when a string is handed to a shell. The bridge
# never uses one, so a job that contains them is asking for something the
# bridge deliberately does not do.
_SHELL_METACHARACTERS = ("|", "&", ";", ">", "<", "`", "$(", "\n", "\r")


def current_system() -> str:
    """Return ``platform.system()`` for the machine the bridge runs on."""
    return platform.system()


def is_windows(system: str | None = None) -> bool:
    """True when the target system is Windows."""
    return (system or current_system()) == WINDOWS


def is_macos(system: str | None = None) -> bool:
    """True when the target system is macOS."""
    return (system or current_system()) == MACOS


def is_linux(system: str | None = None) -> bool:
    """True when the target system is Linux."""
    return (system or current_system()) == LINUX


def platform_label(system: str | None = None) -> str:
    """A short human label such as ``macOS``, ``Windows`` or ``Linux``."""
    name = system or current_system()
    return {MACOS: "macOS", WINDOWS: "Windows", LINUX: "Linux"}.get(name, name)


def pathext(system: str | None = None, env: Mapping[str, str] | None = None) -> list[str]:
    """Return the executable extensions to try, lower-cased.

    On Windows this honours ``PATHEXT`` (``.COM;.EXE;.BAT;.CMD`` by default); on
    POSIX systems a bare name is the only candidate.
    """
    if not is_windows(system):
        return [""]
    env = os.environ if env is None else env
    raw = env.get("PATHEXT") or ";".join(_PATH_EXTENSIONS)
    extensions = [item.strip().lower() for item in raw.split(";") if item.strip()]
    return extensions or list(_PATH_EXTENSIONS)


def resolve_executable(
    name: str,
    *,
    system: str | None = None,
    env: Mapping[str, str] | None = None,
    which: Callable[..., str | None] | None = None,
) -> str | None:
    """Find an executable the way a shell would, without using a shell.

    ``name`` may be an absolute path, a relative path with a separator, or a bare
    command name looked up on ``PATH``. On Windows the ``PATHEXT`` extensions are
    tried (``claude`` -> ``claude.cmd``), which is what makes npm/pnpm shims work.

    Returns the resolved path, or ``None`` when nothing was found.
    """
    if not name:
        return None

    system_name = system or current_system()
    env_map = os.environ if env is None else env
    lookup = which or shutil.which

    candidate_path = Path(name).expanduser()
    has_separator = os.sep in name or (os.altsep is not None and os.altsep in name)
    if candidate_path.is_absolute() or has_separator:
        if candidate_path.is_file():
            return str(candidate_path)
        if system_name == WINDOWS:
            for ext in pathext(system_name, env_map):
                with_ext = candidate_path.with_name(candidate_path.name + ext)
                if with_ext.is_file():
                    return str(with_ext)
        return None

    lowered = name.lower()
    extensions = pathext(system_name, env_map)
    if system_name == WINDOWS and lowered.endswith(tuple(extensions)):
        candidates = [name]
    elif system_name == WINDOWS:
        candidates = [name + ext for ext in extensions] + [name]
    else:
        candidates = [name]

    path_env = env_map.get("PATH")
    for candidate in candidates:
        found = lookup(candidate, path=path_env)
        if found:
            return str(found)
    return None


def python_executable() -> str:
    """The interpreter running the bridge — the same one a job should use."""
    return sys.executable or "python"


def python_version() -> str:
    """``3.12.4`` — recorded in every result so a failure can be reproduced."""
    major, minor, patch = sys.version_info[:3]
    return f"{major}.{minor}.{patch}"


def tail(text: str, limit: int = 4000) -> str:
    """Return at most ``limit`` trailing characters of ``text``."""
    if text is None:
        return ""
    return text[-limit:] if limit and len(text) > limit else text


def split_command(command: str, *, system: str | None = None) -> list[str]:
    """Split a command string into argv *without* involving a shell.

    ``shlex`` with POSIX rules handles the quoting people actually type. Shell
    metacharacters are rejected outright: the bridge has no shell to interpret
    them, and silently treating them as literal arguments would be worse.
    """
    text = (command or "").strip()
    if not text:
        return []
    for meta in _SHELL_METACHARACTERS:
        if meta in text:
            raise ValueError(
                f"command contains the shell metacharacter {meta!r}; "
                "pass an 'argv' list instead of a 'command' string"
            )
    return shlex.split(text, posix=True)


def script_argv(
    script: Path,
    *,
    args: Sequence[str] = (),
    system: str | None = None,
    python: str | None = None,
) -> list[str]:
    """Build the argv needed to run ``script`` on this platform.

    ``.py`` runs on the bridge interpreter, ``.sh`` on bash, ``.ps1`` on
    PowerShell, ``.cmd``/``.bat`` through ``cmd /c``, and anything else is
    treated as a native executable. Windows has no ``bash`` by default, so a
    ``.sh`` deploy script needs Git Bash or WSL — the error says so.
    """
    system_name = system or current_system()
    path = Path(script)
    suffix = path.suffix.lower()
    extra = [str(item) for item in args]

    if suffix == ".py":
        return [python or python_executable(), str(path), *extra]
    if suffix == ".sh":
        bash = resolve_executable("bash", system=system_name)
        if not bash and system_name == WINDOWS:
            raise FileNotFoundError(
                f"{path.name}: .sh scripts need bash on Windows "
                "(install Git for Windows and add Git\\bin to PATH, or ship a .ps1 script)"
            )
        return [bash or "bash", str(path), *extra]
    if suffix == ".ps1":
        shell = "pwsh" if system_name != WINDOWS else "powershell"
        resolved = resolve_executable(shell, system=system_name) or shell
        return [resolved, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path), *extra]
    if suffix in {".cmd", ".bat"}:
        cmd = resolve_executable("cmd", system=system_name) or "cmd"
        return [cmd, "/c", str(path), *extra]
    return [str(path), *extra]


def is_within(child: Path, parent: Path) -> bool:
    """True when ``child`` is ``parent`` or lives underneath it.

    Resolves both sides first, so ``..`` cannot escape, and compares
    case-insensitively on Windows where the filesystem does.
    """
    try:
        child_resolved = Path(child).expanduser().resolve()
        parent_resolved = Path(parent).expanduser().resolve()
    except OSError:
        return False
    if child_resolved == parent_resolved:
        return True
    try:
        child_resolved.relative_to(parent_resolved)
    except ValueError:
        return False
    return True


def pid_alive(pid: int, *, system: str | None = None) -> bool:
    """Best-effort check whether a process with ``pid`` is still running."""
    if pid <= 0:
        return False
    if is_windows(system):
        import ctypes  # noqa: PLC0415 - only Windows needs ctypes

        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(process_query_limited_information, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


@dataclass(frozen=True)
class CommandResult:
    """The outcome of one local process run."""

    argv: list[str] = field(default_factory=list)
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""
    duration_ms: int = 0
    timed_out: bool = False
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.error

    def describe(self) -> str:
        """One line safe to put in a done-file summary."""
        if self.timed_out:
            return f"timed out after {self.duration_ms} ms"
        if self.error:
            return self.error
        if self.exit_code == 0:
            return "exited 0"
        return f"exited {self.exit_code}"


def run(
    argv: Sequence[str],
    *,
    cwd: Path | str | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float = 600,
    hide_window: bool = False,
    system: str | None = None,
    stdin_text: str | None = None,
) -> CommandResult:
    """Run ``argv`` with ``shell=False`` and capture UTF-8 output.

    The child is told to speak UTF-8 (``PYTHONIOENCODING``, ``PYTHONUTF8``) so a
    Python job that prints Korean does not die on a Windows code page, and stdin
    is ``DEVNULL`` so nothing waits for input in service mode.

    Never raises for the usual failures: a missing binary, a non-zero exit and a
    timeout all come back as a :class:`CommandResult` the caller can report.
    """
    system_name = system or current_system()
    argv_list = [str(part) for part in argv]
    if not argv_list:
        return CommandResult(argv=[], exit_code=2, error="empty command")

    merged_env: dict[str, str] = {**_CHILD_ENV_DEFAULTS, **os.environ}
    if env:
        merged_env.update({key: str(value) for key, value in env.items()})

    kwargs: dict[str, object] = {
        "args": argv_list,
        "cwd": str(cwd) if cwd is not None else None,
        "env": merged_env,
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "shell": False,
        "timeout": timeout,
        "stdin": subprocess.DEVNULL,
    }
    if stdin_text is not None:
        kwargs.pop("stdin")
        kwargs["input"] = stdin_text
    if hide_window and system_name == WINDOWS and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    started = time.monotonic()
    try:
        completed = subprocess.run(**kwargs)  # noqa: PLW1510 - check is reported, not raised
    except FileNotFoundError as exc:
        return CommandResult(
            argv=argv_list,
            exit_code=127,
            duration_ms=int((time.monotonic() - started) * 1000),
            error=f"command not found: {argv_list[0]} ({exc})",
        )
    except subprocess.TimeoutExpired as exc:
        stdout = _as_text(exc.stdout)
        stderr = _as_text(exc.stderr)
        return CommandResult(
            argv=argv_list,
            exit_code=124,
            stdout=stdout,
            stderr=stderr,
            duration_ms=int((time.monotonic() - started) * 1000),
            timed_out=True,
            error=f"timed out after {timeout:g}s",
        )
    except OSError as exc:
        return CommandResult(
            argv=argv_list,
            exit_code=126,
            duration_ms=int((time.monotonic() - started) * 1000),
            error=f"could not start command: {exc}",
        )

    return CommandResult(
        argv=argv_list,
        exit_code=completed.returncode,
        stdout=_as_text(completed.stdout),
        stderr=_as_text(completed.stderr),
        duration_ms=int((time.monotonic() - started) * 1000),
    )


def _as_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)
