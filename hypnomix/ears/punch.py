#!/usr/bin/env python3
"""Compare how two (or more) takes of the same bars handle transients, at matched loudness.

Use it for limiter/clipper/compressor A/Bs, where LUFS and crest barely move but the drums do.
  punch dB      : median over drum hits of (peak in first 10 ms) − (RMS of the next 10–80 ms). Higher = snappier
  pump LU       : std-dev of 400 ms momentary loudness after removing the 3 s trend. Higher = more gain riding/pumping
  >10k dB       : share of energy above 10 kHz. Rises when clipping adds harmonics
  hits          : drum onsets found (same bars should give similar counts)
Every file is first normalised to the loudness of the first one.

Usage: hypnomix punch A.wav B.wav [C.wav ...]
"""
import sys, warnings
import numpy as np, soundfile as sf, pyloudnorm as pyln, librosa
from scipy.signal import butter, sosfilt
from scipy.ndimage import uniform_filter1d

warnings.filterwarnings("ignore")


def _momentary(y, sr, meter, win, hop):
    """Momentary loudness (LUFS) of every `win`-sample window, `hop` apart: the K-weighting filters run once over the
    whole take (as BS.1770 defines it) and each window is a difference of running power sums, instead of one meter call
    (two filter passes and a copy) per 100 ms step: thousands of calls on a long take. A window too quiet to read is NaN."""
    n = len(y)
    if n <= win:
        return np.zeros(0)
    G = [1.0, 1.0, 1.0, 1.41, 1.41]
    starts = np.arange(0, n - win, hop)
    p = np.zeros(len(starts))
    for ch in range(y.shape[1]):
        k = np.asarray(y[:, ch], dtype=np.float64)
        for flt in meter._filters.values():
            k = flt.apply_filter(k)
        cs = np.concatenate([[0.0], np.cumsum(k * k)])
        p += G[min(ch, 4)] * (cs[starts + win] - cs[starts]) / win
    with np.errstate(divide="ignore", invalid="ignore"):
        v = -0.691 + 10.0 * np.log10(p)
    return np.where(v >= -70.0, v, np.nan)


def stats(y, sr, ref_lufs=None, own=False):
    """own=True: the caller hands `y` over and does not read it again, so a float64 take is brought to the reference
    level in place instead of in a second copy of the whole take (460 MB for ten minutes of stereo). Same numbers."""
    y = np.asarray(y, dtype=np.float64)
    if y.ndim == 1:
        y = y[:, None]
    meter = pyln.Meter(sr)
    # a take under one 400 ms block, or quieter than the meter's -70 LUFS gate, has no loudness: it is then neither
    # used as the reference level nor turned up to one (an infinite gain made every number NaN)
    L = float(meter.integrated_loudness(y)) if len(y) >= int(0.4 * sr) else float("-inf")
    if ref_lufs is not None and np.isfinite(ref_lufs) and np.isfinite(L):
        if own and y.flags.writeable:
            y *= 10 ** ((ref_lufs - L) / 20)
        else:
            y = y * 10 ** ((ref_lufs - L) / 20)
    m = y.mean(axis=1)
    # drum hits: onsets in the low band (kick/snare body), 30–8000 Hz broadband peak
    low = sosfilt(butter(4, [40, 250], "bandpass", fs=sr, output="sos"), m)
    # float32 for the onset finder: its spectrogram of a full-rate take was complex128 (1.8 GB for 10 minutes at 48 kHz);
    # the hits found are the same, sample for sample
    on = librosa.onset.onset_detect(y=low.astype(np.float32), sr=sr, units="samples", backtrack=True, hop_length=256)
    del low
    p10, w80 = int(0.010 * sr), int(0.080 * sr)
    pk = []
    for o in on:
        a, b = m[o:o + p10], m[o + p10:o + w80]
        if len(b) < w80 - p10 or not len(a):
            continue
        pk.append(20 * np.log10(np.abs(a).max() + 1e-9) - 20 * np.log10(np.sqrt((b ** 2).mean()) + 1e-9))
    # momentary loudness (400 ms, 100 ms hop) wobble around the 3 s trend
    hop, win = int(0.1 * sr), int(0.4 * sr)
    try:
        mom = _momentary(y, sr, meter, win, hop)
    except Exception:                       # a pyloudnorm without the filters read above: one meter call per window
        mom = np.array([meter.integrated_loudness(y[i:i + win]) if i + win <= len(y) else np.nan
                        for i in range(0, len(y) - win, hop)])
    mom = mom[np.isfinite(mom) & (mom > -50)]
    pump = float(np.std(mom - uniform_filter1d(mom, 30))) if len(mom) > 40 else float("nan")
    w = np.hanning(len(m))
    w *= m                                  # window in place: one full-take temporary fewer
    S = np.fft.rfft(w)
    del w
    S = S.real ** 2 + S.imag ** 2
    f = np.fft.rfftfreq(len(m), 1 / sr)
    tot = float(S[f > 20].sum())
    hf = float(10 * np.log10(S[f > 10000].sum() / tot)) if tot > 0 and S[f > 10000].sum() > 0 else float("nan")
    return dict(lufs=L, punch=float(np.median(pk)) if pk else float("nan"), pump=pump, hf=hf, hits=len(pk))


def _f(v, fmt):
    return format(v, fmt) if np.isfinite(v) else "n/a"


def main(files):
    from pathlib import Path
    from hypnomix.core import dsp
    ref = None
    rows = []
    for f in files:
        y, sr = dsp.load(f)                 # float64: stats works in it from its first line
        s = stats(y, sr, ref, own=True)
        del y                               # or the next take is read while this one is still held
        if ref is None and np.isfinite(s["lufs"]):
            ref = s["lufs"]
        rows.append((f, s))
    b = rows[0][1]
    print(f"{'take':<46}{'LUFS':>7}{'punch dB':>10}{'pump LU':>9}{'>10k dB':>9}{'hits':>6}")
    for f, s in rows:
        d = "" if s is b else (f"   Δ punch {_f(s['punch'] - b['punch'], '+.2f')}  Δ pump {_f(s['pump'] - b['pump'], '+.3f')}  "
                               f"Δ >10k {_f(s['hf'] - b['hf'], '+.2f')}")
        print(f"{Path(f).name[:45]:<46}{_f(s['lufs'], '.1f'):>7}{_f(s['punch'], '.2f'):>10}{_f(s['pump'], '.3f'):>9}"
              f"{_f(s['hf'], '.2f'):>9}{s['hits']:>6}{d}")
    print("(all files compared at the loudness of the first one that has a loudness reading)")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(sys.argv[1:])
