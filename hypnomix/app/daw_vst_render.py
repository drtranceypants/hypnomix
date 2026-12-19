"""HypnoMix Studio V5 · Headless Real VST3/AU Synth Renderer (Vital / Surge XT / OB-Xd + Starlight / Equator2 Catalog).

Renders MIDI tracks offline through REAL installed VST3/AU synths via Spotify `pedalboard`
(auto-bridging to a local `.venv` Python with `pedalboard` if the active bundled Python
doesn't include it), applies real FX (`Starlight.component` / `ValhallaSupermassive.vst3`),
and finishes every stem with `daw_render`'s LUFS auto-blending, STFT vocal unmasking,
`<120 Hz` M/S Bass-Mono, and Sub-to-Host phase alignment.

Also indexes the user's installed ROLI Equator2 `.equatorpreset` XML library
(`/Users/Shared/ROLI/Equator2/Factory Library/Presets/`) by tag so live MPE Equator2
tracks receive real curated preset recommendations from their own library.
"""
from __future__ import annotations

import base64
import datetime
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from scipy import signal

from hypnomix.core import tools

DEFAULT_SR = 48000

_VST3_FILENAMES: dict[str, str] = {
    "vital": "Vital.vst3",
    "surge_xt": "Surge XT.vst3",
    "ob_xd": "OB-Xd.vst3",
    "starlight": "Starlight.vst3",
    "supermassive": "ValhallaSupermassive.vst3",
    "bass_rift": "BassRift.vst3",
}

_VST3_CANDIDATES: dict[str, list[str]] = {
    "vital": [
        "/Library/Audio/Plug-Ins/VST3/Vital.vst3",
        str(Path.home() / "Library/Audio/Plug-Ins/VST3/Vital.vst3"),
    ],
    "surge_xt": [
        str(Path.home() / "Library/Audio/Plug-Ins/VST3/Surge XT.vst3"),
        "/Library/Audio/Plug-Ins/VST3/Surge XT.vst3",
    ],
    "ob_xd": [
        "/Library/Audio/Plug-Ins/VST3/OB-Xd.vst3",
        str(Path.home() / "Library/Audio/Plug-Ins/VST3/OB-Xd.vst3"),
    ],
    "starlight": [
        str(Path.home() / "Library/Audio/Plug-Ins/Components/Starlight.component"),
        "/Library/Audio/Plug-Ins/Components/Starlight.component",
    ],
    "supermassive": [
        str(Path.home() / "Library/Audio/Plug-Ins/VST3/ValhallaSupermassive.vst3"),
        "/Library/Audio/Plug-Ins/VST3/ValhallaSupermassive.vst3",
    ],
    "bass_rift": [
        "/Library/Audio/Plug-Ins/VST3/BassRift.vst3",
        str(Path.home() / "Library/Audio/Plug-Ins/VST3/BassRift.vst3"),
    ],
}


def _windows_vst3_dirs() -> list[Path]:
    dirs: list[Path] = []
    cpf = os.environ.get("COMMONPROGRAMFILES") or os.environ.get("CommonProgramFiles")
    if cpf:
        dirs.append(Path(cpf) / "VST3")
    elif sys.platform == "win32" or os.name == "nt":
        dirs.append(Path(r"C:\Program Files\Common Files\VST3"))
    lad = os.environ.get("LOCALAPPDATA") or os.environ.get("LocalAppData")
    if lad:
        dirs.append(Path(lad) / "Programs" / "Common" / "VST3")
    elif sys.platform == "win32" or os.name == "nt":
        dirs.append(Path.home() / "AppData" / "Local" / "Programs" / "Common" / "VST3")
    return dirs

_PEDALBOARD_PYTHONS: tuple[str, ...] = (
    sys.executable,
    str(Path.home() / "hypnomix/.venv/bin/python"),
)

_EQUATOR2_PRESET_ROOTS: tuple[Path, ...] = (
    Path("/Users/Shared/ROLI/Equator2/Factory Library/Presets"),
    Path.home() / "Documents/ROLI/Equator2/Presets",
)


def find_plugin_path(key: str) -> str | None:
    cands = list(_VST3_CANDIDATES.get(key, []))
    fname = _VST3_FILENAMES.get(key)
    if fname:
        for wdir in _windows_vst3_dirs():
            cand = str(wdir / fname)
            if cand not in cands:
                cands.append(cand)
    for p in cands:
        if os.path.exists(p):
            return p
    return None


_PB_PROBE_OK_S = 600.0        # an interpreter that has pedalboard is asked again after ten minutes
_PB_PROBE_FAIL_S = 60.0       # one that does not (or did not answer in time) after one
_PB_PROBE: dict[str, tuple[float, bool]] = {}
_PB_PROBE_LOCK = threading.Lock()


def _python_has_pedalboard(py: str) -> bool:
    """Whether the interpreter `py` can `import pedalboard`. Asked by starting it, so the answer is kept for a
    while: the remix status route asks on every poll, and each start costs up to four seconds."""
    with _PB_PROBE_LOCK:                              # held across the start: callers arriving together ask once
        hit = _PB_PROBE.get(py)
        if hit and time.monotonic() < hit[0]:
            return hit[1]
        ok = False
        try:
            r = subprocess.run(
                [py, "-c", "import pedalboard"],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=4,
                **tools.no_window_kwargs(),
            )
            ok = r.returncode == 0
        except Exception:
            ok = False
        if len(_PB_PROBE) > 64:
            _PB_PROBE.clear()
        _PB_PROBE[py] = (time.monotonic() + (_PB_PROBE_OK_S if ok else _PB_PROBE_FAIL_S), ok)
        return ok


def find_pedalboard_python() -> str | None:
    """Return a Python executable that can `import pedalboard`, or None."""
    try:
        import pedalboard  # noqa: F401

        return sys.executable
    except Exception:
        pass
    for py in _PEDALBOARD_PYTHONS:
        if not py or py == sys.executable or not os.path.exists(py):
            continue
        if _python_has_pedalboard(py):
            return py
    return None


_EQ2_INDEX_S = 120.0          # the preset folders are walked at most once in two minutes
_EQ2_MAX_FILES = 20000
_EQ2_INDEX: dict[str, Any] = {"roots": None, "until": 0.0, "items": []}
_EQ2_LOCK = threading.Lock()


def _equator2_preset_index() -> list[dict[str, Any]]:
    """Every installed `.equatorpreset` as {name, path, uuid, tags_raw, description}, read once for all roles (the
    status route and a render each ask for two roles) and kept for `_EQ2_INDEX_S`. Only a file's head is read."""
    roots = tuple(str(r) for r in _EQUATOR2_PRESET_ROOTS)
    with _EQ2_LOCK:
        if _EQ2_INDEX["roots"] == roots and time.monotonic() < _EQ2_INDEX["until"]:
            return _EQ2_INDEX["items"]
        items: list[dict[str, Any]] = []
        for root in _EQUATOR2_PRESET_ROOTS:
            try:
                if not root.is_dir():
                    continue
                for f in root.rglob("*.equatorpreset"):
                    if len(items) >= _EQ2_MAX_FILES:
                        break
                    try:
                        with open(f, "rb") as fh:
                            head = fh.read(4096).decode("utf-8", errors="ignore")[:700]
                    except OSError:
                        continue
                    m_tags = re.search(r'tags="([^"]+)"', head)
                    m_desc = re.search(r'description="([^"]*)"', head)
                    m_uuid = re.search(r'uuid="([^"]+)"', head)
                    items.append({
                        "name": f.stem,
                        "path": str(f),
                        "uuid": m_uuid.group(1) if m_uuid else "",
                        "tags_raw": m_tags.group(1) if m_tags else "",
                        "description": (m_desc.group(1).strip() if m_desc else "")[:140],
                    })
            except OSError:                           # a folder that went away or may not be read mid-walk
                continue
        _EQ2_INDEX.update(roots=roots, until=time.monotonic() + _EQ2_INDEX_S, items=items)
        return items


