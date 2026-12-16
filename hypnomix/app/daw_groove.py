"""HypnoMix Studio · Live Non-Destructive Groove Pool backend (v1.4.0).

Provides:
- Built-in classic groove library: MPC 16 Swing 50–75%, SP-1200, Logic Swing,
  Latin/Clave, Reggaeton, Push/Pull Pocket, and Funk 16ths.
- Extract Groove from any audio WAV/soundfile onset profile OR MIDI note timing/velocity profile.
- Apply / Commit Groove to MIDI notes (single-batch edit payload) or audio warp markers.
- User custom groove persistence in <HYPNOMIX_HOME>/grooves.json.

POST routes (to be wired under /api/daw/groove/* in server.py / daw.py):
  POST /api/daw/groove/library
  POST /api/daw/groove/extract
  POST /api/daw/groove/apply
  POST /api/daw/groove/save
  POST /api/daw/groove/delete
"""
import math
import os
import re
import threading
import time
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np


BASE_TO_BEATS = {
    "1/4": 1.0,
    "1/8": 0.5,
    "1/16": 0.25,
    "1/32": 0.125,
}
MIN_LEN = 1.0 / 64.0
MAX_STEPS = 128
MAX_CLIP_BEATS = 4096.0          # 1024 bars: past any clip, and a bound on how many warp markers one request can ask for
_LOCK = threading.RLock()        # one read-change-write of grooves.json at a time


def _finite(v: Any, default: float) -> float:
    """`v` as a finite float; `default` for None, text that is not a number, True / False, NaN or infinity."""
    if isinstance(v, bool):
        return default
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return f if math.isfinite(f) else default


def _whole(v: Any, default: int) -> int:
    return int(_clamp(_finite(v, float(default)), -2 ** 31, 2 ** 31))


def _clamp(v: float, lo: float, hi: float) -> float:
    f = float(v)
    if f != f:                   # NaN compares false with everything: max/min would hand back `hi`
        return lo if lo > 0.0 or hi < 0.0 else 0.0
    return max(lo, min(hi, f))


def _clean_steps(steps: Any, strict: bool = False) -> List[Dict[str, Any]]:
    """Groove steps that are safe to apply: at most 128, each a finite timing offset (within half a beat) and a
    velocity scale (0.2 to 2). A step that is not an object is neutral (or a ValueError when `strict`)."""
    out: List[Dict[str, Any]] = []
    for idx, st in enumerate((steps if isinstance(steps, list) else [])[:MAX_STEPS]):
        if not isinstance(st, dict):
            if strict:
                raise ValueError("each groove step must be an object")
            st = {}
        out.append({
            "step": idx,
            "timing_beats": round(_clamp(_finite(st.get("timing_beats"), 0.0), -0.5, 0.5), 6),
            "velocity_scale": round(_clamp(_finite(st.get("velocity_scale"), 1.0), 0.2, 2.0), 4),
        })
    return out


def _grooves_file() -> Path:
    env = os.environ.get("HYPNOMIX_HOME")
    base = Path(env).expanduser() if env else Path("~/.hypnomix").expanduser()
    return base / "grooves.json"


def _swing_steps(num_steps: int, step_beats: float, swing_pct: float,
                 vel_accent: float = 0.0, offbeat_vel: float = 0.0,
                 micro_offsets: Optional[List[float]] = None) -> List[Dict[str, Any]]:
    """Generate step timing offsets (in beats) & velocity scales for a swing template.
    swing_pct = 50 -> straight (0 shift); 66.7 -> triplet; 75 -> dotted-16th heavy swing."""
    shift_frac = _clamp((swing_pct - 50.0) / 50.0, -0.5, 0.75)
    offbeat_shift = shift_frac * (step_beats * 0.5)
    steps: List[Dict[str, Any]] = []
    for i in range(num_steps):
        is_off = (i % 2) == 1
        t_off = offbeat_shift if is_off else 0.0
        if micro_offsets and i < len(micro_offsets):
            t_off += micro_offsets[i] * step_beats
        v_scale = 1.0
        if i % 4 == 0:
            v_scale += vel_accent
        elif is_off:
            v_scale += offbeat_vel
        steps.append({
            "step": i,
            "timing_beats": round(t_off, 6),
            "velocity_scale": round(_clamp(v_scale, 0.25, 1.5), 4),
        })
    return steps


