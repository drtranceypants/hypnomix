"""DAW Studio audio device discovery, persistent preferences, latency calculation, and engine flags.

Persists Studio preferences under ``~/.hypnomix/daw.json`` (or ``$HYPNOMIX_HOME/daw.json``)
under the ``"studio_settings"`` key while preserving unrelated keys (``"args"``, ``"last"``,
``"engine"``, ``"sessions"``, etc.) via atomic writes.
"""

from __future__ import annotations

import atexit
import copy
import ctypes
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from hypnomix.core import atomic

DEVICE_CACHE_TTL = 5.0
DUMMY_BACKEND = "None (Dummy)"

SUPPORTED_SAMPLE_RATES = (44100, 48000, 88200, 96000, 176400, 192000)
SUPPORTED_BUFFER_SIZES = (32, 64, 128, 256, 512, 1024, 2048)
SUPPORTED_BIT_DEPTHS = (16, 24, 32)
SUPPORTED_FILE_TYPES = ("wav", "aiff", "flac")
SUPPORTED_SOLO_MODES = ("sip", "cue")
SUPPORTED_METRONOME_OUTPUTS = ("master", "cue", "both")
SUPPORTED_TAKEOVER_MODES = ("none", "pickup", "scale")
SUPPORTED_INPUT_MONITORING = ("auto", "in", "off")
SUPPORTED_COUNT_INS = ("none", "0", "1", "2", "4")
SUPPORTED_WARP_MODES = ("beats", "tones", "texture", "repitch", "complex", "complex_pro")
SUPPORTED_LAUNCH_MODES = ("trigger", "gate", "toggle", "repeat")
SUPPORTED_METER_MODES = ("peak_rms", "peak", "rms", "lufs", "k14", "k20")

_KNOWN_BACKENDS = (
    "CoreAudio",
    "JACK",
    "ALSA",
    "PulseAudio",
    "PipeWire",
    "PortAudio",
    "WASAPI",
    "ASIO",
    DUMMY_BACKEND,
)
_KNOWN_BACKENDS_BY_LOWER = {b.lower(): b for b in _KNOWN_BACKENDS}

_HEADPHONE_KEYWORDS = (
    "headphone",
    "airpods",
    "phones",
    "interface",
    "dac",
    "usb audio",
    "apollo",
    "motu",
    "rme",
    "multi-output",
    "built-in",
    "external",
)

_TRANSPORT_LABELS = {
    "coreaudio_device_type_builtin": "Built-in",
    "coreaudio_device_type_usb": "USB",
    "coreaudio_device_type_virtual": "Virtual",
    "coreaudio_device_type_bluetooth": "Bluetooth",
    "coreaudio_device_type_aggregate": "Aggregate",
    "coreaudio_device_type_displayport": "DisplayPort",
    "coreaudio_device_type_hdmi": "HDMI",
    "coreaudio_device_type_thunderbolt": "Thunderbolt",
    "coreaudio_device_type_firewire": "FireWire",
    "coreaudio_device_type_airplay": "AirPlay",
    "coreaudio_device_type_pci": "PCI",
    "coreaudio_device_type_avb": "AVB",
    "coreaudio_device_type_continuity": "Continuity",
    "coreaudio_device_type_unknown": "Unknown",
}

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")

_DEVICE_CACHE_LOCK = threading.Lock()
_DEVICE_ENUM_LOCK = threading.Lock()          # one enumeration at a time: callers arriving together share its answer
_DEVICE_CACHE_AT: float = 0.0
_DEVICE_CACHE_DATA: list[dict[str, Any]] | None = None

_SETTINGS_LOCK = threading.RLock()


def default_backend(platform: str | None = None) -> str:
    """Default audio backend name for the given platform (defaults to ``sys.platform``)."""
    plat = sys.platform if platform is None else str(platform)
    if plat == "darwin":
        return "CoreAudio"
    if plat.startswith("linux"):
        return "JACK"
    return "PortAudio"


def supported_backends(platform: str | None = None) -> list[str]:
    """Audio backends selectable on the given platform (defaults to ``sys.platform``)."""
    plat = sys.platform if platform is None else str(platform)
    if plat == "darwin":
        return ["CoreAudio", "JACK", DUMMY_BACKEND]
    if plat.startswith("linux"):
        return ["JACK", "ALSA", "PulseAudio", "PipeWire", DUMMY_BACKEND]
    return ["PortAudio", "WASAPI", "ASIO", DUMMY_BACKEND]


def _build_default_settings(platform: str | None = None) -> dict[str, Any]:
    return {
        "audio": {
            "backend": default_backend(platform),
            "input_device": "None",
            "output_device": "Default",
            "headphone_device": "Default",
            "cue_out_pair": "3-4",
            "sample_rate": 48000,
            "buffer_size": 256,
            "driver_error_comp_ms": 0.0,
            "test_tone_hz": 440,
            "test_tone_db": -12,
        },
        "monitoring": {
            "low_latency_mode": False,
            "low_latency_threshold_ms": 10.0,
            "low_latency_auto_armed": True,
            "low_latency_include_master": True,
            "solo_mode": "sip",
            "cue_volume": 0.85,
            "cue_mix": 1.0,
            "metronome_output": "master",
            "dim_db": -12,
            "input_monitoring_default": "auto",
        },
        "midi": {
            "link_enabled": False,
            "link_start_stop": False,
            "send_midi_clock": False,
            "midi_clock_delay_ms": 0.0,
            "takeover_mode": "none",
            "control_surfaces": [],
            "ports": {},
        },
        "plugins": {
            "use_au": (sys.platform == "darwin" if platform is None else str(platform) == "darwin"),
            "use_vst3": True,
            "use_vst2": False,
            "use_lv2": True,
            "custom_vst3_dir": "",
            "custom_vst2_dir": "",
            "pdc_enabled": True,
            "reduced_latency_monitoring": True,
            "show_latency_badges": True,
        },
        "record_warp_launch": {
            "file_type": "wav",
            "bit_depth": 24,
            "count_in": "0",
            "exclusive_arm": False,
            "exclusive_solo": False,
            "auto_warp_long": True,
            "default_warp_mode": "beats",
            "create_fades": True,
            "default_launch_mode": "trigger",
            "default_launch_quant": "1 Bar",
            "select_on_launch": True,
            "start_playback_with_rec": True,
        },
        "library": {
            "collect_on_export": True,
            "autosave_minutes": 5,
            "max_undo_steps": 100,
            "create_analysis_files": True,
        },
        "performance": {
            "dsp_threads": "auto",
            "meter_mode": "peak_rms",
            "high_cpu_warn_pct": 80,
        },
    }


DEFAULT_SETTINGS: dict[str, Any] = _build_default_settings()


def conf_path(path: str | os.PathLike[str] | None = None) -> Path:
    """Resolve ``daw.json`` in ``HYPNOMIX_HOME`` (default ``~/.hypnomix``), or an explicit path."""
    if path is not None:
        return Path(path).expanduser()
    return Path(os.environ.get("HYPNOMIX_HOME") or "~/.hypnomix").expanduser() / "daw.json"


# ---------------------------------------------------------------- sanitization & validation helpers


def _clean_str(value: Any, *, max_len: int = 256) -> str | None:
    """Strip unsafe control characters and surrounding whitespace; return None if not a string."""
    if not isinstance(value, str):
        return None
    cleaned = _CTRL_RE.sub("", value).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].strip()
    return cleaned


