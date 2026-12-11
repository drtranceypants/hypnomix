"""Whole clips (or stretches of a long clip) that sit out of time with the band, in a saved Live set.

`timing` looks at single hits. This looks one level up: where did each CLIP land against the rest of the band, and
does it slowly slide? Built track by track, a song picks up a clip placed a few ms late, a later overdub sitting behind
the band, a take that drifts, vocal parts that wander apart. The answer is a small clip move, never a per-hit change:
what is played inside the clip stays exactly as played.

How it measures: every audio clip's sound is turned into an onset curve (when things start), the band's curve is the
sum of every other track's (a MIDI part counts as its note starts), and a window of the clip (the whole clip, or 8 s
stretches of a long one) is slid against it by up to +-90 ms. The best fit gives that window's offset; how much better
it is than the other offsets gives the confidence. Vocal parts are compared with the OTHER vocal parts (the stack),
everything else with the band, so a stack is judged against its own mean, never against one lead.

Feel is kept: a player who always sits 15 ms behind the band is a lay-back, not a mistake. Each track's usual offset
(the typical offset of its own clips) is taken out first; a clip is only flagged when it is out of place against its
OWN player's other clips. A track with fewer than three measurable clips has no usual offset to compare with: it
is compared with the other tracks and only offered as an option, for a clear gap.

A flagged clip is moved only PART of the way back (60% against the band, 50% toward a vocal stack's mean, 40% for an
optional one), never more than 50 ms, and its edges are trimmed by at most 80 ms where it would overlap a neighbour.
A clip that slides over time (a slope of the offset across its windows) is cut at quiet gaps into a few pieces, each
moved to where the slope puts it; with no quiet gap it is reported to do by hand.

Used by `hypnomix timing --clips`; the moves are written (with `--apply`) into a new set beside the original.
"""
import copy
import hashlib
import math
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from hypnomix.session import smooth as sm
from hypnomix.session import timing as TM

SR_E = 22050
HOP_E = 64
FRAME = HOP_E / SR_E                 # ~2.9 ms per envelope frame
CACHE_VERSION = "ct1"

LAG_MAX = 0.105                      # how far a window may be slid either way (s)
OFF_MAX = 0.085                      # a best fit further out than this is too near the edge of the range to trust
CONF_ONE = 0.18                      # a clip measured in one or two windows needs a better fit than this
WIN_MAD = 0.020                      # a long clip whose windows disagree by more than this (s) is not placed
WIN_MAX = 10.0                       # a clip up to this long is measured whole
WIN, STEP = 8.0, 4.0                 # longer clips: 8 s windows every 4 s
MIN_SPAN = 1.5                       # shorter stretches can't be placed
CONF_OK = 0.10                       # a window needs a fit this much better than the typical offset
MIN_PEAKS = 6                        # ...and this many clear onsets in the clip and in the reference
BIAS_CLIPS = 3                       # clips needed to know a player's usual offset
MIN_MS = 20.0                        # a clip must be at least this far from its player's usual offset ...
SPREAD_X = 3.0                       # ... and this many times that player's own scatter
LONE_MS = 25.0                       # a track with too few clips is offered only past this
DRIFT_MS = 20.0                      # a slide of at least this much across a clip
DRIFT_R2 = 0.7                       # ... that a straight line explains this well
CONF_FLAG = 0.30                     # a clip is only flagged on a clear fit (a synthetic click track gives 0.5-0.7)
MAX_FINDINGS = 12                    # the strongest this many are listed; the rest are counted in the notes
SHARE = {"band": 0.6, "stack": 0.5, "lone": 0.4}
MOVE_MAX = 0.050                     # never move a clip more than this (s)
TRIM_MAX = 0.080                     # never trim more than this to make room (s)
MOVE_MIN = 0.002                     # a move smaller than this isn't worth writing


# ---------------------------------------------------------------- onset curves of files (cached)
_MEM = {}


def _cache_file(key):
    from hypnomix.core import atomic
    d = atomic.cache_root() / "cliptime"
    return d / (hashlib.sha1(key.encode()).hexdigest()[:24] + ".npz")


