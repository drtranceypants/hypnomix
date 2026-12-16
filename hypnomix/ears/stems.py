#!/usr/bin/env python3
"""Analyse a folder of stems rendered from one song: who contributes what, where.

For each stem: integrated LUFS, peak, active time, band energies, and its share of every band
across the whole song. Optionally (--hz 2770) ranks stems by energy at one frequency, which is
the quickest way to find the source of a resonance.
Usage: hypnomix stems "<Song> Project/Stems" [--hz 2770] [--out STEMS_REPORT.md]
"""
import argparse, sys, warnings
from pathlib import Path

import numpy as np
import soundfile as sf

warnings.filterwarnings("ignore")
BANDS = [("sub", 20, 60), ("bass", 60, 250), ("lowmid", 250, 500), ("mid", 500, 2000), ("highmid", 2000, 6000), ("air", 6000, 20000)]


def analyse(path, hz):
    from hypnomix.core import dsp
    y, sr = dsp.load(path)
    n_in = len(y)
    peak = float(max(y.max(), -y.min())) if len(y) else 0.0     # no song-length |y| copy
    if peak < 1e-6:
        return None  # silent stem
    try:
        import pyloudnorm as pyln
        from hypnomix.ears.measure import _k_weighted_loudness
        meter = pyln.Meter(sr)
        if len(y) < meter.block_size * sr:
            raise ValueError("shorter than one 400 ms loudness block")
        # same gating as pyloudnorm, filtered a stretch at a time: 20+ long stems no longer need GBs each
        lufs = float(_k_weighted_loudness(y, sr, meter, len(y), len(y))[0])
    except Exception:
        lufs = float("-inf")
    mono = y.mean(axis=1)
    del y
    n = 8192
    if len(mono) < n:                                  # a short stem (a hit, a one-shot) is measured, not zeroed
        mono = np.pad(mono, (0, n - len(mono)))
    win = np.hanning(n)
    nfr = (len(mono) - n) // n + 1
    spec = np.zeros(n // 2 + 1)
    rms_blocks = np.empty(nfr)
    for i in range(0, nfr, 256):                       # 256 frames at a time: ~16 MB, not two copies of the stem
        fr = mono[i * n:(min(nfr, i + 256)) * n].reshape(-1, n) * win
        rms_blocks[i:i + len(fr)] = np.sqrt(np.square(fr).mean(axis=1))
        spec += (np.abs(np.fft.rfft(fr, axis=1)) ** 2).sum(axis=0)
    f = np.fft.rfftfreq(n, 1 / sr)
    bands = {name: float(spec[(f >= lo) & (f < hi)].sum()) for name, lo, hi in BANDS}
    at_hz = float(spec[(f >= hz * 0.985) & (f <= hz * 1.015)].sum()) if hz else None
    active = float((rms_blocks > 10 ** (-50 / 20)).mean())
    return {"name": path.stem, "lufs": lufs, "peak_db": 20 * np.log10(peak), "active": active,
            "bands": bands, "at_hz": at_hz, "sr": sr, "seconds": n_in / sr}


def main():
    ap = argparse.ArgumentParser(prog="hypnomix stems", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument("folder"); ap.add_argument("--hz", type=float)
    ap.add_argument("--out"); ap.add_argument("--include-groups", action="store_true",
                                               help="Live also renders group tracks; they are skipped by default to avoid double counting")
    a = ap.parse_args()
    if not Path(a.folder).is_dir():
        sys.exit(f"hypnomix stems: no folder at {a.folder}")
    files = sorted(p for p in Path(a.folder).iterdir() if p.suffix.lower() in (".wav", ".aif", ".aiff"))
    from hypnomix.core import dsp

    def one(p):                 # a file hypnomix cannot measure is named and left out, as in masking and scan
        try:
            return analyse(p, a.hz)
        except dsp.AudioReadError as e:
            print(f"skipped {p.name}: {str(e).split('as audio: ', 1)[-1]}", file=sys.stderr)
    rows = [r for r in map(one, files) if r]
    skip = lambda r: (not a.include_groups and ("group" in r["name"].lower() or r["name"].isupper())) or any(k in r["name"].lower() for k in ("master", "main"))
    use = [r for r in rows if not skip(r)]
    tot = {b: sum(r["bands"][b] for r in use) or 1 for b, _, _ in BANDS}
    folder = Path(a.folder).resolve()
    title = folder.name if folder.parent.name == "stems" else folder.parent.name  # separate.py output vs Live export
    lines = [f"# Stems report — {title}", "",
             f"{len(rows)} non-silent stems; {len(use)} used for band shares (groups/master excluded to avoid double counting).", "",
             "| Stem | LUFS | Peak dBFS | Active | " + " | ".join(f"{b} %" for b, _, _ in BANDS) + " |",
             "|---|---|---|---|" + "---|" * len(BANDS)]
    for r in sorted(rows, key=lambda r: -r["lufs"] if np.isfinite(r["lufs"]) else 99):
        shares = " | ".join(f"{100 * r['bands'][b] / tot[b]:.0f}" if not skip(r) else "–" for b, _, _ in BANDS)
        lufs = f"{r['lufs']:.1f}" if np.isfinite(r["lufs"]) else "n/a"
        lines.append(f"| {r['name']} | {lufs} | {r['peak_db']:.1f} | {100 * r['active']:.0f}% | {shares} |")
    if a.hz:
        tot_hz = sum(r["at_hz"] for r in use) or 1
        lines += ["", f"## Who owns {a.hz:g} Hz (±1.5%)", "", "| Stem | share |", "|---|---|"]
        for r in sorted(use, key=lambda r: -r["at_hz"])[:8]:
            lines.append(f"| {r['name']} | {100 * r['at_hz'] / tot_hz:.0f}% |")
    text = "\n".join(lines) + "\n"
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