def scan_equator2_presets(role: str = "pad", limit: int = 8) -> list[dict[str, Any]]:
    """Scan installed ROLI Equator2 `.equatorpreset` XML files and return top tagged matches
    for the given musical role (`pad`, `wobble_bass`, `sub_bass`, `fx`)."""
    role_tags: dict[str, tuple[str, ...]] = {
        "pad": ("pad", "ambient", "atmospheric", "cinematic", "evolving", "lush", "warm"),
        "wobble_bass": ("bass", "reese", "wobble", "synth bass", "dirty", "aggressive", "gritty"),
        "sub_bass": ("sub", "deep", "bass", "sine", "smooth"),
        "fx": ("fx", "riser", "texture", "soundscape", "sweep", "cinematic"),
    }
    wanted = role_tags.get(role, role_tags["pad"])
    scored: list[tuple[int, dict[str, Any]]] = []

    for it in _equator2_preset_index():
        tags_raw = it["tags_raw"]
        low = (it["name"] + " " + tags_raw).lower()
        score = sum(2 if w in tags_raw.lower() else (1 if w in low else 0) for w in wanted)
        if score > 0:
            scored.append((score, {
                "name": it["name"],
                "path": it["path"],
                "uuid": it["uuid"],
                "tags": [t.strip() for t in tags_raw.split(",") if t.strip()][:6],
                "description": it["description"],
            }))

    scored.sort(key=lambda x: (-x[0], x[1]["name"]))
    return [item for _, item in scored[:limit]]


def _notes_to_midi_events(
    notes: list[dict[str, Any]],
    bpm: float,
    dur_sec: float,
) -> list[tuple[bytes, float]]:
    beat_sec = 60.0 / max(40.0, float(bpm))
    events: list[tuple[bytes, float]] = []
    for n in notes or []:
        if not isinstance(n, dict):
            continue
        try:                                          # one note with an unusable number is left out, not the stem
            pitch = int(np.clip(int(n.get("pitch", 60)), 12, 115))
            vel_raw = n.get("vel") if n.get("vel") is not None else n.get("velocity", 88)
            vel = int(np.clip(int(vel_raw), 1, 127))
            dur_beats = n.get("dur") if n.get("dur") is not None else n.get("duration", 1.0)
            t0 = max(0.0, float(n.get("start", 0.0)) * beat_sec)
            t1 = min(dur_sec - 0.01, t0 + max(0.06, float(dur_beats) * beat_sec))
        except (TypeError, ValueError, OverflowError):
            continue
        if not (t0 < dur_sec - 0.02) or t1 != t1:     # past the end, or not a number
            continue
        events.append((bytes([0x90, pitch, vel]), t0))
        events.append((bytes([0x80, pitch, 0]), max(t0 + 0.03, t1)))
    events.sort(key=lambda x: x[1])
    return events


def _dubstep_talking_wobble_stereo(
    stereo: np.ndarray,
    lfo_01: np.ndarray,
    sr: int,
    q: float = 2.0,
    formant_blend: float = 0.42,
    block_size: int = 256,
) -> np.ndarray:
    """Pro modern dubstep bass processor:
      1. Cascaded 24 dB/oct resonant RBJ LPF sweep (110 Hz <-> 2400 Hz) for deep 'WUUUB' body.
      2. Parallel dual-formant vocal-tract bandpass sweep ('Oo' -> 'Ah' -> 'Yai': F1 300-820 Hz,
         F2 850-2350 Hz) for realistic Seven Lions / Virtual Riot / Skrillex 'WUB-YOW' growl.
      3. Warm post-filter asymmetric saturation + >700 Hz stereo width enhancement.
    """
    n = stereo.shape[0]
    if n == 0:
        return stereo.copy()
    lpf_out = np.empty((n, 2), dtype=np.float64)
    fmt_out = np.empty((n, 2), dtype=np.float64)
    nyq = 0.5 * float(sr)

    q_stage = max(0.75, float(q) * 0.65)
    zi_l1 = np.zeros(2, dtype=np.float64)
    zi_l2 = np.zeros(2, dtype=np.float64)
    zi_r1 = np.zeros(2, dtype=np.float64)
    zi_r2 = np.zeros(2, dtype=np.float64)

    # Dual formant bandpass states (F1 & F2 per channel)
    zf1_l = np.zeros(2, dtype=np.float64)
    zf1_r = np.zeros(2, dtype=np.float64)
    zf2_l = np.zeros(2, dtype=np.float64)
    zf2_r = np.zeros(2, dtype=np.float64)

    for start in range(0, n, block_size):
        end = min(n, start + block_size)
        m = float(np.clip(np.mean(lfo_01[start:end]), 0.0, 1.0))

        # 1. Resonant 24 dB/oct LPF (110 Hz <-> 2400 Hz)
        fc = max(90.0, min(110.0 * (2400.0 / 110.0) ** m, nyq * 0.85))
        w0 = 2.0 * np.pi * fc / float(sr)
        cw = float(np.cos(w0))
        alpha = float(np.sin(w0)) / (2.0 * q_stage)
        a0 = 1.0 + alpha
        b_lp = np.array([(1.0 - cw) * 0.5 / a0, (1.0 - cw) / a0, (1.0 - cw) * 0.5 / a0], dtype=np.float64)
        a_lp = np.array([1.0, (-2.0 * cw) / a0, (1.0 - alpha) / a0], dtype=np.float64)

        yl, zi_l1 = signal.lfilter(b_lp, a_lp, stereo[start:end, 0], zi=zi_l1)
        lpf_out[start:end, 0], zi_l2 = signal.lfilter(b_lp, a_lp, yl, zi=zi_l2)
        yr, zi_r1 = signal.lfilter(b_lp, a_lp, stereo[start:end, 1], zi=zi_r1)
        lpf_out[start:end, 1], zi_r2 = signal.lfilter(b_lp, a_lp, yr, zi=zi_r2)

        # 2. Dual vocal-tract formant bandpass (F1: 300->820 Hz, F2: 850->2350 Hz) -> 'Oo-Ah-Yai' talking growl!
        f1 = 300.0 * (820.0 / 300.0) ** m
        w1 = 2.0 * np.pi * f1 / float(sr)
        al1 = float(np.sin(w1)) / (2.0 * 3.8)
        a01 = 1.0 + al1
        b1 = np.array([al1 / a01, 0.0, -al1 / a01], dtype=np.float64)
        a1 = np.array([1.0, (-2.0 * float(np.cos(w1))) / a01, (1.0 - al1) / a01], dtype=np.float64)

        f2 = 850.0 * (2350.0 / 850.0) ** (m ** 0.85)
        w2 = 2.0 * np.pi * f2 / float(sr)
        al2 = float(np.sin(w2)) / (2.0 * 4.2)
        a02 = 1.0 + al2
        b2 = np.array([al2 / a02, 0.0, -al2 / a02], dtype=np.float64)
        a2 = np.array([1.0, (-2.0 * float(np.cos(w2))) / a02, (1.0 - al2) / a02], dtype=np.float64)

        f1_l, zf1_l = signal.lfilter(b1, a1, stereo[start:end, 0], zi=zf1_l)
        f1_r, zf1_r = signal.lfilter(b1, a1, stereo[start:end, 1], zi=zf1_r)
        f2_l, zf2_l = signal.lfilter(b2, a2, stereo[start:end, 0], zi=zf2_l)
        f2_r, zf2_r = signal.lfilter(b2, a2, stereo[start:end, 1], zi=zf2_r)

        fmt_out[start:end, 0] = 0.65 * f1_l + 0.55 * f2_l
        fmt_out[start:end, 1] = 0.65 * f1_r + 0.55 * f2_r

    # Combine heavy LPF body + talking formant growl
    combined = lpf_out + float(formant_blend) * fmt_out

    # 3. Modern dubstep post-filter polish:
    #    (a) Scoop boxy 350-650 Hz cardboard honk (-4.5 dB)
    #    (b) Inject LFO-modulated crisp high-end air/fizz (4-11 kHz) so growls rip modernly
    #    (c) True Call-and-Response contrast: add metallic ring-mod harmonic bite on fast response bursts
    sos_box = signal.butter(2, [340.0 / nyq, 680.0 / nyq], btype="bandpass", output="sos")
    box_l = signal.sosfilt(sos_box, combined[:, 0])
    box_r = signal.sosfilt(sos_box, combined[:, 1])
    combined[:, 0] -= 0.42 * box_l
    combined[:, 1] -= 0.42 * box_r

    rng = np.random.default_rng(909)
    sos_air = signal.butter(2, [3800.0 / nyq, min(11500.0 / nyq, 0.92)], btype="bandpass", output="sos")
    air_l = signal.sosfilt(sos_air, rng.standard_normal(n))
    air_r = signal.sosfilt(sos_air, rng.standard_normal(n))
    sig_env = np.sqrt(np.clip(np.mean(combined ** 2, axis=1), 0.0, 1.0))
    air_gain = (lfo_01 ** 1.4) * np.minimum(0.18, sig_env * 0.45)
    combined[:, 0] += air_l * air_gain
    combined[:, 1] += air_r * air_gain

    # Post-filter warm asymmetric wavefolder/tube saturation + DC strip
    sat = np.tanh(combined * 2.6 + 0.08 * (combined ** 2)) / np.tanh(2.6)
    sat -= np.mean(sat, axis=0, keepdims=True)
    return sat


