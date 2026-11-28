#!/usr/bin/env python3
"""Check whether a folder of exported stems adds up (nulls) to a stereo mix.

Reads a delivered stems folder (and its stems.json, if present) plus a mix file, lines them up by
start offset, adds the stems up, subtracts that from the mix, and reports the leftover in dB both
overall and per song section. Works for stems from any DAW, including stems exported by Live,
REAPER or HypnoMix Studio.

When the stems do not null cleanly, it names the likely cause in plain words:
  - sample_rate: a stem has a different sample rate from the mix
  - offset: the stems and mix start at different points (even 1 sample off)
  - dither: 16-bit dither or quantisation noise floor (a leftover no louder than that floor)
  - level: only a flat gain difference (a master fader or trim)
  - master_chain: master-bus processing (limiting, soft clipping or compression on peaks,
    with or without makeup gain)
  - small_difference: the leftover is more than 50 dB below the mix but not a null (a gentle
    master EQ or glue, or an effect that renders slightly differently each time)
  - missing_stem: a missing stem, return or bus
  - sends_not_included: stems.json says the sends were left out of the stems
  - length: the stems and mix have different lengths
  - channels: the mix has a different channel count from the stems (a mono mix of stereo stems)

A null means the leftover is at least 90 dB below the mix. A missing, silent or unreadable mix or
stem is refused in one sentence with exit code 2.

If the stems came from source separation (or do not null), it also prints a short note that
separated stems are a fallback and will not null bit-for-bit against a mix.

Prints a short verdict and writes the result under "null_check" in stems.json inside the stems
folder (pass --no-write to skip writing stems.json). Your audio files are only read.

Usage:
    python -m hypnomix.session.stemcheck STEMS_DIR --mix MIX.wav [--bpm N] [--no-write] [--json]
"""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.core import dsp
from hypnomix.ears import compare, sections as sec_mod
from hypnomix.engineer import versions as V


class StemCheckError(Exception):
    """Something the person has to fix. The message is plain words."""


def _list_stem_files(folder, mix_path):
    d = Path(folder).expanduser()
    if not d.exists():
        raise StemCheckError(f"{d}: no such folder; check the path to the stems folder")
    if not d.is_dir():
        raise StemCheckError(f"{d} is a file, not a folder of stems")
    mix_res = Path(mix_path).expanduser().resolve()
    files = sorted(
        p for p in d.iterdir()
        if p.is_file()
        and p.suffix.lower() in dsp.AUDIO_EXT
        and not p.name.startswith(".")
        and p.resolve() != mix_res
    )
    if not files:
        raise StemCheckError(f"no audio files found in {d}")
    return files


def _read_stems_json(folder):
    p = Path(folder).expanduser() / "stems.json"
    if not p.exists():
        return None, p
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        raise StemCheckError(f"can't read {p.name} as JSON: {e}")
    if not isinstance(data, dict):
        raise StemCheckError(f"{p.name} must hold a JSON object")
    return data, p


def _audio_info(path):
    """(sample rate, frames, subtype, channels); an unreadable file is a StemCheckError."""
    try:
        info = sf.info(str(path))
        return info.samplerate, info.frames, info.subtype, info.channels
    except Exception:
        p = Path(path).expanduser()
        if not p.is_file():
            raise StemCheckError(f"{p}: no such file")
        try:
            y, sr = dsp.load(p)
        except Exception as e:
            reason = str(e).split("as audio: ", 1)[-1] if isinstance(e, dsp.AudioReadError) else "not an audio file HypnoMix can read"
            raise StemCheckError(f"can't read {p.name} as audio: {reason}")
        return sr, len(y), "", (1 if np.ndim(y) == 1 else int(np.shape(y)[1]))


def _read_audio(path):
    p = Path(path).expanduser()
    if not p.is_file():
        raise StemCheckError(f"{p}: no such file")
    try:
        y, sr = dsp.load(p)
    except Exception as e:
        reason = str(e).split("as audio: ", 1)[-1] if isinstance(e, dsp.AudioReadError) else "not an audio file HypnoMix can read"
        raise StemCheckError(f"can't read {p.name} as audio: {reason}")
    return dsp.stereo(y), sr


def _residual_db(total, mix):
    n = min(len(total), len(mix))
    if n == 0:
        return 0.0
    t, m = total[:n], mix[:n]
    mr = float(np.sqrt(np.mean(m ** 2)) + 1e-20)
    rr = float(np.sqrt(np.mean((m - t) ** 2)))
    return max(-140.0, float(20.0 * np.log10(rr / mr + 1e-20)))