def file_env(path):
    """(onset curve, level dB per frame) of a whole audio file, at FRAME seconds a step. Cached in memory and, keyed on
    the file's size and modification time, on disk (a second look at the same song reads no audio)."""
    p = Path(path)
    st = p.stat()
    key = f"{CACHE_VERSION}|{p}|{st.st_size}|{st.st_mtime_ns}"
    if key in _MEM:
        return _MEM[key]
    cf = _cache_file(key)
    try:
        with np.load(cf) as z:
            _MEM[key] = (z["env"], z["lvl"])
            return _MEM[key]
    except Exception:
        pass
    import librosa
    import soundfile as sf
    y, sr = sf.read(str(p), always_2d=True, dtype="float32")
    y = y.mean(1)
    if sr != SR_E:
        y = librosa.resample(y, orig_sr=sr, target_sr=SR_E)
    env = librosa.onset.onset_strength(y=y, sr=SR_E, hop_length=HOP_E, n_fft=1024, n_mels=64).astype(np.float32)
    rms = librosa.feature.rms(y=y, frame_length=512, hop_length=HOP_E)[0]
    n = min(len(env), len(rms))
    lvl = (20 * np.log10(np.maximum(rms[:n], 1e-6))).astype(np.float32)
    env = env[:n]
    _MEM[key] = (env, lvl)
    try:
        cf.parent.mkdir(parents=True, exist_ok=True)
        tmp = cf.with_name(cf.name + f".{os.getpid()}.tmp")
        with open(tmp, "wb") as f:
            np.savez(f, env=env, lvl=lvl)
        os.replace(tmp, cf)
    except Exception:
        pass
    return _MEM[key]


def _norm(x):
    """A track's curve scaled so its typical onset is 1 (a loud track doesn't drown a quiet one), lightly blurred."""
    x = np.asarray(x, dtype=np.float32)
    pos = x[x > 1e-6]
    if not len(pos):
        return x
    x = np.minimum(x / max(float(np.percentile(pos, 95)), 1e-6), 3.0)
    k = np.exp(-0.5 * (np.arange(-4, 5) / 1.3) ** 2).astype(np.float32)
    x = np.convolve(x, k / k.sum(), mode="same")
    m = int(0.35 / FRAME) | 1                                  # take out the slowly moving average: a fit counts only
    x = x - np.convolve(x, np.ones(m, dtype=np.float32) / m, mode="same")       # where onsets line up
    return (x / max(float(np.percentile(np.abs(x), 98)), 1e-6)).astype(np.float32)


# ---------------------------------------------------------------- a track on the song's timeline
def audio_timeline(clips, tempo, n):
    """(onset curve, level dB) of an audio track along the song, one value per FRAME seconds, from its clips'
    files, through each clip's own warp and loop."""
    spb = 60.0 / tempo
    E = np.zeros(n, dtype=np.float32)
    L = np.full(n, -120.0, dtype=np.float32)
    for ci in clips:
        env, lvl = file_env(ci["path"])
        f0 = max(0, int(math.ceil(ci["start"] * spb / FRAME)))
        f1 = min(n, int(math.floor(ci["end"] * spb / FRAME)))
        if f1 <= f0:
            continue
        beats = np.arange(f0, f1) * FRAME / spb
        idx = sm.file_seconds(ci, beats, tempo) / FRAME
        ok = (idx >= 0) & (idx <= len(env) - 1)
        grid = np.arange(len(env))
        E[f0:f1] = np.maximum(E[f0:f1], np.where(ok, np.interp(idx, grid, env), 0.0))
        L[f0:f1] = np.maximum(L[f0:f1], np.where(ok, np.interp(idx, grid, lvl), -120.0))
    return E, L


def midi_timeline(hits, tempo, n):
    """A MIDI track's note starts as an onset curve."""
    spb = 60.0 / tempo
    E = np.zeros(n, dtype=np.float32)
    for h in hits:
        f = int(round(h["beat"] * spb / FRAME))
        if 0 <= f < n:
            E[f] += min(1.5, h["strength"] / 100.0)
    return E


# ---------------------------------------------------------------- one window against a reference
def peaks(x, thr=0.5):
    return int(np.count_nonzero((x[1:-1] > x[:-2]) & (x[1:-1] >= x[2:]) & (x[1:-1] > thr)))


