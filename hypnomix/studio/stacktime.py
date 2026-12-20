"""Stack timing, syllable by syllable: the engine behind the stack mode of `hypnomix vocalign` / `alignset`.

What it does, in order:

  onsets      every sung syllable of every part, from three cues at once (energy rising in five bands, spectral
              flux, the start of voicing), 5 ms frames, sub-frame peak; plus the cut-offs (where a part stops)
  matching    the parts' onsets are grouped into shared syllables: a rough lag per part first (what is sung, vowel
              by vowel, aligned between the parts), then a one-to-one, order-keeping assignment of onsets to
              syllables, so a missed or extra onset in one part cannot shift the ones after it
  targets     per syllable the group's robust centre (weighted median; the lead can weigh more), never one part
  moves       soft: nothing inside the kept spread, then a share of the rest that grows with the error; scaled by
              how sure the onset is; capped
  warp        one smooth curve per part: flat across each consonant and attack (they are copied, not stretched),
              the change taken in the vowels and gaps, with a limit on the stretch ratio
  render      WSOLA that only adds or drops whole pitch periods where the wave repeats, and never inside a
              transient: no pitch change, no doubled attacks

Convention (as vocalign): per 10 ms frame t the output plays the part's audio from t + o[t]; o > 0 = pulled earlier.
"""
import numpy as np

HOP_S = 0.005                    # analysis frame: 5 ms
SR_A = 16000
FR_S = 0.01                      # plan frame (vocalign's)


# ---------------------------------------------------------------------------------------------- analysis

def cues(y, sr):
    """One part -> dict(det, env, voiced, ref): detection function, level (dB), voicing 0..1, per 5 ms frame."""
    import librosa
    from scipy.ndimage import uniform_filter1d
    m = (y.mean(axis=1) if y.ndim > 1 else y).astype(np.float32)
    if sr != SR_A:
        m = librosa.resample(m, orig_sr=sr, target_sr=SR_A)
    hop, nfft = int(SR_A * HOP_S), 512
    X = np.abs(librosa.stft(m, n_fft=nfft, hop_length=hop, window="hann", center=True))
    P = X ** 2
    f = librosa.fft_frequencies(sr=SR_A, n_fft=nfft)
    tot = 10 * np.log10(P[(f >= 80)].sum(axis=0) + 1e-12)
    n = len(tot)
    if n < 8 or not np.isfinite(tot).any() or tot.max() < -90:
        z = np.zeros(n)
        return dict(det=z, env=np.full(n, -120.0), voiced=z, ref=-120.0, n=n, vrise=z)
    loud = tot[tot > tot.max() - 60]
    ref = float(np.percentile(loud, 95))
    env = uniform_filter1d(tot, 3, mode="nearest")
    # 1. energy rising in bands (a floor 50 dB under the part's level: rises out of the noise don't count)
    edges = [80, 300, 800, 2000, 4000, 8000]
    lag = 4                                                   # 20 ms
    band = np.zeros(n)
    for lo, hi in zip(edges, edges[1:]):
        e = 10 * np.log10(P[(f >= lo) & (f < hi)].sum(axis=0) + 1e-12)
        e = uniform_filter1d(np.maximum(e, ref - 50), 3, mode="nearest")
        r = np.zeros(n)
        r[lag:] = np.maximum(0.0, e[lag:] - e[:-lag])
        band += np.minimum(r, 30.0)
    # 2. spectral flux on a compressed spectrum
    C = np.log1p(100.0 * X / (X.max() + 1e-12))
    flux = np.zeros(n)
    flux[2:] = np.maximum(0.0, C[:, 2:] - C[:, :-2]).sum(axis=0)
    # 3. voicing: the autocorrelation peak between 80 and 500 Hz, gated by level
    ac = np.fft.irfft(P, axis=0)
    v = ac[SR_A // 500:SR_A // 80 + 1].max(axis=0) / (ac[0] + 1e-12)
    taper = 1.0 - (SR_A // 160) / nfft                         # the window shortens long lags: roughly undo it
    v = np.clip(v / taper, 0.0, 1.0) * (env > ref - 40)
    v = uniform_filter1d(v, 3, mode="nearest")
    vr = np.zeros(n)
    vr[lag:] = np.maximum(0.0, v[lag:] - v[:-lag])
    on = env > ref - 45

    def norm(c):
        s = np.percentile(c[on], 98) if on.sum() > 20 else c.max()
        return c / (s + 1e-9)
    det = 0.4 * norm(band) + 0.35 * norm(flux) + 0.25 * norm(vr)
    det = np.convolve(det, np.hanning(5) / np.hanning(5).sum(), mode="same")
    return dict(det=det, env=env, voiced=v, ref=ref, n=n, vrise=norm(vr))


def sung_segments(c, gate_db=30.0, join_s=0.10, min_s=0.08):
    """[(start, end)] in frames where the part sounds (level within gate_db of its own), short gaps closed."""
    on = c["env"] > c["ref"] - gate_db
    idx = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(np.int8), [0]])))
    segs = [[int(a), int(b)] for a, b in zip(idx[::2], idx[1::2])]
    out = []
    for a, b in segs:
        if out and a - out[-1][1] < join_s / HOP_S:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(a, b) for a, b in out if b - a >= min_s / HOP_S]


def find_onsets(c, min_sep_s=0.09, thr=0.12):
    """Syllable onsets of one part: [(time s, strength 0..1.5)], the peaks of the detection function that lead into
    singing. Where a consonant comes first and the voice starts within 90 ms, the onset is where the voice starts
    (the vowel is what the ear times a sung syllable by, and every part then marks the same point). Sub-frame by
    parabola."""
    from scipy.ndimage import maximum_filter1d, median_filter
    det, env, ref = c["det"], c["env"], c["ref"]
    n = c["n"]
    if n < 8 or det.max() <= 0:
        return []
    local = median_filter(det, int(0.5 / HOP_S) | 1, mode="nearest")
    pk = (det == maximum_filter1d(det, 13, mode="nearest")) & (det >= thr + 0.5 * local)
    cand = []
    for i in np.flatnonzero(pk):
        after = env[i:i + 12]
        if len(after) == 0 or after.mean() < ref - 38:         # nothing sung after it: a breath, a click, a tail
            continue
        strength = float(min(1.5, det[i]))
        vr = c["vrise"]
        j0, j1 = max(1, i - 4), min(n - 1, i + 19)
        if j1 > j0:
            j = j0 + int(np.argmax(vr[j0:j1]))
            if vr[j] >= 0.35 and j != i:
                i = j                                          # the voice starts here
        cur = vr if vr[i] >= 0.35 else det
        frac = 0.0
        if 0 < i < n - 1:
            d = cur[i - 1] - 2 * cur[i] + cur[i + 1]
            frac = float(np.clip(0.5 * (cur[i - 1] - cur[i + 1]) / d, -0.5, 0.5)) if d < 0 else 0.0
        cand.append(((i + frac) * HOP_S, strength))
    out = []
    for t, s in cand:                                          # closer than min_sep: the stronger one stays
        if out and t - out[-1][0] < min_sep_s:
            if s > out[-1][1]:
                out[-1] = (t, s)
        else:
            out.append((t, s))
    return out