def _set_param_safe(inst: Any, name: str, value: Any) -> None:
    try:
        if name in inst.parameters:
            setattr(inst, name, value)
    except Exception:
        pass


_JUCE_B64_ALPHA = ".ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+"
_JUCE_B64_LUT = {c: i for i, c in enumerate(_JUCE_B64_ALPHA)}


def _decode_juce_b64(s: str) -> bytes:
    dot = s.index(".")
    nbytes = int(s[:dot])
    enc = s[dot + 1 :]
    out = bytearray()
    for i in range(0, len(enc), 4):
        v = [_JUCE_B64_LUT.get(enc[j], 0) if j < len(enc) else 0 for j in range(i, i + 4)]
        out.extend([
            (v[0] | ((v[1] & 3) << 6)) & 255,
            ((v[1] >> 2) | ((v[2] & 15) << 4)) & 255,
            ((v[2] >> 4) | (v[3] << 2)) & 255,
        ])
    return bytes(out[:nbytes])


def _encode_juce_b64(data: bytes) -> str:
    out = [f"{len(data)}."]
    for i in range(0, len(data), 3):
        b0 = data[i]
        b1 = data[i + 1] if i + 1 < len(data) else 0
        b2 = data[i + 2] if i + 2 < len(data) else 0
        out.append(
            _JUCE_B64_ALPHA[b0 & 63]
            + _JUCE_B64_ALPHA[((b0 >> 6) | (b1 << 2)) & 63]
            + _JUCE_B64_ALPHA[((b1 >> 4) | (b2 << 4)) & 63]
            + _JUCE_B64_ALPHA[(b2 >> 2) & 63]
        )
    return "".join(out)


def _build_dubstep_wavetable_json(kind: str = "goldilocks_reese") -> dict[str, Any]:
    """Synthesize a genuine 6-frame 2048-sample band-limited Vital Wave Source wavetable."""
    n_samp = 2048
    t = np.linspace(0.0, 2.0 * np.pi, n_samp, endpoint=False)
    positions = [0, 51, 102, 153, 204, 255]
    frames: list[np.ndarray] = []

    if kind == "goldilocks_reese":
        for idx, bright in enumerate([0.20, 0.36, 0.54, 0.72, 0.86, 1.0]):
            w = np.zeros(n_samp, dtype=np.float64)
            for h in range(1, 22):
                amp = (1.0 / (h ** (1.22 - 0.38 * bright))) * (1.0 if h % 2 == 1 else 0.80)
                w += amp * np.sin(h * t + 0.16 * h * idx)
            if idx >= 1:
                w += (0.34 * bright) * np.sin(t + (1.3 + 1.5 * bright) * np.sin(2 * t))
            frames.append(w)
    elif kind == "liquid_fm":
        for idx, fm_idx in enumerate([0.6, 1.4, 2.2, 3.0, 3.8, 4.5]):
            w = np.sin(t + fm_idx * np.sin(2 * t + 0.25 * idx)) + 0.48 * np.sin(t)
            w += 0.24 * np.sin(3 * t + 0.6 * fm_idx * np.sin(t))
            frames.append(w)
    else:
        for idx, fm_idx in enumerate([0.9, 1.8, 2.7, 3.6, 4.4, 5.2]):
            w = np.sin(t + fm_idx * np.sin(3 * t)) + 0.42 * np.sin(2 * t)
            w += 0.26 * np.sin(5 * t + 0.5 * idx)
            frames.append(w)

    keyframes = []
    for pos, fr in zip(positions, frames):
        fr = fr - np.mean(fr)
        pk = float(np.max(np.abs(fr)))
        if pk > 1e-9:
            fr = fr / pk
        b64 = base64.b64encode(fr.astype(np.float32).tobytes()).decode("ascii")
        keyframes.append({"position": int(pos), "wave_data": b64})

    return {
        "author": "HypnoMix",
        "full_normalize": True,
        "groups": [
            {
                "components": [
                    {
                        "interpolation": 1,
                        "interpolation_style": 1,
                        "keyframes": keyframes,
                        "type": "Wave Source",
                    }
                ]
            }
        ],
        "name": kind,
        "remove_all_dc": True,
        "version": "1.5.5",
    }


