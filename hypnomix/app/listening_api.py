"""The Listening Zone's side of the app's server: everything below /api/remix/, on this computer only.

It works on the desk Studio Link has (remix_desk.py): one list of songs, one set of notes and stars, one lock, one watcher for
orders, whether a phone or this page asks. Studio Link may be off.

    GET          overview                              songs, versions, stars, notes; the folder shown; whether an agent may start
    GET          waiting                               the versions an agent made that wait for a decision, the newest first
    GET, HEAD    audio/<slug>/<file>                   a sound, or the part of it that was asked for (?wav=1: as WAV)
    GET          loudness/<slug>/<letter>/<version>    {"lufs": -9.8, "peak": -0.3}, or nulls: to hear versions equally loud
    GET, POST    comments/<slug>/<letter>/<version>    notes; DELETE .../<id>
    POST         voice/<slug>/<letter>/<version>?t=    a recording for a note; GET voice/<id>
    POST         rating/<slug>/<letter>/<version>      {"stars": 1-5 or null}
    POST         review/<slug>/<letter>/<version>      {"approve": true or false}, or {"approve": false, "declined": true}: not this one
    POST         remix/<slug>/<letter>/default         {"version": "2"}
    GET, POST    jobs                                  orders for the AI agent; DELETE jobs/<id> while it waits
    POST         folder    {"choose": true}, {"folder": "..."} or {"standard": true}: which folder is shown
    POST         agent     {"on": true or false}, with "choose" or "folder" for the project folder the agent works in
    POST         upload?name=&changed=                 a song dropped on the page: kept as a new file in the folder that is shown

Reads need the page's cookie or token, because an <audio> element can send nothing but the cookie. Whatever changes something
needs the token header, and the page's own origin (server.py checks that for every request). No answer holds a path: a folder is
named by its last part. No sound is changed or deleted.
"""
import atexit
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import parse_qsl

from hypnomix.app import access as AC
from hypnomix.app import listening_places as LP
from hypnomix.app import remix_desk as RD
from hypnomix.app import studio_link as SL
from hypnomix.app.remix_desk import Refused
from hypnomix.core import atomic as AT
from hypnomix.core import paths

BASE = "/api/remix/"
DESK_ROUTES = ("comments", "voice", "rating", "review", "remix", "jobs")
MAX_UPLOAD = 2 * 1024 ** 3
SPARE = 500 * 1024 ** 2              # what an upload leaves free on the disk
KEPT_COPIES = 4                      # WAV copies of files a browser cannot play: only those listened to last
KEPT_LEVELS = 5000                   # measured files that are remembered
MAX_MEASURED = 30 * 60               # seconds: a longer file is not measured, it would need too much memory
AFCONVERT = "/usr/bin/afconvert"      # every Mac has it
_COPYING, _MEASURING = threading.Lock(), threading.Lock()
_ENDS = set()


def serve(h, path, query, token, port, watchdog):
    """Answer one request below /api/remix/. `h` is the server's handler; it has checked where the request comes from."""
    method, route = h.command, path[len(BASE):]
    if not (AC.is_authorized(h.headers, token) if method in ("GET", "HEAD") else _has_token(h.headers, token)):
        return _send(h, 403, {"error": "open the app's own page to do this"}, close=True)
    studio = SL.link(port, watchdog)
    desk = studio.desk
    desk.start("page")
    if desk not in _ENDS:
        _ENDS.add(desk)
        atexit.register(desk.stop, "page")
    try:
        status, answer = _answer(h, studio, method, route, dict(parse_qsl(query)))
        if isinstance(answer, RD.Sound):
            return SL.send_sound(h, answer)
        return _send(h, status, answer)
    except Refused as r:
        return _send(h, r.status, {"error": r.message}, r.headers, close=method not in ("GET", "HEAD"))
    except OSError as e:
        if isinstance(e, (ConnectionError, TimeoutError)):
            raise
        if method in ("GET", "HEAD"):
            return _send(h, 404, {"error": "That file cannot be opened. Its disk may be gone, or HypnoMix may not read it."})
        return _send(h, 500, {"error": f"That could not be saved ({e.strerror or 'the disk refused it'}). Nothing was changed."}, close=True)


