"""Slice-to-HypnoSampler backend: clip or whole-track slicing, preview cards, and 64-zone persistence.

Human-first instrument builder (Desktop v2.3.0 D3-e):
- Accepts a selected audio clip or a whole audio track (stitched non-destructively in memory).
- Enforces the human-first separated-stem guard: refuses Demucs / AI-separated stems by default unless
  the user explicitly sets ``allow_separated_stems=True``.
- Slices at ``transients``, ``notes``, or ``beats`` (user picks mode or AI suggests the best mode,
  sensitivity, and count from the clip's measured audio).
- Emits a ``slices`` chat card (``hypnomix.app.chat_cards``) with waveform peaks, cut times, and
  click-free per-slice WAV audition URLs so the user can listen and adjust before confirming build.
- Never silently modifies the open session: building requires explicit confirmation and routes any
  session mutation through the existing approval gate (``chat_cards.change``).
- Persists large HypnoSampler zone sets (up to 64 zones, MIDI 36..99) cleanly across JSON manifests,
  native CLAP ``kit.json``, 14-field pipe-delimited ``urn:hypnomix:sampler:zones`` strings, and
  LV2 state XML/Turtle payloads with zero truncation.
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import xml.sax.saxutils as xml_escape
from collections import OrderedDict
from pathlib import Path
from typing import Any

import numpy as np

from hypnomix.create import audio as CA

# ---------------------------------------------------------------------------
# Constants & metadata
# ---------------------------------------------------------------------------

SLICE_MODES: tuple[str, ...] = ("transients", "notes", "beats")
SLICE_MODE_LABELS: dict[str, str] = {
    "transients": "Transients",
    "notes": "Notes",
    "beats": "Beats",
}
SLICE_LAYOUTS: tuple[str, ...] = ("pads", "keys")

MAX_ZONES = 64
MIN_SLICES = 2
DEFAULT_BASE_NOTE = 36  # C1 (Push / Drum Pad base)
KEY_BASE_NOTE = 48      # C2 (melodic keyboard mapping)
MAX_PREVIEW_SESSIONS = 8          # each one holds its audio in memory: 300 s of stereo is about 115 MB
MAX_PREVIEW_BYTES = 384 << 20     # all previews together; the newest always stays
PREVIEW_STALE_SECONDS = 24 * 3600  # preview folders an earlier run of the app left behind
MAX_BUILT_STATES = 32
MAX_AUDIO_SECONDS = 300.0
DEFAULT_PEAKS_BINS = 180

SAMPLER_UID = "urn:hypnomix:sampler"
SAMPLER_SAMPLE_URI = "urn:hypnomix:sampler:sample"
SAMPLER_ZONES_URI = "urn:hypnomix:sampler:zones"

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

# Human-first rule: instruments are built from the song's own recordings, not separated stems, unless the user explicitly
# overrides. A FILE is known by what the split wrote (daw_stems.separated_stem_reason), a clip by its flag. A track or clip
# name is the person's own text ("My Demucs-free take"), so only a name that is a separator's own label counts.
_SEPARATED_NAME_RE = re.compile(
    r"^\s*(?:(?:ht|hd)?demucs(?:_ft|_6s|_mmi)?|spleeter|mdx(?:_extra)?|separated)[\s_:·-]+"
    r"(?:vocals?|drums?|bass|other|guitar|piano|instrumental|no_vocals|stems?)\s*$",
    re.I,
)
_SEPARATED_SOURCE_KINDS = frozenset({
    "demucs", "demucs_stem", "separated_stem", "ai_stem", "deep_stem", "split_stem",
})

_LOCK = threading.RLock()
_PREVIEWS: OrderedDict[str, dict[str, Any]] = OrderedDict()
_BUILT_STATES: OrderedDict[str, dict[str, Any]] = OrderedDict()
_CARD_HOOK_REGISTERED = False


def midi_note_name(note: int) -> str:
    n = max(0, min(127, int(note)))
    return f"{NOTE_NAMES[n % 12]}{(n // 12) - 2}"


def _slug(text: str, limit: int = 40) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(text or "clip")).strip("_").lower()
    return (s[:limit] or "clip")


def _clamp(v: float, lo: float, hi: float) -> float:
    if not math.isfinite(v):
        return lo
    return max(lo, min(hi, v))


def _atomic_write_text(path: Path, text: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        from hypnomix.core import atomic
        atomic.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return path


def _preview_root_path() -> Path:
    env = os.environ.get("HYPNOMIX_APP_HOME") or os.environ.get("HYPNOMIX_HOME")
    if env:
        return Path(env).expanduser() / "slice_sampler_previews"
    return Path(tempfile.gettempdir()) / "hypnodaw_slice_sampler_previews"


def _preview_work_root() -> Path:
    root = _preview_root_path()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _app_home() -> Path:
    return Path(os.environ.get("HYPNOMIX_APP_HOME") or "~/Documents/Hypnomix").expanduser()


def _active_session_dir() -> Path | None:
    """The folder of the session that is open in the DAW right now, or None."""
    from hypnomix.app import daw as DW, daw_stems as DS
    try:
        return DS._normalize_session_dir(engine=getattr(DW, "ENGINE", None))
    except (ValueError, OSError):
        return None


def confined_dir(raw: str | Path, field: str) -> Path:
    """A folder named in a request, as an absolute path without links. It must lie in the open session's folder or in the
    app's own folder: a request never chooses another place on this computer to write to."""
    text = str(raw or "").strip()
    p = Path(text).expanduser() if text and "\x00" not in text else None
    if p is None or not p.is_absolute() or ".." in p.parts:
        raise ValueError(f"{field} must be a full folder path without '..'")
    p = p.resolve()
    if p.is_file():                                   # a session file stands for its folder
        p = p.parent
    for root in (_active_session_dir(), _app_home()):
        if root is not None and p.is_relative_to(Path(root).resolve()):
            return p
    raise ValueError(f"{field} must be inside the open session's folder or the HypnoMix folder")


def _instrument_work_root(session_dir: str | Path | None = None) -> Path:
    base = confined_dir(session_dir, "session_dir") if session_dir else None
    if base is not None and base.is_dir():
        out = base / "sampler_instruments"
    elif os.environ.get("HYPNOMIX_APP_HOME"):
        out = _app_home() / "sampler_instruments"
    else:
        out = Path(tempfile.gettempdir()) / "hypnodaw_sampler_instruments"
    out.mkdir(parents=True, exist_ok=True)
    return out


# ---------------------------------------------------------------------------
# Human-first separated-stem guard
# ---------------------------------------------------------------------------

def is_separated_stem(
    path: str | Path | None = None,
    *,
    source_kind: str = "",
    track_name: str = "",
    clip_name: str = "",
    meta: dict[str, Any] | None = None,
) -> tuple[bool, str]:
    """Return ``(True, reason)`` if the source appears to be a Demucs / AI-separated stem."""
    m = meta if isinstance(meta, dict) else {}
    if m.get("is_separated_stem") is True or m.get("demucs") is True or m.get("separated") is True:
        return True, "this clip is marked as an AI-separated stem"
    sk = str(source_kind or m.get("source_kind") or m.get("origin") or "").strip().lower()
    if sk in _SEPARATED_SOURCE_KINDS or "demucs" in sk or "separated" in sk:
        return True, f"source kind '{sk}' is an AI-separated stem"

    if path:
        from hypnomix.app import daw_stems as DS
        why = DS.separated_stem_reason(path)
        if why:
            return True, why

    for label_kind, text in (("track", track_name), ("clip", clip_name)):
        t = str(text or "").strip()
        if _SEPARATED_NAME_RE.match(t):
            return True, f"the {label_kind} name ('{t}') looks like an AI-separated stem"

    return False, ""


def check_human_first_source(
    paths: list[str | Path],
    *,
    source_kind: str = "",
    track_name: str = "",
    clip_name: str = "",
    meta: dict[str, Any] | None = None,
    allow_separated_stems: bool = False,
) -> None:
    """Enforce the human-first rule: refuse Demucs/separated stems unless explicitly overridden."""
    if allow_separated_stems:
        return
    flagged, why = is_separated_stem(
        None, source_kind=source_kind, track_name=track_name, clip_name=clip_name, meta=meta
    )
    if flagged:
        raise ValueError(
            f"Human-first guard: refused because {why}. "
            "Build sampler instruments from your own recorded clips or tracks (pass allow_separated_stems=True only if you explicitly want to slice a separated stem)."
        )
    for p in paths:
        flagged_p, why_p = is_separated_stem(p)
        if flagged_p:
            raise ValueError(
                f"Human-first guard: refused '{Path(p).name}' because {why_p}. "
                "Build sampler instruments from your own recorded clips or tracks (pass allow_separated_stems=True only if you explicitly want to slice a separated stem)."
            )


# ---------------------------------------------------------------------------
# Audio loading (single clip or whole track stitched non-destructively)
# ---------------------------------------------------------------------------

def _header_seconds(path: Path) -> float | None:
    """How long a file is by its header alone, without reading its audio; None when that cannot be told."""
    try:
        import soundfile as sf
        info = sf.info(str(path))
        if info.samplerate > 0 and info.frames >= 0:
            return info.frames / info.samplerate
    except Exception:
        pass
    from hypnomix.core import tools
    got = tools.media_info(path, timeout=15)["duration"]      # m4a and the like
    return got if got is not None and math.isfinite(got) else None


def _too_long(what: str) -> ValueError:
    hint = "select a shorter section or clip" if what == "Track" else "trim or select a shorter region first"
    return ValueError(f"{what} is longer than {int(MAX_AUDIO_SECONDS)} s; {hint}.")


