"""AI model manager and job queue (the AI Arranger's engine room).

One AI model runs at a time, as a server process in its own process group. Starting one stops the other. A job
queue survives a page reload and an app restart. Nothing starts at import: threads begin on first use, and
everything is safe with nothing installed.

    REGISTRY                        {"ace-step-native": ModelSpec, "ace-step-1.5": ModelSpec}; the first one is offered first
    status()                        what the top-bar chip shows (models, active, free memory and disk, idle stop)
    install(model_id, choice=None)  set up in a background thread: the native engine downloads checked files (ace_native.py),
                                    the Python one is cloned and set up (needs 25 GB free)
    cancel_install(id), remove(id)  native engine only: stop its download (it can continue later), delete its files
    ensure_running(id, dit=None)    start (or restart for another dit), wait for health, return the base URL
    stop(id=None)                   SIGTERM to the process group, SIGKILL after 10 s; None = the active model
    touch(id)                       mark the model used (resets the idle timer)
    shutdown()                      the app quits: stop every model server (runs by itself at exit)

    submit(kind, params)            queue a job; jobs(limit), job(id), cancel(id)
    register_runner(kind, fn)       fn(job, progress) -> result dict; progress(frac, label)
    cancelled(job_id)               a runner asks this to see whether the person pressed Cancel

Files: <HYPNOMIX_HOME>/models/<id> (the install), <HYPNOMIX_HOME>/ai/jobs.json, <HYPNOMIX_HOME>/ai/settings.json.
"""
import atexit
import collections
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from hypnomix.core import atomic, loopback, paths
from hypnomix.core.tools import no_window_kwargs

MIN_DISK_GB = 25
KILL_AFTER_S = 10.0             # SIGTERM first, SIGKILL when the group is still there after this long
WATCHDOG_S = 2.0
MAX_JOBS = 200
DEFAULT_IDLE_STOP_MIN = 10
ACE_STEP_PIN = "ca1e85fe9430179831e6bc6be790c332190a3866"       # ace-step/ACE-Step-1.5 HEAD, 2026-12-13
ACE_STEP_REPO = "https://github.com/ace-step/ACE-Step-1.5"
DEFAULT_DIT = "acestep-v15-turbo"
BASE_DIT = "acestep-v15-base"           # Add a part (lego) runs only on this one
LM_MODEL = "acestep-5Hz-lm-1.7B"
INSTALLED_MARK = ".hypnomix-installed"


def _home():
    return Path(paths.HOME)


def models_dir():
    return _home() / "models"


def ai_dir():
    return _home() / "ai"


@dataclass
class ModelSpec:
    id: str
    name: str
    license: str
    repo: str
    pin: str
    default_dit: Optional[str] = None
    health_path: str = "/health"
    # launch(spec, port, dit) -> (argv, cwd, env); a test registry points this at a fake server
    launch: Optional[Callable] = None
    # installed(spec) -> bool; a test can override
    installed: Optional[Callable] = None
    # install_steps(spec) -> [(argv, cwd)]; a test can override
    install_steps: Optional[Callable] = None
    extra: dict = field(default_factory=dict)
    # the module that downloads, checks and removes a native engine's files (ace_native); None = install_steps
    native: Optional[object] = None

    def install_dir(self):
        return models_dir() / self.id

    def is_installed(self):
        if self.installed is not None:
            return bool(self.installed(self))
        return (self.install_dir() / INSTALLED_MARK).is_file()

    def build_launch(self, port, dit):
        if self.launch is not None:
            return self.launch(self, port, dit)
        return _ace_launch(self, port, dit)

    def build_install_steps(self):
        if self.install_steps is not None:
            return self.install_steps(self)
        d = self.install_dir()
        # The weights are fetched here, not on the first Generate: a first start that has to download ~15 GB would run
        # past ensure_running's time limit. "lego" (Add a part) needs the base DiT, which is not in the main download.
        return [(["git", "clone", self.repo, str(d)], d.parent),
                (["git", "checkout", self.pin], d),
                (["uv", "sync"], d),
                (["uv", "run", "acestep-download"], d),
                (["uv", "run", "acestep-download", "--model", BASE_DIT, "--skip-main"], d)]


