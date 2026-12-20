"""hypnomix loopbox: a local shelf of your own loops and one-shots, found, fitted to your song, and started from nothing.

THE SHELF, plainly: loopbox is the one Workshop tool that keeps a file outside --out. The shelf is a small index of loops (their paths and
what was measured), `loopbox/shelf.json` under the hypnomix home, or the file you name with --shelf PATH. Only two things write it:
the `index` verb (that is what it is for; --dry-run writes nothing), and make or from when they write files with --out (they put the
loops they wrote on the shelf; --no-remember keeps them off). With no --out and no index verb nothing is written anywhere: search, fit,
make and from only print. The shelf is only a memory; deleting it loses nothing but the index. loopbox keeps no measurement cache under the home
either: the shelf file is the only thing it writes outside --out.

Usage
  hypnomix loopbox index FOLDER [FOLDER ...]             look at your own loops and remember them on the shelf
  hypnomix loopbox search [filters] [--fits SHEET]       find loops; with --fits, rank them by how well they fit the song
  hypnomix loopbox fit LOOP --sheet SHEET [--bars 9-16]  stretch to the song's tempo, move to its key, place on the bar lines
  hypnomix loopbox make --sheet SHEET [--bars 1-4]       a starter pack of loops made from the song's tempo, key and chords
  hypnomix loopbox from SONG [--sheet SHEET]             cut clean loops out of your own song, where its bars repeat

What each one does
  index   Reads every audio file in the folders (and the folders inside them) and writes down, for each: how long it is, whether it is
          a LOOP or a ONE-SHOT, the ways its length can be a whole number of bars (bars and tempo candidates: a 4-bar loop at 100 BPM
          is also 2 bars at 50 and 8 bars at 200, and all of them are stated; a file that is some bars and then a tail, as exported
          loops often are, is read from where its onsets sit and says so), its key or "no pitch", its role (drums, bass, chords,
          melody, voice, texture, or mix for a whole band; by a plain rule on the spectrum, how steady the pitch is and how often it hits),
          its loudness, and a small fingerprint so loops can be compared. Anything the index noticed about a file's length (a name that
          states a tempo its length does not support, a tail) is printed under its line. A tempo in the file's name ("120bpm") is believed when the length agrees. The
          shelf is one small file under the hypnomix home (loopbox/shelf.json); it is only a memory, rebuilt by indexing again.
          Run it again any time: unchanged files are skipped, a file that was moved is found again by its content (not measured again),
          a file that is gone stays on the shelf marked missing (--prune forgets it). --dry-run looks and reports without remembering.
  search  Filters: --role, --kind, --bpm-min/--bpm-max (any tempo candidate counts), --key "A minor" (that key, its relative key, and
          loops with no pitch), --bars 4 or 2-4, --name words, --like LOOP (sounds like). With --fits SHEET each loop gets a score
          out of 100 and the reason in words: how far its tempo is from the song's (the nearest way of reading its length), how far
          its key is (no pitch fits any key), and whether the song already has that role.
  fit     Takes the loop at the bar count and tempo you name (--loop-bars, --loop-bpm) or the reading nearest the song's tempo, moves it
          into the song's key (--no-pitch to leave it, --loop-key to correct the key it found, --max-shift to limit the move),
          stretches each repeat to exactly the length of its bars in the song (a moving tempo too), cuts to whole bars, and writes
            NAME-fit.wav     one repeat, exactly the length of its bars in the song
            NAME-placed.wav  the repeats on the song's bar lines over --bars, silent before them, so it lines up with your mix sample
                             for sample (the file `hear` plays; --hear makes that audition set at once)
          The stretch and the pitch move use Rubber Band when it is installed; if not, a lower-quality built-in method is used and the
          report says so. The loop keeps its own loudness: it is brought back to the loop's level after the stretch, and where that would
          push the true peak over -1 dBTP the report says how many dB were taken off again.
  make    A starter pack for someone with no loops: drum loops in several styles (through the drum generator), bass loops, chord loops
          and arpeggio loops, made by hypnomix's own synth for the tempo, key and chords of the bars you name (in any meter the drum
          generator knows: 4/4, 3/4, 6/8, 5/4, 7/8 and 12/8; a song in another meter gets bass, chords and arpeggios and the report
          says why it has no drums), each an exact whole
          number of bars that wraps without a seam. Each comes with its notes as a MIDI file. Nothing is downloaded, nothing is
          bundled, no model. --kinds and --styles choose what; --takes makes more variants of each: a take is a different pattern (the
          rhythm, the voicing or order of the notes, the octave) chosen from the seed, always in the chord under it, and a take that
          comes out the same sound as an earlier one is not written again.
  from    Finds the runs of whole bars in your own song whose audio comes round again (--similarity), per section, and cuts the clean
          instance (the one with the least singing under it) on the bar lines. A repeat is a separate span inside one section (it never
          overlaps another or runs across a section line), and a loop is named for the section its bars were cut from. With the lead sheet's stems it cuts each stem as a
          loop of its own. Bar lines and sections come from --sheet; without one they are found in the audio and the whole song
          counts as one section.

Options can come before, between or after the loops and folders (hypnomix loopbox fit --sheet SHEET LOOP.wav works). An option an action
does not use is named in the notes and ignored, never silently.

Report first. Without --out, fit, make and from print what they would make and write nothing. With --out DIR they write NEW files
only, in DIR/loopbox-<n>/, each with a .prov.json beside it and a manifest.json, and never over a file. The loops make and from write
are put on the shelf (--no-remember keeps them off); the files fit writes are not (they are placed in one song: run index on the folder
if you want them found again). index and search write nothing next to your loops; index writes only the shelf.

Feel. Loops made by `make` take the song's own measured habits (timing by slot, swing, looseness) for the roles the sheet measured, plus
white jitter (60 percent of the song's own looseness, never above 8 ms: the same as `part`); for a role it did not measure it says so and
uses small stated defaults (every offset 0, 3 ms of jitter, of which 60 percent is added). Nothing is quantised, no slow drift is added, and a loop of yours is never changed in its timing except
by the stretch that fits it to the song.

Safety. Every file written has a true peak at or under -1 dBTP, exact lengths in samples, and a 1 ms equal-power fade where a cut would
click. The same seed gives the same files. A loop that is not at its place any more (moved or deleted) is named plainly.

Checked by measurement: lengths, bars and tempo candidates, key evidence, loudness, placement on the bar lines, true peak. Nothing here is
judged by ear: whether a loop is good, or fits your song's feel, is for you.

Standard options: --out, --seed, --takes (make only; default 1 because a pack is already many loops), --json, --sheet, --draft.
"""
import contextlib
import copy
import io
import json
import math
import os
import re
import sys
import warnings
from pathlib import Path

import numpy as np

from hypnomix.core import atomic, dsp
from hypnomix.create import CreateError, audio, notes as N, out as O, params as P, rng as R, sheet as S, synth

ACTIONS = ("index", "search", "fit", "make", "from")
ROLES = ("drums", "bass", "chords", "melody", "voice", "texture")
ALL_ROLES = ROLES + ("mix",)
AUDIO_EXT = (".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".ogg")
ANALYSIS_VERSION = 2                # 2: roles for chords over a low line and busy drums, tails after the last bar; a shelf of version 1 is measured again
SHELF_VERSION = 1
SR_A = 22050                       # the rate the analysis works at
HOP = 512
NMEL = 24
MAX_SECONDS = 90.0                 # a longer file is a song, not a loop (use `from`)
BAR_COUNTS = (1, 2, 3, 4, 6, 8, 12, 16, 24, 32)
POWER_BARS = (1, 2, 4, 8, 16, 32)
BPM_LO, BPM_HI = 50.0, 210.0       # the tempos a loop's length may mean
CEILING_DB = -1.0
FADE_MS = 1.0                      # the short equal-power fade on a cut edge
MADE_LUFS = -20.0                  # the level the starter loops are brought to (before the -1 dBTP guard)
JITTER_SHARE = 0.6                 # the share of the song's own scatter added as white jitter: the same as part, drums and humanise
SD_CAP_MS = 8.0                    # the most white scatter any tool adds (standard deviation, ms): the same as feel.SD_CAP_MS

PARAMS = {
    "role": P.Param("any", kind="choice", choices=("any",) + ALL_ROLES,
                    help="search: only loops of this role"),
    "kind": P.Param("any", kind="choice", choices=("any", "loop", "oneshot"),
                    help="search: only loops, or only one-shots (with --fits, loops)"),
    "bpm_min": P.Param(0.0, 0.0, 400.0, 1.0, "float", "search: the lowest tempo, any tempo candidate counts (0 = no limit)", unit="BPM"),
    "bpm_max": P.Param(0.0, 0.0, 400.0, 1.0, "float", "search: the highest tempo, any tempo candidate counts (0 = no limit)", unit="BPM"),
    "key": P.Param("", kind="str", help="search: only loops in this key, its relative key, or with no pitch (like 'A minor')"),
    "bars": P.Param("", kind="str", help="search: how many bars the loop is, like 4 or 2-4. fit, make: the song's bars to use, like 9-16 "
                                         "(fit: default the first section, at most 16 bars; make: default bars 1-4)"),
    "name": P.Param("", kind="str", help="search: words that must all be in the file name"),
    "limit": P.Param(20, 1, 1000, 1, "int", "search: how many loops to list"),
    "fits": P.Param("", kind="str", help="search: rank by how well each loop fits this lead sheet (the same as --sheet)"),
    "song_bars": P.Param("", kind="str", help="search --fits: judge the fit against these bars of the song, like 9-16 (default the whole song)"),
    "pitched_only": P.Param(False, kind="bool", help="search --key: leave out loops with no pitch"),
    "like": P.Param("", kind="str", help="search: rank by how much each loop sounds like this one (its name or id)"),
    "loop_bars": P.Param(0, 0, 64, 1, "int", "fit: say how many bars the loop is (0 = what the shelf found)", unit="bars"),
    "loop_bpm": P.Param(0.0, 0.0, 400.0, 1.0, "float", "fit: say the loop's tempo (0 = what the shelf found)", unit="BPM"),
    "loop_beats": P.Param(4, 1, 16, 1, "int", "fit: beats in one bar of the loop (4 for 4/4)", unit="beats"),
    "loop_key": P.Param("", kind="str", help="fit: say the loop's key (like 'A minor') instead of the one the shelf found"),
    "pitch": P.Param(True, kind="bool", help="fit: also move the loop into the song's key"),
    "max_shift": P.Param(5, 0, 6, 1, "int", "fit: the most the loop may be moved to reach the key", unit="semitones"),
    "hear": P.Param(False, kind="bool", help="fit: also make the audition set with hear (needs --out and the song's mix)"),
    "song": P.Param("", kind="str", help="fit --hear: the song's mix, when the lead sheet does not name it"),
    "styles": P.Param(4, 0, 16, 1, "int", "make: how many drum styles to make loops in"),
    "kinds": P.Param("drums,bass,chords,arp", kind="str", help="make: which loops to make (any of drums, bass, chords, arp)"),
    "midi": P.Param(True, kind="bool", help="make: also write each loop's notes as a MIDI file"),
    "similarity": P.Param(0.9, 0.5, 0.99, 0.01, "float", "from: how alike two spans of bars must sound to count as the same loop again"),
    "max_bars": P.Param(8, 1, 32, 1, "int", "from: the longest loop to cut", unit="bars"),
    "max_loops": P.Param(12, 1, 200, 1, "int", "from: the most loops to cut"),
    "stems": P.Param(True, kind="bool", help="from: also cut each stem the lead sheet names, as a loop of its own"),
    "remember": P.Param(True, kind="bool", help="make, from: put the loops that are written on the shelf"),
    "dry_run": P.Param(False, kind="bool", help="index: look and report, remember nothing"),
    "prune": P.Param(False, kind="bool", help="index: forget loops whose files are gone from the folders looked at"),
    "recurse": P.Param(True, kind="bool", help="index: also look in the folders inside the folders"),
    "shelf": P.Param("", kind="str", help="the shelf file (default: loopbox/shelf.json under the hypnomix home)"),
}
SHOWN = {
    "index": ("recurse", "prune", "dry_run", "shelf"),
    "search": ("role", "kind", "bpm_min", "bpm_max", "key", "bars", "name", "limit", "fits", "song_bars", "pitched_only", "like", "shelf"),
    "fit": ("bars", "loop_bars", "loop_bpm", "loop_beats", "loop_key", "pitch", "max_shift", "hear", "song", "shelf"),
    "make": ("bars", "styles", "kinds", "midi", "remember", "shelf"),
    "from": ("similarity", "max_bars", "max_loops", "stems", "remember", "shelf"),
}


class _Shown(dict):
    """Only the settings that matter to the action, with the same .report() the report prints under 'Settings'."""

    def __init__(self, values, names):
        super().__init__({k: values[k] for k in names})
        self._values, self._names = values, names

    def report(self):
        return self._values.report(only=self._names)


# ================================================================ small helpers
def _plain(x):
    return O._plain(x)


def _say_progress(text, quiet):
    if not quiet:
        print(text, file=sys.stderr, flush=True)


def _lufs(y, sr):
    y = np.asarray(y, np.float64)
    if len(y) < int(0.4 * sr):
        r = float(np.sqrt(np.mean(y * y))) if y.size else 0.0
        return 20.0 * math.log10(r + 1e-9)
    return float(dsp.lufs(y, sr))


def _db(x):
    return 20.0 * math.log10(max(float(x), 1e-9))


def _bars_word(n):
    return f"{n} bar" + ("" if n == 1 else "s")


def _bars_span(b0, n):
    return f"bar {b0}" if n == 1 else f"bars {b0}-{b0 + n - 1}"


def _fmt_bpm(x):
    return f"{x:.1f}".rstrip("0").rstrip(".") if abs(x - round(x)) > 0.05 else f"{int(round(x))}"


def _safe(text):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(text)).strip("-._") or "loop"


def parse_range(text, what):
    """'9-16' -> (9, 16); '4' -> (4, 4); '' -> None."""
    t = str(text or "").strip()
    if not t:
        return None
    m = re.match(r"^(\d+)(?:\s*(?:-|to)\s*(\d+))?$", t)
    if not m:
        raise CreateError(f"can't read {what} {t!r} (write it like 9-16, or 9)")
    a = int(m.group(1))
    b = int(m.group(2)) if m.group(2) else a
    if a < 1 or b < a:
        raise CreateError(f"{what} {t!r}: counting starts at 1 and a range goes upward")
    return a, b


# ================================================================ the shelf
def home_dir():
    return atomic.cache_root().parent


def shelf_file(text=""):
    return Path(text).expanduser() if text else home_dir() / "loopbox" / "shelf.json"


def _empty_shelf():
    return {"version": SHELF_VERSION, "entries": {}}


def load_shelf(path):
    """The shelf as {"version", "entries": {path: entry}}. A missing file is an empty shelf. A damaged one ends with one
    sentence (the shelf is only a memory: indexing again rebuilds it)."""
    p = Path(path)
    if not p.exists():
        return _empty_shelf()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("entries"), dict):
            raise ValueError("no entries")
    except (OSError, ValueError) as e:
        raise CreateError(f"the loop shelf {p.name} can't be read ({e}). It is only a memory of what was found: move it aside "
                          f"and run hypnomix loopbox index FOLDER again")
    if int(data.get("version", 0)) > SHELF_VERSION:
        raise CreateError(f"the loop shelf {p.name} was made by a newer hypnomix: update hypnomix, or move the file aside")
    return data


def save_shelf(path, shelf):
    try:
        atomic.write_json(Path(path), _plain(shelf), indent=1, sort_keys=True)
    except OSError as e:
        raise CreateError(f"can't save the loop shelf {Path(path).name}: {e.strerror or e}")


def present(entry):
    return os.path.isfile(entry["path"])


