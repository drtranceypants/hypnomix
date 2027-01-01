"""DAW mode: the HypnoDAW engine under the app, and the DAW view on top of it.

  hypnomix app --daw                    open the DAW view first, and start (or find) the engine on the session
                                        it had open last time (daw.json "last"; none: File → New / Open Session)
  hypnomix app --daw --session S.ardour  ... and open that session in it

The engine is HypnoDAW's audio engine (headless) with its MCP surface. The app finds it:

  1. HYPNOMIX_ENGINE (or HYPNOMIX_ENGINE_BIN), or "engine" in daw.json in the HypnoMix home (~/.hypnomix, or HYPNOMIX_HOME): the path of a `hypnomix-engine` program
  2. the add-on (for HypnoMix Standalone): <HypnoMix home>/engine/<the version engine_addon.json names>/bin/hypnomix-engine,
     put there from Setup (hypnomix/app/engine_addon.py: fetched once, on a click, checked against a SHA-256 before it is used)
  3. the bundled engine inside the HypnoMix (DAW) app: Contents/Resources/engine/bin/hypnomix-engine on macOS, or
     <install>/engine/bin/hypnomix-engine.exe on Windows (checked ahead of older add-on versions), or next to Python
  4. for developers only: a source build of the engine, named by HYPNOMIX_ENGINE_SRC (the folder of the checkout;
     hypnomix/engine/engine-dev there, once build/hypnomix/engine/hypnomix-engine is built). Nothing is guessed.

and runs it as `hypnomix-engine --port N [ARGS] -- SESSION_DIR SNAPSHOT` (or `--new -- SESSION_DIR/NAME NAME` for a
new session; after the `--` a name can never be taken for an option) on a free port N, so it never collides with a
HypnoDAW window on 4820, in a minimal environment (none of the app's own keys or tokens) and with the session's
folder as its working folder. ARGS: HYPNOMIX_ENGINE_ARGS, or
"args" in daw.json (e.g. `-b "None (Dummy)"` with no audio interface). Without a `-b` there, the engine uses CoreAudio
(on a Mac); if it cannot start any audio device, the supervisor starts it once more on the Dummy backend (no sound:
the session, edits, peaks and exports all work) and says so in plain words (`notice`); Restart tries the device
again. The engine prints
`HYPNOMIX-ENGINE READY port=N ...` once its MCP surface answers at http://127.0.0.1:N/mcp, or
`HYPNOMIX-ENGINE ERROR <message>` and stops. Only whole lines of that form, on the engine's standard output, count
(its log, on standard error, is only kept for the engine panel), and the port must be the one it was given. A
start that is not ready within READY_TIMEOUT seconds is stopped and reported (state "failed"); one already on the
Dummy backend (where no audio device can be what hangs) gets READY_TIMEOUT * SLOW_START_FACTOR while it runs, and the
log says each minute that it is still starting. The supervisor keeps
it running: if it stops without being asked
(a crash, or exit status 3: the audio engine halted), it is started again on the same session, at most 3 times a
minute. An ERROR before READY (no such session, the port is taken, bad arguments) is reported and not retried.
Stopping it is SIGTERM: it saves nothing unless the session was saved (the DAW view's Save, or MCP session_save).

Unsaved work. Every changing tool call that goes through the app (from the page or from the Assistant) marks the
session dirty, every successful session_save clears it (a call is changing unless its tool is on READ_ONLY_TOOLS: an
unknown tool counts as changing), and a new or newly opened session starts clean. `GET /api/daw/state` carries
`dirty`; `POST /api/daw/save` saves through the engine and answers {ok, dirty}; stop, restart, open and new answer
HTTP 409 {"error": "unsaved", "dirty": true} while dirty, unless the body says "discard": true (go on without
saving) or "save": true (save, then go on). `dirty()` and `save()` are the same for the updater and the native app.
A change that reaches the engine WITHOUT the app (`hypnomix tidy|order|duck --engine`, `loops|variations --cues`, a
script on the engine's port) counts too: the engine keeps its own unsaved flag (Session::dirty(), the "dirty" of its
read-only session_list_snapshots), and the app reads it, before every stop, restart, open, new and `dirty()` and for
`GET /api/daw/state` (one reading shared by all of them, at most every ENGINE_DIRTY_TTL seconds). Unsaved is the app's count OR the engine's flag;
a save clears both. An engine that does not answer keeps the last answer it gave.
One program is started, stopped or replaced at a time: a second request meanwhile is answered "busy" (409).

Until the engine program exists, the app **attaches** to a HypnoDAW window that is already running
with its MCP surface on (http://127.0.0.1:4820/mcp, HYPNOMIX_ENGINE_URL to change it). Attached, the app never
stops or restarts that window, and opening a session is done in its own window.

The browser talks to the engine only through the app (POST /mcp, same origin, the page's token), and the
Assistant uses the engine's own tools through the same path, asking before anything that changes the session.
"""
import concurrent.futures, contextlib, errno, filecmp, hashlib, http.client, io, json, math, os, re, secrets, select, shlex, shutil, signal, socket, stat, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.core import loopback, netpath, tools
_ORIG_LOOPBACK_URLOPEN = loopback.urlopen
from . import daw_audio
from . import daw_midi_clip_length as MCL

READY = re.compile(r"^HYPNOMIX-ENGINE READY port=(\d+)(?: .*)?$")       # whole lines only, from the engine's stdout
ERROR = re.compile(r"^HYPNOMIX-ENGINE ERROR (.*)$")
LOST_NOTICE = ("The engine stopped and was started again: the changes you made since your last save were lost. "
               "Save the session (Ctrl/Cmd+S) as you go.")
ATTACH_URL = "http://127.0.0.1:4820/mcp"
NAME = "hypnomix-engine.exe" if sys.platform == "win32" else "hypnomix-engine"
MAX_RESTARTS = 3                 # within RESTART_WINDOW seconds; then it stays stopped and says why
RESTART_WINDOW = 60.0
READY_TIMEOUT = 120.0            # a big session can take a while to load
SLOW_START_FACTOR = 2.5          # on the Dummy backend no audio device can hang, so a slow start is a busy computer or a
                                 # big session: it is given READY_TIMEOUT * this (5 minutes) while it runs
RPC_TIMEOUT = 8.0
FAST_RPC_TIMEOUT = 4.5
FAST_RPC_TOOLS = frozenset({
    "meters_get", "transport_get_state", "export_status", "link_get_state",
    "engine_get_latency", "midi_monitor_get", "midi_capture_status",
    "plugin_scan_status",
})
# Tools the engine itself waits on for up to 30 s (its UI-thread hand-off), and the ones that first let queued changes
# settle for up to 10 s: the app waits a little longer than the engine, so it never reports a failure for work that
# then completes (and a retry never does it twice).
SLOW_TOOL_TIMEOUT = 35.0
SLOW_EXPORT_TIMEOUT = 45.0     # 10 s of settling + the 30 s wait
SLOW_TOOLS = {
    "track_remove": SLOW_TOOL_TIMEOUT, "plugin_remove": SLOW_TOOL_TIMEOUT, "comp_range": SLOW_TOOL_TIMEOUT,
    "group_create": SLOW_TOOL_TIMEOUT, "group_add": SLOW_TOOL_TIMEOUT, "group_remove": SLOW_TOOL_TIMEOUT,
    "group_delete": SLOW_TOOL_TIMEOUT, "cue_record_stop": SLOW_TOOL_TIMEOUT,
    "session_export_mix": SLOW_EXPORT_TIMEOUT, "stems_export": SLOW_EXPORT_TIMEOUT, "track_bounce": SLOW_EXPORT_TIMEOUT,
    "track_freeze": SLOW_EXPORT_TIMEOUT,
}
AUTOSAVE_TOOLS = ("session_autosave", "session_quick_snapshot")   # tried in this order, once per engine connection
ENGINE_DIRTY_TTL = 2.0         # how old the engine's own unsaved flag may be (the page polls GET /api/daw/state; Stop and quit read it too)
ENGINE_DIRTY_TIMEOUT = 3.0     # how long a look at it may take (an engine busy exporting keeps the last answer)

_PERM_ERRNOS = frozenset(e for e in (errno.EACCES, errno.EPERM, getattr(errno, "EROFS", None)) if e is not None)
_SPACE_ERRNOS = frozenset(e for e in (errno.ENOSPC, getattr(errno, "EDQUOT", None)) if e is not None)


def _is_permission_disk_error(exc):
    if isinstance(exc, PermissionError):
        return True
    if getattr(exc, "errno", None) in _PERM_ERRNOS:
        return True
    if getattr(exc, "winerror", None) in (5, 19):
        return True
    if getattr(exc.__class__, "__name__", "") == "LibsndfileError":
        msg = str(exc or "").lower()
        return any(t in msg for t in ("permission denied", "read-only", "read only", "access is denied"))
    return False


def _is_space_disk_error(exc):
    if getattr(exc, "errno", None) in _SPACE_ERRNOS:
        return True
    if getattr(exc, "winerror", None) in (39, 112):
        return True
    if getattr(exc.__class__, "__name__", "") == "LibsndfileError":
        msg = str(exc or "").lower()
        return any(t in msg for t in ("no space", "disk full"))
    return False


def _disk_error_response(exc, action, default_code=500, extra=None):
    """Map PermissionError/EROFS/ENOSPC to clean HTTP 403/507 plain-English errors."""
    detail = getattr(exc, "strerror", None) or str(exc) or type(exc).__name__
    if _is_permission_disk_error(exc):
        code = 403
        msg = f"Cannot {action}: the folder or file is read-only or permission was denied ({detail})."
    elif _is_space_disk_error(exc):
        code = 507
        msg = f"Cannot {action}: there is no free space left on the disk ({detail})."
    else:
        code = default_code
        msg = f"Could not {action}: {detail}"
    payload = {"error": msg}
    if isinstance(extra, dict):
        payload = {**extra, **payload}
    return code, payload


def _norm_session_key(path):
    """Normalize a session file path for cache keys and cross-platform equality checks."""
    if not path:
        return ""
    p = Path(str(path)).expanduser()
    try:
        p = p.resolve()
    except OSError:
        p = p.absolute()
    return os.path.normcase(str(p))


def _probe_dir_writable(folder_p):
    """Verify actual write+unlink permission inside an existing folder (raises PermissionError/OSError if read-only)."""
    fd, tmp_name = tempfile.mkstemp(prefix=".hx-probe-", suffix=".tmp", dir=str(folder_p))
    os.close(fd)
    try:
        os.unlink(tmp_name)
    except OSError:
        pass


def cannot_write_why(folder, need=0):
    """Why nothing can be written into the song's folder just now, in words for the person, or "" when it can be."""
    try:
        _probe_dir_writable(folder)
        if shutil.disk_usage(folder).free < max(48 << 20, need):
            return "The disk your song is on is full. Free some space, then try again. Keep HypnoDAW open until then."
    except OSError as e:
        if _is_space_disk_error(e):
            return "The disk your song is on is full. Free some space, then try again. Keep HypnoDAW open until then."
        if isinstance(e, FileNotFoundError):
            return "The folder of your song is not there any more. If it is on another disk, connect it again."
        if _is_permission_disk_error(e):
            return f"The folder of your song is read-only: {folder}. Allow changes there, or use Save As."
    return ""


_WRITES_SONG = ("session_save", "session_save_as", "session_save_snapshot", "session_import_audio")
_VAGUE = re.compile(r"Failed to save session state|Import failed for every file(?: \(unreadable or unsupported audio\))?")


def _say_write_error(payload, raw, session):
    """The engine says "Failed to save session state", and "unreadable or unsupported audio" for good files, when the disk
    is full or read-only: the reason goes there instead."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw or "")
    if not session or not _VAGUE.search(text) or not any(_calls_tool(payload, t) for t in _WRITES_SONG):
        return raw
    need = 0                                       # an import needs room for its WAVs: twice the files, at least
    with contextlib.suppress(OSError, ValueError, TypeError, KeyError, AttributeError):
        msg = json.loads(payload) if isinstance(payload, (bytes, bytearray, str)) else payload
        need = 2 * sum(os.path.getsize(p) for p in msg["params"]["arguments"].get("paths") or [])
    why = cannot_write_why(Path(session).parent, need)
    return _VAGUE.sub(lambda _m: json.dumps(why)[1:-1], text).encode() if why else raw


def _file_state(path):
    """((date, size), what is in it) of a file, or None when it cannot be read."""
    try:
        with open(path, "rb") as fh:
            st = os.fstat(fh.fileno())
            return (st.st_mtime_ns, st.st_size), hashlib.sha256(fh.read()).digest()
    except (OSError, TypeError, ValueError):
        return None


def conf_path():
    """daw.json in the HypnoMix home (HYPNOMIX_HOME, read now so a test or a second copy has its own)."""
    return Path(os.environ.get("HYPNOMIX_HOME") or "~/.hypnomix").expanduser() / "daw.json"


import copy
_CONF_LOCK = threading.Lock()
_CONF_CACHE = {"key": None, "data": {}}


def _conf():
    p = conf_path()
    try:
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        key = (str(p), -1, -1)
    with _CONF_LOCK:
        if _CONF_CACHE["key"] == key:
            return copy.deepcopy(_CONF_CACHE["data"])
    from hypnomix.core import atomic
    c = atomic.load_json(p, {}, warn=False)
    data = c if isinstance(c, dict) else {}
    with _CONF_LOCK:
        _CONF_CACHE["key"] = key
        _CONF_CACHE["data"] = copy.deepcopy(data)
    return data


def candidates():
    """Where the engine program is looked for, in order."""
    out = []
    env = os.environ.get("HYPNOMIX_ENGINE") or os.environ.get("HYPNOMIX_ENGINE_BIN") or _conf().get("engine")
    if isinstance(env, str) and env.strip():            # a hand-edited daw.json with "engine": 5 or [..] used to raise here,
        out.append(Path(env.strip()).expanduser())     # on every engine lookup, status and shutdown; it is ignored now
    add_cur, add_old, bundled = None, None, None
    try:
        from hypnomix.app import engine_addon
        add = engine_addon.find()                        # the version this app names (else the newest other one, kept until the new one ran)
        cur = engine_addon.target_version()
        if add:
            if cur and add == engine_addon.program(cur):
                add_cur = add
            else:
                add_old = add
        bundled = engine_addon.bundled_binary(check_os=True)
        incompatible_bundled = engine_addon._bundled_arm64_incompatible_with_os()
    except Exception:
        incompatible_bundled = False
    if add_cur:
        out.append(add_cur)
    exe = Path(sys.executable).resolve()
    contents = app_contents()
    if bundled:
        out.append(bundled)
    elif contents and not incompatible_bundled:          # inside Hypnomix.app: …/Contents/Resources/python/bin/python3
        out.append(contents / "Resources" / "engine" / "bin" / NAME)
    elif not contents:                                   # Windows DAW install (<app>/engine/bin/hypnomix-engine.exe) or venv
        if exe.parent.name.lower() == "python" and (exe.parent.parent / "launcher.pyw").is_file():
            out.append(exe.parent.parent / "engine" / "bin" / NAME)
        out.append(exe.parent / NAME)
    if add_old:
        out.append(add_old)
    src = os.environ.get("HYPNOMIX_ENGINE_SRC")                          # a developer's source build: run it with its env script
    if src:
        out.append(Path(src).expanduser() / "hypnomix" / "engine" / "engine-dev")
    return out


def app_contents():
    """The Contents folder of the Hypnomix.app this Python runs in, or None (a source checkout)."""
    for p in Path(sys.executable).resolve().parents:
        if p.name == "Contents" and p.parent.suffix == ".app":
            return p
    return None


# The engine's own words when it cannot start an audio device (hypnomix_engine.cc start_backend): then the supervisor
# tries the Dummy backend once, unless the arguments chose a backend themselves.
NO_AUDIO = re.compile(r"cannot (use backend|start the audio engine|use device|use input device|use output device|"
                      r"set sample rate|set buffer size)|^no backend", re.I)
DUMMY = "None (Dummy)"


def chose_backend(args):
    return any(a in ("-b", "--backend") or a.startswith("--backend=") or (a.startswith("-b") and len(a) > 2) for a in args)


def backend_in_args(args):
    """The audio backend an engine's arguments choose (`--backend X`, `--backend=X`, `-b X`, `-bX`), or None. What follows a
    bare `--` is a session and snapshot name, never an option (a session may be called "None (Dummy)")."""
    args = [str(a) for a in args]
    if "--" in args:
        args = args[:args.index("--")]
    found = None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-b", "--backend"):
            if i + 1 < len(args):
                found = args[i + 1]
            i += 1
        elif a.startswith("--backend="):
            found = a[len("--backend="):]
        elif a.startswith("-b") and len(a) > 2 and not a.startswith("--"):
            found = a[2:]
        i += 1
    return found


def _chose(args, *opts):
    return any(a in opts or any(a.startswith(o + "=") for o in opts if o.startswith("--")) for a in args)


def without_devices(args):
    """The arguments without the device choices (-d, --input-device, --output-device): the Dummy backend has none."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in ("-d", "--device", "--input-device", "--output-device"):
            skip = True
        elif not any(a.startswith(o + "=") for o in ("--device", "--input-device", "--output-device")):
            out.append(a)
    return out


_MISSING_DEV_RE = re.compile(
    r'no\s+(output|input)\s+device\s+named\s+"([^"]+)"\s*\(available:\s*([^)]+)\)',
    re.I,
)
_SAMPLE_RATE_ERR_RE = re.compile(
    r"sample\s*rate|failed to set samplerate|cannot set sample rate|buffer\s*frame\s*size",
    re.I,
)
_VIRTUAL_DEV_RE = re.compile(r"loopback|virtual|aggregate|multi-output|2ch|16ch|64ch", re.I)
_PREF_OUT_RE = re.compile(r"speaker|headphone|built-?in|internal|line\s*out|external", re.I)


def _parse_missing_device_error(err):
    """Parse engine error `no (output|input) device named "X" (available: "A", "B", ...)`."""
    m = _MISSING_DEV_RE.search(str(err or ""))
    if not m:
        return None
    kind = m.group(1).lower()
    missing = m.group(2)
    avail = re.findall(r'"([^"]+)"', m.group(3))
    return kind, missing, avail


def _pick_fallback_output(available):
    """Pick the best real output device from an engine `(available: ...)` list."""
    cands = [d for d in (available or ()) if d and d.strip().lower() != "none"]
    if not cands:
        return ""
    for d in cands:
        if _PREF_OUT_RE.search(d) and not _VIRTUAL_DEV_RE.search(d):
            return d
    for d in cands:
        if not _VIRTUAL_DEV_RE.search(d):
            return d
    return cands[0]


def _extract_opt_value(argv, flag):
    """Return the value passed for `flag` in argv, or None."""
    for i, a in enumerate(argv):
        if a == flag and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(flag + "="):
            return a.split("=", 1)[1]
    return None


def _replace_device_arg(argv, flag, value):
    """Replace `--output-device` / `--input-device` in argv (or append it if absent)."""
    out = []
    i = 0
    replaced = False
    while i < len(argv):
        a = argv[i]
        if a == flag:
            if not replaced:
                out += [flag, value]
                replaced = True
            i += 2
        elif a.startswith(flag + "="):
            if not replaced:
                out += [flag, value]
                replaced = True
            i += 1
        else:
            out.append(a)
            i += 1
    if not replaced:
        out += [flag, value]
    return out


def default_output(refresh=False):
    """The Mac's default output device (System Settings → Sound → Output), or "" when it can't be read.
    Uses fast native CoreAudio ctypes (~5 ms) with ``system_profiler`` fallback so engine startup never stalls."""
    if sys.platform != "darwin":
        return ""
    try:
        for dev in daw_audio.list_system_audio_devices(refresh=refresh):
            if dev.get("default_output") and dev.get("name"):
                return str(dev["name"])
    except Exception:
        pass
    try:
        r = subprocess.run(["/usr/sbin/system_profiler", "SPAudioDataType", "-json"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=15, stdin=subprocess.DEVNULL)
        for group in json.loads(r.stdout or "{}").get("SPAudioDataType", []):
            for dev in group.get("_items", []):
                if dev.get("coreaudio_default_audio_output_device") == "spaudio_yes" and dev.get("_name"):
                    return str(dev["_name"])
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        pass
    return ""


def audio_args(args):
    """What the supervisor adds for the default CoreAudio backend when the arguments don't say: the Mac's default
    output, and no input device. With no input the engine never asks for the microphone (macOS holds the engine's
    start until someone answers that question); to record, choose one in "args" (`--input-device NAME`)."""
    if sys.platform != "darwin" or chose_backend(args) or _chose(args, "-d", "--device"):
        return []
    out = []
    if not _chose(args, "--output-device"):
        dev = default_output()
        out += ["--output-device", dev] if dev else []
    if not _chose(args, "--input-device"):
        out += ["--input-device", "None"]
    return out


def find_engine():
    for c in candidates():
        if c.name == "engine-dev" and not (c.parents[2] / "build" / "hypnomix" / "engine" / NAME).is_file():
            continue                                                    # the script is there, the build is not
        if c.is_file() and os.access(c, os.X_OK):
            return c
    return None


RECENT_MAX = 20
_ABLETON_BACKUP_RE = re.compile(r"\[\d{4}-\d{2}-\d{2}\s+\d{6}\]\.als$", re.I)
_DISCOVER_SKIP_DIRS = {
    "backup", "backups", "session file backups", "library", "node_modules", ".git", ".venv", "__pycache__",
    "ableton factory packs", "factory packs", "core library", "user library",
    "peaks", "interchange", "trash", "auto_scenes",
}
_DAW_PROJECT_SPECS = {
    ".als": (".als Set", True, False),
    ".logicx": (".logicx Project", True, False),
    ".band": (".band Project", True, False),
    ".ptx": (".ptx Session", True, False),
    ".ptf": (".ptf Session", True, False),
    ".pts": (".pts Session", True, False),
    ".rpp": (".rpp Project", True, False),
    ".dawproject": (".dawproject File", True, False),
    ".aaf": (".aaf Export", True, False),
    ".flp": (".flp Project", False, False),
    ".cpr": (".cpr Project", False, False),
    ".npr": (".npr Project", False, False),
    ".bwproject": (".bwproject Set", False, False),
    ".song": (".song Project", False, False),
    ".reason": (".reason Project", False, False),
    ".ardour": ("HypnoDAW", False, True),
}
_DAW_PACKAGE_EXTS = {".logicx", ".band"}
_DAW_DEDICATED_FOLDER_EXTS = {
    ".als", ".rpp", ".ptx", ".ptf", ".pts", ".flp", ".cpr", ".npr", ".song", ".bwproject", ".ardour",
}
_DISCOVER_EXTS = {ext for ext, (_, imp, _) in _DAW_PROJECT_SPECS.items() if imp}
EXTERNAL_COPY_CAP_BYTES = 250 * 1024 * 1024


def default_sessions_dir():
    """Default folder where new HypnoDAW sessions live (~/Music/HypnoMix)."""
    return Path("~/Music/HypnoMix").expanduser()


def external_projects_dir():
    """Folder where linked or copied external DAW projects live."""
    if os.environ.get("HYPNOMIX_HOME"):
        return Path(os.environ["HYPNOMIX_HOME"]).expanduser() / "external_projects"
    return default_sessions_dir() / "External Projects"


def external_projects_file():
    """JSON registry of External Projects inside the HypnoMix config folder."""
    return conf_path().parent / "external-projects.json"


def _shared_top_dirs():
    h = Path.home()
    cands = [
        h,
        h / "Music",
        h / "Desktop",
        h / "Documents",
        h / "Downloads",
        Path("/tmp"),
        Path(tempfile.gettempdir()),
        default_sessions_dir(),
        external_projects_dir(),
    ]
    out = set()
    for c in cands:
        try:
            out.add(c.expanduser().resolve(strict=False))
        except OSError:
            pass
    return out


def _project_audio_folder(p_obj):
    """Dedicated folder containing audio stems/recordings for `p_obj`, or None if `p_obj` sits in a shared top folder."""
    suf = p_obj.suffix.lower()
    if suf in _DAW_PACKAGE_EXTS and p_obj.is_dir():
        return p_obj
    if suf in _DAW_DEDICATED_FOLDER_EXTS:
        parent = p_obj.parent
        try:
            pres = parent.resolve(strict=False)
        except OSError:
            return None
        if pres in _shared_top_dirs() or parent.parent == parent:
            return None
        return parent
    return None


def _is_autosave_or_backup(path_obj):
    name = path_obj.name.lower()
    return name.endswith(".autosave.ardour") or name.endswith(".pre-recover.ardour") or name.endswith(".bak.ardour")


def last_session():
    """The session the engine last opened (daw.json "last"), if it is still there."""
    p = _conf().get("last")
    try:
        return snapshot(p) if isinstance(p, str) and p else None
    except ValueError:
        return None


def _opened_at(raw):
    """A recent-list time from daw.json as seconds, 0.0 when it is missing or not a number: a hand-edited or damaged
    file must neither stop a session opening nor take the Start screen down."""
    try:
        v = float(raw or 0.0)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return v if math.isfinite(v) and v > 0 else 0.0


def remember(path):
    """Keep the open session in daw.json ("last" and MRU "recent"), so the next start of the app opens it again."""
    from hypnomix.core import atomic
    try:
        raw = str(path)
        p_obj = Path(raw).expanduser()
        if _is_autosave_or_backup(p_obj):
            return
        try:
            resolved = str(p_obj.resolve())
        except OSError:
            resolved = str(p_obj.absolute())
        c = _conf()
        now = time.time()
        recent_in = c.get("recent") if isinstance(c.get("recent"), list) else []
        cleaned = [{"path": str(p_obj.absolute()), "name": p_obj.stem, "opened_at": now}]
        seen = {resolved}
        for item in recent_in:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                continue
            ip = Path(item["path"]).expanduser()
            if _is_autosave_or_backup(ip):
                continue
            try:
                ir = str(ip.resolve())
            except OSError:
                ir = str(ip.absolute())
            if ir in seen:
                continue
            seen.add(ir)
            cleaned.append({
                "path": item["path"],
                "name": str(item.get("name") or ip.stem),
                "opened_at": _opened_at(item.get("opened_at")),
            })
            if len(cleaned) >= RECENT_MAX:
                break
        c["last"] = raw
        c["recent"] = cleaned
        conf_path().parent.mkdir(parents=True, exist_ok=True)
        atomic.write_json(conf_path(), c)
        _invalidate_recent_cache()
    except OSError:
        pass


def _scan_projects_tree(roots, specs, max_depth=4, limit=60, budget_sec=0.8, skip_default_sessions=True, skip_external_dir=True):
    deadline = time.monotonic() + float(budget_sec)
    found = []
    seen = set()
    try:
        def_sess_res = default_sessions_dir().resolve(strict=False) if skip_default_sessions else None
    except OSError:
        def_sess_res = None
    try:
        ext_dir_res = external_projects_dir().resolve(strict=False) if skip_external_dir else None
    except OSError:
        ext_dir_res = None

    def _record_entry(p, suf, mtime):
        spec = specs.get(suf)
        if not spec:
            return
        daw_name, importable, openable = spec
        try:
            rp_obj = p.resolve()
        except OSError:
            return
        if suf == ".ardour":
            if _is_autosave_or_backup(p):
                return
            if def_sess_res is not None and (rp_obj == def_sess_res or def_sess_res in rp_obj.parents):
                return
        rp = str(rp_obj)
        if rp in seen:
            return
        seen.add(rp)
        af = _project_audio_folder(p)
        found.append({
            "path": str(p),
            "name": p.stem,
            "ext": suf,
            "folder": str(p.parent),
            "mtime": float(mtime),
            "daw": daw_name,
            "importable": bool(importable),
            "openable": bool(openable),
            "audio_folder": str(af) if af else "",
        })

    def walk(dir_path, depth, in_ableton_lib=False):
        if len(found) >= limit or time.monotonic() > deadline or depth > max_depth:
            return
        if ext_dir_res is not None:
            try:
                if dir_path.resolve(strict=False) == ext_dir_res:
                    return
            except OSError:
                pass
        try:
            with os.scandir(dir_path) as it:
                entries = list(it)
        except OSError:
            return
        for ent in entries:
            if len(found) >= limit or time.monotonic() > deadline:
                return
            name = ent.name
            if not name or name.startswith(".") or ent.is_symlink():
                continue
            low = name.lower()
            if low in _DISCOVER_SKIP_DIRS:
                continue
            if in_ableton_lib and low in ("factory packs", "core library", "user library"):
                continue
            p = Path(ent.path)
            suf = p.suffix.lower()
            try:
                if suf in _DAW_PACKAGE_EXTS and ent.is_dir(follow_symlinks=False):
                    if suf in specs:
                        st = ent.stat(follow_symlinks=False)
                        _record_entry(p, suf, st.st_mtime)
                    continue
                if ent.is_dir(follow_symlinks=False):
                    walk(p, depth + 1, in_ableton_lib or low == "ableton")
                elif suf in specs and ent.is_file(follow_symlinks=False):
                    if suf == ".als" and _ABLETON_BACKUP_RE.search(name):
                        continue
                    st = ent.stat(follow_symlinks=False)
                    _record_entry(p, suf, st.st_mtime)
            except OSError:
                continue

    for r in roots:
        try:
            if not r.exists():
                continue
            rsuf = r.suffix.lower()
            if rsuf in specs and ((rsuf in _DAW_PACKAGE_EXTS and r.is_dir()) or r.is_file()):
                _record_entry(r, rsuf, r.stat().st_mtime)
            elif r.is_dir():
                walk(r, 0, r.name.lower() == "ableton")
        except OSError:
            continue
    found.sort(key=lambda x: x["mtime"], reverse=True)
    return found[:limit]


def discover_imports(limit=60, budget_sec=0.8):
    """Safely scan ~/Music, ~/Desktop and ~/Documents (depth <= 4) for importable DAW projects."""
    roots = [Path("~/Music").expanduser(), Path("~/Desktop").expanduser(), Path("~/Documents").expanduser()]
    imp_specs = {ext: spec for ext, spec in _DAW_PROJECT_SPECS.items() if spec[1]}
    return _scan_projects_tree(roots, imp_specs, max_depth=4, limit=limit, budget_sec=budget_sec)


def scan_daw_projects(custom_folder=None, limit=250, budget_sec=3.0, include_studio=False):
    """Scan a custom folder or ~/Music, ~/Desktop, ~/Documents and ~/Downloads (depth <= 5) for all major DAW projects."""
    skip_default = not bool(include_studio)
    if custom_folder is not None and str(custom_folder).strip():
        raw = str(custom_folder).strip()
        _fits(raw)
        cf = Path(raw).expanduser()
        if not cf.exists():
            raise ValueError(f"folder not found: {raw}")
        roots = [cf]
        try:
            ext_res = external_projects_dir().resolve(strict=False)
            cf_res = cf.resolve(strict=False)
            skip_ext = not (cf_res == ext_res or ext_res in cf_res.parents)
        except OSError:
            skip_ext = True
        return _scan_projects_tree(roots, _DAW_PROJECT_SPECS, max_depth=5, limit=limit, budget_sec=budget_sec,
                                   skip_default_sessions=skip_default, skip_external_dir=skip_ext)
    roots = [
        Path("~/Music").expanduser(),
        Path("~/Desktop").expanduser(),
        Path("~/Documents").expanduser(),
        Path("~/Downloads").expanduser(),
    ]
    if include_studio:
        ds = default_sessions_dir()
        if ds not in roots:
            roots.insert(0, ds)
    return _scan_projects_tree(roots, _DAW_PROJECT_SPECS, max_depth=5, limit=limit, budget_sec=budget_sec,
                               skip_default_sessions=skip_default)


def _next_session_name(folder, base="Untitled"):
    """Pick the first unused session folder name under folder (Untitled, Untitled 2, ...)."""
    clean = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", str(base or "Untitled")).strip().lstrip("-.") or "Untitled"
    d = Path(str(folder)).expanduser().absolute()
    if not (d / clean).exists():
        return clean
    for n in range(2, 10000):
        cand = f"{clean} {n}"
        if not (d / cand).exists():
            return cand
    return f"{clean} {int(time.time())}"


def _is_broad_user_root(p):
    """True when p is a top-level user or filesystem directory that should never be recursively crawled for .ardour files."""
    try:
        rp = p.expanduser().resolve(strict=False)
    except OSError:
        return True
    if rp == rp.parent:
        return True
    try:
        home = Path.home().resolve(strict=False)
    except OSError:
        return False
    if rp == home:
        return True
    if rp.parent == home and rp.name.lower() in (
        "desktop", "documents", "downloads", "music", "movies", "pictures", "library", "public", "applications",
    ):
        return True
    return False


_BUNDLE_SKIP_EXTS = (".app", ".photoslibrary", ".musiclibrary", ".logicx", ".band", ".pkg", ".framework", ".xcodeproj", ".xcworkspace")

_RECENT_API_CACHE = {"key": None, "ts": 0.0, "payload": None}
_RECENT_API_CACHE_TTL = 15.0


def _invalidate_recent_cache():
    _RECENT_API_CACHE["key"] = None
    _RECENT_API_CACHE["ts"] = 0.0
    _RECENT_API_CACHE["payload"] = None


def recent_sessions(limit=20, include_discovered_imports=None, budget_sec=0.4):
    """Combine daw.json MRU sessions + discovered *.ardour sets under ~/Music/HypnoMix and known session folders."""
    c = _conf()
    cur_resolved = None
    if ENGINE.session:
        try:
            cur_resolved = str(Path(ENGINE.session).expanduser().resolve())
        except OSError:
            cur_resolved = str(Path(ENGINE.session).expanduser().absolute())

    entries = []
    seen = set()

    def add_ardour(p_obj, opened_at=0.0):
        if _is_autosave_or_backup(p_obj) or not p_obj.is_file():
            return
        try:
            rp = str(p_obj.resolve())
        except OSError:
            rp = str(p_obj.absolute())
        if rp in seen:
            return
        seen.add(rp)
        try:
            mt = float(p_obj.stat().st_mtime)
        except OSError:
            mt = 0.0
        entries.append({
            "path": str(p_obj),
            "name": p_obj.stem,
            "folder": str(p_obj.parent),
            "opened_at": float(opened_at or 0.0),
            "mtime": mt,
            "current": bool(cur_resolved and rp == cur_resolved),
        })

    recent_raw = c.get("recent") if isinstance(c.get("recent"), list) else []
    for item in recent_raw:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not item["path"].strip():
            continue
        p_obj = Path(item["path"]).expanduser()
        if p_obj.is_file():
            add_ardour(p_obj, opened_at=_opened_at(item.get("opened_at")))

    last_raw = c.get("last")
    if isinstance(last_raw, str) and last_raw:
        lp = Path(last_raw).expanduser()
        if lp.is_file():
            add_ardour(lp, opened_at=0.1)

    scan_roots = [default_sessions_dir()]
    hm_env = os.environ.get("HYPNOMIX_HOME")
    if hm_env:
        scan_roots.append(Path(hm_env).expanduser() / "sessions")
    for e in list(entries):
        parent = Path(e["folder"]).parent
        if not _is_broad_user_root(parent):
            scan_roots.append(parent)
    if include_discovered_imports:
        for imp in include_discovered_imports[:20]:
            try:
                imp_dir = Path(imp["folder"])
                if not _is_broad_user_root(imp_dir):
                    scan_roots.append(imp_dir)
                imp_parent = imp_dir.parent
                if not _is_broad_user_root(imp_parent):
                    scan_roots.append(imp_parent)
            except Exception:
                pass

    scanned_dirs = set()
    deadline = time.monotonic() + max(0.05, float(budget_sec or 0.4))

    def scan_ardour_dir(d, depth):
        if depth > 2 or time.monotonic() > deadline or not d.is_dir():
            return
        try:
            rd = str(d.resolve())
        except OSError:
            return
        if rd in scanned_dirs:
            return
        scanned_dirs.add(rd)
        try:
            with os.scandir(d) as it:
                kids = list(it)
        except OSError:
            return
        ardours = []
        subdirs = []
        for ent in kids:
            if time.monotonic() > deadline:
                break
            if ent.name.startswith("."):
                continue
            kp = Path(ent.path)
            lname = ent.name.lower()
            try:
                if ent.is_file(follow_symlinks=False) and kp.suffix.lower() == ".ardour" and not _is_autosave_or_backup(kp):
                    ardours.append(kp)
                elif (
                    ent.is_dir(follow_symlinks=False)
                    and lname not in ("backup", "peaks", "interchange", "export", "dead", "auto_scenes")
                    and lname not in _DISCOVER_SKIP_DIRS
                    and not lname.endswith(_BUNDLE_SKIP_EXTS)
                ):
                    subdirs.append(kp)
            except OSError:
                continue
        if ardours:
            primary = next((a for a in ardours if a.stem == d.name), None)
            if primary is None:
                ardours.sort(key=lambda p: _stat_mtime_ns_safe(p), reverse=True)   # a file removed meanwhile sorts last
                primary = ardours[0]
            add_ardour(primary, opened_at=0.0)
        for sd in subdirs:
            if time.monotonic() > deadline:
                break
            scan_ardour_dir(sd, depth + 1)

    for root_dir in scan_roots:
        if time.monotonic() > deadline:
            break
        scan_ardour_dir(root_dir, 0)

    for e in entries:
        ts = max(float(e.get("opened_at") or 0.0), float(e.get("mtime") or 0.0))
        e["time_label"] = _format_12h_time(ts) if ts > 0 else ""

    entries.sort(
        key=lambda x: (
            1 if x.get("current") else 0,
            max(float(x.get("opened_at") or 0.0), float(x.get("mtime") or 0.0)),
        ),
        reverse=True,
    )
    return entries[:limit]


def _format_12h_time(ts):
    """Format epoch seconds in 12-hour regular time (e.g., '12:49 AM' or 'Dec 12, 11:30 PM')."""
    if not ts or ts <= 0:
        return ""
    try:
        dt = time.localtime(float(ts))
        now = time.localtime()
        h12 = dt.tm_hour % 12 or 12
        ampm = "AM" if dt.tm_hour < 12 else "PM"
        hm = f"{h12}:{dt.tm_min:02d} {ampm}"
        if (dt.tm_year, dt.tm_mon, dt.tm_mday) == (now.tm_year, now.tm_mon, now.tm_mday):
            return hm
        months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
        return f"{months[dt.tm_mon - 1]} {dt.tm_mday}, {hm}"
    except Exception:
        return ""


def autosave_and_recovery_sessions(limit=15, budget_sec=0.35):
    """Scan ~/Music/HypnoMix and recent session folders for crash-recovery (.pending),
    autosave (.ardour.bak), and non-primary snapshot (.ardour) files, newest first."""
    c = _conf()
    scan_roots = [default_sessions_dir()]
    hm_env = os.environ.get("HYPNOMIX_HOME")
    if hm_env:
        scan_roots.append(Path(hm_env).expanduser() / "sessions")
    recent_raw = c.get("recent") if isinstance(c.get("recent"), list) else []
    for item in recent_raw[:10]:
        if isinstance(item, dict) and isinstance(item.get("path"), str):
            try:
                p = Path(item["path"]).expanduser()
                if p.parent.is_dir():
                    scan_roots.append(p.parent)
            except Exception:
                pass
    if ENGINE.session:
        try:
            sp = Path(ENGINE.session).expanduser()
            if sp.parent.is_dir():
                scan_roots.append(sp.parent)
        except Exception:
            pass

    items = []
    seen = set()
    scanned_dirs = set()
    deadline = time.monotonic() + max(0.05, float(budget_sec or 0.35))

    def scan_dir(d, depth):
        if depth > 2 or time.monotonic() > deadline or not d.is_dir():
            return
        try:
            rd = str(d.resolve())
        except OSError:
            return
        if rd in scanned_dirs:
            return
        scanned_dirs.add(rd)
        try:
            with os.scandir(d) as it:
                kids = list(it)
        except OSError:
            return
        ardours = []
        subdirs = []
        for ent in kids:
            if time.monotonic() > deadline:
                break
            if ent.name.startswith("."):
                continue
            kp = Path(ent.path)
            lname = ent.name.lower()
            try:
                if ent.is_file(follow_symlinks=False):
                    if lname.endswith(".pending"):
                        mt = float(ent.stat().st_mtime)
                        rp = str(kp.resolve())
                        if rp not in seen:
                            seen.add(rp)
                            base = ent.name[:-len(".pending")]
                            if base.lower().endswith(".ardour"):
                                base = base[:-len(".ardour")]
                            items.append({
                                "path": str(kp),
                                "name": base or d.name,
                                "folder": str(d),
                                "kind": "recovery",
                                "badge": "Crash Recovery",
                                "mtime": mt,
                                "time_label": _format_12h_time(mt),
                            })
                    elif lname.endswith(".ardour.bak"):
                        mt = float(ent.stat().st_mtime)
                        rp = str(kp.resolve())
                        if rp not in seen:
                            seen.add(rp)
                            base = ent.name[:-len(".ardour.bak")]
                            items.append({
                                "path": str(kp),
                                "name": base or d.name,
                                "folder": str(d),
                                "kind": "autosave",
                                "badge": "Autosave",
                                "mtime": mt,
                                "time_label": _format_12h_time(mt),
                            })
                    elif lname.endswith(".ardour") and not _is_autosave_or_backup(kp):
                        ardours.append((kp, float(ent.stat().st_mtime)))
                elif (
                    ent.is_dir(follow_symlinks=False)
                    and lname not in ("peaks", "interchange", "export", "dead", "auto_scenes")
                    and lname not in _DISCOVER_SKIP_DIRS
                    and not lname.endswith(_BUNDLE_SKIP_EXTS)
                ):
                    subdirs.append(kp)
            except OSError:
                continue
        if len(ardours) > 1:
            # List secondary snapshots inside a session folder (all .ardour files whose stem != folder name)
            for kp, mt in ardours:
                if kp.stem == d.name:
                    continue
                try:
                    rp = str(kp.resolve())
                except OSError:
                    rp = str(kp.absolute())
                if rp in seen:
                    continue
                seen.add(rp)
                items.append({
                    "path": str(kp),
                    "name": kp.stem,
                    "folder": str(d),
                    "kind": "snapshot",
                    "badge": "Snapshot",
                    "mtime": mt,
                    "time_label": _format_12h_time(mt),
                })
        for sd in subdirs:
            if time.monotonic() > deadline:
                break
            scan_dir(sd, depth + 1)

    for r in scan_roots:
        if time.monotonic() > deadline:
            break
        scan_dir(r, 0)

    # Sort: Crash Recovery (.pending) first, then newest mtime across autosaves & snapshots
    items.sort(key=lambda x: (1 if x["kind"] == "recovery" else 0, float(x.get("mtime") or 0.0)), reverse=True)
    return items[:limit]


def _allowed_recovery_roots():
    c = _conf()
    roots = [default_sessions_dir()]
    hm_env = os.environ.get("HYPNOMIX_HOME")
    if hm_env:
        roots.append(Path(hm_env).expanduser() / "sessions")
    recent_raw = c.get("recent") if isinstance(c.get("recent"), list) else []
    for item in recent_raw[:20]:
        if isinstance(item, dict) and isinstance(item.get("path"), str):
            try:
                p = Path(item["path"]).expanduser()
                if p.parent.is_dir():
                    roots.append(p.parent)
            except Exception:
                pass
    last_raw = c.get("last")
    if isinstance(last_raw, str) and last_raw:
        try:
            lp = Path(last_raw).expanduser()
            if lp.parent.is_dir():
                roots.append(lp.parent)
        except Exception:
            pass
    if ENGINE.session:
        try:
            sp = Path(ENGINE.session).expanduser()
            if sp.parent.is_dir():
                roots.append(sp.parent)
        except Exception:
            pass
    out = []
    seen = set()
    for r in roots:
        try:
            rr = r.resolve()
        except OSError:
            continue
        if str(rr) not in seen:
            seen.add(str(rr))
            out.append(rr)
    return out


def _strip_ci_suffix(name, suffix):
    if name.lower().endswith(suffix.lower()):
        return name[:-len(suffix)]
    return name


def _unique_ardour_path(parent, stem):
    cand = parent / f"{stem}.ardour"
    if not cand.exists():
        return cand
    for i in range(2, 1000):
        cand = parent / f"{stem}_{i}.ardour"
        if not cand.exists():
            return cand
    return parent / f"{stem}_{int(time.time() * 1000)}.ardour"


def validate_recovery_path(raw_path):
    """Validate that raw_path is a real (non-symlink), XML-valid recovery/autosave/snapshot file
    inside one of the allowed session roots. Does NOT mutate disk."""
    p = Path(str(raw_path or "")).expanduser()
    if p.is_symlink() or not p.is_file():
        raise ValueError(f"Recovery file not found or invalid: {p}")
    try:
        rp = p.resolve()
    except OSError as e:
        raise ValueError(f"Cannot resolve recovery path: {e}") from e
    roots = _allowed_recovery_roots()
    if not any(rp == r or r in rp.parents for r in roots):
        raise ValueError("Recovery path is outside allowed session folders")
    lname = p.name.lower()
    is_supported = (
        lname.endswith(".pending")
        or lname.endswith(".ardour.bak")
        or lname.endswith(".autosave.ardour")
        or (lname.endswith(".ardour") and not _is_autosave_or_backup(p))
    )
    if not is_supported:
        raise ValueError(f"Unsupported recovery file type: {p.name}")
    if not autosave_file_ok(rp):
        raise ValueError(f"Recovery file is empty or not a valid session XML: {p.name}")
    return rp


def prepare_recovery_open_path(raw_path, kind=None):
    """Resolve a recovery (.pending), autosave (.ardour.bak / .autosave.ardour), or snapshot (.ardour)
    path into a safe .ardour file to open WITHOUT overwriting any existing user .ardour session in place."""
    import shutil
    rp = validate_recovery_path(raw_path)
    lname = rp.name.lower()
    if lname.endswith(".ardour") and not _is_autosave_or_backup(rp):
        return str(rp)
    if lname.endswith(".pending"):
        base = _strip_ci_suffix(rp.name, ".pending")
        base_stem = _strip_ci_suffix(base, ".ardour") or rp.parent.name
        sib = rp.parent / f"{base_stem}.ardour"
        if sib.is_file() and not sib.is_symlink():
            return str(sib)
        stamp = time.strftime("%I-%M-%S%p").lstrip("0")
        dst = _unique_ardour_path(rp.parent, f"{base_stem}_Recovered_{stamp}")
        shutil.copy2(rp, dst)
        return str(dst)
    if lname.endswith(".ardour.bak") or lname.endswith(".autosave.ardour"):
        base_stem = _strip_ci_suffix(_strip_ci_suffix(rp.name, ".ardour.bak"), ".autosave.ardour") or rp.parent.name
        stamp = time.strftime("%I-%M-%S%p").lstrip("0")
        dst = _unique_ardour_path(rp.parent, f"{base_stem}_Autosave_{stamp}")
        shutil.copy2(rp, dst)
        return str(dst)
    raise ValueError(f"Unsupported recovery file type: {rp.name}")


def autosave_interval_sec():
    """Configured crash-autosave interval in seconds (default 60 s; 0 = Off)."""
    c = _conf()
    raw = c.get("autosave_sec")
    if raw is None and isinstance(c.get("studio_settings"), dict):
        raw = c["studio_settings"].get("autosave_sec")
    if raw is None:
        return 60
    try:
        val = int(raw)
        return max(0, min(3600, val))
    except (TypeError, ValueError):
        return 60


def autosave_path_for(session_path):
    """Sidecar crash-autosave file (<SessionDir>/<Stem>.autosave.ardour) for `session_path`."""
    if not session_path:
        return None
    p = Path(str(session_path)).expanduser()
    if p.is_dir():
        try:
            p = snapshot(p)
        except ValueError:
            return None
    if p.suffix.lower() != ".ardour":
        return None
    return p.parent / f"{p.stem}.autosave.ardour"


def autosave_clear(session_path=None):
    """Remove the app's .autosave.ardour and the engine's .pending recovery copy once the main session has been saved
    or its unsaved work discarded: neither may bring that work back on the next start."""
    sp = session_path or ENGINE.session or (str(last_session()) if last_session() else None)
    for p in (autosave_path_for(sp), pending_path_for(sp)):
        if p is not None:
            try:
                if p.is_file():
                    p.unlink()
            except OSError:
                pass


def pending_path_for(session_path):
    """The engine's own recovery copy (<SessionDir>/<Stem>.pending), or None."""
    ap = autosave_path_for(session_path)
    return ap.parent / (ap.name[:-len(".autosave.ardour")] + ".pending") if ap is not None else None


def _soon_after(copy, main):
    """Is `copy` from the two seconds after `main` was saved, and does it hold something else? The clock alone cannot
    say whether that is work done after the save, so such a copy is offered, and never loaded by itself."""
    try:
        return (0.0 < copy.stat().st_mtime - main.stat().st_mtime <= 2.0 and autosave_file_ok(copy)
                and not filecmp.cmp(str(copy), str(main), shallow=False))
    except OSError:
        return False


def recovery_choice(session_path):
    """Which copy of unsaved work wins when both the engine's recovery copy (.pending) and the app's autosave exist:
    "pending" (the engine loads it by itself on its next start), "autosave" (the app offers it), or None. The newest
    valid copy wins: the autosave only beats the .pending when it is more than 2 s newer. A copy that is not valid
    XML, or not more than 2 s newer than the saved file, is not a copy (a .pending left from before the last save
    must never load over it: see set_aside_stale_pending); an autosave from within those 2 s with other content is
    still offered (_soon_after)."""
    ap = autosave_path_for(session_path)
    pp = pending_path_for(session_path)
    if ap is None or pp is None:
        return None
    try:
        main = ap.parent / (ap.name[:-len(".autosave.ardour")] + ".ardour")
        m_mt = main.stat().st_mtime if main.is_file() else 0.0
        a_mt = ap.stat().st_mtime if autosave_file_ok(ap) else 0.0
        p_mt = pp.stat().st_mtime if autosave_file_ok(pp) else 0.0
    except OSError:
        return None
    a_ok, p_ok = a_mt > m_mt + 2.0 or _soon_after(ap, main), p_mt > m_mt + 2.0
    if p_ok and not (a_ok and a_mt > p_mt + 2.0):
        return "pending"
    return "autosave" if a_ok else None


def set_aside_stale_pending(session_path):
    """A valid .pending that is not newer than the saved file is from before the last save: the engine would load it by
    itself over the saved work, so it is renamed to <Stem>.pending.stale (kept, never deleted) before a start. One from
    the 2 s after the save that holds something else becomes the autosave instead, which the app offers. Returns the
    new path or None."""
    pp = pending_path_for(session_path)
    if pp is None or not pp.is_file():
        return None
    main = pp.parent / (pp.name[:-len(".pending")] + ".ardour")
    try:
        if not main.is_file() or not autosave_file_ok(pp) or pp.stat().st_mtime > main.stat().st_mtime + 2.0:
            return None
        dst = pp.parent / (pp.name + ".stale")
        auto = autosave_path_for(session_path)
        if _soon_after(pp, main) and not (autosave_file_ok(auto) and auto.stat().st_mtime >= pp.stat().st_mtime):
            dst = auto
        os.replace(str(pp), str(dst))
        return dst
    except OSError:
        return None


NO_ENGINE_YET = "HypnoDAW's audio engine is not on this computer"   # Engine.attach() found nothing to use


EXIT_CAUSES = {3: "The audio device was disconnected.", 4: "The audio device changed its sample rate.",
               9: "The engine hit a fatal error.", 70: "The engine hit an unexpected error.",
               75: "A plug-in froze the audio."}
EXIT_LINE = re.compile(r"hypnomix-engine exiting with code (\d+)")
CRASH_LINE = re.compile(r"hypnomix-engine crashed: signal (\d+)")


def exit_cause(code, line_code=None, signal_no=None):
    """The plain cause of an engine stop (the exit code, or the signal it died by) -> sentence, or "" when unknown."""
    if signal_no is None and isinstance(code, int) and code < 0:
        signal_no = -code
    if signal_no:
        return f"The engine crashed (signal {signal_no})."
    return EXIT_CAUSES.get(line_code if line_code is not None else code, "")


def restart_notice(cause, choice, lost, autosave_mtime=0.0):
    """What the person is told after the engine stopped by itself and was started again. Never says work was lost
    when a recovery copy exists; says what was recovered, and from where."""
    head = (cause + " ") if cause else "The engine stopped and was started again. "
    if choice == "pending":
        if "crashed" in (cause or "") or not cause:      # a crash writes nothing as it dies: the copy is the last autosave
            return head + ("Your unsaved work up to the last autosave is back; anything after that may be missing. "
                           "Save (Ctrl/Cmd+S) to keep it.")
        return head + "Your unsaved work was kept and is back. Save (Ctrl/Cmd+S) to keep it."
    if choice == "autosave":
        when = time.strftime("%H:%M", time.localtime(autosave_mtime)) if autosave_mtime else "earlier"
        return head + f"Your newest autosave (from {when}) can be restored with Restore Unsaved Changes."
    return LOST_NOTICE if lost else ""       # no recovery copy: say plainly it was lost, or say nothing when nothing was unsaved


def autosave_file_ok(p):
    """Is `p` a session file the engine could open: it exists, is not empty, and starts like a session's XML."""
    try:
        p = Path(p)
        if not p.is_file() or p.stat().st_size <= 0:
            return False
        with open(p, "rb") as f:
            head = f.read(4096)
        return b"<Session" in head or b"<?xml" in head
    except OSError:
        return False


_NO_TOOL = re.compile(r"unknown tool|no such tool|tool not found|method not found|not available|-32601|not implemented", re.I)


def _tool_text(res):
    return ((res.get("content") or [{}])[0].get("text") or "") if isinstance(res, dict) else ""


def autosave_write(main_p, auto_p):
    """Write the engine's CURRENT state to auto_p without touching the saved main session. Returns a dict: saved True
    (a file with the edits was verified written), or saved False with a reason ("exporting", "engine_cannot_autosave",
    "autosave_failed"). The tool that works is found once per engine connection (session_autosave, then
    session_quick_snapshot, which writes <time>.ardour beside the session and leaves the open session as it was) and
    remembered. The stale saved file is never copied in its place."""
    started = time.time()
    url = ENGINE.url() if hasattr(ENGINE, "url") else None
    probe = getattr(ENGINE, "_autosave_probe", None)
    if not (isinstance(probe, tuple) and probe[0] == url):
        probe = (url, "")                                  # "" not tried yet
    known = probe[1]
    if known == "none":
        return {"saved": False, "reason": "engine_cannot_autosave"}
    parent = Path(auto_p).parent
    if parent.is_dir():
        try:
            _probe_dir_writable(parent)
        except OSError as e:
            if _is_permission_disk_error(e):
                return {"saved": False, "reason": "read_only"}
            if _is_space_disk_error(e):
                return {"saved": False, "reason": "disk_full"}
            return {"saved": False, "reason": "autosave_failed"}
    tools = [known] if known else list(AUTOSAVE_TOOLS)
    missing = 0
    failed = False
    for tool in tools:
        args = {"path": str(auto_p)} if tool == "session_autosave" else {"switchToSnapshot": False}
        try:
            res = ENGINE.call("tools/call", {"name": tool, "arguments": args}, timeout=30) or {}
            txt = _tool_text(res) if res.get("isError") else ""
            is_err = bool(res.get("isError"))
        except Exception as e:
            txt, is_err = str(e), True
        if is_err:
            low_txt = txt.lower()
            if "-32003" in txt or "export" in low_txt:
                return {"saved": False, "reason": "exporting"}
            if any(tok in low_txt for tok in ("permission denied", "read-only", "read only", "eacces", "erofs")):
                return {"saved": False, "reason": "read_only"}
            if any(tok in low_txt for tok in ("no space", "disk full", "enospc")):
                return {"saved": False, "reason": "disk_full"}
            if _NO_TOOL.search(txt):
                missing += 1
            else:
                failed = True
            continue
        if tool == "session_autosave":
            written = Path(auto_p)
        else:
            sc = res.get("structuredContent") if isinstance(res, dict) else None
            name = (sc or {}).get("snapshotName") if isinstance(sc, dict) else None
            written = Path(main_p).parent / f"{name}.ardour" if isinstance(name, str) and name and "/" not in name and "\\" not in name else None
        if written is None or not autosave_file_ok(written) or written.stat().st_mtime < started - 1.0:
            failed = True                                  # said yes, but no file with the edits is there: not saved
            continue
        if tool != "session_autosave":
            try:
                os.replace(str(written), str(auto_p))
                for extra in (str(written) + ".bak", str(written) + ".pending"):
                    Path(extra).unlink(missing_ok=True)
            except OSError as e:
                if _is_permission_disk_error(e):
                    return {"saved": False, "reason": "read_only"}
                if _is_space_disk_error(e):
                    return {"saved": False, "reason": "disk_full"}
                failed = True
                continue
        if not autosave_file_ok(auto_p):
            failed = True
            continue
        ENGINE._autosave_probe = (url, tool)
        return {"saved": True, "tool": tool}
    if missing == len(tools) and not failed:
        ENGINE._autosave_probe = (url, "none")
        return {"saved": False, "reason": "engine_cannot_autosave"}
    return {"saved": False, "reason": "autosave_failed"}


def _same_session_path(a, b):
    if not a or not b:
        return False
    try:
        pa = Path(str(a)).expanduser()
        pb = Path(str(b)).expanduser()
        if pa.is_dir():
            pa = snapshot(pa)
        if pb.is_dir():
            pb = snapshot(pb)
        return pa.resolve(strict=False) == pb.resolve(strict=False)
    except (ValueError, OSError):
        return str(a) == str(b)


def autosave_info(session_path=None):
    """Current crash-autosave configuration and recovery status (stat-only, zero engine calls)."""
    interval_sec = autosave_interval_sec()
    sp = session_path or ENGINE.session or (str(last_session()) if last_session() else None)
    main_p = None
    auto_p = None
    if sp:
        try:
            cand = Path(str(sp)).expanduser()
            if cand.is_dir():
                cand = snapshot(cand)
            if cand.suffix.lower() == ".ardour":
                main_p = cand
                auto_p = autosave_path_for(cand)
        except (ValueError, OSError):
            pass
    recovery_available = False
    recovery_mtime = 0.0
    if main_p is not None and auto_p is not None and main_p.is_file() and autosave_file_ok(auto_p):
        try:
            a_mt = float(auto_p.stat().st_mtime)
            m_mt = float(main_p.stat().st_mtime)
            recovery_mtime = a_mt
            if ((a_mt > m_mt + 2.0 or _soon_after(auto_p, main_p)) and not getattr(ENGINE, "_autosave_live", False)
                    and not getattr(ENGINE, "_pending_expected", False) and not getattr(ENGINE, "_pending_loaded", False)):
                recovery_available = True      # (not when the engine loads its own newer .pending copy: one offer, never two)
        except OSError:
            pass
    rec_note = str(getattr(ENGINE, "_recovery_notice", "") or "")
    rec_sess = getattr(ENGINE, "_recovery_session", None)
    if not recovery_available or not rec_note:
        note = ""
    elif rec_sess and (main_p is None or not _same_session_path(rec_sess, main_p)):
        note = ""
    elif rec_sess is None and session_path is not None and ENGINE.session and main_p is not None and not _same_session_path(ENGINE.session, main_p):
        note = ""
    else:
        note = rec_note
    return {
        "interval_sec": interval_sec,
        "recovery_available": recovery_available,
        "recovery_path": str(auto_p) if (auto_p and auto_p.is_file()) else "",
        "recovery_mtime": recovery_mtime,
        "session_path": str(main_p) if main_p else "",
        "note": note,
        "last_saved_at": float(getattr(ENGINE, "_last_autosave_at", 0.0) or 0.0),
        "unavailable": bool((getattr(ENGINE, "_autosave_probe", None) or ("", ""))[1] == "none"),
    }


def autosave_handle(body):
    """POST /api/daw/autosave: tick | recover | discard | config."""
    from hypnomix.core import atomic
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    action = _text(body, "action")
    if action == "config":
        raw_sec = body.get("interval_sec")
        if raw_sec is None:
            raise ValueError("interval_sec is required")
        try:
            sec = max(0, min(3600, int(raw_sec)))
        except (TypeError, ValueError):
            raise ValueError("interval_sec must be an integer")
        c = _conf()
        c["autosave_sec"] = sec
        if isinstance(c.get("studio_settings"), dict):
            c["studio_settings"]["autosave_sec"] = sec
        try:
            conf_path().parent.mkdir(parents=True, exist_ok=True)
            atomic.write_json(conf_path(), c)
        except OSError as e:
            return _disk_error_response(e, "save autosave settings", extra={"ok": False})
        return 200, {"ok": True, **autosave_info()}

    sp = _text(body, "session", required=False) or ENGINE.session or (str(last_session()) if last_session() else None)
    main_p = Path(str(sp)).expanduser() if sp else None
    if main_p and main_p.is_dir():
        main_p = snapshot(main_p)
    auto_p = autosave_path_for(main_p) if main_p else None

    if action == "discard":
        if auto_p and auto_p.is_file():
            try:
                auto_p.unlink()
            except OSError as e:
                return _disk_error_response(e, "remove autosave file", extra={"ok": False})
        pp = pending_path_for(main_p) if main_p else None
        if pp is not None and not getattr(ENGINE, "_pending_loaded", False) and pp.is_file():
            try:                                       # the engine's copy of the same discarded work must not load next start
                pp.unlink(missing_ok=True)             # (unless this engine already loaded it: then it is the open work)
            except OSError as e:
                return _disk_error_response(e, "remove pending recovery file", extra={"ok": False})
        ENGINE._autosave_live = False
        return 200, {"ok": True, "discarded": True, **autosave_info(sp)}

    if action == "recover":
        if not main_p or not auto_p or not auto_p.is_file():
            return 404, {"error": "no autosave recovery file is available"}
        backup_tmp = None
        tmp = None
        try:
            if main_p.is_file():
                backup = main_p.parent / f"{main_p.stem}.pre-recover.ardour"
                backup_tmp = main_p.parent / f".{backup.name}.{secrets.token_hex(4)}.tmp"
                shutil.copy2(str(main_p), str(backup_tmp))
                os.replace(str(backup_tmp), str(backup))
                backup_tmp = None
            data = auto_p.read_bytes()
            tmp = main_p.parent / f".{main_p.name}.{secrets.token_hex(4)}.tmp"
            tmp.write_bytes(data)
            os.replace(str(tmp), str(main_p))
            tmp = None
            auto_p.unlink(missing_ok=True)
            pp = pending_path_for(main_p)
            if pp is not None:
                pp.unlink(missing_ok=True)         # the engine's older recovery copy is superseded: it must not load over this
            ENGINE._autosave_live = False
        except OSError as e:
            return _disk_error_response(e, "restore autosave file", extra={"ok": False})
        finally:
            for leftover in (backup_tmp, tmp):
                if leftover is not None:
                    try:
                        leftover.unlink(missing_ok=True)
                    except OSError:
                        pass
        if ENGINE.mode == "engine" and ENGINE.session:
            ENGINE.open(str(main_p))
        return 200, {"ok": True, "recovered": True, "path": str(main_p), "state": ENGINE.status(), **autosave_info(str(main_p))}

    if action == "tick":
        if not ENGINE.connected() or not ENGINE.unsaved():
            return 200, {"ok": True, "saved": False, "skipped": "clean_or_disconnected", **autosave_info(sp)}
        if not main_p or not auto_p:
            return 200, {"ok": True, "saved": False, "skipped": "no_session", **autosave_info(sp)}
        res = autosave_write(main_p, auto_p)
        if not res.get("saved"):
            return 200, {"ok": True, "saved": False, "skipped" if res["reason"] == "exporting" else "reason": res["reason"],
                         "why": cannot_write_why(main_p.parent) if res["reason"] in ("disk_full", "read_only", "autosave_failed") else "",
                         **autosave_info(sp)}
        ENGINE._autosave_live = True
        ENGINE._last_autosave_at = time.time()
        return 200, {"ok": True, "saved": True, "path": str(auto_p), "saved_at": ENGINE._last_autosave_at, **autosave_info(sp)}

    raise ValueError('action must be "tick", "recover", "discard", or "config"')


def pick_path(mode="open", initial_dir=None):
    """Open a native Finder/Explorer file or folder chooser without System Events."""
    from hypnomix.app import picker
    mode = str(mode or "open").strip().lower()
    if initial_dir:
        cand = Path(str(initial_dir)).expanduser()
        init_dir = str(cand) if cand.is_dir() else str(cand.parent if cand.parent.is_dir() else Path("~/Music").expanduser())
    else:
        init_dir = str(default_sessions_dir()) if default_sessions_dir().is_dir() else str(Path("~/Music").expanduser())
    try:
        if mode in ("folder", "export_folder"):
            title = "Choose Export Output Folder" if mode == "export_folder" else "Choose Folder"
            chosen = picker.open_folder(title, initial_dir=init_dir)
        elif mode == "import":
            chosen = picker.open_file("Import DAW Project (.als, .logicx, .band, .dawproject, .rpp, .mid, .ptx, .aaf)", filetypes=None, initial_dir=str(Path("~/Music").expanduser()), allow_directories=True)
        elif mode == "audio":
            chosen = picker.open_file("Select Audio File", filetypes=None, initial_dir=str(Path("~/Music").expanduser()))
        else:
            chosen = picker.open_file("Open Session or Project (.ardour, .als, .band, .logicx, .rpp, .dawproject, .mid)", filetypes=None, initial_dir=init_dir, allow_directories=True)
    except picker.PickUnavailable as e:
        return {"ok": False, "path": "", "unavailable": str(e)}
    path_out = str(chosen or "").strip()
    if path_out.endswith("/") and len(path_out) > 1:
        path_out = path_out.rstrip("/")
    return {"ok": True, "path": path_out}


def device_presets_path():
    return conf_path().parent / "device-presets.json"


def device_presets_handle(body):
    """POST /api/daw/device-presets: list | save | rename | delete custom-titled presets for any device."""
    from hypnomix.core import atomic
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    action = (_text(body, "action", required=False) or "list").strip().lower()
    p = device_presets_path()
    store = atomic.load_json(p, {}, warn=False)
    if not isinstance(store, dict):
        store = {}

    if action == "list":
        dkey = _text(body, "device_key", required=False)
        if dkey:
            return 200, {"ok": True, "device_key": dkey, "items": list(store.get(dkey) or [])}
        return 200, {"ok": True, "presets": store}

    dkey = _text(body, "device_key")
    items = list(store.get(dkey) or [])

    if action == "save":
        title = _text(body, "title").strip()[:120]
        if not title:
            raise ValueError("preset title cannot be empty")
        raw_params = body.get("params")
        if not isinstance(raw_params, list):
            raise ValueError("params must be a list")
        clean_params = []
        for entry in raw_params[:4096]:
            if not isinstance(entry, dict):
                continue
            raw_v = entry.get("v") if entry.get("v") is not None else entry.get("value")
            try:
                val = float(raw_v)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(val):
                continue
            nm = entry.get("n") if entry.get("n") is not None else entry.get("name")
            item = {"n": str(nm or "")[:160], "v": val}
            if entry.get("realIndex") is not None:
                try:
                    item["realIndex"] = int(entry["realIndex"])
                except (TypeError, ValueError):
                    pass
            raw_pi = entry.get("pi") if entry.get("pi") is not None else entry.get("index")
            if raw_pi is not None:
                try:
                    item["pi"] = int(raw_pi)
                except (TypeError, ValueError):
                    pass
            clean_params.append(item)
        explicit_id = str(body.get("id") or "").strip()
        matched_idx = None
        for i, ex in enumerate(items):
            if not isinstance(ex, dict):
                continue
            if explicit_id and ex.get("id") == explicit_id:
                matched_idx = i
                break
            if not explicit_id and str(ex.get("title") or "").strip().lower() == title.lower():
                matched_idx = i
                break
        matched_id = str(items[matched_idx].get("id") or "").strip() if matched_idx is not None else ""
        pid = explicit_id or matched_id or f"pre_{int(time.time() * 1000)}_{secrets.token_hex(3)}"
        rec = {
            "id": pid,
            "title": title,
            "device_name": str(body.get("device_name") or dkey)[:160],
            "uid": str(body.get("uid") or "")[:200],
            "updated_at": time.time(),
            "params": clean_params,
        }
        if matched_idx is not None:
            items[matched_idx] = rec
        else:
            items.append(rec)
        store[dkey] = items
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic.write_json(p, store)
        return 200, {"ok": True, "preset": rec, "items": items}

    if action == "rename":
        pid = _text(body, "id")
        title = _text(body, "title").strip()[:120]
        if not title:
            raise ValueError("preset title cannot be empty")
        found = None
        for ex in items:
            if isinstance(ex, dict) and ex.get("id") == pid:
                ex["title"] = title
                ex["updated_at"] = time.time()
                found = ex
                break
        if found is None:
            return 404, {"error": "preset not found"}
        store[dkey] = items
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic.write_json(p, store)
        return 200, {"ok": True, "preset": found, "items": items}

    if action == "delete":
        pid = _text(body, "id")
        next_items = [ex for ex in items if not (isinstance(ex, dict) and ex.get("id") == pid)]
        if len(next_items) == len(items):
            return 404, {"error": "preset not found"}
        if next_items:
            store[dkey] = next_items
        else:
            store.pop(dkey, None)
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic.write_json(p, store)
        return 200, {"ok": True, "deleted": pid, "items": next_items}

    raise ValueError('action must be "list", "save", "rename", or "delete"')


def default_exports_dir():
    return (Path.home() / "Music" / "HypnoMix Exports").resolve()


def _find_ffmpeg():
    found = shutil.which("ffmpeg")
    if found:
        return found
    for cand in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def modular_recording_save(body):
    """POST /api/daw/modular-recording: persist a stereo WAV take captured from Modular Rack."""
    import base64
    if not isinstance(body, dict):
        return 400, {"error": "JSON object body required"}
    b64 = body.get("wav_base64")
    if not isinstance(b64, str) or not b64.strip():
        return 400, {"error": "wav_base64 is required"}
    if len(b64) > 140_000_000:
        return 413, {"error": "recording exceeds 100 MB limit"}
    try:
        raw = base64.b64decode(b64, validate=True)
    except Exception:
        return 400, {"error": "invalid base64 payload"}
    if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        return 400, {"error": "payload is not a valid WAV file"}

    raw_name = str(body.get("name") or "").strip()
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_name).strip("._-")[:64]
    if safe_stem.lower().endswith(".wav"):
        safe_stem = safe_stem[:-4]
    ts = time.strftime("%Y%m%d_%H%M%S")
    if not safe_stem:
        safe_stem = f"Modular_Take_{ts}"
    filename = f"{safe_stem}.wav"

    sess_raw = _text(body, "session", required=False) or ENGINE.session
    out_dir = None
    if sess_raw:
        sp = Path(str(sess_raw)).expanduser()
        cand = sp.parent if sp.suffix.lower() == ".ardour" else sp
        if cand.exists() and cand.is_dir():
            out_dir = cand / "modular_recordings"
    if out_dir is None:
        out_dir = Path.home() / ".hypnomix" / "modular_recordings"
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = out_dir / filename
    if out_path.exists():
        out_path = out_dir / f"{safe_stem}_{ts}.wav"
    tmp_path = out_path.with_suffix(".wav.tmp")
    tmp_path.write_bytes(raw)
    os.replace(tmp_path, out_path)

    start_beat = body.get("start_beat", 0.0)
    try:
        start_beat = max(0.0, float(start_beat))
    except (TypeError, ValueError):
        start_beat = 0.0
    return 200, {
        "ok": True,
        "path": str(out_path),
        "name": out_path.name,
        "bytes": len(raw),
        "start_beat": start_beat,
    }


def export_prepare_handle(body):
    """POST /api/daw/export-prepare: resolve ~/ or relative export folders to an absolute path and create it."""
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    action = (_text(body, "action", required=False) or "prepare").strip().lower()
    def_dir = default_exports_dir()
    raw_folder = (_text(body, "folder", required=False) or "").strip()
    if action == "default":
        if raw_folder:
            cand = Path(raw_folder).expanduser()
            if not cand.is_absolute():
                cand = Path.home() / cand
            return 200, {"ok": True, "folder": str(cand)}
        return 200, {"ok": True, "folder": str(def_dir)}
    if not raw_folder:
        folder_p = def_dir
    else:
        cand = Path(raw_folder).expanduser()
        if not cand.is_absolute():
            cand = Path.home() / cand
        folder_p = cand.resolve()

    raw_name = (_text(body, "name", required=False) or "Untitled").strip()
    safe_stem = re.sub(r'[\\/:*?"<>|]+', "_", raw_name).strip() or "Untitled"
    fmt = (_text(body, "format", required=False) or "wav").strip().lower()
    if fmt not in ("wav", "flac", "mp3"):
        fmt = "wav"
    for known_ext in (".wav", ".flac", ".mp3"):
        if safe_stem.lower().endswith(known_ext):
            safe_stem = safe_stem[:-len(known_ext)].strip() or "Untitled"
            break

    final_path = folder_p / f"{safe_stem}.{fmt}"
    if fmt == "wav":
        wav_path = final_path
    else:
        wav_path = folder_p / f".{safe_stem}.{secrets.token_hex(3)}.bounce.wav"
    _fits(folder_p)
    _fits(final_path)
    _fits(wav_path)
    try:
        folder_p.mkdir(parents=True, exist_ok=True)
        _probe_dir_writable(folder_p)
    except OSError as e:
        return _disk_error_response(e, f"export into {folder_p}", extra={"ok": False})

    mode = (_text(body, "mode", required=False) or "").strip().lower()
    stems_folder = ""
    if mode in ("all", "selected") and fmt != "wav":
        # the engine writes stems as WAV: into a hidden folder of their own, encoded into the chosen folder afterwards
        tmp = folder_p / f".stems-{secrets.token_hex(4)}"
        try:
            tmp.mkdir()
        except OSError as e:
            return _disk_error_response(e, f"create stems folder in {folder_p}", extra={"ok": False})
        stems_folder = str(tmp)
    dither = (_text(body, "dither", required=False) or "none").strip().lower()
    if dither not in ("none", "triangular", "shaped", "rectangular", "tri", "rect"):
        dither = "none"
    mono = bool(body.get("mono") or body.get("convert_to_mono"))
    realtime = bool(body.get("realtime"))
    normalize = bool(body.get("normalize"))
    include_master_chain = bool(body.get("include_master_chain") or body.get("via_master"))
    try:
        tail_seconds = max(0.0, min(30.0, float(body.get("tail_seconds") or 0.0)))
    except (TypeError, ValueError):
        tail_seconds = 0.0
    return 200, {
        "stems_folder": stems_folder,
        "ok": True,
        "folder": str(folder_p),
        "stem": safe_stem,
        "format": fmt,
        "wav_path": str(wav_path),
        "final_path": str(final_path),
        "needs_transcode": fmt != "wav",
        "dither": dither,
        "mono": mono,
        "realtime": realtime,
        "normalize": normalize,
        "include_master_chain": include_master_chain,
        "via_master": include_master_chain,
        "tail_seconds": tail_seconds,
    }


def _parse_lufs_target(raw):
    if raw is False or raw is None or (isinstance(raw, str) and raw.strip().lower() in ("", "off", "none")):
        return None
    if isinstance(raw, bool):
        raise ValueError("target_lufs: must be a finite number or 'off'")
    try:
        v = float(raw)
        if not math.isfinite(v) or v < -30.0 or v > -5.0:
            raise ValueError("target_lufs: must be between -30 and -5 LUFS")
        return round(v, 2)
    except (TypeError, ValueError, OverflowError) as e:
        raise ValueError("target_lufs: must be between -30 and -5 LUFS") from e


def _parse_true_peak_ceiling(raw):
    if raw in (None, ""):
        return -1.0
    if isinstance(raw, bool):
        raise ValueError("true_peak_db: must be a finite number")
    try:
        v = float(raw)
        if not math.isfinite(v) or v < -6.0 or v > 0.0:
            raise ValueError("true_peak_db: must be between -6.0 and 0.0 dBTP")
        return round(v, 2)
    except (TypeError, ValueError, OverflowError) as e:
        raise ValueError("true_peak_db: must be between -6.0 and 0.0 dBTP") from e


def _parse_export_metadata(raw):
    if not isinstance(raw, dict):
        return {}
    allowed = ("title", "artist", "album", "bpm", "key", "isrc")
    out = {}
    for k in allowed:
        val = raw.get(k)
        if val is None:
            continue
        s = re.sub(r"[\x00-\x1f\x7f]+", " ", str(val)).strip()[:160]
        if s:
            out[k] = s
    return out


def _ffmpeg_metadata_args(meta, fmt):
    if not meta:
        return []
    args = []
    mapping = {
        "title": "title",
        "artist": "artist",
        "album": "album",
        "bpm": "TBPM" if fmt == "mp3" else "bpm",
        "key": "TKEY" if fmt == "mp3" else "initialkey",
        "isrc": "TSRC" if fmt == "mp3" else "isrc",
    }
    for k, tag in mapping.items():
        if meta.get(k):
            args += ["-metadata", f"{tag}={meta[k]}"]
    return args


def _measure_lufs_kweighted(y, sr):
    """Estimate integrated loudness (LUFS) using BS.1770 K-weighting (400 ms gated blocks)."""
    import numpy as np
    if y.size == 0 or sr <= 0:
        return -70.0
    x = y.astype(np.float64, copy=False)
    # 2nd-order high-pass (RLB ~38 Hz) + high-shelf (+4 dB @ ~1.68 kHz) via scipy if available, else clean RMS fallback
    try:
        from scipy import signal
        # Stage 1: pre-filter high-shelf (+4 dB above 1.68 kHz)
        f0 = 1681.974450955533
        G = 3.999843853973347
        Q = 0.7071752369554196
        K = math.tan(math.pi * f0 / sr)
        Vh = 10.0 ** (G / 20.0)
        Vb = Vh ** 0.4996667741545416
        a0 = 1.0 + K / Q + K * K
        b1 = np.array([(Vh + Vb * K / Q + K * K) / a0, 2.0 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0])
        a1 = np.array([1.0, 2.0 * (K * K - 1.0) / a0, (1.0 - K / Q + K * K) / a0])
        # Stage 2: RLB high-pass (~38 Hz)
        f2 = 38.13547087602444
        Q2 = 0.5003270373238773
        K2 = math.tan(math.pi * f2 / sr)
        a0_2 = 1.0 + K2 / Q2 + K2 * K2
        b2 = np.array([1.0, -2.0, 1.0]) / a0_2
        a2 = np.array([1.0, 2.0 * (K2 * K2 - 1.0) / a0_2, (1.0 - K2 / Q2 + K2 * K2) / a0_2])
        xk = signal.lfilter(b2, a2, signal.lfilter(b1, a1, x, axis=0), axis=0)
    except Exception:
        xk = x
    block = max(1, int(round(0.4 * sr)))
    hop = max(1, int(round(0.1 * sr)))
    n = xk.shape[0]
    if n < block:
        mean_sq = float(np.sum(np.mean(xk * xk, axis=0)))
        return -70.0 if mean_sq <= 1e-12 else -0.691 + 10.0 * math.log10(mean_sq)
    energies = []
    for start in range(0, n - block + 1, hop):
        seg = xk[start:start + block]
        e = float(np.sum(np.mean(seg * seg, axis=0)))
        if e > 1e-12:
            l_blk = -0.691 + 10.0 * math.log10(e)
            if l_blk > -70.0:
                energies.append(e)
    if not energies:
        return -70.0
    avg1 = sum(energies) / len(energies)
    rel_gate = -0.691 + 10.0 * math.log10(avg1) - 10.0
    gated = [e for e in energies if (-0.691 + 10.0 * math.log10(e)) > rel_gate]
    if not gated:
        gated = energies
    return -0.691 + 10.0 * math.log10(sum(gated) / len(gated))


def _encode_cmd(ff, wav_p, final_p, fmt, bit_depth, mono=False, metadata=None):
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-i", str(wav_p)]
    if mono:
        cmd += ["-ac", "1"]
    cmd += _ffmpeg_metadata_args(metadata or {}, fmt)
    if fmt == "flac":
        return cmd + ["-sample_fmt", "s16" if bit_depth <= 16 else "s32", str(final_p)]
    if fmt == "mp3":
        return cmd + ["-codec:a", "libmp3lame", "-b:a", "320k", str(final_p)]
    raise ValueError(f"unsupported export format: {fmt}")


def _tag_wav_metadata_inplace(wav_p, metadata):
    if not metadata:
        return
    ff = _find_ffmpeg()
    if not ff:
        return
    tmp = wav_p.parent / f".{wav_p.name}.meta.wav"
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-i", str(wav_p), "-c", "copy"]
    cmd += _ffmpeg_metadata_args(metadata, "wav") + [str(tmp)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                              **tools.no_window_kwargs())
        if proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 44:
            os.replace(tmp, wav_p)
    finally:
        tmp.unlink(missing_ok=True)


def _measure_true_peak_lin(y):
    """4x oversampled true-peak amplitude (falls back to sample peak if scipy unavailable)."""
    import numpy as np
    if y.size == 0:
        return 0.0
    sample_peak = float(np.max(np.abs(y)))
    try:
        from scipy import signal
        if y.shape[0] >= 16:
            up = signal.resample_poly(y, 4, 1, axis=0)
            return max(sample_peak, float(np.max(np.abs(up))))
    except Exception:
        pass
    return sample_peak


def _postprocess_wav_inplace(wav_p, mono=False, normalize=False, bit_depth=24, target_lufs=None, true_peak_db=-1.0):
    """Optional mono downmix, 0 dBFS peak normalize, or LUFS target + 4x true-peak ceiling on an exported WAV."""
    if not mono and not normalize and target_lufs is None:
        return None
    import numpy as np
    import soundfile as sf

    info = sf.info(str(wav_p))
    y, sr = sf.read(str(wav_p), always_2d=True, dtype="float64")
    if mono and y.shape[1] > 1:
        y = np.mean(y, axis=1, keepdims=True)
    stats = None
    if target_lufs is not None and y.size > 0:
        meas = _measure_lufs_kweighted(y, sr)
        if meas > -65.0:
            gain_db = max(-24.0, min(24.0, float(target_lufs) - meas))
            y = y * (10.0 ** (gain_db / 20.0))
        ceil_lin = min(0.9999, 10.0 ** (float(true_peak_db) / 20.0))
        tp = _measure_true_peak_lin(y)
        if tp > ceil_lin and tp > 1e-9:
            # First pull back inter-sample overshoot, then apply gentle soft-knee ceiling guard
            knee = ceil_lin * 0.90
            mag = np.abs(y)
            over = mag > knee
            if np.any(over):
                excess = (mag[over] - knee) / max(1e-9, ceil_lin - knee)
                limited = knee + (ceil_lin - knee) * np.tanh(excess)
                y[over] = np.sign(y[over]) * np.minimum(ceil_lin, limited)
            tp2 = _measure_true_peak_lin(y)
            if tp2 > ceil_lin and tp2 > 1e-9:
                y = y * (ceil_lin / tp2)
            y = np.clip(y, -ceil_lin, ceil_lin)
        out_lufs = _measure_lufs_kweighted(y, sr)
        out_tp = _measure_true_peak_lin(y)
        stats = {
            "measured_lufs": round(meas, 2),
            "output_lufs": round(out_lufs, 2),
            "true_peak_db": round(20.0 * math.log10(max(1e-9, out_tp)), 2),
        }
    elif normalize and y.size > 0:
        peak = float(np.max(np.abs(y)))
        if peak > 1e-9:
            y = y * (0.9999 / peak)
    subtype = info.subtype
    if not sf.check_format("WAV", subtype):
        subtype = {16: "PCM_16", 32: "FLOAT"}.get(int(bit_depth or 24), "PCM_24")
    tmp = wav_p.parent / f".{wav_p.name}.post.wav"
    try:
        sf.write(str(tmp), y, sr, subtype=subtype)
        os.replace(tmp, wav_p)
    finally:
        tmp.unlink(missing_ok=True)
    return stats


def _parse_export_bit_depth(raw):
    if raw in (None, ""):
        return 24
    if isinstance(raw, bool):
        raise ValueError("bit_depth: must be a finite whole number")
    try:
        v = float(raw)
        if not math.isfinite(v):
            raise ValueError("bit_depth: must be a finite whole number")
        return int(v)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("bit_depth: must be a finite whole number")


def _finalize_stems(body, fmt):
    """Stems in FLAC/MP3 (or WAV with mono/normalize/metadata post-processing): never per-stem LUFS normalize so stem balance stays intact."""
    mono = bool(body.get("mono") or body.get("convert_to_mono"))
    normalize = bool(body.get("normalize"))
    bit_depth = _parse_export_bit_depth(body.get("bit_depth"))
    # Never apply mix LUFS targets per stem (that would destroy stem balance when summed)
    target_lufs = None
    true_peak_db = -1.0
    metadata = _parse_export_metadata(body.get("metadata"))
    metadata.pop("title", None)  # keep each stem's own filename as title rather than overwriting with song title
    if fmt == "wav":
        wavs = []
        for raw in body.get("wav_paths") or []:
            if not isinstance(raw, str) or not raw.strip():
                continue
            p = Path(raw).expanduser().resolve()
            if p.suffix.lower() != ".wav" or not p.is_file():
                continue
            wavs.append(p)
        out, failed = [], []
        for wav_p in wavs:
            try:
                _postprocess_wav_inplace(
                    wav_p, mono=mono, normalize=normalize, bit_depth=bit_depth,
                    target_lufs=target_lufs, true_peak_db=true_peak_db,
                )
                if metadata:
                    _tag_wav_metadata_inplace(wav_p, metadata)
                out.append(str(wav_p))
            except Exception as e:
                failed.append(f"{wav_p.name}: {e}")
        return 200, {"ok": not failed, "paths": out, "failed": failed}
    if fmt not in ("flac", "mp3"):
        raise ValueError(f"unsupported stems format: {fmt}")
    ff = _find_ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg is required to encode FLAC or MP3 stems")
    wavs = []
    for raw in body.get("wav_paths") or []:
        if not isinstance(raw, str) or not raw.strip():
            continue
        p = Path(raw).expanduser().resolve()
        if not p.parent.name.startswith(".stems-") or p.suffix.lower() != ".wav":
            raise ValueError(f"not a stem this export wrote: {p.name}")
        wavs.append(p)
    if not wavs:
        raise ValueError("no stems to encode")
    out, failed = [], []
    for wav_p in wavs:
        final_p = wav_p.parent.parent / f"{wav_p.stem}.{fmt}"
        if not wav_p.is_file():
            failed.append(f"{wav_p.name}: not written")
            continue
        try:
            if mono or normalize or target_lufs is not None:
                _postprocess_wav_inplace(
                    wav_p, mono=mono, normalize=normalize, bit_depth=bit_depth,
                    target_lufs=target_lufs, true_peak_db=true_peak_db,
                )
            proc = subprocess.run(_encode_cmd(ff, wav_p, final_p, fmt, bit_depth, mono=mono, metadata=metadata), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=300, **tools.no_window_kwargs())
            if proc.returncode != 0 or not final_p.is_file():
                failed.append(f"{wav_p.name}: " + ((proc.stderr or "encoding failed").strip()[-200:]))
                continue
        except subprocess.TimeoutExpired:
            failed.append(f"{wav_p.name}: encoding took too long")
            continue
        out.append(str(final_p))
        wav_p.unlink(missing_ok=True)
    for d in {w.parent for w in wavs}:
        with contextlib.suppress(OSError):
            if not failed:
                for left in d.glob("*"):          # Ardour's own sidecar files of the stems, nothing else is ever in it
                    if left.is_file():
                        left.unlink()
            d.rmdir()
    if failed and not out:
        raise RuntimeError("could not encode the stems: " + "; ".join(failed))
    return 200, {"ok": not failed, "paths": out, "failed": failed}


def export_finalize_handle(body):
    """POST /api/daw/export-finalize: transcode temporary bounced WAV(s) to FLAC or MP3 (and optional mono/normalize/LUFS/metadata)."""
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    fmt = (_text(body, "format", required=False) or "wav").strip().lower()
    mono = bool(body.get("mono") or body.get("convert_to_mono"))
    normalize = bool(body.get("normalize"))
    target_lufs = _parse_lufs_target(body.get("target_lufs"))
    true_peak_db = _parse_true_peak_ceiling(body.get("true_peak_db"))
    metadata = _parse_export_metadata(body.get("metadata"))
    if "wav_paths" in body and body["wav_paths"] is not None:
        if not isinstance(body["wav_paths"], list):
            raise ValueError("wav_paths must be a list")
        return _finalize_stems(body, fmt)
    if fmt == "wav":
        final_raw = _text(body, "final_path", required=False)
        wav_raw = _text(body, "wav_path", required=False)
        target_raw = final_raw or wav_raw or ""
        loudness_stats = None
        if target_raw and (mono or normalize or target_lufs is not None or metadata):
            p = Path(target_raw).expanduser().resolve()
            if p.is_file() and p.suffix.lower() == ".wav":
                loudness_stats = _postprocess_wav_inplace(
                    p, mono=mono, normalize=normalize,
                    bit_depth=_parse_export_bit_depth(body.get("bit_depth")),
                    target_lufs=target_lufs, true_peak_db=true_peak_db,
                )
                if metadata:
                    _tag_wav_metadata_inplace(p, metadata)
        resp = {"ok": True, "path": target_raw}
        if loudness_stats:
            resp["loudness"] = loudness_stats
        return 200, resp
    if fmt not in ("flac", "mp3"):
        raise ValueError(f"unsupported export format: {fmt}")

    bit_depth = _parse_export_bit_depth(body.get("bit_depth"))
    wav_raw = _text(body, "wav_path")
    final_raw = _text(body, "final_path")
    _fits(wav_raw)
    _fits(final_raw)
    wav_p = Path(wav_raw).expanduser().resolve()
    final_p = Path(final_raw).expanduser().resolve()
    _fits(wav_p)
    _fits(final_p)
    if not (wav_p.name.startswith(".") and wav_p.name.lower().endswith(".bounce.wav")):
        raise ValueError(f"not a temporary bounce file this export wrote: {wav_p.name}")
    if wav_p.parent != final_p.parent:
        raise ValueError("final_path must be in the same folder as wav_path")
    if final_p.suffix.lower() != f".{fmt}":
        raise ValueError(f"final_path must end with .{fmt}")
    if not wav_p.is_file():
        return 404, {"ok": False, "error": f"bounced WAV file not found: {wav_p.name}"}

    ff = _find_ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg is required to encode FLAC or MP3 exports")

    final_p.parent.mkdir(parents=True, exist_ok=True)
    loudness_stats = None
    if mono or normalize or target_lufs is not None:
        loudness_stats = _postprocess_wav_inplace(
            wav_p, mono=mono, normalize=normalize, bit_depth=bit_depth,
            target_lufs=target_lufs, true_peak_db=true_peak_db,
        )
    cmd = _encode_cmd(ff, wav_p, final_p, fmt, bit_depth, mono=mono, metadata=metadata)

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                              **tools.no_window_kwargs())
        if proc.returncode != 0 or not final_p.is_file():
            raise RuntimeError((proc.stderr or "encoding failed").strip()[-400:])
    finally:
        if wav_p != final_p and wav_p.name.startswith(".") and wav_p.name.lower().endswith(".bounce.wav"):
            wav_p.unlink(missing_ok=True)
    resp = {"ok": True, "path": str(final_p)}
    if loudness_stats:
        resp["loudness"] = loudness_stats
    return 200, resp


def export_project_handle(body):
    """POST /api/daw/export-project: export the active Studio session to .als, .dawproject, or .rpp."""
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    from hypnomix.project import export_project as EP

    fmt = (_text(body, "format", required=False) or "als").strip().lower().lstrip(".")
    if fmt not in ("als", "dawproject", "rpp"):
        raise ValueError(f"unsupported project export format: {fmt} (use als, dawproject, or rpp)")

    session_raw = _text(body, "session", required=False) or ENGINE.session or (str(last_session()) if last_session() else "")
    if not session_raw:
        return 400, {"ok": False, "error": "no active Studio session to export"}
    session_p = Path(session_raw).expanduser().resolve()
    if not session_p.exists():
        return 404, {"ok": False, "error": f"session not found: {session_p}"}

    output_raw = _text(body, "output_path", required=False) or _text(body, "path", required=False)
    if output_raw:
        out_p = Path(output_raw).expanduser().resolve()
        if out_p.suffix.lower() != f".{fmt}":
            out_p = out_p.with_suffix(f".{fmt}")
    else:
        raw_folder = (_text(body, "folder", required=False) or "").strip()
        if raw_folder:
            cand = Path(raw_folder).expanduser()
            if not cand.is_absolute():
                cand = Path.home() / cand
            folder_p = cand.resolve()
        else:
            folder_p = default_exports_dir()
        raw_name = (_text(body, "name", required=False) or session_p.stem or "Untitled").strip()
        safe_stem = re.sub(r'[\\/:*?"<>|]+', "_", raw_name).strip(" .") or "Untitled"
        for known_ext in (".als", ".dawproject", ".rpp"):
            if safe_stem.lower().endswith(known_ext):
                safe_stem = safe_stem[:-len(known_ext)].strip(" .") or "Untitled"
                break
        folder_p.mkdir(parents=True, exist_ok=True)
        out_p = folder_p / f"{safe_stem}.{fmt}"
        k = 2
        while out_p.exists():
            out_p = folder_p / f"{safe_stem}_{k}.{fmt}"
            k += 1

    _fits(out_p)
    try:
        if fmt == "als":
            written, rep, summary = EP.export_als(session_p, out_p)
        else:
            written, rep, summary = EP.export_session(session_p, out_p)
    except SystemExit as e:
        return 400, {"ok": False, "error": str(e)}
    return 200, {
        "ok": True,
        "format": fmt,
        "path": str(written),
        "report": str(rep),
        "summary": summary,
    }


def reveal_path(path_str=None):
    """Reveal a session file (or ~/Music/HypnoMix folder) in Finder / Explorer."""
    raw = path_str or ENGINE.session or (str(last_session()) if last_session() else None)
    if raw:
        p = Path(str(raw)).expanduser()
        if not p.exists():
            p = p.parent if p.parent.is_dir() else default_sessions_dir()
    else:
        p = default_sessions_dir()
        p.mkdir(parents=True, exist_ok=True)
    try:
        if sys.platform == "darwin":
            # a bundle folder (X.app, X.component) would be launched by a plain `open`: Reveal only ever shows it
            bundle = p.is_dir() and (p.suffix.lower() in {
                ".app", ".component", ".vst", ".vst3", ".clap", ".lv2", ".bundle", ".plugin", ".logicx", ".band", ".pkg",
                ".mpkg", ".prefpane", ".saver", ".workflow", ".scptd", ".appex", ".kext", ".framework", ".qlgenerator"}
                or (p / "Contents").is_dir())                       # any macOS package folder: show it, never open it
            cmd = ["open", "-R", str(p)] if (p.is_file() or bundle) else ["open", str(p)]
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif sys.platform == "win32" or os.name == "nt":
            if p.is_file():
                subprocess.Popen(["explorer", f"/select,{p}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 **tools.no_window_kwargs())
            elif hasattr(os, "startfile"):
                os.startfile(str(p))
            else:
                subprocess.Popen(["explorer", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 **tools.no_window_kwargs())
        else:
            subprocess.Popen(["xdg-open", str(p.parent if p.is_file() else p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        return {"ok": False, "path": str(p), "error": str(e)}
    return {"ok": True, "path": str(p)}


NO_SESSION = "no session is open yet: click New session or Open session (or use the Engine panel)."


def extra_args():
    env_raw = os.environ.get("HYPNOMIX_ENGINE_ARGS")
    conf = _conf()
    raw = env_raw if env_raw is not None else (conf.get("args") or "")
    if not isinstance(raw, (str, list, tuple)):
        raw = ""                                         # "args": 5 or {...} in daw.json: no extra arguments, not a crash
    if isinstance(raw, str):
        is_posix = os.name != "nt"
        args = shlex.split(raw, posix=is_posix)
        if not is_posix:
            args = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in ("'", '"') else a for a in args]
    else:
        args = [str(x) for x in raw]
    studio = conf.get("studio_settings")
    if isinstance(studio, dict) and studio:
        args = args + daw_audio.engine_audio_args(settings=studio, existing_args=args)
    return args


def _fits(path):
    """ValueError when a part of this path is longer than any file system holds (255 characters / UTF-8 bytes). A Mac
    says so by itself; Windows answers "not found" for such a name, which would read as an ordinary missing folder."""
    if any(len(part) > 255 or len(part.encode("utf-8")) > 255 for part in re.split(r"[\\/]", str(path))):
        raise ValueError("not a usable path (a name in it is longer than a file system allows)")


def snapshot(path):
    """A session as given (its .ardour file, or its folder) -> the .ardour file (ValueError when it is neither)."""
    _fits(path)
    try:
        p = Path(str(path)).expanduser().absolute()      # the engine runs in the session's folder: a relative path would not be found
        if p.is_dir():
            snaps = sorted(c for c in p.iterdir() if c.is_file() and c.suffix.lower() == ".ardour")
            p = next(
                (s for s in snaps if s.stem == p.name),
                next((s for s in snaps if s.stem.lower() == p.name.lower()), snaps[0] if snaps else p),
            )
        if p.suffix.lower() != ".ardour" or not p.is_file():
            raise ValueError(f"not a HypnoDAW session: {p}")
    except (OSError, RuntimeError) as e:                        # a name too long for the disk, a home that cannot be found
        raise ValueError(f"not a usable session path ({getattr(e, 'strerror', None) or e})") from None
    return p


def _on_this_computer(session):
    """The engine opens every sound a song names: one that leads to a computer nobody chose is not opened (ValueError)."""
    hosts = netpath.song_hosts(session)
    if hosts:
        raise ValueError(netpath.song_question(session, hosts))


def free_port():
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


ENGINE_PATIENCE_SEC = 60.0      # a headless engine slower than this is said to be slow, not given up on
ENGINE_WAIT_LIMIT_SEC = 300.0   # ... until this: a live engine that has not answered in 5 minutes is stuck


def wait_engine_ready(proc, probe, say=None, patience=ENGINE_PATIENCE_SEC, limit=ENGINE_WAIT_LIMIT_SEC, interval=0.25):
    """Wait for a headless engine this app started to answer: probe() returns True once it does (it may raise before).

    A busy computer can take well over a minute to start the engine, so the wait does not end after `patience` seconds
    while the process is alive: it says so through say() (once, then each minute) and keeps going up to `limit`. It ends at
    once when the process stops. -> (True, "") or (False, the plain reason)."""
    t0 = time.monotonic()
    next_note = patience
    while True:
        if proc.poll() is not None:
            return False, f"the engine stopped before it was ready (exit code {proc.returncode})"
        try:
            if probe():
                return True, ""
        except Exception:  # noqa: BLE001 - not listening yet, or not answering yet: both mean "keep waiting"
            pass
        waited = time.monotonic() - t0
        if waited >= limit:
            return False, f"the engine was still not ready after {limit:.0f} s (it is running but does not answer)"
        if say is not None and waited >= next_note:
            say(f"the engine is still starting after {waited:.0f} s (the computer is busy); waiting up to {limit:.0f} s")
            next_note += 60.0
        time.sleep(interval)


_mcp_conn_pool = threading.local()
_MCP_SEND_RETRY_ERRORS = (
    BrokenPipeError,
    ConnectionResetError,
    ConnectionAbortedError,
)


def _close_conn_quietly(obj):
    if obj is not None:
        try:
            obj.close()
        except Exception:
            pass


def _pooled_sock_is_dead(sock):
    """True when an idle pooled keep-alive socket already closed (EOF/error/unexpected unread bytes)."""
    if sock is None:
        return True
    if not isinstance(sock, socket.socket):
        return False
    try:
        if sock.fileno() < 0:
            return True
        r, _, x = select.select([sock], [], [sock], 0)
        return bool(r or x)
    except (OSError, ValueError):
        return True


def _parse_loopback_http(url):
    """Return (host, port, target) for a loopback http:// URL when keep-alive pooling applies, or None."""
    if loopback.urlopen is not _ORIG_LOOPBACK_URLOPEN:
        return None
    try:
        parsed = urllib.parse.urlparse(str(url))
        if (parsed.scheme or "").lower() != "http":
            return None
        host = (parsed.hostname or "").strip("[]")
        if not host:
            return None
        port = 80 if parsed.port is None else parsed.port
    except ValueError:
        return None
    target = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    return host, port, target


def _post_json_keepalive(host, port, target, data, timeout):
    """POST `data` over a thread-local HTTP/1.1 keep-alive connection, retrying once only on pre-response send failure."""
    pool = getattr(_mcp_conn_pool, "conns", None)
    if pool is None:
        pool = {}
        _mcp_conn_pool.conns = pool
    key = (host, port)
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "Connection": "keep-alive"}
    for _ in range(2):
        conn = pool.pop(key, None)
        reused = conn is not None and not _pooled_sock_is_dead(conn.sock)
        if not reused:
            _close_conn_quietly(conn)
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
        else:
            conn.timeout = timeout
            try:
                conn.sock.settimeout(timeout)
            except OSError:
                _close_conn_quietly(conn)
                conn = http.client.HTTPConnection(host, port, timeout=timeout)
                reused = False
        try:
            if not reused and conn.sock is None:
                conn.connect()
                if conn.sock is not None:
                    try:
                        conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    except OSError:
                        pass
            conn.request("POST", target, body=data, headers=headers)
        except _MCP_SEND_RETRY_ERRORS:
            _close_conn_quietly(conn)
            if not reused:
                raise
            continue
        except BaseException:
            _close_conn_quietly(conn)
            raise
        try:
            resp = conn.getresponse()
        except BaseException:
            _close_conn_quietly(conn)
            raise
        try:
            status = resp.status
            body = resp.read()
        except BaseException:
            _close_conn_quietly(resp)
            _close_conn_quietly(conn)
            raise
        conn_hdr = (resp.getheader("Connection") or "").lower()
        keep = (
            not resp.will_close
            and "close" not in conn_hdr
            and (resp.version != 10 or "keep-alive" in conn_hdr or bool(resp.getheader("Keep-Alive")))
            and conn.sock is not None
        )
        if keep:
            pool[key] = conn
        else:
            _close_conn_quietly(resp)
            _close_conn_quietly(conn)
        return status, body


def post_json(url, payload, timeout=RPC_TIMEOUT):
    """POST bytes or a dict to an MCP endpoint -> (HTTP status, reply bytes). Never raises on HTTP errors."""
    if not loopback.is_loopback(url):
        raise ValueError(f"only this computer is called here: {url}")
    data = payload if isinstance(payload, (bytes, bytearray)) else json.dumps(payload, separators=(",", ":")).encode()
    parsed = _parse_loopback_http(url)
    if parsed is not None:
        return _post_json_keepalive(*parsed, data, timeout)
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    try:
        with loopback.urlopen(req, timeout=timeout) as r:        # this computer only, never through a proxy
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _listens(url, timeout=0.2):
    """False when nothing on this computer listens at url. A program that does is connected to at once, however busy it is,
    while Windows needs two seconds to say that nobody is there: every look for an engine's window took that long there,
    with the engine's lock held, and the page's first screen came after four seconds."""
    parsed = _parse_loopback_http(url)
    if parsed is None:
        return True                                      # not looked at here: whoever asks finds out by asking
    try:
        socket.create_connection(parsed[:2], timeout).close()
        return True
    except (OSError, ValueError, OverflowError):
        return False


def answers(url, timeout=1.5):
    """True when an MCP surface answers `initialize` at url."""
    if not _listens(url):
        return False
    try:
        code, raw = post_json(url, {"jsonrpc": "2.0", "id": 0, "method": "initialize",
                                    "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                               "clientInfo": {"name": "hypnomix-app", "version": "1"}}}, timeout)
        return code == 200 and "result" in json.loads(raw or b"{}")
    except Exception:
        return False


SERVER_NAME = "ardour-mcp-http"       # what the engine's own surface calls itself in its `initialize` reply
CORE_TOOLS = ("session_get_info", "tracks_list", "track_get_info")   # an engine always has these


def is_engine(url, timeout=1.5):
    """True when what answers at url is the engine: it calls itself by the engine's name and has its core tools. A window
    this app only attaches to listens on a fixed port that any program can take, so a listener that does not pass is
    not attached to (the name is no proof of who it is, but a stranger that is not even imitating it is turned away)."""
    if not _listens(url):
        return False
    try:
        code, raw = post_json(url, {"jsonrpc": "2.0", "id": 0, "method": "initialize",
                                    "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                               "clientInfo": {"name": "hypnomix-app", "version": "1"}}}, timeout)
        r = (json.loads(raw or b"{}") or {}).get("result") if code == 200 else None
        if not isinstance(r, dict) or str((r.get("serverInfo") or {}).get("name") or "") != SERVER_NAME:
            return False
        code, raw = post_json(url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}, timeout)
        tl = ((json.loads(raw or b"{}") or {}).get("result") or {}).get("tools") if code == 200 else None
        return isinstance(tl, list) and set(CORE_TOOLS) <= {str(t.get("name")) for t in tl if isinstance(t, dict)}
    except Exception:
        return False


# Tools that only read, or move the playhead: every other tool counts as a CHANGE to the session (so does one this list
# has never heard of), and a change makes the session "dirty" until it is saved. Launching or stopping a cue slot is
# playback, like transport_play: it changes nothing the session file keeps. Names are the engine's own
# (`/` is read as `_`). session_quick_snapshot writes another snapshot and leaves the open session as it was.
# meters_get is a read, but its ensure_rms switches every route's meter type, which the session file keeps: on a clean
# session rpc() takes that argument out and sends it with the first change (_without_meter_switch), the Assistant never
# sends it (daw_assist STRIP_ARGS), and anything else that sends it is seen by the engine's own flag (engine_dirty).
# MIDI inputs and MPE (an engine that has them): the port list and a track's MPE setting are reads, and the per-note
# monitor attaches a tap to a MIDI input PORT and detaches it again (midi_monitor_get / midi_monitor_stop): nothing the
# session file keeps, and the engine does not mark its session dirty for it. Port flags (kept in the user's port
# settings, not the session), track input connections (saved with the session) and track_set_mpe are changes.
# Automation and the tempo map: automation_list, automation_get and tempo_get_map only read; a write, a clear, a state
# change, a tempo or meter change are kept in the session file.
# Live warp (an engine that has it): warp_status only reads; warp_set_options sets the unit cache and read-ahead for
# this run of the engine only (not saved, no undo, and the engine does not mark its session changed). A region's warp,
# warp mode, follow-tempo switch and a bake are kept in the session file: changes.
# Plug-in health: the scan status, the blocklist and a rescan belong to the engine's plug-in list on this computer, not
# to the open session, so reading them (the app does, on every connection) or trying a plug-in again never marks it unsaved.
# Ableton Link's state (the page reads it on every load) and a region's effects list only read: never unsaved.
# (scene_list is the engine's scene/list: _events() turns a / in a tool name into _ before it looks here.)
# The record format (engine 0.5.0): Settings -> Record is the app's own setting, sent on every open and when it changes
# (Engine.restore_record_format); the engine leaves a clean session clean for it, so it never makes the session unsaved.
READ_ONLY_TOOLS = frozenset("""
    hello_world session_get_info session_list_snapshots session_quick_snapshot session_autosave session_export_mix export_status
    audio_get_device audio_set_device
    meters_get markers_list midi_note_get_json midi_note_list plugin_get_description plugin_list_available
    region_get_info region_get_peaks region_get_warp track_get_fader track_get_info track_get_regions tracks_list
    transport_get_state transport_play transport_stop transport_goto_start transport_goto_end transport_locate_bbt
    transport_locate_sample transport_next_marker transport_prev_marker transport_set_speed
    device_watch device_unwatch device_response
    playlist_list take_list plugin_get_sidechain group_list meters_stream_info session_get_card track_bounce
    cue_list ab_list cue_launch cue_stop scene_launch
    midi_ports_list track_get_mpe midi_monitor_get midi_monitor_stop
    automation_list automation_get tempo_get_map
    warp_status warp_set_options
    plugin_editor_state plugin_editor_open plugin_editor_close
    plugin_scan_status plugin_blocklist plugin_rescan
    link_get_state region_fx_list region_fx_get_description
    engine_get_latency track_get_latency scene_list vca_list midi_capture_status plugin_inline_display macro_list rack_list
    plugin_get_files io_list_hardware track_get_io track_freeze_state midi_map_list
    transport_set_click midi_note_preview session_list_templates session_save_template
    session_get_record_format session_set_record_format midi_cc_list
""".split())
# Tools the page may not call through POST /mcp: the meter stream's address and token are the app's (daw_meters.py
# relays the stream on the app's own origin), so neither reaches a page or the Assistant.
APP_ONLY_TOOLS = frozenset({"meters_stream_info"})
NEUTRAL_METHODS = ("initialize", "ping", "tools/list", "notifications/", "resources/", "prompts/")


def _events(payload):
    """What a JSON-RPC body (bytes, dict or list) does to the session: [(id, "change" | "save")], in order. A message
    that only reads gives nothing; a body that is not JSON-RPC at all counts as one change."""
    try:
        msg = json.loads(payload) if isinstance(payload, (bytes, bytearray, str)) else payload
    except ValueError:
        return [(None, "change")]
    out = []
    for m in (msg if isinstance(msg, list) else [msg]):
        if not isinstance(m, dict):
            out.append((None, "change"))
            continue
        method = str(m.get("method") or "")
        if method == "tools/call":
            pr = m.get("params") if isinstance(m.get("params"), dict) else {}
            name = str(pr.get("name") or "").replace("/", "_")
            args = pr.get("arguments") if isinstance(pr.get("arguments"), dict) else {}
            if name == "session_save":                     # a save as another snapshot, staying on this one, saves nothing of it
                other = bool(args.get("snapshotName")) and args.get("switchToSnapshot") is not True
                if not other:
                    out.append((m.get("id"), "save"))
            elif name not in READ_ONLY_TOOLS:
                out.append((m.get("id"), "change"))
        elif not any(method == n or (n.endswith("/") and method.startswith(n)) for n in NEUTRAL_METHODS):
            out.append((m.get("id"), "change"))
    return out


METER_SWITCH = ("ensure_rms", "ensureRms")


class AutoUnreadable(ValueError):
    """A body that names an automation tool but cannot be read the way the engine reads it (a name given twice in one
    object, which Python and the engine's parser resolve differently, or text that is not JSON): refused, never sent."""


AUTO_TOOLS = ("automation_write", "automation_clear", "automation_set_state")


def _auto_writes(payload, tool="automation_write"):
    """The automation_write (or automation_clear, automation_set_state) calls in a JSON-RPC body (bytes, dict or list):
    [(id, arguments)]. Every name the engine takes for it counts (automation_write, automation/write,
    automation.write). A body as text is read strictly (AutoUnreadable): a name given twice in one object at any depth
    (the engine's parser keeps the first, Python the last), NaN or Infinity, or a body that is not JSON while it names
    automation or holds an escape. A body that names no automation tool in plain text and has no escape is not
    parsed."""
    if isinstance(payload, (bytes, bytearray, str)):
        raw = payload if isinstance(payload, (bytes, bytearray)) else payload.encode("utf-8", "replace")
        if b"automation" not in raw and b"\\u" not in raw:
            return []
        try:
            text = raw.decode("utf-8")
            payload = json.loads(text, object_pairs_hook=_no_repeats, parse_constant=_no_constant)
        except _Repeated:
            raise AutoUnreadable("a name is given twice in one object of the request (the engine and the app would "
                                 "read it differently)")
        except (UnicodeDecodeError, ValueError):
            raise AutoUnreadable("the request is not JSON the engine and the app read the same way")
    out = []
    for m in (payload if isinstance(payload, list) else [payload]):
        pr = m.get("params") if isinstance(m, dict) and m.get("method") == "tools/call" else None
        if isinstance(pr, dict) and str(pr.get("name") or "").replace("/", "_").replace(".", "_") == tool:
            out.append((m.get("id"), pr.get("arguments") if isinstance(pr.get("arguments"), dict) else {}))
    return out


def _refused(payload, text):
    """The reply to a body that is not sent: each tools/call answered as a tool error with `text` (nothing reached
    the engine, so nothing became unsaved)."""
    if isinstance(payload, (bytes, bytearray, str)):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = {}
    one = lambda m: {"jsonrpc": "2.0", "id": m.get("id") if isinstance(m, dict) else None,
                     "result": {"isError": True, "content": [{"type": "text", "text": text}]}}
    body = [one(m) for m in payload] if isinstance(payload, list) else one(payload)
    return json.dumps(body).encode()


def _without_meter_switch(payload):
    """A body that asks meters_get to switch every route's meter type to one with RMS (the view does once as it
    connects) -> (the same body without that argument, True); any other body -> (it, False). The switch is kept in the
    session file, so on a clean session the engine would call it unsaved though the person changed nothing."""
    if isinstance(payload, (bytes, bytearray, str)):
        if not any(k in (payload if isinstance(payload, str) else payload.decode("utf-8", "replace")) for k in METER_SWITCH):
            return payload, False
        try:
            msg = json.loads(payload)
        except ValueError:
            return payload, False
    else:
        items = payload if isinstance(payload, list) else ([payload] if isinstance(payload, dict) else [])
        has_switch = False
        for m in items:
            pr = m.get("params") if isinstance(m, dict) and m.get("method") == "tools/call" else None
            args = pr.get("arguments") if isinstance(pr, dict) and str(pr.get("name") or "") == "meters_get" else None
            if isinstance(args, dict) and any(args.get(k) for k in METER_SWITCH):
                has_switch = True
                break
        if not has_switch:
            return payload, False
        try:
            msg = json.loads(json.dumps(payload))                # a copy: the caller's body is never changed
        except (TypeError, ValueError):
            return payload, False
    found = False
    for m in (msg if isinstance(msg, list) else [msg]):
        pr = m.get("params") if isinstance(m, dict) and m.get("method") == "tools/call" else None
        args = pr.get("arguments") if isinstance(pr, dict) and str(pr.get("name") or "") == "meters_get" else None
        if isinstance(args, dict) and any(args.get(k) for k in METER_SWITCH):
            for k in METER_SWITCH:
                args.pop(k, None)
            found = True
    if not found:
        return payload, False
    return (json.dumps(msg).encode() if isinstance(payload, (bytes, bytearray, str)) else msg), True


def end_preview(why):
    """Put the Assistant's live 'Hear it' back (nothing happens when none is live). Called before any save or scan."""
    try:
        from hypnomix.app import chat as _chat
        _chat.preview_end(why)
    except ImportError:
        pass


def _failed_ids(code, raw):
    """The ids of the messages in an engine reply that failed (a JSON-RPC error, or a tool result with isError);
    None when the reply cannot be read (taken as: it worked)."""
    if code != 200:
        return True
    try:
        text = (raw or b"").decode("utf-8", "replace")
        if text.lstrip().startswith(("event:", "data:")):                       # SSE framing
            text = "".join(ln[5:] for ln in text.splitlines() if ln.startswith("data:"))
        msg = json.loads(text) if text.strip() else None
    except ValueError:
        return None
    bad = set()
    for m in (msg if isinstance(msg, list) else [msg]):
        if isinstance(m, dict) and (m.get("error") or (isinstance(m.get("result"), dict) and m["result"].get("isError"))):
            bad.add(m.get("id"))
    return bad


# What the engine is given of the app's environment: no keys, tokens or passwords (the engine loads other people's
# plug-ins in its own process), whatever else the app's shell had.
ENV_KEEP = frozenset("""PATH HOME USER LOGNAME LANG LANGUAGE TZ TMPDIR TMP TEMP SHELL TERM __CF_USER_TEXT_ENCODING
                        SYSTEMROOT WINDIR COMSPEC PATHEXT USERPROFILE APPDATA LOCALAPPDATA
                        COMMONPROGRAMFILES COMMONPROGRAMFILES(X86) COMMONPROGRAMW6432
                        PROGRAMFILES PROGRAMFILES(X86) PROGRAMDATA SYSTEMDRIVE
                        HOMEDRIVE HOMEPATH ALLUSERSPROFILE PUBLIC""".split())
ENV_KEEP_UPPER = frozenset(k.upper() for k in ENV_KEEP)
ENV_PREFIXES = ("LC_", "HYPNOMIX_", "ARDOUR_", "JACK_", "PIPEWIRE_", "PULSE_", "XDG_")
ENV_PREFIXES_UPPER = tuple(p.upper() for p in ENV_PREFIXES)
ENV_SECRET = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH", re.I)


def engine_env():
    if os.name == "nt":
        out = {k: v for k, v in os.environ.items()
               if (k.upper() in ENV_KEEP_UPPER or k.upper().startswith(ENV_PREFIXES_UPPER))
               and not ENV_SECRET.search(k)}
        if not any(k.upper() == "PATH" for k in out):
            out["PATH"] = os.defpath
        return out
    out = {k: v for k, v in os.environ.items()
           if (k in ENV_KEEP or k.startswith(ENV_PREFIXES)) and not ENV_SECRET.search(k)}
    out.setdefault("PATH", os.defpath)
    return out


_THIRD_PARTY_PLUGIN_TYPES = frozenset({
    "au", "audiounit", "vst3", "vst", "lxvst", "macvst", "mac-vst", "windows-vst",
})
_PLUGIN_PROCESSOR_TYPES = _THIRD_PARTY_PLUGIN_TYPES | frozenset({
    "lv2", "ladspa", "luaproc",
})
_CRASH_PLUGIN_PATTERNS = (
    re.compile(r"HYPNOMIX WATCHDOG:\s*plug-?in\s+'([^']+)'", re.IGNORECASE),
    re.compile(r"Watchdog:\s*plug-?in\s+'([^']+)'", re.IGNORECASE),
    re.compile(r"Plug-?in\s+'([^']+)'\s+crashed engine", re.IGNORECASE),
    re.compile(r"plugin_loading(?:\.\d+)?\.marker[^\n]*?loading\s+([^\s]+)", re.IGNORECASE),
)
MISSING_MEDIA_MAX = 50


_IPS_IGNORE_NAMES = frozenset({
    "hypnomix-engine", "dyld", "pluginhooksau", "audiotoolbox", "audiotoolboxcore",
    "coreaudio", "corefoundation", "foundation", "appkit", "carbon", "cocoa",
    "libsystem_kernel.dylib", "libsystem_c.dylib", "libsystem_pthread.dylib",
    "libsystem_platform.dylib", "libsystem_malloc.dylib", "libobjc.a.dylib",
    "libc++.1.dylib", "libc++abi.dylib",
})


def _norm_plugin_key(raw):
    """Normalize a plugin display name, bundle name, or dylib name for fuzzy matching
    (e.g. 'izMasterSuite12Core' / 'izMasterSuite12AUHook.component' / 'Master Suite 12' -> 'mastersuite12')."""
    s = str(raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"\.(component|vst3|vst|clap|dylib|bundle|framework)$", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^(?:iz|lib)", "", s, flags=re.IGNORECASE)
    s = re.sub(r"(?:auhook|aucore|vst3hook|vsthook|claphook|core|plugin|au|vst3|vst|clap)$", "", s, flags=re.IGNORECASE)
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _is_third_party_plugin_image(name, path):
    nl = (name or "").strip().lower()
    pl = (path or "").strip().lower()
    if not nl and not pl:
        return False
    if nl in _IPS_IGNORE_NAMES:
        return False
    if any(pl.startswith(p) for p in ("/system/library/", "/usr/lib/", "/usr/bin/")):
        return False
    if "hypnomix.app/" in pl or "hypnomix-engine" in pl or "libardour" in nl or "libevoral" in nl or "libpbd" in nl or "libglib" in nl:
        return False
    if any(tok in pl for tok in ("/plug-ins/", ".component/", ".vst3/", ".vst/", ".clap/", "/application support/")):
        return True
    return False


def _match_session_plugin(session_path, image_name, image_path=""):
    """Match a crashing binary/bundle name against <Processor> plug-ins in `session_path`."""
    candidates = []
    if image_name:
        candidates.append(image_name)
    if image_path:
        for part in Path(image_path).parts:
            if re.search(r"\.(component|vst3|vst|clap)$", part, re.IGNORECASE):
                candidates.append(part)
    cand_norms = [k for k in (_norm_plugin_key(c) for c in candidates) if len(k) >= 3]
    if not cand_norms:
        return image_name or ""
    if session_path:
        try:
            p = Path(str(session_path)).expanduser()
            if p.is_dir():
                p = snapshot(p)
            if p.is_file() and p.suffix.lower() == ".ardour":
                root = ET.parse(p).getroot()
                best_name, best_score = "", 0
                for proc in root.iter("Processor"):
                    ptype = (proc.get("type") or "").strip().lower()
                    if ptype not in _PLUGIN_PROCESSOR_TYPES:
                        continue
                    pname = (proc.get("name") or "").strip()
                    uid = (proc.get("unique-id") or "").strip()
                    pnorm = _norm_plugin_key(pname)
                    if not pnorm:
                        continue
                    for cn in cand_norms:
                        if cn == pnorm:
                            return pname
                        if len(pnorm) >= 4 and (pnorm in cn or cn in pnorm):
                            score = min(len(pnorm), len(cn))
                            if score > best_score:
                                best_score = score
                                best_name = pname
                    if uid and any(uid.lower() in c.lower() for c in candidates):
                        return pname or uid
                if best_name:
                    return best_name
        except Exception:
            pass
    return image_name or (candidates[0] if candidates else "")


def _detect_crashed_plugin_from_ips(session_path=None, since_ts=None, report_dir=None, wait_s=0.0):
    """Inspect recent macOS hypnomix-engine .ips crash reports to identify the exact third-party plug-in on the faulting thread.
    When `wait_s > 0`, polls briefly for macOS ReportCrash to finish flushing the .ips file (usually ~0.5-1.5 s)."""
    rdir = Path(report_dir) if report_dir is not None else (Path.home() / "Library" / "Logs" / "DiagnosticReports")
    if not rdir.is_dir():
        return ""
    cutoff = (float(since_ts) - 5.0) if since_ts else (time.time() - 600.0)
    deadline = time.time() + max(0.0, float(wait_s or 0.0))
    while True:
        try:
            reports = sorted(rdir.glob("hypnomix-engine-*.ips"), key=lambda x: x.stat().st_mtime, reverse=True)
        except OSError:
            return ""
        for rp in reports[:5]:
            try:
                if rp.stat().st_mtime < cutoff:
                    break
                raw = rp.read_text(encoding="utf-8", errors="replace")
                if "\n" not in raw:
                    continue
                body = json.loads(raw.split("\n", 1)[1])
                imgs = body.get("usedImages") or []
                threads = body.get("threads") or []
                fault_idx = int(body.get("faultingThread", 0) or 0)
                if not (0 <= fault_idx < len(threads)):
                    continue
                frames = threads[fault_idx].get("frames") or []
                for fr in frames[:20]:
                    idx = fr.get("imageIndex", -1)
                    if not isinstance(idx, int) or not (0 <= idx < len(imgs)):
                        continue
                    im = imgs[idx] or {}
                    iname = str(im.get("name") or "").strip()
                    ipath = str(im.get("path") or "").strip()
                    if _is_third_party_plugin_image(iname, ipath):
                        return _match_session_plugin(session_path, iname, ipath)
            except Exception:
                continue
        if time.time() >= deadline:
            break
        time.sleep(0.25)
    return ""


def _detect_crashed_plugin(log_lines, env_map=None, session_path=None, since_ts=None):
    """Best-effort identification of the plug-in that crashed the engine from log lines, load markers, or macOS .ips crash logs."""
    for line in reversed(log_lines or ()):
        s = str(line or "")
        for rx in _CRASH_PLUGIN_PATTERNS:
            m = rx.search(s)
            if m:
                val = m.group(1).strip()
                if val:
                    return val
    cfg_roots = []
    if env_map is None:
        env_map = engine_env()
    for key in ("HYPNOMIX_ENGINE_CONFIG", "XDG_CONFIG_HOME"):
        val = (env_map or {}).get(key)
        if val:
            p = Path(val)
            cfg_roots.append(p)
            cfg_roots.append(p / "hypnomix-engine")
    for cfg in cfg_roots:
        if not cfg.is_dir():
            continue
        try:
            markers = sorted(cfg.glob("plugin_loading*.marker"), key=lambda x: x.stat().st_mtime, reverse=True)
            for mk in markers:
                txt = mk.read_text(encoding="utf-8", errors="replace").strip()
                if txt.startswith("loading "):
                    cand = txt[len("loading "):].strip()
                    if cand:
                        return cand
        except OSError:
            pass
    ips_plug = _detect_crashed_plugin_from_ips(session_path=session_path, since_ts=since_ts)
    if ips_plug:
        return ips_plug
    return ""


def _valid_ardour_file(session_path):
    if not session_path:
        return False
    try:
        p = Path(str(session_path)).expanduser()
        return p.suffix.lower() == ".ardour" and autosave_file_ok(p)
    except (OSError, ValueError):
        return False


def write_safe_snapshot(session_path, strip_ids=None, mode="deactivate"):
    """Write a safe copy of `session_path` beside the original.
    - mode="isolate": removes ONLY the plug-in <Processor> elements matching `strip_ids`, leaving every other plug-in
      in the session active and untouched.
    - mode="deactivate" (default): marks every plug-in <Processor> inactive (`active="0"`) so the user can
      re-enable plug-ins one at a time while preserving settings, removing only explicitly matched `strip_ids`.
    - mode="strip": removes third-party plug-in <Processor> elements (used as automatic second-stage fallback if
      loading even a deactivated plug-in DLL crashes) while keeping internal processors untouched.
    Never modifies the original .ardour file and never overwrites an existing safe snapshot.
    Returns (safe_path, affected_names)."""
    if not session_path:
        raise ValueError("no session path provided")
    p = Path(str(session_path)).expanduser()
    if p.is_dir():
        p = snapshot(p)
    if p.suffix.lower() != ".ardour" or not p.is_file():
        raise ValueError(f"not a HypnoDAW session: {p}")
    try:
        tree = ET.parse(p)
    except (ET.ParseError, OSError, UnicodeDecodeError) as e:
        raise ValueError(f"could not read session XML ({p.name}): {e}") from e
    root = tree.getroot()
    if root is None or root.tag != "Session":
        raise ValueError(f"invalid session XML ({p.name}): expected <Session> root")

    strip_raw = [str(x).strip() for x in (strip_ids or ()) if str(x).strip()]
    strip_set = {x.lower() for x in strip_raw}
    strip_norms = {k for k in (_norm_plugin_key(x) for x in strip_raw) if len(k) >= 3}
    affected_names = []

    def _matches_strip(pname, uid):
        if not strip_set:
            return False
        pl = pname.lower()
        ul = uid.lower() if uid else ""
        if pl in strip_set or (ul and ul in strip_set):
            return True
        pnorm = _norm_plugin_key(pname)
        if pnorm and len(pnorm) >= 4:
            for sn in strip_norms:
                if pnorm == sn or pnorm in sn or sn in pnorm:
                    return True
        return False

    def _transform(el):
        for child in list(el):
            if child.tag == "Processor":
                ptype = (child.get("type") or "").strip().lower()
                if ptype in _PLUGIN_PROCESSOR_TYPES:
                    pname = (child.get("name") or "").strip() or (child.get("unique-id") or "").strip() or ptype
                    uid = (child.get("unique-id") or "").strip()
                    matched_strip = _matches_strip(pname, uid)
                    if mode == "isolate":
                        if matched_strip:
                            affected_names.append(pname)
                            el.remove(child)
                            continue
                    elif matched_strip or (mode == "strip" and ptype in _THIRD_PARTY_PLUGIN_TYPES):
                        affected_names.append(pname)
                        el.remove(child)
                        continue
                    else:
                        child.set("active", "0")
                        affected_names.append(pname)
            _transform(child)

    _transform(root)

    if mode == "isolate" and affected_names:
        safe_label = re.sub(r'[\\/:*?"<>|]+', "", affected_names[0]).strip() or "Plug-in"
        base_stem = f"{p.stem} (Without {safe_label})"
    else:
        base_stem = f"{p.stem} (Safe - Plug-ins Off)"
    cand = p.parent / f"{base_stem}.ardour"
    idx = 2
    while cand.exists():
        cand = p.parent / f"{base_stem} ({idx}).ardour"
        idx += 1

    root.set("name", cand.stem)
    tmp = cand.with_name(f".{cand.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        tree.write(str(tmp), encoding="UTF-8", xml_declaration=True)
        os.replace(str(tmp), str(cand))
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return cand, affected_names


_MISSING_MEDIA_CACHE_LOCK = threading.Lock()
_MISSING_MEDIA_CACHE = {}   # (resolved_path_str, limit) -> (ardour_sig, watched_dirs_sig, result_tuple)
_MISSING_MEDIA_CACHE_MAX = 32


def _stat_mtime_ns_safe(path_obj):
    try:
        return os.stat(path_obj).st_mtime_ns
    except OSError:
        return -1


def find_missing_media(session_path, limit=MISSING_MEDIA_MAX):
    """Fast stat-only check of audio <Source> entries in an .ardour session against interchange/<name>/audiofiles/
    and session-local media folders. Cached by .ardour (mtime_ns, size) + watched audio folder mtimes so repeated
    status polls skip XML parsing when nothing on disk changed."""
    if not session_path:
        return []
    try:
        p = Path(str(session_path)).expanduser()
        if p.is_dir():
            try:
                p = snapshot(p)
            except ValueError:
                return []
        if p.suffix.lower() != ".ardour":
            return []
        st_ar = os.stat(p)
        if not stat.S_ISREG(st_ar.st_mode):
            return []
    except (OSError, ValueError):
        return []

    ar_sig = (st_ar.st_mtime_ns, st_ar.st_size)
    cache_key = (str(p.resolve()), int(limit))
    with _MISSING_MEDIA_CACHE_LOCK:
        hit = _MISSING_MEDIA_CACHE.get(cache_key)
    if hit is not None and hit[0] == ar_sig:
        watched_paths, prev_mtimes, cached_missing = hit[1], hit[2], hit[3]
        if all(_stat_mtime_ns_safe(wp) == pm for wp, pm in zip(watched_paths, prev_mtimes)):
            return list(cached_missing)

    try:
        tree = ET.parse(p)
        root = tree.getroot()
    except (ET.ParseError, OSError, UnicodeDecodeError):
        return []
    if root is None:
        return []

    sources_el = root.find("Sources")
    if sources_el is None:
        return []

    session_dir = p.parent
    search_dirs = []
    watched_set = [session_dir]
    inter = session_dir / "interchange"
    if inter.is_dir():
        watched_set.append(inter)
        try:
            for sub in sorted(inter.iterdir()):
                if sub.is_dir():
                    af = sub / "audiofiles"
                    if af.is_dir():
                        search_dirs.append(af)
                        watched_set.append(af)
        except OSError:
            pass
    for extra in (session_dir / "externals", session_dir / "sounds", session_dir / "audiofiles", session_dir):
        if extra.is_dir():
            search_dirs.append(extra)
            if extra is not session_dir:
                watched_set.append(extra)

    # Pre-index filenames inside each search_dir with a single os.scandir pass (O(1) lookup per Source!)
    dir_files = []
    for d in search_dirs:
        names_set = set()
        try:
            with os.scandir(d) as it:
                for ent in it:
                    names_set.add(ent.name)
        except OSError:
            pass
        dir_files.append((d, names_set))

    ext_parents = set()
    missing = []
    seen = set()
    for src in sources_el.findall("Source"):
        typ = (src.get("type") or "audio").strip().lower()
        if typ != "audio":
            continue
        name = (src.get("name") or "").strip()
        origin = (src.get("origin") or "").strip()
        if not name:
            continue
        found = False
        for cand in (name, origin):
            if not cand or netpath.elsewhere(cand, session_dir):     # another computer is never asked
                continue
            norm = cand.replace("\\", "/")
            cp = Path(norm)
            try:
                if cp.is_absolute():
                    ext_parents.add(cp.parent)
                    if cp.is_file():
                        found = True
                        break
                elif (session_dir / cp).is_file():
                    found = True
                    break
            except OSError:
                pass
        if not found and not netpath.elsewhere(name, session_dir):
            norm_name = name.replace("\\", "/")
            rel_name = Path(norm_name)
            if not rel_name.is_absolute():
                base_name = rel_name.name
                has_slash = "/" in norm_name
                for d, names_set in dir_files:
                    try:
                        if base_name in names_set and (d / base_name).is_file():
                            found = True
                            break
                        if has_slash and (d / rel_name).is_file():
                            found = True
                            break
                    except OSError:
                        pass
        if not found:
            display = Path(name.replace("\\", "/")).name or name
            if display not in seen:
                seen.add(display)
                missing.append(display)
                if len(missing) >= limit:
                    break

    for ep in sorted(ext_parents, key=str):
        watched_set.append(ep)
    watched_paths = tuple(watched_set)
    watched_mtimes = tuple(_stat_mtime_ns_safe(wp) for wp in watched_paths)
    res_tuple = tuple(missing)
    with _MISSING_MEDIA_CACHE_LOCK:
        if len(_MISSING_MEDIA_CACHE) >= _MISSING_MEDIA_CACHE_MAX:
            _MISSING_MEDIA_CACHE.clear()
        _MISSING_MEDIA_CACHE[cache_key] = (ar_sig, watched_paths, watched_mtimes, res_tuple)
    return missing


class Busy(RuntimeError):
    """Another start, stop, restart or open is in progress (HTTP 409)."""


class Engine:
    """One engine process (or one attached window), started, watched and stopped by the app."""

    def __init__(self, binary=None, attach_url=None):
        self._binary = binary                      # None: look it up each time (it may be installed later)
        self._last_binary = None                   # last engine binary we spawned: fallback on restart if lookup flickers
        self.attach_url = attach_url or os.environ.get("HYPNOMIX_ENGINE_URL") or ATTACH_URL
        self.lock = threading.RLock()
        self._op = threading.Lock()                # held while a process is stopped and the next one started: one at a time
        self.proc = None
        self.mode = None                           # "engine" (ours) | "attached" (someone else's window) | None
        self.state = "stopped"                     # stopped | starting | running | attached | crashed | exited | failed
        self.port = None
        self.session = None                        # what the engine was asked to open (a path), or a new one
        self._disk = (None, None)                  # (the song's path, its file as this app opened or saved it last)
        self.new = None                            # (folder, name) for a new session
        self.made = None                           # the session file this app made new and has had open since (not one opened again)
        self.error = ""
        self.log = []
        self._said, self._said_n = None, 0          # the last log line and how many times in a row it came
        self.restarts = []                         # times of automatic restarts
        self.started = 0.0
        self._stopping = False
        self._gen = 0                              # which process a watcher thread belongs to
        self._failed = ""                          # the engine's own ERROR line, if it printed one
        self._want = None                          # the port this process was told to listen on: READY must name it
        self._tools = (0.0, None)
        self.dummy = False                         # started on the Dummy backend because no audio device would start
        self.notice = ""                           # a plain note for the DAW view (why there is no sound)
        self.hung_plugin = False                   # True after exit code 75 (audio thread hung by a plug-in)
        self.hung_at = 0.0                         # when that exit 75 was seen: the page tells one hang from the next
        self.backend = ""                          # the backend the engine said it runs on (its READY line)
        self.dirty = False                         # a changing call went through since the last save (or since it started)
        self._imports = 0                          # session_import_audio calls in flight: the engine answers nothing else meanwhile
        self._imports_lock = threading.Lock()
        self._stems_kept = False                   # tracks were written out as stems: see _give_up_names
        self._edits = 0                            # changes so far: a save only clears what it saw
        self.edirty = False                        # the engine's OWN unsaved flag, as last read (changes made without the app)
        self._eseen = 0.0                          # when it was last read (or last tried)
        self._saves = 0                            # saves so far: a look that started before a save is older than it
        self._meters_wanted = False                # the view's RMS meter switch, held back while the session is clean
        self._autosave_live = False                # True after an autosave tick in this live process (prevents false recovery prompt while running)
        self._last_autosave_at = 0.0
        self._autosave_probe = None                # (engine url, tool that autosaves, or "none") for this connection
        self._pending_expected = False             # a .pending copy was there at start: an engine 0.4.0+ loads it by itself
        self._pending_loaded = False               # ... and this engine does (it has session_autosave): the unsaved badge stays on
        self._exit_line = None                     # (exit code, signal) the engine said on stderr before it stopped
        self._recovery_notice = ""                  # the restart note, cleared by the next Save like LOST_NOTICE
        self._recovery_session = None               # session path that _recovery_notice applies to
        self._last_exit = None                     # plain cause of the last stop by itself, shown after the restart
        self._drained = threading.Event()          # set when the engine's stderr has been read to its end
        self.load_crashed = False                  # True when the engine crashed before reaching READY
        self.load_crashed_at = 0.0
        self.crashed_plugin = ""                   # plug-in blamed for a load crash / watchdog hang when known
        self.safe_mode_active = False              # True when running on a safe snapshot created by open-safe
        self._safe_mode_tier = 0                   # 0 = normal, 1 = deactivated plugins (active="0"), 2 = stripped fallback
        self._safe_snapshot_path = None
        self._last_crash_reported_at = 0.0
        self._au_scan_timer = None                 # deferred background plug-in scan timer (cancelled on stop/restart)

    # ---------------------------------------------------------------- where
    def binary(self):
        if self._binary:
            return Path(self._binary)
        found = find_engine()
        if found is not None:
            return found
        if self._last_binary and Path(self._last_binary).is_file():
            return Path(self._last_binary)
        return None

    def url(self):
        if self.mode == "engine" and self.port:
            return f"http://127.0.0.1:{self.port}/mcp"
        if self.mode == "attached":
            return self.attach_url
        return None

    def connected(self):
        return self.state in ("running", "attached") and bool(self.url())

    # ---------------------------------------------------------------- start / stop
    @contextlib.contextmanager
    def _transition(self):
        """One program is started, stopped or replaced at a time; a second request is told so, not queued."""
        if not self._op.acquire(blocking=False):
            raise Busy("the engine is being started, stopped or opened on a session right now: wait a moment and try again")
        try:
            yield
        finally:
            self._op.release()

    def start(self, session=None, new=None, wait=True, _restart_gen=None):
        """Start our engine (on a session, a new one, or none). Without an engine program, attach instead."""
        if session:
            session = snapshot(session)                # a folder works too (`--session DIR`, /api/daw/start)
            _on_this_computer(session)
        if _restart_gen is None:
            _clear_m4l_pause()
            self.hung_plugin, self.hung_at = False, 0.0   # a start the person asked for: the last hang is old news
            self._device_fallback_tried = False
            self._override_output_device = None
            self._override_input_device = None
            self._override_sample_rate = None
            self._sample_rate_fallback_tried = False
            self._active_output_device = ""
        try:
            with self._transition():
                spawned = self._spawn(session, new, _restart_gen)
        except Busy:
            if _restart_gen is not None:               # the watcher's own restart: the person's request does it instead
                return self.status()
            raise
        return self._await(spawned, wait)

    def _cwd(self):
        """The engine's working folder: the session's own (never the app's)."""
        c = Path(self.new[0]) if self.new else Path(self.session).parent if self.session else None
        return str(c) if c is not None and c.is_dir() else tempfile.gettempdir()

    def _spawn(self, session=None, new=None, _restart_gen=None):
        """Start the process (the caller holds the transition) -> (generation, process), or None when nothing was started
        (attached, already running, no session yet, the program would not start): the status says which."""
        with self.lock:
            if _restart_gen is not None and (self._stopping or _PAUSED_FOR_M4L or _restart_gen != self._gen):
                return None                            # stopped, paused for M4L, or opened elsewhere while the crash was handled
            b = self.binary()
            if b is None:
                self.attach()
                return None
            if self.proc and self.proc.poll() is None:
                if session is not None and str(session) != self.session:
                    raise RuntimeError(f"the engine is running on {Path(self.session or '').name or 'another session'}: "
                                       "use Open to change the session")
                return None
            prev_session, prev_new = self.session, self.new
            if session is not None or new is not None:   # only a start that spawns changes what a restart would reopen
                self.session, self.new = (str(session) if session else None), (tuple(new) if new else None)
                self.made = None
            if not self.session and not self.new:      # the engine needs a session to run: wait for New / Open
                self.mode, self.state, self.port, self.error = None, "stopped", None, NO_SESSION
                return None
            self.mode, self.state, self.port, self.error = "engine", "starting", None, ""
            self._stopping = False
            self._failed = ""
            lost = bool(_restart_gen is not None and (self.dirty or self.edirty))   # the engine died with changes the file does not have
            if self.session and not self.new:
                set_aside_stale_pending(self.session)  # from before the last save: never loaded over the saved file
            choice = recovery_choice(self.session) if (self.session and not self.new) else None
            cause_note, self._last_exit = (self._last_exit if _restart_gen is not None else None), None
            self._exit_line, self._drained = None, threading.Event()
            if _restart_gen is None and (session is not None or new is not None):
                if self.session != prev_session or self.new != prev_new:
                    self.notice = ""                   # another session was opened on purpose: clear notices from the old one
                    self._recovery_notice = ""
                    self._recovery_session = None
                    self.load_crashed = False
                    self.load_crashed_at = 0.0
                    self.crashed_plugin = ""
                    if not (self._safe_snapshot_path and self.session == self._safe_snapshot_path):
                        self.safe_mode_active = False
                        self._safe_mode_tier = 0
                        self._safe_snapshot_path = None
                elif self.notice in (LOST_NOTICE, self._recovery_notice) or self.notice.startswith("Could not open "):
                    self.notice = ""
                    self._recovery_notice = ""
                    self._recovery_session = None
            self._clean()                              # a session just loaded has nothing unsaved
            self._autosave_live = False                # any older .autosave.ardour from a prior run is eligible for recovery check
            self._autosave_probe = None                # a new process: find the autosave tool again
            self._pending_expected = self._pending_loaded = False
            if choice == "autosave":
                pp = pending_path_for(self.session)    # the newest valid copy wins: the older .pending must not load over the autosave
                if pp is not None:
                    pp.unlink(missing_ok=True)
            elif choice == "pending":
                self._pending_expected = True          # decided after READY, by what this engine can do (see _check_pending)
            if cause_note is not None:
                amt = 0.0
                if choice == "autosave":
                    try:
                        amt = autosave_path_for(self.session).stat().st_mtime
                    except OSError:
                        pass
                note = restart_notice(cause_note, choice, lost, amt)
                if note:
                    self.notice = note
                self._recovery_notice = note if choice is not None else ""
                self._recovery_session = self.session if self._recovery_notice else None
            elif lost and choice != "autosave":
                self.notice = LOST_NOTICE if choice is None else restart_notice("", choice, lost)
                self._recovery_notice = self.notice if choice is not None else ""
                self._recovery_session = self.session if self._recovery_notice else None
            args = extra_args()
            port = free_port()
            base = [str(b), "--port", str(port), "--parent-pid", str(os.getpid())]         # stops if the app dies
            if "--no-websockets" not in args:
                base.append("--no-websockets")
            argv = base + args
            if self.dummy and not chose_backend(args):
                argv = base + without_devices(args) + ["-b", DUMMY]   # no sound; everything else works
            elif not self.dummy:
                argv += audio_args(args)
                if getattr(self, "_override_output_device", None):
                    argv = _replace_device_arg(argv, "--output-device", self._override_output_device)
                if getattr(self, "_override_input_device", None):
                    argv = _replace_device_arg(argv, "--input-device", self._override_input_device)
                if getattr(self, "_override_sample_rate", None):
                    argv = _replace_device_arg(argv, "-r", str(self._override_sample_rate))
                if sys.platform == "darwin":
                    eff_out = _extract_opt_value(argv, "--output-device")
                    self._active_output_device = str(eff_out or "").strip()
                    if eff_out and eff_out.strip().lower() not in ("default", "none"):
                        # Fast pre-spawn check (~5 ms): if a saved Bluetooth/external output is currently offline,
                        # fall back to the Mac's default output immediately instead of waiting 30+ s for the engine
                        # to load all session plugins, fail to open CoreAudio, and reload everything a second time.
                        try:
                            raw_ca = daw_audio._ca_list_raw_devices()
                        except Exception:
                            raw_ca = []
                        if raw_ca:
                            has_out = any(
                                d.get("out_streams", 0) > 0 and str(d.get("name") or "").strip().lower() == eff_out.strip().lower()
                                for d in raw_ca
                            )
                            if not has_out:
                                fb_out = default_output()
                                if fb_out and fb_out.strip().lower() != eff_out.strip().lower():
                                    self._say(f'(Pre-spawn check: "{eff_out}" is offline — using "{fb_out}")')
                                    self.notice = f'"{eff_out}" is not connected — automatically switched audio output to "{fb_out}".'
                                    eff_out = fb_out
                                    self._active_output_device = eff_out
                                    argv = _replace_device_arg(argv, "--output-device", eff_out)
                        bridge = daw_audio.ensure_coreaudio_output_bridge(eff_out)
                        if bridge:
                            argv = _replace_device_arg(argv, "--output-device", bridge)
                            self._say(f'(CoreAudio Bluetooth bridge: "{eff_out}" → "{bridge}")')
            if self.new:                               # after "--" a name is a name, never an option
                argv += ["--new"]
                if len(self.new) > 2 and self.new[2]:
                    argv += ["--template", str(self.new[2])]
                argv += ["--", str(Path(self.new[0]) / self.new[1]), self.new[1]]
            elif self.session:
                sp = Path(self.session)
                argv += ["--", str(sp.parent), sp.stem]
            self._say("$ " + " ".join(shlex.quote(a) for a in argv))
            try:
                # Sync Lua scripts into mutable engine kits, but never mutate a signed macOS .app/Contents/ bundle at runtime.
                _b_parts = Path(b).resolve().parts
                _in_signed_app = any(p.endswith(".app") for p in _b_parts) and "Contents" in _b_parts
                if not _in_signed_app:
                    from hypnomix.ardour import sync_studio_scripts
                    sync_studio_scripts(b, ignore_errors=True)
            except Exception:
                pass
            try:
                from hypnomix.core import tools
                kw = dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                          env=engine_env(), cwd=self._cwd(), **tools.no_window_kwargs())
                if os.name == "nt":
                    kw["creationflags"] = kw.get("creationflags", 0) | subprocess.CREATE_NEW_PROCESS_GROUP
                else:
                    kw["start_new_session"] = True
                self.proc = subprocess.Popen(argv, **kw)
            except OSError as e:
                self.state, self.error, self.mode = "failed", f"could not start {b.name}: {e}", None
                return None
            self.started = time.time()
            self._last_binary = Path(b)
            self._gen += 1
            self._want = port
            gen, proc = self._gen, self.proc
            try:
                from hypnomix.app import engine_addon
                engine_addon.mark_running(b, proc.pid)   # so another process (the command line, the Assistant) can see it runs
            except Exception:
                pass
        for target in (self._read, self._drain, self._deadline):
            threading.Thread(target=target, args=(proc, gen), daemon=True).start()
        return gen, proc

    def _await(self, spawned, wait):
        if spawned is not None and wait:
            t = time.time()
            limit = READY_TIMEOUT * (1 + SLOW_START_FACTOR) + 15       # (a second, slower try on the Dummy backend)
            while time.time() - t < limit and self.state == "starting":
                time.sleep(0.05)
            if self.state == "starting":
                self.error = f"the engine did not say it was ready within {limit:.0f} s"
        return self.status()

    def _deadline(self, proc, gen):
        """A start that is not ready within READY_TIMEOUT: killed, then once more on the Dummy backend if the audio
        device may be what hangs (nothing in the arguments chose a backend), else reported as failed. A start already
        on the Dummy backend cannot be waiting on a device, so it is a busy computer or a big session: it gets
        READY_TIMEOUT * SLOW_START_FACTOR while it runs. Either way the log says every half READY_TIMEOUT (a minute)
        that it is still starting."""
        try:
            argv = list(proc.args) if isinstance(proc.args, (list, tuple)) else []
        except Exception:
            argv = []
        on_dummy = bool(self.dummy) or backend_in_args(argv) == DUMMY
        limit = READY_TIMEOUT * SLOW_START_FACTOR if on_dummy else READY_TIMEOUT
        t = time.time()
        next_note = READY_TIMEOUT / 2
        while time.time() - t < limit:
            time.sleep(0.1)
            with self.lock:
                if gen != self._gen or self.state != "starting" or proc.poll() is not None:
                    return
                waited = time.time() - t
                if waited >= next_note and waited < limit:
                    self._say(f"(the engine is still starting after {waited:.0f} s: a big session or a busy computer; "
                              f"waiting up to {limit:.0f} s)")
                    next_note += READY_TIMEOUT / 2
        with self.lock:
            if gen != self._gen or self.state != "starting":
                return
            self._gen += 1                             # its reader lets go: ending it now is not a crash
            new_gen = self._gen
            fallback = not self.dummy and not chose_backend(extra_args())
            if fallback:
                self.dummy = True
                self.notice = (f"The audio device did not answer within {READY_TIMEOUT:.0f} s, so the engine runs "
                               "without sound (the Dummy backend): the session, edits, waveforms and exports all "
                               "work. Choose another output in System Settings → Sound, then press Restart.")
                self._say("(the audio device did not answer: starting the engine again on the Dummy backend)")
            else:
                # no process is the engine's any more in the same moment the state says "failed" (the status of a start that
                # was waiting would otherwise name the pid of a process that is being killed); it is killed just below
                self.state, self.mode, self.port, self.proc = "failed", None, None, None
                self.error = (f"the engine was not ready within {limit:.0f} s, so it was stopped: press Restart "
                              "to try again (a different audio device or backend may help)")
                self._say("(the engine was not ready in time: stopped)")
        self._signal(proc, getattr(signal, "SIGKILL", 9))
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            pass
        with self.lock:
            if self.proc is proc:
                self.proc = None
        if fallback:
            self.start(wait=False, _restart_gen=new_gen)

    def attach(self):
        """Use a HypnoDAW window that is already running (its MCP surface on), without owning it."""
        with self.lock:
            if self.mode == "engine" and self.proc and self.proc.poll() is None:
                return self.status()
            # nobody there is known at once; a busy computer can keep a real window from answering in time, so a
            # listener gets one patient second look before it counts as somebody else
            there = _listens(self.attach_url)
            if there and (is_engine(self.attach_url) or is_engine(self.attach_url, timeout=5)):
                if self.mode != "attached":
                    self._clean()
                self.mode, self.state, self.error = "attached", "attached", ""
            else:
                self.mode, self.state = None, "stopped"
                # plain words for a beginner; the address is named only when something else answers there
                self.error = (NO_ENGINE_YET + " yet. Add it in Setup → Extras. If a HypnoDAW window is already open, switch on "
                              "Preferences → Control Surfaces → MCPHttp in it, and HypnoMix uses that window."
                              + (f" Another program answers at {self.attach_url}; it was left alone."
                                 if there and answers(self.attach_url, timeout=0.4) else ""))
            return self.status()

    @staticmethod
    def _shutdown_hypnojam():
        try:
            from hypnomix.app import daw_hypnojam
            fn = getattr(daw_hypnojam, "shutdown", None)
            if callable(fn):
                fn()
        except Exception:
            pass

    @staticmethod
    def _shutdown_collab():
        """Quitting the app: close the Studio Wi-Fi link and stop watching for bandmates' takes. (Only stopping the
        engine keeps the shared link alive.)"""
        mod = sys.modules.get("hypnomix.app.daw_collab_bridge")        # never used in this run: nothing to stop
        try:
            if mod is not None:
                mod.shutdown()
        except Exception:
            pass

    def stop(self, timeout=8.0):
        with self._transition():
            self._stop(timeout)
            with self.lock:
                self.safe_mode_active = False
                self._safe_snapshot_path = None
            self._shutdown_hypnojam()
            return self.status()

    def shutdown(self):
        """The app is quitting: stop the engine whether or not another request is in the middle of something. It is
        quick (4 s at the most: the updater's helper waits 10 s for the app before it ends it)."""
        got = self._op.acquire(timeout=1.0)
        try:
            self._stop(2.0, kill_wait=1.0)
        finally:
            try:
                daw_audio.destroy_coreaudio_output_bridge()
            except Exception:
                pass
            self._shutdown_hypnojam()
            self._shutdown_collab()
            if got:
                self._op.release()

    def _stop(self, timeout=8.0, kill_wait=5.0):
        with self.lock:
            if self.mode == "attached":
                self.mode, self.state = None, "stopped"   # we let go of it; the window itself keeps running
                self._clean()
                return self.status()
            self._stopping = True
            self._cancel_au_scan_timer()
            p = self.proc
            clean_sess = self.session if (self.mode == "engine" and self.session and not self.dirty and not self.edirty
                                          and not self._pending_expected and not self._pending_loaded
                                          and not self.load_crashed) else None
        if p and p.poll() is None:
            self._signal(p, signal.SIGTERM)            # its own process group (start_new_session): it and what it started
            try:
                p.wait(timeout)
            except subprocess.TimeoutExpired:
                self._signal(p, getattr(signal, "SIGKILL", 9))
                try:
                    p.wait(kill_wait)
                except subprocess.TimeoutExpired:
                    pass
        if p and os.name != "nt":                      # whatever of its group is still there (a launcher script ended
            self._signal(p, getattr(signal, "SIGKILL", 9))   # first, an engine hung while shutting down) goes too
        if p:
            try:
                from hypnomix.app import engine_addon
                engine_addon.clear_running(p.pid)
            except Exception:
                pass
        with self.lock:
            if self.proc is p:                         # (not a newer one: only the process that was signalled is let go)
                self.proc, self.mode, self.port, self.state = None, None, None, "stopped"
                self._clean()
        if clean_sess:
            autosave_clear(clean_sess)                 # stopped with nothing unsaved: an old sidecar must not offer stale work
        return self.status()

    @staticmethod
    def _signal(p, sig):
        try:
            if os.name == "nt":
                if sig == getattr(signal, "SIGKILL", 9):
                    try:
                        from hypnomix.core import tools as _tools
                        subprocess.run(
                            ["taskkill", "/T", "/F", "/PID", str(p.pid)],
                            capture_output=True, timeout=5, **_tools.no_window_kwargs(),
                        )
                    except Exception:
                        pass
                    p.kill()
                else:
                    ctrl_break = getattr(signal, "CTRL_BREAK_EVENT", None)
                    if ctrl_break is not None and hasattr(p, "send_signal"):
                        try:
                            p.send_signal(ctrl_break)
                            return
                        except (ProcessLookupError, PermissionError, OSError, ValueError, TypeError, AttributeError):
                            pass
                    p.terminate()
            else:
                try:
                    os.killpg(p.pid, sig)
                except (ProcessLookupError, PermissionError, TypeError, AttributeError):
                    p.kill() if sig == getattr(signal, "SIGKILL", 9) else p.terminate()
        except (ProcessLookupError, PermissionError, OSError, TypeError, AttributeError):
            pass

    def restart(self):
        if self.mode == "attached":
            raise RuntimeError("attached to a HypnoDAW window the app did not start: restart it there")
        _clear_m4l_pause()
        with self._transition():
            self._stop()
            self.dummy, self.notice = False, ""        # Restart tries the chosen audio device again,
            self._recovery_notice = ""
            self._recovery_session = None
            self._device_fallback_tried = False        # not the one an earlier missing-device fallback picked
            self._override_output_device = None
            self._override_input_device = None
            self._override_sample_rate = None
            self._sample_rate_fallback_tried = False
            self._active_output_device = ""
            sess = last_session() if (self.session is None and self.new is None) else None
            spawned = self._spawn(session=sess)
        return self._await(spawned, True)

    def open(self, path):
        """Open a session: start the engine on it (restarting ours if it runs another one)."""
        p = snapshot(path)
        _on_this_computer(p)
        _clear_m4l_pause()
        kit_fixes = []
        if self.binary() is None:
            self.attach()
            raise RuntimeError("attached to a HypnoDAW window: open the session in that window (Session → Open)")
        prev = self.session if self.mode == "engine" else None
        with self._transition():
            self._stop()
            try:  # drum kits an older import pointed at a SoundFont that was never written play silence:
                # point them at the kit that is there (after the stop, so the engine cannot save over it)
                from hypnomix.project import drum_kit as _DK
                kit_fixes = _DK.repair_missing_kits(p)
            except Exception:
                kit_fixes = []
            spawned = self._spawn(session=p)
        st = self._await(spawned, True)
        if st["state"] == "failed" and prev and prev != str(p) and Path(prev).is_file():
            # the engine refused the new session: the one that was open is opened again, and the refusal is said
            why = st["error"]
            with self._transition():
                self._stop()
                spawned = self._spawn(session=Path(prev))
            st = self._await(spawned, True)
            if st["state"] == "running":
                with self.lock:
                    self.notice = f"Could not open {p.name} ({why}): {Path(prev).name} is open again."
                st = self.status()
        elif kit_fixes and st["state"] == "running":
            with self.lock:
                self.notice = (f"Fixed {len(kit_fixes)} silent drum kit(s) from an older import: "
                               + ", ".join(n for n, _o, _n in kit_fixes) + f" (backup: {p.name}.pre-kit-repair.bak).")
        return st

    @staticmethod
    def check_new(folder, name):
        """The (folder, name) of a new session, or ValueError saying what is wrong with them (nothing is touched)."""
        name = str(name).strip()
        if not name or re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or name.startswith(("-", ".")):
            raise ValueError("give the new session a name without / \\ : * ? \" < > |, that does not start with - or .")
        if len(name.encode("utf-8")) > 200:
            raise ValueError("that session name is too long")
        _fits(folder)
        try:
            d = Path(str(folder)).expanduser().absolute()     # absolute: the engine starts inside this folder
            if (d / name).exists():
                raise ValueError(f"{d / name} already exists: open it instead, or choose another name")
            if d.exists() and not d.is_dir():
                raise ValueError(f"{d} is not a folder")
            # the engine makes the missing folders: the nearest one that exists must be a folder it can write in, or it
            # fails only after the open session was closed
            near = d
            while not near.exists() and near.parent != near:
                near = near.parent
            if not near.is_dir():
                raise ValueError(f"{near} is not a folder")
            if not os.access(near, os.W_OK | os.X_OK):
                raise ValueError(f"cannot make the session folder in {near} (no permission to write there): "
                                 "choose another folder")
        except (OSError, RuntimeError) as e:          # a folder name too long for the disk, a home that cannot be found
            raise ValueError(f"not a usable folder ({getattr(e, 'strerror', None) or e})") from None
        return str(d), name

    def new_session(self, folder, name, template=None):
        d, n = self.check_new(folder, name)
        _clear_m4l_pause()
        tpl = str(template).strip() if template else ""
        new = (d, n, tpl) if tpl else (d, n)
        if self.binary() is None:
            self.attach()
            if self.mode != "attached":              # nothing answered either: there is no engine at all, so say that
                try:
                    from hypnomix.app import engine_addon
                    s = engine_addon.state()
                    how = "the Add HypnoDAW button is in Setup" if s["available"] else s["message"]
                except Exception:
                    how = "see Setup"
                raise RuntimeError("no engine is installed on this computer, so there is nothing to make a new session in "
                                   f"(HypnoDAW: {how})")
            raise RuntimeError("attached to a HypnoDAW window: make the new session in that window (Session → New)")
        with self._transition():
            self._stop()
            spawned = self._spawn(new=new)
        return self._await(spawned, True)

    # ---------------------------------------------------------------- unsaved work
    def unsaved(self):
        """Is there work in the engine this app started that Stop, Restart, Open or New would lose? The app's own count,
        or the engine's own flag (a change a command made over the engine's port never passed the app), read at most
        every ENGINE_DIRTY_TTL seconds like the page poll's. Never for a window the app only attached to (it is not
        the app's to protect)."""
        if not (self.mode == "engine" and self.state in ("running", "starting")):
            return False
        return bool(self.dirty or self.engine_dirty())

    def _clean(self):
        """Nothing unsaved: a session just started or opened, or one let go of (the app's count and the engine's flag)."""
        self.dirty, self._edits = False, 0
        self.edirty, self._eseen = False, 0.0
        self._meters_wanted = False

    def engine_dirty(self, max_age=ENGINE_DIRTY_TTL):
        """The engine's own unsaved flag (session_list_snapshots "dirty": its Session::dirty()), read when the last
        reading is older than max_age seconds (0: now). Read-only on the engine. When it does not answer, or is an
        older engine that does not say, the last reading stands (False for a session just opened): an error is no
        information, never a reason to block or to clear. Only for an engine this app started (never an attached
        window); the engine's flag never clears the app's own count. Read only by unsaved() and GET /api/daw/state."""
        if not (self.mode == "engine" and self.state == "running" and self.url()):
            return False
        if max_age and time.time() - self._eseen < max_age:
            return self.edirty
        if not self.dirty and time.time() - getattr(self, "_saved_at", 0.0) < 2.5:
            return False
        saves = self._saves
        value = None
        try:
            r = self.call("tools/call", {"name": "session_list_snapshots", "arguments": {}}, timeout=ENGINE_DIRTY_TIMEOUT) or {}
            sc = r.get("structuredContent") if isinstance(r, dict) and not r.get("isError") else None
            value = sc.get("dirty") if isinstance(sc, dict) else None
        except Exception:
            pass
        with self.lock:
            self._eseen = time.time()
            if isinstance(value, bool) and saves == self._saves:   # a save that went through meanwhile is newer than this
                self.edirty = value
            out = self.edirty
        return out

    def _switch_meters(self):
        """The view's RMS meter switch, held back while the session was clean, goes in once there is unsaved work anyway
        (the next save keeps it with the person's changes)."""
        with self.lock:
            if not self._meters_wanted:
                return
            self._meters_wanted = False
        try:
            self.call("tools/call", {"name": "meters_get", "arguments": {"ensure_rms": True}}, timeout=ENGINE_DIRTY_TIMEOUT)
        except Exception:
            pass

    def save(self):
        """Save the open session through the engine (session_save) -> the status. RuntimeError when it did not work."""
        if not self.connected():
            raise RuntimeError("the engine is not running: there is nothing to save")
        end_preview("the session is being saved")       # a value the Assistant's Hear it is trying must not be written into the person's file
        r = self.call("tools/call", {"name": "session_save", "arguments": {}}, timeout=60) or {}
        if r.get("isError"):
            raise RuntimeError(((r.get("content") or [{}])[0].get("text")) or "the engine could not save the session")
        with self.lock:
            self.dirty = False
            self.edirty = False
            self._eseen = time.time()
            self._saved_at = self._eseen
            self._saves += 1
            rn = getattr(self, "_recovery_notice", "")
            if self.notice == LOST_NOTICE or (rn and self.notice == rn):
                self.notice = ""
            self._recovery_notice = ""
            self._recovery_session = None
            self._pending_expected = self._pending_loaded = False      # saved: the engine removes its recovery copy
            self._autosave_live = False
        autosave_clear(self.session)
        return self.status()                           # (the session's path was read back in _rpc_send, after the session_save)

    def _note_disk(self):
        self._disk = (self.session, _file_state(self.session))

    def _keep_other_version(self):
        """Called before a save: when somebody else wrote the song's file since this app opened or saved it (a second copy
        of the app, another computer that shares the folder), that version is kept beside the song, not lost under ours."""
        path, was = self._disk
        now = _file_state(path) if was and path == self.session else None
        if not now or now[0] == was[0] or now[1] == was[1]:
            return
        from hypnomix.core.cow import clone_or_copy
        p = Path(path)
        dst = _unique_ardour_path(p.parent, f"{p.stem[:60]} (other copy {time.strftime('%Y-%m-%d %H.%M')})")
        clone_or_copy(p, dst)
        self.notice = (f"Somebody else saved this song while it was open here: another HypnoDAW window, or another computer. "
                       f"Both versions are kept. The other one is “{dst.stem}”, in the folder of the song.")

    def _sync_session(self, url=None):
        """Read the open session's path back from the engine and update self.session and daw.json ("last").
        Keeps Restart and crash recovery pointed at the right file after session_rename or save."""
        if self.mode != "engine" or self.state != "running":
            return
        u = url or self.url()
        if not u:
            return
        info = self._read_tool(u, "session_get_info", {}) or {}
        raw = info.get("sessionPath") or info.get("path")
        folder = info.get("sessionFolder") or info.get("folder")
        name = info.get("snapshotName") or info.get("sessionName")
        if not raw and not folder:
            snaps = self._read_tool(u, "session_list_snapshots", {}) or {}
            folder = snaps.get("folder")
            name = snaps.get("current") or name
        candidate = None
        if isinstance(raw, str) and raw.strip():
            p = Path(raw)
            if p.suffix.lower() == ".ardour":
                candidate = str(p)
            elif p.is_dir():
                try:
                    candidate = str(snapshot(p))
                except ValueError:
                    if isinstance(name, str) and name.strip():
                        candidate = str(p / f"{name}.ardour")
        elif isinstance(folder, str) and folder.strip() and isinstance(name, str) and name.strip():
            # the engine keeps a name's spaces at either end in its folder and file (session_rename allows them)
            candidate = str(Path(folder) / f"{name}.ardour")
        if not candidate:
            return
        with self.lock:
            if self.session != candidate:
                if self._recovery_session == self.session:
                    self._recovery_session = candidate
                self.session, self.new = candidate, None
        remember(candidate)

    def _track(self, payload, edits0, code, raw):
        """After a call went through: what it did to 'unsaved'. code None: no answer (a timeout may still have applied
        the change: it counts); a refused connection never reached the engine."""
        events = _events(payload)
        if not events:
            return
        bad = _failed_ids(code, raw) if code is not None else set()
        with self.lock:
            mine = 0
            for rid, kind in events:
                if bad is True or (isinstance(bad, set) and rid in bad and rid is not None):
                    continue                           # it said no: nothing changed (or nothing was saved)
                if kind == "change":
                    mine += 1
                    self._edits += 1
                    self.dirty = True
                else:
                    self._saves += 1
                    self.edirty, self._eseen = False, time.time()   # the engine's own flag: a save clears it
                    if self._edits - mine == edits0:   # a save clears what it saw, not an edit that came in meanwhile
                        self.dirty = False

    # ---------------------------------------------------------------- the process
    def _say(self, line):
        """One engine log line. The same line again (the engine prints some once per MIDI write) folds into the line
        before it with a count, so a burst of them never pushes the start-up lines and errors out of the panel's view."""
        if self.log and line == self._said:
            self._said_n += 1
            self.log[-1] = f"{line}  (repeated {self._said_n} times)"
            return
        self._said, self._said_n = line, 1
        self.log.append(line)
        if len(self.log) > 400:
            del self.log[:100]

    def _drain(self, proc, gen):
        """The engine's own log (standard error): kept for the engine panel, never read for READY or ERROR."""
        try:
            for line in proc.stderr:
                line = line.rstrip("\r\n")
                self._say(line)
                m, c = EXIT_LINE.search(line), CRASH_LINE.search(line)
                if m or c:
                    self._exit_line = (int(m.group(1)), None) if m else (None, int(c.group(1)))
        except Exception:
            pass
        finally:
            self._drained.set()
            try:
                proc.stderr.close()
            except Exception:
                pass

    def _check_pending(self, gen):
        """A .pending copy was there at start. An engine that has session_autosave (0.4.0+) loaded it by itself: the work
        is back but not saved, so the unsaved badge stays on until a save, and the app's own recovery banner stays
        quiet (one offer, never two). An older engine ignored the file: the app's banner works as before."""
        if not self._pending_expected:
            return
        names = []
        for _ in range(3):
            names = [t.get("name") for t in self.tools(ttl=0) if isinstance(t, dict)]
            if names:
                break
            time.sleep(1.0)
        with self.lock:
            if gen != self._gen:
                return
            loaded = "session_autosave" in names
            self._pending_loaded = loaded
            self._pending_expected = False
            if loaded:
                self.dirty = True
                self._edits += 1

    def _read(self, proc, gen):
        try:
            for line in proc.stdout:
                line = line.rstrip("\r\n")
                self._say(line)
                m, e = READY.match(line), ERROR.match(line)
                if not (m or e):
                    continue
                ran = None
                with self.lock:
                    if gen != self._gen or self.state != "starting":
                        continue                       # only the first READY (or ERROR) of this process counts
                    if m and int(m.group(1)) == self._want:   # the port it was told to use, nothing else
                        self.port, self.state = int(m.group(1)), "running"
                        self._note_disk()
                        if not self.safe_mode_active:
                            self.load_crashed = False
                            self.load_crashed_at = 0.0
                            self.crashed_plugin = ""
                            self._safe_mode_tier = 0
                        ran = proc.args[0] if isinstance(proc.args, (list, tuple)) and proc.args else None
                        b = re.search(r'backend="([^"]*)"', line)
                        self.backend = b.group(1) if b else ""
                        if self.new:                   # made: from now on (a restart too) it is opened, not made again
                            made = Path(self.new[0]) / self.new[1] / f"{self.new[1]}.ardour"
                            if made.is_file():
                                self.session, self.new = str(made), None
                                self.made = str(made)
                        if self.session:
                            remember(self.session)
                    elif e:
                        self._failed = e.group(1).strip()
                if ran:                                # the add-on's engine has run: its older versions are not needed any more
                    try:
                        from hypnomix.app import engine_addon
                        threading.Thread(target=engine_addon.note_ran, args=(ran,), daemon=True).start()   # removing old versions can take a moment
                    except Exception:
                        pass
                    threading.Thread(target=self._check_pending, args=(gen,), daemon=True).start()
                    threading.Thread(target=self.restore_click, daemon=True).start()
                    if self.session:
                        from hypnomix.app import daw_meta
                        daw_meta.forget_unsaved(self.session)
                    threading.Thread(target=self.restore_record_format, daemon=True).start()
                    self._schedule_macos_au_scan(gen)
                    self._start_macos_output_watcher(gen)
        except Exception as ex:                        # whatever happens to the pipe, the exit below is still handled
            self._say(f"(reading the engine's output stopped: {ex})")
            try:
                for _ in proc.stdout:                  # and it is still emptied, so the engine never blocks on it
                    pass
            except Exception:
                pass
        code = proc.wait()
        self._drained.wait(2.0)                        # its last stderr line says why it stopped
        try:
            from hypnomix.app import engine_addon
            engine_addon.clear_running(proc.pid)
        except Exception:
            pass
        try:
            proc.stdout.close()
        except Exception:
            pass
        with self.lock:
            if gen != self._gen:
                return
            if self._stopping or _PAUSED_FOR_M4L:
                return
            was_starting = (self.state == "starting")
            has_crash_line = bool(self._exit_line and self._exit_line[1])
            self._say(f"(the engine stopped: exit code {code})")
            self.port, self.proc = None, None
            if code == 0 and not self._failed and not has_crash_line:        # it ended by itself, without the app asking: say so, keep the session
                self.state, self.mode = "exited", None
                name = Path(self.session).name if self.session else (self.new[1] if self.new else "the session")
                self.error = (f"the engine stopped unexpectedly (it exited by itself): press Start to open {name} again; "
                              "what was not saved before it stopped is not in the session file")
                return
            parsed_dev = (
                _parse_missing_device_error(self._failed)
                if (self._failed and self.state == "starting" and not self.dummy and not getattr(self, "_device_fallback_tried", False))
                else None
            )
            if parsed_dev:
                dev_kind, missing_name, avail_devs = parsed_dev
                fb_out = _pick_fallback_output(avail_devs) if dev_kind == "output" else ""
                if dev_kind == "output" and fb_out:
                    self._device_fallback_tried = True
                    self._override_output_device = fb_out
                    self.notice = (f'Output device "{missing_name}" is not available, so HypnoMix automatically '
                                   f'switched to "{fb_out}".')
                    self._say(f'(output device "{missing_name}" unavailable: retrying with "{fb_out}")')
                    self._failed = ""
                    fallback = True
                elif dev_kind == "input":
                    self._device_fallback_tried = True
                    self._override_input_device = "None"
                    self.notice = (f'Input device "{missing_name}" is not available, so HypnoMix automatically '
                                   'switched input to "None".')
                    self._say(f'(input device "{missing_name}" unavailable: retrying with input "None")')
                    self._failed = ""
                    fallback = True
                else:
                    parsed_dev = None
            if parsed_dev:
                pass
            elif (
                sys.platform == "darwin"
                and self._failed
                and self.state == "starting"
                and not self.dummy
                and not getattr(self, "_sample_rate_fallback_tried", False)
                and _SAMPLE_RATE_ERR_RE.search(self._failed)
            ):
                eff_out = str(getattr(self, "_active_output_device", "") or default_output(refresh=True) or "").strip()
                native_sr = daw_audio.device_native_sample_rate(eff_out) or 44100
                self._sample_rate_fallback_tried = True
                self._override_sample_rate = native_sr
                self.notice = (
                    f'"{eff_out or "Audio output"}" rejected the configured sample rate, so HypnoMix '
                    f'automatically switched to {native_sr / 1000:g} kHz.'
                )
                self._say(f'(sample rate rejected by "{eff_out}": retrying at {native_sr} Hz)')
                self._failed = ""
                fallback = True
            elif (self._failed and self.state == "starting" and not self.dummy and NO_AUDIO.search(self._failed)
                    and not chose_backend(extra_args())):
                # no audio device would start (none plugged in, or it is busy): once more on the Dummy backend
                self.dummy = True
                self.notice = ("No audio device could be started, so the engine runs without sound (the Dummy backend): "
                               "the session, edits, waveforms and exports all work. Plug in or choose an output in "
                               f"System Settings → Sound, then press Restart. (The engine said: {self._failed})")
                self._say("(no audio device: starting the engine again on the Dummy backend)")
                self._failed = ""                      # still "starting": a start() that waits keeps waiting
                fallback = True
            elif self._failed or code == 2:           # it said why, or the arguments were wrong
                self.state, self.mode = "failed", None
                self.error = self._failed or f"the engine refused its arguments (exit code {code})"
                return
            else:
                fallback = False
        if fallback:
            self.start(wait=False, _restart_gen=gen)
            return
        crash_report_args = None
        # Check for a crashing plug-in OUTSIDE self.lock so we can wait briefly (~2s) for macOS ReportCrash to flush .ips
        with self.lock:
            snap_log = list(self.log)
            snap_sess = self.session
            still_valid = (gen == self._gen and not self._stopping and not _PAUSED_FOR_M4L)
        detected_plug = ""
        if still_valid:
            crash_ts = time.time()
            detected_plug = _detect_crashed_plugin(snap_log, session_path=snap_sess, since_ts=crash_ts - 15.0)
            if not detected_plug and was_starting and code not in (0, 1, 2):
                detected_plug = _detect_crashed_plugin_from_ips(session_path=snap_sess, since_ts=crash_ts - 5.0, wait_s=2.5)
        with self.lock:
            if gen != self._gen or self._stopping or _PAUSED_FOR_M4L:     # stopped, paused for M4L, or opened elsewhere in the meantime
                return
            if detected_plug:
                self.crashed_plugin = detected_plug
            if was_starting:
                self.load_crashed = True
                self.load_crashed_at = max(round(time.time(), 3), round(self.load_crashed_at + 0.001, 3))
            now = time.time()
            self.restarts = [t for t in self.restarts if now - t < RESTART_WINDOW]
            line_code, line_sig = self._exit_line or (None, None)
            cause_text = exit_cause(code, line_code, line_sig)
            if len(self.restarts) >= MAX_RESTARTS:
                self.state, self.mode = "failed", None
                self.error = (f"the engine stopped {MAX_RESTARTS + 1} times within a minute (last exit code {code}); "
                              "it was not started again: see its log")
                if was_starting or self.crashed_plugin or code == 75:
                    crash_report_args = (
                        "engine-load-crash" if was_starting else "engine-crash",
                        f"{self.error} ({cause_text})",
                        self.crashed_plugin,
                        Path(self.session).name if self.session else "",
                        code,
                    )
                    self._last_crash_reported_at = now
                # Write the crash record after releasing self.lock below
            else:
                self.restarts.append(now)
                self.state = "crashed"
                self._last_exit = cause_text
                if code == 75:
                    self.hung_plugin, self.hung_at = True, round(now, 3)
                    self.error = "a plug-in froze the audio (exit code 75); starting the engine again on the same session"
                else:
                    self.error = f"the engine stopped (exit code {code}); starting it again on the same session"
                if (was_starting or self.crashed_plugin or code == 75) and (now - self._last_crash_reported_at > 5.0):
                    crash_report_args = (
                        "engine-load-crash" if was_starting else "engine-crash",
                        f"{self.error} ({cause_text})",
                        self.crashed_plugin,
                        Path(self.session).name if self.session else "",
                        code,
                    )
                    self._last_crash_reported_at = now
        if crash_report_args is not None:
            cmd_name, err_msg, c_plug, sess_name, ec = crash_report_args
            try:
                from hypnomix.core import report as _R
                extra = {"exit_code": int(ec)}
                if c_plug:
                    extra["crashed_plugin"] = c_plug
                if sess_name:
                    extra["session_name"] = sess_name
                _R.write_crash("daw", cmd_name, exc=RuntimeError(err_msg), extra=extra)
            except Exception:
                pass
            if len(self.restarts) >= MAX_RESTARTS and self.state == "failed":
                return
        elif self.state == "failed":
            return
        self.start(wait=False, _restart_gen=gen)

    # ---------------------------------------------------------------- talking to it
    def rpc(self, payload, timeout=RPC_TIMEOUT):
        """Forward one JSON-RPC request (bytes or dict) -> (HTTP status, reply bytes). A changing call marks the session
        unsaved; a successful session_save clears it."""
        url = self.url()
        if self.mode is None and self.binary() is None:       # nothing yet: a window may have been opened since
            self.attach()
            url = self.url()
        if not url:
            return 503, _err(None, -32000, "the engine is not running" + (f" ({self.state})" if self.state != "stopped" else ""))
        if any(kind == "save" for _, kind in _events(payload)):   # however a save arrives (the page's proxy, the Assistant, a script):
            end_preview("the session is being saved")               # a value Hear it is trying is put back first, never written to the file
        why = self.automation_refusal(payload, url)
        if why:                                            # the smooth-automation rules: refused here, never sent
            return 200, _refused(payload, why)
        held, switch = _without_meter_switch(payload)
        if switch and not self.dirty and not self.edirty:          # (the last reading: a call is never held up by a look)
            payload, self._meters_wanted = held, True          # a clean session stays clean: the switch waits for a change
        importing = _calls_tool(payload, "session_import_audio")
        if importing:
            try:
                payload = _expand_import_paths(payload)           # expand leading ~ and transcode M4A/AAC/etc. to WAV
            except RuntimeError as e:
                return 200, _refused(payload, str(e))
        elif self._imports:                                # the engine's one service thread is copying files: a call now would only
            return 503, _err(None, -32000, "busy importing; try again")   # wait out the 8 s timeout and come back as a 502
        edits0 = self._edits
        if importing:
            with self._imports_lock:
                self._imports += 1
        try:
            return self._rpc_send(url, payload, timeout, edits0)
        finally:
            if importing:
                with self._imports_lock:
                    self._imports -= 1

    def _rpc_send(self, url, payload, timeout, edits0):
        batch = payload if isinstance(payload, list) else None
        if batch is None and isinstance(payload, (bytes, bytearray, str)):
            s = payload.strip()
            if (isinstance(s, (bytes, bytearray)) and s.startswith(b"[")) or (isinstance(s, str) and s.startswith("[")):
                try:
                    parsed = json.loads(s)
                    if isinstance(parsed, list):
                        batch = parsed
                except ValueError:
                    batch = None
        if batch is not None:
            return self._rpc_send_batch(url, batch, timeout, edits0)
        guarded = self._guard_track_add_send(url, payload)
        if guarded is not None:
            return guarded
        if _calls_tool(payload, "session_save"):
            try:
                self._keep_other_version()
            except OSError as e:
                return 200, _err(None, -32000, cannot_write_why(Path(self.session).parent) or f"The song was not saved: {e}")
        payload = self._fit_midi_clip(url, payload)
        renamed = self._give_up_names(url, payload)
        try:
            code, raw = post_json(url, payload, timeout)
        except Exception as e:
            refused = isinstance(e, (ConnectionRefusedError, ValueError)) or isinstance(getattr(e, "reason", None), ConnectionRefusedError)
            if not refused:                                    # it may have got there: count the change
                self._track(payload, edits0, None, None)
            if self.mode == "attached" and not self._imports:      # (an import in flight is slow, not gone)
                self.mode, self.state = None, "stopped"
                self.error = f"the HypnoDAW window at {url} stopped answering"
            return 502, _err(None, -32000, f"engine unreachable at {url}: {e}")
        self._names_back(url, renamed, code, raw)
        self._track(payload, edits0, code, raw)
        if code == 200 and self._calls_session_sync_tool(payload):
            bad = _failed_ids(code, raw)
            if bad is not True and not bad:
                self._sync_session(url)
                self._note_disk()
                if any(kind == "save" for _, kind in _events(payload)):   # saved through the proxy (the page, a script):
                    with self.lock:                                       # as Engine.save does
                        self._pending_expected = self._pending_loaded = False
                        self._autosave_live = False
                    autosave_clear(self.session)
        if code == 200:
            self._remember_click(payload, raw)
            self._remember_zones(payload, raw)
        if self._meters_wanted and self.dirty:
            self._switch_meters()
        return code, _say_write_error(payload, raw, self.session)

    def _rpc_send_batch(self, url, batch, timeout, edits0):
        """A JSON-RPC batch, sent one message at a time under ONE deadline for the whole batch (never N x timeout).
        Empty replies (notifications) are left out, so the reply is always a valid JSON array. When the deadline passes
        (504) or a message fails to arrive (502) part-way, the error says how many messages were applied and carries
        their replies: those changes did happen and count as unsaved."""
        deadline = time.monotonic() + max(0.0, float(timeout))
        replies, code, sent = [], 200, 0
        total = len(batch)

        def joined():
            return b"[" + b",".join(replies) + b"]"

        def partial(status, message):
            applied = batch[:sent]
            if applied:
                self._track(applied, edits0, 200, joined())
            try:
                done = json.loads(joined())
            except ValueError:                                 # a reply that is not plain JSON (SSE framing): as text
                done = [r.decode("utf-8", "replace") for r in replies]
            data = {"applied": sent, "total": total, "replies": done}
            return status, json.dumps({"jsonrpc": "2.0", "id": None,
                                       "error": {"code": -32000, "message": message, "data": data}}).encode()

        for item in batch:
            left = deadline - time.monotonic()
            if left <= 0:
                return partial(504, f"the batch ran out of time after {sent} of {total} messages")
            guarded_i = self._guard_track_add_send(url, item)
            if guarded_i is not None:
                sent += 1
                replies.append(bytes(guarded_i[1]).strip())
                continue
            item = self._fit_midi_clip(url, item)
            renamed_i = self._give_up_names(url, item)
            try:
                c_i, r_i = post_json(url, item, left)
            except Exception as e:
                refused = isinstance(e, (ConnectionRefusedError, ValueError)) or isinstance(getattr(e, "reason", None), ConnectionRefusedError)
                if not refused:                                # it may have got there: count the change
                    self._track([item], self._edits, None, None)
                if sent == 0 and self.mode == "attached" and not self._imports:
                    self.mode, self.state = None, "stopped"
                    self.error = f"the HypnoDAW window at {url} stopped answering"
                if sent == 0:
                    return 502, _err(None, -32000, f"engine unreachable at {url}: {e}")
                return partial(502, f"engine unreachable at {url} after {sent} of {total} messages: {e}")
            sent += 1
            r_i = r_i if isinstance(r_i, (bytes, bytearray)) else str(r_i or "").encode()
            self._names_back(url, renamed_i, c_i, r_i)
            if not r_i.strip() and c_i in (200, 202, 204):      # a notification has no reply: never `[,{...}]`
                continue
            if c_i != 200 and code == 200:
                code = c_i
            if r_i.strip():
                replies.append(bytes(r_i).strip())
        raw = joined()
        self._track(batch, edits0, code, raw)
        if code == 200 and self._calls_session_sync_tool(batch):
            bad = _failed_ids(code, raw)
            if bad is not True and not bad:
                self._sync_session(url)
                self._note_disk()
                if any(kind == "save" for _, kind in _events(batch)):
                    with self.lock:
                        self._pending_expected = self._pending_loaded = False
                        self._autosave_live = False
                    autosave_clear(self.session)
        if code == 200:
            self._remember_click(batch, raw)
            self._remember_zones(batch, raw)
        if self._meters_wanted and self.dirty:
            self._switch_meters()
        return code, raw

    _SESSION_SYNC_TOOLS = (
        "session_rename",
        "session_save",
        "session_save_as",
        "session_open",
        "session_new",
        "session_save_snapshot",
        "session_load_snapshot",
    )

    def _guard_track_add_send(self, url, payload):
        """Prevent hypnomix-engine crash when track_add_send connects mismatched media types
        (e.g. a MIDI track sending directly to an audio track instead of a bus/return)."""
        if not (_calls_tool(payload, "track_add_send") or _calls_tool(payload, "track/add_send")):
            return None
        try:
            msg = json.loads(payload) if isinstance(payload, (bytes, bytearray, str)) else payload
        except Exception:
            return None
        if not isinstance(msg, dict):
            return None
        params = msg.get("params") or {}
        args = params.get("arguments") if isinstance(params, dict) else {}
        if not isinstance(args, dict):
            return None
        src_id = args.get("id") if args.get("id") is not None else args.get("trackId")
        dst_id = args.get("targetId") if args.get("targetId") is not None else args.get("target_id")
        if src_id is None or dst_id is None:
            return None
        rid = msg.get("id")
        if str(src_id) == str(dst_id):
            return 200, json.dumps({
                "jsonrpc": "2.0", "id": rid,
                "result": {"isError": True, "content": [{"type": "text", "text": "Cannot add send: source and target track are the same."}]}
            }).encode()
        tl = self._read_tool(url, "tracks_list", {"includeHidden": True})
        tracks = tl.get("tracks") if isinstance(tl, dict) else (tl if isinstance(tl, list) else [])
        if not isinstance(tracks, list) or not tracks:
            return None
        by_id = {str(t.get("id")): t for t in tracks if isinstance(t, dict) and t.get("id") is not None}
        src = by_id.get(str(src_id))
        dst = by_id.get(str(dst_id))
        if not src or not dst:
            return None
        def _kind(tr):
            k = str(tr.get("type") or tr.get("kind") or "").lower()
            if tr.get("isReturn") or tr.get("isBus") or k in ("bus", "return", "aux", "master"):
                return "bus"
            if tr.get("isMidi") or "midi" in k:
                return "midi"
            if tr.get("isAudio") or "audio" in k:
                return "audio"
            return k or "unknown"
        sk, dk = _kind(src), _kind(dst)
        if (sk == "midi" and dk == "audio") or (sk == "audio" and dk == "midi"):
            sname = src.get("name") or src_id
            dname = dst.get("name") or dst_id
            return 200, json.dumps({
                "jsonrpc": "2.0", "id": rid,
                "result": {
                    "isError": True,
                    "content": [{
                        "type": "text",
                        "text": f"Cannot add send from {sk} track '{sname}' to {dk} track '{dname}': media types mismatch. Target an Audio/Return Bus instead.",
                    }],
                },
            }).encode()
        return None

    def _fit_midi_clip(self, url, payload):
        """A new or resized MIDI clip in a song whose tempo changes: the message with the end that makes the clip as long as
        it was asked for (daw_midi_clip_length.py says why it would not be). Anything else goes as it came."""
        if isinstance(payload, (bytes, bytearray)) and b"region" not in payload or isinstance(payload, str) and "region" not in payload:
            return payload
        try:
            msg = json.loads(payload) if isinstance(payload, (bytes, bytearray, str)) else payload
            name, args = str(msg["params"]["name"]).replace("/", "_"), msg["params"]["arguments"]
        except (ValueError, TypeError, KeyError):
            return payload
        if name not in MCL.NEW + MCL.RESIZE or not isinstance(args, dict):
            return payload
        if name in MCL.RESIZE:                             # an audio clip is as long as it is told to be
            info = self._read_tool(url, "region_get_info", {"regionId": str(args.get("regionId"))})
            if not info or info.get("type") != "midi":
                return payload
        fitted = MCL.fitted(args, self._read_tool(url, "tempo_get_map", {}))
        if fitted is None:
            return payload
        msg = {**msg, "params": {**msg["params"], "arguments": fitted}}
        return json.dumps(msg).encode() if isinstance(payload, (bytes, bytearray)) else json.dumps(msg) if isinstance(payload, str) else msg

    def _give_up_names(self, url, payload):
        """The engine (0.6.2) holds on to every track it has written out as a stem until the session is closed, also
        after the track was removed, and with it the name of its outputs: a new track of that name could not be made
        ("unable to create port"), and an imported one could not be renamed to it. So a track that is about to be
        removed gives its name up first, and so does the channel of a group that is taken apart: a group made again
        with its name got no connections in the saved song, and the one after it ended the engine.
        -> (track id, the name it had) for `_names_back`, or None."""
        if _calls_tool(payload, "stems_export"):
            self._stems_kept = True
        group = any(_calls_tool(payload, t) for t in ("group_delete", "group_remove"))
        if not self._stems_kept or not (group or _calls_tool(payload, "track_remove")):
            return None
        try:
            msg = json.loads(payload) if isinstance(payload, (bytes, bytearray, str)) else payload
            args = msg["params"]["arguments"]
        except (ValueError, TypeError, KeyError):
            return None
        if not isinstance(args, dict) or not (group or args.get("confirm") is True):       # it will be refused
            return None
        if group:
            rid = self._channel_that_goes(url, args)
            if not rid:
                return None
        else:
            rid = next((str(args[k]) for k in ("track_id", "trackId", "id") if args.get(k) not in (None, "")), "")
        listed = self._read_tool(url, "tracks_list", {"includeHidden": True}) or {}
        tracks = listed.get("tracks") if isinstance(listed.get("tracks"), list) else []
        name = next((str(t.get("name") or "") for t in tracks if isinstance(t, dict) and str(t.get("id")) == rid), "")
        if not name or self._read_tool(url, "track_rename", {"id": rid, "newName": f"{name[:80]} (removed {rid})"}) is None:
            return None
        return rid, name

    def _channel_that_goes(self, url, args):
        """The id of the channel a group_delete, or a group_remove that empties its group, takes away; "" when it stays."""
        gid = str(args.get("group_id") or args.get("groupId") or "")
        listed = (self._read_tool(url, "group_list", {}) or {}).get("groups")
        g = next((g for g in listed or [] if isinstance(g, dict) and str(g.get("groupId")) == gid), {})
        out = args.get("track_ids", args.get("trackIds"))                       # only group_remove names tracks
        if isinstance(out, list) and {str(m.get("trackId")) for m in g.get("members") or []} - {str(i) for i in out}:
            return ""
        return str(g.get("busId") or "")

    def _names_back(self, url, renamed, code, raw):
        """The track was not removed after all: it is called what it was called."""
        if renamed and _failed_ids(code, raw):
            self._read_tool(url, "track_rename", {"id": renamed[0], "newName": renamed[1]})

    def _calls_session_sync_tool(self, payload):
        return any(_calls_tool(payload, t) for t in self._SESSION_SYNC_TOOLS)

    def _session_dir(self):
        """The open session's folder, or None when no session is known."""
        if self.session:
            p = Path(self.session)
            return p.parent if p.is_file() or p.suffix.lower() == ".ardour" else p
        if self.new:
            return Path(self.new[0]) / self.new[1]
        return None

    def zones_song(self):
        """(a name for this opening of the song, its file or folder): what daw_slice_sampler keeps a sampler's slices by."""
        folder = self._session_dir()
        p = Path(self.session) if self.session else None
        return f"{folder}|{self.started}", (p if p and p.suffix.lower() == ".ardour" else folder) or ""

    def _remember_zones(self, payload, raw):
        """The slices written into a HypnoMix Sampler: the engine cannot be asked for them later."""
        if not any(_calls_tool(payload, t) for t in ("plugin_set_property", "plugin_remove")):
            return
        try:
            from hypnomix.app import daw_slice_sampler as SS
            SS.remember_zones(self.zones_song()[0], payload, raw)
        except Exception:                                     # never in the way of an engine answer
            pass

    def _remember_click(self, payload, raw):
        """Keep the session's click settings (enabled, gain_db, record_only, emphasis) in the session folder so they
        can be sent again on open or restart (the headless engine does not save them in the session file)."""
        if isinstance(payload, (bytes, bytearray)):
            if b"transport_set_click" not in payload and b"transport/set_click" not in payload:
                return
        elif isinstance(payload, str):
            if "transport_set_click" not in payload and "transport/set_click" not in payload:
                return
        try:
            msg = json.loads(payload) if isinstance(payload, (bytes, bytearray, str)) else payload
        except ValueError:
            return
        if not isinstance(msg, dict) or msg.get("method") != "tools/call":
            return
        pr = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if str(pr.get("name") or "").replace("/", "_") != "transport_set_click":
            return
        try:
            res = json.loads(raw or b"{}")
        except ValueError:
            return
        if not isinstance(res, dict) or res.get("error") or (res.get("result") or {}).get("isError"):
            return
        args = pr.get("arguments") if isinstance(pr.get("arguments"), dict) else {}
        folder = self._session_dir()
        if folder and args:
            click_write(folder, args)

    def restore_click(self):
        """Re-send the session's saved click settings to the engine when it offers transport_set_click."""
        folder = self._session_dir()
        if not folder or not self.connected():
            return False
        saved = click_read(folder)
        if not saved:
            return False
        if not any(t.get("name") == "transport_set_click" for t in self.tools(ttl=0)):
            return False
        try:
            self.call("tools/call", {"name": "transport_set_click", "arguments": saved})
            return True
        except Exception:
            return False

    def record_format_args(self, settings=None):
        """The saved Settings -> Record choices (File Type, Bit Depth, Create Fades) as session_set_record_format's arguments."""
        try:
            rec = (settings or daw_audio.load_studio_settings()).get("record_warp_launch") or {}
        except Exception:
            return None
        args = {}
        if rec.get("file_type") in daw_audio.SUPPORTED_FILE_TYPES:
            args["file_type"] = rec["file_type"]
        if rec.get("bit_depth") in (16, 24, 32):
            args["bit_depth"] = int(rec["bit_depth"])
        if isinstance(rec.get("create_fades"), bool):
            args["create_fades"] = rec["create_fades"]
        return args or None

    def restore_record_format(self, settings=None):
        """Send the saved record format (Settings -> Record) to the engine when it offers session_set_record_format: on every
        start and open, and when the settings change. The engine never marks a clean session unsaved for it. Returns the
        engine's answer ({fileType, bitDepth, createFades, note?}), or None (no engine, an older engine, or it refused)."""
        if not self.connected():
            return None
        args = self.record_format_args(settings)
        if not args:
            return None
        if not any(t.get("name") == "session_set_record_format" for t in (self.tools(ttl=0) or []) if isinstance(t, dict)):
            return None
        try:
            r = self.call("tools/call", {"name": "session_set_record_format", "arguments": args})
        except Exception:
            return None
        sc = r.get("structuredContent") if isinstance(r, dict) and not r.get("isError") else None
        return sc if isinstance(sc, dict) else None

    AU_SCAN_DEFER_SEC = 8.0

    def _cancel_au_scan_timer(self):
        """Cancel any pending deferred background plug-in scan timer."""
        with self.lock:
            t = getattr(self, "_au_scan_timer", None)
            self._au_scan_timer = None
        if t is not None:
            try:
                t.cancel()
            except Exception:
                pass

    def _start_macos_output_watcher(self, gen, interval_sec=2.5):
        """Follow macOS System Settings -> Sound -> Output changes (e.g. plugging/unplugging 3.5mm
        headphones) when Output Device is 'Default', AND auto-reconnect/fall back when a saved
        Bluetooth/external output device connects or disconnects."""
        if sys.platform != "darwin" or self.dummy:
            return

        def _watch():
            while True:
                time.sleep(interval_sec)
                with self.lock:
                    if gen != self._gen or self._stopping or self.state != "running" or self.dummy or self.mode != "engine":
                        return
                    cur_active = str(getattr(self, "_active_output_device", "") or "").strip()
                try:
                    audio_cfg = daw_audio.load_studio_settings().get("audio", {})
                    saved_out = str(audio_cfg.get("output_device") or "Default").strip()
                    if saved_out.lower() == "default":
                        sys_out = str(default_output(refresh=True) or "").strip()
                        if not sys_out or sys_out.lower() == cur_active.lower():
                            continue
                        swapped, err, missing = audio_live_swap({**audio_cfg, "output_device": "Default"})
                        if swapped:
                            self._say(f'(macOS default output changed: "{cur_active}" → "{sys_out}")')
                        elif err and not missing:
                            self._say(f'(macOS default output change to "{sys_out}" failed: {err})')
                    elif saved_out.lower() != "none":
                        raw_ca = daw_audio._ca_list_raw_devices()
                        if not raw_ca:
                            continue
                        saved_online = any(
                            d.get("out_streams", 0) > 0 and str(d.get("name") or "").strip().lower() == saved_out.lower()
                            for d in raw_ca
                        )
                        if saved_online and cur_active.lower() != saved_out.lower():
                            swapped, err, missing = audio_live_swap(audio_cfg)
                            if swapped:
                                self._say(f'(Bluetooth/external output reconnected: "{cur_active}" → "{saved_out}")')
                            elif err and not missing:
                                self._say(f'(Bluetooth/external output reconnect to "{saved_out}" failed: {err})')
                        elif not saved_online and cur_active.lower() == saved_out.lower():
                            fb_out = str(default_output(refresh=True) or "").strip()
                            if fb_out and fb_out.lower() != cur_active.lower():
                                swapped, err, missing = audio_live_swap({**audio_cfg, "output_device": fb_out})
                                if swapped:
                                    with self.lock:
                                        self.notice = f'"{saved_out}" disconnected — automatically switched audio output to "{fb_out}".'
                                    self._say(f'(Output "{saved_out}" disconnected → "{fb_out}")')
                except Exception:
                    pass

        threading.Thread(target=_watch, daemon=True, name="hx-macos-out-watch").start()

    def _schedule_macos_au_scan(self, gen, delay_sec=None):
        """Defer background AU/VST3/LV2 plug-in scan until after the session is live and idle,
        so plug-in discovery never competes with session load or initial UI hydration."""
        if delay_sec is None:
            raw = os.environ.get("HYPNOMIX_AU_SCAN_DEFER_SEC", "").strip()
            try:
                delay_sec = float(raw) if raw else self.AU_SCAN_DEFER_SEC
            except ValueError:
                delay_sec = self.AU_SCAN_DEFER_SEC
        delay_sec = max(0.0, float(delay_sec))

        def _run_deferred():
            with self.lock:
                self._au_scan_timer = None
                if gen != self._gen or self._stopping or self.state != "running":
                    return
            self._ensure_macos_au_scanned()

        self._cancel_au_scan_timer()
        timer = threading.Timer(delay_sec, _run_deferred)
        timer.daemon = True
        with self.lock:
            if gen != self._gen or self._stopping:
                return None
            self._au_scan_timer = timer
        timer.start()
        return timer

    def _ensure_macos_au_scanned(self, dirs=None):
        """On macOS/Windows with a real audio backend, auto-scan plug-ins if the AU cache is empty or new/updated
        plug-in bundles exist compared against the last recorded scan timestamp."""
        if (
            (sys.platform not in ("darwin", "win32") and dirs is None)
            or not self.connected()
            or self.dummy
            or "dummy" in (self.backend or "").lower()
            or getattr(self, "_au_scan_checked", False)
        ):
            return False
        self._au_scan_checked = True
        try:
            url = self.url()
            if not url:
                return False
            tool_names = {t.get("name") for t in (self.tools() or []) if isinstance(t, dict)}
            if "plugin_scan_status" not in tool_names:
                return False
            st = self._read_tool(url, "plugin_scan_status", {}) or {}
            if "plugin_rescan" not in tool_names or st.get("scanning"):
                return False
            scanners = st.get("scanners") or {}
            counts = st.get("counts") or {}
            au_empty = (
                sys.platform == "darwin"
                and bool(scanners.get("au"))
                and int(counts.get("au") or 0) == 0
            )
            status_ts = _plugin_status_timestamp(st)
            new_plugins, _latest, cur_bundles = detect_new_plugins(dirs=dirs, last_scan_ts=status_ts)
            if au_empty:
                self._say("AU plug-in cache is empty; starting background plug-in scan (VST3, AU, LV2)…")
                self._read_tool(url, "plugin_rescan", {"formats": ["vst3", "au", "lv2"], "force": False, "timeoutSec": 30})
                _record_plugin_scan_state(cur_bundles)
                return True
            if new_plugins:
                self._say(f"Detected {len(new_plugins)} new or updated plug-in(s); starting incremental plug-in scan…")
                self._read_tool(url, "plugin_rescan", {"force": False})
                _record_plugin_scan_state(cur_bundles)
                return True
            if not _plugin_scan_state_path().is_file():
                _record_plugin_scan_state(cur_bundles)
        except Exception:
            pass
        return False

    def _read_tool(self, url, tool, args):
        """One read sent straight to the engine (no unsaved tracking: it only reads) -> its structured reply, or None."""
        try:
            code, raw = post_json(url, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                        "params": {"name": tool, "arguments": args}}, RPC_TIMEOUT)
            res = (json.loads(raw or b"{}") or {}).get("result") or {}
        except Exception:
            return None
        if code != 200 or res.get("isError"):
            return None
        sc = res.get("structuredContent")
        if sc is None:
            try:
                sc = json.loads("".join(c.get("text", "") for c in res.get("content") or [] if isinstance(c, dict)))
            except ValueError:
                return None
        return sc if isinstance(sc, dict) else None

    def automation_refusal(self, payload, url):
        """Why a body's automation calls must not reach the engine (hypnomix's smooth-automation rules,
        engineer/automation_rules.py), or "". Level controls and plug-in parameters (a plug-in only to the mixed-bus
        rule and the no-recording-state rule): the route's facts (is it a bus, what it carries, the control's value)
        and the lane as it is now (its points and state) are read from the engine first, and for a level control its
        original line (engineer/automation_original.py, kept in the session's folder: the first write to a lane keeps
        it here, before it is sent). A write and a switch to play are judged; a clear on a plug-in lane is never
        refused (it removes movement). Two calls on one lane in one body are refused (each is judged against the lane
        as it is now, not as the other leaves it)."""
        from hypnomix.engineer import automation_original as AO
        from hypnomix.engineer import automation_rules as AR
        try:
            calls = [(tool, a) for tool in AUTO_TOOLS for _, a in _auto_writes(payload, tool)]
        except AutoUnreadable as e:
            return AR.sentence([str(e)])
        calls = [(tool, AR.normal(a)) for tool, a in calls]     # fader is gain, route 02 is route 2: one lane, one name
        lanes = [(str(a.get("track_id") or ""), str(a.get("control") or "")) for _, a in calls if AR.checked(a.get("control"))]
        if len(set(lanes)) < len(lanes):
            return AR.sentence(["two automation calls on one lane in one request: send them one at a time"])
        read = lambda tool, args: self._read_tool(url, tool, args)
        folder, keep = [], []

        def original(rid, ctl, lane, facts):
            if not folder:
                folder.append(AO.folder_of(self._read_tool(url, "session_list_snapshots", {})))
            return AO.pick(folder[0], rid, ctl, lane, AR.current_of(facts, ctl))
        for tool, a in calls:
            rid, ctl = str(a.get("track_id") or ""), str(a.get("control") or "")
            if tool == "automation_clear":
                if AR.kind(ctl) not in AR.LEVEL_KINDS or (a.get("start") is None and a.get("end") is None):
                    continue
                now = self._read_tool(url, "automation_get", {"track_id": rid, "control": ctl})
                problems = AR.check_clear(a, now) if now is not None else ["the lane could not be read from the engine (automation_get)"]
                if problems:
                    return AR.sentence(problems)
                continue
            if not AR.checked(ctl):
                continue
            facts = self._read_tool(url, "automation_list", {"track_id": rid})
            if facts is None:
                return AR.sentence([f"what route {rid} carries could not be read from the engine (automation_list)"])
            lane = self._read_tool(url, "automation_get", {"track_id": rid, "control": ctl})
            if lane is None:
                return AR.sentence(["the lane could not be read from the engine (automation_get)"])
            heard = tool == "automation_write" or AR.starts_playing(a, facts, lane)
            line, entry, why = original(rid, ctl, lane, facts) if AR.kind(ctl) in AR.LEVEL_KINDS and heard else (None, None, "")
            judge = AR.judge if tool == "automation_write" else AR.judge_state
            problems = judge(a, facts, lane, read, line) or ([why] if why else [])
            if problems:
                return AR.sentence(problems)
            if entry is not None:
                keep.append((rid, ctl, entry))
        for rid, ctl, entry in keep:
            try:
                AO.keep(folder[0], rid, ctl, entry)
            except (OSError, ValueError) as e:
                return AR.sentence([f"the lane's original line could not be kept in the session's folder ({AO.FILE}: "
                                    f"{getattr(e, 'strerror', None) or e})"])
        return ""

    def call(self, method, params=None, timeout=RPC_TIMEOUT):
        """One request -> its result (raises RuntimeError with the engine's message on an error)."""
        body = {"jsonrpc": "2.0", "id": int(time.time() * 1000) % 1000000, "method": method}
        if params is not None:
            body["params"] = params
        code, raw = self.rpc(body, timeout)
        try:
            msg = json.loads(raw or b"{}")
        except ValueError:
            raise RuntimeError(f"the engine replied with something that is not JSON (HTTP {code})")
        if msg.get("error"):
            raise RuntimeError(str(msg["error"].get("message") or msg["error"]))
        return msg.get("result")

    def tools(self, ttl=30.0):
        """The engine's tools/list (cached for ttl seconds), or [] when it is not connected."""
        if not self.connected():
            return []
        t, cached = self._tools
        if cached is not None and time.time() - t < ttl and cached[0] == self.url():
            return cached[1]
        try:
            self.call("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                     "clientInfo": {"name": "hypnomix-assistant", "version": "1"}})
            tl = (self.call("tools/list", {}) or {}).get("tools") or []
        except Exception:
            return []
        self._tools = (time.time(), (self.url(), tl))
        return tl

    def status(self):
        b = self.binary()
        with self.lock:
            if b and self.mode is None and self.error.startswith(NO_ENGINE_YET):
                self.error = ""                           # HypnoDAW was added since that was said: it is no longer true
            pid = self.proc.pid if self.proc and self.proc.poll() is None else None
            sess = self.session
            running_sess = sess if (self.state == "running" and sess) else None
            load_crashed = bool(self.load_crashed)
            load_crashed_at = self.load_crashed_at if load_crashed else 0
            crashed_plug = str(self.crashed_plugin or "")
            if load_crashed and not crashed_plug and sess:
                late_plug = _detect_crashed_plugin_from_ips(session_path=sess, since_ts=load_crashed_at or (time.time() - 30.0))
                if late_plug:
                    self.crashed_plugin = late_plug
                    crashed_plug = late_plug
            safe_active = bool(self.safe_mode_active)
            safe_tier = int(getattr(self, "_safe_mode_tier", 0) or 0)
            out = dict(state=self.state, mode=self.mode, connected=self.connected(), url=self.url(),
                       binary=str(b) if b else None, attach_url=self.attach_url, pid=pid, port=self.port,
                       session=sess, new=list(self.new) if self.new else None, error=self.error,
                       # false: a session made earlier and opened again (or a window's own). Its tempo may be a choice
                       # even at 120, so the page never sets it from the first file dropped (js/regions.js)
                       created=bool(self.new or (sess and sess == self.made)),
                       restarts=len([t for t in self.restarts if time.time() - t < RESTART_WINDOW]),
                       backend=self.backend if pid else "", dummy=self.dummy, notice=self.notice,
                       hung_plugin=self.hung_plugin, hung_at=self.hung_at if self.hung_plugin else 0,
                       load_crashed=load_crashed, load_crashed_at=load_crashed_at,
                       crashed_plugin=crashed_plug,
                       safe_mode_active=safe_active,
                       safe_mode_tier=safe_tier,
                       paused_for_m4l=bool(_PAUSED_FOR_M4L),
                       dirty=bool((self.dirty or self._pending_expected or (self.edirty and self.mode == "engine"))
                                  and self.state in ("running", "attached")),
                       log=self.log[-40:], uptime=round(time.time() - self.started, 1) if pid else 0)
        out["safe_mode_available"] = bool(load_crashed and (not safe_active or safe_tier < 2) and _valid_ardour_file(sess))
        out["missing_media"] = find_missing_media(running_sess) if running_sess else []
        return out


def _calls_tool(payload, tool):
    """True when a JSON-RPC body (bytes, dict or list) calls this tool."""
    try:
        msg = json.loads(payload) if isinstance(payload, (bytes, bytearray, str)) else payload
    except ValueError:
        return False
    for m in (msg if isinstance(msg, list) else [msg]):
        pr = m.get("params") if isinstance(m, dict) and isinstance(m.get("params"), dict) else {}
        if isinstance(m, dict) and m.get("method") == "tools/call" and str(pr.get("name") or "").replace("/", "_") == tool:
            return True
    return False


def _expand_import_paths(payload):
    """Expand leading ~ on session_import_audio paths and transcode non-native formats (M4A/AAC/Opus/WMA/MP4/etc.)
    to lossless 24-bit WAV in a clean upload subfolder so the engine can read them natively without touching originals."""
    from hypnomix.core import audio_convert as _AC
    try:
        msg = json.loads(payload) if isinstance(payload, (bytes, bytearray, str)) else payload
    except ValueError:
        return payload
    hit = False
    for m in (msg if isinstance(msg, list) else [msg]):
        if not isinstance(m, dict) or not isinstance(m.get("params"), dict):
            continue
        args = m["params"].get("arguments")
        paths = args.get("paths") if isinstance(args, dict) else None
        if isinstance(paths, list):
            for i, p in enumerate(paths):
                if not isinstance(p, str):
                    continue
                cur = p
                if cur == "~" or cur.startswith("~/"):
                    cur, hit = str(Path(cur).expanduser()), True
                p_obj = Path(cur)
                if _AC.needs_transcode(p_obj) and p_obj.is_file():
                    root = upload_dir()
                    root.mkdir(mode=0o700, parents=True, exist_ok=True)
                    tidy_uploads(root)
                    try:
                        need = max(100_000_000, p_obj.stat().st_size * 12)
                        free = shutil.disk_usage(root).free
                        if free < need:
                            raise RuntimeError(
                                f"not enough free disk space to convert '{p_obj.name}' to WAV "
                                f"(need ~{need // 1_000_000} MB, {free // 1_000_000} MB free)"
                            )
                    except OSError:
                        pass
                    # Reuse cached 24-bit WAV transcode for the same source file (size + mtime_ns + head hash)
                    # so re-importing the same M4A/MP3/AAC never piles up duplicate transcoded WAVs.
                    try:
                        st_src = p_obj.stat()
                        with open(p_obj, "rb") as _fh:
                            head = _fh.read(65536)
                        tx_key = hashlib.sha256(
                            f"{st_src.st_size}:{st_src.st_mtime_ns}:{p_obj.name}".encode("utf-8") + head
                        ).hexdigest()[:12]
                        sub = root / f"tx_{tx_key}"
                    except OSError:
                        sub = root / secrets.token_hex(6)
                    existing_wav = sub / f"{p_obj.stem}.wav"
                    if existing_wav.is_file() and existing_wav.stat().st_size > 44:
                        with contextlib.suppress(OSError):
                            os.utime(sub)          # in use again: tidy_uploads leaves it for another day
                        cur, hit = str(existing_wav), True
                    else:
                        sub.mkdir(mode=0o700, exist_ok=True)
                        try:
                            wav_p = _AC.transcode_to_wav(p_obj, sub, bit_depth=24)
                        except Exception:
                            shutil.rmtree(sub, ignore_errors=True)
                            raise
                        cur, hit = str(wav_p), True
                paths[i] = cur
    if not hit:
        return payload
    return json.dumps(msg).encode() if isinstance(payload, (bytes, bytearray, str)) else msg


CLICK_FILE = ".hypnomix-click.json"


def _click_clean(data):
    """Keep only valid transport_set_click fields: enabled, gain_db (-40..+6), record_only, emphasis."""
    if not isinstance(data, dict):
        return {}
    out = {}
    for k in ("enabled", "record_only", "emphasis"):
        if isinstance(data.get(k), bool):
            out[k] = data[k]
    g = data.get("gain_db")
    if isinstance(g, (int, float)) and not isinstance(g, bool):
        out["gain_db"] = max(-40.0, min(6.0, float(g)))
    return out


def click_read(session_dir):
    """Read the session's saved click settings from .hypnomix-click.json, or {} when none are kept."""
    try:
        p = Path(session_dir) / CLICK_FILE
        if not p.is_file():
            return {}
        return _click_clean(json.loads(p.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def click_write(session_dir, updates):
    """Merge valid click fields into <session_dir>/.hypnomix-click.json (best effort; never breaks a call)."""
    from hypnomix.core import atomic
    clean = _click_clean(updates)
    if not clean:
        return {}
    try:
        d = Path(session_dir)
        if not d.is_dir():
            return {}
        cur = click_read(d)
        cur.update(clean)
        atomic.write_json(d / CLICK_FILE, cur, indent=2, sort_keys=True)
        return cur
    except OSError:
        return {}


def _err(rid, code, message):
    return json.dumps({"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}).encode()


ENGINE = Engine()
STATE = {"daw": False}            # the app was started in DAW mode (`hypnomix app --daw`)
_PAUSED_FOR_M4L = False
_PAUSE_M4L_IN_FLIGHT = False
_PAUSE_M4L_LOCK = threading.Lock()  # the in-flight check and set are one step: concurrent device polls start one worker
_PAUSE_OP_WAIT = 2.0                # how long the pause waits for a start/restart in progress before giving up
_PAUSE_SAVE_TIMEOUT = RPC_TIMEOUT   # the pre-pause save gets the same time as any other save call
M4L_PAUSE_NOTICE = (
    "Studio engine paused automatically for Max for Live standalone mode (low CPU). "
    "Click Start in HypnoDAW when you want the Studio engine again."
)
M4L_PAUSE_SAVE_FAILED_NOTICE = (
    "Max for Live connected, but the Studio engine was NOT paused: saving the session first did not work. "
    "Your edits are still in the open session. Save it (Cmd/Ctrl+S), then stop the engine if you want low-CPU mode."
)
M4L_PAUSE_BUSY_NOTICE = (
    "Max for Live connected while the Studio engine was starting, so it was not paused. "
    "Stop the engine yourself if you want low-CPU mode."
)


def _clear_m4l_pause():
    """Clear Max for Live standalone pause flag when the user explicitly starts HypnoDAW."""
    global _PAUSED_FOR_M4L
    if _PAUSED_FOR_M4L:
        _PAUSED_FOR_M4L = False
        with ENGINE.lock:
            if ENGINE.notice == M4L_PAUSE_NOTICE:
                ENGINE.notice = ""


def _start_pause_worker(fn):
    threading.Thread(target=fn, name="hypnomix-pause-for-m4l", daemon=True).start()


def _resume_live_help():
    """Resume a still-valid 24-hour Live Help session (its saved code and expiry), so its logs stream again at once."""
    try:
        from hypnomix.app import remote_support as RS
        RS.SESSION.restore_if_active(engine=ENGINE)
        return bool(RS.SESSION.active)
    except Exception:                 # a bad saved session never stops the app from starting
        return False


def resume_live_help_in_background():
    """Start the Live Help resume on a daemon thread: the app's start never waits on the session file or the network."""
    t = threading.Thread(target=_resume_live_help, name="hypnomix-support-resume", daemon=True)
    t.start()
    return t


def _pause_save_problem(eng):
    """Save the open session before a pause -> "" when it was saved, else why not. Uses the normal save timeout and
    reads the reply: an HTTP error, a JSON-RPC error or a tool isError all count as not saved."""
    url = eng.url()
    if not url:
        return "the engine did not answer"
    try:
        end_preview("pausing Studio engine for Max for Live")
    except Exception:
        pass
    try:
        code, raw = post_json(url, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                    "params": {"name": "session_save", "arguments": {}}}, timeout=_PAUSE_SAVE_TIMEOUT)
    except Exception as e:
        return f"the save did not finish ({e or type(e).__name__})"
    if code != 200:
        return f"the engine answered HTTP {code}"
    bad = _failed_ids(code, raw)
    if bad is True or (isinstance(bad, set) and bad):
        return "the engine reported an error while saving"
    return ""


def pause_engine_for_m4l(reason="m4l"):
    """Auto-shut down `hypnomix-engine` when any Max for Live device connects so HypnoMix runs in standalone mode.

    Never loses work and never interrupts a start: the session is saved first (and the pause is called off when that
    save fails), and the engine is only stopped while holding its op lock (a start or restart in progress calls the
    pause off instead). Either way the engine notice says what happened."""
    global _PAUSED_FOR_M4L, _PAUSE_M4L_IN_FLIGHT
    eng = ENGINE
    proc = eng.proc
    state = eng.state
    if (proc is None or proc.poll() is not None) and state not in ("running", "starting", "crashed"):
        return {"was_running": False, "engine_running": False}
    with _PAUSE_M4L_LOCK:
        _PAUSED_FOR_M4L = True
        if _PAUSE_M4L_IN_FLIGHT:
            return {"was_running": True, "engine_running": False, "paused_for_m4l": True, "stopping": True}
        _PAUSE_M4L_IN_FLIGHT = True
        was_stopping = eng._stopping
        eng._stopping = True
    reason_label = str(reason or "m4l")

    def _call_off(notice, line):
        global _PAUSED_FOR_M4L
        _PAUSED_FOR_M4L = False
        with eng.lock:
            eng._stopping = was_stopping
            eng.notice = notice
            eng._say(line)

    def _worker():
        global _PAUSE_M4L_IN_FLIGHT
        try:
            if not eng._op.acquire(timeout=_PAUSE_OP_WAIT):     # a start/restart is in progress: never stop it mid-way
                _call_off(M4L_PAUSE_BUSY_NOTICE,
                          f"(Studio engine not paused for {reason_label}: it was starting; nothing was stopped)")
                return
            try:
                if eng.mode == "engine" and eng.state == "running":
                    why = _pause_save_problem(eng)
                    if why:                                     # unsaved work is never dropped: keep the engine running
                        _call_off(M4L_PAUSE_SAVE_FAILED_NOTICE,
                                  f"(Studio engine not paused for {reason_label}: the session could not be saved first: {why})")
                        return
                eng._stop(timeout=2.0, kill_wait=1.0)
                with eng.lock:
                    eng.error = ""
                    eng.notice = M4L_PAUSE_NOTICE
                    eng._say(f"(Studio engine paused automatically for {reason_label}: standalone low-CPU mode)")
            finally:
                eng._op.release()
        finally:
            with _PAUSE_M4L_LOCK:
                _PAUSE_M4L_IN_FLIGHT = False

    _start_pause_worker(_worker)
    return {"was_running": True, "engine_running": False, "paused_for_m4l": True, "stopping": True}


def m4l_standalone_status():
    """Fast O(1) check of whether `hypnomix-engine` is off for Max for Live standalone mode."""
    eng = ENGINE
    proc = eng.proc
    actually_running = bool((proc is not None and proc.poll() is None) or eng.state in ("running", "starting"))
    running = actually_running and not _PAUSE_M4L_IN_FLIGHT
    return {
        "standalone": not running,
        "engine_stopped": not running,
        "engine_running": running,
        "paused_for_m4l": bool(_PAUSED_FOR_M4L),
    }


# ---------------------------------------------------------------- the DAW view's files
ROOT = Path(__file__).with_name("daw")
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp"}


_BUNDLE_LOCK = threading.Lock()
_BUNDLE_CACHE = {}   # "css" | "js" -> (sig_tuple, raw_bytes, file_list)
_CSS_LINK_RE = re.compile(r'<link\s+rel="stylesheet"\s+href="(css/[^"]+)"\s*/?>')
_JS_SCRIPT_RE = re.compile(r'<script\s+src="(js/[^"]+)"\s*></script>')


def _daw_bundle(kind):
    """Build and cache an in-memory concatenated CSS or JS bundle from index.html's asset list.
    Invalidates automatically whenever index.html or any constituent file's (mtime_ns, size) changes."""
    idx_path = ROOT / "index.html"
    try:
        idx_st = idx_path.stat()
        idx_sig = (idx_st.st_mtime_ns, idx_st.st_size)
    except OSError:
        return None
    pat = _CSS_LINK_RE if kind == "css" else _JS_SCRIPT_RE
    with _BUNDLE_LOCK:
        cached = _BUNDLE_CACHE.get(kind)
        if cached is not None:
            sig, data, rels = cached
            try:
                cur_sig = [idx_sig]
                for rel in rels:
                    st = (ROOT / rel).stat()
                    cur_sig.append((st.st_mtime_ns, st.st_size))
                if tuple(cur_sig) == sig:
                    return data
            except OSError:
                pass
    try:
        html = idx_path.read_text(encoding="utf-8")
        rels = pat.findall(html)
        if not rels:
            return None
        parts = []
        sig_list = [idx_sig]
        sep = b"\n" if kind == "css" else b"\n;\n"
        for rel in rels:
            fp = (ROOT / rel).resolve()
            st = fp.stat()
            sig_list.append((st.st_mtime_ns, st.st_size))
            parts.append(fp.read_bytes())
        data = sep.join(parts)
    except OSError:
        return None
    with _BUNDLE_LOCK:
        _BUNDLE_CACHE[kind] = (tuple(sig_list), data, rels)
    return data


def _rewrite_html_for_bundles(html):
    """Collapse 22 CSS <link> tags into css/bundle.css and 100 JS <script> tags into js/bundle.js."""
    css_inserted = False

    def _sub_css(m):
        nonlocal css_inserted
        if not css_inserted:
            css_inserted = True
            return '<link rel="stylesheet" href="css/bundle.css">'
        return ""

    js_inserted = False

    def _sub_js(m):
        nonlocal js_inserted
        if not js_inserted:
            js_inserted = True
            return '<script src="js/bundle.js"></script>'
        return ""

    out = _CSS_LINK_RE.sub(_sub_css, html)
    out = _JS_SCRIPT_RE.sub(_sub_js, out)
    return out


# ---- style sheets for a browser without color-mix() (Safari 15.6, the WebKit of macOS 12)
# The page's own script (HX_stripColorMix in index.html) reads every style sheet a second time on such a browser and
# takes the color-mix() declarations out, so the solid fallback lines before them apply: about a third of a second
# of script on an older Mac for the 1.3 MB bundle, on every load, after a first paint without those backgrounds.
# Here the same is done once per sheet content, and that browser is handed the result directly. The page's script
# stays as it is: it finds no color-mix() left in these sheets and leaves them alone, and still mends the <style>
# tags the panels add later.
_COLOR_MIX_FN = "color-mix("
_COLOR_MIX_ESCAPED = "color-mi\\78("     # the same CSS function name, spelled with an escape (\78 is "x")
_CSS_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_CSS_MARK_RE = re.compile(r"""[\\"'(){};]""")
_NO_MIX_LOCK = threading.Lock()
_NO_MIX_CACHE = {}                  # sha256 of a sheet's bytes -> the sheet without color-mix()
_NO_MIX_CACHE_MAX = 64
_NO_MIX_LAST = [None, None]         # the last sheet asked for (the bundle is one bytes object while unchanged)
_UA_IOS_RE = re.compile(r"\b(?:iPhone OS|CPU OS) (\d+)_(\d+)")
_UA_CHROME_RE = re.compile(r"\b(?:Chrome|Chromium)/(\d+)")
_UA_FIREFOX_RE = re.compile(r"\bFirefox/(\d+)")
_UA_SAFARI_VERSION_RE = re.compile(r"\bVersion/(\d+)(?:\.(\d+))?")
_UA_MAC_RE = re.compile(r"\bMac OS X (\d+)[_.](\d+)")
_COLOR_MIX_SINCE_WEBKIT = (16, 2)   # Safari 16.2 (and iOS 16.2)
_COLOR_MIX_SINCE_MACOS = (13, 1)    # the macOS whose own WebKit is Safari 16.2's
_COLOR_MIX_SINCE_CHROME = 111
_COLOR_MIX_SINCE_FIREFOX = 113


def _strip_color_mix(css):
    """A style sheet's text without its color-mix() declarations: the same steps as HX_stripColorMix in index.html
    (comments out, then every declaration that holds color-mix( is dropped; strings, brackets and nested blocks are
    stepped over, and a block's opening line, an @supports test included, is kept as written). A sheet without
    color-mix( comes back untouched."""
    if _COLOR_MIX_FN not in css:
        return css
    css = _CSS_COMMENT_RE.sub("", css)
    out, start, depth, quote, skip = [], 0, 0, "", -1
    for m in _CSS_MARK_RE.finditer(css):
        i = m.start()
        if i == skip:                               # the character a backslash escapes inside a string
            continue
        c = css[i]
        if quote:
            if c == "\\":
                skip = i + 1
            elif c == quote:
                quote = ""
            continue
        if c == "\\":
            continue
        if c == '"' or c == "'":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            if depth:
                depth -= 1
        elif depth:
            continue
        elif c == "{":
            out.append(css[start:i + 1])
            start = i + 1
        else:                                       # ";" or "}": one declaration ends here
            decl = css[start:i]
            if _COLOR_MIX_FN not in decl:
                out.append(decl)
                out.append(c)
            elif c == "}":
                out.append(c)
            start = i + 1
    out.append(css[start:])
    return "".join(out)


def _css_without_color_mix(data):
    """A style sheet's bytes for a browser without color-mix(): _strip_color_mix() once per content (kept by its
    hash), and the name in what is left (an @supports test) spelled with a CSS escape. The test means the same to
    every browser, and the page's own script then finds no "color-mix(" in the sheet and does not redo the work."""
    if not isinstance(data, (bytes, bytearray)) or b"color-mix(" not in data:
        return data
    with _NO_MIX_LOCK:
        if _NO_MIX_LAST[0] is data:
            return _NO_MIX_LAST[1]
    key = hashlib.sha256(data).digest()
    with _NO_MIX_LOCK:
        got = _NO_MIX_CACHE.get(key)
    if got is None:
        try:
            text = bytes(data).decode("utf-8")
        except UnicodeDecodeError:
            return data
        got = _strip_color_mix(text).replace(_COLOR_MIX_FN, _COLOR_MIX_ESCAPED).encode("utf-8")
    with _NO_MIX_LOCK:
        if key not in _NO_MIX_CACHE and len(_NO_MIX_CACHE) >= _NO_MIX_CACHE_MAX:
            _NO_MIX_CACHE.clear()
        _NO_MIX_CACHE[key] = got
        _NO_MIX_LAST[:] = [data, got]
    return got


_LOCAL_MACOS = []


def _local_macos_version():
    """(major, minor) of this computer's macOS, or None on another system (looked up once)."""
    if not _LOCAL_MACOS:
        ver = None
        if sys.platform == "darwin":
            try:
                import platform
                parts = (platform.mac_ver()[0] or "").split(".")
                ver = (int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)
            except (ValueError, IndexError, OSError):
                ver = None
        _LOCAL_MACOS.append(ver)
    return _LOCAL_MACOS[0]


def _ua_lacks_color_mix(ua):
    """Does this User-Agent name a browser without CSS color-mix()? (Safari and WebKit before 16.2, Chrome before
    111, Firefox before 113.) The app's own window on a Mac is a WebKit view whose User-Agent has no Version/ and
    always says "Mac OS X 10_15_7": for that one the macOS of this computer decides, since the window runs here."""
    ua = str(ua or "")
    if not ua:
        return False
    m = _UA_IOS_RE.search(ua)
    if m:                                           # every iPhone and iPad browser is the system's WebKit
        return (int(m.group(1)), int(m.group(2))) < _COLOR_MIX_SINCE_WEBKIT
    m = _UA_CHROME_RE.search(ua)
    if m:
        return int(m.group(1)) < _COLOR_MIX_SINCE_CHROME
    m = _UA_FIREFOX_RE.search(ua)
    if m:
        return int(m.group(1)) < _COLOR_MIX_SINCE_FIREFOX
    if "AppleWebKit/" not in ua:
        return False
    m = _UA_SAFARI_VERSION_RE.search(ua)
    if m:
        return (int(m.group(1)), int(m.group(2) or 0)) < _COLOR_MIX_SINCE_WEBKIT
    m = _UA_MAC_RE.search(ua)
    if not m:
        return False
    named = (int(m.group(1)), int(m.group(2)))
    if named != (10, 15):                           # a real version (10_15 is what every newer macOS reports)
        return named < _COLOR_MIX_SINCE_MACOS
    local = _local_macos_version()
    return local is not None and local < _COLOR_MIX_SINCE_MACOS


def _request_headers(headers=None):
    """The request's headers as handed in (the server passes handle_get(..., headers=self.headers)), else None:
    nothing known about the browser, so the style sheet goes as written. Never looked up from the call stack."""
    return headers if headers is not None and hasattr(headers, "get") else None


def _query_flag(q, *names):
    for name in names:
        raw = q.get(name) if isinstance(q, dict) else None
        if isinstance(raw, (list, tuple)):
            raw = raw[0] if raw else None
        if str(raw or "").strip().lower() in ("1", "true", "yes"):
            return True
    return False


def _wants_no_color_mix(q, headers=None):
    """Is this style sheet for a browser without color-mix()? Asked for outright (?noColorMix=1, or the page opened
    with ?hxNoColorMix=1), or told by the User-Agent."""
    if _query_flag(q, "noColorMix", "hxNoColorMix"):
        return True
    headers = _request_headers(headers)
    if headers is None:
        return False
    try:
        if re.search(r"[?&]hxNoColorMix=1(?:&|#|$)", str(headers.get("Referer") or "")):
            return True
        return _ua_lacks_color_mix(headers.get("User-Agent"))
    except Exception:
        return False


# The page's own script fetches every <link> style sheet a second time on a browser without color-mix(). A sheet this
# server already hands that browser without color-mix() is marked, and the script is told to leave marked ones alone:
# no second 1.3 MB download, no third of a second of script, and no first paint without those backgrounds.
_NO_MIX_LINK_RE = re.compile(r'<link(\s+rel="stylesheet"\s+href="css/[^"]+")')
_NO_MIX_FIXLINK_OLD = "if (link.__hxNoMix || !link.href"
_NO_MIX_FIXLINK_NEW = "if (link.__hxNoMix || link.hasAttribute('data-hx-no-color-mix') || !link.href"


def _mark_sheets_without_color_mix(html):
    """The page for a browser without color-mix(): its own style sheets (css/..., the bundle too) marked as already
    without it, and the page's script told to skip marked sheets. If that script no longer reads as expected, the page
    is left as it was (the script then fetches the sheets again, finds nothing to take out, and leaves them)."""
    if _NO_MIX_FIXLINK_OLD not in html:
        return html
    html = html.replace(_NO_MIX_FIXLINK_OLD, _NO_MIX_FIXLINK_NEW, 1)
    return _NO_MIX_LINK_RE.sub(r'<link data-hx-no-color-mix="1"\1', html)


def page(token, nonce, no_color_mix=False):
    """The DAW view's page: the token in, and the nonce on each of its inline scripts (the CSP lets nothing else
    inline run; its other scripts are files of this folder). `no_color_mix`: for a browser this server hands its
    style sheets without color-mix() (see _wants_no_color_mix)."""
    from hypnomix.app import update as UP
    html = (ROOT / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", token).replace("__VERSION__", UP.current())
    html = html.replace("<script>", f'<script nonce="{nonce}">')
    html = html.replace("</head>", _review_layout_meta() + "</head>", 1)
    if os.environ.get("HYPNOMIX_NO_BUNDLE") != "1":
        html = _rewrite_html_for_bundles(html)
    if no_color_mix:
        html = _mark_sheets_without_color_mix(html)
    if _personal("personal.css"):
        html = html.replace("</head>", '<link rel="stylesheet" href="personal/personal.css">\n</head>', 1)
    if _personal("personal.js"):
        html = html.replace("</body>", '<script src="personal/personal.js"></script>\n</body>', 1)
    return html.encode()


def _review_layout_meta():
    """Which layout Review opens in, known to the page before its first paint: it never shows one and then changes to the other."""
    from html import escape
    from hypnomix.app import guided_review as GR
    try:
        return f'<meta name="hx-review-layout" content="{escape(json.dumps(GR.get_layout_pref()), quote=True)}">\n'
    except Exception:                                  # a damaged file never keeps the DAW view from opening
        return ""


PERSONAL = ("personal.css", "personal.js")


def _personal(name):
    """An optional local stylesheet and script (<HypnoMix home>/studio/), loaded after everything else when present.
    Only these two names, only from that folder."""
    if name not in PERSONAL:
        return None
    home = Path(os.environ.get("HYPNOMIX_HOME", "~/.hypnomix")).expanduser()
    f = home / "studio" / name
    return f if f.is_file() else None


_STATIC_CACHE_LOCK = threading.Lock()
_STATIC_CACHE = {}   # str(resolved_path) -> (mtime_ns, size, raw_bytes)
_STATIC_CACHE_MAX = 256
_STATIC_HEADERS = {"Cache-Control": "no-cache"}
_CSS_HEADERS = {"Cache-Control": "no-cache", "Vary": "User-Agent"}    # a style sheet's bytes depend on the browser
_ROOT_RESOLVED = None


def static(rel):
    """A file of the DAW view, only from inside its folder, only known types, and never its page raw (the page is
    only served with the token and the nonce put in: see page()). Cached by (mtime_ns, size) for instant 200/304."""
    global _ROOT_RESOLVED
    root_res = _ROOT_RESOLVED
    if root_res is None:
        root_res = ROOT.resolve()
        _ROOT_RESOLVED = root_res
    f = (ROOT / rel).resolve()
    if root_res not in f.parents or f.suffix not in TYPES or f.suffix == ".html":
        return None
    key = str(f)
    try:
        st = os.stat(key)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    sig = (st.st_mtime_ns, st.st_size)
    with _STATIC_CACHE_LOCK:
        hit = _STATIC_CACHE.get(key)
        if hit is not None and hit[0] == sig:
            return 200, hit[1], TYPES[f.suffix], _STATIC_HEADERS
    try:
        raw = f.read_bytes()
    except OSError:
        return None
    with _STATIC_CACHE_LOCK:
        if len(_STATIC_CACHE) >= _STATIC_CACHE_MAX:
            _STATIC_CACHE.clear()
        _STATIC_CACHE[key] = (sig, raw)
    return 200, raw, TYPES[f.suffix], _STATIC_HEADERS


def available(probe=False):
    """Is DAW mode usable here: the app was started with --daw, or an engine program is found, or one is running or
    attached? (With probe, a HypnoDAW window answering on the attach address counts too: a short look.) An app
    that has not added HypnoDAW (Setup → Extras) and has no engine says no, so its page shows no Studio tab."""
    if STATE["daw"] or ENGINE.mode in ("engine", "attached") or find_engine() is not None:
        return True
    return bool(probe and is_engine(ENGINE.attach_url, timeout=0.4))


def dirty():
    """True while the engine this app started holds changes that were not saved (for the updater and the native app:
    ask the person before quitting or restarting)."""
    return ENGINE.unsaved()


def save():
    """Save the open session through the engine (session_save): the status, or RuntimeError."""
    return ENGINE.save()


# ---------------------------------------------------------------- the phone page (Share & Mobile Collab)
_MOBILE_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp"}
_MOBILE_REL_RE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*){0,3}")
_MOBILE_PAGE = "/daw/mobile/mobile.html"


def _mobile_root():
    """The folder of the phone page: the copy inside the app, else the collab site named by HYPNOMIX_COLLAB_SITE or
    checked out beside this repository (developers only). None when this copy of the app has no phone page."""
    places = [ROOT / "mobile"]
    env = os.environ.get("HYPNOMIX_COLLAB_SITE")
    if env:
        places.append(Path(env).expanduser() / "public")
    for parent in list(ROOT.resolve().parents)[2:6]:       # a list first: Python 3.9 cannot slice .parents
        places += [parent / "sites" / "hypnomix-collab" / "public", parent / "ai-producer" / "sites" / "hypnomix-collab" / "public"]
    for d in places:
        try:
            if (d / "mobile.html").is_file():
                return d.resolve()
        except OSError:
            continue
    return None


def _mobile_get(path, q):
    """The phone page and its files, by plain name only. The page's own links are relative, so it has a folder of its
    own (/daw/mobile/); the short address in a shared link leads there with its session kept."""
    if path in ("/daw/mobile.html", "/daw/mobile", "/daw/mobile/"):
        query = urllib.parse.urlencode({k: (v[0] if isinstance(v, (list, tuple)) and v else v) for k, v in (q or {}).items()})
        return 302, b"", _MOBILE_TYPES[".html"], {"Location": _MOBILE_PAGE + ("?" + query if query else "")}
    missing = 404, {"error": "not found"}
    rel = path[len("/daw/mobile/"):]
    ctype = _MOBILE_TYPES.get(os.path.splitext(rel)[1])
    if not _MOBILE_REL_RE.fullmatch(rel) or ctype is None or (rel.endswith(".html") and rel != "mobile.html"):
        return missing
    root = _mobile_root()
    if root is None:
        return 404, {"error": "the phone page is not part of this copy of the app"}
    try:
        f = (root / rel).resolve()                        # a link inside the folder must not lead out of it
        if root not in f.parents or not f.is_file():
            return missing
        return 200, f.read_bytes(), ctype, {"Cache-Control": "no-cache"}
    except OSError:
        return missing


def _byte_range(size, headers=None):
    """The part of a file a request asks for (Range, RFC 9110): (first, last), None for all of it, or "bad"."""
    get = getattr(headers, "get", None)
    m = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", ((get("Range") if get else "") or "").strip())
    if m is None or not (m[1] or m[2]):
        return None
    if m[1]:
        a, b = int(m[1]), min(int(m[2]), size - 1) if m[2] else size - 1
    else:                                                 # the last N bytes
        a, b = max(0, size - int(m[2])), size - 1
    return "bad" if a > b else (a, b)


def _audio_reply(path, ctype, headers=None):
    """An audio file for an <audio> player. Safari only plays a file it can ask for in parts."""
    size = path.stat().st_size
    extra = {"Accept-Ranges": "bytes"}
    part = _byte_range(size, headers)
    if part is None:
        return 200, path.read_bytes(), ctype, extra
    if part == "bad":
        return 416, b"", ctype, {"Content-Range": f"bytes */{size}"}
    a, b = part
    with open(path, "rb") as fh:
        fh.seek(a)
        data = fh.read(b - a + 1)
    return 206, data, ctype, dict(extra, **{"Content-Range": f"bytes {a}-{b}/{size}"})


# ---------------------------------------------------------------- Human Feel, Voice Convert, Time Travel, Amp & Tone, Collab
def _under(path, base):
    return path == base or path.startswith(base + "/")


def _human_first_get(path, q, headers, host_context, client_addr):
    if _under(path, "/api/daw/human-feel"):
        from hypnomix.store import human_profile as HP
        return HP.handle_get(path, q)
    if path == "/api/daw/generate/selection/roles":
        from hypnomix.app import daw_generate as DG
        return DG.handle_get(path, q)
    if _under(path, "/api/daw/voice-convert"):
        from hypnomix.app import daw_voice_convert as DVC
        return DVC.handle_get(path, q)
    if _under(path, "/api/daw/timetravel"):
        from hypnomix.app import daw_remix_snapshots as DRS
        r = DRS.handle_timetravel_get(path, q, engine=ENGINE)
        if r and r[0] == 200 and path == "/api/daw/timetravel/preview":     # the player wants the sound, not where it is
            try:
                return _audio_reply(Path(r[1]["path"]), r[1]["mime_type"], headers)
            except OSError:
                return 404, {"ok": False, "error": "The preview audio of this milestone is gone."}
        return r
    if _under(path, "/api/daw/amp-modeler"):
        from hypnomix.app import daw_amp_modeler as DAM
        return DAM.handle("GET", path, q if isinstance(q, dict) else {})
    if _under(path, "/api/daw/scoped-edit"):
        from hypnomix.app import daw_scoped_edits as DSE
        return DSE.handle_get(path, q, engine=ENGINE)
    if _under(path, "/api/daw/restoration"):
        from hypnomix.app import daw_restoration as DR
        return DR.handle_get(path, engine=ENGINE, q=q)
    if _under(path, "/api/daw/collab"):
        from hypnomix.app import daw_collab_bridge as DCB
        m = DCB.STEM_PATH_RE.fullmatch(path)
        if not m:
            return DCB.handle_get(path, q, engine=ENGINE, headers=headers, host_context=host_context, client_addr=client_addr)
        get = getattr(headers, "get", None)
        code, res = DCB.resolve_stem_audio(m[1], m[2], (get("X-Session-Passcode") if get else "") or "",
                                           host_context=host_context, client_addr=client_addr)
        if code != 200:
            return code, res
        try:
            return _audio_reply(res["path"], res["contentType"], headers)
        except OSError:
            return 404, {"ok": False, "error": "That stem is not available."}
    return None


def _human_first_post(path, body, headers, host_context, client_addr):
    payload = body if isinstance(body, dict) else {}
    if _under(path, "/api/daw/human-feel"):
        from hypnomix.store import human_profile as HP
        res = HP.handle_post(path, payload)
        if path == "/api/daw/human-feel/feedback" and res[1].get("entry"):
            from hypnomix.app import taste_signals as SIG
            SIG.feedback(res[1]["entry"])
        return res
    if path == "/api/daw/generate/selection":
        blocked = _generative_reaper_gate(payload)
        if blocked is not None:
            return blocked
        from hypnomix.app import daw_generate as DG
        return DG.handle_post(path, payload)
    if _under(path, "/api/daw/voice-convert"):
        from hypnomix.app import daw_voice_convert as DVC
        return DVC.handle_post(path, payload)
    if _under(path, "/api/daw/timetravel"):
        from hypnomix.app import daw_remix_snapshots as DRS
        return DRS.handle_timetravel_post(path, payload, engine=ENGINE)
    if _under(path, "/api/daw/amp-modeler"):
        from hypnomix.app import daw_amp_modeler as DAM
        return DAM.handle("POST", path, payload)
    if _under(path, "/api/daw/scoped-edit"):
        from hypnomix.app import daw_scoped_edits as DSE
        return DSE.handle_post(path, payload, engine=ENGINE)
    if _under(path, "/api/daw/restoration"):
        from hypnomix.app import daw_restoration as DR
        if path == DR.SWAP_ROUTE:                           # v2.4.0 live clip swap: import the restored take, mute the original
            return DR.handle_swap_live(payload, engine=ENGINE)
        return DR.handle_post(path, payload, engine=ENGINE)
    if _under(path, "/api/daw/collab"):
        from hypnomix.app import daw_collab_bridge as DCB
        return DCB.handle_post(path, body if isinstance(body, (bytes, bytearray)) else payload, ENGINE,
                               headers=headers, host_context=host_context, client_addr=client_addr)
    return None


# ---------------------------------------------------------------- v2.4.0 routes (synth patches, countermelody, Scala)
def _query_one(q, key):
    value = q.get(key) if isinstance(q, dict) else None
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    return value


def _synth_patch_route(method, path, data):
    """The Synth Patch Agent's JSON IPC (daw_synth_ipc.ROUTES names the paths), or None when the path is not one."""
    from hypnomix.app import daw_synth_ipc as DSI
    name = next((k for k, (_m, p) in DSI.ROUTES.items() if p == path), None)
    if name is None:
        return None
    want = DSI.ROUTES[name][0]
    if method != want:
        return 405, {"ok": False, "error": f"use {want} for {path}"}
    if name == "list":
        res = DSI.handle_list()
    elif name == "get":
        res = DSI.handle_get(_query_one(data, "id"))
    else:
        res = getattr(DSI, "handle_" + name)(data if isinstance(data, dict) else {})
    status = 200 if res.get("ok") else int(res.get("status") or 400)
    return status, res


def _v240_post(path, payload):
    if _under(path, "/api/daw/synth-patches"):
        return _synth_patch_route("POST", path, payload)
    if path in ("/api/daw/phaseit/status", "/api/daw/tempo-map/phaseit/status"):
        return 405, {"ok": False, "error": f"use GET for {path}"}
    if path == "/api/daw/countermelody/generate":
        from hypnomix.app import daw_countermelody as DCM
        return DCM.handle_generate(payload)
    if path == "/api/daw/scala/parse":
        from hypnomix.app import daw_countermelody as DCM
        return DCM.handle_scala_parse(payload)
    return None


# ---------------------------------------------------------------- the server's routes
def handle_get(path, q, token, headers=None, *, host_context=False, client_addr=""):
    """`host_context`: this request comes from this computer and carries the page's own proof (Collab's host-only
    routes ask for it). It is False unless the server says so."""
    if path in ("/daw", "/daw/index.html"):           # the page's assets are relative to /daw/: always go there
        return 302, b"", TYPES[".html"], {"Location": "/daw/"}
    if path == "/daw/":
        nonce = secrets.token_urlsafe(16)
        return 200, page(token, nonce, no_color_mix=_wants_no_color_mix(q, headers)), TYPES[".html"], None, nonce
    if path.startswith("/daw/personal/"):
        f = _personal(path[len("/daw/personal/"):])
        return (200, f.read_bytes(), TYPES[f.suffix]) if f else (404, {"error": "not found"})
    if path == "/daw/css/bundle.css":
        data = _daw_bundle("css")
        if data is not None and _wants_no_color_mix(q, headers):
            data = _css_without_color_mix(data)             # Safari 15.6 (macOS 12): ready-made, nothing to redo there
        return (200, data, TYPES[".css"], _CSS_HEADERS) if data is not None else (404, {"error": "not found"})
    if path == "/daw/js/bundle.js":
        data = _daw_bundle("js")
        return (200, data, TYPES[".js"], _STATIC_HEADERS) if data is not None else (404, {"error": "not found"})
    if path == "/daw/mobile.html" or _under(path, "/daw/mobile"):
        return _mobile_get(path, q)
    if path.startswith("/daw/"):
        got = static(path[len("/daw/"):])
        if got and path.endswith(".css") and got[0] == 200:
            data = _css_without_color_mix(got[1]) if _wants_no_color_mix(q, headers) else got[1]
            got = (got[0], data, got[2], _CSS_HEADERS) + tuple(got[4:])
        return got or (404, {"error": "not found"})
    r = _human_first_get(path, q, headers, host_context, client_addr)
    if r is not None:
        return r
    if path == "/api/daw/phaseit/status":             # Phase-It grid: is it there (session/phaseit_grid.py, when installed)
        try:
            from hypnomix.session.phaseit_grid import phaseit_available
            st = phaseit_available()
        except ImportError:
            return 200, {"ok": True, "available": False, "reason": "Phase-It grid is not installed in this build."}
        except Exception as e:
            return 200, {"ok": True, "available": False, "reason": f"Phase-It grid check failed: {e}"}
        return 200, (dict({"ok": True, "available": bool(st.get("ready", False))}, **st) if isinstance(st, dict) else {"ok": True, "available": bool(st)})
    if path == "/api/daw/tempo-map/phaseit/status":   # the same readiness, as the tempo map reports it (daw_tempo_map.py)
        from hypnomix.app import daw_tempo_map as DTM
        return 200, DTM.phaseit_status()
    if _under(path, "/api/daw/synth-patches"):         # Synth Patch Agent: list and one patch (daw_synth_ipc.py)
        r = _synth_patch_route("GET", path, q)
        if r is not None:
            return r
    if path in ("/api/daw/countermelody/generate", "/api/daw/scala/parse",
                "/api/daw/style-dna/scan", "/api/daw/style-dna/save-profile"):
        return 405, {"ok": False, "error": f"use POST for {path}"}
    if path == "/api/daw/pad-flavors":
        from hypnomix.create import pad_sampler as PS
        return 200, {"ok": True, "flavors": PS.list_pad_flavors()}
    if path == "/api/daw/state":
        if ENGINE.engine_dirty():                         # the engine's own unsaved flag: a change made without the app counts
            ENGINE._switch_meters()                       # unsaved anyway: the view's held-back RMS switch goes in now
        st = ENGINE.status()
        if st["mode"] is None and not st["binary"] and st["state"] == "stopped" and not _PAUSED_FOR_M4L:
            st = ENGINE.attach()                          # a window may have been opened since: look again
        try:
            from hypnomix.app import engine_addon
            addon = engine_addon.brief()                  # the add-on: added, or a newer one wanted (the view says so)
        except Exception:
            addon = {}
        link = sys.modules.get("hypnomix.app.studio_link")    # what a paired phone changed: the page's Undo takes it back
        return 200, dict(st, phone_edits=link.phone_edits() if link else None, daw_mode=STATE["daw"], available=available(), studio_supported=bool(addon.get("supported", True)), addon=addon, autosave=autosave_info())
    if path == "/api/daw/recent":
        raw_refresh = q.get("refresh") if isinstance(q, dict) else None
        if isinstance(raw_refresh, (list, tuple)):
            raw_refresh = raw_refresh[0] if raw_refresh else None
        force_refresh = str(raw_refresh or "").strip().lower() in ("1", "true", "yes")
        cache_key = (str(default_sessions_dir()), os.environ.get("HYPNOMIX_HOME", ""), str(ENGINE.session or ""))
        now = time.monotonic()
        if (
            not force_refresh
            and _RECENT_API_CACHE["payload"] is not None
            and _RECENT_API_CACHE["key"] == cache_key
            and (now - _RECENT_API_CACHE["ts"]) < _RECENT_API_CACHE_TTL
        ):
            return 200, _RECENT_API_CACHE["payload"]
        discovered = discover_imports(budget_sec=0.35)
        payload = {
            "recent": recent_sessions(include_discovered_imports=discovered, budget_sec=0.35),
            "autosaves": autosave_and_recovery_sessions(budget_sec=0.25),
            "ableton_projects": discovered,
            "default_dir": str(default_sessions_dir()),
        }
        _RECENT_API_CACHE["key"] = cache_key
        _RECENT_API_CACHE["ts"] = time.monotonic()
        _RECENT_API_CACHE["payload"] = payload
        return 200, payload
    if path == "/api/daw/recovery":
        return 200, {"autosaves": autosave_and_recovery_sessions(), "default_dir": str(default_sessions_dir())}
    if path == "/api/daw/discover-imports":
        return 200, {"projects": discover_imports()}
    if path == "/api/daw/external-projects":
        return external_projects_handle({"action": "list"})
    if path == "/api/daw/import":
        return 200, import_status(str(q.get("job") or ""))
    if path == "/api/daw/mpe":
        return mpe_get(q.get("track_id"))
    if path == "/api/daw/entrancer":
        return 200, entrancer_get()
    if path == "/api/daw/audio":
        raw_refresh = q.get("refresh") if isinstance(q, dict) else None
        if isinstance(raw_refresh, (list, tuple)):
            raw_refresh = raw_refresh[0] if raw_refresh else None
        refresh = str(raw_refresh or "").strip().lower() in ("1", "true", "yes")
        return 200, daw_audio.get_audio_state(ENGINE, refresh_devices=refresh)
    if path == "/api/daw/support":
        from hypnomix.app import remote_support as RS
        RS.SESSION.restore_if_active(engine=ENGINE)
        return 200, RS.SESSION.status()
    if path == "/api/daw/generate/status":
        from hypnomix.app import daw_generate as DG
        from hypnomix.app import daw_remix as DR
        allowed, active_daw = DR.is_generative_allowed(_generative_daw_param(q))
        st = dict(DG.get_status())
        st["allowed"] = bool(allowed)
        st["active_daw"] = active_daw
        st["disabled_for_daw"] = None if allowed else (active_daw or "reaper")
        return 200, st
    if path == "/api/daw/remix/status":
        from hypnomix.app import daw_remix as DR
        g_raw = q.get("genre") if isinstance(q, dict) else None
        g_param = g_raw[0] if isinstance(g_raw, (list, tuple)) and g_raw else (str(g_raw) if g_raw else None)
        return 200, DR.get_remix_status(daw_name=_generative_daw_param(q), genre_id=g_param)
    if path == "/api/daw/remix/versions":
        from hypnomix.app import daw_remix_snapshots as DRS
        return 200, DRS.list_remix_versions(ENGINE.session, engine=ENGINE)
    if path == "/api/daw/remix/clipboard":
        from hypnomix.app import daw_remix_snapshots as DRS
        return 200, DRS.load_clipboard()
    if path == "/api/daw/remix/ai_audio_status":
        from hypnomix.app import daw_remix as DR
        allowed, active_daw = DR.is_generative_allowed(_generative_daw_param(q))
        if not allowed:
            return 403, {"ok": False, "error": _REAPER_GENERATIVE_ERROR, "disabled_for_daw": active_daw or "reaper"}
        from hypnomix.app import daw_ai_audio as DAA
        from hypnomix.app import daw_vst_render as DVR
        st = DAA.get_local_ai_audio_status()
        st["vst3_ready"] = bool(DVR.find_pedalboard_python() and (DVR.find_plugin_path("vital") or DVR.find_plugin_path("surge_xt") or DVR.find_plugin_path("ob_xd")))
        st["equator2_presets_sample"] = {
            "pad": DVR.scan_equator2_presets("pad", limit=4),
            "wobble_bass": DVR.scan_equator2_presets("wobble_bass", limit=4),
        }
        return 200, st
    if path.startswith("/api/daw/groove_drummer/"):
        from hypnomix.app import daw_groove_drummer as DGD
        return DGD.handle_get(path, q)
    if path == "/api/daw/hypnojam" or path.startswith("/api/daw/hypnojam/"):
        try:
            from hypnomix.app import daw_hypnojam as DHJ
        except ImportError:
            return 503, {"ok": False, "error": "HypnoJam backend is not installed"}
        try:
            return DHJ.handle_get(path, q, engine=ENGINE)
        except TypeError:
            return DHJ.handle_get(path, q)
    if path.startswith("/api/daw/ai/"):
        return _ai_get(path, q)
    if path == "/api/daw/separate-stems" or path == "/api/daw/separate-stems/status" or path.startswith("/api/daw/separate-stems/"):
        try:
            from hypnomix.app import daw_stems as DSTM
        except ImportError:
            return 503, {"ok": False, "error": "Stem separation backend is not installed"}
        return DSTM.handle_get(path, q)
    if path.startswith("/api/daw/push"):
        from hypnomix.app import push3_bridge as P3
        return P3.handle_get(path, q)
    if path.startswith("/api/daw/custom-device/"):
        from hypnomix.app import daw_custom_device as DCD
        return DCD.handle("GET", path, dict(q) if isinstance(q, dict) else {}, engine=ENGINE)
    return None


def _text(body, key, required=True):
    v = body.get(key)
    if v in (None, "") and not required:
        return None
    if not isinstance(v, str) or not v.strip() or len(v) > 4096 or "\x00" in v:
        raise ValueError(f"this request needs \"{key}\" (text)")
    return v


def _unsaved(body):
    """None when the request may go on, else the answer: stop, restart, open and new would lose work the person has not
    saved (HTTP 409 {"error": "unsaved", "dirty": true}) unless the body says "discard": true, or "save": true (save
    first: a save that fails is the answer, and nothing is lost)."""
    if body.get("discard") is True:
        if ENGINE.unsaved():                           # the person chose to throw this work away: its recovery copies go too
            autosave_clear(ENGINE.session)
        return None
    if not ENGINE.unsaved():
        return None
    if body.get("save") is True:
        try:
            ENGINE.save()
        except RuntimeError as e:
            return 409, {"error": f"could not save the session first, so nothing was stopped: {e}", "dirty": True}
        return None
    return 409, {"error": "unsaved", "dirty": True}


def carries(track_id):
    """POST /api/daw/carries {track_id}: what the route carries that is not a vocal (automation_rules.non_vocal, a bus
    that feeds it read in turn), so the page's automation lanes can refuse a level or plug-in write on a mixed bus
    before sending it, in the same words: {trackName, others, level, plugin} (the two refusals, "" when allowed). The
    engine connection checks every write again as it is sent; this only reads."""
    from hypnomix.engineer import automation_rules as AR
    url = ENGINE.url()
    if not url:
        return 503, {"error": "the engine is not running"}
    facts = ENGINE._read_tool(url, "automation_list", {"track_id": str(track_id)})
    if facts is None:
        return 404, {"error": f"what route {track_id} carries could not be read from the engine (automation_list)"}
    others = AR.non_vocal(facts, read=lambda tool, args: ENGINE._read_tool(url, tool, args))
    say = lambda k: AR.sentence([AR.mixed_bus(facts, others, k)]) if others else ""
    return 200, {"trackName": facts.get("trackName"), "others": others, "level": say("gain"), "plugin": say("plugin")}


def original_line(track_id, control):
    """POST /api/daw/original {track_id, control}: the level lane's original line (engineer/automation_original.py:
    the line before HypnoMix's first write to it, kept in the session's folder; the line as heard now when none is kept
    yet), so the page's drags stop where the engine connection would refuse: {points: [[t, dB], ...]} or {value: dB},
    and kept (true when it was kept). Only reads: the engine connection keeps it as the first write is sent."""
    from hypnomix.engineer import automation_original as AO
    from hypnomix.engineer import automation_rules as AR
    url = ENGINE.url()
    if not url:
        return 503, {"error": "the engine is not running"}
    if AR.kind(control) not in AR.LEVEL_KINDS:
        return 400, {"error": "only a fader, trim or send lane has an original line"}
    facts = ENGINE._read_tool(url, "automation_list", {"track_id": str(track_id)})
    lane = ENGINE._read_tool(url, "automation_get", {"track_id": str(track_id), "control": str(control)})
    if facts is None or lane is None:
        return 404, {"error": f"route {track_id}'s {control} lane could not be read from the engine"}
    folder = AO.folder_of(ENGINE._read_tool(url, "session_list_snapshots", {}))
    line, entry, why = AO.pick(folder, str(track_id), str(control), lane, AR.current_of(facts, AR.canon_control(str(control))))
    if why:
        return 200, {"unknown": why}
    body = {"points": [[t, v] for t, v in line.points]} if line.points else {"value": line(0.0)}
    body["kept"] = entry is None
    return 200, body


def _int_in(body, key, lo, hi):
    v = body.get(key)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not (lo <= v <= hi):
        raise ValueError(f"{key} must be a whole number from {lo} to {hi}")
    return v


def _bool_opt(body, key):
    v = body.get(key)
    if v is None:
        return None
    if not isinstance(v, bool):
        raise ValueError(f"{key} must be true or false")
    return v


def _mpe_presets_list():
    from hypnomix.project import mpe_presets as MP
    return [
        {
            "name": name,
            "zone": p["zone"],
            "members": p["members"],
            "member_bend_range": p["member_bend"],
            "global_bend_range": p["global_bend"],
            "about": p["about"],
        }
        for name, p in MP.PRESETS.items()
    ]


def _tool_result_data(r):
    if not isinstance(r, dict):
        return None
    if r.get("structuredContent") is not None:
        return r["structuredContent"]
    txt = ((r.get("content") or [{}])[0]).get("text")
    if isinstance(txt, str):
        try:
            return json.loads(txt)
        except ValueError:
            return txt
    return None


def _is_channel_filter_refusal(msg):
    low = (msg or "").lower()
    return ("clear_channel_filter" in low) or ("channel" in low and ("filter" in low or "force" in low))


def mpe_get(track_id=None):
    """GET /api/daw/mpe[?track_id=ID]: the MPE presets from mpe_presets.py, and when track_id is given and the engine
    is connected, the track's current MPE setting read from track_get_mpe."""
    out = {"presets": _mpe_presets_list()}
    if track_id not in (None, ""):
        tid = str(track_id).strip()
        if not tid or len(tid) > 4096 or "\x00" in tid:
            return 400, {"error": 'this request needs "track_id" (text)'}
        url = ENGINE.url()
        if not url:
            return 503, {"error": "the engine is not running"}
        out["mpe"] = ENGINE._read_tool(url, "track_get_mpe", {"track_id": tid})
    return 200, out


def mpe_set(body):
    """POST /api/daw/mpe: validate inputs server-side, call track_set_mpe, then read track_get_mpe back and return
    what the engine now says (never what was asked for)."""
    if not isinstance(body, dict):
        return 400, {"error": "request body must be a JSON object"}
    try:
        track_id = _text(body, "track_id")
        zone = body.get("zone")
        if not isinstance(zone, str) or zone not in ("off", "lower", "upper"):
            raise ValueError("zone must be off, lower or upper")
        members = _int_in(body, "members", 1, 15)
        member_bend = _int_in(body, "member_bend_range", 0, 96)
        global_bend = _int_in(body, "global_bend_range", 0, 96)
        clear_filter = _bool_opt(body, "clear_channel_filter")
        resend = _bool_opt(body, "resend")
    except ValueError as e:
        return 400, {"error": str(e)}
    if not ENGINE.connected():
        return 503, {"error": "the engine is not running"}
    args = {"track_id": track_id, "zone": zone}
    if zone != "off":
        if members is not None:
            args["members"] = members
        if member_bend is not None:
            args["member_bend_range"] = member_bend
        if global_bend is not None:
            args["global_bend_range"] = global_bend
        if clear_filter is True:
            args["clear_channel_filter"] = True
        if resend is not None:
            args["resend"] = resend
    try:
        r = ENGINE.call("tools/call", {"name": "track_set_mpe", "arguments": args}, timeout=15) or {}
    except RuntimeError as e:                         # the engine refuses as a JSON-RPC error ("MPE not changed: ...")
        msg = str(e)
        if _is_channel_filter_refusal(msg):
            return 409, {"error": msg, "channel_filter": True}
        return 502, {"error": msg, "channel_filter": False}
    if r.get("isError"):
        msg = ((r.get("content") or [{}])[0].get("text")) or "the engine refused the MPE setting"
        is_filter = _is_channel_filter_refusal(msg)
        return (409 if is_filter else 400), {"error": msg, "channel_filter": is_filter}
    try:
        rb = ENGINE.call("tools/call", {"name": "track_get_mpe", "arguments": {"track_id": track_id}}, timeout=15) or {}
    except RuntimeError as e:
        return 502, {"error": f"MPE was set, but reading it back failed: {e}"}
    if rb.get("isError"):
        msg = ((rb.get("content") or [{}])[0].get("text")) or "could not read MPE back from the engine"
        return 502, {"error": msg}
    return 200, {"ok": True, "mpe": _tool_result_data(rb)}


_PLUGIN_BUNDLE_SUFFIXES = frozenset({".component", ".vst3", ".clap", ".lv2"})


def plugin_search_dirs(platform=None):
    """Standard OS plug-in install directories inspected for newly added or updated bundles."""
    plat = platform or sys.platform
    if plat == "darwin":
        home = Path.home()
        return [
            Path("/Library/Audio/Plug-Ins/Components"),
            Path("/Library/Audio/Plug-Ins/VST3"),
            Path("/Library/Audio/Plug-Ins/CLAP"),
            home / "Library" / "Audio" / "Plug-Ins" / "Components",
            home / "Library" / "Audio" / "Plug-Ins" / "VST3",
            home / "Library" / "Audio" / "Plug-Ins" / "CLAP",
        ]
    if plat == "win32":
        out = []
        cpf = os.environ.get("CommonProgramFiles") or r"C:\Program Files\Common Files"
        out.append(Path(cpf) / "VST3")
        out.append(Path(cpf) / "CLAP")
        lad = os.environ.get("LOCALAPPDATA")
        if lad:
            out.append(Path(lad) / "Programs" / "Common" / "VST3")
            out.append(Path(lad) / "Programs" / "Common" / "CLAP")
        return out
    return []


def _plugin_scan_state_path():
    return conf_path().parent / "plugin-scan-state.json"


def _load_plugin_scan_state():
    from hypnomix.core import atomic
    raw = atomic.load_json(_plugin_scan_state_path(), None, warn=False)
    return raw if isinstance(raw, dict) else None


def _record_plugin_scan_state(bundles_mtimes, scan_ts=None):
    from hypnomix.core import atomic
    p = _plugin_scan_state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    ts = float(scan_ts) if scan_ts is not None else time.time()
    clean = {str(k): float(v) for k, v in (bundles_mtimes or {}).items()}
    atomic.write_json(p, {"last_scan_ts": ts, "bundles": clean})


def _plugin_status_timestamp(st):
    if not isinstance(st, dict):
        return None
    for key in ("lastScanTime", "last_scan_ts", "lastScanAt", "lastScan"):
        val = st.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)) and float(val) > 0:
            return float(val)
    return None


def _plugin_bundle_mtime(path, _st=None):
    p_str = str(path)
    try:
        st = _st if _st is not None else os.stat(p_str)
    except OSError:
        return 0.0
    mt = float(st.st_mtime)
    if stat.S_ISDIR(st.st_mode):
        contents_p = os.path.join(p_str, "Contents")
        try:
            cst = os.stat(contents_p)
            if cst.st_mtime > mt:
                mt = float(cst.st_mtime)
        except OSError:
            return mt
        for sub in ("Info.plist", "MacOS"):
            try:
                sst = os.stat(os.path.join(contents_p, sub))
                if sst.st_mtime > mt:
                    mt = float(sst.st_mtime)
            except OSError:
                pass
    return mt


def scan_plugin_bundles(dirs=None):
    """Return {path_str: {name, path, format, mtime}} for plug-in bundles found in standard directories."""
    roots = list(dirs) if dirs is not None else plugin_search_dirs()
    found = {}

    def _walk(cur_dir, depth):
        if depth > 2:
            return
        try:
            with os.scandir(cur_dir) as it:
                for ent in it:
                    name = ent.name
                    if name.startswith("."):
                        continue
                    dot = name.rfind(".")
                    suf = name[dot:].lower() if dot > 0 else ""
                    if suf in _PLUGIN_BUNDLE_SUFFIXES:
                        ep = ent.path
                        try:
                            st = ent.stat(follow_symlinks=True)
                        except OSError:
                            st = None
                        mt = _plugin_bundle_mtime(ep, _st=st)
                        found[ep] = {
                            "name": name,
                            "path": ep,
                            "format": suf[1:],
                            "mtime": round(mt, 3),
                            "_mtime_raw": mt,
                        }
                    elif depth < 2:
                        try:
                            if ent.is_dir(follow_symlinks=False):
                                _walk(ent.path, depth + 1)
                        except OSError:
                            continue
        except OSError:
            return

    for root in roots:
        rp = os.path.expanduser(str(root))
        if os.path.isdir(rp):
            _walk(rp, 0)
    return found


def detect_new_plugins(dirs=None, last_scan_ts=None):
    """Compare installed plug-in bundle mtimes against the last recorded scan state.

    Returns (new_plugins_list, latest_mtime, current_bundles_mtime_map).
    """
    saved = _load_plugin_scan_state()
    has_state = isinstance(saved, dict)
    stored_ts = 0.0
    stored_bundles = {}
    if has_state:
        raw_ts = saved.get("last_scan_ts")
        if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool) and math.isfinite(float(raw_ts)):
            stored_ts = float(raw_ts)
        if isinstance(saved.get("bundles"), dict):
            stored_bundles = {
                str(k): float(v)
                for k, v in saved["bundles"].items()
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))
            }

    eff_ts = stored_ts
    if isinstance(last_scan_ts, (int, float)) and not isinstance(last_scan_ts, bool) and math.isfinite(float(last_scan_ts)):
        eff_ts = max(eff_ts, float(last_scan_ts))

    scanned = scan_plugin_bundles(dirs=dirs)
    cur_mtimes = {k: v["_mtime_raw"] for k, v in scanned.items()}
    latest = max(cur_mtimes.values(), default=0.0)
    new_plugins = []

    for path_s, info in sorted(scanned.items(), key=lambda kv: (kv[1]["name"].lower(), kv[0])):
        mt = info["_mtime_raw"]
        if has_state:
            prev = stored_bundles.get(path_s)
            is_new = (prev is None) or (mt > prev + 1e-6) or (eff_ts > 0.0 and mt > eff_ts + 1e-6)
        else:
            is_new = (eff_ts <= 0.0) or (mt > eff_ts + 1e-6)
        if is_new:
            new_plugins.append({
                "name": info["name"],
                "path": info["path"],
                "format": info["format"],
                "mtime": info["mtime"],
            })
    return new_plugins, latest, cur_mtimes


def heal_hypnomix_plugin_signatures(dirs=None):
    """On macOS, verify user-installed HypnoMix plug-in bundles and ad-hoc re-sign any with broken signatures."""
    if sys.platform != "darwin":
        return []
    codesign_bin = shutil.which("codesign")
    if not codesign_bin:
        return []
    user_plugs = Path.home() / "Library" / "Audio" / "Plug-Ins"
    roots = list(dirs) if dirs is not None else [user_plugs / "VST3", user_plugs / "Components", user_plugs / "CLAP"]
    repaired = []
    for root in roots:
        rp = Path(root)
        if not rp.is_dir():
            continue
        try:
            entries = list(rp.iterdir())
        except OSError:
            continue
        for ent in entries:
            nm = ent.name
            if not nm.lower().startswith("hypno"):
                continue
            if ent.suffix.lower() not in (".vst3", ".component", ".clap"):
                continue
            if not os.access(ent, os.W_OK):
                continue
            try:
                chk = subprocess.run([codesign_bin, "-v", str(ent)], capture_output=True, timeout=5)
                if chk.returncode == 0:
                    continue
                fix = subprocess.run([codesign_bin, "--force", "--deep", "--sign", "-", str(ent)], capture_output=True, timeout=15)
                if fix.returncode == 0:
                    repaired.append(str(ent))
            except Exception:
                continue
    return repaired


def check_new_plugins_post(body=None, engine=None, dirs=None):
    """POST /api/daw/plugins/check-new: quietly detect newly installed/updated plug-ins and trigger incremental rescan."""
    eng = ENGINE if engine is None else engine
    repaired_sigs = heal_hypnomix_plugin_signatures(dirs=dirs)
    rescan_started = False
    can_scan = (
        eng is not None
        and callable(getattr(eng, "connected", None))
        and eng.connected()
        and not getattr(eng, "dummy", False)
        and "dummy" not in (getattr(eng, "backend", "") or "").lower()
    )
    if can_scan:
        url = eng.url()
        tool_names = {t.get("name") for t in (eng.tools() or []) if isinstance(t, dict)} if url else set()
        st = eng._read_tool(url, "plugin_scan_status", {}) or {} if (url and "plugin_scan_status" in tool_names) else {}
        status_ts = _plugin_status_timestamp(st)
        new_plugins, _latest, cur_bundles = detect_new_plugins(dirs=dirs, last_scan_ts=status_ts)
        scanners = st.get("scanners") or {}
        counts = st.get("counts") or {}
        au_empty = (
            sys.platform == "darwin"
            and bool(scanners.get("au"))
            and int(counts.get("au") or 0) == 0
        )
        if (new_plugins or repaired_sigs or au_empty) and url and "plugin_rescan" in tool_names and not st.get("scanning"):
            eng._read_tool(url, "plugin_rescan", {"force": False})
            rescan_started = True
            _record_plugin_scan_state(cur_bundles)
        elif not new_plugins and not _plugin_scan_state_path().is_file():
            _record_plugin_scan_state(cur_bundles)
    else:
        new_plugins, _latest, _cur_bundles = detect_new_plugins(dirs=dirs)
    return 200, {
        "ok": True,
        "new_plugins": new_plugins,
        "repaired_signatures": repaired_sigs,
        "rescan_started": rescan_started,
    }


MAX_AUDIO_TO_MIDI_BYTES = 256 * 1024 * 1024    # 256 MB cap on audio files read by audio-to-midi / slice endpoints
MAX_AUDIO_TO_MIDI_FRAMES = 48_000 * 60 * 20    # 20 minutes @ 48 kHz cap against malformed headers / OOM


def _normalize_session_root_dir(raw_root):
    """Normalize a session file (.ardour) or directory path to its realpath directory, or None."""
    if not raw_root or not isinstance(raw_root, (str, Path)):
        return None
    try:
        rp = Path(str(raw_root)).expanduser()
        cand_dir = rp.parent if rp.is_file() or rp.suffix.lower() == ".ardour" else rp
        if cand_dir.is_dir():
            return Path(os.path.realpath(cand_dir))
    except OSError:
        return None
    return None


def _dir_has_symlink_component(path, stop_at=None):
    """True if path (or any component below stop_at) is a symlink or Windows reparse point."""
    p = Path(path)
    stop = Path(stop_at) if stop_at is not None else None
    cur = p
    chain = []
    while True:
        chain.append(cur)
        if stop is not None and cur == stop:
            break
        if cur.parent == cur:
            break
        cur = cur.parent
    for comp in reversed(chain):
        if stop is not None and comp == stop:
            continue
        try:
            st = os.lstat(comp)
        except FileNotFoundError:
            continue
        except OSError:
            return True
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0):
            return True
    return False


def _audio_to_midi_managed_dirs():
    """Return HypnoMix's own managed clip/pad temp directories (only real non-symlink subdirs, never raw tempdir)."""
    dirs = []
    tmp_root = Path(os.path.realpath(tempfile.gettempdir()))
    candidates = [
        (tmp_root, tmp_root / "hypnodaw" / "clip_files"),
        (tmp_root, tmp_root / "hypnodaw_pad_instruments"),
    ]
    app_home = os.environ.get("HYPNOMIX_APP_HOME")
    if app_home:
        ah = Path(app_home).expanduser()
        if ah.is_dir():
            ah_real = Path(os.path.realpath(ah))
            candidates.append((ah_real, ah_real / "clip_files"))
    for base, cand in candidates:
        try:
            if _dir_has_symlink_component(cand, stop_at=base):
                continue
            st = os.lstat(cand)
            if not stat.S_ISDIR(st.st_mode):
                continue
            real = Path(os.path.realpath(cand))
            if real.is_relative_to(base) and real not in dirs:
                dirs.append(real)
        except OSError:
            continue
    return dirs


def _check_confined_regular_file(cand, allowed_roots):
    """Verify cand resolves to an existing regular file within allowed_roots and under the size cap."""
    try:
        real = Path(os.path.realpath(cand))
    except OSError:
        return None
    if not any(real.is_relative_to(root) for root in allowed_roots):
        return None
    try:
        st = os.stat(real)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("audio path must be a regular file")
    if st.st_size > MAX_AUDIO_TO_MIDI_BYTES:
        raise ValueError("audio file exceeds maximum supported size")
    return real


def _resolve_audio_to_midi_path(raw_path, session_dir=None, engine=None):
    """Resolve an audio path for audio_to_midi_post, strictly confined to the open session (or explicit session_dir when idle)."""
    if not isinstance(raw_path, str) or not raw_path.strip() or "\x00" in raw_path:
        raise ValueError("path must be a non-empty file path string")
    s = raw_path.strip()
    norm_parts = [part for part in re.split(r"[/\\]+", s) if part]
    if any(part == ".." for part in norm_parts):
        raise ValueError("path must not contain '..' traversal segments")

    eng = ENGINE if engine is None else engine
    active_ref = None
    if eng is not None:
        if hasattr(eng, "_session_dir") and callable(eng._session_dir):
            active_ref = eng._session_dir()
        if not active_ref:
            active_ref = getattr(eng, "session", None)
    if not active_ref and engine is None:
        active_ref = session_ref()

    active_root = _normalize_session_root_dir(active_ref)
    managed_roots = _audio_to_midi_managed_dirs()

    # When an engine session is open, strictly confine to the open session (plus managed HypnoMix clip/pad dirs)
    # and ignore any client-supplied session_dir pointing outside it.
    if active_root is not None:
        search_roots = [active_root]
        client_root = _normalize_session_root_dir(session_dir)
        if client_root is not None and client_root != active_root and client_root.is_relative_to(active_root):
            search_roots.append(client_root)
        allowed_roots = [active_root] + [m for m in managed_roots if m != active_root]
    else:
        client_root = _normalize_session_root_dir(session_dir)
        search_roots = [client_root] if client_root is not None else []
        allowed_roots = ([client_root] if client_root is not None else []) + [
            m for m in managed_roots if m != client_root
        ]

    p = Path(s).expanduser()
    if p.is_absolute():
        if not allowed_roots:
            raise FileNotFoundError("audio file not found")
        checked = _check_confined_regular_file(p, allowed_roots)
        if checked is not None:
            return checked
        raise FileNotFoundError("audio file not found")

    rel_p = Path(*norm_parts)
    fname = rel_p.name
    for sdir in search_roots:
        candidates = [sdir / rel_p, sdir / "audio" / rel_p, sdir / "clip_files" / fname]
        if len(norm_parts) == 1:
            candidates.append(sdir / "audio" / fname)
        interchange = sdir / "interchange"
        if interchange.is_dir():
            for af_dir in sorted(interchange.glob("*/audiofiles")):
                if af_dir.is_dir():
                    candidates.append(af_dir / fname)
        for cand in candidates:
            checked = _check_confined_regular_file(cand, allowed_roots)
            if checked is not None:
                return checked

    raise FileNotFoundError("audio file not found")


def _load_wav_samples(wav_path):
    """Read an audio file into (mono float64 numpy array, sr), using stdlib wave with dsp.load fallback."""
    import wave
    import numpy as np

    p = Path(wav_path)
    try:
        st = os.stat(p)
    except OSError:
        raise FileNotFoundError("audio file not found") from None
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("audio path must be a regular file")
    if st.st_size > MAX_AUDIO_TO_MIDI_BYTES:
        raise ValueError("audio file exceeds maximum supported size")
    try:
        with wave.open(str(p), "rb") as wf:
            sr = wf.getframerate()
            nch = wf.getnchannels()
            sw = wf.getsampwidth()
            nframes = wf.getnframes()
            if nch < 1 or sw not in (1, 2, 4):
                raise wave.Error(f"unsupported WAV sample width: {sw} bytes")
            if nframes < 0 or nframes > MAX_AUDIO_TO_MIDI_FRAMES or (nframes * nch * sw) > MAX_AUDIO_TO_MIDI_BYTES:
                raise ValueError("audio file exceeds maximum supported frame count")
            raw = wf.readframes(nframes)
        if sw == 1:
            arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
        elif sw == 2:
            arr = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
        elif sw == 4:
            arr = np.frombuffer(raw, dtype="<i4").astype(np.float64) / 2147483648.0
        else:
            raise wave.Error(f"unsupported WAV sample width: {sw} bytes")
        if nch > 1:
            arr = arr.reshape(-1, nch).mean(axis=1)
        return arr, sr
    except (wave.Error, EOFError):
        try:
            import soundfile as sf
            info = sf.info(str(p))
            if info.frames > MAX_AUDIO_TO_MIDI_FRAMES:
                raise ValueError("audio file exceeds maximum supported frame count")
        except ValueError:
            raise
        except Exception:
            pass
        from hypnomix.core import dsp
        try:
            y, sr = dsp.load(str(p))
        except dsp.AudioReadError as e:
            raise ValueError(str(e)) from e
        mono = y.mean(axis=1) if y.ndim == 2 else y
        if mono.size > MAX_AUDIO_TO_MIDI_FRAMES:
            raise ValueError("audio file exceeds maximum supported frame count")
        return np.ascontiguousarray(mono, dtype=np.float64), int(sr)


def audio_to_midi_post(body):
    """POST /api/daw/audio-to-midi: run slice_audio_to_midi or convert_audio_to_midi on a WAV path or sample array."""
    import math
    from hypnomix.studio import audio_to_midi as A2M

    if body is None:
        body = {}
    if not isinstance(body, dict):
        return 400, {"error": "request body must be a JSON object"}
    mode = str(body.get("mode") or "transients").strip().lower()
    action = str(body.get("action") or ("slice" if mode in A2M.SLICE_MODES else "convert")).strip().lower()
    try:
        raw_bpm = body.get("bpm")
        bpm = 120.0 if raw_bpm is None or raw_bpm == "" else float(raw_bpm)
        if isinstance(raw_bpm, bool) or not math.isfinite(bpm) or bpm <= 0:
            raise ValueError(f"bpm must be a positive finite number, got {raw_bpm!r}")
        raw_max = body.get("max_slices")
        max_slices = 16 if raw_max is None or raw_max == "" else int(raw_max)
        if isinstance(raw_max, bool) or max_slices < 1 or max_slices > 128:
            raise ValueError(f"max_slices must be between 1 and 128, got {raw_max!r}")
    except (TypeError, ValueError) as e:
        return 400, {"error": str(e)}
    resolved_path = None

    if "samples" in body and body["samples"] is not None:
        samples = body["samples"]
        if not isinstance(samples, (list, tuple)):
            return 400, {"error": "samples must be a JSON array of numbers"}
        try:
            raw_sr = body.get("sr")
            sr = 44100 if raw_sr is None or raw_sr == "" else int(raw_sr)
            if isinstance(raw_sr, bool) or sr <= 0:
                raise ValueError(f"sr must be a positive integer, got {raw_sr!r}")
        except (TypeError, ValueError) as e:
            return 400, {"error": str(e)}
    elif body.get("path"):
        if not isinstance(body["path"], str):
            return 400, {"error": "path must be a string"}
        try:
            resolved_path = _resolve_audio_to_midi_path(
                body["path"],
                session_dir=body.get("session_dir"),
                engine=ENGINE,
            )
            samples, sr = _load_wav_samples(str(resolved_path))
        except FileNotFoundError:
            return 404, {"error": "audio file not found"}
        except (ValueError, OSError) as e:
            return 400, {"error": str(e)}
    else:
        return 400, {"error": "provide either 'samples' or 'path'"}

    try:
        if action == "slice":
            res = A2M.slice_audio_to_midi(samples, sr, mode=mode, bpm=bpm, max_slices=max_slices)
            return 200, {"ok": True, "action": "slice", "engine": "builtin", **res}
        if action == "convert":
            if mode not in A2M.CONVERT_MODES:
                raise ValueError(f"mode must be one of {A2M.CONVERT_MODES}, got {mode!r}")
            use_neural = body.get("use_neural", True) is not False
            backend = str(body.get("backend") or "auto").strip().lower()
            if hasattr(A2M, "convert_audio_to_midi_result"):
                meta = A2M.convert_audio_to_midi_result(
                    samples, sr, mode=mode, bpm=bpm, audio_path=resolved_path, use_neural=use_neural, backend=backend
                )
                return 200, {"ok": True, "action": "convert", **meta}
            notes = A2M.convert_audio_to_midi(samples, sr, mode=mode, bpm=bpm)
            return 200, {"ok": True, "action": "convert", "mode": mode, "bpm": bpm, "sr": sr, "notes": notes, "engine": "builtin"}
        return 400, {"error": f"action must be 'slice' or 'convert', got {action!r}"}
    except (TypeError, ValueError) as e:
        return 400, {"error": str(e)}


def slice_pad_instrument_post(body):
    """POST /api/daw/slice-pad-instrument: slice a clip/track/looper buffer into a 16-pad sampler instrument."""
    import base64
    import math
    import tempfile
    import uuid
    import numpy as np
    from hypnomix.create import audio as CA, pad_sampler as PS

    body = body or {}
    flavor = str(body.get("flavor") or "op1-varispeed").strip().lower()
    clip_name = str(body.get("clip_name") or "").strip()
    try:
        bpm = float(body.get("bpm") if body.get("bpm") is not None else 120.0)
        count = int(body.get("count") if body.get("count") is not None else 16)
        base_note = int(body.get("base_note") if body.get("base_note") is not None else 36)
        if not math.isfinite(bpm) or bpm <= 0.0:
            raise ValueError("bpm must be a finite positive number")
    except (ValueError, TypeError) as e:
        return 400, {"error": f"invalid numeric parameter: {e}"}

    out_root = None
    out_base = None
    active_sess = ENGINE.session or (str(Path(ENGINE.new[0]) / ENGINE.new[1]) if ENGINE.new else None)
    if active_sess:
        sp = Path(active_sess).resolve()
        sess_base = sp.parent if sp.is_file() else sp
        if sess_base.is_dir():
            out_base = Path(os.path.realpath(sess_base))
            out_root = out_base / "pad_instruments"
    if out_root is None:
        out_base = Path(os.path.realpath(tempfile.gettempdir()))
        out_root = out_base / "hypnodaw_pad_instruments"
    if _dir_has_symlink_component(out_root, stop_at=out_base):
        return 400, {"error": "pad instrument output directory cannot be a symbolic link"}
    out_root.mkdir(parents=True, exist_ok=True)

    resolved_path = None
    if body.get("samples_b64"):
        try:
            sr = int(body.get("sr") or 48000)
            channels = max(1, min(2, int(body.get("channels") or 1)))
            if sr < 8000 or sr > 192000:
                raise ValueError("sr out of range (8000..192000)")
            raw = base64.b64decode(str(body["samples_b64"]), validate=True)
            pcm = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            n_frames = pcm.size // channels
            if n_frames < 64:
                return 400, {"error": "samples_b64 buffer is too short to slice into pads"}
            arr = pcm[: n_frames * channels].reshape(n_frames, channels)
        except (ValueError, TypeError) as e:
            return 400, {"error": f"invalid samples_b64 payload: {e}"}
        arr = CA.peak_guard(arr, ceiling_db=-0.5, sr=sr).astype(np.float32)
        tmp_src = out_root / f"_capture_{PS._slug(clip_name or 'live')}_{uuid.uuid4().hex[:6]}.wav"
        CA.save(tmp_src, arr, sr, bits=24, overwrite=True)
        resolved_path = tmp_src
    elif "samples" in body and body["samples"] is not None:
        try:
            sr = int(body.get("sr") or 48000)
            if sr < 8000 or sr > 192000:
                raise ValueError("sr out of range (8000..192000)")
            arr = np.asarray(body["samples"], dtype=np.float32)
        except (ValueError, TypeError) as e:
            return 400, {"error": f"invalid samples payload: {e}"}
        if arr.ndim == 1:
            arr = arr[:, None]
        if arr.ndim != 2 or arr.shape[0] < 64 or arr.shape[1] < 1 or arr.shape[1] > 2:
            return 400, {"error": "samples must be a 1D or 2D mono/stereo array with at least 64 frames"}
        arr = CA.peak_guard(arr, ceiling_db=-0.5, sr=sr).astype(np.float32)
        tmp_src = out_root / f"_capture_{PS._slug(clip_name or 'live')}_{uuid.uuid4().hex[:6]}.wav"
        CA.save(tmp_src, arr, sr, bits=24, overwrite=True)
        resolved_path = tmp_src
    elif body.get("path"):
        if not isinstance(body["path"], str):
            return 400, {"error": "path must be a string"}
        try:
            resolved_path = _resolve_audio_to_midi_path(
                body["path"],
                session_dir=str(out_root.parent) if active_sess else body.get("session_dir"),
                engine=ENGINE,
            )
        except FileNotFoundError:
            if not active_sess and not body.get("session_dir"):
                return 400, {"error": "audio file not found in open session"}
            return 404, {"error": "audio file not found"}
        except (ValueError, OSError) as e:
            return 400, {"error": str(e)}
    else:
        return 400, {"error": "provide 'path', 'samples_b64', or 'samples'"}

    try:
        manifest = PS.build_pad_instrument(
            resolved_path,
            out_root,
            flavor=flavor,
            bpm=bpm,
            count=count,
            base_note=base_note,
            clip_name=clip_name or Path(resolved_path).stem,
        )
        return 200, manifest
    except (ValueError, FileNotFoundError) as e:
        return 400, {"error": str(e)}
    except Exception as e:
        return 500, {"error": f"pad instrument build failed: {e}"}


ARRANGER_PART_ORDER = ("Intro", "Verse", "Chorus", "Bridge", "Outro")
ARRANGER_ALLOWED_BARS = (1, 2, 4, 8, 16)


_ARRANGER_PART_RULES = (
    ("Chorus", re.compile(r"\b(?:chorus|hook|drop)\b", re.I)),
    ("Verse", re.compile(r"\bverse\b", re.I)),
    ("Bridge", re.compile(r"\b(?:bridge|break(?:down)?|solo)\b", re.I)),
    ("Intro", re.compile(r"\bintro\b", re.I)),
    ("Outro", re.compile(r"\b(?:outro|end)\b", re.I)),
)


def _arranger_part_family(label):
    """Map a section label like 'Chorus 2' or 'Verse 1 B' to a canonical song-part name."""
    s = re.sub(r"[_-]+", " ", str(label or "")).strip()
    for family, pat in _ARRANGER_PART_RULES:
        if pat.search(s):
            return family
    return "Section"


def _arranger_part_sort_key(part):
    try:
        return (ARRANGER_PART_ORDER.index(part), part)
    except ValueError:
        return (len(ARRANGER_PART_ORDER), str(part))


def _arranger_scene_name(part, rank, bars):
    """Scene label matching loopset's song-part naming (never emits 'BPM' text)."""
    clean_part = re.sub(r"\bbpm\b", "", str(part or "Section"), flags=re.I).strip() or "Section"
    return f"{clean_part} {int(rank)} · {int(bars)}b"


def _arranger_build_scenes(tracks_out, rows):
    """Build Session scene rows ordered by song part then rank, capped to `rows`."""
    buckets = {}
    for tr in tracks_out:
        tid = str(tr["id"])
        for p in tr.get("picks") or []:
            part = str(p.get("part") or "Section")
            rank = int(p.get("rank") or 1)
            key = (part, rank)
            b = buckets.setdefault(key, {"part": part, "rank": rank, "bars": int(p.get("bars") or 4), "slots": {}, "score": 0.0, "count": 0})
            if tid not in b["slots"]:
                b["slots"][tid] = p["id"]
                b["score"] += float(p.get("score") or 0.0)
                b["count"] += 1
                b["bars"] = int(p.get("bars") or b["bars"])
    ordered = sorted(buckets.values(), key=lambda x: (_arranger_part_sort_key(x["part"]), x["rank"]))
    scenes = []
    part_counts = {}
    for item in ordered[:rows]:
        part = item["part"]
        part_counts[part] = part_counts.get(part, 0) + 1
        scenes.append({
            "index": len(scenes),
            "name": _arranger_scene_name(part, part_counts[part], item["bars"]),
            "part": part,
            "rank": part_counts[part],
            "bars": item["bars"],
            "slots": item["slots"],
        })
    return scenes


ARRANGER_KEEP_RUNS = 3
ARRANGER_DEFAULT_MAX_TRACKS = 6
ARRANGER_MAX_AUDIO_TRACKS = 8


def _run_loopset_json(
    *,
    set_path=None,
    stems_dir=None,
    track_names=None,
    bars=(2, 4, 8),
    per_track=6,
    rows=8,
    seed=1,
    bpb=4,
    out_dir=None,
    bpm=None,
    downbeat=None,
    variations=None,
):
    """Run `hypnomix.session.loopset` in-process and return its JSON summary dict."""
    if not set_path and not stems_dir:
        return None
    from hypnomix.session import loopset as LS
    try:
        if set_path:
            res, _ = LS.run_takes(
                set_path,
                tracks=list(track_names) if track_names else None,
                per_track=int(per_track),
                bars=tuple(int(b) for b in bars),
                variations=3 if variations is None else int(variations),
                seed=int(seed),
                out=out_dir,
                rows=int(rows),
                log=lambda *_: None,
            )
        else:
            res, _ = LS.run(
                stems_dir,
                bpm=bpm,
                downbeat=downbeat,
                bars=tuple(int(b) for b in bars),
                top=int(per_track),
                variations=4 if variations is None else int(variations),
                out=out_dir,
                seed=int(seed),
                bpb=int(bpb),
                rows=int(rows),
                log=lambda *_: None,
            )
    except SystemExit as e:
        raise RuntimeError(str(e) or "loopset exited")
    if not isinstance(res, dict):
        return None
    payload = dict(res)
    payload.setdefault("applied", None)
    return payload


def _arranger_safe_stem(name, idx):
    """Filename-safe unique stem key preserving drum keywords for loopset."""
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "")).strip("_") or f"track_{idx + 1}"
    return f"{idx + 1:02d}_{slug[:48]}"


def _arranger_prune_runs(arranger_root, keep=ARRANGER_KEEP_RUNS):
    """Keep only the newest `keep` timestamped arranger run directories."""
    root = Path(arranger_root)
    if not root.is_dir():
        return
    dirs = []
    for entry in root.iterdir():
        if entry.name.startswith(".") or not entry.is_dir():
            continue
        try:
            mt = entry.stat().st_mtime_ns
        except OSError:
            mt = 0
        dirs.append((mt, entry.name, entry))
    dirs.sort(key=lambda x: (x[0], x[1]), reverse=True)
    for _, _, old in dirs[max(0, int(keep)):]:
        shutil.rmtree(old, ignore_errors=True)


def _arranger_read_region_audio(clip, sr, warn, track_name):
    """Read an audio region with source offset, length, gain, envelope and fades into (N, ch) float32."""
    import math
    from fractions import Fraction
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    from hypnomix.project.model import fade_window

    tk = clip.take
    clip_n = int(round(float(clip.length or 0.0) * sr))
    if tk is None or tk.kind != "audio" or tk.path is None or clip.muted or clip_n <= 0:
        return None, None
    paths = [Path(tk.path)] + [Path(p) for p in (tk.extra_paths or [])]
    missing = [p for p in paths if not p.is_file()]
    if missing:
        warn.append(f"{track_name}: missing audio source {missing[0].name}")
        return None, None

    offset_s = max(0.0, float(tk.offset or 0.0))
    ch_arrays = []
    for p in paths:
        try:
            with sf.SoundFile(str(p), "r") as f:
                file_sr = int(f.samplerate)
                src_start = int(round(offset_s * file_sr))
                src_need = max(1, int(math.ceil(float(clip.length) * file_sr)) + (16 if file_sr != sr else 0))
                if src_start >= f.frames:
                    data = np.zeros((0, f.channels), dtype=np.float32)
                else:
                    f.seek(src_start)
                    data = f.read(src_need, always_2d=True, dtype="float32")
        except Exception as e:
            warn.append(f"{track_name}: could not read {p.name} ({type(e).__name__})")
            return None, None
        if file_sr != sr and len(data) > 0:
            frac = Fraction(int(sr), file_sr).limit_denominator(1000)
            data = resample_poly(data, frac.numerator, frac.denominator, axis=0).astype(np.float32, copy=False)
        if len(data) < clip_n:
            pad = np.zeros((clip_n - len(data), data.shape[1]), dtype=np.float32)
            data = np.vstack((data, pad)) if len(data) else pad
        elif len(data) > clip_n:
            data = data[:clip_n]
        ch_arrays.append(data)

    if len(ch_arrays) == 1:
        seg = ch_arrays[0][:, :2].copy()
    else:
        seg = np.column_stack((ch_arrays[0][:, 0], ch_arrays[1][:, 0])).astype(np.float32, copy=False)

    seg *= float(clip.level)
    if clip.envelope:
        t = np.arange(clip_n, dtype=np.float64) / sr
        env = np.interp(t, [pt[0] for pt in clip.envelope], [pt[1] for pt in clip.envelope]).astype(np.float32)
        seg *= env[:, None]
    fw = fade_window(clip, clip_n, sr).astype(np.float32, copy=False)
    seg *= fw[:, None]
    return seg, (fw if clip.opaque else None)


def _arranger_bounce_track(track, origin_s, n_frames, sr, warn):
    """Bounce all unmuted audio regions of `track` onto [origin_s, origin_s + n_frames/sr)."""
    import numpy as np

    buf = None
    bounced = 0
    for c in sorted(track.clips, key=lambda c: (c.layer, c.start)):
        seg, cover = _arranger_read_region_audio(c, sr, warn, track.name)
        if seg is None:
            continue
        i = int(round((float(c.start) - origin_s) * sr))
        if i < 0:
            cut = -i
            if cut >= len(seg):
                continue
            seg = seg[cut:]
            cover = cover[cut:] if cover is not None else None
            i = 0
        if i >= n_frames:
            continue
        L = min(len(seg), n_frames - i)
        if L <= 0:
            continue
        if buf is None:
            buf = np.zeros((n_frames, seg.shape[1]), dtype=np.float32)
        elif buf.shape[1] == 1 and seg.shape[1] == 2:
            buf = np.repeat(buf, 2, axis=1)
        elif buf.shape[1] == 2 and seg.shape[1] == 1:
            seg = np.repeat(seg, 2, axis=1)
        if cover is not None:
            buf[i:i + L] *= (1.0 - cover[:L, None])
        buf[i:i + L] += seg[:L]
        bounced += 1
    return buf, bounced


def _stems_loopset_to_arranger(raw, stem_tracks, *, origin_bar, bpb, bars, per_track, warnings):
    """Convert `loopset` stems-mode JSON (`picks` + `files`) into the Arranger per-track contract."""
    res_tempo = float(raw.get("tempo") or raw.get("bpm") or 120.0)
    res_bpb = int(raw.get("bpb") or bpb)
    raw_picks = list(raw.get("picks") or [])[:per_track]
    tracks_out = []
    for meta in stem_tracks:
        stem_key = meta["stem"]
        tid = meta["id"]
        tname = meta["name"]
        clips = meta.get("clips") or []
        picks_out = []
        for pi, c in enumerate(raw_picks):
            rank = int(c.get("rank") or (pi + 1))
            part = str(c.get("part") or _arranger_part_family(c.get("section") or c.get("name") or "Verse"))
            abs_bar = int(c.get("bar") or 1) + int(origin_bar)
            pbars = int(c.get("bars") or bars[0])
            start_beat = float((abs_bar - 1) * res_bpb)
            len_beats = float(pbars * res_bpb)
            files_map = c.get("files") or {}
            fpath = files_map.get(stem_key)
            abs_file = None
            if fpath:
                fp = Path(str(fpath)).expanduser().resolve()
                if fp.is_file():
                    abs_file = str(fp)
            hit_clip = next(
                (cl for cl in clips
                 if float(cl.get("start") or 0) < start_beat + len_beats
                 and float(cl.get("start") or 0) + float(cl.get("len") or 0) > start_beat),
                clips[0] if clips else None,
            )
            picks_out.append({
                "id": f"{tid}:{rank}",
                "trackId": tid,
                "track": tname,
                "rank": rank,
                "part": part,
                "bar": abs_bar,
                "abs_bar": abs_bar,
                "startBeat": start_beat,
                "bars": pbars,
                "lenBeats": len_beats,
                "take": 1,
                "score": c.get("score"),
                "seam": c.get("seam"),
                "tune_score": c.get("tune_score"),
                "timing_score": c.get("timing_score"),
                "clipId": hit_clip.get("id") if isinstance(hit_clip, dict) else None,
                "name": _arranger_scene_name(part, rank, pbars),
                "file": abs_file,
                "flags": list(c.get("flags") or []),
            })
        tracks_out.append({
            "id": tid,
            "name": tname,
            "kind": "audio",
            "takes": int(meta.get("takes") or 1),
            "picks": picks_out,
        })
    return {
        "tempo": res_tempo,
        "bpb": res_bpb,
        "tracks": tracks_out,
        "warnings": list(warnings),
    }


def _track_audio_duration(track):
    """Total unmuted positive-length audio clip duration (seconds) on a Studio track."""
    total = 0.0
    for c in track.clips:
        tk = c.take
        if not c.muted and tk is not None and tk.kind == "audio" and tk.path is not None and float(c.length or 0.0) > 0.0:
            total += float(c.length or 0.0)
    return total


def _arranger_track_rank_key(pair):
    """Prioritize drum/rhythm anchors, bass, vocals/leads, then keys/guitars, longest duration first."""
    orig_idx, item = pair
    low = item["name"].lower()
    if any(w in low for w in ("drum", "kick", "snare", "perc", "beat", "kit")):
        bucket = 0
    elif any(w in low for w in ("bass", "808", "sub")):
        bucket = 1
    elif any(w in low for w in ("vocal", "vox", "lead", "hook", "melody")):
        bucket = 2
    elif any(w in low for w in ("key", "synth", "piano", "guitar", "pad", "chord", "string")):
        bucket = 3
    else:
        bucket = 4
    return (bucket, -_track_audio_duration(item["track"]), orig_idx)


def _arranger_scratch_root(snap):
    """Writable fallback scratch root under cache_root (or temp) for read-only Studio sessions."""
    from hypnomix.core import atomic
    key = hashlib.sha1(_norm_session_key(snap).encode("utf-8", "replace")).hexdigest()[:12]
    try:
        root = atomic.cache_root() / "arranger" / key
        root.mkdir(parents=True, exist_ok=True)
        _probe_dir_writable(root)
        return root
    except OSError:
        base = Path(tempfile.gettempdir()) / "hypnomix-arranger" / key
        base.mkdir(parents=True, exist_ok=True)
        _probe_dir_writable(base)
        return base


def _arranger_prepare_run_dir(arranger_root):
    base_ts = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
    run_dir = arranger_root / base_ts
    suffix = 1
    while run_dir.exists():
        run_dir = arranger_root / f"{base_ts}-{suffix}"
        suffix += 1
    stems_dir = run_dir / "stems"
    loops_dir = run_dir / "loops"
    stems_dir.mkdir(parents=True, exist_ok=True)
    _probe_dir_writable(stems_dir)
    return run_dir, stems_dir, loops_dir


def _scan_studio_session(tracks_in, *, bars, per_track, rows, tempo, bpb, seed, tempo_given, bpb_given, session_path=None):
    """Read `session_path` (or ENGINE.session) read-only, bounce selected audio tracks under HypnoMix/arranger/<ts>/stems
    (or a writable cache_root scratch folder if the session folder is read-only),
    run loopset --out .../loops --json, remove intermediate stems/, and map rendered loop files back to session bars.
    Returns (raw_dict_or_None, warnings_list). Never writes the session and never raises."""
    import math
    import soundfile as sf
    from hypnomix.project import ardour as AR

    warnings = []
    if session_path is not None:
        snap = Path(session_path)
    else:
        ref = session_ref()
        if not ref:
            warnings.append("no Studio session open; showing preview windows")
            return None, warnings
        try:
            snap = snapshot(ref)
        except ValueError as e:
            warnings.append(f"could not locate Studio session ({e}); showing preview windows")
            return None, warnings
    try:
        proj = AR.read(snap)
    except (Exception, SystemExit) as e:
        warnings.append(f"could not read Studio session ({e}); showing preview windows")
        return None, warnings

    if proj.follows_a_map:
        warnings.append("This song has a tempo map. The Arranger cuts its loops at one steady tempo, so it can't cut them on "
                        "the bars of this song yet; showing preview windows")
        return None, warnings

    same_as_engine = session_path is None
    if not same_as_engine and ENGINE.session:
        try:
            same_as_engine = Path(str(ENGINE.session)).expanduser().resolve() == snap.resolve()
        except OSError:
            same_as_engine = str(ENGINE.session) == str(snap)
    if same_as_engine and (ENGINE.dirty or ENGINE.edirty):
        warnings.append("Scanned the last saved version; save to include recent edits.")

    eff_tempo = tempo if tempo_given else (float(proj.tempo) if 20.0 <= float(proj.tempo or 0) <= 400.0 else tempo)
    proj_bpb = int(round(float(proj.beats_per_bar or 0))) if proj.beats_per_bar else 0
    eff_bpb = bpb if bpb_given else (proj_bpb if 1 <= proj_bpb <= 16 else bpb)
    sr = int(proj.sample_rate or 48000)
    bar_s = (60.0 / eff_tempo) * eff_bpb

    candidates = [t for t in proj.tracks if t.kind in ("audio", "midi")]
    by_id = {str(t.route_id): t for t in candidates if t.route_id}
    by_name = {}
    by_low = {}
    for t in candidates:
        by_name.setdefault(t.name, []).append(t)
        by_low.setdefault(t.name.lower(), []).append(t)

    selected_audio = []
    midi_skipped = []
    used = set()

    if tracks_in:
        for idx, raw_t in enumerate(tracks_in):
            if isinstance(raw_t, dict):
                req_id = str(raw_t.get("id") or "").strip()
                req_name = str(raw_t.get("name") or "").strip()
                req_kind = str(raw_t.get("kind") or "").strip().lower()
                req_clips = [c for c in (raw_t.get("clips") or []) if isinstance(c, dict)]
            else:
                req_id = str(raw_t).strip()
                req_name = req_id
                req_kind = ""
                req_clips = []
            pt = None
            if req_id and req_id in by_id and id(by_id[req_id]) not in used:
                pt = by_id[req_id]
            if pt is None and req_name:
                pt = next((t for t in by_name.get(req_name, ()) if id(t) not in used), None)
            if pt is None and req_name:
                pt = next((t for t in by_low.get(req_name.lower(), ()) if id(t) not in used), None)
            if pt is None and req_id:
                pt = next((t for t in by_low.get(req_id.lower(), ()) if id(t) not in used), None)
            if pt is None:
                if req_kind == "midi":
                    midi_skipped.append(req_name or req_id or f"Track {idx + 1}")
                else:
                    warnings.append(f"{req_name or req_id or f'Track {idx + 1}'}: not found in saved session")
                continue
            used.add(id(pt))
            if pt.kind == "midi":
                midi_skipped.append(pt.name)
                continue
            selected_audio.append({
                "id": req_id or str(pt.route_id or f"t{pt.index + 1}"),
                "name": req_name or pt.name,
                "track": pt,
                "clips": req_clips,
                "takes": max(1, len(pt.take_lanes) or len(pt.clips) or 1),
            })
    else:
        for pt in candidates:
            if pt.kind == "midi":
                midi_skipped.append(pt.name)
                continue
            selected_audio.append({
                "id": str(pt.route_id or f"t{pt.index + 1}"),
                "name": pt.name,
                "track": pt,
                "clips": [],
                "takes": max(1, len(pt.take_lanes) or len(pt.clips) or 1),
            })

    if midi_skipped:
        warnings.append(f"MIDI tracks aren't scanned yet (skipped: {', '.join(midi_skipped)})")

    if not selected_audio:
        warnings.append("no audio tracks available to scan; showing preview windows")
        return None, warnings

    active_audio = [item for item in selected_audio if _track_audio_duration(item["track"]) > 0.0]
    if not active_audio:
        warnings.append("selected tracks have no audio regions in the saved session; showing preview windows")
        return None, warnings

    cap = ARRANGER_MAX_AUDIO_TRACKS if tracks_in else ARRANGER_DEFAULT_MAX_TRACKS
    if len(active_audio) > cap:
        total_audio_tracks = len(active_audio)
        ranked = sorted(enumerate(active_audio), key=_arranger_track_rank_key)[:cap]
        keep_indices = {orig_idx for orig_idx, _ in ranked}
        active_audio = [item for orig_idx, item in enumerate(active_audio) if orig_idx in keep_indices]
        warnings.append(
            f"Scanned top {len(active_audio)} of {total_audio_tracks} audio tracks ({', '.join(x['name'] for x in active_audio)}); select specific tracks in Arranger to scan others."
        )
    selected_audio = active_audio

    # Compute shared session-bar-aligned span across all unmuted audio regions on selected tracks
    min_start = None
    max_end = None
    for item in selected_audio:
        for c in item["track"].clips:
            tk = c.take
            if c.muted or tk is None or tk.kind != "audio" or tk.path is None or float(c.length or 0.0) <= 0.0:
                continue
            s0 = max(0.0, float(c.start or 0.0))
            s1 = float(c.start or 0.0) + float(c.length or 0.0)
            if s1 <= s0:
                continue
            min_start = s0 if min_start is None else min(min_start, s0)
            max_end = s1 if max_end is None else max(max_end, s1)

    if min_start is None or max_end is None or max_end <= min_start:
        warnings.append("selected tracks have no audio regions in the saved session; showing preview windows")
        return None, warnings

    origin_bar = max(0, int(math.floor(min_start / bar_s + 1e-6)))
    origin_s = origin_bar * bar_s
    span_s = max_end - origin_s
    n_frames = max(1, int(math.ceil(span_s * sr)) + 2)

    arranger_root = snap.parent / "HypnoMix" / "arranger"
    try:
        run_dir, stems_dir, loops_dir = _arranger_prepare_run_dir(arranger_root)
    except OSError as e:
        if _is_permission_disk_error(e):
            try:
                arranger_root = _arranger_scratch_root(snap)
                run_dir, stems_dir, loops_dir = _arranger_prepare_run_dir(arranger_root)
            except OSError as e2:
                warnings.append(f"could not create arranger folder ({e2}); showing preview windows")
                return None, warnings
        else:
            warnings.append(f"could not create arranger folder ({e}); showing preview windows")
            return None, warnings

    def _bounce_and_write(idx, item):
        local_warn = []
        buf, count = _arranger_bounce_track(item["track"], origin_s, n_frames, sr, local_warn)
        if buf is None or count == 0:
            return None, local_warn
        stem_key = _arranger_safe_stem(item["name"], idx)
        wav_path = stems_dir / f"{stem_key}.wav"
        try:
            sf.write(str(wav_path), buf, sr, subtype="FLOAT")
        except Exception as e:
            local_warn.append(f"{item['name']}: could not bounce stem ({e})")
            return None, local_warn
        return {
            "stem": stem_key,
            "id": item["id"],
            "name": item["name"],
            "clips": item["clips"],
            "takes": item["takes"],
        }, local_warn

    stem_tracks = []
    if len(selected_audio) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(selected_audio))) as ex:
            results = list(ex.map(lambda pair: _bounce_and_write(pair[0], pair[1]), enumerate(selected_audio)))
    else:
        results = [_bounce_and_write(idx, item) for idx, item in enumerate(selected_audio)]
    for meta, local_warn in results:
        warnings.extend(local_warn)
        if meta is not None:
            stem_tracks.append(meta)

    if not stem_tracks:
        shutil.rmtree(run_dir, ignore_errors=True)
        _arranger_prune_runs(arranger_root, keep=ARRANGER_KEEP_RUNS)
        warnings.append("no readable audio takes found in Studio session; showing preview windows")
        return None, warnings

    try:
        ls_raw = _run_loopset_json(
            stems_dir=stems_dir,
            out_dir=loops_dir,
            bars=bars,
            per_track=per_track,
            rows=rows,
            seed=seed,
            bpb=eff_bpb,
            bpm=eff_tempo,
            downbeat=0.0,
            variations=0,
        )
    except Exception as e:
        shutil.rmtree(run_dir, ignore_errors=True)
        _arranger_prune_runs(arranger_root, keep=ARRANGER_KEEP_RUNS)
        warnings.append(f"loopset take scan failed ({e}); showing preview windows")
        return None, warnings

    if not isinstance(ls_raw, dict) or not (ls_raw.get("picks") or []):
        shutil.rmtree(run_dir, ignore_errors=True)
        _arranger_prune_runs(arranger_root, keep=ARRANGER_KEEP_RUNS)
        warnings.append("loopset returned no loop picks for these takes; showing preview windows")
        return None, warnings

    converted = _stems_loopset_to_arranger(
        ls_raw,
        stem_tracks,
        origin_bar=origin_bar,
        bpb=eff_bpb,
        bars=bars,
        per_track=per_track,
        warnings=warnings,
    )
    shutil.rmtree(stems_dir, ignore_errors=True)
    _arranger_prune_runs(arranger_root, keep=ARRANGER_KEEP_RUNS)
    return converted, warnings


def _normalize_arranger_result(raw, *, tempo, bpb, bars, per_track, rows, source):
    """Normalize loopset `--json` or Studio stub payload into the Arranger UI contract."""
    res_tempo = float(raw.get("tempo") or raw.get("bpm") or tempo)
    res_bpb = int(raw.get("bpb") or bpb)
    raw_tracks = raw.get("tracks") or []
    tracks_out = []
    parts_seen = set()
    for ti, tr in enumerate(raw_tracks):
        tid = str(tr.get("id") or f"t{ti + 1}")
        tname = str(tr.get("name") or f"Track {ti + 1}")
        tkind = str(tr.get("kind") or "audio")
        picks_out = []
        raw_picks = tr.get("picks") or [l for l in (tr.get("loops") or []) if l.get("kind", "pick") == "pick"]
        for pi, p in enumerate(raw_picks[:per_track]):
            rank = int(p.get("rank") or (pi + 1))
            part = str(p.get("part") or _arranger_part_family(p.get("section") or p.get("name") or "Verse"))
            parts_seen.add(part)
            bar = int(p.get("abs_bar") or p.get("bar") or (1 + pi * 8))
            pbars = int(p.get("bars") or bars[0])
            start_beat = float(p["startBeat"]) if p.get("startBeat") is not None else float((bar - 1) * res_bpb)
            len_beats = float(p["lenBeats"]) if p.get("lenBeats") is not None else float(pbars * res_bpb)
            pid = str(p.get("id") or f"{tid}:{rank}")
            score = round(float(p.get("score") if p.get("score") is not None else 0.85), 3)
            seam = round(float(p.get("seam") if p.get("seam") is not None else score), 3)
            tune = round(float(p.get("tune_score") if p.get("tune_score") is not None else score), 3)
            timing = round(float(p.get("timing_score") if p.get("timing_score") is not None else score), 3)
            picks_out.append({
                "id": pid,
                "trackId": tid,
                "track": tname,
                "rank": rank,
                "part": part,
                "bar": bar,
                "abs_bar": bar,
                "startBeat": start_beat,
                "bars": pbars,
                "lenBeats": len_beats,
                "take": int(p.get("take") or 1),
                "score": score,
                "seam": seam,
                "tune_score": tune,
                "timing_score": timing,
                "clipId": p.get("clipId"),
                "name": str(p.get("name") or f"{part} {rank} · {pbars}b"),
                "file": p.get("file"),
                "flags": list(p.get("flags") or []),
            })
        tracks_out.append({
            "id": tid,
            "name": tname,
            "kind": tkind,
            "takes": int(tr.get("takes") or max(1, len(picks_out))),
            "picks": picks_out,
        })
    scenes = raw.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        scenes = _arranger_build_scenes(tracks_out, rows)
    else:
        scenes = scenes[:rows]
    parts = sorted(parts_seen, key=_arranger_part_sort_key)
    return {
        "ok": True,
        "source": source,
        "tempo": res_tempo,
        "bpb": res_bpb,
        "bars": list(bars),
        "per_track": per_track,
        "rows": rows,
        "parts": parts,
        "tracks": tracks_out,
        "scenes": scenes,
        "warnings": list(raw.get("warnings") or []),
    }


def _arranger_stub(tracks_in, sections_in, *, bars, per_track, rows, tempo, bpb, seed):
    """Deterministic stub matching loopset's documented `--json` song-part schema for Studio sessions and Demo mode.
    Keep in step with `mockScan` in `hypnomix/app/daw/js/arranger.js` until the real take scan replaces both.
    """
    default_sections = [
        {"name": "Intro", "start": 0, "len": 8 * bpb},
        {"name": "Verse 1", "start": 8 * bpb, "len": 16 * bpb},
        {"name": "Chorus 1", "start": 24 * bpb, "len": 16 * bpb},
        {"name": "Verse 2", "start": 40 * bpb, "len": 16 * bpb},
        {"name": "Chorus 2", "start": 56 * bpb, "len": 16 * bpb},
        {"name": "Bridge", "start": 72 * bpb, "len": 8 * bpb},
        {"name": "Chorus 3", "start": 80 * bpb, "len": 16 * bpb},
        {"name": "Outro", "start": 96 * bpb, "len": 8 * bpb},
    ]
    sections = [s for s in (sections_in or []) if isinstance(s, dict) and s.get("len", 0) > 0] or default_sections
    if not tracks_in:
        tracks_in = [
            {"id": "t4", "name": "Drums", "kind": "audio", "takes": 2, "clips": [{"id": "c_d1", "name": "Drums Take", "start": 0, "len": 96 * bpb}]},
            {"id": "t5", "name": "Bass", "kind": "audio", "takes": 2, "clips": [{"id": "c_b1", "name": "Bass Take", "start": 0, "len": 96 * bpb}]},
            {"id": "t6", "name": "Keys", "kind": "midi", "takes": 1, "clips": [{"id": "c_k1", "name": "Keys Take", "start": 0, "len": 96 * bpb}]},
            {"id": "t7", "name": "Guitar", "kind": "audio", "takes": 1, "clips": [{"id": "c_g1", "name": "Guitar Take", "start": 8 * bpb, "len": 88 * bpb}]},
        ]
    # Order candidate sections so Chorus and Verse rank first, then Bridge, Intro, Outro
    part_priority = {"Chorus": 0, "Verse": 1, "Bridge": 2, "Intro": 3, "Outro": 4, "Section": 5}
    ranked_secs = sorted(
        sections,
        key=lambda s: (part_priority.get(_arranger_part_family(s.get("name")), 5), float(s.get("start") or 0)),
    )
    tracks_out = []
    for ti, raw_t in enumerate(tracks_in):
        if isinstance(raw_t, str):
            tr = {"id": f"t{ti + 1}", "name": raw_t, "kind": "audio", "clips": [], "takes": 1}
        else:
            tr = raw_t
        tid = str(tr.get("id") or f"t{ti + 1}")
        tname = str(tr.get("name") or f"Track {ti + 1}")
        tkind = str(tr.get("kind") or "audio")
        clips = [c for c in (tr.get("clips") or []) if isinstance(c, dict)]
        take_count = int(tr.get("takes") or max(1, len(clips)))
        picks = []
        for rank_idx in range(per_track):
            sec = ranked_secs[rank_idx % len(ranked_secs)]
            part = _arranger_part_family(sec.get("name"))
            sec_start = float(sec.get("start") or 0)
            sec_len = max(float(bpb), float(sec.get("len") or 8 * bpb))
            # Pick a requested bar length that fits the section
            fitting = [b for b in bars if b * bpb <= sec_len]
            pbars = fitting[min(len(fitting) - 1, (rank_idx + ti + seed) % len(fitting))] if fitting else bars[0]
            len_beats = float(pbars * bpb)
            max_offset_bars = max(0, int((sec_len - len_beats) // bpb))
            offset_bars = ((rank_idx // len(ranked_secs)) * pbars) % (max_offset_bars + 1) if max_offset_bars else 0
            start_beat = sec_start + offset_bars * bpb
            abs_bar = int(round(start_beat / bpb)) + 1
            hit_clip = next((c for c in clips if float(c.get("start") or 0) < start_beat + len_beats
                             and float(c.get("start") or 0) + float(c.get("len") or 0) > start_beat),
                            clips[0] if clips else None)
            # Deterministic quality metrics bounded in [0.65, 0.98]
            hval = ((ti + 1) * 37 + (rank_idx + 1) * 17 + seed * 13) % 100
            base_score = max(0.65, min(0.98, 0.96 - rank_idx * 0.035 - (hval % 7) * 0.004))
            seam = max(0.65, min(0.99, base_score + 0.015))
            tune = max(0.65, min(0.99, base_score - 0.008))
            timing = max(0.65, min(0.99, base_score + 0.005))
            picks.append({
                "id": f"{tid}:{rank_idx + 1}",
                "trackId": tid,
                "track": tname,
                "rank": rank_idx + 1,
                "part": part,
                "bar": abs_bar,
                "abs_bar": abs_bar,
                "startBeat": start_beat,
                "bars": pbars,
                "lenBeats": len_beats,
                "take": 1 + ((rank_idx + ti) % max(1, take_count)),
                "score": round(base_score, 3),
                "seam": round(seam, 3),
                "tune_score": round(tune, 3),
                "timing_score": round(timing, 3),
                "clipId": hit_clip.get("id") if hit_clip else None,
                "name": f"{part} {rank_idx + 1} · {pbars}b",
                "file": None,
                "flags": [],
            })
        tracks_out.append({
            "id": tid,
            "name": tname,
            "kind": tkind,
            "takes": take_count,
            "picks": picks,
        })
    return {
        "tempo": tempo,
        "bpb": bpb,
        "tracks": tracks_out,
        "warnings": [],
    }


def arranger_post(body):
    """POST /api/daw/arranger: scan long takes for bar-aligned loops grouped by song part via loopset --json (or Studio stub)."""
    if not isinstance(body, dict):
        return 400, {"error": "request body must be a JSON object"}
    raw_bars = body.get("bars")
    if raw_bars is None:
        bars = [2, 4, 8]
    else:
        if isinstance(raw_bars, str):
            raw_bars = [x.strip() for x in raw_bars.split(",") if x.strip()]
        if not isinstance(raw_bars, list) or not raw_bars:
            return 400, {"error": "bars must be a non-empty list of bar lengths (e.g. [2, 4, 8])"}
        bars = []
        for item in raw_bars:
            if isinstance(item, bool):
                return 400, {"error": "bars values must be integers"}
            try:
                v = int(item)
            except (TypeError, ValueError):
                return 400, {"error": f"invalid bar length: {item!r}"}
            if v not in ARRANGER_ALLOWED_BARS:
                return 400, {"error": f"bar length must be one of {list(ARRANGER_ALLOWED_BARS)}, got {v}"}
            bars.append(v)
        bars = sorted(set(bars))

    raw_per_track = body.get("per_track", body.get("perTrack", 6))
    if isinstance(raw_per_track, bool):
        return 400, {"error": "per_track must be an integer between 1 and 24"}
    try:
        per_track = int(raw_per_track)
    except (TypeError, ValueError):
        return 400, {"error": "per_track must be an integer between 1 and 24"}
    if not (1 <= per_track <= 24):
        return 400, {"error": "per_track must be between 1 and 24"}

    raw_rows = body.get("rows", 8)
    if isinstance(raw_rows, bool):
        return 400, {"error": "rows must be an integer between 1 and 32"}
    try:
        rows = int(raw_rows)
    except (TypeError, ValueError):
        return 400, {"error": "rows must be an integer between 1 and 32"}
    if not (1 <= rows <= 32):
        return 400, {"error": "rows must be between 1 and 32"}

    tempo_given = ("tempo" in body and body["tempo"] is not None) or ("bpm" in body and body["bpm"] is not None)
    bpb_given = "bpb" in body and body["bpb"] is not None
    try:
        seed = int(body.get("seed", 1))
        tempo = float(body.get("tempo", body.get("bpm", 120.0)))
        bpb = int(body.get("bpb", 4))
    except (TypeError, ValueError):
        return 400, {"error": "seed, tempo and bpb must be numbers"}
    if not (20.0 <= tempo <= 400.0):
        return 400, {"error": "tempo must be between 20 and 400 BPM"}
    if not (1 <= bpb <= 16):
        return 400, {"error": "bpb must be between 1 and 16"}

    tracks_in = body.get("tracks")
    if tracks_in is not None and not isinstance(tracks_in, list):
        return 400, {"error": "tracks must be a list"}
    sections_in = body.get("sections")
    if sections_in is not None and not isinstance(sections_in, list):
        return 400, {"error": "sections must be a list"}

    session_arg = body.get("session")
    if session_arg is not None and not isinstance(session_arg, str):
        return 400, {"error": "session must be a string path"}
    session_text = session_arg.strip() if isinstance(session_arg, str) else ""

    set_path = body.get("set_path") or body.get("set")
    stems_dir = body.get("stems_dir")
    demo = bool(body.get("demo"))
    track_names = [t["name"] if isinstance(t, dict) else str(t) for t in (tracks_in or []) if (t.get("name") if isinstance(t, dict) else str(t).strip())]

    raw = None
    source = "studio-stub"
    warnings = []
    if not demo and (set_path or stems_dir):
        if set_path and not Path(str(set_path)).is_file():
            return 404, {"error": f"set not found: {set_path}"}
        if set_path and Path(str(set_path)).suffix.lower() != ".als":
            return 400, {"error": f"set_path must be an Ableton Live .als file (got {Path(str(set_path)).name!r}); pass Studio sessions with 'session'"}
        if stems_dir and not Path(str(stems_dir)).is_dir():
            return 404, {"error": f"stems folder not found: {stems_dir}"}
        try:
            raw = _run_loopset_json(
                set_path=set_path,
                stems_dir=stems_dir,
                track_names=track_names or None,
                bars=bars,
                per_track=per_track,
                rows=rows,
                seed=seed,
                bpb=bpb,
            )
            if raw is not None:
                if stems_dir and not raw.get("tracks") and raw.get("picks"):
                    stem_metas = [
                        {"stem": s, "id": f"t{i + 1}", "name": str(s), "clips": [], "takes": 1}
                        for i, s in enumerate(raw.get("stems") or [])
                    ]
                    raw = _stems_loopset_to_arranger(
                        raw,
                        stem_metas,
                        origin_bar=0,
                        bpb=bpb,
                        bars=bars,
                        per_track=per_track,
                        warnings=raw.get("warnings") or [],
                    )
                source = "loopset"
            else:
                warnings.append("loopset --json mode not available yet; using Studio Arranger stub schema")
        except Exception as e:
            return 500, {"error": f"arranger scan failed: {e}"}
    elif not demo:
        explicit_snap = None
        if session_text:
            try:
                explicit_snap = snapshot(session_text)
            except ValueError:
                return 404, {"error": f"session not found: {session_text}"}
            if not explicit_snap.is_file():
                return 404, {"error": f"session not found: {session_text}"}
        try:
            raw, sess_warnings = _scan_studio_session(
                tracks_in,
                bars=bars,
                per_track=per_track,
                rows=rows,
                tempo=tempo,
                bpb=bpb,
                seed=seed,
                tempo_given=tempo_given,
                bpb_given=bpb_given,
                session_path=explicit_snap,
            )
            warnings.extend(sess_warnings)
            if raw is not None:
                source = "loopset"
        except Exception as e:
            warnings.append(f"Studio take scan failed ({e}); showing preview windows")
            raw = None

    if raw is None:
        raw = _arranger_stub(
            tracks_in or [],
            sections_in or [],
            bars=bars,
            per_track=per_track,
            rows=rows,
            tempo=tempo,
            bpb=bpb,
            seed=seed,
        )
        raw["warnings"] = list(raw.get("warnings") or []) + warnings

    return 200, _normalize_arranger_result(
        raw,
        tempo=tempo,
        bpb=bpb,
        bars=bars,
        per_track=per_track,
        rows=rows,
        source=source,
    )


AUDIO_SWAP_TOOL = "audio_set_device"


def audio_live_swap(audio_cfg):
    """Switch the running engine's audio devices, sample rate and buffer without a restart (engines that list
    audio_set_device {output_device, input_device, sample_rate, buffer_size}). Only for an engine this app started
    (never an attached window). The output is resolved as at start: "Default" is the Mac's default output, and a
    Bluetooth one goes through the CoreAudio bridge; "Default"/"None" input is "None" where the backend lists it.
    Returns (swapped, error, missing): missing True when the engine has no such tool, or cannot make this change live
    (the caller restarts instead, or says so)."""
    if not (ENGINE.mode == "engine" and ENGINE.state == "running" and ENGINE.connected()):
        return False, "", True
    cfg = audio_cfg if isinstance(audio_cfg, dict) else {}
    want_backend = str(cfg.get("backend") or "").strip().lower()
    active_backend = str(getattr(ENGINE, "backend", "") or "").strip().lower()
    is_dummy_running = bool(getattr(ENGINE, "dummy", False)) or active_backend == daw_audio.DUMMY_BACKEND.lower()
    want_dummy = want_backend == daw_audio.DUMMY_BACKEND.lower()
    if is_dummy_running and not want_dummy:
        # The engine fell back to the silent Dummy backend (which only lists fake test generators like
        # "Silence" and "Sine Wave"), so live-swapping to a real device like "Built-in Output" cannot
        # succeed — the engine must restart onto CoreAudio / the chosen real backend.
        return False, "the engine is running on the silent Dummy backend and must restart to use real audio hardware", True
    try:
        names = {t.get("name") for t in (ENGINE.tools() or []) if isinstance(t, dict)}
    except Exception:
        names = set()
    if AUDIO_SWAP_TOOL not in names:
        return False, "", True
    args = {}
    out_dev = str(cfg.get("output_device") or "").strip()
    if out_dev.lower() in ("", "default"):
        out_dev = str(default_output() or "").strip()
    if out_dev:
        if sys.platform == "darwin":
            try:
                out_dev = daw_audio.ensure_coreaudio_output_bridge(out_dev) or out_dev
            except Exception:
                pass
        args["output_device"] = out_dev
    in_dev = str(cfg.get("input_device") or "").strip()
    if in_dev.lower() not in ("", "default", "none"):
        args["input_device"] = in_dev
    else:
        # "no input": the engine's schema says 'None', but a backend that does not list it refuses it (the dummy
        # backend does), so ask first: listed -> 'None'; not listed and no input open -> leave the input alone;
        # not listed while an input is open -> it cannot be closed live, so the caller restarts instead
        cur = None
        try:
            got = ENGINE.call("tools/call", {"name": "audio_get_device", "arguments": {}}, timeout=8) or {}
            cur = json.loads(_tool_text(got) or "null") if not got.get("isError") else None
        except Exception:
            cur = None
        ins = cur.get("inputDevices") if isinstance(cur, dict) else None
        if not isinstance(ins, list) or "None" in ins:
            args["input_device"] = "None"
        elif str(cur.get("inputDevice") or "").strip():
            return False, "the open input cannot be closed while the engine runs", True
    try:
        if cfg.get("sample_rate"):
            args["sample_rate"] = int(cfg["sample_rate"])
        if cfg.get("buffer_size"):
            args["buffer_size"] = int(cfg["buffer_size"])
    except (TypeError, ValueError):
        pass
    try:
        res = ENGINE.call("tools/call", {"name": AUDIO_SWAP_TOOL, "arguments": args}, timeout=25) or {}
    except Exception as e:
        return False, str(e) or "the engine did not answer the device switch", False
    if res.get("isError"):
        txt = _tool_text(res)
        if _NO_TOOL.search(txt or ""):
            return False, "", True
        if sys.platform == "darwin" and out_dev:
            raw_target = daw_audio._strip_bridge_prefix(out_dev) if hasattr(daw_audio, "_strip_bridge_prefix") else out_dev
            retry_args = None
            if _SAMPLE_RATE_ERR_RE.search(txt or ""):
                native_sr = daw_audio.device_native_sample_rate(raw_target) or 44100
                retry_args = dict(args)
                retry_args["sample_rate"] = int(native_sr)
                retry_args["buffer_size"] = max(int(retry_args.get("buffer_size") or 256), 512)
            elif out_dev.startswith("HypnoMix Out ("):
                # Newly created CoreAudio Bluetooth aggregate bridges can take ~250 ms to propagate
                # to the running engine's HAL device list; wait briefly and retry once.
                time.sleep(0.35)
                native_sr = daw_audio.device_native_sample_rate(raw_target) or 44100
                retry_args = dict(args)
                if not retry_args.get("sample_rate") or int(retry_args["sample_rate"]) != int(native_sr):
                    retry_args["sample_rate"] = int(native_sr)
                retry_args["buffer_size"] = max(int(retry_args.get("buffer_size") or 256), 512)
            if retry_args is not None:
                try:
                    res2 = ENGINE.call("tools/call", {"name": AUDIO_SWAP_TOOL, "arguments": retry_args}, timeout=25) or {}
                    if not res2.get("isError"):
                        res = res2
                        txt = ""
                    else:
                        txt = _tool_text(res2) or txt
                except Exception:
                    pass
        if res.get("isError"):
            return False, txt or "the engine refused the audio device", False
    with ENGINE.lock:
        ENGINE._device_fallback_tried = False          # the chosen device is the one in use now: no fallback override
        ENGINE._override_output_device = None
        ENGINE._override_input_device = None
        ENGINE._override_sample_rate = None
        ENGINE._sample_rate_fallback_tried = False
        if out_dev:
            ENGINE._active_output_device = daw_audio._strip_bridge_prefix(out_dev) if hasattr(daw_audio, "_strip_bridge_prefix") else out_dev
        if ENGINE.notice and ("automatically switched" in ENGINE.notice or "not connected" in ENGINE.notice):
            ENGINE.notice = ""
    return True, "", False


def handle_post(path, body, headers=None, *, host_context=False, client_addr=""):
    """The POST routes (the server has checked the page's token); each field is checked before the engine is touched.
    Only Collab's session routes may arrive without it: `host_context` is False then, and the passcode decides."""
    r = _human_first_post(path, body, headers, host_context, client_addr)
    if r is not None:
        return r
    if path in ("/api/daw/style-dna/scan", "/api/daw/style-dna/save-profile"):   # Producer Style-DNA (daw_style_dna.py)
        from hypnomix.app import daw_style_dna as DSD
        payload = body if isinstance(body, dict) else {}
        return DSD.handle_scan(payload) if path.endswith("/scan") else DSD.handle_save_profile(payload)
    r = _v240_post(path, body if isinstance(body, dict) else {})   # synth patches, countermelody, Scala .scl
    if r is not None:
        return r
    if path == "/api/daw/generate/abc-midi":            # Score-First ABC-notation -> MIDI sketch (daw_generate.py)
        from hypnomix.app import daw_generate as DG
        payload = body if isinstance(body, dict) else {}
        res = DG.abc_to_midi_sketch(payload.get("abc") if "abc" in payload else payload.get("abc_text"))
        return (200 if res.get("ok") else 400), res
    if path in ("/api/daw/start", "/api/daw/engine/start"):
        _clear_m4l_pause()
        return 200, ENGINE.start(session=_text(body, "session", required=False))
    if path == "/api/daw/focus-engine":
        st = ENGINE.status()
        pid = st.get("pid")
        focused = False
        if pid and sys.platform == "darwin":
            try:
                import ctypes
                ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
                objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
                objc.objc_getClass.restype = ctypes.c_void_p
                objc.objc_getClass.argtypes = [ctypes.c_char_p]
                objc.sel_registerName.restype = ctypes.c_void_p
                objc.sel_registerName.argtypes = [ctypes.c_char_p]
                cls = objc.objc_getClass(b"NSRunningApplication")
                sel_pid = objc.sel_registerName(b"runningApplicationWithProcessIdentifier:")
                sel_act = objc.sel_registerName(b"activateWithOptions:")
                f_pid = ctypes.cast(objc.objc_msgSend, ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int))
                f_act = ctypes.cast(objc.objc_msgSend, ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong))
                app_obj = f_pid(cls, sel_pid, int(pid))
                if app_obj:
                    # 3 = NSApplicationActivateAllWindows | NSApplicationActivateIgnoringOtherApps
                    focused = bool(f_act(app_obj, sel_act, 3))
            except Exception:
                focused = False
            if not focused:
                try:
                    r = subprocess.run(
                        [
                            "osascript",
                            "-e",
                            f'tell application "System Events" to set frontmost of first process whose unix id is {int(pid)} to true',
                        ],
                        capture_output=True,
                        timeout=2.5,
                    )
                    focused = r.returncode == 0
                except Exception:
                    pass
        return 200, {"ok": True, "pid": pid, "focused": focused}
    if path == "/api/daw/save":
        st = ENGINE.save()
        return 200, dict(ok=True, dirty=st["dirty"])
    if path == "/api/daw/collect-all":
        from hypnomix.project.collect_all import collect_all_and_save
        target = _text(body, "session", required=False) or session_ref()
        if not target:
            return 404, {"error": "no session open"}
        save_warning = None
        if ENGINE.connected() and body.get("save", True) is not False:
            try:
                was_dirty = bool(ENGINE.unsaved())
            except Exception:
                was_dirty = bool(ENGINE.dirty or ENGINE.edirty)
            try:
                ENGINE.save()
            except OSError as e:
                return _disk_error_response(e, "save the session before collecting external files", extra={"ok": False})
            except RuntimeError as e:
                msg = str(e)
                low = msg.lower()
                if any(tok in low for tok in ("permission", "read-only", "read only", "eacces", "erofs", "denied")):
                    return 403, {"ok": False, "error": f"Cannot save the session before collecting files: {msg}"}
                if any(tok in low for tok in ("no space", "disk full", "enospc")):
                    return 507, {"ok": False, "error": f"Cannot save the session before collecting files: {msg}"}
                if was_dirty:
                    return 409, {"ok": False, "error": f"Could not save the session before collecting files ({msg}); save first or pass save=false."}
                save_warning = f"Could not save before Collect All ({msg}); collected from the last saved session file."
        try:
            summary = collect_all_and_save(target)
        except (FileNotFoundError, ValueError) as e:
            return 404, {"error": str(e)}
        except OSError as e:
            return _disk_error_response(e, "collect external files into the session folder", extra={"ok": False})
        except Exception as e:
            return 500, {"error": f"collect all failed: {e}"}
        if save_warning:
            summary = dict(summary, warnings=list(summary.get("warnings") or []) + [save_warning])
        return 200, {"ok": True, **summary}
    if path == "/api/daw/stop":
        return _unsaved(body) or (200, ENGINE.stop())
    if path == "/api/daw/restart":
        return _unsaved(body) or (200, ENGINE.restart())
    if path == "/api/daw/open-safe":
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
        raw_target = _text(body, "session", required=False) or _text(body, "path", required=False) or ENGINE.session
        if not raw_target:
            return 400, {"error": "no session to open with plug-ins off"}
        target_session = snapshot(raw_target)
        req_mode = _text(body, "mode", required=False) or ""
        c_plug = _text(body, "plugin", required=False) or str(getattr(ENGINE, "crashed_plugin", "") or "")
        if not c_plug:
            c_plug = _detect_crashed_plugin_from_ips(
                session_path=target_session,
                since_ts=getattr(ENGINE, "load_crashed_at", 0.0) or (time.time() - 600.0),
                wait_s=2.0,
            )
            if not c_plug:
                c_plug = _detect_crashed_plugin_from_ips(session_path=target_session, since_ts=time.time() - 600.0)
            if c_plug:
                with ENGINE.lock:
                    ENGINE.crashed_plugin = c_plug
        strip_ids = [c_plug] if c_plug else None
        if req_mode in ("isolate", "deactivate", "strip"):
            mode = req_mode
        elif c_plug and not (ENGINE.safe_mode_active and getattr(ENGINE, "_safe_mode_tier", 0) >= 2):
            mode = "isolate"
        else:
            mode = "strip" if (ENGINE.safe_mode_active or getattr(ENGINE, "_safe_mode_tier", 0) >= 1) else "deactivate"
        safe_path, affected_names = write_safe_snapshot(target_session, strip_ids=strip_ids, mode=mode)
        if mode == "isolate" and not affected_names:
            # Crashing plug-in name did not match any Processor in this session: fall back cleanly
            try:
                safe_path.unlink(missing_ok=True)
            except OSError:
                pass
            mode = "strip" if (ENGINE.safe_mode_active or getattr(ENGINE, "_safe_mode_tier", 0) >= 1) else "deactivate"
            safe_path, affected_names = write_safe_snapshot(target_session, strip_ids=strip_ids, mode=mode)
        _clear_m4l_pause()
        with ENGINE._transition():
            ENGINE._stop()
            with ENGINE.lock:
                ENGINE.restarts.clear()
                ENGINE.load_crashed = False
                ENGINE.load_crashed_at = 0.0
                ENGINE.error = ""
                ENGINE.notice = ""
                ENGINE._recovery_notice = ""
                ENGINE._recovery_session = None
                ENGINE.session = str(safe_path)
                ENGINE.new = None
                ENGINE._safe_snapshot_path = str(safe_path)
                ENGINE.safe_mode_active = True
                ENGINE._safe_mode_tier = 2 if mode == "strip" else 1
        ENGINE.start(session=safe_path, wait=False)
        return 200, {
            "ok": True,
            "session": str(safe_path),
            "mode": mode,
            "removed": affected_names,
            "deactivated": affected_names if mode == "deactivate" else [],
            "crashed_plugin": c_plug,
        }
    if path == "/api/daw/autosave":
        return autosave_handle(body)
    if path in ("/api/daw/auto-scenes", "/api/daw/auto-scenes-slice"):
        # unique song sections (+ arrangement_order); -slice also renders exact-length per-track WAVs per scene
        # into <session folder>/auto_scenes/ (daw_scenes.slice_session_scenes) for cue_set_clip
        from hypnomix.app import daw_scenes as DS
        explicit_sp = _text(body, "session", required=False)
        sp = explicit_sp or ENGINE.session or (str(last_session()) if last_session() else None)
        try:
            max_sc = max(2, min(16, int(body.get("max_scenes") or 12)))
        except (TypeError, ValueError):
            max_sc = 12
        tempo = body.get("tempo") if isinstance(body.get("tempo"), (int, float)) else None
        refresh = body.get("refresh") is True
        tracks_in = body.get("tracks") if isinstance(body.get("tracks"), list) else None
        if path == "/api/daw/auto-scenes-slice":
            if not sp or not str(sp).lower().endswith(".ardour") or not Path(str(sp)).expanduser().is_file():
                return 404, {"ok": False, "error": "no saved session to slice (save the session first)"}
            scenes_in = body.get("scenes") if isinstance(body.get("scenes"), list) and body.get("scenes") else None
            order_in = body.get("arrangement_order") if isinstance(body.get("arrangement_order"), list) else None
            try:
                res = DS.slice_session_scenes(sp, scenes=scenes_in, arrangement_order=order_in, tempo=tempo,
                                              max_scenes=max_sc, refresh=refresh)
            except Exception as e:
                if _is_permission_disk_error(e) or _is_space_disk_error(e):
                    return _disk_error_response(e, "slice scenes into the session folder", extra={"ok": False})
                return 500, {"ok": False, "error": f"auto scene slicing failed: {type(e).__name__}: {e}"}
            try:                                       # the slices come from the saved file: say when newer edits are not in them
                res["unsaved"] = bool(ENGINE.unsaved()) and _same_session_path(ENGINE.session, sp)
            except Exception:
                pass
            return (200 if res.get("ok") else 422), res
        if explicit_sp and not tracks_in:
            if not str(explicit_sp).lower().endswith(".ardour") or not Path(str(explicit_sp)).expanduser().is_file():
                return 404, {"ok": False, "error": f"session not found: {explicit_sp}"}
        if sp and not refresh:
            try:                                       # sections mapped by the last scan (same engine version only)
                from hypnomix.app import dawreview as DR
                from hypnomix.app import server as _SRV
                from hypnomix.core import atomic
                rd = DR.scan_folder(_SRV, Path(str(sp)))
                meta = atomic.load_json(rd / "daw-session.json", {}, warn=False)
                saved_secs = meta.get("song_sections") if isinstance(meta, dict) else None
                spp = Path(str(sp)).expanduser()
                meta_sess = meta.get("session") if isinstance(meta, dict) else ""
                fresh = (isinstance(meta, dict) and bool(meta_sess)
                         and _norm_session_key(meta_sess) == _norm_session_key(spp)
                         and float(meta.get("when") or 0) >= spp.stat().st_mtime - 1.0)
                if fresh and isinstance(saved_secs, list) and len(saved_secs) >= 2 \
                        and meta.get("song_sections_version") == DS.ENGINE_VERSION \
                        and isinstance(meta.get("arrangement_order"), list):
                    return 200, {
                        "ok": True,
                        "scenes": saved_secs[:max_sc],
                        "arrangement_order": [o for o in meta["arrangement_order"]
                                              if isinstance(o, dict) and int(o.get("scene_index", 0)) < max_sc],
                        "tempo": meta.get("song_sections_tempo") or tempo or 120,
                        "sample_rate": meta.get("song_sections_sample_rate"),
                        "analyzed_audio": True,
                        "source": "initial_scan",
                    }
            except Exception:
                pass
        return 200, DS.detect_unique_scenes(sp, tracks_payload=tracks_in, tempo=tempo, max_scenes=max_sc,
                                            use_cache=not refresh)
    if path == "/api/daw/device-presets":
        return device_presets_handle(body)
    if path.startswith("/api/daw/custom-device/"):
        from hypnomix.app import daw_custom_device as DCD
        return DCD.handle("POST", path, body, engine=ENGINE)
    if path == "/api/daw/export-prepare":
        return export_prepare_handle(body)
    if path == "/api/daw/export-finalize":
        return export_finalize_handle(body)
    if path == "/api/daw/export-project":
        return export_project_handle(body)
    if path == "/api/daw/modular-recording":
        return modular_recording_save(body)
    if path in ("/api/daw/pick-path", "/api/daw/pick"):
        return 200, pick_path(_text(body, "mode", required=False) or "open", initial_dir=_text(body, "initial_dir", required=False))
    if path == "/api/daw/reveal":
        return 200, reveal_path(_text(body, "path", required=False))
    if path == "/api/daw/demo-session":
        guard = _unsaved(body)
        if guard is not None:
            return guard
        try:
            from hypnomix.app.daw_demo_edm import ensure_edm_demo_session
        except ImportError as e:
            return 503, {"error": f"EDM demo session builder is not available: {e}"}
        edm_path = ensure_edm_demo_session()
        if ENGINE.binary() is None and ENGINE.mode != "attached":
            return 200, {"ok": False, "offline": True, "path": str(edm_path), "connected": False, "state": "stopped"}
        return 200, ENGINE.open(str(edm_path))
    if path == "/api/daw/open":
        target = _text(body, "path")
        song = snapshot(target)                       # a path that is not a session is refused before anything is asked or saved
        far = netpath.song_hosts(song)
        if far and "?" not in far and body.get("known_computers") != far:
            return 409, {"error": netpath.song_question(song, far), "other_computers": far}
        _on_this_computer(song) if "?" in far else netpath.remember_hosts(far)
        return _unsaved(body) or (200, ENGINE.open(target))
    if path == "/api/daw/recovery-restore":
        raw_target = _text(body, "path")
        kind = _text(body, "kind", required=False)
        validate_recovery_path(raw_target)            # validate BEFORE unsaved prompt AND before mutating disk
        blocked = _unsaved(body)
        if blocked:
            return blocked
        safe_target = prepare_recovery_open_path(raw_target, kind=kind)
        return 200, ENGINE.open(safe_target)
    if path == "/api/daw/new":
        if body.get("auto_name") is True:
            folder = _text(body, "folder", required=False) or str(default_sessions_dir())
            base_name = _text(body, "name", required=False) or "Untitled"
            name = _next_session_name(folder, base_name)
        else:
            folder, name = _text(body, "folder"), _text(body, "name")
        template = _text(body, "template", required=False)
        ENGINE.check_new(folder, name)                # a name that cannot be used is refused before anything is asked or saved
        return _unsaved(body) or (200, ENGINE.new_session(folder, name, template=template))
    if path == "/api/daw/import":                     # another DAW's project -> a new session (a job; the page polls)
        kw = {"allow_outside": body.get("allow_outside") is True}
        if "mode" in body and body.get("mode") is not None:
            kw["mode"] = str(body.get("mode"))
        if body.get("reimport") is not True:          # already imported from this very file? offer those sessions first
            existing = existing_imports(_text(body, "path"), _text(body, "out", required=False))
            if existing:
                return 200, {"existing": existing, "needs_choice": True}
        return 200, import_start(_text(body, "path"), _text(body, "out", required=False), **kw)
    if path == "/api/daw/plugins":                    # what each plug-in is, and what its own files declare (daw_plugins.py)
        if not ENGINE.connected():
            return 200, {"what": {}, "meta": {}}
        from hypnomix.app import daw_plugins
        try:
            return 200, daw_plugins.for_engine(ENGINE.call, ENGINE.binary())
        except Exception as e:
            return 200, {"what": {}, "meta": {}, "error": str(e)}
    if path == "/api/daw/carries":                    # what a route carries that is not a vocal: the page's lanes refuse early
        return carries(_text(body, "track_id"))
    if path == "/api/daw/original":                   # a level lane's original line: the page's drags stop at 3 dB from it
        return original_line(_text(body, "track_id"), _text(body, "control"))
    if path == "/api/daw/mpe":                        # a MIDI track's MPE setting: validated here, set, then read back
        return mpe_set(body)
    if path == "/api/daw/audio-to-midi":              # Slice to MIDI Track / Convert Audio to MIDI (Drums / Melody / Harmony)
        return audio_to_midi_post(body)
    if path == "/api/daw/pad-flavors":                # List the clip-to-pad sampler instrument flavors
        from hypnomix.create import pad_sampler as PS
        return 200, {"ok": True, "flavors": PS.list_pad_flavors()}
    if path == "/api/daw/slice-pad-instrument":       # Slice clip/track/looper audio into a 16-pad sampler instrument
        return slice_pad_instrument_post(body)
    if path == "/api/daw/entrancer":                  # DJ Mode / The Entrancer live DSP via entrancer_fx.render
        return entrancer_post(body)
    if path == "/api/daw/arranger":                   # Studio Arranger: scan takes for best loops grouped by song part
        return arranger_post(body)
    if path == "/api/daw/meta":                       # time signature + track colours from the saved session file
        from hypnomix.app import daw_meta
        s = ENGINE.session or (str(Path(ENGINE.new[0]) / ENGINE.new[1]) if ENGINE.new else None)
        if not s:
            return 404, {"error": "no session file known (attached to a window, or no session open)"}
        try:
            return 200, daw_meta.with_own(daw_meta.read(s), s)
        except (ValueError, OSError) as e:
            return 404, {"error": str(e)}
        except Exception as e:                        # a damaged file: say so, never break the page
            return 500, {"error": f"could not read the session file: {e}"}
    if path in ("/api/daw/clip-colors", "/api/daw/frozen-tracks"):      # what HypnoDAW itself keeps in the song's folder
        from hypnomix.app import daw_meta
        s = ENGINE.session
        if not s or str(body.get("session") or "") != str(s):
            return 409, {"error": "another song is open now"}
        try:
            if path == "/api/daw/frozen-tracks":
                return 200, {"ok": True, "midiFreeze": daw_meta.set_frozen_tracks(s, body.get("frozen"))}
            return 200, {"ok": True, "clip_colors": daw_meta.set_clip_colours(s, body.get("colors"))}
        except (OSError, ValueError) as e:
            return 500, {"error": f"it could not be kept with the song: {e}"}
    if path.startswith("/api/daw/sounds/"):           # the Browser's one list of sounds and files: list, hear, put on a track
        from hypnomix.app import daw_sounds
        return daw_sounds.handle_post(path, body, session_ref())
    if path.startswith("/api/daw/groove/"):           # Live Non-Destructive Groove Pool: library, extract, apply, save, delete
        from hypnomix.app import daw_groove
        return daw_groove.handle_post(path, body, session_ref())
    if path == "/api/daw/places":
        action = _text(body, "action")
        if action == "add":
            return 200, place_add(_text(body, "path"), _text(body, "name", required=False))
        if action == "remove":
            return 200, place_remove(_text(body, "id"))
        raise ValueError("action must be \"add\" or \"remove\"")
    if path == "/api/daw/external-projects":
        return external_projects_handle(body)
    if path == "/api/daw/support":
        from hypnomix.app import remote_support as RS
        RS.SESSION.restore_if_active(engine=ENGINE)
        act = str((body or {}).get("action") or "status").strip().lower()
        try:
            if act == "open":
                mode = str((body or {}).get("mode") or "15m").strip().lower()
                return 200, getattr(RS.SESSION, "open")(engine=ENGINE, mode=mode)
            if act == "refresh":
                RS.SESSION.flush_events()
                return 200, RS.SESSION.refresh_diagnostics(engine=ENGINE)
            if act == "event":
                RS.SESSION.record_event(
                    str((body or {}).get("level") or "info"),
                    str((body or {}).get("source") or "ui"),
                    str((body or {}).get("message") or ""),
                )
                return 200, {"ok": True}
            if act == "bug":
                RS.SESSION.record_event("bug", "user", str((body or {}).get("message") or "Bug report"))
                RS.SESSION.flush_events()
                return 200, RS.SESSION.refresh_diagnostics(engine=ENGINE)
            if act == "poll":
                return 200, RS.SESSION.poll()
            if act == "apply":
                return 200, RS.SESSION.approve_and_apply()
            if act == "decline":
                return 200, RS.SESSION.decline()
            if act == "revert":
                res = RS.revert_last_hotfix()
                return 200, {**RS.SESSION.status(), **res}
            if act == "close":
                return 200, RS.SESSION.close()
            return 200, RS.SESSION.status()
        except Exception as e:
            return 400, {"ok": False, "error": str(e), **RS.SESSION.status()}
    if path == "/api/daw/audio/auto":
        # Auto-detect optimal sample rate & dynamic buffer size based on workflow mode
        # ('recording' vs 'mixing'), active session sample rate, track count, and output device.
        b = body if isinstance(body, dict) else {}
        mode = str(b.get("mode") or "auto").strip().lower()
        cur_dev = {}
        track_count = 0
        rec_armed = False
        master_heavy = False
        if ENGINE.state == "running" and ENGINE.connected():
            try:
                got = ENGINE.call("tools/call", {"name": "audio_get_device", "arguments": {}}, timeout=8) or {}
                cur_dev = json.loads(_tool_text(got) or "{}") if not got.get("isError") else {}
            except Exception:
                cur_dev = {}
            try:
                tl = ENGINE.call("tools/call", {"name": "tracks_list", "arguments": {}}, timeout=8) or {}
                tracks = (json.loads(_tool_text(tl) or "{}") if not tl.get("isError") else {}).get("tracks") or []
                track_count = len(tracks)
                rec_armed = any(bool(t.get("recEnabled") or t.get("rec_enabled")) for t in tracks if isinstance(t, dict))
            except Exception:
                pass
        if mode == "auto":
            mode = "recording" if rec_armed else "mixing"
        prof = daw_audio.recommend_audio_profile(
            mode=mode,
            session_sample_rate=b.get("session_sample_rate") or cur_dev.get("sessionSampleRate"),
            output_device=str(b.get("output_device") or cur_dev.get("outputDevice") or ""),
            track_count=int(b.get("track_count") or track_count),
            master_heavy=bool(b.get("master_heavy") or master_heavy),
            current_sample_rate=cur_dev.get("sampleRate"),
        )
        applied_live = False
        err_msg = ""
        if b.get("apply", True) and ENGINE.state == "running" and ENGINE.connected():
            # Live-swap ONLY buffer_size (never sample_rate mid-session without reload so audio never detunes!)
            swap_cfg = {"buffer_size": prof["buffer_size"]}
            if cur_dev.get("outputDevice"):
                swap_cfg["output_device"] = cur_dev["outputDevice"]
            if cur_dev.get("inputDevice"):
                swap_cfg["input_device"] = cur_dev["inputDevice"]
            if cur_dev.get("sampleRate"):
                swap_cfg["sample_rate"] = int(cur_dev["sampleRate"])
            applied_live, err_msg, _ = audio_live_swap(swap_cfg)
        return 200, {"ok": True, "profile": prof, "applied_live": applied_live, "error": err_msg}
    if path == "/api/daw/audio":
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
        patch = dict(body["settings"] if "settings" in body else body)
        adjustments = []
        if isinstance(patch.get("audio"), dict):
            adj_audio, adjustments = daw_audio.resolve_device_compatibility(patch["audio"])
            patch["audio"] = adj_audio
        saved = daw_audio.save_studio_settings(patch)
        restarted = False
        swapped_live = False
        engine_error = ""
        record_format = None
        rec_patch = patch.get("record_warp_launch")
        if isinstance(rec_patch, dict) and any(k in rec_patch for k in ("file_type", "bit_depth", "create_fades")) \
                and body.get("restart") is not True and ENGINE.state == "running":
            record_format = ENGINE.restore_record_format(saved if isinstance(saved, dict) else None)
        want_live_swap = body.get("live_swap") is True
        if not want_live_swap and isinstance(patch.get("audio"), dict) and ENGINE.state == "running" and body.get("restart") is not True:
            # If the running engine fell back to a different device (e.g. Bluetooth was offline at boot)
            # and the user clicks Save after connecting it, always attempt the live swap.
            cur_saved_audio = daw_audio.load_studio_settings().get("audio", {})
            want_out = str(cur_saved_audio.get("output_device") or "Default").strip()
            active_out = str(getattr(ENGINE, "_active_output_device", "") or "").strip()
            if want_out.lower() not in ("", "default", "none") and active_out and want_out.lower() != active_out.lower():
                want_live_swap = True
        if want_live_swap and isinstance(patch.get("audio"), dict):
            swapped_live, engine_error, missing = audio_live_swap(daw_audio.load_studio_settings().get("audio", {}))
            if missing and body.get("restart") is not True:
                # If the engine fell back to the silent Dummy backend and there are no unsaved edits,
                # automatically restart onto the real audio backend instead of leaving the user stuck in Dummy.
                if bool(getattr(ENGINE, "dummy", False)) and not ENGINE.unsaved():
                    body = dict(body, restart=True)
                    engine_error = ""
                else:
                    engine_error = ((engine_error + ": use Apply & Restart Engine") if engine_error else
                                    ("this engine cannot switch the audio device while it runs (it has no audio_set_device): "
                                     "use Apply & Restart Engine"))
            elif missing:
                engine_error = ""                      # the restart asked for makes the change
            elif not missing:
                body = dict(body, restart=False)       # switched (or the engine refused the device): never restart as well
        if body.get("restart") is True and ENGINE.state in ("running", "failed"):
            guard = _unsaved(body)
            if guard is not None:
                return guard
            try:
                rst = ENGINE.restart()
                restarted = True
                if isinstance(rst, dict) and rst.get("state") == "failed":
                    engine_error = str(rst.get("error") or "audio device refused to open")
            except Exception as e:
                engine_error = str(e)
        st = daw_audio.get_audio_state(ENGINE)
        return 200, {
            **st,
            "ok": not bool(engine_error),
            "state": st,
            "restarted": restarted,
            "swapped_live": swapped_live,
            "adjustments": adjustments,
            "engine_error": engine_error,
            "record_format": record_format,
        }
    if path.startswith("/api/daw/push"):
        from hypnomix.app import push3_bridge as P3
        return P3.handle_post(path, body)
    if path == "/api/daw/generate":
        payload = body if isinstance(body, dict) else {}
        blocked = _generative_reaper_gate(payload)
        if blocked is not None:
            return blocked
        from hypnomix.app import daw_generate as DG
        return 200, DG.generate(payload)
    if path == "/api/daw/remix/analyze":
        payload = body if isinstance(body, dict) else {}
        blocked = _generative_reaper_gate(payload)
        if blocked is not None:
            return blocked
        from hypnomix.app import daw_remix as DR
        return 200, DR.analyze_song(payload)
    if path == "/api/daw/remix/build":
        payload = body if isinstance(body, dict) else {}
        blocked = _generative_reaper_gate(payload)
        if blocked is not None:
            return blocked
        from hypnomix.app import daw_remix as DR
        return 200, DR.build_remix(payload)
    if path == "/api/daw/remix/export_als":
        payload = body if isinstance(body, dict) else {}
        blocked = _generative_reaper_gate(payload)
        if blocked is not None:
            return blocked
        from hypnomix.app import daw_remix as DR
        return 200, DR.export_ableton_als(payload)
    if path == "/api/daw/remix/render_stems":
        payload = body if isinstance(body, dict) else {}
        blocked = _generative_reaper_gate(payload)
        if blocked is not None:
            return blocked
        from hypnomix.app import daw_remix as DR
        return 200, DR.render_blended_stems(payload)
    if path == "/api/daw/remix/transform_existing_fx":
        payload = body if isinstance(body, dict) else {}
        blocked = _generative_reaper_gate(payload)
        if blocked is not None:
            return blocked
        from hypnomix.app import daw_remix as DR
        return 200, DR.build_track_fx_transform_plan(payload)
    if path == "/api/daw/remix/versions/create":
        from hypnomix.app import daw_remix_snapshots as DRS
        b = body if isinstance(body, dict) else {}
        return 200, DRS.create_remix_version(
            ENGINE,
            str(b.get("name") or "Remix_Version"),
            session_path=ENGINE.session,
            switch_to=bool(b.get("switch_to", True)),
            prune_other_remix_tracks=bool(b.get("prune_other_remix_tracks", False)),
            keep_track_ids=b.get("keep_track_ids"),
        )
    if path == "/api/daw/remix/versions/switch":
        from hypnomix.app import daw_remix_snapshots as DRS
        b = body if isinstance(body, dict) else {}
        return 200, DRS.switch_remix_version(
            ENGINE,
            str(b.get("path") or b.get("name") or ""),
            session_path=ENGINE.session,
        )
    if path == "/api/daw/remix/clipboard/copy":
        from hypnomix.app import daw_remix_snapshots as DRS
        b = body if isinstance(body, dict) else {}
        src_ver = Path(str(ENGINE.session)).stem if ENGINE.session else ""
        return 200, DRS.copy_from_session(
            ENGINE,
            kind=str(b.get("kind") or "track"),
            track_id=b.get("track_id"),
            region_id=b.get("region_id"),
            source_version=str(b.get("source_version") or src_ver),
        )
    if path == "/api/daw/remix/clipboard/paste":
        from hypnomix.app import daw_remix_snapshots as DRS
        b = body if isinstance(body, dict) else {}
        return 200, DRS.paste_into_session(
            ENGINE,
            target_track_id=b.get("target_track_id"),
            target_bar=b.get("target_bar"),
            match_tempo=b.get("match_tempo") is True,
        )
    if path.startswith("/api/daw/groove_drummer/"):
        from hypnomix.app import daw_groove_drummer as DGD
        return DGD.handle_post(path, body, session_ref())
    if path == "/api/daw/hypnojam" or path.startswith("/api/daw/hypnojam/"):
        try:
            from hypnomix.app import daw_hypnojam as DHJ
        except ImportError:
            return 503, {"ok": False, "error": "HypnoJam backend is not installed"}
        return DHJ.handle_post(path, body, engine=ENGINE)
    if path.startswith("/api/daw/ai/"):
        return _ai_post(path, body)
    if path == "/api/daw/separate-stems" or path.startswith("/api/daw/separate-stems/") or path == "/api/daw/stems/cancel":
        try:
            from hypnomix.app import daw_stems as DSTM
        except ImportError:
            return 503, {"ok": False, "error": "Stem separation backend is not installed"}
        return DSTM.handle_post(path, body, engine=ENGINE)
    if path == "/api/daw/clip-file":                  # one file with exactly the part of the recording a clip plays
        from hypnomix.app import daw_clip_file as DCF
        return DCF.handle_post(path, body, engine=ENGINE)
    if path in ("/api/daw/clip-line", "/api/daw/track-chain"):      # what no tool of the engine tells of a clip or a track
        from hypnomix.app import daw_clip_line as DCL
        return DCL.handle_post(path, body)
    if path in ("/api/daw/parts/levels", "/api/daw/parts/loudness"):   # how loud new tracks, and tracks with new effects, are
        from hypnomix.app import daw_part_levels as DPL
        return DPL.handle_post(path, body, engine=ENGINE)
    if path == "/api/daw/render-and-measure":
        from hypnomix.app import daw_measure_render as DMR
        return DMR.render_and_measure(body, engine=ENGINE)
    if path == "/api/daw/plugins/check-new":
        return check_new_plugins_post(body)
    return None


_AI_REGISTERED = []


def _ai_register_once():
    if not _AI_REGISTERED:
        from hypnomix.app import ai_arranger as AIA
        AIA.register()
        _AI_REGISTERED.append(True)


def _ai_get(path, q):
    """AI Arranger reads: the model list and the job queue (ai_models.py). Refused in REAPER like the other generative tools."""
    from hypnomix.app import daw_remix as DR
    allowed, active_daw = DR.is_generative_allowed(_generative_daw_param(q))
    if not allowed:
        return 403, {"ok": False, "error": _REAPER_GENERATIVE_ERROR, "disabled_for_daw": active_daw or "reaper"}
    try:
        from hypnomix.app import ai_models as AIM
    except ImportError:
        return 503, {"ok": False, "error": "The AI Arranger is not installed"}
    if path == "/api/daw/ai/lyria/key":
        from hypnomix.app import ai_lyria
        return 200, ai_lyria.key_status()
    if path == "/api/daw/ai/models":
        return 200, AIM.status()
    if path == "/api/daw/ai/models/licences":
        from hypnomix.app import ace_native
        return 200, {"text": ace_native.NOTICES.read_text(encoding="utf-8")}
    if path == "/api/daw/ai/jobs":
        _ai_register_once()          # runs jobs that were waiting when the app last closed
        return 200, {"jobs": AIM.jobs()}
    if path.startswith("/api/daw/ai/jobs/") and path.count("/") == 5:
        j = AIM.job(path.rsplit("/", 1)[1])
        return (200, j) if j else (404, {"ok": False, "error": "no such job"})
    return None


def _ai_post(path, body):
    """AI Arranger writes: install or stop a model, submit or cancel a job. A ValueError from the modules is the person's
    mistake (400 with its message); nothing runs unless the person pressed Generate."""
    payload = body if isinstance(body, dict) else {}
    blocked = _generative_reaper_gate(payload)
    if blocked is not None:
        return blocked
    try:
        from hypnomix.app import ai_models as AIM
    except ImportError:
        return 503, {"ok": False, "error": "The AI Arranger is not installed"}
    try:
        if path == "/api/daw/ai/lyria/key":
            from hypnomix.app import ai_lyria
            return 200, ai_lyria.set_key(payload.get("key"))
        if path == "/api/daw/ai/lyria/key/delete":
            from hypnomix.app import ai_lyria
            return 200, ai_lyria.clear_key()
        if path == "/api/daw/ai/models/install":
            model, size = _text(payload, "model", required=False) or "ace-step-1.5", _text(payload, "size", required=False)
            return 200, AIM.install(model, size) if size else AIM.install(model)
        if path == "/api/daw/ai/models/cancel-install":
            return 200, AIM.cancel_install(_text(payload, "model"))
        if path == "/api/daw/ai/models/remove":
            return 200, AIM.remove(_text(payload, "model"))
        if path == "/api/daw/ai/models/stop":
            return 200, AIM.stop(_text(payload, "model", required=False))
        if path == "/api/daw/ai/jobs":
            kind = payload.get("kind")
            if kind not in ("add_part", "redo_section", "make_part", "remix_clip"):
                raise ValueError('"kind" must be "add_part", "redo_section", "make_part" or "remix_clip"')
            params = payload.get("params")
            if not isinstance(params, dict):
                raise ValueError('this request needs "params" (an object)')
            if _ai_params_hold_secret(params):
                raise ValueError("API keys are stored once in the AI Arranger, not sent with a job.")
            from hypnomix.app import ace_native
            if kind == "make_part" and not ace_native.PARTS:
                raise ValueError(ace_native.NO_PARTS)
            _ai_register_once()
            return 202, AIM.submit(kind, params)
        if path.startswith("/api/daw/ai/jobs/") and path.endswith("/cancel") and path.count("/") == 6:
            return 200, AIM.cancel(path.split("/")[5])
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    return None


_AI_SECRET_FIELDS = ("api_key", "apiKey", "gemini_key", "gemini_api_key", "token")


def _ai_params_hold_secret(params) -> bool:
    """True when job params carry an API key, so it never lands in the job file. "key" itself is the song's musical
    key ("C major"), so it is refused only when it holds the saved Gemini key or something shaped like a Google key."""
    if any(f in params for f in _AI_SECRET_FIELDS):
        return True
    try:
        from hypnomix.app import ai_lyria
        saved = ai_lyria.get_key()
    except Exception:
        saved = None

    def bad(v):
        if isinstance(v, str):
            return (saved and saved in v) or v.strip().startswith("AIza")
        if isinstance(v, dict):
            return any(bad(x) for x in v.values())
        if isinstance(v, (list, tuple)):
            return any(bad(x) for x in v)
        return False
    return bad(params)


_REAPER_GENERATIVE_ERROR = (
    "Generative AI tools are disabled for REAPER. Switch to HypnoDAW or Ableton Live."
)


def _generative_daw_param(q):
    raw = q.get("daw") if isinstance(q, dict) else None
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else None
    if raw is None:
        return None
    s = str(raw).strip()
    return s or None


def _generative_reaper_gate(body):
    from hypnomix.app import daw_remix as DR
    raw = body.get("daw") if isinstance(body, dict) else None
    daw_name = str(raw).strip() if raw not in (None, "") else None
    allowed, active_daw = DR.is_generative_allowed(daw_name)
    if not allowed:
        return 403, {
            "ok": False,
            "error": _REAPER_GENERATIVE_ERROR,
            "disabled_for_daw": active_daw or "reaper",
        }
    return None


# ---------------------------------------------------------------- Browser Places: the folders a person added
# (listing, hearing and importing their files is daw_sounds.py: one list, token-checked POST routes only)
MAX_PLACES = 12


def session_ref():
    """What the engine was asked to open or make (a .ardour file or a session folder), or None."""
    return ENGINE.session or (str(Path(ENGINE.new[0]) / ENGINE.new[1]) if ENGINE.new else None)


_ENTRANCER_STATE = {
    "bus": "master",
    "preset": "clean_flat",
    "bpm": 124.0,
    "trance": 0.0,
    "mix": 1.0,
    "iso_low": 1.0,
    "iso_mid": 1.0,
    "iso_high": 1.0,
    "keep_lows_hz": 120.0,
    "keep_lows": True,
    "kill_low": False,
    "kill_mid": False,
    "kill_high": False,
    "filter_pos": 0.0,
    "filter_res": 0.0,
    "filter_drift": 0.0,
    "filter_mix": 1.0,
    "drift_bars": 16.0,
    "washout": 0.0,
    "reverb_mix": 0.0,
    "reverb_size": 0.70,
    "delay_mix": 0.0,
    "delay_fb": 0.45,
    "delay_mode": "pingpong",
    "delay_div": "3/16",
    "delay_drums_only": False,
    "phaser_mix": 0.0,
    "width_mod": 0.0,
    "pump_depth": 0.0,
    "pump_mix": 1.0,
    "pump_shift_beat": False,
    "pump_drums_dry": False,
    "pump_auto_beat": False,
    "saturation": 0.0,
    "distortion": 0.0,
    "warmth": 0.0,
    "drop_armed": False,
}


# Who owns the live DJ Mode values. "engine": the HypnoMix Entrancer Lua plug-in on a bus takes every knob (DJ Mode
# sends them straight to the engine with plugin_set_parameter_by_index_value), so _ENTRANCER_STATE is only a mirror
# for the offline render below and never pushes anything back. "app": no engine plug-in, the offline render is all.
_ENTRANCER_LINK = {"owner": "app", "track": None, "plugin_index": None}


def _entrancer_reply():
    eng = _ENTRANCER_LINK["owner"] == "engine"
    return {"ok": True, "connected": eng, "owner": _ENTRANCER_LINK["owner"],
            "engine": {"track": _ENTRANCER_LINK["track"], "plugin_index": _ENTRANCER_LINK["plugin_index"]} if eng else None,
            "state": dict(_ENTRANCER_STATE)}


def entrancer_get():
    return _entrancer_reply()


_ENTRANCER_UI_PRESETS = frozenset({
    "clean_flat", "custom", "",
    "genre_dubstep", "genre_house", "genre_trance", "genre_dnb",
    "genre_trap", "genre_synthwave", "genre_lofi", "genre_ambient",
    "trance_drift", "acid_tunnel", "euphoric_riser", "hypnotic_dub",
    "deep_house_warm", "berlin_warehouse", "tech_house_pump", "minimal_filter",
    "liquid_roller", "neuro_grit", "jungle_dub_echo",
    "lofi_tape_haze", "trap_dark_wash", "boom_bap_crunch",
    "dubstep_wobble", "triplet_wobble", "wah_auto_funk", "vowel_talk_bass",
    "sub_cavern", "wobble_phaser", "riddim_crush",
    "shoegaze_wall", "ambient_shimmer", "dream_pop_drift",
})


def entrancer_post(body):
    """POST /api/daw/entrancer: update live DJ Mode / Entrancer state and optionally render audio via entrancer_fx.render."""
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    from hypnomix.session import entrancer_fx
    valid_presets = frozenset(entrancer_fx.SECTION_PRESETS) | _ENTRANCER_UI_PRESETS
    valid_delay_modes = frozenset(entrancer_fx.DELAY_MODES) | {"slap"}
    valid_delay_divs = frozenset(entrancer_fx.DELAY_DIVS)

    params_in = body.get("params") if isinstance(body.get("params"), dict) else body
    owner = body.get("owner")
    track, pix = body.get("engine_track"), body.get("engine_plugin_index")
    if owner is not None:                             # checked first: a 400 leaves no half-applied state behind
        if owner not in ("engine", "app"):
            raise ValueError("owner: 'engine' or 'app'")
        if owner == "engine" and (track in (None, "") or isinstance(pix, bool) or not isinstance(pix, int) or pix < 0):
            raise ValueError("owner 'engine' needs engine_track and a plug-in index")
    staged = dict(_ENTRANCER_STATE)
    for k, cur in list(_ENTRANCER_STATE.items()):     # keep each value's type, so a bad value is a 400, never a 500 later
        v = params_in.get(k)
        if v is None:
            continue
        try:
            if isinstance(cur, bool):
                staged[k] = bool(v)
            elif isinstance(cur, (int, float)):
                f = float(v)
                if not math.isfinite(f):
                    raise ValueError
                if k == "bpm":
                    if f <= 0.0:
                        raise ValueError
                    f = max(20.0, min(400.0, f))
                elif k == "drift_bars":
                    if f <= 0.0:
                        raise ValueError
                    f = max(0.25, min(512.0, f))
                staged[k] = int(f) if isinstance(cur, int) else f
            else:
                if not isinstance(v, str):
                    raise ValueError
                s = v.strip()
                if k == "preset":
                    if s not in valid_presets:
                        raise ValueError(f"preset: unknown preset {v!r}")
                    staged[k] = s
                elif k == "delay_mode":
                    if s not in valid_delay_modes:
                        raise ValueError(f"delay_mode: unknown delay mode {v!r}")
                    staged[k] = s
                elif k == "delay_div":
                    if s not in valid_delay_divs:
                        raise ValueError(f"delay_div: unknown delay division {v!r}")
                    staged[k] = s
                else:
                    staged[k] = v[:32]
        except (TypeError, ValueError, OverflowError) as e:
            msg = str(e)
            raise ValueError(msg if msg.startswith(f"{k}:") else f"{k}: bad value")

    samples = body.get("samples")
    x = None
    sr = 44100
    downbeat_s = 0.0
    if samples is not None:
        import numpy as np
        try:
            x = np.asarray(samples, dtype=np.float64)
            raw_sr = body.get("sr")
            if raw_sr is None or raw_sr == "":
                sr = 44100
            else:
                if isinstance(raw_sr, bool):
                    raise ValueError
                sr_f = float(raw_sr)
                if not math.isfinite(sr_f):
                    raise ValueError
                sr = int(sr_f)
            downbeat_s = float(body.get("downbeat_s") or 0.0)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("samples: bad value")
        if not math.isfinite(downbeat_s):
            raise ValueError("downbeat_s: bad value")
        if x.ndim == 1:
            x = np.stack([x, x], axis=1)
        if x.ndim != 2 or x.shape[1] != 2 or not 8000 <= sr <= 192000 or x.shape[0] > sr * 30:
            raise ValueError("samples: mono or stereo, at most 30 s, sr 8000-192000")
        if x.size and not bool(np.all(np.isfinite(x))):
            raise ValueError("samples: non-finite value")

    _ENTRANCER_STATE.update(staged)
    if owner is not None:                             # only DJ Mode's own engine link says who owns the live values
        _ENTRANCER_LINK.update(owner=owner, track=str(track)[:64] if owner == "engine" else None,
                               plugin_index=pix if owner == "engine" else None)
    # the reply never pushes values back to DJ Mode: while the engine owns them this is a mirror for the offline render
    out = _entrancer_reply()
    if x is not None:
        import numpy as np
        bpm = max(20.0, min(400.0, float(_ENTRANCER_STATE.get("bpm") or 124.0)))
        if x.shape[0] == 0:
            y = x.copy()
        else:
            any_fx = any(abs(float(_ENTRANCER_STATE[k])) > 1e-6 for k in (
                "filter_pos", "filter_drift", "reverb_mix", "delay_mix",
                "phaser_mix", "width_mod", "pump_depth", "warmth",
            ))
            eff_trance = float(_ENTRANCER_STATE["trance"])
            if eff_trance <= 1e-6 and any_fx:
                eff_trance = 1.0
            raw_dmode = str(_ENTRANCER_STATE["delay_mode"])
            render_kw = {
                "trance": eff_trance,
                "mix": float(_ENTRANCER_STATE["mix"]),
                "keep_lows": bool(_ENTRANCER_STATE["keep_lows"]),
                "keep_lows_hz": float(_ENTRANCER_STATE["keep_lows_hz"]),
                "filter_pos": float(_ENTRANCER_STATE["filter_pos"]),
                "filter_res": float(_ENTRANCER_STATE["filter_res"]),
                "filter_drift": float(_ENTRANCER_STATE["filter_drift"]),
                "filter_wet": float(_ENTRANCER_STATE["filter_mix"]),
                "drift_bars": max(0.25, float(_ENTRANCER_STATE["drift_bars"])),
                "washout": float(_ENTRANCER_STATE["washout"]),
                "reverb_mix": float(_ENTRANCER_STATE["reverb_mix"]),
                "reverb_size": float(_ENTRANCER_STATE["reverb_size"]),
                "delay_mix": float(_ENTRANCER_STATE["delay_mix"]),
                "delay_fb": float(_ENTRANCER_STATE["delay_fb"]),
                "delay_mode": "slapback" if raw_dmode == "slap" else raw_dmode,
                "delay_div": str(_ENTRANCER_STATE["delay_div"]),
                "delay_drums_only": bool(_ENTRANCER_STATE["delay_drums_only"]),
                "phaser_mix": float(_ENTRANCER_STATE["phaser_mix"]),
                "width_mod": float(_ENTRANCER_STATE["width_mod"]),
                "pump_depth": float(_ENTRANCER_STATE["pump_depth"]),
                "pump_mix": float(_ENTRANCER_STATE["pump_mix"]),
                "pump_shift_beat": bool(_ENTRANCER_STATE["pump_shift_beat"]),
                "pump_drums_dry": bool(_ENTRANCER_STATE["pump_drums_dry"]),
                "pump_auto_beat": bool(_ENTRANCER_STATE["pump_auto_beat"]),
                "saturation": float(_ENTRANCER_STATE["saturation"]),
                "distortion": float(_ENTRANCER_STATE["distortion"]),
                "warmth": float(_ENTRANCER_STATE["warmth"]),
            }
            # Apply 3-band isolator gains / kill switches on top of entrancer_fx.render
            y = entrancer_fx.render(x, sr, bpm, downbeat_s=downbeat_s, **render_kw)
            g_low = 0.0 if _ENTRANCER_STATE["kill_low"] else float(_ENTRANCER_STATE["iso_low"])
            g_mid = 0.0 if _ENTRANCER_STATE["kill_mid"] else float(_ENTRANCER_STATE["iso_mid"])
            g_high = 0.0 if _ENTRANCER_STATE["kill_high"] else float(_ENTRANCER_STATE["iso_high"])
            if (g_low, g_mid, g_high) != (1.0, 1.0, 1.0):
                # Simple 3-band FFT isolator split at 250 Hz and 2500 Hz
                n = y.shape[0]
                freqs = np.fft.rfftfreq(n, 1.0 / sr)
                spec = np.fft.rfft(y, axis=0)
                gain = np.where(freqs < 250.0, g_low, np.where(freqs < 2500.0, g_mid, g_high))
                y = np.fft.irfft(spec * gain[:, None], n=n, axis=0)
            y = np.nan_to_num(y, nan=0.0, posinf=1.0, neginf=-1.0)
        out["rms_in"] = float(np.sqrt(np.mean(x * x))) if x.size else 0.0
        out["rms_out"] = float(np.sqrt(np.mean(y * y))) if y.size else 0.0
        out["samples"] = y.tolist()
    return 200, out


def _user_places():
    raw = _conf().get("places")
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("path"), str):
            out.append({
                "id": item["id"],
                "name": str(item.get("name") or Path(item["path"]).name or item["path"]),
                "path": item["path"],
            })
    return out[:MAX_PLACES]


def _save_user_places(items):
    from hypnomix.core import atomic
    c = _conf()
    c["places"] = items[:MAX_PLACES]
    conf_path().parent.mkdir(parents=True, exist_ok=True)
    atomic.write_json(conf_path(), c)


def places_list():
    """The folders a person added to the Browser's Places (daw.json). This Project and the rest: daw_sounds.roots."""
    return [{"id": p["id"], "name": p["name"], "kind": "user", "path": p["path"],
             "exists": Path(p["path"]).expanduser().is_dir()} for p in _user_places()]


def place_add(path_str, name=None):
    _fits(path_str)
    try:
        p = Path(path_str).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError(f"folder not found: {path_str}") from None
    if not p.is_dir():
        raise ValueError(f"not a folder: {path_str}")
    items = _user_places()
    for existing in items:
        try:
            if Path(existing["path"]).expanduser().resolve(strict=True) == p:
                return {"places": places_list(), "place_id": existing["id"]}
        except (OSError, RuntimeError):
            pass
    if len(items) >= MAX_PLACES:
        raise ValueError(f"at most {MAX_PLACES} Places can be added")
    label = (name.strip() if isinstance(name, str) and name.strip() else p.name) or str(p)
    new_id = "u" + secrets.token_hex(4)
    items.append({"id": new_id, "name": label, "path": str(p)})
    _save_user_places(items)
    return {"places": places_list(), "place_id": new_id}


def place_remove(place_id):
    items = [p for p in _user_places() if p["id"] != place_id]
    _save_user_places(items)
    return {"places": places_list()}


# ---------------------------------------------------------------- External DAW Projects registry & safe Link/Copy
_AUDIO_SUBFOLDER_NAMES = {
    "samples", "recorded", "audio files", "bounces", "media", "interchange",
    "processed", "imported", "audio", "stems", "freeze",
}


def _load_external_projects_raw():
    from hypnomix.core import atomic
    raw = atomic.load_json(external_projects_file(), {}, warn=False)
    if isinstance(raw, dict) and isinstance(raw.get("items"), list):
        items = raw["items"]
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
    out = []
    for it in items:
        if isinstance(it, dict) and isinstance(it.get("id"), str) and (it.get("source_path") or it.get("path")):
            out.append(dict(it))
    return out


def _save_external_projects_raw(items):
    from hypnomix.core import atomic
    fp = external_projects_file()
    fp.parent.mkdir(parents=True, exist_ok=True)
    atomic.write_json(fp, {"items": list(items)})


def external_projects_list():
    """Return External Projects entries with live `exists` / `source_exists` status."""
    out = []
    for it in _load_external_projects_raw():
        src_s = str(it.get("source_path") or it.get("path") or "")
        ext_s = str(it.get("external_path") or "")
        pth_s = str(it.get("path") or src_s)
        src_ok = bool(src_s and Path(src_s).expanduser().exists())
        ext_ok = bool(ext_s and (Path(ext_s).expanduser().exists() or Path(ext_s).expanduser().is_symlink() and Path(ext_s).expanduser().exists()))
        pth_ok = bool(pth_s and Path(pth_s).expanduser().exists())
        rec = dict(it)
        rec["exists"] = bool(pth_ok or ext_ok or src_ok)
        rec["source_exists"] = src_ok
        out.append(rec)
    return out


def _safe_slug(text, fallback="Project"):
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", str(text or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:80] or fallback


def _copy_or_link_file(src_file, dst_file, budget_state):
    """Clone `src_file` -> `dst_file` via zero-byte CoW (APFS clonefile / Linux reflink) when supported;
    otherwise copy if within `budget_state['remaining']` bytes, else symlink `dst_file -> src_file`.
    Never modifies `src_file`."""
    from hypnomix.core import cow as _COW
    dst_file.parent.mkdir(parents=True, exist_ok=True)
    try:
        if src_file.is_symlink():
            os.symlink(os.readlink(src_file), str(dst_file))
            return
        sz = src_file.stat().st_size
    except OSError:
        return
    if _COW.try_clone_file(src_file, dst_file):
        return
    if sz <= budget_state["remaining"]:
        shutil.copyfile(str(src_file), str(dst_file))
        budget_state["remaining"] -= sz
    else:
        os.symlink(str(src_file), str(dst_file))


def _copy_package_capped(src_dir, dst_dir, budget_state, depth=0):
    """Copy a `.logicx` or `.band` bundle directory up to `budget_state['remaining']` bytes, symlinking huge files."""
    if depth > 8:
        return
    dst_dir.mkdir(parents=True, exist_ok=True)
    try:
        with os.scandir(src_dir) as it:
            entries = list(it)
    except OSError:
        return
    for ent in entries:
        if ent.name in (".", ".."):
            continue
        sp = Path(ent.path)
        dp = dst_dir / ent.name
        try:
            if ent.is_symlink():
                os.symlink(os.readlink(sp), str(dp))
            elif ent.is_dir(follow_symlinks=False):
                _copy_package_capped(sp, dp, budget_state, depth + 1)
            elif ent.is_file(follow_symlinks=False):
                _copy_or_link_file(sp, dp, budget_state)
        except OSError:
            continue


def _copy_project_audio_capped(audio_dir, dest_dir, skip_project_file, budget_state):
    """Copy audio stems/recordings from a dedicated project folder into `dest_dir` up to 250 MB total."""
    audio_exts = UPLOAD_TYPES | {".m4a", ".opus"}

    def walk_audio(cur_dir, depth, inside_audio_sub):
        if depth > 4:
            return
        try:
            with os.scandir(cur_dir) as it:
                entries = list(it)
        except OSError:
            return
        for ent in entries:
            if ent.name.startswith(".") or ent.is_symlink():
                continue
            sp = Path(ent.path)
            low = ent.name.lower()
            try:
                if ent.is_dir(follow_symlinks=False):
                    if low in ("backup", "backups", "session file backups", "peaks", "ableton project info"):
                        continue
                    is_aud_sub = inside_audio_sub or (low in _AUDIO_SUBFOLDER_NAMES)
                    walk_audio(sp, depth + 1, is_aud_sub)
                elif ent.is_file(follow_symlinks=False):
                    if sp == skip_project_file:
                        continue
                    if sp.suffix.lower() in audio_exts and (inside_audio_sub or depth <= 2):
                        rel = sp.relative_to(audio_dir)
                        _copy_or_link_file(sp, dest_dir / rel, budget_state)
            except OSError:
                continue

    walk_audio(audio_dir, 0, False)


def _cleanup_external_entry(entry, ext_root):
    """Safely remove ONLY our symlink/subfolder inside `external_projects_dir()`, NEVER touching source files."""
    try:
        root_res = ext_root.resolve(strict=False)
    except OSError:
        return
    src_raw = entry.get("source_path") or ""
    src_res = None
    if src_raw:
        try:
            src_res = Path(src_raw).expanduser().resolve(strict=False)
        except OSError:
            src_res = None

    sub_raw = entry.get("external_subdir") or ""
    if not sub_raw and entry.get("external_path"):
        ep = Path(str(entry["external_path"])).expanduser()
        sub_raw = str(ep.parent)
    if not sub_raw:
        return
    cand = Path(sub_raw).expanduser()
    try:
        if cand.is_symlink():
            if cand.parent.resolve(strict=False) == root_res:
                cand.unlink()
            return
        if not cand.exists():
            return
        cand_res = cand.resolve(strict=False)
        if cand_res == root_res or cand_res.parent != root_res:
            return
        if src_res is not None and (cand_res == src_res or cand_res in src_res.parents):
            return
        # Unlink all symlinks inside `cand` first so symlink targets can never be traversed
        for dirpath, dirnames, filenames in os.walk(str(cand), topdown=True, followlinks=False):
            dp = Path(dirpath)
            for dn in list(dirnames):
                child_d = dp / dn
                if child_d.is_symlink():
                    child_d.unlink(missing_ok=True)
                    dirnames.remove(dn)
            for fn in filenames:
                child_f = dp / fn
                if child_f.is_symlink():
                    child_f.unlink(missing_ok=True)
        shutil.rmtree(cand, ignore_errors=True)
    except OSError:
        pass


def external_projects_handle(body):
    """GET/POST /api/daw/external-projects: list | scan | add | remove external DAW projects safely."""
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    action = (_text(body, "action", required=False) or "list").strip().lower()
    ext_dir = external_projects_dir()

    if action == "list":
        return 200, {"ok": True, "items": external_projects_list(), "external_dir": str(ext_dir)}

    if action == "scan":
        folder = _text(body, "folder", required=False) or _text(body, "path", required=False)
        if not folder and isinstance(body.get("roots"), list) and body["roots"]:
            first_root = body["roots"][0]
            if isinstance(first_root, str) and first_root.strip():
                folder = first_root.strip()
        existing_items = external_projects_list()
        existing_resolved = set()
        for it in existing_items:
            for k in ("source_path", "path"):
                v = it.get(k)
                if isinstance(v, str) and v:
                    try:
                        existing_resolved.add(str(Path(v).expanduser().resolve(strict=False)))
                    except OSError:
                        existing_resolved.add(v)
        include_studio = body.get("include_studio") is True
        scanned = scan_daw_projects(custom_folder=folder, include_studio=include_studio)
        for proj in scanned:
            try:
                rp = str(Path(proj["path"]).expanduser().resolve(strict=False))
            except OSError:
                rp = proj["path"]
            proj["already_added"] = rp in existing_resolved
        return 200, {
            "ok": True,
            "projects": scanned,
            "items": existing_items,
            "external_dir": str(ext_dir),
        }

    if action == "add":
        raw_paths = body.get("paths")
        if raw_paths is None and isinstance(body.get("path"), str) and body["path"].strip():
            raw_paths = [body["path"].strip()]
        if not isinstance(raw_paths, list):
            raise ValueError("paths must be a list of project paths")
        mode = str(body.get("mode") or "link").strip().lower()
        if mode not in ("link", "copy"):
            raise ValueError('mode must be "link" or "copy"')
        ext_dir.mkdir(parents=True, exist_ok=True)
        items = _load_external_projects_raw()
        by_src = {}
        for idx, it in enumerate(items):
            sp_s = it.get("source_path") or it.get("path") or ""
            if sp_s:
                try:
                    by_src[str(Path(sp_s).expanduser().resolve(strict=False))] = idx
                except OSError:
                    by_src[sp_s] = idx

        added_count = 0
        for raw_p in raw_paths[:250]:
            if not isinstance(raw_p, str) or not raw_p.strip() or "\x00" in raw_p:
                continue
            _fits(raw_p)
            try:
                p = Path(raw_p.strip()).expanduser().resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            suf = p.suffix.lower()
            spec = _DAW_PROJECT_SPECS.get(suf)
            if spec is None:
                continue
            if suf in _DAW_PACKAGE_EXTS:
                if not (p.is_dir() or p.is_file()):
                    continue
            elif not p.is_file():
                continue

            src_key = str(p)
            if src_key in by_src:
                ex = items[by_src[src_key]]
                ex_ext = Path(str(ex.get("external_path") or "")).expanduser()
                if ex_ext.exists() or ex_ext.is_symlink():
                    continue
                # Previously added entry whose link folder was deleted on disk: recreate cleanly
                items.pop(by_src[src_key])
                by_src = {
                    str(Path(x.get("source_path") or x.get("path") or "").expanduser().resolve(strict=False)): i
                    for i, x in enumerate(items)
                }

            daw_name, importable, openable = spec
            name = p.stem or p.name
            audio_folder = _project_audio_folder(p)
            daw_slug = _safe_slug(daw_name.replace("/", " "), "DAW")
            safe_name = _safe_slug(name, "Project")
            base_folder_name = f"{daw_slug} - {safe_name}"
            dest_dir = ext_dir / base_folder_name
            dup = 2
            while dest_dir.exists() or dest_dir.is_symlink():
                dest_dir = ext_dir / f"{base_folder_name} ({dup})"
                dup += 1

            dest_dir.mkdir(parents=True, exist_ok=True)
            dest_target = dest_dir / p.name

            if mode == "copy":
                budget = {"remaining": EXTERNAL_COPY_CAP_BYTES}
                if p.is_dir():
                    _copy_package_capped(p, dest_target, budget)
                else:
                    _copy_or_link_file(p, dest_target, budget)
                    if audio_folder is not None and audio_folder != p and audio_folder.is_dir():
                        _copy_project_audio_capped(audio_folder, dest_dir, p, budget)
            else:
                try:
                    os.symlink(str(p), str(dest_target), target_is_directory=p.is_dir())
                    if audio_folder is not None and audio_folder != p and audio_folder.is_dir():
                        proj_link = dest_dir / "Project Folder"
                        if not proj_link.exists() and not proj_link.is_symlink():
                            os.symlink(str(audio_folder), str(proj_link), target_is_directory=True)
                except OSError:
                    # Windows without Developer Mode / admin privileges cannot create symlinks: fall back to copy
                    if dest_target.is_symlink():
                        dest_target.unlink(missing_ok=True)
                    mode = "copy"
                    budget = {"remaining": EXTERNAL_COPY_CAP_BYTES}
                    if p.is_dir():
                        _copy_package_capped(p, dest_target, budget)
                    else:
                        _copy_or_link_file(p, dest_target, budget)
                        if audio_folder is not None and audio_folder != p and audio_folder.is_dir():
                            _copy_project_audio_capped(audio_folder, dest_dir, p, budget)

            target_or_source = str(p) if (mode == "link" and openable) else str(dest_target)
            entry = {
                "id": "ep_" + secrets.token_hex(5),
                "name": name,
                "path": target_or_source,
                "source_path": str(p),
                "external_path": str(dest_target),
                "external_subdir": str(dest_dir),
                "audio_folder": str(audio_folder) if audio_folder else "",
                "daw": daw_name,
                "ext": suf,
                "importable": bool(importable),
                "openable": bool(openable),
                "link_mode": mode,
                "added_at": round(time.time(), 3),
            }
            items.append(entry)
            by_src[src_key] = len(items) - 1
            added_count += 1

        _save_external_projects_raw(items)
        return 200, {
            "ok": True,
            "added": added_count,
            "items": external_projects_list(),
            "external_dir": str(ext_dir),
        }

    if action == "remove":
        target_id = _text(body, "id", required=False)
        target_path = _text(body, "path", required=False)
        if not target_id and not target_path:
            raise ValueError('remove needs "id" or "path"')
        items = _load_external_projects_raw()
        kept = []
        removed = 0
        t_norm = _norm_session_key(target_path) if target_path else ""
        for it in items:
            match_id = bool(target_id and it.get("id") == target_id)
            cands = (it.get("path"), it.get("source_path"), it.get("external_path"))
            match_path = bool(target_path and (target_path in cands or any(_norm_session_key(c) == t_norm for c in cands if c)))
            if match_id or match_path:
                _cleanup_external_entry(it, ext_dir)
                removed += 1
            else:
                kept.append(it)
        _save_external_projects_raw(kept)
        return 200, {
            "ok": True,
            "removed": removed,
            "items": external_projects_list(),
            "external_dir": str(ext_dir),
        }

    raise ValueError('action must be "list", "scan", "add", or "remove"')


def _audio_meta(path):
    """Cheaply read (duration_seconds, sample_rate) from wav, aif/aiff, or flac headers; (None, None) otherwise."""
    ext = path.suffix.lower()
    try:
        if ext == ".wav":
            import wave
            with wave.open(str(path), "rb") as w:
                sr = w.getframerate()
                frames = w.getnframes()
                return (round(frames / sr, 3) if sr > 0 else None, sr if sr > 0 else None)
        if ext == ".flac":
            with open(path, "rb") as fh:
                hdr = fh.read(26)
            if len(hdr) >= 26 and hdr[:4] == b"fLaC" and (hdr[4] & 0x7F) == 0:
                sr = (hdr[18] << 12) | (hdr[19] << 4) | (hdr[20] >> 4)
                total = ((hdr[21] & 0x0F) << 32) | int.from_bytes(hdr[22:26], "big")
                return (round(total / sr, 3) if sr > 0 and total > 0 else None, sr if sr > 0 else None)
        if ext in (".aif", ".aiff"):
            import struct
            with open(path, "rb") as fh:
                head = fh.read(12)
                if len(head) < 12 or head[:4] != b"FORM" or head[8:12] not in (b"AIFF", b"AIFC"):
                    return None, None
                for _ in range(16):
                    ck = fh.read(8)
                    if len(ck) < 8:
                        break
                    cid, clen = ck[:4], struct.unpack(">I", ck[4:8])[0]
                    if cid == b"COMM" and clen >= 18:
                        comm = fh.read(18)
                        frames = struct.unpack(">I", comm[2:6])[0]
                        exp = struct.unpack(">H", comm[8:10])[0] & 0x7FFF
                        mant = struct.unpack(">Q", comm[10:18])[0]
                        sr = int(round(mant * (2.0 ** (exp - 16383 - 63)))) if exp else 0
                        return (round(frames / sr, 3) if sr > 0 else None, sr if sr > 0 else None)
                    fh.seek(clen + (clen & 1), 1)
    except Exception:
        pass
    return None, None


# ---------------------------------------------------------------- importing another DAW's project
# POST /api/daw/import {path, out?, allow_outside?} reads a .als, .logicx, .ptx, .dawproject, .rpp, .aaf or .mid file and writes a NEW
# session folder (hypnomix.project.import_project); the project is only read. It runs as a job (a big project takes
# minutes): the answer is {job}, and GET /api/daw/import?job=ID answers {state: running | done | failed, session,
# report, summary, error}. The page then opens the new session with the usual POST /api/daw/open (which asks about
# unsaved work first). One import runs at a time; one still running after IMPORT_STUCK seconds no longer blocks the
# next (it is marked failed: its thread cannot be stopped, so the app should be restarted when convenient).
IMPORT_JOBS = {}
IMPORT_LOCK = threading.Lock()
IMPORT_KEEP = 20
IMPORT_STUCK = 3600


def import_out(project):
    """Where a new session goes when the person names no folder (import_project.default_out: beside the project, or
    beside its folder for a project that owns its folder, so it is never inside what the import guards)."""
    from hypnomix.project import import_project
    return import_project.default_out(project)


IMPORT_SOURCE_FILE = "import-source.json"
_IMPORT_REPORT_SRC = re.compile(r"^Made by `hypnomix als2ardour` from `(.+?)` \(read only", re.M)
_SNAPSHOT_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}\.\d{2}\.\d{2}")
IMPORT_SCAN_CAP = 400                  # entries looked at in any one folder: the search stays cheap


def _source_key(path):
    try:
        return str(Path(path).expanduser().resolve())
    except (OSError, ValueError, RuntimeError):
        return str(path)


def write_import_source(session_file, project):
    """Note (import-source.json beside the session) which project file it was imported from, so a later import of the
    same file can offer this session first. Best effort: a folder that cannot take the note is not an import failure."""
    try:
        (Path(session_file).parent / IMPORT_SOURCE_FILE).write_text(
            json.dumps({"source": _source_key(project), "imported_at": time.time()}), encoding="utf-8")
    except OSError:
        pass


def _folder_source(folder):
    """The project file a session folder was imported from: its note, else the report's words (als2ardour names the
    full path there), else None."""
    try:
        d = json.loads((folder / IMPORT_SOURCE_FILE).read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("source"), str) and d["source"]:
            return _source_key(d["source"])
    except (OSError, ValueError):
        pass
    try:
        with open(folder / "IMPORT-REPORT.md", "r", encoding="utf-8", errors="replace") as fh:
            m = _IMPORT_REPORT_SRC.search(fh.read(4000))
        if m:
            return _source_key(m.group(1))
    except OSError:
        pass
    return None


def _folder_snapshots(folder):
    """The session files at the top of a folder, newest first: not backups, autosaves or timestamped copies."""
    out = []
    try:
        for f in folder.iterdir():
            n = f.name
            low = n.lower()
            if not low.endswith(".ardour") or _is_autosave_or_backup(f) or _SNAPSHOT_STAMP.fullmatch(n[:-len(".ardour")]):
                continue
            if ".pending" in low or ".bak" in low or ".autosave" in low or not f.is_file():
                continue
            out.append({"path": str(f), "name": f.stem, "mtime": f.stat().st_mtime})
    except OSError:
        return []
    return sorted(out, key=lambda x: -x["mtime"])


def existing_imports(project, out=None):
    """Session folders already imported from this project file -> [{folder, sessions: [{path, name, mtime}]}], the
    one changed last first. Looks only where imports go or sessions were opened (no deep walk)."""
    try:
        want = _source_key(project)
        p = Path(project).expanduser()
        parents, folders = [], []
        if out:
            parents.append(Path(out).expanduser().parent)
        try:
            parents.append(import_out(p).parent)
        except Exception:
            pass
        parents += [Path.home() / "Documents" / "HypnoMix" / "Imported", default_sessions_dir(), p.parent, p.parent.parent]
        hm = os.environ.get("HYPNOMIX_HOME")
        if hm:
            parents.append(Path(hm).expanduser() / "sessions")
        c = _conf()
        recent = c.get("recent") if isinstance(c.get("recent"), list) else []
        paths = [r.get("path") for r in recent if isinstance(r, dict)] + [c.get("last")]
        for sp in paths:
            if isinstance(sp, str) and sp.strip():
                folders.append(Path(sp).expanduser().parent)
                parents.append(Path(sp).expanduser().parent.parent)
        seen, found = set(), []

        def check(folder):
            key = _source_key(folder)
            if key in seen:
                return
            seen.add(key)
            if _folder_source(folder) != want:
                return
            snaps = _folder_snapshots(folder)
            if snaps:
                found.append({"folder": str(folder), "sessions": snaps})
        for f in folders:
            check(f)
        for par in parents:
            try:
                n = 0
                for child in par.iterdir():
                    n += 1
                    if n > IMPORT_SCAN_CAP:
                        break
                    if not child.name.startswith(".") and child.is_dir():
                        check(child)
            except OSError:
                continue
        found.sort(key=lambda x: -x["sessions"][0]["mtime"])
        return found
    except Exception:
        return []


def import_start(project, out=None, allow_outside=False, mode="full"):
    from hypnomix.project import import_project, stem_import
    mode = stem_import.normalize_mode(mode)
    p = Path(project).expanduser()
    if not p.exists():
        raise ValueError(f"{project}: no such project")
    if import_project.kind_of(p) is None:
        raise ValueError(f"{p.name}: not a project HypnoMix can import (.als, .logicx, .band, .ptx, .dawproject, .rpp, "
                         f".aaf or .mid)")
    target = Path(out).expanduser() if out else import_out(p)
    with IMPORT_LOCK:
        for j in IMPORT_JOBS.values():
            if j["state"] == "running" and time.time() - j["started"] > IMPORT_STUCK:
                j.update(state="failed", error=f"still running after {IMPORT_STUCK // 60} minutes: given up (restart "
                                               f"the app to stop it for good)")
        if any(j["state"] == "running" for j in IMPORT_JOBS.values()):
            raise ValueError("an import is already running: wait for it to finish")
        job = secrets.token_hex(6)
        IMPORT_JOBS[job] = dict(
            job=job, state="running", project=str(p), name=p.name, out=str(target), mode=mode,
            started=time.time(), stage="starting", step=0, total=0,
            detail=f"Starting import of {p.name}…",
        )
        for old in sorted(IMPORT_JOBS, key=lambda k: IMPORT_JOBS[k]["started"])[:-IMPORT_KEEP]:
            IMPORT_JOBS.pop(old, None)

    def _on_progress(stage=None, step=None, total=None, detail=None):
        with IMPORT_LOCK:
            cur = IMPORT_JOBS.get(job)
            if not cur or cur.get("state") != "running":
                return
            if stage is not None:
                cur["stage"] = str(stage)
            if step is not None:
                cur["step"] = int(step)
            if total is not None:
                cur["total"] = int(total)
            if detail is not None:
                cur["detail"] = str(detail)

    def _on_log(*args):
        msg = " ".join(str(a) for a in args if a is not None).strip()
        if msg:
            _on_progress(detail=msg[:200])

    def run():
        try:
            f, rep, summary = import_project.convert(
                p, target, log=_on_log, allow_outside=allow_outside, mode=mode, progress=_on_progress,
            )
            write_import_source(f, p)
            with IMPORT_LOCK:
                cur = IMPORT_JOBS.get(job)
                if cur is not None:
                    cur.update(state="done", session=str(f), report=str(rep), summary=summary, error=None,
                               stage="done", detail="Import complete")
        except SystemExit as e:
            with IMPORT_LOCK:
                cur = IMPORT_JOBS.get(job)                 # a job given up on and dropped from the list since
                if cur and cur["state"] == "running":
                    cur.update(state="failed", error=str(e), stage="failed")
        except Exception as e:                             # never leave the job "running" for ever
            with IMPORT_LOCK:
                cur = IMPORT_JOBS.get(job)
                if cur and cur["state"] == "running":
                    cur.update(state="failed", error=f"{type(e).__name__}: {e}", stage="failed")
    threading.Thread(target=run, name="hypnomix-import", daemon=True).start()
    return dict(job=job, state="running", name=p.name, out=str(target), mode=mode,
                stage="starting", step=0, total=0, detail=f"Starting import of {p.name}…", elapsed_s=0)


def import_status(job):
    with IMPORT_LOCK:
        if not job:
            running_jobs = [v for v in IMPORT_JOBS.values() if v.get("state") == "running"]
            if not running_jobs:
                return dict(state="idle")
            j = dict(running_jobs[-1])
        else:
            raw = IMPORT_JOBS.get(job)
            if raw is None:
                return dict(state="unknown", error="no such import")
            j = dict(raw)
    out = {k: j.get(k) for k in ("job", "state", "name", "out", "session", "summary", "error", "mode", "stage", "step", "total", "detail")}
    started = j.get("started")
    out["elapsed_s"] = max(0, int(time.time() - started)) if started else 0
    step, total = int(j.get("step") or 0), int(j.get("total") or 0)
    if j.get("state") == "done":
        out["pct"] = 100.0
    elif total > 0:
        out["pct"] = round(min(99.0, max(1.0, 100.0 * step / total)), 1)
    else:
        out["pct"] = None
    if j.get("report") and j["state"] == "done":
        try:
            out["report"] = Path(j["report"]).read_text(encoding="utf-8")[:20000]
        except OSError:
            out["report"] = ""
    return out


# ---------------------------------------------------------------- files dropped on the DAW view
# A browser page cannot give the path of a file dropped on it, so the DAW view sends the file here (POST
# /api/daw/upload?name=..., the raw bytes, with the page's token); it is saved in a temp folder and the page then
# asks the engine to import that path (session_import_audio), which copies it into the session's own folder.
from hypnomix.core import audio_convert as _AUDIO_CONVERT

UPLOAD_TYPES = set(_AUDIO_CONVERT.ALL_AUDIO_EXT)
UPLOAD_MAX = 4 << 30              # 4 GB: a long multitrack stem is a few hundred MB
UPLOAD_KEEP = 24 * 3600           # uploads are only needed until the engine has copied them; older ones are removed


UPLOAD_SUB = re.compile(r"(?:tx_)?[0-9a-f]{12}")   # the folders save_upload and the import of an MP3 or M4A make: the only ones it ever removes
UPLOAD_SPARE = 512 << 20          # free space kept beyond the file itself


def upload_dir():
    """Where dropped files wait for the engine: the app's work folder (HYPNOMIX_APP_HOME) / daw-uploads, or
    HYPNOMIX_DAW_UPLOADS."""
    env = os.environ.get("HYPNOMIX_DAW_UPLOADS")
    if env:
        return Path(env).expanduser()
    from hypnomix.app import server
    return server.work() / "daw-uploads"


def tidy_uploads(root=None):
    """Remove the upload folders this app made that are older than UPLOAD_KEEP. Nothing else in the folder is touched,
    whatever HYPNOMIX_DAW_UPLOADS points at."""
    root = root or upload_dir()
    try:
        entries = list(root.iterdir())
    except OSError:
        return
    for old in entries:
        try:
            if (UPLOAD_SUB.fullmatch(old.name) and old.is_dir() and not old.is_symlink()
                    and time.time() - old.stat().st_mtime > UPLOAD_KEEP):
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass


_WIN_RESERVED_STEMS = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
})


def check_upload(name, length):
    """The name an upload is saved as, or ValueError (checked before a byte of it is read)."""
    raw = str(name or "").strip()
    if re.match(r"^[A-Za-z]:(?![\\/])", raw):
        raise ValueError("drop an audio file with a valid filename (drive-relative paths are not allowed)")
    name = raw.replace("\\", "/").rsplit("/", 1)[-1].strip()
    stem_head = name.split(".", 1)[0].rstrip(" ").upper()
    if (
        not name
        or name.startswith(".")
        or len(name) > 255
        or "\x00" in name
        or ":" in name
        or stem_head in _WIN_RESERVED_STEMS
        or Path(name).suffix.lower() not in UPLOAD_TYPES
    ):
        raise ValueError("drop an audio file (wav, aiff, flac, mp3, m4a, aac, ogg, opus, wma, caf, w64)")
    if length <= 0 or length > UPLOAD_MAX:
        raise ValueError("the file is empty or larger than 4 GB" if length else "the file is empty")
    return name


def save_upload(rfile, length, name):
    """Save one dropped audio file (length bytes from rfile) -> {path, name, bytes}. ValueError when refused."""
    name = check_upload(name, length)
    root = upload_dir()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    tidy_uploads(root)                             # what the engine copied long ago
    if shutil.disk_usage(root).free < length + UPLOAD_SPARE:
        raise ValueError("there is not enough free space on this computer for that file")
    sub = root / secrets.token_hex(6)              # its own folder, so the file keeps its name (the track is named after it)
    sub.mkdir(mode=0o700)
    f, left = sub / name, length
    try:
        with open(f, "wb") as out:
            while left > 0:
                chunk = rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                out.write(chunk)
                left -= len(chunk)
        if left:
            raise ValueError("the upload was cut short")
    except BaseException:                          # cut short, stalled, disk full: no half file is left behind
        shutil.rmtree(sub, ignore_errors=True)
        raise
    if _AUDIO_CONVERT.needs_transcode(f):
        try:
            wav_f = _AUDIO_CONVERT.transcode_to_wav(f, sub, bit_depth=24)
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
            f = wav_f
            name = wav_f.name
        except RuntimeError as e:
            shutil.rmtree(sub, ignore_errors=True)
            raise ValueError(str(e)) from e
    meta = {"path": str(f), "name": name, "bytes": length}
    try:
        import soundfile as _sf
        _info = _sf.info(str(f))
        if _info.samplerate:
            meta["sample_rate"] = int(_info.samplerate)
            meta["duration_s"] = round(float(_info.frames) / float(_info.samplerate), 4)
            meta["channels"] = int(_info.channels)
    except Exception:
        pass
    return meta


class _Repeated(ValueError):
    pass


def _no_repeats(pairs):
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise _Repeated(k)
        seen[k] = v
    return seen


def _no_constant(name):
    raise ValueError(f"{name} is not JSON")


def _finite(text):
    """A number too big for a double (1e999) is read as infinity, and written out again it would not be JSON."""
    value = float(text)
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"{text} is not a finite number")
    return value


def parse_rpc(raw):
    """A body for POST /mcp -> (the message, "") or (None, why it is refused). Strict, so what the app checks is what the
    engine gets: UTF-8 only (no BOM, no UTF-16), no NaN / Infinity, and no name given twice in one object at any depth
    (Python keeps the last of a repeated name and the engine's parser the first: {"name": "a", "name": "b"} would be
    checked as one tool and run as another), and no number too big to write back as JSON (1e999). The proxy sends
    json.dumps of this message, never the bytes it came as."""
    try:
        text = (raw or b"").decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw or "")
    except UnicodeDecodeError:
        return None, "bad request: the body is not UTF-8 JSON"
    if text.startswith("\ufeff"):
        return None, "bad request: the body is not JSON"
    try:
        msg = json.loads(text, object_pairs_hook=_no_repeats, parse_constant=_no_constant, parse_float=_finite)
    except _Repeated:
        return None, "bad request: repeated name in the message"
    except ValueError:
        return None, "bad request: the body is not JSON"
    why = check_rpc(msg)
    return (None, why) if why else (msg, "")


def check_rpc(raw):
    """Why a body for POST /mcp is refused, or "" when it is a JSON-RPC message (or a batch) the engine may get:
    each one an object with "jsonrpc": "2.0" and a method name; tools/call with a tool name and object arguments.
    raw is the body's bytes or an already parsed message (parse_rpc)."""
    if raw is not None and not isinstance(raw, (bytes, bytearray, str)):
        msg = raw
    else:
        try:
            msg = json.loads(raw or b"")
        except ValueError:
            return "bad request: the body is not JSON"
    msgs = msg if isinstance(msg, list) else [msg]
    if not msgs or len(msgs) > 50:
        return "bad request: send one JSON-RPC message (or a batch of at most 50)"
    for m in msgs:
        if not isinstance(m, dict) or m.get("jsonrpc") != "2.0" or not isinstance(m.get("method"), str) \
                or not re.fullmatch(r"[\w./-]{1,64}", m["method"]):
            return "bad request: each message needs \"jsonrpc\": \"2.0\" and a method name"
        if "params" in m and not isinstance(m["params"], (dict, list)):
            return "bad request: params must be an object"
        if m["method"] == "tools/call":
            pr = m.get("params") if isinstance(m.get("params"), dict) else {}
            # the engine's newer tools have a slash in their names (region/rename, scene/rename)
            if not isinstance(pr.get("name"), str) or not re.fullmatch(r"\w[\w./-]{0,63}", pr["name"]):
                return "bad request: tools/call needs the tool's name"
            if not isinstance(pr.get("arguments", {}), dict):
                return "bad request: a tool's arguments are an object"
            if pr["name"].replace("/", "_") in APP_ONLY_TOOLS:
                return f"bad request: {pr['name']} is the app's own (the meter stream is at /api/daw/meters)"
    return ""


def rpc_timeout(raw):
    """Import blocks until every file is copied: give it minutes, not the usual seconds. A clip put into a cue slot
    (cue_set_clip) is copied and loaded before the engine answers: up to a minute and a half. The tools in SLOW_TOOLS
    get a little longer than the engine's own 30 s wait; pure read-only polls in FAST_RPC_TOOLS get FAST_RPC_TIMEOUT
    (4.5 s) so dead-engine browser polls unblock promptly; transport, launch, arm, and other calls keep RPC_TIMEOUT
    (8.0 s) so 5 s engine stop waits succeed cleanly."""
    raw = raw or b""
    if isinstance(raw, (dict, list)):
        msgs = raw
    else:
        if isinstance(raw, (bytes, bytearray)) and b"session_import_audio" in raw:
            return 600.0
        if isinstance(raw, str) and "session_import_audio" in raw:
            return 600.0
        try:
            msgs = json.loads(raw)
        except (ValueError, TypeError):
            msgs = None
    wait = RPC_TIMEOUT
    msg_list = msgs if isinstance(msgs, list) else ([msgs] if isinstance(msgs, dict) else [])
    tool_names = []
    all_fast_tools = bool(msg_list)
    for m in msg_list:
        pr = m.get("params") if isinstance(m, dict) else None
        name = pr.get("name") if isinstance(pr, dict) else None
        if isinstance(name, str):
            norm = name.replace("/", "_")
            if norm == "session_import_audio":
                return 600.0
            if norm == "cue_set_clip":
                wait = max(wait, 90.0)
                all_fast_tools = False
            tool_names.append(norm)
            wait = max(wait, SLOW_TOOLS.get(norm, RPC_TIMEOUT))
            if norm not in FAST_RPC_TOOLS:
                all_fast_tools = False
        else:
            all_fast_tools = False
    if (isinstance(raw, (bytes, bytearray)) and b"cue_set_clip" in raw) or (isinstance(raw, str) and "cue_set_clip" in raw):
        wait = max(wait, 90.0)
        all_fast_tools = False
    if all_fast_tools and tool_names and wait == RPC_TIMEOUT:
        return FAST_RPC_TIMEOUT
    return wait


def start_for_app(session=None):
    """`hypnomix app --daw`: start (or attach to) the engine in the background, so the page opens at once."""
    STATE["daw"] = True
    def run():
        try:
            tidy_uploads()                             # what an earlier run left
        except Exception:
            pass
        if _PAUSED_FOR_M4L:
            return
        if session is not None:
            try:
                ENGINE.start(session=session)
            except ValueError as e:                    # a --session that is not a session: say so in the DAW view
                with ENGINE.lock:
                    ENGINE.state, ENGINE.error = "failed", str(e)
    threading.Thread(target=run, daemon=True).start()
