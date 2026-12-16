"""Start menu entry for the Windows install: start the HypnoMix app (if it is not running) and open it.

    pythonw launcher.pyw          start it, then open http://127.0.0.1:8791 in a standalone window
    pythonw launcher.pyw --daw    start it in DAW mode and open http://127.0.0.1:8791/daw/
    pythonw launcher.pyw --stop   stop it (the "Quit HypnoMix" entry, and the uninstaller)
    pythonw launcher.pyw --quiet  start it without opening a window (after an update: the open tab reloads itself)

The server runs with python.exe in a hidden console, so the programs it calls (ffmpeg) share that console
instead of flashing windows of their own. Its pid is kept in %LOCALAPPDATA%\\Hypnomix\\server.pid."""
import json, os, shutil, subprocess, sys, time, urllib.error, urllib.request, webbrowser
from pathlib import Path

PORT = int(os.environ.get("HYPNOMIX_PORT") or 8791)
URL = f"http://127.0.0.1:{PORT}/"
ORIGIN = f"http://127.0.0.1:{PORT}"
HERE = Path(__file__).resolve().parent                  # the install folder
PY = HERE / "python" / "python.exe"
STATE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Hypnomix"
PID = STATE / "server.pid"
LOG = STATE / "server.log"
# the DAW installer carries the engine in the install folder (hypnomix.iss {app}\engine): its windows say HypnoDAW;
# the plug-in suite's installer says HypnoMix. Folder and file names stay "Hypnomix" in both (upgrades find them).
BRAND = "HypnoDAW" if (HERE / "engine" / "bin" / "hypnomix-engine.exe").is_file() else "HypnoMix"


def _token():
    home = Path(os.environ.get("HYPNOMIX_HOME", str(Path.home() / ".hypnomix"))).expanduser()
    name = "app-token" if PORT == 8791 else f"app-token-{PORT}"
    try:
        return (home / name).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _auth_headers(extra=None):
    headers = dict(extra or {})
    tok = _token()
    if tok:
        headers["X-Hypnomix"] = tok
    return headers


def up():
    try:
        req = urllib.request.Request(URL + "api/state", headers=_auth_headers())
        with urllib.request.urlopen(req, timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


def open_app_window(url):
    """Open HypnoMix in a standalone Edge or Chrome app-mode window on Windows, falling back to the browser."""
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        shutil.which("msedge"),
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        shutil.which("chrome"),
    ]
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for cand in candidates:
        if not cand:
            continue
        exe = Path(cand)
        if exe.is_file():
            try:
                subprocess.Popen([str(exe), f"--app={url}"], **kw)
                return True
            except OSError:
                continue
    return bool(webbrowser.open(url))


def message(text):
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, BRAND, 0x40)


def _ask_yes_no_cancel(text):
    import ctypes
    return ctypes.windll.user32.MessageBoxW(None, text, BRAND, 0x03 | 0x30)


