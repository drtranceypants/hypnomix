"""hear: audition a part against your song before you keep it.

  hypnomix hear PART --sheet sheet.json [--song MIX.wav] [--bars 9-16] [--level -6] [--out DIR]
  hypnomix hear --from TAKES_FOLDER --sheet sheet.json [--out DIR]
  hypnomix hear --parts PART PART PART --sheet sheet.json [--song MIX.wav] [--out DIR]

PART is a MIDI file or an audio file (a WAV made by another Workshop tool). With --from FOLDER instead, it builds the
same set for every take in the folder one of the Workshop tools wrote (the folder that holds manifest.json, or the
folder above it: then the newest run of that one tool is used; hear's own earlier runs are skipped, and when the
folder holds runs of more than one tool it stops and names them, so you choose). A take that has a MIDI file and
a sketch WAV (a file named ...-sketch.wav) is played from its MIDI by hear's own sketch synth, so the label stays.
A take that holds the voices of a stack plays the SUMMED file (the same file "land" lands), never voice 1.
(--takes is a count on every other Workshop command, so here the folder is --from; --takes FOLDER still works for one more release.)

--parts PART PART ... plays several parts TOGETHER as one sketch (drums, bass, pad and a hook, say): their notes are
sounded by the sketch synth side by side, audio parts are added as they are, and the set is built for that one sketch,
under the name "together". A part may also be a folder a Workshop tool wrote (its kept take, else take 1).

THE SONG. It is the file given with --song, else the mix the lead sheet names. A lead sheet that names no mix but does
name stems (a Live set, a REAPER project) gets the SUM of its stems as the song, and the report says so. With no song at
all (no --song, no mix, no stems: a song from nothing) the sketch is played by itself: you get the part alone and the
part with the click, set to -23 LUFS, and no "song alone" or "with part".

What it makes, for the bars you choose (it starts exactly on a bar line, so every file lines up with the song):
  song alone                       your own mix, cut to those bars
  <take> with part                 your mix with the part under it
  <take> part alone                the part by itself
  <take> with part and click       the mix with the part and a click on every beat (higher on each bar's first beat)
All four are brought to the SAME LOUDNESS so the louder one does not win (the song itself is a little quieter in the
file with the part: that is the matching, not a mistake), unless the part is peaky (drums, say): then the file of the part
alone is turned down to stay at or under -1 dBTP and ends up quieter than the song, and the report says by how much.
The files are 24-bit WAV; --float keeps 32-bit float. A MIDI part is played by hypnomix's sketch synth and is
labelled "a sketch, not your instrument": it shows the notes and the timing, you put them on a real instrument. An
audio part is played as it is. Every file starts with the same count-in click (one bar by default), so you can
switch between them while they play and stay in time.

The lead sheet is used for its bar lines and tempo only: hear does not read the chords, so a sheet that is not
approved, or has chords it was not sure of, is accepted with one note (--draft is not needed). --seed does nothing
here: nothing in hear is random.

The bars: where the part really plays and the song is not at its quietest, at most 16 bars. hear looks at every section
of the song, trims each to the bars where the part sounds, and takes the stretch where the part is busiest (the most
notes a bar, or the most sound), leaning to a chorus; a stretch at the song's quietest level is passed over when the
part plays anywhere else. The report says which bars it chose and why. --bars 9-16 or --bars 9 picks them yourself
(at most 64). The tempo, even a tempo that moves, comes from the lead sheet, so the bar lines are the song's own. An
audio part is taken to start where the song's own audio starts, the way the Workshop tools write it; --part-bar N says
that its first sample belongs at bar N.

The part's level (--level, default -6 dB) is how far under the loudness of the song's own bars it sits; 0 puts it
as loud as the whole mix, a positive number above it. --count-in sets the bars of click before the music (0 for
none); --click-db sets the click's level under the mix's peak.

Report first. Without --out it prints what it would make (the bar-by-bar chart of the part, the lengths, the
loudness and true peak of every file) and writes nothing. With --out DIR it writes NEW files only, in
DIR/hear-<n>/ab/, with an ab.json beside them in the format the review page's players read: each row names
the song alone (a) and the song with the part (b), and also the part alone and the version with the click. Beside
the ab folder it writes a findings.json and a scan.json (one line per take, nothing to decide), so
"hypnomix review DIR/hear-<n>" opens the page and plays A (song alone) against B (song with the part) for every take,
and a listen.html with all four players of every take. Every file has its .prov.json beside it. It never changes your session or your recordings, never writes over a
file, and uses no AI model: same seed, same bytes.

Safety: every file's true peak is at or under -1 dBTP (all the song files are turned down together, by the same
amount, when they would pass it, and the report says so); the lengths are exact to the sample; the edges of the
cut have short equal-power fades, so it never clicks.

Checked by measurement only: lengths, bar-line alignment, loudness and true peak. Whether the part sounds right
is for your ears: nothing here was judged by ear.
"""
import math
import re
from pathlib import Path

import numpy as np

from hypnomix.core import dsp
from hypnomix.create import CreateError, audio, notes as N, out as O, params as P, sheet as S, smf, synth, takefiles as T
from hypnomix.create.timemap import TimeMap

PARAMS = {
    "level": P.Param(-6.0, -30.0, 6.0, 0.5, "float", "how far under the song's own loudness the part sits (0 = as loud as the mix)",
                     unit="dB"),
    "count_in": P.Param(1, 0, 2, 1, "int", "bars of click before the music starts, in every file (0 = none)", unit="bars"),
    "click_db": P.Param(-14.0, -30.0, -6.0, 1.0, "float", "the click's peak, under the peak of the song's own bars", unit="dB"),
    "bars": P.Param("", kind="str", help="the bars to hear, like 9-16 or 9 (empty: the stretch where the part plays most and the song "
                                         "is not at its quietest, leaning to a chorus, at most 16 bars)"),
    "part_bar": P.Param(0, 0, 9999, 1, "int",
                        "for an audio part: the bar where its first sample belongs (0 = where the song's own audio starts)"),
}
PRESETS = {
    "tucked": {"level": -10.0, "_desc": "the part well under the song, as a background layer"},
    "equal": {"level": 0.0, "_desc": "the part as loud as the whole mix, to judge what it adds"},
    "forward": {"level": -3.0, "_desc": "the part close behind the mix"},
}