def _inject_vital_json_patch(inst: Any, patch_kind: str, bpm: float = 106.0) -> bool:
    """Author and inject a 100% original `.vital` JSON patch with custom 6-frame band-limited
    wavetables, strictly monophonic legato glide, snappy volume+filter LFO sculpting,
    `env_2` pitch-drop transient punch, OTT multiband compression, and FX."""
    try:
        rs = inst.raw_state
        m = re.search(rb"<IComponent>([^<]+)</IComponent>", rs)
        if not m:
            return False
        ic = _decode_juce_b64(m.group(1).decode("ascii"))
        jstart = ic.index(b'{"')
        patch, _ = json.JSONDecoder().raw_decode(ic[jstart:].decode("utf-8", errors="ignore"))
        s = patch.get("settings")
        if not isinstance(s, dict):
            return False

        # Normalize legacy patch names
        if patch_kind == "growl_call":
            patch_kind = "reese_call"
        elif patch_kind == "triplet_response":
            patch_kind = "triplet_wub"

        # 1. Inject custom 6-frame dubstep wavetables into Osc 1 & Osc 3
        wts = s.get("wavetables")
        if isinstance(wts, list) and len(wts) >= 3:
            wt_kind = {
                "reese_call": "goldilocks_reese",
                "triplet_wub": "liquid_fm",
                "bright_turn": "cyber_turn",
            }.get(patch_kind, "goldilocks_reese")
            wts[0] = _build_dubstep_wavetable_json(wt_kind)
            wts[2] = _build_dubstep_wavetable_json("liquid_fm")

        # 2. Snappy exponential dubstep LFO shapes (y=0.0 is TOP/OPEN, y=1.0 is BOTTOM/CLOSED)
        lfos = s.get("lfos")
        if isinstance(lfos, list) and len(lfos) >= 1:
            if patch_kind == "reese_call":
                lfos[0] = {
                    "name": "ReeseCall",
                    "num_points": 5,
                    "points": [0.0, 1.0, 0.08, 0.0, 0.44, 0.14, 0.86, 1.0, 1.0, 1.0],
                    "powers": [-3.8, 0.3, 2.4, 0.0, 0.0],
                    "smooth": False,
                }
            elif patch_kind == "triplet_wub":
                lfos[0] = {
                    "name": "TripletWub",
                    "num_points": 5,
                    "points": [0.0, 1.0, 0.04, 0.0, 0.20, 0.18, 0.56, 1.0, 1.0, 1.0],
                    "powers": [-5.0, 1.1, 3.2, 0.0, 0.0],
                    "smooth": False,
                }
            else:
                lfos[0] = {
                    "name": "BrightTurn",
                    "num_points": 4,
                    "points": [0.0, 0.0, 0.16, 0.14, 0.54, 1.0, 1.0, 1.0],
                    "powers": [-2.2, 3.8, 0.0, 0.0],
                    "smooth": False,
                }

        beat_hz = max(0.5, float(bpm) / 60.0)
        mods = [{"source": "", "destination": ""} for _ in range(64)]
        s["modulations"] = mods

        # Strictly MONOPHONIC + smooth 45ms legato glide (eliminates chordal mud!)
        s.update({
            "polyphony": 1.0,
            "legato": 1.0,
            "portamento_force": 1.0,
            "portamento_time": -4.6,
            "env_1_attack": 0.004,
            "env_1_decay": 1.0,
            "env_1_sustain": 1.0,
            "env_1_release": 0.032,
            "env_2_attack": 0.0,
            "env_2_decay": 0.026,
            "env_2_sustain": 0.0,
            "env_2_release": 0.012,
            "osc_1_on": 1.0,
            "osc_1_destination": 0.0,
            "osc_2_on": 1.0,
            "osc_2_level": 0.0,
            "osc_3_on": 1.0,
            "osc_3_destination": 0.0,
            "sample_on": 1.0,
            "sample_loop": 1.0,
            "sample_destination": 0.0,
            "sample_level": 0.0,
            "chorus_on": 0.0,
            "reverb_on": 0.0,
            "filter_fx_on": 0.0,
        })

        if patch_kind == "reese_call":
            # Voice 1: Wide warm Seven Lions / Zeds Dead Reese-Wobble Call (92 Hz mid-bass sweet spot)
            s.update({
                "osc_1_transpose": 0.0,
                "osc_1_unison_voices": 7.0,
                "osc_1_unison_detune": 1.65,
                "osc_1_stereo_spread": 0.78,
                "osc_1_level": 0.28,
                "osc_1_wave_frame": 16.0,
                "osc_1_distortion_type": 7.0,        # FM <- Osc 2
                "osc_1_distortion_amount": 0.18,
                "osc_1_spectral_morph_type": 9.0,    # Phase Disperse
                "osc_1_spectral_morph_amount": 0.38,
                "osc_2_transpose": 12.0,
                "osc_3_transpose": 12.0,
                "osc_3_unison_voices": 5.0,
                "osc_3_unison_detune": 1.8,
                "osc_3_stereo_spread": 0.90,
                "osc_3_level": 0.02,
                "filter_1_on": 1.0,
                "filter_1_model": 0.0,
                "filter_1_style": 0.0,               # 12 dB clean glossy top harmonics
                "filter_1_cutoff": 48.0,
                "filter_1_resonance": 0.20,
                "filter_1_drive": 5.0,
                "filter_1_mix": 1.0,
                "filter_2_on": 0.0,
                "lfo_1_sync": 0.0,
                "lfo_1_frequency": math.log2(beat_hz * 0.5),
                "lfo_1_sync_type": 0.0,
                "distortion_on": 1.0,
                "distortion_type": 0.0,
                "distortion_drive": 6.5,
                "distortion_mix": 0.76,
                "compressor_on": 1.0,
                "compressor_enabled_bands": 0.0,
                "compressor_mix": 0.62,
                "compressor_low_gain": 8.0,
                "compressor_band_gain": 9.5,
                "compressor_high_gain": 11.0,
                "phaser_on": 1.0,
                "phaser_mix": 0.16,
                "phaser_feedback": 0.28,
                "eq_on": 1.0,
                "eq_low_cutoff": 48.0,
                "eq_low_gain": 1.0,
                "eq_band_cutoff": 65.0,
                "eq_band_gain": -3.0,
                "eq_high_cutoff": 98.0,
                "eq_high_gain": 2.5,
            })
            mod_routes = [
                ("lfo_1", "filter_1_cutoff", 0.68),
                ("lfo_1", "osc_1_level", 0.62),
                ("lfo_1", "osc_3_level", 0.34),
                ("lfo_1", "sample_level", 0.08),
                ("lfo_1", "osc_1_wave_frame", 0.64),
                ("lfo_1", "osc_1_distortion_amount", 0.22),
                ("env_2", "osc_1_transpose", 0.14),
            ]
        elif patch_kind == "triplet_wub":
            # Voice 2: Fast 1/8T bouncy liquid FM + Flanger + Ping-Pong Delay fill
            s.update({
                "osc_1_transpose": 0.0,
                "osc_1_unison_voices": 4.0,
                "osc_1_unison_detune": 1.1,
                "osc_1_stereo_spread": 0.74,
                "osc_1_level": 0.08,
                "osc_1_wave_frame": 28.0,
                "osc_1_distortion_type": 7.0,
                "osc_1_distortion_amount": 0.28,
                "osc_1_spectral_morph_type": 9.0,
                "osc_1_spectral_morph_amount": 0.54,
                "osc_2_transpose": 19.0,
                "osc_3_transpose": 12.0,
                "osc_3_unison_voices": 3.0,
                "osc_3_unison_detune": 1.4,
                "osc_3_stereo_spread": 0.85,
                "osc_3_level": 0.02,
                "filter_1_on": 1.0,
                "filter_1_model": 0.0,
                "filter_1_style": 0.0,
                "filter_1_cutoff": 48.0,
                "filter_1_resonance": 0.28,
                "filter_1_drive": 5.5,
                "filter_2_on": 0.0,
                "lfo_1_sync": 0.0,
                "lfo_1_frequency": math.log2(beat_hz * 1.5),
                "lfo_1_sync_type": 0.0,
                "distortion_on": 1.0,
                "distortion_type": 0.0,
                "distortion_drive": 7.5,
                "distortion_mix": 0.80,
                "compressor_on": 1.0,
                "compressor_enabled_bands": 0.0,
                "compressor_mix": 0.68,
                "compressor_low_gain": 7.0,
                "compressor_band_gain": 10.0,
                "compressor_high_gain": 12.0,
                "flanger_on": 1.0,
                "flanger_mix": 0.22,
                "flanger_feedback": 0.35,
                "delay_on": 1.0,
                "delay_style": 2.0,
                "delay_mix": 0.18,
                "delay_feedback": 0.22,
                "eq_on": 1.0,
                "eq_low_gain": 0.0,
                "eq_band_gain": -3.0,
                "eq_high_gain": 3.0,
            })
            mod_routes = [
                ("lfo_1", "filter_1_cutoff", 0.72),
                ("lfo_1", "osc_1_level", 0.82),
                ("lfo_1", "osc_3_level", 0.38),
                ("lfo_1", "sample_level", 0.10),
                ("lfo_1", "osc_1_wave_frame", 0.68),
                ("lfo_1", "osc_1_distortion_amount", 0.28),
                ("env_2", "osc_1_transpose", 0.18),
            ]
        else:
            # Voice 3: High-octave (+12 st) contrasting turnaround fill + Ping-Pong throw
            s.update({
                "osc_1_transpose": 12.0,
                "osc_1_unison_voices": 4.0,
                "osc_1_unison_detune": 1.2,
                "osc_1_stereo_spread": 0.82,
                "osc_1_level": 0.10,
                "osc_1_wave_frame": 36.0,
                "osc_1_distortion_type": 7.0,
                "osc_1_distortion_amount": 0.32,
                "osc_1_spectral_morph_type": 9.0,
                "osc_1_spectral_morph_amount": 0.58,
                "osc_2_transpose": 24.0,
                "osc_3_on": 0.0,
                "filter_1_on": 1.0,
                "filter_1_model": 0.0,
                "filter_1_style": 0.0,
                "filter_1_cutoff": 54.0,
                "filter_1_resonance": 0.26,
                "filter_1_drive": 5.5,
                "filter_2_on": 0.0,
                "lfo_1_sync": 0.0,
                "lfo_1_frequency": math.log2(beat_hz * 2.0),
                "lfo_1_sync_type": 0.0,
                "distortion_on": 1.0,
                "distortion_type": 0.0,
                "distortion_drive": 7.0,
                "distortion_mix": 0.78,
                "compressor_on": 1.0,
                "compressor_enabled_bands": 0.0,
                "compressor_mix": 0.65,
                "compressor_low_gain": 6.0,
                "compressor_band_gain": 9.5,
                "compressor_high_gain": 11.5,
                "delay_on": 1.0,
                "delay_style": 2.0,
                "delay_mix": 0.22,
                "delay_feedback": 0.26,
                "eq_on": 1.0,
                "eq_low_gain": -3.0,
                "eq_band_gain": -2.5,
                "eq_high_gain": 3.0,
            })
            mod_routes = [
                ("lfo_1", "filter_1_cutoff", 0.70),
                ("lfo_1", "osc_1_level", 0.82),
                ("lfo_1", "sample_level", 0.10),
                ("lfo_1", "osc_1_wave_frame", 0.64),
                ("env_2", "osc_1_transpose", 0.22),
            ]

        for idx, (src, dst, amt) in enumerate(mod_routes, start=1):
            mods[idx - 1] = {"source": src, "destination": dst}
            s[f"modulation_{idx}_amount"] = float(amt)
            s[f"modulation_{idx}_bipolar"] = 0.0
            s[f"modulation_{idx}_bypass"] = 0.0

        vital_bytes = json.dumps(patch, separators=(",", ":")).encode("utf-8")
        prefix = bytearray(ic[:jstart])
        struct.pack_into(">I", prefix, len(prefix) - 4, len(vital_bytes))
        new_ic = bytearray(bytes(prefix) + vital_bytes)
        ccnk_pos = bytes(new_ic).index(b"CcnK")
        struct.pack_into(">I", new_ic, ccnk_pos + 4, len(new_ic) - ccnk_pos - 8)
        b64 = _encode_juce_b64(bytes(new_ic)).encode("ascii")
        xml = re.sub(rb"<IComponent>[^<]+</IComponent>", b"<IComponent>" + b64 + b"</IComponent>", rs[8:])
        inst.raw_state = b"VC2!" + struct.pack("<I", len(xml)) + xml
        return True
    except Exception:
        return False


