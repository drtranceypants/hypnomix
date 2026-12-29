"""land: put a part you kept where you work, as NEW files and new switched-off tracks. Never in place.

THE ONE PLACE LAND WRITES OUTSIDE --out: when the song is a REAPER project or a Live set, the new session is written BESIDE the
original (so the project's own file references keep working, the way "fix" does it), never over anything: a name that exists
gets the next free number ("<name> (hypnomix land) 2.rpp"). Everything else goes in DIR/land-<n>/. The report, before anything
is written and after, names the exact path of that session and says it is beside the original.

  hypnomix land TAKE... [--sheet sheet.json] [--song SET.als|PROJECT.rpp|SESSION] [--take 2,3] [--out DIR]
                        [--to auto|files|reaper|live] [--role NAME,NAME] [--at-bar N] [--sketch] [--json]

TAKE is what a Workshop tool wrote: a MIDI file, an audio file, or the folder of one run of a tool (the one that holds
manifest.json, or the folder above it: then the newest run of that tool is used). From a run folder it lands the takes
you marked kept, else take 1; --take 2,3 (or --take all) names others. Give several TAKE arguments to land several parts
at once. Which file of a take is the part is the rule "hear" uses too (hypnomix.create.takefiles): for a stack it is the
summed file, never one voice. The song is --song (a Live set, a REAPER project, a HypnoDAW session, or a folder or audio
file), or the one the lead sheet names (a lead sheet read from a MIDI file names no song). The lead sheet (--sheet) gives
the song's bar lines and tempo, so a part lands on the song's own bars even when the tempo moves; it is used for its bars
and tempo only, never its chords, so an unapproved sheet is accepted with one note.

WHAT IT MAKES (with --out DIR; DIR/land-<n>/ never holds anything that was there before)
  files        always. Every MIDI and audio file you landed, copied and named for a DAW's import with the bar it belongs at in
               its name, each with a .prov.json that carries the notes of the tool that made it, plus import-notes.txt: one plain
               page saying where each file belongs and how to bring it in (HypnoDAW and every other DAW get this and nothing else).
  REAPER       when the song is a .rpp: a NEW project "<name> (hypnomix land).rpp" BESIDE the original, with one new switched-off
               (muted) track per part, named "<role> (hypnomix)". A MIDI part is a MIDI item at its bar, the notes written into
               REAPER's own MIDI source (960 ticks per quarter note, timed in quarter notes, so they follow the project's tempo
               map); an audio part is an audio item at its bar, its file copied into "hypnomix parts" beside the new project. The
               tempo, and every line that was in the project, are left exactly as they were: with the new tracks taken out the file is
               the original, byte for byte, and land checks that. The new project is read back through hypnomix's own project
               reader before the report says it is sound. The tracks have no instrument on them: put one on the MIDI tracks.
               A MIDI item is whole bars of the part (it starts on the bar line of its first note and ends on the bar line after
               its last) and never runs past the end of the lead sheet's last bar; a downbeat played a hair early is in its own
               bar. land warns when the project's time signature or tempo is not the lead sheet's (REAPER's bar numbers would not
               match the sheet's; the parts keep the sheet's seconds) and reads an x/8 project's bars as num*4/den quarter notes.
  from nothing when there is NO song at all (no --song, and the lead sheet names none) but there is a lead sheet: a NEW REAPER
               project "<song name>.rpp" in DIR/land-<n>/ itself, built from the sheet alone: its tempo (and tempo map), its time
               signature, a marker at the start of every section, and one ordinary (not muted) track per part with its MIDI item
               or audio item at the right bar (the audio is the copy in the same folder). Its bar lines come out within about a
               millisecond of the sheet's, and land says how far. It is written with the same writer as the sessions above, read
               back through hypnomix's project reader and checked to round-trip byte for byte. --to files writes no project. A
               sheet whose bar 1 is not at 0 s in the recording it was read from gets bar 1 at 0 s here (a project has no lead-in),
               and the report says so. THE PROJECT HAS NOT BEEN OPENED IN REAPER (its MIDI items use the format read back in REAPER;
               the tempo envelope and the markers are new, and only REAPER can say they open as written).
  Live         when the song is a .als: a NEW set "<name> (hypnomix land).als" beside the original. A part's audio goes on a new
               switched-off audio track (a plain track: no plug-ins, no sends), its file copied into the set's Samples/Imported
               folder. A MIDI part goes on a new switched-off CLONE of a MIDI track the set already has, with a new MIDI clip
               holding the notes, when the set has a MIDI track with a clip to copy; a set with none gets the .mid file and one
               sentence about dragging it in. The set is checked with hypnomix check (the same check "hypnomix check" runs) and
               refused when a newer Live saved it (--force-live-version lets it through). To run the check yourself later, run
               "hypnomix check NEW.als" on its own: do NOT add --against ORIGINAL.als, which expects the original's tracks and
               reports the new tracks as errors (land's own check names them as added, so it does not).
               THE LIVE PATH HAS NOT BEEN OPENED IN LIVE: it is built the way the other tools that write a set build one,
               and structure-checked, but only Live can say it opens. Keep the original until it has.
  not placed   a part a session cannot take is never dropped quietly: the report (before writing and after) lists each one,
               which file holds it, why, and what to do (a Live set with no MIDI track cannot take MIDI parts: their .mid
               files are in DIR/land-<n>/; make a MIDI track and drag each onto it at the start of the song). The voices of one
               .mid file (a stack's, say) are ONE line there ("choir voice 1-4 (one file, 4 voices)"): drag the file once.

WHERE A PART GOES. MIDI notes are in the song's beats, so they land on the same bars they were made on. An audio part is taken to
start where the song's audio starts (second 0), the way the Workshop tools write it; chop and granulate with --bars, and a stack with
--at-sec, write from where you asked, and land follows what that run's manifest says. --at-bar N says the audio's first sample
belongs at bar N (a bar past the end of the song is refused; with MIDI parts only it does nothing, and the report says so). The
report prints where every part goes (bars and seconds) before anything is written. An audio file whose loudest sample is under
-90 dBFS is landed as it is, with a note that it is silent. An audio file that runs past the end of the song's last bar (a tail, or
a file made for a longer song) is landed whole and the report says by how much; MIDI is cut at the end of the last bar. A REAPER
project's tempo points always count, whatever the tempo envelope's own on/off line says (read back from REAPER 7.86: it plays the
points either way).

Report first. With no --out it prints exactly what it would write, with the part-by-part table, and writes nothing. --out DIR writes
NEW files only: a file that exists is never replaced (a session or audio copy that would clash gets the next free name), and nothing
is ever written over the song. land takes no --seed: nothing in it is random, the same input gives the same bytes. It uses no
AI model.

Checked by measurement only: that the new project re-reads with the same tracks, the same items and the same notes (count, first and
last position, pitch), that its original lines are untouched, and (Live) that the structure check passes. Nothing was judged by ear.
"""
import contextlib
import io
import json
import math
import re
import shutil
import stat
from pathlib import Path

from hypnomix.create import CreateError, notes as N, out as O, params as P, sheet as S, smf, takefiles as T
from hypnomix.create.timemap import TimeMap

PARAMS = {
    "to": P.Param("auto", kind="choice", choices=("auto", "files", "reaper", "live", "ardour", "hypnodaw"),
                  help="where to put the parts: auto = files, plus the song's own DAW when the song is a REAPER project, Live set, or HypnoDAW session"),
    "take": P.Param("", kind="str", help="which takes of a tool's run folder: 2 or 2,3 or all (empty: the takes marked kept, else take 1)"),
    "role": P.Param("", kind="str", help="what to call the parts, in order, separated by commas (track name: '<role> (hypnomix)'); "
                                         "empty: the name the part came with"),
    "at_bar": P.Param(0, 0, 9999, 1, "int",
                      help="for audio parts: the bar where a file's first sample belongs (0 = where the song's audio starts, or "
                           "where the tool that made it says)"),
    "sketch": P.Param(False, kind="bool",
                      help="also land a rendered sketch of a part (a file named ...sketch...) as audio, next to its MIDI"),
}
PRESETS = {
    "files": {"to": "files", "_desc": "only the files and the import notes: no session is written"},
}

MIDI_EXT = (".mid", ".midi")
AUDIO_EXT = (".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".ogg")
SOURCE_KIND = {".wav": "WAVE", ".wave": "WAVE", ".aif": "WAVE", ".aiff": "WAVE", ".flac": "FLAC", ".mp3": "MP3", ".ogg": "VORBIS"}
TAG = "(hypnomix)"
SESSION_TAG = "(hypnomix land)"
PARTS_FOLDER = "hypnomix parts"
GRID_WARN_MS = 20.0
SILENT_DB = -90.0                           # an audio part whose loudest sample is under this is called silent
FROM_TOOLS = ("chop", "granulate")          # tools whose --bars make the audio start at the first of those bars


# ================================================================ small helpers
def _safe(text):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(text)).strip(" .-_")
    if not s or s in (".", ".."):
        return "part"
    return s


def _stem_role(stem):
    s = re.sub(r"[-_ ]*take[-_ ]*\d+", "", stem, flags=re.I)
    s = re.sub(r"\bsketch\b", "", s, flags=re.I)
    return re.sub(r"[-_ ]+", " ", s).strip(" -_")


def _kind_of(path):
    ext = Path(path).suffix.lower()
    if ext in MIDI_EXT:
        return "mid"
    if ext in AUDIO_EXT:
        return "wav"
    try:
        with open(path, "rb") as fh:
            return "mid" if fh.read(4) == b"MThd" else "wav"
    except OSError:
        return "wav"


