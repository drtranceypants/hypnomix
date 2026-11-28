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
            if t is None or v is None or t < 0:
                continue
            pts.append((t, v))
            total += 1
            if total > MAX_POINTS:
                raise ValueError(f"a MIDI clip holds more than {MAX_POINTS} per-note points, so it is not read")
        if pts and nid is not None:
            out.setdefault(nid, {})[kind] = sorted(pts)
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


def _line(kind, pts, on, off):
    """Points [(beats after the note-on, value)] -> [(tick, value)] from the note-on up to its end: the value at the
    note-on first (the first point's, if the list starts later), then the line between points sampled every STEP
    ticks, values that repeat left out."""
    tk = [(on + int(round(t * TICKS)), v) for t, v in pts]
    out = [(on, _value(kind, tk[0][1]))]
    for (t0, v0), (t1, v1) in zip(tk, tk[1:]):
        if t0 >= off:
            break
        t = t0 + STEP
        while t < min(t1, off):
            out.append((t, _value(kind, v0 + (v1 - v0) * (t - t0) / (t1 - t0))))
            t += STEP
        if t1 < off:
            out.append((t1, _value(kind, v1)))
    slim = [out[0]]
    for t, v in out[1:]:
        if v != slim[-1][1] and t > on:
            slim.append((t, v))
    return slim


def events(notes, expr):
    """notes [(beat, length, key, velocity, note id)] and clip_expression's dict -> ([(tick, bytes)] in file order,
    facts). One member channel per note. When more than 15 notes sound at once the note takes the channel whose note
    ends soonest and shares its values: facts["shared"] counts those."""
    free_at = {ch: -1 for ch in MEMBERS}            # the tick each channel's last note ended
    ev, shared, with_expr = [], 0, 0
    for b, d, key, vel, nid in sorted(notes, key=lambda n: (n[0], n[2])):
        on = int(round(b * TICKS))
        off = max(on + 1, int(round((b + max(d, 1e-3)) * TICKS)))
        idle = [ch for ch in MEMBERS if free_at[ch] <= on]
        if idle:
            ch = min(idle, key=lambda c: (free_at[c], c))
        else:
            ch = min(MEMBERS, key=lambda c: (free_at[c], c))
            shared += 1
        free_at[ch] = max(free_at[ch], off)
        mine = expr.get(nid, {})
        with_expr += bool(mine)
        for kind in (BEND, SLIDE, PRESSURE):
            pts = _line(kind, mine[kind], on, off) if mine.get(kind) else [(on, _value(kind, NEUTRAL[kind]))]
            ev.append((on, 2, _msg(kind, ch, pts[0][1])))
            ev += [(t, 4, _msg(kind, ch, v)) for t, v in pts[1:]]
            ev.append((off, 1, _msg(kind, ch, _value(kind, NEUTRAL[kind]))))
        ev.append((on, 3, bytes((0x90 | ch, key & 0x7F, max(1, min(127, int(round(vel))))))))
        ev.append((off, 0, bytes((0x80 | ch, key & 0x7F, 64))))
    ev.sort(key=lambda x: (x[0], x[1]))             # at one tick: note-off, back to neutral, starting values, note-on
    return [(t, m) for t, _, m in ev], dict(shared=shared, with_expression=with_expr, notes=len(notes))


def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(out)


def smf(ev, length_beats):
    data, last = b"", 0
    for t, m in ev:
        data += _vlq(t - last) + m
        last = t
    end = max(last, int(round(length_beats * TICKS)))
    data += _vlq(end - last) + b"\xff\x2f\x00"
    return b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big") + (1).to_bytes(2, "big") + \
        TICKS.to_bytes(2, "big") + b"MTrk" + len(data).to_bytes(4, "big") + data
