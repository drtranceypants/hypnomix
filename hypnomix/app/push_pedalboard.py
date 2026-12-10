"""Guitar Pedalboard-Style 960x160 LCD Renderer for Ableton Push 3 / Push 2.

Renders crisp 960x160 RGB images (NumPy uint8 [160, 960, 3]) matching the browser
Canvas mirror 1:1 across all context-aware Push 3 modes & views:
  - pedalboard : Anodized guitar stompbox chassis per effect category
                 (crimson Drive/Saturator, cobalt EQ, amber/charcoal Compressor,
                  teal Delay/Mod, emerald Reverb, brass Entrancer, slate Modular,
                  amethyst Synth/Instrument, indigo MIDI FX), glowing bypass
                 footswitch LED, 8 rotary stompbox knobs aligned 1:1 at 120px
                 encoder centers, capacitive-touch highlight + expanded readout,
                 live category-aware mini visualizers, Multi-Pedal Board View,
                 and Per-Device Close-Up Full-Editor / Full-Knob View.
  - options    : Translucent anodized-black Push 3 Hardware Options Menu Overlay
                 (state.pedalboard.options_open) aligned 1:1 with all 8 encoders.
  - visualizer : Full-spectrum 960x160 Rainbow Audio Visualizer with 5 selectable
                 styles (spectrum, spiral, plasma, vu, ripple) & 8 rainbow knobs.
  - dj         : Dual-deck BPM/phase/waveforms/crossfader HUD + Touch FX + 8 knobs.
  - looper     : 8 glowing radial loop-ring & waveform visualizers, Input 1/2/Stereo/Synth
                 badge, REC->PLAY / REC->OVDB cycle badge, and Hold-to-Delete ring.
  - modular    : Gunmetal slate Eurorack faceplate + dual-trace P31 CRT + 8 knobs.
  - morph      : MPE X/Y/Z Touch-FX Morph radar + live spectrum & telemetry meters.
  - review     : Hands-free AI Mix Review approval card + A/B FFT meter + amount knob.
  - drummer    : 16-step Groove Drummer + Chord Pack + P31 transient scope + 8 knobs.
  - mpe        : Scale/root/octave + live MPE Pitch/Slide/Pressure bars + FFT pocket.
  - mixer      : 8 channel strips with live stereo VU bars, pan arcs, M/S + master FFT.
  - session    : 8-track clip launcher grid + live clip waveforms + master FFT header.
"""

from __future__ import annotations

import io
import math
import struct
import time
import zlib
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
try:
    from PIL import Image, ImageDraw, ImageFont
    _HAS_PIL = True
except ImportError:
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFont = None  # type: ignore[assignment]
    _HAS_PIL = False

from hypnomix.app.push3_display import DISPLAY_HEIGHT, DISPLAY_WIDTH

# ── Anodized Stompbox Colorways per Effect Category ──────────────────────────

STOMPBOX_THEMES: Dict[str, Dict[str, Any]] = {
    "sat": {
        "label": "DRIVE / SATURATOR",
        "top": (126, 26, 36),
        "bottom": (56, 12, 18),
        "accent": (255, 92, 92),
        "led": (255, 68, 76),
        "knob_ring": (255, 118, 96),
        "visualizer": "sat",
    },
    "eq": {
        "label": "EQUALIZER / FILTER",
        "top": (22, 58, 114),
        "bottom": (10, 26, 56),
        "accent": (88, 182, 255),
        "led": (74, 198, 255),
        "knob_ring": (96, 192, 255),
        "visualizer": "eq",
    },
    "dynamics": {
        "label": "COMPRESSOR / DYNAMICS",
        "top": (48, 42, 36),
        "bottom": (22, 19, 17),
        "accent": (244, 168, 46),
        "led": (255, 176, 48),
        "knob_ring": (248, 176, 56),
        "visualizer": "gr",
    },
    "mod": {
        "label": "DELAY / MODULATION",
        "top": (16, 82, 88),
        "bottom": (8, 38, 42),
        "accent": (64, 232, 224),
        "led": (56, 240, 228),
        "knob_ring": (72, 228, 220),
        "visualizer": "space",
    },
    "reverb": {
        "label": "REVERB / SPACE",
        "top": (18, 86, 58),
        "bottom": (8, 40, 27),
        "accent": (72, 236, 152),
        "led": (68, 244, 148),
        "knob_ring": (84, 236, 156),
        "visualizer": "space",
    },
    "entrancer": {
        "label": "THE ENTRANCER",
        "top": (98, 72, 22),
        "bottom": (42, 30, 10),
        "accent": (252, 206, 88),
        "led": (255, 212, 82),
        "knob_ring": (252, 204, 86),
        "visualizer": "crt",
    },
    "modular": {
        "label": "MODULAR RACK",
        "top": (44, 52, 64),
        "bottom": (20, 24, 32),
        "accent": (77, 255, 136),
        "led": (77, 255, 136),
        "knob_ring": (106, 246, 158),
        "visualizer": "crt",
    },
    "inst": {
        "label": "INSTRUMENT / SYNTH",
        "top": (64, 34, 102),
        "bottom": (28, 15, 48),
        "accent": (188, 132, 255),
        "led": (184, 128, 255),
        "knob_ring": (192, 138, 255),
        "visualizer": "crt",
    },
    "midifx": {
        "label": "MIDI FX",
        "top": (40, 46, 98),
        "bottom": (18, 22, 48),
        "accent": (132, 152, 255),
        "led": (128, 148, 255),
        "knob_ring": (142, 160, 255),
        "visualizer": "crt",
    },
}

VISUALIZER_STYLES: Tuple[str, ...] = ("spectrum", "spiral", "plasma", "vu", "ripple")

# P31 Phosphor CRT palette (matches HypnoMix Studio's crt_meters.js)
P31_BG = (5, 13, 8)
P31_GRID = (26, 92, 50)
P31_CORE = (77, 255, 136)
P31_HOT = (168, 255, 196)


def _clamp(v: Any, lo: float, hi: float) -> float:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return lo
    if not math.isfinite(n):
        return lo
    return lo if n < lo else (hi if n > hi else n)


def _hsv_to_rgb(h: float, s: float, v: float) -> Tuple[int, int, int]:
    """Fast scalar HSV (0..1) -> RGB (0..255) matching JS Canvas hsvToRgb 1:1."""
    hh = (float(h) % 1.0) * 6.0
    ss = _clamp(s, 0.0, 1.0)
    vv = _clamp(v, 0.0, 1.0)
    c = vv * ss
    x = c * (1.0 - abs((hh % 2.0) - 1.0))
    m = vv - c
    sector = int(hh) % 6
    if sector == 0:
        r, g, b = c, x, 0.0
    elif sector == 1:
        r, g, b = x, c, 0.0
    elif sector == 2:
        r, g, b = 0.0, c, x
    elif sector == 3:
        r, g, b = 0.0, x, c
    elif sector == 4:
        r, g, b = x, 0.0, c
    else:
        r, g, b = c, 0.0, x
    return (
        int(max(0, min(255, round((r + m) * 255.0)))),
        int(max(0, min(255, round((g + m) * 255.0)))),
        int(max(0, min(255, round((b + m) * 255.0)))),
    )


def _hsv_to_rgb_np(h: np.ndarray, s: float, v: np.ndarray) -> np.ndarray:
    """Vectorized NumPy HSV -> RGB uint8 (H, W, 3) for ultra-fast full-LCD plasma."""
    hh = (np.mod(h, 1.0) * 6.0).astype(np.float32)
    ss = np.float32(_clamp(s, 0.0, 1.0))
    vv = np.clip(v, 0.0, 1.0).astype(np.float32)
    c = vv * ss
    x = c * (1.0 - np.abs(np.mod(hh, 2.0) - 1.0))
    m = vv - c
    sec = np.floor(hh).astype(np.int32) % 6
    r = np.zeros_like(c)
    g = np.zeros_like(c)
    b = np.zeros_like(c)
    m0 = sec == 0
    m1 = sec == 1
    m2 = sec == 2
    m3 = sec == 3
    m4 = sec == 4
    m5 = sec == 5
    r[m0], g[m0] = c[m0], x[m0]
    r[m1], g[m1] = x[m1], c[m1]
    g[m2], b[m2] = c[m2], x[m2]
    g[m3], b[m3] = x[m3], c[m3]
    r[m4], b[m4] = x[m4], c[m4]
    r[m5], b[m5] = c[m5], x[m5]
    out = np.stack([r + m, g + m, b + m], axis=-1)
    return np.clip(out * 255.0, 0.0, 255.0).astype(np.uint8)


def _rgb_rgba(rgb: Tuple[int, int, int], alpha: int) -> Tuple[int, int, int, int]:
    return (int(rgb[0]), int(rgb[1]), int(rgb[2]), int(max(0, min(255, alpha))))


def classify_stompbox_category(device: Optional[Dict[str, Any]]) -> str:
    """Resolve a HypnoMix device/plugin/module into its anodized stompbox colorway key."""
    device = device if isinstance(device, dict) else {}
    if not device:
        return "eq"
    kind = str(device.get("kind") or device.get("category") or "").lower().strip()
    name = str(device.get("name") or "").lower()
    if kind in STOMPBOX_THEMES:
        return kind
    if kind in ("dj", "entrancer"):
        return "entrancer"
    if kind in ("modular", "eurorack"):
        return "modular"
    if kind in ("sat", "saturator", "drive", "distortion"):
        return "sat"
    if kind in ("reverb", "space"):
        return "reverb"
    if kind in ("delay", "mod", "chorus", "flanger", "phaser", "lfo"):
        return "mod"
    if kind in ("comp", "limiter", "deess", "dynamics", "gate", "expander"):
        return "dynamics"
    if kind in ("eq", "filter"):
        return "eq"
    if kind in ("midifx", "midi_fx", "midi-fx"):
        return "midifx"
    if kind in ("inst", "instrument", "synth", "sampler", "drum_rack") or device.get("isInstrument"):
        return "inst"
    if "entrancer" in name:
        return "entrancer"
    if any(k in name for k in ("seq-16", "vco-", "vcf-", "adsr", "lfo-", "crt-31", "modular")):
        return "modular"
    if any(k in name for k in ("reverb", "hall", "plate", "shimmer", "spring", "room", "chamber")):
        return "reverb"
    if any(k in name for k in ("delay", "echo", "chorus", "flang", "phas", "trem", "vibr", "rotary", "turnaround")):
        return "mod"
    if any(k in name for k in ("sat", "drive", "dist", "fuzz", "overdrive", "amp", "tape", "tube", "warm", "clipper")):
        return "sat"
    if any(k in name for k in ("comp", "limit", "gate", "expand", "de-ess", "deess", "dyn", "maxim", "transient")):
        return "dynamics"
    if any(k in name for k in ("eq", "equaliz", "filter", "hpf", "lpf", "shelf")):
        return "eq"
    if any(k in name for k in ("arp", "chord", "scale", "midi")):
        return "midifx"
    return "eq"


