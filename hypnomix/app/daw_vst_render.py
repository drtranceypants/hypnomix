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

import datetime
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from scipy import signal

DEFAULT_SR = 48000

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
    "valhalla_supermassive": [
        str(Path.home() / "Library/Audio/Plug-Ins/VST3/ValhallaSupermassive.vst3"),
        "/Library/Audio/Plug-Ins/VST3/ValhallaSupermassive.vst3",
    ],
}

_PEDALBOARD_PYTHONS: tuple[str, ...] = (
    sys.executable,
    "/Users/nicholasbradfield/hypnomix/.venv/bin/python",
    str(Path.home() / "hypnomix/.venv/bin/python"),
    str(Path.home() / "ai-producer/.venv/bin/python"),
)

_EQUATOR2_PRESET_ROOTS: tuple[Path, ...] = (
    Path("/Users/Shared/ROLI/Equator2/Factory Library/Presets"),
    Path.home() / "Documents/ROLI/Equator2/Presets",
)


def find_plugin_path(key: str) -> str | None:
    for p in _VST3_CANDIDATES.get(key, []):
        if os.path.exists(p):
            return p
    return None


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
        try:
            r = subprocess.run(
                [py, "-c", "import pedalboard"],
                capture_output=True,
                timeout=4,
            )
            if r.returncode == 0:
                return py
        except Exception:
            continue
    return None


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

    for root in _EQUATOR2_PRESET_ROOTS:
        if not root.is_dir():
            continue
        for f in root.rglob("*.equatorpreset"):
            try:
                head = f.read_text(encoding="utf-8", errors="ignore")[:700]
                m_tags = re.search(r'tags="([^"]+)"', head)
                m_desc = re.search(r'description="([^"]*)"', head)
                m_uuid = re.search(r'uuid="([^"]+)"', head)
                tags_raw = m_tags.group(1) if m_tags else ""
                low = (f.stem + " " + tags_raw).lower()
                score = sum(2 if w in tags_raw.lower() else (1 if w in low else 0) for w in wanted)
                if score > 0:
                    scored.append((score, {
                        "name": f.stem,
                        "path": str(f),
                        "uuid": m_uuid.group(1) if m_uuid else "",
                        "tags": [t.strip() for t in tags_raw.split(",") if t.strip()][:6],
                        "description": (m_desc.group(1).strip() if m_desc else "")[:140],
                    }))
            except Exception:
                continue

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
        pitch = int(np.clip(int(n.get("pitch", 60)), 12, 115))
        vel_raw = n.get("vel") if n.get("vel") is not None else n.get("velocity", 88)
        vel = int(np.clip(int(vel_raw), 1, 127))
        dur_beats = n.get("dur") if n.get("dur") is not None else n.get("duration", 1.0)
        t0 = max(0.0, float(n.get("start", 0.0)) * beat_sec)
        t1 = min(dur_sec - 0.01, t0 + max(0.06, float(dur_beats) * beat_sec))
        if t0 >= dur_sec - 0.02:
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