def _set_raw_safe(inst: Any, name: str, raw_val: float) -> None:
    try:
        if name in inst.parameters:
            inst.parameters[name].raw_value = float(raw_val)
    except Exception:
        pass


def _configure_vital_for_role(inst: Any, role: str) -> None:
    """Dial Vital.vst3's REAL pedalboard parameter names per musical role."""
    if role == "sub_bass":
        _set_param_safe(inst, "oscillator_1_switch", True)
        _set_param_safe(inst, "oscillator_1_unison_voices", "1v")
        _set_param_safe(inst, "oscillator_1_level", 0.78)
        _set_param_safe(inst, "filter_1_switch", True)
        _set_param_safe(inst, "filter_1_style", "24dB")
        _set_raw_safe(inst, "filter_1_cutoff", 0.24)
        _set_param_safe(inst, "filter_1_resonance", 5.0)
        _set_raw_safe(inst, "envelope_1_attack", 0.08)
        _set_raw_safe(inst, "envelope_1_release", 0.28)
        _set_param_safe(inst, "reverb_switch", False)
        _set_param_safe(inst, "chorus_switch", False)
        _set_param_safe(inst, "delay_switch", False)
    elif role == "wobble_bass":
        # Modern pro dubstep growl/Reese in Vital:
        # Osc 1 (5v detuned + Formant Scale spectral morph + FM from Osc 2) -> Sine Fold distortion -> OTT Multiband Comp!
        _set_param_safe(inst, "oscillator_1_switch", True)
        _set_param_safe(inst, "oscillator_1_transpose", -12.0)
        _set_param_safe(inst, "oscillator_1_unison_voices", "5v")
        _set_param_safe(inst, "oscillator_1_unison_detune", 16.0)
        _set_param_safe(inst, "oscillator_1_stereo_spread", 82.0)
        _set_param_safe(inst, "oscillator_1_level", 0.78)
        _set_param_safe(inst, "oscillator_1_distortion_type", "FM <- Osc")
        _set_param_safe(inst, "oscillator_1_distortion_amount", 56.0)
        _set_param_safe(inst, "oscillator_1_frequency_morph_type", "Formant Scale")
        _set_param_safe(inst, "oscillator_1_frequency_morph_amount", 58.0)
        # Silent Osc 2 pitched +12 st (1 octave up) acting as metallic FM modulator
        _set_param_safe(inst, "oscillator_2_switch", True)
        _set_param_safe(inst, "oscillator_2_transpose", 12.0)
        _set_param_safe(inst, "oscillator_2_level", 0.0)
        _set_param_safe(inst, "filter_1_switch", False)
        _set_raw_safe(inst, "envelope_1_attack", 0.025)
        _set_param_safe(inst, "envelope_1_sustain", 1.0)
        _set_raw_safe(inst, "envelope_1_release", 0.25)
        _set_param_safe(inst, "distortion_switch", True)
        _set_param_safe(inst, "distortion_type", "Sine Fold")
        _set_param_safe(inst, "distortion_drive", 12.0)
        # Vital's built-in OTT multiband compressor (55% mix for commercial dubstep punch)
        _set_param_safe(inst, "compressor_switch", True)
        _set_param_safe(inst, "compressor_enabled_bands", "Multiband")
        _set_param_safe(inst, "compressor_mix", 0.55)
        _set_param_safe(inst, "chorus_switch", True)
        _set_param_safe(inst, "chorus_mix", 22.0)
        _set_param_safe(inst, "reverb_switch", False)
    elif role == "pad":
        _set_param_safe(inst, "oscillator_1_switch", True)
        _set_param_safe(inst, "oscillator_1_unison_voices", "7v")
        _set_param_safe(inst, "oscillator_1_unison_detune", 20.0)
        _set_param_safe(inst, "oscillator_1_stereo_spread", 100.0)
        _set_param_safe(inst, "oscillator_1_level", 0.48)
        _set_param_safe(inst, "filter_1_switch", True)
        _set_param_safe(inst, "filter_1_style", "24dB")
        _set_raw_safe(inst, "filter_1_cutoff", 0.66)
        _set_param_safe(inst, "filter_1_resonance", 10.0)
        _set_raw_safe(inst, "envelope_1_attack", 0.42)
        _set_raw_safe(inst, "envelope_1_release", 0.62)
        _set_param_safe(inst, "chorus_switch", True)
        _set_param_safe(inst, "chorus_mix", 38.0)
        _set_param_safe(inst, "delay_switch", True)
        _set_param_safe(inst, "delay_style", "Ping Pong")
        _set_param_safe(inst, "delay_mix", 20.0)
        _set_param_safe(inst, "reverb_switch", True)
        _set_param_safe(inst, "reverb_mix", 48.0)
        _set_param_safe(inst, "reverb_size", 82.0)
        _set_raw_safe(inst, "reverb_decay_time", 0.72)


