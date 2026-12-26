"""From a solved tempo map (tempo_solve) to the tempo points and meters of a session.

tempo_solve says at which second every bar of the playing starts. A session's tempo map knows no such seconds: it begins
with bar 1 at 0:00, and every later bar line is wherever the tempos and meters before it put it. So the time before the
first downbeat (a pickup, an intro, a count) needs bars of its own, a free passage needs as many bars as it lasts, and
every tempo is worked out from where the map really stands, not from the bar alone: rounding never adds up.

  build(res) -> dict(points, meters, numbers, first_bar, times)
      points    [{bar, beat, bpm, time}]   quarter notes a minute, from bar 1 beat 1, one steady tempo between points
      meters    [{bar, divisions_per_bar, note_value[, lead_in]}]   the first is at bar 1
      numbers   the session's bar number of every played bar, in the order of res["bars"]
      times     where the map puts every one of those bars (seconds)

The first tempo is the song's own (its median, or the exact one of a fixed grid) whenever there is room for it before the
first downbeat: the session shows it as "the tempo of the song"."""
from __future__ import annotations

import math

NEAR = 0.012              # seconds: a first downbeat this close to 0:00 is at 0:00
HUMAN = 0.002             # a tempo is kept while the next bar line lands this close
OFF_GRID = 0.045          # bars of a "fixed" song further from its grid than this: follow them instead
ON_CLICK = 0.015          # beats this close to a click were played to it
LEAST = 0.375             # quarter notes: less than this before a bar line is no bar, the bar before it stretches
LEAST_PLAYED = 0.75       # the same where the tempo follows the playing in 4/4, 3/4 …
LO, HI = 20.0, 400.0      # what the engine takes


def beat_len(num, den):
    """Quarter notes in one beat as people count it (a dotted quarter in 6/8, 9/8 and 12/8)."""
    if den == 8:
        return 1.5 if num in (6, 9, 12) else 0.5
    return 4.0 / den


def _meter_of(q, den, least=1):
    """The meter of one bar of q quarter notes, in note values of `den` when they fit."""
    for d in [x for x in (den, 4, 8, 16) if x in (1, 2, 4, 8, 16)]:
        n = q * d / 4.0
        if abs(n - round(n)) < 1e-6 and least <= round(n) <= 99:
            return int(round(n)), d
    return max(1, int(round(q * 4.0))), 16


def _fill(seconds, bpm, num, den, lead=False, on_beats=False):
    """Bars for a stretch without bar lines of its own: as quarter notes a bar, near `bpm`. Whole bars when that hardly
    bends the tempo, else one short bar more (before the whole ones in a lead-in, after them elsewhere)."""
    q = seconds * bpm / 60.0
    if q < LEAST:
        return []
    qbar, qbeat = num * 4.0 / den, beat_len(num, den)
    ways = [(qbar, 0.04 if lead else 0.12), (qbeat, 0.12), (0.5, 0.12), (0.25, math.inf)]
    if on_beats:
        ways = [(qbeat, 0.04)] + ways
    elif den <= 4:                                         # whole quarter notes: the engine needs them there (see _aligned)
        if q < LEAST_PLAYED:
            return []
        ways = ways[:2] + [(1.0, math.inf)]
    total = 0.25
    for unit, room in ways:
        n = int(round(q / unit))
        if n >= 1 and abs(n * unit / q - 1.0) <= room:
            total = n * unit
            break
    whole = int(math.floor(total / qbar + 1e-6))
    rest = round(total - whole * qbar, 6)
    rows = [qbar] * whole
    if rest > 1e-6:
        rows = [rest] + rows if lead else rows + [rest]
    return rows


def _aligned(rows, last):
    """The rows with every meter written so that the engine puts its bars where they belong. When 4/4 begins half a beat off
    the count of quarter notes from the start (after a bar of 5/8 or 7/8), the engine makes every later tempo point half a
    beat late, and the song is a beat off after two bars. The same bars counted in eighths (8/8) come out right. `last`: the
    quarter of the last tempo point; nothing is late when no point follows."""
    out, k = [], 0
    while k < len(rows):
        q, n, d, ahead = rows[k]
        end = k + 1
        while end < len(rows) and rows[end][1:3] == (n, d):
            end += 1
        by = 1
        while last > q + 1e-6 and d * by < 16 and abs(q * d * by / 4.0 - round(q * d * by / 4.0)) > 1e-6:
            by *= 2
        out += [(r[0], n * by, d * by, r[3]) for r in rows[k:end]]
        k = end
    return out


