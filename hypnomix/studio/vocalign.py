#!/usr/bin/env python3
"""Tighten vocal doubles and harmonies to the lead: the timing of every word, without touching pitch.

How: both vocals are reduced to pitch-independent features (loudness envelope, onset strength, and
consonant energy above 3 kHz), so a harmony a third above still lines up with the lead. A banded DTW
finds the time offset between them every 10 ms; the overdub is then re-timed with WSOLA (overlap-add
that keeps pitch and formants). Offsets are only applied where both are singing, smoothed, and capped.

Usage:
    hypnomix vocalign LEAD.wav DOUBLE.wav [HARMONY.wav …] --to-average | --to-lead [--lead NAME]
                     [--strength 0.5] [--max-ms 150] [--trim-tails] [--level -6] [--out DIR]

  --to-average every part is nudged toward the group's average timing, the first file too (the gentle stack mode:
               --stack-strength, --fix-strength, --fix-over-ms, --cap-ms)
  --to-lead    the parts follow the lead, which is never moved (--strength, --max-ms); --lead NAME says which file
               is the lead when it is not the first one
               With 2+ parts one of the two is needed: a flag, or your saved answer (`hypnomix prefs set
               harmony.reference=average` or `=lead`). Nothing is assumed. One part alone follows its guide.
  --strength   0–1: how far the parts move toward the lead. Default 0.5: halfway, the same as the Tight dial in the
               Align device and panel. 1.0 goes all the way
  --trim-tails fade overdub word-endings that hang past the lead's (the classic stacked-"s" problem)
  --level      set each overdub this many dB under the lead's loudness while both sing (omit to keep levels)
  --engine     auto (Rubber Band if `rubberband` is installed, else WSOLA) | rubberband | wsola
  --mode       tight (default) | gentle: for the Rubber Band engine; use gentle if a part sounds warbly

All files must start at the same point in the song (export them from the same bar).
Writes "<name> (aligned).wav" for each overdub and a VOCALIGN.md with before/after timing.

Also (docs/ALIGN.md):
  --preset NAME        gentle-stack, tight-stack, natural-double, tight-pop, loose-folk, rap-doubles (--list-presets)
  --keep-ms 8 / --max-stretch 0.25 / --lead-weight 1 / --no-ends   stack mode: the looseness that stays, the most
                       a vowel is stretched, how much the first part counts, leave cut-offs alone
  --protect A-B        never move anything here (sample for sample); --sync T or G=P: line up exactly here
  --pitch 0.35         pitch matching: doubles toward the guide's notes, harmonies keep their interval; the chord
                       under every note is checked first (--chords INSTRUMENTAL.wav or --ref MIX.wav); --vibrato
  --formant / --transpose SEMIS (or "PART.wav=SEMIS")   wider stacks, other characters; --formant-at A-B
  --no-timing          pitch / formant only
In a Live set, `hypnomix alignset` does the same and writes the timing as warp markers on the clips.
"""
from hypnomix.core.paths import out_at
import argparse, sys
from pathlib import Path

import numpy as np

from hypnomix.core import dsp
from hypnomix.core import args as _cli_args
from hypnomix.studio import alignopts as AO
from hypnomix.core.paths import out as out_dir

FR_S = 0.01                      # feature frame: 10 ms


def features(y, sr):
    import librosa
    m = librosa.resample(y.mean(axis=1), orig_sr=sr, target_sr=16000)
    hop = int(16000 * FR_S)
    rms = librosa.feature.rms(y=m, frame_length=640, hop_length=hop)[0]
    env = 20 * np.log10(rms + 1e-6)
    onset = librosa.onset.onset_strength(y=m, sr=16000, hop_length=hop)
    S = np.abs(librosa.stft(m, n_fft=640, hop_length=hop)) ** 2
    f = librosa.fft_frequencies(sr=16000, n_fft=640)
    cons = 10 * np.log10(S[f > 3000].sum(axis=0) + 1e-10)
    n = min(len(env), len(onset), len(cons))
    F = np.stack([env[:n], onset[:n] * 3, cons[:n]], axis=1)
    F = (F - np.median(F, axis=0)) / (np.std(F, axis=0) + 1e-6)
    active = env[:n] > np.percentile(env[:n], 95) - 30
    return F, active


def band_dtw(A, B, radius):
    """DTW restricted to |i - j| <= radius. Returns offset[i] = j - i (in frames) along the best path."""
    n = min(len(A), len(B))
    A, B = A[:n], B[:n]
    W = 2 * radius + 1
    ks = np.arange(-radius, radius + 1)
    D = np.full((n, W), np.inf)
    step = np.zeros((n, W), np.int8)                    # 0 diag, 1 from (i-1, j), 2 from (i, j-1)
    pen = 0.15                                          # discourages needless warping
    for i in range(n):
        j = i + ks
        ok = (j >= 0) & (j < n)
        c = np.full(W, np.inf)
        c[ok] = np.abs(A[i] - B[j[ok]]).sum(axis=1)
        if i == 0:
            prev_diag = np.where(ks == 0, 0.0, np.inf)
            prev_up = np.full(W, np.inf)
        else:
            prev_diag = D[i - 1]
            prev_up = np.append(D[i - 1, 1:], np.inf) + pen    # (i-1, j) is k+1 in the previous row
        best = np.minimum(prev_diag, prev_up)
        st = np.where(prev_up < prev_diag, 1, 0).astype(np.int8)
        row = np.empty(W)
        run = np.inf
        for k in range(W):                              # horizontal moves within the row
            h = run + pen
            if h < best[k]:
                row[k] = c[k] + h; st[k] = 2
            else:
                row[k] = c[k] + best[k]
            run = row[k]
        D[i] = row
        step[i] = st
    # backtrack from the end, on the diagonal-most cell
    i, k = n - 1, int(np.argmin(D[n - 1] + np.abs(ks) * 1e-3))
    off = np.zeros(n)
    while i >= 0:
        off[i] = ks[k]
        s = step[i, k]
        if s == 0:
            i -= 1
        elif s == 1:
            i -= 1; k = min(W - 1, k + 1)
        else:
            k -= 1
            if k < 0:
                i -= 1; k = 0
    return off


def offset_curve(lead, over, sr, max_ms, strength):
    FA, actA = features(lead, sr)
    FB, actB = features(over, sr)
    R = int(max_ms / 1000 / FR_S)
    off = band_dtw(FA, FB, R)
    n = len(off)
    both = actA[:n] & actB[:n]
    from scipy.ndimage import median_filter, uniform_filter1d
    off = median_filter(off, 7)
    # only trust offsets where both sing; elsewhere interpolate between trusted regions
    idx = np.flatnonzero(both)
    if len(idx) < 10:
        return np.zeros(n), both, off
    off = np.interp(np.arange(n), idx, off[idx])
    off = uniform_filter1d(off, 5)
    # cap the slope so the stretch stays between 0.6x and 1.6x (natural-sounding)
    for i in range(1, n):
        off[i] = np.clip(off[i], off[i - 1] - 0.4, off[i - 1] + 0.6)
    return off * strength, both, off


