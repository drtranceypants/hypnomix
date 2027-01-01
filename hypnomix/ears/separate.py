#!/usr/bin/env python3
"""Split a mixed song into stems with native stems.cpp (GGML), audio-separator (PyTorch/ONNX), or Meta Stem Fission (MIT).

Prefers the lightweight MIT-licensed `stems-split` binary (`~/.hypnomix/bin/stems-split` +
`~/.hypnomix/models/stems/*.gguf`) when installed (zero Python ML dependencies, ~3x faster and
5-6x lower RAM on Metal/CUDA/Vulkan), and falls back cleanly to `audio-separator` when the
optional Python `ml` extra is installed. Meta Stem Fission (`fission_fast`, `fission_studio`,
`fission_dereverb`) is an optional MIT-licensed Python 3.11+ backend whose weights are stored
under `~/.hypnomix/models/stem-fission` and only downloaded when invoked.

Output files are named Vocals.wav, Drums.wav, ... so ears/stems_report.py and daw_stems.py
read them directly.

Usage:
    hypnomix separate song.wav [more.wav ...] [--model 4stem|6stem|vocals|mel_vocals|vocals_onnx|fission_fast|fission_studio] [--out stems]
"""
import argparse, importlib.util, os, re, shutil, stat, subprocess, sys, tempfile, threading, time
from pathlib import Path

from hypnomix.core import paths, tools

MODELS = {
    "4stem": "htdemucs_ft.yaml",
    "6stem": "htdemucs_6s.yaml",
    "vocals": "model_bs_roformer_ep_317_sdr_12.9755.ckpt",
    "mel_vocals": "model_mel_band_roformer_ep_3005_sdr_11.4360.ckpt",
    "vocals_onnx": "UVR-MDX-NET-Inst_HQ_3.onnx",
    "fission_fast": "v1-Small",
    "fission_studio": "v1-Large",
}
# Second-step models: each splits a part that is already on its own (a drum or vocal stem), not a full mix,
# so HypnoDAW runs them after a first split and the command line does not list them.
STAGE2_MODELS = {
    "drum_explode": "MDX23C-DrumSep-aufr33-jarredou.ckpt",
    "vocal_split": "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt",
    "de_reverb": "Reverb_HQ_By_FoxJoy.onnx",
    "fission_dereverb": "dereverb-v1-Large",
}
STEM_FISSION_MODELS = {
    "fission_fast": "v1-Small",
    "fission_studio": "v1-Large",
    "fission_dereverb": "dereverb-v1-Large",
}
STEM_FISSION_VALID_STEMS = {
    "fission_fast": ("vocals", "drums", "bass", "other"),
    "fission_studio": ("vocals", "drums", "bass", "other"),
    "fission_dereverb": ("vocals", "reverb"),
}
MIX_MODELS = tuple(MODELS)              # the models made for a full mix
MODELS.update(STAGE2_MODELS)
CANCELLED_MESSAGE = "Stem separation was cancelled."
MODEL_DIR = Path.home() / ".cache" / "audio-separator-models"
_INITIAL_PATHS_HOME = paths.HOME
_INITIAL_ENV_HOME = os.environ.get("HYPNOMIX_HOME", "")

# MIT-licensed GGUF checkpoints supported by stems.cpp (F16 preferred; F32 accepted).
NATIVE_MODEL_CANDIDATES = {
    "4stem": (
        "htdemucs-42M-v1.0-F16.gguf",
        "htdemucs-42M-v1.0-F32.gguf",
        "htdemucs_ft-168M-v1.0-F16.gguf",
        "htdemucs_ft-168M-v1.0-F32.gguf",
    ),
    "6stem": (
        "htdemucs_6s-27M-v1.0-F16.gguf",
        "htdemucs_6s-27M-v1.0-F32.gguf",
    ),
    "vocals": (
        "mel_band_roformer_kim-0.2B-v1.0-F16.gguf",
        "mel_band_roformer_kim-0.2B-v1.0-F32.gguf",
    ),
    "mel_vocals": (
        "mel_band_roformer_kim-0.2B-v1.0-F16.gguf",
        "mel_band_roformer_kim-0.2B-v1.0-F32.gguf",
    ),
}

_SEG_RE = re.compile(r"segment\s+(\d+)\s*/\s*(\d+)", re.IGNORECASE)