def _has_token(headers, token):
    given = headers.get("X-Hypnomix") or ""
    return bool(token) and hmac.compare_digest(given.encode("utf-8", "replace"), str(token).encode("utf-8"))


def _send(h, status, answer, headers=None, close=False):
    if h.command != "HEAD":
        return h.send(status, answer, extra=headers, close=close)
    h.send_response(status)
    h.send_header("Content-Length", "0")
    h.end_headers()


def _body(h, limit):
    """The bytes of the request, or None once it has been refused."""
    if h.headers.get("Transfer-Encoding"):
        raise Refused(400, "Send the body with a Content-Length.")
    size = (h.headers.get("Content-Length") or "0").strip()
    if not re.fullmatch(r"[0-9]{1,18}", size):
        raise Refused(400, "Content-Length is not valid.")
    if int(size) > limit:
        raise Refused(413, "That recording is too long." if limit == RD.MAX_RECORDING else "The request is too large.")
    data = h.rfile.read(int(size))
    h._disarm()
    if len(data) < int(size):
        raise Refused(400, "The request ended early.")
    return data


def _json(h):
    try:
        value = json.loads(_body(h, RD.MAX_JSON).decode("utf-8") or "{}")
    except (ValueError, RecursionError):
        raise Refused(400, "The body is not valid JSON.") from None
    if not isinstance(value, dict):
        raise Refused(400, "The body must be a JSON object.")
    return value


def _answer(h, studio, method, route, query):
    desk, first = studio.desk, route.split("/")[0]
    if method in ("GET", "HEAD"):
        if route == "overview":
            return 200, overview(desk)
        if route == "waiting":
            return 200, waiting(desk)
        if first == "audio":
            sound = desk.answer(method, route, query, {}, phone=False)
            return 200, playable(desk, sound) if query.get("wav") == "1" else sound
        if first == "loudness" and route.count("/") == 3:
            return 200, loudness(desk, desk._find(*route.split("/")[1:])[2]["path"])
        if first in ("comments", "voice", "jobs"):
            out = desk.answer(method, "api/owner/" + route, query, {}, phone=False)
            return (200, out) if isinstance(out, RD.Sound) else out
        raise Refused(404, "No such route.")
    if method == "POST" and route == "upload":
        return upload(h, desk, query)
    kind = ""
    if method == "POST" and first == "voice":
        kind = h.headers.get_content_type()
        if kind not in RD.RECORDINGS:
            raise Refused(415, "Send the recording as mp4, webm, mpeg, ogg or wav.")
        h._disarm()                                                 # a long recording may take longer than other requests
        body = _body(h, RD.MAX_RECORDING)
    else:
        body = _json(h)
    if method == "POST" and route == "folder":
        return choose_folder(desk, body)
    if method == "POST" and route == "agent":
        return choose_agent(studio, body)
    if first not in DESK_ROUTES or method not in ("POST", "DELETE"):
        raise Refused(404, "No such route.")
    key = h.headers.get("Idempotency-Key") or ""
    if len(key) > 200:
        raise Refused(400, "The Idempotency-Key is too long.")
    status, out = desk.answer(method, "api/owner/" + route, query, body, kind, key, phone=False)
    if first == "voice" and out.get("url"):
        out = dict(out, url=BASE + "voice/" + out["id"])
    return status, out


# ---------------------------------------------------------------- what the page is told
def agent(desk):
    s = desk.switches()
    there = bool(s["folder"]) and os.path.isdir(s["folder"])
    return {"on": s["agent"], "ready": bool(desk.runner(here=True)), "found": bool(RD.find_program(s["program"])),
            "program": RD.PROGRAMS[s["program"]], "folder": os.path.basename(s["folder"].rstrip("/\\")) if there else ""}


def folder(desk):
    from hypnomix.workflow.library import renders_root
    shown, readable = desk.shown(), True
    try:
        with os.scandir(shown) as found:
            next(found, None)
    except PermissionError:                                         # macOS asks before a program may look at the Desktop
        readable = False
    except OSError:
        pass
    return {"name": shown.name or str(shown.drive), "standard": shown == LP._real(renders_root()), "there": shown.is_dir(), "readable": readable}


