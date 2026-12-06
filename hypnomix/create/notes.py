"""Notes, parts and the beat grid. Music is in BEATS (quarter notes), never in seconds.

    Note(start_beat, length_beat, pitch, vel, chan=0, tag="", grid=None)
        start_beat   where it starts, in beats from the song's beat 0 (bar 1, beat 1 is beat 0.0)
        length_beat  how long it lasts, in beats
        pitch        MIDI note number 0-127 (60 = middle C). For drums, the General MIDI drum map (DRUM_MAP)
        vel          velocity 1-127
        chan         MIDI channel 0-15 (drums are always written on channel 10, index 9, whatever this says)
        tag          a free label a generator can use ("ghost", "fill", "kept")
        grid         the INTENDED position: the grid slot the note was made for, before the feel moved it (None: start_beat
                     is the intended position). Whoever moves a note off its slot for feel (humanise.apply) keeps the slot
                     here, so "which bar is this note in" never depends on a few milliseconds of push
      .end  start_beat + length_beat    .at  the intended position (grid, else start_beat)
      .moved(db=0, dp=0)  a copy shifted in time and pitch (the intended position shifts with it)
      .copy(**changes)    a copy; whatever you leave out is kept, grid included     .to_json() / Note.from_json(d)

    Part(name, role, notes, meta)
        name   what the track is called ("Bass sketch")
        role   "drums", "bass", "pad", "keys", "pluck", "lead", "voice", ... (decides the sketch timbre and channel)
        notes  a list of Note;  meta  a dict (generator name, seed, take, bars, anything JSON-able)
      .is_drum   True for the roles in DRUM_ROLES or meta["drum"]    .span()  (first start, last end)
      .to_json() / Part.from_json(d)       .copy()

THE SLOT GRID. Generators work on an integer grid of 12 slots per beat, converted to float beats only after humanising:
    a quarter = 12 slots, an eighth = 6, a sixteenth = 3, a triplet eighth = 4, a triplet sixteenth = 2.
    slots(beats) -> int slots   to_beats(slots) -> float beats   (exact: no float drift on the grid)
    On a 4/4 bar there are 48 slots; a bar of beats_per_bar beats has 12 * beats_per_bar.

BARS. Bars are numbered from 1 (the way the chart prints them and the way --lock is typed). A BarGrid knows the
length of every bar in beats, so odd meters and a change of meter are exact:
    g = BarGrid(4, n_bars=32)            # constant 4 beats per bar        g = BarGrid([4, 4, 3, 4])   # per bar
    g.start(bar) -> beat where the bar starts      g.length(bar) -> beats in it       g.end -> beat after the last bar
    g.locate(beat) -> (bar, beat_in_bar)            g.beat(bar, beat_in_bar) -> beat   g.n -> number of bars
    g.slot_beat(bar, slot) -> beat of a slot inside a bar (slot 0 = the bar's downbeat)
    g.bars_of(beat0, beat1) -> the bars a span touches
Bars past the end of a list of lengths repeat the last length; before bar 1 they are numbered 0, -1, ...

Helpers (all return new objects; nothing is changed in place unless the name says so)
    transpose(notes, semitones)            clamp_range(notes, lo, hi, fold=True)   (octave-fold, or drop what is outside)
    sort_notes(notes)                      sorted by start, then pitch
    deoverlap(notes, mode)                 "same_pitch": a note ends where the next of its pitch starts (always
                                           needed in a file); "mono": one note at a time (a melody or bass line)
    shift(notes, beats)                    move everything
    bar_of(note, grid)                     the bar a note BELONGS to: the bar of its intended position (note.grid) when it has
                                           one, else the bar it starts in, except that a start shortly before a bar line is that
                                           bar's: a downbeat played a hair early is in its own bar, never in the bar before (the
                                           one rule for locking, charts, lengths and landing). "Shortly" is a stretch of TIME:
                                           FEEL_WINDOW_MS (45 ms) at the bar's own tempo when the grid knows it (sheet.grid does,
                                           BarGrid(..., sec_per_beat=...) too), never under GRID_TOLERANCE (0.06 beat) nor over
                                           MAX_TOLERANCE (0.125 beat); the answer is grid.tolerance(bar)
    beat_in_bar(note, grid)                where it sits in that bar, from 0 (the intended position, so a chart prints 1, 2, 3)
    in_bars(notes, grid, bar0, bar1)       the notes that belong to bars bar0..bar1 (inclusive), by bar_of
    keep_locked_bars(new, old, bars, grid)      the lock: notes of `old` that belong to the locked bars, plus the notes
                                           of `new` that belong elsewhere (notes of `new` held over into a locked
                                           bar are cut at its edge)
    clip_parts(parts, end_beat)            a part never runs past the end of the song: notes starting at or after end_beat are
                                           dropped, longer ones shortened to end there; -> (parts, dropped, shortened)
    last_bar(notes, grid)                  the bar a set of notes ends in: a note ending a hair past a bar line (a few
                                           ms of feel) does not count as being in the next bar
    merge(parts, name, role)               several parts' notes as one part
    notes_hash(parts)                      a stable hash of the notes (for the manifest)
    pitch_name(p) / note_name -> "C#4"     midi_pitch("A3") -> 57
    to_json(parts) / from_json(data)       parts <-> a JSON-able list

Nothing here quantises: a Note keeps whatever float start it was given.
"""
import hashlib
import json
import math