def wsola_warp(x, sr, offset_s, frame=1024, hop=256, search=128):
    """y[t] ≈ x[t + offset(t)], pitch preserved. offset_s: callable/array of seconds per output sample frame."""
    n = len(x)
    win = np.hanning(frame)
    out = np.zeros((n + frame, x.shape[1]))
    norm = np.zeros(n + frame)
    xp = np.pad(x, ((frame + search, frame + search), (0, 0)))
    base = frame + search
    prev_in = None
    mono = xp.mean(axis=1)
    for t in range(0, n, hop):
        want = int(np.clip(t + int(round(offset_s(t) * sr)), -frame, n))   # stay inside the (padded) file
        if prev_in is not None:
            nat = prev_in + hop
            if abs(want - nat) <= 1:
                pos = nat
            else:
                # pick the position near `want` whose frame best continues the previous one
                ref = mono[base + nat: base + nat + frame]
                seg = mono[base + want - search: base + want + search + frame]
                if len(ref) == frame and len(seg) >= frame:      # near the end there may be nothing to search
                    c = np.correlate(seg, ref, "valid")
                    pos = want - search + int(np.argmax(c))
                else:
                    pos = want
        else:
            pos = want
        pos = int(np.clip(pos, -frame, n))
        out[t:t + frame] += xp[base + pos: base + pos + frame] * win[:, None]
        norm[t:t + frame] += win
        prev_in = pos
    norm[norm < 1e-3] = 1
    out /= norm[:, None]                    # in place: the same numbers without a second copy of the whole part
    return out[:n]


def trim_tails(lead, over, sr, fade_ms=40):
    """Fade the overdub where it keeps sounding after the lead has stopped (or starts before it)."""
    bl = dsp.block_rms_db(lead, sr, 0.01)
    bo = dsp.block_rms_db(over, sr, 0.01)
    k = min(len(bl), len(bo))
    lead_on = bl[:k] > bl.max() - 35
    over_on = bo[:k] > bo.max() - 35
    keep = lead_on.copy()
    from scipy.ndimage import binary_dilation, uniform_filter1d
    keep = binary_dilation(keep, iterations=3)          # 30 ms grace around the lead
    g = np.where(over_on & ~keep, 0.0, 1.0)
    g = uniform_filter1d(g, max(1, int(fade_ms / 10)))
    gs = np.repeat(g, int(0.01 * sr))
    gs = np.pad(gs, (0, max(0, len(over) - len(gs))), constant_values=1)[: len(over)]
    trimmed = float(np.mean(g < 0.5) / max(1e-9, np.mean(over_on))) if over_on.any() else 0
    return over * gs[:, None], trimmed


def residual_ms(lead, over, sr, max_ms):
    FA, aA = features(lead, sr)
    FB, aB = features(over, sr)
    off = band_dtw(FA, FB, int(max_ms / 1000 / FR_S))
    both = aA[:len(off)] & aB[:len(off)]
    if not both.any():
        return 0.0, 0.0
    a = np.abs(off[both]) * FR_S * 1000
    return float(np.median(a)), float(np.percentile(a, 95))


class RefusedAlign(Exception):
    pass


def only_open(y, sr, protect):
    """y with the protected ranges silenced: the before/after checks then measure only where moves were allowed."""
    if not protect:
        return y
    y = y.copy()
    for a_, b_ in protect:
        y[max(0, int(a_ * sr)):max(0, int(b_ * sr))] = 0
    return y