def overview(desk):
    from hypnomix.app import picker
    try:
        can = bool(picker.available())
    except Exception:                                               # no window system
        can = False
    return dict(desk.answer("GET", "api/owner/overview", {}, {}, phone=False)[1], folder=folder(desk), agent=agent(desk), canChoose=can)


def waiting(desk):
    """The versions an AI agent made that nobody decided about yet, the newest first: not approved, not said no to, not sent back."""
    songs = desk.answer("GET", "api/owner/overview", {}, {}, phone=False)[1]["songs"]
    sent = {(j["slug"], j["letter"], j["version"]) for j in desk.answer("GET", "api/owner/jobs", {}, {}, phone=False)[1]["jobs"]
            if j["kind"] == "fix" and j["status"] != "failed"}
    found = [{"slug": s["slug"], "letter": r["letter"], "version": v["version"], "song": s["title"], "remix": r["name"], "created": v["created"] or ""}
             for s in songs for r in s["remixes"] for v in r["versions"]
             if v["pending"] and not v.get("declined") and (s["slug"], r["letter"], v["version"]) not in sent]
    return {"waiting": sorted(found, key=lambda v: v["created"], reverse=True)}


# ---------------------------------------------------------------- the chat: which file a message is about
_HEARD = re.compile(r'^\[Listening: ("[^\n]*) at ((?:\d+:)?\d+:\d\d)(?:, rated [1-5] of 5)?\][ \t]*$', re.M)


def heard(text, songs=None):
    """The files a message's last line means ('[Listening: "Song", Take, v2 at 1:24]', as the page writes it), and the second:
    ([path, ...], 84.0). Two songs may have the same name: then it is every file that fits, three at most."""
    lines = _HEARD.findall(str(text or ""))
    if not lines:
        return [], 0.0
    if songs is None:
        songs = RD.Desk().library()
    said, clock = lines[-1]
    at = 0.0
    for part in clock.split(":"):
        at = at * 60 + int(part)

    def plain(name):
        return re.sub(r"[\[\]\n]", " ", name).strip()
    out = []
    for s in songs:
        for r in s["remixes"]:
            song, take = plain(s["title"]), plain(r["name"] or r["letter"])
            start = f'"{song}"' + (f", {take}" if take and take != song else "")
            out += [v["path"] for v in r["versions"] if v["path"] and said == f"{start}, v{v['version']}" and v["path"] not in out]
    return out[:3], at


# ---------------------------------------------------------------- the folder that is shown, and the agent's switch
def _asked_folder(body, prompt, start):
    """The folder the person named, or picked in a window; None when they closed it."""
    wanted = body.get("folder")
    if body.get("choose") is True:
        from hypnomix.app import picker
        try:
            wanted = picker.open_folder(prompt, start if start and os.path.isdir(start) else None)
        except picker.PickUnavailable:
            raise Refused(409, "HypnoMix cannot open a window to choose a folder here. Type the folder's path instead.") from None
        if not wanted:
            return None
    wanted = os.path.expanduser(wanted.strip().strip("\"'")) if isinstance(wanted, str) else ""
    if not os.path.isabs(wanted) or not os.path.isdir(wanted):
        raise Refused(400, "That folder is not there.")
    return Path(wanted).resolve()


def choose_folder(desk, body):
    if body.get("standard") is True:
        desk.show(None)
        return 200, overview(desk)
    wanted = _asked_folder(body, "Choose the folder your songs are in", str(desk.shown()))
    if wanted is None:
        return 200, dict(overview(desk), cancelled=True)
    if wanted == Path(wanted.anchor) or wanted == LP._real(Path.home()):
        raise Refused(400, "That is more than a music folder. Choose the folder your songs are in.")
    from hypnomix.workflow.library import renders_root
    desk.show(None if wanted == LP._real(renders_root()) else wanted)
    return 200, overview(desk)


