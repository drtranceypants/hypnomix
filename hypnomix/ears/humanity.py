#!/usr/bin/env python3
"""The humanity budget: did the fixes keep the person in the music?

Compares a track or a mix before and after fixes, and says in plain words whether the feel was kept.

  --kind vocal       a pitch-corrected take (same length): vibrato depth kept, pitch jitter kept, slides kept, voice colour
                     not moved (the measures of `hypnomix naturalness`)
  --kind instrument  a drum or instrument track after a timing fix: how loosely its hits sit around the 16th-note grid
                     (the spread), kept; a track that was quantised by accident loses it
  --kind mix         a whole mix: crest factor (peak against average level) section by section, and the loudness range

The budget (what a fix may cost):
  vibrato depth kept   at least 90 %      pitch jitter kept          at least 80 %
  slides kept          at least 80 %      voice colour moved         at most 2 dB
  timing spread kept   at least 85 %      crest factor, any section  within 1.5 dB (unless the polish is "Radio polish")

    hypnomix humanity BEFORE.wav AFTER.wav [--kind vocal|instrument|mix] [--bpm N] [--polish "Radio polish"] [--json OUT.json]

Exit 0 when every item is within budget, 1 when one is not. Nothing here changes a file.
"""
import argparse
import json
import sys

import numpy as np

BUDGET = dict(vibrato=0.90, jitter=0.80, slides=0.80, formant_db=2.0, timing=0.85, crest_db=1.5)
SEARCH = 0.070            # a hit more than this from a 16th slot is not assigned to it (as in session/timing.py)
SR_O, HOP_O = 44100, 128  # onset analysis: about 3 ms steps


def _item(name, value, ok, words):
    return dict(name=name, value=None if value is None or not np.isfinite(value) else float(value), ok=bool(ok), words=words)


def _share(v):
    return "n/a" if not np.isfinite(v) else f"{v:.0%}"


# ---------------------------------------------------------------- vocal
def vocal(x, y, sr):
    """Items for one pitch-corrected take. x, y: mono float32, same length."""
    from hypnomix.ears import naturalness as NAT
    from hypnomix.studio import tune as T
    mx, my = T.track_pitch(x, sr), T.track_pitch(y, sr)
    notes = T.segment_notes(mx)
    off = T.estimate_tuning(notes) / 100 if notes else 0.0
    for n in notes:
        n["target"] = round(n["centre"] - off) + off
        b, c = mx[n["k0"]:n["k1"]], my[n["k0"]:n["k1"]]
        ok = np.isfinite(b) & np.isfinite(c)
        n["action"] = "fix" if ok.any() and abs(np.median(c[ok] - b[ok])) * 100 > 3 else "ok"
    # a fix may also flatten a note without moving its centre: judge every note with a tracked pitch
    for n in notes:
        b, c = mx[n["k0"]:n["k1"]], my[n["k0"]:n["k1"]]
        if np.isfinite(b).all() and np.isfinite(c).all() and n["action"] == "ok":
            n["action"] = "fix"
    res = NAT.compare(x, y, sr, notes, mx, my)
    items = []
    v = res["vibrato_depth_retained"]
    items.append(_item("vibrato", v, not np.isfinite(v) or v >= BUDGET["vibrato"],
                       f"vibrato depth kept {_share(v)} (needs {BUDGET['vibrato']:.0%}; {res['vibrato_notes']} notes with a vibrato)"))
    j = res["jitter_retained"]
    items.append(_item("jitter", j, not np.isfinite(j) or j >= BUDGET["jitter"],
                       f"natural pitch wobble kept {_share(j)} (needs {BUDGET['jitter']:.0%})"))
    s = res["transition_slope_retained"]
    items.append(_item("slides", s, not np.isfinite(s) or s >= BUDGET["slides"],
                       f"slides between notes kept {_share(s)} (needs {BUDGET['slides']:.0%})"))
    f = res["formant_shift_db"]
    items.append(_item("voice colour", f, not np.isfinite(f) or f <= BUDGET["formant_db"],
                       "voice colour moved " + ("n/a" if not np.isfinite(f) else f"{f:.1f} dB") + f" (at most {BUDGET['formant_db']:.0f} dB)"))
    return items, res