def _json_file(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _ranges(nums):
    return O._ranges(nums)


class Piece:
    """One thing to land: a MIDI part (kind "mid", one Part of a file) or an audio file (kind "wav")."""

    def __init__(self, kind, path, part=None, take=None, tool="", params=None, prov=None, sketch=False, how=""):
        self.kind, self.path, self.part, self.take, self.tool = kind, Path(path), part, take, tool
        self.params = params if isinstance(params, dict) else {}
        self.prov, self.sketch, self.how = prov, bool(sketch), how
        self.role = ""
        self.track = ""
        # filled by plan()
        self.bar0 = self.bar1 = None
        self.sec0 = self.sec1 = None
        self.n_notes = 0
        self.seconds = 0.0
        self.sr = 0
        self.frames = 0
        self.at_bar = 0
        self.at_note = ""
        self.copy_name = ""
        self.placed = {}

    def key(self):
        return (str(self.path.resolve()), self.part.name if self.part is not None else "", self.kind)


# ================================================================ finding what to land
def _is_sketch(name):
    return "sketch" in str(name).lower()


def _run_command(folder, man):
    c = man.get("command") if isinstance(man, dict) else None
    return str(c) if c else re.sub(r"-\d+$", "", folder.name)


def _run_folder(p):
    """The folder holding a tool's manifest.json: p itself, or the newest run of the one tool below p."""
    man = O.load_manifest(p)
    if man is not None:
        if _run_command(p, man) in ("hear", "land"):
            raise CreateError(f"{p.name} was written by {_run_command(p, man)}, not by a tool that makes parts: give the folder of the "
                              f"tool's own run")
        return p
    runs = {}
    own = 0
    for d in sorted(p.iterdir()):
        m = re.match(r"^(.+)-(\d+)$", d.name)
        if d.is_dir() and m and (d / "manifest.json").is_file():
            cmd = _run_command(d, O.load_manifest(d))
            if cmd in ("hear", "land"):
                own += 1
                continue
            if cmd not in runs or int(m.group(2)) > runs[cmd][0]:
                runs[cmd] = (int(m.group(2)), d)
    if len(runs) > 1:
        names = ", ".join(runs[c][1].name for c in sorted(runs))
        raise CreateError(f"{p.name} holds runs of more than one tool ({names}): give the one run folder you mean")
    if runs:
        return list(runs.values())[0][1]
    if own and not any(x.suffix.lower() in MIDI_EXT + AUDIO_EXT for x in p.iterdir() if x.is_file()):
        raise CreateError(f"{p.name} holds only hear's and land's own runs, not parts: give the folder of a tool that makes them")
    return p


def _take_list(text):
    t = str(text or "").strip().lower()
    if not t:
        return None
    if t == "all":
        return "all"
    out = []
    for x in re.split(r"[,\s]+", t):
        if not x:
            continue
        if not x.isdigit() or int(x) < 1:
            raise CreateError(f"--take {text!r}: write take numbers like 2 or 2,3, or all")
        out.append(int(x))
    return out


def _midi_pieces(path, take, tool, params, how, notes):
    parts, _tm, _meter = smf.read_smf(path)
    parts = [p for p in parts if p.notes]
    if not parts:
        raise CreateError(f"{Path(path).name} holds no notes")
    prov = _json_file(Path(path).with_name(Path(path).name + ".prov.json"))
    return [Piece("mid", path, part=p, take=take, tool=tool, params=params, prov=prov, how=how) for p in parts]


def _audio_piece(path, take, tool, params, how, sketch=None):
    prov = _json_file(Path(path).with_name(Path(path).name + ".prov.json"))
    return Piece("wav", path, take=take, tool=tool, params=params, prov=prov,
                 sketch=_is_sketch(Path(path).name) if sketch is None else sketch, how=how)


def _from_entries(folder, entries, take, tool, params, values, notes, label):
    """The pieces of one take (or of a run's loose files): MIDI parts, rendered audio, and a sketch only when nothing else is."""
    tf = T.choose(folder, [e for e in entries if e.get("kind") in ("mid", "wav")])        # which file is the take: one rule, shared with hear
    mids, real, sk = tf.mids, tf.audio, tf.sketches
    skipped_ir = [n for n, why in tf.left_out if why.startswith("an impulse")]
    voiced = [n for n, why in tf.left_out if why.startswith("a single voice")]
    if skipped_ir:
        notes.append(f"{label}: {len(skipped_ir)} impulse response file{'s' if len(skipped_ir) != 1 else ''} left out (not a part)")
    if voiced:
        notes.append(f"{label}: {len(voiced)} single-voice file{'s' if len(voiced) != 1 else ''} left out because the summed file is "
                     f"landed (the voices are not landed)")
    out = []
    for e in mids:
        out += _midi_pieces(folder / e["name"], take, tool, params, "midi file of the take", notes)
    for e in real:
        out.append(_audio_piece(folder / e["name"], take, tool, params, "rendered audio of the take", sketch=False))
    if sk and (values["sketch"] or not (mids or real)):
        for e in sk:
            out.append(_audio_piece(folder / e["name"], take, tool, params, "a sketch, not your instrument", sketch=True))
            if not (mids or real) and not values["sketch"]:
                notes.append(f"{label}: only a sketch file was written, so the sketch is landed (it is labelled as one)")
    elif sk:
        notes.append(f"{label}: the sketch audio is not landed (its MIDI is); --sketch lands it too")
    return out


def _from_folder(p, values, notes):
    f = _run_folder(p)
    man = O.load_manifest(f)
    if man is None:
        found = sorted(x for x in f.iterdir() if x.is_file() and x.suffix.lower() in MIDI_EXT + AUDIO_EXT)
        if not found:
            raise CreateError(f"found nothing to land in {f.name}: give a MIDI or audio file, or the folder a Workshop tool wrote with --out")
        notes.append(f"{f.name} has no manifest.json: every MIDI and audio file in it was taken as a part")
        out = []
        for x in found:
            out += _from_file(x, notes, values)
        return out
    tool = _run_command(f, man)
    params = man.get("params") or {}
    takes = man.get("takes") or []
    want = _take_list(values["take"])
    out = []
    if takes:
        nums = [int(t.get("n", 0)) for t in takes]
        if want == "all":
            sel = takes
        elif want:
            bad = [n for n in want if n not in nums]
            if bad:
                raise CreateError(f"{f.name} has no take {bad[0]} (it has {_ranges(nums)})")
            sel = [t for t in takes if int(t.get("n", 0)) in want]
        else:
            kept = [t for t in takes if t.get("kept")]
            if kept:
                sel = kept
            else:
                sel = takes[:1]
                if len(takes) > 1:
                    notes.append(f"{f.name}: no take is marked kept, so take {sel[0].get('n')} is landed (--take 2 or --take all picks others)")
        for t in sel:
            n = int(t.get("n", 0))
            out += _from_entries(f, t.get("files", []), n, tool, params, values, notes, f"{tool} take {n}")
    else:
        if want:
            notes.append(f"{f.name} has no takes: --take does nothing here")
        out += _from_entries(f, man.get("files", []), None, tool, params, values, notes, f"{tool} files")
    if not out:
        raise CreateError(f"found nothing to land in {f.name}: its takes hold no MIDI or audio file")
    return out


def _from_file(p, notes, values):
    if _kind_of(p) == "mid":
        take, tool, params = _sibling(p)
        return _midi_pieces(p, take, tool, params, "a file you gave", notes)
    take, tool, params = _sibling(p)
    return [_audio_piece(p, take, tool, params, "a file you gave")]


def _sibling(p):
    """(take, tool, params) of a file that sits in a Workshop run folder, else (None, "", {})."""
    man = O.load_manifest(p.parent)
    if not isinstance(man, dict):
        return None, "", {}
    tool = _run_command(p.parent, man)
    for t in man.get("takes") or []:
        if any(x.get("name") == p.name for x in t.get("files", [])):
            return int(t.get("n", 0)), tool, man.get("params") or {}
    return None, tool, man.get("params") or {}


def collect(inputs, values, notes):
    pieces, seen = [], set()
    for raw in inputs:
        p = Path(raw).expanduser()
        if p.is_dir():
            got = _from_folder(p, values, notes)
        elif p.is_file():
            got = _from_file(p, notes, values)
        else:
            raise CreateError(f"can't find '{p.name or raw}': give a MIDI or audio file, or the folder a Workshop tool wrote with --out")
        for x in got:
            if x.key() not in seen:
                seen.add(x.key())
                pieces.append(x)
    if not pieces:
        raise CreateError("found nothing to land: give a MIDI or audio file, or the folder a Workshop tool wrote with --out")
    return pieces


# ================================================================ names
def name_pieces(pieces, values, taken):
    """Role words and track names: the part's own name, or --role; unique among themselves and the song's tracks."""
    roles = [x.strip() for x in str(values["role"] or "").split(",")]
    if roles != [""] and len(roles) > len(pieces):
        raise CreateError(f"--role names {len(roles)} parts but only {len(pieces)} were found")
    for i, x in enumerate(pieces):
        given = roles[i] if i < len(roles) else ""
        if given:
            x.role = _safe(given)
            continue
        if x.kind == "mid":
            nm = _stem_role(x.part.name or "")
            nm = nm or (x.part.role if x.part.role not in ("", None) else "") or x.tool or _stem_role(x.path.stem)
        else:
            nm = _stem_role(x.path.stem) or x.tool
            if nm.lower() in ("take", "chop", "") and x.tool:
                nm = x.tool
        x.role = _safe(nm).lower()
    for x in pieces:                                   # audio that came with a part's notes (one take) is that part
        if x.kind == "wav" and not (pieces.index(x) < len(roles) and roles[pieces.index(x)]):
            mates = {m.role for m in pieces if m.kind == "mid" and m.tool == x.tool and m.take == x.take and m.take is not None
                     and m.path.parent == x.path.parent}
            if len(mates) == 1 and not _stem_role(x.path.stem):
                x.role = mates.pop()
    groups = {}
    for x in pieces:
        groups.setdefault(x.role, []).append(x)
    for role, g in groups.items():
        kinds = {x.kind for x in g}
        for x in g:
            label = role
            if len(kinds) > 1 and x.kind == "mid" and len({y.take for y in g}) == 1:
                label = f"{role} notes"                   # a take with audio and notes: two tracks, told apart
            elif len(g) > 1 and x.take is not None and len({y.take for y in g}) > 1:
                label = f"{role} take {x.take}"
            x.track = f"{label} {TAG}"
    used = {t.lower() for t in taken}
    for x in pieces:
        n, k = x.track, 2
        while n.lower() in used:
            n = x.track.replace(f" {TAG}", f" {k} {TAG}")
            k += 1
        used.add(n.lower())
        x.track = n


def _bar_text(a, b):
    return f"bar {a}" if a == b else f"bars {a}-{b}"


# ================================================================ where a part goes
def _bars_hint(params):
    b = str((params or {}).get("bars") or "").strip()
    m = re.match(r"^(\d+)", b)
    return int(m.group(1)) if m else 0


def _peak_db(path):
    """The sample peak of an audio file in dBFS (-inf for silence), read in blocks."""
    import soundfile as sf
    top = 0.0
    with sf.SoundFile(str(path)) as fh:
        for blk in fh.blocks(blocksize=1 << 18, dtype="float32", always_2d=True):
            if blk.size:
                top = max(top, float(abs(blk).max()))
    return 20.0 * math.log10(top) if top > 0 else float("-inf")


def grid_of(tm, sheet=None):
    """The bar grid the foundation's note rules (notes.bar_of, notes.last_bar) work on: the lead sheet's own bars, else the
    tempo map's."""
    if sheet is not None and sheet.get("bars"):
        return S.grid(sheet)
    return N.BarGrid(tm.beats_per_bar, n_bars=getattr(tm, "n_bars", None) or 4096).follow_tempo(tm)


def plan(pieces, tm, values, sheet, notes):
    """Fill in where each piece sits: its bars and seconds. `tm` may be None (then only the files can be made)."""
    import soundfile as sf
    n_song = getattr(tm, "n_bars", None) if tm is not None else None
    bars_in_song = n_song or 10 ** 6
    if values["at_bar"]:
        if not any(x.kind == "wav" for x in pieces):
            notes.append(f"--at-bar {values['at_bar']} was not used: only MIDI parts were given, and a MIDI part's notes sit at their own bars "
                         f"(--at-bar places audio)")
        elif n_song and int(values["at_bar"]) > n_song:
            raise CreateError(f"--at-bar {values['at_bar']}: bar {values['at_bar']} is past the end of the song, which has {n_song} bars")
    for x in pieces:
        if x.kind == "mid":
            x.n_notes = len(x.part.notes)
            if tm is None:
                continue
            # which bar a note belongs to is the foundation's rule (notes.bar_of / last_bar): a downbeat played a hair early is in
            # its own bar, and a note-off a few milliseconds past a bar line does not open another bar. The part is whole bars.
            grid = grid_of(tm, sheet)
            x.bar0 = max(1, min(N.bar_of(n, grid) for n in x.part.notes))
            x.bar1 = max(x.bar0, N.last_bar(x.part.notes, grid))
            if x.bar0 > bars_in_song:
                raise CreateError(f"{x.path.name}: its first note is in bar {x.bar0}, past the end of the song, which has "
                                  f"{bars_in_song} bars")
            if x.bar1 > bars_in_song:                       # a part never runs past the end of the song's last bar
                cut = sum(1 for n in x.part.notes if N.bar_of(n, grid) > bars_in_song)
                notes.append(f"'{x.path.name}' runs past the end of the song (bar {x.bar1}, the song has {bars_in_song} bars): it is "
                             f"cut at the end of bar {bars_in_song}"
                             + (f" ({cut} note{'s' if cut != 1 else ''} after it {'are' if cut != 1 else 'is'} left out of the session)"
                                if cut else ""))
                x.bar1 = bars_in_song
            x.sec0 = float(tm.sec(tm.bar_beat(x.bar0)))
            x.sec1 = float(tm.sec(tm.bar_beat(x.bar1 + 1)))
            lead = [x.sec0 - float(tm.sec(n.start_beat)) for n in x.part.notes if n.start_beat < tm.bar_beat(x.bar0) - 1e-9]
            if lead:                                        # an item cannot hold a note before its own start
                notes.append(f"'{x.path.name}': {len(lead)} note{'s were' if len(lead) != 1 else ' was'} played up to "
                             f"{max(lead) * 1000:.0f} ms before bar {x.bar0}'s line; a MIDI item cannot hold a note before its start, so "
                             f"{'they start' if len(lead) != 1 else 'it starts'} on the bar line")
        else:
            try:
                info = sf.info(str(x.path))
            except Exception as e:
                raise CreateError(f"can't read {x.path.name} as audio: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
            x.sr, x.frames, x.seconds = int(info.samplerate), int(info.frames), info.frames / float(info.samplerate)
            x.at_bar, x.at_note = 0, "from the start of the song's audio"
            peak = _peak_db(x.path)
            if peak < SILENT_DB:
                notes.append(f"{x.path.name} is silent (its loudest sample is "
                             + ("zero" if peak == float("-inf") else f"{peak:.0f} dBFS") + "): it is landed as it is, so check the take it came from")
            if values["at_bar"]:
                x.at_bar, x.at_note = int(values["at_bar"]), "from --at-bar"
            elif x.tool in FROM_TOOLS and _bars_hint(x.params) and not x.sketch:
                x.at_bar, x.at_note = _bars_hint(x.params), f"from the --bars of that {x.tool} run"
            elif x.tool == "stack" and float(x.params.get("at_sec") or 0.0) > 0:
                x.sec0 = float(x.params["at_sec"])
                x.at_note = "from the --at-sec of that stack run"
            if x.at_bar and n_song and x.at_bar > n_song:
                raise CreateError(f"{x.path.name}: bar {x.at_bar} ({x.at_note}) is past the end of the song, which has {n_song} bars")
            if x.at_bar:
                if tm is None:
                    raise CreateError("an audio part at a bar needs the song's bars: give --sheet or --song")
                x.sec0 = float(tm.sec(tm.bar_beat(x.at_bar)))
            elif x.sec0 is None:
                x.sec0 = 0.0
            x.sec1 = x.sec0 + x.seconds
            if tm is not None:
                x.bar0 = max(1, int(tm.bar_of(max(float(tm.beat(x.sec0)), 0.0) + 1e-9)[0]))
                x.bar1 = max(x.bar0, int(tm.bar_of(max(float(tm.beat(x.sec1)) - 1e-6, 0.0))[0]))
                if n_song:
                    end_sec = float(tm.sec(tm.bar_beat(n_song + 1)))
                    if x.sec1 > end_sec + 0.05:
                        notes.append(f"{x.path.name} runs {x.sec1 - end_sec:.2f} s past the end of the song's last bar from where it "
                                     f"starts (a tail, or a file made for a longer song): the audio is landed whole, not cut")


def file_names(pieces):
    """The names the copies get in the files folder: what it is, which take, and the bar it belongs at."""
    used = set()
    done = {}
    for x in pieces:
        k = str(x.path.resolve())
        if k in done and x.kind == "mid":                  # one MIDI file with several parts: copied once
            x.copy_name = done[k]
            continue
        role = x.role if x.kind == "wav" or sum(1 for y in pieces if y.path == x.path) == 1 else _stem_role(x.path.stem) or x.tool
        take = f" take {x.take}" if x.take is not None else ""
        if x.kind == "mid":
            where = f" bars {x.bar0}-{x.bar1}" if x.bar0 is not None and x.bar1 != x.bar0 else (f" bar {x.bar0}" if x.bar0 else "")
        else:
            where = f" from bar {x.at_bar}" if x.at_bar else (f" from {x.sec0:g} s" if x.sec0 else " from the start")
        sk = " (sketch)" if x.sketch else ""
        base = _safe(f"{role}{take}{where}{sk}")
        ext = x.path.suffix.lower() or (".mid" if x.kind == "mid" else ".wav")
        n, k2 = base + ext, 2
        while n.lower() in used:
            n = f"{base} {k2}{ext}"
            k2 += 1
        used.add(n.lower())
        x.copy_name = n
        done[k] = n


# ================================================================ the run object
class _LandRun(O.Run):
    """The standard Run with two additions: provenance carries the notes of the tool that made each part, and a session or
    audio copy that belongs BESIDE the song (not in the run folder) is recorded in the manifest like any other file."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.landed = {}

    def _prov(self, name, take, data_hash, kind):
        d = super()._prov(name, take, data_hash, kind)
        if name in self.landed:
            d["landed_from"] = self.landed[name]
        return d

    def outside(self, name, kind, dest, writer, detail):
        """A file that belongs beside the song: never over an existing one. `name` is how the report and the manifest call it
        (it must differ from every file in the run folder); its .prov.json goes in the run folder."""
        if not self.writing:
            self._record(name, kind, None, O.text_hash(f"{name}|{sorted(detail.items())}"), detail, None)
            return None
        dest = Path(dest)
        if dest.exists():
            raise CreateError(f"{dest.name} already exists beside the song: a Workshop tool never writes over a file")
        prov = self.folder() / (name + ".prov.json")
        if prov.exists():
            raise CreateError(f"{prov.name} already exists: a Workshop tool never writes over a file")
        try:
            writer(dest)
            self._record(name, kind, None, O.file_hash(dest), detail, dest)
        except OSError as e:
            raise CreateError(f"can't write {dest.name}: {e.strerror or e}")
        O._write_json_file(prov, self._prov(name, None, O.file_hash(dest), kind))
        return dest


def _free(path, taken=()):
    """The first name like `path` that does not exist yet (and is not in `taken`): ' 2', ' 3'... before the extension."""
    path = Path(path)
    n = 1
    cand = path
    while cand.exists() or cand.name.lower() in taken:
        n += 1
        cand = path.with_name(f"{path.stem} {n}{path.suffix}")
    return cand


# ================================================================ REAPER
def reaper_plan(song, pieces, tm, run, root=None, quiet_drift=False):
    """Build the new project in memory: (info dict). Nothing is written. `info["text"]` is the project's whole text.
    `root` is the project already read (rpp.load), when the caller has it. `quiet_drift` leaves out the per-track note about the
    project's grid being off the song's bars (the caller has already said so for the whole project)."""
    from hypnomix.project import rpp, rpp_midi as M
    song = Path(song)
    root = root if root is not None else rpp.load(song)
    original = rpp.dumps(root)
    tempo = M.Tempo.from_root(root)
    level = M.track_level(root)
    taken = [t.get("NAME", default="") or "" for t in root.chunks("TRACK")]
    iid = M.next_iid(root)
    sess_path = _free(song.with_name(f"{song.stem} {SESSION_TAG}.rpp"))
    parts_dir = sess_path.parent / PARTS_FOLDER
    copies, blocks, placed, skipped, notes = [], [], [], [], []
    taken_files, warned = set(), set()
    if tempo.ramps:
        notes.append("the project's tempo has straight-line changes: notes are placed by seconds, with a ramp counted as a straight line "
                     "in time (the rule REAPER 7.86 read back for two-point ramps); look at the first and last note of each MIDI item")
    for x in pieces:
        key = f"{song.name}|{x.track}|{x.role}|{x.kind}|{x.take}|{x.path.name}|{x.copy_name}|{x.n_notes}|{round(x.seconds, 3)}"
        if x.sec0 is None:
            skipped.append((x, "no bar lines to place it by: give --sheet or --song"))
            continue
        lvl_item = level + M.INDENT
        if x.kind == "mid":
            q0 = tempo.qn(x.sec0)
            notes_q = []
            for n in x.part.notes:
                s = tempo.qn(float(tm.sec(n.start_beat))) - q0
                e = tempo.qn(float(tm.sec(n.end))) - q0
                notes_q.append((s, e, n.pitch, n.vel, smf.channel_of(x.part, n)))
            end_qn = tempo.qn(x.sec1) - q0
            lines, info = M.midi_item(lvl_item, x.sec0, notes_q, end_qn, tempo, x.track.replace(f" {TAG}", ""), key, iid, q0)
            iid += 1
            x.placed["reaper"] = {"position": x.sec0, "length": info["length"], "notes": info["notes"], "end_tick": info["end_tick"]}
            blocks.append(M.track_lines(level, x.track, [lines], key))
            for edge, beat, nm in ((x.sec0, tm.bar_beat(x.bar0), "start"), (x.sec1, tm.bar_beat(x.bar1 + 1), "end")):
                drift = abs(tempo.qn(float(tm.sec(beat))) - float(beat)) * 60000.0 / max(tempo.bpm, 1.0)
                if drift > GRID_WARN_MS and x.track not in warned and not quiet_drift:
                    warned.add(x.track)
                    notes.append(f"the song's bar lines and REAPER's tempo grid are {drift:.0f} ms apart at the {nm} of "
                                 f"'{x.track}': the notes follow the song's bars (so they sit on its audio), not the project's grid")
        else:
            kind = SOURCE_KIND.get(x.path.suffix.lower())
            if kind is None:
                skipped.append((x, f"REAPER's project format has no source type for {x.path.suffix} here: it is in the files"))
                continue
            dest = _free(parts_dir / x.copy_name, taken_files)
            taken_files.add(dest.name.lower())
            rel = f"{PARTS_FOLDER}/{dest.name}"
            lines = M.audio_item(lvl_item, x.sec0, x.seconds, x.track.replace(f" {TAG}", ""), rel, key, iid, kind=kind)
            iid += 1
            copies.append((x, dest))
            x.placed["reaper"] = {"position": x.sec0, "length": x.seconds, "file": rel}
            blocks.append(M.track_lines(level, x.track, [lines], key))
        placed.append(x)
    if blocks:
        M.insert_tracks(root, blocks)
    text = rpp.dumps(root)
    return {"kind": "reaper", "src": song, "path": sess_path, "text": text, "original": original, "root": root, "tempo": tempo,
            "copies": copies, "placed": placed, "skipped": skipped, "notes": notes, "blocks": blocks, "tracks_before": len(taken)}


def reaper_verify(info):
    """Read the new project back in memory and with hypnomix's own reader: [(ok, sentence)]. Used on the text before it is
    written and again on the file after."""
    from hypnomix.project import rpp, rpp_midi as M
    facts = []
    text = info["text"]
    orig = info["original"]
    nl = "\r\n" if "\r\n" in orig else "\n"
    a, b = orig.split(nl), text.split(nl)
    added = sum(len(x) for x in info["blocks"])
    i = 0
    while i < len(a) and i < len(b) and a[i] == b[i]:
        i += 1
    same_tail = b[i + added:] == a[i:]
    facts.append((same_tail and len(b) == len(a) + added,
                  f"with the {len(info['blocks'])} new track{'s' if len(info['blocks']) != 1 else ''} taken out ({added} lines) the project is "
                  f"the original, line for line" if same_tail else "the new project changed lines that were in the original"))
    again = rpp.dumps(rpp.parse(text))
    facts.append((again == text, "the new project round-trips through the project reader byte for byte" if again == text
                  else "the new project does not round-trip through the project reader"))
    root = rpp.parse(text)
    tr = root.chunks("TRACK")
    new = tr[info["tracks_before"]:]
    facts.append((len(new) == len(info["placed"]) and len(tr) == info["tracks_before"] + len(info["placed"]),
                  f"{len(new)} new track{'s' if len(new) != 1 else ''} after the {info['tracks_before']} that were there"))
    tempo_same = [l.text() for l in root.lines("TEMPO")] == [l.text() for l in rpp.parse(orig).lines("TEMPO")]
    env0, env1 = rpp.parse(orig).chunk("TEMPOENVEX"), root.chunk("TEMPOENVEX")
    env_same = (env0 is None and env1 is None) or (env0 is not None and env1 is not None
                                                   and list(env0.text_lines()) == list(env1.text_lines()))
    facts.append((tempo_same and env_same, "the tempo (and its map) is exactly as it was"))
    return facts, root


def reaper_readback(info, path=None):
    """Re-read the new project through hypnomix.project.load (the file when `path` is given, else a temporary copy is not
    made: the in-memory text is parsed) and compare each new track with what was written: [(ok, sentence)]."""
    from hypnomix.project import load, rpp_midi as M
    out = []
    if path is None:
        return out
    from hypnomix.project import rpp
    raw = Path(path).read_bytes()
    out.append((raw == info["text"].encode("utf-8", errors="surrogateescape"), "the file on disk is the project that was checked"))
    out.append((rpp.dumps(rpp.load(path)).encode("utf-8", errors="surrogateescape") == raw,
                "the file on disk round-trips through the project reader byte for byte"))
    proj = load(path)
    new = proj.tracks[info["tracks_before"]:]
    out.append((len(new) == len(info["placed"]), f"hypnomix's project reader finds {len(new)} new track{'s' if len(new) != 1 else ''}"))
    for t, x in zip(new, info["placed"]):
        want = x.placed["reaper"]
        muted = info.get("muted", True)                         # a project made from nothing has ordinary tracks
        ok = t.name == x.track and t.muted == muted and len(t.clips) == 1
        c = t.clips[0] if t.clips else None
        what = f"'{t.name}': {'muted' if muted else 'not muted'}, one item"
        if c is not None:
            ok = ok and abs(c.start - want["position"]) < 1e-6 and abs(c.length - want["length"]) < 1e-6
            what += f" at {c.start:.3f} s, {c.length:.3f} s long"
            if x.kind == "mid":
                ok = ok and t.kind == "midi"
                src = c.native.chunk("SOURCE")
                got, end_qn, ppq = M.read_midi_source(src) if src is not None else ([], 0, 960)
                exp = want["notes"]
                ok = ok and len(got) == exp and ppq == M.TICKS
                what += f"; MIDI source of {len(got)} notes (expected {exp})"
                if got:
                    what += f", first at {got[0][0]:.3f} quarter notes (pitch {got[0][2]}), last at {got[-1][0]:.3f} (pitch {got[-1][2]})"
            else:
                ok = ok and c.takes and c.takes[0].path is not None and Path(c.takes[0].path).name == Path(want["file"]).name
                what += f"; audio from {want['file']}"
        out.append((bool(ok), what))
    return out


# ================================================================ a REAPER project from nothing but the sheet
def _meter_text(num, den):
    return f"{int(num)}/{int(den)}"


def _bar_beats_of(tm, bar):
    return float(tm.bar_beat(bar + 1) - tm.bar_beat(bar))


def grid_differences(tm, other, n_bars, label, sheet=None):
    """Sentences about a project's (or set's) own bars not being the lead sheet's: a different bar length (a time signature the
    sheet does not have) or a different tempo. `tm` is the sheet's map, `other` the song's own (TimeMap.from_source). The parts keep
    the sheet's seconds either way; these say what to expect from the DAW's ruler."""
    out = []
    n = max(1, min(int(n_bars or 1), 400))
    sheet_meter = tuple(sheet["meter"]) if sheet and sheet.get("meter") else None
    other_meter = tuple(getattr(other, "meter", ()) or ())
    for k in range(1, n + 1):
        a, b = _bar_beats_of(tm, k), _bar_beats_of(other, k)
        if abs(a - b) > 1e-6:
            sm = f" ({_meter_text(*sheet_meter)})" if sheet_meter and k == 1 else ""
            om = f" ({_meter_text(*other_meter)})" if len(other_meter) == 2 and k == 1 else ""
            out.append(f"the {label}'s bars are {b:g} beats long{om} and the lead sheet's are {a:g}{sm}"
                       + (f" from bar {k}" if k > 1 else "") + f": the parts keep the sheet's seconds, but the {label}'s bar numbers "
                       f"will not match the sheet's")
            return out
    t0, o0 = float(tm.sec(tm.bar_beat(1))), float(other.sec(other.bar_beat(1)))
    worst, at = 0.0, 1
    for k in range(1, n + 2):
        d = abs((float(tm.sec(tm.bar_beat(k))) - t0) - (float(other.sec(other.bar_beat(k))) - o0)) * 1000.0
        if d > worst:
            worst, at = d, k
    if worst > GRID_WARN_MS:
        out.append(f"the {label}'s tempo is not the lead sheet's ({other.describe()} against {tm.describe()}): its bar lines are up to "
                   f"{worst:.0f} ms from the sheet's (at bar {at}). The parts keep the sheet's seconds, so they sit on the song's audio, "
                   f"not on the {label}'s grid")
    return out


def bar_drift_ms(tm, tempo):
    """(largest distance in ms, at which bar) between the sheet's bar lines and the project's, counting the project's own
    quarter notes: bar k of the sheet starts at beat tm.bar_beat(k), which is quarter note tm.bar_beat(k) of the project."""
    n = int(getattr(tm, "n_bars", 0) or 0)
    base = float(tm.sec(tm.bar_beat(1)))
    worst, at = 0.0, 1
    for k in range(1, n + 2):
        d = abs((float(tm.sec(tm.bar_beat(k))) - base) - float(tempo.sec(tm.bar_beat(k)))) * 1000.0
        if d > worst:
            worst, at = d, k
    return worst, at


def reaper_new_plan(pieces, tm, sheet, name):
    """Build a NEW REAPER project from the lead sheet and the parts, in memory (nothing is written): the same info dict as
    reaper_plan. Its tracks are ordinary (not muted); its MIDI items are written in the sheet's own beats (quarter notes), so the
    notes are exactly where the sheet's grid says. `name` is the song's name (the project's file name is `<name>.rpp`)."""
    from hypnomix.project import rpp, rpp_midi as M
    num, den = (int(sheet["meter"][0]), int(sheet["meter"][1])) if sheet.get("meter") else (4, 4)
    n_bars = len(sheet["bars"])
    end_beat = float(tm.bar_beat(n_bars + 1))
    notes, skipped, placed, blocks = [], [], [], []
    if len({round(float(b["beats"]), 6) for b in sheet["bars"]}) > 1:
        notes.append(f"the lead sheet's bars are not all the same length: the new project is in {_meter_text(num, den)} throughout "
                     f"(the notes are still at the sheet's beats)")
    shift = float(tm.sec(0.0))
    if abs(shift) > 1e-6:
        notes.append(f"bar 1 is at {shift:.3f} s in the recording the lead sheet was read from; the new project has no lead-in, so bar 1 "
                     f"is at 0 s here and every part sits {shift:.3f} s earlier than in that recording")
    pts = M.tempo_steps(tm.tempo_events(end_beat), end_beat)
    tempo = M.Tempo(pts[0][1], num, den, pts if len(pts) > 1 else None)
    markers = [(tempo.sec(float(tm.bar_beat(int(s["bar0"])))), str(s.get("name") or s.get("id") or "section"), f"{name}|{s.get('id')}")
               for s in (sheet.get("sections") or []) if 1 <= int(s["bar0"]) <= n_bars]
    iid = 1
    for x in pieces:
        key = f"new|{name}|{x.track}|{x.role}|{x.kind}|{x.take}|{x.path.name}|{x.copy_name}|{x.n_notes}|{round(x.seconds, 3)}"
        lvl_item = M.INDENT + M.INDENT
        if x.kind == "mid":
            q0 = float(tm.bar_beat(x.bar0))
            pos = tempo.sec(q0)
            notes_q = [(n.start_beat - q0, n.end - q0, n.pitch, n.vel, smf.channel_of(x.part, n)) for n in x.part.notes]
            lines, info = M.midi_item(lvl_item, pos, notes_q, float(tm.bar_beat(x.bar1 + 1)) - q0, tempo, x.track.replace(f" {TAG}", ""),
                                      key, iid, q0)
            x.placed["reaper"] = {"position": pos, "length": info["length"], "notes": info["notes"], "end_tick": info["end_tick"]}
        else:
            kind = SOURCE_KIND.get(x.path.suffix.lower())
            if kind is None:
                skipped.append((x, f"REAPER's project format has no source type for {x.path.suffix} here: it is in the files"))
                continue
            pos = tempo.sec(float(tm.bar_beat(x.at_bar))) if x.at_bar else x.sec0 - shift
            soffs, length = 0.0, x.seconds
            if pos < 0:                                    # the audio starts before bar 1: the item starts at 0 s, into the file
                soffs, length, pos = -pos, x.seconds + pos, 0.0
            lines = M.audio_item(lvl_item, pos, length, x.track.replace(f" {TAG}", ""), x.copy_name, key, iid, soffs=soffs, kind=kind)
            x.placed["reaper"] = {"position": pos, "length": length, "file": x.copy_name}
        iid += 1
        blocks.append(M.track_lines(M.INDENT, x.track, [lines], key, muted=False))
        placed.append(x)
    text = "\n".join(M.new_project_lines(num, den, pts, markers, blocks)) + "\n"
    return {"kind": "reaper", "new": True, "src": None, "path": Path(f"{_safe(name)}.rpp"), "text": text, "original": None, "tempo": tempo,
            "copies": [], "placed": placed, "skipped": skipped, "notes": notes, "blocks": blocks, "tracks_before": 0, "muted": False,
            "markers": len(markers), "drift": bar_drift_ms(tm, tempo), "shift": shift, "num": num, "den": den}


def reaper_verify_new(info):
    """Read a new project back in memory and with hypnomix's own reader: [(ok, sentence)]."""
    from hypnomix.project import rpp, rpp_midi as M
    text = info["text"]
    facts = []
    again = rpp.dumps(rpp.parse(text))
    facts.append((again == text, "the new project round-trips through the project reader byte for byte" if again == text
                  else "the new project does not round-trip through the project reader"))
    root = rpp.parse(text)
    tr = root.chunks("TRACK")
    facts.append((len(tr) == len(info["placed"]), f"{len(tr)} track{'s' if len(tr) != 1 else ''}, one per part"))
    t = M.Tempo.from_root(root)
    want = info["tempo"]
    same = (abs(t.bpm - want.bpm) < 1e-8 and (t.num, t.den) == (want.num, want.den) and len(t.points) == len(want.points)
            and all(abs(a - c) < 1e-8 and abs(b - d) < 1e-8 for (a, b, _), (c, d, _) in zip(t.points, want.points)))
    facts.append((same, f"the tempo ({want.describe()}, {_meter_text(want.num, want.den)}) reads back as written"))
    facts.append((len(root.lines("MARKER")) == info["markers"], f"{len(root.lines('MARKER'))} section marker"
                  f"{'s' if len(root.lines('MARKER')) != 1 else ''} read back"))
    return facts, root


# ================================================================ Live
def _live_tracks(root):
    return [t for t in root.find(".//Tracks") if t.tag in ("AudioTrack", "MidiTrack")]


def _tname(t):
    e = t.find("./Name/EffectiveName")
    return e.get("Value") if e is not None else t.tag


def _is_drum_track(t):
    return any(d.tag == "DrumGroupDevice" for d in t.iter())


def _clips(track, tag):
    """The clips of a track: Arrangement first, then Session-view slots."""
    from hypnomix.session import borrow as BO
    return [c for c, _ in BO.all_clips(track, tag)]


def _pick_midi_track(pool, x):
    """The MIDI track to clone for a part, from the set's own tracks `pool`: one with a clip to copy, a drum rack for a drum part,
    the closest name first."""
    cands = [t for t in pool if t.tag == "MidiTrack"]
    words = set(re.findall(r"[a-z]+", x.role.lower()))

    def rank(t):
        names = set(re.findall(r"[a-z]+", _tname(t).lower()))
        drum = _is_drum_track(t)
        want_drum = x.part.is_drum
        return (0 if _clips(t, "MidiClip") else 1, 0 if drum == want_drum else 1, 0 if words & names else 1)
    cands.sort(key=rank)
    return cands[0] if cands else None


def _pick_audio_track(pool, x):
    cands = [t for t in pool if t.tag == "AudioTrack" and _clips(t, "AudioClip")]
    words = set(re.findall(r"[a-z]+", x.role.lower()))
    cands.sort(key=lambda t: 0 if words & set(re.findall(r"[a-z]+", _tname(t).lower())) else 1)
    return cands[0] if cands else None


def _plain_track(root, new, name, keep_devices):
    """Make a clone a plain, ungrouped track: to Main, no automation, sends at their minimum, and (audio) no plug-ins; then
    move it to the end of the tracks (before any return track)."""
    tracks = root.find(".//Tracks")
    tracks.remove(new)
    first_return = next((i for i, t in enumerate(tracks) if t.tag == "ReturnTrack"), len(tracks))
    tracks.insert(first_return, new)
    g = new.find("./TrackGroupId")
    if g is not None:
        g.set("Value", "-1")
    envs = new.find("./AutomationEnvelopes/Envelopes")
    if envs is not None:
        for e in list(envs):
            envs.remove(e)
    for tl in new.findall(".//TakeLanes/TakeLanes"):
        for e in list(tl):
            tl.remove(e)
    out = new.find("./DeviceChain/AudioOutputRouting")
    if out is not None:
        tg = out.find("./Target")
        if tg is not None:
            tg.set("Value", "AudioOut/Main")
        for tag, val in (("UpperDisplayString", "Main"), ("LowerDisplayString", "")):
            if out.find(f"./{tag}") is not None:
                out.find(f"./{tag}").set("Value", val)
    for h in new.findall("./DeviceChain/Mixer/Sends/TrackSendHolder"):
        s = h.find("./Send")
        if s is None:
            continue
        mn = s.find("./MidiControllerRange/Min")
        m = s.find("./Manual")
        if m is not None:
            m.set("Value", mn.get("Value") if mn is not None else "0.0003162277571")
    if not keep_devices:
        dev = new.find("./DeviceChain/DeviceChain/Devices")
        if dev is not None:
            for d in list(dev):
                dev.remove(d)
    for tag in ("EffectiveName", "UserName"):
        e = new.find(f"./Name/{tag}")
        if e is not None:
            e.set("Value", name)
    sp = new.find("./DeviceChain/Mixer/Speaker/Manual")
    if sp is not None:
        sp.set("Value", "false")
    return new


def _clone_midi_track(root, track, name):
    """A copy of a MIDI track with fresh ids and no clips (what variations.clone_track does for an audio track, which
    assumes the audio sequencer). Inserted after the original; _plain_track then moves it."""
    import copy
    tracks = root.find(".//Tracks")
    new = copy.deepcopy(track)
    new.set("Id", str(max(int(t.get("Id")) for t in tracks) + 1))
    npi = root.find(".//NextPointeeId")
    nxt = int(npi.get("Value"))
    remap = {}
    for e in new.iter():
        if (e.tag.endswith("Target") or e.tag == "Pointee") and (e.get("Id") or "").isdigit():
            remap[e.get("Id")] = str(nxt)
            e.set("Id", str(nxt))
            nxt += 1
    for e in new.iter("PointeeId"):
        if e.get("Value") in remap:
            e.set("Value", remap[e.get("Value")])
    npi.set("Value", str(nxt))
    for path in ("./DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events",
                 "./DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events"):
        ev = new.find(path)
        if ev is not None:
            for c in list(ev):
                ev.remove(c)
    for v in new.findall("./DeviceChain/MainSequencer/ClipSlotList/ClipSlot/ClipSlot/Value"):
        for c in list(v):
            v.remove(c)
    tracks.insert(list(tracks).index(track) + 1, new)
    return new


def _set(el, path, value):
    e = el.find(path)
    if e is not None:
        e.set("Value", value if isinstance(value, str) else repr(float(value)))
    return e is not None


def _midi_clip(template, name, start, length, live_notes):
    """A MIDI clip like `template` (a clip the set already has) holding `live_notes` [(time, duration, pitch, vel)] in clip beats."""
    import copy
    import xml.etree.ElementTree as ET
    c = copy.deepcopy(template)
    c.set("Id", "0")
    c.set("Time", repr(float(start)))
    _set(c, "./CurrentStart", start)
    _set(c, "./CurrentEnd", start + length)
    lp = c.find("./Loop")
    if lp is not None:
        for tag, val in (("LoopStart", 0.0), ("LoopEnd", length), ("StartRelative", 0.0), ("OutMarker", length),
                         ("HiddenLoopStart", 0.0), ("HiddenLoopEnd", length)):
            _set(lp, f"./{tag}", val)
        _set(lp, "./LoopOn", "false")
    _set(c, "./Disabled", "false")
    _set(c, "./Name", name)
    env = c.find("./Envelopes/Envelopes")
    if env is not None:
        for e in list(env):
            env.remove(e)
    notes = c.find("./Notes")
    kts = notes.find("./KeyTracks")
    proto = None
    for ev in kts.iter("MidiNoteEvent"):
        proto = dict(ev.attrib)
        break
    base = {"Time": "0", "Duration": "0.25", "Velocity": "100", "VelocityDeviation": "0", "OffVelocity": "64", "Probability": "1",
            "IsEnabled": "true", "NoteId": "0"}
    for k in list(kts):
        kts.remove(k)
    by = {}
    for t, d, pitch, vel in live_notes:
        by.setdefault(pitch, []).append((t, d, vel))
    nid = 0
    for k, pitch in enumerate(sorted(by)):
        kt = ET.SubElement(kts, "KeyTrack", Id=str(k))
        nn = ET.SubElement(kt, "Notes")
        for t, d, vel in sorted(by[pitch]):
            nid += 1
            a = dict(proto or base)
            a.update({"Time": repr(float(t)), "Duration": repr(float(d)), "Velocity": repr(float(vel)), "IsEnabled": "true"})
            if "NoteId" in a or proto is None:
                a["NoteId"] = str(nid)
            ET.SubElement(nn, "MidiNoteEvent", **a)
        ET.SubElement(kt, "MidiKey", Value=str(pitch))
    gen = notes.find("./NoteIdGenerator/NextId")
    if gen is not None:
        gen.set("Value", str(nid + 1))
    store = notes.find("./PerNoteEventStore/EventLists")
    if store is not None:
        for e in list(store):
            store.remove(e)
    return c


def live_plan(song, pieces, tm, run, tree=None, tm_live=None):
    """Build the new set in memory. Returns an info dict (nothing is written). `tree` is the set already read (automation.load);
    `tm_live` is the set's own tempo map when the caller has it (else it is read from the set)."""
    from hypnomix.session import automation as aa, beats as B, liveversion as LV, variations as V
    from hypnomix.session.borrow import MAIN_MIDI
    song = Path(song)
    tree = tree if tree is not None else aa.load(song)
    root = tree.getroot()
    try:
        LV.check_write(root)
    except LV.NewerLive as e:
        raise CreateError(str(e))
    tempo_pts = B.tempo_points(root)
    base = B.set_tempo(root)
    tm_live = tm_live if tm_live is not None else TimeMap.from_source(song)
    taken = [_tname(t) for t in root.find(".//Tracks")]
    sess_path = _free(song.with_name(f"{song.stem} {SESSION_TAG}.als"))
    samples = song.parent / "Samples" / "Imported"
    placed, skipped, copies, added, notes = [], [], [], [], []
    files_taken = set()
    pool = _live_tracks(root)                      # the set's own tracks: a track made here is never copied for the next part
    odd = "the set's clips have a structure land does not know, so it is not in the new set: drag '{}' (in the files folder) in by hand"
    for x in pieces:
        if x.sec0 is None:
            skipped.append((x, "no bar lines to place it by: give --sheet or --song"))
            continue
        name = x.track
        if x.kind == "mid":
            src_track = _pick_midi_track(pool, x)
            tmpl = None
            if src_track is not None:
                cl = _clips(src_track, "MidiClip") or [c for t in pool if t.tag == "MidiTrack" for c in _clips(t, "MidiClip")]
                tmpl = cl[0] if cl else None
            if src_track is not None and src_track.find(MAIN_MIDI) is None:
                tmpl = None
            if src_track is None or tmpl is None:
                skipped.append((x, ("the set has no MIDI track" if src_track is None else "no MIDI clip in the set to copy the clip's structure from")
                                   + f", so its notes are not in the new set: drag '{x.copy_name}' (in the files folder) into a MIDI track, "
                                     f"at the very start of the song (its notes sit at their own bars)"))
                continue
            lb0 = float(tm_live.beat(x.sec0))
            lb1 = float(tm_live.beat(x.sec1))
            ln = []
            for n in x.part.notes:
                s = float(tm_live.beat(float(tm.sec(n.start_beat)))) - lb0
                e = float(tm_live.beat(float(tm.sec(n.end)))) - lb0
                if s >= lb1 - lb0 - 1e-9:                      # a note played a hair early is clamped to the clip's start below
                    continue
                ln.append((max(0.0, s), max(1e-3, min(e, lb1 - lb0) - max(0.0, s)), min(127, max(0, n.pitch)), min(127, max(1, n.vel))))
            try:                                       # the clip first: if it cannot be made, the set has not been touched
                clip = _midi_clip(tmpl, name.replace(f" {TAG}", ""), lb0, lb1 - lb0, ln)
            except (AttributeError, TypeError, ValueError):
                skipped.append((x, odd.format(x.copy_name)))
                continue
            new = _clone_midi_track(root, src_track, name)
            _plain_track(root, new, name, keep_devices=True)
            new.find(MAIN_MIDI).append(clip)
            x.placed["live"] = {"start_beat": lb0, "length_beats": lb1 - lb0, "notes": len(ln), "from_track": _tname(src_track)}
        else:
            src_track = _pick_audio_track(pool, x)
            tmpl = None
            if src_track is not None:
                cl = [c for c in _clips(src_track, "AudioClip")]
                tmpl = cl[0] if cl else None
            if tmpl is None:
                skipped.append((x, "the set has no audio clip to copy the clip's structure from: drag the audio file into an audio track"))
                continue
            dest = _free(samples / x.copy_name, files_taken)
            lb0 = float(tm_live.beat(x.sec0))
            lb1 = float(tm_live.beat(x.sec1))
            rel = f"Samples/Imported/{dest.name}"
            try:
                clip = _audio_clip(tmpl, name.replace(f" {TAG}", ""), dest, rel, x, lb0, lb1 - lb0, base)
            except (AttributeError, TypeError, ValueError):
                skipped.append((x, odd.format(x.copy_name)))
                continue
            files_taken.add(dest.name.lower())
            new, ev = V.clone_track(root, src_track, name)
            _plain_track(root, new, name, keep_devices=False)
            ev.append(clip)
            copies.append((x, dest, clip, rel, lb0, lb1 - lb0))
            x.placed["live"] = {"start_beat": lb0, "length_beats": lb1 - lb0, "file": rel, "from_track": _tname(src_track)}
        added.append(name)
        placed.append(x)
    return {"kind": "live", "src": song, "path": sess_path, "tree": tree, "root": root, "placed": placed, "skipped": skipped,
            "copies": copies, "added": added, "notes": notes, "base_tempo": base, "tempo_points": len(tempo_pts)}


def _audio_clip(template, name, dest, rel, x, start, length, tempo):
    """An audio clip like `template` (a clip the set already has) that plays the copy `dest` once from its first sample, not warped.
    The copy may not exist yet (the report), so its size and length come from the file it is a copy of."""
    import copy
    from hypnomix.session import beats as B
    c = copy.deepcopy(template)
    c.set("Id", "0")
    refs = c.findall("./SampleRef//FileRef")                   # the sample's own, and the one in its source context
    if not refs:
        raise ValueError("the template clip has no file reference")
    for fr in refs:
        B.set_val(fr, "./Path", str(dest))
        B.set_val(fr, "./RelativePath", rel)
        if fr.find("./RelativePathType") is not None:
            B.set_val(fr, "./RelativePathType", "3")
        B.set_val(fr, "./OriginalFileSize", str(x.path.stat().st_size))
        B.set_val(fr, "./OriginalCrc", "0")
    B.set_val(c, "./SampleRef/DefaultDuration", str(x.frames))
    B.set_val(c, "./SampleRef/DefaultSampleRate", str(x.sr))
    B.set_val(c, "./SampleRef/LastModDate", str(int(x.path.stat().st_mtime)))
    c.find("./IsWarped").set("Value", "false")
    B.set_markers(c, [(0.0, 0.0), (0.03125 * 60.0 / tempo, 0.03125)])
    B.set_region(c, 0.0, x.seconds)
    B.set_val(c, "./SampleVolume", 1.0)
    B.set_val(c, "./Name", name)
    B.set_val(c, "./Disabled", "false")
    for tag in ("FadeInLength", "FadeOutLength"):
        B.set_val(c, f"./Fades/{tag}", 0.0)
    _set(c, "./CurrentStart", start)
    _set(c, "./CurrentEnd", start + length)
    c.set("Time", repr(float(start)))
    return c


def live_write(info, run):
    """Copy the audio into the set's Samples/Imported folder, finish the clip ids and write the set with the structure check."""
    from hypnomix.session import beats as B
    root = info["root"]
    for x, dest, clip, rel, lb0, ln in info["copies"]:
        dest.parent.mkdir(parents=True, exist_ok=True)
        run.outside(f"Samples-Imported - {dest.name}", "wav", dest, lambda p, s=x.path: _copy_new(s, p),
                    {"beside": info["src"].name, "in": "Samples/Imported"})
        for fr in clip.findall("./SampleRef//FileRef"):
            B.set_val(fr, "./OriginalFileSize", str(dest.stat().st_size))
        B.set_val(clip, "./SampleRef/LastModDate", str(int(dest.stat().st_mtime)))
    buf = io.StringIO()
    err = None
    with contextlib.redirect_stdout(buf):
        try:
            ok = B.finish(info["tree"], info["src"], info["path"], added=info["added"])
        except SystemExit as e:
            ok, err = False, str(e)
    return ok, buf.getvalue(), err


def live_readback(info):
    """Read the written set back through hypnomix.project.load and compare each new track with what was planned: [(ok, sentence)]."""
    from hypnomix import project
    p = project.load(info["path"])
    out = []
    base = len(p.tracks) - len(info["placed"])
    new = p.tracks[base:]
    out.append((len(new) == len(info["placed"]), f"hypnomix's project reader finds {len(new)} new track{'s' if len(new) != 1 else ''}"))
    for t, x in zip(new, info["placed"]):
        want = x.placed["live"]
        c = t.clips[0] if len(t.clips) == 1 else None
        ok = t.name == x.track and t.muted and c is not None
        what = f"'{t.name}': switched off, one clip"
        if c is not None:
            start = float(c.native.find("./CurrentStart").get("Value"))
            end = float(c.native.find("./CurrentEnd").get("Value"))
            ok = ok and abs(start - want["start_beat"]) < 1e-9 and abs(end - start - want["length_beats"]) < 1e-6
            what += f" at beat {start:.3f}, {end - start:.3f} beats long"
            if x.kind == "mid":
                n = len(list(c.native.iter("MidiNoteEvent")))
                ok = ok and t.kind == "midi" and n == want["notes"]
                what += f", {n} notes (expected {want['notes']})"
            else:
                ok = ok and c.takes and Path(c.takes[0].path).is_file()
                what += f", audio file {'found' if ok else 'NOT found'}"
        out.append((bool(ok), what))
    return out


def _copy_new(src, dest):
    """Copy a file to a name that does not exist (exclusive create: never over a file)."""
    with open(src, "rb") as a, open(dest, "xb") as b:
        shutil.copyfileobj(a, b, 1 << 20)


# ================================================================ HypnoDAW (.ardour)
def _ardour_max_id(root):
    vals = [int(x.get("id")) for x in root.iter() if (x.get("id") or "").isascii() and (x.get("id") or "").isdigit()]
    top = root.get("id-counter") or "0"
    return max(vals + [int(top) if top.isascii() and top.isdigit() else 0])


def _ardour_next_order(routes):
    mx = 0
    for rt in routes.findall("Route"):
        pi = rt.find("PresentationInfo")
        if pi is None:
            continue
        flags = pi.get("flags") or ""
        if "MasterOut" in flags or "MonitorOut" in flags:
            continue
        ord_s = pi.get("order") or ""
        if ord_s.isascii() and ord_s.isdigit():
            mx = max(mx, int(ord_s))
    return mx + 1


def _safe_ardour_media_dir(sess_dir, rel_parts):
    """Walk every path component from `sess_dir` down through `rel_parts` using `lstat()`,
    refusing symlinks, Windows reparse points, non-directories, and any resolved escape outside `sess_dir`."""
    base = Path(sess_dir)
    try:
        base_resolved = base.resolve()
    except OSError:
        return None
    cur = base
    for part in rel_parts:
        cur = cur / part
        try:
            st = cur.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return None
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) or not stat.S_ISDIR(st.st_mode):
            return None
    try:
        media_resolved = cur.resolve()
    except OSError:
        return None
    if not media_resolved.is_relative_to(base_resolved):
        return None
    return media_resolved


