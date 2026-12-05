"""TimeMap: beats <-> seconds through the song's real tempo map.

Music is stored in beats (quarter notes). A TimeMap turns beats into seconds and back, so a part lands where the
song really is, even when the tempo moves. Seconds are on the SOURCE clock: sec(0) is where beat 0 (bar 1, beat 1)
sits in the audio or the session (0.0 for a session, the first bar line's time for a recording with a lead-in).

Constructors
    TimeMap.constant(bpm, start_sec=0.0, beats_per_bar=4)
    TimeMap.from_points([(beat, bpm), ...], start_sec=0.0, beats_per_bar=4)
        tempo automation the way a Live set stores it: the tempo moves in a straight line (in beats) between points,
        two points on one beat make a step, the first value holds before the first point and the last after the last.
    TimeMap.from_steps([(beat, bpm), ...], ...)         a tempo that holds from each point to the next (a MIDI file)
    TimeMap.from_bar_times(bar_times, beats_per_bar)    the seconds of the bar lines (a song played without a click);
        bar_times[0] is bar 1; each bar is steady inside; beats_per_bar is one number or a list per bar.
    TimeMap.from_source(path, beats_per_bar=None, bpm=None)
        a Live set (.als: its tempo automation, read with session/beats.tempo_points), a REAPER project (.rpp: its TEMPO
        line and the points of its tempo envelope, through hypnomix.project.rpp_midi.Tempo, whose rules were read back
        from REAPER 7.86: see from_reaper_tempo), an Ardour session (hypnomix.project.load: ONE tempo; a tempo map in it
        is ignored and `.notes` says so), or an audio file (session/beats.track: the time of every bar line; `bpm` is a
        hint). Reading audio takes a few seconds.
    TimeMap.from_reaper_tempo(tempo, beats_per_bar=None)
        the REAPER rules: a point of shape 1 holds its tempo until the next point, any other shape moves in a straight
        line in TIME (cut into short pieces here, each pinned to REAPER's own second: within 0.05 ms of its count, measured
        on ramps from 2 s to 5 min and steep ones from 40 to 300 BPM). A bar is
        num * 4 / den quarter notes: a 7/8 project has bars of 3.5, a 6/8 project of 3. The tempo is read as QUARTER
        notes per minute whatever the denominator: REAPER's own count of the tempo's beat in x/8 could not be checked
        (REAPER was not started), so for a denominator other than 4 `.notes` says what was assumed. A time signature
        that changes inside the project is noted, not followed (every bar is read with the first).
    sheet.timemap(sheet)    the map a lead sheet carries (see sheet.py)

Methods (beats and seconds may be numbers or numpy arrays; an array in gives an array out)
    sec(beat)               seconds at a beat (before beat 0 and after the last point the tempo is extended)
    beat(sec)               beats at a second
    bpm_at(beat)            the tempo at a beat (right-continuous: at a step, the new tempo)
    bar_beat(bar)           the beat where bar `bar` (from 1) starts, from beats_per_bar
    bar_of(beat)            (bar, beat_in_bar)
    bar_sec(bar)            seconds where a bar starts          bar_times(n_bars) -> n_bars + 1 bar-line seconds
    ms_to_beats(ms, at_beat)  an expressive offset in milliseconds as beats, at the LOCAL tempo
    beats_to_ms(beats, at_beat)
    span_sec(beat0, beat1)  seconds between two beats
    tempo_events(end_beat, step=0.25, min_change=0.003)   [(beat, bpm)] as steps for a MIDI file: a ramp is cut into
                            quarter-beat steps; each step's tempo corrects the one before, so the file's time stays within a millisecond of the map
    describe()              one line: "constant 100 BPM", "ramp 90 to 110 BPM", "per-bar tempo 92 to 98 BPM"
    to_json() / TimeMap.from_json(d)

Attributes: .beats_per_bar (a number or a list per bar), .meter (numerator, denominator), .notes (plain sentences about
what a source could not give: a tempo map that was ignored, a guessed bar phase), .is_constant, .kind, .n_bars (how many
bars the map covers when it knows: from_bar_times and a lead sheet's map; None otherwise).

Expressive timing is stored in milliseconds and converted with the LOCAL tempo (ms_to_beats), never scaled with the
song's speed: a player's 8 ms push is 8 ms at any tempo.
"""
import math
from pathlib import Path