def _hypnomix_home() -> Path:
    raw = os.environ.get("HYPNOMIX_HOME", "").strip()
    return Path(raw).expanduser() if raw else (Path.home() / ".hypnomix")


def native_models_dir() -> Path:
    raw = os.environ.get("HYPNOMIX_STEMS_MODELS_DIR", "").strip()
    return Path(raw).expanduser() if raw else (_hypnomix_home() / "models" / "stems")


def _validate_dir_path(raw: str, label: str) -> Path:
    if "\x00" in raw or ".." in re.split(r"[/\\]", raw):
        raise ValueError(f"{label} must not contain '..' traversal or NUL bytes")
    p = Path(raw).expanduser()
    # Reject symlinks / Windows reparse points on the path or any non-system ancestor.
    macos_root_links = {"/var", "/tmp", "/etc"} if sys.platform == "darwin" else set()
    cur = p
    while True:
        if str(cur) not in macos_root_links:
            try:
                st = os.lstat(cur)
                if stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0):
                    raise ValueError(f"{label} must not be or traverse a symlink")
            except FileNotFoundError:
                pass
        if cur.parent == cur:
            break
        cur = cur.parent
    return p


def stem_fission_weights_dir() -> Path:
    """Return the local weights directory for Meta Stem Fission.

    Defaults to ``paths.HOME / "models" / "stem-fission"`` (with ``HYPNOMIX_STEM_FISSION_MODELS_DIR``
    override). Never creates the directory or downloads weights on import or availability checks.
    """
    raw = os.environ.get("HYPNOMIX_STEM_FISSION_MODELS_DIR", "").strip()
    if raw:
        return _validate_dir_path(raw, "HYPNOMIX_STEM_FISSION_MODELS_DIR")
    env_home = os.environ.get("HYPNOMIX_HOME", "").strip()
    if paths.HOME != _INITIAL_PATHS_HOME:
        base = paths.HOME
    elif env_home and env_home != _INITIAL_ENV_HOME:
        base = Path(env_home).expanduser()
    else:
        base = paths.HOME
    return base / "models" / "stem-fission"


def find_stem_fission_cli() -> "Path | None":
    """Locate an installed ``stem-fission`` CLI executable, or None."""
    env_bin = os.environ.get("HYPNOMIX_STEM_FISSION_BIN", "").strip()
    if env_bin:
        try:
            p = _validate_dir_path(env_bin, "HYPNOMIX_STEM_FISSION_BIN")
        except ValueError:
            return None
        return p if p.is_file() else None
    names = ("stem-fission.exe", "stem-fission") if sys.platform == "win32" else ("stem-fission",)
    py_bin = Path(sys.executable).parent
    for name in names:
        cand = py_bin / name
        if cand.is_file():
            return cand
    found = shutil.which("stem-fission")
    return Path(found) if found else None


def stem_fission_python_installed() -> bool:
    """True when Python >= 3.11 and the ``stem_fission`` module can be imported (lookup only; never imports)."""
    if sys.version_info < (3, 11):
        return False
    try:
        return importlib.util.find_spec("stem_fission") is not None
    except ValueError:                  # already in sys.modules without a spec (e.g. a test double)
        return True
    except ImportError:
        return False


def stem_fission_available() -> bool:
    """True when Meta Stem Fission can run via its Python API (3.11+) or CLI. Never downloads weights."""
    try:
        return stem_fission_python_installed() or (find_stem_fission_cli() is not None)
    except (ValueError, OSError):
        return False


def find_native_binary() -> "Path | None":
    """Locate the native `stems-split` binary (env override, bundled app bin, ~/.hypnomix/bin, or PATH)."""
    env_bin = os.environ.get("HYPNOMIX_STEMS_BIN", "").strip()
    if env_bin:
        p = Path(env_bin).expanduser()
        return p if p.is_file() else None

    names = ("stems-split.exe", "stems-split") if sys.platform == "win32" else ("stems-split",)
    dirs = []
    bb = tools.bundled_bin()
    if bb is not None:
        dirs.append(bb)
    dirs.append(_hypnomix_home() / "bin")
    for d in dirs:
        for name in names:
            cand = d / name
            if cand.is_file():
                return cand
    found = shutil.which("stems-split")
    return Path(found) if found else None


