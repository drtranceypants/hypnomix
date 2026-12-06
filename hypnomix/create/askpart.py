"""askpart: ask for a part in plain words, and let the rules do the composing.

This is the module behind the Assistant's make_part tool. It is NOT one of the `hypnomix` commands: a request is a small JSON
note written for an assistant, and a person at a terminal asks the tools directly (hypnomix drums, part, pulse). Run it as a module.

Usage
  python -m hypnomix.create.askpart --sheet sheet.json --summary        the song on one small page (what an assistant is shown)
  python -m hypnomix.create.askpart --sheet sheet.json --params bass    the settings the rule-based tool for a role understands
  python -m hypnomix.create.askpart --sheet sheet.json --request '{"role": "bass", "sections": ["chorus"], "density": 0.3}'
                                                                   a short plan and a preview of the takes (writes nothing)
  python -m hypnomix.create.askpart --sheet sheet.json --request request.json --out takes
                                                                   write the takes as NEW files in takes/askpart-<n>/

What this is. A part request is a small JSON note saying what you want: the role (drums, pulse, bass, comp, pad, arp, counter,
hook; "melody" is taken as hook), where (bars like "9-16", or section names like "chorus"), how busy (density), where it sits (register low, mid or
high), whether it follows the song's kick or keeps out of the way of the vocal, how plain or intricate (complexity), how loose
or tight it plays against your song's measured feel (feel), a few style words, how many takes and the seed. Anything the rule-based tools can be asked
(their own settings and presets) can also be named under "settings". The request is checked against the settings of the tool
that will make the part: a value out of range is brought into range and said so, a setting the tool does not have is dropped and
said so, and a request that cannot be understood (an unknown role, a bar the song does not have, a word where a number
belongs) is refused in one plain sentence before anything is made.

Who writes the notes. The rules do. The request only chooses and tunes the rule-based tools (drums, part, pulse): it never
contains notes, and no model, downloaded sample or loop is used. When an assistant (a language model you chose in the
app) wrote the request for you, the files say so; the notes are the same either way. The assistant is shown only the text
summary of the lead sheet, never audio. Same request, same seed, same bytes.

What it reads
  The lead sheet (--sheet). A sheet that is not approved and holds chords it was not sure of is refused unless you add
  --draft, as in every Workshop tool.

What it writes (only with --out DIR; otherwise nothing is written)
  DIR/askpart-<n>/take-N.mid          the part for the chosen bars, editable in any DAW (everything outside them is left empty)
  DIR/askpart-<n>/take-N-sketch.wav   a plain synthesised sketch of it, made by hypnomix, true peak at or under -1 dBTP
  DIR/askpart-<n>/request.json        the request as it was understood, what was changed to fit, the plan, and the tool's command line
  DIR/askpart-<n>/manifest.json, and a .prov.json beside every file.
  Report first: with no --out it prints the plan and a bar-by-bar preview of every take, and writes nothing that stays.

Options of this command
  --summary          print the lead-sheet summary and stop
  --params ROLE      print the settings the tool for that role understands and stop
  --request TEXT     the request as JSON text, or @FILE to read it from a file (a request file name also works)
  --draft            go ahead on a sheet that is not approved (the report says so)
  Standard options: --out, --seed, --takes (used when the request does not say), --json, --sheet. --lock is not supported
  here: to keep bars of an earlier take, use the part's own command.

What it never does: write over a file, change your session, write notes by any means other than the rule-based tools,
send anything anywhere, or judge how the result sounds. It checks by measurement (the notes are inside the chosen bars, the
number of takes, the same seed gives the same file); whether a take is any good is for your ears.
"""
import importlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from hypnomix.create import CreateError, out as O, params as P, sheet as S

MAX_TAKES = 6                      # more takes than this is more to listen to than anyone will
SKETCH_SR = 44100
EXEC_TIMEOUT = 300                 # seconds one tool may take
SUMMARY_TOKENS = 1200              # the aim for the lead-sheet summary of a 4-minute song
CHARS_PER_TOKEN = 3.5              # a cautious count: the summary is mostly chord names and numbers
EDGE_BEATS = 0.04                  # a note belongs to the bar of its nearest grid slot (a downbeat played a hair early is not the bar before)

# ---------------------------------------------------------------- the roles and the tools that make them
TOOL_OF_ROLE = {"drums": "drums", "pulse": "pulse"}            # every other role is made by `part`
PART_ROLES = ("bass", "pad", "comp", "arp", "counter", "hook")          # what `part` makes (its own table is read when it has one)
# other words for a role, each with the roles it may mean (the first one this copy of hypnomix has)
ROLE_WORDS = {"drum": ("drums",), "beat": ("drums",), "kit": ("drums",), "percussion": ("drums",), "gate": ("pulse",),
              "pulses": ("pulse",), "chords": ("comp",), "chord": ("comp",), "keys": ("comp",), "piano": ("comp",),
              "stabs": ("comp",), "comping": ("comp",), "strings": ("pad",), "pads": ("pad",), "arpeggio": ("arp",),
              "arpeggios": ("arp",), "arpeggiator": ("arp",), "melody": ("melody", "hook"), "lead": ("melody", "hook"),
              "topline": ("melody", "hook"), "tune": ("melody", "hook"), "motif": ("hook",), "riff": ("hook",),
              "countermelody": ("counter",), "counter-melody": ("counter",), "bassline": ("bass",), "bass line": ("bass",)}
NOT_FOR_SHEET = ("bpm", "bars", "meter", "form")                # settings of a tool that makes a plain grid when there is no sheet
HIDDEN = NOT_FOR_SHEET + ("show",)                              # never offered: they are about a plain grid or the width of a report
HIDDEN_BY_TOOL = {"part": ("sections",),                        # where is cut afterwards, whatever the tool does with it
                  "pulse": ("start", "drums", "drums_is_mix", "sens", "key", "length")}   # no lead sheet, or a file name the request must not pick


def hidden(tool):
    return HIDDEN + HIDDEN_BY_TOOL.get(tool, ())
MODULES = {}                                                    # tests put stand-in tool modules here: {"part": module}


def _module(tool):
    """(module, None) or (None, a plain sentence) for one of the rule-based tools."""
    if tool in MODULES:
        return MODULES[tool], None
    try:
        return importlib.import_module(f"hypnomix.create.{tool}"), None
    except ImportError:
        return None, f"the {tool} tool is not in this copy of hypnomix, so that part cannot be made here"


def part_roles():
    """The roles `part` makes: its own table when it has one, else the usual six."""
    mod, _ = _module("part")
    p = (getattr(mod, "PARAMS", None) or {}).get("role") if mod is not None else None
    return tuple(p.choices) if p is not None and p.choices else PART_ROLES


def all_roles():
    return ("drums", "pulse") + part_roles()


def tool_of(role):
    return TOOL_OF_ROLE.get(role, "part")


