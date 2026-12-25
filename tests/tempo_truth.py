"""Measure a beat finder against songs whose beats are known (tests/tempo_songs.py).

  python -m tests.tempo_truth [--set dev|held|real] [--finder new|old|follow] [--only NAME ...] [--jobs 6] [--json OUT]

The songs are made once and kept in HX_TEMPO_CACHE (default: a folder in the system's temporary folder). `--set real`
measures on recordings with beat marks, when HX_TEMPO_REAL names a folder that holds them (they are not part of the
repository: docs/TEMPO.md says which ones were used and under which licence).

The numbers: F of beats and bar lines (a beat counts when it is within 70 ms of a true one), CMLt / AMLt (the share of
beats inside runs that follow the truth; AMLt also allows half, double and off-beat), tempo error per bar, share of bars
with the right meter, how much of the free time was marked, and `stray`: clicks where nobody would tap (in free time, in
silence, before the first and after the last beat).
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

TOL = 0.07


# ------------------------------------------------------------------ the measures
def hits(est, ref, tol=TOL):
    """Pairs of (est, ref) indices within tol, each used once, nearest in time order."""
    est, ref, out, j = np.asarray(est, float), np.asarray(ref, float), [], 0
    for i, r in enumerate(ref):
        while j < len(est) and est[j] < r - tol:
            j += 1
        if j < len(est) and abs(est[j] - r) <= tol:
            if j + 1 < len(est) and abs(est[j + 1] - r) < abs(est[j] - r) and not (i + 1 < len(ref) and abs(est[j + 1] - ref[i + 1]) < abs(est[j + 1] - r)):
                j += 1
            out.append((j, i))
            j += 1
    return out


def fmeasure(est, ref, tol=TOL):
    if not len(ref) and not len(est):
        return 1.0
    if not len(ref) or not len(est):
        return 0.0
    return 2.0 * len(hits(est, ref, tol)) / (len(est) + len(ref))


def _cont(est, ref):
    """CMLt: share of true beats matched inside runs (phase and period within 17.5 % of a beat)."""
    if len(est) < 2 or len(ref) < 2:
        return 0.0
    ok = np.zeros(len(est), bool)
    near = np.array([int(np.argmin(np.abs(ref - e))) for e in est])
    for i, e in enumerate(est):
        k = near[i]
        pr = ref[k] - ref[k - 1] if k else ref[1] - ref[0]
        pe = est[i] - est[i - 1] if i else est[1] - est[0]
        phase = abs(e - ref[k]) < 0.175 * pr
        ok[i] = phase and abs(1 - pe / pr) < 0.175 and (i == 0 or near[i - 1] == k - 1 or not ok[i - 1])
    return float(ok.sum()) / max(len(est), len(ref))


def continuity(est, ref):
    """(CMLt, AMLt)."""
    est, ref = np.asarray(est, float), np.asarray(ref, float)
    c = _cont(est, ref)
    if len(ref) < 4:
        return c, c
    mid = (ref[:-1] + ref[1:]) / 2
    alts = [np.sort(np.concatenate([ref, mid])), mid, ref[::2], ref[1::2]]
    return c, max([c] + [_cont(est, a) for a in alts])


def measure(res, song):
    """One row. res: dict(beats, bars [(start, end, num, den)], free [(a, b)], conf (per beat) or None)."""
    beats, bars = np.asarray(res["beats"], float), list(res["bars"])
    lines = np.array([b[0] for b in bars])
    tb, tl = np.asarray(song.beats, float), np.array([b[0] for b in song.bars])
    row = dict(F=fmeasure(beats, tb) if len(tb) else None, barF=fmeasure(lines, tl) if len(tl) else None)
    row["CMLt"], row["AMLt"] = continuity(beats, tb) if len(tb) else (None, None)
    free = song.free
    dur = len(song.audio) / song.sr if song.audio is not None else tb[-1] + 1
    # tempo: over every true bar, the tempo the map gives there
    te = []
    if len(beats) > 2:
        units = np.arange(len(beats)) + 0.0
        for (a, b, n, d) in song.bars:
            if any(a < f1 and b > f0 for f0, f1 in free) or b > beats[-1] + 0.05 or a < beats[0] - 0.05:
                continue
            nb = len(tb[(tb >= a - 1e-6) & (tb < b - 1e-6)])
            got = np.interp(b, beats, units) - np.interp(a, beats, units)
            if nb:
                te.append(abs(got / nb - 1) * 100)
    row["tempo_err"] = float(np.median(te)) if te else None
    if len(tl):
        ok = 0
        for (a, b, n, d) in song.bars:
            k = int(np.argmin(np.abs(lines - a))) if len(lines) else -1
            ok += k >= 0 and abs(lines[k] - a) <= TOL and tuple(bars[k][2:4]) == (n, d)
        row["meter"] = ok / len(song.bars) if song.bars[0][2] else None       # (0: nobody wrote the meter down)
    else:
        row["meter"] = None
    if free:                                             # share of the free seconds that are marked, and of the marks that are right
        g = np.arange(0, dur, 0.05)
        t, e = np.zeros(len(g), bool), np.zeros(len(g), bool)
        for a, b in free:
            t |= (g >= a) & (g < b)
        for a, b in res.get("free", []):
            e |= (g >= a) & (g < b)
        e &= (g >= tb[0]) & (g <= tb[-1]) | t             # before the first and after the last beat nobody minds
        row["free"] = float(2 * (t & e).sum() / max(1, t.sum() + e.sum()))
    else:
        row["free"] = None
    if len(tb):
        p = float(np.median(np.diff(tb))) if len(tb) > 1 else 0.5
        stray = sum(1 for x in beats if (x < tb[0] - 0.5 * p and not any(abs(x - y) < TOL for y in tb)) or x > tb[-1] + 0.5 * p
                    or any(a + 0.12 < x < b - 0.12 for a, b in free))
        row["stray"] = int(stray)
    else:
        row["stray"] = None                              # only bar lines are known
    row["n"], row["dur"] = len(tb), dur
    if res.get("conf") is not None and len(res["conf"]) == len(beats) and len(tb):
        good = np.zeros(len(beats), bool)
        for j, _ in hits(beats, tb):
            good[j] = True
        row["calib"] = [(float(c), bool(g)) for c, g in zip(res["conf"], good)]
        if res.get("bar_conf") is not None and len(tl):
            gb = np.zeros(len(lines), bool)
            for j, _ in hits(lines, tl):
                gb[j] = True
            row["bcalib"] = [(float(c), bool(g)) for c, g in zip(res["bar_conf"], gb)]
    return row


# ------------------------------------------------------------------ finders
def old(path):
    from hypnomix.session import beats as B
    m = B.track(path)
    bars = m["bars"]
    return dict(beats=m["beats"], bars=[(a, b, 4, 4) for a, b in zip(bars, list(bars[1:]) + [bars[-1] + 2])], free=[], conf=None)


def new(path):
    from hypnomix.session import tempo_solve as TS
    return flat(TS.analyse(path))


def flat(r):
    b = [x for x in r["bars"] if x["kind"] != "free"]
    return dict(beats=[x["t"] for x in r["beats"]], conf=[x["sure"] for x in r["beats"]], free=[(x["start"], x["end"]) for x in r["free"]],
                bars=[(x["start"], x["end"], x["num"], x["den"]) for x in b if x["kind"] != "pickup"],
                bar_conf=[x["sure"] for x in b if x["kind"] != "pickup"])


def follow(path):
    from hypnomix.session import tempo_follow as TL
    r = TL.follow_file(path)
    return dict(beats=r["beats"], bars=[], free=[], conf=None)


FINDERS = dict(old=old, new=new, follow=follow)


# ------------------------------------------------------------------ the songs, kept on disk
def cache():
    d = Path(os.environ.get("HX_TEMPO_CACHE") or Path(tempfile.gettempdir()) / "hypnomix-tempo-truth")
    d.mkdir(parents=True, exist_ok=True)
    return d


def song_file(name, seed):
    """(path of the WAV, Song without its audio)."""
    import soundfile as sf
    from tests import tempo_songs as T
    d = cache()
    stem = d / f"{name}-{seed}-v{T.VERSION}"
    w, j = stem.with_suffix(".wav"), stem.with_suffix(".json")
    if not (w.exists() and j.exists()):
        s = T.make(name, seed)
        part = stem.with_suffix(f".{os.getpid()}.wav")
        sf.write(str(part), s.audio, s.sr, subtype="PCM_16")
        os.replace(part, w)
        j.write_text(json.dumps(dict(name=name, sr=s.sr, beats=[float(x) for x in s.beats], bars=[[float(a), float(b), int(n), int(m)] for a, b, n, m in s.bars],
                                     free=[[float(a), float(b)] for a, b in s.free], kind=s.kind, frames=len(s.audio))), encoding="utf-8")
    x = json.loads(j.read_text(encoding="utf-8"))
    return w, T.Song(name, x["sr"], range(x["frames"]), np.array(x["beats"]), [tuple(b) for b in x["bars"]], [tuple(f) for f in x["free"]], x["kind"])


def real_songs():
    """[(path, Song)] from HX_TEMPO_REAL: every sub-folder a group; X.wav / X.flac next to X.truth.json
    (dict(beats=[...], bars=[[start, end, num, den]], held=bool))."""
    import soundfile as sf
    from tests import tempo_songs as T
    root = os.environ.get("HX_TEMPO_REAL")
    out = []
    for j in sorted(Path(root).rglob("*.truth.json")) if root else []:
        x = json.loads(j.read_text(encoding="utf-8"))
        w = next((j.with_name(j.name[:-11] + e) for e in (".wav", ".flac") if j.with_name(j.name[:-11] + e).exists()), None)
        if w is None:
            continue
        i = sf.info(str(w))
        out.append((w, T.Song(j.name[:-11], i.samplerate, range(i.frames), np.array(x["beats"]), [tuple(b) for b in x["bars"]], [],
                              j.parent.name + ("" if x.get("held", True) else "-dev"))))
    return out


def run_one(a):
    finder, name, seed = a
    w, s = song_file(name, seed) if seed is not None else next(x for x in real_songs() if str(x[0]) == name)
    t = time.time()
    try:
        r = FINDERS[finder](str(w))
    except Exception as e:                                  # a refusal is a result: nothing found
        r = dict(beats=[], bars=[], free=[], conf=None)
        if os.environ.get("HX_TEMPO_RAISE"):
            raise
        print(f"  {s.name}: {type(e).__name__}: {e}", file=sys.stderr)
    row = measure(r, s)
    row.update(name=s.name, seed=seed, kind=s.kind, secs=time.time() - t)
    return row


COLS = ("F", "barF", "CMLt", "AMLt", "tempo_err", "meter", "free", "stray")


def mean(rows, k):
    v = [r[k] for r in rows if r.get(k) is not None]
    return float(np.mean(v)) if v else None


def table(rows, each=True):
    f = lambda v: "    - " if v is None else f"{v:6.2f}"
    out = [f"{'':24s}" + "".join(f"{c:>10s}" for c in COLS)]
    kinds = list(dict.fromkeys(r["kind"] for r in rows))
    for k in kinds:
        rs = [r for r in rows if r["kind"] == k]
        if each:
            out += [f"{r['name'][:20] + ('' if r['seed'] is None else ' ' + str(r['seed'])):24s}" + "".join(f"{f(r[c]):>10s}" for c in COLS) for r in rs]
        out.append(f"{'== ' + k + f' ({len(rs)})':24s}" + "".join(f"{f(mean(rs, c)):>10s}" for c in COLS))
    return "\n".join(out)


def calibration(rows, key="calib"):
    v = [x for r in rows for x in r.get(key, [])]
    out = []
    for a, b in ((0, .3), (.3, .5), (.5, .7), (.7, .85), (.85, .95), (.95, 1.01)):
        g = [ok for c, ok in v if a <= c < b]
        if g:
            out.append(f"  said {a:.2f}-{min(b, 1):.2f}: {len(g):6d}, right {np.mean(g) * 100:5.1f} %")
    return "\n".join(out)


def run(which="dev", finder="new", only=(), jobs=6, seeds=None):
    from tests import tempo_songs as T
    if which == "real":
        todo = [(finder, str(w), None) for w, s in real_songs() if not only or any(o in str(w) for o in only)]
    else:
        todo = [(finder, n, s) for n, s in T.split(which) if not only or n in only]
    if jobs <= 1:
        return [run_one(t) for t in todo]
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(jobs) as ex:
        return list(ex.map(run_one, todo))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tempo_truth")
    ap.add_argument("--set", default="dev", choices=("dev", "held", "real")); ap.add_argument("--finder", default="new", choices=tuple(FINDERS))
    ap.add_argument("--only", nargs="*", default=[]); ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--json"); ap.add_argument("--short", action="store_true")
    a = ap.parse_args(argv)
    rows = run(a.set, a.finder, a.only, a.jobs)
    print(table(rows, not a.short))
    if any("calib" in r for r in rows):
        print("beats: how sure it said it was, and how often it was right\n" + calibration(rows))
        print("bar lines\n" + calibration(rows, "bcalib"))
    print(f"seconds of work for each minute of audio: {sum(r['secs'] for r in rows) / sum(r['dur'] for r in rows) * 60:.2f}")
    if a.json:
        Path(a.json).write_text(json.dumps(rows), encoding="utf-8")


if __name__ == "__main__":
    main()
