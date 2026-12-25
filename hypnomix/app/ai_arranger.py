"""AI Arranger, the musical part: builds the context mix, asks ACE-Step 1.5 for parts, screens and saves them.

Four job runners are registered with the model manager (hypnomix.app.ai_models, imported lazily so this file stands alone):

    add_part      the `lego` task: a new instrument part that fits the ticked tracks, 2 to 4 variants
    redo_section  the `repaint` task: one range of one track rewritten, 2 to 4 variants
    make_part     one instrument from words, a number of bars long, 1 to 4 variants (native engine only)
    remix_clip    a clip or a mix of tracks played again in another style, 1 to 4 variants (native engine only)

Two engines run the same model, behind one small adapter (start / generate): the native one (_NativeServer, ace_native.py)
when it is installed, else the Python server (_PythonServer).

Nothing here edits the person's audio. Every variant is a new 48 kHz, 24-bit stereo WAV, exactly as long as the region.
Design and contracts: docs/plans/ai-arranger.md.

ACE-Step API shapes used by the Python server (upstream docs/en/API.md, https://github.com/ace-step/ACE-Step-1.5):
    section 2   every answer is {"data": ..., "code": 200, "error": null, "timestamp": ..., "extra": null}
    section 4   POST /release_task (JSON) -> data = {"task_id", "status": "queued", "queue_position"};
                src_audio_path must be an absolute path on the server (it is local, so ours); fields used: caption, lyrics,
                task_type, track_name (plan), src_audio_path, bpm, key_scale, inference_steps, guidance_scale, batch_size,
                use_random_seed, seed, audio_format, repainting_start, repainting_end
    section 5   POST /query_result {"task_id_list": [id]} -> data = [{"task_id", "status": 0|1|2,
                "result": "<JSON STRING>"}]; the string parses to a list with one item per variant, each {"file":
                "/v1/audio?path=...", "status", "seed_value", ...}. Status 0 = queued or running, 1 = done, 2 = failed.
    section 11  GET <base>/v1/audio?path=... returns the audio file (the item's "file" is relative to the base URL)
"""
from __future__ import annotations

import io
import json
import math
import os
import random
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

from hypnomix.core import loopback

MODEL_ID = "ace-step-1.5"
NATIVE_ID = "ace-step-native"
DIT_ADD = "acestep-v15-base"      # the lego task does not run on turbo
DIT_REDO = "acestep-v15-turbo"
SR = 48000
MAX_REGION_S = 600.0              # ACE-Step's limit
REDO_CONTEXT_S = 10.0
NOISE_LIMIT = 0.10                # drop at >= this
COPY_LIMIT = 0.30                 # drop at > this
KEY_RANK_LIMIT = 7                # native engine: a part that more than this many of the 12 keys fit better is out of key
KEY_SURE = 0.6                    # how well the notes must match a key before the app names it (correlation, 1 = perfect)
LOW_LIMIT = 0.5                   # and one with more than this share of its energy under 120 Hz is a rumble, not one of
HIGH_PARTS = ("guitar", "keyboard", "strings", "brass", "woodwinds")
MAX_RETRIES = 2
POLL_S = 2.0
TASK_TIMEOUT_S = 3600.0
NOISE_EXEMPT = ("drums", "percussion", "fx")
SILENT_PEAK = 0.003               # -50 dBFS: nothing a person would call a part
PEAK = 10 ** (-1.0 / 20.0)        # results are saved with 1 dB to spare
REMIX_MARGIN_S = 4.0
PART_WINDOW_S = 24.0              # the native engine hears at least this much of the song, also for a shorter part

PART_CLASSES = ("drums", "bass", "guitar", "keyboard", "synth", "strings", "brass", "woodwinds", "percussion", "fx",
                "vocals", "backing_vocals")
PART_LABELS = {"drums": "Drums", "bass": "Bass", "guitar": "Guitar", "keyboard": "Keys", "synth": "Synth",
               "strings": "Strings", "brass": "Brass", "woodwinds": "Woodwinds", "percussion": "Percussion",
               "fx": "FX", "vocals": "Vocals", "backing_vocals": "Backing Vocals"}
# drums, bass, vocals and guitar match ROLE_COLORS in js/stem_separate.js; keyboard follows its piano colour
PART_COLORS = {"drums": "#e05a54", "bass": "#56a6cf", "guitar": "#de9b52", "keyboard": "#8578de", "synth": "#a46ad8",
               "strings": "#c9a063", "brass": "#e3bd4a", "woodwinds": "#7bc96f", "percussion": "#e0825a",
               "fx": "#4fb3a9", "vocals": "#cf72b2", "backing_vocals": "#e39ac8"}


# ---------------------------------------------------------------- audio helpers

def _sf():
    import soundfile
    return soundfile