def find_releases(c, min_gap_s=0.15):
    """Cut-offs: [(time s, strength)] where the part stops and stays silent for at least min_gap_s. The time is where
    the level falls through 20 dB under the note's own level (interpolated)."""
    env, n = c["env"], c["n"]
    segs = sung_segments(c)
    out = []
    for k, (a, b) in enumerate(segs):
        nxt = segs[k + 1][0] if k + 1 < len(segs) else n
        if b >= n - 2 or (nxt - b) * HOP_S < min_gap_s:
            continue
        body = env[max(a, b - int(0.4 / HOP_S)):b]
        if len(body) < 4:
            continue
        lvl = float(np.percentile(body, 80))
        thr = lvl - 20.0
        j = b - 1
        while j > a and env[j] < thr:
            j -= 1
        e = j + 1
        while e < n - 1 and env[e] >= thr:
            e += 1
        frac = 0.0
        if 0 < e < n and env[e - 1] > env[e]:
            frac = float(np.clip((env[e - 1] - thr) / (env[e - 1] - env[e]), 0.0, 1.0))
        t = (e - 1 + frac) * HOP_S
        fall = (lvl - float(env[min(n - 1, e + 6)])) / 30.0     # a clean stop falls fast; a fade is a vague cut-off
        out.append((t, float(np.clip(fall, 0.2, 1.0))))
    return out


def _shape(y, sr):
    """Per 10 ms frame: what is being sung, apart from the note: 12 cepstral coefficients of the spectral envelope
    (the vowel or consonant; a harmony a third above still has the lead's), normalised over the part's own singing;
    whether it sings; its level 0..1.2."""
    import librosa
    m = (y.mean(axis=1) if y.ndim > 1 else y).astype(np.float32)
    if sr != SR_A:
        m = librosa.resample(m, orig_sr=sr, target_sr=SR_A)
    S = librosa.feature.melspectrogram(y=m, sr=SR_A, n_fft=512, hop_length=160, n_mels=40, fmin=80, fmax=8000)
    L = 10 * np.log10(S + 1e-10)
    mf = librosa.feature.mfcc(S=L, n_mfcc=13)[1:]
    env = L.max(axis=0)
    loud = env[env > env.max() - 60]
    ref = np.percentile(loud, 95) if len(loud) else env.max()
    on = env > ref - 35
    if on.sum() < 5:
        return np.zeros((len(env), 12)), np.zeros(len(env), bool), np.zeros(len(env))
    mu, sd = mf[:, on].mean(axis=1, keepdims=True), mf[:, on].std(axis=1, keepdims=True) + 1e-6
    return ((mf - mu) / sd).T, on, np.clip((env - ref + 35) / 35, 0, 1.2)


def _dtw(A, B, R, pen=0.3):
    """Banded DTW of two parts' shapes (|i - j| <= R frames; steps (1,1), (1,0), (1,2), so no part ever stands still
    or runs more than double). Returns o per frame of A: B[i + o] sings what A[i] sings."""
    FA, onA, eA = A
    FB, onB, eB = B
    n = min(len(FA), len(FB))
    W = 2 * R + 1
    ks = np.arange(-R, R + 1)
    D = np.full((n, W), np.inf)
    step = np.zeros((n, W), np.int8)
    FBp = np.pad(FB[:n], ((R, R), (0, 0)))
    onBp = np.pad(onB[:n], (R, R))
    eBp = np.pad(eB[:n], (R, R))
    for i in range(n):
        ob = onBp[i:i + W]
        c = np.sqrt(((FBp[i:i + W] - FA[i]) ** 2).mean(axis=1)) if onA[i] else np.zeros(W)
        c = np.where(ob & onA[i], c, np.where(ob | onA[i], 1.6, 0.0)) + 2.0 * np.abs(eBp[i:i + W] - eA[i])
        if i == 0:
            D[0] = c + np.abs(ks) * 0.01
            continue
        p = D[i - 1]
        b = np.append(p[1:], np.inf) + pen
        d = np.insert(p[:-1], 0, np.inf) + pen
        best = np.minimum(p, np.minimum(b, d))
        step[i] = np.where(best == p, 0, np.where(best == b, 1, 2))
        D[i] = c + best
    k = int(np.argmin(D[n - 1] + np.abs(ks) * 1e-3))
    off = np.zeros(n)
    for i in range(n - 1, -1, -1):
        off[i] = ks[k]
        s = step[i, k]
        k = min(max(k + (1 if s == 1 else -1 if s == 2 else 0), 0), W - 1)
    return off


def rough_lags(audio, sr, max_s=0.2, max_pairs=6):
    """{part: function t -> rough lag (s, + = late)} of each part against the middle of the group, from aligning what
    the parts sing (vowels and consonants, level) pair by pair and taking, per moment, the median over the parts
    singing then. 10 ms steps: only a first guess, so that syllables sung far apart are still grouped together."""
    from scipy.ndimage import median_filter
    parts = list(audio)
    F = {p: _shape(audio[p], sr) for p in parts}
    n = min(len(F[p][0]) for p in parts)
    R = int(max_s / 0.01)
    L = {}
    for i, a in enumerate(parts):
        for b in parts[i + 1:i + 1 + max_pairs]:
            if F[a][1].sum() < 20 or F[b][1].sum() < 20:
                continue
            L[(a, b)] = _dtw(F[a], F[b], R)[:n]
    t = np.arange(n) * 0.01
    out = {}
    for p in parts:
        rel = [np.zeros(n)]
        ok = [np.ones(n, bool)]
        for q in parts:
            if (p, q) in L:
                rel.append(-L[(p, q)])
            elif (q, p) in L:
                rel.append(L[(q, p)])
            else:
                continue
            from scipy.ndimage import maximum_filter1d
            ok.append(maximum_filter1d(F[q][1][:n].astype(np.int8), 31) > 0)
        rel, ok = np.array(rel), np.array(ok)
        med = np.ma.median(np.ma.masked_array(rel, ~ok), axis=0).filled(0.0) * 0.01
        sing = F[p][1][:n]
        if sing.sum() < 5:
            out[p] = lambda x: np.zeros_like(np.asarray(x, float))
            continue
        med = median_filter(med, 15, mode="nearest")
        idx = np.flatnonzero(sing)
        out[p] = (lambda x, tt=t[idx], vv=med[idx]: np.interp(np.asarray(x, float), tt, vv))
    return out


