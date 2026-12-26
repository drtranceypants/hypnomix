"""HypnoDAW's browser: what Sounds, Drums, Clips and Samples list, how an item is heard, and how it gets onto a track.

Three kinds of thing are listed, and nothing here downloads anything:

  built in     made by this file's own code when asked for (a few drum kits of synthesised hits, drum loops, bass /
               pad / pluck / keys loops, fills and risers). No recording is shipped, so there is no licence to carry,
               and a loop is rendered AT THE SESSION'S TEMPO, so it needs no stretching.
  folders      audio files in <HypnoMix home>/sounds/packs/<pack>/ (a starter pack, with its pack.json naming its
               licence and credit), in <HypnoMix home>/sounds/user/ (the person's own), and in the open session's folder.
  other apps   loops and samples other music programs keep on this computer (their own sample folders). Only looked at
               after the person says so (settings.json: "other_apps"), only listed and read, never copied or changed.

Also `plugins_on_disk()`: the names of the VST3 / Audio Unit / CLAP / LV2 bundles in the computer's plug-in folders
(names only: nothing is opened or run), so the page can say which are installed but not yet scanned by the engine.

Caps: a folder walk stops at MAX_FILES files and MAX_DEPTH levels and never follows a link; a preview reads at most
PREVIEW_S seconds and is turned down to PREVIEW_PEAK; a render is at most MAX_BARS bars and MAX_RENDER_S seconds.

The routes (POST, so the page's token is checked by the server): /api/daw/sounds/list, /preview, /place, /peaks, /settings.
"""
import gzip
import io
import struct
import itertools
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from hypnomix.core import netpath
from hypnomix.core.gz import CAP as _GZ_CAP, read_gz

PROJECT_GZ_CAP = _GZ_CAP           # a gzipped Live set may unpack to at most this (1 GB): project_tracks reads it capped
PROJECT_XML_CAP = 256 << 20        # a plain-XML .als or .ardour file bigger than this is not read at all

SR = 44100
PREVIEW_S = 8.0                # a preview is never longer
PREVIEW_PEAK = 0.5             # ... nor louder than this (-6 dBFS), whatever the file holds
PREVIEW_RATE_MAX = 48000
RENDER_PEAK = 0.5              # what is put on a track leaves headroom too
MAX_BARS = 16
MAX_RENDER_S = 90.0
BPM_MIN, BPM_MAX = 40.0, 240.0
MAX_FILES = 3000               # per folder
MAX_DEPTH = 6
MAX_SCAN = 20000               # entries looked at in one folder tree (a home folder, a whole drive): then it stops
META_MAX = 600                 # files per folder whose length and sample rate are read from their headers
MAX_FILE = 1 << 30             # a file larger than this is not listed
STRETCH_MAX_S = 120.0          # a loop longer than this is placed as it is
AUDIO = {".wav", ".wave", ".aif", ".aiff", ".aifc", ".flac", ".ogg", ".oga", ".mp3", ".caf", ".w64"}
CACHE_S = 30.0

DRUM_WORDS = re.compile(r"(?i)(?<![a-z])(drums?|kicks?|snares?|hi[- ]?hats?|hats?|claps?|toms?|cymbals?|crash(es)?|rides?|perc(ussion)?s?|"
                        r"rim(shot)?s?|shakers?|tamb(ourine)?s?|congas?|bongos?|cowbells?|808|909|break(beat)?s?|beats?|kits?)(?![a-z])")
LOOP_WORDS = re.compile(r"(?i)(?<![a-z])loops?(?![a-z])")
BPM_IN_NAME = re.compile(r"(?i)(?<!\d)(\d{2,3})[ _-]?bpm(?![a-z])|(?i:bpm)[ _-]?(\d{2,3})(?!\d)")


# ---------------------------------------------------------------- where things are (read now, so a test can move them)
def home():
    env = os.environ.get("HYPNOMIX_HOME")
    return (Path(env).expanduser() if env else Path("~/.hypnomix").expanduser()) / "sounds"


def included_dir():
    """The packs that come with the app (hypnomix/app/sounds/<pack>/: pack.json, NOTES.txt, MANIFEST.json)."""
    return Path(__file__).with_name("sounds")


def packs_dir():
    return home() / "packs"


def user_dir():
    return home() / "user"


def _settings_file():
    return home() / "settings.json"