import numpy as np

from hypnomix.create import CreateError

_EPS = 1e-9


def _arr(x):
    a = np.asarray(x, dtype=float)
    return a, a.ndim == 0


def _ret(a, scalar):
    return float(a) if scalar else a


class TimeMap:
    """Beats <-> seconds (see the module docstring). Build it with the constructors, not directly."""

    def __init__(self, kb, ks, v0, v1, head_bpm, tail_bpm, beats_per_bar=4, meter=(4, 4), kind="points", notes=None):
        self.kb = np.asarray(kb, float)            # knot beats, strictly increasing
        self.ks = np.asarray(ks, float)            # knot seconds
        self.v0 = np.asarray(v0, float)            # tempo at the start of each segment (len = knots - 1)
        self.v1 = np.asarray(v1, float)            # tempo at the end of each segment
        self.head_bpm = float(head_bpm)            # tempo before the first knot
        self.tail_bpm = float(tail_bpm)            # tempo after the last knot
        self.beats_per_bar = beats_per_bar
        self.meter = tuple(meter)
        self.kind = kind
        self.notes = list(notes or [])
        self.n_bars = None                         # how many bars the map knows about (from_bar_times), else None: unlimited

    # ------------------------------------------------------------ constructors
    @classmethod
    def constant(cls, bpm, start_sec=0.0, beats_per_bar=4):
        bpm = _check_bpm(bpm)
        return cls([0.0], [float(start_sec)], [], [], bpm, bpm, beats_per_bar, _meter(beats_per_bar), "constant")

    @classmethod
    def from_points(cls, points, start_sec=0.0, beats_per_bar=4):
        pts = sorted(((float(b), _check_bpm(v)) for b, v in points), key=lambda p: p[0])
        if not pts:
            raise CreateError("a tempo map needs at least one point")
        ub, left, right = [], [], []
        for b, v in pts:
            if ub and abs(b - ub[-1]) < _EPS:
                right[-1] = v
            else:
                ub.append(b)
                left.append(v)
                right.append(v)
        if len(ub) == 1:
            tm = cls.constant(right[-1], start_sec, beats_per_bar)
            tm.head_bpm = left[0]
            if abs(left[0] - right[-1]) > 1e-9:       # a single step: the tempo before it differs from after
                tm.kind = "points"
                tm.kb = np.asarray(ub)
            return tm._rebased(start_sec)
        v0 = right[:-1]
        v1 = left[1:]
        ks = [0.0]
        for i in range(len(v0)):
            ks.append(ks[-1] + _seg_seconds(ub[i + 1] - ub[i], v0[i], v1[i]))
        tm = cls(ub, ks, v0, v1, left[0], right[-1], beats_per_bar, _meter(beats_per_bar), "points")
        return tm._rebased(start_sec)

    @classmethod
    def from_steps(cls, points, start_sec=0.0, beats_per_bar=4):
        pts = sorted(((float(b), _check_bpm(v)) for b, v in points), key=lambda p: p[0])
        if not pts:
            raise CreateError("a tempo map needs at least one point")
        clean = []
        for b, v in pts:
            if clean and abs(b - clean[-1][0]) < _EPS:
                clean[-1] = (b, v)
            else:
                clean.append((b, v))
        if len(clean) == 1:
            return cls.constant(clean[0][1], start_sec, beats_per_bar)
        ub = [b for b, _ in clean]
        v = [x for _, x in clean]
        ks = [0.0]
        for i in range(len(ub) - 1):
            ks.append(ks[-1] + (ub[i + 1] - ub[i]) * 60.0 / v[i])
        tm = cls(ub, ks, v[:-1], v[:-1], v[0], v[-1], beats_per_bar, _meter(beats_per_bar), "points")
        return tm._rebased(start_sec)

    @classmethod
    def from_bar_times(cls, bar_times, beats_per_bar=4):
        bt = [float(t) for t in bar_times]
        if len(bt) < 2:
            raise CreateError("bar times need at least two bar lines (the start of bar 1 and of bar 2)")
        if any(b <= a for a, b in zip(bt[:-1], bt[1:])):
            raise CreateError("bar times must go forward: every bar line later than the one before")
        n = len(bt) - 1
        if _isnum(beats_per_bar):
            bpbs = [float(beats_per_bar)] * n
        else:
            bpbs = [float(x) for x in beats_per_bar]
            bpbs = (bpbs + [bpbs[-1]] * n)[:n]
        kb = [0.0]
        for x in bpbs:
            kb.append(kb[-1] + x)
        bpm = [bpbs[i] * 60.0 / (bt[i + 1] - bt[i]) for i in range(n)]
        for v in bpm:
            _check_bpm(v, "a bar of this length")
        keep = beats_per_bar if _isnum(beats_per_bar) else bpbs
        tm = cls(kb, bt, bpm, bpm, bpm[0], bpm[-1], keep, _meter(keep), "bars")
        tm.n_bars = n
        return tm

    @classmethod
    def from_source(cls, path, beats_per_bar=None, bpm=None):
        p = Path(path).expanduser()
        if not p.exists():
            raise CreateError(f"can't read a tempo map from '{p}': no such file")
        suf = p.suffix.lower()
        from hypnomix.core import dsp
        if suf == ".als":
            return cls._from_live(p, beats_per_bar)
        if suf in (".rpp", ".ardour") or p.is_dir():
            return cls._from_project(p, beats_per_bar)
        if suf in dsp.AUDIO_EXT:
            return cls._from_audio(p, beats_per_bar or 4, bpm)
        raise CreateError(f"{p.name}: not a Live set, a REAPER or Ardour project, or an audio file hypnomix can read")

    @classmethod
    def _from_live(cls, p, bpb):
        import xml.etree.ElementTree as ET
        from hypnomix.core.gz import read_gz
        from hypnomix.session import beats as B
        try:
            root = ET.fromstring(read_gz(p))
        except Exception as e:
            raise CreateError(f"can't read '{p.name}' as a Live set: {e}")
        base = B.set_tempo(root)
        num = root.find(".//TimeSignatures/RemoteableTimeSignature/Numerator")
        den = root.find(".//TimeSignatures/RemoteableTimeSignature/Denominator")
        n = int(num.get("Value")) if num is not None else 4
        d = int(den.get("Value")) if den is not None else 4
        bpb = bpb or n * 4.0 / d
        pts = B.tempo_points(root)
        tm = cls.from_points(pts, 0.0, bpb) if pts else cls.constant(base, 0.0, bpb)
        if pts:
            # reuse the set's own conversion as a cross-check of the closed form
            chk = B.beat_seconds(pts, base, [pts[-1][0]])[0]
            if abs(chk - float(tm.sec(pts[-1][0]))) > 1e-6:
                tm.notes.append("the tempo map differs from Live's own conversion by more than a microsecond")
        tm.meter = (n, d)
        return tm

    @classmethod
    def _from_project(cls, p, bpb):
        from hypnomix import project
        try:
            proj = project.load(p)
        except SystemExit:
            raise
        except Exception as e:
            raise CreateError(f"can't read '{p.name}' as a project: {e}")
        if proj.daw == "live":
            return cls._from_live(Path(proj.path), bpb)
        if proj.daw == "reaper" and getattr(proj, "native", None) is not None:
            from hypnomix.project import rpp_midi
            tm = cls.from_reaper_tempo(rpp_midi.Tempo.from_root(proj.native), bpb)
            moved = cls._reaper_meter_changes(proj.native, tm.meter[0], tm.meter[1])
            if moved:
                tm.notes.append(f"the project changes its time signature ({', '.join(f'{m} at {s:.1f} s' for s, m in moved[:3])}"
                                f"{' ...' if len(moved) > 3 else ''}): every bar is read with the first one, {tm.meter[0]}/{tm.meter[1]}")
            return tm
        den = 4
        if proj.daw == "ardour" and getattr(proj, "native", None) is not None and hasattr(proj.native, "find"):
            m = proj.native.find(".//Meter")                    # the project's tempo is already in quarter notes; the bar is not
            try:
                den = int(float(m.get("note-value") or m.get("note-type") or 4)) if m is not None else 4
            except ValueError:
                den = 4
            den = den if den in (1, 2, 4, 8, 16, 32) else 4
        per_bar = bpb or proj.beats_per_bar * 4.0 / den
        tm = cls.constant(proj.tempo, 0.0, int(per_bar) if float(per_bar).is_integer() else per_bar)
        tm.meter = (int(proj.beats_per_bar), den)
        if den != 4:
            tm.notes.append(f"the session is in {proj.beats_per_bar}/{den}: its bars are {per_bar:g} quarter notes long and its tempo "
                            f"is counted in quarter notes (as Ardour reports it)")
        n = getattr(proj, "tempo_changes", 0) or 0
        name = {"reaper": "REAPER", "ardour": "Ardour"}.get(proj.daw, proj.daw)
        if n > 1:
            tm.notes.append(f"the {name} project has a tempo map of {n} points: it was ignored and a steady "
                            f"{proj.tempo:g} BPM is used, so bars drift from the project's where the tempo moves")
        for w in getattr(proj, "warnings", []) or []:
            if "tempo" in str(w).lower() and str(w) not in tm.notes:
                tm.notes.append(str(w))
        return tm

    RAMP_STEPS = 512           # a REAPER tempo change that moves in a straight line in TIME is cut into at most this many pieces
    RAMP_PIECE_SEC = 0.1       # ... each at most this long (a long ramp reaches RAMP_STEPS first) ...
    RAMP_PER_LOG = 40          # ... and at least this many per unit of ln(end tempo / start tempo): a steep ramp needs finer pieces

    @classmethod
    def from_reaper_tempo(cls, tempo, beats_per_bar=None):
        """The map of a REAPER project, from `hypnomix.project.rpp_midi.Tempo` (its TEMPO line and the points of its tempo
        envelope, whose rules were read back from REAPER 7.86: a point of shape 1 holds its tempo until the next point, any
        other shape moves in a straight line in TIME). A held tempo is exact. A change in a straight line in time is not a
        straight line in beats, so it is cut into short pieces (a tenth of a second each, more for a steep ramp, at most
        RAMP_STEPS) and every piece's end is set to the project's own second, so errors never add up across a ramp. Measured
        against Tempo.qn at 3000 points: a 60 to 180 BPM ramp over 300 s is within 0.001 ms, 60 to 200 over 5 s within 0.02 ms,
        40 to 300 over 2 s within 0.05 ms and a thousand-point sine of tempo within 0.001 ms.

        THE METER. A bar is num * 4 / den quarter notes: a 7/8 project has bars of 3.5 quarter notes, 6/8 of 3. The tempo
        is read as QUARTER notes per minute whatever the denominator. REAPER's own count of the tempo's beat in x/8 could not
        be checked (REAPER was not started), so for a denominator other than 4 `.notes` says what was assumed."""
        num, den = int(tempo.num), int(tempo.den)
        if num < 1 or den < 1:
            raise CreateError(f"the project's time signature {num}/{den} makes no sense")
        bpb = float(beats_per_bar) if beats_per_bar else num * 4.0 / den
        if abs(bpb - round(bpb)) < 1e-9:
            bpb = int(round(bpb))
        pts = list(tempo.points)
        if not pts:
            tm = cls.constant(tempo.bpm, 0.0, bpb)
        else:
            knots, knot_sec = [], []
            for k, (t, b, shape) in enumerate(pts):
                knots.append((tempo.qn(t), b))
                knot_sec.append(t)
                if k + 1 >= len(pts):
                    break
                t1, b1, _ = pts[k + 1]
                if shape == 1 or abs(b1 - b) < 1e-9:
                    knots.append((tempo.qn(t1), b))                 # held to the next point, where it steps
                    knot_sec.append(t1)
                else:
                    steep = math.ceil(cls.RAMP_PER_LOG * abs(math.log(max(b1, 1e-9) / max(b, 1e-9))))
                    n = int(min(cls.RAMP_STEPS, max(8, steep, math.ceil((t1 - t) / cls.RAMP_PIECE_SEC))))
                    for j in range(1, n):
                        tj = t + (t1 - t) * j / n
                        knots.append((tempo.qn(tj), b + (b1 - b) * j / n))
                        knot_sec.append(tj)
            tm = cls.from_points(knots, 0.0, bpb)
            if len(tm.kb) > 1:                                       # pin each knot to the project's own second (no adding up)
                order = sorted(range(len(knots)), key=lambda i: knots[i][0])
                qs = np.array([knots[i][0] for i in order])
                ts = np.array([knot_sec[i] for i in order])
                hi = np.clip(np.searchsorted(qs, tm.kb), 0, len(qs) - 1)
                lo = np.maximum(hi - 1, 0)
                pick = np.where(np.abs(qs[lo] - tm.kb) < np.abs(qs[hi] - tm.kb), lo, hi)
                if np.all(np.diff(ts[pick]) > 0):
                    tm.ks = ts[pick].astype(float)
        tm.meter = (num, den)
        if den != 4:
            tm.notes.append(f"the project is in {num}/{den}: its bars are read as {num * 4.0 / den:g} quarter notes long and its tempo "
                            f"as quarter notes per minute. REAPER's own count of the tempo's beat in {den}ths could not be checked "
                            f"(REAPER was not started); if it counts {den}th notes instead, bar lengths here are off by a factor of "
                            f"{den / 4.0:g}")
        return tm

    @staticmethod
    def _reaper_meter_changes(root, num, den):
        """[(seconds, "n/d")] where a tempo point of the project sets a time signature other than the first one (packed as
        num + 65536 * den in the point's fifth field), else []."""
        env = root.chunk("TEMPOENVEX") if root is not None else None
        out = []
        for p in (env.lines("PT") if env is not None else []):
            t = p.tokens
            try:
                v = int(float(t[4])) if len(t) > 4 else 0
            except ValueError:
                v = 0
            n, d = v & 0xFFFF, v >> 16
            if v and d and (n, d) != (num, den):
                out.append((float(t[1]), f"{n}/{d}"))
        return out

    @classmethod
    def _from_audio(cls, p, bpb, bpm):
        from hypnomix.session import beats as B
        try:
            r = B.track(p, bpb=int(bpb), bpm=bpm)
        except ValueError as e:
            raise CreateError(f"can't follow the beat of '{p.name}': {e}")
        except Exception as e:                                  # a file that is not audio, or cut short (the reader's own error)
            raise CreateError(f"can't read '{p.name}' as audio: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
        bars = [float(t) for t in r["bars"]]
        if len(bars) < 2:
            raise CreateError(f"'{p.name}': fewer than two bar lines were found, so there is no tempo map")
        tm = cls.from_bar_times(bars, int(bpb))
        tm.notes.append(f"bar lines follow the recording ({r['lo']:.1f} to {r['hi']:.1f} BPM, median {r['bpm']:.1f}); "
                        f"the first bar line is a guess at {r['downbeat_sure']:.0%} sure")
        return tm

    def _rebased(self, start_sec):
        """Shift the seconds so beat 0 sits at start_sec."""
        z = float(self.sec(0.0))
        self.ks = self.ks - z + float(start_sec)
        return self

    # ------------------------------------------------------------ conversions
    @property
    def is_constant(self):
        v = np.concatenate([[self.head_bpm, self.tail_bpm], self.v0, self.v1])
        return bool(np.all(np.abs(v - v[0]) < 1e-9))

    def sec(self, beat):
        b, scalar = _arr(beat)
        b = np.atleast_1d(b)
        out = np.empty(b.shape)
        kb, ks = self.kb, self.ks
        lo = b < kb[0]
        hi = b > kb[-1]
        mid = ~(lo | hi)
        out[lo] = ks[0] + (b[lo] - kb[0]) * 60.0 / self.head_bpm
        out[hi] = ks[-1] + (b[hi] - kb[-1]) * 60.0 / self.tail_bpm
        if mid.any():
            if len(self.v0) == 0:
                out[mid] = ks[0]
            else:
                x = b[mid]
                i = np.clip(np.searchsorted(kb, x, "right") - 1, 0, len(self.v0) - 1)
                db = kb[i + 1] - kb[i]
                v0, v1 = self.v0[i], self.v1[i]
                t = (x - kb[i]) / db
                vx = v0 + (v1 - v0) * t
                dv = v1 - v0
                flat = np.abs(dv) < 1e-12 * np.maximum(v0, 1.0)
                with np.errstate(divide="ignore", invalid="ignore"):
                    ramp = 60.0 * db / dv * np.log(vx / v0)
                out[mid] = ks[i] + np.where(flat, (x - kb[i]) * 60.0 / v0, ramp)
        return _ret(out if not scalar else out[0], scalar)

    def beat(self, sec):
        s, scalar = _arr(sec)
        s = np.atleast_1d(s)
        out = np.empty(s.shape)
        kb, ks = self.kb, self.ks
        lo = s < ks[0]
        hi = s > ks[-1]
        mid = ~(lo | hi)
        out[lo] = kb[0] + (s[lo] - ks[0]) * self.head_bpm / 60.0
        out[hi] = kb[-1] + (s[hi] - ks[-1]) * self.tail_bpm / 60.0
        if mid.any():
            if len(self.v0) == 0:
                out[mid] = kb[0]
            else:
                x = s[mid]
                i = np.clip(np.searchsorted(ks, x, "right") - 1, 0, len(self.v0) - 1)
                db = kb[i + 1] - kb[i]
                v0, v1 = self.v0[i], self.v1[i]
                dv = v1 - v0
                flat = np.abs(dv) < 1e-12 * np.maximum(v0, 1.0)
                with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
                    vx = v0 * np.exp((x - ks[i]) * dv / (60.0 * db))
                    ramp = db * (vx - v0) / dv
                out[mid] = kb[i] + np.where(flat, (x - ks[i]) * v0 / 60.0, ramp)
        return _ret(out if not scalar else out[0], scalar)

    def bpm_at(self, beat):
        b, scalar = _arr(beat)
        b = np.atleast_1d(b)
        out = np.empty(b.shape)
        kb = self.kb
        lo = b < kb[0]
        hi = b >= kb[-1]
        mid = ~(lo | hi)
        out[lo] = self.head_bpm
        out[hi] = self.tail_bpm
        if mid.any():
            x = b[mid]
            i = np.clip(np.searchsorted(kb, x, "right") - 1, 0, len(self.v0) - 1)
            t = (x - kb[i]) / (kb[i + 1] - kb[i])
            out[mid] = self.v0[i] + (self.v1[i] - self.v0[i]) * t
        return _ret(out if not scalar else out[0], scalar)

    def ms_to_beats(self, ms, at_beat):
        """An offset in milliseconds as beats, at the tempo in force at `at_beat`."""
        return np.asarray(ms, float) / 1000.0 * self.bpm_at(at_beat) / 60.0 if not _isnum(ms) or not _isnum(at_beat) \
            else float(ms) / 1000.0 * float(self.bpm_at(at_beat)) / 60.0

    def beats_to_ms(self, beats, at_beat):
        return np.asarray(beats, float) * 60.0 / self.bpm_at(at_beat) * 1000.0 if not _isnum(beats) or not _isnum(at_beat) \
            else float(beats) * 60.0 / float(self.bpm_at(at_beat)) * 1000.0

    def span_sec(self, beat0, beat1):
        return self.sec(beat1) - self.sec(beat0)

    # ------------------------------------------------------------ bars
    def _bpbs(self, n):
        if _isnum(self.beats_per_bar):
            return [float(self.beats_per_bar)] * n
        L = [float(x) for x in self.beats_per_bar]
        return (L + [L[-1]] * n)[:n]

    def bar_beat(self, bar):
        """The beat where bar `bar` (from 1) starts."""
        if _isnum(self.beats_per_bar):
            return (bar - 1) * float(self.beats_per_bar)
        L = [float(x) for x in self.beats_per_bar]
        if bar <= 1:
            return (bar - 1) * L[0]
        k = bar - 1
        if k <= len(L):
            return float(sum(L[:k]))
        return float(sum(L) + (k - len(L)) * L[-1])

    def bar_of(self, beat):
        """(bar, beat_in_bar) at a beat (bar 1 starts at beat 0)."""
        if _isnum(self.beats_per_bar):
            L = float(self.beats_per_bar)
            k = math.floor(beat / L + 1e-12)
            return (k + 1, beat - k * L)
        from hypnomix.create.notes import BarGrid
        return BarGrid(self.beats_per_bar).locate(beat)

    def bar_sec(self, bar):
        return float(self.sec(self.bar_beat(bar)))

    def bar_times(self, n_bars):
        return [float(self.sec(self.bar_beat(b))) for b in range(1, n_bars + 2)]

    # ------------------------------------------------------------ for files
    def tempo_events(self, end_beat, step=0.25, min_change=0.003):
        """[(beat, bpm)] tempo steps to write in a MIDI file covering beats 0..end_beat. The first is at beat 0."""
        end_beat = max(float(end_beat), 1.0)
        first = float(self.bpm_at(0.0))
        if self.is_constant:
            return [(0.0, first)]
        cuts = {0.0, end_beat}
        for k in self.kb:
            if 0 < k < end_beat:
                cuts.add(float(k))
        ramp_segs = [(self.kb[i], self.kb[i + 1]) for i in range(len(self.v0)) if abs(self.v1[i] - self.v0[i]) > 1e-9]
        for a, z in ramp_segs:
            g = math.ceil(max(a, 0.0) / step) * step
            while g < min(z, end_beat):
                if g > 0:
                    cuts.add(round(g, 9))
                g += step
        b = sorted(cuts)
        ev, last, played = [], None, 0.0
        t0 = float(self.sec(0.0))
        for x, y in zip(b[:-1], b[1:]):
            need = float(self.sec(y)) - t0 - played        # seconds still needed to reach y exactly
            v = (y - x) * 60.0 / need if need > 1e-9 else first
            if last is None or abs(v - last) / last > min_change:
                ev.append((float(x), float(v)))
                last = v
            played += (y - x) * 60.0 / last
        return ev

    def describe(self):
        lo = float(min(self.head_bpm, self.tail_bpm, self.v0.min() if len(self.v0) else 1e9, self.v1.min() if len(self.v1) else 1e9))
        hi = float(max(self.head_bpm, self.tail_bpm, self.v0.max() if len(self.v0) else 0, self.v1.max() if len(self.v1) else 0))
        if self.is_constant:
            return f"constant {self.head_bpm:g} BPM"
        if self.kind == "bars":
            return f"per-bar tempo {lo:.1f} to {hi:.1f} BPM"
        if len(self.v0) and bool(np.any(np.abs(self.v1 - self.v0) > 1e-9)):
            return f"tempo ramp {lo:.1f} to {hi:.1f} BPM"
        return f"stepped tempo {lo:.1f} to {hi:.1f} BPM"

    def to_json(self):
        return {"kb": self.kb.tolist(), "ks": self.ks.tolist(), "v0": self.v0.tolist(), "v1": self.v1.tolist(),
                "head_bpm": self.head_bpm, "tail_bpm": self.tail_bpm, "beats_per_bar": self.beats_per_bar,
                "meter": list(self.meter), "kind": self.kind, "notes": list(self.notes)}

    @classmethod
    def from_json(cls, d):
        return cls(d["kb"], d["ks"], d["v0"], d["v1"], d["head_bpm"], d["tail_bpm"], d.get("beats_per_bar", 4),
                   tuple(d.get("meter", (4, 4))), d.get("kind", "points"), d.get("notes"))

    def __repr__(self):
        return f"TimeMap({self.describe()}, start {float(self.sec(0.0)):g} s)"


def _meter(bpb):
    first = bpb if _isnum(bpb) else bpb[0]
    return (int(round(first)) if abs(first - round(first)) < 1e-9 else int(first * 2), 4 if abs(first - round(first)) < 1e-9 else 8)


def _isnum(x):
    return isinstance(x, (int, float, np.integer, np.floating)) and not isinstance(x, bool)


def _check_bpm(v, what="a tempo"):
    v = float(v)
    if not (v == v) or not 5.0 <= v <= 999.0:
        raise CreateError(f"{what} of {v:g} BPM is outside what hypnomix works with (5 to 999 BPM)")
    return v


def _seg_seconds(db, v0, v1):
    """Seconds in a stretch of `db` beats whose tempo goes in a straight line (in beats) from v0 to v1."""
    if abs(v1 - v0) < 1e-12 * max(v0, 1.0):
        return db * 60.0 / v0
    return 60.0 * db / (v1 - v0) * math.log(v1 / v0)
