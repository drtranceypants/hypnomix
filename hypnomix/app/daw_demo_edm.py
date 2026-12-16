"""Generative EDM demo session builder for HypnoMix Studio.

Synthesizes a 16-bar, 128 BPM, F# minor (`F#m - D - A - E`) progressive EDM track
("Midnight_Pulse_EDM") as 7 stereo 24-bit/48 kHz WAV stems with LV2 studio plug-ins,
caching under a version marker so repeated launches are instantaneous.
"""
from __future__ import annotations

import math
import os
import shutil
import threading
import types
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.core import atomic, dsp
from hypnomix.project import als2ardour as A
from hypnomix.project import als_devices as AD
from hypnomix.project import ardour as AR
from hypnomix.project import studio_defaults as SD

DEMO_VERSION = "v2"
DEMO_NAME = "Midnight_Pulse_EDM"
SR = 48000
BPM = 128.0
BARS = 16
BEATS = BARS * 4
DURATION_S = BEATS * 60.0 / BPM          # exact 30.0 s at 128 BPM
N_SAMPLES = int(round(DURATION_S * SR))  # 1,440,000 samples

# F# minor progression: F#m - D - A - E (MIDI note numbers for chords & melodies)
_CHORDS_MIDI = [
    (42, (54, 57, 61, 66)),  # Bar % 4 == 0: F#2 bass, F#3-A3-C#4-F#4
    (38, (50, 57, 62, 66)),  # Bar % 4 == 1: D2 bass, D3-A3-D4-F#4
    (45, (57, 61, 64, 69)),  # Bar % 4 == 2: A2 bass, A3-C#4-E4-A4
    (40, (52, 56, 59, 64)),  # Bar % 4 == 3: E2 bass, E3-G#3-B3-E4
]
_ARP_OFFSETS = (0, 2, 1, 3, 2, 1, 3, 2, 0, 2, 3, 1, 2, 3, 1, 0)


def _midi_hz(midi: float) -> float:
    return 440.0 * (2.0 ** ((midi - 69.0) / 12.0))


def _default_demo_root() -> Path:
    home = os.environ.get("HYPNOMIX_HOME", "").strip()
    base = Path(home).expanduser() if home else (Path.home() / ".hypnomix")
    return base / "demo"


def _add_mono(buf: np.ndarray, start_s: float, sig: np.ndarray, pan: float = 0.0) -> None:
    """Mix mono `sig` into stereo `buf` starting at `start_s` with equal-power pan in [-1, 1]."""
    i0 = int(round(start_s * SR))
    if i0 >= len(buf) or len(sig) == 0:
        return
    if i0 < 0:
        sig = sig[-i0:]
        i0 = 0
    n = min(len(sig), len(buf) - i0)
    if n <= 0:
        return
    ang = (max(-1.0, min(1.0, pan)) + 1.0) * (math.pi * 0.25)
    l_g, r_g = math.cos(ang), math.sin(ang)
    seg = sig[:n]
    buf[i0:i0 + n, 0] += seg * l_g
    buf[i0:i0 + n, 1] += seg * r_g


def _one_pole_lp(sig: np.ndarray, cutoff_hz: float) -> np.ndarray:
    """Causal 2nd-order Butterworth low-pass filter preserving length without circular wrap-around."""
    if cutoff_hz >= SR * 0.45:
        return np.asarray(sig, dtype=np.float32)
    sos = dsp.lowpass(max(20.0, float(cutoff_hz)), SR, order=2)
    return dsp.filt(np.asarray(sig, dtype=np.float64), sos).astype(np.float32)


def _smooth_pump(beat_frac: np.ndarray, spb: float, depth: float, decay_beats: float, attack_ms: float = 4.0) -> np.ndarray:
    """Click-free quarter-note sidechain pump envelope with a smooth attack ramp at each beat onset."""
    att_beats = max(1e-4, (attack_ms / 1000.0) / spb)
    # Rise smoothly from 0 -> 1 over the first `attack_ms` of each beat, then decay exponentially
    duck_shape = np.minimum(1.0, beat_frac / att_beats) * np.exp(-beat_frac / decay_beats)
    # Also taper the last 2 ms of the beat toward 0 so beat boundary transition is completely seamless
    tail_beats = max(1e-4, (2.0 / 1000.0) / spb)
    duck_shape *= np.minimum(1.0, (1.0 - beat_frac) / tail_beats)
    return (1.0 - depth * duck_shape).astype(np.float32)


def _edge_declick(buf: np.ndarray, fin_ms: float = 3.0, fout_ms: float = 25.0) -> np.ndarray:
    """Apply smooth cosine start/end de-click fades to a stereo buffer."""
    out = np.array(buf, dtype=np.float32, copy=True)
    n = len(out)
    if n < 2:
        return out
    fi = min(n // 4, max(2, int(round(fin_ms * SR / 1000.0))))
    fo = min(n // 4, max(2, int(round(fout_ms * SR / 1000.0))))
    if fi > 0:
        r_in = (0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, fi, dtype=np.float32)))[:, None]
        out[:fi] *= r_in
    if fo > 0:
        r_out = (0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, fo, dtype=np.float32)))[:, None]
        out[n - fo:] *= r_out
    return out


