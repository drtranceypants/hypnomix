"""HypnoDAW · Local AI Voice Conversion Sidecar Adapter.

Cross-platform adapter supporting local open-source vocal timbre conversion:
  1. Seed-VC (zero-shot voice conversion using a short reference vocal clip)
  2. RVC v2 (Retrieval-based Voice Conversion using a trained .pth voice model)

Human-First Vocal Integrity:
  - ``keep_human_vibrato`` (0.0-1.0, default 0.90): how closely the converted voice
    follows the singer's own pitch contour, vibrato and scoops.
  - ``keep_human_breath`` (0.0-1.0, default 0.85): how strongly inhales, unvoiced
    consonants and phrasing are protected from the new timbre.
  - A request that leaves either one out gets it from the song's Human Feel profile
    (Keep Vibrato / Keep Breath). A value in the request always wins.
  - Each plan's ``param_support`` says which backend flag carries a setting, and which
    settings are only advisory because that backend has no control for them.
  - Strictly non-destructive: every run renders a brand-new take file. No existing file
    is ever overwritten: not the human vocal, the reference, the model or an older take.
  - Honest dependency detection: NEVER installs or downloads silently, and never claims
    availability when the runtime or the weights are absent.
"""
from __future__ import annotations

import functools
import importlib.util
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import uuid
from pathlib import Path
from typing import Any

from hypnomix.core import tools

DEFAULT_KEEP_HUMAN_VIBRATO = 0.90
DEFAULT_KEEP_HUMAN_BREATH = 0.85
# Used when Keep Vibrato or Keep Breath is switched off in the Human Feel profile. Not lower:
# under 0.50 Seed-VC re-tunes the whole vocal (--auto-f0-adjust), which can move it out of the song's key.
RELAXED_HUMAN_NUANCE = 0.50
SUPPORTED_BACKENDS = ("seed_vc", "rvc_v2")
CONVERT_TIMEOUT_S = 1800   # a full-length lead vocal on a CPU takes many minutes

_WEIGHT_SUFFIXES = (".pth", ".pt", ".ckpt", ".safetensors", ".bin")
_NEVER_OVERWRITES = "voice conversion never overwrites"


def _env_path(raw: str) -> Path:
    p = Path(raw)
    try:
        return p.expanduser()
    except RuntimeError:
        return p


def _hypnomix_home(base_dir: str | Path | None = None) -> Path:
    if base_dir is not None:
        return Path(base_dir)
    env_home = os.environ.get("HYPNOMIX_HOME", "").strip()
    if env_home:
        return _env_path(env_home)
    return Path.home() / ".hypnomix"


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _engine_python(*folders: Path) -> str:
    """The Python a voice engine runs with: the ``.venv`` in its own folder, else the one this app runs on.

    The installed app has a sealed Python of its own that nobody can add packages to, so an engine
    a user sets up always lives in an environment beside its files."""
    for folder in folders:
        for name in (".venv", "venv"):
            for exe in (("bin", "python"), ("Scripts", "python.exe")):
                cand = folder.joinpath(name, *exe)
                try:
                    if cand.is_file():
                        return str(cand)
                except OSError:
                    continue
    return sys.executable


def _python_env(python: str) -> dict[str, str]:
    """The environment to start ``python`` in: another Python must not look into this app's own packages."""
    env = {**os.environ, "PYTHONUTF8": "1"}
    if python != sys.executable:
        for name in ("PYTHONHOME", "PYTHONPATH"):
            env.pop(name, None)
    return env


def _modules_in(python: str, names: tuple[str, ...]) -> set[str]:
    """Which of these packages that Python can find. It only looks: nothing is imported or installed."""
    if python == sys.executable:
        return {n for n in names if _has_module(n)}
    code = "import importlib.util as u, sys; print(*[n for n in sys.argv[1:] if u.find_spec(n)])"
    try:
        r = subprocess.run([python, "-c", code, *names], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=30, stdin=subprocess.DEVNULL, env=_python_env(python), **tools.no_window_kwargs())
    except (OSError, subprocess.SubprocessError):
        return set()
    return set(r.stdout.split()) if r.returncode == 0 else set()


