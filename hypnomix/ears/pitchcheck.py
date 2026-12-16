#!/usr/bin/env python3
"""Compare the pitch and level of two Live captures of the same bars (e.g. a track and its processed copy,
each soloed). Prints the median pitch difference (cents, frame-aligned) and the loudness difference (LU).
Usage: hypnomix pitchcheck A.wav B.wav   (run after any re-render: expect ~0 cents, ~0 LU)"""
import sys, soundfile as sf, numpy as np, librosa, pyloudnorm as pl
def f0(p):
    from hypnomix.core import dsp
    y, sr = dsp.load(p); m = y.mean(1)      # the checked loader: a broken file ends in one sentence
    z = librosa.resample(m, orig_sr=sr, target_sr=22050)
    f, _, _ = librosa.pyin(z, fmin=70, fmax=800, sr=22050, hop_length=256)
    try:
        L = pl.Meter(sr).integrated_loudness(y)
    except ValueError:                                   # shorter than one 400 ms loudness block
        L = float("-inf")
    return f, L
def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__.strip().splitlines()[-1].split("(")[0].strip())
    fa, la = f0(sys.argv[1]); fb, lb = f0(sys.argv[2]); n = min(len(fa), len(fb))
    ok = np.isfinite(fa[:n]) & np.isfinite(fb[:n]); d = 1200 * np.log2(fb[:n][ok] / fa[:n][ok]); d = d[abs(d) < 300]
    pitch = (f"pitch {np.median(d):+.1f} cents (frames {len(d)}, within 15c: {np.mean(abs(d) < 15):.0%})" if len(d)
             else "pitch n/a (no frames where both have a clear pitch)")
    level = f"loudness {lb - la:+.2f} LU" if np.isfinite(la) and np.isfinite(lb) else "loudness n/a (one file is silent or too short)"
    print(f"B vs A: {pitch}, {level}")


if __name__ == "__main__":
    main()