def _load_font(size: int) -> Any:
    if ImageFont is None:
        return None
    for path in (
        "/System/Library/Fonts/SFNSMono.ttf",
        "/System/Library/Fonts/Menlo.ttc",
        "/System/Library/Fonts/Helvetica.ttc",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\consola.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _format_param_value(p: Dict[str, Any]) -> str:
    val = p.get("v", p.get("value", 0))
    unit = str(p.get("unit") or "").strip()
    if isinstance(val, bool):
        return "ON" if val else "OFF"
    if isinstance(val, (int, float)):
        if abs(val) >= 100:
            s = f"{val:.0f}"
        elif abs(val) >= 10:
            s = f"{val:.1f}"
        else:
            s = f"{val:.2f}".rstrip("0").rstrip(".")
        if s == "-0":
            s = "0"
        return f"{s}{unit}" if unit else s
    return str(val)[:10]


def _param_norm(p: Dict[str, Any]) -> float:
    val = p.get("v", p.get("value", 0.0))
    lo = float(p.get("min", 0.0))
    hi = float(p.get("max", 1.0))
    if not isinstance(val, (int, float)):
        return 0.5
    if hi <= lo:
        return 0.5
    return _clamp((float(val) - lo) / (hi - lo), 0.0, 1.0)


def _find_param(
    params: Sequence[Dict[str, Any]],
    keywords: Sequence[str],
    default: float,
    *,
    fallback_idx: Optional[int] = None,
    as_norm: bool = False,
) -> float:
    """Find a numeric parameter by fuzzy name/id keywords with safe fallback."""
    for p in params:
        if not isinstance(p, dict):
            continue
        nm = f"{p.get('n') or ''} {p.get('label') or ''} {p.get('name') or ''} {p.get('id') or ''}".lower()
        for kw in keywords:
            if kw in nm:
                if as_norm:
                    return _param_norm(p)
                val = p.get("v", p.get("value"))
                if isinstance(val, (int, float)) and math.isfinite(float(val)):
                    return float(val)
    if fallback_idx is not None and 0 <= fallback_idx < len(params):
        p = params[fallback_idx]
        if isinstance(p, dict):
            if as_norm:
                return _param_norm(p)
            val = p.get("v", p.get("value"))
            if isinstance(val, (int, float)) and math.isfinite(float(val)):
                return float(val)
    return float(default)


def _extract_bands(state: Dict[str, Any], count: int = 48, gain: float = 1.0, speed: float = 1.0) -> List[float]:
    """Return `count` normalized spectrum bands (0..1) from live FFT or audio-reactive synth."""
    vis = state.get("visualizer") or {}
    raw = vis.get("bands") if isinstance(vis.get("bands"), (list, tuple)) and len(vis.get("bands")) > 0 else state.get("bands")
    if isinstance(raw, (list, tuple)) and len(raw) > 0:
        src = [max(0.0, float(x)) if isinstance(x, (int, float)) and math.isfinite(float(x)) else 0.0 for x in raw]
        n = len(src)
        out = []
        for i in range(count):
            pos = (i / max(1, count - 1)) * (n - 1) if count > 1 else 0.0
            i0 = int(pos)
            i1 = min(n - 1, i0 + 1)
            frac = pos - i0
            v = src[i0] * (1.0 - frac) + src[i1] * frac
            out.append(_clamp(v * gain, 0.02, 1.0))
        return out

    # Audio-reactive fallback using scope energy + harmonic dance envelope
    phase = float(vis.get("phase", state.get("phase") or 0.0)) * max(0.1, speed)
    scope = state.get("scope")
    scope_boost = 0.0
    if isinstance(scope, (list, tuple)) and len(scope) >= 4:
        scope_boost = sum(abs(float(x)) for x in scope[:32]) / min(32, len(scope))
    out = []
    for i in range(count):
        u = i / max(1, count - 1)
        bass = math.exp(-u * 4.5) * (0.55 + 0.35 * abs(math.sin(phase * 2.1 + 0.4)))
        mid = math.exp(-((u - 0.38) ** 2) / 0.05) * (0.42 + 0.34 * abs(math.sin(phase * 1.6 + i * 0.28)))
        air = math.exp(-((u - 0.78) ** 2) / 0.06) * (0.28 + 0.32 * abs(math.cos(phase * 2.7 - i * 0.35)))
        ripple = 0.14 * (0.5 + 0.5 * math.sin(phase * 3.1 + i * 0.62))
        val = (bass + mid + air + ripple + scope_boost * 0.35) * gain
        out.append(_clamp(val, 0.05, 0.98))
    return out


def _normalize_looper_input(state: Dict[str, Any], *, short: bool = False) -> Tuple[str, Tuple[int, int, int]]:
    looper = state.get("looper") or {}
    pb = state.get("pedalboard") or {}
    opts = state.get("options") or {}
    raw = str(
        looper.get("input_source")
        or looper.get("input")
        or opts.get("looper_input")
        or pb.get("loop_input")
        or "input_1"
    ).lower().strip()
    if raw in ("in2", "in 2", "input2", "input_2", "2", "mic2", "line2"):
        return ("IN 2", (72, 236, 152))
    if any(k in raw for k in ("1+2", "1-2", "1_2", "12", "stereo", "st ", "st_")):
        return ("ST 1+2" if short else "STEREO 1+2", (252, 206, 88))
    if any(k in raw for k in ("synth", "internal", "daw", "resamp", "bus")):
        return ("SYNTH", (188, 132, 255))
    return ("IN 1", (72, 212, 255))


def _normalize_looper_cycle(looper: Dict[str, Any]) -> Tuple[str, Tuple[int, int, int]]:
    raw = str(
        looper.get("cycle_order")
        or looper.get("cycle_mode")
        or looper.get("record_mode")
        or looper.get("after_record")
        or "rec_play_overdub"
    ).lower().strip()
    if raw in ("rec_overdub_play", "rec_ovdb", "rec->ovdb", "rec→ovdb", "overdub") or raw.startswith("rec_ov"):
        return ("REC→OVDB", (248, 162, 42))
    return ("REC→PLAY", (58, 228, 122))


def _resolve_visualizer_cfg(state: Dict[str, Any]) -> Dict[str, Any]:
    vis = state.get("visualizer") or {}
    style = str(vis.get("style") or "spectrum").lower().strip()
    if style not in VISUALIZER_STYLES:
        style = "spectrum"
    raw_gain = float(vis.get("gain", 1.0))
    gain = _clamp(raw_gain / 100.0 if raw_gain > 10.0 else raw_gain, 0.1, 4.0)
    raw_decay = float(vis.get("decay", 0.72))
    decay = _clamp(raw_decay / 100.0 if raw_decay > 1.0 else raw_decay, 0.0, 1.0)
    raw_hue = _clamp(vis.get("hue_shift", vis.get("hue", 0.0)), -360000.0, 360000.0)
    hue_shift = (raw_hue / 360.0) % 1.0 if abs(raw_hue) > 1.0 else (raw_hue % 1.0)
    raw_sat = float(vis.get("sat", vis.get("saturation", 0.95)))
    sat = _clamp(raw_sat / 100.0 if raw_sat > 1.0 else raw_sat, 0.0, 1.0)
    speed = _clamp(float(vis.get("speed", 1.0)), 0.0, 5.0)
    raw_bright = float(vis.get("bright", vis.get("brightness", vis.get("pad_bright", 0.95))))
    bright = _clamp(raw_bright / 100.0 if raw_bright > 1.0 else raw_bright, 0.15, 1.0)
    mirror = bool(vis.get("mirror", False))
    phase = float(vis.get("phase", state.get("phase") or 0.0))
    return {
        "style": style,
        "gain": gain,
        "decay": decay,
        "hue_shift": hue_shift,
        "sat": sat,
        "speed": speed,
        "bright": bright,
        "mirror": mirror,
        "phase": phase,
    }


def _resolve_active_device(state: Dict[str, Any]) -> Dict[str, Any]:
    raw_dev = state.get("device")
    device = raw_dev if isinstance(raw_dev, dict) else {}
    if not device and isinstance(state.get("devices"), list) and state["devices"]:
        idx = int(state.get("selected_device_idx") or 0)
        cand = state["devices"][max(0, min(len(state["devices"]) - 1, idx))]
        device = cand if isinstance(cand, dict) else {}
    return device


def _resolve_options_items(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Build the 8 encoder-aligned Hardware Options Menu items (shared by top strip & overlay)."""
    pb = state.get("pedalboard") or {}
    opts = state.get("options") or {}
    dev = _resolve_active_device(state)

    raw_view = str(pb.get("view") or opts.get("view") or "single").lower().strip()
    if raw_view in ("closeup", "close-up", "close_up"):
        view_val = "CLOSE-UP"
        view_short = "CLOSE-UP"
    elif raw_view == "board":
        view_val = "BOARD"
        view_short = "BOARD"
    else:
        view_val = "SINGLE"
        view_short = "SINGLE"

    bypassed = (
        (pb.get("bypassed") is True)
        or (pb.get("device_enabled") is False)
        or (opts.get("device_enabled") is False)
        or (dev.get("on") is False)
    )
    bypass_val = "BYPASSED" if bypassed else "ACTIVE"
    bypass_col = (255, 92, 92) if bypassed else (72, 236, 152)

    presets = pb.get("presets") if isinstance(pb.get("presets"), (list, tuple)) else None
    preset_total = max(1, int(pb.get("preset_count") or (len(presets) if presets else 8)))
    raw_pidx = pb.get("preset_idx", pb.get("preset_index", opts.get("preset_index", pb.get("preset", 0))))
    if isinstance(raw_pidx, (int, float)):
        p_idx = int(raw_pidx)
        zero_based = ("preset_idx" in pb) or ("preset_index" in pb) or ("preset_index" in opts) or (p_idx == 0)
        p_num = max(1, min(preset_total, p_idx + 1 if zero_based else p_idx))
        p_name = str(pb.get("preset_name") or (presets[p_num - 1] if presets and p_num - 1 < len(presets) else f"PRESET {p_num}"))
    else:
        p_num = max(1, int(pb.get("preset_num") or 1))
        p_name = str(raw_pidx or f"PRESET {p_num}")
    preset_val = f"#{p_num}"

    parallel = bool(pb.get("parallel_split") if "parallel_split" in pb else opts.get("parallel_split"))
    par_val = "A/B SPLIT" if parallel else "SERIES"
    par_short = "A/B SPL" if parallel else "SERIES"

    if pb.get("dry_wet_pct") is not None:
        dw_pct = int(round(_clamp(pb.get("dry_wet_pct"), 0.0, 100.0)))
    elif pb.get("dry_wet") is not None:
        raw_dw = float(pb.get("dry_wet"))
        dw_pct = int(round(_clamp(raw_dw * 100.0 if raw_dw <= 1.0 else raw_dw, 0.0, 100.0)))
    elif opts.get("dry_wet") is not None:
        raw_dw = float(opts.get("dry_wet"))
        dw_pct = int(round(_clamp(raw_dw * 100.0 if raw_dw <= 1.0 else raw_dw, 0.0, 100.0)))
    else:
        dw_pct = int(round(_clamp(float(pb.get("parallel_mix", 0.5)) * 100.0, 0.0, 100.0)))

    ts = state.get("touch_strip") or {}
    raw_strip = str(
        pb.get("strip_mode")
        or pb.get("touch_strip_mode")
        or opts.get("touch_strip_override")
        or ts.get("override")
        or ts.get("mode")
        or "auto"
    ).lower().strip()
    if "filt" in raw_strip:
        strip_val = "FILTER"
    elif "xfade" in raw_strip or "cross" in raw_strip:
        strip_val = "XFADE"
    elif "speed" in raw_strip or "tape" in raw_strip:
        strip_val = "SPEED"
    else:
        strip_val = "AUTO"

    loop_in_val, loop_in_col = _normalize_looper_input(state, short=True)

    ext_obj = state.get("external") if isinstance(state.get("external"), dict) else {}
    raw_ext = (
        pb.get("ext_knobs")
        if "ext_knobs" in pb
        else (
            pb.get("ext_knobs_mode")
            if "ext_knobs_mode" in pb
            else (
                opts.get("external_mode")
                if "external_mode" in opts
                else (ext_obj.get("mode") if "mode" in ext_obj else state.get("ext_knobs", "auto"))
            )
        )
    )
    if isinstance(raw_ext, dict):
        raw_ext = raw_ext.get("mode", "auto")
    if raw_ext is False:
        ext_val = "OFF"
    else:
        s_ext = str(raw_ext or "auto").lower().strip()
        if "learn" in s_ext:
            ext_val = "LEARN"
        elif s_ext in ("off", "false", "0", "disabled"):
            ext_val = "OFF"
        else:
            ext_val = "AUTO"

    return [
        {"key": "view", "name": "VIEW", "value": view_val, "short": view_short, "choices": ["SINGLE", "BOARD", "CLOSE-UP"], "accent": (88, 182, 255)},
        {"key": "bypass", "name": "BYPASS", "value": bypass_val, "short": bypass_val, "choices": ["ACTIVE", "BYPASSED"], "accent": bypass_col},
        {"key": "preset", "name": "PRESET", "value": preset_val, "short": f"{preset_val}/{preset_total}", "sub": p_name.upper()[:12], "norm": (p_num - 1) / max(1, preset_total - 1), "accent": (252, 206, 88)},
        {"key": "parallel", "name": "PARALLEL", "value": par_val, "short": par_short, "choices": ["SERIES", "A/B SPLIT"], "accent": (77, 255, 136)},
        {"key": "dry_wet", "name": "DRY/WET", "value": f"{dw_pct}%", "short": f"{dw_pct}%", "sub": f"DRY {100 - dw_pct}%", "norm": dw_pct / 100.0, "accent": (64, 232, 224)},
        {"key": "strip", "name": "STRIP", "value": strip_val, "short": strip_val, "choices": ["AUTO", "FILTER", "XFADE", "SPEED"], "accent": (188, 132, 255)},
        {"key": "loop_in", "name": "LOOP IN", "value": loop_in_val, "short": loop_in_val, "choices": ["IN 1", "IN 2", "ST 1+2", "SYNTH"], "accent": loop_in_col},
        {"key": "ext_knobs", "name": "EXT KNOBS", "value": ext_val, "short": ext_val, "choices": ["AUTO", "LEARN", "OFF"], "accent": (255, 118, 178)},
    ]


# ── Drum Pad Sound Editor, Looper Source & MPE Synth Resolvers ───────────────

DRUM_EDITOR_PAGE_TITLES: Tuple[str, ...] = ("1: TONE", "2: DRUM BUSS", "3: MPE & FX")

SYNTH_CATEGORY_THEMES: Dict[str, Dict[str, Any]] = {
    "bass":  {"top": (86, 22, 58),  "bottom": (30, 8, 24),  "accent": (255, 92, 138),  "hue": 0.93},
    "lead":  {"top": (18, 66, 98),  "bottom": (8, 26, 44),  "accent": (72, 228, 255),  "hue": 0.54},
    "pad":   {"top": (64, 34, 102), "bottom": (24, 12, 44), "accent": (188, 132, 255), "hue": 0.76},
    "keys":  {"top": (86, 62, 20),  "bottom": (34, 24, 9),  "accent": (252, 206, 88),  "hue": 0.12},
    "pluck": {"top": (18, 78, 56),  "bottom": (8, 32, 24),  "accent": (72, 236, 152),  "hue": 0.41},
    "arp":   {"top": (20, 74, 64),  "bottom": (8, 30, 28),  "accent": (72, 236, 178),  "hue": 0.45},
    "fx":    {"top": (16, 72, 82),  "bottom": (8, 30, 36),  "accent": (64, 232, 224),  "hue": 0.49},
}


def _de_get(params: Dict[str, Any], de: Dict[str, Any], keys: Sequence[str], default: Any) -> Any:
    for k in keys:
        if k in params and params[k] is not None:
            return params[k]
    for k in keys:
        if k in de and de[k] is not None:
            return de[k]
    return default


def _pct_norm(raw: Any, default_pct: float) -> Tuple[float, float]:
    """Normalize a 0..1 or 0..100 value into (pct 0..100, norm 0..1)."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        v = default_pct
    if not math.isfinite(v):
        v = default_pct
    if 0.0 <= v <= 1.0:
        return (_clamp(v * 100.0, 0.0, 100.0), _clamp(v, 0.0, 1.0))
    return (_clamp(v, 0.0, 100.0), _clamp(v / 100.0, 0.0, 1.0))


def _hz_and_norm(raw: Any, default_hz: float, lo_hz: float = 80.0, hi_hz: float = 18000.0) -> Tuple[float, float]:
    try:
        v = float(raw)
    except (TypeError, ValueError):
        v = default_hz
    if not math.isfinite(v):
        v = default_hz
    if 0.0 <= v <= 1.0:
        hz = lo_hz * ((hi_hz / lo_hz) ** v)
        return (hz, _clamp(v, 0.0, 1.0))
    hz = _clamp(v, lo_hz, hi_hz)
    norm = math.log(hz / lo_hz) / math.log(hi_hz / lo_hz)
    return (hz, _clamp(norm, 0.0, 1.0))


def _fmt_hz(hz: float) -> str:
    if hz >= 1000.0:
        return f"{hz / 1000.0:.1f}kHz"
    return f"{int(round(hz))}Hz"


def _fmt_ms(ms: float) -> str:
    if ms >= 1000.0:
        return f"{ms / 1000.0:.2f}s"
    return f"{int(round(ms))}ms"


def _resolve_drum_editor_theme(de: Dict[str, Any]) -> Dict[str, Any]:
    row = de.get("row")
    pid = str(de.get("pad_id") or de.get("pad_label") or "").lower()
    if row == 2 or any(k in pid for k in ("hat", "click", "shaker", "tamb", "wood", "cowbell", "crash", "ride")):
        return {"top": (16, 76, 94), "bottom": (7, 28, 38), "accent": (64, 228, 255), "hot": (168, 246, 255), "cat": "PERC / HATS"}
    if row == 1 or any(k in pid for k in ("snare", "clap", "rim", "side", "snap")):
        return {"top": (92, 54, 18), "bottom": (34, 20, 8), "accent": (248, 168, 52), "hot": (255, 224, 148), "cat": "SNARE / CLAP"}
    return {"top": (118, 22, 34), "bottom": (44, 9, 14), "accent": (255, 84, 92), "hot": (255, 186, 178), "cat": "KICK / SUB"}


def _resolve_drum_editor_params(state: Dict[str, Any]) -> Tuple[int, List[Dict[str, Any]], Dict[str, float]]:
    """Resolve active Drum Pad Editor page (0|1|2), 8 formatted knob items, and DSP curve dict."""
    de = state.get("drum_editor") or {}
    params = de.get("params") if isinstance(de.get("params"), dict) else {}
    page = max(0, min(2, int(de.get("page") or 0)))

    # Page 0: TONE & ENV
    tune = _clamp(_de_get(params, de, ("tune", "pitch", "semitones"), 0.0), -24.0, 24.0)
    tune_norm = (tune + 24.0) / 48.0
    tune_txt = f"{tune:+.1f}st" if abs(tune - round(tune)) > 0.05 else f"{int(round(tune)):+d}st" if round(tune) != 0 else "0st"

    raw_dec = _de_get(params, de, ("decay", "decay_ms", "length"), 420.0)
    try:
        dec_f = float(raw_dec)
    except (TypeError, ValueError):
        dec_f = 420.0
    if 0.0 <= dec_f <= 1.0 and "decay_ms" not in params:
        decay_ms = 20.0 + dec_f * 1480.0
    elif dec_f <= 4.0 and "decay_ms" not in params:
        decay_ms = dec_f * 1000.0
    else:
        decay_ms = _clamp(dec_f, 20.0, 2500.0)
    decay_norm = _clamp((decay_ms - 20.0) / 1980.0, 0.0, 1.0)

    punch_pct, punch_n = _pct_norm(_de_get(params, de, ("punch", "attack", "transient"), 68.0), 68.0)
    filt_hz, filt_n = _hz_and_norm(_de_get(params, de, ("filter_freq", "filter", "cutoff", "freq"), 4200.0), 4200.0)
    res_pct, res_n = _pct_norm(_de_get(params, de, ("filter_res", "res", "reso", "q"), 28.0), 28.0)
    drive_pct, drive_n = _pct_norm(_de_get(params, de, ("drive", "sat", "saturation"), 35.0), 35.0)
    tone_pct, tone_n = _pct_norm(_de_get(params, de, ("tone", "bright", "brightness", "tilt"), 55.0), 55.0)
    lvl_pct, lvl_n = _pct_norm(_de_get(params, de, ("level", "gain", "vol", "volume"), 85.0), 85.0)

    # Page 1: DRUM BUSS & FX
    boom_pct, boom_n = _pct_norm(_de_get(params, de, ("boom", "sub", "sub_boom"), 38.0), 38.0)
    damp_pct, damp_n = _pct_norm(_de_get(params, de, ("damp", "damping", "hf_damp"), 24.0), 24.0)
    snap_pct, snap_n = _pct_norm(_de_get(params, de, ("snap", "crisp", "crunch", "transients"), 52.0), 52.0)
    penv_pct, penv_n = _pct_norm(_de_get(params, de, ("pitch_env", "p_env", "penv", "pitch_drop"), 45.0), 45.0)
    crush_pct, crush_n = _pct_norm(_de_get(params, de, ("crush", "bitcrush", "lofi"), 12.0), 12.0)
    rev_pct, rev_n = _pct_norm(_de_get(params, de, ("reverb", "rev", "reverb_send", "space"), 18.0), 18.0)
    dly_pct, dly_n = _pct_norm(_de_get(params, de, ("delay", "dly", "delay_send"), 10.0), 10.0)
    raw_pan = _de_get(params, de, ("pan",), 0.0)
    try:
        pan_f = float(raw_pan)
    except (TypeError, ValueError):
        pan_f = 0.0
    if abs(pan_f) > 1.0:
        pan_f = _clamp(pan_f / 50.0, -1.0, 1.0)
    else:
        pan_f = _clamp(pan_f, -1.0, 1.0)
    pan_n = (pan_f + 1.0) * 0.5
    pan_txt = "C" if abs(pan_f) < 0.03 else (f"R{int(round(pan_f * 50))}" if pan_f > 0 else f"L{int(round(abs(pan_f) * 50))}")

    # Page 2: MPE & HYPNOMIX
    raw_mx = _de_get(params, de, ("mpe_x", "bend_range", "pitch_bend"), 12.0)
    try:
        mx_f = float(raw_mx)
    except (TypeError, ValueError):
        mx_f = 12.0
    if 0.0 <= mx_f <= 1.0:
        mx_st = int(round(mx_f * 24.0))
        mx_n = _clamp(mx_f, 0.0, 1.0)
    else:
        mx_st = int(round(_clamp(mx_f, 0.0, 24.0)))
        mx_n = _clamp(mx_st / 24.0, 0.0, 1.0)
    my_pct, my_n = _pct_norm(_de_get(params, de, ("mpe_y", "slide_depth", "slide"), 72.0), 72.0)
    mz_pct, mz_n = _pct_norm(_de_get(params, de, ("mpe_z", "press_depth", "pressure", "buzz"), 65.0), 65.0)
    vel_pct, vel_n = _pct_norm(_de_get(params, de, ("vel_sens", "vel", "velocity"), 80.0), 80.0)
    raw_choke = _de_get(params, de, ("choke", "choke_group"), "OFF")
    if isinstance(raw_choke, bool):
        choke_txt = "GRP 1" if raw_choke else "OFF"
        choke_n = 0.5 if raw_choke else 0.0
    elif isinstance(raw_choke, (int, float)):
        ci = int(raw_choke)
        choke_txt = "OFF" if ci <= 0 else f"GRP {ci}"
        choke_n = _clamp(ci / 4.0, 0.0, 1.0)
    else:
        s_ch = str(raw_choke or "OFF").strip().upper()
        choke_txt = "OFF" if s_ch in ("", "NONE", "OFF", "0") else s_ch[:6]
        choke_n = 0.0 if choke_txt == "OFF" else 0.65
    wid_pct, wid_n = _pct_norm(_de_get(params, de, ("width", "stereo_width", "stereo"), 50.0), 50.0)
    mrp_pct, mrp_n = _pct_norm(_de_get(params, de, ("morph", "kit_morph", "entrancer"), 35.0), 35.0)

    pages = [
        [
            {"n": "TUNE",   "val": tune_txt,               "norm": tune_norm},
            {"n": "DECAY",  "val": _fmt_ms(decay_ms),      "norm": decay_norm},
            {"n": "PUNCH",  "val": f"{int(round(punch_pct))}%", "norm": punch_n},
            {"n": "FILTER", "val": _fmt_hz(filt_hz),       "norm": filt_n},
            {"n": "RES",    "val": f"{int(round(res_pct))}%",   "norm": res_n},
            {"n": "DRIVE",  "val": f"{int(round(drive_pct))}%", "norm": drive_n},
            {"n": "TONE",   "val": f"{int(round(tone_pct))}%",  "norm": tone_n},
            {"n": "LEVEL",  "val": f"{int(round(lvl_pct))}%",   "norm": lvl_n},
        ],
        [
            {"n": "BOOM",   "val": f"{int(round(boom_pct))}%",  "norm": boom_n},
            {"n": "DAMP",   "val": f"{int(round(damp_pct))}%",  "norm": damp_n},
            {"n": "SNAP",   "val": f"{int(round(snap_pct))}%",  "norm": snap_n},
            {"n": "P-ENV",  "val": f"{int(round(penv_pct))}%",  "norm": penv_n},
            {"n": "CRUSH",  "val": f"{int(round(crush_pct))}%", "norm": crush_n},
            {"n": "REVERB", "val": f"{int(round(rev_pct))}%",   "norm": rev_n},
            {"n": "DELAY",  "val": f"{int(round(dly_pct))}%",   "norm": dly_n},
            {"n": "PAN",    "val": pan_txt,                     "norm": pan_n},
        ],
        [
            {"n": "MPE X",  "val": f"±{mx_st}st",               "norm": mx_n},
            {"n": "MPE Y",  "val": f"{int(round(my_pct))}%",    "norm": my_n},
            {"n": "MPE Z",  "val": f"{int(round(mz_pct))}%",    "norm": mz_n},
            {"n": "VEL",    "val": f"{int(round(vel_pct))}%",   "norm": vel_n},
            {"n": "CHOKE",  "val": choke_txt,                   "norm": choke_n},
            {"n": "WIDTH",  "val": f"{int(round(wid_pct))}%",   "norm": wid_n},
            {"n": "MORPH",  "val": f"{int(round(mrp_pct))}%",   "norm": mrp_n},
            {"n": "RESET",  "val": "TAP/HLD",                   "norm": 0.0},
        ],
    ]
    dsp = {
        "tune": tune, "decay_ms": decay_ms, "decay_n": decay_norm, "punch_n": punch_n,
        "filt_hz": filt_hz, "filt_n": filt_n, "res_n": res_n, "drive_n": drive_n,
        "tone_n": tone_n, "lvl_n": lvl_n, "boom_n": boom_n, "damp_n": damp_n,
        "snap_n": snap_n, "penv_n": penv_n, "crush_n": crush_n, "rev_n": rev_n,
        "dly_n": dly_n, "pan": pan_f, "mx_n": mx_n, "mx_st": float(mx_st),
        "my_n": my_n, "mz_n": mz_n, "morph_n": mrp_n, "width_n": wid_n,
    }
    return page, pages[page], dsp


def _resolve_looper_live_source(state: Dict[str, Any]) -> Tuple[str, Tuple[int, int, int]]:
    """Resolve the active Looper header Live Instrument / Source badge & colorway."""
    looper = state.get("looper") or {}
    synth = state.get("synth") or {}
    mpe = state.get("mpe") or {}
    dr = state.get("drummer") or {}
    de = state.get("drum_editor") or {}
    opts = state.get("options") or {}
    raw = str(
        looper.get("live_source")
        or looper.get("active_source")
        or looper.get("input_source")
        or looper.get("input")
        or opts.get("looper_input")
        or "synth"
    ).lower().strip()

    if any(k in raw for k in ("drum", "kit", "perc")):
        kit = str(looper.get("drum_kit") or de.get("kit") or dr.get("kit") or state.get("drum_kit") or "Modern Club")
        return (f"DRUMS · {kit[:18]}", (255, 84, 92))
    if raw in ("in1", "in 1", "input1", "input_1", "1", "mic1", "line1"):
        return ("IN 1 · LIVE AUDIO", (58, 228, 122))
    if raw in ("in2", "in 2", "input2", "input_2", "2", "mic2", "line2"):
        return ("IN 2 · LIVE AUDIO", (248, 168, 52))
    if any(k in raw for k in ("1+2", "1-2", "1_2", "12", "stereo", "st ", "st_")):
        return ("ST 1+2 · STEREO IN", (64, 232, 224))
    if raw in ("all", "daw_bus", "master"):
        return ("ALL · DAW MIX BUS", (88, 182, 255))
    # Default / synth: SYNTH · Sub 808 Glide [A Min]
    patch = str(synth.get("patch_name") or synth.get("patch") or synth.get("preset") or looper.get("synth_patch") or "Sub 808 Glide")
    root = str(synth.get("scale_root") or mpe.get("scale_root") or "A")
    scale = str(synth.get("scale_name") or mpe.get("scale_name") or "Minor")[:3]
    return (f"SYNTH · {patch[:15]} [{root} {scale}]", (188, 132, 255))


def _resolve_looper_slot_badge(slot: Dict[str, Any], looper: Dict[str, Any]) -> Tuple[str, Tuple[int, int, int]]:
    """Resolve per-slot colored source micro-badge (DRM | SYN | IN1 | IN2 | ST | ALL)."""
    raw = str(slot.get("source") or slot.get("input_source") or looper.get("input_source") or "synth").lower().strip()
    if any(k in raw for k in ("drum", "kit", "drm")):
        return ("DRM", (255, 84, 92))
    if raw in ("in1", "in 1", "input1", "input_1", "1"):
        return ("IN1", (58, 228, 122))
    if raw in ("in2", "in 2", "input2", "input_2", "2"):
        return ("IN2", (248, 168, 52))
    if any(k in raw for k in ("1+2", "1-2", "1_2", "12", "stereo", "st")):
        return ("ST", (64, 232, 224))
    if raw in ("all", "daw_bus", "master", "bus"):
        return ("ALL", (88, 182, 255))
    return ("SYN", (188, 132, 255))


def _resolve_synth_category_style(synth: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    cat_raw = str(synth.get("category") or synth.get("cat") or "bass").strip()
    cat_key = cat_raw.lower()
    for k, th in SYNTH_CATEGORY_THEMES.items():
        if k in cat_key:
            return (cat_raw.upper()[:10], th)
    return (cat_raw.upper()[:10] or "SYNTH", SYNTH_CATEGORY_THEMES["pad"])


def _resolve_mpe_synth_params(state: Dict[str, Any]) -> Tuple[int, List[Dict[str, Any]], Dict[str, float]]:
    """Resolve MPE Synth active page & 8 params for the top strip and LCD micro-knobs."""
    synth = state.get("synth") or {}
    mp = state.get("mpe") or {}
    editor_open = bool(synth.get("editor_open"))
    page = max(0, min(2, int(synth.get("page") if synth.get("page") is not None else (state.get("bank") or 0)))) if editor_open else 0
    raw_params = synth.get("params")

    # If caller supplies explicit list of {n, v, min, max, unit}, read directly
    if isinstance(raw_params, list) and len(raw_params) > 0:
        off = page * 8
        out = []
        for i in range(8):
            p = raw_params[off + i] if (off + i) < len(raw_params) else None
            if p and isinstance(p, dict):
                out.append({"n": str(p.get("n") or p.get("label") or f"P{i + 1}")[:8].upper(), "val": _format_param_value(p)[:8], "norm": _param_norm(p)})
            else:
                out.append({"n": "---", "val": "", "norm": 0.0})
        return page, out, {"cutoff_hz": 2400.0, "cutoff_n": 0.62, "res_n": 0.34, "drive_n": 0.3, "sub_n": 0.65, "fm_n": 0.24}

    sp = raw_params if isinstance(raw_params, dict) else {}
    cut_hz, cut_n = _hz_and_norm(_de_get(sp, synth, ("cutoff", "filter_freq", "filter"), 2400.0), 2400.0, 40.0, 18000.0)
    res_pct, res_n = _pct_norm(_de_get(sp, synth, ("res", "filter_res", "reso", "q"), 32.0), 32.0)
    det_pct, det_n = _pct_norm(_de_get(sp, synth, ("detune", "unison_detune"), 18.0), 18.0)
    sub_pct, sub_n = _pct_norm(_de_get(sp, synth, ("sub", "sub_level", "sub_osc"), 65.0), 65.0)
    fm_pct, fm_n = _pct_norm(_de_get(sp, synth, ("fm", "fm_amt", "fm_depth"), 24.0), 24.0)

    raw_atk = _de_get(sp, synth, ("attack", "amp_attack", "env_attack"), 12.0)
    try:
        atk_f = float(raw_atk)
    except (TypeError, ValueError):
        atk_f = 12.0
    atk_ms = (2.0 + atk_f * 998.0) if (0.0 <= atk_f <= 1.0 and "attack_ms" not in sp) else _clamp(atk_f, 1.0, 3000.0)
    atk_n = _clamp(atk_ms / 1000.0, 0.0, 1.0)

    raw_rel = _de_get(sp, synth, ("release", "amp_release", "env_release"), 320.0)
    try:
        rel_f = float(raw_rel)
    except (TypeError, ValueError):
        rel_f = 320.0
    rel_ms = (15.0 + rel_f * 2485.0) if (0.0 <= rel_f <= 1.0 and "release_ms" not in sp) else _clamp(rel_f, 10.0, 5000.0)
    rel_n = _clamp(rel_ms / 2500.0, 0.0, 1.0)
    lvl_pct, lvl_n = _pct_norm(_de_get(sp, synth, ("level", "gain", "volume"), 85.0), 85.0)

    # Page 1: Filter Env & FX
    fenv_pct, fenv_n = _pct_norm(_de_get(sp, synth, ("filter_env", "f_env"), 48.0), 48.0)
    fdec_pct, fdec_n = _pct_norm(_de_get(sp, synth, ("filter_decay", "f_decay"), 42.0), 42.0)
    drv_pct, drv_n = _pct_norm(_de_get(sp, synth, ("drive", "sat"), 28.0), 28.0)
    cho_pct, cho_n = _pct_norm(_de_get(sp, synth, ("chorus", "unison"), 34.0), 34.0)
    dly_pct, dly_n = _pct_norm(_de_get(sp, synth, ("delay", "delay_mix"), 22.0), 22.0)
    rev_pct, rev_n = _pct_norm(_de_get(sp, synth, ("reverb", "reverb_mix"), 30.0), 30.0)
    lfo_rt = _clamp(_de_get(sp, synth, ("lfo_rate", "lfo_hz"), 2.4), 0.1, 20.0)
    lfo_dp_pct, lfo_dp_n = _pct_norm(_de_get(sp, synth, ("lfo_depth", "lfo_amt"), 25.0), 25.0)

    # Page 2: MPE Expression & Performance
    glide_ms = _clamp(_de_get(sp, synth, ("glide", "portamento"), 35.0), 0.0, 500.0)
    pb_rng = int(_de_get(sp, mp, ("pitch_bend_range",), 48))
    slide_t = str(_de_get(sp, synth, ("slide_target", "mpe_y_dest"), "FILTER"))[:6].upper()
    press_t = str(_de_get(sp, synth, ("press_target", "mpe_z_dest"), "DRIVE"))[:6].upper()
    voices = int(_de_get(sp, synth, ("voices", "polyphony"), 8))
    wid_pct, wid_n = _pct_norm(_de_get(sp, synth, ("width", "stereo"), 60.0), 60.0)
    root = str(synth.get("scale_root") or mp.get("scale_root") or "A")
    scale = str(synth.get("scale_name") or mp.get("scale_name") or "Minor")[:5]

    pages = [
        [
            {"n": "CUTOFF",  "val": _fmt_hz(cut_hz),              "norm": cut_n},
            {"n": "RES",     "val": f"{int(round(res_pct))}%",    "norm": res_n},
            {"n": "DETUNE",  "val": f"{int(round(det_pct))}%",    "norm": det_n},
            {"n": "SUB",     "val": f"{int(round(sub_pct))}%",    "norm": sub_n},
            {"n": "FM",      "val": f"{int(round(fm_pct))}%",     "norm": fm_n},
            {"n": "ATTACK",  "val": _fmt_ms(atk_ms),              "norm": atk_n},
            {"n": "RELEASE", "val": _fmt_ms(rel_ms),              "norm": rel_n},
            {"n": "LEVEL",   "val": f"{int(round(lvl_pct))}%",    "norm": lvl_n},
        ],
        [
            {"n": "F-ENV",   "val": f"{int(round(fenv_pct))}%",   "norm": fenv_n},
            {"n": "F-DEC",   "val": f"{int(round(fdec_pct))}%",   "norm": fdec_n},
            {"n": "DRIVE",   "val": f"{int(round(drv_pct))}%",    "norm": drv_n},
            {"n": "CHORUS",  "val": f"{int(round(cho_pct))}%",    "norm": cho_n},
            {"n": "DELAY",   "val": f"{int(round(dly_pct))}%",    "norm": dly_n},
            {"n": "REVERB",  "val": f"{int(round(rev_pct))}%",    "norm": rev_n},
            {"n": "LFO RT",  "val": f"{lfo_rt:.1f}Hz",            "norm": _clamp(lfo_rt / 20.0, 0.0, 1.0)},
            {"n": "LFO DP",  "val": f"{int(round(lfo_dp_pct))}%", "norm": lfo_dp_n},
        ],
        [
            {"n": "GLIDE",   "val": _fmt_ms(glide_ms),            "norm": _clamp(glide_ms / 500.0, 0.0, 1.0)},
            {"n": "PB RNG",  "val": f"±{pb_rng}",                 "norm": _clamp(pb_rng / 48.0, 0.0, 1.0)},
            {"n": "SLIDE→",  "val": slide_t,                      "norm": 0.65},
            {"n": "PRESS→",  "val": press_t,                      "norm": 0.65},
            {"n": "POLY",    "val": f"{voices}v",                 "norm": _clamp(voices / 16.0, 0.0, 1.0)},
            {"n": "WIDTH",   "val": f"{int(round(wid_pct))}%",    "norm": wid_n},
            {"n": "ROOT",    "val": root,                         "norm": 0.5},
            {"n": "SCALE",   "val": scale,                        "norm": 0.5},
        ],
    ]
    return page, pages[page], {"cutoff_hz": cut_hz, "cutoff_n": cut_n, "res_n": res_n, "drive_n": drv_n, "sub_n": sub_n, "fm_n": fm_n}


def _make_anodized_backdrop(top_rgb: Tuple[int, int, int], bot_rgb: Tuple[int, int, int], bypassed: bool = False) -> np.ndarray:
    """Fast vectorized brushed-anodized aluminum faceplate gradient (160, 960, 3)."""
    t = np.linspace(0.0, 1.0, DISPLAY_HEIGHT, dtype=np.float32)[:, None, None]
    top = np.array(top_rgb, dtype=np.float32)[None, None, :]
    bot = np.array(bot_rgb, dtype=np.float32)[None, None, :]
    if bypassed:
        top = top * 0.35 + 18.0
        bot = bot * 0.35 + 10.0
    grad = top * (1.0 - t) + bot * t
    rows = np.arange(DISPLAY_HEIGHT, dtype=np.float32)
    brushed = (np.sin(rows * 1.9) * 3.0 + np.cos(rows * 5.3) * 1.8)[:, None, None]
    x = np.linspace(-1.0, 1.0, DISPLAY_WIDTH, dtype=np.float32)[None, :, None]
    spot = (1.0 - 0.24 * (x * x))
    img = np.clip((grad + brushed) * spot, 0, 255).astype(np.uint8)
    return img


class PushPedalboardRenderer:
    """Renders 960x160 RGB stompbox cards, full editors, options overlay & rainbow visualizers."""

    def __init__(self) -> None:
        self._font_lg = _load_font(15)
        self._font_md = _load_font(12)
        self._font_sm = _load_font(10)
        self._font_xs = _load_font(9)
        self._font_xxs = _load_font(8)
        self._font_xl = _load_font(20)

    def _text(
        self,
        draw: ImageDraw.ImageDraw,
        x: float,
        y: float,
        txt: str,
        fill: Tuple[int, ...],
        font: ImageFont.ImageFont,
        align: str = "left",
    ) -> None:
        if align != "left":
            try:
                w = float(draw.textlength(txt, font=font))
            except Exception:
                bb = draw.textbbox((0, 0), txt, font=font)
                w = float(bb[2] - bb[0])
            if align == "right":
                x = x - w
            elif align == "center":
                x = x - w * 0.5
        draw.text((int(round(x)), int(round(y))), txt, fill=fill, font=font)

    def _resolve_top_encoder_strip(self, state: Dict[str, Any]) -> List[Tuple[str, str, Tuple[int, int, int]]]:
        """Resolve 8 (name, value, accent_rgb) labels aligned 1:1 under Push 3's 8 physical knobs."""
        pb = state.get("pedalboard") or {}
        opts = state.get("options") or {}
        if pb.get("options_open") or opts.get("options_open"):
            return [(it["name"], it["short"], it["accent"]) for it in _resolve_options_items(state)]

        de = state.get("drum_editor") or {}
        if de.get("active"):
            th = _resolve_drum_editor_theme(de)
            _, items, _ = _resolve_drum_editor_params(state)
            acc = th["accent"]
            return [(it["n"], it["val"][:8], acc) for it in items]

        mode = str(state.get("mode") or "pedalboard").lower()
        bank = int(state.get("bank") or 0)
        if mode == "visualizer":
            cfg = _resolve_visualizer_cfg(state)
            hue_deg = int(round(cfg["hue_shift"] * 360.0)) % 360
            return [
                ("STYLE", cfg["style"].upper()[:8], (255, 84, 108)),
                ("GAIN", f"{int(round(cfg['gain'] * 100))}%", (255, 158, 64)),
                ("DECAY", f"{int(round(cfg['decay'] * 100))}%", (252, 224, 72)),
                ("HUE", f"{hue_deg}°", (77, 255, 136)),
                ("SAT", f"{int(round(cfg['sat'] * 100))}%", (64, 228, 255)),
                ("SPEED", f"{cfg['speed']:.1f}x", (92, 156, 255)),
                ("BRIGHT", f"{int(round(cfg['bright'] * 100))}%", (178, 112, 255)),
                ("MIRROR", "ON" if cfg["mirror"] else "OFF", (255, 92, 212)),
            ]
        if mode == "dj":
            dj = state.get("dj") or {}
            a = dj.get("A") or {}
            b = dj.get("B") or {}
            return [
                ("A LOW", f"{int(round(float(a.get('eqLow', 0.5)) * 100))}%", (74, 218, 242)),
                ("A MID", f"{int(round(float(a.get('eqMid', 0.5)) * 100))}%", (74, 218, 242)),
                ("A HIGH", f"{int(round(float(a.get('eqHigh', 0.5)) * 100))}%", (74, 218, 242)),
                ("A FILT", f"{int(round(float(a.get('filter', 0.5)) * 100))}%", (74, 218, 242)),
                ("B LOW", f"{int(round(float(b.get('eqLow', 0.5)) * 100))}%", (236, 108, 216)),
                ("B MID", f"{int(round(float(b.get('eqMid', 0.5)) * 100))}%", (236, 108, 216)),
                ("B HIGH", f"{int(round(float(b.get('eqHigh', 0.5)) * 100))}%", (236, 108, 216)),
                ("B FILT", f"{int(round(float(b.get('filter', 0.5)) * 100))}%", (236, 108, 216)),
            ]
        if mode == "looper":
            slots = (state.get("looper") or {}).get("slots") or []
            return [
                (f"L{i + 1} LVL", f"{int(round(float((slots[i] if i < len(slots) else {}).get('level', 0.85)) * 100))}%", (88, 212, 246))
                for i in range(8)
            ]
        if mode == "morph":
            m = state.get("morph") or {}
            return [
                ("FILTER X", f"{int(round((float(m.get('x', 0.5)) * 2 - 1) * 100)):+d}%", (84, 212, 248)),
                ("WASH Y", f"{int(round(float(m.get('y', 0.25)) * 100))}%", (188, 132, 255)),
                ("PRESS Z", f"{int(round(float(m.get('z', 0.0)) * 100))}%", P31_CORE),
                ("LATCH", "ON" if m.get("latch") else "OFF", (252, 206, 88)),
                ("---", "", (76, 84, 100)), ("---", "", (76, 84, 100)), ("---", "", (76, 84, 100)), ("---", "", (76, 84, 100)),
            ]
        if mode == "review":
            rv = state.get("review") or {}
            tot = max(1, len(rv.get("findings") or []))
            return [
                ("AMOUNT", f"{int(rv.get('amount', 75))}%", (88, 182, 255)),
                ("FINDING", f"{int(rv.get('index', 0)) + 1}/{tot}", (88, 182, 255)),
                ("A/B", "BYP" if rv.get("ab_bypass") else "ON", (252, 206, 88)),
                ("---", "", (76, 84, 100)), ("---", "", (76, 84, 100)), ("---", "", (76, 84, 100)), ("---", "", (76, 84, 100)), ("---", "", (76, 84, 100)),
            ]
        if mode == "drummer":
            dr = state.get("drummer") or {}
            return [
                ("SWING", f"{int(round(float(dr.get('swing', 18))))}%", (248, 168, 52)),
                ("HUMANIZE", f"{int(round(float(dr.get('humanize', 24))))}%", (248, 168, 52)),
                ("GRV LOCK", f"{int(round(float(dr.get('groove_lock', 65))))}%", (248, 168, 52)),
                ("VELOCITY", f"{int(dr.get('velocity', 108))}", (248, 168, 52)),
                ("KICK PCH", f"{int(round(float(dr.get('kick_punch', 72))))}%", (248, 168, 52)),
                ("HAT GRV", f"{int(round(float(dr.get('hat_groove', 58))))}%", (248, 168, 52)),
                ("KIT DRV", f"{int(round(float(dr.get('kit_drive', 32))))}%", (248, 168, 52)),
                ("REPEAT", str(dr.get("repeat_div", "1/16")), (248, 168, 52)),
            ]
        if mode in ("mixer", "session"):
            trs = list(state.get("tracks") or [])
            return [
                (str((trs[i] if i < len(trs) else {}).get("name", f"TR {i + 1}"))[:8].upper(), f"{float((trs[i] if i < len(trs) else {}).get('vol_db', -6)):.0f}dB", (88, 182, 255))
                for i in range(8)
            ]
        if mode == "mpe":
            synth = state.get("synth") or {}
            _, cat_th = _resolve_synth_category_style(synth)
            _, items, _ = _resolve_mpe_synth_params(state)
            acc = cat_th["accent"]
            return [(it["n"], it["val"][:8], acc) for it in items]
        device = _resolve_active_device(state)
        cat = "modular" if mode == "modular" else classify_stompbox_category(device)
        acc = STOMPBOX_THEMES.get(cat, STOMPBOX_THEMES["eq"])["accent"]
        params = list(device.get("params") or [])
        off = bank * 8
        out = []
        for i in range(8):
            p = params[off + i] if (off + i) < len(params) else None
            if not p:
                out.append(("---", "", (76, 84, 100)))
            else:
                out.append((str(p.get("n") or p.get("label") or f"P{i + 1}")[:9].upper(), _format_param_value(p)[:8], acc))
        return out

    def _overlay_top_encoder_strip(
        self,
        rgb: np.ndarray,
        state: Dict[str, Any],
        *,
        native_body: bool = False,
    ) -> np.ndarray:
        """Composite permanent 19px top strip + optional hardware Options Menu Overlay."""
        strip_h = 19
        if native_body:
            canvas = Image.fromarray(rgb, mode="RGB")
        else:
            body_img = Image.fromarray(rgb, mode="RGB").resize((DISPLAY_WIDTH, DISPLAY_HEIGHT - strip_h), Image.Resampling.BILINEAR)
            canvas = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (7, 9, 14))
            canvas.paste(body_img, (0, strip_h))

        # Translucent Push 3 Hardware Options Menu Overlay (below 19px top strip)
        pb = state.get("pedalboard") or {}
        opts = state.get("options") or {}
        if pb.get("options_open") or opts.get("options_open"):
            canvas = self._composite_options_overlay(canvas, state)

        draw = ImageDraw.Draw(canvas)
        draw.rectangle([0, 0, DISPLAY_WIDTH - 1, strip_h - 1], fill=(7, 9, 14))
        draw.line([0, strip_h - 1, DISPLAY_WIDTH, strip_h - 1], fill=(56, 64, 78), width=1)
        items = self._resolve_top_encoder_strip(state)
        touched = list(state.get("touched_encoders") or [False] * 8)
        for i in range(8):
            x0 = i * 120
            name, val, acc = items[i]
            is_t = bool(touched[i]) if i < len(touched) else False
            if is_t:
                draw.rectangle([x0 + 1, 0, x0 + 118, strip_h - 2], fill=acc)
            else:
                draw.rectangle([x0 + 2, 0, x0 + 117, 2], fill=acc)
            if i > 0:
                draw.line([x0, 2, x0, strip_h - 2], fill=(44, 50, 62), width=1)
            fg = (7, 9, 14) if is_t else (242, 246, 252)
            vfg = (7, 9, 14) if is_t else acc
            self._text(draw, x0 + 6, 4, name, fg, self._font_xs, align="left")
            if val:
                self._text(draw, x0 + 114, 4, str(val)[:8], vfg, self._font_xs, align="right")
        return np.asarray(canvas, dtype=np.uint8)

    def render(self, state: Dict[str, Any]) -> np.ndarray:
        """Render the current Push 3 LCD state into a (160, 960, 3) uint8 RGB array."""
        if not _HAS_PIL or Image is None or ImageDraw is None:
            return _make_anodized_backdrop((20, 32, 46), (10, 14, 22))
        de = state.get("drum_editor") or {}
        if de.get("active"):
            rgb = self._render_drum_editor(state)
            return self._overlay_top_encoder_strip(rgb, state, native_body=True)

        mode = str(state.get("mode") or "pedalboard").lower()
        pb = state.get("pedalboard") or {}
        pb_view = str(pb.get("view") or "single").lower().strip()
        if mode == "visualizer":
            rgb = self._render_visualizer(state)
        elif mode == "looper":
            rgb = self._render_looper(state)
        elif mode == "dj":
            rgb = self._render_dj(state)
        elif mode == "morph":
            rgb = self._render_morph(state)
        elif mode == "review":
            rgb = self._render_review(state)
        elif mode == "drummer":
            rgb = self._render_drummer(state)
        elif mode == "mixer":
            rgb = self._render_mixer(state)
        elif mode == "session":
            rgb = self._render_session(state)
        elif mode == "mpe":
            rgb = self._render_mpe(state)
        elif mode == "modular":
            if pb_view in ("closeup", "close-up", "close_up"):
                rgb = self._render_pedalboard_closeup(state, force_category="modular")
            else:
                rgb = self._render_pedalboard(state, force_category="modular")
        else:
            if pb_view == "board":
                rgb = self._render_pedalboard_board(state)
            elif pb_view in ("closeup", "close-up", "close_up"):
                rgb = self._render_pedalboard_closeup(state)
            else:
                rgb = self._render_pedalboard(state)
        return self._overlay_top_encoder_strip(rgb, state)

    def render_png(self, state: Dict[str, Any]) -> bytes:
        rgb = self.render(state)
        if _HAS_PIL and Image is not None:
            buf = io.BytesIO()
            Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
            return buf.getvalue()
        h, w = int(rgb.shape[0]), int(rgb.shape[1])
        raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))

        def _chunk(tag: bytes, payload: bytes) -> bytes:
            crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
            return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

        ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw, level=1)) + _chunk(b"IEND", b"")

    # ── Reusable Vivid Audio-Reactive Pocket Mini Visualizers ────────────────

    def _draw_mini_rainbow_fft(
        self,
        draw: ImageDraw.ImageDraw,
        rect: Tuple[int, int, int, int],
        state: Dict[str, Any],
        *,
        bars: int = 18,
        hue_offset: float = 0.0,
        muted: bool = False,
        label: Optional[str] = None,
    ) -> None:
        x0, y0, x1, y1 = rect
        if x1 - x0 < 20 or y1 - y0 < 8:
            return
        draw.rounded_rectangle([x0, y0, x1, y1], radius=3, fill=(7, 9, 15), outline=(42, 52, 68), width=1)
        bands = _extract_bands(state, count=bars, gain=1.05, speed=1.0)
        lbl_pad = (len(label) * 6 + 6) if label else 0
        inner_x0 = x0 + 3 + lbl_pad
        inner_w = max(8, (x1 - x0) - 6 - lbl_pad)
        inner_y0 = y0 + 2
        inner_y1 = y1 - 2
        inner_h = max(4, inner_y1 - inner_y0)
        step = inner_w / max(1, bars)
        bar_w = max(2, int(step) - 1)
        if label:
            self._text(draw, x0 + 4, (y0 + y1) * 0.5 - 4, label, (196, 214, 238), self._font_xxs)
        for i in range(bars):
            bx = int(round(inner_x0 + i * step))
            v = bands[i] * (0.42 if muted else 1.0)
            bh = max(2, int(round(v * inner_h)))
            col = (94, 108, 128) if muted else _hsv_to_rgb((i / max(1, bars) + hue_offset) % 1.0, 0.92, 0.96)
            dim = tuple(int(c * 0.42) for c in col)
            by = inner_y1 - bh
            draw.rectangle([bx, by, bx + bar_w, inner_y1], fill=dim)
            top_h = max(2, bh // 2)
            draw.rectangle([bx, by, bx + bar_w, min(inner_y1, by + top_h)], fill=col)
            # Crisp white peak-hold tick
            pk_y = max(inner_y0, by - 2)
            draw.rectangle([bx, pk_y, bx + bar_w, pk_y + 1], fill=(246, 250, 255) if not muted else (150, 162, 178))

    def _draw_mini_waveform(
        self,
        draw: ImageDraw.ImageDraw,
        rect: Tuple[int, int, int, int],
        color: Tuple[int, int, int],
        phase: float,
        *,
        playing: bool = True,
        seed: float = 0.0,
    ) -> None:
        x0, y0, x1, y1 = rect
        if x1 - x0 < 16 or y1 - y0 < 8:
            return
        draw.rounded_rectangle([x0, y0, x1, y1], radius=3, fill=(8, 10, 16), outline=tuple(int(c * 0.5) for c in color), width=1)
        mid_y = (y0 + y1) * 0.5
        amp = (y1 - y0 - 4) * 0.46
        dim = tuple(int(c * 0.45) for c in color)
        hot = tuple(min(255, int(c * 0.7 + 90)) for c in color)
        w = max(6, (x1 - x0) - 6)
        p = phase * (2.4 if playing else 0.15) + seed
        for i in range(0, w, 3):
            u = i / max(1, w)
            env = 0.35 + 0.65 * abs(math.sin(u * 14.0 + p)) * (0.65 + 0.35 * math.cos(u * 31.0 - p * 1.4))
            h = max(1.5, env * amp)
            px = x0 + 3 + i
            draw.line([px, mid_y - h, px, mid_y + h], fill=color if env > 0.55 else dim, width=2)
        # Glowing center playhead needle
        head_x = (x0 + x1) // 2
        draw.line([head_x, y0 + 2, head_x, y1 - 2], fill=hot, width=1)

    def _draw_mini_sat(
        self,
        draw: ImageDraw.ImageDraw,
        rect: Tuple[int, int, int, int],
        device: Dict[str, Any],
        state: Dict[str, Any],
        accent: Tuple[int, int, int],
    ) -> None:
        x0, y0, x1, y1 = rect
        draw.rectangle([x0, y0, x1, y1], fill=(16, 7, 10), outline=(108, 34, 46))
        params = device.get("params") or []
        drv = _find_param(params, ("drive", "sat", "gain", "fuzz", "dist"), 0.6, fallback_idx=0, as_norm=True)
        warm = _find_param(params, ("warm", "bias", "tube", "tone", "even"), 0.45, fallback_idx=1, as_norm=True)
        mid_x = x0 + int((x1 - x0) * 0.52)
        # Left mini tanh transfer curve
        cx0, cy0, cx1, cy1 = x0 + 4, y0 + 4, mid_x - 4, y1 - 4
        mid_cx = (cx0 + cx1) * 0.5
        mid_cy = (cy0 + cy1) * 0.5
        draw.line([cx0, mid_cy, cx1, mid_cy], fill=(56, 22, 28), width=1)
        draw.line([mid_cx, cy0, mid_cx, cy1], fill=(56, 22, 28), width=1)
        draw.line([cx0, cy1, cx1, cy0], fill=(72, 32, 38), width=1)
        k = 1.0 + drv * 6.5
        bias = warm * 0.25
        norm_div = max(0.25, math.tanh(k))
        pts = []
        w = max(8, cx1 - cx0)
        h2 = (cy1 - cy0) * 0.46
        for i in range(0, int(w) + 1, 3):
            ux = (i / w) * 2.0 - 1.0
            yv = (math.tanh(k * (ux + bias)) - math.tanh(k * bias)) / norm_div
            pts.append((cx0 + i, mid_cy - _clamp(yv, -1.0, 1.0) * h2))
        if len(pts) >= 2:
            draw.line(pts, fill=accent, width=2)
        # Right 6 mini harmonic bars H1..H6
        hx0, hx1 = mid_x + 4, x1 - 4
        bw = max(3, (hx1 - hx0 - 10) // 6)
        phase = float(state.get("phase") or 0.0)
        for hi in range(6):
            is_even = (hi % 2 == 1)
            if hi == 0:
                mag = 0.92
            elif is_even:
                mag = _clamp(0.12 + warm * 0.72 / (hi * 0.72), 0.08, 0.9)
            else:
                mag = _clamp(0.16 + drv * 0.82 / (hi * 0.65), 0.1, 0.95)
            mag = _clamp(mag + 0.06 * math.sin(phase * 3.0 + hi), 0.06, 1.0)
            bx = hx0 + hi * (bw + 2)
            bh = int(round((y1 - y0 - 12) * mag))
            col = (252, 186, 66) if is_even else (255, 86, 86)
            draw.rectangle([bx, y1 - 4 - bh, bx + bw, y1 - 4], fill=col)
            draw.rectangle([bx, y1 - 5 - bh, bx + bw, y1 - 4 - bh], fill=(255, 240, 236))
        self._text(draw, x0 + 5, y0 + 2, "TUBE DRIVE", (255, 168, 152), self._font_xxs)

    def _draw_mini_space(
        self,
        draw: ImageDraw.ImageDraw,
        rect: Tuple[int, int, int, int],
        device: Dict[str, Any],
        state: Dict[str, Any],
        accent: Tuple[int, int, int],
    ) -> None:
        x0, y0, x1, y1 = rect
        draw.rectangle([x0, y0, x1, y1], fill=(6, 18, 16), outline=(28, 96, 82))
        params = device.get("params") or []
        decay = _find_param(params, ("decay", "time", "size", "room"), 0.55, fallback_idx=0, as_norm=True)
        fb = _find_param(params, ("feed", "fb", "damp", "wet", "mix"), 0.5, fallback_idx=1, as_norm=True)
        mid_y = (y0 + y1) * 0.5
        draw.line([x0 + 2, mid_y, x1 - 2, mid_y], fill=(22, 68, 58), width=1)
        w = max(12, x1 - x0 - 8)
        amp = (y1 - y0 - 8) * 0.44
        tau = 0.22 + decay * 0.68
        top_pts = []
        bot_pts = []
        for i in range(0, w + 1, 4):
            u = i / w
            env = math.exp(-u / tau)
            top_pts.append((x0 + 4 + i, mid_y - env * amp))
            bot_pts.append((x0 + 4 + i, mid_y + env * amp))
        if len(top_pts) >= 2:
            draw.line(top_pts, fill=accent, width=2)
            draw.line(bot_pts, fill=tuple(int(c * 0.7) for c in accent), width=1)
        # Stereo echo tap stems
        for ti in range(7):
            tu = (ti + 0.4) / 7.2
            tx = int(round(x0 + 6 + tu * (w - 8)))
            th = max(2, int(round(((0.55 + fb * 0.38) ** ti) * amp)))
            if ti % 2 == 0:
                draw.line([tx, mid_y, tx, mid_y - th], fill=(168, 255, 224), width=2)
            else:
                draw.line([tx, mid_y, tx, mid_y + th], fill=(92, 232, 255), width=2)
        self._text(draw, x0 + 5, y0 + 2, "SPACE / TAPS", (152, 248, 214), self._font_xxs)

    # ── 1. Guitar Pedalboard Stompbox Card Renderer ──────────────────────────

    def _render_pedalboard(
        self,
        state: Dict[str, Any],
        *,
        force_category: Optional[str] = None,
    ) -> np.ndarray:
        device = _resolve_active_device(state)
        category = force_category or classify_stompbox_category(device)
        theme = STOMPBOX_THEMES.get(category, STOMPBOX_THEMES["eq"])
        bypassed = (device.get("on") is False)
        arr = _make_anodized_backdrop(theme["top"], theme["bottom"], bypassed=bypassed)
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)

        accent = theme["accent"] if not bypassed else (110, 116, 126)
        led_rgb = theme["led"] if not bypassed else (44, 48, 54)

        # Brushed aluminum chassis bezel & 4 corner stompbox screws
        draw.rectangle([2, 2, DISPLAY_WIDTH - 3, DISPLAY_HEIGHT - 3], outline=(255, 255, 255) if not bypassed else (72, 76, 84), width=1)
        draw.rectangle([4, 4, DISPLAY_WIDTH - 5, DISPLAY_HEIGHT - 5], outline=accent, width=1)
        for sx, sy in ((12, 12), (DISPLAY_WIDTH - 13, 12), (12, DISPLAY_HEIGHT - 13), (DISPLAY_WIDTH - 13, DISPLAY_HEIGHT - 13)):
            draw.ellipse([sx - 4, sy - 4, sx + 4, sy + 4], fill=(38, 42, 48), outline=(145, 152, 162))
            draw.line([sx - 2, sy - 2, sx + 2, sy + 2], fill=(16, 18, 22), width=1)

        # Top header bar (y=8..54)
        draw.rectangle([18, 8, DISPLAY_WIDTH - 19, 54], fill=(10, 12, 16), outline=(56, 62, 72), width=1)

        # Glowing Stompbox Bypass Footswitch LED (left side x=28..64)
        fx, fy = 42, 31
        if not bypassed:
            for rad, alpha in ((16, 0.25), (12, 0.45), (9, 0.72)):
                c = tuple(int(v * alpha) for v in led_rgb)
                draw.ellipse([fx - rad, fy - rad, fx + rad, fy + rad], fill=c)
        draw.ellipse([fx - 6, fy - 6, fx + 6, fy + 6], fill=led_rgb, outline=(225, 232, 240))
        if not bypassed:
            draw.ellipse([fx - 3, fy - 4, fx, fy - 1], fill=(255, 255, 255))

        dev_name = str(device.get("name") or ("MODULAR RACK" if force_category == "modular" else "ACE EQ"))
        track_name = str(state.get("track_name") or "Master")
        bank = int(state.get("bank") or 0)
        status_tag = "BYPASSED" if bypassed else theme["label"]
        draw.text((66, 12), dev_name.upper()[:28], fill=(246, 248, 252) if not bypassed else (142, 146, 154), font=self._font_lg)
        draw.text((66, 33), f"{track_name.upper()[:18]}  •  {status_tag}  •  BANK {bank + 1}", fill=accent, font=self._font_sm)

        # Device Chain Mini-Tabs (center-left x=368..648)
        chain = state.get("devices") or []
        sel_idx = int(state.get("selected_device_idx") or 0)
        if chain:
            tab_x = 368
            for ci, cd in enumerate(chain[:5]):
                cname = str(cd.get("name") or f"FX {ci + 1}")[:10]
                is_sel = (ci == sel_idx)
                ctheme = STOMPBOX_THEMES.get(classify_stompbox_category(cd), STOMPBOX_THEMES["eq"])
                bg = ctheme["top"] if is_sel else (22, 25, 32)
                ol = ctheme["accent"] if is_sel else (62, 68, 78)
                draw.rounded_rectangle([tab_x, 14, tab_x + 52, 46], radius=4, fill=bg, outline=ol, width=1)
                dot_c = ctheme["led"] if cd.get("on", True) else (58, 62, 68)
                draw.ellipse([tab_x + 4, 18, tab_x + 9, 23], fill=dot_c)
                draw.text((tab_x + 5, 29), cname[:7], fill=(244, 246, 250) if is_sel else (155, 162, 174), font=self._font_xs)
                tab_x += 56
        else:
            # Fill open pocket when no chain tabs are passed with a vivid mini rainbow FFT strip
            self._draw_mini_rainbow_fft(draw, (370, 14, 650, 48), state, bars=20, muted=bypassed, label="SIGNAL")

        # Live Category-Aware Mini Visualizer Viewport (right side x=664..936, y=11..51)
        vis_rect = (664, 11, 936, 51)
        vis_kind = theme.get("visualizer", "crt")
        if vis_kind == "eq":
            self._draw_mini_eq(draw, vis_rect, device, accent)
        elif vis_kind == "gr":
            self._draw_mini_gr(draw, vis_rect, state, accent)
        elif vis_kind == "sat":
            self._draw_mini_sat(draw, vis_rect, device, state, accent)
        elif vis_kind == "space":
            self._draw_mini_space(draw, vis_rect, device, state, accent)
        else:
            self._draw_mini_crt_scope(draw, vis_rect, state, accent=accent)

        # 8 Rotary Stompbox Knobs aligned 1:1 with the 8 Push 3 Encoders (120px columns)
        params = list(device.get("params") or [])
        offset = bank * 8
        touched = list(state.get("touched_encoders") or [False] * 8)
        while len(touched) < 8:
            touched.append(False)

        for col in range(8):
            x0 = col * 120
            cx = x0 + 60
            p = params[offset + col] if (offset + col) < len(params) else None
            is_touched = bool(touched[col])
            self._draw_stompbox_knob_column(
                draw,
                x0=x0,
                cx=cx,
                param=p,
                accent=theme["knob_ring"] if not bypassed else (102, 108, 118),
                touched=is_touched,
                col_idx=col,
                bypassed=bypassed,
            )

        active_touch = None
        for idx, flag in enumerate(touched[:8]):
            if flag:
                active_touch = idx
        if active_touch is not None:
            p = params[offset + active_touch] if (offset + active_touch) < len(params) else None
            if p is not None:
                self._draw_touch_overlay(draw, active_touch, p, accent)

        return np.asarray(img, dtype=np.uint8)

    # ── 1b. Per-Device Close-Up Full-Editor / Full-Knob View ─────────────────

    def _render_pedalboard_closeup(
        self,
        state: Dict[str, Any],
        *,
        force_category: Optional[str] = None,
    ) -> np.ndarray:
        """Full-width precision plugin editor + compact 8 micro-knob strip (y=118..156)."""
        device = _resolve_active_device(state)
        category = force_category or classify_stompbox_category(device)
        theme = STOMPBOX_THEMES.get(category, STOMPBOX_THEMES["eq"])
        bypassed = (device.get("on") is False)
        accent = theme["accent"] if not bypassed else (112, 118, 128)
        led_rgb = theme["led"] if not bypassed else (44, 48, 54)

        arr = _make_anodized_backdrop(theme["top"], theme["bottom"], bypassed=bypassed)
        img = Image.fromarray(arr, mode="RGB").convert("RGBA")
        ov = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        ov_draw = ImageDraw.Draw(ov)

        params = list(device.get("params") or [])
        bank = max(0, int(state.get("bank") or 0))
        total_pages = max(1, (len(params) + 7) // 8, bank + 1)
        dev_name = str(device.get("name") or ("MODULAR RACK" if force_category == "modular" else "ACE EQ")).upper()[:26]
        track_name = str(state.get("track_name") or "Master").upper()[:16]

        # Outer machined frame
        draw.rectangle([2, 2, DISPLAY_WIDTH - 3, DISPLAY_HEIGHT - 3], outline=_rgb_rgba(accent, 190), width=1)

        # Compact Precision Header Bar (y=4..23)
        draw.rounded_rectangle([8, 4, DISPLAY_WIDTH - 9, 23], radius=3, fill=(8, 10, 15, 240), outline=(54, 64, 78, 255), width=1)
        # Mini Bypass LED dot
        if not bypassed:
            draw.ellipse([15, 7, 29, 21], fill=_rgb_rgba(led_rgb, 80))
        draw.ellipse([18, 10, 26, 18], fill=_rgb_rgba(led_rgb, 255), outline=(235, 240, 248, 255))
        draw.text((34, 7), f"{dev_name}", fill=(248, 250, 255, 255) if not bypassed else (150, 156, 164, 255), font=self._font_md)
        draw.text((254, 8), f"{track_name} · {'BYPASSED' if bypassed else theme['label']}", fill=_rgb_rgba(accent, 255), font=self._font_xs)

        # Open header pocket: live mini rainbow FFT level ribbon (x=548..718, y=6..21)
        self._draw_mini_rainbow_fft(draw, (548, 6, 718, 21), state, bars=16, muted=bypassed)

        # Top-right page badge
        page_badge = f"PAGE {bank + 1}/{total_pages} · FULL EDITOR"
        draw.rounded_rectangle([728, 6, DISPLAY_WIDTH - 13, 21], radius=3, fill=(16, 22, 32, 255), outline=_rgb_rgba(accent, 220), width=1)
        self._text(draw, 840, 8, page_badge, (246, 250, 255, 255), self._font_xs, align="center")

        # Main Full-Width Precision Plugin Editor Viewport (x=8..952, y=26..115)
        vp = (8, 26, DISPLAY_WIDTH - 9, 115)
        if category == "eq":
            self._draw_closeup_eq(draw, ov_draw, vp, device, state, accent, bypassed)
        elif category == "dynamics":
            self._draw_closeup_dynamics(draw, ov_draw, vp, device, state, accent, bypassed)
        elif category == "sat":
            self._draw_closeup_sat(draw, ov_draw, vp, device, state, accent, bypassed)
        elif category in ("reverb", "mod"):
            self._draw_closeup_space(draw, ov_draw, vp, device, state, accent, category, bypassed)
        else:
            self._draw_closeup_crt_filter(draw, ov_draw, vp, device, state, accent, bypassed)

        img = Image.alpha_composite(img, ov)
        draw = ImageDraw.Draw(img)

        # Bottom Compact Micro-Knob Strip + Page Indicator (y=118..156)
        draw.rounded_rectangle([6, 118, DISPLAY_WIDTH - 7, 156], radius=4, fill=(9, 12, 18, 245), outline=(52, 60, 74, 255), width=1)
        # Slim top indicator bar inside y=118..127
        draw.rectangle([7, 119, DISPLAY_WIDTH - 8, 128], fill=(14, 18, 26, 255))
        draw.line([7, 128, DISPLAY_WIDTH - 8, 128], fill=(42, 48, 60, 255), width=1)
        self._text(draw, 14, 119, page_badge, _rgb_rgba(accent, 255), self._font_xxs, align="left")
        self._text(draw, DISPLAY_WIDTH // 2, 119, "8 ACTIVE ENCODERS · PRECISION CLOSE-UP", (174, 186, 206, 255), self._font_xxs, align="center")
        self._text(draw, DISPLAY_WIDTH - 14, 119, "LAYOUT: SINGLE | BOARD | CLOSE-UP", (248, 204, 88, 255), self._font_xxs, align="right")

        offset = bank * 8
        touched = list(state.get("touched_encoders") or [False] * 8)
        while len(touched) < 8:
            touched.append(False)

        active_touch = None
        for col in range(8):
            x0 = col * 120
            p = params[offset + col] if (offset + col) < len(params) else None
            is_t = bool(touched[col])
            if is_t:
                active_touch = col
            if col > 0:
                draw.line([x0, 129, x0, 155], fill=(40, 46, 58, 255), width=1)
            if is_t:
                draw.rounded_rectangle([x0 + 2, 129, x0 + 118, 155], radius=3, fill=(22, 28, 40, 255), outline=_rgb_rgba(accent, 255), width=1)
            if not p:
                self._text(draw, x0 + 60, 138, "---", (82, 90, 104, 255), self._font_xs, align="center")
                continue

            # Crisp micro-knob arc on left side of column
            kx, ky, kr = x0 + 20, 142, 10
            norm = _param_norm(p)
            draw.arc([kx - kr, ky - kr, kx + kr, ky + kr], start=135, end=405, fill=(44, 52, 64, 255), width=3)
            sweep_end = 135 + int(round(norm * 270))
            if sweep_end > 135:
                draw.arc([kx - kr, ky - kr, kx + kr, ky + kr], start=135, end=sweep_end, fill=_rgb_rgba(accent, 255), width=3)
            draw.ellipse([kx - 6, ky - 6, kx + 6, ky + 6], fill=(22, 26, 34, 255), outline=(120, 130, 146, 255), width=1)
            ang = math.radians(-225.0 + norm * 270.0)
            draw.line([kx, ky, kx + math.cos(ang) * 5.5, ky + math.sin(ang) * 5.5], fill=(255, 255, 255, 255), width=1)

            pname = str(p.get("n") or p.get("label") or p.get("name") or f"P{col + 1}").upper()[:10]
            pval = _format_param_value(p)[:10]
            self._text(draw, x0 + 35, 130, pname, (255, 255, 255, 255) if is_t else (206, 214, 226, 255), self._font_xxs, align="left")
            self._text(draw, x0 + 35, 141, pval, _rgb_rgba(accent, 255) if is_t else (244, 248, 255, 255), self._font_sm, align="left")

        if active_touch is not None and (offset + active_touch) < len(params):
            self._draw_touch_overlay(draw, active_touch, params[offset + active_touch], accent)

        return np.asarray(img.convert("RGB"), dtype=np.uint8)

    def _draw_closeup_eq(
        self,
        draw: ImageDraw.ImageDraw,
        ov_draw: ImageDraw.ImageDraw,
        vp: Tuple[int, int, int, int],
        device: Dict[str, Any],
        state: Dict[str, Any],
        accent: Tuple[int, int, int],
        bypassed: bool,
    ) -> None:
        x0, y0, x1, y1 = vp
        draw.rounded_rectangle([x0, y0, x1, y1], radius=4, fill=(6, 12, 24, 255), outline=(40, 74, 122, 255), width=1)
        pad_l, pad_r, pad_t, pad_b = x0 + 34, x1 - 12, y0 + 10, y1 - 14
        pw = max(40, pad_r - pad_l)
        ph = max(20, pad_b - pad_t)
        mid_y = pad_t + ph * 0.5

        # dB Grid lines (+12, +6, 0, -6, -12)
        for db_val in (12, 6, 0, -6, -12):
            gy = int(round(mid_y - (db_val / 15.0) * (ph * 0.48)))
            col = (54, 96, 152, 255) if db_val == 0 else (24, 46, 78, 255)
            draw.line([pad_l, gy, pad_r, gy], fill=col, width=1)
            self._text(draw, x0 + 30, gy - 4, f"{db_val:+d}" if db_val != 0 else "0dB", (102, 146, 198, 255), self._font_xxs, align="right")

        # Logarithmic frequency grid (20Hz .. 20kHz)
        freq_ticks = ((20, "20"), (50, "50"), (100, "100"), (250, "250"), (500, "500"), (1000, "1k"), (2000, "2k"), (5000, "5k"), (10000, "10k"), (20000, "20k"))
        for hz, lbl in freq_ticks:
            u = math.log10(hz / 20.0) / 3.0
            gx = int(round(pad_l + u * pw))
            draw.line([gx, pad_t, gx, pad_b], fill=(20, 40, 70, 255), width=1)
            self._text(draw, gx, pad_b + 3, lbl, (108, 150, 202, 255), self._font_xxs, align="center")

        # Extract EQ params
        params = device.get("params") or []
        low_db = _clamp(_find_param(params, ("low", "bass", "sub"), 2.0, fallback_idx=0), -15.0, 15.0)
        mid_db = _clamp(_find_param(params, ("mid", "bell", "body", "pres"), -1.0, fallback_idx=1), -15.0, 15.0)
        high_db = _clamp(_find_param(params, ("high", "treb", "air", "shelf"), 2.4, fallback_idx=2), -15.0, 15.0)
        hpf_hz = _clamp(_find_param(params, ("hpf", "lo cut", "low cut", "highpass"), 42.0), 20.0, 600.0)
        lpf_hz = _clamp(_find_param(params, ("lpf", "hi cut", "high cut", "lowpass"), 18000.0), 1200.0, 20000.0)
        mid_f = _clamp(_find_param(params, ("mid f", "freq", "center"), 1100.0), 180.0, 6500.0)
        mid_q = _clamp(_find_param(params, ("q", "width", "res"), 1.3), 0.3, 6.0)

        # Subtle background live audio FFT bars behind the EQ curve
        bg_bands = _extract_bands(state, count=36, gain=0.85)
        bw = pw / 36.0
        for bi, bv in enumerate(bg_bands):
            bx0 = int(round(pad_l + bi * bw))
            bh = int(round(bv * ph * 0.55))
            ov_draw.rectangle([bx0 + 1, pad_b - bh, int(round(bx0 + bw - 1)), pad_b], fill=(42, 128, 224, 34))

        def eval_eq_db(freq: float) -> float:
            hpf = -6.0 * math.log2(1.0 + (hpf_hz / max(10.0, freq)) ** 4) if hpf_hz > 22.0 else 0.0
            lpf = -6.0 * math.log2(1.0 + (freq / max(500.0, lpf_hz)) ** 4) if lpf_hz < 19500.0 else 0.0
            low = low_db / (1.0 + (freq / 120.0) ** 2)
            mid = mid_db * math.exp(-((math.log2(max(10.0, freq) / mid_f)) * mid_q) ** 2)
            high = high_db / (1.0 + (5500.0 / max(10.0, freq)) ** 2)
            return _clamp(hpf + lpf + low + mid + high, -15.0, 15.0)

        pts: List[Tuple[float, float]] = []
        steps = 110
        for i in range(steps + 1):
            u = i / steps
            f = 20.0 * (1000.0 ** u)
            db = eval_eq_db(f)
            px = pad_l + u * pw
            py = mid_y - (db / 15.0) * (ph * 0.48)
            pts.append((px, py))

        # Glowing translucent fill beneath curve toward 0 dB line
        poly = [(pad_l, mid_y)] + pts + [(pad_r, mid_y)]
        fill_col = (110, 118, 130, 48) if bypassed else _rgb_rgba(accent, 68)
        ov_draw.polygon(poly, fill=fill_col)
        # Glow halo stroke + crisp core curve
        ov_draw.line(pts, fill=_rgb_rgba(accent, 115), width=5)
        draw.line(pts, fill=_rgb_rgba(accent, 255) if not bypassed else (160, 168, 180, 255), width=2)

        # 5 Bright Interactive Band Dots (HPF / LOW / MID / HIGH / LPF)
        bands_ui = [
            ("HPF", hpf_hz, (72, 232, 255)),
            ("LOW", 105.0, (88, 182, 255)),
            ("MID", mid_f, (252, 206, 88)),
            ("HIGH", 7500.0, (192, 136, 255)),
            ("LPF", lpf_hz, (255, 118, 96)),
        ]
        for lbl, f_hz, col in bands_ui:
            u = _clamp(math.log10(max(20.0, f_hz) / 20.0) / 3.0, 0.0, 1.0)
            bx = pad_l + u * pw
            by = mid_y - (eval_eq_db(f_hz) / 15.0) * (ph * 0.48)
            ov_draw.ellipse([bx - 8, by - 8, bx + 8, by + 8], fill=_rgb_rgba(col, 85))
            draw.ellipse([bx - 4, by - 4, bx + 4, by + 4], fill=_rgb_rgba(col, 255), outline=(255, 255, 255, 255), width=1)
            ly = by - 14 if by > pad_t + 16 else by + 7
            self._text(draw, bx, ly, lbl, _rgb_rgba(col, 255), self._font_xxs, align="center")

        self._text(draw, pad_l + 6, y0 + 3, f"PARAMETRIC EQ CURVE  ·  L {low_db:+.1f}  M {mid_db:+.1f}  H {high_db:+.1f} dB", (166, 214, 255, 255), self._font_xxs)

    def _draw_closeup_dynamics(
        self,
        draw: ImageDraw.ImageDraw,
        ov_draw: ImageDraw.ImageDraw,
        vp: Tuple[int, int, int, int],
        device: Dict[str, Any],
        state: Dict[str, Any],
        accent: Tuple[int, int, int],
        bypassed: bool,
    ) -> None:
        x0, y0, x1, y1 = vp
        split_x = (x0 + x1) // 2 - 4
        params = device.get("params") or []
        thresh = _clamp(_find_param(params, ("thresh", "thr"), -18.0, fallback_idx=0), -48.0, 0.0)
        ratio = _clamp(_find_param(params, ("ratio", "rat"), 4.0, fallback_idx=1), 1.0, 20.0)
        knee = _clamp(_find_param(params, ("knee", "soft"), 6.0), 0.0, 18.0)
        gr_db = abs(float(state.get("gr_db") if state.get("gr_db") is not None else 4.2))
        phase = float(state.get("phase") or 0.0)

        # LEFT HALF: Transfer Curve (Input dB vs Output dB Knee Plot)
        lx0, ly0, lx1, ly1 = x0, y0, split_x, y1
        draw.rounded_rectangle([lx0, ly0, lx1, ly1], radius=4, fill=(14, 11, 8, 255), outline=(92, 68, 32, 255), width=1)
        pl, pr, pt, pb = lx0 + 28, lx1 - 12, ly0 + 14, ly1 - 12
        pw, ph = max(30, pr - pl), max(20, pb - pt)

        for db in (-48, -36, -24, -12, 0):
            u = (db + 48.0) / 48.0
            gx = pl + u * pw
            gy = pb - u * ph
            draw.line([gx, pt, gx, pb], fill=(38, 30, 22, 255), width=1)
            draw.line([pl, gy, pr, gy], fill=(38, 30, 22, 255), width=1)
            if db in (-48, -24, 0):
                self._text(draw, pl - 4, gy - 4, f"{db}", (142, 118, 86, 255), self._font_xxs, align="right")
                self._text(draw, gx, pb + 2, f"{db}", (142, 118, 86, 255), self._font_xxs, align="center")

        # 1:1 Unity reference diagonal
        draw.line([pl, pb, pr, pt], fill=(72, 62, 48, 255), width=1)

        def comp_out(in_db: float) -> float:
            if knee > 0.2 and (thresh - knee * 0.5) <= in_db <= (thresh + knee * 0.5):
                d = in_db - thresh + knee * 0.5
                return in_db + (1.0 / ratio - 1.0) * (d * d) / (2.0 * knee)
            if in_db > thresh:
                return thresh + (in_db - thresh) / ratio
            return in_db

        curve_pts = []
        unity_pts = []
        for i in range(65):
            u = i / 64.0
            in_db = -48.0 + u * 48.0
            out_db = _clamp(comp_out(in_db), -48.0, 0.0)
            cx = pl + u * pw
            cy = pb - ((out_db + 48.0) / 48.0) * ph
            uy = pb - u * ph
            curve_pts.append((cx, cy))
            unity_pts.append((cx, uy))

        # Highlight compression delta region between 1:1 line and compressed curve
        ov_draw.polygon(unity_pts + list(reversed(curve_pts)), fill=_rgb_rgba(accent, 64))
        ov_draw.line(curve_pts, fill=_rgb_rgba(accent, 110), width=5)
        draw.line(curve_pts, fill=_rgb_rgba(accent, 255), width=2)

        # Threshold knee crosshair & glowing marker dot
        tu = (thresh + 48.0) / 48.0
        tx = pl + tu * pw
        ty = pb - ((comp_out(thresh) + 48.0) / 48.0) * ph
        draw.line([tx, pt, tx, pb], fill=(168, 122, 46, 255), width=1)
        ov_draw.ellipse([tx - 8, ty - 8, tx + 8, ty + 8], fill=_rgb_rgba(accent, 96))
        draw.ellipse([tx - 4, ty - 4, tx + 4, ty + 4], fill=(255, 226, 132, 255), outline=(255, 255, 255, 255))

        # Live bouncing input operating dot
        live_in = _clamp(thresh + gr_db * 1.4 + 4.0 * math.sin(phase * 2.4), -44.0, -2.0)
        lu = (live_in + 48.0) / 48.0
        lx = pl + lu * pw
        ly = pb - ((comp_out(live_in) + 48.0) / 48.0) * ph
        draw.ellipse([lx - 3, ly - 3, lx + 3, ly + 3], fill=(255, 92, 76, 255), outline=(255, 255, 255, 255))

        self._text(draw, lx0 + 8, ly0 + 3, f"TRANSFER KNEE  ·  THR {thresh:.1f}dB  ·  {ratio:.1f}:1", _rgb_rgba(accent, 255), self._font_xxs)

        # RIGHT HALF: Live GR Bar + Scrolling Dynamics Trace
        rx0, ry0, rx1, ry1 = split_x + 8, y0, x1, y1
        draw.rounded_rectangle([rx0, ry0, rx1, ry1], radius=4, fill=(14, 11, 8, 255), outline=(92, 68, 32, 255), width=1)
        self._text(draw, rx0 + 8, ry0 + 3, f"GAIN REDUCTION  -{gr_db:.1f} dB", _rgb_rgba(accent, 255), self._font_xxs)
        self._text(draw, rx1 - 8, ry0 + 3, "SCROLLING DYNAMICS TRACE", (184, 160, 126, 255), self._font_xxs, align="right")

        # Segmented GR Bar (y=ry0+14 .. ry0+28, right-to-left classic VU/GR direction)
        bx0, by0, bx1, by1 = rx0 + 8, ry0 + 14, rx1 - 8, ry0 + 27
        draw.rectangle([bx0, by0, bx1, by1], fill=(26, 21, 16, 255), outline=(74, 56, 32, 255))
        segs = 32
        gr_norm = _clamp(gr_db / 18.0, 0.0, 1.0)
        lit_n = int(round(gr_norm * segs))
        seg_w = (bx1 - bx0 - 4) / segs
        for si in range(segs):
            sx1 = int(round(bx1 - 2 - si * seg_w))
            sx0 = int(round(sx1 - max(2.0, seg_w - 2.0)))
            if si < lit_n:
                sc = (255, 76, 68, 255) if si > 22 else ((252, 198, 66, 255) if si < 12 else _rgb_rgba(accent, 255))
            else:
                sc = (42, 34, 26, 255)
            draw.rectangle([sx0, by0 + 2, sx1, by1 - 2], fill=sc)

        # Scrolling Dynamics Trace (y=ry0+32 .. ry1-6)
        tx0, ty0, tx1, ty1 = rx0 + 8, ry0 + 32, rx1 - 26, ry1 - 6
        tw, th = max(20, tx1 - tx0), max(16, ty1 - ty0)
        draw.rectangle([tx0, ty0, tx1, ty1], fill=(10, 8, 6, 255), outline=(58, 44, 28, 255))
        for dbi, lbl in ((0, "0"), (6, "-6"), (12, "-12"), (18, "-18")):
            gy = int(round(ty0 + (dbi / 18.0) * th))
            draw.line([tx0 + 1, gy, tx1 - 1, gy], fill=(34, 26, 18, 255), width=1)
            self._text(draw, rx1 - 4, gy - 4, lbl, (148, 124, 92, 255), self._font_xxs, align="right")

        gr_hist = state.get("gr_history")
        bands = _extract_bands(state, count=48)
        in_pts = []
        gr_pts = []
        n_pts = 56
        for i in range(n_pts):
            u = i / (n_pts - 1)
            px = tx0 + u * tw
            # Input audio envelope rising from bottom
            env_v = bands[min(47, int(u * 47))] * 0.72 + 0.16 * abs(math.sin(phase * 2.2 + u * 11.0))
            in_pts.append((px, ty1 - _clamp(env_v, 0.05, 0.92) * th))
            # GR dipping downward from top 0dB rail
            if isinstance(gr_hist, (list, tuple)) and len(gr_hist) >= 4:
                gv = abs(float(gr_hist[min(len(gr_hist) - 1, int(u * len(gr_hist)))]))
            else:
                gv = gr_db * (0.45 + 0.55 * abs(math.sin(phase * 1.9 + u * 8.5)) ** 1.6)
            gr_y = ty0 + _clamp(gv / 18.0, 0.0, 1.0) * th
            gr_pts.append((px, gr_y))

        ov_draw.polygon([(tx0, ty1)] + in_pts + [(tx1, ty1)], fill=(255, 224, 152, 40))
        draw.line(in_pts, fill=(182, 168, 140, 255), width=1)
        ov_draw.polygon([(tx0, ty0)] + gr_pts + [(tx1, ty0)], fill=(255, 118, 48, 86))
        draw.line(gr_pts, fill=(255, 156, 52, 255), width=2)

    def _draw_closeup_sat(
        self,
        draw: ImageDraw.ImageDraw,
        ov_draw: ImageDraw.ImageDraw,
        vp: Tuple[int, int, int, int],
        device: Dict[str, Any],
        state: Dict[str, Any],
        accent: Tuple[int, int, int],
        bypassed: bool,
    ) -> None:
        x0, y0, x1, y1 = vp
        split_x = (x0 + x1) // 2 - 4
        params = device.get("params") or []
        drv = _find_param(params, ("drive", "sat", "gain", "fuzz", "dist", "crunch"), 0.62, fallback_idx=0, as_norm=True)
        warm = _find_param(params, ("warm", "bias", "tube", "tone", "even"), 0.48, fallback_idx=1, as_norm=True)
        mix = _find_param(params, ("mix", "wet", "blend"), 1.0, as_norm=True)
        phase = float(state.get("phase") or 0.0)

        # LEFT HALF: Live Waveshaper Transfer Curve (tanh Tube Saturation)
        lx0, ly0, lx1, ly1 = x0, y0, split_x, y1
        draw.rounded_rectangle([lx0, ly0, lx1, ly1], radius=4, fill=(18, 7, 10, 255), outline=(118, 36, 48, 255), width=1)
        pl, pr, pt, pb = lx0 + 18, lx1 - 14, ly0 + 15, ly1 - 10
        pw, ph = max(30, pr - pl), max(20, pb - pt)
        mid_x, mid_y = pl + pw * 0.5, pt + ph * 0.5

        draw.line([pl, mid_y, pr, mid_y], fill=(64, 24, 32, 255), width=1)
        draw.line([mid_x, pt, mid_x, pb], fill=(64, 24, 32, 255), width=1)
        # Linear 1:1 dry reference diagonal
        draw.line([pl, pb, pr, pt], fill=(82, 38, 46, 255), width=1)

        k = 1.0 + drv * 7.5
        bias = warm * 0.28
        norm_div = max(0.25, math.tanh(k))

        def shape(x: float) -> float:
            y_wet = (math.tanh(k * (x + bias)) - math.tanh(k * bias)) / norm_div
            return _clamp(x * (1.0 - mix) + y_wet * mix, -1.0, 1.0)

        pts = []
        dry_pts = []
        for i in range(65):
            ux = (i / 64.0) * 2.0 - 1.0
            sy = shape(ux)
            px = pl + (i / 64.0) * pw
            py = mid_y - sy * (ph * 0.46)
            dy = mid_y - ux * (ph * 0.46)
            pts.append((px, py))
            dry_pts.append((px, dy))

        ov_draw.polygon(dry_pts + list(reversed(pts)), fill=(255, 84, 88, 62))
        ov_draw.line(pts, fill=_rgb_rgba(accent, 118), width=5)
        draw.line(pts, fill=_rgb_rgba(accent, 255), width=2)

        # Live signal trace dot riding the waveshaper S-curve
        sig_x = 0.72 * math.sin(phase * 3.1)
        sx = mid_x + sig_x * (pw * 0.5)
        sy = mid_y - shape(sig_x) * (ph * 0.46)
        ov_draw.ellipse([sx - 8, sy - 8, sx + 8, sy + 8], fill=(255, 168, 92, 100))
        draw.ellipse([sx - 4, sy - 4, sx + 4, sy + 4], fill=(255, 232, 186, 255), outline=(255, 88, 88, 255))

        self._text(draw, lx0 + 8, ly0 + 3, f"WAVESHAPER · TANH TUBE  ·  DRV {int(round(drv * 100))}%  WARM {int(round(warm * 100))}%", (255, 148, 138, 255), self._font_xxs)

        # RIGHT HALF: Harmonic Overtones Spectrum Bars (H1..H8)
        rx0, ry0, rx1, ry1 = split_x + 8, y0, x1, y1
        draw.rounded_rectangle([rx0, ry0, rx1, ry1], radius=4, fill=(18, 7, 10, 255), outline=(118, 36, 48, 255), width=1)
        self._text(draw, rx0 + 8, ry0 + 3, "HARMONIC OVERTONES (H1–H8)", (255, 148, 138, 255), self._font_xxs)
        self._text(draw, rx1 - 8, ry0 + 3, "ODD: DRIVE · EVEN: WARMTH", (252, 198, 98, 255), self._font_xxs, align="right")

        hl, hr, ht, hb = rx0 + 14, rx1 - 14, ry0 + 17, ry1 - 14
        hw, hh = max(40, hr - hl), max(20, hb - ht)
        for frac in (0.25, 0.5, 0.75, 1.0):
            gy = int(round(hb - frac * hh))
            draw.line([hl, gy, hr, gy], fill=(48, 20, 26, 255), width=1)

        slot_w = hw / 8.0
        for hi in range(8):
            h_num = hi + 1
            is_even = (h_num % 2 == 0)
            if h_num == 1:
                mag = 0.92
            elif is_even:
                mag = _clamp(0.10 + warm * 0.85 / ((h_num * 0.55) ** 1.15), 0.06, 0.92)
            else:
                mag = _clamp(0.14 + drv * 0.92 / ((h_num * 0.52) ** 1.1), 0.08, 0.96)
            mag = _clamp(mag + 0.05 * math.sin(phase * 3.4 + hi * 0.9), 0.05, 0.98)
            bx0 = int(round(hl + hi * slot_w + 5))
            bx1 = int(round(hl + (hi + 1) * slot_w - 5))
            bh = max(3, int(round(mag * hh)))
            by = hb - bh
            col = (252, 186, 62) if is_even else (255, 82, 86)
            dim = (132, 82, 24) if is_even else (142, 28, 36)
            ov_draw.rectangle([bx0 - 2, by - 1, bx1 + 2, hb], fill=_rgb_rgba(col, 48))
            draw.rectangle([bx0, by, bx1, hb], fill=_rgb_rgba(dim, 255))
            draw.rectangle([bx0, by, bx1, min(hb, by + max(4, bh // 2))], fill=_rgb_rgba(col, 255))
            draw.rectangle([bx0, max(ht, by - 2), bx1, by], fill=(255, 244, 240, 255))
            self._text(draw, (bx0 + bx1) * 0.5, hb + 3, f"H{h_num}", _rgb_rgba(col, 255), self._font_xxs, align="center")

    def _draw_closeup_space(
        self,
        draw: ImageDraw.ImageDraw,
        ov_draw: ImageDraw.ImageDraw,
        vp: Tuple[int, int, int, int],
        device: Dict[str, Any],
        state: Dict[str, Any],
        accent: Tuple[int, int, int],
        category: str,
        bypassed: bool,
    ) -> None:
        x0, y0, x1, y1 = vp
        is_rev = (category == "reverb")
        bg = (5, 18, 13, 255) if is_rev else (5, 16, 20, 255)
        bdr = (32, 108, 74, 255) if is_rev else (30, 102, 114, 255)
        draw.rounded_rectangle([x0, y0, x1, y1], radius=4, fill=bg, outline=bdr, width=1)

        params = device.get("params") or []
        decay_n = _find_param(params, ("decay", "time", "tail", "length"), 0.55, fallback_idx=0, as_norm=True)
        room_n = _find_param(params, ("room", "size", "space", "spread"), 0.62, fallback_idx=1, as_norm=True)
        fb_n = _find_param(params, ("feed", "fb", "regen", "damp"), 0.52, fallback_idx=2, as_norm=True)
        wet_n = _find_param(params, ("wet", "mix", "dry"), 0.42, fallback_idx=3, as_norm=True)
        phase = float(state.get("phase") or 0.0)

        pl, pr, pt, pb = x0 + 26, x1 - 14, y0 + 15, y1 - 13
        pw, ph = max(40, pr - pl), max(20, pb - pt)
        mid_y = pt + ph * 0.5
        amp = ph * 0.46

        # Stereo L / R time grid
        draw.line([pl, mid_y, pr, mid_y], fill=(38, 98, 86, 255), width=1)
        self._text(draw, x0 + 14, pt + 6, "L", (102, 244, 198, 255), self._font_xxs, align="center")
        self._text(draw, x0 + 14, pb - 12, "R", (82, 224, 255, 255), self._font_xxs, align="center")
        t_marks = ((0.0, "0ms"), (0.16, "1/8"), (0.33, "1/4"), (0.50, "1/2"), (0.68, "1 BAR"), (0.85, "2B"), (1.0, "TAIL"))
        for u, lbl in t_marks:
            gx = int(round(pl + u * pw))
            draw.line([gx, pt, gx, pb], fill=(18, 56, 48, 255), width=1)
            self._text(draw, gx, pb + 3, lbl, (112, 186, 168, 255), self._font_xxs, align="center")

        # Impulse Decay Envelope (L upper + R lower)
        tau = 0.16 + (0.45 * decay_n + 0.35 * room_n)
        scale = 0.35 + 0.65 * max(0.25, wet_n)
        top_pts = []
        bot_pts = []
        steps = 100
        for i in range(steps + 1):
            u = i / steps
            env = math.exp(-u / tau) * scale
            shimmer = 1.0 + 0.08 * math.sin(u * 26.0 - phase * 2.2)
            px = pl + u * pw
            top_pts.append((px, mid_y - _clamp(env * shimmer, 0.0, 1.0) * amp))
            bot_pts.append((px, mid_y + _clamp(env * (2.0 - shimmer), 0.0, 1.0) * amp))

        ov_draw.polygon(top_pts + list(reversed(bot_pts)), fill=_rgb_rgba(accent, 58))
        # Diffuse early-reflection & tail shimmer spikes inside envelope
        for ri in range(52):
            u = ri / 52.0
            rx = pl + u * pw
            env = math.exp(-u / tau) * scale
            h_l = env * (0.28 + 0.68 * abs(math.sin(ri * 3.7 + phase * 1.1))) * amp
            h_r = env * (0.28 + 0.68 * abs(math.cos(ri * 4.3 - phase * 1.2))) * amp
            ov_draw.line([rx, mid_y - h_l, rx, mid_y + h_r], fill=_rgb_rgba(accent, 92), width=1)

        draw.line(top_pts, fill=_rgb_rgba(accent, 255), width=2)
        draw.line(bot_pts, fill=(76, 224, 248, 255), width=2)

        # Stereo Tap-Delay Echo Grid (alternating L/R glowing impulse pins)
        tap_spacing = 0.055 + (1.0 - room_n * 0.55) * 0.065
        fb_gain = 0.52 + fb_n * 0.38
        for ti in range(12):
            tu = 0.03 + ti * tap_spacing
            if tu > 0.98:
                break
            tx = pl + tu * pw
            th = max(4.0, (fb_gain ** ti) * amp * (0.55 + 0.45 * wet_n))
            is_left = (ti % 2 == 0)
            tcol = (158, 255, 206) if is_left else (96, 232, 255)
            ty = mid_y - th if is_left else mid_y + th
            draw.line([tx, mid_y, tx, ty], fill=_rgb_rgba(tcol, 255), width=2)
            ov_draw.ellipse([tx - 5, ty - 5, tx + 5, ty + 5], fill=_rgb_rgba(tcol, 110))
            draw.ellipse([tx - 2.5, ty - 2.5, tx + 2.5, ty + 2.5], fill=(255, 255, 255, 255))

        decay_s = 0.3 + decay_n * 7.7
        self._text(
            draw,
            pl + 4,
            y0 + 3,
            f"IMPULSE DECAY & STEREO TAP ECHO GRID  ·  DECAY {decay_s:.1f}s  ·  ROOM {int(round(room_n * 100))}%  ·  FB {int(round(fb_n * 100))}%  ·  WET {int(round(wet_n * 100))}%",
            (168, 250, 218, 255),
            self._font_xxs,
        )

    def _draw_closeup_crt_filter(
        self,
        draw: ImageDraw.ImageDraw,
        ov_draw: ImageDraw.ImageDraw,
        vp: Tuple[int, int, int, int],
        device: Dict[str, Any],
        state: Dict[str, Any],
        accent: Tuple[int, int, int],
        bypassed: bool,
    ) -> None:
        x0, y0, x1, y1 = vp
        split_x = x0 + int((x1 - x0) * 0.59)
        params = device.get("params") or []
        phase = float(state.get("phase") or 0.0)

        # LEFT 60%: P31 Phosphor Dual-Trace CRT Oscilloscope
        sx0, sy0, sx1, sy1 = x0, y0, split_x, y1
        draw.rounded_rectangle([sx0, sy0, sx1, sy1], radius=4, fill=(5, 13, 8, 255), outline=(26, 92, 50, 255), width=1)
        sw, sh = max(40, sx1 - sx0 - 8), max(20, sy1 - sy0 - 16)
        cx0, cy0 = sx0 + 4, sy0 + 13
        mid_y = cy0 + sh * 0.5

        # P31 graticule grid
        for gx in range(1, 8):
            px = int(round(cx0 + (sw * gx) / 8.0))
            draw.line([px, cy0, px, cy0 + sh], fill=(16, 54, 30, 255), width=1)
        for gy in range(1, 4):
            py = int(round(cy0 + (sh * gy) / 4.0))
            draw.line([cx0, py, cx0 + sw, py], fill=(24, 82, 44, 255) if gy == 2 else (14, 48, 26, 255), width=1)

        samples = state.get("scope")
        has_samples = isinstance(samples, (list, tuple)) and len(samples) >= 8
        tr1 = []
        tr2 = []
        amp = sh * 0.43
        n_pts = 100
        for i in range(n_pts + 1):
            u = i / n_pts
            px = cx0 + u * sw
            if has_samples:
                idx = min(len(samples) - 1, int(u * len(samples)))
                s1 = _clamp(samples[idx], -1.0, 1.0)
                idx2 = (idx + len(samples) // 4) % len(samples)
                s2 = _clamp(float(samples[idx2]) * 0.72, -1.0, 1.0)
            else:
                ang = u * math.pi * 6.0 + phase * 1.4
                s1 = 0.64 * math.sin(ang) + 0.24 * math.sin(ang * 2.02 + 0.6) + 0.12 * math.sin(ang * 3.0)
                s2 = 0.52 * math.cos(ang * 0.5 - phase * 0.7) + 0.28 * math.sin(ang * 1.5 + 1.1)
            tr1.append((px, mid_y - s1 * amp))
            tr2.append((px, mid_y - s2 * amp))

        # Trace B (CH2 Mod/Sub in accent/cyan) + Trace A (CH1 P31 Phosphor Green with bloom)
        ch2_col = (72, 224, 255) if accent == P31_CORE else accent
        ov_draw.line(tr2, fill=_rgb_rgba(ch2_col, 90), width=4)
        draw.line(tr2, fill=_rgb_rgba(ch2_col, 220), width=1)
        ov_draw.line(tr1, fill=(77, 255, 136, 95), width=5)
        draw.line(tr1, fill=(77, 255, 136, 255), width=2)
        draw.line(tr1, fill=(184, 255, 206, 255), width=1)

        self._text(draw, sx0 + 8, sy0 + 3, "CH1 P31 PHOSPHOR CRT", (168, 255, 196, 255), self._font_xxs)
        self._text(draw, sx1 - 8, sy0 + 3, "CH2 MOD/PHASE", _rgb_rgba(ch2_col, 255), self._font_xxs, align="right")

        # RIGHT 40%: Live Filter Resonance Plot
        fx0, fy0, fx1, fy1 = split_x + 8, y0, x1, y1
        draw.rounded_rectangle([fx0, fy0, fx1, fy1], radius=4, fill=(7, 13, 12, 255), outline=(36, 86, 68, 255), width=1)
        fl, fr, ft, fb_y = fx0 + 10, fx1 - 10, fy0 + 16, fy1 - 12
        fw, fh = max(30, fr - fl), max(20, fb_y - ft)
        base_y = ft + fh * 0.52

        cutoff_raw = _find_param(params, ("cut", "freq", "filt", "tone", "lp"), -1.0, fallback_idx=0, as_norm=False)
        cutoff_n = _find_param(params, ("cut", "freq", "filt", "tone", "lp"), 0.58, fallback_idx=0, as_norm=True)
        reso_n = _find_param(params, ("res", "q", "peak", "emph", "drive"), 0.46, fallback_idx=1, as_norm=True)
        fc = _clamp(cutoff_raw, 40.0, 18000.0) if cutoff_raw >= 25.0 else (60.0 * ((16000.0 / 60.0) ** cutoff_n))
        q_val = 0.65 + reso_n * 5.8

        for gx in range(1, 5):
            px = int(round(fl + (fw * gx) / 5.0))
            draw.line([px, ft, px, fb_y], fill=(18, 48, 38, 255), width=1)
        draw.line([fl, base_y, fr, base_y], fill=(28, 72, 56, 255), width=1)

        f_pts = []
        for i in range(65):
            u = i / 64.0
            f = 20.0 * (1000.0 ** u)
            r = f / max(20.0, fc)
            mag = 1.0 / math.sqrt((1.0 - r * r) ** 2 + (r / q_val) ** 2)
            db = _clamp(20.0 * math.log10(max(1e-4, mag)), -24.0, 18.0)
            py = base_y - (db / 22.0) * (fh * 0.5)
            f_pts.append((fl + u * fw, _clamp(py, ft + 2, fb_y - 1)))

        ov_draw.polygon([(fl, fb_y)] + f_pts + [(fr, fb_y)], fill=_rgb_rgba(accent, 68))
        ov_draw.line(f_pts, fill=_rgb_rgba(accent, 115), width=5)
        draw.line(f_pts, fill=_rgb_rgba(accent, 255), width=2)

        # Cutoff vertical cursor + glowing resonance peak dot
        cu = _clamp(math.log10(fc / 20.0) / 3.0, 0.0, 1.0)
        cx = fl + cu * fw
        peak_db = _clamp(20.0 * math.log10(max(0.7, q_val)), -12.0, 18.0)
        cy = _clamp(base_y - (peak_db / 22.0) * (fh * 0.5), ft + 4, fb_y - 4)
        draw.line([cx, ft, cx, fb_y], fill=_rgb_rgba(accent, 130), width=1)
        ov_draw.ellipse([cx - 7, cy - 7, cx + 7, cy + 7], fill=_rgb_rgba(accent, 110))
        draw.ellipse([cx - 3.5, cy - 3.5, cx + 3.5, cy + 3.5], fill=(255, 255, 255, 255))

        fc_txt = f"{fc / 1000.0:.1f}kHz" if fc >= 1000.0 else f"{int(round(fc))}Hz"
        self._text(draw, fx0 + 8, fy0 + 3, f"FILTER RESO  ·  {fc_txt}  Q {int(round(reso_n * 100))}%", _rgb_rgba(accent, 255), self._font_xxs)

    # ── 2. Push 3 On-Screen Hardware Options Menu Overlay ────────────────────

    def _composite_options_overlay(self, base_rgb: Image.Image, state: Dict[str, Any]) -> Image.Image:
        """Render sleek translucent anodized-black hardware overlay below the 19px top strip."""
        base = base_rgb.convert("RGBA")
        ov = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (0, 0, 0, 0))
        draw = ImageDraw.Draw(ov)

        # Translucent dark hardware glass scrim across y=19..160
        draw.rectangle([0, 19, DISPLAY_WIDTH - 1, DISPLAY_HEIGHT - 1], fill=(5, 7, 12, 214))
        # Machined anodized overlay card frame
        draw.rounded_rectangle([6, 22, DISPLAY_WIDTH - 7, DISPLAY_HEIGHT - 4], radius=6, fill=(11, 14, 21, 240), outline=(88, 182, 255, 210), width=1)
        draw.line([12, 23, DISPLAY_WIDTH - 13, 23], fill=(168, 214, 255, 130), width=1)

        # Overlay Header Bar (y=24..42)
        dev = _resolve_active_device(state)
        track = str(state.get("track_name") or "Master").upper()[:14]
        dname = str(dev.get("name") or "DEVICE").upper()[:18]
        draw.ellipse([15, 29, 23, 37], fill=(88, 182, 255, 255))
        draw.text((28, 27), f"PUSH 3 OPTIONS MENU  ·  {track} / {dname}", fill=(242, 248, 255, 255), font=self._font_sm)
        # Live mini rainbow FFT pocket in header center-right
        self._draw_mini_rainbow_fft(draw, (486, 25, 654, 40), state, bars=16)
        self._text(draw, DISPLAY_WIDTH - 16, 28, "TURN KNOBS 1–8 · [OPTIONS] CLOSE", (252, 206, 88, 255), self._font_xs, align="right")
        draw.line([10, 42, DISPLAY_WIDTH - 11, 42], fill=(44, 54, 72, 255), width=1)

        # 8 Encoder-Aligned Option Tiles (x0 = i*120, y=46..151)
        items = _resolve_options_items(state)
        touched = list(state.get("touched_encoders") or [False] * 8)
        for i, it in enumerate(items):
            x0 = i * 120 + 6
            x1 = (i + 1) * 120 - 6
            y0, y1 = 46, 151
            cx = (x0 + x1) * 0.5
            acc = it["accent"]
            is_t = bool(touched[i]) if i < len(touched) else False

            tile_bg = (22, 28, 40, 250) if is_t else (15, 19, 28, 242)
            tile_ol = _rgb_rgba(acc, 255) if is_t else (48, 58, 76, 255)
            draw.rounded_rectangle([x0, y0, x1, y1], radius=5, fill=tile_bg, outline=tile_ol, width=2 if is_t else 1)
            # Top accent bar
            draw.rectangle([x0 + 3, y0 + 2, x1 - 3, y0 + 5], fill=_rgb_rgba(acc, 255))
            # Encoder badge & option title
            self._text(draw, x0 + 6, y0 + 9, f"E{i + 1}", _rgb_rgba(acc, 220), self._font_xxs, align="left")
            self._text(draw, cx + 4, y0 + 9, it["name"], (208, 218, 234, 255), self._font_xs, align="center")

            # Large crisp active value in center
            self._text(draw, cx, y0 + 34, str(it["value"])[:10], (255, 255, 255, 255) if is_t else _rgb_rgba(acc, 255), self._font_lg, align="center")

            # Bottom choice pills OR continuous bar
            choices = it.get("choices")
            if choices:
                n_ch = len(choices)
                short_map = {
                    "SINGLE": "SGL", "BOARD": "BRD", "CLOSE-UP": "CLS",
                    "ACTIVE": "ACTIVE", "BYPASSED": "BYPASS",
                    "SERIES": "SERIES", "A/B SPLIT": "A/B SPL",
                    "AUTO": "AUTO", "FILTER": "FLT", "XFADE": "XFD", "SPEED": "SPD",
                    "IN 1": "IN1", "IN 2": "IN2", "ST 1+2": "ST", "SYNTH": "SYN",
                    "LEARN": "LRN", "OFF": "OFF",
                }
                if n_ch <= 2:
                    pw = (x1 - x0 - 14) // 2
                    for ci, ch in enumerate(choices):
                        px0 = x0 + 5 + ci * (pw + 4)
                        active = (ch == it["value"])
                        draw.rounded_rectangle(
                            [px0, y1 - 30, px0 + pw, y1 - 8],
                            radius=3,
                            fill=_rgb_rgba(acc, 220) if active else (24, 28, 38, 255),
                            outline=_rgb_rgba(acc, 255) if active else (56, 64, 80, 255),
                        )
                        self._text(draw, px0 + pw * 0.5, y1 - 24, short_map.get(ch, ch[:6]), (8, 10, 14, 255) if active else (142, 152, 170, 255), self._font_xxs, align="center")
                else:
                    row_txt = "·".join(short_map.get(c, c[:4]) for c in choices)
                    self._text(draw, cx, y1 - 33, row_txt, (156, 168, 188, 255), self._font_xxs, align="center")
                    dot_gap = (x1 - x0 - 16) / max(1, n_ch)
                    for ci, ch in enumerate(choices):
                        dx0 = int(round(x0 + 8 + ci * dot_gap))
                        dx1 = int(round(dx0 + dot_gap - 4))
                        active = (ch == it["value"])
                        draw.rounded_rectangle([dx0, y1 - 17, dx1, y1 - 8], radius=2, fill=_rgb_rgba(acc, 255) if active else (34, 40, 52, 255))
            else:
                # Continuous bar + subtitle (PRESET / DRY/WET)
                sub = str(it.get("sub") or "")
                if sub:
                    self._text(draw, cx, y1 - 34, sub[:14], (164, 176, 196, 255), self._font_xxs, align="center")
                bar_x0, bar_x1 = x0 + 8, x1 - 8
                draw.rounded_rectangle([bar_x0, y1 - 18, bar_x1, y1 - 8], radius=3, fill=(26, 32, 44, 255), outline=(54, 64, 82, 255))
                fw = int(round((bar_x1 - bar_x0 - 2) * _clamp(it.get("norm", 0.5), 0.0, 1.0)))
                if fw > 0:
                    draw.rounded_rectangle([bar_x0 + 1, y1 - 17, bar_x0 + 1 + fw, y1 - 9], radius=2, fill=_rgb_rgba(acc, 255))

        return Image.alpha_composite(base, ov).convert("RGB")

    # ── 3. Full-Spectrum 960x160 Rainbow Audio Visualizer Mode ───────────────

    def _render_visualizer(self, state: Dict[str, Any]) -> np.ndarray:
        """Full-spectrum 960x160 Rainbow Visualizer across 5 styles: spectrum, spiral, plasma, vu, ripple."""
        cfg = _resolve_visualizer_cfg(state)
        style = cfg["style"]
        if style == "spiral":
            return self._render_vis_spiral(state, cfg)
        if style == "plasma":
            return self._render_vis_plasma(state, cfg)
        if style == "vu":
            return self._render_vis_vu(state, cfg)
        if style == "ripple":
            return self._render_vis_ripple(state, cfg)
        return self._render_vis_spectrum(state, cfg)

    def _draw_vis_hud_tag(self, draw: ImageDraw.ImageDraw, title: str, cfg: Dict[str, Any]) -> None:
        mirror_txt = "  ·  MIRROR" if cfg["mirror"] else ""
        txt = f"{title}{mirror_txt}"
        draw.rounded_rectangle([8, 4, 276, 19], radius=3, fill=(6, 8, 14, 196), outline=(72, 86, 112, 200), width=1)
        self._text(draw, 14, 7, txt[:34], (240, 246, 255, 255), self._font_xxs)

    def _render_vis_spectrum(self, state: Dict[str, Any], cfg: Dict[str, Any]) -> np.ndarray:
        """48 glowing rainbow FFT bars with crisp white peak-hold caps and reflection glow."""
        img = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (5, 6, 11, 255))
        ov = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        ov_draw = ImageDraw.Draw(ov)

        vis = state.get("visualizer") or {}
        bands = _extract_bands(state, count=48, gain=cfg["gain"], speed=cfg["speed"])
        if cfg["mirror"]:
            half = bands[:24]
            bands = list(reversed(half)) + half

        raw_peaks = vis.get("peaks")
        peaks = []
        for i in range(48):
            if isinstance(raw_peaks, (list, tuple)) and i < len(raw_peaks):
                pv = _clamp(float(raw_peaks[i]) * cfg["gain"], bands[i], 1.0)
            else:
                pv = _clamp(bands[i] + 0.04 + cfg["decay"] * 0.07, 0.06, 1.0)
            peaks.append(pv)

        floor_y = 124
        top_y = 14
        max_h = floor_y - top_y
        refl_h = 30

        # Subtle horizontal grid lines
        for frac in (0.25, 0.5, 0.75, 1.0):
            gy = int(round(floor_y - frac * max_h))
            draw.line([8, gy, DISPLAY_WIDTH - 9, gy], fill=(18, 22, 34, 255), width=1)
        draw.line([8, floor_y + 1, DISPLAY_WIDTH - 9, floor_y + 1], fill=(56, 68, 92, 255), width=1)

        margin_x = 12
        step = (DISPLAY_WIDTH - margin_x * 2) / 48.0
        bar_w = max(8, int(step) - 4)

        for i in range(48):
            bx = int(round(margin_x + i * step + 2))
            hue = (i / 48.0 + cfg["hue_shift"]) % 1.0
            rgb = _hsv_to_rgb(hue, cfg["sat"], cfg["bright"])
            dim = tuple(int(c * 0.45) for c in rgb)
            hot = tuple(min(255, int(c * 0.72 + 78)) for c in rgb)

            v = bands[i]
            bh = max(3, int(round(v * max_h)))
            by = floor_y - bh

            # Soft rainbow outer glow
            ov_draw.rounded_rectangle([bx - 2, by - 2, bx + bar_w + 2, floor_y], radius=3, fill=_rgb_rgba(rgb, 56))
            # Segmented/layered bright bar fill
            draw.rectangle([bx, by, bx + bar_w, floor_y], fill=_rgb_rgba(dim, 255))
            draw.rectangle([bx, by, bx + bar_w, min(floor_y, by + int(bh * 0.68))], fill=_rgb_rgba(rgb, 255))
            draw.rectangle([bx, by, bx + bar_w, min(floor_y, by + max(3, int(bh * 0.22)))], fill=_rgb_rgba(hot, 255))

            # Crisp white peak-hold cap
            pk_y = max(top_y, floor_y - int(round(peaks[i] * max_h)))
            ov_draw.rectangle([bx - 1, pk_y - 1, bx + bar_w + 1, pk_y + 3], fill=_rgb_rgba(rgb, 110))
            draw.rectangle([bx, pk_y, bx + bar_w, pk_y + 2], fill=(255, 255, 255, 255))

            # Reflection glow below floor line
            rh = max(2, int(round(v * refl_h)))
            ov_draw.rectangle([bx, floor_y + 3, bx + bar_w, floor_y + 3 + rh], fill=_rgb_rgba(rgb, 68))
            ov_draw.rectangle([bx, floor_y + 3, bx + bar_w, floor_y + 3 + max(1, rh // 2)], fill=_rgb_rgba(rgb, 108))

        img = Image.alpha_composite(img, ov)
        draw = ImageDraw.Draw(img)
        self._draw_vis_hud_tag(draw, "RAINBOW SPECTRUM · 48-BAND FFT", cfg)
        return np.asarray(img.convert("RGB"), dtype=np.uint8)

    def _render_vis_spiral(self, state: Dict[str, Any], cfg: Dict[str, Any]) -> np.ndarray:
        """Hypnotic HypnoMix multi-arm rainbow spiral rotating with phase & pulsing with bass."""
        img = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (5, 5, 12, 255))
        ov = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        ov_draw = ImageDraw.Draw(ov)

        bands = _extract_bands(state, count=48, gain=cfg["gain"], speed=cfg["speed"])
        bass = sum(bands[:8]) / 8.0
        t = cfg["phase"] * max(0.15, cfg["speed"])

        centers = [(DISPLAY_WIDTH * 0.28, DISPLAY_HEIGHT * 0.5), (DISPLAY_WIDTH * 0.72, DISPLAY_HEIGHT * 0.5)] if cfg["mirror"] else [(DISPLAY_WIDTH * 0.5, DISPLAY_HEIGHT * 0.5)]
        scale_x = 0.54 if cfg["mirror"] else 1.0

        for cx, cy in centers:
            # Pulsing bass concentric backdrop rings
            for ri in range(5):
                rr_x = (28 + ri * 84 + bass * 32) * scale_x
                rr_y = 14 + ri * 17 + bass * 10
                rcol = _hsv_to_rgb((cfg["hue_shift"] + ri * 0.16 + t * 0.08) % 1.0, cfg["sat"], cfg["bright"] * 0.7)
                ov_draw.ellipse([cx - rr_x, cy - rr_y, cx + rr_x, cy + rr_y], outline=_rgb_rgba(rcol, 55), width=2)

            # 6 hypnotic rainbow spiral arms radiating across widescreen LCD
            arms = 6
            segs = 44
            for a in range(arms):
                arm_ang = (a / arms) * math.tau + t * 1.3
                prev = None
                for s in range(segs):
                    u = s / float(segs - 1)
                    b_val = bands[min(47, s)]
                    theta = arm_ang + u * 5.2 + b_val * 0.45
                    rx = (10.0 + u * (450.0 + bass * 75.0)) * scale_x
                    ry = 5.0 + u * (74.0 + bass * 22.0)
                    px = cx + math.cos(theta) * rx
                    py = cy + math.sin(theta) * ry
                    hue = (u * 0.85 + a / arms + cfg["hue_shift"] - t * 0.12) % 1.0
                    col = _hsv_to_rgb(hue, cfg["sat"], cfg["bright"])
                    if prev is not None:
                        w_core = max(2, int(round(1.5 + b_val * 4.0)))
                        ov_draw.line([prev[0], prev[1], px, py], fill=_rgb_rgba(col, 95), width=w_core + 4)
                        draw.line([prev[0], prev[1], px, py], fill=_rgb_rgba(col, 255), width=w_core)
                    prev = (px, py)

            # Pulsing hypnotic core halo
            core_r = 12 + int(round(bass * 18))
            core_col = _hsv_to_rgb((cfg["hue_shift"] + t * 0.18) % 1.0, cfg["sat"], cfg["bright"])
            ov_draw.ellipse([cx - core_r * 2.2, cy - core_r * 1.4, cx + core_r * 2.2, cy + core_r * 1.4], fill=_rgb_rgba(core_col, 85))
            draw.ellipse([cx - core_r, cy - core_r * 0.72, cx + core_r, cy + core_r * 0.72], fill=_rgb_rgba(core_col, 255), outline=(255, 255, 255, 255), width=2)

        img = Image.alpha_composite(img, ov)
        draw = ImageDraw.Draw(img)
        self._draw_vis_hud_tag(draw, "HYPNOMIX RAINBOW SPIRAL", cfg)
        return np.asarray(img.convert("RGB"), dtype=np.uint8)

    def _render_vis_plasma(self, state: Dict[str, Any], cfg: Dict[str, Any]) -> np.ndarray:
        """Smooth psychedelic rainbow interference waves reacting to bands & hue_shift."""
        bands = _extract_bands(state, count=48, gain=cfg["gain"], speed=cfg["speed"])
        low_e = sum(bands[:12]) / 12.0
        mid_e = sum(bands[12:30]) / 18.0
        hi_e = sum(bands[30:]) / 18.0
        t = cfg["phase"] * max(0.15, cfg["speed"])

        xs = np.linspace(0.0, 1.0, DISPLAY_WIDTH, dtype=np.float32)[None, :]
        if cfg["mirror"]:
            xs = np.abs(xs - 0.5) * 2.0
        ys = np.linspace(0.0, 1.0, DISPLAY_HEIGHT, dtype=np.float32)[:, None]

        w1 = np.sin(xs * (7.5 + low_e * 3.0) + t * 1.4)
        w2 = np.sin(ys * (4.8 + mid_e * 2.5) - t * 1.1)
        w3 = np.sin((xs * 5.2 + ys * 3.6) + t * 0.9)
        dist = np.sqrt(((xs - 0.5) * 2.8) ** 2 + ((ys - 0.5) * 1.6) ** 2)
        w4 = np.sin(dist * (6.2 + hi_e * 3.5) - t * 1.9)
        field = (w1 + w2 + w3 + w4) * 0.25  # -1..1

        hue = np.mod(field * 0.55 + xs * 0.35 + cfg["hue_shift"] + t * 0.05, 1.0)
        val = np.clip((0.38 + 0.52 * (0.5 + 0.5 * np.sin(field * math.pi)) + low_e * 0.18) * cfg["bright"], 0.12, 1.0)
        rgb = _hsv_to_rgb_np(hue, cfg["sat"], val)

        img = Image.fromarray(rgb, mode="RGB").convert("RGBA")
        ov = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (0, 0, 0, 0))
        ov_draw = ImageDraw.Draw(ov)

        # Luminous audio-reactive interference ribbons slicing across plasma
        for wi in range(4):
            pts = []
            w_amp = (18.0 + (low_e if wi % 2 == 0 else mid_e) * 44.0)
            y_base = 34.0 + wi * 30.0
            for xi in range(0, DISPLAY_WIDTH + 1, 12):
                u = xi / float(DISPLAY_WIDTH)
                bu = bands[min(47, int(u * 47))]
                yy = y_base + math.sin(u * (8.0 + wi * 2.2) + t * (1.2 + wi * 0.35)) * w_amp * (0.55 + bu * 0.65)
                pts.append((xi, _clamp(yy, 6.0, DISPLAY_HEIGHT - 6.0)))
            rcol = _hsv_to_rgb((cfg["hue_shift"] + wi * 0.22 + 0.5) % 1.0, 0.75, 1.0)
            ov_draw.line(pts, fill=_rgb_rgba(rcol, 130), width=4)
            ov_draw.line(pts, fill=(255, 255, 255, 175), width=1)

        img = Image.alpha_composite(img, ov)
        draw = ImageDraw.Draw(img)
        self._draw_vis_hud_tag(draw, "RAINBOW PLASMA", cfg)
        return np.asarray(img.convert("RGB"), dtype=np.uint8)

    def _render_vis_vu(self, state: Dict[str, Any], cfg: Dict[str, Any]) -> np.ndarray:
        """Twin horizontal rainbow mastering bridge meters with crisp peak ticks."""
        img = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (7, 9, 14, 255))
        ov = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        ov_draw = ImageDraw.Draw(ov)

        vis = state.get("visualizer") or {}
        bands = _extract_bands(state, count=48, gain=cfg["gain"], speed=cfg["speed"])
        l_def = sum(bands[0::2]) / max(1, len(bands[0::2]))
        r_def = sum(bands[1::2]) / max(1, len(bands[1::2]))
        vu_l = _clamp(vis.get("vu_l", vis.get("left", l_def * 1.15)), 0.0, 1.0)
        vu_r = _clamp(vis.get("vu_r", vis.get("right", r_def * 1.15)), 0.0, 1.0)
        pk_l = _clamp(vis.get("peak_l", min(1.0, vu_l + 0.04 + cfg["decay"] * 0.08)), vu_l, 1.0)
        pk_r = _clamp(vis.get("peak_r", min(1.0, vu_r + 0.04 + cfg["decay"] * 0.08)), vu_r, 1.0)

        draw.rounded_rectangle([6, 4, DISPLAY_WIDTH - 7, DISPLAY_HEIGHT - 5], radius=6, fill=(10, 12, 19, 255), outline=(52, 62, 82, 255), width=1)
        self._draw_vis_hud_tag(draw, "RAINBOW MASTERING VU BRIDGE", cfg)

        db_l = -48.0 + vu_l * 48.0
        db_r = -48.0 + vu_r * 48.0
        self._text(draw, DISPLAY_WIDTH - 16, 7, f"L {db_l:+.1f} dB   ·   R {db_r:+.1f} dB", (236, 244, 255, 255), self._font_xs, align="right")

        bx0, bx1 = 44, DISPLAY_WIDTH - 22
        bw = bx1 - bx0
        segs = 48

        def draw_channel(lbl: str, y0: int, y1: int, val: float, peak: float, hue_bump: float) -> None:
            self._text(draw, 24, (y0 + y1) * 0.5 - 6, lbl, (242, 246, 252, 255), self._font_md, align="center")
            draw.rounded_rectangle([bx0 - 2, y0 - 2, bx1 + 2, y1 + 2], radius=4, fill=(14, 17, 25, 255), outline=(44, 52, 68, 255))
            seg_w = bw / segs
            if cfg["mirror"]:
                half = segs // 2
                lit_h = int(round(val * half))
                mid = bx0 + bw * 0.5
                for si in range(half):
                    hue = (si / half * 0.85 + cfg["hue_shift"] + hue_bump) % 1.0
                    col = _hsv_to_rgb(hue, cfg["sat"], cfg["bright"])
                    lit = si < lit_h
                    for side in (-1, 1):
                        sx0 = int(round(mid + side * si * seg_w)) if side > 0 else int(round(mid - (si + 1) * seg_w))
                        sx1 = int(round(sx0 + max(3.0, seg_w - 3.0)))
                        if lit:
                            ov_draw.rectangle([sx0 - 1, y0 - 1, sx1 + 1, y1 + 1], fill=_rgb_rgba(col, 64))
                            draw.rectangle([sx0, y0 + 1, sx1, y1 - 1], fill=_rgb_rgba(col, 255))
                        else:
                            draw.rectangle([sx0, y0 + 2, sx1, y1 - 2], fill=(24, 28, 38, 255))
                pk_off = peak * (bw * 0.5)
                draw.rectangle([mid + pk_off - 2, y0, mid + pk_off + 2, y1], fill=(255, 255, 255, 255))
                draw.rectangle([mid - pk_off - 2, y0, mid - pk_off + 2, y1], fill=(255, 255, 255, 255))
            else:
                lit_n = int(round(val * segs))
                for si in range(segs):
                    sx0 = int(round(bx0 + si * seg_w + 1))
                    sx1 = int(round(sx0 + max(3.0, seg_w - 3.0)))
                    hue = ((1.0 - si / segs) * 0.72 + cfg["hue_shift"] + hue_bump) % 1.0
                    col = _hsv_to_rgb(hue, cfg["sat"], cfg["bright"])
                    if si < lit_n:
                        ov_draw.rectangle([sx0 - 1, y0 - 1, sx1 + 1, y1 + 1], fill=_rgb_rgba(col, 68))
                        draw.rectangle([sx0, y0 + 1, sx1, y1 - 1], fill=_rgb_rgba(col, 255))
                    else:
                        draw.rectangle([sx0, y0 + 2, sx1, y1 - 2], fill=(24, 28, 38, 255))
                pk_x = int(round(bx0 + peak * bw))
                ov_draw.rectangle([pk_x - 3, y0 - 2, pk_x + 3, y1 + 2], fill=(255, 255, 255, 110))
                draw.rectangle([pk_x - 1, y0, pk_x + 2, y1], fill=(255, 255, 255, 255))

        draw_channel("L", 28, 62, vu_l, pk_l, 0.0)
        draw_channel("R", 88, 122, vu_r, pk_r, 0.08)

        # Center calibrated dB scale strip between L & R bars (y=68..82)
        db_ticks = ((-48, "-48"), (-36, "-36"), (-24, "-24"), (-18, "-18"), (-12, "-12"), (-6, "-6"), (-3, "-3"), (0, "0dB"))
        for dbv, lbl in db_ticks:
            u = (dbv + 48.0) / 48.0
            tx = int(round(bx0 + u * bw))
            draw.line([tx, 65, tx, 85], fill=(64, 76, 98, 255), width=1)
            self._text(draw, tx, 70, lbl, (158, 174, 198, 255), self._font_xxs, align="center")

        # Bottom Stereo Phase Correlation Strip (y=132..148)
        corr_x0, corr_x1 = 220, DISPLAY_WIDTH - 220
        corr_mid = (corr_x0 + corr_x1) * 0.5
        corr = _clamp(1.0 - abs(vu_l - vu_r) * 2.2, -1.0, 1.0)
        draw.rounded_rectangle([corr_x0, 134, corr_x1, 147], radius=3, fill=(14, 18, 26, 255), outline=(46, 56, 74, 255))
        self._text(draw, corr_x0 - 14, 136, "-1", (255, 92, 92, 255), self._font_xxs, align="right")
        self._text(draw, corr_x1 + 14, 136, "+1", (77, 255, 136, 255), self._font_xxs, align="left")
        cx = int(round(corr_mid + corr * ((corr_x1 - corr_x0) * 0.48)))
        draw.line([corr_mid, 134, corr_mid, 147], fill=(82, 94, 114, 255), width=1)
        draw.rounded_rectangle([min(int(corr_mid), cx), 136, max(int(corr_mid), cx) + 2, 145], radius=2, fill=(77, 255, 136, 255) if corr >= 0 else (255, 92, 92, 255))

        img = Image.alpha_composite(img, ov)
        return np.asarray(img.convert("RGB"), dtype=np.uint8)

    def _render_vis_ripple(self, state: Dict[str, Any], cfg: Dict[str, Any]) -> np.ndarray:
        """Concentric neon rainbow shockwaves radiating from active pad hits (`ripples`)."""
        img = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (5, 7, 13, 255))
        ov = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        ov_draw = ImageDraw.Draw(ov)

        # Subtle 8x8 Push 3 pad-matrix constellation backdrop
        for r in range(8):
            for c in range(8):
                px = 110 + c * 105
                py = 18 + r * 18
                draw.ellipse([px - 1, py - 1, px + 1, py + 1], fill=(32, 40, 58, 255))

        vis = state.get("visualizer") or {}
        raw_ripples = vis.get("ripples")
        ripples: List[Dict[str, float]] = []
        t = cfg["phase"] * max(0.15, cfg["speed"])

        color_hues = {
            "crimson": 0.0, "red": 0.0, "orange": 0.08, "amber": 0.11, "yellow": 0.16,
            "lime": 0.28, "emerald": 0.38, "green": 0.36, "teal": 0.48, "cyan": 0.54,
            "cobalt": 0.62, "blue": 0.64, "indigo": 0.70, "violet": 0.77, "magenta": 0.87,
        }
        if isinstance(raw_ripples, (list, tuple)) and len(raw_ripples) > 0:
            now_mono = time.monotonic()
            now_wall = time.time()
            for idx, rp in enumerate(raw_ripples[:16]):
                if isinstance(rp, dict):
                    if "col" in rp and "x" not in rp:
                        rx = 0.12 + (_clamp(rp.get("col", 0), 0, 7) / 7.0) * 0.76
                    else:
                        x_v = float(rp.get("x", 0.5))
                        rx = x_v / DISPLAY_WIDTH if x_v > 1.5 else _clamp(x_v, 0.0, 1.0)
                    if "row" in rp and "y" not in rp:
                        ry = 0.88 - (_clamp(rp.get("row", 0), 0, 7) / 7.0) * 0.76
                    else:
                        y_v = float(rp.get("y", 0.5))
                        ry = y_v / DISPLAY_HEIGHT if y_v > 1.5 else _clamp(y_v, 0.0, 1.0)
                    if any(k in rp for k in ("age", "progress", "r")):
                        age = _clamp(rp.get("age", rp.get("progress", rp.get("r", 0.35))), 0.02, 1.0)
                    elif "ts" in rp and isinstance(rp.get("ts"), (int, float)):
                        ts_v = float(rp["ts"])
                        if ts_v > 1e11:
                            elapsed = max(0.0, now_wall - ts_v / 1000.0)
                        elif ts_v > 1e8:
                            elapsed = max(0.0, now_wall - ts_v)
                        else:
                            elapsed = max(0.0, now_mono - ts_v)
                        age = _clamp(elapsed / 2.2, 0.04, 0.96)
                    else:
                        age = 0.32
                    if "hue" in rp:
                        rhue = float(rp["hue"])
                        if abs(rhue) > 1.0:
                            rhue = (rhue / 360.0) % 1.0
                    elif isinstance(rp.get("color"), str) and rp["color"].lower() in color_hues:
                        rhue = color_hues[rp["color"].lower()]
                    else:
                        rhue = (idx * 0.19) % 1.0
                    raw_en = rp.get("energy", rp.get("velocity", rp.get("vel", 0.9)))
                    en_f = float(raw_en) if isinstance(raw_en, (int, float)) else 0.9
                    energy = _clamp(en_f / 127.0 if en_f > 1.5 else en_f, 0.25, 1.4)
                    ripples.append({"x": rx, "y": ry, "age": age, "hue": rhue, "energy": energy})
        else:
            # Synthesize 5 lively rainbow pad shockwaves when idle
            bands = _extract_bands(state, count=16, gain=cfg["gain"], speed=cfg["speed"])
            for idx in range(5):
                age = (t * 0.32 + idx * 0.21) % 1.0
                rx = 0.14 + ((idx * 0.19 + 0.05 * math.sin(t + idx)) % 0.74)
                ry = 0.25 + 0.5 * abs(math.sin(idx * 1.7 + 0.4))
                ripples.append({"x": rx, "y": ry, "age": max(0.04, age), "hue": (idx * 0.2) % 1.0, "energy": 0.65 + bands[idx * 3 % 16] * 0.5})

        def draw_one_ripple(rx_px: float, ry_px: float, age: float, base_hue: float, energy: float) -> None:
            fade = max(0.26, (1.0 - age * 0.72) ** (0.75 + (1.0 - cfg["decay"]) * 0.7))
            max_rad = (165.0 + energy * 115.0) * max(0.55, cfg["gain"] * 0.88)
            for ring_i in range(3):
                r_age = age - ring_i * 0.13
                if r_age <= 0.01:
                    continue
                rad_x = r_age * max_rad
                rad_y = rad_x * 0.44
                hue = (base_hue + cfg["hue_shift"] + ring_i * 0.11 + age * 0.15) % 1.0
                col = _hsv_to_rgb(hue, cfg["sat"], cfg["bright"])
                alpha_outer = int(round(135 * fade * (1.0 - ring_i * 0.18)))
                alpha_core = int(round(255 * fade * (1.0 - ring_i * 0.15)))
                ov_draw.ellipse([rx_px - rad_x, ry_px - rad_y, rx_px + rad_x, ry_px + rad_y], outline=_rgb_rgba(col, alpha_outer), width=7)
                ov_draw.ellipse([rx_px - rad_x, ry_px - rad_y, rx_px + rad_x, ry_px + rad_y], outline=_rgb_rgba(col, alpha_core), width=2)
            # Epicenter flash while young
            if age < 0.5:
                flash = (1.0 - age / 0.5)
                c0 = _hsv_to_rgb((base_hue + cfg["hue_shift"]) % 1.0, cfg["sat"] * 0.45, 1.0)
                er = 5 + int(round(flash * 10))
                ov_draw.ellipse([rx_px - er, ry_px - er, rx_px + er, ry_px + er], fill=_rgb_rgba(c0, int(215 * flash)))
                draw.ellipse([rx_px - 3, ry_px - 3, rx_px + 3, ry_px + 3], fill=(255, 255, 255, 255))

        for rp in ripples:
            px = rp["x"] * DISPLAY_WIDTH
            py = rp["y"] * DISPLAY_HEIGHT
            draw_one_ripple(px, py, rp["age"], rp["hue"], rp["energy"])
            if cfg["mirror"]:
                draw_one_ripple(DISPLAY_WIDTH - px, py, rp["age"], (rp["hue"] + 0.5) % 1.0, rp["energy"])

        img = Image.alpha_composite(img, ov)
        draw = ImageDraw.Draw(img)
        self._draw_vis_hud_tag(draw, "PAD SHOCKWAVE RIPPLES", cfg)
        return np.asarray(img.convert("RGB"), dtype=np.uint8)

    # ── Stompbox Knob & Touch Overlay ────────────────────────────────────────

    def _draw_stompbox_knob_column(
        self,
        draw: ImageDraw.ImageDraw,
        *,
        x0: int,
        cx: int,
        param: Optional[Dict[str, Any]],
        accent: Tuple[int, int, int],
        touched: bool,
        col_idx: int,
        bypassed: bool,
    ) -> None:
        if col_idx > 0:
            draw.line([x0, 58, x0, DISPLAY_HEIGHT - 8], fill=(255, 255, 255) if touched else (40, 46, 56), width=1)

        if touched:
            draw.rounded_rectangle([x0 + 4, 58, x0 + 116, DISPLAY_HEIGHT - 6], radius=6, fill=(18, 22, 30), outline=accent, width=2)

        if not param:
            draw.text((cx - 10, 102), "---", fill=(90, 96, 106), font=self._font_sm)
            return

        name = str(param.get("n") or param.get("label") or param.get("name") or f"P{col_idx + 1}")[:12]
        val_txt = _format_param_value(param)
        norm = _param_norm(param)

        self._text(draw, cx, 61, name.upper(), (255, 255, 255) if touched else (218, 224, 232), self._font_sm, align="center")

        cy = 104
        r_outer = 24 if touched else 21
        r_cap = 16 if touched else 14

        bbox = [cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer]
        draw.arc(bbox, start=135, end=405, fill=(46, 52, 62), width=4)
        sweep_end = 135 + int(round(norm * 270))
        if sweep_end > 135:
            draw.arc(bbox, start=135, end=sweep_end, fill=accent, width=4)

        draw.ellipse([cx - r_cap, cy - r_cap, cx + r_cap, cy + r_cap], fill=(22, 25, 30), outline=(140, 148, 160) if touched else (84, 92, 104), width=2)
        draw.ellipse([cx - r_cap + 4, cy - r_cap + 4, cx + r_cap - 4, cy + r_cap - 4], fill=(34, 38, 46))

        angle_rad = math.radians(-225.0 + norm * 270.0)
        px = cx + math.cos(angle_rad) * (r_cap - 3)
        py = cy + math.sin(angle_rad) * (r_cap - 3)
        draw.line([cx, cy, px, py], fill=(255, 255, 255) if not bypassed else (150, 155, 162), width=2)

        self._text(draw, cx, 134, val_txt[:13], accent if touched else (238, 242, 248), self._font_md, align="center")

    def _draw_touch_overlay(
        self,
        draw: ImageDraw.ImageDraw,
        col_idx: int,
        param: Dict[str, Any],
        accent: Tuple[int, int, int],
        *,
        top_y: int = 8,
    ) -> None:
        """High-contrast capacitive-touch expanded readout card anchored over column."""
        box_w = 220
        bx0 = max(12, min(DISPLAY_WIDTH - box_w - 12, col_idx * 120 + 60 - box_w // 2))
        by0 = top_y
        bx1 = bx0 + box_w
        by1 = top_y + 48
        draw.rounded_rectangle([bx0, by0, bx1, by1], radius=6, fill=(8, 10, 14), outline=accent, width=2)
        name = str(param.get("n") or param.get("label") or f"PARAM {col_idx + 1}").upper()[:18]
        val_txt = _format_param_value(param)
        norm = _clamp(param["_norm"], 0.0, 1.0) if "_norm" in param else _param_norm(param)
        draw.text((bx0 + 10, by0 + 6), f"ENC {col_idx + 1} · {name}", fill=accent, font=self._font_sm)
        draw.text((bx0 + 10, by0 + 21), val_txt, fill=(255, 255, 255), font=self._font_xl)
        bar_x0, bar_x1 = bx0 + 10, bx1 - 10
        draw.rectangle([bar_x0, by1 - 8, bar_x1, by1 - 4], fill=(32, 38, 48))
        fill_x = bar_x0 + int(round((bar_x1 - bar_x0) * norm))
        draw.rectangle([bar_x0, by1 - 8, fill_x, by1 - 4], fill=accent)

    # ── Live Mini Visualizers (EQ Curve, GR Meter, P31 CRT Scope) ────────────

    def _draw_mini_eq(
        self,
        draw: ImageDraw.ImageDraw,
        rect: Tuple[int, int, int, int],
        device: Dict[str, Any],
        accent: Tuple[int, int, int],
    ) -> None:
        x0, y0, x1, y1 = rect
        draw.rectangle([x0, y0, x1, y1], fill=(7, 13, 24), outline=(42, 74, 118))
        mid_y = (y0 + y1) // 2
        draw.line([x0 + 2, mid_y, x1 - 2, mid_y], fill=(28, 52, 86), width=1)
        for gx in range(1, 4):
            px = x0 + int((x1 - x0) * gx / 4)
            draw.line([px, y0 + 2, px, y1 - 2], fill=(20, 38, 66), width=1)
        params = device.get("params") or []
        low = _find_param(params, ("low", "bass"), 0.0, fallback_idx=0)
        mid = _find_param(params, ("mid", "bell"), 0.0, fallback_idx=1)
        high = _find_param(params, ("high", "air"), 0.0, fallback_idx=2)
        pts = []
        w = x1 - x0 - 4
        h = (y1 - y0 - 6) * 0.48
        for i in range(0, w + 1, 4):
            u = i / max(1, w)
            db = (
                low * (1.0 / (1.0 + math.exp((u - 0.22) * 14.0)))
                + mid * math.exp(-((u - 0.52) ** 2) / 0.03)
                + high * (1.0 / (1.0 + math.exp(-(u - 0.78) * 14.0)))
            )
            clamped = _clamp(db, -15.0, 15.0)
            py = mid_y - (clamped / 15.0) * h
            pts.append((x0 + 2 + i, py))
        if len(pts) >= 2:
            # Subtle tinted polygon fill + bright curve + colored band dots
            draw.polygon([(x0 + 2, mid_y)] + pts + [(x1 - 2, mid_y)], fill=(18, 48, 86))
            draw.line(pts, fill=accent, width=2)
            for u_dot, dcol in ((0.18, (88, 182, 255)), (0.52, (252, 206, 88)), (0.82, (192, 136, 255))):
                di = min(len(pts) - 1, int(round(u_dot * (len(pts) - 1))))
                dx, dy = pts[di]
                draw.ellipse([dx - 2.5, dy - 2.5, dx + 2.5, dy + 2.5], fill=dcol, outline=(255, 255, 255))
        draw.text((x0 + 6, y0 + 2), "EQ CURVE", fill=(136, 196, 248), font=self._font_xxs)

    def _draw_mini_gr(
        self,
        draw: ImageDraw.ImageDraw,
        rect: Tuple[int, int, int, int],
        state: Dict[str, Any],
        accent: Tuple[int, int, int],
    ) -> None:
        x0, y0, x1, y1 = rect
        draw.rectangle([x0, y0, x1, y1], fill=(14, 12, 10), outline=(92, 68, 32))
        gr_db = abs(float(state.get("gr_db") if state.get("gr_db") is not None else 3.5))
        gr_norm = _clamp(gr_db / 18.0, 0.0, 1.0)
        draw.text((x0 + 6, y0 + 2), f"GR -{gr_db:.1f} dB", fill=accent, font=self._font_xxs)
        bar_x0, bar_x1 = x0 + 6, x1 - 6
        bar_y0, bar_y1 = y0 + 13, y0 + 25
        draw.rectangle([bar_x0, bar_y0, bar_x1, bar_y1], fill=(28, 24, 20), outline=(72, 58, 36))
        segs = 22
        lit_n = int(round(gr_norm * segs))
        sw = (bar_x1 - bar_x0 - 2) / segs
        for si in range(segs):
            sx1 = int(round(bar_x1 - 1 - si * sw))
            sx0 = int(round(sx1 - max(2.0, sw - 2.0)))
            c = ((255, 82, 72) if si > 15 else accent) if si < lit_n else (40, 34, 28)
            draw.rectangle([sx0, bar_y0 + 1, sx1, bar_y1 - 1], fill=c)
        # Mini scrolling GR trace strip along bottom pocket
        ty0, ty1 = y0 + 28, y1 - 3
        phase = float(state.get("phase") or 0.0)
        pts = []
        for i in range(28):
            u = i / 27.0
            gv = gr_norm * (0.45 + 0.55 * abs(math.sin(phase * 2.0 + u * 7.5)))
            pts.append((bar_x0 + u * (bar_x1 - bar_x0), ty0 + gv * (ty1 - ty0)))
        if len(pts) >= 2:
            draw.line(pts, fill=(255, 168, 56), width=1)

    def _draw_mini_crt_scope(
        self,
        draw: ImageDraw.ImageDraw,
        rect: Tuple[int, int, int, int],
        state: Dict[str, Any],
        *,
        accent: Optional[Tuple[int, int, int]] = None,
    ) -> None:
        x0, y0, x1, y1 = rect
        draw.rectangle([x0, y0, x1, y1], fill=P31_BG, outline=P31_GRID)
        mid_y = (y0 + y1) // 2
        draw.line([x0 + 2, mid_y, x1 - 2, mid_y], fill=P31_GRID, width=1)
        samples = state.get("scope")
        w = x1 - x0 - 4
        amp = (y1 - y0 - 8) * 0.44
        pts = []
        pts2 = []
        phase = float(state.get("phase") or 0.0)
        if isinstance(samples, (list, tuple)) and len(samples) >= 8:
            n = len(samples)
            for i in range(0, w, 3):
                idx = min(n - 1, int((i / max(1, w)) * n))
                s = _clamp(samples[idx], -1.0, 1.0)
                s2 = _clamp(float(samples[(idx + n // 4) % n]) * 0.65, -1.0, 1.0)
                pts.append((x0 + 2 + i, mid_y - s * amp))
                pts2.append((x0 + 2 + i, mid_y - s2 * amp))
        else:
            for i in range(0, w, 3):
                u = (i / max(1, w)) * 2.0 * math.pi * 2.5 + phase
                s = 0.65 * math.sin(u) + 0.25 * math.sin(u * 2.0 + 0.6)
                s2 = 0.45 * math.cos(u * 0.7 - phase * 0.5)
                pts.append((x0 + 2 + i, mid_y - s * amp))
                pts2.append((x0 + 2 + i, mid_y - s2 * amp))
        if len(pts2) >= 2:
            draw.line(pts2, fill=accent if (accent and accent != P31_CORE) else (64, 212, 240), width=1)
        if len(pts) >= 2:
            draw.line(pts, fill=P31_CORE, width=2)
        draw.text((x0 + 6, y0 + 2), "P31 CRT", fill=P31_HOT, font=self._font_xxs)

    # ── 3b. Click-and-Hold Drum Pad Sound Editor LCD View ────────────────────

    def _render_drum_editor(self, state: Dict[str, Any]) -> np.ndarray:
        """Native 960x160 Drum Pad Sound Editor (y=20..39 header, y=40..115 stage, y=117..156 knobs)."""
        de = state.get("drum_editor") or {}
        th = _resolve_drum_editor_theme(de)
        acc = th["accent"]
        hot = th["hot"]
        page, items, dsp = _resolve_drum_editor_params(state)

        arr = _make_anodized_backdrop(th["top"], th["bottom"])
        img = Image.fromarray(arr, mode="RGB").convert("RGBA")
        ov = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        ov_draw = ImageDraw.Draw(ov)

        pad_label = str(de.get("pad_label") or de.get("pad_id") or "808 SUB").upper()[:14]
        kit_name = str(de.get("kit") or state.get("drum_kit") or "Modern Club").upper()[:15]

        # Header Bar (y=20..39)
        draw.rectangle([0, 19, DISPLAY_WIDTH - 1, 39], fill=(9, 11, 17, 245))
        draw.line([0, 39, DISPLAY_WIDTH - 1, 39], fill=_rgb_rgba(acc, 160), width=1)
        # Left anodized pad pill
        draw.rounded_rectangle([6, 21, 258, 37], radius=4, fill=_rgb_rgba(th["top"], 255), outline=_rgb_rgba(acc, 255), width=1)
        draw.ellipse([13, 26, 21, 34], fill=_rgb_rgba(acc, 255))
        self._text(draw, 26, 24, f"DRUM EDIT · {pad_label}", (252, 254, 255, 255), self._font_sm)

        # 3 Clickable Page Pills (1: TONE | 2: DRUM BUSS | 3: MPE & FX)
        page_boxes = ((268, 376), (382, 514), (520, 646))
        for pi, (px0, px1) in enumerate(page_boxes):
            active = (pi == page)
            draw.rounded_rectangle(
                [px0, 21, px1, 37],
                radius=4,
                fill=_rgb_rgba(acc, 255) if active else (18, 22, 32, 255),
                outline=_rgb_rgba(acc, 255) if active else (58, 66, 82, 255),
                width=1,
            )
            self._text(draw, (px0 + px1) * 0.5, 25, DRUM_EDITOR_PAGE_TITLES[pi], (9, 11, 16, 255) if active else (186, 196, 214, 255), self._font_xs, align="center")

        # Kit badge (x=654..848)
        draw.rounded_rectangle([654, 21, 848, 37], radius=4, fill=(14, 18, 26, 255), outline=(64, 74, 92, 255), width=1)
        self._text(draw, 751, 25, f"KIT: {kit_name}", (216, 226, 242, 255), self._font_xs, align="center")

        # [× BACK] button (x=856..954)
        draw.rounded_rectangle([856, 21, 954, 37], radius=4, fill=(88, 20, 28, 255), outline=(255, 92, 102, 255), width=1)
        self._text(draw, 905, 25, "× BACK", (255, 240, 242, 255), self._font_xs, align="center")

        # ── Main Visual Stage (y=41..115) ────────────────────────────────────
        # Left Half (x=8..474, y=42..114): Synthesized Drum Transient + Decay Envelope Waveform
        lx0, ly0, lx1, ly1 = 8, 42, 474, 114
        draw.rounded_rectangle([lx0, ly0, lx1, ly1], radius=4, fill=(8, 10, 15, 255), outline=_rgb_rgba(acc, 130), width=1)
        pl, pr, pt, pb = lx0 + 8, lx1 - 8, ly0 + 13, ly1 - 11
        pw, ph = max(40, pr - pl), max(20, pb - pt)
        mid_y = pt + ph * 0.5
        amp = ph * 0.46

        # Time grid
        for gx_u, glbl in ((0.0, "0ms"), (0.2, "60ms"), (0.45, "250ms"), (0.72, "600ms"), (1.0, "1.5s")):
            gx = int(round(pl + gx_u * pw))
            draw.line([gx, pt, gx, pb], fill=(24, 30, 42, 255), width=1)
            al = "left" if gx_u <= 0.01 else ("right" if gx_u >= 0.99 else "center")
            self._text(draw, gx, pb + 2, glbl, (116, 130, 152, 255), self._font_xxs, align=al)
        draw.line([pl, mid_y, pr, mid_y], fill=(38, 46, 62, 255), width=1)

        # Synthesize live drum transient + pitch-swept body + boom tail + snap burst
        tune_ratio = 2.0 ** (dsp["tune"] / 12.0)
        tau = 0.08 + dsp["decay_n"] * 0.58 + dsp["boom_n"] * 0.22
        base_cycles = 5.5 * tune_ratio
        env_top = []
        env_bot = []
        wave_pts = []
        n_pts = 128
        for i in range(n_pts + 1):
            u = i / n_pts
            px = pl + u * pw
            # Attack punch spike + exponential decay tail
            attack_env = min(1.0, u / 0.015)
            body_env = math.exp(-u / tau)
            boom_env = dsp["boom_n"] * 0.42 * math.exp(-u / (tau * 1.45)) * min(1.0, u / 0.08)
            punch_env = dsp["punch_n"] * 0.55 * math.exp(-u / 0.045)
            total_env = _clamp(attack_env * (body_env * 0.72 + boom_env + punch_env), 0.0, 1.0)
            # Instantaneous phase with pitch-env sweep
            p_sweep = 1.0 + dsp["penv_n"] * 4.2 * math.exp(-u / 0.075)
            phase_w = u * math.tau * base_cycles * (0.55 + 0.45 * p_sweep)
            sig = math.sin(phase_w)
            # Snap high-freq noise crackle near transient
            snap_n = dsp["snap_n"] * 0.48 * math.exp(-u / 0.11) * math.sin(i * 19.7 + dsp["tune"])
            val = (sig + snap_n) * total_env
            if dsp["drive_n"] > 0.05:
                k = 1.0 + dsp["drive_n"] * 3.8
                val = math.tanh(val * k) / max(0.3, math.tanh(k))
            if dsp["crush_n"] > 0.12:
                q_steps = max(3.0, 14.0 - dsp["crush_n"] * 10.5)
                val = round(val * q_steps) / q_steps
            env_top.append((px, mid_y - total_env * amp))
            env_bot.append((px, mid_y + total_env * amp))
            wave_pts.append((px, mid_y - _clamp(val, -1.0, 1.0) * amp))

        # Envelope shroud + glowing synthesized drum waveform
        ov_draw.polygon(env_top + list(reversed(env_bot)), fill=_rgb_rgba(acc, 44))
        draw.line(env_top, fill=_rgb_rgba(acc, 130), width=1)
        draw.line(env_bot, fill=_rgb_rgba(acc, 110), width=1)
        ov_draw.line(wave_pts, fill=_rgb_rgba(acc, 115), width=4)
        draw.line(wave_pts, fill=_rgb_rgba(hot, 255), width=2)

        # Transient Attack Marker
        tr_x = int(round(pl + (0.025 + dsp["punch_n"] * 0.03) * pw))
        draw.line([tr_x, pt, tr_x, pb], fill=(255, 240, 138, 220), width=1)
        draw.ellipse([tr_x - 3, pt + 1, tr_x + 3, pt + 7], fill=(255, 240, 138, 255))
        self._text(draw, lx0 + 8, ly0 + 2, f"TRANSIENT + DECAY WAVE  ·  {_fmt_ms(dsp['decay_ms'])}  ·  PUNCH {int(round(dsp['punch_n'] * 100))}%", _rgb_rgba(hot, 255), self._font_xxs)

        # Right Half (x=482..952, y=42..114): Filter+Drive+Drum Buss Curve (or MPE X/Y/Z Gauges + Curve on Page 2)
        rx0, ry0, rx1, ry1 = 482, 42, DISPLAY_WIDTH - 8, 114
        draw.rounded_rectangle([rx0, ry0, rx1, ry1], radius=4, fill=(8, 10, 15, 255), outline=_rgb_rgba(acc, 130), width=1)

        if page == 2:
            # Page 2: Glowing MPE X/Y/Z Expression Gauge Bars (left 62%) + Morph Filter Curve (right 38%)
            gx0, gx1 = rx0 + 8, rx0 + 286
            self._text(draw, gx0, ry0 + 2, "MPE 3D PAD EXPRESSION DEPTH", _rgb_rgba(hot, 255), self._font_xxs)
            gauges = (
                ("X · GLIDE BEND", dsp["mx_n"], f"±{int(round(dsp['mx_st']))}st", (252, 206, 88)),
                ("Y · TIMBRE SLIDE", dsp["my_n"], f"{int(round(dsp['my_n'] * 100))}%", (72, 228, 255)),
                ("Z · PRESS / BUZZ", dsp["mz_n"], f"{int(round(dsp['mz_n'] * 100))}%", P31_CORE),
            )
            for gi, (glbl, gval, gtxt, gcol) in enumerate(gauges):
                gy = ry0 + 15 + gi * 19
                self._text(draw, gx0, gy, glbl, (214, 224, 238, 255), self._font_xxs)
                self._text(draw, gx1, gy, gtxt, _rgb_rgba(gcol, 255), self._font_xxs, align="right")
                draw.rounded_rectangle([gx0, gy + 9, gx1, gy + 15], radius=2, fill=(22, 28, 38, 255))
                gw = max(2, int(round((gx1 - gx0) * gval)))
                ov_draw.rectangle([gx0, gy + 8, gx0 + gw, gy + 16], fill=_rgb_rgba(gcol, 70))
                draw.rounded_rectangle([gx0, gy + 9, gx0 + gw, gy + 15], radius=2, fill=_rgb_rgba(gcol, 255))

            # Compact Morph / Filter preview on right pocket of Page 2
            fx0, fy0, fx1, fy1 = rx0 + 294, ry0 + 14, rx1 - 8, ry1 - 8
            self._text(draw, fx0, ry0 + 2, f"MORPH {int(round(dsp['morph_n'] * 100))}%", (188, 132, 255, 255), self._font_xxs)
            self._draw_drum_filter_curve(draw, ov_draw, (fx0, fy0, fx1, fy1), dsp, (188, 132, 255))
        else:
            # Page 0 & Page 1: Full-width Filter + Drive + Drum Buss Frequency/Saturation Curve
            self._text(
                draw,
                rx0 + 8,
                ry0 + 2,
                f"DRUM BUSS + FILTER  ·  {_fmt_hz(dsp['filt_hz'])}  Q {int(round(dsp['res_n'] * 100))}%  DRV {int(round(dsp['drive_n'] * 100))}%  BOOM {int(round(dsp['boom_n'] * 100))}%",
                _rgb_rgba(hot, 255),
                self._font_xxs,
            )
            self._draw_drum_filter_curve(draw, ov_draw, (rx0 + 8, ry0 + 13, rx1 - 8, ry1 - 11), dsp, acc, show_ticks=True)

        img = Image.alpha_composite(img, ov)
        draw = ImageDraw.Draw(img)

        # ── Bottom 8-Knob Strip (y=117..156) ─────────────────────────────────
        draw.rounded_rectangle([6, 117, DISPLAY_WIDTH - 7, 156], radius=4, fill=(9, 12, 18, 248), outline=(56, 64, 80, 255), width=1)
        touched = list(state.get("touched_encoders") or [False] * 8)
        while len(touched) < 8:
            touched.append(False)

        active_touch = None
        for col in range(8):
            x0 = col * 120
            it = items[col]
            is_t = bool(touched[col])
            if is_t:
                active_touch = col
            if col > 0:
                draw.line([x0, 119, x0, 154], fill=(40, 46, 58, 255), width=1)
            if is_t:
                draw.rounded_rectangle([x0 + 2, 118, x0 + 118, 155], radius=3, fill=(24, 30, 42, 255), outline=_rgb_rgba(acc, 255), width=1)
            kx, ky, kr = x0 + 21, 137, 12
            norm = _clamp(it["norm"], 0.0, 1.0)
            draw.arc([kx - kr, ky - kr, kx + kr, ky + kr], start=135, end=405, fill=(44, 52, 64, 255), width=3)
            sw_end = 135 + int(round(norm * 270))
            if sw_end > 135:
                draw.arc([kx - kr, ky - kr, kx + kr, ky + kr], start=135, end=sw_end, fill=_rgb_rgba(acc, 255), width=3)
            draw.ellipse([kx - 7, ky - 7, kx + 7, ky + 7], fill=(20, 24, 32, 255), outline=(126, 136, 152, 255), width=1)
            ang = math.radians(-225.0 + norm * 270.0)
            draw.line([kx, ky, kx + math.cos(ang) * 6.2, ky + math.sin(ang) * 6.2], fill=(255, 255, 255, 255), width=1)
            self._text(draw, x0 + 39, 122, it["n"], (255, 255, 255, 255) if is_t else (196, 206, 222, 255), self._font_xs)
            self._text(draw, x0 + 39, 136, it["val"][:9], _rgb_rgba(acc, 255) if is_t else (246, 250, 255, 255), self._font_md)

        if active_touch is not None:
            it = items[active_touch]
            self._draw_touch_overlay(
                draw,
                active_touch,
                {"n": it["n"], "v": it["val"], "min": 0, "max": 1, "unit": "", "_norm": it["norm"]},
                acc,
                top_y=45,
            )

        return np.asarray(img.convert("RGB"), dtype=np.uint8)

    def _draw_drum_filter_curve(
        self,
        draw: ImageDraw.ImageDraw,
        ov_draw: ImageDraw.ImageDraw,
        rect: Tuple[int, int, int, int],
        dsp: Dict[str, float],
        accent: Tuple[int, int, int],
        *,
        show_ticks: bool = False,
    ) -> None:
        fl, ft, fr, fb = rect
        fw, fh = max(24, fr - fl), max(16, fb - ft)
        base_y = ft + fh * 0.54
        fc = dsp["filt_hz"]
        q_val = 0.72 + dsp["res_n"] * 5.2
        boom = dsp["boom_n"]
        tone = dsp["tone_n"] - 0.5
        damp = dsp["damp_n"]
        drive = dsp["drive_n"]

        for gx_u, lbl in ((0.0, "40"), (0.25, "180"), (0.5, "800"), (0.75, "3.5k"), (1.0, "16k")):
            gx = int(round(fl + gx_u * fw))
            draw.line([gx, ft, gx, fb], fill=(22, 28, 38, 255), width=1)
            if show_ticks:
                al = "left" if gx_u <= 0.01 else ("right" if gx_u >= 0.99 else "center")
                self._text(draw, gx, fb + 2, lbl, (116, 130, 152, 255), self._font_xxs, align=al)
        draw.line([fl, base_y, fr, base_y], fill=(38, 46, 62, 255), width=1)

        pts = []
        for i in range(65):
            u = i / 64.0
            f = 40.0 * ((18000.0 / 40.0) ** u)
            r = f / max(40.0, fc)
            lp_mag = 1.0 / math.sqrt((1.0 - r * r) ** 2 + (r / q_val) ** 2)
            db = 20.0 * math.log10(max(1e-4, lp_mag))
            # Sub-65Hz Drum Buss Boom boost
            db += boom * 11.0 * math.exp(-((math.log2(f / 58.0)) * 1.4) ** 2)
            # Spectral Tone tilt + HF Damp rolloff
            db += tone * 9.0 * (u * 2.0 - 1.0) - damp * 12.0 * (u ** 2.2)
            db = _clamp(db, -22.0, 18.0)
            py = _clamp(base_y - (db / 22.0) * (fh * 0.52), ft + 2, fb - 1)
            pts.append((fl + u * fw, py))

        # Drive/saturation warm harmonic glow overlay under curve
        fill_col = (255, 112, 68, int(52 + drive * 68)) if drive > 0.25 else _rgb_rgba(accent, 64)
        ov_draw.polygon([(fl, fb)] + pts + [(fr, fb)], fill=fill_col)
        ov_draw.line(pts, fill=_rgb_rgba(accent, 115), width=4)
        draw.line(pts, fill=_rgb_rgba(accent, 255), width=2)

        # Cutoff dot
        cu = _clamp(math.log(fc / 40.0) / math.log(18000.0 / 40.0), 0.0, 1.0)
        cx = fl + cu * fw
        ci = min(len(pts) - 1, int(round(cu * (len(pts) - 1))))
        cy = pts[ci][1]
        draw.line([cx, ft, cx, fb], fill=_rgb_rgba(accent, 130), width=1)
        ov_draw.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill=_rgb_rgba(accent, 110))
        draw.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=(255, 255, 255, 255))

    # ── 4. Looper Mode (Grid/Freeform + Live Instrument/Source + Per-Slot Badges + Hold-to-Delete) ──

    def _render_looper(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((24, 30, 40), (10, 12, 18))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        looper = state.get("looper") or {}
        slots = looper.get("slots") or [{"slot": i, "name": f"LOOP {i + 1}", "state": "empty", "bars": 4, "phase": 0.0, "level": 0.85} for i in range(8)]
        tempo = float(looper.get("tempo") or state.get("tempo") or 120.0)
        timing_mode = str(looper.get("timing_mode") or "grid").lower().strip()
        is_freeform = (timing_mode == "freeform")
        master_dur = looper.get("master_duration_s")
        ff_bpm = looper.get("freeform_bpm")
        sel = int(looper.get("selected_slot") or 0)
        src_lbl, src_col = _resolve_looper_live_source(state)
        cyc_lbl, cyc_col = _normalize_looper_cycle(looper)
        bands = _extract_bands(state, count=32)

        # Header Bar: Title | Timing Pill | Live Instrument/Source Badge | Input FFT | Cycle Badge
        draw.rectangle([4, 4, DISPLAY_WIDTH - 5, 34], fill=(12, 15, 22), outline=(64, 74, 92))
        draw.ellipse([12, 15, 20, 23], fill=(58, 228, 122) if is_freeform else (88, 212, 246))
        draw.text((25, 11), "LOOPER", fill=(246, 248, 252), font=self._font_lg)

        # Active Timing Mode Pill (x=108..286): GRID 120 BPM vs FREEFORM · M:3.84s
        if is_freeform:
            tm_col = (58, 228, 122)
            if isinstance(master_dur, (int, float)) and float(master_dur) > 0:
                tm_txt = f"FREEFORM · M:{float(master_dur):.2f}s"
            elif isinstance(ff_bpm, (int, float)) and float(ff_bpm) > 0:
                tm_txt = f"FREEFORM · ~{int(round(float(ff_bpm)))}BPM"
            else:
                tm_txt = "FREEFORM · READY"
        else:
            tm_col = (88, 182, 255)
            bpm_s = f"{int(round(tempo))}" if abs(tempo - round(tempo)) < 0.05 else f"{tempo:.1f}"
            tm_txt = f"GRID {bpm_s} BPM"
        draw.rounded_rectangle([108, 8, 286, 30], radius=4, fill=(16, 22, 32), outline=tm_col, width=1)
        self._text(draw, 197, 13, tm_txt[:22], tm_col, self._font_sm, align="center")

        # Active Live Instrument / Source Badge (x=292..614)
        draw.rounded_rectangle([292, 8, 614, 30], radius=4, fill=(18, 20, 30), outline=src_col, width=1)
        draw.ellipse([300, 15, 308, 23], fill=src_col)
        self._text(draw, 314, 13, src_lbl[:34], src_col, self._font_sm, align="left")

        # Live input rainbow FFT pocket (x=620..802, y=8..30)
        self._draw_mini_rainbow_fft(draw, (620, 8, 802, 30), state, bars=16, label="IN")

        # Active Cycle Mode Badge (REC→PLAY vs REC→OVDB, x=808..948)
        draw.rounded_rectangle([808, 8, DISPLAY_WIDTH - 12, 30], radius=4, fill=(18, 22, 30), outline=cyc_col, width=1)
        self._text(draw, 878, 13, cyc_lbl, cyc_col, self._font_sm, align="center")

        state_colors = {
            "recording": (244, 58, 68),
            "armed": (244, 92, 68),
            "overdubbing": (248, 162, 42),
            "playing": (58, 228, 122),
            "muted": (72, 136, 246),
            "stopped": (96, 146, 212),
            "empty": (64, 70, 82),
        }
        state_labels = {"recording": "REC", "armed": "ARM", "overdubbing": "OVDB", "playing": "PLAY", "muted": "MUTE", "stopped": "STOP", "empty": "EMPTY"}

        for i in range(8):
            s = slots[i] if i < len(slots) else {"name": f"L{i + 1}", "state": "empty", "bars": 4, "phase": 0.0, "level": 0.85}
            x0 = i * 120
            cx = x0 + 60
            cy = 94
            st = str(s.get("state") or "empty")
            col = state_colors.get(st, (96, 104, 118))
            hold_p = _clamp(s.get("hold_progress") or 0.0, 0.0, 1.0)
            holding = hold_p > 0.0

            card_bg = (42, 12, 16) if holding else ((18, 22, 32) if i == sel else (14, 17, 24))
            card_ol = (255, 52, 68) if holding else (col if i == sel else (42, 48, 60))
            draw.rounded_rectangle([x0 + 4, 38, x0 + 116, 154], radius=6, fill=card_bg, outline=card_ol, width=2 if (i == sel or holding) else 1)

            # Top slot row: Left = L1 · 4B (grid) or L1 · 2× (freeform), Right = colored source micro-badge
            if is_freeform:
                mult = max(1, int(s.get("multiplier") or 1))
                slot_hdr = f"L{i + 1} · {mult}×"
                hdr_col = (255, 220, 224) if holding else (120, 246, 168)
            else:
                slot_hdr = f"L{i + 1} · {int(s.get('bars', 4))}B"
                hdr_col = (255, 220, 224) if holding else (230, 236, 244)
            self._text(draw, x0 + 9, 43, slot_hdr, hdr_col, self._font_sm, align="left")

            # Per-slot colored source micro-badge (DRM | SYN | IN1 | IN2 | ST | ALL)
            sb_txt, sb_col = _resolve_looper_slot_badge(s, looper)
            draw.rounded_rectangle([x0 + 79, 41, x0 + 111, 54], radius=3, fill=(20, 24, 34), outline=sb_col, width=1)
            self._text(draw, x0 + 95, 43, sb_txt, sb_col, self._font_xxs, align="center")

            # Outer Crimson Hold-to-Delete Countdown Arc when hold_progress > 0!
            if holding:
                r_h = 31
                draw.ellipse([cx - r_h, cy - r_h, cx + r_h, cy + r_h], outline=(96, 22, 30), width=4)
                h_end = -90 + int(round(max(0.05, hold_p) * 360))
                draw.arc([cx - r_h, cy - r_h, cx + r_h, cy + r_h], start=-90, end=h_end, fill=(255, 42, 62), width=5)

            # Main Loop-ring progress arc
            r = 24
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(38, 44, 56), width=5)
            phase = _clamp(s.get("phase") or 0.0, 0.0, 1.0)
            if st != "empty":
                for wi in range(12):
                    ang = -math.pi / 2 + (wi / 12.0) * math.tau
                    bval = bands[(i * 4 + wi) % 32]
                    r_in = 14.5
                    r_out = 15.5 + bval * 6.0
                    draw.line(
                        [cx + math.cos(ang) * r_in, cy + math.sin(ang) * r_in, cx + math.cos(ang) * r_out, cy + math.sin(ang) * r_out],
                        fill=tuple(int(c * 0.72) for c in col),
                        width=2,
                    )
                draw.ellipse([cx - 14, cy - 14, cx + 14, cy + 14], fill=card_bg)
                end_deg = -90 + int(round(max(0.04, phase) * 360))
                draw.arc([cx - r, cy - r, cx + r, cy + r], start=-90, end=end_deg, fill=col, width=5)

            lbl_txt = f"{int(round(hold_p * 100))}%" if holding else state_labels.get(st, st[:4].upper())
            self._text(draw, cx, cy - 5, lbl_txt, (255, 96, 108) if holding else col, self._font_sm, align="center")

            if holding:
                draw.rounded_rectangle([x0 + 10, 132, x0 + 110, 149], radius=3, fill=(226, 28, 44), outline=(255, 168, 174), width=1)
                self._text(draw, cx, 136, "HOLD CLR", (255, 255, 255), self._font_sm, align="center")
            else:
                lvl = int(round(_clamp(s.get("level", 0.85), 0.0, 1.0) * 100))
                self._text(draw, cx, 136, f"LVL {lvl}%", (182, 190, 204), self._font_xs, align="center")

        return np.asarray(img, dtype=np.uint8)

    # ── 5. DJ Performance Mode (Dual Deck HUD + Waveforms + Active FX) ───────

    def _render_dj(self, state: Dict[str, Any]) -> np.ndarray:
        theme = STOMPBOX_THEMES["entrancer"]
        arr = _make_anodized_backdrop(theme["top"], theme["bottom"])
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)

        dj = state.get("dj") or {}
        deck_a = dj.get("A") or {"bpm": 128.0, "playing": False, "eqLow": 0.5, "eqMid": 0.5, "eqHigh": 0.5, "filter": 0.5}
        deck_b = dj.get("B") or {"bpm": 128.0, "playing": False, "eqLow": 0.5, "eqMid": 0.5, "eqHigh": 0.5, "filter": 0.5}
        xf = _clamp(dj.get("crossfader") or 0.0, -1.0, 1.0)
        active_fx = list(state.get("active_dj_fx") or [])
        phase = float(state.get("phase") or 0.0)

        # Top dual-deck HUD
        draw.rectangle([6, 6, DISPLAY_WIDTH - 7, 52], fill=(10, 12, 16), outline=(218, 172, 68))
        draw.text((16, 11), f"DECK A {float(deck_a.get('bpm', 128)):.1f} {'▶' if deck_a.get('playing') else '■'}", fill=(74, 218, 242), font=self._font_md)
        self._text(draw, DISPLAY_WIDTH - 16, 11, f"DECK B {float(deck_b.get('bpm', 128)):.1f} {'▶' if deck_b.get('playing') else '■'}", (236, 108, 216), self._font_md, align="right")

        # Vivid Dual-Deck Mini Waveforms filling header pockets beside crossfader!
        self._draw_mini_waveform(draw, (176, 9, 378, 30), (74, 218, 242), phase, playing=bool(deck_a.get("playing", True)), seed=0.3)
        self._draw_mini_waveform(draw, (582, 9, 784, 30), (236, 108, 216), phase, playing=bool(deck_b.get("playing", True)), seed=2.1)

        # Crossfader bar center
        draw.rectangle([390, 14, 570, 26], fill=(28, 32, 42), outline=(120, 128, 144))
        xf_x = int(round(480 + xf * 84))
        draw.rectangle([xf_x - 8, 10, xf_x + 8, 30], fill=(248, 204, 88))

        fx_txt = ("TOUCH FX: " + " · ".join(active_fx[:4]).upper()) if active_fx else "64 PADS ARMED · TOUCH FX + HOT CUES + LOOPS + STEMS"
        draw.text((16, 35), fx_txt[:74], fill=(252, 206, 88) if active_fx else (182, 174, 152), font=self._font_xs)
        # Mini Master Rainbow FFT pocket on right of Touch FX strip
        self._draw_mini_rainbow_fft(draw, (756, 33, DISPLAY_WIDTH - 14, 49), state, bars=16)

        knobs = [
            {"n": "A LOW", "v": round(float(deck_a.get("eqLow", 0.5)) * 100), "min": 0, "max": 100, "unit": "%"},
            {"n": "A MID", "v": round(float(deck_a.get("eqMid", 0.5)) * 100), "min": 0, "max": 100, "unit": "%"},
            {"n": "A HIGH", "v": round(float(deck_a.get("eqHigh", 0.5)) * 100), "min": 0, "max": 100, "unit": "%"},
            {"n": "A FILT", "v": round(float(deck_a.get("filter", 0.5)) * 100), "min": 0, "max": 100, "unit": "%"},
            {"n": "B LOW", "v": round(float(deck_b.get("eqLow", 0.5)) * 100), "min": 0, "max": 100, "unit": "%"},
            {"n": "B MID", "v": round(float(deck_b.get("eqMid", 0.5)) * 100), "min": 0, "max": 100, "unit": "%"},
            {"n": "B HIGH", "v": round(float(deck_b.get("eqHigh", 0.5)) * 100), "min": 0, "max": 100, "unit": "%"},
            {"n": "B FILT", "v": round(float(deck_b.get("filter", 0.5)) * 100), "min": 0, "max": 100, "unit": "%"},
        ]
        touched = list(state.get("touched_encoders") or [False] * 8)
        for col, kp in enumerate(knobs):
            c_acc = (74, 218, 242) if col < 4 else (236, 108, 216)
            self._draw_stompbox_knob_column(
                draw, x0=col * 120, cx=col * 120 + 60, param=kp, accent=c_acc,
                touched=bool(touched[col]) if col < len(touched) else False, col_idx=col, bypassed=False,
            )
        return np.asarray(img, dtype=np.uint8)

    # ── 6. 8-Channel Mixer Mode (Live VU Bridge + Master Rainbow FFT) ────────

    def _render_mixer(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((24, 28, 36), (10, 12, 16))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        tracks = list(state.get("tracks") or [])
        draw.rectangle([4, 4, DISPLAY_WIDTH - 5, 28], fill=(12, 15, 22), outline=(62, 70, 86))
        draw.text((14, 9), "HYPNOMIX 8-CHANNEL MIXER · LIVE VU BRIDGE", fill=(240, 244, 250), font=self._font_md)
        # Fill open header pocket with Master Bus Rainbow FFT spectrum
        self._draw_mini_rainbow_fft(draw, (520, 7, DISPLAY_WIDTH - 12, 25), state, bars=28, label="MST")

        for i in range(8):
            x0 = i * 120
            tr = tracks[i] if i < len(tracks) else {"name": f"Track {i + 1}", "vol_db": -6.0, "meter": 0.45, "mute": False, "solo": False, "pan": 0.0}
            draw.rounded_rectangle([x0 + 4, 32, x0 + 116, 154], radius=4, fill=(16, 19, 26), outline=(52, 58, 72))
            draw.text((x0 + 10, 38), str(tr.get("name", f"TR {i + 1}"))[:11].upper(), fill=(236, 240, 246), font=self._font_sm)
            meter = _clamp(tr.get("meter", 0.35), 0.0, 1.0)
            mx0, my0, my1 = x0 + 46, 56, 130
            draw.rectangle([mx0, my0, mx0 + 12, my1], fill=(22, 26, 34))
            draw.rectangle([mx0 + 16, my0, mx0 + 28, my1], fill=(22, 26, 34))
            mh = int(round((my1 - my0) * meter))
            if mh > 0:
                c = (242, 72, 72) if meter > 0.88 else ((248, 196, 52) if meter > 0.7 else (68, 232, 132))
                draw.rectangle([mx0 + 1, my1 - mh, mx0 + 11, my1 - 1], fill=c)
                draw.rectangle([mx0 + 17, my1 - mh, mx0 + 27, my1 - 1], fill=c)
            # Side pocket mini Pan Arc (left) + M/S badges (right)
            pan = _clamp(tr.get("pan", 0.0), -1.0, 1.0)
            px, py = x0 + 24, 78
            draw.arc([px - 10, py - 10, px + 10, py + 10], start=135, end=405, fill=(52, 60, 74), width=2)
            p_ang = math.radians(-90.0 + pan * 135.0)
            draw.line([px, py, px + math.cos(p_ang) * 8, py + math.sin(p_ang) * 8], fill=(88, 182, 255), width=2)
            self._text(draw, px, 93, "PAN", (118, 130, 150), self._font_xxs, align="center")

            is_m = bool(tr.get("mute"))
            is_s = bool(tr.get("solo"))
            draw.rounded_rectangle([x0 + 84, 62, x0 + 108, 78], radius=3, fill=(214, 136, 32) if is_m else (28, 32, 42), outline=(248, 168, 52) if is_m else (52, 58, 72))
            self._text(draw, x0 + 96, 65, "M", (10, 12, 16) if is_m else (120, 128, 144), self._font_xs, align="center")
            draw.rounded_rectangle([x0 + 84, 84, x0 + 108, 100], radius=3, fill=(56, 196, 236) if is_s else (28, 32, 42), outline=(88, 212, 246) if is_s else (52, 58, 72))
            self._text(draw, x0 + 96, 87, "S", (10, 12, 16) if is_s else (120, 128, 144), self._font_xs, align="center")

            db = float(tr.get("vol_db", 0.0))
            draw.text((x0 + 10, 136), f"{db:+.1f} dB", fill=(182, 192, 208), font=self._font_xs)
        return np.asarray(img, dtype=np.uint8)

    # ── 7. MPE Expressive Synth Mode (Patch/Category + Scale/Key + 8 Synth Knobs) ──

    def _render_mpe(self, state: Dict[str, Any]) -> np.ndarray:
        synth = state.get("synth") or {}
        mpe = state.get("mpe") or {}
        cat_lbl, cat_th = _resolve_synth_category_style(synth)
        acc = cat_th["accent"]
        arr = _make_anodized_backdrop(cat_th["top"], cat_th["bottom"])
        img = Image.fromarray(arr, mode="RGB").convert("RGBA")
        ov = Image.new("RGBA", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        ov_draw = ImageDraw.Draw(ov)

        patch_name = str(synth.get("patch_name") or synth.get("patch") or synth.get("preset") or "Sub 808 Glide")[:24]
        root = str(synth.get("scale_root") or mpe.get("scale_root") or "A").upper()
        scale = str(synth.get("scale_name") or mpe.get("scale_name") or "Minor").upper()
        octv = int(synth.get("octave") if synth.get("octave") is not None else (mpe.get("octave") if mpe.get("octave") is not None else 3))
        in_key_raw = synth.get("in_key") if "in_key" in synth else mpe.get("in_key")
        layout_mode = str(synth.get("layout_mode") or mpe.get("layout_mode") or ("IN KEY" if in_key_raw is not False else "CHROMATIC")).upper()
        pb_rng = int(mpe.get("pitch_bend_range", 48))
        pb = _clamp(mpe.get("pitch_bend") or 0.0, -1.0, 1.0)
        slide = _clamp(mpe.get("slide") or 0.0, 0.0, 1.0)
        pres = _clamp(mpe.get("pressure") or 0.0, 0.0, 1.0)
        page, items, sp_dsp = _resolve_mpe_synth_params(state)

        # Header Bar (y=6..54): Category + Patch Name | Scale/Root/Mode/Octave Badge | Category Harmonic Visualizer
        draw.rounded_rectangle([8, 6, DISPLAY_WIDTH - 9, 54], radius=5, fill=(10, 10, 18, 240), outline=_rgb_rgba(acc, 230), width=1)

        # MPE badge pill + Category · Patch Name
        draw.rounded_rectangle([16, 11, 60, 28], radius=4, fill=_rgb_rgba(acc, 255))
        self._text(draw, 38, 15, "MPE", (10, 10, 16, 255), self._font_sm, align="center")
        draw.text((68, 12), f"{cat_lbl} · {patch_name}", fill=(250, 248, 255, 255), font=self._font_lg)

        if synth.get("editor_open"):
            draw.rounded_rectangle([476, 12, 574, 27], radius=3, fill=(24, 20, 40, 255), outline=_rgb_rgba(acc, 220), width=1)
            self._text(draw, 525, 15, f"SYNTH P{page + 1}/3", _rgb_rgba(acc, 255), self._font_xs, align="center")

        # Scale + Root + Mode + Octave badge (e.g. A MINOR · IN KEY · OCT 3)
        scale_badge = f"{root} {scale} · {layout_mode} · OCT {octv}"
        draw.rounded_rectangle([16, 33, 356, 49], radius=3, fill=(18, 16, 32, 255), outline=_rgb_rgba(acc, 160), width=1)
        self._text(draw, 24, 36, scale_badge[:34], _rgb_rgba(acc, 255), self._font_sm)
        self._text(draw, 366, 36, f"MPE PB ±{pb_rng} ST · CC74", (186, 194, 214, 255), self._font_xs)

        # Vivid Category-Colored Harmonic + Filter Pocket (x=586..942, y=10..50)
        vx0, vy0, vx1, vy1 = 586, 10, DISPLAY_WIDTH - 16, 50
        draw.rounded_rectangle([vx0, vy0, vx1, vy1], radius=4, fill=(7, 9, 16, 255), outline=_rgb_rgba(acc, 160), width=1)
        bands = _extract_bands(state, count=22, gain=1.08)
        bw = (vx1 - vx0 - 10) / 22.0
        base_h = float(cat_th.get("hue", 0.76))
        for bi in range(22):
            bx = int(round(vx0 + 5 + bi * bw))
            bh = max(3, int(round(bands[bi] * (vy1 - vy0 - 8))))
            bcol = _hsv_to_rgb((base_h + (bi / 22.0) * 0.28 - 0.1) % 1.0, 0.92, 0.98)
            dim = tuple(int(c * 0.44) for c in bcol)
            by = vy1 - 3 - bh
            draw.rectangle([bx, by, bx + max(2, int(bw) - 2), vy1 - 3], fill=_rgb_rgba(dim, 255))
            draw.rectangle([bx, by, bx + max(2, int(bw) - 2), min(vy1 - 3, by + max(3, bh // 2))], fill=_rgb_rgba(bcol, 255))
            draw.rectangle([bx, max(vy0 + 2, by - 2), bx + max(2, int(bw) - 2), by], fill=(255, 255, 255, 255))
        # Live resonant filter contour over harmonic pocket
        f_pts = []
        fc = sp_dsp["cutoff_hz"]
        qv = 0.75 + sp_dsp["res_n"] * 4.5
        for fi in range(36):
            u = fi / 35.0
            freq = 40.0 * ((18000.0 / 40.0) ** u)
            rr = freq / max(40.0, fc)
            mag = 1.0 / math.sqrt((1.0 - rr * rr) ** 2 + (rr / qv) ** 2)
            db = _clamp(20.0 * math.log10(max(1e-4, mag)), -20.0, 14.0)
            py = _clamp((vy0 + vy1) * 0.52 - (db / 20.0) * ((vy1 - vy0) * 0.4), vy0 + 3, vy1 - 3)
            f_pts.append((vx0 + 4 + u * (vx1 - vx0 - 8), py))
        ov_draw.line(f_pts, fill=(255, 255, 255, 210), width=2)

        # 3 Live MPE Expression Bars (y=60..110)
        bars = [
            ("PRESSURE (Z)", pres, P31_CORE),
            ("SLIDE (Y · CC74)", slide, (84, 212, 248)),
            ("GLIDE BEND (X)", (pb + 1.0) * 0.5, (248, 182, 68)),
        ]
        for idx, (lbl, val, col) in enumerate(bars):
            bx0 = 12 + idx * 314
            draw.rounded_rectangle([bx0, 60, bx0 + 304, 110], radius=5, fill=(10, 12, 20, 236), outline=(72, 64, 96, 255))
            draw.text((bx0 + 10, 66), lbl, fill=(236, 236, 248, 255), font=self._font_sm)
            self._text(draw, bx0 + 294, 66, f"{int(round(val * 100))}%", _rgb_rgba(col, 255), self._font_sm, align="right")
            draw.rounded_rectangle([bx0 + 10, 86, bx0 + 294, 101], radius=3, fill=(24, 28, 38, 255))
            fw = int(round(284 * _clamp(val, 0.0, 1.0)))
            if fw > 0:
                ov_draw.rectangle([bx0 + 10, 85, bx0 + 10 + fw, 102], fill=_rgb_rgba(col, 72))
                draw.rounded_rectangle([bx0 + 10, 86, bx0 + 10 + fw, 101], radius=3, fill=_rgb_rgba(col, 255))

        img = Image.alpha_composite(img, ov)
        draw = ImageDraw.Draw(img)

        # Bottom Compact 8-Knob Live Synth Parameter Strip (y=116..155)
        draw.rounded_rectangle([6, 116, DISPLAY_WIDTH - 7, 155], radius=4, fill=(9, 11, 18, 246), outline=(56, 62, 82, 255), width=1)
        touched = list(state.get("touched_encoders") or [False] * 8)
        for col in range(8):
            x0 = col * 120
            it = items[col]
            is_t = bool(touched[col]) if col < len(touched) else False
            if col > 0:
                draw.line([x0, 118, x0, 153], fill=(40, 46, 60, 255), width=1)
            if is_t:
                draw.rounded_rectangle([x0 + 2, 117, x0 + 118, 154], radius=3, fill=(24, 22, 40, 255), outline=_rgb_rgba(acc, 255), width=1)
            kx, ky, kr = x0 + 20, 136, 11
            norm = _clamp(it["norm"], 0.0, 1.0)
            draw.arc([kx - kr, ky - kr, kx + kr, ky + kr], start=135, end=405, fill=(44, 50, 64, 255), width=3)
            sw_end = 135 + int(round(norm * 270))
            if sw_end > 135:
                draw.arc([kx - kr, ky - kr, kx + kr, ky + kr], start=135, end=sw_end, fill=_rgb_rgba(acc, 255), width=3)
            draw.ellipse([kx - 6, ky - 6, kx + 6, ky + 6], fill=(20, 22, 32, 255), outline=(126, 134, 152, 255), width=1)
            ang = math.radians(-225.0 + norm * 270.0)
            draw.line([kx, ky, kx + math.cos(ang) * 5.5, ky + math.sin(ang) * 5.5], fill=(255, 255, 255, 255), width=1)
            self._text(draw, x0 + 36, 121, it["n"], (255, 255, 255, 255) if is_t else (196, 206, 224, 255), self._font_xs)
            self._text(draw, x0 + 36, 135, it["val"][:9], _rgb_rgba(acc, 255) if is_t else (246, 248, 255, 255), self._font_md)

        return np.asarray(img.convert("RGB"), dtype=np.uint8)

    # ── 8. Session / Clip Launcher Mode ──────────────────────────────────────

    def _render_session(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((20, 28, 38), (9, 12, 18))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        phase = float(state.get("phase") or 0.0)
        draw.rectangle([4, 4, DISPLAY_WIDTH - 5, 28], fill=(10, 14, 20), outline=(66, 84, 108))
        draw.text((14, 9), "HYPNOMIX SESSION CLIP LAUNCHER · 8×8 MATRIX", fill=(240, 246, 252), font=self._font_md)
        # Fill open header right pocket with Master Rainbow FFT spectrum
        self._draw_mini_rainbow_fft(draw, (526, 7, DISPLAY_WIDTH - 12, 25), state, bars=28, hue_offset=0.25, label="LIVE")

        tracks = list(state.get("tracks") or [])
        for i in range(8):
            x0 = i * 120
            tr = tracks[i] if i < len(tracks) else {"name": f"Track {i + 1}", "clip": f"Clip {i + 1}", "playing": i % 2 == 0}
            playing = bool(tr.get("playing"))
            draw.rounded_rectangle([x0 + 4, 34, x0 + 116, 152], radius=5, fill=(16, 22, 30), outline=(68, 232, 132) if playing else (52, 62, 76), width=2 if playing else 1)
            draw.text((x0 + 10, 42), str(tr.get("name", f"TR {i + 1}"))[:11].upper(), fill=(238, 242, 248), font=self._font_sm)
            draw.rounded_rectangle([x0 + 10, 66, x0 + 110, 114], radius=4, fill=(24, 68, 46) if playing else (28, 34, 44), outline=(68, 232, 132) if playing else (64, 72, 86))
            draw.text((x0 + 16, 84), ("▶ " if playing else "■ ") + str(tr.get("clip", "Empty"))[:9], fill=(246, 250, 248), font=self._font_sm)
            # Bottom clip audio waveform strip in open slot pocket
            self._draw_mini_waveform(draw, (x0 + 10, 120, x0 + 110, 146), (68, 232, 132) if playing else (86, 102, 126), phase, playing=playing, seed=i * 0.9)
        return np.asarray(img, dtype=np.uint8)

    # ── 9. Pedalboard Multi-Pedal Board & Parallel Split View ────────────────

    def _render_pedalboard_board(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((22, 24, 30), (10, 12, 16))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)

        pb = state.get("pedalboard") or {}
        parallel = bool(pb.get("parallel_split"))
        pmix = float(pb.get("parallel_mix", 0.5))
        devices = list(state.get("devices") or [])
        if not devices:
            devices = [
                {"name": "ACE EQ", "kind": "eq", "on": True, "params": [{"n": "Low", "v": 2, "min": -15, "max": 15}]},
                {"name": "ACE Compressor", "kind": "comp", "on": True, "params": [{"n": "Thresh", "v": -18, "min": -48, "max": 0}]},
                {"name": "HypnoDrive", "kind": "sat", "on": True, "params": [{"n": "Drive", "v": 58, "min": 0, "max": 100}]},
                {"name": "Shimmer Reverb", "kind": "reverb", "on": True, "params": [{"n": "Wet", "v": 34, "min": 0, "max": 100}]},
            ]
        sel_idx = int(state.get("selected_device_idx") or 0)
        track_name = str(state.get("track_name") or "Master").upper()[:16]

        draw.rectangle([4, 4, DISPLAY_WIDTH - 5, 28], fill=(10, 12, 18), outline=(72, 82, 98))
        mode_tag = f"PARALLEL A/B ({int(round(pmix * 100))}% WET)" if parallel else "SERIES CHAIN"
        draw.text((14, 9), f"PEDALBOARD · {track_name} · {mode_tag}", fill=(244, 246, 252), font=self._font_md)
        # Vivid mini rainbow FFT pocket in header
        self._draw_mini_rainbow_fft(draw, (486, 7, 684, 25), state, bars=18)
        draw.text((698, 10), "SHIFT+◀/▶ REORDER · TAP TO ZOOM", fill=(248, 198, 86), font=self._font_xs)

        count = min(4, len(devices))
        card_w = 204
        gap = 34
        start_x = 18
        for i in range(4):
            x0 = start_x + i * (card_w + gap)
            x1 = x0 + card_w
            y0, y1 = 36, 150
            if i >= count:
                # Fill empty board pocket with live colorful chain analyzer plate
                draw.rounded_rectangle([x0, y0, x1, y1], radius=8, fill=(14, 17, 24), outline=(52, 62, 78), width=1)
                self._text(draw, (x0 + x1) * 0.5, y0 + 10, f"SLOT {i + 1} · CHAIN METER", (134, 148, 170), self._font_xs, align="center")
                self._draw_mini_rainbow_fft(draw, (x0 + 12, y0 + 28, x1 - 12, y1 - 14), state, bars=16, hue_offset=i * 0.15)
                continue

            d = devices[i]
            cat = classify_stompbox_category(d)
            theme = STOMPBOX_THEMES.get(cat, STOMPBOX_THEMES["eq"])
            bypassed = (d.get("on") is False)
            is_sel = (i == sel_idx)
            bg = (30, 34, 40) if bypassed else theme["top"]
            ol = (255, 255, 255) if is_sel else (theme["accent"] if not bypassed else (82, 86, 94))
            draw.rounded_rectangle([x0, y0, x1, y1], radius=8, fill=bg, outline=ol, width=2 if is_sel else 1)

            if i < count - 1:
                cy = 92
                cable_col = (77, 255, 136) if parallel else (246, 178, 52)
                draw.line([x1, cy, x1 + gap, cy], fill=cable_col, width=4)
                draw.ellipse([x1 - 4, cy - 4, x1 + 4, cy + 4], fill=(220, 226, 236))
                draw.ellipse([x1 + gap - 4, cy - 4, x1 + gap + 4, cy + 4], fill=(220, 226, 236))
            if parallel and i < count - 1:
                draw.line([x0 + 20, 154, x1 + gap + 20, 154], fill=(84, 212, 248), width=2)

            draw.text((x0 + 10, y0 + 8), str(d.get("name", f"FX {i + 1}")).upper()[:16], fill=(252, 254, 255), font=self._font_md)
            led_c = theme["led"] if not bypassed else (56, 60, 68)
            draw.ellipse([x1 - 22, y0 + 10, x1 - 10, y0 + 22], fill=led_c, outline=(240, 244, 250))

            params = list(d.get("params") or [])[:3]
            for ki, kp in enumerate(params):
                kx = x0 + 34 + ki * 64
                ky = y0 + 54
                nrm = _param_norm(kp)
                draw.ellipse([kx - 14, ky - 14, kx + 14, ky + 14], fill=(18, 22, 28), outline=theme["accent"] if not bypassed else (96, 102, 112), width=2)
                ang = math.radians(-225.0 + nrm * 270.0)
                draw.line([kx, ky, kx + math.cos(ang) * 11, ky + math.sin(ang) * 11], fill=(255, 255, 255), width=2)
                self._text(draw, kx, ky + 17, str(kp.get("n", ""))[:6].upper(), (224, 230, 240), self._font_xs, align="center")

            fx, fy = (x0 + x1) // 2, y1 - 16
            draw.ellipse([fx - 10, fy - 10, fx + 10, fy + 10], fill=(186, 194, 206), outline=(56, 62, 72), width=2)
            draw.ellipse([fx - 5, fy - 5, fx + 5, fy + 5], fill=(238, 242, 248))

        return np.asarray(img, dtype=np.uint8)

    # ── 10. MPE X/Y/Pressure Touch-FX Morph Radar ────────────────────────────

    def _render_morph(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((34, 18, 58), (12, 8, 22))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        morph = state.get("morph") or {}
        mx = _clamp(morph.get("x", 0.5), 0.0, 1.0)
        my = _clamp(morph.get("y", 0.25), 0.0, 1.0)
        mz = _clamp(morph.get("z", 0.0), 0.0, 1.0)
        active = bool(morph.get("active"))

        draw.rectangle([6, 6, DISPLAY_WIDTH - 7, 32], fill=(10, 8, 18), outline=(188, 132, 255))
        draw.text((16, 11), "PUSH 3 MPE X/Y/Z TOUCH-FX MORPH PAD", fill=(248, 244, 255), font=self._font_md)
        # Vivid rainbow FFT pocket in header
        self._draw_mini_rainbow_fft(draw, (430, 9, 682, 29), state, bars=22, hue_offset=0.72)
        self._text(draw, DISPLAY_WIDTH - 16, 12, "● MORPHING LIVE" if active else "TOUCH ANY PAD TO MORPH", (77, 255, 136) if active else (178, 168, 204), self._font_xs, align="right")

        rx0, ry0, rx1, ry1 = 16, 38, 420, 152
        draw.rectangle([rx0, ry0, rx1, ry1], fill=P31_BG, outline=P31_GRID, width=2)
        cx_mid, cy_mid = (rx0 + rx1) // 2, (ry0 + ry1) // 2
        draw.line([rx0 + 4, cy_mid, rx1 - 4, cy_mid], fill=P31_GRID, width=1)
        draw.line([cx_mid, ry0 + 4, cx_mid, ry1 - 4], fill=P31_GRID, width=1)
        px = int(round(rx0 + 12 + mx * (rx1 - rx0 - 24)))
        py = int(round(ry1 - 12 - my * (ry1 - ry0 - 24)))
        draw.line([rx0 + 4, py, rx1 - 4, py], fill=(56, 178, 108), width=1)
        draw.line([px, ry0 + 4, px, ry1 - 4], fill=(56, 178, 108), width=1)
        rad = 8 + int(round(mz * 16))
        draw.ellipse([px - rad - 6, py - rad - 6, px + rad + 6, py + rad + 6], outline=(84, 212, 248), width=1)
        draw.ellipse([px - rad, py - rad, px + rad, py + rad], outline=P31_HOT, width=2)
        draw.ellipse([px - 5, py - 5, px + 5, py + 5], fill=P31_CORE)
        draw.text((rx0 + 8, ry0 + 4), "LP+WET", fill=(104, 226, 248), font=self._font_xs)
        draw.text((rx1 - 52, ry0 + 4), "HP+WET", fill=(236, 120, 224), font=self._font_xs)

        filt_pct = int(round((mx * 2.0 - 1.0) * 100))
        bars = [
            ("X · FILTER SWEEP", mx, f"{filt_pct:+d}%", (84, 212, 248)),
            ("Y · REVERB / WASHOUT", my, f"{int(round(my * 100))}%", (188, 132, 255)),
            ("Z · PRESSURE / STUTTER", mz, f"{int(round(mz * 100))}%", P31_CORE),
        ]
        for idx, (lbl, val, vtxt, col) in enumerate(bars):
            by0 = 40 + idx * 38
            draw.rounded_rectangle([442, by0, 944, by0 + 32], radius=5, fill=(14, 12, 24), outline=(72, 58, 102))
            draw.text((454, by0 + 4), lbl, fill=(230, 226, 246), font=self._font_xs)
            self._text(draw, 932, by0 + 4, vtxt, col, self._font_sm, align="right")
            draw.rectangle([454, by0 + 18, 932, by0 + 26], fill=(28, 24, 42))
            draw.rectangle([454, by0 + 18, 454 + int(round(478 * val)), by0 + 26], fill=col)

        return np.asarray(img, dtype=np.uint8)

    # ── 11. Hands-Free AI Mix Review Approval LCD ────────────────────────────

    def _render_review(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((20, 32, 46), (10, 14, 22))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        rev = state.get("review") or {}
        findings = list(rev.get("findings") or [])
        idx = max(0, min(max(0, len(findings) - 1), int(rev.get("index", 0))))
        cur = findings[idx] if findings else {"title": "No Mix Findings", "track": "Master", "category": "Review", "detail": "Run Scan Mix to inspect AI recommendations", "amount": 75, "decision": "pending"}
        amt = int(rev.get("amount", cur.get("amount", 75)))
        ab = bool(rev.get("ab_bypass"))
        dec = str(cur.get("decision") or "pending").upper()
        dec_col = (58, 228, 122) if dec == "APPROVED" else ((242, 72, 72) if dec == "DECLINED" else (246, 198, 62))

        draw.rectangle([6, 6, DISPLAY_WIDTH - 7, 32], fill=(10, 14, 22), outline=(88, 182, 255))
        draw.text((16, 11), f"AI MIX REVIEW  •  FINDING {idx + 1} / {max(1, len(findings))}", fill=(246, 250, 255), font=self._font_md)
        # Live A/B audio-reactive FFT pocket in header
        self._draw_mini_rainbow_fft(draw, (414, 9, 646, 29), state, bars=20, muted=ab, label="BYP" if ab else "FX")
        self._text(draw, DISPLAY_WIDTH - 16, 12, f"{dec}  {'[A/B BYPASS]' if ab else '[PROCESSED]'}", dec_col, self._font_xs, align="right")

        draw.rounded_rectangle([16, 40, 620, 150], radius=6, fill=(12, 16, 26), outline=dec_col, width=2)
        draw.text((28, 48), str(cur.get("title", "Mix Finding"))[:42], fill=(252, 254, 255), font=self._font_lg)
        draw.text((28, 72), f"TRACK: {str(cur.get('track', 'Master')).upper()}   •   {str(cur.get('category', 'MIX')).upper()}", fill=(88, 182, 255), font=self._font_sm)
        draw.text((28, 94), str(cur.get("detail", ""))[:68], fill=(196, 206, 222), font=self._font_sm)
        draw.rounded_rectangle([28, 118, 168, 142], radius=4, fill=(36, 68, 86) if not ab else (112, 78, 22))
        draw.text((52, 124), "PAD 1-2: A/B", fill=(244, 248, 252), font=self._font_xs)
        draw.rounded_rectangle([182, 118, 372, 142], radius=4, fill=(22, 92, 54))
        draw.text((214, 124), "PAD 3-5: APPROVE", fill=(244, 255, 246), font=self._font_xs)
        draw.rounded_rectangle([386, 118, 576, 142], radius=4, fill=(108, 26, 34))
        draw.text((418, 124), "PAD 6-8: DECLINE", fill=(255, 242, 244), font=self._font_xs)

        self._draw_stompbox_knob_column(
            draw, x0=640, cx=700,
            param={"n": "AMOUNT", "v": amt, "min": 0, "max": 100, "unit": "%"},
            accent=(88, 182, 255), touched=False, col_idx=0, bypassed=ab,
        )
        approved_n = sum(1 for f in findings if f.get("decision") == "approved")
        declined_n = sum(1 for f in findings if f.get("decision") == "declined")
        pending_n = max(0, len(findings) - approved_n - declined_n)
        draw.rounded_rectangle([776, 44, 944, 148], radius=6, fill=(12, 16, 24), outline=(58, 70, 88))
        draw.text((790, 52), "SESSION PROGRESS", fill=(166, 180, 200), font=self._font_xs)
        draw.text((790, 72), f"APPROVED : {approved_n}", fill=(58, 228, 122), font=self._font_sm)
        draw.text((790, 90), f"DECLINED : {declined_n}", fill=(242, 72, 72), font=self._font_sm)
        draw.text((790, 108), f"PENDING  : {pending_n}", fill=(246, 198, 62), font=self._font_sm)
        # Stacked color progress bar
        tot = max(1, len(findings))
        pb_x0, pb_w = 790, 140
        draw.rectangle([pb_x0, 130, pb_x0 + pb_w, 139], fill=(28, 34, 46))
        w_app = int(round(pb_w * approved_n / tot))
        w_dec = int(round(pb_w * declined_n / tot))
        if w_app > 0:
            draw.rectangle([pb_x0, 130, pb_x0 + w_app, 139], fill=(58, 228, 122))
        if w_dec > 0:
            draw.rectangle([pb_x0 + w_app, 130, pb_x0 + w_app + w_dec, 139], fill=(242, 72, 72))

        return np.asarray(img, dtype=np.uint8)

    # ── 12. Groove Drummer & Smart Chord-Pack Mode ───────────────────────────

    def _render_drummer(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((44, 30, 22), (16, 12, 10))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        dr = state.get("drummer") or {}
        steps = list(dr.get("steps") or [1, 0, 0, 0, 1, 0, 1, 0, 1, 0, 0, 1, 1, 0, 1, 0])
        active_step = int(dr.get("active_step", 0)) % 16

        draw.rectangle([6, 6, DISPLAY_WIDTH - 7, 50], fill=(12, 10, 10), outline=(246, 152, 48))
        draw.text((16, 11), f"GROOVE DRUMMER + CHORD PACK  •  HIT: {str(dr.get('last_hit', 'KICK'))}  •  CHORD: {str(dr.get('last_chord', 'i'))}", fill=(252, 248, 242), font=self._font_md)
        for si in range(16):
            sx = 16 + si * 38
            sv = int(steps[si]) if si < len(steps) else 0
            col = (242, 68, 68) if sv == 2 else ((246, 168, 46) if sv == 1 else (36, 32, 28))
            ol = (255, 255, 255) if si == active_step else (72, 62, 52)
            draw.rounded_rectangle([sx, 31, sx + 32, 44], radius=3, fill=col, outline=ol, width=2 if si == active_step else 1)

        # Dual P31 transient scope + colorful mini hit spectrum in top-right pocket
        self._draw_mini_crt_scope(draw, (646, 10, 816, 46), state, accent=(248, 168, 52))
        self._draw_mini_rainbow_fft(draw, (822, 10, 944, 46), state, bars=12, hue_offset=0.05)

        knobs = [
            {"n": "SWING",    "v": dr.get("swing", 18),       "min": 0, "max": 75,  "unit": "%"},
            {"n": "HUMANIZE", "v": dr.get("humanize", 24),    "min": 0, "max": 100, "unit": "%"},
            {"n": "GRV LOCK", "v": dr.get("groove_lock", 65), "min": 0, "max": 100, "unit": "%"},
            {"n": "VELOCITY", "v": dr.get("velocity", 108),   "min": 1, "max": 127, "unit": ""},
            {"n": "KICK PCH", "v": dr.get("kick_punch", 72),  "min": 0, "max": 100, "unit": "%"},
            {"n": "HAT GRV",  "v": dr.get("hat_groove", 58),  "min": 0, "max": 100, "unit": "%"},
            {"n": "KIT DRV",  "v": dr.get("kit_drive", 32),   "min": 0, "max": 100, "unit": "%"},
            {"n": "REPEAT",   "v": dr.get("repeat_div", "1/16"), "min": 0, "max": 1, "unit": ""},
        ]
        touched = list(state.get("touched_encoders") or [False] * 8)
        for col, kp in enumerate(knobs):
            self._draw_stompbox_knob_column(
                draw, x0=col * 120, cx=col * 120 + 60, param=kp, accent=(248, 168, 52),
                touched=bool(touched[col]) if col < len(touched) else False, col_idx=col, bypassed=False,
            )
        return np.asarray(img, dtype=np.uint8)
