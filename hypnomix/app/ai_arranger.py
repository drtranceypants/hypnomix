"""AI Arranger, the musical part: builds the context mix, asks ACE-Step 1.5 for parts, screens and saves them.

Four job runners are registered with the model manager (hypnomix.app.ai_models, imported lazily so this file stands alone):

    add_part      a new instrument part that fits the ticked tracks, 2 to 4 variants (the `lego` task, Python engine)
    redo_section  the `repaint` task: one range of one track rewritten, 2 to 4 variants
    make_part     one instrument from words, a number of bars long, 1 to 4 variants (native engine; off, ace_native.PARTS)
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
MAX_RETRIES = 2
POLL_S = 2.0
TASK_TIMEOUT_S = 3600.0
NOISE_EXEMPT = ("drums", "percussion", "fx")
SILENT_PEAK = 0.003               # -50 dBFS: nothing a person would call a part
PEAK = 10 ** (-1.0 / 20.0)        # results are saved with 1 dB to spare
SHAVE_DB = 6.0                    # a remix that must get louder may lose this much of its highest hits
REMIX_MARGIN_S = 4.0
REMIX_ROUNDS = 2                  # a remix that is silent where the clip plays is made once more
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
        self.dit_redo = files["turbo"]

    def start(self, dit):
        self.dit = dit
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


def _part_engine(ai, part):
    """Who plays a new part. The native engine only while its parts are switched on (ace_native.PARTS), and never singing:
    that takes the makers' base model, which only the Python install has."""
    from hypnomix.app import ace_native
    return _native_if(ai, ace_native.PARTS and part in MAKE_CLASSES, ace_native.NO_PARTS)


def _redo_engine(ai):
    """Who redoes a section: the native engine only while that is switched on (ace_native.REDO)."""
    from hypnomix.app import ace_native
    return _native_if(ai, ace_native.REDO, ace_native.NO_REDO)


def _native_if(ai, ok, why):
    """The installed engine, but the native one only when it may do this; otherwise the Python one, or "why" as the answer."""
    eng = _ace(ai)
    if eng.id != NATIVE_ID or ok:
        return eng
    if not ai.REGISTRY[MODEL_ID].is_installed():
        _fail(why)
    return _PythonServer(ai)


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
    """y at the loudness (RMS) of ref, but never over the peak limit. A few drum hits do not hold the rest down: a limiter
    takes up to SHAVE_DB off them, and only what is left over turns the whole remix down."""
    a, b = float(np.sqrt(np.mean(np.square(y)))), float(np.sqrt(np.mean(np.square(ref)))) if ref.size else 0.0
    if a > 1e-6 and b > 1e-6:
        y = y * np.float32(b / a)
    if y.size and float(np.max(np.abs(y))) > PEAK:
        from hypnomix.core import dsp
        y = dsp.limit(_to_peak(y, PEAK * 10 ** (SHAVE_DB / 20.0), only_down=True), SR, 20 * math.log10(PEAK))[0].astype(np.float32)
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


_USUAL = {"major": {"A#": "Bb", "D#": "Eb", "G#": "Ab", "C#": "Db"}, "minor": {"A#": "Bb", "D#": "Eb"}}


def _say_key(key):
    """A key as musicians write it, which is how the model learned it: told "A# major" it played in another key."""
    notes = _scale(key)
    if not notes:
        return str(key or "")
    mode, root = "minor" if (notes[2] - notes[0]) % 12 == 3 else "major", NOTE_NAMES[notes[0]]
    return "%s %s" % (_USUAL[mode].get(root, root), mode)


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


def _misfit(y, part):
    """The Python engine hears the song, and often plays the song's drums back: the asked-for instrument's share when it
    is too small, else None."""
    from hypnomix.app import ai_judge as J
    if part not in MAKE_CLASSES or part == "fx":
        return None
    mine = J.share_of(y, part)
    return round(mine, 3) if mine < J.ENOUGH.get(part, J.ENOUGH_OTHER) else None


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
    ace = _part_engine(ai, part)
    words = " ".join(str(p.get("caption") or "").split())
    if ace.id == NATIVE_ID:
        return _guided(job, progress, p, ai, ace, part, count, start_s, end_s, words)
    return _lego(job, progress, p, ai, ace, part, count, start_s, end_s, str(p.get("caption") or ""), lyrics)