def _saw_wave(phase_rad: np.ndarray, harmonics: int = 8) -> np.ndarray:
    """Band-limited additive sawtooth from phase array (in radians)."""
    out = np.zeros_like(phase_rad, dtype=np.float32)
    for k in range(1, harmonics + 1):
        out += np.sin(phase_rad * k) / k
    return out * (2.0 / math.pi)


def _synth_kick(spb: float, rng: np.random.Generator) -> np.ndarray:
    buf = np.zeros((N_SAMPLES, 2), dtype=np.float32)
    k_len = int(0.32 * SR)
    t = np.arange(k_len, dtype=np.float32) / SR
    # Exponential pitch drop from 165 Hz down to 46 Hz + transient click
    freq = 46.0 + 120.0 * np.exp(-t / 0.022)
    phase = 2.0 * math.pi * np.cumsum(freq) / SR
    amp = np.exp(-t / 0.115) * (1.0 - np.exp(-t / 0.0025))
    click_att = np.minimum(1.0, t / 0.0015)
    click = click_att * np.exp(-t / 0.005) * np.sin(2.0 * math.pi * 1800.0 * t) * 0.24
    sub_body = np.tanh(1.35 * np.sin(phase) * amp + click) * 0.88
    sub_body[-240:] *= np.linspace(1.0, 0.0, 240, dtype=np.float32)

    for beat in range(BEATS):
        bar = beat // 4
        beat_in_bar = beat % 4
        # Drop out last 2 beats of the build (Bar 8 beats 3 & 4) for tension
        if bar == 7 and beat_in_bar >= 2:
            continue
        gain = 0.72 if bar < 4 else (0.78 if bar < 8 else 1.0)
        sig = sub_body * gain
        if bar < 8:
            sig = _one_pole_lp(sig, 180.0 if bar < 4 else 420.0)
        _add_mono(buf, beat * spb, sig, pan=0.0)
    return buf


def _synth_snare_clap(spb: float, rng: np.random.Generator) -> np.ndarray:
    buf = np.zeros((N_SAMPLES, 2), dtype=np.float32)
    s_len = int(0.24 * SR)
    t = np.arange(s_len, dtype=np.float32) / SR
    body = np.sin(2.0 * math.pi * (185.0 + 80.0 * np.exp(-t / 0.015)) * t) * np.exp(-t / 0.045)
    noise = rng.standard_normal(s_len).astype(np.float32)
    clap_burst = (
        np.exp(-np.maximum(0.0, t - 0.000) / 0.008)
        + 0.85 * np.exp(-np.maximum(0.0, t - 0.011) / 0.010) * (t >= 0.011)
        + 0.90 * np.exp(-np.maximum(0.0, t - 0.022) / 0.075) * (t >= 0.022)
    )
    snare = np.tanh(0.85 * (body * 0.65 + noise * clap_burst * 0.55)) * 0.72

    # Build snare rolls (Bars 5-8: 4..7 indexed)
    for bar in range(4, 8):
        step = 1.0 if bar < 6 else (0.5 if bar == 6 else 0.25)
        n_hits = int(round(4.0 / step))
        for k in range(n_hits):
            prog = ((bar - 4) * 4 + k * step) / 16.0
            gain = 0.28 + 0.65 * prog
            _add_mono(buf, (bar * 4 + k * step) * spb, snare * gain, pan=0.08 * math.sin(k))

    # Drop backbeat snare/clap on 2 & 4 (Bars 9-16)
    for bar in range(8, BARS):
        for off in (1.0, 3.0):
            _add_mono(buf, (bar * 4 + off) * spb, snare * 0.95, pan=-0.06)
            _add_mono(buf, (bar * 4 + off) * spb + 0.003, snare * 0.55, pan=0.14)
    return buf