def ardour_plan(song, pieces, tm, run, loaded=None):
    """Plan a new HypnoDAW (.ardour) snapshot beside `song` with one switched-off track per landed part.
    Nothing is written to disk here; `ardour_write` writes the interchange files and snapshot."""
    import copy
    import xml.etree.ElementTree as ET
    import soundfile as sf
    from hypnomix import project as PJ
    from hypnomix.project import als2ardour as A2A, ardour_edit as AE

    orig = PJ.ardour_session(song) or Path(song)
    proj = loaded if loaded is not None else PJ.load(orig)
    root = copy.deepcopy(proj.native)
    routes = root.find("Routes")
    pls = root.find("Playlists")
    if routes is None or pls is None:
        raise CreateError(f"{orig.name}: this HypnoDAW session has no Routes or Playlists element")
    sources = root.find("Sources")
    if sources is None:
        sources = ET.SubElement(root, "Sources")

    raw_sess = root.get("name") or orig.stem
    sess_name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(raw_sess)).strip(" .")
    if not sess_name or sess_name in (".", "..") or ".." in Path(sess_name).parts:
        sess_name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(orig.stem)).strip(" .") or "Session"
    sess_path = _free(orig.with_name(f"{orig.stem} {SESSION_TAG}.ardour"))
    sess_dir = orig.parent
    sess_dir_resolved = sess_dir.resolve()
    audio_dir = _safe_ardour_media_dir(sess_dir, ("interchange", sess_name, "audiofiles"))
    midi_dir = _safe_ardour_media_dir(sess_dir, ("interchange", sess_name, "midifiles"))
    if audio_dir is None or midi_dir is None:
        raise CreateError(f"{orig.name}: refusing unsafe session interchange folder {raw_sess!r}")
    ctx = AE.Ctx(proj)
    bpm = float(proj.tempo) if (proj.tempo and math.isfinite(float(proj.tempo)) and float(proj.tempo) > 0) else 120.0
    counter = [_ardour_max_id(root)]

    def next_id():
        counter[0] += 1
        return counter[0]

    order = _ardour_next_order(routes)
    midi_taken, audio_taken = set(), set()
    midi_writes, audio_copies, placed, skipped, added, notes = [], [], [], [], [], []
    ver_str = str(ctx.version)

    for x in pieces:
        if x.sec0 is None:
            skipped.append((x, "no bar lines to place it by: give --sheet or --song"))
            continue
        name = x.track
        rt_id = str(next_id())
        pl_id = str(next_id())
        if x.kind == "mid":
            start_beat = max(0.0, float(x.sec0) * bpm / 60.0)
            end_beat = max(start_beat + 0.25, float(x.sec1) * bpm / 60.0)
            len_beats = end_beat - start_beat
            smf_notes = []
            for n in x.part.notes:
                s_sec = float(tm.sec(n.start_beat))
                e_sec = float(tm.sec(n.end))
                sb = max(0.0, (s_sec - float(x.sec0)) * bpm / 60.0)
                if sb >= len_beats - 1e-9:
                    continue
                eb = min(len_beats, max(sb + 1.0 / 32.0, (e_sec - float(x.sec0)) * bpm / 60.0))
                smf_notes.append((sb, eb - sb, min(127, max(0, int(n.pitch))), min(127, max(1, int(n.vel)))))
            if not smf_notes:
                skipped.append((x, "no MIDI notes fell inside the session range"))
                continue
            dest = _free(midi_dir / Path(x.copy_name).name, midi_taken)
            dest_resolved = dest.resolve()
            if not dest_resolved.is_relative_to(midi_dir) or not dest_resolved.is_relative_to(sess_dir_resolved):
                raise CreateError(f"refusing unsafe MIDI output name {x.copy_name!r}")
            midi_taken.add(dest.name.lower())
            sid = str(next_id())
            ET.SubElement(sources, "Source", {
                "name": dest.name, "take-id": "", "type": "midi",
                "flags": "Writable,CanRename", "id": sid, "origin": "",
            })
            pl = ET.SubElement(pls, "Playlist", {
                "id": pl_id, "name": name, "type": "midi", "frozen": "0", "combine-ops": "0",
                "pgroup-id": "", "shared-with-ids": "", "orig-track-id": rt_id,
            })
            rg_attrs = {
                "id": str(next_id()), "name": name.replace(f" {TAG}", ""), "muted": "0", "opaque": "0",
                "start": "b0", "type": "midi", "source-0": sid, "master-source-0": sid,
                "layering-index": "0", "first-edit": "nothing",
            }
            if ctx.version >= 7000:
                ticks = A2A.TICKS
                rg_attrs["length"] = f"b{int(round(len_beats * ticks))}@b{int(round(start_beat * ticks))}"
            else:
                rg_attrs["length"] = ctx.fmt(float(x.sec1) - float(x.sec0))
                rg_attrs["position"] = ctx.fmt(float(x.sec0))
            ET.SubElement(pl, "Region", rg_attrs)
            rt = ET.SubElement(routes, "Route", {
                "version": ver_str, "id": rt_id, "name": name, "default-type": "midi", "midi-playlist": pl_id,
            })
            ET.SubElement(rt, "PresentationInfo", {"order": str(order), "flags": "MidiTrack,OrderSet"})
            ET.SubElement(rt, "MuteMaster", {"muted": "1"})
            ET.SubElement(rt, "Controllable", {"name": "mute", "id": str(next_id()), "value": "1"})
            amp = ET.SubElement(rt, "Processor", {"id": str(next_id()), "name": "Amp", "active": "1", "type": "amp"})
            ET.SubElement(amp, "Controllable", {"name": "gaincontrol", "id": str(next_id()), "value": "1"})
            order += 1
            midi_writes.append((x, dest, smf_notes, len_beats))
            x.placed["ardour"] = {
                "start_sec": float(x.sec0),
                "length_sec": float(x.sec1) - float(x.sec0),
                "notes": len(smf_notes),
                "file": f"interchange/{sess_name}/midifiles/{dest.name}",
            }
        else:
            dest = _free(audio_dir / Path(x.copy_name).name, audio_taken)
            dest_resolved = dest.resolve()
            if not dest_resolved.is_relative_to(audio_dir) or not dest_resolved.is_relative_to(sess_dir_resolved):
                raise CreateError(f"refusing unsafe audio output name {x.copy_name!r}")
            audio_taken.add(dest.name.lower())
            try:
                chans = max(1, min(2, int(sf.info(str(x.path)).channels)))
            except Exception:
                chans = 1
            sids = []
            for ch in range(chans):
                sid = str(next_id())
                ET.SubElement(sources, "Source", {
                    "name": dest.name, "type": "audio", "flags": "", "id": sid,
                    "captured-for": name, "channel": str(ch), "origin": "",
                })
                sids.append(sid)
            pl = ET.SubElement(pls, "Playlist", {
                "id": pl_id, "name": name, "type": "audio", "frozen": "0", "combine-ops": "0",
                "pgroup-id": "", "shared-with-ids": "", "orig-track-id": rt_id,
            })
            rg_attrs = {
                "id": str(next_id()), "name": name.replace(f" {TAG}", ""), "muted": "0", "opaque": "1",
                "start": ctx.fmt(0.0), "type": "audio", "layering-index": "0",
                "scale-amplitude": "1", "envelope-active": "0", "fade-in-active": "0", "fade-out-active": "0",
            }
            if ctx.version >= 7000:
                rg_attrs["length"] = f"{ctx.fmt(float(x.seconds))}@{ctx.fmt(float(x.sec0))}"
            else:
                rg_attrs["length"] = ctx.fmt(float(x.seconds))
                rg_attrs["position"] = ctx.fmt(float(x.sec0))
            for ch, sid in enumerate(sids):
                rg_attrs[f"source-{ch}"] = sid
                rg_attrs[f"master-source-{ch}"] = sid
            ET.SubElement(pl, "Region", rg_attrs)
            rt = ET.SubElement(routes, "Route", {
                "version": ver_str, "id": rt_id, "name": name, "default-type": "audio", "audio-playlist": pl_id,
            })
            ET.SubElement(rt, "PresentationInfo", {"order": str(order), "flags": "AudioTrack,OrderSet"})
            ET.SubElement(rt, "MuteMaster", {"muted": "1"})
            ET.SubElement(rt, "Controllable", {"name": "mute", "id": str(next_id()), "value": "1"})
            amp = ET.SubElement(rt, "Processor", {"id": str(next_id()), "name": "Amp", "active": "1", "type": "amp"})
            ET.SubElement(amp, "Controllable", {"name": "gaincontrol", "id": str(next_id()), "value": "1"})
            order += 1
            audio_copies.append((x, dest))
            x.placed["ardour"] = {
                "start_sec": float(x.sec0),
                "length_sec": float(x.seconds),
                "file": f"interchange/{sess_name}/audiofiles/{dest.name}",
            }
        added.append(name)
        placed.append(x)

    root.set("id-counter", str(counter[0]))
    return {
        "kind": "ardour", "src": orig, "path": sess_path, "sess_name": sess_name, "root": root,
        "placed": placed, "skipped": skipped, "midi_writes": midi_writes, "audio_copies": audio_copies,
        "added": added, "notes": notes, "bpm": bpm,
    }