def _wmedian(v, w):
    v, w = np.asarray(v, float), np.asarray(w, float)
    if len(v) == 1:
        return float(v[0])
    o = np.argsort(v)
    v, w = v[o], w[o]
    c = np.cumsum(w) - 0.5 * w
    return float(np.interp(0.5 * w.sum(), c, v))               # interpolated: two members meet in the middle


def _assign(times, centres, win):
    """One-to-one, order-keeping assignment of sorted times to sorted centres within +-win. -> [(i, k)]."""
    from scipy.optimize import linear_sum_assignment
    if not len(times) or not len(centres):
        return []
    d = np.abs(np.asarray(times)[:, None] - np.asarray(centres)[None, :])
    cost = np.where(d <= win, (d / win) ** 2, 1e3)
    r, k = linear_sum_assignment(cost)
    return [(int(i), int(j)) for i, j in zip(r, k) if cost[i, j] < 1e3]


def match(points, lags=None, n_s=None, win_s=0.12, sep_s=0.09, weights=None, rounds=2):
    """Group the parts' onsets into shared syllables.

    points: {part: [(t, strength)]}; lags: {part: function t -> rough lag (s)} or None.
    Returns [dict(t=centre s, members={part: (t, strength)})] for every syllable at least two parts sing."""
    parts = [p for p in points if points[p]]
    if len(parts) < 2:
        return []
    weights = weights or {}
    T = {p: np.array([t for t, _ in points[p]]) for p in parts}
    S = {p: np.array([s for _, s in points[p]]) for p in parts}
    adj = {p: T[p] - (lags[p](T[p]) if lags and p in lags else 0.0) for p in parts}
    end = (n_s or max(float(T[p].max()) for p in parts)) + 1.0
    grid = np.arange(0.0, end, HOP_S)
    events = []
    for _ in range(rounds):
        D = np.zeros(len(grid))
        for p in parts:                                         # each part adds at most one bump per moment
            d = np.zeros(len(grid))
            for t, s in zip(adj[p], S[p]):
                i0, i1 = np.searchsorted(grid, [t - 0.1, t + 0.1])
                g = min(1.0, s / 0.4) * np.exp(-0.5 * ((grid[i0:i1] - t) / 0.025) ** 2)
                d[i0:i1] = np.maximum(d[i0:i1], g)
            D += d
        from scipy.signal import find_peaks
        pk, _ = find_peaks(D, height=1.15, distance=max(1, int(sep_s / HOP_S)))
        centres = grid[pk]
        if not len(centres):
            return []
        members = [dict() for _ in centres]
        for p in parts:
            for i, k in _assign(adj[p], centres, win_s):
                members[k][p] = i
        events = []
        for k, mem in enumerate(members):
            if len(mem) < 2:
                continue
            tt = [T[p][i] for p, i in mem.items()]
            ww = [weights.get(p, 1.0) * min(1.0, S[p][i] / 0.4) for p, i in mem.items()]
            events.append(dict(t=_wmedian(tt, ww), members={p: (float(T[p][i]), float(S[p][i])) for p, i in mem.items()}))
        # second round: each part's lag from its own matched syllables (a running median), then group again
        for p in parts:
            et = np.array([e["t"] for e in events if p in e["members"]])
            er = np.array([e["members"][p][0] - e["t"] for e in events if p in e["members"]])
            if len(et) >= 3:
                from scipy.ndimage import median_filter
                sm = median_filter(er, 5, mode="nearest")
                adj[p] = T[p] - np.interp(T[p], et, sm)
    for p in parts:                                             # an onset left over right beside a syllable joins it
        used = {round(e["members"][p][0], 6) for e in events if p in e["members"]}
        free = [i for i in range(len(T[p])) if round(float(T[p][i]), 6) not in used]
        for e in events:
            if p in e["members"] or not free:
                continue
            i = min(free, key=lambda j: abs(T[p][j] - e["t"]))
            if abs(T[p][i] - e["t"]) <= win_s:
                e["members"][p] = (float(T[p][i]), float(S[p][i]))
                free.remove(i)
    return events


def spread_stats(events):
    """Per-syllable spread of a matched stack: dict with per-event arrays (ms) and summary numbers."""
    if not events:
        return dict(n=0, mad_ms=[], range_ms=[], t=[], typical_ms=0.0, p90_ms=0.0, flams=0.0)
    mad, rng, ts = [], [], []
    for e in events:
        v = np.array([t for t, _ in e["members"].values()])
        mad.append(float(np.mean(np.abs(v - np.median(v))) * 1000))
        rng.append(float((v.max() - v.min()) * 1000))
        ts.append(e["t"])
    return dict(n=len(events), t=ts, mad_ms=mad, range_ms=rng, typical_ms=float(np.median(mad)),
                p90_ms=float(np.percentile(mad, 90)), median_range_ms=float(np.median(rng)),
                flams=float(np.mean(np.array(rng) > 40.0)))


def analyse(audio, sr, win_s=0.12, weights=None):
    """{part: samples} -> dict(cues, onsets, releases, events, release_events, lags). All parts share one timeline."""
    parts = list(audio)
    C = {p: cues(audio[p], sr) for p in parts}
    n = min(c["n"] for c in C.values())
    on = {p: find_onsets(C[p]) for p in parts}
    rel = {p: find_releases(C[p]) for p in parts}
    lags = rough_lags(audio, sr) if len(parts) > 1 else {}
    ev = match(on, lags, n * HOP_S, win_s, weights=weights)
    rev = match(rel, None, n * HOP_S, max(0.45, win_s), sep_s=0.3, weights=weights, rounds=1)
    return dict(cues=C, onsets=on, releases=rel, events=ev, release_events=rev, lags=lags, n=n)


# ---------------------------------------------------------------------------------------------- planning

def _sings(c, t, around_s=0.1):
    i0, i1 = max(0, int((t - around_s) / HOP_S)), int((t + around_s) / HOP_S) + 1
    return bool((c["env"][i0:i1] > c["ref"] - 30).any())


def soft_move(err, keep, strength, fix_strength, fix_over):
    """How far a syllable `err` off the group's centre moves (same sign). Nothing inside `keep` (the spread that stays);
    past it a share of the excess that grows smoothly from `strength` to `fix_strength` as the error reaches
    `fix_over`. Continuous: a word just over a threshold never jumps while its neighbour stays."""
    a = abs(err)
    if a <= keep:
        return 0.0
    x = np.clip((a - keep) / max(1e-9, fix_over - keep), 0.0, 1.0)
    s = strength + (fix_strength - strength) * (x * x * (3 - 2 * x))
    return float(np.sign(err) * s * (a - keep))


def consonant_lead(c, t, max_s=0.12):
    """Seconds of consonant (sounding, not voiced) just before an onset at t: that stretch moves with the attack."""
    i = int(round(t / HOP_S))
    env, v, ref = c["env"], c["voiced"], c["ref"]
    j, miss = i - 1, 0
    while j > 0 and (i - j) * HOP_S < max_s:
        if env[j] > ref - 42 and v[j] < 0.45:
            miss = 0
        else:
            miss += 1
            if miss > 2:
                break
        j -= 1
    return max(0.0, (i - j - 1 - miss) * HOP_S)