def _download_env():
    """Environment for model downloads and the model server. Hugging Face's Xet transfer stalled for good partway
    through ACE-Step's weights on a 2026-12-16 install (no progress for 30 minutes on a 5 MB/s line); plain HTTPS
    downloads resume and ran at about 11 MB/s."""
    env = dict(os.environ)
    env["HF_HUB_DISABLE_XET"] = "1"
    return env


def work_root() -> Path:
    """<home>/ai/work: the model server's temp folder. acestep-api only accepts an absolute src_audio_path inside its
    own tempfile.gettempdir() (acestep/api/http/release_task_audio_paths.py), so the server runs with TMPDIR set here
    and the Arranger writes its context mixes under it."""
    d = _home() / "ai" / "work"
    d.mkdir(parents=True, exist_ok=True)
    return d


def log_path(model_id) -> Path:
    d = _home() / "ai" / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{model_id}.log"


def _venv_bin(spec, name):
    d = spec.install_dir() / ".venv"
    for p in (d / "bin" / name, d / "Scripts" / (name + ".exe")):
        if p.is_file():
            return p
    return None


def _ace_launch(spec, port, dit):
    # Start the server straight from the environment Install made. "uv run" re-checks the project's dependencies on
    # every start and goes online to do it (git sources on GitHub), which stalls a start with no network or an empty
    # uv cache; it stays only as the fallback for an install without a .venv.
    exe = _venv_bin(spec, "acestep-api")
    head = [str(exe)] if exe else ["uv", "run", "acestep-api"]
    argv = head + ["--host", "127.0.0.1", "--port", str(port), "--lm-model-path", LM_MODEL]
    env = _download_env()
    env["ACESTEP_CONFIG_PATH"] = dit or spec.default_dit or DEFAULT_DIT
    tmp = str(work_root())
    env["TMPDIR"] = env["TEMP"] = env["TMP"] = tmp
    return argv, str(spec.install_dir()), env


def _native_spec():
    from hypnomix.app import ace_native
    return ace_native.spec()


REGISTRY = {
    "ace-step-native": None,        # filled in below: ace_native needs ModelSpec from this file
    "ace-step-1.5": ModelSpec("ace-step-1.5", "ACE-Step 1.5", "MIT", ACE_STEP_REPO, ACE_STEP_PIN, default_dit=DEFAULT_DIT),
}

# ---------------------------------------------------------------- runtime state

_S = threading.RLock()          # short: guards _RT and the job list
_L = threading.RLock()          # long: ensure_running / stop / install start serialise here
_RT = {}                        # model id -> runtime dict
_WATCH = {"thread": None}


def _rt(model_id):
    with _S:
        return _RT.setdefault(model_id, {"state": "stopped", "proc": None, "port": None, "dit": None, "started_at": None,
                                         "last_used_at": None, "error": None, "log": collections.deque(maxlen=20),
                                         "installing": False})


def _spec(model_id):
    spec = REGISTRY.get(model_id)
    if spec is None:
        raise KeyError(f"unknown AI model: {model_id}")
    return spec


def _settings():
    try:
        d = atomic.load_json(ai_dir() / "settings.json", {})
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def idle_stop_min():
    v = _settings().get("idle_stop_min", DEFAULT_IDLE_STOP_MIN)
    return v if isinstance(v, (int, float)) and v >= 0 else DEFAULT_IDLE_STOP_MIN


def _free_port():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _alive(proc):
    return proc is not None and proc.poll() is None


def _health_ok(port, path, timeout=1.5):
    try:
        with loopback.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def _ensure_watchdog():
    with _S:
        t = _WATCH["thread"]
        if t is None or not t.is_alive():
            t = threading.Thread(target=_watchdog, name="ai-watchdog", daemon=True)
            _WATCH["thread"] = t
            t.start()


# ---------------------------------------------------------------- start / stop

