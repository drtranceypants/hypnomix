#!/usr/bin/env python3
"""Measure a mix: loudness (ffmpeg ebur128 + pyloudnorm), tonal balance, stereo, dynamics, tempo/key.

Usage: hypnomix measure song.wav [more.wav ...] [--out DIR]
Writes one JSON per file and prints a short summary.

A file under about 3 seconds gets every measurement that is possible and a plain note about the rest
(the short-term loudness curve needs 3 s). A silent file is reported as silent. Exit code: 0 when every
file was measured, 1 if a file was silent, 2 if a file could not be read as audio (that includes a file with
no samples in it, more than five channels, or broken NaN / infinite samples: it says which); a batch still
measures the other files first.
"""
from hypnomix.core.paths import check_out, out_at
import argparse, json, re, subprocess, sys, warnings
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")

BANDS = {  # Hz
    "sub_20_60": (20, 60), "bass_60_250": (60, 250), "lowmid_250_500": (250, 500),
    "mid_500_2k": (500, 2000), "highmid_2k_6k": (2000, 6000), "air_6k_20k": (6000, 20000),
}
KEYS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
SHORT_TERM_S = 3          # the short-term loudness window, seconds


def ffmpeg_ebur128(path):
    """Integrated LUFS, LRA, true peak from ffmpeg's EBU R128 filter."""
    from hypnomix.core import tools as _tools
    try:                                     # long files get longer: an hour-long 192 kHz set on an old Intel Mac needs >120 s
        import soundfile as _sf
        timeout = 120 + 0.25 * float(_sf.info(str(path)).duration)
    except Exception:
        timeout = 120
    try:
        p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
                            "-af", "ebur128=peak=true", "-f", "null", "-"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, **_tools.no_window_kwargs())
    except (OSError, subprocess.TimeoutExpired):  # ffmpeg missing/blocked or hung: pyloudnorm figures still work
        return {"integrated_lufs": None, "lra_lu": None, "true_peak_dbtp": None}
    summary = p.stderr[p.stderr.rfind("Summary:"):]
    grab = lambda pat: (lambda m: float(m.group(1)) if m else None)(re.search(pat, summary))
    return {"integrated_lufs": grab(r"I:\s+(-?[\d.]+) LUFS"),
            "lra_lu": grab(r"LRA:\s+(-?[\d.]+) LU"),
            "true_peak_dbtp": grab(r"Peak:\s+(-?[\d.]+) dBFS")}


def estimate_key(y, sr):
    import librosa
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr).mean(axis=1)
    if not np.all(np.isfinite(chroma)) or float(np.ptp(chroma)) <= 1e-12:
        return None, None                           # no pitch to read (silence, noise-flat): no key, never NaN
    best = max(((np.corrcoef(np.roll(prof, i), chroma)[0, 1], f"{KEYS[i]} {mode}")
                for prof, mode in ((MAJ, "major"), (MIN, "minor")) for i in range(12)))
    return best[1], round(float(best[0]), 3)


def _corr(a, b, chunk=1 << 20):
    """Pearson correlation of two equal-length 1-D signals, summed in float64 a chunk at a time (np.corrcoef stacks both
    into one float64 array: 460 MB for a 10-minute 48 kHz song). A flat channel has no correlation to speak of: two flat
    channels count as the same signal (1.0), one flat channel against a moving one as unrelated (0.0); never NaN."""
    n = len(a)
    if n < 2:
        return 1.0
    ma = mb = 0.0
    for i in range(0, n, chunk):
        ma += float(np.sum(a[i:i + chunk], dtype=np.float64))
        mb += float(np.sum(b[i:i + chunk], dtype=np.float64))
    ma, mb = ma / n, mb / n
    saa = sbb = sab = 0.0
    for i in range(0, n, chunk):
        x = a[i:i + chunk].astype(np.float64) - ma
        y = b[i:i + chunk].astype(np.float64) - mb
        saa += float(np.dot(x, x)); sbb += float(np.dot(y, y)); sab += float(np.dot(x, y))
    fa, fb = saa <= 1e-18 * n, sbb <= 1e-18 * n
    if fa or fb:
        return 1.0 if (fa and fb) else 0.0
    return max(-1.0, min(1.0, sab / np.sqrt(saa * sbb)))


