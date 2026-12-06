"""pulse: make a sound breathe with the song's OWN drums, so everything stays in sync. Rendered offline into NEW files.

    hypnomix pulse PAD.wav --sheet sheet.json                          print what it would make (the pattern bar by bar) and write nothing
    hypnomix pulse PAD.wav --sheet sheet.json --out DIR                gate: the pad speaks only when the kick hits
    hypnomix pulse PAD.wav --sheet sheet.json --preset pump-pad --out DIR        pump: the pad ducks on every kick and swells back
    hypnomix pulse PAD.wav --sheet sheet.json --trigger snare --every 2 --out DIR    every second snare hit only
    hypnomix pulse PAD.wav --sheet sheet.json --mode chop --rate 1/8 --out DIR       tremolo-chop on the song's grid and swing
    hypnomix pulse --sheet sheet.json --out DIR                        no file: a drone in the song's key (root and fifth), gated by the kick
    hypnomix pulse PAD.wav --drums drums.wav --bpm 96 --out DIR        no lead sheet: the hits are found in a drum recording
    hypnomix pulse --sheet sheet.json --feed-notes --feed-pitch root --out DIR       also write the pattern as MIDI for an instrument

WHAT IT DOES
  It builds a control envelope from the song's drum hits (the lead sheet's kick, snare and hat lists, or hits found in a drum
  recording with --drums) and uses it on a sound:
    gate   (the default) the sound is shut except around the chosen hits. Each hit opens it over --attack, holds it open for
           --hold, and closes it over --release. --depth 1 means shut completely (silence) between hits; 0.5 means it only
           drops by half; 0 means no effect.
    pump   the sound plays all the time and DUCKS on each chosen hit: it drops by --depth over --attack and comes back over
           --release, so the sound swells between the kicks. With --fit-release (on) the recovery is shortened when the next hit
           comes sooner than it would take, so the sound is back at full level before every hit; the report counts how often.
    chop   a tremolo-chop on the song's grid: one pulse every --rate (1/8, 1/16, 1/8t ...), each --duty of the step long. The
           steps sit where the song's own players sit: the swing the drums were measured to play (--swing 0 takes it from the
           sheet), the hat's (or --follow's) measured offset at each position, and a little white jitter, never more than the
           song's own looseness (--loose says how much of it, 0 to 1). Without a measurement the grid is straight and the report says so.
  The sound is one of:
    an audio file (SRC): a pad, a granulated texture, anything. It is read from the start of the song (the sheet's clock), so it
           must line up with the song, like the stems of the session do;
    a DRONE made here when no file is given: the key's root and fifth (each at --drone-octave, or the chord roots with
           --drone-follow chords), built from partials that are exact octaves of the root and of the fifth, so every note in it is the
           root or the fifth and nothing else. It moves slowly: a few steady sine curves with seeded phases change its brightness
           and let two slightly detuned copies beat (no random drift; the report says how far).

  ENVELOPE TIMES (--attack, --hold, --release) are milliseconds (80ms, 0.2s) or note values (1/16, 1/8d dotted, 1/8t triplet). A note
  value is turned into seconds through the song's tempo map at each hit. Left empty, each mode has its own: gate 3ms / 80ms / 120ms,
  pump 5ms / 0 / 250ms, chop 2ms / the rest of the --duty / 6ms. No ramp is ever shorter than 0.5 ms, so nothing clicks.
  --lead opens (or ducks) a few ms BEFORE each hit, if you want the sound to be up on the hit rather than starting on it.

  WHICH HITS: --trigger kick (default), snare, hat, other, a list like kick,snare, or all. --every N uses only every Nth hit (from
  the --every-from th); --bars 5-8,13 only the hits in those bars; --min-strength skips soft hits (ghost notes); --refractory ms drops
  a hit that follows another too closely (a kick and a hat played together are one trigger); --probability chooses each hit by
  chance (seeded, one stream per bar, so a locked bar keeps its pattern). The hits are used at the time they were PLAYED: the lead
  sheet's grid position plus the hit's own measured offset, so the pulse is as late or as early as your drummer was.
  HUMANISED BY THE HITS' OWN STRENGTH: with --follow-strength 1 a hard hit opens the gate all the way (or ducks the most) and a soft one
  less; 0 makes every hit equal. A hit's strength is read against the hardest 5 per cent of its instrument.

  --feed-notes also writes the pattern as MIDI, a note on every trigger, at the time it was played, as long as the gate is open (in
  pump mode the notes mark where the sound ducks and are as long as the duck, down and back up), with the velocity following the hit. --feed-pitch root puts each note on the root of the chord at that moment (the key's tonic when
  there is no chord), or a note name like C2, or a MIDI number; --feed-octave places the roots.

WHAT IT READS
  SRC: any audio file hypnomix reads, up to 8 minutes (mono becomes stereo). --sheet SHEET: the hits, tempo map, key and chords. With
  --drums FILE the hits are found in that recording instead (a drum stem; --drums-is-mix for a full mix, rougher); the file is
  read in seconds, so a tempo (--bpm, with --start for the second the first beat falls on) is needed only for note values, bars and
  --feed-notes. --key "A minor" gives the drone its key when there is no sheet; --length says how long a drone is when there is
  nothing to take it from (a drone otherwise lasts as long as the song).

WHAT IT WRITES
  Nothing, unless --out DIR is given. With --out: DIR/pulse-<n>/ holds, for each take, NAME-pulse-take<N>.wav (24-bit stereo; --bits
  16 or 32), NAME-pulse-take<N>.pattern.json (every trigger: time, beat, bar, level, which drum), and with --feed-notes NAME-pulse-take<N>.mid,
  and with --envelope-file NAME-pulse-take<N>.envelope.wav (the control curve itself, 1 = fully open, to use as a control in the DAW).
  Every file has a .prov.json beside it, and there is a manifest.json. A file that exists is never written over and SRC is never touched.
  The result is exactly as long as SRC (or the drone's length). Its true peak is at or under -1 dBTP (the report says if the limiter
  acted). It is NOT loudness-matched to the source: gating and pumping change the loudness on purpose (--match-level matches it anyway,
  --level moves it). A drone is made to peak at -9 dBFS before the gate. --depth 0 leaves the sound untouched and needs no hits at
  all (a plain drone from --key). --takes N makes variants; they differ only where something is left to chance (--probability under 1, the drone's
  slow movement, the chop's jitter); with nothing random one take is written and the report says so. --lock 3,4 keeps those bars from the
  previous take written in --out (short equal-power fades at the edges); it needs --sheet. In the locked bars the pattern (the report and
  the pattern file) is the earlier take's own, which is what is heard there.
  An option that the mode or the source does not use (--trigger in chop mode, --rate in gate mode, --key or --length with a SRC file)
  is named in the Notes and ignored; nothing is accepted silently. With --depth 0 the report says the sound is untouched.
  A trigger that falls after the end of the file is not heard; the Notes say how many, or that none falls inside it.

CHECKED BY MEASUREMENT, NOT BY EAR
  The report gives the pattern bar by bar, the time each pulse opens against its hit, how much of the file is shut, the dip and how
  far the sound had recovered before the next hit, the loudness, the true peak and the exact length. Silence in gives silence out. The
  same seed gives the same file, byte for byte. Whether the pulse SUITS the song is for your ears: listen before you keep it.

WHAT IT NEVER DOES
  It never writes over a file or changes SRC, never uses a model, a sample or a loop that hypnomix did not make, never moves a
  part you played (it only shapes the level of the sound you give it), never generates correlated random timing drift, and never
  lets a pulse start with a click.
"""
import json
import math
import re
from pathlib import Path

import numpy as np

from hypnomix.core import dsp
from hypnomix.create import CreateError, audio, notes as N, out, params, rng as R, sheet as S
from hypnomix.create.params import Param
from hypnomix.create.timemap import TimeMap

SR_DRONE = 44100
MAX_MINUTES = 8.0
MIN_RAMP_S = 0.0005                    # no attack or release is shorter than this (half a millisecond)
SD_CAP_MS = 8.0                        # the most white jitter the chop may add (the feel module's own cap)
DRONE_PEAK_DB = -9.0                   # the drone is made to peak here before the gate
DRONE_XFADE_S = 0.35                   # a change of root is an equal-power crossfade this long
DRONE_EDGE_S = 0.02                    # the drone's own start and end fades
ROLE_WORDS = ("kick", "snare", "hat", "other")
MODE_TIMES = {"gate": ("3ms", "80ms", "120ms"), "pump": ("5ms", "0ms", "250ms"), "chop": ("2ms", "auto", "6ms")}
NOTE_RATES = (0.125, 0.25, 0.5)        # steps (in beats) that a swing moves: 1/32, 1/16, 1/8
PATTERN_ROWS = 16