def find_native_model(model: str) -> "Path | None":
    """Return the path to an installed MIT GGUF checkpoint for `model`, or None."""
    cands = NATIVE_MODEL_CANDIDATES.get(model)
    if not cands:
        return None
    mdir = native_models_dir()
    if not mdir.is_dir():
        return None
    for fname in cands:
        p = mdir / fname
        if p.is_file():
            return p
    return None


def native_available(model: "str | None" = None) -> bool:
    """Return True when native `stems-split` + matching GGUF model(s) are installed and not disabled."""
    if os.environ.get("HYPNOMIX_STEMS_BACKEND", "auto").strip().lower() == "python":
        return False
    if find_native_binary() is None:
        return False
    if model is not None:
        return find_native_model(model) is not None
    return any(find_native_model(m) is not None for m in NATIVE_MODEL_CANDIDATES)


def python_runner_installed() -> bool:
    """True when the Python `audio-separator` package can be imported (looked up, not loaded: takes milliseconds)."""
    try:
        return importlib.util.find_spec("audio_separator") is not None
    except ValueError:                  # already in sys.modules without a spec (a stand-in module)
        return True
    except ImportError:
        return False


def runner_available(model: str) -> bool:
    """True when something on this computer can run `model` right now. Loads and downloads nothing."""
    if model not in MODELS:
        return False
    if model in STEM_FISSION_MODELS:
        return stem_fission_available()
    if native_available(model):
        return True
    if os.environ.get("HYPNOMIX_STEMS_BACKEND", "auto").strip().lower() == "native":
        return False                    # the Python runner was switched off by hand
    return python_runner_installed()


def _prepare_wav_input(src: Path, tmp_dir: Path) -> Path:
    """Return `src` if already a WAV file, otherwise decode to a temporary PCM WAV via ffmpeg."""
    if src.suffix.lower() in (".wav", ".wave", ".bwf"):
        return src
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(f"ffmpeg is required to decode {src.suffix} for native stem separation")
    wav_in = tmp_dir / "input.wav"
    r = subprocess.run(
        [ffmpeg, "-y", "-v", "error", "-i", str(src), "-c:a", "pcm_f32le", str(wav_in)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        stdin=subprocess.DEVNULL, **tools.no_window_kwargs(),
    )
    if r.returncode != 0 or not wav_in.is_file():
        raise RuntimeError(f"ffmpeg failed to decode {src.name}: {(r.stderr or '').strip()[:200]}")
    return wav_in


def _rename_stem_capitalized(wav_path: Path) -> Path:
    """Normalize `drums.wav` -> `Drums.wav` (handles case-insensitive APFS/NTFS safely)."""
    cap_name = f"{wav_path.stem.capitalize()}.wav"
    target = wav_path.with_name(cap_name)
    if wav_path.name == cap_name:
        return wav_path
    try:
        wav_path.rename(target)
        return target
    except OSError:
        return wav_path


def separate_to_native(src, dest, model="4stem", *, cancel_event=None, progress_cb=None):
    """Split one audio file into stems using the native `stems-split` (stems.cpp) binary."""
    bin_path = find_native_binary()
    if bin_path is None:
        raise FileNotFoundError("native stems-split binary not found")
    model_path = find_native_model(model)
    if model_path is None:
        raise FileNotFoundError(f"native GGUF model for {model!r} not found in {native_models_dir()}")

    src_p = Path(src)
    dest_p = Path(dest)
    dest_p.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="hypnomix-stems-") as td:
        wav_in = _prepare_wav_input(src_p, Path(td))
        cmd = [
            str(bin_path),
            "--model", str(model_path),
            "--input", str(wav_in),
            "--out", str(dest_p),
            "--float32",
        ]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            **tools.no_window_kwargs(),
        )

        stderr_tail = []

        def _drain_stderr():
            assert proc.stderr is not None
            buf = ""
            while True:
                ch = proc.stderr.read(1)
                if not ch:
                    break
                if ch in ("\r", "\n"):
                    line = buf.strip()
                    buf = ""
                    if not line:
                        continue
                    stderr_tail.append(line)
                    if len(stderr_tail) > 40:
                        del stderr_tail[:-40]
                    if progress_cb is not None:
                        m = _SEG_RE.search(line)
                        if m:
                            cur, tot = int(m.group(1)), max(1, int(m.group(2)))
                            frac = 0.30 + 0.55 * min(1.0, cur / float(tot))
                            try:
                                progress_cb(frac, "running")
                            except Exception:
                                pass
                else:
                    buf += ch
            if buf.strip():
                stderr_tail.append(buf.strip())

        t_err = threading.Thread(target=_drain_stderr, daemon=True)
        t_err.start()

        stdout_chunks = []

        def _drain_stdout():
            assert proc.stdout is not None
            stdout_chunks.append(proc.stdout.read())

        t_out = threading.Thread(target=_drain_stdout, daemon=True)
        t_out.start()

        cancelled = False
        try:
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break
                time.sleep(0.1)
        finally:
            tools.stop_process(proc)         # does nothing when it has ended by itself
            # Both pipes end when the last process that writes to them is gone, so its stem files are closed by then too
            for reader, pipe in ((t_err, proc.stderr), (t_out, proc.stdout)):
                reader.join(timeout=2.0)
                if not reader.is_alive():   # closing a pipe that is still being read would wait for the reader
                    pipe.close()

        if cancelled or (cancel_event is not None and cancel_event.is_set()):
            raise RuntimeError(CANCELLED_MESSAGE)
        if proc.returncode != 0:
            err_msg = " | ".join(stderr_tail[-4:]) or f"exit code {proc.returncode}"
            raise RuntimeError(f"stems-split failed ({err_msg})")

        out = {}
        # stems-split prints one written WAV path per line on stdout; also scan dest_p.
        listed = [Path(line.strip()) for line in "".join(stdout_chunks).splitlines() if line.strip()]
        candidates = [p for p in listed if p.is_file() and p.suffix.lower() == ".wav"]
        if not candidates:
            candidates = sorted(p for p in dest_p.glob("*.wav") if p.is_file())
        for p in candidates:
            renamed = _rename_stem_capitalized(p)
            out[renamed.stem] = renamed
        if not out:
            raise RuntimeError("stems-split completed without writing any WAV stems")
        return out


