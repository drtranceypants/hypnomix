"""hypnomix part: add one instrument that plays along with your song, as MIDI takes to choose from.

Usage
  hypnomix part --sheet sheet.json --role bass                          print what a bass would play, write nothing
  hypnomix part --sheet sheet.json --role bass --out takes              write takes/part-1/take-1.mid ... take-4.mid
  hypnomix part --sheet sheet.json --role pad --voicing open --sections chorus --out takes
  hypnomix part --sheet sheet.json --role counter --bars 9-16 --out takes
  hypnomix part --sheet sheet.json --role hook --motif-seed 7 --takes 6 --out takes   same hook, a new variation each take
  hypnomix part --cells                                                  list the rhythm cells each role can use

One role per run, so instruments are added one at a time. The lead sheet is the song's chords, keys, sections, drum hits,
vocal gaps and measured feel (hypnomix leadsheet makes it, or typed lines do). An unapproved sheet that holds chords the
reader was not sure of is refused unless you add --draft; a sheet with no chords at all is always refused.

The roles
  bass     roots, fifths, octave pops and a step into the next chord, one note at a time, E1 to G3. The rhythm is LOCKED to the
           song's kick hits: each kick gets a note, and --follow-kick is the share of the bass's notes that sit on a kick (the
           rest are pick-ups and off-beats). A bar with no kick, or a song with no drums, plays a rhythm cell instead
           (--cell). THE SHEET MUST HOLD THE KICKS for this: a sheet made from nothing has none. Give it the song's kicks
           with  hypnomix feel DRUMS --sheet SHEET --out DIR  (DRUMS: a drum stem or bounce, or a MIDI file of the drums, such
           as a hypnomix drums take) and use the new sheet.json it writes, or read the song with  hypnomix leadsheet SONG
           (it finds the kicks when the recording has drums). The report says when the sheet has none. A note on beat 1 or 3 is always a chord tone; the first note of each chord is its root (a slash chord's
           bass note when it has one).
  pad      sustained chord voicings with smooth voice leading: the inversion and octave of each chord are chosen so the voices
           move as little as possible from chord to chord. --voicing close, open or drop2 spreads them; the range sits around
           middle C. Notes that stay are held, and the pad is struck again only when the chord changes (or per --strike).
  comp     rhythmic chords from the rhythm cells, busier where the section's energy is higher, the same voice leading as the pad.
  arp      the chord's tones played one after another: --pattern up, down, updown or random (a random walk), at a note value
           (--rate 1/8, 1/16, 1/8t ...), over --octaves, with a --gate. A bar the sheet marks as triplet gets triplet steps.
  counter  a counter-melody that moves mostly by step in the key, lands on chord tones on strong beats, ends each phrase on a
           chord tone, and plays only in the vocal's gaps: it rests while the singer sings.
  hook     a short motif of one or two bars built from the key's pentatonic scale and the chord tones, repeated and varied
           across a section, and coming back at the start of each section of the same kind (each chorus) with the same rhythm
           and shape, fitted to the chord and the key it finds there (the same notes only where the chords are the same).

Common controls (an option a role does not use is named in the Notes and ignored)
  --bars 9-16,25-32  or  --sections chorus,bridge   which part of the song (default: all of it)
  --density 0..1     how busy; the section's energy moves it by --follow-energy (a quiet intro plays less, a chorus more)
  --range LOW-HIGH   the register, as note names or numbers (E1-G3, 28-55); --octave N moves it by whole octaves
  --follow-kick X    bass: the share of its notes that sit on a kick (default 0.85; under 0.2 the kick is ignored). The share
                     cannot go much below what the kicks it plays and the room in each bar allow; when a take cannot
                     reach a low value the report says how low it went
  --avoid-vocal X    counter, hook: the share of notes that would fall on the singer's phrases that are left out (1 = none are
                     played there, with --margin beats of room either side); pad, comp, arp: how hard the voicing keeps
                     3 semitones clear of the singer's pitch range. The report counts the notes that still sit within 3 semitones
                     of the singer's range; when the register overlaps it so much that notes cannot keep clear (a comp's usual
                     register mostly does), it says so and names the --octave that gives more room
  --complexity X     passing notes, pick-ups and syncopation
  --motif-seed N     hook: keep the motif of seed N in every take and every run, so only its variation is re-rolled
  Standard options: --out, --seed, --takes, --lock (bars kept from the previous take in --out), --json, --sheet, --draft.

Feel. Every take goes through the same shared feel layer as `hypnomix humanise`. A bass note on a kick takes the KICK's own
timing habit at that place in the beat (the bass sits with the kick); every other note takes its instrument's measured
habit (bass, pad, keys or lead), swing and velocity accents, plus a little white jitter never larger than the song's own
looseness. Where nothing was measured, small stated defaults are used (every offset 0, 3 ms of jitter) and the report says so.
Nothing is quantised and there is no correlated timing drift.

A register too narrow for the chords. A chord is always voiced with its own tones, never doubled at one pitch and never pushed
to the edge of the register: when --range leaves no room for --voices notes (or for --voicing open or drop2), the chord is voiced
with the notes closer together, then with fewer voices, and the report counts the chords it had to simplify.

Chords you are not sure of. A chord under 35 percent sure plays safe (roots and fifths only; --unsure safe), rests
(--unsure rest) or is trusted as written (--unsure trust). They are counted in the report.

What it makes (each take is a different draw)
  take-N.mid          the part (one channel, the song's tempo map), editable in any DAW
  take-N-sketch.wav   a plain synthesised sketch of it, made by hypnomix, labelled a sketch, true peak at or under -1 dBTP,
                      its last 8 ms faded out so a note still sounding at the end does not click
  The report shows the notes against the chord row, bar by bar, and for each take what was measured: strong-beat notes that
  are chord tones, notes in the key, the register, the notes on a kick, the notes in the vocal gaps, and how far the voices
  move at a chord change against root-position chords.
  Without --out nothing is written. --out DIR writes NEW files in DIR/part-<n>/ only.

What it never does: write over a file, change your session or your recordings, use a model or a downloaded sample or loop, or
touch a part you played. It reads the sheet, and with --lock the previous take's MIDI in --out (the newest earlier run there of the same role; a bass
take is never kept inside a pad, and a locked bar outside the bars played is named in the report). Everything is checked by
measurement (note counts, scales, chord tones, ranges, positions); whether a take sounds good is for your ears.
"""
import itertools
import json
import math
import re
from bisect import bisect_right
from pathlib import Path

import numpy as np

from hypnomix.create import CreateError, out as O, params as P, rng as R, sheet as S, synth
from hypnomix.create.notes import Note, Part, deoverlap, midi_pitch, pitch_name, sort_notes, keep_locked_bars

try:
    from hypnomix.create import humanise as SHARED
except ImportError:                                              # pragma: no cover - the module ships with the package
    SHARED = None
try:
    from hypnomix.create import feel as _FEEL
    SD_CAP_MS = float(_FEEL.SD_CAP_MS)
except (ImportError, AttributeError):                            # pragma: no cover
    SD_CAP_MS = 8.0

DATA = Path(__file__).with_name("data") / "rhythm_cells.json"

ROLES = ("bass", "pad", "comp", "arp", "counter", "hook")
RANGES = {"bass": (28, 55), "pad": (48, 72), "comp": (52, 76), "arp": (60, 84), "counter": (60, 76), "hook": (67, 83)}
PART_OF = {"bass": ("Bass", "bass"), "pad": ("Pad", "pad"), "comp": ("Keys chords", "keys"), "arp": ("Pluck arp", "pluck"),
           "counter": ("Lead counter-melody", "lead"), "hook": ("Lead hook", "lead")}
FEEL_OF = {"bass": "bass", "pad": "pad", "comp": "keys", "arp": "keys", "counter": "lead", "hook": "lead"}
MONO = ("bass", "arp", "counter", "hook")
# which options each role reads (the others are named in the Notes when the person set them)
USES = {
    "bass": {"follow_kick", "cell", "complexity", "chromatic", "legato", "density", "follow_energy", "unsure"},
    "pad": {"voicing", "voices", "strike", "avoid_vocal", "density", "follow_energy", "unsure", "follow_kick"},
    "comp": {"voicing", "voices", "strike", "cell", "avoid_vocal", "density", "follow_energy", "complexity", "unsure", "follow_kick"},
    "arp": {"rate", "pattern", "octaves", "gate", "avoid_vocal", "density", "follow_energy", "complexity", "unsure"},
    "counter": {"avoid_vocal", "margin", "contour", "cell", "density", "follow_energy", "complexity", "legato", "unsure"},
    "hook": {"avoid_vocal", "margin", "motif_seed", "motif_bars", "cell", "density", "follow_energy", "complexity", "legato", "unsure"},
}
ALWAYS = {"role", "bars", "sections", "range", "octave", "feel", "jitter", "show", "preset"}
UNSURE_BELOW = 0.35               # a chord under this sure is played safe (or rests, or is trusted: --unsure)
REST_BELOW = 0.08                 # an effective density under this rests
KICKS_HOW = ("To give the sheet the song's kicks (so a bass can sit on them): run  hypnomix feel DRUMS --sheet SHEET --out DIR  where DRUMS "
             "is a drum stem or bounce, or a MIDI file of the drums (a hypnomix drums take-1.mid will do), then use the new sheet.json it "
             "writes. Reading the song with  hypnomix leadsheet SONG  finds the kicks itself when the recording has drums.")
KICK_MIN_CONF = 0.3               # a kick hit weaker than this is not locked to
KICK_IGNORED_BELOW = 0.2          # --follow-kick under this ignores the kick
NEAR_KICK_MS = 20.0               # a bass note this close to a kick's played time counts as on it (measured after the feel)
VOCAL_NEAR = 3                   # semitones a voicing keeps from the singer's range
FADE_END_MS = 8.0                 # the sketch's last milliseconds fade out so a sustained note does not end in a click
MIN_NOTE_BEATS = 0.2              # a note cut by a gap is dropped when it would be shorter than this