PARAMS = {
    "mode": Param("gate", kind="choice", choices=("gate", "pump", "chop"),
                  help="gate: the sound speaks only on the chosen hits; pump: it ducks on each hit and swells back; "
                       "chop: a tremolo-chop on the song's grid and swing"),
    "trigger": Param("kick", kind="str",
                     help="which drum hits to follow: kick, snare, hat, other, a list like kick,snare, or all (gate and pump)"),
    "every": Param(1, 1, 32, 1, "int", "use only every Nth chosen hit (1 = all of them)"),
    "every_from": Param(1, 1, 32, 1, "int", "with --every N: start with this hit of each N (1 = the first)"),
    "bars": Param("", kind="str", help="only the hits (or steps) in these bars, like 5-8,13 (empty = the whole song)"),
    "min_strength": Param(0.0, 0.0, 1.0, 0.05, "float", "skip hits softer than this (0 = none; 1 is the hardest hit of its drum)"),
    "min_conf": Param(0.0, 0.0, 1.0, 0.05, "float", "skip hits the reader was less sure of than this"),
    "refractory": Param(20.0, 0.0, 500.0, 5.0, "float", "a hit this soon after the one before is the same trigger and is dropped", unit="ms"),
    "probability": Param(1.0, 0.0, 1.0, 0.05, "float", "the chance each chosen hit is used (1 = all; seeded, one stream per bar)"),
    "attack": Param("", kind="str", help="how fast the pulse opens (or the duck closes): 3ms, 0.01s or a note value like 1/32; empty = the mode's own"),
    "hold": Param("", kind="str", help="how long it stays open (or ducked): 80ms, 1/16 ...; empty = the mode's own"),
    "release": Param("", kind="str", help="how long it takes to close (or to recover from a duck): 120ms, 1/8 ...; empty = the mode's own"),
    "depth": Param(1.0, 0.0, 1.0, 0.05, "float", "how far the level falls between hits (gate, chop) or on a hit (pump): 1 is silence, 0 no effect"),
    "follow_strength": Param(0.5, 0.0, 1.0, 0.05, "float", "how much a hit's own strength sets how far it opens or ducks (0 = all equal)"),
    "lead": Param(0.0, 0.0, 50.0, 1.0, "float", "open or duck this much BEFORE each hit", unit="ms"),
    "fit_release": Param(True, kind="bool", help="pump: shorten a recovery that would not finish before the next hit"),
    "rate": Param("1/8", kind="str", help="chop: the step, a note value (1/4, 1/8, 1/16, 1/8t ...)"),
    "duty": Param(0.5, 0.1, 0.95, 0.05, "float", "chop: how much of each step the sound is open"),
    "swing": Param(0.0, 0.0, 0.75, 0.01, "float", "chop: where the off-beat eighth falls in the beat (0.5 straight, 0.667 triplet feel); 0 = the swing measured in the song"),
    "follow": Param("hat", kind="choice", choices=("hat", "kick", "snare", "other", "none"),
                    help="chop: whose measured timing the steps take (the offset at each position of the beat); none = on the grid"),
    "loose": Param(0.5, 0.0, 1.0, 0.05, "float", "chop: how much of the song's own looseness is added as white jitter (0 = none)"),
    "bpm": Param(0.0, 0.0, 400.0, 1.0, "float", "a steady tempo when there is no --sheet (for note values, bars, the grid and MIDI)", unit="BPM"),
    "start": Param(0.0, 0.0, 600.0, 0.01, "float", "with --bpm: the second the first beat falls on", unit="s"),
    "drums": Param("", kind="str", help="a drum recording to find the hits in, instead of the lead sheet's hit lists"),
    "drums_is_mix": Param(False, kind="bool", help="the --drums file is a full mix: take the drums out of it first (rougher)"),
    "sens": Param(0.5, 0.0, 1.0, 0.05, "float", "how sensitive the hit finder is for --drums"),
    "key": Param("", kind="str", help="the drone's key when there is no lead sheet, like 'A minor' (the root and fifth are used)"),
    "length": Param(0.0, 0.0, 480.0, 0.5, "float", "how long a drone is (0 = as long as the song, or the --drums file)", unit="s"),
    "drone_octave": Param(2, 0, 5, 1, "int", "the octave of the drone's root (2 puts A at 110 Hz)"),
    "drone_notes": Param("root-fifth", kind="choice", choices=("root-fifth", "root"), help="the drone holds the root and the fifth, or the root alone"),
    "drone_follow": Param("key", kind="choice", choices=("key", "chords"), help="the drone sits on the key's tonic (key) or on each chord's root (chords)"),
    "drone_bright": Param(0.45, 0.0, 1.0, 0.05, "float", "how much of the drone's upper octaves is in it (0 dark, 1 bright)"),
    "drone_move": Param(0.5, 0.0, 1.0, 0.05, "float", "how much the drone moves: slow changes of brightness and a slow beating of two copies"),
    "feed_notes": Param(False, kind="bool", help="also write the pattern as a MIDI file, a note on every trigger"),
    "feed_pitch": Param("root", kind="str", help="the pitch of the MIDI notes: root (of the chord at each trigger), key, a note name like C2, or a MIDI number"),
    "feed_octave": Param(2, 0, 6, 1, "int", "the octave the chord roots are placed in (2 puts C at MIDI 36)"),
    "envelope_file": Param(False, kind="bool", help="also write the control curve as an audio file (1 = open, 0 = shut)"),
    "level": Param(0.0, -30.0, 12.0, 0.5, "float", "move the result up or down", unit="dB"),
    "match_level": Param(False, kind="bool", help="bring the result back to the source's integrated loudness (off: gating keeps the open level)"),
    "bits": Param(24, 16, 32, 8, "int", "bit depth of the written audio: 16, 24 or 32 (32 is float)"),
}

PRESETS = {
    "gated-pad": {"mode": "gate", "trigger": "kick", "attack": "3ms", "hold": "120ms", "release": "180ms", "depth": 1.0,
                  "_desc": "the sound speaks for a moment on every kick and is silent between"},
    "snare-stabs": {"mode": "gate", "trigger": "snare", "attack": "2ms", "hold": "40ms", "release": "90ms", "depth": 1.0,
                    "_desc": "short stabs on the snare"},
    "hat-flutter": {"mode": "gate", "trigger": "hat", "attack": "1ms", "hold": "10ms", "release": "40ms", "depth": 0.9,
                    "follow_strength": 0.8, "_desc": "a fast flutter that follows the hats, a little level always left"},
    "pump-pad": {"mode": "pump", "trigger": "kick", "attack": "6ms", "hold": "0ms", "release": "280ms", "depth": 0.75,
                 "_desc": "the sound ducks on every kick and swells back before the next"},
    "deep-pump": {"mode": "pump", "trigger": "kick", "attack": "4ms", "hold": "20ms", "release": "1/8", "depth": 0.95,
                  "_desc": "a hard duck on the kick that recovers over an eighth note"},
    "chop-eighths": {"mode": "chop", "rate": "1/8", "duty": 0.5, "attack": "2ms", "release": "8ms", "depth": 1.0,
                     "_desc": "a tremolo-chop in eighth notes, on the song's own swing"},
    "chop-sixteenths": {"mode": "chop", "rate": "1/16", "duty": 0.55, "attack": "1ms", "release": "5ms", "depth": 0.9,
                        "_desc": "a fast tremolo-chop in sixteenths with a little level left in the gaps"},
    "triplet-chop": {"mode": "chop", "rate": "1/8t", "duty": 0.6, "depth": 1.0, "_desc": "a tremolo-chop in triplets"},
}


# ================================================================ small helpers
def _safe_stem(path):
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(path).stem).strip("._") or "audio"
    return s[:60]


_LEN = re.compile(r"^(\d+(?:\.\d+)?)(ms|s)?$")
_NOTE = re.compile(r"^(\d+)/(\d+)([dt]?)$")


def parse_len(text, flag):
    """'80ms' / '0.2s' / '1/16' / '1/8d' / '1/8t' / '' or 'auto' -> ("ms", x) | ("note", beats) | ("auto", 0)."""
    s = str(text).strip().lower().replace(" ", "")
    if s in ("", "auto"):
        return ("auto", 0.0)
    m = _NOTE.match(s)
    if m:
        num, den, k = int(m.group(1)), int(m.group(2)), m.group(3)
        if num < 1 or den not in (1, 2, 4, 8, 16, 32, 64):
            raise CreateError(f"{flag} {text!r} is not a note value (use 1/4, 1/8, 1/16, 1/32, 3/16 ...; add d for dotted or t for triplet)")
        return ("note", 4.0 * num / den * (1.5 if k == "d" else 2.0 / 3.0 if k == "t" else 1.0))
    m = _LEN.match(s)
    if m:
        v = float(m.group(1))
        if m.group(2) == "s":
            v *= 1000.0
        if v > 5000.0:
            raise CreateError(f"{flag} {text!r} is longer than 5 seconds")
        return ("ms", v)
    raise CreateError(f"{flag} wants a time like 80ms or 0.2s, or a note value like 1/16 (1/8d dotted, 1/8t triplet), not {text!r}")


def parse_roles(text):
    words = [w for w in re.split(r"[,+\s]+", str(text).strip().lower()) if w]
    if not words:
        raise CreateError("--trigger is empty: kick, snare, hat, other, a list like kick,snare, or all")
    roles = []
    for w in words:
        if w == "all":
            roles += [r for r in ROLE_WORDS if r not in roles]
        elif w in ROLE_WORDS:
            if w not in roles:
                roles.append(w)
        else:
            raise CreateError(f"--trigger {w!r} is not a drum: kick, snare, hat, other, a list like kick,snare, or all")
    return roles


def parse_bars(text):
    if not str(text).strip():
        return None
    try:
        return set(out.parse_lock(text))
    except CreateError as e:
        raise CreateError(str(e).replace("--lock", "--bars"))


def feed_pitch_spec(text):
    s = str(text).strip()
    if s.lower() in ("root", "key"):
        return s.lower()
    if re.match(r"^\d+$", s):
        p = int(s)
        if not 0 <= p <= 127:
            raise CreateError("--feed-pitch as a number is a MIDI note, 0 to 127")
        return p
    try:
        p = N.midi_pitch(s)
    except ValueError:
        raise CreateError(f"--feed-pitch {text!r} is not root, key, a note name like C2, or a MIDI number")
    if not 0 <= p <= 127:
        raise CreateError(f"--feed-pitch {text!r} is outside the MIDI range")
    return p


def dur_seconds(spec, beats, tm):
    """A length spec at each of `beats` -> seconds (an array)."""
    kind, v = spec
    b = np.asarray(beats, float)
    if kind == "ms":
        return np.full(b.shape, v / 1000.0)
    return np.asarray(tm.sec(b + v), float) - np.asarray(tm.sec(b), float)


