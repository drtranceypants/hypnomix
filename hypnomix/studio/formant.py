"""Formant and transpose for `hypnomix vocalign --formant / --transpose`: widen a stack, or move a part.

  transpose  semitones up or down, formants kept (the voice still sounds like the singer)
  formant    semitones of formant shift with the pitch unchanged: + sounds smaller/brighter, - bigger/darker.
             Small amounts (0.2-0.8) on a double make it sound like a different singer, so the stack gets wider
             without more takes. Done in two Rubber Band R3 passes: shift pitch and formants together, then shift
             the pitch back with formants kept.

Both can be limited to time ranges (--formant-at 62-70,90-101): outside them the audio stays sample for sample,
joined with phase-aligned or equal-power crossfades (placed in a nearby quiet gap when there is one). The output
is lined up with the input sample for sample.
"""
import subprocess, tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.studio import tune as T


def _rb(x, sr, semis, keep_formant):
    from hypnomix.core.tools import need_rubberband, no_window_kwargs
    rb = need_rubberband("a formant or transpose change")     # the program's whole path
    with tempfile.TemporaryDirectory(prefix="hypnomix-work-") as td:
        fi, fo = Path(td) / "i.wav", Path(td) / "o.wav"
        sf.write(str(fi), x, sr, subtype="FLOAT")
        cmd = [rb, "-3", "-q", "-p", f"{semis:.5f}"] + (["-F"] if keep_formant else []) + [str(fi), str(fo)]
        limit = T.rb_timeout(len(x) / sr)
        try:                                                  # no keyboard input, and never left running for ever
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL, timeout=limit, **no_window_kwargs())
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(f"Rubber Band did not finish {len(x) / sr:.0f} s of audio in {limit / 60:.0f} minutes, "
                               "so it was stopped; try again") from e
        if r.returncode != 0:
            raise RuntimeError(r.stderr[-300:])
        y, _ = sf.read(str(fo), dtype="float32", always_2d=True)
    return y


def shift(y, sr, formant=0.0, transpose=0.0, ranges=None):
    """y: (n, ch) float. Returns the shifted audio, same length, sample-aligned with y."""
    if abs(formant) < 1e-4 and abs(transpose) < 1e-4:
        return y
    orig = y
    y = np.asarray(y, np.float32)
    if y.size == 0:                                       # nothing to shift (an empty clip)
        return orig
    peak = float(np.abs(y).max()) or 1.0
    s = 0.9 / peak
    x = y * s
    if abs(formant) >= 1e-4:
        x = _rb(x, sr, formant, keep_formant=False)       # pitch and formants up by `formant`
        x = _rb(x, sr, transpose - formant, keep_formant=True)   # pitch to `transpose`, formants stay shifted
    else:
        x = _rb(x, sr, transpose, keep_formant=True)
    x = x / s
    lag = T.lag_env(y.mean(1), x.mean(1), sr)          # the loudness shape doesn't change with pitch: safe to line up on
    n = len(y)
    idx = np.arange(n) + int(lag)
    ok = (idx >= 0) & (idx < len(x))
    out = np.zeros_like(y)
    out[ok] = x[idx[ok], :y.shape[1]] if x.shape[1] >= y.shape[1] else np.repeat(x[idx[ok]], y.shape[1], 1)
    if not ranges:
        return out.astype(np.asarray(orig).dtype)
    res = np.array(orig, copy=True)                       # outside the ranges: the input, bit for bit
    dtype = np.asarray(orig).dtype
    for a, b in ranges:
        _join_range(res, y, out, max(0, int(a * sr)), min(n, int(b * sr)), sr, abs(transpose) < 1e-4, dtype)
    return res


def _quiet_window(ref_m, lo, hi, xf, thresh_p):
    """Quietest `xf`-sample window inside [lo, hi) if its mean power is <= thresh_p, else None."""
    if hi - lo < xf or xf < 1:
        return None
    sq = ref_m[lo:hi].astype(np.float64) ** 2
    cs = np.concatenate(([0.0], np.cumsum(sq)))
    e = (cs[xf:] - cs[:-xf]) / xf
    k = int(np.argmin(e))
    return (lo + k, lo + k + xf) if e[k] <= thresh_p else None


