"""HypnoDAW · Embedded Zero-Daemon HypnoJam (Magenta RealTime 3) Backend.

Supervises the local `hypnomix-mrt3d` / `hypnomix-mrt3d-ggml` accompaniment
sidecar daemon (Apple Silicon Metal/MLX, Windows CUDA/Vulkan, Linux Vulkan),
runs offline bar-aligned accompaniment via `mrt-generate` (`mrt.cpp v0.5.0`),
and exposes the Studio HTTP routes:

  GET  /api/daw/hypnojam/status  -> daemon status, availability, config, telemetry
  GET  /api/daw/hypnojam/tracks  -> list open Studio tracks via engine MCP
  POST /api/daw/hypnojam/start   -> auto-start daemon (or reuse running instance)
  POST /api/daw/hypnojam/stop    -> cleanly stop Studio-managed daemon
  POST /api/daw/hypnojam/config  -> validate & forward prompt/role/sliders
  POST /api/daw/hypnojam/reset   -> reset live accompaniment groove context
  POST /api/daw/hypnojam/setup   -> 1-click zero-feedback DAW jam & record setup (with Silent Guide Track)
  POST /api/daw/hypnojam/render  -> offline bar-aligned MRT3 accompaniment via mrt-generate
  POST /api/daw/hypnojam/generate -> offline MRT2 MIDI-to-audio / continuation render via mrt-generate
"""
from __future__ import annotations

import atexit
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from hypnomix.core import loopback, tools

DEFAULT_PORT = 17393
START_WAIT_TIMEOUT = 5.0
POLL_INTERVAL = 0.15
HTTP_TIMEOUT = 2.0
BUDGET_MS = 40.0

# Plugin parameter indices for HypnoJam (CLAP / VST3 / AUv2)
PARAM_ROLE = 0
PARAM_WET_MIX = 2
PARAM_DRY_MIX = 3
PARAM_INPUT_SOURCE = 4  # 0.0 = Main In, 1.0 = Sidechain

# 0..7 Studio / plugin role index <-> daemon target_role (-1..6)
ROLE_CATALOG: list[dict[str, Any]] = [
    {"id": 0, "slug": "auto", "label": "Auto", "daemon_role": -1},
    {"id": 1, "slug": "bass", "label": "Bass", "daemon_role": 0},
    {"id": 2, "slug": "drums", "label": "Drums", "daemon_role": 1},
    {"id": 3, "slug": "other", "label": "Keys / Pads / Chords", "daemon_role": 2},
    {"id": 4, "slug": "bass_drums", "label": "Bass + Drums", "daemon_role": 3},
    {"id": 5, "slug": "bass_other", "label": "Bass + Keys", "daemon_role": 4},
    {"id": 6, "slug": "drums_other", "label": "Texture / Percussion", "daemon_role": 5},
    {"id": 7, "slug": "full_band", "label": "Full Band", "daemon_role": 6},
]

_ROLE_TO_DAEMON = {r["id"]: r["daemon_role"] for r in ROLE_CATALOG}
_DAEMON_TO_ROLE = {r["daemon_role"]: r["id"] for r in ROLE_CATALOG}

DEFAULT_CONFIG: dict[str, Any] = {
    "prompt": "tight organic acoustic drums following my groove",
    "role": 2,
    "role_strength": 3.6,
    "audio_follow": 0.6,
    "style_strength": 1.4,
    "creativity": 1.0,
    "temperature": 1.0,
    "mirror": 0.0,
}

_SLIDER_BOUNDS: dict[str, tuple[float, float]] = {
    "temperature": (0.05, 2.0),
    "creativity": (0.05, 2.0),
    "role_strength": (-1.0, 6.0),
    "audio_follow": (0.0, 4.0),
    "style_strength": (0.0, 4.0),
    "mirror": (0.0, 1.0),
}

_LOCK = threading.RLock()
_MANAGED_PROC: subprocess.Popen[Any] | None = None
_MANAGED_PID: int | None = None
_MANAGED_LOG_FH: Any = None
_CONFIG: dict[str, Any] = dict(DEFAULT_CONFIG)
_LAST_ERROR: str = ""
_LEGACY_DAEMON_API: bool = False
# True while saved settings have not reached the daemon yet (saved while it was
# stopped, or it was started with only the prompt and role on its command line).
_CONFIG_PENDING: bool = False
# The daemon log is appended to on every start: keep it from growing forever.
_DAEMON_LOG_MAX_BYTES = 5 * 1024 * 1024


# ---------------------------------------------------------------------------
# Platform, Binary & Weights Discovery
# ---------------------------------------------------------------------------

def is_apple_silicon() -> bool:
    """True on Apple Silicon macOS (M1/M2/M3/M4) where MLX real-time inference runs."""
    return sys.platform == "darwin" and platform.machine().lower() in ("arm64", "aarch64")


_GPU_PROBE_TTL = 60.0                  # seconds one nvidia-smi / vulkaninfo answer is kept
_GPU_PROBES: dict[tuple[Any, ...], tuple[float, bool]] = {}
_GPU_PROBES_LOCK = threading.Lock()


def _cached_probe(key: tuple[Any, ...], probe: Any) -> bool:
    """`probe()` at most once per _GPU_PROBE_TTL for `key`. Every status poll asked both backends, and each asked
    nvidia-smi and vulkaninfo (3 s timeout each): up to 4 processes and ~12 s per poll on a PC without a GPU."""
    now = time.monotonic()
    with _GPU_PROBES_LOCK:
        hit = _GPU_PROBES.get(key)
        if hit is not None and now - hit[0] < _GPU_PROBE_TTL:
            return hit[1]
    value = bool(probe())
    with _GPU_PROBES_LOCK:
        _GPU_PROBES[key] = (now, value)
    return value


def has_cuda_gpu(min_vram_mb: int = 7500) -> bool:
    """True on Windows/Linux machines with an NVIDIA CUDA GPU meeting the 8 GB VRAM real-time threshold."""
    if sys.platform == "darwin":
        return False
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        return False
    return _cached_probe(("cuda", nvsmi, min_vram_mb), lambda: _probe_cuda(nvsmi, min_vram_mb))


