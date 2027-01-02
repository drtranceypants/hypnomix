#!/usr/bin/env python3
"""The HypnoMix app: the whole first pass in a window, no terminal and no AI needed.

  hypnomix app                 start it and open it in your browser (http://127.0.0.1:8791)
  hypnomix app --no-open       just start it (the Mac app and the Max for Live device use this)

What you can do in it:
  first pass    choose a Live set, REAPER project, HypnoDAW session (or a folder of recordings from any DAW), optionally a bounce of the mix and
                the key; it runs every check, builds the before / after clips and shows the review
  review        the fixes you can hear first, each with one player and A / B buttons, and Approve / Skip / Change with the mouse or
                the keyboard (j k a s c b space [ ] ?); decisions are saved as you act, a card at a time; the clips you played are
                remembered; "Approve all low" and "the N like this" list what they would record before they record it.
                A long review (over 150 cards) shows each group's full count and builds its cards a hundred at a time:
                as you scroll to the end of an open group, with its "Show" button, or as the keys reach them
  apply        says what it will do (including any on-by-default steps), writes only what you approved into ONE new
                file next to the original (.als, .rpp or .ardour), then shows what was applied, what was not and why
  preferences   the questions asked once: targets, protected tracks, what is deliberate
  tools         run any HypnoMix command with a form, and read its report
  store         free and open-source plug-ins, synths, instruments, drum kits and sample packs: search, install,
                update, uninstall (hypnomix/store/; nothing from a download is run, installer packages open for you)
  wiki          lessons, how-to guides, every command and the FAQ, offline and searchable: the same articles as the
                website's /wiki/ (source: hypnomix/app/wiki/articles/; Edit and Publish in a git checkout)
  assistant     chat with an AI (your own key: Claude, OpenAI, Gemini, OpenRouter, Groq, Mistral, or a free model
                in Ollama on this computer) that runs HypnoMix for you; anything that writes a set waits for your
                click. Included in the installers; from source, run
                `uv pip install -e ".[assistant]"` in the HypnoMix folder
  DAW mode      `hypnomix app --daw`: HypnoDAW's window (Arrangement, Session, Mixer, Review, the
                Assistant) on the HypnoDAW engine, which the app starts, watches and stops (hypnomix/app/daw.py);
                the browser reaches the engine only through this server (POST /mcp, and the meter stream's
                WebSocket at /api/daw/meters, relayed by hypnomix/app/daw_meters.py)
  Live          with the Max for Live device (`hypnomix device`) loaded in your set, "Show in Live" jumps Live
                to the finding: the track is selected, the playhead and the loop brace move to the spot, and
                the clip opens. The device also steps through the open questions from inside Live.

  Studio Link   off unless the owner turns it on: a second, separate server lets a paired phone or tablet play, stop and
                mix the open session (hypnomix/app/studio_link.py; switch and pairing code at /studio-link)

It is a small web server on this computer only (127.0.0.1). Nothing is sent anywhere: a bug in the app writes a crash
record on this computer (<HypnoMix home>/crashes), the page offers it quietly, and "Report a problem" shows exactly what a
report would say; copying it, saving it or opening the issue page is always the person's own click. Songs you scan are kept
in ~/Documents/Hypnomix (change with --home or HYPNOMIX_APP_HOME). Everything it does is a HypnoMix command
you could also type; the log shows each one (a long command's log keeps its newest 4,000 lines and says how many
older ones it left out).

Shared computers (see hypnomix/app/access.py for the full threat model and route list):
  Another OS user on the same machine can reach 127.0.0.1. The access token is never placed in a URL, query string,
  or command line, and is saved in an owner-only file (~/.hypnomix/app-token, mode 0600 / owner-only ACL on Windows).
  Browser tabs authenticate with an HttpOnly SameSite=Strict session cookie (including the /api/daw/meters WebSocket).
  Turn on `access.ask_code` in Preferences ("Ask for a code when another person on this computer opens HypnoMix") so
  unauthenticated browsers see an unlock screen and every data route (GET and POST) refuses requests without the token
  or session cookie.
"""
import argparse, errno, gzip, hashlib, json, math, os, re, secrets, select, shlex, shutil, signal, socket, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from hypnomix.core.serve import LocalServer

TOKEN = secrets.token_urlsafe(18)
LOCK = threading.Lock()
JOB = {"id": 0, "status": "idle", "log": [], "title": "", "kind": "", "dir": "", "step": "", "stopped": False,
       "files": [], "reason": "", "out": "", "t0": 0.0, "step_at": 0.0, "walls": {}, "expect": 0, "prior": {},
       "dropped": 0}                   # dropped: how many of the oldest lines were let go (the log keeps the newest LOG_KEEP)
LOG_KEEP, LOG_CUT = 4000, 1000         # past LOG_KEEP lines the oldest LOG_CUT go
LOG_LOCK = threading.Lock()            # the trim and a reader's slice of the log happen one at a time
LIVE = {"seq": 0, "cmd": None, "seen": 0.0, "dir": "", "cursor": -1}
PROBE = {"hub": None, "error": ""}    # the probe hub (UDP from HypnomixProbe devices in Live)
_LIVE_TRANSPORT_TTL = 10.0
_LIVE_TRANSPORT_LOCK = threading.Lock()
_LIVE_TRANSPORT_CACHE = {"ts": 0.0, "transport": "", "port": 0, "refreshing": False}


def _probe_live_transport():
    """Check whether LiveOSCQuery is answering on loopback with a short timeout."""
    try:
        from hypnomix.live import oscquery as OQ
        if OQ.detect_live_transport(timeout=0.12) == "oscquery":
            return "oscquery", int(getattr(OQ, "DEFAULT_HTTP_PORT", 7120))
    except Exception:
        pass
    return "", 0


def _refresh_live_transport_bg():
    try:
        tr, port = _probe_live_transport()
    except Exception:
        tr, port = "", 0
    with _LIVE_TRANSPORT_LOCK:
        _LIVE_TRANSPORT_CACHE.update(ts=time.monotonic(), transport=tr, port=port, refreshing=False)


def live_transport_status(live_device=False, *, sync=False):
    """Return cached (live_transport, live_port) without stalling /api/state (TTL 10 s).

    Returns ('oscquery', 7120) when LiveOSCQuery is answering, ('abletonosc', 11000)
    when the Live device is active without LiveOSCQuery, or ('', 0) otherwise.
    """
    now = time.monotonic()
    start_bg = False
    with _LIVE_TRANSPORT_LOCK:
        stale = (_LIVE_TRANSPORT_CACHE["ts"] == 0.0) or (now - _LIVE_TRANSPORT_CACHE["ts"] >= _LIVE_TRANSPORT_TTL)
        if stale and not sync and not _LIVE_TRANSPORT_CACHE["refreshing"]:
            _LIVE_TRANSPORT_CACHE["refreshing"] = True
            start_bg = True
        tr = _LIVE_TRANSPORT_CACHE["transport"]
        port = _LIVE_TRANSPORT_CACHE["port"]
    if sync:
        tr, port = _probe_live_transport()
        with _LIVE_TRANSPORT_LOCK:
            _LIVE_TRANSPORT_CACHE.update(ts=time.monotonic(), transport=tr, port=port, refreshing=False)
    elif start_bg:
        t = threading.Thread(target=_refresh_live_transport_bg, daemon=True, name="live-transport-probe")
        t.start()
        t.join(timeout=0.02)
        with _LIVE_TRANSPORT_LOCK:
            tr = _LIVE_TRANSPORT_CACHE["transport"]
            port = _LIVE_TRANSPORT_CACHE["port"]
    if tr == "oscquery":
        return "oscquery", int(port or 7120)
    if live_device:
        return "abletonosc", 11000
    return "", 0
AB = {"id": "", "state": "A", "since": 0.0, "last": 0.0, "match": True, "acc": {}, "skip": 0.6}
MAX_BODY = 1_000_000                   # the largest request body taken (the biggest real one is a few kilobytes)
# Remix Mode sends its whole build back to be rendered (the notes of every new part): a 248-bar song is about
# 1.4 MB, the longest one Remix lays out (1024 bars) about 6 MB. Only that route takes more than MAX_BODY.
MAX_REMIX_BODY = 16_000_000
LARGE_BODY_PATHS = frozenset({"/api/daw/remix/render_stems"})
AMP_MAX_BODY = 25 * 1024 * 1024          # Amp & Tone Studio files (a .nam capture, a cabinet IR, a reference clip) come inside the JSON
AMP_FILE_ROUTES = frozenset("/api/daw/amp-modeler/" + p for p in ("import-nam", "import-ir", "tone-match"))


def body_limit(path: str) -> int:
    """The largest request body taken on this path."""
    if path in AMP_FILE_ROUTES:
        return AMP_MAX_BODY
    return MAX_REMIX_BODY if path in LARGE_BODY_PATHS else MAX_BODY


COLLAB_GUEST_RE = re.compile(r"/api/daw/collab/sessions/[A-Za-z0-9_-]{1,64}/(?:presence|comments|takes)")   # a bandmate's own routes
COLLAB_TAKE_RE = re.compile(r"/api/daw/collab/sessions/[A-Za-z0-9_-]{1,64}/takes")
WAV_TYPES = ("audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave")
IDLE_SECONDS = 60                      # a connection that sends nothing for this long is closed (nothing here streams)
READ_SECONDS = 30                      # once a request starts, all of it (head and body) must arrive within this, however slowly it drips
HIDDEN = {"app", "install", "store"}   # not offered in the Tools tab (install asks questions; app is this; store has its own tab)


def work():
    p = Path(os.environ.get("HYPNOMIX_APP_HOME", "~/Documents/Hypnomix")).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


_WIN_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL"} | {f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10)})


def safe(name):
    s = re.sub(r'[\\/:*?"<>|]', "-", name).strip().rstrip(" .") or "song"
    if s.split(".", 1)[0].upper() in _WIN_RESERVED:
        s = f"song-{s}"
    return s


def _windows():
    return os.name == "nt"


def split_options(text):
    """The words of the options box of a tool form. POSIX rules everywhere except Windows, where a backslash is part
    of a path and not an escape: there only double quotes group words and they are not kept ("C:\\My Song\\x.als"
    is one word, C:\\My Song\\x.als). An unclosed quote raises ValueError, as shlex does."""
    if not _windows():
        return shlex.split(text)
    if text.count('"') % 2:
        raise ValueError("No closing quotation")
    return [w.replace('"', "") for w in re.findall(r'(?:[^\s"]|"[^"]*")+', text)]


def need(body, *keys):
    """The request must carry each of these as non-empty text: or a plain sentence (a 400), never a Python KeyError."""
    for k in keys:
        v = body.get(k)
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"this request needs \"{k}\" (text), and it was missing or empty")
    return [body[k] for k in keys] if len(keys) > 1 else body[keys[0]]


NAME_TOO_LONG = "a name in this request is longer than this computer's file system allows; nothing was changed"


def name_too_long(e):
    """Is this OSError a file or folder name that is too long (ENAMETOOLONG; Windows says 206 or 3 for a path past its limit)?"""
    return getattr(e, "errno", None) == errno.ENAMETOOLONG or getattr(e, "winerror", None) == 206


def long_name(*values):
    """A name in the request that no file system holds (a part of a path over 255 characters): the same plain sentence on every
    system, before the system's own answer (Windows reports such a name as "not found", not as too long)."""
    for v in values:
        if isinstance(v, str) and any(len(part) > 255 for part in re.split(r"[\\/]", v)):
            raise ValueError(NAME_TOO_LONG)


WRONG_KIND = "one of the fields in this request is the wrong kind (for example a list or a number where text belongs); nothing was changed"


def whole(v, what, lo=None, hi=None):
    """A whole number from a request or a query, or a plain sentence."""
    try:
        if isinstance(v, bool) or (isinstance(v, float) and v != int(v)):
            raise ValueError
        n = int(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a whole number")
    if (lo is not None and n < lo) or (hi is not None and n > hi):
        if hi is None:
            raise ValueError(f"{what} must be a whole number, {lo} or more")
        if lo is None:
            raise ValueError(f"{what} must be a whole number, {hi} or less")
        raise ValueError(f"{what} must be a whole number between {lo} and {hi}")
    return n


# ---------------------------------------------------------------- jobs
def cli_env():
    """The environment for a command the app starts: it runs THIS copy of HypnoMix. The app's own commands run from
    the work folder, where a relative PYTHONPATH (`PYTHONPATH=.` in a checkout) would find another HypnoMix, or
    none: the folder this app's own HypnoMix came from goes first, and every other entry is made absolute."""
    env = dict(os.environ)
    root = str(Path(__file__).resolve().parents[2])
    rest = [str(Path(x).resolve()) for x in env.get("PYTHONPATH", "").split(os.pathsep) if x]
    env["PYTHONPATH"] = os.pathsep.join([root] + [x for x in rest if x != root])
    env["PYTHONIOENCODING"] = "utf-8"            # a command's report is read back as UTF-8 (a pipe on Windows is cp1252 otherwise)
    env["PYTHONUTF8"] = "1"
    env.setdefault("NUMBA_CACHE_DIR", str(Path(os.environ.get("HYPNOMIX_HOME", "~/.hypnomix")).expanduser() / "numba"))   # librosa's compiled code is kept between commands: the first run compiles for 15 s or more, later ones load it
    return env


def popen_job(argv, low=False):
    """A command of its own: in its own process group (POSIX session / Windows process group), so Stop can end
    the command and everything it started. low: at a low priority, it and what it starts (never this app itself)."""
    kw = dict(cwd=str(work()), text=True, encoding="utf-8", errors="replace", stdout=subprocess.PIPE,
              stderr=subprocess.STDOUT, env=cli_env())
    if os.name == "nt":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0) \
            | (getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) if low else 0)
    else:
        kw["start_new_session"] = True
    p = subprocess.Popen([sys.executable, "-u", "-m", "hypnomix.cli", *argv], **kw)
    if low and os.name != "nt":
        try:
            os.setpriority(os.PRIO_PROCESS, p.pid, 10)     # what it starts later inherits this
        except OSError:
            pass
    return p


def kill_tree(p, wait=3.0):
    """End a job's command and every process it started (a scan starts renderers, a fix starts the tools)."""
    if p is None:
        return
    if os.name == "nt":
        from hypnomix.core import tools
        try:                                                   # a hung taskkill never holds Stop (or the app's quit) forever
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, stdin=subprocess.DEVNULL,
                           timeout=15, **tools.no_window_kwargs())
        except (OSError, subprocess.SubprocessError):
            try:
                p.kill()
            except OSError:
                pass
        return
    try:
        os.killpg(p.pid, signal.SIGTERM)                       # the group was started by popen_job: its id is the child's
    except (ProcessLookupError, PermissionError, OSError):
        return

    def hard():
        time.sleep(wait)
        try:
            os.killpg(p.pid, signal.SIGKILL)                   # whatever ignored the polite request
        except (ProcessLookupError, PermissionError, OSError):
            pass
    threading.Thread(target=hard, daemon=True).start()


def stop_job():
    """Stop the running job: everything it started, and the temporary sets a stopped fix leaves behind."""
    if JOB["status"] != "running":
        return False
    JOB["stopped"] = True
    kill_tree(JOB.get("proc"))
    return True


def stop_stem_splits():
    """Closing the app in the middle of a stem split leaves no half files, and a queue of clips can go on next time."""
    if "hypnomix.app.daw_stems" in sys.modules:
        from hypnomix.app import daw_stem_batch
        daw_stem_batch.shutdown()


def fix_leftovers(scan_d, started):
    """Remove the temporary "(fix step N)" sets a stopped fix left behind (only ones made by that run)."""
    removed = []
    try:
        meta = json.loads((Path(scan_d) / "findings.json").read_text(encoding="utf-8"))
        src = Path(meta.get("set") or "")
        rx = re.compile(re.escape(src.stem) + r" \(fix step \d+(?:\.\d+)?\)(?: full)?\.als$")
        dirs = []
        if src.name:
            dirs.append(src.parent)
        fixed_d = Path(scan_d) / "fixed"
        if fixed_d.is_dir() and (not dirs or fixed_d.resolve() != dirs[0].resolve()):
            dirs.append(fixed_d)
        for d in dirs:
            if not d.is_dir():
                continue
            for f in d.iterdir():
                if rx.match(f.name) and f.is_file() and f.stat().st_mtime >= started - 2:
                    f.unlink()
                    removed.append(f.name)
    except (OSError, ValueError):
        pass
    return removed


def listing(dirs):
    """{path: mtime} of the files directly inside each folder (what a job may create)."""
    out = {}
    for d in dirs:
        try:
            for f in Path(d).iterdir():
                if f.is_file() and not f.name.startswith("."):
                    out[str(f)] = f.stat().st_mtime
        except OSError:
            pass
    return out


def app_words(text):
    """A command's sentence in the page's words: `fix` tells a command line to pass --key, and the page has a box for it."""
    t = str(text or "")
    t = t.replace('confirm the key with the person, then pass --key "<key>" or --key sections after answering its questions',
                  'type the song\'s key in the "Confirmed key" box on the review page (open the review again), then apply again')
    t = t.replace('confirm the key with the person, then pass --key "<key>"', 'type the song\'s key in the "Confirmed key" box on the review page (open the review again), then apply again')
    t = t.replace('re-scan or pass --key "<key>"', 're-scan, or type the key in the "Confirmed key" box on the review page')
    t = t.replace('--key "<key>"', 'the key in the "Confirmed key" box on the review page')
    return re.sub(r"\(the scan estimated (?:None|none|)\)", "(the scan found no estimate)", t)


def ab_title(d):
    """What the A/B build is called, in the words of the DAW the scan is of."""
    try:
        data = inspect_scan(d)["data"] or {}
        kind = source_kind(data.get("set", ""), (read_scan_json(d) or {}).get("mode", ""))
    except Exception:
        kind = ""
    return {"als": "A/B set for Live", "rpp": "A/B project for REAPER"}.get(kind, "A/B build")


def job_reason(log):
    """Why a job stopped, in the command's own words: the FAILED list `fix` prints, else the lines a report marks with a
    cross (`doctor`), else the last lines it said."""
    lines = [x for x in log if x.strip()]
    while lines and re.match(r"^\(.*: exit code \d+\)$", lines[-1].strip()):
        lines.pop()
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip().startswith("FAILED (not done)"):
            items = []
            for x in lines[i + 1:]:
                if not x.startswith("- "):
                    break
                items.append(x[2:].strip())
            if items:
                return "; ".join(items)[:600]
    cmd = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].startswith("$ hypnomix")), -1)
    crossed = [re.sub(r"\s{2,}", ": ", x.strip()[1:].strip()) for x in lines[cmd + 1:] if x.strip().startswith("✗ ")]   # a report's own "this one failed" lines
    if crossed:
        return "; ".join(crossed)[:600]
    tail = []
    for x in reversed(lines):
        if x.startswith("$ hypnomix"):
            break
        tail.append(x.strip())
        if len(tail) >= 3:
            break
    return " ".join(reversed(tail))[:600]


def log_since(since):
    """(total, lines, skipped) for a page that has the first `since` lines of the job's output: `total` counts every line the
    job has printed (also those let go), `lines` are the ones the page lacks, and `skipped` is how many of those were let go
    before it asked (the page says so). Lines are only ever let go from the front, so the newest ones always arrive."""
    with LOG_LOCK:
        dropped, log = JOB.get("dropped", 0), JOB["log"]
        return dropped + len(log), log[max(0, since - dropped):], max(0, dropped - since)


def run_job(kind, title, steps, sdir="", watch=()):
    """steps: [(label, argv, must_succeed)]; argv may also be a function (called in the job; it may return more steps
    to run next). One job at a time. `watch`: folders whose new or changed files are listed when the job ends."""
    with LOCK:
        if JOB["status"] == "running":
            raise RuntimeError("something is already running: wait for it to finish")
        JOB.update(id=JOB["id"] + 1, status="running", log=[], title=title, kind=kind, dir=str(sdir), step="",
                   stopped=False, files=[], reason="", out="", t0=time.time(), step_at=time.time(), walls={}, expect=0, prior={}, dropped=0)
        JOB.pop("proc", None)
    started = time.time()
    before = listing(watch)

    def go():
        ok = True
        queue = list(steps)
        while queue:
            label, act, must = queue.pop(0)
            if JOB["stopped"]:
                break
            JOB["step"] = label
            JOB["step_at"] = time.time()
            if callable(act):
                try:
                    more = act()
                    queue[0:0] = more or []
                except (Exception, SystemExit) as e:    # a step of our own that could not be done (a sys.exit in it too: never a job stuck "running")
                    why = f"exit code {e.code}" if isinstance(e, SystemExit) else e
                    JOB["log"].append(f"{label}: could not be done ({why})")
                    if must:
                        ok = False
                        break
                JOB["walls"][label] = time.time() - JOB["step_at"]
                continue
            JOB["log"].append(f"$ hypnomix {' '.join(shlex.quote(a) for a in act)}")
            p = None
            try:
                p = popen_job(act)
                JOB["proc"] = p
                for line in p.stdout:
                    JOB["log"].append(line.rstrip("\n"))
                    if len(JOB["log"]) > LOG_KEEP:
                        with LOG_LOCK:                  # the page counts lines from the first one ever printed: say how many have gone
                            del JOB["log"][:LOG_CUT]
                            JOB["dropped"] += LOG_CUT
                code = p.wait()
            except Exception as e:                      # the interpreter could not start the command, or its output could not be read
                if p is not None:                       # never leave the command running with nobody reading its output
                    kill_tree(p)
                    try:
                        p.wait(timeout=5)
                    except Exception:
                        pass
                JOB["log"].append(f"could not run: {e}")
                code = 1
            JOB["walls"][label] = time.time() - JOB["step_at"]
            if code != 0:
                JOB["log"].append(f"({label}: exit code {code})")
                if must:
                    ok = False
                    break
        if JOB["stopped"]:
            ok = False
            JOB["log"].append("Stopped by you.")
            if kind == "fix" and sdir:
                for n in fix_leftovers(sdir, started):
                    JOB["log"].append(f"removed the temporary set it left behind: {n}")
        JOB.pop("proc", None)
        after = listing(watch)
        JOB["files"] = sorted(f for f, m in after.items() if before.get(f) != m)
        JOB["reason"] = "" if ok else ("Stopped by you." if JOB["stopped"] else (app_words if kind == "fix" else str)(job_reason(JOB["log"])))
        return "done" if ok else "failed"

    def guarded():
        import types
        from hypnomix.app import reporting as RP
        final_status = None
        try:
            final_status = go()
        except (Exception, SystemExit) as e:            # a bug in the job's own thread: a crash record, and the job ends as failed
            final_status = "failed"
            try:
                RP.job_crash(sys.modules[__name__], kind, e)
            except Exception:
                pass
        finally:
            if final_status is None:                    # whatever happened, the job ends: a job left "running" would block every later one
                JOB.pop("proc", None)
                JOB["reason"] = JOB.get("reason") or "the job stopped unexpectedly"
                final_status = "failed"
            try:
                RP.job_ended(types.SimpleNamespace(JOB={**JOB, "status": final_status}, LOG_LOCK=LOG_LOCK))
            except Exception:
                pass
            JOB["status"] = final_status

    threading.Thread(target=guarded, daemon=True).start()
    return JOB["id"]


# ---------------------------------------------------------------- scans and reviews
SET_KINDS = {".als": "als", ".rpp": "rpp", ".ardour": "ardour"}
SUFFIX = {"als": ".als", "rpp": ".rpp", "ardour": ".ardour", "folder": ""}
NO_UNDO = {"rpp": "REAPER projects", "ardour": "HypnoDAW sessions", "folder": "folders of recordings"}


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def read_scan_json(d):
    """scan.json of a scan folder: if it was cut off by a crash, the previous copy (scan.json.bak); {} if there is neither."""
    from hypnomix.core import atomic
    meta = atomic.load_json(Path(d) / "scan.json", {}, warn=False)
    return meta if isinstance(meta, dict) else {}


