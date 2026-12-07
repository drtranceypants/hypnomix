"""The standard verbs of every Workshop command: options, the Run object, take folders, manifest, provenance.

THE FIVE RULES this module keeps for every command that uses it
  1. REPORT FIRST. With no --out, a command prints what it would make and writes nothing: the same code path runs, the
     write calls below only record what they would have written.
  2. NEW FILES ONLY. --out DIR makes DIR/<command>-<n>/ (n = the first number not used) and writes there. A file that
     exists is never replaced (CreateError); DIR itself may exist and hold earlier runs.
  3. SAME SEED, SAME BYTES. Nothing in an output depends on the clock except the date in the manifest and provenance
     files, which is read once per run (pass `now="2026-01-31"` to fix it).
  4. PROVENANCE. Beside every output NAME there is NAME.prov.json: command, version, parameters, seed, take, lead-sheet
     hash, "made by rule, no AI model", the date and the output's hash.
  5. A MANIFEST. manifest.json in the folder lists the tool, version, parameters, seed, lock, and every take with its files
     and a notes or audio hash, and a `kept` flag the person (or the app) sets with `mark_kept`.

IN A COMMAND
    def main(argv=None):
        ap = out.parser("drums", __doc__, PARAMS, PRESETS)   # the docstring as help, the common options, the tool's own options
        a = ap.parse_args(argv)
        values = params.resolve(a, PARAMS, PRESETS)
        run = out.Run.from_args("drums", a, values)
        sheet = run.load_sheet()                  # validated; refuses an unapproved sheet with doubtful chords unless --draft
        tm = run.timemap()
        for take in run.take_numbers():           # 1 .. --takes
            part = make_part(sheet, values, rng.rng(run.seed, take, 0, "drums"))
            run.say(out.preview([part], sheet_mod.grid(sheet)))
            run.write_mid(f"take-{take}.mid", [part], tm, take=take, notes=len(part.notes))
        run.finish()                              # writes manifest.json (when writing) and prints the report

Common options: --out DIR, --seed N (1), --takes N (4; `common_args(takes=1)` for tools that make one result), --lock "3,4,9-12"
(bars kept from the previous take in --out), --json (print one JSON document instead of the text), --sheet PATH (the lead
sheet), --draft (go ahead with an unapproved sheet that has doubtful chords), --float (write audio as 32-bit float; the
default is 24-bit PCM, and either way the same input gives the same bytes: Run.write_wav is the one audio writer).

A COMMAND DECLARES WHAT IT CANNOT USE. `out.parser(command, doc, PARAMS, PRESETS, unused=("takes", "lock"))` (or a dict
{"takes": "its own reason"}; the table UNUSED holds the commands that do not say so themselves) names the standard options
the command has no use for. They are left out of its -h, and giving one ends the command the same way everywhere, with one
plain sentence ("hypnomix feel takes no --takes: it makes one result, so there is nothing to choose between"). Asking for
the default (--takes 1) is not refused. With --json a failed Workshop command still prints one JSON document ({"error": ...}).

The label in provenance and manifest files is the real command ("hypnomix drums"). Parts written with write_mid never run past
the end of the sheet's last bar (Run.clip does it; a tool that renders a sketch should render what Run.clip gives).

Run(command, params=None, out=None, seed=1, takes=1, lock=(), as_json=False, sheet_path=None, draft=False, now=None, stream=None,
    keep_float=False)
  Run.from_args(command, args, params=None, now=None)
  .writing / .report_only        whether --out was given
  .seed .takes .lock (a sorted list of bar numbers) .params .date
  .load_sheet(required=True, need_chords=True)
                                 reads --sheet, validates it, applies sheet.require_ready(draft, need_chords): refuses a sheet
                                 with no chords at all (need_chords=False for a tool that never reads chords) and an unapproved
                                 one with doubtful chords; also checks --lock against the song (a bar the song does not have is
                                 one plain sentence). Sets .sheet, .sheet_hash and .warnings (printed in the report). With
                                 required=False and no --sheet, returns None.
  .check_bars(bars, n_bars=None, what="--lock")   a CreateError when a bar is not in the song (bars count 1..n_bars; n_bars
                                 defaults to the loaded sheet's bar count)
  .timemap()                     sheet.timemap(self.sheet)
  .take_numbers()                range(1, takes + 1)
  .title(text)                   what the header line says after "hypnomix <command>:"
  .use_sheet(sheet)              use a lead sheet already in memory instead of --sheet (a tool that made it itself)
  .say(text) / .warn(text)       lines of the report / a note under "Notes:"
  .write_mid(name, parts, timemap, take=None, meter=None, markers=None, **detail)
  .write_wav(name, y, sr, take=None, bits=None, **detail)    24-bit PCM, or 32-bit float with --float; bits 16 or 32 asks for that depth
  .clip(parts) / .song_end_beat()    the parts without what runs past the sheet's last bar (write_mid does this itself)
  .write_text(name, text, take=None, **detail)     .write_json(name, obj, take=None, **detail)
        each returns the Path written (None when report only), records the file in the take, and writes its .prov.json;
        `detail` (notes=12, seconds=8.0 ...) is shown in the report line. A take may hold several files (.mid and .wav).
  .previous() -> {folder, take, manifest} of the newest earlier run of this command in --out (the take flagged kept, else take 1)
  .previous_parts(take=None) -> [Part] read from that take's .mid, or None; for --lock with notes.keep_locked_bars
  .need_lock_source() -> the previous_parts() or a CreateError saying what to do. A tool that takes --lock MUST call it (the
        range check in load_sheet does not know whether an earlier take exists); finish() adds a note to the report when
        --lock was given and nothing ever called it, so the person is not told bars were kept when they were not
  .summary(extra=None) -> the JSON-able dict --json prints (command, version, params, seed, takes, lock, report_only, files, ...)
  .finish(extra=None) -> summary dict; prints the report (or JSON with --json) and writes manifest.json when writing
Other
  parser(command, doc, PARAMS=None, PRESETS=None, takes=4)   the ArgumentParser every command starts from
  parse_lock("3,4,9-12") -> [3, 4, 9, 10, 11, 12]
  mark_kept(folder, takes, kept=True)      set the kept flag of takes in a folder's manifest; load_manifest(folder)
  audio_hash(y) / file_hash(path)
  preview(parts, grid, bar0=1, bar1=None, max_bars=8, sheet=None) -> text   a bar-by-bar step grid of drums, note lists of
        pitched parts, and the chord row when `sheet` is given: what every report shows so a person can read the part
"""
import argparse
import datetime
import hashlib
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