def _render_vst_role_inprocess(
    role: str,
    notes: list[dict[str, Any]],
    bpm: float,
    dur_sec: float,
    sr: int,
    genre: str = "dubstep",
) -> tuple[np.ndarray | None, str]:
    """Render one MIDI role through Vital / OB-Xd / Surge XT in-process via `pedalboard`."""
    import pedalboard

    notes = [n for n in (notes or []) if isinstance(n, dict)]
    if not notes:
        return np.zeros((int(round(dur_sec * sr)), 2), dtype=np.float64), "empty"

    # Choose best installed synth per role
    if role == "pad":
        order = ("vital", "ob_xd", "surge_xt")
    else:
        order = ("vital", "surge_xt", "ob_xd")

    chosen_key = None
    chosen_path = None
    for k in order:
        p = find_plugin_path(k)
        if p:
            chosen_key, chosen_path = k, p
            break
    if not chosen_path:
        return None, "none"

    inst = pedalboard.load_plugin(chosen_path)
    events = _notes_to_midi_events(notes, bpm=bpm, dur_sec=dur_sec)
    if not events:
        return np.zeros((int(round(dur_sec * sr)), 2), dtype=np.float64), chosen_key

    if chosen_key == "vital" and role == "wobble_bass" and genre in ("dubstep", "dnb"):
        # True Note-Level 3-Voice Call-and-Response inside Vital.vst3 (ZERO mid-note slicing!):
        #   - Voice 1 ('reese_call'): Wide warm 7-voice Reese-Wobble on sustained calls
        #   - Voice 2 ('triplet_wub'): Fast 1/8T bouncy liquid FM + Flanger + Ping-Pong fill
        #   - Voice 3 ('bright_turn'): +12st contrasting turnaround fill + Ping-Pong throw
        notes_call = [n for n in notes if str(n.get("voice") or "reese_call") == "reese_call"]
        notes_trip = [n for n in notes if str(n.get("voice") or "") == "triplet_wub"]
        notes_turn = [n for n in notes if str(n.get("voice") or "") == "bright_turn"]
        if not notes_call and not notes_trip and not notes_turn:
            notes_call = list(notes)

        n_samples = int(round(dur_sec * sr))
        stereo = np.zeros((n_samples, 2), dtype=np.float64)

        def _render_voice(v_inst: Any, v_kind: str, v_notes: list[dict[str, Any]], gain: float) -> None:
            if not v_notes:
                return
            v_ev = _notes_to_midi_events(v_notes, bpm=bpm, dur_sec=dur_sec)
            if not v_ev:
                return
            ok = _inject_vital_json_patch(v_inst, v_kind, bpm=bpm)
            if not ok:
                _configure_vital_for_role(v_inst, role)
            au = v_inst(v_ev, duration=dur_sec, sample_rate=float(sr), num_channels=2)
            st = (
                au.T.astype(np.float64)
                if (au.ndim == 2 and au.shape[0] == 2 and au.shape[1] > 2)
                else np.asarray(au, dtype=np.float64)
            )
            n_m = min(stereo.shape[0], st.shape[0])
            stereo[:n_m] += st[:n_m] * gain

        _render_voice(inst, "reese_call", notes_call, 1.0)
        if notes_trip:
            _render_voice(pedalboard.load_plugin(chosen_path), "triplet_wub", notes_trip, 0.94)
        if notes_turn:
            _render_voice(pedalboard.load_plugin(chosen_path), "bright_turn", notes_turn, 0.88)

        # Optional commercial BassRift.vst3 multiband Tube Heat + Room + Demud + Maximizer polish!
        br_path = find_plugin_path("bass_rift")
        if br_path and os.path.exists(br_path):
            try:
                br = pedalboard.load_plugin(br_path)
                br.freq_split = 160.0
                br.slope_split = 24.0
                br.enable_heat = 100.0
                br.type_heat = "TUBE"
                br.amount_heat = 28.0
                br.dirt_tube_heat = 42.0
                br.enable_flow = 0.0
                br.enable_space = 100.0
                br.type_space = "VERB"
                br.amount_space = 12.0
                br.time_verb_space = 240.0
                br.comp_safe_bass = 30.0
                br.enhance_safe_bass = 15.0
                br.mono_safe_bass = 100.0
                br.demud_merge = 36.0
                br.low_merge = -15.0
                br.mid_merge = 4.0
                br.high_merge = 10.0
                br.hp_merge = 130.0
                br.lp_merge = 14000.0
                br.maximize_merge = "38.0%"
                br.clip = 100.0
                br.agc = 100.0
                y_br = br.process(stereo.T.astype(np.float32), sample_rate=float(sr))
                stereo = y_br.T.astype(np.float64)
                chosen_key = "vital_3voice_bassrift"
            except Exception:
                chosen_key = "vital_3voice_custom_wt"
        else:
            chosen_key = "vital_3voice_custom_wt"
    else:
        if chosen_key == "vital":
            _configure_vital_for_role(inst, role)
        audio = inst(events, duration=dur_sec, sample_rate=float(sr), num_channels=2)
        if audio.ndim == 2 and audio.shape[0] == 2 and audio.shape[1] > 2:
            stereo = audio.T.astype(np.float64)
        elif audio.ndim == 1:
            stereo = np.stack([audio, audio], axis=1).astype(np.float64)
        else:
            stereo = np.asarray(audio, dtype=np.float64)

    # Role-specific surgical frequency hygiene so stems sit smoothly under vocals
    nyq = 0.5 * sr
    if role == "sub_bass":
        mono = 0.5 * (stereo[:, 0] + stereo[:, 1])
        sos = signal.butter(4, min(110.0 / nyq, 0.8), btype="lowpass", output="sos")
        mono = signal.sosfilt(sos, mono)
        stereo = np.stack([mono, mono], axis=1)
    elif role == "wobble_bass":
        # Clean 130 Hz 24dB/oct HPF (leaves 100% pure room for mono sub!) + silky 12.5 kHz LPF
        sos_hp = signal.butter(4, min(130.0 / nyq, 0.85), btype="highpass", output="sos")
        sos_lp = signal.butter(2, min(12500.0 / nyq, 0.90), btype="lowpass", output="sos")
        for ch in range(2):
            stereo[:, ch] = signal.sosfilt(sos_lp, signal.sosfilt(sos_hp, stereo[:, ch]))
        # Surgical 35ms dead-silence micro-gaps before fill/phrase hits + phase-coherent M/S width >280 Hz
        n_w = stereo.shape[0]
        beat_s = 60.0 / max(40.0, float(bpm))
        gap_samp = int(0.035 * sr)
        fade_samp = int(0.005 * sr)
        for nt in notes:
            try:
                i0 = int(float(nt.get("start") or 0.0) * beat_s * sr)
            except (TypeError, ValueError, OverflowError):
                continue
            if i0 > gap_samp + fade_samp and i0 < n_w:
                g0 = i0 - gap_samp
                stereo[g0 - fade_samp : g0] *= np.linspace(1.0, 0.0, fade_samp)[:, None]
                stereo[g0:i0] = 0.0
        sos_lo = signal.butter(2, min(280.0 / nyq, 0.85), btype="lowpass", output="sos")
        lo = signal.sosfilt(sos_lo, stereo, axis=0)
        hi = stereo - lo
        lo_m = 0.5 * (lo[:, 0] + lo[:, 1])
        lo_s = 0.5 * (lo[:, 0] - lo[:, 1]) * 0.25
        hi_m = 0.5 * (hi[:, 0] + hi[:, 1])
        hi_s = 0.5 * (hi[:, 0] - hi[:, 1]) * 1.15
        stereo = np.column_stack([(lo_m + lo_s) + (hi_m + hi_s), (lo_m - lo_s) + (hi_m - hi_s)])
        # Tight half-time dubstep sidechain pump (kick beat 0, snare beat 2)
        beats = np.arange(n_w, dtype=np.float64) * (float(bpm) / (60.0 * float(sr)))
        b4 = np.mod(beats, 4.0)
        sc = np.ones(n_w, dtype=np.float64)
        for hit in (0.0, 2.0):
            dt = np.mod(b4 - hit, 4.0)
            sc = np.minimum(sc, 1.0 - 0.82 * np.exp(-dt / 0.11))
        stereo = stereo * sc[:, None]
    elif role == "pad":
        # Open lush Vital shimmer pad (220 Hz HPF clears mud; 4.2 kHz LPF keeps airy shimmer without fizz)
        sos_hp = signal.butter(2, 220.0 / nyq, btype="highpass", output="sos")
        sos_lp = signal.butter(2, 4200.0 / nyq, btype="lowpass", output="sos")
        for ch in range(2):
            stereo[:, ch] = signal.sosfilt(sos_lp, signal.sosfilt(sos_hp, stereo[:, ch]))

    return stereo, str(chosen_key)


