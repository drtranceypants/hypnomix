"""Guitar Pedalboard-Style 960x160 LCD Renderer for Ableton Push 3 / Push 2.

Renders crisp 960x160 RGB images (NumPy uint8 [160, 960, 3]) matching the browser
Canvas mirror 1:1 across all 7 context-aware Push 3 modes:
  - pedalboard : Anodized guitar stompbox chassis per effect category
                 (crimson Drive/Saturator, cobalt EQ, amber/charcoal Compressor,
                  teal Delay/Mod, emerald Reverb, brass Entrancer, slate Modular,
                  amethyst Synth/Instrument, indigo MIDI FX), glowing bypass
                 footswitch LED, 8 rotary stompbox knobs aligned 1:1 at 120px
                 encoder centers, capacitive-touch highlight + expanded readout,
                 and live mini visualizers (EQ curve, GR meter, P31 CRT scope).
  - dj         : Dual-deck BPM/phase/crossfader HUD + active Touch FX pills + 8 knobs.
  - looper     : 8 glowing radial loop-ring / bar-phase visualizers + levels.
  - modular    : Gunmetal slate Eurorack faceplate + live P31 CRT scope + 8 module knobs.
  - mpe        : Scale/root/octave + live MPE Pitch/Slide/Pressure P31 bars + 8 macros.
  - mixer      : 8 channel strips with live peak/RMS VU bars, pan arcs, M/S badges.
  - session    : 8-track clip launcher status grid + scene/bar phase header.
"""

from __future__ import annotations