# ---------------------------------------------------------------- what a request may say
REQUEST = {
    "density": P.Param(0.5, 0.0, 1.0, 0.05, "float", "how busy the part is: 0 sparse, 1 busy"),
    "complexity": P.Param(0.5, 0.0, 1.0, 0.05, "float", "how plain (0) or intricate (1) the rhythm is"),
    "register": P.Param("mid", kind="choice", choices=("low", "mid", "high"), help="where the part sits in its usual range"),
    "follow_kick": P.Param(False, kind="bool", help="lock the rhythm to the song's own kick hits"),
    "avoid_vocal": P.Param(False, kind="bool", help="keep out of the way where the song's vocal sings"),
    "feel": P.Param("measured", kind="choice", choices=("measured", "tight", "behind", "ahead", "loose"),
                    help="how it sits on the beat (measured: the way the song's own players sit)"),
    "takes": P.Param(4, 1, MAX_TAKES, 1, "int", "how many takes to make to choose from"),
    "seed": P.Param(1, 0, 999999, 1, "int", "the random seed: the same request and seed give the same takes"),
}
OTHER_FIELDS = {"role": "the part: " + ", ".join(("drums", "pulse") + PART_ROLES),
                "bars": 'where, as bars like "9-16" or "9-12, 17" (counted from 1)',
                "sections": 'where, as section names from the lead sheet, like ["chorus"] or ["verse 2"]',
                "style": "a few plain words (sparse, busy, behind the beat, with the kick, out of the way of the vocal)",
                "preset": "one of the tool's own presets (params shows them)",
                "settings": "any of the tool's own settings by name: {name: value} (params shows them)"}
FIELD_ALIASES = {"section": "sections", "bar": "bars", "take": "takes", "variants": "takes", "words": "style", "styles": "style",
                 "kick": "follow_kick", "vocal": "avoid_vocal", "complex": "complexity", "instrument": "role", "part": "role"}
# which of the tool's own settings each field of the request becomes (the first the tool has); the others are said to be unused
FIELD_TARGETS = {"density": ("density",), "complexity": ("complexity", "syncopation"),
                 "register": ("register", "octave"), "follow_kick": ("follow_kick", "kick_lock", "lock_to_kick"),
                 "avoid_vocal": ("avoid_vocal", "vocal_gaps", "avoid_vocals")}
FEEL_AMOUNT = {"tight": {"feel": 0.5, "jitter": 0.3}, "loose": {"feel": 1.3, "jitter": 1.0}}   # how much of the song's own habit and scatter
# "behind the beat" and "ahead of the beat" are not in the tools' settings: they are a small stated shift of the whole part,
# in milliseconds, on top of the song's own measured feel. It is a stated amount, never measured, and capped here.
FEEL_SHIFT_MS = {"behind": 12.0, "ahead": -8.0}
SHIFT_CAP_MS = 12.0
REGISTER_OCTAVES = {"low": -1, "mid": 0, "high": 1}
SYNONYMS = {"low": ("low", "bass", "deep", "lo"), "mid": ("mid", "middle", "medium", "normal", "default"),
            "high": ("high", "top", "bright", "hi")}
REGISTER_AT = {"low": 0.2, "mid": 0.5, "high": 0.8}              # where a numeric register setting goes inside its range
KICK_LOCK_AT = 0.9
# plain words that set a field the request left alone (the first match for a field wins)
STYLE_WORDS = [
    (r"\b(sparse|minimal|few notes|spacious|slow|breathing|laid[- ]back and quiet)\b", {"density": 0.25}),
    (r"\b(busy|driving|lots of notes|dense|full|active)\b", {"density": 0.8}),
    (r"\b(plain|simple|steady|basic|straightforward)\b", {"complexity": 0.2}),
    (r"\b(intricate|complex|syncopated|off[- ]?beat|fancy|elaborate)\b", {"complexity": 0.8}),
    (r"\b(low|deep|sub|bottom)\b", {"register": "low"}),
    (r"\b(high|bright|airy|top)\b", {"register": "high"}),
    (r"\b(behind the beat|laid[- ]back|lazy|dragging|late)\b", {"feel": "behind"}),
    (r"\b(ahead of the beat|on top of the beat|pushing|pushed|rushing|eager)\b", {"feel": "ahead"}),
    (r"\b(tight|locked in|precise)\b", {"feel": "tight"}),
    (r"\b(loose|relaxed|human|sloppy)\b", {"feel": "loose"}),
    (r"\b(with the kick|follow(?:s|ing)? the kick|locked to the kick|kick[- ]lock(?:ed)?|on the kick)\b", {"follow_kick": True}),
    (r"\b(out of the way of the (?:vocal|singer|voice)|avoid(?:s|ing)? the (?:vocal|singer|voice)|"
     r"leave room for the (?:vocal|singer|voice)|keeps? out of the (?:vocal|singer)'?s? way)\b", {"avoid_vocal": True}),
]


def _plain_error(e):
    """A CreateError's sentence with command-line flags turned into plain setting names (--follow-kick -> follow_kick)."""
    return re.sub(r"--([a-z][a-z-]*)", lambda m: m.group(1).replace("-", "_"), e.message)


# ---------------------------------------------------------------- reading what a person or a model wrote
def parse_bars(value, n_bars):
    """Bars as text ("9-16, 20"), a number or a list of numbers -> (sorted bars inside the song, [what was brought into the song]).
    ValueError with one sentence when nothing can be understood or no bar is in the song."""
    if isinstance(value, bool):
        raise ValueError("bars must be bar numbers like 9-16")
    if isinstance(value, (int, float)):
        items = [str(int(value))]
    elif isinstance(value, (list, tuple)):
        items = [str(x) for x in value]
    else:
        items = [x for x in re.split(r"[,;]+", re.sub(r"(?i)\bbars?\b", " ", str(value))) if x.strip()]
    got, said = set(), []
    for it in items:
        it = it.strip().replace("–", "-").replace("—", "-")
        it = re.sub(r"(?i)\s+(to|through|thru)\s+", "-", it)
        for tok in it.split():
            m = re.match(r"^(\d+)(?:\s*-\s*(\d+))?$", tok)
            if not m:
                raise ValueError(f"can't read the bars {tok!r} (write them like 9-16 or 9-12, 17)")
            a = int(m.group(1))
            b = int(m.group(2)) if m.group(2) else a
            if b < a:
                raise ValueError(f"the bars {tok!r} run backwards (write the first bar first, like 9-16)")
            if a > n_bars:
                raise ValueError(f"bar {a} is past the end: the song has {n_bars} bar{'s' if n_bars != 1 else ''}")
            lo, hi = max(a, 1), min(b, n_bars)
            if (lo, hi) != (a, b):
                said.append(f"bars {tok} were brought inside the song (it has bars 1 to {n_bars}): used {lo}-{hi}")
            got.update(range(lo, hi + 1))
    if not got:
        raise ValueError("no bars were given")
    return sorted(got), said


def _norm(text):
    """A name for comparing: lower case, one space between words, no leading 'the'."""
    t = re.sub(r"[\s_\-]+", " ", str(text).strip().lower()).strip()
    return t[4:] if t.startswith("the ") else t


def section_labels(sheet):
    """[(label, section)]: a section name that is used more than once gets its number (chorus 1, chorus 2)."""
    secs = sheet.get("sections") or []
    count, seen, out = {}, {}, []
    for s in secs:
        count[_norm(s.get("name") or s.get("id") or "")] = count.get(_norm(s.get("name") or s.get("id") or ""), 0) + 1
    for s in secs:
        base = _norm(s.get("name") or s.get("id") or "")
        seen[base] = seen.get(base, 0) + 1
        out.append((f"{base} {seen[base]}" if count[base] > 1 else base, s))
    return out