def _custom_steps(step_beats: float, pattern: List[Tuple[float, float]]) -> List[Dict[str, Any]]:
    """Build groove steps from list of (fraction_of_step_offset, velocity_scale)."""
    return [
        {
            "step": idx,
            "timing_beats": round(off * step_beats, 6),
            "velocity_scale": round(_clamp(vs, 0.25, 1.5), 4),
        }
        for idx, (off, vs) in enumerate(pattern)
    ]


def _build_builtin_library() -> List[Dict[str, Any]]:
    lib: List[Dict[str, Any]] = []

    # 1. MPC 16 Swing 50%–75%
    for pct in (50, 54, 58, 62, 66, 71, 75):
        lib.append({
            "id": f"mpc_16_{pct}",
            "name": f"MPC 16 Swing {pct}%",
            "category": "MPC",
            "base": "1/16",
            "bars": 1,
            "quantize": 0.0,
            "timing": 100.0,
            "random": 0.0,
            "velocity": 20.0 if pct > 50 else 0.0,
            "builtin": True,
            "steps": _swing_steps(16, 0.25, float(pct), vel_accent=0.06, offbeat_vel=-0.08),
        })

    # 2. SP-1200 Swing
    lib.append({
        "id": "sp1200_16_56",
        "name": "SP-1200 16th 56%",
        "category": "SP-1200",
        "base": "1/16",
        "bars": 1,
        "quantize": 0.0,
        "timing": 100.0,
        "random": 4.0,
        "velocity": 35.0,
        "builtin": True,
        "steps": _swing_steps(
            16, 0.25, 56.0, vel_accent=0.12, offbeat_vel=-0.12,
            micro_offsets=[0.0, 0.02, -0.01, 0.03, 0.01, 0.02, -0.01, 0.04,
                           0.0, 0.03, -0.01, 0.02, 0.01, 0.02, 0.0, 0.03],
        ),
    })
    lib.append({
        "id": "sp1200_16_62",
        "name": "SP-1200 16th 62% Crunchy",
        "category": "SP-1200",
        "base": "1/16",
        "bars": 1,
        "quantize": 0.0,
        "timing": 100.0,
        "random": 6.0,
        "velocity": 40.0,
        "builtin": True,
        "steps": _swing_steps(16, 0.25, 62.0, vel_accent=0.14, offbeat_vel=-0.14),
    })

    # 3. Logic Swing
    for tag, pct, base in (
        ("logic_16_b", 55.0, "1/16"),
        ("logic_16_c", 60.0, "1/16"),
        ("logic_16_d", 65.0, "1/16"),
        ("logic_8_c", 60.0, "1/8"),
    ):
        sb = BASE_TO_BEATS[base]
        nsteps = int(round(4.0 / sb))
        suffix = tag.split("_")[-1].upper()
        lib.append({
            "id": tag,
            "name": f"Logic {base} Swing {suffix} ({int(pct)}%)",
            "category": "Logic Swing",
            "base": base,
            "bars": 1,
            "quantize": 0.0,
            "timing": 100.0,
            "random": 0.0,
            "velocity": 15.0,
            "builtin": True,
            "steps": _swing_steps(nsteps, sb, pct, vel_accent=0.05, offbeat_vel=-0.06),
        })

    # 4. Latin / Clave
    lib.append({
        "id": "latin_son_clave_32",
        "name": "Latin Son Clave 3-2",
        "category": "Latin / Clave",
        "base": "1/16",
        "bars": 1,
        "quantize": 0.0,
        "timing": 100.0,
        "random": 0.0,
        "velocity": 45.0,
        "builtin": True,
        "steps": _custom_steps(0.25, [
            (0.00, 1.15), (0.04, 0.80), (-0.02, 0.85), (0.06, 1.12),
            (0.02, 0.82), (0.05, 0.85), (0.08, 1.10), (0.03, 0.78),
            (0.00, 0.90), (0.04, 0.82), (0.06, 1.14), (0.03, 0.80),
            (0.04, 1.12), (0.05, 0.80), (0.02, 0.84), (0.06, 0.82),
        ]),
    })
    lib.append({
        "id": "latin_bossa_16",
        "name": "Latin Bossa Nova 16th",
        "category": "Latin / Clave",
        "base": "1/16",
        "bars": 1,
        "quantize": 0.0,
        "timing": 100.0,
        "random": 2.0,
        "velocity": 35.0,
        "builtin": True,
        "steps": _custom_steps(0.25, [
            (0.00, 1.10), (0.05, 0.82), (0.01, 0.88), (0.09, 1.06),
            (0.02, 0.86), (0.06, 0.80), (0.08, 1.08), (0.04, 0.78),
            (0.01, 0.92), (0.06, 0.80), (0.07, 1.05), (0.04, 0.82),
            (0.00, 1.04), (0.08, 1.06), (0.02, 0.84), (0.05, 0.80),
        ]),
    })

    # 5. Reggaeton / Dembow
    lib.append({
        "id": "reggaeton_dembow",
        "name": "Reggaeton Dembow Bounce",
        "category": "Reggaeton",
        "base": "1/16",
        "bars": 1,
        "quantize": 0.0,
        "timing": 100.0,
        "random": 0.0,
        "velocity": 40.0,
        "builtin": True,
        "steps": _custom_steps(0.25, [
            (0.00, 1.18), (0.03, 0.76), (0.01, 0.82), (-0.06, 1.12),
            (0.00, 1.14), (0.04, 0.78), (0.07, 1.08), (0.03, 0.75),
            (0.00, 1.16), (0.03, 0.76), (0.01, 0.82), (-0.06, 1.12),
            (0.00, 1.14), (0.04, 0.78), (0.07, 1.08), (0.04, 0.78),
        ]),
    })

    # 6. Push / Pull Pocket
    lib.append({
        "id": "pocket_laid_back",
        "name": "Pull Pocket (Laid-Back Neo-Soul)",
        "category": "Push / Pull Pocket",
        "base": "1/16",
        "bars": 1,
        "quantize": 0.0,
        "timing": 100.0,
        "random": 5.0,
        "velocity": 30.0,
        "builtin": True,
        "steps": _custom_steps(0.25, [
            (0.02, 1.08), (0.14, 0.78), (0.06, 0.90), (0.16, 0.82),
            (0.10, 1.10), (0.15, 0.76), (0.07, 0.88), (0.18, 0.80),
            (0.02, 1.05), (0.14, 0.78), (0.06, 0.90), (0.16, 0.82),
            (0.11, 1.12), (0.15, 0.76), (0.07, 0.86), (0.19, 0.78),
        ]),
    })
    lib.append({
        "id": "pocket_push_ahead",
        "name": "Push Pocket (Ahead of the Beat)",
        "category": "Push / Pull Pocket",
        "base": "1/16",
        "bars": 1,
        "quantize": 0.0,
        "timing": 100.0,
        "random": 2.0,
        "velocity": 25.0,
        "builtin": True,
        "steps": _custom_steps(0.25, [
            (-0.04, 1.10), (-0.02, 0.88), (-0.05, 0.94), (-0.03, 0.86),
            (-0.07, 1.12), (-0.02, 0.86), (-0.04, 0.92), (-0.03, 0.88),
            (-0.04, 1.08), (-0.02, 0.88), (-0.05, 0.94), (-0.03, 0.86),
            (-0.07, 1.12), (-0.02, 0.86), (-0.04, 0.92), (-0.02, 0.90),
        ]),
    })

    # 7. Funk 16ths
    lib.append({
        "id": "funk_16_pocket",
        "name": "Funk 16ths Classic Pocket",
        "category": "Funk 16ths",
        "base": "1/16",
        "bars": 1,
        "quantize": 0.0,
        "timing": 100.0,
        "random": 3.0,
        "velocity": 50.0,
        "builtin": True,
        "steps": _custom_steps(0.25, [
            (0.00, 1.20), (0.10, 0.62), (0.02, 0.92), (0.12, 0.68),
            (0.04, 1.16), (0.11, 0.60), (0.03, 0.96), (0.13, 0.72),
            (0.00, 1.14), (0.10, 0.64), (0.02, 0.98), (0.12, 0.66),
            (0.05, 1.18), (0.11, 0.62), (0.02, 0.90), (0.14, 0.70),
        ]),
    })
    lib.append({
        "id": "funk_16_ghost",
        "name": "Funk 16ths Ghosted Break",
        "category": "Funk 16ths",
        "base": "1/16",
        "bars": 1,
        "quantize": 0.0,
        "timing": 100.0,
        "random": 4.0,
        "velocity": 60.0,
        "builtin": True,
        "steps": _custom_steps(0.25, [
            (0.00, 1.22), (0.12, 0.55), (0.03, 0.88), (0.14, 0.65),
            (0.05, 1.20), (0.13, 0.52), (0.01, 0.92), (0.15, 0.76),
            (0.01, 1.08), (0.13, 0.56), (0.02, 1.02), (0.14, 0.60),
            (0.06, 1.18), (0.12, 0.54), (0.03, 0.86), (0.15, 0.74),
        ]),
    })

    return lib


