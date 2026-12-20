"""DSP, 64-Pad HypnoSampler Kit, Chord-Safe Vocal Tuning & Overlap-Safe Comp Helpers.

Used by hypnoremix_server.py (HypnoRemix.amxd companion daemon).
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import soundfile as sf
from scipy.signal import butter, resample_poly, sosfilt

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

CEIL_NEG1_DBFS = 10.0 ** (-1.0 / 20.0)  # ~0.89125 (-1.0 dBFS)
NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def as_stereo(audio: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float64)
    if arr.ndim == 1:
        return np.stack([arr, arr], axis=1)
    if arr.shape[1] == 1:
        return np.repeat(arr, 2, axis=1)
    return arr[:, :2]


def resample_audio(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    arr = as_stereo(audio)
    if src_sr == dst_sr or len(arr) == 0:
        return arr
    g = math.gcd(int(src_sr), int(dst_sr))
    up = int(dst_sr) // g
    down = int(src_sr) // g
    return resample_poly(arr, up, down, axis=0)


def active_p85_rms(
    audio: np.ndarray,
    sr: int,
    frame_ms: float = 50.0,
    floor_db: float = -55.0,
) -> tuple[float, float]:
    """Compute active non-silent 85th-percentile frame RMS (50 ms frames > -55 dBFS).

    Returns (linear_rms, dbfs). Never uses whole-file RMS when active frames exist.
    """
    arr = as_stereo(audio)
    if len(arr) == 0 or sr <= 0:
        return 1e-6, -120.0
    frame_n = max(1, int(round(sr * frame_ms / 1000.0)))
    n_frames = len(arr) // frame_n
    if n_frames == 0:
        rms = float(np.sqrt(np.mean(arr ** 2) + 1e-18))
        return max(rms, 1e-6), 20.0 * math.log10(max(rms, 1e-12))

    blocks = arr[: n_frames * frame_n].reshape(n_frames, frame_n, 2)
    frame_rms = np.sqrt(np.mean(blocks ** 2, axis=(1, 2)) + 1e-18)
    frame_db = 20.0 * np.log10(np.maximum(frame_rms, 1e-12))
    active = frame_rms[frame_db > floor_db]
    if len(active) > 0:
        p85 = float(np.percentile(active, 85))
    else:
        p85 = float(np.percentile(frame_rms, 85))
    p85 = max(p85, 1e-6)
    return p85, 20.0 * math.log10(max(p85, 1e-12))


def band_rms_30_140(
    audio: np.ndarray,
    sr: int,
    frame_ms: float = 50.0,
    floor_db: float = -55.0,
) -> float:
    """Unweighted 30-140 Hz linear RMS computed over active non-silent frames."""
    arr = as_stereo(audio)
    mono = arr.mean(axis=1)
    if len(mono) < 32 or sr < 400:
        return active_p85_rms(arr, sr, frame_ms=frame_ms, floor_db=floor_db)[0]

    hi = min(140.0, 0.45 * sr)
    lo = min(30.0, hi * 0.5)
    sos = butter(4, [lo, hi], btype="bandpass", fs=sr, output="sos")
    bp = sosfilt(sos, mono)

    frame_n = max(1, int(round(sr * frame_ms / 1000.0)))
    n_frames = len(mono) // frame_n
    if n_frames == 0:
        return float(np.sqrt(np.mean(bp ** 2) + 1e-18))

    src_blocks = mono[: n_frames * frame_n].reshape(n_frames, frame_n)
    src_db = 20.0 * np.log10(np.sqrt(np.mean(src_blocks ** 2, axis=1) + 1e-18) + 1e-12)
    bp_blocks = bp[: n_frames * frame_n].reshape(n_frames, frame_n)
    active_mask = src_db > floor_db
    if np.any(active_mask):
        return float(np.sqrt(np.mean(bp_blocks[active_mask] ** 2) + 1e-18))
    return float(np.sqrt(np.mean(bp ** 2) + 1e-18))


def soft_tanh_ceiling(audio: np.ndarray, ceiling: float = CEIL_NEG1_DBFS, knee_ratio: float = 0.65) -> np.ndarray:
    """Smooth thresholded np.tanh soft ceiling strictly bounded <= ceiling (-1.0 dBFS)."""
    arr = np.asarray(audio, dtype=np.float64)
    if len(arr) == 0:
        return arr
    knee = ceiling * knee_ratio
    head = ceiling - knee
    mag = np.abs(arr)
    over = mag > knee
    if not np.any(over):
        return arr
    out = arr.copy()
    excess = (mag[over] - knee) / max(head, 1e-9)
    out[over] = np.sign(arr[over]) * (knee + head * np.tanh(excess))
    return out


def apply_cosine_fades(
    audio: np.ndarray,
    sr: int,
    fade_in_ms: float = 10.0,
    fade_out_ms: float = 10.0,
) -> np.ndarray:
    """Apply smooth raised-cosine edge fades to avoid boundary clicks."""
    arr = np.array(audio, dtype=np.float64, copy=True)
    n = len(arr)
    if n < 4:
        return arr
    fi = min(n // 2, max(0, int(round(sr * fade_in_ms / 1000.0))))
    fo = min(n // 2, max(0, int(round(sr * fade_out_ms / 1000.0))))
    if fi > 1:
        w_in = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, fi)))
        arr[:fi] *= w_in[:, None] if arr.ndim == 2 else w_in
    if fo > 1:
        w_out = 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, fo)))
        arr[-fo:] *= w_out[:, None] if arr.ndim == 2 else w_out
    return arr


def lowpass_warm(audio: np.ndarray, sr: int, cutoff_hz: float = 4400.0, order: int = 2) -> np.ndarray:
    """Warm analog-style low-pass filter (< 4.6 kHz) for varispeed chops and organic textures."""
    arr = as_stereo(audio)
    if len(arr) < 16 or cutoff_hz >= 0.45 * sr:
        return arr
    sos = butter(order, cutoff_hz, btype="lowpass", fs=sr, output="sos")
    return sosfilt(sos, arr, axis=0)


def varispeed_chop(seg: np.ndarray, sr: int, semitones: float, lpf_hz: float = 4400.0) -> np.ndarray:
    """True tape varispeed (0st / -5st / -12st) with warm < 4.6 kHz low-pass and cosine fades."""
    arr = as_stereo(seg)
    if len(arr) < 16:
        return arr
    if abs(semitones) > 1e-3:
        ratio = 2.0 ** (float(semitones) / 12.0)
        n_out = max(32, int(round(len(arr) / ratio)))
        pos = np.linspace(0.0, max(0.0, len(arr) - 1.001), n_out)
        idx0 = np.floor(pos).astype(np.int64)
        idx1 = np.minimum(len(arr) - 1, idx0 + 1)
        frac = (pos - idx0)[:, None]
        arr = arr[idx0] * (1.0 - frac) + arr[idx1] * frac
    if lpf_hz and lpf_hz > 200.0:
        arr = lowpass_warm(arr, sr, cutoff_hz=min(lpf_hz, 4590.0), order=2)
    arr = np.tanh(arr * 1.15) / 1.15
    return apply_cosine_fades(arr, sr, fade_in_ms=4.0, fade_out_ms=10.0)


def beat_locked_reverse_swell(
    src_audio: np.ndarray,
    sr: int,
    n_samples: int,
    bpm: float,
    organic_only: bool = False,
) -> np.ndarray:
    """Create beat-locked reverse swells from real source audio with click-free cosine wrap."""
    arr = as_stereo(src_audio)
    beat_s = 60.0 / max(40.0, min(240.0, float(bpm)))
    bar_s = 4.0 * beat_s
    bar_n = max(64, int(round(bar_s * sr)))

    # Tile reversed source audio smoothly across bar_n blocks with cosine wrap
    rev = arr[::-1]
    if len(rev) < bar_n:
        reps = int(math.ceil(bar_n / max(1, len(rev))))
        rev = np.tile(rev, (reps, 1))
    unit = apply_cosine_fades(rev[:bar_n], sr, fade_in_ms=18.0, fade_out_ms=18.0)

    # Smooth continuous raised-cosine swell envelope per bar (zero sawtooth discontinuity!)
    phase = np.linspace(0.0, 1.0, bar_n, endpoint=False)
    # Rises smoothly from 0 at bar start -> peaks around 0.90 -> wraps gently to 0 at 1.0
    env = np.where(
        phase < 0.90,
        0.5 * (1.0 - np.cos(np.pi * (phase / 0.90))),
        0.5 * (1.0 + np.cos(np.pi * ((phase - 0.90) / 0.10))),
    )
    unit = unit * (env[:, None] ** 1.35)
    if organic_only:
        unit = lowpass_warm(unit, sr, cutoff_hz=4200.0, order=2)

    reps_total = int(math.ceil(n_samples / bar_n))
    out = np.tile(unit, (reps_total, 1))[:n_samples]
    return apply_cosine_fades(out, sr, fade_in_ms=12.0, fade_out_ms=15.0)


def estimate_root_hz(y_mono: np.ndarray, sr: int) -> float:
    """Fast FFT harmonic root estimator (zero external model cost)."""
    if len(y_mono) < min(sr, 2048):
        return 110.0
    seg = y_mono[: min(len(y_mono), sr * 8)]
    win = np.hanning(len(seg))
    spec = np.abs(np.fft.rfft(seg * win))
    freqs = np.fft.rfftfreq(len(seg), 1.0 / sr)
    mask = (freqs >= 55.0) & (freqs <= 220.0)
    if not np.any(mask):
        return 110.0
    peak_hz = float(freqs[mask][int(np.argmax(spec[mask]))])
    midi = round(69.0 + 12.0 * math.log2(max(peak_hz, 20.0) / 440.0))
    return float(440.0 * (2.0 ** ((midi - 69.0) / 12.0)))


def extract_local_chord_progression(
    audio: np.ndarray,
    sr: int,
    bpm: float,
    n_bars: int,
    deep: bool = False,
) -> list[dict[str, Any]]:
    """Extract chord root + triad pitch classes per bar from real audio via local chroma."""
    mono = as_stereo(audio).mean(axis=1).astype(np.float32)
    bar_s = 4.0 * 60.0 / max(40.0, min(240.0, float(bpm)))
    root_hz = estimate_root_hz(mono, sr)
    fallback_pc = int(round(69.0 + 12.0 * math.log2(max(root_hz, 20.0) / 440.0))) % 12

    chords: list[dict[str, Any]] = []
    try:
        import librosa

        ya = librosa.resample(mono, orig_sr=sr, target_sr=22050) if sr != 22050 else mono
        hop = 1024
        if deep:
            chroma = librosa.feature.chroma_cqt(y=ya, sr=22050, hop_length=hop)
        else:
            chroma = librosa.feature.chroma_stft(y=ya, sr=22050, n_fft=4096, hop_length=hop)
        hop_s = hop / 22050.0
    except Exception:
        chroma = None
        hop_s = 0.05

    maj_tpl = np.array([1.0, 0.0, 0.0, 0.0, 0.8, 0.0, 0.0, 0.85, 0.0, 0.0, 0.0, 0.0])
    min_tpl = np.array([1.0, 0.0, 0.0, 0.8, 0.0, 0.0, 0.0, 0.85, 0.0, 0.0, 0.0, 0.0])

    for b in range(max(1, n_bars)):
        if chroma is not None and chroma.shape[1] > 0:
            t0 = b * bar_s
            t1 = (b + 1) * bar_s
            i0 = int(t0 / hop_s) % chroma.shape[1]
            i1 = max(i0 + 1, min(chroma.shape[1], int(math.ceil(t1 / hop_s))))
            vec = chroma[:, i0:i1].mean(axis=1)
            norm = float(np.linalg.norm(vec))
            if norm > 1e-6:
                vec = vec / norm
                best = (-1.0, fallback_pc, "minor")
                for r in range(12):
                    for qual, tpl in (("major", maj_tpl), ("minor", min_tpl)):
                        score = float(np.dot(vec, np.roll(tpl, r)))
                        if score > best[0]:
                            best = (score, r, qual)
                pc, qual = best[1], best[2]
            else:
                pc, qual = fallback_pc, "minor"
        else:
            pc, qual = fallback_pc, "minor"

        third = 4 if qual == "major" else 3
        midi_root = 36 + pc  # C2..B2 range (~65..123 Hz)
        freq_root = 440.0 * (2.0 ** ((midi_root - 69.0) / 12.0))
        chords.append({
            "bar": b,
            "root_pc": pc,
            "quality": qual,
            "intervals": [0, third, 7],
            "root_hz": float(freq_root),
            "label": f"{NOTE_NAMES[pc]} {qual}",
        })
    return chords


def _midi_note_name(note: int) -> str:
    n = max(0, min(127, int(note)))
    return f"{NOTE_NAMES[n % 12]}{(n // 12) - 2}"


def _slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(text or "slice")).strip("_-").lower()
    return s[:36].strip("_-") or "slice"


def _non_clobbering_path(directory: Path, stem: str, ext: str) -> Path:
    base_resolved = directory.resolve()
    cand = directory / f"{stem}{ext}"
    cand_resolved = cand.resolve()
    cand_resolved.relative_to(base_resolved)
    directory.mkdir(parents=True, exist_ok=True)
    if not cand.exists():
        return cand
    n = 2
    while True:
        cand_vn = directory / f"{stem}_v{n}{ext}"
        cand_vn.resolve().relative_to(base_resolved)
        if not cand_vn.exists():
            return cand_vn
        n += 1


def _snap_zero_crossing(mono: np.ndarray, idx: int, sr: int, search_ms: float = 3.0) -> int:
    n = len(mono)
    if n < 8:
        return max(0, min(n - 1, idx))
    idx = max(0, min(n - 1, idx))
    win = max(8, int(sr * search_ms / 1000.0))
    lo = max(1, idx - win)
    hi = min(n - 1, idx + max(4, win // 3))
    seg = mono[lo - 1 : hi + 1]
    crossings = np.flatnonzero(((seg[:-1] <= 0.0) & (seg[1:] > 0.0)) | ((seg[:-1] >= 0.0) & (seg[1:] < 0.0)))
    if len(crossings) == 0:
        return idx
    abs_pos = crossings + lo
    return int(abs_pos[int(np.argmin(np.abs(abs_pos - idx)))])


def _atomic_write_text(dst: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=dst.suffix, dir=str(dst.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


_STALE_TMP_RE = re.compile(r"^\.(?:tmp-[A-Za-z0-9_]{6,}\.(?:wav|json)|(?:\d{2}_.*\.wav|kit\.json)\.[0-9a-f]{8}\.tmp)$")   # ours, and the app's 64-pad builder's
_KIT_THREAD_LOCK = threading.Lock()


@contextmanager
def _kit_dir_lock(kit_dir: Path):
    """A file lock on `<kit_dir>/.kit.lock`, the same one the app's 64-pad kit builder takes, so the two never
    replace pads in one folder at the same time."""
    with _KIT_THREAD_LOCK:
        fd = _open_kit_lock(kit_dir)
        try:
            yield fd is not None   # True only when the folder lock is held (other processes are kept out)
        finally:
            if fd is not None:
                _close_kit_lock(fd)   # releases the lock


def _open_kit_lock(kit_dir: Path):
    """Open and lock `<kit_dir>/.kit.lock` without following a link planted there (a link is removed and the lock
    made fresh). Returns the descriptor, or None when locking isn't possible here. On Windows (no `flock`, no
    O_NOFOLLOW) a link is removed before the open and checked for again after it, and the lock is `msvcrt.locking`."""
    import errno
    try:
        import fcntl
    except ImportError:
        fcntl = None
        try:
            import msvcrt  # noqa: F401  (Windows)
        except ImportError:
            return None
    path = kit_dir / ".kit.lock"
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    for _attempt in (1, 2, 3):
        if fcntl is None and path.is_symlink():
            try:
                path.unlink()
            except OSError:
                return None
        try:
            fd = os.open(str(path), flags, 0o644)
        except OSError as exc:
            if exc.errno == errno.ELOOP and path.is_symlink():
                try:
                    path.unlink()
                except OSError:
                    return None
                continue
            return None
        if fcntl is None and path.is_symlink():   # a link planted between the check and the open: start again
            os.close(fd)
            continue
        if _lock_kit_fd(fd, fcntl):
            return fd
        os.close(fd)
        return None
    return None


def _lock_kit_fd(fd, fcntl) -> bool:
    """Wait for the exclusive lock on an open `.kit.lock` (up to 10 minutes on Windows, where a wait is ~10 s a try)."""
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            return True
        except OSError:
            return False
    import errno
    import msvcrt
    import time
    busy = {errno.EACCES, errno.EDEADLK, getattr(errno, "EDEADLOCK", errno.EDEADLK)}
    deadline = time.monotonic() + 600
    while True:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)   # byte 0; Windows retries for about 10 s, then raises
            return True
        except OSError as exc:
            if exc.errno not in busy or time.monotonic() > deadline:
                return False


def _close_kit_lock(fd) -> None:
    """Release and close a `.kit.lock` descriptor (Windows wants the byte unlocked before the close)."""
    try:
        import msvcrt
    except ImportError:
        msvcrt = None
    if msvcrt is not None:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    os.close(fd)


def _previous_kit_pad_names(kit_json: Path) -> list[str]:
    """Pad file names an earlier kit.json in this folder lists (`wav_file` here, `file` from the app's builder)."""
    try:
        old = json.loads(kit_json.read_text(encoding="utf-8"))
        pads = old.get("pads") or []
    except (OSError, ValueError, AttributeError):
        return []
    out = []
    for pad in pads if isinstance(pads, list) else []:
        if isinstance(pad, dict):
            name = str(pad.get("wav_file") or pad.get("file") or "")
            if name and Path(name).name == name and name not in (".", "..", "kit.json"):
                out.append(name)
    return out


def _replace_mirror_pads(mirror_dir: Path, sources: list[Path], kit_json_text_for, sweep: bool = True) -> list[Path]:
    """Copy every new pad into mirror_dir under a temp name first; only when all are there remove the pads the old
    kit.json listed and rename the new ones over, then write kit.json. A failed copy leaves the old kit as it was."""
    for f in (mirror_dir.iterdir() if sweep else ()):   # temps a hard stop left; only while we hold the folder lock
        if _STALE_TMP_RE.match(f.name) and (f.is_symlink() or f.is_file()):
            try:
                f.unlink()
            except OSError:
                pass
    staged = []
    try:
        for src_f in sources:
            dst_f = mirror_dir / src_f.name
            if dst_f.is_dir() and not dst_f.is_symlink():
                raise OSError(f"'{src_f.name}' in the kit folder is a folder; move or rename it and export again")
            fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".wav", dir=str(mirror_dir))
            os.close(fd)
            staged.append((Path(tmp), dst_f))
            shutil.copy2(src_f, tmp)
    except BaseException:
        for tmp, _ in staged:
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    new_names = {d.name for _, d in staged}
    root = mirror_dir.resolve()
    for name in _previous_kit_pad_names(mirror_dir / "kit.json"):
        if name in new_names:
            continue
        old = mirror_dir / name
        try:
            if old.parent.resolve() == root and (old.is_symlink() or old.is_file()):
                old.unlink()
        except OSError:
            pass
    dests = [d for _, d in staged]
    try:
        for tmp, dst_f in staged:
            os.replace(tmp, dst_f)
        _atomic_write_text(mirror_dir / "kit.json", kit_json_text_for(dests))
    except BaseException:
        for tmp, _ in staged:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
        raise
    return dests