def make_grid(sheet, tm, n_sec):
    """The bars: the lead sheet's own, or steady bars of the tempo's meter for as long as the audio runs."""
    if sheet is not None:
        return S.grid(sheet)
    bpb = tm.beats_per_bar
    if hasattr(bpb, "__len__"):
        return N.BarGrid(list(bpb)).follow_tempo(tm)
    return N.BarGrid(float(bpb), n_bars=int(math.ceil(max(float(tm.beat(n_sec)), 1.0) / float(bpb))) + 2).follow_tempo(tm)


def limit_report(values, keys):
    """Make the 'Settings' block of the report list only what the person (or the preset) set, plus `keys`."""
    shown = set(values.given) | set(values.from_preset) | set(keys)
    full = values.report

    def report(only=None):
        return full(only=shown) + ([] if values.preset else ["  (every other option is at its default)"])
    values.report = report


# ================================================================ triggers
class Trigs:
    """The chosen hits (or grid steps) as arrays: time in seconds, beat (nan when no tempo), strength 0..1, which drum, the offset
    that was added to the grid position (ms), the bar and the beat in the bar (0 when unknown)."""

    def __init__(self, t, beat, srel, role, off_ms):
        self.t = np.asarray(t, float).reshape(-1)
        n = len(self.t)
        self.beat = np.asarray(beat, float).reshape(-1) if len(np.atleast_1d(beat)) == n else np.full(n, np.nan)
        self.srel = np.asarray(srel, float).reshape(-1)
        self.role = list(role)
        self.off_ms = np.asarray(off_ms, float).reshape(-1)
        self.bar = np.zeros(n, int)
        self.bib = np.full(n, np.nan)
        self.conf = np.ones(n)

    def __len__(self):
        return len(self.t)

    def pick(self, idx):
        idx = np.asarray(idx, int)
        o = Trigs(self.t[idx], self.beat[idx], self.srel[idx], [self.role[i] for i in idx], self.off_ms[idx])
        o.bar, o.bib, o.conf = self.bar[idx], self.bib[idx], self.conf[idx]
        return o

    def sorted(self):
        return self.pick(np.argsort(self.t, kind="stable"))

    def place(self, grid):
        """Fill in the bar and the beat inside it from a BarGrid."""
        for i, b in enumerate(self.beat):
            if np.isfinite(b):
                self.bar[i], self.bib[i] = grid.locate(float(b))
        return self


def _rel_strength(vals):
    v = np.asarray(vals, float)
    if not len(v):
        return v
    ref = float(np.percentile(v, 95)) if len(v) >= 8 else float(v.max())
    return np.clip(v / ref, 0.0, 1.0) if ref > 0 else np.ones(len(v))


def hits_from_sheet(sheet, tm, roles):
    """The sheet's hits of these drums, at the time they were PLAYED (grid position + measured offset)."""
    parts = []
    for role in roles:
        lst = S.hits(sheet, role)
        if not lst:
            continue
        beats = np.array([h["beat"] for h in lst], float)
        off = np.array([float(h.get("offset_ms", 0.0)) for h in lst], float)
        st = np.array([float(h.get("strength", 0.7)) for h in lst], float)
        tr = Trigs(np.asarray(tm.sec(beats), float) + off / 1000.0, beats, _rel_strength(st), [role] * len(lst), off)
        tr.conf = np.array([float(h.get("conf", 1.0)) for h in lst], float)
        parts.append(tr)
    return _join(parts)


def _join(parts):
    if not parts:
        return None
    o = Trigs(np.concatenate([p.t for p in parts]), np.concatenate([p.beat for p in parts]), np.concatenate([p.srel for p in parts]),
              sum([p.role for p in parts], []), np.concatenate([p.off_ms for p in parts]))
    o.conf = np.concatenate([p.conf for p in parts])
    o.bar = np.concatenate([p.bar for p in parts])
    o.bib = np.concatenate([p.bib for p in parts])
    return o.sorted()


def hits_from_audio(path, roles, tm, sens, is_mix):
    """Hits found in a drum recording: (Trigs or None, seconds of the file, plain notes)."""
    from hypnomix.create import feel as FEEL
    y, sr = audio.load(path, mono=True, dtype=np.float64)
    y = y[:, 0]
    seconds = len(y) / float(sr)
    if seconds < 0.5:
        raise CreateError(f"{Path(path).name} is shorter than half a second: there are no hits to find")
    if not np.any(np.abs(y) > 1e-6):
        raise CreateError(f"{Path(path).name} is silent: there are no hits to find")
    notes = []
    if is_mix:
        y, sr = FEEL._percussive(y, sr)
        sens = min(sens, FEEL.MIX_SENSITIVITY)
        notes.append("the drums were taken out of the mix before the hits were found: only the clear ones are used")
    found = FEEL.classify_hits(y, sr, sens)
    parts = []
    for role in roles:
        lst = found.get(role) or []
        if not lst:
            continue
        t = np.array([h["t"] for h in lst], float)
        a = np.array([h["a"] for h in lst], float)
        beats = np.asarray(tm.beat(t), float) if tm is not None else np.full(len(t), np.nan)
        tr = Trigs(t, beats, _rel_strength(a), [role] * len(t), np.zeros(len(t)))
        tr.conf = np.array([float(h["conf"]) for h in lst], float)
        parts.append(tr)
    return _join(parts), seconds, notes


def choose(tr, v, bars):
    """The deterministic part of the choice (strength, sureness, refractory, bars, every Nth): (Trigs, {step: count})."""
    counts = {"found": len(tr)}
    keep = (tr.srel >= v["min_strength"] - 1e-12) & (tr.conf >= v["min_conf"] - 1e-12)
    tr = tr.pick(np.nonzero(keep)[0])
    counts["after_strength"] = len(tr)
    if len(tr) and v["refractory"] > 0:
        idx, last = [], -1e9
        srel = tr.srel.copy()
        for i in range(len(tr)):
            if tr.t[i] - last >= v["refractory"] / 1000.0:
                idx.append(i)
                last = tr.t[i]
            else:
                srel[idx[-1]] = max(srel[idx[-1]], srel[i])
        tr.srel = srel
        tr = tr.pick(idx)
    counts["after_refractory"] = len(tr)
    if bars is not None and len(tr):
        tr = tr.pick(np.nonzero([int(b) in bars for b in tr.bar])[0])
    counts["after_bars"] = len(tr)
    if v["every"] > 1 and len(tr):
        k = np.arange(len(tr))
        tr = tr.pick(np.nonzero((k - (v["every_from"] - 1)) % v["every"] == 0)[0])
    counts["after_every"] = len(tr)
    return tr, counts


def thin(tr, probability, seed, take):
    """A chance for each hit, one seeded stream per bar (a locked bar keeps its own pattern when the others are made again)."""
    if probability >= 1.0 or not len(tr):
        return tr
    keep = np.ones(len(tr), bool)
    for bar in sorted(set(int(b) for b in tr.bar)):
        ids = np.nonzero(tr.bar == bar)[0]
        u = R.rng(seed, take, bar, "pulse-chance").random(len(ids))
        keep[ids] = u < probability
    return tr.pick(np.nonzero(keep)[0])


# ================================================================ the chop's grid
def parse_rate(text):
    kind, v = parse_len(text, "--rate")
    if kind != "note":
        raise CreateError(f"--rate {text!r} must be a note value like 1/8, 1/16 or 1/8t")
    return v


def song_swing(sheet, role_feel_name, measured_role):
    """(swing, words): the swing the song's own drums were measured to play."""
    roles = (sheet.get("feel") or {}).get("roles") or {}
    r, ok = S.feel_role(sheet, role_feel_name) if role_feel_name != "none" else ({}, False)
    if ok and r.get("swing", 0.5) > 0:
        return float(r["swing"]), f"{role_feel_name} swing {r['swing']:.3f}, measured in the song"
    vals = [(float(x["swing"]), int(x.get("n", 0))) for k, x in roles.items() if k in ROLE_WORDS and x.get("n", 0) > 0 and "swing" in x]
    if vals:
        w = sum(n for _, n in vals)
        s = sum(a * n for a, n in vals) / float(w)
        return float(s), f"swing {s:.3f}, the average of the drums measured in the song"
    return 0.5, "straight: no swing was measured in this song"


def grid_triggers(tm, grid, sheet, v, n_sec, rate, swing, rf, measured, jitter_sd, seed, take):
    """Chop steps: one pulse per `rate` beats through the song, swung and placed the way the song's players sit."""
    b_first = max(float(tm.beat(0.0)), 0.0)
    b_last = float(tm.beat(n_sec))
    bar0, _ = grid.locate(b_first)
    bar1, _ = grid.locate(max(b_last - 1e-9, b_first))
    swing_on = abs(swing - 0.5) > 1e-6 and any(abs(rate - r) < 1e-9 for r in NOTE_RATES)
    tmpl = rf.get("vel_template") if measured else None
    vmax = float(max(tmpl)) if tmpl and max(tmpl) > 0 else 0.0
    vtyp = float(np.mean([x for x in tmpl if x and x > 0])) if vmax > 0 else 0.0       # a slot with no hits is read as a typical one
    T, B, SR_, OFF = [], [], [], []
    for bar in range(bar0, bar1 + 1):
        g = R.rng(seed, take, bar, "pulse-chop")
        length = grid.length(bar)
        k = int(math.floor(length / rate + 1e-9))
        triplet_bar = sheet is not None and 1 <= bar <= len(sheet["bars"]) and sheet["bars"][bar - 1].get("grid") in ("8t", "16t")
        straight = [j * rate for j in range(k)]                    # where each step is on the straight grid (the song's slots are read here)
        bibs = []
        for pos in straight:
            if swing_on and not triplet_bar:
                whole = math.floor(pos + 1e-9)
                pos = whole + S.swung(pos - whole, swing)
            bibs.append(pos)
        jit = R.jitter_ms(g, len(bibs), jitter_sd, SD_CAP_MS) if jitter_sd > 0 else np.zeros(len(bibs))
        for j, pos in enumerate(bibs):
            beat = grid.start(bar) + pos
            if beat < b_first - 1e-9 or beat >= b_last - 1e-9:
                continue
            off = (S.feel_offset_ms(rf, straight[j]) if measured else 0.0) + float(jit[j])
            sr_ = 1.0
            if vmax > 0:
                vv = S.feel_velocity(rf, straight[j], default=vtyp)
                sr_ = min(1.0, max(0.0, (vv if vv > 0 else vtyp) / vmax))
            T.append(float(tm.sec(beat)) + off / 1000.0)
            B.append(beat)
            SR_.append(sr_)
            OFF.append(off)
    tr = Trigs(T, B, SR_, ["grid"] * len(T), OFF)
    return tr.place(grid)