BUILTIN_GROOVES: List[Dict[str, Any]] = _build_builtin_library()
BUILTIN_BY_ID: Dict[str, Dict[str, Any]] = {g["id"]: g for g in BUILTIN_GROOVES}


def _load_custom_grooves() -> List[Dict[str, Any]]:
    # a file cut off by a crash falls back to the .bak atomic.write_json keeps (the broken one is kept as .corrupt)
    from hypnomix.core import atomic
    try:
        data = atomic.load_json(_grooves_file(), [], warn=False)
    except (OSError, ValueError):
        return []
    out: List[Dict[str, Any]] = []
    for g in data if isinstance(data, list) else []:
        # a hand-edited or damaged entry is tidied here, so the page and Apply never meet a step that is not a step
        if not isinstance(g, dict) or not isinstance(g.get("id"), (str, int)) or isinstance(g.get("id"), bool) \
                or not str(g["id"]).strip():
            continue
        item = dict(g)
        item["id"] = str(g["id"]).strip()
        item["steps"] = _clean_steps(g.get("steps"))
        if not item["steps"]:
            continue
        if str(item.get("base")) not in BASE_TO_BEATS:
            item["base"] = "1/16"
        out.append(item)
    return out


def _save_custom_grooves(items: List[Dict[str, Any]]) -> None:
    # whole or not at all, with its own temp file (two saves at once shared "grooves.tmp") and a rename that also
    # works on Windows while another program has the file open
    from hypnomix.core import atomic
    atomic.write_json(_grooves_file(), items, indent=2)