SLOTS_PER_BEAT = 12
SIXTEENTH = 3
EIGHTH = 6
TRIPLET_EIGHTH = 4
QUARTER = 12

# General MIDI drum map (the notes the sketch synth knows, and the ones generators should use)
DRUM_MAP = {"kick": 36, "rim": 37, "snare": 38, "clap": 39, "closed_hat": 42, "hat": 42, "open_hat": 46, "pedal_hat": 44,
            "low_tom": 45, "mid_tom": 47, "high_tom": 50, "crash": 49, "ride": 51, "shaker": 70, "cowbell": 56,
            "tambourine": 54}
DRUM_NAMES = {36: "kick", 37: "rim", 38: "snare", 39: "clap", 42: "closed hat", 44: "pedal hat", 45: "low tom",
              46: "open hat", 47: "mid tom", 49: "crash", 50: "high tom", 51: "ride", 54: "tambourine",
              56: "cowbell", 70: "shaker"}
DRUM_ROLES = ("drums", "drum", "percussion", "perc", "kick", "snare", "hat", "hats", "cymbals", "kit")
_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


class Note:
    """One note (see the module docstring). Plain attributes; copy with .moved()."""

    __slots__ = ("start_beat", "length_beat", "pitch", "vel", "chan", "tag", "grid")

    def __init__(self, start_beat, length_beat, pitch, vel, chan=0, tag="", grid=None):
        self.start_beat = float(start_beat)
        self.length_beat = float(length_beat)
        self.pitch = int(pitch)
        self.vel = int(vel)
        self.chan = int(chan)
        self.tag = tag
        self.grid = None if grid is None else float(grid)

    @property
    def end(self):
        return self.start_beat + self.length_beat

    @property
    def at(self):
        """The intended position: the grid slot the note was made for (start_beat when none was kept)."""
        return self.start_beat if self.grid is None else self.grid

    def moved(self, db=0.0, dp=0):
        return Note(self.start_beat + db, self.length_beat, self.pitch + dp, self.vel, self.chan, self.tag,
                    None if self.grid is None else self.grid + db)

    def copy(self, **kw):
        d = dict(start_beat=self.start_beat, length_beat=self.length_beat, pitch=self.pitch, vel=self.vel,
                 chan=self.chan, tag=self.tag, grid=self.grid)
        d.update(kw)
        return Note(**d)

    def to_json(self):
        d = {"start_beat": self.start_beat, "length_beat": self.length_beat, "pitch": self.pitch, "vel": self.vel}
        if self.chan:
            d["chan"] = self.chan
        if self.tag:
            d["tag"] = self.tag
        if self.grid is not None:
            d["grid"] = self.grid
        return d

    @classmethod
    def from_json(cls, d):
        return cls(d["start_beat"], d["length_beat"], d["pitch"], d["vel"], d.get("chan", 0), d.get("tag", ""), d.get("grid"))

    def __eq__(self, o):
        return isinstance(o, Note) and all(getattr(self, k) == getattr(o, k) for k in self.__slots__)

    def __hash__(self):
        return hash(tuple(getattr(self, k) for k in self.__slots__))

    def __repr__(self):
        return (f"Note({self.start_beat:g}, {self.length_beat:g}, {self.pitch}, {self.vel}"
                + (f", chan={self.chan}" if self.chan else "") + (f", tag={self.tag!r}" if self.tag else "")
                + (f", grid={self.grid:g}" if self.grid is not None else "") + ")")