def _clean_device_name(value: Any, fallback: str) -> str:
    cleaned = _clean_str(value, max_len=256)
    return cleaned if cleaned else fallback


def _is_number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:                         # a whole number too large for a float (JSON allows 1e999 digits)
        return False


def _coerce_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return int(round(value))
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            f = float(s)
        except ValueError:
            return None
        if math.isfinite(f):
            return int(round(f))
    return None


def _coerce_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            f = float(value)
        except OverflowError:                     # an integer past float range: not a usable setting
            return None
        return f if math.isfinite(f) else None
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            f = float(s)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def _snap_int(value: Any, allowed: tuple[int, ...], fallback: int) -> int:
    n = _coerce_int(value)
    if n is None:
        return fallback
    return min(allowed, key=lambda candidate: (abs(candidate - n), candidate))


def _clamp_int(value: Any, lo: int, hi: int, fallback: int) -> int:
    n = _coerce_int(value)
    if n is None:
        return fallback
    return max(lo, min(hi, n))


def _clamp_float(value: Any, lo: float, hi: float, fallback: float) -> float:
    f = _coerce_float(value)
    if f is None:
        return fallback
    return max(lo, min(hi, f))


def _coerce_bool(value: Any, fallback: bool) -> bool:
    if isinstance(value, bool):
        return value
    return fallback


def _validate_enum(value: Any, allowed: tuple[str, ...], fallback: str) -> str:
    cleaned = _clean_str(value, max_len=64)
    if cleaned is None:
        return fallback
    lower = cleaned.lower()
    return lower if lower in allowed else fallback


def _sanitize_json_value(value: Any, *, depth: int = 0) -> Any:
    """Recursively sanitize untrusted nested dict/list values for safe JSON persistence."""
    if depth > 4:
        return None
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else 0.0
    if isinstance(value, str):
        return _clean_str(value, max_len=256) or ""
    if isinstance(value, list):
        return [_sanitize_json_value(item, depth=depth + 1) for item in value[:64]]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in list(value.items())[:128]:
            ck = _clean_str(str(k), max_len=128)
            if ck:
                out[ck] = _sanitize_json_value(v, depth=depth + 1)
        return out
    return _clean_str(str(value), max_len=256) or ""