def best_offset(x, ref, a, b, lag):
    """Slide x[a:b] over ref by +-lag frames. -> (offset s (+ = x is later than ref), confidence, strong_peaks) or
    None. The offset is refined between frames with a parabola through the best fit and its two neighbours."""
    n = len(ref)
    if a - lag < 0 or b + lag > n or b - a < int(MIN_SPAN / FRAME):
        return None
    xs = x[a:b]
    rs = ref[a - lag:b + lag]
    if peaks(xs) < MIN_PEAKS or peaks(rs[lag:-lag]) < MIN_PEAKS:
        return None
    nx = float(np.sqrt(np.dot(xs, xs)))
    if nx < 1e-6:
        return None
    cs = np.concatenate(([0.0], np.cumsum(rs.astype(np.float64) ** 2)))
    w = b - a
    c = np.empty(2 * lag + 1)
    for k in range(2 * lag + 1):
        seg = rs[k:k + w]
        den = nx * math.sqrt(max(cs[k + w] - cs[k], 1e-12))
        c[k] = float(np.dot(xs, seg)) / den
    i = int(np.argmax(c))
    if i == 0 or i == 2 * lag:                       # the best fit is at the edge of the range: not a real peak
        return None
    y0, y1, y2 = c[i - 1], c[i], c[i + 1]
    den = y0 - 2 * y1 + y2
    frac = 0.5 * (y0 - y2) / den if den < -1e-9 else 0.0
    lagf = (i - lag) + float(np.clip(frac, -0.5, 0.5))
    conf = float(c[i] - np.median(c))
    return -lagf * FRAME, conf, peaks(xs)


def windows_of(f0, f1):
    span = (f1 - f0) * FRAME
    if span < MIN_SPAN:
        return []
    if span <= WIN_MAX:
        return [(f0, f1)]
    w, s = int(WIN / FRAME), int(STEP / FRAME)
    out, a = [], f0
    while a + w < f1:
        out.append((a, a + w))
        a += s
    out.append((f1 - w, f1))
    return out


def wmedian(v, w):
    v, w = np.asarray(v, float), np.asarray(w, float)
    o = np.argsort(v)
    cw = np.cumsum(w[o])
    return float(v[o][min(int(np.searchsorted(cw, 0.5 * cw[-1])), len(v) - 1)])


def fit_line(t, v, w):
    """Weighted least squares v = a + b t -> (a, b, r2)."""
    t, v, w = np.asarray(t, float), np.asarray(v, float), np.asarray(w, float)
    sw = w.sum()
    tm, vm = (w * t).sum() / sw, (w * v).sum() / sw
    stt = (w * (t - tm) ** 2).sum()
    if stt < 1e-12:
        return vm, 0.0, 0.0
    b = (w * (t - tm) * (v - vm)).sum() / stt
    a = vm - b * tm
    ss_tot = (w * (v - vm) ** 2).sum()
    ss_res = (w * (v - (a + b * t)) ** 2).sum()
    return a, b, (1 - ss_res / ss_tot) if ss_tot > 1e-12 else 0.0


# ---------------------------------------------------------------- the whole song (DAW-neutral core)
def stack_position(parts, a, b, lag, me):
    """Where part `me` sits in a vocal stack over frames a..b: its offset (s, + = later) from the MIDDLE part of the group,
    and the confidence. Every pair of the parts sounding there is measured against each other and the positions are
    solved from all the pairs (least squares), then centred on the median part, so one displaced part can't drag the
    others' measure along with it and nobody is the lead. None when the part has nothing to be compared with."""
    names = list(parts)
    idx = {n: k for k, n in enumerate(names)}
    rows, rhs, wts, confs = [], [], [], {n: [] for n in names}
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            r = best_offset(parts[names[i]], parts[names[j]], a, b, lag)
            if r is None or r[1] < CONF_OK or abs(r[0]) > OFF_MAX:
                continue
            row = np.zeros(len(names))
            row[i], row[j] = 1.0, -1.0
            rows.append(row)
            rhs.append(r[0])
            wts.append(r[1])
            confs[names[i]].append(r[1])
            confs[names[j]].append(r[1])
    if not rows or not confs[me]:
        return None
    A, y, w = np.array(rows), np.array(rhs), np.sqrt(np.array(wts))
    linked = sorted({k for row in rows for k in np.nonzero(row)[0]})
    A = A[:, linked]
    x, *_ = np.linalg.lstsq(A * w[:, None], y * w, rcond=None)
    x = x - np.median(x)
    mine = linked.index(idx[me]) if idx[me] in linked else None
    if mine is None:
        return None
    return float(x[mine]), float(np.mean(confs[me])), {names[k]: float(x[q]) for q, k in enumerate(linked)}


def _stack_pass2(meas):
    """Each vocal part's stack windows hold its position among the parts (from the median part). Take each part's usual
    place out (its own feel), and judge it against the MEDIAN of the parts as they then sit: a part that is displaced
    can't drag the others, and the median part changing from clip to clip can't move anyone's usual."""
    mine = {}
    for m in meas:
        for w in m["windows"]:
            mine.setdefault(m["track"], []).append((w[1], w[2] ** 2))
    usual = {k: wmedian([v for v, _ in vs], [w for _, w in vs]) for k, vs in mine.items()}
    for m in meas:
        new = []
        for t_, x, cf, xs in m["windows"]:
            corr = [v - usual[u] for u, v in xs.items() if u in usual]
            cons = float(np.median(corr)) if corr else 0.0
            new.append((t_, x - cons, cf))
        m["windows"] = new