def ardour_write(info, run):
    """Write interchange MIDI/audio files and the new .ardour snapshot, then run ardour_edit.check."""
    import xml.etree.ElementTree as ET
    from hypnomix.project import als2ardour as A2A, ardour_edit as AE

    sess_dir = info["src"].parent
    sess_dir_resolved = sess_dir.resolve()
    sess_name = info["sess_name"]
    if info["midi_writes"]:
        midi_dir = _safe_ardour_media_dir(sess_dir, ("interchange", sess_name, "midifiles"))
        if midi_dir is None:
            raise CreateError(f"{info['src'].name}: refusing unsafe session interchange folder {sess_name!r}")
        for _x, dest, smf_notes, len_beats in info["midi_writes"]:
            dest_resolved = dest.resolve()
            if not dest_resolved.is_relative_to(midi_dir) or not dest_resolved.is_relative_to(sess_dir_resolved):
                raise CreateError(f"refusing unsafe MIDI output path {dest.name!r}")
            midi_dir.mkdir(parents=True, exist_ok=True)
            run.outside(f"midifiles - {dest.name}", "mid", dest,
                        lambda p, n=smf_notes, l=len_beats: A2A.write_smf(p, n, l),
                        {"beside": info["src"].name, "in": f"interchange/{sess_name}/midifiles"})
    if info["audio_copies"]:
        audio_dir = _safe_ardour_media_dir(sess_dir, ("interchange", sess_name, "audiofiles"))
        if audio_dir is None:
            raise CreateError(f"{info['src'].name}: refusing unsafe session interchange folder {sess_name!r}")
        for x, dest in info["audio_copies"]:
            dest_resolved = dest.resolve()
            if not dest_resolved.is_relative_to(audio_dir) or not dest_resolved.is_relative_to(sess_dir_resolved):
                raise CreateError(f"refusing unsafe audio output path {dest.name!r}")
            audio_dir.mkdir(parents=True, exist_ok=True)
            run.outside(f"audiofiles - {dest.name}", "wav", dest,
                        lambda p, s=x.path: _copy_new(s, p),
                        {"beside": info["src"].name, "in": f"interchange/{sess_name}/audiofiles"})
    ET.indent(info["root"], space="  ")
    xml_text = ET.tostring(info["root"], encoding="unicode", xml_declaration=True) + "\n"
    _write_new_text(info["path"], xml_text)
    errs = AE.check(info["src"], info["path"], added_tracks=info["added"])
    if errs:
        broken = _free(info["path"].with_name(f"{info['path'].stem} (BROKEN, do not open).ardour"))
        info["path"].replace(broken)
        return False, "; ".join(errs), broken.name
    return True, "structure OK", ""


