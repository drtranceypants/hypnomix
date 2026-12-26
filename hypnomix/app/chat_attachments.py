"""Audio file drag-and-drop and attachment handling for the unified chat component (2.3.0).

Copies dropped, pasted, or picked audio files into the song's work folder (`assistant/attachments/`),
never moving or modifying the original files. Computes waveform peaks and runs fast local-only
analysis (loudness, true peak, key) in the background, updating the `file` card in place.

Privacy contract:
- Local analysis only; no dropped audio leaves the computer during upload, analysis, or chat turns.
- Cloud Listener sending is ONLY allowed when a Listener is configured and the person explicitly
  confirms. The send itself is `chat.listen_tool` (its own card names the file, the service and the
  cost), and the card says "sent to Listener" only after that tool reports a real listen.
- The chat model receives only filenames and measured numbers, never audio bytes.
- `critique` stays blocked in `chat.FORBIDDEN`.
"""
from __future__ import annotations

import json
import math
import mimetypes
import os
import re
import secrets
import shutil
import threading
import time
import wave
from pathlib import Path

import numpy as np

from hypnomix.core import atomic, audio_convert as AC, dsp

AUDIO_EXTS = frozenset({
    ".wav", ".wave", ".bwf", ".aif", ".aiff", ".aifc",
    ".flac", ".mp3", ".m4a", ".ogg", ".oga", ".aac", ".opus", ".caf", ".w64",
})
SET_EXTS = frozenset({".als", ".rpp", ".ardour"})
VIDEO_EXTS = frozenset({".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"})
DRM_EXTS = frozenset({".m4p", ".aa", ".aax"})

PRIMARY_FORMATS_TEXT = ".wav, .aiff, .flac, .mp3, .m4a, .ogg"
MAX_DURATION_S = 3600.0        # 60 minutes per dropped audio file
MAX_UPLOAD_BYTES = 1 << 30     # 1 GB max per dropped file
PEAK_BINS = 96
# One drop of files or folders: past any of these nothing is copied and the person is told which limit it was
MAX_DROP_FILES = 100           # audio, set and video files together
MAX_DROP_BYTES = 8 << 30       # 8 GB in total
MAX_WALK_ENTRIES = 20000       # names looked at inside dropped folders
MAX_WALK_SECONDS = 10.0        # a slow or sleeping drive must not hold the request
AUDIO_CHUNK = 256 * 1024       # bytes per write when a stored copy is played

_DRM_BOX_TOKENS = (b"drms", b"sinf", b"schm", b"enca", b"encv")
_ASF_DRM_GUID = bytes.fromhex("fbb3112223bdd211b4b700a0c955fc6e")
_WIN_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL"} | {f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10)})
_SAFE_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
_LOCK = threading.RLock()

_KEYS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_MAJ_PROF = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88], dtype=np.float64)
_MIN_PROF = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17], dtype=np.float64)

ACTION_LABELS = {
    "songs": "Add to my songs",
    "reference": "Use as reference",
    "import": "Import as track",
    "sampler": "Make sampler",
    "scan": "Scan / review",
    "remix": "Use in remix",
    "listen": "Send to Listener",
}


def _chat():
    from hypnomix.app import chat
    return chat


def _server():
    from hypnomix.app import server
    return server


def attachments_root() -> Path:
    """Canonical folder for chat attachment copies inside the work folder."""
    p = _server().work() / "assistant" / "attachments"
    p.mkdir(parents=True, exist_ok=True)
    return p


def manifest_path() -> Path:
    return attachments_root() / "manifest.json"


def references_path() -> Path:
    return attachments_root() / "references.json"


def _song_slug(song: str = "") -> str:
    raw = str(song or "").strip()
    if not raw:
        try:
            raw = _chat()._current_project_name() or ""
        except Exception:
            raw = ""
    s = _SAFE_RE.sub("-", raw).strip(" .")[:64] or "song"
    if s.split(".", 1)[0].upper() in _WIN_RESERVED:
        s = f"song-{s}"
    return s


def safe_filename(name: str) -> str:
    """Sanitize a filename cleanly across macOS and Windows while keeping its extension."""
    raw = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not raw or raw.startswith(".") or "\x00" in raw:
        raise ValueError("Please drop a file with a valid name.")
    cleaned = _SAFE_RE.sub("-", raw).strip(" .")
    while ".." in cleaned:
        cleaned = cleaned.replace("..", "-")
    cleaned = cleaned.strip(" .")
    if not cleaned:
        raise ValueError("Please drop a file with a valid name.")
    stem, ext = os.path.splitext(cleaned)
    if stem.upper() in _WIN_RESERVED:
        stem = f"file-{stem}"
    if len(stem) > 160:
        stem = stem[:160].rstrip(" .") or "file"
    return stem + ext


def _load_manifest() -> dict:
    with _LOCK:
        d = atomic.load_json(manifest_path(), {}, warn=False)
        return d if isinstance(d, dict) else {}


def _save_manifest(data: dict) -> None:
    with _LOCK:
        attachments_root().mkdir(parents=True, exist_ok=True)
        atomic.write_text(manifest_path(), json.dumps(data, indent=1), backup=False)


def _load_references() -> dict:
    with _LOCK:
        d = atomic.load_json(references_path(), {}, warn=False)
        return d if isinstance(d, dict) else {}


def _save_references(data: dict) -> None:
    with _LOCK:
        attachments_root().mkdir(parents=True, exist_ok=True)
        atomic.write_text(references_path(), json.dumps(data, indent=1), backup=False)


def get_attachment(att_id: str) -> dict | None:
    aid = str(att_id or "").strip()
    if not aid:
        return None
    rec = _load_manifest().get(aid)
    return dict(rec) if isinstance(rec, dict) else None


def list_attachments(song: str | None = None) -> list[dict]:
    man = _load_manifest()
    items = [dict(v) for v in man.values() if isinstance(v, dict) and not v.get("video_pending")]
    if song:
        slug = _song_slug(song)
        items = [x for x in items if x.get("song_slug") == slug]
    items.sort(key=lambda x: float(x.get("created_at") or 0), reverse=True)
    return items


def song_reference(song: str = "") -> dict | None:
    """Return the remembered reference attachment for `song`, if still present on disk."""
    slug = _song_slug(song)
    ref = _load_references().get(slug)
    if not isinstance(ref, dict):
        return None
    p = Path(str(ref.get("path") or ""))
    if not p.is_file():
        return None
    return dict(ref)


def audio_path(att_id: str) -> Path | None:
    """Safe path lookup by attachment id strictly confined inside `attachments_root()`."""
    rec = get_attachment(att_id)
    if not rec:
        return None
    raw = rec.get("play_path") or rec.get("path")
    if not raw:
        return None
    try:
        root = attachments_root().resolve()
        p = Path(raw).resolve()
        if not p.is_file():
            return None
        if root not in p.parents:
            return None
        return p
    except OSError:
        return None