def measure(tracks, n, lag=None, tempo=100.0):
    """tracks: [{name, vocal, E (normalised onset curve), clips: [{id, f0, f1}]}] plus `refs`-only entries
    (clips empty). -> list of per-clip measurements: {track, clip, windows: [(t_s, offset_s, conf)], ref}.
    A vocal part is measured inside its stack (see stack_position) when other vocal parts sound there, else against the
    band (every non-vocal track); everything else against the band."""
    lag = lag or int(round(LAG_MAX / FRAME))
    band = np.zeros(n, dtype=np.float32)
    for t in tracks:
        if not t["vocal"]:
            band += t["E"]
    vox = {t["name"]: t["E"] for t in tracks if t["vocal"]}
    out = []
    for t in tracks:
        if not t["clips"]:
            continue
        band_t = band - t["E"] if not t["vocal"] else band
        for c in t["clips"]:
            wins = windows_of(c["f0"], c["f1"])
            got = {"stack": [], "band": []}
            for a, b in wins:
                if t["vocal"] and len(vox) > 1 and a - lag >= 0 and b + lag <= n:
                    parts = {u: E for u, E in vox.items() if u == t["name"] or peaks(E[a:b]) >= MIN_PEAKS}
                    if len(parts) >= 2 and t["name"] in parts and peaks(t["E"][a:b]) >= MIN_PEAKS:
                        r = stack_position(parts, a, b, lag, t["name"])
                        if r is not None and abs(r[0]) <= OFF_MAX:
                            got["stack"].append((0.5 * (a + b) * FRAME, r[0], r[1], r[2]))
                            continue
                r = best_offset(t["E"], band_t, a, b, lag)
                if r is not None and r[1] >= CONF_OK and abs(r[0]) <= OFF_MAX:
                    got["band"].append((0.5 * (a + b) * FRAME, r[0], r[1]))
            out.append(dict(track=t["name"], clip=c["id"], ref="stack", windows=got["stack"], band=got["band"],
                            n_windows=len(wins), f0=c["f0"], f1=c["f1"]))
    _stack_pass2(out)
    for m in out:
        got = {"stack": m.pop("windows"), "band": m.pop("band")}
        if True:
            for k_ in got:                               # keep a clip's measure only when its windows agree
                g = got[k_]
                if len(g) >= 3:
                    v_, w_ = np.array([x[1] for x in g]), np.array([x[2] for x in g]) ** 2
                    med = wmedian(v_, w_)
                    if wmedian(np.abs(v_ - med), w_) > WIN_MAD:
                        got[k_] = []
                elif g and max(x[2] for x in g) < CONF_ONE:
                    got[k_] = []
            kind = "stack" if got["stack"] else "band"
            m.update(ref=kind, windows=got[kind])
    return out


def summarise(meas, tempo):
    """Per clip: its offset (the confidence-weighted median of its windows), a slide across it when the windows line up,
    and per track the player's usual offset. Adds keys off, conf, slope (s per s), slide (s across the clip), r2, and per
    (track, ref) the 'usual' and 'spread'."""
    for m in meas:
        w = m["windows"]
        if not w:
            m.update(off=None, conf=0.0, slope=0.0, slide=0.0, r2=0.0)
            continue
        t, v, cf = (np.array(x) for x in zip(*w))
        m["off"] = wmedian(v, cf ** 2)
        m["conf"] = float(cf.mean())
        m["slope"], m["slide"], m["r2"], m["fit"] = 0.0, 0.0, 0.0, None
        if len(w) >= 4:
            a, b, r2 = fit_line(t, v, cf ** 2)
            m["fit"] = (a, b)
            m["slope"], m["r2"] = b, r2
            m["slide"] = b * (t[-1] - t[0])
    usual = {}
    by = {}
    for m in meas:
        if m["off"] is not None:
            by.setdefault((m["track"], m["ref"]), []).append(m)
    for key, ms in by.items():
        offs = np.array([m["off"] for m in ms])
        w = np.array([(m["f1"] - m["f0"]) * m["conf"] for m in ms])
        u = wmedian(offs, w)
        spread = max(0.003, 1.4826 * float(np.median(np.abs(offs - u))))
        usual[key] = dict(usual=u, spread=spread, n=len(ms))
    return usual