def _synth_hats(spb: float, rng: np.random.Generator) -> np.ndarray:
    buf = np.zeros((N_SAMPLES, 2), dtype=np.float32)
    ch_len = int(0.065 * SR)
    t_ch = np.arange(ch_len, dtype=np.float32) / SR
    noise_ch = rng.standard_normal(ch_len).astype(np.float32)
    # Crude HP differentiation + bright metallic partials
    metal = np.sin(2.0 * math.pi * 6300.0 * t_ch) * 0.25 + np.sin(2.0 * math.pi * 9400.0 * t_ch) * 0.2
    closed = (np.diff(noise_ch, prepend=0.0) * 0.6 + metal) * np.exp(-t_ch / 0.016) * 0.52

    oh_len = int(0.24 * SR)
    t_oh = np.arange(oh_len, dtype=np.float32) / SR
    noise_oh = rng.standard_normal(oh_len).astype(np.float32)
    open_hat = (np.diff(noise_oh, prepend=0.0) * 0.65 + np.sin(2.0 * math.pi * 7800.0 * t_oh) * 0.18) * np.exp(-t_oh / 0.078) * 0.55

    sixteenth = spb / 4.0
    for step in range(BEATS * 4):
        bar = step // 16
        in_bar = step % 16
        t0 = step * sixteenth
        if bar < 2:
            if in_bar % 4 == 2:
                _add_mono(buf, t0, closed * 0.42, pan=0.12)
        elif bar < 8:
            if in_bar % 2 == 0:
                vel = 0.48 if in_bar % 4 == 2 else 0.30
                _add_mono(buf, t0, closed * vel, pan=-0.16 if in_bar % 4 else 0.18)
        else:
            vel = 0.72 if in_bar % 4 == 2 else (0.45 if in_bar % 2 == 0 else 0.28)
            _add_mono(buf, t0, closed * vel, pan=0.22 * math.sin(step * 0.9))
            if in_bar % 4 == 2:
                _add_mono(buf, t0, open_hat * 0.78, pan=-0.28)
    return buf