def _stem_fission_missing_error() -> ImportError:
    if sys.version_info < (3, 11):
        return ImportError(
            "Stem Fission requires Python 3.11 or newer. Open Setup → Extras → Stem Fission "
            "in the HypnoDAW / HypnoMix installer (Python 3.11+) to install it."
        )
    return ImportError(
        "Stem Fission is not installed. Open Setup → Extras → Stem Fission (Python 3.11+) "
        "to install it, or run: uv pip install -e \".[stem-fission]\""
    )


def _normalize_fission_stems(model: str, stems) -> "list[str] | None":
    if stems is None:
        return None
    if isinstance(stems, str):
        items = [stems]
    else:
        items = list(stems)
    if not items:
        return None
    valid = STEM_FISSION_VALID_STEMS[model]
    out: list[str] = []
    for raw in items:
        key = str(raw or "").strip().lower()
        if not key:
            continue
        if key not in valid:
            raise ValueError(
                f"invalid stem {raw!r} for {model!r}; expected a subset of: {', '.join(valid)}"
            )
        if key not in out:
            out.append(key)
    return out or None


def separate_to_stem_fission(
    src,
    dest,
    model="fission_fast",
    *,
    stems=None,
    weights_dir=None,
    cancel_event=None,
    progress_cb=None,
):
    """Split one audio file using Meta Stem Fission (MIT code + MIT weights).

    Supports ``fission_fast`` (``v1-Small``), ``fission_studio`` (``v1-Large``), and
    ``fission_dereverb`` (``dereverb-v1-Large``). Passing ``stems=["vocals"]`` skips unused
    networks on ``v1-Large`` (~3x faster). Weights are stored under ``weights_dir`` (defaulting
    to ``stem_fission_weights_dir()``) and are never downloaded until this function is called.
    """
    if model not in STEM_FISSION_MODELS:
        raise ValueError(
            f"unknown Stem Fission model {model!r}; expected one of: {', '.join(STEM_FISSION_MODELS)}"
        )

    sf_model = STEM_FISSION_MODELS[model]
    want_stems = _normalize_fission_stems(model, stems)

    if weights_dir is not None:
        wdir = _validate_dir_path(str(weights_dir), "weights_dir")
    else:
        wdir = stem_fission_weights_dir()

    def _check_cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError(CANCELLED_MESSAGE)

    def _step(frac: float):
        _check_cancel()
        if progress_cb is not None:
            try:
                progress_cb(frac, "running")
            except Exception:
                pass

    _check_cancel()

    runner_pref = os.environ.get("HYPNOMIX_STEM_FISSION_RUNNER", "auto").strip().lower()
    use_python = runner_pref != "cli" and stem_fission_python_installed()
    cli_path = None if use_python else find_stem_fission_cli()

    if not use_python and cli_path is None:
        raise _stem_fission_missing_error()

    src_p = Path(src)
    dest_p = Path(dest)
    dest_p.mkdir(parents=True, exist_ok=True)
    wdir.mkdir(parents=True, exist_ok=True)

    if use_python:
        _step(0.32)
        try:
            import stem_fission
        except ImportError as exc:
            raise _stem_fission_missing_error() from exc

        _step(0.38)
        load_kwargs = {"weights_dir": str(wdir)}
        if want_stems:
            load_kwargs["stems"] = list(want_stems)
        separator = stem_fission.StemSeparator.from_pretrained(sf_model, **load_kwargs)
        _step(0.48)
        waveform, sample_rate = stem_fission.load_audio(str(src_p))
        _step(0.55)
        separated = separator.separate(waveform, sample_rate)
        _step(0.82)

        with tempfile.TemporaryDirectory(prefix="hypnomix-fission-") as td:
            td_p = Path(td)
            staged: list[Path] = []
            for raw_name, stem_wav in (separated or {}).items():
                _check_cancel()
                stem_key = str(raw_name).strip().lower()
                if want_stems and stem_key not in want_stems:
                    continue
                tmp_wav = td_p / f"{stem_key.capitalize()}.wav"
                stem_fission.save_wav(str(tmp_wav), stem_wav, sample_rate)
                if tmp_wav.is_file():
                    staged.append(tmp_wav)
            _check_cancel()
            out = {}
            for tmp_wav in staged:
                target = dest_p / tmp_wav.name
                shutil.move(str(tmp_wav), str(target))
                out[target.stem] = target
        if not out:
            raise RuntimeError(f"Stem Fission ({sf_model}) completed without writing any WAV stems")
        _step(0.88)
        return out

    # CLI subprocess fallback (`stem-fission --model ... --weights-dir ... --output-dir ... -- <abs-src>`)
    assert cli_path is not None
    src_resolved = str(src_p.resolve())
    with tempfile.TemporaryDirectory(prefix="hypnomix-fission-") as td:
        tmp_out = Path(td) / "out"
        tmp_out.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(cli_path),
            "--model", sf_model,
            "--weights-dir", str(wdir),
            "--output-dir", str(tmp_out),
        ]
        if want_stems:
            cmd += ["--stems", *want_stems]
        cmd += ["--", src_resolved]

        _step(0.35)
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            **tools.no_window_kwargs(),
        )

        stderr_tail: list[str] = []

        def _drain_stderr():
            assert proc.stderr is not None
            for line in proc.stderr:
                s = line.strip()
                if not s:
                    continue
                stderr_tail.append(s)
                if len(stderr_tail) > 40:
                    del stderr_tail[:-40]

        def _drain_stdout():
            assert proc.stdout is not None
            proc.stdout.read()

        t_err = threading.Thread(target=_drain_stderr, daemon=True)
        t_out = threading.Thread(target=_drain_stdout, daemon=True)
        t_err.start()
        t_out.start()

        cancelled = False
        try:
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break
                time.sleep(0.1)
        finally:
            tools.stop_process(proc)
            for reader, pipe in ((t_err, proc.stderr), (t_out, proc.stdout)):
                reader.join(timeout=2.0)
                if not reader.is_alive():
                    pipe.close()

        if cancelled or (cancel_event is not None and cancel_event.is_set()):
            raise RuntimeError(CANCELLED_MESSAGE)
        if proc.returncode != 0:
            err_msg = " | ".join(stderr_tail[-4:]) or f"exit code {proc.returncode}"
            raise RuntimeError(f"stem-fission failed ({err_msg})")

        candidates = sorted(p for p in tmp_out.rglob("*.wav") if p.is_file())
        out = {}
        for p in candidates:
            stem_key = p.stem.strip().lower()
            if want_stems and stem_key not in want_stems:
                continue
            target = dest_p / f"{stem_key.capitalize()}.wav"
            shutil.move(str(p), str(target))
            out[target.stem] = target
        if not out:
            raise RuntimeError(f"stem-fission ({sf_model}) completed without writing any WAV stems")
        _step(0.88)
        return out