def classify_filename(name: str) -> str:
    """Classify a dropped filename into audio | set | video | drm | unsupported."""
    ext = Path(str(name or "")).suffix.lower()
    if ext in DRM_EXTS:
        return "drm"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in SET_EXTS:
        return "set"
    if ext in VIDEO_EXTS:
        return "video"
    return "unsupported"


def looks_drm_protected(path_or_bytes, name: str = "") -> bool:
    """Detect DRM-protected audio containers (FairPlay/MP4 sinf/drms/enca, Audible, ASF DRM)."""
    if name and Path(name).suffix.lower() in DRM_EXTS:
        return True
    head = b""
    if isinstance(path_or_bytes, (bytes, bytearray)):
        head = bytes(path_or_bytes[:65536])
    else:
        p = Path(path_or_bytes)
        if p.suffix.lower() in DRM_EXTS:
            return True
        try:
            with open(p, "rb") as fh:
                head = fh.read(65536)
        except OSError:
            return False
    if not head:
        return False
    ext = Path(name or (str(path_or_bytes) if not isinstance(path_or_bytes, (bytes, bytearray)) else "")).suffix.lower()
    if ext in (".m4a", ".m4p", ".mp4", ".mov", ".m4v", ".aac", ""):
        if any(tok in head for tok in _DRM_BOX_TOKENS):
            return True
    if _ASF_DRM_GUID in head:
        return True
    return False


def unsupported_message(name: str) -> str:
    ext = Path(str(name or "")).suffix.lower() or "(no extension)"
    return (
        f"'{Path(str(name)).name}' uses an unsupported format ({ext}). "
        f"Drop audio files ({PRIMARY_FORMATS_TEXT}), a folder of audio files, "
        f"or a set (.als, .rpp, .ardour)."
    )


def drm_message(name: str) -> str:
    return (
        f"'{Path(str(name)).name}' appears to be DRM-protected and can't be read. "
        f"Export an unprotected copy ({PRIMARY_FORMATS_TEXT}) first."
    )


def too_long_message(name: str, seconds: float, limit_s: float = MAX_DURATION_S) -> str:
    mins = seconds / 60.0
    lim_m = int(round(limit_s / 60.0))
    return (
        f"'{Path(str(name)).name}' is too long ({mins:.1f} min; the limit is {lim_m} min). "
        f"Trim or bounce a shorter section and drop it again."
    )


def _compute_peaks(y: np.ndarray, bins: int = PEAK_BINS) -> list[float]:
    arr = np.asarray(y, dtype=np.float32)
    if arr.ndim > 1:
        arr = np.max(np.abs(arr), axis=1)
    else:
        arr = np.abs(arr)
    n = len(arr)
    if n == 0:
        return [0.05] * min(bins, 32)
    k = min(bins, max(16, n))
    edges = np.linspace(0, n, k + 1, dtype=np.int64)
    peaks = []
    for i in range(k):
        a, b = int(edges[i]), int(edges[i + 1])
        if b <= a:
            peaks.append(0.0)
        else:
            peaks.append(float(np.max(arr[a:b])))
    top = max(peaks) if peaks else 1.0
    if top > 1e-6:
        peaks = [min(1.0, max(0.02, p / top)) for p in peaks]
    else:
        peaks = [0.04 for _ in peaks]
    return [round(p, 3) for p in peaks]


def _read_audio_fast(path: Path) -> tuple[np.ndarray, int, float, int]:
    """Read audio samples + metadata locally. Returns (y_float, sr, seconds, channels)."""
    try:
        import soundfile as sf
        info = sf.info(str(path))
        sr = int(info.samplerate)
        frames = int(info.frames)
        channels = int(info.channels)
        seconds = float(frames) / float(sr) if sr > 0 else 0.0
        if seconds > MAX_DURATION_S:
            return np.zeros((0, max(1, channels)), dtype=np.float32), sr, seconds, channels
        y, sr = sf.read(str(path), dtype="float32", always_2d=True)
        return y, int(sr), float(len(y)) / float(sr) if sr > 0 else seconds, int(y.shape[1])
    except Exception:
        pass

    # Stdlib WAV fallback (zero external dependencies)
    if path.suffix.lower() in (".wav", ".wave"):
        try:
            with wave.open(str(path), "rb") as w:
                sr = int(w.getframerate())
                channels = int(w.getnchannels())
                sw = int(w.getsampwidth())
                frames = int(w.getnframes())
                seconds = float(frames) / float(sr) if sr > 0 else 0.0
                if seconds > MAX_DURATION_S:
                    return np.zeros((0, max(1, channels)), dtype=np.float32), sr, seconds, channels
                raw = w.readframes(frames)
            if sw == 2:
                y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            elif sw == 1:
                y = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            elif sw == 4:
                y = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
            else:
                raise ValueError("unsupported wav width")
            if channels > 1:
                y = y.reshape(-1, channels)
            else:
                y = y.reshape(-1, 1)
            return y, sr, seconds, channels
        except Exception:
            pass

    # Fallback through core dsp.load (uses soundfile/ffmpeg)
    y, sr = dsp.load(str(path), dtype=np.float32)
    if y.ndim == 1:
        y = y.reshape(-1, 1)
    seconds = float(len(y)) / float(sr) if sr > 0 else 0.0
    return y, int(sr), seconds, int(y.shape[1])