def limit_steps(knots, max_stretch, quiet=(0.6, 1.5)):
    """Shrink moves until the playback speed between any two neighbouring holds stays within 1 +- max_stretch at its
    steepest point (the cubic between two knots peaks at 1.5x its average slope; 20 ms of every span carries no
    change at all). knots: [[source time, move, quiet(, hold id)]] sorted, changed in place; knots with the same
    hold id are one hold and always keep the same move (the audio between them is copied, never stretched);
    quiet = the span up to the next knot is silence, which may shrink to 40% or grow to 250%. The larger move
    gives way: nothing ever moves further than it was asked to."""
    g = max_stretch / 1.5
    groups = []                                                 # runs of knots of one hold
    for i, kn in enumerate(knots):
        gid = kn[3] if len(kn) > 3 else None
        if groups and gid is not None and groups[-1][0] == gid:
            groups[-1][1].append(i)
        else:
            groups.append((gid, [i]))
    for _, idx in groups:
        m = min((knots[i][1] for i in idx), key=abs)
        for i in idx:
            knots[i][1] = m
    for _ in range(400):
        changed = False
        for (_, ia), (_, ib) in zip(groups, groups[1:]):
            t0, m0, q = knots[ia[-1]][:3]
            t1, m1 = knots[ib[0]][:2]
            span = max(0.0, t1 - t0)
            d = m1 - m0                                         # > 0: this span gets shorter
            if q:
                lim = (quiet[0] if d > 0 else quiet[1]) * span
            else:
                room = max(0.0, span - 0.02)
                lim = room * g / (1 + g) if d > 0 else room * g / max(1e-6, 1 - g)
            if abs(d) > lim + 1e-6:
                ex = abs(d) - lim
                if abs(m1) >= abs(m0):
                    for i in ib:
                        knots[i][1] = m1 - np.sign(d) * ex
                else:
                    for i in ia:
                        knots[i][1] = m0 + np.sign(d) * ex
                changed = True
        if not changed:
            break
    return knots


def speed_report(c, o):
    """How hard a plan works the audio: dict(max_stretch = the largest speed change while the part sings (0.2 = 20%),
    max_jerk = the largest change of that speed from one 10 ms frame to the next, while it sings)."""
    o = np.asarray(o, float)
    if len(o) < 3:
        return dict(max_stretch=0.0, max_jerk=0.0)
    d = np.diff(o)                                              # frames per frame = speed - 1
    src = (np.arange(len(d)) + 0.5 + 0.5 * (o[:-1] + o[1:])) * FR_S
    i = np.clip((src / HOP_S).astype(int), 0, c["n"] - 1)
    sing = c["env"][i] > c["ref"] - 30
    j = np.abs(np.diff(d))
    sj = sing[:-1] & sing[1:]
    return dict(max_stretch=float(np.abs(d[sing]).max()) if sing.any() else 0.0,
                max_jerk=float(j[sj].max()) if sj.any() else 0.0)


def curve(knots, n_frames):
    """Knots [(source time s, move s)] -> the plan o per 10 ms frame (frames, + = earlier), smooth (monotone cubic
    between knots, flat between equal ones, so nothing overshoots)."""
    o = np.zeros(n_frames)
    if not knots:
        return o
    from scipy.interpolate import PchipInterpolator
    tau = np.array([k[0] - k[1] for k in knots])               # where each knot lands in the output
    mv = np.array([k[1] for k in knots])
    keep = np.concatenate([[True], np.diff(tau) > 1e-3])
    tau, mv = tau[keep], mv[keep]
    t = np.arange(n_frames) * FR_S
    if len(tau) == 1:
        return np.full(n_frames, mv[0] / FR_S)
    f = PchipInterpolator(tau, mv, extrapolate=False)
    v = f(t)
    v[t < tau[0]] = mv[0]
    v[t > tau[-1]] = mv[-1]
    return np.nan_to_num(v) / FR_S


def plan_part(c, anchors, n_frames, max_stretch=0.18, post_s=0.055, pre_s=0.035):
    """One part's smooth warp from its anchors [(source time, move s, kind)], kind 'on' (a syllable onset) or 'off'
    (a cut-off). Around every onset the move is held flat (consonant before it, attack after it): that audio is
    copied, not stretched. A stretch of singing with no anchor of its own takes its neighbours' move if it touches
    them and stays put if it stands alone; between stretches of singing the change happens in the silence.
    Returns (o per 10 ms frame, knots [[source time, move, quiet]])."""
    segs = [(a * HOP_S, b * HOP_S) for a, b in sung_segments(c, join_s=0.06, min_s=0.015)]   # short blips too
    anchors = sorted(anchors)
    knots, gid = [], 0
    for k, (p0, p1) in enumerate(segs):
        before = (p0 - segs[k - 1][1]) if k else 1.0
        after = (segs[k + 1][0] - p1) if k + 1 < len(segs) else 1.0
        e0, e1 = p0 - min(0.03, before / 4), p1 + min(0.03, after / 4)      # its edges, a little into the silence
        inside = [a for a in anchors if e0 <= a[0] <= p1 + min(0.08, after / 2)]
        if not inside:
            # nothing to go by here: a long stretch on its own stays where it is; a short one between moved
            # syllables (a breath, a consonant) rides along (None: decided below)
            alone = (p1 - p0) >= 0.5 or (before >= 0.25 and after >= 0.25)
            gid += 1
            knots += [[e0, 0.0 if alone else None, False, gid], [e1, 0.0 if alone else None, True, gid]]
            continue
        ks = []
        for t, m, kind in inside:
            gid += 1
            if kind == "on":
                lead = max(pre_s, consonant_lead(c, t))
                ks += [[max(e0, t - lead), m, gid], [min(e1, t + post_s), m, gid]]
            else:
                ks += [[t - 0.01, m, gid], [min(max(e1, t + 0.02), t + 0.05), m, gid]]
        ks.sort()
        fixed = [ks[0]]
        for kk in ks[1:]:                                       # holds that overlap: they meet halfway
            if kk[0] <= fixed[-1][0] + 0.004:
                mid = 0.5 * (kk[0] + fixed[-1][0])
                fixed[-1][0] = mid - 0.002
                kk = [mid + 0.002, kk[1], kk[2]]
            fixed.append(kk)
        ks = fixed
        if ks[0][0] > e0 + 0.004:
            ks.insert(0, [e0, ks[0][1], ks[0][2]])              # the start slides with its first syllable
        if ks[-1][0] < e1 - 0.004:
            ks.append([e1, ks[-1][1], ks[-1][2]])
        knots += [[t, m, False, g_] for t, m, g_ in ks]
        knots[-1][2] = True                                     # after its last knot: silence
    knots.sort(key=lambda x: x[0])
    clean = []
    for kn in knots:
        if clean and kn[0] <= clean[-1][0] + 0.002:
            continue
        clean.append(kn)
    known = [i for i, kn in enumerate(clean) if kn[1] is not None]
    for i, kn in enumerate(clean):                              # riders take the nearer neighbour's move
        if kn[1] is None:
            near = min(known, key=lambda j: abs(clean[j][0] - kn[0])) if known else None
            kn[1] = clean[near][1] if near is not None and abs(clean[near][0] - kn[0]) < 0.6 else 0.0
    limit_steps(clean, max_stretch)
    return curve(clean, n_frames), clean