from hypnomix.create import BACKEND, CreateError, version

MAX_TAKES = 16

# THE STANDARD OPTIONS A COMMAND CAN NOT USE. A command declares which of --seed, --takes, --lock, --sheet, --draft, --json and
# --float it cannot use (`out.parser(..., unused=("takes", "lock"))`, or here, for commands that do not say so themselves). An
# option it cannot use is left out of its -h, and giving it ends the command, the same way everywhere, with one plain sentence:
# "hypnomix feel takes no --takes: it makes one result, so there is nothing to choose between". A tool that has its own reason
# passes a dict {"takes": "its reason"} instead of a tuple. Asking for the default value (--takes 1) is not refused.
UNUSED = {
    "chords": ("seed", "takes", "float"),
    "feel": {"seed": "measuring is not random, so the same input always gives the same result",
             "takes": "it makes one measurement, so there is nothing to choose between",
             "lock": "it measures and makes no part to keep bars of", "float": "it writes no audio file of its own"},
    "humanise": ("float",),
    "leadsheet": {"seed": "reading a song is not random, so the same input always gives the same result",
                  "takes": "it makes one sheet, so there is nothing to choose between",
                  "lock": "it reads or corrects one sheet, there are no bars to keep from an earlier take"},
    "hear": ("seed", "lock", "draft"),            # its --from FOLDER names the takes to hear (--takes FOLDER is a hidden alias)
    "land": ("seed", "takes", "lock"),
    "recipe": ("lock",),
}
_WHY = {
    "seed": "nothing in it is random, so the same input always gives the same result",
    "takes": "it makes one result, so there is nothing to choose between",
    "lock": "it makes no part with bars to keep from an earlier take",
    "sheet": "it does not read a lead sheet",
    "draft": "it never reads the lead sheet's chords, so there is nothing to go ahead on",
    "json": "it has no report to print as JSON",
    "float": "it writes no audio file of its own",
}
STANDARD_OPTIONS = ("seed", "takes", "lock", "sheet", "draft", "json", "float")