SKETCH_LABEL = "a sketch, not your instrument"
AUDIO_EXT = (".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".ogg")
MIDI_EXT = (".mid", ".midi")
DEFAULT_BARS = 16
MAX_BARS = 64
FADE_IN_MS = 3.0
FADE_OUT_MS = 25.0
CEILING_DB = -1.0
GUARD_DB = -1.01                    # what the guard aims for, so the 24-bit file still measures at or under the ceiling
CLICK_LEVEL = 0.35                  # the level synth.click draws its ticks at
SILENT_DB = -60.0                   # a part whose samples are all under this is "silent" for finding its first bar
NO_SONG_LUFS = -23.0                # with no song to match to, a sketch is set to this loudness
SR_NO_SONG = 44100                  # and played at this rate
PLAY_FRACTION = 0.10                # a bar "plays" when its activity is at least this share of the part's busiest bar
MIN_WINDOW = 4                      # a chosen stretch is at least this many bars when the song has them
QUIET_MARGIN = 0.02                 # a stretch within this of the song's lowest energy is "at its quietest"
CHORUS_LEAN = 0.25                  # how much a chorus counts for in choosing the stretch (a share of its density)
TOGETHER = "together"               # the name of the sketch made from --parts
KEEP_BYTES = 400 * 1024 * 1024      # finished takes kept in memory between the two passes; beyond that they are made again
LOUD_TOLERANCE = 0.5                # LU: the files should agree to this


# ================================================================ small helpers
def _lufs(y, sr):
    """Integrated loudness; a cut shorter than 0.4 s has no gated loudness, so its RMS level stands in."""
    y = np.asarray(y, np.float64)
    if len(y) < int(0.4 * sr):
        r = float(np.sqrt(np.mean(y * y))) if y.size else 0.0
        return 20.0 * math.log10(r + 1e-9)
    return float(dsp.lufs(y, sr))


def _rms_db(y):
    r = float(np.sqrt(np.mean(np.asarray(y, np.float64) ** 2))) if np.size(y) else 0.0
    return 20.0 * math.log10(r) if r > 1e-9 else None


def _peak(y):
    return float(np.max(np.abs(y))) if np.size(y) else 0.0


def _edge_fades(y, sr):
    """Short equal-power fades on both edges of a cut (the same on every file, so they stay matched)."""
    n = len(y)
    out_ = np.array(y, np.float32, copy=True)
    fi = min(int(round(FADE_IN_MS * sr / 1000.0)), n // 4)
    fo = min(int(round(FADE_OUT_MS * sr / 1000.0)), n // 4)
    if fi > 0:
        out_[:fi] *= audio.fade_curve(fi, "in").astype(np.float32)[:, None]
    if fo > 0:
        out_[n - fo:] *= audio.fade_curve(fo, "out").astype(np.float32)[:, None]
    return out_


def parse_bars(text):
    """'9-16' -> (9, 16); '9' -> (9, 9); '' -> None."""
    t = str(text or "").strip()
    if not t:
        return None
    m = re.match(r"^(\d+)(?:\s*(?:-|to)\s*(\d+))?$", t)
    if not m:
        raise CreateError(f"can't read the bars {t!r} in --bars (write them like 9-16, or 9)")
    b0 = int(m.group(1))
    b1 = int(m.group(2)) if m.group(2) else b0
    if b0 < 1:
        raise CreateError("--bars counts from bar 1")
    if b1 < b0:
        raise CreateError(f"--bars {t}: the bars go backwards (write the first bar first)")
    if b1 - b0 + 1 > MAX_BARS:
        raise CreateError(f"--bars {t} is more than {MAX_BARS} bars: choose a shorter stretch to audition")
    return b0, b1


def _safe(text):
    return re.sub(r'[\\/:*?"<>|]', "-", str(text)).strip(". ") or "part"


class Entry:
    """One part to audition: a MIDI file (kind "mid") or an audio file (kind "wav")."""

    def __init__(self, take, label, kind, path, note="", sketch=None):
        self.take, self.label, self.kind, self.path, self.note = take, label, kind, Path(path), note
        self.sketch = (kind == "mid") if sketch is None else bool(sketch)      # a sketch is labelled, whatever file it came from
        self.parts = None
        self.members = []                   # for kind "mix" (--parts): the Entries played together
        self.kept = False                   # the take was marked kept in its run's manifest
        self.shown = ""                     # how the report names the file (folder/file for --parts), else the file's own name

    def file_name(self):
        return self.shown or self.path.name


def _together(members, note=""):
    """One entry that plays every member at once (--parts): MIDI through the sketch synth, audio as it is."""
    names = ", ".join(m.file_name() for m in members)
    e = Entry(1, TOGETHER, "mix", members[0].path, note=note or f"{len(members)} parts played together: {names}")
    e.members = list(members)
    e.sketch = any(m.sketch for m in members)
    return e


class _HearRun(O.Run):
    """The standard Run, with one addition: files may go into the run folder's ab/ subfolder, where the review page's
    players look for them. Everything else (never over a file, a .prov.json beside each, the manifest) is the standard."""

    def _target(self, name):
        if name.startswith("ab/") and "/" not in name[3:] and "\\" not in name and not name[3:].startswith("."):
            d = self.folder() / "ab"
            try:
                d.mkdir(exist_ok=True)
            except OSError as e:
                raise CreateError(f"can't make the ab folder in {d.parent.name}: {e.strerror or e}")
            return d / name[3:]
        return super()._target(name)


# ================================================================ finding the parts
_kind_of = T.kind_of                    # which file is a take, and which kind it is: one rule, shared with land (takefiles.py)
_is_sketch_name = T.is_sketch


def _run_command(d):
    man = O.load_manifest(d)
    c = man.get("command") if isinstance(man, dict) else None
    return str(c) if c else re.sub(r"-\d+$", "", d.name)


def _takes_folder(folder):
    f = Path(folder).expanduser()
    if not f.is_dir():
        raise CreateError(f"--from {f.name or f}: that is not a folder (give the folder a Workshop tool wrote with --out)")
    if (f / "manifest.json").is_file():
        if _run_command(f) == "hear":
            raise CreateError(f"{f.name} was written by hear itself, not by a tool that makes takes: give the folder of that tool's run")
        return f
    runs, own = [], 0
    for d in f.iterdir():
        m = re.match(r"^.+-(\d+)$", d.name)
        if m and d.is_dir() and (d / "manifest.json").is_file():
            cmd = _run_command(d)
            if cmd == "hear":
                own += 1                                # hear's own earlier output is never a take set
            else:
                runs.append((cmd, int(m.group(1)), d))
    if runs:
        newest = {}
        for cmd, n, d in runs:
            if cmd not in newest or n > newest[cmd][0]:
                newest[cmd] = (n, d)
        if len(newest) > 1:
            names = ", ".join(newest[c][1].name for c in sorted(newest))
            raise CreateError(f"{f.name} holds runs of more than one tool ({names}): give --from the one run folder you mean")
        return list(newest.values())[0][1]
    if own:
        raise CreateError(f"{f.name} holds only hear's own runs, not takes: give the folder a tool that makes takes wrote")
    return f


def collect_takes(folder):
    """The parts of every take in a Workshop tool's output folder -> ([Entry], folder used, [notes])."""
    f = _takes_folder(folder)
    notes = []
    entries = []
    man = O.load_manifest(f)
    if man and man.get("takes"):
        for t in sorted(man["takes"], key=lambda t: t.get("n", 0)):
            tf = T.choose(f, t.get("files", []))                        # which file is the take: one rule, shared with land
            if not (tf.mids or tf.audio or tf.sketches):
                continue
            n = int(t.get("n", len(entries) + 1))
            if tf.audio:                                                # a rendered audio file that is not a sketch
                pick, sk, note = tf.audio[0], False, ""
                if tf.mids:
                    note = "the take has a MIDI file and a rendered audio file: the audio is played"
                if len(tf.audio) > 1:
                    more = len(tf.audio) - 1
                    note += ("; " if note else "") + f"{more} other audio file{'s' if more != 1 else ''} of the take " \
                                                     f"{'are' if more != 1 else 'is'} not played"
            elif tf.mids:                                               # the MIDI, through hear's own sketch synth
                pick, sk, note = tf.mids[0], True, ""
                if tf.sketches:
                    note = "the take's sketch WAV is not used: its MIDI is played by hear's own sketch synth, so the label stays"
            else:                                                       # only a sketch WAV: played as it is, and labelled
                pick, sk, note = tf.sketches[0], True, "the take has only a sketch WAV: it is played as it is and labelled a sketch"
            voices = [w for w, why in tf.left_out if why.startswith("a single voice")]
            if voices and tf.audio:
                note += ("; " if note else "") + f"{len(voices)} single-voice file{'s' if len(voices) != 1 else ''} left out: the " \
                                                 f"summed file ({tf.audio[0]['name']}) is played"
            e = Entry(n, f"take-{n}", _kind_of(pick["name"]), f / pick["name"], note=note, sketch=sk)
            e.kept = bool(t.get("kept"))
            if note:
                notes.append(f"take {n}: {note}")
            entries.append(e)
    else:
        tf = T.choose(f, T.entries_of_folder(f))
        dropped = [e["name"] for e in tf.sketches] if tf.mids else []
        if dropped:
            notes.append(f"{len(dropped)} sketch WAV file{'s' if len(dropped) != 1 else ''} left out: the MIDI files are played by hear's "
                         f"own sketch synth")
        voices = [w for w, why in tf.left_out if why.startswith("a single voice")]
        if voices:
            notes.append(f"{len(voices)} single-voice file{'s' if len(voices) != 1 else ''} left out: the summed file is played")
        found = sorted(f / e["name"] for e in tf.mids + tf.audio + ([] if tf.mids else tf.sketches))
        for i, p in enumerate(found, 1):
            m = re.search(r"(\d+)", p.stem)
            n = int(m.group(1)) if m else i
            entries.append(Entry(n, f"take-{n}", _kind_of(p), p, sketch=_kind_of(p) == "mid" or _is_sketch_name(p.name)))
        if entries:
            notes.append(f"{f.name} has no manifest.json: every MIDI and audio file in it was taken as a take")
    if not entries:
        raise CreateError(f"found no takes in {f.name}: give the folder a Workshop tool wrote with --out (it holds manifest.json)")
    seen = {}
    for e in entries:                                   # two files can claim one take number; keep the labels unique
        if e.take in seen:
            e.take = max(x.take for x in entries) + 1
            e.label = f"take-{e.take}"
        seen[e.take] = e
    if len(entries) > O.MAX_TAKES:
        notes.append(f"the folder has {len(entries)} takes; the first {O.MAX_TAKES} are used")
        entries = entries[:O.MAX_TAKES]
    return entries, f, notes


def _read_midi(entry):
    parts, _tm, _meter = smf.read_smf(entry.path)
    parts = [p for p in parts if p.notes]
    if not parts:
        raise CreateError(f"{entry.path.name} holds no notes")
    entry.parts = parts
    return parts


def _part_offset(tm, sr, part_bar):
    return int(round(float(tm.sec(tm.bar_beat(part_bar))) * sr)) if part_bar else 0


def _load(path, sr=None):
    """audio.load, but a file that cannot be read ends the command like every other input a person can fix (one plain
    sentence, exit code 1), the same as a MIDI file that cannot be read."""
    try:
        return audio.load(path, sr=sr)
    except dsp.AudioReadError as e:
        raise CreateError(str(e)) from None


def _load_audio_part(entry, sr):
    y, _ = _load(entry.path, sr=sr)
    return audio.as_stereo(y).astype(np.float32)


def _members(entry):
    """The entries that really hold a file: the entry itself, or every part of a --parts sketch."""
    return entry.members if entry.kind == "mix" else [entry]


def _midi_parts(entry):
    return [p for m in _members(entry) if m.kind == "mid" for p in (m.parts or [])]


def _activity(entry, tm, sr, part_bar, grid, n_bars):
    """(the bar the part first sounds in or None, [how much it plays in each bar 1..n_bars], unit). A MIDI part counts the notes
    that belong to each bar (the foundation's rule: a downbeat played a hair early is in its own bar); an audio part its
    sound energy there. Several members (--parts) are added, each in proportion to its own busiest bar."""
    firsts, acts, units = [], [], set()
    for m in _members(entry):
        act = [0.0] * n_bars
        if m.kind == "mid":
            units.add("notes")
            starts = [n for p in m.parts for n in p.notes]
            firsts.append(max(1, N.bar_of(min(starts, key=lambda n: n.start_beat), grid)))
            for n in starts:
                b = N.bar_of(n, grid)
                if 1 <= b <= n_bars:
                    act[b - 1] += 1.0
        else:
            units.add("sound")
            y = _load_audio_part(m, sr)
            loud = np.nonzero(np.max(np.abs(y), axis=1) > 10 ** (SILENT_DB / 20.0))[0] if len(y) else []
            if len(loud) == 0:
                continue
            off = _part_offset(tm, sr, part_bar)
            firsts.append(max(1, int(tm.bar_of(max(float(tm.beat((int(loud[0]) + off) / float(sr))), 0.0))[0])))
            for bar in range(1, n_bars + 1):
                i0 = int(round(float(tm.sec(tm.bar_beat(bar))) * sr)) - off
                i1 = int(round(float(tm.sec(tm.bar_beat(bar + 1))) * sr)) - off
                seg = y[max(i0, 0):max(min(i1, len(y)), 0)]
                if len(seg):
                    act[bar - 1] = float(np.mean(np.square(seg, dtype=np.float64)))
        acts.append(act)
    if not firsts:
        return None, [0.0] * n_bars, "sound"
    if len(acts) > 1 or "sound" in units:                     # unlike things are added in proportion to each one's busiest bar
        acts = [[v / max(a) if max(a) > 0 else 0.0 for v in a] for a in acts]
        unit = "sound" if "sound" in units else "relative"
    else:
        unit = "notes"
    return min(firsts), [sum(a[k] for a in acts) for k in range(n_bars)], unit


def _windows(sheet, n_bars):
    """Candidate stretches: each section of the song, at most DEFAULT_BARS long (a longer section is slid over)."""
    secs = [s for s in (sheet.get("sections") or []) if 1 <= int(s["bar0"]) <= n_bars]
    if not secs:
        secs = [{"bar0": 1, "bar1": n_bars}]
    out = []
    for s in secs:
        a, z = int(s["bar0"]), min(int(s["bar1"]), n_bars)
        if z - a + 1 <= DEFAULT_BARS:
            out.append((a, z))
        else:
            out += [(k, k + DEFAULT_BARS - 1) for k in range(a, z - DEFAULT_BARS + 2)]
    return out


def _is_chorus(sheet, bar):
    sec = S.section_of(sheet, bar)
    return bool(sec) and (bool(sec.get("chorus_like")) or "chorus" in str(sec.get("name", "")).lower())


def choose_bars(sheet, act, n_bars, unit="relative"):
    """-> (bar0, bar1, why) for the bars to audition, or None when the part is silent in all of them.

    `act` is how much the part plays in each bar (see _activity). A bar PLAYS when it holds at least PLAY_FRACTION of the part's
    busiest bar. Every section of the song is a candidate, trimmed to the first and last bar where the part plays (and
    stretched to MIN_WINDOW bars when it is shorter). A candidate needs the part to play in at least half of its bars; those
    at the song's quietest energy are passed over when another one is left; of the rest the busiest wins, a chorus counting for
    a quarter more, and a tie goes to the earlier one."""
    top = max(act) if act else 0.0
    if top <= 0:
        return None
    n_bars = min(n_bars, len(act))
    play = [v >= PLAY_FRACTION * top for v in act]
    energy = [float(sheet["bars"][k].get("energy", 0.5)) for k in range(n_bars)]
    chorus = [1.0 if _is_chorus(sheet, k + 1) else 0.0 for k in range(n_bars)]
    want = min(MIN_WINDOW, n_bars)
    seen, cands = set(), []
    for a, z in _windows(sheet, n_bars):
        idx = [k for k in range(a, z + 1) if play[k - 1]]
        if not idx:
            continue
        s, e = idx[0], idx[-1]
        while e - s + 1 < want:                              # a stretch of one bar is not enough to judge a part by
            if e < n_bars:
                e += 1
            elif s > 1:
                s -= 1
        if (s, e) in seen:
            continue
        seen.add((s, e))
        n = e - s + 1
        played = sum(1 for k in range(s, e + 1) if play[k - 1])
        total = sum(act[s - 1:e])
        cands.append({"s": s, "e": e, "n": n, "coverage": played / n, "played": played, "total": total,
                      "density": total / n / top, "energy": sum(energy[s - 1:e]) / n, "chorus": sum(chorus[s - 1:e]) / n})
    good = [c for c in cands if c["coverage"] >= 0.5] or cands
    lo, hi = min(energy), max(energy)
    loud = [c for c in good if not (hi - lo > 0.05 and c["energy"] <= lo + QUIET_MARGIN)] or good
    best = max(loud, key=lambda c: (round(c["density"] * (1.0 + CHORUS_LEAN * c["chorus"]), 4), -c["s"]))
    s, e, n = best["s"], best["e"], best["n"]
    plays = "all" if best["played"] == n else f"{best['played']} of"
    how = (f"it plays in {plays} {n} bar{'s' if n != 1 else ''}"
           + (f": {best['total']:g} notes, {best['total'] / n:.1f} a bar" if unit == "notes" else ""))
    sec = S.section_of(sheet, s)
    where = ""
    if best["chorus"] >= 0.5:
        where = ", in the chorus"
    elif sec is not None and sec.get("name"):
        where = f", in the {sec['name']}"
    quiet = [k + 1 for k in range(n_bars) if hi - lo > 0.05 and energy[k] <= lo + QUIET_MARGIN]
    runs, a = [], None                                       # the quiet bars as runs: "1-4 and 21-24", never "1-24"
    for k in quiet:
        if a is not None and k == a[1] + 1:
            a[1] = k
        else:
            a = [k, k]
            runs.append(a)
    quiet_text = " and ".join(f"{x}" if x == z else f"{x}-{z}" for x, z in runs)
    song = (f"; the song is at energy {best['energy']:.2f} there" +
            (f", against {lo:.2f} at its quietest (bars {quiet_text})" if quiet and not (s <= quiet[0] and quiet[-1] <= e) else ""))
    return s, e, f"the stretch where the part plays most ({how}){where}{song}"


# ================================================================ the audio
def _sheet_file(run, text):
    """A path named in the lead sheet: as written, else read from the sheet's own folder."""
    p = Path(text).expanduser()
    if not p.is_absolute() and run.sheet_path is not None:
        q = run.sheet_path.parent / p
        if q.exists():
            return q
    return p


def _song_audio(run, a):
    """The song: (stereo float32 audio or None, sample rate, how it was found, what to call it in the report).
    --song FILE; else the mix the lead sheet names; else the SUM of the stems it names; else none (a song from nothing)."""
    if a.song:
        p = Path(a.song).expanduser()
        if not p.exists():
            raise CreateError(f"can't find the song's mix '{p.name}': give --song FILE")
        y, sr = _load(p)
        return audio.as_stereo(y).astype(np.float32), sr, "file", f"mix: {p.name}, {sr} Hz"
    src = run.sheet.get("source") or {}
    text = src.get("mix") or ""
    if text:
        p = _sheet_file(run, text)
        if not p.exists():
            raise CreateError(f"can't find the song's mix '{p.name}': give --song FILE")
        y, sr = _load(p)
        return audio.as_stereo(y).astype(np.float32), sr, "file", f"mix: {p.name}, {sr} Hz"
    stems = {str(k): _sheet_file(run, v) for k, v in (src.get("stems") or {}).items() if v}
    found = {k: p for k, p in stems.items() if p.is_file()}
    if stems and not found:
        raise CreateError("the lead sheet names no mix, and none of the stems it names can be found: give --song FILE")
    if found:
        total, sr = None, None
        for k in sorted(found):
            y, rate = _load(found[k], sr=sr)
            y = audio.as_stereo(y).astype(np.float32)
            if total is None:
                total, sr = y, rate
            else:
                n = max(len(total), len(y))
                tot = np.zeros((n, 2), np.float32)
                tot[:len(total)] += total
                tot[:len(y)] += y
                total = tot
        miss = [k for k in stems if k not in found]
        how = f"the sum of its {len(found)} stem{'s' if len(found) != 1 else ''} (the lead sheet names no mix), {sr} Hz"
        if miss:
            how += f"; not found, so left out: {', '.join(sorted(miss))}"
        for n_ in (run.sheet.get("leadsheet") or {}).get("notes", []):      # tracks the stems cannot name (several clips): the sum has no voice or keys in it
            if "the stems the sheet names leave" in n_ and " (" in n_:
                how += f"; NOT in the sum: {n_.split(' (', 1)[1].split(')', 1)[0]}"
        return total, sr, "stems", how
    return None, SR_NO_SONG, "none", None


def _song_slice(song, sr, a, b, notes):
    n = b - a
    seg = np.zeros((n, 2), np.float32)
    if a >= len(song):
        raise CreateError("the bars start after the end of the song's audio: choose earlier bars with --bars")
    hi = min(b, len(song))
    seg[:hi - a] = song[a:hi]
    if hi < b:
        notes.append(f"the song's audio ends {(b - hi) / float(sr):.2f} s early here (it is {len(song)} samples long): the rest of the "
                     f"last bar is silent in every file")
    return seg


def _midi_slice(parts, tm, sr, a, b, beat0, beat1, grid, bars):
    """MIDI parts sounded by the sketch synth over the samples a..b -> (float32 (n, 2), notes that belong to those bars).
    What sounds is every note that overlaps the cut (a note held over its edge is heard); what is counted is the notes whose
    own bar (the foundation's rule) is one of the bars."""
    n = b - a
    keep, count = [], 0
    for p in parts:
        ns = [x for x in p.notes if x.end > beat0 and x.start_beat < beat1]
        count += len(N.in_bars(p.notes, grid, bars[0], bars[1])) if grid is not None else len(ns)
        keep.append(N.Part(p.name, p.role, ns, p.meta))
    keep = [p for p in keep if p.notes]
    if not keep:
        return np.zeros((n, 2), np.float32), count
    y = synth.render_parts(keep, tm, sr, length_sec=b / float(sr))
    return audio.fit(np.asarray(y, np.float32), b)[a:b], count


def _part_slice(entry, tm, sr, a, b, beat0, beat1, part_bar, notes, grid=None, bars=None):
    """The part over the same samples as the song slice -> (float32 (n, 2), notes in the bars or None for audio)."""
    n = b - a
    if entry.kind == "mix":                                      # --parts: every MIDI part sounded together, audio added as it is
        y = np.zeros((n, 2), np.float32)
        mids = [p for m in entry.members if m.kind == "mid" for p in m.parts]
        count = None
        if mids:
            ym, count = _midi_slice(mids, tm, sr, a, b, beat0, beat1, grid, bars)
            y += ym
        for m in entry.members:
            if m.kind != "mid":
                y += _part_slice(m, tm, sr, a, b, beat0, beat1, part_bar, notes, grid, bars)[0]
        return y, count
    if entry.kind == "mid":
        return _midi_slice(entry.parts, tm, sr, a, b, beat0, beat1, grid, bars)
    y = _load_audio_part(entry, sr)
    off = _part_offset(tm, sr, part_bar)
    seg = np.zeros((n, 2), np.float32)
    lo, hi = a - off, b - off
    s0, s1 = max(lo, 0), min(hi, len(y))
    if s1 > s0:
        seg[s0 - lo:s1 - lo] = y[s0:s1]
    return seg, None


def _in_range(parts, fr):
    return [N.Part(p.name, p.role, N.in_bars(p.notes, fr.grid, fr.bar0, fr.bar1), p.meta) for p in parts]


class Frame:
    """Everything that is the same for every take: the cut of the song, the count-in, the click."""


def make_frame(song, sr, tm, sheet, bar0, bar1, count_in, click_db, notes):
    fr = Frame()
    fr.sr, fr.bar0, fr.bar1, fr.tm = sr, bar0, bar1, tm
    fr.grid = S.grid(sheet)
    fr.a, fr.b = audio.bars_to_samples(tm, bar0, bar1, sr, n_bars=len(sheet["bars"]))
    fr.n = fr.b - fr.a
    fr.beat0, fr.beat1 = tm.bar_beat(bar0), tm.bar_beat(bar1 + 1)
    fr.no_song = song is None                       # a song from nothing: the sketch is played by itself
    raw = np.zeros((fr.n, 2), np.float32) if fr.no_song else _song_slice(song, sr, fr.a, fr.b, notes)
    fr.S = _edge_fades(raw, sr)
    fr.T = _lufs(fr.S, sr)
    fr.silent_song = _peak(fr.S) < 1e-5
    # the click's gain: one for the whole set, from the peak of the song's own bars
    top = _peak(fr.S) if not fr.silent_song else 0.5
    fr.click_gain = float(10 ** (click_db / 20.0) * top / CLICK_LEVEL)
    clk = synth.click(tm, (bar0, bar1), sr)
    clk = audio.fit(clk, fr.b + 1)[fr.a:fr.b]
    fr.click = (clk * np.float32(fr.click_gain)).astype(np.float32)
    # the count-in: whole bars of click at the tempo where the music starts
    fr.bpm = float(tm.bpm_at(fr.beat0))
    fr.bar_beats = float(S.grid(sheet).length(bar0))
    fr.count_bars = int(count_in)
    fr.n_in = int(round(count_in * fr.bar_beats * 60.0 / fr.bpm * sr)) if count_in else 0
    if fr.n_in:
        cm = TimeMap.constant(fr.bpm, 0.0, fr.bar_beats if fr.bar_beats != int(fr.bar_beats) else int(fr.bar_beats))
        ci = synth.click(cm, int(count_in), sr, length_sec=fr.n_in / float(sr))
        fr.count = (audio.fit(ci, fr.n_in) * np.float32(fr.click_gain)).astype(np.float32)
    else:
        fr.count = np.zeros((0, 2), np.float32)
    fr.seconds = fr.n / float(sr)
    fr.total = fr.n_in + fr.n
    return fr


def build_take(fr, K, level_db):
    """The range audio of one take, before the shared safety gain: {song_part, part, click_mix, numbers}."""
    sr = fr.sr
    K = _edge_fades(K, sr)
    quiet = _peak(K) < 1e-6
    if fr.no_song:                                                                  # no song: the sketch at a fixed loudness
        Km = K if quiet else (K * np.float32(10 ** (float(np.clip(NO_SONG_LUFS - _lufs(K, sr), -24.0, 24.0)) / 20.0))).astype(np.float32)
        M, level_db = Km, 0.0
    else:
        Km = K if quiet else audio.loudness_match(K, fr.S, sr)[0]                 # the part at the song's loudness
        M = fr.S + Km * np.float32(10 ** (level_db / 20.0))
    B, gB = (audio.loudness_match(M, fr.S, sr) if not fr.silent_song else (M, 0.0))
    B = B.astype(np.float32)
    C = (B + fr.click).astype(np.float32)
    P_ = Km.astype(np.float32)
    r = dict(B=B, C=C, P=P_, quiet=quiet, match_db=float(gB),
             lufs={"with part": _lufs(B, sr), "with part and click": _lufs(C, sr), "part alone": _lufs(P_, sr) if not quiet else None},
             tp={"with part": audio.true_peak_db(B, sr), "with part and click": audio.true_peak_db(C, sr),
                 "part alone": audio.true_peak_db(P_, sr) if not quiet else -120.0})
    return r


# ================================================================ the chart
def audio_chart(K, fr, sheet, width=30):
    """A bar-by-bar level chart of an audio part (the notes of a MIDI part are shown by out.preview instead)."""
    sr = fr.sr
    levels, rows = [], []
    edges = [min(fr.n, max(0, int(round(float(fr.tm.sec(fr.tm.bar_beat(bar))) * sr)) - fr.a)) for bar in range(fr.bar0, fr.bar1 + 2)]
    edges[-1] = fr.n
    for i, bar in enumerate(range(fr.bar0, fr.bar1 + 1)):
        lv = _rms_db(K[edges[i]:edges[i + 1]])
        levels.append(lv)
    heard = [v for v in levels if v is not None]
    top = max(heard) if heard else 0.0
    for i, bar in enumerate(range(fr.bar0, fr.bar1 + 1)):
        chord = O._chord_tag(sheet, bar, "  ")
        v = levels[i]
        if v is None:
            rows.append(f"  bar {bar:<4}{chord:<10} (silent)")
        else:
            k = max(1, int(round(width * (1.0 + max(-40.0, v - top) / 40.0))))
            rows.append(f"  bar {bar:<4}{chord:<10} {'#' * k} {v:6.1f} dBFS")
    return "\n".join(rows)


def _chart(e, K, fr, sheet):
    """The bar-by-bar picture of a take: the notes of a MIDI part, the level of an audio part, both for a --parts sketch."""
    if e.kind == "mid":
        return O.preview(_in_range(e.parts, fr), fr.grid, fr.bar0, fr.bar1, max_bars=DEFAULT_BARS, sheet=sheet)
    if e.kind == "mix":
        mids = _midi_parts(e)
        head = O.preview(_in_range(mids, fr), fr.grid, fr.bar0, fr.bar1, max_bars=DEFAULT_BARS, sheet=sheet) if mids else ""
        return (head + "\n" if head else "") + "  all the parts together, level by bar:\n" + audio_chart(K, fr, sheet)
    return audio_chart(K, fr, sheet)


def _entry_of(text, notes):
    """One argument of --parts: a MIDI or audio file, or the folder a Workshop tool wrote (its kept take, else take 1)."""
    p = Path(text).expanduser()
    if p.is_dir():
        entries, folder, got = collect_takes(p)
        pick = next((x for x in entries if x.kept), entries[0])
        pick.shown = f"{p.resolve().name}/{pick.path.name}"
        notes.append(f"{p.resolve().name}: take {pick.take} is played ({'the one marked kept' if pick.kept else 'no take is marked kept, so the first'})"
                     f": {pick.file_name()}")
        notes += [g for g in got if g.startswith(f"take {pick.take}:")]
        return pick
    if not p.is_file():
        raise CreateError(f"can't find the part '{text}': give a MIDI file, an audio file, or the folder a Workshop tool wrote")
    e = Entry(1, _safe(p.stem), _kind_of(p), p)
    e.shown = "/".join(Path(text).parts[-2:]) if len(Path(text).parts) > 1 else p.name
    return e


# ================================================================ main
def _load_sheet(run):
    """The lead sheet, for its bar lines and tempo only. hear never reads the chords, so the foundation's check of
    chord confidence (and of approval) is not applied: an unapproved sheet is accepted with one note."""
    if run.sheet_path is None:
        raise CreateError("this command needs the song's lead sheet: give --sheet PATH (make one with hypnomix leadsheet)")
    run.sheet = S.load(run.sheet_path)
    run.sheet_hash = S.sheet_hash(run.sheet)
    if not run.sheet.get("approved"):
        run.warn("the lead sheet is not approved: hear uses only its bar lines and tempo (it does not read the chords), "
                 "so check that those match your song")
    return run.sheet


def _names(entry, fr):
    sk = f" ({SKETCH_LABEL})" if entry.sketch else ""
    return {"b": f"{entry.label} with part.wav", "p": f"{entry.label} part alone{sk}.wav",
            "c": f"{entry.label} with part and click.wav"}


def _ab_name(base):
    return "ab/" + _safe(base[:-4]) + ".wav" if base.endswith(".wav") else "ab/" + _safe(base)


def _table(rows):
    w = max(len(r[0]) for r in rows)
    lines = [f"    {'file':<{w}}   {'length':>8}  {'loudness':>10}  {'true peak':>10}"]
    for name, secs, lu, tp in rows:
        lu_s = f"{lu:6.1f} LUFS" if lu is not None else "         -"
        tp_s = f"{tp:6.1f} dBTP" if tp is not None else "         -"
        lines.append(f"    {name:<{w}}   {secs:7.2f}s  {lu_s}  {tp_s}")
    return lines


def _write_review_files(run, entries, rows_ab, sheet, b0, b1, fr, values):
    """What lets `hypnomix review DIR/hear-N` open the set (findings.json and scan.json, one information line per take:
    nothing to decide) and a plain listen.html with all four players of every take. New files only, like the rest."""
    name = str(sheet.get("name") or "the song")
    findings = []
    for i, e in enumerate(entries, 1):
        row = rows_ab[e.label]
        what = f"{e.label} against {name}, bars {b0}-{b1}" + (f" ({SKETCH_LABEL})" if e.sketch else "")
        if fr.no_song:
            what = f"{e.label} for {name}, bars {b0}-{b1}, no song" + (f" ({SKETCH_LABEL})" if e.sketch else "")
            problem = (f"Audition of {what}. There is no song: A is the part alone and B is the part with the click "
                       f"(the page calls B 'with the fix'), {fr.count_bars} bar{'s' if fr.count_bars != 1 else ''} of count-in click first.")
            row["note"] += "; no song: A is the part alone and B the part with a click (the page's 'with the fix')"
        else:
            problem = (f"Audition of {what}. A is the song alone, B is the song with the part under it "
                       f"(the page calls B 'with the fix': here it is the part), matched in loudness, {fr.count_bars} "
                       f"bar{'s' if fr.count_bars != 1 else ''} of count-in click first.")
            row["note"] += ("; A is the song alone and B the song with the part (the page's 'with the fix'); the part alone and the "
                            "version with the click are in listen.html")
        findings.append({"id": e.label, "n": i, "severity": "info", "tool": "hear", "kind": "audition", "track": e.label,
                         "where": f"bars {b0}-{b1}", "applies": "info", "problem": problem,
                         "fix": "Nothing to apply: this is for listening. The part alone and the version with a click are in "
                                "listen.html and in the ab folder."})
    run.write_json("findings.json", {"set": name, "notes": [], "findings": findings},
                   holds="what the review page needs to open this set (information only)")
    run.write_json("scan.json", {"tool": "hear", "mode": "folder", "set": "", "bars": [b0, b1], "level_db": values["level"]},
                   holds="the folder marker the review page reads")
    run.write_text("listen.html", _listen_page(name, entries, rows_ab, b0, b1, fr.no_song), holds="a page with every player of every take", encoding="utf-8")


def _listen_page(name, entries, rows_ab, b0, b1, no_song=False):
    from html import escape
    from urllib.parse import quote
    song = None
    parts = []
    for e in entries:
        r = rows_ab[e.label]
        song = r["a"] if not no_song else None
        lab = escape(SKETCH_LABEL) if e.sketch else "the audio part as it is"
        rows = "".join(f'<div class="p"><label>{escape(t)}</label><audio controls preload="none" src="ab/{quote(r[k])}"></audio></div>'
                       for k, t in ((("part", "part alone"), ("click", "part and click")) if no_song else
                                    (("b", "song with part"), ("part", "part alone"), ("click", "song with part and click"))))
        parts.append(f"<section><h2>{escape(e.label)}</h2><p class=\"n\">{lab}</p>{rows}</section>")
    head = (f'<div class="p"><label>song alone</label><audio controls preload="none" src="ab/{quote(song)}"></audio></div>'
            if song else "")
    css = ("body{font:16px/1.5 system-ui,sans-serif;margin:0 auto;max-width:44rem;padding:1rem 16px;background:#fbfaf7;color:#222}"
           "@media(prefers-color-scheme:dark){body{background:#1b1b1d;color:#e8e6e1}}"
           ".p{margin:.6rem 0}label{display:block;font-size:.85rem;opacity:.75}audio{width:100%}.n{opacity:.75;margin:0 0 .4rem}"
           "section{border-top:1px solid #8884;margin-top:1.2rem;padding-top:.4rem}")
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>Hear {escape(name)}</title><style>{css}</style></head><body>\n"
            f"<h1>{escape(name)}, bars {b0}-{b1}</h1>\n"
            "<p>Every file starts on the same bar line after the same count-in click and is matched in loudness, so you can switch "
            "between them while they play. Measured, not heard: whether a part sounds right is for your ears.</p>\n"
            f"{head}\n" + "\n".join(parts) + "\n</body></html>\n")


def main(argv=None):
    ap = O.parser("hear", __doc__, PARAMS, PRESETS, takes=1, group="Settings")
    ap.add_argument("part", nargs="?", default=None, help="the part: a MIDI file, or an audio file made by another Workshop tool")
    ap.add_argument("--song", default=None, metavar="FILE", help="the song's mix, when the lead sheet does not name it")
    for act in ap._actions:                                     # --takes is a count on every other command: the folder is --from
        if act.dest == "takes":                                  # --takes FOLDER still works for one more release, unlisted
            act.type, act.default, act.metavar, act.help = str, None, "FOLDER", O.argparse.SUPPRESS
    ap.add_argument("--from", dest="takes", default=None, metavar="FOLDER",
                    help="build the set for every take in this folder (a Workshop tool's output); instead of PART")
    ap.add_argument("--parts", nargs="+", default=None, metavar="PART",
                    help="play these parts TOGETHER as one sketch (MIDI or audio files, or a Workshop tool's run folder: its kept take); "
                         "instead of PART")
    a = ap.parse_args(argv)
    values = P.resolve(a, PARAMS, PRESETS)
    if str(a.lock or "").strip():
        raise CreateError("hear takes no --lock: it plays a part as it is and changes nothing in it")
    if sum(1 for x in (a.part, a.takes, a.parts) if x) > 1:
        raise CreateError("give one PART, or --from FOLDER, or --parts PART PART ...: not more than one of them")
    if not a.part and not a.takes and not a.parts:
        raise CreateError("give the part to hear (a MIDI or audio file), or --from FOLDER for every take of a Workshop tool's output, "
                          "or --parts PART PART ... to hear several together")

    run = _HearRun("hear", values, a.out, a.seed, 1, [], a.json, a.sheet, a.draft, keep_float=getattr(a, "float", False))
    sheet = _load_sheet(run)
    notes_out = []

    # ---- the parts
    if a.takes:
        entries, folder, notes_out = collect_takes(a.takes)
        what = f"{len(entries)} take{'s' if len(entries) != 1 else ''} from {folder.name}"
    elif a.parts:
        members = [_entry_of(x, notes_out) for x in a.parts]
        entries = [_together(members)]
        what = f"{len(members)} parts together"
    else:
        p = Path(a.part).expanduser()
        if not p.is_file():
            raise CreateError(f"can't find the part '{a.part}': give a MIDI file or an audio file")
        entries = [Entry(1, _safe(p.stem), _kind_of(p), p)]
        what = p.name
    run.takes = len(entries)
    for e in entries:
        for m in _members(e):
            if m.kind == "mid":
                _read_midi(m)
    if values["part_bar"] and all(m.kind == "mid" for e in entries for m in _members(e)):
        run.warn("--part-bar only moves an audio part: a MIDI part already knows its bars")

    # ---- the song and the bars
    tm = run.timemap()
    n_bars = len(sheet["bars"])
    song, sr, song_how, song_text = _song_audio(run, a)
    given = parse_bars(values["bars"])
    if given:
        run.check_bars(list(given), what="--bars")
        b0, b1 = given
        why = "chosen with --bars"
    else:
        grid = S.grid(sheet)
        seen = [_activity(e, tm, sr, values["part_bar"], grid, n_bars) for e in entries]
        seen = [x for x in seen if x[0] is not None]
        if not seen:
            raise CreateError("the part is silent: there is nothing to hear (choose bars with --bars to hear the song alone)")
        first = min(x[0] for x in seen)
        if first > n_bars:
            raise CreateError(f"the part first plays in bar {first} but the song has {n_bars} bars: check --part-bar, or the part's tempo")
        if len(seen) == 1:
            act, unit = seen[0][1], seen[0][2]
        else:                                                    # several takes: each counts in proportion to its own busiest bar
            act, unit = [sum((x[1][k] / max(x[1])) if max(x[1]) > 0 else 0.0 for x in seen) for k in range(n_bars)], "relative"
        n_play = n_bars                                          # only bars that start inside the song's own audio can be chosen
        if song is not None:
            n_play = max(1, sum(1 for k in range(1, n_bars + 1) if float(tm.sec(tm.bar_beat(k))) * sr < len(song)))
        chosen = choose_bars(sheet, act[:n_play], n_play, unit)
        if chosen is None:
            raise CreateError("the part is silent in every bar of the song: there is nothing to hear (choose bars with --bars to "
                              "hear the song alone)")
        b0, b1, why = chosen
    fr = make_frame(song, sr, tm, sheet, b0, b1, values["count_in"], values["click_db"], notes_out)
    del song
    if fr.silent_song and not fr.no_song:
        run.warn(f"the song is silent in bars {b0}-{b1} (check --song and --bars): there is no loudness to match the part to, so "
                 f"the files are not loudness-matched and the part sits {abs(values['level']):.1f} dB "
                 f"{'under' if values['level'] <= 0 else 'over'} its own level instead")
    if fr.no_song and values["level"] != PARAMS["level"].default:
        run.warn("--level does nothing without a song: the sketch is set to a fixed loudness")

    # ---- report header
    run.title(f"{what} against {sheet.get('name') or 'the song'}, bars {b0}-{b1}" if not fr.no_song
              else f"{what} for {sheet.get('name') or 'the song'}, bars {b0}-{b1} (no song)")
    run.say(f"Song    {sheet.get('name') or 'the song'}  (" + (song_text if not fr.no_song else
            "none: no --song, and the lead sheet names no mix and no stems, so the sketch is played by itself") + ")")
    run.say(f"Bars    {b0}-{b1}  ({b1 - b0 + 1} bar{'s' if b1 != b0 else ''}, {fr.seconds:.2f} s; {why}). "
            f"The files start exactly on bar {b0}'s bar line.")
    run.say(f"Tempo   {tm.describe()}, from the lead sheet")
    run.say("Count-in " + (f"{fr.count_bars} bar{'s' if fr.count_bars != 1 else ''} of click ({fr.bar_beats:g} beats each at {fr.bpm:.1f} BPM, "
                          f"{fr.n_in / float(sr):.2f} s in all) at the start of every file" if fr.n_in else "none (--count-in 0)"))
    if fr.no_song:
        run.say(f"Level   no song to match to: the sketch is set to {NO_SONG_LUFS:g} LUFS")
    else:
        run.say(f"Level   the part sits {abs(values['level']):.1f} dB {'under' if values['level'] <= 0 else 'over'} the song's loudness; "
                f"all the files are matched to the song alone")
    run.say("")

    # ---- pass 1: every take, kept in memory when small
    results, kept_bytes = [], 0
    tp_a = audio.true_peak_db(fr.S, sr)
    worst = tp_a if not fr.no_song else -120.0
    for e in entries:
        K, nnotes = _part_slice(e, tm, sr, fr.a, fr.b, fr.beat0, fr.beat1, values["part_bar"], run.warnings, fr.grid, (b0, b1))
        e.nnotes = nnotes
        e.chart = _chart(e, K, fr, sheet)
        r = build_take(fr, K, values["level"])
        e.silent_here = r["quiet"]
        worst = max(worst, r["tp"]["with part"], r["tp"]["with part and click"])
        size = (r["B"].nbytes + r["C"].nbytes + r["P"].nbytes)
        if kept_bytes + size <= KEEP_BYTES:
            kept_bytes += size
            r["keep"] = True
        else:
            r = {k: v for k, v in r.items() if k not in ("B", "C", "P")}
            r["keep"] = False
        results.append(r)
        del K
    cg = min(0.0, GUARD_DB - worst)                              # one gain for every song file, so they stay matched
    gain = np.float32(10 ** (cg / 20.0))

    # ---- pass 2: the files
    if cg < -0.005:
        run.warn(f"the song files were turned down together by {abs(cg):.2f} dB so every file stays at or under {CEILING_DB:g} dBTP")
    pieces = lambda x: np.concatenate([fr.count, x]).astype(np.float32)
    song_name = f"song alone, bars {b0}-{b1}.wav"
    lufs_a = fr.T + cg
    if not fr.no_song:
        A_full = pieces(fr.S * gain)
        run.write_wav(_ab_name(song_name), A_full, sr, bars=f"{b0}-{b1}", holds="the song alone")
    rows_ab = {}
    json_takes = []
    for e, r in zip(entries, results):
        if not r["keep"]:
            K, _ = _part_slice(e, tm, sr, fr.a, fr.b, fr.beat0, fr.beat1, values["part_bar"], [], fr.grid, (b0, b1))
            r = dict(build_take(fr, K, values["level"]), keep=True)
        nm = _names(e, fr)
        gp = min(cg, GUARD_DB - r["tp"]["part alone"]) if not r["quiet"] else 0.0
        B_full, C_full = pieces(r["B"] * gain), pieces(r["C"] * gain)
        P_full = pieces(r["P"] * np.float32(10 ** (gp / 20.0)))
        detail = dict(bars=f"{b0}-{b1}", level_db=values["level"])
        sk = {"sketch": True} if e.sketch else {}
        if not fr.no_song:
            run.write_wav(_ab_name(nm["b"]), B_full, sr, take=e.take, holds="the song with the part", **detail)
        run.write_wav(_ab_name(nm["p"]), P_full, sr, take=e.take, holds="the part alone", **dict(detail, **sk))
        run.write_wav(_ab_name(nm["c"]), C_full, sr, take=e.take,
                      holds="the part with a click" if fr.no_song else "the song with the part and a click", **detail)
        expect = fr.total
        for nme, arr in (("with part", B_full), ("part alone", P_full), ("with part and click", C_full)):
            if len(arr) != expect:
                raise CreateError(f"internal check failed: {nme} is {len(arr)} samples, expected {expect}")
        meas = {"song alone": (lufs_a, tp_a + cg),
                "with part": (r["lufs"]["with part"] + cg, r["tp"]["with part"] + cg),
                "part alone": ((r["lufs"]["part alone"] + gp) if r["lufs"]["part alone"] is not None else None,
                            (r["tp"]["part alone"] + gp) if not r["quiet"] else None),
                "with part and click": (r["lufs"]["with part and click"] + cg, r["tp"]["with part and click"] + cg)}
        if fr.no_song:                              # nothing to compare with: the song-based rows are not reported
            meas.pop("song alone")
            meas.pop("with part")
        spread = max(abs(meas[k][0] - lufs_a) for k in ("with part", "with part and click") if k in meas)
        if not fr.silent_song:                      # with a silent song there is nothing to match to (said once, above)
            if meas["part alone"][0] is not None and abs(meas["part alone"][0] - lufs_a) > LOUD_TOLERANCE:
                diff = meas["part alone"][0] - lufs_a
                run.warn(f"{e.label}: the part alone is {abs(diff):.1f} LU {'quieter' if diff < 0 else 'louder'} than the song alone"
                         + (f", because it was turned down to stay at or under {CEILING_DB:g} dBTP" if gp < cg - 0.005 else ""))
            if spread > LOUD_TOLERANCE:
                run.warn(f"{e.label}: the files differ by {spread:.1f} LU (more than {LOUD_TOLERANCE} LU)")
        if r["quiet"]:
            run.warn(f"{e.label}: the part is silent in bars {b0}-{b1}: the files with the part are the song alone"
                     + (" (choose other bars with --bars)" if not given else ""))
        label = SKETCH_LABEL if e.sketch else "the audio part as it is"
        part_file, click_file = _safe(nm["p"][:-4]) + ".wav", _safe(nm["c"][:-4]) + ".wav"
        rows_ab[e.label] = {"a": _safe(song_name[:-4]) + ".wav" if not fr.no_song else part_file,
                            "b": _safe(nm["b"][:-4]) + ".wav" if not fr.no_song else click_file,
                            "part": part_file, "click": click_file,
                            "matched_db": round(r["match_db"] + cg, 1), "seconds": round(fr.total / float(sr), 1),
                            "note": label + (f"; {e.note}" if e.note else ""), "label": e.label, "sketch": e.sketch,
                            "bars": [b0, b1], "count_in_bars": fr.count_bars}
        # ---- the take's lines in the report
        if e.kind == "mix":
            names = ", ".join(m.file_name() for m in e.members)
            head = f"{e.label}: {len(e.members)} parts played together ({names}; " \
                   + (f"{e.nnotes} MIDI note{'s' if e.nnotes != 1 else ''} in these bars; " if e.nnotes is not None else "") \
                   + (f"{SKETCH_LABEL})" if e.sketch else "audio as it is)")
        else:
            head = f"{e.label}: {e.path.name}  ("
            head += (f"MIDI, {e.nnotes} note{'s' if e.nnotes != 1 else ''} in these bars; {SKETCH_LABEL})" if e.kind == "mid"
                     else f"audio, played as it is; {SKETCH_LABEL})" if e.sketch else "audio, played as it is)")
        run.say(head)
        run.say(e.chart)
        run.say("  measured (the music only, after the count-in):")
        secs = fr.seconds
        tab = [(k, secs, meas[k][0], meas[k][1]) for k in ("song alone", "with part", "part alone", "with part and click") if k in meas]
        for line in _table(tab):
            run.say(line)
        run.say(f"    length of each file: {fr.total} samples = {fr.total / float(sr):.3f} s "
                f"({fr.n_in} of count-in, then {fr.n} of music)")
        run.say("")
        json_takes.append({"label": e.label, "take": e.take, "kind": e.kind, "notes": e.nnotes, "sketch": e.sketch,
                           "measured": {k: {"lufs": None if v[0] is None else round(float(v[0]), 2),
                                            "true_peak_db": None if v[1] is None else round(float(v[1]), 2)}
                                        for k, v in meas.items()},
                           "samples": int(fr.total), "matched_db": round(r["match_db"] + cg, 2)})
        r.pop("B", None), r.pop("C", None), r.pop("P", None)
    _write_review_files(run, entries, rows_ab, sheet, b0, b1, fr, values)       # adds to the rows' notes, so before ab.json
    run.write_json("ab/ab.json", rows_ab, holds="the pairs for the review page's players")

    for w in notes_out:
        run.warn(w)
    if run.writing:
        run.say(f"To listen: hypnomix review {run.folder()}   (or open listen.html in that folder)")
    run.say("Checked by measurement: the lengths, the bar-line alignment, the loudness (LUFS) and the true peak of every file. "
            "Nothing was judged by ear: listen, and keep what you like.")
    return run.finish(extra={"bars": [b0, b1], "samples": int(fr.total), "sample_rate": int(sr), "count_in_samples": int(fr.n_in),
                             "song": song_how, "song_alone_lufs": None if fr.no_song else round(float(lufs_a), 2),
                             "takes_measured": json_takes,
                             "safety_gain_db": round(float(cg), 3)})


if __name__ == "__main__":
    main()