PARAMS = {
    "role": P.Param("bass", kind="choice", choices=ROLES, help="the instrument to add: bass, pad, comp, arp, counter (a counter-melody) or hook"),
    "bars": P.Param("", kind="str", help="the bars to play in, like 9-16,25-32 (default: all; with --sections only the bars in both)"),
    "sections": P.Param("", kind="str", help="the sections to play in, by name, like chorus,bridge (default: all)"),
    "density": P.Param(0.5, 0.0, 1.0, 0.05, "float", "how busy the part is: 0 sparse (rests), 1 busy"),
    "follow_energy": P.Param(0.7, 0.0, 1.0, 0.05, "float", "how far a section's energy moves the density (0 ignores sections)"),
    "range": P.Param("", kind="str", help="the register LOW-HIGH as note names or numbers, like E1-G3 or 28-55 (default: the role's own)"),
    "octave": P.Param(0, -3, 3, 1, "int", "move the register by this many octaves"),
    "follow_kick": P.Param(0.85, 0.0, 1.0, 0.05, "float", "bass: the share of its notes that sit on a kick hit (under 0.2 the kick is ignored; the share cannot go much below what the kicks it plays and each bar's room allow, and the report says so); pad or comp with --strike kick: how many kicks are struck"),
    "avoid_vocal": P.Param(1.0, 0.0, 1.0, 0.05, "float", "counter, hook: the share of notes over the singer's phrases that are left out; pad, comp, arp: how hard the voicing stays 3 semitones from the singer's range"),
    "margin": P.Param(0.5, 0.0, 2.0, 0.25, "float", "counter, hook: room kept before and after each vocal phrase", unit="beats"),
    "complexity": P.Param(0.3, 0.0, 1.0, 0.05, "float", "passing notes, pick-ups and syncopation (0 plain, 1 busy and off the beat)"),
    "motif_seed": P.Param(0, 0, 999999, 1, "int", "hook: use this seed for the motif in every take and run (0 makes a new motif for each take); only the variation then changes"),
    "motif_bars": P.Param(1, 1, 2, 1, "int", "hook: how long the motif is", unit="bars"),
    "voicing": P.Param("close", kind="choice", choices=("close", "open", "drop2"), help="pad, comp: how the chord's notes are spread (close together, open, or with the second note from the top dropped an octave)"),
    "voices": P.Param(4, 3, 5, 1, "int", "pad, comp: how many notes in each chord"),
    "strike": P.Param("auto", kind="choice", choices=("auto", "change", "bar", "beat", "kick", "cell"),
                      help="pad: when the chord is struck again (change = only when the chord changes, bar, beat, kick); comp: cell (the rhythm cells) or kick; auto = change for a pad, cell for comp"),
    "rate": P.Param("1/8", kind="str", help="arp: the note value of each step, 1/4, 1/8, 1/16, or a triplet like 1/8t (a triplet bar gets triplet steps)"),
    "pattern": P.Param("up", kind="choice", choices=("up", "down", "updown", "random"), help="arp: the order of the chord tones (random is a random walk)"),
    "octaves": P.Param(1, 1, 3, 1, "int", "arp: how many octaves the pattern climbs (it stops at the top of the register if that is too low for it)"),
    "gate": P.Param(0.8, 0.1, 1.0, 0.05, "float", "arp: how much of each step the note lasts"),
    "legato": P.Param(0.85, 0.2, 1.0, 0.05, "float", "bass, counter, hook: how much of the room to the next note a note lasts"),
    "contour": P.Param("arch", kind="choice", choices=("arch", "rise", "fall", "wave", "free"), help="counter: the shape of each phrase"),
    "cell": P.Param("auto", kind="str", help="a rhythm cell by name (--cells lists them) instead of one chosen for each bar; bass, comp, counter, hook"),
    "unsure": P.Param("safe", kind="choice", choices=("safe", "rest", "trust"), help="chords under 35 percent sure: play roots and fifths only, rest, or trust them as written"),
    "chromatic": P.Param(False, kind="bool", help="bass: allow a half-step approach from outside the key (default: only scale steps)"),
    "feel": P.Param(1.0, 0.0, 1.5, 0.05, "float", "how much of the song's measured timing habit to apply (0 none, 1 as measured)"),
    "jitter": P.Param(0.6, 0.0, 1.0, 0.05, "float", "the share of the song's own scatter added as white jitter (never more than its own, at most 8 ms)"),
    "show": P.Param(4, 1, 64, 1, "int", "how many bars of each take the report draws", unit="bars"),
}
PRESETS = {
    "sparse": {"density": 0.25, "complexity": 0.1, "_desc": "few notes, plain: room for a busy song"},
    "plain": {"complexity": 0.0, "follow_kick": 1.0, "_desc": "no pick-ups or passing notes; the bass only on the kick"},
    "busy": {"density": 0.8, "complexity": 0.6, "_desc": "many notes with passing notes and off-beats"},
}

BASE_VEL = {"bass": 84, "pad": 66, "comp": 78, "arp": 74, "counter": 78, "hook": 84}


# ================================================================ small readers
def parse_note(text, flag="--range"):
    s = str(text).strip()
    if re.match(r"^\d+$", s):
        n = int(s)
    else:
        try:
            n = midi_pitch(s)
        except ValueError:
            raise CreateError(f"can't read the note {s!r} in {flag} (write it like E1, C#4 or 60)")
    if not 0 <= n <= 127:
        raise CreateError(f"the note {s!r} in {flag} is outside the MIDI range 0 to 127")
    return n


def parse_range(text, role, octave=0):
    """(low, high) MIDI pitches: the person's --range, else the role's own, moved by whole octaves."""
    if str(text).strip():
        parts = re.split(r"\s*-\s*(?=[A-Ga-g]|\d)", str(text).strip(), maxsplit=1)
        if len(parts) != 2:
            raise CreateError(f"can't read the range {text!r}: write it like E1-G3 or 28-55")
        lo, hi = parse_note(parts[0]), parse_note(parts[1])
    else:
        lo, hi = RANGES[role]
    lo, hi = lo + 12 * int(octave), hi + 12 * int(octave)
    if lo < 0 or hi > 127:
        raise CreateError(f"the register {lo}-{hi} (after --octave {octave}) leaves the MIDI range 0 to 127")
    if hi - lo < 11:
        raise CreateError(f"the range {pitch_name(lo)}-{pitch_name(hi)} is narrower than an octave: a part needs room for every note of the scale (11 semitones at least)")
    return lo, hi


def parse_bars(text, n_bars, flag="--bars"):
    out = set()
    for item in re.split(r"[,\s]+", str(text).strip()):
        if not item:
            continue
        m = re.match(r"^(\d+)(?:\s*-\s*(\d+))?$", item)
        if not m:
            raise CreateError(f"can't read the bars {item!r} in {flag} (write them like 9-16,25-32)")
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if a < 1 or b < a:
            raise CreateError(f"{flag} {item!r}: bars count from 1 and a range goes upward")
        if b > n_bars:
            raise CreateError(f"{flag} names bar {b} but the song has {n_bars} bar{'s' if n_bars != 1 else ''}")
        out.update(range(a, b + 1))
    return sorted(out)


def select_bars(sheet, values):
    """(bars, how): the bars to play in, from --bars and --sections."""
    n = S.n_bars(sheet)
    allb = list(range(1, n + 1))
    bars_t, sec_t = str(values["bars"]).strip(), str(values["sections"]).strip()
    chosen = allb
    how = "the whole song"
    if sec_t:
        want = [w.strip().lower() for w in re.split(r"[,;]", sec_t) if w.strip()]
        have = []
        for w in want:
            hit = [s for s in sheet["sections"] if w in (str(s.get("name", "")).lower(), str(s.get("id", "")).lower())]
            if not hit:
                names = ", ".join(sorted({str(s.get("name", s.get("id"))) for s in sheet["sections"]})) or "none"
                raise CreateError(f"the song has no section called {w!r} (its sections: {names})")
            for s in hit:
                have += list(range(s["bar0"], s["bar1"] + 1))
        chosen = sorted(set(have))
        how = "sections " + ", ".join(want)
    if bars_t:
        wanted = parse_bars(bars_t, n)
        chosen = [b for b in chosen if b in set(wanted)] if sec_t else wanted
        how = f"bars {bars_t}" + (f" of {how}" if sec_t else "")
        if not chosen:
            raise CreateError("--bars and --sections have no bar in common")
    return chosen, how


def strong_beats(length):
    """The beats of a bar that are strong: 1 and 3 (and 5), the first beat only in a short bar."""
    out, x = [0.0], 2.0
    while x <= length - 2.0 + 1e-9:
        out.append(x)
        x += 2.0
    return out


def snap(slot, kind):
    """A slot moved onto the grid of a bar: triplet bars take eighth- or sixteenth-triplet positions."""
    if kind == "8t":
        return int(math.floor(slot / 4.0 + 0.5)) * 4
    if kind == "16t":
        return int(math.floor(slot / 2.0 + 0.5)) * 2
    return int(slot)


def parse_rate(text):
    m = re.match(r"^\s*1\s*/\s*(2|4|8|16)\s*(t?)\s*$", str(text).lower())
    if not m:
        raise CreateError(f"can't read the rate {text!r} for the arpeggio: use 1/2, 1/4, 1/8, 1/16 or a triplet like 1/8t")
    base = 48 // int(m.group(1))
    return (base * 2) // 3 if m.group(2) else base, bool(m.group(2)), f"1/{m.group(1)}{m.group(2)}"


def fifth_pc(root, quality, pcs):
    for iv in (7, 6, 8):
        if (root + iv) % 12 in pcs:
            return (root + iv) % 12
    return root


# ================================================================ rhythm cells (my own data file)
_CELLS = None


