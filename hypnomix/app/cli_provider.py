"""Local AI CLI subprocess provider for the HypnoMix Assistant.

Detects installed frontier-lab subscription CLIs (Claude Code, OpenAI Codex CLI,
Google Gemini CLI) and runs them via ``subprocess.Popen(..., shell=False)`` using
the user's existing CLI login. Never reads, copies, or stores any OAuth tokens
or credentials.
"""

from __future__ import annotations

import os
from pathlib import Path
import collections
import queue
import re
import shutil
import signal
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
    "opencode": {
        "id": "opencode",
        "name": "OpenCode CLI",
        "executable": "opencode",
        "login_cmd": "opencode auth login",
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
    r"run\s+['\"`]?(?:claude|codex|gemini|agy|opencode)[^'\"]*login|"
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
            h / ".opencode" / "bin",
            h / "AppData" / "Roaming" / "npm",
            h / ".bun" / "bin",
            h / ".volta" / "bin",
        ])
        # fnm keeps the default Node (and what npm -g installed with it) here; only a shell hook puts it on PATH
        if e.get("FNM_DIR"):
            dirs.append(Path(e["FNM_DIR"]) / "aliases" / "default")
        if appdata:
            dirs.append(Path(appdata) / "fnm" / "aliases" / "default")
    else:
        dirs.extend([
            h / ".local" / "bin",
            h / ".claude" / "local",
            h / ".opencode" / "bin",
            Path("/opt/homebrew/bin"),
            Path("/usr/local/bin"),
            h / ".npm-global" / "bin",
            h / ".volta" / "bin",
            h / ".bun" / "bin",
        ])
        # Node version managers. Each one's folder can be moved with its own variable, and fnm's default moved from
        # ~/.fnm to the data folder (~/.local/share/fnm, or ~/Library/Application Support/fnm on a Mac): only the old
        # ~/.fnm was looked at, so a CLI installed under a current fnm, or under NVM_DIR=~/.config/nvm, was not found.
        data_home = Path(e["XDG_DATA_HOME"]) if e.get("XDG_DATA_HOME") else h / ".local" / "share"
        fnm_roots = [Path(e["FNM_DIR"])] if e.get("FNM_DIR") else []
        fnm_roots += [data_home / "fnm", h / "Library" / "Application Support" / "fnm", h / ".fnm"]
        dirs.extend(r / "aliases" / "default" / "bin" for r in fnm_roots)
        dirs.append((Path(e["ASDF_DATA_DIR"]) if e.get("ASDF_DATA_DIR") else h / ".asdf") / "shims")
        dirs.append((Path(e["MISE_DATA_DIR"]) if e.get("MISE_DATA_DIR") else data_home / "mise") / "shims")
        nvm_versions = (Path(e["NVM_DIR"]) if e.get("NVM_DIR") else h / ".nvm") / "versions" / "node"
        try:
            if nvm_versions.is_dir():
                def _ver_key(p: Path) -> tuple[int, ...]:
                    nums = [int(x) for x in re.findall(r"\d+", p.name)]
                    return tuple(nums) if nums else (0,)
                for ver_dir in sorted(nvm_versions.iterdir(), key=_ver_key, reverse=True):
                    bin_dir = ver_dir / "bin"
                    if bin_dir.is_dir():
                        dirs.append(bin_dir)
        except OSError:
            pass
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


def _child_env(exe: str, env: dict[str, str] | None = None, home: Path | None = None,
               platform: str | None = None) -> dict[str, str]:
    """The environment the CLI runs in: the caller's, with the CLI's own folder and the usual user/system bin folders
    added to PATH when they are missing. An app opened from the Finder or the Start menu has only the system's short
    PATH, and a CLI installed with npm or Homebrew is a script that then cannot find its own `node`."""
    out = dict(os.environ if env is None else env)
    windows = _is_windows(platform)
    sep = ";" if windows else os.pathsep
    key = next((k for k in out if k.upper() == "PATH"), "PATH") if windows else "PATH"
    have = [p for p in str(out.get(key, "")).split(sep) if p]
    seen = {(p.lower() if windows else p) for p in have}
    extra: list[str] = []
    for d in [Path(exe).parent, *_extra_bin_dirs(home=home, env=out, platform=platform)]:
        try:
            ok = d.is_dir()
        except OSError:
            ok = False
        s = str(d)
        if ok and (s.lower() if windows else s) not in seen:
            seen.add(s.lower() if windows else s)
            extra.append(s)
    if extra:
        out[key] = sep.join(have + extra)             # appended: what the person's own PATH names first still wins
    return out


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