import io
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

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
        "visualizer": "crt",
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
        "visualizer": "crt",
    },
    "reverb": {
        "label": "REVERB / SPACE",
        "top": (18, 86, 58),
        "bottom": (8, 40, 27),
        "accent": (72, 236, 152),
        "led": (68, 244, 148),
        "knob_ring": (84, 236, 156),
        "visualizer": "crt",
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

# P31 Phosphor CRT palette (matches HypnoMix Studio's crt_meters.js)
P31_BG = (5, 13, 8)
P31_GRID = (26, 92, 50)
P31_CORE = (77, 255, 136)
P31_HOT = (168, 255, 196)


def classify_stompbox_category(device: Optional[Dict[str, Any]]) -> str:
    """Resolve a HypnoMix device/plugin/module into its anodized stompbox colorway key."""
    if not device:
        return "eq"
    kind = str(device.get("kind") or device.get("category") or "").lower().strip()
    name = str(device.get("name") or "").lower()
    # 1. Explicit kind tags take highest precedence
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
    # 2. Name heuristics fallback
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


def _load_font(size: int) -> ImageFont.ImageFont:
    for path in (
        "/System/Library/Fonts/SFNSMono.ttf",
        "/System/Library/Fonts/Menlo.ttc",
        "/System/Library/Fonts/Helvetica.ttc",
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
    return max(0.0, min(1.0, (float(val) - lo) / (hi - lo)))


def _make_anodized_backdrop(top_rgb: Tuple[int, int, int], bot_rgb: Tuple[int, int, int], bypassed: bool = False) -> np.ndarray:
    """Fast vectorized brushed-anodized aluminum faceplate gradient (160, 960, 3)."""
    t = np.linspace(0.0, 1.0, DISPLAY_HEIGHT, dtype=np.float32)[:, None, None]
    top = np.array(top_rgb, dtype=np.float32)[None, None, :]
    bot = np.array(bot_rgb, dtype=np.float32)[None, None, :]
    if bypassed:
        # Desaturate & dim chassis cleanly when pedal is bypassed
        top = top * 0.35 + 18.0
        bot = bot * 0.35 + 10.0
    grad = top * (1.0 - t) + bot * t
    # Subtle horizontal brushed-metal sheen lines (deterministic, fast)
    rows = np.arange(DISPLAY_HEIGHT, dtype=np.float32)
    brushed = (np.sin(rows * 1.9) * 3.0 + np.cos(rows * 5.3) * 1.8)[:, None, None]
    # Center spotlight vignette
    x = np.linspace(-1.0, 1.0, DISPLAY_WIDTH, dtype=np.float32)[None, :, None]
    spot = (1.0 - 0.24 * (x * x))
    img = np.clip((grad + brushed) * spot, 0, 255).astype(np.uint8)
    return img


class PushPedalboardRenderer:
    """Renders 960x160 RGB stompbox cards & context-aware Push 3 LCD screens."""

    def __init__(self) -> None:
        self._font_lg = _load_font(15)
        self._font_md = _load_font(12)
        self._font_sm = _load_font(10)
        self._font_xs = _load_font(9)
        self._font_xl = _load_font(20)

    def _resolve_top_encoder_strip(self, state: Dict[str, Any]) -> List[Tuple[str, str, Tuple[int, int, int]]]:
        """Resolve 8 (name, value, accent_rgb) labels aligned 1:1 under Push 3's 8 physical knobs."""
        mode = str(state.get("mode") or "pedalboard").lower()
        bank = int(state.get("bank") or 0)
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
            mp = state.get("mpe") or {}
            return [
                ("ROOT", str(mp.get("scale_root", "A")), (188, 132, 255)),
                ("SCALE", str(mp.get("scale_name", "Min"))[:5], (188, 132, 255)),
                ("OCTAVE", str(mp.get("octave", 3)), (188, 132, 255)),
                ("PB RNG", f"±{int(mp.get('pitch_bend_range', 48))}", (188, 132, 255)),
                ("PRESS", f"{int(round(float(mp.get('pressure', 0)) * 100))}%", P31_CORE),
                ("SLIDE", f"{int(round(float(mp.get('slide', 0)) * 100))}%", (84, 212, 248)),
                ("GLIDE", f"{int(round(float(mp.get('pitch_bend', 0)) * 100))}%", (248, 182, 68)),
                ("MPE", "ON" if mp.get("enabled", True) else "OFF", (188, 132, 255)),
            ]
        device = state.get("device") or {}
        if not device and isinstance(state.get("devices"), list) and state["devices"]:
            idx = int(state.get("selected_device_idx") or 0)
            device = state["devices"][max(0, min(len(state["devices"]) - 1, idx))]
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
                out.append((str(p.get("n") or p.get("label") or f"P{i + 1}")[:9].upper(), _format_param_value(p)[:7], acc))
        return out

    def _overlay_top_encoder_strip(self, rgb: np.ndarray, state: Dict[str, Any]) -> np.ndarray:
        """Composite a crisp 19px top encoder-name strip directly below Push 3's 8 physical knobs."""
        strip_h = 19
        body_img = Image.fromarray(rgb, mode="RGB").resize((DISPLAY_WIDTH, DISPLAY_HEIGHT - strip_h), Image.Resampling.BILINEAR)
        canvas = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), (7, 9, 14))
        canvas.paste(body_img, (0, strip_h))
        draw = ImageDraw.Draw(canvas)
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
            draw.text((x0 + 6, 4), name, fill=fg, font=self._font_xs)
            if val:
                draw.text((x0 + 72, 4), val, fill=vfg, font=self._font_xs)
        return np.asarray(canvas, dtype=np.uint8)

    def render(self, state: Dict[str, Any]) -> np.ndarray:
        """Render the current Push 3 LCD state into a (160, 960, 3) uint8 RGB array."""
        mode = str(state.get("mode") or "pedalboard").lower()
        if mode == "looper":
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
            rgb = self._render_pedalboard(state, force_category="modular")
        else:
            pb = state.get("pedalboard") or {}
            rgb = self._render_pedalboard_board(state) if str(pb.get("view") or "single").lower() == "board" else self._render_pedalboard(state)
        return self._overlay_top_encoder_strip(rgb, state)

    def render_png(self, state: Dict[str, Any]) -> bytes:
        rgb = self.render(state)
        buf = io.BytesIO()
        Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
        return buf.getvalue()

    # ── 1. Guitar Pedalboard Stompbox Card Renderer ──────────────────────────

    def _render_pedalboard(
        self,
        state: Dict[str, Any],
        *,
        force_category: Optional[str] = None,
    ) -> np.ndarray:
        device = state.get("device") or {}
        if not device and isinstance(state.get("devices"), list) and state["devices"]:
            idx = int(state.get("selected_device_idx") or 0)
            device = state["devices"][max(0, min(len(state["devices"]) - 1, idx))]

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

        # Top header bar (y=6..52): Footswitch LED + Pedal Nameplate + Chain Breadcrumb + Mini Visualizer
        draw.rectangle([18, 8, DISPLAY_WIDTH - 19, 54], fill=(10, 12, 16), outline=(56, 62, 72), width=1)

        # Glowing Stompbox Bypass Footswitch LED (left side x=28..64)
        fx, fy = 42, 31
        if not bypassed:
            # Radial halo rings
            for rad, alpha in ((16, 0.25), (12, 0.45), (9, 0.72)):
                c = tuple(int(v * alpha) for v in led_rgb)
                draw.ellipse([fx - rad, fy - rad, fx + rad, fy + rad], fill=c)
        draw.ellipse([fx - 6, fy - 6, fx + 6, fy + 6], fill=led_rgb, outline=(225, 232, 240))
        if not bypassed:
            draw.ellipse([fx - 3, fy - 4, fx, fy - 1], fill=(255, 255, 255))

        # Stompbox Nameplate + Track/Chain Subtitle
        dev_name = str(device.get("name") or ("MODULAR RACK" if force_category == "modular" else "ACE EQ"))
        track_name = str(state.get("track_name") or "Master")
        bank = int(state.get("bank") or 0)
        status_tag = "BYPASSED" if bypassed else theme["label"]
        draw.text((66, 12), dev_name.upper()[:28], fill=(246, 248, 252) if not bypassed else (142, 146, 154), font=self._font_lg)
        draw.text((66, 33), f"{track_name.upper()[:18]}  •  {status_tag}  •  BANK {bank + 1}", fill=accent, font=self._font_sm)

        # Device Chain Mini-Tabs (center-left x=360..638)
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

        # Live Mini Visualizer Viewport (right side x=664..936, y=11..51)
        vis_rect = (664, 11, 936, 51)
        vis_kind = theme.get("visualizer", "crt")
        if vis_kind == "eq":
            self._draw_mini_eq(draw, vis_rect, device, accent)
        elif vis_kind == "gr":
            self._draw_mini_gr(draw, vis_rect, state, accent)
        else:
            self._draw_mini_crt_scope(draw, vis_rect, state)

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

        # Instant Capacitive-Touch Expanded Value Banner (if any encoder is touched)
        active_touch = None
        for idx, flag in enumerate(touched[:8]):
            if flag:
                active_touch = idx
        if active_touch is not None:
            p = params[offset + active_touch] if (offset + active_touch) < len(params) else None
            if p is not None:
                self._draw_touch_overlay(draw, active_touch, p, accent)

        return np.asarray(img, dtype=np.uint8)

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
        # Column divider
        if col_idx > 0:
            draw.line([x0, 58, x0, DISPLAY_HEIGHT - 8], fill=(255, 255, 255) if touched else (40, 46, 56), width=1)

        if touched:
            # Capacitive touch halo box
            draw.rounded_rectangle([x0 + 4, 58, x0 + 116, DISPLAY_HEIGHT - 6], radius=6, fill=(18, 22, 30), outline=accent, width=2)

        if not param:
            draw.text((cx - 10, 102), "---", fill=(90, 96, 106), font=self._font_sm)
            return

        name = str(param.get("n") or param.get("label") or param.get("name") or f"P{col_idx + 1}")[:12]
        val_txt = _format_param_value(param)
        norm = _param_norm(param)

        # Label above knob
        draw.text((x0 + 10, 61), name.upper(), fill=(255, 255, 255) if touched else (218, 224, 232), font=self._font_sm)

        # Rotary Stompbox Knob (centered at cx, cy=105)
        cy = 104
        r_outer = 24 if touched else 21
        r_cap = 16 if touched else 14

        # Track arc (-225 deg to +45 deg -> 135 deg to 405 deg in PIL)
        bbox = [cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer]
        draw.arc(bbox, start=135, end=405, fill=(46, 52, 62), width=4)
        sweep_end = 135 + int(round(norm * 270))
        if sweep_end > 135:
            draw.arc(bbox, start=135, end=sweep_end, fill=accent, width=4)

        # Fluted stompbox cap body
        draw.ellipse([cx - r_cap, cy - r_cap, cx + r_cap, cy + r_cap], fill=(22, 25, 30), outline=(140, 148, 160) if touched else (84, 92, 104), width=2)
        draw.ellipse([cx - r_cap + 4, cy - r_cap + 4, cx + r_cap - 4, cy + r_cap - 4], fill=(34, 38, 46))

        # Pointer indicator line
        angle_rad = math.radians(-225.0 + norm * 270.0)
        px = cx + math.cos(angle_rad) * (r_cap - 3)
        py = cy + math.sin(angle_rad) * (r_cap - 3)
        draw.line([cx, cy, px, py], fill=(255, 255, 255) if not bypassed else (150, 155, 162), width=2)

        # Crisp numeric readout below knob
        draw.text((x0 + 10, 134), val_txt[:13], fill=accent if touched else (238, 242, 248), font=self._font_md)

    def _draw_touch_overlay(
        self,
        draw: ImageDraw.ImageDraw,
        col_idx: int,
        param: Dict[str, Any],
        accent: Tuple[int, int, int],
    ) -> None:
        """High-contrast capacitive-touch expanded readout card anchored over column."""
        box_w = 220
        bx0 = max(12, min(DISPLAY_WIDTH - box_w - 12, col_idx * 120 + 60 - box_w // 2))
        by0 = 8
        bx1 = bx0 + box_w
        by1 = 56
        draw.rounded_rectangle([bx0, by0, bx1, by1], radius=6, fill=(8, 10, 14), outline=accent, width=2)
        name = str(param.get("n") or param.get("label") or f"PARAM {col_idx + 1}").upper()[:18]
        val_txt = _format_param_value(param)
        norm = _param_norm(param)
        draw.text((bx0 + 10, by0 + 6), f"ENC {col_idx + 1} · {name}", fill=accent, font=self._font_sm)
        draw.text((bx0 + 10, by0 + 21), val_txt, fill=(255, 255, 255), font=self._font_xl)
        # Progress meter inside touch badge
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
        params = device.get("params") or []
        low = float(params[0].get("v", 0.0)) if len(params) > 0 and isinstance(params[0].get("v"), (int, float)) else 0.0
        mid = float(params[1].get("v", 0.0)) if len(params) > 1 and isinstance(params[1].get("v"), (int, float)) else 0.0
        high = float(params[2].get("v", 0.0)) if len(params) > 2 and isinstance(params[2].get("v"), (int, float)) else 0.0
        pts = []
        w = x1 - x0 - 4
        h = (y1 - y0 - 6) * 0.5
        for i in range(0, w, 4):
            u = i / max(1, w)
            db = (
                low * (1.0 / (1.0 + math.exp((u - 0.22) * 14.0)))
                + mid * math.exp(-((u - 0.52) ** 2) / 0.03)
                + high * (1.0 / (1.0 + math.exp(-(u - 0.78) * 14.0)))
            )
            clamped = max(-15.0, min(15.0, db))
            py = mid_y - (clamped / 15.0) * h
            pts.append((x0 + 2 + i, py))
        if len(pts) >= 2:
            draw.line(pts, fill=accent, width=2)
        draw.text((x0 + 6, y0 + 3), "EQ CURVE", fill=(120, 178, 232), font=self._font_xs)

    def _draw_mini_gr(
        self,
        draw: ImageDraw.ImageDraw,
        rect: Tuple[int, int, int, int],
        state: Dict[str, Any],
        accent: Tuple[int, int, int],
    ) -> None:
        x0, y0, x1, y1 = rect
        draw.rectangle([x0, y0, x1, y1], fill=(14, 12, 10), outline=(92, 68, 32))
        gr_db = abs(float(state.get("gr_db") or 3.5))
        gr_norm = max(0.0, min(1.0, gr_db / 18.0))
        draw.text((x0 + 6, y0 + 3), f"GR -{gr_db:.1f} dB", fill=accent, font=self._font_xs)
        bar_x0, bar_x1 = x0 + 6, x1 - 6
        bar_y0, bar_y1 = y0 + 18, y1 - 8
        draw.rectangle([bar_x0, bar_y0, bar_x1, bar_y1], fill=(28, 24, 20), outline=(72, 58, 36))
        # Gain reduction pulls right-to-left (classic VU/GR meter direction)
        fill_w = int(round((bar_x1 - bar_x0) * gr_norm))
        if fill_w > 0:
            draw.rectangle([bar_x1 - fill_w, bar_y0 + 1, bar_x1 - 1, bar_y1 - 1], fill=accent)

    def _draw_mini_crt_scope(
        self,
        draw: ImageDraw.ImageDraw,
        rect: Tuple[int, int, int, int],
        state: Dict[str, Any],
    ) -> None:
        x0, y0, x1, y1 = rect
        draw.rectangle([x0, y0, x1, y1], fill=P31_BG, outline=P31_GRID)
        mid_y = (y0 + y1) // 2
        draw.line([x0 + 2, mid_y, x1 - 2, mid_y], fill=P31_GRID, width=1)
        samples = state.get("scope")
        w = x1 - x0 - 4
        amp = (y1 - y0 - 8) * 0.45
        pts = []
        if isinstance(samples, (list, tuple)) and len(samples) >= 8:
            n = len(samples)
            for i in range(0, w, 3):
                idx = min(n - 1, int((i / max(1, w)) * n))
                s = max(-1.0, min(1.0, float(samples[idx])))
                pts.append((x0 + 2 + i, mid_y - s * amp))
        else:
            phase = float(state.get("phase") or 0.0)
            for i in range(0, w, 3):
                u = (i / max(1, w)) * 2.0 * math.pi * 2.5 + phase
                s = 0.65 * math.sin(u) + 0.25 * math.sin(u * 2.0 + 0.6)
                pts.append((x0 + 2 + i, mid_y - s * amp))
        if len(pts) >= 2:
            draw.line(pts, fill=P31_CORE, width=2)
        draw.text((x0 + 6, y0 + 3), "P31 CRT", fill=P31_HOT, font=self._font_xs)

    # ── 2. Looper Mode (8 Radial Loop-Ring / Bar-Phase Visualizers) ──────────

    def _render_looper(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((24, 30, 40), (10, 12, 18))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        looper = state.get("looper") or {}
        slots = looper.get("slots") or [{"slot": i, "name": f"LOOP {i + 1}", "state": "empty", "bars": 4, "phase": 0.0, "level": 0.85} for i in range(8)]
        tempo = float(looper.get("tempo") or state.get("tempo") or 120.0)
        quant = str(looper.get("quantize") or "1 Bar")
        bars_def = int(looper.get("default_bars") or 4)
        sel = int(looper.get("selected_slot") or 0)

        draw.rectangle([4, 4, DISPLAY_WIDTH - 5, 34], fill=(12, 15, 22), outline=(64, 74, 92))
        draw.text((16, 11), "HYPNOMIX PUSH 3 LOOPER", fill=(246, 248, 252), font=self._font_lg)
        draw.text((280, 13), f"{tempo:.1f} BPM  •  DEF {bars_def} BARS  •  QUANT {quant.upper()}", fill=(88, 212, 246), font=self._font_md)

        state_colors = {
            "recording": (244, 58, 68),
            "armed": (244, 92, 68),
            "overdubbing": (248, 162, 42),
            "playing": (58, 228, 122),
            "muted": (72, 136, 246),
            "stopped": (96, 146, 212),
            "empty": (64, 70, 82),
        }

        for i in range(8):
            s = slots[i] if i < len(slots) else {"name": f"L{i + 1}", "state": "empty", "bars": 4, "phase": 0.0, "level": 0.85}
            x0 = i * 120
            cx = x0 + 60
            cy = 96
            st = str(s.get("state") or "empty")
            col = state_colors.get(st, (96, 104, 118))
            if i == sel:
                draw.rounded_rectangle([x0 + 4, 38, x0 + 116, 154], radius=6, fill=(18, 22, 32), outline=col, width=2)
            else:
                draw.rounded_rectangle([x0 + 4, 38, x0 + 116, 154], radius=6, fill=(14, 17, 24), outline=(42, 48, 60), width=1)

            draw.text((x0 + 12, 43), f"L{i + 1} · {int(s.get('bars', 4))}B", fill=(230, 236, 244), font=self._font_sm)
            # Loop-ring progress arc
            r = 28
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(38, 44, 56), width=5)
            phase = max(0.0, min(1.0, float(s.get("phase") or 0.0)))
            if st != "empty":
                end_deg = -90 + int(round(max(0.04, phase) * 360))
                draw.arc([cx - r, cy - r, cx + r, cy + r], start=-90, end=end_deg, fill=col, width=5)
            state_labels = {"recording": "REC", "armed": "ARM", "overdubbing": "OVDB", "playing": "PLAY", "muted": "MUTE", "stopped": "STOP", "empty": "EMPTY"}
            lbl_txt = state_labels.get(st, st[:4].upper())
            draw.text((cx - 14, cy - 6), lbl_txt, fill=col, font=self._font_sm)
            lvl = int(round(float(s.get("level", 0.85)) * 100))
            draw.text((x0 + 12, 134), f"LVL {lvl}%", fill=(182, 190, 204), font=self._font_xs)

        return np.asarray(img, dtype=np.uint8)

    # ── 3. DJ Performance Mode (Dual Deck HUD + Active FX Pedalboard) ────────

    def _render_dj(self, state: Dict[str, Any]) -> np.ndarray:
        theme = STOMPBOX_THEMES["entrancer"]
        arr = _make_anodized_backdrop(theme["top"], theme["bottom"])
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)

        dj = state.get("dj") or {}
        deck_a = dj.get("A") or {"bpm": 128.0, "playing": False, "eqLow": 0.5, "eqMid": 0.5, "eqHigh": 0.5, "filter": 0.5}
        deck_b = dj.get("B") or {"bpm": 128.0, "playing": False, "eqLow": 0.5, "eqMid": 0.5, "eqHigh": 0.5, "filter": 0.5}
        xf = float(dj.get("crossfader") or 0.0)
        active_fx = list(state.get("active_dj_fx") or [])

        # Top dual-deck HUD
        draw.rectangle([6, 6, DISPLAY_WIDTH - 7, 52], fill=(10, 12, 16), outline=(218, 172, 68))
        draw.text((16, 12), f"DECK A  {float(deck_a.get('bpm', 128)):.1f} BPM  {'▶ PLAY' if deck_a.get('playing') else '■ CUE'}", fill=(74, 218, 242), font=self._font_md)
        draw.text((640, 12), f"DECK B  {float(deck_b.get('bpm', 128)):.1f} BPM  {'▶ PLAY' if deck_b.get('playing') else '■ CUE'}", fill=(236, 108, 216), font=self._font_md)
        # Crossfader bar center
        draw.rectangle([390, 22, 570, 34], fill=(28, 32, 42), outline=(120, 128, 144))
        xf_x = int(round(480 + max(-1.0, min(1.0, xf)) * 84))
        draw.rectangle([xf_x - 8, 18, xf_x + 8, 38], fill=(248, 204, 88))
        fx_txt = ("TOUCH FX: " + " · ".join(active_fx[:4]).upper()) if active_fx else "64 PADS ARMED · TOUCH FX + HOT CUES + LOOPS + STEMS"
        draw.text((16, 34), fx_txt[:88], fill=(252, 206, 88) if active_fx else (182, 174, 152), font=self._font_xs)

        # 8 Deck EQ/Filter knobs (4 Deck A, 4 Deck B)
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

    # ── 4. 8-Channel Mixer Mode (Live VU Bridge) ─────────────────────────────

    def _render_mixer(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((24, 28, 36), (10, 12, 16))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        tracks = list(state.get("tracks") or [])
        draw.rectangle([4, 4, DISPLAY_WIDTH - 5, 28], fill=(12, 15, 22), outline=(62, 70, 86))
        draw.text((14, 9), "HYPNOMIX 8-CHANNEL MIXER · LIVE VU BRIDGE", fill=(240, 244, 250), font=self._font_md)
        for i in range(8):
            x0 = i * 120
            tr = tracks[i] if i < len(tracks) else {"name": f"Track {i + 1}", "vol_db": -6.0, "meter": 0.45, "mute": False, "solo": False}
            draw.rounded_rectangle([x0 + 4, 32, x0 + 116, 154], radius=4, fill=(16, 19, 26), outline=(52, 58, 72))
            draw.text((x0 + 10, 38), str(tr.get("name", f"TR {i + 1}"))[:11].upper(), fill=(236, 240, 246), font=self._font_sm)
            meter = max(0.0, min(1.0, float(tr.get("meter", 0.35))))
            # Vertical stereo VU meter
            mx0, my0, my1 = x0 + 46, 56, 130
            draw.rectangle([mx0, my0, mx0 + 12, my1], fill=(22, 26, 34))
            draw.rectangle([mx0 + 16, my0, mx0 + 28, my1], fill=(22, 26, 34))
            mh = int(round((my1 - my0) * meter))
            if mh > 0:
                c = (242, 72, 72) if meter > 0.88 else ((248, 196, 52) if meter > 0.7 else (68, 232, 132))
                draw.rectangle([mx0 + 1, my1 - mh, mx0 + 11, my1 - 1], fill=c)
                draw.rectangle([mx0 + 17, my1 - mh, mx0 + 27, my1 - 1], fill=c)
            db = float(tr.get("vol_db", 0.0))
            draw.text((x0 + 10, 136), f"{db:+.1f} dB", fill=(182, 192, 208), font=self._font_xs)
        return np.asarray(img, dtype=np.uint8)

    # ── 5. MPE Expressive Instrument Mode ────────────────────────────────────

    def _render_mpe(self, state: Dict[str, Any]) -> np.ndarray:
        theme = STOMPBOX_THEMES["inst"]
        arr = _make_anodized_backdrop(theme["top"], theme["bottom"])
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        mpe = state.get("mpe") or {}
        root = str(mpe.get("scale_root") or "A")
        scale = str(mpe.get("scale_name") or "Minor")
        octv = int(mpe.get("octave") or 3)
        pb = float(mpe.get("pitch_bend") or 0.0)
        slide = float(mpe.get("slide") or 0.0)
        pres = float(mpe.get("pressure") or 0.0)
        draw.rectangle([6, 6, DISPLAY_WIDTH - 7, 54], fill=(10, 10, 18), outline=theme["accent"])
        draw.text((18, 14), f"PUSH 3 MPE EXPRESSIVE  •  {root} {scale.upper()}  •  OCT {octv}", fill=(246, 244, 255), font=self._font_lg)
        draw.text((18, 35), f"PB RANGE ±{int(mpe.get('pitch_bend_range', 48))} ST  •  POLY AFTERTOUCH + SLIDE CC74", fill=theme["accent"], font=self._font_sm)
        # 3 P31 expression bars
        bars = [("PRESSURE", pres, P31_CORE), ("SLIDE Y", slide, (84, 212, 248)), ("BEND X", (pb + 1.0) * 0.5, (248, 182, 68))]
        for idx, (lbl, val, col) in enumerate(bars):
            bx0 = 24 + idx * 310
            draw.rounded_rectangle([bx0, 72, bx0 + 286, 140], radius=6, fill=(10, 12, 18), outline=(72, 64, 96))
            draw.text((bx0 + 12, 80), f"{lbl}: {int(round(val * 100))}%", fill=(240, 240, 248), font=self._font_md)
            draw.rectangle([bx0 + 12, 106, bx0 + 274, 126], fill=(24, 28, 38))
            fw = int(round(262 * max(0.0, min(1.0, val))))
            draw.rectangle([bx0 + 12, 106, bx0 + 12 + fw, 126], fill=col)
        return np.asarray(img, dtype=np.uint8)

    # ── 6. Session / Clip Launcher Mode ──────────────────────────────────────

    def _render_session(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((20, 28, 38), (9, 12, 18))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        draw.rectangle([4, 4, DISPLAY_WIDTH - 5, 28], fill=(10, 14, 20), outline=(66, 84, 108))
        draw.text((14, 9), "HYPNOMIX SESSION CLIP LAUNCHER · 8×8 PAD MATRIX", fill=(240, 246, 252), font=self._font_md)
        tracks = list(state.get("tracks") or [])
        for i in range(8):
            x0 = i * 120
            tr = tracks[i] if i < len(tracks) else {"name": f"Track {i + 1}", "clip": f"Clip {i + 1}", "playing": i % 2 == 0}
            playing = bool(tr.get("playing"))
            draw.rounded_rectangle([x0 + 4, 34, x0 + 116, 152], radius=5, fill=(16, 22, 30), outline=(68, 232, 132) if playing else (52, 62, 76), width=2 if playing else 1)
            draw.text((x0 + 10, 42), str(tr.get("name", f"TR {i + 1}"))[:11].upper(), fill=(238, 242, 248), font=self._font_sm)
            draw.rounded_rectangle([x0 + 10, 68, x0 + 110, 118], radius=4, fill=(24, 68, 46) if playing else (28, 34, 44), outline=(68, 232, 132) if playing else (64, 72, 86))
            draw.text((x0 + 16, 86), ("▶ " if playing else "■ ") + str(tr.get("clip", "Empty"))[:9], fill=(246, 250, 248), font=self._font_sm)
        return np.asarray(img, dtype=np.uint8)

    # ── 7. Pedalboard Multi-Pedal Board & Parallel Split View ────────────────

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
        track_name = str(state.get("track_name") or "Master").upper()[:18]

        draw.rectangle([4, 4, DISPLAY_WIDTH - 5, 28], fill=(10, 12, 18), outline=(72, 82, 98))
        mode_tag = f"PARALLEL A/B SPLIT ({int(round(pmix * 100))}% WET)" if parallel else "SERIES STOMPBOX CHAIN"
        draw.text((14, 9), f"PEDALBOARD · {track_name}  •  {mode_tag}", fill=(244, 246, 252), font=self._font_md)
        draw.text((712, 10), "SHIFT+◀/▶ REORDER  •  TAP TO ZOOM", fill=(248, 198, 86), font=self._font_xs)

        # Draw up to 4 side-by-side mini stompboxes connected by braided patch cables
        count = min(4, len(devices))
        card_w = 204
        gap = 34
        start_x = 18
        for i in range(count):
            d = devices[i]
            cat = classify_stompbox_category(d)
            theme = STOMPBOX_THEMES.get(cat, STOMPBOX_THEMES["eq"])
            bypassed = (d.get("on") is False)
            x0 = start_x + i * (card_w + gap)
            x1 = x0 + card_w
            y0, y1 = 36, 150
            is_sel = (i == sel_idx)
            bg = (30, 34, 40) if bypassed else theme["top"]
            ol = (255, 255, 255) if is_sel else (theme["accent"] if not bypassed else (82, 86, 94))
            draw.rounded_rectangle([x0, y0, x1, y1], radius=8, fill=bg, outline=ol, width=2 if is_sel else 1)

            # Glowing braided patch cable into next pedal
            if i < count - 1:
                cy = 92
                cable_col = (77, 255, 136) if parallel else (246, 178, 52)
                draw.line([x1, cy, x1 + gap, cy], fill=cable_col, width=4)
                draw.ellipse([x1 - 4, cy - 4, x1 + 4, cy + 4], fill=(220, 226, 236))
                draw.ellipse([x1 + gap - 4, cy - 4, x1 + gap + 4, cy + 4], fill=(220, 226, 236))
            if parallel and i < count - 1:
                # Parallel dry/wet bypass jumper rail along bottom
                draw.line([x0 + 20, 154, x1 + gap + 20, 154], fill=(84, 212, 248), width=2)

            # Pedal title + LED + 2 mini knobs + footswitch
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
                draw.text((kx - 18, ky + 17), str(kp.get("n", ""))[:6].upper(), fill=(224, 230, 240), font=self._font_xs)

            # Chrome stompbox footswitch button at bottom center
            fx, fy = (x0 + x1) // 2, y1 - 16
            draw.ellipse([fx - 10, fy - 10, fx + 10, fy + 10], fill=(186, 194, 206), outline=(56, 62, 72), width=2)
            draw.ellipse([fx - 5, fy - 5, fx + 5, fy + 5], fill=(238, 242, 248))

        return np.asarray(img, dtype=np.uint8)

    # ── 8. MPE X/Y/Pressure Touch-FX Morph Radar ─────────────────────────────

    def _render_morph(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((34, 18, 58), (12, 8, 22))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        morph = state.get("morph") or {}
        mx = max(0.0, min(1.0, float(morph.get("x", 0.5))))
        my = max(0.0, min(1.0, float(morph.get("y", 0.25))))
        mz = max(0.0, min(1.0, float(morph.get("z", 0.0))))
        active = bool(morph.get("active"))

        draw.rectangle([6, 6, DISPLAY_WIDTH - 7, 32], fill=(10, 8, 18), outline=(188, 132, 255))
        draw.text((16, 11), "PUSH 3 MPE X/Y/Z TOUCH-FX MORPH PAD  •  DJ & ENTRANCER", fill=(248, 244, 255), font=self._font_md)
        draw.text((712, 12), "● MORPHING LIVE" if active else "TOUCH ANY PAD TO MORPH", fill=(77, 255, 136) if active else (178, 168, 204), font=self._font_xs)

        # Left P31 2D X/Y Morph Radar (x=16..420, y=38..152)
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
        draw.ellipse([px - rad, py - rad, px + rad, py + rad], outline=P31_HOT, width=2)
        draw.ellipse([px - 5, py - 5, px + 5, py + 5], fill=P31_CORE)
        draw.text((rx0 + 8, ry0 + 4), "LP+WET", fill=(104, 226, 248), font=self._font_xs)
        draw.text((rx1 - 52, ry0 + 4), "HP+WET", fill=(236, 120, 224), font=self._font_xs)

        # Right 3 live FX Telemetry Meters (Filter X, Washout/Reverb Y, Drive/Stutter Z)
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
            draw.text((882, by0 + 4), vtxt, fill=col, font=self._font_sm)
            draw.rectangle([454, by0 + 18, 932, by0 + 26], fill=(28, 24, 42))
            draw.rectangle([454, by0 + 18, 454 + int(round(478 * val)), by0 + 26], fill=col)

        return np.asarray(img, dtype=np.uint8)

    # ── 9. Hands-Free AI Mix Review Approval LCD ─────────────────────────────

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
        draw.text((16, 11), f"HYPNOMIX AI MIX REVIEW  •  FINDING {idx + 1} / {max(1, len(findings))}", fill=(246, 250, 255), font=self._font_md)
        draw.text((712, 11), f"STATUS: {dec}   {'[A/B BYPASS]' if ab else '[PROCESSED]'}", fill=dec_col, font=self._font_xs)

        # Finding Card Details (left)
        draw.rounded_rectangle([16, 40, 620, 150], radius=6, fill=(12, 16, 26), outline=dec_col, width=2)
        draw.text((28, 48), str(cur.get("title", "Mix Finding"))[:42], fill=(252, 254, 255), font=self._font_lg)
        draw.text((28, 72), f"TRACK: {str(cur.get('track', 'Master')).upper()}   •   {str(cur.get('category', 'MIX')).upper()}", fill=(88, 182, 255), font=self._font_sm)
        draw.text((28, 94), str(cur.get("detail", ""))[:68], fill=(196, 206, 222), font=self._font_sm)
        # Hands-free action legend strip
        draw.rounded_rectangle([28, 118, 168, 142], radius=4, fill=(36, 68, 86) if not ab else (112, 78, 22))
        draw.text((52, 124), "PAD 1-2: A/B", fill=(244, 248, 252), font=self._font_xs)
        draw.rounded_rectangle([182, 118, 372, 142], radius=4, fill=(22, 92, 54))
        draw.text((214, 124), "PAD 3-5: APPROVE", fill=(244, 255, 246), font=self._font_xs)
        draw.rounded_rectangle([386, 118, 576, 142], radius=4, fill=(108, 26, 34))
        draw.text((418, 124), "PAD 6-8: DECLINE", fill=(255, 242, 244), font=self._font_xs)

        # Right: Amount % Knob + Progress Bar
        self._draw_stompbox_knob_column(
            draw, x0=640, cx=700,
            param={"n": "AMOUNT", "v": amt, "min": 0, "max": 100, "unit": "%"},
            accent=(88, 182, 255), touched=False, col_idx=0, bypassed=ab,
        )
        approved_n = sum(1 for f in findings if f.get("decision") == "approved")
        declined_n = sum(1 for f in findings if f.get("decision") == "declined")
        draw.rounded_rectangle([776, 44, 944, 146], radius=6, fill=(12, 16, 24), outline=(58, 70, 88))
        draw.text((790, 56), "SESSION PROGRESS", fill=(166, 180, 200), font=self._font_xs)
        draw.text((790, 78), f"APPROVED : {approved_n}", fill=(58, 228, 122), font=self._font_sm)
        draw.text((790, 98), f"DECLINED : {declined_n}", fill=(242, 72, 72), font=self._font_sm)
        draw.text((790, 118), f"PENDING  : {max(0, len(findings) - approved_n - declined_n)}", fill=(246, 198, 62), font=self._font_sm)

        return np.asarray(img, dtype=np.uint8)

    # ── 10. Groove Drummer & Smart Chord-Pack Mode ───────────────────────────

    def _render_drummer(self, state: Dict[str, Any]) -> np.ndarray:
        arr = _make_anodized_backdrop((44, 30, 22), (16, 12, 10))
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        dr = state.get("drummer") or {}
        steps = list(dr.get("steps") or [1, 0, 0, 0, 1, 0, 1, 0, 1, 0, 0, 1, 1, 0, 1, 0])
        active_step = int(dr.get("active_step", 0)) % 16

        draw.rectangle([6, 6, DISPLAY_WIDTH - 7, 50], fill=(12, 10, 10), outline=(246, 152, 48))
        draw.text((16, 11), f"GROOVE DRUMMER + CHORD PACK  •  HIT: {str(dr.get('last_hit', 'KICK'))}  •  CHORD: {str(dr.get('last_chord', 'i'))}", fill=(252, 248, 242), font=self._font_md)
        # 16-step groove LED strip inside header
        for si in range(16):
            sx = 16 + si * 38
            sv = int(steps[si]) if si < len(steps) else 0
            col = (242, 68, 68) if sv == 2 else ((246, 168, 46) if sv == 1 else (36, 32, 28))
            ol = (255, 255, 255) if si == active_step else (72, 62, 52)
            draw.rounded_rectangle([sx, 31, sx + 32, 44], radius=3, fill=col, outline=ol, width=2 if si == active_step else 1)

        # P31 transient scope top-right
        self._draw_mini_crt_scope(draw, (664, 10, 938, 46), state)

        # 8 Groove Encoders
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