def cells():
    """{"bass": [cell], "comp": [...], "melody": [...]}, each cell {id, desc, hits [(step, length)]}, from data/rhythm_cells.json."""
    global _CELLS
    if _CELLS is None:
        try:
            raw = json.loads(DATA.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise CreateError(f"can't read the rhythm cells ({DATA.name}): {e}")
        out = {}
        for k in ("bass", "comp", "melody"):
            lst = []
            for c in raw[k]:
                hits = sorted((int(a), int(b)) for a, b in c["hits"])
                lst.append({"id": c["id"], "desc": c["desc"], "hits": hits,
                            "sync": sum(1 for a, _ in hits if a % 4) / float(len(hits))})
            out[k] = lst
        _CELLS = out
    return _CELLS


def cell_family(role):
    return "bass" if role == "bass" else "comp" if role == "comp" else "melody"


def cell_hits(cell, n_steps):
    """The cell's hits that fit a bar of n_steps sixteenths: a longer bar repeats it, a shorter bar takes what fits."""
    out = []
    for rep in range((n_steps + 15) // 16):
        for a, b in cell["hits"]:
            s = rep * 16 + a
            if s < n_steps:
                out.append((s, min(b, n_steps - s)))
    return out


def pick_cell(family, target, complexity, g, name="auto"):
    lst = cells()[family]
    if name and name != "auto":
        for c in lst:
            if c["id"] == name:
                return c
        raise CreateError(f"no rhythm cell called {name!r} for this role: one of {', '.join(c['id'] for c in lst)}")
    w = np.array([math.exp(-((len(c["hits"]) - target) / 2.0) ** 2) * (1.0 + complexity * (c["sync"] - 0.4) * 2.0) for c in lst])
    w = np.maximum(w, 0.02)
    return lst[int(g.choice(len(lst), p=w / w.sum()))]


def cell_lines():
    out = []
    for fam, who in (("bass", "bass (when the kick is not used)"), ("comp", "comp"), ("melody", "counter and hook")):
        out.append(f"{who}")
        for c in cells()[fam]:
            out.append(f"  {c['id']:<24} {len(c['hits'])} notes  {c['desc']}")
    return out


# ================================================================ the song, read once
class Ctx:
    pass


def _chord(c, mode):
    """The chord as a part reads it. None where there is no chord, or where a doubtful one is to rest."""
    root = c.get("root_pc")
    if root is None:
        return None
    q = c["quality"]
    pcs = list(c["pcs"])
    core = S.chord_pcs(root, q)
    fifth = fifth_pc(root, q, core)
    conf = float(c.get("conf", 1.0))
    unsure = conf < UNSURE_BELOW and mode != "trust"
    if unsure and mode == "rest":
        return {"rest": True, "label": c["label"], "conf": conf}
    bass = c.get("bass_pc")
    tones = ([root] + ([fifth] if fifth != root else [])) if unsure else core
    return {"root": root, "bass": root if bass is None else bass, "pcs": pcs, "core": core, "tones": tones, "fifth": fifth,
            "quality": q, "label": c["label"], "conf": conf, "unsure": unsure, "rest": False}


def build(sheet, values, seed=1, tm=None):
    """Read the song once: bars to play in, register, keys, chords with their spans, kick slots, vocal windows."""
    ctx = Ctx()
    ctx.sheet, ctx.v, ctx.seed, ctx.role = sheet, values, int(seed), values["role"]
    ctx.tm = tm or S.timemap(sheet)
    ctx.grid = S.grid(sheet)
    ctx.n_bars = S.n_bars(sheet)
    ctx.meter = tuple(sheet["meter"])
    ctx.notes = []
    ctx.bars, ctx.how = select_bars(sheet, values)
    ctx.lo, ctx.hi = parse_range(values["range"], ctx.role, values["octave"])
    ctx.kinds = [b.get("grid", "16") for b in sheet["bars"]]
    ctx.keys = {}
    for b in range(1, ctx.n_bars + 1):
        k = S.key_at(sheet, b)
        ctx.keys[b] = {"key": k, "scale": set(S.scale_pcs(k)), "scale_list": S.scale_pcs(k)}
    # chords: one list of (beat0, beat1, chord-or-None) over the whole song
    ctx.cspans, ctx.n_unsure, ctx.n_rest_chords = [], 0, 0
    for b0, b1, c in S.chord_spans(sheet):
        ch = _chord(c, values["unsure"])
        if ch is not None and ch.get("rest"):
            ctx.n_rest_chords += 1
        elif ch is not None and ch["unsure"]:
            ctx.n_unsure += 1
        ctx.cspans.append((b0, b1, ch))
    ctx.cstarts = [x[0] for x in ctx.cspans]
    ctx.bar_segs = {}
    for bar in range(1, ctx.n_bars + 1):
        a, z = ctx.grid.start(bar), ctx.grid.start(bar + 1)
        segs = []
        for b0, b1, ch in ctx.cspans:
            if b1 > a + 1e-9 and b0 < z - 1e-9:
                s0 = int(round((max(b0, a) - a) * 12))
                s1 = int(round((min(b1, z) - a) * 12))
                if s1 > s0:
                    segs.append((s0, s1, ch))
        ctx.bar_segs[bar] = segs
    # kick hits, as slots of the straight grid
    ctx.kick = {}
    ctx.kick_beats = []
    ctx.kick_from_mix = False
    kf, kmeasured = S.feel_role(sheet, "kick")
    ksw = float(kf.get("swing", 0.5)) if kmeasured else 0.5
    ctx.kick_swing = ksw
    for h in S.hits(sheet, "kick"):
        if float(h.get("conf", 1.0)) < KICK_MIN_CONF:
            continue
        bar, bib = ctx.grid.locate(float(h["beat"]))
        if not 1 <= bar <= ctx.n_bars:
            continue
        frac = bib - math.floor(bib)
        if ksw != 0.5 and ctx.kinds[bar - 1] not in ("8t", "16t"):
            frac = S.unswung(min(max(frac, 0.0), 1.0), ksw)
        slot = int(round((math.floor(bib) + frac) * 12))
        if slot >= int(round(ctx.grid.length(bar) * 12)):
            continue
        ctx.kick.setdefault(bar, {})[slot] = float(h.get("strength", 0.8))
        ctx.kick_beats.append((float(h["beat"]), float(h.get("offset_ms", 0.0))))
        ctx.kick_from_mix = ctx.kick_from_mix or bool(h.get("from_mix"))
    ctx.kick = {b: sorted(d.items()) for b, d in ctx.kick.items()}
    ctx.has_kicks = bool(ctx.kick)
    # the vocal
    voc = sheet.get("vocal") or {}
    ctx.vocal_known = bool(voc.get("known")) or bool(voc.get("phrases"))
    ctx.phrases = [p for p in (voc.get("phrases") or [])]
    ctx.gaps = [(float(g["beat0"]), float(g["beat1"])) for g in S.gaps(sheet, 0.0)] if ctx.vocal_known else []
    m = float(values["margin"])
    total = S.total_beats(sheet)
    ctx.windows = []
    for a, z in ctx.gaps:                                          # no room is kept where the song itself starts or ends
        a2, z2 = a + (m if a > 1e-9 else 0.0), z - (m if z < total - 1e-9 else 0.0)
        if z2 - a2 >= MIN_NOTE_BEATS:
            ctx.windows.append((a2, z2))
    ctx.wstarts = [w[0] for w in ctx.windows]
    # the song's energy
    ctx.density = float(values["density"])
    ctx.rests = {}
    ctx.extra_short = 0
    ctx.simplified = {"asked": 0, "chords": 0, "fewer": 0, "closer": 0, "fewest": 0}
    return ctx


def singer_band(ctx, bars=None):
    """(lowest, highest) pitch the singer's phrases reach in the given bars (default: the bars played), widened by VOCAL_NEAR on
    each side; None when no phrase has a pitch range."""
    bars = ctx.bars if bars is None else bars
    if not bars:
        return None
    b0, b1 = ctx.grid.start(min(bars)), ctx.grid.start(max(bars) + 1)
    return vocal_band(ctx, b0, b1)


def _overlap(lo, hi, band):
    return max(0, min(hi, band[1]) - max(lo, band[0]) + 1)


def octave_clear_of_singer(ctx, reach=1):
    """(octave shift, overlap before, overlap after): the whole-octave move of the register (within +-reach) that leaves the least
    of it inside the singer's band; shift 0 when nothing is gained."""
    band = singer_band(ctx)
    if band is None:
        return 0, 0, 0
    now = _overlap(ctx.lo, ctx.hi, band)
    best = (now, 0)
    for k in sorted(range(-reach, reach + 1), key=lambda x: (abs(x), x)):
        if k and ctx.lo + 12 * k >= 0 and ctx.hi + 12 * k <= 127:
            o = _overlap(ctx.lo + 12 * k, ctx.hi + 12 * k, band)
            if o < best[0]:
                best = (o, k)
    return best[1], now, best[0]


def eff_density(ctx, bar):
    en = S.energy_at(ctx.sheet, bar)
    return float(min(1.0, max(0.0, ctx.density + ctx.v["follow_energy"] * (en - 0.5))))


def chord_at(ctx, beat):
    i = bisect_right(ctx.cstarts, beat + 1e-9) - 1
    if i >= 0:
        b0, b1, ch = ctx.cspans[i]
        if beat < b1 - 1e-9:
            return ch
    return None


def note_rest(ctx, why, n=1):
    ctx.rests[why] = ctx.rests.get(why, 0) + n


def window_of(ctx, beat):
    i = bisect_right(ctx.wstarts, beat + 1e-9) - 1
    if i >= 0 and beat < ctx.windows[i][1] - 1e-9:
        return ctx.windows[i]
    return None


def fit_vocal(ctx, g, start, length, avoid):
    """Keep a note out of the singer's way. Returns (start, length) or None when the note is left out. Inside a gap it is cut
    at the gap's end; over the singer it is left out with the probability --avoid-vocal (so 1 leaves none)."""
    if not ctx.vocal_known:
        return start, length
    w = window_of(ctx, start)
    if w is not None:
        length = min(length, w[1] - start)
        return (start, length) if length >= MIN_NOTE_BEATS else None
    if g.random() < avoid:
        return None
    return start, length


def vel_scale(ctx, bar):
    return 0.82 + 0.28 * S.energy_at(ctx.sheet, bar)


# ================================================================ bass
def _stoch_round(x, g):
    return int(math.floor(x + g.random()))


def _nearest_pitch(pc, near, lo, hi, avoid=None):
    """The pitch of class pc in lo..hi nearest to `near`."""
    best = None
    for p in range(lo, hi + 1):
        if p % 12 == pc and p != avoid:
            d = abs(p - near)
            if best is None or d < best[0] or (d == best[0] and p < best[1]):
                best = (d, p)
    if best is None:
        for p in range(lo, hi + 1):
            if p % 12 == pc:
                return p
        return int(min(max(near, lo), hi))
    return best[1]


def _scale_step(pitch, scale_list, direction, lo, hi):
    """The next scale tone above (+1) or below (-1) a pitch."""
    sc = set(scale_list)
    p = pitch + direction
    while lo <= p <= hi:
        if p % 12 in sc:
            return p
        p += direction
    return None


def bass_onsets(ctx, bar, g, eff, segs):
    """[(slot, kind, strength)] for one bar: kick-locked notes, extras, a cell, forced roots at chord changes."""
    L = ctx.grid.length(bar)
    nslots = int(round(L * 12))
    kind = ctx.kinds[bar - 1]
    f = float(ctx.v["follow_kick"])
    kicks = ctx.kick.get(bar, []) if f >= KICK_IGNORED_BELOW else []
    ons = {}
    if kicks:
        keep_p = min(1.0, max(0.3, 0.4 + 1.2 * eff))
        seg_first = {}
        for slot, st in kicks:
            for s0, s1, ch in segs:
                if s0 <= slot < s1:
                    seg_first.setdefault((s0, s1), slot)
        for slot, st in kicks:
            first = slot in seg_first.values()
            if first or g.random() < keep_p:
                ons[slot] = ("kick", st)
        if not ons:
            slot, st = kicks[0]
            ons[slot] = ("kick", st)
        n_extra = _stoch_round(len(ons) * (1.0 - f) / max(f, 1e-6), g) if f < 1.0 else 0
        if n_extra:
            step = 6 if kind in ("16", "mixed") else 4
            cand, w = [], []
            ends = [s1 for s0, s1, ch in segs] + [nslots]
            for slot in range(0, nslots, step):
                if any(abs(slot - o) <= 1 for o in ons) or not any(s0 <= slot < s1 and ch is not None for s0, s1, ch in segs):
                    continue
                wt = 1.0
                if any(0 < e - slot <= 12 for e in ends):
                    wt *= 3.0                                     # a pick-up into the next chord or bar
                if slot % 12 == 6 or (step == 4 and slot % 12 == 4):
                    wt *= 2.0
                if kind in ("16", "mixed") and slot % 6:
                    wt *= 0.25
                cand.append(slot)
                w.append(wt)
            ctx.extra_short += max(0, n_extra - len(cand))        # off-beat places the bar does not have
            if cand:
                w = np.array(w)
                pick = g.choice(len(cand), size=min(n_extra, len(cand)), replace=False, p=w / w.sum())
                for i in pick:
                    ons[cand[int(i)]] = ("extra", 0.55)
    else:
        n_steps = int(round(L * 4))
        c = pick_cell("bass", 1.0 + 7.0 * eff, ctx.v["complexity"], g, ctx.v["cell"])
        for a, b in cell_hits(c, n_steps):
            s = snap(a * 3, kind)
            if s < nslots and s not in ons:
                ons[s] = ("cell", 0.7)
    # a chord change always gets a note: its root, on the change (or the closest kick)
    for s0, s1, ch in segs:
        if ch is None:
            continue
        prev = chord_at(ctx, ctx.grid.start(bar) + s0 / 12.0 - 1e-6) if (ctx.grid.start(bar) + s0 / 12.0) > 1e-9 else None
        changed = prev is None or prev.get("rest") or prev.get("label") != ch["label"]
        if changed and not any(s0 <= o <= s0 + 1 for o in ons):
            ons[s0] = ("forced", 0.7)
    return [(s, k, st) for s, (k, st) in sorted(ons.items())]


def gen_bass(ctx, take):
    notes, info = [], {"forced": 0, "approach": 0, "octave": 0, "passing": 0, "kick_bars": 0, "cell_bars": 0, "kick_notes": 0}
    prev = None
    prev_bar = None
    seg_root = None
    legato = float(ctx.v["legato"])
    cx = float(ctx.v["complexity"])
    for bar in ctx.bars:
        g = R.rng(ctx.seed, take, bar, "part:bass")
        segs = ctx.bar_segs[bar]
        eff = eff_density(ctx, bar)
        if not any(ch is not None and not ch.get("rest") for _, _, ch in segs):
            note_rest(ctx, "no chord" if not any(ch is not None for _, _, ch in segs) else "a doubtful chord (resting)")
            prev = None
            continue
        if eff < REST_BELOW:
            note_rest(ctx, "density too low for the section")
            continue
        if prev_bar is not None and bar != prev_bar + 1:
            prev = None
        prev_bar = bar
        ons = bass_onsets(ctx, bar, g, eff, segs)
        if any(k == "kick" for _, k, _ in ons):
            info["kick_bars"] += 1
        else:
            info["cell_bars"] += 1
        start0 = ctx.grid.start(bar)
        L = ctx.grid.length(bar)
        nslots = int(round(L * 12))
        strong = {int(round(b * 12)) for b in strong_beats(L)}
        key = ctx.keys[bar]
        # which onsets belong to which chord segment
        placed = []
        for i, (slot, kind, st) in enumerate(ons):
            seg = next(((s0, s1, ch) for s0, s1, ch in segs if s0 <= slot < s1), None)
            if seg is None or seg[2] is None or seg[2].get("rest"):
                note_rest(ctx, "no chord" if seg is None or seg[2] is None else "a doubtful chord (resting)")
                continue
            placed.append((slot, kind, st, seg))
        for i, (slot, kind, st, seg) in enumerate(placed):
            s0, s1, ch = seg
            first_in_seg = not any(p[3][0] == s0 and p[0] < slot for p in placed)
            last_in_seg = not any(p[3][0] == s0 and p[0] > slot for p in placed)
            beat = start0 + slot / 12.0
            nxt_chord = chord_at(ctx, start0 + s1 / 12.0 + 1e-6) if s1 < nslots or bar < ctx.n_bars else None
            if nxt_chord is not None and nxt_chord.get("rest"):
                nxt_chord = None
            if ch["bass"] != ch["root"] and ch["bass"] in ch["pcs"]:
                root_pc = ch["bass"]                              # a slash chord: its own bass note
            else:
                root_pc = ch["root"]
            tag, role = "", None
            is_strong = slot in strong
            if first_in_seg or (slot == s0):
                role = "root"
            elif (last_in_seg and not is_strong and nxt_chord is not None and nxt_chord["bass"] != ch["bass"]
                  and s1 - slot <= 12 and g.random() < 0.5 + 0.4 * cx and bar + (1 if s1 >= nslots else 0) in set(ctx.bars)):
                role = "approach"
            else:
                if is_strong:
                    w = {"root": 0.5, "fifth": 0.3, "octave": 0.2}
                else:
                    w = {"root": 0.45, "fifth": 0.25, "octave": 0.12, "passing": 0.08 + 0.25 * cx}
                    if kind == "kick":
                        w["passing"] = 0.0
                keys_ = list(w)
                p_ = np.array([w[k] for k in keys_])
                role = keys_[int(g.choice(len(keys_), p=p_ / p_.sum()))]
            ref = prev if prev is not None else int(ctx.lo + 0.35 * (ctx.hi - ctx.lo))
            pitch = None
            if role == "root":
                pitch = _nearest_pitch(root_pc, ref, ctx.lo, ctx.hi)
                seg_root = pitch
            elif role == "fifth":
                pitch = _nearest_pitch(ch["fifth"], ref, ctx.lo, ctx.hi)
            elif role == "octave":
                base = seg_root if seg_root is not None else _nearest_pitch(root_pc, ref, ctx.lo, ctx.hi)
                pitch = base + 12 if base + 12 <= ctx.hi else base - 12 if base - 12 >= ctx.lo else base
                info["octave"] += 1
                tag = "octave"
            elif role == "passing":
                target = _nearest_pitch(nxt_chord["bass"] if nxt_chord else root_pc, ref, ctx.lo, ctx.hi)
                d = 1 if target > ref else -1 if target < ref else 0
                step = _scale_step(ref, key["scale_list"], d, ctx.lo, ctx.hi) if d else None
                if step is None or abs(step - target) >= abs(ref - target) and step != target:
                    pitch = _nearest_pitch(root_pc, ref, ctx.lo, ctx.hi)
                    role = "root"
                else:
                    pitch = step
                    tag = "passing"
                    info["passing"] += 1
            elif role == "approach":
                target = _nearest_pitch(nxt_chord["bass"], ref, ctx.lo, ctx.hi)
                d = -1 if ref <= target else 1                    # come from below when the line is rising, from above when falling
                ap = None
                if ctx.v["chromatic"] and g.random() < 0.5:
                    ap = target + d
                else:
                    ap = _scale_step(target, key["scale_list"], d, ctx.lo, ctx.hi)
                    if ap is None or abs(ap - target) > 3:
                        ap = _scale_step(target, key["scale_list"], -d, ctx.lo, ctx.hi)
                if ap is None or abs(ap - target) > 3 or not ctx.lo <= ap <= ctx.hi:
                    pitch = _nearest_pitch(root_pc, ref, ctx.lo, ctx.hi)
                    role = "root"
                else:
                    pitch = ap
                    tag = "approach"
                    info["approach"] += 1
            if kind == "forced":
                info["forced"] += 1
                tag = tag or "forced"
            if kind == "kick":
                info["kick_notes"] += 1
            if kind == "kick":
                tag = "kick" + ("+" + tag if tag else "")             # on a kick: it takes the kick's timing habit
            # length: to the next note, never past the chord
            nxt_start = placed[i + 1][0] if i + 1 < len(placed) else None
            limit = s1 if nxt_start is None else min(s1, nxt_start)
            room = (limit - slot) / 12.0
            length = max(0.1, room * legato) if nxt_start is not None or limit - slot < 24 else min(room * legato, 2.0)
            vel = BASE_VEL["bass"] * vel_scale(ctx, bar) * (0.9 + 0.2 * min(1.0, st))
            vel += 6 if is_strong else 0
            vel -= 10 if kind == "extra" else 0
            vel -= 6 if role == "approach" else 0
            notes.append(Note(beat, length, pitch, int(round(min(127, max(1, vel)))), 0, tag))
            prev = pitch
    info["extra_short"] = ctx.extra_short
    return notes, info


# ================================================================ voicings (pad, comp)
_VCACHE = {}


def _combos(allowed, req, n, lo, hi, span):
    key = (tuple(sorted(allowed)), tuple(sorted(req)), n, lo, hi, span)
    got = _VCACHE.get(key)
    if got is None:
        pitches = [p for p in range(lo, hi + 1) if p % 12 in allowed]
        got = []
        for combo in itertools.combinations(pitches, n):
            if combo[-1] - combo[0] <= span and req <= {p % 12 for p in combo}:
                got.append(combo)
        _VCACHE[key] = got
    return got


def voicing_candidates(ch, n, lo, hi, kind):
    """Every way to voice a chord with n notes between lo and hi in the asked spread, each a sorted tuple of pitches of the
    chord's own tones, no two the same. An empty list when the register has no room for n distinct tones (see voicings_for)."""
    allowed = set(ch["tones"] if ch["unsure"] else ch["core"])
    order = [ch["root"]] + [p for p in ch["core"] if p not in (ch["root"], ch["fifth"])] + [ch["fifth"]]
    seen = []
    for p in (order if not ch["unsure"] else [ch["root"], ch["fifth"]]):
        if p not in seen:
            seen.append(p)
    req = set(seen[:n]) if len(seen) > n else set(seen)
    out = []
    for extra in (0, 12, 24):
        span = 12 + extra if n <= 4 else 14 + extra
        base = _combos(allowed, req, n, lo, hi, span)
        for c in base:
            c = list(c)
            if kind == "drop2" and n >= 3:
                c[-2] -= 12
            elif kind == "open" and n >= 3:
                for i in range(1, n, 2):
                    c[i] += 12
            c = tuple(sorted(c))
            if c[0] >= lo and c[-1] <= hi and len(set(c)) == n:
                out.append(c)
        out = sorted(set(out))
        if out:
            return out
    return []


def voicings_for(ch, n, lo, hi, kind):
    """(candidates, voices used, spread used): the voicings of a chord, simplified only when the register has no room for what
    was asked. The number of voices is kept first (the asked spread, then the close spread); only then is a voice taken away,
    down to two. Every note is a tone of the chord, no two at the same pitch, nothing clamped to the edge of the register.
    CreateError when not even two tones of the chord fit."""
    for m in range(n, 1, -1):
        for k in ([kind, "close"] if kind != "close" else ["close"]):
            got = voicing_candidates(ch, m, lo, hi, k)
            if got:
                return got, m, k
    raise CreateError(f"no way to voice the chord {ch['label']} between {pitch_name(lo)} and {pitch_name(hi)}: "
                      f"widen --range (an octave or more) or use --octave")


def naive_voicing(ch, n, lo):
    """Root position with the root as low as the register allows, then the chord's tones stacked upward: the baseline."""
    tones = [ch["root"]] + [p for p in ch["core"] if p != ch["root"]]
    p = lo
    while p % 12 != ch["root"]:
        p += 1
    stack = [p]
    k = 1
    while len(stack) < n:
        pc = tones[k % len(tones)] if k % len(tones) else ch["root"]
        q = stack[-1] + 1
        while q % 12 != pc:
            q += 1
        stack.append(q)
        k += 1
    return tuple(stack)


def motion(a, b):
    """How far the voices move from voicing a to voicing b (both sorted; semitones summed over the voices)."""
    if len(a) != len(b):
        m = min(len(a), len(b))
        a, b = a[-m:], b[-m:]
    return int(sum(abs(x - y) for x, y in zip(a, b)))


def vocal_band(ctx, b0, b1):
    """(lo, hi) semitones the singer's phrases span while they overlap beats b0..b1, or None."""
    los, his = [], []
    for p in ctx.phrases:
        if p["beat1"] > b0 and p["beat0"] < b1 and p.get("pitch_lo") is not None and p.get("pitch_hi") is not None:
            los.append(float(p["pitch_lo"]))
            his.append(float(p["pitch_hi"]))
    return (min(los) - VOCAL_NEAR, max(his) + VOCAL_NEAR) if los else None


def choose_voicings(ctx, spans, n, kind, take=1):
    """The sequence of voicings, one per span, by dynamic programming over every candidate: least total motion, a gentle top
    voice, the voices kept off the singer's range (--avoid-vocal), the whole kept near the middle of the register. A little
    seeded noise on each candidate's cost makes each take draw from the near-best voicings instead of repeating the one best."""
    if not spans:
        return []
    avoid = float(ctx.v["avoid_vocal"])
    centre = 0.5 * (ctx.lo + ctx.hi)
    cands = []
    node = []
    ctx.simplified = {"asked": n, "chords": 0, "fewer": 0, "closer": 0, "fewest": n}
    for k, (b0, b1, ch) in enumerate(spans):
        cs, used, how = voicings_for(ch, n, ctx.lo, ctx.hi, kind)
        if used != n or how != kind:
            ctx.simplified["chords"] += 1
            ctx.simplified["fewer"] += used != n
            ctx.simplified["closer"] += how != kind
            ctx.simplified["fewest"] = min(ctx.simplified["fewest"], used)
        arr = np.array(cs, float)
        cost = 0.06 * np.abs(arr.mean(axis=1) - centre) + np.abs(R.rng(ctx.seed, take, k + 1, "part:voicing").normal(0.0, 1.0, len(cs)))
        band = vocal_band(ctx, b0, b1) if avoid > 0 else None
        if band is not None:
            inside = ((arr >= band[0]) & (arr <= band[1])).sum(axis=1)
            cost = cost + 1.5 * avoid * inside
        cands.append(cs)
        node.append(cost)
    prev = node[0].copy()
    back = []
    for k in range(1, len(spans)):
        A = np.array(cands[k - 1], float)
        B = np.array(cands[k], float)
        m_ = min(A.shape[1], B.shape[1])                          # voices are matched from the top; a missing voice costs 3
        mv = np.abs(A[:, None, -m_:] - B[None, :, -m_:]).sum(axis=2) + 3.0 * abs(A.shape[1] - B.shape[1])
        top = np.maximum(0.0, np.abs(A[:, None, -1] - B[None, :, -1]) - 4.0)
        tot = prev[:, None] + mv + top
        i = np.argmin(tot, axis=0)
        back.append(i)
        prev = tot[i, np.arange(len(B))] + node[k]
    j = int(np.argmin(prev))
    pick = [j]
    for k in range(len(spans) - 1, 0, -1):
        j = int(back[k - 1][j])
        pick.append(j)
    pick.reverse()
    return [cands[k][pick[k]] for k in range(len(spans))]


def chord_spans_in(ctx):
    """[(beat0, beat1, chord)] over the chosen bars: a chord that goes on from bar to bar is one span; spans stop where the
    chosen bars stop."""
    sel = set(ctx.bars)
    out = []
    for bar in ctx.bars:
        a = ctx.grid.start(bar)
        for s0, s1, ch in ctx.bar_segs[bar]:
            if ch is None or ch.get("rest"):
                note_rest(ctx, "no chord" if ch is None else "a doubtful chord (resting)")
                continue
            b0, b1 = a + s0 / 12.0, a + s1 / 12.0
            if out and abs(out[-1][1] - b0) < 1e-9 and out[-1][2]["label"] == ch["label"] and out[-1][2]["unsure"] == ch["unsure"]:
                out[-1] = (out[-1][0], b1, out[-1][2])
            else:
                out.append((b0, b1, ch))
    return out


def voice_motion_report(spans, volist, n, lo):
    """(average movement per chord change with the chosen voicings, with root-position chords, the number of changes)."""
    chosen, naive, changes = 0, 0, 0
    for k in range(1, len(spans)):
        if spans[k][2]["label"] == spans[k - 1][2]["label"] or abs(spans[k - 1][1] - spans[k][0]) > 1e-9:
            continue
        changes += 1
        chosen += motion(volist[k - 1], volist[k])
        naive += motion(naive_voicing(spans[k - 1][2], n, lo), naive_voicing(spans[k][2], n, lo))
    if not changes:
        return None
    return chosen / float(changes), naive / float(changes), changes


def gen_pad(ctx, take):
    n = int(ctx.v["voices"])
    spans = chord_spans_in(ctx)
    notes, info = [], {}
    if not spans:
        return notes, info
    vo = choose_voicings(ctx, spans, n, ctx.v["voicing"], take)
    info["motion"] = voice_motion_report(spans, vo, n, ctx.lo)
    info["simplified"] = dict(ctx.simplified)
    strike = ctx.v["strike"]
    strike = "change" if strike in ("auto", "cell") else strike
    f = float(ctx.v["follow_kick"])
    held = 0
    live = {}                                                 # pitch -> the Note still sounding
    last_end = None
    for k, (b0, b1, ch) in enumerate(spans):
        bar0 = ctx.grid.locate(b0)[0]
        eff = eff_density(ctx, bar0)
        if eff < REST_BELOW:
            note_rest(ctx, "density too low for the section")
            live = {}
            continue
        # when this chord is struck
        times = [b0]
        if strike in ("bar", "beat", "kick"):
            for bar in range(bar0, ctx.grid.locate(max(b0, b1 - 1e-6))[0] + 1):
                a = ctx.grid.start(bar)
                if strike == "bar":
                    times += [a] if a > b0 + 1e-9 else []
                elif strike == "beat":
                    times += [a + x for x in range(int(math.ceil(ctx.grid.length(bar)))) if b0 + 1e-9 < a + x < b1 - 1e-9]
                else:
                    for slot, st in ctx.kick.get(bar, []):
                        t = a + slot / 12.0
                        if b0 + 1e-9 < t < b1 - 1e-9 and R.rng(ctx.seed, take, bar, f"part:pad:{slot}").random() < f:
                            times.append(t)
        times = sorted(set(times))
        sc = vel_scale(ctx, bar0)
        carry = set(live) if (strike == "change" and last_end is not None and abs(last_end - b0) < 1e-9) else set()
        new_live = {}
        for ti, t in enumerate(times):
            end = times[ti + 1] if ti + 1 < len(times) else b1
            for vi, pitch in enumerate(vo[k]):
                if ti == 0 and pitch in carry and pitch in live:
                    nt = live[pitch]
                    nt.length_beat = end - nt.start_beat
                    nt.tag = "held"
                    new_live[pitch] = nt
                    held += 1
                    continue
                vel = BASE_VEL["pad"] * sc - 3.0 * (len(vo[k]) - 1 - vi) * 0.5 + (4 if ti == 0 else 0)
                nt = Note(t, max(0.05, end - t), pitch, int(round(min(127, max(1, vel)))), 0, "")
                notes.append(nt)
                if ti + 1 == len(times):
                    new_live[pitch] = nt
        live = new_live
        last_end = b1
    info["held"] = held
    info["voicings"] = [list(v) for v in vo]
    info["spans"] = spans
    return notes, info


def gen_comp(ctx, take):
    n = int(ctx.v["voices"])
    spans = chord_spans_in(ctx)
    notes, info = [], {}
    if not spans:
        return notes, info
    vo = choose_voicings(ctx, spans, n, ctx.v["voicing"], take)
    info["motion"] = voice_motion_report(spans, vo, n, ctx.lo)
    info["simplified"] = dict(ctx.simplified)
    starts = [s[0] for s in spans]
    f = float(ctx.v["follow_kick"])
    use_kick = ctx.v["strike"] == "kick"
    for bar in ctx.bars:
        g = R.rng(ctx.seed, take, bar, "part:comp")
        eff = eff_density(ctx, bar)
        if eff < REST_BELOW:
            note_rest(ctx, "density too low for the section")
            continue
        L = ctx.grid.length(bar)
        nslots = int(round(L * 12))
        kind = ctx.kinds[bar - 1]
        a0 = ctx.grid.start(bar)
        hits = []
        if use_kick and ctx.kick.get(bar):
            for slot, st in ctx.kick[bar]:
                if g.random() < f:
                    hits.append((slot, 5))
        if not hits:
            c = pick_cell("comp", 1.0 + 7.0 * eff, ctx.v["complexity"], g, ctx.v["cell"])
            seen = set()
            for a, b in cell_hits(c, int(round(L * 4))):
                s = snap(a * 3, kind)
                if s < nslots and s not in seen:
                    seen.add(s)
                    hits.append((s, max(1, b)))
        hits.sort()
        for hi_, (slot, ln) in enumerate(hits):
            t = a0 + slot / 12.0
            i = bisect_right(starts, t + 1e-9) - 1
            if i < 0 or t >= spans[i][1] - 1e-9:
                continue
            nxt = a0 + hits[hi_ + 1][0] / 12.0 if hi_ + 1 < len(hits) else a0 + nslots / 12.0
            end = min(spans[i][1], t + ln * 3 / 12.0, nxt)
            if end - t < 0.05:
                continue
            on = slot % 12 == 0
            sc = vel_scale(ctx, bar)
            for vi, pitch in enumerate(vo[i]):
                vel = BASE_VEL["comp"] * sc + (6 if on else 0) - 1.5 * (len(vo[i]) - 1 - vi)
                notes.append(Note(t, end - t, pitch, int(round(min(127, max(1, vel)))), 0, "stab"))
    info["voicings"] = [list(v) for v in vo]
    info["spans"] = spans
    return notes, info


# ================================================================ arp
def gen_arp(ctx, take):
    notes, info = [], {"rate_note": "", "triplet_bars": 0}
    base_slots, base_trip, rate_name = parse_rate(ctx.v["rate"])
    octs = int(ctx.v["octaves"])
    pat = ctx.v["pattern"]
    gate = float(ctx.v["gate"])
    cx = float(ctx.v["complexity"])
    avoid = float(ctx.v["avoid_vocal"])
    state = {}                                                # chord label -> position, reset when the chord changes
    last_ch = None
    pos = 0
    direction = 1
    for bar in ctx.bars:
        g = R.rng(ctx.seed, take, bar, "part:arp")
        eff = eff_density(ctx, bar)
        if eff < REST_BELOW:
            note_rest(ctx, "density too low for the section")
            continue
        kind = ctx.kinds[bar - 1]
        step = base_slots
        if kind in ("8t", "16t") and not base_trip and base_slots in (6, 3):
            step = 4 if base_slots == 6 else 2
            info["triplet_bars"] += 1
        L = ctx.grid.length(bar)
        nslots = int(round(L * 12))
        a0 = ctx.grid.start(bar)
        keep_p = min(1.0, 0.55 + 0.6 * eff)
        for slot in range(0, nslots, step):
            if nslots - slot < step * 0.5:
                break
            t = a0 + slot / 12.0
            ch = chord_at(ctx, t)
            if ch is None or ch.get("rest"):
                note_rest(ctx, "no chord" if ch is None else "a doubtful chord (resting)")
                last_ch = None
                continue
            tones = ch["tones"]
            pool = sorted(p for p in range(ctx.lo, ctx.hi + 1) if p % 12 in tones)
            roots = [p for p in pool if p % 12 == ch["root"]]
            if not roots:
                continue
            fit = [r for r in roots if r + 12 * octs <= ctx.hi] or roots[:1]
            band = vocal_band(ctx, t, t + 1e-3) if avoid >= 0.5 else None
            width = len(set(tones)) * octs + 1
            if band is not None and len(fit) > 1:                 # the octave of the pattern with the fewest notes on the singer
                fit = sorted(fit, key=lambda r: (sum(band[0] <= q <= band[1] for q in pool[pool.index(r):pool.index(r) + width]), r))
            i0 = pool.index(fit[0])
            pool = pool[i0:i0 + width]
            if band is not None:
                free = [p for p in pool if not band[0] <= p <= band[1]]
                if len(free) >= 3:
                    pool = free
            m = len(pool)
            if ch["label"] != last_ch:
                pos, direction = 0, 1
                last_ch = ch["label"]
            if m == 1:
                idx = 0
            elif pat == "up":
                idx = pos % m
            elif pat == "down":
                idx = (m - 1) - (pos % m)
            elif pat == "updown":
                cyc = 2 * m - 2
                q = pos % cyc
                idx = q if q < m else cyc - q
            else:
                if pos:
                    w2 = 0.1 + 0.2 * cx
                    mv = int(g.choice([-1, 1, 2, -2], p=np.array([0.4, 0.4, w2, w2]) / (0.8 + 2 * w2)))
                    pos_idx = state.get("rw", 0) + mv
                    if pos_idx < 0 or pos_idx >= m:
                        pos_idx = state.get("rw", 0) - mv
                    state["rw"] = max(0, min(m - 1, pos_idx))
                else:
                    state["rw"] = int(g.integers(0, m))
                idx = state["rw"]
            pos += 1
            if g.random() > keep_p:
                continue
            pitch = pool[min(idx, m - 1)]
            if cx > 0 and g.random() < 0.12 * cx and pitch + 12 <= ctx.hi:
                pitch += 12
            on = slot % 12 == 0
            vel = BASE_VEL["arp"] * vel_scale(ctx, bar) + (10 if slot == 0 else 5 if on else -3)
            length = max(0.05, gate * step / 12.0)
            notes.append(Note(t, length, pitch, int(round(min(127, max(1, vel)))), 0, ""))
    info["rate"] = rate_name
    return notes, info


# ================================================================ melody: counter and hook
_STEP_COST = {0: 2.0, 1: 0.0, 2: 0.0, 3: 1.6, 4: 1.8, 5: 2.8, 6: 3.5, 7: 3.5, 8: 5.0, 9: 5.0, 10: 7.0, 11: 7.0, 12: 7.0}


def _interval_cost(ad):
    out = np.full(ad.shape, 12.0)
    for k, v in _STEP_COST.items():
        out = np.where(ad == k, v, out)
    return out


def _contour(kind, t):
    if kind == "arch":
        return math.sin(math.pi * t)
    if kind == "rise":
        return t
    if kind == "fall":
        return 1.0 - t
    return 0.5 + 0.5 * math.sin(2 * math.pi * t)


def melody_dp(items, lo, hi, complexity=0.3, contour="arch", targets=None, hint=None, centre_w=0.0, nct_w=None):
    """Pitches for a run of notes, by dynamic programming: chord tones on strong beats and at the end of a phrase, other scale
    tones only between steps, mostly stepwise motion, a leap over a fourth followed by a step the other way, the phrase's
    shape. Each item: {strong, end, tones (pitch classes), pool (pitch classes), run, t (0..1 in its run)}. `targets` gives
    the interval wanted before each item (a motif's shape). Returns a pitch for each item."""
    n = len(items)
    if n == 0:
        return []
    span = float(max(1, hi - lo))
    cands, nodes, ncts = [], [], []
    for k, it in enumerate(items):
        tones, pool = set(it["tones"]), set(it["pool"]) | set(it["tones"])
        want = tones if (it["strong"] or it["end"]) else pool
        cs = [p for p in range(lo, hi + 1) if p % 12 in want] or [p for p in range(lo, hi + 1) if p % 12 in pool] or [int((lo + hi) // 2)]
        cs = np.array(cs, int)
        nct = np.array([(p % 12) not in tones for p in cs])
        c = nct * (nct_w if nct_w is not None else 1.0 + 2.0 * (1.0 - complexity))
        if contour != "free":
            c = c + 3.0 * np.abs(cs - (lo + _contour(contour, it["t"]) * span)) / span
        if centre_w:
            c = c + centre_w * np.abs(cs - (lo + 0.4 * span)) / span * 3.0
        if hint is not None and k == 0:
            c = c + 0.4 * np.abs(cs - hint)
        cands.append(cs)
        nodes.append(c)
        ncts.append(nct)
    INF = 1e9
    prev = np.full((len(cands[0]), 3), INF)
    prev[:, 0] = nodes[0]
    back = [None]
    for k in range(1, n):
        a, b = cands[k - 1], cands[k]
        if items[k]["run"] != items[k - 1]["run"]:
            gj, gs = np.unravel_index(int(np.argmin(prev)), prev.shape)
            new = np.full((len(b), 3), INF)
            new[:, 0] = prev[gj, gs] + nodes[k]
            bi = np.full((len(b), 3), gj, int)
            bs = np.full((len(b), 3), gs, int)
            back.append((bi, bs))
            prev = new
            continue
        d = b[None, :] - a[:, None]
        ad = np.abs(d)
        base = _interval_cost(ad)
        if targets is not None and targets[k] is not None:
            base = base * 0.5 + 1.0 * np.abs(d - targets[k])
        base = base + (ncts[k][None, :] & (ad > 2)) * 3.0 + (ncts[k - 1][:, None] & (ad > 2)) * 3.0
        sp = np.where(d > 5, 1, np.where(d < -5, 2, 0))
        best = np.full(d.shape, INF)
        arg_s = np.zeros(d.shape, int)
        for s in range(3):
            if s == 1:
                pen = np.where((d >= -2) & (d < 0), 0.0, 4.0)
            elif s == 2:
                pen = np.where((d <= 2) & (d > 0), 0.0, 4.0)
            else:
                pen = np.zeros(d.shape)
            val = prev[:, s][:, None] + pen
            upd = val < best
            best = np.where(upd, val, best)
            arg_s = np.where(upd, s, arg_s)
        tot = best + base
        new = np.full((len(b), 3), INF)
        bi = np.zeros((len(b), 3), int)
        bs = np.zeros((len(b), 3), int)
        cols = np.arange(len(b))
        for s2 in range(3):
            masked = np.where(sp == s2, tot, INF)
            i = np.argmin(masked, axis=0)
            new[:, s2] = masked[i, cols]
            bi[:, s2] = i
            bs[:, s2] = arg_s[i, cols]
        new = np.where(new < INF / 2, new + nodes[k][:, None], INF)
        prev = new
        back.append((bi, bs))
    j, s = np.unravel_index(int(np.argmin(prev)), prev.shape)
    out = [0] * n
    for k in range(n - 1, -1, -1):
        out[k] = int(cands[k][j])
        if k:
            bi, bs = back[k]
            j, s = int(bi[j, s]), int(bs[j, s])
    return out


def pentatonic(scale_list, mode):
    idx = (0, 2, 3, 4, 6) if mode in ("minor", "dorian", "phrygian", "locrian") else (0, 1, 2, 4, 5)
    return {scale_list[i] for i in idx}


def _item(ctx, bar, t_abs, strong, ch, pool_kind):
    key = ctx.keys[bar]
    scale = key["scale_list"]
    tones = ch["tones"] if ch is not None else []
    if pool_kind == "penta":
        pool = pentatonic(scale, key["key"]["mode"]) | set(tones)
    else:
        pool = set(scale) | set(tones)
    return {"strong": strong, "end": False, "tones": list(tones), "pool": sorted(pool), "run": 0, "t": 0.0, "bar": bar, "beat": t_abs}


def _runs(items, notes_end):
    """Number the runs (a run is a phrase: notes less than 3 beats apart) and give each item its place in its run."""
    run, start = 0, 0
    for k, it in enumerate(items):
        if k and it["beat"] - notes_end[k - 1] > 3.0:
            run += 1
            for q in range(start, k):
                items[q]["t"] = (q - start) / float(max(1, k - 1 - start))
            items[k - 1]["end"] = True
            start = k
        it["run"] = run
    for q in range(start, len(items)):
        items[q]["t"] = (q - start) / float(max(1, len(items) - 1 - start))
    if items:
        items[-1]["end"] = True


def gen_counter(ctx, take):
    notes, info = [], {"over_vocal": 0, "dropped_for_vocal": 0}
    avoid = float(ctx.v["avoid_vocal"])
    legato = float(ctx.v["legato"])
    cx = float(ctx.v["complexity"])
    items, raw = [], []
    for bar in ctx.bars:
        g = R.rng(ctx.seed, take, bar, "part:counter")
        eff = eff_density(ctx, bar)
        if eff < REST_BELOW:
            note_rest(ctx, "density too low for the section")
            continue
        L = ctx.grid.length(bar)
        kind = ctx.kinds[bar - 1]
        a0 = ctx.grid.start(bar)
        c = pick_cell("melody", 1.5 + 5.0 * eff, cx, g, ctx.v["cell"])
        strong = {int(round(b * 12)) for b in strong_beats(L)}
        placed = set()
        for a, b in cell_hits(c, int(round(L * 4))):
            slot = snap(a * 3, kind)
            if slot in placed or slot >= int(round(L * 12)):
                continue
            placed.add(slot)
            t = a0 + slot / 12.0
            ch = chord_at(ctx, t)
            if ch is None or ch.get("rest"):
                note_rest(ctx, "no chord" if ch is None else "a doubtful chord (resting)")
                continue
            length = max(0.1, b * 3 / 12.0 * legato)
            length = min(length, a0 + L - t)
            fit = fit_vocal(ctx, g, t, length, avoid)
            if fit is None:
                info["dropped_for_vocal"] += 1
                continue
            t, length = fit
            if ctx.vocal_known and window_of(ctx, t) is None:
                info["over_vocal"] += 1
            it = _item(ctx, bar, t, slot in strong, ch, "scale")
            items.append(it)
            raw.append((t, length, bar))
    if info["dropped_for_vocal"]:
        note_rest(ctx, "notes that would land on the singer (lower --avoid-vocal or --margin to allow them)", info["dropped_for_vocal"])
    if not items:
        return notes, info
    _runs(items, [r[0] + r[1] for r in raw])
    pitches = melody_dp(items, ctx.lo, ctx.hi, cx, ctx.v["contour"], nct_w=0.6 + 1.2 * (1.0 - cx))
    for it, (t, length, bar), p in zip(items, raw, pitches):
        sc = vel_scale(ctx, bar)
        vel = BASE_VEL["counter"] * sc + (6 if it["strong"] else 0)
        notes.append(Note(t, length, p, int(round(min(127, max(1, vel)))), 0, ""))
    info["runs"] = items[-1]["run"] + 1
    return notes, info


def make_motif(ctx, g):
    """A motif of --motif-bars bars: where its notes fall (slots from its start) and the interval wanted before each."""
    nb = int(ctx.v["motif_bars"])
    onsets, off = [], 0
    for b in range(nb):
        c = pick_cell("melody", 3.0 + 1.5 * ctx.density, ctx.v["complexity"], g, ctx.v["cell"])
        L = 4.0
        for a, ln in cell_hits(c, 16):
            onsets.append((off + a * 3, ln * 3))
        off += int(L * 12)
    choices = np.array([-7, -5, -4, -3, -2, -1, 0, 1, 2, 3, 4, 5, 7])
    wts = np.array([0.02, 0.05, 0.05, 0.09, 0.2, 0.1, 0.07, 0.1, 0.2, 0.09, 0.05, 0.05, 0.02])
    ivs, cum = [None], 0
    for _ in range(len(onsets) - 1):
        iv = int(g.choice(choices, p=wts / wts.sum()))
        if abs(cum + iv) > 9:
            iv = -iv
        cum += iv
        ivs.append(iv)
    return {"onsets": onsets, "intervals": ivs, "bars": nb}


def realise(ctx, motif, bar0, variation, g, avoid, center_hint=None):
    """The motif played from bar bar0 in the chords and key found there: [(Note, item)] or None when too little of it fits."""
    onsets = list(motif["onsets"])
    ivs = list(motif["intervals"])
    if variation == "invert":
        ivs = [None if x is None else -x for x in ivs]
    elif variation == "truncate":
        keep = max(2, int(math.ceil(0.6 * len(onsets))))
        onsets, ivs = onsets[:keep], ivs[:keep]
    elif variation == "displace":
        onsets = [(a + 6, ln) for a, ln in onsets]
    # absolute beats of each onset, through the bars' real lengths
    bar_slots = []
    b = bar0
    for _ in range(int(motif["bars"]) + 1):
        bar_slots.append((b, int(round(ctx.grid.length(b) * 12)) if b <= ctx.n_bars else 48))
        b += 1
    kept, last_idx = [], -1
    items, raw, targets = [], [], []
    total = 0
    acc = 0
    for k, (a, ln) in enumerate(onsets):
        bar, off = None, a
        for bb, ns in bar_slots:
            if off < ns:
                bar = bb
                break
            off -= ns
        if bar is None or bar > ctx.n_bars or bar not in ctx.keys or bar not in set(ctx.bars):
            continue
        kind = ctx.kinds[bar - 1]
        slot = snap(off, kind)
        t = ctx.grid.start(bar) + slot / 12.0
        ch = chord_at(ctx, t)
        if ch is None or ch.get("rest"):
            continue
        length = max(0.1, ln / 12.0 * float(ctx.v["legato"]))
        length = min(length, ctx.grid.start(bar + 1) - t)
        fit = fit_vocal(ctx, g, t, length, avoid)
        if fit is None:
            continue
        t, length = fit
        strong = slot in {int(round(x * 12)) for x in strong_beats(ctx.grid.length(bar))}
        it = _item(ctx, bar, t, strong, ch, "penta")
        iv = ivs[k] if k < len(ivs) else None
        acc_iv = None if not items else (iv if last_idx == k - 1 else sum(x for x in ivs[last_idx + 1:k + 1] if x is not None))
        targets.append(acc_iv)
        items.append(it)
        raw.append((t, length, bar))
        last_idx = k
    if len(items) < max(2, int(math.ceil(0.6 * len(onsets)))):
        return None
    items[-1]["end"] = True
    for q, it in enumerate(items):
        it["t"] = q / float(max(1, len(items) - 1))
    pitches = melody_dp(items, ctx.lo, ctx.hi, ctx.v["complexity"], "free", targets, center_hint, centre_w=0.8,
                        nct_w=0.2 + 0.4 * (1.0 - float(ctx.v["complexity"])))
    out = []
    for it, (t, length, bar), p in zip(items, raw, pitches):
        vel = BASE_VEL["hook"] * vel_scale(ctx, bar) + (6 if it["strong"] else 0)
        out.append(Note(t, length, p, int(round(min(127, max(1, vel)))), 0, ""))
    return out


def gen_hook(ctx, take):
    notes, info = [], {"placements": 0, "skipped": 0, "variations": {}, "motif": None}
    ms = int(ctx.v["motif_seed"])
    gm = R.rng(ms, 1, 0, "part:hook-motif") if ms else R.rng(ctx.seed, take, 0, "part:hook-motif")
    motif = make_motif(ctx, gm)
    info["motif"] = {"bars": motif["bars"], "notes": len(motif["onsets"]), "intervals": [x for x in motif["intervals"] if x is not None]}
    avoid = float(ctx.v["avoid_vocal"])
    nb = int(motif["bars"])
    # sections: placements step through each run of chosen bars in a section
    secs = []
    for s in ctx.sheet["sections"]:
        bars = [b for b in ctx.bars if s["bar0"] <= b <= s["bar1"]]
        if bars:
            secs.append((s, bars))
    if not secs and ctx.bars:
        secs = [({"id": "song", "name": "song"}, list(ctx.bars))]
    for s, bars in secs:
        first = True
        k = 0
        bset = set(bars)
        for bar in bars:
            if (bar - bars[0]) % nb:
                continue
            if not all((bar + j) in bset for j in range(nb)):
                continue
            g = R.rng(ctx.seed, take, bar, "part:hook")
            eff = eff_density(ctx, bar)
            if eff < REST_BELOW:
                note_rest(ctx, "density too low for the section")
                continue
            p_place = min(1.0, max(0.2, 0.3 + 0.9 * eff))
            if not first and g.random() > p_place:
                continue
            variation = "none" if first else ["same", "same", "invert", "displace", "truncate"][int(g.integers(0, 5))]
            got = realise(ctx, motif, bar, variation, g, avoid, int(ctx.lo + 0.4 * (ctx.hi - ctx.lo)))
            if got is None:
                if first:
                    info["skipped"] += 1
                    note_rest(ctx, "no room for the hook in the vocal's gaps", 1)
                continue
            for nt in got:
                nt.tag = "motif" if variation == "none" else variation
            notes += got
            info["placements"] += 1
            info["variations"][variation] = info["variations"].get(variation, 0) + 1
            first = False
    return notes, info


GEN = {"bass": gen_bass, "pad": gen_pad, "comp": gen_comp, "arp": gen_arp, "counter": gen_counter, "hook": gen_hook}


# ================================================================ feel
class _Feel:
    """Which of the song's measured players give each note its timing habit, and what was not measured."""

    def __init__(self, sheet, role, share):
        self.role = role
        self.share = float(share)
        self.sheet = sheet
        want = [FEEL_OF[role]] + (["kick"] if role == "bass" else [])
        self.used = []
        for r in want:
            rf, measured = S.feel_role(sheet, r)
            own = S.jitter_cap_ms(sheet, r)
            self.used.append((r, measured, rf.get("n", 0) if measured else 0, min(own, SD_CAP_MS) * self.share))

    def describe(self):
        got = [f"{r} ({n} notes, white jitter {j:.1f} ms)" for r, m, n, j in self.used if m]
        lack = [r for r, m, n, j in self.used if not m]
        out = []
        if got:
            out.append("measured on the song's own players: " + ", ".join(got))
        if lack:
            out.append("no measurement for " + ", ".join(lack) + f": the stated defaults (every offset 0, {S.DEFAULT_JITTER_MS:g} ms "
                       f"of white jitter, of which {self.share * 100:.0f} percent is added)")
        return out


def humanise(ctx, notes, take):
    """The notes with the song's feel. A bass note on a kick takes the kick's habit; the rest take the instrument's own."""
    part_name, part_role = PART_OF[ctx.role]
    if not notes:
        return []
    amounts = {"feel": float(ctx.v["feel"]), "swing": 1.0, "jitter": float(ctx.v["jitter"]), "velocity": 1.0, "take": take,
               "timemap": ctx.tm, "grid": ctx.grid}
    groups = [(FEEL_OF[ctx.role], list(notes))]
    if ctx.role == "bass":
        groups = [("kick", [n for n in notes if n.tag.startswith("kick")]), ("bass", [n for n in notes if not n.tag.startswith("kick")])]
    out = []
    for role, ns in groups:
        if not ns:
            continue
        src = Part(part_name, part_role, ns, {})
        if SHARED is None:
            out += [n.copy() for n in ns]
            continue
        am = dict(amounts)
        am["role"] = role
        newp, _ = SHARED.apply(src, ctx.sheet, am, ctx.seed)
        out += newp.notes
    return sort_notes(out)


# ================================================================ measuring a take
def measure(ctx, raw, played, info, loose=False):
    """What was checked, by arithmetic on the notes (never by ear)."""
    m = {"notes": len(raw)}
    if not raw:
        return m
    strong_n = strong_ct = all_ct = in_scale = in_key_or_chord = 0
    for n in raw:
        bar, bib = ctx.grid.locate(n.start_beat)
        bar = min(max(bar, 1), ctx.n_bars)
        ch = chord_at(ctx, n.start_beat)
        pcs = set(ch["pcs"]) if ch is not None and not ch.get("rest") else set()
        sc = ctx.keys[bar]["scale"]
        pc = n.pitch % 12
        if any(abs(bib - s) < (0.09 if loose else 1e-6) for s in strong_beats(ctx.grid.length(bar))):
            strong_n += 1
            strong_ct += pc in pcs
        all_ct += pc in pcs
        in_scale += pc in sc
        in_key_or_chord += pc in sc or pc in pcs
    m.update({"strong_notes": strong_n, "strong_chord_tones": strong_ct, "chord_tones": all_ct, "in_scale": in_scale,
              "in_key_or_chord": in_key_or_chord,
              "low": min(n.pitch for n in raw), "high": max(n.pitch for n in raw),
              "in_range": all(ctx.lo <= n.pitch <= ctx.hi for n in raw),
              "out_of_scale_tags": sorted({n.tag for n in raw if n.pitch % 12 not in ctx.keys[min(max(ctx.grid.locate(n.start_beat)[0], 1), ctx.n_bars)]["scale"]})})
    if ctx.role == "bass":
        on_slot = 0
        in_kick_bars = 0
        for n in raw:
            bar, bib = ctx.grid.locate(n.start_beat)
            if bar in ctx.kick and ctx.v["follow_kick"] >= KICK_IGNORED_BELOW:
                in_kick_bars += 1
                on_slot += any(abs(s - bib * 12) <= (1.0 if loose else 1e-6) for s, _ in ctx.kick[bar])
        m["kick_bar_notes"] = in_kick_bars
        m["on_kick_slot"] = on_slot
        if ctx.kick_beats and played:
            times = np.sort(np.array([ctx.tm.sec(b) + o / 1000.0 for b, o in ctx.kick_beats]))
            near = 0
            for n in played:
                bar = ctx.grid.locate(n.start_beat)[0]
                if bar not in ctx.kick or ctx.v["follow_kick"] < KICK_IGNORED_BELOW:
                    continue
                t = float(ctx.tm.sec(n.start_beat))
                j = int(np.searchsorted(times, t))
                d = min(abs(t - times[k]) for k in (j - 1, j) if 0 <= k < len(times))
                near += d * 1000.0 <= NEAR_KICK_MS
            m["near_kick_played"] = int(near)
    if ctx.role in ("counter", "hook"):
        seq = sort_notes(raw)
        moves = [b.pitch - a.pitch for a, b in zip(seq, seq[1:]) if b.start_beat - a.end < 3.0]
        moving = [x for x in moves if x]
        m["moves"] = len(moving)
        m["steps"] = sum(1 for x in moving if abs(x) <= 2)
        leaps = [(k, x) for k, x in enumerate(moves) if abs(x) > 5]
        m["leaps"] = len(leaps)
        m["leaps_recovered"] = sum(1 for k, x in leaps if k + 1 < len(moves) and 1 <= abs(moves[k + 1]) <= 2 and moves[k + 1] * x < 0)
        m["span"] = max(n.pitch for n in raw) - min(n.pitch for n in raw)
    if ctx.role in ("counter", "hook") and ctx.vocal_known:
        inside = sum(1 for n in raw if any(g0 - 1e-6 <= n.start_beat and n.end <= g1 + 1e-6 for g0, g1 in ctx.gaps))
        m["in_gaps"] = inside
    if ctx.role in ("pad", "comp", "arp") and ctx.phrases:
        sounding = inside = 0
        for n in raw:
            band = vocal_band(ctx, n.start_beat, n.end)
            if band is not None:
                sounding += 1
                inside += band[0] <= n.pitch <= band[1]
        if sounding:
            m["vocal_sounding"], m["in_vocal_band"] = sounding, inside
    if info.get("motion"):
        a, b, c = info["motion"]
        m.update({"motion_chosen": a, "motion_naive": b, "chord_changes": c})
    return m


def vocal_band_line(ctx, m):
    """How many notes that sound while the singer sings are inside the singer's pitch range (plus VOCAL_NEAR semitones either
    side), and, when some are, whether a move of the register would leave more room."""
    a, b = m["in_vocal_band"], m["vocal_sounding"]
    line = (f"the singer's range: {a} of {b} notes that sound while the singer sings are within {VOCAL_NEAR} semitones of it "
            f"({pct(a, b)}; --avoid-vocal {ctx.v['avoid_vocal'] * 100:.0f}%)")
    if a and float(ctx.v["avoid_vocal"]) > 0:
        k, before, after = octave_clear_of_singer(ctx, 1)
        if before and k and before - after >= 4:
            line += (f"; the register {pitch_name(ctx.lo)} to {pitch_name(ctx.hi)} overlaps the singer's range, "
                     f"so --octave {int(ctx.v['octave']) + k} would leave more room")
        elif before and a > 0.25 * b:
            line += (f"; the register {pitch_name(ctx.lo)} to {pitch_name(ctx.hi)} overlaps the singer's range and no move of an "
                     f"octave leaves more room, so some notes cannot keep clear")
    return line


def pct(a, b):
    return "n/a" if not b else f"{100.0 * a / b:.0f}%"


def measure_lines(ctx, m):
    if not m.get("notes"):
        return []
    out = []
    if "strong_notes" in m:
        out.append(f"strong beats: {m['strong_chord_tones']} of {m['strong_notes']} notes on the strong beats (1 and 3; only 1 in a bar under 4 beats) are chord tones ({pct(m['strong_chord_tones'], m['strong_notes'])}); "
                   f"all notes: {pct(m['chord_tones'], m['notes'])} chord tones, {pct(m['in_scale'], m['notes'])} in the key's scale, "
                   f"{pct(m['in_key_or_chord'], m['notes'])} in the scale or the chord under them")
        out.append(f"register: {pitch_name(m['low'])} to {pitch_name(m['high'])} (asked {pitch_name(ctx.lo)} to {pitch_name(ctx.hi)}): "
                   + ("every note inside it" if m["in_range"] else "SOME NOTES ARE OUTSIDE IT"))
    if ctx.role == "bass" and ctx.has_kicks:
        out.append(f"locked to the kick: {m.get('on_kick_slot', 0)} of {m.get('kick_bar_notes', 0)} notes in bars that have a kick sit on one "
                   f"({pct(m.get('on_kick_slot', 0), m.get('kick_bar_notes', 0))}; asked {ctx.v['follow_kick'] * 100:.0f}%)"
                   + (f"; after the feel, {m['near_kick_played']} are within {NEAR_KICK_MS:g} ms of the kick as it was played" if "near_kick_played" in m else ""))
    if "moves" in m and m["moves"]:
        out.append(f"melody: {m['steps']} of {m['moves']} moves are steps of a tone or less ({pct(m['steps'], m['moves'])}); "
                   f"{m['leaps']} leap{'s' if m['leaps'] != 1 else ''} over a fourth, {m['leaps_recovered']} followed by a step back the other way; "
                   f"the whole part spans {m['span']} semitones")
    if "in_gaps" in m:
        out.append(f"vocal gaps: {m['in_gaps']} of {m['notes']} notes sit wholly in a gap in the singing ({pct(m['in_gaps'], m['notes'])}; "
                   f"asked to leave out {ctx.v['avoid_vocal'] * 100:.0f}% of the notes that would land on the singer)")
    if "vocal_sounding" in m:
        out.append(vocal_band_line(ctx, m))
    if "motion_chosen" in m:
        out.append(f"voice leading: the voices move {m['motion_chosen']:.1f} semitones in all per chord change, against "
                   f"{m['motion_naive']:.1f} for root-position chords ({m['chord_changes']} changes)")
    return out


# ================================================================ a take
class Take:
    pass


def extra_lines(ctx, tk):
    """What the person should know about a take beyond the counts: a pad or comp that had to be simplified to fit its register,
    and a bass whose share on the kick could not reach a low --follow-kick."""
    out = []
    sp = tk.info.get("simplified")
    if sp and sp.get("chords"):
        n_spans = len(tk.info.get("spans") or [])
        bits = []
        if sp["fewer"]:
            bits.append(f"{sp['fewer']} with fewer voices (down to {sp['fewest']})")
        if sp["closer"]:
            bits.append(f"{sp['closer']} with the notes closer together")
        out.append(f"the register {pitch_name(ctx.lo)} to {pitch_name(ctx.hi)} has no room for {sp['asked']} voices "
                   f"{ctx.v['voicing']} in {sp['chords']} of {n_spans} chords: {', '.join(bits)}; every note is still a tone of its "
                   f"chord. A wider --range or another --octave gives them room")
    m = tk.measure
    f = float(ctx.v["follow_kick"])
    if ctx.role == "bass" and tk.info.get("extra_short") and m.get("kick_bar_notes"):
        share = m["on_kick_slot"] / float(m["kick_bar_notes"])
        if share > f + 0.03:
            out.append(f"--follow-kick {f * 100:.0f}% is lower than this song lets it go: the bass always plays the kicks it "
                       f"keeps ({m['on_kick_slot']} here) and a bar has only so many other places for a note, so {share * 100:.0f}% is about the lowest "
                       f"share here ({tk.info['extra_short']} off-beat notes short)")
    return out


def make_take(ctx, take, old_notes=None, lock=()):
    ctx.rests = {}
    ctx.extra_short = 0
    raw, info = GEN[ctx.role](ctx, take)
    raw = sort_notes(raw)
    if ctx.role in MONO:
        raw = deoverlap(raw, "mono")
    played = humanise(ctx, raw, take)
    if ctx.role in MONO:
        played = deoverlap(played, "mono")
    if old_notes is not None and lock:
        played = keep_locked_bars(played, old_notes, set(lock), ctx.grid)
        raw = keep_locked_bars(raw, old_notes, set(lock), ctx.grid)
    tk = Take()
    tk.n = take
    name, prole = PART_OF[ctx.role]
    meta = {"generator": "hypnomix part", "role": ctx.role, "seed": ctx.seed, "take": take, "bars": ctx.how}
    tk.part = Part(name, prole, played, meta)
    tk.grid_part = Part(name, prole, raw, meta)
    tk.info = info
    tk.rests = dict(ctx.rests)
    tk.measure = measure(ctx, raw, played, info, loose=bool(old_notes is not None and lock))
    return tk


# ================================================================ the command
def fade_end(y, sr, ms=FADE_END_MS):
    """The sketch with its last few milliseconds faded out (equal power), so a note still sounding when the song ends does not
    end in a click. The length is unchanged and the peak can only go down."""
    y = np.array(y, dtype=np.float32, copy=True)
    n = min(len(y), int(round(sr * ms / 1000.0)))
    if n > 1:
        ramp = np.cos(np.linspace(0.0, 0.5 * np.pi, n, dtype=np.float64)).astype(np.float32)
        y[-n:] *= ramp if y.ndim == 1 else ramp[:, None]
    return y


def _unused_notes(run, values):
    used = USES[values["role"]] | ALWAYS
    out = sorted(k for k in values.given if k not in used)
    if out:
        run.warn(f"not used by {values['role']}: " + ", ".join("--" + k.replace("_", "-") for k in out) + " (ignored)")


def _existing(run, sheet, role, ctx):
    ex = (sheet.get("existing_roles") or {})
    key = {"bass": "bass", "pad": "pad", "comp": "keys", "arp": "keys", "counter": "lead", "hook": "lead"}[role]
    keys = [key] + (["pad"] if role == "comp" and "pad" in ex else [])
    for k in dict.fromkeys(keys):
        r = ex.get(k)
        if r and (r.get("tracks") or r.get("midi_lo") is not None):
            where = ""
            if r.get("midi_lo") is not None and r.get("midi_hi") is not None:
                where = f" ({pitch_name(r['midi_lo'])} to {pitch_name(r['midi_hi'])})"
                overlap = r["midi_lo"] <= ctx.hi and r["midi_hi"] >= ctx.lo
                where += (" and this part's register overlaps it, so use --octave or --range to keep them apart" if overlap else "")
            tracks = ", ".join(r.get("tracks") or [])
            run.warn(f"the song already has {k}{' on ' + tracks if tracks else ''}{where.split(' and this')[0]}: "
                     f"this is a second one, written beside yours, never in place of it"
                     + ("; its register overlaps yours, so use --octave or --range to keep them apart" if "overlaps" in where else ""))


def _lock_source(run, ctx):
    """(folder name, manifest, [Part]) of the take --lock keeps from: the newest earlier part run in --out that is the SAME ROLE
    (a bass take is never kept inside a pad), its kept take, else its first. A CreateError when there is none."""
    from hypnomix.create import smf
    seen = []
    for _, folder in reversed(run._runs()):
        man = O.load_manifest(folder)
        if not man:
            continue
        was = str((man.get("params") or {}).get("role") or "")
        if was and was != ctx.role:
            seen.append(f"{folder.name} ({was})")
            continue
        takes = man.get("takes") or []
        kept = [t["n"] for t in takes if t.get("kept")]
        want = kept[0] if kept else (takes[0]["n"] if takes else None)
        for t in takes:
            if t["n"] == want:
                for f in t["files"]:
                    if f["kind"] == "mid" and (folder / f["name"]).is_file():
                        return folder.name, man, smf.read_smf(folder / f["name"])[0]
    other = f": it holds only {', '.join(seen)}" if seen else ""
    raise CreateError(f"--lock found no earlier {ctx.role} run in {run.out.name}{other}. A take is kept only from a run of the same role: "
                      f"make one first with --out, then lock the bars you like")


def _check_lock_source(run, sheet, ctx, folder, man):
    """The bars named in --lock should be bars both runs play: a bar this run does not play is kept as it was, not remade, and
    a bar the earlier take never played has nothing to keep, so it is left empty. A different lead sheet is said."""
    pp = man.get("params") or {}
    if man.get("lead_sheet_hash") and run.sheet_hash and man["lead_sheet_hash"] != run.sheet_hash:
        run.warn(f"the lead sheet is not the one {folder} was made from: the bars kept are the old notes as they were, "
                 f"whatever the chords now are")
    try:
        old_bars = set(select_bars(sheet, {"bars": pp.get("bars", ""), "sections": pp.get("sections", "")})[0])
    except CreateError:
        old_bars = None
    now = set(ctx.bars)
    outside = [b for b in run.lock if b not in now]
    if outside:
        run.warn(f"locked bar{'s' if len(outside) != 1 else ''} {_bar_range_text(outside)} {'are' if len(outside) != 1 else 'is'} outside "
                 f"the bars played now ({ctx.how}): kept as they were in the earlier take, not remade")
    if old_bars is not None:
        never = [b for b in run.lock if b not in old_bars]
        if never:
            run.warn(f"the earlier take ({folder}) did not play bar{'s' if len(never) != 1 else ''} {_bar_range_text(never)}, "
                     f"so there is nothing to keep and {'they are' if len(never) != 1 else 'it is'} left empty")


def _bar_range_text(bars):
    return O._ranges(bars)


def main(argv=None):
    ap = O.parser("part", __doc__, PARAMS, PRESETS)
    ap.add_argument("--cells", action="store_true", help="list the rhythm cells (name, notes, what each is) and stop")
    a = ap.parse_args(argv)
    if a.cells:
        print("hypnomix part rhythm cells (steps are sixteenths of a four-beat bar; see data/rhythm_cells.json)")
        for l in cell_lines():
            print("  " + l)
        return 0
    values = P.resolve(a, PARAMS, PRESETS)
    run = O.Run.from_args("part", a, values)
    sheet = run.load_sheet()
    ctx = build(sheet, values, run.seed, tm=run.timemap())
    tm, grid = ctx.tm, ctx.grid
    _unused_notes(run, values)
    _existing(run, sheet, ctx.role, ctx)
    if values["cell"] != "auto":
        pick_cell(cell_family(ctx.role), 1.0, 0.0, np.random.default_rng(0), values["cell"])        # a wrong name ends here, in one sentence
    old_parts = run.need_lock_source()
    old_notes = None
    if old_parts:
        folder, man, parts = _lock_source(run, ctx)
        if parts:
            _check_lock_source(run, sheet, ctx, folder, man)
            old_notes = parts[0].notes
    feel = _Feel(sheet, ctx.role, values["jitter"] * 1.0)
    # what the person is told first
    run.title(f"{ctx.role}, {len(ctx.bars)} bar{'s' if len(ctx.bars) != 1 else ''} of {ctx.meter[0]}/{ctx.meter[1]} at {tm.describe()}")
    have, none, total = S.chord_stats(sheet)
    run.say(f"Playing in: {ctx.how} ({_bar_range_text(ctx.bars)})")
    keys = sorted({ctx.keys[b]["key"]["name"] for b in ctx.bars})
    run.say("Key: " + ", ".join(keys) + (" (the part follows each change of key)" if len(keys) > 1 else ""))
    run.say(f"Chords: {have} of {total} bars have a chord"
            + (f"; {ctx.n_unsure} chord{'s' if ctx.n_unsure != 1 else ''} under {UNSURE_BELOW * 100:.0f} percent sure play safe (roots and fifths only)"
               if ctx.n_unsure and values["unsure"] == "safe" else "")
            + (f"; {ctx.n_rest_chords} doubtful chord{'s' if ctx.n_rest_chords != 1 else ''} rest" if ctx.n_rest_chords else ""))
    run.say(f"Register: {pitch_name(ctx.lo)} to {pitch_name(ctx.hi)} (MIDI {ctx.lo}-{ctx.hi})")
    if ctx.role == "bass":
        if ctx.has_kicks and values["follow_kick"] >= KICK_IGNORED_BELOW:
            nk = sum(len(v) for b, v in ctx.kick.items() if b in set(ctx.bars))
            run.say(f"Rhythm: locked to the song's kick hits ({nk} in these bars), {values['follow_kick'] * 100:.0f}% of the bass's notes on a kick; "
                    f"bars with no kick play a rhythm cell")
            if ctx.kick_from_mix:
                run.warn("some kick hits were read from a full mix, which is rougher than a drum stem: check them in the lead sheet")
        else:
            run.say("Rhythm: " + ("--follow-kick is under 0.2, so the kick is ignored; " if ctx.has_kicks else "the sheet holds no kick hits; ")
                    + "each bar plays a rhythm cell chosen by density" + (f" ({values['cell']})" if values["cell"] != "auto" else ""))
            if not ctx.has_kicks:
                run.say(KICKS_HOW)
    elif ctx.role in ("counter", "hook"):
        if ctx.vocal_known:
            run.say(f"Vocal: {len(ctx.gaps)} gaps in the singing; notes keep {values['margin']:g} beats clear of a phrase "
                    f"(leaving out {values['avoid_vocal'] * 100:.0f}% of the notes that would land on the singer)")
        else:
            run.say("Vocal: the sheet has no vocal map, so the part is spread over the whole song instead of the singer's gaps")
            run.warn("no vocal phrases are known: the part cannot stay out of the singer's way; read them into the lead sheet first")
    if ctx.role in ("pad", "comp"):
        run.say(f"Voicing: {values['voicing']}, {values['voices']} voices")
    for line in feel.describe():
        run.say("Feel: " + line)
    out_takes = []
    length_sec = float(tm.sec(grid.end))
    any_notes = False
    first_rests = {}
    for t in run.take_numbers():
        tk = make_take(ctx, t, old_notes, run.lock)
        if t == 1:
            first_rests = dict(tk.rests)
        n = len(tk.part.notes)
        any_notes = any_notes or n > 0
        run.say("")
        extra_line = ""
        info = tk.info
        if ctx.role == "bass" and n:
            extra_line = (f"; {info.get('kick_notes', 0)} on the kick, {info.get('approach', 0)} step{'s' if info.get('approach', 0) != 1 else ''} into the next chord, "
                          f"{info.get('octave', 0)} octave pop{'s' if info.get('octave', 0) != 1 else ''}"
                          + (f", {info['forced']} root{'s' if info['forced'] != 1 else ''} added where a chord changes off the kick" if info.get("forced") else ""))
        elif ctx.role == "hook":
            vs = ", ".join(f"{k} {v}" for k, v in sorted(info.get("variations", {}).items()))
            extra_line = f"; {info.get('placements', 0)} placement{'s' if info.get('placements', 0) != 1 else ''} ({vs})" if info.get("placements") else ""
        elif ctx.role == "arp":
            extra_line = f"; steps of {info.get('rate')}" + (f", triplet steps in {info['triplet_bars']} triplet bar{'s' if info['triplet_bars'] != 1 else ''}" if info.get("triplet_bars") else "")
        elif ctx.role == "pad" and n:
            extra_line = f"; {info.get('held', 0)} held notes carried over a chord change"
        run.say(f"Take {t}: {n} notes{extra_line}")
        for l in measure_lines(ctx, tk.measure):
            run.say("  " + l)
        for l in extra_lines(ctx, tk):
            run.say("  " + l)
        if info.get("voicings") and info.get("spans"):
            shown = []
            for (b0, b1, ch), vo in list(zip(info["spans"], info["voicings"]))[:values["show"] * 2]:
                shown.append(f"{ch['label']} {' '.join(pitch_name(p) for p in vo)}")
            run.say("  voicings: " + " | ".join(shown) + (" ..." if len(info["spans"]) > len(shown) else ""))
        if n:
            run.say(O.preview([tk.grid_part], grid, ctx.bars[0], ctx.bars[-1], max_bars=values["show"], sheet=sheet))
        else:
            run.say("  (no notes: " + (", ".join(f"{k} in {v} places" for k, v in tk.rests.items()) or "nothing to play") + ")")
        if n:
            run.write_mid(f"take-{t}.mid", [tk.part], tm, take=t, meter=ctx.meter, markers=[(float(grid.end), "end of the song")], notes=n)
            y = fade_end(synth.render_part(tk.part, tm, 44100, 1.0, length_sec=length_sec), 44100) if run.writing else np.zeros(1, np.float32)
            run.write_wav(f"take-{t}-sketch.wav", y, 44100, take=t, seconds=round(length_sec, 3))
        mm = dict(tk.measure)
        mm.pop("out_of_scale_tags", None)
        out_takes.append({"take": t, "notes": n, "measure": mm, "info": {k: v for k, v in info.items() if k not in ("voicings", "spans")}})
    if not any_notes:
        why = ", ".join(f"{k} ({v})" for k, v in ctx.rests.items()) or "no notes were asked for"
        raise CreateError(f"the {ctx.role} part has no notes in {ctx.how}: " + why)
    if first_rests:
        run.warn("rests in take 1: " + ", ".join(f"{k} (in {v} places)" for k, v in sorted(first_rests.items())))
    run.say("")
    run.say("Sketches are plain synthesised sounds made by hypnomix, only to hear the notes and the timing; put the MIDI on a real instrument.")
    run.say("Checked by measurement (chord tones, scales, ranges, positions, counts); nothing here was judged by ear.")
    extra = {"role": ctx.role, "bars": ctx.bars, "register": [ctx.lo, ctx.hi], "meter": list(ctx.meter), "feel": feel.describe(),
             "unsure_chords": ctx.n_unsure, "takes_made": out_takes}
    run.finish(extra)
    return 0


if __name__ == "__main__":
    main()