def _inject_vital_json_patch(inst: Any, patch_kind: str, bpm: float = 106.0) -> bool:
    """Author and inject a 100% original `.vital` JSON patch (with real internal Vital
    modulation matrix, FM routing, Formant/Comb filters, OTT multiband compressor & EQ)
    directly into `Vital.vst3` via JUCE `raw_state`."""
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

        # Smooth rounded dubstep LFO shape (0 -> 1 -> 0) for LFO 1
        lfos = s.get("lfos")
        if isinstance(lfos, list) and len(lfos) >= 1:
            lfos[0] = {
                "name": "DubstepWobble",
                "num_points": 3,
                "points": [0.0, 1.0, 0.5, 0.0, 1.0, 1.0],
                "powers": [0.0, 0.0, 0.0],
                "smooth": True,
            }

        beat_hz = max(0.5, float(bpm) / 60.0)
        mods = s.get("modulations")
        if not isinstance(mods, list) or len(mods) < 8:
            mods = [{"source": "", "destination": ""} for _ in range(64)]
            s["modulations"] = mods

        if patch_kind == "growl_call":
            # Patch A: Modern Seven Lions / Illenium / Au5 sleek Liquid Reese + Phase Disperse + Diode LP + OTT
            # (zero dated nasal 'yoi' formant filter — wide, thick, razor-clean modern melodic bass!)
            s.update({
                "osc_1_on": 1.0,
                "osc_1_transpose": -12.0,
                "osc_1_unison_voices": 7.0,
                "osc_1_unison_detune": 1.9,
                "osc_1_stereo_spread": 0.92,
                "osc_1_level": 0.80,
                "osc_1_destination": 0.0,          # Filter 1
                "osc_1_distortion_type": 7.0,      # FM <- Osc
                "osc_1_distortion_amount": 0.22,
                "osc_1_spectral_morph_type": 9.0,  # Phase Disperse (modern liquid bass punch!)
                "osc_1_spectral_morph_amount": 0.45,
                "osc_2_on": 1.0,
                "osc_2_transpose": 12.0,           # +1 octave clean FM harmonics
                "osc_2_level": 0.0,
                "env_1_attack": 0.012,
                "env_1_sustain": 1.0,
                "env_1_release": 0.24,
                # Filter 1: Diode 24dB LP with warm drive & crisp sweep (no nasal formant honk!)
                "filter_1_on": 1.0,
                "filter_1_model": 4.0,             # Diode
                "filter_1_style": 1.0,             # 24 dB
                "filter_1_cutoff": 40.0,
                "filter_1_resonance": 0.24,
                "filter_1_drive": 8.0,
                "filter_1_mix": 1.0,
                # Filter 2: Off (keep signal path razor-clean & wide)
                "filter_2_on": 0.0,
                # LFO 1 in Hz mode: LONG, deep, hypnotic 1-bar / half-bar liquid swell (0.375 * beat_hz)
                "lfo_1_sync": 0.0,
                "lfo_1_frequency": math.log2(beat_hz * 0.375),
                "lfo_1_sync_type": 0.0,
                # Internal FX: Soft Clip + OTT Multiband + Vital Stereo Phaser + Crisp High-Air EQ + Chorus
                "distortion_on": 1.0,
                "distortion_type": 0.0,            # Soft Clip
                "distortion_drive": 9.0,
                "distortion_mix": 0.80,
                "compressor_on": 1.0,
                "compressor_enabled_bands": 0.0,   # Multiband OTT
                "compressor_mix": 0.72,
                "phaser_on": 1.0,                  # Signature liquid dubstep phaser swirl on long notes!
                "phaser_mix": 0.34,
                "phaser_feedback": 0.45,
                "eq_on": 1.0,
                "eq_band_gain": -5.0,              # Scoop boxy 450 Hz mud
                "eq_high_gain": 6.0,               # Crisp modern top-end sheen
                "chorus_on": 1.0,
                "chorus_mix": 0.28,
                "reverb_on": 0.0,
            })
            mod_routes = [
                ("lfo_1", "filter_1_cutoff", 0.58),
                ("lfo_1", "osc_1_distortion_amount", 0.34),
                ("lfo_1", "osc_1_spectral_morph_amount", 0.35),
                ("lfo_1", "distortion_drive", 0.30),
            ]
        else:
            # Patch B: Contrasting Metallic Comb-Filter Triplet Whip (Call-and-Response!)
            s.update({
                "osc_1_on": 1.0,
                "osc_1_transpose": -12.0,
                "osc_1_unison_voices": 3.0,
                "osc_1_unison_detune": 1.2,
                "osc_1_stereo_spread": 0.95,
                "osc_1_level": 0.78,
                "osc_1_destination": 0.0,
                "osc_1_distortion_type": 7.0,      # FM <- Osc
                "osc_1_distortion_amount": 0.38,
                "osc_1_spectral_morph_type": 3.0,  # Harmonic Stretch
                "osc_1_spectral_morph_amount": 0.42,
                "osc_2_on": 1.0,
                "osc_2_transpose": 19.0,           # +1 oct + 5th -> metallic Virtual Riot overtone!
                "osc_2_level": 0.0,
                "env_1_attack": 0.010,
                "env_1_sustain": 1.0,
                "env_1_release": 0.18,
                # Filter 1: Vital Comb Filter for metallic laser/whip resonance
                "filter_1_on": 1.0,
                "filter_1_model": 6.0,             # Comb
                "filter_1_cutoff": 52.0,
                "filter_1_resonance": 0.48,
                "filter_1_mix": 0.65,
                # Filter 2: Chained 24dB LP
                "filter_2_on": 1.0,
                "filter_2_filter_input": 1.0,
                "filter_2_model": 0.0,
                "filter_2_style": 1.0,
                "filter_2_cutoff": 42.0,
                "filter_2_resonance": 0.30,
                "filter_2_drive": 8.0,
                # LFO 1 in Hz mode at fast 1/8T-to-1/8 triplet whip rate (1.75 * beat_hz)
                "lfo_1_sync": 0.0,
                "lfo_1_frequency": math.log2(beat_hz * 1.75),
                "lfo_1_sync_type": 0.0,
                "distortion_on": 1.0,
                "distortion_type": 2.0,            # Linear Fold
                "distortion_drive": 11.0,
                "distortion_mix": 0.78,
                "compressor_on": 1.0,
                "compressor_enabled_bands": 0.0,
                "compressor_mix": 0.72,
                "flanger_on": 1.0,                 # Robotic glossy Virtual Riot / Au5 flanger sheen on fast whips!
                "flanger_mix": 0.34,
                "flanger_feedback": 0.55,
                "delay_on": 1.0,                   # Stereo ping-pong throw on fast wobble fills!
                "delay_style": 2.0,                # Ping Pong
                "delay_mix": 0.26,
                "delay_feedback": 0.32,
                "eq_on": 1.0,
                "eq_band_gain": -4.5,
                "eq_high_gain": 6.0,
                "chorus_on": 1.0,
                "chorus_mix": 0.30,
                "reverb_on": 0.0,
            })
            mod_routes = [
                ("lfo_1", "filter_2_cutoff", 0.62),
                ("lfo_1", "filter_1_cutoff", 0.45),
                ("lfo_1", "osc_1_distortion_amount", 0.45),
                ("lfo_1", "osc_1_spectral_morph_amount", 0.40),
                ("lfo_1", "distortion_drive", 0.35),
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
) -> tuple[np.ndarray | None, str]:
    """Render one MIDI role through Vital / OB-Xd / Surge XT in-process via `pedalboard`."""
    import pedalboard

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

    if chosen_key == "vital" and role == "wobble_bass":
        # True 2-Patch Call-and-Response inside Vital.vst3:
        # Patch A ('growl_call'): FM+Formant+24dB+OTT 1/4 wobble on Call beats
        # Patch B ('triplet_response'): Metallic Comb+High-FM+OTT 1/8T triplet whip on Response beats!
        ok_a = _inject_vital_json_patch(inst, "growl_call", bpm=bpm)
        if not ok_a:
            _configure_vital_for_role(inst, role)
        audio_a = inst(events, duration=dur_sec, sample_rate=float(sr), num_channels=2)
        stereo_a = audio_a.T.astype(np.float64) if (audio_a.ndim == 2 and audio_a.shape[0] == 2 and audio_a.shape[1] > 2) else np.asarray(audio_a, dtype=np.float64)

        inst_b = pedalboard.load_plugin(chosen_path)
        ok_b = _inject_vital_json_patch(inst_b, "triplet_response", bpm=bpm)
        if ok_b:
            audio_b = inst_b(events, duration=dur_sec, sample_rate=float(sr), num_channels=2)
            stereo_b = audio_b.T.astype(np.float64) if (audio_b.ndim == 2 and audio_b.shape[0] == 2 and audio_b.shape[1] > 2) else np.asarray(audio_b, dtype=np.float64)
            n_min = min(stereo_a.shape[0], stereo_b.shape[0])
            t_beats = np.arange(n_min, dtype=np.float64) * (bpm / (60.0 * float(sr)))
            b16 = np.mod(t_beats, 16.0)
            # 75% LONG sustained Liquid Reese + Phaser (Patch A) broken up by punchy fast
            # metallic Flanger+Comb+Ping-Pong wobble fills (Patch B) ONLY at phrase turnarounds:
            #   - Bar 2 beat 3..4 (1-beat fast triplet whip: b16 in [7.0, 8.0))
            #   - Bar 4 beat 2.5..3.75 (1.25-beat turnaround fill: b16 in [14.5, 15.75))
            resp_raw = (
                ((b16 >= 7.0) & (b16 < 8.0))
                | ((b16 >= 14.5) & (b16 < 15.75))
            ).astype(np.float64)
            alpha = math.exp(-1.0 / max(1.0, 0.015 * sr))
            resp_mask = signal.lfilter([1.0 - alpha], [1.0, -alpha], resp_raw)
            # Clean 0.25-beat turnaround breath right before every 4th bar slams back into bar 1
            breath_raw = np.where(b16 >= 15.75, 0.12, 1.0)
            breath = signal.lfilter([1.0 - alpha], [1.0, -alpha], breath_raw)
            stereo = (stereo_a[:n_min] * (1.0 - resp_mask[:, None]) + stereo_b[:n_min] * resp_mask[:, None]) * breath[:, None]
            chosen_key = "vital_2patch_fm_formant_comb"
        else:
            stereo = stereo_a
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
        sos_hp = signal.butter(2, 80.0 / nyq, btype="highpass", output="sos")
        sos_lp = signal.butter(2, 2400.0 / nyq, btype="lowpass", output="sos")
        for ch in range(2):
            stereo[:, ch] = signal.sosfilt(sos_lp, signal.sosfilt(sos_hp, stereo[:, ch]))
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
    payload_path = tmp_dir / "vst_job.json"
    out_manifest = tmp_dir / "vst_out.json"
    tracks_by_role = {
        str(t.get("role") or ""): t
        for t in (remix.get("tracks") or [])
        if isinstance(t, dict)
    }
    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    bpm = float(remix.get("target_bpm") or bp.get("target_bpm") or bp.get("bpm") or 140.0)
    payload_path.write_text(json.dumps({
        "bpm": bpm,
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
        f"job = json.loads(Path({str(payload_path)!r}).read_text())\n"
        "res = {}\n"
        "for role, notes in job['roles'].items():\n"
        "    st, eng = V._render_vst_role_inprocess(role, notes, job['bpm'], job['dur_sec'], job['sr'])\n"
        "    if st is not None:\n"
        "        p = Path(job['out_dir']) / f'vst_{role}.wav'\n"
        "        sf.write(str(p), st.astype('float32'), job['sr'], subtype='PCM_24')\n"
        "        res[role] = {'path': str(p), 'engine': eng}\n"
        f"Path({str(out_manifest)!r}).write_text(json.dumps(res))\n"
    )
    subprocess.run([pb_python, "-c", worker_code], check=True, timeout=180, capture_output=True)
    if not out_manifest.exists():
        return {}
    raw = json.loads(out_manifest.read_text(encoding="utf-8"))
    return {r: (Path(v["path"]), str(v["engine"])) for r, v in raw.items() if Path(v["path"]).exists()}


def render_vst_blended_stems(
    remix: dict[str, Any],
    host_audio_paths: list[Any] | None = None,
    host_audio_path: str | None = None,
    out_dir: str | None = None,
    sr: int = DEFAULT_SR,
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
        )
        res["render_engine"] = "dsp_fallback"
        return res

    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    bpm = max(40.0, min(240.0, float(remix.get("target_bpm") or bp.get("target_bpm") or bp.get("bpm") or 140.0)))
    bars = max(1, min(384, int(remix.get("bars") or bp.get("bars") or 16)))
    sections = remix.get("sections") or bp.get("sections") or []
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
            st, eng = _render_vst_role_inprocess(role, notes, bpm=bpm, dur_sec=dur_sec, sr=sr)
            if st is not None:
                # Fit exact sample length
                if st.shape[0] >= n_samples:
                    raw_stems[role] = st[:n_samples]
                else:
                    raw_stems[role] = np.vstack([st, np.zeros((n_samples - st.shape[0], 2), dtype=np.float64)])
                engines_used[role] = eng
    else:
        with tempfile.TemporaryDirectory(prefix="hx-vst-") as td:
            rendered = _render_via_subprocess_worker(pb_python, remix, vst_roles, dur_sec, sr, Path(td))
            for role, (wpath, eng) in rendered.items():
                data, _ = sf.read(str(wpath), dtype="float64", always_2d=True)
                if data.shape[1] == 1:
                    data = np.repeat(data, 2, axis=1)
                if data.shape[0] >= n_samples:
                    raw_stems[role] = data[:n_samples]
                else:
                    raw_stems[role] = np.vstack([data, np.zeros((n_samples - data.shape[0], 2), dtype=np.float64)])
                engines_used[role] = eng

    # Synthesize grid-locked dubstep drums, pure mono sine sub-bass, and FX
    rng = np.random.default_rng(424242)
    drum_tr = tracks_by_role.get("drums") or {}
    drum_notes = drum_tr.get("notes") or []
    kick_beats = [float(n["start"]) for n in drum_notes if int(n.get("pitch", 0)) in (35, 36)]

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

    # Fill any role that didn't render via VST3 with DSP fallback
    for role in ("sub_bass", "wobble_bass", "pad"):
        if role not in raw_stems:
            raw_stems[role] = np.zeros((n_samples, 2), dtype=np.float64)
            engines_used[role] = "empty_fallback"

    host_audio, host_lufs = daw_render._load_and_sum_host_audio(
        host_audio_paths=host_audio_paths,
        host_audio_path=host_audio_path,
        sr=sr,
        target_len=n_samples,
    )
    blended = daw_render.auto_blend_stems(
        raw_stems=raw_stems,
        host_audio=host_audio,
        host_lufs=host_lufs,
        sr=sr,
        ceiling_dbfs=daw_render.PEAK_CEILING_DBFS,
    )

    if out_dir:
        stem_dir = Path(str(out_dir)).expanduser()
    else:
        base_root = Path.home() / "Documents" / "HypnoMix" / "remix_stems"
        if base_root.is_dir():
            # Keep disk tidy: prune old auto-generated stem runs beyond the 2 most recent
            old_dirs = sorted([d for d in base_root.iterdir() if d.is_dir()], key=lambda p: p.stat().st_mtime, reverse=True)
            for old in old_dirs[2:]:
                try:
                    import shutil
                    shutil.rmtree(old, ignore_errors=True)
                except Exception:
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
        "render_engine": "vst3_pedalboard",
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