def _not_an_option(text: str) -> str:
    """A message that starts with "-" gets one leading space, so a CLI whose parser has no reliable "--" (agy, opencode)
    reads it as the message, never as one of its own options. The model ignores the space."""
    return " " + text if text.lstrip(" ").startswith("-") and not text.startswith(" ") else text


_CODEX_TOOL_INSTRUCTIONS = (
    "CRITICAL: When the prompt includes HypnoMix / HypnoDAW tool instructions using "
    "hypnomix_tool fenced blocks, NEVER use your built-in exec, shell, or MCP search tools "
    "to find HypnoMix tools. Instead, immediately output one or more fenced blocks in your "
    'assistant reply using the exact format:\n```hypnomix_tool\n'
    '{"name": "tool_name", "arguments": {}}\n```\n'
    "HypnoMix intercepts those fenced blocks from your text response and executes the "
    "DAW/session tools for you."
)


def build_argv(cli_id: str, executable: str, prompt: str, system_prompt: str = "") -> list[str]:
    """Build an explicit argv list (never a shell string) for the chosen CLI."""
    if cli_id == "claude":
        # -p is a plain switch; the prompt is positional, so "--" keeps a prompt that starts with "-" from being read as
        # an option. No built-in tools and no MCP servers: the child only writes text, it never touches the computer.
        argv = [executable, "-p", "--tools", "", "--strict-mcp-config"]
        if system_prompt:
            argv.extend(["--system-prompt", system_prompt])
        argv.extend(["--", prompt])
        return argv
    if cli_id == "codex":
        full = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        argv = [executable, "exec", "--skip-git-repo-check"]
        if system_prompt:
            argv.extend(["-c", f"developer_instructions={_CODEX_TOOL_INSTRUCTIONS}"])
        argv.extend(["--", full])
        return argv
    if cli_id == "gemini":
        full = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        return [executable, f"--prompt={full}"]      # one element: a leading "-" in the text cannot be read as a flag
    if cli_id == "agy":
        full = _not_an_option(f"{system_prompt}\n\n{prompt}" if system_prompt else prompt)
        return [executable, "--disable-slash-commands", "--output-format", "text", "-p", full]
    if cli_id == "opencode":
        full = _not_an_option(f"{system_prompt}\n\n{prompt}" if system_prompt else prompt)
        return [executable, "run", full]
    raise ValueError(f"unknown CLI: {cli_id}")


STDERR_LINES = 400                       # lines of a CLI's stderr kept for its error message


def _signal_tree(proc: subprocess.Popen, sig: int) -> None:
    """Signal the CLI and everything it started. On macOS/Linux the CLI runs in a process group of its own
    (``start_new_session``): most of these commands are small wrapper scripts, and stopping only the wrapper
    leaves the real program running with the output pipe still open."""
    if os.name != "nt" and getattr(proc, "_hx_own_group", False):
        try:
            os.killpg(proc.pid, sig)
            return
        except (OSError, AttributeError):
            pass                                    # the group is already gone, or was never made: the one process then
    if sig == getattr(signal, "SIGKILL", None):
        proc.kill()
    else:
        proc.terminate()