@functools.lru_cache(maxsize=1)
def _has_nvidia_gpu() -> bool:
    """Asked once per app run: nvidia-smi can take seconds and the GPU does not change."""
    if sys.platform == "darwin":
        return False
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        return False
    try:
        res = subprocess.run(
            [nvsmi, "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            stdin=subprocess.DEVNULL,
            **tools.no_window_kwargs(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return res.returncode == 0 and bool((res.stdout or "").strip())


def _platform_info() -> dict[str, Any]:
    os_name = sys.platform
    arch = platform.machine().lower()
    apple_silicon = os_name == "darwin" and arch in ("arm64", "aarch64")
    has_nvidia = _has_nvidia_gpu()
    return {
        "os": os_name,
        "arch": arch,
        "apple_silicon": apple_silicon,
        "has_cuda_gpu": has_nvidia,
        "accelerator": "mps" if apple_silicon else "cuda" if has_nvidia else "cpu",
    }


def _find_seed_vc(home: Path) -> tuple[Path | None, bool]:
    """(folder holding Seed-VC's ``inference.py``, whether model weights are there too)."""
    candidates: list[Path] = []
    env_dir = os.environ.get("HYPNOMIX_SEED_VC_DIR", "").strip()
    if env_dir:
        candidates.append(_env_path(env_dir))
    candidates.extend([
        home / "models" / "seed-vc",
        home / "models" / "seed_vc",
    ])
    for name in ("seed_vc", "seedvc"):
        spec = importlib.util.find_spec(name) if _has_module(name) else None
        candidates.extend(Path(loc) for loc in (spec and spec.submodule_search_locations) or [])

    first: Path | None = None
    for cand in candidates:
        try:
            if not (cand / "inference.py").is_file():
                continue
            if _has_weights(cand):
                return cand, True
        except OSError:
            continue
        first = first or cand
    return first, False


def _has_weights(folder: Path) -> bool:
    """A non-empty checkpoint in the folder itself or anywhere below ``checkpoints/``."""
    for p in (*folder.glob("*"), *(folder / "checkpoints").rglob("*")):
        if p.suffix.lower() in _WEIGHT_SUFFIXES and p.is_file() and p.stat().st_size > 0:
            return True
    return False


def _find_rvc_v2_dir(home: Path) -> tuple[Path | None, list[str]]:
    """(folder holding ``.pth`` voice models, their names)."""
    candidates: list[Path] = []
    env_dir = os.environ.get("HYPNOMIX_RVC_V2_DIR", "").strip()
    if env_dir:
        candidates.append(_env_path(env_dir))
    candidates.extend([
        home / "models" / "rvc-v2",
        home / "models" / "rvc_v2",
        home / "models" / "rvc",
    ])
    for cand in candidates:
        try:
            if cand.is_dir():
                models = sorted(p.name for p in cand.rglob("*.pth") if p.is_file())[:50]
                if models:
                    return cand, models
        except OSError:
            continue
    return None, []


def _profile_nuance_defaults(
    artist_id: Any = None,
    project_id: Any = None,
    base_dir: str | Path | None = None,
) -> dict[str, float]:
    """Vibrato and breath amounts for a request that names none, from the song's Human Feel profile."""
    from hypnomix.store.human_profile import get_profile

    profile = get_profile(str(artist_id or "default"), str(project_id or "default"), base_dir=base_dir)
    return {
        "keep_human_vibrato": DEFAULT_KEEP_HUMAN_VIBRATO if profile.keep_vibrato else RELAXED_HUMAN_NUANCE,
        "keep_human_breath": DEFAULT_KEEP_HUMAN_BREATH if profile.keep_breath else RELAXED_HUMAN_NUANCE,
    }


def _venv_step(what: str) -> str:
    pip = ".venv\\Scripts\\pip" if sys.platform == "win32" else ".venv/bin/pip"
    return f"Make a Python environment called .venv inside that folder (python -m venv .venv) and install {what} with {pip}."


def detect_voice_convert_capabilities(
    base_dir: str | Path | None = None,
    *,
    model_path: str | Path | None = None,
    artist_id: str | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Honestly inspect local voice conversion readiness (Seed-VC & RVC v2).

    Never installs packages or downloads weights automatically, and never reports
    a backend as available unless both its runtime and its model files are present.
    ``model_path`` counts as an RVC voice model when that file exists.
    ``artist_id`` and ``project_id`` pick whose Human Feel profile sets the preservation defaults.
    """
    home = _hypnomix_home(base_dir)
    plat = _platform_info()
    ffmpeg_bin = shutil.which("ffmpeg")
    seed_vc_dir, seed_has_weights = _find_seed_vc(home)
    rvc_dir, rvc_models = _find_rvc_v2_dir(home)
    seed_home = seed_vc_dir or (home / "models" / "seed-vc")
    rvc_home = rvc_dir or (home / "models" / "rvc-v2")
    seed_python = _engine_python(seed_home)
    rvc_python = _engine_python(rvc_home, home / "models" / "rvc-v2")
    wanted = ("torch", "soundfile", "torchaudio", "rvc_python")
    seed_has = _modules_in(seed_python, wanted)
    rvc_has = seed_has if rvc_python == seed_python else _modules_in(rvc_python, wanted)
    has_rvc_model = bool(rvc_models) or (model_path is not None and Path(model_path).is_file())

    # Seed-VC readiness
    seed_missing: list[str] = []
    if "torch" not in seed_has:
        seed_missing.append("torch")
    if not seed_has & {"soundfile", "torchaudio"}:
        seed_missing.append("soundfile/torchaudio")
    if not ffmpeg_bin:
        seed_missing.append("ffmpeg")
    if seed_vc_dir is None:
        seed_missing.append("seed-vc runtime (inference.py)")
    if not seed_has_weights:
        seed_missing.append("seed-vc checkpoints (model weights)")

    plain_unavailable_summary = (
        "Voice Convert connects to an optional free local voice engine that runs privately on your "
        "computer — nothing is sent to the cloud. Best for users comfortable with a quick terminal setup."
    )

    seed_available = len(seed_missing) == 0
    seed_summary = (
        "Seed-VC is ready locally — everything stays on this computer."
        if seed_available
        else plain_unavailable_summary
    )
    seed_setup_steps = (
        []
        if seed_available
        else [
            "Missing right now: " + ", ".join(seed_missing) + ".",
            f"Clone Plachtaa/seed-vc into {seed_home} (or set HYPNOMIX_SEED_VC_DIR).",
            _venv_step("Seed-VC's requirements file"),
            "Run Seed-VC once from your terminal with that Python so it downloads its checkpoints, then reopen Voice Convert.",
        ]
    )
    seed_hint = (
        "Seed-VC ready locally (zero-shot vocal timbre conversion)."
        if seed_available
        else (
            "Install local Seed-VC dependencies ("
            + ", ".join(seed_missing)
            + f"): clone Plachtaa/seed-vc into {seed_home} (or set HYPNOMIX_SEED_VC_DIR), "
            + "install its requirements in a Python environment called .venv inside that folder, "
            + "and run it once yourself so it fetches its checkpoints."
        )
    )

    # RVC v2 readiness
    rvc_missing: list[str] = []
    if "torch" not in rvc_has:
        rvc_missing.append("torch")
    if not rvc_has & {"soundfile", "torchaudio"}:
        rvc_missing.append("soundfile/torchaudio")
    if not ffmpeg_bin:
        rvc_missing.append("ffmpeg")
    if "rvc_python" not in rvc_has:
        rvc_missing.append("rvc_python (pip package rvc-python)")
    if not has_rvc_model:
        rvc_missing.append("at least one .pth RVC v2 voice model")

    rvc_available = len(rvc_missing) == 0
    rvc_summary = (
        f"RVC v2 is ready locally ({len(rvc_models)} voice model(s) found) — everything stays on this computer."
        if rvc_available
        else plain_unavailable_summary
    )
    rvc_setup_steps = (
        []
        if rvc_available
        else [
            "Missing right now: " + ", ".join(rvc_missing) + ".",
            f"Make the folder {rvc_home} (or set HYPNOMIX_RVC_V2_DIR).",
            _venv_step("the packages rvc-python, torch and soundfile"),
            "Put at least one .pth voice model in the folder, or choose a .pth file below.",
        ]
    )
    rvc_hint = (
        f"RVC v2 ready locally ({len(rvc_models)} voice model(s) in the models folder). "
        "rvc-python fetches its own base models the first time it runs."
        if rvc_available
        else (
            "Install local RVC v2 dependencies ("
            + ", ".join(rvc_missing)
            + f"): install the rvc-python package in a Python environment called .venv inside {rvc_home} "
            + "(or set HYPNOMIX_RVC_V2_DIR) and put your .pth voice models in the same folder."
        )
    )

    recommended = "seed_vc" if seed_available else ("rvc_v2" if rvc_available else None)

    return {
        "ok": True,
        "any_available": bool(seed_available or rvc_available),
        "recommended_backend": recommended,
        "platform": plat,
        "accelerator": plat["accelerator"],
        "ffmpeg_available": bool(ffmpeg_bin),
        "torch_available": "torch" in (seed_has | rvc_has),
        "human_preservation_defaults": _profile_nuance_defaults(artist_id, project_id, base_dir),
        "backends": {
            "seed_vc": {
                "id": "seed_vc",
                "name": "Seed-VC (Zero-Shot Local Voice Conversion)",
                "kind": "zero-shot",
                "available": seed_available,
                "missing_dependencies": seed_missing,
                "summary": seed_summary,
                "setup_steps": seed_setup_steps,
                "install_hint": seed_hint,
                "models_dir": str(seed_home),
                "python": seed_python,
                "compute_device": plat["accelerator"],
            },
            "rvc_v2": {
                "id": "rvc_v2",
                "name": "RVC v2 (Local Model-Based Voice Conversion)",
                "kind": "model-based",
                "available": rvc_available,
                "missing_dependencies": rvc_missing,
                "summary": rvc_summary,
                "setup_steps": rvc_setup_steps,
                "install_hint": rvc_hint,
                "models_dir": str(rvc_home),
                "python": rvc_python,
                "found_models": rvc_models,
                "compute_device": plat["accelerator"],
            },
        },
    }


def _parse_unit_float(body: dict[str, Any], key: str, default: float) -> float:
    if key not in body or body[key] is None:
        return default
    raw = body[key]
    if isinstance(raw, bool):
        raise ValueError(f"{key} must be a finite number between 0.0 and 1.0")
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{key} must be a finite number between 0.0 and 1.0") from exc
    if not math.isfinite(val):
        raise ValueError(f"{key} must be a finite number between 0.0 and 1.0")
    return round(max(0.0, min(1.0, val)), 4)


def _parse_semitones(body: dict[str, Any]) -> int:
    raw = body.get("pitch_shift_semitones", 0)
    if raw is None:
        return 0
    if isinstance(raw, bool):
        raise ValueError("pitch_shift_semitones must be an integer between -12 and 12")
    try:
        val = int(round(float(raw)))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("pitch_shift_semitones must be an integer between -12 and 12") from exc
    return max(-12, min(12, val))


def _path_key(path: Path) -> str:
    """Comparable spelling of a path that may not exist yet.

    macOS and Windows treat ``Vocal.wav`` and ``vocal.WAV`` as one file, so the case is
    folded there; NFC evens out the two ways macOS can spell an accented name.
    """
    key = unicodedata.normalize("NFC", os.path.normcase(os.path.realpath(path)))
    return key.casefold() if sys.platform in ("darwin", "win32") else key


def _is_same_file(a: Path, b: Path) -> bool:
    try:
        if os.path.samefile(a, b):   # also true for hard links and symlinks
            return True
    except OSError:
        pass   # one of them does not exist: compare the spelling
    return _path_key(a) == _path_key(b)


def _new_take_path(source_path: Path, take_name: Any = None) -> Path:
    """An unused ``<vocal> - new voice <id>.wav`` beside the source.

    ``take_name`` is what the vocal is called in the song; without it the file's own name is used.
    """
    said = re.sub(r'[\\/:*?"<>|%\x00-\x1f\s]+', " ", str(take_name or "")).strip(" .")
    stem = (said or source_path.stem or "vocal")[:80].strip()
    while True:
        out = source_path.parent / f"{stem} - new voice {uuid.uuid4().hex[:8]}.wav"
        if not os.path.lexists(out):
            return out


def _derive_non_destructive_output(
    source_path: Path,
    output_raw: Any,
    protected: dict[str, Path] | None = None,
    take_name: Any = None,
) -> Path:
    """The caller's new ``output_path``, or a fresh unique one. Refuses every existing file."""
    if output_raw is None or not str(output_raw).strip():
        return _new_take_path(source_path, take_name)

    out = Path(os.path.abspath(_env_path(str(output_raw).strip())))
    for label, path in {"original human vocal": source_path, **(protected or {})}.items():
        if _is_same_file(out, path):
            raise ValueError(f"output_path must be a new file path; {_NEVER_OVERWRITES} the {label}.")
    if os.path.lexists(out):
        raise ValueError(f"output_path already exists; {_NEVER_OVERWRITES} an existing file: {out}")
    if out.suffix.lower() != ".wav":
        raise ValueError("output_path must end in .wav (both backends render WAV files)")
    return out


def _rvc_protect(keep_human_breath: float) -> float:
    """RVC's ``protect`` runs backwards: 0.5 switches protection OFF, lower values protect MORE.

    ``protect = 0.50 - 0.45 * keep_human_breath``
    so breath 0.0 -> 0.50 (off), 0.85 -> 0.12 (strong), 1.0 -> 0.05 (strongest).
    """
    return round(0.50 - 0.45 * keep_human_breath, 2)


def _require_path(body: dict[str, Any], key: str, message: str) -> Path:
    raw = str(body.get(key) or "").strip()
    if not raw:
        raise ValueError(message)
    # Absolute, because Seed-VC has to run from its own folder
    return Path(os.path.abspath(_env_path(raw)))


def build_voice_convert_plan(
    body: dict[str, Any],
    *,
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Validate inputs and produce a non-destructive voice conversion plan."""
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")

    backend = str(body.get("backend") or "seed_vc").strip().lower().replace("-", "_")
    if backend in ("seedvc", "seed"):
        backend = "seed_vc"
    elif backend in ("rvc", "rvcv2"):
        backend = "rvc_v2"
    if backend not in SUPPORTED_BACKENDS:
        raise ValueError(f"backend must be one of {', '.join(SUPPORTED_BACKENDS)} (got {backend!r})")

    source_path = _require_path(body, "source_audio_path", "source_audio_path is required")
    nuance = _profile_nuance_defaults(body.get("artist_id"), body.get("project_id"), base_dir)
    keep_human_vibrato = _parse_unit_float(body, "keep_human_vibrato", nuance["keep_human_vibrato"])
    keep_human_breath = _parse_unit_float(body, "keep_human_breath", nuance["keep_human_breath"])
    dry_wet_mix = _parse_unit_float(body, "dry_wet_mix", 1.0)
    pitch_shift = _parse_semitones(body)

    # Every input is protected, including ones the chosen backend does not use
    inputs: dict[str, Path] = {}
    for key, label in (
        ("reference_audio_path", "reference vocal"),
        ("model_path", "voice model"),
        ("index_path", "voice model index"),
    ):
        raw = str(body.get(key) or "").strip()
        if raw:
            inputs[label] = Path(os.path.abspath(_env_path(raw)))
    output_path = _derive_non_destructive_output(source_path, body.get("output_path"), inputs, body.get("take_name"))

    caps = detect_voice_convert_capabilities(base_dir=base_dir, model_path=inputs.get("voice model"))
    backend_cap = caps["backends"][backend]
    accelerator = backend_cap["compute_device"]

    # Which control really carries each setting. "backend": a flag in the command.
    # "post_process": applied here to the rendered file. "advisory": no control exists.
    param_support: dict[str, dict[str, str]] = {
        "dry_wet_mix": {
            "status": "post_process",
            "detail": "Blended with your original vocal after rendering; 1.0 leaves the render as it is.",
        },
    }

    if backend == "seed_vc":
        ref_path = _require_path(
            body, "reference_audio_path", "reference_audio_path is required for Seed-VC zero-shot conversion"
        )
        # Seed-VC only shifts pitch when it is following a pitch contour
        f0_condition = keep_human_vibrato >= 0.15 or pitch_shift != 0
        auto_f0_adjust = keep_human_vibrato < 0.50
        # Lower guidance leans less on the reference voice, which is gentler on breaths
        cfg_rate = round(0.85 - (keep_human_breath * 0.25), 3)
        diffusion_steps = 25 if accelerator in ("mps", "cuda") else 15
        backend_params: dict[str, Any] = {
            "reference_audio_path": str(ref_path),
            "f0_condition": f0_condition,
            "auto_f0_adjust": auto_f0_adjust,
            "semi_tone_shift": pitch_shift,
            "inference_cfg_rate": cfg_rate,
            "diffusion_steps": diffusion_steps,
            "length_adjust": 1.0,
        }
        param_support["keep_human_vibrato"] = {
            "status": "backend",
            "detail": "On or off only: --f0-condition follows your pitch contour, --auto-f0-adjust stays off "
                      "from 0.5 up. Seed-VC has no finer vibrato control.",
        }
        param_support["keep_human_breath"] = {
            "status": "advisory",
            "detail": "Seed-VC has no breath control; this only lowers --inference-cfg-rate.",
        }
        param_support["device"] = {
            "status": "advisory",
            "detail": "Seed-VC picks its own compute device.",
        }
        command = [
            backend_cap["python"],
            str(Path(backend_cap["models_dir"]) / "inference.py"),
            "--source", str(source_path),
            "--target", str(ref_path),
            "--output", str(output_path.parent),
            "--diffusion-steps", str(diffusion_steps),
            "--length-adjust", "1.0",
            "--inference-cfg-rate", str(cfg_rate),
            "--f0-condition", str(f0_condition),
            "--auto-f0-adjust", str(auto_f0_adjust),
            "--semi-tone-shift", str(pitch_shift),
        ]
    else:
        model_path = _require_path(
            body, "model_path", "model_path (.pth voice model) is required for RVC v2 conversion"
        )
        index_path = inputs.get("voice model index")
        device = {"mps": "mps", "cuda": "cuda:0"}.get(accelerator, "cpu:0")
        rvc_protect = _rvc_protect(keep_human_breath)
        # Less index retrieval keeps more of the singer's own articulation
        rvc_index_rate = round(max(0.15, 0.85 - 0.45 * keep_human_vibrato), 3)
        # rms_mix_rate near 0 follows the original volume envelope, near 1 the model's
        rms_mix_rate = round(max(0.05, 0.35 - 0.25 * keep_human_breath), 3)
        # A median filter of 3 or more smooths the pitch contour; below 3 it is off
        filter_radius = 1 if keep_human_vibrato >= 0.75 else 3
        f0_method = "rmvpe"
        backend_params = {
            "model_path": str(model_path),
            "index_path": str(index_path or ""),
            "f0_method": f0_method,
            "f0_up_key": pitch_shift,
            "protect": rvc_protect,
            "index_rate": rvc_index_rate,
            "rms_mix_rate": rms_mix_rate,
            "filter_radius": filter_radius,
            "device": device,
        }
        param_support["keep_human_vibrato"] = {
            "status": "backend",
            "detail": "-fr (pitch smoothing off from 0.75 up) and -ir (index strength).",
        }
        param_support["keep_human_breath"] = {
            "status": "backend",
            "detail": "-rmr (volume envelope) and -pr (consonant protection; lower protects more)."
                      + ("" if index_path else " RVC applies -pr only with an index file, and none was given."),
        }
        param_support["device"] = {"status": "backend", "detail": f"-de {device}"}
        command = [
            backend_cap["python"],
            "-m", "rvc_python", "cli",
            "-i", str(source_path),
            "-o", str(output_path),
            "-mp", str(model_path),
            "-de", device,
            "-me", f0_method,
            "-pi", str(pitch_shift),
            "-fr", str(filter_radius),
            "-ir", str(rvc_index_rate),
            "-pr", str(rvc_protect),
            "-rmr", str(rms_mix_rate),
        ]
        if index_path:
            command.extend(["-ip", str(index_path)])

    return {
        "ok": True,
        "dry_run": True,
        "non_destructive": True,
        "overwrite_human_tracks": False,
        "target_mode": "new_vocal_take_lane",
        "backend": backend,
        "backend_name": backend_cap["name"],
        "can_execute": bool(backend_cap["available"]),
        "missing_dependencies": list(backend_cap["missing_dependencies"]),
        "install_hint": backend_cap["install_hint"],
        "source_audio_path": str(source_path),
        "output_path": str(output_path),
        "pitch_shift_semitones": pitch_shift,
        "dry_wet_mix": dry_wet_mix,
        "human_preservation": {
            "keep_human_vibrato": keep_human_vibrato,
            "keep_human_breath": keep_human_breath,
            "summary": (
                f"Requested: keep {int(round(keep_human_vibrato * 100))}% of your vibrato and "
                f"{int(round(keep_human_breath * 100))}% of your breaths. "
                "These set the backend's controls; the result is not measured."
            ),
        },
        "backend_params": backend_params,
        "param_support": param_support,
        "command_preview": command,
    }


def _wav_frames(path: Path) -> int:
    """Audio frames in a rendered file; 0 when it is empty or not readable audio."""
    import soundfile as sf

    try:
        return int(sf.info(str(path)).frames)
    except (OSError, RuntimeError):   # libsndfile's errors are RuntimeErrors
        return 0


def _find_rendered_wav(folder: Path) -> Path | None:
    """The newest real WAV in a staging folder (Seed-VC picks its own ``vc_*.wav`` name)."""
    found = sorted(folder.rglob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
    return next((p for p in found if p.is_file() and _wav_frames(p) > 0), None)


def _blend_with_original(rendered: Path, source: Path, wet: float) -> None:
    """Mix the original vocal back into the staged render: ``wet * render + (1 - wet) * original``."""
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly

    out, sr = sf.read(str(rendered), dtype="float32", always_2d=True)
    dry, dry_sr = sf.read(str(source), dtype="float32", always_2d=True)
    if dry_sr != sr:
        g = math.gcd(sr, dry_sr)
        dry = resample_poly(dry, sr // g, dry_sr // g, axis=0).astype(np.float32)
    if out.shape[1] == 1 and dry.shape[1] > 1:
        dry = dry.mean(axis=1, keepdims=True)
    mixed = np.zeros((max(len(out), len(dry)), out.shape[1]), dtype=np.float32)
    mixed[:len(out)] += wet * out
    mixed[:len(dry)] += (1.0 - wet) * dry[:, :out.shape[1]]
    sf.write(str(rendered), np.clip(mixed, -1.0, 1.0), sr, subtype="PCM_24", format="WAV")


def _publish_new_file(staged: Path, output_path: Path) -> None:
    """Move a finished render into place. FileExistsError if the name was taken meanwhile."""
    # The exclusive create claims the name, so the replace can only cover our own empty file
    os.close(os.open(output_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
    try:
        os.replace(staged, output_path)
    except OSError:
        output_path.unlink(missing_ok=True)
        raise


def convert_voice(
    body: dict[str, Any],
    *,
    base_dir: str | Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """Run (or dry-run) local AI voice conversion without overwriting human vocal takes."""
    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}

    try:
        plan = build_voice_convert_plan(body, base_dir=base_dir)
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}

    if bool(body.get("dry_run", False)):
        return 200, plan

    def fail(status: int, error: str, **extra: Any) -> tuple[int, dict[str, Any]]:
        return status, {
            **plan, "ok": False, "dry_run": False, "executed": False, "output_created": False,
            **extra, "error": error,
        }

    if not plan["can_execute"]:
        return fail(503, f"{plan['backend_name']} is not installed locally. " + plan["install_hint"])

    params = plan["backend_params"]
    src = Path(plan["source_audio_path"])
    for label, raw in (
        ("Source vocal", str(src)),
        ("Reference vocal", params.get("reference_audio_path")),
        ("Voice model", params.get("model_path")),
        ("Voice model index", params.get("index_path")),
    ):
        if raw and not Path(raw).is_file():
            return fail(404, f"{label} file not found: {raw}")

    command = list(plan["command_preview"])
    run_dir: str | None = None
    if plan["backend"] == "seed_vc":
        script = Path(command[1])
        if not script.is_file():
            return fail(503, f"Seed-VC's inference.py was not found at {script}")
        run_dir = str(script.parent)   # it loads its configs and checkpoints by relative path

    out = Path(plan["output_path"])
    env = {**_python_env(command[0]), "HF_HUB_OFFLINE": "1"}   # never download weights silently
    staging: Path | None = None
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        # Rendered in a private folder beside the target (same disk, so the final move is atomic)
        staging = Path(tempfile.mkdtemp(prefix="hypnomix-work-", dir=out.parent))
        if plan["backend"] == "seed_vc":
            command[command.index("--output") + 1] = str(staging)
        else:
            command[command.index("-o") + 1] = str(staging / "take.wav")

        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=CONVERT_TIMEOUT_S,
            stdin=subprocess.DEVNULL,
            cwd=run_dir,
            env=env,
            **tools.no_window_kwargs(),
        )
        if proc.returncode != 0:
            # The end of a traceback is the part that names the problem
            detail = (proc.stderr or proc.stdout or "").strip()[-500:]
            return fail(500, detail or f"Process exited with code {proc.returncode}", returncode=proc.returncode)

        rendered = _find_rendered_wav(staging)
        if rendered is None:
            return fail(
                500,
                f"{plan['backend_name']} finished but wrote no usable audio file, so no take was created.",
                returncode=proc.returncode,
            )

        wet = plan["dry_wet_mix"]
        if wet < 1.0:
            _blend_with_original(rendered, src, wet)
        try:
            _publish_new_file(rendered, out)
        except FileExistsError:
            return fail(409, f"output_path was taken while rendering; {_NEVER_OVERWRITES} an existing file: {out}")
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        return fail(500, f"Voice conversion process failed: {exc}")
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)

    return 200, {
        **plan,
        "ok": True,
        "dry_run": False,
        "executed": True,
        "output_created": True,
        "dry_wet_applied": wet < 1.0,
        "returncode": 0,
    }


# ---------------------------------------------------------------------------
# Studio HTTP Route Dispatchers (for wiring into daw.py)
# ---------------------------------------------------------------------------

def handle_get(
    path: str,
    query: dict[str, Any] | None = None,
    *,
    base_dir: str | Path | None = None,
) -> tuple[int, dict[str, Any]] | None:
    """Dispatch GET /api/daw/voice-convert/* routes."""
    if not path.startswith("/api/daw/voice-convert"):
        return None
    if path in (
        "/api/daw/voice-convert",
        "/api/daw/voice-convert/status",
        "/api/daw/voice-convert/capabilities",
    ):
        from hypnomix.store.human_profile import _q_param

        return 200, detect_voice_convert_capabilities(
            base_dir=base_dir,
            artist_id=_q_param(query, "artist_id"),
            project_id=_q_param(query, "project_id"),
        )
    return 404, {"ok": False, "error": "not found"}


def handle_post(
    path: str,
    body: Any,
    *,
    base_dir: str | Path | None = None,
) -> tuple[int, dict[str, Any]] | None:
    """Dispatch POST /api/daw/voice-convert/* routes."""
    if not path.startswith("/api/daw/voice-convert"):
        return None
    if body is None:
        body = {}
    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}

    if path == "/api/daw/voice-convert/plan":
        try:
            plan = build_voice_convert_plan(body, base_dir=base_dir)
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}
        return 200, plan

    if path in ("/api/daw/voice-convert/run", "/api/daw/voice-convert/convert"):
        return convert_voice(body, base_dir=base_dir)

    return 404, {"ok": False, "error": "not found"}