def _estimate_key_fast(y: np.ndarray, sr: int) -> tuple[str | None, float | None]:
    """Estimate musical key locally using ears.measure.estimate_key with pure-numpy FFT chroma fallback."""
    mono = np.mean(y, axis=1).astype(np.float64) if y.ndim > 1 else np.asarray(y, dtype=np.float64)
    if mono.size < max(sr // 4, 2048):
        return None, None
    # Limit key estimation to the loudest/middle 30s so background analysis stays very fast
    max_n = int(sr * 30)
    if mono.size > max_n:
        start = max(0, (mono.size - max_n) // 2)
        mono = mono[start:start + max_n]
    if float(np.max(np.abs(mono))) < 1e-5:
        return None, None

    try:
        from hypnomix.ears import measure as M
        k, conf = M.estimate_key(mono.astype(np.float32), sr)
        if k:
            return k, conf
    except Exception:
        pass

    # Pure-numpy FFT chroma fallback (works even if librosa is not installed)
    try:
        win = 4096
        hop = 2048
        if mono.size < win:
            return None, None
        window = np.hanning(win)
        freqs = np.fft.rfftfreq(win, 1.0 / sr)
        mask = (freqs >= 55.0) & (freqs <= 4186.0)
        valid_f = freqs[mask]
        midi = 69.0 + 12.0 * np.log2(valid_f / 440.0)
        pcs = np.round(midi).astype(np.int64) % 12
        chroma = np.zeros(12, dtype=np.float64)
        for off in range(0, mono.size - win + 1, hop):
            mag = np.abs(np.fft.rfft(mono[off:off + win] * window))[mask]
            np.add.at(chroma, pcs, mag * mag)
        if float(np.ptp(chroma)) <= 1e-12:
            return None, None
        best_r, best_name = -2.0, None
        for prof, mode in ((_MAJ_PROF, "major"), (_MIN_PROF, "minor")):
            for i in range(12):
                r = float(np.corrcoef(np.roll(prof, i), chroma)[0, 1])
                if r > best_r:
                    best_r, best_name = r, f"{_KEYS[i]} {mode}"
        return best_name, round(best_r, 3) if best_name else (None, None)
    except Exception:
        return None, None


def _run_local_analysis(att_id: str, card_id: str, path: Path, audio: tuple | None = None) -> dict:
    """Measure local loudness (LUFS), true peak, and key, then update manifest & file card.
    audio: (samples, sample rate) when the caller has just read the file, so that it is not read a second time."""
    out = {"analysis_state": "done", "lufs": None, "true_peak": None, "key": None, "key_confidence": None}
    try:
        y, sr = audio if audio is not None else _read_audio_fast(path)[:2]
        y2 = dsp.stereo(y.astype(np.float64))
        try:
            lufs_val = float(dsp.lufs(y2, sr))
            if math.isfinite(lufs_val):
                out["lufs"] = round(lufs_val, 1)
        except Exception:
            # Pure-numpy RMS loudness fallback when pyloudnorm is not installed
            try:
                pwr = float(np.mean(y2 * y2))
                if pwr > 1e-12:
                    out["lufs"] = round(-0.691 + 10.0 * math.log10(pwr), 1)
            except Exception:
                pass
        try:
            tp_val = float(dsp.true_peak(y2, sr))
            if math.isfinite(tp_val):
                out["true_peak"] = round(tp_val, 1)
        except Exception:
            try:
                pk = float(np.max(np.abs(y2)))
                if pk > 1e-12:
                    out["true_peak"] = round(20.0 * math.log10(pk), 1)
            except Exception:
                pass
        k, conf = _estimate_key_fast(y, sr)
        if k:
            out["key"] = k
            out["key_confidence"] = conf
    except Exception:
        out["analysis_state"] = "failed"

    with _LOCK:
        man = _load_manifest()
        rec = man.get(att_id)
        if isinstance(rec, dict):
            rec.update(out)
            man[att_id] = rec
            _save_manifest(man)

    if card_id:
        try:
            from hypnomix.app import chat_cards as K
            K.update(card_id, data=out, quiet=True)
        except Exception:
            pass

    # Tell the chat model the measured numbers only (never audio bytes)
    try:
        bits = []
        if out["lufs"] is not None:
            bits.append(f"{out['lufs']:.1f} LUFS")
        if out["true_peak"] is not None:
            bits.append(f"{out['true_peak']:.1f} dBTP")
        if out["key"]:
            bits.append(f"key {out['key']}")
        if bits:
            _chat().tell_model(f"Local analysis finished for dropped file '{path.name}': {', '.join(bits)}.")
    except Exception:
        pass
    return out


def infer_intent(text: str) -> str:
    """Detect whether the person's words already make the dropped file's purpose obvious."""
    low = str(text or "").strip().lower()
    if not low:
        return ""
    if re.search(r"\b(reference|sound\s+like|match\s+(this|tone|loudness|mix)|compare\s+with|like\s+this)\b", low):
        return "reference"
    if re.search(r"\b(import|add\s+(as\s+)?(a\s+)?track|put\s+(it\s+)?(on|in)\s+(a\s+)?track|place\s+at\s+playhead|drop\s+on\s+track)\b", low):
        return "import"
    if re.search(r"\b(sampler|slice|chop\s+into\s+pads|kit\s+from)\b", low):
        return "sampler"
    if re.search(r"\b(scan|review|check\s+this\s+bounce|audit|measure\s+this)\b", low):
        return "scan"
    if re.search(r"\b(remix|rework|use\s+in\s+(a\s+)?remix)\b", low):
        return "remix"
    return ""


def usual_drop_action() -> str:
    """Ask Taste Memory if the person has a learned usual choice for dropped audio files."""
    try:
        from hypnomix.store import taste_memory as TM
        counts: dict[str, int] = {}
        for ev in TM.events():
            if ev.get("subject") == "dropped_audio" and ev.get("kind") == "choice":
                d = str(ev.get("value") or ev.get("direction") or "").strip().lower()
                if d in ACTION_LABELS:
                    counts[d] = counts.get(d, 0) + 1
        if not counts:
            return ""
        best, n = max(counts.items(), key=lambda kv: kv[1])
        return best if n >= 2 else ""
    except Exception:
        return ""


def _listener_ready() -> tuple[bool, str, str]:
    """Return (ready, provider_label, model) based on existing Listener configuration."""
    try:
        from hypnomix.ears import critique as L
        c = _chat().load_conf()
        lp = (c.get("listen") or {}).get("provider") or ""
        if lp not in L.LISTENERS:
            return False, "", ""
        provider, _, model, key = L.listener(lp)
        if not key:
            return False, L.LISTENERS[provider]["label"], model
        return True, L.LISTENERS[provider]["label"], model
    except Exception:
        return False, "", ""


def _build_file_actions(recommended: str = "", sampler_available: bool = False) -> list[dict]:
    """Build clickable action buttons for a dropped audio file (within chat_cards.MAX_ACTIONS = 6)."""
    rec = recommended if recommended in ACTION_LABELS else ""
    order = ["reference", "import"]
    order.append("sampler" if sampler_available else "songs")      # a page shows those it can do (chat_cards.js: usable)
    order.extend(["scan", "remix"])
    l_ready, _, _ = _listener_ready()
    if l_ready and len(order) < 6:
        order.append("listen")
    out = []
    for aid in order[:6]:
        out.append({
            "id": aid,
            "label": ACTION_LABELS[aid],
            "style": "primary" if aid == rec else "quiet",
        })
    return out


def _ingest_copy(src_copy: Path, orig_name: str, *, note: str = "", song: str = "",
                 sampler_available: bool = False, sync_analysis: bool = False,
                 batch_mode: bool = False) -> dict:
    """Inspect a copied file inside `attachments_root()`, verify limits/DRM, create `file` card & start local analysis."""
    if looks_drm_protected(src_copy, orig_name):
        shutil.rmtree(src_copy.parent, ignore_errors=True)
        raise ValueError(drm_message(orig_name))

    play_path = src_copy
    # If format needs ffmpeg transcode for libsndfile/browser playback, keep original copy untouched and transcode sibling
    try:
        y, sr, seconds, channels = _read_audio_fast(src_copy)
    except Exception:
        if AC.needs_transcode(src_copy):
            try:
                play_path = AC.transcode_to_wav(src_copy, src_copy.parent, bit_depth=24)
                y, sr, seconds, channels = _read_audio_fast(play_path)
            except Exception as e:
                shutil.rmtree(src_copy.parent, ignore_errors=True)
                raise ValueError(str(e)) from e
        else:
            shutil.rmtree(src_copy.parent, ignore_errors=True)
            raise ValueError(f"Could not read '{orig_name}' as audio. The file may be damaged or in an unsupported codec.")

    if seconds <= 0.0:
        shutil.rmtree(src_copy.parent, ignore_errors=True)
        raise ValueError(f"'{orig_name}' is empty and has no audio.")
    if seconds > MAX_DURATION_S:
        shutil.rmtree(src_copy.parent, ignore_errors=True)
        raise ValueError(too_long_message(orig_name, seconds, MAX_DURATION_S))

    peaks = _compute_peaks(y, PEAK_BINS)
    att_id = src_copy.parent.name
    slug = _song_slug(song)
    intent = infer_intent(note)
    usual = usual_drop_action()
    rec_action = intent or usual

    url = f"/api/chat/attachments/audio?id={att_id}"
    record = {
        "id": att_id,
        "name": orig_name,
        "safe_name": src_copy.name,
        "path": str(src_copy),
        "play_path": str(play_path),
        "url": url,
        "bytes": src_copy.stat().st_size,
        "seconds": round(float(seconds), 2),
        "sample_rate": int(sr),
        "channels": int(channels),
        "peaks": peaks,
        "lufs": None,
        "true_peak": None,
        "key": None,
        "key_confidence": None,
        "analysis_state": "running",
        "sent_to_listener": False,
        "listener_label": "",
        "song_slug": slug,
        "note": str(note or "").strip()[:300],
        "intent": intent,
        "usual_choice": usual,
        "action_taken": "",
        "created_at": time.time(),
        "card_id": "",
    }

    from hypnomix.app import chat_cards as K
    actions = [] if batch_mode else _build_file_actions(rec_action, sampler_available=sampler_available)
    subtitle = (
        f"Looks like: {ACTION_LABELS[intent]}" if intent
        else (f"Usually your choice: {ACTION_LABELS[usual]}" if usual else "What should we do with this file?")
    )
    card_data = {
        "attachment_id": att_id,
        "name": orig_name,
        "seconds": record["seconds"],
        "sample_rate": record["sample_rate"],
        "channels": record["channels"],
        "peaks": peaks,
        "url": url,
        "path": str(play_path),
        "lufs": None,
        "true_peak": None,
        "key": None,
        "analysis_state": "running",
        "sent_to_listener": False,
        "listener_label": "",
        "recommended_action": rec_action,
        "prompt": subtitle if not batch_mode else "",
        "note": record["note"],
    }
    card_id = K.add("file", orig_name, data=card_data, actions=actions, state="open")
    record["card_id"] = card_id

    with _LOCK:
        man = _load_manifest()
        man[att_id] = record
        _save_manifest(man)

    _chat().tell_model(
        f"The person dropped an audio file '{orig_name}' ({record['seconds']:.1f} s, {sr} Hz, {channels} ch; "
        f"stored copy at attachment id {att_id}). Only local analysis numbers are shared — no audio bytes were sent."
        + (f" Their note: {record['note']}" if record["note"] else "")
    )

    if sync_analysis:
        res = _run_local_analysis(att_id, card_id, play_path, (y, sr))
        record.update(res)
    else:
        threading.Thread(
            target=_run_local_analysis,
            args=(att_id, card_id, play_path, (y, sr)),
            daemon=True,
            name=f"hypnomix-attach-{att_id}",
        ).start()

    return record


def _stage_video_offer(src_copy: Path, orig_name: str, song: str = "", sampler_available: bool = False) -> dict:
    """Copy a dropped video to pending storage (never modifying original) and ask whether to extract its audio."""
    vid_id = src_copy.parent.name
    slug = _song_slug(song)
    rec = {
        "id": vid_id,
        "name": orig_name,
        "path": str(src_copy),
        "song_slug": slug,
        "video_pending": True,
        "sampler_available": bool(sampler_available),
        "created_at": time.time(),
    }
    with _LOCK:
        man = _load_manifest()
        man[vid_id] = rec
        _save_manifest(man)

    from hypnomix.app import chat_cards as K
    q = f"'{orig_name}' is a video file — extract its audio track?"
    card_id = K.add(
        "choices",
        q,
        data={
            "question": q,
            "options": [
                {"id": "extract", "label": "Extract audio", "why": "Copies the audio track into this song's attachments; original video is untouched.", "recommended": True},
                {"id": "cancel", "label": "Cancel", "why": "Do nothing with this video.", "recommended": False},
            ],
            "other": False,
            "reply": "video_extract",
            "video_id": vid_id,
        },
        state="open",
    )
    return {"ok": True, "kind": "video", "video_id": vid_id, "name": orig_name, "card_id": card_id,
            "message": f"Offered to extract audio from '{orig_name}'."}


def extract_video_audio(video_id: str, *, sync_analysis: bool = False) -> dict:
    """Extract lossless WAV audio from a staged video copy, delete the staged video copy, and create an audio attachment."""
    rec = get_attachment(video_id)
    if not rec or not rec.get("video_pending"):
        raise ValueError("That video offer is no longer available.")
    vpath = Path(rec["path"])
    if not vpath.is_file():
        raise ValueError("The staged video copy is no longer available.")
    att_id = "att_" + secrets.token_hex(6)
    slug = rec.get("song_slug") or _song_slug()
    dest_dir = attachments_root() / slug / att_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    try:
        wav_path = AC.transcode_to_wav(vpath, dest_dir, bit_depth=24)
    except Exception as e:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise ValueError(str(e)) from e
    finally:
        shutil.rmtree(vpath.parent, ignore_errors=True)
        with _LOCK:
            man = _load_manifest()
            man.pop(video_id, None)
            _save_manifest(man)
    return _ingest_copy(
        wav_path,
        wav_path.name,
        song=slug,
        sampler_available=bool(rec.get("sampler_available")),
        sync_analysis=sync_analysis,
    )


def _remove_copy_dir(folder: Path) -> None:
    """Delete one copy's own folder (`attachments/<song>/<id>/`), and never anything else."""
    try:
        root, real = attachments_root().resolve(), Path(folder).resolve()
        if len(real.relative_to(root).parts) == 2:
            shutil.rmtree(real, ignore_errors=True)
    except (OSError, ValueError):
        pass


def _discard_partial(att_id: str, folder: Path) -> None:
    """A copy failed half-way: its folder, its manifest row and its card go, so that nothing of it is left behind."""
    card_id = ""
    with _LOCK:
        man = _load_manifest()
        rec = man.pop(att_id, None)
        if rec is not None:
            card_id = str(rec.get("card_id") or "") if isinstance(rec, dict) else ""
            _save_manifest(man)
    _remove_copy_dir(folder)
    if card_id:
        from hypnomix.app import chat_cards as K
        K.update(card_id, state="expired", actions=[], result="This file could not be attached.")


def _failure_text(name: str, e: Exception) -> str:
    """Why a file could not be attached, without the full path an OSError carries."""
    if isinstance(e, ValueError):
        return str(e)
    why = (e.strerror or type(e).__name__) if isinstance(e, OSError) else type(e).__name__
    return f"Could not attach '{name}' ({why}). The original file was not changed."


def on_video_choice(card: dict, action: str, value) -> dict:
    """Handler for video audio extraction `choices` cards."""
    from hypnomix.app import chat_cards as K
    said = K.answer_of(card, action, value)
    vid_id = (card.get("data") or {}).get("video_id") or ""
    if said["id"] == "cancel":
        with _LOCK:                                   # only a copy still waiting for this answer is thrown away
            man = _load_manifest()
            rec = man.get(vid_id)
            if isinstance(rec, dict) and rec.get("video_pending"):
                _remove_copy_dir(Path(str(rec.get("path") or "")).parent)
                man.pop(vid_id, None)
                _save_manifest(man)
        return {"state": "done", "data": {"answer": said}, "result": "Cancelled — original video untouched."}
    extracted = extract_video_audio(vid_id)
    return {
        "state": "done",
        "data": {"answer": said, "attachment_id": extracted["id"]},
        "result": f"Extracted audio to {extracted['name']}.",
    }


def save_uploaded_file(rfile, length: int, name: str, *, note: str = "", song: str = "",
                       sampler_available: bool = False, sync_analysis: bool = False,
                       batch_mode: bool = False) -> dict:
    """Stream raw bytes from an HTTP upload into `assistant/attachments/` (never touching any original)."""
    if length <= 0:
        raise ValueError(f"'{name or 'file'}' is empty.")
    if length > MAX_UPLOAD_BYTES:
        raise ValueError(f"'{name}' is larger than 1 GB. Drop a smaller audio file or bounce.")
    cleaned = safe_filename(name)
    kind = classify_filename(cleaned)
    if kind == "drm":
        raise ValueError(drm_message(cleaned))
    if kind == "set":
        # the browser hands over the project file alone, not the folder with its recordings: say where the way in is
        text = (f"'{cleaned}' is a whole project, and a dropped project does not say where its recordings are. "
                "In HypnoDAW, open it with File → Open Set…. In the companion's Assistant tab, use Attach a set….")
        _chat().say("note", text)
        return {"ok": True, "kind": "set", "action": "attach_set", "name": cleaned, "message": text}
    if kind == "unsupported":
        raise ValueError(unsupported_message(cleaned))

    slug = _song_slug(song)
    att_id = ("vid_" if kind == "video" else "att_") + secrets.token_hex(6)
    dest_dir = attachments_root() / ("_video_pending" if kind == "video" else slug) / att_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / cleaned
    left = int(length)
    try:
        with open(dest, "wb") as out:
            while left > 0:
                chunk = rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                out.write(chunk)
                left -= len(chunk)
        if left > 0:
            raise ValueError("The file upload was cut short before finishing.")
    except BaseException:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise

    try:
        if kind == "video":
            return _stage_video_offer(dest, cleaned, song=slug, sampler_available=sampler_available)
        rec = _ingest_copy(
            dest,
            cleaned,
            note=note,
            song=slug,
            sampler_available=sampler_available,
            sync_analysis=sync_analysis,
            batch_mode=batch_mode,
        )
    except Exception as e:
        _discard_partial(att_id, dest_dir)
        raise ValueError(_failure_text(cleaned, e)) from e
    return {"ok": True, "kind": "audio", "attachment": rec}


def _walk_dropped_folder(folder: Path, budget: dict) -> list[Path]:
    """The audio and set files of a dropped folder in name order. Links to other folders and hidden folders are not
    followed; `budget` is shared by every folder of one drop and stops a walk that would not end."""
    found: list[Path] = []
    for base, dirs, files in os.walk(folder, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        budget["entries"] += len(dirs) + len(files)
        if budget["entries"] > MAX_WALK_ENTRIES:
            raise ValueError(f"Folder '{folder.name or folder}' holds more than {MAX_WALK_ENTRIES:,} items. "
                             "Drop the folder with just the audio you want; nothing was copied.")
        if time.monotonic() > budget["until"]:
            raise ValueError(f"Folder '{folder.name or folder}' takes too long to look through. "
                             "Drop the audio files themselves; nothing was copied.")
        for name in sorted(files):
            if name.startswith(".") or classify_filename(name) not in ("audio", "set"):
                continue
            f = Path(base) / name
            if f.is_file():
                found.append(f)
                if len(found) > MAX_DROP_FILES:
                    raise ValueError(_too_many_message())
    return sorted(found)


def _too_many_message() -> str:
    return f"That is more than {MAX_DROP_FILES} files at once. Drop them in smaller groups; nothing was copied."


def _check_drop_size(files: list[Path]) -> None:
    """Refuse a drop that is too large before the first byte is copied."""
    if len(files) > MAX_DROP_FILES:
        raise ValueError(_too_many_message())
    total = 0
    for f in files:
        if classify_filename(f.name) not in ("audio", "video"):      # a set is only linked, never copied
            continue
        try:
            total += f.stat().st_size
        except OSError:
            continue                                                 # the copy itself says what is wrong with this one
        if total > MAX_DROP_BYTES:
            raise ValueError(f"Those files are more than {MAX_DROP_BYTES >> 30} GB together. "
                             "Drop them in smaller groups; nothing was copied.")


def add_local_paths(paths: list[str], *, note: str = "", song: str = "",
                    sampler_available: bool = False, sync_analysis: bool = False) -> dict:
    """Copy one or more local files or folders into `assistant/attachments/` without modifying originals."""
    if not isinstance(paths, (list, tuple)) or not paths:
        raise ValueError("No files were provided.")

    resolved_files: list[Path] = []
    sets: list[dict] = []
    errors: list[str] = []
    budget = {"entries": 0, "until": time.monotonic() + MAX_WALK_SECONDS}

    for raw in paths:
        text = str(raw or "").strip()
        p = Path(text).expanduser() if text and "\x00" not in text else None
        if p is None or not p.is_absolute():          # "" and "." would mean the folder the app runs in
            errors.append("That drop did not say where the file is. Drop it again, or use the paperclip.")
            continue
        if not p.exists():
            errors.append(f"'{p.name}' was not found on this computer.")
            continue
        if p.is_dir():
            inside = _walk_dropped_folder(p, budget)
            if not inside:
                errors.append(f"Folder '{p.name}' has no supported audio files ({PRIMARY_FORMATS_TEXT}).")
            resolved_files.extend(inside)
        else:
            resolved_files.append(p)
    _check_drop_size(resolved_files)

    # Separate sets, videos, audio, and invalid files
    audio_sources: list[Path] = []
    videos: list[dict] = []
    slug = _song_slug(song)
    for p in resolved_files:
        k = classify_filename(p.name)
        if k == "set":
            sets.append({"name": p.name, "path": str(p), "action": "attach_set"})
        elif k == "drm":
            errors.append(drm_message(p.name))
        elif k == "unsupported":
            errors.append(unsupported_message(p.name))
        elif k == "video":
            vid_id = "vid_" + secrets.token_hex(6)
            dest_dir = attachments_root() / "_video_pending" / vid_id
            try:
                cleaned = safe_filename(p.name)
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / cleaned
                shutil.copy2(str(p), str(dest))
                videos.append(_stage_video_offer(dest, cleaned, song=slug, sampler_available=sampler_available))
            except Exception as e:
                _discard_partial(vid_id, dest_dir)
                errors.append(_failure_text(p.name, e))
        else:
            audio_sources.append(p)

    for s in sets:
        _chat().say("note", f"Attached set: {s['name']}")
        _chat().tell_model(f"The person dropped a project set file: '{s['name']}' (in the folder "
                           f"'{Path(s['path']).parent.name}'). Treat this as Attach a set.")

    batch_mode = len(audio_sources) > 1
    attachments: list[dict] = []
    for src in audio_sources:
        att_id = "att_" + secrets.token_hex(6)
        dest_dir = attachments_root() / slug / att_id
        try:
            cleaned = safe_filename(src.name)
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / cleaned
            shutil.copy2(str(src), str(dest))
            rec = _ingest_copy(
                dest,
                cleaned,
                note=note,
                song=slug,
                sampler_available=sampler_available,
                sync_analysis=sync_analysis,
                batch_mode=batch_mode,
            )
            attachments.append(rec)
        except Exception as e:                        # one bad file never costs the others, and leaves nothing behind
            _discard_partial(att_id, dest_dir)
            errors.append(_failure_text(src.name, e))

    batch_card_id = None
    if len(attachments) > 1:
        batch_card_id = create_batch_question(attachments, note=note, sampler_available=sampler_available)

    for err in errors:
        _chat().say("error", err)

    return {
        "ok": bool(attachments or sets or videos) and not (not attachments and not sets and not videos and errors),
        "attachments": attachments,
        "sets": sets,
        "videos": videos,
        "batch_card_id": batch_card_id,
        "errors": errors,
    }


def create_batch_question(attachments: list[dict], *, note: str = "", sampler_available: bool = False) -> str:
    """Create ONE batch `choices` question card for multiple dropped audio files."""
    from hypnomix.app import chat_cards as K
    n = len(attachments)
    ids = [a["id"] for a in attachments]
    intent = infer_intent(note)
    usual = usual_drop_action()
    rec = intent or usual or "reference"

    opts = [
        {"id": "reference", "label": f"Use all {n} as references", "why": "Hear them next to your mix, at the same loudness.", "recommended": rec == "reference"},
        {"id": "import", "label": f"Import all {n} as tracks", "why": "Each file on a track of its own, at the playhead.", "recommended": rec == "import"},
        {"id": "songs", "label": f"Add all {n} to my songs", "why": "Copies them into your songs, to listen, rate and comment."},
        {"id": "scan", "label": f"Scan / review these {n}", "why": "Measures loudness, peaks and key on this computer.", "recommended": rec == "scan"},
        {"id": "remix", "label": "Use in a remix (own parts only)", "why": "Puts them on new tracks and opens Remix. They are used as they are, never split.", "recommended": rec == "remix"},
    ]
    if sampler_available and rec == "sampler":
        opts[-1] = {"id": "sampler", "label": "Make sampler instruments", "why": "Slice into playable pads using your own audio.", "recommended": True}

    q = f"{n} audio files dropped — what are they for?"
    return K.add(
        "choices",
        q,
        data={
            "question": q,
            "options": opts,
            "other": True,
            "reply": "attachments_batch",
            "attachment_ids": ids,
        },
        state="open",
    )


def _listen_with_consent(att: dict, path: Path, prov_label: str, model: str) -> tuple[bool, str, dict]:
    """Send this attachment to the Listener through `chat.listen_tool`, the one path that sends audio, as a short turn of
    its own. "Sent" is said and stored only when that tool reports a listen that took place now."""
    from hypnomix.app import chat_queue as Q
    CH = _chat()
    name = att["name"]
    unsent = {"needs_listener_consent": False, "sent_to_listener": False}
    with CH.LOCK:
        if Q.working() or CH.CHAT.get("pending"):
            return False, "Not sent: the assistant is still working. Try again when it is done.", unsent
        CH.CHAT.update(busy=True, stop=False, error="", turn_id=secrets.token_hex(4))
        CH.ping()
    heard = False
    try:
        try:
            out = str(CH.listen_tool({"audio": str(path)}) or "")
        except Exception as e:
            out = f"error: {type(e).__name__}"
        text = out.replace(CH.DATA_OPEN, "").replace(CH.DATA_CLOSE, "").strip()
        head, _, notes = text.partition("\n\n")
        heard = out.startswith(CH.DATA_OPEN) and " listened to " in head
        if not heard:
            if text.startswith("The person chose not to send"):
                return False, "Not sent: you declined, and the audio stayed on this computer.", unsent
            why = text[len("error:"):].strip() if text.startswith("error:") else text
            CH.tell_model(f"The Listener did not hear '{name}': nothing usable came back.")
            return False, f"The Listener did not hear '{name}': {why[:300] or 'no answer came back.'}", unsent
        sent_now = "these are the saved notes" not in head
        label = "sent to Listener" if sent_now else ""
        with _LOCK:
            man = _load_manifest()
            if sent_now and att["id"] in man:
                man[att["id"]].update(sent_to_listener=True, listener_label=label)
                _save_manifest(man)
        if notes.strip():
            CH.say("note", f"Listener notes on '{name}' ({prov_label} · {model}):\n\n{notes.strip()}")
        if sent_now:
            msg = f"Sent reduced mono copy of '{name}' to Listener ({prov_label} · {model})."
            CH.tell_model(f"The person approved it and the Listener ({prov_label} · {model}) heard '{name}': {notes.strip()}")
        else:
            msg = f"Nothing was sent now: '{name}' was heard before, and its saved notes are in the chat."
            CH.tell_model(f"Saved Listener notes on '{name}' (nothing was sent now): {notes.strip()}")
        return True, msg, {"action_taken": "listen", "needs_listener_consent": False,
                           "sent_to_listener": sent_now, "listener_label": label}
    finally:
        CH.turn_over(heard)


def _apply_action_to_attachment(att: dict, action: str, *, mix_path: str = "", value=None) -> tuple[bool, str, dict]:
    """Run one suggested action (`reference|import|sampler|scan|remix|listen`) on an attachment copy."""
    from hypnomix.app import taste_signals as SIG
    CH = _chat()
    name = att["name"]
    path = Path(att.get("play_path") or att["path"])
    if not path.is_file():
        return False, f"Attachment copy for '{name}' is no longer on disk.", {}

    song_name = CH._current_project_name() or att.get("song_slug") or ""

    if action == "reference":
        slug = _song_slug(song_name)
        with _LOCK:
            refs = _load_references()
            refs[slug] = {
                "attachment_id": att["id"],
                "name": name,
                "path": str(path),
                "saved_at": time.time(),
            }
            _save_references(refs)
        SIG.dropped_audio_action("reference", name=name, project=song_name, att_id=att["id"])
        detail = f"Set '{name}' as this song's reference (remembered for next time)."
        match_data = {}
        if mix_path and Path(mix_path).is_file():
            try:
                from hypnomix.ears import match as EM
                res = EM.analyse(str(mix_path), str(path))
                n_find = len(res.get("findings") or [])
                detail = f"Compared your mix with '{name}': {n_find} suggestion{'s' if n_find != 1 else ''} ready for A/B review."
                match_data["match_findings_count"] = n_find
            except Exception:
                pass
        CH.tell_model(f"The person chose '{name}' (attachment {att['id']}) as a reference track for guided Review (ears/match.py).")
        return True, detail, dict(action_taken="reference", **match_data)

    if action == "songs":
        from hypnomix.app import listening_api as LA
        if path.suffix.lower() not in LA.RD.SOUNDS or Path(name).suffix.lower() != path.suffix.lower():
            title = Path(name).stem + path.suffix             # the readable copy of a format the Listening Zone does not take
        else:
            title = name
        try:
            got = LA.add_copy(path, title)
        except LA.Refused as r:
            return False, r.message, {}
        except OSError as e:
            return False, f"'{name}' could not be saved ({e.strerror or 'the disk refused it'}).", {}
        CH.tell_model(f"The person added '{name}' (attachment {att['id']}) to their songs in the Listening Zone, as '{got['song']}', version {got['version']}.")
        return True, f"'{got['song']}' is in your songs now.", {"action_taken": "songs", "added": got}

    if action == "import":
        SIG.dropped_audio_action("import", name=name, project=song_name, att_id=att["id"])
        CH.tell_model(f"The person wants to import their own audio '{name}' (attachment {att['id']}) as a track/clip at the playhead.")
        return True, f"'{name}' goes on a new track at the playhead. Your original file is untouched.", {
            "action_taken": "import",
            "import_path": str(path),
        }

    if action == "sampler":
        SIG.dropped_audio_action("sampler", name=name, project=song_name, att_id=att["id"])
        CH.tell_model(f"The person wants to make a HypnoSampler instrument from slices of '{name}' (attachment {att['id']}, own audio only).")
        return True, f"Cutting '{name}' into slices: listen to them on the card below, then build the instrument.", {
            "action_taken": "sampler",
            "sampler_path": str(path),
        }

    if action == "scan":
        SIG.dropped_audio_action("scan", name=name, project=song_name, att_id=att["id"])
        # Ensure local analysis numbers are up to date
        an = _run_local_analysis(att["id"], att.get("card_id") or "", path)
        bits = []
        if an.get("lufs") is not None:
            bits.append(f"{an['lufs']:.1f} LUFS")
        if an.get("true_peak") is not None:
            bits.append(f"{an['true_peak']:.1f} dBTP")
        if an.get("key"):
            bits.append(f"key {an['key']}")
        summary = ", ".join(bits) if bits else "measured locally"
        CH.tell_model(f"Local scan/review of dropped bounce '{name}': {summary}. No audio left this computer.")
        return True, f"Measured '{name}' on this computer: {summary}.", dict(action_taken="scan", **an)

    if action == "remix":
        SIG.dropped_audio_action("remix", name=name, project=song_name, att_id=att["id"])
        CH.tell_model(
            f"The person wants to use '{name}' (attachment {att['id']}) in a remix — own parts only, NEVER Demucs-split."
        )
        return True, f"'{name}' goes on a new track, and Remix opens. It is used as it is, never split.", {
            "action_taken": "remix",
            "import_path": str(path),
            "own_parts_only": True,
            "no_demucs": True,
        }

    if action == "listen":
        ready, prov_label, model = _listener_ready()
        if not ready:
            return False, (
                "Listener is off — your audio stays on this computer. "
                "Turn on a Listener in Assistant settings first."
            ), {"sent_to_listener": False}
        # Nothing is even prepared before the person confirms on the card; chat.listen_tool then asks with path and cost
        if value != "consent_confirmed":
            return False, (
                f"Confirm sending a reduced mono copy of '{name}' to {prov_label} ({model}) before uploading."
            ), {"needs_listener_consent": True, "sent_to_listener": False}
        return _listen_with_consent(att, path, prov_label, model)

    return False, f"Unknown action '{action}'.", {}


def on_file_card_action(card: dict, action: str, value) -> dict:
    """Server-registered handler for `file` card actions (survives restarts)."""
    data = card.get("data") or {}
    att_id = str(data.get("attachment_id") or "").strip()
    att = get_attachment(att_id)
    if not att:
        return {"state": "expired", "result": "This attachment copy is no longer available."}
    mix_path = ""
    if isinstance(value, dict):
        mix_path = str(value.get("mix_path") or "")
        val = value.get("consent") or value.get("value")
    else:
        val = value
    ok, msg, extra = _apply_action_to_attachment(att, action, mix_path=mix_path, value=val)
    if not ok:
        if extra.get("needs_listener_consent"):
            # Offer explicit consent confirmation button right on the card
            return {
                "state": "open",
                "data": extra,
                "result": msg,
            }
        return {"state": "open", "data": extra, "result": msg}
    with _LOCK:
        man = _load_manifest()
        if att_id in man:
            man[att_id]["action_taken"] = action
            _save_manifest(man)
    return {"state": "done", "data": extra, "result": msg}


def on_batch_choice(card: dict, action: str, value) -> dict:
    """Server-registered handler for multi-file batch `choices` cards."""
    from hypnomix.app import chat_cards as K
    said = K.answer_of(card, action, value)
    ids = list((card.get("data") or {}).get("attachment_ids") or [])
    if said["id"] == "other":
        from hypnomix.app import chat_queue as Q
        Q.add(said["label"], card.get("data", {}).get("view"), own=True)
        return {"state": "done", "data": {"answer": said}, "result": said["label"]}
    act = said["id"]
    done_names, why = [], ""
    files = []                                        # what the page still has to do with them (add tracks, open the deck)
    for aid in ids:
        att = get_attachment(aid)
        if not att:
            continue
        ok, msg, extra = _apply_action_to_attachment(att, act)
        if ok:
            done_names.append(att["name"])
            files.append({"name": att["name"], "path": str(att.get("play_path") or att["path"]),
                          "url": f"/api/chat/attachments/audio?id={aid}"})
            if att.get("card_id"):
                K.update(att["card_id"], state="done", data=extra, result=msg)
        elif act == "songs":
            why = why or msg
    if not done_names:
        return {"state": "failed", "data": {"answer": said},
                "result": why or "Nothing was done: the chat's copies of these files are no longer there. Drop them again."}
    if why:
        return {"state": "failed", "data": {"answer": said},
                "result": f"{len(done_names)} of {len(ids)} files are in your songs now. {why}"}
    return {
        "state": "done",
        "data": {"answer": said, "applied_ids": ids, "action_taken": act, "files": files},
        "result": f"{said['label']} ({len(done_names)} file{'s' if len(done_names) != 1 else ''})",
    }


def active_attachment_ids() -> set[str]:
    """Every attachment id still referenced by the current chat, saved chats, or remembered song references."""
    ids: set[str] = set()

    def _scan_items(items):
        for it in items or []:
            if not isinstance(it, dict):
                continue
            d = it.get("data")
            if isinstance(d, dict):
                aid = d.get("attachment_id")
                if isinstance(aid, str) and aid:
                    ids.add(aid)
                for baid in d.get("attachment_ids") or []:
                    if isinstance(baid, str) and baid:
                        ids.add(baid)

    try:
        CH = _chat()
        with CH.LOCK:
            _scan_items(CH.CHAT.get("items"))
    except Exception:
        pass

    work = _server().work()
    conv = work / "assistant" / "conversation.json"
    if conv.is_file():
        doc = atomic.load_json(conv, {}, warn=False)
        if isinstance(doc, dict):
            _scan_items(doc.get("items"))

    cdir = work / "assistant" / "chats"
    if cdir.is_dir():
        for cf in cdir.glob("*.json"):
            doc = atomic.load_json(cf, {}, warn=False)
            if isinstance(doc, dict):
                _scan_items(doc.get("items"))

    refs = _load_references()
    for ref in refs.values():
        if isinstance(ref, dict) and ref.get("attachment_id"):
            ids.add(str(ref["attachment_id"]))

    return ids


def orphan_attachment_dirs(root: Path | None = None) -> list[Path]:
    """Attachment folders under `assistant/attachments/` not referenced by any chat or saved reference. A chat or a list
    that is damaged (or was put aside for that) still counts: an id that stands anywhere in its text is kept. One that
    cannot be opened at all raises OSError: then nobody knows, and Disk care takes nothing."""
    base = root or attachments_root()
    if not base.is_dir():
        return []
    keep = active_attachment_ids()
    home = _server().work() / "assistant"
    texts = [f.read_bytes() for f in (*home.glob("conversation.*"), *(home / "chats").glob("*.json*"),
                                      *references_path().parent.glob(references_path().name + "*")) if f.is_file()]
    orphans: list[Path] = []
    for song_dir in base.iterdir():
        if not song_dir.is_dir():
            continue
        for sub in song_dir.iterdir():
            if not sub.is_dir():
                continue
            if sub.name not in keep and not any(sub.name.encode("utf-8", "replace") in t for t in texts):
                orphans.append(sub)
    return orphans


def handle_get(path: str, q: dict):
    """GET routes for chat attachments."""
    if path == "/api/chat/attachments":
        song = q.get("song") or ""
        return 200, {
            "attachments": list_attachments(song or None),
            "reference": song_reference(song),
            "usual_action": usual_drop_action(),
        }
    return None


def byte_range(header: str, size: int):
    """One `Range` header (RFC 9110) against a file of `size` bytes -> (first, last), None for the whole file (no header,
    one that is not understood, or one that ends before it starts, like `bytes=5-2`: the RFC says to ignore it), or
    False when the range lies outside the file (416). The same answers as daw_tempo_map._parse_range."""
    m = re.match(r"^bytes=(\d*)-(\d*)$", str(header or "").strip())
    if m is None or not (m[1] or m[2]):
        return None
    if not m[1]:                                      # suffix range: the last N bytes
        last = int(m[2])
        return (max(0, size - last), size - 1) if last and size else False
    a = int(m[1])
    if m[2] and int(m[2]) < a:                        # not a valid range at all, wherever it points
        return None
    return False if a >= size else (a, min(int(m[2]), size - 1) if m[2] else size - 1)


def serve_audio(handler, q: dict) -> None:
    """GET /api/chat/attachments/audio?id=…: the stored copy from disk in pieces, whole or the part that was asked for."""
    p = audio_path(str(q.get("id") or "").strip())
    if not p:
        return handler.send(404, {"error": "Attachment audio not found."})
    ctype = mimetypes.guess_type(p.name)[0] or "audio/wav"
    try:
        fh = open(p, "rb")
    except OSError:
        return handler.send(404, {"error": "Could not read attachment audio."})
    with fh:
        size = os.fstat(fh.fileno()).st_size
        part = byte_range(handler.headers.get("Range") or "", size)
        if part is False:
            return handler.send(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
        first, last = part or (0, size - 1)
        left = last - first + 1
        handler.send_response(206 if part else 200)
        handler.send_header("Content-Type", ctype)
        handler.send_header("Content-Length", str(left))
        handler.send_header("Accept-Ranges", "bytes")
        handler.send_header("Cache-Control", "no-store")
        if part:
            handler.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        handler.end_headers()
        fh.seek(first)
        try:
            while left > 0:
                chunk = fh.read(min(AUDIO_CHUNK, left))
                if not chunk:
                    break
                handler.wfile.write(chunk)
                left -= len(chunk)
        except OSError:                               # the player stopped listening, or the disk went away
            pass
        if left:                                      # fewer bytes than promised: this connection cannot go on
            handler.close_connection = True


def handle_post(path: str, body: dict):
    """JSON POST routes for chat attachments."""
    if path == "/api/chat/attachments/add":
        paths = body.get("paths")
        if isinstance(paths, str):
            paths = [paths]
        try:
            return 200, add_local_paths(
                paths or [],
                note=str(body.get("note") or ""),
                song=str(body.get("song") or ""),
                sampler_available=bool(body.get("sampler_available")),
                sync_analysis=bool(body.get("sync_analysis")),
            )
        except ValueError as e:
            return 400, {"error": str(e)}
    if path == "/api/chat/attachments/batch-question":
        ids = body.get("ids") or []
        atts = [a for a in (get_attachment(i) for i in ids) if a]
        if len(atts) < 2:
            return 400, {"error": "Need at least 2 attachments for a batch question."}
        cid = create_batch_question(
            atts,
            note=str(body.get("note") or ""),
            sampler_available=bool(body.get("sampler_available")),
        )
        return 200, {"ok": True, "batch_card_id": cid}
    if path == "/api/chat/attachments/extract-audio":
        vid = str(body.get("video_id") or "").strip()
        try:
            rec = extract_video_audio(vid, sync_analysis=bool(body.get("sync_analysis")))
            return 200, {"ok": True, "attachment": rec}
        except ValueError as e:
            return 400, {"error": str(e)}
    return None