def ardour_readback(info):
    """Read the written .ardour snapshot back through hypnomix.project.load and verify each added track."""
    from hypnomix import project as PJ
    from hypnomix.ears import midi as EM

    p = PJ.load(info["path"])
    by_name = {t.name: t for t in p.tracks}
    found = [by_name[n] for n in info["added"] if n in by_name]
    out = [(len(found) == len(info["placed"]),
            f"hypnomix's project reader finds {len(found)} new track{'s' if len(found) != 1 else ''}")]
    for x in info["placed"]:
        t = by_name.get(x.track)
        want = x.placed["ardour"]
        c = t.clips[0] if (t is not None and len(t.clips) == 1) else None
        ok = t is not None and t.muted and c is not None
        what = f"'{x.track}': switched off, one region"
        if c is not None:
            ok = ok and abs(c.start - want["start_sec"]) < 0.05 and abs(c.length - want["length_sec"]) < 0.05
            what += f" at {c.start:.3f} s, {c.length:.3f} s long"
            src_file = info["src"].parent / want["file"]
            if x.kind == "mid":
                parsed = EM._parse_smf_notes(src_file, default_bpm=info["bpm"]) if src_file.is_file() else []
                ok = ok and t.kind == "midi" and src_file.is_file() and len(parsed) == want["notes"]
                what += f", {len(parsed)} notes in {src_file.name} (expected {want['notes']})"
            else:
                ok = ok and t.kind == "audio" and src_file.is_file()
                what += f", audio file {'found' if src_file.is_file() else 'NOT found'}"
        out.append((bool(ok), what))
    return out


