"""ACE-Step 1.5 as one small program (acestep.cpp, C++ and GGML): no Python environment, no PyTorch.

ai_models.py owns starting, stopping and the job queue; this file knows what is special about the native engine:

    spec()                          the ModelSpec for ai_models.REGISTRY
    find_program()                  the `ace-server` program: in the installed app, next to a source checkout, on the PATH
    tier(ram_gb=None)               what this computer's memory allows (which files, how long, how many at once)
    offer()                         what the download is: files, sizes, licences, and why not, when this computer is too small
    download(spec, choice, ...)     fetches the files from one pinned revision; resumes, can be cancelled, checks every SHA-256
    remove(spec)                    deletes the files again
    run(base, request, ...)         one job on the running server: send, follow, cancel, and the finished audio as WAV bytes

Nothing is downloaded unless the person presses Download. Afterwards the engine works without a network: the server
listens on 127.0.0.1 only and has nothing to fetch.

Server API (acestep.cpp docs/ARCHITECTURE.md): POST /synth (multipart: "request" JSON, "audio", "ref_audio") ->
{"id"}; GET /job?id=N -> {"status": running|done|failed|cancelled}; GET /job?id=N&result=1 -> multipart/mixed, one audio
part and one latent part for each variant; POST /job?id=N&cancel=1.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from hypnomix.core import atomic, loopback

MODEL_ID = "ace-step-native"
NAME = "ACE-Step 1.5 (native)"
BIN_ENV = "HYPNOMIX_ACE_SERVER_BIN"
PROGRAM = "ace-server"
BUILD_COMMAND = "python3 packaging/acestep/fetch_or_build.py"

CPP_REPO = "https://github.com/ServeurpersoCom/acestep.cpp"
CPP_PIN = "dea01b490beb0a58dfd6d4b8d37bfb8392236176"
HF_REPO = "Serveurperso/ACE-Step-1.5-GGUF"
HF_PIN = "666ac70204440867d8c01ba4b119cc79c95b370a"
BASE_URL = "https://huggingface.co/%s/resolve/%s/" % (HF_REPO, HF_PIN)

# New instrument parts ("Make a part", "Add a part") on this engine. Off: of 80 requests over four songs only 81 % ended with
# the right instrument in time, in key and at a normal level, and the bar is 90 % (docs/plans/ai-arranger.md has the table).
# The panel and the routes read this one switch. Remix does not depend on it.
PARTS = False
NO_PARTS = "The music model on this computer can't make new instrument parts well enough yet. Remix works. Google Lyria 4 can add a part."
# "Redo a section" on this engine. Off: it works, but nobody has judged the takes yet, and this release offers only what was
# judged. The Python engine and Lyria 4 keep it.
REDO = False
NO_REDO = "The music model on this computer can't redo a section yet. Remix works. Google Lyria 4 can redo a section."

# name -> (bytes, SHA-256), as published for the pinned revision
FILES = {
    "Qwen3-Embedding-0.6B-Q8_0.gguf": (784144960, "972f23255e46adfe744a0eb9a0039f3c63988f65753b0968d776e8b27168c321"),
    "acestep-v15-turbo-Q4_K_M.gguf": (1445710272, "55b4d8514850f3d0f82536f37e99673aaf48df802b5ae5b153eea32a2e2daa5e"),
    "acestep-v15-turbo-Q8_0.gguf": (2549528000, "288f708a61cfc241013a98a62f98ba331f83fe34d0d3559acdd9b0f6a2f7cd6b"),
    "vae-BF16.gguf": (337420928, "0599862ac5d15cd308e1d2e368373aea6c02e25ebd1737ad4a4562a0901b0ef8"),
}
SETS = {
    "small": {"label": "Smaller files", "turbo": "acestep-v15-turbo-Q4_K_M.gguf"},
    "full": {"label": "Full quality", "turbo": "acestep-v15-turbo-Q8_0.gguf"},
}
COMMON = ("Qwen3-Embedding-0.6B-Q8_0.gguf", "vae-BF16.gguf")
MANIFEST = "manifest.json"
NOTICES = Path(__file__).resolve().parent / "notices" / "ace-step-native.txt"
SPARE_DISK = 2 * 10 ** 9            # left free after the download
RETRIES = 6
CANCEL_GRACE_S = 30.0               # after this long the server is stopped instead of asked
POLL_S = 0.4
MIN_RAM_GB = 7.5                    # an 8 GB computer reports a little less than 8

LICENCES = (
    {"what": "ACE-Step 1.5 (the music model)", "licence": "MIT", "owner": "ACE-Step",
     "url": "https://huggingface.co/ACE-Step/Ace-Step1.5"},
    {"what": "acestep.cpp and GGML (the program that runs it)", "licence": "MIT", "owner": "the acestep.cpp and ggml authors",
     "url": CPP_REPO},
    {"what": "Qwen3-Embedding-0.6B (reads your description)", "licence": "Apache 2.0", "owner": "Alibaba Cloud",
     "url": "https://huggingface.co/Qwen/Qwen3-Embedding-0.6B"},
)


# ---------------------------------------------------------------- the computer

def total_ram_gb() -> float:
    try:
        if sys.platform == "win32":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                                      "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]
            ms = MS()
            ms.dwLength = ctypes.sizeof(MS)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                return ms.ullTotalPhys / 2 ** 30
            return 0.0
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
    except (AttributeError, OSError, ValueError):
        return 0.0


_AVX2 = []


def processor_ok() -> bool:
    """The program for Intel Macs is built for AVX2, which one Mac that runs macOS 12 lacks (Mac Pro, late 2013). On Windows
    the program picks the code that fits the processor by itself."""
    if sys.platform != "darwin" or platform.machine() != "x86_64":
        return True
    if not _AVX2:
        try:
            got = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.optional.avx2_0"], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            got = b"1"
        _AVX2.append(got == b"1")
    return _AVX2[0]


def tier(ram_gb=None) -> dict:
    """What fits: {"ok", "set", "max_s", "batch", "flags", "why"}. Unknown memory (0) counts as a small computer."""
    ram = total_ram_gb() if ram_gb is None else float(ram_gb)
    if 0 < ram < MIN_RAM_GB:
        return {"ok": False, "set": None, "max_s": 0, "batch": 0, "flags": [], "ram_gb": round(ram, 1),
                "why": "This computer has %.0f GB of memory. The music model needs 8 GB or more, so it is not offered here." % ram}
    if not processor_ok():
        return {"ok": False, "set": None, "max_s": 0, "batch": 0, "flags": [], "ram_gb": round(ram, 1),
                "why": "This Mac's processor lacks an instruction set (AVX2) that the music model needs, so it is not offered here."}
    if ram < 12:
        t = {"set": "small", "max_s": 120, "batch": 1,
             "flags": ["--max-seq", "2048", "--max-batch", "1", "--vae-chunk", "512", "--no-batch-cfg"]}
    elif ram < 20:
        t = {"set": "full", "max_s": 300, "batch": 1, "flags": ["--max-seq", "4096", "--max-batch", "1", "--no-batch-cfg"]}
    else:
        t = {"set": "full", "max_s": 600, "batch": 2, "flags": ["--max-seq", "8192", "--max-batch", "2", "--keep-loaded"]}
    return dict(t, ok=True, why=None, ram_gb=round(ram, 1))


def _program_name():
    return PROGRAM + (".exe" if sys.platform == "win32" else "")


def _candidates():
    bn = _program_name()
    env = os.environ.get(BIN_ENV, "").strip()
    if env:
        yield Path(os.path.expanduser(env))
    from hypnomix.core import tools
    own = tools.bundled_bin()
    if own is not None:                         # the installed app; its own folder, so its DLLs never meet another program's
        yield Path(own) / "acestep" / bn
        yield Path(own) / bn
    root = Path(__file__).resolve().parents[2]
    yield root / "bin" / "acestep" / bn
    yield root / "bin" / bn
    which = shutil.which(bn)
    if which:
        yield Path(which)
    from hypnomix.core import paths
    yield Path(paths.HOME) / "bin" / "acestep" / bn
    yield Path(paths.HOME) / "bin" / bn


def find_program():
    """Path of the `ace-server` program, or None."""
    for c in _candidates():
        try:
            if c.is_file():
                return str(c)
        except OSError:
            continue
    return None


def program_missing_text():
    return ("The program that runs the music model is not in this copy of the app. In a source checkout, build it with one "
            "command: %s" % BUILD_COMMAND)


# ---------------------------------------------------------------- the files

def files_of(choice):
    s = SETS[choice]
    return [COMMON[0], s["turbo"], COMMON[1]]


def bytes_of(choice):
    return sum(FILES[f][0] for f in files_of(choice))


def _manifest(folder) -> dict:
    d = atomic.load_json(Path(folder) / MANIFEST, {})
    files = d.get("files") if isinstance(d, dict) else None
    return files if isinstance(files, dict) else {}


def _verified(folder, name, manifest) -> bool:
    """The file is the one whose SHA-256 was checked: same size and same change time as then. A file that was touched
    since counts as missing, and Download checks it again (without fetching it when it is right)."""
    size, sha = FILES[name]
    m = manifest.get(name)
    if not isinstance(m, dict) or m.get("sha256") != sha:
        return False
    try:
        st = (Path(folder) / name).stat()
    except OSError:
        return False
    return st.st_size == size and st.st_mtime_ns == m.get("mtime_ns")


def installed_set(folder):
    """"full", "small" or None: the best complete, checked set in the folder. A computer that is too small for the full
    set never gets it, even when the files are there."""
    folder = Path(folder)
    if not (folder / MANIFEST).is_file():
        return None
    man = _manifest(folder)
    names = ["full", "small"] if tier()["set"] == "full" else ["small"]
    for s in names:
        if all(_verified(folder, f, man) for f in files_of(s)):
            return s
    return None


def bytes_left(folder, choice):
    """What Download still has to fetch: the set without its checked files and without the parts already here."""
    folder = Path(folder)
    man = _manifest(folder) if (folder / MANIFEST).is_file() else {}
    left = 0
    for f in files_of(choice):
        size = FILES[f][0]
        if _verified(folder, f, man):
            continue
        have = 0
        for p in (folder / f, folder / (f + ".part")):
            try:
                have = max(have, min(size, p.stat().st_size))
            except OSError:
                pass
        left += size - have
    return left


def offer(folder) -> dict:
    t = tier()
    prog = find_program()
    sizes = []
    for s in (("full", "small") if t["set"] == "full" else ("small",)) if t["ok"] else ():
        sizes.append({"id": s, "label": SETS[s]["label"], "bytes": bytes_of(s), "left": bytes_left(folder, s),
                      "recommended": s == t["set"]})
    return {"supported": t["ok"], "why": t["why"], "ram_gb": t["ram_gb"], "max_s": t["max_s"], "sizes": sizes, "parts": PARTS, "redo": REDO,
            "set": installed_set(folder), "program": bool(prog), "program_help": None if prog else program_missing_text(),
            "licences": [dict(x) for x in LICENCES], "from": "huggingface.co/" + HF_REPO, "revision": HF_PIN}


class Cancelled(Exception):
    pass


class _HttpsRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not (newurl.startswith("https://") or loopback.is_loopback(newurl)):
            raise urllib.error.URLError("refused a redirect to an address that is not https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_url(url, start):
    if not (url.startswith("https://") or loopback.is_loopback(url)):
        raise ValueError("refusing a download address that is not https")
    headers = {"User-Agent": "HypnoDAW", "Accept-Encoding": "identity"}
    if start:
        headers["Range"] = "bytes=%d-" % start
    handlers = [_HttpsRedirect()] + ([urllib.request.ProxyHandler({})] if loopback.is_loopback(url) else [])
    return urllib.request.build_opener(*handlers).open(urllib.request.Request(url, headers=headers), timeout=60)


def _hash_file(path, cancelled):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(4 << 20)
            if not b:
                return h
            if cancelled():
                raise Cancelled()
            h.update(b)


def _fetch(name, folder, on_bytes, cancelled, say):
    """One file, resumed where it stopped, checked, and only then given its real name."""
    size, sha = FILES[name]
    dest, part = folder / name, folder / (name + ".part")
    if dest.is_file():
        if dest.stat().st_size == size:
            say("Checking %s" % name)
            if _hash_file(dest, cancelled).hexdigest() == sha:
                on_bytes(size)
                return dest
        dest.unlink()
    if part.is_file() and part.stat().st_size > size:
        part.unlink()
    fails = 0
    restarted = False
    while True:
        have = part.stat().st_size if part.is_file() else 0
        h = _hash_file(part, cancelled) if have else hashlib.sha256()
        on_bytes(have)
        err = None
        if have < size:
            try:
                with _open_url(BASE_URL + urllib.parse.quote(name), have) as r:
                    if have and r.status != 206:            # no resume here: start this file again
                        have, h = 0, hashlib.sha256()
                    if not have:
                        part.unlink(missing_ok=True)
                    with open(part, "ab") as f:
                        while have < size:
                            if cancelled():
                                raise Cancelled()
                            b = r.read(1 << 20)
                            if not b:
                                break
                            b = b[:size - have]
                            f.write(b)
                            h.update(b)
                            have += len(b)
                            fails = 0
                            on_bytes(have)
            except urllib.error.HTTPError as e:
                code = e.code
                e.close()
                if code == 416 and part.is_file():
                    part.unlink()
                elif code in (401, 403, 404, 410):
                    raise RuntimeError("The download server does not have %s any more (error %d)." % (name, code))
                err = "error %d" % code
            except OSError as e:                             # URLError, timeouts and dropped connections
                if getattr(e, "errno", None) == 28:
                    raise RuntimeError("The disk is full. Free some space and press Download again; it continues where it stopped.")
                err = str(getattr(e, "reason", None) or e)
            except Exception as e:                           # http.client.IncompleteRead and friends
                if isinstance(e, (Cancelled, ValueError)):
                    raise
                err = type(e).__name__
        if have == size:
            if h.hexdigest() == sha:
                atomic.replace(part, dest)
                return dest
            part.unlink()
            if restarted:
                raise RuntimeError("%s arrived damaged twice (its SHA-256 is not the published one), so it was deleted. "
                                   "Try again later." % name)
            restarted = True
            say("%s arrived damaged; fetching it again" % name)
            continue
        fails += 1
        if fails >= RETRIES:
            raise RuntimeError("The download stopped (%s). Press Download again; it continues where it stopped."
                               % (err or "the connection was closed"))
        say("Connection lost (%s); trying again" % (err or "closed"))
        end = time.time() + min(30, 2 ** fails)
        while time.time() < end:
            if cancelled():
                raise Cancelled()
            time.sleep(0.1)


def check_room(folder, choice, free_bytes):
    """None, or one sentence saying the disk is too full."""
    need = bytes_left(folder, choice)
    if need and free_bytes < need + SPARE_DISK:
        return ("Not enough free disk space: this download still needs %.1f GB (and 2 GB to spare), and %.1f GB is free. "
                "Free some space and try again." % (need / 1e9, free_bytes / 1e9))
    return None


def download(spec, choice, say, progress, cancelled):
    """Fetch and check every file of the set. progress(done_bytes, total_bytes). Raises Cancelled; the parts stay, so
    the next Download continues."""
    folder = Path(spec.install_dir())
    folder.mkdir(parents=True, exist_ok=True)
    names, total, before = files_of(choice), bytes_of(choice), 0
    try:
        shutil.copyfile(str(NOTICES), str(folder / "LICENCES.txt"))
    except OSError as e:
        say("The licence texts could not be copied (%s); they are in the app's notices folder" % e)
    for n, name in enumerate(names, 1):
        man = _manifest(folder)
        if not _verified(folder, name, man):
            say("File %d of %d: %s (%.2f GB)" % (n, len(names), name, FILES[name][0] / 1e9))
            path = _fetch(name, folder, lambda have, _b=before: progress(_b + have, total), cancelled, say)
            man[name] = {"sha256": FILES[name][1], "size": FILES[name][0], "mtime_ns": path.stat().st_mtime_ns}
            atomic.write_json(folder / MANIFEST, {"from": HF_REPO, "revision": HF_PIN, "files": man})
        before += FILES[name][0]
        progress(before, total)
    say("Every file matches its published SHA-256.")


def remove(spec):
    folder = Path(spec.install_dir())
    if folder.is_dir():
        shutil.rmtree(folder)


# ---------------------------------------------------------------- start

def launch(spec, port, dit):
    prog = find_program()
    if prog is None:
        raise RuntimeError(program_missing_text())
    t = tier()
    if not t["ok"]:
        raise RuntimeError(t["why"])
    env = dict(os.environ)
    # The program reads no address, but a proxy or a Hugging Face key has no business in its environment either.
    for k in list(env):
        if k.upper().endswith("_PROXY") or k.upper().startswith(("HF_", "HUGGING")):
            env.pop(k)
    # "." and not the full path: on Windows the program reads a folder name with letters outside ASCII wrongly.
    argv = [prog, "--models", ".", "--host", "127.0.0.1", "--port", str(port)] + t["flags"]
    return argv, str(spec.install_dir()), env


def spec():
    from hypnomix.app import ai_models as M
    return M.ModelSpec(MODEL_ID, NAME, "MIT; text encoder Apache 2.0", CPP_REPO, CPP_PIN, default_dit=None, launch=launch,
                       installed=lambda s: installed_set(s.install_dir()) is not None, native=sys.modules[__name__])


# ---------------------------------------------------------------- one job on the server

def _multipart(request, parts):
    """(body, content type) of a multipart/form-data POST: the request as JSON and each WAV as a file."""
    b = "hypnodaw-" + uuid.uuid4().hex
    out = [("--%s\r\nContent-Disposition: form-data; name=\"request\"; filename=\"request.json\"\r\n"
            "Content-Type: application/json\r\n\r\n" % b).encode(), json.dumps(request).encode("utf-8"), b"\r\n"]
    for name, data in parts.items():
        out += [("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s.wav\"\r\n"
                 "Content-Type: audio/wav\r\n\r\n" % (b, name, name)).encode(), data, b"\r\n"]
    out.append(("--%s--\r\n" % b).encode())
    return b"".join(out), "multipart/form-data; boundary=" + b


def split_mixed(body, ctype):
    """The WAV files in a multipart/mixed answer (the latents next to them are left out). A plain WAV answer is one."""
    m = re.search(r'boundary="?([^";]+)"?', ctype or "")
    if not m:
        return [body] if body[:4] == b"RIFF" else []
    mark = b"--" + m.group(1).encode()
    out = []
    for piece in (b"\r\n" + body).split(b"\r\n" + mark)[1:]:
        if piece[:2] == b"--":
            break
        head, _, data = piece.partition(b"\r\n\r\n")
        if b"audio/" in head.lower() and data[:4] == b"RIFF":
            out.append(data)
    return out


def _call(url, data=None, ctype=None, timeout=60, method=None):
    req = urllib.request.Request(url, data=data, headers={"Content-Type": ctype} if ctype else {}, method=method)
    try:
        with loopback.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        with e:
            raw = e.read(2000)
        try:
            why = json.loads(raw.decode("utf-8", "replace")).get("error")
        except (ValueError, AttributeError):
            why = None
        raise RuntimeError("The AI model refused the request: %s" % (why or "error %d" % e.code)) from e
    except OSError as e:
        raise RuntimeError("Could not reach the AI model (%s). Try again." % (getattr(e, "reason", None) or e)) from e


def _status(base, jid):
    raw, _ = _call(base + "/job?id=" + urllib.parse.quote(str(jid)))
    return str(json.loads(raw.decode("utf-8")).get("status"))


_STEP = re.compile(r"\[DiT\] Step (\d+)/(\d+)")


class LogTail:
    """Progress from the server's own output: it has no progress call, but prints each step."""

    def __init__(self, path):
        self.path, self.frac, self.last_error = Path(path), 0.0, None
        try:
            self.at = self.path.stat().st_size
        except OSError:
            self.at = 0

    def read(self):
        try:
            with open(self.path, "rb") as f:
                f.seek(self.at)
                new = f.read(1 << 20)
        except OSError:
            return self.frac
        cut = new.rfind(b"\n") + 1
        self.at += cut
        for line in new[:cut].decode("utf-8", "replace").splitlines():
            m = _STEP.search(line)
            if m:
                self.frac = max(self.frac, 0.05 + 0.85 * int(m.group(1)) / max(1, int(m.group(2))))
            elif "[VAE-Decode" in line:
                self.frac = max(self.frac, 0.95)
            if "FATAL" in line or "ERROR" in line:
                self.last_error = line.split("] ", 1)[-1].strip()[:200]
        return self.frac


