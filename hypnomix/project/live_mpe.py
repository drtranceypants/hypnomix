"""Per-note expression in a Live set's MIDI clip -> MPE in a standard MIDI file.

A Live clip keeps each note's pressure, slide and pitch bend as lists of points on the note itself, with no MIDI
channel. A MIDI file has no such thing: MPE gives every sounding note a channel of its own instead. So each note is
given a member channel of the lower zone (2 to 16; the one that has been free longest), and its points become channel
pressure, CC 74 and pitch bend on that channel:

    CC="-1"   pressure, 0 to 127
    CC="74"   slide, 0 to 127
    CC="-2"   pitch bend, -8192 to 8191 over 48 semitones each way (the MPE default range)

Live draws a line between two points, so the line is sampled every STEP ticks and each value then holds (the session
stores them as Discrete). The curve shape between two points is not read: a curved segment plays as a straight line.
Read from a set saved by Live 12.4 for pressure and slide; the pitch bend scale follows the format as documented by
others and has only been checked with a made-up clip.
"""
import math

TICKS = 1920                     # ticks per beat, as the session's MIDI files use
STEP = 48                        # a point every 1/40 beat along a moving line (12.5 ms at 120 BPM)
MEMBERS = tuple(range(1, 16))    # the lower zone's member channels, 0-based
BEND_RANGE = 48
PRESSURE, SLIDE, BEND = "-1", "74", "-2"
NEUTRAL = {PRESSURE: 0, SLIDE: 64, BEND: 0}
MAX_POINTS = 2000000
MAX_OFFSET = 1e6                 # beats after its note-on: a point later than this is damage, and is left out
LIMITS = {PRESSURE: (0.0, 127.0), SLIDE: (0.0, 127.0), BEND: (-8192.0, 8191.0)}
MAX_SAMPLES = 2000000            # values one clip's lines may be sampled into
SEG_MAX = 4096                   # samples along one line between two points; a longer line is sampled more widely
MAX_DELTA = 0x0FFFFFFF           # the longest time between two events a MIDI file can hold (four bytes)


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def clip_expression(c):
    """A MidiClip element -> {note id: {kind: [(beats after the note starts, value)]}}; kinds "-1", "74", "-2".
    Other controller numbers are counted under "other" and left out."""
    out, other, total = {}, 0, 0
    for lst in c.findall("./Notes/PerNoteEventStore/EventLists/PerNoteEventList"):
        kind, nid = lst.get("CC"), lst.get("NoteId")
        if kind not in NEUTRAL:
            other += 1
            continue
        pts = []
        for e in lst.findall("./Events/PerNoteEvent"):
            t, v = _f(e.get("TimeOffset")), _f(e.get("Value"))
            if t is None or v is None or t < 0 or t > MAX_OFFSET:
                continue
            pts.append((t, max(LIMITS[kind][0], min(LIMITS[kind][1], v))))
            total += 1
            if total > MAX_POINTS:
                raise ValueError(f"a MIDI clip holds more than {MAX_POINTS} per-note points, so it is not read")
        if pts and nid is not None:
            out.setdefault(nid, {})[kind] = sorted(pts, key=lambda q: q[0])     # two points at one time keep their order
    return out, other


def _value(kind, v):
    if kind == BEND:
        return max(0, min(16383, 8192 + int(round(v))))
    return max(0, min(127, int(round(v))))


def _msg(kind, ch, val):
    if kind == BEND:
        return bytes((0xE0 | ch, val & 0x7F, val >> 7))
    if kind == PRESSURE:
        return bytes((0xD0 | ch, val))
    return bytes((0xB0 | ch, 74, val))


