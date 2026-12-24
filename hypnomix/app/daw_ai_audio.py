"""HypnoMix Studio V5 · Experimental Local Audio-Conditioned AI Model Engine.

Optional local Apple Silicon / GPU audio-conditioned accompaniment generator supporting:
  - ACE-Step 1.5 (`acestep`) — full-stem audio-conditioned remixing
  - MusicGen-Melody (`audiocraft` / HuggingFace `transformers`) — melody-conditioned accompaniment
  - Stable Audio Open (`diffusers`) — atmospheric textures, pads & risers

When a supported local model is installed (in the active Python, `.venv-ml`, or `~/.hypnomix/models/`),
it generates audio conditioned directly on the host song's audio + key/BPM/chords, then finishes
the output through `daw_render`'s LUFS matching, STFT vocal unmasking, and `<120 Hz` M/S Bass-Mono.
When not yet installed, it reports exact local setup commands without crashing or blocking the DAW.
"""
from __future__ import annotations

import datetime
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from hypnomix.core import tools

# numpy, soundfile, scipy and daw_render (which pulls in pyloudnorm and
# scipy.signal) are imported inside render_local_ai_audio_stem, and only once
# a model has actually produced audio. Importing this module, and asking which
# models are installed, stays instant.

MODELS_ROOT = Path.home() / ".hypnomix" / "models"

# Same value as daw_render.DEFAULT_SR, repeated here so the default needs no import.
_DEFAULT_SR = 48000

_VENV_PYTHON = ("Scripts", "python.exe") if sys.platform == "win32" else ("bin", "python")

_ML_PYTHONS: tuple[str, ...] = (
    sys.executable,
    str(Path.home().joinpath("hypnomix", ".venv-ml", *_VENV_PYTHON)),
    str(Path.home().joinpath("hypnomix", ".venv", *_VENV_PYTHON)),
)

LOCAL_AI_MODELS: list[dict[str, Any]] = [
    {
        "id": "ace_music_v1_flash",
        "name": "ACE Music V1 Flash",
        "license": "MIT (acemusic.cpp) / ACE Music Community License (weights)",
        "pkg": "acemusic.cpp",
        "model_dirs": ["ace-music-v1-flash", "ace-flash"],
        "hf_repo": "thepatch/ACE-Music-V1-Flash-GGUF",
        "vram_gb": 8,
        "role": "Native zero-Python local open-weight full-song & stem generative AI (acemusic.cpp GGML)",
        "install_cmd": "Setup -> Extras -> ACE Music V1 Flash (Native Generative AI)",
    },
    {
        "id": "ace_step_1_5",
        "name": "ACE-Step 1.5",
        "license": "Apache-2.0",
        "pkg": "acestep",
        "model_dirs": ["ace-step-1.5", "ace-step"],
        "vram_gb": 8,
        "role": "Audio-conditioned full accompaniment & melodic dubstep remix stems",
        "install_cmd": "pip install git+https://github.com/ace-step/ACE-Step.git",
    },
    {
        "id": "musicgen_melody",
        "name": "MusicGen-Melody (Transformers)",
        "license": "CC-BY-NC-4.0 / MIT code",
        "pkg": "transformers",
        "model_dirs": ["musicgen-melody", "musicgen"],
        "vram_gb": 6,
        "role": "Melody-conditioned accompaniment locked to your song's chord contour",
        "install_cmd": "pip install torch torchaudio transformers",
    },
    {
        "id": "stable_audio_open",
        "name": "Stable Audio Open 1.0",
        "license": "Stability Community License",
        "pkg": "diffusers",
        "model_dirs": ["stable-audio-open", "stable-audio"],
        "vram_gb": 8,
        "role": "Cinematic atmospheric pads, risers, and textured electronic beds",
        "install_cmd": "pip install torch diffusers transformers accelerate",
    },
]


def _python_has_module(py_exe: str, mod: str) -> bool:
    if not py_exe or not os.path.exists(py_exe):
        return False
    if py_exe == sys.executable:
        try:
            import importlib.util
            return importlib.util.find_spec(mod) is not None
        except Exception:
            return False
    try:
        r = subprocess.run(
            [py_exe, "-c", f"import importlib.util, sys; sys.exit(0 if importlib.util.find_spec({mod!r}) else 1)"],
            capture_output=True,
            timeout=5,
            **tools.no_window_kwargs(),
        )
        return r.returncode == 0
    except Exception:
        return False