def _played(b):
    """Quarter notes really played in a bar entry (a chain can end, or be cut, inside a bar)."""
    num, den = int(b.get("num") or 4), int(b.get("den") or 4)
    qbar, qbeat = num * 4.0 / den, beat_len(num, den)
    q = float(b.get("bpm") or 0.0) * (float(b["end"]) - float(b["start"])) / 60.0
    n = max(1, int(round(q / qbeat)))
    return min(qbar, n * qbeat)


def build(res, offset=0.0):
    """The session's tempo points and meters for a solved map; `offset`: where the file's 0:00 sits in the session."""
    bars = [b for b in (res.get("bars") or []) if b.get("kind") == "bar"]
    at = [float(b["start"]) + offset for b in bars]
    skip = next((i for i, t in enumerate(at) if t >= -NEAR), len(bars))
    fixed = bool(res.get("steady"))
    song = float(res.get("bpm") or 0.0) or 120.0
    if skip >= len(bars):
        num, den = (int(bars[0]["num"]), int(bars[0]["den"])) if bars else (4, 4)
        return dict(points=[dict(bar=1, beat=1, bpm=round(min(HI, max(LO, song)), 2), time=0.0)],
                    meters=[dict(bar=1, divisions_per_bar=num, note_value=den)],
                    numbers=[1] * len(bars), times=[0.0] * len(bars), first_bar=1)
    if fixed:
        song = _quarter_tempo(bars[skip:], song)
        out = _lay(res, bars, at, skip, song, True)
        if out["off"] <= OFF_GRID:
            return out
    return _lay(res, bars, at, skip, song, False)