def export_64pad_sampler_kit(
    source_audio: np.ndarray | None,
    sr: int,
    bpm: float,
    root_hz: float,
    kit_dir: Path,
    *,
    style: str = "Organic Indie Folk",
    organic_only: bool = False,
    fast_mode: bool = False,
    mirror_dir: Path | None = None,
) -> dict[str, Any]:
    """Slice & export a 64-pad Push 3 micro-sample kit (01_*.wav..64_*.wav + kit.json) + Notes 36..99 groove."""
    kit_dir.mkdir(parents=True, exist_ok=True)
    beat_s = 60.0 / max(40.0, min(240.0, float(bpm)))
    slice_len = max(int(0.14 * sr), min(int((0.45 if fast_mode else 0.75) * sr), int(beat_s * sr)))

    if source_audio is not None and len(source_audio) >= int(0.2 * sr):
        stereo = as_stereo(source_audio)
    else:
        # Synthesize rich harmonic + percussive source material locked to root_hz & bpm
        dur_n = max(int(4.0 * beat_s * sr), slice_len * 16)
        t = np.arange(dur_n, dtype=np.float64) / sr
        env = np.exp(-((t % (beat_s * 0.5)) / (beat_s * 0.5)) * 5.0)
        tone = (
            0.45 * np.sin(2 * np.pi * root_hz * 2.0 * t)
            + 0.30 * np.sin(2 * np.pi * root_hz * 3.0 * t)
            + 0.20 * np.sin(2 * np.pi * root_hz * 4.0 * t)
        ) * env
        stereo = np.stack([tone, tone * 0.95], axis=1)

    mono = stereo.mean(axis=1)
    n_total = len(mono)

    # Pick 16 stratified active slice centers across the source audio
    base_slices: list[np.ndarray] = []
    zone_w = max(1, n_total // 16)
    for idx in range(16):
        z0 = idx * zone_w
        z1 = min(n_total, (idx + 1) * zone_w)
        # Find local peak frame inside zone if available
        if z1 - z0 > slice_len:
            seg_z = mono[z0 : z1 - slice_len // 2]
            step = max(1, len(seg_z) // 16)
            best_off = int(np.argmax(np.abs(seg_z[::step]))) * step
            start = _snap_zero_crossing(mono, z0 + best_off, sr)
        else:
            start = _snap_zero_crossing(mono, z0 % max(1, n_total - 64), sr)
        end = min(n_total, start + slice_len)
        seg = stereo[start:end]
        if len(seg) < int(0.08 * sr):
            seg = np.pad(seg, ((0, max(0, int(0.12 * sr) - len(seg))), (0, 0)))
        base_slices.append(seg)

    target_rms, _ = active_p85_rms(stereo, sr)
    target_rms = max(0.05, min(0.22, target_rms))

    pads: list[dict[str, Any]] = []
    zone_lines: list[str] = []
    lpf_hz = 4400.0 if (organic_only or "organic indie" in style.lower() or "lo-fi" in style.lower()) else 4550.0

    for pad_idx in range(64):
        bank = pad_idx // 16  # 0..3
        sub = pad_idx % 16
        midi_note = 36 + pad_idx
        raw = base_slices[sub]

        if bank == 0:
            # Bank 1 (36..51): Clean / Tape Punch 0st Chops
            proc = varispeed_chop(raw, sr, semitones=0.0, lpf_hz=11000.0 if not organic_only else lpf_hz)
            cat = "chop_0st"
            choke = 1
            pan = 0.0
        elif bank == 1:
            # Bank 2 (52..67): Warm < 4.6 kHz Varispeed -5st Chops
            proc = varispeed_chop(raw, sr, semitones=-5.0, lpf_hz=lpf_hz)
            cat = "varispeed_neg5st"
            choke = 1
            pan = -0.22 if sub % 2 == 0 else 0.22
        elif bank == 2:
            # Bank 3 (68..83): Warm < 4.6 kHz Half-Speed -12st Chops
            proc = varispeed_chop(raw, sr, semitones=-12.0, lpf_hz=min(4200.0, lpf_hz))
            cat = "varispeed_neg12st"
            choke = 1
            pan = -0.32 if sub % 2 == 0 else 0.32
        else:
            # Bank 4 (84..99): Beat-Locked Reverse Swells & Ghost Micro-Chops
            rev = raw[::-1].copy()
            if sub % 4 == 3 and not organic_only:
                proc = varispeed_chop(rev, sr, semitones=-5.0, lpf_hz=lpf_hz)
                cat = "rev_varispeed"
            else:
                proc = apply_cosine_fades(rev, sr, fade_in_ms=18.0, fade_out_ms=10.0)
                if organic_only:
                    proc = lowpass_warm(proc, sr, cutoff_hz=4200.0, order=2)
                cat = "reverse_swell"
            choke = 0
            pan = ((sub % 4) - 1.5) * 0.22

        # Cap max pad length for snappy triggering
        max_pad_n = int((0.65 if fast_mode else 1.1) * sr)
        if len(proc) > max_pad_n:
            proc = apply_cosine_fades(proc[:max_pad_n], sr, fade_in_ms=3.0, fade_out_ms=12.0)

        # Level-match pad via active p85 RMS + soft tanh ceiling (-1.0 dBFS)
        p_rms, _ = active_p85_rms(proc, sr)
        gain = max(0.25, min(4.0, target_rms / max(p_rms, 1e-6)))
        proc = soft_tanh_ceiling(proc * gain, ceiling=CEIL_NEG1_DBFS)

        fname = f"{pad_idx + 1:02d}_{_slug(cat)}_{sub + 1:02d}.wav"
        wav_path = kit_dir / fname
        if wav_path.is_symlink():
            wav_path.unlink()   # a link planted at a pad name is replaced, never written through
        sf.write(str(wav_path), proc.astype(np.float32), sr, subtype="PCM_24")

        pads.append({
            "index": pad_idx,
            "pad_number": pad_idx + 1,
            "midi_note": midi_note,
            "note_name": _midi_note_name(midi_note),
            "bank": bank + 1,
            "category": cat,
            "name": f"{cat} {sub + 1}",
            "wav_file": fname,
            "wav_path": str(wav_path),
            "duration_s": round(len(proc) / float(sr), 4),
            "gain_db": 0.0,
            "pan": round(float(pan), 3),
            "choke_group": choke,
        })
        zone_lines.append(f"{wav_path}|{midi_note}|{midi_note}|{midi_note}|0|127|0|0|0.0|{pan:.3f}|0.0|0.0|1.0|0")

    kit_manifest = {
        "ok": True,
        "format": "hypnosampler_64pad_v1",
        "name": f"{style} 64-Pad Kit",
        "style": style,
        "bpm": round(float(bpm), 2),
        "sr": int(sr),
        "pad_count": 64,
        "note_range": [36, 99],
        "pads": pads,
        "zones_text": "\n".join(zone_lines),
    }
    kit_json_path = kit_dir / "kit.json"
    _atomic_write_text(kit_json_path, json.dumps(kit_manifest, indent=2))

    mirrored_path = None
    if mirror_dir is not None:
        mirror_dir.mkdir(parents=True, exist_ok=True)

        def _mirror_manifest(dests: list[Path]) -> str:
            m_pads = []
            m_zones = []
            for p, dst_f in zip(pads, dests):
                m_pads.append(dict(p, wav_path=str(dst_f)))
                n = p["midi_note"]
                m_zones.append(f"{dst_f}|{n}|{n}|{n}|0|127|0|0|0.0|{p['pan']:.3f}|0.0|0.0|1.0|0")
            return json.dumps(dict(kit_manifest, pads=m_pads, zones_text="\n".join(m_zones)), indent=2)

        with _kit_dir_lock(mirror_dir) as locked:
            _replace_mirror_pads(mirror_dir, [Path(p["wav_path"]) for p in pads], _mirror_manifest, sweep=locked)
        mirrored_path = str(mirror_dir)

    midi_clip = build_64pad_midi_groove(
        style=style,
        bpm=bpm,
        kit_dir=kit_dir,
        kit_json=kit_json_path,
        start_beats=0.0,
    )
    return {
        "kit_dir": str(kit_dir),
        "kit_json": str(kit_json_path),
        "mirrored_dir": mirrored_path,
        "pad_count": 64,
        "note_range": [36, 99],
        "midi_clips": [midi_clip],
    }


def build_64pad_midi_groove(
    *,
    style: str,
    bpm: float,
    kit_dir: Path,
    kit_json: Path,
    start_beats: float = 0.0,
) -> dict[str, Any]:
    """Generate a 4-bar A/B/A'/Fill 16-step swung groove across MIDI Notes 36..99."""
    low = style.lower()
    swing = 0.02 if ("trance" in low or "house" in low) else 0.045

    # 16-step patterns per bar (step 0..15 -> beat offset step * 0.25)
    # Uses all 4 banks across 36..99:
    #   36..51 (Bank 1 clean chops), 52..67 (Bank 2 -5st), 68..83 (Bank 3 -12st), 84..99 (Bank 4 reverse swells)
    bar_templates = {
        "A": [
            (0, 36, 0.50, 112), (2, 52, 0.25, 86), (4, 40, 0.45, 102), (6, 68, 0.50, 90),
            (8, 37, 0.50, 108), (10, 54, 0.25, 84), (12, 42, 0.45, 104), (14, 84, 0.50, 88),
        ],
        "B": [
            (0, 38, 0.50, 114), (3, 56, 0.25, 88), (4, 41, 0.45, 104), (7, 70, 0.35, 92),
            (8, 39, 0.50, 110), (10, 58, 0.25, 86), (12, 44, 0.40, 105), (15, 86, 0.25, 90),
        ],
        "A_prime": [
            (0, 36, 0.50, 115), (2, 60, 0.25, 90), (4, 43, 0.45, 104), (6, 72, 0.45, 94),
            (8, 45, 0.50, 110), (11, 62, 0.25, 88), (12, 46, 0.40, 106), (14, 88, 0.50, 92),
        ],
        "Fill": [
            (0, 47, 0.45, 112), (2, 64, 0.25, 90), (4, 48, 0.40, 106), (6, 76, 0.40, 96),
            (8, 50, 0.30, 108), (10, 66, 0.25, 98), (12, 82, 0.22, 104), (13, 91, 0.22, 108),
            (14, 95, 0.22, 112), (15, 99, 0.25, 118),
        ],
    }
    order = ["A", "B", "A_prime", "Fill"]
    notes: list[dict[str, Any]] = []
    for bar_idx, sec_name in enumerate(order):
        bar_beat = bar_idx * 4.0
        for step, pitch, dur, vel in bar_templates[sec_name]:
            sw = swing if (step % 2 == 1) else 0.0
            st = round(bar_beat + step * 0.25 + sw, 4)
            notes.append({
                "pitch": max(36, min(99, int(pitch))),
                "start_time": st,
                "duration": round(float(dur), 4),
                "velocity": max(1, min(127, int(vel))),
                "mute": False,
                "section": sec_name,
            })

    return {
        "name": f"64-Pad {style} Groove",
        "track_name": "[HypnoRemix] 64-Pad Sampler Kit",
        "instrument": "HypnoSampler",
        "kit_dir": str(kit_dir),
        "kit_json": str(kit_json),
        "start_beats": float(start_beats),
        "length_beats": 16.0,
        "bars": 4,
        "bpm": round(float(bpm), 2),
        "structure": ["A", "B", "A'", "Fill"],
        "swing_beats": swing,
        "note_range": [36, 99],
        "notes": notes,
    }


def render_overlap_safe_vocal_comp(
    clips: list[dict[str, Any]],
    *,
    out_path: str | Path | None = None,
    target_sr: int = 48000,
    fade_ms: float = 11.0,
    min_overlap_ms: float = 20.0,
) -> dict[str, Any]:
    """Render overlapping vocal comp clips while preserving > 20 ms phrase overlaps.

    Applies smooth 10-12 ms raised-cosine edge fades/crossfades so zero consonant pickups
    or phrase tails ever click or get truncated.
    """
    if not clips:
        raise ValueError("No vocal clips provided for overlap-safe comp rendering")

    fade_ms = max(10.0, min(12.0, float(fade_ms)))
    loaded: list[dict[str, Any]] = []
    max_end_s = 0.0

    for idx, clip in enumerate(clips):
        start_s = max(0.0, float(clip.get("start_s", 0.0)))
        gain_db = float(clip.get("gain_db", 0.0))
        gain_lin = 10.0 ** (gain_db / 20.0)
        if "audio" in clip and clip["audio"] is not None:
            raw = as_stereo(np.asarray(clip["audio"], dtype=np.float64))
            sr_in = int(clip.get("sr", target_sr))
        else:
            p = Path(str(clip["path"]))
            d, sr_in = sf.read(str(p), dtype="float64", always_2d=True)
            raw = as_stereo(d)

        if sr_in != target_sr:
            raw = resample_audio(raw, sr_in, target_sr)

        # Optional offset/end trim inside clip
        off_s = max(0.0, float(clip.get("offset_s", 0.0)))
        if off_s > 0.0:
            raw = raw[int(round(off_s * target_sr)) :]
        if clip.get("duration_s") is not None:
            dur_n = max(1, int(round(float(clip["duration_s"]) * target_sr)))
            raw = raw[:dur_n]

        raw = raw * gain_lin
        end_s = start_s + len(raw) / float(target_sr)
        max_end_s = max(max_end_s, end_s)
        loaded.append({
            "index": idx,
            "start_s": start_s,
            "end_s": end_s,
            "audio": raw,
        })

    loaded.sort(key=lambda c: c["start_s"])
    total_n = max(1, int(math.ceil(max_end_s * target_sr)))
    comp = np.zeros((total_n, 2), dtype=np.float64)

    overlaps_preserved: list[dict[str, Any]] = []
    crossfades_applied: list[dict[str, Any]] = []

    for i, item in enumerate(loaded):
        seg = apply_cosine_fades(item["audio"], target_sr, fade_in_ms=fade_ms, fade_out_ms=fade_ms)
        i0 = int(round(item["start_s"] * target_sr))
        i1 = min(total_n, i0 + len(seg))
        n_seg = i1 - i0
        if n_seg > 0:
            comp[i0:i1] += seg[:n_seg]

        if i + 1 < len(loaded):
            nxt = loaded[i + 1]
            ov_s = item["end_s"] - nxt["start_s"]
            ov_ms = ov_s * 1000.0
            if ov_ms > min_overlap_ms:
                overlaps_preserved.append({
                    "clip_a": item["index"],
                    "clip_b": nxt["index"],
                    "overlap_ms": round(ov_ms, 2),
                })
            elif ov_ms > 0.0:
                crossfades_applied.append({
                    "clip_a": item["index"],
                    "clip_b": nxt["index"],
                    "crossfade_ms": round(fade_ms, 2),
                })

    # Transparent unless the summed comp would actually pass -1 dBFS: a normal-level vocal is never coloured.
    if len(comp) and float(np.max(np.abs(comp))) > CEIL_NEG1_DBFS:
        comp = soft_tanh_ceiling(comp, ceiling=CEIL_NEG1_DBFS)
    written_path = None
    if out_path is not None:
        op = Path(out_path)
        op.parent.mkdir(parents=True, exist_ok=True)
        tmp = op.with_name(f".{op.stem}.{os.getpid()}.tmp.wav")
        try:
            sf.write(str(tmp), comp.astype(np.float32), target_sr, subtype="PCM_24")
            os.replace(tmp, op)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
        written_path = str(op)

    return {
        "ok": True,
        "wav_path": written_path,
        "sr": target_sr,
        "duration_s": round(total_n / float(target_sr), 4),
        "clip_count": len(loaded),
        "fade_ms": fade_ms,
        "overlaps_preserved": overlaps_preserved,
        "crossfades_applied": crossfades_applied,
        "audio": comp.astype(np.float32) if out_path is None else None,
    }


# House rule (gentle tuning): pull 35% of the way, only notes more than 20 cents off, never more than 25 cents,
# unless a person approved a bigger move for this run.
TUNE_AMOUNT_DEFAULT = 0.35
TUNE_TOLERANCE_C_DEFAULT = 20.0
TUNE_MAX_C_DEFAULT = 25.0
_ASKED_ACTIONS = ("flag", "ask", "unclear", "hold")


def gentle_tune_settings(amount=None, tolerance=None, max_cents=None, *, person_approved=False):
    """The tuning amount/tolerance/max actually used: house-rule defaults, clamped unless a person approved more."""
    a = TUNE_AMOUNT_DEFAULT if amount is None else float(amount)
    t = TUNE_TOLERANCE_C_DEFAULT if tolerance is None else float(tolerance)
    m = TUNE_MAX_C_DEFAULT if max_cents is None else float(max_cents)
    if not all(math.isfinite(v) for v in (a, t, m)):
        a, t, m = TUNE_AMOUNT_DEFAULT, TUNE_TOLERANCE_C_DEFAULT, TUNE_MAX_C_DEFAULT
    if person_approved:
        return max(0.05, min(1.0, a)), max(5.0, t), max(t, min(100.0, m))
    return max(0.05, min(TUNE_AMOUNT_DEFAULT, a)), max(TUNE_TOLERANCE_C_DEFAULT, t), min(TUNE_MAX_C_DEFAULT, max(t, m))


def _shift_timeline(tl, offset_s):
    """A harmony timeline seen from a clip whose first sample sits `offset_s` seconds into the song."""
    out = []
    for seg in tl or ():
        t0, t1 = float(seg["t0"]) - offset_s, float(seg["t1"]) - offset_s
        if t1 <= 0.0:
            continue
        out.append(dict(seg, t0=max(0.0, t0), t1=t1))
    return out


def tune_vocal_chord_safe(
    *,
    vocal_path: str | Path | None = None,
    vocal_clips: list[dict[str, Any]] | None = None,
    out_dir: Path,
    guide_path: str | Path | None = None,
    reference_path: str | Path | None = None,
    key_str: str | None = None,
    amount: float | None = None,
    tolerance: float | None = None,
    max_cents: float | None = None,
    drift: float = 0.0,
    render_audio: bool = True,
    person_approved: bool = False,
) -> dict[str, Any]:
    """Chord/harmony-safe pitch correction (HypnoMix's own tuner) + overlap-safe comp rendering.

    Uses hypnomix.studio.tune: a note halfway between two pitches that nothing resolves is flagged, never guessed;
    with a reference mix the harmony timeline (chord tone > key > nearest) decides and clashes are asked about."""
    from hypnomix.studio import tune

    amt, tol, mx = gentle_tune_settings(amount, tolerance, max_cents, person_approved=person_approved)
    out_dir.mkdir(parents=True, exist_ok=True)
    ref_tuning = ref_key = None
    harmony_tl = None
    if reference_path and Path(reference_path).exists():
        ref_tuning, ref_key, _ = tune.from_reference(str(reference_path))
        try:
            from hypnomix.studio import harmony as HM
            harmony_tl = HM.read(audio=str(reference_path))
        except Exception:  # the harmony read is a refinement; tuning still runs on the key alone
            harmony_tl = None

    guide_midi = None
    if guide_path and Path(guide_path).exists():
        g_audio, guide_sr = sf.read(str(guide_path), dtype="float32", always_2d=True)
        guide_midi = tune.track_pitch(g_audio.mean(axis=1), guide_sr)
    frames_per_s = tune.SR_A / tune.HOP

    def _tune_single_file(src_file: Path, out_file: Path, file_start_s: float = 0.0) -> dict[str, Any]:
        """file_start_s: where this file's first sample sits on the song timeline (clip start minus its trim)."""
        args = SimpleNamespace(amount=amt, tolerance=tol, max=mx, drift=float(drift), key=key_str,
                               targets="harmony" if harmony_tl else "nearest")
        y2, sr = sf.read(str(src_file), dtype="float32", always_2d=True)
        y = y2.mean(axis=1)
        midi = tune.track_pitch(y, sr)
        notes = tune.segment_notes(midi)
        base = {"input": str(src_file), "output": str(out_file), "sr": sr, "rendered": False}
        if not notes:
            shutil.copy2(src_file, out_file)
            return dict(base, notes=[], fixed_count=0, flagged_count=0, ok_count=0)

        tuning_c = ref_tuning if ref_tuning is not None else tune.estimate_tuning(notes)
        if key_str:
            key = tune.parse_key(key_str)
        elif ref_key is not None:
            key = ref_key
        else:
            r, m, _ = tune.estimate_key(notes, tuning_c)
            key = (r, m)

        g_for_clip = None
        if guide_midi is not None:
            k_off = int(round(file_start_s * frames_per_s))
            if k_off >= 0:
                g_for_clip = guide_midi[k_off:] if k_off + 10 < len(guide_midi) else None
            else:  # the file starts before the guide: pad the front so frame k still means the same moment
                g_for_clip = np.concatenate([np.full(-k_off, np.nan), guide_midi])
        if harmony_tl:
            from hypnomix.studio import harmony as HM
            shifted = _shift_timeline(harmony_tl, file_start_s)
            args._harmony = HM.frames(shifted) if shifted else None
            if args._harmony is None:
                args.targets = "nearest"

        tune.choose_targets(notes, tuning_c, key, g_for_clip, args)
        n_fix = sum(1 for n in notes if n["action"] == "fix")
        n_flag = sum(1 for n in notes if n["action"] in _ASKED_ACTIONS)
        n_ok = sum(1 for n in notes if n["action"] == "ok")

        rendered = False
        note = None
        if render_audio and n_fix > 0 and shutil.which("rubberband"):
            curve = tune.shift_curve(midi, notes, args)
            tune.render(src_file, out_file, curve, sr, len(y), y2.shape[1])
            rendered = True
        else:
            shutil.copy2(src_file, out_file)
            if n_fix > 0:
                note = ("rubberband is not installed: the take was copied unchanged; install rubberband to apply the "
                        "suggested moves" if render_audio else "analysis only: the take was copied unchanged")

        note_rows = [
            {
                "t0": round(float(n["t0"]), 3),
                "t1": round(float(n["t1"]), 3),
                "centre": round(float(n["centre"]), 3),
                "target": round(float(n["target"]), 3),
                "sung_note": tune.note_name(n["centre"]),
                "target_note": tune.note_name(n["target"]),
                "cents": round(float(n["cents"]), 1),
                "shift_semitones": round(float(n["shift"]), 4) if rendered else 0.0,
                "action": n["action"],
                "why": n["why"],
            }
            for n in notes
        ]
        rep = dict(base, rendered=rendered, key=f"{tune.NOTE_NAMES[key[0]]} {key[1]}",
                   tuning_cents=round(float(tuning_c), 2), notes=note_rows,
                   fixed_count=n_fix if rendered else 0, suggested_fix_count=n_fix,
                   flagged_count=n_flag, ok_count=n_ok)
        if note:
            rep["note"] = note
        return rep

    settings = {"amount": amt, "tolerance_cents": tol, "max_cents": mx, "person_approved": bool(person_approved)}

    # Case 1: Overlapping vocal comp clips
    if vocal_clips:
        tuned_clips: list[dict[str, Any]] = []
        clip_reports: list[dict[str, Any]] = []
        target_sr = None
        with tempfile.TemporaryDirectory(prefix="hypnomix-remixer-") as td:
            for idx, clip in enumerate(vocal_clips):
                if "audio" in clip and clip["audio"] is not None:
                    src_p = Path(td) / f"clip_{idx}.wav"
                    sr_c = int(clip.get("sr", 48000))
                    sf.write(str(src_p), np.asarray(clip["audio"], dtype=np.float32), sr_c, subtype="PCM_24")
                else:
                    src_p = Path(str(clip["path"]))
                    sr_c = sf.info(str(src_p)).samplerate
                target_sr = target_sr or sr_c  # the first clip's rate; later clips are resampled to it
                tuned_p = _non_clobbering_path(out_dir, f"tuned_clip_{idx:02d}", ".wav")
                file_start = float(clip.get("start_s", 0.0)) - max(0.0, float(clip.get("offset_s", 0.0)))
                rep = _tune_single_file(src_p, tuned_p, file_start_s=file_start)
                clip_reports.append(rep)
                new_clip = dict(clip)
                new_clip.pop("audio", None)
                new_clip["path"] = str(tuned_p)
                new_clip["sr"] = sr_c
                tuned_clips.append(new_clip)

            comp_path = _non_clobbering_path(out_dir, "vocal_comp_tuned", ".wav")
            comp_res = render_overlap_safe_vocal_comp(
                tuned_clips,
                out_path=comp_path,
                target_sr=target_sr or 48000,
                fade_ms=11.0,
                min_overlap_ms=20.0,
            )
        out = {
            "ok": True,
            "wav_path": str(comp_path),
            "settings": settings,
            "clip_reports": clip_reports,
            "fixed_count": sum(r["fixed_count"] for r in clip_reports),
            "flagged_count": sum(r["flagged_count"] for r in clip_reports),
            "ok_count": sum(r["ok_count"] for r in clip_reports),
            "overlaps_preserved": comp_res["overlaps_preserved"],
            "crossfades_applied": comp_res["crossfades_applied"],
            "fade_ms": comp_res["fade_ms"],
        }
        notes_txt = sorted({r["note"] for r in clip_reports if r.get("note")})
        if notes_txt:
            out["note"] = notes_txt[0]
        return out

    # Case 2: Single vocal WAV
    if not vocal_path or not Path(vocal_path).exists():
        raise FileNotFoundError(f"Vocal file not found: {vocal_path}")
    vp = Path(vocal_path)
    out_wav = _non_clobbering_path(out_dir, f"{_slug(vp.stem)}_tuned", ".wav")
    rep = _tune_single_file(vp, out_wav)
    out = {
        "ok": True,
        "wav_path": rep["output"],
        "settings": settings,
        "rendered": rep.get("rendered", False),
        "key": rep.get("key"),
        "tuning_cents": rep.get("tuning_cents"),
        "notes": rep["notes"],
        "fixed_count": rep["fixed_count"],
        "flagged_count": rep["flagged_count"],
        "ok_count": rep["ok_count"],
        "overlaps_preserved": [],
        "crossfades_applied": [],
        "fade_ms": 11.0,
    }
    if rep.get("note"):
        out["note"] = rep["note"]
    return out