def when_of(p):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(Path(p).stat().st_mtime))


def source_kind(source, mode=""):
    """What a scan is of: 'als' (a Live set), 'rpp' (REAPER), 'ardour' (HypnoDAW) or 'folder' (recordings from any DAW)."""
    m = {"set": "als", "reaper": "rpp", "ardour": "ardour", "folder": "folder", "file": "folder"}.get(mode or "")
    return m or SET_KINDS.get(Path(str(source)).suffix.lower(), "folder")


def norm_decisions(dec):
    """decisions.json entries as {decision, note, ...}: an older file kept plain strings."""
    return {k: (v if isinstance(v, dict) else {"decision": str(v)}) for k, v in dec.items()} if isinstance(dec, dict) else {}


def inspect_scan(d):
    """A scan folder as it is, without raising: {data, dec, damage}. A file that cannot be read is reported, not hidden."""
    d = Path(d)
    out = dict(data=None, dec={}, damage=None)
    try:
        data = json.loads((d / "findings.json").read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
            raise ValueError("not a list of findings")
        out["data"] = data
    except (OSError, ValueError) as e:
        out["damage"] = dict(file="findings.json", backup=False, message=f"the scan's findings file cannot be read ({e})")
        return out
    p = d / "decisions.json"
    if p.exists():
        try:
            dec = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(dec, dict):
                raise ValueError("not a list of decisions")
            out["dec"] = norm_decisions(dec)
        except (OSError, ValueError) as e:
            bak = read_json(d / "decisions.json.bak")
            out["damage"] = dict(file="decisions.json", backup=isinstance(bak, dict), size=p.stat().st_size, when=when_of(p),
                                 backup_when=when_of(d / "decisions.json.bak") if isinstance(bak, dict) else "",
                                 message=f"this song's decisions file is damaged ({e})")
    return out


def stale_info(data, meta):
    """The source is a file saved after the scan was made (fix would refuse it), from scan.json's recorded modification time."""
    src = Path(str((data or {}).get("set") or meta.get("set") or ""))
    kind = source_kind(src, meta.get("mode", ""))
    if not src.name or kind == "folder":
        return None
    try:
        now = src.stat().st_mtime
    except OSError:
        return dict(missing=True, newer=False)
    was = meta.get("set_mtime")
    return dict(missing=False, newer=bool(was and now > was + 1), was=was, now=now)


def default_on(findings, dec):
    return [f for f in findings if f.get("default") == "approve" and f.get("applies") not in ("info", "answer") and f["id"] not in dec]


def stamp(*paths):
    """What a cache is keyed on: the modification time and size of each file (None for a file that is not there)."""
    out = []
    for p in paths:
        try:
            st = Path(p).stat()
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


_SCAN_CACHE = {}          # scan folder -> (stamp of its files, what was worked out from them)


def wrote_files(d):
    """The files the apply runs of a scan folder wrote, from its history: a run that wrote nothing (it stopped, or every item
    was left alone) still appends to fix-log.md, so the log alone does not say that anything was applied."""
    h = read_json(Path(d) / "history" / "history.json", {}) or {}
    return [str(v["output"]) for v in (h.get("versions") or []) if isinstance(v, dict) and v.get("output")]


def was_applied(d, wrote):
    """True when an apply run of this scan made a file that is still there: the new project, or a repaired copy in its fixed folder."""
    if any(Path(p).exists() for p in wrote):
        return True
    try:
        return any(x.is_file() for x in (Path(d) / "fixed").rglob("*"))
    except OSError:
        return False


def scan_summary(d):
    """What the Songs list needs from one scan folder, read again only when findings.json, decisions.json, scan.json or
    fix-log.md changed: the page asks every second, and each ask used to parse every scan's results."""
    d = Path(d)
    key = stamp(d / "findings.json", d / "decisions.json", d / "decisions.json.bak", d / "scan.json", d / "fix-log.md",
                d / "history" / "history.json")
    hit = _SCAN_CACHE.get(str(d))
    if hit and hit[0] == key:
        return hit[1]
    f = d / "findings.json"
    meta = read_scan_json(d)
    ins = inspect_scan(d) if f.exists() else dict(data=None, dec={}, damage=None)
    data = ins["data"] or {}
    source = data.get("set") or meta.get("set") or ""
    kind = source_kind(source, meta.get("mode", ""))
    all_act = [x for x in data.get("findings", []) if isinstance(x, dict) and x.get("applies") not in ("info", "answer")]
    act = [x for x in all_act if (x.get("applies_here") or applies_here(kind, x)) != "manual"]   # as the review bar counts
    by_hand = len(all_act) - len(act)
    dec = ins["dec"]
    row = dict(source=source, kind=kind, findings=len(act), by_hand=by_hand,
               source_name=(Path(source).name if kind == "folder" else Path(source).stem) if source else d.name,
               parent=str(Path(source).parent) if source else "",
               decided=sum(1 for x in act if x["id"] in dec),
               approved=sum(1 for x in act if dec.get(x["id"], {}).get("decision") == "approve"),
               on_default=len(default_on(act, dec)),
               when=when_of(f if f.exists() else d), wrote=wrote_files(d),
               damaged=(ins["damage"] or {}).get("file", ""), can_restore=bool((ins["damage"] or {}).get("backup")),
               incomplete=not f.exists(), meta=meta, data_set=data.get("set"))
    _SCAN_CACHE[str(d)] = (key, row)
    return row


def scans():
    out = []
    root = work() / "scan"
    if not root.is_dir():
        return out
    seen = set()
    for d in sorted(root.iterdir(), key=lambda p: -p.stat().st_mtime):
        if not d.is_dir():
            continue
        c = scan_summary(d)
        if c["incomplete"] and not c["meta"]:
            continue                                    # not a scan folder at all
        seen.add(str(d))
        source, meta = c["source"], c["meta"]
        st = stale_info({"set": c["data_set"]}, meta)       # the song itself is looked at every time: it may have been saved
        row = dict(dir=str(d), name=d.name, source=source, kind=c["kind"], findings=c["findings"], by_hand=c["by_hand"],
                   source_name=c["source_name"],
                   parent=c["parent"], decided=c["decided"], approved=c["approved"], on_default=c["on_default"], when=c["when"],
                   applied=was_applied(d, c["wrote"]), damaged=c["damaged"], can_restore=c["can_restore"], incomplete=c["incomplete"],
                   running=JOB["status"] == "running" and JOB["dir"] == str(d),
                   stale=bool(st and st.get("newer")), source_missing=bool(st and st.get("missing")),
                   can_rescan=bool(source) and Path(source).exists())
        out.append(row)
    for k in [k for k in _SCAN_CACHE if k not in seen]:
        _SCAN_CACHE.pop(k, None)                        # a scan folder that is gone
    names = {}
    for r in out:
        names.setdefault(r["source_name"].lower(), set()).add(r["source"])
    for r in out:
        r["same_name"] = len(names[r["source_name"].lower()]) > 1      # the card then says which folder the song is in
    return out


_HELP = {}
_HELP_LOCK = threading.Lock()
HELP_TIMEOUT = 60                # seconds a `hypnomix CMD -h` may take (a cold start on an old laptop is well under this)
FAVICON_SVG = b'<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg"><path d="M32.0 20.6L34.1 20.7L36.1 21.1L38.1 21.7L39.9 23.0L41.3 24.6L43.0 26.1L43.9 28.1L44.0 30.4L44.8 32.6L44.7 34.9L43.4 36.9L42.9 39.2L41.9 41.4L39.6 42.4" fill="none" stroke="#8e3f3f" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M39.6 42.4L37.8 44.0L35.8 45.7L33.2 45.3L30.8 45.5L28.1 46.1L25.9 44.6L23.9 43.2L21.2 42.3L19.8 40.1L19.0 37.5L17.2 35.4L16.7 32.7L17.6 30.1L17.3 27.2" fill="none" stroke="#d0837d" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M17.3 27.2L18.0 24.5L20.3 22.7L21.7 20.2L23.6 17.9L26.6 17.5L29.2 16.4L32.0 15.2L34.9 16.2L37.6 17.0L40.8 17.2L43.0 19.4L44.8 21.8L47.4 23.7L48.5 26.6" fill="none" stroke="#c99a3a" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M48.5 26.6L48.5 29.8L49.7 32.8L49.5 36.0L47.7 38.7L47.0 41.9L45.4 44.8L42.4 46.3L39.9 48.3L37.1 50.3L33.6 50.1L30.4 50.3L26.8 50.7L23.8 49.0L21.1 47.0" fill="none" stroke="#5f8f92" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M21.1 47.0L17.7 45.7L15.8 42.7L14.6 39.4L12.5 36.5L11.9 32.9L12.9 29.4L12.7 25.7L13.8 22.2L16.5 19.7L18.5 16.6L21.1 13.8L24.9 13.0L28.3 11.7L32.0 10.4" fill="none" stroke="#6f93ab" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M32.0 10.4L35.7 11.4L39.3 12.5L43.3 13.1L46.2 15.8L48.5 18.8L51.7 21.4L53.1 25.1L53.3 29.1L54.5 33.0L54.2 37.1L52.2 40.6L51.0 44.5L48.9 48.1L45.2 50.2" fill="none" stroke="#b07aa1" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M45.2 50.2L42.0 52.7L38.3 55.0L34.1 54.9L29.9 55.1L25.5 55.4L21.7 53.3L18.2 50.9L14.2 49.0L11.7 45.4L10.2 41.3L7.8 37.5L7.1 33.1L8.1 28.8L8.2 24.3" fill="none" stroke="#8e3f3f" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M8.2 24.3L9.6 20.0L12.7 16.6L15.4 13.0L18.7 9.8L23.1 8.3L27.4 6.9L32.0 5.8L36.6 6.6L41.1 7.7L45.6 9.3L49.4 12.1L52.7 15.5L55.5 19.3L57.5 23.7" fill="none" stroke="#d0837d" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/><circle cx="32" cy="32" r="9.1" fill="#3b2f2b"/><circle cx="32" cy="32" r="6.9" fill="#433733" stroke="#5c504b" stroke-width="1.3"/><circle cx="32" cy="32" r="3.3" fill="#2b221f"/><path d="M30.3 31.3A2.0 2.0 0 0 1 31.6 30.1" fill="none" stroke="#f2eee6" stroke-width="1.0" stroke-linecap="round"/></svg>'


def command_help(cmd):
    """`hypnomix CMD -h`, cached per command for as long as the app runs."""
    with _HELP_LOCK:
        cached = _HELP.get(cmd)
    if cached is not None:
        return cached
    from hypnomix.core import tools
    try:                                     # a command that hangs on import never holds a page (or the warm-up thread) forever
        r = subprocess.run([sys.executable, "-m", "hypnomix.cli", cmd, "-h"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=cli_env(), stdin=subprocess.DEVNULL, timeout=HELP_TIMEOUT, **tools.no_window_kwargs())
    except (OSError, subprocess.SubprocessError):
        return ""                            # not cached: the next look tries again
    text = ((r.stdout or "") + (r.stderr or ""))[-12000:]
    with _HELP_LOCK:
        _HELP[cmd] = text
    return text


def warm_help_cache(cmds=None):
    """Pre-fill `_HELP` in a background daemon thread so tool forms show their help without waiting."""
    names = list(cmds) if cmds is not None else [c["name"] for c in command_list()]

    def _run():
        for name in names:
            with _HELP_LOCK:
                if name in _HELP:
                    continue
            try:
                command_help(name)
            except Exception:
                pass

    t = threading.Thread(target=_run, name="warm-help-cache", daemon=True)
    t.start()
    return t


_COMMANDS = []


def command_list():
    """Every command the Tools tab offers: the same for as long as the app runs, so the page is sent it once, not every second."""
    if not _COMMANDS:
        from hypnomix import cli
        _COMMANDS.extend(dict(group=g, name=n, about=d) for g, cmds in cli.GROUPS for n, _, d in cmds if n not in HIDDEN)
    return _COMMANDS


def commands_rev():
    import hashlib
    return hashlib.sha1(json.dumps(command_list(), sort_keys=True).encode()).hexdigest()[:10]


def _has_review(d):
    """True when this job's folder is one of the app's scans with a review to open (a stopped demo or scan has none)."""
    try:
        scan_dir(d)
        return True
    except (ValueError, OSError, TypeError):
        return False


def scan_dir(raw):
    """Only folders inside the app's own scan folder are ever read or written. The folder may be given with the home
    folder as "~" (that is how the Assistant is shown it, so a login name never reaches a model)."""
    d = Path(str(raw)).expanduser().resolve()
    root = (work() / "scan").resolve()
    if root not in d.parents or not (d / "findings.json").exists():
        raise ValueError("not one of this app's scans")
    return d


def scan_slot(src):
    """(folder, reused): the folder that already holds a scan of this very path (a re-scan), else a new one named for the
    song: 'Song', then 'Song (2)', 'Song (3)' when that name is taken by a different source."""
    root = work() / "scan"
    root.mkdir(parents=True, exist_ok=True)
    want = str(Path(src).resolve())
    best = None
    for d in root.iterdir():
        if not d.is_dir():
            continue
        was = (read_scan_json(d) or {}).get("set") or (read_json(d / "findings.json", {}) or {}).get("set") or ""
        try:
            same = bool(was) and str(Path(was).resolve()) == want
        except (OSError, ValueError):
            same = False
        if same and (best is None or d.stat().st_mtime > best.stat().st_mtime):
            best = d
    if best is not None:
        return best, True
    base = safe(src.name if src.is_dir() else src.stem)
    cand, n = root / base, 1
    while cand.exists():
        n += 1
        cand = root / f"{base} ({n})"
    return cand, False


def free_out(source, kind, out_dir=None):
    """The new file's name in the target folder: 'Song (fixed).als', or 'Song (fixed 2).als' ... the first that is free."""
    suf, src, n = SUFFIX.get(kind, ""), Path(str(source)), 1
    base = Path(out_dir) if out_dir is not None else src.parent
    while True:
        name = f"{src.stem} (fixed{'' if n == 1 else ' ' + str(n)}){suf}"
        if not (base / name).exists():
            return name
        n += 1


def clean_out(raw, kind, source, out_dir=None):
    """The name typed for the new file, with the right ending for this kind of project, and no folders in it."""
    suf = SUFFIX.get(kind, "")
    if not str(raw or "").strip():
        return free_out(source, kind, out_dir=out_dir)
    name = safe(str(raw)).strip(" .")
    more = True
    while more:                                      # "Song.rpp.als" and "Song.als" are both just "Song" with the right ending added
        more = False
        for end in (".als", ".rpp", ".ardour"):
            if name.lower().endswith(end):
                name, more = name[:-len(end)].strip(" ."), True
    return (name + suf) if name else free_out(source, kind, out_dir=out_dir)


def archive_name(source):
    """The name `fix` will give the full copy it writes before removing switched-off tracks."""
    try:
        from hypnomix.session.tidy import archive_path
        return archive_path(Path(source)).name
    except Exception:
        return re.sub(r" \([^()]*\)$", "", Path(source).stem) + " (archive, all takes).als"


ARDOUR_OPS = ("fade", "cut", "dip", "timing", "mixer", "mpe-discrete", "ace-comp", "ace-sidechain", "masking")        # what fix writes into an Ardour session (workflow/fix_ardour.py)


def applies_here(kind, f):
    """How `fix` treats this finding for this kind of project, where that differs from what the finding says: a HypnoDAW
    session writes fades, cuts, spikes, timing nudges, tuning, mixer moves, compressors, masking cuts and MPE glide fixes."""
    a = f.get("applies")
    if kind == "ardour":
        if a == "set" and (f.get("edit") or {}).get("op") not in ARDOUR_OPS:
            return "manual"
    return a


def apply_plan(findings, dec):
    """What `fix --approved` will do with these decisions: the same rule it follows (an explicit approve, or a finding that
    is on by default and has no decision of yours; amount 0 applies nothing; by-hand items are only listed)."""
    auto, defaults, manual, zero, blocked, defmanual = [], [], [], [], [], []
    for f in findings:
        if f.get("applies") in ("info", "answer"):
            continue
        ap = f.get("applies_here") or f.get("applies")
        e = dec.get(f["id"]) or {}
        d = e.get("decision")
        if d == "approve":
            how = "approved"
        elif not d and f.get("default") == "approve" and f["id"] not in dec:
            how = "default"
        else:
            continue
        if e.get("amount") == 0:
            zero.append(f)
        elif ap == "blocked":
            blocked.append(f)
        elif ap == "manual":
            (defmanual if how == "default" else manual).append(f)
        else:
            auto.append(f)
            if how == "default":
                defaults.append(f)
    return dict(auto=auto, defaults=defaults, manual=manual, zero=zero, blocked=blocked, defmanual=defmanual)


def writes_set(f, kind="als"):
    """Does applying this finding write a new set? Harmony balance is volume automation in a Live set, but balanced copies
    of the parts (no project) in REAPER and HypnoDAW."""
    if f.get("applies") == "audio" and f.get("tool") == "voices":
        return kind == "als"
    return f.get("applies") == "set" or (f.get("applies") == "audio" and f.get("tool") == "tune")


_SET_GRID = {}


def set_grid(source):
    """(tempo, beats per bar) of a set, or (None, 4). Reading a big set means unzipping and parsing the whole file, and the
    review is asked for twice a second by the Live device, so the answer is kept by (path, modification time)."""
    try:
        key = (str(source), Path(source).stat().st_mtime_ns)
    except OSError:
        return None, 4
    if key not in _SET_GRID:
        try:
            from hypnomix.session import automation as aa, beats as B
            tree = aa.load(source)
            grid = (B.set_tempo(tree.getroot()), aa.BPB)
        except Exception:
            grid = (None, 4)
        for k in [k for k in _SET_GRID if k[0] == key[0]]:
            _SET_GRID.pop(k)                        # an older version of the same file
        if len(_SET_GRID) > 16:
            _SET_GRID.clear()
        _SET_GRID[key] = grid
    return _SET_GRID[key]


def locate(f, tempo, bpb):
    """Where a finding is in the Arrangement, in beats: (start, end) or None. Reads the finding's `where`."""
    w = str(f.get("where") or "")
    m = re.search(r"bars?\s+(\d+)\s*(?:-|to|–)\s*(\d+)", w)
    if m:
        return (int(m[1]) - 1) * bpb, int(m[2]) * bpb
    m = re.search(r"(?<![\d:])(\d+)\.(\d+(?:\.\d+)?)", w)
    if m:
        b = (int(m[1]) - 1) * bpb + max(0.0, float(m[2]) - 1)
        return max(0.0, b - 1), b + 3
    m = re.search(r"bars?\s+(\d+)", w)
    if m:
        return (int(m[1]) - 1) * bpb, int(m[1]) * bpb
    m = re.search(r"(\d+):(\d\d(?:\.\d+)?)", w)
    if m and tempo:
        b = (int(m[1]) * 60 + float(m[2])) * tempo / 60.0
        return max(0.0, b - 1), b + 3
    return None


_RPP_GRID = {}


def rpp_grid(path):
    """(tempo, beats per bar) of a REAPER project, cached by its modification time (asked twice a second)."""
    key = (str(path), Path(path).stat().st_mtime)
    if key not in _RPP_GRID:
        from hypnomix.project import load as _load_project
        p = _load_project(path)
        _RPP_GRID.clear()
        _RPP_GRID[key] = (p.tempo, p.beats_per_bar)
    return _RPP_GRID[key]


PLACEHOLDER_PAYLOAD = dict(is_set=False, mode="folder", kind="folder", suffix="", findings=[], decisions={}, ab={}, prefs=[],
                           broken=[], fix_log="", last_run=None, suggested_out="", archive_name="", oversight={}, ab_live=None,
                           blind=[], stale=None, handoff=[], can_rescan=False, heard={},
                           apply_where="", ab_where="", handoff_where="")


_LIGHT = {}               # scan folder -> (stamp of its files, the song it is of, that song's stamp, the light payload)


def light_files(d):
    d = Path(d)
    return stamp(d / "findings.json", d / "decisions.json", d / "scan.json", d / "ab" / "ab.json", d / "ab_live.json")


def review_payload(d, light=False):
    """light: only what the Live device needs (it asks twice a second): no oversight extras, no fix log. The light one is
    kept until one of the files it was made from (or the song itself) changes, and must be treated as read-only."""
    from hypnomix.workflow import prefs as P
    fkey = light_files(d) if light else None          # taken before the files are read: a save in between is seen next time
    if light:
        hit = _LIGHT.get(str(d))
        if hit and hit[0] == fkey and hit[2] == stamp(hit[1] or "/nonexistent")[0]:
            return hit[3]
    ins = inspect_scan(d)
    meta = read_scan_json(d) or {}
    data, dec = ins["data"], ins["dec"]
    if data is None:                               # the findings file itself is damaged: say so, never a raw error
        src = meta.get("set", "")
        return dict(PLACEHOLDER_PAYLOAD, dir=str(d), name=Path(d).name, source=src, damaged=ins["damage"],
                    can_rescan=bool(src) and Path(src).exists(), kind=source_kind(src, meta.get("mode", "")))
    ab = read_json(Path(d) / "ab" / "ab.json", {}) or {}
    source = data.get("set", "")
    rpp_ = str(source).lower().endswith(".rpp")              # a REAPER project jumps and A/Bs like a Live set
    is_set = str(source).lower().endswith(".als") or rpp_
    kind = source_kind(source, meta.get("mode", ""))
    if rpp_ and Path(source).exists():
        try:
            tempo, bpb = rpp_grid(source)
        except Exception:                                  # a project that cannot be read now still has its review
            tempo, bpb = None, 4
    else:
        tempo, bpb = set_grid(source) if is_set and Path(source).exists() else (None, 4)
    for f in data["findings"]:
        span = locate(f, tempo, bpb) if is_set else None
        if span and f.get("track") not in (None, "", "mix"):
            f["jump"] = dict(track=f["track"], start=round(span[0], 3), end=round(span[1], 3))
        elif is_set and f.get("track") not in (None, "", "mix"):
            f["jump"] = dict(track=f["track"])
        f["on_by_default"] = f.get("default") == "approve"
        f["applies_here"] = applies_here(source_kind(source, meta.get("mode", "")), f)
        if isinstance(f.get("retire"), list):
            f["retire_n"] = len(f["retire"])
    if light:
        out = dict(dir=str(d), name=Path(d).name, source=source, is_set=is_set, findings=data["findings"], decisions=dec, ab=ab,
                   ab_live=ab_spec(d))
        if len(_LIGHT) > 16:
            _LIGHT.pop(next(iter(_LIGHT)))
        _LIGHT[str(d)] = (fkey, source, stamp(source or "/nonexistent")[0], out)
        return out
    notes = data.get("notes", [])
    full = (Path(d) / "fix-log.md").read_text(encoding="utf-8") if (Path(d) / "fix-log.md").exists() else ""
    st = stale_info(data, meta)
    needs_archive = kind == "als" and any(f.get("kind") == "retire-off" for f in data["findings"])
    if kind != "folder" and source:
        from hypnomix.workflow.scan import safe_output_dir
        _sugg_dir, _fix_redir = safe_output_dir(d, Path(source).parent, "fixed")
        _suggested_out = free_out(source, kind, out_dir=_sugg_dir)
        _, _ab_redir = safe_output_dir(d, Path(source).parent, "ab")
        _, _handoff_redir = safe_output_dir(d, Path(source).parent, "handoff")
        if kind == "ardour":       # a snapshot never moves out of its session folder: a redirect is a refusal (fix, abset)
            _apply_where = ("next to your original, but Apply refuses on this scan (a .ardour snapshot must stay in the "
                            "session's own folder)") if _fix_redir else "next to your original"
            _ab_where = "next to your original"
            _handoff_where = "in this scan's handoff folder"      # handoff writes no marked copy of a session
        else:
            _apply_where = "in this scan's fixed folder" if _fix_redir else "next to your original"
            _ab_where = "in this scan's ab folder" if _ab_redir else "next to your original"
            _handoff_where = "in this scan's handoff folder" if _handoff_redir else "next to your original"
    else:
        _suggested_out = ""
        _apply_where = "in this scan's fixed folder" if kind == "folder" else ""
        _ab_where = ""
        _handoff_where = "in this scan's handoff folder" if kind == "folder" else ""
    return dict(dir=str(d), name=Path(d).name, source=source, is_set=is_set, kind=kind, suffix=SUFFIX[kind],
                mode=meta.get("mode", "set" if is_set else "folder"), scan_key=str(meta.get("key") or ""),
                key_info=key_info(data["findings"], meta),
                findings=data["findings"], decisions=dec, ab=ab, prefs=P.summary(P.load()), damaged=ins["damage"],
                broken=[n for n in notes if "failed" in n or n.startswith("WARNING") or "did NOT run" in n],
                fix_log=full[-6000:], last_run=parse_fix_log(full),
                suggested_out=_suggested_out,
                apply_where=_apply_where, ab_where=_ab_where, handoff_where=_handoff_where,
                archive_name=archive_name(source) if needs_archive and Path(source).exists() else "",
                stale=st, can_rescan=bool(source) and Path(source).exists(),
                handoff=sorted(x.name for x in (Path(d) / "handoff").glob("*") if x.is_file()) if (Path(d) / "handoff").is_dir() else [],
                oversight=ov_payload(d, data["findings"]), ab_live=ab_spec(d), blind=read_json(Path(d) / "blind.json", []),
                heard=heard_of(d), plugrecs=plugrecs_of(d),
                recs=recs_checklist_of(d, source, kind) if not light else None)


def recs_checklist_of(d, source, kind):
    """The ticked-checklist of HypnoMix's own plug-ins for a Live or REAPER song (advice: nothing is written into the song)."""
    if kind not in ("als", "rpp") or not source or not Path(source).exists():
        return None
    try:
        from hypnomix.app import dawrecs
        r = dawrecs.recommendations(None, d, source)
    except Exception:
        return None
    r.pop("applied", None)
    return r if r.get("count") else None


def plugrecs_of(d):
    """The plug-in advice the first pass wrote (plugrecs.json), or None when it is missing or cannot be read."""
    try:
        v = json.loads((Path(d) / "plugrecs.json").read_text(encoding="utf-8"))
    except Exception:
        return None
    if not (isinstance(v, dict) and isinstance(v.get("tracks"), list)):
        return None
    # the page draws these without asking again what they are: a hand-edited or damaged file must not stop the review
    tracks = []
    for t in v["tracks"]:
        if not (isinstance(t, dict) and isinstance(t.get("recs"), list)):
            continue
        recs = []
        for r in t["recs"]:
            if not isinstance(r, dict):
                continue
            inst = r.get("installed")
            store = r.get("store")
            recs.append(dict(r, installed=[x for x in inst if isinstance(x, dict)] if isinstance(inst, list) else [],
                             store=store if isinstance(store, dict) else None))
        tracks.append(dict(t, recs=recs))
    return dict(v, tracks=tracks)


def ov_payload(d, findings):
    try:
        from hypnomix.workflow import review as R
        return R.oversight_payload(d, findings, like="runs")        # "the N like this" as ranges: every list was 19 MB for 2,000 findings
    except Exception as e:                     # the review still works without the extras
        return {"error": str(e)}


def actionable(d):
    p = review_payload(d, light=True)                  # kept between calls: the device asks twice a second
    return [f for f in p["findings"] if f.get("applies") not in ("info", "answer")], p["decisions"]


def key_info(findings, meta):
    """What the review shows on tuning findings: the key the scan detected and how it got it (the tuner's own words,
    with its fit), the key confirmed for this song (scan.json; "" when none yet), and the keys that can be chosen."""
    from hypnomix.workflow import scan as SC
    tune = next((f for f in findings if f.get("tool") == "tune"), None)
    if tune is None:
        return None
    det = meta.get("key_detected") if isinstance(meta.get("key_detected"), dict) else None
    confirmed = str(meta.get("key") or "")
    if det is None:
        det = ({"key": confirmed, "source": "given when the song was scanned"} if confirmed
               else {"key": tune.get("key") or "", "source": tune.get("key_source") or ""})
    return dict(detected=str(det.get("key") or ""), source=str(det.get("source") or "").split("; confirm")[0],
                confirmed=confirmed, notes=list(SC.KEY_NOTES), scales=list(SC.KEY_SCALES))


def live_amount(d, fid, step=None, amount=None):
    """The Live device / REAPER panel changes the amount of the finding it shows: `amount` sets it, `step` moves it
    (in 25s, round the 0-100 range). Only for fixes that can scale; an undecided finding becomes approved at that
    amount, the same as moving the slider on the review page."""
    from hypnomix.workflow import oversight as O
    ins = inspect_scan(d)
    f = next((x for x in (ins["data"] or {}).get("findings", []) if x.get("id") == fid), None)
    if f is None or not O.scalable(f)[0]:
        raise ValueError("this fix is all or nothing: it has no amount")
    e = ins["dec"].get(fid) if isinstance(ins["dec"].get(fid), dict) else {}
    now = e["amount"] if e.get("amount") is not None else O.default_amount(f)
    if amount is None:
        marks = [25, 50, 75, 100]
        up = [m for m in marks if m > now]
        amount = (up[0] if up else marks[0]) if (step or 1) > 0 else ([m for m in marks if m < now] or [marks[-1]])[-1]
    return record_one(d, fid, e.get("decision") if e.get("decision") in ("approve", "change") else "approve",
                      e.get("note") or "", amount=whole(amount, "amount", 0, 100), via="the Live device or REAPER panel")


def decisions_ok(d):
    """Refuse (plainly) to record anything while the decisions file is damaged: it would be lost or make it worse."""
    dmg = inspect_scan(d)["damage"]
    if dmg and dmg["file"] == "decisions.json":
        raise RuntimeError("this song's decisions file is damaged, so nothing can be saved until it is restored or started "
                           "again (open the song: the page says how)")
    if dmg:
        raise RuntimeError("this scan's findings file is damaged: re-scan the song")


def restore_decisions(d, fresh=False):
    """Put decisions.json.bak back (or start a new empty decisions file). The damaged file is kept next to it, never deleted."""
    from hypnomix.core import atomic
    with atomic.decisions_lock(d):                     # no decision is recorded in the middle of the copy
        return _restore_decisions(Path(d), fresh)


def _restore_decisions(d, fresh):
    cur, bak = d / "decisions.json", d / "decisions.json.bak"
    b = None if fresh else read_json(bak)
    if not fresh and not isinstance(b, dict):
        raise RuntimeError("there is no readable backup of the decisions (decisions.json.bak): start the decisions again instead")
    kept = ""
    if cur.exists():
        n, kept_p = 1, d / "decisions.damaged.json"
        while kept_p.exists():
            n += 1
            kept_p = d / f"decisions.damaged {n}.json"
        shutil.copyfile(cur, kept_p)
        kept = kept_p.name
    if fresh:
        cur.write_text("{}", encoding="utf-8")
        return dict(restored=False, kept=kept)
    shutil.copyfile(bak, cur)
    return dict(restored=True, kept=kept, decisions=len(b))


# ---- the fix log, and what happened when it ran
def log_group(title):
    t = title.lower()
    if "failed" in t:
        return "failed"
    if re.search(r"not applied|skipped|by hand|left alone|refus|not done|could not|not written", t):
        return "not_applied"
    if "default" in t:
        return "default"
    return "applied"


def parse_fix_log(text):
    """The last '## fix run' of fix-log.md as text grouped under its own headings. It does not depend on what the
    headings say: unknown ones count as 'applied', and any line saying FAILED is marked."""
    parts = re.split(r"(?m)^## fix run ", text or "")
    if len(parts) < 2:
        return None
    head, _, rest = parts[-1].partition("\n")
    secs, cur, intro, hist = [], None, [], ""
    for line in rest.split("\n"):
        if line.startswith("history:"):
            hist = line
            continue
        m = re.match(r"^###\s+(.*)$", line)
        if m:
            cur = dict(title=m[1].strip(), lines=[])
            secs.append(cur)
            continue
        if line.strip().startswith("```"):
            continue
        (cur["lines"] if cur else intro).append(line)
    for s in secs:
        while s["lines"] and not s["lines"][-1].strip():
            s["lines"].pop()
        while s["lines"] and not s["lines"][0].strip():
            s["lines"].pop(0)
        s["group"] = log_group(s["title"])
        s["lines"] = [dict(t=app_words(x), bad="FAILED" in x or s["group"] == "failed") for x in s["lines"]]
    return dict(when=head.strip(), intro=[x for x in intro if x.strip()], sections=secs, history=hist, raw=rest)


def hist_entries(d, h, kind, source):
    """History versions as the page shows them, each with whether it can be undone and what that would write."""
    from hypnomix.workflow import history as H
    d = Path(d)
    meta = read_scan_json(d) or {}
    rows = []
    for v in reversed(h.get("versions", [])):
        where = ""
        snap = v.get("input_snapshot")
        wrote = bool(v.get("output"))
        can = kind == "als" and wrote and bool(snap) and (d / "history" / snap).exists()
        if can:
            orig = Path(meta.get("set") or v.get("input") or source)
            from hypnomix.workflow.scan import safe_output_dir
            target_dir, redirected = safe_output_dir(d, orig.parent, "fixed")
            name, why = H.free_name(target_dir / f"{orig.stem} (back to v{v['n']} input).als").name, ""
            where = "in this scan's fixed folder" if redirected else "next to your original"
        elif kind != "als":
            name = ""
            why = (f"HypnoMix keeps no snapshot of {NO_UNDO.get(kind, 'this')} to go back to, so there is no Undo button here. "
                   "Your original was never changed: keep using it, or open it again; the new file is a separate copy.")
        elif not wrote:
            name = ""
            why = "this run wrote no new set, so there is nothing to undo. Your original set was never changed."
        else:
            name = ""
            why = "this run kept no copy of its set, so it cannot be undone from here. Your original set was never changed."
        rows.append(dict(n=v.get("n"), at=v.get("at", ""), kind=v.get("kind", ""),
                         output=Path(v["output"]).name if v.get("output") else "", input=Path(v["input"]).name if v.get("input") else "",
                         approved=[a.get("id") for a in v.get("approved", [])], changes=v.get("changes"),
                         failed=[app_words(x) for x in (v.get("failed") or [])], can_undo=can, undo_name=name, undo_where=where, why_not=why))
    return rows


def has_position(where):
    """True when a finding's `where` names a place in the song (a bar, a time), not a count such as "1 clip(s)"."""
    try:
        from hypnomix.workflow import handoff as H
        return bool(H.positions(str(where or ""), 120))
    except Exception:
        return False


def fix_result(d):
    """What the last apply did, for the result page: new files, what was applied and what was not (and why), where to listen."""
    d = Path(d)
    ins = inspect_scan(d)
    data = ins["data"] or {}
    meta = read_scan_json(d) or {}
    source = data.get("set", "")
    kind = source_kind(source, meta.get("mode", ""))
    text = (d / "fix-log.md").read_text(encoding="utf-8") if (d / "fix-log.md").exists() else ""
    run = parse_fix_log(text)
    h = read_json(d / "history" / "history.json", {"versions": []}) or {"versions": []}
    v = h["versions"][-1] if h.get("versions") else None
    mine = JOB["dir"] == str(d) and JOB["kind"] == "fix"
    status = JOB["status"] if mine else ("done" if run else "idle")
    job_log = "\n".join(JOB["log"]) if mine else ""
    files, seen = [], set()

    def add(p, what):
        p = Path(p)
        if str(p) not in seen and p.exists():
            seen.add(str(p))
            files.append(dict(name=p.name, path=str(p), folder=str(p.parent), what=what))
    NEW, ARCH = "The new project: your original is untouched", "A full copy of the set as it was, kept before tracks were removed"
    if mine and status != "running":
        for f in JOB["files"]:
            nm = Path(f).name
            add(f, ARCH if "(archive" in nm else NEW if kind != "folder" and nm.lower().endswith(SUFFIX[kind]) else "A repaired copy")
    if v and v.get("output") and (not mine or status != "failed" or JOB["files"]):
        add(v["output"], NEW)
    for m in re.finditer(r"archived the full set as (.+?\.als)", ((run or {}).get("raw", "") + "\n" + job_log)):
        add(Path(source).parent / m[1].strip(), ARCH)
    by_id = {f["id"]: f for f in data.get("findings", [])}
    body = "\n".join(l["t"] for s in (run or {}).get("sections", []) if s["group"] in ("not_applied", "failed") for l in s["lines"])
    left = {i for i in by_id if re.search(r"(?m)^[-*] " + re.escape(i) + r"[\s:@]", body)}
    ids = [a["id"] for a in (v or {}).get("approved", [])] if v else []
    # a folder scan keeps its repaired copies in fixed/, and an earlier run's copies are still there: when this app ran the last apply,
    # only what that run wrote counts (its files, listed above); the old copies are the only evidence when there is no job (app restarted)
    wrote = bool(files) or (kind == "folder" and not (mine and status in ("done", "failed")) and was_applied(d, []))          # something new exists: otherwise nothing was applied, whatever was approved
    applied = [by_id[i] for i in ids if i in by_id and i not in left and by_id[i].get("applies") not in ("manual", "info")] if wrote else []
    listen = [dict(id=f["id"], track=f.get("track") or "", where=f.get("where") or "", tool=f.get("tool", ""),
                   what=str(f.get("fix") or "").split("\n")[0][:140]) for f in applied if has_position(f.get("where"))]   # a spot to listen at
    default_ids = []
    m = re.search(r"on by default[^:\n]*:\s*(.+)", job_log)
    if m:
        default_ids = [x.strip() for x in m[1].split(",") if x.strip() in by_id]
    last = hist_entries(d, h, kind, source)[0] if v else None
    nothing = status in ("done", "failed") and not wrote          # a run that stopped before it wrote anything wrote nothing too
    note = next((x.strip() for x in job_log.split("\n") if re.search(r"no set changes|nothing to apply|nothing approved", x, re.I)), "")
    return dict(wrote_nothing=nothing, note=note, dir=str(d), name=d.name, status=status, ok=status != "failed" and bool(run or v), stopped=bool(mine and JOB["stopped"]),
                reason=app_words(JOB["reason"]) if mine and status == "failed" else "", tail=JOB["log"][-12:] if mine and status == "failed" else [],
                kind=kind, run=run, files=files, listen=listen, default_ids=default_ids,
                applied=[dict(id=f["id"], track=f.get("track") or "", where=f.get("where") or "") for f in applied],
                undo=last, handoff=sorted(x.name for x in (d / "handoff").glob("*") if x.is_file()) if (d / "handoff").is_dir() else [])


# ---------------------------------------------------------------- what the review page records
DEC_LOCK = threading.RLock()           # one change to a scan's decisions at a time (a click, a batch, the Live device, "heard")
TASTE_TOOLS = ("tune", "voices", "motion", "colour", "borrow", "variations")     # taste calls: always decided one at a time
TIDY_TOOLS = ("order", "tidy")                                                  # reorder, remove, merge: structure, not sound
TIDY_KINDS = ("track-order", "retire-off", "consolidate", "vocal-stack")


def write_json_atomic(path, obj):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    from hypnomix.core.atomic import replace as atomic_replace
    atomic_replace(tmp, path)


def heard_of(d):
    """{finding id: ["a", "b"]}: which of its A / B clips the person has played (heard.json in the scan folder)."""
    h = read_json(Path(d) / "heard.json", {})
    out = {}
    for fid, v in (h.items() if isinstance(h, dict) else []):
        if isinstance(v, dict):
            out[fid] = sorted(k for k in v if k in ("a", "b"))
    return out


def patch_heard(d, ids):
    """Copy what was heard into the decision entries of these findings, so decisions.json says it with the decision. A decision
    written by the shared writer carries only its own fields: this puts `heard` back after every write."""
    d = Path(d)
    heard = heard_of(d)
    if not heard:
        return                                             # nothing was played in this scan: nothing to copy, and no file to read again
    cur = d / "decisions.json"
    from hypnomix.core import atomic
    with atomic.decisions_lock(d):                     # the same lock `fix --decide` takes: a decision recorded elsewhere is not lost
        dec = atomic.load_json(cur, None, warn=False)
        if not isinstance(dec, dict):
            return
        changed = False
        for fid in ids:
            e, h = dec.get(fid), heard.get(fid)
            if isinstance(e, dict) and h and e.get("heard") != h:
                e["heard"] = h
                changed = True
        if changed:
            atomic.write_json(cur, dec)                # whole or not at all, the last good one kept as decisions.json.bak


def mark_heard(d, fid, which):
    """The person played this finding's A or B clip. Kept in heard.json (a finding with no decision yet has no entry in
    decisions.json, and an entry without a decision would turn off an on-by-default step), and copied into the decision."""
    which = str(which).lower()
    if which not in ("a", "b"):
        raise ValueError('which must be "a" or "b"')
    d = Path(d)
    with DEC_LOCK:
        if fid not in {f.get("id") for f in (inspect_scan(d)["data"] or {}).get("findings", [])}:
            raise ValueError(f"unknown id: {fid}")
        h = read_json(d / "heard.json", {})
        h = h if isinstance(h, dict) else {}
        e = h.setdefault(fid, {})
        if which not in e:
            e[which] = time.strftime("%Y-%m-%d %H:%M")
            write_json_atomic(d / "heard.json", h)
        patch_heard(d, [fid])
        return {"heard": sorted(k for k in e if k in ("a", "b"))}


def record_one(d, fid, decision, note="", amount=None, by=None, via=None):
    """One decision, through the shared writer (workflow/review.py), then what was heard put back beside it."""
    from hypnomix.workflow import review as R
    with DEC_LOCK:
        e = R.record(d, fid, decision, note, amount=amount, by=by, via=via)
        h = heard_of(d).get(fid)
        if h:
            patch_heard(d, [fid])
        return dict(e, heard=h) if h else e


def record_many(d, ids, decision, note="", amount=None, by=None, via=None):
    """The same decision for several findings in ONE write (a request and a file write, not one for each). Every id is checked
    first: one that is not in the scan stops the whole batch with nothing recorded."""
    from hypnomix.workflow import oversight as O
    d = Path(d)
    if decision not in O.DECISIONS:
        raise ValueError(f"decision must be one of {', '.join(O.DECISIONS)}")
    if not isinstance(ids, list) or not all(isinstance(i, str) and i for i in ids):
        raise ValueError("ids must be a list of finding ids")
    if amount is not None:
        amount = whole(amount, "amount", 0, 100)
    from hypnomix.core import atomic
    with DEC_LOCK, atomic.decisions_lock(d):          # this app's threads, and any other program writing the same file
        known = {f.get("id") for f in (inspect_scan(d)["data"] or {}).get("findings", [])}
        bad = [i for i in ids if i not in known]
        if bad:
            raise ValueError("unknown id: " + ", ".join(bad[:5]))
        cur = d / "decisions.json"
        dec = atomic.load_json(cur, {}, warn=False)
        dec = dec if isinstance(dec, dict) else {}
        heard = heard_of(d)
        out = {}
        for fid in dict.fromkeys(ids):
            old = dec.get(fid) if isinstance(dec.get(fid), dict) else {}
            e = O.entry(decision, note, amount, by=by or None, via=via)
            if old.get("conflicts"):                      # a conflict stays visible until it is settled (the shared writer does the same)
                e["conflicts"] = old["conflicts"]
            if heard.get(fid):
                e["heard"] = heard[fid]
            dec[fid] = e
            out[fid] = e
        atomic.write_json(cur, dec)                    # whole or not at all, the last good one kept as decisions.json.bak
    return out


_CLI_FIX = re.compile(
    r"(?:,?\s*(?:then\s+)?(?:record(?:\s+the\s+name|\s+it)?|e\.g\.)\s*)?[:;]?\s*`[^`]*(?:fix\s+DIR|hypnomix\s+fix|--decide)[^`]*`\.?",
    re.I,
)


def _plain_fix(text):
    """Strip CLI-style `fix DIR --decide ...` instructions from a finding's fix line for GUI preview lists."""
    s = str(text or "").split("\n")[0]
    s = _CLI_FIX.sub("", s).strip(" :;.,")
    return s[:160]


def preview_row(f, ab, heard, dec=None):
    """One finding as the confirm lists show it: what it is, where, and whether it has a preview and was played."""
    fid = f.get("id")
    pv = bool((ab.get(fid) or {}).get("a")) if isinstance(ab, dict) else False
    return dict(id=fid, track=f.get("track") or f.get("tool") or "", where=f.get("where") or "", tool=f.get("tool") or "",
                kind=f.get("kind") or "", severity=f.get("severity") or "", fix=_plain_fix(f.get("fix")),
                problem=str(f.get("problem") or "")[:160], preview=pv, heard=bool(heard.get(fid)))


def is_taste_call(f):
    """A finding that is a matter of taste: the tools that always ask, or anything the finding itself marks as taste."""
    return (f.get("tool") in TASTE_TOOLS or bool(f.get("taste")) or str(f.get("kind") or "") == "taste"
            or str(f.get("applies") or "") == "answer")


def low_candidates(findings, dec):
    """(what "Approve all low" may approve, what it leaves out and why). It never takes a taste call (tuning, harmony balance,
    motion, colour, borrowed moves, variations), a tidy step (reordering, removing or merging tracks: on by default or not),
    a track-name question, a protected track, a by-hand item, or anything already decided."""
    from hypnomix.workflow import oversight as O
    return O.bulk_low(findings, dec)


def listing_of(rows):
    return dict(items=rows, n=len(rows), with_preview=sum(1 for r in rows if r["preview"]), heard=sum(1 for r in rows if r["heard"]))


def decide_low(d, ids=None, dry_run=True, by=None):
    """The list "Approve all low" would approve (dry_run), or approve exactly the ids from that list that are still allowed."""
    p = review_payload(d, light=True)
    ok, left_out = low_candidates(p["findings"], p["decisions"])
    heard = heard_of(d)
    rows = [preview_row(f, p["ab"], heard) for f in ok]
    if dry_run:
        return dict(listing_of(rows), left_out=left_out)
    if ids is not None and (not isinstance(ids, list) or not all(isinstance(i, str) for i in ids)):
        raise ValueError("ids must be a list of finding ids (text)")
    allowed = {r["id"] for r in rows}
    chosen = [i for i in (ids or []) if i in allowed]
    refused = [i for i in (ids or []) if i not in allowed]
    entries = record_many(d, chosen, "approve", "batch: all low (the list was shown first)", by=by, via="bulk-low") if chosen else {}
    return dict(ids=chosen, refused=refused, entries=entries)


def like_rows(d, fid):
    """The findings `decide-like` would record for this example (the example itself, if undecided, and the undecided ones like
    it): the same matching `fix --decide-like` and the shared writer use, listed without recording anything."""
    from hypnomix.workflow import oversight as O
    p = review_payload(d, light=True)
    by_id = {f["id"]: f for f in p["findings"]}
    if fid not in by_id:
        raise ValueError(f"unknown id: {fid}")
    dec = p["decisions"]
    matched = O.like(p["findings"], dec, by_id[fid], band=0.5, role_of=O.roles(d))
    todo = ([by_id[fid]] if not O.decision_of(dec, fid) else []) + matched
    heard = heard_of(d)
    return dict(listing_of([preview_row(f, p["ab"], heard) for f in todo]), includes_example=not O.decision_of(dec, fid))


# ---------------------------------------------------------------- how far a running job has got
GROUP_DONE = re.compile(r"^\s{2}([a-z][\w-]*)\s+(\d+)\s+findings\s+\((\d+)\s*s\)")
FIX_DONE = re.compile(r"^([a-z][\w-]*)\s+(ok|FAILED|REFUSED|nothing to apply)\b")
SCAN_WORKERS = 4                                                  # scan's default --jobs


def scan_groups(log):
    """(the groups a scan says it will run, {group: seconds it took} for those finished), from the scan's own output."""
    groups, done = None, {}
    for line in log:
        if line.startswith("scanning ") and " → " in line:
            part = line.rpartition(" → ")[0].rsplit(": ", 1)[-1]
            groups = [g.strip() for g in part.split(",") if g.strip() and g.strip() != "nothing changed"]
        m = GROUP_DONE.match(line)
        if m:
            done[m[1]] = int(m[3])
    return groups, done


def prior_times(d):
    """What the last scan of this folder took, to estimate this one: {groups: {name: seconds}, wall, ab_wall}. From scan.json's
    group_seconds if the scan wrote them, else from what this app kept (app-scan.json), else from the per-group result
    files that are still there from the last scan. Empty for a first scan."""
    d = Path(d)
    out = dict(groups={}, wall=None, ab_wall=None)
    kept = (read_json(d / "app-scan.json", {}) or {}).get("times") or {}
    gs = (read_scan_json(d) or {}).get("group_seconds")
    if isinstance(gs, dict) and gs:
        out["groups"] = {k: float(v) for k, v in gs.items() if isinstance(v, (int, float))}
    elif isinstance(kept.get("groups"), dict):
        out["groups"] = {k: float(v) for k, v in kept["groups"].items() if isinstance(v, (int, float))}
    else:
        for f in d.glob("*.json"):
            j = read_json(f, None)
            if isinstance(j, dict) and j.get("group") == f.stem and isinstance(j.get("seconds"), (int, float)):
                out["groups"][f.stem] = float(j["seconds"])
    for k in ("wall", "ab_wall"):
        if isinstance(kept.get(k), (int, float)):
            out[k] = float(kept[k])
    out["names"] = kept.get("names") if isinstance(kept.get("names"), list) else None
    return out


def scan_eta(groups, prior, elapsed):
    """(seconds left, seconds the whole scan took last time) or (None, None) when there is nothing honest to base it on: a group
    that has never run here has no past time, so no estimate is made."""
    last = prior.get("groups") or {}
    if not groups or any(g not in last for g in groups):
        return None, None
    secs = [last[g] for g in groups]
    total = max(max(secs), sum(secs) / max(1, min(SCAN_WORKERS, len(groups))))
    if prior.get("wall") and prior.get("names") and set(prior["names"]) == set(groups):
        total = prior["wall"]
    return max(0.0, total - elapsed), total


def job_progress():
    """How far the running job has got, only from what its commands print: groups finished and the ones still running (with an
    estimate from the last scan's own times when there is one), steps of a preview or an apply. Never a percentage."""
    if JOB["status"] != "running":
        return None
    now = time.time()
    step, elapsed = JOB.get("step") or "", max(0.0, now - (JOB.get("step_at") or now))
    out = dict(kind="other", step=step, elapsed=round(elapsed), since_start=round(max(0.0, now - (JOB.get("t0") or now))))
    log = list(JOB["log"])
    if step.startswith("Scanning"):
        groups, done = scan_groups(log)
        prior = JOB.get("prior") or {}
        pending = [g for g in (groups or []) if g not in done]
        eta, last_total = scan_eta(groups, prior, elapsed) if groups else (None, None)
        substep = None
        substeps_done = 0
        for line in log:
            sm = re.match(r"^\s{2}(\w+)\s+·\s+(.+)$", line)
            if sm:
                substep = f"{sm.group(1)}: {sm.group(2).strip()}"
                if "done (" in sm.group(2):
                    substeps_done += 1
        out.update(kind="scan", done=len(done), total=len(groups) if groups is not None else None, pending=pending,
                   substep=substep, substeps_done=substeps_done,
                   last={g: prior.get("groups", {}).get(g) for g in pending if g in (prior.get("groups") or {})},
                   eta=None if eta is None else round(eta), last_total=None if last_total is None else round(last_total),
                   over=bool(eta is not None and elapsed > (last_total or 0)))
    elif step.startswith("Building before"):
        prior = JOB.get("prior") or {}
        n = sum(1 for x in log if x.startswith("rendering "))
        left = None if not prior.get("ab_wall") else max(0.0, prior["ab_wall"] - elapsed)
        out.update(kind="ab", done=n, total=None, eta=None if left is None else round(left),
                   last_total=None if not prior.get("ab_wall") else round(prior["ab_wall"]),
                   over=bool(prior.get("ab_wall") and elapsed > prior["ab_wall"]))
    elif step.startswith("Building every fix"):
        done, total = 0, None
        for x in log:
            m = re.search(r"building B (\d+) of (\d+)", x)
            if m:
                done, total = int(m.group(1)), int(m.group(2))
        eta = round(elapsed * (total - done) / done) if (total and done and done < total and elapsed > 0) else None
        out.update(kind="abset", done=done, total=total, eta=eta)
    elif step.startswith("Applying"):
        n = sum(1 for x in log if FIX_DONE.match(x))
        out.update(kind="fix", done=n, total=JOB.get("expect") or None)
    return out


def save_times(d):
    """After a scan (and its previews): keep what each group and the whole run took in app-scan.json, for the next estimate."""
    d = Path(d)
    p = d / "app-scan.json"
    cur = read_json(p, {}) or {}
    times = dict(cur.get("times") or {})
    walls = JOB.get("walls") or {}
    scan_wall = next((v for k, v in walls.items() if k.startswith("Scanning")), None)
    groups, done = scan_groups(JOB["log"])
    if scan_wall is not None and groups:                     # a scan that found nothing to re-run says nothing about how long one takes
        if done:
            times["groups"] = {**(times.get("groups") or {}), **done}          # a re-scan that re-ran a few groups keeps the rest
        times["wall"] = round(scan_wall, 1)
        times["names"] = groups
    ab_wall = next((v for k, v in walls.items() if k.startswith("Building before")), None)
    if ab_wall is not None and not any(x.startswith("(Building before / after clips: exit code") for x in JOB["log"]):
        times["ab_wall"] = round(ab_wall, 1)
    cur["times"] = times
    write_json_atomic(p, cur)


# ---------------------------------------------------------------- the Live device link
def live_send(cmd):
    LIVE["seq"] += 1
    LIVE["cmd"] = cmd
    return LIVE["seq"]


def live_current():
    """The finding the Live device is looking at (for its display), or a short status."""
    if not LIVE["dir"]:
        return dict(text="Open a review in the HypnoMix app first.", n=0, of=0)
    try:
        d = scan_dir(LIVE["dir"])
        act, dec = actionable(d)
        payload = {f["id"]: f for f in review_payload(d, light=True)["findings"]}
    except Exception:
        return dict(text="That review is no longer there.", n=0, of=0)
    left = sum(1 for f in act if f["id"] not in dec)
    if not act:
        return dict(text="Nothing to review in this scan.", n=0, of=0, left=0)
    i = max(0, min(len(act) - 1, LIVE["cursor"]))
    f = payload[act[i]["id"]]
    return dict(n=i + 1, of=len(act), left=left, id=f["id"], track=f.get("track") or f.get("tool"), where=f.get("where") or "",
                severity=f.get("severity"), problem=f.get("problem", ""), fix=str(f.get("fix", "")).split("\n")[0][:240],
                decision=dec.get(f["id"], {}).get("decision", ""), jump=f.get("jump"), song=d.name,
                ab=ab_spec(d, f["id"]), match=AB["match"], **live_amount_of(f, dec.get(f["id"])))


def live_amount_of(f, entry):
    """{scalable, amount} for the device's Amount button (amount: recorded, else where the slider starts)."""
    from hypnomix.workflow import oversight as O
    if not O.scalable(f)[0]:
        return dict(scalable=False, amount=100)
    e = entry if isinstance(entry, dict) else {}
    return dict(scalable=True, amount=int(e["amount"]) if e.get("amount") is not None else O.default_amount(f))


def live_step(delta, undecided=False):
    d = scan_dir(LIVE["dir"])
    act, dec = actionable(d)
    if not act:
        return
    i = LIVE["cursor"]
    for _ in range(len(act)):
        i = (i + delta) % len(act)
        if not undecided or act[i]["id"] not in dec:
            break
    LIVE["cursor"] = i
    cur = live_current()
    if cur.get("jump"):
        live_send(dict(type="jump", **cur["jump"]))


# ---------------------------------------------------------------- probe and in-Live A/B
def ab_spec(d, fid=None):
    f = Path(d) / "ab_live.json"
    if not f.exists():
        return None
    spec = read_json(f, None)                          # a cut-off ab_live.json: no A/B, never a review page that will not open
    if not isinstance(spec, dict):
        return None
    if fid is None:
        return spec
    items = spec.get("items")
    it = items.get(fid) if isinstance(items, dict) else None
    if not isinstance(it, dict) or not it.get("parts"):
        return None
    return dict(set=Path(str(spec.get("set") or "")).name, parts=it["parts"])


def ab_set_state(fid, state, match=None):
    if fid != AB["id"] or state != AB["state"]:
        AB.update(id=fid, state=state, since=time.time(), last=0.0)
    if match is not None:
        AB["match"] = bool(match)


def ab_gain():
    """Loudness of A and B on Main while each plays (measured before the probe's own gain); B is matched to A."""
    hub = PROBE["hub"]
    if not hub or not AB["id"]:
        return 0.0, None
    rows = hub.last_main(max(AB["since"] + AB["skip"], AB["last"]))       # skip the moment of switching
    acc = AB["acc"].setdefault(f"{AB['id']}|{AB['state']}", [0.0, 0])
    for r in rows:
        v = r[5]
        acc[0] += v[0] ** 2 + v[1] ** 2
        acc[1] += 1
        AB["last"] = r[0] + 1e-6
    a, b = AB["acc"].get(f"{AB['id']}|A"), AB["acc"].get(f"{AB['id']}|B")
    if not (a and b and a[1] >= 30 and b[1] >= 30 and a[0] > 0 and b[0] > 0):
        return 0.0, None
    import math
    diff = 10 * math.log10((a[0] / a[1]) / (b[0] / b[1]))          # A minus B, in dB
    diff = max(-12.0, min(12.0, diff))
    return (diff if AB["state"] == "B" and AB["match"] else 0.0), round(diff, 2)


_SAVES_LOCK = threading.Lock()           # blind.json and cards.json are read, changed and written whole: one request at a time


def blind_record(d, body):
    from hypnomix.core import atomic
    f = Path(d) / "blind.json"
    with _SAVES_LOCK:
        rows = read_json(f, []) if f.exists() else []
        if not isinstance(rows, list):                 # a broken file never blocks every later choice
            rows = []
        rows = [r for r in rows if isinstance(r, dict)]
        rows.append(dict(id=body["id"], chose=body["chose"], x=body.get("x", ""), at=time.strftime("%Y-%m-%d %H:%M"),
                         listens=body.get("listens", 0)))
        atomic.write_json(f, rows, indent=1)
    mine = [r for r in rows if r.get("id") == body["id"]]
    return dict(n=len(mine), b=sum(1 for r in mine if r.get("chose") == "B"))


def cards_file():
    return work() / "cards.json"


def card_save(sig, chords=None, params=None):
    from hypnomix.core import atomic
    f = cards_file()
    with _SAVES_LOCK:
        allc = read_json(f, {}) if f.exists() else {}
        if not isinstance(allc, dict):
            allc = {}
        c = allc.get(sig)
        if not isinstance(c, dict):
            c = allc[sig] = {}
        if chords is not None:
            c["chords"] = chords
        if params:
            c["params"] = params
        c["updated"] = time.strftime("%Y-%m-%d %H:%M")
        atomic.write_json(f, allc, indent=1)
    return c


def card_load(sig):
    """The saved card for a song signature ({} when there is none, or the file is cut off)."""
    allc = read_json(cards_file(), {})
    c = allc.get(sig) if isinstance(allc, dict) else None
    return c if isinstance(c, dict) else {}


MASTER = {"path": "", "song": ""}


def master_record(body, render=None):
    """Main's Record and review: start → a file to record into (and the probes start listening); stop → the review.
    `render(path)` writes the recording first (REAPER renders what played, after the capture is closed, so the
    render's own meter readings are not in it); Live's device has already recorded it."""
    hub = PROBE["hub"]
    if body.get("state") == "start":
        if JOB["status"] == "running":
            raise RuntimeError("the app is busy: wait for the current job")
        d = work() / "bounces"
        d.mkdir(parents=True, exist_ok=True)
        MASTER["path"] = str(d / f"master-{time.strftime('%Y%m%d-%H%M%S')}.wav")
        if hub:
            hub.begin("master")
        return {"path": MASTER["path"]}
    path = bounce_file(body["path"]) if body.get("path") else MASTER["path"]     # a path from outside must be our own recording
    if not path:
        d = work() / "bounces"
        d.mkdir(parents=True, exist_ok=True)
        path = str(d / f"master-{time.strftime('%Y%m%d-%H%M%S')}.wav")
    cap = hub.end(work() / "captures", "master") if hub and hub.capture is not None else None
    if render:
        render(path)
    MASTER["path"] = ""
    sig = body.get("sig") or "song"
    name = safe(f"Pre-export {time.strftime('%Y-%m-%d %H%M')}")
    d = work() / "scan" / name
    pr = body.get("params") or {}
    steps = []
    if cap:
        steps.append(("Reading what the probes heard, and the recorded master", ["probe", "report", str(cap), "--out", str(d), "--mix", path], True))
    flags = []
    if isinstance(pr.get("target"), (int, float)):
        flags += ["--target", str(pr["target"])]
    if isinstance(pr.get("ceiling"), (int, float)):
        flags += ["--ceiling", str(pr["ceiling"])]
    if pr.get("mode") in ("clean", "punch", "loud"):
        flags += ["--limiter-mode", pr["mode"]]
    if isinstance(pr.get("amount"), (int, float)):
        flags += ["--amount", str(pr["amount"])]
    steps.append(("Release checks on the recorded master", ["qc", path] + (["--target", str(pr["target"])] if "--target" in flags else []), False))
    steps.append(("How it translates (mono, phone, earbuds, car, codecs)", ["translate", path], False))
    steps.append(("Mastering moves, as proposals", ["master", path, "--plan", str(d)] + flags, False))
    run_job("probe", "Review before export", steps, d)
    return {"job": JOB["id"], "dir": str(d)}


def reaper_record(ev, r):
    """REAPER's Record and review (Hypnomix Main's button, through the bridge): the same review as Live's device."""
    if ev.get("ev") == "start":
        return master_record({"state": "start"})
    card = PROBE["hub"].song_card() if PROBE["hub"] else {}
    start, end = float(ev["start"]), float(ev["end"])
    if end - start < 1.0:
        raise RuntimeError("less than a second was played")
    return master_record({"state": "stop", "sig": card.get("sig") or "song", "params": card.get("song") or {}},
                         render=lambda path: r.render_master(start, end, path))


def start_probe_hub():
    try:
        from hypnomix.app.probe import Hub
        h = Hub()
        h.on_record = reaper_record
        PROBE["hub"] = h.start()
        PROBE["error"] = ""
    except Exception as e:                    # the port is taken (another app, or `hypnomix probe listen`)
        from hypnomix.app import probe
        PROBE["error"] = probe.port_in_use_text(probe.probe_port(), e)
    PROBE["tried"] = time.time()


def probe_hub():
    """The hub, starting it again (at most every 5 s) if the port was taken when the app started."""
    if PROBE["hub"] is None and time.time() - PROBE.get("tried", 0) > 5:
        start_probe_hub()
    return PROBE["hub"]


# ---------------------------------------------------------------- native file dialogs, and the file manager
def bounce_file(raw):
    """The recording named in a request: a .wav that is already in this app's own bounces folder, or ValueError."""
    root = (work() / "bounces").resolve()
    try:
        f = Path(str(raw)).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        raise ValueError("not a recording this app made: use the path the app gave when the recording started")
    if f.suffix.lower() != ".wav" or root not in f.parents or not f.is_file():
        raise ValueError("not a recording this app made: use the path the app gave when the recording started")
    return str(f)


from hypnomix.app import picker as PICKER
from hypnomix.app.picker import PickUnavailable
from hypnomix.core import audio_convert as _AC


PICK_KINDS = ("set", "song", "audio", "midi", "folder")
_PICK_PROJECT_EXTS = ("als", "band", "logicx", "rpp", "ardour", "dawproject", "mid", "midi", "ptx", "aaf")
_PICK_SPECS = {
    "set": ("Choose a DAW project or set", [("DAW projects", _PICK_PROJECT_EXTS)]),
    "song": ("Choose a song, project, or audio file",
             [("Projects & audio", _PICK_PROJECT_EXTS + _AC.PICKER_AUDIO_EXTS),
              ("Audio files", _AC.PICKER_AUDIO_EXTS),
              ("DAW projects", _PICK_PROJECT_EXTS)]),
    "audio": ("Choose an audio file", [("Audio", _AC.PICKER_AUDIO_EXTS)]),
    "midi": ("Choose a .mid file", [("MIDI", ("mid", "midi"))]),
}


def chooser_available():
    """Whether Choose… can open anything here: macOS uses osascript, Windows uses PowerShell's system dialogs,
    and other platforms fall back to tkinter. The page leaves the Choose buttons out when it is false (the Path box still works)."""
    return PICKER.available()


def pick(kind):
    """The path the person chose in the system's own chooser, or "" if they cancelled. Raises PickUnavailable (with
    the words to show) when there is no chooser to show: nothing fails silently."""
    if kind not in PICK_KINDS:
        raise ValueError("kind must be one of: " + ", ".join(PICK_KINDS))
    if kind == "folder":
        return PICKER.open_folder("Choose a folder of recordings or stems") or ""
    prompt, filetypes = _PICK_SPECS[kind]
    if sys.platform == "darwin" and kind in ("set", "song"):
        return PICKER.open_file(prompt, filetypes=None, allow_directories=True) or ""
    return PICKER.open_file(prompt, filetypes=filetypes) or ""


def is_windows():
    return os.name == "nt"


def explorer_command(t):
    """What starts Windows Explorer showing `t`: a folder is opened; for a file the quotes go around the path alone
    (explorer /select,"C:\\My Songs\\a.wav"), which is the form Explorer's own documentation uses (not the whole argument in quotes)."""
    return ["explorer", str(t)] if Path(t).is_dir() else f'explorer /select,"{t}"'


def reveal(path):
    """Show a file or folder in the system's file manager. -> (shown, plain words)."""
    t = Path(str(path)).expanduser()
    if not t.exists():
        return False, f"that is not there any more: {t}"
    try:
        if sys.platform == "darwin":
            ok = subprocess.run(["open", "-R", str(t)], capture_output=True, stdin=subprocess.DEVNULL, timeout=30).returncode == 0
        elif is_windows():
            subprocess.Popen(explorer_command(t))      # explorer's own exit code is not meaningful
            ok = True
        else:
            opener = shutil.which("xdg-open")
            if not opener:
                return False, f"there is no file manager to open here (xdg-open is not installed). It is in: {t if t.is_dir() else t.parent}"
            subprocess.Popen([opener, str(t if t.is_dir() else t.parent)])    # the folder, never the file itself (that would run it)
            ok = True
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"the file manager could not be opened ({e}). It is in: {t if t.is_dir() else t.parent}"
    return ok, "" if ok else f"the file manager did not open. It is in: {t if t.is_dir() else t.parent}"


def open_web(url):
    """Open a web page in the person's browser (the one place the app does this for a page: the startup page, and the
    problem report's new-issue page, whose address is fixed in hypnomix/core/report.py). -> True when it was taken."""
    import webbrowser
    return bool(webbrowser.open(url))


def test_hook(path):
    """TESTS ONLY: reached only when HYPNOMIX_TEST_HOOKS=1 is in the environment of the app under test (never set in a normal
    run; the route does not exist otherwise). It makes a real crash on demand: in a request handler, or in a job's own thread."""
    if path == "/api/test/crash":
        raise ZeroDivisionError("a test crash in a request handler")      # not a RuntimeError: those are the app's plain sentences
    if path == "/api/test/jobcrash":
        class Flaky:                                     # the first look at the folders works, the second one (when the job ends) breaks
            n = 0

            def __iter__(self):
                Flaky.n += 1
                if Flaky.n > 1:
                    raise RuntimeError("a test crash in a job thread")
                return iter(())
        run_job("test", "A test job", [("Waiting", lambda: None, True)], watch=Flaky())
        return {"job": JOB["id"]}
    raise ValueError("no such test hook")


# ---------------------------------------------------------------- starting the commands the pages ask for
SCAN_OPTS = ("mix", "ref", "key", "like", "backing")


def set_aside_decisions(d):
    """A re-scan of a project that cannot carry decisions over (only a Live set can): the old answers are kept in a file
    of their own, because their ids would now mean different findings."""
    d = Path(d)
    cur = d / "decisions.json"
    if not cur.exists():
        return []
    from hypnomix.core import atomic
    with atomic.decisions_lock(d):
        n, dest = 1, d / "decisions before re-scan.json"
        while dest.exists():
            n += 1
            dest = d / f"decisions before re-scan {n}.json"
        cur.rename(dest)
    return [f"Your earlier decisions were kept as {dest.name}: this kind of project cannot carry them into a new scan, "
            "and the same id can mean a different finding now."]


def scan_steps(src, d, opts, reused):
    """The job steps for a scan of src into d. A re-scan of a Live set carries the decisions over by what each finding is
    (scan --since); other kinds of project start with fresh decisions and the old ones kept aside."""
    argv = ["scan", str(src), "--out", str(d)]
    since = (reused and src.is_file() and src.suffix.lower() == ".als" and (d / "findings.json").exists()
             and inspect_scan(d)["damage"] is None)            # a damaged results or decisions file cannot be carried over
    if since:
        argv += ["--since", str(d)]
    for k in SCAN_OPTS:
        if opts.get(k):
            argv += [f"--{k}", str(opts[k])]
    if opts.get("quick_mix"):
        argv.append("--quick-mix")
    if opts.get("deep"):
        argv.append("--deep")
    steps = []

    def remember():
        d.mkdir(parents=True, exist_ok=True)
        JOB["prior"] = prior_times(d)                   # what the last scan of this folder took: the estimate for this one
        old_times = (read_json(d / "app-scan.json", {}) or {}).get("times")
        kept = dict({k: opts.get(k) for k in SCAN_OPTS + ("deep", "devices", "quick_mix")}, source=str(src))
        if old_times:
            kept["times"] = old_times
        write_json_atomic(d / "app-scan.json", kept)
        if reused and not since:
            for line in set_aside_decisions(d):
                JOB["log"].append(line)
        for name in ("plugrecs.json", "PLUGRECS.md"):   # the last scan's plug-in advice: if this run's cannot be made,
            try:                                        # the review must not show the old one as if it were new
                (d / name).unlink()
            except OSError:
                pass
    steps.append(("Getting ready", remember, True))
    project = src.suffix.lower() in SET_KINDS if src.is_file() else src.is_dir() and any(src.glob("*.ardour"))      # a project or a Studio session folder, not a folder of recordings
    if project:
        steps.append(("Listing your plug-ins", ["plugins", "--save"], False))
    steps.append(("Scanning (changes nothing)" if not since else "Scanning again, keeping your decisions (changes nothing)", argv, True))
    steps.append(("Keeping the times", lambda: save_times(d), False))
    steps.append(("Building before / after clips", ["ab", str(d)], False))
    steps.append(("Keeping the times of the clips", lambda: save_times(d), False))
    studio = (src.is_file() and src.suffix.lower() == ".ardour") or (src.is_dir() and any(src.glob("*.ardour")))
    devices = bool(opts.get("devices")) and (src.suffix.lower() in (".als", ".rpp") or studio)
    copy = ""
    if devices and src.suffix.lower() == ".als":
        copy = "A copy of the set with the HypnoMix devices on every track"
        steps.append((copy, ["probe", "insert", str(src)], False))
    elif devices and src.suffix.lower() == ".rpp":
        copy = "A copy of the project with the HypnoMix plug-ins on every track"
        steps.append((copy, ["reaper", "probes", "insert", str(src)], False))
    elif devices and studio:
        copy = "A copy of the session with the HypnoMix plug-ins on every track"
        steps.append((copy, ["studiodefaults", str(src)], False))
    if project:
        label, recs = "Recommending plug-ins for each track and Main", ["plugrecs", str(src), "--scan", str(d)]
        if devices:
            def recommend():
                # the HypnoMix devices count as covering Main only when the copy that holds them was really written
                return [(label, recs + ([] if copy_failed(copy) else ["--with-defaults"]), False)]
            steps.append((label, recommend, False))
        else:
            steps.append((label, recs, False))
    return steps


def copy_failed(label):
    """True when this job's step with this label ended with an error (its line in the job's log)."""
    return any(str(line).startswith((f"({label}: exit code", f"{label}: could not be done")) for line in list(JOB["log"]))


def bare_path(raw):
    """A path as people paste it: a file manager's "copy as path" wraps it in quotes, and a dragged file can arrive as file://."""
    s = str(raw).strip()
    pairs = {'"': '"', "'": "'", "\u201c": "\u201d", "\u2018": "\u2019"}
    if len(s) >= 2 and pairs.get(s[0]) == s[-1]:
        s = s[1:-1].strip()
    if s.lower().startswith("file://"):
        from urllib.parse import unquote
        rest = s[7:]
        low = rest.lower()
        if low == "localhost" or low.startswith(("localhost/", "localhost\\")):
            rest = rest[9:] or "/"
        elif rest.startswith(("//", "\\\\")):
            rest = "//" + rest.lstrip("/\\")
        elif rest.startswith(("/", "\\")):
            pass
        elif re.match(r"^[A-Za-z](?::|%3[Aa])(?:[\\/]|$)", rest):
            pass
        elif rest:
            rest = "//" + rest
        s = unquote(rest)
        if re.match(r"^[/\\][A-Za-z]:(?:[\\/]|$)", s):
            s = s[1:]                                    # file:///C:/Music/Song.rpp
    return s


def start_scan(body, title="First pass", folder=None):
    """Scan a Live set, REAPER project, HypnoDAW session or folder. The same path always goes back to its own scan folder
    (that is a re-scan); a different path never shares one, even with the same name."""
    body = dict(body, **{k: bare_path(body[k]) for k in ("source", "mix", "ref", "like", "backing") if isinstance(body.get(k), str)})
    long_name(*(body.get(k) for k in ("source", "mix", "ref", "like", "backing")))
    src = Path(need(body, "source")).expanduser()
    if not src.exists():
        raise ValueError(f"not found: {src}")
    src = src.resolve()
    if src.is_file() and src.suffix.lower() not in SET_KINDS and not _AC.is_audio_file(src):
        raise ValueError(f"{src.name} is not an audio file, Live set (.als), REAPER project (.rpp) or HypnoDAW session (.ardour): "
                         "choose one of those, or a folder of recordings")
    for k in SCAN_OPTS:
        if body.get(k) is not None and not isinstance(body[k], str):
            raise ValueError(f"{k} must be text")
    if JOB["status"] == "running":
        raise RuntimeError("something is already running: wait for it to finish")
    d, reused = (Path(folder), True) if folder else scan_slot(src)         # Re-scan on a song's card goes into that song's own folder
    jid = run_job("scan", f"{title}: {src.name}", scan_steps(src, d, body, reused), d)
    return {"job": jid, "dir": str(d), "reused": reused, "carries_decisions": bool(reused and src.suffix.lower() == ".als")}


def rescan_body(d):
    """The options a scan folder was made with, from what the app kept and what the scan recorded."""
    meta = read_scan_json(d) or {}
    kept = read_json(Path(d) / "app-scan.json", {}) or {}
    src = kept.get("source") or meta.get("set") or (read_json(Path(d) / "findings.json", {}) or {}).get("set") or ""
    if not src:
        raise ValueError("this scan does not say which song it was made from, so it cannot be repeated: choose the song again on the Songs tab")
    body = {k: (kept.get(k) or meta.get(k)) for k in SCAN_OPTS}
    body.update(source=src, deep=bool(kept.get("deep")), devices=bool(kept.get("devices")))
    return body


def own_scan_dir(raw):
    """A folder inside the app's own scan folder (it may be damaged or unfinished: that is when a re-scan is wanted)."""
    d = Path(raw).resolve()
    if (work() / "scan").resolve() not in d.parents or not d.is_dir():
        raise ValueError("not one of this app's scans")
    return d


def start_fix(body):
    d = scan_dir(need(body, "dir"))
    decisions_ok(d)
    p = review_payload(d)
    plan = apply_plan(p["findings"], p["decisions"])
    if plan["blocked"]:
        raise RuntimeError("Tuning is not written into a HypnoDAW session yet, so fix would stop: turn off " + ", ".join(f["id"] for f in plan["blocked"])
                           + " first (the other fixes can go ahead).")
    if not plan["auto"]:
        by_hand = len(plan["manual"])
        raise RuntimeError("Nothing here can be applied automatically" + (
            f": the {by_hand} approved item(s) are by hand. Make the handoff list instead (a checklist and a marker at each spot)."
            if by_hand else ": nothing is approved yet, and nothing is on by default."))
    for k in ("key", "out"):
        if body.get(k) is not None and not isinstance(body[k], str):
            raise ValueError(f"{k} must be text")
    answers = body.get("answers") or []
    if not isinstance(answers, list) or not all(isinstance(x, str) and len(x) <= 300 for x in answers):
        raise ValueError("answers must be a list of short text answers")
    tune_auto = [f for f in plan["auto"] if f.get("tool") == "tune"]
    has_key_source = (
        bool(str(body.get("key") or "").strip())
        or bool((read_scan_json(d) or {}).get("key"))
        or (d / "raw" / "key.json").is_file()
        or (p["kind"] == "ardour" and all(str(f.get("key") or "").strip() for f in tune_auto))
    )
    if tune_auto and not has_key_source:
        raise RuntimeError("Vocal tuning is approved, and it needs the song's key: type it in \"Confirmed key\" (for example F# major), "
                           "or turn the tuning off, then apply.")
    kind, src = p["kind"], Path(p["source"])
    argv = ["fix", str(d), "--approved"]
    out = ""
    if kind != "folder":
        from hypnomix.workflow.scan import safe_output_dir
        target_dir, redirected = safe_output_dir(d, src.parent, "fixed")
        if kind == "ardour" and redirected:
            raise RuntimeError(f"Cannot apply to a HypnoDAW session ({redirected}): a .ardour snapshot must live in the session's own folder to find its audio files.")
        name = clean_out(body.get("out") or p["suggested_out"], kind, src, out_dir=target_dir)
        target = target_dir / name
        if any(writes_set(f, kind) for f in plan["auto"]) and (target.exists() or target.resolve() == src.resolve()):
            where = "in this scan's fixed folder" if redirected else "next to the original"
            raise RuntimeError(f"{name} already exists {where}: choose a new name (nothing is ever overwritten)")
        out = str(target)
        argv += ["--out", out]
    if body.get("key"):
        argv += ["--key", body["key"]]
    for x in answers:
        if x.strip():
            argv += ["--answer", x.strip()]                  # the person's answer to a key question: fix keeps it in the scan
    for flag in ("allow_protected", "stale_ok"):
        if body.get(flag):
            argv.append("--" + flag.replace("_", "-"))
    watch = ([src.parent] if kind != "folder" else []) + [d / "fixed"]
    jid = run_job("fix", f"Applying approved fixes: {d.name}", [("Applying only what you approved", argv, True)], d, watch)
    JOB["out"] = out
    JOB["expect"] = len({f.get("tool") for f in plan["auto"]})        # the tools that will each print a line when they finish
    return {"job": jid, "out": out}


def demo_available():
    from hypnomix import cli
    return "demo" in cli.COMMANDS


def start_demo():
    """A short demo song with planted problems, made in the app's own folder, then scanned."""
    if not demo_available():
        raise ValueError("this version of HypnoMix has no demo song")
    if JOB["status"] == "running":
        raise RuntimeError("something is already running: wait for it to finish")
    root = work() / "demo"
    out, n = root, 1
    while out.exists():
        n += 1
        out = work() / f"demo {n}"

    def after():
        found = None                                   # the command says where: "demo song (folder) written to <path>"
        for line in reversed(JOB["log"]):
            m = re.search(r"demo song \((?:folder|reaper)\) written to (.+?)\s*$", line.strip())
            if m and Path(m[1]).exists():
                found = Path(m[1])
                break
        if found is None:
            found = next(iter(sorted(out.glob("*.rpp")) + sorted(out.glob("*.als")) + sorted(p for p in out.iterdir() if p.is_dir())), None) \
                if out.is_dir() else None
        if found is None:
            raise RuntimeError("the demo did not leave a song I can scan")
        found = found.resolve()
        d, reused = scan_slot(found)
        JOB["dir"] = str(d)
        JOB["title"] = f"First pass: {found.name} (demo)"
        return scan_steps(found, d, {}, reused)
    jid = run_job("scan", "Try it on a demo song", [("Making a short demo song with planted problems", ["demo", "--out", str(out)], True),
                                                    ("Choosing the song to scan", after, True)], out)
    return {"job": jid}


def start_handoff(body):
    d = scan_dir(need(body, "dir"))
    decisions_ok(d)
    ins = inspect_scan(d)
    src = Path((ins["data"] or {}).get("set") or "")
    kind = source_kind(src, (read_scan_json(d) or {}).get("mode", ""))
    watch = [d / "handoff"] + ([src.parent] if kind != "folder" and src.name else [])
    jid = run_job("handoff", f"Handoff list: {d.name}",
                  [("Making the handoff list (your project is not changed)", ["handoff", str(d)], True)], d, watch)
    return {"job": jid}


def start_undo(body):
    d = scan_dir(need(body, "dir"))
    n = whole(body.get("n"), "n", 1, 100000)
    ins = inspect_scan(d)
    src = (ins["data"] or {}).get("set", "")
    kind = source_kind(src, (read_scan_json(d) or {}).get("mode", ""))
    h = read_json(d / "history" / "history.json", {"versions": []}) or {"versions": []}
    row = next((r for r in hist_entries(d, h, kind, src) if r["n"] == n), None)
    if row is None:
        raise ValueError(f"there is no version {n} in this song's history")
    if not row["can_undo"]:
        raise RuntimeError(row["why_not"] or "that version cannot be undone")
    from hypnomix.workflow.scan import safe_output_dir
    target_dir, _ = safe_output_dir(d, Path(src).parent, "fixed")
    jid = run_job("undo", f"Undo version {n}: {d.name}", [(f"Writing {row['undo_name']}: a new set equal to what version {n} started from",
                                                          ["history", str(d), "--undo", str(n)], True)], d, [target_dir])
    return {"job": jid, "writes": row["undo_name"]}


# ---------------------------------------------------------------- http
def security_headers(nonce=None):
    """On every response: the page cannot be framed, nothing it loads can run unless it is ours, nothing is sniffed."""
    site = "https://hypnomix.bradfieldenterprises.org"
    csp = "; ".join([
        "default-src 'self'", "object-src 'none'", "base-uri 'none'", "frame-ancestors 'none'", "form-action 'self'",
        "connect-src 'self' ws://127.0.0.1:* ws://localhost:*", f"img-src 'self' data: {site}", f"media-src 'self' blob: {site}",
        "style-src 'self' 'unsafe-inline'", "script-src 'self'" + (f" 'nonce-{nonce}'" if nonce else ""),
        "script-src-attr 'none'"])             # no inline handlers (onclick=...) anywhere in the app: listeners only
    return {"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
            "Cross-Origin-Resource-Policy": "same-origin", "Content-Security-Policy": csp}


def state_reply(state, had=None):
    """The state, with `rev` (a short digest of all of it) added. The page asks again every second or so and says which rev it
    has (`?rev=`): when nothing changed the answer is `{"rev": ..., "same": true}`, a few bytes, not every song's row again."""
    import hashlib
    body = json.dumps(state, default=str)                   # (as the answer was always written: same keys, same order)
    rev = hashlib.blake2b(body.encode("utf-8"), digest_size=8).hexdigest()
    if had == rev:
        return {"rev": rev, "same": True}
    return (body[:-1] + f', "rev": "{rev}"' + "}").encode("utf-8")


GZIP_MIN = 4096                                   # a smaller answer is not worth compressing
GZIP_TYPES = ("application/json", "text/javascript", "text/css", "text/plain", "text/html", "image/svg+xml")
_STATIC_RESP_CACHE_MAX = 192
_STATIC_RESP_LOCK = threading.Lock()
_STATIC_RESP_CACHE = {}   # (url_path, ctype) -> [raw_bytes, raw_len, etag_raw, etag_gz, gz_bytes]
_STATIC_FILE_LOCK = threading.Lock()
_STATIC_FILE_CACHE = {}   # str(path) -> (mtime_ns, size, raw_bytes)


WORKSPACE_FILES = ("/workspace.js", "/workspace.css", "/workchat.js", "/onboarding.js")


def _read_static_file_cached(path):
    """Mtime+size validated file read so repeated GET /review.js (etc.) skip disk reads and trigger O(1) ETag/gzip cache hits."""
    key = str(path)
    st = os.stat(key)
    sig = (st.st_mtime_ns, st.st_size)
    with _STATIC_FILE_LOCK:
        hit = _STATIC_FILE_CACHE.get(key)
        if hit is not None and hit[0] == sig:
            return hit[1]
    data = Path(key).read_bytes()
    with _STATIC_FILE_LOCK:
        if len(_STATIC_FILE_CACHE) >= _STATIC_RESP_CACHE_MAX:
            _STATIC_FILE_CACHE.clear()
        _STATIC_FILE_CACHE[key] = (sig, data)
    return data


def is_text_type(ctype):
    return str(ctype or "").split(";")[0].strip().lower() in GZIP_TYPES


STATIC_TYPES = ("text/javascript", "application/javascript", "text/css")


def _static_etag_eligible(path, code, ctype, extra):
    p = urlparse(path).path
    if code != 200 or p.startswith("/api/") or p in ("/", "/daw", "/daw/", "/m4l-chat", "/m4l-chat/"):
        return None
    base = str(ctype or "").split(";")[0].strip().lower()
    if base not in STATIC_TYPES and not base.startswith(("image/", "font/")):
        return None
    for k, v in (extra or {}).items():
        if k.lower() in ("content-range", "set-cookie", "content-encoding") or (k.lower() == "cache-control" and str(v).strip() != "no-cache"):
            return None
    return p


def static_etag(path, code, ctype, body, extra, gzipped):
    """The strong ETag (a hash of the file's bytes) for a page's own script, style sheet or picture, else None.
    Pages (HTML, which carry the per-start token), every /api/ answer and anything with a Cache-Control of its own
    (other than no-cache) are left out: they stay no-store. The hash changes with the content, so an update shows at once."""
    if _static_etag_eligible(path, code, ctype, extra) is None:
        return None
    h = hashlib.blake2b(bytes(body), digest_size=16).hexdigest()
    return '"%s%s"' % (h, "-gz" if gzipped else "")


def static_unchanged(header, etag):
    """Does an If-None-Match header name this ETag (or *)?"""
    if not header:
        return False
    for part in str(header).split(","):
        part = part.strip()
        if part == "*" or part == etag or (part.startswith("W/") and part[2:] == etag):
            return True
    return False


def accepts_gzip(accept):
    """Fast check whether an Accept-Encoding header permits gzip (q > 0) without compressing anything."""
    if not accept:
        return False
    s = str(accept)
    if "gzip" not in s.lower():
        return False
    for part in s.split(","):
        name, _, params = part.strip().partition(";")
        if name.strip().lower() in ("gzip", "x-gzip"):
            if params:
                q = re.search(r"q\s*=\s*([\d.]+)", params)
                try:
                    if q and float(q.group(1)) <= 0:
                        return False
                except ValueError:
                    return False
            return True
    return False


def gzip_body(body, ctype, accept):
    """The answer gzip-compressed (bytes) when it is a big text one (JSON, script) and the browser's Accept-Encoding takes
    gzip; else None. The same bytes come out of a browser's inflate, so nothing the page reads changes. A review of a
    big scan is megabytes of repeated words: about a tenth of that goes over the wire."""
    if len(body) < GZIP_MIN or not is_text_type(ctype) or not accepts_gzip(accept):
        return None
    return gzip.compress(bytes(body), compresslevel=5, mtime=0)


def merge_vary(existing, *tokens):
    """One Vary value holding every header name in `existing` (a Vary value, or None) plus `tokens`, in order and
    without repeats (names compare case-insensitively). A style sheet that differs per browser says Vary: User-Agent;
    gzipping it must add Accept-Encoding to that, never replace it, or a cache hands one browser's sheet to another.
    "*" stays "*" on its own."""
    names, seen = [], set()
    for part in [str(existing or "")] + [str(t or "") for t in tokens]:
        for name in part.split(","):
            name = name.strip()
            if not name or name.lower() in seen:
                continue
            if name == "*":
                return "*"
            seen.add(name.lower())
            names.append(name)
    return ", ".join(names)


def _extra_vary(extra):
    """The Vary value a handler put in its own extra headers, or None."""
    for k, v in (extra or {}).items():
        if str(k).lower() == "vary":
            return v
    return None


class _ReadDeadlineWatchdog:
    """Single shared daemon watchdog replacing per-request threading.Timer OS thread creation.

    Provides exact slow-drip READ_SECONDS protection with O(1) arm/disarm and zero per-request threads.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._seq = 0
        self._deadlines = {}   # token -> (monotonic_deadline, cb)
        self._next_wake = None
        self._started = False

    def _ensure_started(self):
        if not self._started:
            self._started = True
            t = threading.Thread(target=self._run, name="hypnomix-read-watchdog", daemon=True)
            t.start()

    def arm(self, seconds, cb):
        deadline = time.monotonic() + max(0.01, float(seconds))
        with self._cond:
            self._ensure_started()
            self._seq += 1
            tok = self._seq
            self._deadlines[tok] = (deadline, cb)
            if self._next_wake is None or deadline < self._next_wake:
                self._next_wake = deadline
                self._cond.notify()
            return tok

    def disarm(self, tok):
        if tok is None:
            return
        with self._lock:
            self._deadlines.pop(tok, None)

    def _run(self):
        while True:
            expired = []
            with self._cond:
                while not self._deadlines:
                    self._next_wake = None
                    self._cond.wait()
                now = time.monotonic()
                earliest = None
                for tok, (dl, cb) in list(self._deadlines.items()):
                    if dl <= now:
                        expired.append(cb)
                        self._deadlines.pop(tok, None)
                    elif earliest is None or dl < earliest:
                        earliest = dl
                if not expired and earliest is not None:
                    self._next_wake = earliest
                    self._cond.wait(timeout=max(0.005, earliest - now))
                    continue
                self._next_wake = earliest
            for cb in expired:
                try:
                    cb()
                except Exception:
                    pass


_READ_WATCHDOG = _ReadDeadlineWatchdog()


_M4L_EXACT = frozenset(
    {"/m4l-chat", "/m4l-chat/", "/m4l-arranger", "/m4l-arranger/", "/m4l-remixer", "/m4l-remixer/"}
)
_M4L_PREFIXES = (
    "/api/m4l/",
    "/api/live/",
    "/api/probe/",
    "/api/align/",
    "/api/master/",
    "/api/ab/",
)
_DAW_MOD = None


_M4L_ALWAYS_PREFIXES = ("/api/m4l/",)     # the device's own chat surface (a jweb page inside Live): always a device
_M4L_CLIENTS = frozenset({"m4l", "max", "maxforlive", "max-for-live", "device", "live-device"})


def _hdr(headers, name):
    try:
        return str((headers or {}).get(name) or "").strip()
    except Exception:
        return ""


def _is_m4l_request(path, headers=None):
    """True when this request comes from a Max for Live device (so the Studio engine should pause).

    The devices (hypnomix/app/device.py, aligndevice.py, probe.py, masterchain.py) call through Max's own
    XMLHttpRequest, which sends no browser fetch metadata. The app's own pages (the main app's Review, Probe and
    Align panels, the DAW view) are browser pages: they always send Sec-Fetch-* and/or Origin/Referer. So the shared
    routes (/api/ab/, /api/master/, /api/align/, /api/probe/, /api/live/) pause only for a caller without those
    markers, or for a browser page loaded inside a device (Referer /m4l-chat). /m4l-chat and /api/m4l/ are only ever
    the device. An explicit X-HypnoMix-Client header (m4l | anything else) settles it either way."""
    if not (path in _M4L_EXACT or path.startswith(_M4L_PREFIXES)):
        return False
    client = _hdr(headers, "X-HypnoMix-Client").lower()
    if client:
        return client in _M4L_CLIENTS
    if path in _M4L_EXACT or path.startswith(_M4L_ALWAYS_PREFIXES):
        return True
    referer = _hdr(headers, "Referer")
    if referer:
        try:
            rpath = urlparse(referer).path or ""
        except ValueError:
            rpath = ""
        if rpath in _M4L_EXACT or rpath.startswith(("/m4l-chat", "/m4l-arranger", "/m4l-remixer")):
            return True
    if (_hdr(headers, "Sec-Fetch-Site") or _hdr(headers, "Sec-Fetch-Mode") or _hdr(headers, "Origin")
            or referer):
        return False                        # a browser page of the app itself (Review's remake, the Probe panel, ...)
    return True


_V170_ROUTES = None
_V170_AUDIO = frozenset({".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a"})


def _v170_route(method, path, body):
    """Tune & Align and Chord Track routes (v1.7.0) -> (status, payload) or None when the path is not theirs.
    Output paths must carry the right extension and the session must be an existing folder; bad input is a 400."""
    global _V170_ROUTES
    if not (path.startswith("/api/daw/tune-align/") or path.startswith("/api/daw/chord-track/") or path.startswith("/api/daw/lyrics/")):
        return None
    if _V170_ROUTES is None:
        from hypnomix.app import daw_chord_track as _CT, daw_lyrics as _LY, daw_tune_align as _TA
        _V170_ROUTES = {**_TA.get_routes(), **_CT.get_routes(), **_LY.get_routes()}
    fn = _V170_ROUTES.get((method, path))
    if fn is None:
        return 405 if any(p == path for _, p in _V170_ROUTES) else 404, {"error": "not here"}
    body = body if isinstance(body, dict) else {}
    out = body.get("out")
    if out:
        want = ".wav" if path.startswith("/api/daw/tune-align/") else (".txt" if path.startswith("/api/daw/lyrics/") else ".mid")
        if not isinstance(out, str) or Path(out).suffix.lower() != want:
            return 400, {"error": f"the output file must end in {want}"}
    for key, needed in (("path", path.endswith(("/analyze", "/apply", "/preview", "/detect"))),
                        ("guide", path.startswith("/api/daw/tune-align/") and path.endswith("/align") and body.get("guide_onsets") is None)):          # every audio file the request names is checked
        src = body.get(key)
        if src is None and not needed:
            continue
        if isinstance(src, str) and src.strip() and not re.search(r"[/\\]", src.strip()):
            # the engine names a clip's file without its folder (and the page loses the full path on a full reload):
            # find it in the open session's audio folders (no traversal; never outside the session)
            try:
                from hypnomix.app import daw as _dw
                src = str(_dw._resolve_audio_to_midi_path(src.strip(), session_dir=body.get("session") or body.get("session_dir")))
                body[key] = src
            except (OSError, ValueError):
                pass
        sp = Path(src) if isinstance(src, str) and src else None
        if sp is None or not sp.is_absolute() or sp.suffix.lower() not in _V170_AUDIO or not sp.is_file():
            return 400, {"error": "choose an audio file (WAV, AIFF, FLAC, MP3, OGG or M4A) from your session"}
    sess = body.get("session")
    if path.endswith(("/get", "/save")) and not (isinstance(sess, str) and sess and Path(sess).is_dir()):
        return 400, {"error": "open a session first"}
    try:
        return 200, fn(body)
    except (KeyError, TypeError, ValueError, FileNotFoundError) as e:
        return 400, {"error": str(e) or type(e).__name__}
    except Exception as e:                                    # unreadable audio: libsndfile / audioread errors
        if not (isinstance(e, (OSError, RuntimeError, EOFError))
                or type(e).__name__ == "AudioReadError"
                or type(e).__module__.startswith(("audioread", "soundfile", "librosa"))):
            raise
        return 400, {"error": f"that audio file could not be read ({str(e)[:160] or type(e).__name__})"}


def _tune_align_preview_file(name):
    """The WAV a Tune & Align preview wrote, or None: only a file called preview.wav inside a
    `hypnomix-tunealign-preview-*` folder of the system temp folder is ever served."""
    try:
        f = Path(str(name)).resolve()
        import tempfile
        tmp = Path(tempfile.gettempdir()).resolve()
        if f.name == "preview.wav" and f.parent.parent == tmp and f.parent.name.startswith("hypnomix-tunealign-preview-") \
                and f.is_file():
            return f
    except (OSError, ValueError, TypeError):
        pass
    return None


def _pause_for_m4l_if_needed(path, headers=None):
    """Shut down `hypnomix-engine` asynchronously whenever a Max for Live device connects (never for the app's own
    pages calling the same routes: see _is_m4l_request)."""
    global _DAW_MOD
    if _is_m4l_request(path, headers):
        dw = _DAW_MOD
        if dw is None:
            from hypnomix.app import daw as dw
            _DAW_MOD = dw
        dw.pause_engine_for_m4l("m4l")


def _sanitize_json_value(obj):
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_json_value(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_json_value(v) for v in obj]
    if isinstance(obj, tuple):
        return [_sanitize_json_value(v) for v in obj]
    return obj


def _json_dumps_safe(obj, **kwargs):
    try:
        return json.dumps(obj, allow_nan=False, **kwargs)
    except ValueError as exc:
        if "not JSON compliant" not in str(exc):
            raise
        return json.dumps(_sanitize_json_value(obj), allow_nan=False, **kwargs)


def make_handler(port):
    from hypnomix.app.ui import PAGE
    origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        timeout = IDLE_SECONDS
        disable_nagle_algorithm = True
        _timer = _nonce = None

        def handle_one_request(self):
            """Wait up to IDLE_SECONDS for a request to begin; once it has, READ_SECONDS to receive all of it (a client
            that sends one byte a minute holds nothing for long). The clock stops when the request has been read, so a
            slow answer (a file dialog, a job starting) is never cut."""
            try:
                if not self.rfile.peek(1):                      # the client hung up, or sent nothing for IDLE_SECONDS
                    self.close_connection = True
                    return
                self._timer = _READ_WATCHDOG.arm(READ_SECONDS, self._give_up)
                super().handle_one_request()
            except (OSError, ValueError):                       # a reset, or the clock ran out mid-request
                self.close_connection = True
            finally:
                self._disarm()

        def _give_up(self):
            try:
                self.connection.shutdown(socket.SHUT_RDWR)      # whatever is blocked reading the request wakes up and ends
            except OSError:
                pass

        def _disarm(self):
            t, self._timer = self._timer, None
            if t is not None:
                _READ_WATCHDOG.disarm(t)

        def end_headers(self):
            for k, v in security_headers(self._nonce).items():     # on everything: pages, data, refusals and the library's own error pages
                self.send_header(k, v)
            self._nonce = None
            super().end_headers()

        def _drain_unread_body(self):
            """Before a refusal closes the connection, take (at most 64 KB of) a body nobody read: closing a socket with
            unread bytes makes Windows reset it, and the client then never sees the refusal. Never waits for bytes that
            are not already on their way (0.2 s at most)."""
            chunked = bool(self.headers.get("Transfer-Encoding"))   # no length to count down: take what is on its way, up to the cap
            try:
                left = int((self.headers.get("Content-Length") or "0").strip()[:12] or 0)
            except (TypeError, ValueError):
                if not chunked:
                    return
                left = 0
            if chunked:
                left = 64 * 1024
            left, end = min(left, 64 * 1024), time.monotonic() + 0.2
            try:
                while left > 0 and time.monotonic() < end:
                    if not select.select([self.connection], [], [], 0.05)[0]:
                        break
                    got = self.connection.recv(min(left, 8192))
                    if not got:
                        break
                    left -= len(got)
                    if chunked and got.endswith(b"0\r\n\r\n"):    # the last chunk: the whole body is in
                        break
            except (OSError, ValueError):
                pass

        def send(self, code, body, ctype="application/json", extra=None, nonce=None, close=False):
            if close and code >= 400 and self.command in ("POST", "PUT", "DELETE", "PATCH"):
                self._drain_unread_body()
            if not isinstance(body, (bytes, bytearray)):
                body = _json_dumps_safe(body, default=str).encode("utf-8")
            has_ce_or_cr = bool(extra) and any(k.lower() in ("content-encoding", "content-range") for k in extra)
            accept = self.headers.get("Accept-Encoding")
            want_gz = code == 200 and not has_ce_or_cr and len(body) >= GZIP_MIN and is_text_type(ctype) and accepts_gzip(accept)
            etag_path = _static_etag_eligible(self.path, code, ctype, extra) if self.command == "GET" else None
            etag = None
            packed = None

            if etag_path is not None:
                cache_key = (etag_path, ctype)
                with _STATIC_RESP_LOCK:
                    entry = _STATIC_RESP_CACHE.get(cache_key)
                if entry is not None and entry[0] is body:
                    etag = entry[3] if want_gz else entry[2]
                else:
                    h_hex = hashlib.blake2b(bytes(body), digest_size=16).hexdigest()
                    etag_raw = f'"{h_hex}"'
                    etag_gz = f'"{h_hex}-gz"'
                    gz_cached = entry[4] if (entry is not None and entry[2] == etag_raw) else None
                    entry = [body, len(body), etag_raw, etag_gz, gz_cached]
                    with _STATIC_RESP_LOCK:
                        if len(_STATIC_RESP_CACHE) >= _STATIC_RESP_CACHE_MAX:
                            _STATIC_RESP_CACHE.clear()
                        _STATIC_RESP_CACHE[cache_key] = entry
                    etag = etag_gz if want_gz else etag_raw

                if static_unchanged(self.headers.get("If-None-Match"), etag):
                    self.send_response(304)                  # the browser's copy is the file: no body, zero gzip
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Vary", merge_vary(_extra_vary(extra), "Accept-Encoding"))
                    self._nonce = nonce
                    self.end_headers()
                    return

                if want_gz:
                    packed = entry[4]
                    if packed is None:
                        packed = gzip.compress(bytes(body), compresslevel=5, mtime=0)
                        entry[4] = packed
            elif want_gz:
                packed = gzip.compress(bytes(body), compresslevel=5, mtime=0)

            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if packed is not None:                      # a big text answer, to a browser that said it takes gzip
                body = packed
                self.send_header("Content-Encoding", "gzip")
            vary = merge_vary(_extra_vary(extra), "Accept-Encoding" if is_text_type(ctype) else None)
            if vary:                                    # the handler's own Vary (e.g. User-Agent) kept, merged with ours
                self.send_header("Vary", vary)
            self.send_header("Content-Length", str(len(body)))
            if etag:                                    # a page's own script, style or picture: kept, but asked about every time
                self.send_header("ETag", etag)
            if not any(k.lower() == "cache-control" for k in (extra or {})) and not etag:
                self.send_header("Cache-Control", "no-store")
            elif etag and not any(k.lower() == "cache-control" for k in (extra or {})):
                self.send_header("Cache-Control", "no-cache")
            self._nonce = nonce
            for k, v in (extra or {}).items():
                if str(k).lower() != "vary":            # sent once above, merged
                    self.send_header(k, v)
            if close:                         # an early refusal: the request body was not read, so end the connection
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            self.wfile.write(body)

        def local(self, page=False):
            """Is this a request from this computer's own browser tab, or a client that sends no browser headers?
            A browser says where a request came from (Sec-Fetch-Site): from another website it may only open the page."""
            host = (self.headers.get("Host") or "").split(":")[0]
            o = self.headers.get("Origin")
            if host not in ("127.0.0.1", "localhost") or not (o is None or o in origins):
                return False
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                return bool(page) and self.headers.get("Sec-Fetch-Mode") == "navigate" \
                    and self.headers.get("Sec-Fetch-Dest") in (None, "document")
            return True

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            self._disarm()                                       # a GET has no body: the request has arrived
            if not self.local(page=u.path == "/"):
                return self.send(403, {"error": "this computer only"}, close=True)
            if u.path.startswith("/api/remix/"):                 # the Listening Zone (listening_api.py)
                return self.listening(u)
            try:
                from hypnomix.app import access as AC
                if u.path == "/":
                    from hypnomix.app import daw as DW
                    nonce = secrets.token_urlsafe(16)               # the page's one inline script carries this; nothing else may run
                    if AC.ask_code_enabled() and not AC.is_authorized(self.headers, TOKEN):
                        AC.issue_unlock_code(port=port)
                        return self.send(200, AC.unlock_page("/", nonce, port=port).encode(), "text/html; charset=utf-8", nonce=nonce)
                    extra = None if AC.has_valid_cookie(self.headers) else {"Set-Cookie": AC.session_cookie_header(AC.new_session())}
                    # DAW mode opens /daw/ directly; on a first launch /daw/ presents the guided setup as a modal overlay
                    html = PAGE.replace("__TOKEN__", TOKEN).replace("__DAWMODE__", "true" if DW.STATE["daw"] else "false")
                    html = html.replace("<script>", f'<script nonce="{nonce}">')
                    return self.send(200, html.encode(), "text/html; charset=utf-8", extra=extra, nonce=nonce)
                if u.path == "/favicon.ico":
                    return self.send(200, FAVICON_SVG, "image/svg+xml", {"Cache-Control": "public, max-age=86400"})
                if u.path == "/api/daw/meters":     # DAW mode: the engine's meter stream (a WebSocket), same origin, cookie or header
                    from hypnomix.app import daw as DW, daw_meters as DM
                    return DM.relay(self, q, TOKEN, DW.ENGINE)
                if u.path in ("/daw", "/daw/") and AC.ask_code_enabled() and not AC.is_authorized(self.headers, TOKEN):
                    AC.issue_unlock_code(port=port)
                    nonce = secrets.token_urlsafe(16)
                    return self.send(200, AC.unlock_page(u.path, nonce, port=port).encode(), "text/html; charset=utf-8", nonce=nonce)
                if u.path == "/studio-link":                    # Studio Link's switch, pairing code and devices (studio_link.py)
                    nonce = secrets.token_urlsafe(16)
                    if AC.ask_code_enabled() and not AC.is_authorized(self.headers, TOKEN):
                        AC.issue_unlock_code(port=port)
                        return self.send(200, AC.unlock_page(u.path, nonce, port=port).encode(), "text/html; charset=utf-8", nonce=nonce)
                    from hypnomix.app import studio_link as SL
                    extra = None if AC.has_valid_cookie(self.headers) else {"Set-Cookie": AC.session_cookie_header(AC.new_session())}
                    html = SL.PAGE.replace("__TOKEN__", TOKEN).replace("<script>", f'<script nonce="{nonce}">')
                    return self.send(200, html.encode(), "text/html; charset=utf-8", extra=extra, nonce=nonce)
                if u.path == "/api/studio-link":                # it shows the pairing code: only ever with the token or cookie
                    if not AC.is_authorized(self.headers, TOKEN):
                        return self.send(403, {"error": "open the app's own page to do this"})
                    from hypnomix.app import studio_link as SL
                    return self.send(200, SL.link(port, _READ_WATCHDOG).status())
                if AC.ask_code_enabled() and AC.route_requires_token("GET", u.path) and not AC.is_authorized(self.headers, TOKEN):
                    return self.send(403, {"error": "open the app's own page to do this"})
                if u.path in _M4L_EXACT and AC.ask_code_enabled() and not AC.is_authorized(self.headers, TOKEN):
                    AC.issue_unlock_code(port=port)
                    nonce = secrets.token_urlsafe(16)
                    return self.send(200, AC.unlock_page(u.path, nonce, port=port).encode(), "text/html; charset=utf-8", nonce=nonce)
                _pause_for_m4l_if_needed(u.path, self.headers)
                if u.path in ("/m4l-arranger", "/m4l-arranger/") or u.path.startswith("/api/m4l/arranger/"):
                    from hypnomix.app import m4l_arranger_ui as MAU
                    r = MAU.handle_get(u.path, q, TOKEN)
                    if r:
                        if u.path in ("/m4l-arranger", "/m4l-arranger/") and not AC.has_valid_cookie(self.headers):
                            r = list(r)
                            while len(r) < 4:
                                r.append(None)
                            r[3] = dict(r[3] or {}, **{"Set-Cookie": AC.session_cookie_header(AC.new_session())})
                        return self.send(*r)
                if u.path in ("/m4l-remixer", "/m4l-remixer/") or u.path.startswith("/api/m4l/remixer/"):
                    from hypnomix.app import m4l_remixer_ui as MRU
                    r = MRU.handle_get(u.path, q, TOKEN)
                    if r:
                        if u.path in ("/m4l-remixer", "/m4l-remixer/") and not AC.has_valid_cookie(self.headers):
                            r = list(r)
                            while len(r) < 4:
                                r.append(None)
                            r[3] = dict(r[3] or {}, **{"Set-Cookie": AC.session_cookie_header(AC.new_session())})
                        return self.send(*r)
                if u.path in ("/m4l-chat", "/m4l-chat/") or u.path.startswith("/api/m4l/"):
                    from hypnomix.app import m4l_chat_ui as MCU
                    r = MCU.handle_get(u.path, q, TOKEN)
                    if r:
                        if u.path in ("/m4l-chat", "/m4l-chat/") and not AC.has_valid_cookie(self.headers):
                            r = list(r)
                            while len(r) < 4:
                                r.append(None)
                            r[3] = dict(r[3] or {}, **{"Set-Cookie": AC.session_cookie_header(AC.new_session())})
                        return self.send(*r)
                if u.path.startswith("/api/daw/tempo-map/"):    # v2.3.0 tempo map & live follow (page token)
                    if not AC.is_authorized(self.headers, TOKEN):
                        return self.send(403, {"error": "open the app's own page to do this"})
                    from hypnomix.app import daw_tempo_map as DTM
                    if u.path == "/api/daw/tempo-map/audio":
                        return self.send(*DTM.preview_audio_response(q.get("f") if isinstance(q, dict) else None, self.headers.get("Range")))
                    r = DTM.handle("GET", u.path, dict(q) if isinstance(q, dict) else {})
                    if r:
                        return self.send(*r)
                if u.path.startswith(("/api/daw/tune-align/", "/api/daw/chord-track/", "/api/daw/lyrics/")):   # v1.7.0+ tools (page token)
                    if not AC.is_authorized(self.headers, TOKEN):
                        return self.send(403, {"error": "open the app's own page to do this"})
                    if u.path == "/api/daw/tune-align/audio":     # a Tune & Align preview render, for the page to play
                        pv = _tune_align_preview_file(q.get("f") if isinstance(q, dict) else None)
                        if pv is None:
                            return self.send(404, {"error": "that preview is gone: press Play again"})
                        return self.send(200, pv.read_bytes(), "audio/wav")
                    return self.send(*_v170_route("GET", u.path, dict(q) if isinstance(q, dict) else {}))
                if u.path.startswith("/api/daw/slice-sampler/"):   # Slice-to-HypnoSampler preview audio & modes (page token)
                    if not AC.is_authorized(self.headers, TOKEN):
                        return self.send(403, {"error": "open the app's own page to do this"})
                    from hypnomix.app import daw_slice_sampler as DSS
                    r = DSS.handle_get(u.path, q)
                    if r:
                        return self.send(*r)
                if u.path == "/api/daw/separate-stems/batch" and not AC.is_authorized(self.headers, TOKEN):   # names files and songs
                    return self.send(403, {"error": "open the app's own page to do this"})
                if u.path == "/api/daw/fx-chains":          # the FX chain / plug-in preset library (always the page's token)
                    if not AC.is_authorized(self.headers, TOKEN):
                        return self.send(403, {"error": "open the app's own page to do this"})
                    from hypnomix.app import daw_chains as FXC
                    return self.send(*FXC.handle("GET", u.path, q))
                if u.path == "/api/daw/phaseit/status" or u.path == "/api/daw/synth-patches" or u.path.startswith("/api/daw/synth-patches/"):
                    if not AC.is_authorized(self.headers, TOKEN):
                        return self.send(403, {"error": "open the app's own page to do this"})
                if u.path == "/api/daw/push/stream":
                    return self.push_event_stream(q)
                if u.path.startswith("/api/daw/hypnojam/") or u.path == "/api/daw/separate-stems/status":
                    from hypnomix.app import daw as DW
                    r = DW.handle_get(u.path, q, TOKEN, headers=self.headers)
                    if r:
                        return self.send(*r)
                if u.path == "/daw" or u.path.startswith("/daw/") or u.path.startswith("/api/daw/"):   # DAW mode (an import's status needs its random job id)
                    from hypnomix.app import daw as DW
                    r = DW.handle_get(u.path, q, TOKEN, headers=self.headers, **self.collab_caller(u.path))   # the page comes with its own nonce
                    if r:
                        if u.path in ("/daw", "/daw/") and not AC.has_valid_cookie(self.headers):
                            r = list(r)
                            while len(r) < 4:
                                r.append(None)
                            r[3] = dict(r[3] or {}, **{"Set-Cookie": AC.session_cookie_header(AC.new_session())})
                            return self.send(*r)
                        return self.send(*r)
                if u.path.startswith("/api/dawreview/"):  # the DAW view's Review on the engine's session
                    from hypnomix.app import dawreview as DRV
                    r = DRV.handle_get(sys.modules[__name__], u.path, q)
                    if r:
                        return self.send(*r)
                if u.path == "/api/state":
                    from hypnomix.workflow import prefs as P
                    pr = P.load()
                    live_dev = time.time() - LIVE["seen"] < 3.0
                    live_tr, live_port = live_transport_status(live_device=live_dev)
                    return self.send(200, state_reply(dict(
                        scans=scans(), prefs=P.summary(pr), unanswered=len(P.unanswered(pr)), home=str(work()), daw=P.daw(pr),
                        job=dict({k: JOB[k] for k in ("id", "status", "title", "kind", "dir", "step", "stopped")}, has_review=_has_review(JOB["dir"])),
                        live=live_dev or bool(live_tr), live_transport=live_tr, live_port=live_port,
                        mac=sys.platform == "darwin", platform=sys.platform,
                        demo=demo_available(), chooser=chooser_available(), commands_rev=commands_rev()), q.get("rev")))
                if u.path == "/api/commands":            # sent once: /api/state says (commands_rev) when it changes
                    return self.send(200, dict(rev=commands_rev(), commands=command_list()))
                if u.path == "/api/job":
                    since = whole(q.get("since", 0), "since", 0)
                    extra = {}
                    if JOB["kind"] == "handoff" and JOB["status"] == "done" and JOB["dir"]:
                        t = Path(JOB["dir"]) / "handoff" / "HANDOFF.md"
                        extra["text"] = t.read_text(errors="replace", encoding="utf-8")[:30000] if t.is_file() else ""
                    total, lines, skipped = log_since(since)
                    return self.send(200, dict(id=JOB["id"], status=JOB["status"], title=JOB["title"], kind=JOB["kind"],
                                               dir=JOB["dir"], step=JOB["step"], total=total, log=lines, skipped=skipped, keeps=LOG_KEEP,
                                               stopped=JOB["stopped"], files=[dict(name=Path(f).name, path=f, folder=str(Path(f).parent)) for f in JOB["files"]],
                                               reason=JOB["reason"], out=JOB["out"], progress=job_progress(), **extra))
                if u.path.startswith("/api/review/guided/"):
                    from hypnomix.app import guided_review as GR
                    r = GR.handle_get(u.path, q)
                    if r:
                        return self.send(*r)
                if u.path == "/api/review":
                    d = scan_dir(need(q, "dir"))
                    if LIVE["dir"] != str(d):
                        LIVE.update(dir=str(d), cursor=-1)
                    return self.send(200, review_payload(d))
                if u.path == "/api/fix/result":
                    return self.send(200, fix_result(scan_dir(need(q, "dir"))))
                if u.path == "/api/history":            # every apply of this song, fed by `hypnomix history DIR --json`
                    d = scan_dir(need(q, "dir"))
                    ins = inspect_scan(d)
                    src = (ins["data"] or {}).get("set", "")
                    kind = source_kind(src, (read_scan_json(d) or {}).get("mode", ""))
                    note = ""
                    try:
                        from hypnomix.core import tools
                        r = subprocess.run([sys.executable, "-m", "hypnomix.cli", "history", str(d), "--json"], cwd=str(work()),
                                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=cli_env(), **tools.no_window_kwargs())
                        h = json.loads(r.stdout)
                    except (OSError, ValueError, subprocess.TimeoutExpired):
                        h = read_json(d / "history" / "history.json", {"versions": []}) or {"versions": []}
                        note = "The history command did not answer, so this is read straight from the saved history file."
                    return self.send(200, dict(entries=hist_entries(d, h, kind, src), kind=kind, note=note))
                if u.path == "/api/prefs":
                    from hypnomix.workflow import prefs as P
                    pr = P.load()
                    setup_daw = P.setup_daw()                               # an unanswered DAW question shows Setup's answer, not a fixed "live"
                    return self.send(200, [dict(q_, value=P.get(pr, q_["key"]),
                                                **({"default": setup_daw} if q_["key"] == "tools.daw" and setup_daw else {}))
                                           for q_ in P.QUESTIONS])
                if u.path == "/api/help":
                    from hypnomix import cli
                    if q.get("cmd") not in cli.COMMANDS or q["cmd"] in HIDDEN:
                        return self.send(404, {"error": "unknown command"})
                    return self.send(200, {"help": command_help(q["cmd"])})
                if u.path.startswith("/api/master/chain"):  # HypnomixMain's mastering chain templates
                    from hypnomix.app import masterchain as MC
                    r = MC.handle_get(u.path, q)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/align/"):       # the Align device (hypnomix aligndevice)
                    from hypnomix.app import align as AL
                    r = AL.handle_get(u.path, q)
                    if r:
                        return self.send(*r)
                if u.path in ("/wiki.js", "/api/wiki", "/api/wiki/index", "/api/wiki/search", "/api/wiki/article") or u.path.startswith("/wiki/assets/"):
                    from hypnomix.app import wiki as WK             # the Wiki tab: the site's articles, offline
                    r = WK.handle_get(u.path, q, self.headers)
                    if r:
                        return self.send(*r)
                if u.path == "/store.js" or u.path.startswith("/api/store/"):   # the Store tab: free plug-ins and sounds
                    from hypnomix.app import store as ST
                    r = ST.handle_get(u.path, q)
                    if r:
                        return self.send(*r)
                if u.path in ("/report.js", "/api/report/preview", "/api/crashes"):   # reporting a problem (nothing is sent by the app)
                    from hypnomix.app import reporting as RP
                    r = RP.handle_get(sys.modules[__name__], u.path, q)
                    if r:
                        return self.send(*r)
                if u.path in ("/diskcare.js", "/api/diskcare/state"):   # disk care: old renders and caches cleared
                    from hypnomix.app import diskcare as DC
                    r = DC.handle_get(u.path, q)
                    if r:
                        return self.send(*r)
                if u.path in ("/update.js", "/api/update/state", "/api/update/plugins"):  # updates: a new version is out, one-click install
                    from hypnomix.app import update as UP
                    r = UP.handle_get(u.path, q)
                    if r:
                        return self.send(*r)
                if u.path == "/api/setup/plugins":        # HypnoMix's own plug-ins: what the app carries, what is installed
                    from hypnomix.app import native_plugins as NP
                    r = NP.handle_get(u.path, q)
                    if r:
                        return self.send(*r)
                if u.path in ("/setup.js", "/api/setup/state", "/api/setup/found", "/api/setup/extras", "/api/setup/engine", "/api/setup/agent"):    # the guided setup (first run, the Setup button)
                    from hypnomix.app import setup as SU
                    r = SU.handle_get(u.path, q)
                    if r:
                        return self.send(*r)
                if u.path == "/create.js" or u.path.startswith("/api/create/"):   # the Create tab (hypnomix/app/create_api.py)
                    from hypnomix.app import create_api as CA
                    r = CA.handle_get(u.path, q, self.headers)
                    if r:
                        return self.send(*r)
                if u.path == "/teacher.js" or u.path.startswith("/api/teach/"):   # the Teacher tab (teacher mode)
                    from hypnomix.app import teacher as TE
                    r = TE.handle_get(u.path, q)
                    if r:
                        return self.send(*r)
                if u.path in WORKSPACE_FILES:             # the page of the app without HypnoDAW: workspace, chat, guided setup
                    return self.send(200, _read_static_file_cached(Path(__file__).with_name(u.path[1:])),
                                     "text/css; charset=utf-8" if u.path.endswith(".css") else "text/javascript; charset=utf-8")
                if u.path == "/review.js":                # the review screen's own script (keyboard, one player per card, batches)
                    return self.send(200, _read_static_file_cached(Path(__file__).with_name("review.js")), "text/javascript; charset=utf-8")
                if u.path == "/listening.js":                # the Listening Zone (its data: /api/remix/, listening_api.py)
                    return self.send(200, _read_static_file_cached(Path(__file__).with_name("listening.js")), "text/javascript; charset=utf-8")
                if u.path == "/api/chat/stream":          # the chat while it is being written, as Server-Sent Events
                    from hypnomix.app import chat_stream as CST
                    return CST.serve(self, q)
                if u.path == "/api/chat/attachments/audio":   # a dropped file's stored copy, streamed (and in parts)
                    from hypnomix.app import chat_attachments as CAT
                    return CAT.serve_audio(self, q)
                if u.path.startswith("/api/chat/") or u.path in ("/chat.js", "/voice.js"):   # the Assistant tab & Voice Mode
                    from hypnomix.app import chat as CH
                    r = CH.handle_get(u.path, q)
                    if r:
                        return self.send(*r)
                if u.path == "/api/live/poll":            # the Max for Live device asks a few times a second
                    LIVE["seen"] = time.time()
                    since = whole(q.get("since", -1), "since", -1)
                    cmd = LIVE["cmd"] if LIVE["seq"] > since >= 0 else None
                    return self.send(200, dict(seq=LIVE["seq"], cmd=cmd, current=live_current()))
                if u.path == "/api/probe/status":
                    hub = probe_hub()
                    live_dev = time.time() - LIVE["seen"] < 3.0
                    live_tr, live_port = live_transport_status(live_device=live_dev)
                    return self.send(200, dict(tracks=hub.status() if hub else [], error=PROBE["error"],
                                               recording=bool(hub and hub.capture is not None),
                                               live_transport=live_tr, live_port=live_port))
                if u.path == "/api/probe/cmd":            # each probe asks twice a second: its gain (A/B loudness match)
                    g, diff = ab_gain() if q.get("main") == "1" else (0.0, None)
                    return self.send(200, dict(gain_db=round(g, 2), ab_diff=diff))
                if u.path == "/api/probe/card":
                    return self.send(200, card_load(q.get("sig", "")))
                if u.path == "/api/probe/song":            # what the devices say right now (song card + track roles)
                    return self.send(200, PROBE["hub"].song_card() if PROBE["hub"] else {})
                if u.path == "/audio":
                    long_name(q.get("f"))
                    d = scan_dir(need(q, "dir"))
                    f = d / "ab" / Path(unquote(need(q, "f"))).name
                    if not (f.is_file() and f.suffix.lower() == ".wav"):
                        return self.send(404, {"error": "no such clip"})
                    f = f.resolve()                        # a link inside the scan folder must not lead out of it
                    if d.resolve() not in f.parents:
                        return self.send(404, {"error": "no such clip"})
                    data = f.read_bytes()
                    size = len(data)
                    hdr = (self.headers.get("Range") or "").strip()
                    if hdr:                                # browsers ask for parts of an audio file (RFC 9110)
                        rng = re.match(r"^bytes=(\d*)-(\d*)$", hdr)
                        if rng is None or (rng[1] == "" and rng[2] == ""):
                            return self.send(200, data, "audio/wav", {"Accept-Ranges": "bytes"})
                        if rng[1] == "":                   # suffix range: the last N bytes
                            last = int(rng[2])
                            if last == 0 or size == 0:
                                return self.send(416, b"", "audio/wav", {"Content-Range": f"bytes */{size}"})
                            a, b = max(0, size - last), size - 1
                        else:
                            a = int(rng[1])
                            if rng[2] != "" and int(rng[2]) < a:       # ends before it starts: not a range, so ignored
                                return self.send(200, data, "audio/wav", {"Accept-Ranges": "bytes"})
                            b = min(int(rng[2]), size - 1) if rng[2] != "" else size - 1
                            if a >= size:
                                return self.send(416, b"", "audio/wav", {"Content-Range": f"bytes */{size}"})
                        return self.send(206, data[a:b + 1], "audio/wav",
                                         {"Content-Range": f"bytes {a}-{b}/{size}", "Accept-Ranges": "bytes"})
                    return self.send(200, data, "audio/wav", {"Accept-Ranges": "bytes"})
                self.send(404, {"error": "not found"})
            except RuntimeError as e:
                self.send(409, {"error": str(e)})
            except KeyError as e:                         # a field the request did not carry: say so, not the Python word for it
                if self.own_bug(e):                       # ... unless it came out of HypnoMix's own code: that is a bug
                    return self.crashed("GET", e)
                self.send(400, {"error": f"this request is missing {e.args[0] if e.args else 'something it needs'}"})
            except ValueError as e:
                self.send(400, {"error": str(e)})
            except (TypeError, AttributeError) as e:      # a field of the wrong kind (a list where text belongs): a sentence, not a dropped connection
                if self.own_bug(e):
                    return self.crashed("GET", e)
                self.send(400, {"error": WRONG_KIND})
            except (ConnectionError, TimeoutError, socket.timeout):
                raise                                     # the browser went away: not a bug
            except OSError as e:                          # a name longer than the file system allows: a sentence, not a dropped connection
                if name_too_long(e):
                    self.send(400, {"error": NAME_TOO_LONG})
                else:                                     # any other: a bug, recorded like the rest
                    self.crashed("GET", e)
            except Exception as e:                        # a bug: a crash record on this computer, a plain sentence to the page
                self.crashed("GET", e)

        @staticmethod
        def own_bug(exc):
            """A KeyError / TypeError / AttributeError raised inside HypnoMix's own helper code is a bug (recorded); one raised by
            the handler reading the request's fields is a plain 400. ValueError and RuntimeError are the app's plain sentences."""
            from hypnomix.app import reporting as RP
            return RP.own_bug(exc)

        def crashed(self, method, exc):
            """An unhandled exception in a request: write the record, answer with one sentence (the page shows its banner)."""
            from hypnomix.app import reporting as RP
            code, body = RP.request_crash("app-request", f"{method} {urlparse(self.path).path}", exc)
            try:
                self.send(code, body)
            except OSError:
                pass

        def push_event_stream(self, q):
            """Low-latency SSE stream for Push 3 / MIDI events (<1ms wake on CoreMIDI input)."""
            from hypnomix.app import push3_bridge as P3B
            raw_seq = (q or {}).get("since")
            if isinstance(raw_seq, (list, tuple)):
                raw_seq = raw_seq[0] if raw_seq else 0
            bridge = P3B.get_bridge()
            if str(raw_seq or "").strip().lower() == "latest":
                since = int(getattr(bridge.midi, "_event_seq", 0) or 0)
            else:
                try:
                    since = int(raw_seq or 0)
                except (TypeError, ValueError):
                    since = 0
            try:
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            self.close_connection = True

            def _peer_closed():
                conn = getattr(self, "connection", None)
                if conn is None:
                    return True
                if not hasattr(conn, "fileno"):
                    return False
                try:
                    if conn.fileno() < 0:
                        return True
                    r, _, x = select.select([conn], [], [conn], 0)
                    if x:
                        return True
                    if r:
                        peek = conn.recv(1, socket.MSG_PEEK)
                        if peek == b"":
                            return True
                except (BlockingIOError, InterruptedError):
                    return False
                except (OSError, ValueError):
                    return True
                return False

            try:
                # Flush an initial SSE comment immediately so WKWebView/Safari marks EventSource open with zero buffering
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                last_ka = time.monotonic()
                while True:
                    if _peer_closed():
                        return
                    payload = bridge.wait_events_fast(since_seq=since, timeout=0.5)
                    if _peer_closed():
                        return
                    seq = int(payload.get("event_seq") or since)
                    if payload.get("events"):
                        since = seq
                        encoded = _json_dumps_safe(payload, default=str, separators=(",", ":"))
                        line = f"data: {encoded}\n\n".encode("utf-8")
                        self.wfile.write(line)
                        self.wfile.flush()
                        last_ka = time.monotonic()
                    elif time.monotonic() - last_ka >= 10.0:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        last_ka = time.monotonic()
            except (BrokenPipeError, ConnectionResetError, OSError):
                return
            except Exception:
                return
            finally:
                self.close_connection = True

        def listening(self, u):
            """The Listening Zone: every method below /api/remix/, with its own checks and bodies (listening_api.py)."""
            from hypnomix.app import listening_api as LA
            try:
                return LA.serve(self, u.path, u.query, TOKEN, port, _READ_WATCHDOG)
            except (ConnectionError, TimeoutError, socket.timeout):
                raise
            except Exception as e:
                return self.crashed(self.command, e)

        def do_HEAD(self):
            """HEAD is taken for the Listening Zone's sounds only."""
            u = urlparse(self.path)
            self._disarm()
            if not self.local() or not u.path.startswith("/api/remix/"):
                self.send_response(403 if u.path.startswith("/api/remix/") else 501)
                self.send_header("Content-Length", "0")
                return self.end_headers()
            return self.listening(u)

        def do_DELETE(self):
            """DELETE is taken for two things only: a saved user FX chain (/api/daw/fx-chains/<id>), and a note or a waiting order (/api/remix/)."""
            u = urlparse(self.path)
            if not self.local():
                return self.send(403, {"error": "this computer only"}, close=True)
            if u.path.startswith("/api/remix/"):
                return self.listening(u)
            from hypnomix.app import access as AC
            cl = (self.headers.get("Content-Length") or "0").strip()
            if self.headers.get("Transfer-Encoding") or not (cl.isascii() and cl.isdigit()) or int(cl[:12] or 0) > 64 * 1024:
                return self.send(400, {"error": "bad request"}, close=True)
            if int(cl):
                self.rfile.read(int(cl))                     # nothing is read from a DELETE body
            self._disarm()
            if not u.path.startswith("/api/daw/fx-chains/"):
                return self.send(501, {"error": "not supported"})
            if not AC.is_authorized(self.headers, TOKEN):
                return self.send(403, {"error": "open the app's own page to do this"})
            try:
                from hypnomix.app import daw_chains as FXC
                r = FXC.handle("DELETE", unquote(u.path), {})
                return self.send(*(r or (404, {"error": "not found"})))
            except (ConnectionError, TimeoutError, socket.timeout):
                raise
            except Exception as e:
                return self.crashed("DELETE", e)

        def do_POST(self):
            u = urlparse(self.path)
            if not self.local():
                return self.send(403, {"error": "this computer only"}, close=True)
            if u.path.startswith("/api/remix/"):
                return self.listening(u)
            from hypnomix.app import access as AC
            if u.path in ("/mcp", "/api/daw/upload", "/api/daw/push/frame-raw", "/api/chat/attachments/upload"):       # DAW mode & chat uploads: bodies of their own
                if self.headers.get("Transfer-Encoding"):
                    return self.send(400, {"error": "bad request: send the body with a Content-Length (chunked bodies are not taken)"}, close=True)
                if not AC.is_authorized(self.headers, TOKEN):  # checked before a byte of the body is read
                    return self.send(403, {"error": "open the app's own page to do this"}, close=True)
                try:
                    if u.path == "/mcp":
                        return self.mcp_proxy()
                    if u.path == "/api/daw/upload":
                        return self.daw_upload(u)
                    if u.path == "/api/chat/attachments/upload":
                        return self.chat_attachment_upload(u)
                    cl_raw = (self.headers.get("Content-Length") or "0").strip()
                    if not (cl_raw.isascii() and cl_raw.isdigit()):
                        return self.send(400, {"error": "bad request: Content-Length is not a number"}, close=True)
                    n_raw = int(cl_raw) if len(cl_raw) < 19 else MAX_BODY + 1
                    if n_raw > MAX_BODY:
                        return self.send(413, {"error": f"that request is too large (the limit is {MAX_BODY // 1000} KB)"}, close=True)
                    buf = self.rfile.read(n_raw) if n_raw else b""
                    self._disarm()
                    if len(buf) < n_raw:
                        return self.send(400, {"error": "bad request: the body ended early"}, close=True)
                    from hypnomix.app import push3_bridge as P3
                    q = parse_qs(u.query)
                    cid = (q.get("client_id") or [""])[0]
                    try:
                        seq = int((q.get("seq") or ["0"])[0])
                    except (TypeError, ValueError):
                        seq = 0
                    force_flag = (q.get("force") or ["0"])[0] in ("1", "true", "yes")
                    focused_flag = (q.get("focused") or ["0"])[0] in ("1", "true", "yes")
                    try:
                        return self.send(200, P3.get_bridge().ingest_raw_bgr565(buf, client_id=cid, seq=seq, force=force_flag, focused=focused_flag))
                    except ValueError as ve:
                        return self.send(400, {"ok": False, "error": str(ve)})
                except (ConnectionError, TimeoutError, socket.timeout):
                    raise
                except Exception as e:
                    return self.crashed("POST", e)
            if COLLAB_TAKE_RE.fullmatch(u.path) and (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() in WAV_TYPES:
                try:
                    return self.collab_take(u.path)              # a bandmate's recording: raw WAV, larger than any JSON request
                except (ConnectionError, TimeoutError, socket.timeout):
                    raise
                except Exception as e:
                    return self.crashed("POST", e)
            cl = self.headers.get("Content-Length")
            cl = "0" if cl is None else cl.strip()                 # no header: no body; a blank one is not a number
            if self.headers.get("Transfer-Encoding"):
                return self.send(400, {"error": "bad request: send the body with a Content-Length (chunked bodies are not taken)"}, close=True)
            if cl.startswith("-") and cl[1:].isascii() and cl[1:].isdigit():
                return self.send(400, {"error": "bad request: Content-Length is negative"}, close=True)
            if not (cl.isascii() and cl.isdigit()):
                return self.send(400, {"error": "bad request: Content-Length is not a number"}, close=True)
            amp_file = u.path in AMP_FILE_ROUTES
            limit = body_limit(u.path)
            n = int(cl) if len(cl) < 19 else limit + 1
            if n > limit:
                size = f"{limit // (1024 * 1024)} MB" if amp_file else f"{limit // 1000} KB"
                return self.send(413, {"error": f"that request is too large (the limit is {size})"}, close=True)
            if n > MAX_BODY and not AC.is_authorized(self.headers, TOKEN):   # a big body only from the app's own page
                return self.send(403, {"error": "open the app's own page to do this"}, close=True)
            raw = self.rfile.read(n) if n else b""
            self._disarm()                                       # the whole request has arrived (or the clock ended it: below)
            if len(raw) < n:
                return self.send(400, {"error": "bad request: the body ended early"}, close=True)
            try:
                body = json.loads(raw or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("not an object")
            except ValueError:
                return self.send(400, {"error": "bad request"})
            try:
                # THE ROUTES BELOW TAKE NO TOKEN, on purpose: their callers are not pages that were handed one. They are the
                # Max for Live devices (device, align device, probe, HypnomixMain: hypnomix/app/device.py, aligndevice.py,
                # probe.py, masterchain.py: JavaScript running inside Live) and the REAPER panels (hypnomix/reaper/review.py
                # and align.py: scripts that call this app), and none of them can read the page's token. What protects them
                # is local(): this computer's own Host, and no foreign Origin or cross-site request, so no web page can
                # reach them. Any program on this computer can, and the app trusts every program on it (docs/APP.md says
                # so). The two probe routes that the app's own page calls (/api/probe/start and /stop) DO need it.
                if u.path == "/api/access/unlock":       # exchange a one-time code (or owner's token) for an HttpOnly SameSite=Strict cookie
                    sid = AC.consume_unlock_code(body.get("code"), TOKEN, port=port)
                    if not sid:
                        if AC.unlock_rate_limited():
                            return self.send(429, {"error": "too many wrong access codes; wait a minute and try again"})
                        return self.send(403, {"error": "that access code did not work"})
                    return self.send(200, {"unlocked": True}, extra={"Set-Cookie": AC.session_cookie_header(sid)})
                if u.path in ("/api/probe/start", "/api/probe/stop") and not AC.is_authorized(self.headers, TOKEN):
                    return self.send(403, {"error": "open the app's own page to do this"})
                if not AC.route_requires_token("POST", u.path) or AC.is_authorized(self.headers, TOKEN):
                    _pause_for_m4l_if_needed(u.path, self.headers)
                # the device (inside Live) may step through findings and record decisions; nothing is applied by these
                if u.path == "/api/live/step":
                    live_step(whole(body.get("delta", 1), "delta", -1000, 1000), bool(body.get("undecided")))
                    return self.send(200, live_current())
                if u.path == "/api/live/decide":
                    cur = live_current()
                    if cur.get("id"):
                        decisions_ok(scan_dir(LIVE["dir"]))
                        keep = cur["amount"] if cur.get("scalable") and need(body, "decision") != "skip" else None
                        record_one(scan_dir(LIVE["dir"]), cur["id"], need(body, "decision"), "from the Live device",
                                   amount=keep)     # the amount chosen for it stays with the decision
                        from hypnomix.app import taste_signals as SIG
                        SIG.decided(scan_dir(LIVE["dir"]), cur["id"], body["decision"], "", keep)
                    return self.send(200, live_current())
                if u.path == "/api/live/amount":         # {step: 1|-1} or {amount: 0-100} for the finding shown
                    cur = live_current()
                    if cur.get("id"):
                        decisions_ok(scan_dir(LIVE["dir"]))
                        try:
                            live_amount(scan_dir(LIVE["dir"]), cur["id"], step=body.get("step"), amount=body.get("amount"))
                        except ValueError as e:
                            return self.send(400, dict(live_current(), error=str(e)))
                    return self.send(200, live_current())
                if u.path in ("/api/m4l/context", "/api/m4l/ack"):
                    from hypnomix.app import m4l_chat_ui as MCU
                    r = MCU.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path in ("/api/m4l/groove_drummer/analyze_seed", "/api/m4l/groove_drummer/build_kit"):
                    from hypnomix.app import daw_groove_drummer as DGD
                    mapped = "/api/daw/groove_drummer/analyze_seed" if u.path.endswith("/analyze_seed") else "/api/daw/groove_drummer/generate"
                    safe_body = dict(body, apply_to_engine=False)
                    r = DGD.handle_post(mapped, safe_body, None)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/master/chain"):
                    from hypnomix.app import masterchain as MC
                    r = MC.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/align/"):       # the Align device: always writes a NEW set, never overwrites
                    from hypnomix.app import align as AL
                    if u.path == "/api/align/run":
                        parts = body.get("parts")
                        if not isinstance(body.get("guide"), str) or not isinstance(parts, list) or not all(isinstance(x, str) for x in parts):
                            raise ValueError("guide is a track name and parts is a list of track names")
                    r = AL.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path == "/api/ab/state":            # the device switched A / B (or loudness matching)
                    ab_set_state(need(body, "id"), str(body.get("state", "A")), body.get("match"))
                    g, diff = ab_gain()
                    return self.send(200, dict(state=AB["state"], match=AB["match"], diff=diff))
                if u.path == "/api/ab/blind":
                    need(body, "id", "chose")
                    return self.send(200, blind_record(scan_dir(LIVE["dir"]), body))
                if u.path == "/api/probe/card":
                    return self.send(200, card_save(need(body, "sig"), body.get("chords"), body.get("params")))
                if u.path == "/api/master/record":
                    return self.send(200, master_record(body))
                if u.path == "/api/probe/start":
                    if not probe_hub():
                        return self.send(409, {"error": "the probe receiver is not running: " + PROBE["error"]})
                    PROBE["hub"].begin(body.get("label", ""))
                    return self.send(200, {"recording": True})
                if u.path == "/api/probe/stop":
                    hub = PROBE["hub"]
                    if not hub:
                        return self.send(409, {"error": "the probe receiver is not running, so nothing is being recorded: "
                                                        + (PROBE["error"] or "start the app's receiver first")})
                    if hub.capture is None:
                        return self.send(409, {"error": "nothing is being recorded: press Record first"})
                    f = hub.end(work() / "captures", str(body.get("song", "")))
                    return self.send(200, {"capture": str(f)})
                if not AC.is_authorized(self.headers, TOKEN) and not self.collab_guest(u.path):
                    return self.send(403, {"error": "open the app's own page to do this"})
                if u.path == "/api/app/shutdown":
                    from hypnomix.app import daw as DW
                    DW.ENGINE.shutdown()
                    httpd = self.server
                    threading.Thread(target=httpd.shutdown, daemon=True).start()
                    return self.send(200, {"ok": True})
                if u.path == "/api/studio-link" or u.path.startswith("/api/studio-link/"):   # the Studio Link page's buttons
                    from hypnomix.app import studio_link as SL
                    r = SL.handle_post(SL.link(port, _READ_WATCHDOG), u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/wiki/"):        # the Wiki tab: edit, publish, live copy on or off
                    from hypnomix.app import wiki as WK
                    r = WK.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/store/"):       # the Store tab: install / uninstall (one at a time, never runs a download)
                    from hypnomix.app import store as ST
                    r = ST.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/report/") or u.path.startswith("/api/crashes/"):   # reporting a problem: save, open the issue page, dismiss
                    from hypnomix.app import reporting as RP
                    r = RP.handle_post(sys.modules[__name__], u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/test/") and os.environ.get("HYPNOMIX_TEST_HOOKS") == "1":   # tests only: a real crash on demand
                    return self.send(200, test_hook(u.path))
                if u.path.startswith("/api/diskcare/"):    # disk care: preview, clean now, settings, restore
                    from hypnomix.app import diskcare as DC, guided_hooks as GH
                    r = DC.handle_post(u.path, body, lambda: JOB["status"] == "running" or GH.is_recording())
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/update/"):      # check now, download (checksum-verified), install
                    from hypnomix.app import update as UP
                    r = UP.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/create/"):      # the Create tab: songs, parts, takes, keep, land (needs the page's token)
                    from hypnomix.app import create_api as CA
                    r = CA.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/teach/"):       # the Teacher tab: progress, and hands-on steps (with an OK)
                    from hypnomix.app import teacher as TE
                    r = TE.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/setup/plugins/"):     # install HypnoMix's own plug-ins; the optional big download
                    from hypnomix.app import native_plugins as NP
                    r = NP.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/setup/"):       # the guided setup: save a key and test it, Live, the command
                    from hypnomix.app import setup as SU
                    r = SU.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/daw/tempo-map/"):    # v2.3.0 tempo map & live follow (token checked above)
                    from hypnomix.app import daw_tempo_map as DTM
                    r = DTM.handle("POST", u.path, body)
                    if r:
                        return self.send(*r)
                r = _v170_route("POST", u.path, body)        # Tune & Align, Chord Track (token checked above)
                if r:
                    return self.send(*r)
                if u.path.startswith("/api/daw/slice-sampler/"):   # Slice-to-HypnoSampler preview/adjust/build (token checked above)
                    from hypnomix.app import daw_slice_sampler as DSS
                    r = DSS.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path == "/api/daw/fx-chains" or u.path.startswith("/api/daw/fx-chains/"):   # FX chain library (token checked above)
                    from hypnomix.app import daw_chains as FXC
                    r = FXC.handle("POST", u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/dawreview/"):   # the DAW view's Review: scan, decide, apply, A/B
                    from hypnomix.app import dawreview as DRV
                    r = DRV.handle_post(sys.modules[__name__], u.path, body)
                    if r:
                        return self.send(*r)
                if (u.path.startswith("/api/daw/hypnojam/")
                        or u.path in ("/api/daw/separate-stems", "/api/daw/separate-stems/cancel", "/api/daw/stems/cancel",
                                      "/api/daw/render-and-measure", "/api/daw/plugins/check-new")):
                    from hypnomix.app import daw as DW
                    r = DW.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/daw/"):         # DAW mode: start, stop, restart the engine, open / new session
                    from hypnomix.app import daw as DW
                    r = DW.handle_post(u.path, body, headers=self.headers, **self.collab_caller(u.path))
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/m4l/arranger/"):
                    from hypnomix.app import m4l_arranger_ui as MAU
                    r = MAU.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/m4l/remixer/"):
                    from hypnomix.app import m4l_remixer_ui as MRU
                    r = MRU.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/m4l/"):         # Max for Live floating AI Assistant chat & LiveAPI approval queue
                    from hypnomix.app import m4l_chat_ui as MCU
                    r = MCU.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/review/guided/"):
                    from hypnomix.app import guided_review as GR
                    r = GR.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path.startswith("/api/chat/"):        # the Assistant tab (needs the page's token, like the rest)
                    from hypnomix.app import chat as CH
                    r = CH.handle_post(u.path, body)
                    if r:
                        return self.send(*r)
                if u.path == "/api/pick":
                    return self.send(200, {"path": pick(need(body, "kind"))})
                if u.path == "/api/decide":
                    from hypnomix.app import taste_signals as SIG
                    # one finding: {id, decision, note?, amount?}; several in ONE request and ONE write: {ids: [...], decision, note?, amount?}
                    d = scan_dir(need(body, "dir"))
                    dec_ = need(body, "decision")
                    amt = body.get("amount")
                    decisions_ok(d)
                    if "ids" in body:
                        out = record_many(d, body["ids"], dec_, str(body.get("note") or ""), amount=amt, by=body.get("by") or None,
                                          via=str(body["via"])[:40] if body.get("via") else None)
                        SIG.decided(d, body["ids"], dec_, str(body.get("note") or ""), amt)
                        return self.send(200, {"ids": list(out), "entries": out})
                    fid = need(body, "id")
                    e = record_one(d, fid, dec_, str(body.get("note") or ""), amount=None if amt is None else whole(amt, "amount", 0, 100),
                                   by=body.get("by") or None)
                    SIG.decided(d, fid, dec_, str(body.get("note") or ""), amt)
                    return self.send(200, {"entry": e})
                if u.path == "/api/decide-like":
                    # dry_run: list what it WOULD record (with a preview / played flag for each) and record nothing
                    d = scan_dir(need(body, "dir"))
                    fid, dec_ = need(body, "id", "decision")
                    decisions_ok(d)
                    if body.get("dry_run"):
                        return self.send(200, like_rows(d, fid))
                    from hypnomix.workflow import review as R
                    with DEC_LOCK:
                        ids = R.record_like(d, fid, dec_, amount=body.get("amount"), by=body.get("by") or None)
                        patch_heard(d, ids)
                    ins = inspect_scan(d)["dec"]
                    return self.send(200, {"ids": ids, "entries": {i: ins[i] for i in ids if i in ins}})
                if u.path == "/api/decide-low":
                    # "Approve all low": dry_run lists what it would approve (never a taste call, a tidy step, a protected or by-hand item)
                    d = scan_dir(need(body, "dir"))
                    decisions_ok(d)
                    return self.send(200, decide_low(d, body.get("ids"), dry_run=bool(body.get("dry_run", not body.get("ids"))),
                                                     by=body.get("by") or None))
                if u.path == "/api/heard":
                    d = scan_dir(need(body, "dir"))
                    return self.send(200, mark_heard(d, need(body, "id"), body.get("which", "")))
                if u.path == "/api/note":
                    from hypnomix.workflow import oversight as O
                    d = scan_dir(need(body, "dir"))
                    fid, text = need(body, "id", "text")
                    decisions_ok(d)
                    O.add_note(d, fid, text, body.get("at") or None, body.get("by") or None)
                    return self.send(200, {"notes": O.load_notes(d).get(fid, [])})      # this finding's notes, so the page need not fetch the whole review again
                if u.path == "/api/restore-decisions":      # a damaged decisions file: the backup back, or a new empty one (the damaged one is kept)
                    d = scan_dir(need(body, "dir"))
                    dmg = inspect_scan(d)["damage"]
                    if not dmg or dmg["file"] != "decisions.json":
                        raise ValueError("this song's decisions file is not damaged")
                    return self.send(200, restore_decisions(d, fresh=bool(body.get("fresh"))))
                if u.path == "/api/prefs":
                    from hypnomix.workflow import prefs as P
                    pr = P.load()
                    by_key = {q_["key"]: q_ for q_ in P.QUESTIONS}
                    errors = []
                    valid = 0
                    for k, v in body.items():
                        if k not in by_key:
                            continue
                        raw = "" if v is None else str(v)
                        if raw.strip() == "" and k not in P.LISTS:
                            P.delete(pr, k)
                            valid += 1
                            continue
                        try:
                            P.put(pr, k, P.parse(k, raw))
                            valid += 1
                        except (P.PrefError, ValueError) as e:
                            msg = str(e)
                            if msg.startswith(k + " "):
                                msg = msg[len(k) + 1:]
                                msg = msg[:1].upper() + msg[1:]
                            errors.append({"key": k, "question": by_key[k]["ask"], "message": msg})
                    if valid or not errors:
                        P.save(pr)
                    if errors:
                        return self.send(400, {"error": errors[0]["message"], "errors": errors, "saved": bool(valid)})
                    return self.send(200, {"saved": True})
                if u.path == "/api/scan":
                    return self.send(200, start_scan(body))
                if u.path == "/api/rescan":              # the same song again; a Live set keeps its decisions (scan --since)
                    d = own_scan_dir(need(body, "dir"))
                    return self.send(200, start_scan(rescan_body(d), "Re-scan", folder=d))
                if u.path == "/api/fix":
                    return self.send(200, start_fix(body))
                if u.path == "/api/handoff":
                    return self.send(200, start_handoff(body))
                if u.path in ("/api/recs-save", "/api/recs-apply"):       # the plug-in checklist: ticks kept per scan; Apply writes the list only
                    from hypnomix.app import dawrecs
                    d = scan_dir(need(body, "dir"))
                    if "unchecked" in body:
                        if not isinstance(body["unchecked"], list):
                            raise ValueError("unchecked must be a list of {track, id}")
                        dawrecs.save_unchecked(d, body["unchecked"])
                    if u.path == "/api/recs-save":
                        return self.send(200, {"ok": True, "unchecked": dawrecs.load_state(d)["unchecked"]})
                    src = (read_json(Path(d) / "findings.json", {}) or {}).get("set") or ""
                    if not str(src).lower().endswith((".als", ".rpp")) or not Path(src).exists():
                        raise ValueError("the checklist is for a Live or REAPER song that can be found")
                    return self.send(200, dawrecs.write_ticked(d, src))
                if u.path == "/api/undo":
                    return self.send(200, start_undo(body))
                if u.path == "/api/demo":
                    return self.send(200, start_demo())
                if u.path == "/api/retune":              # tuning findings again in the key the person chose (or confirmed)
                    from hypnomix.workflow import scan as SC
                    d = own_scan_dir(need(body, "dir"))
                    try:
                        key = SC.key_name(need(body, "key"))
                    except ValueError as e:
                        return self.send(400, {"error": str(e)})
                    ids = [f["id"] for f in (inspect_scan(d)["data"] or {}).get("findings", []) if f.get("tool") == "tune"]
                    if not ids:
                        return self.send(400, {"error": "this review has no tuning findings"})
                    run_job("retune", f"Tuning in {key}: {d.name}",
                            [(f"Proposing the tuning again in {key} (only the tuning check runs; nothing is changed)",
                              ["scan", "--retune", str(d), "--key", key], True),
                             ("Re-making the before / after clips for the tuning", ["ab", str(d), "--ids", ",".join(ids)], False)], d)
                    return self.send(200, {"job": JOB["id"], "key": key})
                if u.path == "/api/ab/remake":           # one finding's before / after clip again, at its amount
                    d = scan_dir(need(body, "dir"))
                    fid = str(need(body, "id"))
                    if fid not in {f.get("id") for f in (inspect_scan(d)["data"] or {}).get("findings", [])}:
                        return self.send(400, {"error": f"unknown id: {fid}"})
                    run_job("ab", f"Preview again: {fid}", [("Re-making the before / after clip at your amount",
                                                             ["ab", str(d), "--ids", fid], True)], d)
                    return self.send(200, {"job": JOB["id"]})
                if u.path == "/api/ab/build":
                    d = scan_dir(need(body, "dir"))
                    argv = ["abset", str(d)] + (["--key", str(body["key"])] if body.get("key") else [])
                    run_job("abset", f"{ab_title(d)}: {d.name}", [("Building every fix as a switch (changes nothing)", argv, True)], d)
                    return self.send(200, {"job": JOB["id"]})
                if u.path == "/api/probe/report":
                    cap = Path(need(body, "capture"))
                    d = work() / "scan" / safe((str(body.get("name") or "") or cap.stem) + " (live)")
                    argv = ["probe", "report", str(cap), "--out", str(d)] + (["--set", body["set"]] if body.get("set") else [])
                    run_job("probe", f"Live check: {d.name}", [("Reading what the probes heard", argv, True)], d)
                    return self.send(200, {"job": JOB["id"], "dir": str(d)})
                if u.path == "/api/tool":
                    from hypnomix import cli
                    if not isinstance(body.get("cmd"), str) or body["cmd"] not in cli.COMMANDS or body["cmd"] in HIDDEN:
                        return self.send(400, {"error": "unknown command"})
                    try:
                        argv = [body["cmd"]] + split_options(str(body.get("args", "")))
                    except ValueError:
                        return self.send(400, {"error": "the options have a quote that is never closed"})
                    run_job("tool", f"hypnomix {body['cmd']}", [(body["cmd"], argv, True)])
                    return self.send(200, {"job": JOB["id"]})
                if u.path == "/api/stop":
                    return self.send(200, {"stopped": stop_job()})       # the command and everything it started
                if u.path == "/api/reveal":
                    long_name(body.get("path"))
                    ok, why = reveal(need(body, "path"))
                    return self.send(200, {"shown": ok, "message": why})
                if u.path == "/api/live/jump":
                    d = scan_dir(need(body, "dir"))
                    f = next((x for x in review_payload(d, light=True)["findings"] if x["id"] == need(body, "id")), None)
                    if not f or not f.get("jump"):
                        return self.send(400, {"error": "this finding has no place in the set to jump to"})
                    act, _ = actionable(d)
                    LIVE.update(dir=str(d), cursor=next((i for i, x in enumerate(act) if x["id"] == f["id"]), LIVE["cursor"]))
                    live_send(dict(type="jump", **f["jump"]))
                    return self.send(200, {"sent": True, "device": time.time() - LIVE["seen"] < 3.0})
                self.send(404, {"error": "not found"})
            except RuntimeError as e:
                self.send(409, {"error": str(e)})
            except KeyError as e:
                if self.own_bug(e):
                    return self.crashed("POST", e)
                self.send(400, {"error": f"this request is missing {e.args[0] if e.args else 'something it needs'}"})
            except ValueError as e:
                self.send(400, {"error": str(e)})
            except (TypeError, AttributeError) as e:
                if self.own_bug(e):
                    return self.crashed("POST", e)
                self.send(400, {"error": WRONG_KIND})
            except (ConnectionError, TimeoutError, socket.timeout):
                raise                                     # the browser went away: not a bug
            except OSError as e:                          # a name longer than the file system allows: a sentence, not a dropped connection
                if name_too_long(e):
                    self.send(400, {"error": NAME_TOO_LONG})
                else:                                     # any other: a bug, recorded like the rest
                    self.crashed("POST", e)
            except Exception as e:                        # a bug: a crash record on this computer, a plain sentence to the page
                self.crashed("POST", e)

        def content_length(self, limit):
            """The request's Content-Length as a number within limit, or None once a refusal has been sent."""
            cl = (self.headers.get("Content-Length") or "").strip()
            if not (cl.isascii() and cl.isdigit()):
                self.send(400, {"error": "bad request: Content-Length is missing or not a number"}, close=True)
                return None
            n = int(cl) if len(cl) < 19 else limit + 1
            if n > limit:
                self.send(413, {"error": f"that request is too large (the limit is {limit // 1_000_000} MB)"}, close=True)
                return None
            return n

        def daw_upload(self, u):
            """POST /api/daw/upload?name=F (the page's token checked by do_POST): the raw bytes of a file dropped on the
            DAW view -> {path} in a temp folder, for the page's session_import_audio (the engine copies it into the
            session). A large stem takes longer than READ_SECONDS to arrive, so the read clock stops here: only the
            page itself (it holds the token) gets this far."""
            from hypnomix.app import daw as DW
            n = self.content_length(DW.UPLOAD_MAX)
            if n is None:
                return
            self.close_connection = True                  # a refused upload is not read to the end
            name = parse_qs(urlparse(self.path).query).get("name", [""])[0]
            try:
                DW.check_upload(name, n)                  # refused before a byte is read
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            self._disarm()
            try:
                return self.send(200, DW.save_upload(self.rfile, n, name))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            except OSError as e:
                return self.send(500, {"error": f"could not save the file: {e}"})

        def chat_attachment_upload(self, u):
            """POST /api/chat/attachments/upload?name=F: stream a dropped or pasted file into assistant/attachments/."""
            from hypnomix.app import chat_attachments as CA
            n = self.content_length(CA.MAX_UPLOAD_BYTES)
            if n is None:
                return
            self.close_connection = True
            qs = parse_qs(urlparse(self.path).query)
            name = (qs.get("name") or [""])[0]
            note = (qs.get("note") or [""])[0]
            song = (qs.get("song") or [""])[0]
            sampler_ok = (qs.get("sampler") or ["0"])[0] in ("1", "true", "yes")
            batch_mode = (qs.get("batch") or ["0"])[0] in ("1", "true", "yes")
            sync_an = (qs.get("sync") or ["0"])[0] in ("1", "true", "yes")
            self._disarm()
            try:
                return self.send(200, CA.save_uploaded_file(
                    self.rfile, n, name, note=note, song=song,
                    sampler_available=sampler_ok, sync_analysis=sync_an, batch_mode=batch_mode,
                ))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            except OSError as e:
                return self.send(500, {"error": f"could not save the attachment: {e}"})

        def collab_caller(self, path):
            """Who is asking, for the Collab routes only: the host is this computer's own page (its token or cookie)."""
            if not path.startswith("/api/daw/collab"):
                return {}
            from hypnomix.app import access as AC
            return dict(host_context=AC.is_authorized(self.headers, TOKEN), client_addr=str(self.client_address[0]))

        def collab_guest(self, path):
            """May this request go on without the page's token? Only to one shared session's presence, comments and takes,
            where the session's own passcode is checked instead, and never while the app asks for its access code."""
            from hypnomix.app import access as AC
            return bool(COLLAB_GUEST_RE.fullmatch(path)) and not AC.ask_code_enabled()

        def collab_take(self, path):
            """POST /api/daw/collab/sessions/<id>/takes with an audio/wav body, up to 20 MB (every other request keeps
            MAX_BODY). The passcode and the size are checked before a byte of the recording is read."""
            from hypnomix.app import access as AC, daw as DW, daw_collab_bridge as CB
            if self.headers.get("Transfer-Encoding"):
                return self.send(400, {"error": "bad request: send the body with a Content-Length (chunked bodies are not taken)"}, close=True)
            if not AC.is_authorized(self.headers, TOKEN) and not self.collab_guest(path):
                return self.send(403, {"error": "open the app's own page to do this"}, close=True)
            caller = self.collab_caller(path)
            code, res = CB.handle_get(path[:-len("/takes")], headers=self.headers, **caller)
            if code != 200:
                return self.send(code, res, close=True)
            n = self.content_length(CB.MAX_TAKE_BYTES)
            if n is None:
                return
            self._disarm()                                # a long take over Wi-Fi may need more than READ_SECONDS
            raw = self.rfile.read(n) if n else b""
            if len(raw) < n:
                return self.send(400, {"error": "bad request: the body ended early"}, close=True)
            return self.send(*DW.handle_post(path, raw, headers=self.headers, **caller))

        def mcp_proxy(self):
            """POST /mcp (the page's token checked by do_POST): the engine's MCP surface, same origin (it sends no CORS
            headers). The request must be one JSON-RPC message (or a batch of them) with a method name, and tools/call
            must name a tool with an object of arguments (daw.parse_rpc: strict, no name repeated in an object). What
            goes to the engine is the message as checked, written out again (never the bytes it came as, so the engine
            cannot read a different tool out of it); the reply comes back as it went."""
            n = self.content_length(8_000_000)
            if n is None:
                return
            raw = self.rfile.read(n) if n else b""
            self._disarm()
            if len(raw) < n:
                return self.send(400, {"error": "bad request: the body ended early"}, close=True)
            if "json" not in (self.headers.get("Content-Type") or ""):
                return self.send(415, {"error": "JSON-RPC only"})
            from hypnomix.app import daw as DW
            msg, why = DW.parse_rpc(raw)
            if why:
                return self.send(400, {"error": why})
            code, data = DW.ENGINE.rpc(msg, DW.rpc_timeout(msg))
            if not data:                                  # a notification: nothing to say back
                self.send_response(202 if code == 200 else code)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self.send(code, data)

    return H


def main():
    ap = argparse.ArgumentParser(prog="hypnomix app", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--no-open", action="store_true", help="do not open the browser")
    ap.add_argument("--home", help="where scans are kept (default ~/Documents/Hypnomix)")
    ap.add_argument("--daw", action="store_true", default=os.environ.get("HYPNOMIX_DAW") == "1",
                    help="DAW mode: open the DAW view first and start the HypnoDAW engine (or use a running HypnoDAW window); HypnoDAW is an add-on from Setup, for Apple-silicon Macs (and as a beta for Intel Macs and Windows), so this needs an engine that was added or one you already have")
    ap.add_argument("--no-daw", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--session", help="DAW mode: the session (.ardour, or its folder) to open in the engine")
    ap.add_argument("--studio-link", nargs="?", const="auto", metavar="ADDRESS",
                    help="let paired phones and tablets control the open session, for this run (off by default; the switch that stays is at /studio-link). ADDRESS: listen on only this one of the computer's private addresses")
    a = ap.parse_args()
    from hypnomix.app import studio_link as SL
    if a.studio_link not in (None, "auto") and not SL.shareable(a.studio_link):
        ap.error("--studio-link takes one of this computer's own private (local network or Tailscale) addresses")
    if a.home:
        os.environ["HYPNOMIX_APP_HOME"] = a.home
    if a.port == 8791:                             # the devices this app makes (and the jobs it runs) talk to this port:
        os.environ.pop("HYPNOMIX_PORT", None)      # the default is what they use when nothing is set (and the updater
    else:                                          # treats a set port as "a test copy", so the real one leaves it unset)
        os.environ["HYPNOMIX_PORT"] = str(a.port)
    try:
        srv = LocalServer(("127.0.0.1", a.port), make_handler(a.port))
    except OSError:
        sys.exit(f"port {a.port} is in use: is the HypnoMix app already running? (http://127.0.0.1:{a.port})")
    import atexit, signal
    from hypnomix.app import access as AC, daw as DW, setup as SU
    try:                                                         # first, before any helper starts: a start that ends here
        AC.write_token_file(TOKEN, port=a.port)                  # leaves no `-h` children running in its folder (Windows then
    except OSError as e:                                         # could not delete it) and checks nothing online
        srv.server_close()                                       # ~/.hypnomix is a file, or a folder this user cannot write
        folder = AC.token_path(port=a.port).parent               # (it used to end in a raw traceback)
        sys.exit(f"HypnoMix can't save its files in {folder} ({e.strerror or e}).\n"
                 f"Make sure that is a folder you can write to, not a file (rename or move what is there), "
                 f"then open HypnoMix again.")
    from hypnomix.app import reporting as RP
    RP.install_hooks()                        # a thread that dies with an unhandled error leaves a crash record on this computer
    from hypnomix.app import guided_review as GR
    GR.settle_layout()                        # before this run's first scan: new here, or somebody who has used HypnoMix before
    start_probe_hub()
    warm_help_cache()
    from hypnomix.app import update as UP
    UP.check_in_background()                  # at most once a day, and only if it's switched on
    from hypnomix.app import diskcare as DC
    from hypnomix.app import guided_hooks as GH
    DC.start_in_background(lambda: JOB["status"] == "running" or GH.is_recording())   # hourly look; cleans weekly or when the
    # disk is nearly full, and never reads through the songs while a take is being recorded
    atexit.register(AC.remove_token_file, None, TOKEN, a.port)  # only while the file is still ours (another copy may have written its own)
    atexit.register(stop_job)                                    # quitting the app stops any running job tree cleanly
    atexit.register(stop_stem_splits)                            # ... and any stem split, which removes its half files
    atexit.register(DW.ENGINE.shutdown)                          # quitting the app stops an engine it started (also one started later, from the Studio tab)
    studio = SL.link(a.port, _READ_WATCHDOG)                     # does nothing until it is switched on
    atexit.register(studio.stop)
    if a.studio_link not in (None, "auto"):
        studio.addresses = lambda: [a.studio_link]
    if a.studio_link or studio.pairing.on:
        studio.start()
    for sig in ("SIGTERM", "SIGHUP", "SIGBREAK"):                # (the Mac app quits with SIGTERM; Windows CTRL_BREAK_EVENT sends SIGBREAK)
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), lambda *_: sys.exit(0))
    if not a.daw and not a.no_daw and os.environ.get("HYPNOMIX_DAW") != "0" and (
        DW.find_engine() is not None or SU.load().get("daw") == "hypnomix"
    ):
        a.daw = True
    if a.daw or a.session:
        DW.start_for_app(a.session)
    DW.resume_live_help_in_background()       # a 24-hour Live Help session still in date streams its logs again from boot
    url = f"http://127.0.0.1:{a.port}/" + ("daw/" if a.daw or a.session else "")
    print(f"HypnoMix app: {url}   (this computer only; Ctrl-C to stop)\nsongs are kept in {work()}", flush=True)
    if studio.running:
        st = studio.status()
        print(f"Studio Link is on for paired devices: {', '.join(st['addresses']) or st['problem']}   "
              f"(pair or turn off: http://127.0.0.1:{a.port}/studio-link)", flush=True)
    if AC.ask_code_enabled():
        AC.issue_unlock_code(port=a.port)
    if not a.no_open:
        threading.Timer(0.4, lambda: open_web(url)).start()
    from hypnomix.app import agent_files as AF
    folder = threading.Timer(5.0, AF.at_start)    # the AI agent folder, once the window is up
    folder.daemon = True
    folder.start()
    if a.daw or a.session:                    # Tune & Align's first analysis waits ~40 s on a cold librosa import:
        def _warm_librosa():                  # load it quietly once the window is up, not on the user's first click
            try:
                import librosa  # noqa: F401
            except Exception:
                pass
        t = threading.Timer(8.0, _warm_librosa)
        t.daemon = True
        t.start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    except Exception as e:                    # the server itself died: the record is offered when the app starts again
        RP.request_crash("app-server", "serve", e)
        raise


if __name__ == "__main__":
    main()
