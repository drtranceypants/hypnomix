"""Write new tracks, MIDI items and audio items into a REAPER project (.rpp), as new lines only.

Used by `land` (hypnomix/create/land.py). Nothing here changes a line that is already in the project: new TRACK chunks
are added after the last track, so the file with those lines taken out is the original, byte for byte.

    t = Tempo.from_root(root)                    the project's tempo: the TEMPO line and the TEMPOENVEX points
    t.qn(sec) / t.sec(qn)                        seconds <-> quarter notes through that map
    mid = midi_item(...)  aud = audio_item(...)  the ITEM lines of one item
    tr = track_lines(name, items, ...)           a TRACK chunk's lines, switched off (muted) by default
    insert_tracks(root, [lines...])              parse them and add them after the last track; returns the new chunks
    read_midi_source(chunk)                      the notes of a <SOURCE MIDI chunk back as [(start_qn, end_qn, pitch, vel, chan)]

A NEW PROJECT, with no original to put tracks in (land with a lead sheet and no song): the same item and track writers, plus
    tempo_steps(tm.tempo_events(end_beat), end_beat)   the tempo as held points (seconds, bpm, 1) on the project's own clock
    new_project_lines(num, den, points, markers, blocks)   header, TEMPO (and a TEMPOENVEX when the tempo moves), MARKER lines
                                                 for the sections, then the TRACK blocks
The envelope's points always count: REAPER plays them whatever its ACT line says (read back from REAPER 7.86), so there is no
"bypassed" rule anywhere here.

THE MIDI SOURCE CHUNK, as REAPER 7 writes it
    <SOURCE MIDI
      HASDATA 1 960 QN            1 = it holds data, 960 ticks per quarter note, time counted in quarter notes (so the
                                  notes follow the project's tempo map; the time base is not seconds)
      CCINTERP 32
      POOLEDEVTS {GUID}
      E 0 90 3c 60                one event per line: ticks since the PREVIOUS event, the status byte, then two data
      E 480 80 3c 00              bytes, all in hex. 90 = note on, channel 1; 80 = note off; the drum channel is 99 / 89
      E 480 b0 7b 00              the last event, all notes off: it marks where the source ends
      CCINTERP 32
      CHASE_CC_TAKEOFFS 1
      GUID {GUID}
      IGNTEMPO 0 100 4 4          0 = follow the project's tempo; then the tempo and time signature it was made at
    >
The ITEM's LENGTH is in seconds. It is worked out through the tempo map from the end event, so the item ends exactly
where its notes' source ends. LOOP is 0, so the item plays once. Note-offs sort before note-ons at one tick; a note is at
least one tick long; a note that would run into the next note of its pitch is cut where that note starts.

Every GUID is derived from what the item holds, so the same input gives the same bytes.
"""
import uuid

from hypnomix.project import rpp

TICKS = 960
NS = uuid.UUID("5d0f3c1e-8a7b-4b53-9d4a-2f6e1c7a9b11")
INDENT = "  "


def det_guid(*parts):
    """A GUID the way REAPER writes it ({UPPER-CASE}), made from `parts`: the same parts give the same GUID."""
    key = "|".join(str(p) for p in parts)
    return "{" + str(uuid.uuid5(NS, key)).upper() + "}"