def _join_range(res, y, out, sa, sb, sr, formant_only, dtype):
    """Join `out` into `res` over [sa, sb) without level dips or clicks."""
    from scipy.ndimage import gaussian_filter1d, map_coordinates
    n = len(y)
    if sb <= sa:
        return
    xf = min(int(T.XFADE_S * sr), (sb - sa) // 2)
    if xf < 1:
        res[sa:sb] = out[sa:sb].astype(dtype)
        return
    ref_m, out_m = y.mean(1), out.mean(1)
    level = float(np.sqrt(np.mean(ref_m[sa:sb] ** 2) + 1e-20))
    thresh_p = (level ** 2) * (10.0 ** (-12.0 / 10.0))    # 12 dB below the range's level
    pad = int(0.06 * sr)
    left_q = _quiet_window(ref_m, max(0, sa - pad), sa, xf, thresh_p)
    right_q = _quiet_window(ref_m, sb, min(n, sb + pad), xf, thresh_p)
    a0, a1 = left_q if left_q is not None else (sa, sa + xf)
    b0, b1 = right_q if right_q is not None else (sb - xf, sb)

    d1 = d2 = 0
    r1 = r2 = 0.0
    align1 = align2 = False
    if formant_only:
        max_s = 1.0 / 70.0                                # at most one period of the lowest sung pitch (70 Hz)
        d1, r1, s1 = T._join_lag(ref_m, out_m, a0, a1, sr, 0, level, max_s)
        near2 = d1 if (s1 and r1 >= 0.5) else 0
        d2, r2, s2 = T._join_lag(ref_m, out_m, b0, b1, sr, near2, level, max_s)
        ok1, ok2 = (s1 and r1 >= 0.5), (s2 and r2 >= 0.5)
        if ok1 and ok2:
            if abs(d2 - d1) < 0.001 * sr:                 # under 1 ms: warp delay linearly across the range
                align1 = align2 = True
            elif r1 >= r2:                                # larger: line up the better edge, equal-power the other
                d2, align1 = d1, True
            else:
                d1, align2 = d2, True
        elif ok1:
            d2, align1 = d1, True
        elif ok2:
            d1, align2 = d2, True
        else:
            d1 = d2 = 0

    idx = np.arange(a0, b1, dtype=np.float64)
    if d1 == d2:
        pos = np.clip((idx + d1).astype(np.int64), 0, n - 1)
        seg = out[pos].astype(np.float32)
    else:
        span = max(1, b0 - a1)
        delay = d1 + (d2 - d1) * np.clip((idx - a1) / span, 0.0, 1.0)
        pos = np.clip(idx + delay, 0.0, n - 1.0)
        seg = np.stack([map_coordinates(out[:, c], [pos], order=3, mode="nearest")
                        for c in range(out.shape[1])], 1).astype(np.float32)

    orig = y[a0:b1]
    sig = 0.006 * sr
    eo = np.stack([gaussian_filter1d(orig[:, c].astype(np.float64) ** 2, sig, mode="nearest")
                   for c in range(orig.shape[1])], 1)
    es = np.stack([gaussian_filter1d(seg[:, c].astype(np.float64) ** 2, sig, mode="nearest")
                   for c in range(seg.shape[1])], 1)
    seg = seg * np.minimum(np.sqrt((eo + 1e-11) / (es + 1e-11)), 2.0).astype(np.float32)

    mix = seg.copy()
    for lo, hi, aligned, rho, up in ((0, a1 - a0, align1, r1, True), (b0 - a0, b1 - a0, align2, r2, False)):
        if hi <= lo:
            continue
        x = (np.arange(hi - lo, dtype=np.float64) + 0.5) / (hi - lo)
        if aligned:
            ww = 0.5 - 0.5 * np.cos(np.pi * (x if up else 1.0 - x))
            g = 1.0 / np.sqrt(ww ** 2 + (1.0 - ww) ** 2 + 2.0 * float(np.clip(rho, -0.5, 1.0)) * ww * (1.0 - ww))
            mix[lo:hi] = ((orig[lo:hi] * (1.0 - ww)[:, None] + seg[lo:hi] * ww[:, None]) * g[:, None]).astype(np.float32)
        else:
            # seg already follows the original's loudness shape, so sin/cos weights keep the summed level; one
            # gain for how alike the two are over the whole join keeps it there (1 at both ends: no step)
            ang = 0.5 * np.pi * (x if up else 1.0 - x)
            co, si = np.cos(ang), np.sin(ang)
            o_w, s_w = orig[lo:hi].astype(np.float64), seg[lo:hi].astype(np.float64)
            rho = float(np.sum(o_w * s_w) / np.sqrt(np.sum(o_w * o_w) * np.sum(s_w * s_w) + 1e-20))
            g = 1.0 / np.sqrt(1.0 + 2.0 * float(np.clip(rho, -0.5, 1.0)) * co * si)
            mix[lo:hi] = ((o_w * co[:, None] + s_w * si[:, None]) * g[:, None]).astype(np.float32)
    res[a0:b1] = mix.astype(dtype)
