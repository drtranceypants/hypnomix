"""Turn a folder of raw 32-bit float stem WAVs (all starting at the same sample, written by any backend) into
delivered files with consistent naming, tail handling, sample-rate conversion, bit depth, dither and a `stems.json`
manifest.

Public entry point:
    finish(raw_dir, out_dir, opts=None) -> dict

`opts` is a dict (or object with matching attributes):
    pattern       filename template using {n} (1-based track index), {track}, {group}, {mode}, {song}
                  (default "{n:02d} - {track}")
    sample_rate   target sample rate in Hz, resampled with scipy.signal.resample_poly (default None = keep)
    bit_depth     "16", "24", or "32f" (also accepts ints 16, 24, 32; default "24")
    dither        "none" or "tpdf" (only applied below 32f; default "tpdf" for 16-bit, "none" otherwise)
    tail          None (keep full length), fixed seconds (float >= 0), or "auto".
                  Both trim modes measure the summed stems in 20 ms blocks. Fixed seconds keeps that many seconds
                  past the last block at or above -90 dBFS (0 cuts right there: anything left is below -90 dBFS,
                  and shorter stems are padded with silence). "auto" keeps until the sum has stayed below -90 dBFS
                  for 1 s, but never more than max_tail_s past the last block at or above -60 dBFS, so a steady
                  noise floor or hum between -90 and -60 dBFS cannot keep a long run of near-silence.
    max_tail_s    cap in seconds for the auto tail, counted from the last block at or above -60 dBFS (default 30.0)
    mono_if_mono  write a 1-channel WAV when L and R are identical (default False)
    mix           optional path to a mix WAV for a sum / null check (reuses engineer/versions.py)
    song          song name for {song} and the manifest (default: raw_dir's folder name)
    daw           DAW name for the manifest (default "")
    group         default group name when per-track metadata does not specify one (default "")
    mode          default stem mode: "dry", "fx", "fader", or "sends" (default "dry")
    start_offset  default start offset in seconds (default 0.0)
    tracks        optional per-track metadata: dict keyed by raw filename or stem, or list aligned with sorted files

Nothing existing is ever overwritten: if `out_dir` already holds any file this run would write (including
`stems.json`), `finish` refuses with StemFinishError before writing anything. A missing mix, an unreadable stem
and a bad option are refused before anything is written too; if a write fails part way, the files this run
wrote are removed again (and the folder, if this run made it and it is empty).

`start_offset_s` in the manifest is metadata passed in (opts, `tracks` or a `meta.json` sidecar): the raw stems
all start at the same sample and are not shifted.
"""
from __future__ import annotations

from fractions import Fraction
import json
from pathlib import Path
import re

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from hypnomix.core import dsp
from hypnomix.engineer import versions


VALID_MODES = ("dry", "fx", "fader", "sends")
TAIL_THRESHOLD_DB = -90.0
TAIL_CAP_FROM_DB = -60.0
TAIL_HOLD_S = 1.0
DEFAULT_MAX_TAIL_S = 30.0
MONO_TOL = 1e-6


class StemFinishError(Exception):
    """Something the caller or user must fix. The message is plain words."""


def safe_name(text: str, fallback: str = "stem") -> str:
    """Filesystem-safe filename component (same character set as render.py and versions.py)."""
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", str(text))
    s = s.strip().strip(".").strip()
    return s or fallback


def _get_opt(opts, key, default=None):
    if opts is None:
        return default
    if isinstance(opts, dict):
        return opts.get(key, default)
    return getattr(opts, key, default)


def _norm_bit_depth(val) -> tuple[str, int]:
    """Return (label, bits) where label is '16', '24', or '32f' and bits is 16, 24, or 32."""
    if val is None:
        return "24", 24
    s = str(val).strip().lower()
    if s in ("16", "16bit", "pcm_16"):
        return "16", 16
    if s in ("24", "24bit", "pcm_24"):
        return "24", 24
    if s in ("32", "32f", "32float", "float"):
        return "32f", 32
    raise StemFinishError(f"unsupported bit_depth {val!r}: choose 16, 24, or 32f")


def _norm_dither(val, bit_label: str) -> str:
    """Return effective dither ('none' or 'tpdf'). Dither is never applied at 32f."""
    if bit_label == "32f":
        return "none"
    if val is None:
        return "tpdf" if bit_label == "16" else "none"
    s = str(val).strip().lower()
    if s in ("none", "off", "false", ""):
        return "none"
    if s == "tpdf":
        return "tpdf"
    raise StemFinishError(f"unsupported dither {val!r}: choose none or tpdf")


