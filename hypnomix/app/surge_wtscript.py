"""Surge XT 1.4.0 Lua Wavetable Script (``.wtscript``) Generator for HypnoDAW.

Generates spec-compliant Surge XT 1.4.0 ``.wtscript`` XML files containing
base64-encoded Lua wavetable scripts (``init(wt)`` + ``generate(wt)``) that
compile natively inside Surge XT's Wavetable oscillator and Wavetable Script
Editor.

Format verified against ``surge-synthesizer/surge@v1.4.0``
(``src/common/dsp/WavetableScriptEvaluator.cpp``):

    <?xml version="1.0" encoding="UTF-8" standalone="yes" ?>
    <wtscript><script lua="<base64>" frames="<int>" samples="<res_base>" /></wtscript>

Where ``samples`` is Surge's ``res_base`` exponent index:
  - ``0`` -> 32 samples/frame
  - ``1`` -> 64
  - ``2`` -> 128
  - ``3`` -> 256
  - ``4`` -> 512
  - ``5`` -> 1024 (standard, fast)
  - ``6`` -> 2048
  - ``7`` -> 4096 (HQ)
"""
from __future__ import annotations

import base64
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

# Surge XT res_base -> samples per frame (32 * 2**res_base)
RES_BASE_TO_SAMPLES: dict[int, int] = {i: 32 * (2 ** i) for i in range(8)}
DEFAULT_RES_BASE = 5   # 1024 samples/frame (standard)
HQ_RES_BASE = 7        # 4096 samples/frame (high quality)
DEFAULT_FRAMES = 64

# Disallowed Lua patterns (Surge sandboxes Lua, but we enforce defense-in-depth)
_UNSAFE_LUA_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bos\s*\.", "os.* calls are not allowed in wavetable scripts"),
    (r"\bio\s*\.", "io.* calls are not allowed in wavetable scripts"),
    (r"\bdebug\s*\.", "debug.* calls are not allowed in wavetable scripts"),
    (r"\bpackage\s*\.", "package.* calls are not allowed in wavetable scripts"),
    (r"\b(?:loadfile|dofile|require|loadstring)\s*\(", "external loading is not allowed in wavetable scripts"),
)