def list_grooves() -> List[Dict[str, Any]]:
    """Return built-in classic grooves followed by user-saved/extracted grooves."""
    out = [dict(g) for g in BUILTIN_GROOVES]
    for g in _load_custom_grooves():
        item = dict(g)
        item["builtin"] = False
        out.append(item)
    return out


def get_groove(groove_id: str) -> Optional[Dict[str, Any]]:
    if groove_id in BUILTIN_BY_ID:
        return dict(BUILTIN_BY_ID[groove_id])
    for g in _load_custom_grooves():
        if g.get("id") == groove_id:
            return dict(g)
    return None


def save_custom_groove(groove: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(groove, dict):
        raise ValueError("groove must be an object")
    name = str(groove.get("name") or "Extracted Groove").strip()[:80] or "Extracted Groove"
    gid = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(groove.get("id") or "").strip())[:64]
    if not gid.strip("_.") or gid in BUILTIN_BY_ID:
        slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:28] or "groove"
        gid = f"user_{slug}_{int(time.time() * 1000) % 100000}"
    base = str(groove.get("base") or "1/16")
    if base not in BASE_TO_BEATS:
        base = "1/16"
    bars = max(1, min(4, _whole(groove.get("bars"), 1)))
    steps = groove.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("groove requires non-empty steps")
    clean_steps = _clean_steps(steps, strict=True)
    entry = {
        "id": gid,
        "name": name,
        "category": str(groove.get("category") or "Extracted")[:40],
        "base": base,
        "bars": bars,
        "quantize": round(_clamp(_finite(groove.get("quantize"), 0.0), 0.0, 100.0), 2),
        "timing": round(_clamp(_finite(groove.get("timing"), 100.0), 0.0, 100.0), 2),
        "random": round(_clamp(_finite(groove.get("random"), 0.0), 0.0, 100.0), 2),
        "velocity": round(_clamp(_finite(groove.get("velocity"), 50.0), -100.0, 100.0), 2),
        "builtin": False,
        "steps": clean_steps,
    }
    with _LOCK:
        existing = [g for g in _load_custom_grooves() if g.get("id") != gid]
        existing.append(entry)
        _save_custom_grooves(existing[-128:])
    return entry


def delete_custom_groove(groove_id: str) -> bool:
    if not groove_id or groove_id in BUILTIN_BY_ID:
        return False
    with _LOCK:
        existing = _load_custom_grooves()
        filtered = [g for g in existing if g.get("id") != groove_id]
        if len(filtered) == len(existing):
            return False
        _save_custom_grooves(filtered)
    return True