# ================================================================ the notes for people
def import_text(pieces, song, kind, tm_note):
    """import-notes.txt: where each file belongs and how to bring it in. Plain words."""
    L = ["Where the parts go", "=" * 18, ""]
    for x in pieces:
        if x.kind == "mid":
            if x.bar0 is not None:
                L.append(f"{x.copy_name}: MIDI, {_bar_text(x.bar0, x.bar1)} ({x.n_notes} notes in the part '{x.part.name or x.role}'). "
                         f"Its notes sit at their own bars: put the file at the very start of the song (bar 1).")
            else:
                L.append(f"{x.copy_name}: MIDI, {x.n_notes} notes in the part '{x.part.name or x.role}'. Put the file at the very start of "
                         f"the song (bar 1): its notes sit at their own bars.")
        else:
            at = f"bar {x.at_bar}" if x.at_bar else (f"{x.sec0:g} seconds" if x.sec0 else "the very start of the song (second 0)")
            L.append(f"{x.copy_name}: audio, {x.seconds:.2f} s. Its first sample belongs at {at}"
                     + (" (it is a sketch, not your instrument)" if x.sketch else "") + ".")
    L += ["", "How to bring them in", "-" * 20,
          "A MIDI file carries the lead sheet's tempo. When you import it into a song that already has its tempo, say no to importing the "
          "tempo (or the tempo map), so your song's own tempo stays.",
          "Audio: drag the file onto a new audio track and put its start where this page says. Landing the part never changes your song: "
          "make a new track for each file and keep the old ones until you have listened.", ""]
    L += ["HypnoDAW: Session > Import (Ctrl+I), choose the files, Add files: as new tracks, Insert at: Session start for a MIDI file; for audio "
          "choose Playhead after putting the playhead at the bar named above, or drag the region to the bar afterwards. MIDI imports as a "
          "MIDI track: put an instrument on it.",
          "REAPER: Insert > Media file... with the cursor at the bar named above (Options > Preferences > Media can ask about tempo). "
          "land can also write a new project with these as muted tracks BESIDE your project: give --song the .rpp. With only a lead "
          "sheet (no song) it writes a new project made from the sheet, with these on ordinary tracks.",
          "Live: drag the file from your computer's file browser onto a new track in the Arrangement at the bar named above. land can also write a new set: "
          "give --song the .als.", ""]
    if tm_note:
        L += [tm_note, ""]
    L += ["Nothing here was judged by ear. Listen before you keep a part."]
    return "\n".join(L) + "\n"


# ================================================================ the report
def _skipped_groups(skipped):
    """[(track names, first piece, why, number of parts)]: the parts that are one file and could not be placed for one reason
    (the voices of a stack, say) are one entry, in the order they came."""
    groups = {}
    for x, w in skipped:
        key = (x.copy_name, x.kind, w)
        if key not in groups:
            groups[key] = [[], x, w]
        groups[key][0].append(x.track)
    return [(t, x, w, len(t)) for t, x, w in groups.values()]


def _track_range(tracks):
    """'choir voice 1-4' for tracks that differ only in a number ('choir voice 1 (hypnomix)', ...), else the names in a row."""
    if len(tracks) == 1:
        return tracks[0]
    ms = [re.match(r"^(.*?\D)(\d+)( \([^)]*\))?$", t) for t in tracks]
    if all(ms) and len({(m.group(1), m.group(3)) for m in ms}) == 1:
        return f"{ms[0].group(1)}{_ranges(sorted(int(m.group(2)) for m in ms))}{ms[0].group(3) or ''}"
    return ", ".join(tracks)


def _table(pieces, lost=None):
    """The part-by-part table. `lost` {id(piece): what it is not in}: those rows say so at their end."""
    rows = []
    for i, x in enumerate(pieces, 1):
        if x.kind == "mid":
            where = (f"{_bar_text(x.bar0, x.bar1)}, {x.sec0:.2f}-{x.sec1:.2f} s" if x.bar0 else "bars unknown")
            what = f"MIDI, {x.n_notes} note{'s' if x.n_notes != 1 else ''}"
        else:
            where = (f"from {x.sec0:.2f} s" + (f" (bar {x.at_bar})" if x.at_bar else "") + (f", {_bar_text(x.bar0, x.bar1)}" if x.bar0 else "")
                     if x.sec0 is not None else "position unknown")
            what = f"audio, {x.seconds:.2f} s" + (" (sketch)" if x.sketch else "")
        take = f"take {x.take}" if x.take is not None else "file"
        if lost and id(x) in lost:
            where += f"  [NOT in {lost[id(x)]}]"
        rows.append((str(i), x.track, f"{take} of {x.tool}" if x.tool else take, what, where))
    w = [max(len(r[k]) for r in rows) for k in range(5)]
    return [f"  {r[0]:>{w[0]}}  {r[1]:<{w[1]}}  {r[2]:<{w[2]}}  {r[3]:<{w[3]}}  {r[4]}" for r in rows]