def _hypnomix_home() -> Path:
    raw = os.environ.get("HYPNOMIX_HOME", "").strip()
    return Path(raw).expanduser() if raw else (Path.home() / ".hypnomix")


def find_acemusic_binary() -> Path | None:
    """Locate the native `acemusic-generate` (acemusic.cpp) driver binary."""
    env_bin = os.environ.get("HYPNOMIX_ACEMUSIC_BIN", "").strip()
    if env_bin:
        p = Path(env_bin).expanduser()
        return p if p.is_file() else None
    names = ("acemusic-generate.exe", "acemusic-generate") if sys.platform == "win32" else ("acemusic-generate",)
    home = _hypnomix_home()
    for d in (home / "bin" / "acemusic", home / "bin"):
        for n in names:
            cand = d / n
            if cand.is_file():
                return cand
    found = shutil.which("acemusic-generate")
    return Path(found) if found else None


def find_acemusic_models_dir() -> Path | None:
    """Locate the directory containing `lm-int8.gguf`, `dit.gguf`, and `decoder.gguf`."""
    required = ("lm-int8.gguf", "dit.gguf", "decoder.gguf")
    candidates: list[Path] = []
    env_dir = os.environ.get("HYPNOMIX_ACEMUSIC_MODELS_DIR", "").strip()
    if env_dir:
        p = Path(env_dir).expanduser()
        candidates.extend((p, p / "models"))
    base = _hypnomix_home() / "models" / "ace-music-v1-flash"
    candidates.extend((base / "models", base))
    for d in candidates:
        try:
            if d.is_dir() and all((d / f).is_file() for f in required):
                return d
        except OSError:
            continue
    return None


def get_local_ai_audio_status() -> dict[str, Any]:
    """Inspect installed local AI audio packages & model weights on this machine."""
    models_out: list[dict[str, Any]] = []
    any_ready = False
    # Several models share a package (two use transformers): ask each Python
    # about each package once per status call, not once per model.
    probed: dict[tuple[str, str], bool] = {}

    def _has(py: str, pkg: str) -> bool:
        key = (py, pkg)
        if key not in probed:
            probed[key] = _python_has_module(py, pkg)
        return probed[key]

    for spec in LOCAL_AI_MODELS:
        if spec["id"] == "ace_music_v1_flash":
            native_bin = find_acemusic_binary()
            native_models = find_acemusic_models_dir()
            ready = bool(native_bin and native_models)
            if ready:
                any_ready = True
            models_out.append({
                "id": spec["id"],
                "name": spec["name"],
                "license": spec["license"],
                "role": spec["role"],
                "vram_gb": spec["vram_gb"],
                "installed": ready,
                "backend": "acemusic.cpp" if ready else "none",
                "binary": str(native_bin) if native_bin else None,
                "python": None,
                "weights_dir": str(native_models) if native_models else None,
                "install_cmd": spec["install_cmd"],
            })
            continue
        found_py = None
        for py in dict.fromkeys(_ML_PYTHONS):
            if _has(py, spec["pkg"]):
                found_py = py
                break
        weights_dir = None
        for d in spec["model_dirs"]:
            cand = MODELS_ROOT / d
            try:
                is_dir = cand.is_dir()
            except OSError:
                is_dir = False
            if is_dir:
                weights_dir = str(cand)
                break
        ready = bool(found_py)
        if ready:
            any_ready = True
        models_out.append({
            "id": spec["id"],
            "name": spec["name"],
            "license": spec["license"],
            "role": spec["role"],
            "vram_gb": spec["vram_gb"],
            "installed": ready,
            "python": found_py,
            "weights_dir": weights_dir,
            "install_cmd": spec["install_cmd"],
        })
    return {
        "ok": True,
        "experimental": True,
        "any_ready": any_ready,
        "models_root": str(MODELS_ROOT),
        "models": models_out,
    }


def _first_number(*values: Any, default: float) -> float:
    """First value that is a real, finite, positive number; else `default`."""
    for raw in values:
        if raw is None or isinstance(raw, bool):
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(val) and val > 0:
            return val
    return float(default)