def choose_agent(studio, body):
    """The desk's own switch, with the same checks as on the Studio Link page."""
    desk, on = studio.desk, body.get("on")
    if not isinstance(on, bool):
        raise Refused(400, "Say whether an AI agent may be started: true or false.")
    if body.get("choose") is True or body.get("folder"):
        wanted = _asked_folder(body, "Choose the project folder the agent works in", desk.switches()["folder"])
        if wanted is None:
            return 200, dict(agent(desk), cancelled=True)
        desk.set(folder=str(wanted))
    status, out = SL.handle_post(studio, "/api/studio-link/agent", {"on": on, "program": desk.switches()["program"]})
    if status != 200:
        raise Refused(status, out["error"][:1].upper() + out["error"][1:] + ".")
    return 200, agent(desk)


# ---------------------------------------------------------------- a song dropped on the page
def upload(h, desk, query):
    size = (h.headers.get("Content-Length") or "").strip()
    if h.headers.get("Transfer-Encoding") or not re.fullmatch(r"[0-9]{1,18}", size) or not int(size):
        size = 0
    try:
        changed = float(query.get("changed") or 0) / 1000
    except ValueError:
        changed = 0
    h._disarm()
    return 201, take_in(desk, query.get("name"), int(size), h.rfile.read, changed)


def add_copy(path, name):
    """A file the chat has a copy of becomes a song here -> what take_in says."""
    st = os.stat(path)
    with open(path, "rb") as f:
        return take_in(RD.Desk(), name, st.st_size, f.read, st.st_mtime)


def take_in(desk, name, size, read, changed=0):
    """Write one song file into the folder that is shown -> which version it became."""
    name = os.path.basename(str(name or "").replace("\\", "/"))
    stem, ending = os.path.splitext(name)
    stem = re.sub(r'[:*?"<>|\x00-\x1f]+', "_", stem).strip(" .").lstrip("._~$")[:120]
    if ending.lower() not in RD.SOUNDS or not stem:
        raise Refused(400, f"HypnoMix can play {', '.join(e[1:].upper() for e in RD.SOUNDS if e != '.aiff')} files here.")
    if not size:
        raise Refused(400, "That file is empty.")
    if size > MAX_UPLOAD:
        raise Refused(413, "That file is larger than 2 GB.")
    shown = desk.shown()
    if not shown.is_dir():
        if not folder(desk)["standard"]:
            raise Refused(409, "The folder that is shown here is not there now. Plug in its disk, or choose another folder.")
        shown.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(shown).free < size + SPARE:
        raise Refused(507, "There is not enough room on the disk for that file.")
    title = LP.split_name(stem)[0].strip(" .") or stem
    home = next(d for d in (shown / (title if n == 1 else f"{title} {n}") for n in range(1, 10 ** 6))
                if not (d / "remixes.json").exists() and (d.is_dir() or not d.exists()))    # a list of its own is not added to
    home.mkdir(exist_ok=True)
    part = home / f".{os.urandom(8).hex()}.part"
    try:
        with open(part, "xb") as f:
            left = size
            while left:
                block = read(min(left, 1 << 20))
                if not block:
                    raise Refused(400, "The file did not arrive whole. Drop it once more.")
                f.write(block)
                left -= len(block)
        kept = home / desk._take_name(home, stem, ending)
        AT.replace(part, kept)
    finally:
        AT.clear(part)
        try:
            home.rmdir()                                            # only when nothing is in it
        except OSError:
            pass
    before = time.time() - RD.SETTLED_SECONDS - 1                   # it is whole: no need to wait and see whether it still grows
    changed = changed if 0 < changed < before else before
    os.utime(kept, (changed, changed))
    for s in desk.library():
        for r in s["remixes"]:
            for v in r["versions"]:
                if v["path"] == kept.resolve():
                    return {"slug": s["slug"], "letter": r["letter"], "version": v["version"], "song": s["title"]}
    raise Refused(409, "The song is saved. It shows here once the order for this song is done.")