def _probe_cuda(nvsmi: str, min_vram_mb: int) -> bool:
    try:
        r = subprocess.run(
            [nvsmi, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=3, stdin=subprocess.DEVNULL, **tools.no_window_kwargs(),
        )
        if r.returncode != 0:
            return False
        for line in (r.stdout or "").splitlines():
            try:
                if float(line.strip()) >= float(min_vram_mb):
                    return True
            except ValueError:
                continue
    except Exception:
        return False
    return False


def has_vulkan_gpu() -> bool:
    """True on Windows/Linux machines with a hardware Vulkan GPU (never loader-only or software CPU ICDs)."""
    if sys.platform == "darwin":
        return False
    vkinfo = shutil.which("vulkaninfo")
    return _cached_probe(("vulkan", vkinfo, sys.platform), lambda: _probe_vulkan(vkinfo))


def _probe_vulkan(vkinfo: str | None) -> bool:
    if vkinfo:
        try:
            r = subprocess.run(
                [vkinfo, "--summary"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=3, stdin=subprocess.DEVNULL, **tools.no_window_kwargs(),
            )
            if r.returncode == 0:
                out = (r.stdout or "").upper()
                if "PHYSICAL_DEVICE_TYPE_DISCRETE_GPU" in out or "PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU" in out:
                    return True
                if "DEVICE_TYPE" in out or "DEVICETYPE" in out:
                    return False
        except Exception:
            pass
    if sys.platform != "win32":
        has_dri = any(Path("/dev/dri").glob("renderD*")) if Path("/dev/dri").is_dir() else False
        if not has_dri:
            return False
        for icd_dir in (Path("/usr/share/vulkan/icd.d"), Path("/etc/vulkan/icd.d")):
            try:
                if icd_dir.is_dir():
                    for child in icd_dir.iterdir():
                        nm = child.name.lower()
                        if child.suffix.lower() == ".json" and "lvp" not in nm and "swiftshader" not in nm:
                            return True
            except OSError:
                continue
    return False


def compute_backend() -> str:
    """Hardware compute backend for mrt.cpp: 'metal', 'cuda', 'vulkan', or 'cpu'."""
    override = os.environ.get("HYPNOMIX_MRT3_COMPUTE", "").strip().lower()
    if override in ("metal", "cuda", "vulkan", "cpu"):
        return override
    if is_apple_silicon():
        return "metal"
    if has_cuda_gpu():
        return "cuda"
    if has_vulkan_gpu():
        return "vulkan"
    return "cpu"


def _has_mlx_weights(weights_dir: str | None) -> bool:
    if not weights_dir:
        return False
    p = Path(weights_dir)
    return (p / "models" / "mrt3_base" / "mrt3_base.mlxfn").is_file() or (p / "mrt3_base.mlxfn").is_file()


def find_gguf_models(weights_dir: str | None = None) -> tuple[str, str] | None:
    """Return (model_gguf, codec_gguf) paths when MRT3 GGUF weights are present."""
    candidates: list[Path] = []
    if weights_dir:
        candidates.append(Path(weights_dir))
    env_weights = os.environ.get("HYPNOMIX_MRT3_WEIGHTS", "").strip()
    if env_weights:
        candidates.append(_env_path(env_weights))
    candidates.append(_hypnomix_home() / "models" / "mrt3")
    candidates.append(_hypnomix_home() / "models" / "magenta-rt-v3")

    model_names = (
        "magenta-realtime-3-base-Q4_K_M.gguf",
        "magenta-realtime-3-base-Q8_0.gguf",
        "magenta-realtime-3-base-F16.gguf",
        "magenta-realtime-3-base-F32.gguf",
    )
    codec_names = (
        "spectrostream-mrt3-F32.gguf",
        "spectrostream-mrt3-F16.gguf",
    )
    for d in candidates:
        try:
            if not d.is_dir():
                continue
            m = next((d / nm for nm in model_names if (d / nm).is_file()), None)
            c = next((d / nm for nm in codec_names if (d / nm).is_file()), None)
            if m and c:
                return str(m), str(c)
        except OSError:
            continue
    return None


def find_mrt2_model(weights_dir: str | None = None) -> tuple[str, str] | None:
    """Return (mrt2_gguf, codec_gguf) paths when an MRT2 GGUF checkpoint & SpectroStream codec are present."""
    candidates: list[Path] = []
    if weights_dir:
        candidates.append(Path(weights_dir))
    env_weights = os.environ.get("HYPNOMIX_MRT3_WEIGHTS", "").strip()
    if env_weights:
        candidates.append(_env_path(env_weights))
    candidates.append(_hypnomix_home() / "models" / "mrt3")
    candidates.append(_hypnomix_home() / "models" / "magenta-rt-v3")

    mrt2_names = (
        "magenta-realtime-2-base-Q8_0.gguf",
        "magenta-realtime-2-base-Q4_K_M.gguf",
        "magenta-realtime-2-small-Q8_0.gguf",
        "magenta-realtime-2-small-Q4_K_M.gguf",
    )
    codec_names = (
        "spectrostream-mrt3-F32.gguf",
        "spectrostream-mrt3-F16.gguf",
    )
    for d in candidates:
        try:
            if not d.is_dir():
                continue
            m = next((d / nm for nm in mrt2_names if (d / nm).is_file()), None)
            c = next((d / nm for nm in codec_names if (d / nm).is_file()), None)
            if m and c:
                return str(m), str(c)
        except OSError:
            continue
    return None


def find_mrt_generate_binary() -> str | None:
    """Locate the `mrt-generate` offline/streaming CLI from mrt.cpp v0.5.0."""
    candidates: list[Path] = []
    env_bin = os.environ.get("HYPNOMIX_MRT_GENERATE_BIN", "").strip()
    if env_bin:
        candidates.append(_env_path(env_bin))
    bn = "mrt-generate.exe" if sys.platform == "win32" else "mrt-generate"
    try:
        exe_parent = Path(sys.executable).resolve().parent
        candidates.extend([
            exe_parent / bn,
            exe_parent / "bin" / bn,
            exe_parent.parent / "Resources" / "bin" / bn,
        ])
    except OSError:
        pass
    try:
        candidates.append(Path(__file__).resolve().parents[2] / "bin" / bn)
    except (IndexError, OSError):
        pass
    which_bin = shutil.which(bn)
    if which_bin:
        candidates.append(Path(which_bin))
    candidates.append(_hypnomix_home() / "bin" / bn)
    candidates.append(Path.home() / "Library" / "Application Support" / "HypnoMix" / "bin" / bn)
    for cand in candidates:
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue
    return None


def preferred_backend() -> str:
    """Select the local HypnoJam inference backend: 'ggml' (mrt.cpp Metal/CUDA/Vulkan), 'mlx', or 'unsupported'."""
    override = os.environ.get("HYPNOMIX_MRT3_BACKEND", "").strip().lower()
    if override in ("mlx", "ggml"):
        return override
    if is_apple_silicon():
        wdir = find_weights_dir()
        if find_gguf_models(wdir) is not None and not _has_mlx_weights(wdir):
            return "ggml"
        return "mlx"
    if has_cuda_gpu() or has_vulkan_gpu():
        return "ggml"
    return "unsupported"


def daemon_port() -> int:
    """Configured loopback port for hypnomix-mrt3d (default 17393)."""
    raw = os.environ.get("HYPNOMIX_MRT3D_PORT", "").strip()
    if raw:
        try:
            port = int(raw)
            if 1 <= port <= 65535:
                return port
        except ValueError:
            pass
    return DEFAULT_PORT


def daemon_base_url() -> str:
    """Loopback base URL for hypnomix-mrt3d (respects HYPNOMIX_MRT3D_URL & HYPNOMIX_MRT3D_PORT)."""
    raw = os.environ.get("HYPNOMIX_MRT3D_URL", "").strip().rstrip("/")
    if raw:
        if not loopback.is_loopback(raw):
            raise ValueError(f"HYPNOMIX_MRT3D_URL must point to loopback (got {raw!r})")
        return raw
    return f"http://127.0.0.1:{daemon_port()}"


def _effective_port(base_url: str) -> int:
    try:
        port = urllib.parse.urlparse(base_url).port
    except ValueError:
        # e.g. HYPNOMIX_MRT3D_URL=http://127.0.0.1:99999 or a non-numeric port
        port = None
    if port:
        return int(port)
    return daemon_port()


def _env_path(raw: str) -> Path:
    """A path from an environment setting, `~` expanded when possible.

    "~name" for a user this computer does not have stays as written instead of
    raising RuntimeError on every status check.
    """
    p = Path(raw)
    try:
        return p.expanduser()
    except RuntimeError:
        return p


def _hypnomix_home() -> Path:
    env_home = os.environ.get("HYPNOMIX_HOME", "").strip()
    if env_home:
        return _env_path(env_home)
    return Path.home() / ".hypnomix"


def find_daemon_binary() -> str | None:
    """Locate the `hypnomix-mrt3d` or `hypnomix-mrt3d-ggml` binary across env override, app bundle, PATH, and App Support."""
    candidates: list[Path] = []

    env_bin = os.environ.get("HYPNOMIX_MRT3D_BIN", "").strip()
    if env_bin:
        candidates.append(_env_path(env_bin))

    is_win = sys.platform == "win32"
    bin_names = (
        ("hypnomix-mrt3d-ggml.exe", "hypnomix-mrt3d.exe")
        if is_win else
        ("hypnomix-mrt3d", "hypnomix-mrt3d-ggml")
    )

    try:
        exe_parent = Path(sys.executable).resolve().parent
        for bn in bin_names:
            candidates.append(exe_parent / bn)
            candidates.append(exe_parent / "bin" / bn)
            candidates.append(exe_parent.parent / "Resources" / "bin" / bn)
    except OSError:
        pass

    try:
        for bn in bin_names:
            candidates.append(Path(__file__).resolve().parents[2] / "bin" / bn)
    except (IndexError, OSError):
        pass

    for bn in bin_names:
        which_bin = shutil.which(bn)
        if which_bin:
            candidates.append(Path(which_bin))

    for bn in bin_names:
        candidates.append(Path.home() / "Library" / "Application Support" / "HypnoMix" / "bin" / bn)
        candidates.append(_hypnomix_home() / "bin" / bn)

    for cand in candidates:
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue
    return None


def _weights_dir_valid(path: Path) -> bool:
    """True when `path` is a directory containing Magenta RealTime 3 model files (MLX or GGUF)."""
    try:
        if not path.is_dir():
            return False
        if (path / "models" / "mrt3_base" / "mrt3_base.mlxfn").is_file():
            return True
        if (path / "mrt3_base.mlxfn").is_file():
            return True
        models_sub = path / "models"
        if models_sub.is_dir() and any(models_sub.iterdir()):
            return True
        for child in path.iterdir():
            if child.is_file() and child.suffix.lower() in (".mlxfn", ".gguf", ".tflite", ".safetensors", ".bin"):
                return True
    except OSError:
        return False
    return False


def find_weights_dir() -> str | None:
    """Locate the Magenta RealTime 3 weights directory (MLX or GGUF)."""
    candidates: list[Path] = []
    env_weights = os.environ.get("HYPNOMIX_MRT3_WEIGHTS", "").strip()
    if env_weights:
        candidates.append(_env_path(env_weights))
    candidates.append(Path.home() / "Documents" / "Magenta" / "magenta-rt-v3")
    candidates.append(_hypnomix_home() / "models" / "magenta-rt-v3")        # where the optional HypnoJam download puts it
    candidates.append(_hypnomix_home() / "models" / "mrt3")

    for cand in candidates:
        if _weights_dir_valid(cand):
            return str(cand)
    return None


def _engine_offer(backend: str) -> str:
    """Where a person gets the missing engine: the exact place in Setup, or "" when this version has none for this computer."""
    try:
        if backend in ("ggml", "mlx"):
            from hypnomix import extras
            if extras._extra_support("hypnojam_ggml")[0]:
                return f"Setup > Extras > {extras.EXTRAS['hypnojam_ggml']['title']}"
        from hypnomix.app import native_plugins
        for o in native_plugins.manifest()["optional"]:
            view = native_plugins._optional_view(o)
            if view["id"] == "hypnojam-engine" and view["published"] and view["supported"]:
                return f"Setup > Extras > {view['name']}"
    except Exception:
        pass
    return ""


def _unavailable_details(
    apple_silicon: bool,
    binary: str | None,
    weights_dir: str | None,
    backend: str | None = None,
) -> tuple[str, str]:
    eff_backend = backend if backend is not None else ("mlx" if apple_silicon else "unsupported")
    if eff_backend == "unsupported":
        return (
            "HypnoJam accompaniment requires an Apple Silicon Mac (Metal) or a Windows/Linux PC with an NVIDIA CUDA or Vulkan GPU.",
            _INSTEAD,
        )
    if not binary or not weights_dir:
        offer = _engine_offer(eff_backend)
        what = "engine binary" if not binary else "model weights"
        if offer:
            return f"HypnoJam needs a download before it can play (missing: {what}).", f"Get it in {offer}."
        return (
            f"HypnoJam needs its optional download before it can play (missing: {what}).",
            "Get it in Setup → Extras → HypnoJam AI Bandmate (~1.9 GB optional download).",
        )
    return "", ""


_INSTEAD = "For drums use Groove Drummer. For bass, guitar or keys, select some bars and choose Ask AI."


# ---------------------------------------------------------------------------
# Loopback HTTP Client to hypnomix-mrt3d
# ---------------------------------------------------------------------------

def _parse_daemon_body(raw: str) -> dict[str, Any]:
    """The daemon's JSON reply as a dict. A reply that is not JSON still came
    from a running daemon, so it is kept as text instead of being treated as
    "daemon unreachable" (which would queue the settings again)."""
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {"text": raw[:2000]}
    return data if isinstance(data, dict) else {"value": data}


def _http_error_reply(exc: urllib.error.HTTPError) -> tuple[int, dict[str, Any] | None]:
    """The daemon's error answer; its connection is closed here, not left for the garbage collector."""
    try:
        try:
            raw = exc.read().decode("utf-8", errors="replace")
            data = json.loads(raw) if raw.strip() else {}
        except Exception:
            data = {"error": str(exc)}
        return int(exc.code), data if isinstance(data, dict) else {"error": str(exc)}
    finally:
        try:
            exc.close()
        except Exception:
            pass


def _daemon_http_get(path: str, timeout: float = HTTP_TIMEOUT) -> tuple[int, dict[str, Any] | None]:
    url = f"{daemon_base_url()}{path}"
    req = urllib.request.Request(url, method="GET")
    try:
        with loopback.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return int(resp.status), _parse_daemon_body(raw)
    except urllib.error.HTTPError as exc:
        return _http_error_reply(exc)
    except Exception:
        return 0, None


def _daemon_http_post(
    path: str,
    payload: dict[str, Any],
    timeout: float = HTTP_TIMEOUT,
) -> tuple[int, dict[str, Any] | None]:
    url = f"{daemon_base_url()}{path}"
    raw_body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=raw_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with loopback.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return int(resp.status), _parse_daemon_body(raw)
    except urllib.error.HTTPError as exc:
        return _http_error_reply(exc)
    except Exception:
        return 0, None


def _probe_daemon(timeout: float = 0.8) -> dict[str, Any] | None:
    code, data = _daemon_http_get("/status", timeout=timeout)
    if code == 200 and isinstance(data, dict):
        return data
    return None


# ---------------------------------------------------------------------------
# Input Validation
# ---------------------------------------------------------------------------

def _parse_finite_float(val: Any, name: str, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    num = float(val)
    if not math.isfinite(num):
        raise ValueError(f"{name} must be finite")
    if lo is not None and num < lo:
        raise ValueError(f"{name} must be >= {lo}")
    if hi is not None and num > hi:
        raise ValueError(f"{name} must be <= {hi}")
    return num


def _parse_role(val: Any) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError("role must be an integer between 0 and 7")
    if val < 0 or val > 7:
        raise ValueError(f"role must be between 0 and 7 (got {val})")
    return int(val)


def _parse_prompt(val: Any) -> str:
    if not isinstance(val, str):
        raise ValueError("prompt must be a string")
    cleaned = val.strip()
    if len(cleaned) > 512:
        raise ValueError("prompt is too long (max 512 characters)")
    if any(ord(ch) < 32 and ch not in "\t\n\r" or ord(ch) == 127 for ch in cleaned):
        # a NUL can not go on a command line (Popen raises ValueError) and, once saved, broke every later start
        raise ValueError("prompt contains control characters")
    return cleaned[:255]


def _validate_config_patch(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValueError("request body must be a JSON object")

    patch: dict[str, Any] = {}
    if "prompt" in body and body["prompt"] is not None:
        patch["prompt"] = _parse_prompt(body["prompt"])
    if "role" in body and body["role"] is not None:
        patch["role"] = _parse_role(body["role"])

    for key, (lo, hi) in _SLIDER_BOUNDS.items():
        if key in body and body[key] is not None:
            patch[key] = _parse_finite_float(body[key], key, lo=lo, hi=hi)

    if "creativity" in patch and "temperature" not in patch:
        patch["temperature"] = patch["creativity"]
    elif "temperature" in patch and "creativity" not in patch:
        patch["creativity"] = patch["temperature"]

    return patch


# ---------------------------------------------------------------------------
# Process Supervision & Lifecycle
# ---------------------------------------------------------------------------

def _is_managed_alive_locked() -> bool:
    global _MANAGED_PROC, _MANAGED_PID, _MANAGED_LOG_FH
    if _MANAGED_PROC is None:
        return False
    if _MANAGED_PROC.poll() is not None:
        _MANAGED_PROC = None
        _MANAGED_PID = None
        if _MANAGED_LOG_FH is not None:
            _close_daemon_log(_MANAGED_LOG_FH)
            _MANAGED_LOG_FH = None
        return False
    return True


def _rotate_daemon_log(log_path: Path) -> None:
    """Keep one previous log (`.log.1`) once the current one passes the size limit."""
    try:
        if log_path.is_file() and log_path.stat().st_size > _DAEMON_LOG_MAX_BYTES:
            os.replace(log_path, log_path.with_name(log_path.name + ".1"))
    except OSError:
        pass  # still open elsewhere (Windows) or not writable: keep appending


def _open_daemon_log() -> tuple[Any, str]:
    """Open the daemon log for appending.

    Falls back to the temp folder, then to no log at all: a log that cannot
    be opened must never stop HypnoJam from starting.
    """
    candidates = [_hypnomix_home() / "hypnomix-mrt3d.log"]
    try:
        candidates.append(Path(tempfile.gettempdir()) / "hypnomix-mrt3d.log")
    except OSError:
        pass
    for log_path in candidates:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            _rotate_daemon_log(log_path)
            fh = open(log_path, "a", encoding="utf-8")
            return fh, str(log_path)
        except OSError:
            continue
    return subprocess.DEVNULL, ""


def _close_daemon_log(fh: Any) -> None:
    close = getattr(fh, "close", None)  # subprocess.DEVNULL is a plain int
    if close is None:
        return
    try:
        close()
    except Exception:
        pass


def _mark_config_pending() -> None:
    global _CONFIG_PENDING
    with _LOCK:
        _CONFIG_PENDING = True


def _flush_pending_config() -> None:
    """Send settings saved while HypnoJam was not reachable, now that it is.

    One attempt per call. The settings stay pending only when the daemon
    could not be reached at all, so a daemon that rejects them is not sent
    the same request on every status check.
    """
    global _CONFIG_PENDING
    with _LOCK:
        if not _CONFIG_PENDING:
            return
        _CONFIG_PENDING = False
        cfg = dict(_CONFIG)
    try:
        code, _resp = _forward_config_to_daemon(cfg)
    except Exception:
        code = 0
    if code == 0:
        with _LOCK:
            _CONFIG_PENDING = True


def shutdown() -> bool:
    """Cleanly terminate any hypnomix-mrt3d process spawned by Studio.

    Never terminates an externally started daemon that Studio did not spawn.
    Returns True if a managed process was terminated, False otherwise.
    """
    global _MANAGED_PROC, _MANAGED_PID, _MANAGED_LOG_FH
    with _LOCK:
        proc = _MANAGED_PROC
        log_fh = _MANAGED_LOG_FH
        _MANAGED_PROC = None
        _MANAGED_PID = None
        _MANAGED_LOG_FH = None

    stopped = False
    if proc is not None:
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=1.5)
                    except Exception:
                        pass
                stopped = True
        except Exception:
            pass

    if log_fh is not None:
        _close_daemon_log(log_fh)
    return stopped


atexit.register(shutdown)


def _normalize_daemon_role(raw_role: Any) -> int:
    try:
        r = int(raw_role)
    except (TypeError, ValueError):
        return int(_CONFIG["role"])
    if r == -1:
        return 0
    if _LEGACY_DAEMON_API and r in _DAEMON_TO_ROLE:
        return _DAEMON_TO_ROLE[r]
    if 0 <= r <= 7:
        return r
    return int(_CONFIG["role"])


def _safe_float_or_none(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return round(f, 2) if math.isfinite(f) else None


def apply_human_profile_guidance(
    artist_id: str = "default",
    project_id: str = "default",
    role_slug: str | None = None,
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Compute HypnoJam conditioning defaults from the project's HumanFeelProfile."""
    from hypnomix.store.human_profile import HumanFeelProfile

    profile = HumanFeelProfile(artist_id=artist_id, project_id=project_id, base_dir=base_dir)
    guidance = profile.compute_prompt_guidance(tool="hypnojam", role=role_slug)
    dsp = guidance.get("dsp_params") or {}
    return {
        "ok": True,
        "artist_id": profile.artist_id,
        "project_id": profile.project_id,
        "human_feel_preserve": profile.human_feel_preserve,
        "ai_support_level": profile.ai_support_level,
        "learned_summary": list(guidance.get("learned_summary") or []),
        "prompt_modifiers": list(guidance.get("prompt_modifiers") or []),
        "recommended_config": {
            "audio_follow": float(dsp.get("hypnojam_audio_follow", DEFAULT_CONFIG["audio_follow"])),
            "creativity": float(dsp.get("hypnojam_creativity", DEFAULT_CONFIG["creativity"])),
            "temperature": float(dsp.get("hypnojam_creativity", DEFAULT_CONFIG["temperature"])),
            "role_strength": float(dsp.get("hypnojam_role_strength", DEFAULT_CONFIG["role_strength"])),
        },
        "guidance": guidance,
    }


def _safe_human_feel_snapshot(
    artist_id: str = "default",
    project_id: str = "default",
    base_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    try:
        info = apply_human_profile_guidance(artist_id=artist_id, project_id=project_id, base_dir=base_dir)
        return {
            "artist_id": info["artist_id"],
            "project_id": info["project_id"],
            "human_feel_preserve": info["human_feel_preserve"],
            "ai_support_level": info["ai_support_level"],
            "learned_summary": info["learned_summary"],
            "recommended_config": info["recommended_config"],
        }
    except Exception:
        return None


def get_status(
    artist_id: str = "default",
    project_id: str = "default",
    *,
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Return structured HypnoJam daemon availability, state, config, and telemetry.

    ``artist_id`` and ``project_id`` pick whose Human Feel profile the snapshot shows.
    """
    apple_silicon = is_apple_silicon()
    backend = preferred_backend()
    comp_backend = compute_backend()
    platform_ok = apple_silicon or (backend == "ggml")
    binary = find_daemon_binary()
    mrt_gen_binary = find_mrt_generate_binary()
    weights_dir = find_weights_dir()
    gguf_models = find_gguf_models(weights_dir)
    mrt2_models = find_mrt2_model(weights_dir)
    base_url = daemon_base_url()
    port = _effective_port(base_url)

    with _LOCK:
        managed = _is_managed_alive_locked()
        cfg = dict(_CONFIG)
        last_err = _LAST_ERROR

    remote = _probe_daemon(timeout=0.8)
    running = remote is not None
    live_available = bool(running or (platform_ok and binary and weights_dir))
    offline_available = bool(platform_ok and mrt_gen_binary and gguf_models is not None)
    mrt2_available = bool(platform_ok and mrt_gen_binary and mrt2_models is not None)
    available = bool(live_available or offline_available or mrt2_available)
    reason = ""
    setup_hint = ""
    if not available:
        reason, setup_hint = _unavailable_details(apple_silicon, binary or mrt_gen_binary, weights_dir, backend=backend)

    busy_ms: float | None = None
    frame_ms: float | None = None
    latency_ms: float | None = None
    frames_generated = 0
    resync_events = 0
    text_encoder_status = 0
    daemon_pid: int | None = None
    state = "standby" if available else "unavailable"
    starting = False

    if remote is not None:
        remote_state = str(remote.get("state") or "running").strip().lower()
        state = remote_state or "running"
        starting = state in ("loading", "priming")
        if not starting:
            _flush_pending_config()
        if isinstance(remote.get("prompt"), str) and remote["prompt"].strip():
            cfg["prompt"] = remote["prompt"].strip()
        if "role" in remote and remote["role"] is not None:
            cfg["role"] = _normalize_daemon_role(remote["role"])
        for k, rkey in (
            ("role_strength", "role_strength"),
            ("audio_follow", "audio_follow"),
            ("style_strength", "style_strength"),
            ("temperature", "temperature"),
            ("creativity", "creativity"),
            ("mirror", "mirror"),
        ):
            rv = _safe_float_or_none(remote.get(rkey))
            if rv is not None:
                cfg[k] = rv
        busy_ms = _safe_float_or_none(remote.get("busy_ms"))
        frame_ms = _safe_float_or_none(remote.get("frame_ms"))
        latency_ms = _safe_float_or_none(remote.get("latency_ms"))
        if latency_ms is None and frame_ms is not None:
            latency_ms = frame_ms
        elif latency_ms is None and busy_ms is not None:
            latency_ms = busy_ms
        try:
            frames_generated = int(remote.get("frames_generated") or 0)
        except (TypeError, ValueError, OverflowError):
            frames_generated = 0
        try:
            resync_events = int(remote.get("resync_events") or 0)
        except (TypeError, ValueError, OverflowError):
            resync_events = 0
        try:
            text_encoder_status = int(remote.get("text_encoder_status") or 0)
        except (TypeError, ValueError, OverflowError):
            text_encoder_status = 0
        try:
            pid_val = int(remote.get("pid") or 0)
            daemon_pid = pid_val if pid_val > 0 else None
        except (TypeError, ValueError, OverflowError):
            daemon_pid = None
    elif managed:
        state = "loading"
        starting = True
        with _LOCK:
            daemon_pid = _MANAGED_PID
    elif last_err and available:
        state = "error"

    return {
        "ok": True,
        "available": available,
        "live_available": live_available,
        "offline_available": offline_available,
        "mrt2_available": mrt2_available,
        "mrt2_model": mrt2_models[0] if mrt2_models else None,
        "running": running,
        "starting": starting,
        "managed": bool(managed),
        "state": state,
        "backend": backend,
        "compute_backend": comp_backend,
        "apple_silicon": apple_silicon,
        "binary": binary,
        "mrt_generate_binary": mrt_gen_binary,
        "weights_dir": weights_dir,
        "url": base_url,
        "port": port,
        "reason": reason,
        "setup_hint": setup_hint,
        "prompt": cfg["prompt"],
        "role": cfg["role"],
        "roles": list(ROLE_CATALOG),
        "config": cfg,
        "telemetry": {
            "busy_ms": busy_ms,
            "frame_ms": frame_ms,
            "latency_ms": latency_ms,
            "frames_generated": frames_generated,
            "resync_events": resync_events,
            "text_encoder_status": text_encoder_status,
            "pid": daemon_pid,
            "budget_ms": BUDGET_MS,
        },
        "busy_ms": busy_ms,
        "frame_ms": frame_ms,
        "latency_ms": latency_ms,
        "human_feel": _safe_human_feel_snapshot(artist_id, project_id, base_dir),
        "error": last_err,
    }


def _forward_config_to_daemon(patch: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Forward validated config patch to daemon `/config`, with fallback to `/prompt` + `/params`."""
    global _LEGACY_DAEMON_API
    if not patch:
        return 200, {"ok": True}

    code, data = _daemon_http_post("/config", patch, timeout=HTTP_TIMEOUT)
    if code == 200:
        _LEGACY_DAEMON_API = False
        return 200, data or {"ok": True}

    if code == 404:
        # Backward compatibility with builds that expose /prompt and /params instead of /config
        _LEGACY_DAEMON_API = True
        if "prompt" in patch and patch["prompt"]:
            pcode, pdata = _daemon_http_post("/prompt", {"text": patch["prompt"]}, timeout=HTTP_TIMEOUT)
            if pcode not in (200, 0):
                return pcode, pdata or {"ok": False, "error": f"daemon /prompt returned HTTP {pcode}"}
        params_payload: dict[str, Any] = {}
        if "role" in patch:
            params_payload["role"] = _ROLE_TO_DAEMON.get(int(patch["role"]), 0)
        if "role_strength" in patch:
            params_payload["cfg_role"] = patch["role_strength"]
        if "audio_follow" in patch:
            params_payload["cfg_audio"] = patch["audio_follow"]
        if "style_strength" in patch:
            params_payload["cfg_style"] = patch["style_strength"]
        if "temperature" in patch:
            params_payload["temperature"] = patch["temperature"]
        if "mirror" in patch:
            params_payload["mirror"] = patch["mirror"]
        if params_payload:
            rcode, rdata = _daemon_http_post("/params", params_payload, timeout=HTTP_TIMEOUT)
            if rcode != 200:
                return rcode or 502, rdata or {"ok": False, "error": "daemon /params request failed"}
        return 200, {"ok": True, "compat": "legacy_params"}

    if code == 0:
        return 0, {"ok": False, "error": "daemon not reachable"}
    return code, data or {"ok": False, "error": f"daemon returned HTTP {code}"}


def ensure_started(
    prompt: str | None = None,
    role: int | None = None,
    wait_timeout: float | None = None,
) -> dict[str, Any]:
    """Ensure the HypnoJam daemon is running (reusing external or spawning managed on Apple Silicon)."""
    global _MANAGED_PROC, _MANAGED_PID, _MANAGED_LOG_FH, _LAST_ERROR, _CONFIG_PENDING

    patch: dict[str, Any] = {}
    if prompt is not None:
        patch["prompt"] = _parse_prompt(prompt)
    if role is not None:
        patch["role"] = _parse_role(role)

    with _LOCK:
        _CONFIG.update(patch)
        active_prompt = str(_CONFIG["prompt"])
        active_role = int(_CONFIG["role"])

    # 1. Reuse already-running daemon if reachable (managed=False if external)
    existing = _probe_daemon(timeout=0.8)
    if existing is not None:
        with _LOCK:
            pending = _CONFIG_PENDING
        if patch and not pending:
            _forward_config_to_daemon(patch)
        # With settings still waiting, get_status sends the whole saved
        # configuration (which includes this patch) once the daemon is ready.
        return get_status()

    # 2. Check platform + binary + weights before attempting spawn
    apple_silicon = is_apple_silicon()
    backend = preferred_backend()
    platform_ok = apple_silicon or (backend == "ggml")
    binary = find_daemon_binary()
    weights_dir = find_weights_dir()
    if not (platform_ok and binary and weights_dir):
        return get_status()

    base_url = daemon_base_url()
    port = _effective_port(base_url)
    daemon_role = _ROLE_TO_DAEMON.get(active_role, 1)

    cmd = [
        binary,
        "--port", str(port),
        "--prompt", active_prompt,
        "--role", str(daemon_role),
    ]
    wpath = Path(weights_dir)
    if "ggml" in Path(binary).name.lower():
        cmd.extend(["--weights", str(wpath), "--backend", compute_backend()])
    else:
        if (wpath / "models" / "mrt3_base").is_dir():
            cmd.extend(["--model-dir", str(wpath / "models" / "mrt3_base")])
        if (wpath / "resources").is_dir():
            cmd.extend(["--resources-dir", str(wpath / "resources")])

    with _LOCK:
        # Double-check inside lock so concurrent callers do not double-spawn
        if _is_managed_alive_locked():
            proc = _MANAGED_PROC
        else:
            _LAST_ERROR = ""
            log_fh, _ = _open_daemon_log()
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=log_fh,
                    stderr=log_fh,
                    start_new_session=True,
                    **tools.no_window_kwargs(),
                )
            except (OSError, ValueError) as exc:        # ValueError: an argument Popen can not pass on
                _close_daemon_log(log_fh)
                _LAST_ERROR = f"Failed to launch hypnomix-mrt3d: {exc}"
                return get_status()
            _MANAGED_PROC = proc
            _MANAGED_PID = proc.pid
            _MANAGED_LOG_FH = log_fh
            # Only the prompt and role travel on the command line: any other
            # saved setting is sent as soon as the daemon answers.
            if any(
                _CONFIG.get(k) != DEFAULT_CONFIG.get(k)
                for k in DEFAULT_CONFIG
                if k not in ("prompt", "role")
            ):
                _CONFIG_PENDING = True

    # 3. Wait briefly for readiness without blocking indefinitely
    limit = START_WAIT_TIMEOUT
    if wait_timeout is not None:
        try:
            limit = float(wait_timeout)
        except (TypeError, ValueError, OverflowError):
            limit = START_WAIT_TIMEOUT
        # NaN or infinity would spin forever; never wait longer than a cold start needs.
        if not math.isfinite(limit):
            limit = START_WAIT_TIMEOUT
        limit = max(0.0, min(limit, max(START_WAIT_TIMEOUT, 600.0)))
    deadline = time.monotonic() + limit
    while True:
        if proc is not None and proc.poll() is not None:
            rc = proc.returncode
            with _LOCK:
                _is_managed_alive_locked()
                _LAST_ERROR = f"hypnomix-mrt3d exited early with status {rc}"
            break
        st = _probe_daemon(timeout=0.4)
        if st is not None:
            st_name = str(st.get("state") or "running").lower()
            if st_name == "running" or time.monotonic() >= deadline:
                break
        if time.monotonic() >= deadline:
            break
        time.sleep(min(POLL_INTERVAL, max(0.01, deadline - time.monotonic())))

    return get_status()


def stop_daemon() -> dict[str, Any]:
    """Stop the Studio-managed daemon process cleanly (never kills external user daemons)."""
    with _LOCK:
        was_managed = _is_managed_alive_locked()

    if not was_managed:
        st = get_status()
        note = (
            "HypnoJam daemon was started externally; Studio left it running."
            if st["running"]
            else "HypnoJam daemon is already stopped."
        )
        return {**st, "stopped": False, "note": note}

    stopped = shutdown()
    st = get_status()
    return {**st, "stopped": bool(stopped), "note": "Stopped Studio-managed HypnoJam daemon."}


def apply_config(body: Any) -> tuple[int, dict[str, Any]]:
    """Validate conditioning config and forward to hypnomix-mrt3d `/config`."""
    try:
        patch = _validate_config_patch(body)
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}

    global _CONFIG_PENDING
    with _LOCK:
        _CONFIG.update(patch)
        current_cfg = dict(_CONFIG)
        # Settings saved earlier while HypnoJam was stopped go along with this change.
        to_send = dict(current_cfg) if (_CONFIG_PENDING and patch) else patch

    code, resp = _forward_config_to_daemon(to_send)
    if code == 200:
        if to_send is not patch:
            with _LOCK:
                _CONFIG_PENDING = False
        return 200, {
            "ok": True,
            "applied": True,
            "running": True,
            "config": current_cfg,
            "daemon_response": resp,
        }
    if code == 0:
        if patch:
            _mark_config_pending()
        return 200, {
            "ok": True,
            "applied": False,
            "running": False,
            "config": current_cfg,
            "note": "Configuration saved; it will apply automatically when HypnoJam starts.",
        }
    return (400 if code == 400 else 502), {
        "ok": False,
        "error": str(resp.get("error") or f"daemon config update failed (HTTP {code})"),
        "config": current_cfg,
    }


def reset_context() -> tuple[int, dict[str, Any]]:
    """Reset live accompaniment groove context on hypnomix-mrt3d."""
    code, resp = _daemon_http_post("/reset", {}, timeout=HTTP_TIMEOUT)
    if code == 200:
        return 200, {"ok": True, "reset": True, "running": True, "daemon_response": resp}
    if code == 404:
        # Fallback for legacy daemon builds without /reset: briefly pause/unpause
        _daemon_http_post("/params", {"paused": 1}, timeout=HTTP_TIMEOUT)
        rcode, rdata = _daemon_http_post("/params", {"paused": 0}, timeout=HTTP_TIMEOUT)
        if rcode == 200:
            return 200, {"ok": True, "reset": True, "running": True, "compat": "pause_resume", "daemon_response": rdata}
    if code == 0:
        return 200, {
            "ok": True,
            "reset": True,
            "running": False,
            "note": "HypnoJam daemon is not running; local groove state reset.",
        }
    return 502, {"ok": False, "error": str((resp or {}).get("error") or f"reset failed (HTTP {code})")}


# ---------------------------------------------------------------------------
# Engine MCP Bridge & 1-Click Zero-Feedback DAW Jam & Record Setup
# ---------------------------------------------------------------------------

def _resolve_engine(engine: Any = None) -> Any:
    if engine is not None:
        return engine
    try:
        from hypnomix.app import daw as DW
        return getattr(DW, "ENGINE", None)
    except Exception:
        return None


def _engine_connected(engine: Any) -> bool:
    if engine is None:
        return False
    conn = getattr(engine, "connected", None)
    if callable(conn):
        try:
            return bool(conn())
        except Exception:
            return False
    return bool(conn)


def _unwrap_mcp_result(res: Any, tool_name: str) -> dict[str, Any]:
    if isinstance(res, tuple) and len(res) == 2:
        raw = res[1]
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode("utf-8", errors="replace")
        if isinstance(raw, str):
            try:
                res = json.loads(raw or "{}")
            except ValueError:
                # A reply that is not JSON is a failed call, not a crash.
                raise RuntimeError(f"Tool {tool_name} returned a reply that could not be read: {raw[:200]}") from None
        elif isinstance(raw, dict):
            res = raw
    if isinstance(res, dict) and "result" in res and isinstance(res["result"], dict):
        res = res["result"]
    if not isinstance(res, dict):
        return {"value": res}
    if res.get("isError"):
        txt = ""
        for item in res.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                txt += str(item.get("text") or "")
        raise RuntimeError(f"Tool {tool_name} failed: {txt or res}")
    if "structuredContent" in res and res["structuredContent"] is not None:
        sc = res["structuredContent"]
        return sc if isinstance(sc, dict) else {"value": sc}
    for item in res.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            txt = str(item.get("text") or "")
            try:
                parsed = json.loads(txt)
                return parsed if isinstance(parsed, dict) else {"value": parsed}
            except ValueError:
                return {"text": txt}
    return res


def _engine_mcp_call(
    engine: Any,
    name: str,
    arguments: dict[str, Any] | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    params = {"name": name, "arguments": arguments or {}}
    if timeout is not None:
        try:
            raw = engine.call("tools/call", params, timeout=timeout)
        except TypeError:
            raw = engine.call("tools/call", params)
    else:
        raw = engine.call("tools/call", params)
    return _unwrap_mcp_result(raw, name)


def _fetch_engine_tracks(engine: Any) -> list[dict[str, Any]]:
    data = _engine_mcp_call(engine, "tracks_list", {"includeHidden": False})
    tracks = data.get("tracks")
    return tracks if isinstance(tracks, list) else []


def list_tracks(engine: Any = None) -> dict[str, Any]:
    """List open Studio tracks via engine MCP when connected, else empty list."""
    eng = _resolve_engine(engine)
    if not _engine_connected(eng):
        return {"ok": True, "connected": False, "tracks": []}
    try:
        tracks = _fetch_engine_tracks(eng)
    except Exception as exc:
        return {"ok": True, "connected": False, "tracks": [], "error": str(exc)}
    simple = [
        {
            "id": str(t["id"]),
            "name": str(t.get("name") or ""),
            "type": str(t.get("type") or ""),
        }
        for t in tracks
        if isinstance(t, dict) and "id" in t and t.get("name") != "Master"
    ]
    return {"ok": True, "connected": True, "tracks": simple}


def _find_hypnojam_plugin(engine: Any) -> dict[str, Any] | None:
    res = _engine_mcp_call(engine, "plugin_list_available", {"search": "HypnoJam"})
    plugs = res.get("plugins") or []
    if not plugs:
        try:
            _engine_mcp_call(engine, "plugin_rescan", {"force": False, "timeoutSec": 45}, timeout=60.0)
        except Exception:
            pass
        res = _engine_mcp_call(engine, "plugin_list_available", {"search": "HypnoJam"})
        plugs = res.get("plugins") or []
    if not plugs:
        return None
    for pref in ("CLAP", "AudioUnit", "AU", "VST3"):
        for plug in plugs:
            if pref.lower() in str(plug.get("type") or "").lower():
                return plug
    return plugs[0]


def _extract_created_id(resp: dict[str, Any], engine: Any, fallback_name: str) -> str:
    created = resp.get("buses") or resp.get("tracks") or resp.get("created") or []
    if isinstance(created, list) and created and isinstance(created[0], dict) and created[0].get("id") is not None:
        return str(created[0]["id"])
    if resp.get("id") is not None:
        return str(resp["id"])
    tracks = _fetch_engine_tracks(engine)
    matches = [t for t in tracks if t.get("name") == fallback_name]
    if not matches:
        raise RuntimeError(f"Could not find newly created route '{fallback_name}'")
    return str(matches[-1]["id"])


def run_setup(body: Any, engine: Any = None) -> tuple[int, dict[str, Any]]:
    """1-Click Zero-Feedback DAW Jam & Record Setup inside HypnoDAW."""
    if body is None:
        body = {}
    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}

    try:
        cfg_patch = _validate_config_patch(body)
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}

    source_track = str(body.get("source_track") or "all_music").strip() or "all_music"
    silent_guide = bool(body.get("silent_guide", False))
    if "arm_record" in body:
        arm_record = bool(body.get("arm_record"))
    elif "record_jam" in body:
        arm_record = bool(body.get("record_jam"))
    else:
        arm_record = True
    auto_start = bool(body.get("auto_start", True))

    with _LOCK:
        _CONFIG.update(cfg_patch)
        active_prompt = str(_CONFIG["prompt"])
        active_role = int(_CONFIG["role"])

    # Auto-start local daemon if available. Without an engine the tracks would stay silent: say so, and leave the song alone.
    if auto_start:
        daemon_st = ensure_started(prompt=active_prompt, role=active_role)
        if not daemon_st.get("available") and _engine_connected(_resolve_engine(engine)):
            return 409, {"ok": False, "connected": True, "daemon": daemon_st,
                         "error": f"{daemon_st.get('reason') or 'HypnoJam can not play here.'} Nothing was added to your song."}
    else:
        daemon_st = get_status()

    if cfg_patch:
        if daemon_st.get("running"):
            _forward_config_to_daemon(cfg_patch)
        else:
            _mark_config_pending()

    eng = _resolve_engine(engine)
    if not _engine_connected(eng):
        steps = [
            "Studio engine is offline (Demo mode): previewing zero-feedback HypnoJam routing locally.",
            "Prepared 'HypnoJam AI' stereo bus (HypnoJam plugin: Input=Sidechain, Dry=0%, Wet=100%).",
        ]
        if source_track in ("new", "guide"):
            tname = "HypnoJam Guide" if silent_guide else "Jam Input"
            send_kind = "pre-fader (muted at Master)" if silent_guide else "post-fader at 0 dB"
            steps.insert(1, f"Prepared stereo '{tname}' track feeding 'HypnoJam AI' {send_kind}.")
        else:
            send_kind = "pre-fader (Silent Guide muted at Master)" if silent_guide else "post-fader"
            steps.insert(1, f"Routed music tracks to 'HypnoJam AI' {send_kind} (excluding Master, AI bus, and Rec track).")
        if arm_record:
            steps.append("Prepared armed 'HypnoJam Rec' track recording from 'HypnoJam AI' (monitoring=disk).")
        return 200, {
            "ok": True,
            "connected": False,
            "demo": True,
            "source_track": source_track,
            "silent_guide": silent_guide,
            "arm_record": arm_record,
            "ai_bus_id": "hypnojam_ai",
            "rec_track_id": "hypnojam_rec" if arm_record else None,
            "source_ids": [],
            "plugin_inserted": False,
            "sends_added": 0,
            "armed": arm_record,
            "daemon": daemon_st,
            "steps": steps,
            "note": "HypnoDAW engine is not connected; created local Demo routing.",
        }

    # Live connected engine: perform zero-feedback MCP setup
    steps: list[str] = []
    try:
        tracks = _fetch_engine_tracks(eng)
        by_name = {str(t.get("name") or ""): t for t in tracks if isinstance(t, dict)}
        by_id = {str(t["id"]): t for t in tracks if isinstance(t, dict) and "id" in t}

        # 1. Resolve source track(s) that feed HypnoJam (strictly zero feedback)
        source_ids: list[str] = []
        if source_track in ("new", "guide"):
            want_name = "HypnoJam Guide" if (silent_guide or source_track == "guide") else "Jam Input"
            if want_name in by_name:
                src_id = str(by_name[want_name]["id"])
                steps.append(f"Reused existing '{want_name}' track (id {src_id})")
            else:
                created = _engine_mcp_call(
                    eng,
                    "tracks_add",
                    {"type": "audio", "count": 1, "name": want_name, "inputChannels": 2, "outputChannels": 2},
                )
                src_id = _extract_created_id(created, eng, want_name)
                try:
                    _engine_mcp_call(eng, "track_set_monitoring", {"track_id": src_id, "mode": "in"})
                except Exception:
                    pass
                steps.append(f"Created stereo audio track '{want_name}' (id {src_id})")
            source_ids = [src_id]
        elif source_track == "all_music":
            for tr in tracks:
                if not isinstance(tr, dict) or tr.get("id") is None:
                    continue  # a malformed track entry must not abort the whole setup
                nm = str(tr.get("name") or "")
                tp = str(tr.get("type") or "")
                if nm in ("Master", "HypnoJam AI", "HypnoJam Rec"):
                    continue
                if tp in ("audio_track", "midi_track", "audio", "midi"):
                    source_ids.append(str(tr["id"]))
            if not source_ids:
                # Session has no music tracks yet: create 'Jam Input' so there is a live feed
                created = _engine_mcp_call(
                    eng,
                    "tracks_add",
                    {"type": "audio", "count": 1, "name": "Jam Input", "inputChannels": 2, "outputChannels": 2},
                )
                src_id = _extract_created_id(created, eng, "Jam Input")
                try:
                    _engine_mcp_call(eng, "track_set_monitoring", {"track_id": src_id, "mode": "in"})
                except Exception:
                    pass
                source_ids = [src_id]
                steps.append(f"No music tracks found; created 'Jam Input' track (id {src_id})")
            else:
                steps.append(f"Selected {len(source_ids)} music track(s) to feed HypnoJam")
        else:
            if source_track not in by_id:
                return 404, {"ok": False, "error": f"Source track id '{source_track}' not found in session."}
            target_name = str(by_id[source_track].get("name") or "")
            if target_name in ("Master", "HypnoJam AI", "HypnoJam Rec"):
                return 400, {
                    "ok": False,
                    "error": f"Cannot feed HypnoJam from '{target_name}' (would create an audio feedback loop).",
                }
            source_ids = [source_track]
            steps.append(f"Using source track '{target_name}' (id {source_track})")

        # 2. Create or reuse 'HypnoJam AI' stereo aux bus
        tracks = _fetch_engine_tracks(eng)
        by_name = {str(t.get("name") or ""): t for t in tracks if isinstance(t, dict)}
        if "HypnoJam AI" in by_name:
            ai_bus_id = str(by_name["HypnoJam AI"]["id"])
            steps.append(f"Reused existing 'HypnoJam AI' bus (id {ai_bus_id})")
        else:
            created_bus = _engine_mcp_call(
                eng,
                "buses_add",
                {"type": "audio", "count": 1, "name": "HypnoJam AI", "inputChannels": 2, "outputChannels": 2},
            )
            ai_bus_id = _extract_created_id(created_bus, eng, "HypnoJam AI")
            steps.append(f"Created stereo aux bus 'HypnoJam AI' (id {ai_bus_id})")

        # 3. Ensure HypnoJam plugin is inserted on 'HypnoJam AI'
        bus_info = _engine_mcp_call(eng, "track_get_info", {"id": ai_bus_id})
        existing_plugs = bus_info.get("plugins") or []
        jam_plug_idx: int | None = None
        for idx, plug in enumerate(existing_plugs):
            if "hypnojam" in str(plug.get("name") or "").lower():
                jam_plug_idx = idx
                break

        plugin_inserted = jam_plug_idx is not None
        if jam_plug_idx is not None:
            steps.append(f"HypnoJam plugin already on 'HypnoJam AI' (slot {jam_plug_idx})")
        else:
            plug = _find_hypnojam_plugin(eng)
            if not plug:
                steps.append(
                    "Note: HypnoJam plugin not yet visible to the engine — click Rescan Plugins, then insert HypnoJam on 'HypnoJam AI'."
                )
            else:
                uid = plug.get("uniqueId") or plug.get("unique_id")
                ptype = plug.get("type")
                pid = plug.get("pluginId") or plug.get("id")
                if uid and ptype:
                    _engine_mcp_call(
                        eng,
                        "plugin_add_by_unique_id",
                        {"id": ai_bus_id, "uniqueId": uid, "type": ptype, "position": 0, "enabled": True},
                    )
                elif pid:
                    _engine_mcp_call(
                        eng,
                        "plugin_add_by_plugin_id",
                        {"id": ai_bus_id, "pluginId": pid, "position": 0, "enabled": True},
                    )
                jam_plug_idx = 0
                plugin_inserted = True
                steps.append(f"Inserted '{plug.get('name', 'HypnoJam')}' ({ptype or 'plugin'}) on 'HypnoJam AI'")

        # Configure HypnoJam plugin: Input Source=Sidechain (1.0), Dry=0.0, Wet=1.0, Role=active_role
        if jam_plug_idx is not None:
            param_pairs = (
                (PARAM_WET_MIX, 1.0),
                (PARAM_DRY_MIX, 0.0),
                (PARAM_INPUT_SOURCE, 1.0),
                (PARAM_ROLE, float(active_role)),
            )
            for pidx, val in param_pairs:
                try:
                    _engine_mcp_call(
                        eng,
                        "plugin_set_parameter_by_index_value",
                        {"id": ai_bus_id, "pluginIndex": jam_plug_idx, "parameterIndex": pidx, "value": val},
                    )
                except Exception:
                    pass
            steps.append("Configured HypnoJam plugin: Sidechain input, Dry=0%, Wet=100% (zero feedback)")

        # 4. Create or reuse 'HypnoJam Rec' track first so we never send from it
        rec_id: str | None = None
        if arm_record:
            tracks = _fetch_engine_tracks(eng)
            by_name = {str(t.get("name") or ""): t for t in tracks if isinstance(t, dict)}
            if "HypnoJam Rec" in by_name:
                rec_id = str(by_name["HypnoJam Rec"]["id"])
                steps.append(f"Reused existing 'HypnoJam Rec' track (id {rec_id})")
            else:
                created_rec = _engine_mcp_call(
                    eng,
                    "tracks_add",
                    {"type": "audio", "count": 1, "name": "HypnoJam Rec", "inputChannels": 2, "outputChannels": 2},
                )
                rec_id = _extract_created_id(created_rec, eng, "HypnoJam Rec")
                steps.append(f"Created stereo audio track 'HypnoJam Rec' (id {rec_id})")

        # 5. Add 0 dB sends from source track(s) -> 'HypnoJam AI' (pre-fader when silent_guide=True, strictly excluding AI bus & Rec)
        sends_added = 0
        silenced_guides = 0
        for sid in source_ids:
            if sid == ai_bus_id or (rec_id is not None and sid == rec_id):
                continue
            try:
                _engine_mcp_call(
                    eng,
                    "track_add_send",
                    {"id": sid, "targetId": ai_bus_id, "db": 0.0, "enabled": True, "postFader": not silent_guide},
                )
                sends_added += 1
            except Exception:
                pass
            if silent_guide:
                silenced = False
                for tool_name, tool_args in (
                    ("track_set_fader_db", {"id": sid, "db": -193.0}),
                    ("track_set_gain", {"id": sid, "db": -193.0}),
                    ("track_set_mute", {"id": sid, "value": True}),
                ):
                    try:
                        _engine_mcp_call(eng, tool_name, tool_args)
                        silenced = True
                        break
                    except Exception:
                        continue
                if silenced:
                    silenced_guides += 1
        if sends_added:
            if silent_guide:
                steps.append(
                    f"Routed {sends_added} pre-fader 0 dB Silent Guide send(s) -> 'HypnoJam AI' "
                    f"(silenced {silenced_guides} guide track(s) at Master so only HypnoJam is heard)"
                )
            else:
                steps.append(f"Routed {sends_added} post-fader 0 dB send(s) -> 'HypnoJam AI'")

        # 6. Wire 'HypnoJam AI' stereo output -> 'HypnoJam Rec' input, disk monitoring, arm record
        if arm_record and rec_id is not None:
            try:
                bus_io = _engine_mcp_call(eng, "track_get_io", {"track_id": ai_bus_id})
                out_ports = bus_io.get("output_ports") or bus_io.get("outputs") or []
                wired = 0
                for ch, port in enumerate(out_ports[:2]):
                    pname = port if isinstance(port, str) else (port.get("name") or port.get("port"))
                    if pname:
                        _engine_mcp_call(
                            eng,
                            "track_connect_input",
                            {"track_id": rec_id, "channel": ch, "port": pname, "exclusive": True},
                        )
                        wired += 1
                if wired:
                    steps.append(f"Wired 'HypnoJam AI' stereo output ({wired} ch) -> 'HypnoJam Rec' input")
            except Exception as exc:
                steps.append(f"Note: connect 'HypnoJam Rec' input from 'HypnoJam AI' manually ({exc})")

            try:
                _engine_mcp_call(eng, "track_set_monitoring", {"track_id": rec_id, "mode": "disk"})
            except Exception:
                pass

            try:
                _engine_mcp_call(eng, "track_set_rec_enable", {"id": rec_id, "value": True})
                steps.append("Armed 'HypnoJam Rec' for recording — press Record in HypnoDAW to capture the jam.")
            except Exception as exc:
                steps.append(f"Note: arm 'HypnoJam Rec' manually ({exc})")

        return 200, {
            "ok": True,
            "connected": True,
            "demo": False,
            "source_track": source_track,
            "silent_guide": silent_guide,
            "arm_record": arm_record,
            "ai_bus_id": ai_bus_id,
            "rec_track_id": rec_id,
            "source_ids": source_ids,
            "plugin_inserted": plugin_inserted,
            "sends_added": sends_added,
            "silenced_guides": silenced_guides,
            "armed": bool(arm_record and rec_id is not None),
            "daemon": daemon_st,
            "steps": steps,
        }
    except Exception as exc:
        return 500, {"ok": False, "connected": True, "error": str(exc), "steps": steps, "daemon": daemon_st}


_MRT_CLI_ROLES: dict[int, str] = {
    0: "all",
    1: "bass",
    2: "drums",
    3: "other",
    4: "bass+drums",
    5: "bass+other",
    6: "drums+other",
    7: "all",
}


def _unique_suffix() -> str:
    """Milliseconds plus a random part: two renders started in the same millisecond never share a file."""
    return f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}"


def _drop_partial(path: Path) -> None:
    """A render that failed or timed out leaves no half-written WAV behind."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def render_accompaniment(body: Any) -> tuple[int, dict[str, Any]]:
    """Render offline bar-aligned MRT3 accompaniment via `mrt-generate` (mrt.cpp v0.5.0).

    Non-destructive: reads `input_path` and writes a new stereo 48 kHz WAV into
    `<HYPNOMIX_HOME>/hypnojam-renders/`. Supports `silent_guide=True` so a muted
    chord/click/bass stem can steer HypnoJam's tempo and harmony cleanly.
    """
    if body is None or not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}

    raw_in = str(body.get("input_path") or "").strip()
    if not raw_in:
        return 400, {"ok": False, "error": "input_path is required"}
    in_path = _env_path(raw_in)
    if not in_path.is_file():
        return 404, {"ok": False, "error": f"input audio file not found: {raw_in}"}
    in_path = in_path.resolve()          # absolute: a relative name such as "-x.wav" is never read as an option

    try:
        cfg_patch = _validate_config_patch(body)
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}

    with _LOCK:
        merged = {**_CONFIG, **cfg_patch}

    role_id = int(merged["role"])
    cli_role = _MRT_CLI_ROLES.get(role_id, "drums")
    silent_guide = bool(body.get("silent_guide", False))

    prime_bars = 0
    if "prime_bars" in body and body["prime_bars"] is not None:
        pb = body["prime_bars"]
        if isinstance(pb, bool) or not isinstance(pb, int) or pb < 0 or pb > 16:
            return 400, {"ok": False, "error": "prime_bars must be an integer between 0 and 16"}
        prime_bars = pb

    prime_bpm: float | None = None
    if "prime_bpm" in body and body["prime_bpm"] is not None:
        bv = _safe_float_or_none(body["prime_bpm"])
        if bv is None or bv < 30.0 or bv > 300.0:
            return 400, {"ok": False, "error": "prime_bpm must be between 30 and 300"}
        prime_bpm = bv

    beats_per_bar = 4
    if "beats_per_bar" in body and body["beats_per_bar"] is not None:
        bpb = body["beats_per_bar"]
        if isinstance(bpb, bool) or not isinstance(bpb, int) or bpb < 1 or bpb > 16:
            return 400, {"ok": False, "error": "beats_per_bar must be an integer between 1 and 16"}
        beats_per_bar = bpb

    seed = 42
    if "seed" in body and body["seed"] is not None:
        sd = body["seed"]
        if isinstance(sd, bool) or not isinstance(sd, int) or sd < 0 or sd > 2**31 - 1:
            return 400, {"ok": False, "error": "seed must be a non-negative integer"}
        seed = sd

    mrt_bin = find_mrt_generate_binary()
    models = find_gguf_models()
    if not mrt_bin or models is None:
        offer = _engine_offer("ggml")
        hint = f" Install it from {offer}." if offer else ""
        return 409, {
            "ok": False,
            "error": f"HypnoJam offline engine (mrt-generate + MRT3 GGUF models) is not installed.{hint}",
        }

    model_gguf, codec_gguf = models
    out_dir = _hypnomix_home() / "hypnojam-renders"
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in in_path.stem)[:48] or "clip"
    safe_role = cli_role.replace("+", "_")
    out_path = out_dir / f"{safe_stem}_hypnojam_{safe_role}_{_unique_suffix()}.wav"

    comp = compute_backend()
    style_g = max(-1.0, min(4.0, float(merged["style_strength"])))
    audio_g = max(0.0, min(2.0, float(merged["audio_follow"])))
    role_g = max(-1.0, min(4.0, float(merged["role_strength"])))
    temp = float(merged["temperature"])

    cmd = [
        mrt_bin,
        "--wav", model_gguf, codec_gguf, str(in_path), str(out_path),
        "--backend", comp,
        "--role", cli_role,
        "--temperature", f"{temp:.3f}",
        "--guidance", f"{style_g:.2f},{audio_g:.2f},{role_g:.2f}",
        "--seed", str(seed),
    ]
    if prime_bars > 0:
        cmd.extend(["--prime-bars", str(prime_bars), "--beats-per-bar", str(beats_per_bar)])
        if prime_bpm is not None:
            cmd.extend(["--prime-bpm", f"{prime_bpm:.2f}"])

    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            stdin=subprocess.DEVNULL,
            **tools.no_window_kwargs(),
        )
    except subprocess.TimeoutExpired:
        _drop_partial(out_path)
        return 504, {"ok": False, "error": "HypnoJam offline render timed out."}
    except OSError as exc:
        _drop_partial(out_path)
        return 500, {"ok": False, "error": f"Failed to run mrt-generate: {exc}"}

    elapsed_s = round(time.monotonic() - t0, 3)
    if proc.returncode != 0 or not out_path.is_file():
        _drop_partial(out_path)
        tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        return 500, {
            "ok": False,
            "error": f"mrt-generate failed (exit {proc.returncode}): {tail or 'no output WAV produced'}",
            "elapsed_s": elapsed_s,
        }

    return 200, {
        "ok": True,
        "output_path": str(out_path),
        "input_path": str(in_path),
        "role": role_id,
        "role_cli": cli_role,
        "backend": "ggml",
        "compute_backend": comp,
        "silent_guide": silent_guide,
        "elapsed_s": elapsed_s,
    }


def generate_from_midi(body: Any) -> tuple[int, dict[str, Any]]:
    """Render offline Magenta RealTime 2 (MRT2) audio from MIDI notes, length, or continuation via `mrt-generate --generate`."""
    if body is None or not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}

    seconds = 8.0
    if "seconds" in body and body["seconds"] is not None:
        sv = _safe_float_or_none(body["seconds"])
        if sv is None or sv < 1.0 or sv > 120.0:
            return 400, {"ok": False, "error": "seconds must be between 1.0 and 120.0"}
        seconds = sv

    drums = str(body.get("drums") or "auto").strip().lower()
    if drums not in ("auto", "on", "off"):
        return 400, {"ok": False, "error": "drums must be 'auto', 'on', or 'off'"}

    notes_only = bool(body.get("notes_only", False))
    note_onsets = bool(body.get("note_onsets", False))

    temp = 1.3
    if "temperature" in body and body["temperature"] is not None:
        tv = _safe_float_or_none(body["temperature"])
        if tv is None or tv < 0.05 or tv > 2.0:
            return 400, {"ok": False, "error": "temperature must be between 0.05 and 2.0"}
        temp = tv

    style_g = 3.0
    if "style_guidance" in body and body["style_guidance"] is not None:
        sg = _safe_float_or_none(body["style_guidance"])
        if sg is None or sg < -1.0 or sg > 7.0:
            return 400, {"ok": False, "error": "style_guidance must be between -1.0 and 7.0"}
        style_g = sg

    note_g = 1.0
    if "note_guidance" in body and body["note_guidance"] is not None:
        ng = _safe_float_or_none(body["note_guidance"])
        if ng is None or ng < -1.0 or ng > 7.0:
            return 400, {"ok": False, "error": "note_guidance must be between -1.0 and 7.0"}
        note_g = ng

    drum_g = 1.0
    if "drum_guidance" in body and body["drum_guidance"] is not None:
        dg = _safe_float_or_none(body["drum_guidance"])
        if dg is None or dg < -1.0 or dg > 7.0:
            return 400, {"ok": False, "error": "drum_guidance must be between -1.0 and 7.0"}
        drum_g = dg

    seed = 42
    if "seed" in body and body["seed"] is not None:
        sd = body["seed"]
        if isinstance(sd, bool) or not isinstance(sd, int) or sd < 0 or sd > 2**31 - 1:
            return 400, {"ok": False, "error": "seed must be a non-negative integer"}
        seed = sd

    continue_path: Path | None = None
    raw_cont = str(body.get("continue_path") or "").strip()
    if raw_cont:
        continue_path = _env_path(raw_cont)
        if not continue_path.is_file():
            return 404, {"ok": False, "error": f"continue audio file not found: {raw_cont}"}
        continue_path = continue_path.resolve()

    notes_lines: list[str] = []
    raw_notes = body.get("notes")
    if raw_notes is not None:
        if not isinstance(raw_notes, list) or len(raw_notes) > 4096:
            return 400, {"ok": False, "error": "notes must be a list of up to 4096 note objects"}
        for idx, item in enumerate(raw_notes):
            if not isinstance(item, dict):
                return 400, {"ok": False, "error": f"notes[{idx}] must be an object with start, duration, pitch"}
            st = _safe_float_or_none(item.get("start"))
            dur = _safe_float_or_none(item.get("duration"))
            pitch = item.get("pitch")
            if st is None or st < 0.0 or st > 3600.0:
                return 400, {"ok": False, "error": f"notes[{idx}].start must be between 0 and 3600 seconds"}
            if dur is None or dur <= 0.0 or dur > 3600.0:
                return 400, {"ok": False, "error": f"notes[{idx}].duration must be > 0 and at most 3600 seconds"}
            if isinstance(pitch, bool) or not isinstance(pitch, int) or pitch < 0 or pitch > 127:
                return 400, {"ok": False, "error": f"notes[{idx}].pitch must be an integer 0..127"}
            notes_lines.append(f"{st:.4f} {dur:.4f} {pitch}")

    mrt_bin = find_mrt_generate_binary()
    mrt2 = find_mrt2_model()
    if not mrt_bin or mrt2 is None:
        return 409, {
            "ok": False,
            "error": (
                "MRT2 MIDI-to-audio requires mrt-generate (mrt.cpp v0.5.0) and an MRT2 GGUF checkpoint "
                "(magenta-realtime-2-base-Q8_0.gguf or small-Q8_0.gguf) in ~/.hypnomix/models/mrt3/."
            ),
        }

    mrt2_gguf, codec_gguf = mrt2
    out_dir = _hypnomix_home() / "hypnojam-renders"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = _unique_suffix()
    out_path = out_dir / f"mrt2_generate_{ts}.wav"
    notes_tmp: Path | None = None

    comp = compute_backend()
    cmd = [
        mrt_bin,
        "--generate", mrt2_gguf, codec_gguf, str(out_path),
        "--seconds", f"{seconds:.2f}",
        "--backend", comp,
        "--temperature", f"{temp:.3f}",
        "--guidance", f"{style_g:.2f},{note_g:.2f},{drum_g:.2f}",
        "--seed", str(seed),
    ]
    if drums in ("on", "off"):
        cmd.extend(["--drums", drums])
    if notes_only:
        cmd.append("--notes-only")
    if note_onsets:
        cmd.append("--note-onsets")
    if continue_path is not None:
        cmd.extend(["--continue", str(continue_path)])

    t0 = time.monotonic()
    try:
        if notes_lines:
            notes_tmp = out_dir / f".mrt2_notes_{ts}.txt"
            notes_tmp.write_text("\n".join(notes_lines) + "\n", encoding="utf-8")
            cmd.extend(["--notes", str(notes_tmp)])
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            stdin=subprocess.DEVNULL,
            **tools.no_window_kwargs(),
        )
    except subprocess.TimeoutExpired:
        _drop_partial(out_path)
        return 504, {"ok": False, "error": "HypnoJam MRT2 MIDI render timed out."}
    except OSError as exc:
        _drop_partial(out_path)
        return 500, {"ok": False, "error": f"Failed to run mrt-generate --generate: {exc}"}
    finally:
        if notes_tmp is not None:
            try:
                notes_tmp.unlink(missing_ok=True)
            except OSError:
                pass

    elapsed_s = round(time.monotonic() - t0, 3)
    if proc.returncode != 0 or not out_path.is_file():
        _drop_partial(out_path)
        tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        return 500, {
            "ok": False,
            "error": f"mrt-generate --generate failed (exit {proc.returncode}): {tail or 'no output WAV produced'}",
            "elapsed_s": elapsed_s,
        }

    return 200, {
        "ok": True,
        "output_path": str(out_path),
        "seconds": seconds,
        "drums": drums,
        "note_count": len(notes_lines),
        "backend": "ggml",
        "compute_backend": comp,
        "elapsed_s": elapsed_s,
    }


# ---------------------------------------------------------------------------
# Studio HTTP Route Dispatchers
# ---------------------------------------------------------------------------

def handle_get(
    path: str,
    query: dict[str, Any] | None = None,
    engine: Any = None,
    *,
    base_dir: str | Path | None = None,
) -> tuple[int, dict[str, Any]] | None:
    """Dispatch GET /api/daw/hypnojam/* routes. ``base_dir`` is for Python callers only."""
    if not path.startswith("/api/daw/hypnojam"):
        return None
    if path == "/api/daw/hypnojam/status":
        from hypnomix.store.human_profile import _q_param

        return 200, get_status(
            artist_id=_q_param(query, "artist_id", "default"),
            project_id=_q_param(query, "project_id", "default"),
            base_dir=base_dir,
        )
    if path == "/api/daw/hypnojam/tracks":
        return 200, list_tracks(engine=engine)
    return 404, {"ok": False, "error": "not found"}


def handle_post(
    path: str,
    body: Any,
    engine: Any = None,
    *,
    base_dir: str | Path | None = None,
) -> tuple[int, dict[str, Any]] | None:
    """Dispatch POST /api/daw/hypnojam/* routes.

    ``base_dir`` is for Python callers only. The storage folder is never read from ``body``.
    """
    if not path.startswith("/api/daw/hypnojam"):
        return None
    if body is None:
        body = {}
    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}

    if path == "/api/daw/hypnojam/start":
        try:
            prompt = _parse_prompt(body["prompt"]) if "prompt" in body and body["prompt"] is not None else None
            role = _parse_role(body["role"]) if "role" in body and body["role"] is not None else None
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, ensure_started(prompt=prompt, role=role)

    if path == "/api/daw/hypnojam/stop":
        return 200, stop_daemon()

    if path == "/api/daw/hypnojam/config":
        return apply_config(body)

    if path == "/api/daw/hypnojam/reset":
        return reset_context()

    if path == "/api/daw/hypnojam/setup":
        return run_setup(body, engine=engine)

    if path == "/api/daw/hypnojam/render":
        return render_accompaniment(body)

    if path == "/api/daw/hypnojam/generate":
        return generate_from_midi(body)

    if path == "/api/daw/hypnojam/human-feel-sync":
        artist_id = str(body.get("artist_id") or "default")
        project_id = str(body.get("project_id") or "default")
        role_id = int(_CONFIG.get("role", DEFAULT_CONFIG["role"]))
        role_entry = next((r for r in ROLE_CATALOG if r["id"] == role_id), ROLE_CATALOG[2])
        hf = apply_human_profile_guidance(
            artist_id=artist_id,
            project_id=project_id,
            role_slug=str(body.get("role_slug") or role_entry["slug"]),
            base_dir=base_dir,
        )
        code, cfg_res = apply_config(hf["recommended_config"])
        return code, {
            **cfg_res,
            "human_feel": hf,
        }

    return 404, {"ok": False, "error": "not found"}
