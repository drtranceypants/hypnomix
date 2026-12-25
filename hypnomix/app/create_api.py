"""The Workshop tab's server side: make music with the Workshop tools from one page, report first, new files only.

  GET  /create.js                the page's script                      GET /api/create/state?song=SLUG
  GET  /api/create/params?cmd=   the controls of one Workshop tool        GET /api/create/audio?song=&take=&kind=
  POST /api/create/sheet         new | read | edit | choose | approve    POST /api/create/make
  POST /api/create/keep          keep a take, or not                    POST /api/create/reroll
  POST /api/create/land          report first, then write (ok: true)   POST /api/create/tidy   free disk space
  POST /api/create/together      the kept parts as one sketch (hear --parts); its sound is GET /api/create/audio?take=together

Everything lives in the app's own work folder, one folder per song: <work>/create/<song>/ holds the lead sheet in numbered
versions (sheets/sheet-N.json: an edit is a NEW version, nothing is written over a file), one folder per make (runs/N/), the
audition files, and song.json (what was kept, with which settings and seed). Every tool runs as a job through the
server's run_job (one at a time, with a log and a Stop button), exactly as you would type it, report first: first without
--out (nothing is written), then with --out. Nothing is written outside the work folder until the Land click, and then only the
one thing land is documented to write beside a session (a new copy of a Live set or a REAPER project, never over anything).
The tools' own sentences are shown with their command-line options named as the page's controls (plain()): there is no command
line here. A song that came as stems with no mix is heard as their sum, made once into <song>/mix/ (song_audio).

What this page checks before it lets a request through: the song is one of its own folders (a plain name, never a path); a
tool is one of the Workshop commands; every setting is one of that tool's own parameters, of the right kind and in its range
(the tool's own table decides); a source file is an existing audio file or a take of this song; no setting may name a file
(the app chooses every file itself); the audio route serves only WAV files that belong to a take of the song, by take and kind,
never by a path. Writing a lead sheet edit, keeping a take and every POST need the page's token like every other tab.
"""
import copy
import hashlib
import importlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

