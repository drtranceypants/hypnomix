"""Local AI CLI subprocess provider for the HypnoMix Assistant.

Detects installed frontier-lab subscription CLIs (Claude Code, OpenAI Codex CLI,
Google Gemini CLI) and runs them via ``subprocess.Popen(..., shell=False)`` using
the user's existing CLI login. Never reads, copies, or stores any OAuth tokens
or credentials.
"""

from __future__ import annotations

import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Callable

DEFAULT_TIMEOUT = 180.0
POLL_INTERVAL = 0.1

CLIS: dict[str, dict[str, str]] = {
    "claude": {
        "id": "claude",
        "name": "Claude Code",
        "executable": "claude",
        "login_cmd": "claude",
    },
    "codex": {
        "id": "codex",
        "name": "OpenAI Codex CLI",
        "executable": "codex",
        "login_cmd": "codex login",
    },
    "gemini": {
        "id": "gemini",
        "name": "Google Gemini CLI",
        "executable": "gemini",
        "login_cmd": "gemini",
    },
    "agy": {
        "id": "agy",
        "name": "Antigravity / Neon CLI",
        "executable": "agy",
        "login_cmd": "agy",
    },
}

DEFAULT_CLI = "claude"

_AUTH_PATTERNS = re.compile(
    r"(?i)("
    r"not\s+(?:logged|signed)\s+in|"
    r"not\s+authenticated|"
    r"unauthenticated|"
    r"unauthorized|"
    r"authentication\s+(?:failed|required|error)|"
    r"auth(?:entication)?\s+token\s+(?:expired|invalid|missing)|"
    r"login\s+required|"
    r"please\s+(?:log\s*in|sign\s*in|authenticate)|"
    r"run\s+['\"`]?(?:claude|codex|gemini|agy)[^'\"]*login|"
    r"invalid\s+api\s+key|"
    r"missing\s+(?:api\s+key|credentials)|"
    r"no\s+credentials|"
    r"\b401\b"
    r")"
)


class CLIError(RuntimeError):
    """Base error for local CLI subprocess failures."""


class CLINotFoundError(CLIError):
    """Raised when the selected CLI executable is not installed."""


class CLIAuthError(CLIError):
    """Raised when the CLI exits with an authentication / sign-in error."""


class CLITimeoutError(CLIError):
    """Raised when the CLI subprocess exceeds the hard timeout."""


class CLICancelledError(CLIError):
    """Raised when the user stops the turn while the CLI is running."""


def _is_windows(platform: str | None = None) -> bool:
    p = sys.platform if platform is None else platform
    return p.startswith("win") or p == "nt"


def _extra_bin_dirs(home: Path | None = None, env: dict[str, str] | None = None,
                    platform: str | None = None) -> list[Path]:
    """Standard user/system bin directories beyond PATH for macOS/Linux and Windows."""
    h = home or Path.home()
    e = os.environ if env is None else env
    dirs: list[Path] = []
    if _is_windows(platform):
        appdata = e.get("APPDATA")
        localappdata = e.get("LOCALAPPDATA")
        if appdata:
            dirs.append(Path(appdata) / "npm")
        if localappdata:
            dirs.append(Path(localappdata) / "Programs")
            dirs.append(Path(localappdata) / "Microsoft" / "WinGet" / "Links")
        dirs.extend([
            h / ".local" / "bin",
            h / ".claude" / "local",
            h / "AppData" / "Roaming" / "npm",
            h / ".bun" / "bin",
            h / ".volta" / "bin",
        ])
    else:
        dirs.extend([
            h / ".local" / "bin",
            h / ".claude" / "local",
            Path("/opt/homebrew/bin"),
            Path("/usr/local/bin"),
            h / ".npm-global" / "bin",
            h / ".volta" / "bin",
            h / ".bun" / "bin",
        ])
    return dirs


def _windows_pathext(env: dict[str, str] | None = None) -> tuple[str, ...]:
    e = os.environ if env is None else env
    raw = e.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD"
    exts = [x.strip().lower() for x in raw.split(";") if x.strip()]
    for must in (".exe", ".cmd", ".bat"):
        if must not in exts:
            exts.append(must)
    return tuple(exts)