def _read_audio_mono(path: Path, max_seconds: float = 16.0) -> Tuple[np.ndarray, int]:
    """Read mono float32 audio from WAV (or soundfile if available)."""
    try:
        import soundfile as sf  # type: ignore
        info = sf.info(str(path))
        sr = int(info.samplerate)
        frames = min(int(info.frames), int(sr * max_seconds))
        data, sr = sf.read(str(path), frames=frames, dtype="float32", always_2d=True)
        mono = np.mean(data, axis=1).astype(np.float32)
        return mono, int(sr)
    except Exception:
        try:
            with wave.open(str(path), "rb") as wf:
                sr = wf.getframerate()
                ch = max(1, wf.getnchannels())
                sw = wf.getsampwidth()
                n_frames = min(wf.getnframes(), int(sr * max_seconds))
                raw = wf.readframes(n_frames)
        except (wave.Error, EOFError, OSError):
            raise ValueError(f"that audio file could not be read: {path.name}") from None
        raw = raw[:len(raw) - (len(raw) % (sw * ch))]         # a file cut off mid-frame: only whole frames
        if sw == 2:
            arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        elif sw == 1:
            arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        elif sw == 3:                                           # 24-bit (it was read as 32-bit: an error or noise)
            b3 = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
            v = b3[:, 0] | (b3[:, 1] << 8) | (b3[:, 2] << 16)
            arr = np.where(v >= (1 << 23), v - (1 << 24), v).astype(np.float32) / 8388608.0
        elif sw == 4:
            arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            raise ValueError(f"that audio file could not be read: {path.name}")
        if ch > 1:
            arr = arr.reshape(-1, ch).mean(axis=1)
        return arr.astype(np.float32), int(sr)