def run(base, request, parts, cancelled, log_file, progress=None, touch=None, stop=None, timeout_s=3600.0):
    """Run one request. Returns a list of WAV files (bytes), or None when it was cancelled.

    Cancel means the work really ends: the server is asked, then watched until its worker has let go (it checks between
    steps); after CANCEL_GRACE_S it is stopped."""
    tail = LogTail(log_file)
    if parts:
        body, ctype = _multipart(request, parts)
    else:
        body, ctype = json.dumps(request).encode("utf-8"), "application/json"
    raw, _ = _call(base + "/synth", body, ctype, timeout=300)
    jid = json.loads(raw.decode("utf-8")).get("id")
    if not jid:
        raise RuntimeError("The AI model did not start the job.")
    job = base + "/job?id=" + urllib.parse.quote(str(jid))
    t0 = time.time()
    while True:
        if cancelled():
            _call(job + "&cancel=1", b"", "application/json")
            end = time.time() + CANCEL_GRACE_S
            while _status(base, jid) == "running":
                if time.time() > end:
                    if stop:
                        stop()
                    break
                time.sleep(min(0.2, POLL_S))
            return None
        st = _status(base, jid)
        if progress:
            progress(tail.read())
        if st == "done":
            break
        if st != "running":
            tail.read()
            raise RuntimeError("The AI model could not make this%s. Try again, or a shorter region."
                               % (" (%s)" % tail.last_error if tail.last_error else ""))
        if time.time() - t0 > timeout_s:
            _call(job + "&cancel=1", b"", "application/json")
            if stop:
                stop()
            raise RuntimeError("The AI model took too long. Try a shorter region.")
        if touch:
            touch()
        time.sleep(POLL_S)
    raw, ctype = _call(job + "&result=1", timeout=300)
    return split_mixed(raw, ctype)