def _kill_group(proc, grace_s=None):
    """SIGTERM to the process group, SIGKILL after KILL_AFTER_S (or grace_s); reaps the child."""
    if proc is None:
        return
    pgid = proc.pid
    if sys.platform == "win32":
        try:
            proc.terminate()
            proc.wait(KILL_AFTER_S)
        except Exception:
            proc.kill()
        return
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    deadline = time.time() + (KILL_AFTER_S if grace_s is None else grace_s)
    while time.time() < deadline:
        try:
            proc.wait(0.05)
        except subprocess.TimeoutExpired:
            continue
        # the leader is gone; give stragglers in the group the same deadline
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError):
            return
        time.sleep(0.05)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(2)
    except Exception:
        pass


def _stop_locked(model_id, error=None):
    rt = _rt(model_id)
    with _S:
        proc = rt["proc"]
    _kill_group(proc)
    _note_server(model_id, None)
    with _S:
        rt.update(proc=None, port=None, state="error" if error else "stopped", error=error, dit=None, started_at=None)


# A server outlives an app that is killed, and would hold its gigabytes for good. Its process number is written down, and
# the next start of a model ends one that was left over.

def _servers_file():
    return ai_dir() / "servers.json"


def _note_server(model_id, proc, argv=None):
    try:
        with _S:
            d = atomic.load_json(_servers_file(), {})
            d = d if isinstance(d, dict) else {}
            if proc is None:
                if d.pop(model_id, None) is None:
                    return
            else:
                d[model_id] = {"pid": proc.pid, "app": os.getpid(), "port": argv[argv.index("--port") + 1] if "--port" in argv else None}
            ai_dir().mkdir(parents=True, exist_ok=True)
            atomic.write_json(_servers_file(), d)
    except Exception:
        pass


def _command_of(pid):
    """The command line of a running process, or "" (gone, or it cannot be asked on this computer)."""
    try:
        import psutil
        return " ".join(psutil.Process(pid).cmdline())
    except ImportError:
        pass
    except Exception:
        return ""
    if sys.platform == "win32":
        return ""
    try:
        return subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=3,
                              encoding="utf-8", errors="replace").stdout.strip()
    except Exception:
        return ""


def _reap_left_over():
    """End servers of an app that is gone. Only a process that still runs with the port we gave it is touched."""
    try:
        d = atomic.load_json(_servers_file(), {})
    except Exception:
        return
    for mid, e in list(d.items()) if isinstance(d, dict) else []:
        try:
            pid, app, port = int(e["pid"]), int(e["app"]), str(e["port"])
        except (KeyError, TypeError, ValueError):
            continue
        if app == os.getpid() or (_command_of(app) and app != pid):
            continue                                    # this app's own, or another copy of the app is still running
        if port.isdigit() and ("--port %s" % port) in _command_of(pid):
            try:
                if sys.platform == "win32":
                    os.kill(pid, signal.SIGTERM)
                else:
                    os.killpg(pid, signal.SIGKILL)
            except OSError:
                pass
        _note_server(mid, None)


def shutdown():
    """The app quits: no model server stays behind, and a download stops (its parts stay, so it can continue)."""
    for mid, rt in list(_RT.items()):
        rt["cancel_install"] = True
        proc = rt["proc"]
        if proc is not None:
            _kill_group(proc, grace_s=2.0)
            _note_server(mid, None)
            rt["proc"] = None


atexit.register(shutdown)


def stop(model_id=None):
    """Stop one model, or (None) the active one. Returns status()."""
    with _L:
        ids = [model_id] if model_id else [m for m, r in list(_RT.items()) if r["proc"] is not None]
        for m in ids:
            if m in _RT and _RT[m]["proc"] is not None:
                _stop_locked(m)
    return status()