# ---------------------------------------------------------------- the project's tempo
class Tempo:
    """The project's tempo as REAPER keeps it: a `TEMPO bpm num den` line and, when the tempo moves, the points of
    `<TEMPOENVEX` (`PT seconds bpm shape ...`). Shape 1 holds the tempo until the next point; any other shape moves
    in a straight line in time. `qn(sec)` counts quarter notes from 0 s; `sec(qn)` is its inverse.
    `.ramps` is True when a straight-line change is present. Both rules were read back from REAPER 7.86: a project with
    two points (90 BPM at 0 s, 110 BPM at 19.264 s) gave the same quarter-note positions as qn() to nine decimals.
    The envelope's `ACT` line does NOT switch the tempo points off: the same project with `ACT 0 -1` read back the
    same ramp in REAPER, so the points always count here (`.bypassed` is kept for callers and is always False)."""

    def __init__(self, bpm=120.0, num=4, den=4, points=None, bypassed=False, ignored_points=0):
        self.bpm, self.num, self.den = float(bpm), int(num), int(den)
        self.bypassed, self.ignored_points = bool(bypassed), int(ignored_points)
        pts = sorted((float(t), float(b), int(s)) for t, b, s in (points or []))
        if pts and pts[0][0] > 1e-9:                      # time 0 is quarter note 0: the first tempo holds back to it
            pts.insert(0, (0.0, pts[0][1], 1))
        self.points = pts
        self.ramps = any(s != 1 and b != pts[k + 1][1] for k, (_, b, s) in enumerate(pts[:-1]))

    @classmethod
    def from_root(cls, root):
        ln = root.line("TEMPO")
        bpm = float(ln.tokens[1]) if ln is not None and len(ln.tokens) > 1 else 120.0
        num = int(float(ln.tokens[2])) if ln is not None and len(ln.tokens) > 2 else 4
        den = int(float(ln.tokens[3])) if ln is not None and len(ln.tokens) > 3 else 4
        pts = []
        env = root.chunk("TEMPOENVEX")
        if env is not None:
            for p in env.lines("PT"):
                t = p.tokens
                if len(t) >= 3:
                    pts.append((float(t[1]), float(t[2]), int(float(t[3])) if len(t) > 3 else 0))
        return cls(bpm, num, den, pts)

    @property
    def constant(self):
        return len({b for _, b, _ in self.points} | {self.bpm}) == 1 if self.points else True

    def _qn_at(self, i):
        """Quarter notes at point i: every segment before it, a straight-line one counted at its average tempo."""
        total = 0.0
        pts = self.points
        for k in range(i):
            t, b, s = pts[k]
            t1, b1, _ = pts[k + 1]
            total += (b if s == 1 else 0.5 * (b + b1)) * (t1 - t) / 60.0
        return total

    def qn(self, sec):
        """Quarter notes at `sec` seconds (before the first point its tempo holds; after the last point the last holds)."""
        sec = float(sec)
        pts = self.points
        if not pts:
            return sec * self.bpm / 60.0
        if sec <= pts[0][0]:
            return (sec - pts[0][0]) * pts[0][1] / 60.0
        i = max(k for k in range(len(pts)) if pts[k][0] <= sec)
        t, b, s = pts[i]
        dt = sec - t
        if i + 1 < len(pts) and s != 1 and pts[i + 1][0] > t:     # a straight-line change to the next point
            span = pts[i + 1][0] - t
            q = (b * dt + 0.5 * (pts[i + 1][1] - b) * dt * dt / span) / 60.0
        else:
            q = b * dt / 60.0
        return self._qn_at(i) + q

    def sec(self, qn):
        """Seconds at `qn` quarter notes: the inverse of qn(), found by bisection (exact to well under a microsecond)."""
        qn = float(qn)
        if not self.points:
            return qn * 60.0 / self.bpm
        t0 = self.points[0][0]
        lo = t0 - 600.0 if qn < 0 else t0
        hi = max(self.points[-1][0], t0) + qn * 60.0 / max(1.0, min(b for _, b, _ in self.points)) + 600.0
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            if self.qn(mid) < qn:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def describe(self):
        if not self.points or self.constant:
            return f"{self.bpm if not self.points else self.points[0][1]:g} BPM"
        lo, hi = min(b for _, b, _ in self.points), max(b for _, b, _ in self.points)
        return f"a tempo map of {len(self.points)} points, {lo:g} to {hi:g} BPM"


# ---------------------------------------------------------------- MIDI events
def _tick(qn_rel):
    return int(round(float(qn_rel) * TICKS))


def note_events(notes, end_qn):
    """Notes [(start_qn, end_qn, pitch, vel, chan)] relative to the item's start -> (events, end_tick).
    events: [(tick, status, data1, data2)] in file order, the end marker (all notes off) last. Nothing is moved off the
    tick the note falls on; a note is at least one tick; same pitch and channel never overlap; a note that starts
    at or after the end is dropped and one that runs past it is cut at the end."""
    end_tick = max(1, _tick(end_qn))
    recs = []
    for s, e, pitch, vel, chan in notes:
        on = max(0, _tick(s))
        if on >= end_tick:
            continue
        off = min(end_tick, max(on + 1, _tick(e)))
        recs.append([on, off, min(127, max(0, int(pitch))), min(127, max(1, int(vel))), int(chan) & 15])
    recs.sort(key=lambda r: (r[2], r[4], r[0]))                  # per pitch and channel, by start
    last = {}
    for r in recs:
        key = (r[2], r[4])
        prev = last.get(key)
        if prev is not None and prev[1] > r[0]:
            prev[1] = max(prev[0] + 1, r[0])
            if prev[1] > r[0]:                                       # two notes on one tick: keep the later, drop the earlier
                prev[1] = prev[0]
        last[key] = r
    recs = [r for r in recs if r[1] > r[0]]
    ev = []
    for on, off, pitch, vel, chan in recs:
        ev.append((off, 0, 0x80 | chan, pitch, 0))
        ev.append((on, 1, 0x90 | chan, pitch, vel))
    ev.sort(key=lambda e: (e[0], e[1], e[3]))
    out = [(t, st, d1, d2) for t, _, st, d1, d2 in ev]
    out.append((end_tick, 0xB0, 0x7B, 0))
    return out, end_tick