def _pid_is_ours(pid):
    """On Windows, verify PID actually belongs to our bundled python.exe before taskkill (prevents killing unrelated apps after PID reuse)."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(len(buf))
            ok = ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
            if not ok:
                return False
            img = os.path.normcase(os.path.abspath(buf.value))
            want = os.path.normcase(os.path.abspath(str(PY)))
            want_w = os.path.normcase(os.path.abspath(str(HERE / "python" / "pythonw.exe")))
            return img in (want, want_w)
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    except Exception:
        return False


def _pid_alive(pid_str):
    try:
        pid = int(str(pid_str).strip())
    except ValueError:
        return False
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if not h:
                return False
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(h)
            return bool(ok) and code.value == 259 and _pid_is_ours(pid)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _daw_dirty():
    """True / False as the server says; None when it could not be asked (busy, timed out): no answer is not
    "nothing unsaved" (the Mac app asks the same way, macapp/Hypnomix.swift serverIsDirty)."""
    try:
        req = urllib.request.Request(URL + "api/daw/state", headers=_auth_headers())
        with urllib.request.urlopen(req, timeout=3) as r:
            if r.status != 200:
                return None
            data = json.loads(r.read().decode("utf-8") or "{}")
            return data["dirty"] if isinstance(data.get("dirty"), bool) else None
    except urllib.error.HTTPError as e:
        return False if e.code == 404 else None          # an app without the DAW part has no session to lose
    except Exception:
        return None


def _ask_yes_no(text):
    import ctypes
    return ctypes.windll.user32.MessageBoxW(None, text, BRAND, 0x04 | 0x30 | 0x100) == 6   # MB_YESNO, warning, "No" first


def _save_daw():
    headers = _auth_headers({"Content-Type": "application/json", "Origin": ORIGIN})
    req = urllib.request.Request(URL + "api/daw/save", data=b"{}", method="POST", headers=headers)
    with urllib.request.urlopen(req, timeout=15) as r:
        if r.status != 200:
            raise RuntimeError(f"server returned HTTP {r.status}")
        data = json.loads(r.read().decode("utf-8") or "{}")
        if data.get("error"):
            raise RuntimeError(str(data["error"]))


def stop(interactive=True):
    server_up = up()
    dirty = _daw_dirty() if server_up and interactive else False
    if dirty is None and not _ask_yes_no("Could not check for unsaved changes.\n\nThe session did not answer. If it has "
                                         "changes that are not saved, quitting now loses them.\n\nQuit anyway?"):
        return
    if dirty:
        choice = _ask_yes_no_cancel(
            "Save the session before quitting?\n\n"
            "It has changes that are not saved. If you don't save, they are lost."
        )
        if choice == 2:                                  # IDCANCEL
            return
        if choice == 6:                                  # IDYES
            try:
                _save_daw()
            except Exception as e:
                message(f"Could not save the session: {e}\n\n{BRAND} was not closed.")
                return

    if server_up:
        try:
            headers = _auth_headers({"Content-Type": "application/json", "Origin": ORIGIN})
            req = urllib.request.Request(URL + "api/app/shutdown", data=b"{}", method="POST", headers=headers)
            with urllib.request.urlopen(req, timeout=8):
                pass
        except Exception:
            pass

    pid = PID.read_text(encoding="utf-8").strip() if PID.exists() else ""
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if pid:
            if not _pid_alive(pid):
                break
        elif not up():
            break
        time.sleep(0.1)

    if PID.exists():
        pid = PID.read_text(encoding="utf-8").strip()
        if pid and _pid_alive(pid):
            kw = {"capture_output": True}
            if sys.platform == "win32":
                kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], **kw)
        PID.unlink(missing_ok=True)


def _engine_installed():
    env_eng = os.environ.get("HYPNOMIX_ENGINE", "").strip()
    if env_eng and Path(env_eng).is_file():
        return True
    if (HERE / "engine" / "bin" / "hypnomix-engine.exe").is_file() or (HERE / "engine" / "bin" / "hypnomix-engine").is_file():
        return True
    home = Path(os.environ.get("HYPNOMIX_HOME", str(Path.home() / ".hypnomix"))).expanduser() / "engine"
    if home.is_dir():
        for d in home.iterdir():
            if d.name.startswith("."):
                continue
            if (d / "bin" / "hypnomix-engine.exe").is_file() or (d / "bin" / "hypnomix-engine").is_file():
                return True
    return False


def start(show=True, daw=None):
    if daw is None:
        if os.environ.get("HYPNOMIX_DAW") == "0":
            daw = False
        elif os.environ.get("HYPNOMIX_DAW") == "1":
            daw = True
        else:
            daw = _engine_installed()
    target_url = URL + ("daw/" if daw else "")
    if up():
        if show:
            open_app_window(target_url)
        return
    STATE.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PATH"] = str(HERE / "bin") + os.pathsep + env.get("PATH", "")      # the bundled ffmpeg first
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"                                  # files and pipes default to UTF-8, not the Windows code page
    log = open(LOG, "w", encoding="utf-8")
    cmd = [str(PY), "-m", "hypnomix.cli", "app", "--no-open", "--port", str(PORT)]
    if daw:
        cmd.append("--daw")
    elif daw is False:
        cmd.append("--no-daw")
    try:
        p = subprocess.Popen(cmd,
                             cwd=str(STATE), env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    finally:
        log.close()
    PID.write_text(str(p.pid), encoding="utf-8")
    for _ in range(240):                                 # the first start compiles a little: up to a minute
        if up():
            if show:
                open_app_window(target_url)
            return
        if p.poll() is not None:
            break
        time.sleep(0.25)
    message(f"{BRAND} did not start. What it said is in\n{LOG}\n\nIf another program uses port {PORT}, close it and try again.")


if __name__ == "__main__":
    if "--stop" in sys.argv:
        stop(interactive="--force" not in sys.argv and "/VERYSILENT" not in sys.argv)
    else:
        daw_arg = True if "--daw" in sys.argv else (False if "--no-daw" in sys.argv else None)
        start(show="--quiet" not in sys.argv, daw=daw_arg)