def extract_groove_from_audio(
    audio_path: str,
    bpm: float = 120.0,
    base: str = "1/16",
    bars: int = 1,
    name: Optional[str] = None,
) -> Dict[str, Any]:
    """Extract a timing & velocity groove profile from any audio file's onset envelope."""
    try:
        p = Path(str(audio_path)).expanduser()
    except (RuntimeError, ValueError):
        raise ValueError(f"audio file not found: {audio_path}") from None
    if not p.is_file():
        raise ValueError(f"audio file not found: {audio_path}")
    if base not in BASE_TO_BEATS:
        base = "1/16"
    bpm = _clamp(_finite(bpm, 120.0) or 120.0, 40.0, 240.0)
    bars = max(1, min(4, _whole(bars, 1)))
    step_beats = BASE_TO_BEATS[base]
    steps_per_bar = int(round(4.0 / step_beats))
    total_steps = steps_per_bar * bars

    y, sr = _read_audio_mono(p, max_seconds=max(4.0, (bars * 4.0 + 1.0) * (60.0 / bpm)))
    if sr <= 0:
        raise ValueError("audio clip is too short to extract groove")
    y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)     # a float file can hold NaN: it would blank every onset

    # Fast high-resolution spectral-flux + RMS onset strength envelope (~5.8ms hop at 44.1kHz)
    hop = max(64, int(round(sr * 0.005)))
    win = hop * 4
    if len(y) < win + 2 * hop:                                 # fewer samples than one analysis window: nothing to read
        raise ValueError("audio clip is too short to extract groove")
    n_frames = max(1, (len(y) - win) // hop)
    hann = np.hanning(win).astype(np.float32)
    prev_mag = None
    flux = np.zeros(n_frames, dtype=np.float32)
    rms = np.zeros(n_frames, dtype=np.float32)
    for fi in range(n_frames):
        seg = y[fi * hop: fi * hop + win] * hann
        rms[fi] = float(np.sqrt(np.mean(seg * seg) + 1e-12))
        mag = np.abs(np.fft.rfft(seg))
        if prev_mag is not None:
            diff = mag - prev_mag
            flux[fi] = float(np.sum(diff[diff > 0.0]))
        prev_mag = mag

    # Adaptive local-median threshold peak picking
    env = flux / (float(np.max(flux)) + 1e-9)
    med_rad = max(2, int(round(0.05 * sr / hop)))
    min_dist = max(2, int(round(0.035 * sr / hop)))
    peaks: List[Tuple[float, float]] = []
    last_pk = -min_dist
    for fi in range(1, n_frames - 1):
        if env[fi] < 0.12:
            continue
        if env[fi] >= env[fi - 1] and env[fi] >= env[fi + 1]:
            lo = max(0, fi - med_rad)
            hi = min(n_frames, fi + med_rad + 1)
            local_med = float(np.median(env[lo:hi]))
            if env[fi] > local_med + 0.10 and (fi - last_pk) >= min_dist:
                t_sec = (fi * hop) / float(sr)
                t_beats = t_sec * (bpm / 60.0)
                strength = float(rms[fi])
                peaks.append((t_beats, strength))
                last_pk = fi

    # Map detected onsets to their nearest grid step inside the groove loop
    slot_offsets: List[List[float]] = [[] for _ in range(total_steps)]
    slot_amps: List[List[float]] = [[] for _ in range(total_steps)]
    loop_beats = total_steps * step_beats
    for t_b, amp in peaks:
        wrapped = t_b % loop_beats
        nearest_idx = int(round(wrapped / step_beats)) % total_steps
        ideal_b = nearest_idx * step_beats
        delta = wrapped - ideal_b
        # handle wrap-around near loop boundary
        if delta > loop_beats * 0.5:
            delta -= loop_beats
        elif delta < -loop_beats * 0.5:
            delta += loop_beats
        if abs(delta) <= step_beats * 0.45:
            slot_offsets[nearest_idx].append(delta)
            slot_amps[nearest_idx].append(amp)

    all_amps = [a for sub in slot_amps for a in sub]
    mean_amp = float(np.mean(all_amps)) if all_amps else 1.0
    steps: List[Dict[str, Any]] = []
    for idx in range(total_steps):
        t_off = float(np.mean(slot_offsets[idx])) if slot_offsets[idx] else 0.0
        v_scale = (float(np.mean(slot_amps[idx])) / (mean_amp + 1e-9)) if slot_amps[idx] else 1.0
        steps.append({
            "step": idx,
            "timing_beats": round(_clamp(t_off, -step_beats * 0.45, step_beats * 0.45), 6),
            "velocity_scale": round(_clamp(v_scale, 0.35, 1.5), 4),
        })

    label = str(name or f"Extracted · {p.stem}").strip()[:80]
    slug = re.sub(r"[^a-z0-9]+", "_", p.stem.lower()).strip("_")[:24] or "audio"
    return {
        "id": f"ext_{slug}_{int(time.time() * 1000) % 100000}",
        "name": label,
        "category": "Extracted",
        "base": base,
        "bars": bars,
        "quantize": 0.0,
        "timing": 100.0,
        "random": 0.0,
        "velocity": 50.0,
        "builtin": False,
        "onsets_detected": len(peaks),
        "steps": steps,
    }


def extract_groove_from_midi(
    notes: List[Dict[str, Any]],
    base: str = "1/16",
    bars: int = 1,
    name: Optional[str] = None,
) -> Dict[str, Any]:
    """Extract a timing & velocity groove profile from MIDI note start beats and velocities."""
    if base not in BASE_TO_BEATS:
        base = "1/16"
    bars = max(1, min(4, _whole(bars, 1)))
    step_beats = BASE_TO_BEATS[base]
    steps_per_bar = int(round(4.0 / step_beats))
    total_steps = steps_per_bar * bars
    loop_beats = total_steps * step_beats

    slot_offsets: List[List[float]] = [[] for _ in range(total_steps)]
    slot_vels: List[List[float]] = [[] for _ in range(total_steps)]

    notes = [n for n in (notes if isinstance(notes, list) else []) if isinstance(n, dict)]
    for n in notes:
        t = _finite(n.get("t", n.get("startBeats", n.get("startRegionBeats", 0.0))), float("nan"))
        v = _finite(n.get("vel", n.get("velocity", 100.0)), 100.0)
        if t != t:                                  # a note with no usable start says nothing about the feel
            continue
        wrapped = t % loop_beats
        nearest_idx = int(round(wrapped / step_beats)) % total_steps
        ideal_b = nearest_idx * step_beats
        delta = wrapped - ideal_b
        if delta > loop_beats * 0.5:
            delta -= loop_beats
        elif delta < -loop_beats * 0.5:
            delta += loop_beats
        if abs(delta) <= step_beats * 0.48:
            slot_offsets[nearest_idx].append(delta)
            slot_vels[nearest_idx].append(_clamp(v, 1.0, 127.0))

    all_vels = [v for sub in slot_vels for v in sub]
    mean_vel = float(np.mean(all_vels)) if all_vels else 100.0
    steps: List[Dict[str, Any]] = []
    for idx in range(total_steps):
        t_off = float(np.mean(slot_offsets[idx])) if slot_offsets[idx] else 0.0
        v_scale = (float(np.mean(slot_vels[idx])) / (mean_vel + 1e-9)) if slot_vels[idx] else 1.0
        steps.append({
            "step": idx,
            "timing_beats": round(_clamp(t_off, -step_beats * 0.45, step_beats * 0.45), 6),
            "velocity_scale": round(_clamp(v_scale, 0.3, 1.5), 4),
        })

    label = str(name or "Extracted MIDI Groove").strip()[:80]
    slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:24] or "midi"
    return {
        "id": f"ext_{slug}_{int(time.time() * 1000) % 100000}",
        "name": label,
        "category": "Extracted",
        "base": base,
        "bars": bars,
        "quantize": 0.0,
        "timing": 100.0,
        "random": 0.0,
        "velocity": 50.0,
        "builtin": False,
        "notes_analyzed": len(notes),
        "steps": steps,
    }