def _find_exact_lag(total, mix, sr):
    """Find sample lag L such that total[n] aligns with mix[n + L].
    Checks fine lags around 0 first (catching 1-sample offsets reliably even on short audio),
    then falls back to compare.find_lag for larger offsets.
    """
    n = min(len(total), len(mix))
    if n < 64:
        return 0, 0.0
    # Fine check around 0 (+/- 64 samples) on the summed mono signal
    best_lag, best_rdb = 0, _residual_db(total, mix)
    max_fine = min(64, n // 4)
    for lag in range(-max_fine, max_fine + 1):
        if lag == 0:
            continue
        if lag > 0:
            rdb = _residual_db(total[: n - lag], mix[lag:n])
        else:
            rdb = _residual_db(total[-lag:n], mix[: n + lag])
        if rdb < best_rdb - 3.0:
            best_rdb = rdb
            best_lag = lag
    if best_lag != 0:
        return best_lag, 1.0
    try:
        lag, conf = compare.find_lag(total[:n], mix[:n], sr)
        return int(lag), float(conf)
    except Exception:
        return 0, 0.0


def _apply_lag(total, mix, lag):
    if lag > 0:
        mix = mix[lag:]
    elif lag < 0:
        total = total[-lag:]
    n = min(len(total), len(mix))
    return total[:n], mix[:n]


def _section_residuals(total_al, mix_al, sr, bpm=None, notes=None):
    """Per-section residual in dB using hypnomix.ears.sections helpers. When the section
    analysis fails, one whole-song section is returned and a note says why."""
    dur = len(mix_al) / sr
    if dur < 4.0:
        rdb = _residual_db(total_al, mix_al)
        return [{
            "n": 1,
            "label": "A",
            "start": 0.0,
            "end": round(dur, 2),
            "start_mss": sec_mod.mss(0.0),
            "end_mss": sec_mod.mss(dur),
            "residual_db": round(rdb, 1),
        }]
    try:
        import librosa
        mono = mix_al.mean(axis=1)
        if sr != sec_mod.FEAT_SR:
            mono = librosa.resample(mono, orig_sr=sr, target_sr=sec_mod.FEAT_SR)
        bars, _ = sec_mod.bar_grid(mono, sec_mod.FEAT_SR, bpm)
        F, R = sec_mod.bar_features(mono, sec_mod.FEAT_SR, bars, raw=True)
        bounds, _ = sec_mod.segment_found(F, raw=R)
        labels = sec_mod.group(F, bounds)
        edges = np.append(bars, dur)
        out = []
        for i, (a, b) in enumerate(zip(bounds[:-1], bounds[1:])):
            t0, t1 = float(edges[a]), float(edges[b])
            i0, i1 = int(t0 * sr), int(t1 * sr)
            if i1 <= i0:
                continue
            rdb = _residual_db(total_al[i0:i1], mix_al[i0:i1])
            out.append({
                "n": i + 1,
                "label": labels[i],
                "start": round(t0, 2),
                "end": round(t1, 2),
                "start_mss": sec_mod.mss(t0),
                "end_mss": sec_mod.mss(t1),
                "residual_db": round(rdb, 1),
            })
        if out:
            return out
        reason = "no sections were found"
    except Exception as e:
        reason = f"{type(e).__name__}: {e}"
    if notes is not None:
        notes.append(f"Section analysis did not work ({reason}), so the whole song is shown as one section.")
    rdb = _residual_db(total_al, mix_al)
    return [{
        "n": 1,
        "label": "A",
        "start": 0.0,
        "end": round(dur, 2),
        "start_mss": sec_mod.mss(0.0),
        "end_mss": sec_mod.mss(dur),
        "residual_db": round(rdb, 1),
    }]


def _is_master_chain_limiting(total_al, mix_al):
    """Detect master-bus limiting / soft clipping: residual is concentrated on loud peaks
    while quiet passages match closely, and the mix peaks sit below the stem sum peaks.
    A makeup gain before the limiter is fitted on the quiet passages first, so a mix that is
    louder overall and limited on its peaks is still recognised."""
    abs_t0 = np.abs(total_al)
    nonzero0 = abs_t0 > 1e-4
    if np.count_nonzero(nonzero0) < 100:
        return False
    quiet0 = nonzero0 & (abs_t0 <= float(np.percentile(abs_t0[nonzero0], 50)))
    den = float(np.sum(total_al[quiet0] ** 2))
    g = float(np.sum(mix_al[quiet0] * total_al[quiet0]) / den) if den > 0 else 1.0
    if not np.isfinite(g) or g <= 0:
        g = 1.0
    total_al = total_al * g
    abs_t = np.abs(total_al)
    abs_m = np.abs(mix_al)
    abs_r = np.abs(mix_al - total_al)
    nonzero = abs_t > 1e-4
    if np.count_nonzero(nonzero) < 100:
        return False
    p50 = float(np.percentile(abs_t[nonzero], 50))
    p98 = float(np.percentile(abs_t[nonzero], 98))
    quiet = nonzero & (abs_t <= p50)
    loud = abs_t >= p98
    if np.count_nonzero(quiet) < 20 or np.count_nonzero(loud) < 20:
        return False
    r_quiet = float(np.sqrt(np.mean(abs_r[quiet] ** 2)) + 1e-20)
    r_loud = float(np.sqrt(np.mean(abs_r[loud] ** 2)) + 1e-20)
    t_loud = float(np.sqrt(np.mean(abs_t[loud] ** 2)) + 1e-20)
    m_loud = float(np.sqrt(np.mean(abs_m[loud] ** 2)) + 1e-20)
    # Limiter / soft clipper: loud-peak residual is much larger than quiet residual (> 12 dB)
    # and the mix is attenuated on the loud peaks compared to the sum of stems.
    ratio_db = 20.0 * np.log10(r_loud / r_quiet)
    return ratio_db >= 12.0 and m_loud < t_loud * 0.999


def _is_separation_stems(meta):
    if not isinstance(meta, dict):
        return False
    if meta.get("separated") is True:
        return True
    for k in ("source", "method", "origin"):
        v = str(meta.get(k, "")).lower()
        if any(w in v for w in ("separat", "demucs", "stem-split", "split")):
            return True
    return False


SEPARATION_NOTE = (
    "Note: stems from source separation are a fallback when you only have a stereo mix; "
    "they are approximate and will not null bit-for-bit against the mix."
)


def check_stems(stems_dir, mix_path, bpm=None, write_json=True):
    """Run the sum-to-mix null check on STEMS_DIR against MIX_PATH.
    Returns a dict with verdict, cause, residual_db, aligned_residual_db, sections, notes, etc.
    Writes the result into STEMS_DIR/stems.json under 'null_check' when write_json=True.
    """
    stems_dir = Path(stems_dir).expanduser()
    mix_path = Path(mix_path).expanduser()
    files = _list_stem_files(stems_dir, mix_path)
    meta, meta_path = _read_stems_json(stems_dir)

    if not mix_path.is_file():
        raise StemCheckError(f"{mix_path}: no such file")
    mix_sr, mix_frames, mix_subtype, mix_ch = _audio_info(mix_path)

    stem_infos = {}
    stem_srs = {}
    subtypes = {mix_subtype} if mix_subtype else set()
    n_16bit = 1 if "16" in (mix_subtype or "") else 0
    max_stem_ch = 0
    for f in files:
        sr, frames, sub, ch = _audio_info(f)
        stem_infos[f.name] = {"sample_rate": sr, "frames": frames, "subtype": sub}
        stem_srs[f.name] = sr
        max_stem_ch = max(max_stem_ch, ch)
        if sub:
            subtypes.add(sub)
            if "16" in sub:
                n_16bit += 1

    # 1. Sample rate mismatch check
    bad_srs = {name: sr for name, sr in stem_srs.items() if sr != mix_sr}
    if bad_srs:
        first_name, first_sr = next(iter(bad_srs.items()))
        text = (
            f"Different sample rate: {first_name} is {first_sr} Hz while the mix is {mix_sr} Hz. "
            "Export every stem and the mix at the same sample rate."
        )
        result = {
            "verdict": "no",
            "adds_up": False,
            "cause": "sample_rate",
            "causes": ["sample_rate"],
            "text": text,
            "residual_db": None,
            "aligned_residual_db": None,
            "offset_samples": 0,
            "offset_s": 0.0,
            "mix_sr": mix_sr,
            "stem_srs": stem_srs,
            "sections": [],
            "notes": [text, SEPARATION_NOTE],
            "stems_count": len(files),
            "mix_file": mix_path.name,
        }
        if write_json:
            _write_stems_json(meta, meta_path, result)
        return result

    # 2. Load mix and sum stems
    mix, sr = _read_audio(mix_path)
    if len(files) >= 2:
        try:
            total, sr_stems, longest_s, shortest_s = V.sum_stems(files)
        except V.VersionsError as e:
            raise StemCheckError(str(e))
    else:
        total, sr_stems = _read_audio(files[0])
        longest_s = shortest_s = len(total) / sr_stems
    if len(mix) == 0 or float(np.max(np.abs(mix))) < 1e-7:
        raise StemCheckError(f"{mix_path.name} is silent; export the mix again")
    if len(total) == 0 or float(np.max(np.abs(total))) < 1e-7:
        raise StemCheckError(f"the stems in {stems_dir.name} are all silent; export them again")

    # 3. Unaligned null test (reusing engineer/versions.py)
    base = V.null_test(total, mix, sr)
    rdb = base["residual_db"]

    # 4. Align by start offset
    lag, conf = _find_exact_lag(total, mix, sr)
    total_al, mix_al = _apply_lag(total, mix, lag)
    aligned_rdb = round(_residual_db(total_al, mix_al), 1)

    # 5. Per-section residual (on aligned signals)
    sec_notes = []
    sec_list = _section_residuals(total_al, mix_al, sr, bpm=bpm, notes=sec_notes)

    # 6. Diagnose cause and verdict
    length_mismatch = abs(len(total) - len(mix)) / sr > 0.05 or (longest_s - shortest_s) > 0.05
    # 16-bit floor: TPDF dither plus rounding is about LSB/2 RMS per 16-bit file (-96.3 dBFS), and
    # the files' floors add up. Allow 12 dB on top for noise-shaped dither.
    n_al = min(len(total_al), len(mix_al))
    resid_dbfs = float(20.0 * np.log10(np.sqrt(np.mean((mix_al[:n_al] - total_al[:n_al]) ** 2)) + 1e-20)) if n_al else 0.0
    dither_floor_dbfs = 20.0 * np.log10(0.5 / 32768.0) + 10.0 * np.log10(max(1, n_16bit)) + 12.0
    has_16bit = n_16bit > 0 and resid_dbfs <= dither_floor_dbfs
    channels_differ = mix_ch != max_stem_ch
    sends_excluded = isinstance(meta, dict) and meta.get("sends_included") is False
    from_separation = _is_separation_stems(meta)

    causes = []
    verdict = base["verdict"]
    text = base["text"]
    adds_up = base["adds_up"]

    if rdb <= -90.0:
        verdict = "add up"
        adds_up = True
        cause = "none"
        text = f"The stems null against the mix ({V.db_text(rdb)} below the mix)."
    elif lag != 0 and (aligned_rdb <= -50.0 or aligned_rdb < rdb - 15.0):
        verdict = "offset"
        adds_up = False
        cause = "offset"
        causes.append("offset")
        direction = "later" if lag > 0 else "earlier"
        text = (
            f"Start offset: the mix runs {abs(lag)} sample(s) ({abs(lag) / sr * 1000:.2f} ms) {direction} "
            f"than the stems. Unaligned residual is {rdb:.1f} dB; aligned it drops to {aligned_rdb:.1f} dB."
        )
    elif has_16bit:
        verdict = "dither"
        adds_up = True
        cause = "dither"
        causes.append("dither")
        text = (
            f"16-bit dither or quantisation floor: the stems add up to the mix within {V.db_text(aligned_rdb)} "
            "(expected for 16-bit dithered stems)."
        )
    elif base["verdict"] == "level":
        verdict = "level"
        adds_up = True
        cause = "level"
        causes.append("level")
        text = base["text"]
    elif _is_master_chain_limiting(total_al, mix_al):
        verdict = "not quite" if aligned_rdb <= -15.0 else "no"
        adds_up = False
        cause = "master_chain"
        causes.append("master_chain")
        text = (
            f"Master-chain processing (limiter or soft clip on peaks): the stems do not null ({aligned_rdb:.1f} dB). "
            "Quiet passages match closely, but the mix peaks are compressed or clipped relative to the stem sum."
        )
    elif aligned_rdb <= -50.0:
        verdict = "nearly"
        adds_up = False
        cause = "small_difference"
        causes.append("small_difference")
        text = (
            f"The stems nearly null ({V.db_text(aligned_rdb)} below the mix) but not bit for bit: something small "
            "happens after the stems (a gentle master EQ or glue), or an effect renders slightly differently each time."
        )
    elif channels_differ:
        verdict = "not quite" if aligned_rdb <= -15.0 else "no"
        adds_up = False
        cause = "channels"
        causes.append("channels")
        text = (
            f"Different channel count: the mix has {mix_ch} channel(s) and the stems up to {max_stem_ch} "
            f"({aligned_rdb:.1f} dB residual). Export the mix and the stems with the same channels."
        )
    else:
        verdict = "not quite" if aligned_rdb <= -15.0 else "no"
        adds_up = False
        if sends_excluded:
            cause = "sends_not_included"
            causes.append("sends_not_included")
            text = (
                f"Sends or returns not included ({aligned_rdb:.1f} dB residual): stems.json marks sends as excluded, "
                "so return/bus audio present in the mix is missing from the stems."
            )
        else:
            cause = "missing_stem"
            causes.append("missing_stem")
            text = (
                f"Missing stem, return or bus ({aligned_rdb:.1f} dB residual): the stems do not add up to the mix. "
                "Check for an unexported track, return/bus, or master-chain processing."
            )

    if length_mismatch and "length" not in causes:
        causes.append("length")
    if channels_differ and "channels" not in causes:
        causes.append("channels")

    # versions.py's notes talk about building versions; keep only the ones about level and offset.
    notes = [n for n in (base.get("notes") or []) if "version" not in n.lower() and "built from the stems" not in n]
    notes += sec_notes
    if from_separation:
        notes.append(
            "These stems were created by source separation (stems.json), which is an approximate fallback "
            "and will not null cleanly against the mix."
        )
    elif not adds_up:
        notes.append(SEPARATION_NOTE)

    result = {
        "verdict": verdict,
        "adds_up": adds_up,
        "cause": cause,
        "causes": causes,
        "text": text,
        "residual_db": rdb,
        "aligned_residual_db": aligned_rdb,
        "best_gain_db": base["best_gain_db"],
        "residual_with_gain_db": base["residual_with_gain_db"],
        "offset_samples": int(lag),
        "offset_s": round(lag / sr, 6),
        "length_stems_s": base["length_stems_s"],
        "length_mix_s": base["length_mix_s"],
        "length_mismatch": length_mismatch,
        "mix_sr": sr,
        "stem_srs": stem_srs,
        "sections": sec_list,
        "notes": notes,
        "stems_count": len(files),
        "mix_file": mix_path.name,
    }

    if write_json:
        _write_stems_json(meta, meta_path, result)
    return result


def _write_stems_json(meta, meta_path, result):
    """Write the result under "null_check" (replacing an earlier check) through a temporary file,
    so a failed write never leaves a half-written stems.json. A folder that cannot be written to
    is not an error: the result says so in its notes."""
    data = dict(meta) if isinstance(meta, dict) else {}
    data["null_check"] = result
    tmp = meta_path.with_name(f".{meta_path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, meta_path)
        result["stems_json_written"] = True
    except OSError as e:
        try:
            tmp.unlink()
        except OSError:
            pass
        result["stems_json_written"] = False
        result["notes"].append(f"Could not write {meta_path.name} ({e.strerror or e}); the result is only printed.")


def format_report(res):
    lines = [f"verdict: {res['verdict']} ({res['cause']})"]
    if res["residual_db"] is not None:
        lines.append(f"residual: {res['residual_db']:.1f} dB (aligned: {res['aligned_residual_db']:.1f} dB)")
    if res["offset_samples"]:
        lines.append(f"offset: {res['offset_samples']} samples ({res['offset_s'] * 1000:.2f} ms)")
    lines.append(res["text"])
    if res["sections"]:
        lines.append("sections:")
        for s in res["sections"]:
            lines.append(f"  {s['n']} ({s['label']}) {s['start_mss']}-{s['end_mss']}: {s['residual_db']:.1f} dB")
    for note in res["notes"]:
        if note != res["text"]:
            lines.append(f"  - {note}")
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser(
        prog="python -m hypnomix.session.stemcheck",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("stems", help="folder of exported stems (with or without stems.json)")
    p.add_argument("--mix", required=True, help="stereo mix WAV/AIFF/FLAC to check the stems against")
    p.add_argument("--bpm", type=float, default=None, help="song tempo (BPM) for section boundaries")
    p.add_argument("--no-write", action="store_true", help="do not write the result into stems.json")
    p.add_argument("--json", action="store_true", help="print the result as JSON")
    args = p.parse_args()
    try:
        res = check_stems(args.stems, args.mix, bpm=args.bpm, write_json=not args.no_write)
    except StemCheckError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(format_report(res))


if __name__ == "__main__":
    main()