# ---------------------------------------------------------------- instrument
def onset_times(y, sr):
    """Hit times (seconds) of a mono signal, about 3 ms resolution."""
    import librosa
    z = librosa.resample(np.asarray(y, np.float32), orig_sr=sr, target_sr=SR_O) if sr != SR_O else np.asarray(y, np.float32)
    env = librosa.onset.onset_strength(y=z, sr=SR_O, hop_length=HOP_O)
    fr = librosa.onset.onset_detect(onset_envelope=env, sr=SR_O, hop_length=HOP_O, backtrack=False, units="frames")
    return fr * HOP_O / SR_O


def _grid_fit(t, bpm=None):
    """(sixteenth length s, offset s) of the grid the hits sit on: the tempo (given, or the one that makes the hits
    cluster tightest around a 16th grid) and the phase of the hits' circular mean."""
    def fit(step):
        ph = 2 * np.pi * (t % step) / step
        c = np.exp(1j * ph).mean()
        return abs(c), (np.angle(c) / (2 * np.pi)) * step % step
    if bpm:
        return 15.0 / bpm, fit(15.0 / bpm)[1]
    best = None
    for b in np.arange(60.0, 200.0, 0.1):
        r, off = fit(15.0 / b)
        if best is None or r > best[0] + 1e-9:
            best = (r, b, off)
    return 15.0 / best[1], best[2]


def spread(t, step, off):
    """Standard deviation (ms) of the hits' distance from the nearest 16th slot, for hits within SEARCH of one."""
    d = ((t - off + step / 2) % step) - step / 2
    d = d[np.abs(d) <= SEARCH]
    return (float(np.std(d)) * 1000 if len(d) >= 8 else float("nan")), len(d)


def instrument(x, y, sr, bpm=None):
    tx, ty = onset_times(x, sr), onset_times(y, sr)
    if len(tx) < 8:
        return [_item("timing spread", float("nan"), True, "too few hits to measure the timing spread")], {}
    step, off = _grid_fit(tx, bpm)
    sx, nx = spread(tx, step, off)
    sy, ny = spread(ty, step, off)
    kept = sy / sx if np.isfinite(sx) and np.isfinite(sy) and sx > 1e-6 else float("nan")
    ok = not np.isfinite(kept) or kept >= BUDGET["timing"]
    words = (f"timing spread kept {_share(kept)} (hits sit {sx:.1f} ms from the grid before, {sy:.1f} ms after; needs "
             f"{BUDGET['timing']:.0%})") if np.isfinite(kept) else "timing spread not measurable"
    return [_item("timing spread", kept, ok, words)], dict(spread_before_ms=sx, spread_after_ms=sy, hits_before=nx, hits_after=ny)


# ---------------------------------------------------------------- mix
def sections(n, sr, secs=10.0):
    w = int(secs * sr)
    return [(a, min(n, a + w)) for a in range(0, n, w) if min(n, a + w) - a >= w // 2]


def crest_db(seg):
    pk = float(np.max(np.abs(seg))) + 1e-12
    rms = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2))) + 1e-12
    return 20 * np.log10(pk / rms)


