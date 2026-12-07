"""hypnomix leadsheet: the whole song on one editable page, read from a recording or started from a few typed lines.

    hypnomix leadsheet SONG                                 read a song and print its lead sheet (writes nothing)
    hypnomix leadsheet SONG --out DIR                       the same, and a NEW sheet.json (and leadsheet.txt) in DIR/leadsheet-1/
    hypnomix leadsheet MIX.wav --stems STEMS/ --vocal VOX.wav --drums DRUMS.wav     a mix with its stems, a vocal, a drum bounce
    hypnomix leadsheet SONG.als | SONG.rpp | SESSION/       a Live set, a REAPER project, a HypnoMix Studio session: its tempo map and tracks
    hypnomix leadsheet MIX.wav --sheet sheet.json --out DIR      fill what a sheet from hypnomix chords does not have yet
    hypnomix leadsheet --new "My song" --bpm 92 --key "A minor" --chords "Am F C G" --form "intro 4, verse 8, chorus 8, verse 8, chorus 8, outro 4"
    hypnomix leadsheet --new "Waltz" --bpm 84 --meter 3/4 --chords "| D | A | Bm | G |"        a song from nothing, in 3/4
    hypnomix leadsheet SHEET --show                         print the chart and the questions
    hypnomix leadsheet SHEET --set "5: Am" --set "key 9-16: C major" --set "section 13-20: chorus" --out DIR     correct it into a NEW sheet
    hypnomix leadsheet SHEET --answer 2=Cmaj7 --answer 3=ok --out DIR     answer questions (the number is the one --show prints)
    hypnomix leadsheet SHEET --approve --out DIR            say you have checked it: a NEW sheet marked approved
    hypnomix leadsheet SHEET --click --out DIR              a click on every bar line and a sketch of the chord roots, alone and over the song

WHAT IT IS. Every Workshop tool builds on one lead sheet (sheet.json): the song's real bar lines and tempo map, the key of each part,
the chords of every bar with how sure each is, the sections and how hard each plays (energy), the song's own feel (how its players
sit against the grid), where the drums hit, where the singer rests, and what instruments the song already has. This command
gathers all of it in one place, says what it is unsure of as plain QUESTIONS, and lets you correct it in plain words.

READING A SONG. Give a recording (a mix, or the stems of a song, or a folder of them), a Live set (.als), a REAPER project (.rpp), a
HypnoMix Studio session or a MIDI file. --stems DIR adds the stems of a mix; --drums FILE, --vocal FILE and --mix FILE name a drum stem
or bounce, the lead vocal and the mix. What it reads, and from what:
  Bar lines and tempo     a Live set's tempo map, a REAPER project's tempo map (ramps included), a HypnoMix Studio session's tempo, a MIDI
                          file's tempo, else the beat of the recording
                          (checked against its chords: a wrong bar line puts every chord in the wrong bar, so when the check is
                          not sure it says CHECK THE BAR LINES FIRST and the first question is about them). --bpm and --meter
                          help it when the beat is followed wrongly or the song is not in 4. A beat tracker often puts the first or the last
                          bar line a long way off (from 40 ms to a whole beat); a line that far from the steady tempo of the bars around
                          it is put back on that tempo, the note says so, and a move of more than 50 ms is a question (a song that
                          really starts with a short bar or slows down at its end would look the same).
                          A recording with NO DRUMS has no beat to follow: then the bar lines come from where the chords change and
                          new sound starts (a note or a strum of any stem), at the steady tempo you give with --bpm, else near the
                          tracker's, else the best of 60 to 180 beats a minute. Bar 1 is the last bar line at or before the start of
                          the music, so a quiet intro with only a pad does not move it (the same carry-back is done to a tracker that
                          starts late). The tempo is exact in a steady song and only a guess in one that speeds up or slows down:
                          when few of the bar lines land on a change or a hit, or no tempo was given, the sheet says CHECK THE BAR
                          LINES FIRST, asks, and is never described as checked. BPM counts quarter notes in every meter: 120 BPM
                          in 7/8 is a bar of 3.5 quarter notes (1.75 s). A recording whose bar is not a whole number of quarter
                          notes (7/8) cannot have its beat followed: type the song with --new, or give a project.
  A stems folder         that also holds the mix (a file named like a mix, or one that is the sum of the others) uses that file
                          as the mix; it is never listed as an instrument.
  Chords and key          hypnomix chords: from the harmony of the song (drums and vocals left out), exactly from MIDI notes,
                          each chord with its confidence and its nearest alternatives; the key follows the chords and may
                          change. Unless you say --no-key-check the key of each stretch is also checked against the notes
                          of the recording, and a disagreement becomes a question.
  Sections and energy     where the sound changes (loudness, brightness, tone, harmony, how busy it is), at bar lines, with the
                          bars that sound alike given one name. The names intro, verse, chorus, bridge and outro are GUESSES from how
                          loud each part is and which parts come back: the first question asks you to check them. Energy is each
                          bar's rank in the song for loudness (half), how many notes start (a third) and brightness, 0 to 1.
                          The last part is called the outro only when it is clearly quieter than the loudest part. A section whose
                          bars change key lists every key it holds ("A minor then D minor"), not just the commonest.
  Rhythm grid             which grid each bar is built on (straight sixteenths, triplets, or both), from where the drum hits fall.
  Feel and drum hits      hypnomix feel: from a drum stem, else the kick, snare and hat stems, else the mix (rougher), and the
                          bass, keys, pad, lead and voice stems it can follow. Where too little was heard the stated defaults
                          stand and the sheet says so.
  Vocal phrases and rests from the level of the lead vocal (a gate with a quarter-second hold); rests of at least --min-rest beats
                          are listed. A mix alone cannot say where the singer rests: that stays "not read". Phrases carry
                          the pitch range sung (the 10th to the 90th percentile).
  What the song has       from track and file names (drums, bass, keys, pad, voice...); a name it cannot place is a question.
  Where the audio is      the sheet records the song's mix and stems (a mix found beside a Live set or a project, the files its tracks play,
                          every one that is one whole file) so the tools that play a part over the song (hear, the click) can find it.
                          A track of several clips has no one file to name: the sheet says so in a plain note, and so when no mix was found.

Every uncertain thing becomes a numbered question in the sheet, like "bars 17 to 24: C or C major 7?". Nothing is guessed
silently: --show prints the questions first.

STARTING FROM NOTHING. --new NAME with --bpm, --chords (and --key; without it the key is worked out from the chords), and
optionally --form, --meter (3/4, 6/8, 7/8...; --bpm counts quarter notes in every meter). It has no recording to learn from, so its
feel is the STATED DEFAULTS (every offset 0, 3 ms of white jitter, straight) and the report says so. What you typed is taken as right: the new sheet is approved, unless it holds an
open question (more chords than the form has bars): then it is not approved until you answer it and add --approve.
A new sheet has no drum hits, so a bass made from it plays a rhythm cell, not the kicks. Give it the hits of a drum take
(a MIDI file you made or got) or of a recording of the drums: `hypnomix feel TAKE.mid --sheet SHEET --out DIR`, or
`hypnomix leadsheet TAKE.mid --sheet SHEET --out DIR`, which keeps your chords, sections and approval and adds the feel.

CORRECTING. --set may be given many times. "5: Am", "6.3: F/C", "5: Am F" and "5-8: Am" correct chords (see hypnomix chords).
"key 9-16: C major" sets the key of those bars. "section 13-20: chorus" (or "chorus@0.9", with its energy) names those bars a section;
the sections around it are cut to fit. "role Track 3: keys" says what a track is. --answer N=WORDS answers question N of the sheet
you gave: a chord (Cmaj7) for a chord question, a key (A minor) for a key question, a role for a role question, and "ok" to say
"as it is, I checked". Answered questions leave the sheet, and a correction that settles a question removes it. Any correction
makes the new sheet NOT approved again until you add --approve. A sheet with no chords can be approved (the bar lines, keys and sections), and the report says there were no chords to check.

APPROVING. --approve marks the sheet as checked by you. The other Workshop tools stop at a sheet that is not approved and
holds chords it was unsure of, unless you add --draft there; an approved sheet is used as it is. The approval remembers the chords,
keys, sections and bar lines it covered; if the file is changed by hand afterwards --show says so.

THE CLICK. --click makes click.wav (a click on every beat, higher on each bar line, with a bass sketch of each chord's lowest
note) and, when the song's audio is known (--song FILE, else from the sheet's own source), click-with-song.wav: the
song at its own level with the sketch under it, so you can hear whether bar 1 lands where you hear the bar start and whether
the chords sit in the right bars. The sketch is made by hypnomix, not your instrument; the files stay at or under -1 dBTP. A sheet with no chords gets a click on the bar lines only, and the report says no chord roots were drawn.

WHAT IT WRITES (only with --out DIR, always NEW files in DIR/leadsheet-<n>/): sheet.json, leadsheet.txt (the chart and the
questions), click.wav and click-with-song.wav with --click, each with a .prov.json, and manifest.json. Your recordings, sets and
sheets are never changed. It makes one result: --seed, --takes and --lock are refused (reading is not random).

CHECKED BY MEASUREMENT, NOT BY EAR. The reading is arithmetic on the recording and has been checked against synthetic songs with
known chords, sections, feel and rests (bar lines from a recording within 25 ms at each of the 13 tempos tried from 70 to 140 BPM, the
worst bar being 23 ms off and most under 5 ms; with no drums, within 25 ms in 4/4 and 3/4 at a steady tempo given exactly (a given tempo is
kept, never replaced by a fitted one; one that does not sit on the hits is flagged, and a tempo off by under half a percent cannot be told)
or, with no tempo, found from 60 to 180 BPM, where it is always flagged as a guess: most songs from 90 to 150 BPM came out within 25 ms, a
few within 50 ms, and a ramp is flagged, not followed; from a Live set or a REAPER project with a tempo map, a ramp included, they are exact;
sections within a bar, hits within a few milliseconds, rests within a beat). It has NOT been measured on real recordings, real mixes will do
worse, and nothing here was judged by ear: play
the click over the song, read the chart with the music, answer the questions, then approve.

NEVER: it never writes in place, never overwrites a file, never starts Live or REAPER, never uses a network, a model or a paid service.

Options (the sheet-reading ones are the same as hypnomix chords and hypnomix feel).
"""
import copy
import hashlib
import json
import re
import shutil
import tempfile
import types
from pathlib import Path

import numpy as np

from hypnomix.create import CreateError, audio, chords as CH, feel as FE, out as O, params as P, sheet as S, synth
from hypnomix.create.notes import Note, Part

PARAMS = {
    "resolution": P.Param("half", kind="choice", choices=("half", "beat", "bar"),
                          help="how often the chord may change: per half bar, per beat or per bar"),
    "vocab": P.Param("all", kind="choice", choices=("all", "triads", "basic"),
                     help="which chords it may name: all (with sevenths and suspended chords), triads or basic (major and minor only)"),
    "tuning": P.Param(True, kind="bool", help="follow how far the recording sits from A=440 when reading chords"),
    "key": P.Param("", kind="str",
                   help="the key if you know it, like 'A minor' (reading: the key to read the chords in; --new: the song's key; "
                        "default: worked out from the chords)"),
    "bpm": P.Param(0.0, 0.0, 400.0, 1.0, "float",
                   help="--new: the tempo; reading: the tempo of a recording whose beat is followed wrongly or that has no drums (0 = find it)",
                   unit="BPM"),
    "sure": P.Param(0.6, 0.05, 0.95, 0.05, "float", help="a chord under this confidence becomes a question (the other Workshop tools use 0.6)"),
    "sections": P.Param("auto", kind="choice", choices=("auto", "one"),
                        help="auto: find where the song changes; one: the whole song is one section"),
    "key_check": P.Param(True, kind="bool",
                         help="also check the key of each stretch against the notes of the recording (about a second per half minute)"),
    "hit_sensitivity": P.Param(0.5, 0.0, 1.0, 0.05, "float", help="how readily faint drum hits are counted (0 only clear hits, 1 also faint ones)"),
    "min_rest": P.Param(1.0, 0.25, 16.0, 0.25, "float", unit="beats",
                        help="the shortest silence of the voice that counts as a rest between phrases"),
    "click_db": P.Param(-14.0, -30.0, -6.0, 1.0, "float", unit="dB",
                        help="--click: how far under the song's own peak the click and the chord sketch sit"),
}
PRESETS = {
    "quick": {"resolution": "bar", "key_check": False,
              "_desc": "a faster, rougher read: one chord per bar and no check of the key against the notes"},
    "detailed": {"resolution": "beat", "_desc": "a chord may change on every beat"},
}

SKETCH_LABEL = "a sketch, not your instrument"
CEILING_DB = -1.0
GUARD_DB = -1.02                      # what the guards aim for so that the 24-bit file still measures at or under the ceiling
FEAT_SR = 22050                       # the rate the section and energy features are read at
MIN_SECTION_BARS = 4                  # no section is shorter than this
MIN_SONG_BARS = 8                     # a song shorter than this is one section
SEG_REL = 0.15                        # a change counts when its novelty is this share of the strongest one (and a real change in loudness/tone)
SAME_SECTION = 1.0                    # sections whose average bars differ by less than this (feature units, see ears/sections.py) share a letter
CHORUS_ENERGY = {"chorus", "hook", "drop"}
MAX_CHORD_QUESTIONS = 12
LOUD_LAST = 0.1                       # the last part, when it comes once, is an outro only if it is clearly quieter than the loudest part (by this much energy)
ENERGY_W = (0.5, 0.3, 0.2)            # the weights of loudness, onsets per second and brightness in a bar's energy
FLAT_DB, FLAT_OCT, FLAT_ONS = 1.0, 0.15, 0.5   # a feature that moves less than this across the song carries no energy
VOICE_FLOOR_DB = 30.0                 # the voice is "singing" within this many dB of its loud passages
VOICE_HOLD_S = 0.25                   # a pause shorter than this does not end a phrase's sound
VOICE_BLIP_S = 0.12                   # a sound shorter than this is a click or a breath, not singing
GRID_CODES = {(0, 3, 6, 9): "16", (0, 4, 8): "8t", (0, 2, 4, 6, 8, 10): "16t", (0, 2, 3, 4, 6, 8, 9, 10): "mixed"}
GRID_WORDS = {"16": "straight sixteenths", "8t": "eighth-note triplets", "16t": "sixteenth-note triplets", "mixed": "straight and triplet hits mixed"}
SAMPLE_RATE = 44100
GRID_MIN_RUN = 4                      # bars: a rhythm grid that differs from the song's counts only when it holds for this long

# the engineer's role -> (the role the sheet's existing_roles uses, the feel group the stem is measured as)
_ROLE_MAP = {"lead_vocal": ("voice", "voice"), "backing_vocal": ("backing", None), "kick": ("drums", "kick"),
             "snare": ("drums", "snare"), "hats": ("drums", "hat"), "toms": ("drums", "drums"), "overheads": ("drums", "drums"),
             "drums": ("drums", "drums"), "bass": ("bass", "bass"), "guitar": ("guitar", "keys"), "keys": ("keys", "keys"),
             "synth": ("synth", "lead"), "strings": ("strings", "pad"), "pad": ("pad", "pad"), "brass": ("brass", "lead"),
             "fx": ("fx", None), "other": ("other", None)}