def find_entries(shelf, ref, none_ok=False):
    """The shelf entry a reference means: an exact path (or the end of one, like folder/name.wav), an exact file name, an id, or words of
    the name. Raises when it is more than one, and when it is none (unless none_ok: then None)."""
    ents = list(shelf["entries"].values())
    ref = str(ref).strip()
    if not ref:
        raise CreateError("name a loop")
    rp = str(Path(ref).expanduser())
    hits = [e for e in ents if e["path"] == rp]
    if not hits and (os.sep in ref or "/" in ref):                     # the end of a path: folder/name.wav says which of two
        tail = os.sep + ref.replace("/", os.sep).strip(os.sep)
        hits = [e for e in ents if e["path"].endswith(tail)]
    if not hits:
        hits = [e for e in ents if e["name"].lower() == ref.lower()]
    if not hits:
        hits = [e for e in ents if e["id"] == ref or (len(ref) >= 4 and e["id"].startswith(ref))]
    if not hits:
        words = ref.lower().split()
        hits = [e for e in ents if all(w in e["name"].lower() for w in words)]
    if not hits:
        if none_ok:
            return None
        raise CreateError(f"no loop on the shelf matches {ref!r}: hypnomix loopbox search lists what is there")
    if len(hits) > 1:
        hits.sort(key=lambda e: e["path"])
        if len({e["name"] for e in hits}) == 1:
            where = "; ".join(e["path"] for e in hits[:4]) + ("; ..." if len(hits) > 4 else "")
            raise CreateError(f"{ref!r} is the name of {len(hits)} loops on the shelf, in different folders: {where}. Give the full path (or the end of it, "
                              f"like {Path(hits[0]['path']).parent.name}/{hits[0]['name']}) to say which")
        names = ", ".join(e["name"] for e in hits[:6])
        raise CreateError(f"{ref!r} matches {len(hits)} loops ({names}{', ...' if len(hits) > 6 else ''}): give more of the name, its id (shown in the "
                          f"search list), or a full path")
    return hits[0]


# ================================================================ analysis
def _mono_a(y, sr):
    import librosa
    m = np.asarray(y, np.float32)
    m = m.mean(axis=1) if m.ndim == 2 else m
    if sr != SR_A:
        m = librosa.resample(m, orig_sr=sr, target_sr=SR_A)
    return np.ascontiguousarray(m, dtype=np.float32)


def name_hint(name):
    """A tempo the file's name states ('120bpm', '95 BPM', 'bpm_128') -> float or None."""
    m = re.search(r"(?<![0-9.])(\d{2,3}(?:\.\d+)?)\s*[-_ ]?\s*bpm", name, re.I) or re.search(r"bpm\s*[-_ ]?\s*(\d{2,3}(?:\.\d+)?)", name, re.I)
    if m:
        v = float(m.group(1))
        if 30.0 <= v <= 300.0:
            return v
    return None


def _name_kind(name):
    n = name.lower()
    if re.search(r"one[-_ ]?shot|\bhit\b|\bshot\b", n):
        return "oneshot"
    if re.search(r"\bloop\b|_loop|loop_|-loop|loop-", n):
        return "loop"
    return None


def _mel_env(z):
    import librosa
    S_ = np.abs(librosa.stft(z, n_fft=2048, hop_length=HOP)) ** 2
    mel = librosa.feature.melspectrogram(S=S_, sr=SR_A, n_mels=NMEL, fmax=10000.0)
    mdb = librosa.power_to_db(mel, ref=1.0, top_db=80.0)
    env = librosa.onset.onset_strength(S=mdb, sr=SR_A, hop_length=HOP)
    return S_, mdb, env


def _onset_count(env):
    import librosa
    if len(env) < 4 or float(env.max()) <= 0.0:
        return 0
    fr = librosa.onset.onset_detect(onset_envelope=env, sr=SR_A, hop_length=HOP, backtrack=False)
    return int(len(fr))


def _env_tempo(env):
    import librosa
    if len(env) < 8 or float(env.max()) <= 0.0:
        return None
    try:
        t = librosa.feature.tempo(onset_envelope=env, sr=SR_A, hop_length=HOP, start_bpm=100.0)
        return float(np.atleast_1d(t)[0])
    except Exception:
        return None


def _smooth(env):
    e = np.asarray(env, np.float64)
    return np.convolve(e, [0.25, 0.5, 0.25], mode="same") if len(e) >= 3 else e


def _comb(env, seconds, bpm, beats=4, smooth=None, off=0.0):
    """How much more onset energy sits on the quarter-note grid of this tempo (the first beat at the start of the file) than
    elsewhere (about 1 = none). The onset strength is read between frames, so a tempo a fraction of a percent off scores lower."""
    if len(env) < 8 or float(np.mean(env)) <= 1e-9:
        return 1.0
    fps = SR_A / float(HOP)
    n_beats = int(seconds * bpm / 60.0 + 1e-6)
    if n_beats < 2:
        return 1.0
    e = _smooth(env) if smooth is None else smooth
    pos = np.arange(n_beats) * 60.0 / bpm * fps + off
    pos = pos[pos <= len(e) - 1]
    if len(pos) < 2:
        return 1.0
    return float(np.interp(pos, np.arange(len(e)), e).mean() / (float(e.mean()) + 1e-9))


def _grid_peaks(env, seconds, beats=4, top=6):
    """The tempos on which the file's onsets sit best, scanned finely (0.2 % steps) over the tempos a loop's length may mean:
    -> [(bpm, comb)] best first, peaks at least 2 % apart. Used to find a tempo when the length holds a tail after the last bar."""
    if len(env) < 16 or float(np.mean(env)) <= 1e-9:
        return []
    e = _smooth(env)
    n = int(math.log(BPM_HI / BPM_LO) / 0.002) + 1
    bpms = BPM_LO * np.exp(np.arange(n) * 0.002)
    sc = np.array([_comb(env, seconds, float(b), beats, e) for b in bpms])
    peaks = []
    for i in range(1, n - 1):
        if sc[i] >= sc[i - 1] and sc[i] > sc[i + 1] and sc[i] >= 1.4:
            peaks.append((float(sc[i]), float(bpms[i])))
    peaks.sort(reverse=True)
    out_ = []
    for c, b in peaks:
        if all(abs(math.log(b / o)) > 0.02 for o, _ in out_):
            out_.append((b, c))
        if len(out_) >= top:
            break
    refined = []
    for b, c in out_:                                  # the onset strength lags the hit by a frame or two: allow for it
        best = (c, b)
        for f in np.arange(-0.012, 0.0121, 0.0005):
            for off in (0.0, 1.0, 2.0, 3.0):
                v = _comb(env, seconds, b * (1.0 + f), beats, e, off)
                if v > best[0] + 1e-9:
                    best = (v, b * (1.0 + f))
        refined.append((best[1], best[0]))
    return refined


def tempo_candidates(seconds, env, hint=None, beats=4, n_onsets=0):
    """Every way the length can be a whole number of bars at a plausible tempo, most likely first, each with the evidence.
    -> (list of {bars, bpm, share, from, whole}, notes). A tempo the file's name states and an onset tempo are weighed in.
    A file that is some whole bars and then a tail (a reverb or delay ring-out, very common in exported loops) has no whole-bar
    reading at its true tempo, so the onsets are also scanned for the tempo they sit on; a reading that is N whole bars at that
    tempo and then a short tail is offered too (whole False, with the tail's length) and said in the notes."""
    notes = []
    est = _env_tempo(env)
    e_s = _smooth(env)
    cands = []
    for n in BAR_COUNTS:
        bpm = n * beats * 60.0 / seconds
        if not BPM_LO <= bpm <= BPM_HI:
            continue
        prior = math.exp(-0.5 * (math.log(bpm / 105.0) / 0.4) ** 2)
        bp = 1.0 if n in POWER_BARS else 0.35
        bonus = 0.0
        if est:
            r = math.log(bpm / est)
            if abs(r) < 0.05:
                bonus = 1.0
            elif abs(abs(r) - math.log(2.0)) < 0.05:
                bonus = 0.5
        comb_raw = _comb(env, seconds, bpm, beats, e_s)
        score = prior * bp * (0.5 + bonus) * (0.7 + 0.15 * min(2.0, comb_raw))
        src = ["length"]
        if bonus >= 1.0:
            src.append("onsets")
        if hint and abs(bpm - hint) / hint <= 0.03:
            score *= 4.0
            src.append("name")
        combo = max(comb_raw, max(_comb(env, seconds, bpm, beats, e_s, off) for off in (1.0, 2.0, 3.0)))   # the onsets lag the hit by a frame or two
        cands.append({"bars": n, "bpm": round(bpm, 3), "score": score, "from": src, "whole": True, "_comb": combo})
    if hint:
        exact = seconds * hint / (60.0 * beats)
        if not any("name" in c["from"] for c in cands):
            notes.append(f"its name says {hint:g} BPM but its length is {exact:.2f} bars at that tempo, not a whole number")
    best_whole = max([c["_comb"] for c in cands] or [1.0])
    tails, anchor, said = [], None, False
    if n_onsets >= 6 and len(env) > 16:
        prior_of = lambda b: math.exp(-0.5 * (math.log(b / 105.0) / 0.4) ** 2)
        near = lambda a, b: abs(math.log(a / b)) < 0.02
        # a grid that a whole-bar reading of the length already matches as well (a dense pattern of hits sits on many grids) is no evidence
        # of a tail: only a grid that no whole-bar reading comes near is
        explained = lambda p: any(c["_comb"] >= 0.8 * p[1] for c in cands)
        peaks = [p for p in _grid_peaks(env, seconds, beats) if not explained(p)]
        anchor = max(peaks, key=lambda p: p[1] * prior_of(p[0])) if peaks else None
        family = lambda b: any(near(b, anchor[0] * m) for m in (1.0, 2.0, 0.5)) if anchor else False
        for bpm, comb_raw in ([] if anchor is None else [p for p in peaks if family(p[0])]):
            exact = seconds * bpm / (60.0 * beats)
            n = int(math.floor(exact + 1e-6))
            if n not in BAR_COUNTS or not BPM_LO <= bpm <= BPM_HI:
                continue
            bar_sec = beats * 60.0 / bpm
            tail = seconds - n * bar_sec
            if tail < 0.03 * bar_sec or tail > min(2.5, 0.4 * bar_sec) or any(near(bpm, c["bpm"]) for c in cands):
                continue
            if comb_raw < 0.8 * best_whole or comb_raw < 1.5:
                continue
            bp = 1.0 if n in POWER_BARS else 0.35
            score = 0.9 * prior_of(bpm) * bp * (0.5 + (1.0 if near(bpm, anchor[0]) else 0.5)) * (0.7 + 0.15 * min(2.0, comb_raw))
            tails.append({"bars": int(n), "bpm": round(float(bpm), 3), "score": float(score), "from": ["onsets"], "whole": False,
                          "bars_exact": round(float(exact), 3), "tail_sec": round(float(tail), 3), "_comb": float(comb_raw)})
    if tails:
        top_tail = max(t["_comb"] for t in tails)
        cands = [c for c in cands if c["_comb"] >= 0.6 * top_tail or "name" in c["from"]]
        cands += tails
        t0 = max(tails, key=lambda t: t["score"])
        notes.append(f"the onsets sit on the grid of {t0['bpm']:.1f} BPM, which makes the file {t0['bars_exact']:.2f} bars: {_bars_word(t0['bars'])} "
                     f"and then a tail of about {t0['tail_sec']:.2f} s (a ring-out after the last bar). fit uses the first {t0['bars']} whole bars "
                     f"and leaves the tail out; say --loop-bars or --loop-bpm if that is wrong")
    elif est and len(env) > 8 and n_onsets >= 6:                    # a length that is not whole bars at the onsets' own tempo
        if not any(min(abs(math.log(c["bpm"] / est)), abs(abs(math.log(c["bpm"] / est)) - math.log(2.0))) < 0.25 for c in cands) \
                and BPM_LO <= est <= BPM_HI and seconds * est / (60.0 * beats) >= 1.0:
            exact = seconds * est / (60.0 * beats)
            n = int(math.floor(exact + 1e-6))
            cands.append({"bars": n, "bpm": round(est, 3), "score": 0.25, "from": ["onsets"], "whole": False,
                          "bars_exact": round(exact, 3)})
            notes.append(f"its onsets suggest about {est:.0f} BPM, which makes it {exact:.2f} bars: not whole, so a tail or a lead-in is "
                         f"likely (fit uses the first {n} whole bars)")
            said = True
    if not tails and not said and n_onsets >= 6 and len(env) > 16 and cands and best_whole < 1.25 and anchor is not None \
            and anchor[1] >= 1.5:
        notes.append(f"its onsets sit on a steady grid of about {anchor[0]:.0f} BPM, which no whole-bar reading of its length gives: the file may "
                     f"hold a tail after its last bar or a lead-in before its first. Say the tempo with --loop-bpm or the bars with --loop-bars")
    tot = sum(c["score"] for c in cands) or 1.0
    for c in cands:
        c["share"] = round(c["score"] / tot, 3)
        del c["score"]
        c.pop("_comb", None)
    cands.sort(key=lambda c: -c["share"])
    return cands[:5], notes


def _cqt_pc(z, perc):
    """(pitch-class energy, bass energy, per-bin energy) from a constant-Q look at the (harmonic part of the) audio."""
    import librosa
    h = z
    if perc >= 0.12 and len(z) > 4096:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from hypnomix.ears.key import harmonic_whole            # librosa's harmonic part to the last bit, median filters threaded
            h = harmonic_whole(z, margin=3)
    if len(h) < SR_A:
        h = np.concatenate([h, np.zeros(SR_A - len(h), np.float32)])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        C = np.abs(librosa.cqt(h, sr=SR_A, hop_length=2048, fmin=librosa.note_to_hz("C1"), n_bins=84))
    per_bin = C.sum(axis=1)
    pc = np.zeros(12)
    bass = np.zeros(12)
    for b in range(84):
        pc[b % 12] += per_bin[b]
        if b < 24:
            bass[b % 12] += per_bin[b]
    return pc, bass, per_bin


_MODE_NAME = {"major": "major", "minor": "minor"}


def _pitch_track_pc(z):
    """Pitch-class weights of a single low line, from its pitch track (None when no steady pitch was heard)."""
    import librosa
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        f0, voiced, prob = librosa.pyin(z[: SR_A * 40], fmin=30.0, fmax=330.0, sr=SR_A, frame_length=4096, hop_length=HOP)
    ok = voiced & np.isfinite(f0)
    if int(ok.sum()) < 8:
        return None
    midi = np.rint(69.0 + 12.0 * np.log2(f0[ok] / 440.0)).astype(int)
    pc = np.zeros(12)
    for m, w in zip(midi, prob[ok]):
        pc[m % 12] += float(w)
    return pc