def _peak(x, chunk=1 << 21):
    """Largest absolute sample, without an |x| copy of the whole song."""
    p = 0.0
    for i in range(0, len(x), chunk):
        c = x[i:i + chunk]
        if c.size:
            p = max(p, float(c.max()), -float(c.min()))
    return p


def _k_weighted_loudness(data, sr, meter, win, hop, chunk=1 << 20):
    """(integrated LUFS, [short-term LUFS per `hop`]) from ONE pass of the K-weighting filters.

    Same filters, block layout and gating as pyloudnorm's Meter.integrated_loudness (ITU-R BS.1770-4: 400 ms blocks,
    75 % overlap, -70 LUFS absolute and -10 LU relative gates). The song is filtered a stretch at a time (the filter
    state carried over, so every sample comes out as from one pass over the whole song) and only the running power sums
    at the block and window edges are kept: a 10-minute stereo song needs a few MB here, not several GB, and the
    filters run once instead of twice. Short-term windows (`win` samples every `hop`) come from the same sums."""
    from scipy.signal import lfilter, lfilter_zi
    n, nch = data.shape
    G = [1.0, 1.0, 1.0, 1.41, 1.41]
    T_g, step = meter.block_size, 1.0 - meter.overlap
    num_blocks = max(0, int(np.round(((n / sr - T_g) / (T_g * step)))) + 1)
    j = np.arange(num_blocks)
    lo = (T_g * (j * step) * sr).astype(np.int64)                  # pyloudnorm's own block bounds, to the sample
    hi = np.minimum((T_g * (j * step + 1) * sr).astype(np.int64), n)
    starts = np.arange(0, max(1, n - win), hop) if n >= win else np.zeros(0, dtype=np.int64)
    idx = np.unique(np.concatenate([lo, hi, starts, starts + win]).astype(np.int64))   # where the running sums are read
    stages = [(np.asarray(f.b, float), np.asarray(f.a, float), float(f.passband_gain)) for f in meter._filters.values()]
    z = np.zeros((nch, num_blocks))
    st_pow = np.zeros(len(starts))
    for ch in range(nch):
        cs = np.zeros(len(idx))                                    # running power sum at each needed index
        state = [lfilter_zi(b_, a_) * 0.0 for b_, a_, _ in stages]
        carry = 0.0
        for c0 in range(0, n, chunk):
            c1 = min(n, c0 + chunk)
            k = np.asarray(data[c0:c1, ch], dtype=np.float64)
            for si, (b_, a_, g_) in enumerate(stages):
                k, state[si] = lfilter(b_, a_, k, zi=state[si])
                k = g_ * k
            np.square(k, out=k)
            np.cumsum(k, out=k)
            k += carry
            sel = (idx > c0) & (idx <= c1)                         # running sum after idx samples = k[idx - c0 - 1]
            cs[sel] = k[idx[sel] - c0 - 1]
            carry = float(k[-1])
        at = lambda q: cs[np.searchsorted(idx, q)]
        if num_blocks:
            z[ch] = (at(hi) - at(lo)) / (T_g * sr)
        if len(starts):
            st_pow += G[ch] * (at(starts + win) - at(starts)) / float(win)
    with np.errstate(divide="ignore", invalid="ignore"):
        gz = sum(G[i] * z[i] for i in range(nch))
        lb = -0.691 + 10.0 * np.log10(gz)
        keep = lb >= -70.0
        if keep.any():
            gamma_r = -0.691 + 10.0 * np.log10(sum(G[i] * z[i][keep].mean() for i in range(nch))) - 10.0
            keep = (lb > gamma_r) & (lb > -70.0)
        integrated = (-0.691 + 10.0 * np.log10(sum(G[i] * z[i][keep].mean() for i in range(nch))) if keep.any()
                      else float("-inf"))
        st = np.where(st_pow > 1e-12, -0.691 + 10.0 * np.log10(np.maximum(st_pow, 1e-12)), -70.0)
    return float(integrated), [round(float(v), 1) if np.isfinite(v) and v > -70.0 else -70.0 for v in st]