def _unused_map(command, unused):
    """{option: reason} for the options a command cannot use: `unused` (a tuple of names or a dict of reasons) when the tool
    gives one, else the table above."""
    if unused is None:
        unused = UNUSED.get(command, ())
    if isinstance(unused, dict):
        why = {str(k).lstrip("-"): str(v) for k, v in unused.items()}
    else:
        why = {str(k).lstrip("-"): _WHY.get(str(k).lstrip("-"), "") for k in unused}
    bad = [k for k in why if k not in STANDARD_OPTIONS]
    if bad:
        raise ValueError(f"{command}: {bad[0]!r} is not a standard Workshop option ({', '.join(STANDARD_OPTIONS)})")
    return {k: (v or _WHY[k]) for k, v in why.items()}


class _CreateParser(argparse.ArgumentParser):
    """The parser of a Workshop command: after parsing, an option the command cannot use ends it with one plain sentence."""

    def _check_unused(self, ns):
        for opt, why in getattr(self, "_unused", {}).items():
            default = self._unused_defaults.get(opt)
            if hasattr(ns, opt) and getattr(ns, opt) != default:
                raise CreateError(f"{self.prog} takes no --{opt}: {why}")
        return ns

    def parse_known_args(self, args=None, namespace=None):
        ns, extra = super().parse_known_args(args, namespace)
        return self._check_unused(ns), extra

    def parse_known_intermixed_args(self, args=None, namespace=None):
        # Python 3.12.7+ calls _parse_known_args2 internally instead of parse_known_args.
        ns, extra = super().parse_known_intermixed_args(args, namespace)
        return self._check_unused(ns), extra


def common_args(parser, takes=4, unused=None):
    """The options every Workshop command has. `unused` names the standard options the command cannot use (see UNUSED): they
    stay parseable but are left out of -h, and Run refuses them with one plain sentence."""
    gone = _unused_map(getattr(parser, "_command", ""), unused if unused is not None else ())
    hide = argparse.SUPPRESS
    g = parser.add_argument_group("Workshop options (the same on every Workshop command)")
    g.add_argument("--out", metavar="DIR", default=None,
                   help="write the result as NEW files in DIR/<command>-<n>/ (never over a file). Without --out the command only "
                        "prints what it would make and writes nothing")
    g.add_argument("--seed", type=int, default=1, metavar="N", help=hide if "seed" in gone else
                   "the random seed; the same seed gives the same result (default 1)")
    takes = 1 if "takes" in gone else takes
    g.add_argument("--takes", type=int, default=takes, metavar="N", help=hide if "takes" in gone else
                   f"how many variants to make to choose from (default {takes}, at most {MAX_TAKES})")
    g.add_argument("--lock", default="", metavar="BARS", help=hide if "lock" in gone else
                   "bars to keep from the previous take written in --out, as 3,4,9-12; the other bars are made again")
    g.add_argument("--json", action="store_true", help=hide if "json" in gone else
                   "print one JSON document instead of the text report")
    g.add_argument("--sheet", default=None, metavar="PATH", help=hide if "sheet" in gone else
                   "the lead sheet (sheet.json) of the song")
    g.add_argument("--draft", action="store_true", help=hide if "draft" in gone else
                   "go ahead even though the lead sheet is not approved and holds chords it was not sure of")
    g.add_argument("--float", action="store_true", help=hide if "float" in gone else
                   "write audio as 32-bit float instead of the default 24-bit (24-bit files are smaller; both are the same "
                   "bytes every run)")
    parser._unused = gone
    parser._unused_defaults = {"seed": 1, "takes": takes, "lock": "", "json": False, "sheet": None, "draft": False, "float": False}
    return parser