def ensure_running(model_id, dit=None, timeout_s=900):
    """Base URL of the model's server. Stops any other model first; restarts it when a different dit is asked for."""
    spec = _spec(model_id)
    with _L:
        if not spec.is_installed():
            raise RuntimeError(f"{spec.name} is not installed yet")
        _ensure_watchdog()
        _reap_left_over()
        for other, orr in list(_RT.items()):
            if other != model_id and orr["proc"] is not None:
                _stop_locked(other)
        rt = _rt(model_id)
        want = dit or (rt["dit"] if _alive(rt["proc"]) else None) or spec.default_dit
        if _alive(rt["proc"]) and rt["state"] == "running" and rt["dit"] == want:
            rt["last_used_at"] = time.time()
            return f"http://127.0.0.1:{rt['port']}"
        if rt["proc"] is not None:
            _stop_locked(model_id)
        port = _free_port()
        try:
            argv, cwd, env = spec.build_launch(port, want)
            kw = no_window_kwargs()
            if sys.platform != "win32":
                kw["start_new_session"] = True
            log = open(log_path(model_id), "ab")       # the server's own output, for "why did it fail"
            try:
                proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                        stderr=subprocess.STDOUT, **kw)
            finally:
                log.close()
        except Exception as e:
            with _S:
                rt.update(state="error", error=f"could not start {spec.name}: {e}"[:300], proc=None)
            raise RuntimeError(rt["error"])
        now = time.time()
        _note_server(model_id, proc, [str(a) for a in argv])
        with _S:
            rt.update(proc=proc, port=port, dit=want, state="starting", error=None, started_at=now, last_used_at=now)
        deadline = time.time() + timeout_s
        while True:
            if proc.poll() is not None:
                msg = f"{spec.name} stopped while starting (exit {proc.returncode})"
                break
            if _health_ok(port, spec.health_path):
                with _S:
                    rt.update(state="running", last_used_at=time.time())
                return f"http://127.0.0.1:{port}"
            if time.time() >= deadline:
                msg = f"{spec.name} did not become ready within {int(timeout_s)} seconds"
                break
            time.sleep(0.1)
        _stop_locked(model_id, error=msg)
        raise RuntimeError(msg)


def touch(model_id):
    with _S:
        _rt(model_id)["last_used_at"] = time.time()


# ---------------------------------------------------------------- install

def _free_disk_gb():
    p = models_dir()
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(str(p)).free / 1e9
    except Exception:
        return 0.0


def install(model_id, choice=None):
    """Start the install in a background thread. Returns the model's status entry. `choice` is the size of a native
    engine's download ("full" or "small"); without it, the one that suits this computer."""
    spec = _spec(model_id)
    rt = _rt(model_id)
    with _S:
        if rt["installing"]:
            return _entry(model_id)
        if spec.native is not None:
            return _install_native(spec, rt, choice)
        if spec.is_installed():
            return _entry(model_id)
        free = _free_disk_gb()
        if free < MIN_DISK_GB:
            rt["error"] = (f"Not enough free disk space: {spec.name} needs about {MIN_DISK_GB} GB and this Mac has "
                           f"{free:.0f} GB free. Free some space and try again.")
            return _entry(model_id)
        rt.update(installing=True, error=None)
        rt["log"].clear()
    threading.Thread(target=_install_run, args=(spec,), name="ai-install", daemon=True).start()
    return _entry(model_id)


def _install_native(spec, rt, choice):
    """The checks before a native engine's download, and its thread. Call with _S held."""
    offer = spec.native.offer(spec.install_dir())
    sizes = [s["id"] for s in offer["sizes"]]
    if not offer["supported"]:
        rt["error"] = offer["why"]
        return _entry(spec.id)
    choice = choice or next(s["id"] for s in offer["sizes"] if s["recommended"])
    if choice not in sizes:
        raise ValueError("Choose one of these sizes: %s." % ", ".join(sizes))
    if next(s for s in offer["sizes"] if s["id"] == choice)["left"] == 0 and spec.is_installed():
        return _entry(spec.id)
    err = spec.native.check_room(spec.install_dir(), choice, _free_disk_gb() * 1e9)
    if err:
        rt["error"] = err
        return _entry(spec.id)
    rt.update(installing=True, error=None, cancel_install=False, download={"done": 0, "total": 0, "choice": choice})
    rt["log"].clear()
    threading.Thread(target=_native_run, args=(spec, choice), name="ai-install", daemon=True).start()
    return _entry(spec.id)