def judge(meas, usual):
    """Which clips are out of place against their own player. -> list of dicts {m, kind, dev, share, optional}."""
    out = []
    bias_all = [u["usual"] for u in usual.values()]
    for m in meas:
        if m["off"] is None:
            continue
        u = usual.get((m["track"], m["ref"]))
        drifting = (abs(m["slide"]) >= DRIFT_MS / 1000 and m["r2"] >= DRIFT_R2 and m["fit"] is not None
                    and m["conf"] >= CONF_FLAG)
        if u is not None and u["n"] >= BIAS_CLIPS:
            thr = max(MIN_MS / 1000, SPREAD_X * u["spread"])
            if drifting:
                out.append(dict(m=m, kind="drift", dev=m["off"] - u["usual"], usual=u["usual"], share=SHARE[m["ref"]],
                                optional=False, n=u["n"]))
            elif abs(m["off"] - u["usual"]) >= thr and m["conf"] >= CONF_FLAG:
                out.append(dict(m=m, kind="clip", dev=m["off"] - u["usual"], usual=u["usual"], share=SHARE[m["ref"]],
                                optional=False, n=u["n"]))
        elif len(bias_all) >= 3 and m["conf"] >= CONF_FLAG:
            others = [v["usual"] for k, v in usual.items() if k[0] != m["track"] and k[1] == m["ref"]]
            if len(others) < 3:
                continue
            ref_u = float(np.median(others))
            sp = max(0.005, 1.4826 * float(np.median(np.abs(np.array(others) - ref_u))))
            dev = m["off"] - ref_u
            if abs(dev) >= max(LONE_MS / 1000, SPREAD_X * sp):
                out.append(dict(m=m, kind="clip", dev=dev, usual=ref_u, share=SHARE["lone"], optional=True,
                                n=u["n"] if u else 0))
    return out


# ---------------------------------------------------------------- Live adapter
def analyse(root, als_dir, names, vocals, include_off=False, lag=None, workers=None):
    """Read the set, measure every audio clip. -> (tempo, findings, notes). `names`: the instrument tracks (empty =
    all audio tracks); `vocals`: tracks that are vocal parts (the stack)."""
    tempo = float(root.find(".//Tempo/Manual").get("Value"))
    spb = 60.0 / tempo
    notes = {"off": [], "missing": set(), "tracks": [], "usual": {}}
    wanted = (list(names) + [v for v in vocals if v not in names]) if names else []      # no names: every track
    try:
        audio = sm.audio_tracks(root, wanted, include_off, notes["off"])
    except SystemExit:
        audio = []
    try:
        midi = TM.midi_tracks(root, wanted, include_off, notes["off"])
    except SystemExit:
        midi = []
    infos = []
    for name, t in audio:
        ev = t.find("./DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events")
        cl = []
        if ev is not None:
            for c in ev.findall("AudioClip"):
                ci = sm.clip_info(c, als_dir, tempo)
                if ci["disabled"]:
                    continue
                if not ci["path"].exists():
                    notes["missing"].add(str(ci["path"]))
                    continue
                ci["track"], ci["lane"], ci["trk"] = name, ev, t
                cl.append(ci)
        if cl:
            infos.append((name, t, cl))
    midi_h = [(name, t, TM.midi_hits(t)) for name, t in midi]
    end = max([ci["end"] for _, _, cl in infos for ci in cl] + [h["beat"] for _, _, hs in midi_h for h in hs] + [1.0])
    n = int(end * spb / FRAME) + int(LAG_MAX / FRAME) * 2 + 8
    paths = sorted({str(ci["path"]) for _, _, cl in infos for ci in cl})
    with ThreadPoolExecutor(max_workers=workers or min(8, os.cpu_count() or 2)) as ex:
        list(ex.map(file_env, paths))                        # one read per file, in parallel, then cached
    tracks = []
    for name, t, cl in infos:
        E, lvl = audio_timeline(cl, tempo, n)
        tracks.append(dict(name=name, vocal=name in vocals, E=_norm(E), lvl=lvl, trk=t, ci=cl,
                           clips=[dict(id=k, f0=max(0, int(math.ceil(ci["start"] * spb / FRAME))),
                                       f1=min(n, int(math.floor(ci["end"] * spb / FRAME)))) for k, ci in enumerate(cl)]))
    for name, t, hits in midi_h:
        if hits:
            tracks.append(dict(name=name, vocal=False, E=_norm(midi_timeline(hits, tempo, n)), clips=[], ci=[], trk=t, lvl=None))
    notes["tracks"] = [t["name"] for t in tracks if t["clips"]]
    meas = measure(tracks, n, lag, tempo)
    usual = summarise(meas, tempo)
    notes["usual"] = {f"{k[0]}|{k[1]}": dict(usual_ms=round(v["usual"] * 1000, 1), spread_ms=round(v["spread"] * 1000, 1),
                                             clips=v["n"]) for k, v in usual.items()}
    by_name = {t["name"]: t for t in tracks}
    findings, seen = [], {}
    for j in judge(meas, usual):
        ci = by_name[j["m"]["track"]]["ci"][j["m"]["clip"]]
        key = (j["m"]["track"], str(ci["path"]), round(ci["ls"], 3), round(ci["le"], 3), round(ci["end"] - ci["start"], 3),
               j["kind"], round(j["dev"] * 1000 / 4))
        if j["kind"] == "clip" and key in seen:             # the same take pasted again: one finding for all its copies
            seen[key]["_copies"].append(ci)
            continue
        f = _finding(j, by_name[j["m"]["track"]], tempo, spb)
        f["_copies"] = [ci]
        seen[key] = f
        findings.append(f)
    for f in findings:
        n_ = len(f["_copies"])
        if n_ > 1:
            f["copies"] = n_
            f["problem"] += (f"; the same take is pasted {n_ - 1} more time{'s' if n_ > 2 else ''} (at "
                             + ", ".join(where(c["start"]) for c in f["_copies"][1:4]) + (", ..." if n_ > 4 else "")
                             + ") and every copy sits the same way")
            f["fix"] = f["fix"].replace("move the whole clip", f"move each of its {n_} copies").replace(
                "the hits inside it", "the hits inside")
        m = f["_m"]                                         # the tracks to hear it against in an A/B
        a_, b_ = m["f0"], m["f1"]
        pool = [t for t in tracks if t["clips"] and t["name"] != m["track"] and t["vocal"] == (m["ref"] == "stack")]
        pool.sort(key=lambda t: -peaks(t["E"][a_:b_]))
        f["ref_tracks"] = [t["name"] for t in pool[:4] if peaks(t["E"][a_:b_]) >= MIN_PEAKS]
    notes["more"] = max(0, len(findings) - MAX_FINDINGS)
    findings = sorted(findings, key=lambda f: -f["conf"] * abs(f["dev_ms"]))[:MAX_FINDINGS]
    findings.sort(key=lambda f: (f["track"], f["_beat"]))
    for k, f in enumerate(findings, 1):
        f["id"] = f"timing-clip-{k}"
    return tempo, findings, notes