def resolve_sections(sheet, names):
    """(bars, [sentences], [errors]) for section names: "chorus" is every chorus, "chorus 2" the second one."""
    labels = section_labels(sheet)
    known = ", ".join(l for l, _ in labels) or "none"
    bars, said, errs = set(), [], []
    for raw in names:
        n = _norm(raw)
        if not n:
            continue
        hit = [s for l, s in labels if n == l or n == _norm(s.get("id", "")) or n == _norm(s.get("name", ""))]
        if not hit:
            m = re.match(r"^(.*?)\s*(\d+)$", n)
            if m:
                same = [s for _, s in labels if _norm(s.get("name", "")) == m.group(1)]
                if 1 <= int(m.group(2)) <= len(same):
                    hit = [same[int(m.group(2)) - 1]]
        if not hit:
            errs.append(f"the song has no section called {str(raw)!r} (its sections are: {known})")
            continue
        for s in hit:
            bars.update(range(int(s["bar0"]), int(s["bar1"]) + 1))
        if len(hit) > 1:
            said.append(f"{str(raw)!r} is in the song {len(hit)} times: bars " + " and ".join(f"{s['bar0']}-{s['bar1']}" for s in hit))
    return sorted(bars), said, errs


def ranges_text(bars):
    """[9, 10, 11, 14] -> '9-11, 14'."""
    bars = sorted(bars)
    out, i = [], 0
    while i < len(bars):
        j = i
        while j + 1 < len(bars) and bars[j + 1] == bars[j] + 1:
            j += 1
        out.append(str(bars[i]) if i == j else f"{bars[i]}-{bars[j]}")
        i = j + 1
    return ", ".join(out)


def read_request(value, allow_file=False):
    """A request (a dict, or JSON text) -> a dict. With allow_file (the command line only), '@FILE' or the name of a file is read.
    CreateError with one sentence when it is none of these."""
    if isinstance(value, dict):
        return dict(value)
    text = str(value if value is not None else "").strip()
    if not text:
        raise CreateError("the request is empty: say at least the role, like {\"role\": \"bass\"}")
    if allow_file and (text.startswith("@") or (not text.startswith("{") and Path(text).expanduser().is_file())):
        f = Path(text.lstrip("@")).expanduser()
        try:
            text = f.read_text(encoding="utf-8")
        except OSError as e:
            raise CreateError(f"can't read the request file '{f.name}': {e.strerror or e}")
    try:
        d = json.loads(text)
    except ValueError as e:
        raise CreateError(f"the request is not valid JSON ({e}); it looks like {{\"role\": \"bass\", \"density\": 0.3}}")
    if not isinstance(d, dict):
        raise CreateError("the request must be a JSON object like {\"role\": \"bass\", \"density\": 0.3}")
    return d


# ---------------------------------------------------------------- the check: everything wrong or changed, before anything is made
class Checked:
    """What a request means for one song: ok, errors (nothing will be made), repairs (what was changed to fit), the tool and
    its command-line settings. Built by check()."""

    def __init__(self):
        self.ok, self.errors, self.repairs, self.not_used, self.warnings = False, [], [], [], []
        self.role, self.tool, self.bars, self.where, self.draft = "", "", None, "the whole song", False
        self.request, self.values, self.argv, self.takes, self.seed = {}, None, [], 1, 1
        self.sources = {}             # setting -> where it came from ("the request", 'your words "slow"', ...)
        self.preset = ""
        self.shift_ms = 0.0           # a stated timing shift of the whole part (feel behind or ahead), in ms
        self.unsure_sheet = []        # readiness messages


def role_uses(mod, role, name):
    """(True, []) when the tool reads this setting for this role; (False, [roles that do]) when the tool says it ignores it. A tool
    without a per-role table (drums, pulse) reads all its settings."""
    table = getattr(mod, "USES", None)
    if not isinstance(table, dict) or role not in table:
        return True, []
    if name in table[role] or name in set(getattr(mod, "ALWAYS", ())):
        return True, []
    return False, [r for r, used in table.items() if name in used]


def sheet_problem(sheet):
    """One plain sentence when a lead sheet is damaged so that the tools could not read it (a bar without its chords, bars that are
    not bars), else None. A loaded sheet can still be missing what a hand edit removed."""
    if not isinstance(sheet, dict):
        return "the lead sheet is not a lead sheet (it should be a JSON object)"
    bars = sheet.get("bars")
    if not isinstance(bars, list) or not bars:
        return "the lead sheet has no bars"
    for i, b in enumerate(bars, 1):
        if not isinstance(b, dict):
            return f"the lead sheet looks damaged: bar {i} is not a bar"
        if not isinstance(b.get("chords"), list) or not all(isinstance(c, dict) for c in b["chords"]):
            return (f"the lead sheet looks damaged: bar {i} has no chords list (a bar with no chord holds an empty list). "
                    "Make the sheet again with hypnomix leadsheet, or restore it from a copy")
    for s in sheet.get("sections") or []:
        if not isinstance(s, dict) or not all(isinstance(s.get(k), (int, float)) and not isinstance(s.get(k), bool) for k in ("bar0", "bar1")):
            return "the lead sheet looks damaged: a section has no first and last bar"
    return None