def _line(kind, pts, on, off, budget=None):
    """Points [(beats after the note-on, value)] -> [(tick, value)] from the note-on up to its end: the value at the
    note-on first (the first point's, if the list starts later; the last one's, when several sit on the note-on),
    then the line between points sampled every STEP ticks (more widely along a line longer than SEG_MAX samples),
    values that repeat left out. `budget` is a one-item list of the samples still allowed: past it, ValueError."""
    tk = [(on + int(round(t * TICKS)), v) for t, v in pts]
    out = [(on, _value(kind, tk[0][1]))]

    def put(t, val):
        if t <= on or t == out[-1][0]:                  # the same moment: the later value is the one that stays
            out[-1] = (out[-1][0], val)
            if len(out) > 1 and out[-2][1] == val:
                out.pop()
        elif val != out[-1][1]:
            out.append((t, val))

    def spend(n):
        if budget is not None:
            budget[0] -= n
            if budget[0] < 0:
                raise ValueError(f"its per-note lines come to more than {MAX_SAMPLES:,} values")

    for (t0, v0), (t1, v1) in zip(tk, tk[1:]):
        if t0 >= off:
            break
        end = min(t1, off)
        a, b = _value(kind, v0), _value(kind, v1)
        if a != b and end - t0 > STEP:                  # a line that holds one value needs no samples
            step = STEP if (end - t0) // STEP <= SEG_MAX else -(-(end - t0) // SEG_MAX)
            spend((end - t0) // step)
            t = t0 + step
            while t < end:
                put(t, _value(kind, v0 + (v1 - v0) * (t - t0) / (t1 - t0)))
                t += step
        if t1 < off:
            spend(1)
            put(t1, b)
    return out


def _crowded(spans):
    """More notes sounding at one moment than there are member channels? A note that ends where another starts
    is not sounding with it."""
    marks = sorted([(on, 1) for on, _ in spans] + [(off, -1) for _, off in spans])
    n = peak = 0
    for _, d in marks:
        n += d
        peak = max(peak, n)
    return peak > len(MEMBERS)


def _outlived(placed):
    """The notes whose channel still has another note sounding when they end (a shared channel): their values must
    not go back to neutral there, or the note still held would lose its own."""
    import bisect
    by_ch, out = {}, set()
    for i, (ch, on, off) in enumerate(placed):
        by_ch.setdefault(ch, []).append((on, off, i))
    for rows in by_ch.values():
        rows.sort()
        ons, top, tops = [r[0] for r in rows], -1, []
        for r in rows:
            top = max(top, r[1])
            tops.append(top)                            # the latest end among the notes that start up to here
        for on, off, i in rows:
            k = bisect.bisect_left(ons, off)            # notes that start before this one ends
            if k and tops[k - 1] > off:
                out.add(i)
    return out


def events(notes, expr):
    """notes [(beat, length, key, velocity, note id)] and clip_expression's dict -> ([(tick, bytes)] in file order,
    facts). One member channel per note. When more than 15 notes sound at once, the notes with no expression of
    their own all go on the last member channel (they only ever need the neutral values: facts["pooled"]), and a
    note that still finds no free channel takes the one whose note ends soonest and shares its values
    (facts["shared"]). On a shared channel the values go back to neutral only when its last note ends."""
    rows = []
    for b, d, key, vel, nid in sorted(notes, key=lambda n: (n[0], n[2])):
        on = int(round(b * TICKS))
        rows.append((on, max(on + 1, int(round((b + max(d, 1e-3)) * TICKS))), key, vel, expr.get(nid, {})))
    pool = MEMBERS[-1] if _crowded([r[:2] for r in rows]) and any(not r[4] for r in rows) else None
    members = [ch for ch in MEMBERS if ch != pool]
    free_at = {ch: -1 for ch in members}            # the tick each channel's last note ended
    placed, shared, pooled, with_expr = [], 0, 0, 0
    for on, off, key, vel, mine in rows:
        if pool is not None and not mine:
            ch = pool
            pooled += 1
        else:
            idle = [c for c in members if free_at[c] <= on]
            if idle:
                ch = min(idle, key=lambda c: (free_at[c], c))
            else:
                ch = min(members, key=lambda c: (free_at[c], c))
                shared += 1
            free_at[ch] = max(free_at[ch], off)
        placed.append((ch, on, off))
        with_expr += bool(mine)
    held, budget, ev = _outlived(placed), [MAX_SAMPLES], []
    for i, ((on, off, key, vel, mine), (ch, _, _)) in enumerate(zip(rows, placed)):
        for kind in (BEND, SLIDE, PRESSURE):
            pts = _line(kind, mine[kind], on, off, budget) if mine.get(kind) else [(on, _value(kind, NEUTRAL[kind]))]
            ev.append((on, 2, _msg(kind, ch, pts[0][1])))
            ev += [(t, 4, _msg(kind, ch, v)) for t, v in pts[1:]]
            if i not in held:
                ev.append((off, 1, _msg(kind, ch, _value(kind, NEUTRAL[kind]))))
        ev.append((on, 3, bytes((0x90 | ch, key & 0x7F, max(1, min(127, int(round(vel))))))))
        ev.append((off, 0, bytes((0x80 | ch, key & 0x7F, 64))))
    ev.sort(key=lambda x: (x[0], x[1]))             # at one tick: note-off, back to neutral, starting values, note-on
    return [(t, m) for t, _, m in ev], dict(shared=shared, pooled=pooled, with_expression=with_expr, notes=len(notes))


def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(out)


def smf(ev, length_beats):
    """The events as a format-0 file. ValueError when a gap is longer than a MIDI file can hold."""
    parts, last = [], 0
    end = max(ev[-1][0] if ev else 0, int(round(length_beats * TICKS)))
    for t, m in list(ev) + [(end, b"\xff\x2f\x00")]:
        if t - last > MAX_DELTA:
            raise ValueError(f"it has a gap of more than {MAX_DELTA // TICKS:,} beats, which a MIDI file cannot hold")
        parts.append(_vlq(t - last) + m)
        last = t
    data = b"".join(parts)
    return b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big") + (1).to_bytes(2, "big") + \
        TICKS.to_bytes(2, "big") + b"MTrk" + len(data).to_bytes(4, "big") + data