class Part:
    """A named list of notes with a role (see the module docstring)."""

    def __init__(self, name, role, notes=None, meta=None):
        self.name = name
        self.role = role
        self.notes = list(notes or [])
        self.meta = dict(meta or {})

    @property
    def is_drum(self):
        return bool(self.meta.get("drum")) or str(self.role).lower() in DRUM_ROLES

    def span(self):
        """(first start, last end) in beats, or (0.0, 0.0) for an empty part."""
        if not self.notes:
            return (0.0, 0.0)
        return (min(n.start_beat for n in self.notes), max(n.end for n in self.notes))

    def copy(self, notes=None):
        return Part(self.name, self.role, [n.copy() for n in (self.notes if notes is None else notes)], dict(self.meta))

    def to_json(self):
        return {"name": self.name, "role": self.role, "meta": self.meta, "notes": [n.to_json() for n in self.notes]}

    @classmethod
    def from_json(cls, d):
        return cls(d["name"], d.get("role", ""), [Note.from_json(n) for n in d.get("notes", [])], d.get("meta", {}))

    def __repr__(self):
        return f"Part({self.name!r}, {self.role!r}, {len(self.notes)} notes)"


# ---------------------------------------------------------------- the slot grid
def slots(beats):
    """Beats -> the nearest integer slot (12 per beat)."""
    return int(round(float(beats) * SLOTS_PER_BEAT))


def to_beats(slot):
    """Integer slots -> beats, exactly (slot / 12)."""
    return slot / SLOTS_PER_BEAT