def key_of(pc, bass):
    """Key evidence -> dict {tonic, mode, name, conf, scale_root, scale_conf, scale_alts, runner_up, corr} or None for no pitch.
    scale_root is the root of the major scale that holds the same notes (A minor and C major both 0): what moving a loop into a
    song's key needs. Reuses the key finder of hypnomix key (two profile sets, the bass line's vote for the tonic) and adds how
    much of the loop's pitch energy a scale holds, so a scale that leaves out a note the loop plays loses to one that holds it."""
    from hypnomix.ears import key as K
    if float(np.sum(pc)) <= 0:
        return None
    s = K.key_scores(pc)
    corr = float(np.max(s))
    total = s.copy()
    if float(np.sum(bass)) > 0:
        tn = K.tonic_vote(bass, None)
        tn = tn / tn.sum() if tn.sum() > 0 else tn
        for i in range(24):
            total[i] += 1.5 * tn[i % 12]
    p = np.asarray(pc, float) / float(np.sum(pc))
    p = np.maximum(p - 0.02, 0.0)                                     # the faintest pitch classes are leakage, not notes
    hold = np.array([sum(p[(e + d) % 12] for d in (0, 2, 4, 5, 7, 9, 11)) / (float(p.sum()) + 1e-12) for e in range(12)])
    eq = np.array([max(total[e], total[12 + (e + 9) % 12]) for e in range(12)]) + 2.0 * hold
    eo = np.argsort(-eq)
    eq_span = float(eq[eo[0]] - np.median(eq)) + 1e-9
    scale_conf = round(min(1.0, float((eq[eo[0]] - eq[eo[1]]) / eq_span) / 0.24), 2)
    root = int(eo[0])
    maj, mnr = total[root], total[12 + (root + 9) % 12]
    tonic, mode = (root, "major") if maj >= mnr else ((root + 9) % 12, "minor")
    other = mnr if maj >= mnr else maj
    span = float(max(maj, mnr) - np.median(total)) + 1e-9
    conf = round(min(1.0, float((max(maj, mnr) - other) / span) / 0.24), 2)
    alts = [int(e) for e in eo[1:4] if (eq[eo[0]] - eq[e]) / eq_span < 0.3]
    return {"tonic": tonic, "mode": mode, "name": S.key_name(tonic, mode), "conf": conf, "scale_root": root,
            "scale_conf": scale_conf, "scale_alts": alts, "runner_up": S.key_name((root + 9) % 12 if mode == "major" else root,
                                                                                    "minor" if mode == "major" else "major"),
            "corr": round(corr, 3)}


def _fingerprint(mdb, S_, env, z):
    """A small vector (32 numbers) that says what a sound is like, not how loud: 24 band levels (their shape), a rough
    onset rate, the centre of the spectrum, the low and high shares, and the pitch-class mix is NOT in it (that is the key)."""
    import librosa
    band = mdb.mean(axis=1)
    band = (band - band.mean()) / 20.0
    f = librosa.fft_frequencies(sr=SR_A, n_fft=2048)
    tot = float(S_.sum()) + 1e-12
    low = float(S_[f < 150].sum() / tot)
    high = float(S_[f > 5000].sum() / tot)
    cent = float(librosa.feature.spectral_centroid(S=np.sqrt(S_), sr=SR_A).mean()) if S_.size else 0.0
    secs = len(z) / float(SR_A)
    rate = _onset_count(env) / max(secs, 0.05)
    flat = float(np.median(librosa.feature.spectral_flatness(S=np.sqrt(S_) + 1e-9)[0])) if S_.size else 0.0
    peak_env = float(env.std() / (env.mean() + 1e-9)) if len(env) else 0.0
    extra = [math.log1p(rate) / 3.0, cent / 8000.0, low, high, min(flat * 4.0, 1.0), min(peak_env / 3.0, 1.0), min(secs / 20.0, 1.0), 0.0]
    return [round(float(v), 4) for v in list(band) + extra]