# ================================================================ the envelope
def _shape(tau, a, h, r):
    s = np.zeros(tau.shape)
    m = (tau >= 0) & (tau < a)
    s[m] = 0.5 - 0.5 * np.cos(math.pi * tau[m] / a)
    m = (tau >= a) & (tau < a + h)
    s[m] = 1.0
    m = (tau >= a + h) & (tau < a + h + r)
    s[m] = 0.5 + 0.5 * np.cos(math.pi * (tau[m] - a - h) / r)
    return s


def build_envelope(n, sr, t, att, hold, rel, amp, mode, floor=0.0, lead_s=0.0):
    """The control curve, `n` samples, 1 = fully open (gate, chop) or fully up (pump).

    Each trigger makes one pulse shape: a raised-cosine rise over `att`, a hold, a raised-cosine fall over `rel` (the shape starts
    `lead_s` before the trigger time `t`). A gate puts floor + (amp - floor) * shape on a base of `floor` (the highest of the pulses
    that overlap wins); a pump puts 1 - amp * shape on a base of 1 (the deepest wins). Everything outside a pulse is exactly the base."""
    pump = mode == "pump"
    env = np.full(int(n), 1.0 if pump else float(floor), np.float64)
    for i in range(len(t)):
        a, h, r = float(att[i]), float(hold[i]), float(rel[i])
        start = float(t[i]) - lead_s
        i0 = max(0, int(math.floor(start * sr)))
        i1 = min(int(n), int(math.ceil((start + a + h + r) * sr)) + 1)
        if i1 <= i0:
            continue
        tau = np.arange(i0, i1) / float(sr) - start
        s = _shape(tau, a, h, r)
        if pump:
            np.minimum(env[i0:i1], 1.0 - float(amp[i]) * s, out=env[i0:i1])
        else:
            np.maximum(env[i0:i1], floor + (max(float(amp[i]), floor) - floor) * s, out=env[i0:i1])
    return env


def durations(tr, specs, tm, v, mode, rate):
    """Attack, hold and release (seconds, one per trigger) from the specs; (att, hold, rel, how many recoveries were cut short)."""
    n = len(tr)
    a_sp, h_sp, r_sp = specs
    beats = tr.beat

    def one(sp):
        return dur_seconds(sp, beats, tm) if sp[0] == "note" else np.full(n, sp[1] / 1000.0)

    att = np.maximum(one(a_sp), MIN_RAMP_S)
    rel = np.maximum(one(r_sp), MIN_RAMP_S)
    if h_sp[0] == "auto":
        step = dur_seconds(("note", rate), beats, tm) if mode == "chop" else np.full(n, 0.08)
        on = v["duty"] * step if mode == "chop" else step
        k = np.minimum(1.0, on / (att + rel))
        att, rel = np.maximum(att * k, 1e-4), np.maximum(rel * k, 1e-4)
        hold = np.maximum(on - att - rel, 0.0)
    else:
        hold = np.maximum(one(h_sp), 0.0)
    cut = 0
    if mode == "pump" and v["fit_release"] and n > 1:
        gap = np.diff(tr.t)
        room = 0.95 * gap - att[:-1] - hold[:-1]
        short = room < rel[:-1] - 1e-9
        cut = int(short.sum())
        rel[:-1] = np.where(short, np.maximum(room, MIN_RAMP_S), rel[:-1])
    return att, hold, rel, cut


def measure_envelope(env, sr, tr, att, hold, rel, amp, mode, floor, lead_s):
    """What the control curve does against its triggers, measured from the curve itself."""
    n = len(env)
    info = {"triggers": int(len(tr)), "no_effect": False}
    if (mode == "pump" and not np.any(np.asarray(amp, float) > 1e-9)) or (mode != "pump" and floor >= 1.0 - 1e-9):
        # depth 0: the curve is 1 everywhere, so there is nothing to time and nothing is shut
        info.update(no_effect=True, shut_share=0.0, half_open_ms_min=None, half_open_ms_max=None, half_open_checked=0)
        if mode == "pump":
            info.update(recovered=0, checked=0, worst_left_pct=0.0, deepest_dip=0.0, deepest_dip_db=0.0)
        return info
    if mode == "pump":
        left, rec, dip = [], 0, []
        for i in range(len(tr)):
            if i + 1 >= len(tr):
                continue
            j = int(math.floor((tr.t[i + 1] - lead_s) * sr)) - 1
            if not 0 <= j < n or amp[i] <= 1e-9:
                continue
            remaining = (1.0 - env[j]) / float(amp[i])
            left.append(remaining)
            rec += remaining <= 0.01
        for i in range(len(tr)):
            a = int(math.floor((tr.t[i] - lead_s) * sr))
            z = min(n, a + int((att[i] + hold[i] + 0.05) * sr) + 2)
            if 0 <= a < z:
                dip.append(1.0 - float(env[a:z].min()))
        info.update(recovered=int(rec), checked=int(len(left)), worst_left_pct=float(100 * max(left)) if left else 0.0,
                    deepest_dip=float(max(dip)) if dip else 0.0, deepest_dip_db=float(20 * math.log10(max(1.0 - max(dip), 1e-6))) if dip else 0.0)
        info["shut_share"] = 0.0
        return info
    half_lags, tops = [], []
    for i in range(len(tr)):
        start = tr.t[i] - lead_s
        a = int(math.floor(start * sr))
        if not 0 < a < n:
            continue
        mid = floor + 0.5 * (max(float(amp[i]), floor) - floor)
        if env[a - 1] >= mid:
            continue                                         # the one before is still open: a half-way crossing cannot be told
        z = min(n, a + int((att[i] + hold[i]) * sr) + 3)
        seg = env[a:z]
        j = np.nonzero(seg >= mid)[0]
        if len(j):
            half_lags.append(((a + int(j[0])) / float(sr) - tr.t[i]) * 1000.0)
    info["half_open_ms_min"] = float(min(half_lags)) if half_lags else 0.0
    info["half_open_ms_max"] = float(max(half_lags)) if half_lags else 0.0
    info["half_open_checked"] = len(half_lags)
    info["shut_share"] = float(np.mean(env <= floor + 1e-9))
    return info


# ================================================================ the drone
def drone_segments(sheet, tm, v, key_text, n_sec):
    """[(sec0, sec1, tonic pc)]: where the drone sits, merged where the root does not change."""
    if sheet is None:
        if not str(key_text).strip():
            raise CreateError("a drone needs a key: give --sheet PATH (the key and chords of the song) or --key 'A minor'")
        k = S.parse_key(key_text)
        return [(0.0, n_sec, k["tonic"])], f"the key {k['name']} (typed)"
    segs = []
    if v["drone_follow"] == "chords":
        last = None
        spans = S.chord_spans(sheet)
        for b0, b1, ch in spans:
            pc = ch.get("root_pc")
            if pc is None:
                pc = last if last is not None else S.key_at(sheet, 1)["tonic"]
            segs.append((float(tm.sec(b0)), float(tm.sec(b1)), int(pc)))
            last = int(pc)
        what = "the chord roots of the lead sheet"
        if not any(c.get("root_pc") is not None for _, _, c in spans):
            segs = []
    if not segs:
        what = "the key of the lead sheet"
        for b in sheet["bars"]:
            pc = int(S.key_at(sheet, b["n"])["tonic"])
            segs.append((float(tm.sec(b["beat0"])), float(tm.sec(b["beat0"] + b["beats"])), pc))
        if v["drone_follow"] == "chords":
            what = "the key of the lead sheet (it holds no chords)"
    merged = []
    for s0, s1, pc in segs:
        if merged and merged[-1][2] == pc:
            merged[-1] = (merged[-1][0], s1, pc)
        else:
            merged.append((s0, s1, pc))
    merged[0] = (0.0, merged[0][1], merged[0][2])
    merged[-1] = (merged[-1][0], max(n_sec, merged[-1][1]), merged[-1][2])
    return merged, what