def _song_of(a, sheet, sheet_path, run):
    """(path or None, how)."""
    if a.song:
        p = Path(a.song).expanduser()
        if not p.exists():
            raise CreateError(f"can't find the song '{p.name}': give a Live set, a REAPER project, a HypnoDAW session, or leave --song out")
        return p, "given"
    if sheet is not None:
        src = sheet.get("source") or {}
        raw = src.get("path")
        if raw and (src.get("kind") == "midi" or Path(str(raw)).suffix.lower() in (".mid", ".midi")):
            raw = None                                       # a sheet read from a MIDI file names no song to land into
        if raw:
            q = Path(raw).expanduser()
            for cand in ([q] if q.is_absolute() else [sheet_path.parent / q, q]):
                if cand.exists():
                    return cand, "named by the lead sheet"
    return None, ""


def to_session(daw, to):
    """Whether --to asks for a session of this DAW to be written."""
    return to in ("auto", daw)


def _daw_of(song):
    from hypnomix import project
    if song is None:
        return "none"
    p = Path(song)
    k = project.daw_of(p)
    if k:
        return k
    return "other"


def main(argv=None):
    ap = O.parser("land", __doc__, PARAMS, PRESETS, takes=1, group="Settings",
                  unused=("seed", "takes", "lock", "float"))            # land copies audio as it is and writes none of its own
    ap.add_argument("inputs", nargs="+", metavar="TAKE", help="a MIDI file, an audio file, or the folder a Workshop tool wrote with --out")
    ap.add_argument("--song", default=None, metavar="PATH", help="the song: a Live set (.als), a REAPER project (.rpp), a HypnoDAW session, "
                                                                 "or any folder or audio file; default: the one the lead sheet names")
    from hypnomix.session import liveversion as LV
    LV.add_force_flag(ap)
    for act in ap._actions:                                       # --seed, --takes and --lock are refused and left out of -h by out.UNUSED
        if act.dest == "draft":
            act.help = "(not needed by land: it reads only the lead sheet's bar lines and tempo, never its chords)"
    a = ap.parse_args(argv)
    values = P.resolve(a, PARAMS, PRESETS)
    if str(a.lock or "").strip():
        raise CreateError("land takes no --lock: it puts a part where you work exactly as it is")
    run = _LandRun("land", values, a.out, a.seed, 1, [], a.json, a.sheet, a.draft)
    notes = []

    # ---- the sheet (bars and tempo only)
    sheet = None
    if run.sheet_path is not None:
        run.sheet = sheet = S.load(run.sheet_path)
        run.sheet_hash = S.sheet_hash(sheet)
        if not sheet.get("approved"):
            run.warn("the lead sheet is not approved: land uses only its bar lines and tempo (never its chords), so check that those match your song")

    # ---- the song and the map of its bars
    song, how = _song_of(a, sheet, run.sheet_path, run)
    daw = _daw_of(song)
    if song is not None and daw == "other" and Path(song).is_file() and Path(song).suffix.lower() not in AUDIO_EXT:
        raise CreateError(f"{Path(song).name}: not a Live set, a REAPER project, a HypnoDAW session, or an audio file")
    to = "ardour" if values["to"] == "hypnodaw" else values["to"]
    from_nothing = song is None and sheet is not None and to_session("reaper", to)        # a new project from the sheet alone
    if to in ("reaper", "live", "ardour") and daw != to and not (from_nothing and to == "reaper"):
        want_label = {"reaper": "REAPER project (.rpp)", "live": "Live set (.als)", "ardour": "HypnoDAW session (.ardour)"}[to]
        raise CreateError(f"--to {values['to']} needs --song to be a {want_label}"
                          + (f", but it is {Path(song).name}" if song is not None else "")
                          + (" (or, for REAPER, a lead sheet with no song: land then makes a new project from the sheet)"
                             if to == "reaper" and song is None else ""))
    tm, tm_note, tm_song = None, "", None
    if sheet is not None:
        tm = S.timemap(sheet)
        if song is not None and daw in ("reaper", "live", "ardour"):         # is the song's own grid the sheet's?
            label = {"reaper": "project", "live": "set", "ardour": "session"}[daw]
            try:
                tm_song = TimeMap.from_source(song)
                notes += grid_differences(tm, tm_song, len(sheet["bars"]), label, sheet)
                notes += [n for n in tm_song.notes if "quarter notes" in n]      # what was assumed about a bar of x/8
            except CreateError as e:
                notes.append(f"the {label}'s own bars could not be read to compare with the lead sheet's ({e})")
    elif song is not None and daw in ("reaper", "live", "ardour"):
        try:
            tm = TimeMap.from_source(song)
            tm_note = ("No lead sheet was given, so the song's bars and tempo are read from " + Path(song).name
                       + (" (a steady tempo: a tempo map in it is ignored)" if daw == "ardour" else "") + ".")
            notes.append(tm_note)
            notes += list(tm.notes)
        except CreateError as e:
            if daw in ("reaper", "live"):
                raise
            notes.append(f"the song's bars could not be read from {Path(song).name} ({e}): only the files are made")
    if tm is None:
        notes.append("no lead sheet and no song: the files and the import notes are made, with no bar positions (give --sheet or --song to "
                     "place parts on the song's bars and to write a session)")

    # ---- the parts
    pieces = collect(a.inputs, values, notes)
    taken, loaded = [], None
    if daw == "reaper" and to_session("reaper", to):
        from hypnomix.project import rpp
        try:
            loaded = rpp.load(song)
        except (ValueError, OSError) as e:
            raise CreateError(f"can't read '{Path(song).name}' as a REAPER project: {e}")
        taken = [t.get("NAME", default="") or "" for t in loaded.chunks("TRACK")]
    elif daw == "live" and to_session("live", to):
        from hypnomix.session import automation as aa
        try:
            loaded = aa.load(song)
        except Exception as e:
            raise CreateError(f"can't read '{Path(song).name}' as a Live set: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
        taken = [_tname(t) for t in loaded.getroot().find(".//Tracks")]
    elif daw == "ardour" and to_session("ardour", to):
        from hypnomix import project as PJ
        orig_ard = PJ.ardour_session(song) or Path(song)
        try:
            loaded = PJ.load(orig_ard)
        except Exception as e:
            raise CreateError(f"can't read '{Path(song).name}' as a HypnoDAW session: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
        taken = [t.name for t in loaded.tracks]
    name_pieces(pieces, values, taken)
    plan(pieces, tm, values, sheet, notes)
    file_names(pieces)
    for n in notes:
        run.warn(n)

    do_reaper = daw == "reaper" and to in ("auto", "reaper") and tm is not None
    do_live = daw == "live" and to in ("auto", "live") and tm is not None
    do_ardour = daw == "ardour" and to in ("auto", "ardour") and tm is not None
    do_new = from_nothing and tm is not None

    # ---- plan the sessions in memory FIRST: a refusal (a newer Live, a project that fails its own check) happens before anything is written,
    # and the report can say, before anything is written, which parts a session cannot take
    sessions = {}
    reaper_info = live_info = ardour_info = new_info = facts = None
    if do_new:
        new_info = reaper_new_plan(pieces, tm, sheet, str(sheet.get("name") or "song"))
        for n in new_info["notes"]:
            run.warn(n)
        facts, _ = reaper_verify_new(new_info)
        sessions["reaper"] = {"file": new_info["path"].name, "new": True, "tracks": len(new_info["placed"]),
                              "skipped": [{"part": x.track, "file": x.copy_name, "why": w} for x, w in new_info["skipped"]], "checks": []}
        for ok, text in facts:
            sessions["reaper"]["checks"].append({"ok": ok, "what": text})
            if not ok:
                raise CreateError(f"the new REAPER project failed its own check ({text}): nothing was written. Please report this.")
        if new_info["drift"][0] > 5.0:
            run.warn(f"the new project's bar lines are up to {new_info['drift'][0]:.1f} ms from the lead sheet's (at bar {new_info['drift'][1]}): "
                     f"the sheet's tempo moves in a way a project's tempo points follow only approximately")
        if not new_info["placed"]:
            run.warn("nothing could be placed in a new REAPER project, so no project was written")
    if do_reaper:
        reaper_info = reaper_plan(song, pieces, tm, run, loaded, quiet_drift=any("bar lines are up to" in n for n in notes))
        for n in reaper_info["notes"]:
            run.warn(n)
        facts, _ = reaper_verify(reaper_info)
        sessions["reaper"] = {"file": reaper_info["path"].name, "tracks": len(reaper_info["placed"]),
                              "skipped": [{"part": x.track, "file": x.copy_name, "why": w} for x, w in reaper_info["skipped"]], "checks": []}
        for ok, text in facts:
            sessions["reaper"]["checks"].append({"ok": ok, "what": text})
            if not ok:
                raise CreateError(f"the new REAPER project failed its own check ({text}): nothing was written. Please report this.")
        if not reaper_info["placed"]:
            run.warn("nothing could be placed in the REAPER project, so no project was written")
    if do_live:
        live_info = live_plan(song, pieces, tm, run, loaded, tm_song if tm_song is not None else (tm if sheet is None else None))
        sessions["live"] = {"file": live_info["path"].name, "tracks": len(live_info["placed"]),
                            "skipped": [{"part": x.track, "file": x.copy_name, "why": w} for x, w in live_info["skipped"]], "checks": [],
                            "opened_in_live": False}
        if not live_info["placed"]:
            run.warn("nothing could be placed in the Live set, so no set was written")
    if do_ardour:
        ardour_info = ardour_plan(song, pieces, tm, run, loaded)
        sessions["ardour"] = {"file": ardour_info["path"].name, "tracks": len(ardour_info["placed"]),
                              "skipped": [{"part": x.track, "file": x.copy_name, "why": w} for x, w in ardour_info["skipped"]], "checks": []}
        if not ardour_info["placed"]:
            run.warn("nothing could be placed in the HypnoDAW session, so no snapshot was written")

    # ---- say what it is (the session's place first: it is the one thing land writes outside --out)
    run.title(f"{len(pieces)} part{'s' if len(pieces) != 1 else ''}" + (f" for {Path(song).name}" if song is not None else ""))
    for info, what, extra in ((reaper_info, "REAPER project", ""),
                              (live_info, "Live set", " (its audio goes in Samples/Imported beside it)"),
                              (ardour_info, "HypnoDAW session snapshot", " (its media goes in interchange/ inside the session folder)")):
        if info is not None and info["placed"]:
            run.say(f"The new {what} is written BESIDE the original, not in --out: {Path(info['path']).resolve()}{extra}. This is the one place land writes "
                    f"outside --out; it is never written over anything (a name that exists gets the next free number).")
    if new_info is not None and new_info["placed"]:
        run.say(f"A NEW REAPER project is made from the lead sheet alone (there is no song): {new_info['path'].name}, in the folder "
                f"{'' if run.writing else 'that --out makes (land-<n>) '}with the parts' files. Nothing is written beside any original.")
    lost = {id(x): "the REAPER project" for info, w in ((reaper_info, "REAPER project"), (new_info, "new REAPER project")) if info is not None
            for x, _ in info["skipped"]}
    lost.update({id(x): "the Live set" for x, _ in (live_info["skipped"] if live_info is not None else [])})
    lost.update({id(x): "the HypnoDAW session" for x, _ in (ardour_info["skipped"] if ardour_info is not None else [])})
    run.say("Parts")
    for l in _table(pieces, lost):
        run.say(l)
    if song is not None:
        run.say(f"Song: {Path(song).name} ({ {'reaper': 'a REAPER project', 'live': 'a Live set', 'ardour': 'a HypnoDAW session', 'other': 'files'}.get(daw, daw)}"
                f", {how})")
    if lost:
        run.say(f"NOT placed: {len(lost)} of {len(pieces)} parts are not in the session (marked above; each one's file is landed and "
                f"listed under 'Not placed' below, so none is lost).")

    # ---- the files target (always)
    done_copy = set()
    for i, x in enumerate(pieces, 1):
        if x.copy_name in done_copy:
            continue
        done_copy.add(x.copy_name)
        run.landed[x.copy_name] = {"copied_from": x.path.name, "tool": x.tool or None, "take": x.take,
                                   "how": x.how, "source_provenance": x.prov,
                                   "sketch": x.sketch, "placed": {"bar": x.bar0, "seconds": x.sec0} if x.sec0 is not None else None}
        detail = {"from": x.path.name}
        if x.kind == "mid":
            detail["notes"] = sum(p.n_notes for p in pieces if p.path == x.path)
        else:
            detail["seconds"] = round(x.seconds, 3)
        run._write(x.copy_name, "mid" if x.kind == "mid" else "wav", i, O.file_hash(x.path), detail,
                   lambda p, s=x.path: _copy_new(s, p))
    run.write_text("import-notes.txt", import_text(pieces, song, daw, tm_note), holds="where each file belongs and how to bring it in", encoding="utf-8")

    # ---- a project from nothing: written into the run's own folder, beside the copies of the audio it plays
    if new_info is not None and new_info["placed"]:
        path = run._write(new_info["path"].name, "rpp", None, O.text_hash(new_info["text"]),
                          {"new tracks": len(new_info["placed"]), "from": "the lead sheet alone", "muted": False,
                           "markers": new_info["markers"]},
                          lambda p: _write_new_text(p, new_info["text"]))
        if run.writing:
            new_info["path"] = path
            rb = reaper_readback(new_info, path)
            sessions["reaper"]["read_back"] = [{"ok": ok, "what": t} for ok, t in rb]
            for ok, t in rb:
                if not ok:
                    raise CreateError(f"the REAPER project that was written does not read back as planned ({t}): the file is "
                                      f"{path.name} in {path.parent.name}; please report this")
    # ---- REAPER: the audio beside the new project, then the project, then the read-back of what was written
    if reaper_info is not None and reaper_info["placed"]:
        for x, dest in reaper_info["copies"]:
            run.outside(f"{PARTS_FOLDER} - {dest.name}", "wav", dest, lambda p, s=x.path: _copy_new_mk(s, p),
                        {"beside": Path(song).name, "in": PARTS_FOLDER})
        run.outside(reaper_info["path"].name, "rpp", reaper_info["path"], lambda p: _write_new_text(p, reaper_info["text"]),
                    {"beside": Path(song).name, "new tracks": len(reaper_info["placed"]), "muted": True})
        if run.writing:
            rb = reaper_readback(reaper_info, reaper_info["path"])
            sessions["reaper"]["read_back"] = [{"ok": ok, "what": t} for ok, t in rb]
            for ok, t in rb:
                if not ok:
                    raise CreateError(f"the REAPER project that was written does not read back as planned ({t}): the file is "
                                      f"{reaper_info['path'].name}; keep your original and please report this")
    # ---- Live: the audio into Samples/Imported, then the set with its structure check
    if live_info is not None and live_info["placed"]:
        if run.writing:
            ok, text, err = live_write(live_info, run)
            sessions["live"]["checks"].append({"ok": ok, "what": "the structure check (hypnomix check) on the new set",
                                               "output": text.strip().splitlines()[-3:]})
            if err:
                raise CreateError(err)
            if not ok:
                raise CreateError("the new Live set failed its structure check and was renamed '(BROKEN, do not open)': keep your "
                                  "original and please report this. " + " ".join(text.strip().splitlines()[-4:]))
            rb = live_readback(live_info)
            sessions["live"]["read_back"] = [{"ok": ok2, "what": t} for ok2, t in rb]
            for ok2, t in rb:
                if not ok2:
                    raise CreateError(f"the Live set that was written does not read back as planned ({t}): the file is "
                                      f"{live_info['path'].name}; keep your original and please report this")
            run._record(live_info["path"].name, "als", None, O.file_hash(live_info["path"]),
                        {"beside": Path(song).name, "new tracks": len(live_info["placed"]), "switched off": True}, live_info["path"])
            O._write_json_file(run.folder() / (live_info["path"].name + ".prov.json"),
                               run._prov(live_info["path"].name, None, O.file_hash(live_info["path"]), "als"))
        else:
            for x, dest, *_ in live_info["copies"]:
                run.outside(f"Samples-Imported - {dest.name}", "wav", dest, None, {"beside": Path(song).name, "in": "Samples/Imported"})
            run.outside(live_info["path"].name, "als", live_info["path"], None,
                        {"beside": Path(song).name, "new tracks": len(live_info["placed"]), "switched off": True})
    # ---- HypnoDAW (.ardour): interchange media + new snapshot with structure check + read-back
    if ardour_info is not None and ardour_info["placed"]:
        if run.writing:
            ok, detail, broken_name = ardour_write(ardour_info, run)
            sessions["ardour"]["checks"].append({"ok": ok, "what": "the structure check (ardour_edit.check) on the new snapshot",
                                                 "detail": detail})
            if not ok:
                raise CreateError(f"the new HypnoDAW snapshot failed its structure check ({detail}) and was renamed '{broken_name}': "
                                  "keep your original and please report this")
            rb = ardour_readback(ardour_info)
            sessions["ardour"]["read_back"] = [{"ok": ok2, "what": t} for ok2, t in rb]
            for ok2, t in rb:
                if not ok2:
                    raise CreateError(f"the HypnoDAW snapshot that was written does not read back as planned ({t}): the file is "
                                      f"{ardour_info['path'].name}; keep your original and please report this")
            run._record(ardour_info["path"].name, "ardour", None, O.file_hash(ardour_info["path"]),
                        {"beside": ardour_info["src"].name, "new tracks": len(ardour_info["placed"]), "switched off": True}, ardour_info["path"])
            O._write_json_file(run.folder() / (ardour_info["path"].name + ".prov.json"),
                               run._prov(ardour_info["path"].name, None, O.file_hash(ardour_info["path"]), "ardour"))
        else:
            for _x, dest, *_ in ardour_info["midi_writes"]:
                run.outside(f"midifiles - {dest.name}", "mid", dest, None,
                            {"beside": ardour_info["src"].name, "in": f"interchange/{ardour_info['sess_name']}/midifiles"})
            for _x, dest in ardour_info["audio_copies"]:
                run.outside(f"audiofiles - {dest.name}", "wav", dest, None,
                            {"beside": ardour_info["src"].name, "in": f"interchange/{ardour_info['sess_name']}/audiofiles"})
            run.outside(ardour_info["path"].name, "ardour", ardour_info["path"], None,
                        {"beside": ardour_info["src"].name, "new tracks": len(ardour_info["placed"]), "switched off": True})
    # ---- the sentences for people
    sess_lines = []
    if new_info and new_info["placed"]:
        sess_lines.append(f"REAPER: a NEW project {new_info['path'].name}" + (f" ({new_info['path']})" if run.writing else "")
                          + f", made from the lead sheet alone: {_meter_text(new_info['num'], new_info['den'])}, {new_info['tempo'].describe()}, "
                          f"{new_info['markers']} section marker{'s' if new_info['markers'] != 1 else ''}, {len(new_info['placed'])} ordinary track"
                          f"{'s' if len(new_info['placed']) != 1 else ''} (not muted)")
        sess_lines.append(f"    its bar lines are within {new_info['drift'][0]:.2f} ms of the lead sheet's (largest, at bar {new_info['drift'][1]})")
        for x in new_info["placed"]:
            sess_lines.append(f"    {x.track}: " + (f"MIDI item, {x.placed['reaper']['notes']} notes, at {x.placed['reaper']['position']:.3f} s"
                                                      if x.kind == "mid" else f"audio item at {x.placed['reaper']['position']:.3f} s from {x.placed['reaper']['file']}"))
        if any(x.kind == "mid" for x in new_info["placed"]):
            sess_lines.append("    (no instrument is on the MIDI tracks: put one on them)")
        for ok, text in facts:
            sess_lines.append(f"    checked{'' if run.writing else ' in memory'}: {text}")
        for r in sessions["reaper"].get("read_back", []):
            sess_lines.append(f"    read back from the file: {r['what']}")
        sess_lines.append("    THE PROJECT HAS NOT BEEN OPENED IN REAPER: its MIDI items use the format read back in REAPER; the tempo "
                          "envelope and the markers are new. Keep your own work until you have opened it.")
    if reaper_info and reaper_info["placed"]:
        sess_lines.append(f"REAPER: {reaper_info['path'].name} beside {Path(song).name}: {len(reaper_info['placed'])} new muted track"
                          f"{'s' if len(reaper_info['placed']) != 1 else ''}, tempo untouched")
        for x in reaper_info["placed"]:
            sess_lines.append(f"    {x.track}: " + (f"MIDI item, {x.placed['reaper']['notes']} notes, at {x.placed['reaper']['position']:.3f} s"
                                                      if x.kind == "mid" else f"audio item at {x.placed['reaper']['position']:.3f} s from {x.placed['reaper']['file']}"))
        if any(x.kind == "mid" for x in reaper_info["placed"]):
            sess_lines.append("    (no instrument is on the MIDI tracks: put one on them)")
        for ok, text in facts:
            sess_lines.append(f"    checked{'' if run.writing else ' in memory'}: {text}")
        for r in sessions["reaper"].get("read_back", []):
            sess_lines.append(f"    read back from the file: {r['what']}")
    if live_info and live_info["placed"]:
        sess_lines.append(f"Live: {live_info['path'].name} beside {Path(song).name}: {len(live_info['placed'])} new switched-off track"
                          f"{'s' if len(live_info['placed']) != 1 else ''}")
        for x in live_info["placed"]:
            sess_lines.append(f"    {x.track}: " + (f"a copy of the MIDI track '{x.placed['live']['from_track']}' with a MIDI clip of "
                                                      f"{x.placed['live']['notes']} notes at beat {x.placed['live']['start_beat']:.3f}"
                                                      if x.kind == "mid" else
                                                      f"a plain audio track with a clip at beat {x.placed['live']['start_beat']:.3f}, file copied "
                                                      f"to {x.placed['live']['file']}"))
        for r in sessions["live"].get("read_back", []):
            sess_lines.append(f"    read back from the file: {r['what']}")
        sess_lines.append("    THE LIVE PATH HAS NOT BEEN OPENED IN LIVE: it is structure-checked"
                          + (" (passed)" if run.writing else " when it is written") + ", but only Live can say it opens. Keep the original until it has.")
    if ardour_info and ardour_info["placed"]:
        sess_lines.append(f"HypnoDAW: {ardour_info['path'].name} beside {ardour_info['src'].name}: {len(ardour_info['placed'])} new switched-off track"
                          f"{'s' if len(ardour_info['placed']) != 1 else ''}")
        for x in ardour_info["placed"]:
            p_a = x.placed["ardour"]
            sess_lines.append(f"    {x.track}: " + (f"MIDI track with {p_a['notes']} notes at {p_a['start_sec']:.3f} s ({p_a['file']})"
                                                    if x.kind == "mid" else
                                                    f"audio track at {p_a['start_sec']:.3f} s ({p_a['file']})"))
        if any(x.kind == "mid" for x in ardour_info["placed"]):
            sess_lines.append("    (no instrument is on the MIDI tracks: load a HypnoDAW instrument on them)")
        for r in sessions["ardour"].get("read_back", []):
            sess_lines.append(f"    read back from the file: {r['what']}")
    if daw in ("reaper", "live", "ardour") and to == "files":
        sess_lines.append("Session: not written (--to files).")
    if daw == "ardour" and ardour_info is None and to != "files":
        sess_lines.append("HypnoDAW: no session is written. Follow import-notes.txt: Session > Import, with each file at the bar it names.")
    if daw == "other" and song is not None:
        sess_lines.append("Only the files are made for this song: import-notes.txt says where each belongs.")
    if song is None and new_info is None:
        sess_lines.append("No song was given" + ("" if sheet is not None else " and no lead sheet") + ": only the files and the import notes are made"
                          + (" (--to files)." if sheet is not None and to == "files" else "."))
    if sess_lines:
        run.say("")
        run.say("Where they go")
        for l in sess_lines:
            run.say("  " + l)
    # ---- what a session could not take: said here in full, never only in the notes
    for info, what, daw_name in ((reaper_info, "the REAPER project", "REAPER"), (new_info, "the new REAPER project", "REAPER"),
                                 (live_info, "the Live set", "Live"), (ardour_info, "the HypnoDAW session", "HypnoDAW")):
        if info is None or not info["skipped"]:
            continue
        where = str(run.folder()) if run.writing else "the land-<n> folder that --out makes"
        total = len(info["placed"]) + len(info["skipped"])
        run.say("")
        run.say(f"Not placed: {len(info['skipped'])} of {total} parts are NOT in {what}")
        groups = _skipped_groups(info["skipped"])           # the voices of one file are one line: the file is named, and dragged, once
        for tracks, x, w, n in groups:
            run.say(f"  {_track_range(tracks)}{f' (one file, {n} voices)' if n > 1 else ''}: "
                    f"{x.kind.replace('mid', 'MIDI').replace('wav', 'audio')}, file '{x.copy_name}' in {where}. Why: {w}")
        mid_files = len({x.copy_name for _t, x, _w, _n in groups if x.kind == "mid"})
        if mid_files:
            run.say(f"  What to do with the .mid file{'s' if mid_files != 1 else ''}: {'their' if mid_files != 1 else 'its'} notes sit at their own bars, so in {daw_name} put "
                    f"{'each' if mid_files != 1 else 'it'} on a MIDI track "
                    f"at the very start of the song (bar 1), and say no if asked to import the file's tempo"
                    + (f" (the set has no MIDI track: make one first, Create > Insert MIDI Track, then drag "
                       f"{'each file' if mid_files != 1 else 'the file'} onto it)"
                       if daw_name == "Live" and any("no MIDI track" in w for _, w in info["skipped"]) else "") + ".")
        if any(x.kind == "wav" for x, _ in info["skipped"]):
            run.say(f"  What to do with the audio files: drag each onto an audio track in {daw_name} where import-notes.txt says "
                    f"(the bar or second its first sample belongs at).")
    return run.finish({"parts": [{"track": x.track, "kind": x.kind, "take": x.take, "tool": x.tool, "file": x.copy_name,
                                  "bars": [x.bar0, x.bar1] if x.bar0 else None, "seconds": [x.sec0, x.sec1] if x.sec0 is not None else None,
                                  "notes": x.n_notes if x.kind == "mid" else None, "sketch": x.sketch,
                                  "placed": x.placed} for x in pieces],
                       "song": str(Path(song).name) if song is not None else None, "daw": daw, "sessions": sessions})


def _copy_new_mk(src, dest):
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    _copy_new(src, dest)


def _write_new_text(path, text):
    """Write a project's text to a name that does not exist (exclusive create), bytes as the project reader writes them."""
    with open(path, "xb") as fh:
        fh.write(text.encode("utf-8", errors="surrogateescape"))


if __name__ == "__main__":
    main()