def plan_stack(an, strength=0.1, fix_strength=0.8, fix_over_s=0.03, keep_s=0.008, cap_s=0.12, max_stretch=0.25,
               lead=None, lead_weight=1.0, ends=True, min_conf=0.25, grid_shift=None, n_frames=None, adapt=True):
    """The whole stack's plan from an analysis (`analyse`). Returns ({part: o per 10 ms frame}, info).

    grid_shift: function t -> seconds the stack sits late of the grid, already scaled by the grid share; it moves
    every syllable's target, but never by more than the kept spread, so a part already in place is not disturbed."""
    C, parts = an["cues"], list(an["cues"])
    lags = an.get("lags") or {}
    n_frames = n_frames or int(an["n"] * HOP_S / FR_S) + 1
    w = {p: (lead_weight if p == lead else 1.0) for p in parts}
    rows = []                                                   # one per (syllable, part)
    for kind, events in (("on", an["events"]), ("off", an["release_events"] if ends else [])):
        for e in events:
            mem = e["members"]
            tt = [t for t, _ in mem.values()]
            ww = [w[p] * min(1.0, s / 0.4) for p, (_, s) in mem.items()]
            centre = _wmedian(tt, ww)
            if grid_shift is not None and kind == "on":
                centre -= float(np.clip(grid_shift(centre), -keep_s, keep_s))
            singing = sum(1 for q in parts if _sings(C[q], centre))
            share = 1.0 if len(mem) >= 0.5 * singing else 0.6     # a syllable most of the stack doesn't have
            mid = float(np.median([lags[q](t) for q, (t, _) in mem.items()])) if lags else 0.0
            for p, (t, s) in mem.items():
                err = t - centre
                conf = float(np.clip(s / 0.3, 0.5, 1.0)) * share
                if kind == "on" and lags:
                    # second opinion: what the vowel-by-vowel alignment says this part's lag is here
                    rough = float(lags[p](t)) - mid
                    agree = float(np.clip(1.6 - abs(err - rough) / 0.12, 0.50, 1.0))
                    conf *= agree
                rows.append(dict(part=p, kind=kind, t=t, centre=centre, err=err, conf=conf, n=len(mem)))
    errs = [abs(r["err"]) for r in rows if r["kind"] == "on"]
    loose = min(0.032, 2.0 * float(np.median(errs))) if (errs and adapt) else 0.0
    fix_over = max(fix_over_s, loose, keep_s + 1e-3)
    plans, knots = {}, {}
    for p in parts:
        anchors = []
        for r in rows:
            if r["part"] != p:
                continue
            if r["conf"] < min_conf:
                r["move"] = 0.0
                r["skipped"] = True
                continue                                        # too unsure: no anchor, it follows its neighbours
            k = keep_s * (2.0 if r["kind"] == "off" else 1.0)   # cut-offs are heard less exactly than attacks
            # Once a syllable passes the confidence gate, don't crush large flam corrections down to a tiny fraction
            conf_scale = 0.55 + 0.45 * r["conf"]
            mv = soft_move(r["err"], k, strength, fix_strength, max(fix_over, k + 1e-3)) * conf_scale
            mv = float(np.clip(mv, -cap_s, cap_s))
            if abs(mv) < 0.001:
                mv = 0.0
            r["move"] = mv
            anchors.append((r["t"], mv, r["kind"]))
        # a cut-off right after an onset: the onset wins (the note is too short to do both)
        ons = [a for a in anchors if a[2] == "on"]
        offs = [a for a in anchors if a[2] == "off" and not any(0 <= a[0] - b[0] < 0.15 for b in ons)]
        plans[p], knots[p] = plan_part(C[p], ons + offs, n_frames, max_stretch)
    return plans, dict(rows=rows, knots=knots, fix_over_s=fix_over)


# ------------------------------------------------------------------- FFT screen, exact refine (same decisions)

_FFT_MIN_WORK = 40000            # outputs * reference length below which the direct sum is as fast; tests set it huge to force the old path
_FFT_TOL = 1e-9                  # bound on the FFT's absolute error, as a share of |a| * |b| (the real error is ~1e-14)


def _fft_screen(seg, ref):
    """Approximate np.correlate(seg, ref, "valid") by FFT, with a bound on its absolute error per output; None when
    the sizes or the dtype don't suit (float32 sums have their own rounding: those stay on the direct path)."""
    if seg.dtype != np.float64 or ref.dtype != np.float64:
        return None
    m = len(ref)
    n_out = len(seg) - m + 1
    if n_out < 1 or n_out * m < _FFT_MIN_WORK:
        return None
    from scipy import fft as sfft
    nf = sfft.next_fast_len(len(seg), True)                      # long enough that the wrap-around never reaches the valid outputs
    num = sfft.irfft(sfft.rfft(seg, nf) * np.conj(sfft.rfft(ref, nf)), nf)[:n_out]
    if not np.isfinite(num).all():
        return None
    return num, _FFT_TOL * float(np.sqrt(seg @ seg)) * float(np.sqrt(ref @ ref)) + 1e-300


def _exact_at(num, seg, ref, idx):
    """num[idx] replaced by the very values np.correlate(seg, ref, "valid") gives: it is run over the runs of idx on
    views of the same memory, so every output is the same dot product at the same address."""
    m = len(ref)
    idx = np.unique(idx)
    if not len(idx):
        return num
    cuts = np.flatnonzero(np.diff(idx) > 1) + 1
    for run in np.split(idx, cuts):
        a, b = int(run[0]), int(run[-1])
        num[a:b + 1] = np.correlate(seg[a:b + m], ref, "valid")
    return num