def _drone_chunk(t, f0, v, ph):
    """One chunk of the drone for the times `t` (seconds): (n, 2). All the movement is a few steady sine curves."""
    move, bright = float(v["drone_move"]), float(v["drone_bright"])
    fifth = v["drone_notes"] == "root-fifth"
    voices = [(f0, 4, 1.0)] + ([(f0 * 2.0 ** (7.0 / 12.0), 3, 0.45)] if fifth else [])
    D = 1.0 + 4.0 * move                                      # cents of beating (at most 5)
    kc = math.log(2.0) / 1200.0
    L = np.zeros(len(t))
    Rr = np.zeros(len(t))
    two_pi = 2.0 * math.pi
    ctrl = np.arange(0, len(t) + 441, 441)
    tc = t[0] + ctrl / float(SR_DRONE)
    for vi, (f, nh, vamp) in enumerate(voices):
        r_dA, r_dB, r_br, r_lv = ph["rate"][vi]
        p_dA, p_dB, p_br, p_lv = ph["phase"][vi]
        level = vamp * (1.0 + 0.35 * move * np.sin(two_pi * r_lv * t + p_lv)) if vi else vamp
        # slowly changing brightness: the roll-off of the octaves, from the time of each control point
        slope_c = (1.4 - 1.0 * bright) + 0.45 * move * np.sin(two_pi * r_br * tc + p_br)
        sig_A = np.zeros(len(t))
        sig_B = np.zeros(len(t))
        intA = D * (0.65 * t - 0.35 / (two_pi * r_dA) * (np.cos(two_pi * r_dA * t + p_dA) - math.cos(p_dA)))
        intB = -D * (0.65 * t - 0.35 / (two_pi * r_dB) * (np.cos(two_pi * r_dB * t + p_dB) - math.cos(p_dB)))
        for j in range(nh):
            h = 2.0 ** j
            fh = f * h
            if fh > 0.45 * SR_DRONE:
                continue
            amp = np.interp(np.arange(len(t)), ctrl, h ** (-slope_c))
            sig_A += amp * np.sin(two_pi * fh * (t + kc * intA) + ph["p0"][vi][j])
            sig_B += amp * np.sin(two_pi * fh * (t + kc * intB) + ph["p0"][vi][j] + 1.3)
        L += level * (0.65 * sig_A + 0.35 * sig_B)
        Rr += level * (0.35 * sig_A + 0.65 * sig_B)
    return np.stack([L, Rr], axis=1)