def _lego(job, progress, p, ai, eng, part, count, start_s, end_s, caption, lyrics="[Instrumental]"):
    """Add a part as the model's makers meant it: the base model hears the ticked tracks and plays one more (Python engine)."""
    job_id = job.get("id", "job")
    t_begin = time.time()
    _check_length(eng, end_s - start_s)
    work = _work_folder(job_id)
    n_out = int(round((end_s - start_s) * SR))

    progress(0.02, "Preparing the tracks the model will hear")
    ctx_path = build_context(p.get("sources"), start_s, end_s, work / "context.wav")
    context = _fit(_read(ctx_path), n_out)
    if ai.cancelled(job_id):
        return {"cancelled": True, "variants": [], "dropped": [], "retries": 0}

    progress(0.08, "Starting the AI model (the first time takes a few minutes)")
    eng.start(eng.dit_add)

    key = str(p.get("key") or "")
    req = {"task_type": "lego", "track_name": part, "lyrics": lyrics, "caption": caption,
           "src_audio_path": str(Path(ctx_path).resolve()), "inference_steps": 50, "guidance_scale": 7.0,
           "audio_format": "wav", "thinking": False}
    if p.get("bpm"):
        req["bpm"] = int(round(float(p["bpm"])))
    if key:
        req["key_scale"] = _say_key(key)
    if p.get("timesignature"):
        req["timesignature"] = str(p["timesignature"])
    rng = random.Random(p.get("seed"))
    exempt = part in NOISE_EXEMPT

    kept, dropped = [], []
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
            y = _fit(y, n_out)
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
            else:
                share = _misfit(y, part)
                if share is not None:
                    dropped.append({"reason": "instrument", "score": share})
                else:
                    kept.append((y, ns, cs, sd))
        need = count - len(kept)
        if need > 0:
            if retries >= MAX_RETRIES:
                break
            retries += 1
            rnd += 1
            seed = _new_seed(rng)
    ai.touch(eng.id)

    if not kept and any(d["reason"] == "instrument" for d in dropped):
        raise RuntimeError("Couldn't make a good %s part this time: %d takes, and most had other instruments in them. Try "
                           "again, or tick fewer tracks." % (PART_LABELS[part].lower(), len(dropped)))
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
    eng = _redo_engine(ai)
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


# What the model is told about each instrument. "Isolated" and "unaccompanied" matter: these words are all it knows of the
# task. Naming what must not be there ("no drums") worked less well.
_ALONE = ", unaccompanied, dry studio recording"
SOLO = {k: v + _ALONE for k, v in {
    "drums": "solo drum kit, isolated drum stem", "bass": "solo electric bass guitar, isolated bass stem",
    "guitar": "solo guitar, isolated guitar stem", "keyboard": "solo piano and keys, isolated keyboard stem",
    "synth": "solo synthesizer, isolated synth stem", "strings": "solo string section, isolated strings stem",
    "brass": "solo brass section, isolated horns stem", "woodwinds": "solo woodwind, isolated woodwind stem",
    "percussion": "solo shaker and hand percussion, isolated percussion stem", "fx": "riser and impact, isolated sound effect"}.items()}
# The model starts from the written part for half of its eight steps and finishes alone (cover-nofsq). With more it only
# repeats the simple sounds of that part, with less it leaves the beat. Its own `cover` task was tried too: it reads the
# part as a sketch, five times a second, and a fast song lost its beat in four of five takes.
PART_STRENGTH = 0.5
# Three and two steps in turn for a guitar: with four, half of them still sounded like the plain strings of the guide.
GUITAR_STRENGTHS = (0.38, 0.25)
PART_MARGIN_S = 4.0               # it plays this much more on both sides: it likes to fade in and out at its edges
PART_LEAST_S = 16.0               # and at least this long in all, for a two-bar part too
PART_LIMIT_S = 110.0              # no new round that would end later than this after the start of the job
PART_ROUNDS = 2                   # but never fewer than this many rounds, however slow the computer
UNDER_DB = 1.5                    # a new part sits this much under the song's own tracks
ALONE_DB = -20.0                  # and at this level (RMS) where there is no other track
TRY_NEXT = {"instrument": "Name the instrument and little else (\"warm electric bass\"), or try a shorter range.",
            "beat": "Check that the song's tempo and bar lines are right, or ask for a simpler part.",
            "key": "Set the song's key, or ask for a simpler part.",
            "gap": "Ask for a part that plays all the way through, or pick a shorter range."}


def _level_of(y):
    """The RMS of the parts of y that sound, or 0."""
    k = SR // 20
    n = y.shape[0] // k
    if not n:
        return 0.0
    e = np.square(y[:n * k]).reshape(n, -1).mean(axis=1)
    top = float(e.max())
    return float(np.sqrt(e[e > 0.001 * top].mean())) if top > 1e-10 else 0.0