def _quarter_tempo(bars, bpm):
    """A fixed grid's exact tempo in quarter notes (the solver counts beats: a dotted quarter in 6/8)."""
    per = [b["num"] * 4.0 / b["den"] * 60.0 / (float(b["end"]) - float(b["start"])) for b in bars
           if float(b["end"]) - float(b["start"]) > 0.05]
    if not per:
        return bpm
    mid = sorted(per)[len(per) // 2]
    return min((bpm * f for f in (1.0, 1.5, 0.5, 2.0)), key=lambda v: abs(math.log(v / mid)))


def _lay(res, bars, at, skip, song, fixed):
    beats = {}
    for b in res.get("beats") or []:
        beats.setdefault(b.get("bar"), []).append(b)
    num0, den0 = int(bars[skip]["num"]), int(bars[skip]["den"])
    lead = at[skip]
    rows = []                                              # every bar of the session: (quarter where it starts, num, den, in the lead-in)
    marks = [(0.0, 0.0)]                                   # (quarter, second) the map has to pass through
    q = 0.0
    late = 0.0                                             # a first downbeat too near 0:00 for a bar before it
    if lead > NEAR:
        ahead = _fill(lead, song, num0, den0, lead=True, on_beats=fixed)
        if not ahead:
            late = lead
        for x in ahead:
            short = abs(x - num0 * 4.0 / den0) > 1e-6
            exact = abs(sum(ahead) * 60.0 / song - lead) < HUMAN
            n, d = _meter_of(x, den0, 1 if exact else 2) if short else (num0, den0)
            rows.append((q, n, d, True))
            q += x
        if ahead:
            keep = _hold(rows, q, lead * song / 60.0)      # the song's own tempo first, then what lands on the downbeat
            if keep:
                marks.append((keep, keep * 60.0 / song))
            marks.append((q, lead))
    first, ahead_marks = len(rows), marks[:-1]

    numbers, starts = [1] * len(bars), [0.0] * len(bars)
    for i in range(skip, len(bars)):
        b = bars[i]
        num, den = int(b["num"]), int(b["den"])
        qbar, qbeat = num * 4.0 / den, beat_len(num, den)
        bpm = song if fixed else min(HI, max(LO, float(b.get("bpm") or song)))
        t0 = at[i]
        numbers[i], starts[i] = len(rows) + 1, q
        nxt = bars[i + 1] if i + 1 < len(bars) else None
        gap = []
        if nxt is None:
            whole, t1 = qbar, t0 + qbar * 60.0 / bpm
        else:
            t1 = at[i + 1]
            whole = qbar
            if float(nxt["start"]) - float(b["end"]) < 0.02:              # the playing goes on
                if not fixed:
                    whole = _played(b)
            elif t0 + (qbar - 0.2 * qbeat) * 60.0 / bpm > t1:             # it stopped, and came back before the bar was over
                n = int(round((t1 - t0) * bpm / 60.0 / qbeat))
                whole = min(qbar, max(1, n) * qbeat)
            else:
                over = t0 + qbar * 60.0 / bpm
                gap = _fill(t1 - over, bpm, num, den, on_beats=fixed)
                if gap:
                    t1 = over
        rows.append((q, num, den, False) if abs(whole - qbar) < 1e-6 else (q, *_meter_of(whole, den), False))
        if late and i == skip:
            step = 4.0 / rows[-1][2]                       # the first beat at the song's tempo, the second one takes the wait
            if whole > step + 1e-6:
                marks.append((q + step, step * 60.0 / song))
                if whole > 2 * step + 1e-6:
                    marks.append((q + 2 * step, t0 + 2 * step * 60.0 / bpm))
        elif not fixed and b.get("resolution") == "beat" and abs(whole - qbar) < 1e-6:
            inside = sorted((x for x in beats.get(b.get("index")) or [] if x["t"] < float(b["end"]) - 0.02), key=lambda x: x["t"])
            if len(inside) == int(round(qbar / qbeat)):
                marks += [(q + j * qbeat, x["t"] + at[i] - float(b["start"])) for j, x in enumerate(inside) if j]
        q += whole
        marks.append((q, t1))
        for x in gap:
            short = abs(x - qbar) > 1e-6
            rows.append((q, *(_meter_of(x, den) if short else (num, den)), False))
            q += x
        if gap:
            marks.append((q, at[i + 1]))

    if fixed:                                              # one tempo from the first downbeat on, on the grid all bars agree on
        base = starts[skip]
        zero = sorted(at[i] - (starts[i] - base) * 60.0 / song for i in range(skip, len(bars)))[(len(bars) - skip) // 2]
        on = lambda x: (x, zero + (x - base) * 60.0 / song)
        if abs(zero - base * 60.0 / song) <= NEAR:         # that is where the song's tempo from 0:00 puts it anyway
            marks = [(0.0, 0.0), (q, q * 60.0 / song)]
        elif late:
            step = 4.0 / rows[0][2]
            marks = [(0.0, 0.0), (step, step * 60.0 / song), on(2 * step), on(max(q, 3 * step))]
        else:
            marks = ahead_marks + [on(base), on(q)]

    points, sec = _points(marks, song, fixed)
    rows = _aligned(rows, points[-1][0] if points else 0.0)
    out_meters = []
    for k, (_, n, d, ahead) in enumerate(rows):
        if not out_meters or (out_meters[-1]["divisions_per_bar"], out_meters[-1]["note_value"]) != (n, d):
            m = dict(bar=k + 1, divisions_per_bar=n, note_value=d)
            if ahead and abs(n * den0 - num0 * d) > 0:
                m["lead_in"] = True
            out_meters.append(m)
    pts = []
    for p, bpm, t in points:
        k = max(j for j, r in enumerate(rows) if r[0] <= p + 1e-6)
        pts.append(dict(bar=k + 1, beat=1 + int(round((p - rows[k][0]) * rows[k][2] / 4.0)), bpm=bpm, time=round(t, 4)))
    times = [round(sec(x), 4) for x in starts]
    off = max((abs(times[i] - at[i]) for i in range(skip + (1 if late else 0), len(bars))), default=0.0)
    return dict(points=pts, meters=out_meters, numbers=numbers, times=times, first_bar=first + 1, off=off)


def _hold(rows, end, want):
    """How far into the lead-in (quarter notes, on a beat) the song's own tempo can last when the lead-in has to take `want`
    quarter notes' time for `end`: about a quarter of it, and never so far that the rest has to race or crawl."""
    if abs(end - want) * 1.0 < 1e-3:
        return 0.0
    best = 0.0
    for k, (q, n, d, _) in enumerate(rows):
        for j in range(n):
            p = q + j * 4.0 / d
            if 0 < p < end - 1e-6 and p < want and 0.5 <= (end - p) / (want - p) <= 2.0 and (not best or p <= end / 4.0 + 1e-6):
                best = p
    return best


def _points(marks, song, fixed):
    """Tempo points through the marks: a new tempo only where the old one would miss the next mark. Each is worked out from
    where the rounded tempos before it have really brought the map. Answers them and the map's quarter -> second."""
    room = 1e-4 if fixed else HUMAN
    pts, t, last = [], 0.0, None
    for (q0, _), (q1, t1) in zip(marks[:-1], marks[1:]):
        if q1 - q0 < 1e-6:
            continue
        near = 60.0 * (q1 - q0) / max(1e-3, t1 - t)
        if fixed and abs(near / song - 1.0) < 5e-4 or not pts and abs(t + 60.0 * (q1 - q0) / song - t1) <= room:
            near = song                                    # its exact number, not one that is a hair away
        if last is None or abs(t + 60.0 * (q1 - q0) / last - t1) > room:
            bpm = round(min(HI, max(LO, near)), 3)
            if bpm != last:
                pts.append((q0, bpm, t))
                last = bpm
        t += 60.0 * (q1 - q0) / last

    def sec(q):
        p = pts[0]
        for x in pts:
            if x[0] <= q + 1e-9:
                p = x
        return p[2] + 60.0 * (q - p[0]) / p[1]
    return pts, sec


def on_bar_one(res):
    """A file that starts exactly on a beat of its own pulse starts on a bar line: bounces, stems and loops are cut there.
    When the bar lines were heard elsewhere without being sure of it, count the bars from 0:00 instead. Answers the map
    (the same object when nothing changes). Only for one meter all through and no free passage: there, one downbeat
    decides all of them."""
    bars = [b for b in (res.get("bars") or []) if b.get("kind") == "bar"]
    beats = [b for b in (res.get("beats") or [])]
    if len(bars) < 2 or len(beats) < 8 or res.get("free") or any(b.get("pinned") for b in beats):
        return res
    num, den = int(bars[0]["num"]), int(bars[0]["den"])
    if any((b["num"], b["den"]) != (num, den) for b in bars):
        return res
    n = int(round(num * 4.0 / den / beat_len(num, den)))
    if n < 2:
        return res
    heard = bars[1:]
    if sum(float(b["sure"]) for b in heard) / len(heard) >= 0.8 and any(b.get("style") != "steady" for b in bars):
        return res                                         # (a grid filled in by the solver says "sure" of its beats, not of its bar lines)
    ts = [float(b["t"]) for b in beats]
    step = (ts[min(8, len(ts) - 1)] - ts[0]) / min(8, len(ts) - 1)
    back = int(round(ts[0] / step))
    if step <= 0.05 or back > 2 * n or abs(ts[0] - back * step) > 0.02:
        return res
    gaps = [b - a for a, b in zip(ts[:-1], ts[1:])]
    if any(not 0.7 * step < g < 1.4 * step for g in gaps):             # a beat is missing or doubled: counting would slip
        return res
    if (int(round((float(bars[0]["start"]) - ts[0]) / step)) + back) % n == 0:
        return res

    qbeat = beat_len(num, den)
    tail = ts[-1] + gaps[-1]
    line = [(k * step if k < back else None) for k in range(back)] + ts + [tail]
    if back:
        line[0] = 0.0
    else:
        line[0] = ts[0]
    marks = {round(b["t"], 4): b for b in beats}
    out_bars, out_beats = [], []
    sure = sorted(float(b["sure"]) for b in heard)[len(heard) // 2]
    for k in range(0, len(line) - 1, n):
        t0, end = line[k], min(k + n, len(line) - 1)
        t1 = line[end]
        played = (end - k) * qbeat
        bpm = float(res["bpm"]) if res.get("steady") else round(min(HI, max(LO, played * 60.0 / max(0.05, t1 - t0))), 2)
        old = min(bars, key=lambda b: abs(float(b["start"]) - t0))
        idx = len(out_bars) + 1
        out_bars.append(dict(old, index=idx, start=round(t0, 4), end=round(t1, 4), num=num, den=den, bpm=bpm, kind="bar",
                             sure=round(min(float(old["sure"]), sure), 3), runner_up=old.get("runner_up")))
        for j in range(k, end):
            b = marks.get(round(line[j], 4))
            if b is not None:
                out_beats.append(dict(b, bar=idx, beat=j - k + 1))
    out = dict(res)
    out["bars"], out["beats"] = out_bars, out_beats
    out["meters"] = [dict(start=out_bars[0]["start"], bar=1, num=num, den=den, sure=out_bars[0]["sure"])]
    out["alternatives"] = []
    out["tempo_curve"] = [dict(t=b["start"], bpm=b["bpm"], resolution=b["resolution"]) for b in out_bars]
    out["confidence"] = dict(res.get("confidence") or {}, unsure_bars=[b["index"] for b in out_bars if b["sure"] < 0.65])
    out["daw_points"] = [dict(t=b["start"], bar=b["index"], beat=1, bpm=b["bpm"], num=num, den=den, ramp=False)
                         for b in (out_bars[:1] if res.get("steady") else out_bars)]
    out["reasons"] = list(res.get("reasons") or []) + ["The file starts exactly on a beat, so bar 1 starts with it."]
    return out


def on_click(res, bpm, beat):
    """A song recorded to a click whose drummer dragged for a few bars: the map follows the drums, and every other part is
    beside the grid there. When another recording of the same song keeps one tempo (`bpm`, as the solver counts it, with a
    beat at `beat` seconds) and at least half of these beats sit on it, that is the song's grid. Answers the map laid on
    it, or the same object."""
    bars = [b for b in (res.get("bars") or []) if b.get("kind") == "bar"]
    beats = list(res.get("beats") or [])
    own = float(res.get("bpm") or 0.0)
    if res.get("steady") or res.get("free") or len(beats) < 16 or not bars or own <= 0 or not bpm or bpm <= 0:
        return res
    num, den = int(bars[0]["num"]), int(bars[0]["den"])
    bpm = min((bpm * f for f in (1.0, 2.0, 0.5, 1.5, 2.0 / 3.0)), key=lambda v: abs(math.log(v / own)))
    if abs(bpm / own - 1.0) > 0.01 or any((b["num"], b["den"]) != (num, den) for b in bars) or any(b.get("pinned") for b in beats):
        return res
    step = 60.0 / bpm
    ts = [float(b["t"]) for b in beats]
    off = [t - i * step for i, t in enumerate(ts)]         # no beat is missing or doubled: beat i is beat i of the click
    if any(not 0.7 * step < b - a < 1.4 * step for a, b in zip(ts, ts[1:])):
        return res
    near = max(([x for x in off if abs(x - o) <= ON_CLICK] for o in off), key=len)
    if len(near) < 0.5 * len(off) or max(abs(o - near[0]) for o in off) > 0.45 * step:
        return res
    zero = sorted(near)[len(near) // 2]
    apart = (zero - beat) % (step / 2)                      # the other part may have been counted on the "and"
    if min(apart, step / 2 - apart) > ON_CLICK + 0.005:
        return res
    at = lambda k: round(max(0.0, zero + k * step), 4)
    laid = lambda t: at(int(round((float(t) - zero) / step)))              # (a bar line can lie where no beat was heard)
    out = dict(res, bpm=round(bpm, 2), bpm_lo=round(bpm, 2), bpm_hi=round(bpm, 2), wander_pct=0.0, steady=True, resolution="steady")
    out["beats"] = [dict(b, t=at(i)) for i, b in enumerate(beats)]
    out["bars"] = [dict(b, start=laid(b["start"]), end=laid(b["end"]), bpm=round(bpm, 2), resolution="steady") for b in res["bars"]]
    one = next(b["start"] for b in out["bars"] if b.get("kind") == "bar")
    out["meters"] = [dict(m, start=one) for m in (res.get("meters") or [])[:1]]
    out["alternatives"] = []
    out["tempo_curve"] = [dict(t=b["start"], bpm=b["bpm"], resolution="steady") for b in out["bars"]]
    out["daw_points"] = [dict(d, t=one, bpm=round(bpm, 2)) for d in (res.get("daw_points") or [])[:1]]
    out["reasons"] = [f"The other parts of the song keep one tempo, {bpm:.2f} BPM; the drums leave it for a few bars and come back.",
                      f"Meter: {num}/{den}."]
    return out