def _native_run(spec, choice):
    rt = _rt(spec.id)
    err = None

    def say(line):
        with _S:
            rt["log"].append(str(line)[:300])

    def progress(done, total):
        rt["download"] = {"done": int(done), "total": int(total), "choice": choice}
    try:
        spec.native.download(spec, choice, say, progress, lambda: bool(rt.get("cancel_install")))
    except spec.native.Cancelled:
        say("Stopped. Press Download to continue where it stopped.")
    except Exception as e:
        err = str(e)[:300] or type(e).__name__
    with _S:
        rt.update(installing=False, error=err, download=None)


def cancel_install(model_id):
    """Stop a native engine's download. What has arrived stays, and the next Download continues there."""
    spec = _spec(model_id)
    if spec.native is None:
        raise ValueError("This install cannot be stopped halfway.")
    with _S:
        _rt(model_id)["cancel_install"] = True
    return _entry(model_id)


def remove(model_id):
    """Delete a native engine's files, also the parts of a download that was stopped."""
    spec = _spec(model_id)
    if spec.native is None:
        raise ValueError("Remove this model by deleting its folder: %s" % spec.install_dir())
    rt = _rt(model_id)
    with _L:
        with _S:
            if rt["installing"]:
                raise ValueError("Stop the download first.")
            if _busy_jobs():
                raise ValueError("The music model is working. Cancel the job first, or wait until it is done.")
        if rt["proc"] is not None:
            _stop_locked(model_id)
        try:
            spec.native.remove(spec)
        except OSError as e:
            raise ValueError("Some files could not be deleted: %s" % (e.strerror or e))
        with _S:
            rt.update(error=None, state="stopped")
            rt["log"].clear()
    return _entry(model_id)


def _install_run(spec):
    rt = _rt(spec.id)
    err = None
    try:
        spec.install_dir().parent.mkdir(parents=True, exist_ok=True)
        for argv, cwd in spec.build_install_steps():
            with _S:
                rt["log"].append("$ " + " ".join(str(a) for a in argv))
            p = subprocess.Popen(argv, cwd=str(cwd), env=_download_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **no_window_kwargs())
            for line in p.stdout:
                line = line.rstrip()
                if line:
                    with _S:
                        rt["log"].append(line[:300])
            p.stdout.close()
            if p.wait() != 0:
                err = f"install step failed: {' '.join(str(a) for a in argv[:2])} (exit {p.returncode})"
                break
        if err is None and spec.installed is None:
            (spec.install_dir() / INSTALLED_MARK).write_text(spec.pin + "\n", encoding="utf-8")
    except FileNotFoundError as e:
        err = f"install needs a program that is missing: {e.filename or e}"
    except Exception as e:
        err = f"install failed: {e}"[:300]
    with _S:
        rt.update(installing=False, error=err)


# ---------------------------------------------------------------- status

def _rss_mb(proc):
    if not _alive(proc):
        return 0
    try:
        import psutil
        p = psutil.Process(proc.pid)
        total = 0
        for q in [p] + p.children(recursive=True):
            try:
                total += q.memory_info().rss
            except Exception:
                pass
        return int(total / 1048576)
    except ImportError:
        pass
    except Exception:
        return 0
    try:
        out = subprocess.run(["ps", "-o", "rss=", "-g", str(proc.pid)], capture_output=True, text=True, timeout=3, encoding="utf-8").stdout
        return int(sum(int(x) for x in out.split() if x.isdigit()) / 1024)
    except Exception:
        return 0