def load_source_audio(
    *,
    path: str | Path | None = None,
    clips: list[dict[str, Any]] | None = None,
    samples: Any = None,
    sr: int | None = None,
    allow_separated_stems: bool = False,
    source_kind: str = "",
    track_name: str = "",
    clip_name: str = "",
    meta: dict[str, Any] | None = None,
) -> tuple[np.ndarray, int, dict[str, Any]]:
    """Load either a single audio clip, a whole track of clips, or an in-memory buffer.

    Returns ``(stereo_float32, sample_rate, source_info)``. Never alters any original file.
    """
    clip_list = [c for c in (clips or []) if isinstance(c, dict) and c.get("path")]

    if clip_list:
        paths = [Path(c["path"]).expanduser() for c in clip_list]
        check_human_first_source(
            paths,
            source_kind=source_kind,
            track_name=track_name,
            clip_name=clip_name,
            meta=meta,
            allow_separated_stems=allow_separated_stems,
        )
        for p in paths:
            if not p.is_file():
                raise FileNotFoundError(f"Track clip file not found: {p}")

        # Refused by the files' headers, before any audio is read into memory
        starts = [max(0.0, float(c.get("start_sec") or 0.0)) for c in clip_list]
        lengths = [_header_seconds(p) or 0.0 for p in paths]
        whole = max(a + n for a, n in zip(starts, lengths)) if any(starts) else sum(lengths)
        if whole > MAX_AUDIO_SECONDS or max(lengths) > MAX_AUDIO_SECONDS:
            raise _too_long("Track")

        target_sr = int(sr) if sr and int(sr) >= 8000 else None
        loaded: list[tuple[np.ndarray, int, float, float, str]] = []
        for c, p in zip(clip_list, paths):
            y, file_sr = CA.load(p, sr=target_sr, dtype=np.float32)
            if target_sr is None:
                target_sr = int(file_sr)
            st = CA.as_stereo(y).astype(np.float32)
            start_s = max(0.0, float(c.get("start_sec") or 0.0))
            gain_db = _clamp(float(c.get("gain_db") or 0.0), -60.0, 24.0)
            loaded.append((st, target_sr, start_s, gain_db, str(p)))

        assert target_sr is not None
        # Stitch clips sequentially or by explicit start_sec timeline offsets
        use_offsets = any(item[2] > 0.0 for item in loaded)
        if use_offsets:
            end_samples = max(int(round(item[2] * target_sr)) + item[0].shape[0] for item in loaded)
            max_frames = int(MAX_AUDIO_SECONDS * target_sr)
            if end_samples > max_frames:
                raise _too_long("Track")
            buf = np.zeros((end_samples, 2), dtype=np.float32)
            for st, _, start_s, gain_db, _ in loaded:
                pos = int(round(start_s * target_sr))
                gain = float(10.0 ** (gain_db / 20.0))
                CA.place(buf, st, pos, fade_in=min(64, st.shape[0] // 8), fade_out=min(64, st.shape[0] // 8), gain=gain)
        else:
            total_frames = sum(item[0].shape[0] for item in loaded)
            max_frames = int(MAX_AUDIO_SECONDS * target_sr)
            if total_frames > max_frames:
                raise _too_long("Track")
            parts = []
            for st, _, _, gain_db, _ in loaded:
                gain = float(10.0 ** (gain_db / 20.0))
                parts.append((st * gain).astype(np.float32))
            buf = np.concatenate(parts, axis=0)

        buf = CA.peak_guard(buf, ceiling_db=-0.5, sr=target_sr).astype(np.float32)
        name = str(track_name or clip_name or Path(loaded[0][4]).stem).strip() or "Track"
        return buf, target_sr, {
            "scope": "track",
            "name": name,
            "source_path": str(paths[0]),
            "clip_paths": [str(p) for p in paths],
            "clip_count": len(paths),
        }

    if path:
        p = Path(path).expanduser()
        check_human_first_source(
            [p],
            source_kind=source_kind,
            track_name=track_name,
            clip_name=clip_name,
            meta=meta,
            allow_separated_stems=allow_separated_stems,
        )
        if not p.is_file():
            raise FileNotFoundError(f"Audio clip not found: {p}")
        if (_header_seconds(p) or 0.0) > MAX_AUDIO_SECONDS:
            raise _too_long("Clip")
        y, file_sr = CA.load(p, sr=int(sr) if sr else None, dtype=np.float32)
        st = CA.as_stereo(y).astype(np.float32)
        if st.shape[0] > int(MAX_AUDIO_SECONDS * file_sr):
            raise _too_long("Clip")
        name = str(clip_name or track_name or p.stem).strip() or p.stem
        return st, int(file_sr), {
            "scope": "clip",
            "name": name,
            "source_path": str(p.resolve()),
            "clip_paths": [str(p.resolve())],
            "clip_count": 1,
        }

    if samples is not None:
        check_human_first_source(
            [],
            source_kind=source_kind,
            track_name=track_name,
            clip_name=clip_name,
            meta=meta,
            allow_separated_stems=allow_separated_stems,
        )
        arr = np.asarray(samples, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr[:, None]
        if arr.ndim != 2 or arr.shape[0] < 64:
            raise ValueError("Audio buffer is too short to slice (need at least 64 samples).")
        rate = int(sr or 48000)
        if rate < 8000 or rate > 192000:
            raise ValueError("Sample rate must be between 8,000 and 192,000 Hz.")
        if arr.shape[0] > int(MAX_AUDIO_SECONDS * rate):
            raise _too_long("Clip")
        st = CA.as_stereo(arr).astype(np.float32)
        name = str(clip_name or track_name or "Clip").strip() or "Clip"
        return st, rate, {
            "scope": "clip",
            "name": name,
            "source_path": "",
            "clip_paths": [],
            "clip_count": 1,
        }

    raise ValueError("Provide a clip 'path', a track 'clips' list, or 'samples' to slice.")


# ---------------------------------------------------------------------------
# Audio analysis, AI mode suggestion, and transient/note/beat slicing
# ---------------------------------------------------------------------------

def _snap_zero_crossing(mono: np.ndarray, idx: int, sr: int, search_ms: float = 3.0) -> int:
    n = mono.size
    if n < 4:
        return max(0, min(n - 1, idx))
    idx = max(0, min(n - 1, int(idx)))
    win = max(8, int(sr * search_ms * 0.001))
    lo = max(1, idx - win)
    hi = min(n - 1, idx + max(4, win // 3))
    seg = mono[lo - 1 : hi + 1]
    cross = np.where(((seg[:-1] <= 0.0) & (seg[1:] > 0.0)) | ((seg[:-1] >= 0.0) & (seg[1:] < 0.0)))[0]
    if cross.size == 0:
        return idx
    abs_pos = cross + lo
    # Prefer walking slightly backward so we never clip the front of a transient
    earlier = abs_pos[abs_pos <= idx]
    if earlier.size > 0:
        return int(earlier[-1])
    return int(abs_pos[int(np.argmin(np.abs(abs_pos - idx)))])


def _apply_click_free_fades(seg: np.ndarray, sr: int, fade_in_ms: float = 1.5, fade_out_ms: float = 6.0) -> np.ndarray:
    out = np.array(seg, dtype=np.float32, copy=True)
    n = out.shape[0]
    if n < 8:
        return out
    fi = min(n // 4, max(4, int(round(sr * fade_in_ms * 0.001))))
    fo = min(n // 3, max(8, int(round(sr * fade_out_ms * 0.001))))
    if fi > 1:
        out[:fi] *= CA.fade_curve(fi, "in").astype(np.float32)[:, None]
    if fo > 1:
        out[-fo:] *= CA.fade_curve(fo, "out").astype(np.float32)[:, None]
    return out


def compute_peaks(stereo: np.ndarray, bins: int = DEFAULT_PEAKS_BINS) -> list[float]:
    """Compute normalized [0..1] amplitude peaks for the chat slices card."""
    mono = np.mean(np.abs(stereo), axis=1) if stereo.ndim == 2 else np.abs(stereo)
    n = mono.size
    if n == 0:
        return [0.0] * max(16, min(bins, 400))
    k = max(16, min(int(bins), 400))
    edges = np.linspace(0, n, k + 1, dtype=int)
    vals = [float(np.max(mono[a:b])) if b > a else 0.0 for a, b in zip(edges[:-1], edges[1:])]
    top = max(vals) if vals else 0.0
    if top <= 1e-9:
        return [0.0] * k
    return [round(min(1.0, max(0.0, v / top)), 3) for v in vals]


def suggest_slice_mode(stereo: np.ndarray, sr: int, *, bpm: float = 120.0) -> dict[str, Any]:
    """Inspect audio to recommend the best slice mode, sensitivity, and target count."""
    from hypnomix.studio import audio_to_midi as A2M

    mono = np.mean(stereo, axis=1).astype(np.float64)
    n = mono.size
    sec = n / float(sr)
    rms = float(np.sqrt(np.mean(mono * mono)) + 1e-9)
    peak = float(np.max(np.abs(mono)) + 1e-9)
    crest_db = 20.0 * math.log10(peak / rms)

    # Check onset density & regularity
    onsets = A2M._detect_onsets(mono, sr, min_gap_sec=0.06, threshold_sigma=1.3)
    iois = np.diff(onsets) if len(onsets) >= 3 else np.array([], dtype=np.float64)
    ioi_cv = float(np.std(iois) / (np.mean(iois) + 1e-6)) if iois.size >= 2 else 1.0

    # Check pitch stability across up to 8 windows
    pitched_windows = 0
    distinct_pitches: set[int] = set()
    n_win = min(8, max(1, int(sec * 2.0)))
    step = max(1, n // n_win)
    for i in range(n_win):
        seg = mono[i * step : min(n, (i + 1) * step)]
        p, conf = A2M._estimate_pitch_autocorr(seg, sr)
        if p is not None and conf >= 0.45:
            pitched_windows += 1
            distinct_pitches.add(p)
    pitched_ratio = pitched_windows / float(max(1, n_win))

    # Measure percussive sparsity (duty cycle of 10 ms frames above 25% of peak frame RMS)
    hop_10ms = max(64, int(round(sr * 0.01)))
    n_f10 = n // hop_10ms
    if n_f10 >= 4:
        fr_rms = np.sqrt(np.mean(mono[: n_f10 * hop_10ms].reshape(n_f10, hop_10ms) ** 2, axis=1))
        top_fr = float(np.max(fr_rms)) + 1e-9
        active_duty = float(np.mean(fr_rms >= 0.25 * top_fr))
    else:
        active_duty = 1.0

    bpm_c = _clamp(float(bpm or 120.0), 40.0, 240.0)
    beats_total = sec * (bpm_c / 60.0)

    if (crest_db >= 12.0 and active_duty < 0.42) or (crest_db >= 11.5 and pitched_ratio < 0.5):
        mode = "transients"
        sensitivity = 0.55
        rec_count = int(_clamp(len(onsets), 4, 32))
        reason = "Sharp attacks detected — slicing at transients keeps every hit punchy."
    elif pitched_ratio >= 0.55 and len(distinct_pitches) >= 2:
        mode = "notes"
        sensitivity = 0.5
        rec_count = int(_clamp(max(len(distinct_pitches), len(onsets)), 4, 32))
        reason = "Clear pitched phrases detected — slicing by notes separates each musical note."
    elif ioi_cv < 0.28 and beats_total >= 2.0:
        mode = "beats"
        sensitivity = 0.5
        rec_count = int(_clamp(round(beats_total * 2.0), 4, 32))
        reason = "Steady rhythmic groove detected — slicing by beats maps clean rhythmic chops."
    else:
        mode = "transients"
        sensitivity = 0.5
        rec_count = int(_clamp(max(len(onsets), round(beats_total)), 4, 32))
        reason = "Balanced audio — starting with transient slices; you can switch to Notes or Beats anytime."

    return {
        "mode": mode,
        "sensitivity": round(sensitivity, 2),
        "recommended_count": rec_count,
        "reason": reason,
        "metrics": {
            "seconds": round(sec, 3),
            "crest_db": round(crest_db, 2),
            "active_duty": round(active_duty, 2),
            "pitched_ratio": round(pitched_ratio, 2),
            "distinct_pitches": len(distinct_pitches),
            "detected_onsets": len(onsets),
        },
    }


def _slice_transients(
    stereo: np.ndarray,
    sr: int,
    *,
    sensitivity: float = 0.5,
    max_slices: int = 16,
    target_count: int | None = None,
) -> list[int]:
    """Return sorted sample indices for transient cut points (always includes first sound)."""
    from hypnomix.studio import audio_to_midi as A2M

    mono = np.mean(stereo, axis=1).astype(np.float64)
    n = mono.size
    if n < 128:
        return [0]

    sens = _clamp(float(sensitivity), 0.0, 1.0)
    # Higher sensitivity -> lower threshold sigma and shorter minimum gap
    sigma = 2.4 - sens * 1.8  # 2.4 down to 0.6
    min_gap_sec = 0.14 - sens * 0.10  # 140 ms down to 40 ms
    limit = max(MIN_SLICES, min(MAX_ZONES, int(target_count or max_slices or 16)))

    cuts_sec = A2M._detect_onsets(mono, sr, min_gap_sec=max(0.03, min_gap_sec), threshold_sigma=max(0.45, sigma))
    raw_samples = [int(round(t * sr)) for t in cuts_sec if 0 <= int(round(t * sr)) < n - 32]

    # Also complement with CA.onset_slices when looking for more slices
    if len(raw_samples) < limit:
        try:
            extra = [s for s, _ in CA.onset_slices(stereo, sr, min_ms=max(35.0, min_gap_sec * 1000.0), snap_ms=3.0)]
            raw_samples.extend(extra)
        except Exception:
            pass

    snapped = sorted({_snap_zero_crossing(mono, pos, sr, search_ms=3.0) for pos in raw_samples if 0 <= pos < n - 32})
    if not snapped or snapped[0] > int(0.03 * sr):
        snapped.insert(0, 0)

    # Deduplicate points closer than 25 ms
    min_sep = max(64, int(sr * 0.025))
    deduped: list[int] = []
    for p in snapped:
        if not deduped or p - deduped[-1] >= min_sep:
            deduped.append(p)

    # If user explicitly asked for a higher target_count than detected transients, subdivide longest spans cleanly
    if target_count is not None and len(deduped) < limit:
        deduped = _expand_cuts_to_count(deduped, n, mono, sr, limit)
    elif len(deduped) > limit:
        deduped = _thin_cuts_by_energy(deduped, mono, sr, limit)

    return deduped


def _slice_notes(
    stereo: np.ndarray,
    sr: int,
    *,
    sensitivity: float = 0.5,
    max_slices: int = 16,
    target_count: int | None = None,
) -> list[int]:
    """Return sorted sample indices at note starts and melodic pitch changes."""
    from hypnomix.studio import audio_to_midi as A2M

    mono = np.mean(stereo, axis=1).astype(np.float64)
    n = mono.size
    if n < 256:
        return [0]

    sens = _clamp(float(sensitivity), 0.0, 1.0)
    limit = max(MIN_SLICES, min(MAX_ZONES, int(target_count or max_slices or 16)))

    # 1. Start from note onsets
    onset_sec = A2M._detect_onsets(mono, sr, min_gap_sec=0.07 - sens * 0.03, threshold_sigma=2.0 - sens * 1.2)
    cuts: list[int] = [int(round(t * sr)) for t in onset_sec if 0 <= int(round(t * sr)) < n - 32]

    # 2. Scan pitch across ~70 ms frames to catch legato pitch changes without sharp transients
    hop = max(512, int(sr * (0.09 - sens * 0.04)))
    win = max(1024, int(sr * 0.08))
    prev_pitch: int | None = None
    global_rms = float(np.sqrt(np.mean(mono * mono)) + 1e-9)
    for pos in range(0, max(1, n - win), hop):
        seg = mono[pos : pos + win]
        seg_rms = float(np.sqrt(np.mean(seg * seg)))
        if seg_rms < global_rms * 0.08:
            prev_pitch = None
            continue
        pitch, conf = A2M._estimate_pitch_autocorr(seg, sr)
        if pitch is not None and conf >= (0.48 - sens * 0.15):
            if prev_pitch is not None and abs(pitch - prev_pitch) >= 1:
                cuts.append(pos)
            prev_pitch = pitch

    snapped = sorted({_snap_zero_crossing(mono, pos, sr, search_ms=3.0) for pos in cuts if 0 <= pos < n - 32})
    if not snapped or snapped[0] > int(0.03 * sr):
        snapped.insert(0, 0)

    min_sep = max(128, int(sr * 0.045))
    deduped: list[int] = []
    for p in snapped:
        if not deduped or p - deduped[-1] >= min_sep:
            deduped.append(p)

    if target_count is not None and len(deduped) < limit:
        deduped = _expand_cuts_to_count(deduped, n, mono, sr, limit)
    elif len(deduped) > limit:
        deduped = _thin_cuts_by_energy(deduped, mono, sr, limit)
    return deduped


def _slice_beats(
    stereo: np.ndarray,
    sr: int,
    *,
    bpm: float = 120.0,
    sensitivity: float = 0.5,
    max_slices: int = 16,
    target_count: int | None = None,
) -> list[int]:
    """Return sorted sample indices aligned to musical beats or subdivisions."""
    mono = np.mean(stereo, axis=1).astype(np.float64)
    n = mono.size
    if n < 128:
        return [0]

    bpm_c = _clamp(float(bpm or 120.0), 40.0, 240.0)
    beat_sec = 60.0 / bpm_c
    total_sec = n / float(sr)
    limit = max(MIN_SLICES, min(MAX_ZONES, int(target_count or max_slices or 16)))

    if target_count is not None:
        # Pick clean power-of-two beat division closest to requested count, or exact even divisions
        desired_step = total_sec / float(max(1, limit))
        divs = [4.0, 2.0, 1.0, 0.5, 0.25, 0.125]
        best_div = min(divs, key=lambda d: abs((total_sec / (d * beat_sec)) - limit))
        step_sec = best_div * beat_sec
        raw_count = int(math.floor(total_sec / max(0.02, step_sec) + 1e-6))
        if abs(raw_count - limit) > max(2, limit // 4):
            step_sec = desired_step
    else:
        sens = _clamp(float(sensitivity), 0.0, 1.0)
        # Sensitivity maps to subdivision: low=2 beats, mid=1 beat, high=1/2 or 1/4 beat
        div = 2.0 if sens < 0.25 else (1.0 if sens < 0.55 else (0.5 if sens < 0.8 else 0.25))
        step_sec = beat_sec * div

    step_samples = max(64, int(round(step_sec * sr)))
    cuts: list[int] = [0]
    pos = step_samples
    while pos < n - max(32, step_samples // 4) and len(cuts) < limit:
        cuts.append(_snap_zero_crossing(mono, pos, sr, search_ms=3.0))
        pos += step_samples

    cuts = sorted(set(cuts))
    if target_count is not None and len(cuts) < limit:
        cuts = _expand_cuts_to_count(cuts, n, mono, sr, limit)
    return cuts[:limit]


def _thin_cuts_by_energy(cuts: list[int], mono: np.ndarray, sr: int, limit: int) -> list[int]:
    """Keep cut 0 plus the (limit - 1) strongest attack cuts, returned in chronological order."""
    if len(cuts) <= limit:
        return list(cuts)
    win = max(64, int(sr * 0.025))
    scored = []
    for c in cuts[1:]:
        seg = mono[c : min(mono.size, c + win)]
        before = mono[max(0, c - win) : c]
        e_after = float(np.sqrt(np.mean(seg * seg))) if seg.size else 0.0
        e_before = float(np.sqrt(np.mean(before * before))) if before.size else 0.0
        scored.append((e_after - 0.5 * e_before, c))
    scored.sort(key=lambda x: x[0], reverse=True)
    kept = [cuts[0]] + [c for _, c in scored[: max(0, limit - 1)]]
    return sorted(set(kept))


def _expand_cuts_to_count(cuts: list[int], n: int, mono: np.ndarray, sr: int, target: int) -> list[int]:
    """Subdivide the longest segments cleanly at zero crossings until we reach target slices."""
    cur = sorted(set(cuts))
    if not cur:
        cur = [0]
    min_seg = max(64, n // max(target * 2, 16))
    while len(cur) < target:
        bounds = cur + [n]
        longest_idx = -1
        longest_len = 0
        for i in range(len(cur)):
            span = bounds[i + 1] - bounds[i]
            if span > longest_len and span >= 2 * min_seg:
                longest_len = span
                longest_idx = i
        if longest_idx < 0:
            break
        mid = bounds[longest_idx] + longest_len // 2
        snapped = _snap_zero_crossing(mono, mid, sr, search_ms=2.0)
        if snapped <= bounds[longest_idx] or snapped >= bounds[longest_idx + 1]:
            snapped = mid
        if snapped in cur:
            break
        cur.append(snapped)
        cur.sort()
    return cur[:target]


def compute_slice_points(
    stereo: np.ndarray,
    sr: int,
    *,
    mode: str = "auto",
    bpm: float = 120.0,
    sensitivity: float | None = None,
    max_slices: int = 16,
    target_count: int | None = None,
) -> dict[str, Any]:
    """Slice ``stereo`` audio and return cut times, sample ranges, peaks, and suggestion info."""
    if stereo.shape[0] < 64:
        raise ValueError("Audio is too short to slice.")
    rms = float(np.sqrt(np.mean(stereo * stereo)))
    if not math.isfinite(rms) or rms < 1e-5:
        raise ValueError("Audio is silent; select a clip or track with sound before slicing.")

    suggestion = suggest_slice_mode(stereo, sr, bpm=bpm)
    req_mode = str(mode or "auto").strip().lower()
    if req_mode == "auto" or not req_mode:
        chosen_mode = suggestion["mode"]
    elif req_mode in SLICE_MODES:
        chosen_mode = req_mode
    else:
        raise ValueError(f"mode must be 'auto' or one of {', '.join(SLICE_MODES)} (got {mode!r})")

    sens = suggestion["sensitivity"] if sensitivity is None else _clamp(float(sensitivity), 0.0, 1.0)
    limit = max(MIN_SLICES, min(MAX_ZONES, int(max_slices or 16)))
    t_cnt = max(MIN_SLICES, min(MAX_ZONES, int(target_count))) if target_count is not None else None

    if chosen_mode == "transients":
        starts = _slice_transients(stereo, sr, sensitivity=sens, max_slices=limit, target_count=t_cnt)
    elif chosen_mode == "notes":
        starts = _slice_notes(stereo, sr, sensitivity=sens, max_slices=limit, target_count=t_cnt)
    else:
        starts = _slice_beats(stereo, sr, bpm=bpm, sensitivity=sens, max_slices=limit, target_count=t_cnt)

    n = stereo.shape[0]
    total_sec = round(n / float(sr), 4)
    starts = sorted({max(0, min(n - 1, int(s))) for s in starts})
    if not starts:
        starts = [0]

    slices: list[dict[str, Any]] = []
    cuts_sec: list[float] = []
    for idx, s in enumerate(starts):
        e = starts[idx + 1] if idx + 1 < len(starts) else n
        if e <= s:
            continue
        s_sec = round(s / float(sr), 4)
        e_sec = round(e / float(sr), 4)
        cuts_sec.append(s_sec)
        slices.append({
            "index": len(slices),
            "start_sample": s,
            "end_sample": e,
            "start_sec": s_sec,
            "end_sec": e_sec,
            "duration_sec": round((e - s) / float(sr), 4),
            "start_frac": round(s / float(n), 6),
            "end_frac": round(e / float(n), 6),
        })

    return {
        "mode": chosen_mode,
        "mode_label": SLICE_MODE_LABELS[chosen_mode],
        "recommended_mode": suggestion["mode"],
        "reason": suggestion["reason"],
        "sensitivity": round(sens, 2),
        "seconds": total_sec,
        "sr": int(sr),
        "frames": int(n),
        "peaks": compute_peaks(stereo),
        "cuts": cuts_sec,
        "slices": slices,
        "metrics": suggestion["metrics"],
    }


# ---------------------------------------------------------------------------
# HypnoSampler Zone State Serialization & Large-Zone Persistence (up to 64+)
# ---------------------------------------------------------------------------

def normalize_zone(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize one HypnoSampler zone dict to canonical fields and safe numeric bounds."""
    lo_key = int(_clamp(round(float(raw.get("lo_key", raw.get("loKey", raw.get("note", 36))))), 0, 127))
    hi_key = int(_clamp(round(float(raw.get("hi_key", raw.get("hiKey", lo_key)))), lo_key, 127))
    root_key = int(_clamp(round(float(raw.get("root_key", raw.get("rootKey", lo_key)))), 0, 127))
    lo_vel = int(_clamp(round(float(raw.get("lo_vel", raw.get("loVel", 0)))), 0, 127))
    hi_vel = int(_clamp(round(float(raw.get("hi_vel", raw.get("hiVel", 127)))), lo_vel, 127))
    rr_group = int(_clamp(round(float(raw.get("rr_group", raw.get("rrGroup", 0)))), 0, 16))
    rr_idx = int(_clamp(round(float(raw.get("rr_idx", raw.get("rrIdx", 0)))), 0, 15))
    gain_db = round(_clamp(float(raw.get("gain_db", raw.get("gainDb", 0.0))), -60.0, 24.0), 2)
    pan = round(_clamp(float(raw.get("pan", 0.0)), -1.0, 1.0), 3)
    tune_cents = round(_clamp(float(raw.get("tune_cents", raw.get("tuneCents", 0.0))), -4800.0, 4800.0), 1)
    start = round(_clamp(float(raw.get("start", 0.0)), 0.0, 0.9999), 6)
    end = round(_clamp(float(raw.get("end", 1.0)), min(1.0, start + 0.0001), 1.0), 6)
    raw_loop = raw.get("loop", 0)
    if isinstance(raw_loop, bool):
        loop = 1 if raw_loop else 0
    else:
        lv = int(round(float(raw_loop)))
        loop = -1 if lv < 0 else (1 if lv > 0 else 0)
    path = re.sub(r"[\r\n|]+", "", str(raw.get("path", raw.get("file", "")) or "")).strip()
    choke = int(_clamp(round(float(raw.get("choke_group", raw.get("chokeGroup", 0)))), 0, 16))
    return {
        "path": path,
        "lo_key": lo_key,
        "hi_key": hi_key,
        "root_key": root_key,
        "lo_vel": lo_vel,
        "hi_vel": hi_vel,
        "rr_group": rr_group,
        "rr_idx": rr_idx,
        "gain_db": gain_db,
        "pan": pan,
        "tune_cents": tune_cents,
        "start": start,
        "end": end,
        "loop": loop,
        "choke_group": choke,
    }


def serialize_zones(zones: list[dict[str, Any]], *, max_zones: int = MAX_ZONES) -> str:
    """Serialize HypnoSampler zones to exact 14-field pipe-delimited ``urn:hypnomix:sampler:zones`` text.

    Format per line (matching ``hx-sampler.lv2`` and ``sampler_ui.js``):
    ``path|lo_key|hi_key|root_key|lo_vel|hi_vel|rr_group|rr_idx|gain_db|pan|tune_cents|start|end|loop``
    """
    lines: list[str] = []
    cap = max(1, int(max_zones))
    for raw in (zones or [])[:cap]:
        z = normalize_zone(raw)
        lines.append("|".join([
            z["path"],
            str(z["lo_key"]),
            str(z["hi_key"]),
            str(z["root_key"]),
            str(z["lo_vel"]),
            str(z["hi_vel"]),
            str(z["rr_group"]),
            str(z["rr_idx"]),
            f"{z['gain_db']:.2f}",
            f"{z['pan']:.3f}",
            f"{z['tune_cents']:.1f}",
            f"{z['start']:.6f}",
            f"{z['end']:.6f}",
            str(z["loop"]),
        ]))
    return "\n".join(lines)


def parse_zones(text: str, *, max_zones: int = MAX_ZONES) -> list[dict[str, Any]]:
    """Parse 14-field pipe-delimited ``urn:hypnomix:sampler:zones`` text (or JSON list) back to zone dicts."""
    raw = str(text or "").strip()
    if not raw:
        return []
    cap = max(1, int(max_zones))
    if raw[0] in "[{":
        try:
            obj = json.loads(raw)
            arr = obj if isinstance(obj, list) else (obj.get("zones") or obj.get("pads") or [])
            return [normalize_zone(z) for z in arr[:cap] if isinstance(z, dict)]
        except ValueError:
            pass

    out: list[dict[str, Any]] = []
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if len(out) >= cap:
            break
        parts = s.split("|")

        def _num(i: int, default: float) -> float:
            if i >= len(parts) or parts[i] == "":
                return default
            try:
                v = float(parts[i])
                return v if math.isfinite(v) else default
            except ValueError:
                return default

        out.append(normalize_zone({
            "path": parts[0],
            "lo_key": _num(1, 0),
            "hi_key": _num(2, 127),
            "root_key": _num(3, 60),
            "lo_vel": _num(4, 0),
            "hi_vel": _num(5, 127),
            "rr_group": _num(6, 0),
            "rr_idx": _num(7, 0),
            "gain_db": _num(8, 0.0),
            "pan": _num(9, 0.0),
            "tune_cents": _num(10, 0.0),
            "start": _num(11, 0.0),
            "end": _num(12, 1.0),
            "loop": _num(13, 0),
        }))
    return out


def encode_lv2_zone_state_xml(zones: list[dict[str, Any]]) -> str:
    """Encode zones into an LV2 ``<Value property="urn:hypnomix:sampler:zones" .../>`` element without truncation."""
    zones_text = serialize_zones(zones)
    escaped = xml_escape.escape(zones_text, {'"': "&quot;", "\n": "&#10;"})
    return (
        f'<Value property="{SAMPLER_ZONES_URI}" '
        f'type="http://lv2plug.in/ns/ext/atom#String" value="{escaped}"/>'
    )


def decode_lv2_zone_state_xml(xml_fragment: str) -> list[dict[str, Any]]:
    """Decode zones back from an LV2 XML ``<Value property="urn:hypnomix:sampler:zones" .../>`` element."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(f"<State>{xml_fragment}</State>")
    for el in root.findall(".//Value"):
        if el.attrib.get("property") == SAMPLER_ZONES_URI:
            val = el.attrib.get("value", "")
            return parse_zones(val)
    return []


def save_zone_state(
    out_dir: str | Path,
    zones: list[dict[str, Any]],
    *,
    name: str = "Sliced Sampler",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Save full HypnoSampler zone state cleanly to disk (supports 48-64+ zones with zero truncation).

    Writes three synchronized, atomic files inside ``out_dir``:
      1. ``sampler_state.json`` — canonical HypnoMix zone state (with schema version, metadata, zones, zonesText)
      2. ``zones.txt`` — exact 14-field pipe-delimited ``urn:hypnomix:sampler:zones`` string
      3. ``kit.json`` — native HypnoSampler CLAP/VST3/AU manifest (``zones`` + ``pads``)
    """
    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    clean_zones = [normalize_zone(z) for z in (zones or [])[:MAX_ZONES]]
    zones_text = serialize_zones(clean_zones)

    state_doc = {
        "schema": "hypnosampler_zone_state_v1",
        "plugin_uri": SAMPLER_UID,
        "property_uri": SAMPLER_ZONES_URI,
        "name": str(name or "Sliced Sampler"),
        "zone_count": len(clean_zones),
        "zones": clean_zones,
        "zones_text": zones_text,
        "metadata": dict(metadata or {}),
    }
    state_path = _atomic_write_text(dest / "sampler_state.json", json.dumps(state_doc, indent=2))
    zones_path = _atomic_write_text(dest / "zones.txt", zones_text + ("\n" if zones_text else ""))

    # Native HypnoSampler CLAP/VST3/AU kit.json format
    kit_zones = []
    for idx, z in enumerate(clean_zones):
        kit_zones.append({
            "index": idx,
            "note": z["root_key"],
            "lo_key": z["lo_key"],
            "hi_key": z["hi_key"],
            "root_key": z["root_key"],
            "lo_vel": z["lo_vel"],
            "hi_vel": z["hi_vel"],
            "file": z["path"],
            "path": z["path"],
            "gain_db": z["gain_db"],
            "pan": z["pan"],
            "tune_cents": z["tune_cents"],
            "start": z["start"],
            "end": z["end"],
            "loop": z["loop"],
            "choke_group": z["choke_group"],
            "one_shot": 1 if z["loop"] == 0 else 0,
        })
    kit_doc = {
        "ok": True,
        "format": "hypnosampler_zones_v1",
        "name": str(name or "Sliced Sampler"),
        "zone_count": len(kit_zones),
        "zones": kit_zones,
        "zones_text": zones_text,
    }
    kit_path = _atomic_write_text(dest / "kit.json", json.dumps(kit_doc, indent=2))

    return {
        "state_path": str(state_path),
        "zones_path": str(zones_path),
        "kit_path": str(kit_path),
        "zone_count": len(clean_zones),
        "zones": clean_zones,
        "zones_text": zones_text,
        "lv2_xml": encode_lv2_zone_state_xml(clean_zones),
    }


def load_zone_state(path_or_dir: str | Path) -> dict[str, Any]:
    """Reload a saved HypnoSampler zone state from ``sampler_state.json``, ``zones.txt``, ``kit.json``, or a directory."""
    p = Path(path_or_dir)
    if p.is_dir():
        for cand in ("sampler_state.json", "kit.json", "zones.txt"):
            if (p / cand).is_file():
                p = p / cand
                break
    if not p.is_file():
        raise FileNotFoundError(f"Saved HypnoSampler zone state not found: {p}")

    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        doc = json.loads(text)
        zones_raw = doc.get("zones")
        if isinstance(zones_raw, list) and zones_raw:
            zones = [normalize_zone(z) for z in zones_raw[:MAX_ZONES]]
        else:
            zones = parse_zones(doc.get("zones_text", ""))
        return {
            "name": str(doc.get("name") or p.parent.name),
            "zone_count": len(zones),
            "zones": zones,
            "zones_text": serialize_zones(zones),
            "metadata": dict(doc.get("metadata") or {}),
            "state_path": str(p),
        }

    zones = parse_zones(text)
    return {
        "name": p.parent.name,
        "zone_count": len(zones),
        "zones": zones,
        "zones_text": serialize_zones(zones),
        "metadata": {},
        "state_path": str(p),
    }


# ---------------------------------------------------------------------------
# Mapping slices to MIDI keys/pads & building a real HypnoSampler instrument
# ---------------------------------------------------------------------------

def map_slices_to_zones(
    slices: list[dict[str, Any]],
    *,
    sample_path: str,
    slice_wav_paths: list[str] | None = None,
    base_note: int = DEFAULT_BASE_NOTE,
    layout: str = "pads",
    choke_group: int = 1,
    preserve_slice_offsets: bool = False,
) -> list[dict[str, Any]]:
    """Map ordered slices onto consecutive MIDI keys/pads (up to 64 zones).

    - When ``slice_wav_paths`` is provided and ``preserve_slice_offsets`` is False, each zone points
      to its clean per-slice WAV (``start=0.0, end=1.0``).
    - When ``preserve_slice_offsets`` is True (or no per-slice WAVs were written), every zone points
      to ``sample_path`` with exact fractional ``start`` and ``end`` markers in ``[0, 1]``.
    """
    lay = str(layout or "pads").strip().lower()
    if lay not in SLICE_LAYOUTS:
        lay = "pads"
    count = min(MAX_ZONES, len(slices))
    if count == 0:
        return []
    bn = int(_clamp(int(base_note), 0, max(0, 127 - count + 1)))

    zones: list[dict[str, Any]] = []
    for idx, sl in enumerate(slices[:count]):
        note = min(127, bn + idx)
        use_slice_file = (
            not preserve_slice_offsets
            and slice_wav_paths is not None
            and idx < len(slice_wav_paths)
            and bool(slice_wav_paths[idx])
        )
        z_path = slice_wav_paths[idx] if use_slice_file else str(sample_path or "")
        z_start = 0.0 if use_slice_file else float(sl.get("start_frac", 0.0))
        z_end = 1.0 if use_slice_file else float(sl.get("end_frac", 1.0))
        if z_end <= z_start:
            z_end = min(1.0, z_start + 0.001)

        zones.append(normalize_zone({
            "path": z_path,
            "lo_key": note,
            "hi_key": note,
            "root_key": note,
            "lo_vel": 0,
            "hi_vel": 127,
            "rr_group": 0,
            "rr_idx": 0,
            "gain_db": float(sl.get("gain_db", 0.0)),
            "pan": float(sl.get("pan", 0.0)),
            "tune_cents": float(sl.get("tune_cents", 0.0)),
            "start": z_start,
            "end": z_end,
            "loop": int(sl.get("loop", 0)),
            "choke_group": int(choke_group if lay == "pads" else 0),
        }))
    return zones


def build_sampler_instrument(
    stereo: np.ndarray,
    sr: int,
    analysis: dict[str, Any],
    out_dir: str | Path,
    *,
    name: str = "Sliced Sampler",
    source_path: str = "",
    base_note: int = DEFAULT_BASE_NOTE,
    layout: str = "pads",
    write_slice_wavs: bool = True,
    preserve_slice_offsets: bool = False,
    bpm: float = 120.0,
) -> dict[str, Any]:
    """Render clean per-slice WAVs (or source offsets), map MIDI notes, and save full HypnoSampler state."""
    slices = analysis.get("slices") or []
    if not slices:
        raise ValueError("There are no slices to build an instrument from.")

    inst_name = str(name or "Sliced Sampler").strip() or "Sliced Sampler"
    dest = Path(out_dir) / f"{_slug(inst_name)}_{analysis.get('mode', 'slices')}_{len(slices)}z"
    dest.mkdir(parents=True, exist_ok=True)

    # If the source was stitched in memory (whole track) or has no file path, save a clean source WAV
    master_source_path = str(source_path or "")
    if not master_source_path or not Path(master_source_path).is_file():
        src_file = dest / f"{_slug(inst_name)}_source.wav"
        CA.save(src_file, CA.peak_guard(stereo, ceiling_db=-1.0, sr=sr), sr, bits=24, overwrite=True)
        master_source_path = str(src_file)

    slice_wav_paths: list[str] = []
    pads: list[dict[str, Any]] = []
    count = min(MAX_ZONES, len(slices))
    bn = int(_clamp(int(base_note), 0, max(0, 127 - count + 1)))

    for idx, sl in enumerate(slices[:count]):
        s_i = int(sl["start_sample"])
        e_i = int(sl["end_sample"])
        seg = stereo[s_i:e_i]
        if seg.shape[0] < 16:
            seg = stereo[s_i : min(stereo.shape[0], s_i + 64)]
        seg = _apply_click_free_fades(seg, sr, fade_in_ms=1.5, fade_out_ms=6.0)
        seg = CA.peak_guard(seg, ceiling_db=-1.0, sr=sr).astype(np.float32)

        wav_path_str = master_source_path
        if write_slice_wavs:
            w_file = dest / f"slice_{idx + 1:02d}.wav"
            CA.save(w_file, seg, sr, bits=24, overwrite=True)
            wav_path_str = str(w_file)
            slice_wav_paths.append(wav_path_str)

        note = min(127, bn + idx)
        pads.append({
            "index": idx,
            "note": note,
            "label": midi_note_name(note),
            "name": f"Slice {idx + 1}",
            "path": wav_path_str,
            "startSec": float(sl["start_sec"]),
            "endSec": float(sl["end_sec"]),
            "startFrac": float(sl["start_frac"]),
            "endFrac": float(sl["end_frac"]),
            "durationSec": float(sl["duration_sec"]),
            "gainDb": 0.0,
            "pan": 0.0,
            "tuneCents": 0.0,
            "chokeGroup": 1 if layout == "pads" else 0,
        })

    zones = map_slices_to_zones(
        slices[:count],
        sample_path=master_source_path,
        slice_wav_paths=slice_wav_paths if write_slice_wavs else None,
        base_note=bn,
        layout=layout,
        choke_group=1 if layout == "pads" else 0,
        preserve_slice_offsets=preserve_slice_offsets,
    )

    saved = save_zone_state(
        dest,
        zones,
        name=inst_name,
        metadata={
            "mode": analysis.get("mode", "transients"),
            "bpm": round(float(bpm or 120.0), 2),
            "sr": int(sr),
            "layout": layout,
            "base_note": bn,
            "source_path": master_source_path,
            "preserve_slice_offsets": bool(preserve_slice_offsets),
        },
    )

    track_name = f"{inst_name} · HypnoSampler ({len(zones)} slices)"
    result = {
        "ok": True,
        "id": "ss_" + uuid.uuid4().hex[:10],
        "instrument": "HypnoMix Sampler",
        "pluginUri": SAMPLER_UID,
        "zonesPropertyUri": SAMPLER_ZONES_URI,
        "name": inst_name,
        "trackName": track_name,
        "mode": analysis.get("mode", "transients"),
        "layout": layout,
        "bpm": round(float(bpm or 120.0), 2),
        "sr": int(sr),
        "baseNote": bn,
        "noteRange": [bn, min(127, bn + len(zones) - 1)],
        "sliceCount": len(zones),
        "outDir": str(dest),
        "sourcePath": master_source_path,
        "statePath": saved["state_path"],
        "zonesPath": saved["zones_path"],
        "kitPath": saved["kit_path"],
        "zones": zones,
        "zonesText": saved["zones_text"],
        "lv2Xml": saved["lv2_xml"],
        "pads": pads,
    }
    with _LOCK:
        _BUILT_STATES[result["id"]] = copy.deepcopy(result)
        while len(_BUILT_STATES) > MAX_BUILT_STATES:
            _BUILT_STATES.popitem(last=False)
    return result


# ---------------------------------------------------------------------------
# Preview sessions, audition audio rendering, and chat `slices` card wiring
# ---------------------------------------------------------------------------

def _card_actions_for(mode: str, slice_count: int) -> list[dict[str, str]]:
    next_idx = (SLICE_MODES.index(mode) + 1) % len(SLICE_MODES) if mode in SLICE_MODES else 0
    next_mode = SLICE_MODE_LABELS[SLICE_MODES[next_idx]]
    return [
        {"id": "less", "label": "Fewer", "style": "quiet", "title": "Use fewer slices"},
        {"id": "more", "label": "More", "style": "quiet", "title": "Use more slices"},
        {"id": "mode", "label": f"Try {next_mode}", "style": "quiet", "title": f"Re-slice by {next_mode.lower()}"},
        {"id": "build", "label": f"Build HypnoSampler ({slice_count})", "style": "primary", "title": "Confirm and build HypnoSampler instrument"},
        {"id": "cancel", "label": "Cancel", "style": "quiet", "title": "Close without changing the session"},
    ]


def _card_data_for_session(sess: dict[str, Any]) -> dict[str, Any]:
    an = sess["analysis"]
    token = sess["token"]
    bn = int(sess["base_note"])
    slices_meta = []
    for sl in an["slices"]:
        idx = sl["index"]
        note = min(127, bn + idx)
        slices_meta.append({
            "index": idx,
            "start": sl["start_sec"],
            "end": sl["end_sec"],
            "duration": sl["duration_sec"],
            "note": note,
            "note_name": midi_note_name(note),
            "preview_url": f"/api/daw/slice-sampler/audio?token={token}&slice={idx}",
        })
    return {
        "name": sess["name"],
        "seconds": an["seconds"],
        "peaks": an["peaks"],
        "cuts": an["cuts"],
        "url": f"/api/daw/slice-sampler/audio?token={token}",
        "preview_id": token,
        "mode": an["mode"],
        "mode_label": an["mode_label"],
        "recommended_mode": an["recommended_mode"],
        "reason": an["reason"],
        "sensitivity": an["sensitivity"],
        "slice_count": len(an["slices"]),
        "base_note": bn,
        "layout": sess["layout"],
        "scope": sess["scope"],
        "at_sec": sess.get("at_sec"),
        "slices": slices_meta,
    }


def _remove_preview_files(token: str) -> None:
    """Delete one preview's own folder of audition WAVs (never a link, never anything else)."""
    if re.fullmatch(r"slc_[0-9a-f]{10}", str(token)):
        folder = _preview_root_path() / token
        if folder.is_dir() and not folder.is_symlink():
            shutil.rmtree(folder, ignore_errors=True)


def drop_preview(token: str) -> None:
    """Forget one preview: its audio in memory and its audition files."""
    with _LOCK:
        _PREVIEWS.pop(token, None)
    _remove_preview_files(token)


def _remove_stale_previews() -> None:
    """Preview folders of an earlier run (a day old, and not one of this run's): nothing can play them any more."""
    try:
        folders = list(_preview_root_path().iterdir())
    except OSError:
        return
    for folder in folders:
        try:
            old = time.time() - folder.stat().st_mtime > PREVIEW_STALE_SECONDS
        except OSError:
            continue
        with _LOCK:
            live = folder.name in _PREVIEWS
        if old and not live:
            _remove_preview_files(folder.name)


def _store_preview(sess: dict[str, Any]) -> None:
    gone = []
    with _LOCK:
        _PREVIEWS[sess["token"]] = sess
        _PREVIEWS.move_to_end(sess["token"])
        held = sum(s["stereo"].nbytes for s in _PREVIEWS.values())
        while len(_PREVIEWS) > 1 and (len(_PREVIEWS) > MAX_PREVIEW_SESSIONS or held > MAX_PREVIEW_BYTES):
            token, old = _PREVIEWS.popitem(last=False)
            held -= old["stereo"].nbytes
            gone.append(token)
    for token in gone:
        _remove_preview_files(token)
    _remove_stale_previews()


def get_preview_session(token: str) -> dict[str, Any] | None:
    tok = str(token or "").strip()
    if not tok:
        return None
    with _LOCK:
        return _PREVIEWS.get(tok)


def render_preview_slice_wav(token: str, slice_index: int | None = None) -> bytes:
    """Render a click-free WAV (in bytes) for auditioning either one slice or the full preview clip."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{4,40}", str(token or "")):
        raise ValueError("Invalid preview token.")
    sess = get_preview_session(token)
    if sess is None:
        raise FileNotFoundError("That slice preview has expired. Run Slice to Sampler again.")

    stereo: np.ndarray = sess["stereo"]
    sr: int = int(sess["sr"])
    cache: dict[str, Path] = sess.setdefault("wav_cache", {})
    key = "full" if slice_index is None else str(int(slice_index))
    cached = cache.get(key)
    if cached and cached.is_file():
        return cached.read_bytes()

    work = _preview_work_root() / token
    work.mkdir(parents=True, exist_ok=True)
    if slice_index is None:
        seg = stereo[: min(stereo.shape[0], int(sr * 30.0))]
        seg = _apply_click_free_fades(seg, sr, fade_in_ms=2.0, fade_out_ms=8.0)
        seg = CA.peak_guard(seg, ceiling_db=-1.0, sr=sr).astype(np.float32)
        out = work / "full.wav"
    else:
        slices = sess["analysis"]["slices"]
        idx = int(slice_index)
        if idx < 0 or idx >= len(slices):
            raise IndexError(f"Slice {idx} is out of range (0..{len(slices) - 1}).")
        sl = slices[idx]
        seg = stereo[int(sl["start_sample"]) : int(sl["end_sample"])]
        if seg.shape[0] < 16:
            seg = stereo[int(sl["start_sample"]) : min(stereo.shape[0], int(sl["start_sample"]) + 64)]
        seg = _apply_click_free_fades(seg, sr, fade_in_ms=1.5, fade_out_ms=6.0)
        seg = CA.peak_guard(seg, ceiling_db=-1.0, sr=sr).astype(np.float32)
        out = work / f"slice_{idx:03d}.wav"

    CA.save(out, seg, sr, bits=16, overwrite=True)
    cache[key] = out
    return out.read_bytes()


def create_preview_session(
    *,
    path: str | Path | None = None,
    clips: list[dict[str, Any]] | None = None,
    samples: Any = None,
    sr: int | None = None,
    mode: str = "auto",
    bpm: float = 120.0,
    sensitivity: float | None = None,
    max_slices: int = 16,
    target_count: int | None = None,
    base_note: int | None = None,
    layout: str = "pads",
    track_name: str = "",
    clip_name: str = "",
    source_kind: str = "",
    meta: dict[str, Any] | None = None,
    allow_separated_stems: bool = False,
    session_dir: str | Path | None = None,
    emit_card: bool = True,
    at_sec: float | None = None,
) -> dict[str, Any]:
    """Analyze a clip or whole track, create a preview session, and optionally emit a chat ``slices`` card."""
    ensure_card_registered()
    if session_dir:
        session_dir = confined_dir(session_dir, "session_dir")
    stereo, rate, src_info = load_source_audio(
        path=path,
        clips=clips,
        samples=samples,
        sr=sr,
        allow_separated_stems=allow_separated_stems,
        source_kind=source_kind,
        track_name=track_name,
        clip_name=clip_name,
        meta=meta,
    )
    analysis = compute_slice_points(
        stereo,
        rate,
        mode=mode,
        bpm=bpm,
        sensitivity=sensitivity,
        max_slices=max_slices,
        target_count=target_count,
    )
    lay = str(layout or "pads").strip().lower()
    if lay not in SLICE_LAYOUTS:
        lay = "pads"
    bn = int(base_note) if base_note is not None else (DEFAULT_BASE_NOTE if lay == "pads" else KEY_BASE_NOTE)

    token = "slc_" + uuid.uuid4().hex[:10]
    sess = {
        "token": token,
        "created_at": time.time(),
        "name": src_info["name"],
        "scope": src_info["scope"],
        "source_path": src_info["source_path"],
        "clip_paths": src_info["clip_paths"],
        "stereo": stereo,
        "sr": rate,
        "bpm": round(_clamp(float(bpm or 120.0), 40.0, 240.0), 2),
        "layout": lay,
        "base_note": bn,
        "max_slices": max(MIN_SLICES, min(MAX_ZONES, int(max_slices or 16))),
        "session_dir": str(session_dir) if session_dir else "",
        # where the audio begins in the song: the notes that play the slices are written there
        "at_sec": round(max(0.0, float(at_sec)), 6) if at_sec is not None and math.isfinite(float(at_sec)) else None,
        "analysis": analysis,
        "wav_cache": {},
        "card_id": None,
        "built": None,
    }
    _store_preview(sess)

    card_data = _card_data_for_session(sess)
    actions = _card_actions_for(analysis["mode"], len(analysis["slices"]))
    card_id = None
    if emit_card:
        from hypnomix.app import chat_cards as K
        title = f"Slice {sess['name']} for HypnoSampler ({analysis['mode_label']})"
        card_id = K.add("slices", title, card_data, actions)
        sess["card_id"] = card_id

    return {
        "ok": True,
        "preview_id": token,
        "card_id": card_id,
        "card_data": card_data,
        "actions": actions,
        "analysis": {k: v for k, v in analysis.items() if k != "slices"},
        "slices": card_data["slices"],
    }


def adjust_preview_session(
    token: str,
    *,
    mode: str | None = None,
    sensitivity: float | None = None,
    target_count: int | None = None,
    base_note: int | None = None,
    layout: str | None = None,
) -> dict[str, Any]:
    """Recalculate slices on an existing preview session (e.g. Fewer / More / Mode change)."""
    sess = get_preview_session(token)
    if sess is None:
        raise FileNotFoundError("That slice preview has expired.")

    with _LOCK:
        cur = sess["analysis"]
        next_mode = str(mode or cur["mode"]).strip().lower()
        if next_mode not in SLICE_MODES:
            raise ValueError(f"mode must be one of {', '.join(SLICE_MODES)}")
        next_sens = cur["sensitivity"] if sensitivity is None else _clamp(float(sensitivity), 0.0, 1.0)
        next_max = max(sess["max_slices"], int(target_count or len(cur["slices"])))
        next_max = max(MIN_SLICES, min(MAX_ZONES, next_max))
        if layout and str(layout).strip().lower() in SLICE_LAYOUTS:
            sess["layout"] = str(layout).strip().lower()
        if base_note is not None:
            sess["base_note"] = int(_clamp(int(base_note), 0, 127))

        analysis = compute_slice_points(
            sess["stereo"],
            sess["sr"],
            mode=next_mode,
            bpm=sess["bpm"],
            sensitivity=next_sens,
            max_slices=next_max,
            target_count=target_count,
        )
        sess["analysis"] = analysis
        sess["max_slices"] = next_max
        # Invalidate individual slice wav cache (keep full preview if present)
        full_cache = sess.get("wav_cache", {}).get("full")
        sess["wav_cache"] = {"full": full_cache} if full_cache else {}

    card_data = _card_data_for_session(sess)
    actions = _card_actions_for(analysis["mode"], len(analysis["slices"]))
    return {
        "ok": True,
        "preview_id": token,
        "card_data": card_data,
        "actions": actions,
        "slice_count": len(analysis["slices"]),
    }


def confirm_and_build_preview(
    token: str,
    *,
    confirmed: bool = False,
    out_dir: str | Path | None = None,
    preserve_slice_offsets: bool = False,
    apply_to_engine: bool = False,
) -> dict[str, Any]:
    """Build the HypnoSampler instrument from a preview session after explicit user confirmation.

    Approval gate:
    - Refuses unless ``confirmed=True``.
    - If ``apply_to_engine=True``, never writes to the engine silently: routes track creation through
      ``chat_cards.change(...)`` (which opens an ``ask`` approval card and waits for the user's click).
    """
    if not confirmed:
        raise ValueError("Confirmation required: audition slices and confirm before building the HypnoSampler instrument.")

    sess = get_preview_session(token)
    if sess is None:
        raise FileNotFoundError("That slice preview has expired.")

    root = confined_dir(out_dir, "out_dir") if out_dir else _instrument_work_root(sess.get("session_dir") or None)
    built = build_sampler_instrument(
        sess["stereo"],
        sess["sr"],
        sess["analysis"],
        root,
        name=sess["name"],
        source_path=sess.get("source_path") or "",
        base_note=sess["base_note"],
        layout=sess["layout"],
        write_slice_wavs=not preserve_slice_offsets,
        preserve_slice_offsets=preserve_slice_offsets,
        bpm=sess["bpm"],
    )

    if apply_to_engine:
        from hypnomix.app import chat_cards as K
        ok, detail = K.change(
            "tracks_add",
            {"type": "midi", "count": 1, "name": built["trackName"]},
        )
        built["engine_applied"] = bool(ok)
        built["engine_detail"] = str(detail or "")
        if not ok:
            return built

    sess["built"] = built
    return built


def on_slices_card_action(card: dict[str, Any], action: str, value: Any = None) -> dict[str, Any]:
    """Chat card handler for ``slices`` cards (Fewer / More / Switch Mode / Build / Cancel)."""
    data = card.get("data") or {}
    token = str(data.get("preview_id") or "").strip()

    if action == "cancel":
        drop_preview(token)
        return {"state": "expired", "result": "Cancelled without changing the session.", "actions": []}

    if not token:
        raise ValueError("This slice preview card has no active preview session.")

    sess = get_preview_session(token)
    if sess is None:
        return {
            "state": "expired",
            "result": "This slice preview has expired. Run Slice to Sampler again.",
            "actions": [],
        }

    cur_count = len(sess["analysis"]["slices"])
    cur_mode = sess["analysis"]["mode"]

    if action == "less":
        next_count = max(MIN_SLICES, cur_count // 2 if cur_count > 8 else max(MIN_SLICES, cur_count - 2))
        adj = adjust_preview_session(token, target_count=next_count, sensitivity=max(0.1, sess["analysis"]["sensitivity"] - 0.15))
        return {
            "state": "open",
            "data": adj["card_data"],
            "actions": adj["actions"],
            "result": f"Adjusted to {adj['slice_count']} slices ({adj['card_data']['mode_label']}).",
        }

    if action == "more":
        next_count = min(MAX_ZONES, cur_count * 2 if cur_count <= 32 else MAX_ZONES)
        adj = adjust_preview_session(token, target_count=next_count, sensitivity=min(0.95, sess["analysis"]["sensitivity"] + 0.15))
        return {
            "state": "open",
            "data": adj["card_data"],
            "actions": adj["actions"],
            "result": f"Adjusted to {adj['slice_count']} slices ({adj['card_data']['mode_label']}).",
        }

    if action == "mode":
        if isinstance(value, str) and value.strip().lower() in SLICE_MODES:
            next_mode = value.strip().lower()
        else:
            next_mode = SLICE_MODES[(SLICE_MODES.index(cur_mode) + 1) % len(SLICE_MODES)]
        adj = adjust_preview_session(token, mode=next_mode)
        return {
            "state": "open",
            "title": f"Slice {sess['name']} for HypnoSampler ({adj['card_data']['mode_label']})",
            "data": adj["card_data"],
            "actions": adj["actions"],
            "result": f"Re-sliced by {adj['card_data']['mode_label'].lower()} ({adj['slice_count']} slices).",
        }

    if action in ("build", "go"):
        # Check if the DAW engine is connected and user asked to apply directly via approval gate
        apply_engine = bool(isinstance(value, dict) and value.get("apply_to_engine"))
        built = confirm_and_build_preview(token, confirmed=True, apply_to_engine=apply_engine)
        if apply_engine and not built.get("engine_applied"):
            return {
                "state": "open",
                "data": dict(data, built_id=built["id"]),
                "result": built.get("engine_detail") or "Approval cancelled; session left unchanged.",
            }
        note_lo = midi_note_name(built["noteRange"][0])
        note_hi = midi_note_name(built["noteRange"][1])
        return {
            "state": "done",
            "data": dict(data, built_id=built["id"], state_path=built["statePath"], zone_count=built["sliceCount"], zones_text=built["zonesText"], pads=built["pads"], track_name=built["trackName"]),
            "actions": [],
            "result": f"Built '{built['trackName']}': {built['sliceCount']} slices on the notes {note_lo}–{note_hi}. "
                      + (f"The original '{sess['name']}' still plays too: mute one of the two to hear the other alone."
                         if apply_engine else "In your song it is a new track. What you sliced stays as it was: "
                                              "mute one of the two to hear the other alone."),
        }

    raise ValueError(f"Unknown slice card action: {action!r}")


def ensure_card_registered() -> None:
    """Register our ``slices`` card action handler once without replacing the built-in validator."""
    global _CARD_HOOK_REGISTERED
    if _CARD_HOOK_REGISTERED:
        return
    with _LOCK:
        if _CARD_HOOK_REGISTERED:
            return
        from hypnomix.app import chat_cards as K
        _, validator = K.TYPES.get("slices", (None, K._slices))
        K.register("slices", on_slices_card_action, validator or K._slices)
        _CARD_HOOK_REGISTERED = True


# ---------------------------------------------------------------------------
# The slices a HypnoMix Sampler already plays. The engine takes them (plugin_set_property) and never gives them back,
# so the page would start from an empty list after a song is opened, and its next change would throw the others away.
# ---------------------------------------------------------------------------

ZONES_URI = "urn:hypnomix:sampler:zones"
_SAMPLER_UID = "urn:hypnomix:sampler"
_PLUGIN_TYPES = frozenset({"lv2", "ladspa", "luaproc", "windows-vst", "lxvst", "mac-vst", "audiounit", "vst3"})
_WRITTEN: dict[tuple[str, str], dict[int, str]] = {}      # (open song, track id) -> {place of the plug-in: zones text}
_GONE: dict[tuple[str, str], str] = {}                    # the same, of a sampler that was taken off the track


def _args_place(args: dict[str, Any]) -> tuple[str, int]:
    at = args.get("pluginIndex", args.get("plugin_index"))
    return str(args.get("id", args.get("track_id", args.get("trackId", "")))), int(at if at is not None else -1)


def remember_zones(song: str, payload: Any, raw: Any) -> None:
    """Keep what was written into a sampler since the song was opened (it is in the song's file only after a save)."""
    if isinstance(payload, (bytes, bytearray, str)):
        try:
            payload = json.loads(payload)
        except ValueError:
            return
    calls = []
    for m in payload if isinstance(payload, list) else [payload]:
        pr = m.get("params") if isinstance(m, dict) and m.get("method") == "tools/call" else None
        name = str(pr.get("name") or "").replace("/", "_").replace(".", "_") if isinstance(pr, dict) else ""
        if name in ("plugin_set_property", "plugin_remove") and isinstance(pr.get("arguments"), dict):
            calls.append((m.get("id"), name, pr["arguments"]))
    if not calls:
        return
    try:
        got = json.loads(raw or b"{}")
    except ValueError:
        return
    failed = {r.get("id") for r in (got if isinstance(got, list) else [got])
              if isinstance(r, dict) and (r.get("error") or (r.get("result") or {}).get("isError"))}
    for mid, name, args in calls:
        if mid in failed:
            continue
        try:
            track, at = _args_place(args)
        except (TypeError, ValueError):
            continue
        key = (song, track)
        with _LOCK:
            if name == "plugin_set_property":
                if str(args.get("propertyUri", args.get("property", ""))) == ZONES_URI:
                    _WRITTEN.setdefault(key, {})[at] = str(args.get("value") or "")
            elif key in _WRITTEN:
                was = _WRITTEN.pop(key)
                if at in was:
                    _GONE[key] = was.pop(at)
                if was:
                    _WRITTEN[key] = {i - 1 if i > at else i: v for i, v in was.items()}


def _ttl_text(ttl: str) -> str | None:
    """The zones in a plug-in's saved state (Turtle), or None when it has none."""
    m = re.search("<" + re.escape(ZONES_URI) + r">\s+(?:\"\"\"(.*?)(?<!\\)\"\"\"|\"((?:[^\"\\]|\\.)*)\")", ttl, re.S)
    if not m:
        return None
    plain = {"n": "\n", "t": "\t", "r": "\r"}
    return re.sub(r"\\(?:u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8})|(.))",
                  lambda e: chr(int(e.group(1) or e.group(2), 16)) if e.group(1) or e.group(2) else plain.get(e.group(3), e.group(3)),
                  m.group(1) if m.group(1) is not None else m.group(2), flags=re.S)


def saved_zones(song: str | Path, track_id: str, place: int, only: bool = True) -> str | None:
    """The zones of a track's sampler as the song's file has them. None: the file does not know this sampler."""
    p = Path(song)
    if p.is_dir():
        p = p / (p.name + ".ardour")
    if not p.is_file():
        return None
    import xml.etree.ElementTree as ET
    try:
        route = next((r for r in ET.parse(p).getroot().iter("Route") if r.get("id") == str(track_id)), None)
    except (ET.ParseError, OSError):
        return None
    if route is None:
        return None
    plugs = [x for x in route.findall("Processor") if x.get("type") in _PLUGIN_TYPES]
    ours = [x for x in plugs if x.get("unique-id") == _SAMPLER_UID]
    if only:
        hit = ours[0] if len(ours) == 1 else None
    else:
        hit = plugs[place] if 0 <= place < len(plugs) and plugs[place] in ours else None
    if hit is None:
        return None
    lv2 = hit.find("lv2")
    state = lv2.get("state-dir") if lv2 is not None else ""
    if not state:
        return ""
    try:
        ttl = (p.parent / "plugins" / str(hit.get("id")) / state / "state.ttl").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return _ttl_text(ttl) or ""


def current_zones(song: str, track_id: str, place: int, only: bool = True, sample: str = "", file: str | Path = "") -> dict[str, Any]:
    """What a sampler plays now: {"known", "zones_text"}. known is False when neither this run of the app nor the song's
    file has seen its zones."""
    key = (song, str(track_id))
    with _LOCK:
        live = dict(_WRITTEN.get(key) or {})
        gone = _GONE.get(key)
    text = live.get(place)
    if text is None and only and live:
        text = list(live.values())[-1]
    if text is None and gone is not None:
        text = gone if sample and sample in gone else ""      # Undo brought the old one back, or it is a new, empty one
    if text is None and file:
        text = saved_zones(file, track_id, place, only)
    return {"ok": True, "known": text is not None, "zones_text": (text or "").strip("\n")}


# ---------------------------------------------------------------------------
# Read-only MCP / info helper (no file writes, no session changes)
# ---------------------------------------------------------------------------

def describe_slice_sampler_plan(
    *,
    path: str | None = None,
    mode: str = "auto",
    bpm: float = 120.0,
    max_slices: int = 16,
    allow_separated_stems: bool = False,
) -> dict[str, Any]:
    """Read-only summary of slicing modes or a dry-run slice plan for one audio file."""
    info: dict[str, Any] = {
        "modes": [
            {"id": "transients", "label": "Transients", "best_for": "Drums, percussion, rhythmic guitar or pluck hits"},
            {"id": "notes", "label": "Notes", "best_for": "Melodic instruments, vocals, keys, and bass phrases"},
            {"id": "beats", "label": "Beats", "best_for": "Loops and steady rhythmic grooves mapped to equal chops"},
        ],
        "max_zones": MAX_ZONES,
        "default_base_note": DEFAULT_BASE_NOTE,
        "human_first_guard": "Builds from the song's own clips/tracks; AI-separated stems are rejected unless explicitly allowed.",
        "approval_gate": "Always previews slices first (chat slices card) and requires user confirmation before building.",
    }
    if not path:
        return info

    stereo, rate, src_info = load_source_audio(
        path=path,
        allow_separated_stems=allow_separated_stems,
    )
    an = compute_slice_points(stereo, rate, mode=mode, bpm=bpm, max_slices=max_slices)
    info["plan"] = {
        "name": src_info["name"],
        "mode": an["mode"],
        "recommended_mode": an["recommended_mode"],
        "reason": an["reason"],
        "seconds": an["seconds"],
        "sr": an["sr"],
        "slice_count": len(an["slices"]),
        "cuts_sec": an["cuts"],
        "note_range": [
            midi_note_name(DEFAULT_BASE_NOTE),
            midi_note_name(min(127, DEFAULT_BASE_NOTE + len(an["slices"]) - 1)),
        ],
    }
    return info


# ---------------------------------------------------------------------------
# HTTP routes (dispatched from hypnomix/app/server.py)
# ---------------------------------------------------------------------------

def handle_get(path: str, query: dict[str, Any] | None = None) -> tuple[int, Any, str] | tuple[int, Any] | None:
    q = query or {}
    if path == "/api/daw/slice-sampler/modes":
        return 200, describe_slice_sampler_plan()

    if path == "/api/daw/slice-sampler/audio":
        token = str(q.get("token") or "").strip()
        raw_slice = q.get("slice")
        sl_idx = None
        if raw_slice is not None and str(raw_slice).strip() != "":
            try:
                sl_idx = int(str(raw_slice).strip())
            except ValueError:
                return 400, {"error": "slice must be a whole number"}
        try:
            wav_bytes = render_preview_slice_wav(token, sl_idx)
            return 200, wav_bytes, "audio/wav"
        except FileNotFoundError as e:
            return 404, {"error": str(e)}
        except (ValueError, IndexError) as e:
            return 400, {"error": str(e)}

    if path == "/api/daw/slice-sampler/state":
        bid = str(q.get("id") or "").strip()
        with _LOCK:
            built = copy.deepcopy(_BUILT_STATES.get(bid)) if bid else None
        if built:
            return 200, built
        tok = str(q.get("token") or "").strip()
        sess = get_preview_session(tok) if tok else None
        if sess:
            return 200, {
                "ok": True,
                "preview_id": sess["token"],
                "card_id": sess.get("card_id"),
                "card_data": _card_data_for_session(sess),
                "built": sess.get("built"),
            }
        return 404, {"error": "Slice sampler state not found."}

    return None


def handle_post(path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]] | None:
    b = body if isinstance(body, dict) else {}

    if path == "/api/daw/slice-sampler/zones":
        try:
            place = int(b.get("plugin_index") if b.get("plugin_index") is not None else 0)
        except (TypeError, ValueError):
            return 400, {"error": "plugin_index is a number"}
        from hypnomix.app import daw as DW
        song, file = DW.ENGINE.zones_song()
        return 200, current_zones(song, str(b.get("track_id") or ""), place, b.get("only") is not False,
                                  str(b.get("sample") or ""), file)

    if path == "/api/daw/slice-sampler/preview":
        try:
            res = create_preview_session(
                path=b.get("path"),
                clips=b.get("clips"),
                samples=b.get("samples"),
                sr=b.get("sr"),
                mode=str(b.get("mode") or "auto"),
                bpm=float(b.get("bpm") if b.get("bpm") is not None else 120.0),
                sensitivity=float(b["sensitivity"]) if b.get("sensitivity") is not None else None,
                max_slices=int(b.get("max_slices") if b.get("max_slices") is not None else 16),
                target_count=int(b["target_count"]) if b.get("target_count") is not None else None,
                base_note=int(b["base_note"]) if b.get("base_note") is not None else None,
                layout=str(b.get("layout") or "pads"),
                track_name=str(b.get("track_name") or ""),
                clip_name=str(b.get("clip_name") or ""),
                source_kind=str(b.get("source_kind") or ""),
                meta=b.get("meta") if isinstance(b.get("meta"), dict) else None,
                allow_separated_stems=bool(b.get("allow_separated_stems", False)),
                session_dir=b.get("session_dir"),
                emit_card=b.get("emit_card", True) is not False,
                at_sec=float(b["at_sec"]) if b.get("at_sec") is not None else None,
            )
            return 200, res
        except FileNotFoundError as e:
            return 404, {"error": str(e)}
        except (ValueError, TypeError) as e:
            return 400, {"error": str(e)}

    if path == "/api/daw/slice-sampler/adjust":
        token = str(b.get("preview_id") or b.get("token") or "").strip()
        try:
            res = adjust_preview_session(
                token,
                mode=b.get("mode"),
                sensitivity=float(b["sensitivity"]) if b.get("sensitivity") is not None else None,
                target_count=int(b["target_count"]) if b.get("target_count") is not None else None,
                base_note=int(b["base_note"]) if b.get("base_note") is not None else None,
                layout=b.get("layout"),
            )
            return 200, res
        except FileNotFoundError as e:
            return 404, {"error": str(e)}
        except (ValueError, TypeError) as e:
            return 400, {"error": str(e)}

    if path == "/api/daw/slice-sampler/build":
        token = str(b.get("preview_id") or b.get("token") or "").strip()
        try:
            res = confirm_and_build_preview(
                token,
                confirmed=bool(b.get("confirmed", False)),
                out_dir=b.get("out_dir"),
                preserve_slice_offsets=bool(b.get("preserve_slice_offsets", False)),
                apply_to_engine=bool(b.get("apply_to_engine", False)),
            )
            return 200, res
        except FileNotFoundError as e:
            return 404, {"error": str(e)}
        except (ValueError, TypeError) as e:
            return 400, {"error": str(e)}

    return None