def _resample(y: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    """y is (frames, channels)."""
    if sr_in == sr_out or y.shape[0] == 0:
        return y
    from scipy.signal import resample_poly
    g = math.gcd(int(sr_in), int(sr_out))
    return resample_poly(y, int(sr_out) // g, int(sr_in) // g, axis=0).astype(np.float32)


def _stereo(y: np.ndarray) -> np.ndarray:
    if y.ndim == 1:
        y = y[:, None]
    if y.shape[1] == 1:
        return np.repeat(y, 2, axis=1)
    return y[:, :2]


def _read(path, start_s=0.0, length_s=None, sr=SR) -> np.ndarray:
    """Part of a file as float32 stereo at `sr` (frames, 2)."""
    sf = _sf()
    with sf.SoundFile(str(path)) as f:
        fsr = f.samplerate
        a = max(0, int(round(start_s * fsr)))
        f.seek(min(a, f.frames))
        n = -1 if length_s is None else max(0, int(round(length_s * fsr)))
        y = f.read(frames=n, dtype="float32", always_2d=True)
    return _resample(_stereo(y), fsr, sr)


def _read_source(s, start_s, length_s, sr=SR) -> np.ndarray:
    """A clip's audio as stereo. HypnoDAW keeps an imported stereo file as one mono file per channel
    ("song%L.wav", "song%R.wav"): a source lists them all in "paths" and they are put back together here."""
    paths = [x for x in (s.get("paths") or []) if x] or [s["path"]]
    if len(paths) == 1:
        return _read(paths[0], start_s, length_s, sr)
    chans = [_read(x, start_s, length_s, sr).mean(axis=1) for x in paths]
    n = min(c.shape[0] for c in chans)
    chans = [c[:n] for c in chans]
    if len(chans) == 2:
        return np.stack(chans, axis=1).astype(np.float32)
    mono = np.mean(np.stack(chans, axis=1), axis=1)
    return np.stack([mono, mono], axis=1).astype(np.float32)


def _fit(y: np.ndarray, n: int) -> np.ndarray:
    if y.shape[0] >= n:
        return y[:n]
    return np.concatenate([y, np.zeros((n - y.shape[0], y.shape[1]), dtype=y.dtype)])


def _write24(path: Path, y: np.ndarray, sr=SR) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _sf().write(str(path), np.clip(y, -1.0, 1.0), sr, subtype="PCM_24")
    return path


def build_context(sources, start_s, end_s, out_wav, sr=SR, normalize=True):
    """Sum the clips into one stereo float WAV covering [start_s, end_s] (at most 600 s); peak -1 dBFS unless silent.

    Each source: {"path", "paths" (optional, one file per channel), "position_s", "source_offset_s", "length_s",
    "gain_db", "muted"}."""
    start_s = float(start_s)
    end_s = min(float(end_s), start_s + MAX_REGION_S)
    if end_s <= start_s:
        raise ValueError("The end of the region must be after its start.")
    n = int(round((end_s - start_s) * sr))
    mix = np.zeros((n, 2), dtype=np.float32)
    for s in sources or []:
        if s.get("muted"):
            continue
        pos = float(s.get("position_s", 0.0))
        length = float(s.get("length_s", 0.0))
        off = float(s.get("source_offset_s", 0.0))
        t0, t1 = max(pos, start_s), min(pos + length, end_s)
        if t1 <= t0:
            continue
        y = _read_source(s, off + (t0 - pos), t1 - t0, sr)
        y = y * np.float32(10.0 ** (float(s.get("gain_db", 0.0)) / 20.0))
        a = int(round((t0 - start_s) * sr))
        y = y[: max(0, n - a)]
        mix[a:a + y.shape[0]] += y
    peak = float(np.max(np.abs(mix))) if n else 0.0
    if normalize and peak > 1e-9:
        mix *= np.float32(10.0 ** (-1.0 / 20.0) / peak)
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    _sf().write(str(out_wav), mix, sr, subtype="FLOAT")
    return out_wav


def _mono(y) -> np.ndarray:
    y = np.asarray(y, dtype=np.float64)
    return y.mean(axis=1) if y.ndim == 2 else y


def noise_score(y, sr) -> float:
    """Mean spectral flatness over up to 256 frames of 2048 samples (white noise ~0.5, a tone ~0)."""
    m = _mono(y)
    size = 2048
    if m.shape[0] < size:
        m = np.concatenate([m, np.zeros(size - m.shape[0])])
    nfr = (m.shape[0] - size) // size + 1
    starts = (np.arange(nfr) * size) if nfr <= 256 else np.linspace(0, m.shape[0] - size, 256).astype(int)
    win = np.hanning(size)
    vals = []
    for a in starts:
        p = np.abs(np.fft.rfft(m[a:a + size] * win)) ** 2
        if p.sum() < 1e-12:
            continue                      # silence says nothing about hiss
        p = p + 1e-20
        vals.append(float(np.exp(np.mean(np.log(p))) / np.mean(p)))
    return float(np.mean(vals)) if vals else 0.0


def copy_score(part, context, sr) -> float:
    """Absolute peak of the normalised cross-correlation of part and context, mono at 4 kHz, lags within +-50 ms."""
    def prep(y):
        m = _mono(y)
        if sr != 4000:
            g = math.gcd(int(sr), 4000)
            from scipy.signal import resample_poly
            m = resample_poly(m, 4000 // g, int(sr) // g)
        return m
    a, b = prep(part), prep(context)
    n = min(a.shape[0], b.shape[0])
    if n < 16:
        return 0.0
    a, b = a[:n], b[:n]
    na, nb = float(np.sqrt(np.sum(a * a))), float(np.sqrt(np.sum(b * b)))
    if na < 1e-9 or nb < 1e-9:
        return 0.0
    from scipy.signal import fftconvolve
    cc = fftconvolve(a, b[::-1], mode="full")      # index n-1 is lag 0
    lag = min(200, n - 1)
    seg = cc[n - 1 - lag:n + lag]
    return float(np.max(np.abs(seg)) / (na * nb))


# ---------------------------------------------------------------- ACE-Step client

def _models():
    from hypnomix.app import ai_models
    return ai_models


def _home() -> Path:
    return Path(os.environ.get("HYPNOMIX_HOME", "~/.hypnomix")).expanduser()


def _call(url, body=None, timeout=60):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    try:
        with loopback.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError("Could not reach the AI model (%s). Try again." % e) from e
    return raw


def _api(url, body=None):
    out = json.loads(_call(url, body).decode("utf-8"))
    if isinstance(out, dict) and out.get("code", 200) not in (200, None):
        raise RuntimeError("The AI model refused the request: %s" % (out.get("error") or out.get("code")))
    return out.get("data") if isinstance(out, dict) else out


def _release(base, body) -> str:
    data = _api(base + "/release_task", body)
    tid = (data or {}).get("task_id")
    if not tid:
        raise RuntimeError("The AI model did not start the job.")
    return tid


def _wait(base, tid, job_id, ai):
    """Poll /query_result until done. Returns the list of result items, or None when the job was cancelled."""
    t0 = time.time()
    while True:
        if ai.cancelled(job_id):
            return None
        data = _api(base + "/query_result", {"task_id_list": [tid]})
        entry = next((d for d in (data or []) if d.get("task_id") == tid), None) or ((data or [None])[0])
        status = (entry or {}).get("status", 0)
        if status == 1:
            res = entry.get("result")
            items = json.loads(res) if isinstance(res, str) else (res or [])
            return [i for i in items if isinstance(i, dict) and i.get("file") and i.get("status", 1) != 2]
        if status == 2:
            raise RuntimeError("The AI model could not make this part. Try again, or change the description.")
        if time.time() - t0 > TASK_TIMEOUT_S:
            raise RuntimeError("The AI model took too long. Try a shorter region.")
        ai.touch(MODEL_ID)
        time.sleep(POLL_S)
        if ai.cancelled(job_id):
            return None


def _download(base, item, dest: Path) -> Path:
    f = item["file"]
    url = f if "://" in f else base + (f if f.startswith("/") else "/" + f)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(_call(url, timeout=300))
    _drop_server_copy(url)
    return dest


def _server_audio_dir():
    try:
        return (_models().REGISTRY[MODEL_ID].install_dir() / ".cache" / "acestep" / "tmp" / "api_audio").resolve()
    except Exception:
        return None


def _drop_server_copy(url, max_age_s=3600.0):
    """acestep-api keeps every result under <install>/.cache/acestep/tmp/api_audio and never removes it. Once we have
    our copy, delete the server's, and anything there older than an hour (runs that were cancelled or failed)."""
    from urllib.parse import parse_qs, urlparse
    root = _server_audio_dir()
    if root is None or not root.is_dir():
        return
    for raw in parse_qs(urlparse(url).query).get("path", []):
        try:
            p = Path(raw).resolve()
            if p.parent == root and p.is_file():
                p.unlink()
        except OSError:
            pass
    now = time.time()
    for p in root.iterdir():
        try:
            if p.is_file() and now - p.stat().st_mtime > max_age_s:
                p.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------- shared bits

def _fail(msg):
    raise ValueError(msg)


def _check_region(p):
    try:
        s, e = float(p.get("start_s")), float(p.get("end_s"))
    except (TypeError, ValueError):
        _fail("Pick a start and an end for the region.")
    if not (e > s):
        _fail("The end of the region must be after its start.")
    if e - s > MAX_REGION_S:
        _fail("The region is longer than 10 minutes. Set a loop range of 10 minutes or less.")
    return s, e


def _check_count(p, least=2):
    say = "Choose %s or 4 variants." % ", ".join(str(n) for n in range(least, 4))
    try:
        c = int(p.get("count", 2))
    except (TypeError, ValueError):
        _fail(say)
    if not least <= c <= 4:
        _fail(say)
    return c


def _unique(folder: Path, stem: str) -> Path:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", stem).strip(" .") or "Part"      # a track may be called "Gtr: L/R"; a file on Windows may not
    p = folder / (stem + ".wav")
    k = 2
    while p.exists():
        p = folder / ("%s %d.wav" % (stem, k))
        k += 1
    return p


def _out_folder(p, job_id) -> Path:
    sd = p.get("session_dir")
    if sd:
        sd = Path(sd)
        return sd / "interchange" / sd.name / "audiofiles" / "AI Parts"
    return _home() / "ai" / "parts" / str(job_id)


def _work_folder(job_id) -> Path:
    # Must sit under the model server's temp folder (ai_models.work_root): acestep-api refuses any other
    # absolute src_audio_path.
    d = _home() / "ai" / "work" / str(job_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _seed_args(seed):
    if seed is None:
        return {"use_random_seed": True}
    return {"use_random_seed": False, "seed": int(seed)}


def _new_seed(rng):
    return rng.randint(1, 2 ** 31 - 1)


# ---------------------------------------------------------------- the two engines behind one adapter

class _PythonServer:
    """acestep-api, the Python install: jobs by /release_task and /query_result, results fetched by /v1/audio."""
    id = MODEL_ID
    dit_add, dit_redo = DIT_ADD, DIT_REDO
    max_s = MAX_REGION_S
    window_s = 0.0

    def __init__(self, ai):
        self.ai = ai

    def start(self, dit):
        self.base = self.ai.ensure_running(MODEL_ID, dit=dit).rstrip("/")

    def generate(self, req, n, seed, job_id, work, tag, tick=None):
        """n variants as [(audio, seed or None)], audio 48 kHz stereo; None when the job was cancelled."""
        tid = _release(self.base, dict(req, batch_size=n, **_seed_args(seed)))
        items = _wait(self.base, tid, job_id, self.ai)
        if items is None:
            return None
        out = []
        for k, it in enumerate(items[:n]):
            out.append((_read(_download(self.base, it, work / ("raw_%s_%d.wav" % (tag, k)))), None))
        return out


class _NativeServer:
    """ace-server (ace_native.py). Takes the same request as the Python server and says it in the program's own words."""
    id = NATIVE_ID

    def __init__(self, ai):
        from hypnomix.app import ace_native
        self.ai, self.an = ai, ace_native
        self.tier = ace_native.tier()
        self.max_s = min(MAX_REGION_S, float(self.tier["max_s"] or MAX_REGION_S))
        files = ace_native.SETS[ace_native.installed_set(ai.REGISTRY[NATIVE_ID].install_dir()) or "small"]
        self.dit_add, self.dit_redo = files["base"], files["turbo"]
        self.window_s = PART_WINDOW_S

    def start(self, dit):
        self.dit = dit                  # the server loads the file a request names, so one process serves both
        self.base = self.ai.ensure_running(NATIVE_ID).rstrip("/")

    def request(self, req):
        out = {"synth_model": self.dit, "task_type": req["task_type"], "caption": req.get("caption") or "",
               "lyrics": req.get("lyrics") or "[Instrumental]", "output_format": "wav32",
               "inference_steps": int(req["inference_steps"]), "timesignature": str(req.get("timesignature") or "4")}
        if req.get("bpm"):
            out["bpm"] = int(req["bpm"])
        if req.get("key_scale"):
            out["keyscale"] = str(req["key_scale"])
        if req.get("track_name"):
            out["track"] = req["track_name"]
        for k in ("guidance_scale", "repainting_start", "repainting_end", "duration", "audio_cover_strength"):
            if req.get(k) is not None:
                out[k] = float(req[k])
        return out

    def generate(self, req, n, seed, job_id, work, tag, tick=None):
        body = self.request(req)
        parts = {}
        if req.get("src_audio_path"):
            y, sr = _sf().read(str(req["src_audio_path"]), dtype="float32", always_2d=True)
            buf = io.BytesIO()
            _sf().write(buf, np.clip(y, -1.0, 1.0), sr, format="WAV", subtype="PCM_16")
            parts["audio"] = buf.getvalue()
        seed = random.randint(1, 2 ** 31 - 1 - n) if seed is None else int(seed)
        out, step = [], max(1, int(self.tier["batch"] or 1))
        while len(out) < n:
            k = min(step, n - len(out))
            done = len(out)
            wavs = self.an.run(self.base, dict(body, seed=seed + done, synth_batch_size=k), parts,
                               lambda: self.ai.cancelled(job_id), self.ai.log_path(NATIVE_ID),
                               progress=(lambda f: tick((done + f * k) / n)) if tick else None,
                               touch=lambda: self.ai.touch(NATIVE_ID), stop=lambda: self.ai.stop(NATIVE_ID),
                               timeout_s=TASK_TIMEOUT_S)
            if wavs is None:
                return None
            if not wavs:
                raise RuntimeError("The AI model did not return any variants. Try again.")
            for i, w in enumerate(wavs[:k]):
                y, sr = _sf().read(io.BytesIO(w), dtype="float32", always_2d=True)
                out.append((_resample(_stereo(y), sr, SR), seed + done + i))
            if len(wavs) < k:
                break
        return out


def _ace(ai):
    """The installed ACE-Step: the native engine first. With none installed, the Python one, whose start says so."""
    try:
        spec = ai.REGISTRY[NATIVE_ID]
        if spec.is_installed():
            # files without their program (another copy of the app fetched them): the Python engine, where there is one
            if spec.native.find_program() or not ai.REGISTRY[MODEL_ID].is_installed():
                return _NativeServer(ai)
    except (AttributeError, KeyError):
        pass
    return _PythonServer(ai)


def _native_only(ai):
    eng = _ace(ai)
    if eng.id != NATIVE_ID:
        _fail("This needs the native music model (ACE-Step 1.5 native). Download it in the AI Arranger first.")
    return eng


def _check_length(eng, length_s):
    if length_s > eng.max_s + 0.01:
        _fail("With this computer's memory the limit is %d seconds at a time. Pick a shorter range." % eng.max_s)


def _window(start_s, end_s, sources, least_s, most_s):
    """A longer stretch of song around the region, as far as the tracks have material: a model that hears two bars
    writes a worse part than one that hears twelve. The result is cut back to the region."""
    if end_s - start_s >= least_s:
        return start_s, end_s
    live = [s for s in sources or [] if not s.get("muted")]
    lo = min([float(s.get("position_s", 0.0)) for s in live] + [start_s])
    hi = max([float(s.get("position_s", 0.0)) + float(s.get("length_s", 0.0)) for s in live] + [end_s])
    want = min(least_s, most_s) - (end_s - start_s)
    before = min(want / 2.0, start_s - max(0.0, lo))
    after = min(want - before, hi - end_s)
    before = min(want - after, start_s - max(0.0, lo))
    return start_s - before, end_s + after


def _sound(y):
    """None, or why this cannot be used: broken numbers or silence."""
    if not np.isfinite(y).all():
        return "broken"
    return "silent" if y.size == 0 or float(np.max(np.abs(y))) < SILENT_PEAK else None


def _to_peak(y, peak=PEAK, only_down=False):
    top = float(np.max(np.abs(y))) if y.size else 0.0
    if top < 1e-9 or (only_down and top <= peak):
        return y
    return y * np.float32(peak / top)


def _loud_as(y, ref):
    """y at the loudness (RMS) of ref, but never over the peak limit."""
    a, b = float(np.sqrt(np.mean(np.square(y)))), float(np.sqrt(np.mean(np.square(ref)))) if ref.size else 0.0
    if a > 1e-6 and b > 1e-6:
        y = y * np.float32(b / a)
    return _to_peak(y, only_down=True)


NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_FLATS = {"DB": "C#", "EB": "D#", "GB": "F#", "AB": "G#", "BB": "A#", "CB": "B", "FB": "E"}


def _scale(key):
    """The seven pitch classes of a key such as "F# minor" (natural minor), or None."""
    m = re.match(r"^\s*([A-Ga-g])\s*([#b\u266f\u266d]?)\s*(.*)$", str(key or ""))
    if not m:
        return None
    name = (m.group(1) + m.group(2).replace("\u266f", "#").replace("\u266d", "b")).upper()
    name = _FLATS.get(name, {"E#": "F", "B#": "C"}.get(name, name))
    root = NOTE_NAMES.index(name)
    steps = (0, 2, 3, 5, 7, 8, 10) if m.group(3).strip().lower() in ("m", "min", "minor") else (0, 2, 4, 5, 7, 9, 11)
    return [(root + k) % 12 for k in steps]


def _pitches(y, sr):
    """How much each of the 12 notes sounds, C first: the spectral peaks from 55 to 2000 Hz, every moment weighing the
    same. None when nothing has a pitch."""
    from scipy.signal import resample_poly
    g = math.gcd(int(sr), 12000)
    m = resample_poly(_mono(y), 12000 // g, int(sr) // g)
    size = 8192
    if m.shape[0] < size:
        m = np.concatenate([m, np.zeros(size - m.shape[0])])
    f = np.fft.rfftfreq(size, 1.0 / 12000)
    lo, hi = np.searchsorted(f, 55.0), np.searchsorted(f, 2000.0)
    note = np.round(69 + 12 * np.log2(f[lo:hi] / 440.0)).astype(int) % 12
    win, total, frames = np.hanning(size), np.zeros(12), 0
    for a in range(0, m.shape[0] - size + 1, size // 2):
        p = np.abs(np.fft.rfft(m[a:a + size] * win))[lo - 1:hi + 1]
        mid = p[1:-1]
        mid = mid * ((mid > p[:-2]) & (mid >= p[2:]) & (mid > 0.05 * p.max()))
        if mid.sum() > 1e-6:
            v = np.bincount(note, weights=mid, minlength=12)
            total += v / v.sum()
            frames += 1
    return total / frames if frames else None


def key_rank(y, sr, key):
    """1: no other key's notes fit this sound better, 12: all others do. None without a key or a pitch."""
    scale = _scale(key)
    v = _pitches(y, sr) if scale else None
    if v is None:
        return None
    fits = [float(v[[(n + k) % 12 for n in scale]].sum()) for k in range(12)]
    return 1 + sum(1 for x in fits[1:] if x > fits[0] + 1e-9)


_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)      # Krumhansl and Kessler, 1982
_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)


def heard_key(y, sr):
    """The key this music seems to be in ("A major"), or None when that is not clear. It often names the relative key
    (A major for F# minor): the same seven notes."""
    v = _pitches(y, sr)
    if v is None or float(np.ptp(v)) < 1e-9:
        return None
    best, name = max((float(np.corrcoef(np.roll(prof, k), v)[0, 1]), "%s %s" % (NOTE_NAMES[k], mode))
                     for prof, mode in ((_MAJOR, "major"), (_MINOR, "minor")) for k in range(12))
    return name if best >= KEY_SURE else None


def low_share(y, sr) -> float:
    """The share of the energy under 120 Hz."""
    p = np.abs(np.fft.rfft(_mono(y))) ** 2
    t = float(p.sum())
    return float(p[:int(120.0 * len(_mono(y)) / sr) + 1].sum()) / t if t > 1e-12 else 0.0


def _misfit(y, part, key):
    """Why this part does not fit, as (reason, score), or None. Only for the native engine: 7 of 16 parts it made for
    the demo song were in another key, or a rumble in place of the instrument."""
    if part in HIGH_PARTS:
        low = low_share(y, SR)
        if low > LOW_LIMIT:
            return "rumble", round(low, 3)
    if part not in NOISE_EXEMPT:
        k = key_rank(y, SR, key)
        if k and k > KEY_RANK_LIMIT:
            return "key", k
    return None


# ---------------------------------------------------------------- runners

def _engine(p):
    e = p.get("engine")
    if e in (None, "ace-step"):
        return None
    if e == "lyria-4":
        from hypnomix.app import ai_lyria
        return ai_lyria
    _fail("Unknown AI engine.")


def _add_part(job, progress):
    p = dict(job.get("params") or {})
    eng = _engine(p)
    if eng:
        return eng.add_part(job, progress)
    part = p.get("part")
    if part not in PART_CLASSES:
        _fail("Pick one of the instruments: %s." % ", ".join(PART_LABELS[c] for c in PART_CLASSES))
    count = _check_count(p)
    start_s, end_s = _check_region(p)
    if not p.get("sources"):
        _fail("Tick at least one track for the model to hear.")
    ai = _models()
    lyrics = "[Instrumental]"
    if part in ("vocals", "backing_vocals") and str(p.get("lyrics") or "").strip():
        lyrics = str(p["lyrics"])
    return _lego(job, progress, p, ai, _ace(ai), part, count, start_s, end_s, str(p.get("caption") or ""), lyrics)


def _lego(job, progress, p, ai, eng, part, count, start_s, end_s, caption, lyrics="[Instrumental]"):
    """One new instrument that fits the ticked tracks (Add a part, and Make a part)."""
    job_id = job.get("id", "job")
    t_begin = time.time()
    _check_length(eng, end_s - start_s)
    work = _work_folder(job_id)
    n_out = int(round((end_s - start_s) * SR))
    w0, w1 = _window(start_s, end_s, p.get("sources"), eng.window_s, eng.max_s)
    off = int(round((start_s - w0) * SR))

    progress(0.02, "Preparing the tracks the model will hear")
    ctx_path = build_context(p.get("sources"), w0, w1, work / "context.wav")
    context = _fit(_read(ctx_path)[off:], n_out)
    if ai.cancelled(job_id):
        return {"cancelled": True, "variants": [], "dropped": [], "retries": 0}

    progress(0.08, "Starting the AI model (the first time takes a few minutes)")
    eng.start(eng.dit_add)

    native = eng.id == NATIVE_ID
    key = str(p.get("key") or "") or (heard_key(_read(ctx_path), SR) if native else None)
    req = {"task_type": "lego", "track_name": part, "lyrics": lyrics, "caption": caption,
           "src_audio_path": str(Path(ctx_path).resolve()), "inference_steps": 50, "guidance_scale": 7.0,
           "audio_format": "wav", "thinking": False}
    if p.get("bpm"):
        req["bpm"] = int(round(float(p["bpm"])))
    if key:
        req["key_scale"] = key
    if p.get("timesignature"):
        req["timesignature"] = str(p["timesignature"])
    rng = random.Random(p.get("seed"))
    exempt = part in NOISE_EXEMPT

    kept, dropped, spare = [], [], []
    retries = 0
    need = count
    seed = p.get("seed")
    rnd = 0
    while need > 0:
        at = 0.12 + 0.55 * min(rnd, 2) / 3.0
        label = "Generating %d variant%s" % (need, "" if need == 1 else "s") + ("" if rnd == 0 else " (retry %d)" % rnd)
        progress(at, label)
        got = eng.generate(req, need, seed, job_id, work, rnd,
                           tick=lambda f, _a=at: progress(_a + (0.7 - _a) * max(0.0, min(1.0, f)), label))
        if got is None:
            shutil.rmtree(work, ignore_errors=True)
            return {"cancelled": True, "variants": [], "dropped": dropped, "retries": retries}
        progress(0.7, "Checking the variants")
        for y, sd in got:
            y = _fit(y[off:], n_out)
            bad = _sound(y)
            if bad:
                dropped.append({"reason": bad, "score": 0.0})
                continue
            ns = noise_score(y, SR)
            cs = copy_score(y, context, SR)
            if not exempt and ns >= NOISE_LIMIT:
                dropped.append({"reason": "noise", "score": round(ns, 3)})
            elif cs > COPY_LIMIT:
                dropped.append({"reason": "copy", "score": round(cs, 3)})
            elif not native:
                kept.append((y, ns, cs, sd))
            else:
                bad = _misfit(y, part, key)
                (spare if bad else kept).append((_to_peak(y), ns, cs, sd) + ((bad,) if bad else ()))
        need = count - len(kept)
        if need > 0:
            if retries >= MAX_RETRIES:
                break
            retries += 1
            rnd += 1
            seed = _new_seed(rng)
    ai.touch(eng.id)
    # The key can be set wrong, and a low part can be meant: what did not fit still beats an empty hand.
    spare.sort(key=lambda v: v[4][0] == "rumble")
    unsure = [v[4][0] for v in spare[:count - len(kept)]]
    dropped += [{"reason": v[4][0], "score": v[4][1]} for v in spare[len(unsure):]]
    kept += [v[:4] for v in spare[:len(unsure)]]

    if not kept:
        why = ", ".join("%s %.2f" % (d["reason"], d["score"]) for d in dropped) or "none came back"
        raise RuntimeError("The model's variants did not pass the quality checks (%s). Try again or change the "
                           "description." % why)

    progress(0.9, "Saving the variants")
    folder = _out_folder(p, job_id)
    label = PART_LABELS[part]
    variants = []
    for i, (y, ns, cs, sd) in enumerate(kept, 1):
        name = "%s (AI %d)" % (label, i)
        f = _write24(_unique(folder, name), y)
        v = {"path": str(f), "name": name, "color": PART_COLORS[part], "position_s": start_s,
             "noise": round(ns, 3), "copy": round(cs, 3)}
        if sd is not None:
            v["seed"] = sd
        if i > len(kept) - len(unsure):
            v["unsure"] = unsure[i - len(kept) + len(unsure) - 1]
        variants.append(v)
    shutil.rmtree(work, ignore_errors=True)
    progress(1.0, "Done")
    return {"variants": variants, "dropped": dropped, "retries": retries, "model": eng.id, "dit": eng.dit_add,
            "key": key or None, "seconds": round(time.time() - t_begin, 1)}


def _redo_section(job, progress):
    p = dict(job.get("params") or {})
    eng = _engine(p)
    if eng:
        return eng.redo_section(job, progress)
    count = _check_count(p)
    start_s, end_s = _check_region(p)
    src = p.get("source")
    if not isinstance(src, dict) or not src.get("path"):
        _fail("Pick the track to redo.")
    job_id = job.get("id", "job")
    ai = _models()
    eng = _ace(ai)
    t_begin = time.time()
    length_s = end_s - start_s
    _check_length(eng, length_s)
    work = _work_folder(job_id)
    n_out = int(round(length_s * SR))

    margin = max(0.0, min(REDO_CONTEXT_S, (eng.max_s - length_s) / 2.0))
    ctx_start = max(0.0, start_s - margin)
    clip_end = float(src.get("position_s", 0.0)) + float(src.get("length_s", 0.0))
    ctx_end = max(end_s, min(end_s + margin, clip_end))
    progress(0.02, "Preparing the track")
    ctx_path = build_context([dict(src, muted=False)], ctx_start, ctx_end, work / "source.wav", normalize=False)
    if ai.cancelled(job_id):
        return {"cancelled": True, "variants": [], "dropped": [], "retries": 0}

    progress(0.08, "Starting the AI model (the first time takes a few minutes)")
    eng.start(eng.dit_redo)
    label = "Generating %d variants" % count
    progress(0.15, label)
    body = {"task_type": "repaint", "src_audio_path": str(Path(ctx_path).resolve()),
            "repainting_start": start_s - ctx_start, "repainting_end": end_s - ctx_start,
            "caption": str(p.get("caption") or ""), "lyrics": "[Instrumental]", "inference_steps": 8,
            "audio_format": "wav", "thinking": False}
    got = eng.generate(body, count, p.get("seed"), job_id, work, "redo", tick=lambda f: progress(0.15 + 0.65 * f, label))
    if got is None:
        shutil.rmtree(work, ignore_errors=True)
        return {"cancelled": True, "variants": [], "dropped": [], "retries": 0}
    if not got:
        raise RuntimeError("The AI model did not return any variants. Try again.")
    ai.touch(eng.id)

    progress(0.8, "Saving the variants")
    folder = _out_folder(p, job_id)
    track = str(p.get("track_name") or "Track")
    off = int(round((start_s - ctx_start) * SR))
    variants = []
    for i, (y, sd) in enumerate(got[:count], 1):
        y = _fit(y[off:], n_out)
        if not np.isfinite(y).all():
            raise RuntimeError("The AI model returned broken audio. Try again.")
        if eng.id == NATIVE_ID:
            y = _to_peak(y, only_down=True)
        name = "%s (redo %d)" % (track, i)
        f = _write24(_unique(folder, name), y)
        v = {"path": str(f), "name": name, "color": src.get("color") or "#56b986", "position_s": start_s,
             "noise": round(noise_score(y, SR), 3), "copy": None}
        if sd is not None:
            v["seed"] = sd
        variants.append(v)
    shutil.rmtree(work, ignore_errors=True)
    progress(1.0, "Done")
    return {"variants": variants, "dropped": [], "retries": 0, "model": eng.id, "dit": eng.dit_redo,
            "seconds": round(time.time() - t_begin, 1)}


MAKE_CLASSES = tuple(c for c in PART_CLASSES if c not in ("vocals", "backing_vocals"))      # singing needs words: Add a part


def _make_part(job, progress):
    """One instrument from words. It always comes from the base model's `lego` task, which was trained to play one
    instrument; the ticked tracks are what it plays along with, and with none ticked it hears silence."""
    p = dict(job.get("params") or {})
    part = p.get("part")
    if part not in MAKE_CLASSES:
        _fail("Pick one of the instruments: %s." % ", ".join(PART_LABELS[c] for c in MAKE_CLASSES))
    words = " ".join(str(p.get("caption") or "").split())
    if not words:
        _fail("Describe the part in a few words.")
    count = _check_count(p, 1)
    start_s, end_s = _check_region(p)
    ai = _models()
    return _lego(job, progress, p, ai, _native_only(ai), part, count, start_s, end_s, words)


# "How far from the original", in the order the person sees it. cover-nofsq gives the model the clip itself for a share of
# its eight steps (audio_cover_strength) and lets it finish alone; cover gives it only a rough sketch, all the way. Measured
# on the demo song's mix and its arpeggio, chroma likeness to the original: 0.94 and 0.99, 0.84 and 0.99, 0.79 and 0.90,
# 0.67 and 0.38. With all eight steps the clip itself came back (0.99), so that is not offered.
REMIX_STRENGTHS = {
    "closest": {"label": "Closest", "task_type": "cover-nofsq", "audio_cover_strength": 0.75},
    "close": {"label": "Close", "task_type": "cover-nofsq", "audio_cover_strength": 0.63},
    "free": {"label": "Free", "task_type": "cover-nofsq", "audio_cover_strength": 0.5},
    "freest": {"label": "Freest", "task_type": "cover", "audio_cover_strength": 1.0},
}
REMIX_COLOR = "#c77dd8"


def _remix_clip(job, progress):
    p = dict(job.get("params") or {})
    words = " ".join(str(p.get("caption") or "").split())
    if not words:
        _fail("Describe the new style in a few words.")
    strength = p.get("strength") or "free"
    if strength not in REMIX_STRENGTHS:
        _fail("Choose how close the remix stays: %s." % ", ".join(v["label"].lower() for v in REMIX_STRENGTHS.values()))
    how = {k: v for k, v in REMIX_STRENGTHS[strength].items() if k != "label"}
    count = _check_count(p, 1)
    start_s, end_s = _check_region(p)
    if not p.get("sources"):
        _fail("Select a clip, or tick the tracks to remix.")
    ai = _models()
    eng = _native_only(ai)
    _check_length(eng, end_s - start_s)
    job_id = job.get("id", "job")
    t_begin = time.time()
    work = _work_folder(job_id)
    n_out = int(round((end_s - start_s) * SR))
    # A few seconds more on both sides, where there is any: the model likes to fade in and out at its edges.
    w0, w1 = _window(start_s, end_s, p["sources"], min(end_s - start_s + 2 * REMIX_MARGIN_S, eng.max_s), eng.max_s)
    off = int(round((start_s - w0) * SR))

    progress(0.02, "Preparing the clip")
    src_path = build_context(p["sources"], w0, w1, work / "source.wav")
    level = _fit(_read(build_context(p["sources"], start_s, end_s, work / "level.wav", normalize=False)), n_out)
    if _sound(level):
        _fail("There is no sound in this range. Pick a range where the clip plays.")
    if ai.cancelled(job_id):
        return {"cancelled": True, "variants": [], "dropped": [], "retries": 0}
    progress(0.08, "Starting the AI model (the first time takes a few minutes)")
    eng.start(eng.dit_redo)
    label = "Generating %d variant%s" % (count, "" if count == 1 else "s")
    progress(0.12, label)
    req = dict(how, caption=words, lyrics=str(p.get("lyrics") or "").strip() or "[Instrumental]",
               src_audio_path=str(Path(src_path).resolve()), inference_steps=8)
    key = str(p.get("key") or "") or heard_key(_read(src_path), SR)
    if p.get("bpm"):
        req["bpm"] = int(round(float(p["bpm"])))
    if key:
        req["key_scale"] = key
    if p.get("timesignature"):
        req["timesignature"] = str(p["timesignature"])
    got = eng.generate(req, count, p.get("seed"), job_id, work, "remix", tick=lambda f: progress(0.12 + 0.7 * f, label))
    if got is None:
        return {"cancelled": True, "variants": [], "dropped": [], "retries": 0}
    ai.touch(eng.id)

    progress(0.85, "Saving the variants")
    folder = _out_folder(p, job_id)
    name0 = " ".join(str(p.get("track_name") or "Clip").split())[:60] or "Clip"
    variants, dropped = [], []
    for y, sd in got:
        y = _fit(y[off:], n_out)
        bad = _sound(y)
        if bad:
            dropped.append({"reason": bad, "score": 0.0})
            continue
        name = "%s (remix %d)" % (name0, len(variants) + 1)
        f = _write24(_unique(folder, name), _loud_as(y, level))
        variants.append({"path": str(f), "name": name, "color": REMIX_COLOR, "position_s": start_s,
                         "noise": round(noise_score(y, SR), 3), "copy": round(copy_score(y, level, SR), 3), "seed": sd})
    if not variants:
        raise RuntimeError("The model returned nothing that can be used. Try again, or another description.")
    progress(1.0, "Done")
    return {"variants": variants, "dropped": dropped, "retries": 0, "model": eng.id, "dit": eng.dit_redo,
            "strength": strength, "key": key or None, "seconds": round(time.time() - t_begin, 1)}


def _cleaning(fn):
    """Run a job and always remove its scratch folder (context mixes and raw downloads can be hundreds of MB),
    also when the model fails or the job is cancelled."""
    def run(job, progress):
        try:
            return fn(job, progress)
        finally:
            shutil.rmtree(_home() / "ai" / "work" / str(job.get("id", "job")), ignore_errors=True)
    run.__name__ = fn.__name__.lstrip("_")
    return run


add_part = _cleaning(_add_part)
redo_section = _cleaning(_redo_section)
make_part = _cleaning(_make_part)
remix_clip = _cleaning(_remix_clip)
RUNNERS = {"add_part": add_part, "redo_section": redo_section, "make_part": make_part, "remix_clip": remix_clip}


def register():
    ai = _models()
    for kind, fn in RUNNERS.items():
        ai.register_runner(kind, fn)
    if hasattr(ai, "resume"):
        ai.resume()        # jobs that were waiting when the app last closed