def fp_similarity(a, b):
    """0 (unlike) to 1 (alike) from two fingerprints."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    if a.shape != b.shape:
        return 0.0
    d = float(np.linalg.norm(a - b))
    return round(max(0.0, 1.0 - d / 1.6), 4)


HARM_SHARE, HARM_PCS = 0.17, 5       # a loop with this much energy above the bass range, on this many pitch classes, has harmony over its low end
UPPER_BIN = 31                       # the constant-Q bin where "above the bass range" starts (G3, about 196 Hz)


def role_of(F, env_cv, kind="loop", harm=None):
    """The role of a sound from its features (the ones hypnomix/session/names.py measures). The rule, in order:
    sharp hits with little steady tone (percussive share 0.4 or more, and either peaky onsets or, for a dense pattern, a busy
    one: 0.5 or more percussive with two or more onsets a second) -> drums; no steady pitch -> texture; most of the energy under
    150 Hz -> bass, unless there is harmony over the low end (`harm` = the share of pitch energy above the bass range and how many
    pitch classes it holds), which makes it chords, or a mix when it also hits; several notes at once -> chords; a single line
    with sung-vowel movement and no pluck -> voice; any other single line -> melody.  -> (role, reason)"""
    if F is None:
        return "texture", "silent: nothing to judge by"
    perc, voiced = float(F["perc"]), float(F["voiced"])
    poly, low = float(F["chord_notes"]), float(F["low"])
    f0 = F.get("f0")
    busy = perc >= 0.5 and float(F.get("onsets_per_s") or 0.0) >= 2.0 and env_cv >= 1.2
    if perc >= 0.4 and (env_cv >= 2.0 or kind == "oneshot" or busy):
        return "drums", f"sharp hits ({perc:.0%} percussive" + (", peaky onsets)" if kind == "loop" and env_cv >= 2.0 else
                                                                  (", a busy pattern)" if kind == "loop" else ")"))
    if voiced < 0.6 or float(F["flatness"]) > 0.2:
        return "texture", "no steady pitch to follow"
    if low >= 0.4 or (f0 and f0 < 110.0 and low >= 0.2 and poly < 2.5):
        if harm and harm[0] >= HARM_SHARE and harm[1] >= HARM_PCS and kind == "loop":
            if perc >= 0.08:
                return "mix", f"a low line with chords and hits over it ({harm[0]:.0%} of the pitch energy is above the bass range, on {harm[1]} pitch classes)"
            return "chords", f"chords over a low line ({harm[0]:.0%} of the pitch energy is above the bass range, on {harm[1]} pitch classes)"
        return "bass", f"most of its energy is low ({low:.0%} under 150 Hz)"
    if poly >= 2.5:
        return "chords", f"several notes at once ({poly:.1f} on average)"
    if perc < 0.1 and float(F["vowel_move"]) >= 11.5 and float(F.get("decay_db_s") or 0.0) > -9.0:
        return "voice", f"a single line that moves between vowels ({F['vowel_move']})"
    return "melody", "a single pitched line"


def _read_loop(path):
    y, sr = audio.load(path)
    return y, sr


def analyse_audio(y, sr, name, hint_name=None, with_features=True, cache=True):
    """The whole description of one loop or one-shot, from its samples. `y` is (samples, channels). `cache=False` keeps the
    measurement of the sound's features from being remembered under the hypnomix home (a report-first run writes nothing)."""
    seconds = len(y) / float(sr)
    entry = {"seconds": round(seconds, 4), "sr": int(sr), "channels": int(y.shape[1]), "version": ANALYSIS_VERSION}
    if seconds > MAX_SECONDS:
        raise CreateError(f"{name} is {seconds:.0f} s long: that is a song, not a loop (hypnomix loopbox from SONG cuts loops out of one)")
    pk = float(np.max(np.abs(y))) if y.size else 0.0
    entry["peak_db"] = round(_db(pk), 2)
    if pk < 1e-5:
        entry.update({"kind": "oneshot", "kind_why": "silent", "bars": None, "bpm": None, "tempo": [], "tempo_note": "",
                      "key": None, "pitched": False, "note": None, "role": "texture", "role_why": "silent file", "lufs": -120.0,
                      "fp": [0.0] * 32, "silent": True})
        return entry
    z = _mono_a(y, sr)
    S_, mdb, env = _mel_env(z)
    n_on = _onset_count(env)
    hint = name_hint(hint_name if hint_name is not None else name)
    word = _name_kind(name)
    # one-shot or loop
    rms = np.sqrt(np.mean(z.astype(np.float64).reshape(-1)[: len(z) // 512 * 512].reshape(-1, 512) ** 2, axis=1)) if len(z) >= 512 else np.array([0.0])
    tail = float(rms[-max(1, len(rms) // 10):].max())
    tail_db = _db(tail / (float(rms.max()) + 1e-9))
    if word == "oneshot":
        kind, why = "oneshot", "its name says one-shot"
    elif word == "loop" and seconds >= 0.5:
        kind, why = "loop", "its name says loop"
    elif seconds < 0.15:
        kind, why = "oneshot", "under 0.15 s"
    elif seconds < 1.1 and not hint:
        kind, why = "oneshot", "under 1.1 s: too short for a bar at any tempo"
    elif n_on <= 1 and (seconds < 1.5 or (seconds <= 4.0 and tail_db < -25.0)):
        kind, why = "oneshot", "one hit that dies away"
    else:
        kind, why = "loop", f"{seconds:.2f} s with {n_on} onsets"
    entry["kind"], entry["kind_why"] = kind, why
    entry["onsets"] = n_on
    env_cv = float(env.std() / (env.mean() + 1e-9)) if len(env) else 0.0
    entry["env_cv"] = round(env_cv, 3)
    entry["tail_db"] = round(tail_db, 1)
    entry["lufs"] = round(_lufs(y, sr), 2)
    # tempo and bars
    cands, tnotes = ([], [])
    if kind == "loop":
        cands, tnotes = tempo_candidates(seconds, env, hint, 4, n_on)
    entry["tempo"] = cands
    entry["bars"] = cands[0]["bars"] if cands else None
    entry["bpm"] = cands[0]["bpm"] if cands else None
    entry["tempo_note"] = "; ".join(tnotes)
    # features (cached by the audio itself)
    F = None
    if with_features:
        from hypnomix.session import names
        F = names.audio_features(z, SR_A, cache=cache)
    entry["features"] = ({k: (round(float(v), 4) if isinstance(v, (int, float, np.floating)) else v)
                          for k, v in F.items() if k in ("perc", "low", "high", "centroid", "onsets_per_s", "voiced", "f0",
                                                        "vowel_move", "chord_notes", "flatness", "decay_db_s")} if F else None)
    # pitch and key
    perc = float(F["perc"]) if F else 0.0
    pc, bass, per_bin = _cqt_pc(z, perc)
    tot = float(pc.sum()) + 1e-12
    top5 = float(np.sort(pc)[-5:].sum() / tot)
    entry["pc_top5"] = round(top5, 3)
    up = per_bin[UPPER_BIN:]
    up_pc = np.zeros(12)
    for b in range(UPPER_BIN, len(per_bin)):
        up_pc[b % 12] += per_bin[b]
    harm = (float(up.sum() / (per_bin.sum() + 1e-12)), int((up_pc / (up_pc.sum() + 1e-12) > 0.08).sum()))
    entry["harm"] = [round(harm[0], 3), harm[1]]
    role, rwhy = role_of(F, env_cv, kind, harm)
    pitched = role in ("bass", "chords", "melody", "voice", "mix") or (role == "drums" and kind == "oneshot" and bool(F and float(F["voiced"]) >= 0.9))
    if role == "bass":                                # a bass line's pitches are its fundamentals: follow the pitch, not the spectrum
        fpc = _pitch_track_pc(z)
        if fpc is not None:
            pc, bass = fpc, fpc
    elif role in ("chords", "mix") and F and float(F["low"]) >= 0.25 and float(up_pc.sum()) > 0:
        pc = up_pc                                    # harmony over a low line: the notes above the bass range say the scale, the low end the tonic
    key = key_of(pc, bass) if (pitched and kind == "loop") else None
    if key is not None and key["corr"] < 0.35:
        key, pitched = None, False
    entry["pitched"] = bool(pitched)
    entry["key"] = key
    entry["note"] = None
    if kind == "oneshot" and pitched:
        b = int(np.argmax(per_bin))
        entry["note"] = N.pitch_name(24 + b)
        entry["note_pc"] = (24 + b) % 12
    entry["role"], entry["role_why"] = role, rwhy
    entry["fp"] = _fingerprint(mdb, S_, env, z)
    return entry


def analyse_file(path, size=None, mtime_ns=None, file_hash=None, cache=True):
    """Read one file and describe it: the entry the shelf keeps."""
    p = Path(path)
    st = p.stat()
    y, sr = _read_loop(p)
    e = analyse_audio(y, sr, p.name, cache=cache)
    e.update({"path": str(p), "name": p.name, "size": int(st.st_size), "mtime_ns": int(st.st_mtime_ns),
              "hash": file_hash or O.file_hash(p), "source": "file"})
    e["id"] = e["hash"][:8]
    return e


# ================================================================ keys and scales
_MODE_TO_MAJOR = {"major": 0, "minor": 3, "dorian": 10, "mixolydian": 5, "lydian": 7, "phrygian": 8, "locrian": 1}


def scale_root_of(tonic, mode):
    """The root of the major scale that holds the same notes (A minor and C major are both 0, D dorian is 0 too)."""
    return (int(tonic) + _MODE_TO_MAJOR.get(mode, 0)) % 12


def shift_between(loop_root, song_root):
    """The fewest semitones that move a loop's scale onto the song's: -5 .. +6."""
    d = (int(song_root) - int(loop_root)) % 12
    return d - 12 if d > 6 else d


def _pc_in_scale(pc, root):
    return ((int(pc) - int(root)) % 12) in (0, 2, 4, 5, 7, 9, 11)


def _scale_words(root):
    return f"{S.pc_name(root, root in (5, 10, 3, 8, 1, 6))} major / {S.pc_name((root + 9) % 12, root in (5, 10, 3, 8, 1, 6))} minor scale"


def key_text(key):
    if not key:
        return "no pitch"
    return key["name"] + ("" if key.get("conf", 1.0) >= 0.4 else "?")


# ================================================================ describing the song for fitting
def song_facts(sheet, bars=None):
    """What a loop must fit: the tempo, the key's scale, what the song already has. `bars` = (first, last) or None."""
    tm = S.timemap(sheet)
    g = S.grid(sheet)
    n = len(sheet["bars"])
    b0, b1 = bars if bars else (1, n)
    b1 = min(b1, n)
    bpms = [float(tm.bpm_at(g.start(b) + g.length(b) / 2.0)) for b in range(b0, b1 + 1)]
    keys = [S.key_at(sheet, b) for b in range(b0, b1 + 1)]
    roots = [scale_root_of(k["tonic"], k["mode"]) for k in keys]
    top = max(set(roots), key=roots.count)
    k0 = next(k for k, r in zip(keys, roots) if r == top)
    have = set((sheet.get("existing_roles") or {}).keys())
    if any((sheet.get("hits") or {}).get(r) for r in ("kick", "snare", "hat", "other")):
        have.add("drums")
    if (sheet.get("vocal") or {}).get("phrases"):
        have.add("voice")
    return {"bpm": float(np.median(bpms)), "bpm_lo": min(bpms), "bpm_hi": max(bpms), "key": k0, "scale_root": top,
            "keys_change": len(set(roots)) > 1, "have": have, "n_bars": n, "bars": (b0, b1),
            "beats_per_bar": float(np.median([b["beats"] for b in sheet["bars"][b0 - 1:b1]]))}


_ROLE_HAS = {"drums": {"drums", "drum", "kick", "snare", "hat", "perc", "percussion"}, "bass": {"bass"},
             "chords": {"pad", "keys", "chords", "guitar", "pluck", "piano", "strings", "organ"}, "melody": {"lead", "melody", "synth"},
             "voice": {"voice", "vocal", "vocals", "choir"}, "texture": set(), "mix": set()}


def plausible(cands):
    """The ways of reading a length worth fitting with: a whole power-of-two bar count (1, 2, 4, 8 ... so the double and half readings
    of a tempo both stand) and any other count only when the onsets favour it (a 3-bar reading of a 4-bar loop would cut it)."""
    if not cands:
        return []
    top = max(c["share"] for c in cands)
    return [c for c in cands if c["bars"] in POWER_BARS or c["share"] >= 0.6 * top]


def fit_score(entry, song):
    """How well a loop fits a song: (score 0-100, reason words, parts). Tempo (a candidate whose ratio to the song's tempo is
    nearest 1), key (the scale, or no pitch at all) and whether the song already has that role."""
    parts = {}
    why = []
    if entry["kind"] != "loop" or not entry.get("tempo"):
        t = 0.5
        why.append("tempo: no bar count known" if entry["kind"] == "loop" else "tempo: a one-shot has none")
    else:
        best = None
        for c in plausible(entry["tempo"]):
            r = song["bpm"] / c["bpm"]
            d = abs(math.log(r))
            if best is None or d < best[0] - 1e-9:
                best = (d, c, r)
        d, c, r = best
        t = math.exp(-0.5 * (d / 0.2) ** 2)
        how = "no stretch" if d < 0.005 else f"stretch {abs(r - 1) * 100:.0f}% {'faster' if r > 1 else 'slower'}"
        why.append(f"tempo: {c['bars']} bars at {_fmt_bpm(c['bpm'])} BPM, song {_fmt_bpm(song['bpm'])} ({how})")
    parts["tempo"] = round(t, 3)
    key = entry.get("key")
    if not entry.get("pitched") or (not key and not entry.get("note")):
        k = 1.0
        why.append("key: no pitch, goes in any key")
    elif key:
        s = shift_between(key["scale_root"], song["scale_root"])
        k = max(0.05, 1.0 - abs(s) / 6.0) ** 1.5
        if key.get("scale_conf", 1.0) < 0.4:
            k = 0.5 * k + 0.5 * 0.7
        elif key.get("scale_alts"):
            k = 0.85 * k + 0.15 * max(max(0.05, 1.0 - abs(shift_between(a, song["scale_root"])) / 6.0) ** 1.5 for a in key["scale_alts"])
        why.append(f"key: {key_text(key)}, song {song['key']['name']} " + ("(same notes, no shift)" if s == 0 else f"(move {s:+d} semitones)"))
    else:
        k = 1.0 if _pc_in_scale(entry.get("note_pc", 0), song["scale_root"]) else 0.35
        why.append(f"key: one note {entry['note']}, " + ("in the song's scale" if k == 1.0 else "outside the song's scale"))
    parts["key"] = round(k, 3)
    crowd = bool(song["have"] & _ROLE_HAS.get(entry["role"], set()))
    rr = 0.55 if crowd else 1.0
    why.append(f"role: {entry['role']}, " + ("the song already has it" if crowd else "the song has none yet"))
    parts["role"] = rr
    score = 100.0 * (t ** 0.5) * (k ** 0.3) * (rr ** 0.2)
    return round(score, 1), why, parts


# ================================================================ the report helpers
def tempo_text(e):
    if e["kind"] != "loop" or not e.get("tempo"):
        return "-"
    c0 = e["tempo"][0]
    s = f"{c0['bars']} bar{'s' if c0['bars'] != 1 else ''} @ {_fmt_bpm(c0['bpm'])}"
    alts = [c for c in e["tempo"][1:3] if c["share"] >= 0.15][:1]
    if alts:
        s += " (or " + ", ".join(f"{c['bars']}b @ {_fmt_bpm(c['bpm'])}" for c in alts) + ")"
    return s


def entry_line(e, extra=""):
    miss = "" if present(e) else "   [FILE MISSING]"
    return (f"{e['name']:<30.30} {e['kind']:<7} {e['role']:<7} {tempo_text(e):<34.34} {key_text(e.get('key')) if e.get('key') else (e.get('note') or 'no pitch'):<10} "
            f"{e['seconds']:>6.2f}s {e['lufs']:>6.1f} LUFS  {e.get('id', ''):<8}{extra}{miss}")


HEAD = f"{'name':<30} {'kind':<7} {'role':<7} {'tempo (bars @ BPM)':<34} {'key':<10} {'length':>7} {'level':>11}  {'id':<8}"


def _finish_plain(run, extra=None, footer=""):
    """Like Run.finish for the commands that write no creative file (index, search): the same head, notes and JSON, with a footer that
    says what was true here."""
    stream = sys.stdout
    if run.json:
        print(json.dumps(run.summary(extra), indent=1, sort_keys=True), file=stream)
        return run.summary(extra)
    head = f"hypnomix {run.command}" + (f": {run._title}" if run._title else "")
    print(head, file=stream)
    for l in run.lines:
        print(l, file=stream)
    if run.warnings:
        print("Notes:", file=stream)
        for w in run.warnings:
            print(f"  - {w}", file=stream)
    if footer:
        print(footer, file=stream)
    return run.summary(extra)


# ================================================================ index
def _walk(folder, recurse):
    out = []
    root = Path(folder).expanduser()
    if not root.exists():
        raise CreateError(f"the folder '{root}' is not there: check the spelling, or whether the drive is connected")
    if root.is_file():
        return [root] if root.suffix.lower() in AUDIO_EXT else []
    for dirpath, dirnames, filenames in os.walk(str(root)):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fn in sorted(filenames):
            if fn.startswith(".") or Path(fn).suffix.lower() not in AUDIO_EXT:
                continue
            out.append(Path(dirpath) / fn)
        if not recurse:
            break
    return out


def do_index(run, values, shelf_path, folders):
    if not folders:
        raise CreateError("give the folder or folders of loops to look at: hypnomix loopbox index FOLDER...")
    shelf = load_shelf(shelf_path)
    ents = shelf["entries"]
    roots = [str(Path(f).expanduser().resolve()) for f in folders]
    files, listed = [], set()
    for f in folders:
        for p in _walk(f, values["recurse"]):
            rp = p.resolve()
            if rp not in listed:
                listed.add(rp)
                files.append(rp)
    by_hash = {}
    for e in ents.values():
        if e.get("version") == ANALYSIS_VERSION:
            by_hash.setdefault(e["hash"], []).append(e)
    seen = set()
    counts = {"new": 0, "unchanged": 0, "changed": 0, "moved": 0, "copy": 0, "skipped": 0, "unreadable": 0}
    lines = []
    quiet = run.json
    for i, p in enumerate(files, 1):
        key = str(p)
        seen.add(key)
        try:
            st = p.stat()
        except OSError as e:
            counts["unreadable"] += 1
            run.warn(f"can't look at {p.name}: {e.strerror or e}")
            continue
        old = ents.get(key)
        if old and old.get("version") == ANALYSIS_VERSION and old["size"] == st.st_size and old["mtime_ns"] == st.st_mtime_ns:
            counts["unchanged"] += 1
            if old.get("missing"):
                old.pop("missing", None)
            continue
        h = O.file_hash(p)
        twins = [e for e in by_hash.get(h, []) if e["path"] != key and ents.get(e["path"]) is e]
        twin = next((e for e in twins if not os.path.isfile(e["path"])), twins[0] if twins else None)
        if twin is not None:
            e = copy.deepcopy(twin)
            e.update({"path": key, "name": p.name, "size": int(st.st_size), "mtime_ns": int(st.st_mtime_ns)})
            e.pop("missing", None)
            if not os.path.isfile(twin["path"]):
                ents.pop(twin["path"], None)
                counts["moved"] += 1
                lines.append(f"moved      {p.name}  (was {twin['path']})")
            else:
                counts["copy"] += 1
                lines.append(f"copy       {p.name}  (the same sound as {twin['name']} in {Path(twin['path']).parent.name})")
            ents[key] = e
            by_hash.setdefault(h, []).append(e)
            continue
        _say_progress(f"[{i}/{len(files)}] {p.name}", quiet)
        try:
            e = analyse_file(p, file_hash=h, cache=False)                 # the shelf is the one memory loopbox keeps: no cache under the home
        except CreateError as err:
            counts["skipped"] += 1
            run.warn(str(err))
            continue
        except Exception as err:                                             # a file that is not audio, or cut short
            counts["unreadable"] += 1
            run.warn(f"can't read {p.name} as audio: {err}")
            continue
        counts["changed" if old else "new"] += 1
        ents[key] = e
        by_hash.setdefault(h, []).append(e)
        lines.append(("changed    " if old else "new        ") + entry_line(e))
        if e.get("silent"):
            lines.append("           note: the file is silent (nothing to measure)")
        if e.get("tempo_note"):
            lines.append(f"           note: {e['tempo_note']}")
    gone = []
    for key, e in list(ents.items()):
        if key in seen:
            continue
        inside = any(key == r or key.startswith(r.rstrip(os.sep) + os.sep) for r in roots)
        if inside and not os.path.isfile(key):
            gone.append(key)
    for key in gone:
        if values["prune"]:
            ents.pop(key, None)
        else:
            ents[key]["missing"] = True
    run.title(f"{len(files)} audio file{'s' if len(files) != 1 else ''} in {len(folders)} folder{'s' if len(folders) != 1 else ''}")
    run.say("Found: " + ", ".join(f"{n} {k}" for k, n in counts.items() if n) + (" (nothing to do)" if not any(counts.values()) else ""))
    if lines:
        run.say("")
        run.say("      " + HEAD)
        for l in lines[:90]:
            run.say(l)
        if len(lines) > 90:
            run.say(f"... {len(lines) - 90} more lines")
    if gone:
        run.say("")
        run.say(f"{len(gone)} loop{'s' if len(gone) != 1 else ''} on the shelf {'are' if len(gone) != 1 else 'is'} no longer in these folders "
                f"(moved, renamed or deleted){' and forgotten (--prune)' if values['prune'] else ''}:")
        for key in gone[:20]:
            run.say(f"   {Path(key).name}   (was {Path(key).parent})")
        if not values["prune"]:
            run.say("   they stay on the shelf marked as missing; --prune forgets them. A file that was only moved is found again "
                    "by its content when its new folder is indexed.")
    total = len(ents)
    if not values["dry_run"]:
        save_shelf(shelf_path, shelf)
        foot = f"The shelf now holds {total} loop{'s' if total != 1 else ''} ({shelf_path}). Nothing was written next to your loops."
    else:
        foot = "Dry run: nothing was remembered. Run again without --dry-run to keep it on the shelf."
    run.say("")
    run.say("Checked by measurement: length, onsets, tempo candidates, key evidence, loudness. Whether a loop is a good one is for your ears.")
    return _finish_plain(run, {"counts": counts, "shelf": str(shelf_path), "loops": total, "missing": len(gone),
                               "entries": [ents[str(p)] for p in files if str(p) in ents] if run.json else []}, foot)


# ================================================================ search
def readings(e):
    """The readings of a loop's length that count in a search: the likeliest and any that is at least half as likely."""
    c = e.get("tempo") or []
    return [x for x in c if x["share"] >= 0.5 * c[0]["share"]] if c else []


def _bars_match(e, want):
    if want is None:
        return True
    return any(want[0] <= c["bars"] <= want[1] for c in readings(e))


def _bpm_match(e, lo, hi):
    if not lo and not hi:
        return True
    return any((not lo or c["bpm"] >= lo) and (not hi or c["bpm"] <= hi) for c in readings(e))


def _key_match(e, root, pitched_only):
    if not e.get("pitched"):
        return not pitched_only
    k = e.get("key")
    if k:
        return k["scale_root"] == root or root in (k.get("scale_alts") or [])
    if e.get("note_pc") is not None:
        return _pc_in_scale(e["note_pc"], root)
    return not pitched_only


def do_search(run, values, shelf_path, a):
    shelf = load_shelf(shelf_path)
    ents = list(shelf["entries"].values())
    sheet = run.load_sheet(required=False, need_chords=False)
    if values["fits"] and a.sheet and values["fits"] != a.sheet:
        raise CreateError("give the lead sheet once: --fits SHEET or --sheet SHEET")
    want_bars = parse_range(values["bars"], "--bars")
    song_range = parse_range(values["song_bars"], "--song-bars")
    if song_range and sheet is None:
        raise CreateError("--song-bars names bars of the song: give --fits SHEET")
    if song_range:
        run.check_bars(list(song_range), what="--song-bars")
    key_root = None
    if values["key"].strip():
        kk = S.parse_key(values["key"])
        key_root = scale_root_of(kk["tonic"], kk["mode"])
    if values["bpm_min"] and values["bpm_max"] and values["bpm_min"] > values["bpm_max"]:
        raise CreateError("--bpm-min is above --bpm-max")
    song = song_facts(sheet, song_range) if sheet is not None else None
    like = find_entries(shelf, values["like"]) if values["like"].strip() else None
    kind = values["kind"]
    if song is not None and kind == "any":
        kind = "loop"
    rows, missing = [], []
    for e in ents:
        if values["role"] != "any" and e["role"] != values["role"]:
            continue
        if kind != "any" and e["kind"] != kind:
            continue
        if values["name"].strip() and not all(w in e["name"].lower() for w in values["name"].lower().split()):
            continue
        if not _bars_match(e, want_bars) or not _bpm_match(e, values["bpm_min"], values["bpm_max"]):
            continue
        if key_root is not None and not _key_match(e, key_root, values["pitched_only"]):
            continue
        if e is like:
            continue
        if not present(e):
            missing.append(e)
            continue
        score, why = None, None
        if song is not None:
            score, why, _ = fit_score(e, song)
        sim = fp_similarity(like["fp"], e["fp"]) if like is not None else None
        rows.append((e, score, why, sim))
    if song is not None:
        rows.sort(key=lambda r: (-r[1], r[0]["name"].lower()))
    elif like is not None:
        rows.sort(key=lambda r: (-(r[3] if r[3] is not None else 2.0), r[0]["name"].lower()))
    else:
        rows.sort(key=lambda r: r[0]["name"].lower())
    shown = rows[:values["limit"]]
    run.title(f"{len(rows)} of {len(ents)} loops on the shelf" + (f", ranked for {sheet.get('name') or 'the song'}" if song else ""))
    if song is not None:
        run.say(f"The song: {_fmt_bpm(song['bpm'])} BPM" + (f" (moving {_fmt_bpm(song['bpm_lo'])} to {_fmt_bpm(song['bpm_hi'])})" if song["bpm_hi"] - song["bpm_lo"] > 1 else "")
                + f", {song['key']['name']} ({_scale_words(song['scale_root'])})"
                + (", key changes inside these bars: judged by the most common" if song["keys_change"] else "")
                + (f", already has: {', '.join(sorted(song['have']))}" if song["have"] else ", nothing recorded yet")
                + f".  Bars {song['bars'][0]}-{song['bars'][1]}.")
        if kind == "loop" and values["kind"] == "any":
            run.say("(with --fits only loops are ranked; one-shots have no tempo to fit)")
    if like is not None:
        run.say(f"Ranked by how much each sounds like {like['name']} (fingerprint similarity, 0 to 1).")
    run.say("")
    if shown:
        run.say("      " + HEAD + ("   fit" if song else "") + ("   like" if like is not None else ""))
    same_name = {}
    for e in ents:
        same_name[e["name"].lower()] = same_name.get(e["name"].lower(), 0) + 1
    for e, score, why, sim in shown:
        run.say(entry_line(e, (f"  {score:5.1f}" if score is not None else "") + (f"  {sim:.2f}" if sim is not None else "")))
        if same_name[e["name"].lower()] > 1:
            run.say(f"        in {Path(e['path']).parent}   (another loop on the shelf has this name: give its full path, not just the name)")
        if why:
            for w in why:
                run.say(f"        - {w}")
    if len(rows) > len(shown):
        run.say(f"... {len(rows) - len(shown)} more (--limit N shows more)")
    if not rows:
        run.say("Nothing on the shelf matches." if ents else "The shelf is empty: hypnomix loopbox index FOLDER finds loops, hypnomix loopbox make --sheet SHEET makes a starter pack.")
    if missing:
        run.say("")
        run.say(f"{len(missing)} matching loop{'s' if len(missing) != 1 else ''} left out because the file is not where it was "
                f"(moved or deleted): " + ", ".join(e["name"] for e in missing[:8]) + (" ..." if len(missing) > 8 else "")
                + ". hypnomix loopbox index on the folder it moved to finds it again by its content.")
    run.say("")
    run.say("Tempo and key are measured from the audio (or from the name when it states a tempo); the fit score is arithmetic on those. "
            "Nothing was judged by ear.")
    extra = {"matches": len(rows), "shelf": str(shelf_path), "missing": [e["path"] for e in missing],
             "results": [dict({"entry": {k: v for k, v in e.items() if k != "fp"}}, score=score, reasons=why, similarity=sim) for e, score, why, sim in shown]}
    return _finish_plain(run, extra, "Nothing was written.")


# ================================================================ fit
def resolve_loop(shelf, ref, run):
    """-> (entry, audio path). A file on the shelf or a file anywhere; a shelf name whose file has gone ends with one sentence."""
    p = Path(ref).expanduser()
    if p.is_file():
        rp = str(p.resolve())
        ent = shelf["entries"].get(rp)
        if ent is not None and ent.get("version") == ANALYSIS_VERSION:
            st = p.stat()
            if ent["size"] != st.st_size or ent["mtime_ns"] != st.st_mtime_ns:
                run.warn(f"{p.name} changed since it was put on the shelf: it is measured again now (hypnomix loopbox index refreshes the shelf)")
                ent = None
        else:
            ent = None
        if ent is None:
            run.say(f"{p.name} is not on the shelf (or has changed): measured now, nothing remembered")
            ent = analyse_file(p, cache=False)
        return ent, p
    if p.suffix.lower() in AUDIO_EXT and ("/" in str(ref) or os.sep in str(ref)):
        ent = find_entries(shelf, ref, none_ok=True)                      # the end of a path on the shelf (folder/name.wav) is a loop too
        if ent is None:
            raise CreateError(f"can't find the loop file '{p}': it may have been moved or deleted")
    else:
        ent = find_entries(shelf, ref)
    if not present(ent):
        raise CreateError(f"the loop {ent['name']} is not at {ent['path']} any more (moved, renamed or deleted). "
                          f"Run hypnomix loopbox index on the folder it is in now to find it again, or give its new path")
    return ent, Path(ent["path"])


def choose_candidate(entry, seconds, beats, song_bpm, values):
    """The bar count and tempo to treat the loop as. -> (bars, bpm, used_seconds, how_text, stated_candidates)."""
    lb = beats
    lbars, lbpm = int(values["loop_bars"]), float(values["loop_bpm"])
    if lbars and lbpm:
        used = lbars * lb * 60.0 / lbpm
        if used > seconds + 0.02:
            raise CreateError(f"{lbars} bars at {lbpm:g} BPM need {used:.2f} s but the loop is only {seconds:.2f} s long")
        return lbars, lbpm, used, "you said both the bar count and the tempo", []
    if lbars:
        return lbars, lbars * lb * 60.0 / seconds, seconds, f"you said it is {lbars} bars, so its tempo is {lbars * lb * 60.0 / seconds:.2f} BPM", []
    if lbpm:
        exact = seconds * lbpm / (60.0 * lb)
        n = max(1, int(math.floor(exact + 0.03)))
        used = min(seconds, n * lb * 60.0 / lbpm)
        extra = "" if abs(exact - n) < 0.03 * n else f"; its length is {exact:.2f} bars at that tempo, so the first {n} whole bars are used"
        return n, lbpm, used, f"you said it plays at {lbpm:g} BPM{extra}", []
    if entry["kind"] != "loop" or not entry.get("tempo"):
        raise CreateError(f"{entry['name']} is " + ("a one-shot (a single hit has no bars to fit): use it in a sampler" if entry["kind"] == "oneshot"
                          else "a loop whose length does not suggest a tempo") + ". To treat it as a loop anyway, say how many bars it is: --loop-bars N")
    cands = []
    for c in plausible(entry["tempo"]):
        if c.get("whole", True):
            bpm = c["bars"] * lb * 60.0 / seconds if seconds else c["bpm"]
            cands.append({"bars": c["bars"], "bpm": bpm, "share": c["share"], "whole": True, "from": c.get("from", [])})
        else:
            cands.append(dict(c, whole=False))
    best = min(cands, key=lambda c: (abs(math.log(song_bpm / c["bpm"])), -c["share"]))
    if best.get("whole", True):
        used = seconds
        text = f"{_bars_word(best['bars'])} at {_fmt_bpm(best['bpm'])} BPM"
    else:
        used = best["bars"] * lb * 60.0 / best["bpm"]
        text = f"{_bars_word(best['bars'])} whole at about {_fmt_bpm(best['bpm'])} BPM (the file is {best['bars_exact']:.2f} bars long: the rest is not used)"
    alts = [c for c in cands if c is not best]
    how = text + " (closest to the song's tempo of the ways its length can be read" + (
        ": " + ", ".join(f"{_bars_word(c['bars'])} at {_fmt_bpm(c['bpm'])}" for c in alts) + " were the others" if alts else "") + ")"
    return best["bars"], best["bpm"], used, how, cands


def plan_pitch(entry, values, song, run):
    """-> (semitones, sentence)."""
    if not values["pitch"]:
        return 0, "pitch: left alone (--no-pitch)"
    if values["loop_key"].strip():
        kk = S.parse_key(values["loop_key"])
        root, conf, alts, src = scale_root_of(kk["tonic"], kk["mode"]), 1.0, [], f"you said {kk['name']}"
    elif entry.get("key"):
        k = entry["key"]
        root, conf, alts, src = k["scale_root"], k.get("scale_conf", 1.0), k.get("scale_alts") or [], f"found {k['name']}"
    else:
        return 0, ("pitch: the loop has no pitch to move" if not entry.get("pitched") else "pitch: no key could be found for the loop (say it with --loop-key)")
    shift = shift_between(root, song["scale_root"])
    if conf < 0.25 and not values["loop_key"].strip():
        return 0, (f"pitch: not moved. The key of the loop is a guess ({entry['key']['name']}, {conf:.0%} sure), so moving it by {shift:+d} "
                   f"could take it away from the song: say its key with --loop-key to move it")
    if abs(shift) > values["max_shift"]:
        return 0, f"pitch: needs {shift:+d} semitones, more than --max-shift {values['max_shift']}: left as it is (a big move costs quality)"
    if shift == 0:
        return 0, f"pitch: the loop's notes ({src}) are the song's notes ({song['key']['name']}): no move"
    sent = f"pitch: {src}; the song is in {song['key']['name']}, so the loop is moved {shift:+d} semitone{'s' if abs(shift) != 1 else ''}"
    if alts:
        sent += f" (it also fits {', '.join(_scale_words(a) for a in alts[:2])}: say --loop-key if the move sounds wrong)"
    if song["keys_change"]:
        run.warn("the song changes key inside these bars: the loop is moved for the most common key")
    return shift, sent


def _edge_fades(seg, n_fade, fade_in, fade_out):
    out_ = np.array(seg, np.float32, copy=True)
    n = len(out_)
    nf = min(n_fade, n // 4)
    if fade_in and nf > 0:
        out_[:nf] *= audio.fade_curve(nf, "in").astype(np.float32)[:, None]
    if fade_out and nf > 0:
        out_[n - nf:] *= audio.fade_curve(nf, "out").astype(np.float32)[:, None]
    return out_


def _join_jump(seg):
    m = seg.mean(axis=1)
    jump = float(abs(m[0] - m[-1]))
    d = np.abs(np.diff(m))
    typical = float(np.percentile(d, 95)) if len(d) else 0.0
    return jump, typical


def _drift_ms(tm, beat0, beat1):
    """How far the song's own beats inside a stretch fall from a steady stretch of the same span (ms), 0 for a steady tempo."""
    if getattr(tm, "is_constant", False):
        return 0.0
    t0, t1 = float(tm.sec(beat0)), float(tm.sec(beat1))
    worst = 0.0
    for k in range(1, int(max(1, round(beat1 - beat0)))):
        b = beat0 + k
        worst = max(worst, abs(float(tm.sec(b)) - (t0 + (t1 - t0) * (b - beat0) / (beat1 - beat0))))
    return worst * 1000.0


def do_fit(run, values, shelf_path, items, a):
    if len(items) != 1:
        raise CreateError("fit takes one loop: hypnomix loopbox fit LOOP --sheet SHEET --bars 9-16")
    shelf = load_shelf(shelf_path)
    sheet = run.load_sheet(required=True, need_chords=False)
    tm, g = run.timemap(), S.grid(sheet)
    n_total = len(sheet["bars"])
    entry, path = resolve_loop(shelf, items[0], run)
    rng_ = parse_range(values["bars"], "--bars")
    if rng_ is None:
        sec = S.section_of(sheet, 1)
        top = min(sec["bar1"], 16) if sec else 16
        rng_ = (1, max(1, min(top, n_total)))
        why_bars = "the first section" if sec and top == sec["bar1"] else "the first 16 bars (or the whole song)"
    else:
        why_bars = "chosen with --bars"
    b0, b1 = rng_
    run.check_bars([b0, b1], what="--bars")
    song = song_facts(sheet, (b0, b1))
    y, sr = audio.load(path)
    y = audio.as_stereo(y).astype(np.float32)
    seconds = len(y) / float(sr)
    lb = float(values["loop_beats"]) if "loop_beats" in values.given else float(entry.get("loop_beats", values["loop_beats"]))
    bars, bpm_src, used_sec, how, cands = choose_candidate(entry, seconds, lb, song["bpm"], values)
    B = bars * lb
    used_len = min(len(y), int(round(used_sec * sr)))
    y_src = y[:used_len]
    # how many song bars one repeat takes
    acc, k = 0.0, 0
    while acc < B - 1e-6 and b0 + k <= n_total:
        acc += g.length(b0 + k)
        k += 1
    if acc > B + 1e-6:
        raise CreateError(f"the loop is {B:g} beats but the song's bars here are {g.length(b0):g} beats long, so it does not fill a whole number of bars: "
                          f"say its bar length with --loop-beats (a 3/4 loop is --loop-beats 3), or choose other bars")
    shift, pitch_sentence = plan_pitch(entry, values, song, run)
    # the tiles
    tiles = []
    s = b0
    while s <= b1:
        kk = min(k, b1 - s + 1)
        beat0, beat1 = g.start(s), g.start(s + kk)
        tiles.append({"bar0": s, "bars": kk, "beat0": beat0, "beat1": beat1, "full": kk == k and abs((beat1 - beat0) - B) < 1e-6})
        s += kk
    if not any(t["full"] for t in tiles):
        run.warn(f"the loop is {bars} bars and the range is {b1 - b0 + 1}: only the first {tiles[0]['bars']} bar{'s' if tiles[0]['bars'] != 1 else ''} "
                 f"of the loop are used, cut on a bar line with a 1 ms fade")
    elif tiles[-1]["full"] is False:
        run.warn(f"the range is not a whole number of repeats: the last repeat is cut after {tiles[-1]['bars']} bar{'s' if tiles[-1]['bars'] != 1 else ''}, "
                 f"on a bar line, with a 1 ms fade")
    # pitch, then one stretch per repeat
    y_p = audio.pitch_shift(y_src, sr, shift, keep_formant=True) if shift else y_src
    spb = used_len / float(sr) / B
    cache = {}
    nf = max(2, int(round(FADE_MS * sr / 1000.0)))
    pieces, drift = [], 0.0
    for t in tiles:
        a0 = int(round(float(tm.sec(t["beat0"])) * sr))
        a1 = int(round(float(tm.sec(t["beat1"])) * sr))
        n = a1 - a0
        if n < 16:
            raise CreateError(f"bars {t['bar0']}-{t['bar0'] + t['bars'] - 1} last under a millisecond in the lead sheet: check its tempo")
        src_n = used_len if t["full"] else min(used_len, int(round((t["beat1"] - t["beat0"]) * spb * sr)))
        ck = (src_n, n)
        if ck not in cache:
            cache[ck] = audio.fit(audio.stretch_to(y_p[:src_n], sr, n / float(sr)), n).astype(np.float32)
        t.update({"a0": a0, "a1": a1, "n": n, "src_n": src_n, "seg": cache[ck], "ratio": (n / float(sr)) / (src_n / float(sr))})
        drift = max(drift, _drift_ms(tm, t["beat0"], t["beat1"]))
    full = next((t for t in tiles if t["full"]), tiles[0])
    jump, typical = _join_jump(full["seg"])
    rough = jump > 4.0 * typical + 1e-3
    # loudness: the repeat keeps the level of the loop it came from
    ref = audio.as_stereo(y_src)
    _, gain_db = audio.loudness_match(full["seg"], ref, sr)
    gain = 10 ** (gain_db / 20.0)
    ntile = len(tiles)
    for i, t in enumerate(tiles):
        fade_in = i == 0 or not t["full"] or (rough and tiles[i - 1]["full"])
        fade_out = i == ntile - 1 or not t["full"] or (rough and t["full"])
        t["out"] = _edge_fades(t["seg"] * np.float32(gain), nf, fade_in, fade_out)
    placed = np.zeros((tiles[-1]["a1"], 2), np.float32)
    for t in tiles:
        audio.place(placed, t["out"], t["a0"])
    fit_raw = _edge_fades(tiles[0]["seg"] * np.float32(gain), nf, True, True)           # on its own the repeat is faded at both ends
    fit_y, tp_fit = guard(fit_raw, sr)
    placed, tp = guard(placed, sr)
    l_raw, l_fit = _lufs(fit_raw, sr), _lufs(fit_y, sr)
    limited_db = max(0.0, l_raw - l_fit) if l_raw > -69.0 else 0.0
    peak_in = _db(float(np.max(np.abs(y_src)))) if y_src.size else -120.0
    if peak_in < -60.0:
        run.warn(f"the loop is silent (its peak is {peak_in:.0f} dBFS): the files written are silent too")
    # the report
    stem = _safe(Path(entry["name"]).stem)
    run.title(f"{entry['name']} into {sheet.get('name') or 'the song'}, bars {b0}-{b1}")
    run.say(f"Loop     {entry['name']}  ({entry['kind']}, {entry['role']}, {seconds:.3f} s, {sr} Hz"
            + (f", {entry['channels']} channel" + ("s" if entry["channels"] != 1 else "") if entry.get("channels") else "") + ")")
    run.say(f"Read as  {how}")
    if entry.get("tempo_note"):
        run.say(f"         note: {entry['tempo_note']}")
    run.say(f"Song     bars {b0}-{b1} ({why_bars}); {tm.describe()}"
            + (f", the tempo there is {_fmt_bpm(song['bpm'])} BPM" if not tm.is_constant else ""))
    ratios = sorted({round(t["ratio"], 4) for t in tiles})
    r0 = ratios[0]
    run.say(f"Stretch  {'x' + format(r0, '.4f') if len(ratios) == 1 else 'x' + format(ratios[0], '.4f') + ' to x' + format(ratios[-1], '.4f')} "
            f"({_fmt_bpm(bpm_src)} BPM to {_fmt_bpm(song['bpm'])} BPM)"
            + ("" if 0.7 <= r0 <= 1.4 else "   (a big stretch: expect the sound to change)"))
    if drift > 0.5:
        run.say(f"         the song's tempo moves, so each repeat is stretched steadily to fit its own bars exactly; beats inside a repeat can "
                f"sit up to {drift:.0f} ms from the song's own beats")
    run.say(f"         {audio.engine_note()}")
    run.say("Pitch    " + pitch_sentence[len("pitch: "):])
    run.say(f"Repeats  {len(tiles)} ({', '.join(('bar ' + str(t['bar0'])) if t['bars'] == 1 else ('bars ' + str(t['bar0']) + '-' + str(t['bar0'] + t['bars'] - 1)) for t in tiles[:8])}"
            + (", ..." if len(tiles) > 8 else "") + f"), each starting exactly on its bar line")
    if rough:
        run.say(f"         the loop's end does not meet its start smoothly (a jump of {jump / (typical + 1e-9):.0f} times the usual step between samples), so each "
                f"join has a 1 ms fade")
    l_in = _lufs(ref, sr)
    run.say(f"Level    the loop was {l_in:.1f} LUFS; the repeat is {l_fit:.1f} LUFS: matched to the loop (gain {gain_db:+.1f} dB)"
            + (f", then taken down {limited_db:.1f} dB to keep the true peak at {CEILING_DB:g} dBTP, so it ends {abs(l_fit - l_in):.1f} dB "
               f"{'under' if l_fit < l_in else 'over'} the loop's level" if limited_db > 0.05 else "")
            + f"; true peak {tp_fit:.1f} dBTP")
    run.say("")
    run.write_wav(f"{stem}-fit.wav", fit_y, sr, seconds=round(len(fit_y) / float(sr), 3), samples=len(fit_y),
                           bars=f"{tiles[0]['bar0']}-{tiles[0]['bar0'] + tiles[0]['bars'] - 1}")
    placed_path = run.write_wav(f"{stem}-placed.wav", placed, sr, seconds=round(len(placed) / float(sr), 3), samples=len(placed),
                                bars=f"{b0}-{b1}")
    t0 = tiles[0]
    run.say(f"{stem}-fit.wav     one repeat: {len(fit_y)} samples = {len(fit_y) / float(sr):.3f} s = exactly {_bars_span(t0['bar0'], t0['bars'])} of the song")
    run.say(f"{stem}-placed.wav  the repeats on the song's bar lines, from the start of the song's clock (silent until bar {b0}), "
            f"{len(placed)} samples = {len(placed) / float(sr):.3f} s: it lines up with your mix sample for sample")
    hear_text = ""
    if values["hear"]:
        if not run.writing:
            raise CreateError("--hear makes files: add --out DIR")
        hear_text = _run_hear(run, a, placed_path, b0, b1, values)
        if hear_text:
            run.say("")
            run.say("Audition set (made by hear):")
            for l in hear_text.splitlines():
                run.say("  " + l)
    else:
        run.say(f"To hear it in your song:  hypnomix hear {stem}-placed.wav --sheet SHEET --bars {b0}-{b1} --out DIR   (or add --hear)")
    run.say("")
    run.say("Checked by measurement: exact lengths in samples, placement on the bar lines, loudness against the loop, true peak at or under -1 dBTP. "
            "Nothing here was judged by ear: whether it sounds right in your song is for you.")
    extra = {"loop": entry["name"], "bars_of_loop": bars, "loop_bpm": round(bpm_src, 3), "song_bpm": round(song["bpm"], 3),
             "semitones": shift, "repeats": [{"bar0": t["bar0"], "bars": t["bars"], "samples": t["n"], "ratio": round(t["ratio"], 5)} for t in tiles],
             "fit_samples": len(fit_y), "placed_samples": len(placed), "sr": sr, "true_peak_db": round(tp, 2),
             "gain_db": round(gain_db, 2), "limited_db": round(limited_db, 2), "loop_lufs": round(l_in, 2), "repeat_lufs": round(l_fit, 2),
             "engine": audio.engine_note(), "hear_report": hear_text}
    return run.finish(extra)


def _run_hear(run, a, placed_path, b0, b1, values):
    from hypnomix.create import hear
    argv = [str(placed_path), "--sheet", str(run.sheet_path), "--bars", f"{b0}-{b1}", "--out", str(run.folder())]
    if run.draft:
        argv.append("--draft")
    if values["song"].strip():
        argv += ["--song", values["song"]]
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            hear.main(argv)
    except CreateError as e:
        run.warn(f"the audition set was not made: {e.message}")
        return ""
    return buf.getvalue().rstrip()


# ================================================================ what goes on the shelf for loops we made or cut ourselves
def known_entry(path, y, sr, role, bars, bpm, key, source, why, beats=None, pitched=None, extra=None):
    """A shelf entry for a loop whose bars, tempo and key are already known (made by `make`, cut by `from`): only the cheap
    measurements are taken (loudness, fingerprint), the rest is what was made or read from the lead sheet."""
    p = Path(path)
    st = p.stat()
    z = _mono_a(y, sr)
    S_, mdb, env = _mel_env(z)
    k = None
    if key:
        k = {"tonic": int(key["tonic"]), "mode": key["mode"], "name": key.get("name") or S.key_name(key["tonic"], key["mode"]),
             "conf": 1.0, "scale_root": scale_root_of(key["tonic"], key["mode"]), "scale_conf": 1.0, "scale_alts": [],
             "runner_up": "", "corr": 1.0}
    if pitched is None:
        pitched = role in ("bass", "chords", "melody", "voice", "mix") and k is not None
    e = {"path": str(p.resolve()), "name": p.name, "size": int(st.st_size), "mtime_ns": int(st.st_mtime_ns), "hash": O.file_hash(p),
         "seconds": round(len(y) / float(sr), 4), "sr": int(sr), "channels": int(np.asarray(y).shape[1]) if np.asarray(y).ndim > 1 else 1,
         "version": ANALYSIS_VERSION, "kind": "loop", "kind_why": why, "bars": int(bars), "bpm": round(float(bpm), 3),
         "tempo": [{"bars": int(bars), "bpm": round(float(bpm), 3), "share": 1.0, "from": [source], "whole": True}],
         "tempo_note": "", "key": k if pitched else None, "pitched": bool(pitched), "note": None, "role": role, "role_why": why,
         "lufs": round(_lufs(y, sr), 2), "peak_db": round(_db(float(np.max(np.abs(y))) if np.size(y) else 0.0), 2),
         "fp": _fingerprint(mdb, S_, env, z), "source": source, "features": None}
    if beats is not None and abs(beats - 4.0 * bars) > 1e-6:
        e["loop_beats"] = round(beats / float(bars), 4)
    if extra:
        e.update(extra)
    e["id"] = e["hash"][:8]
    return e


def remember(shelf_path, entries):
    if not entries:
        return 0
    shelf = load_shelf(shelf_path)
    for e in entries:
        shelf["entries"][e["path"]] = e
    save_shelf(shelf_path, shelf)
    return len(entries)


# ================================================================ make
MAKE_KINDS = ("drums", "bass", "chords", "arp")
BASS_STYLES = ("roots", "pulse", "syncopated")
CHORD_STYLES = ("pad", "stabs", "comp")
ARP_STYLES = ("up", "up and down", "broken")
TAIL_SEC = 0.8


def _bar_chords_text(sheet, bar):
    b = sheet["bars"][bar - 1]
    beats = int(round(b["beats"]))
    at = {}
    for c in b["chords"]:
        i = int(round(c["tw"] / float(S.TW)))
        at.setdefault(min(i, beats - 1), c["label"] if c["root_pc"] is not None else S.NO_CHORD)
    if not at:
        return S.NO_CHORD
    toks, last = [], None
    for i in range(beats):
        if i in at:
            toks.append(at[i])
            last = at[i]
        else:
            toks.append("." if last is not None else S.NO_CHORD)
    return " ".join(toks)


def mini_sheet(sheet, b0, b1, bpm, feel):
    """A small lead sheet of just the loop's bars at one steady tempo, for the drum generator."""
    g = S.grid(sheet)
    lens = [g.length(b) for b in range(b0, b1 + 1)]
    if len(set(round(x, 6) for x in lens)) == 1 and abs(sheet["meter"][0] * 4.0 / sheet["meter"][1] - lens[0]) < 1e-9:
        meter = tuple(sheet["meter"])                      # the song's own meter, whatever its length in beats (7/8 is 3.5 beats)
    else:
        meter = (int(round(lens[0])), 4)
    text = "| " + " | ".join(_bar_chords_text(sheet, b) for b in range(b0, b1 + 1)) + " |"
    key = S.key_at(sheet, b0)
    sh = S.new_sheet("loop", float(bpm), meter, key["name"], text, f"loop {b1 - b0 + 1}@0.75")
    if feel:
        sh["feel"] = copy.deepcopy(feel)
    return sh


def _spans_local(sheet, b0, b1):
    g = S.grid(sheet)
    start, end = g.start(b0), g.start(b1 + 1)
    out_ = []
    for a, b, c in S.chord_spans(sheet):
        if b <= start + 1e-9 or a >= end - 1e-9:
            continue
        out_.append((max(a, start) - start, min(b, end) - start, c))
    return out_


def _chord_at(spans, beat):
    for a, b, c in spans:
        if a - 1e-9 <= beat < b - 1e-9:
            return c
    return None


class _Feeler:
    """The song's own timing habit for a role (or the stated defaults, said so), with white jitter no larger than its looseness."""

    def __init__(self, sheet, feel_role, seed, take, tm, bar_starts):
        self.rf, self.measured = S.feel_role(sheet, feel_role)
        self.role = feel_role
        self.cap = S.jitter_cap_ms(sheet, feel_role)
        from hypnomix.create import feel as FE
        self.swing = float(self.rf.get("swing", 0.5)) if self.measured else FE.song_swing(sheet.get("feel"))      # an unmeasured player swings with the song
        own = float(self.rf.get("jitter_ms", S.DEFAULT_JITTER_MS)) if self.measured else S.DEFAULT_JITTER_MS
        self.sd = min(own, SD_CAP_MS) * JITTER_SHARE            # the same share and ceiling `part` and `humanise` use
        self.g = R.rng(seed, take, 0, "loopbox-" + feel_role)
        self.tm, self.bar_starts = tm, bar_starts

    def describe(self):
        if self.measured:
            return (f"{self.role}: the song's own habit (offsets by slot, swing {self.swing:g}, {self.cap:g} ms of white jitter in the song, "
                    f"of which {JITTER_SHARE * 100:.0f} percent is added)")
        feel_of_song = f"the song's swing {self.swing:g}" if abs(self.swing - 0.5) > 1e-9 else "straight"
        return (f"{self.role}: not measured in the song, so the stated defaults (every offset 0, {feel_of_song}, "
                f"{S.DEFAULT_JITTER_MS:g} ms of white jitter, of which {JITTER_SHARE * 100:.0f} percent is added)")

    def beat(self, pos):
        """A position on the straight eighth grid (beats from the loop's start) -> beats as played."""
        j = max(0, int(np.searchsorted(self.bar_starts, pos + 1e-9) - 1))
        in_bar = pos - self.bar_starts[j]
        whole = math.floor(pos + 1e-9)
        frac = pos - whole
        placed = whole + S.swung(frac, self.swing) if abs(self.swing - 0.5) > 1e-9 else pos
        ms = S.feel_offset_ms(self.rf, in_bar) if self.measured else 0.0
        ms += float(R.jitter_ms(self.g, 1, self.sd, self.cap)[0])
        return placed + float(self.tm.ms_to_beats(ms, placed))


def _pc_pitch(pc, lo):
    return lo + (int(pc) - lo) % 12


class _Vary:
    """What differs between takes of one loop, from the seed: which rhythm or pattern of a few is used (it moves on with every take,
    so take 2 never repeats take 1's pattern, and the seed picks where it starts), which voicing or octave, and a little velocity
    variation. Notes always stay in the chord under them. With no stream (var=None) the first pattern, nothing varied."""

    def __init__(self, seed, take, kind, style):
        self.take = int(take)
        self.start = int(R.rng(seed, 0, 0, f"loopbox-pattern-{kind}-{style}").integers(0, 1 << 20))
        self.g = R.rng(seed, take, 0, f"loopbox-detail-{kind}-{style}")

    def pick(self, items):
        return items[(self.start + self.take - 1) % len(items)]

    def choice(self, n):
        return int(self.g.integers(0, n))

    def vel(self, v):
        return int(min(120, max(30, v + int(self.g.integers(-3, 4)))))


class _Plain:
    take = 1

    def pick(self, items):
        return items[0]

    def choice(self, n):
        return 0

    def vel(self, v):
        return v


def _fifth_or_root(c):
    f = (c["root_pc"] + 7) % 12
    return f if f in c["pcs"] else c["root_pc"]


BASS_RHYTHMS = {
    "roots": ([(0.0, None, 105), (2.0, None, 88)], [(0.0, None, 105), (2.5, None, 86)],
              [(0.0, None, 105), (2.0, None, 88), (3.5, 0.4, 80)], [(0.0, None, 105), (1.5, None, 82), (2.0, None, 90)]),
    "pulse": (None, None, None, None),
    "syncopated": ([(0.0, 1.0, 105), (1.5, 0.5, 90), (2.5, 0.5, 90), (3.5, 0.5, 85)], [(0.0, 0.75, 105), (0.75, 0.5, 80), (2.0, 1.0, 95), (3.5, 0.5, 85)],
                   [(0.0, 1.0, 105), (2.0, 0.5, 88), (2.75, 0.5, 90), (3.5, 0.5, 85)], [(0.0, 1.5, 105), (2.0, 0.5, 88), (3.0, 0.5, 84), (3.5, 0.5, 88)]),
}


def gen_bass(style, spans, bar_starts, lens, fl, var=None):
    var = var or _Plain()
    ns = []
    pat = var.pick(BASS_RHYTHMS[style])
    pidx = BASS_RHYTHMS[style].index(pat) if pat is not None else (var.pick((0, 1, 2, 3)))
    for j, (b0_, ln) in enumerate(zip(bar_starts, lens)):
        if style == "pulse":
            hits = [(i * 0.5, 0.45, 100 if i % 2 == 0 else 78) for i in range(int(ln * 2))]
            if pidx == 2:                                                              # a rest on the "and" of 2 and of 4
                hits = [h for h in hits if abs((h[0] % 2.0) - 1.5) > 1e-9]
        else:
            hits = pat
        for k, (pos, length, vel) in enumerate(hits):
            if pos >= ln - 1e-9:
                continue
            c = _chord_at(spans, b0_ + pos)
            if c is None or c["root_pc"] is None:
                continue
            pc = c["bass_pc"] if c.get("bass_pc") is not None else c["root_pc"]
            pitch = _pc_pitch(pc, 36)
            if style == "syncopated" and pos >= ln - 1.0 and k == len(hits) - 1:
                pitch = _pc_pitch(_fifth_or_root(c), 36)
            elif style == "pulse" and pidx == 1 and abs((pos % 2.0) - 1.5) < 1e-9:     # an octave jump on the "and" of 2 and of 4
                pitch += 12
            elif style == "pulse" and pidx == 3 and abs(pos % 2.0 - 1.0) < 1e-9:       # the fifth on beats 2 and 4
                pitch = _pc_pitch(_fifth_or_root(c), 36)
            elif style == "roots" and pidx in (1, 3) and k == len(hits) - 1 and var.choice(2):
                pitch += 12
            if length is None:                                                      # held until the next hit or the chord's end
                nxt = [p for p, _, _ in hits if p > pos]
                end = min(ln, nxt[0] if nxt else ln)
                length = max(0.25, min(end - pos, c_end(spans, b0_ + pos) - (b0_ + pos)) - 0.05)
            ns.append(N.Note(fl.beat(b0_ + pos), max(0.1, length * 0.95), pitch, var.vel(vel)))
    return ns


def c_end(spans, beat):
    for a, b, c in spans:
        if a - 1e-9 <= beat < b - 1e-9:
            return b
    return beat + 1.0


def _voicings(c, prev):
    """The chord's notes close together near the middle of the keyboard, in each inversion and register that fits, cheapest first
    (the cost: far from the middle for a first chord, far from the last chord's notes after that)."""
    root = c["root_pc"]
    ivs = sorted(set((p - root) % 12 for p in c["pcs"]))
    found = []
    for inv in range(len(ivs)):
        order = [i + (12 if k < inv else 0) for k, i in enumerate(ivs)]
        for lo in (46, 52, 58):
            base = lo + (root - lo) % 12
            notes = sorted(base + o for o in order)
            if notes[0] < 45 or notes[-1] > 79:
                continue
            centre = sum(notes) / float(len(notes))
            cost = abs(centre - 62.0) * (1.0 if prev is None else 0.2)
            if prev is not None and len(prev) == len(notes):
                cost += sum(abs(x - y) for x, y in zip(sorted(prev), notes)) / float(len(notes))
            found.append((cost, notes))
    found.sort(key=lambda f: (f[0], f[1]))
    return [f[1] for f in found] or [[55 + (root - 55) % 12]]


def _voicing(c, prev, var=None):
    options = _voicings(c, prev)
    top = options[:3]
    return top[var.choice(len(top))] if var is not None and len(top) > 1 and var.take > 1 else top[0]


CHORD_RHYTHMS = {
    "stabs": ([(0.0, 0.5, 88), (1.5, 0.5, 76), (2.5, 0.5, 80)], [(0.5, 0.5, 80), (1.5, 0.5, 84), (3.0, 0.5, 78)],
              [(0.0, 0.5, 90), (1.0, 0.5, 72), (2.5, 0.5, 82), (3.5, 0.5, 74)], [(0.0, 0.25, 92), (0.75, 0.25, 74), (2.0, 0.5, 86), (3.0, 0.5, 70)]),
    "comp": ([(float(i), 0.9, 74 if i else 82) for i in range(4)], [(0.0, 1.4, 82), (1.5, 0.4, 70), (2.0, 1.4, 78), (3.5, 0.4, 68)],
             [(0.5, 0.45, 76), (1.5, 0.45, 72), (2.5, 0.45, 76), (3.5, 0.45, 70)], [(0.0, 0.9, 82), (1.0, 0.9, 72), (2.0, 0.4, 70), (2.5, 0.4, 74), (3.0, 0.9, 72)]),
}


def gen_chords(style, spans, bar_starts, lens, fl, var=None):
    var = var or _Plain()
    ns = []
    prev = None
    if style == "pad":
        for a, b, c in spans:
            if c["root_pc"] is None:
                continue
            prev = _voicing(c, prev, var)
            t0 = fl.beat(a)
            for p in prev:
                ns.append(N.Note(t0, max(0.25, b - a - 0.05), p, var.vel(72)))
        return ns
    pat = var.pick(CHORD_RHYTHMS[style])
    for b0_, ln in zip(bar_starts, lens):
        for pos, length, vel in pat:
            if pos >= ln - 1e-9:
                continue
            c = _chord_at(spans, b0_ + pos)
            if c is None or c["root_pc"] is None:
                continue
            prev = _voicing(c, prev, var)
            t0 = fl.beat(b0_ + pos)
            for p in prev:
                ns.append(N.Note(t0, length, p, var.vel(vel)))
    return ns


ARP_PLANS = {                     # (step in beats, order of the chord's tones, gate)
    "up": ((0.5, "up", 0.9), (0.5, "down", 0.9), (0.5, [0, 1, 2, 1], 0.6), (0.5, [0, 2, 1, 3], 0.9)),
    "up and down": ((0.25, "pingpong", 0.9), (0.5, "pingpong", 0.9), (0.25, "pingpong2", 0.55), (0.5, "pingpong2", 0.9)),
    "broken": ((0.5, [0, 2, 1, 2], 0.9), (0.5, [0, 1, 2, 1], 0.9), (0.5, [0, 2, 1, 3], 0.6), (0.5, [2, 0, 1, 0], 0.9)),
}


def gen_arp(style, spans, bar_starts, lens, fl, var=None):
    var = var or _Plain()
    step, order, gate = var.pick(ARP_PLANS[style])
    octave = (0, -12, 0)[var.choice(3)] if var.take > 1 else 0
    ns = []
    for b0_, ln in zip(bar_starts, lens):
        n_steps = int(round(ln / step))
        for i in range(n_steps):
            pos = i * step
            c = _chord_at(spans, b0_ + pos)
            if c is None or c["root_pc"] is None:
                continue
            root = c["root_pc"]
            ds = sorted(set((p - root) % 12 for p in c["pcs"]))
            base = 60 + (root - 60) % 12 + octave
            tones = [base + d for d in ds] + [base + 12]
            m = len(tones)
            if order == "up":
                pitch = tones[i % m]
            elif order == "down":
                pitch = tones[(m - 1 - i) % m]
            elif order in ("pingpong", "pingpong2"):
                cyc = list(range(m)) + list(range(m - 2, 0, -1))
                pitch = tones[cyc[(i + (2 if order == "pingpong2" else 0)) % len(cyc)]]
            else:
                pitch = tones[order[i % len(order)] % m]
            strong = (pos % 1.0) < 1e-9
            ns.append(N.Note(fl.beat(b0_ + pos), step * gate, pitch, var.vel(92 if strong else 74)))
    return ns


def wrap_notes(notes, total, early=True):
    """The notes inside the loop: one that starts past the end comes round to the start; one played a hair early at the very
    start comes round to the end (early=True, for the audio, which is a circle) or waits at the start (early=False, for the MIDI file)."""
    out_ = []
    for n in notes:
        s = n.start_beat
        if s < 0:
            s = s % total if early else 0.0
        else:
            s = s % total
        out_.append(N.Note(s, n.length_beat, n.pitch, n.vel, n.chan, n.tag))
    return sorted(out_, key=lambda n: (n.start_beat, n.pitch))


def render_loop(part, tm, n_loop, sr):
    """A loop that wraps: the part is played past the end and what rings over is folded back onto the start."""
    y = synth.render_part(part, tm, sr, 1.0, length_sec=n_loop / float(sr) + TAIL_SEC, guard=False)
    y = np.asarray(y, np.float64)
    out_ = y[:n_loop].copy()
    tail = y[n_loop:n_loop + int(TAIL_SEC * sr)]
    m = min(len(tail), n_loop)
    out_[:m] += tail[:m]
    if len(out_) < n_loop:
        out_ = np.concatenate([out_, np.zeros((n_loop - len(out_), out_.shape[1]))])
    return out_.astype(np.float32)


def guard(y, sr, ceiling=CEILING_DB):
    """-> (y with its true peak at or under the ceiling, that true peak). One measurement when it is already safe.
    The 8x measurement can read up to about 0.03 dB under a 16x one, so anything within 0.05 dB of the ceiling is taken
    0.05 dB under it: a file that reads -1.0 here still measures under -1 dBTP with a finer meter."""
    tp = audio.true_peak_db(y, sr)
    if tp > ceiling - 0.05:
        y = audio.peak_guard(y, ceiling - 0.05, sr)
        tp = audio.true_peak_db(y, sr)
    return y, tp


def level_to(y, sr, lufs_target, ceiling=CEILING_DB):
    l = _lufs(y, sr)
    if l > -69.0:
        y = y * np.float32(10 ** (float(np.clip(lufs_target - l, -24.0, 24.0)) / 20.0))
    return guard(y, sr, ceiling)


def _pick_drum_styles(D, bar_beats, bpm, n):
    cands = []
    for i, st in enumerate(D.styles().values()):
        if abs(D.bar_beats(st) - bar_beats) > 1e-6:
            continue
        lo, hi = st["tempo"]
        d = 0.0 if lo <= bpm <= hi else min(abs(math.log(bpm / lo)), abs(math.log(bpm / hi)))
        cands.append((round(d, 4), i, st))
    cands.sort(key=lambda c: (c[0], c[1]))
    return [c[2] for c in cands[:n]]


def do_make(run, values, shelf_path, items, a):
    if items:
        raise CreateError("make takes no loop name: hypnomix loopbox make --sheet SHEET [--bars 1-4]")
    kinds = [k.strip() for k in str(values["kinds"]).replace(" ", ",").split(",") if k.strip()]
    bad = [k for k in kinds if k not in MAKE_KINDS]
    if bad or not kinds:
        raise CreateError(f"--kinds is any of {', '.join(MAKE_KINDS)}" + (f", not {bad[0]!r}" if bad else ""))
    sheet = run.load_sheet(required=True, need_chords=True)
    g = S.grid(sheet)
    n_total = len(sheet["bars"])
    rng_ = parse_range(values["bars"], "--bars") or (1, min(4, n_total))
    b0, b1 = rng_
    run.check_bars([b0, b1], what="--bars")
    L = b1 - b0 + 1
    if L > 16:
        raise CreateError(f"a loop of {L} bars is a section of a song, not a loop: choose 16 bars or fewer with --bars")
    lens = [g.length(b) for b in range(b0, b1 + 1)]
    bar_starts = [sum(lens[:j]) for j in range(L)]
    B = sum(lens)
    tm_song = run.timemap()
    mids = [float(tm_song.bpm_at(g.start(b) + g.length(b) / 2.0)) for b in range(b0, b1 + 1)]
    bpm = float(np.median(mids))
    if max(mids) - min(mids) > 1.0:
        run.warn(f"the song's tempo moves ({min(mids):.1f} to {max(mids):.1f} BPM) in these bars: the loops are made at the middle, {bpm:.1f} BPM")
    from hypnomix.create.timemap import TimeMap
    tm = TimeMap.constant(bpm, 0.0, lens[0] if len(set(lens)) == 1 else 4)
    sr = 44100
    n_loop = int(round(float(tm.sec(B)) * sr))
    key = S.key_at(sheet, b0)
    spans = _spans_local(sheet, b0, b1)
    if not spans:
        raise CreateError("the lead sheet has no chords in these bars: choose bars that have chords, or fill them in")
    cs = ", ".join(S._bar_cell(sheet["bars"][b - 1]) for b in range(b0, b1 + 1))
    run.title(f"a starter pack of {L}-bar loops for {sheet.get('name') or 'the song'}")
    run.say(f"Made for bars {b0}-{b1} of the song: {_fmt_bpm(bpm)} BPM, {key['name']}, chords {cs}; each loop is {L} bars = {n_loop} samples = "
            f"{n_loop / float(sr):.3f} s at {sr} Hz, and wraps without a seam (what rings over the end is folded onto the start).")
    run.say(f"Everything is made by hypnomix's own synth from the chords: no sample, no download, no model. Levels are brought to about {MADE_LUFS:g} LUFS "
            f"so they sit together, true peak at or under {CEILING_DB:g} dBTP.")
    D = None
    if "drums" in kinds and values["styles"]:
        try:
            from hypnomix.create import drums as D
        except Exception as e:                                           # the drum generator is part of the Workshop: say so if it is missing
            run.warn(f"the drum generator can't be loaded ({e}): no drum loops were made")
    plan = []
    if D is not None:
        mini = mini_sheet(sheet, b0, b1, bpm, sheet.get("feel"))
        chosen = _pick_drum_styles(D, lens[0] if len(set(lens)) == 1 else 4.0, bpm, values["styles"])
        if not chosen:
            run.warn(f"no drum style is written in {lens[0]:g} beats a bar (the drum generator knows 4/4, 3/4, 6/8, 5/4, 7/8 and 12/8), "
                     f"so no drum loops were made (the bass, chord and arpeggio loops are made as usual)")
        for st in chosen:
            plan.append(("drums", st["id"], st))
        if chosen:
            run.say("Drum styles: " + "; ".join(f"{st['id']} (usual tempo {st['tempo'][0]}-{st['tempo'][1]})" for st in chosen)
                    + ("; the tempo is outside the usual range of some of them" if any(not st["tempo"][0] <= bpm <= st["tempo"][1] for st in chosen) else ""))
    if "bass" in kinds:
        plan += [("bass", s, None) for s in BASS_STYLES]
    if "chords" in kinds:
        plan += [("chords", s, None) for s in CHORD_STYLES]
    if "arp" in kinds:
        plan += [("arp", s, None) for s in ARP_STYLES]
    if not plan:
        raise CreateError("nothing to make: --kinds and --styles left no loop")
    feels_said = set()
    seen_audio = {}
    bn = N.BarGrid(lens)
    entries = []
    made = []
    for t in run.take_numbers():
        for kind, style, st in plan:
            base = f"{kind}-{_safe(style)}" + (f"-take{t}" if run.takes > 1 else "")
            if kind == "drums":
                v = P.from_dict({"style": st["id"], "fills": "none", "vary": 2}, D.PARAMS, D.PRESETS)
                ctx = D.build(mini, v, R.take_seed(run.seed, 1), tm=S.timemap(mini))
                tk = D.make_take(ctx, t)
                raw = tk.part.notes
                part = N.Part(f"Drums ({st['id']})", "drums", wrap_notes(raw, B), dict(tk.part.meta, loop=True, bars=L))
                midi_part = N.Part(part.name, "drums", wrap_notes(raw, B, early=False), part.meta)
                if "drums" not in feels_said:
                    feels_said.add("drums")
                    for line in ctx.feel.describe():
                        run.say("Feel: " + line)
            else:
                froll = {"bass": "bass", "chords": "keys", "arp": "keys"}[kind]
                fl = _Feeler(sheet, froll, run.seed, t, tm, bar_starts)
                if froll not in feels_said:
                    feels_said.add(froll)
                    run.say("Feel: " + fl.describe())
                gen = {"bass": gen_bass, "chords": gen_chords, "arp": gen_arp}[kind]
                raw = gen(style, spans, bar_starts, lens, fl, _Vary(run.seed, t, kind, style))
                notes_ = wrap_notes(raw, B)
                role_name = {"bass": "bass", "chords": "pad" if style == "pad" else "keys", "arp": "pluck"}[kind]
                part = N.Part(f"{kind} ({style})", role_name, notes_, {"generator": "hypnomix loopbox make", "style": style, "seed": run.seed,
                                                                         "take": t, "loop": True, "bars": L})
                midi_part = N.Part(part.name, part.role, wrap_notes(raw, B, early=False), part.meta)
            y, tp_y = level_to(render_loop(part, tm, n_loop, sr), sr, MADE_LUFS)
            digest = O.audio_hash(y)
            twin = seen_audio.get((kind, style, digest))
            if twin is not None:                                     # nothing in the song's feel or the seed made this take differ
                run.say("")
                run.say(f"{base}.wav   {kind}, {style}: the same sound as take {twin}, so it is not written again")
                continue
            seen_audio[(kind, style, digest)] = t
            run.say("")
            run.say(f"{base}.wav   {kind}, {style}: {len(part.notes)} notes, {len(y)} samples, {_lufs(y, sr):.1f} LUFS, true peak {tp_y:.1f} dBTP")
            run.say(O.preview([midi_part], bn, 1, None, max_bars=2))
            path = run.write_wav(base + ".wav", y, sr, take=t, seconds=round(len(y) / float(sr), 3), samples=len(y), loop_bars=L)
            if values["midi"]:
                run.write_mid(base + ".mid", [midi_part], tm, take=t, meter=tuple(mini["meter"]) if D is not None else (int(round(lens[0])), 4), notes=len(part.notes))
            made.append({"name": base + ".wav", "kind": kind, "style": style, "samples": len(y), "notes": len(part.notes), "take": t})
            if path is not None and values["remember"]:
                role = {"drums": "drums", "bass": "bass", "chords": "chords", "arp": "chords"}[kind]
                entries.append(known_entry(path, y, sr, role, L, bpm, None if kind == "drums" else key, "made",
                                           f"made by loopbox make ({kind}, {style})", beats=B, pitched=kind != "drums",
                                           extra={"style": style, "made_for": sheet.get("name", "")}))
    run.say("")
    if run.writing and values["remember"]:
        n = remember(shelf_path, entries)
        run.say(f"{n} loop{'s' if n != 1 else ''} put on the shelf ({shelf_path.name}), so search and fit find them.")
    elif run.writing:
        run.say("Not put on the shelf (--no-remember).")
    else:
        run.say("With --out DIR they are written as WAV (and MIDI) files and put on the shelf.")
    run.say("Checked by measurement: exact lengths, level, true peak, that every note lies in the chord under it. Nothing was judged by ear: these are plain synthesised "
            "starting points, not finished sounds.")
    return run.finish({"made": made, "loop_bars": L, "bpm": round(bpm, 3), "key": key["name"], "shelf": str(shelf_path)})


# ================================================================ from
_STEM_ROLE = (("drum", "drums"), ("kick", "drums"), ("snare", "drums"), ("hat", "drums"), ("perc", "drums"), ("bass", "bass"),
              ("vocal", "voice"), ("voice", "voice"), ("vox", "voice"), ("lead", "melody"), ("melody", "melody"), ("pad", "chords"),
              ("key", "chords"), ("piano", "chords"), ("guitar", "chords"), ("chord", "chords"), ("string", "chords"), ("organ", "chords"))


def stem_role(name):
    n = str(name).lower()
    for w, r in _STEM_ROLE:
        if w in n:
            return r
    return "texture"


def bar_similarity(z, tm, n_bars_audio):
    """Cosine similarity of every pair of bars from how each bar sounds over its length (24 band levels at 32 steps in time, the song's
    average spectrum taken out), so a bar is judged by its audio and not by the tempo."""
    S_, mdb, env = _mel_env(z)
    fps = SR_A / float(HOP)
    mean_band = mdb.mean(axis=1, keepdims=True)
    vecs = []
    for i in range(1, n_bars_audio + 1):
        t0, t1 = float(tm.sec(tm.bar_beat(i))), float(tm.sec(tm.bar_beat(i + 1)))
        f0, f1 = int(round(t0 * fps)), max(int(round(t0 * fps)) + 2, int(round(t1 * fps)))
        seg = mdb[:, f0:f1] - mean_band
        if seg.shape[1] < 2:
            vecs.append(np.zeros(NMEL * 32))
            continue
        cols = np.array_split(np.arange(seg.shape[1]), 32)
        m = np.stack([seg[:, c].mean(axis=1) for c in cols], axis=1)
        v = m.reshape(-1)
        nrm = float(np.linalg.norm(v))
        vecs.append(v / nrm if nrm > 1e-9 else v)
    V = np.stack(vecs)
    return V @ V.T


def find_repeats(sim, sec_bars, L, thr, sec_of=None):
    """Every start s (0-based) inside the section where bars s..s+L-1 sound again somewhere else in the song:
    -> [(s, [other starts], mean similarity)]. The other starts are separate spans: none overlaps the first or another, and (with
    `sec_of`, the section each bar is in) none runs across a section line, which would make it part of two different things."""
    m = sim.shape[0]
    b0, b1 = sec_bars
    out_ = []
    for s in range(b0, b1 - L + 2):
        if s + L > m:
            continue
        reps, vals = [], []
        for t in range(0, m - L + 1):
            if abs(t - s) < L:
                continue
            if sec_of is not None and sec_of[t] != sec_of[t + L - 1]:
                continue
            d = np.array([sim[s + j, t + j] for j in range(L)])
            if float(d.mean()) >= thr and float(d.min()) >= thr - 0.1:
                if all(abs(t - u) >= L for u in reps):                      # the first of two overlapping spans stands
                    reps.append(t)
                    vals.append(float(d.mean()))
        if reps:
            out_.append((s, reps, float(np.mean(vals))))
    return out_


def _vocal_fraction(sheet, g, bar0, bars):
    if not sheet or not (sheet.get("vocal") or {}).get("phrases"):
        return None
    a, b = g.start(bar0), g.start(bar0 + bars)
    cov = 0.0
    for ph in sheet["vocal"]["phrases"]:
        cov += max(0.0, min(b, ph["beat1"]) - max(a, ph["beat0"]))
    return min(1.0, cov / max(b - a, 1e-9))


def do_from(run, values, shelf_path, items, a):
    if len(items) != 1:
        raise CreateError("from takes one song: hypnomix loopbox from SONG.wav --sheet SHEET")
    path = Path(items[0]).expanduser()
    if not path.is_file():
        raise CreateError(f"can't find the song '{path.name}'")
    sheet = run.load_sheet(required=False, need_chords=False)
    y, sr = audio.load(path)
    y = audio.as_stereo(y).astype(np.float32)
    peak_db = _db(float(np.max(np.abs(y)))) if y.size else -120.0
    if peak_db < -60.0:
        raise CreateError(f"{path.name} is silent (its peak is {peak_db:.0f} dBFS): there is nothing in it to cut loops from")
    from hypnomix.create.timemap import TimeMap
    if sheet is not None:
        tm = run.timemap()
        n_bars = len(sheet["bars"])
        sections = [{"name": s.get("name") or s["id"], "id": s["id"], "bar0": s["bar0"], "bar1": s["bar1"]} for s in sheet["sections"]] \
            or [{"name": "song", "id": "song", "bar0": 1, "bar1": n_bars}]
        g = S.grid(sheet)
        bar_beat = lambda b: g.start(b)
        src_note = "the bar lines and sections are the lead sheet's"
    else:
        try:
            tm = TimeMap.from_source(path)
        except CreateError:
            raise
        except Exception as e:
            raise CreateError(f"can't find the bar lines in {path.name} ({e}): give the song's lead sheet with --sheet")
        if tm.n_bars is None:
            raise CreateError(f"can't find the bar lines in {path.name}: give the song's lead sheet with --sheet")
        n_bars = tm.n_bars
        sections = [{"name": "song", "id": "song", "bar0": 1, "bar1": n_bars}]
        g = None
        bar_beat = tm.bar_beat
        src_note = "the bar lines were found in the audio (no lead sheet given), and the whole song is one section"
        for n in tm.notes:
            run.warn(n)
    # the bars the audio really has
    bar_a = [int(round(float(tm.sec(bar_beat(b))) * sr)) for b in range(1, n_bars + 2)]
    usable = sum(1 for b in range(1, n_bars + 1) if bar_a[b] <= len(y) + int(0.02 * sr))
    if usable < n_bars:
        run.warn(f"the audio ends in bar {usable + 1}: bars {usable + 1}-{n_bars} of the lead sheet are not in this file and are left out")
    if usable < 2:
        raise CreateError("fewer than two bars of audio: nothing can repeat")
    sections = [dict(s, bar1=min(s["bar1"], usable)) for s in sections if s["bar0"] <= usable]
    sec_of = [-(i + 1) for i in range(usable)]                      # the section each bar is in (a bar in none is a section of its own)
    for si, sec in enumerate(sections):
        for b in range(sec["bar0"], min(sec["bar1"], usable) + 1):
            sec_of[b - 1] = si
    z = _mono_a(y, sr)
    sim = bar_similarity(z, tm, usable)
    thr = float(values["similarity"])
    Ls = [l for l in (8, 6, 4, 3, 2, 1) if l <= values["max_bars"]]
    found = []
    for sec in sections:
        b0, b1 = sec["bar0"] - 1, sec["bar1"] - 1
        pick = None
        for L in Ls:
            if L > b1 - b0 + 1:
                continue
            cand = find_repeats(sim, (b0, b1), L, thr, sec_of)
            if cand:
                def inst_cost(s_, reps_):
                    opts = [s_] + list(reps_)
                    best_ = None
                    for o in opts:
                        vf = _vocal_fraction(sheet, g, o + 1, L) if sheet is not None and g is not None else None
                        key_ = (vf if vf is not None else 0.0, o)
                        if best_ is None or key_ < best_[0]:
                            best_ = (key_, o, vf)
                    return best_
                best = max(cand, key=lambda c: (len(c[1]), c[2], -c[0]))
                ic = inst_cost(best[0], best[1])
                pick = {"section": sec, "L": L, "s": best[0], "at": ic[1], "repeats": [best[0]] + best[1], "sim": best[2], "vocal": ic[2]}
                break
        found.append((sec, pick))
    picks, cut_at = [], {}
    for sec, p in found:                                              # two sections can come to the same bars: cut them once
        if p is None:
            continue
        k = (p["at"], p["L"])
        if k in cut_at:
            p["same_as"] = cut_at[k]["section"]["name"]
            continue
        cut_at[k] = p
        picks.append(p)
    n_repeat = sum(1 for _, p in found if p)
    if len(picks) > values["max_loops"]:
        run.warn(f"{len(picks)} loops can be cut; the first {values['max_loops']} are cut (--max-loops raises it)")
        picks = picks[:values["max_loops"]]
    song_name = _safe(path.stem)
    run.title(f"loops from {path.name}: {n_repeat} of {len(sections)} section{'s' if len(sections) != 1 else ''} repeat"
              + (f" ({len(picks)} cut)" if len(picks) != n_repeat else ""))
    run.say(f"Song: {usable} bars, {tm.describe()}; {src_note}.")
    run.say(f"A loop is a run of whole bars whose audio comes round again elsewhere in the song (alike to {thr:.2f} or more, measured on how each bar "
            f"sounds over its length). It is cut on the bar lines, with a {FADE_MS:g} ms fade on each edge.")
    run.say("")
    for sec, pick in found:
        if pick is None:
            run.say(f"{sec['name']} (bars {sec['bar0']}-{sec['bar1']}): nothing in it comes round again (at {thr:.2f}): no loop")
            continue
        if pick.get("same_as"):
            run.say(f"{sec['name']} (bars {sec['bar0']}-{sec['bar1']}): its loop is the one cut from {pick['same_as']} (the same bars): not cut twice")
            continue
        if pick not in picks:
            run.say(f"{sec['name']} (bars {sec['bar0']}-{sec['bar1']}): a loop is there but --max-loops stops before it")
            continue
        at = pick["at"] + 1
        also = [r for r in pick["repeats"] if r != pick["at"]]
        rs = ", ".join(f"{r + 1}-{r + pick['L']}" if pick["L"] > 1 else str(r + 1) for r in also)
        where = sections[sec_of[pick["at"]]] if sec_of[pick["at"]] >= 0 else sec
        run.say(f"{sec['name']} (bars {sec['bar0']}-{sec['bar1']}): {pick['L']} bar{'s' if pick['L'] != 1 else ''}, also heard at bars {rs}; alike "
                f"{pick['sim']:.2f}; cut from bars {at}-{at + pick['L'] - 1}" + ("" if where is sec else f", in {where['name']}")
                + (f" ({pick['vocal']:.0%} of it is under a sung phrase)" if pick["vocal"] is not None and pick["vocal"] > 0.0
                   else (" (no vocal in it)" if pick["vocal"] == 0.0 else "")))
    stems = {}
    if values["stems"] and sheet is not None:
        for nm, rel in ((sheet.get("source") or {}).get("stems") or {}).items():
            p = Path(rel).expanduser()
            if not p.is_absolute() and run.sheet_path is not None:
                p = run.sheet_path.parent / p
            if p.is_file():
                stems[nm] = p
            else:
                run.warn(f"the stem '{nm}' named in the lead sheet is not at {rel}: left out")
    entries, made = [], []
    for pick in picks:
        s = pick["at"] + 1
        L = pick["L"]
        a0, a1 = bar_a[s - 1], bar_a[s - 1 + L]
        beats = float(bar_beat(s + L) - bar_beat(s))
        secs = (a1 - a0) / float(sr)
        bpm_loop = beats * 60.0 / secs
        key = S.key_at(sheet, s) if sheet is not None else None
        cut_sec = sections[sec_of[pick["at"]]] if sec_of[pick["at"]] >= 0 else pick["section"]
        label = _safe(cut_sec["name"])                                     # named for the section the bars were cut from
        todo = [("mix", y, "mix")]
        for nm, p in stems.items():
            todo.append((nm, None, stem_role(nm)))
        for nm, src, role in todo:
            if src is None:
                ys, _ = audio.load(stems[nm], sr=sr)
                ys = audio.as_stereo(ys).astype(np.float32)
            else:
                ys = src
            seg = np.array(audio.fit(ys[a0:a1], a1 - a0), np.float32, copy=True)
            if _db(float(np.max(np.abs(seg))) if seg.size else 0.0) < -60.0:
                run.say(f"   {nm}: silent in these bars, not cut")
                continue
            seg = _edge_fades(seg, max(2, int(round(FADE_MS * sr / 1000.0))), True, True)
            seg, tp_seg = guard(seg, sr)
            fname = f"{song_name}-{label}-bars{s}-{s + L - 1}" + ("" if nm == "mix" else f"-{_safe(nm)}") + ".wav"
            p_out = run.write_wav(fname, seg, sr, seconds=round(len(seg) / float(sr), 3), samples=len(seg), bars=f"{s}-{s + L - 1}")
            run.say(f"   {fname}: {len(seg)} samples = {len(seg) / float(sr):.3f} s = {L} bars at {_fmt_bpm(bpm_loop)} BPM, {role}, "
                    f"{_lufs(seg, sr):.1f} LUFS, true peak {tp_seg:.1f} dBTP")
            made.append({"name": fname, "bars": L, "bar0": s, "role": role, "samples": len(seg), "bpm": round(bpm_loop, 3)})
            if p_out is not None and values["remember"]:
                entries.append(known_entry(p_out, seg, sr, role, L, bpm_loop, key if role not in ("drums", "texture") else None, "song",
                                           f"cut from {path.name}, bars {s}-{s + L - 1}", beats=beats,
                                           extra={"from_song": path.name, "section": cut_sec["name"]}))
    run.say("")
    if run.writing and values["remember"]:
        n = remember(shelf_path, entries)
        run.say(f"{n} loop{'s' if n != 1 else ''} put on the shelf.")
    elif run.writing:
        run.say("Not put on the shelf (--no-remember).")
    else:
        run.say("With --out DIR they are written as WAV files and put on the shelf.")
    run.say("Checked by measurement: bars that repeat (similarity), exact lengths on the bar lines, true peak. Nothing was judged by ear: "
            "whether a cut is a good loop is for you.")
    return run.finish({"sections": [{"section": s["name"], "bar0": s["bar0"], "bar1": s["bar1"], "loop": (None if p is None else
                       {"bars": p["L"], "bar0": p["at"] + 1, "repeats": [r + 1 for r in p["repeats"]],
                        "also_at": [r + 1 for r in p["repeats"] if r != p["at"]], "same_as": p.get("same_as", ""), "similarity": round(p["sim"], 3)})}
                       for s, p in found], "made": made, "shelf": str(shelf_path)})


# ================================================================ the command
def main(argv=None):
    ap = O.parser("loopbox", __doc__, PARAMS, None, takes=1, group="Settings")
    ap.add_argument("action", choices=ACTIONS, help="index FOLDER... | search | fit LOOP | make | from SONG")
    ap.add_argument("items", nargs="*", help="the folders to index, the loop to fit, or the song to cut loops from")
    for act in ap._actions:
        if act.dest == "lock":
            act.help = "(not used by loopbox)"
    a = ap.parse_intermixed_args(argv)
    values = P.resolve(a, PARAMS)
    if str(a.lock or "").strip():
        raise CreateError("loopbox takes no --lock: it keeps no bars of an earlier take")
    if values["fits"].strip():
        if a.sheet and a.sheet != values["fits"]:
            raise CreateError("give the lead sheet once: --fits SHEET or --sheet SHEET")
        a.sheet = values["fits"]
    note_takes = a.action != "make" and a.takes != 1
    if note_takes:
        a.takes = 1
    shown = _Shown(values, SHOWN[a.action])
    run = O.Run.from_args("loopbox", a, shown)
    run.params = shown
    unused = sorted(n for n in PARAMS if n in values.given and n not in SHOWN[a.action])
    if unused:
        run.warn("not used by " + a.action + ": " + ", ".join("--" + n.replace("_", "-") for n in unused) + " (ignored)")
    if a.out and a.action in ("index", "search"):
        run.warn("--out has no use here: nothing is written except the shelf" if a.action == "index" else "--out has no use here: nothing is written")
        run.out = None
    if note_takes:
        run.warn("--takes only means more variants for make: ignored here")
    sp = shelf_file(values["shelf"])
    if a.action == "index":
        do_index(run, values, sp, a.items)
    elif a.action == "search":
        do_search(run, values, sp, a)
    elif a.action == "fit":
        do_fit(run, values, sp, a.items, a)
    elif a.action == "make":
        do_make(run, values, sp, a.items, a)
    else:
        do_from(run, values, sp, a.items, a)
    return 0
