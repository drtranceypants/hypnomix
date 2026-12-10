"""Multi-format audio detection and lossless WAV transcoding helpers.

Keeps one canonical list of audio extensions shared across First Pass scanning,
file pickers, DAW drag-and-drop uploads, and native path imports:

  NATIVE_ENGINE_AUDIO_EXT   formats the audio engine and soundfile read directly
  TRANSCODE_AUDIO_EXT       formats decoded to lossless PCM WAV via ffmpeg
  ALL_AUDIO_EXT             every supported audio extension
  PICKER_AUDIO_EXTS         sorted extension tuple without leading dots

Source files are NEVER modified or overwritten; transcoded WAV copies are always
written into a caller-supplied scratch, upload, or scan subfolder with atomic
replace and automatic cleanup of partial outputs on error.
"""
from __future__ import annotations

import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

from hypnomix.core import tools

NATIVE_ENGINE_AUDIO_EXT = frozenset({
    ".wav", ".wave", ".bwf", ".aif", ".aiff", ".aifc",
    ".flac", ".mp3", ".ogg", ".oga", ".caf", ".w64", ".rf64",
})

TRANSCODE_AUDIO_EXT = frozenset({
    ".m4a", ".m4b", ".m4p", ".aac", ".opus", ".wma", ".alac",
    ".mp4", ".mov", ".webm", ".amr", ".ac3", ".wv", ".ape", ".mpc", ".mka",
})

ALL_AUDIO_EXT = NATIVE_ENGINE_AUDIO_EXT | TRANSCODE_AUDIO_EXT

PICKER_AUDIO_EXTS = tuple(sorted(e.lstrip(".") for e in ALL_AUDIO_EXT))

FFMPEG_TIMEOUT = 1800

_BIT_DEPTH_CODECS = {
    16: "pcm_s16le",
    24: "pcm_s24le",
    32: "pcm_f32le",
}

_WIN_RESERVED_STEMS = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

_SAFE_STEM_BAD_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def is_audio_file(name_or_path) -> bool:
    """Return True when `name_or_path` has an extension in ALL_AUDIO_EXT."""
    if not name_or_path:
        return False
    try:
        ext = Path(str(name_or_path)).suffix.lower()
    except (TypeError, ValueError):
        return False
    return ext in ALL_AUDIO_EXT


def needs_transcode(name_or_path) -> bool:
    """Return True when `name_or_path` needs ffmpeg transcoding before engine/libsndfile use."""
    if not name_or_path:
        return False
    try:
        ext = Path(str(name_or_path)).suffix.lower()
    except (TypeError, ValueError):
        return False
    return ext in TRANSCODE_AUDIO_EXT


def is_native_engine_audio(name_or_path) -> bool:
    """Return True when `name_or_path` is natively readable by the engine."""
    if not name_or_path:
        return False
    try:
        ext = Path(str(name_or_path)).suffix.lower()
    except (TypeError, ValueError):
        return False
    return ext in NATIVE_ENGINE_AUDIO_EXT


def _ffmpeg_install_hint() -> str:
    sysname = platform.system()
    if sysname == "Darwin":
        return "install it with `brew install ffmpeg`"
    if sysname == "Windows":
        return "install ffmpeg and add it to your PATH (or use the HypnoMix installer, which bundles ffmpeg)"
    return "install ffmpeg with your package manager"


def find_ffmpeg() -> str | None:
    """Locate a working `ffmpeg` executable on macOS, Windows, or Linux, or return None."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe

    # Bundled next to Python or inside the macOS app bundle (GUI launches may have a minimal PATH)
    bin_name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    py_dir = Path(sys.executable).resolve().parent
    candidates = [py_dir / bin_name, py_dir.parent / "bin" / bin_name]
    for parent in py_dir.parents:
        if parent.name == "Contents" and parent.parent.suffix == ".app":
            candidates.extend([
                parent / "Resources" / "bin" / bin_name,
                parent / "Resources" / bin_name,
                parent / "MacOS" / bin_name,
            ])
            break
    if sys.platform == "darwin":
        candidates.extend([
            Path("/opt/homebrew/bin/ffmpeg"),
            Path("/usr/local/bin/ffmpeg"),
        ])
    for cand in candidates:
        try:
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand)
        except OSError:
            continue

    # Optional imageio_ffmpeg package fallback
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        if ff and Path(ff).is_file():
            return str(ff)
    except Exception:
        pass
    return None


def _safe_stem(src: Path) -> str:
    """Sanitize a source filename's stem so the output WAV name is safe across macOS and Windows."""
    raw_name = Path(str(src).replace("\\", "/")).name
    stem = Path(raw_name).stem
    stem = _SAFE_STEM_BAD_RE.sub("-", stem).strip().rstrip(" .")
    while ".." in stem:
        stem = stem.replace("..", "-")
    stem = stem.strip(" .")
    if not stem:
        stem = "audio"
    if stem.split(".", 1)[0].upper() in _WIN_RESERVED_STEMS:
        stem = f"audio-{stem}"
    if len(stem) > 180:
        stem = stem[:180].rstrip(" .") or "audio"
    return stem


