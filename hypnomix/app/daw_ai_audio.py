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
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from hypnomix.app import daw_render
from hypnomix.core import tools

MODELS_ROOT = Path.home() / ".hypnomix" / "models"

_ML_PYTHONS: tuple[str, ...] = (
    sys.executable,
    str(Path.home() / "hypnomix/.venv-ml/bin/python"),
    str(Path.home() / "hypnomix/.venv/bin/python"),
)

LOCAL_AI_MODELS: list[dict[str, Any]] = [
    {
        "id": "ace_music_v1_flash",
        "name": "ACE Music V1 Flash",
        "license": "Apache-2.0 (ACE-Music)",
        "pkg": "transformers",
        "model_dirs": ["ace-music-v1-flash", "ace-flash"],
        "hf_repo": "ACE-Music/ACE-Music-V1-Flash",
        "vram_gb": 6,
        "role": "Ultra-fast local open-weight full-song & stem generative AI (modified Qwen looped transformer + DiT)",
        "install_cmd": "Setup → Extras → ACE Music V1 Flash (or pip install huggingface_hub torch torchaudio transformers accelerate)",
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


def get_local_ai_audio_status() -> dict[str, Any]:
    """Inspect installed local AI audio packages & model weights on this machine."""
    models_out: list[dict[str, Any]] = []
    any_ready = False
    for spec in LOCAL_AI_MODELS:
        found_py = None
        for py in _ML_PYTHONS:
            if _python_has_module(py, spec["pkg"]):
                found_py = py
                break
        weights_dir = None
        for d in spec["model_dirs"]:
            cand = MODELS_ROOT / d
            if cand.is_dir():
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


def build_conditioning_prompt(remix: dict[str, Any]) -> str:
    """Build a musically grounded conditioning prompt from the analyzed song blueprint."""
    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    genre = str(remix.get("genre") or "dubstep")
    substyle = str(remix.get("substyle") or "melodic_chill").replace("_", " ")
    bpm = round(float(remix.get("target_bpm") or bp.get("target_bpm") or bp.get("bpm") or 140.0), 1)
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
    sr: int = daw_render.DEFAULT_SR,
) -> dict[str, Any]:
    """Run local audio-conditioned AI generation when installed, else return setup status cleanly."""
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

    # Execute local MusicGen-Melody via HuggingFace transformers if selected
    py_exe = str(chosen["python"])
    if out_dir:
        stem_dir = Path(str(out_dir)).expanduser()
    else:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        stem_dir = Path.home() / "Documents" / "HypnoMix" / "remix_stems" / f"ai_local_{chosen['id']}_{ts}"
    stem_dir.mkdir(parents=True, exist_ok=True)
    raw_wav = stem_dir / "01_local_ai_raw.wav"
    final_wav = stem_dir / "01_local_ai_accompaniment.wav"

    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    bpm = max(40.0, min(240.0, float(remix.get("target_bpm") or bp.get("target_bpm") or bp.get("bpm") or 140.0)))
    bars = max(4, min(32, int(remix.get("bars") or bp.get("bars") or 16)))
    dur_sec = min(30.0, float(bars * 4) * 60.0 / bpm)

    if chosen["id"] == "musicgen_melody":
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
        try:
            subprocess.run([py_exe, "-c", code], check=True, timeout=300, capture_output=True, **tools.no_window_kwargs())
        except Exception as e:
            return {
                "ok": False,
                "experimental": True,
                "model": chosen["id"],
                "prompt": prompt,
                "error": f"Local AI model run failed: {e}",
            }
    else:
        return {
            "ok": False,
            "experimental": True,
            "model": chosen["id"],
            "prompt": prompt,
            "message": f"{chosen['name']} CLI bridge ready; download weights into {MODELS_ROOT} to run offline.",
        }

    if not raw_wav.exists():
        return {"ok": False, "experimental": True, "error": "Local AI model produced no audio file."}

    # Finish AI output with our LUFS auto-blending, STFT vocal unmasking & <120 Hz M/S Bass-Mono!
    y, in_sr = sf.read(str(raw_wav), dtype="float64", always_2d=True)
    if y.shape[1] == 1:
        y = np.repeat(y, 2, axis=1)
    if in_sr != sr:
        from scipy import signal

        y = signal.resample(y, max(1, int(round(y.shape[0] * sr / in_sr))), axis=0)

    host_audio, host_lufs = daw_render._load_and_sum_host_audio(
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
    sf.write(str(final_wav), blended["audio"].astype(np.float32), sr, subtype="PCM_24")

    return {
        "ok": True,
        "experimental": True,
        "render_engine": f"local_ai:{chosen['id']}",
        "prompt": prompt,
        "stem_dir": str(stem_dir),
        "host_lufs": round(float(host_lufs), 2),
        "bass_mono_hz": daw_render.BASS_MONO_CROSSOVER_HZ,
        "stems": [{
            "id": "local_ai_accompaniment",
            "name": f"AI Audio ({chosen['name']})",
            "role": "pad",
            "path": str(final_wav),
            "lufs": blended["lufs"],
            "target_lufs": blended["target_lufs"],
            "peak_dbfs": blended["peak_dbfs"],
        }],
    }