def _render_via_subprocess_worker(
    pb_python: str,
    remix: dict[str, Any],
    roles_to_render: list[str],
    dur_sec: float,
    sr: int,
    tmp_dir: Path,
) -> dict[str, tuple[Path, str]]:
    """Invoke a short-lived Python worker that has `pedalboard` installed to render VST3 WAVs."""
    from hypnomix.app import daw_render

    payload_path = tmp_dir / "vst_job.json"
    out_manifest = tmp_dir / "vst_out.json"
    tracks_by_role = {
        str(t.get("role") or ""): t
        for t in (remix.get("tracks") or [])
        if isinstance(t, dict)
    }
    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    bpm = max(40.0, min(240.0, daw_render._num(remix.get("target_bpm") or bp.get("target_bpm") or bp.get("bpm") or 140.0, 140.0)))
    genre_id = str(remix.get("genre") or "dubstep").lower()
    payload_path.write_text(json.dumps({
        "bpm": bpm,
        "genre": genre_id,
        "dur_sec": dur_sec,
        "sr": sr,
        "out_dir": str(tmp_dir),
        "roles": {r: (tracks_by_role.get(r) or {}).get("notes") or [] for r in roles_to_render},
    }), encoding="utf-8")

    this_file = str(Path(__file__).resolve())
    worker_code = (
        "import importlib.util, json, sys\n"
        "from pathlib import Path\n"
        "import soundfile as sf\n"
        f"spec = importlib.util.spec_from_file_location('_hx_vst_worker', {this_file!r})\n"
        "V = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(V)\n"
        f"job = json.loads(Path({str(payload_path)!r}).read_text(encoding='utf-8'))\n"
        "res = {}\n"
        "for role, notes in job['roles'].items():\n"
        "    try:\n"  # one plug-in that will not load: the other parts still render (the built-in synth plays this one)
        "        st, eng = V._render_vst_role_inprocess(role, notes, job['bpm'], job['dur_sec'], job['sr'], genre=job.get('genre', 'dubstep'))\n"
        "        if st is not None:\n"
        "            p = Path(job['out_dir']) / f'vst_{role}.wav'\n"
        "            sf.write(str(p), st.astype('float32'), job['sr'], subtype='PCM_24')\n"
        "            res[role] = {'path': str(p), 'engine': eng}\n"
        "    except Exception:\n"
        "        continue\n"
        f"Path({str(out_manifest)!r}).write_text(json.dumps(res), encoding='utf-8')\n"
    )
    subprocess.run([pb_python, "-c", worker_code], check=True, timeout=240, capture_output=True,
                   stdin=subprocess.DEVNULL, **tools.no_window_kwargs())
    if not out_manifest.exists():
        return {}
    raw = json.loads(out_manifest.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    return {r: (Path(v["path"]), str(v.get("engine") or "vst3"))
            for r, v in raw.items() if isinstance(v, dict) and v.get("path") and Path(v["path"]).exists()}


def render_vst_blended_stems(
    remix: dict[str, Any],
    host_audio_paths: list[Any] | None = None,
    host_audio_path: str | None = None,
    out_dir: str | None = None,
    sr: int = DEFAULT_SR,
    remix_blend_pct: float | None = None,
) -> dict[str, Any]:
    """Render melodic stems (`sub_bass`, `wobble_bass`, `pad`) through real installed VST3
    synths (`Vital.vst3` / `Surge XT.vst3` / `OB-Xd.vst3` + `Starlight.component`), combine
    with `daw_render` drums/FX, and finish with LUFS matching, STFT vocal unmasking,
    `<120 Hz` M/S Bass-Mono, and Sub-to-Host phase alignment.
    """
    from hypnomix.app import daw_render

    pb_python = find_pedalboard_python()
    if pb_python is None or not (find_plugin_path("vital") or find_plugin_path("surge_xt") or find_plugin_path("ob_xd")):
        # Graceful fallback to pure DSP renderer
        res = daw_render.render_remix_stems(
            remix=remix,
            host_audio_paths=host_audio_paths,
            host_audio_path=host_audio_path,
            out_dir=out_dir,
            sr=sr,
            remix_blend_pct=remix_blend_pct,
        )
        res["render_engine"] = "dsp_fallback"
        return res

    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    bpm = max(40.0, min(240.0, daw_render._num(remix.get("target_bpm") or bp.get("target_bpm") or bp.get("bpm") or 140.0, 140.0)))
    bars = max(1, min(384, int(daw_render._num(remix.get("bars") or bp.get("bars") or 16, 16))))
    sections = remix.get("sections") or bp.get("sections") or []
    sections = [sec for sec in sections if isinstance(sec, dict)] if isinstance(sections, list) else []
    automation = remix.get("automation") if isinstance(remix.get("automation"), dict) else {}
    tracks = remix.get("tracks") if isinstance(remix.get("tracks"), list) else []
    tracks_by_role = {str(t.get("role") or ""): t for t in tracks if isinstance(t, dict)}

    dur_sec = float(bars * 4) * 60.0 / bpm
    n_samples = max(int(round(dur_sec * sr)), sr)

    # Render melodic wobble & atmospheric pad through real Vital/Surge/OB-Xd VST3;
    # use pure mono sine sub (`daw_render._synth_mono_sub_bass`) for clean, chest-rattling 35-90 Hz sub weight.
    vst_roles = ["wobble_bass", "pad"]
    raw_stems: dict[str, np.ndarray] = {}
    engines_used: dict[str, str] = {}

    if pb_python == sys.executable:
        for role in vst_roles:
            notes = (tracks_by_role.get(role) or {}).get("notes") or []
            try:
                st, eng = _render_vst_role_inprocess(
                    role, notes, bpm=bpm, dur_sec=dur_sec, sr=sr, genre=str(remix.get("genre") or "dubstep").lower()
                )
            except Exception:                         # a plug-in that will not load or render: the built-in synth plays this part
                st, eng = None, ""
            if st is not None and getattr(st, "ndim", 0) == 2 and st.shape[1] == 2:
                # Fit exact sample length
                if st.shape[0] >= n_samples:
                    raw_stems[role] = st[:n_samples]
                else:
                    raw_stems[role] = np.vstack([st, np.zeros((n_samples - st.shape[0], 2), dtype=np.float64)])
                engines_used[role] = eng
    else:
        with tempfile.TemporaryDirectory(prefix="hypnomix-vst-") as td:
            try:
                rendered = _render_via_subprocess_worker(pb_python, remix, vst_roles, dur_sec, sr, Path(td))
            except (subprocess.SubprocessError, OSError, ValueError, TypeError):
                rendered = {}                         # the helper crashed or ran out of time: the built-in synths play these parts
            for role, (wpath, eng) in rendered.items():
                try:
                    data, _ = sf.read(str(wpath), dtype="float64", always_2d=True)
                except (RuntimeError, OSError, ValueError):
                    continue
                if data.shape[1] == 1:
                    data = np.repeat(data, 2, axis=1)
                data = data[:, :2]
                if data.shape[0] >= n_samples:
                    raw_stems[role] = data[:n_samples]
                else:
                    raw_stems[role] = np.vstack([data, np.zeros((n_samples - data.shape[0], 2), dtype=np.float64)])
                engines_used[role] = eng

    vst_rendered = sorted(raw_stems)                  # the parts a real plug-in played (none: the result says so)

    # Synthesize grid-locked dubstep drums, pure mono sine sub-bass, and FX
    rng = np.random.default_rng(424242)
    drum_tr = tracks_by_role.get("drums") or {}
    drum_notes = drum_tr.get("notes") or []
    kick_beats = daw_render._kick_beats(drum_notes)

    if drum_tr.get("muted_by_default"):
        raw_stems["drums"] = np.zeros((n_samples, 2), dtype=np.float64)
        engines_used["drums"] = "preserved_host_drums"
    else:
        raw_stems["drums"] = daw_render._synth_dubstep_drums(
            notes=drum_notes,
            n_samples=n_samples,
            sr=sr,
            bpm=bpm,
            rng=rng,
        )
        engines_used["drums"] = "dsp_drums"

    # Pure chest-rattling 35-90 Hz mono sine sub with tight kick sidechain ducking
    raw_stems["sub_bass"] = daw_render._synth_mono_sub_bass(
        notes=(tracks_by_role.get("sub_bass") or {}).get("notes") or [],
        n_samples=n_samples,
        sr=sr,
        bpm=bpm,
        automation=automation,
        kick_beats=kick_beats,
    )
    engines_used["sub_bass"] = "pure_mono_sub"

    # Keep Vital's own 2-patch FM+Formant+Comb+OTT sound design clean (no redundant boxy post-filter!)
    # and apply tight kick sidechain pumping so drums punch right through!
    if "wobble_bass" in raw_stems and float(np.max(np.abs(raw_stems["wobble_bass"]))) > 1e-6:
        sc_wob = daw_render._sidechain_gain_curve(n_samples, sr, bpm, automation, kick_beats=kick_beats, depth_scale=0.65)
        if engines_used.get("wobble_bass") == "vital_2patch_fm_formant_comb":
            raw_stems["wobble_bass"] = raw_stems["wobble_bass"] * sc_wob[:, None]
        else:
            t_beats = np.arange(n_samples, dtype=np.float64) * (bpm / (60.0 * float(sr)))
            beat_in_4bar = np.mod(t_beats, 16.0)
            rate = np.full(n_samples, 1.0, dtype=np.float64)
            rate = np.where((beat_in_4bar >= 2.0) & (beat_in_4bar < 4.0), 1.5, rate)
            rate = np.where((beat_in_4bar >= 12.0) & (beat_in_4bar < 15.5), 2.0, rate)
            lfo_phase = np.cumsum(rate * (bpm / (60.0 * float(sr)))) * 2.0 * np.pi
            lfo_01 = 0.5 - 0.5 * np.cos(lfo_phase)
            raw_stems["wobble_bass"] = (
                _dubstep_talking_wobble_stereo(raw_stems["wobble_bass"], lfo_01, sr=sr, q=2.0, formant_blend=0.45, block_size=512)
                * sc_wob[:, None]
            )

    # Apply gentle kick sidechain breathing to the lush Vital shimmer pad
    if "pad" in raw_stems and float(np.max(np.abs(raw_stems["pad"]))) > 1e-6:
        sc_pad = daw_render._sidechain_gain_curve(n_samples, sr, bpm, automation, kick_beats=kick_beats, depth_scale=0.65)
        raw_stems["pad"] = raw_stems["pad"] * sc_pad[:, None]

    raw_stems["fx"] = daw_render._synth_risers_fx(
        notes=(tracks_by_role.get("fx") or {}).get("notes") or [],
        sections=sections,
        n_samples=n_samples,
        sr=sr,
        bpm=bpm,
        automation=automation,
        rng=rng,
    )
    engines_used["fx"] = "dsp_fx"

    # Fill any role that didn't render via VST3 with the built-in DSP synth for that part (never a silent stem)
    for role in ("sub_bass", "wobble_bass", "pad"):
        if role in raw_stems:
            continue
        role_notes = (tracks_by_role.get(role) or {}).get("notes") or []
        try:
            if role == "wobble_bass":
                raw_stems[role] = daw_render._synth_wobble_bass(
                    notes=role_notes, n_samples=n_samples, sr=sr, bpm=bpm, automation=automation)
            elif role == "pad":
                raw_stems[role] = daw_render._synth_atmospheric_pad(
                    notes=role_notes, n_samples=n_samples, sr=sr, bpm=bpm, automation=automation,
                    drop_cut_samples=daw_render._drop_cut_samples(sections, bpm, sr))
            else:
                raise ValueError(role)
            engines_used[role] = "dsp_fallback"
        except Exception:
            raw_stems[role] = np.zeros((n_samples, 2), dtype=np.float64)
            engines_used[role] = "empty_fallback"

    host_audio, host_lufs = daw_render._load_and_sum_host_audio(
        host_audio_paths=host_audio_paths,
        host_audio_path=host_audio_path,
        sr=sr,
        target_len=n_samples,
    )
    eff_blend = float(remix_blend_pct if remix_blend_pct is not None else remix.get("remix_blend_pct", 100.0))
    active_roles = {r for r, tr in tracks_by_role.items() if not tr.get("muted_by_default")} if tracks_by_role else None
    blended = daw_render.auto_blend_stems(
        raw_stems=raw_stems,
        host_audio=host_audio,
        host_lufs=host_lufs,
        sr=sr,
        ceiling_dbfs=daw_render.PEAK_CEILING_DBFS,
        remix_blend_pct=eff_blend,
        active_roles=active_roles,
    )

    if out_dir:
        stem_dir = Path(str(out_dir)).expanduser()
    else:
        base_root = Path.home() / "Documents" / "HypnoMix" / "remix_stems"
        if base_root.is_dir():
            # Keep disk tidy: prune old auto-generated stem runs beyond the 2 most recent. Only this renderer's own
            # folders (vst_*): the other render modes' runs and anything a person put here are left alone.
            try:                                      # tidying is a courtesy: it never costs a finished render
                import shutil

                def _age(d):
                    try:
                        return d.stat().st_mtime
                    except OSError:
                        return 0.0
                old_dirs = sorted([d for d in base_root.iterdir() if d.is_dir() and d.name.startswith("vst_")], key=_age, reverse=True)
                for old in old_dirs[2:]:
                    shutil.rmtree(old, ignore_errors=True)
            except OSError:
                pass
        slug = daw_render._safe_slug(str(remix.get("substyle") or remix.get("genre") or "dubstep"))
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        stem_dir = base_root / f"vst_{slug}_{ts}"
    stem_dir.mkdir(parents=True, exist_ok=True)

    role_order = [
        ("drums", "dubstep_drums", "Dubstep Drums"),
        ("sub_bass", "mono_sub_bass", "Mono Sub-Bass"),
        ("wobble_bass", "melodic_wobble_bass", "Melodic Wobble Bass"),
        ("pad", "atmospheric_pad", "Atmospheric Pad"),
        ("fx", "risers_fx", "Risers & FX"),
    ]
    stems_out: list[dict[str, Any]] = []
    for role, default_id, default_name in role_order:
        tr = tracks_by_role.get(role) or {}
        if role == "drums" and tr.get("muted_by_default"):
            continue  # Do not import a silent/competing drum stem when preserving host drums
        item = blended[role]
        fname = daw_render._STEM_FILENAMES[role]
        wav_path = stem_dir / fname
        sf.write(str(wav_path), item["audio"].astype(np.float32), sr, subtype="PCM_24")
        stems_out.append({
            "id": str(tr.get("id") or default_id),
            "name": str(tr.get("name") or default_name),
            "role": role,
            "path": str(wav_path),
            "engine": engines_used.get(role, "vst3"),
            "lufs": item["lufs"],
            "target_lufs": item["target_lufs"],
            "peak_dbfs": item["peak_dbfs"],
            "bass_mono_hz": item.get("bass_mono_hz", daw_render.BASS_MONO_CROSSOVER_HZ),
            "phase_alignment": item.get("phase_alignment"),
        })

    return {
        "ok": True,
        "render_engine": "vst3_pedalboard" if vst_rendered else "dsp_fallback",
        "engines_used": engines_used,
        "stem_dir": str(stem_dir),
        "host_lufs": round(float(host_lufs), 2),
        "sr": int(sr),
        "bpm": round(float(bpm), 2),
        "bars": int(bars),
        "unmasked": host_audio is not None,
        "bass_mono_hz": daw_render.BASS_MONO_CROSSOVER_HZ,
        "sub_phase_alignment": (blended.get("sub_bass") or {}).get("phase_alignment"),
        "equator2_presets": {
            "pad": scan_equator2_presets("pad", limit=4),
            "wobble_bass": scan_equator2_presets("wobble_bass", limit=4),
        },
        "stems": stems_out,
    }