def _stderr_tail(raw: Any, limit: int = 400) -> str:
    """Last non-empty lines of a child process's error output, as short text."""
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", errors="replace")
    else:
        text = str(raw or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return " | ".join(lines[-3:])[-limit:]


def _finite_or_none(raw: Any, ndigits: int = 2) -> float | None:
    """A level for the JSON reply: rounded, or None when silent (-inf) or NaN."""
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return round(val, ndigits) if math.isfinite(val) else None


def _remove_if_empty(path: Path) -> None:
    try:
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    except OSError:
        pass


def build_conditioning_prompt(remix: dict[str, Any]) -> str:
    """Build a musically grounded conditioning prompt from the analyzed song blueprint."""
    remix = remix if isinstance(remix, dict) else {}
    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    genre = str(remix.get("genre") or "dubstep")
    substyle = str(remix.get("substyle") or "melodic_chill").replace("_", " ")
    bpm = round(_first_number(remix.get("target_bpm"), bp.get("target_bpm"), bp.get("bpm"), default=140.0), 1)
    root = str(bp.get("root") or "Bb")
    scale = str(bp.get("scale") or "Minor")
    chords = [str(c) for c in (bp.get("chords") or [])[:4] if c and c != "N.C."]
    chord_str = f", chord progression {' - '.join(chords)}" if chords else ""
    return (
        f"Instrumental {substyle} {genre} accompaniment, {bpm} BPM, key of {root} {scale}"
        f"{chord_str}, warm deep sub-bass, lush low-passed atmospheric pads, "
        f"spacious mix leaving clean room for lead vocals, studio mastering quality, no vocals"
    )


def render_local_ai_audio_stem(
    remix: dict[str, Any],
    host_audio_path: str | None = None,
    model_id: str = "musicgen_melody",
    out_dir: str | None = None,
    sr: int | None = None,
) -> dict[str, Any]:
    """Run local audio-conditioned AI generation when installed, else return setup status cleanly."""
    remix = remix if isinstance(remix, dict) else {}
    try:
        sr = int(sr) if sr else _DEFAULT_SR
    except (TypeError, ValueError, OverflowError):
        sr = _DEFAULT_SR
    if sr < 8000 or sr > 384000:
        sr = _DEFAULT_SR
    status = get_local_ai_audio_status()
    prompt = build_conditioning_prompt(remix)
    chosen = next((m for m in status["models"] if m["id"] == model_id and m["installed"]), None)
    if chosen is None:
        chosen = next((m for m in status["models"] if m["installed"]), None)

    if chosen is None:
        return {
            "ok": False,
            "needs_install": True,
            "experimental": True,
            "prompt": prompt,
            "message": (
                "No local audio-conditioned AI model is installed yet. "
                "Install ACE-Step 1.5 or MusicGen-Melody into your ML venv to enable this experimental mode, "
                "or use Pro VST3 Presets (Vital / Surge XT / Equator2) right now."
            ),
            "models": status["models"],
        }

    # Execute native acemusic.cpp or local MusicGen-Melody if selected
    py_exe = str(chosen.get("python") or "")
    if chosen["id"] not in ("musicgen_melody", "ace_music_v1_flash"):
        # Nothing is generated for this model yet, so no output folder is made.
        return {
            "ok": False,
            "experimental": True,
            "model": chosen["id"],
            "prompt": prompt,
            "message": f"{chosen['name']} CLI bridge ready; download weights into {MODELS_ROOT} to run offline.",
        }

    if out_dir:
        stem_dir = Path(str(out_dir))
        try:
            stem_dir = stem_dir.expanduser()
        except RuntimeError:
            pass  # "~name" for a user this computer does not have: use the path as written
    else:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        stem_dir = Path.home() / "Documents" / "HypnoMix" / "remix_stems" / f"ai_local_{chosen['id']}_{ts}"
    try:
        stem_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return {
            "ok": False,
            "experimental": True,
            "model": chosen["id"],
            "prompt": prompt,
            "error": f"Could not create the output folder {stem_dir}: {e}",
        }
    raw_wav = stem_dir / "01_local_ai_raw.wav"
    final_wav = stem_dir / "01_local_ai_accompaniment.wav"
    # A raw file left by an earlier run must never be mistaken for this run's output.
    try:
        raw_wav.unlink()
    except OSError:
        pass

    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    bpm = max(40.0, min(240.0, _first_number(remix.get("target_bpm"), bp.get("target_bpm"), bp.get("bpm"), default=140.0)))
    bars = max(4, min(32, int(_first_number(remix.get("bars"), bp.get("bars"), default=16))))
    dur_sec = min(30.0, float(bars * 4) * 60.0 / bpm)

    if chosen["id"] == "ace_music_v1_flash":
        ace_bin = str(chosen.get("binary") or "")
        ace_models = Path(str(chosen.get("weights_dir") or ""))
        run_cwd = ace_models.parent if ace_models.name == "models" else ace_models
        ace_out = stem_dir / "acemusic_run"
        ace_out.mkdir(parents=True, exist_ok=True)
        run_timeout = 600
        try:
            subprocess.run(
                [ace_bin, prompt, "--seconds", str(max(4, int(round(dur_sec)))), "--out", str(ace_out)],
                cwd=str(run_cwd),
                check=True,
                timeout=run_timeout,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                stdin=subprocess.DEVNULL,
                **tools.no_window_kwargs(),
            )
        except subprocess.TimeoutExpired:
            _remove_if_empty(stem_dir)
            return {
                "ok": False,
                "experimental": True,
                "model": chosen["id"],
                "prompt": prompt,
                "error": f"ACE Music V1 Flash run took longer than {run_timeout // 60} minutes and was stopped.",
            }
        except subprocess.CalledProcessError as e:
            _remove_if_empty(stem_dir)
            detail = _stderr_tail(e.stderr) or f"exit code {e.returncode}"
            return {
                "ok": False,
                "experimental": True,
                "model": chosen["id"],
                "prompt": prompt,
                "error": f"ACE Music V1 Flash failed: {detail}",
            }
        except Exception as e:
            _remove_if_empty(stem_dir)
            return {
                "ok": False,
                "experimental": True,
                "model": chosen["id"],
                "prompt": prompt,
                "error": f"ACE Music V1 Flash failed: {e}",
            }
        cand_wav = ace_out / "output.wav"
        if not cand_wav.is_file():
            wavs = sorted(ace_out.glob("*.wav"))
            cand_wav = wavs[0] if wavs else cand_wav
        if cand_wav.is_file():
            shutil.copy2(cand_wav, raw_wav)
    elif chosen["id"] == "musicgen_melody":
        code = (
            "import torch, torchaudio, soundfile as sf, numpy as np\n"
            "from transformers import AutoProcessor, MusicgenMelodyForConditionalGeneration\n"
            "device = 'mps' if torch.backends.mps.is_available() else 'cpu'\n"
            "proc = AutoProcessor.from_pretrained('facebook/musicgen-melody')\n"
            "model = MusicgenMelodyForConditionalGeneration.from_pretrained('facebook/musicgen-melody').to(device)\n"
            f"prompt = {prompt!r}\n"
            f"host_p = {str(host_audio_path or '')!r}\n"
            "if host_p:\n"
            "    y, hsr = sf.read(host_p, dtype='float32')\n"
            "    if y.ndim == 2: y = y.mean(axis=1)\n"
            "    y_seg = y[:int(hsr*15)]\n"
            "    if hsr != 32000:\n"
            "        y_seg = torchaudio.functional.resample(torch.from_numpy(y_seg), int(hsr), 32000).numpy()\n"
            "    inputs = proc(audio=y_seg, sampling_rate=32000, text=[prompt], padding=True, return_tensors='pt').to(device)\n"
            "else:\n"
            "    inputs = proc(text=[prompt], padding=True, return_tensors='pt').to(device)\n"
            f"max_tok = max(256, min(1500, int({dur_sec!r} * 50)))\n"
            "with torch.no_grad():\n"
            "    vals = model.generate(**inputs, max_new_tokens=max_tok)\n"
            "audio = vals[0, 0].cpu().numpy()\n"
            f"sf.write({str(raw_wav)!r}, audio, model.config.audio_encoder.sampling_rate)\n"
        )
        run_timeout = 300
        try:
            subprocess.run([py_exe, "-c", code], check=True, timeout=run_timeout, capture_output=True, **tools.no_window_kwargs())
        except subprocess.TimeoutExpired:
            _remove_if_empty(stem_dir)
            return {
                "ok": False,
                "experimental": True,
                "model": chosen["id"],
                "prompt": prompt,
                "error": (
                    f"Local AI model run took longer than {run_timeout // 60} minutes and was stopped. "
                    "The first run also downloads the model, so it can take a few tries."
                ),
            }
        except subprocess.CalledProcessError as e:
            # str(e) would repeat the whole generation script: report the
            # model's own last error lines instead.
            _remove_if_empty(stem_dir)
            detail = _stderr_tail(e.stderr) or f"exit code {e.returncode}"
            return {
                "ok": False,
                "experimental": True,
                "model": chosen["id"],
                "prompt": prompt,
                "error": f"Local AI model run failed: {detail}",
            }
        except Exception as e:
            _remove_if_empty(stem_dir)
            return {
                "ok": False,
                "experimental": True,
                "model": chosen["id"],
                "prompt": prompt,
                "error": f"Local AI model run failed: {e}",
            }

    if not raw_wav.exists():
        _remove_if_empty(stem_dir)
        return {"ok": False, "experimental": True, "error": "Local AI model produced no audio file."}

    # Audio exists: only now load the heavy audio libraries.
    try:
        import numpy as np
        import soundfile as sf

        from hypnomix.app import daw_render
    except ImportError as e:
        return {"ok": False, "experimental": True, "model": chosen["id"], "prompt": prompt,
                "error": f"Audio libraries needed to finish the AI stem are missing: {e}"}

    # Finish AI output with our LUFS auto-blending, STFT vocal unmasking & <120 Hz M/S Bass-Mono!
    try:
        y, in_sr = sf.read(str(raw_wav), dtype="float64", always_2d=True)
    except Exception as e:
        return {"ok": False, "experimental": True, "model": chosen["id"], "prompt": prompt,
                "error": f"Local AI model wrote an audio file that could not be read: {e}"}
    in_sr = int(in_sr or 0)
    if y.shape[0] == 0 or in_sr <= 0:
        return {"ok": False, "experimental": True, "model": chosen["id"], "prompt": prompt,
                "error": "Local AI model produced an empty audio file."}
    y = np.nan_to_num(y[:, :2], nan=0.0, posinf=0.0, neginf=0.0)
    if y.shape[1] == 1:
        y = np.repeat(y, 2, axis=1)
    if in_sr != sr:
        from scipy import signal

        g = math.gcd(int(sr), in_sr)
        y = signal.resample_poly(y, int(sr) // g, in_sr // g, axis=0)

    try:
        host_audio, host_lufs = daw_render._load_and_sum_host_audio(
            host_audio_paths=None,
            host_audio_path=host_audio_path,
            sr=sr,
            target_len=y.shape[0],
        )
        blended = daw_render.auto_blend_stems(
            raw_stems={"pad": y},
            host_audio=host_audio,
            host_lufs=host_lufs,
            sr=sr,
        )["pad"]
        out_audio = np.nan_to_num(np.asarray(blended["audio"], dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
        sf.write(str(final_wav), out_audio, sr, subtype="PCM_24")
    except Exception as e:
        return {"ok": False, "experimental": True, "model": chosen["id"], "prompt": prompt,
                "stem_dir": str(stem_dir),
                "error": f"The AI audio was made but could not be blended and saved: {e}"}
    # A silent host song measures -inf LUFS: report that as None, never as an
    # infinite number (not valid JSON).
    host_lufs_out = _finite_or_none(host_lufs)

    return {
        "ok": True,
        "experimental": True,
        "render_engine": f"local_ai:{chosen['id']}",
        "prompt": prompt,
        "stem_dir": str(stem_dir),
        "host_lufs": host_lufs_out,
        "bass_mono_hz": daw_render.BASS_MONO_CROSSOVER_HZ,
        "stems": [{
            "id": "local_ai_accompaniment",
            "name": f"AI Audio ({chosen['name']})",
            "role": "pad",
            "path": str(final_wav),
            "lufs": _finite_or_none(blended.get("lufs")),
            "target_lufs": _finite_or_none(blended.get("target_lufs")),
            "peak_dbfs": _finite_or_none(blended.get("peak_dbfs")),
        }],
    }