def parser(command, doc, PARAMS=None, PRESETS=None, takes=4, group=None, unused=None):
    """An ArgumentParser for a Workshop command: the module docstring as help, the common options, and the tool's own
    options from its PARAMS and PRESETS tables (hypnomix.create.params). `unused` declares the standard options the command
    cannot use (a tuple of names such as ("takes", "lock"), or a dict {name: reason}); see UNUSED."""
    from hypnomix.create import params as P
    ap = _CreateParser(prog=f"hypnomix {command}", description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap._command = command
    if PARAMS:
        P.add_args(ap, PARAMS, PRESETS, group=group or "Settings")
    common_args(ap, takes, unused if unused is not None else UNUSED.get(command, ()))
    return ap


def parse_lock(text, flag="--lock"):
    """'3,4,9-12' -> [3, 4, 9, 10, 11, 12] (sorted, no repeats). Empty -> []. `flag` is the option name the messages use."""
    if text is None or str(text).strip() == "":
        return []
    out = set()
    for item in re.split(r"[,\s]+", str(text).strip()):
        if not item:
            continue
        m = re.match(r"^(\d+)(?:\s*-\s*(\d+))?$", item)
        if not m:
            raise CreateError(f"can't read the bars {item!r} in {flag} (write them like 3,4,9-12)")
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if a < 1 or b < a:
            raise CreateError(f"{flag} bar range {item!r}: bars count from 1 and a range goes upward")
        if b - a > 2000:
            raise CreateError(f"{flag} range {item!r} is too long")
        out.update(range(a, b + 1))
    return sorted(out)


# ---------------------------------------------------------------- hashes
def audio_hash(y):
    a = np.asarray(y, np.float64)
    q = np.round(np.clip(a, -1.0, 1.0) * 32767.0).astype("<i2")
    h = hashlib.sha256(str(a.shape).encode("ascii"))
    h.update(q.tobytes())
    return h.hexdigest()[:16]


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def text_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- the Run
class Run:
    def __init__(self, command, params=None, out=None, seed=1, takes=1, lock=(), as_json=False, sheet_path=None,
                 draft=False, now=None, stream=None, keep_float=False):
        if not isinstance(seed, int):
            raise CreateError("--seed must be a whole number")
        if not 1 <= int(takes) <= MAX_TAKES:
            raise CreateError(f"--takes must be between 1 and {MAX_TAKES}")
        self.command = command
        self.params = params if params is not None else {}
        self.out = Path(out).expanduser() if out else None
        if self.out is not None and self.out.exists() and not self.out.is_dir():
            raise CreateError(f"--out {self.out.name} is a file, not a folder")
        self.seed, self.takes = int(seed), int(takes)
        self.lock = sorted(set(lock)) if not isinstance(lock, str) else parse_lock(lock)
        self.json = bool(as_json)
        self.sheet_path = Path(sheet_path).expanduser() if sheet_path else None
        self.draft = bool(draft)
        self.keep_float = bool(keep_float)          # --float: write audio as 32-bit float (the default is 24-bit PCM)
        if now is None:
            self.date = datetime.date.today().isoformat()
        elif hasattr(now, "isoformat"):
            self.date = now.isoformat()[:10]
        else:
            self.date = str(now)
        self.stream = stream
        self.sheet, self.sheet_hash = None, ""
        self.warnings, self.lines = [], []
        self._folder = None
        self._takes = {}            # n -> {"n", "files": [...], "hash", "kept", "locked_bars"}
        self._extra = []            # files that belong to no take
        self._planned = []
        self._prev = None
        self._title = ""
        self._lock_used = False

    @classmethod
    def from_args(cls, command, args, params=None, now=None):
        lock = parse_lock(getattr(args, "lock", ""))
        return cls(command, params, getattr(args, "out", None), getattr(args, "seed", 1), getattr(args, "takes", 1), lock,
                   getattr(args, "json", False), getattr(args, "sheet", None), getattr(args, "draft", False), now,
                   keep_float=getattr(args, "float", False))

    @property
    def writing(self):
        return self.out is not None

    @property
    def report_only(self):
        return self.out is None

    def take_numbers(self):
        return list(range(1, self.takes + 1))

    # ------------------------------------------------------------ the sheet
    def check_bars(self, bars, n_bars=None, what="--lock"):
        """A CreateError unless every bar in `bars` is a bar of the song (1 .. n_bars; the loaded sheet's by default)."""
        if n_bars is None:
            if self.sheet is None:
                return
            n_bars = len(self.sheet["bars"])
        bad = [b for b in bars if not 1 <= b <= n_bars]
        if bad:
            raise CreateError(f"{what} names bar {bad[0]} but the song has {n_bars} bar{'s' if n_bars != 1 else ''}")

    def load_sheet(self, required=True, need_chords=True):
        from hypnomix.create import sheet as S
        if self.sheet_path is None:
            if required:
                raise CreateError("this command needs the song's lead sheet: give --sheet PATH (make one with hypnomix leadsheet)")
            return None
        self.sheet = S.load(self.sheet_path)
        self.sheet_hash = S.sheet_hash(self.sheet)
        self.check_bars(self.lock)
        for w in S.require_ready(self.sheet, self.draft, need_chords=need_chords):
            self.warn(w + (" (going ahead because of --draft)" if self.draft and "no chord" not in w else ""))
        return self.sheet

    def use_sheet(self, sheet):
        """Use a sheet already in memory (a tool that made it itself)."""
        from hypnomix.create import sheet as S
        self.sheet = sheet
        self.sheet_hash = S.sheet_hash(sheet)
        return sheet

    def timemap(self):
        from hypnomix.create import sheet as S
        return S.timemap(self.sheet)

    # ------------------------------------------------------------ the report
    def title(self, text):
        self._title = text

    def say(self, text=""):
        self.lines.append(str(text))

    def warn(self, text):
        if text not in self.warnings:
            self.warnings.append(str(text))

    # ------------------------------------------------------------ the folder
    def folder(self):
        """The folder of this run (made on first use; only when writing)."""
        if not self.writing:
            return None
        if self._folder is None:
            try:
                self.out.mkdir(parents=True, exist_ok=True)
                n = 1
                while self._folder is None:
                    try:
                        (self.out / f"{self.command}-{n}").mkdir()            # never reuse a folder, even in a race
                        self._folder = self.out / f"{self.command}-{n}"
                    except FileExistsError:
                        n += 1
            except OSError as e:
                raise CreateError(f"can't make a folder in --out {self.out}: {e.strerror or e}")
        return self._folder

    def _take(self, n):
        t = self._takes.get(n)
        if t is None:
            t = self._takes[n] = {"n": n, "files": [], "hash": "", "kept": False, "locked_bars": list(self.lock)}
        return t

    def _prov(self, name, take, data_hash, kind):
        return {"output": name, "output_kind": kind, "output_hash": data_hash, "command": f"hypnomix {self.command}",
                "tool": f"hypnomix {self.command}", "version": version(), "params": _plain(self.params), "seed": self.seed,
                "take": take, "locked_bars": list(self.lock),
                "lead_sheet": self.sheet_path.name if self.sheet_path else "", "lead_sheet_hash": self.sheet_hash,
                "made_by": BACKEND, "date": self.date}

    def _record(self, name, kind, take, content_hash, detail, path):
        entry = {"name": name, "kind": kind, "hash": content_hash}
        if detail:
            entry["detail"] = _plain(detail)
        (self._take(take)["files"] if take is not None else self._extra).append(entry)
        if take is not None:
            t = self._take(take)
            t["hash"] = text_hash("|".join(f["hash"] for f in t["files"]))
        self._planned.append({"name": name, "kind": kind, "take": take, "detail": dict(detail), "written": path is not None})

    def _target(self, name):
        if "/" in name or "\\" in name or name.startswith("."):
            raise CreateError(f"the output name {name!r} must be a plain file name")
        return self.folder() / name

    def _write(self, name, kind, take, content_hash, detail, writer):
        if not self.writing:
            self._record(name, kind, take, content_hash, detail, None)
            return None
        path = self._target(name)
        if path.exists():
            raise CreateError(f"{name} already exists in {path.parent.name}: a Workshop tool never writes over a file")
        try:
            writer(path)
            prov = path.with_name(path.name + ".prov.json")
            if prov.exists():
                raise CreateError(f"{prov.name} already exists: a Workshop tool never writes over a file")
            self._record(name, kind, take, content_hash, detail, path)
            _write_json_file(prov, self._prov(name, take, file_hash(path), kind))
        except OSError as e:
            raise CreateError(f"can't write {name} in {path.parent.name}: {e.strerror or e}")
        return path

    def song_end_beat(self):
        """The beat where the lead sheet's last bar ends (None without a sheet)."""
        if self.sheet is None or not self.sheet.get("bars"):
            return None
        b = self.sheet["bars"][-1]
        return float(b["beat0"]) + float(b["beats"])

    def clip(self, parts):
        """The parts, never running past the end of the sheet's last bar: a note that starts at or after the end is left out and
        one held over it ends there (the parts given are not changed). A tool that renders a sketch from the parts it writes
        should render these, so the sound and the MIDI end together. Without a lead sheet the parts come back as they are."""
        from hypnomix.create import notes as N
        parts = list(parts)
        end = self.song_end_beat()
        if end is None:
            return parts
        over = max([n.end - end for p in parts for n in p.notes if n.start_beat < end] or [0.0])
        out, dropped, shortened = N.clip_parts(parts, end)
        if dropped:
            self.warn(f"{dropped} note{'s' if dropped != 1 else ''} came after the end of the song's last bar and "
                      f"{'were' if dropped != 1 else 'was'} left out")
        if shortened and over > 1.0 / N.SLOTS_PER_BEAT:
            self.warn(f"{shortened} note{'s' if shortened != 1 else ''} ran past the end of the song and "
                      f"{'were' if shortened != 1 else 'was'} cut where the last bar ends")
        return out

    def write_mid(self, name, parts, timemap, take=None, meter=None, markers=None, **detail):
        from hypnomix.create import notes as N, smf
        parts = self.clip(parts)
        meter = tuple(meter) if meter else tuple(getattr(timemap, "meter", (4, 4)))
        detail.setdefault("notes", sum(len(p.notes) for p in parts))
        for w in smf.check_notes(parts):
            self.warn(w)
        return self._write(name, "mid", take, N.notes_hash(parts), detail,
                           lambda p: smf.write_smf(p, parts, timemap, meter=meter, markers=markers, name=name))

    def write_wav(self, name, y, sr, take=None, bits=None, **detail):
        """The one place a Workshop tool writes audio. 24-bit PCM unless --float was given (then 32-bit float); `bits` (16, 24
        or 32) asks for a depth a tool lets the person choose: 16 and 32 are kept, 24 is what --float turns into float.
        Either way the same input gives the same bytes."""
        from hypnomix.create import audio
        bits = audio.default_bits(self.keep_float) if bits in (None, 24) else bits
        y = np.asarray(y)
        detail.setdefault("seconds", round(len(y) / float(sr), 3))
        return self._write(name, "wav", take, audio_hash(y), detail, lambda p: audio.save(p, y, sr, bits))

    def write_text(self, name, text, take=None, **detail):
        def w(p):
            p.write_text(text, encoding="utf-8")
        return self._write(name, "text", take, text_hash(text), detail, w)

    def write_json(self, name, obj, take=None, **detail):
        text = json.dumps(_plain(obj), indent=1, sort_keys=True)
        return self._write(name, "json", take, text_hash(text), detail,
                           lambda p: p.write_text(text + "\n", encoding="utf-8"))

    # ------------------------------------------------------------ the last run
    def _runs(self):
        if self.out is None or not self.out.is_dir():
            return []
        found = []
        for d in self.out.iterdir():
            m = re.match(rf"^{re.escape(self.command)}-(\d+)$", d.name)
            if m and d.is_dir() and (d / "manifest.json").is_file() and d != self._folder:
                found.append((int(m.group(1)), d))
        return sorted(found)

    def previous(self):
        runs = self._runs()
        if not runs:
            return None
        folder = runs[-1][1]
        man = load_manifest(folder)
        if man is None:
            return None
        takes = man.get("takes", [])
        kept = [t["n"] for t in takes if t.get("kept")]
        n = kept[0] if kept else (takes[0]["n"] if takes else None)
        return {"folder": folder, "take": n, "manifest": man}

    def previous_parts(self, take=None):
        from hypnomix.create import smf
        p = self.previous()
        if p is None:
            return None
        n = take or p["take"]
        for t in p["manifest"].get("takes", []):
            if t["n"] == n:
                for f in t["files"]:
                    if f["kind"] == "mid" and (p["folder"] / f["name"]).is_file():
                        return smf.read_smf(p["folder"] / f["name"])[0]
        return None

    def need_lock_source(self):
        self._lock_used = True
        if not self.lock:
            return None
        if not self.writing:
            raise CreateError("--lock keeps bars from the previous take written in --out: give --out DIR (the same folder as before)")
        parts = self.previous_parts()
        if parts is None:
            raise CreateError(f"--lock found no earlier hypnomix {self.command} run in {self.out.name}: make one first with --out, "
                              f"then lock the bars you like")
        return parts

    # ------------------------------------------------------------ the end
    def summary(self, extra=None):
        d = {"command": f"hypnomix {self.command}", "version": version(), "params": _plain(self.params), "seed": self.seed,
             "takes": self.takes, "lock": list(self.lock), "report_only": self.report_only, "date": self.date,
             "lead_sheet_hash": self.sheet_hash, "warnings": list(self.warnings), "made_by": BACKEND,
             "files": _plain(self._planned),
             "folder": self._folder.name if self._folder else None}
        if extra:
            d.update(_plain(extra))
        return d

    def manifest(self):
        return {"tool": f"hypnomix {self.command}", "version": version(), "command": self.command,
                "params": _plain(self.params), "seed": self.seed, "lock": list(self.lock), "takes_requested": self.takes,
                "lead_sheet": self.sheet_path.name if self.sheet_path else "", "lead_sheet_hash": self.sheet_hash,
                "date": self.date, "made_by": BACKEND, "warnings": list(self.warnings),
                "takes": [self._takes[k] for k in sorted(self._takes)], "files": list(self._extra)}

    def finish(self, extra=None):
        stream = self.stream or sys.stdout
        if self.lock and not self._lock_used:
            self.warn("--lock was given but this command did not read an earlier take, so no bars were kept")
        if self.draft and self.sheet is None:
            self.warn("--draft was given but no lead sheet was read (--sheet), so it changed nothing")
        if self.writing and self._folder is not None:
            _write_json_file(self._folder / "manifest.json", self.manifest())
        s = self.summary(extra)
        if self.json:
            print(json.dumps(s, indent=1, sort_keys=True), file=stream)
            return s
        head = f"hypnomix {self.command}" + (f": {self._title}" if self._title else "")
        head += f"   seed {self.seed}" + (f", {self.takes} takes" if self.takes > 1 else "")
        if self.lock:
            head += f", bars kept: {_ranges(self.lock)}"
        print(head, file=stream)
        for l in self.lines:
            print(l, file=stream)
        if self.params and hasattr(self.params, "report"):
            rep = self.params.report()
            if rep:
                print("Settings", file=stream)
                for l in rep:
                    print(l, file=stream)
        if self.warnings:
            print("Notes:", file=stream)
            for w in self.warnings:
                print(f"  - {w}", file=stream)
        if self.report_only:
            if self._planned:
                print("Report only: nothing was written. With --out DIR it would write:", file=stream)
                for f in self._planned:
                    print(f"  {f['name']}" + (f"  ({_detail(f['detail'])})" if f["detail"] else ""), file=stream)
                print("  (and a .prov.json beside each, and manifest.json)", file=stream)
            else:
                print("Report only: nothing was written. Add --out DIR to write the result as new files.", file=stream)
        else:
            if self._folder is not None:
                print(f"Wrote {len(self._planned)} file{'s' if len(self._planned) != 1 else ''} (each with a .prov.json) and "
                      f"manifest.json to {self._folder}", file=stream)
            else:
                print("Nothing to write.", file=stream)
        return s


def _detail(d):
    return ", ".join(f"{k} {v}" for k, v in d.items())


def _ranges(bars):
    bars = sorted(bars)
    out, i = [], 0
    while i < len(bars):
        j = i
        while j + 1 < len(bars) and bars[j + 1] == bars[j] + 1:
            j += 1
        out.append(str(bars[i]) if i == j else f"{bars[i]}-{bars[j]}")
        i = j + 1
    return ",".join(out)


def _plain(x):
    """JSON-able copy: numpy numbers to Python, tuples to lists, Paths to names."""
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [_plain(v) for v in x]
    if isinstance(x, np.generic):
        return x.item()
    if isinstance(x, np.ndarray):
        return _plain(x.tolist())
    if isinstance(x, Path):
        return x.name
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def _write_json_file(path, obj):
    path = Path(path)
    if path.exists():
        raise CreateError(f"{path.name} already exists: a Workshop tool never writes over a file")
    try:
        path.write_text(json.dumps(_plain(obj), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as e:
        raise CreateError(f"can't write {path.name}: {e.strerror or e}")


def load_manifest(folder):
    f = Path(folder) / "manifest.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def mark_kept(folder, takes, kept=True):
    """Set (or clear) the kept flag of takes in a run folder's manifest. The one place a Workshop file is rewritten:
    it only changes the flag, and the earlier manifest is kept as manifest.json.bak."""
    from hypnomix.core import atomic
    man = load_manifest(folder)
    if man is None:
        raise CreateError(f"{Path(folder).name} has no manifest.json: it is not a Workshop run folder")
    want = set(takes)
    have = {t["n"] for t in man["takes"]}
    if want - have:
        raise CreateError(f"no such take: {', '.join(str(x) for x in sorted(want - have))}")
    for t in man["takes"]:
        if t["n"] in want:
            t["kept"] = bool(kept)
    atomic.write_json(Path(folder) / "manifest.json", man, indent=1, sort_keys=True)
    return man


# ---------------------------------------------------------------- the text preview
def _name(p):
    from hypnomix.create.notes import DRUM_NAMES, pitch_name
    return DRUM_NAMES.get(p) or pitch_name(p)


def _chord_tag(sheet, bar, lead):
    from hypnomix.create import sheet as S
    if sheet and 1 <= bar <= len(sheet["bars"]):
        return lead + S._bar_cell(sheet["bars"][bar - 1])
    return ""


def _chart_beat(b):
    """A position in a bar as a chart prints it: on its slot (a few ms of feel are not shown, so a downbeat reads 1, not 0.998),
    otherwise to three places."""
    s = round(b * 12) / 12.0
    return s if abs(b - s) < 0.03 else round(b, 3)


def preview(parts, grid, bar0=1, bar1=None, max_bars=8, sheet=None):
    from hypnomix.create.notes import SLOTS_PER_BEAT, beat_in_bar, in_bars, pitch_name
    bar1 = grid.n if bar1 is None else min(bar1, grid.n)
    shown = list(range(bar0, bar1 + 1))[:max_bars]
    lines = []
    for p in parts:
        lines.append(f"{p.name} ({str(p.role) + ', ' if p.role else ''}{len(p.notes)} note{'s' if len(p.notes) != 1 else ''})")
        if not p.notes:
            continue
        if p.is_drum:
            slots_all = [int(round(beat_in_bar(n, grid) * SLOTS_PER_BEAT)) for n in p.notes]
            step = math.gcd(SLOTS_PER_BEAT, *[s for s in slots_all if s]) if any(slots_all) else 3
            step = 3 if step % 3 == 0 else max(1, step)          # sixteenths at the coarsest; finer for triplets
            pitches = sorted({n.pitch for n in p.notes}, key=lambda q: (q != 36, q != 38, q))
            for bar in shown:
                nb = grid.length(bar)
                width = int(round(nb * SLOTS_PER_BEAT / step))
                lines.append(f"  bar {bar}" + _chord_tag(sheet, bar, "  "))
                inbar = in_bars(p.notes, grid, bar)
                for pitch in pitches:
                    row = ["."] * width
                    for n in inbar:
                        if n.pitch != pitch:
                            continue
                        k = int(round(beat_in_bar(n, grid) * SLOTS_PER_BEAT / step))
                        if 0 <= k < width:
                            row[k] = "X" if n.vel >= 100 else "x" if n.vel >= 70 else "o"
                    beat_w = SLOTS_PER_BEAT // step if SLOTS_PER_BEAT % step == 0 else width
                    cells = "|".join("".join(row[i:i + beat_w]) for i in range(0, width, beat_w))
                    lines.append(f"    {_name(pitch):<10}|{cells}|")
        else:
            for bar in shown:
                inbar = sorted(in_bars(p.notes, grid, bar), key=lambda n: (n.at, n.pitch))
                tag = _chord_tag(sheet, bar, " ")
                body = " ".join(f"{pitch_name(n.pitch)}@{_chart_beat(beat_in_bar(n, grid)) + 1:g}" for n in inbar[:12])
                lines.append(f"  bar {bar}{tag}: " + (body + (" ..." if len(inbar) > 12 else "") if inbar else "(rest)"))
        if bar1 - bar0 + 1 > len(shown):
            lines.append(f"  ... {bar1 - bar0 + 1 - len(shown)} more bars")
    if parts and any(p.is_drum for p in parts):
        lines.append("  (X hard, x medium, o soft)")
    return "\n".join(lines)