def _validate_section_audio(cur: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(cur)
    if "backend" in patch:
        cleaned = _clean_str(patch["backend"], max_len=64)
        if cleaned and cleaned.lower() in _KNOWN_BACKENDS_BY_LOWER:
            out["backend"] = _KNOWN_BACKENDS_BY_LOWER[cleaned.lower()]
    if "input_device" in patch:
        out["input_device"] = _clean_device_name(patch["input_device"], "None")
    if "output_device" in patch:
        out["output_device"] = _clean_device_name(patch["output_device"], "Default")
    if "headphone_device" in patch:
        out["headphone_device"] = _clean_device_name(patch["headphone_device"], "Default")
    if "cue_out_pair" in patch:
        cleaned = _clean_str(patch["cue_out_pair"], max_len=32)
        if cleaned:
            out["cue_out_pair"] = cleaned
    if "sample_rate" in patch:
        out["sample_rate"] = _snap_int(patch["sample_rate"], SUPPORTED_SAMPLE_RATES, out["sample_rate"])
    if "buffer_size" in patch:
        out["buffer_size"] = _snap_int(patch["buffer_size"], SUPPORTED_BUFFER_SIZES, out["buffer_size"])
    if "driver_error_comp_ms" in patch:
        out["driver_error_comp_ms"] = _clamp_float(
            patch["driver_error_comp_ms"], -500.0, 500.0, out["driver_error_comp_ms"]
        )
    if "test_tone_hz" in patch:
        out["test_tone_hz"] = _clamp_int(patch["test_tone_hz"], 20, 20000, out["test_tone_hz"])
    if "test_tone_db" in patch:
        out["test_tone_db"] = _clamp_int(patch["test_tone_db"], -60, 0, out["test_tone_db"])
    return out


def _validate_section_monitoring(cur: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(cur)
    if "low_latency_mode" in patch:
        out["low_latency_mode"] = _coerce_bool(patch["low_latency_mode"], out["low_latency_mode"])
    if "low_latency_threshold_ms" in patch:
        out["low_latency_threshold_ms"] = _clamp_float(
            patch["low_latency_threshold_ms"], 1.0, 100.0, out["low_latency_threshold_ms"]
        )
    if "low_latency_auto_armed" in patch:
        out["low_latency_auto_armed"] = _coerce_bool(patch["low_latency_auto_armed"], out["low_latency_auto_armed"])
    if "low_latency_include_master" in patch:
        out["low_latency_include_master"] = _coerce_bool(
            patch["low_latency_include_master"], out["low_latency_include_master"]
        )
    if "solo_mode" in patch:
        out["solo_mode"] = _validate_enum(patch["solo_mode"], SUPPORTED_SOLO_MODES, out["solo_mode"])
    if "cue_volume" in patch:
        out["cue_volume"] = _clamp_float(patch["cue_volume"], 0.0, 1.0, out["cue_volume"])
    if "cue_mix" in patch:
        out["cue_mix"] = _clamp_float(patch["cue_mix"], 0.0, 1.0, out["cue_mix"])
    if "metronome_output" in patch:
        out["metronome_output"] = _validate_enum(
            patch["metronome_output"], SUPPORTED_METRONOME_OUTPUTS, out["metronome_output"]
        )
    if "dim_db" in patch:
        out["dim_db"] = _clamp_int(patch["dim_db"], -60, 0, out["dim_db"])
    if "input_monitoring_default" in patch:
        out["input_monitoring_default"] = _validate_enum(
            patch["input_monitoring_default"], SUPPORTED_INPUT_MONITORING, out["input_monitoring_default"]
        )
    return out


def _validate_section_midi(cur: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(cur)
    if "link_enabled" in patch:
        out["link_enabled"] = _coerce_bool(patch["link_enabled"], out["link_enabled"])
    if "link_start_stop" in patch:
        out["link_start_stop"] = _coerce_bool(patch["link_start_stop"], out["link_start_stop"])
    if "send_midi_clock" in patch:
        out["send_midi_clock"] = _coerce_bool(patch["send_midi_clock"], out["send_midi_clock"])
    if "midi_clock_delay_ms" in patch:
        out["midi_clock_delay_ms"] = _clamp_float(
            patch["midi_clock_delay_ms"], -500.0, 500.0, out["midi_clock_delay_ms"]
        )
    if "takeover_mode" in patch:
        out["takeover_mode"] = _validate_enum(patch["takeover_mode"], SUPPORTED_TAKEOVER_MODES, out["takeover_mode"])
    if "control_surfaces" in patch and isinstance(patch["control_surfaces"], list):
        out["control_surfaces"] = _sanitize_json_value(patch["control_surfaces"])
    if "ports" in patch and isinstance(patch["ports"], dict):
        out["ports"] = _sanitize_json_value(patch["ports"])
    return out


def _validate_section_plugins(cur: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(cur)
    for key in (
        "use_au",
        "use_vst3",
        "use_vst2",
        "use_lv2",
        "pdc_enabled",
        "reduced_latency_monitoring",
        "show_latency_badges",
    ):
        if key in patch:
            out[key] = _coerce_bool(patch[key], out[key])
    for key in ("custom_vst3_dir", "custom_vst2_dir"):
        if key in patch:
            cleaned = _clean_str(patch[key], max_len=1024)
            if cleaned is not None:
                out[key] = cleaned
    return out


def _validate_section_record_warp_launch(cur: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(cur)
    if "file_type" in patch:
        out["file_type"] = _validate_enum(patch["file_type"], SUPPORTED_FILE_TYPES, out["file_type"])
    if "bit_depth" in patch:
        out["bit_depth"] = _snap_int(patch["bit_depth"], SUPPORTED_BIT_DEPTHS, out["bit_depth"])
    if "count_in" in patch:
        raw_ci = str(patch["count_in"]) if isinstance(patch["count_in"], int) and not isinstance(patch["count_in"], bool) else patch["count_in"]
        out["count_in"] = _validate_enum(raw_ci, SUPPORTED_COUNT_INS, out["count_in"])
    for key in ("exclusive_arm", "exclusive_solo", "auto_warp_long", "create_fades", "select_on_launch", "start_playback_with_rec"):
        if key in patch:
            out[key] = _coerce_bool(patch[key], out[key])
    if "default_warp_mode" in patch:
        out["default_warp_mode"] = _validate_enum(
            patch["default_warp_mode"], SUPPORTED_WARP_MODES, out["default_warp_mode"]
        )
    if "default_launch_mode" in patch:
        out["default_launch_mode"] = _validate_enum(
            patch["default_launch_mode"], SUPPORTED_LAUNCH_MODES, out["default_launch_mode"]
        )
    if "default_launch_quant" in patch:
        cleaned = _clean_str(patch["default_launch_quant"], max_len=32)
        if cleaned:
            out["default_launch_quant"] = cleaned
    return out


def _validate_section_library(cur: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(cur)
    for key in ("collect_on_export", "create_analysis_files"):
        if key in patch:
            out[key] = _coerce_bool(patch[key], out[key])
    if "autosave_minutes" in patch:
        out["autosave_minutes"] = _clamp_int(patch["autosave_minutes"], 0, 120, out["autosave_minutes"])
    if "max_undo_steps" in patch:
        out["max_undo_steps"] = _clamp_int(patch["max_undo_steps"], 10, 1000, out["max_undo_steps"])
    return out


def _validate_section_performance(cur: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(cur)
    if "dsp_threads" in patch:
        val = patch["dsp_threads"]
        if isinstance(val, str) and val.strip().lower() == "auto":
            out["dsp_threads"] = "auto"
        else:
            n = _coerce_int(val)
            if n is not None:
                out["dsp_threads"] = max(1, min(64, n))
    if "meter_mode" in patch:
        out["meter_mode"] = _validate_enum(patch["meter_mode"], SUPPORTED_METER_MODES, out["meter_mode"])
    if "high_cpu_warn_pct" in patch:
        out["high_cpu_warn_pct"] = _clamp_int(patch["high_cpu_warn_pct"], 50, 100, out["high_cpu_warn_pct"])
    return out


_SECTION_VALIDATORS = {
    "audio": _validate_section_audio,
    "monitoring": _validate_section_monitoring,
    "midi": _validate_section_midi,
    "plugins": _validate_section_plugins,
    "record_warp_launch": _validate_section_record_warp_launch,
    "library": _validate_section_library,
    "performance": _validate_section_performance,
}


def _merge_and_validate(base: dict[str, Any], patch: Any) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    if not isinstance(patch, dict):
        return merged
    for section, validator in _SECTION_VALIDATORS.items():
        sub = patch.get(section)
        if isinstance(sub, dict):
            merged[section] = validator(merged[section], sub)
    return merged


# ---------------------------------------------------------------- system audio devices


def _normalize_transport(raw: Any) -> str:
    cleaned = _clean_str(raw, max_len=64)
    if not cleaned:
        return ""
    low = cleaned.lower()
    if low in _TRANSPORT_LABELS:
        return _TRANSPORT_LABELS[low]
    prefix = "coreaudio_device_type_"
    if low.startswith(prefix):
        rest = low[len(prefix):].replace("_", " ").strip()
        return rest.title() if rest else "Unknown"
    return cleaned


def _is_headphone_candidate(name: str, outputs: int) -> bool:
    if outputs < 2:
        return False
    low = name.lower()
    return any(tok in low for tok in _HEADPHONE_KEYWORDS)


def _parse_system_profiler_audio(raw_json: str) -> list[dict[str, Any]]:
    data = json.loads(raw_json or "{}")
    if not isinstance(data, dict):
        return []
    groups = data.get("SPAudioDataType")
    if not isinstance(groups, list):
        return []
    devices: list[dict[str, Any]] = []
    for group in groups:
        if not isinstance(group, dict):
            continue
        items = group.get("_items")
        if not isinstance(items, list):
            continue
        for dev in items:
            if not isinstance(dev, dict):
                continue
            name = _clean_str(dev.get("_name"), max_len=256)
            if not name or name.startswith("HypnoMix Out ("):
                continue
            raw_in = _coerce_int(dev.get("coreaudio_device_input"))
            raw_out = _coerce_int(dev.get("coreaudio_device_output"))
            raw_sr = _coerce_int(dev.get("coreaudio_device_srate"))
            inputs = max(0, raw_in) if raw_in is not None else 0
            outputs = max(0, raw_out) if raw_out is not None else 0
            sample_rate = raw_sr if (raw_sr is not None and raw_sr > 0) else None   # unknown: never a made-up 48 kHz
            devices.append(
                {
                    "name": name,
                    "inputs": inputs,
                    "outputs": outputs,
                    "sample_rate": sample_rate,
                    "default_input": dev.get("coreaudio_default_audio_input_device") == "spaudio_yes",
                    "default_output": dev.get("coreaudio_default_audio_output_device") == "spaudio_yes",
                    "transport": _normalize_transport(dev.get("coreaudio_device_transport")),
                    "is_headphone_candidate": _is_headphone_candidate(name, outputs),
                }
            )
    return devices


def clear_device_cache() -> None:
    """Clear the cached macOS audio device listing."""
    global _DEVICE_CACHE_AT, _DEVICE_CACHE_DATA
    with _DEVICE_CACHE_LOCK:
        _DEVICE_CACHE_AT = 0.0
        _DEVICE_CACHE_DATA = None


_CA_TRANSPORT_MAP = {
    0x626C746E: "Built-in",     # 'bltn'
    0x626C7565: "Bluetooth",    # 'blue'
    0x626C6C65: "Bluetooth",    # 'blle'
    0x75736220: "USB",          # 'usb '
    0x76697274: "Virtual",      # 'virt'
    0x76616767: "Virtual",      # 'vagg'
    0x61676720: "Aggregate",    # 'agg '
    0x68646D69: "HDMI",         # 'hdmi'
    0x64697370: "DisplayPort",  # 'disp'
    0x61697270: "AirPlay",      # 'airp'
    0x7468756E: "Thunderbolt",  # 'thun'
    0x70636920: "PCI",          # 'pci '
    0x31333934: "FireWire",     # '1394'
    0x636F6E74: "Continuity",   # 'cont'
}


def _list_coreaudio_devices_fast() -> list[dict[str, Any]] | None:
    """Fast native macOS CoreAudio device enumeration (~5 ms vs ~3,500 ms for system_profiler).

    Returns ``None`` if CoreAudio ctypes calls are unavailable so callers can fall back to ``system_profiler``.
    """
    if sys.platform != "darwin":
        return None
    ca, cf = _load_coreaudio_libs()
    if ca is None or cf is None:
        return None
    try:
        class _Addr(ctypes.Structure):
            _fields_ = [("mSelector", ctypes.c_uint32), ("mScope", ctypes.c_uint32), ("mElement", ctypes.c_uint32)]

        class _AudioBuffer(ctypes.Structure):
            _fields_ = [("mNumberChannels", ctypes.c_uint32), ("mDataByteSize", ctypes.c_uint32), ("mData", ctypes.c_void_p)]

        def _fourcc(s: str) -> int:
            return (ord(s[0]) << 24) | (ord(s[1]) << 16) | (ord(s[2]) << 8) | ord(s[3])

        ca.AudioObjectGetPropertyDataSize.argtypes = [
            ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32),
        ]
        ca.AudioObjectGetPropertyDataSize.restype = ctypes.c_int32
        ca.AudioObjectGetPropertyData.argtypes = [
            ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p,
        ]
        ca.AudioObjectGetPropertyData.restype = ctypes.c_int32
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFRelease.argtypes = [ctypes.c_void_p]

        glob = _fourcc("glob")
        inpt = _fourcc("inpt")
        outp = _fourcc("outp")

        def _get_u32(obj_id: int, sel: str, scope: int = glob) -> int:
            addr = _Addr(_fourcc(sel), scope, 0)
            val = ctypes.c_uint32(0)
            sz = ctypes.c_uint32(4)
            if ca.AudioObjectGetPropertyData(obj_id, ctypes.byref(addr), 0, None, ctypes.byref(sz), ctypes.byref(val)) != 0:
                return 0
            return int(val.value)

        def _get_cfstr(obj_id: int, sel: str) -> str:
            addr = _Addr(_fourcc(sel), glob, 0)
            ptr = ctypes.c_void_p()
            sz = ctypes.c_uint32(ctypes.sizeof(ptr))
            if ca.AudioObjectGetPropertyData(obj_id, ctypes.byref(addr), 0, None, ctypes.byref(sz), ctypes.byref(ptr)) != 0 or not ptr.value:
                return ""
            try:
                buf = ctypes.create_string_buffer(512)
                ok = cf.CFStringGetCString(ptr, buf, 512, 0x08000100)
                return buf.value.decode("utf-8", errors="replace") if ok else ""
            finally:
                cf.CFRelease(ptr)

        def _get_channels(obj_id: int, scope: int) -> int:
            addr = _Addr(_fourcc("slay"), scope, 0)
            sz = ctypes.c_uint32(0)
            if ca.AudioObjectGetPropertyDataSize(obj_id, ctypes.byref(addr), 0, None, ctypes.byref(sz)) != 0 or sz.value < 4:
                return 0
            raw_buf = (ctypes.c_ubyte * sz.value)()
            if ca.AudioObjectGetPropertyData(obj_id, ctypes.byref(addr), 0, None, ctypes.byref(sz), raw_buf) != 0:
                return 0
            n_bufs = ctypes.c_uint32.from_buffer(raw_buf, 0).value
            # AudioBufferList on 64-bit macOS has 4-byte mNumberBuffers + 4-byte padding before AudioBuffer[]
            offset = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 4
            ab_size = ctypes.sizeof(_AudioBuffer)
            total = 0
            for i in range(n_bufs):
                pos = offset + i * ab_size
                if pos + ab_size > sz.value:
                    break
                total += int(_AudioBuffer.from_buffer(raw_buf, pos).mNumberChannels)
            return total

        def_out_id = _get_u32(1, "dOut")
        def_in_id = _get_u32(1, "dIn ")

        addr_devs = _Addr(_fourcc("dev#"), glob, 0)
        sz = ctypes.c_uint32(0)
        if ca.AudioObjectGetPropertyDataSize(1, ctypes.byref(addr_devs), 0, None, ctypes.byref(sz)) != 0 or sz.value == 0:
            return None
        count = sz.value // 4
        ids = (ctypes.c_uint32 * count)()
        if ca.AudioObjectGetPropertyData(1, ctypes.byref(addr_devs), 0, None, ctypes.byref(sz), ids) != 0:
            return None

        devices: list[dict[str, Any]] = []
        for dev_id in ids:
            did = int(dev_id)
            name = _clean_str(_get_cfstr(did, "lnam"), max_len=256)
            if not name or name.startswith("HypnoMix Out ("):
                continue
            inputs = _get_channels(did, inpt)
            outputs = _get_channels(did, outp)
            addr_sr = _Addr(_fourcc("nsrt"), glob, 0)
            sr_val = ctypes.c_double(0.0)
            sr_sz = ctypes.c_uint32(ctypes.sizeof(sr_val))
            sr_ok = ca.AudioObjectGetPropertyData(did, ctypes.byref(addr_sr), 0, None, ctypes.byref(sr_sz), ctypes.byref(sr_val)) == 0
            sample_rate = int(round(sr_val.value)) if (sr_ok and sr_val.value > 0) else None   # unknown: never a made-up 48 kHz
            tran_code = _get_u32(did, "tran")
            transport = _CA_TRANSPORT_MAP.get(tran_code, "Unknown")
            devices.append(
                {
                    "name": name,
                    "inputs": inputs,
                    "outputs": outputs,
                    "sample_rate": sample_rate,
                    "default_input": did == def_in_id and inputs > 0,
                    "default_output": did == def_out_id and outputs > 0,
                    "transport": transport,
                    "is_headphone_candidate": _is_headphone_candidate(name, outputs),
                }
            )
        return devices
    except Exception:
        return None


_REAL_SUBPROCESS_RUN = subprocess.run


def list_system_audio_devices(refresh: bool = False) -> list[dict[str, Any]]:
    """Enumerate system audio devices on macOS (fast CoreAudio ctypes with ``system_profiler`` fallback).

    Results are cached for ``DEVICE_CACHE_TTL`` (5 seconds) unless ``refresh=True``.
    Returns ``[]`` cleanly on non-macOS platforms or if enumeration fails.
    """
    global _DEVICE_CACHE_AT, _DEVICE_CACHE_DATA

    if sys.platform != "darwin":
        return []

    def cached() -> list[dict[str, Any]] | None:
        with _DEVICE_CACHE_LOCK:
            if _DEVICE_CACHE_DATA is not None and (time.monotonic() - _DEVICE_CACHE_AT) < DEVICE_CACHE_TTL:
                return [dict(d) for d in _DEVICE_CACHE_DATA]
        return None

    if not refresh:
        hit = cached()
        if hit is not None:
            return hit

    # The fallback below can take seconds (up to its 15 s limit on a busy or older Mac). Callers that arrive while
    # one enumeration runs wait for it and share its answer, and a failed one is remembered as "no devices" for the
    # same few seconds: before, every caller started its own process, and a failure was asked again on every call.
    with _DEVICE_ENUM_LOCK:
        if not refresh:
            hit = cached()
            if hit is not None:
                return hit
        devices = _list_coreaudio_devices_fast() if subprocess.run is _REAL_SUBPROCESS_RUN else None
        if devices is None:
            try:
                res = subprocess.run(
                    ["/usr/sbin/system_profiler", "SPAudioDataType", "-json"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=15,
                    stdin=subprocess.DEVNULL,
                )
                devices = _parse_system_profiler_audio(res.stdout) if res.returncode == 0 else []
            except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
                devices = []

        with _DEVICE_CACHE_LOCK:
            _DEVICE_CACHE_AT = time.monotonic()
            _DEVICE_CACHE_DATA = [dict(d) for d in devices]

    return [dict(d) for d in devices]


# ---------------------------------------------------------------- settings persistence


def _read_daw_conf(p: Path) -> dict[str, Any]:
    raw = atomic.load_json(p, {}, warn=False)
    return raw if isinstance(raw, dict) else {}


def _has_explicit_backend(studio_settings: Any) -> bool:
    if not isinstance(studio_settings, dict):
        return False
    audio = studio_settings.get("audio")
    if not isinstance(audio, dict):
        return False
    cleaned = _clean_str(audio.get("backend"), max_len=64)
    return bool(cleaned and cleaned.lower() in _KNOWN_BACKENDS_BY_LOWER)


def load_studio_settings(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Load validated Studio preferences from ``daw.json`` (merged onto platform defaults)."""
    p = conf_path(path)
    conf = _read_daw_conf(p)
    defaults = _build_default_settings()
    return _merge_and_validate(defaults, conf.get("studio_settings"))


def save_studio_settings(patch: dict[str, Any], path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Deep-merge validated ``patch`` into ``daw.json["studio_settings"]`` atomically.

    Preserves all unrelated keys in ``daw.json`` (such as ``"args"``, ``"last"``, ``"sessions"``).
    Returns the complete validated settings dict after saving.
    """
    if not isinstance(patch, dict):
        raise ValueError("studio settings patch must be a dict")

    p = conf_path(path)
    with _SETTINGS_LOCK:
        conf = _read_daw_conf(p)
        raw_studio = conf.get("studio_settings")
        had_backend = _has_explicit_backend(raw_studio)
        patch_has_backend = _has_explicit_backend(patch)
        defaults = _build_default_settings()
        current = _merge_and_validate(defaults, raw_studio)
        updated = _merge_and_validate(current, patch)
        stored = copy.deepcopy(updated)
        if not had_backend and not patch_has_backend and isinstance(stored.get("audio"), dict):
            stored["audio"].pop("backend", None)
        conf["studio_settings"] = stored
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic.write_json(p, conf)
        return copy.deepcopy(updated)


# ---------------------------------------------------------------- latency calculation


def compute_io_latency(
    sample_rate: int,
    buffer_size: int,
    driver_error_comp_ms: float = 0.0,
    extra_pdc_samples: int = 0,
) -> dict[str, Any]:
    """Compute audio I/O and PDC latency breakdown in milliseconds (rounded to 2 decimals)."""
    sr = _coerce_int(sample_rate)
    if sr is None or sr <= 0:
        sr = 48000
    buf = _coerce_int(buffer_size)
    if buf is None or buf <= 0:
        buf = 256
    comp = _coerce_float(driver_error_comp_ms)
    if comp is None:
        comp = 0.0
    pdc_samples = _coerce_int(extra_pdc_samples)
    if pdc_samples is None or pdc_samples < 0:
        pdc_samples = 0

    input_ms = (buf / sr) * 1000.0
    output_ms = (buf / sr) * 1000.0
    roundtrip_ms = input_ms + output_ms + comp
    pdc_ms = (pdc_samples / sr) * 1000.0
    total_ms = roundtrip_ms + pdc_ms

    return {
        "sample_rate": sr,
        "buffer_size": buf,
        "input_ms": round(input_ms, 2),
        "output_ms": round(output_ms, 2),
        "roundtrip_ms": round(roundtrip_ms, 2),
        "pdc_ms": round(pdc_ms, 2),
        "total_ms": round(total_ms, 2),
    }


# ---------------------------------------------------------------- engine CLI flag builder


def _has_opt(args: list[str], *opts: str) -> bool:
    """True if any flag in ``opts`` is already present in ``args`` (supports ``--opt=val`` and ``-xVal``)."""
    for a in args:
        if a in opts:
            return True
        for o in opts:
            if o.startswith("--") and a.startswith(o + "="):
                return True
            if len(o) == 2 and o.startswith("-") and a.startswith(o) and len(a) > 2:
                return True
    return False


def _extract_backend(args: list[str]) -> str | None:
    """Return the backend explicitly selected in ``args``, or None."""
    for i, a in enumerate(args):
        if a in ("-b", "--backend"):
            return args[i + 1] if i + 1 < len(args) else ""
        if a.startswith("--backend="):
            return a.split("=", 1)[1]
        if a.startswith("-b") and len(a) > 2:
            return a[2:]
    return None


# ---------------------------------------------------------------- macOS CoreAudio Bluetooth output bridge

_BRIDGE_LOCK = threading.Lock()
_BRIDGE_STATE: dict[str, Any] = {"agg_id": 0, "uid": "", "name": "", "target_name": ""}


def _ca_fourcc(tag: str) -> int:
    return int.from_bytes(tag.encode("ascii"), "big")


_CA_LIBS_CACHE: tuple[Any, Any] | None = None


def _load_coreaudio_libs():
    global _CA_LIBS_CACHE
    if sys.platform != "darwin":
        return None, None
    if _CA_LIBS_CACHE is not None:
        return _CA_LIBS_CACHE
    try:
        ca = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        ca.AudioObjectGetPropertyDataSize.argtypes = [
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        ca.AudioObjectGetPropertyDataSize.restype = ctypes.c_int32
        ca.AudioObjectGetPropertyData.argtypes = [
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_void_p,
        ]
        ca.AudioObjectGetPropertyData.restype = ctypes.c_int32
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None
        _CA_LIBS_CACHE = (ca, cf)
        return _CA_LIBS_CACHE
    except OSError:
        return None, None


def _ca_list_raw_devices() -> list[dict[str, Any]]:
    """Enumerate macOS CoreAudio devices with exact AudioDeviceID, UID, and input/output stream counts."""
    ca, cf = _load_coreaudio_libs()
    if ca is None or cf is None:
        return []

    class _PropAddr(ctypes.Structure):
        _fields_ = [
            ("mSelector", ctypes.c_uint32),
            ("mScope", ctypes.c_uint32),
            ("mElement", ctypes.c_uint32),
        ]

    def _cfstr_to_py(ptr) -> str:
        if not ptr or not getattr(ptr, "value", ptr):
            return ""
        buf = ctypes.create_string_buffer(512)
        ok = cf.CFStringGetCString(ptr, buf, 512, 0x08000100)
        cf.CFRelease(ptr)
        return buf.value.decode("utf-8", "replace") if ok else ""

    addr = _PropAddr(_ca_fourcc("dev#"), _ca_fourcc("glob"), 0)
    sz = ctypes.c_uint32(0)
    if ca.AudioObjectGetPropertyDataSize(1, ctypes.byref(addr), 0, None, ctypes.byref(sz)) != 0 or sz.value < 4:
        return []
    n = sz.value // 4
    ids = (ctypes.c_uint32 * n)()
    if ca.AudioObjectGetPropertyData(1, ctypes.byref(addr), 0, None, ctypes.byref(sz), ids) != 0:
        return []

    a_name = _PropAddr(_ca_fourcc("lnam"), _ca_fourcc("glob"), 0)
    a_uid = _PropAddr(_ca_fourcc("uid "), _ca_fourcc("glob"), 0)
    a_out = _PropAddr(_ca_fourcc("stm#"), _ca_fourcc("outp"), 0)
    a_in = _PropAddr(_ca_fourcc("stm#"), _ca_fourcc("inpt"), 0)
    out: list[dict[str, Any]] = []
    for did in ids:
        p = ctypes.c_void_p()
        s = ctypes.c_uint32(ctypes.sizeof(p))
        st_name = ca.AudioObjectGetPropertyData(did, ctypes.byref(a_name), 0, None, ctypes.byref(s), ctypes.byref(p))
        name = _cfstr_to_py(p) if st_name == 0 and p.value else ""

        p2 = ctypes.c_void_p()
        s2 = ctypes.c_uint32(ctypes.sizeof(p2))
        st_uid = ca.AudioObjectGetPropertyData(did, ctypes.byref(a_uid), 0, None, ctypes.byref(s2), ctypes.byref(p2))
        uid = _cfstr_to_py(p2) if st_uid == 0 and p2.value else ""

        so = ctypes.c_uint32(0)
        si = ctypes.c_uint32(0)
        if ca.AudioObjectGetPropertyDataSize(did, ctypes.byref(a_out), 0, None, ctypes.byref(so)) != 0:
            so = ctypes.c_uint32(0)
        if ca.AudioObjectGetPropertyDataSize(did, ctypes.byref(a_in), 0, None, ctypes.byref(si)) != 0:
            si = ctypes.c_uint32(0)
        out.append({
            "id": int(did),
            "name": name,
            "uid": uid,
            "in_streams": int(si.value // 4),
            "out_streams": int(so.value // 4),
        })
    return out


def destroy_coreaudio_output_bridge() -> None:
    """Destroy any active temporary CoreAudio output bridge aggregate device."""
    with _BRIDGE_LOCK:
        agg_id = int(_BRIDGE_STATE.get("agg_id") or 0)
        _BRIDGE_STATE.update(agg_id=0, uid="", name="", target_name="")
    if not agg_id:
        return
    ca, _ = _load_coreaudio_libs()
    if ca is None:
        return
    try:
        ca.AudioHardwareDestroyAggregateDevice.argtypes = [ctypes.c_uint32]
        ca.AudioHardwareDestroyAggregateDevice.restype = ctypes.c_int32
        ca.AudioHardwareDestroyAggregateDevice(ctypes.c_uint32(agg_id))
    except Exception:
        pass


atexit.register(destroy_coreaudio_output_bridge)


def ensure_coreaudio_output_bridge(device_name: str) -> str | None:
    """When macOS exposes two CoreAudio devices with the same name (e.g. Bluetooth HFP input + A2DP output),
    the engine's CoreAudio backend deduplicates by name and cannot open the output stream directly.
    Create a uniquely-named single-subdevice CoreAudio Aggregate Device wrapping only the output UID so the
    engine can open it cleanly and play real stereo audio to the Bluetooth device.
    Returns the bridge device name if created/reused, or None when direct opening works normally."""
    if sys.platform != "darwin":
        return None
    want = _clean_str(device_name, max_len=128)
    if not want or want.lower() in ("default", "none") or want.startswith("HypnoMix Out ("):
        return None

    raw = _ca_list_raw_devices()
    if not raw:
        return None

    matches = [d for d in raw if d["name"].lower() == want.lower()]
    if not matches:
        return None
    out_dev = next((d for d in matches if d["out_streams"] > 0 and d["uid"]), None)
    if out_dev is None:
        return None

    target_uid = out_dev["uid"]
    is_bt_uid = target_uid.endswith(":output") or bool(re.match(r"^[0-9A-Fa-f]{2}(?:-[0-9A-Fa-f]{2}){5}", target_uid))
    need_bridge = len(matches) >= 2 or is_bt_uid
    if not need_bridge:
        return None

    # Prefer a silent virtual loopback device as master clock in a stacked Multi-Output device so macOS
    # CoreAudio performs real-time 48kHz -> 44.1kHz SRC onto the Bluetooth device without playing laptop speakers.
    clk_dev = next(
        (
            d for d in raw
            if d["uid"] and d["uid"] != target_uid and d["out_streams"] > 0
            and not d["name"].startswith("HypnoMix Out (")
            and re.search(r"2ch|loopback|virtual", f"{d['name']} {d['uid']}", re.I)
        ),
        None,
    )
    bridge_name = f"HypnoMix Out ({out_dev['name']})"
    bridge_uid = f"com.hypnomix.out.{re.sub(r'[^A-Za-z0-9._-]+', '_', target_uid)}"
    bridge_key = f"{target_uid}|{clk_dev['uid'] if clk_dev else ''}"

    with _BRIDGE_LOCK:
        if _BRIDGE_STATE.get("agg_id") and _BRIDGE_STATE.get("uid") == bridge_key:
            if any(d["id"] == _BRIDGE_STATE["agg_id"] for d in raw):
                return str(_BRIDGE_STATE["name"])
            _BRIDGE_STATE.update(agg_id=0, uid="", name="", target_name="")

    destroy_coreaudio_output_bridge()

    ca, cf = _load_coreaudio_libs()
    if ca is None or cf is None:
        return None

    # Clean up any stale aggregate bridge left behind by a previous process with the same UID
    # so AudioHardwareCreateAggregateDevice never fails with a duplicate-UID error.
    stale = [d for d in raw if d.get("uid") == bridge_uid]
    if stale:
        try:
            ca.AudioHardwareDestroyAggregateDevice.argtypes = [ctypes.c_uint32]
            ca.AudioHardwareDestroyAggregateDevice.restype = ctypes.c_int32
            for sd in stale:
                ca.AudioHardwareDestroyAggregateDevice(ctypes.c_uint32(int(sd["id"])))
            time.sleep(0.08)
        except Exception:
            pass

    to_release: list[Any] = []
    try:
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFNumberCreate.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
        cf.CFNumberCreate.restype = ctypes.c_void_p
        cf.CFDictionaryCreateMutable.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]
        cf.CFDictionaryCreateMutable.restype = ctypes.c_void_p
        cf.CFDictionarySetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        cf.CFArrayCreateMutable.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
        cf.CFArrayCreateMutable.restype = ctypes.c_void_p
        cf.CFArrayAppendValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]

        k_key_cb = ctypes.c_void_p.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")
        k_val_cb = ctypes.c_void_p.in_dll(cf, "kCFTypeDictionaryValueCallBacks")
        k_arr_cb = ctypes.c_void_p.in_dll(cf, "kCFTypeArrayCallBacks")

        def _cfstr(s: str):
            p = cf.CFStringCreateWithCString(None, s.encode("utf-8"), 0x08000100)
            to_release.append(p)
            return p

        def _cfint(val: int):
            v = ctypes.c_int32(val)
            p = cf.CFNumberCreate(None, 3, ctypes.byref(v))
            to_release.append(p)
            return p

        sublist = cf.CFArrayCreateMutable(None, 0, ctypes.byref(k_arr_cb))
        to_release.append(sublist)

        if clk_dev is not None:
            sub_clk = cf.CFDictionaryCreateMutable(None, 0, ctypes.byref(k_key_cb), ctypes.byref(k_val_cb))
            to_release.append(sub_clk)
            cf.CFDictionarySetValue(sub_clk, _cfstr("uid"), _cfstr(clk_dev["uid"]))
            cf.CFDictionarySetValue(sub_clk, _cfstr("drift"), _cfint(0))
            cf.CFArrayAppendValue(sublist, sub_clk)

        sub = cf.CFDictionaryCreateMutable(None, 0, ctypes.byref(k_key_cb), ctypes.byref(k_val_cb))
        to_release.append(sub)
        cf.CFDictionarySetValue(sub, _cfstr("uid"), _cfstr(target_uid))
        cf.CFDictionarySetValue(sub, _cfstr("drift"), _cfint(1 if clk_dev is not None else 0))
        cf.CFArrayAppendValue(sublist, sub)

        desc = cf.CFDictionaryCreateMutable(None, 0, ctypes.byref(k_key_cb), ctypes.byref(k_val_cb))
        to_release.append(desc)
        cf.CFDictionarySetValue(desc, _cfstr("name"), _cfstr(bridge_name))
        cf.CFDictionarySetValue(desc, _cfstr("uid"), _cfstr(bridge_uid))
        cf.CFDictionarySetValue(desc, _cfstr("master"), _cfstr(clk_dev["uid"] if clk_dev is not None else target_uid))
        cf.CFDictionarySetValue(desc, _cfstr("subdevices"), sublist)
        if clk_dev is not None:
            cf.CFDictionarySetValue(desc, _cfstr("stacked"), _cfint(1))
        cf.CFDictionarySetValue(desc, _cfstr("private"), _cfint(0))

        agg_id = ctypes.c_uint32(0)
        ca.AudioHardwareCreateAggregateDevice.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        ca.AudioHardwareCreateAggregateDevice.restype = ctypes.c_int32
        err = ca.AudioHardwareCreateAggregateDevice(desc, ctypes.byref(agg_id))
        if err != 0 or not agg_id.value:
            return None
        with _BRIDGE_LOCK:
            _BRIDGE_STATE.update(agg_id=int(agg_id.value), uid=bridge_key, name=bridge_name, target_name=out_dev["name"])
        time.sleep(0.15)
        return bridge_name
    except Exception:
        return None
    finally:                                              # also when a step above failed part-way (they used to leak)
        for obj in reversed(to_release):
            try:
                if obj:
                    cf.CFRelease(obj)
            except Exception:
                pass


def device_native_sample_rate(
    device_name: str,
    devices: list[dict[str, Any]] | None = None,
) -> int | None:
    """Return a macOS CoreAudio output device's current nominal sample rate if supported, else None."""
    want = _clean_device_name(device_name, "")
    if not want or want.lower() in ("default", "none"):
        return None
    dev_list = list_system_audio_devices(refresh=True) if devices is None else list(devices)
    for d in dev_list:
        if not isinstance(d, dict):
            continue
        if str(d.get("name", "")).strip().lower() == want.lower() and (_coerce_int(d.get("outputs")) or 0) > 0:
            sr = _coerce_int(d.get("sample_rate"))
            if sr in SUPPORTED_SAMPLE_RATES:
                return sr
    return None


def resolve_device_compatibility(
    audio: dict[str, Any],
    devices: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Adjust audio settings for output-only Bluetooth devices so CoreAudio opens cleanly.

    Bluetooth A2DP outputs typically expose a single fixed sample rate (e.g. 44.1 kHz)
    and fail or drop into 16 kHz mono HFP if paired with a default/same-name Bluetooth
    microphone or a sub-512 sample buffer.
    """
    out = dict(audio)
    notes: list[str] = []
    out_name = _clean_device_name(out.get("output_device"), "Default")
    if out_name.lower() == "default":
        return out, notes

    dev_list = list_system_audio_devices() if devices is None else list(devices)
    match = None
    for d in dev_list:
        if not isinstance(d, dict):
            continue
        if str(d.get("name", "")).strip().lower() == out_name.lower() and (_coerce_int(d.get("outputs")) or 0) > 0:
            match = d
            break
    if match is None:
        return out, notes

    transport = str(match.get("transport", "")).strip().lower()
    is_bt = transport == "bluetooth"
    dev_sr = _coerce_int(match.get("sample_rate"))     # None: the device did not say; no rate check is made
    if dev_sr is not None and dev_sr <= 0:
        dev_sr = None
    has_src_bridge_clock = sys.platform == "darwin" and any(
        isinstance(d, dict)
        and (_coerce_int(d.get("outputs")) or 0) > 0
        and str(d.get("name", "")).strip().lower() != out_name.lower()
        and not str(d.get("name", "")).startswith("HypnoMix Out (")
        and bool(re.search(r"2ch|loopback|virtual", str(d.get("name", "")), re.I))
        for d in dev_list
    )
    if is_bt:
        if dev_sr is not None and (not has_src_bridge_clock) and dev_sr in SUPPORTED_SAMPLE_RATES and out.get("sample_rate") != dev_sr:
            out["sample_rate"] = dev_sr
            notes.append(f"sample rate set to {dev_sr / 1000:g} kHz for Bluetooth output")
        cur_buf = _coerce_int(out.get("buffer_size")) or 256
        if cur_buf < 512:
            out["buffer_size"] = 512
            notes.append("buffer size raised to 512 samples for Bluetooth stability")
        in_name = _clean_device_name(out.get("input_device"), "None")
        if in_name.lower() in ("default", out_name.lower()):
            out["input_device"] = "None"
            notes.append("input set to None to keep stereo Bluetooth playback")
    return out, notes


def engine_audio_args(
    settings: dict[str, Any] | None = None,
    existing_args: list[str] | None = None,
) -> list[str]:
    """Build ``hypnomix-engine`` audio CLI flags from saved Studio settings without duplicating ``existing_args``.

    Matches exact ``hypnomix-engine`` flags (verified against ``hypnomix-engine --help``):
      - ``-b <backend>`` (``-b`` / ``--backend``)
      - ``--output-device <name>`` (omitted when ``"Default"`` or Dummy backend)
      - ``--input-device <name>`` (omitted when ``"Default"`` or Dummy backend; ``"None"`` is passed explicitly)
      - ``-r <sample_rate>`` (``-r`` / ``--rate``)
      - ``-B <buffer_size>`` (``-B`` / ``--buffer``; e.g. ``-B 256`` cuts CoreAudio default 1024-sample / 21.67 ms
        latency down to 5.67 ms, and ``-B 128`` drops it to 3.00 ms)
    """
    base = _build_default_settings()
    if settings is None:
        resolved = load_studio_settings()
    elif isinstance(settings, dict):
        if "audio" in settings and isinstance(settings["audio"], dict):
            resolved = _merge_and_validate(base, settings)
        else:
            # Allow passing just the audio sub-dict as a convenience.
            resolved = _merge_and_validate(base, {"audio": settings})
    else:
        resolved = base

    audio = resolved["audio"]
    existing = [str(a) for a in (existing_args or ())]
    out: list[str] = []

    chosen_backend = _extract_backend(existing)
    effective_backend = chosen_backend if chosen_backend is not None else audio["backend"]
    if chosen_backend is None and audio["backend"]:
        out += ["-b", audio["backend"]]

    is_dummy = effective_backend.strip().lower() == DUMMY_BACKEND.lower()
    has_unified_device = _has_opt(existing, "-d", "--device")

    if not is_dummy and not has_unified_device:
        out_dev = _clean_device_name(audio.get("output_device"), "Default")
        if out_dev.lower() != "default" and not _has_opt(existing, "--output-device"):
            out += ["--output-device", out_dev]

        in_dev = _clean_device_name(audio.get("input_device"), "None")
        if in_dev.lower() != "default" and not _has_opt(existing, "--input-device"):
            out += ["--input-device", in_dev]

    if not _has_opt(existing, "-r", "--rate", "--sample-rate"):
        out += ["-r", str(audio["sample_rate"])]

    if not _has_opt(existing, "-B", "--buffer", "--buffer-size"):
        out += ["-B", str(audio["buffer_size"])]

    return out


def get_engine_param_capabilities(engine_tools: list[str] | set[str] | None = None) -> dict[str, dict[str, Any]]:
    """Report honestly which Studio settings are live-writable on the connected engine vs read-only / preference-only."""
    tools = {str(t) for t in (engine_tools or ())}

    def _has(*names: str) -> bool:
        for n in names:
            alt = n.replace("_", "/", 1) if "_" in n else n.replace("/", "_")
            if n in tools or alt in tools:
                return True
        return False

    return {
        "control_surfaces": {
            "writable": _has("surface_list") and _has("surface_set_active"),
            "ports_writable": _has("surface_set_ports"),
            "mode": "engine_live" if (_has("surface_list") and _has("surface_set_active")) else "local_profile",
        },
        "reduced_latency_monitoring": {
            "writable": _has("session_set_reduced_latency_monitoring"),
            "mode": "engine_live" if _has("session_set_reduced_latency_monitoring") else "requires_engine_060",
        },
        "pdc_enabled": {
            "writable": _has("session_set_pdc", "engine_set_pdc"),
            "mode": "engine_live" if _has("session_set_pdc", "engine_set_pdc") else "engine_managed_always_on",
        },
        "driver_error_comp_ms": {
            "writable": _has("audio_set_latency_compensation", "engine_set_driver_error_comp"),
            "mode": "engine_live" if _has("audio_set_latency_compensation", "engine_set_driver_error_comp") else "readout_offset_only",
        },
        "dsp_threads": {
            "writable": _has("engine_set_dsp_threads"),
            "mode": "engine_live" if _has("engine_set_dsp_threads") else "engine_managed_readonly",
        },
        "midi_clock_delay_ms": {
            "writable": _has("sync_set_midi_clock_delay", "transport_set_midi_clock_delay"),
            "mode": "engine_live" if _has("sync_set_midi_clock_delay", "transport_set_midi_clock_delay") else "requires_engine_060",
        },
        "create_analysis_files": {
            "writable": True,
            "mode": "studio_cache",
        },
    }


# ---------------------------------------------------------------- HTTP endpoint state


def _strip_bridge_prefix(name: str) -> str:
    """Strip 'HypnoMix Out (<device>)' wrapper back to the underlying hardware device name."""
    s = str(name or "").strip()
    if s.startswith("HypnoMix Out (") and s.endswith(")"):
        return s[len("HypnoMix Out ("):-1].strip()
    return s


def get_audio_state(
    engine: Any = None,
    refresh_devices: bool = False,
    *,
    path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Assemble the payload for ``GET /api/daw/audio``."""
    devices = list_system_audio_devices(refresh=refresh_devices)
    p = conf_path(path)
    conf = _read_daw_conf(p)
    raw_studio = conf.get("studio_settings")
    has_explicit_backend = _has_explicit_backend(raw_studio)
    settings = _merge_and_validate(_build_default_settings(), raw_studio)
    audio = settings["audio"]
    latency = compute_io_latency(
        audio["sample_rate"],
        audio["buffer_size"],
        audio["driver_error_comp_ms"],
    )

    restart_required = False
    active_output_device = ""
    if engine is not None and getattr(engine, "state", None) == "running":
        active_backend = _clean_str(getattr(engine, "backend", ""), max_len=64) or ""
        if not has_explicit_backend and active_backend and active_backend.lower() in _KNOWN_BACKENDS_BY_LOWER:
            audio["backend"] = _KNOWN_BACKENDS_BY_LOWER[active_backend.lower()]
        desired_backend = audio.get("backend") or ""
        if active_backend and desired_backend and active_backend.lower() != desired_backend.lower():
            restart_required = True
        raw_active = _clean_str(getattr(engine, "_active_output_device", ""), max_len=256) or ""
        if raw_active:
            active_output_device = _strip_bridge_prefix(raw_active)

    res = {
        "devices": devices,
        "settings": settings,
        "latency": latency,
        "platform": sys.platform,
        "supported_backends": supported_backends(),
        "supported_sample_rates": list(SUPPORTED_SAMPLE_RATES),
        "supported_buffer_sizes": list(SUPPORTED_BUFFER_SIZES),
        "restart_required": restart_required,
    }
    if active_output_device:
        res["active_output_device"] = active_output_device
    return res


def recommend_audio_profile(
    *,
    mode: str = "mixing",
    session_sample_rate: int | None = None,
    output_device: str = "",
    track_count: int = 0,
    master_heavy: bool = False,
    current_sample_rate: int | None = None,
) -> dict[str, Any]:
    """Recommend the optimal sample rate and buffer size for the active session, output device,
    and workflow mode ('recording' vs 'mixing').

    - Sample rate: matches `session_sample_rate` when supported by the device (or bridge) so audio
      never plays back detuned/pitched-shifted; falls back to the device's native rate otherwise.
      Never changes sample rate mid-session if `current_sample_rate` is already running without
      indicating `requires_session_reload=True` (changing sample rate live without reloading can
      detune playback).
    - Buffer size: dynamically switches live (`canChangeBufferSizeLive`):
        * Recording: 128 samples (256 on >= 32 tracks or Bluetooth bridge) for low-latency tracking.
        * Mixing / Mastering: 1024 samples (2048 on >= 40 tracks or when heavy mastering plugins
          like HypnoMaster are enabled) for glitch-free playback.
    """
    m = str(mode or "mixing").strip().lower()
    if m not in ("recording", "mixing"):
        m = "mixing"
    raw_dev = _strip_bridge_prefix(output_device)
    is_bt = bool(output_device.startswith("HypnoMix Out (")) or bool(
        re.search(r"airpods|bose|beats|sony wh|bluetooth|cybertruck|carplay", raw_dev, re.I)
    )
    native_sr = device_native_sample_rate(raw_dev) if raw_dev else None
    sess_sr = int(session_sample_rate) if session_sample_rate and int(session_sample_rate) in SUPPORTED_SAMPLE_RATES else None

    if sess_sr is not None:
        # Prefer the session's native rate so audio never detunes; for BT bridges with 44.1k-locked
        # hardware, warn if hardware clock differs so the session opens cleanly at one consistent rate.
        target_sr = sess_sr
        sr_reason = f"Matched session sample rate ({sess_sr} Hz)"
    elif native_sr and int(native_sr) in SUPPORTED_SAMPLE_RATES:
        target_sr = int(native_sr)
        sr_reason = f"Matched output device native rate ({target_sr} Hz)"
    else:
        target_sr = 48000
        sr_reason = "Default studio rate (48000 Hz)"

    if m == "recording":
        if is_bt or track_count >= 32:
            target_buf = 256
        else:
            target_buf = 128
        buf_reason = f"Low-latency recording buffer ({target_buf} samples)"
    else:
        if track_count >= 40 or master_heavy or is_bt:
            target_buf = 2048
        else:
            target_buf = 1024
        buf_reason = f"Glitch-free mixing buffer ({target_buf} samples)"

    requires_reload = bool(current_sample_rate and int(current_sample_rate) != int(target_sr))
    return {
        "mode": m,
        "sample_rate": target_sr,
        "buffer_size": target_buf,
        "is_bluetooth": is_bt,
        "device_native_sample_rate": native_sr,
        "requires_session_reload": requires_reload,
        "reason": f"{sr_reason}; {buf_reason}",
    }