def check(request, sheet, draft=False):
    """Validate a request against a lead sheet and the settings of the tool that will make the part. Never makes anything.
    The result's .ok says whether to go on; .errors say why not, .repairs what was changed to fit."""
    c = Checked()
    c.draft = bool(draft)
    try:
        req = read_request(request)
    except CreateError as e:
        c.errors.append(e.message)
        return c
    why_not = sheet_problem(sheet)
    if why_not:
        c.errors.append(why_not)
        return c
    n_bars = len(sheet["bars"])
    # -- the names
    fields = set(REQUEST) | set(OTHER_FIELDS)
    clean = {}
    for k, v in req.items():
        key = FIELD_ALIASES.get(str(k).strip().lower().replace("-", "_"), str(k).strip().lower().replace("-", "_"))
        if key not in fields:
            c.repairs.append(f"ignored {k!r}: it is not something a part request says (it can say: {', '.join(sorted(fields))})")
        elif key in clean and k != key:
            continue
        else:
            clean[key] = v
    # -- the role and its tool
    raw = str(clean.get("role") or "").strip().lower()
    if not raw:
        c.errors.append("the request needs a role: one of " + ", ".join(all_roles()))
        return c
    role = raw if raw in all_roles() else next((r for r in ROLE_WORDS.get(raw, ()) if r in all_roles()), raw)
    if role not in all_roles():
        c.errors.append(f"{clean.get('role')!r} is not a part this can make: the roles are " + ", ".join(all_roles()))
        return c
    c.role, c.tool = role, tool_of(role)
    if role != raw:
        c.repairs.append(f"{clean.get('role')!r} was taken as {role!r}")
    mod, why = _module(c.tool)
    if mod is None:
        c.errors.append(why)
        return c
    PARAMS, PRESETS = getattr(mod, "PARAMS", None), getattr(mod, "PRESETS", None) or {}
    if not PARAMS:
        c.errors.append(f"the {c.tool} tool does not list its settings, so a request cannot be checked against it")
        return c
    # -- where
    bars, errs = set(), []
    if clean.get("bars") not in (None, "", [], ()):
        try:
            b, said = parse_bars(clean["bars"], n_bars)
            bars.update(b)
            c.repairs += said
        except ValueError as e:
            errs.append(str(e))
    if clean.get("sections") not in (None, "", [], ()):
        names = clean["sections"] if isinstance(clean["sections"], (list, tuple)) else re.split(r"[,;]+", str(clean["sections"]))
        b, said, e2 = resolve_sections(sheet, [str(x) for x in names])
        bars.update(b)
        c.repairs += said
        errs += e2
    if errs:
        c.errors += errs
        return c
    if bars and len(bars) < n_bars:
        c.bars = sorted(bars)
        c.where = f"bar{'s' if len(bars) > 1 else ''} {ranges_text(c.bars)}"
        secs = sorted({_norm(s.get("name", "")) for _, s in section_labels(sheet)
                       if all(b in bars for b in range(int(s["bar0"]), int(s["bar1"]) + 1))})
        if secs and len(secs) <= 3:
            c.where += f" ({', '.join(secs)})"
    # -- the plain fields of the request (numbers, choices, yes/no)
    given = {k: clean[k] for k in REQUEST if clean.get(k) not in (None, "")}
    try:
        rv = P.from_dict(given, REQUEST)
    except CreateError as e:
        c.errors.append(_plain_error(e))
        return c
    c.repairs += [s for s in rv.clipped]
    asked = {k: rv[k] for k in given}
    # -- style words
    words = clean.get("style")
    words = " ".join(str(x) for x in words) if isinstance(words, (list, tuple)) else str(words or "")
    low = words.lower()
    preset = str(clean.get("preset") or "").strip()
    if low:
        hit, preset_words = False, set()
        for name in PRESETS:
            if not preset and re.search(r"\b" + re.escape(name) + r"\b", low):
                preset = name
                preset_words.add(name)
                hit = True
        for pat, setting in STYLE_WORDS:
            m = re.search(pat, low)
            if not m:
                continue
            hit = True
            if m.group(0) in preset_words:                 # the tool's own preset of that name takes the word
                continue
            for k, v in setting.items():
                if k not in asked:
                    asked[k] = v
                    c.sources[k] = f'your words "{m.group(0)}"'
        if not hit:
            c.repairs.append(f'the style words "{words.strip()}" matched no setting, so they changed nothing '
                             "(say it with density, register, complexity, feel or settings)")
    if preset and preset not in PRESETS:
        c.errors.append(f"{c.tool} has no preset called {preset!r}: " + (", ".join(PRESETS) or "it has none"))
        return c
    c.preset = preset
    # -- the tool's own settings, by name
    settings = clean.get("settings") or {}
    if isinstance(settings, str):
        try:
            settings = json.loads(settings)
        except ValueError:
            settings = None
    if not isinstance(settings, dict):
        c.errors.append('"settings" must be an object like {"fills": "none"}')
        return c
    use = {}
    for k, v in settings.items():
        key = str(k).strip().lower().replace("-", "_")
        if key in hidden(c.tool) and key in PARAMS:
            c.repairs.append(f"ignored setting {k!r}: " + (
                "the lead sheet already holds the song's own bars, tempo and form" if key in NOT_FOR_SHEET else
                "it only sets how much of a report is drawn" if key == "show" else
                "where the part plays is chosen with bars or sections" if key == "sections" else
                "the request cannot name a file or work without the lead sheet"))
        elif key not in PARAMS:
            c.repairs.append(f"ignored setting {k!r}: {c.tool} has no setting of that name (it has: "
                             + ", ".join(n for n in PARAMS if n not in hidden(c.tool)) + ")")
        else:
            used, who = role_uses(mod, c.role, key)
            if not used:
                c.not_used.append(f"setting {key}: {_not_read(c.role, who)}")
                continue
            use[key] = v
            c.sources[key] = "the request"
    # -- the request's fields become the tool's settings
    for field, value in asked.items():
        if field in ("takes", "seed"):
            continue
        if field == "feel" and value == "measured":
            continue
        if field == "follow_kick" and value and not (sheet.get("hits") or {}).get("kick"):
            c.not_used.append("follow_kick: the lead sheet has no kick hits to follow")
            continue
        if field == "avoid_vocal" and value and not ((sheet.get("vocal") or {}).get("phrases") or (sheet.get("vocal") or {}).get("known")):
            c.not_used.append("avoid_vocal: the lead sheet has not read where the vocal sings")
            continue
        if field == "feel" and value in FEEL_SHIFT_MS:
            c.shift_ms = max(-SHIFT_CAP_MS, min(SHIFT_CAP_MS, FEEL_SHIFT_MS[value]))
            c.sources["shift"] = c.sources.get("feel", f"feel {value}")
            continue
        if field == "feel":
            got = {n: x for n, x in FEEL_AMOUNT.get(value, {}).items() if n in PARAMS and PARAMS[n].kind in ("float", "int") and n not in use}
            if got:
                for n, x in got.items():
                    use[n] = x
                    c.sources[n] = f"feel {value}"
            else:
                c.not_used.append(f"feel {value}: {c.tool} has no setting for it: the part sits where your song's own measured feel puts it")
            continue
        target, conv, ignored = None, None, None
        for name in FIELD_TARGETS.get(field, ()):
            if name in PARAMS and name not in use:
                used, who = role_uses(mod, c.role, name)
                if not used:
                    ignored = ignored or who
                    continue
                conv = _convert(field, value, PARAMS[name], name)
                if conv is not None:
                    target = name
                    break
        if target is None:
            named = [n for n in FIELD_TARGETS.get(field, ()) if n in use]
            if named:
                c.repairs.append(f"{field} {_show(value)} was not used: settings already names {named[0]}")
            elif ignored is not None:
                c.not_used.append(f"{field} {_show(value)}: {_not_read(c.role, ignored)}")
            else:
                c.not_used.append(f"{field} {_show(value)}: {c.tool} has no setting for it"
                                  + (" (it takes its timing from the song's own measured feel)" if field == "feel" else ""))
            continue
        use[target] = conv
        how = c.sources.get(field, "the request")
        c.sources[target] = how if target == field else (f"{field} {_show(value)}" if how == "the request"
                                                         else f"{how}: {field} {_show(value)}")
    if c.role == "pulse" and "feed_notes" in PARAMS and "feed_notes" not in use:
        use["feed_notes"] = True                          # a part is notes: the pulse's pattern is written as MIDI as well
        c.sources["feed_notes"] = "a pulse part is made of the notes it triggers"
    # -- resolve against the tool's table: out-of-range values are clipped and said
    try:
        for k, v in use.items():
            P.from_dict({k: v}, {k: PARAMS[k]})
        c.values = P.from_dict(use, PARAMS, PRESETS, preset or None)
    except CreateError as e:
        c.errors.append(_plain_error(e))
        return c
    c.repairs += c.values.clipped
    # -- the song must be ready
    try:
        ok, msgs = S.readiness(sheet, need_chords=c.role not in ("drums", "pulse"))
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        c.errors.append(f"the lead sheet looks damaged ({type(e).__name__}: {e}). Make it again with hypnomix leadsheet, or restore it from a copy")
        return c
    c.unsure_sheet = msgs
    if not ok and not c.draft:
        low_msgs = [m for m in msgs if "no chord" in m or "sure" in m or "approved" in m] or msgs
        c.errors.append("the lead sheet is not ready: " + "; ".join(low_msgs[:2])
                        + ". Ask the person to open it (hypnomix leadsheet), correct the chords and approve it")
        return c
    if not sheet.get("approved"):
        c.warnings.append("the lead sheet is not approved: the part follows what was heard, which may be wrong")
    c.warnings += [m for m in msgs if "no chord" in m]
    # -- how many, which seed
    c.takes = int(rv["takes"]) if "takes" in given else int(REQUEST["takes"].default)
    c.seed = int(rv["seed"]) if "seed" in given else 1
    c.request = {"role": c.role, "bars": ranges_text(c.bars) if c.bars else "", "takes": c.takes, "seed": c.seed,
                 **{k: asked[k] for k in asked if k not in ("takes", "seed")}, "style": words.strip(), "preset": c.preset,
                 "settings": {k: v for k, v in c.values.items() if k in c.values.given},
                 **({"timing_shift_ms": c.shift_ms} if c.shift_ms else {})}
    c.argv = tool_args(mod, c.tool, c.role, c.values, c.preset)
    c.ok = True
    return c