def settings():
    try:
        d = json.loads(_settings_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_whole(path, data):
    """Put `data` (text or bytes) at `path` whole or not at all. The temporary file has its own name per call: two
    requests saving at once used to share one "<name>.tmp", so one of them failed or left a half-written file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data.encode("utf-8") if isinstance(data, str) else data)
        from hypnomix.core import atomic
        atomic.replace(tmp, path)                             # retries while Windows has the old file open
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return path


def set_setting(key, value):
    if key != "other_apps":
        raise ValueError("unknown setting")
    d = settings()
    d[key] = bool(value)
    _write_whole(_settings_file(), json.dumps(d))
    _WALKS.clear()
    return d


def other_app_folders():
    """The sample folders other music programs keep on this computer: [(key, label, folder)] for those that exist.
    HYPNOMIX_SOUNDS_OTHER (folders joined by the path separator) replaces the list (for a test, or an unusual setup)."""
    env = os.environ.get("HYPNOMIX_SOUNDS_OTHER")
    if env is not None:
        cands = [("Other folder %d" % (i + 1), Path(p).expanduser()) for i, p in enumerate(env.split(os.pathsep)) if p]
    else:
        h = Path.home()
        cands = []
        if sys.platform == "darwin":
            cands += [("System loops library", Path("/Library/Audio/Apple Loops")), ("Your loops library", h / "Library/Audio/Apple Loops")]
            try:
                for app in sorted(Path("/Applications").glob("Ableton Live*.app"))[:4]:
                    cands.append((app.stem + " · Core Library", app / "Contents/App-Resources/Core Library/Samples"))
            except OSError:
                pass
        cands += [("Ableton · User Library", h / "Music/Ableton/User Library/Samples"),
                  ("Ableton · Factory Packs", h / "Music/Ableton/Factory Packs"),
                  ("REAPER Media", h / "Documents/REAPER Media"),
                  ("LMMS samples", h / "Documents/lmms/samples"),
                  ("Hydrogen drum kits", h / (".hydrogen/data/drumkits" if sys.platform != "darwin"
                                               else "Library/Application Support/Hydrogen/data/drumkits"))]
    out = []
    for i, (label, p) in enumerate(cands):
        try:
            if p.is_dir():
                out.append(("ext%d" % i, label, p))
        except OSError:
            pass
    return out


def session_dir(session):
    """This Project: the open session's own audio folder (interchange/<name>/audiofiles when it is there, else the
    session folder), from what the engine was asked to open (a .ardour file or its folder). None without one."""
    if not session:
        return None
    p = Path(str(session)).expanduser()
    try:
        sdir = p.parent if p.suffix == ".ardour" or p.is_file() else p
        if not sdir.is_dir():
            return None
        cand = sdir / "interchange" / p.stem / "audiofiles"
        if cand.is_dir():
            return cand
        inter = sdir / "interchange"
        if inter.is_dir():
            for sub in sorted(inter.iterdir())[:64]:
                if (sub / "audiofiles").is_dir():
                    return sub / "audiofiles"
        return sdir
    except OSError:
        return None


def added_places():
    """The folders a person added to Places (the app's daw.json): [(key, name, folder, there)]."""
    from hypnomix.app import daw as DW
    out = []
    for p in DW.places_list():
        if re.fullmatch(r"[\w-]{1,40}", p["id"]):
            out.append(("place:" + p["id"], p["name"][:80], Path(p["path"]).expanduser(), bool(p["exists"])))
    return out


def external_project_audio_folders():
    """Audio folders of registered External DAW Projects: [(key, label, folder)]."""
    from hypnomix.app import daw as DW
    out = []
    for ep in DW.external_projects_list():
        epid = str(ep.get("id") or "")
        af_raw = str(ep.get("audio_folder") or "").strip()
        if not af_raw or not re.fullmatch(r"[\w-]{1,40}", epid):
            continue
        try:
            af = Path(af_raw).expanduser()
            if af.is_dir():
                daw_lbl = str(ep.get("daw") or "").strip()
                nm = str(ep.get("name") or af.name)[:60]
                label = f"{nm} ({daw_lbl})" if daw_lbl else nm
                out.append(("xprj:" + epid, label[:80], af))
        except OSError:
            continue
    return out


def roots(session=None):
    """{key: (label, folder)} of every folder files may be listed from and read in."""
    out = {"user": ("User Library", user_dir())}
    for prefix, folder in (("inc:", included_dir()), ("pack:", packs_dir())):     # packs that come with the app, then added ones
        try:
            for d in sorted(folder.iterdir())[:64]:
                if d.is_dir() and not d.is_symlink() and re.fullmatch(r"[\w .()-]{1,80}", d.name):
                    out[prefix + d.name] = (pack_info(d)["name"], d)
        except OSError:
            pass
    sd = session_dir(session)
    if sd:
        out["proj"] = ("This Project", sd)
    for key, name, folder, there in added_places():
        if there:
            out[key] = (name, folder)
    for key, label, af in external_project_audio_folders():
        out[key] = (label, af)
    if settings().get("other_apps"):
        for key, label, p in other_app_folders():
            out[key] = (label, p)
    return out


def pack_info(folder):
    """A pack's pack.json: its name, licence, credit line and where it came from (shown beside its sounds)."""
    info = {"name": folder.name, "licence": "", "credit": "", "url": ""}
    try:
        f = folder / "pack.json"
        if f.is_file() and f.stat().st_size <= 65536:
            d = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(d, dict):                           # a list or a bare string is not a pack description
                for k in info:
                    if isinstance(d.get(k), str):
                        info[k] = d[k][:300]
    except (OSError, ValueError, RecursionError):
        pass
    return info


# ---------------------------------------------------------------- folders: a capped walk
_WALKS = {}
WALKS_MAX = 64                 # folders whose file list is remembered at once


def walk(folder, fresh=False):
    """The audio files under a folder, as paths relative to it: at most MAX_FILES, MAX_DEPTH levels, no links, no
    hidden names. -> (list, cut) where cut says the cap was reached. Kept for CACHE_S seconds."""
    key = str(folder)
    hit = _WALKS.get(key)
    if hit and not fresh and time.time() - hit[0] < CACHE_S:
        return hit[1], hit[2]
    found, cut, seen = [], False, 0
    stack = [(folder, 0)]
    while stack and not cut:
        d, depth = stack.pop()
        try:
            with os.scandir(d) as scan:                       # never more of one folder than the cap leaves
                entries = sorted(itertools.islice(scan, MAX_SCAN - seen + 1), key=lambda e: e.name.lower())
        except OSError:
            continue
        subs = []
        seen += len(entries)
        if seen > MAX_SCAN:                                   # a huge tree: what was found so far, and it says so
            cut = True
            break
        for e in entries:
            if e.name.startswith("."):
                continue
            try:
                if e.is_symlink():
                    continue
                if e.is_dir(follow_symlinks=False):
                    if depth < MAX_DEPTH and e.name not in ("peaks", "analysis", "dead", "plugins", "midifiles", "Ableton Project Info", "Backup", "Session File Backups"):
                        subs.append((Path(e.path), depth + 1))
                elif os.path.splitext(e.name)[1].lower() in AUDIO and 0 < e.stat(follow_symlinks=False).st_size <= MAX_FILE:
                    if len(found) >= MAX_FILES:
                        cut = True
                        break
                    found.append(Path(e.path).relative_to(folder).as_posix())
            except OSError:
                continue
        stack.extend(reversed(subs))
    if len(_WALKS) >= WALKS_MAX and key not in _WALKS:        # every session opened adds a folder: drop the stale ones
        now = time.time()
        for k in [k for k, v in list(_WALKS.items()) if now - v[0] >= CACHE_S]:
            _WALKS.pop(k, None)
        if len(_WALKS) >= WALKS_MAX:
            _WALKS.clear()
    _WALKS[key] = (time.time(), found, cut)
    return found, cut


def file_bpm(name):
    m = BPM_IN_NAME.search(name)
    if not m:
        return None
    v = float(m.group(1) or m.group(2))
    return v if BPM_MIN <= v <= BPM_MAX else None


def classify(rel, loops_root=False):
    """Which browser category a file belongs in, from its path alone: drums / sounds (a loop that is not drums) /
    samples. A tempo in the name, or the word loop, makes it a loop."""
    stem = rel.rsplit(".", 1)[0]
    loop = loops_root or bool(file_bpm(stem) or LOOP_WORDS.search(stem))
    words = re.sub(r"[_/.-]+", " ", stem)
    # a pack may sort its files itself: a top folder named for the category wins
    top = rel.split("/", 1)[0].lower() if "/" in rel else ""
    if top in ("sounds", "drums", "clips", "samples"):
        return top, loop
    if DRUM_WORDS.search(words):
        return "drums", loop
    return ("sounds" if loop else "samples"), loop


def resolve(item_id, session=None):
    """A file item's id ("file:<root>:<relative path>") -> its path, only inside one of roots(). ValueError otherwise."""
    if not isinstance(item_id, str):                          # a number or an object from the page: not an id (was a 500)
        raise ValueError("unknown sound")
    m = re.fullmatch(r"file:([^|]{1,90})\|(.{1,1000})", item_id, re.S)
    if not m:
        raise ValueError("unknown sound")
    root = roots(session).get(m.group(1))
    if not root or "\x00" in m.group(2):
        raise ValueError("unknown sound")
    try:
        base = root[1].resolve()
        f = (base / m.group(2)).resolve()
        ok = base in f.parents and f.is_file() and f.suffix.lower() in AUDIO
    except (OSError, RuntimeError, ValueError):               # a link loop, a name too long for the disk
        ok = False
    if not ok:
        raise ValueError("that file is not there any more")
    return f


# ---------------------------------------------------------------- built in: the hits
def _t(seconds):
    return np.arange(int(seconds * SR)) / SR


def _noise(n, seed):
    return np.random.default_rng(seed).uniform(-1.0, 1.0, n)


def _filt(x, kind, hz):
    from scipy.signal import butter, sosfilt
    hz = np.clip(np.atleast_1d(hz), 20.0, SR * 0.45)
    return sosfilt(butter(2, hz if len(hz) > 1 else hz[0], btype=kind, fs=SR, output="sos"), x)


def _metal(n, seed):
    """A cymbal's body: six square waves at unrelated pitches plus noise, high-passed by the caller."""
    t = np.arange(n) / SR
    y = sum(np.sign(np.sin(2 * np.pi * f * t)) for f in (263.0, 400.0, 421.0, 474.0, 587.0, 845.0))
    return y / 6.0 * 0.6 + _noise(n, seed) * 0.6


KITS = {
    "clean": dict(name="Clean Kit", kick=(150, 48, 0.030, 0.28, 1.2), snare=(185, 0.14, 0.75), hat=7000, tone=None, drive=1.0),
    "punchy": dict(name="Punchy Kit", kick=(230, 55, 0.022, 0.20, 3.0), snare=(210, 0.17, 0.95), hat=8500, tone=None, drive=1.6),
    "dusty": dict(name="Dusty Kit", kick=(120, 44, 0.045, 0.36, 1.6), snare=(165, 0.20, 0.65), hat=5500, tone=5200, drive=2.2),
    "trance": dict(name="Trance Kit", kick=(260, 52, 0.018, 0.22, 2.0), snare=(225, 0.13, 0.90), hat=9500, tone=None, drive=1.35),
    "house": dict(name="House Kit", kick=(190, 50, 0.026, 0.26, 1.5), snare=(195, 0.15, 0.80), hat=8200, tone=None, drive=1.2),
    "trap": dict(name="Trap Kit", kick=(145, 38, 0.032, 0.52, 2.4), snare=(245, 0.12, 0.95), hat=10200, tone=None, drive=1.5),
    "dnb": dict(name="DnB Kit", kick=(250, 62, 0.016, 0.15, 2.6), snare=(235, 0.11, 1.00), hat=9200, tone=None, drive=1.8),
    "lofi": dict(name="Lo-Fi Kit", kick=(115, 45, 0.048, 0.34, 1.8), snare=(155, 0.19, 0.55), hat=4600, tone=4200, drive=2.4),
    "techno": dict(name="Techno Kit", kick=(240, 46, 0.025, 0.30, 3.4), snare=(200, 0.14, 0.85), hat=9000, tone=None, drive=2.3),
    "electro": dict(name="Electro Kit", kick=(210, 48, 0.024, 0.24, 2.1), snare=(220, 0.16, 0.88), hat=8800, tone=None, drive=1.7),
    "halftime": dict(name="Half-Time Kit", kick=(145, 42, 0.032, 0.14, 1.4), snare=(190, 0.14, 0.85), hat=7600, tone=None, drive=1.25,
                     tail=0.55),
    "dub": dict(name="Dub Kit", kick=(130, 40, 0.040, 0.42, 1.5), snare=(172, 0.22, 0.70), hat=6000, tone=5800, drive=1.4),
}
VOICES = [("kick", "Kick"), ("snare", "Snare"), ("clap", "Clap"), ("hat", "Hat closed"), ("ohat", "Hat open"),
          ("rim", "Rim"), ("toml", "Tom low"), ("tomh", "Tom high"), ("shaker", "Shaker"), ("crash", "Crash")]
PAN = {"hat": 0.25, "ohat": 0.25, "shaker": -0.35, "toml": -0.3, "tomh": 0.3, "rim": -0.15, "crash": 0.2, "clap": 0.1}
LEVEL = {"kick": 1.0, "snare": 0.8, "clap": 0.7, "hat": 0.38, "ohat": 0.36, "rim": 0.5, "toml": 0.75, "tomh": 0.7,
         "shaker": 0.3, "crash": 0.45}
_HITS = {}


def hit(kit, voice):
    """One drum hit of a kit, mono float (made once, then kept)."""
    if (kit, voice) in _HITS:
        return _HITS[(kit, voice)]
    k = KITS[kit]
    seed = sum(map(ord, kit + voice))
    if voice == "kick":
        f0, f1, sweep, decay, drive = k["kick"]
        t = _t(decay * 3.2)
        f = f1 + (f0 - f1) * np.exp(-t / sweep)
        y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / decay)
        y += _noise(len(t), seed) * np.exp(-t / 0.002) * 0.25
        y = np.tanh(y * drive) / np.tanh(drive)
    elif voice == "snare":
        f, decay, nz = k["snare"]
        t = _t(decay * 4)
        body = (np.sin(2 * np.pi * f * t) + 0.5 * np.sin(2 * np.pi * f * 1.78 * t)) * np.exp(-t / (decay * 0.45))
        y = body * 0.6 + _filt(_noise(len(t), seed), "highpass", 1400) * np.exp(-t / decay) * nz
        if k.get("tail"):                                      # a plate behind the snare
            y += _filt(_noise(len(t), seed + 1), "bandpass", (600, 4200)) * np.exp(-t / 0.16) * (1 - np.exp(-t / 0.015)) * k["tail"]
    elif voice == "clap":
        t = _t(0.42)
        n = _filt(_noise(len(t), seed), "bandpass", (900, 3400))
        env = sum((t >= d) * np.exp(-np.maximum(t - d, 0) / 0.006) for d in (0.0, 0.011, 0.022)) * 0.6
        y = n * (env + (t >= 0.03) * np.exp(-np.maximum(t - 0.03, 0) / 0.09)) * 1.6
    elif voice in ("hat", "ohat", "crash"):
        decay = {"hat": 0.035, "ohat": 0.22, "crash": 0.9}[voice]
        t = _t(decay * 5)
        y = _filt(_metal(len(t), seed), "highpass", k["hat"] * (0.6 if voice == "crash" else 1.0)) * np.exp(-t / decay)
    elif voice in ("toml", "tomh"):
        f0, f1 = (165, 105) if voice == "toml" else (250, 170)
        t = _t(0.7)
        f = f1 + (f0 - f1) * np.exp(-t / 0.06)
        y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.2) + _noise(len(t), seed) * np.exp(-t / 0.004) * 0.2
    elif voice == "rim":
        t = _t(0.12)
        y = (np.sin(2 * np.pi * 1720 * t) * 0.6 + np.sin(2 * np.pi * 480 * t) * 0.5) * np.exp(-t / 0.012)
        y += _filt(_noise(len(t), seed), "highpass", 2500) * np.exp(-t / 0.004) * 0.5
    elif voice == "shaker":
        t = _t(0.16)
        y = _filt(_noise(len(t), seed), "bandpass", (4500, 9500)) * np.minimum(t / 0.012, 1.0) * np.exp(-t / 0.035) * 1.8
    else:
        raise ValueError("unknown sound")
    if k["tone"]:
        y = _filt(y, "lowpass", k["tone"])
    if k["drive"] > 1.0 and voice != "kick":
        y = np.tanh(y * k["drive"]) / np.tanh(k["drive"])
    y = y / (np.max(np.abs(y)) or 1.0)
    att = min(len(y) // 4, max(2, int(0.0005 * SR)))
    y[:att] *= np.linspace(0.0, 1.0, att)
    fade = min(len(y), int(0.01 * SR))
    y[-fade:] *= np.linspace(1.0, 0.0, fade)
    _HITS[(kit, voice)] = y.astype(np.float32)
    return _HITS[(kit, voice)]


# ---------------------------------------------------------------- built in: drum patterns
# a row per voice, one character per step: X accent, x hit, o ghost, - rest. 16 steps a bar (12 for a shuffle);
# a row twice as long is a two-bar pattern. swing delays every second step by that share of a step.
PATTERNS = {
    "four": ("Four on the floor", 16, 0.0, {"kick": "X---X---X---X---", "clap": "----X-------X---", "hat": "--x---x---x---x-",
                                             "shaker": "o-o-o-o-o-o-o-o-"}),
    "backbeat": ("Backbeat", 16, 0.0, {"kick": "X-------X-x-----", "snare": "----X-------X---", "hat": "x-x-x-x-x-x-x-x-"}),
    "halftime": ("Half-time", 16, 0.0, {"kick": "X---------x-----", "snare": "--------X-------", "hat": "x-x-x-x-x-x-x-xo",
                                        "rim": "------o---------"}),
    "break": ("Breakbeat", 16, 0.0, {"kick": "X-----x---x-----X--x------x-----", "snare": "----X--o-o--X-------X--o-o--X--o",
                                     "hat": "x-x-x-x-x-x-x-x-x-x-x-x-x-x-x-x-", "ohat": "------------------------------x-"}),
    "boombap": ("Boom bap", 16, 0.28, {"kick": "X------x--x-----", "snare": "----X-------X---", "hat": "x-x-x-x-x-x-x-x-",
                                       "ohat": "--------------o-"}),
    "shuffle": ("Shuffle", 12, 0.0, {"kick": "X-----X-----", "snare": "---X-----X--", "hat": "x-ox-ox-ox-o"}),
    "twostep": ("Two-step", 16, 0.12, {"kick": "X---------x-----", "snare": "----X-------X---", "hat": "x-xxx-xxx-xxx-xo",
                                       "shaker": "--o---o---o---o-"}),
    "rolls": ("Slow with hat rolls", 16, 0.0, {"kick": "X------x--X-----", "clap": "--------X-------", "hat": "x-x-x-xxx-x-xxxx"}),
    "perc": ("Shaker and rim", 16, 0.0, {"shaker": "x-oxx-oxx-oxx-ox", "rim": "--x--x----x--x--"}),
    "trance_drive": ("Trance drive", 16, 0.0, {"kick": "X---X---X---X---", "clap": "----X-------X---",
                                               "ohat": "--X---X---X---X-", "hat": "oxoxoxoxoxoxoxox"}),
    "dnb_roller": ("DnB roller", 16, 0.0, {"kick": "X---------x-----X---------x---o-",
                                           "snare": "----X--o-o--X--o----X--o-o--X---",
                                           "hat": "x-x-x-x-x-x-x-x-x-x-x-x-x-x-x-x-",
                                           "ohat": "--------------x---------------x-"}),
    "trap_triplet": ("Trap triplet", 16, 0.0, {"kick": "X--x------x---o-", "clap": "--------X-------",
                                               "snare": "--------x-----o-", "hat": "x-x-xxx-x-x-xxxx",
                                               "rim": "----o-------o---"}),
    "house_shuffle": ("House shuffle", 16, 0.16, {"kick": "X---X---X---X---", "clap": "----X-------X---",
                                                  "ohat": "--x---x---x---x-", "shaker": "x-oxx-oxx-oxx-ox",
                                                  "rim": "------o-------o-"}),
    "techno_rumble": ("Techno rumble", 16, 0.0, {"kick": "X---X---X---X---", "toml": "-oo--oo--oo--oo-",
                                                 "ohat": "--X---X---X---X-", "hat": "x-x-x-x-x-x-x-x-",
                                                 "rim": "----o------o----"}),
    "afrobeat": ("Afrobeat", 16, 0.08, {"kick": "X-----x---x-----", "rim": "---x--x---x--x--",
                                        "shaker": "x-oxx-oxx-oxx-ox", "toml": "----------o---x-",
                                        "tomh": "------o-----x---"}),
    "reggaeton": ("Dembow bounce", 16, 0.0, {"kick": "X---X---X---X---", "snare": "---X--x----X--x-",
                                             "hat": "x-x-x-x-x-x-x-x-"}),
    "garage_skip": ("UK garage skip", 16, 0.24, {"kick": "X---------x---o-", "snare": "----X-------X---",
                                                 "hat": "x-ox-xoxx-ox-xox", "rim": "--o----o--o-----"}),
    "jungle_chop": ("Jungle chop", 16, 0.0, {"kick": "X-x-------x-----X-----x---x-----",
                                             "snare": "----X--o-o--X--o----X--o-o-xX-xo",
                                             "hat": "x-x-x-x-x-x-x-x-x-x-x-x-x-x-x-x-",
                                             "crash": "X-------------------------------"}),
    "electro_funk": ("Electro funk", 16, 0.0, {"kick": "X-----x---x--o--", "snare": "----X-------X---",
                                               "clap": "----x-------x---", "hat": "x-x-x-x-x-x-x-xo",
                                               "tomh": "------------o-x-"}),
}
FILL = ("Drum fill", 16, 0.0, {"snare": "x-x-xx-xo-------", "tomh": "--------x-xx----", "toml": "------------x-xx", "kick": "X-------X---X---"})
VEL = {"X": 1.0, "x": 0.78, "o": 0.42}


def _check_tempo(bpm):
    try:
        bpm = float(bpm)
    except (TypeError, ValueError):
        raise ValueError("the tempo must be a number")
    if not (BPM_MIN <= bpm <= BPM_MAX):                # also refuses NaN
        raise ValueError("the tempo must be between %d and %d" % (BPM_MIN, BPM_MAX))
    return bpm


def _bars(bars, bpm, default):
    try:
        bars = int(bars) if bars is not None else default
    except (TypeError, ValueError, OverflowError):            # OverflowError: Infinity from the page
        raise ValueError("bars must be a whole number") from None
    if not (1 <= bars <= MAX_BARS):
        raise ValueError("bars must be between 1 and %d" % MAX_BARS)
    while bars > 1 and bars * 4 * 60.0 / bpm > MAX_RENDER_S:
        bars //= 2
    return bars


def _mix(n):
    return np.zeros((n, 2), dtype=np.float64)


def _add(buf, y, at, gain=1.0, pan=0.0, wrap=True):
    """Add a mono sound at a sample offset; what runs past the end comes back in at the start (a loop that joins)."""
    n = len(buf)
    at = int(round(at)) % n if wrap else int(round(at))
    y = y[: n * 2]
    gl, gr = gain * min(1.0, 1.0 - pan), gain * min(1.0, 1.0 + pan)
    first = min(len(y), n - at)
    if first > 0:
        buf[at:at + first, 0] += y[:first] * gl
        buf[at:at + first, 1] += y[:first] * gr
    if wrap and len(y) > first > 0:
        rest = y[first:first + n]
        buf[:len(rest), 0] += rest * gl
        buf[:len(rest), 1] += rest * gr


def _finish(buf, peak=RENDER_PEAK, edge_fade=False, loop_wrap_ms=0.0):
    buf = np.tanh(buf * 0.9) / 0.9
    if loop_wrap_ms > 0.0 and len(buf) >= 16:
        # Periodic loop seam cosine taper so wrapped tails join smoothly across loop repeat boundaries
        fo = min(len(buf) // 8, max(2, int(round(loop_wrap_ms * 0.001 * SR))))
        fi = min(len(buf) // 8, max(2, int(round(min(loop_wrap_ms, 2.0) * 0.001 * SR))))
        buf[:fi] *= (0.5 - 0.5 * np.cos(np.pi * np.linspace(0.0, 1.0, fi)))[:, None]
        buf[-fo:] *= (0.5 + 0.5 * np.cos(np.pi * np.linspace(0.0, 1.0, fo)))[:, None]
    if edge_fade and len(buf) >= 2:
        fi = min(len(buf) // 4, max(2, int(0.002 * SR)))
        fo = min(len(buf) // 4, max(2, int(0.010 * SR)))
        if float(np.max(np.abs(buf[0]))) > 0.001:
            buf[:fi] *= np.linspace(0.0, 1.0, fi)[:, None]
        buf[-fo:] *= np.linspace(1.0, 0.0, fo)[:, None]
    top = float(np.max(np.abs(buf))) if buf.size else 0.0
    return (buf * (peak / top) if top > 0 else buf).astype(np.float32)


def drum_loop(kit, pattern, bpm, bars=None, wrap=True):
    name, steps, swing, rows = FILL if pattern == "fill" else PATTERNS[pattern]
    own = max(len(r) for r in rows.values()) // steps
    bars = _bars(bars, bpm, max(2, own) if pattern != "fill" else 1)
    step = 60.0 / bpm * 4.0 / steps * SR
    buf = _mix(int(round(bars * steps * step)))
    for voice, row in rows.items():
        y = hit(kit, voice)
        for i in range(bars * steps):
            c = row[i % len(row)]
            if c in VEL:
                at = (i + (swing if i % 2 else 0.0)) * step
                _add(buf, y, at, VEL[c] * LEVEL[voice], PAN.get(voice, 0.0), wrap)
    return _finish(buf, loop_wrap_ms=4.0 if wrap else 0.0)


# ---------------------------------------------------------------- built in: notes
def _hz(midi):
    return 440.0 * 2.0 ** ((midi - 69) / 12.0)


def _note(voice, midi, seconds):
    """One note of a built-in instrument, stereo float. Additive (a few sine partials), so nothing aliases."""
    f = _hz(midi)
    rel = {"sub": 0.06, "bass": 0.08, "pad": 0.5, "pluck": 0.25, "keys": 0.5,
           "reese": 0.14, "acid": 0.06, "organ": 0.12, "strings": 0.45, "bell": 0.55, "lead": 0.18}[voice]
    t = _t(seconds + rel)
    n = len(t)

    def partials(freq, count, weight):
        y = np.zeros(n)
        for h in range(1, count + 1):
            if freq * h > SR * 0.42:
                break
            y += weight(h) * np.sin(2 * np.pi * freq * h * t)
        return y

    if voice == "sub":
        l = r = np.sin(2 * np.pi * f * t) + 0.18 * np.sin(4 * np.pi * f * t)
        att = 0.006
    elif voice == "bass":
        l = r = partials(f, 14, lambda h: np.exp(-t * (1.5 + h * 1.6)) / h + (0.5 if h == 1 else 0.0))
        att = 0.004
    elif voice == "reese":
        w = lambda h: (1.0 / (h ** 1.15)) * (0.7 + 0.3 * np.exp(-t * (0.8 + h * 0.4)))
        l = partials(f * 0.992, 10, w) + partials(f * 1.007, 10, w)
        r = partials(f * 1.008, 10, w) + partials(f * 0.993, 10, w)
        att = 0.012
    elif voice == "acid":
        l = r = partials(f, 18, lambda h: np.exp(-t * (3.5 + h * 1.9)) / (h ** 0.85) + (0.45 if h == 1 else 0.0))
        att = 0.002
    elif voice == "pad":
        w = lambda h: 1.0 / h ** 1.6
        l = partials(f * 0.996, 9, w) + partials(f * 1.003, 9, w)
        r = partials(f * 1.004, 9, w) + partials(f * 0.997, 9, w)
        att = min(0.35, seconds * 0.4)
    elif voice == "strings":
        w = lambda h: (1.0 / (h ** 1.25)) * (1.0 if h % 2 else 0.75)
        l = partials(f * 0.995, 11, w) + partials(f * 1.004, 11, w)
        r = partials(f * 1.005, 11, w) + partials(f * 0.996, 11, w)
        att = min(0.40, seconds * 0.45)
    elif voice == "organ":
        bars = {1: 1.0, 2: 0.75, 3: 0.5, 4: 0.35, 6: 0.2, 8: 0.12}
        base = partials(f, 8, lambda h: bars.get(h, 0.0))
        l = base * (0.88 + 0.12 * np.sin(2 * np.pi * 5.2 * t))
        r = base * (0.88 - 0.12 * np.sin(2 * np.pi * 5.2 * t))
        att = 0.005
    elif voice == "bell":
        l = (np.sin(2 * np.pi * f * t) + 0.5 * np.sin(2 * np.pi * f * 2.756 * t) * np.exp(-t * 3.2)
             + 0.25 * np.sin(2 * np.pi * f * 5.404 * t) * np.exp(-t * 6.0)) * np.exp(-t * 2.1)
        r = (np.sin(2 * np.pi * f * 1.002 * t) + 0.5 * np.sin(2 * np.pi * f * 2.762 * t) * np.exp(-t * 3.2)
             + 0.25 * np.sin(2 * np.pi * f * 5.398 * t) * np.exp(-t * 6.0)) * np.exp(-t * 2.1)
        att = 0.002
    elif voice == "lead":
        w = lambda h: 1.0 / (h ** 1.05)
        l = partials(f * 0.994, 12, w) + partials(f * 1.005, 12, w)
        r = partials(f * 1.006, 12, w) + partials(f * 0.995, 12, w)
        att = 0.006
    elif voice == "pluck":
        l = r = partials(f, 16, lambda h: np.exp(-t * (2.5 + h * 2.2)) / h)
        att = 0.002
    else:                                                   # keys: a soft electric-piano shape
        l = r = partials(f, 5, lambda h: (1.0, 0.35, 0.12, 0.3 * np.exp(-t * 18), 0.05)[h - 1]) * np.exp(-t * 1.6)
        att = 0.004
    env = np.minimum(t / att, 1.0) * np.where(t < seconds, 1.0, np.exp(-(t - seconds) / (rel / 4)))
    tail = min(n // 4, max(2, int(0.004 * SR)))
    env[-tail:] *= np.linspace(1.0, 0.0, tail)
    return np.stack([l * env, r * env], axis=1)


# chords of one four-bar round in A minor: A minor, F, C, G
CHORDS = [(57, 60, 64), (53, 57, 60), (60, 64, 67), (55, 59, 62)]
ROOTS = [33, 29, 36, 31]


def _pad():
    return [(b * 16, 16, n, 0.5) for b, ch in enumerate(CHORDS) for n in ch]


def _stabs():
    return [(b * 16 + s, 2, n, 0.6) for b, ch in enumerate(CHORDS) for s in (0, 6, 12) for n in ch]


def _arp():
    out = []
    for b, ch in enumerate(CHORDS):
        seq = [ch[0], ch[1], ch[2], ch[1] + 12, ch[2], ch[1], ch[0] + 12, ch[1]]
        out += [(b * 16 + i * 2, 2, n + 12, 0.7 if i % 4 == 0 else 0.5) for i, n in enumerate(seq)]
    return out


def _bass_roots():
    return [(b * 16 + i * 2, 2, r + 12, 0.9 if i % 4 == 0 else 0.6) for b, r in enumerate(ROOTS) for i in range(8)]


def _bass_bounce():
    return [(b * 16 + s, d, r + 12 + o, 0.85) for b, r in enumerate(ROOTS)
            for s, d, o in ((0, 3, 0), (3, 1, 12), (6, 2, 0), (8, 3, 0), (11, 1, 12), (14, 2, 7))]


def _sub():
    return [(b * 16, 15, r + 12, 0.9) for b, r in enumerate(ROOTS)]


def _trance_arp():
    out = []
    for b, ch in enumerate(CHORDS):
        seq = [ch[0], ch[2], ch[1], ch[2], ch[0] + 12, ch[2], ch[1], ch[2],
               ch[0], ch[1], ch[2], ch[0] + 12, ch[1] + 12, ch[2], ch[1], ch[0]]
        out += [(b * 16 + i, 1, n + 12, 0.8 if i % 4 == 0 else 0.55) for i, n in enumerate(seq)]
    return out


def _reese_bass():
    return [(b * 16, 16, r + 12, 0.85) for b, r in enumerate(ROOTS)]


def _acid_line():
    pat = [(0, 2, 45, 0.9), (2, 1, 45, 0.65), (3, 1, 57, 0.85), (5, 1, 48, 0.7), (6, 2, 45, 0.85),
           (8, 2, 45, 0.9), (10, 1, 52, 0.75), (11, 1, 55, 0.85), (13, 1, 48, 0.7), (14, 2, 43, 0.85),
           (16, 2, 45, 0.9), (18, 1, 57, 0.8), (20, 2, 52, 0.8), (22, 2, 48, 0.75),
           (24, 2, 43, 0.9), (26, 1, 55, 0.8), (28, 2, 48, 0.85), (30, 2, 47, 0.8)]
    return pat


def _lofi_chords():
    sevenths = [(57, 60, 64, 67), (53, 57, 60, 64), (60, 64, 67, 71), (55, 59, 62, 64)]
    return [(b * 16 + s, 7, n, 0.55 if s == 0 else 0.42) for b, ch in enumerate(sevenths) for s in (0, 8) for n in ch]


def _house_organ():
    hits = [(0, 2), (3, 2), (6, 2), (10, 2), (14, 2), (16, 2), (19, 2), (22, 2), (26, 2), (30, 2)]
    out = []
    for s, d in hits:
        ch = CHORDS[0] if s < 16 else CHORDS[1]
        out += [(s, d, n, 0.6) for n in ch]
    return out


def _ambient_drone():
    fifths = [(45, 52, 57, 64), (41, 48, 53, 60), (48, 55, 60, 67), (43, 50, 55, 62)]
    return [(b * 16, 16, n, 0.45) for b, ch in enumerate(fifths) for n in ch]


def _strings_swell():
    return [(b * 16, 16, n + 12, 0.48) for b, ch in enumerate(CHORDS) for n in ch]


def _bell_melody():
    motif = [(0, 4, 69), (4, 2, 72), (6, 4, 76), (12, 4, 74),
             (16, 4, 69), (20, 2, 72), (22, 4, 77), (28, 4, 76),
             (32, 4, 72), (36, 2, 76), (38, 4, 79), (44, 4, 76),
             (48, 4, 74), (52, 2, 71), (54, 6, 67), (60, 4, 71)]
    return [(at, d, m, 0.7) for at, d, m in motif]


def _lead_anthem():
    hook = [(0, 3, 69), (3, 3, 72), (6, 2, 74), (8, 4, 76), (12, 4, 72),
            (16, 3, 69), (19, 3, 72), (22, 2, 76), (24, 6, 77), (30, 2, 76),
            (32, 3, 72), (35, 3, 76), (38, 2, 79), (40, 4, 81), (44, 4, 79),
            (48, 3, 74), (51, 3, 76), (54, 4, 74), (58, 6, 71)]
    return [(at, d, m, 0.65) for at, d, m in hook]


def _sub_pulse():
    return [(b * 16 + s, 2, ROOTS[b % 2] + 12, 0.9 if s % 4 == 2 else 0.72)
            for b in range(2) for s in (2, 6, 10, 14)]


SYNTHS = {     # id: (name, voice, bars, notes())  ·  a note: (step of 16 a bar, length in steps, MIDI note, level)
    "pad-chords": ("Pad · four chords", "pad", 4, _pad),
    "keys-stabs": ("Keys · chord stabs", "keys", 4, _stabs),
    "pluck-arp": ("Pluck · arpeggio", "pluck", 4, _arp),
    "bass-roots": ("Bass · steady eighths", "bass", 4, _bass_roots),
    "bass-bounce": ("Bass · octave bounce", "bass", 4, _bass_bounce),
    "sub-long": ("Sub · long notes", "sub", 4, _sub),
    "trance-arp": ("Trance · rolling arp", "pluck", 4, _trance_arp),
    "reese-bass": ("Reese · dark glide", "reese", 4, _reese_bass),
    "acid-303": ("Acid · resonant line", "acid", 2, _acid_line),
    "lofi-chords": ("Lo-Fi · warm seventh chords", "keys", 4, _lofi_chords),
    "house-organ": ("House · organ stab", "organ", 2, _house_organ),
    "ambient-drone": ("Ambient · fifths drone", "pad", 4, _ambient_drone),
    "strings-swell": ("Strings · slow ensemble", "strings", 4, _strings_swell),
    "bell-melody": ("Bell · crystalline motif", "bell", 4, _bell_melody),
    "lead-anthem": ("Lead · euphoric hook", "lead", 4, _lead_anthem),
    "sub-pulse": ("Sub · pulsing eighths", "sub", 2, _sub_pulse),
}


def synth_loop(which, bpm, bars=None):
    name, voice, own, notes = SYNTHS[which]
    bars = _bars(bars, bpm, own)
    step = 60.0 / bpm / 4.0 * SR
    buf = _mix(int(round(bars * 16 * step)))
    for rep in range(-(-bars // own)):
        for at, length, midi, level in notes():
            pos = rep * own * 16 + at
            if pos >= bars * 16:
                continue
            y = _note(voice, midi, length * step / SR)
            n = len(buf)
            a = int(round(pos * step))
            for ch in (0, 1):                                 # a tail past the end comes back in at the start
                seg = y[:, ch] * level
                first = min(len(seg), n - a)
                buf[a:a + first, ch] += seg[:first]
                rest = seg[first:first + n]
                buf[:len(rest), ch] += rest
    return _finish(buf, loop_wrap_ms=4.0)


# ---------------------------------------------------------------- built in: fills and transitions
def _sweep(seconds, up, seed=7):
    t = _t(seconds)
    n = len(t)
    x = _noise(n, seed)
    out = np.zeros(n)
    edges = np.linspace(0, n, 25).astype(int)                 # the filter moves in 24 steps, cross-faded
    for i in range(24):
        pos = (i + 0.5) / 24
        pos = pos if up else 1.0 - pos
        fc = 250.0 * (9000.0 / 250.0) ** pos
        a, b = max(0, edges[i] - 256), min(n, edges[i + 1] + 256)
        seg = _filt(x[a:b], "bandpass", (fc * 0.7, fc * 1.4))
        win = np.ones(b - a)
        k = min(256, (b - a) // 2)
        win[:k] *= np.linspace(0, 1, k)
        win[-k:] *= np.linspace(1, 0, k)
        out[a:b] += seg * win
    ramp = (t / seconds) ** 2 if up else (1.0 - t / seconds) ** 2
    return out * ramp


def clip(which, bpm, kit="clean"):
    bar = 4 * 60.0 / bpm
    if which == "fill":
        return _finish(drum_loop(kit, "fill", bpm, 1, wrap=False).astype(np.float64), edge_fade=True)
    if which == "roll":
        buf = _mix(int(bar * SR))
        y = hit(kit, "snare")
        for i in range(24):                                   # eighths, then sixteenths, then thirty-seconds, growing
            pos = (i / 8.0 if i < 4 else 0.5 + (i - 4) / 16.0 if i < 8 else 0.75 + (i - 8) / 64.0) if i < 24 else 1
            _add(buf, y, pos * bar * SR, 0.35 + 0.65 * i / 23.0, 0.0, wrap=False)
        return _finish(buf, edge_fade=True)
    if which in ("riser", "downlifter"):
        y = _sweep(min(2 * bar, MAX_RENDER_S), which == "riser")
        return _finish(np.stack([y, np.roll(y, 37)], axis=1), edge_fade=True)
    if which == "reverse":
        y = hit(kit, "crash")[::-1]
        n = int(bar * SR)
        y = np.concatenate([np.zeros(max(0, n - len(y))), y[-n:]]) * np.linspace(0.2, 1.0, max(n, len(y[-n:])))[:max(n, 1)]
        return _finish(np.stack([y, y], axis=1), edge_fade=True)
    if which == "impact":
        t = _t(min(bar, 4.0))
        f = 38 + 60 * np.exp(-t / 0.05)
        y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.5) + _filt(_noise(len(t), 3), "lowpass", 3500) * np.exp(-t / 0.25) * 0.5
        y[-256:] *= np.linspace(1, 0, 256)
        return _finish(np.stack([y, y], axis=1), edge_fade=True)
    if which == "tomfill":
        buf = _mix(int(bar * SR))
        seq = [(0, "snare", 0.75), (2, "snare", 0.8), (4, "tomh", 0.85), (6, "tomh", 0.9),
               (8, "tomh", 0.85), (10, "toml", 0.9), (12, "toml", 0.95), (14, "toml", 1.0)]
        for s, v, g in seq:
            _add(buf, hit(kit, v), s / 16.0 * bar * SR, g * LEVEL[v], PAN.get(v, 0.0), wrap=False)
        return _finish(buf, edge_fade=True)
    if which == "subdrop":
        t = _t(min(2 * bar, 4.5))
        f = 28.0 + 78.0 * np.exp(-t / 0.35)
        y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 1.1)
        y[-512:] *= np.linspace(1, 0, 512)
        return _finish(np.stack([y, y], axis=1), edge_fade=True)
    if which == "noise_sweep":
        y = _sweep(min(4 * bar, MAX_RENDER_S), True, seed=19)
        return _finish(np.stack([y, np.roll(y, 53)], axis=1), edge_fade=True)
    if which == "tapestop":
        dur = min(bar, 3.0)
        t = _t(dur)
        rate = np.maximum(0.05, 1.0 - (t / dur) ** 1.6)
        phase = np.cumsum(rate) / SR
        y = sum(np.sin(2 * np.pi * _hz(m) * phase) for m in (57, 60, 64, 69)) * 0.25
        y *= np.where(t < dur * 0.88, 1.0, np.maximum(0.0, 1.0 - (t - dur * 0.88) / (dur * 0.12)))
        return _finish(np.stack([y, np.roll(y, 17)], axis=1), edge_fade=True)
    if which == "uplifter":
        dur = min(2 * bar, MAX_RENDER_S)
        t = _t(dur)
        f = 180.0 * (1200.0 / 180.0) ** (t / dur)
        ph = 2 * np.pi * np.cumsum(f) / SR
        y = (np.sin(ph) + 0.45 * np.sin(ph * 1.5) + 0.25 * np.sin(ph * 2.0)) * ((t / dur) ** 1.5)
        y[-256:] *= np.linspace(1, 0, 256)
        return _finish(np.stack([y, np.roll(y, 29)], axis=1), edge_fade=True)
    if which == "stophit":
        buf = _mix(int(min(bar, 2.5) * SR))
        _add(buf, hit(kit, "kick"), 0, 1.0, 0.0, wrap=False)
        _add(buf, hit(kit, "crash"), 0, 0.75, 0.2, wrap=False)
        _add(buf, hit(kit, "snare"), 0, 0.65, -0.1, wrap=False)
        return _finish(buf, edge_fade=True)
    raise ValueError("unknown sound")


CLIPS = [("fill", "Drum fill · 1 bar"), ("roll", "Snare roll · 1 bar"), ("riser", "Riser · 2 bars"),
         ("downlifter", "Downlifter · 2 bars"), ("reverse", "Reverse cymbal · 1 bar"), ("impact", "Impact"),
         ("tomfill", "Tom cascade · 1 bar"), ("subdrop", "Sub drop · 2 bars"),
         ("noise_sweep", "White noise sweep · 4 bars"), ("tapestop", "Tape stop · 1 bar"),
         ("uplifter", "Pitch uplifter · 2 bars"), ("stophit", "Stop-time hit")]
ONESHOT_CLIPS = {"impact", "subdrop", "stophit"}


def kit_demo(kit):
    """What a click on a kit plays: its hits one after another."""
    gap = int(0.28 * SR)
    order = ["kick", "snare", "hat", "ohat", "clap", "toml", "tomh", "rim", "shaker", "crash"]
    buf = _mix(gap * len(order) + SR)
    for i, v in enumerate(order):
        _add(buf, hit(kit, v), i * gap, LEVEL[v] * 1.2, 0.0, wrap=False)
    return _finish(buf, edge_fade=True)


def render(item_id, bpm=120.0, bars=None):
    """A built-in item ("gen:...") -> (stereo float32 at SR, a file name for it, is it a loop)."""
    bpm = _check_tempo(bpm)
    p = (item_id or "").split(":")
    try:
        if p[:2] == ["gen", "loop"] and len(p) == 4 and p[2] in KITS and p[3] in PATTERNS:
            return drum_loop(p[2], p[3], bpm, bars), "%s %s %gbpm" % (KITS[p[2]]["name"], PATTERNS[p[3]][0], bpm), True
        if p[:2] == ["gen", "kit"] and len(p) == 3 and p[2] in KITS:
            return kit_demo(p[2]), KITS[p[2]]["name"], False
        if p[:2] == ["gen", "hit"] and len(p) == 4 and p[2] in KITS and p[3] in dict(VOICES):
            y = hit(p[2], p[3]) * RENDER_PEAK
            return np.stack([y, y], axis=1), "%s %s" % (KITS[p[2]]["name"], dict(VOICES)[p[3]]), False
        if p[:2] == ["gen", "synth"] and len(p) == 3 and p[2] in SYNTHS:
            return synth_loop(p[2], bpm, bars), "%s %gbpm" % (SYNTHS[p[2]][0].replace(" · ", " "), bpm), True
        if p[:2] == ["gen", "clip"] and len(p) == 3 and p[2] in dict(CLIPS):
            return clip(p[2], bpm), "%s %gbpm" % (dict(CLIPS)[p[2]].split(" · ")[0], bpm), p[2] not in ONESHOT_CLIPS
    except KeyError:
        pass
    raise ValueError("unknown sound")


# ---------------------------------------------------------------- the lists
BUILT_IN = "Built in · made by HypnoMix, free to use in anything"


def built_in():
    cats = {"sounds": [], "drums": [], "clips": [], "samples": []}
    for sid, (name, voice, bars, _) in SYNTHS.items():
        cats["sounds"].append(dict(id="gen:synth:" + sid, name=name, kind="loop", sub="%d bars · A minor" % bars, group="Built-in loops"))
    for kid, k in KITS.items():
        cats["drums"].append(dict(id="gen:kit:" + kid, name=k["name"], kind="kit", sub="kit", group=k["name"]))
        for pid, (pname, _, _, rows) in PATTERNS.items():
            cats["drums"].append(dict(id="gen:loop:%s:%s" % (kid, pid), name=pname, kind="loop", sub="loop", group=k["name"]))
        for vid, vname in VOICES:
            cats["samples"].append(dict(id="gen:hit:%s:%s" % (kid, vid), name=vname, kind="oneshot", sub="hit", group=k["name"]))
    for cid, name in CLIPS:
        cats["clips"].append(dict(id="gen:clip:" + cid, name=name, kind="oneshot" if cid in ONESHOT_CLIPS else "loop", sub="", group="Built-in fills and transitions"))
    for arr in cats.values():
        for it in arr:
            it["src"] = "built-in"
            it["note"] = BUILT_IN
    return cats


_META = {}


def _meta(path):
    """(seconds, sample rate) from a file's header, kept until the file changes; (None, None) when it does not say."""
    try:
        st = path.stat()
    except OSError:
        return None, None
    key, stamp = str(path), (st.st_size, st.st_mtime_ns)
    hit = _META.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    from hypnomix.app import daw as DW
    if len(_META) > 20000:
        _META.clear()
    got = DW._audio_meta(path)
    _META[key] = (stamp, got)
    return got


def catalogue(session=None):
    """Everything the browser lists: {cats: {sounds, drums, clips, samples, proj, user, other, place:<id>: [item]},
    places: [{id, name, kind, path, removable, missing}], ...}. An item (one row model for built-in sounds and files
    alike): id, name, kind (loop / oneshot / kit), sub, group (a heading), src, note, and for a file its bpm (when its
    name says one), seconds and rate (when its header says them)."""
    cats = built_in()
    cats.update(proj=[], user=[], other=[])
    packs, cut_any = [], False
    from hypnomix.app import daw as DW
    try:
        ext_dir_res = DW.external_projects_dir().resolve(strict=False)
    except OSError:
        ext_dir_res = None
    ext_places = []
    places = [dict(id="proj", name="This Project", kind="session"), dict(id="user", name="User Library", kind="library", path=str(user_dir()))]
    for key, name, folder, there in added_places():
        places.append(dict(id=key, name=name, kind="user", path=str(folder), removable=True, missing=not there))
        cats[key] = []
        if there and ext_dir_res is not None:
            try:
                if folder.resolve(strict=False) == ext_dir_res:
                    ext_places.append(key)
            except OSError:
                pass
    places.append(dict(id="other", name="Other Apps", kind="other"))
    for key, (label, folder) in roots(session).items():
        files, cut = walk(folder, fresh=key == "proj")       # the session's own folder changes with every import
        cut_any = cut_any or cut
        info = pack_info(folder) if key.startswith(("pack:", "inc:")) else None
        if info:
            packs.append(dict(info, files=len(files)))
        note = (" · ".join(x for x in (info["licence"], info["credit"]) if x) or label) if info else label
        ext = key.startswith("ext")
        is_xprj = key.startswith("xprj:")
        if is_xprj:
            cats.setdefault(key, [])
        for i, rel in enumerate(files):
            cat, loop = classify(rel, loops_root=ext and "loops" in label.lower())
            stem = rel.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            bpm = file_bpm(stem)
            it = dict(id="file:%s|%s" % (key, rel), name=stem, kind="loop" if loop else "oneshot",
                      sub=("%g bpm" % bpm) if bpm else rel.rsplit(".", 1)[-1].lower(), src=key.split(":")[0].rstrip("0123456789"),
                      group=label + (" · " + rel.rsplit("/", 1)[0].replace("/", " · ") if "/" in rel and not key == "proj" else ""),
                      note=note)
            if bpm:
                it["bpm"] = bpm
            if i < META_MAX:
                secs, rate = _meta(folder / rel)
                if secs is not None:
                    it["seconds"] = secs
                if rate:
                    it["rate"] = rate
            if key == "proj":
                cats["proj"].append(it)
                continue
            if is_xprj:
                cats[key].append(it)
                for ep_key in ext_places:
                    cats[ep_key].append(it)
                continue
            if key in cats:                                   # User Library and each added folder: its own list too
                cats[key].append(it)
            if ext:
                cats["other"].append(it)
            cats[cat if cat in ("sounds", "drums", "clips", "samples") else "samples"].append(it)
    s = settings()
    return dict(cats=cats, places=places, packs=packs, cut=cut_any, max_files=MAX_FILES, max_scan=MAX_SCAN,
                folders=dict(user=str(user_dir()), packs=str(packs_dir())),
                other_apps=dict(on=bool(s.get("other_apps")), found=[label for _, label, _ in other_app_folders()]))


# ---------------------------------------------------------------- plug-ins on this computer (names only)
PLUG_KINDS = ((".vst3", "VST3"), (".component", "AU"), (".clap", "CLAP"), (".lv2", "LV2"), (".vst", "VST"))
MAX_PLUGS = 2000


def plugin_folders():
    env = os.environ.get("HYPNOMIX_PLUGIN_FOLDERS")
    if env is not None:
        return [Path(p).expanduser() for p in env.split(os.pathsep) if p]
    h = Path.home()
    if sys.platform == "darwin":
        bases = [Path("/Library/Audio/Plug-Ins"), h / "Library/Audio/Plug-Ins"]
        return [b / s for b in bases for s in ("VST3", "Components", "CLAP", "LV2", "VST")]
    if sys.platform.startswith("win"):
        cf = Path(os.environ.get("CommonProgramFiles", r"C:\Program Files\Common Files"))
        return [cf / "VST3", cf / "CLAP", cf / "LV2"]
    return [Path(p) for p in ("/usr/lib/vst3", "/usr/local/lib/vst3", str(h / ".vst3"), "/usr/lib/lv2", "/usr/local/lib/lv2",
                              str(h / ".lv2"), "/usr/lib/clap", str(h / ".clap"))]


def plugins_on_disk():
    """[{name, type}] for the plug-in bundles in the computer's plug-in folders, one level of maker folders deep.
    Names only: nothing is opened, loaded or run."""
    kinds = dict(PLUG_KINDS)
    out, seen = [], set()

    def look(folder, depth):
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
        except OSError:
            return
        for e in entries:
            if len(out) >= MAX_PLUGS or e.name.startswith("."):
                continue
            stem, suf = os.path.splitext(e.name)
            if suf.lower() in kinds:
                k = (stem.lower(), kinds[suf.lower()])
                if k not in seen:
                    seen.add(k)
                    out.append(dict(name=stem[:120], type=kinds[suf.lower()]))
            elif depth < 1:
                try:
                    if e.is_dir(follow_symlinks=False):
                        look(e.path, depth + 1)
                except OSError:
                    pass

    for f in plugin_folders():
        look(f, 0)
    return out


# ---------------------------------------------------------------- hearing one, and putting one on a track
def _wav16(y, rate):
    y = np.clip(np.atleast_2d(y.T).T, -1.0, 1.0)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(y.shape[1])
        w.setsampwidth(2)
        w.setframerate(int(rate))
        w.writeframes((y * 32767.0).astype("<i2").tobytes())
    return out.getvalue()


def _read_head(path, seconds):
    import soundfile as sf
    try:
        with sf.SoundFile(str(path)) as f:
            rate = f.samplerate
            if not (4000 <= rate <= 768000) or f.channels > 64:
                raise ValueError("that file cannot be previewed")
            y = f.read(int(min(seconds * rate, 768000 * seconds)), dtype="float32", always_2d=True)
    except (RuntimeError, OSError) as e:
        raise ValueError("that file cannot be read here (%s)" % (str(e).split("\n")[0][:80] or "unknown format"))
    return y[:, :2], rate


def _stretch_preview_audio(y, rate, ratio):
    """Time-stretch stereo float audio by `ratio` (own_bpm / target_bpm) for tempo-synced disk preview.
    Uses Rubber Band CLI when available; falls back cleanly to linear/polyphase resampling."""
    ratio = float(ratio)
    if not (0.5 <= ratio <= 2.0) or abs(ratio - 1.0) < 1e-3 or len(y) < 32:
        return y
    try:
        from hypnomix.core import tools
        rb = tools.rubberband_path()
    except Exception:
        rb = None
    if rb:
        try:
            import soundfile as sf
            with tempfile.TemporaryDirectory(prefix="hypnomix-prev-") as td:
                src_wav = Path(td) / "in.wav"
                dst_wav = Path(td) / "out.wav"
                sf.write(str(src_wav), np.asarray(y, dtype=np.float32), int(rate), subtype="PCM_16")
                subprocess.run(
                    [rb, "-q", "-t", "%.8f" % ratio, str(src_wav), str(dst_wav)],
                    check=True, capture_output=True, timeout=15, stdin=subprocess.DEVNULL, **tools.no_window_kwargs(),
                )
                stretched, _ = sf.read(str(dst_wav), dtype="float32", always_2d=True)
                if stretched.size:
                    return stretched[:, :2]
        except Exception:
            pass
    # Lightweight numpy linear-interpolation resample fallback (zero external dependencies)
    n_in = len(y)
    n_out = max(16, int(round(n_in * ratio)))
    x_old = np.linspace(0.0, 1.0, n_in, dtype=np.float64)
    x_new = np.linspace(0.0, 1.0, n_out, dtype=np.float64)
    ch = y.shape[1] if y.ndim > 1 else 1
    out = np.zeros((n_out, ch), dtype=np.float32)
    y2 = np.atleast_2d(y.T).T
    for c in range(ch):
        out[:, c] = np.interp(x_new, x_old, y2[:, c].astype(np.float64)).astype(np.float32)
    return out


def preview(item_id, bpm=120.0, session=None, warped=True):
    """WAV bytes (16 bit) to hear an item: at most PREVIEW_S seconds, never above PREVIEW_PEAK.
    When warped=True, disk loops with a detected BPM are time-stretched to session `bpm`."""
    if (item_id or "").startswith("gen:"):
        y, _, _ = render(item_id, bpm, 2 if ":loop:" in item_id or ":synth:" in item_id else None)
        rate = SR
    else:
        src = resolve(item_id, session)
        y, rate = _read_head(src, PREVIEW_S)
        if rate > PREVIEW_RATE_MAX:                           # band-limited polyphase downsample (no aliasing)
            from math import gcd
            from scipy.signal import resample_poly
            target = 44100 if rate % 44100 == 0 else PREVIEW_RATE_MAX
            g = gcd(int(target), int(rate))
            y = resample_poly(np.asarray(y, dtype=np.float64), int(target) // g, int(rate) // g, axis=0)
            rate = target
        if warped:
            own = file_bpm(src.stem)
            try:
                target_bpm = _check_tempo(bpm)
            except ValueError:
                target_bpm = None
            if own and target_bpm and abs(own - target_bpm) >= 0.01:
                ratio = own / target_bpm
                if 0.5 <= ratio <= 2.0:
                    y = _stretch_preview_audio(y, rate, ratio)
    y = np.nan_to_num(np.asarray(y, dtype=np.float32)[: int(PREVIEW_S * rate)]).copy()
    if len(y) >= 2 and float(np.max(np.abs(y[0]))) > 0.002:   # short de-click fade-in when starting mid-waveform
        fin = min(len(y) // 4, max(2, int(0.002 * rate)))
        y[:fin] *= np.linspace(0.0, 1.0, fin, dtype=np.float32)[:, None]
    fade = min(len(y), int(0.02 * rate))
    if fade:
        y[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]
    top = float(np.max(np.abs(y))) if y.size else 0.0
    if top > PREVIEW_PEAK:
        y = y * (PREVIEW_PEAK / top)
    if y.size and float(np.max(np.abs(y))) > 1e-6:
        from hypnomix.core import dsp
        tp = dsp.true_peak(y.astype(np.float64), int(rate))
        if tp > -1.02:
            y = y * np.float32(10.0 ** ((-1.02 - tp) / 20.0))
    return _wav16(y, rate)


PEAKS_MAX_S = 1200            # a waveform is drawn for a file up to twenty minutes long
PEAKS_WIDTH = (16, 4096)


def peaks(path, width=600):
    """The outline of one audio file (the Simpler / Sampler panel draws it): {name, path, seconds, rate, channels,
    peaks: [[low, high], ...]} with `width` pairs, each the lowest and highest sample (both channels folded together) in
    its share of the file. Only reads: the path must be an absolute path to an existing audio file."""
    import soundfile as sf
    raw = str(path or "")
    if not raw or "\x00" in raw or len(raw) > 4096:
        raise ValueError("no file given")
    try:
        f = Path(raw).expanduser()
        ok = f.is_absolute() and f.is_file() and f.suffix.lower() in AUDIO
    except (OSError, RuntimeError, ValueError):               # "~nobody/...", a name too long for the disk
        ok = False
    if not ok:
        raise ValueError("that is not an audio file")
    try:
        width = int(width)
    except (TypeError, ValueError, OverflowError):
        width = 600
    width = max(PEAKS_WIDTH[0], min(PEAKS_WIDTH[1], width))
    try:
        with sf.SoundFile(str(f)) as sfile:
            rate, frames, ch = sfile.samplerate, sfile.frames, sfile.channels
            if not (1000 <= rate <= 768000) or ch > 64 or frames <= 0:
                raise ValueError("that file cannot be drawn")
            if frames / rate > PEAKS_MAX_S:
                raise ValueError("that file is too long to draw")
            out = []
            for i in range(width):
                a, b = frames * i // width, max(frames * (i + 1) // width, frames * i // width + 1)
                sfile.seek(a)
                y = sfile.read(min(b, frames) - a, dtype="float32", always_2d=True)
                out.append([round(float(y.min()), 4), round(float(y.max()), 4)] if y.size else [0.0, 0.0])
    except (RuntimeError, OSError) as e:
        raise ValueError("that file cannot be read here (%s)" % (str(e).split("\n")[0][:80] or "unknown format"))
    return dict(name=f.name, path=str(f), seconds=round(frames / rate, 3), rate=rate, channels=ch, peaks=out)


def _out_folder():
    from hypnomix.app import daw as DW
    root = DW.upload_dir()                                    # the same waiting room as dropped files: tidied after a day
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    DW.tidy_uploads(root)
    if shutil.disk_usage(root).free < (256 << 20):
        raise ValueError("there is not enough free space on this computer")
    sub = root / secrets.token_hex(6)
    sub.mkdir(mode=0o700)
    return sub


def _safe_name(name):
    return re.sub(r"[^\w .()+-]+", " ", name).strip()[:80] or "Sound"


RATES = (44100, 48000, 88200, 96000, 176400, 192000)


def place(item_id, bpm=120.0, bars=None, session=None, rate=None):
    """Get an item ready for the engine to import at the session's tempo -> {path, name, note}. A built-in item is
    rendered at that tempo into the app's waiting folder; a file is handed over as it is, or, when its name says its
    tempo and the `rubberband` program is here, a stretched copy is. `rate` is the session's sample rate: a built-in
    sound is written at it, so the engine does not have to convert it and a loop is exactly its bars long."""
    import soundfile as sf
    bpm = _check_tempo(bpm)
    if (item_id or "").startswith("gen:"):
        y, name, is_loop = render(item_id, bpm, bars)
        try:
            rate = int(rate) if rate else SR
        except (TypeError, ValueError, OverflowError):        # OverflowError: Infinity (Python's JSON reader allows it)
            rate = SR
        if rate != SR and rate in RATES:
            from math import ceil, gcd
            from scipy.signal import resample_poly
            g = gcd(rate, SR)
            up, down = rate // g, SR // g
            n_in = len(y)
            target_len = int(ceil(n_in * up / down))
            if is_loop and n_in >= 16:
                # Circular wrap padding preserves periodic loop continuity across resampling
                pad_blocks = max(2, int(ceil(min(n_in, 512) / down)))
                pad_in = pad_blocks * down
                pad_out = pad_blocks * up
                y_pad = np.pad(y.astype(np.float64), ((pad_in, pad_in), (0, 0)), mode="wrap")
                y_rs = resample_poly(y_pad, up, down, axis=0)
                y = np.clip(y_rs[pad_out : pad_out + target_len], -1.0, 1.0).astype(np.float32)
            else:
                y = np.clip(resample_poly(y, up, down, axis=0), -1.0, 1.0).astype(np.float32)
        else:
            rate = SR
        f = _out_folder() / (_safe_name(name) + ".wav")
        sf.write(str(f), y, rate, subtype="PCM_24")
        return dict(path=str(f), name=f.stem, note="")
    src = resolve(item_id, session)
    own = file_bpm(src.stem)
    if not own or abs(own - bpm) < 0.01:
        return dict(path=str(src), name=src.stem, note="")
    from hypnomix.core import tools
    rb = tools.rubberband_path()
    ratio = own / bpm                                         # how much longer it must get
    try:
        seconds = sf.info(str(src)).duration
    except (RuntimeError, OSError):
        seconds = None
    if not rb or seconds is None or seconds > STRETCH_MAX_S or not (0.5 <= ratio <= 2.0):
        why = ("the free Rubber Band program is not installed" if not rb else "it is too long or too far from the session's tempo")
        return dict(path=str(src), name=src.stem, note="Placed at its own tempo (%g bpm): not stretched to %g because %s." % (own, bpm, why))
    out = _out_folder() / (_safe_name(BPM_IN_NAME.sub("", src.stem)) + " %gbpm.wav" % bpm)
    try:
        subprocess.run([rb, "-q", "-t", "%.8f" % ratio, str(src), str(out)], check=True, capture_output=True, timeout=120,
                       stdin=subprocess.DEVNULL, **tools.no_window_kwargs())
    except (subprocess.SubprocessError, OSError):
        shutil.rmtree(out.parent, ignore_errors=True)
        return dict(path=str(src), name=src.stem, note="Placed at its own tempo (%g bpm): stretching it failed." % own)
    return dict(path=str(out), name=out.stem, note="Stretched from %g to %g bpm." % (own, bpm))


# ---------------------------------------------------------------- a kit as an instrument (a SoundFont file)
# The engine's own soundfont player plays a .sf2 file. A built-in kit is written as one here, from the same hits the
# loops use, on the General MIDI drum keys, so a drum track's notes play it. Nothing is downloaded or shipped.
KIT_PLAYER = {"uri": "urn:ardour:a-fluidsynth", "name": "a-fluidsynth"}       # the soundfont player the engine ships
KIT_KEYS = {"kick": (35, 36), "rim": (37,), "snare": (38, 40), "clap": (39,), "hat": (42, 44), "ohat": (46,),
            "toml": (41, 43, 45), "tomh": (47, 48, 50), "crash": (49, 51, 53, 57, 59), "shaker": (69, 70, 82)}
KIT_FORMAT = 3                 # in the file's name: a change to what is written makes a new file


def _sf2(name, voices):
    """SoundFont 2.01 bytes: one drum kit, as bank 128 program 0 and as bank 0 program 0. voices: [(label, mono float array, keys, pan)],
    each with an optional fifth {vel: (from, to), choke: group}: the velocities this sample answers, and which others it stops."""
    pad = lambda b: b + b"\0" * (len(b) & 1)
    ck = lambda tag, data: tag + struct.pack("<I", len(data)) + pad(data)
    lst = lambda kind, *chunks: ck(b"LIST", kind + b"".join(chunks))
    zs = lambda text, n: text.encode("ascii", "replace")[:n - 1].ljust(n, b"\0")
    smpl, shdr, ibag, igen = b"", b"", b"", b""
    gens = 0
    for label, y, keys, pan, *more in voices:
        extra = more[0] if more else {}
        lo, hi = extra.get("vel") or (0, 127)
        choke = int(extra.get("choke", 1 if label in ("hat", "ohat") else 0))     # a closed hat cuts the open one
        pcm = (np.clip(y, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        start = len(smpl) // 2
        smpl += pcm + b"\0" * 92                               # 46 silent frames after every sample, as the format asks
        end = start + len(pcm) // 2
        shdr += zs(label, 20) + struct.pack("<IIIIIBbHH", start, end, start, end, SR, 60, 0, 0, 1)
        for key in keys:
            ibag += struct.pack("<HH", gens, 0)
            zone = [(43, key | key << 8),                      # this key only
                    *([(44, lo | hi << 8)] if extra.get("vel") else []),     # and these velocities (must be second)
                    (17, int(pan * 500) & 0xFFFF),             # pan, in tenths of a percent
                    (38, 2400),                                # release 4 s: a short note still plays the whole hit
                    (58, key),                                 # root key: played at its own pitch (1.0x original pitch)
                    (57, choke),
                    (54, 0),                                   # no loop
                    (53, len(shdr) // 46 - 1)]                 # the sample (must be last)
            igen += b"".join(struct.pack("<HH", g, v) for g, v in zone)
            gens += len(zone)
    shdr += zs("EOS", 20) + b"\0" * 26
    ibag += struct.pack("<HH", gens, 0)
    igen += struct.pack("<HH", 0, 0)
    mod = b"\0" * 10
    pdta = lst(b"pdta",
               # two presets on the one instrument: the drum bank (channel 10) and bank 0 program 0 (any other channel)
               ck(b"phdr", zs(name, 20) + struct.pack("<HHHIII", 0, 0, 0, 0, 0, 0) + zs(name, 20) + struct.pack("<HHHIII", 0, 128, 1, 0, 0, 0)
                  + zs("EOP", 20) + struct.pack("<HHHIII", 0, 0, 2, 0, 0, 0)),
               ck(b"pbag", struct.pack("<HHHHHH", 0, 0, 1, 0, 2, 0)), ck(b"pmod", mod),
               ck(b"pgen", struct.pack("<HHHHHH", 41, 0, 41, 0, 0, 0)),
               ck(b"inst", zs(name, 20) + struct.pack("<H", 0) + zs("EOI", 20) + struct.pack("<H", len(ibag) // 4 - 1)),
               ck(b"ibag", ibag), ck(b"imod", mod), ck(b"igen", igen), ck(b"shdr", shdr))
    info = lst(b"INFO", ck(b"ifil", struct.pack("<HH", 2, 1)), ck(b"isng", zs("EMU8000", 8)), ck(b"INAM", zs(name, 32)),
               ck(b"ISFT", zs("HypnoMix", 10)))
    body = b"sfbk" + info + lst(b"sdta", ck(b"smpl", smpl)) + pdta
    return b"RIFF" + struct.pack("<I", len(body)) + body


def kit_file(item_id=None):
    """A built-in kit as a SoundFont file the engine's soundfont player can load -> {path, name, kit, instrument}.
    Written once into <HYPNOMIX_HOME>/sounds/kits (under 1 MB each) and reused."""
    if item_id is not None and not isinstance(item_id, str):
        raise ValueError("unknown kit")
    kit = (item_id or "gen:kit:clean").rsplit(":", 1)[-1]
    if (item_id or "").startswith("gen:drums:"):               # a kit as a remix plays it (daw_drum_kits)
        from hypnomix.app import daw_drum_kits
        return daw_drum_kits.kit_file(item_id[len("gen:drums:"):])
    if not re.fullmatch(r"gen:kit:[a-z]+", item_id or "gen:kit:clean") or kit not in KITS:
        raise ValueError("unknown kit")
    name = KITS[kit]["name"]
    f = home() / "kits" / ("%s-%d.sf2" % (kit, KIT_FORMAT))
    if not f.is_file():
        voices = []
        for vid, _ in VOICES:
            if vid in KIT_KEYS:
                y = np.asarray(hit(kit, vid), dtype=np.float32)
                y = y.mean(axis=1) if y.ndim > 1 else y
                voices.append((vid, y * LEVEL.get(vid, 0.7), KIT_KEYS[vid], PAN.get(vid, 0.0)))
        _write_whole(f, _sf2(name, voices))
    return dict(path=str(f), name=name, kit=kit, instrument=dict(KIT_PLAYER))


# ---------------------------------------------------------------- Sound Similarity fingerprinting (Live 12 parity)
FINGERPRINT_BANDS = 16
FINGERPRINT_VERSION = 1


def _fp_cache_path():
    return home() / "fingerprints.json"


def _load_fp_cache():
    p = _fp_cache_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("version") == FINGERPRINT_VERSION and isinstance(data.get("entries"), dict):
            return data["entries"]
    except Exception:
        pass
    return {}


def _save_fp_cache(entries):
    p = _fp_cache_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        # Cap cache size so disk file stays small
        if len(entries) > 6000:
            keys = list(entries.keys())[-5000:]
            entries = {k: entries[k] for k in keys}
        _write_whole(p, json.dumps({"version": FINGERPRINT_VERSION, "entries": entries}))
    except (OSError, TypeError, ValueError):
        pass


def compute_audio_fingerprint(y, rate):
    """Compute a compact 20-D audio timbre/envelope fingerprint:
    [centroid_norm, rolloff_norm, zcr, attack_crest, 16 log-spaced spectral band energies]."""
    arr = np.asarray(y, dtype=np.float64)
    if arr.ndim > 1:
        mono = arr.mean(axis=1)
    else:
        mono = arr
    n = len(mono)
    if n < 32 or not rate:
        return [0.0] * (4 + FINGERPRINT_BANDS)
    # Limit to first 4 seconds for fast fingerprinting
    mono = np.nan_to_num(mono[: int(min(n, rate * 4.0))])
    peak = float(np.max(np.abs(mono)))
    if peak < 1e-7:
        return [0.0] * (4 + FINGERPRINT_BANDS)
    mono = mono / peak

    # Zero-crossing rate
    zcr = float(np.mean(np.abs(np.diff(np.signbit(mono).astype(np.float64)))))

    # Attack crest factor (first 100 ms peak vs overall RMS)
    att_n = max(16, min(len(mono), int(0.1 * rate)))
    att_peak = float(np.max(np.abs(mono[:att_n])))
    rms = float(np.sqrt(np.mean(mono * mono))) + 1e-6
    crest = min(1.0, (att_peak / rms) / 10.0)

    # Windowed power spectrum (Hann)
    fft_n = 1
    while fft_n < min(len(mono), 16384):
        fft_n <<= 1
    seg = mono[:fft_n]
    if len(seg) < fft_n:
        seg = np.pad(seg, (0, fft_n - len(seg)))
    win = np.hanning(fft_n)
    mag = np.abs(np.fft.rfft(seg * win))
    freqs = np.fft.rfftfreq(fft_n, d=1.0 / float(rate))
    mag_sum = float(np.sum(mag)) + 1e-9

    # Spectral centroid (log-normalized)
    centroid_hz = float(np.sum(freqs * mag) / mag_sum)
    centroid_norm = max(0.0, min(1.0, math.log2(max(40.0, centroid_hz) / 40.0) / math.log2(16000.0 / 40.0)))

    # Spectral rolloff (85% energy)
    cdf = np.cumsum(mag) / mag_sum
    idx_roll = int(np.searchsorted(cdf, 0.85))
    roll_hz = float(freqs[min(idx_roll, len(freqs) - 1)])
    roll_norm = max(0.0, min(1.0, math.log2(max(40.0, roll_hz) / 40.0) / math.log2(16000.0 / 40.0)))

    # 16 log-spaced (mel-like) spectral bands from 40 Hz to Nyquist (capped at 16 kHz)
    hi_f = min(16000.0, float(rate) * 0.48)
    edges = np.geomspace(40.0, max(100.0, hi_f), FINGERPRINT_BANDS + 1)
    bands = []
    for i in range(FINGERPRINT_BANDS):
        mask = (freqs >= edges[i]) & (freqs < edges[i + 1])
        e = float(np.mean(mag[mask])) if np.any(mask) else 0.0
        bands.append(math.log1p(e * 12.0))
    b_norm = math.sqrt(sum(v * v for v in bands)) + 1e-9
    bands = [v / b_norm for v in bands]

    vec = [centroid_norm, roll_norm, min(1.0, zcr * 4.0), crest] + bands
    v_norm = math.sqrt(sum(v * v for v in vec)) + 1e-9
    return [round(v / v_norm, 5) for v in vec]


def _fingerprint_for_item(item_id, session=None, cache=None):
    cache = cache if cache is not None else _load_fp_cache()
    if (item_id or "").startswith("gen:"):
        hit_c = cache.get(item_id)
        if hit_c and isinstance(hit_c.get("vec"), list):
            return hit_c["vec"], False
        y, _, _ = render(item_id, 120.0, 1 if ":loop:" in item_id or ":synth:" in item_id else None)
        vec = compute_audio_fingerprint(y, SR)
        cache[item_id] = {"stamp": "gen", "vec": vec}
        return vec, True
    src = resolve(item_id, session)
    try:
        st = src.stat()
    except OSError:
        raise ValueError("that sound's file is not there any more") from None
    stamp = [st.st_size, st.st_mtime_ns]
    hit_c = cache.get(item_id)
    if hit_c and hit_c.get("stamp") == stamp and isinstance(hit_c.get("vec"), list):
        return hit_c["vec"], False
    y, rate = _read_head(src, 4.0)
    vec = compute_audio_fingerprint(y, rate)
    cache[item_id] = {"stamp": stamp, "vec": vec}
    return vec, True


def _cosine_sim(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na < 1e-9 or nb < 1e-9:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def similar_sounds(item_id, limit=12, session=None, path=None):
    """Find sounds in the library spectrally and dynamically closest to `item_id` (or an audio `path`)."""
    cache = _load_fp_cache()
    dirty = False
    target_id = str(item_id or "").strip()
    if path and not target_id:
        try:
            p = Path(str(path)).expanduser()
            ok = p.is_absolute() and p.is_file() and p.suffix.lower() in AUDIO
        except (OSError, RuntimeError, ValueError):
            ok = False
        if not ok:
            raise ValueError("that is not an audio file")
        y, rate = _read_head(p, 4.0)
        target_vec = compute_audio_fingerprint(y, rate)
        target_name = p.stem
    else:
        if not target_id:
            raise ValueError("no sound id or path given")
        target_vec, chg = _fingerprint_for_item(target_id, session=session, cache=cache)
        dirty = dirty or chg
        target_name = target_id.rsplit(":", 1)[-1].rsplit("|", 1)[-1]

    cat_data = catalogue(session)
    seen = set()
    candidates = []
    for cat_key in ("samples", "drums", "sounds", "clips", "user", "proj"):
        for it in cat_data["cats"].get(cat_key, []):
            iid = it.get("id")
            if not iid or iid == target_id or iid in seen or it.get("kind") == "kit":
                continue
            seen.add(iid)
            candidates.append(it)
    for k, arr in cat_data["cats"].items():
        if k.startswith("place:"):
            for it in arr:
                iid = it.get("id")
                if not iid or iid == target_id or iid in seen:
                    continue
                seen.add(iid)
                candidates.append(it)

    # Bound candidate fingerprinting per request for responsiveness
    scored = []
    for it in candidates[:120]:
        try:
            vec, chg = _fingerprint_for_item(it["id"], session=session, cache=cache)
            dirty = dirty or chg
            sim = _cosine_sim(target_vec, vec)
            scored.append(dict(it, similarity=round(sim, 4), score_pct=int(round(sim * 100))))
        except Exception:
            continue
    if dirty:
        _save_fp_cache(cache)

    scored.sort(key=lambda x: (-x["similarity"], x.get("name", "")))
    try:
        lim = max(1, min(40, int(limit or 12)))
    except (TypeError, ValueError, OverflowError):
        lim = 12
    return dict(ok=True, target=dict(id=target_id, name=target_name), items=scored[:lim])


# ---------------------------------------------------------------- Expand / Import Individual Tracks from Projects
def _project_size_ok(p):
    """Refuse a plain project file over PROJECT_XML_CAP before a byte of it is read into memory."""
    size = p.stat().st_size
    if size > PROJECT_XML_CAP:
        raise ValueError(f"this project file is too large to list its tracks ({size >> 20} MB; the limit is {PROJECT_XML_CAP >> 20} MB)")


def project_tracks(project_path):
    """Parse individual tracks from an .ardour or .als (Ableton Live Set) project file so the user
    can expand a project in the Browser and drag a single track into the open session."""
    raw = str(project_path or "").strip()
    if not raw or "\x00" in raw or len(raw) > 4096:
        raise ValueError("no project path given")
    try:
        return _project_tracks(Path(raw).expanduser())
    except ET.ParseError:
        raise ValueError("this project file is damaged and its tracks cannot be listed") from None
    except (OSError, RuntimeError) as e:                      # it went away, may not be read, or "~nobody/..."
        raise ValueError(f"this project file could not be read ({type(e).__name__})") from None


def _project_tracks(p):
    if p.is_dir():
        cands = list(p.glob("*.ardour")) + list(p.glob("*.als"))
        if not cands:
            raise ValueError("no .ardour or .als project found in folder")
        p = sorted(cands)[0]
    if not p.is_file():
        raise ValueError("project file not found")
    suf = p.suffix.lower()
    if suf not in (".ardour", ".als"):
        raise ValueError("only .ardour and .als projects can be expanded into tracks")

    tracks = []
    if suf == ".ardour":
        _project_size_ok(p)
        tree = ET.parse(str(p))
        root = tree.getroot()
        sources_by_id = {}
        for src in root.findall(".//Sources/Source"):
            sid = src.attrib.get("id")
            if sid:
                sources_by_id[sid] = str(netpath.local(src.attrib.get("origin") or src.attrib.get("name") or "", p.parent))
        playlists = {}
        for pl in root.findall(".//Playlists/Playlist"):
            pname = pl.attrib.get("name") or ""
            regions = pl.findall("./Region")
            afiles = []
            for reg in regions:
                sid = reg.attrib.get("source-0") or reg.attrib.get("master-source-0")
                if sid and sid in sources_by_id and sources_by_id[sid] not in afiles:
                    afiles.append(sources_by_id[sid])
            playlists[pname] = (len(regions), afiles)

        idx = 0
        for route in root.findall(".//Routes/Route"):
            flags = route.attrib.get("flags", "")
            if any(f in flags for f in ("MasterOut", "MonitorOut", "Auditioner")):
                continue
            rname = route.attrib.get("name") or ("Track %d" % (idx + 1))
            dtype = (route.attrib.get("default-type") or "audio").lower()
            kind = "midi" if "midi" in dtype else "audio"
            pl_name = route.attrib.get("playlist") or rname
            clip_count, afiles = playlists.get(pl_name, (0, []))
            tracks.append(dict(
                index=idx,
                id=route.attrib.get("id") or ("ard-%d" % idx),
                name=rname,
                kind=kind,
                clip_count=clip_count,
                audio_files=afiles,
                project_path=str(p),
            ))
            idx += 1
        return dict(ok=True, project_name=p.stem, format="ardour", path=str(p), tracks=tracks)

    # .als (Ableton Live Set — gzipped XML or plain XML): never unpacked or read without a size cap
    with open(p, "rb") as fh:
        magic = fh.read(2)
    if magic == b"\x1f\x8b":
        try:
            xml_bytes = read_gz(p, cap=PROJECT_GZ_CAP)
        except (OSError, EOFError) as e:
            raise ValueError(f"this Live set could not be unpacked ({e})") from None
    else:
        _project_size_ok(p)
        xml_bytes = p.read_bytes()
    root = ET.fromstring(xml_bytes)
    idx = 0
    for tag, kind in (("AudioTrack", "audio"), ("MidiTrack", "midi"), ("GroupTrack", "group")):
        for tr in root.findall(".//Tracks/" + tag):
            eff = tr.find("./Name/EffectiveName")
            usr = tr.find("./Name/UserName")
            rname = (usr.attrib.get("Value") if usr is not None else "") or (eff.attrib.get("Value") if eff is not None else "") or ("%s %d" % (kind.title(), idx + 1))
            clip_tag = "AudioClip" if kind == "audio" else "MidiClip"
            clips = tr.findall(".//" + clip_tag)
            afiles = []
            for fref in tr.findall(".//SampleRef/FileRef"):
                pth_el = fref.find("./Path")
                rel_el = fref.find("./RelativePath")
                val = (pth_el.attrib.get("Value") if pth_el is not None else "") or (rel_el.attrib.get("Value") if rel_el is not None else "")
                val = str(netpath.local(val, p.parent))         # another computer is never asked
                if val and val not in afiles:
                    afiles.append(val)
            tracks.append(dict(
                index=idx,
                id=tr.attrib.get("Id") or ("als-%d" % idx),
                name=rname,
                kind=kind,
                clip_count=len(clips),
                audio_files=afiles,
                project_path=str(p),
            ))
            idx += 1
    return dict(ok=True, project_name=p.stem, format="als", path=str(p), tracks=tracks)


# ---------------------------------------------------------------- Custom Tags & 7 Color-Coded Collections
def _tags_file():
    return home().parent / "browser-tags.json"


DEFAULT_COLLECTIONS = [
    {"id": "1", "name": "Red", "color": "#ff4d5a"},
    {"id": "2", "name": "Orange", "color": "#ff9e1b"},
    {"id": "3", "name": "Yellow", "color": "#f5d020"},
    {"id": "4", "name": "Green", "color": "#34d399"},
    {"id": "5", "name": "Blue", "color": "#38bdf8"},
    {"id": "6", "name": "Purple", "color": "#a78bfa"},
    {"id": "7", "name": "Gray", "color": "#9ca3af"},
]


def load_browser_tags():
    p = _tags_file()
    base = {
        "tags": {},
        "collections": {c["id"]: [] for c in DEFAULT_COLLECTIONS},
        "custom_tags": ["Punchy", "Warm", "Dark", "Bright", "Analog", "Drums", "Bass", "Synth", "Vocal", "FX"],
        "collection_defs": DEFAULT_COLLECTIONS,
    }
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            if isinstance(raw.get("tags"), dict):
                base["tags"] = {str(k): [str(t) for t in v if t] for k, v in raw["tags"].items() if isinstance(v, list)}
            if isinstance(raw.get("collections"), dict):
                for cid in base["collections"]:
                    arr = raw["collections"].get(cid)
                    if isinstance(arr, list):
                        base["collections"][cid] = [str(x) for x in arr if x]
            if isinstance(raw.get("custom_tags"), list):
                merged = list(base["custom_tags"])
                for t in raw["custom_tags"]:
                    s = str(t).strip()
                    if s and s not in merged:
                        merged.append(s)
                base["custom_tags"] = merged
    except Exception:
        pass
    return base


def save_browser_tags(data):
    p = _tags_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    clean = {
        "tags": data.get("tags", {}),
        "collections": data.get("collections", {c["id"]: [] for c in DEFAULT_COLLECTIONS}),
        "custom_tags": data.get("custom_tags", []),
    }
    _write_whole(p, json.dumps(clean, indent=2))
    return load_browser_tags()


def handle_tags_action(body):
    state = load_browser_tags()
    action = str(body.get("action") or "get").lower()
    if action == "get":
        return state
    if action == "toggle_tag":
        key = str(body.get("key") or "").strip()
        tag = str(body.get("tag") or "").strip()[:40]
        if not key or not tag:
            raise ValueError("key and tag are required")
        cur = state["tags"].get(key, [])
        if tag in cur:
            cur = [t for t in cur if t != tag]
        else:
            cur = cur + [tag]
            if tag not in state["custom_tags"]:
                state["custom_tags"].append(tag)
        if cur:
            state["tags"][key] = cur
        else:
            state["tags"].pop(key, None)
        return save_browser_tags(state)
    if action == "toggle_collection":
        key = str(body.get("key") or "").strip()
        cid = str(body.get("collection") or "").strip()
        if not key or cid not in state["collections"]:
            raise ValueError("valid key and collection 1..7 required")
        arr = state["collections"][cid]
        if key in arr:
            state["collections"][cid] = [x for x in arr if x != key]
        else:
            state["collections"][cid] = arr + [key]
        return save_browser_tags(state)
    if action == "save":
        if isinstance(body.get("tags"), dict):
            state["tags"] = body["tags"]
        if isinstance(body.get("collections"), dict):
            state["collections"] = body["collections"]
        if isinstance(body.get("custom_tags"), list):
            state["custom_tags"] = body["custom_tags"]
        return save_browser_tags(state)
    raise ValueError("unknown tags action")


# ---------------------------------------------------------------- Missing File Manager
def scan_missing_files(session=None, sources=None):
    """Detect missing/offline audio source files in the active session XML and/or supplied source list."""
    missing = []
    seen = set()
    sess_dir = None
    sess_xml = None
    if session:
        sp = Path(str(session)).expanduser()
        if sp.is_file() and sp.suffix.lower() == ".ardour":
            sess_xml = sp
            sess_dir = sp.parent
        elif sp.is_dir():
            sess_dir = sp
            cands = list(sp.glob("*.ardour"))
            if cands:
                sess_xml = sorted(cands)[0]

    audio_dirs = []
    if sess_dir:
        ic = sess_dir / "interchange"
        try:
            if ic.is_dir():
                for child in ic.iterdir():
                    af = child / "audiofiles"
                    if af.is_dir():
                        audio_dirs.append(af)
        except OSError:
            pass
        audio_dirs.append(sess_dir)

    def check_one(name, origin, size_bytes=None, source_id=None):
        clean_name = str(name or "").strip()
        clean_orig = str(origin or "").strip()
        if not clean_name and clean_orig:
            clean_name = Path(clean_orig).name
        if not clean_name:
            return
        dedupe = (clean_name.lower(), clean_orig)
        if dedupe in seen:
            return
        seen.add(dedupe)
        found = False
        try:
            if clean_orig and not netpath.elsewhere(clean_orig, sess_dir):       # another computer is never asked
                op = Path(clean_orig).expanduser()
                if op.is_file():
                    found = True
            if not found and not netpath.elsewhere(clean_name, sess_dir):
                for d in audio_dirs:
                    if (d / clean_name).is_file():
                        found = True
                        break
        except (OSError, RuntimeError, ValueError):           # a name the disk cannot even look up: it is missing
            found = False
        if not found:
            missing.append(dict(
                id=source_id or clean_name,
                name=clean_name,
                origin=clean_orig,
                size_bytes=size_bytes,
            ))

    if sess_xml and sess_xml.is_file():
        try:
            tree = ET.parse(str(sess_xml))
            root = tree.getroot()
            for src in root.findall(".//Sources/Source"):
                stype = (src.attrib.get("type") or "audio").lower()
                if stype != "audio":
                    continue
                check_one(
                    src.attrib.get("name"),
                    src.attrib.get("origin"),
                    source_id=src.attrib.get("id"),
                )
        except Exception:
            pass

    if isinstance(sources, list):
        for s in sources:
            if isinstance(s, dict):
                check_one(s.get("name"), s.get("path") or s.get("origin"), s.get("size_bytes"), s.get("id"))
            elif isinstance(s, str):
                check_one(Path(s).name, s)

    return dict(ok=True, session=str(sess_xml or sess_dir or ""), missing=missing)


def search_missing_matches(missing_list, search_folder):
    """Search `search_folder` recursively (capped, no symlink escapes) to auto-match missing files by filename & size."""
    folder = Path(str(search_folder or "")).expanduser()
    if not folder.is_dir():
        raise ValueError("search folder does not exist")
    wanted = {}
    for item in (missing_list or []):
        if isinstance(item, dict):
            nm = str(item.get("name") or Path(str(item.get("origin") or "")).name).strip()
            if nm:
                wanted[nm.lower()] = item
        elif isinstance(item, str) and item.strip():
            nm = Path(item).name
            wanted[nm.lower()] = {"name": nm, "origin": item}
    if not wanted:
        return dict(ok=True, matches=[])

    matches = {}
    scanned = 0
    stack = [(folder, 0)]
    while stack and scanned < MAX_SCAN and len(matches) < len(wanted):
        cur, depth = stack.pop()
        try:
            entries = sorted(os.scandir(cur), key=lambda e: e.name.lower())
        except OSError:
            continue
        for e in entries:
            scanned += 1
            if scanned >= MAX_SCAN:
                break
            if e.name.startswith("."):
                continue
            try:
                if e.is_symlink():
                    continue
                if e.is_dir(follow_symlinks=False):
                    if depth < MAX_DEPTH:
                        stack.append((Path(e.path), depth + 1))
                    continue
                low = e.name.lower()
                if low in wanted:
                    st = e.stat(follow_symlinks=False)
                    req = wanted[low]
                    exp_size = req.get("size_bytes")
                    conf = 1.0 if (exp_size and st.st_size == exp_size) else 0.9
                    prev = matches.get(low)
                    if not prev or conf > prev["confidence"]:
                        matches[low] = dict(
                            missing_name=req.get("name") or e.name,
                            original_path=req.get("origin") or "",
                            matched_path=str(Path(e.path).resolve()),
                            size_bytes=st.st_size,
                            confidence=conf,
                        )
            except OSError:
                continue
    return dict(ok=True, matches=list(matches.values()))


def relink_missing_files(session, relinks):
    """Copy or register matched files for missing session sources (never overwrites original raw audio)."""
    if not isinstance(relinks, list) or not relinks:
        raise ValueError("relinks list required")
    sess_dir = None
    sess_xml = None
    if session:
        sp = Path(str(session)).expanduser()
        if sp.is_file() and sp.suffix.lower() == ".ardour":
            sess_xml = sp
            sess_dir = sp.parent
        elif sp.is_dir():
            sess_dir = sp
            cands = list(sp.glob("*.ardour"))
            if cands:
                sess_xml = sorted(cands)[0]
    audio_dir = None
    if sess_dir:
        ic = sess_dir / "interchange"
        try:
            if ic.is_dir():
                for child in sorted(ic.iterdir()):
                    af = child / "audiofiles"
                    if af.is_dir():
                        audio_dir = af
                        break
        except OSError:
            audio_dir = None

    relinked, failed = [], []
    for item in relinks:
        if not isinstance(item, dict):
            failed.append({"name": "", "error": "not a relink entry"})
            continue
        mname = str(item.get("missing_name") or item.get("name") or "").strip()
        try:
            mpath = Path(str(item.get("matched_path") or "")).expanduser()
            there = bool(mname) and mpath.is_file()
        except (OSError, RuntimeError, ValueError):
            there = False
        if not there:
            failed.append({"name": mname, "error": "matched file not found"})
            continue
        # the copy lands in the session's own audio folder under the missing file's name: a name with folders in it
        # ("../../somewhere/x.wav") would have written outside the session
        if mname in (".", "..") or "/" in mname or "\\" in mname or "\x00" in mname or Path(mname).name != mname:
            failed.append({"name": mname, "error": "that is not a file name"})
            continue
        if audio_dir:
            dest = audio_dir / mname
            try:
                if not dest.exists():
                    shutil.copy2(str(mpath), str(dest))
                relinked.append({"name": mname, "path": str(dest), "source": str(mpath)})
            except OSError as e:
                failed.append({"name": mname, "error": str(e)})
        else:
            relinked.append({"name": mname, "path": str(mpath), "source": str(mpath)})
    return dict(ok=True, relinked=relinked, failed=failed)


# ---------------------------------------------------------------- User Library Presets (.alc / Track / Rack / Default Track)
def _presets_dir():
    return user_dir() / "presets"


def list_user_presets():
    d = _presets_dir()
    if not d.is_dir():
        return []
    out = []
    for f in sorted(d.glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("id"):
                out.append(data)
        except Exception:
            continue
    return out


def save_user_preset(body):
    name = str(body.get("name") or "").strip()[:80]
    kind = str(body.get("kind") or "clip").lower()
    if kind not in ("clip", "track", "rack", "default_track"):
        raise ValueError("kind must be clip, track, rack, or default_track")
    if not name:
        name = "Default Track" if kind == "default_track" else ("Untitled " + kind.title())
    d = _presets_dir()
    d.mkdir(parents=True, exist_ok=True)
    pid = "default_track" if kind == "default_track" else ("preset_" + secrets.token_hex(5))
    ext_label = ".alc" if kind == "clip" else (".hxtrack" if kind in ("track", "default_track") else ".hxrack")
    entry = {
        "id": pid,
        "name": name,
        "kind": kind,
        "ext": ext_label,
        "payload": body.get("payload") or {},
        "saved_at": int(time.time()),
    }
    f = d / (pid + ".json")
    _write_whole(f, json.dumps(entry, indent=2))
    return entry


def delete_user_preset(pid):
    clean = re.sub(r"[^a-zA-Z0-9_-]", "", str(pid or ""))
    if not clean:
        raise ValueError("invalid preset id")
    f = _presets_dir() / (clean + ".json")
    if f.is_file():
        f.unlink()
    return {"ok": True, "id": clean}


# ---------------------------------------------------------------- the routes
def handle_post(path, body, session=None):
    body = body if isinstance(body, dict) else {}
    try:
        if path == "/api/daw/sounds/list":
            return 200, dict(catalogue(session), plugins=plugins_on_disk(), presets=list_user_presets())
        if path == "/api/daw/sounds/preview":
            warped = bool(body.get("warped", True))
            return 200, preview(str(body.get("id") or ""), body.get("bpm", 120), session, warped=warped), "audio/wav"
        if path == "/api/daw/sounds/place":
            return 200, place(str(body.get("id") or ""), body.get("bpm", 120), body.get("bars"), session, body.get("rate"))
        if path == "/api/daw/sounds/peaks":
            return 200, peaks(body.get("path"), body.get("width", 600))
        if path == "/api/daw/sounds/kit":
            return 200, kit_file(body.get("id") or None)
        if path == "/api/daw/sounds/settings":
            set_setting(str(body.get("key") or ""), body.get("value"))
            return 200, dict(catalogue(session), plugins=plugins_on_disk(), presets=list_user_presets())
        if path == "/api/daw/sounds/similar":
            return 200, similar_sounds(body.get("id"), body.get("limit", 12), session=session, path=body.get("path"))
        if path == "/api/daw/sounds/project_tracks":
            return 200, project_tracks(body.get("path"))
        if path == "/api/daw/sounds/tags":
            return 200, handle_tags_action(body)
        if path == "/api/daw/sounds/missing":
            action = str(body.get("action") or "scan").lower()
            if action == "search":
                return 200, search_missing_matches(body.get("missing") or [], body.get("folder") or "")
            return 200, scan_missing_files(session=body.get("session") or session, sources=body.get("sources"))
        if path == "/api/daw/sounds/relink":
            return 200, relink_missing_files(session=body.get("session") or session, relinks=body.get("relinks") or [])
        if path == "/api/daw/sounds/presets":
            action = str(body.get("action") or "list").lower()
            if action == "list":
                return 200, {"ok": True, "presets": list_user_presets()}
            if action == "save":
                return 200, {"ok": True, "preset": save_user_preset(body), "presets": list_user_presets()}
            if action == "delete":
                delete_user_preset(body.get("id"))
                return 200, {"ok": True, "presets": list_user_presets()}
            raise ValueError("unknown presets action")
    except ValueError as e:
        return 400, {"error": str(e)}
    return None