def where(beat):
    return TM.where(beat)


def _finding(j, trk, tempo, spb):
    m = j["m"]
    ci = trk["ci"][m["clip"]]
    stack = m["ref"] == "stack"
    word = "the rest of the vocal stack" if stack else "the band"
    usual_ms = j["usual"] * 1000
    keep = (f"; this player usually sits {abs(usual_ms):.0f} ms {'behind' if usual_ms > 0 else 'ahead of'} {word} "
            "and that is kept" if abs(usual_ms) >= 3 else "")
    dev_ms = j["dev"] * 1000
    opt = "OPTIONAL: " if j["optional"] else ""
    f = dict(tool="timing", track=m["track"], where=where(ci["start"]), applies="set", optional=j["optional"],
             ref=m["ref"], conf=round(m["conf"], 2), start_beat=round(ci["start"], 4), dev_ms=round(dev_ms, 1),
             usual_ms=round(usual_ms, 1), _beat=ci["start"], _m=m, _ci=ci, _j=j)
    if j["kind"] == "clip":
        mv = float(np.clip(-j["dev"] * j["share"], -MOVE_MAX, MOVE_MAX))
        mv_ms = mv * 1000
        late = "behind" if dev_ms > 0 else "ahead of"
        why = (f"this clip sits {abs(dev_ms):.0f} ms {late} {word} compared with the player's other "
               f"{j['n']} clips" if j["n"] >= BIAS_CLIPS else
               f"this clip sits {abs(dev_ms):.0f} ms {late} {word} compared with the other tracks (too few clips on this "
               "track to know its usual feel)")
        f.update(kind="clip-offset", severity=("low" if j["optional"] else "high" if abs(dev_ms) >= 25 else "medium"),
                 problem=f"{opt}{why}{keep}",
                 fix=(f"move the whole clip {mv_ms:+.0f} ms ({int(j['share'] * 100)}% of the way back; the hits inside it stay "
                      f"exactly as played; reversible: a new set)"), moves=[dict(start=ci["start"], end=ci["end"], ms=mv_ms)])
    else:
        a, b = m["fit"]
        pieces = _pieces(j, trk, ci, tempo, spb)
        slide = m["slide"] * 1000
        f["slide_ms"] = round(m["slope"] * (ci["end"] - ci["start"]) * spb * 1000, 1)
        word2 = "later" if slide > 0 else "earlier"
        f.update(kind="clip-drift", severity="high" if abs(slide) >= 30 else "medium",
                 problem=f"{opt}this clip slides {abs(slide):.0f} ms {word2} against {word} across its length "
                         f"(the offset grows steadily; not the player's feel){keep}")
        if pieces:
            moves_txt = ", ".join("%+.0f" % p["ms"] for p in pieces)
            f.update(fix=(f"cut it at {len(pieces) - 1} quiet gap(s) into {len(pieces)} pieces and move each "
                          f"{int(j['share'] * 100)}% of the way back to where the slide puts it "
                          f"({moves_txt} ms); the hits inside each piece stay as played"),
                     moves=pieces)
        else:
            f.update(fix="slides across the clip but has no quiet gap to cut at (or is looped): move its parts by hand, "
                         "or re-record that stretch", applies="manual", moves=[])
    return f