def default_surge_wavetables_dir() -> Path:
    """Return the platform-appropriate Surge XT user Wavetables/HypnoDAW folder."""
    override = os.environ.get("HYPNOMIX_SURGE_WAVETABLES_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if sys.platform.startswith("linux"):
        return home / ".local" / "share" / "surge-xt" / "wavetables" / "HypnoDAW"
    return home / "Documents" / "Surge XT" / "Wavetables" / "HypnoDAW"


def sanitize_wtscript_filename(name: str) -> str:
    """Convert an arbitrary preset/prompt title into a safe ``.wtscript`` filename."""
    cleaned = re.sub(r"[^A-Za-z0-9 _-]+", "", str(name or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)[:64].strip()
    if not cleaned:
        cleaned = "HypnoDAW Custom Wavetable"
    return f"{cleaned}.wtscript"


def validate_lua_wavetable_script(lua_code: str) -> list[str]:
    """Validate that a Lua script is safe and defines Surge XT's ``init`` and ``generate`` hooks."""
    errs: list[str] = []
    code = str(lua_code or "").strip()
    if not code:
        return ["Lua script is empty"]
    if len(code) > 64_000:
        errs.append("Lua script exceeds 64 KB safety limit")
    for pat, msg in _UNSAFE_LUA_PATTERNS:
        if re.search(pat, code):
            errs.append(msg)
    if not re.search(r"\bfunction\s+init\s*\(\s*wt\s*\)", code):
        errs.append("Lua script must define 'function init(wt)'")
    if not re.search(r"\bfunction\s+generate\s*\(\s*wt\s*\)", code):
        errs.append("Lua script must define 'function generate(wt)'")
    if "return res" not in code and "return " not in code:
        errs.append("Lua script generate(wt) must return a sample table")
    return errs


def encode_wtscript_xml(
    lua_code: str,
    *,
    frames: int = DEFAULT_FRAMES,
    res_base: int = DEFAULT_RES_BASE,
) -> str:
    """Encode a Lua wavetable script into Surge XT 1.4.0's exact ``.wtscript`` XML format."""
    errs = validate_lua_wavetable_script(lua_code)
    if errs:
        raise ValueError("Invalid Surge XT Lua wavetable script: " + "; ".join(errs))
    nframes = max(1, min(512, int(frames)))
    rb = max(0, min(7, int(res_base)))
    b64 = base64.b64encode(lua_code.encode("utf-8")).decode("ascii")
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
        f'<wtscript><script lua="{b64}" frames="{nframes}" samples="{rb}" /></wtscript>'
    )


def parse_wtscript_xml(xml_text: str) -> dict[str, Any]:
    """Parse and decode a Surge XT 1.4.0 ``.wtscript`` XML string."""
    root = ET.fromstring(str(xml_text or "").strip())
    if root.tag != "wtscript":
        raise ValueError(f"Expected <wtscript> root element, got <{root.tag}>")
    script_el = root.find("script")
    if script_el is None:
        raise ValueError("Missing <script> element inside <wtscript>")
    b64 = script_el.attrib.get("lua", "")
    if not b64:
        raise ValueError("Missing lua attribute on <script>")
    frames = int(script_el.attrib["frames"])
    res_base = int(script_el.attrib["samples"])
    lua_code = base64.b64decode(b64.encode("ascii")).decode("utf-8")
    return {
        "lua": lua_code,
        "frames": frames,
        "res_base": res_base,
        "sample_count": RES_BASE_TO_SAMPLES.get(res_base, 32 * (2 ** res_base)),
    }


# ------------------------------------------------------------------ Archetypes
def _escape_lua_str(text: str) -> str:
    return str(text or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")[:64]


def _lua_dubstep_growl(name: str, brightness: float, grit: float) -> str:
    fm_depth = round(1.8 + 2.6 * grit, 2)
    harmonics = int(12 + round(20 * brightness))
    return f'''-- HypnoDAW Surge XT 1.4.0 Wavetable Script: Dubstep Formant Growl
function init(wt)
    wt.name = "{_escape_lua_str(name)}"
    wt.fm_depth = {fm_depth}
    wt.harmonics = {harmonics}
    wt.phase = math.linspace(0, 1, wt.sample_count)
    return wt
end

function generate(wt)
    local t = (wt.frame - 1) / math.max(1, wt.frame_count - 1)
    local formant = 2.0 + 9.0 * (t * t)
    local mod_idx = 0.6 + wt.fm_depth * math.sin(t * math.pi)
    local res = {{}}
    for i, x in ipairs(wt.phase) do
        local sub = 0.55 * math.sin(2 * math.pi * x)
        local carrier = math.sin(2 * math.pi * x + mod_idx * math.sin(2 * math.pi * formant * x))
        local fold = math.sin(carrier * (1.2 + 1.8 * t))
        local raw = sub + 0.75 * fold
        -- Soft harmonic fold saturation
        res[i] = raw / (1.0 + 0.45 * math.abs(raw))
    end
    res = surge.mod.normalize_peaks(res)
    return res
end
'''


def _lua_trance_supersaw(name: str, brightness: float, grit: float) -> str:
    max_h = int(20 + round(28 * brightness))
    spread = round(0.18 + 0.35 * grit, 3)
    return f'''-- HypnoDAW Surge XT 1.4.0 Wavetable Script: Trance Supersaw Shimmer
function init(wt)
    wt.name = "{_escape_lua_str(name)}"
    wt.max_harmonics = {max_h}
    wt.phase_spread = {spread}
    wt.phase = math.linspace(0, 1, wt.sample_count)
    return wt
end

function generate(wt)
    local t = (wt.frame - 1) / math.max(1, wt.frame_count - 1)
    local active_h = math.max(3, math.floor(3 + t * (wt.max_harmonics - 3)))
    local res = {{}}
    for i, x in ipairs(wt.phase) do
        local val = 0.0
        for n = 1, active_h do
            local detune_phase = wt.phase_spread * t * n * n * 0.13
            local amp = (1.0 / n) * (1.0 - 0.35 * (n / active_h) * (1.0 - t))
            val = val + amp * math.sin(2 * math.pi * n * x + detune_phase)
        end
        res[i] = val
    end
    res = surge.mod.normalize_peaks(res)
    return res
end
'''


def _lua_glassy_bell(name: str, brightness: float, grit: float) -> str:
    ratio = round(2.756 + 0.65 * grit, 3)
    index_max = round(1.5 + 2.5 * brightness, 2)
    return f'''-- HypnoDAW Surge XT 1.4.0 Wavetable Script: Glassy FM Bell
function init(wt)
    wt.name = "{_escape_lua_str(name)}"
    wt.ratio = {ratio}
    wt.index_max = {index_max}
    wt.phase = math.linspace(0, 1, wt.sample_count)
    return wt
end

function generate(wt)
    local t = (wt.frame - 1) / math.max(1, wt.frame_count - 1)
    local idx = 0.15 + wt.index_max * t
    local res = {{}}
    for i, x in ipairs(wt.phase) do
        local mod = math.sin(2 * math.pi * wt.ratio * x)
        local body = math.sin(2 * math.pi * x + idx * mod)
        local shimmer = 0.3 * t * math.sin(2 * math.pi * 5.0 * x + 0.5 * mod)
        res[i] = body + shimmer
    end
    res = surge.mod.normalize_peaks(res)
    return res
end
'''


def _lua_reese_morph(name: str, brightness: float, grit: float) -> str:
    harmonics = int(10 + round(18 * brightness))
    drive = round(0.8 + 1.4 * grit, 2)
    return f'''-- HypnoDAW Surge XT 1.4.0 Wavetable Script: Reese Phase-Morph Bass
function init(wt)
    wt.name = "{_escape_lua_str(name)}"
    wt.harmonics = {harmonics}
    wt.drive = {drive}
    wt.phase = math.linspace(0, 1, wt.sample_count)
    return wt
end

function generate(wt)
    local t = (wt.frame - 1) / math.max(1, wt.frame_count - 1)
    local shift = t * 0.5
    local res = {{}}
    for i, x in ipairs(wt.phase) do
        local val = 0.65 * math.sin(2 * math.pi * x)
        for n = 2, wt.harmonics do
            local a = math.sin(2 * math.pi * n * x)
            local b = math.sin(2 * math.pi * n * (x + shift))
            val = val + (0.5 / n) * (a + b)
        end
        local driven = val * (1.0 + wt.drive * t)
        res[i] = driven / (1.0 + 0.5 * math.abs(driven))
    end
    res = surge.mod.normalize_peaks(res)
    return res
end
'''


def _lua_acid_sync(name: str, brightness: float, grit: float) -> str:
    cycles = round(2.5 + 3.5 * brightness, 2)
    curve = round(0.55 + 0.35 * grit, 2)
    return f'''-- HypnoDAW Surge XT 1.4.0 Wavetable Script: Acid Hard-Sync Sweep
function init(wt)
    wt.name = "{_escape_lua_str(name)}"
    wt.wave_cycles = {cycles}
    wt.morph_curve = {curve}
    wt.harmonics = 24
    wt.phase = math.linspace(0, 1, wt.sample_count)
    return wt
end

function generate(wt)
    local t = (wt.frame - 1) / math.max(1, wt.frame_count - 1)
    local mod = math.pow(t, wt.morph_curve)
    local cycle_len = 1.0 / wt.wave_cycles + (1.0 - 1.0 / wt.wave_cycles) * (1.0 - mod)
    local res = {{}}
    for i, x in ipairs(wt.phase) do
        local lp = (x % cycle_len) / cycle_len
        local val = 0.0
        for n = 1, wt.harmonics do
            val = val + (2.0 / (math.pi * n)) * math.sin(2 * math.pi * n * lp)
        end
        res[i] = val
    end
    res = surge.mod.normalize_peaks(res)
    return res
end
'''


def _lua_analog_warm_pad(name: str, brightness: float, grit: float) -> str:
    max_h = int(8 + round(14 * brightness))
    warmth = round(0.4 + 0.6 * grit, 2)
    return f'''-- HypnoDAW Surge XT 1.4.0 Wavetable Script: Warm Analog Pad Bloom
function init(wt)
    wt.name = "{_escape_lua_str(name)}"
    wt.max_harmonics = {max_h}
    wt.warmth = {warmth}
    wt.phase = math.linspace(0, 1, wt.sample_count)
    return wt
end

function generate(wt)
    local t = (wt.frame - 1) / math.max(1, wt.frame_count - 1)
    local res = {{}}
    for i, x in ipairs(wt.phase) do
        local val = 0.0
        for n = 1, wt.max_harmonics do
            local rolloff = math.exp(-0.22 * (n - 1) * (1.35 - 0.85 * t))
            local even_trim = (n % 2 == 0) and (0.55 + 0.45 * t) or 1.0
            val = val + (rolloff * even_trim / n) * math.sin(2 * math.pi * n * x + 0.08 * n * t)
        end
        res[i] = val / (1.0 + wt.warmth * 0.25 * math.abs(val))
    end
    res = surge.mod.normalize_peaks(res)
    return res
end
'''


def _lua_vocal_formant(name: str, brightness: float, grit: float) -> str:
    bandwidth = round(1.8 - 0.7 * grit, 2)
    max_h = int(20 + round(16 * brightness))
    return f'''-- HypnoDAW Surge XT 1.4.0 Wavetable Script: Vocal Formant Vowel Morph
function init(wt)
    wt.name = "{_escape_lua_str(name)}"
    wt.bw = {bandwidth}
    wt.max_harmonics = {max_h}
    wt.phase = math.linspace(0, 1, wt.sample_count)
    return wt
end

function generate(wt)
    local t = (wt.frame - 1) / math.max(1, wt.frame_count - 1)
    -- Sweep two formant peaks across harmonic partials (Oo -> Ah -> Ee)
    local f1 = 2.0 + 4.5 * math.sin(t * math.pi)
    local f2 = 6.0 + 11.0 * t
    local res = {{}}
    for i, x in ipairs(wt.phase) do
        local val = 0.35 * math.sin(2 * math.pi * x)
        for n = 2, wt.max_harmonics do
            local d1 = (n - f1) / wt.bw
            local d2 = (n - f2) / (wt.bw * 1.4)
            local env = math.exp(-0.5 * d1 * d1) + 0.75 * math.exp(-0.5 * d2 * d2)
            val = val + env * math.sin(2 * math.pi * n * x)
        end
        res[i] = val
    end
    res = surge.mod.normalize_peaks(res)
    return res
end
'''


def _lua_ambient_drone(name: str, brightness: float, grit: float) -> str:
    partials = int(10 + round(14 * brightness))
    drift = round(0.4 + 0.8 * grit, 2)
    return f'''-- HypnoDAW Surge XT 1.4.0 Wavetable Script: Evolving Ambient Partial Cloud
function init(wt)
    wt.name = "{_escape_lua_str(name)}"
    wt.partials = {partials}
    wt.drift = {drift}
    wt.phase = math.linspace(0, 1, wt.sample_count)
    return wt
end

function generate(wt)
    local t = (wt.frame - 1) / math.max(1, wt.frame_count - 1)
    local res = {{}}
    for i, x in ipairs(wt.phase) do
        local val = 0.6 * math.sin(2 * math.pi * x)
        for n = 2, wt.partials do
            local swell = 0.5 + 0.5 * math.sin(2 * math.pi * (t * (0.5 + 0.17 * n) + 0.11 * n))
            local ph = wt.drift * math.sin(t * math.pi * n * 0.25)
            val = val + (swell / math.pow(n, 1.15)) * math.sin(2 * math.pi * n * x + ph)
        end
        res[i] = val
    end
    res = surge.mod.normalize_peaks(res)
    return res
end
'''


WTSCRIPT_STYLES: dict[str, dict[str, Any]] = {
    "dubstep_growl": {
        "id": "dubstep_growl",
        "name": "Dubstep Formant Growl",
        "description": "FM formant fold & sub-anchored grit sweep for heavy dubstep/riddim basses.",
        "keywords": ("dubstep", "growl", "wobble", "riddim", "brostep", "filthy", "tearout", "yoi"),
        "builder": _lua_dubstep_growl,
    },
    "trance_supersaw": {
        "id": "trance_supersaw",
        "name": "Trance Supersaw Shimmer",
        "description": "Phase-dispersed harmonic saw stack that opens from smooth pluck to wide supersaw.",
        "keywords": ("trance", "supersaw", "saw", "lead", "euphoric", "pluck", "edm", "progressive"),
        "builder": _lua_trance_supersaw,
    },
    "glassy_bell": {
        "id": "glassy_bell",
        "name": "Glassy FM Bell",
        "description": "Inharmonic metallic FM overtones morphing from pure sine to crystalline bell.",
        "keywords": ("glass", "glassy", "bell", "crystal", "metallic", "fm", "chime", "keys", "rhodes"),
        "builder": _lua_glassy_bell,
    },
    "reese_morph": {
        "id": "reese_morph",
        "name": "Reese Phase-Morph Bass",
        "description": "Phase-canceling dual harmonic sweep with warm sub foundation for DnB and dark bass.",
        "keywords": ("reese", "dnb", "neuro", "dark bass", "sub", "bass"),
        "builder": _lua_reese_morph,
    },
    "acid_sync": {
        "id": "acid_sync",
        "name": "Acid Hard-Sync Sweep",
        "description": "Classic hard-sync oscillator cycle sweep for squelchy acid and electro lines.",
        "keywords": ("acid", "303", "sync", "hard sync", "squelch", "electro", "techno"),
        "builder": _lua_acid_sync,
    },
    "analog_warm_pad": {
        "id": "analog_warm_pad",
        "name": "Warm Analog Pad Bloom",
        "description": "Soft exponential harmonic rolloff with gentle even-harmonic warmth for lush pads.",
        "keywords": ("analog", "warm", "pad", "juno", "vintage", "chord", "lush", "lofi", "lo-fi"),
        "builder": _lua_analog_warm_pad,
    },
    "vocal_formant": {
        "id": "vocal_formant",
        "name": "Vocal Formant Vowel Morph",
        "description": "Dual-peak formant resonance sweeping through Oo -> Ah -> Ee vowel shapes.",
        "keywords": ("vocal", "formant", "vowel", "choir", "voice", "talking"),
        "builder": _lua_vocal_formant,
    },
    "ambient_drone": {
        "id": "ambient_drone",
        "name": "Evolving Ambient Partial Cloud",
        "description": "Organically breathing harmonic partial cloud for cinematic drones and textures.",
        "keywords": ("ambient", "drone", "cinematic", "evolving", "texture", "atmosphere", "shimmer"),
        "builder": _lua_ambient_drone,
    },
}


def list_wtscript_styles() -> list[dict[str, Any]]:
    """Return UI/AI-friendly metadata for all built-in Surge XT wavetable styles."""
    return [
        {
            "id": s["id"],
            "name": s["name"],
            "description": s["description"],
            "keywords": list(s["keywords"]),
        }
        for s in WTSCRIPT_STYLES.values()
    ]


def select_wtscript_style(prompt: str, style: str | None = None) -> dict[str, Any]:
    """Select the best matching Surge XT wavetable style for a natural-language prompt."""
    if style and style in WTSCRIPT_STYLES:
        return WTSCRIPT_STYLES[style]
    text = str(prompt or "").lower()
    best_id = "trance_supersaw"
    best_score = -1
    for sid, spec in WTSCRIPT_STYLES.items():
        score = sum(2 if " " in kw and kw in text else (1 if kw in text else 0) for kw in spec["keywords"])
        if score > best_score:
            best_score = score
            best_id = sid
    return WTSCRIPT_STYLES[best_id]


def generate_surge_wtscript(
    prompt: str,
    *,
    name: str | None = None,
    style: str | None = None,
    frames: int = DEFAULT_FRAMES,
    hq: bool | None = None,
    custom_lua: str | None = None,
    save: bool = False,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Generate (and optionally save) a Surge XT 1.4.0 ``.wtscript`` wavetable.

    Supports both deterministic prompt-to-Lua generation and validated
    ``custom_lua`` authored by an LLM or user.
    """
    text = str(prompt or "").strip()
    low = text.lower()
    spec = select_wtscript_style(text, style=style)

    wt_name = str(name or "").strip()
    if not wt_name:
        words = [w for w in re.findall(r"[A-Za-z0-9]+", text) if len(w) > 1][:4]
        wt_name = " ".join(w.capitalize() for w in words) if words else spec["name"]

    # Prompt-responsive timbre modifiers
    brightness = 0.65
    if any(k in low for k in ("bright", "glassy", "sharp", "crisp", "metallic", "harsh", "hyper")):
        brightness = 0.92
    elif any(k in low for k in ("dark", "warm", "sub", "deep", "soft", "mellow", "lofi", "lo-fi")):
        brightness = 0.35

    grit = 0.55
    if any(k in low for k in ("heavy", "dirty", "gritty", "aggressive", "filthy", "distort", "raw")):
        grit = 0.90
    elif any(k in low for k in ("clean", "pure", "smooth", "gentle", "soft")):
        grit = 0.25

    use_hq = bool(hq) if hq is not None else any(k in low for k in ("hq", "high quality", "4096", "studio"))
    res_base = HQ_RES_BASE if use_hq else DEFAULT_RES_BASE
    nframes = max(1, min(512, int(frames or DEFAULT_FRAMES)))

    if custom_lua is not None and str(custom_lua).strip():
        lua_code = str(custom_lua).strip() + "\n"
        used_style = "custom_lua"
    else:
        lua_code = spec["builder"](wt_name, brightness, grit)
        used_style = spec["id"]

    xml_text = encode_wtscript_xml(lua_code, frames=nframes, res_base=res_base)
    filename = sanitize_wtscript_filename(wt_name)

    saved_path: str | None = None
    if save:
        target_dir = Path(output_dir).expanduser() if output_dir else default_surge_wavetables_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        out_file = (target_dir / filename).resolve()
        # Prevent path traversal outside target_dir
        if out_file.parent != target_dir.resolve():
            raise ValueError("Resolved wavetable output path escapes target directory")
        out_file.write_text(xml_text, encoding="utf-8")
        saved_path = str(out_file)

    return {
        "ok": True,
        "name": wt_name,
        "style": used_style,
        "style_name": "Custom Lua" if used_style == "custom_lua" else spec["name"],
        "frames": nframes,
        "res_base": res_base,
        "sample_count": RES_BASE_TO_SAMPLES[res_base],
        "filename": filename,
        "saved_path": saved_path,
        "lua": lua_code,
        "wtscript_xml": xml_text,
        "surge_min_version": "1.4.0",
    }