def _free_ram_mb():
    try:
        import psutil
        return int(psutil.virtual_memory().available / 1048576)
    except ImportError:
        pass
    except Exception:
        return 0
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=3, encoding="utf-8").stdout
            page = 4096
            vals = {}
            for line in out.splitlines():
                if "page size of" in line:
                    page = int(line.split("page size of")[1].split()[0])
                elif ":" in line:
                    k, v = line.split(":", 1)
                    v = v.strip().rstrip(".")
                    if v.isdigit():
                        vals[k.strip()] = int(v)
            pages = vals.get("Pages free", 0) + vals.get("Pages inactive", 0) + vals.get("Pages speculative", 0)
            return int(pages * page / 1048576)
        if sys.platform.startswith("linux"):
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("MemAvailable:"):
                    return int(int(line.split()[1]) / 1024)
    except Exception:
        pass
    return 0


def _entry(model_id):
    spec = REGISTRY[model_id]
    rt = _rt(model_id)
    # The slow questions (the disk, and `ps` for the memory) come first: _S is also what a running job's progress and
    # Cancel wait for.
    installed = spec.is_installed()
    offer = spec.native.offer(spec.install_dir()) if spec.native is not None else None
    rss = _rss_mb(rt["proc"])
    with _S:
        if rt["installing"]:
            state = "installing"
        elif not installed:
            state = "error" if rt["error"] else "not_installed"
        else:
            state = rt["state"]
        proc = rt["proc"]
        e = {"id": spec.id, "name": spec.name, "license": spec.license, "state": state, "installed": installed,
             "port": rt["port"], "dit": rt["dit"], "rss_mb": rss if proc is not None else 0, "started_at": rt["started_at"],
             "last_used_at": rt["last_used_at"], "error": rt["error"], "install_log_tail": list(rt["log"])}
        if spec.native is not None:
            e["offer"] = offer
            e["download"] = rt.get("download")
    return e


def status():
    models = [_entry(m) for m in list(REGISTRY)]
    active = next((m["id"] for m in models if m["state"] in ("starting", "running")), None)
    return {"models": models, "active": active, "free_ram_mb": _free_ram_mb(),
            "free_disk_gb": round(_free_disk_gb(), 1), "idle_stop_min": idle_stop_min()}


# ---------------------------------------------------------------- watchdog

def _busy_jobs():
    with _S:
        return any(j["state"] in ("queued", "running") for j in _load_jobs())


def _watch_once():
    idle_s = idle_stop_min() * 60
    for mid, rt in list(_RT.items()):
        with _S:
            proc, state, last = rt["proc"], rt["state"], rt["last_used_at"]
        if proc is None or state == "starting":
            continue
        if proc.poll() is not None:
            with _S:
                if rt["proc"] is proc:
                    name = REGISTRY[mid].name if mid in REGISTRY else mid
                    rt.update(state="error", proc=None, port=None, started_at=None, dit=None,
                              error=f"{name} stopped unexpectedly (exit {proc.returncode})")
            continue
        if state == "running" and last is not None and time.time() - last > idle_s and not _busy_jobs():
            if _L.acquire(blocking=False):
                try:
                    if rt["proc"] is proc:
                        _stop_locked(mid)
                finally:
                    _L.release()


def _watchdog():
    while True:
        time.sleep(WATCHDOG_S)
        try:
            _watch_once()
        except Exception:
            pass


# ---------------------------------------------------------------- job queue

_J = {"jobs": None, "thread": None, "runners": {}, "cv": threading.Condition(_S)}


def _jobs_file():
    return ai_dir() / "jobs.json"


def _load_jobs():
    """The job list (loaded on first use; jobs left 'running' go back to 'queued'). Call with _S held."""
    if _J["jobs"] is None:
        data = atomic.load_json(_jobs_file(), [])
        data = data if isinstance(data, list) else []
        for j in data:
            if isinstance(j, dict) and j.get("state") == "running":
                j["state"] = "queued"
                j["progress"] = 0.0
                j.pop("cancel_requested", None)
        _J["jobs"] = [j for j in data if isinstance(j, dict) and "id" in j]
        _save_jobs()
    return _J["jobs"]