def _find_in_dir(directory: Path, exe_name: str, windows: bool,
                 pathext: tuple[str, ...]) -> str | None:
    if not directory.is_dir():
        return None
    candidates = [f"{exe_name}{ext}" for ext in pathext] + [exe_name] if windows else [exe_name]
    for name in candidates:
        p = directory / name
        if p.is_file():
            if windows or os.access(p, os.X_OK):
                return str(p)
    return None


def resolve_cli(cli_id: str, env: dict[str, str] | None = None,
                home: Path | None = None, platform: str | None = None) -> str | None:
    """Resolve the executable path for a supported CLI id, or None if not found."""
    spec = CLIS.get(cli_id)
    if not spec:
        return None
    exe = spec["executable"]
    e = os.environ if env is None else env
    windows = _is_windows(platform)
    pathext = _windows_pathext(e) if windows else ()
    path_str = e.get("PATH", "")

    if windows:
        sep = ";" if ";" in path_str else os.pathsep
        for entry in path_str.split(sep):
            entry = entry.strip().strip('"')
            if not entry:
                continue
            hit = _find_in_dir(Path(entry), exe, True, pathext)
            if hit:
                return hit
    else:
        hit = shutil.which(exe, path=path_str)
        if hit:
            return hit

    for d in _extra_bin_dirs(home=home, env=e, platform=platform):
        hit = _find_in_dir(d, exe, windows, pathext)
        if hit:
            return hit
    return None


def detect_clis(env: dict[str, str] | None = None,
                home: Path | None = None,
                platform: str | None = None) -> list[dict[str, object]]:
    """Return detection records for all supported CLIs: id, name, path, available, login_cmd."""
    out: list[dict[str, object]] = []
    for cli_id, spec in CLIS.items():
        resolved = resolve_cli(cli_id, env=env, home=home, platform=platform)
        out.append({
            "id": cli_id,
            "name": spec["name"],
            "executable": spec["executable"],
            "path": resolved or "",
            "available": bool(resolved),
            "login_cmd": spec["login_cmd"],
        })
    return out


def auth_error_message(cli_id: str) -> str:
    """One-sentence sign-in message for an unauthenticated CLI."""
    spec = CLIS.get(cli_id) or {"name": cli_id, "login_cmd": cli_id}
    return f"{spec['name']} is not signed in. Open a terminal, run '{spec['login_cmd']}' to sign in once, then try again."


def is_auth_error(text: str) -> bool:
    return bool(_AUTH_PATTERNS.search(text or ""))


def build_argv(cli_id: str, executable: str, prompt: str, system_prompt: str = "") -> list[str]:
    """Build an explicit argv list (never a shell string) for the chosen CLI."""
    if cli_id == "claude":
        argv = [executable, "-p", prompt]
        if system_prompt:
            argv.extend(["--system-prompt", system_prompt])
        return argv
    if cli_id == "codex":
        full = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        return [executable, "exec", full]
    if cli_id == "gemini":
        full = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        return [executable, "-p", full]
    if cli_id == "agy":
        full = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        return [executable, "--disable-slash-commands", "--output-format", "text", "-p", full]
    raise ValueError(f"unknown CLI: {cli_id}")


def _terminate_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        from hypnomix.core import tools
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
                **tools.no_window_kwargs(),
            )
        except Exception:
            pass
    try:
        proc.terminate()
    except OSError:
        return
    deadline = time.monotonic() + 1.5
    while proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=1.0)
    except Exception:
        pass


def _prepare_windows_invocation(
    cli_id: str, exe: str, prompt: str, system_prompt: str, argv: list[str]
) -> tuple[list[str], str | None, Path | None]:
    """Keep Windows command lines under CreateProcess/cmd.exe limits and free of shell metacharacters."""
    too_long = sum(len(a) for a in argv) > 6000
    multiline = any("\n" in a or "\r" in a for a in argv[1:])
    if not (too_long or multiline):
        return argv, None, None
    if cli_id == "claude":
        new_argv = [exe, "-p"]
        tmp_path: Path | None = None
        if system_prompt:
            fd, name = tempfile.mkstemp(prefix="hx-sys-", suffix=".txt")
            os.close(fd)
            tmp_path = Path(name)
            tmp_path.write_text(system_prompt, encoding="utf-8")
            new_argv.extend(["--system-prompt-file", str(tmp_path)])
        return new_argv, prompt, tmp_path
    full = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
    if cli_id == "codex":
        return [exe, "exec", "-"], full, None
    if cli_id == "agy":
        return [exe, "--disable-slash-commands", "--output-format", "text", "-p", "-"], full, None
    return [exe], full, None