def measure(path):
    import librosa
    from hypnomix.core import dsp
    # read as float32 from the start: half the memory, and no float64 copy of the song on the way (460 MB for ten
    # minutes of stereo); every figure keeps its digits. Raises AudioReadError with a plain message
    data, sr = dsp.load(path, dtype=np.float32)
    out = {"file": str(path), "sr": sr, "channels": data.shape[1],
           "duration_s": round(len(data) / sr, 2)}
    notes = []
    peak = _peak(data) if len(data) else 0.0
    if len(data) == 0 or peak < 1e-9:
        out["silent"] = True
        out["notes"] = ["the file is silent (every sample is zero), so there is nothing to measure"]
        return out
    # ffmpeg's EBU R128 pass is a separate process that reads the file itself: start it now, so it runs while the
    # rest is measured here (it took as long as everything else on a 10-minute song, waited for at the start)
    from concurrent.futures import ThreadPoolExecutor
    pool = ThreadPoolExecutor(max_workers=1)
    ff = pool.submit(ffmpeg_ebur128, path)
    try:
        _measure_body(data, sr, out, notes, peak, librosa)
    finally:
        out["ffmpeg"] = ff.result()
        pool.shutdown(wait=True)
    # keep the familiar key order: ffmpeg's numbers come right after the file details
    order = ["file", "sr", "channels", "duration_s", "ffmpeg"]
    out = {**{k: out[k] for k in order if k in out}, **{k: v for k, v in out.items() if k not in order}}
    if notes:
        out["notes"] = notes
    return out


def _measure_body(data, sr, out, notes, peak, librosa):
    import pyloudnorm as pyln
    meter = pyln.Meter(sr)
    win, hop = SHORT_TERM_S * sr, sr
    long_enough = len(data) >= int(0.4 * sr)        # one 400 ms block is the least the loudness meter can read
    st, integrated = [], None
    try:
        integrated, st = _k_weighted_loudness(data, sr, meter, win, hop)
    except Exception:                               # a pyloudnorm without the filters this reads: its own (slower) way
        if long_enough:
            integrated = float(meter.integrated_loudness(data))
        if len(data) >= win:
            for i in range(0, max(1, len(data) - win), hop):
                v = meter.integrated_loudness(data[i:i + win])
                st.append(round(float(v), 1) if np.isfinite(v) else -70.0)
    if not long_enough:
        out["pyloudnorm_lufs"] = None
        notes.append("the file is under 0.4 s, too short for a loudness reading")
    elif integrated is None or not np.isfinite(integrated):
        out["pyloudnorm_lufs"] = None
        notes.append("the file is quieter than -70 LUFS all through (below the loudness meter's gate), so it has no "
                     "loudness reading")
    else:
        out["pyloudnorm_lufs"] = round(integrated, 2)
    if len(data) < win:
        st = []
        notes.append(f"the file is under {SHORT_TERM_S} s, so there is no short-term loudness curve "
                     f"(short_term_lufs is empty)")
    st_arr = np.array([v for v in st if v > -60])
    out["short_term_lufs"] = st
    if len(st_arr):
        out["short_term_p10_p95"] = [round(float(np.percentile(st_arr, 10)), 1),
                                     round(float(np.percentile(st_arr, 95)), 1)]
    else:
        out["short_term_p10_p95"] = None
        if len(data) >= win:
            notes.append("every 3 s stretch is below -60 LUFS, so no short-term spread is given")

    mono = data.mean(axis=1)
    mono_rms = float(np.sqrt(np.mean(mono ** 2)))
    out["sample_peak_dbfs"] = round(20 * np.log10(peak), 2)
    all_rms = None
    if data.shape[1] >= 2 and mono_rms < peak * 1e-3:      # a crest over 60 dB: check whether the channels cancel
        all_rms = float(np.sqrt(np.mean(data.astype(np.float64) ** 2))) or 1e-9
    if all_rms is not None and mono_rms < all_rms * 1e-3:  # mono sum 60 dB under the channels: they cancel
        out["crest_factor_db"] = round(20 * np.log10(peak / all_rms), 2)
        notes.append("left and right cancel each other in mono (one is the other upside down), so the mono sum is "
                     "silent: crest uses both channels, and the tonal balance, tempo and key (read from the mono sum) "
                     "mean little; check the polarity of one side")
    else:
        out["crest_factor_db"] = round(20 * np.log10(peak / (mono_rms or 1e-9)), 2)

    # tonal balance: share of energy per band (dB relative to total)
    spec = librosa.stft(mono, n_fft=8192, hop_length=4096)
    spec = np.abs(spec)                             # the complex frames go here (one full-song copy fewer at a time)
    np.square(spec, out=spec)
    freqs = librosa.fft_frequencies(sr=sr, n_fft=8192)
    total = spec.sum() + 1e-12
    out["band_energy_db"] = {k: round(float(10 * np.log10(spec[(freqs >= lo) & (freqs < hi)].sum() / total + 1e-12)), 2)
                             for k, (lo, hi) in BANDS.items()}
    out["spectral_centroid_hz"] = round(float(librosa.feature.spectral_centroid(S=spec, sr=sr).mean()), 1)
    out["rolloff_85_hz"] = round(float(librosa.feature.spectral_rolloff(S=spec, sr=sr, roll_percent=0.85).mean()), 1)
    del spec

    if data.shape[1] >= 2:
        L, R = data[:, 0], data[:, 1]
        e_mid = e_side = 0.0
        for i in range(0, len(L), 1 << 20):         # mid / side energy a stretch at a time (no full-song copies)
            l, r = L[i:i + (1 << 20)].astype(np.float64), R[i:i + (1 << 20)].astype(np.float64)
            m_, s_ = (l + r) / 2, (l - r) / 2
            e_mid += float(np.dot(m_, m_)); e_side += float(np.dot(s_, s_))
        n = max(1, len(L))
        out["stereo_side_to_mid_db"] = round(float(10 * np.log10((e_side / n) / ((e_mid / n) + 1e-12) + 1e-12)), 2)
        out["lr_correlation"] = round(_corr(L, R), 3)
        # low-end mono check: correlation below 150 Hz
        from scipy.signal import butter, sosfilt
        sos = butter(4, 150, "lowpass", fs=sr, output="sos")
        out["lr_correlation_below_150hz"] = round(_corr(sosfilt(sos, L).astype(np.float32),
                                                        sosfilt(sos, R).astype(np.float32)), 3)

    try:
        y22 = librosa.resample(mono, orig_sr=sr, target_sr=22050)
        del mono
        tempo, _ = librosa.beat.beat_track(y=y22, sr=22050)
        out["tempo_bpm_est"] = round(float(np.atleast_1d(tempo)[0]), 1)
        if not np.isfinite(out["tempo_bpm_est"]):
            raise ValueError("no tempo")
        out["key_est"], out["key_confidence"] = estimate_key(y22, 22050)
        if out["key_est"] is None:
            notes.append("no key could be read: the mono sum holds no clear pitches")
    except Exception:                               # very short or odd audio: keep what was measured
        out["tempo_bpm_est"] = out["key_est"] = out["key_confidence"] = None
        notes.append("tempo and key could not be estimated from this little audio")