def source_lines(events, end_tick, tempo, guid_pool, guid_src, level):
    """The <SOURCE MIDI chunk as text lines at indent `level` (a string)."""
    L = [f"{level}<SOURCE MIDI", f"{level}{INDENT}HASDATA 1 {TICKS} QN", f"{level}{INDENT}CCINTERP 32",
         f"{level}{INDENT}POOLEDEVTS {guid_pool}"]
    prev = 0
    for t, st, d1, d2 in events:
        L.append(f"{level}{INDENT}E {t - prev} {st:02x} {d1:02x} {d2:02x}")
        prev = t
    L += [f"{level}{INDENT}CCINTERP 32", f"{level}{INDENT}CHASE_CC_TAKEOFFS 1", f"{level}{INDENT}GUID {guid_src}",
          f"{level}{INDENT}IGNTEMPO 0 {tempo.bpm:g} {tempo.num} {tempo.den}", f"{level}>"]
    return L


def read_midi_source(chunk):
    """The notes in a parsed <SOURCE MIDI chunk: ([(start_qn, end_qn, pitch, vel, chan)], end_qn, ticks per quarter note).
    Reads `E` and `e` (selected) lines of note on and off events; the last all-notes-off event gives the end."""
    ppq = TICKS
    hd = chunk.line("HASDATA")
    if hd is not None and len(hd.tokens) > 2:
        ppq = int(float(hd.tokens[2]))
    t = 0
    open_ = {}
    out = []
    end = 0
    for ln in chunk.children:
        if not isinstance(ln, rpp.Line) or ln.key not in ("E", "e") or len(ln.tokens) < 5:
            continue
        t += int(ln.tokens[1])
        st = int(ln.tokens[2], 16)
        d1, d2 = int(ln.tokens[3], 16), int(ln.tokens[4], 16)
        kind, ch = st & 0xF0, st & 0x0F
        end = t
        if kind == 0x90 and d2 > 0:
            open_.setdefault((d1, ch), []).append((t, d2))
        elif kind == 0x80 or (kind == 0x90 and d2 == 0):
            q = open_.get((d1, ch))
            if q:
                on, vel = q.pop(0)
                out.append((on / ppq, t / ppq, d1, vel, ch))
    out.sort(key=lambda n: (n[0], n[2]))
    return out, end / ppq, ppq


# ---------------------------------------------------------------- items and tracks (as text lines)
def _f(v):
    s = f"{float(v):.10f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


def _q(text):
    text = str(text)
    for q in "\"'`":
        if q not in text:
            return f"{q}{text}{q}"
    return '"' + text.replace('"', "'") + '"'


def _item_head(level, position, length, name, key, iid):
    i = level + INDENT
    return [f"{level}<ITEM", f"{i}POSITION {_f(position)}", f"{i}SNAPOFFS 0", f"{i}LENGTH {_f(length)}", f"{i}LOOP 0",
            f"{i}ALLTAKES 0", f"{i}FADEIN 1 0 0 1 0 0 0", f"{i}FADEOUT 1 0 0 1 0 0 0", f"{i}MUTE 0 0", f"{i}SEL 0",
            f"{i}IGUID {det_guid(key, 'item')}", f"{i}IID {iid}", f"{i}NAME {_q(name)}", f"{i}VOLPAN 1 0 1 -1",
            f"{i}SOFFS 0", f"{i}PLAYRATE 1 1 0 -1 0 0.0025", f"{i}CHANMODE 0", f"{i}GUID {det_guid(key, 'take')}"]


def midi_item(level, position, notes, end_qn, tempo, name, key, iid, qn_at_start=None):
    """The lines of one MIDI item. `notes` [(start_qn, end_qn, pitch, vel, chan)] are relative to the item's start and
    `end_qn` is where the item ends (both in quarter notes from its start). `position` is its start in seconds.
    Returns (lines, info) with info {length, end_tick, notes, events}."""
    ev, end_tick = note_events(notes, end_qn)
    q0 = tempo.qn(position) if qn_at_start is None else qn_at_start
    length = tempo.sec(q0 + end_tick / float(TICKS)) - position
    lines = _item_head(level, position, length, name, key, iid)
    lines += source_lines(ev, end_tick, tempo, det_guid(key, "pool"), det_guid(key, "source"), level + INDENT)
    lines.append(f"{level}>")
    return lines, {"length": length, "end_tick": end_tick, "notes": sum(1 for e in ev if e[1] & 0xF0 == 0x90 and e[3] > 0),
                   "events": len(ev)}


def audio_item(level, position, length, name, file, key, iid, soffs=0.0, kind="WAVE"):
    """The lines of one audio item playing `file` (a path as it should be written in the project). `kind` is REAPER's
    source type: WAVE (also AIFF), FLAC, MP3 or VORBIS."""
    lines = _item_head(level, position, length, name, key, iid)
    lines[lines.index(next(l for l in lines if l.strip().startswith("SOFFS")))] = f"{level}{INDENT}SOFFS {_f(soffs)}"
    lines += [f"{level}{INDENT}<SOURCE {kind}", f"{level}{INDENT}{INDENT}FILE {_q(file)}", f"{level}{INDENT}>", f"{level}>"]
    return lines