def separate_to(src, dest, model="4stem", *, stems=None, weights_dir=None, cancel_event=None, progress_cb=None):
    """Split one file into stems in `dest` (Vocals.wav, Drums.wav, ...). Returns {name: path}.

    Uses Meta Stem Fission when `model` is one of `fission_fast`, `fission_studio`, or
    `fission_dereverb`. For all other models, uses native `stems-split` (stems.cpp) automatically
    when installed and falls back to the optional Python `ml` extra (`audio-separator`) otherwise.
    `model` is any key of MODELS, the second-step models included.

    Setting `cancel_event` ends subprocess runners at once. Python runners check `cancel_event`
    between steps (loading, splitting, writing).
    """
    if model not in MODELS:
        raise ValueError(f"unknown stem model {model!r}; expected one of: {', '.join(MODELS)}")
    if model in STEM_FISSION_MODELS:
        return separate_to_stem_fission(
            src,
            dest,
            model=model,
            stems=stems,
            weights_dir=weights_dir,
            cancel_event=cancel_event,
            progress_cb=progress_cb,
        )
    backend = os.environ.get("HYPNOMIX_STEMS_BACKEND", "auto").strip().lower()
    if backend != "python" and native_available(model):
        return separate_to_native(src, dest, model=model, cancel_event=cancel_event, progress_cb=progress_cb)
    if backend == "native":
        raise RuntimeError(
            f"HYPNOMIX_STEMS_BACKEND=native requested, but stems-split or GGUF model for {model!r} "
            f"is missing (expected in {native_models_dir()})"
        )

    def _step(frac):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError(CANCELLED_MESSAGE)
        if progress_cb is not None:
            try:
                progress_cb(frac, "running")
            except Exception:
                pass

    import logging
    try:
        from audio_separator.separator import Separator
    except ImportError as e:
        from hypnomix.extras import hint
        raise ImportError(f"stem separation: {hint('ml')} (or give stems you already have with --stems DIR)") from e
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    sep = Separator(model_file_dir=str(MODEL_DIR), output_dir=str(dest), output_format="WAV", log_level=logging.WARNING)
    _step(0.35)
    sep.load_model(model_filename=MODELS[model])
    _step(0.45)
    written = sep.separate(str(src))
    _step(0.85)
    out = {}
    for o in written:
        p = Path(o) if Path(o).is_absolute() else dest / o
        m = re.search(r"_\(([^)]+)\)_", p.name) or re.search(r"\(([^)]+)\)", p.name)
        new = dest / f"{(m.group(1) if m else p.stem).capitalize()}.wav"
        p.replace(new)
        out[new.stem] = new
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--model", choices=MIX_MODELS, default="4stem")
    ap.add_argument("--stems", nargs="+", default=None,
                    help="optional stem subset for Stem Fission (e.g. --stems vocals; ~3x faster with fission_studio)")
    ap.add_argument("--weights-dir", default=None,
                    help="override weights directory for Stem Fission (default: ~/.hypnomix/models/stem-fission)")
    ap.add_argument("--out", default="stems", help="stems go to <out>/<song>/ (or <out>/<song> (<model>)/ if not 4stem)")
    a = ap.parse_args()

    for f in a.files:
        src = Path(f)
        dest = Path(a.out) / (src.stem if a.model == "4stem" else f"{src.stem} ({a.model})")
        t = time.time()
        try:
            kwargs = {}
            if a.stems:
                kwargs["stems"] = a.stems
            if a.weights_dir:
                kwargs["weights_dir"] = a.weights_dir
            out = separate_to(str(src), str(dest), model=a.model, **kwargs)
        except ImportError as exc:
            sys.exit(str(exc))
        print(f"{src.name}: {', '.join(sorted(out))} → {dest}  ({time.time() - t:.0f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