def _summarize_ffmpeg_error(stderr_text: str, filename: str) -> str:
    """Convert raw ffmpeg stderr into a clear, single-sentence plain-English reason."""
    low = (stderr_text or "").lower()
    if (
        "matches no streams" in low
        or "does not contain any stream" in low
        or "output file #0 does not contain any stream" in low
        or "no audio" in low
    ):
        return f"could not convert '{filename}': the file has no audio stream"
    if "invalid data found" in low or "moov atom not found" in low or "corrupt" in low:
        return f"could not convert '{filename}': the file is damaged or not a readable audio file"
    if "permission denied" in low:
        return f"could not convert '{filename}': permission was denied while reading the file"
    lines = [ln.strip() for ln in (stderr_text or "").splitlines() if ln.strip()]
    detail = lines[-1] if lines else "ffmpeg failed"
    if len(detail) > 140:
        detail = detail[:139].rstrip() + "…"
    return f"could not convert '{filename}': {detail}"


def transcode_to_wav(
    src: Path,
    out_dir: Path,
    *,
    bit_depth: int = 24,
    timeout: int = FFMPEG_TIMEOUT,
) -> Path:
    """Transcode an audio file to lossless PCM WAV in `out_dir`, preserving stem, sample rate, and channels.

    Never modifies or overwrites `src`. Writes atomically via a temporary sibling file inside `out_dir`
    and cleans up partial outputs on failure. Raises `RuntimeError` with a plain-English message if
    `ffmpeg` is missing, times out, fails, or the source has no audio stream.
    """
    codec = _BIT_DEPTH_CODECS.get(int(bit_depth))
    if codec is None:
        raise ValueError(f"unsupported bit depth: {bit_depth} (expected 16, 24, or 32)")

    src_p = Path(src).expanduser()
    if not src_p.exists():
        raise RuntimeError(f"audio file not found: {src_p}")
    if src_p.is_dir():
        raise RuntimeError(f"expected an audio file, not a folder: {src_p}")

    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError(
            f"cannot convert '{src_p.name}' because ffmpeg is not installed: {_ffmpeg_install_hint()}"
        )

    out_root = Path(out_dir).expanduser()
    out_root.mkdir(parents=True, exist_ok=True)
    out_root_res = out_root.resolve()
    src_res = src_p.resolve()

    stem = _safe_stem(src_p)
    dest = (out_root_res / f"{stem}.wav").resolve()
    if out_root_res not in dest.parents:
        raise RuntimeError(f"unsafe output filename derived from '{src_p.name}'")

    # Never overwrite the original source file even if out_dir == src.parent
    if dest == src_res:
        dest = (out_root_res / f"{stem} (converted).wav").resolve()

    tmp_path = out_root_res / f".{stem}.{secrets.token_hex(4)}.part.wav"
    cmd = [
        ff, "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
        "-protocol_whitelist", "file",
        "-i", str(src_res),
        "-vn", "-sn", "-dn",
        "-map", "0:a:0",
        "-c:a", codec,
        "-f", "wav",
        str(tmp_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            **tools.no_window_kwargs(),
        )
    except subprocess.TimeoutExpired as exc:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"converting '{src_p.name}' took longer than {max(1, timeout // 60)} minutes and was stopped"
        ) from exc
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"could not run ffmpeg to convert '{src_p.name}': {exc}") from exc

    if proc.returncode != 0:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(_summarize_ffmpeg_error(proc.stderr or proc.stdout or "", src_p.name))

    try:
        if not tmp_path.is_file() or tmp_path.stat().st_size <= 44:
            raise RuntimeError(f"could not convert '{src_p.name}': the file has no audio stream")
        import soundfile as sf
        info = sf.info(str(tmp_path))
        if info.frames <= 0 or info.channels <= 0:
            raise RuntimeError(f"could not convert '{src_p.name}': the file contains no audio samples")
        os.replace(str(tmp_path), str(dest))
    except RuntimeError:
        tmp_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"could not verify converted audio for '{src_p.name}': {exc}") from exc

    return dest


def ensure_engine_readable(path: Path, scratch_dir: Path, *, bit_depth: int = 24) -> Path:
    """Return a path the audio engine can read directly.

    - Formats in `NATIVE_ENGINE_AUDIO_EXT` are returned untouched (zero overhead).
    - Formats in `TRANSCODE_AUDIO_EXT` are transcoded to lossless PCM WAV inside `scratch_dir`.
    - Non-audio paths raise `ValueError`.
    """
    p = Path(path)
    ext = p.suffix.lower()
    if ext in NATIVE_ENGINE_AUDIO_EXT:
        return p
    if ext in TRANSCODE_AUDIO_EXT:
        return transcode_to_wav(p, Path(scratch_dir), bit_depth=bit_depth)
    raise ValueError(f"unsupported audio format: {p.name or str(p)}")