def track_lines(level, name, items, key, muted=True):
    """The lines of one new TRACK chunk: named, switched off (muted) unless muted=False, to the master, no plug-ins."""
    i = level + INDENT
    g = det_guid(key, "track")
    L = [f"{level}<TRACK {g}", f"{i}NAME {_q(name)}", f"{i}VOLPAN 1 0 -1 -1 1", f"{i}MUTESOLO {1 if muted else 0} 0 0",
         f"{i}IPHASE 0", f"{i}ISBUS 0 0", f"{i}BUSCOMP 0 0 0 0 0", f"{i}SHOWINMIX 1 0.6667 0.5 1 0.5 0 0 0",
         f"{i}SEL 0", f"{i}NCHAN 2", f"{i}FX 1", f"{i}TRACKID {g}", f"{i}MAINSEND 1 0"]
    for it in items:
        L += it
    L.append(f"{level}>")
    return L


def next_iid(root):
    top = 0
    for it in root.walk("ITEM"):
        v = it.get("IID", cast=int, default=0)
        top = max(top, v)
    return top + 1


def track_level(root):
    """The indent REAPER used for TRACK chunks in this project."""
    tr = root.chunks("TRACK")
    return tr[0].indent if tr else INDENT


def insert_tracks(root, blocks):
    """Parse each block (the lines of one TRACK chunk) and add it after the last track. Returns the new chunks. Nothing
    already in the project is touched."""
    at = None
    for k, c in enumerate(root.children):
        if isinstance(c, rpp.Chunk) and c.name == "TRACK":
            at = k + 1
    if at is None:
        at = len(root.children)
    made = []
    for n, lines in enumerate(blocks):
        ch = rpp.parse("<X\n" + "\n".join(lines) + "\n>").children[0]
        ch.parent = root
        root.children.insert(at + n, ch)
        made.append(ch)
    return made


# ---------------------------------------------------------------- a NEW project (no original to put the tracks in)
HEADER = '<REAPER_PROJECT 0.1 "7.27/macOS-arm64" 1764000000'        # the header the demo and the test projects use; REAPER writes its own on save


def tempo_steps(events, end_beat):
    """Tempo steps [(beat, bpm)] (TimeMap.tempo_events) -> [(seconds, bpm, 1)]: the project's own clock, counted from 0 s at beat 0,
    each tempo held until the next point. A step's seconds are worked out from the steps before it, so the project's quarter-note
    count and its seconds agree exactly (Tempo.qn / Tempo.sec), whatever the sheet's own map does between its points."""
    pts, t = [], 0.0
    ev = sorted((float(b), float(v)) for b, v in events)
    for k, (b, v) in enumerate(ev):
        pts.append((t, v, 1))
        nxt = ev[k + 1][0] if k + 1 < len(ev) else float(end_beat)
        t += max(nxt - b, 0.0) * 60.0 / v
    return pts


def marker_line(level, index, seconds, name, key):
    """One ruler marker (not a region): REAPER's MARKER line, index, seconds, name, 0 (a marker), 0 (default colour), 1, R (ruler), GUID, 0."""
    return f"{level}MARKER {int(index)} {_f(seconds)} {_q(name)} 0 0 1 R {det_guid(key, 'marker', index)} 0"


def new_project_lines(num, den, points, markers, blocks, sample_rate=44100):
    """The whole text of a new project: header, tempo (a TEMPO line, and a tempo envelope when the tempo moves), markers [(seconds,
    name, key)] and the TRACK blocks (the lines of each, from track_lines at level INDENT). Returns the lines."""
    bpm = points[0][1] if points else 120.0
    L = [HEADER, f"{INDENT}RIPPLE 0", f"{INDENT}TEMPO {_f(bpm)} {int(num)} {int(den)}", f"{INDENT}PLAYRATE 1 0 0.25 4",
         f"{INDENT}SAMPLERATE {int(sample_rate)} 0 0", f'{INDENT}RECORD_PATH "" ""']
    if points and len({b for _, b, _ in points}) > 1:
        L += [f"{INDENT}<TEMPOENVEX", f"{INDENT}{INDENT}ACT 1 -1"]
        L += [f"{INDENT}{INDENT}PT {_f(t)} {_f(b)} {int(s)}" for t, b, s in points]
        L.append(f"{INDENT}>")
    for i, (sec, name, key) in enumerate(markers, 1):
        L.append(marker_line(INDENT, i, sec, name, key))
    for b in blocks:
        L += b
    L.append(">")
    return L