def _synth_bass(spb: float) -> np.ndarray:
    buf = np.zeros((N_SAMPLES, 2), dtype=np.float32)
    t_all = np.arange(N_SAMPLES, dtype=np.float32) / SR
    beat_pos = t_all / spb
    bar_idx = np.clip((beat_pos // 4).astype(np.int32), 0, BARS - 1)
    beat_frac = beat_pos % 1.0

    # Pumping quarter-note sidechain envelope (smooth 4 ms attack avoids beat-boundary clicks)
    pump = _smooth_pump(beat_frac, spb, depth=0.85, decay_beats=0.14)

    # Smooth root frequency track per bar
    roots = np.array([_midi_hz(_CHORDS_MIDI[b % 4][0] - 12) for b in range(BARS)], dtype=np.float32)
    f_sub = roots[bar_idx]
    ph_sub = 2.0 * math.pi * np.cumsum(f_sub) / SR
    ph_m1 = 2.0 * math.pi * np.cumsum(f_sub * 2.0 * 0.996) / SR
    ph_m2 = 2.0 * math.pi * np.cumsum(f_sub * 2.0 * 1.004) / SR

    sub = np.sin(ph_sub) * 0.72
    reese_l = _saw_wave(ph_m1, 5) * 0.42
    reese_r = _saw_wave(ph_m2, 5) * 0.42

    # Gate & section shaping: quiet during intro bars 1-4, rising on bars 5-8, full on drop 9-16
    env = np.zeros(N_SAMPLES, dtype=np.float32)
    b4, b8, b9 = int(4 * 4 * spb * SR), int(7.5 * 4 * spb * SR), int(8 * 4 * spb * SR)
    ramp_n = int(0.015 * SR)
    env[b4:b8] = np.linspace(0.18, 0.72, b8 - b4, dtype=np.float32) * pump[b4:b8]
    env[b4:b4 + ramp_n] *= np.linspace(0.0, 1.0, ramp_n, dtype=np.float32)
    env[b8 - ramp_n:b8] *= np.linspace(1.0, 0.0, ramp_n, dtype=np.float32)
    env[b9:] = pump[b9:]
    env[b9:b9 + ramp_n] *= np.linspace(0.0, 1.0, ramp_n, dtype=np.float32)

    mono_sub = sub * env
    buf[:, 0] = np.tanh(mono_sub + reese_l * env * 0.85) * 0.78
    buf[:, 1] = np.tanh(mono_sub + reese_r * env * 0.85) * 0.78
    buf[:, 0] = _one_pole_lp(buf[:, 0], 950.0)
    buf[:, 1] = _one_pole_lp(buf[:, 1], 950.0)
    return buf


def _synth_pad_supersaw(spb: float) -> np.ndarray:
    buf = np.zeros((N_SAMPLES, 2), dtype=np.float32)
    t_all = np.arange(N_SAMPLES, dtype=np.float32) / SR
    beat_pos = t_all / spb
    bar_idx = np.clip((beat_pos // 4).astype(np.int32), 0, BARS - 1)
    beat_frac = beat_pos % 1.0

    # Slow swell on Intro/Build, smooth quarter-note sidechain pump on Drop
    drop_pump_raw = _smooth_pump(beat_frac, spb, depth=0.80, decay_beats=0.16)
    drop_pump = np.where(bar_idx >= 8, drop_pump_raw, 1.0).astype(np.float32)
    sec_env = np.ones(N_SAMPLES, dtype=np.float32)
    fade_in = int(2.0 * SR)
    sec_env[:fade_in] = np.linspace(0.0, 0.52, fade_in, dtype=np.float32)
    b8 = int(32 * spb * SR)
    trans_n = int(0.030 * SR)
    sec_env[fade_in:b8] = np.linspace(0.52, 0.74, b8 - fade_in, dtype=np.float32)
    sec_env[b8:b8 + trans_n] = np.linspace(0.74, 0.88, trans_n, dtype=np.float32)
    sec_env[b8 + trans_n:] = 0.88

    detunes = (-0.011, -0.004, 0.0, 0.0045, 0.0115)
    pans = (-0.75, -0.35, 0.0, 0.35, 0.75)

    for v_idx in range(4):
        note_hz_bar = np.array([_midi_hz(_CHORDS_MIDI[b % 4][1][v_idx]) for b in range(BARS)], dtype=np.float32)
        f_base = note_hz_bar[bar_idx]
        for det, pan in zip(detunes, pans):
            ph = 2.0 * math.pi * np.cumsum(f_base * (1.0 + det)) / SR
            sig = _saw_wave(ph, 4) * (0.14 if abs(det) > 0 else 0.18)
            ang = (pan + 1.0) * (math.pi * 0.25)
            buf[:, 0] += sig * math.cos(ang)
            buf[:, 1] += sig * math.sin(ang)

    buf[:, 0] = _one_pole_lp(buf[:, 0], 4200.0) * sec_env * drop_pump * 0.68
    buf[:, 1] = _one_pole_lp(buf[:, 1], 4200.0) * sec_env * drop_pump * 0.68
    buf[-int(0.35 * SR):] *= np.linspace(1.0, 0.0, int(0.35 * SR), dtype=np.float32)[:, None]
    return buf


def _synth_lead_arp(spb: float) -> np.ndarray:
    buf = np.zeros((N_SAMPLES, 2), dtype=np.float32)
    step_s = spb / 4.0
    n_note = int((step_s * 0.92) * SR)
    t_n = np.arange(n_note, dtype=np.float32) / SR
    env = (1.0 - np.exp(-t_n / 0.004)) * np.exp(-t_n / (step_s * 0.55))
    rel_n = min(n_note // 3, int(0.008 * SR))
    if rel_n > 1:
        env[n_note - rel_n:] *= (0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, rel_n, dtype=np.float32)))

    for step in range(BEATS * 4):
        bar = step // 16
        if bar < 2:
            continue
        if bar == 7 and (step % 16) >= 12:
            continue
        notes = _CHORDS_MIDI[bar % 4][1]
        midi = notes[_ARP_OFFSETS[step % 16]] + (12 if bar >= 8 else 0)
        hz = _midi_hz(midi)
        ph1 = 2.0 * math.pi * hz * t_n
        ph2 = 2.0 * math.pi * (hz * 1.004) * t_n
        tone = (_saw_wave(ph1, 5) * 0.55 + np.sin(ph2 * 2.0) * 0.25) * env
        gain = 0.22 if bar < 4 else (0.28 + 0.35 * ((bar - 4) / 4.0) if bar < 8 else 0.72)
        pan = 0.42 * math.sin(step * 0.75)
        _add_mono(buf, step * step_s, tone * gain, pan=pan)
    return buf


def _synth_fx_riser(spb: float, rng: np.random.Generator) -> np.ndarray:
    buf = np.zeros((N_SAMPLES, 2), dtype=np.float32)
    # Downlifter sweep at Bar 1 and Drop impact at Bar 9
    imp_len = int(2.6 * SR)
    t_i = np.arange(imp_len, dtype=np.float32) / SR
    boom = np.sin(2.0 * math.pi * (95.0 * np.exp(-t_i / 0.12) + 38.0) * t_i) * np.exp(-t_i / 0.35)
    sweep_dn = _one_pole_lp(rng.standard_normal(imp_len).astype(np.float32), 2600.0) * np.exp(-t_i / 0.75) * 0.45
    _add_mono(buf, 0.0, sweep_dn * 0.5, pan=0.0)
    _add_mono(buf, 32 * spb, np.tanh(boom * 0.85 + sweep_dn * 0.7) * 0.8, pan=0.0)

    # 4-bar riser across Bars 5-8 leading right into the Drop at Bar 9
    ris_start = int(16 * spb * SR)
    ris_end = int(32 * spb * SR)
    ris_len = ris_end - ris_start
    tr = np.linspace(0.0, 1.0, ris_len, dtype=np.float32)
    ris_pitch = 160.0 + 1600.0 * (tr ** 2.4)
    ph_r = 2.0 * math.pi * np.cumsum(ris_pitch) / SR
    noise_r = _one_pole_lp(rng.standard_normal(ris_len).astype(np.float32), 3400.0)
    riser = (np.sin(ph_r) * 0.28 + noise_r * 0.48) * (tr ** 1.7) * 0.72
    buf[ris_start:ris_end, 0] += riser * 0.9
    buf[ris_start:ris_end, 1] += riser * 0.9
    # Slight stereo shimmer
    buf[ris_start:ris_end, 0] += np.sin(ph_r * 1.005) * (tr ** 2) * 0.14
    buf[ris_start:ris_end, 1] += np.sin(ph_r * 0.995) * (tr ** 2) * 0.14
    return buf


def _plug(name: str, values: dict | None = None, active: bool = True) -> types.SimpleNamespace:
    return types.SimpleNamespace(name=name, active=active, values=dict(values or {}))


def _write_tempo_and_locations(root: ET.Element, ids) -> None:
    tm = A.sub(root, "TempoMap", superclocks_per_second=A.SCPS)
    tempos = A.sub(tm, "Tempos")
    A.sub(
        tempos, "Tempo",
        npm=f"{BPM:.9g}", enpm=f"{BPM:.9g}", note_type=4, type="Constant",
        locked_to_meter=0, continuing=0, active=1, sclock=0, quarters="0:0", bbt="1|1|0", omega=0,
    )
    meters = A.sub(tm, "Meters")
    A.sub(meters, "Meter", note_value=4, divisions_per_bar=4, sclock=0, quarters="0:0", bbt="1|1|0")
    A.sub(tm, "MusicTimes")

    locs = root.find("Locations")
    end_sc = int(round(DURATION_S * A.SCPS))
    A.sub(locs, "Location", id=ids(), name="session", start="a0", end=f"a{end_sc}",
          flags="IsSessionRange", locked=0, timestamp=0, cue=0)
    for mark_name, bar0 in (("Intro", 0), ("Build", 4), ("Drop", 8)):
        sc = int(round((bar0 * 4 * 60.0 / BPM) * A.SCPS))
        A.sub(locs, "Location", id=ids(), name=mark_name, start=f"a{sc}", end=f"a{sc}",
              flags="IsMark", locked=0, timestamp=0, cue=0)


def _write_route(routes_el, ids, name: str, is_master: bool, order: int, color: str,
                 playlist_id: str | None, inputs: dict | None, plugins: list) -> str:
    rid = ids()
    attrs = {
        "version": "7004",
        "id": rid,
        "name": name,
        "default-type": "audio",
        "strict-io": "1" if is_master else "0",
        "active": "1",
        "denormal-protection": "0",
        "meter-point": "MeterOutput" if is_master else "MeterPostFader",
        "disk-io-point": "DiskIOPreFader",
        "meter-type": "MeterK14" if is_master else "MeterPeak",
    }
    if is_master:
        attrs["volume-applies-to-output"] = "1"
    else:
        attrs["audio-playlist"] = playlist_id or ""
        attrs["alignment-choice"] = "Automatic"
        attrs["mode"] = "Normal"
    rt = ET.SubElement(routes_el, "Route", attrs)
    A.sub(rt, "PresentationInfo", order=order,
          flags="MasterOut,OrderSet" if is_master else "AudioTrack,OrderSet", color=color)
    A.sub(rt, "Controllable", name="solo", id=ids(), flags="Toggle,RealTime", value=0,
          self_solo=0, soloed_by_upstream=0, soloed_by_downstream=0)
    A.sub(rt, "Controllable", name="solo-iso", id=ids(), flags="Toggle,RealTime", value=0, solo_isolated=0)
    A.sub(rt, "Controllable", name="solo-safe", id=ids(), flags="Toggle", value=0, solo_safe=0)

    io_in = A.sub(rt, "IO", name=name, id=ids(), direction="Input", default_type="audio")
    for ch in range(2):
        p = A.sub(io_in, "Port", name=f"{name}/audio_in {ch + 1}", type="audio", direction="Input")
        for other in (inputs or {}).get(ch, []):
            A.sub(p, "Connection", other=other)

    io_out = A.sub(rt, "IO", name=name, id=ids(), direction="Output", default_type="audio")
    for ch in range(2):
        p = A.sub(io_out, "Port", name=f"{name}/audio_out {ch + 1}", type="audio", direction="Output")
        if not is_master:
            A.sub(p, "Connection", other=f"Master/audio_in {ch + 1}")

    A.sub(rt, "MuteMaster", mute_point="PostFader,Listen,Main,SurroundSend", muted=0)
    A.sub(rt, "Controllable", name="mute", id=ids(), flags="Toggle,RealTime", value=0)
    A.sub(rt, "Controllable", name="phase", id=ids(), flags="Toggle", value=0, phase_invert="00")
    A.alist(A.sub(rt, "Automation"), ids, "mute", None, "Discrete", play=True)

    pn = A.sub(rt, "Pannable")
    A.sub(pn, "Controllable", name="pan-azimuth", id=ids(), flags="", value="0.5")
    A.sub(pn, "Controllable", name="pan-width", id=ids(), flags="", value=1)
    A.alist(A.sub(pn, "Automation"), ids, "pan-azimuth", None, "Linear", play=True)

    if not is_master:
        A.sub(rt, "Processor", id=ids(), name=f"recorder:{name}", active=1, user_latency=0,
              use_user_latency=0, type="diskwriter", record_safe=0)
        A.sub(rt, "Processor", id=ids(), name=f"player:{name}", active=1, user_latency=0,
              use_user_latency=0, type="diskreader")
    A.sub(rt, "Processor", id=ids(), name="Polarity", active=1, user_latency=0, use_user_latency=0, type="polarity")
    tp = A.sub(rt, "Processor", id=ids(), name="Amp", active=1, user_latency=0, use_user_latency=0, type="trim")
    A.alist(A.sub(tp, "Automation"), ids, "trim", None, "Logarithmic")
    A.sub(tp, "Controllable", name="trimcontrol", id=ids(), flags="GainLike", value=1)

    for pl_spec in plugins:
        if pl_spec.name in AD.PLUGINS:
            AD.write(rt, pl_spec, ids, channels=2)
        else:
            SD._write_extra(rt, pl_spec, ids, channels=2)

    amp = A.sub(rt, "Processor", id=ids(), name="Amp", active=1, user_latency=0, use_user_latency=0, type="amp")
    A.alist(A.sub(amp, "Automation"), ids, "gain", None, "Exponential", play=True)
    A.sub(amp, "Controllable", name="gaincontrol", id=ids(), flags="GainLike", value=1)
    A.sub(rt, "Processor", id=ids(), name=f"meter-{name}", active=1, user_latency=0, use_user_latency=0, type="meter")
    mo = A.sub(rt, "Processor", id=ids(), name=name, active=1, user_latency=0, use_user_latency=0,
               own_input=1, own_output=0, output=name, type="main-outs", role="Main")
    A.sub(mo, "PannerShell", bypassed=0, user_panner="", linked_to_route=1)
    A.sub(rt, "Slavable")
    if not is_master:
        A.sub(rt, "Controllable", name="monitor", id=ids(), flags="RealTime", value=0, monitoring="")
        A.sub(rt, "Controllable", name="rec-safe", id=ids(), flags="Toggle,RealTime", value=0)
        A.sub(rt, "Controllable", name="rec-enable", id=ids(), flags="Toggle,RealTime", value=0)
    return rid


def _build_session(sess_dir: Path) -> Path:
    rng = np.random.default_rng(128007)
    spb = 60.0 / BPM
    stems = [
        {
            "name": "Kick",
            "color": str(0xE05A47FF),
            "audio": _synth_kick(spb, rng),
            "plugins": [
                _plug("ACE EQ", {"Frequency 1": 55.0, "Gain 1": 2.5, "Frequency 2": 280.0, "Gain 2": -2.5, "Frequency 3": 3200.0, "Gain 3": 1.8}),
                _plug("ACE Compressor (stereo)", {"Attack": 12.0, "Release": 90.0, "Ratio": 3.2, "Threshold": -14.0, "Makeup": 2.0, "Mix": 70.0}),
            ],
        },
        {
            "name": "Snare & Clap",
            "color": str(0xF0A842FF),
            "audio": _synth_snare_clap(spb, rng),
            "plugins": [
                _plug("ACE EQ", {"High Pass": 1, "High Pass Frequency": 120.0, "Frequency 2": 210.0, "Gain 2": 1.5, "Frequency 4": 5500.0, "Gain 4": 2.0}),
                _plug("HypnoMix Reverb", {"Pre-delay": 14.0, "Size": 0.75, "Decay Time": 1.1, "Low Cut": 240.0, "Dry/Wet": 14.0}),
            ],
        },
        {
            "name": "Hats & Perc",
            "color": str(0xE6D04AFF),
            "audio": _synth_hats(spb, rng),
            "plugins": [
                _plug("ACE EQ", {"High Pass": 1, "High Pass Frequency": 480.0, "Frequency H": 10000.0, "Gain H": 2.2}),
                _plug("Hypnomix Utility", {"Gain": -2.5, "Width": 118.0}),
            ],
        },
        {
            "name": "Sub & Reese Bass",
            "color": str(0x5298E8FF),
            "audio": _synth_bass(spb),
            "plugins": [
                _plug("ACE EQ", {"Frequency 1": 90.0, "Gain 1": 1.5, "Frequency 2": 240.0, "Gain 2": -2.0}),
                _plug("Hypnomix Saturator", {"Drive": 3.5, "Curve": 1, "Output": -1.5, "Mix": 45.0}),
                _plug("Hypnomix Utility", {"Gain": -1.0, "Bass Mono": 1, "Bass Mono Frequency": 130.0}),
            ],
        },
        {
            "name": "Pad & Supersaw",
            "color": str(0x7A74E8FF),
            "audio": _synth_pad_supersaw(spb),
            "plugins": [
                _plug("ACE EQ", {"High Pass": 1, "High Pass Frequency": 140.0, "Frequency 3": 2800.0, "Gain 3": -1.5}),
                _plug("HypnoMix Reverb", {"Pre-delay": 22.0, "Size": 1.35, "Decay Time": 2.6, "Low Cut": 220.0, "Dry/Wet": 26.0}),
            ],
        },
        {
            "name": "Lead Arp",
            "color": str(0xD864B8FF),
            "audio": _synth_lead_arp(spb),
            "plugins": [
                _plug("ACE EQ", {"High Pass": 1, "High Pass Frequency": 200.0, "Frequency 3": 3600.0, "Gain 3": 2.0}),
                _plug("ACE Delay", {"Sync BPM": 1, "Divisor": 8, "Dotted": 1, "Dry/Wet": 24.0, "Feedback": 28.0, "LPF": 5200.0}),
            ],
        },
        {
            "name": "Riser & FX",
            "color": str(0x4CC8B0FF),
            "audio": _synth_fx_riser(spb, rng),
            "plugins": [
                _plug("HypnoMix Reverb", {"Pre-delay": 18.0, "Size": 1.4, "Decay Time": 3.0, "Low Cut": 200.0, "Dry/Wet": 32.0}),
                _plug("Hypnomix Utility", {"Gain": -2.5, "Width": 125.0}),
            ],
        },
    ]

    # its own build folder (two builds in one app shared ".<name>.tmp-<pid>": one deleted the other's mid-write)
    tmp = sess_dir.parent / f".{DEMO_NAME}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        audio_dir = tmp / "interchange" / DEMO_NAME / "audiofiles"
        midi_dir = tmp / "interchange" / DEMO_NAME / "midifiles"
        for d in (audio_dir, midi_dir, tmp / "analysis", tmp / "dead", tmp / "export",
                  tmp / "externals", tmp / "peaks", tmp / "plugins"):
            d.mkdir(parents=True, exist_ok=True)

        ids = A.Ids()
        root = ET.Element("Session", {
            "version": "7004",
            "sample-rate": str(SR),
            "name": DEMO_NAME,
            "uuid": str(uuid.uuid4()),
            "session-range-is-free": "1",
        })
        A.sub(root, "ProgramVersion", created_with="hypnomix daw_demo_edm", modified_with="hypnomix daw_demo_edm")
        cfg = A.sub(root, "Config")
        A.sub(cfg, "Option", name="use-region-fades", value=1)
        A.sub(cfg, "Option", name="native-file-data-format", value="FormatInt24")
        A.sub(cfg, "Option", name="native-file-header-format", value="WAVE")
        A.sub(root, "Metadata")
        sources_el = A.sub(root, "Sources")
        regions_el = A.sub(root, "Regions")
        A.sub(root, "Locations")
        A.sub(root, "Bundles")
        A.sub(root, "VCAManager")
        routes_el = A.sub(root, "Routes")
        playlists_el = A.sub(root, "Playlists")
        A.sub(root, "UnusedPlaylists")
        A.sub(root, "RouteGroups")

        master_inputs = {0: [], 1: []}
        for st in stems:
            master_inputs[0].append(f"{st['name']}/audio_out 1")
            master_inputs[1].append(f"{st['name']}/audio_out 2")

        master_plugins = [
            _plug("ACE EQ", {"High Pass": 1, "High Pass Frequency": 28.0, "Frequency H": 11500.0, "Gain H": 0.6}),
            _plug("ACE Compressor (stereo)", {"Attack": 18.0, "Release": 140.0, "Ratio": 2.6, "Threshold": -16.0, "Makeup": 1.6, "Mix": 75.0}),
            _plug("Hypnomix Limiter", {"Gain": 0.0, "Ceiling": -1.0, "Release": 100.0, "Lookahead": 1.5, "True Peak": 1, "Enable": 1}),
        ]
        _write_route(routes_el, ids, "Master", True, 0, "0", None, master_inputs, master_plugins)

        # De-click every stem and apply one shared headroom gain so the summed 7-stem bus never clips (<= -1.5 dBTP)
        for st in stems:
            st["audio"] = _edge_declick(st["audio"], fin_ms=2.0, fout_ms=25.0)
        raw_sum = sum(st["audio"].astype(np.float64) for st in stems)
        sum_tp = dsp.true_peak(raw_sum, SR)
        target_sum_tp = -1.5
        bus_scale = float(10.0 ** ((target_sum_tp - sum_tp) / 20.0)) if sum_tp > target_sum_tp else 1.0
        bus_scale = min(bus_scale, 0.66)

        len_a = f"a{int(round(N_SAMPLES * A.SCPS / float(SR)))}"
        for order, st in enumerate(stems, 1):
            stem_base = A.short_stem(st["name"].replace("&", "and").replace("  ", " ").strip())
            fn_l, fn_r = f"{stem_base}%L.wav", f"{stem_base}%R.wav"
            wav_data = np.clip(st["audio"] * bus_scale, -0.95, 0.95).astype(np.float32)
            sf.write(str(audio_dir / fn_l), wav_data[:, 0], SR, subtype="PCM_24")
            sf.write(str(audio_dir / fn_r), wav_data[:, 1], SR, subtype="PCM_24")

            sid_l, sid_r = ids(), ids()
            A.sub(sources_el, "Source", name=fn_l, take_id="", type="audio", flags="", id=sid_l,
                  natural_position="a0", channel=0, origin="", gain=1)
            A.sub(sources_el, "Source", name=fn_r, take_id="", type="audio", flags="", id=sid_r,
                  natural_position="a0", channel=0, origin="", gain=1)

            ET.SubElement(regions_el, "Region", {
                "name": st["name"], "muted": "0", "opaque": "1", "locked": "0", "video-locked": "0",
                "automatic": "0", "whole-file": "1", "import": "0", "external": "0", "sync-marked": "0",
                "left-of-split": "0", "right-of-split": "0", "hidden": "0", "position-locked": "0",
                "valid-transients": "0", "start": "a0", "length": f"{len_a}@a0", "sync-position": "a0",
                "ancestral-start": "a0", "ancestral-length": "a0@a0", "stretch": "1", "shift": "1",
                "layering-index": "0", "tags": "", "contents": "0", "rgroup": "0",
                "envelope-active": "0", "default-fade-in": "0", "default-fade-out": "0",
                "fade-in-active": "1", "fade-out-active": "1", "fade-before-fx": "0",
                "scale-amplitude": "1", "id": ids(), "type": "audio", "first-edit": "nothing",
                "source-0": sid_l, "master-source-0": sid_l, "source-1": sid_r, "master-source-1": sid_r,
                "channels": "2",
            })

            pl_id = ids()
            rid = _write_route(routes_el, ids, st["name"], False, order, st["color"], pl_id, None, st["plugins"])
            pl = A.sub(playlists_el, "Playlist", id=pl_id, name=f"{st['name']}.1", type="audio",
                       orig_track_id=rid, pgroup_id="", shared_with_ids="", frozen=0, combine_ops=0)
            pl_rg = ET.SubElement(pl, "Region", {
                "name": st["name"], "muted": "0", "opaque": "1", "locked": "0", "video-locked": "0",
                "automatic": "0", "whole-file": "0", "import": "0", "external": "0", "sync-marked": "0",
                "left-of-split": "0", "right-of-split": "0", "hidden": "0", "position-locked": "0",
                "valid-transients": "0", "start": "a0", "length": f"{len_a}@a0", "sync-position": "a0",
                "ancestral-start": "a0", "ancestral-length": "a0@a0", "stretch": "1", "shift": "1",
                "layering-index": str(order - 1), "tags": "", "contents": "0", "rgroup": "0",
                "envelope-active": "0", "default-fade-in": "1", "default-fade-out": "1",
                "fade-in-active": "1", "fade-out-active": "1", "fade-before-fx": "0",
                "scale-amplitude": "1", "id": ids(), "type": "audio", "first-edit": "nothing",
                "source-0": sid_l, "master-source-0": sid_l, "source-1": sid_r, "master-source-1": sid_r,
                "channels": "2",
            })
            A.sub(pl_rg, "Envelope", default="yes")
            A.sub(pl_rg, "FadeIn", default="yes")
            A.sub(pl_rg, "FadeOut", default="yes")

        _write_tempo_and_locations(root, ids)
        root.set("id-counter", str(ids.n + 1))
        root.set("name-counter", "1")
        root.set("event-counter", "0")
        root.set("vca-counter", "1")

        ardour_tmp = tmp / f"{DEMO_NAME}.ardour"
        atomic.write_text(
            ardour_tmp,
            '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n",
            backup=False,
        )
        AR.read(ardour_tmp)
        (tmp / ".edm-demo-version").write_text(DEMO_VERSION + "\n", encoding="utf-8")

        # the old copy is moved aside, not deleted, until the new one is in place: a move that fails puts it back
        sess_dir.parent.mkdir(parents=True, exist_ok=True)
        old = sess_dir.parent / f".{DEMO_NAME}.old-{uuid.uuid4().hex[:8]}"
        had_old = sess_dir.exists()
        if had_old:
            os.replace(sess_dir, old)
        try:
            shutil.move(str(tmp), str(sess_dir))
        except BaseException:
            if had_old and not sess_dir.exists():
                os.replace(old, sess_dir)
            raise
        if had_old:
            shutil.rmtree(old, ignore_errors=True)
        return sess_dir / f"{DEMO_NAME}.ardour"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


_BUILD_LOCK = threading.Lock()          # one build at a time: a second request waits, then finds the first one's session


def _cached(sess_dir: Path) -> Path | None:
    ardour_file = sess_dir / f"{DEMO_NAME}.ardour"
    marker = sess_dir / ".edm-demo-version"
    audio_dir = sess_dir / "interchange" / DEMO_NAME / "audiofiles"
    if ardour_file.is_file() and marker.is_file():
        try:
            if marker.read_text(encoding="utf-8").strip() == DEMO_VERSION and any(audio_dir.glob("*.wav")):
                return ardour_file
        except OSError:
            pass
    return None


def ensure_edm_demo_session(out_root: Path | str | None = None) -> Path:
    """Return path to cached `Midnight_Pulse_EDM.ardour`, generating it on first run."""
    root = Path(out_root).expanduser() if out_root else _default_demo_root()
    sess_dir = root / DEMO_NAME
    hit = _cached(sess_dir)
    if hit is not None:
        return hit
    with _BUILD_LOCK:
        hit = _cached(sess_dir)               # built by another request while this one waited
        return hit if hit is not None else _build_session(sess_dir)