def loudness_range(y, sr, win=3.0):
    """Spread (dB) of the short-term level (3 s windows, 10th to 95th percentile) over the parts that are not near silent."""
    w = int(win * sr)
    if len(y) < 2 * w:
        return float("nan")
    lv = np.array([20 * np.log10(np.sqrt(np.mean(y[a:a + w].astype(np.float64) ** 2)) + 1e-12)
                   for a in range(0, len(y) - w + 1, w // 2)])
    lv = lv[lv > lv.max() - 40]
    return float(np.percentile(lv, 95) - np.percentile(lv, 10))


def mix(x, y, sr, radio=False):
    n = min(len(x), len(y))
    x, y = x[:n], y[:n]
    secs = sections(n, sr)
    d = [crest_db(y[a:b]) - crest_db(x[a:b]) for a, b in secs]
    worst = max(d, key=abs) if d else float("nan")
    lx, ly = loudness_range(x, sr), loudness_range(y, sr)
    ok = radio or not d or abs(worst) <= BUDGET["crest_db"]
    where = f" (section {int(np.argmax(np.abs(d))) + 1} of {len(d)})" if d else ""
    words = (f"crest factor changed {worst:+.1f} dB at most{where}; "
             + ("Radio polish allows it" if radio else f"needs within {BUDGET['crest_db']} dB")) if d else \
        "crest factor not checked: the mix is too short to split into sections"   # was "+nan dB at most"
    items = [_item("crest factor", worst, ok, words)]
    if np.isfinite(lx) and np.isfinite(ly):
        items.append(_item("loudness range", ly - lx, True, f"loudness range {lx:.1f} dB before, {ly:.1f} dB after (for information)"))
    fin = lambda v: v if np.isfinite(v) else None       # too short for a loudness range: null, not NaN
    return items, dict(crest_change_db=[round(v, 2) for v in d], lra_before=fin(lx), lra_after=fin(ly))


# ---------------------------------------------------------------- the whole check
def check(x, y, sr, kind="vocal", bpm=None, radio=False):
    """-> dict(kind, ok, items=[dict(name, value, ok, words)], detail). x, y: mono float arrays, the same take."""
    x, y = np.asarray(x, np.float32), np.asarray(y, np.float32)
    if kind == "vocal":
        items, detail = vocal(x, y, sr)
    elif kind == "instrument":
        items, detail = instrument(x, y, sr, bpm)
    elif kind == "mix":
        items, detail = mix(x, y, sr, radio)
    else:
        raise ValueError(f"unknown kind {kind!r} (vocal, instrument or mix)")
    return dict(kind=kind, ok=all(i["ok"] for i in items), items=items, detail=detail)


def check_files(before, after, kind="vocal", bpm=None, radio=False):
    from hypnomix.core import dsp
    x, sr = dsp.load(before)
    y, sr2 = dsp.load(after)
    if sr != sr2:
        raise ValueError("the two files must have the same sample rate")
    if kind != "mix" and len(x) != len(y):
        raise ValueError("the two files must be the same take: same length (a pitch or timing fix keeps the length)")
    return check(x.mean(1), y.mean(1), sr, kind, bpm, radio)


def text(res):
    lines = [("PASS: the feel was kept" if res["ok"] else "FAIL: the fixes cost too much feel") + f" ({res['kind']})"]
    for i in res["items"]:
        lines.append(("  ok    " if i["ok"] else "  COST  ") + i["words"])
    return "\n".join(lines)


def _json_safe(o):
    """NaN/inf become null: json.dumps would write the bare word NaN, which no JSON reader (or the app) accepts."""
    if isinstance(o, dict):
        return {k: _json_safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_json_safe(v) for v in o]
    if isinstance(o, (float, np.floating)):
        return float(o) if np.isfinite(o) else None
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix humanity", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--kind", choices=["vocal", "instrument", "mix"], default="vocal")
    ap.add_argument("--bpm", type=float, help="instrument: the song's tempo (default: found from the hits)")
    ap.add_argument("--polish", default="", help='mix: with "Radio polish" the crest factor may change by more than 1.5 dB')
    ap.add_argument("--json", action="store_true", help="print the result as JSON instead of words")
    a = ap.parse_args(argv)
    try:
        res = check_files(a.before, a.after, a.kind, a.bpm, a.polish.strip().lower().startswith("radio"))
    except ValueError as e:
        sys.exit(str(e))
    print(json.dumps(_json_safe(res), indent=1, default=float) if a.json else text(res))
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