def onset_lag_at(ref, x, sr, centres_s, win_s=1.0, max_ms=150):
    """Median |lag| (ms) of onset envelopes in short windows centred on given times (the words that were fixed)."""
    import librosa
    from scipy.signal import correlate
    hop = 128
    mono = lambda y: (y.mean(1) if y.ndim > 1 else y).astype(np.float32)
    ea = librosa.onset.onset_strength(y=mono(ref), sr=sr, hop_length=hop)
    eb = librosa.onset.onset_strength(y=mono(x), sr=sr, hop_length=hop)
    fps = sr / hop; W = int(win_s * fps); M = int(max_ms / 1000 * fps)
    lags = []
    for c_ in centres_s:
        s0 = max(0, int(c_ * fps) - W // 2)
        a, b = ea[s0:s0 + W], eb[s0:s0 + W]
        if len(a) < W or a.std() < 1e-3 or b.std() < 1e-3:
            continue
        cc = correlate(b - b.mean(), a - a.mean(), mode="full")[W - 1 - M: W + M]
        lags.append(abs(np.argmax(cc) - M) / fps * 1000)
    return float(np.median(lags)) if lags else None


def onset_lag_ms(lead, x, sr, win_s=2.0, max_ms=150):
    """Independent timing check: median |lag| (ms) of onset-strength envelopes, cross-correlated per window
    where both parts have onsets. Not the DTW the aligner uses, so a wrong plan can't grade itself."""
    import librosa
    from scipy.signal import correlate
    hop = 128
    mono = lambda y: (y.mean(1) if y.ndim > 1 else y).astype(np.float32)
    ea = librosa.onset.onset_strength(y=mono(lead), sr=sr, hop_length=hop)
    eb = librosa.onset.onset_strength(y=mono(x), sr=sr, hop_length=hop)
    fps = sr / hop; W = int(win_s * fps); M = int(max_ms / 1000 * fps)
    lags = []
    for s0 in range(0, min(len(ea), len(eb)) - W, W):
        a, b = ea[s0:s0 + W], eb[s0:s0 + W]
        if a.std() < 1e-3 or b.std() < 1e-3:
            continue
        c = correlate(b - b.mean(), a - a.mean(), mode="full")[W - 1 - M: W + M]
        lags.append(abs(np.argmax(c) - M) / fps * 1000)
    return float(np.median(lags)) if lags else 0.0


def onset_env(y, sr, n=None):
    """Onset strength in 10 ms frames (16 kHz, hop 160), as the stack mode and sync points use it."""
    import librosa
    o = librosa.onset.onset_strength(y=librosa.resample((y.mean(1) if y.ndim > 1 else y).astype(np.float32),
                                                        orig_sr=sr, target_sr=16000), sr=16000, hop_length=160)
    if n is not None:
        o = np.pad(o[:n], (0, max(0, n - len(o))))
    return o / (o.max() + 1e-9)


def align(lead_path, over_path, strength=1.0, max_ms=150, trim=False, level=None, outdir=None, engine="auto", mode="tight",
          protect=(), sync=(), plan_only=False):
    lead, sr = dsp.load(lead_path)
    over, _ = dsp.load(over_path, sr)
    n = max(len(lead), len(over))
    if len(lead) < n:                       # only the shorter one is padded (padding the other made a copy of it)
        lead = np.pad(lead, ((0, n - len(lead)), (0, 0)))
    if len(over) < n:
        over = np.pad(over, ((0, n - len(over)), (0, 0)))
    before = residual_ms(lead, over, sr, max_ms)
    import shutil
    notes = []
    # one plan for both engines: the offset curve on the lead's timeline (y[t] = x[t + off(t)])
    off, both, raw = offset_curve(lead, over, sr, max_ms, strength)
    from hypnomix.studio import alignopts as AO
    synced, pmask = [], np.zeros(len(off), bool)
    if sync:
        off, synced = AO.sync_plan(off, sync, lead, over, sr, max_ms / 1000 / FR_S)
        notes.append("sync points: " + ", ".join(f"{g:.2f} s " + (f"({ms:+d} ms)" if ms is not None else "(nothing to match there)")
                                                 for g, ms in synced))
    if protect:
        off, pmask = AO.protect_plan(off, protect)
        notes.append(f"{len(protect)} protected area(s) left exactly as sung")
    t_frames = np.arange(len(off)) * FR_S
    candidates = []
    if engine in ("rubberband", "auto") and shutil.which("rubberband"):
        from hypnomix.studio import _rbalign as RB
        RB.MODE = mode; RB.SING_LIMITS, RB.GAP_LIMITS = RB.LIMITS[mode]
        # Rubber Band's map goes the other way (harmony time -> lead time): invert the curve onto the
        # harmony's own timeline and flip its sign. (Its own DTW plan drifted 60-80 ms on harmonies that
        # sing other notes; this plan is the one the WSOLA engine already gets right.)
        dub_t = t_frames + off * FR_S
        grid = np.arange(len(over) // RB.HOP + 1) * RB.HOP / sr
        off_rb = np.interp(grid, dub_t, -off * FR_S) * sr / RB.HOP
        cand = RB.stretch_phrases(over.mean(1).astype(np.float32), off_rb, sr, audio=over, mode=mode)
        candidates.append((f"Rubber Band engine, {mode}", cand))
    if engine in ("wsola", "auto") or not candidates:
        fn = lambda t: float(np.interp(t / sr, t_frames, off * FR_S))
        candidates.append(("WSOLA engine", wsola_warp(over, sr, fn)))
    # check every result with an independent measure, keep the best, refuse anything not tighter than the input
    L_, O_ = only_open(lead, sr, protect), only_open(over, sr, protect)
    ref = onset_lag_ms(L_, O_, sr)
    scored = [(onset_lag_ms(L_, only_open(c, sr, protect), sr), name, c) for name, c in candidates]
    best = min(scored, key=lambda x: x[0])
    for sc, name, _ in scored:
        notes.append(f"{name}: independent check {ref:.0f} → {sc:.0f} ms")
    if best[0] >= ref - 1.0:
        raise RefusedAlign(f"{Path(over_path).name}: no engine made it tighter (independent check {ref:.0f} ms before, "
                           f"best {best[0]:.0f} ms after); nothing written")
    out = best[2]
    notes.append(f"kept: {best[1]}")
    if pmask.any():
        out = AO.splice_protected(over, out, pmask, sr)
    if trim:
        out, frac = trim_tails(lead, out, sr)
        notes.append(f"tails trimmed on {frac * 100:.0f}% of its sung time")
    if level is not None:
        la, lo = dsp.active_lufs(lead, sr), dsp.active_lufs(out, sr)
        g = (la + level) - lo
        out *= dsp.undb(g)
        notes.append(f"level {g:+.1f} dB → {level:+g} dB under the lead")
    after = residual_ms(lead, out, sr, max_ms)
    od = out_at(outdir, "vocalign")
    path = dsp.save(od / f"{Path(over_path).stem} (aligned).wav", out, sr, 24)
    moved = float(np.mean(np.abs(off[both]) * FR_S * 1000 > 5)) if both.any() else 0
    return dict(file=Path(over_path).name, before=before, after=after, moved=moved, notes=notes, out=path,
                max_shift=float(np.max(np.abs(off)) * FR_S * 1000), plan=off, src=str(over_path))


def grid_lag(env, n, bpm, max_ms=60.0, grid=None):
    """Per bar: how many 10 ms frames the stack's onsets sit late (+) or early (-) against the song's own grid
    (straight 8ths/16ths, or triplets where the song uses them: detected from these onsets unless given),
    smoothed over ~5 bars. Gaussian score around each grid line, searched within +-max_ms."""
    from scipy.signal import find_peaks
    spb = 60 / bpm
    W = int(4 * spb / FR_S)
    M = int(max_ms / 1000 / FR_S)
    if grid is None:
        from hypnomix.core import grid as G
        pk, pr = find_peaks(env, height=env.max() * 0.15 if env.max() > 0 else 1, distance=5)
        grid = G.detect(pk * FR_S / spb, pr["peak_heights"], 4)
    lags = []
    for s0 in range(0, n - W, W):
        seg = env[s0:s0 + W]
        if seg.sum() < 1e-3:
            lags.append(np.nan); continue
        bar = s0 // W
        lines = np.array(sorted({p for p in grid.positions(bar)} | {12})) / 12      # in-beat fractions
        k = np.arange(s0, s0 + W)
        best, bl = -1.0, 0
        for L in range(-M, M + 1):
            fr = ((k - L) * FR_S / spb) % 1.0
            d = np.min(np.abs(fr[:, None] - lines[None, :]), axis=1) * spb / FR_S     # frames to the nearest line
            sc = float((seg * np.exp(-0.5 * (d / 1.5) ** 2)).sum())
            if sc > best:
                best, bl = sc, L
        lags.append(bl)
    lags = np.array(lags, float)
    if not np.isfinite(lags).any():
        return np.zeros(n)
    idx = np.flatnonzero(np.isfinite(lags))
    lags = np.interp(np.arange(len(lags)), idx, lags[idx])
    from scipy.ndimage import uniform_filter1d
    lags = uniform_filter1d(lags, 5, mode="nearest")
    centres = np.arange(len(lags)) * W + W / 2
    return np.interp(np.arange(n), centres, lags)


def _resolve_groove(groove=None, groove_from=None, bpm=None):
    """Load a groove dict from a saved name/JSON path (`groove`) or extract one from a drum audio file (`groove_from`)."""
    from hypnomix.session import groove as GR
    if groove_from is not None:
        if not bpm or float(bpm) <= 0:
            raise ValueError("--bpm is required when using --groove-from")
        return GR.extract_from_audio(groove_from, bpm=float(bpm))
    if groove is not None:
        return groove if isinstance(groove, dict) else GR.load_groove(groove)
    return None


def _groove_bar_positions(groove, bar_idx):
    """Return sorted target beat positions within one bar (0..bpb) for `groove`, preserving triplets."""
    bpb = float(groove.get("bpb", 4))
    grid = int(groove.get("grid", 16))
    bars = int(groove.get("bars", 1))
    b_mod = bar_idx % max(1, bars)
    g_timing = groove["timing"]
    step = bpb / grid

    straight_pos = []
    for s in range(grid):
        idx = (b_mod * grid + s) % len(g_timing)
        straight_pos.append(s * step + float(g_timing[idx]))

    if groove.get("has_triplets") and groove.get("triplet_timing"):
        t_timing = groove["triplet_timing"]
        t_grid = int(groove.get("triplet_grid", 12))
        t_step = bpb / t_grid
        triplet_pos = []
        for s in range(t_grid):
            idx = (b_mod * t_grid + s) % len(t_timing)
            triplet_pos.append(s * t_step + float(t_timing[idx]))
        feel = groove.get("feel", "triplet8")
        if feel in ("triplet8", "triplet16"):
            return np.array(sorted(set(triplet_pos + [bpb])), float)
        return np.array(sorted(set(straight_pos + triplet_pos + [bpb])), float)

    return np.array(sorted(set(straight_pos + [bpb])), float)


def groove_lag(env, n, bpm, groove, max_ms=60.0):
    """Per bar: how many 10 ms frames the audio's onsets sit late (+) or early (-) against a human drum groove
    (instead of a rigid machine grid), preserving swing/micro-timing and triplet feel."""
    bpb = float(groove.get("bpb", 4))
    spb = 60.0 / float(bpm)
    W = int(bpb * spb / FR_S)
    M = int(max_ms / 1000 / FR_S)
    if W <= 0 or n < W:
        return np.zeros(n)
    lags = []
    for s0 in range(0, n - W, W):
        seg = env[s0:s0 + W]
        if seg.sum() < 1e-3:
            lags.append(np.nan)
            continue
        bar = s0 // W
        lines = _groove_bar_positions(groove, bar)
        k = np.arange(s0, s0 + W)
        best, bl = -1.0, 0
        for L in range(-M, M + 1):
            in_bar = ((k - L) * FR_S / spb) % bpb
            d = np.min(np.abs(in_bar[:, None] - lines[None, :]), axis=1) * spb / FR_S
            sc = float((seg * np.exp(-0.5 * (d / 1.5) ** 2)).sum())
            if sc > best:
                best, bl = sc, L
        lags.append(bl)
    lags = np.array(lags, float)
    if not np.isfinite(lags).any():
        return np.zeros(n)
    idx = np.flatnonzero(np.isfinite(lags))
    lags = np.interp(np.arange(len(lags)), idx, lags[idx])
    from scipy.ndimage import uniform_filter1d
    lags = uniform_filter1d(lags, 5, mode="nearest")
    centres = np.arange(len(lags)) * W + W / 2
    return np.interp(np.arange(n), centres, lags)


def groove_offset_curve(y, sr, bpm, groove, amount=0.5, max_ms=60.0):
    """Build a per-10ms-frame offset curve (in frames) nudging onsets in `y` toward `groove`'s micro-timing.

    Follows `wsola_warp` convention: `y_out[t] ≈ y_in[t + off(t) * FR_S]`.
    When a hit should move later by `+dt` seconds (e.g. swung offbeat), `off = -dt / FR_S`.
    """
    import librosa
    from scipy.ndimage import uniform_filter1d
    from hypnomix.session import groove as GR

    amount = max(0.0, min(1.0, float(amount)))
    n_frames = int(len(y) / sr / FR_S) + 1
    if amount <= 0.0 or n_frames <= 1:
        return np.zeros(n_frames)
    if not bpm or float(bpm) <= 0:
        raise ValueError("the groove needs the song's tempo: pass bpm (beats per minute, above 0)")
    spb = 60.0 / float(bpm)
    mono = (y.mean(axis=1) if y.ndim > 1 else y).astype(np.float32)
    if sr != GR.SR_O:
        mono = librosa.resample(mono, orig_sr=sr, target_sr=GR.SR_O)
    env = librosa.onset.onset_strength(y=mono, sr=GR.SR_O, hop_length=GR.HOP_O)
    frames = librosa.onset.onset_detect(onset_envelope=env, sr=GR.SR_O, hop_length=GR.HOP_O,
                                        backtrack=True, units="frames")
    if len(frames) == 0:
        return np.zeros(n_frames)
    secs = frames * GR.HOP_O / GR.SR_O
    beats = secs / spb
    cap_s = max_ms / 1000.0
    anchor_t = []
    anchor_off = []
    for t_s, b in zip(secs, beats):
        target_b, _ = GR.groove_target_beat(groove, float(b))
        delta_s = float(np.clip((target_b - float(b)) * spb, -cap_s, cap_s))
        # Target time in output is t_s + amount * delta_s; wsola reads input at t + off_s => off_s = -amount * delta_s
        anchor_t.append(t_s + amount * delta_s)
        anchor_off.append(-amount * delta_s / FR_S)
    t_grid = np.arange(n_frames) * FR_S
    order = np.argsort(anchor_t, kind="stable")       # two close hits can swap places once moved: interp needs them in order
    off = np.interp(t_grid, np.asarray(anchor_t)[order], np.asarray(anchor_off)[order])
    off = uniform_filter1d(off, 3, mode="nearest")
    return off


def align_to_groove(audio_path, bpm, groove=None, groove_from=None, groove_amount=0.5, max_ms=60.0, outdir=None):
    """Nudge an audio track's timing toward a detected human drum groove instead of a rigid machine grid."""
    g = _resolve_groove(groove=groove, groove_from=groove_from, bpm=bpm)
    if g is None:
        raise ValueError("pass either groove or groove_from")
    y, sr = dsp.load(audio_path)
    off = groove_offset_curve(y, sr, bpm, g, amount=groove_amount, max_ms=max_ms)
    t_frames = np.arange(len(off)) * FR_S
    fn = lambda t: float(np.interp(t / sr, t_frames, off * FR_S))
    warped = wsola_warp(y, sr, fn)
    out_path = None
    if outdir is not None:
        od = out_at(outdir, "vocalign")
        out_path = dsp.save(od / f"{Path(audio_path).stem} (grooved).wav", warped, sr, 24)
    return dict(audio=warped, sr=sr, plan=off, groove=g, out=out_path)


def stack_align(paths, outdir=None, strength=0.1, grid=0.3, bpm=None, max_ms=120.0, same_words=0.6,
                fix_over_ms=30.0, fix_strength=0.8, protect=(), sync=(), keep_ms=8.0, max_stretch=0.25,
                lead_weight=1.0, ends=True, groove=None, groove_from=None, groove_amount=0.5, macro_phrase=True):
    """Gentle group alignment, syllable by syllable: nobody is forced onto one lead (studio/stacktime.py).

    Every syllable two or more parts sing together gets a target: the group's middle (weighted median; the first
    part can weigh more with lead_weight; with --bpm the target leans `grid` of the way to the grid, or with
    --groove / --groove-from toward the detected human drum groove, never by more than keep_ms). A part within
    keep_ms of it is not touched. Past that it moves a share of the rest, growing smoothly from `strength` to
    `fix_strength` as the error reaches fix_over_ms (or the song's own looseness), scaled down where the onset is
    unsure, capped at max_ms. Each part gets one smooth warp: consonants and attacks are copied, the stretch is
    taken in the vowels and the gaps (speed within 1 +- max_stretch), cut-offs are lined up too (ends), pitch
    untouched. Every part is checked afterwards and kept only if it ends up closer."""
    from hypnomix.studio import stacktime as ST
    audio = {}
    sr = None
    for p_ in paths:
        y, sr_ = dsp.load(p_, sr)
        sr = sr or sr_
        audio[p_] = y
    n_s = max(len(y) for y in audio.values())
    audio = {k: np.pad(y, ((0, n_s - len(y)), (0, 0))) for k, y in audio.items()}
    ref = paths[0]
    if macro_phrase and len(paths) >= 2:
        audio_m, macro_moves = ST.macro_phrase_align(audio, sr, ref, protect=protect)
    else:
        audio_m, macro_moves = audio, {p_: [] for p_ in paths}
    an = ST.analyse(audio_m, sr, weights={ref: lead_weight})
    n = int(n_s / sr / FR_S) + 1
    cap = max_ms / 1000 / FR_S
    loaded_groove = _resolve_groove(groove=groove, groove_from=groove_from, bpm=bpm)
    gshift = np.zeros(n)
    g_weight = 0.0
    if loaded_groove is not None and bpm and groove_amount > 0:
        env = np.zeros(n)
        for p_ in paths:
            env += onset_env(audio_m[p_], sr, n)
        gshift = groove_lag(env, n, bpm, loaded_groove, max_ms=max_ms)
        g_weight = max(0.0, min(1.0, float(groove_amount)))
    elif grid > 0 and bpm:
        env = np.zeros(n)
        for p_ in paths:
            env += onset_env(audio_m[p_], sr, n)
        gshift = grid_lag(env, n, bpm)
        g_weight = float(grid)
    t_frames = np.arange(n) * FR_S
    gfn = (lambda t: g_weight * float(np.interp(t, t_frames, gshift)) * FR_S) if (g_weight > 0 and bpm) else None
    pmasks, synced = {}, {}

    def edit(p_, o):
        pmasks[p_] = np.zeros(len(o), bool)
        if sync:     # the first part is the guide: it holds still there, the others land exactly on it
            pts = [(g, g) for g, _ in sync] if p_ == ref else sync
            o, synced[p_] = AO.sync_plan(o, pts, audio_m[ref], audio_m[p_], sr, cap)
        if protect:
            o, pmasks[p_] = AO.protect_plan(o, protect)
        return o
    outs, plans, info = ST.fix(audio_m, sr, strength, fix_strength, fix_over_ms / 1000, keep_ms / 1000, max_ms / 1000,
                               max_stretch, ref, lead_weight, ends, gfn, edit, an,
                               min_conf=0.25 if same_words > 0 else 0.0)
    if ends and len(paths) >= 2:
        outs = ST.sync_phrase_releases(outs, sr, ref, protect=protect)
    for p_ in paths:
        if pmasks.get(p_) is not None and pmasks[p_].any():
            outs[p_] = AO.splice_protected(audio[p_], outs[p_], pmasks[p_], sr)
    # where every planned syllable landed (onsets found again in the rendered parts)
    after = {p_: (dict(onsets={p_: ST.find_onsets(c_)}, releases={p_: ST.find_releases(c_)}))
             for p_, c_ in ((p_, ST.cues(outs[p_], sr)) for p_ in paths if outs[p_] is not audio[p_])}
    rows_ = info["rows"]
    for p_, a_ in after.items():
        ST.realised(an, a_, [r for r in rows_ if r["part"] == p_])
    open_ = lambda r: not any(x0 <= r["t"] < x1 for x0, x1 in protect)
    od = out_at(outdir, "vocalign")
    rows, worst = [], []
    fix_over = info["fix_over_s"]
    def mix(src, skip):                     # the other parts summed one at a time (the same sum as stacking them all
        tot = None                          # first, without holding every part's mono copy at once)
        for q in paths:
            if q != skip:
                m = src[q].mean(1)
                if tot is None:
                    tot = m
                else:
                    tot += m
        return tot[:, None]
    for p_ in paths:
        o, out = plans[p_], outs[p_]
        mine = [r for r in rows_ if r["part"] == p_ and r["kind"] == "on"]
        asked = [r for r in mine if abs(r.get("move", 0.0)) > 0 and open_(r)]
        # its own syllables: distance from the group's middle before, and where they landed after
        own_b = [abs(r["err"]) for r in asked]
        own_a = [abs(r["err"] - r.get("got", r["move"])) for r in asked]
        before = onset_lag_ms(only_open(mix(audio, p_), sr, protect), only_open(audio[p_], sr, protect), sr)
        aft = onset_lag_ms(only_open(mix(outs, p_), sr, protect), only_open(out, sr, protect), sr)
        sp = ST.speed_report(an["cues"][p_], o)
        n_on = len(an["onsets"][p_])
        row = dict(file=Path(p_).name, before_ms=round(before), after_ms=round(aft),
                   shared_pct=round(100 * len(mine) / n_on) if n_on else 0, onsets=n_on, matched=len(mine),
                   unsure=sum(1 for r in mine if r.get("skipped")), moved=len(asked),
                   median_move_ms=round(float(np.median([abs(r["move"]) for r in asked])) * 1000, 1) if asked else 0.0,
                   max_move_ms=round(float(np.abs(o).max() * FR_S * 1000), 1),
                   max_stretch_pct=round(sp["max_stretch"] * 100), max_jerk_pct=round(sp["max_jerk"] * 100, 1))
        if asked:
            row["own_before_ms"], row["own_after_ms"] = round(float(np.mean(own_b)) * 1000), round(float(np.mean(own_a)) * 1000)
        for r in mine:
            if abs(r["err"]) > fix_over and open_(r) and not r.get("skipped"):
                worst.append(dict(part=Path(p_).name, at_s=round(r["t"], 2), err_ms=round(r["err"] * 1000),
                                  move_ms=round(r.get("move", 0.0) * 1000)))
        clicks = ST.click_score(audio_m[p_], out, sr, o) if out is not audio_m[p_] else 0
        if out is audio[p_]:
            row["kept"] = False
            row["note"] = ("already within the kept spread everywhere: left as it was" if mine
                           else "never shares syllables with another part: left as it was")
        elif clicks > 2:
            row["kept"] = False
            row["note"] = f"the render left {clicks} click(s): left as it was"
        elif asked and not macro_moves.get(p_) and np.mean(own_a) >= np.mean(own_b) and aft > before + 2.0:
            row["kept"] = False
            row["note"] = "did not measure closer to the others: left as it was"
        else:
            row["kept"] = True
            row["out"] = str(dsp.save(od / f"{Path(p_).stem} (stack aligned).wav", out, sr, 24))
        rows.append(row)
    # the stack as a whole: spread per syllable before, and after with the parts that were kept
    kept = {Path(p_).name for p_, r in zip(paths, rows) if r["kept"]}
    sb, sa, wide_b, wide_a = [], [], 0, 0
    for e in an["events"]:
        mem = [r for r in rows_ if r["kind"] == "on" and abs(r["centre"] - e["t"]) < 1e-9 or
               (r["kind"] == "on" and r["part"] in e["members"] and abs(r["t"] - e["members"][r["part"]][0]) < 1e-9)]
        if len(mem) < 2:
            continue
        tb = np.array([r["t"] for r in mem])
        ta = np.array([r["t"] - (r.get("got", r.get("move", 0.0)) if Path(r["part"]).name in kept else 0.0) for r in mem])
        sb.append(np.mean(np.abs(tb - np.median(tb)))); sa.append(np.mean(np.abs(ta - np.median(ta))))
        wide_b += (tb.max() - tb.min()) > 0.04; wide_a += (ta.max() - ta.min()) > 0.04
    worst.sort(key=lambda w: -abs(w["err_ms"]))
    for r, p_ in zip(rows, paths):
        r["src"], r["plan"] = str(p_), plans.get(p_)
    return rows, dict(grid_offset_ms=round(float(np.median(gshift)) * FR_S * 1000, 1), grid=grid, strength=strength,
                      groove_name=loaded_groove.get("name") if loaded_groove else None,
                      groove_feel=loaded_groove.get("feel") if loaded_groove else None,
                      groove_amount=g_weight if loaded_groove else 0.0,
                      fix_over_ms=round(fix_over * 1000), worst=worst, syllables=len(sb),
                      spread_before_ms=round(float(np.median(sb)) * 1000, 1) if sb else 0.0,
                      spread_after_ms=round(float(np.median(sa)) * 1000, 1) if sa else 0.0,
                      wide_before_pct=round(100 * wide_b / len(sb)) if sb else 0,
                      wide_after_pct=round(100 * wide_a / len(sb)) if sb else 0,
                      cutoffs=len(an["release_events"]))


def build_parser():
    ap = argparse.ArgumentParser(prog="hypnomix vocalign", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("lead"); ap.add_argument("overdubs", nargs="+")
    ap.add_argument("--strength", type=_cli_args.number(0, 1), default=0.5,
                    help="to the lead: how far the parts move toward it, 0 to 1 (default 0.5: halfway; 1 = all the way)")
    ap.add_argument("--max-ms", type=float, default=150)
    ap.add_argument("--trim-tails", action="store_true")
    ap.add_argument("--level", type=float)
    ap.add_argument("--out")
    ap.add_argument("--engine", choices=["auto", "rubberband", "wsola"], default="auto")
    AO.add_reference_flags(ap)
    ap.add_argument("--stack-strength", type=float, default=0.1,
                    help="stack mode: how far a syllable that is only a little off moves toward the group (very gentle: 0.1)")
    ap.add_argument("--fix-over-ms", type=float, default=30.0,
                    help="stack mode: a syllable this far off the group (or the song's own looseness, if more) gets the "
                         "full --fix-strength; between --keep-ms and this the share grows smoothly")
    ap.add_argument("--fix-strength", type=float, default=0.8, help="stack mode: how far the clearly-off syllables move (0.8)")
    ap.add_argument("--keep-ms", type=float, default=8.0,
                    help="stack mode: the spread that stays. A syllable within this of the group's middle is not "
                         "touched, and nothing is ever pulled closer than this (8)")
    ap.add_argument("--max-stretch", type=float, default=0.25,
                    help="stack mode: the most a vowel may be sped up or slowed down to get there (0.25 = 25%%)")
    ap.add_argument("--lead-weight", type=float, default=1.0,
                    help="stack mode: how much the first part counts when the group's middle is found (1 = like "
                         "everyone else; 3 leans the stack toward it)")
    ap.add_argument("--no-ends", action="store_true", help="stack mode: leave the cut-offs (ends of held notes) alone")
    ap.add_argument("--grid", type=float, default=0.3, help="stack mode: share of the stack's lag to the 8th-note grid (needs --bpm)")
    ap.add_argument("--bpm", type=_cli_args.number(20, 400), help="stack mode: the song's tempo, for the grid or groove pull (20 to 400)")
    ap.add_argument("--groove", metavar="NAME_OR_JSON",
                    help="nudge timing toward a saved human groove (name or JSON path) instead of a rigid machine grid (needs --bpm)")
    ap.add_argument("--groove-from", metavar="DRUM.wav",
                    help="scan a drum audio file and nudge timing toward its detected human groove instead of a rigid machine grid (needs --bpm)")
    ap.add_argument("--groove-amount", type=_cli_args.number(0, 1), default=0.5,
                    help="0 to 1: how strongly to pull timing toward --groove / --groove-from (default 0.5)")
    ap.add_argument("--cap-ms", type=float, default=120.0, help="stack mode: never move anything more than this")
    ap.add_argument("--same-words", type=float, default=0.6,
                    help="stack mode: only syllables two or more parts clearly sing together are moved; 0 also moves "
                         "the ones the matching is unsure about")
    ap.add_argument("--mode", choices=["tight", "gentle"], default="tight",
                    help="Rubber Band engine: tight (closest timing) or gentle (smoother speed changes, less warble)")
    g = ap.add_argument_group("presets, protected areas and sync points")
    g.add_argument("--preset", help="a starting point: " + ", ".join(AO.PRESETS) + " (options you give still win; "
                   "--list-presets says what each sets)")
    g.add_argument("--list-presets", action="store_true", help="show the presets and exit")
    g.add_argument("--protect", action="append", metavar="START-END",
                   help="never move anything here (seconds or m:ss, e.g. 62-70.5 or 1:02-1:10.5; repeat or comma-separate)")
    g.add_argument("--sync", action="append", metavar="T or G=P",
                   help="line up exactly here: T = the onsets of guide and part near T seconds; G=P = the guide's "
                        "moment G is the part's moment P (repeat or comma-separate)")
    g.add_argument("--no-timing", action="store_true", help="skip the timing step (pitch / formant only)")
    g = ap.add_argument_group("pitch matching (off unless --pitch is given)")
    g.add_argument("--pitch", type=float, default=0.0,
                   help="0-1: how far each note moves toward the guide's (doubles) or toward its interval to the guide "
                        "(harmonies). 0.35 is gentle; 0 = off")
    g.add_argument("--vibrato", type=float, default=0.0, help="0-1: doubles also take on this share of the guide's vibrato and inflection")
    g.add_argument("--pitch-tolerance", type=float, default=20.0, help="cents: notes closer than this are left alone (20)")
    g.add_argument("--pitch-max", type=float, default=25.0, help="cents: never move a note more than this (25)")
    g.add_argument("--pitch-only", choices=["all", "doubles", "harmonies"], default="all", help="which parts' notes to match")
    g.add_argument("--chords", metavar="INSTRUMENTAL.wav", help="the song without vocals, from the same start: the chord under "
                   "every note is checked before it moves")
    g.add_argument("--ref", metavar="MIX.wav", help="the mix, for the chord check when there's no --chords")
    g.add_argument("--no-chord-check", action="store_true", help="match pitch without checking the chord (not recommended)")
    g = ap.add_argument_group("formant and transpose")
    g.add_argument("--formant", action="append", metavar="SEMIS or PART=SEMIS",
                   help="formant shift in semitones, pitch unchanged (+0.3: a slightly smaller, brighter voice); "
                        "for every part, or one part by file name: \"Double L.wav=0.4\"")
    g.add_argument("--transpose", action="append", metavar="SEMIS or PART=SEMIS", help="move the pitch, formants kept")
    g.add_argument("--formant-at", action="append", metavar="START-END", help="only shift formant / transpose inside these ranges")
    return ap


def per_part(items, name):
    """--formant 0.3 --formant "Double L.wav=0.5" -> the value for one part (by file name or stem), else the global one."""
    val, glob = None, 0.0
    for it in items or ():
        try:
            if "=" in it:
                k, v = it.rsplit("=", 1)
                if k.strip() in (name, Path(name).stem):
                    val = float(v)
            else:
                glob = float(it)
        except ValueError:
            sys.exit(f"{it!r}: the amount must be a number of semitones (0.3, or \"Part.wav=0.5\" for one part)")
    return glob if val is None else val


_last_plans = {}      # part path -> the move it got (10 ms frames, + = pulled earlier), for alignset's warp markers


def timing_stage(a, od):
    """The timing step. Returns (report lines, {part path: written path or None})."""
    outs = {}
    _last_plans.clear()
    ref = getattr(a, "_reference", None) or ("average" if len(a.overdubs) >= 2 and not a.to_lead else "lead")
    if ref == "average":
        rows, meta = stack_align([a.lead] + a.overdubs, a.out, a.stack_strength, a.grid if a.bpm else 0.0, a.bpm, a.cap_ms,
                                 a.same_words, a.fix_over_ms, a.fix_strength, a._protect, a._sync, a.keep_ms,
                                 a.max_stretch, a.lead_weight, not a.no_ends,
                                 groove=getattr(a, "groove", None),
                                 groove_from=getattr(a, "groove_from", None),
                                 groove_amount=getattr(a, "groove_amount", 0.5))
        for r in rows:
            outs[r["src"]] = r.get("out")
            if r.get("out"):
                _last_plans[r["src"]] = r["plan"]
        groove_note = (
            f"; the whole stack leans {meta['groove_amount']:.0%} of the way toward the human drum groove "
            f"'{meta['groove_name']}' ({meta['groove_feel']}, {a.bpm:g} BPM; sat {meta['grid_offset_ms']:+.0f} ms off it)"
            if meta.get("groove_name") and a.bpm
            else (f"; the whole stack leans {a.grid:.0%} of the way toward the grid at {a.bpm:g} BPM (it sat "
                  f"{meta['grid_offset_ms']:+.0f} ms off it)" if a.bpm else " (no --bpm: no grid pull)")
        )
        md = [f"# Gentle stack alignment ({len(rows)} parts)", "",
              f"Syllable by syllable ({meta['syllables']} shared syllables, {meta['cutoffs']} shared cut-offs): the target "
              f"is the group's middle, not one part. Within {a.keep_ms:g} ms of it nothing is touched; past that a syllable "
              f"moves {a.stack_strength:.0%} of the rest, growing smoothly to {a.fix_strength:.0%} once it is "
              f"{meta['fix_over_ms']} ms off (the song's own looseness or {a.fix_over_ms:g} ms, whichever is more); less "
              "where the onset is unsure"
              + groove_note
              + f"; never more than {a.cap_ms:g} ms.", "",
              f"**Spread per syllable (how far a part sits from the group's middle, typical): {meta['spread_before_ms']:g} ms "
              f"→ {meta['spread_after_ms']:g} ms. Syllables more than 40 ms wide: {meta['wide_before_pct']}% → "
              f"{meta['wide_after_pct']}%.**", "",
              "One smooth warp per part: consonants and attacks are copied as they are, the stretch is taken in the vowels "
              f"and the gaps (speed within ±{a.max_stretch:.0%}), pitch untouched. Wherever nothing moves, the original audio "
              "is kept sample for sample. Before / after below is an independent check (distance from the other parts).", "",
              "| part | syllables shared | moved | before | after | median move | biggest move | most stretch | result |",
              "|---|---|---|---|---|---|---|---|---|"]
        for r in rows:
            fw = (f" (its moved syllables {r['own_before_ms']} → {r['own_after_ms']} ms from the middle)"
                  if r.get("own_before_ms") is not None else "")
            md.append(f"| {r['file']} | {r['matched']} of {r['onsets']} | {r['moved']} | {r['before_ms']} ms | {r['after_ms']} ms | "
                      f"{r['median_move_ms']} ms | {r['max_move_ms']} ms | {r['max_stretch_pct']}% | "
                      f"{('written' if r['kept'] else r['note']) + fw} |")
        if meta["worst"]:
            ws = sorted(meta["worst"], key=lambda w: w["at_s"])
            areas, cur = [], [ws[0]]
            for w in ws[1:]:
                if w["at_s"] - cur[-1]["at_s"] <= 2.0:
                    cur.append(w)
                else:
                    areas.append(cur); cur = [w]
            areas.append(cur)
            mmss = lambda t: f"{int(t // 60)}:{t % 60:04.1f}"
            md += ["", "Problem areas (syllables out of time with each other):", ""]
            for ar in sorted(areas, key=lambda g: -max(abs(w["err_ms"]) for w in g)):
                who = {}
                for w in ar:
                    who.setdefault(w["part"], []).append(w["err_ms"])
                desc = ", ".join(f"{k} {'late' if np.median(v) > 0 else 'early'} ({abs(int(np.median(v)))} ms)" for k, v in who.items())
                md.append(f"- {mmss(ar[0]['at_s'])}–{mmss(ar[-1]['at_s'] + 0.3)}: {len(ar)} syllable(s): {desc}")
            md += ["", "Worst syllables, most off first:", "",
                   "| part | at | off the group | moved |", "|---|---|---|---|"]
            md += [f"| {w['part']} | {int(w['at_s'] // 60)}:{w['at_s'] % 60:05.2f} | {w['err_ms']:+d} ms | {-w['move_ms']:+d} ms |"
                   for w in meta["worst"][:20]]
        else:
            md += ["", "No syllable was clearly off the group: only the gentle nudge was applied."]
        md += ["", *[f"- `{r['out']}`" for r in rows if r.get("out")]]
        return md, outs
    rows, refused = [], []
    for o in a.overdubs:
        print(f"aligning {Path(o).name} to {Path(a.lead).name} …", file=sys.stderr)
        try:
            rows.append(align(a.lead, o, a.strength, a.max_ms, a.trim_tails, a.level, od, a.engine, a.mode,
                              a._protect, a._sync))
            outs[o] = str(rows[-1]["out"])
            _last_plans[o] = rows[-1]["plan"]
        except RefusedAlign as e:
            refused.append(str(e))
            outs[o] = None
            print(f"REFUSED {e}", file=sys.stderr)
    md = [f"# Vocal alignment to {Path(a.lead).name}", "",
          "Timing difference from the lead while both sing (median / worst 5%):", "",
          "| overdub | before | after | frames moved >5 ms | biggest shift | notes |", "|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['file']} | {r['before'][0]:.0f} / {r['before'][1]:.0f} ms | {r['after'][0]:.0f} / {r['after'][1]:.0f} ms | "
                  f"{r['moved'] * 100:.0f}% | {r['max_shift']:.0f} ms | {'; '.join(r['notes'])} |")
    md += ["", "Under ~10 ms reads as one voice; 20–40 ms as a natural double; above that, flams and smeared consonants.",
           f"Each part moved {a.strength:.0%} of the way toward the lead (--strength; the default is 50%, 1.0 goes all the way).", "", *[f"- `{r['out']}`" for r in rows]]
    if refused:
        md += ["", "Refused (the result would not have been tighter than the take; the take is fine as it is, or "
                   "needs a hand):", "", *[f"- {x}" for x in refused]]
    return md, outs


def pitch_and_formant(a, od, outs):
    """After timing: pitch matching against the guide, then formant / transpose. Writes one final file per part."""
    import soundfile as sf
    from hypnomix.studio import pitchmatch as PM, formant as FM, chords as CH
    want_pitch = a.pitch > 0 or a.vibrato > 0
    if not (want_pitch or a.formant or a.transpose):
        return []
    md = ["", "## Pitch and formant", ""]
    chords = None
    if want_pitch and not a.no_chord_check:
        if a.chords:
            chords = CH.load(a.chords); md.append(f"Chord check: {Path(a.chords).name}.")
        elif a.ref:
            chords = CH.chroma(a.ref); md.append(f"Chord check: the mix {Path(a.ref).name} (an instrumental is surer).")
        else:
            sys.exit("refusing to match pitch without checking the chord under each note: pass --chords INSTRUMENTAL.wav "
                     "(the song without vocals) or --ref MIX.wav, or --no-chord-check")
    franges = AO.ranges(a.formant_at)
    guide_path = outs.get(a.lead) or a.lead               # in stack mode the guide may have been nudged too
    if want_pitch:
        guide, gsr = dsp.load(guide_path)
    else:                                                 # formant / transpose only: just its sample rate is needed
        guide, gsr = None, dsp.load(guide_path, dtype=np.float32)[1]
    if want_pitch:
        md += [f"Pitch: notes more than {a.pitch_tolerance:g} cents off the guide (or off their interval to it) moved "
               f"{a.pitch:.0%} of the way, never more than {a.pitch_max:g} cents"
               + (f"; doubles also take {a.vibrato:.0%} of the guide's vibrato" if a.vibrato else "") + ".", "",
               "| part | notes matched | median off before | left alone | flagged (halfway to another note) | asked (chord) | file |",
               "|---|---|---|---|---|---|---|"]
    rows = []
    for part in a.overdubs:
        src = outs.get(part) or part
        y, sr = dsp.load(src, gsr)
        stage = []
        if want_pitch:
            g = guide
            if len(g) < len(y):
                g = np.pad(g, ((0, len(y) - len(g)), (0, 0)))
            curve, notes = PM.plan(g[:len(y)], y, sr, a.pitch, a.vibrato, a.pitch_tolerance, a.pitch_max, chords,
                                   a._protect, a.pitch_only)
            by, med = PM.summary(notes)
            tmp = od / f".{Path(part).stem}.pitch.wav"
            inp = tmp.with_suffix(".in.wav")
            try:
                sf.write(str(inp), y, sr, subtype="FLOAT")    # exactly the audio that was analysed
                res = PM.apply(inp, tmp, curve, notes, sr, len(y), y.shape[1])
            finally:                                          # the work files never stay in the output folder,
                for t in (tmp, inp):                          # even when the pitch step stops with an error
                    try:
                        t.unlink()
                    except OSError:
                        pass
            if res is not None:
                y = res if res.ndim > 1 else res[:, None]
                stage.append(f"pitch {a.pitch:g}")
            asks = [r for r in notes if r["action"] == "ask"]
            rows.append((Path(part).name, by, med, asks))
        f, tr = per_part(a.formant, Path(part).name), per_part(a.transpose, Path(part).name)
        if abs(f) > 1e-4 or abs(tr) > 1e-4:
            before = y
            y = FM.shift(y, sr, f, tr, franges)
            if a._protect:                                     # protected areas stay exactly as sung here too
                pm = np.zeros(int(len(y) / sr / FR_S) + 1, bool)
                for x0, x1 in a._protect:
                    pm[int(x0 / FR_S):int(np.ceil(x1 / FR_S))] = True
                y = AO.splice_protected(before, y, pm, sr)      # `before` is already the take there, untouched
            if abs(f) > 1e-4:
                stage.append(f"formant {f:+g}")
            if abs(tr) > 1e-4:
                stage.append(f"transpose {tr:+g}")
        if stage:
            timing = "aligned, " if outs.get(part) else ""
            path = dsp.save(od / f"{Path(part).stem} ({timing}{', '.join(stage)}).wav", y, sr, 24)
            outs[part] = str(path)
    for name, by, med, asks in rows:
        fixed = by.get("fix", 0)
        md.append(f"| {name} | {fixed} | {med:.0f} c | {by.get('ok', 0)} | {by.get('flag', 0)} | {len(asks)} | |")
    for name, by, med, asks in rows:
        for r in asks:
            md.append(f"- ASK {name} at {int(r['t0'] // 60)}:{r['t0'] % 60:05.2f}: matching it would clash with the chord "
                      f"({r.get('chord', '?')}); the chord suggests {r.get('suggest')}. Left as sung.")
    md += ["", "Final files (timing, then pitch, then formant):", ""] + [f"- `{v}`" for v in outs.values() if v]
    return md


def name_lead(a):
    """--lead NAME: the named file becomes the lead (the first file takes its place among the parts)."""
    name = getattr(a, "lead_name", None)
    if not name:
        return
    files = [a.lead] + list(a.overdubs)
    hit = [f for f in files if name in (f, Path(f).name, Path(f).stem)] or \
          [f for f in files if Path(f).stem.lower().startswith(name.lower())]
    if len(hit) != 1:
        sys.exit(f"--lead {name!r} is " + ("not one of the files" if not hit else "more than one of the files")
                 + ": give the file name of one part (" + ", ".join(Path(f).name for f in files) + ")")
    a.lead, a.overdubs = hit[0], [f for f in files if f != hit[0]]


def main():
    if "--list-presets" in sys.argv:
        print("\n".join(AO.describe(k) for k in AO.PRESETS))
        return
    ap = build_parser()
    defaults = {k: ap.get_default(k) for k in vars(ap.parse_args(["x", "y"]))}
    a = ap.parse_args()
    if a.list_presets:
        print("\n".join(AO.describe(k) for k in AO.PRESETS))
        return
    AO.apply_preset(a, a.preset, defaults)
    if not a.no_timing:
        AO.reference(a, len(a.overdubs))              # the person's choice; a stack with none ends here, in one sentence
        name_lead(a)
    a._protect, a._sync = AO.ranges(a.protect), AO.syncs(a.sync)
    od = out_at(a.out, "vocalign")
    md, outs = (["# Vocal alignment", "", "Timing step skipped (--no-timing)."], {}) if a.no_timing else timing_stage(a, od)
    if AO.reference_line(a):
        md[1:1] = ["", AO.reference_line(a)]
    if a.preset:
        md[1:1] = ["", f"Preset: {AO.describe(a.preset)}"]
    if a._protect:
        md += ["", "Protected (left exactly as sung): " + ", ".join(f"{x:.2f}-{y:.2f} s" for x, y in a._protect)]
    md += pitch_and_formant(a, od, outs)
    (od / "VOCALIGN.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