def _not_read(role, who):
    """Why a setting changes nothing for a role of the part tool: the tool's own table says the role ignores it."""
    return (f"the {role} part does not read it" + (f" (the tool reads it for {', '.join(who)})" if who else "")
            + ", so it changes nothing")


def _show(v):
    return ("yes" if v else "no") if isinstance(v, bool) else (f"{v:g}" if isinstance(v, float) else str(v))


def _convert(field, value, p, name=""):
    """A field's value as a setting of one tool's Param, or None when that Param cannot take it."""
    if p.kind == "bool":
        return bool(value) if isinstance(value, bool) else None
    if p.kind == "choice" and isinstance(value, str):
        if value in (p.choices or ()):
            return value
        for word in SYNONYMS.get(value, ()):
            if word in (p.choices or ()):
                return word
        return None
    if p.kind in ("float", "int"):
        lo, hi = p.min, p.max
        if isinstance(value, bool):                     # yes/no for a setting that is a share or a strength
            if lo is None or hi is None:
                return None
            if field == "follow_kick":
                return float(min(max(KICK_LOCK_AT, lo), hi)) if value else float(lo)
            if field == "avoid_vocal":
                return float(hi) if value else float(lo)
            return None
        if isinstance(value, str):                      # low, mid or high
            if name == "octave" and p.kind == "int" and value in REGISTER_OCTAVES:
                return REGISTER_OCTAVES[value]
            if value not in REGISTER_AT or lo is None or hi is None:
                return None
            x = lo + (hi - lo) * REGISTER_AT[value]
            return int(round(x)) if p.kind == "int" else float(x)
        return float(value)
    return None


def tool_args(mod, tool, role, values, preset=""):
    """The command-line options for one run of a tool (everything after the command name, before the common options)."""
    PARAMS = mod.PARAMS
    args = []
    if tool == "part":
        args += [f"--role={role}"] if "role" in PARAMS else [role]
    if preset:
        args.append(f"--preset={preset}")
    for k in PARAMS:
        if k not in values.given:
            continue
        v, flag = values[k], P.option_name(k)
        if PARAMS[k].kind == "bool":
            args.append(flag if v else "--no-" + flag[2:])
        else:
            args.append(f"{flag}={_num(v)}")
    return args


def _num(v):
    return repr(float(v)) if isinstance(v, float) else str(v)


# ---------------------------------------------------------------- the lead sheet on one small page
def _compress(cells, max_period=8):
    """Bars of chords as cells (one text per bar) -> [(first bar, last bar, [cells of one pass], passes)]: a run of the same bar
    is one entry, and a few bars that repeat are one entry with how many times."""
    out, i, n = [], 0, len(cells)
    while i < n:
        best, cover = (1, 1), 1
        for p in range(1, min(max_period, n - i) + 1):
            reps = 1
            while i + (reps + 1) * p <= n and cells[i + reps * p:i + (reps + 1) * p] == cells[i:i + p]:
                reps += 1
            if reps >= 2 and reps * p > cover:
                best, cover = (p, reps), reps * p
        p, reps = best
        out.append((i + 1, i + p * reps, cells[i:i + p], reps))
        i += p * reps
    return out


def _chord_cells(sheet):
    cells = []
    for b in sheet["bars"]:
        labs = []
        for c in b.get("chords") or []:
            lab = c.get("label") or "?"
            if c.get("root_pc") is not None and c.get("conf", 1.0) < S.LOW_CONF:
                lab += "?"
            if not labs or labs[-1] != lab:
                labs.append(lab)
        cells.append(" ".join(labs) if labs else "-")
    return cells


def chords_text(cells, first_bar=1):
    parts = []
    for a, b, block, reps in _compress(cells):
        a, b = a + first_bar - 1, b + first_bar - 1
        body = " | ".join(block)
        if reps > 1 and len(block) > 1:
            parts.append(f"{a}-{b} [{body}] x{reps}")
        elif reps > 1:
            parts.append(f"{a}-{b} {body}")
        else:
            parts.append(f"{a} {body}" if a == b else f"{a}-{b} {body}")
    return "; ".join(parts)


def _clean(text, n=60):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f]", " ", str(text))).strip()[:n]


def _tempo_text(sheet):
    bs = sheet["bars"]
    bpms = [b["beats"] * 60.0 / (b["t1"] - b["t0"]) for b in bs if b.get("t1", 0) > b.get("t0", 0) and b.get("beats")]
    if not bpms:
        t = sheet.get("time") or {}
        return f"{t.get('bpm', '?'):g} BPM" if isinstance(t.get("bpm"), (int, float)) else "tempo unknown"
    lo, hi = min(bpms), max(bpms)
    return f"{lo:.0f} BPM" if hi - lo < 0.02 * hi else f"{lo:.0f}-{hi:.0f} BPM (the tempo moves)"


def _feel_text(sheet):
    fe = sheet.get("feel") or {}
    roles = {r: v for r, v in (fe.get("roles") or {}).items() if (v or {}).get("n", 0) > 0}
    if not roles or fe.get("source_quality") == "default":
        return "feel: not measured (small stated defaults: on the grid, a few ms of looseness)"
    order = ["kick", "snare", "hat", "bass", "keys", "pad", "lead", "voice", "other"]
    bits = []
    for r in sorted(roles, key=lambda x: order.index(x) if x in order else 99):
        v = roles[r]
        offs = [x for x in (v.get("slot_offset_ms") or []) if isinstance(x, (int, float))]
        mean = sum(offs) / len(offs) if offs else 0.0
        bits.append(f"{r} {mean:+.0f}ms loose {float(v.get('jitter_ms', 0)):.0f}")
    sw = max([float(v.get("swing", 0.5)) for v in roles.values()] + [0.5])
    return f"feel measured ({'swing %.2f' % sw if sw > 0.505 else 'straight'}; + is late, loose is ms of scatter): " + ", ".join(bits)


def _vocal_text(sheet):
    v = sheet.get("vocal") or {}
    ph = v.get("phrases") or []
    if not v.get("known") and not ph:
        return "vocal: not read (the song's sung bars are unknown)"
    g = S.grid(sheet)
    sung = sorted({b for p in ph for b in g.bars_of(p["beat0"], max(p["beat1"] - 1e-6, p["beat0"]))})
    if not sung:
        return "vocal: none sung"
    still = [b for b in range(1, len(sheet["bars"]) + 1) if b not in set(sung)]
    a, z = ranges_text(sung), ranges_text(still)
    if not still:
        return "vocal sings in every bar (it rests only in the gaps between phrases)"
    if len(a) <= max(len(z), 120):                      # say the shorter of the two lists (none is cut off), the sung one when short
        return f"vocal sings in bars {a}; it rests in the others and in the gaps between phrases"
    return f"vocal rests in bars {z} and sings in all the others (it also rests in the gaps between phrases)"