LOCK = threading.RLock()                 # the song files are read and changed by the page's requests and by a job's thread
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()\-]{0,79}$")
AUDIO_EXT = (".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".ogg")
MAX_TAKES = 8
MAX_BARS = 600
HOUSE = "made by rule, no AI model"
FAILS = {}                               # job id -> the failing tool's own one sentence (the job's log tail reads badly)
RESTARTED = "The app was restarted while this was running. Nothing was kept."
LEADSHEET_WAIT = 120                    # seconds a lead sheet correction may take (it reads a sheet, not audio)
# a setting that would name a file: the app chooses every file itself, so these are never taken from a request
PATHY = {"shelf", "song", "fits", "midi", "sheet", "out", "loop_file", "source", "stems", "mix", "path", "folder", "file", "drums",
         "envelope_file", "like"}

# The cards of "Add a part". A card has one or more modes (one Workshop command each). src: None = needs only the lead sheet,
# "audio" = needs a recording to work on (the song's own, a kept part, or a file), "song" = the song's own recording.
CARDS = [
    dict(id="drums", title="Drums", about="a drum part that fits the song's grid, feel and sections", out="midi",
         modes=[dict(id="drums", cmd="drums", src=None, takes=4)]),
    dict(id="bass", title="Bass", about="a bass line that follows the chords and the kick", out="midi",
         modes=[dict(id="bass", cmd="part", role="bass", src=None, takes=4, hide=["role"])]),
    dict(id="pad", title="Pad", about="sustained chords with smooth voice leading", out="midi",
         modes=[dict(id="pad", cmd="part", role="pad", src=None, takes=4, hide=["role"])]),
    dict(id="arp", title="Arp", about="the chords played as a running pattern", out="midi",
         modes=[dict(id="arp", cmd="part", role="arp", src=None, takes=4, hide=["role"])]),
    dict(id="counter", title="Counter-melody", about="a second line that answers the vocal in its gaps", out="midi",
         modes=[dict(id="counter", cmd="part", role="counter", src=None, takes=4, hide=["role"])]),
    dict(id="hook", title="Hook", about="a short melody that comes round again", out="midi",
         modes=[dict(id="hook", cmd="part", role="hook", src=None, takes=4, hide=["role"])]),
    dict(id="loop", title="Loop", about="starter loops from the song's tempo, key and chords, or cut out of the song itself", out="audio",
         modes=[dict(id="make", label="A starter pack", cmd="loopbox", args=["make"], src=None, takes=1, each=True, fixed={"remember": False}),
                dict(id="from", label="Cut from the song", cmd="loopbox", args=["from", "{src}"], src="song", takes=1, each=True,
                     fixed={"remember": False})]),
    dict(id="texture", title="Texture", about="clouds of tiny grains made from a recording", out="audio",
         modes=[dict(id="texture", cmd="granulate", src="audio", takes=2)]),
    dict(id="sampler", title="Sampler", about="play a part on an instrument made from a short recording", out="audio",
         modes=[dict(id="sampler", cmd="sampler", src="audio", takes=1, midi=True,
                     hide=["bars", "to_song_end", "rate", "tuning_cents", "rr_ms", "resample_max", "loop_ms", "xfade_ms", "track"])]),
    dict(id="chop", title="Chop", about="re-cut a recording on its own hits", out="audio",
         modes=[dict(id="chop", cmd="chop", src="audio", takes=4)]),
    dict(id="stack", title="Stack", about="a choir that follows the chords, built from a vocal", out="audio",
         modes=[dict(id="stack", cmd="stack", src="audio", takes=2)]),
    dict(id="space", title="Space", about="a reverb or an echo, in time with the song", out="audio",
         modes=[dict(id="reverb", label="Reverb", cmd="reverb", src="audio", takes=4),
                dict(id="echo", label="Echo", cmd="echo", src="audio", takes=4)]),
    dict(id="wear", title="Wear", about="worn tape and lo-fi wear: wobble, noise, dropouts, lost highs", out="audio",
         modes=[dict(id="wear", cmd="degrade", src="audio", takes=4)]),
    dict(id="pulse", title="Pulse", about="a held sound gated by the song's own drum hits", out="audio",
         modes=[dict(id="pulse", cmd="pulse", src="optional", takes=4)]),
    dict(id="recipes", title="Recipes", about="several steps in order, as one named recipe", out="audio",
         modes=[dict(id="recipe", cmd="recipe", src="optional", takes=1, special="recipe")]),
]


# ---------------------------------------------------------------- small helpers
def _sv():
    from hypnomix.app import server as SV
    return SV


def _fail(msg):
    raise ValueError(msg)


def _create_error():
    from hypnomix.create import CreateError
    return CreateError


def _plain(e):
    return str(e) if str(e) else e.__class__.__name__


# what a command-line flag is called on this page: the control of the same name (a flag's dashes are spaces), or these words
FLAG_WORDS = {"sheet": "the lead sheet", "draft": "\"go ahead as a draft\"", "bpm": "a tempo", "set": "a correction", "out": "an output folder"}
FLAG = re.compile(r"(?<![\w/.\-])--([a-z][a-z0-9]*(?:-[a-z0-9]+)*)")


def plain(text):
    """The tools' sentences are written for the command line ("--styles lists them", "give --bpm", "fix with --set ..."). On this page
    there is no command line: a flag is the control of the same name, or the sentence names the button. Used on every sentence of a tool
    that the page shows next to a control, a question or a failure."""
    s = str(text or "")
    s = re.sub(r"Play the click(?: \(--click\))? to check; answer ok when they are right\.",       # the page has no click of its own until a part exists
               "Make any part below and play it \"With click\" to check them, then press \"The bar lines are right\".", s)
    s = re.sub(r"\(hypnomix leadsheet makes it, or typed lines do\)", "(the lead sheet reader makes it, or typed lines do)", s)
    s = s.replace(" (read them from a drum recording with hypnomix feel, or give --drums FILE)",          # a song started from chords has no drums yet
                  ": keep a Drums take first (Pulse then follows its hits), or start from a recording that has drums")
    s = re.sub(r"`?(?<!\()\bhypnomix (feel|chords|leadsheet|drums|part|hear|land|humanise|pulse|chop|granulate|sampler|stack|reverb|echo|degrade|loopbox|recipe)\b`?", r"\1", s)
    s = s.replace("the hypnomix home", "hypnomix's own folder")
    s = re.sub(r"\s*\(--[a-z][a-z0-9-]* lists them\)", "", s)
    s = re.sub(r"\s*\(--click\)", "", s)
    s = re.sub(r"\(ok, or fix with --set \"[^\"]*\"\)", "(or fix it with \"Correct the key or a section\", below)", s)
    s = re.sub(r"(?:, )?or fix with --set \"[^\"]*\"", " (or fix it with \"Correct the key or a section\", below)", s)
    return FLAG.sub(lambda m: FLAG_WORDS.get(m.group(1), m.group(1).replace("-", " ")), s)


def plain_land(text):
    """land's report for a person: the lines that only echo the command line (the Settings block, "hypnomix land:" and its seed, the
    --out talk) are put as what happens on this page, and the flags left are the controls' names (plain())."""
    out, skip = [], False
    for l in str(text or "").splitlines():
        if l.strip() == "Settings":
            skip = True
            continue
        if skip and l.startswith("  "):
            continue
        skip = False
        out.append(l)
    s = "\n".join(out)
    s = re.sub(r"^hypnomix land: (.*?)(?:\s+seed \d+)?\s*$", r"Landing \1", s, count=1, flags=re.M)
    s = re.sub(r"^Report only: nothing was written\. With --out DIR it would write:", "Nothing has been written yet. The second button would write these files:", s, flags=re.M)
    s = s.replace("in the folder that --out makes (land-<n>) with the parts' files", "in this song's landed folder, with the parts' files")
    s = s.replace("not in --out", "not in this app's folder").replace("the one place land writes outside --out", "the one place landing writes outside this app's folder")
    s = s.replace("(--to files)", "(you chose only files)").replace("(--to auto)", "(you chose files and a session)")
    s = re.sub(r"(?<![\d.])-0\.00(?=\D)", "0.00", s)
    return plain(s)


def root():
    d = _sv().work() / "create"
    d.mkdir(parents=True, exist_ok=True)
    return d


_WIN_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL"} | {f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10)})


def slug_of(name):
    s = re.sub(r"[^A-Za-z0-9 ._()\-]+", "-", str(name)).strip(" .-_") or "song"
    s = s[:60].strip(" .-_") or "song"
    if s.split(".", 1)[0].upper() in _WIN_RESERVED:
        s = f"song-{s}"[:60]
    return s


def song_dir(slug, must_exist=True):
    """The song's folder inside <work>/create/: a plain name, never a path."""
    if not isinstance(slug, str) or not SLUG.match(slug) or slug in (".", ".."):
        _fail("that is not one of this page's songs")
    d = (root() / slug).resolve()
    if root().resolve() not in d.parents:
        _fail("that is not one of this page's songs")
    if must_exist and not (d / "song.json").is_file():
        _fail("that is not one of this page's songs")
    return d


def unique_slug(base):
    s, n = base, 1
    while (root() / s).exists():
        n += 1
        s = f"{base} ({n})"
    return s


def load_song(slug):
    d = song_dir(slug)
    try:
        return json.loads((d / "song.json").read_text(encoding="utf-8")), d
    except (OSError, ValueError):
        _fail("this song's file could not be read")


def save_song(d, st):
    from hypnomix.core import atomic
    with LOCK:
        atomic.write_json(Path(d) / "song.json", st, indent=1)


def update_song(slug, fn):
    """Read, change, write: one at a time (a job's thread and a request may both change a song)."""
    with LOCK:
        st, d = load_song(slug)
        fn(st)
        save_song(d, st)
        return st


def sheet_files(d):
    f = []
    for p in (Path(d) / "sheets").glob("sheet-*.json"):
        m = re.match(r"^sheet-(\d+)\.json$", p.name)
        if m:
            f.append((int(m.group(1)), p))
    return sorted(f)


def current_sheet_path(d):
    f = sheet_files(d)
    if not f:
        _fail("this song has no lead sheet yet")
    return f[-1][1]


def load_sheet(path):
    from hypnomix.create import sheet as S
    try:
        return S.load(path)
    except _create_error() as e:
        raise ValueError(_plain(e))


def save_new_sheet(d, sheet):
    """The sheet as the next numbered version: edits never write over a file."""
    from hypnomix.create import sheet as S
    (Path(d) / "sheets").mkdir(parents=True, exist_ok=True)
    f = sheet_files(d)
    n = f[-1][0] + 1 if f else 1
    p = Path(d) / "sheets" / f"sheet-{n}.json"
    try:
        S.save(p, sheet)
    except _create_error() as e:
        raise ValueError(_plain(e))
    return p


def rel(d, p):
    return Path(p).resolve().relative_to(Path(d).resolve()).as_posix()


def inside(d, relpath):
    """A file named by a path relative to the song's folder, and certainly inside it."""
    p = (Path(d) / relpath).resolve()
    if Path(d).resolve() not in p.parents:
        _fail("that file is not in this song's folder")
    return p


# ---------------------------------------------------------------- the tools
def create_commands():
    from hypnomix import cli
    for title, cmds in cli.GROUPS:
        if title.startswith("Workshop"):
            return {n: m for n, m, _ in cmds}
    return {}


def tool_built(cmd):
    mods = create_commands()
    return cmd in mods and importlib.util.find_spec(mods[cmd]) is not None


def tool_module(cmd):
    mods = create_commands()
    if not isinstance(cmd, str) or cmd not in mods:
        _fail("that is not a Workshop command")
    if importlib.util.find_spec(mods[cmd]) is None:
        raise LookupError(f"{cmd} is not part of this build of hypnomix yet")
    return importlib.import_module(mods[cmd])


def role_style(mod, role):
    """How a part command is told its role: ('option', value) when it has a role setting that offers it, ('positional', role)
    when it has no role setting, or (None, why) when the command does not offer this role."""
    P = getattr(mod, "PARAMS", {}) or {}
    p = P.get("role")
    if p is None:
        return "positional", role
    if p.choices:
        pick = next((c for c in p.choices if str(c).lower() == role), None) \
            or next((c for c in p.choices if role in str(c).lower() or str(c).lower() in role), None)
        if pick is None:
            return None, f"this build's part tool has no {role} role (it offers {', '.join(map(str, p.choices))})"
        return "option", pick
    return "option", role


def mode_state(mode):
    """(available, why not) for one mode of a card."""
    cmd = mode["cmd"]
    if not tool_built(cmd):
        return False, f"hypnomix {cmd} is not part of this build yet"
    if mode.get("role"):
        try:
            how, v = role_style(tool_module(cmd), mode["role"])
        except Exception as e:
            return False, str(e)
        if how is None:
            return False, v
    return True, ""


def cards_json():
    out = []
    for c in CARDS:
        modes = []
        for m in c["modes"]:
            ok, why = mode_state(m)
            modes.append(dict(id=m["id"], label=m.get("label") or c["title"], cmd=m["cmd"], src=m.get("src"), takes=m["takes"], special=m.get("special", ""),
                              each=bool(m.get("each")), part=bool(m.get("midi")), available=ok, why=why))
        out.append(dict(id=c["id"], title=c["title"], about=c["about"], out=c["out"], modes=modes,
                        available=any(m["available"] for m in modes),
                        why=next((m["why"] for m in modes if not m["available"]), "") if not any(m["available"] for m in modes) else ""))
    return out


def find_mode(card_id, mode_id):
    for c in CARDS:
        if c["id"] == card_id:
            for m in c["modes"]:
                if mode_id in (None, "", m["id"]):
                    return c, m
    _fail("that is not one of the cards")


def params_payload(cmd, hide=()):
    """The controls of one tool, from its own PARAMS table: sliders, choices, the help, and its starting points."""
    from hypnomix.create import params as P
    mod = tool_module(cmd)
    table = getattr(mod, "PARAMS", None)
    if table is None:
        return dict(cmd=cmd, params=[], presets=[], help=plain(_first_paragraphs(mod.__doc__)), note="this tool has no settings of its own")
    shown = {k: v for k, v in table.items() if k not in PATHY and k not in hide}
    presets = {name: {k: v for k, v in pr.items() if k in shown or k == "_desc"} for name, pr in (getattr(mod, "PRESETS", None) or {}).items()}
    ps = P.describe(shown)
    for p in ps:
        p["help"] = plain(p.get("help", ""))
    pr = P.describe_presets(presets)
    for x in pr:
        x["desc"] = plain(x.get("desc", ""))
    return dict(cmd=cmd, params=ps, presets=pr, help=plain(_first_paragraphs(mod.__doc__)))


def help_heading(raw, p):
    """A docstring paragraph that opens with a heading line ("Two modes", "WHAT IT DOES", "Three ways (--mode)") is read as a sentence:
    a short first line with no full stop and an indented body under it is dropped, and a leading run of capitals ("WHAT IT DOES It
    reads...", "FROM NOTHING (the default).") is put in lower case with a full stop after it."""
    lines = raw.strip("\n").split("\n")
    if len(lines) > 1 and len(lines[0].strip()) <= 40 and not lines[0].rstrip().endswith((".", ":", ",")) and \
            lines[1][:1] in (" ", "\t") and not re.match(r"^\s*hypnomix ", lines[1]) and not lines[0].strip().isupper():
        p = re.sub(r"\s+", " ", " ".join(lines[1:])).strip()
        p = re.sub(r"^([a-z]+) (?=[A-Z])", r"\1: ", p)
    toks = p.split(" ")
    k = 0
    while k < len(toks) and k < 7 and re.fullmatch(r"[A-Z][A-Z']*[,.:]?", toks[k]):
        k += 1
        if toks[k - 1][-1] in ".:":
            break
    if k >= 2 and k < len(toks):
        run = " ".join(toks[:k])
        low = run[:1] + run[1:].lower()
        end = "" if low[-1] in ".,:" or toks[k].startswith(("(", "-")) else "."
        p = low + end + " " + " ".join(toks[k:])
    return p


def _first_paragraphs(doc, n=2):
    if not doc:
        return ""
    raws = [p for p in re.split(r"\n\s*\n", doc.strip()) if p.strip()]
    paras = [re.sub(r"\s+", " ", p).strip() for p in raws]
    keep = []
    for raw, p in zip(raws, paras):
        if p.startswith("hypnomix ") or p.startswith("Usage"):
            if not keep:
                keep.append(re.sub(r"^(?:hypnomix )?[a-z]+: ", "", p))      # the title line: "drums: a drum part..." is said as a sentence
                keep[0] = keep[0][:1].upper() + keep[0][1:]
            continue
        if not keep and re.match(r"^[a-z]+: ", p):
            p = re.sub(r"^[a-z]+: ", "", p)
            p = p[:1].upper() + p[1:]
        elif keep:
            p = help_heading(raw, p)
        keep.append(p)
        if len(keep) >= n:
            break
    text = "\n\n".join(keep)
    if len(text) > 520:                                       # a long paragraph: as far as the last whole sentence
        cut = text[:520]
        text = cut[:cut.rfind(". ") + 1] if ". " in cut[200:] else cut.rstrip() + "..."
    return text


def check_values(cmd, values, preset, hide=()):
    """The settings the person changed, checked by the tool's own table (kind, range, unknown names). Returns the clean dict."""
    from hypnomix.create import params as P
    if values is None:
        values = {}
    if not isinstance(values, dict):
        _fail("the settings must be a list of name and value")
    if preset is not None and not isinstance(preset, str):
        _fail("the starting point must be a name")
    mod = tool_module(cmd)
    table, presets = getattr(mod, "PARAMS", {}) or {}, getattr(mod, "PRESETS", None) or {}
    for k, v in values.items():
        if k in PATHY or k in hide:
            _fail(f"the setting \"{k}\" names a file: this page chooses every file itself")
        if isinstance(v, (list, dict)) or (isinstance(v, str) and (len(v) > 400 or "\x00" in v or "\n" in v)):
            _fail(f"the setting \"{k}\" is not a plain value")
    try:
        P.from_dict(values, table, presets, preset or None)
    except _create_error() as e:
        raise ValueError(_plain(e))
    clean = {}
    for k, v in values.items():
        p = table[k]
        if p.kind == "str" and str(v).strip() == "":
            continue
        clean[k] = v
    return clean


def flags(values, table):
    """Settings as command line options, the form that cannot be mistaken for another option (--name=value)."""
    out = []
    for k, v in values.items():
        p = table.get(k)
        name = "--" + k.replace("_", "-")
        if p is not None and p.kind == "bool":
            out.append(name if (v is True or str(v).lower() in ("1", "true", "yes", "on")) else "--no-" + k.replace("_", "-"))
        else:
            if isinstance(v, float) and v == int(v) and (p is None or p.kind == "int"):
                v = int(v)
            out.append(f"{name}={v}")
    return out


# ---------------------------------------------------------------- the lead sheet, for the page
def feel_sentence(sheet):
    roles = (sheet.get("feel") or {}).get("roles", {})
    measured = {r: f for r, f in roles.items() if (f or {}).get("n", 0) > 0}
    if not measured:
        return ("The feel has not been measured, so new parts use small stated defaults: every note on the grid, a few milliseconds of "
                "white jitter, straight eighths.")
    names = ", ".join(f"{r} ({int(f['n'])} hits)" for r, f in measured.items())
    best = max(measured.values(), key=lambda f: f.get("n", 0))
    sw = float(best.get("swing", 0.5))
    jit = float(best.get("jitter_ms", 0.0))
    swing = "straight" if abs(sw - 0.5) < 0.02 else ("a light swing" if sw < 0.6 else "a triplet-like swing")
    return (f"Measured from the song's own players ({names}): {swing} (the off-beat eighth lands {round(sw * 100)} percent of the way "
            f"through the beat), and they scatter about {jit:.0f} ms around their own habits. New parts take the same habits.")


def chart_json(sheet):
    from hypnomix.create import sheet as S
    bars = []
    for b in sheet["bars"]:
        k = b.get("key") or {}
        bars.append(dict(n=b["n"], section=b.get("section", ""), energy=b.get("energy", 0.5), beats=b.get("beats", 4),
                         key=k.get("name") or S.key_name(k.get("tonic", 0), k.get("mode", "major")),
                         chords=[dict(label=c["label"], conf=round(float(c.get("conf", 1.0)), 3), tw=c["tw"], len_tw=c["len_tw"],
                                      none=c.get("root_pc") is None, mine=c.get("source") in ("edited", "typed")) for c in b["chords"]]))
    try:
        tempo = S.timemap(sheet).describe() if sheet["bars"] else "no bars"
    except Exception:
        tempo = "tempo unreadable"
    first = bars[0]["key"] if bars else "C major"
    changes = []
    for b in bars[1:]:
        if b["key"] != first and (not changes or changes[-1]["key"] != b["key"]):
            changes.append(dict(bar=b["n"], key=b["key"]))
    return dict(meter=sheet["meter"], tempo=tempo, key=first, key_changes=changes[:6], n_bars=len(bars), bars=bars,
                sections=[dict(id=s["id"], name=s.get("name", s["id"]), bar0=s["bar0"], bar1=s["bar1"], energy=s.get("energy", 0.5),
                               chorus=bool(s.get("chorus_like"))) for s in sheet["sections"]])


def questions_json(sheet, limit=12):
    """What the reader was unsure of, every question with its number (the one `hypnomix leadsheet --answer N=` takes), its kind and the
    answers it offers as buttons (a key question: the keys; the others: "it is right"); then every chord under 60 percent sure with
    the alternatives as buttons. A chord question is the buttons below, not a second line."""
    from hypnomix.create import sheet as S
    qs = None
    try:
        from hypnomix.create import leadsheet as LS
        qs = LS.normalise_questions(copy.deepcopy(sheet))
    except Exception:                                           # the reader is not built: the questions are only words
        qs = None
    if qs is None:
        qs = [q if isinstance(q, dict) else dict(text=str(q), bars=[], kind="note") for q in (sheet.get("questions") or [])]
    out = []
    for i, q in enumerate(qs, 1):
        if not isinstance(q, dict):
            q = dict(text=str(q), bars=[], kind="note")
        if q.get("kind") == "chord" or "label" in q or "alt" in q:
            continue
        kind = str(q.get("kind") or "note")
        opts = [str(o) for o in (q.get("options") or []) if isinstance(o, (str, int, float))][:8]
        out.append(dict(n=i, kind=kind, text=plain(str(q.get("text", "")))[:400], bars=[int(x) for x in q.get("bars", []) if isinstance(x, int)][:6],
                        options=[o for o in opts if o.lower() != "ok"] if kind in ("key", "role") else [],
                        track=str(q.get("track", ""))[:60], first=kind == "bars" or bool(re.search(r"bar line", str(q.get("text", "")), re.I))))
    out.sort(key=lambda q: (not q["first"], q["n"]))
    low = []
    for b in sheet["bars"]:
        for c in b["chords"]:
            if c.get("root_pc") is not None and float(c.get("conf", 1.0)) < S.LOW_CONF:
                low.append((float(c.get("conf", 1.0)), b["n"], c))
    low.sort(key=lambda t: (t[0], t[1], t[2]["tw"]))
    chords = []
    for conf, n, c in low[:limit]:
        alts = [dict(label=a["label"], conf=round(float(a.get("conf", 0)), 3)) for a in (c.get("alts") or [])[:3] if a.get("label") and a["label"] != c["label"]]
        chords.append(dict(bar=n, tw=c["tw"], label=c["label"], conf=round(conf, 3), alts=alts))
    return dict(words=out[:10], chords=chords, more=max(0, len(low) - limit))


def sheet_summary(d):
    from hypnomix.create import sheet as S
    p = current_sheet_path(d)
    sheet = load_sheet(p)
    ok, msgs = S.readiness(sheet)
    return sheet, dict(file=p.name, version=sheet_files(d)[-1][0], hash=S.sheet_hash(sheet), approved=bool(sheet.get("approved")),
                       ready=ok, why_not=msgs[:3], chart=chart_json(sheet), feel=feel_sentence(sheet),
                       questions=questions_json(sheet),
                       hits={k: len(v) for k, v in (sheet.get("hits") or {}).items() if v})


# ---------------------------------------------------------------- the song's state, for the page
def kept_takes(st):
    return [t for t in st.get("takes", {}).values() if t.get("state") == "kept"]


def settle_makes(st):
    """A make that says it is running but whose job is over has failed: say so, in the job's own words."""
    SV = _sv()
    changed = False
    for m in st.get("makes", []):
        if m.get("status") == "running":
            if SV.JOB["status"] == "running" and SV.JOB["kind"] == "create" and m.get("job") in (0, SV.JOB["id"]):
                continue                                          # job 0: the make has begun but its job number is not written yet
            if SV.JOB["id"] == m.get("job") and SV.JOB["status"] == "done":
                continue                                          # its last step is saving the result: a moment later it says done
            m["status"] = "failed"
            m["reason"] = (job_reason() if SV.JOB["id"] == m.get("job") else "") or RESTARTED
            changed = True
    return changed


def job_reason():
    """Why the current job failed: the failing tool's own sentence when it gave one, else the job's own reading of its log."""
    j = _sv().JOB
    if j["status"] != "failed":
        return j["reason"]
    return FAILS.get(j["id"]) or j["reason"]


def job_json():
    SV = _sv()
    j = SV.JOB
    return dict(id=j["id"], status=j["status"], title=j["title"], kind=j["kind"], step=j["step"], stopped=j["stopped"],
                reason=job_reason(), log_tail=[x for x in j["log"][-8:]], dir=j["dir"])


def public_song(slug):
    st, d = load_song(slug)
    with LOCK:
        if settle_makes(st):
            save_song(d, st)
    try:
        sheet, summ = sheet_summary(d)
    except ValueError as e:
        sheet, summ = None, dict(error=str(e))
        if st.get("reading"):
            summ["reading"] = True
            summ["error"] = ("The song could not be read: " + st["read_error"]) if st.get("read_error") else \
                ("It is being read: the lead sheet appears when the reader has finished." if _sv().JOB["status"] == "running" else
                 "The song was not read to the end. Go back and read it again.")
    takes = st.get("takes", {})
    cur_hash = summ.get("hash")
    for t in takes.values():
        t["old_sheet"] = bool(cur_hash and t.get("sheet_hash") and t["sheet_hash"] != cur_hash)
    land = st.get("land") or {}
    kept_ids = [t["id"] for t in kept_takes(st)]
    land_now = dict(land, current=bool(land.get("for") and land.get("for") == kept_hash(kept_ids, cur_hash) + ":" + str(land.get("to", "files"))))
    tg = st.get("together") or {}
    tg_now = dict(tg, current=bool(tg.get("for_") and tg["for_"] == kept_hash(kept_ids, cur_hash))) if tg else None
    return dict(slug=slug, name=st["name"], kind=st["kind"], source=st.get("source", ""), mix=st.get("mix", ""), together=tg_now,
                sheet=summ, makes=st.get("makes", []), takes=takes, kept=kept_ids, land=land_now, land_dir=str(Path(d) / "landed"),
                has_audio=bool(song_audio(st, sheet, d) or song_stems(sheet)) if sheet else False, mb=folder_mb(d))


def songs_json():
    out = []
    for p in sorted(root().iterdir(), key=lambda x: -x.stat().st_mtime):
        f = p / "song.json"
        if p.is_dir() and f.is_file():
            try:
                st = json.loads(f.read_text(encoding="utf-8"))
                out.append(dict(slug=p.name, name=st.get("name", p.name), kind=st.get("kind", ""), kept=len(kept_takes(st)),
                                makes=len(st.get("makes", [])), source=st.get("source", "")))
            except (OSError, ValueError):
                continue
    return out


def kept_hash(ids, sheet_hash=""):
    return hashlib.sha1((",".join(sorted(ids)) + "|" + str(sheet_hash)).encode()).hexdigest()[:12]


# ---------------------------------------------------------------- a new song, a song from a recording, edits
def new_song(body):
    from hypnomix.create import sheet as S
    raw_name = body.get("name")
    if raw_name is not None and not isinstance(raw_name, str):
        _fail("the song's name must be text")
    name = (raw_name or "").strip()[:60] or "New song"
    try:
        tempo = float(body.get("tempo"))
    except (TypeError, ValueError):
        _fail("the tempo must be a number of beats per minute")
    if not 30 <= tempo <= 300:
        _fail("the tempo must be between 30 and 300 beats per minute")
    chords, form = str(body.get("chords") or ""), str(body.get("form") or "").strip()
    if not chords.strip():
        _fail("type the chords, like  Am F C G  (one chord a bar), or  | Am F | C | G |")
    if len(chords) > 3000 or len(form) > 400:
        _fail("that is too long")
    try:
        sheet = S.new_sheet(name, tempo, str(body.get("meter") or "4/4"), str(body.get("key") or "C major"), chords, form or None)
    except _create_error() as e:
        raise ValueError(_plain(e))
    if len(sheet["bars"]) > MAX_BARS:
        _fail(f"that is more than {MAX_BARS} bars")
    if not sheet["bars"]:
        _fail("the song has no bars: type some chords")
    slug = unique_slug(slug_of(name))
    d = root() / slug
    d.mkdir(parents=True)
    save_new_sheet(d, sheet)
    save_song(d, dict(version=1, name=name, slug=slug, kind="new", source="", mix="", created=time.strftime("%Y-%m-%d"),
                      next_make=1, makes=[], takes={}))
    return slug


def audio_path_ok(text, what="that file"):
    p = Path(str(text)).expanduser()
    if not p.is_file() or p.suffix.lower() not in AUDIO_EXT:
        _fail(f"{what} is not an audio file that exists (WAV, AIFF, FLAC, MP3, M4A or OGG)")
    return p.resolve()


def read_song(body):
    """A song from a recording or a session: the lead sheet is read in a job (chords, then the feel)."""
    SV = _sv()
    src = Path(str(body.get("source") or "").strip()).expanduser()
    if not str(body.get("source") or "").strip() or not src.exists():
        _fail("choose a song first: a recording, a Live set, a REAPER project or a HypnoMix Studio session")
    mix = str(body.get("mix") or "").strip()
    mixp = audio_path_ok(mix, "the mix") if mix else None
    if src.is_dir():
        files = sorted(p for p in src.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXT)[:24]
        if not files:
            _fail("that folder holds no audio files")
        inputs = [str(f) for f in files]
    else:
        inputs = [str(src.resolve())]
    key = str(body.get("key") or "").strip()
    if key:
        from hypnomix.create import sheet as S
        try:
            S.parse_key(key)
        except _create_error() as e:
            raise ValueError(_plain(e))
    meter = str(body.get("meter") or "").strip()
    if meter and not re.match(r"^\d{1,2}/\d{1,2}$", meter):
        _fail("the meter is like 4/4 or 3/4")
    bpm = body.get("bpm")
    bpm_v = None
    if bpm not in (None, "", 0, "0"):
        try:
            bpm_v = float(bpm)
        except (TypeError, ValueError):
            _fail("the tempo must be a number")
        if not 30 <= bpm_v <= 300:
            _fail("the tempo is a number of beats a minute between 30 and 300")
    if SV.JOB["status"] == "running":
        raise RuntimeError("something is already running: wait for it to finish")
    name = str(body.get("name") or "").strip()[:60] or (src.name if src.is_dir() else src.stem)
    slug = unique_slug(slug_of(name))
    d = root() / slug
    d.mkdir(parents=True)
    save_song(d, dict(version=1, name=name, slug=slug, kind="existing", source=str(src.resolve()), mix=str(mixp) if mixp else "",
                      created=time.strftime("%Y-%m-%d"), next_make=1, makes=[], takes={}, reading=True))
    leadsheet = tool_built("leadsheet")

    def read():
        argv = (["leadsheet"] if leadsheet else ["chords"]) + inputs
        if mixp is not None and leadsheet:
            argv += [f"--mix={mixp}"]
        elif mixp is not None and not src.is_dir():
            argv.append(str(mixp))
        argv += ["--out", str(d / "read")]
        if bpm_v is not None:
            argv += [f"--bpm={bpm_v:g}"]
        if key:
            argv += [f"--key={key[:20]}"]
        if meter and leadsheet:
            argv += [f"--meter={meter}"]
        code, text = sh(argv)
        if code != 0:
            fail(last_line(text) or "the song could not be read", slug)
        found = newest(d / "read", "sheet.json")
        if found is None:
            fail("the reader wrote no lead sheet", slug)
        return None

    def measure():
        found = newest(d / "read", "sheet.json")
        if found is None or leadsheet:
            return None
        audio = next((i for i in inputs if Path(i).suffix.lower() in AUDIO_EXT), None)
        if audio is None:
            return None
        code, _ = sh(["feel", "--sheet", str(found), "--mix", audio, "--out", str(d / "read")])
        return None                                                  # the feel is a bonus: without it the defaults are stated

    def done():
        found = newest(d / "read", "sheet.json")
        if found is None:
            fail("no lead sheet was written", slug)
        sheet = load_sheet(found)
        sheet["name"] = name
        sheet["approved"] = False
        save_new_sheet(d, sheet)

        def fin(st):
            st.pop("reading", None)
        update_song(slug, fin)
        return None

    try:
        jid = SV.run_job("create", f"Read the song: {name}", [("Reading the chords and bar lines (report and sheet)", read, True),
                                                               ("Measuring how the players sit against the grid", measure, False),
                                                               ("Saving the lead sheet", done, True)], d)
    except RuntimeError:                                          # another job started in the meantime: no half-made song is left behind
        shutil.rmtree(d, ignore_errors=True)
        raise
    return dict(song=slug, job=jid)


def newest(folder, name):
    """The newest file called `name` inside the numbered run folders of `folder`."""
    best = None
    try:
        for sub in Path(folder).iterdir():
            m = re.match(r"^[a-z]+-(\d+)$", sub.name)
            if m and (sub / name).is_file() and (best is None or int(m.group(1)) >= best[0] and sub.stat().st_mtime >= best[2]):
                best = (int(m.group(1)), sub / name, sub.stat().st_mtime)
    except OSError:
        return None
    return best[1] if best else None


def edit_sheet(body):
    from hypnomix.create import chords as C, sheet as S
    slug = _need_text(body, "song")
    st, d = load_song(slug)
    p = current_sheet_path(d)
    sheet = load_sheet(p)
    op = body.get("op")
    n = len(sheet["bars"])
    if op == "edit":
        bar = _whole(body.get("bar"), "bar", 1, n)
        text = _need_text(body, "text")
        if len(text) > 120:
            _fail("that is too many chords for one bar")
        try:
            C.apply_sets(sheet, [f"{bar}: {text}"])
        except _create_error() as e:
            raise ValueError(_plain(e))
    elif op == "choose":
        bar = _whole(body.get("bar"), "bar", 1, n)
        tw = _whole(body.get("tw"), "the chord's place", 0, 400)
        label = _need_text(body, "label")
        b = sheet["bars"][bar - 1]
        hit = next((c for c in b["chords"] if c["tw"] == tw), None)
        if hit is None:
            _fail(f"bar {bar} has no chord there any more: reload the page")
        try:
            new = S.make_chord(hit["tw"], hit["len_tw"], S.parse_chord(label)["label"], 1.0, [])
        except _create_error() as e:
            raise ValueError(_plain(e))
        new["source"] = "edited"
        b["chords"] = [new if c is hit else c for c in b["chords"]]
    elif op in ("answer", "set"):
        argv = leadsheet_args(op, body, sheet, n)
        new = run_leadsheet(d, p, argv)
        if st.get("kind") == "new":
            new["approved"] = True                             # a song you typed yourself stays checked
        save_new_sheet(d, new)
        return dict(song=slug)
    elif op == "approve":
        if not isinstance(body.get("approved", True), bool):
            _fail("approved is on or off")
        sheet["approved"] = bool(body.get("approved", True))
        save_new_sheet(d, sheet)
        return dict(song=slug)
    else:
        _fail("op is one of: new, read, edit, choose, answer, set, approve")
    if st.get("kind") != "new":
        sheet["approved"] = False                              # a chord changed: the person looks at the whole page again
    save_new_sheet(d, sheet)
    return dict(song=slug)


def leadsheet_args(op, body, sheet, n_bars):
    """The `hypnomix leadsheet` options for an answer to one of the sheet's questions, or for naming the key or a section of some bars.
    Everything is checked here first, so the tool is never handed free text it did not expect."""
    from hypnomix.create import sheet as S
    if not tool_built("leadsheet"):
        raise RuntimeError("hypnomix leadsheet is not part of this build, so a question cannot be answered here")
    if op == "answer":
        qn = len(sheet.get("questions") or [])
        k = _whole(body.get("n"), "the question's number", 1, max(1, qn))
        if not qn:
            _fail("this lead sheet has no questions left")
        ans = _need_text(body, "answer")
        if len(ans) > 40 or "\n" in ans or "\x00" in ans:
            _fail("that answer is too long: a chord, a key, a role, or ok")
        return [f"--answer={k}={ans}"]
    what = body.get("what")
    bars = _need_text(body, "bars")
    m = re.match(r"^(\d{1,4})(?:-(\d{1,4}))?$", bars)
    if not m:
        _fail("the bars are like 9 or 9-16")
    a = int(m.group(1))
    b = int(m.group(2) or a)
    if a < 1 or b < a or b > n_bars:
        _fail(f"the bars must be inside the song (1-{n_bars}), like 9-16")
    text = _need_text(body, "text")
    if what == "key":
        try:
            name = S.parse_key(text)["name"]
        except _create_error() as e:
            raise ValueError(_plain(e))
        return [f"--set=key {a}-{b}: {name}"]
    if what == "section":
        if not re.match(r"^[A-Za-z][A-Za-z ]{0,23}$", text):
            _fail("a section's name is words only, like verse or chorus")
        return [f"--set=section {a}-{b}: {text.strip().lower()}"]
    _fail("what is key or section")


def run_leadsheet(d, sheet_p, extra):
    """`hypnomix leadsheet SHEET ... --out DIR`: the corrected lead sheet as a NEW file in this song's own folder; returns the new sheet.
    A sheet correction reads no audio, so it runs here, at once; the sheet is saved as the next numbered version by the caller."""
    SV = _sv()
    if SV.JOB["status"] == "running":
        raise RuntimeError("something is already running: wait for it to finish")
    out = Path(d) / "answers"
    out.mkdir(parents=True, exist_ok=True)
    k = 1
    while (out / f"a-{k}").exists():
        k += 1
    work = out / f"a-{k}"
    argv = ["leadsheet", str(sheet_p)] + list(extra) + [f"--out={work}"]
    try:
        proc = SV.popen_job(argv)
        text, _ = proc.communicate(timeout=LEADSHEET_WAIT)
    except subprocess.TimeoutExpired:
        SV.kill_tree(proc)
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        shutil.rmtree(work, ignore_errors=True)
        raise RuntimeError("the lead sheet tool took too long: nothing was changed")
    except Exception as e:
        raise RuntimeError(f"the lead sheet tool could not run: {e}")
    if proc.returncode != 0:
        shutil.rmtree(work, ignore_errors=True)
        raise ValueError(last_line(text) or "the lead sheet tool could not make that change")
    found = newest(work, "sheet.json")
    if found is None:
        raise RuntimeError("the lead sheet tool wrote no sheet")
    return load_sheet(found)


def _need_text(body, key):
    v = body.get(key)
    if not isinstance(v, str) or not v.strip():
        _fail(f"this request needs \"{key}\" (text), and it was missing or empty")
    return v.strip()


def _whole(v, what, lo, hi):
    return _sv().whole(v, what, lo, hi)


# ---------------------------------------------------------------- running tools inside a job
_CRASH_SIGNALS = ("SIGSEGV", "SIGBUS", "SIGILL", "SIGFPE", "SIGABRT")
_WINDOWS_CRASHES = {0xC0000005: "access violation", 0xC00000FD: "stack overflow", 0xC0000409: "stack buffer overrun"}


def crash_sentence(cmd, code):
    """A plain sentence when a tool's process died instead of finishing (a signal on macOS and Linux, a Windows
    exception code), else "". Without it the page would show the tool's last progress line (or, with Python's fault
    handler on, a list of loaded modules) as the reason the make failed."""
    if code is None:
        return ""
    if os.name != "nt" and code < 0:
        try:
            name = signal.Signals(-code).name
        except ValueError:
            name = f"signal {-code}"
        how = f"it crashed ({name})" if name in _CRASH_SIGNALS else f"it was ended ({name})"
    elif os.name == "nt" and code >= 0xC0000000:
        how = f"it crashed ({_WINDOWS_CRASHES.get(code, f'error 0x{code:08X}')})"
    else:
        return ""
    return f"hypnomix {cmd} stopped before it finished: {how}. Try it again."


def sh(argv):
    """Run one hypnomix command inside the job's thread, its output into the job's log. Returns (exit code, its text)."""
    SV = _sv()
    SV.JOB["log"].append("$ hypnomix " + " ".join(shlex.quote(a) for a in argv))
    lines = []
    try:
        p = SV.popen_job(argv)
        SV.JOB["proc"] = p
        for line in p.stdout:
            line = line.rstrip("\n")
            SV.JOB["log"].append(line)
            lines.append(line)
            if len(SV.JOB["log"]) > SV.LOG_KEEP:
                with SV.LOG_LOCK:
                    del SV.JOB["log"][:SV.LOG_CUT]
                    SV.JOB["dropped"] = SV.JOB.get("dropped", 0) + SV.LOG_CUT
        code = p.wait()
        p.stdout.close()
    except Exception as e:
        SV.JOB["log"].append(f"could not run: {e}")
        return 1, str(e)
    if SV.JOB["stopped"]:
        raise RuntimeError("Stopped by you.")
    crash = crash_sentence(argv[0] if argv else "", code)
    if crash:                                                # the last thing said is why it failed (last_line reads it)
        SV.JOB["log"].append(crash)
        lines.append(crash)
    return code, "\n".join(lines)


def last_line(text):
    for line in reversed([l.strip() for l in str(text).splitlines() if l.strip()]):
        if not line.startswith(("$ ", "(")):
            return line[:400]
    return ""


def fail(sentence, slug=None, make=None):
    """End the running step with the tool's own sentence (once), and write it where the page reads it: on the make, or on the song."""
    sentence = plain(str(sentence).strip())[:400] or "it could not be done"
    FAILS[_sv().JOB["id"]] = sentence
    if len(FAILS) > 200:
        for k in sorted(FAILS)[:100]:
            FAILS.pop(k, None)
    if slug:
        def mark(st):
            if make is None:
                st["read_error"] = sentence
            for m in st.get("makes", []):
                if m["id"] == make and m.get("status") == "running":
                    m.update(status="failed", reason=sentence)
        try:
            update_song(slug, mark)
        except ValueError:
            pass
    raise RuntimeError(sentence)


def split_takes(text, numbers):
    """The report's own text for each take: from its "Take N" line to the next one (or to the settings after the last)."""
    out = {}
    lines = str(text).splitlines()
    starts = [(i, int(m.group(1))) for i, l in enumerate(lines) for m in [re.match(r"^\s*take[ -]?(\d+)\b", l, re.I)] if m]
    stop = re.compile(r"^(Sketches|Settings|Checked|Report only|Wrote|Notes:|Nothing|Measured|Every )", re.I)
    for k, (i, n) in enumerate(starts):
        j = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        for x in range(i + 1, j):
            if stop.match(lines[x]):
                j = x
                break
        out.setdefault(n, "\n".join(lines[i:j]).rstrip())
    whole_text = "\n".join(lines).strip()[:6000]
    return {n: (out.get(n) or whole_text)[:6000] for n in numbers}


def song_stems(sheet):
    """The audio files of a song that came as stems (a folder of them, or a session's): more than one file and no mix. The sheet's own
    `path` is only the first of them, so it must never be taken for the song."""
    files = []
    for p in (((sheet or {}).get("source") or {}).get("stems") or {}).values():
        q = Path(str(p))
        if q.is_file() and q.suffix.lower() in AUDIO_EXT and str(q.resolve()) not in files:
            files.append(str(q.resolve()))
    return files if len(files) > 1 else []


def stems_mix_path(d, files):
    key = hashlib.sha1("|".join(f"{f}:{Path(f).stat().st_size}" for f in files).encode()).hexdigest()[:10]
    return Path(d) / "mix" / f"stems-{key}.wav"


def make_stems_mix(d, files):
    """The stems added up into one file, made once and kept in the song's folder: what a part is heard against, and what a texture
    works on, when the song has no mix of its own. Kept at or under -1 dBTP; the stems themselves are never touched."""
    import numpy as np
    from hypnomix.create import audio
    out = stems_mix_path(d, files)
    if out.is_file():
        return out
    total = None
    for f in files:
        y, _ = audio.load(f, sr=44100)
        y = np.asarray(y, dtype=np.float32)
        y = y.reshape(-1, 1) if y.ndim == 1 else y
        y = np.repeat(y, 2, axis=1) if y.shape[1] == 1 else y[:, :2]
        if total is None:
            total = y.copy()
        else:
            if len(y) > len(total):
                total = np.concatenate([total, np.zeros((len(y) - len(total), 2), np.float32)])
            total[:len(y)] += y
    out.parent.mkdir(parents=True, exist_ok=True)
    audio.save(out, audio.peak_guard(total, -1.0, 44100), 44100, 24)
    return out


def song_audio(st, sheet, d=None, make=False):
    """The recording of the song itself, if there is one: the mix chosen, the mix the sheet names, the stems added up (made now when
    `make`, else only when already made), or a lone recording that was the song."""
    for cand in (st.get("mix"), ((sheet or {}).get("source") or {}).get("mix")):
        if cand:
            p = Path(str(cand))
            if p.is_file() and p.suffix.lower() in AUDIO_EXT:
                return str(p.resolve())
    files = song_stems(sheet)
    if files:
        if d is None:
            return ""
        p = stems_mix_path(d, files)
        return str(make_stems_mix(d, files) if make else p) if (make or p.is_file()) else ""
    for cand in (((sheet or {}).get("source") or {}).get("path"), st.get("source")):
        if cand:
            p = Path(str(cand))
            if p.is_file() and p.suffix.lower() in AUDIO_EXT:
                return str(p.resolve())
    return ""


def render_take_wav(d, st, tid):
    """A kept MIDI take as a WAV (a plain sketch made by hypnomix), or an audio take's own WAV: what a texture or an effect can work on."""
    from hypnomix.create import audio, sheet as S, smf, synth
    t = st["takes"].get(tid)
    if t is None:
        _fail("that part is not in this song")
    if t.get("mid") and not t.get("each"):
        out = Path(d) / "sources" / f"{tid}.wav"
        if not out.is_file():
            parts = smf.read_smf(inside(d, t["mid"]))[0]
            sheet = load_sheet(current_sheet_path(d))
            y = synth.render_parts(parts, S.timemap(sheet))
            out.parent.mkdir(parents=True, exist_ok=True)
            audio.save(out, y, synth.SR0, 24)
        return out
    w = t.get("wav") or (t.get("audio") or {}).get("part")
    if not w:
        _fail("that part has no audio to work on")
    return inside(d, w)


def bed_wav(d, st, sheet, kept):
    """What a part is heard against when the song has no recording: a quiet click on every beat, with the kept MIDI parts played by
    the sketch synth. Made once per set of kept parts."""
    from hypnomix.create import audio, sheet as S, smf, synth
    key = hashlib.sha1((S.sheet_hash(sheet) + "|" + ",".join(sorted(t["id"] for t in kept if t.get("mid")))).encode()).hexdigest()[:10]
    out = Path(d) / "bed" / f"bed-{key}.wav"
    if out.is_file():
        return out
    tm = S.timemap(sheet)
    y = synth.click(tm, (1, len(sheet["bars"])), level=0.2)
    parts = []
    for t in kept:
        if t.get("mid"):
            parts += smf.read_smf(inside(d, t["mid"]))[0]
    if parts:
        y = y + synth.render_parts(parts, tm, length_sec=len(y) / float(synth.SR0))
    y = audio.peak_guard(y, -1.0, synth.SR0)
    out.parent.mkdir(parents=True, exist_ok=True)
    audio.save(out, y, synth.SR0, 24)
    return out


def sheet_seeing(d, st, sheet, kept):
    """The lead sheet with the kept parts written into it, so the next part is made seeing them: a kept drum part gives the sheet its
    kick, snare and hat hits (where the song has none of its own), a kept pitched part says what register is already taken."""
    from hypnomix.create import feel as F, sheet as S, smf
    out = json.loads(json.dumps(sheet))
    seen = []
    for t in kept:
        if not t.get("mid"):
            continue
        try:
            parts = smf.read_smf(inside(d, t["mid"]))[0]
        except Exception:
            continue
        for p in parts:
            if t["card"] == "drums" or p.is_drum:
                have = out.setdefault("hits", {})
                for role in ("kick", "snare", "hat", "other"):
                    have.setdefault(role, [])
                for n in p.notes:
                    role = F.drum_role(n.pitch)
                    if not (sheet.get("hits") or {}).get(role):
                        have[role].append(dict(beat=float(n.start_beat), strength=round(n.vel / 127.0, 3), offset_ms=0.0, conf=1.0))
                for role in ("kick", "snare", "hat", "other"):
                    have[role].sort(key=lambda h: h["beat"])
            elif p.notes:
                er = out.setdefault("existing_roles", {})
                er[t["card"]] = dict(tracks=[t["title"]], midi_lo=min(n.pitch for n in p.notes), midi_hi=max(n.pitch for n in p.notes))
        seen.append(t["title"])
    if not seen:
        return None, []
    p = Path(d) / "sheets" / f"seeing-{kept_hash([t['id'] for t in kept], S.sheet_hash(sheet))}.json"
    if not p.is_file():
        S.save(p, out)
    return p, seen


# ---------------------------------------------------------------- make
def check_source(d, st, need, src):
    """(path or None, a plain label, a step that must run first or None) for the source a tool works on. `need`: None (it takes no
    source), "audio" (any recording), "song" (the song's own recording) or "optional" (it works with or without one)."""
    if need is None:
        return None, "", None
    if not isinstance(src, dict):
        src = {"kind": "none" if need == "optional" else "song"}
    kind = src.get("kind", "song")
    if kind == "none":
        if need != "optional":
            _fail("this one needs a recording to work on")
        return None, "nothing (it makes its own sound)", None
    sheet = load_sheet(current_sheet_path(d))
    if kind == "song":
        p = song_audio(st, sheet, d)
        if p:
            return p, "the song's own recording", None
        files = song_stems(sheet)
        if not files:
            _fail("this song has no recording: choose a kept part or an audio file to work on")
        return str(stems_mix_path(d, files)), "the song's own recording (its stems added up)", \
            ("Adding the stems up into one recording of the song", lambda: make_stems_mix(d, files) and None, True)
    if need == "song":
        _fail("this one cuts loops out of the song's own recording")
    if kind == "file":
        return str(audio_path_ok(src.get("path"), "that source")), "a file you chose", None
    if kind == "part":
        tid = src.get("take")
        t = st["takes"].get(tid) if isinstance(tid, str) else None
        if t is None or t.get("state") != "kept":
            _fail("that part is not one of the kept parts of this song")
        path = (Path(d) / "sources" / f"{tid}.wav") if t.get("mid") and not t.get("each") else render_take_wav(d, st, tid)
        step = None if path.is_file() else (f"Playing {t['title']} as a sketch to work on", lambda: render_take_wav(d, load_song(st["slug"])[0], tid) and None, True)
        return str(path), t["title"], step
    _fail("the source is the song, a kept part, a file or nothing")


NO_PART = "Keep a Drums, Bass, Pad... part first, or choose a .mid file to play on the sound."


def check_part(d, st, part):
    """The .mid file a sampler plays, chosen by the page as a kept part of this song or a .mid file: never a raw path into the tool."""
    if not isinstance(part, dict) or part.get("kind") not in ("part", "file"):
        _fail(NO_PART)
    if part["kind"] == "file":
        p = Path(str(part.get("path") or "")).expanduser()
        if not str(part.get("path") or "").strip():
            _fail(NO_PART)
        if not p.is_file() or p.suffix.lower() not in (".mid", ".midi"):
            _fail("that is not a .mid file that exists")
        return str(p.resolve()), "a .mid file you chose"
    tid = part.get("take")
    t = st["takes"].get(tid) if isinstance(tid, str) else None
    if t is None or t.get("state") != "kept" or not t.get("mid") or t.get("each"):
        _fail("that is not a kept part of this song that has notes")
    f = inside(d, t["mid"])
    if not f.is_file():
        _fail("the notes of that part are gone: make it again")
    return str(f), t["title"]


def recipe_list():
    """The recipes of `hypnomix recipe`: name, what it does, what it needs, and the settings it offers (STEP.SETTING and a sentence)."""
    mod = tool_module("recipe")
    data = json.loads(Path(mod.DATA).read_text(encoding="utf-8"))
    out = []
    for name, r in (data.get("recipes") or {}).items():
        inp = r.get("input") or {}
        out.append(dict(name=name, title=r.get("title", ""), description=r.get("desc", ""), input=dict(kind=inp.get("kind", "any"),
                        text=inp.get("text", ""), required=bool(inp.get("required"))),
                        steps=[dict(id=x.get("id", ""), tool=x.get("tool", ""), note=x.get("note", "")) for x in r.get("steps", [])],
                        knobs=[dict(name=k[0], help=k[1]) for k in r.get("knobs", []) if isinstance(k, (list, tuple)) and len(k) >= 2]))
    return out


def check_recipe(body):
    """(name, the settings as STEP.SETTING=VALUE words, the recipe's own record) for a recipe make."""
    name = body.get("recipe")
    rec = next((r for r in recipe_list() if r["name"] == name), None)
    if rec is None:
        _fail("choose one of the recipes")
    sets = body.get("sets") or {}
    if not isinstance(sets, dict):
        _fail("the recipe's settings must be a list of name and value")
    known = {k["name"] for k in rec["knobs"]}
    words = []
    for k, v in sets.items():
        if k not in known:
            _fail(f"{k} is not one of this recipe's settings")
        v = str(v).strip()
        if not v:
            continue
        if not re.match(r"^[A-Za-z0-9_.+\-/ ]{1,40}$", v):
            _fail(f"the value for {k} is not a plain word or number")
        words.append(f"{k}={v}")
    return name, words, rec


def start_make(body, reroll=None):
    """One make: the tool report-first, then with --out; then hear (the part against the song). A re-roll is a make of one take."""
    from hypnomix.create import sheet as S
    SV = _sv()
    slug = _need_text(body, "song")
    st, d = load_song(slug)
    card, mode = find_mode(_need_text(body, "card"), body.get("mode"))
    ok, why = mode_state(mode)
    if not ok:
        _fail(why)
    cmd = mode["cmd"]
    mod = tool_module(cmd)
    table = getattr(mod, "PARAMS", {}) or {}
    hide = set(mode.get("fixed", {})) | set(mode.get("hide", []))
    recipe, rwords, need = None, [], mode.get("src")
    if mode.get("special") == "recipe":
        recipe, rwords, rrec = check_recipe(body)
        values, preset = {}, None
        kind = rrec["input"]["kind"]
        need = None if kind == "none" else ("audio" if rrec["input"]["required"] else "optional")
    else:
        values = check_values(cmd, body.get("values"), body.get("preset"), hide)
        preset = body.get("preset") or None
        if preset and preset not in (getattr(mod, "PRESETS", None) or {}):
            _fail(f"{preset} is not one of this tool's starting points")
    seed = _whole(body.get("seed", 1), "seed", 1, 2 ** 31 - 1)
    takes = _whole(body.get("takes", mode["takes"]), "takes", 1, MAX_TAKES)
    hear_bars = str(body.get("hear_bars") or "").strip()
    if hear_bars and not re.match(r"^\d{1,4}(-\d{1,4})?$", hear_bars):
        _fail("the bars to hear are like 9 or 9-16")
    lock = str(body.get("lock") or "").strip() if reroll else ""
    if lock and not re.match(r"^\d{1,4}(-\d{1,4})?(,\s*\d{1,4}(-\d{1,4})?)*$", lock):
        _fail("the bars to keep are like 3,4,9-12")
    sheet_p = current_sheet_path(d)
    sheet = load_sheet(sheet_p)
    n_bars = len(sheet["bars"])
    if hear_bars:
        a_s, _, b_s = hear_bars.partition("-")
        a, b = int(a_s), int(b_s or a_s)
        if a < 1 or b < a or b > n_bars:
            _fail(f"the bars to hear must be inside the song (1-{n_bars}), like 1-{min(8, n_bars)}")
    if lock:
        for seg in lock.split(","):
            a_s, _, b_s = seg.strip().partition("-")
            a, b = int(a_s), int(b_s or a_s)
            if a < 1 or b < a or b > n_bars:
                _fail(f"the bars to keep must be inside the song (1-{n_bars}), like 3,4,9-12")
    ready, msgs = S.readiness(sheet)
    draft = bool(body.get("draft"))
    if not ready and not draft:
        low = sorted({b["n"] for b in sheet["bars"] for c in b.get("chords", []) if c.get("root_pc") is not None and float(c.get("conf", 1.0)) < S.LOW_CONF})
        if low and not sheet.get("approved"):
            shown = [str(n) for n in low[:5]]
            where = "bar " + shown[0] if len(shown) == 1 else "bars " + ", ".join(shown[:-1]) + (", " if len(low) > 5 else " and ") + shown[-1] + (" and more" if len(low) > 5 else "")
            _fail(f"The lead sheet is a draft and the reader was not sure of the chords in {where}: check them above and press \"I have checked this\", or tick \"go ahead as a draft\".")
        _fail("Check the chords first: " + plain(msgs[0] if msgs else "the lead sheet is not ready") + " (or tick \"go ahead as a draft\").")
    midip = None
    if mode.get("midi"):
        midip, partlabel = check_part(d, st, body.get("part"))
    srcp, srclabel, prep = check_source(d, st, need, body.get("source"))
    if midip:
        srclabel += ", playing " + partlabel
    kept = [t for t in kept_takes(st) if not reroll or t["id"] != reroll["id"]]
    seen_p, seen = sheet_seeing(d, st, sheet, kept)
    use_sheet = seen_p or sheet_p
    if SV.JOB["status"] == "running":                      # before anything is written: a refused make leaves no record and no folder
        raise RuntimeError("something is already running: wait for it to finish")

    with LOCK:
        st, d = load_song(slug)
        n = st.get("next_make", 1)
        st["next_make"] = n + 1
        run = f"runs/{n}"
        title = card["title"] + ("" if len(card["modes"]) < 2 else f" ({mode.get('label', mode['id'])})")
        if recipe:
            title = f"Recipe: {recipe}"
        rec = dict(id=n, card=card["id"], mode=mode["id"], cmd=cmd, title=title, values=values, preset=preset or "", seed=seed, n_takes=takes,
                   run=run, status="running", job=0, source=srclabel, seen=seen, report="", lock=lock, reroll_of=(reroll or {}).get("id"),
                   started=time.strftime("%H:%M:%S"), source_spec=clean_source(body.get("source")), recipe=recipe or "",
                   sets=rwords)
        st.setdefault("makes", []).append(rec)
        save_song(d, st)
    out_dir = Path(d) / run

    def drop_make():
        def drop(s_):
            s_["makes"] = [m for m in s_.get("makes", []) if m["id"] != n]
        update_song(slug, drop)
        shutil.rmtree(out_dir, ignore_errors=True)

    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        if reroll and lock:
            prepare_base(d, out_dir, cmd, reroll)
    except Exception:
        drop_make()
        raise

    pos = [a.replace("{src}", srcp or "") for a in mode.get("args", ["{src}"] if need else []) if srcp or a != "{src}"]
    style, role = None, None
    if recipe:
        pos = [recipe] + ([srcp] if srcp else [])
    if mode.get("role"):
        style, role = role_style(mod, mode["role"])
    argv = [cmd] + ([role] if style == "positional" else []) + pos
    common = [f"--sheet={use_sheet}", f"--seed={seed}"]
    if draft:
        common.append("--draft")
    opt = flags(values, table)
    if preset:
        opt.append(f"--preset={preset}")
    for k, v in (mode.get("fixed") or {}).items():
        if k in table:
            opt += flags({k: v}, table)
    if mode.get("role") and style == "option":
        opt.append(f"--role={role}")
    opt += [f"--set={w}" for w in rwords]
    if midip:
        opt.append(f"--midi={midip}")
    opt.append(f"--takes={takes}")
    if lock:
        opt.append(f"--lock={lock}")
    first = list(argv) + common + opt
    second = list(argv) + common + opt + [f"--out={out_dir}"]
    slow = need is not None and cmd != "loopbox"
    if slow and takes > 1:                                   # a cheap look first: the report of the first take, nothing written
        first = [("--takes=1" if a.startswith("--takes=") else a) for a in first]
    steps = []
    if prep:
        steps.append(prep)

    def report():
        code, text = sh(first)
        if code != 0:
            fail(last_line(text) or f"hypnomix {cmd} could not make this", slug, n)
        SV.JOB["log"].append("Report first: nothing was written yet. Now the same, written as new files.")
        return None

    box = {}

    def write():
        code, text = sh(second)
        if code != 0:
            fail(last_line(text) or f"hypnomix {cmd} could not make this", slug, n)
        box["text"] = text
        if mode.get("each"):                                 # a loop tool writes many loops: each becomes a take of its own
            folder = latest_run(out_dir, cmd)
            if folder is not None:
                split_loops(folder)
        return None

    def hear():
        folder = latest_run(out_dir, cmd)
        if folder is None:
            fail("the tool wrote nothing", slug, n)
        if mode.get("each"):                                 # loops play on their own: no copy of the song under each of a dozen loops
            SV.JOB["log"].append("Loops are heard on their own (not set against the song), so no extra sound files are made.")
            return None
        try:
            song_p = song_audio(st, sheet, d, make=True)
        except _create_error() as e:
            song_p = ""
            SV.JOB["log"].append(f"(the stems could not be added up: {_plain(e)})")
        if not song_p:
            st2, _ = load_song(slug)
            song_p = str(bed_wav(d, st2, sheet, kept_takes(st2)))
        argv_h = ["hear", f"--from={folder}", f"--sheet={sheet_p}", f"--song={song_p}", f"--out={out_dir / 'heard'}"]
        if hear_bars:
            argv_h.append(f"--bars={hear_bars}")
        code, text = sh(argv_h)
        box["heard"] = (code, text)
        if code != 0:
            SV.JOB["log"].append("(the part could not be set against the song; its own sound will play instead)")
        return None

    def done():
        folder = latest_run(out_dir, cmd)
        try:
            take_rows = collect(d, folder, box.get("text", ""), rec, kept=kept, reroll=reroll, sheet=sheet, seen=seen, heard=box.get("heard"),
                                heard_dir=out_dir / "heard", each=bool(mode.get("each")))
        except RuntimeError as e:
            fail(str(e), slug, n)

        def fin(s):
            for m in s["makes"]:
                if m["id"] == n:
                    m.update(status="done", report=box.get("text", "")[:8000], takes=[r["id"] for r in take_rows],
                             folder=rel(d, folder), reason="")
            for r in take_rows:
                s["takes"][r["id"]] = r
        update_song(slug, fin)
        return None

    if lock:                                                  # the tool reads the earlier take from --out, so it cannot report without it
        steps.append(("Keeping the bars you chose from that take (it is one new take in its own new folder)", lambda: SV.JOB["log"].append("A lock reads the earlier take, so this one goes straight to a new folder: nothing already written is touched."), True))
    else:
        steps.append(("Report first: what it would make (nothing is written)", report, True))
    steps += [(f"Making {takes} take{'s' if takes != 1 else ''}" if not mode.get("each") else "Making the loops", write, True),
              ("Hearing it against the song", hear, False),
              ("Saving the takes", done, True)]
    what = f"{takes} take{'s' if takes != 1 else ''}" if not mode.get("each") else "the loops"
    try:
        jid = SV.run_job("create", f"Make {card['title'].lower()}: {what}", steps, d)
    except RuntimeError:                                      # another job began in the meantime: this make never started
        drop_make()
        raise

    def tag(s):
        for m in s["makes"]:
            if m["id"] == n:
                m["job"] = jid
    update_song(slug, tag)
    return dict(job=jid, make=n)


def latest_run(out_dir, cmd):
    best = None
    for p in Path(out_dir).glob(f"{cmd}-*"):
        m = re.match(rf"^{re.escape(cmd)}-(\d+)$", p.name)
        if m and p.is_dir() and (p / "manifest.json").is_file() and (best is None or int(m.group(1)) > best[0]):
            best = (int(m.group(1)), p)
    return best[1] if best else None


def prepare_base(d, out_dir, cmd, take):
    """For a re-roll that keeps bars: a run folder of its own holding the chosen take as its take 1, flagged kept, so the tool's
    --lock reads the bars from exactly that take (no other file of the song is touched)."""
    src = inside(d, take["folder"])
    base = Path(out_dir) / f"{cmd}-1"
    base.mkdir(parents=True, exist_ok=True)
    files = []
    n = take["n"]
    for f in take.get("files", []):
        new = re.sub(rf"^take-{n}(?=[.\- ])", "take-1", f["name"])
        shutil.copy2(src / f["name"], base / new)
        files.append(dict(f, name=new))
    man = dict(tool=f"hypnomix {cmd}", command=cmd, takes_requested=1, takes=[dict(n=1, files=files, kept=True, hash="", locked_bars=[])],
               files=[], note="the take this re-roll keeps bars from")
    (base / "manifest.json").write_text(json.dumps(man, indent=1), encoding="utf-8")


LOOP_EXT = (".wav", ".mid")


def loop_name(stem):
    """A loop's file stem as words: drums-straight-rock-take2 -> drums straight rock (take 2)."""
    m = re.match(r"^(.*)-take(\d+)$", stem)
    words = (m.group(1) if m else stem).replace("-", " ").replace("_", " ")
    return words + (f" (take {m.group(2)})" if m else "")


def split_loops(folder):
    """The loop tool puts a whole starter pack into one take (or, cut from a song, into no take at all). Here every loop is its own
    take, so each can be played, kept or set aside by itself and land can place it alone. The tool's own manifest stays beside it as
    manifest.tool.json; this is the only change, inside the run folder this page made."""
    from hypnomix.core import atomic
    from hypnomix.create import out as O
    folder = Path(folder)
    man = O.load_manifest(folder)
    if not isinstance(man, dict) or man.get("split_by") == "create-tab":
        return man
    files = []
    for t in man.get("takes") or []:
        files += list(t.get("files") or [])
    files += list(man.get("files") or [])
    groups = {}
    for f in files:
        name = str(f.get("name", ""))
        stem = name[:-len(".prov.json")] if name.endswith(".prov.json") else Path(name).stem
        groups.setdefault(stem, []).append(f)
    takes = []
    for i, (stem, fs) in enumerate(sorted(groups.items()), 1):
        takes.append(dict(n=i, name=loop_name(stem), files=fs, kept=False, locked_bars=[],
                          hash=O.text_hash("|".join(str(f.get("hash", "")) for f in fs))))
    if not takes:
        return man
    try:
        shutil.copy2(folder / "manifest.json", folder / "manifest.tool.json")
    except OSError:
        pass
    new = dict(man, takes=takes, files=[], takes_requested=len(takes), split_by="create-tab",
               note="each loop is a take of its own (made by the Workshop tab from the tool's manifest.tool.json)")
    atomic.write_json(folder / "manifest.json", new, indent=1, sort_keys=True)
    return new


def loop_block(text, name):
    """The report's own lines about one loop: from the line that names its file to the blank line (or the next file's line)."""
    lines = str(text).splitlines()
    for i, l in enumerate(lines):
        if l.strip().startswith(name):
            out = [l.strip()]
            for x in lines[i + 1:]:
                if not x.strip() or re.match(r"^\S+\.wav\b", x.strip()):
                    break
                out.append(x.rstrip())
            return "\n".join(out)[:3000]
    return ""


def drop_sketch_files(folder, man, ab, cmd):
    """The sketch WAV the tool writes beside each MIDI take is never played here (hear plays the notes itself, per its own report),
    and it is the largest file of the take. Once hear has made a take's own sound, the sketch file and its .prov.json go, and the
    manifest stops listing it. Only a MIDI take whose sound hear made, only inside this make's own folder. Returns the manifest."""
    from hypnomix.core import atomic
    changed = False
    for t in man.get("takes", []):
        row = ab.get(f"take-{t['n']}") or {}
        files = t.get("files", [])
        if not any(f.get("kind") == "mid" for f in files) or not row.get("part"):
            continue
        keep_files = []
        for f in files:
            if f.get("kind") == "wav" and "sketch" in str(f.get("name", "")) and not str(f["name"]).startswith(("/", "\\", ".")) and "/" not in str(f["name"]) and "\\" not in str(f["name"]):
                for nm in (f["name"], f["name"] + ".prov.json"):
                    try:
                        (Path(folder) / nm).unlink()
                    except OSError:
                        pass
                changed = True
            else:
                keep_files.append(f)
        t["files"] = keep_files
    if changed:
        atomic.write_json(Path(folder) / "manifest.json", man, indent=1, sort_keys=True)
    return man


def collect(d, folder, text, rec, kept, reroll, sheet, seen, heard, heard_dir, each=False):
    """One record per take the tool wrote: its files, its report text, and the files that hear made for it."""
    from hypnomix.create import out as O, sheet as S
    man = O.load_manifest(folder) or {}
    ab = {}
    hear_dir = latest_run(heard_dir, "hear") if heard_dir.is_dir() else None
    if hear_dir and (hear_dir / "ab" / "ab.json").is_file():
        try:
            ab = json.loads((hear_dir / "ab" / "ab.json").read_text(encoding="utf-8"))
        except ValueError:
            ab = {}
    if man.get("takes") and not each and ab:
        man = drop_sketch_files(folder, man, ab, rec["cmd"])
    nums = [t["n"] for t in man.get("takes", [])]
    previews = split_takes(text, nums) if not each else {t["n"]: loop_block(text, str(t["files"][0]["name"]) if t.get("files") else "") for t in man.get("takes", [])}
    rows = []
    for t in man.get("takes", []):
        n = t["n"]
        tid = f"m{rec['id']}t{n}"
        files = [dict(name=f["name"], kind=f.get("kind", ""), detail=f.get("detail") or {}) for f in t.get("files", [])]
        mid = next((f["name"] for f in files if f["kind"] == "mid"), None)
        wavs = [f for f in files if f["kind"] == "wav"]
        from hypnomix.create import takefiles as TF
        chosen = TF.choose(folder, files).audio                 # a stack's sound is its sum, never voice 1 (the rule hear and land use)
        wav = next((f["name"] for f in wavs if "sketch" in f["name"]), (chosen[0]["name"] if chosen else wavs[0]["name"]) if wavs else None)
        row = ab.get(f"take-{n}") or {}
        audio = {}
        if hear_dir and row:
            for key, k in (("a", "song"), ("b", "with"), ("part", "part"), ("click", "click")):
                if row.get(key) and (hear_dir / "ab" / row[key]).is_file():
                    audio[k] = rel(d, hear_dir / "ab" / row[key])
        rows.append(dict(id=tid, make=rec["id"], n=n, card=rec["card"], title=rec["title"], seed=rec["seed"], lock=list(t.get("locked_bars") or []),
                         state="new", folder=rel(d, folder), files=files, mid=rel(d, folder / mid) if mid else None,
                         wav=rel(d, folder / wav) if wav else None, preview=previews.get(n, ""), audio=audio,
                         name=str(t.get("name", ""))[:80] if each else "", each=bool(each),
                         sketch=False if each else (bool(row.get("sketch")) if row else bool(mid and any("sketch" in w["name"] for w in wavs))),
                         heard_note=str(row.get("note", ""))[:300] if row else "",
                         heard_seconds=row.get("seconds"), sheet_hash=S.sheet_hash(sheet), seen=list(seen), cmd=rec["cmd"],
                         from_take=(reroll or {}).get("id"), values=rec["values"], preset=rec["preset"]))
    if not rows:
        raise RuntimeError("the tool wrote no takes")
    return rows


def reroll(body):
    slug = _need_text(body, "song")
    st, d = load_song(slug)
    tid = _need_text(body, "take")
    t = st["takes"].get(tid)
    if t is None:
        _fail("that take is not in this song")
    make = next((m for m in st["makes"] if m["id"] == t["make"]), None)
    if make is None:
        _fail("that take's settings are gone")
    if t.get("each"):
        _fail("a loop is not made again by itself: make the loops again with another seed")
    if t.get("tidied") and str(body.get("lock") or "").strip() and any(
            f.get("kind") == "wav" and not (inside(d, t["folder"]) / f["name"]).is_file() for f in t.get("files", [])):
        _fail("that take's sound was cleared to save space, so bars cannot be kept from it: make another take without bars to keep, or make the part again")
    seed = max([m["seed"] for m in st["makes"] if m["card"] == make["card"]] + [make["seed"]]) + 1
    nb = dict(song=slug, card=make["card"], mode=make["mode"], values=make["values"], preset=make["preset"] or None, seed=seed, takes=1,
              lock=body.get("lock") or "", draft=body.get("draft"), hear_bars=body.get("hear_bars"),
              source=body.get("source") or source_of(make, st), recipe=make.get("recipe") or None,
              sets=dict(w.split("=", 1) for w in make.get("sets", []) if "=" in w))
    return start_make(nb, reroll=t)


def source_of(make, st):
    """A re-roll works on what the first make worked on."""
    s = make.get("source_spec")
    return s if isinstance(s, dict) else None


def clean_source(src):
    if not isinstance(src, dict):
        return None
    out = {"kind": str(src.get("kind", ""))[:8]}
    if isinstance(src.get("take"), str):
        out["take"] = src["take"][:40]
    if isinstance(src.get("path"), str):
        out["path"] = src["path"][:1000]
    return out


# ---------------------------------------------------------------- keep, land
def keep(body):
    from hypnomix.create import out as O
    slug = _need_text(body, "song")
    st, d = load_song(slug)
    tid = _need_text(body, "take")
    state = body.get("state", "kept")
    if state not in ("kept", "new", "rejected"):
        _fail("state is one of: kept, new, rejected")
    t = st["takes"].get(tid)
    if t is None:
        _fail("that take is not in this song")
    try:
        O.mark_kept(inside(d, t["folder"]), [t["n"]], state == "kept")
    except _create_error() as e:
        raise ValueError(_plain(e))

    def fin(s):
        s["takes"][tid]["state"] = state
        s["land"] = None                                       # what was reported for the old set of kept parts no longer holds
        relabel(s)
    update_song(slug, fin)
    return dict(song=slug, take=tid, state=state)


def relabel(s):
    """Two kept parts of one kind are told apart: Bass, Bass 2."""
    count = {}
    for t in sorted(s["takes"].values(), key=lambda x: (x["make"], x["n"])):
        if t["state"] == "kept":
            count[t["card"]] = count.get(t["card"], 0) + 1
            t["label"] = f"{t['title']}: {t['name']}" if t.get("name") else (t["title"] if count[t["card"]] == 1 else f"{t['title']} {count[t['card']]}")
        else:
            t["label"] = t["title"]


def land_adapter(d, st, sheet_p, takes, to, out_dir=None):
    """The command line of the land tool for these kept takes: the run folders they came from (each take is flagged kept in its
    manifest, which is what land reads), the lead sheet for the bars, and, when the song is a session and the person chose it, the
    session itself. Its own words decide what it writes and where."""
    folders, names = [], []
    for t in sorted(takes, key=lambda x: (x["make"], x["n"])):
        f = str(inside(d, t["folder"]))
        if f not in folders:
            folders.append(f)
    for f in folders:
        for t in sorted(takes, key=lambda x: (x["make"], x["n"])):
            if str(inside(d, t["folder"])) == f:
                names.append((t.get("label") or t["title"]).replace(",", " "))
    argv = ["land"] + folders + [f"--sheet={sheet_p}", f"--to={to}", f"--role={','.join(names)}"]
    src = st.get("source") or ""
    if src and Path(src).exists() and (Path(src).is_dir() or (to != "files" and Path(src).suffix.lower() in (".als", ".rpp", ".ardour"))):
        argv.append(f"--song={src}")                      # a folder of stems is named as the folder: the sheet's own path is only its first stem
    if out_dir is not None:
        argv.append(f"--out={out_dir}")
    return argv


def land(body):
    from hypnomix.create import sheet as S
    SV = _sv()
    slug = _need_text(body, "song")
    st, d = load_song(slug)
    if not tool_built("land"):
        raise RuntimeError("hypnomix land is not part of this build yet, so nothing can be placed")
    kept = kept_takes(st)
    if not kept:
        _fail("keep a part first: nothing has been kept in this song")
    to = body.get("to", "files")
    if to not in ("files", "auto"):
        _fail("to is files (only files, inside this app's folder) or auto (files, and a new copy of the session beside the original)")
    sheet_p = current_sheet_path(d)
    want = kept_hash([t["id"] for t in kept], S.sheet_hash(load_sheet(sheet_p))) + ":" + to
    apply = body.get("ok") is True
    out_dir = d / "landed"
    if apply:
        land_state = st.get("land") or {}
        if land_state.get("for") != want or not land_state.get("report"):
            raise RuntimeError("press \"Show what will be written\" first: the parts or the choice changed since the last report")
    argv = land_adapter(d, st, sheet_p, kept, to)

    def report():
        code, text = sh(argv)
        if code != 0:
            raise RuntimeError(last_line(text) or "land could not report")

        def fin(s):
            s["land"] = {"for": want, "report": plain_land(text)[:8000], "at": time.strftime("%H:%M:%S"), "to": to}
        update_song(slug, fin)
        return None

    def write():
        out_dir.mkdir(parents=True, exist_ok=True)
        code, text = sh(argv + [f"--out={out_dir}"])
        if code != 0:
            raise RuntimeError(last_line(text) or "land could not write")

        made = latest_run(out_dir, "land")
        names = sorted(p.name for p in made.iterdir() if p.is_file() and not p.name.endswith(".prov.json") and p.name != "manifest.json") if made else []

        def fin(s):
            s["land"] = dict(s.get("land") or {}, written=plain_land(text)[:8000], done_at=time.strftime("%H:%M:%S"), folder=str(made or out_dir), made=names[:40])
        update_song(slug, fin)
        return None

    if apply:
        jid = SV.run_job("create", "Land the kept parts (writing new files)", [("Writing the kept parts as new files", write, True)], d)
    else:
        jid = SV.run_job("create", "Land the kept parts: what would be written", [("Report first: nothing is written", report, True)], d)
    return dict(job=jid, apply=apply)


def together(body):
    """Hear the kept parts as one sketch, set against the song (hear --parts): the whole arrangement so far, by ear, before landing it.
    Made in the song's folder (together/tN/), one run kept: the one before it is removed when the new one is made."""
    from hypnomix.create import sheet as S
    SV = _sv()
    slug = _need_text(body, "song")
    st, d = load_song(slug)
    kept = sorted(kept_takes(st), key=lambda x: (x["make"], x["n"]))
    parts, labels = [], []
    for t in kept:
        rp = t.get("mid") if (t.get("mid") and not t.get("each")) else (t.get("wav") or (t.get("audio") or {}).get("part"))
        if rp:
            parts.append(str(inside(d, rp)))
            labels.append(t.get("label") or t["title"])
    if len(parts) < 2:
        _fail("keep at least two parts, then they can be heard together")
    sheet_p = current_sheet_path(d)
    want = kept_hash([t["id"] for t in kept], S.sheet_hash(load_sheet(sheet_p)))
    if SV.JOB["status"] == "running":
        raise RuntimeError("something is already running: wait for it to finish")
    n = int(st.get("next_together", 1))
    out_dir = Path(d) / "together" / f"t{n}"

    def play():
        sheet = load_sheet(sheet_p)
        try:
            song_p = song_audio(st, sheet, d, make=True)
        except _create_error() as e:
            song_p = ""
            SV.JOB["log"].append(f"(the stems could not be added up: {_plain(e)})")
        code, text = sh(["hear", "--parts", *parts, f"--sheet={sheet_p}", *([f"--song={song_p}"] if song_p else []), f"--out={out_dir}"])
        hd = latest_run(out_dir, "hear") if code == 0 else None
        if hd is None or not (hd / "ab" / "ab.json").is_file():
            fail(last_line(text) or "hear could not play these parts together")
        try:
            ab = json.loads((hd / "ab" / "ab.json").read_text(encoding="utf-8"))
        except ValueError:
            ab = {}
        row = ab.get("together") or next(iter(ab.values()), {})
        # with no recording hear makes only the parts alone and with the click (its a and b files are those two again)
        kinds = (("a", "song"), ("b", "with"), ("part", "part"), ("click", "click")) if song_p else (("part", "part"), ("click", "click"))
        files = {k: rel(d, hd / "ab" / row[key]) for key, k in kinds if row.get(key) and (hd / "ab" / row[key]).is_file()}
        if not files:
            fail("hear made no sound for these parts")

        def fin(s):
            old = (s.get("together") or {}).get("run")
            s["together"] = dict(for_=want, parts=labels, audio=files, bars=row.get("bars"), seconds=row.get("seconds"), run=f"together/t{n}",
                                 note=str(row.get("note", ""))[:300], at=time.strftime("%H:%M:%S"))
            s["next_together"] = n + 1
            if old and old != f"together/t{n}":
                shutil.rmtree(Path(d) / old, ignore_errors=True)
        update_song(slug, fin)
        return None

    return dict(job=SV.run_job("create", f"Hear the {len(parts)} kept parts together", [("Playing the kept parts together, set against the song", play, True)], d))


def folder_mb(d):
    total = 0
    for p in Path(d).rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return round(total / 1e6, 1)


def tidy(body):
    """Free disk space: the sound of every take that is not kept (what hear made for it, a MIDI take's sketch WAV, and ALL the audio of an
    audio take: a stack's voices and sum, a texture's file) is deleted, and so is the folder of a make that did not finish (stopped,
    failed, or cut off by a restart) when no take names it. The notes, the reports and every kept take stay, and so does the one
    'song alone' file each make shares. Only files this page made."""
    slug = _need_text(body, "song")
    if _sv().JOB["status"] == "running":
        raise RuntimeError("something is already running: wait for it to finish, then free the space")
    st, d = load_song(slug)
    with LOCK:
        if settle_makes(st):
            save_song(d, st)
    freed, gone, runs = 0, [], 0
    held = set()                                                   # files a take that stays still names: never deleted
    for t in st["takes"].values():
        if t["state"] == "kept":
            held.update(str(inside(d, t["folder"]) / f["name"]) for f in t.get("files", []))
    for t in st["takes"].values():
        if t["state"] == "kept" or t.get("tidied"):
            continue
        names = [inside(d, v) for k, v in (t.get("audio") or {}).items() if k != "song"]
        if t.get("mid") and t.get("wav") and t.get("sketch"):
            names.append(inside(d, t["wav"]))
        own = bool(t.get("wav")) and not t.get("sketch") and not t.get("each")   # an audio take (a stack, a texture, a space...): its own files are the weight (a stack has a notes file too)
        if own:
            names += [inside(d, t["folder"]) / f["name"] for f in t.get("files", []) if f.get("kind") == "wav"]
        for f in names:
            if f.is_file() and f.suffix == ".wav" and str(f) not in held:
                freed += f.stat().st_size
                f.unlink()
        gone.append(t["id"])
    for m in st.get("makes", []):                                  # a make that did not finish (stopped, failed, the app restarted) leaves a folder no take names
        run = m.get("run")
        if m.get("status") == "failed" and run and not m.get("tidied_run") and not any(str(t.get("folder", "")).replace("\\", "/").startswith(run.replace("\\", "/") + "/") for t in st["takes"].values()):
            p = inside(d, run)
            if p.is_dir():
                freed += sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
                shutil.rmtree(p, ignore_errors=True)
                runs += 1
    if gone or runs:
        def fin(s):
            for tid in gone:
                s["takes"][tid]["tidied"] = True
                s["takes"][tid]["audio"] = {k: v for k, v in (s["takes"][tid].get("audio") or {}).items() if k == "song"}
                if s["takes"][tid].get("mid") and s["takes"][tid].get("sketch"):
                    s["takes"][tid]["wav"] = None
                elif s["takes"][tid].get("wav") and not s["takes"][tid].get("each"):
                    s["takes"][tid]["wav"] = None
            for m in s.get("makes", []):
                if m.get("status") == "failed" and m.get("run") and not (Path(d) / m["run"]).exists():
                    m["tidied_run"] = True
        update_song(slug, fin)
    return dict(song=slug, freed_mb=round(freed / 1e6, 1), takes=len(gone), runs=runs)


# ---------------------------------------------------------------- audio
def audio_response(q, headers):
    slug = q.get("song", "")
    st, d = load_song(slug)
    t = st["takes"].get(q.get("take", "")) if q.get("take") != "together" else ({"audio": (st.get("together") or {}).get("audio") or {}, "wav": None})
    if t is None:
        return 404, {"error": "no such take"}
    kind = q.get("kind", "with")
    rp = (t.get("audio") or {}).get({"with": "with", "song": "song", "part": "part", "click": "click"}.get(kind, ""), None) if kind != "raw" else t.get("wav")
    if kind == "part" and not rp:
        rp = t.get("wav")
    if kind == "with" and not rp:
        rp = (t.get("audio") or {}).get("part") or t.get("wav")
    if not rp:
        return 404, {"error": "that take has no such sound"}
    f = inside(d, rp)
    if not (f.is_file() and f.suffix == ".wav"):
        return 404, {"error": "that sound is gone"}
    data = f.read_bytes()
    size = len(data)
    hdr = (headers.get("Range") or "").strip()
    if hdr:
        rng = re.match(r"^bytes=(\d*)-(\d*)$", hdr)
        if rng is None or (rng[1] == "" and rng[2] == ""):
            return 200, data, "audio/wav", {"Accept-Ranges": "bytes"}          # not a range we understand: the whole file, as a server may
        if rng[1] == "":                                                      # a suffix range: the last N bytes
            last = int(rng[2])
            if last == 0 or size == 0:
                return 416, b"", "audio/wav", {"Content-Range": f"bytes */{size}"}
            a, b = max(0, size - last), size - 1
        else:
            a = int(rng[1])
            b = min(int(rng[2]), size - 1) if rng[2] != "" else size - 1
            if a >= size or b < a:
                return 416, b"", "audio/wav", {"Content-Range": f"bytes */{size}"}
        return 206, data[a:b + 1], "audio/wav", {"Content-Range": f"bytes {a}-{b}/{size}", "Accept-Ranges": "bytes"}
    return 200, data, "audio/wav", {"Accept-Ranges": "bytes"}


# ---------------------------------------------------------------- routes
def handle_get(path, q, headers=None):
    try:
        return _get(path, q, headers)
    except _create_error() as e:                    # a tool's own plain sentence (it is a SystemExit: it must not leave this function)
        raise ValueError(_plain(e))


def _get(path, q, headers):
    if path == "/create.js":
        return 200, Path(__file__).with_name("create.js").read_bytes(), "text/javascript; charset=utf-8"
    if path == "/api/create/state":
        out = dict(songs=songs_json(), cards=cards_json(), job=job_json(), home=str(root()), song=None,
                   tools=dict(land=tool_built("land"), leadsheet=tool_built("leadsheet")))
        if q.get("song"):
            out["song"] = public_song(q["song"])
        return 200, out
    if path == "/api/create/params":
        cmd = q.get("cmd", "")
        hide = set()
        for c in CARDS:
            for m in c["modes"]:
                if m["cmd"] == cmd:
                    hide |= set(m.get("fixed", {})) | set(m.get("hide", []))
        try:
            out = params_payload(cmd, hide)
            if cmd == "recipe":
                out["recipes"] = recipe_list()
            return 200, out
        except LookupError as e:
            return 404, {"error": str(e)}
    if path == "/api/create/audio":
        return audio_response(q, headers or {})
    return None


def handle_post(path, body):
    SV = _sv()
    try:
        return _post(path, body, SV)
    except _create_error() as e:                    # a tool's own plain sentence (it is a SystemExit: it must not leave this function)
        raise ValueError(_plain(e))
    except LookupError as e:
        raise RuntimeError(str(e))


def _post(path, body, SV):
    if path == "/api/create/sheet":
        op = body.get("op")
        if op == "new":
            return 200, dict(song=new_song(body))
        if op == "read":
            return 200, read_song(body)
        return 200, edit_sheet(body)
    if path == "/api/create/make":
        return 200, start_make(body)
    if path == "/api/create/keep":
        res = keep(body)
        if body.get("state") == "kept":
            from hypnomix.app import taste_signals as SIG
            SIG.chose("part", "kept", body.get("take") or "", str(body.get("song") or ""))
        return 200, res
    if path == "/api/create/reroll":
        return 200, reroll(body)
    if path == "/api/create/land":
        return 200, land(body)
    if path == "/api/create/together":
        return 200, together(body)
    if path == "/api/create/tidy":
        return 200, tidy(body)
    return None