def _fmt(v, unit=""):
    return "n/a" if v is None else f"{v}{unit}"


def main():
    ap = argparse.ArgumentParser(prog="hypnomix measure", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    check_out(a.out); outdir = None             # an unwritable --out ends in one sentence before any work
    unreadable = silent = 0
    for f in a.files:
        try:
            m = measure(Path(f))
        except Exception as e:  # keep going over a batch, but remember it failed
            if type(e).__name__ == "AudioReadError":
                print(f"FAIL {e}", file=sys.stderr)
            else:
                print(f"FAIL {f}: {type(e).__name__}: {e}", file=sys.stderr)
            unreadable += 1
            continue
        if outdir is None:
            outdir = out_at(a.out, "measure"); outdir.mkdir(parents=True, exist_ok=True)
        (outdir / (Path(f).stem + ".json")).write_text(json.dumps(m, indent=2), encoding="utf-8")
        if m.get("silent"):
            silent += 1
            print(f"{Path(f).name}: SILENT: every sample is zero, so there is nothing to measure", file=sys.stderr)
            continue
        fm = m["ffmpeg"]
        print(f"{Path(f).name}: {_fmt(fm['integrated_lufs'])} LUFS (pyln {_fmt(m['pyloudnorm_lufs'])}), "
              f"TP {_fmt(fm['true_peak_dbtp'])} dBTP, LRA {_fmt(fm['lra_lu'])} LU, crest {m['crest_factor_db']} dB, "
              f"{_fmt(m['tempo_bpm_est'])} BPM, {_fmt(m['key_est'])}")
        for n in m.get("notes", []):
            print(f"  note: {n}")
    if unreadable:
        sys.exit(2)
    if silent:
        sys.exit(1)


if __name__ == "__main__":
    main()