def summarise(sheet):
    """The song on one small page of text, for a model that must ask for a part: bars, tempo, key, sections with their energy,
    the chords bar by bar (run-length, repeats written once), the feel in one line, the drum hits counted, and where the vocal sings.
    No per-note data. About 1,000 tokens for a 4-minute song."""
    why_not = sheet_problem(sheet)
    if why_not:
        raise CreateError(why_not)
    bs = sheet["bars"]
    n = len(bs)
    m = sheet.get("meter") or [4, 4]
    lines = [f"{_clean(sheet.get('name') or 'untitled')}: {n} bars of {m[0]}/{m[1]}, {_tempo_text(sheet)}; "
             f"{'sheet approved' if sheet.get('approved') else 'sheet is a DRAFT, not approved'}"]
    keys, i = [], 0
    names = [(b.get("key") or {}).get("name") or "?" for b in bs]
    while i < n:
        j = i
        while j + 1 < n and names[j + 1] == names[i]:
            j += 1
        keys.append(f"{_clean(names[i], 20)} {i + 1}-{j + 1}" if (i, j) != (0, n - 1) else _clean(names[i], 20))
        i = j + 1
    lines.append("key: " + ", ".join(keys[:8]) + (" ..." if len(keys) > 8 else ""))
    secs = section_labels(sheet)
    if secs:
        lines.append("sections (bars, energy 0-1): " + " | ".join(
            f"{_clean(l, 24)} {s['bar0']}-{s['bar1']} {float(s.get('energy', 0.5)):.2g}".replace(" 0.", " .") for l, s in secs[:24]))
    lines.append("chords (bar numbers; | between bars; ? = not sure; - = none): " + chords_text(_chord_cells(sheet)))
    lines.append(_feel_text(sheet))
    h = sheet.get("hits") or {}
    counts = {r: len(v) for r, v in h.items() if v}
    lines.append("drum hits read: " + (", ".join(f"{r} {k}" for r, k in counts.items()) if counts else "none (nothing to follow)"))
    lines.append(_vocal_text(sheet))
    ex = [r for r in (sheet.get("existing_roles") or {})]
    if ex:
        lines.append("already in the song: " + ", ".join(_clean(r, 20) for r in ex[:10]))
    q = sheet.get("questions") or []
    if q and not sheet.get("approved"):
        lines.append(f"{len(q)} open question{'s' if len(q) != 1 else ''} on the sheet")
    avail = [r for r in all_roles() if _module(tool_of(r))[0] is not None]
    lines.append("parts that can be made: " + ", ".join(avail))
    return "\n".join(lines)


def approx_tokens(text):
    return int(math.ceil(len(text) / CHARS_PER_TOKEN))


def describe_params(role):
    """The settings the tool for a role understands, one line each (name, kind and range, default, what it does), plus its presets."""
    role = ROLE_WORDS.get(str(role).strip().lower(), str(role).strip().lower())
    if role not in all_roles():
        raise CreateError(f"{role!r} is not a part this can make: the roles are " + ", ".join(all_roles()))
    tool = tool_of(role)
    mod, why = _module(tool)
    if mod is None:
        raise CreateError(why)
    lines = [f"{role}: made by the {tool} tool; these are its settings (put them under \"settings\")"]
    for k, p in mod.PARAMS.items():
        if k in hidden(tool) or (k == "role" and tool == "part"):
            continue
        if p.kind in ("float", "int"):
            kind = f"{p.kind} {_show(p.min)}..{_show(p.max)}{(' ' + p.unit) if p.unit else ''}"
        elif p.kind == "choice":
            kind = "one of " + "/".join(str(c) for c in p.choices)
        else:
            kind = p.kind
        lines.append(f"  {k} ({kind}; default {_show(p.default) if p.default != '' else 'none'}): {p.help[:110]}")
    pre = getattr(mod, "PRESETS", None) or {}
    if pre:
        lines.append("presets (\"preset\"): " + "; ".join(f"{k} ({v.get('_desc', '')[:60]})" for k, v in pre.items()))
    return "\n".join(lines)


# ---------------------------------------------------------------- the plan: what the person reads before anything is made
def plan_text(chk, sheet, out=None):
    """A short plain plan. For a request that cannot be made, what is wrong."""
    if not chk.ok:
        return "Nothing can be made from this request yet:\n" + "\n".join(f"  - {e}" for e in chk.errors) + (
            ("\nChanged to fit so far:\n" + "\n".join(f"  - {r}" for r in chk.repairs)) if chk.repairs else "")
    nb = len(sheet["bars"])
    span = chk.bars or list(range(1, nb + 1))
    lines = [f"Make {chk.takes} take{'s' if chk.takes != 1 else ''} of a {chk.role} part for {chk.where}"
             + (f" ({nb} bars)" if not chk.bars else "") + f", seed {chk.seed}."]
    if chk.role == "drums":
        lines.append("It follows the song's sections, their energy and the way its own players sit on the beat.")
    elif chk.role == "pulse":
        trig = str(chk.values["trigger"]) if "trigger" in chk.values else "drum"
        lines.append(f"It follows the song's own {trig} hits, as read from your recording into the lead sheet.")
    else:
        cells = _chord_cells(sheet)[span[0] - 1:span[-1]]
        txt = chords_text(cells, span[0])
        lines.append("It follows the song's chords in those bars: " + (txt if len(txt) < 200 else txt[:200].rsplit(";", 1)[0] + "; ..."))
    sets = []
    if chk.preset:
        sets.append(f"preset {chk.preset}")
    for k in chk.values.given:
        src = chk.sources.get(k, "the request")
        sets.append(f"{k} {_show(chk.values[k])}" + ("" if src == "the request" else f" ({src})"))
    if chk.shift_ms:
        sets.append(f"timing {abs(chk.shift_ms):g} ms {'later' if chk.shift_ms > 0 else 'earlier'} ({chk.sources.get('shift', 'feel')}: "
                    "a stated amount, not measured, added to the song's own feel)")
    lines.append("Settings: " + (", ".join(sets) if sets else "the tool's own defaults"))
    if chk.repairs:
        lines.append("Changed to fit:")
        lines += [f"  - {r}" for r in chk.repairs]
    if chk.not_used:
        lines.append("Not used:")
        lines += [f"  - {r}" for r in chk.not_used]
    for w in chk.warnings:
        lines.append(f"Note: {w}")
    lines.append(f"How: the rules in hypnomix {chk.tool} write every note. The request only chooses and tunes them; no model writes notes. "
                 "The same request and seed give the same takes.")
    wait = seconds_estimate(chk, nb)
    if wait:
        lines.append(f"Time: this takes about {wait} seconds: the {chk.tool} tool works through the whole song"
                     + (f" and then the part is cut to {chk.where}" if chk.bars else "") + ".")
    if out:
        lines.append(f"Writes only new files, never over one: take-N.mid (editable) and take-N-sketch.wav (a plain sketch to hear) "
                     f"in a new askpart-N folder inside {out}.")
    else:
        lines.append("Report only: nothing is written until a folder is chosen.")
    return "\n".join(lines)


SECONDS_PER_BAR_TAKE = {"drums": 0.12, "pulse": 0.1}          # measured on a laptop: drums 32 bars x 4 takes about 8-16 s, pulse about 14 s


def seconds_estimate(chk, n_bars):
    """About how many seconds a make takes for a tool whose time grows with the whole song, however few bars were chosen (drums and
    pulse), else 0 (also 0 when it would be quick). A rough, cautious figure."""
    rate = SECONDS_PER_BAR_TAKE.get(chk.tool)
    if not chk.ok or not rate:
        return 0
    est = 1.5 + rate * n_bars * chk.takes
    return int(round(est / 5.0) * 5) if est >= 10 else 0