def apply_groove_to_notes(
    notes: List[Dict[str, Any]],
    groove: Dict[str, Any],
    global_amount: float = 100.0,
    seed: int = 140,
) -> Dict[str, Any]:
    """Apply a Groove Pool template (Base, Quantize, Timing, Random, Velocity, Global 0–130%) to MIDI notes."""
    base = str(groove.get("base") or "1/16")
    step_beats = BASE_TO_BEATS.get(base, 0.25)
    steps = _clean_steps(groove.get("steps"))       # a groove sent by the page or read from disk: only real steps
    total_steps = max(1, len(steps))

    g_amt = _clamp(_finite(global_amount, 100.0), 0.0, 130.0) / 100.0
    q_amt = _clamp(_finite(groove.get("quantize"), 0.0), 0.0, 100.0) / 100.0
    t_amt = (_clamp(_finite(groove.get("timing"), 100.0), 0.0, 100.0) / 100.0) * g_amt
    r_amt = (_clamp(_finite(groove.get("random"), 0.0), 0.0, 100.0) / 100.0) * g_amt
    v_amt = (_clamp(_finite(groove.get("velocity"), 0.0), -100.0, 100.0) / 100.0) * g_amt

    rng = np.random.default_rng(_whole(seed, 140) & 0xFFFFFFFF)
    out_notes: List[Dict[str, Any]] = []
    edits: List[Dict[str, Any]] = []

    for n in (notes if isinstance(notes, list) else []):
        if not isinstance(n, dict):
            continue
        item = dict(n)
        orig_t = _finite(item.get("t", item.get("startBeats", 0.0)), float("nan"))
        if orig_t != orig_t or abs(orig_t) > 1e9:   # no usable start: the note goes back as it came, never an error
            out_notes.append(item)
            continue
        orig_v = int(round(_clamp(_finite(item.get("vel", item.get("velocity", 100)), 100.0), 1.0, 127.0)))
        idx = int(round(orig_t / step_beats))
        grid_t = idx * step_beats
        slot = steps[idx % total_steps] if steps else {"timing_beats": 0.0, "velocity_scale": 1.0}

        # 1. Pre-quantize pull toward nearest base grid step
        t_q = orig_t + (grid_t - orig_t) * q_amt
        # 2. Groove template timing offset
        t_shift = float(slot.get("timing_beats", 0.0)) * t_amt
        # 3. Random micro-timing feel (up to ±20% of a step)
        t_rand = float(rng.uniform(-1.0, 1.0)) * (step_beats * 0.20) * r_amt if r_amt > 0.0 else 0.0
        new_t = round(max(0.0, t_q + t_shift + t_rand), 6)

        # 4. Velocity shaping (positive follows groove accents, negative inverts them)
        v_scale = float(slot.get("velocity_scale", 1.0))
        if v_amt >= 0.0:
            eff_scale = 1.0 + (v_scale - 1.0) * v_amt
        else:
            eff_scale = 1.0 - (v_scale - 1.0) * abs(v_amt)
        new_v = int(round(_clamp(orig_v * eff_scale, 1.0, 127.0)))

        item["t"] = new_t
        item["vel"] = new_v
        out_notes.append(item)

        nid = item.get("noteId")
        if nid is not None and str(nid) != "":
            ed: Dict[str, Any] = {"noteId": str(nid)}
            changed = False
            if abs(new_t - orig_t) > 1e-6:
                ed["startBeats"] = new_t
                changed = True
            if new_v != orig_v:
                ed["velocity"] = new_v
                changed = True
            if changed:
                edits.append(ed)

    return {"notes": out_notes, "edits": edits, "groove_id": groove.get("id", "")}