# ---------------------------------------------------------------- a WAV copy for browsers that cannot play the file
def playable(desk, sound):
    """The same sound as WAV: Chrome, Edge and Firefox play no AIFF, and no Apple Lossless in an M4A. The copy lives in
    HypnoMix's own folder."""
    if sound.kind == "audio/wav":
        return sound
    where = paths.private_dir(desk.home / "playable")
    name = _name_of(sound.path) + ".wav"
    with _COPYING:
        if not (where / name).is_file():
            old = sorted((p for p in where.iterdir() if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
            for p in old[KEPT_COPIES - 1:]:
                AT.clear(p)
            _copy_as_wav(sound.path, where / name)
        os.utime(where / name)
    return RD.Sound(where / name, "audio/wav")


def _name_of(path):
    """A name that changes when the file does."""
    st = path.stat()
    return hashlib.sha256(f"{path}|{st.st_size}|{st.st_mtime_ns}".encode("utf-8", "replace")).hexdigest()[:32]


def _copy_as_wav(path, to):
    import soundfile as sf
    part = to.with_name(f".{to.name}.part")
    try:
        with sf.SoundFile(str(path)) as src, \
                sf.SoundFile(str(part), "w", src.samplerate, src.channels, "PCM_16" if src.subtype == "PCM_16" else "PCM_24", format="WAV") as out:
            for block in src.blocks(1 << 16, dtype="float64"):
                out.write(block)
        AT.replace(part, to)
    except (RuntimeError, sf.LibsndfileError):
        if path.suffix.lower() != ".m4a":
            raise Refused(415, "That file cannot be read. It may be damaged.") from None
        _m4a_as_wav(path, to)
    finally:
        AT.clear(part)


def _m4a_as_wav(path, to):
    from hypnomix.core import audio_convert, tools
    with tempfile.TemporaryDirectory(prefix="hypnomix-m4a-", dir=str(to.parent)) as d:
        if audio_convert.find_ffmpeg():
            try:
                return AT.replace(audio_convert.transcode_to_wav(path, Path(d)), to)
            except RuntimeError:
                raise Refused(415, "That file cannot be read. It may be damaged.") from None
        if not os.path.exists(AFCONVERT):
            raise Refused(415, "This M4A file needs FFmpeg, and FFmpeg is not on this computer. Install it, or save the song as WAV or MP3.")
        made = Path(d) / "song.wav"
        done = subprocess.run([AFCONVERT, "-f", "WAVE", "-d", "LEI24", str(path), str(made)], capture_output=True, timeout=300,
                              stdin=subprocess.DEVNULL, **tools.no_window_kwargs())
        if done.returncode or not made.is_file():
            raise Refused(415, "That file cannot be read. It may be damaged.")
        AT.replace(made, to)


# ---------------------------------------------------------------- how loud a version is, so that versions can be heard equally loud
def loudness(desk, path):
    """Integrated loudness (LUFS) and the highest sample (dBFS) of a file, measured once. Nulls: silent, too short, too long or
    not readable; the page then says that this version is not matched."""
    name = _name_of(path)
    with _MEASURING:                                                # one at a time: a song is a few hundred MB while it is measured
        known = desk._load("loudness", {}).get(name)
        if not (isinstance(known, list) and len(known) == 2):
            known = _measure(desk, path)
            if known[0] is not None:                                # FFmpeg may be there next time
                with desk._lock():
                    kept = desk._load("loudness", {})
                    for old in list(kept)[:max(0, len(kept) - KEPT_LEVELS + 1)]:
                        del kept[old]
                    desk._save("loudness", dict(kept, **{name: known}))
    return {"lufs": known[0], "peak": known[1]}


def _measure(desk, path):
    import numpy as np
    import soundfile as sf
    from hypnomix.ears import measure
    try:
        try:
            sf.info(str(path))
        except (RuntimeError, sf.LibsndfileError):
            path = playable(desk, RD.Sound(path, "")).path           # an M4A
        about = sf.info(str(path))
        if about.duration > MAX_MEASURED or about.channels > 2:
            return [None, None]
        data, rate = sf.read(str(path), dtype="float32", always_2d=True)
        import pyloudnorm
        peak = measure._peak(data)
        lufs = measure._k_weighted_loudness(data, rate, pyloudnorm.Meter(rate), len(data) + 1, rate)[0] if peak > 0 and len(data) >= 0.4 * rate else None
    except (Refused, RuntimeError, ValueError, sf.LibsndfileError):
        return [None, None]
    if lufs is None or not np.isfinite(lufs):
        return [None, None]
    return [round(lufs, 2), round(20 * float(np.log10(peak)), 2)]