def _corr_decide(seg, ref, den, forced, thr_floor, keep_ratio):
    """num = np.correlate(seg, ref, "valid"), exact wherever the caller's choice depends on it. den: the divisor of
    num in the caller's ncc. The FFT gives every output to within `err`; every output whose ncc could sit on either
    side of a decision (the best, the bar max(thr_floor, best - keep_ratio), a neighbour it is compared with) is
    recomputed by the direct dot product, so the caller's own rule sees the same numbers it always saw wherever
    it looks."""
    scr = _fft_screen(seg, ref)
    if scr is None:
        return np.correlate(seg, ref, "valid")
    num, err = scr
    eps = err / den + 1e-12                                     # bound on ncc's error, per output
    a = num / den
    n = len(a)
    low = float((a - eps).max())
    top_hi = float((a + eps).max())
    need = (a + eps) >= low                                     # could be the best
    if not forced:
        thr_lo = max(thr_floor, low - keep_ratio)               # the lowest and the highest the bar can be
        thr_hi = max(thr_floor, top_hi - keep_ratio)
        need |= (a + eps >= thr_lo) & (a - eps <= thr_hi)       # near the bar
        close = np.abs(a[1:] - a[:-1]) <= eps[1:] + eps[:-1]    # a pair the local-maximum test compares
        need[1:] |= close
        need[:-1] |= close
    idx = np.flatnonzero(need)
    if len(idx) * 4 > n:
        return np.correlate(seg, ref, "valid")
    return _exact_at(num, seg, ref, idx)


def _dots_decide(er, ek, den, pen, zero_i):
    """np.correlate(er, ek, "valid"), exact wherever the caller looks: at the best of dots / den - pen (every output
    that the FFT's error bound leaves able to tie or win), at zero_i, and nowhere else."""
    scr = _fft_screen(er, ek)
    if scr is None:
        return np.correlate(er, ek, mode="valid")
    num, err = scr
    eps = err / den + 1e-12
    v = num / den - pen
    need = (v + eps) >= float((v - eps).max())
    idx = np.flatnonzero(need)
    if len(idx) * 4 > len(v):
        return np.correlate(er, ek, mode="valid")
    return _exact_at(num, er, ek, np.append(idx, zero_i))


# ---------------------------------------------------------------------------------------------- rendering