def _track_level(sources, start_s, end_s, work):
    """How loud the song's own tracks are between start_s and end_s (the middle one of them, as heard at the fader)."""
    found = []
    for i, src in enumerate([x for x in sources or [] if not x.get("muted")][:24]):
        y = _read(build_context([src], start_s, end_s, work / ("track_%d.wav" % i), normalize=False))
        v = _level_of(y) * 10.0 ** (float(src.get("track_db") or 0.0) / 20.0)
        if v > 1e-3:
            found.append(v)
    return float(np.median(found)) if found else None


def _guided(job, progress, p, ai, eng, part, count, start_s, end_s, words):
    """One new instrument that fits the ticked tracks (Make a part, and Add a part but for singing; native engine).

    The app writes what to play from the song's chords, beat and feel (ai_guide), the fast model turns that into the
    instrument, and every take is checked (ai_judge) before anybody hears it. The song's audio never goes to the model:
    given it, the model played the song's own instruments back."""
    from hypnomix.app import ai_guide as G, ai_judge as J
    job_id = job.get("id", "job")
    t0 = time.time()
    _check_length(eng, end_s - start_s)
    work = _work_folder(job_id)
    n_out = int(round((end_s - start_s) * SR))
    margin = max(PART_MARGIN_S, (PART_LEAST_S - (end_s - start_s)) / 2.0)
    margin = max(0.0, min(margin, (eng.max_s - (end_s - start_s)) / 2.0))
    w0, n_all = start_s - margin, int(round((end_s - start_s + 2 * margin) * SR))
    off = int(round(margin * SR))

    progress(0.02, "Listening to the song")
    beats = p.get("beats") if isinstance(p.get("beats"), dict) else {}
    try:
        meter = float(p.get("bar_beats") or p.get("timesignature") or 4)
    except ValueError:
        meter = 4.0
    grid = G.Grid(p.get("bpm"), meter, beats.get("first") or 0, beats.get("times"))
    # what surrounds a short range is heard too: chords, key and feel are clearer from half a minute than from two bars
    h0, h1 = _window(max(0.0, start_s - margin), end_s + margin, p.get("sources"), PART_WINDOW_S * 2, MAX_REGION_S)
    song = _read(build_context(p.get("sources"), h0, h1, work / "song.wav"))
    heard = _sound(song) is None
    key = str(p.get("key") or "") or (G.key_of(song, h0, grid) if heard else None)
    harmony = G.chords(song, h0, grid, key) if heard else G.plain(key, 0, 1)
    if not heard:
        lo = math.floor(grid.beat(w0) / meter * 2) - 1
        harmony = G.plain(key, lo, lo + math.ceil(n_all / SR * grid.bpm / 60.0 / meter * 2) + 3)
    sits = G.pocket(song, h0, grid)[0] if heard else {}
    level = _track_level(p.get("sources"), start_s, end_s, work)
    if ai.cancelled(job_id):
        return {"cancelled": True, "variants": [], "dropped": [], "retries": 0}

    progress(0.08, "Starting the AI model (the first time takes a few minutes)")
    eng.start(eng.dit_redo)
    label = PART_LABELS[part]
    req = {"task_type": "cover-nofsq", "audio_cover_strength": PART_STRENGTH,
           "caption": SOLO[part] + (", " + words if words else ""),
           "lyrics": "[Instrumental]", "inference_steps": 8, "bpm": int(round(grid.bpm)),
           "timesignature": str(p.get("timesignature") or "4")}
    if key and part not in NOISE_EXEMPT:
        req["key_scale"] = _say_key(key)
    rng = random.Random(p.get("seed"))
    good, dropped, rnd, each = [], [], 0, 0.0
    while len(good) < count:
        used = time.time() - t0
        if rnd >= PART_ROUNDS and used + each > PART_LIMIT_S:
            break
        t_round = time.time()
        at = 0.12 + 0.75 * min(1.0, max(len(good) / count, used / PART_LIMIT_S))
        say = "Playing %s" % label.lower() + ("" if not rnd else " again: %d of %d good so far" % (len(good), count))
        progress(at, say)
        notes = G.write(part, words, w0, w0 + n_all / SR, grid, harmony, sits, rng)
        guide = G.play(part, notes, w0, n_all, words)
        src = work / ("guide_%d.wav" % rnd)
        _sf().write(str(src), guide, SR, subtype="FLOAT")
        if part == "guitar":
            req["audio_cover_strength"] = GUITAR_STRENGTHS[rnd % 2]
        got = eng.generate(dict(req, src_audio_path=str(src.resolve())), 2, _new_seed(rng), job_id, work, rnd,
                           tick=lambda f, _a=at: progress(min(0.9, _a + 0.12 * max(0.0, min(1.0, f))), say))
        if got is None:
            return {"cancelled": True, "variants": [], "dropped": dropped, "retries": rnd}
        progress(min(0.9, at + 0.12), "Checking what came back")
        for y, sd in got:
            y = _fit(y, n_all)
            r = J.check(y[off:off + n_out], part, guide[off:off + n_out], key)
            if r["why"]:
                dropped.append({"reason": r["why"], "score": r["instrument"] if r["why"] == "instrument" else
                                r["beat"] if r["why"] == "beat" else r["key"] if r["why"] == "key" else r["gap_s"]})
                continue
            late = int(round(r["late_s"] * SR))
            y = _fit(y[max(0, off + late):], n_out)
            good.append((r["score"], y, sd, r))
        rnd += 1
        each = max(each, time.time() - t_round)
    ai.touch(eng.id)
    if not good:
        why = max(TRY_NEXT, key=lambda k: sum(d["reason"] == k for d in dropped))
        raise RuntimeError("Couldn't make a good %s part this time: %d takes, and none passed the check (%s). %s" % (
            label.lower(), len(dropped), J.WHY[why], TRY_NEXT[why]))

    progress(0.93, "Saving the part" if len(good) == 1 else "Saving the variants")
    folder = _out_folder(p, job_id)
    want = (level or 10.0 ** (ALONE_DB / 20.0)) * (10.0 ** (-UNDER_DB / 20.0) if level else 1.0)
    variants = []
    good.sort(key=lambda v: -v[0])
    for i, (_, y, sd, r) in enumerate(good[:count], 1):
        have = _level_of(y)
        y = _to_peak(y * np.float32(want / have) if have > 1e-6 else y, only_down=True)
        fade = min(int(0.005 * SR), n_out // 4)
        y[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)[:, None]
        y[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]
        name = "%s (AI %d)" % (label, i)
        f = _write24(_unique(folder, name), y)
        variants.append({"path": str(f), "name": name, "color": PART_COLORS[part], "position_s": start_s, "noise": round(noise_score(y, SR), 3),
                         "copy": None, "seed": sd, "check": {k: r[k] for k in ("instrument", "beat", "key")}})
    progress(1.0, "Done")
    return {"variants": variants, "dropped": dropped, "retries": rnd - 1, "wanted": count, "model": eng.id, "dit": eng.dit_redo,
            "key": key or None, "seconds": round(time.time() - t0, 1)}


def _make_part(job, progress):
    """One instrument from words, a number of bars long."""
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
    from hypnomix.app import ace_native
    if not ace_native.PARTS:
        _fail(ace_native.NO_PARTS)
    return _guided(job, progress, p, ai, _native_only(ai), part, count, start_s, end_s, words)


# "How far from the original", in the order the person sees it. cover-nofsq gives the model the clip itself for a share of
# its eight steps (audio_cover_strength) and lets it finish alone; cover gives it only a rough sketch, all the way.
# Measured on six clips (likeness to the original, 1 = the same; notes, hits): 0.91 and 0.89, 0.71 and 0.69, 0.27 and
# 0.49. Every step between was measured too (docs/plans/ai-arranger.md): four steps could not be told apart, three can.
REMIX_STRENGTHS = {
    "close": {"label": "Close", "task_type": "cover-nofsq", "audio_cover_strength": 0.75},
    "free": {"label": "Free", "task_type": "cover-nofsq", "audio_cover_strength": 0.5},
    "freest": {"label": "Freest", "task_type": "cover", "audio_cover_strength": 1.0},
}
REMIX_COLOR = "#c77dd8"
REST_S, RING_S = 1.0, 0.4        # a rest this long in the clip stays a rest at Close and Free; what rang out before it gets RING_S


def _go_round(src_path, start_s, end_s, w0, w1, most_s):
    """Where a clip has nothing before or after it, its own end and beginning go there, as if it was looped. The model
    fades out at the end of what it gets, and that part is cut off again. Returns the seconds before start_s."""
    y = _read(src_path)
    room = max(0.0, most_s - (w1 - w0))
    before = min(max(0.0, REMIX_MARGIN_S - (start_s - w0)), room / 2.0, end_s - start_s)
    after = min(max(0.0, REMIX_MARGIN_S - (w1 - end_s)), room / 2.0, end_s - start_s)
    a, b = int(round((start_s - w0) * SR)), int(round((end_s - w0) * SR))
    clip = y[a:b]
    if before or after:
        y = np.concatenate([clip[len(clip) - int(before * SR):] if before else clip[:0], y, clip[:int(after * SR)]])
        _sf().write(str(src_path), y, SR, subtype="FLOAT")
    return start_s - w0 + before


def _rests(y):
    """A gain for every sample of y: 0 where nothing plays for REST_S or longer, 1 elsewhere, with short ramps. What rang
    out may ring out (RING_S), and a note may begin a little early."""
    k = SR // 50
    n = y.shape[0] // k
    g = np.ones(y.shape[0], dtype=np.float32)
    if not n:
        return g
    e = np.square(y[:n * k]).reshape(n, -1).mean(axis=1)
    still = np.concatenate([[0], (e < 1e-6 * float(e.max())).astype(int), [0]])
    turns = np.flatnonzero(np.diff(still))
    for a, b in zip(turns[::2], turns[1::2]):
        if (b - a) * k < REST_S * SR:
            continue
        i = int(a * k + RING_S * SR) if a else 0
        j = int(b * k - 0.03 * SR) if b < n else y.shape[0]
        g[i:j] = 0.0
        if a:
            m = int(RING_S * SR)
            g[i - m:i] = np.linspace(1.0, 0.0, m, dtype=np.float32) ** 2
        if b < n:
            m = int(0.01 * SR)
            g[j:j + m] = np.linspace(0.0, 1.0, m, dtype=np.float32)
    return g


def _remix_clip(job, progress):
    from hypnomix.app import ai_guide as G, ai_judge as J
    p = dict(job.get("params") or {})
    words = " ".join(str(p.get("caption") or "").split())
    if not words:
        _fail("Describe the new style in a few words.")
    strength = p.get("strength") or "close"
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

    progress(0.02, "Preparing the clip")
    src_path = build_context(p["sources"], w0, w1, work / "source.wav")
    off = int(round(_go_round(src_path, start_s, end_s, w0, w1, eng.max_s) * SR))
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
    key = str(p.get("key") or "") or G.key_of(_read(src_path), start_s - off / SR, G.Grid(p.get("bpm")))
    if p.get("bpm"):
        req["bpm"] = int(round(float(p["bpm"])))
    if key:
        req["key_scale"] = _say_key(key)
    if p.get("timesignature"):
        req["timesignature"] = str(p["timesignature"])
    rng, folder = random.Random(p.get("seed")), _out_folder(p, job_id)
    name0 = " ".join(str(p.get("track_name") or "Clip").split())[:60] or "Clip"
    keep = _rests(level)
    plays = keep > 0.0
    rests = J.longest_gap(level[plays])
    variants, dropped, rnd, number = [], [], 0, 0
    while len(variants) < count and rnd < REMIX_ROUNDS:
        at, say = 0.12 + 0.4 * rnd, label + (" again" if rnd else "")
        got = eng.generate(req, count - len(variants), p.get("seed") if not rnd else _new_seed(rng), job_id, work, "remix%d" % rnd,
                           tick=lambda f, _a=at: progress(_a + 0.36 * f, say))
        if got is None:
            return {"cancelled": True, "variants": [], "dropped": [], "retries": rnd}
        for y, sd in got:
            y = _fit(y[off:], n_out)
            if strength != "freest" and _sound(y) != "broken":       # the model likes to fill a rest; only new music may
                y = y * keep[:, None]
            gap = J.longest_gap(y[plays]) - rests if _sound(y) is None else 0.0
            bad = _sound(y) or ("gap" if gap > J.GAP_S else None)
            if bad:                                                 # silent where the clip itself plays
                dropped.append({"reason": bad, "score": round(gap, 2)})
                continue
            while True:                                             # the second remix of a clip is "remix 2", also another day
                number += 1
                name = "%s (remix %d)" % (name0, number)
                f = _unique(folder, name)
                if not re.search(r"\(remix \d+\) \d+$", f.stem):
                    break
            _write24(f, _loud_as(y, level))
            variants.append({"path": str(f), "name": name, "color": REMIX_COLOR, "position_s": start_s,
                             "noise": round(noise_score(y, SR), 3), "copy": round(copy_score(y, level, SR), 3), "seed": sd})
        rnd += 1
    ai.touch(eng.id)
    if not variants:
        raise RuntimeError("The model returned nothing that can be used. Try again, or another description.")
    progress(1.0, "Done")
    return {"variants": variants, "dropped": dropped, "retries": rnd - 1, "wanted": count, "model": eng.id, "dit": eng.dit_redo,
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