def render_drone(n, segs, v, seed, take):
    g = R.rng(seed, take, 0, "pulse-drone")
    ph = {"rate": [], "phase": [], "p0": []}
    for _ in range(2):
        ph["rate"].append(g.uniform(0.04, 0.17, 4))
        ph["phase"].append(g.uniform(0.0, 2.0 * math.pi, 4))
        ph["p0"].append(g.uniform(0.0, 2.0 * math.pi, 4))
    out_ = np.zeros((n, 2))
    xf = int(DRONE_XFADE_S * SR_DRONE)
    for k, (s0, s1, pc) in enumerate(segs):
        a = int(round(s0 * SR_DRONE)) - (xf // 2 if k > 0 else 0)
        b = int(round(s1 * SR_DRONE)) + (xf // 2 if k < len(segs) - 1 else 0)
        a, b = max(a, 0), min(b, n)
        if b <= a:
            continue
        midi = 12 * (int(v["drone_octave"]) + 1) + int(pc)
        f0 = 440.0 * 2.0 ** ((midi - 69) / 12.0)
        for c0 in range(a, b, 1 << 19):
            c1 = min(b, c0 + (1 << 19))
            t = np.arange(c0, c1) / float(SR_DRONE)
            w = np.ones(c1 - c0)
            if k > 0:
                fi = max(0, min(xf, b - a) - max(0, c0 - a))
                fi = min(fi, c1 - c0)
                if fi > 0 and c0 < a + xf:
                    w[:fi] *= audio.fade_curve(min(xf, b - a), "in")[c0 - a:c0 - a + fi]
            if k < len(segs) - 1:
                m0 = max(c0, b - min(xf, b - a))
                if m0 < c1:
                    fo = audio.fade_curve(min(xf, b - a), "out")
                    w[m0 - c0:] *= fo[m0 - (b - min(xf, b - a)):m0 - (b - min(xf, b - a)) + (c1 - m0)]
            out_[c0:c1] += _drone_chunk(t, f0, v, ph) * w[:, None]
    e = min(n // 2, int(DRONE_EDGE_S * SR_DRONE))
    if e > 1:
        out_[:e] *= audio.fade_curve(e, "in")[:, None]
        out_[n - e:] *= audio.fade_curve(e, "out")[:, None]
    top = float(np.max(np.abs(out_))) if n else 0.0
    if top > 0:
        out_ *= 10.0 ** (DRONE_PEAK_DB / 20.0) / top
    return out_.astype(np.float32)


def drone_info(v):
    D = 1.0 + 4.0 * v["drone_move"]
    return (f"the drone moves by steady slow sine curves only: its brightness changes over about {1 / 0.17:.0f} to {1 / 0.04:.0f} s, and "
            f"two copies beat against each other up to {D:.1f} cents apart")


# ================================================================ the MIDI
def feed_part(tr, att, hold, rel, lv, tm, sheet, v, spec):
    """The pattern as notes: start at the time the trigger was played, as long as the gate is open (for a pump: as long as the duck lasts,
    down and back up), velocity from its level."""
    notes = []
    key_pc = None
    fallbacks = 0
    for i in range(len(tr)):
        beat_t = float(tm.beat(tr.t[i]))
        if isinstance(spec, int):
            pitch = spec
        else:
            pc = None
            if sheet is not None:
                if spec == "root":
                    c = S.chord_at(sheet, max(float(tr.beat[i]) if np.isfinite(tr.beat[i]) else beat_t, 0.0))
                    pc = c.get("root_pc")
                if pc is None:
                    pc = S.key_at(sheet, max(int(tr.bar[i]) if tr.bar[i] else 1, 1))["tonic"]
                    fallbacks += spec == "root"
            else:
                if key_pc is None:
                    if not str(v["key"]).strip():
                        raise CreateError("--feed-pitch root needs the song's chords: give --sheet PATH, or --key, or a note name like C2")
                    key_pc = S.parse_key(v["key"])["tonic"]
                pc = key_pc
            pitch = 12 * (int(v["feed_octave"]) + 1) + int(pc)
        open_s = max(att[i] + hold[i] + (rel[i] if v["mode"] == "pump" else 0.0), 0.03)
        length = float(tm.beat(tr.t[i] + open_s)) - beat_t
        vel = int(round(min(127, max(1, 30 + 97 * float(lv[i])))))
        notes.append(N.Note(max(beat_t, 0.0), max(length, 1.0 / 48), pitch, vel))
    notes = N.deoverlap(notes, "same_pitch")
    return N.Part("pulse", "keys", notes, {"generator": "pulse", "mode": v["mode"]}), fallbacks


# ================================================================ lock
def _previous_wav(run):
    p = run.previous()
    if p is None:
        return None
    for t in p["manifest"].get("takes", []):
        if t["n"] == p["take"]:
            for f in t["files"]:
                if f["kind"] == "wav" and (p["folder"] / f["name"]).is_file() and not f["name"].endswith(".envelope.wav"):
                    return p["folder"] / f["name"], p["take"]
    return None


def lock_setup(run, sr, n_out):
    if not run.lock:
        return None
    if run.sheet is None:
        raise CreateError("--lock names bars of the song, so it needs its lead sheet: give --sheet PATH")
    try:
        run.need_lock_source()
    except CreateError:
        pass                                           # the audio is what is kept; the notes are put back below when there are some
    if not run.writing:
        raise CreateError("--lock keeps bars from the previous take written in --out: give --out DIR (the same folder as before)")
    prev = _previous_wav(run)
    if prev is None:
        raise CreateError(f"--lock found no earlier hypnomix pulse run with a take in {run.out.name}: make one first with "
                          f"--out, then lock the bars you like")
    base = audio.as_stereo(audio.load(prev[0], sr=sr, dtype=np.float32)[0])
    if len(base) != n_out:
        raise CreateError(f"--lock needs the earlier take to have the same length as this one ({len(base)} and {n_out} samples): "
                          f"keep the same settings that change the length")
    return base, prev[0].with_name(prev[0].name[:-len(".wav")] + ".pattern.json")


def locked_pattern(tr, lv, lock, pattern_path):
    """(Trigs, levels, kept): what is heard in the locked bars is the earlier take, so the triggers there are the earlier take's own
    (read from its pattern file), not this take's random choices. Without that file the locked bars are left out (kept = False)."""
    inside = np.array([int(b) in lock for b in tr.bar], bool)
    here = tr.pick(np.nonzero(~inside)[0])
    here.srel = np.asarray(lv, float)[~inside]
    old = []
    ok = False
    try:
        data = json.loads(Path(pattern_path).read_text(encoding="utf-8"))
        ok = True
        old = [r for r in data.get("triggers", []) if r.get("bar") in lock]
    except (OSError, ValueError):
        pass
    if old:
        t = Trigs([r["sec"] for r in old], [r["beat"] if r.get("beat") is not None else np.nan for r in old], [r["level"] for r in old],
                  [r.get("drum", "") for r in old], [r.get("offset_ms", 0.0) for r in old])
        t.bar = np.array([int(r["bar"]) for r in old], int)
        t.bib = np.array([r["beat_in_bar"] if r.get("beat_in_bar") is not None else np.nan for r in old], float)
        t.conf = np.ones(len(old))
        both = _join([here, t]) if len(here) else t.sorted()
    else:
        both = here
    return both, np.asarray(both.srel, float), ok


def keep_locked_audio(new, base, tm, sr, bars, n_bars, fade_ms=10.0):
    """`base` put back over the locked bars of `new`: exactly base inside, short equal-power fades just outside."""
    res = np.array(new, copy=True)
    runs, cur = [], []
    for b in sorted(set(bars)):
        if cur and b == cur[-1] + 1:
            cur.append(b)
        else:
            if cur:
                runs.append((cur[0], cur[-1]))
            cur = [b]
    if cur:
        runs.append((cur[0], cur[-1]))
    f = max(1, int(round(fade_ms / 1000.0 * sr)))
    last = len(res)
    for b0, b1 in runs:
        a, z = audio.bars_to_samples(tm, b0, b1, sr, n_bars)
        a, z = max(0, min(a, last)), max(0, min(z, last))
        if z <= a:
            continue
        res[a:z] = base[a:z]
        fa = min(f, a)
        if fa > 0:
            res[a - fa:a] = base[a - fa:a] * audio.fade_curve(fa, "in")[:, None] + new[a - fa:a] * audio.fade_curve(fa, "out")[:, None]
        fz = min(f, last - z)
        if fz > 0:
            res[z:z + fz] = base[z:z + fz] * audio.fade_curve(fz, "out")[:, None] + new[z:z + fz] * audio.fade_curve(fz, "in")[:, None]
    return res


# ================================================================ the report
def choice_line(counts, mode, v, take):
    """One line: how many were found and what each choice left out (only the choices that left something out)."""
    prev, parts = counts["found"], []
    for key, words in (("after_strength", "skipped for strength or sureness"), ("after_refractory", "dropped for coming too soon after another"),
                       ("after_bars", "outside the chosen bars"), ("after_every", f"left out by --every {v['every']}")):
        if counts[key] != prev:
            parts.append(f"{prev - counts[key]} {words}")
        prev = counts[key]
    if counts["used"] != prev:
        parts.append(f"{prev - counts['used']} left out by chance (take {take}, --probability {v['probability']:g})")
    what = "grid steps" if mode == "chop" else "hits"
    return f"Choice: {counts['found']} {what}" + ("; " + ", ".join(parts) if parts else "") + f"; {counts['used']} used"


def _glyph(level):
    return "X" if level >= 0.85 else "x" if level >= 0.55 else "o"


CELL_TRIES = (4, 3, 8, 6, 10, 12)       # cells to the beat, tried in this order: sixteenths, thirds, thirty-seconds, sixths, tenths, twelfths
CELL_FIT = 0.12                          # a trigger fits a row when it is within this much of a cell of its place


def _cells_for(bib, length):
    """(cells to the beat, fits): the coarsest row in which every trigger of the bar sits on a cell (or the finest that keeps them apart)."""
    bib = np.asarray(bib, float)
    if not len(bib):
        return 4, True
    for per in CELL_TRIES:
        x = bib * per
        if float(np.max(np.abs(x - np.round(x)))) <= CELL_FIT:
            return per, True
    for per in CELL_TRIES:
        k = np.round(bib * per).astype(int)
        if len(set(k.tolist())) == len(k):
            return per, False
    return CELL_TRIES[-1], False


def _step_words(per):
    return {4: "a sixteenth", 3: "a third of a beat"}.get(per, f"1/{per} of a beat")


def pattern_lines(tr, lv, grid, max_rows=PATTERN_ROWS):
    """The pulse pattern bar by bar: a row of steps, X hard, x medium, o soft. The step is a sixteenth unless the bar's triggers
    need a finer or a triplet row (the row says so), and a row that cannot hold them exactly says it is approximate."""
    if not len(tr) or not np.isfinite(tr.bib).any():
        return []
    bars = sorted(set(int(b) for b in tr.bar[np.isfinite(tr.bib)]))
    lines = []
    first = bars[0]
    last = bars[-1]
    shown = 0
    used, approx = set(), False
    for bar in range(first, last + 1):
        if shown >= max_rows:
            lines.append(f"  ... {last - bar + 1} more bar{'s' if last - bar + 1 != 1 else ''} (the pattern file has every trigger)")
            break
        ids = np.nonzero(tr.bar == bar)[0]
        length = grid.length(bar)
        bib = tr.bib[ids]
        per, fits = _cells_for(bib, length)
        used.add(per)
        approx = approx or not fits
        cells = int(round(length * per))
        row = ["."] * max(cells, 1)
        for i in ids:
            k = int(round(tr.bib[i] * per))
            if 0 <= k < len(row):
                g = _glyph(lv[i])
                if row[k] == "." or g < row[k]:
                    row[k] = g
        text = "|".join("".join(row[j:j + per]) for j in range(0, len(row), per))
        tag = "" if per == 4 else f"  (a step is {_step_words(per)})"
        lines.append(f"  bar {bar:>3} |{text}|  {len(ids)} trigger{'s' if len(ids) != 1 else ''}" + tag + ("  (approximate)" if not fits else ""))
        shown += 1
    steps = " or ".join(_step_words(p) for p in sorted(used, key=lambda x: (x != 4, x)))
    lines.append(f"  (X hard, x medium, o soft; one step is {steps}"
                 + ("; where swing puts a trigger between steps it is shown at the nearest one" if approx else "") + ")")
    return lines


def time_lines(tr, lv, max_rows=24):
    lines = []
    for i in range(min(len(tr), max_rows)):
        lines.append(f"  {tr.t[i]:8.3f} s  {tr.role[i]:<6} level {lv[i]:.2f}")
    if len(tr) > max_rows:
        lines.append(f"  ... {len(tr) - max_rows} more (the pattern file has every trigger)")
    return lines


def med(x):
    return float(np.median(x)) if len(x) else 0.0


def _mode_words(v, mode, times, att, hold, rel, depth):
    a, h, r = (med(x) * 1000.0 for x in (att, hold, rel))
    if depth <= 0:
        return f"{mode}: no effect (--depth 0): the sound is untouched"
    if mode == "pump":
        return (f"pump: the sound ducks by {depth * 100:.0f}% on each hit (down in {a:.1f} ms, held {h:.0f} ms, back over {r:.0f} ms)")
    if mode == "chop":
        return (f"chop: a pulse every {v['rate']} on the song's grid, {v['duty'] * 100:.0f}% of each step open (opens in {a:.1f} ms, "
                f"open {h:.0f} ms, closes in {r:.1f} ms); between pulses the level falls by {depth * 100:.0f}%")
    return (f"gate: the sound opens on each hit (in {a:.1f} ms), stays open {h:.0f} ms and closes in {r:.0f} ms; between hits the level "
            f"falls by {depth * 100:.0f}%" + (" (silence)" if depth >= 0.999 else ""))


def unused_notes(v, mode, has_src, has_sheet, rate):
    """Plain sentences naming the options the person typed that this run does not use (nothing is silently accepted)."""
    given = set(v.given)
    flag = lambda names: ", ".join("--" + n.replace("_", "-") for n in names)
    groups = []

    def add(why, names):
        hit = [n for n in names if n in given]
        if hit:
            groups.append(f"not used {why}: {flag(hit)} (ignored)")
    if mode == "chop":
        add("in chop mode (the steps come from the song's grid)", ("trigger", "sens", "fit_release"))
        if "swing" in given and not any(abs(rate - r) < 1e-9 for r in NOTE_RATES):
            groups.append("--swing does not move steps of this size: only 1/8, 1/16 and 1/32 are swung (ignored)")
    else:
        add(f"in {mode} mode", ("rate", "duty", "swing", "loose", "follow") + (() if mode == "pump" else ("fit_release",)))
    if not v["drums"] and mode != "chop":
        add("without --drums", ("sens",))
    if has_src:
        names = ["length", "drone_octave", "drone_notes", "drone_follow", "drone_bright", "drone_move"]
        if not (v["feed_notes"] and not has_sheet):
            names.insert(0, "key")
        add("with a SRC file (they shape the drone made when there is none)", names)
    else:
        add("without a SRC file (nothing to match)", ("match_level",))
    if not v["feed_notes"]:
        add("without --feed-notes", ("feed_pitch", "feed_octave"))
    if has_sheet:
        add("with --sheet (the tempo comes from it)", ("bpm", "start"))
    return groups


# ================================================================ the command
def main(argv=None):
    ap = out.parser("pulse", __doc__, PARAMS, PRESETS, takes=4)
    ap.add_argument("src", metavar="SRC", nargs="?", default=None,
                    help="the audio file to gate, pump or chop (any format hypnomix reads, up to 8 minutes); leave it out for a drone made from the key")
    a = ap.parse_args(argv)
    v = params.resolve(a, PARAMS, PRESETS)
    if v["bits"] not in (16, 24, 32):
        raise CreateError("--bits must be 16, 24 or 32")
    mode = v["mode"]
    roles = parse_roles(v["trigger"])
    bars_set = parse_bars(v["bars"])
    base_times = MODE_TIMES[mode]
    specs = tuple(parse_len(x, f"--{n}") if str(x).strip() else parse_len(d, f"--{n}")
                  for x, n, d in zip((v["attack"], v["hold"], v["release"]), ("attack", "hold", "release"), base_times))
    if specs[0][0] == "auto" or specs[2][0] == "auto":
        raise CreateError("--attack and --release are times: 3ms, 0.01s or a note value like 1/32")
    if specs[1][0] == "auto" and mode != "chop":
        specs = (specs[0], parse_len(MODE_TIMES[mode][1], "--hold"), specs[2])
    rate = parse_rate(v["rate"]) if mode == "chop" else 0.25
    feed_spec = feed_pitch_spec(v["feed_pitch"]) if v["feed_notes"] else None
    if v["drums_is_mix"] and not v["drums"]:
        run_note = "--drums-is-mix is not used: it goes with --drums FILE"
    else:
        run_note = ""
    limit_report(v, ("mode", "trigger", "depth"))
    run = out.Run.from_args("pulse", a, v)
    if run_note:
        run.warn(run_note)
    sheet = run.load_sheet(required=False, need_chords=False) if a.sheet else None
    # ---- tempo
    if sheet is not None:
        tm = run.timemap()
        tempo_text = tm.describe() + " (from the lead sheet's tempo map)"
    elif v["bpm"] > 0:
        tm = TimeMap.constant(v["bpm"], start_sec=v["start"])
        tempo_text = f"a steady {v['bpm']:g} BPM, the first beat at {v['start']:g} s (from --bpm and --start)"
    else:
        tm, tempo_text = None, ""
    uses_notes = any(s[0] == "note" for s in specs)
    if uses_notes and tm is None:
        raise CreateError("a time given as a note value needs the song's tempo: give --sheet PATH or --bpm")
    if mode == "chop" and tm is None:
        raise CreateError("chop works on the song's grid: give --sheet PATH, or --bpm (and --start for the second the first beat falls on)")
    if v["feed_notes"] and tm is None:
        raise CreateError("--feed-notes writes notes in beats, so it needs the tempo: give --sheet PATH or --bpm")
    if bars_set is not None and tm is None:
        raise CreateError("--bars names bars, so it needs the song's bars: give --sheet PATH or --bpm")
    if bars_set is not None and sheet is not None:
        run.check_bars(sorted(bars_set), what="--bars")
    if run.lock and sheet is None:
        raise CreateError("--lock names bars of the song, so it needs its lead sheet: give --sheet PATH")
    grid = None
    # ---- the sound
    src_y, sr, stem, src_text = None, SR_DRONE, "drone", ""
    if a.src:
        src_y, sr = audio.load(a.src, dtype=np.float32)
        if len(src_y) == 0:
            raise CreateError(f"{Path(a.src).name} holds no audio")
        if len(src_y) / float(sr) > MAX_MINUTES * 60.0:
            raise CreateError(f"{Path(a.src).name} is {len(src_y) / sr / 60.0:.1f} minutes long: this works on up to {MAX_MINUTES:.0f} minutes, cut it into parts first")
        src_y = audio.as_stereo(src_y)
        stem = _safe_stem(a.src)
        n_out = len(src_y)
    # ---- the hits
    tr_all, drums_sec, hit_text, hit_notes = None, None, "", []
    if mode != "chop":
        if v["drums"]:
            tr_all, drums_sec, hit_notes = hits_from_audio(v["drums"], roles, tm, v["sens"], v["drums_is_mix"])
            hit_text = f"found in {Path(v['drums']).name} by the hit finder (sensitivity {v['sens']:g})"
        elif sheet is not None:
            tr_all = hits_from_sheet(sheet, tm, roles)
            hit_text = "from the lead sheet (each at the time it was played: grid position plus its measured offset)"
        elif v["depth"] == 0:
            tr_all = Trigs([], [], [], [], [])
            hit_text = "none needed: --depth 0 leaves the sound as it is"
        else:
            raise CreateError("pulse needs the song's drum hits: give --sheet PATH (its hit lists) or --drums FILE (a drum recording)")
        if (tr_all is None or not len(tr_all)) and v["depth"] == 0:
            tr_all = Trigs([], [], [], [], [])
            hit_text = "none needed: --depth 0 leaves the sound as it is"
        elif tr_all is None or not len(tr_all):
            where = f"in {Path(v['drums']).name}" if v["drums"] else "in the lead sheet"
            other = "" if v["drums"] else " (read them from a drum recording with hypnomix feel, or give --drums FILE)"
            raise CreateError(f"no {'/'.join(roles)} hits {where}{other}")
    elif v["drums"]:
        run.warn("--drums is not used in chop mode: the steps come from the song's grid")
    # ---- the length
    if a.src is None:
        if v["length"] > 0:
            n_out = int(round(v["length"] * sr))
            len_text = f"{v['length']:g} s (--length)"
        elif sheet is not None:
            n_out = int(round(float(tm.sec(S.total_beats(sheet))) * sr))
            len_text = f"{n_out / sr:.2f} s, the length of the song"
        elif drums_sec:
            n_out = int(round(drums_sec * sr))
            len_text = f"{n_out / sr:.2f} s, the length of {Path(v['drums']).name}"
        else:
            raise CreateError("a drone needs a length: give --length SECONDS, --sheet PATH or --drums FILE")
        if n_out / sr > MAX_MINUTES * 60.0:
            raise CreateError("a drone can be at most 8 minutes long")
        if n_out < int(0.25 * sr):
            raise CreateError("the drone would be shorter than a quarter of a second")
    n_sec = n_out / float(sr)
    if tm is not None:
        grid = make_grid(sheet, tm, n_sec)
    if tr_all is not None and grid is not None:
        tr_all.place(grid)
    # ---- the drone's roots
    segs, drone_what = None, ""
    if src_y is None:
        segs, drone_what = drone_segments(sheet, tm, v, v["key"], n_sec)
    # ---- the chop's feel
    swing, swing_text, rf, measured, jit_sd, jit_text = 0.5, "", None, False, 0.0, ""
    if mode == "chop":
        if sheet is not None:
            fol = v["follow"]
            if v["swing"] > 0:
                swing, swing_text = float(v["swing"]), f"swing {v['swing']:.3f} (given)"
            else:
                swing, swing_text = song_swing(sheet, fol, None)
            if fol != "none":
                rf, measured = S.feel_role(sheet, fol)
                cap = S.jitter_cap_ms(sheet, fol)
                jit_sd = min(float(v["loose"]) * cap, SD_CAP_MS)
                jit_text = (f"white jitter: standard deviation {jit_sd:.2f} ms (--loose {v['loose']:g} times the {fol}'s own looseness of {cap:.2f} ms"
                            f"{'' if measured else ', the stated default: nothing was measured for it'})")
                if not measured:
                    run.warn(f"nothing was measured for the {fol} in this song, so the chop's steps sit on the grid (the stated defaults)")
            else:
                rf, measured = {}, False
        else:
            if v["swing"] > 0:
                swing, swing_text = float(v["swing"]), f"swing {v['swing']:.3f} (given)"
            else:
                swing_text = "straight: with no lead sheet nothing was measured about this song's swing"
            rf, measured = {}, False
            jit_sd = min(float(v["loose"]) * 3.0, SD_CAP_MS) if v["follow"] != "none" else 0.0
            if v["follow"] != "none":
                jit_text = f"white jitter: standard deviation {jit_sd:.2f} ms (--loose {v['loose']:g} times the stated default looseness of 3 ms)"
    random_parts = []
    if v["probability"] < 1.0:
        random_parts.append("--probability")
    if src_y is None:
        random_parts.append("the drone's slow movement")
    if mode == "chop" and jit_sd > 0:
        random_parts.append("the chop's white jitter")
    if run.takes > 1 and not random_parts:
        run.warn(f"--takes {run.takes} would make {run.takes} identical files: nothing here is left to chance (no --probability under 1, "
                 f"no drone, no jitter). One take is written")
        run.takes = 1
    for t in unused_notes(v, mode, bool(a.src), sheet is not None, rate):
        run.warn(t)
    if src_y is not None and sheet is not None:
        song_s = float(tm.sec(S.total_beats(sheet)))
        if abs(n_sec - song_s) > max(0.5, 0.05 * song_s):
            run.warn(f"{Path(a.src).name} is {n_sec:.1f} s long and the song is {song_s:.1f} s: it is read from the start of the song's clock, "
                     + ("so it stops before the song does and no pulse is made after its end" if n_sec < song_s
                        else "so the part after the song's last bar has no bars or hits of the sheet to follow"))
    # ---- the report: header
    run.title(Path(a.src).name if a.src else "a drone")
    lufs_in = tp_in = None
    if src_y is not None:
        lufs_in = float(dsp.lufs(src_y.astype(np.float64), sr))
        tp_in = float(audio.true_peak_db(src_y, sr))
        run.say(f"Source: {Path(a.src).name}, {n_out / sr:.2f} s, {sr} Hz, {lufs_in:.1f} LUFS, true peak {tp_in:.1f} dBTP")
        if not np.any(np.abs(src_y) > 1e-9):
            run.warn("the source is silent: the result is silent too")
        if tp_in > -1.0:
            run.warn(f"the source's true peak is {tp_in:.1f} dBTP: the result is turned down to -1 dBTP where it is above that")
    else:
        run.say(f"Source: a drone made here, {len_text}, on {drone_what}: " + ("root and fifth" if v["drone_notes"] == "root-fifth" else "the root")
                + f", the root in octave {v['drone_octave']}, {SR_DRONE} Hz")
        run.say("  " + drone_info(v))
    if tempo_text:
        run.say(f"Tempo: {tempo_text}")
    else:
        run.say("Tempo: none (no lead sheet and no --bpm): the pattern is listed by time, and note values, bars and MIDI are not available")
    if tr_all is not None:
        offs = tr_all.off_ms
        if len(tr_all):
            run.say(f"Hits: {len(tr_all)} {'/'.join(roles)} hit{'s' if len(tr_all) != 1 else ''}, {hit_text}")
        else:
            run.say(f"Hits: {hit_text}")
        if not v["drums"] and len(offs) and np.any(offs != 0):
            run.say(f"  they were played {float(np.mean(offs)):+.1f} ms from the grid on average (spread {float(np.std(offs)):.1f} ms); the pulses keep that")
        for t in hit_notes:
            run.warn(t)
    if mode == "chop":
        run.say(f"Grid: one step every {v['rate']}; {swing_text}" + (f"; {jit_text}" if jit_text else ""))
        if measured and rf:
            run.say(f"  the steps take the {v['follow']}'s measured offset at each position of the beat (from {rf.get('n', 0)} hits)")
    # ---- the work, take by take
    base, prev_pat = None, None
    results = []
    first_info = None
    src_for_match = src_y
    for take in run.take_numbers():
        if mode == "chop":
            tr = grid_triggers(tm, grid, sheet, v, n_sec, rate, swing, rf or {}, measured, jit_sd, run.seed, take)
            tr, counts = choose(tr, v, bars_set)
        else:
            tr, counts = choose(tr_all, v, bars_set)
        tr = thin(tr, v["probability"], run.seed, take)
        counts["used"] = len(tr)
        if not len(tr) and v["depth"] > 0:
            raise CreateError("no hit is left after the choices you made (" + ", ".join(f"{k.replace('_', ' ')} {c}" for k, c in counts.items())
                              + "): loosen --every, --bars, --min-strength or --probability")
        lv = 1.0 - v["follow_strength"] * (1.0 - tr.srel)
        att, hold, rel, cut = durations(tr, specs, tm, v, mode, rate)
        floor = 1.0 - v["depth"] if mode != "pump" else 0.0
        amp = (v["depth"] * lv) if mode == "pump" else lv
        lead_s = v["lead"] / 1000.0
        env = build_envelope(n_out, sr, tr.t, att, hold, rel, amp, mode, floor, lead_s)
        minfo = measure_envelope(env, sr, tr, att, hold, rel, amp, mode, floor, lead_s)
        if src_y is not None:
            sound = src_y
        else:
            sound = render_drone(n_out, segs, v, run.seed, take)
        res = (sound * env[:, None].astype(np.float32)).astype(np.float32)
        res = res * np.float32(10.0 ** (v["level"] / 20.0))
        match_gain = 0.0
        if v["match_level"] and src_for_match is not None and np.any(np.abs(res) > 1e-9):
            res, match_gain = audio.loudness_match(res, src_for_match, sr)
        peak_before = float(audio.true_peak_db(res, sr))
        if run.lock:
            if base is None:
                base, prev_pat = lock_setup(run, sr, n_out)
            res = keep_locked_audio(res, base, run.timemap(), sr, run.lock, len(sheet["bars"]))
        limited = float(audio.true_peak_db(res, sr)) > -1.0
        if limited:
            res = audio.peak_guard(res, -1.0, sr)
        res = np.asarray(res, np.float32)
        tp = float(audio.true_peak_db(res, sr))
        lufs_out = float(dsp.lufs(res.astype(np.float64), sr)) if np.any(np.abs(res) > 1e-9) and len(res) >= int(0.4 * sr) else None
        name = f"{stem}-pulse-take{take}.wav"
        tr_rep, lv_rep = tr, lv                                  # what is HEARD: in locked bars that is the earlier take's own pattern
        lock_gap = ""
        if run.lock and len(tr):
            tr_rep, lv_rep, got = locked_pattern(tr, lv, run.lock, prev_pat)
            lock_gap = (f"bars {', '.join(str(b) for b in run.lock)} are kept from the earlier take: the pattern there is that take's own"
                        if got else
                        f"bars {', '.join(str(b) for b in run.lock)} are kept from the earlier take, which has no pattern file: "
                        f"the triggers of those bars are left out of the pattern")
        n_in = int(np.sum(tr_rep.t - lead_s < n_sec - 1e-9)) if len(tr_rep) else 0
        if len(tr_rep) and v["depth"] > 0 and n_in < len(tr_rep):
            run.warn(("no pulse falls inside this file: it is only %.2f s long and the first trigger is at %.2f s; the sound is shut all the way"
                      % (n_sec, float(np.min(tr_rep.t) - lead_s))) if n_in == 0 else
                     f"{len(tr_rep) - n_in} of the {len(tr_rep)} triggers fall after the end of this {n_sec:.1f} s file and are not heard "
                     f"(the pattern and MIDI files still list them)")
        if take == 1 or first_info is None:
            run.say(_mode_words(v, mode, specs, att, hold, rel, v["depth"]))
            if len(tr) or v["depth"] > 0:
                run.say(choice_line(counts, mode, v, take))
            if lock_gap:
                run.say("  " + lock_gap)
            if grid is not None and np.isfinite(tr_rep.bib).any():
                for ln in pattern_lines(tr_rep, lv_rep, grid):
                    run.say(ln)
            else:
                for ln in time_lines(tr_rep, lv_rep):
                    run.say(ln)
            first_info = True
        lines = []
        if minfo["no_effect"]:
            lines.append("no effect (--depth 0): the sound is untouched")
        elif mode == "pump":
            lines.append(f"the deepest dip is {minfo['deepest_dip_db']:.1f} dB; the sound had come back to within 1% of full level before the next hit "
                         f"in {minfo['recovered']} of {minfo['checked']} (the worst was {minfo['worst_left_pct']:.1f}% still down)")
            if cut:
                lines.append(f"{cut} recoveries were shortened to finish before the next hit")
            elif v["fit_release"] is False and minfo["checked"] and minfo["recovered"] < minfo["checked"]:
                lines.append("some recoveries did not finish before the next hit (--fit-release would shorten them)")
        elif n_in == 0:
            lines.append("no pulse falls inside this file: the sound is shut all the way")
        elif not minfo["half_open_checked"]:
            lines.append("the time each pulse takes to open could not be measured (each starts while the one before is still open); "
                         f"the sound is shut {minfo['shut_share'] * 100:.0f}% of the time")
        else:
            lines.append(f"each pulse is half open {minfo['half_open_ms_min']:+.1f} to {minfo['half_open_ms_max']:+.1f} ms after its hit "
                         f"(measured on {minfo['half_open_checked']} pulses; the attack is {med(att) * 1000:.1f} ms, the lead {v['lead']:g} ms); "
                         f"the sound is shut {minfo['shut_share'] * 100:.0f}% of the time")
        if lufs_out is not None:
            loud = f"{lufs_out:.1f} LUFS"
        elif not np.any(np.abs(res) > 1e-9):
            loud = "silent"
        else:
            loud = "too short for a loudness reading"
        run.say(f"Take {take} -> {name}: {len(res) / sr:.3f} s ({len(res)} samples), {loud}"
                + (f" (source {lufs_in:.1f})" if lufs_in is not None and lufs_out is not None else "")
                + f", true peak {tp:.1f} dBTP" + (" (the limiter acted)" if limited else ""))
        for ln in lines:
            run.say("  " + ln)
        if match_gain:
            run.say(f"  the loudness was matched to the source: {match_gain:+.1f} dB")
        run.write_wav(name, res, sr, take=take, bits=v["bits"], seconds=round(len(res) / float(sr), 3))
        pat = {"command": "hypnomix pulse", "take": take, "mode": mode, "trigger": roles if mode != "chop" else ["grid"],
               "count": int(len(tr_rep)), "count_in_file": n_in, "attack_ms": med(att) * 1000.0, "hold_ms": med(hold) * 1000.0,
               "release_ms": med(rel) * 1000.0, "depth": float(v["depth"]),
               "triggers": [{"sec": round(float(tr_rep.t[i]), 6), "beat": (round(float(tr_rep.beat[i]), 6) if np.isfinite(tr_rep.beat[i]) else None),
                             "bar": int(tr_rep.bar[i]) if tr_rep.bar[i] else None,
                             "beat_in_bar": (round(float(tr_rep.bib[i]), 6) if np.isfinite(tr_rep.bib[i]) else None),
                             "level": round(float(lv_rep[i]), 4), "drum": tr_rep.role[i], "offset_ms": round(float(tr_rep.off_ms[i]), 3),
                             "locked": bool(run.lock and int(tr_rep.bar[i]) in run.lock),
                             "in_file": bool(tr_rep.t[i] - lead_s < n_sec - 1e-9)}
                            for i in range(len(tr_rep))]}
        if run.lock:
            pat["locked_bars"] = list(run.lock)
            pat["note"] = ("the audio in the locked bars is kept from the earlier take; the triggers marked locked are that take's own "
                           "(read from its pattern file), which is what is heard there")
        run.write_json(f"{stem}-pulse-take{take}.pattern.json", pat, take=take, triggers=int(len(tr)))
        if v["feed_notes"]:
            part, fb = feed_part(tr, att, hold, rel, lv, tm, sheet, v, feed_spec)
            if run.lock and run.writing:
                try:
                    old = run.need_lock_source()
                except CreateError:
                    old = None
                if old:
                    kept = N.keep_locked_bars(part.notes, [n for p in old for n in p.notes], run.lock, grid)
                    part = N.Part(part.name, part.role, kept, part.meta)
                else:
                    run.warn("the earlier take has no MIDI file, so the notes of the locked bars are not kept (the audio is)")
            if fb:
                run.warn(f"{fb} trigger{'s' if fb != 1 else ''} had no chord under them: the key's tonic was used")
            run.write_mid(f"{stem}-pulse-take{take}.mid", [part], tm, take=take, notes=len(part.notes))
            if take == 1:
                run.say(f"  MIDI: {len(part.notes)} notes at the times the triggers were played, "
                        + ("each as long as the duck lasts, down and back up: the notes mark where the sound ducks " if mode == "pump"
                           else "as long as the pulse is open ") + "(the lead is not applied)")
        if v["envelope_file"]:
            run.write_wav(f"{stem}-pulse-take{take}.envelope.wav", env[:, None].astype(np.float32), sr, take=take, bits=v["bits"],
                          seconds=round(len(env) / float(sr), 3))
        results.append({"take": take, "file": name, "triggers": int(len(tr)), "triggers_in_file": n_in, "samples": int(len(res)), "seconds": len(res) / float(sr),
                        "lufs": lufs_out, "lufs_source": lufs_in, "true_peak_db": tp, "limited": bool(limited), "peak_before_db": peak_before,
                        "envelope": minfo, "counts": counts, "recoveries_cut": int(cut), "match_gain_db": float(match_gain)})
    if run.lock and not run.writing:
        pass
    if run.takes > 1 and len(random_parts):
        run.say(f"The takes differ in: {', '.join(random_parts)}.")
    what = ("the level, the peak and the length" if results and all(r["envelope"]["no_effect"] for r in results)
            else "the pulse times, the envelope against the hits, the level and the peak")
    run.say(f"Checked by measurement: {what}. Nothing here was judged by ear: listen before you keep a take.")
    return run.finish({"mode": mode, "hits": {"roles": roles, "found": int(len(tr_all)) if tr_all is not None else None},
                       "takes_info": results, "samples": int(n_out), "sample_rate": int(sr)})


if __name__ == "__main__":
    main()
