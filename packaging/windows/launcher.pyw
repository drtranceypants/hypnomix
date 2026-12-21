"""Start menu entry for the Windows install: start the HypnoMix app (if it is not running) and open it.

    pythonw launcher.pyw          start it, then open http://127.0.0.1:8791 in a standalone window
    pythonw launcher.pyw --daw    start it in DAW mode and open http://127.0.0.1:8791/daw/
    pythonw launcher.pyw --stop   stop it (the "Quit HypnoMix" entry, and the uninstaller)
    pythonw launcher.pyw --quiet  start it without opening a window (after an update: the open tab reloads itself)
    pythonw launcher.pyw SONG.ardour   start it in DAW mode and open that session (a double-click on the file in
                                       Explorer: the installer names this launcher as the program for .ardour files)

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
SESSION_EXT = ".ardour"                                 # a session file: hypnomix.iss registers it to this launcher ("%1")
OPEN_TIMEOUT = 300                                      # the engine may take minutes to load a big session before it answers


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


def session_arg(argv):
    """The session file named on the command line, as an absolute path, or None. Explorer passes it as "%1" (a
    double-click on a .ardour file, "Open with", a file dropped on the shortcut). Options (--daw, --quiet, --stop,
    /VERYSILENT) are not files; the first argument that names a .ardour file wins."""
    for a in list(argv)[1:]:
        a = str(a).strip().strip('"').strip()
        if not a or a.startswith("--") or not a.lower().endswith(SESSION_EXT):
            continue
        return os.path.abspath(os.path.expanduser(a))
    return None


def _json_body(raw):
    try:
        data = json.loads((raw or b"").decode("utf-8", "replace") or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _open_request(path, **choice):
    """POST /api/daw/open {path}: (HTTP status, the answer). The answer to a refusal is {"error": why}."""
    headers = _auth_headers({"Content-Type": "application/json", "Origin": ORIGIN})
    body = json.dumps(dict({"path": path}, **choice)).encode("utf-8")
    req = urllib.request.Request(URL + "api/daw/open", data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=OPEN_TIMEOUT) as r:
            return r.status, _json_body(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, _json_body(e.read())
        finally:
            e.close()


def _same_file(a, b):
    try:
        return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))
    except (OSError, ValueError):
        return False


def _session_already_open(path):
    """True when the running engine already has this session open (a second double-click on the same file): the
    window is shown again and nothing is loaded again, so no unsaved work is asked about or lost."""
    try:
        req = urllib.request.Request(URL + "api/daw/state", headers=_auth_headers())
        with urllib.request.urlopen(req, timeout=3) as r:
            data = _json_body(r.read())
    except Exception:
        return False
    return data.get("state") == "running" and bool(data.get("session")) and _same_file(data["session"], path)


def open_session(path):
    """Open a session file in the running app (the Mac app does this in application(_:open:)). True when the session is
    open. When the session that is open has changes that are not saved, the person is asked first (save, don't save,
    cancel); a file that cannot be opened is said in a dialog, with the reason the app gave."""
    name = os.path.basename(path)
    if not os.path.isfile(path):
        message(f"{BRAND} can't open {name}: the file is not there.\n\n{path}")
        return False
    if _session_already_open(path):
        return True
    try:
        code, data = _open_request(path)
        if code == 409 and data.get("error") == "unsaved":
            choice = _ask_yes_no_cancel(f"Save the session that is open before opening {name}?\n\n"
                                        "It has changes that are not saved. If you don't save, they are lost.")
            if choice not in (6, 7):                     # IDYES, IDNO; anything else (Cancel, the dialog closed) opens nothing
                return False
            code, data = _open_request(path, **({"save": True} if choice == 6 else {"discard": True}))
    except Exception as e:
        message(f"{BRAND} could not open {name}: {e}")
        return False
    if code != 200:
        message(f"{BRAND} could not open {name}: {data.get('error') or f'the app answered HTTP {code}'}")
        return False
    if data.get("state") == "failed" or (data.get("state") == "stopped" and data.get("error")):
        message(f"{BRAND} could not open {name}: {data.get('error') or 'the engine did not start'}")
        return False
    return True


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


def start(show=True, daw=None, session=None):
    """Start the app (if it is not running) and open its window. `session`: a .ardour file to open once the app is up
    (always in DAW mode); without the engine there is nothing to open it with, and that is said."""
    if session:
        if _engine_installed():
            daw = True
        else:
            message(f"Opening {os.path.basename(session)} needs the HypnoDAW engine, and this install does not have it.\n\n"
                    "Install HypnoDAW from hypnodaw.bradfieldenterprises.org, then open the file again.")
            session = None
    if daw is None:
        if os.environ.get("HYPNOMIX_DAW") == "0":
            daw = False
        elif os.environ.get("HYPNOMIX_DAW") == "1":
            daw = True
        else:
            daw = _engine_installed()
    target_url = URL + ("daw/" if daw else "")
    if up():
        if session:
            open_session(session)
        if show:
            open_app_window(target_url)
        return
    STATE.mkdir(parents=True, exist_ok=True)
    # A second click while the first start is still loading (the first start takes up to a minute): that copy is still
    # ours and alive, so wait for it. A second server would empty its log, write its own pid over the first one's and
    # then fail on the busy port, and this launcher would say "did not start" while the first copy comes up.
    try:
        earlier = PID.read_text(encoding="utf-8").strip() if PID.exists() else ""
    except OSError:
        earlier = ""
    if earlier and _pid_alive(earlier):
        for _ in range(240):
            if up():
                if session:
                    open_session(session)
                if show:
                    open_app_window(target_url)
                return
            if not _pid_alive(earlier):
                break
            time.sleep(0.25)
        else:
            message(f"{BRAND} is still starting. Wait a moment and open it again.\n\nWhat it said is in\n{LOG}")
            return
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
            if session:
                open_session(session)
            if show:
                open_app_window(target_url)
            return
        if p.poll() is not None:
            break
        time.sleep(0.25)
    message(did_not_start_text())


def did_not_start_text(log=None):
    """The words for the "did not start" box. When the server stopped with a message of its own (port in use, a
    HypnoMix folder it can't write), its last two lines are shown, so nobody has to find and open the log."""
    log = Path(log) if log is not None else LOG
    said = ""
    try:
        lines = [l.strip() for l in log.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
    except OSError:
        lines = []
    tail = lines[-2:]
    if tail and not any(l.startswith(("Traceback", "File ")) or "Error:" in l or "hit a bug" in l for l in lines[-12:]):
        said = "\n".join(tail)[:600]
    if said:
        return f"{BRAND} did not start:\n\n{said}\n\nThe full log is in\n{log}"
    return f"{BRAND} did not start. What it said is in\n{log}\n\nIf another program uses port {PORT}, close it and try again."


if __name__ == "__main__":
    if "--stop" in sys.argv:
        stop(interactive="--force" not in sys.argv and "/VERYSILENT" not in sys.argv)
    else:
        daw_arg = True if "--daw" in sys.argv else (False if "--no-daw" in sys.argv else None)
        start(show="--quiet" not in sys.argv, daw=daw_arg, session=session_arg(sys.argv))