def _save_jobs():
    jobs_ = _J["jobs"]
    if len(jobs_) > MAX_JOBS:
        extra = len(jobs_) - MAX_JOBS
        keep = []
        for j in jobs_:
            if extra > 0 and j["state"] in ("done", "failed", "cancelled"):
                extra -= 1
                continue
            keep.append(j)
        jobs_[:] = keep
    try:
        ai_dir().mkdir(parents=True, exist_ok=True)
        atomic.write_json(_jobs_file(), jobs_)
    except Exception:
        pass


def register_runner(kind, fn):
    with _S:
        _J["runners"][kind] = fn


def submit(kind, params):
    with _S:
        lst = _load_jobs()
        j = {"id": f"{int(time.time() * 1000):x}{os.urandom(3).hex()}", "kind": kind, "params": params or {},
             "state": "queued", "progress": 0.0, "label": "Waiting", "created_at": time.time(),
             "started_at": None, "finished_at": None, "result": None, "error": None}
        lst.append(j)
        _save_jobs()
        _ensure_worker()
        _J["cv"].notify_all()
        return dict(j)


def jobs(limit=50):
    with _S:
        lst = _load_jobs()
        return [dict(j) for j in lst[-limit:]][::-1] if limit else []


def job(job_id):
    with _S:
        for j in _load_jobs():
            if j["id"] == job_id:
                return dict(j)
    return None


def cancelled(job_id):
    with _S:
        for j in _load_jobs():
            if j["id"] == job_id:
                return bool(j.get("cancel_requested")) or j["state"] == "cancelled"
    return False


def cancel(job_id):
    with _S:
        for j in _load_jobs():
            if j["id"] == job_id:
                if j["state"] == "queued":
                    j.update(state="cancelled", label="Cancelled", finished_at=time.time())
                elif j["state"] == "running":
                    j["cancel_requested"] = True
                    j["label"] = "Cancelling"
                _save_jobs()
                return dict(j)
    return {"error": "no such job"}


def resume():
    """Start the worker if jobs are waiting (e.g. ones put back to "queued" after the app restarted). Call it once
    the runners are registered, so a waiting job never meets a missing runner."""
    with _S:
        if any(j["state"] == "queued" for j in _load_jobs()):
            _ensure_worker()
            _J["cv"].notify_all()


def _ensure_worker():
    t = _J["thread"]
    if t is None or not t.is_alive():
        t = threading.Thread(target=_worker, name="ai-jobs", daemon=True)
        _J["thread"] = t
        t.start()


def _worker():
    me = threading.current_thread()
    while True:
        with _S:
            nxt = None
            while nxt is None:
                if _J["thread"] is not me:          # replaced (a test resets the queue): this one ends
                    return
                nxt = next((j for j in _load_jobs() if j["state"] == "queued"), None)
                if nxt is None:
                    _J["cv"].wait(timeout=30)
            nxt.update(state="running", started_at=time.time(), label="Starting")
            _save_jobs()
            fn = _J["runners"].get(nxt["kind"])
            snapshot = dict(nxt)

        def progress(frac, label="", _j=nxt):
            with _S:
                _j["progress"] = max(0.0, min(1.0, float(frac)))
                if label:
                    _j["label"] = str(label)
                _save_jobs()
        result, err = None, None
        if fn is None:
            err = f"no runner is registered for '{nxt['kind']}'"
        else:
            try:
                result = fn(snapshot, progress)
            except Exception as e:
                # ValueError / RuntimeError carry the runners' own plain-language messages: show them as they are
                if isinstance(e, (ValueError, RuntimeError)) and str(e):
                    err = str(e)[:400]
                else:
                    err = (f"{type(e).__name__}: {e}" if str(e) else type(e).__name__)[:300]
        with _S:
            if err is not None:
                nxt.update(state="failed", error=err, label="Failed")
            elif nxt.get("cancel_requested"):
                nxt.update(state="cancelled", label="Cancelled")
            else:
                nxt.update(state="done", result=result, progress=1.0, label="Done")
            nxt["finished_at"] = time.time()
            _save_jobs()


REGISTRY["ace-step-native"] = _native_spec()
