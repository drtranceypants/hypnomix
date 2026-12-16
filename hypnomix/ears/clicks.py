#!/usr/bin/env python3
"""Find clicks and crackle: samples where the waveform jumps far more than the local signal predicts
(second-difference spikes against the local level). Prints the count and the worst times.
Run it on renders and processed files (hard clip edges, gates that chatter, bad splices).

Usage: hypnomix clicks FILE.wav [FILE2.wav ...] [--from S --to S]
"""
import argparse
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.ndimage import uniform_filter1d


def find_clicks(y, sr, ratio=12.0, floor=0.01):
    y = np.asarray(y)
    if y.ndim != 1 or len(y) < 3 or sr <= 0:
        return []                                    # nothing to judge (empty, 1-2 samples)
    d2 = np.abs(np.diff(y, 2))
    # local level, computed in one reused buffer (a 10-minute file used to hold ~5 song-length arrays)
    loc = d2 * d2
    uniform_filter1d(loc, max(1, int(0.01 * sr)), output=loc)
    np.maximum(loc, 0, out=loc)
    np.sqrt(loc, out=loc)
    loc += 1e-6
    np.divide(d2, loc, out=loc)                      # loc now holds d2 / local level
    mask = loc > ratio
    del loc
    mask &= d2 > floor
    hits = np.flatnonzero(mask)
    del mask
    ev = []
    gap = sr * 0.005                                 # merge hits within 5 ms of the first hit in a group
    i, n = 0, len(hits)
    while i < n:
        j = int(np.searchsorted(hits, hits[i] + gap, side="right"))
        ev.append([int(hits[i]), float(d2[hits[i:j]].max())])
        i = j
    return sorted(ev, key=lambda e: -e[1])


def main():
    ap = argparse.ArgumentParser(prog="hypnomix clicks", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+"); ap.add_argument("--from", dest="fr", type=float, default=0)
    ap.add_argument("--to", type=float)
    a = ap.parse_args()
    for f in a.files:
        from hypnomix.core import dsp
        y, sr = dsp.load(f)
        y = y.mean(1)[int(a.fr * sr): int(a.to * sr) if a.to is not None else None]
        ev = find_clicks(y, sr)
        print(f"{Path(f).name}: {len(ev)} clicks; worst at", [f"{a.fr + e[0] / sr:.2f}s" for e in ev[:8]])


if __name__ == "__main__":
    main()