def _pieces(j, trk, ci, tempo, spb):
    """The pieces a drifting clip is cut into: [{start, end, ms}] in arrangement beats, cut where the level is lowest."""
    m = j["m"]
    if ci["loop_on"]:
        return []
    a, b = m["fit"]
    span = (ci["end"] - ci["start"]) * spb
    k = int(np.clip(math.ceil(abs(m["slide"]) / 0.012), 2, 6))
    lvl = trk["lvl"]
    f0, f1 = m["f0"], m["f1"]
    seg = lvl[f0:f1]
    if len(seg) < 10:
        return []
    ref_db = float(np.percentile(seg, 95))
    cuts = []
    w = int(1.0 / FRAME)
    for i in range(1, k):
        c = f0 + int((f1 - f0) * i / k)
        lo, hi = max(f0 + int(MIN_SPAN / FRAME), c - w), min(f1 - int(MIN_SPAN / FRAME), c + w)
        if hi <= lo:
            continue
        sm_ = np.convolve(lvl[lo:hi], np.ones(7) / 7, mode="same")
        q = int(np.argmin(sm_))
        if sm_[q] <= ref_db - 25 and (not cuts or (lo + q) - cuts[-1] >= int(MIN_SPAN / FRAME)):
            cuts.append(lo + q)
    if not cuts:
        return []
    edges = [f0] + cuts + [f1]
    out = []
    for s, e in zip(edges[:-1], edges[1:]):
        centre = 0.5 * (s + e) * FRAME
        dev = (a + b * centre) - j["usual"]
        mv = float(np.clip(-dev * j["share"], -MOVE_MAX, MOVE_MAX))
        bs = ci["start"] if s == f0 else s * FRAME / spb
        be = ci["end"] if e == f1 else e * FRAME / spb
        out.append(dict(start=bs, end=be, ms=mv * 1000))
    return out


# ---------------------------------------------------------------- writing the moves into a Live set
def _v(el, path):
    e = el.find(path)
    return float(e.get("Value")) if e is not None else None


def _set(el, path, val):
    e = el.find(path)
    if e is not None:
        e.set("Value", repr(float(val)))


def _enabled(lane, skip):
    return [c for c in lane.findall("AudioClip") if c is not skip and (c.find("./Disabled") is None
            or c.find("./Disabled").get("Value") != "true")]


def _place(lane, el, new_start, new_end, tempo):
    """Put `el` at [new_start, new_end] beats, trimming it where it would newly overlap a neighbour (by at most TRIM_MAX).
    Returns None, or why it was left where it was."""
    cs, ce = _v(el, "./CurrentStart"), _v(el, "./CurrentEnd")
    loop_on = el.find("./Loop/LoopOn") is not None and el.find("./Loop/LoopOn").get("Value") == "true"
    warped = el.find("./IsWarped") is not None and el.find("./IsWarped").get("Value") == "true"
    per = 1.0 if warped else 60.0 / tempo
    cap = TRIM_MAX * tempo / 60.0
    trim_s = trim_e = 0.0
    for c in _enabled(lane, el):
        s, e = _v(c, "./CurrentStart"), _v(c, "./CurrentEnd")
        if s < cs:                                                  # a neighbour before: does it newly reach into the start?
            trim_s = max(trim_s, max(0.0, e - new_start) - max(0.0, e - cs))
        else:                                                       # a neighbour after: does the end newly reach into it?
            trim_e = max(trim_e, max(0.0, new_end - s) - max(0.0, ce - s))
    if trim_s > cap or trim_e > cap:
        return f"it would overlap a neighbouring clip by more than {TRIM_MAX * 1000:.0f} ms"
    if (trim_s > 1e-9 or trim_e > 1e-9) and loop_on:
        return "it is a looped clip that would overlap a neighbour"
    new_start += trim_s
    new_end -= trim_e
    if new_end - new_start <= 0.05:
        return "nothing would be left of the clip"
    _set(el, "./CurrentStart", new_start)
    _set(el, "./CurrentEnd", new_end)
    el.set("Time", repr(float(new_start)))
    if trim_s > 0:
        for tag in ("LoopStart", "HiddenLoopStart"):
            if el.find(f"./Loop/{tag}") is not None:
                _set(el, f"./Loop/{tag}", _v(el, f"./Loop/{tag}") + trim_s * per)
    if trim_e > 0:
        for tag in ("LoopEnd", "OutMarker", "HiddenLoopEnd"):
            if el.find(f"./Loop/{tag}") is not None:
                _set(el, f"./Loop/{tag}", _v(el, f"./Loop/{tag}") - trim_e * per)
    return None