def run_cli(
    cli_id: str,
    prompt: str,
    system_prompt: str = "",
    *,
    on_chunk: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_process: Callable[[subprocess.Popen | None], None] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    env: dict[str, str] | None = None,
    home: Path | None = None,
    platform: str | None = None,
) -> str:
    """Run a local CLI subprocess with streaming stdout, cancellation, and a hard timeout.

    Always uses ``subprocess.Popen(..., shell=False)`` with an explicit argv list.
    """
    spec = CLIS.get(cli_id)
    if not spec:
        raise ValueError(f"unknown CLI: {cli_id}")

    exe = resolve_cli(cli_id, env=env, home=home, platform=platform)
    if not exe:
        raise CLINotFoundError(
            f"{spec['name']} ({spec['executable']}) was not found on this computer. "
            f"Install it first or pick another CLI in settings."
        )

    argv = build_argv(cli_id, exe, prompt, system_prompt=system_prompt)
    stdin_text: str | None = None
    tmp_sys_path: Path | None = None
    if os.name == "nt":
        argv, stdin_text, tmp_sys_path = _prepare_windows_invocation(
            cli_id, exe, prompt, system_prompt, argv
        )
    proc_env = dict(os.environ if env is None else env)
    if cli_id == "gemini":
        proc_env.setdefault("GEMINI_CLI_TRUST_WORKSPACE", "true")

    try:
        from hypnomix.core import tools
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            shell=False,
            env=proc_env,
            **tools.no_window_kwargs(),
        )
    except BaseException:
        if tmp_sys_path is not None:
            try:
                tmp_sys_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    if stdin_text is not None and proc.stdin is not None:
        try:
            proc.stdin.write(stdin_text)
            proc.stdin.close()
        except OSError:
            pass
    if on_process is not None:
        on_process(proc)

    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []
    deadline = time.monotonic() + max(0.1, float(timeout))
    q: queue.Queue[tuple[str, str | None]] = queue.Queue()

    def _reader(stream, tag: str) -> None:
        try:
            for line in iter(stream.readline, ""):
                q.put((tag, line))
        except Exception:
            pass
        finally:
            q.put((tag, None))

    t_out = threading.Thread(target=_reader, args=(proc.stdout, "stdout"), daemon=True)
    t_err = threading.Thread(target=_reader, args=(proc.stderr, "stderr"), daemon=True)
    t_out.start()
    t_err.start()
    open_streams = 2

    try:
        while open_streams > 0:
            if should_stop is not None and should_stop():
                _terminate_process(proc)
                raise CLICancelledError("stopped")

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _terminate_process(proc)
                raise CLITimeoutError(
                    f"{spec['name']} timed out after {int(timeout)} seconds. Try again or shorten the request."
                )

            try:
                tag, line = q.get(timeout=min(POLL_INTERVAL, remaining))
            except queue.Empty:
                continue

            if line is None:
                open_streams -= 1
                continue
            if tag == "stdout":
                stdout_chunks.append(line)
                if on_chunk is not None:
                    on_chunk(line)
            else:
                stderr_chunks.append(line)

        while proc.poll() is None:
            if should_stop is not None and should_stop():
                _terminate_process(proc)
                raise CLICancelledError("stopped")
            if time.monotonic() >= deadline:
                _terminate_process(proc)
                raise CLITimeoutError(
                    f"{spec['name']} timed out after {int(timeout)} seconds. Try again or shorten the request."
                )
            time.sleep(0.02)

        rc = proc.returncode
        out_text = "".join(stdout_chunks)
        err_text = "".join(stderr_chunks)

        if rc != 0:
            combined = f"{err_text}\n{out_text}".strip()
            if is_auth_error(combined):
                raise CLIAuthError(auth_error_message(cli_id))
            detail = (err_text.strip() or out_text.strip() or f"exit code {rc}")[:300]
            raise CLIError(f"{spec['name']} failed: {detail}")

        return out_text
    finally:
        if on_process is not None:
            on_process(None)
        if proc.poll() is None:
            _terminate_process(proc)
        for s in (proc.stdout, proc.stderr):
            if s is not None:
                try:
                    s.close()
                except Exception:
                    pass
        if tmp_sys_path is not None:
            try:
                tmp_sys_path.unlink(missing_ok=True)
            except OSError:
                pass