def warp(x, sr, o, frame_s=0.032, search_s=0.014, debt_s=0.035, detail=False):
    """y[t] = x[t + o(t)], pitch kept. o: the plan per 10 ms frame (frames).

    Overlap-add of 23 ms frames. Each frame continues the one before it sample for sample unless the plan has drifted
    away; then it looks, between where it is and where it should be, for a place where the wave repeats (normalised
    correlation, so loudness doesn't decide) and takes the one nearest the plan. Where nothing repeats (an attack, a
    consonant) it waits, up to debt_s: attacks are never doubled. In silence it simply goes where the plan says, and
    in soft sound (30 dB under the singing: tails, breaths, room noise) it takes the best-fitting place at once.
    A plan under half a millisecond counts as no move. detail=True: also the samples that are the take itself (every
    frame over them was copied from the same place), as a mask."""
    x = x if x.ndim > 1 else x[:, None]
    n = len(x)
    frame = int(round(frame_s * sr)) // 4 * 4
    hop = frame // 4
    search, debt = int(search_s * sr), int(debt_s * sr)
    o_s = np.asarray(o, float) * FR_S
    tt = np.arange(0, n, hop)
    off = np.interp(tt / sr, np.arange(len(o_s)) * FR_S, o_s) * sr if len(o_s) else np.zeros(len(tt))
    off[np.abs(off) < 0.0005 * sr] = 0.0
    want = np.rint(tt + off).astype(np.int64)
    away = np.zeros(n + frame, bool)
    pad = frame + debt + 2 * search + hop + int(np.abs(o_s).max() * sr if len(o_s) else 0) + 8
    xp = np.pad(x, ((pad, pad + frame), (0, 0)))
    mp = xp.mean(axis=1)
    cs = np.concatenate([[0.0], np.cumsum(mp * mp)])
    win = np.hanning(frame + 1)[:-1]
    out = np.zeros((n + frame, x.shape[1]))
    norm = np.zeros(n + frame)
    blk = (mp[pad:pad + n] ** 2)
    if n >= frame:
        e_blocks = blk[:n // frame * frame].reshape(-1, frame).sum(axis=1)
        loud = float(np.percentile(e_blocks, 95))
        quiet, soft = loud * 1e-5, loud * 1e-3                  # 50 and 30 dB under the part's loud frames
    else:
        quiet = soft = 0.0
    lo_lim, hi_lim = -pad + search + 1, n + pad - search - 1
    prev = None
    for t, w_ in zip(tt, want):
        w_ = int(np.clip(w_, lo_lim + search, hi_lim - search))
        if prev is None:
            pos = w_
        else:
            nat = prev + hop
            d = w_ - nat
            if abs(d) <= 1:
                pos = nat
            else:
                ref = mp[pad + nat:pad + nat + frame]
                eref = float(ref @ ref)
                if eref <= quiet:
                    pos = w_                                    # silence: nothing to protect
                else:
                    forced = abs(d) > debt or eref <= soft      # soft (a tail, a breath, room noise): go now
                    lo, hi = (w_ - search, w_ + search) if forced else (min(w_, nat) - search, max(w_, nat) + search)
                    lo, hi = max(lo, lo_lim), min(hi, hi_lim)
                    seg = mp[pad + lo:pad + hi + frame]
                    en = cs[pad + lo + frame:pad + hi + frame + 1] - cs[pad + lo:pad + hi + 1]
                    den = np.sqrt(np.maximum(en * eref, 1e-20))
                    num = _corr_decide(seg, ref, den, forced, 0.7, 0.05)
                    ncc = num / den
                    if forced:
                        pos = lo + int(np.argmax(ncc))
                    else:
                        top = float(ncc.max())
                        ok = ncc >= max(0.7, top - 0.05)
                        ok[1:-1] &= (ncc[1:-1] >= ncc[:-2]) & (ncc[1:-1] >= ncc[2:])
                        ok[0] = ok[-1] = False
                        ok[nat - lo] = True                     # carrying on is always allowed
                        idx = np.flatnonzero(ok) + lo
                        pos = int(idx[np.argmin(np.abs(idx - w_))])
        out[t:t + frame] += xp[pad + pos:pad + pos + frame] * win[:, None]
        norm[t:t + frame] += win
        if pos != t:
            away[t:t + frame] = True
        prev = pos
    norm[norm < 1e-3] = 1.0
    out /= norm[:, None]                    # in place: the same numbers without a second copy of the whole part
    y = out[:n]
    return (y, ~away[:n]) if detail else y


def keep_still(orig, warped, same, fade_samples=512):
    """The take's own samples wherever the renderer copied them from the same place (`same`, from warp),
    with a smooth raised-cosine crossfade at every boundary so switching between original and warped
    never creates a click. Returns (audio, share that moved)."""
    if not len(same):
        return warped.copy(), 0.0
    if same.all():
        return orig.copy(), 0.0
    if not same.any():
        return warped.copy(), 1.0
    from scipy.ndimage import uniform_filter1d
    f = max(16, min(int(fade_samples), len(same) // 8))
    # Smooth binary mask (1 = keep orig, 0 = use warped) with raised-cosine-like double box filter
    m = same.astype(np.float64)
    m = uniform_filter1d(m, f, mode="nearest")
    m = uniform_filter1d(m, f, mode="nearest")
    # Preserve exact original samples deep inside untouched stretches
    m = np.where(m > 0.999, 1.0, np.where(m < 0.001, 0.0, m)).astype(np.float32)
    out = orig * m[:, None] + warped * (1.0 - m[:, None])
    return out, float(1.0 - same.mean())


# ---------------------------------------------------------------------------------------------- checks

def realised(an_before, an_after, plans_rows, tol_s=0.06):
    """For every planned move: where the syllable actually landed. Adds 'landed' (s) and 'got' (s moved) to each row
    whose onset is found again in the rendered part. Returns the rows."""
    for r in plans_rows:
        src = an_after["onsets" if r["kind"] == "on" else "releases"].get(r["part"], [])
        if not src or "move" not in r:
            continue
        ts = np.array([t for t, _ in src])
        want = r["t"] - r["move"]
        i = int(np.argmin(np.abs(ts - want)))
        if abs(ts[i] - want) <= tol_s:
            r["landed"] = float(ts[i])
            r["got"] = float(r["t"] - ts[i])
    return plans_rows


def click_score(before, after, sr, o=None):
    """New clicks: how many 1 ms blocks of `after` have a sample-to-sample jump more than 4x anything the source has
    within 50 ms of where that audio came from (the plan o says where), and loud enough to hear. 0 for a clean render."""
    from scipy.ndimage import maximum_filter1d
    a = (before.mean(axis=1) if before.ndim > 1 else before)
    b = (after.mean(axis=1) if after.ndim > 1 else after)
    n = min(len(a), len(b))
    k = max(1, int(0.001 * sr))
    m = n // k - 1
    if m < 4:
        return 0
    da = np.abs(np.diff(a[:m * k + 1])).reshape(m, k).max(axis=1)
    db = np.abs(np.diff(b[:m * k + 1])).reshape(m, k).max(axis=1)
    near = maximum_filter1d(da, 101, mode="nearest")
    if o is not None and len(o):
        t = np.arange(m) * 0.001
        src = t + np.interp(t, np.arange(len(o)) * FR_S, np.asarray(o, float) * FR_S)
        near = np.interp(src, t, near)
    floor = float(np.percentile(da, 99)) * 0.05
    return int(np.sum(db > 4.0 * near + floor))


# ---------------------------------------------------------------------------------------------- macro phrase align & release sync

def _phrase_env(y, sr, hop_s=0.005):
    """Normalized log-RMS envelope (5 ms frames) for phrase-level envelope cross-correlation.
    Normalizes by the track's own 95th percentile and floors breaths/noise below -30 dB so quiet
    tracks and pre-phrase breaths never bias macro alignment."""
    m = y.mean(axis=1) if y.ndim > 1 else y
    h = max(1, int(round(sr * hop_s)))
    n = len(m) // h
    if n < 2:
        return np.zeros(0, dtype=np.float64), h
    rms = np.sqrt(np.mean(m[:n * h].astype(np.float64).reshape(n, h) ** 2, axis=1) + 1e-12)
    p95 = float(np.percentile(rms, 95)) + 1e-9
    db = 20.0 * np.log10(np.maximum(rms / p95, 1e-4))
    e = np.maximum(0.0, db + 30.0)
    return e - e.mean(), h


def macro_phrase_align(audio, sr, ref, max_shift_s=1.05, min_shift_s=0.06, min_corr=0.46,
                       min_gain=0.06, fade_s=0.025, protect=()):
    """Stage 1 zero-stretch phrase macro alignment: for each non-lead part, find isolated sung phrases
    (surrounded by silence) that match the lead's phrase envelope at a large offset (60 ms .. max_shift_s)
    and slide their raw samples cleanly inside the silence gap — ZERO time-stretching, ZERO phase-vocoder
    distortion, ZERO clicks. Phrases overlapping `protect` or lacking clear correlation / silence room are
    left untouched. Returns ({part: audio}, {part: [(a_s, b_s, shift_s, corr)]})."""
    if ref not in audio or len(audio) < 2:
        return dict(audio), {p: [] for p in audio}
    ref_y = audio[ref]
    n_tot = len(ref_y)
    out = {ref: ref_y}
    moves = {ref: []}
    hop_s = 0.005
    fade_n = max(16, int(round(fade_s * sr)))
    buf_s = 0.04  # keep at least 40 ms silence buffer between phrases

    for p, y in audio.items():
        if p == ref:
            continue
        c = cues(y, sr)
        segs = [(a * HOP_S, b * HOP_S) for a, b in sung_segments(c, join_s=0.35, min_s=0.25)]
        if not segs:
            out[p], moves[p] = y, []
            continue
        planned = []
        for idx, (a, b) in enumerate(segs):
            if any(not (b <= p0 or a >= p1) for p0, p1 in protect):
                continue
            prev_end = segs[idx - 1][1] if idx > 0 else 0.0
            next_start = segs[idx + 1][0] if idx + 1 < len(segs) else (n_tot / sr)
            before_gap = max(0.0, a - prev_end)
            after_gap = max(0.0, next_start - b)
            ka = max(0, int(round(a * sr)))
            kb = min(n_tot, int(round(b * sr)))
            if kb - ka < int(0.20 * sr):
                continue
            ek, h = _phrase_env(y[ka:kb], sr, hop_s)
            ek_n = float(np.linalg.norm(ek))
            if len(ek) < 12 or ek_n < 1e-6:
                continue
            ra = max(0, int(round((a - max_shift_s) * sr)))
            rb = min(n_tot, int(round((b + max_shift_s) * sr)))
            er, _ = _phrase_env(ref_y[ra:rb], sr, hop_s)
            if len(er) < len(ek):
                continue
            n_pos = len(er) - len(ek) + 1
            # Vectorized sliding normalized dot product with gentle preference for smaller lags
            # so tied correlation peaks never overshoot to an extra half-second alias.
            cs_r2 = np.concatenate([[0.0], np.cumsum(er * er)])
            norms_r = np.sqrt(np.maximum(cs_r2[len(ek):] - cs_r2[:-len(ek)], 1e-12))
            lags_cand = a - (ra + np.arange(n_pos) * h) / sr
            zero_i = int(np.clip(round((ka - ra) / h), 0, n_pos - 1))
            dots = _dots_decide(er, ek, ek_n * norms_r, 0.06 * np.abs(lags_cand), zero_i)
            scores = dots / (ek_n * norms_r)
            best_i = int(np.argmax(scores - 0.06 * np.abs(lags_cand)))
            best_r = float(scores[best_i])
            r_zero = float(scores[zero_i])
            ref_match_s = (ra + best_i * h) / sr
            lag_s = a - ref_match_s  # > 0: p is LATE (move earlier); < 0: p is EARLY (move later)
            if abs(lag_s) < min_shift_s or best_r < min_corr or (best_r - r_zero) < min_gain:
                continue
            # Clamp strictly to available silence gap so phrases never collide
            room = max(0.0, (before_gap if lag_s > 0 else after_gap) - buf_s)
            if room < min_shift_s:
                continue
            shift_s = float(np.clip(lag_s, -room, room))
            # Check destination doesn't enter a protected region
            na, nb = a - shift_s, b - shift_s
            if any(not (nb <= p0 or na >= p1) for p0, p1 in protect):
                continue
            planned.append((idx, a, b, before_gap, after_gap, shift_s, best_r))

        if not planned:
            out[p], moves[p] = y, []
            continue

        # Render zero-stretch phrase shifts cleanly inside silence margins
        y_out = y.copy()
        p_moves = []
        for idx, a, b, before_gap, after_gap, shift_s, corr in planned:
            pad_l = min(fade_n, int(round(before_gap * 0.45 * sr)))
            pad_r = min(fade_n, int(round(after_gap * 0.45 * sr)))
            s0 = max(0, int(round(a * sr)) - pad_l)
            s1 = min(n_tot, int(round(b * sr)) + pad_r)
            seg = y[s0:s1].copy()
            L = len(seg)
            if L < 32:
                continue
            f_l = min(fade_n, max(8, pad_l), L // 4)
            f_r = min(fade_n, max(8, pad_r), L // 4)
            win = np.ones(L, dtype=np.float32)
            if f_l > 1:
                win[:f_l] = (0.5 - 0.5 * np.cos(np.pi * (np.arange(f_l) + 0.5) / f_l)).astype(np.float32)
            if f_r > 1:
                win[-f_r:] = (0.5 + 0.5 * np.cos(np.pi * (np.arange(f_r) + 0.5) / f_r)).astype(np.float32)
            # Clear original slot smoothly
            w_col = win[:, None] if y_out.ndim > 1 else win
            y_out[s0:s1] *= (1.0 - w_col)
            # Place untouched phrase at shifted slot
            d_samp = int(round(shift_s * sr))
            d0 = s0 - d_samp
            d1 = d0 + L
            c0, c1 = max(0, d0), min(n_tot, d1)
            if c1 > c0:
                src_off = c0 - d0
                seg_sl = seg[src_off:src_off + (c1 - c0)]
                w_sl = w_col[src_off:src_off + (c1 - c0)]
                y_out[c0:c1] = y_out[c0:c1] * (1.0 - w_sl) + seg_sl * w_sl
                p_moves.append((round(a, 3), round(b, 3), round(shift_s, 3), round(corr, 3)))
        out[p], moves[p] = y_out, p_moves
    return out, moves


def sync_phrase_releases(audio, sr, ref, max_overhang_s=0.95, allow_overhang_s=0.05,
                         taper_s=0.12, protect=()):
    """Gently taper stray hanging backing-vocal tails that linger past the lead's phrase cutoff
    without starting a new word/ad-lib. Leaves genuine call-and-response phrases (any strong new onset
    after the lead stops) 100% untouched."""
    if ref not in audio or len(audio) < 2:
        return dict(audio)
    c_ref = cues(audio[ref], sr)
    ref_segs = [(a * HOP_S, b * HOP_S) for a, b in sung_segments(c_ref, join_s=0.35, min_s=0.25)]
    if not ref_segs:
        return dict(audio)
    n_tot = len(audio[ref])
    out = {ref: audio[ref]}
    for p, y in audio.items():
        if p == ref:
            continue
        c_p = cues(y, sr)
        p_segs = [(a * HOP_S, b * HOP_S) for a, b in sung_segments(c_p, join_s=0.35, min_s=0.20)]
        p_ons = [t for t, s in find_onsets(c_p) if s >= 0.25]
        y_out = None
        for idx, (ra, rb) in enumerate(ref_segs):
            next_ra = ref_segs[idx + 1][0] if idx + 1 < len(ref_segs) else (n_tot / sr)
            if next_ra - rb < 0.35:
                continue  # lead breathes quickly into next phrase; don't trim
            if any(p0 <= rb <= p1 for p0, p1 in protect):
                continue
            # Find a phrase of p that overlaps the end of ref's phrase and overhangs rb
            for pa, pb in p_segs:
                overhang = pb - rb
                if pa <= rb - 0.15 and allow_overhang_s < overhang <= max_overhang_s:
                    # Safety: if p starts a new syllable/ad-lib after rb + 0.05s, leave it alone!
                    if any(rb + 0.05 < ot < pb - 0.05 for ot in p_ons):
                        continue
                    if y_out is None:
                        y_out = y.copy()
                    t_start = rb + 0.02
                    i0 = max(0, int(round(t_start * sr)))
                    i_tap = min(n_tot, i0 + int(round(taper_s * sr)))
                    i_end = min(n_tot, int(round((pb + 0.04) * sr)))
                    if i_tap > i0 + 8:
                        fade = (0.5 + 0.5 * np.cos(np.pi * (np.arange(i_tap - i0) + 0.5) / (i_tap - i0))).astype(np.float32)
                        if y_out.ndim > 1:
                            y_out[i0:i_tap] *= fade[:, None]
                        else:
                            y_out[i0:i_tap] *= fade
                    if i_end > i_tap:
                        y_out[i_tap:i_end] = 0.0
                    break
        out[p] = y_out if y_out is not None else y
    return out


# ---------------------------------------------------------------------------------------------- the whole fix

def fix(audio, sr, strength=0.1, fix_strength=0.8, fix_over_s=0.03, keep_s=0.008, cap_s=0.12, max_stretch=0.25,
        lead=None, lead_weight=1.0, ends=True, grid_shift=None, edit=None, analysis=None, min_conf=0.25):
    """{part: samples (n, ch)} on one timeline -> (out {part: samples}, plans {part: o per 10 ms frame}, info).

    edit(part, o) -> o lets the caller change a plan before it is rendered (protected ranges, sync points).
    A part whose plan moves nothing comes back as the very same samples."""
    an = analysis or analyse(audio, sr, weights={lead: lead_weight} if lead else None)
    n_s = max(len(y) for y in audio.values())
    n_frames = int(n_s / sr / FR_S) + 1
    plans, info = plan_stack(an, strength, fix_strength, fix_over_s, keep_s, cap_s, max_stretch, lead, lead_weight, ends,
                             min_conf=min_conf, grid_shift=grid_shift, n_frames=n_frames)
    out, moved = {}, {}
    for p, y in audio.items():
        o = plans[p]
        if edit is not None:
            o = plans[p] = edit(p, o)
        if not np.any(np.abs(o) >= 0.05):
            out[p], moved[p] = y, 0.0
            continue
        out[p], moved[p] = keep_still(y, *warp(y, sr, o, detail=True))
    info.update(analysis=an, moved=moved)
    return out, plans, info