def _split(lane, el, pieces, tempo):
    """Cut `el` at the pieces' edges (arrangement beats) into copies that play the same sound; returns the new elements."""
    warped = el.find("./IsWarped") is not None and el.find("./IsWarped").get("Value") == "true"
    per = 1.0 if warped else 60.0 / tempo
    cs, ls = _v(el, "./CurrentStart"), _v(el, "./Loop/LoopStart")
    ids = [int(x.get("Id")) for x in lane if (x.get("Id") or "").isdigit()]
    nid = max(ids + [-1]) + 1
    new = []
    for k, p in enumerate(pieces):
        x = copy.deepcopy(el)
        x.set("Id", el.get("Id") if k == 0 else str(nid + k - 1))
        a, b = p["start"], p["end"]
        _set(x, "./CurrentStart", a)
        _set(x, "./CurrentEnd", b)
        x.set("Time", repr(float(a)))
        c0 = ls + (a - cs) * per
        c1 = ls + (b - cs) * per
        for tag, val in (("LoopStart", c0), ("LoopEnd", c1), ("StartRelative", 0.0), ("OutMarker", c1),
                         ("HiddenLoopStart", c0), ("HiddenLoopEnd", c1)):
            _set(x, f"./Loop/{tag}", val)
        f = x.find("./Fades")
        if f is not None:
            if k > 0:
                _set(f, "./FadeInLength", 0.0)
                if f.find("./IsDefaultFadeIn") is not None:
                    f.find("./IsDefaultFadeIn").set("Value", "false")
            if k < len(pieces) - 1:
                _set(f, "./FadeOutLength", 0.0)
                if f.find("./IsDefaultFadeOut") is not None:
                    f.find("./IsDefaultFadeOut").set("Value", "false")
        new.append(x)
    i = list(lane).index(el)
    lane.remove(el)
    for k, x in enumerate(new):
        lane.insert(i + k, x)
    return new


def apply(findings, tempo, strength=1.0):
    """Write the approved findings' moves into the (loaded) set the analysis came from. -> (done ids, [(finding, why)])."""
    done, skipped = [], []
    for f in findings:
        if f.get("applies") != "set" or not f.get("moves"):
            skipped.append((f, "left to do by hand"))
            continue
        for ci in f.get("_copies") or [f["_ci"]]:
            _apply_one(f, ci, tempo, strength, done, skipped)
    return done, skipped


def _apply_one(f, ci, tempo, strength, done, skipped):
    lane, el = ci["lane"], ci["el"]
    if el not in list(lane):
        skipped.append((f, "the clip was replaced by an earlier fix (an unrolled loop)"))
        return
    mv = [dict(p, ms=p["ms"] * strength) for p in f["moves"]]
    if len(mv) == 1:
        pieces = [el]
    else:
        if el.find("./Loop/LoopOn") is not None and el.find("./Loop/LoopOn").get("Value") == "true":
            skipped.append((f, "a looped clip can't be cut here"))
            return
        pieces = _split(lane, el, mv, tempo)
    why = None
    for x, p in zip(pieces, mv):
        d = p["ms"] / 1000.0 * tempo / 60.0
        if abs(p["ms"]) < MOVE_MIN * 1000:
            continue
        why = _place(lane, x, _v(x, "./CurrentStart") + d, _v(x, "./CurrentEnd") + d, tempo) or why
    if why and len(pieces) == 1:
        skipped.append((f, why))
    elif f["id"] not in done:
        done.append(f["id"])


def public(f):
    return {k: v for k, v in f.items() if not k.startswith("_")}