def compute_groove_warp_markers(
    clip_length_beats: float,
    groove: Dict[str, Any],
    sample_rate: int = 48000,
    bpm: float = 120.0,
    global_amount: float = 100.0,
) -> List[Dict[str, Any]]:
    """Compute non-overlapping warp markers to commit a groove onto an audio clip via region_set_warp."""
    base = str(groove.get("base") or "1/16")
    step_beats = BASE_TO_BEATS.get(base, 0.25)
    steps = _clean_steps(groove.get("steps"))
    total_steps = max(1, len(steps))
    g_amt = _clamp(_finite(global_amount, 100.0), 0.0, 130.0) / 100.0
    t_amt = (_clamp(_finite(groove.get("timing"), 100.0), 0.0, 100.0) / 100.0) * g_amt
    sr = int(_clamp(_finite(sample_rate, 48000.0) or 48000.0, 8000.0, 768000.0))
    bpm_f = _clamp(_finite(bpm, 120.0) or 120.0, 40.0, 240.0)
    samples_per_beat = (60.0 / bpm_f) * sr

    # one length for the whole function (the loop below compared against the raw value: None was a TypeError, and a
    # huge or infinite length asked for billions of markers)
    clip_length_beats = _finite(clip_length_beats, 4.0)
    if clip_length_beats <= 0.0:
        clip_length_beats = 4.0
    if clip_length_beats > MAX_CLIP_BEATS:
        raise ValueError(f"the clip is too long to groove in one go (over {int(MAX_CLIP_BEATS)} beats)")
    n_steps = max(1, int(math.ceil(clip_length_beats / step_beats)))
    markers: List[Dict[str, Any]] = []
    prev_target = -1.0
    for i in range(n_steps + 1):
        src_beat = round(i * step_beats, 6)
        if src_beat > clip_length_beats + 1e-6:
            break
        slot = steps[i % total_steps] if steps and i < n_steps else {"timing_beats": 0.0}
        shift = float(slot.get("timing_beats", 0.0)) * t_amt if i > 0 and i < n_steps else 0.0
        tgt_beat = round(max(prev_target + MIN_LEN, src_beat + shift), 6)
        prev_target = tgt_beat
        markers.append({
            "source_sample": int(round(src_beat * samples_per_beat)),
            "source_beat": src_beat,
            "target_beat": tgt_beat,
            "target_sample": int(round(tgt_beat * samples_per_beat)),
        })
    return markers


def handle_post(path: str, body: Optional[Dict[str, Any]], session_ref: Any = None) -> Tuple[int, Dict[str, Any]]:
    """HTTP POST dispatcher for /api/daw/groove/* routes."""
    b = body if isinstance(body, dict) else {}
    try:
        if path == "/api/daw/groove/library":
            return 200, {"grooves": list_grooves()}
        if path == "/api/daw/groove/extract":
            if b.get("audio_path"):
                g = extract_groove_from_audio(
                    audio_path=str(b["audio_path"]),
                    bpm=_finite(b.get("bpm"), 120.0) or 120.0,
                    base=str(b.get("base") or "1/16"),
                    bars=_whole(b.get("bars"), 1) or 1,
                    name=b.get("name"),
                )
            elif isinstance(b.get("notes"), list):
                g = extract_groove_from_midi(
                    notes=b["notes"],
                    base=str(b.get("base") or "1/16"),
                    bars=_whole(b.get("bars"), 1) or 1,
                    name=b.get("name"),
                )
            else:
                return 400, {"error": "Provide audio_path or notes to extract a groove"}
            if b.get("save"):
                g = save_custom_groove(g)
            return 200, {"groove": g}
        if path == "/api/daw/groove/apply":
            groove = b.get("groove")
            if not isinstance(groove, dict):
                groove = get_groove(str(b.get("groove_id") or ""))
            if not groove:
                return 404, {"error": "Groove not found"}
            global_amount = _finite(b.get("global_amount"), 100.0)
            if isinstance(b.get("notes"), list):
                res = apply_groove_to_notes(
                    b["notes"], groove, global_amount=global_amount, seed=_whole(b.get("seed"), 140)
                )
                return 200, res
            if b.get("clip_length_beats") is not None:
                markers = compute_groove_warp_markers(
                    clip_length_beats=b["clip_length_beats"],
                    groove=groove,
                    sample_rate=b.get("sample_rate") or 48000,
                    bpm=b.get("bpm") or 120.0,
                    global_amount=global_amount,
                )
                return 200, {"markers": markers, "groove_id": groove.get("id", "")}
            return 400, {"error": "Provide notes or clip_length_beats"}
        if path == "/api/daw/groove/save":
            g = save_custom_groove(b.get("groove") or b)
            return 200, {"groove": g, "grooves": list_grooves()}
        if path == "/api/daw/groove/delete":
            ok = delete_custom_groove(str(b.get("id") or b.get("groove_id") or ""))
            return (200, {"deleted": True, "grooves": list_grooves()}) if ok else (404, {"error": "Custom groove not found"})
        return 404, {"error": "Unknown groove route"}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:    # bad input, never a server fault
        return 400, {"error": str(exc) or type(exc).__name__}
    except Exception as exc:
        return 500, {"error": str(exc) or type(exc).__name__}