def _terminate_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        # Stopped or timed out after the wrapper itself ended: what it started may still hold the output pipe open.
        if os.name != "nt" and getattr(proc, "_hx_own_group", False):
            try:
                os.killpg(proc.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
            except (OSError, AttributeError):
                pass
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
        _signal_tree(proc, signal.SIGTERM)
    except OSError:
        return
    deadline = time.monotonic() + 1.5
    while proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if proc.poll() is None:
        try:
            _signal_tree(proc, getattr(signal, "SIGKILL", signal.SIGTERM))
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
    return _stdin_invocation(cli_id, exe, prompt, system_prompt)


# The most one command line may carry on macOS/Linux before the prompt goes through stdin instead. Linux refuses a
# single argument over 128 KiB and macOS a whole command line (with the environment) over about 1 MiB, so a long
# conversation would otherwise end in "Argument list too long".
POSIX_ARGV_BYTES = 96 * 1024


def _argv_bytes(argv: list[str]) -> int:
    return sum(len(a.encode("utf-8", "replace")) + 1 for a in argv)


def _stdin_invocation(
    cli_id: str, exe: str, prompt: str, system_prompt: str
) -> tuple[list[str], str | None, Path | None]:
    """The same request with the prompt on stdin (and Claude's system prompt in a private temporary file)."""
    if cli_id == "claude":
        new_argv = [exe, "-p", "--tools", "", "--strict-mcp-config"]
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
        return [exe, "exec", "--skip-git-repo-check", "-"], full, None
    if cli_id == "agy":
        return [exe, "--disable-slash-commands", "--output-format", "text", "-p", "-"], full, None
    if cli_id == "opencode":
        return [exe, "run", "-"], full, None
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
    elif _argv_bytes(argv) > POSIX_ARGV_BYTES:
        argv, stdin_text, tmp_sys_path = _stdin_invocation(cli_id, exe, prompt, system_prompt)
    proc_env = _child_env(exe, env=env, home=home, platform=platform)
    tmp_cwd = tempfile.TemporaryDirectory(prefix="hypnomix-hx-cli-")

    own_group = os.name != "nt"
    try:
        from hypnomix.core import tools
        proc = subprocess.Popen(
            argv,
            cwd=tmp_cwd.name,
            stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            shell=False,
            env=proc_env,
            start_new_session=own_group,
            **tools.no_window_kwargs(),
        )
    except BaseException as e:
        tmp_cwd.cleanup()
        if tmp_sys_path is not None:
            try:
                tmp_sys_path.unlink(missing_ok=True)
            except OSError:
                pass
        if isinstance(e, (OSError, ValueError)):      # not runnable (a broken install, a script with no interpreter)
            why = getattr(e, "strerror", None) or str(e)
            raise CLIError(f"{spec['name']} could not be started ({why}). Reinstall it or pick another CLI in settings.") from e
        raise
    try:
        proc._hx_own_group = own_group              # read by _signal_tree: this process leads a group of its own
    except Exception:
        pass
    if stdin_text is not None and proc.stdin is not None:
        # On a thread of its own: a CLI that never reads its input (or reads it slowly) must not hold this turn
        # past its timeout or its Stop button. The pipe is always closed, so the CLI sees the end of the prompt.
        def _feed(stream=proc.stdin, text=stdin_text) -> None:
            try:
                stream.write(text)
            except (OSError, ValueError):
                pass
            finally:
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass

        threading.Thread(target=_feed, daemon=True, name="hypnomix-cli-stdin").start()
    if on_process is not None:
        on_process(proc)

    stdout_chunks: list[str] = []
    # only the end of stderr is ever shown (300 characters, or an auth check): a CLI that logs without end must not
    # fill the app's memory during a long turn
    stderr_chunks: "collections.deque[str]" = collections.deque(maxlen=STDERR_LINES)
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
        for t, s in ((t_out, proc.stdout), (t_err, proc.stderr)):
            t.join(timeout=1.0)
            # A reader still inside readline() holds the stream's own lock, and close() would wait on it for as long
            # as some leftover program keeps the pipe open. It is a daemon thread: it is left to end with the pipe.
            if s is not None and not t.is_alive():
                try:
                    s.close()
                except Exception:
                    pass
        if tmp_sys_path is not None:
            try:
                tmp_sys_path.unlink(missing_ok=True)
            except OSError:
                pass
        tmp_cwd.cleanup()