# ---------------------------------------------------------------- bars and beats
class BarGrid:
    """Bar lengths in beats and the arithmetic over them. Bars count from 1."""

    def __init__(self, beats_per_bar=4, n_bars=None, sec_per_beat=None):
        if isinstance(beats_per_bar, (int, float)):
            if n_bars is None:
                raise ValueError("BarGrid(4) needs n_bars: how many bars the song has")
            lengths = [float(beats_per_bar)] * int(n_bars)
        else:
            lengths = [float(x) for x in beats_per_bar]
            if n_bars is not None:
                lengths = (lengths + [lengths[-1]] * int(n_bars))[:int(n_bars)] if lengths else []
        if not lengths:
            raise ValueError("a BarGrid needs at least one bar")
        if min(lengths) <= 0:
            raise ValueError("every bar needs a length above 0 beats")
        self.lengths = lengths
        self._starts = [0.0]
        for x in lengths:
            self._starts.append(self._starts[-1] + x)
        self.set_tempo(sec_per_beat)

    def set_tempo(self, sec_per_beat):
        """Tell the grid how long a beat lasts (seconds: one number, or one per bar) so that `tolerance` can be a stretch of TIME.
        None forgets it. Returns the grid."""
        if sec_per_beat is None:
            self._spb = None
        elif isinstance(sec_per_beat, (int, float)):
            self._spb = [float(sec_per_beat)]
        else:
            self._spb = [float(x) for x in sec_per_beat] or None
        return self

    def follow_tempo(self, timemap):
        """Take each bar's beat length in seconds from a TimeMap (hypnomix.create.timemap), for `tolerance`. Returns the grid."""
        import numpy as np
        a = np.asarray(self._starts[:-1], float)
        z = np.asarray(self._starts[1:], float)
        self._spb = [float(x) for x in (np.asarray(timemap.sec(z), float) - np.asarray(timemap.sec(a), float)) / (z - a)]
        return self

    def tolerance(self, bar):
        """How far (in beats) BEFORE bar `bar`'s line a note with no intended position still counts as that bar's: the
        larger of GRID_TOLERANCE and FEEL_WINDOW_MS at the bar's own tempo, never more than MAX_TOLERANCE. A grid that does not
        know its tempo gives GRID_TOLERANCE."""
        if not self._spb:
            return GRID_TOLERANCE
        i = bar - 1
        spb = self._spb[0] if i < 0 else self._spb[-1] if i >= len(self._spb) else self._spb[i]
        if not spb > 0:
            return GRID_TOLERANCE
        return min(max(GRID_TOLERANCE, FEEL_WINDOW_MS / 1000.0 / spb), MAX_TOLERANCE)

    @property
    def n(self):
        return len(self.lengths)

    @property
    def end(self):
        return self._starts[-1]

    def length(self, bar):
        i = bar - 1
        return self.lengths[0] if i < 0 else self.lengths[-1] if i >= self.n else self.lengths[i]

    def start(self, bar):
        i = bar - 1
        if 0 <= i <= self.n:
            return self._starts[i]
        if i < 0:
            return self._starts[0] + i * self.lengths[0]
        return self._starts[-1] + (i - self.n) * self.lengths[-1]

    def beat(self, bar, beat_in_bar=0.0):
        return self.start(bar) + beat_in_bar

    def slot_beat(self, bar, slot):
        return self.start(bar) + slot / SLOTS_PER_BEAT

    def locate(self, beat):
        """(bar, beat_in_bar) of a beat; bar 1 starts at beat 0."""
        if beat < 0:
            k = int(math.ceil(-beat / self.lengths[0]))
            return (1 - k, beat + k * self.lengths[0])
        if beat >= self._starts[-1]:
            k = int((beat - self._starts[-1]) // self.lengths[-1])
            return (self.n + 1 + k, beat - self._starts[-1] - k * self.lengths[-1])
        lo, hi = 0, self.n - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._starts[mid] <= beat:
                lo = mid
            else:
                hi = mid - 1
        return (lo + 1, beat - self._starts[lo])

    def bars_of(self, beat0, beat1):
        """The bar numbers a span [beat0, beat1) touches."""
        a = self.locate(beat0)[0]
        b = self.locate(max(beat0, beat1 - 1e-9))[0]
        return list(range(a, b + 1))

    def slot_of(self, beat):
        """(bar, slot_in_bar) of the nearest slot."""
        bar, bib = self.locate(beat)
        return bar, slots(bib)


# ---------------------------------------------------------------- note helpers
def transpose(notes, semitones):
    return [n.moved(0.0, int(semitones)) for n in notes]


def clamp_range(notes, lo, hi, fold=True):
    """Keep pitches inside lo..hi: octave-fold what is outside (fold=True) or drop it. Needs hi - lo >= 11 to fold."""
    out = []
    for n in notes:
        p = n.pitch
        if p < lo or p > hi:
            if not fold or hi - lo < 11:
                continue
            while p < lo:
                p += 12
            while p > hi:
                p -= 12
        out.append(n.copy(pitch=p))
    return out


def sort_notes(notes):
    return sorted(notes, key=lambda n: (n.start_beat, n.pitch, n.length_beat))


def shift(notes, beats):
    return [n.moved(beats, 0) for n in notes]


def deoverlap(notes, mode="same_pitch", min_len=1.0 / 480):
    """Remove overlaps by shortening the earlier note.
    mode "same_pitch": a note ends where the next note of the same pitch (and channel) starts, so a file never has a
                       note-off that kills a later note. "mono": only one note at a time (a melody or a bass line).
    A note is never made shorter than `min_len` beats (one tick at 480 ppq); one that would be is dropped."""
    notes = sort_notes([n.copy() for n in notes])
    out = []
    if mode == "mono":
        for i, n in enumerate(notes):
            nxt = next((m.start_beat for m in notes[i + 1:] if m.start_beat > n.start_beat + 1e-9), None)
            if nxt is not None and n.end > nxt:
                n.length_beat = nxt - n.start_beat
            if n.length_beat >= min_len:
                out.append(n)
        return out
    if mode != "same_pitch":
        raise ValueError(f"deoverlap mode {mode!r}: use 'same_pitch' or 'mono'")
    last, dropped = {}, set()
    for n in notes:
        key = (n.pitch, n.chan)
        prev = last.get(key)
        if prev is not None and prev.end > n.start_beat + 1e-12:
            prev.length_beat = n.start_beat - prev.start_beat
            if prev.length_beat < min_len:
                dropped.add(id(prev))
        out.append(n)
        last[key] = n
    return [n for n in out if id(n) not in dropped]


# THE ONE RULE FOR "WHICH BAR IS THIS NOTE IN". A note that carries its intended position (note.grid, kept by the feel layer)
# is in the bar of that position, whatever the feel did to its start. A note that does not (one read back from a MIDI file)
# is in the bar it starts in, except that a start within GRID_TOLERANCE beats BEFORE a bar line belongs to that line's bar
# (a downbeat played a hair early is on its own bar line, never the last beat of the bar before). 0.06 beat is 36 ms at
# 100 BPM; no grid slot a generator uses lies that close before a line (the nearest, a sixteenth triplet, is 0.17 beat away).
GRID_TOLERANCE = 0.06
# The window is a stretch of TIME, as drums.MAX_FEEL_MS is: a player who leans 30 ms early is 0.085 beat early at 170 BPM, which
# 0.06 beat would call the bar before. A grid that knows its tempo (sheet.grid does; BarGrid(..., sec_per_beat=...) or
# .set_tempo) widens the window to FEEL_WINDOW_MS at each bar's own tempo, but never past MAX_TOLERANCE: the generators' nearest
# slot before a line is a triplet sixteenth (0.167 beat), and a window that reached it would take that slot into the next bar.
FEEL_WINDOW_MS = 45.0
MAX_TOLERANCE = 0.125


def _tolerance(grid, bar):
    """The grid's window before bar `bar`'s line (a grid made by hand, with no `tolerance`, gets GRID_TOLERANCE)."""
    f = getattr(grid, "tolerance", None)
    return f(bar) if f is not None else GRID_TOLERANCE


def bar_of(note, grid):
    """The bar (from 1) a note belongs to (see the rule above)."""
    if note.grid is not None:
        return grid.locate(note.grid + 1e-9)[0]
    bar, pos = grid.locate(note.start_beat + 1e-9)
    return bar + 1 if grid.length(bar) - pos <= _tolerance(grid, bar) + 1e-9 else bar


def beat_in_bar(note, grid):
    """Where a note sits in its own bar, in beats from the bar's downbeat (0.0): the intended position when it has one (a
    downbeat played early is 0.0, not -0.004), else where it starts. A chart prints this."""
    bar = bar_of(note, grid)
    return max(0.0, (note.grid if note.grid is not None else note.start_beat) - grid.start(bar))


def last_bar(notes, grid):
    """The bar a set of notes ends in: a note's end that leans over a bar line by a few milliseconds of feel (within the
    grid's tolerance, see bar_of) is still in the bar before. 0 for no notes."""
    last = 0
    for n in notes:
        at = n.grid if n.grid is not None else n.start_beat
        tol = _tolerance(grid, grid.locate(n.end + 1e-9)[0] - 1)
        last = max(last, grid.locate(max(n.end - tol, at) + 1e-9)[0])
    return last


def in_bars(notes, grid, bar0, bar1=None):
    """Notes that belong to bars bar0..bar1 inclusive (bar1 defaults to bar0), by bar_of."""
    bar1 = bar0 if bar1 is None else bar1
    return [n for n in notes if bar0 <= bar_of(n, grid) <= bar1]


def keep_locked_bars(new, old, bars, grid):
    """The lock. `bars` is a collection of bar numbers kept from `old` (the previous take). Notes of `old` that belong to
    a locked bar (bar_of) are kept as they were; notes of `new` that belong to an unlocked bar are kept; a note of `new`
    that started before a locked bar and runs into it is cut at the locked bar's edge. Returns a sorted list of Notes."""
    locked = set(bars)
    if not locked:
        return sort_notes([n.copy() for n in new])
    edges = []
    for b in sorted(locked):
        edges.append((grid.start(b), grid.start(b + 1)))
    out = [n.copy() for n in old if bar_of(n, grid) in locked]
    for n in new:
        if bar_of(n, grid) in locked:
            continue
        m = n.copy()
        for a, z in edges:
            if m.start_beat < a < m.end and bar_of(m, grid) < grid.locate(a + 1e-9)[0]:
                m.length_beat = a - m.start_beat
        if m.length_beat > 0:
            out.append(m)
    return sort_notes(out)


def clip_parts(parts, end_beat):
    """Parts that never run past `end_beat` (the end of the song's last bar). A note that starts at or after it is dropped, a
    note that runs over it ends there. Returns (new parts, notes dropped, notes shortened); the parts given are not changed."""
    out, dropped, shortened = [], 0, 0
    end_beat = float(end_beat)
    for p in parts:
        keep = []
        for n in p.notes:
            if n.start_beat >= end_beat - 1.0 / 480:
                dropped += 1
                continue
            if n.end > end_beat + 1e-9:
                n = n.copy(length_beat=end_beat - n.start_beat)
                shortened += 1
            else:
                n = n.copy()
            keep.append(n)
        out.append(Part(p.name, p.role, keep, dict(p.meta)))
    return out, dropped, shortened


def merge(parts, name="merged", role=None):
    parts = list(parts)
    notes = [n.copy() for p in parts for n in p.notes]
    return Part(name, role or (parts[0].role if parts else ""), sort_notes(notes), {})


def notes_hash(parts):
    """A stable hash of the notes of one Part or a list of Parts (starts rounded to 1/1000 tick-free micro-beats)."""
    if isinstance(parts, Part):
        parts = [parts]
    h = hashlib.sha256()
    for p in parts:
        h.update(f"{p.name}|{p.role}|".encode("utf-8"))
        for n in sort_notes(p.notes):
            h.update(f"{n.start_beat:.6f},{n.length_beat:.6f},{n.pitch},{n.vel},{n.chan},{n.tag};".encode("utf-8"))
    return h.hexdigest()


def pitch_name(p):
    """60 -> "C4" (middle C is C4)."""
    return f"{_NAMES[p % 12]}{p // 12 - 1}"


note_name = pitch_name


def midi_pitch(name):
    """"A3" -> 57, "C#4" -> 61, "Bb2" -> 46."""
    s = str(name).strip()
    letter = s[0].upper()
    base = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}.get(letter)
    if base is None:
        raise ValueError(f"not a note name: {name!r}")
    i, acc = 1, 0
    while i < len(s) and s[i] in "#b":
        acc += 1 if s[i] == "#" else -1
        i += 1
    try:
        octave = int(s[i:])
    except ValueError:
        raise ValueError(f"not a note name: {name!r}")
    return (octave + 1) * 12 + base + acc


def to_json(parts):
    return [p.to_json() for p in parts]


def from_json(data):
    if isinstance(data, str):
        data = json.loads(data)
    if isinstance(data, dict):
        data = data.get("parts", [data])
    return [Part.from_json(d) for d in data]