def plan(request, sheet, draft=False, out=None):
    """The plan text for a request (see plan_text); the same words whether or not the request can be made."""
    return plan_text(check(request, sheet, draft), sheet, out)


# ---------------------------------------------------------------- making it
def _root():
    return Path(__file__).resolve().parents[2]


def _env():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(_root()) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def execute(argv, stop=None, timeout=EXEC_TIMEOUT):
    """Run one command line; (exit code, stdout, stderr). Polls `stop()` so a Stop in the app ends it."""
    p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_env(), cwd=str(_root()), encoding="utf-8")
    t0 = time.time()
    while True:
        try:
            out, err = p.communicate(timeout=0.3)
            return p.returncode, out, err
        except subprocess.TimeoutExpired:
            if stop and stop():
                p.kill()
                p.communicate()
                raise CreateError("stopped before the takes were finished: nothing was written")
            if time.time() - t0 > timeout:
                p.kill()
                p.communicate()
                raise CreateError(f"the tool took longer than {timeout} seconds and was stopped")


def _last_sentence(*texts):
    for t in texts:
        lines = [l.strip() for l in (t or "").strip().splitlines() if l.strip()]
        if lines:
            return lines[-1][:300]
    return "it gave no reason"


def keep_bars(parts, bars, grid, edge=EDGE_BEATS):
    """Parts cut to the chosen bars (a sorted list), as new Part objects. A note belongs to the bar of its nearest grid slot, so a
    downbeat played a hair early stays in its bar; a note held past the last chosen bar of a block is cut at the block's end."""
    from hypnomix.create.notes import Part
    blocks, i = [], 0
    while i < len(bars):
        j = i
        while j + 1 < len(bars) and bars[j + 1] == bars[j] + 1:
            j += 1
        blocks.append((grid.start(bars[i]), grid.start(bars[j]) + grid.length(bars[j])))
        i = j + 1
    out = []
    for p in parts:
        kept = []
        for n in p.notes:
            at = n.start_beat + edge
            for a, b in blocks:
                if a - 1e-9 <= at < b - 1e-9:
                    kept.append(n.copy(length_beat=max(min(n.length_beat, b - n.start_beat), 1e-3)) if n.end > b + 1e-9 else n)
                    break
        out.append(Part(p.name, p.role, kept, dict(p.meta)))
    return out


def tool_bars(chk):
    """['--bars', '9-16'] for a tool that can write only the chosen bars (so a short stretch of a long song costs little), else [].
    The notes are cut to the bars afterwards as well, so a tool that writes a little more cannot leak notes outside them."""
    if not chk.bars or chk.tool not in ("part", "pulse"):
        return []
    mod, _ = _module(chk.tool)
    if "bars" not in (getattr(mod, "PARAMS", None) or {}) or "bars" in chk.values.given:
        return []
    return ["--bars", ranges_text(chk.bars).replace(" ", "")]


def shift_parts(parts, tm, ms):
    """New parts with every note moved by ms milliseconds (later when positive), on the song's own clock, never before the first beat.
    The shift is one stated amount for the whole part: no scatter is added, nothing is measured."""
    from hypnomix.create.notes import Part
    out = []
    for p in parts:
        ns = [n.copy(start_beat=max(0.0, n.start_beat + float(tm.ms_to_beats(ms, n.start_beat)))) for n in p.notes]
        out.append(Part(p.name, p.role, ns, dict(p.meta)))
    return out


def sketch(parts, tm, sec0, sec1, sr=SKETCH_SR, ceiling_db=-1.0):
    """A plain synthesised sketch of the parts from second sec0 to second sec1 of the song (exactly that long), true peak at or under
    the ceiling by one gain (nothing limited). Only the chosen stretch is measured and kept, so a short stretch of a long song is cheap."""
    from hypnomix.create import audio, synth
    i0 = int(round(sec0 * sr))
    n = max(1, int(round(sec1 * sr)) - i0)
    mix = np.zeros((n, 2), np.float32)
    for p in parts:
        g = synth.ROLE_GAIN.get(synth.timbre_of(p), 0.6)
        y = synth.render_part(p, tm, sr, g, sec1, guard=False)[i0:i0 + n]
        mix[:len(y)] += y
    for _ in range(3):
        tp = audio.true_peak_db(mix, sr) if float(np.max(np.abs(mix))) > 0 else -120.0
        if tp <= ceiling_db:
            break
        mix *= np.float32(10 ** ((ceiling_db - tp - 0.02) / 20.0))
    return mix


def _counts(parts):
    from hypnomix.create.notes import DRUM_NAMES, pitch_name
    c = {}
    for p in parts:
        for n in p.notes:
            k = DRUM_NAMES.get(n.pitch, str(n.pitch)) if p.is_drum else pitch_name(n.pitch)
            c[k] = c.get(k, 0) + 1
    return c