NOT_HARMONY = ("drums", "voice", "backing", "fx")
SHEET_ROLES = ("drums", "bass", "keys", "guitar", "pad", "strings", "synth", "brass", "voice", "backing", "fx", "other")
FEEL_GROUPS = ("bass", "keys", "pad", "lead", "voice")
_AUDIO_EXT = (".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".ogg")


# ================================================================ small helpers
def _first_line(e):
    s = str(e).strip().splitlines()
    return s[0] if s else type(e).__name__


def _attempt(what, notes, fn, default=None):
    """Run one optional layer. A layer that cannot be read leaves a plain note and the default, never stops the whole sheet."""
    try:
        return fn()
    except (Exception, CreateError) as e:
        notes.append(f"{what} could not be read: {_first_line(e)}")
        return default


_SUFFIX_WORDS = {"": "", "m": " minor", "7": " 7", "maj7": " major 7", "m7": " minor 7", "sus2": " sus 2", "sus4": " sus 4",
                 "dim": " diminished", "aug": " augmented", "add9": " add 9"}


def plain_chord(label):
    """'Cmaj7' -> 'C major 7', 'Am' -> 'A minor', 'F/C' -> 'F over C': a chord in words a person would say."""
    if label == S.NO_CHORD:
        return "no chord"
    bass = ""
    main = label
    if "/" in label:
        main, bass = label.split("/", 1)
        bass = " over " + bass
    m = re.match(r"^([A-G][#b]?)(.*)$", main)
    if not m:
        return label
    return m.group(1) + _SUFFIX_WORDS.get(m.group(2), m.group(2)) + bass


def bars_text(bars):
    """[17..24] -> 'bars 17 to 24'; [2, 6, 10] -> 'bars 2, 6 and 10'; one bar -> 'bar 5'."""
    bars = sorted(set(int(b) for b in bars))
    if not bars:
        return "no bars"
    if len(bars) == 1:
        return f"bar {bars[0]}"
    runs, a = [], bars[0]
    for x, y in zip(bars, bars[1:] + [None]):
        if y != x + 1:
            runs.append((a, x))
            a = y
    if len(runs) == 1:
        return f"bars {runs[0][0]} to {runs[0][1]}"
    parts = [f"{a}" if a == z else (f"{a}, {z}" if z == a + 1 else f"{a} to {z}") for a, z in runs]
    if len(parts) > 6:
        return "bars " + ", ".join(parts[:5]) + f" and {len(bars) - sum(z - a + 1 for a, z in runs[:5])} more"
    return "bars " + ", ".join(parts[:-1]) + " and " + parts[-1]


def parse_bar_range(text, what):
    m = re.match(r"^\s*(\d+)\s*(?:-\s*(\d+))?\s*$", str(text))
    if not m:
        raise CreateError(f"can't read the bars in {what!r}: write them like 9 or 9-16")
    a = int(m.group(1))
    b = int(m.group(2)) if m.group(2) else a
    if a < 1 or b < a:
        raise CreateError(f"{what!r}: bars count from 1 and a range goes upward")
    return a, b


def _mmss(t):
    t = max(0.0, float(t))
    return f"{int(t // 60)}:{int(t % 60):02d}"


def _q(kind, text, bars=None, **extra):
    d = {"kind": kind, "text": text, "bars": [int(b) for b in (bars or [])]}
    d.update(extra)
    return d


def normalise_questions(sheet):
    """Every question as a dict with a kind, a text and its bars. A sentence from another tool (or a question from hypnomix chords, whose
    text begins 'chords:') becomes the matching kind; anything else is a 'note' that is answered with ok."""
    out = []
    for q in sheet.get("questions") or []:
        if isinstance(q, str):
            out.append(_q("note", q))
            continue
        d = dict(q)
        text = str(d.get("text", ""))
        d["bars"] = [int(b) for b in d.get("bars", [])]
        if "kind" not in d:
            body = re.sub(r"^chords:\s*", "", text)
            mk = re.match(r"^key:\s*(.+?) or (.+?)\?", body)
            mc = re.match(r"^bar (\d+) beat ([0-9.]+): (\S+?)(?: or (\S+?))?\? \((\d+)% sure\)", body)
            if text.startswith("chords:") and mk:
                d.update(kind="key", options=[mk.group(1), mk.group(2)])
                if d["bars"] and 1 <= d["bars"][0] <= len(sheet.get("bars", [])):      # the stretch that has this key, from the bar it names
                    b0 = d["bars"][0]
                    name = sheet["bars"][b0 - 1]["key"].get("name")
                    last = b0
                    while last < len(sheet["bars"]) and sheet["bars"][last]["key"].get("name") == name:
                        last += 1
                    d["bars"] = list(range(b0, last + 1))
            elif text.startswith("chords:") and body.startswith("are the bar lines"):
                d.update(kind="bars", options=["ok"])
            elif text.startswith("chords:") and mc:
                d.update(kind="chord", beat=float(mc.group(2)), label=mc.group(3), alt=mc.group(4) or "",
                         options=[mc.group(3)] + ([mc.group(4)] if mc.group(4) else []), conf=int(mc.group(5)) / 100.0)
                d["bars"] = d["bars"] or [int(mc.group(1))]
            elif text.startswith("chords:") and d.get("label"):
                d.update(kind="chord", options=[d["label"]] + ([d["alt"]] if d.get("alt") else []))
                d.setdefault("beat", 1.0)
            else:
                d["kind"] = "note"
            text = body if text.startswith("chords:") else text
        d["text"] = text
        out.append(d)
    sheet["questions"] = out
    return out


def _sum_to_wav(paths, work, name):
    import soundfile as sf
    tot = None
    sr0 = None
    for p in paths:
        y, sr = audio.load(p, mono=True)
        y = y[:, 0].astype(np.float32)
        if sr0 is None:
            sr0, tot = sr, y.astype(np.float64)
            continue
        if sr != sr0:
            import librosa
            y = librosa.resample(y, orig_sr=sr, target_sr=sr0)
        n = max(len(tot), len(y))
        a = np.zeros(n)
        a[:len(tot)] += tot
        a[:len(y)] += y
        tot = a
    out = Path(work) / name
    sf.write(str(out), tot.astype(np.float32), sr0, subtype="FLOAT")
    return out


def _mono_rate(paths, sr=FEAT_SR):
    """The sum of the files as one mono signal at `sr`."""
    import librosa
    tot = None
    for p in paths:
        y, fs = audio.load(p, mono=True)
        y = y[:, 0].astype(np.float32)
        if fs != sr:
            y = librosa.resample(y, orig_sr=fs, target_sr=sr)
        if tot is None:
            tot = y.astype(np.float64)
        else:
            n = max(len(tot), len(y))
            a = np.zeros(n)
            a[:len(tot)] += tot
            a[:len(y)] += y
            tot = a
    return (tot if tot is not None else np.zeros(0)).astype(np.float32)


# ================================================================ what the song gives us
class Inputs:
    """The files and facts a song offers: its kind, the audio of each part, the MIDI notes, the tracks and what they are."""

    def __init__(self):
        self.name, self.kind, self.path = "Untitled", "audio", ""
        self.set_path = self.proj_path = None          # a Live set / another project, for its tempo map
        self.midi_files, self.midi_notes, self.tm_mid = [], [], None
        self.mix = None                                # a mix file (or the render of a project)
        self.files = {}                                # feel group -> path (drums, kick, snare, hat, bass, keys, pad, lead, voice)
        self.harmony = []                              # files the chords are read from
        self.all_audio = []                            # files that make up the song
        self.tracks = []                               # [{name, role, sure, path}]
        self.project_tempo_ok = True
        self.have_project_audio = False
        self.work = ""                                 # the scratch folder this run builds its sums and renders in (never named in a sheet)
        self.beside_mix = None                         # a mix file found beside a project
        self.audio_names = []                          # the names of a project's audio tracks
        self.tempo_changes = 0                         # points on a REAPER project or a HypnoMix Studio session's tempo map
        self.left_out = []                             # lines about files left out of the instruments (a copy of the mix): they travel with the sheet


def _meaning(name):
    from hypnomix.engineer import roles as ER
    r = ER.by_name(name)
    if r is None:
        return "other", None, False
    sheet_role, group = _ROLE_MAP[r]
    return sheet_role, group, True


def _mixy(path):
    return bool(CH._words(Path(path).name) & set(CH.MIX_WORDS)) and not _meaning(Path(path).stem)[2]


MIX_FOLDERS = ("bounces", "renders", "render", "mixdown", "mixdowns", "export", "exports", "mix", "mixes")


def _mix_beside(project, tracks):
    """A mix of the song lying beside a Live set, a REAPER project or a HypnoMix Studio session: an audio file with the project's own name,
    or named like a mix (mix, master, final, bounce...), in the project's folder or in a folder of bounces next to it, and not one
    of the project's own tracks. The one with the project's name first, else the first by name. None when there is none."""
    p = Path(project)
    base = p.parent if p.is_file() else p
    own = {str(Path(t["path"]).resolve()) for t in tracks if t.get("path")}
    stem = (p.stem if p.is_file() else p.name).lower()
    exact, named = [], []
    try:
        folders = [base] + [d for d in sorted(base.iterdir()) if d.is_dir() and d.name.lower() in MIX_FOLDERS]
        for d in folders:
            for f in sorted(d.iterdir()):
                if f.suffix.lower() not in _AUDIO_EXT or not f.is_file() or str(f.resolve()) in own:
                    continue
                if f.stem.lower() == stem:
                    exact.append(f)
                elif _mixy(f):
                    named.append(f)
    except OSError:
        return None
    pick = (exact or named or [None])[0]
    return pick.resolve() if pick is not None else None


def _check_file(p, what):
    q = Path(p).expanduser()
    if not q.is_file():
        raise CreateError(f"can't find {what} '{p}'")
    return q


def gather(a, kinds, work, note):
    """Work out what the song is made of from the command line: the sources (classified like hypnomix chords does) and the
    extra --stems, --drums, --vocal and --mix."""
    inp = Inputs()
    inp.work = str(Path(work).resolve())
    extra = []
    if a.stems:
        d = Path(a.stems).expanduser()
        if not d.is_dir():
            raise CreateError(f"--stems wants a folder of stems: '{a.stems}' is not a folder")
        extra = CH._classify([str(d)])["audio"]
    named = {}
    if a.drums:
        named["drums"] = _check_file(a.drums, "the drum file")
    if a.vocal:
        named["voice"] = _check_file(a.vocal, "the vocal file")
    mix = _check_file(a.mix, "the mix") if a.mix else None
    inp.midi_files = list(kinds["midi"])
    if kinds["set"] or kinds["project"]:
        _gather_project(inp, (kinds["set"] or kinds["project"])[0], work, note)
        if extra:
            note("--stems was ignored: a project's own tracks are the stems")
        if mix is not None:
            inp.mix = mix
        for g, pth in named.items():
            inp.files[g] = pth
    elif kinds["audio"] or extra or named or mix:
        def keep_note(m):
            if "mix" in m and ("another copy" in m or "and is the mix" in m or "is the sum of" in m):
                inp.left_out.append(m)
            note(m)
        _gather_audio(inp, list(kinds["audio"]), extra, named, mix, work, keep_note)
    elif kinds["midi"]:
        inp.kind = "midi"
        inp.path = str(Path(kinds["midi"][0]).resolve())
        inp.name = Path(kinds["midi"][0]).stem
        from hypnomix.create import smf
        parts, _tm, _meter = smf.read_smf(kinds["midi"][0])
        for part in parts:
            role, group, sure = ("drums", None, True) if part.is_drum else _meaning(part.name)
            lo = min((n.pitch for n in part.notes), default=None)
            hi = max((n.pitch for n in part.notes), default=None)
            inp.tracks.append({"name": part.name, "role": role, "sure": sure, "path": "", "lo": None if part.is_drum else lo,
                               "hi": None if part.is_drum else hi})
    return inp


def _same_file(a, b):
    return Path(a).resolve() == Path(b).resolve()


def _is_sum_of(f, others):
    """True when file `f` is the sum of `others` (or very nearly: the same shape, within a factor of two in level)."""
    if len(others) < 2:
        return False
    t, s = _mono_rate([f]).astype(np.float64), _mono_rate(others).astype(np.float64)
    n = min(len(t), len(s))
    if n < FEAT_SR:
        return False
    t, s = t[:n], s[:n]
    nt, ns = float(np.linalg.norm(t)), float(np.linalg.norm(s))
    return nt > 0 and ns > 0 and float(t @ s) / (nt * ns) > 0.97 and 0.5 < nt / ns < 2.0


def _stems_without_mix(stems, mix, note):
    """A stems folder often holds the mix as well. Returns (the stems without it, the mix found among them or None): a file that is
    the mix given, a file named like a mix (mix, master, final, bounce...), or a file that is the sum of the others (when there are
    at least three others) is the mix, never an instrument."""
    keep = [f for f in stems if not (mix is not None and _same_file(f, mix))]
    found = None
    for f in list(keep):
        if _mixy(f):
            if mix is None and found is None:
                found = f
                note(f"'{Path(f).name}' sits with the stems and is the mix: it is used as the mix, not as an instrument")
            else:
                note(f"'{Path(f).name}' is another copy of the mix: it is left out of the instruments")
            keep.remove(f)
    if mix is None and found is None and len(keep) >= 4:
        for f in list(keep):
            if not _meaning(Path(f).stem)[2] and _is_sum_of(f, [g for g in keep if g != f]):
                found = f
                keep.remove(f)
                note(f"'{Path(f).name}' is the sum of the other files: it is used as the mix, not as an instrument")
                break
    return keep, found


def _gather_audio(inp, aud, extra, named, mix, work, note=lambda m: None):
    stems = list(aud) + list(extra)
    if mix is None:
        if len(aud) == 1:                                   # the file given is the mix; a folder given with --stems holds its stems
            mix, stems = aud[0], list(extra)
        else:
            mixy = [f for f in stems if _mixy(f)]
            if mixy:
                mix = mixy[0]
                stems.remove(mix)
    elif mix in stems:
        stems.remove(mix)
    stems, found = _stems_without_mix(stems, mix, note)
    if mix is None:
        mix = found
    first = mix or (stems[0] if stems else None) or next(iter(named.values()), None)
    inp.kind = "audio"
    inp.path = str(Path(first).resolve()) if first else ""
    inp.name = Path(first).stem if first else "Untitled"
    if mix is None and len(stems) > 1:
        inp.name = Path(stems[0]).resolve().parent.name or inp.name
    groups = {}
    for f in stems:
        role, group, sure = _meaning(Path(f).stem)
        inp.tracks.append({"name": Path(f).stem, "role": role, "sure": sure, "path": str(Path(f).resolve())})
        if group:
            groups.setdefault(group, []).append(f)
        if role not in NOT_HARMONY:
            inp.harmony.append(f)
    for g, paths in groups.items():
        inp.files[g] = paths[0] if len(paths) == 1 else _sum_to_wav(paths, work, f"{g}-sum.wav")
    for g, pth in named.items():                             # a file named on the command line is that part, whatever its own name says
        inp.files[g] = pth
        mine = [t for t in inp.tracks if t["path"] == str(Path(pth).resolve())]
        if mine:                                             # the folder holds it too, perhaps under a name that says nothing: it is that part
            mine[0]["role"], mine[0]["sure"] = ("drums" if g == "drums" else "voice"), True
            inp.harmony = [h for h in inp.harmony if str(Path(h).resolve()) != mine[0]["path"]]
        else:
            inp.tracks.append({"name": Path(pth).stem, "role": "drums" if g == "drums" else "voice", "sure": True,
                               "path": str(Path(pth).resolve())})
    inp.mix = mix
    inp.all_audio = ([mix] if mix is not None else []) + stems + [q for q in named.values()
                                                                    if not any(_same_file(q, x) for x in ([mix] if mix is not None else []) + stems)]
    if not inp.harmony and mix is not None:
        inp.harmony = [mix]


def _gather_project(inp, path, work, note):
    """A Live set, a REAPER project or a HypnoMix Studio session: its tempo, its tracks, the audio they play."""
    import soundfile as sf
    from hypnomix import project as PJ
    from hypnomix.project import model as PM
    p = Path(path)
    try:
        proj = PJ.load(p)
    except CreateError:
        raise
    except SystemExit as e:
        raise CreateError(str(e))
    except Exception as e:
        raise CreateError(f"can't read '{p.name}' as a project: {_first_line(e)}")
    inp.kind = {"live": "als", "reaper": "rpp", "ardour": "ardour"}.get(proj.daw, proj.daw)
    inp.path = str(p.resolve())
    inp.name = p.stem if p.is_file() else p.name
    if proj.daw == "live":
        inp.set_path = p
    else:
        inp.proj_path = p
        inp.tempo_changes = int(getattr(proj, "tempo_changes", 0) or 0)
        if (getattr(proj, "tempo_changes", 0) or 0) > 1 and proj.daw != "reaper":     # a REAPER tempo map is followed exactly (TimeMap.from_reaper_tempo)
            inp.project_tempo_ok = False
    sr = SAMPLE_RATE
    end = float(proj.end())
    n = int(end * sr) if end > 0 else 0
    audio_tracks = proj.audio_tracks()
    miss = {Path(x[2]).name for x in proj.missing()}
    if miss:
        note("audio files the project names are missing, so those tracks are left out: " + ", ".join(sorted(miss)[:4]))
    sums = {}
    mixbuf = np.zeros(n, np.float32) if n else None
    for t in audio_tracks:
        role, group, sure = _meaning(t.name)
        inp.tracks.append({"name": t.name, "role": role, "sure": sure, "path": ""})
        if mixbuf is None:
            continue
        try:
            y = np.asarray(proj.render(t, sr), np.float32)[:n]
        except Exception as e:
            note(f"the track '{t.name}' could not be read: {_first_line(e)}")
            continue
        g = float(t.volume)
        par = t.parent
        while par is not None:
            g *= float(par.volume)
            par = par.parent
        y = y * np.float32(abs(g) if g else 1.0)
        mixbuf[:len(y)] += y
        for key in ([group] if group else []) + (["harmony"] if role not in NOT_HARMONY else []):
            buf = sums.setdefault(key, np.zeros(n, np.float32))
            buf[:len(y)] += y
        c = t.clips
        if len(c) == 1 and c[0].path and abs(c[0].start) < 1e-6 and not getattr(c[0].take, "offset", 0.0) and Path(c[0].path).is_file():
            inp.tracks[-1]["path"] = str(Path(c[0].path).resolve())
    for t in proj.tracks:                                    # MIDI tracks and others that play no audio
        if t not in audio_tracks and t.kind in ("midi", "audio") and t.on:
            role, group, sure = _meaning(t.name)
            inp.tracks.append({"name": t.name, "role": role, "sure": sure, "path": ""})
    inp.beside_mix = _mix_beside(p, inp.tracks)
    inp.audio_names = [t.name for t in audio_tracks]
    if mixbuf is not None and np.any(mixbuf):
        loud = np.flatnonzero(np.abs(mixbuf) > 1e-4)                  # a project's clips can run past the music: count bars to the last sound
        stop = min(len(mixbuf), int(loud[-1]) + 1 + int(0.1 * sr))
        mixbuf = mixbuf[:stop]
        sums = {k: v[:stop] for k, v in sums.items()}
        inp.have_project_audio = True
        mixp = Path(work) / "project-mix.wav"
        sf.write(str(mixp), mixbuf, sr, subtype="FLOAT")
        inp.mix = mixp
        inp.all_audio = [mixp]
        for key, buf in sums.items():
            if np.any(buf):
                pth = Path(work) / f"project-{key}.wav"
                sf.write(str(pth), buf, sr, subtype="FLOAT")
                if key == "harmony":
                    inp.harmony = [pth]
                else:
                    inp.files[key] = pth
        if not inp.harmony:
            inp.harmony = [mixp]


# ================================================================ bars, chords and keys
def _chord_params(p, bpb):
    values = {"resolution": p["resolution"], "vocab": p["vocab"], "tuning": p["tuning"], "key": p["key"],
              "bpm": p["bpm"], "beats": int(bpb), "sure": p["sure"]}
    return P.from_dict(values, CH.PARAMS, CH.PRESETS)


def _bpb_option(a):
    if not a.meter:
        return 4
    num, den = S._meter_pair(a.meter)
    bpb = num * 4.0 / den
    if abs(bpb - round(bpb)) > 1e-9:
        raise CreateError(f"a recording in {num}/{den} cannot have its beat followed: give --meter with a whole number of quarter notes "
                          f"in the bar (like 3/4 or 6/8, which is 3)")
    return int(round(bpb))


def extend_tracked_bars(sheet, dur, note):
    """A beat tracker stops at the last strong beat, so the last bar of a song that ends on its last chord can be missing. Bar lines
    are carried on at the tempo of the last bars while at least half of the next bar is still in the recording."""
    t = sheet["time"]
    if t.get("kind") != "bars" or len(t.get("bar_times", [])) < 4:
        return 0
    T = list(t["bar_times"])
    added = 0
    while added < 4:
        step = float(np.median(np.diff(T[-5:])))
        if dur - T[-1] < 0.5 * step:
            break
        T.append(T[-1] + step)
        b = sheet["bars"][-1]
        beats = float(b["beats"])
        sheet["bars"].append(S.make_bar(b["n"] + 1, b["beat0"] + beats, T[-2], T[-1], beats, "song", 0.5, dict(b["key"]), []))
        added += 1
    if added:
        t["bar_times"] = T
        sheet["sections"][-1]["bar1"] = len(sheet["bars"])
        sheet["sections"][-1]["n_bars"] = len(sheet["bars"])
        note(f"{added} more bar line{'s' if added != 1 else ''} {'were' if added != 1 else 'was'} carried on past the last beat the tracker found, "
             f"at the tempo of the bars before, because the recording goes on")
    return added


def read_bars_and_chords(a, p, inp, work, note, base=None, replace=False):
    """Build the sheet's bars (from the set, the project, the MIDI file or the beat of the recording) and read the chords on them.
    `base` is a sheet to fill (its bar lines, chords and keys are kept; `replace` reads the chords again). Returns
    (sheet, info) with info {grid, reading, key_qs, y, fe, keep, made_new}."""
    bpb = _bpb_option(a)
    cp = _chord_params(p, bpb)
    kinds = {"sheet": [], "audio": [], "set": [], "project": [], "midi": list(inp.midi_files)}
    beat_files_exist = bool(inp.mix is not None or inp.all_audio)
    midi_notes, tm_mid = [], None
    for mp in inp.midi_files:
        nn, tm_file = CH._midi_from_file(mp)
        midi_notes += nn
        tm_mid = tm_mid or tm_file
    if inp.set_path:
        midi_notes += CH._midi_from_set(inp.set_path, (lambda m: None) if beat_files_exist else note)
        kinds["set"] = [inp.set_path]
    if inp.proj_path:
        if inp.project_tempo_ok:
            kinds["project"] = [inp.proj_path]
        else:
            note("the project has a tempo map that hypnomix cannot follow exactly: the bar lines follow the recording's beat instead")
    beat_files = [inp.mix] if inp.mix is not None else list(inp.all_audio)
    kinds["audio"] = [Path(x) for x in beat_files]
    y = fe = None
    if inp.harmony:
        y = CH.load_mono(inp.harmony, note)
        fe = CH.audio_frontend(y, cp["tuning"])
    elif beat_files:
        y = CH.load_mono(beat_files, note)
        fe = CH.audio_frontend(y, cp["tuning"])
    have_evidence = bool(y is not None or midi_notes)
    if not have_evidence and base is None:
        raise CreateError("nothing to read the chords from: give a recording, a Live set with MIDI clips or audio, or a MIDI file")
    ns = types.SimpleNamespace(name=a.name or inp.name, typed=None, typed_start=1)
    grid, made_new = None, False
    if base is None:
        if not (kinds["audio"] or midi_notes or kinds["set"] or kinds["project"] or kinds["midi"]):
            raise CreateError("no bar lines to work on: give a recording, a Live set, a MIDI file or a project")
        sheet, grid = CH._make_sheet(ns, cp, kinds, midi_notes, tm_mid, note, fe, work)
        made_new = True
        if grid is not None and fe is not None:
            extend_tracked_bars(sheet, float(fe["dur"]), note)
    else:
        sheet = copy.deepcopy(base)
        note("the bar lines and tempo come from your lead sheet, not from the song's own files")
    n_bars = len(sheet["bars"])
    had = {b["n"] for b in sheet["bars"] if any(c["root_pc"] is not None for c in b["chords"])}
    keep = set() if (made_new or replace) else set(had)
    reading, key_qs = None, []
    if have_evidence:
        reading = CH.read_chords(sheet, cp, y, midi_notes, cp["key"], fe)
        for bn in range(1, n_bars + 1):
            if bn in keep:
                continue
            sheet["bars"][bn - 1]["chords"] = CH.reading_chords(reading, bn)
            if grid and grid["doubtful"]:
                for c in sheet["bars"][bn - 1]["chords"]:
                    c["conf"] = round(c["conf"] * (0.5 + 0.5 * grid["sure"]), 3)
        have_keys = any(b["key"].get("conf", 0) > 0 for b in sheet["bars"])
        if (made_new or replace or not have_keys) and reading.any_chord:
            for b, k in zip(sheet["bars"], reading.keys):
                b["key"] = {kk: vv for kk, vv in k.items() if kk != "alt"}
            key_qs = _key_questions(reading)
    sheet["approved"] = False if (made_new or len(keep) < n_bars) else bool(sheet.get("approved"))
    return sheet, {"grid": grid, "reading": reading, "key_qs": key_qs, "y": y, "fe": fe, "keep": keep, "made_new": made_new, "cp": cp,
                   "midi": bool(midi_notes)}


def _key_questions(reading):
    """A question for each stretch whose key is one of a relative pair (C major or A minor): the notes cannot say which."""
    qs, b = [], 0
    ks = reading.keys
    while b < len(ks):
        e = b
        while e + 1 < len(ks) and ks[e + 1]["name"] == ks[b]["name"] and ks[e + 1].get("alt") == ks[b].get("alt"):
            e += 1
        if ks[b].get("alt"):
            bars = list(range(b + 1, e + 2))
            qs.append(_q("key", f"{bars_text(bars)}: {ks[b]['name']} or {ks[b]['alt']}? (the two hold the same notes, so the notes cannot "
                                f"settle it; the chords lean {ks[b]['name']})", bars, options=[ks[b]["name"], ks[b]["alt"]]))
        b = e + 1
    return qs


# ================================================================ sections, energy, grid
def bar_features(mono, bar_t0, bar_t1):
    """The unscaled and scaled per-bar features of ears/sections.py, plus onsets per second, for the bars of the sheet."""
    import librosa
    from hypnomix.ears import sections as SE
    end = int(bar_t1[-1] * FEAT_SR)
    mm = np.asarray(mono, np.float32)[:end]
    if len(mm) < end:
        mm = np.pad(mm, (0, end - len(mm)))
    bt = np.asarray(bar_t0, float) - float(bar_t0[0])
    lead = int(round(float(bar_t0[0]) * FEAT_SR))
    mm = mm[lead:] if lead >= 0 else np.pad(mm, (-lead, 0))               # bar 1 may start a hair before the first sample
    F, R = SE.bar_features(mm, FEAT_SR, bt, raw=True)
    F, R = np.nan_to_num(F), np.nan_to_num(R)
    env = librosa.onset.onset_strength(y=mm, sr=FEAT_SR, hop_length=SE.HOP)
    fr = librosa.onset.onset_detect(onset_envelope=env, sr=FEAT_SR, hop_length=SE.HOP, units="frames")
    ts = fr * SE.HOP / float(FEAT_SR)
    edges = np.append(bt, bt[-1] + (bar_t1[-1] - bar_t0[-1]))
    counts = np.histogram(ts, bins=edges)[0].astype(float)
    dur = np.maximum(np.diff(edges), 1e-6)
    return F, R, counts / dur


def _place01(x, flat, size=True):
    """Each value's place among the others, 0 to 1: half its rank (ties share their average rank), half its size between the
    5th and 95th percentile (so a part 14 dB quieter than the rest is far under it, not one step under it). A feature that hardly
    moves across the song (`flat`) is 0.5 throughout."""
    from scipy.stats import rankdata
    x = np.asarray(x, float)
    if len(x) < 2 or (x.max() - x.min()) < flat:
        return np.full(len(x), 0.5)
    rank = (rankdata(x, method="average") - 1.0) / (len(x) - 1.0)
    if not size:
        return rank
    lo, hi = float(np.percentile(x, 5)), float(np.percentile(x, 95))
    if hi - lo < flat:
        return rank
    return 0.5 * rank + 0.5 * np.clip((x - lo) / (hi - lo), 0.0, 1.0)


def bar_energy(R, onsets):
    """Energy of every bar, 0 to 1: its place in the song for loudness (half the weight), for how many notes start (a third) and for
    brightness (a fifth)."""
    loud = R[:, 0] * 6.0                      # dB
    bright = R[:, 1]                          # octaves of the centroid
    parts = (_place01(loud, FLAT_DB), _place01(onsets, FLAT_ONS), _place01(bright, FLAT_OCT, size=False))
    e = sum(w * x for w, x in zip(ENERGY_W, parts))
    return np.clip(e, 0.0, 1.0)


def midi_bar_features(notes, tm, n_bars):
    """With no audio: per-bar features from the MIDI notes (how much sounds, how loud, how high, which notes) shaped like the audio ones."""
    R = np.zeros((n_bars, 15))
    ons = np.zeros(n_bars)
    for s, e, k, w in notes:
        b = tm.bar_of(float(s))[0] - 1
        if 0 <= b < n_bars:
            ons[b] += 1
            R[b, 0] += float(w) * max(float(e) - float(s), 0.05)
            R[b, 1] += float(k)
            R[b, 3 + int(k) % 12] += float(w)
    for b in range(n_bars):
        if ons[b]:
            R[b, 1] = R[b, 1] / ons[b] / 12.0
    R[:, 0] = np.log2(R[:, 0] + 1.0)
    sd = R.std(axis=0)
    F = (R - R.mean(axis=0)) / np.where(sd > 1e-9, sd, 1.0)
    return F, R, ons


def _segment(F, R, min_bars=MIN_SECTION_BARS, rel=SEG_REL):
    """Section boundaries (bar indices from 0, with 0 and n): where the song changes (a checkerboard novelty on the bars' similarity
    matrix, as in ears/sections.py), counting only changes that are real in loudness or tone, at least `min_bars` apart."""
    from scipy.signal import find_peaks
    from hypnomix.ears import sections as SE
    n = len(F)
    if n < 2 * min_bars:
        return [0, n]
    S_ = -np.linalg.norm(F[:, None] - F[None], axis=2)
    L = 4 if n >= 16 else 2
    g = np.outer(np.r_[-np.ones(L), np.ones(L)], np.r_[-np.ones(L), np.ones(L)])
    nov = np.zeros(n)
    for i in range(L, n - L + 1):
        nov[i] = (S_[i - L:i + L, i - L:i + L] * g).sum()
    nov = np.maximum(nov, 0)
    peaks, _ = find_peaks(nov, distance=min_bars)
    peaks = [int(p) for p in peaks if min_bars - 2 <= p <= n - min_bars + 2 and SE.block_change(R, int(p)) >= SE.MIN_CHANGE]
    if not peaks:
        return [0, n]
    top = max(nov[p] for p in peaks)
    chosen = []
    for p in sorted([p for p in peaks if nov[p] >= rel * top], key=lambda q: -nov[q]):
        if all(abs(p - q) >= min_bars for q in chosen) and min_bars <= p <= n - min_bars + 0:
            chosen.append(p)
    chosen = sorted(chosen)[:max(1, n // min_bars - 1)]
    return sorted(set([0, n] + chosen))


def _letters(R, bounds):
    """One letter per section: sections whose average bars sound alike (the same loudness, tone and harmony) share one."""
    from scipy.cluster.hierarchy import fcluster, linkage
    V = np.array([R[a:z].mean(axis=0) for a, z in zip(bounds[:-1], bounds[1:])])
    if len(V) < 2:
        return ["A"] * len(V)
    ids = fcluster(linkage(V, "average"), SAME_SECTION, "distance")
    seen, out = {}, []
    for i in ids:
        if i not in seen:
            seen[i] = chr(ord("A") + min(len(seen), 25))
        out.append(seen[i])
    return out


def name_sections(letters, energy):
    """Names for sections, from which ones come back and how loud each is: the loudest letter that comes back is the chorus (with
    nothing coming back, a part clearly louder than the rest), a first part that does not come back is the intro, a last one the
    outro (unless it is among the loudest parts: then it is called what a loud part is called), the others verse, bridge, break.
    Guesses, and the sheet says so."""
    n = len(letters)
    count = {}
    for L in letters:
        count[L] = count.get(L, 0) + 1
    mean_e = {L: float(np.mean([e for l2, e in zip(letters, energy) if l2 == L])) for L in count}
    ends = n > 2 and letters[0] == letters[-1] and count[letters[0]] == 2        # the same first and last part: intro and outro
    repeated = [L for L in dict.fromkeys(letters) if count[L] > 1 and not (ends and L == letters[0])]
    chorus = max(repeated, key=lambda L: mean_e[L]) if repeated and len(count) > 1 else None
    if chorus is None and len(count) > 2:
        order = sorted(count, key=lambda L: -mean_e[L])
        if count[order[0]] == 1 and mean_e[order[0]] >= 0.6 and mean_e[order[0]] - mean_e[order[1]] >= 0.15:
            chorus = order[0]
    if n == 2 and len(count) == 2:
        return ["intro", "verse"] if energy[1] >= energy[0] else ["verse", "outro"]
    top_e = max(mean_e.values())
    name_of, after_chorus = {}, False
    for i, L in enumerate(letters):                      # one name per letter, in the order the letters first appear
        if L in name_of:
            continue
        taken = set(name_of.values())
        if L == chorus:
            name_of[L] = "chorus"
        elif i == 0 and n > 1 and (count[L] == 1 or ends):
            name_of[L] = "intro"
        elif chorus is None and len(count) > 2 and top_e >= 0.6 and count[L] == 1 and mean_e[L] >= top_e - LOUD_LAST:
            name_of[L] = "chorus"                        # nothing comes back, but this part is as loud as the loudest
        elif i == n - 1 and i > 0 and count[L] == 1 and mean_e[L] >= top_e - LOUD_LAST:
            name_of[L] = "chorus" if chorus is not None else "verse" if "verse" not in taken else "bridge"     # as loud as the loudest: not a way out
        elif i == n - 1 and i > 0 and count[L] == 1:
            name_of[L] = "outro"
        elif count[L] > 1:
            name_of[L] = "verse" if "verse" not in taken else "interlude"
        elif chorus is not None and letters.index(chorus) < i:
            name_of[L] = "bridge" if "bridge" not in taken else "break"
        else:
            name_of[L] = "verse" if "verse" not in taken else "break"
    names = [name_of[L] for L in letters]
    if ends:
        names[-1] = "outro"
    return names


def set_sections(sheet, runs):
    """Replace the sheet's sections with `runs`: [(name, bar0, bar1, energy or None, letter)] covering every bar in order. Section ids
    follow the new-sheet rule (the name, with a number from the second one); every bar gets its section; a section's energy is the
    average of its bars unless one was given (then its bars take it too)."""
    seen, total = {}, {}
    for nm, *_ in runs:
        total[nm] = total.get(nm, 0) + 1
    secs = []
    for nm, b0, b1, en, letter in runs:
        seen[nm] = seen.get(nm, 0) + 1
        sid = nm if total[nm] == 1 else f"{nm}{seen[nm]}"
        if en is not None:
            for b in sheet["bars"][b0 - 1:b1]:
                b["energy"] = float(en)
        e = float(en) if en is not None else float(np.mean([b["energy"] for b in sheet["bars"][b0 - 1:b1]]))
        s = {"id": sid, "name": nm, "bar0": b0, "bar1": b1, "n_bars": b1 - b0 + 1, "energy": round(e, 3),
             "chorus_like": nm in CHORUS_ENERGY}
        if letter:
            s["letter"] = letter
        secs.append(s)
        for b in sheet["bars"][b0 - 1:b1]:
            b["section"] = sid
    sheet["sections"] = secs
    for s in secs:
        names = [sheet["bars"][i]["key"].get("name") or S.key_name(sheet["bars"][i]["key"]["tonic"], sheet["bars"][i]["key"]["mode"])
                 for i in range(s["bar0"] - 1, s["bar1"])]
        order = list(dict.fromkeys(names))                   # the keys of the section in the order they come
        s["keys"] = order
        s["key"] = (order[0] if len(order) == 1 else " then ".join(order)) if order else ""
    return secs


def sections_to_runs(sheet):
    return [(s["name"], s["bar0"], s["bar1"], None, s.get("letter", "")) for s in sheet["sections"]]


def layer_sections(sheet, F, R, onsets, mode, found_info, notes):
    """Energy for every bar, then the sections. found_info collects whether real changes were found."""
    n = len(sheet["bars"])
    en = bar_energy(R, onsets)
    for b, e in zip(sheet["bars"], en):
        b["energy"] = round(float(e), 3)
    if mode == "one" or n < MIN_SONG_BARS:
        bounds, found = [0, n], False
    else:
        bounds = _segment(F, R)
        found = len(bounds) > 2
    found_info["found"] = found
    found_info["short"] = n < MIN_SONG_BARS
    if not found:
        set_sections(sheet, [("song", 1, n, None, "")])
        return
    letters = _letters(R, bounds)
    sec_e = [float(np.mean(en[a:z])) for a, z in zip(bounds[:-1], bounds[1:])]
    names = name_sections(letters, sec_e)
    set_sections(sheet, [(nm, a + 1, z, None, L) for nm, L, a, z in zip(names, letters, bounds[:-1], bounds[1:])])


def grid_kinds(sheet, hits):
    """The rhythm grid of every bar from where the drum hits fall (core/grid.py), or None when it cannot be said (too few hits, bars of
    different lengths)."""
    from hypnomix.core import grid as GR
    bs = sheet["bars"]
    lens = {float(b["beats"]) for b in bs}
    if len(lens) != 1 or abs(list(lens)[0] - round(list(lens)[0])) > 1e-9:
        return None
    bpb = int(round(list(lens)[0]))
    tm = S.timemap(sheet)
    pos, w = [], []
    for r in ("kick", "snare", "hat", "other"):
        for h in hits.get(r, []):
            beat = float(h["beat"])
            pos.append(beat + float(tm.ms_to_beats(float(h.get("offset_ms", 0.0)), beat)))
            w.append(float(h.get("strength", 1.0)))
    if len(pos) < 8:
        return None
    g = GR.detect(np.array(pos), np.array(w), bpb=bpb)
    kinds = [GRID_CODES.get(tuple(int(x) for x in g.positions(i)), "16") for i in range(len(bs))]
    main_kind = max(dict.fromkeys(kinds), key=kinds.count)
    i = 0
    while i < len(kinds):                                  # a different grid for fewer than GRID_MIN_RUN bars is a few stray hits, not a feel
        j = i
        while j + 1 < len(kinds) and kinds[j + 1] == kinds[i]:
            j += 1
        if kinds[i] != main_kind and j - i + 1 < GRID_MIN_RUN:
            kinds[i:j + 1] = [main_kind] * (j - i + 1)
        i = j + 1
    return kinds


# ================================================================ bar lines followed from a recording
SMOOTH_WINDOW = 9                     # bars: bar lines from a beat tracker are smoothed over this many bars (a straight line through each)
SMOOTH_STEADY = 1.15                  # ... only when the tracked bar lengths (10th to 90th percentile) stay within this ratio
SHIFT_MIN_MS = 4.0                    # a whole-kit shift under this is left alone


def _set_bar_times(sheet, T):
    T = [float(t) for t in T]
    if T and T[0] < 0.0 < T[1]:
        T[0] = 0.0                                     # a bar line before the start of the file is a rounding of the smoothing: bar 1 starts at 0
    sheet["time"]["bar_times"] = T
    for i, b in enumerate(sheet["bars"]):
        b["t0"], b["t1"] = T[i], T[i + 1]


OUTLIER_S = 0.035                     # a bar line this far (seconds) from the line through the bars around it is a tracker error, not scatter
MOVE_ASK_S = 0.05                     # ... and one that was moved by more than this is a question for the person


CURVE_S = 0.012                       # a tempo that bends by more than this (seconds, over a window) is fitted with its bend, not as a line


def _robust_fit(k, t, bend=0.0):
    """A straight line through (k, t) that a few lines far off do not pull, laid on the song's tempo change (`bend`, seconds per bar
    squared, the slope of the bar lengths): the median of the slopes between every pair of points, then a least-squares fit on the
    lines that sit within OUTLIER_S of it. Returns (a function of k, which points sat on the fit)."""
    w = len(k)
    m = float(np.mean(k))
    kc = k - m
    t = t - 0.5 * bend * kc * kc
    slopes = [(t[j] - t[i]) / (k[j] - k[i]) for i in range(w) for j in range(i + 1, w)]
    s = float(np.median(slopes))
    c = float(np.median(t - s * kc))
    ok = np.abs(t - (s * kc + c)) <= OUTLIER_S
    for _ in range(2):
        if ok.all() or ok.sum() < 3:
            break
        s, c = (float(x) for x in np.polyfit(kc[ok], t[ok], 1))
        ok = np.abs(t - (s * kc + c)) <= OUTLIER_S
    return (lambda x, s=s, c=c: s * (x - m) + c + 0.5 * bend * (x - m) ** 2), ok


def tempo_bend(inner):
    """How fast the bar lengths change, in seconds per bar squared: the median of the slopes between every pair of bar lengths (a few
    far-off lengths and the frame scatter do not move it). 0 when the bend is too small to matter inside a window."""
    n = len(inner)
    if n < 8:
        return 0.0
    j = np.arange(n, dtype=float)
    g = float(np.median([(inner[b] - inner[a]) / (j[b] - j[a]) for a in range(n) for b in range(a + 1, n)]))
    return g if 0.5 * abs(g) * (SMOOTH_WINDOW / 2.0) ** 2 > CURVE_S else 0.0


def smooth_bar_times(sheet, notes, moves=None):
    """The beat tracker puts every bar line on a frame of its analysis (about 23 ms), which is scatter that the player never had and
    that would be measured as looseness. A straight line is fitted through each bar line and its neighbours (a window of bars), which keeps
    a drifting tempo and takes the frame scatter out. The tracker also gets the first and the last bar line wrong now and then (by a beat
    or more), so the fit is a ROBUST one: a bar line that sits far off the line through its neighbours is left out of every fit and put on
    that line instead, and (when `moves` is a list) each such line is added to it as {"line", "ms"} so the report can ask about it. Not
    done when the tempo moves a great deal (the line would smear a real change)."""
    t = sheet["time"]
    if t.get("kind") != "bars" or len(t.get("bar_times", [])) < 6:
        return False
    T = np.asarray(t["bar_times"], float)
    d = np.diff(T)
    inner = d[1:-1] if len(d) >= 8 else d                    # the first and the last bar are what a tracker gets wrong: they do not decide
    if np.percentile(inner, 90) / max(np.percentile(inner, 10), 1e-9) > SMOOTH_STEADY:
        return False
    bend = tempo_bend(inner)
    n, k = len(T), np.arange(len(T), dtype=float)
    w = min(SMOOTH_WINDOW, n)
    out = np.zeros(n)
    far = []
    for i in range(n):
        a = min(max(0, i - w // 2), n - w)                   # a window of w lines, slid inward at the ends of the song
        f, ok = _robust_fit(k[a:a + w], T[a:a + w], bend)
        out[i] = f(float(i))
        if not ok[i - a]:
            far.append(i)
    if np.any(np.diff(out) <= 0):
        return False
    before = float(np.max(np.abs(out - T)) * 1000.0)
    _set_bar_times(sheet, out)
    notes.append(f"the bar lines found in the recording were smoothed (a beat tracker's lines scatter by up to {before:.0f} ms; "
                 f"the song's own tempo drift is kept)")
    if far:
        parts = [("the first" if i == 0 else "the last" if i == n - 1 else f"number {i + 1}") + f" ({(out[i] - T[i]) * 1000.0:+.0f} ms)" for i in far]
        notes.append("the beat tracker put " + ", ".join(parts[:4]) + (f" and {len(parts) - 4} more" if len(parts) > 4 else "") +
                     " bar line" + ("s" if len(far) > 1 else "") + " far from the steady tempo of the bars around "
                     + ("them" if len(far) > 1 else "it") + ", so they were put back on that tempo")
    if moves is not None:
        moves += [{"line": int(i), "ms": float((out[i] - T[i]) * 1000.0)} for i in far if abs(out[i] - T[i]) > MOVE_ASK_S]
    return True


def moves_question(moves, n_bars):
    """The question for bar lines the smoothing moved a long way (a pickup bar or a real slowing down would look the same)."""
    if not moves:
        return None
    bars = sorted({b for m in moves for b in (m["line"], m["line"] + 1) if 1 <= b <= n_bars})
    big = max(moves, key=lambda m: abs(m["ms"]))
    where = "the first bar line" if big["line"] == 0 else "the last bar line" if big["line"] == n_bars else f"the line before bar {big['line'] + 1}"
    return _q("bars", f"bar lines: the beat tracker put {where} {abs(big['ms']):.0f} ms {'later' if big['ms'] < 0 else 'earlier'} than the "
                      f"steady tempo of the bars around it, so it was moved onto that tempo ({len(moves)} line{'s' if len(moves) != 1 else ''} moved "
                      f"by more than {MOVE_ASK_S * 1000:.0f} ms). If the song really starts with a short bar or slows down at the end, "
                      f"give a sheet with the right bar lines. Play the click (--click) to check; answer ok when they are right.", bars, options=["ok"])


DRIFT_WINDOW = 3                      # bars either side of a bar whose drift is measured
DRIFT_MIN_HITS = 6


def drum_drift_ms(hits, bpb, n_bars):
    """How far the on-beat drum hits sit from the bar lines, as (the whole kit's median in ms, one correction per bar line in ms) or None
    when there are too few hits. Each instrument is taken from its own median first, so a bar where only the hats play does not pull the
    line away from a bar where the kick and snare play too. + = the hits are late (the bar line is early)."""
    per_role = {}
    for r in ("kick", "snare", "hat", "other"):
        rows = [(int(float(h["beat"]) // bpb), float(h["offset_ms"])) for h in hits.get(r, [])
                if abs(float(h["beat"]) - round(float(h["beat"]))) < 1e-6 and h.get("conf", 1.0) >= 0.3]
        if len(rows) >= 8:
            per_role[r] = rows
    if not per_role:
        return None
    med = {r: float(np.median([o for _, o in rows])) for r, rows in per_role.items()}
    glob = float(np.median(list(med.values())))
    bar_res = [[] for _ in range(n_bars)]
    for r, rows in per_role.items():
        for i, o in rows:
            if 0 <= i < n_bars:
                bar_res[i].append(o - med[r])
    d = np.full(n_bars, np.nan)
    for i in range(n_bars):
        pool = [x for j in range(max(0, i - DRIFT_WINDOW), min(n_bars, i + DRIFT_WINDOW + 1)) for x in bar_res[j]]
        if len(pool) >= DRIFT_MIN_HITS:
            d[i] = float(np.median(pool))
    ok = np.isfinite(d)
    if not ok.any():
        return glob, np.zeros(n_bars + 1)
    d = np.interp(np.arange(n_bars), np.flatnonzero(ok), d[ok])
    lines = np.concatenate([[d[0]], 0.5 * (d[:-1] + d[1:]), [d[-1]]]) + glob
    return glob, lines


def move_bar_times(sheet, roles, lines_ms, notes, what):
    """Move every bar line by its own number of milliseconds (+ = later) and put the measured hits on the new clock."""
    tm_old = S.timemap(sheet)
    T = np.asarray(sheet["time"]["bar_times"], float) + np.asarray(lines_ms, float) / 1000.0
    if np.any(np.diff(T) <= 0):
        return False
    _set_bar_times(sheet, T)
    tm_new = S.timemap(sheet)
    for d in roles.values():
        d["beat"] = np.asarray(tm_new.beat(np.asarray(tm_old.sec(np.asarray(d["beat"], float)), float)), float)
    notes.append(what)
    return True


# ================================================================ feel and drum hits
def layer_feel(sheet, inp, p, notes, info, tracked=False):
    """Measure the song's own feel and drum hits (hypnomix feel) and set the rhythm grid of every bar from the hits."""
    tm = S.timemap(sheet)
    sens = p["hit_sensitivity"]
    roles, source, used = {}, "drums", []

    def add(path, kind, role=None):
        try:
            r, _sec = FE.audio_roles(path, kind, tm, sens, role=role)
        except (Exception, CreateError) as e:
            notes.append(f"'{Path(str(path)).name}' could not be measured for feel: {_first_line(e)}")
            return False
        roles.update(r)
        used.append(Path(str(path)).name)
        return True

    got_drums = False
    if inp.files.get("drums"):
        got_drums = add(inp.files["drums"], "drums") or got_drums
    for g in ("kick", "snare", "hat"):
        if inp.files.get(g):
            got_drums = add(inp.files[g], "stem", g) or got_drums
    if inp.midi_files and not roles and not got_drums:
        from hypnomix.create import smf
        parts, _tm, _m = smf.read_smf(inp.midi_files[0])
        roles.update(FE.midi_roles(parts))
        used.append(Path(str(inp.midi_files[0])).name)
        source = "midi"
    no_kit = (bool(inp.tracks) and not got_drums and all(t.get("sure") for t in inp.tracks)
              and not any(t.get("role") == "drums" for t in inp.tracks))
    if no_kit and source != "midi":
        notes.append("the stems hold no drums, so no kick, snare or hat was looked for in the mix (a kit that is only in the mix can be "
                     "measured by giving its file with --drums)")
    elif not got_drums and inp.mix is not None and source != "midi":
        add(inp.mix, "mix")
        source = "mix"
    for g in FEEL_GROUPS:
        if inp.files.get(g):
            add(inp.files[g], "stem", g)
    if not roles:
        notes.append("no hits could be found to measure, so the feel stays at the stated defaults (every offset 0, 3 ms of white jitter, straight)")
        sheet["feel"] = S.default_feel()
        return sheet
    res = FE.measure(roles, FE._Grid.from_sheet(sheet), "grid", 3, 0.45, source)
    if tracked and sheet["time"].get("kind") == "bars" and len({round(float(b["beats"]), 6) for b in sheet["bars"]}) == 1:
        bpb = int(round(float(sheet["bars"][0]["beats"])))
        dr = drum_drift_ms(res["hits"], bpb, len(sheet["bars"]))
        if dr is not None and float(np.max(np.abs(dr[1]))) >= SHIFT_MIN_MS:
            moved = move_bar_times(sheet, roles, dr[1], notes,
                                   f"the bar lines followed from the recording were nudged to the drums' on-beat hits (by {float(np.min(dr[1])):+.0f} to "
                                   f"{float(np.max(dr[1])):+.0f} ms): the beat tracker's lines are only as exact as its analysis frame, and a recording "
                                   f"with no click drifts. The offsets of the instruments from each other are not touched")
            if moved:
                res = FE.measure(roles, FE._Grid.from_sheet(sheet), "grid", 3, 0.45, source)
    kinds = grid_kinds(sheet, res["hits"])
    for b, k in zip(sheet["bars"], kinds or ["16"] * len(sheet["bars"])):
        b["grid"] = k
    res = FE.measure(roles, FE._Grid.from_sheet(sheet), "auto", 3, 0.45, source)
    new = FE.apply_to_sheet(sheet, res)
    for k in ("feel", "hits"):
        sheet[k] = new[k]
    for n_ in res["notes"]:
        notes.append(n_)
    info["feel_files"] = used
    info["feel_source"] = source
    return sheet


# ================================================================ the voice
def layer_vocal(sheet, path, min_rest, notes, info):
    """Where the lead vocal sings and rests, from its level (a gate with a quarter-second hold), and what range it sings."""
    from hypnomix.core import pitch as PT
    tm = S.timemap(sheet)
    t, f0, db = PT.track(str(path), fmin=70.0, fmax=1000.0, floor_db=VOICE_FLOOR_DB + 5.0, cache=False)
    if not len(t) or not np.any(db > -80.0):
        notes.append(f"the vocal '{Path(str(path)).name}' is silent: no phrases were read")
        sheet["vocal"] = {"known": True, "phrases": [], "gaps": make_vocal_gaps(sheet, [], min_rest)}
        return
    hop = float(t[1] - t[0]) if len(t) > 1 else 0.0116
    hi = float(np.percentile(db[db > -80.0], 95))
    floor = float(np.percentile(db, 10))
    thr = max(hi - VOICE_FLOOR_DB, floor + 8.0)
    act = db > thr
    hold = max(1, int(round(VOICE_HOLD_S / hop)))
    runs = _runs(act, hold)
    runs = [(a, z) for a, z in runs if (z - a) * hop >= VOICE_BLIP_S]
    spans = [(float(t[a]), float(t[z - 1]) + hop) for a, z in runs]
    beats = [(float(tm.beat(a)), float(tm.beat(z))) for a, z in spans]
    merged = []
    for (b0, b1), (a, z) in zip(beats, runs):                 # a pause shorter than a rest does not end a phrase
        if merged and b0 - merged[-1][1] < min_rest:
            merged[-1][1] = b1
            merged[-1][3] = z
        else:
            merged.append([b0, b1, a, z])
    phrases, pooled = [], []
    m = 12.0 * np.log2(np.maximum(f0, 1.0) / 440.0) + 69.0
    for b0, b1, a, z in merged:
        seg = m[a:z]
        good = np.isfinite(seg)
        voiced = float(np.count_nonzero(good)) / float(max(1, int(np.count_nonzero(act[a:z]))))
        ok = _despike(_fold_octaves(seg))[good] if np.count_nonzero(good) >= 7 else seg[good]
        if len(ok) >= 3:
            pooled.append(ok)
            phrases.append({"beat0": round(b0, 4), "beat1": round(b1, 4), "pitch_lo": int(round(float(np.percentile(ok, 10)))),
                            "pitch_hi": int(round(float(np.percentile(ok, 90)))), "conf": round(float(min(1.0, voiced)), 3)})
        else:
            phrases.append({"beat0": round(b0, 4), "beat1": round(b1, 4), "pitch_lo": None, "pitch_hi": None,
                            "conf": round(float(min(1.0, voiced)), 3)})
    sheet["vocal"] = {"known": True, "phrases": phrases, "gaps": make_vocal_gaps(sheet, phrases, min_rest)}
    allp = np.concatenate(pooled) if pooled else np.zeros(0)
    info["voice_range"] = (int(round(float(np.percentile(allp, 10)))), int(round(float(np.percentile(allp, 90))))) if len(allp) else None
    if not phrases:
        notes.append("the vocal has no sound loud enough to count as singing")


def _fold_octaves(m, far=9.0):
    """A pitch tracker sometimes reports a note an octave or two low. A voice does not leap that far inside a phrase, so a frame more
    than `far` semitones from the phrase's median is put back by whole octaves."""
    m = np.asarray(m, float)
    good = np.isfinite(m)
    if np.count_nonzero(good) < 5:
        return m
    med = float(np.median(m[good]))
    k = np.where(good & (np.abs(m - med) > far), np.round((m - med) / 12.0), 0.0)
    k = np.where(good, k, 0.0)
    return m - 12.0 * k


def _despike(m, k=7):
    """A pitch track (MIDI numbers, NaN where unpitched) with the one-frame jumps of an octave error taken out: a running median over the
    frames that are pitched."""
    from scipy.signal import medfilt
    out = np.asarray(m, float).copy()
    good = np.isfinite(out)
    out[good] = medfilt(out[good], k if np.count_nonzero(good) >= k else 1)
    return out


def _runs(active, hold):
    """[(first frame, end frame)] of the True stretches, a False stretch of at most `hold` frames between them closed."""
    idx = np.flatnonzero(active)
    if not len(idx):
        return []
    out, a, prev = [], int(idx[0]), int(idx[0])
    for i in idx[1:]:
        if int(i) - prev > hold:
            out.append((a, prev + 1))
            a = int(i)
        prev = int(i)
    out.append((a, prev + 1))
    return out


def vocal_from_notes(sheet, notes, min_rest):
    """Phrases and rests from the notes of a sung part in a MIDI file, [(start beat, end beat, pitch)]: exact."""
    notes = sorted(notes)
    phrases, cur = [], None
    for st, en, pt in notes:
        if cur is not None and st - cur["end"] < min_rest:
            cur["end"] = max(cur["end"], en)
            cur["pitches"].append(pt)
        else:
            if cur is not None:
                phrases.append(cur)
            cur = {"start": st, "end": en, "pitches": [pt]}
    if cur is not None:
        phrases.append(cur)
    out = [{"beat0": round(c["start"], 4), "beat1": round(c["end"], 4), "pitch_lo": int(min(c["pitches"])), "pitch_hi": int(max(c["pitches"])),
            "conf": 1.0} for c in phrases]
    sheet["vocal"] = {"known": True, "phrases": out, "gaps": make_vocal_gaps(sheet, out, min_rest)}
    return (min(n[2] for n in notes), max(n[2] for n in notes)) if notes else None


def make_vocal_gaps(sheet, phrases, min_rest):
    return S.make_gaps(phrases, S.total_beats(sheet), min_rest)


# ================================================================ what the song has
def layer_roles(sheet, inp, notes, info):
    """existing_roles from the names of the tracks or stems, with the range of a bass or voice line when its audio is known."""
    from hypnomix.core import pitch as PT
    roles = {}
    for t in inp.tracks:
        r = roles.setdefault(t["role"], {"tracks": [], "midi_lo": None, "midi_hi": None})
        r["tracks"].append(t["name"])
        if t.get("lo") is not None:
            r["midi_lo"] = t["lo"] if r["midi_lo"] is None else min(r["midi_lo"], t["lo"])
            r["midi_hi"] = t["hi"] if r["midi_hi"] is None else max(r["midi_hi"], t["hi"])
    for role, group in (("bass", "bass"),):
        pth = inp.files.get(group)
        if role in roles and pth and Path(str(pth)).is_file():
            try:
                _, f0, db = PT.track(str(pth), fmin=38.0, fmax=400.0, cache=False)
                ok = f0[np.isfinite(f0)]
                if len(ok) >= 5:
                    m = _despike(12.0 * np.log2(ok / 440.0) + 69.0)
                    roles[role]["midi_lo"], roles[role]["midi_hi"] = int(round(float(np.percentile(m, 5)))), int(round(float(np.percentile(m, 95))))
            except (Exception, CreateError) as e:
                notes.append(f"the range of the bass could not be read: {_first_line(e)}")
    vr = info.get("voice_range")
    if vr and "voice" in roles:
        roles["voice"]["midi_lo"], roles["voice"]["midi_hi"] = vr
    sheet["existing_roles"] = roles
    return [t for t in inp.tracks if not t["sure"]]


# ================================================================ the key against the notes
def key_check(sheet, y, notes):
    """The key of each stretch checked against the notes of the recording (hypnomix/ears/key.py section_map): a stretch whose notes fit
    another scale than the chords' key becomes a question. Only for a steady tempo (the map counts bars from the tempo)."""
    import soundfile as sf
    from hypnomix.ears import key as K
    t = sheet["time"]
    bs = sheet["bars"]
    if t.get("kind") == "constant":
        bpm = float(t["bpm"])
    elif t.get("kind") == "bars" and len(bs) >= 4:
        lens = np.array([b["t1"] - b["t0"] for b in bs])
        if np.percentile(lens, 90) / max(np.percentile(lens, 10), 1e-9) > 1.12:
            notes.append("the key was not checked against the notes: the tempo moves, and that check counts bars from one tempo")
            return []
        bpm = float(np.mean([b["beats"] * 60.0 / (b["t1"] - b["t0"]) for b in bs]))
    else:
        notes.append("the key was not checked against the notes: the tempo moves, and that check counts bars from one tempo")
        return []
    if y is None or not len(y):
        return []
    with tempfile.TemporaryDirectory(prefix="hypnomix-key-") as wd:
        pth = Path(wd) / "harmony.wav"
        lead = float(t.get("start_sec", 0.0)) if t.get("kind") == "constant" else float(bs[0]["t0"])
        yy = np.asarray(y, np.float32)[int(lead * CH.AUDIO_SR):]
        sf.write(str(pth), yy, CH.AUDIO_SR, subtype="FLOAT")
        secs, _ = K.section_map(audio=str(pth), bpm=bpm * 4.0 / float(bs[0]["beats"]) if bs[0]["beats"] else bpm)
    qs = []
    for s in secs:
        if s["unsure"]:
            continue
        b0, b1 = (int(x) for x in s["bars"].split("-"))
        b1 = min(b1, len(bs))
        scale = frozenset((s["root"] + st) % 12 for st in K.MAJOR_STEPS)
        bad = [b for b in range(b0, b1 + 1) if frozenset(S.scale_pcs(bs[b - 1]["key"])) != scale and bs[b - 1]["key"].get("conf", 1) >= 0.0]
        if len(bad) >= max(4, (b1 - b0 + 1) // 2):
            cur = bs[bad[0] - 1]["key"]["name"]
            maj = S.key_name(s["root"], "major")
            mn = S.key_name((s["root"] + 9) % 12, "minor")
            cand = [maj, mn]
            qs.append(_q("key", f"{bars_text(bad)}: the chords say {cur}, but the notes heard fit {maj} or {mn} best. Which key is it? "
                                f"(or 'ok' if {cur} is right: a borrowed chord can do this)", bad, options=[cur] + cand, source="notes"))
    return qs


# ================================================================ the questions
def chord_questions(sheet, sure):
    rows = CH.table_rows(sheet, sure)
    groups = {}
    for r in rows:
        if not r["ask"]:
            continue
        alt = r["alts"][0]["label"] if r["alts"] else ""
        k = (r["label"], alt, round(r["beat"], 3))
        g = groups.setdefault(k, {"bars": [], "conf": []})
        g["bars"].append(r["bar"])
        g["conf"].append(r["conf"])
    ordered = sorted(groups.items(), key=lambda kv: (min(kv[1]["conf"]), min(kv[1]["bars"])))
    out = []
    for (label, alt, beat), g in ordered[:MAX_CHORD_QUESTIONS]:
        out.append(_q("chord", _chord_question_text(label, alt, beat, g["bars"], g["conf"]), g["bars"], beat=beat, label=label, alt=alt,
                      options=[label] + ([alt] if alt else []), conf=round(min(g["conf"]), 3)))
    more = len(ordered) - MAX_CHORD_QUESTIONS
    return out, max(0, more)


def _chord_question_text(label, alt, beat, bars, confs):
    what = f"{plain_chord(label)} or {plain_chord(alt)}" if alt else plain_chord(label)
    at = "" if abs(beat - 1.0) < 1e-9 else f" (from beat {beat:g})"
    sure_ = f"{min(confs):.0%}" if len(bars) == 1 else f"{min(confs):.0%} to {max(confs):.0%}"
    return f"{bars_text(bars)}{at}: {what}? ({sure_} sure)"


def section_question(sheet, found_info):
    secs = sheet["sections"]
    if not found_info.get("found"):
        if found_info.get("short"):
            return None
        return _q("sections", "sections: no clear change in the sound was found, so the song is one section. Tell me where the parts are "
                              "with --set \"section 9-16: chorus\" (or answer ok to keep it as one)", [], options=["ok"])
    listing = ", ".join(f"{s['name']} {s['bar0']}-{s['bar1']}" for s in secs)
    last = secs[-1]
    return _q("sections", f"sections: {listing}. Found from where the sound changes; the NAMES are guesses from how loud each part "
                          f"is and which come back. Are they right? (ok, or fix with --set \"section {last['bar0']}-{last['bar1']}: chorus\")",
              [], options=["ok"])


def grid_question(grid):
    if not grid or not grid["doubtful"]:
        return None
    return _q("bars", "bar lines: are the bar lines right? " + grid["why"] + ". Play the click (--click) against the song: bar 1 and the next few "
                      "should start where you hear the bars start. If not, read the song again with --bpm (and --meter if it is not in 4), or "
                      "give a sheet with the right bar lines. Answer ok when they are right.", [1], options=["ok"])


def role_questions(unknown):
    out = []
    for t in unknown:
        out.append(_q("role", f"what is '{t['name']}'? Its name does not say, so it is counted as 'other'. Answer with a role "
                              f"({', '.join(SHEET_ROLES[:9])}...), or ok to leave it", [], track=t["name"], options=list(SHEET_ROLES)))
    return out


# ================================================================ reading a whole song
def read_song(a, p, kinds, work, note, base=None, replace=False):
    """Everything: the sheet of a song, with `info` (what was found and what was not) for the report. With `base` (a sheet, usually from
    hypnomix chords) its bar lines, chords, keys and sections are kept and what it lacks is filled; `replace` reads everything again."""
    inp = gather(a, kinds, work, note)
    sheet, bi = read_bars_and_chords(a, p, inp, work, note, base, replace)
    info = {"inputs": inp, "grid": bi["grid"], "notes": [], "bi": bi}
    notes = info["notes"]
    notes.extend(inp.left_out)
    n = len(sheet["bars"])
    tracked = bi["grid"] is not None
    moves = []
    how = ["bar lines: " + _bar_source(inp, bi),
           "chords: " + ("from your lead sheet" if base is not None and not replace and len(bi["keep"]) == n else
                         "from MIDI notes" if bi["midi"] and bi["y"] is None else "from MIDI notes and the recording" if bi["midi"] else
                         "from the recording")]
    if bi["reading"] is not None and bi["reading"].tuning_cents:
        how.append(f"tuning {bi['reading'].tuning_cents:+.0f} cents from A=440")
    if tracked:
        _attempt("smoothing the bar lines", notes, lambda: smooth_bar_times(sheet, notes, moves))
    keep_sections = base is not None and not replace and _has_real_sections(base)

    # sections and energy
    found_info = {"found": False, "short": True}
    mono = None
    if inp.mix is not None or inp.all_audio:
        files = [inp.mix] if inp.mix is not None else list(inp.all_audio)
        mono = _attempt("the song's audio", notes, lambda: _mono_rate(files))
    feats = None
    if mono is not None and len(mono):
        feats = _attempt("sections and energy", notes, lambda: bar_features(mono, [b["t0"] for b in sheet["bars"]], [b["t1"] for b in sheet["bars"]]))
        src = "the loudness, brightness, tone and chroma of each bar"
    elif bi["midi"]:
        notes_midi = CH._midi_from_file(inp.midi_files[0])[0] if inp.midi_files else CH._midi_from_set(inp.set_path, lambda m: None)
        feats = _attempt("sections and energy", notes, lambda: midi_bar_features(notes_midi, S.timemap(sheet), n))
        src = "the MIDI notes of each bar"
    if feats is not None:
        F, R, ons = feats
        if keep_sections:
            for b, e in zip(sheet["bars"], bar_energy(R, ons)):
                b["energy"] = round(float(e), 3)
            found_info = {"found": True, "kept": True}
        else:
            _attempt("sections", notes, lambda: layer_sections(sheet, F, R, ons, p["sections"], found_info, notes))
        how.append("sections and energy: from " + src)
    elif keep_sections:
        how.append("sections and energy: from your lead sheet")
    else:
        notes.append("there is no audio or MIDI to tell sections or energy from: the song is one section at middle energy")
    if p["sections"] == "one" and not keep_sections:
        found_info["short"] = True                           # the person asked for one section: nothing to ask
    set_sections(sheet, sections_to_runs(sheet))             # the key of each section, now that the keys are in

    # feel and drum hits, the voice, what the song has
    if inp.files or inp.mix is not None or inp.midi_files:
        _attempt("feel and drum hits", notes, lambda: layer_feel(sheet, inp, p, notes, info, tracked))
        if info.get("feel_files"):
            how.append("feel and hits: from " + ", ".join(info["feel_files"]))
    else:
        notes.append("there is no audio to measure the feel from: the stated defaults stand")
        sheet["feel"] = S.default_feel()
    vpath = inp.files.get("voice")
    if vpath:
        _attempt("the vocal", notes, lambda: layer_vocal(sheet, vpath, p["min_rest"], notes, info))
        if sheet["vocal"].get("known"):
            how.append(f"vocal: from {Path(str(vpath)).name}")
    elif inp.midi_files and any(t["role"] == "voice" for t in inp.tracks):
        from hypnomix.create import smf
        parts, _tm, _m = smf.read_smf(inp.midi_files[0])
        vn = [(n.start_beat, n.end, n.pitch) for part in parts if not part.is_drum and _meaning(part.name)[0] == "voice" for n in part.notes]
        info["voice_range"] = vocal_from_notes(sheet, vn, p["min_rest"])
        how.append("vocal: from the notes of the sung part")
    else:
        sheet["vocal"] = {"known": False, "phrases": [], "gaps": []}
        notes.append("where the singer rests is not known: the song has no separate vocal (give --vocal FILE or the stems)")
    unknown = _attempt("what the song has", notes, lambda: layer_roles(sheet, inp, notes, info), [])
    if not inp.tracks:
        notes.append("what instruments the song has is not known from a single mix: give the stems (--stems DIR) or a session")
    sheet["source"] = _source_block(inp, sheet)
    notes.extend(_source_notes(inp, sheet["source"]))
    if base is not None and base.get("name"):
        sheet["name"] = base["name"]

    # the questions: bar lines, keys, chords (least sure first), sections, tracks it could not place
    kq = list(bi["key_qs"])
    carried = []
    if base is not None and not replace:
        carried = [q for q in normalise_questions(copy.deepcopy(base)) if q["kind"] in ("key", "bars", "note")]
        kq = carried_keys = [q for q in carried if q["kind"] == "key"] + kq
    if p["key_check"] and bi["y"] is not None and bi["reading"] is not None and bi["reading"].any_chord:
        extra = _attempt("the key check", notes, lambda: key_check(sheet, bi["y"], notes), [])
        have = {b for q in kq for b in q["bars"]}
        kq = kq + [q for q in extra if not set(q["bars"]) <= have]
    qs = [q for q in [grid_question(bi["grid"]), moves_question(moves, n)] if q]
    qs += [q for q in carried if q["kind"] in ("bars", "note")]
    qs += kq
    cq, more = chord_questions(sheet, p["sure"])
    qs += cq
    if more:
        notes.append(f"{more} more chord question{'s' if more != 1 else ''} were left out to keep the list short: every chord under "
                     f"{p['sure']:.0%} sure is marked ? in the chart")
    sq = None if keep_sections else section_question(sheet, found_info)
    if sq:
        qs.append(sq)
    qs += role_questions(unknown)
    sheet["questions"] = qs
    sheet["leadsheet"] = {"made_by": "hypnomix leadsheet", "how": how, "notes": list(notes), "edits": [], "answers": []}
    info["how"], info["found"] = how, found_info
    return sheet, info


def _bar_source(inp, bi):
    g = bi["grid"]
    if inp.kind == "als" and inp.set_path:
        return "the tempo map of the Live set"
    if inp.kind == "midi":
        return "the tempo of the MIDI file"
    if inp.kind in ("rpp", "ardour") and inp.project_tempo_ok:
        what = "REAPER project" if inp.kind == "rpp" else "HypnoMix Studio session"
        return f"the tempo map of the {what}" if inp.tempo_changes > 1 else f"the tempo of the {what} (steady)"
    if g is not None:
        what = ("found from where the chords change and new sound starts (there is no beat to follow)" if g.get("basis") == "harmony"
                else "followed from the beat of the recording")
        return what + (", and not sure: check them" if g["doubtful"] else ", and checked against the chords")
    if bi["made_new"]:
        return "followed from the recording"
    return "from your lead sheet"


def _has_real_sections(sheet):
    s = sheet.get("sections") or []
    return len(s) > 1 or (len(s) == 1 and s[0].get("id") != "song")


def _own_file(inp, pth):
    """A file of the person's (not one this run made in its scratch folder) that exists."""
    if not pth:
        return None
    q = Path(str(pth))
    if not q.is_file():
        return None
    q = q.resolve()
    if inp.work and (q == Path(inp.work) or Path(inp.work) in q.parents):
        return None
    return q


def _source_block(inp, sheet):
    """Where the song's audio is, for the tools that play a part over the song (hear, the click, feel): the mix when there is one
    (given, or found beside a project), and the stems by role (and by track name for the ones with no role of their own)."""
    old = sheet.get("source") or {}
    stems = {}
    for g in ("drums", "kick", "snare", "hat", "bass", "keys", "pad", "lead", "voice"):
        q = _own_file(inp, inp.files.get(g))
        if q is not None:
            stems[g] = str(q)
    have = set(stems.values())
    for t in inp.tracks:                                   # every other track that is one whole file: its role if free, else its name
        q = _own_file(inp, t.get("path"))
        if q is None or str(q) in have:
            continue
        key = t["role"] if t["role"] in ("drums", "bass", "keys", "pad", "voice") and t["role"] not in stems else t["name"]
        n = 2
        while key in stems:
            key, n = f"{t['name']} {n}", n + 1
        stems[key] = str(q)
        have.add(str(q))
    if "drums" in stems:                                   # a drum bounce and its own pieces: the pieces are inside the bounce (adding both doubles the kit)
        for g in ("kick", "snare", "hat"):
            stems.pop(g, None)
    mix = ""
    q = _own_file(inp, inp.mix) if inp.mix is not None else None
    if q is None:
        q = _own_file(inp, inp.beside_mix)
    if q is not None:
        mix = str(q)
    return {"kind": inp.kind, "path": inp.path or old.get("path", ""), "mix": mix, "stems": stems}


def _source_notes(inp, block):
    """Plain notes on what the sheet can say about where the song's audio is (a project's tracks are not always one file each)."""
    out = []
    if inp.kind not in ("als", "rpp", "ardour"):
        return out
    named = len(block["stems"])
    if not block["mix"]:
        out.append("no mix of the song was found beside the project, so the sheet names none" +
                   (f"; it names {named} stem file{'s' if named != 1 else ''} (the tools that play a part over the song add them up)"
                    if named else "; give the song's audio with --song FILE where a tool asks for it"))
    unnamed = [t["name"] for t in inp.tracks if not t.get("path") and t["name"] in inp.audio_names]
    if unnamed:
        out.append(f"{len(unnamed)} audio track{'s' if len(unnamed) != 1 else ''} ({', '.join(unnamed[:4])}{'...' if len(unnamed) > 4 else ''}) "
                   f"play more than one clip, or start after the song does, so there is no single file to name for "
                   f"{'them' if len(unnamed) != 1 else 'it'}: the stems the sheet names leave {'them' if len(unnamed) != 1 else 'it'} out")
    return out


# ================================================================ a song from nothing
def new_song(a, p):
    if not p["bpm"]:
        raise CreateError("--new needs the tempo: add --bpm 92")
    if not a.chords:
        raise CreateError("--new needs the chords: add --chords \"Am F C G\" (one chord per bar; | Am F | C | puts two in a bar)")
    meter = a.meter or "4/4"
    num, den = S._meter_pair(meter)
    key = p["key"]
    how_key = "you gave the key"
    if not key:
        key = CH._key_of_chart(a.chords, num * 4.0 / den)
        how_key = f"the key {key} was worked out from the chords you typed (say --key if it is wrong)"
    sheet = S.new_sheet(a.new, p["bpm"], meter, key, a.chords, a.form)
    sheet["feel"] = S.default_feel()
    for c in [c for b in sheet["bars"] for c in b["chords"]]:
        c.setdefault("source", "typed")
    sheet["questions"] = [_q("note", q) if isinstance(q, str) else q for q in sheet.get("questions", [])]
    sheet["leadsheet"] = {"made_by": "hypnomix leadsheet", "edits": [], "answers": [],
                          "how": [f"typed: {p['bpm']:g} BPM, {num}/{den}, {how_key}", "feel: the stated defaults (nothing was measured)"],
                          "notes": []}
    if sheet["questions"]:                       # a typed sheet with something open (more chords than the form holds) is not approved
        unapprove(sheet)
    else:
        approve(sheet)
    return sheet


# ================================================================ correcting
def content_hash(sheet):
    """A hash of what an approval covers: the bar lines, the chords, the keys and the sections."""
    core = {"bars": [[b["n"], round(b["t0"], 3), round(b["t1"], 3), b["beats"], b["key"]["tonic"], b["key"]["mode"], b["section"],
                      [[c["tw"], c["len_tw"], c["label"]] for c in b["chords"]]] for b in sheet["bars"]],
            "sections": [[s["id"], s["name"], s["bar0"], s["bar1"]] for s in sheet["sections"]], "time": sheet["time"], "meter": sheet["meter"]}
    return hashlib.sha256(json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]


def approve(sheet):
    sheet["approved"] = True
    sheet["approval"] = {"content_hash": content_hash(sheet)}
    return sheet


def unapprove(sheet):
    sheet["approved"] = False
    sheet.pop("approval", None)


def approval_state(sheet):
    """'approved', 'changed' (approved, then edited by hand) or 'draft'."""
    if not sheet.get("approved"):
        return "draft"
    ap = sheet.get("approval")
    if ap and ap.get("content_hash") and ap["content_hash"] != content_hash(sheet):
        return "changed"
    return "approved"


def _log(sheet, kind, text):
    sheet.setdefault("leadsheet", {"made_by": "hypnomix leadsheet", "how": [], "notes": [], "edits": [], "answers": []})
    sheet["leadsheet"].setdefault(kind, []).append(text)


_SET_KIND = re.compile(r"^\s*(key|section|role)\s+(.+?)\s*[:=]\s*(.+?)\s*$", re.I)


def apply_set(sheet, text):
    """One --set. Returns a plain sentence saying what changed."""
    m = _SET_KIND.match(str(text))
    n = len(sheet["bars"])
    if not m:
        bar0, bar1, beat, labels = CH.parse_set(text)
        if bar1 > n:
            raise CreateError(f"--set {text!r}: the song has {n} bar{'s' if n != 1 else ''}, so there is no bar {bar1}")
        for bn in range(bar0, bar1 + 1):
            CH.edit_bar(sheet, bn, beat, labels)
        return f"{bars_text(range(bar0, bar1 + 1))}: {' '.join(labels)}"
    what, subject, value = m.group(1).lower(), m.group(2), m.group(3)
    if what == "key":
        bar0, bar1 = parse_bar_range(subject, text)
        if bar1 > n:
            raise CreateError(f"--set {text!r}: the song has {n} bar{'s' if n != 1 else ''}, so there is no bar {bar1}")
        k = S.parse_key(value)
        for b in sheet["bars"][bar0 - 1:bar1]:
            b["key"] = {"tonic": k["tonic"], "mode": k["mode"], "conf": 1.0, "name": k["name"]}
        return f"{bars_text(range(bar0, bar1 + 1))}: key {k['name']}"
    if what == "section":
        bar0, bar1 = parse_bar_range(subject, text)
        if bar1 > n:
            raise CreateError(f"--set {text!r}: the song has {n} bar{'s' if n != 1 else ''}, so there is no bar {bar1}")
        mm = re.match(r"^([A-Za-z][A-Za-z \-]{0,23}?)\s*(?:@\s*([0-9.]+))?$", value)
        if not mm:
            raise CreateError(f"--set {text!r}: a section is named in words, like chorus or chorus@0.9 (with its energy, 0 to 1)")
        name = mm.group(1).strip().lower()
        en = None
        if mm.group(2):
            try:
                en = float(mm.group(2))
            except ValueError:
                raise CreateError(f"--set {text!r}: the energy must be a number from 0 to 1")
            if not 0.0 <= en <= 1.0:
                raise CreateError(f"--set {text!r}: the energy must be between 0 and 1")
        runs = []
        for nm, r0, r1, e, letter in sections_to_runs(sheet):
            if r1 < bar0 or r0 > bar1:
                runs.append((nm, r0, r1, e, letter))
                continue
            if r0 < bar0:
                runs.append((nm, r0, bar0 - 1, None, letter))
            if r1 > bar1:
                runs.append((nm, bar1 + 1, r1, None, letter))
        runs.append((name, bar0, bar1, en, ""))
        set_sections(sheet, sorted(runs, key=lambda r: r[1]))
        return f"{bars_text(range(bar0, bar1 + 1))}: section {name}" + (f" at energy {en:g}" if en is not None else "")
    # role
    track = subject.strip().strip("'\"")
    role = value.strip().lower()
    if role not in SHEET_ROLES:
        raise CreateError(f"--set {text!r}: '{role}' is not a role I know: one of {', '.join(SHEET_ROLES)}")
    return set_role(sheet, track, role, text)


def set_role(sheet, track, role, text=""):
    roles = sheet.setdefault("existing_roles", {})
    found = None
    for r, d in list(roles.items()):
        for t in d.get("tracks", []):
            if t.lower() == track.lower():
                found = (r, t)
    if found is None:
        raise CreateError(f"{text or track!r}: the sheet has no track called '{track}' (its tracks: " +
                          (", ".join(t for d in roles.values() for t in d.get("tracks", [])) or "none") + ")")
    r, t = found
    roles[r]["tracks"].remove(t)
    if not roles[r]["tracks"]:
        del roles[r]
    roles.setdefault(role, {"tracks": [], "midi_lo": None, "midi_hi": None})["tracks"].append(t)
    return f"track '{t}' is {role}"


def _chord_at(sheet, bar, beat):
    b = sheet["bars"][bar - 1]
    tw = (float(beat) - 1.0) * S.TW
    for c in b["chords"]:
        if c["tw"] - 1e-6 <= tw < c["tw"] + c["len_tw"] - 1e-6:
            return c
    return None


def _replace_chord(sheet, bar, beat, label, source="answered"):
    c = _chord_at(sheet, bar, beat)
    if c is None:
        raise CreateError(f"bar {bar} has no chord at beat {beat:g} to answer for")
    new = S.make_chord(c["tw"], c["len_tw"], label, 1.0, [])
    new["source"] = source
    b = sheet["bars"][bar - 1]
    b["chords"] = [new if x is c else x for x in b["chords"]]


def answer_question(sheet, q, answer):
    """Apply one answer to one question. Returns a plain sentence saying what changed."""
    ans = str(answer).strip()
    low = ans.lower()
    kind = q.get("kind", "note")
    ok = low in ("ok", "yes", "right", "keep", "fine", "y", "checked")
    if kind == "chord":
        label = None
        if ok:
            label = q["label"]
        elif low in ("alt", "other", "the other") and q.get("alt"):
            label = q["alt"]
        else:
            try:
                label = S.parse_chord(ans)["label"]
            except CreateError:
                raise CreateError(f"can't use {ans!r} as the answer to '{q['text']}': answer with a chord ({q['label']}"
                                  + (f" or {q['alt']}" if q.get("alt") else "") + "), or ok to keep " + q["label"])
        done = 0
        for bn in q["bars"]:
            c = _chord_at(sheet, bn, q.get("beat", 1.0))
            if c is not None and (c["label"] == q["label"] or not ok):
                _replace_chord(sheet, bn, q.get("beat", 1.0), label)
                done += 1
        return f"{bars_text(q['bars'])}: {label}"
    if kind == "key":
        if ok:
            name = (q.get("options") or [""])[0]
        else:
            try:
                name = S.parse_key(ans)["name"]
            except CreateError:
                raise CreateError(f"can't use {ans!r} as the answer to '{q['text']}': answer with a key like 'A minor', or ok to keep {(q.get('options') or [''])[0]}")
        k = S.parse_key(name)
        for bn in q["bars"]:
            sheet["bars"][bn - 1]["key"] = {"tonic": k["tonic"], "mode": k["mode"], "conf": 1.0, "name": k["name"]}
        return f"{bars_text(q['bars'])}: key {k['name']}"
    if kind == "role":
        if ok:
            return f"'{q['track']}' is left as other"
        if low not in SHEET_ROLES:
            raise CreateError(f"can't use {ans!r} for '{q['track']}': answer with a role ({', '.join(SHEET_ROLES)}), or ok")
        return set_role(sheet, q["track"], low)
    if ok:
        return "checked"
    if kind == "bars":
        raise CreateError("to move the bar lines read the song again with --bpm (and --meter if it is not in 4), or give a sheet whose bar "
                          "lines are right; answer ok when they are right")
    if kind == "sections":
        raise CreateError("to change the sections use --set \"section 13-20: chorus\"; answer ok when they are right")
    raise CreateError(f"answer ok when it is right: '{q['text']}'")


def prune_questions(sheet, sure):
    """Questions that a correction has settled leave the sheet: a chord question when every chord it asked about is now sure (yours are
    100 percent), a key question when every bar's key is now sure."""
    keep = []
    for q in normalise_questions(sheet):
        if q["kind"] == "chord":
            live = []
            for bn in q["bars"]:
                if bn > len(sheet["bars"]):
                    continue
                c = _chord_at(sheet, bn, q.get("beat", 1.0))
                if c is not None and c["label"] == q.get("label") and c.get("conf", 1.0) < sure:
                    live.append((bn, float(c.get("conf", 0.0))))
            if not live:
                continue
            if len(live) < len(q["bars"]):                   # some of the bars it asked about are settled: it now asks about the rest only
                q = dict(q)
                q["bars"] = [bn for bn, _ in live]
                q["conf"] = round(min(cf for _, cf in live), 3)
                q["text"] = _chord_question_text(q.get("label", ""), q.get("alt", ""), q.get("beat", 1.0), q["bars"], [cf for _, cf in live])
        elif q["kind"] == "key" and q["bars"]:
            if all(sheet["bars"][bn - 1]["key"].get("conf", 0.0) >= 0.6 for bn in q["bars"] if bn <= len(sheet["bars"])):
                continue
        keep.append(q)
    sheet["questions"] = keep


def apply_answers(sheet, answers, sure):
    """--answer N=WORDS, every N against the numbering of the sheet as given. Returns the sentences."""
    qs = normalise_questions(sheet)
    done, said = set(), []
    for item in answers:
        if "=" not in item:
            raise CreateError(f"--answer {item!r}: write it like --answer 3=Cmaj7 (the question's number, then your answer)")
        num, ans = item.split("=", 1)
        try:
            k = int(num.strip())
        except ValueError:
            raise CreateError(f"--answer {item!r}: the part before = must be the question's number")
        if not 1 <= k <= len(qs):
            raise CreateError(f"--answer {item!r}: there is no question {k}" + (f" (this sheet has {len(qs)})" if qs else " (this sheet has none)"))
        if k in done:
            raise CreateError(f"--answer: question {k} is answered twice")
        what = answer_question(sheet, qs[k - 1], ans)
        done.add(k)
        said.append(what)
        _log(sheet, "answers", {"question": qs[k - 1]["text"], "answer": ans.strip()})
    sheet["questions"] = [q for i, q in enumerate(qs, 1) if i not in done]
    return said


# ================================================================ the chart
def chart_text(sheet, cols=4, times=False):
    """The lead sheet as text, questions first."""
    lines = []
    qs = normalise_questions(sheet)
    if qs:
        lines.append("QUESTIONS (answer with --answer N=...; the number is this one)")
        for i, q in enumerate(qs, 1):
            lines.append(f"  {i}. {q['text']}")
            if q.get("options") and q["kind"] in ("chord", "key", "role"):
                lines.append("     answer: " + " | ".join(str(o) for o in q["options"][:8]) + ("  (or ok to keep)" if q["kind"] != "role" else "  (or ok)"))
        lines.append("")
    plain = dict(sheet)
    plain["questions"] = []
    base = S.chart(plain, cols, times).split("\n")
    notes_ = [l for l in base if l.startswith("note: ")]
    lines.append("\n".join(l for l in base if not l.startswith("note: ")))
    kinds = [b.get("grid", "16") for b in sheet["bars"]]
    runs, i = [], 0
    while i < len(kinds):
        j = i
        while j + 1 < len(kinds) and kinds[j + 1] == kinds[i]:
            j += 1
        runs.append((i + 1, j + 1, kinds[i]))
        i = j + 1
    if len(runs) == 1:
        lines.append(f"grid: {GRID_WORDS.get(runs[0][2], runs[0][2])} throughout")
    else:
        lines.append("grid: " + "; ".join(f"{bars_text(range(a, z + 1))} {GRID_WORDS.get(k, k)}" for a, z, k in runs[:6]))
    v = sheet.get("vocal") or {}
    g = S.gaps(sheet, 1.0)
    if v.get("known") and g:
        def at(beat):
            bar, inbar = S.bar_of(sheet, beat)
            bar, inbar = int(bar), round(float(inbar), 1)
            if bar <= len(sheet["bars"]) and inbar >= sheet["bars"][bar - 1]["beats"] - 1e-9:        # 4.96 beats into a bar is the next bar's start
                bar, inbar = bar + 1, 0.0
            return f"bar {bar} beat {inbar + 1:.1f}".replace(".0", "")
        lines.append("vocal rests: " + "; ".join(f"{at(x['beat0'])} to {at(x['beat1'])}" for x in g[:5]) + (" ..." if len(g) > 5 else ""))
    ex = sheet.get("existing_roles") or {}
    if ex:
        lines.append("the song has: " + "; ".join(f"{r} ({', '.join(d.get('tracks', [])[:3])})" for r, d in ex.items()))
    st = approval_state(sheet)
    if st == "changed":
        notes_.append("note: this sheet was approved and then changed by hand: approve it again with --approve")
    return "\n".join(lines + notes_)


def _feel_line(sheet):
    roles = (sheet.get("feel") or {}).get("roles", {})
    meas = {r: f for r, f in roles.items() if f.get("n", 0) > 0}
    if not meas:
        return ("feel: the stated defaults (every offset 0, 3 ms of white jitter, straight): nothing was measured"
                + ("" if any((sheet.get("hits") or {}).values()) else
                   " (to give it the kicks of a drum take: hypnomix feel TAKE.mid --sheet SHEET --out DIR)"))
    sw = FE.song_swing(sheet.get("feel"))
    return ("feel: measured for " + ", ".join(f"{r} ({f['n']})" for r, f in meas.items()) + "; "
            + (f"swing {sw:.0%}" if sw > 0.505 else "straight") + "; the rest at the stated defaults")


def summary_lines(sheet, info):
    n = len(sheet["bars"])
    tm = S.timemap(sheet)
    dur = sheet["bars"][-1]["t1"] - sheet["bars"][0]["t0"]
    lines = [f"{n} bars, {sheet['meter'][0]}/{sheet['meter'][1]}, {tm.describe()}, {_mmss(dur)} long"]
    for h in (sheet.get("leadsheet") or {}).get("how", [])[:2]:
        lines.append("  " + h)
    names = [b["key"]["name"] for b in sheet["bars"]]
    top = max(dict.fromkeys(names), key=names.count)
    lines.append(f"key {top}" + (f", moving through {len(set(names))} keys" if len(set(names)) > 1 else ""))
    have, none, total = S.chord_stats(sheet)
    low = sum(1 for b in sheet["bars"] if any(c.get("conf", 1.0) < 0.6 and c["root_pc"] is not None for c in b["chords"]))
    lines.append(f"{have} of {total} bars hold a chord" + (f"; {low} of them under 60% sure" if low else ""))
    lines.append("sections: " + ", ".join(f"{s['name']} {s['bar0']}-{s['bar1']} (energy {s['energy']:.2f})" for s in sheet["sections"]))
    lines.append(_feel_line(sheet))
    h = sheet.get("hits") or {}
    cnt = [f"{r} {len(v)}" for r, v in h.items() if v]
    fr = (sheet.get("feel") or {}).get("roles", {})
    fewer = [f"{r} {fr[r]['n']}" for r, v in h.items() if v and r in fr and 0 < fr[r].get("n", 0) < len(v)]
    lines.append("drum hits: " + (", ".join(cnt) if cnt else "none read")
                 + (f" (every hit found; the feel above counts only the ones that sit in a slot's cluster: {', '.join(fewer)})" if fewer else ""))
    v = sheet.get("vocal") or {}
    if v.get("known"):
        lines.append(f"vocal: {len(v.get('phrases', []))} phrases, {len(S.gaps(sheet, 1.0))} rests of a beat or more")
    else:
        lines.append("vocal: not read")
    return lines


# ================================================================ the click
def song_audio(sheet, song=None, sr=SAMPLE_RATE):
    """The song's audio (float32 stereo at `sr`) from --song, else from what the sheet says it was read from. None when it cannot be found."""
    src = sheet.get("source") or {}
    cands = []
    if song:
        cands.append(Path(song).expanduser())
    for key in ("mix", "path"):
        if src.get(key):
            cands.append(Path(src[key]).expanduser())
    for c in cands:
        if c.suffix.lower() in _AUDIO_EXT and c.is_file():
            y, _ = audio.load(c, sr=sr)
            return np.asarray(y, np.float32)
    for c in cands:
        if c.suffix.lower() in (".als", ".rpp", ".ardour") or c.is_dir():
            from hypnomix import project as PJ
            from hypnomix.project import model as PM
            try:
                proj = PJ.load(c)
                y = PM.mixdown(proj, sr, length=float(proj.end()))
                return np.asarray(y, np.float32)
            except (Exception, SystemExit):
                continue
    stems = [Path(x) for x in (src.get("stems") or {}).values() if Path(str(x)).is_file()]
    if stems:
        tot = None
        for s in stems:
            y, _ = audio.load(s, sr=sr)
            tot = np.asarray(y, np.float64) if tot is None else _pad_add(tot, np.asarray(y, np.float64))
        return tot.astype(np.float32)
    return None


def _pad_add(a, b):
    n = max(len(a), len(b))
    out = np.zeros((n, 2))
    out[:len(a)] += a
    out[:len(b)] += b
    return out


def chord_root_part(sheet):
    """A bass sketch of the lowest note of every chord (its bass note when it has one), one note per chord."""
    notes = []
    for b0, b1, c in S.chord_spans(sheet):
        if c["root_pc"] is None:
            continue
        pc = c["bass_pc"] if c.get("bass_pc") is not None else c["root_pc"]
        pitch = 36 + (int(pc) - 36) % 12
        notes.append(Note(b0, max(b1 - b0 - 0.05, 0.1), pitch, 96))
    return Part("Chord roots", "bass", notes, {"sketch": True})


def render_click(sheet, song, p, sr=SAMPLE_RATE):
    """(click audio alone, click over the song or None, info). The click is synth.click on every bar line; the chord roots are a bass
    sketch. Both end at or under -1 dBTP."""
    tm = S.timemap(sheet)
    n_bars = len(sheet["bars"])
    end_sec = float(sheet["bars"][-1]["t1"])
    length = end_sec                                  # exactly the song's bars (the click is the sheet's, not a tail)
    if song is not None:
        length = max(length, len(song) / float(sr))
    n = int(np.ceil(length * sr - 1e-6))              # never a sample short of the last bar
    clk = synth.click(tm, n_bars, sr, length_sec=length)
    roots = synth.render_part(chord_root_part(sheet), tm, sr, 1.0, length, tail_sec=0.0, guard=False)
    sketch = audio.fit(clk, n).astype(np.float64) * 1.0 + audio.fit(roots, n).astype(np.float64) * 0.5
    info = {"chords": len(chord_root_part(sheet).notes)}
    alone = audio.peak_guard(sketch * (10 ** (-3.0 / 20.0) / max(float(np.max(np.abs(sketch))), 1e-9)), GUARD_DB, sr).astype(np.float32)
    nf = min(int(0.012 * sr), len(alone))             # a short cosine fade at the end: the file ends cleanly on silence
    if nf > 1:
        alone[len(alone) - nf:] *= (0.5 + 0.5 * np.cos(np.linspace(0.0, np.pi, nf))).astype(np.float32)[:, None]
    info["alone_peak_db"] = round(audio.true_peak_db(alone, sr), 2)
    over = None
    if song is not None:
        s = audio.fit(audio.as_stereo(np.asarray(song, np.float64)), n)
        pk = float(np.max(np.abs(s)))
        if pk < 1e-6:
            info["song_silent"] = True
        else:
            k = pk * 10 ** (p["click_db"] / 20.0) / max(float(np.max(np.abs(sketch))), 1e-9)
            mixed = s + sketch * k
            if len(mixed) >= 2:
                fi = min(int(0.003 * sr), len(mixed) // 4)
                fo = min(int(0.008 * sr), len(mixed) // 4)
                if fi > 1 and float(np.max(np.abs(mixed[0]))) > 0.001:
                    mixed[:fi] *= (0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, fi)))[:, None]
                if fo > 1:
                    mixed[len(mixed) - fo:] *= (0.5 + 0.5 * np.cos(np.linspace(0.0, np.pi, fo)))[:, None]
            tp0 = audio.true_peak_db(mixed, sr)
            over = audio.peak_guard(mixed, GUARD_DB, sr).astype(np.float32)
            info["turned_down_db"] = round(max(0.0, tp0 - audio.true_peak_db(over, sr)), 2) if tp0 > GUARD_DB else 0.0
            info["over_peak_db"] = round(audio.true_peak_db(over, sr), 2)
    return alone, over, info


# ================================================================ the command
def build_parser():
    ap = O.parser("leadsheet", __doc__, PARAMS, PRESETS, takes=1)
    ap.add_argument("sources", nargs="*", metavar="SONG_OR_SHEET",
                    help="a recording (or the stems of one, or a folder of them), a Live set, a REAPER project, a HypnoMix Studio session, a MIDI "
                         "file, or a lead sheet (sheet.json) to show, correct, approve or click")
    ap.add_argument("--stems", metavar="DIR", default=None, help="a folder of stems that go with the mix")
    ap.add_argument("--mix", metavar="FILE", default=None, help="the full mix (when the song's files are stems)")
    ap.add_argument("--drums", metavar="FILE", default=None, help="a drum stem or a bounce of the drums (the best source of the feel)")
    ap.add_argument("--vocal", metavar="FILE", default=None, help="the lead vocal alone (where the singer sings and rests)")
    ap.add_argument("--name", metavar="TEXT", default=None, help="the song's name (default: the file's name)")
    ap.add_argument("--meter", metavar="N/D", default=None, help="the meter: 3/4, 6/8, 7/8... (--new: default 4/4; reading a recording: used to follow the beat, so a whole number "
                         "of quarter notes a bar). The tempo (--bpm) counts quarter notes in every meter: 120 BPM in 7/8 is a 1.75 s bar")
    ap.add_argument("--new", metavar="NAME", default=None, help="start a song from nothing, named NAME (needs --bpm and --chords)")
    ap.add_argument("--chords", metavar="CHART", default=None, help="--new: the chords, like 'Am F C G' (one per bar) or '| Am . F . | C | G7 |'")
    ap.add_argument("--form", metavar="FORM", default=None, help="--new: the sections, like 'intro 4, verse 8, chorus 8@0.9' (bars, then energy)")
    ap.add_argument("--show", action="store_true", help="print the chart and the questions of a sheet; write nothing")
    ap.add_argument("--cols", type=int, default=4, metavar="N", help="--show: bars per row of the chart (default 4)")
    ap.add_argument("--times", action="store_true", help="--show: the time of each row")
    ap.add_argument("--set", dest="sets", action="append", default=[], metavar="WHAT",
                    help="a correction: '5: Am', '6.3: F/C', '5-8: Am', 'key 9-16: C major', 'section 13-20: chorus', 'role Track 3: keys'")
    ap.add_argument("--answer", action="append", default=[], metavar="N=ANSWER", help="answer question N of the sheet (a chord, a key, a role, or ok)")
    ap.add_argument("--approve", action="store_true", help="mark the sheet approved: you have checked it")
    ap.add_argument("--click", action="store_true", help="make click.wav (bar lines and chord roots) and click-with-song.wav")
    ap.add_argument("--song", metavar="FILE", default=None, help="--click: the song's audio (default: found from the sheet)")
    ap.add_argument("--replace", action="store_true", help="with a sheet and a song: read everything again, even what the sheet already has")
    return ap


def _make_work():
    return tempfile.mkdtemp(prefix="hypnomix-leadsheet-")


def main(argv=None):
    a = build_parser().parse_intermixed_args(None if argv is None else [str(x) for x in argv])
    p = P.resolve(a, PARAMS, PRESETS)
    run = O.Run.from_args("leadsheet", a, p)
    if run.lock:
        raise CreateError("--lock does nothing for leadsheet: it reads or corrects one sheet, there are no bars to keep from an earlier take")
    if run.takes != 1:
        raise CreateError("--takes does nothing for leadsheet: it makes one sheet, so there is nothing to choose between")
    for w in p.clipped:
        run.warn(w)
    kinds = {"sheet": [], "audio": [], "set": [], "project": [], "midi": []}
    wanting_song = bool(a.stems or a.mix or a.drums or a.vocal)
    if a.sources:
        kinds = CH._classify(a.sources)
    if len(kinds["sheet"]) > 1:
        raise CreateError("give only one lead sheet")
    if kinds["sheet"] and a.sheet:
        raise CreateError("a lead sheet is given twice: once as a file and once with --sheet")
    sheet_path = kinds["sheet"][0] if kinds["sheet"] else (Path(a.sheet).expanduser() if a.sheet else None)
    has_song = any(kinds[k] for k in ("audio", "set", "project", "midi")) or wanting_song

    work = _make_work()
    try:
        info = {"notes": []}
        base = None
        if a.new:
            if has_song or sheet_path:
                raise CreateError("--new makes a song from nothing: give no recording or sheet with it")
            sheet = new_song(a, p)
            run.title(f"{sheet['name']} (made from what you typed)")
            mode = "new"
        elif has_song:
            if sheet_path is not None:
                base = S.load(sheet_path)
                run.use_sheet(base)
            for opt, val in (("--chords", a.chords), ("--form", a.form)):
                if val:
                    raise CreateError(f"{opt} belongs to --new: it starts a song from nothing")
            sheet, info = read_song(a, p, kinds, work, run.warn, base, a.replace)
            run.title(str(sheet.get("name", "Untitled")))
            mode = "read"
        elif sheet_path is not None:
            for opt, val in (("--chords", a.chords), ("--form", a.form)):
                if val:
                    raise CreateError(f"{opt} belongs to --new: it starts a song from nothing")
            sheet = S.load(sheet_path)
            run.use_sheet(sheet)
            sheet = copy.deepcopy(sheet)
            normalise_questions(sheet)
            run.title(str(sheet.get("name", "Untitled")))
            mode = "edit"
        else:
            raise CreateError("nothing to do: give a song to read, a sheet to show or correct, or --new NAME with --bpm and --chords")
        if mode != "edit" and a.song:
            run.warn("--song is for --click on a sheet; the song just read was used")

        said = []
        if a.sets or a.answer:
            for text in a.sets:
                said.append(apply_set(sheet, text))
                _log(sheet, "edits", text)
            if a.answer:
                said += apply_answers(sheet, a.answer, p["sure"])
            unapprove(sheet)
            set_sections(sheet, sections_to_runs(sheet))
            prune_questions(sheet, p["sure"])
            if any(re.match(r"^\s*section\s", s, re.I) for s in a.sets):
                sheet["questions"] = [q for q in sheet["questions"] if q.get("kind") != "sections"]
        if a.approve:
            approve(sheet)
            left = [q for q in normalise_questions(sheet)]
            if left:
                run.warn(f"{len(left)} question{'s' if len(left) != 1 else ''} are still on the sheet: approving says you looked and it is right "
                         f"as it is")
        bad = S.validate(sheet)
        if bad:
            raise CreateError("the lead sheet is not sound: " + "; ".join(bad[:3]))
        for n_ in info.get("notes", []):
            run.warn(n_)
        run.use_sheet(sheet)
        _report(run, a, p, sheet, info, mode, said)

        wrote_sheet = (mode in ("new", "read") or bool(a.sets or a.answer or a.approve)) and not a.show
        if wrote_sheet:
            n_q = len(sheet["questions"])
            run.write_json("sheet.json", sheet, bars=len(sheet["bars"]), questions=n_q, approved=bool(sheet.get("approved")))
            run.write_text("leadsheet.txt", chart_text(sheet, a.cols, a.times) + "\n", encoding="utf-8")
        click_info = None
        if a.click:
            song = song_audio(sheet, a.song or (str(a.mix) if a.mix else None))
            alone, over, click_info = render_click(sheet, song, p)
            run.write_wav("click.wav", alone, SAMPLE_RATE, bits=24, true_peak_db=click_info["alone_peak_db"], what="click and chord roots")
            if over is not None:
                run.write_wav("click-with-song.wav", over, SAMPLE_RATE, bits=24, true_peak_db=click_info["over_peak_db"],
                              what="the song with the click and chord roots")
            run.say("")
            if click_info["chords"]:
                run.say(f"Click: a click on every beat (higher on the {len(sheet['bars'])} bar lines) and a bass sketch of {click_info['chords']} chord "
                        f"roots, {SKETCH_LABEL}.")
            else:
                run.say(f"Click: a click on every beat (higher on the {len(sheet['bars'])} bar lines). This sheet has no chords, so no chord roots "
                        f"were drawn: only the bar lines can be checked.")
            if over is not None:
                run.say(f"click-with-song.wav is the song at its own level with the click {abs(p['click_db']):.0f} dB under its peak"
                        + (f" (the whole file was turned down {click_info['turned_down_db']:.1f} dB to stay under -1 dBTP)"
                           if click_info.get("turned_down_db", 0) > 0.05 else "") + ": listen for bar 1 landing where you hear the bar start, then for each chord's low note "
                        "in the right bar.")
            else:
                run.say("The song's audio was not found (give --song FILE), so only the click and the chord sketch were made.")
        extra = {"bars": len(sheet["bars"]), "approved": bool(sheet.get("approved")), "approval": approval_state(sheet), "mode": mode,
                 "questions": [q for q in sheet.get("questions", [])], "changes": said, "click": click_info,
                 "sections": sheet["sections"]}
        if run.json:
            extra["sheet"] = sheet
        return run.finish(extra)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _report(run, a, p, sheet, info, mode, said):
    say = run.say
    if mode == "read":
        bi = info.get("bi") or {}
        g = bi.get("grid")
        if g and g["doubtful"]:
            say("CHECK THE BAR LINES FIRST: " + g["why"] + ".")
            say("  The chords are only as good as the bars they sit in: play the click (--click) against the song, or give --bpm.")
            say("")
        for l in summary_lines(sheet, info):
            say(l)
    elif mode == "new":
        for l in summary_lines(sheet, info):
            say(l)
        if sheet.get("approved"):
            say("What you typed is taken as right, so the sheet is approved. Its feel is the stated defaults: a song from nothing has nothing to measure.")
        else:
            n_q = len(sheet.get("questions") or [])
            say(f"What you typed is taken as right, but {n_q} question{'s are' if n_q != 1 else ' is'} open, so the sheet is NOT approved: answer "
                f"{'them' if n_q != 1 else 'it'} (--answer 1=ok) and add --approve. Its feel is the stated defaults: a song from nothing has nothing to measure.")
    else:
        if said:
            say("Changed: " + "; ".join(said))
        if a.approve:
            if not S.chord_stats(sheet)[0]:
                say("Approved, but this sheet has no chords, so there were no chords to check: what you approved is its bar lines, keys and sections. "
                    "The Workshop tools that need chords will still stop at it.")
            else:
                say("Approved: you have checked every chord, key and section.")
        elif a.sets or a.answer:
            say("The corrected sheet is NOT approved yet: add --approve when you have checked it.")
    say("")
    for l in chart_text(sheet, a.cols, a.times).splitlines():
        say(l)
    if mode == "read" and sheet.get("approved"):
        say("")
        say("This sheet is approved: the chords, keys, sections and bar lines are the ones you checked or typed. What was read from audio was")
        say("checked against synthetic songs with known chords, sections, feel and rests, not against real recordings, and nothing was judged by ear.")
    elif mode == "read":
        say("")
        say("This is a first draft. It was checked against synthetic songs with known chords, sections, feel and rests, not against real")
        say("recordings, and nothing was judged by ear. Play the click over the song (--click), read the chart with the music, answer the")
        say("questions, correct what is wrong (--set, --answer), then approve it (--approve).")
    if not sheet.get("approved"):
        say("The lead sheet is NOT approved: other Workshop tools stop at chords it was unsure of until you approve it (--approve).")


if __name__ == "__main__":
    main()