def _resample(y: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Resample (samples, channels) float64 audio using scipy.signal.resample_poly."""
    if src_sr == dst_sr:
        return y
    ratio = Fraction(int(dst_sr), int(src_sr)).limit_denominator(2000)
    return np.asarray(resample_poly(y, ratio.numerator, ratio.denominator, axis=0), dtype=np.float64)


def _list_raw_stems(raw_dir: Path) -> list[Path]:
    if not raw_dir.exists():
        raise StemFinishError(f"{raw_dir}: no such folder")
    if not raw_dir.is_dir():
        raise StemFinishError(f"{raw_dir} is a file, not a folder of stems")
    files = sorted(
        p for p in raw_dir.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in dsp.AUDIO_EXT
    )
    if not files:
        raise StemFinishError(f"no audio stems found in {raw_dir}")
    return files


def _load_sidecar_meta(raw_dir: Path) -> dict:
    for name in ("meta.json", "raw.json"):
        p = raw_dir / name
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except (OSError, ValueError):
                pass
    return {}


def _track_meta(path: Path, idx: int, opts, sidecar: dict) -> dict:
    """Resolve per-stem metadata from opts['tracks'], sidecar JSON, and defaults."""
    tracks_opt = _get_opt(opts, "tracks")
    entry = {}
    if isinstance(tracks_opt, dict):
        entry = tracks_opt.get(path.name) or tracks_opt.get(path.stem) or {}
    elif isinstance(tracks_opt, (list, tuple)) and idx < len(tracks_opt):
        if isinstance(tracks_opt[idx], dict):
            entry = tracks_opt[idx]
    if not entry and isinstance(sidecar.get("tracks"), dict):
        entry = sidecar["tracks"].get(path.name) or sidecar["tracks"].get(path.stem) or {}
    elif not entry and isinstance(sidecar.get("tracks"), list) and idx < len(sidecar["tracks"]):
        if isinstance(sidecar["tracks"][idx], dict):
            entry = sidecar["tracks"][idx]

    mode = str(entry.get("mode") or _get_opt(opts, "mode") or sidecar.get("mode") or "dry").strip().lower()
    if mode not in VALID_MODES:
        raise StemFinishError(f"unsupported stem mode {mode!r}: choose one of {', '.join(VALID_MODES)}")

    return {
        "n": int(entry.get("n", idx + 1)),
        "track": str(entry.get("track") or path.stem),
        "group": str(entry.get("group") if "group" in entry else (_get_opt(opts, "group") or sidecar.get("group") or "")),
        "mode": mode,
        "daw": str(entry.get("daw") or _get_opt(opts, "daw") or sidecar.get("daw") or ""),
        "start_offset_s": float(
            entry.get("start_offset_s", entry.get("start_offset", _get_opt(opts, "start_offset", sidecar.get("start_offset_s", 0.0))))
        ),
    }


def _format_stem_name(pattern: str, meta: dict, song: str) -> str:
    tokens = {
        "n": meta["n"],
        "track": safe_name(meta["track"], "track"),
        "group": safe_name(meta["group"], "") if meta["group"] else "",
        "mode": safe_name(meta["mode"], "dry"),
        "song": safe_name(song, "song"),
    }
    try:
        rendered = pattern.format(**tokens)
    except (KeyError, ValueError, IndexError, AttributeError, TypeError) as e:
        raise StemFinishError(f"invalid naming pattern {pattern!r}: {e}") from e
    if rendered.lower().endswith(".wav"):
        rendered = rendered[:-4]
    fallback = f"stem-{meta['n']}"
    return f"{safe_name(rendered, fallback)}.wav"


def _plan_names(raw_files: list[Path], metas: list[dict], pattern: str, song: str) -> list[str]:
    """Build unique, filesystem-safe output filenames for every stem in this run."""
    used: set[str] = set()
    names: list[str] = []
    for meta in metas:
        base = _format_stem_name(pattern, meta, song)
        cand = base
        stem = base[:-4]
        k = 2
        while cand.lower() in used:
            cand = f"{stem} {k}.wav"
            k += 1
        used.add(cand.lower())
        names.append(cand)
    return names


def _check_out_dir(out_dir: Path, planned_names: list[str]) -> None:
    """Refuse if out_dir already holds any file we would write (including stems.json)."""
    if out_dir.exists() and not out_dir.is_dir():
        raise StemFinishError(f"{out_dir} is a file, not a folder")
    if not out_dir.exists():
        return
    targets = list(planned_names) + ["stems.json"]
    for name in targets:
        p = out_dir / name
        if p.exists() or p.is_symlink():
            raise StemFinishError(
                f"{p} already exists: choose a new output folder (nothing is ever overwritten)"
            )


def _last_active_sample(total: np.ndarray, sr: int, threshold_db: float = TAIL_THRESHOLD_DB) -> int:
    """Index (exclusive) of the last sample where a 20 ms block of `total` is at or above threshold_db."""
    n = len(total)
    if n == 0:
        return 0
    block = max(1, int(round(0.02 * sr)))
    n_blocks = (n + block - 1) // block
    thresh_lin = 10.0 ** (threshold_db / 20.0)
    last_active = 0
    for b in range(n_blocks):
        lo = b * block
        hi = min(n, lo + block)
        seg = total[lo:hi]
        rms = float(np.sqrt(np.mean(seg ** 2)))
        if rms >= thresh_lin:
            last_active = hi
    return last_active


def _target_length(total: np.ndarray, sr: int, tail, max_tail_s: float) -> int:
    """Compute the delivered sample count for all stems from the summed stereo audio."""
    n = len(total)
    if tail is None:
        return n
    if isinstance(tail, str):
        if tail.strip().lower() != "auto":
            raise StemFinishError(f"unsupported tail mode {tail!r}: use a number of seconds or 'auto'")
        last = _last_active_sample(total, sr, TAIL_THRESHOLD_DB)
        audible = _last_active_sample(total, sr, TAIL_CAP_FROM_DB)
        hold = int(round(TAIL_HOLD_S * sr))
        cap = int(round(max(0.0, float(max_tail_s)) * sr))
        keep = min(n, last + hold, audible + cap)
        return max(1, keep) if n > 0 else 0
    try:
        tail_s = float(tail)
    except (TypeError, ValueError) as e:
        raise StemFinishError(f"unsupported tail mode {tail!r}: use a number of seconds or 'auto'") from e
    if tail_s < 0:
        raise StemFinishError(f"tail seconds must be >= 0 (got {tail_s})")
    last = _last_active_sample(total, sr, TAIL_THRESHOLD_DB)
    keep = last + int(round(tail_s * sr))
    return max(1, keep) if n > 0 else 0


def _fit_length(y: np.ndarray, target_n: int) -> np.ndarray:
    if len(y) == target_n:
        return y
    if len(y) > target_n:
        return y[:target_n]
    pad = np.zeros((target_n - len(y), y.shape[1]), dtype=np.float64)
    return np.concatenate([y, pad], axis=0)


def _is_mono_content(y: np.ndarray) -> bool:
    if y.shape[1] == 1:
        return True
    return bool(np.max(np.abs(y[:, 0] - y[:, 1])) <= MONO_TOL)


def _write_stem(path: Path, y: np.ndarray, sr: int, bits: int, dither: str) -> np.ndarray:
    """Quantise (with optional TPDF dither below 32f) and write WAV. Returns the exact written audio."""
    if bits == 32:
        out_y = np.asarray(y, dtype=np.float32)
        sf.write(str(path), out_y, sr, subtype="FLOAT")
        return out_y.astype(np.float64)
    q_kind = "tpdf" if dither == "tpdf" else "off"
    q = dsp.quantise(y, bits, kind=q_kind)
    sub = "PCM_16" if bits == 16 else "PCM_24"
    sf.write(str(path), q, sr, subtype=sub)
    return q


def finish(raw_dir, out_dir, opts=None) -> dict:
    """Turn raw 32-bit float stem WAVs in `raw_dir` into delivered stems + `stems.json` in `out_dir`."""
    raw_path = Path(raw_dir).expanduser()
    out_path = Path(out_dir).expanduser()

    raw_files = _list_raw_stems(raw_path)
    sidecar = _load_sidecar_meta(raw_path)

    pattern = _get_opt(opts, "pattern") or "{n:02d} - {track}"
    target_sr_opt = _get_opt(opts, "sample_rate")
    bit_label, bits = _norm_bit_depth(_get_opt(opts, "bit_depth", "24"))
    dither = _norm_dither(_get_opt(opts, "dither"), bit_label)
    tail = _get_opt(opts, "tail")
    try:
        max_tail_s = float(_get_opt(opts, "max_tail_s", DEFAULT_MAX_TAIL_S))
    except (TypeError, ValueError) as e:
        raise StemFinishError("max_tail_s must be a number of seconds") from e
    mono_if_mono = bool(_get_opt(opts, "mono_if_mono", False))
    mix_opt = _get_opt(opts, "mix")
    song = str(_get_opt(opts, "song") or sidecar.get("song") or raw_path.resolve().name)
    daw = str(_get_opt(opts, "daw") or sidecar.get("daw") or "")

    metas = [_track_meta(p, i, opts, sidecar) for i, p in enumerate(raw_files)]
    planned_names = _plan_names(raw_files, metas, pattern, song)
    _check_out_dir(out_path, planned_names)

    mix_path = None
    if mix_opt is not None:
        mix_path = Path(mix_opt).expanduser()
        if not mix_path.is_file():
            raise StemFinishError(f"mix file not found: {mix_path}")

    # Load all raw stems (float64, 2D)
    loaded: list[tuple[np.ndarray, int]] = []
    src_sr0: int | None = None
    for p in raw_files:
        try:
            y, sr = dsp.load(p)
        except dsp.AudioReadError as e:
            raise StemFinishError(str(e)) from e
        if src_sr0 is None:
            src_sr0 = sr
        elif target_sr_opt is None and sr != src_sr0:
            raise StemFinishError(
                f"{p.name} is {sr} Hz but {raw_files[0].name} is {src_sr0} Hz: set sample_rate or export at one rate"
            )
        loaded.append((y, sr))

    target_sr = int(target_sr_opt) if target_sr_opt is not None else int(src_sr0)

    # Resample each stem if needed
    resampled = [_resample(y, sr, target_sr) for y, sr in loaded]

    # Align lengths (all stems start at the same sample; pad shorter ones at the end)
    max_len = max(len(y) for y in resampled)
    aligned = [_fit_length(y, max_len) for y in resampled]

    # Sum in stereo for tail detection
    total_stereo = np.zeros((max_len, 2), dtype=np.float64)
    for y in aligned:
        total_stereo += dsp.stereo(y)

    final_len = _target_length(total_stereo, target_sr, tail, max_tail_s)
    trimmed = [_fit_length(y, final_len) for y in aligned]

    mix_y = None
    if mix_path is not None:
        try:
            mix_y, mix_sr = dsp.load(mix_path)
        except dsp.AudioReadError as e:
            raise StemFinishError(str(e)) from e
        mix_y = _resample(dsp.stereo(mix_y), mix_sr, target_sr)

    made_dir = not out_path.exists()
    out_path.mkdir(parents=True, exist_ok=True)
    written_paths: list[Path] = []
    try:
        manifest = _deliver(out_path, raw_files, metas, planned_names, trimmed, final_len, target_sr, bits, bit_label,
                            dither, daw, mono_if_mono, mix_y, song, tail, written_paths)
    except BaseException:
        for wp in written_paths:
            try:
                wp.unlink()
            except OSError:
                pass
        if made_dir:
            try:
                out_path.rmdir()
            except OSError:
                pass
        raise
    return manifest


def _deliver(out_path, raw_files, metas, planned_names, trimmed, final_len, target_sr, bits, bit_label, dither, daw,
             mono_if_mono, mix_y, song, tail, written_paths) -> dict:
    """Write every stem and stems.json; each path is added to `written_paths` before it is written."""
    stem_entries: list[dict] = []
    delivered_sum = np.zeros((final_len, 2), dtype=np.float64)

    for raw_file, meta, out_name, y in zip(raw_files, metas, planned_names, trimmed):
        if mono_if_mono and _is_mono_content(y):
            y_out = y[:, :1] if y.shape[1] == 1 else (0.5 * (y[:, 0] + y[:, 1]))[:, None]
        else:
            y_out = y

        written_paths.append(out_path / out_name)
        written = _write_stem(out_path / out_name, y_out, target_sr, bits, dither)
        delivered_sum += dsp.stereo(written)

        peak = round(float(dsp.sample_peak(written)), 2)
        tp = round(float(dsp.true_peak(written, target_sr)), 2)
        lv = round(float(dsp.lufs(written, target_sr)), 2)

        stem_entries.append({
            "file": out_name,
            "source": raw_file.name,
            "track": meta["track"],
            "group": meta["group"],
            "mode": meta["mode"],
            "daw": meta["daw"] or daw,
            "channels": int(written.shape[1]),
            "samples": int(len(written)),
            "length_s": round(len(written) / target_sr, 4),
            "start_offset_s": round(meta["start_offset_s"], 4),
            "sample_rate": target_sr,
            "bit_depth": bit_label,
            "dither": dither,
            "peak_dbfs": peak,
            "true_peak_dbtp": tp,
            "lufs": lv,
        })

    sum_check = None
    if mix_y is not None:
        sum_check = versions.null_test(delivered_sum, mix_y, target_sr)

    manifest = {
        "song": song,
        "daw": daw,
        "sample_rate": target_sr,
        "bit_depth": bit_label,
        "dither": dither,
        "tail": tail,
        "mono_if_mono": mono_if_mono,
        "stems": stem_entries,
        "sum_check": sum_check,
    }
    written_paths.append(out_path / "stems.json")
    (out_path / "stems.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