def run(request, sheet, out=None, draft=False, sheet_path=None, assisted=False, stop=None, runner=None, now=None, preview_bars=4,
        keep_float=False):
    """Make the part a request asks for, with the rule-based tool for its role. Returns a dict:
        ok, folder (the new askpart-N folder, or None when nothing is written), report_only, role, tool, bars, plan, repairs,
        not_used, warnings, report (the full text report), takes: [{take, notes, counts, files, preview, bars}], hear (a command line)
    `out` is a folder to write NEW files into (None: report only; nothing that stays is written). A request that cannot be made
    raises CreateError with one plain sentence. `assisted` records in request.json that an assistant wrote the request.
    `runner(argv, stop, timeout) -> (code, stdout, stderr)` is how a tool is started (tests replace it)."""
    from hypnomix.create import smf
    chk = check(request, sheet, draft)
    if not chk.ok:
        raise CreateError("; ".join(chk.errors))
    buf = io.StringIO()
    rn = O.Run("askpart", chk.values, out, chk.seed, chk.takes, (), False, sheet_path, draft, now, buf, keep_float=keep_float)
    rn.use_sheet(sheet)
    tm, grid = rn.timemap(), S.grid(sheet)
    meter = tuple(sheet.get("meter") or (4, 4))
    scratch = Path(tempfile.mkdtemp(prefix="hypnomix-askpart-"))
    try:
        sp = scratch / "sheet.json"
        S.save(sp, sheet)
        argv = [sys.executable, "-m", "hypnomix.cli", chk.tool, *chk.argv, *tool_bars(chk), "--sheet", str(sp), "--seed", str(chk.seed),
                "--takes", str(chk.takes), "--out", str(scratch / "gen"), "--json"]
        if chk.draft:
            argv.append("--draft")
        code, so, se = (runner or execute)(argv, stop, EXEC_TIMEOUT)
        if code != 0:
            raise CreateError(f"hypnomix {chk.tool} could not make it: {_last_sentence(se, so)}")
        runs = sorted(d for d in (scratch / "gen").glob(f"{chk.tool}-*") if (d / "manifest.json").is_file()) \
            if (scratch / "gen").is_dir() else []
        if not runs:
            raise CreateError(f"hypnomix {chk.tool} made no takes: {_last_sentence(se, so)}")
        man = O.load_manifest(runs[-1]) or {}
        for w in man.get("warnings", []):
            rn.warn(f"{chk.tool}: {w}")
        made = []
        for t in man.get("takes", []):
            parts = []
            for f in t.get("files", []):
                if f.get("kind") == "mid":
                    parts += smf.read_smf(runs[-1] / f["name"])[0]
            made.append((int(t["n"]), parts))
        if not made:
            raise CreateError(f"hypnomix {chk.tool} made no takes")
        takes_out = []
        rn.title(f"{chk.role} for {chk.where}")
        rn.say(f"Plan: {plan_text(chk, sheet, str(out) if out else None)}")
        for n, parts in made:
            kept = keep_bars(parts, chk.bars, grid) if chk.bars else parts
            if chk.shift_ms:
                kept = shift_parts(kept, tm, chk.shift_ms)
            count = sum(len(p.notes) for p in kept)
            if not count:
                rn.warn(f"take {n} has no notes in {chk.where}")
            lo, hi = (chk.bars[0], chk.bars[-1]) if chk.bars else (1, grid.n)
            pv = O.preview(kept, grid, lo, hi, max_bars=preview_bars, sheet=sheet) if count else "(no notes)"
            rn.say("")
            rn.say(f"Take {n}: {count} notes in {chk.where}")
            rn.say(pv)
            mid = rn.write_mid(f"take-{n}.mid", kept, tm, take=n, meter=meter, markers=[(float(grid.end), "end of the song")], notes=count)
            sec0, sec1 = float(tm.sec(grid.start(lo))), float(tm.sec(grid.start(hi) + grid.length(hi)))
            if count and rn.writing:                       # from the first chosen bar to the end of the last one: exact length
                y = sketch(kept, tm, sec0, sec1)
            else:
                y = np.zeros(1, np.float32)
            if count:
                rn.write_wav(f"take-{n}-sketch.wav", y, SKETCH_SR, take=n, seconds=round(sec1 - sec0, 3), bars=f"{lo}-{hi}")
            files = [f"take-{n}.mid"] + ([f"take-{n}-sketch.wav"] if count else [])
            takes_out.append({"take": n, "notes": count, "counts": _counts(kept), "files": files, "preview": pv, "written": mid is not None})
        who = ("an assistant (a language model you chose) wrote this request from your words; it only chose and tuned the settings, "
               "every note was made by the rules" if assisted else "the request was typed by a person; every note was made by the rules")
        rn.write_json("request.json", {"request": chk.request, "role": chk.role, "tool": f"hypnomix {chk.tool}", "tool_arguments": chk.argv,
                                       "bars": chk.bars, "timing_shift_ms": chk.shift_ms, "changed_to_fit": chk.repairs, "not_used": chk.not_used,
                                       "plan": plan_text(chk, sheet, "the folder that was chosen"), "written_by": who, "assistant_involved": bool(assisted)})
        rn.say("")
        rn.say("Sketches are plain synthesised sounds made by hypnomix, only to hear the notes; put the MIDI on a real instrument.")
        rn.say("Checked by measurement (notes inside the chosen bars, number of takes, same seed same file); nothing here was judged by ear.")
        extra = {"role": chk.role, "tool": chk.tool, "bars": chk.bars, "where": chk.where, "request": chk.request,
                 "assistant_involved": bool(assisted), "takes_made": [{k: v for k, v in t.items() if k != "preview"} for t in takes_out]}
        rn.finish(extra)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    folder = rn.folder() if rn.writing else None
    hear = None
    if folder is not None:
        hear = f"hypnomix hear --from {folder} --sheet {sheet_path or 'sheet.json'} [--song MIX.wav, when the sheet does not name the mix]"
    return {"ok": True, "folder": str(folder) if folder else None, "report_only": not rn.writing, "role": chk.role, "tool": chk.tool,
            "bars": chk.bars, "where": chk.where, "plan": plan_text(chk, sheet, str(out) if out else None), "repairs": list(chk.repairs),
            "not_used": list(chk.not_used), "warnings": list(rn.warnings), "report": buf.getvalue(), "takes": takes_out, "hear": hear,
            "seed": chk.seed}


def result_text(res, max_chars=3500):
    """What the model is told after a make: the takes, short. Previews are cut so that a long part costs few tokens."""
    head = (f"Made {len(res['takes'])} take{'s' if len(res['takes']) != 1 else ''} of {res['role']} for {res['where']}, "
            f"seed {res['seed']}: new files in {res['folder']} (nothing existing was changed)." if res["folder"] else
            f"Preview only: {len(res['takes'])} take{'s' if len(res['takes']) != 1 else ''} of {res['role']} for {res['where']}, "
            "seed %d. Nothing was written: give a folder to write the takes." % res["seed"])
    lines = [head]
    if res["repairs"]:
        lines.append("Changed to fit: " + "; ".join(res["repairs"]))
    if res["not_used"]:
        lines.append("Not used: " + "; ".join(res["not_used"]))
    room = max(300, (max_chars - sum(len(l) for l in lines)) // max(1, len(res["takes"])))
    for t in res["takes"]:
        pv = t["preview"]
        pv = pv if len(pv) <= room else pv[:room].rsplit("\n", 1)[0] + "\n  ..."
        lines.append(f"Take {t['take']}: {t['notes']} notes" + (f" ({', '.join(f'{k} {v}' for k, v in list(t['counts'].items())[:6])})" if t["counts"] else "")
                     + (f"; files {', '.join(t['files'])}" if res["folder"] else ""))
        lines.append(pv)
    for w in res["warnings"]:
        lines.append(f"Note: {w}")
    if res["hear"]:
        lines.append(f"To audition against the song: {res['hear']}")
    lines.append("Checked by measurement only (notes inside the chosen bars); nothing was judged by ear. Say so: the person must listen "
                 "and choose a take.")
    return "\n".join(lines)


# ---------------------------------------------------------------- the command
def main(argv=None):
    ap = O.parser("askpart", __doc__, takes=4)
    ap.prog = "python -m hypnomix.create.askpart"                # a module, not a `hypnomix` command (see the docstring)
    ap.add_argument("--summary", action="store_true", help="print the lead-sheet summary and stop")
    ap.add_argument("--params", metavar="ROLE", default=None, help="print the settings of the tool that makes this role, and stop")
    ap.add_argument("--request", metavar="TEXT", default=None, help="the part request as JSON text, or @FILE")
    a = ap.parse_args(argv)
    if a.lock:
        raise CreateError("askpart does not keep bars of an earlier take: use the part's own command (hypnomix drums, part) with --lock")
    if a.params:
        print(describe_params(a.params))
        return 0
    if not a.sheet:
        raise CreateError("this command needs the song's lead sheet: give --sheet PATH (make one with hypnomix leadsheet)")
    sheet = S.load(a.sheet)
    if a.summary:
        text = summarise(sheet)
        if a.json:
            print(json.dumps({"summary": text, "approx_tokens": approx_tokens(text)}, indent=1))
        else:
            print(text)
        return 0
    if a.request is None:
        raise CreateError("give --request (the part you want, as JSON), or --summary to see the song first")
    req = read_request(a.request, allow_file=True)
    req.setdefault("takes", a.takes)
    req.setdefault("seed", a.seed)
    chk = check(req, sheet, a.draft)
    if not chk.ok:
        raise CreateError("; ".join(chk.errors))
    res = run(req, sheet, a.out, a.draft, a.sheet, False, keep_float=a.float)
    if a.json:
        print(json.dumps({k: v for k, v in res.items() if k != "report"}, indent=1, default=str))
    else:
        print(res["report"], end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
