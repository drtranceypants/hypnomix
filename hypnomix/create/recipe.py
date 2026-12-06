"""hypnomix recipe: ready-made starting points for whole sounds, each a short chain of Workshop tools with chosen settings.

    hypnomix recipe list                                           what there is, one line each (add --json for a machine-readable list)
    hypnomix recipe check                                          every recipe's settings against its tools' own tables (exit 1 on a problem)
    hypnomix recipe carrier-choir                                  the steps of one recipe and every setting, no song needed
    hypnomix recipe carrier-choir vocal.wav --sheet sheet.json     the PLAN for this file: which tools, which settings, what it
                                                                   would write, about how long it takes. Writes nothing.
    hypnomix recipe carrier-choir vocal.wav --sheet sheet.json --out takes
                                                                   run the chain and write every step's own output, then the result
    hypnomix recipe carrier-choir vocal.wav --sheet sheet.json --set choir.voices=7 --set hall.decay=5 --out takes

WHAT A RECIPE IS. A sound is rarely one tool: a choir that follows the chords is a stack of voices and a long hall; a drone that
only speaks with the kick is a generated tone gated by the kick hits, and a reverb. A recipe is that chain written down as data (the file
data/recipes.json beside this module): an ordered list of steps, each one a Workshop tool with a starting point and a few numbers,
with a plain sentence about what the step does. There is no audio in a recipe and no single right answer in it: it is a place to
start, and every number can be changed.

THE RECIPES (hypnomix recipe list says more about each, and what to give it):
  carrier-choir       a choir that follows the chords, from one voice          wall-of-doubles    a wall of close doubles of one voice
  chopped-hook        a chopped vocal hook in key with a dotted echo           worn-loop          a loop played back from worn tape
  kick-drone          a low drone that only speaks with the kick               dark-pad           a dark ensemble pad from any held sound
  glitch-percussion   glitch percussion from the song's own drums              swell-into-chorus  a frozen swell that builds into each chorus
  ghost-voice         a pitched-up ghost voice playing a hook                  keys-bed           a worn piano-like bed from any chords
  stutter-intro       a stuttering intro from the first bar                    five-step-loop     a loop of five steps against the bar
  seven-step-loop     a loop of seven steps against the bar                    tape-stop-fills    fills that wind down or drop to half speed
  last-word-echo      an echo of only the last word of each phrase             slow-bloom         a slow bloom of one chord into a long hall

CHANGING A RECIPE.
  --set STEP.SETTING=VALUE   change one setting of one step (repeat it). STEP is the step's name in the plan (choir, hall ...) or its tool
                             when only one step uses that tool. SETTING is any option of that tool (voices, decay ...), or `preset` to
                             choose another starting point of the tool. A value out of range is clipped and said, never ignored. A setting that is
                             text (a note value like 1/8d, a note name, bars) is read by the tool's own reader when the plan is made, so a value the run
                             would refuse is refused by the plan. The two loop recipes refuse a cycle under two steps (it would turn the loop off).
  --bars A-B                 for the recipes that can work on part of the song (the plan says which): the bars to work on. The result
                             keeps the song's clock: when A is past bar 1 a `place` step puts silence in front, so the result lines up
                             with the song and a later step keyed to the sheet (an echo after the vocal's phrases) lands where it should.
  --fit chain|source         chain (the default): the result is as long as the chain made it, reverb and echo tails included. source: cut
                             at the length of the input (or the song) with a short fade, so it ends where the song ends.
  --takes N                  N versions of the whole chain. Take 1 uses --seed itself; take N uses a seed made from --seed and N.
  --seed N, --out DIR, --json, --sheet PATH, --draft      as on every Workshop command. --lock is not used: it keeps bars of an earlier MIDI
                             take, and a recipe makes audio (run the tool steps by hand to lock bars).

WHAT IT READS. INPUT, an audio file of the kind the plan names (a solo vocal, a drum stem, a held instrument, a mix; some recipes need
none), and --sheet, the song's lead sheet: the tools read the bar lines, tempo map, key, chords, drum hits and vocal gaps from it. The
INPUT must start where the song starts, as every Workshop tool needs.

WHAT IT WRITES (only with --out DIR, as NEW files, in DIR/recipe-N/): for every take, one folder per step (take1-step1-choir/ ...)
holding exactly what that tool wrote (its own report folder, its audio, its MIDI, a .prov.json beside each file), so any step's output can be kept
or used as the start of something else; a text report of each step (what each tool says about its own step, like a clip with no
steady pitch, is said again in the recipe's own Notes with the step it came from and the --set that changes it); the RESULT, INPUT-NAME-RECIPE-takeN.wav (24-bit, true peak at or under
-1 dBTP); takeN-plan.json (every step, its settings, what was measured on its output); and manifest.json. Without --out nothing is written.

HOW LONG. A take takes a few seconds per step on a recent laptop: 30 seconds of audio takes about 4 to 10 seconds a take for most recipes
(the stack of voices is the slowest step), and the plan prints an estimate for your file. --takes N multiplies it by N.

SAFETY. Each step is run through the tool's own command, so each keeps its own rules: new files only, true peak at or under -1 dBTP, level
matched to its source, feedback below 1, exact lengths. After each step the recipe measures the file (length, true peak, loudness, silence)
and says so. A tool that cannot be loaded is named: the steps before it are kept and the recipe ends with one sentence. A silent
input stops the command with one sentence before any step is made. Three steps are made inside this module: the swell (a reverb freeze
played backwards and raised in level so it builds), `place` (silence in front of audio that starts at a later bar) and `match` (the
loudness of the input, within the -1 dBTP ceiling). The same seed gives the same plan, reports, manifest and audio; the only bytes
that can differ are the time stamp in the header of a chop step's chop-source.wav, written by the audio library.

NEVER. A recipe never changes INPUT or the sheet, never writes over a file, uses no model and no sample or loop it did not make, and does
not say a result sounds good: it measures lengths, levels and peaks. Listening, and choosing, is yours.
"""
import contextlib
import importlib
import io
import json
import os
import re
import time
from pathlib import Path

import numpy as np

from hypnomix.create import CreateError, audio, out as O, params as P, rng as R, sheet as S
from hypnomix.create.params import Param

DATA = Path(__file__).with_name("data") / "recipes.json"
REAL_TOOLS = ("stack", "chop", "degrade", "reverb", "echo", "granulate", "sampler", "pulse", "part")
LOCAL_TOOLS = ("swell", "place", "match")
# where a step's audio comes from: the recipe's INPUT file, the step before, no file at all (a tool that makes its sound itself), the
# INPUT file when there is one and nothing when there is not (a tool that can make a sound or work on one), or an earlier step's id
STEP_INPUTS = ("input", "prev", "none", "optional")
INPUT_KINDS = ("vocal", "instrument", "drums", "any", "none")
TP_CEIL = -1.0
TP_TOL = 0.05
SILENT = 1e-4
EDGE_MS = 12.0

# ----------------------------------------------------------------------------------------------- the local steps' own settings
# Two recipe steps are not a command of their own: the swell (a reverb freeze played backwards into a section) and `place` (silence in
# front of audio that starts at a later bar). They live in this module and have the same kind of table as every tool, so a recipe can set
# and check their numbers in the same way.
LOCAL_PARAMS = {
    "swell": {
        "which": Param("chorus", kind="choice", choices=("chorus", "sections"),
                       help="swell into every chorus, or into every section after the first"),
        "before_bars": Param(1, 1, 4, 1, "int", "how many bars before the section are held in the reverb", unit="bars"),
        "hold_bars": Param(1.0, 0.5, 4.0, 0.5, "float", "how long the frozen pad lasts", unit="bars"),
        "decay": Param(4.0, 0.5, 12.0, 0.5, "float", "the reverb time", unit="s"),
        "size": Param(0.7, 0.0, 1.0, 0.05, "float", "from a small room to a large hall"),
        "freeze_fade": Param(0.8, 0.05, 4.0, 0.05, "float", "the pad's fade in and out", unit="s"),
        "build_db": Param(18.0, 0.0, 48.0, 1.0, "float", "how far under its end the swell starts: it rises by this much, in a straight line in dB, "
                          "to the downbeat (0 leaves the pad as the reverb made it)", unit="dB"),
        "edge_ms": Param(20.0, 5.0, 200.0, 1.0, "float", "the equal-power fade at each end of a swell", unit="ms"),
    },
    "match": {
        "offset_db": Param(0.0, -24.0, 12.0, 0.5, "float", "the loudness against the input file: 0 matches it, a negative number sits under it", unit="dB"),
        "max_gain_db": Param(36.0, 0.0, 60.0, 1.0, "float", "the most the level may be raised, so a nearly silent step is not turned into hiss", unit="dB"),
    },
    "place": {
        "at_bar": Param(1, 1, 100000, 1, "int", "the bar where the audio starts: silence is put in front so it lines up with the song's clock", unit="bar"),
    },
}
LOCAL_INFO = {
    "swell": "holds the bar before each chorus in a reverb freeze and plays it backwards into the chorus",
    "place": "puts silence in front of audio that starts at a later bar, so it lines up with the song again",
    "match": "sets the loudness of the audio before it to the loudness of the input file (within the -1 dBTP ceiling)",
}
# which file of a tool's run is its result (a tool may write several: voices, a carrier lane, a source copy ...)
MAIN_FILE = {"pulse": r"-pulse-take\d+\.wav$", "part": r"-sketch\.wav$", "stack": r"-stack\.wav$", "chop": r"^chop-take-\d+\.wav$", "degrade": r"-degraded-take\d+\.wav$",
             "reverb": r"-reverb-take\d+\.wav$", "echo": r"-echo-take\d+\.wav$", "granulate": r"^take-\d+\.wav$",
             "sampler": r"^take-\d+\.wav$"}
# options of a tool's command line that are not in its PARAMS table (they need the sheet's bars): a recipe may set them too
TOOL_EXTRA = {"degrade": ("protect",)}
NOT_RESULT = ("voice", "carrier", "source", "slice", "excerpt", "ir.wav")
# rough seconds of work per second of audio, on a recent laptop (an estimate the plan shows; measured in the tests' notes)
SPEED = {"stack": 0.22, "chop": 0.06, "degrade": 0.08, "reverb": 0.08, "echo": 0.05, "granulate": 0.06, "sampler": 0.12,
         "pulse": 0.03, "part": 0.04, "swell": 0.06, "place": 0.01, "match": 0.01}


class StepError(Exception):
    """A step that could not run: one plain sentence."""


# ----------------------------------------------------------------------------------------------- tools
_MODS = {}


def tool_module(tool):
    """(module, None), or (None, why) when the tool's module cannot be loaded or has no main()."""
    if tool in _MODS:
        return _MODS[tool]
    try:
        mod = importlib.import_module("hypnomix.create." + tool)
        res = (mod, None) if callable(getattr(mod, "main", None)) else (None, f"hypnomix.create.{tool} has no main()")
    except Exception as e:                      # a missing module, or one that does not load: say so, do not crash
        res = (None, f"hypnomix.create.{tool} can't be loaded ({type(e).__name__}: {e})")
    _MODS[tool] = res
    return res


def tables(tool):
    """(PARAMS, PRESETS) of a step's tool, or (None, None) when the tool is unavailable."""
    if tool in LOCAL_PARAMS:
        return LOCAL_PARAMS[tool], {}
    mod, _ = tool_module(tool)
    if mod is None or not isinstance(getattr(mod, "PARAMS", None), dict):
        return None, None
    return mod.PARAMS, getattr(mod, "PRESETS", None) or {}


def availability(tool):
    """(True, "") or (False, the reason)."""
    if tool in LOCAL_PARAMS:
        return True, ""
    mod, why = tool_module(tool)
    return (mod is not None), (why or "")


# ----------------------------------------------------------------------------------------------- string-valued settings
# A setting that is text (a note value, a note name, a run of bars) is read by its tool only when the tool runs. The plan reads it now, with
# the tool's own reader, so a value the run would refuse is refused when planned, before any step has been made.
BARS_SETTINGS = ("bars", "protect", "throw_bars")
READERS = {("echo", "time"): ("parse_time", "--time"), ("echo", "loop_time"): ("parse_time", "--loop-time"),
           ("echo", "taps"): ("parse_taps", None), ("granulate", "grain_note"): ("parse_note_value", "grain note"),
           ("granulate", "burst_note"): ("parse_note_value", "burst note"), ("sampler", "root"): ("parse_root", None),
           ("pulse", "attack"): ("parse_len", "--attack"), ("pulse", "hold"): ("parse_len", "--hold"),
           ("pulse", "release"): ("parse_len", "--release")}


def check_strings(tool, given, resolved, n_bars=None):
    """Plain sentences for the text settings in `given` that the tool would refuse when it runs ([] = fine, or not checkable here)."""
    bad = []
    mod = None if tool in LOCAL_PARAMS else tool_module(tool)[0]
    for k, raw in given.items():
        text = "" if raw is None else str(raw)
        if not text.strip() or isinstance(raw, bool):
            continue
        try:
            if k in BARS_SETTINGS and tool in REAL_TOOLS:
                _bars_list(text, n_bars, "--" + k.replace("_", "-"))
            elif (tool, k) in READERS and mod is not None:
                fn, flag = READERS[(tool, k)]
                f = getattr(mod, fn, None)
                if callable(f):
                    f(text, flag) if flag else f(text)
            elif (tool, k) == ("part", "range") and mod is not None and resolved is not None and callable(getattr(mod, "parse_range", None)):
                mod.parse_range(text, resolved["role"])
        except CreateError as e:
            bad.append(f"{k} {text!r}: {e.message}")
        except Exception:                               # a reader that cannot be used here must not stop the plan
            pass
    return bad


# ----------------------------------------------------------------------------------------------- the recipe data
_DATA = {}


def load_recipes(path=None):
    """{name: recipe dict} from data/recipes.json (cached). One plain sentence if the file is damaged."""
    p = Path(path) if path else DATA
    key = str(p)
    if key not in _DATA:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            recs = d["recipes"]
            if not isinstance(recs, dict) or not recs:
                raise ValueError("no recipes")
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise CreateError(f"can't read the recipe data {p.name}: {e}")
        _DATA[key] = recs
    return _DATA[key]


def check_recipe(name, rec):
    """Problems in one recipe's data (for the tests and for `hypnomix recipe check`): [] = sound. Settings are checked against the
    tool's own PARAMS and PRESETS when the tool can be loaded; an unavailable tool is reported as one problem, not skipped silently."""
    bad = []
    if not re.match(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$", name or ""):
        bad.append(f"{name!r}: a recipe's name is lower case words joined by hyphens")
    for k in ("title", "desc"):
        if not isinstance(rec.get(k), str) or not rec.get(k).strip():
            bad.append(f"{name}: no {k}")
    inp = rec.get("input")
    if not isinstance(inp, dict) or inp.get("kind") not in INPUT_KINDS or not inp.get("text"):
        bad.append(f"{name}: input must say its kind ({', '.join(INPUT_KINDS)}) and what it is in words")
    steps = rec.get("steps")
    if not isinstance(steps, list) or not steps:
        return bad + [f"{name}: no steps"]
    ids = []
    for i, st in enumerate(steps, 1):
        where = f"{name} step {i}"
        sid, tool = st.get("id"), st.get("tool")
        if not isinstance(sid, str) or not re.match(r"^[a-z][a-z0-9]*$", sid):
            bad.append(f"{where}: id must be lower case letters and digits")
            continue
        if sid in ids:
            bad.append(f"{where}: the id {sid!r} is used twice")
        ids.append(sid)
        where = f"{name} step {sid}"
        if tool not in REAL_TOOLS + LOCAL_TOOLS:
            bad.append(f"{where}: tool {tool!r} is not one a recipe can use")
            continue
        if not st.get("note"):
            bad.append(f"{where}: no note saying what the step does")
        for k in ("input", "midi"):
            ref = st.get(k)
            if ref is not None and ref not in (STEP_INPUTS if k == "input" else []) and ref not in ids[:-1]:
                bad.append(f"{where}: {k} {ref!r} is not an earlier step")
        if st.get("midi") is not None:
            earlier = {s["id"]: s for s in steps[:i - 1] if isinstance(s, dict)}
            if earlier.get(st["midi"], {}).get("tool") != "part":
                bad.append(f"{where}: midi must name a part step (the tool that writes the notes)")
        params = st.get("params", {})
        if not isinstance(params, dict):
            bad.append(f"{where}: params must be a dict")
            continue
        PARAMS, PRESETS = tables(tool)
        if PARAMS is None:
            bad.append(f"{where}: {tool} is not available here ({availability(tool)[1]}), so its settings were not checked")
            continue
        try:
            r = P.from_dict({k: v for k, v in params.items() if k not in TOOL_EXTRA.get(tool, ())}, PARAMS, PRESETS, st.get("preset") or None)
        except CreateError as e:
            bad.append(f"{where}: {e.message}")
            continue
        bad += [f"{where}: {c}" for c in r.clipped]
        bad += [f"{where}: {c}" for c in check_strings(tool, params, r)]
    for k in rec.get("knobs", []):
        sid, _, setting = str(k[0]).partition(".")
        st = next((s for s in steps if s.get("id") == sid), None)
        PARAMS = tables(st["tool"])[0] if st and st.get("tool") in REAL_TOOLS + LOCAL_TOOLS else None
        if st is None or (PARAMS is not None and setting not in PARAMS and setting != "preset"
                          and setting not in TOOL_EXTRA.get(st["tool"], ())):
            bad.append(f"{name}: the knob {k[0]!r} is not a setting of a step")
    for nd in rec.get("needs", []):
        sid, _, setting = str(nd[0] if nd else "").partition(".")
        st = next((s for s in steps if s.get("id") == sid), None)
        PARAMS = tables(st["tool"])[0] if st and st.get("tool") in REAL_TOOLS + LOCAL_TOOLS else None
        if st is None or len(nd) != 4 or (PARAMS is not None and setting not in PARAMS):
            bad.append(f"{name}: the needs entry {nd!r} must be [step.setting, lowest, highest, why] and name a step setting")
    for b in rec.get("bars", []):
        st = next((s for s in steps if s.get("id") == b.get("step")), None)
        PARAMS = tables(st["tool"])[0] if st else None
        if st is None or b.get("as") not in ("bars", "others") or (
                PARAMS is not None and b.get("param") not in PARAMS and b.get("param") not in TOOL_EXTRA.get(st["tool"], ())):
            bad.append(f"{name}: the bars entry {b!r} does not name a step setting")
    return bad


def check_all():
    """[problem] over every recipe in the data file."""
    out_ = []
    for name, rec in load_recipes().items():
        out_ += check_recipe(name, rec)
    return out_


# ----------------------------------------------------------------------------------------------- the plan
class Step:
    def __init__(self, spec):
        self.id, self.tool = spec["id"], spec["tool"]
        self.preset = spec.get("preset") or ""
        self.given = dict(spec.get("params", {}))
        self.recipe_given = set(self.given)
        self.from_bars = set()
        self.note = spec.get("note", "")
        self.input = spec.get("input") or "prev"
        self.midi = spec.get("midi")
        self.resolved = None
        self.available, self.why = availability(self.tool)

    def resolve(self):
        PARAMS, PRESETS = tables(self.tool)
        if PARAMS is None:
            self.resolved = None
            return None
        extra = TOOL_EXTRA.get(self.tool, ())
        self.resolved = P.from_dict({k: v for k, v in self.given.items() if k not in extra}, PARAMS, PRESETS, self.preset or None)
        return self.resolved

    def summary(self):
        """The settings the recipe or the person gave, as plain 'name value' text, and the preset."""
        bits = []
        for k, v in self.given.items():
            bits.append(f"{k} {_show(v)}" + ("" if k in self.recipe_given else "  (from --bars)" if k in self.from_bars else "  (you set)"))
        return bits


def _show(v):
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


class Plan:
    def __init__(self, name, rec, steps):
        self.name, self.rec, self.steps = name, rec, steps

    def needs_chords(self):
        for st in self.steps:
            g = st.resolved or {}
            if st.tool in ("stack", "part"):
                return True
            if st.tool == "pulse" and g.get("drone_follow") == "chords":
                return True
            if st.tool == "chop" and g.get("pitch", 0) and g.get("pitch_to") == "chord":
                return True
            if st.tool == "granulate" and g.get("key_lock") == "chord":
                return True
        return False

    def tails(self):
        return any(st.tool in ("reverb", "echo") for st in self.steps)


def _parse_sets(sets, steps):
    """['hall.decay=5', ...] -> {step id: {setting: raw text}}. Plain sentences for anything that cannot be read."""
    ids = [s.id for s in steps]
    out_ = {}
    for text in sets or []:
        m = re.match(r"^\s*([A-Za-z0-9_]+)\.([A-Za-z0-9_-]+)\s*=\s*(.*?)\s*$", str(text))
        if not m:
            raise CreateError(f"--set {text!r}: write it as STEP.SETTING=VALUE, like hall.decay=5")
        who, setting, value = m.group(1), m.group(2).replace("-", "_"), m.group(3)
        if who not in ids:
            same = [s.id for s in steps if s.tool == who]
            if len(same) == 1:
                who = same[0]
            elif len(same) > 1:
                raise CreateError(f"--set {text!r}: {m.group(1)} is the tool of {len(same)} steps ({', '.join(same)}): name the step")
            else:
                raise CreateError(f"--set {text!r}: this recipe has no step {m.group(1)!r} (its steps are {', '.join(ids)})")
        out_.setdefault(who, {})[setting] = value
    return out_


def _bars_list(text, n_bars=None, flag="--bars"):
    items = [t for t in re.split(r"[,\s]+", str(text).strip()) if t]
    out_ = set()
    for t in items:
        m = re.match(r"^(\d+)(?:\s*-\s*(\d+))?$", t)
        if not m:
            raise CreateError(f"can't read the bars {t!r} in {flag} (write them like 5-12)")
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if a < 1 or b < a:
            raise CreateError(f"{flag} {t!r}: bars count from 1 and a range goes upward")
        if n_bars is not None and b > n_bars:
            raise CreateError(f"{flag} names bar {b} but the song has {n_bars} bar{'s' if n_bars != 1 else ''}")
        out_.update(range(a, b + 1))
    if not out_:
        raise CreateError(f"{flag} is empty (write bars like 5-12)")
    return sorted(out_)


def make_plan(name, sets=None, bars="", n_bars=None):
    """The Plan of recipe `name` with --set values and --bars applied, every step's settings checked against its tool's tables."""
    recs = load_recipes()
    if name not in recs:
        close = [k for k in recs if name and (name in k or k in name)]
        raise CreateError(f"no recipe called {name!r}" + (f" (did you mean {', '.join(close)}?)" if close else "")
                          + ": `hypnomix recipe list` shows them all")
    rec = recs[name]
    steps = [Step(s) for s in rec["steps"]]
    if bars:
        spec = rec.get("bars")
        if not spec:
            raise CreateError(f"{name} works on the whole song: --bars is not used by it")
        lst = _bars_list(bars, n_bars)
        for b in spec:
            st = next(s for s in steps if s.id == b["step"])
            if b["as"] == "bars":
                if lst != list(range(lst[0], lst[-1] + 1)):
                    raise CreateError(f"{name} works on one run of bars like 5-12, not {bars!r}")
                st.given[b["param"]] = f"{lst[0]}-{lst[-1]}" if lst[0] != lst[-1] else str(lst[0])
            else:
                if n_bars is None:
                    raise CreateError("--bars needs the lead sheet (--sheet) to know the song's bars")
                keep = [x for x in range(1, n_bars + 1) if x not in set(lst)]
                st.given[b["param"]] = O._ranges(keep) if keep else ""
                if not keep:
                    st.given.pop(b["param"])
            st.recipe_given.discard(b["param"])
            st.from_bars.add(b["param"])
    for sid, setting in _parse_sets(sets, steps).items():
        st = next(s for s in steps if s.id == sid)
        for k, raw in setting.items():
            if k == "preset":
                PARAMS, PRESETS = tables(st.tool)
                if PRESETS is not None and raw and raw not in PRESETS:
                    raise CreateError(f"--set {sid}.preset={raw}: {st.tool} has no preset {raw!r} (one of {', '.join(PRESETS) or 'none'})")
                st.preset = raw
                continue
            PARAMS, _ = tables(st.tool)
            if PARAMS is not None and k not in PARAMS and k not in TOOL_EXTRA.get(st.tool, ()):
                raise CreateError(f"--set {sid}.{k}={raw}: step {sid} ({st.tool}) has no setting {k!r} (try one of "
                                  f"{', '.join(list(PARAMS)[:12])}{' ...' if len(PARAMS) > 12 else ''})")
            st.given[k] = raw
            st.recipe_given.discard(k)
    steps = _with_places(steps)
    for st in steps:
        try:
            st.resolve()
        except CreateError as e:
            raise CreateError(f"step {st.id} ({st.tool}): {e.message}")
        if st.resolved is not None:                   # the recipe's own numbers must be in range: a person's own are clipped and said
            bad = [c for c in st.resolved.clipped if c.split()[0] in st.recipe_given]
            if bad:
                raise CreateError(f"the recipe {name} is out of range in step {st.id} ({st.tool}): {bad[0]}")
        bad = check_strings(st.tool, st.given, st.resolved, n_bars)
        if bad:
            raise CreateError(f"step {st.id} ({st.tool}): {bad[0]}")
    for sid_setting, lo, hi, why in rec.get("needs", []):
        sid, _, setting = sid_setting.partition(".")
        st = next((x for x in steps if x.id == sid), None)
        if st is not None and st.resolved is not None and not lo <= st.resolved[setting] <= hi:
            raise CreateError(f"{why} ({sid_setting} is {_show(st.resolved[setting])}; use {_show(lo)} to {_show(hi)} or choose another recipe)")
    return Plan(name, rec, steps)


def _with_places(steps):
    """A step that works on bars A-B writes only those bars. Put a `place` step after it when A is past bar 1, so the result keeps the
    song's clock (and a later step keyed to the sheet, like an echo thrown after the vocal's phrases, lands in the right place)."""
    out_ = []
    for st in steps:
        out_.append(st)
        text = str(st.given.get("bars", "")) if st.tool in ("chop", "granulate") else ""
        m = re.match(r"^\s*(\d+)", text)
        if m and int(m.group(1)) > 1:
            out_.append(Step({"id": st.id + "place", "tool": "place", "params": {"at_bar": int(m.group(1))},
                              "note": f"silence in front so the result starts at bar {int(m.group(1))}, where it belongs in the song"}))
    return out_


# ----------------------------------------------------------------------------------------------- measuring
def _lufs(y, sr):
    try:
        import pyloudnorm as pyln
        if len(y) < 0.4 * sr:
            return None
        v = pyln.Meter(sr).integrated_loudness(np.asarray(y, np.float64))
        return float(v) if np.isfinite(v) else None
    except Exception:
        return None


def hold_peak(y, sr, ceiling=TP_CEIL):
    """(y turned down by ONE gain if its true peak passes the ceiling, the dB it was turned down by (0 or negative))."""
    tp = audio.true_peak_db(y, sr)
    if not np.isfinite(tp) or tp <= ceiling:
        return y, 0.0
    g = (ceiling - 0.01) - tp
    return (np.asarray(y, np.float32) * np.float32(10 ** (g / 20.0))).astype(np.float32), float(g)


def measure(y, sr):
    y = np.asarray(y)
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    return {"samples": int(len(y)), "seconds": round(len(y) / float(sr), 4), "sample_rate": int(sr),
            "channels": int(y.shape[1]) if y.ndim > 1 else 1, "true_peak_db": round(float(audio.true_peak_db(y, sr)), 2) if y.size else None,
            "lufs": (None if _lufs(y, sr) is None else round(_lufs(y, sr), 2)), "finite": bool(np.isfinite(y).all()),
            "silent": bool(peak < SILENT)}


def problems_with(m, what):
    """Plain sentences when a step's output is not safe: not finite, silent, or over the true-peak ceiling."""
    bad = []
    if not m["finite"]:
        bad.append(f"{what} holds values that are not numbers")
    if m["silent"]:
        bad.append(f"{what} is silent (nothing came out: check the input and the settings)")
    if m["true_peak_db"] is not None and m["true_peak_db"] > TP_CEIL + TP_TOL:
        bad.append(f"{what} has a true peak of {m['true_peak_db']:.2f} dBTP, over {TP_CEIL:g}")
    return bad


def loudest_sample(path):
    """The largest absolute sample of an audio file, read in blocks (so a long file is not held whole)."""
    try:
        import soundfile as sf
        top = 0.0
        with sf.SoundFile(str(path)) as f:
            for blk in f.blocks(blocksize=1 << 20, dtype="float32"):
                if blk.size:
                    top = max(top, float(np.max(np.abs(blk))))
        return top
    except Exception:
        y, _ = audio.load(path)
        return float(np.max(np.abs(y))) if y.size else 0.0


def _file_info(path):
    """(samples, sample rate, channels) of an audio file without loading all of it when it can be avoided."""
    try:
        import soundfile as sf
        i = sf.info(str(path))
        return int(i.frames), int(i.samplerate), int(i.channels)
    except Exception:
        y, sr = audio.load(path)
        return len(y), int(sr), y.shape[1] if y.ndim > 1 else 1


# ----------------------------------------------------------------------------------------------- running a tool
class Out:
    """What a step made: its folder, its audio file and/or MIDI file, its text report and what was measured."""

    def __init__(self, step, k, folder):
        self.step, self.k, self.folder = step, k, folder
        self.audio = self.midi = None
        self.text = ""
        self.files = []
        self.measured = None
        self.seconds_taken = 0.0
        self.notes = []


def _flags(given, PARAMS):
    argv = []
    for k, v in given.items():
        p = PARAMS.get(k)
        flag = P.option_name(k)
        if p is not None and p.kind == "bool":
            on = v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "yes", "on")
            argv.append(flag if on else "--no-" + flag[2:])
        elif v is None or (isinstance(v, str) and v == ""):
            continue
        else:
            argv.append(f"{flag}={_argtext(v)}")
    return argv


def _argtext(v):
    if isinstance(v, float) and v == int(v) and abs(v) < 1e9:
        return str(int(v))
    return str(v)


def _pick_audio(tool, files):
    """The one audio file that is a tool's result among the wavs of its first take."""
    wavs = [f["name"] for f in files if f.get("kind") == "wav"]
    rx = re.compile(MAIN_FILE.get(tool, ".*"))
    hit = [n for n in wavs if rx.search(n)]
    if len(hit) == 1:
        return hit[0]
    rest = [n for n in wavs if not any(w in n for w in NOT_RESULT)]
    if len(rest) == 1:
        return rest[0]
    raise StepError(f"can't tell which of {', '.join(wavs) or 'no files'} is the result of {tool}")


def run_tool(step, k, in_path, midi_path, sheet_path, stage_dir, seed, draft):
    """Run one tool through its own main(argv): the report is captured, the result found from the tool's manifest."""
    mod, why = tool_module(step.tool)
    if mod is None:
        raise StepError(f"step {k} ({step.id}) needs {step.tool}, which is not available: {why}")
    PARAMS, _ = tables(step.tool)
    argv = [str(in_path)] if in_path is not None else []
    argv += _flags(step.given, PARAMS)
    if step.preset:
        argv.append(f"--preset={step.preset}")
    if midi_path is not None:
        argv.append(f"--midi={midi_path}")
    if sheet_path is not None:
        argv.append(f"--sheet={sheet_path}")
    if draft:
        argv.append("--draft")
    argv += [f"--seed={int(seed)}", "--takes=1", f"--out={stage_dir}"]
    buf = io.StringIO()
    t0 = time.time()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            mod.main(argv)
    except CreateError as e:
        raise StepError(f"step {k} ({step.id}, {step.tool}): {e.message}")
    except SystemExit as e:
        if e.code not in (None, 0):
            last = [l for l in buf.getvalue().strip().splitlines() if l.strip()][-1:] or [f"exit {e.code}"]
            raise StepError(f"step {k} ({step.id}, {step.tool}) stopped: {last[0].strip()}")
    except Exception as e:                      # a bug in a tool must not lose the steps already made
        raise StepError(f"step {k} ({step.id}, {step.tool}) failed: {type(e).__name__}: {e}")
    took = time.time() - t0
    folders = sorted(d for d in Path(stage_dir).iterdir() if d.is_dir() and d.name.startswith(step.tool + "-"))
    if not folders:
        raise StepError(f"step {k} ({step.id}, {step.tool}) wrote nothing")
    folder = folders[-1]
    man = O.load_manifest(folder)
    if man is None or not man.get("takes"):
        raise StepError(f"step {k} ({step.id}, {step.tool}) wrote no manifest.json")
    files = man["takes"][0]["files"]
    res = Out(step, k, folder)
    res.text = buf.getvalue()
    res.files = [f["name"] for f in files] + [f["name"] for f in man.get("files", [])]
    res.audio = folder / _pick_audio(step.tool, files)
    mids = [f["name"] for f in files if f.get("kind") == "mid"]
    res.midi = folder / mids[0] if mids else None
    res.seconds_taken = took
    res.notes = tool_notes(res.text, step, PARAMS)
    return res


def tool_notes(text, step, PARAMS):
    """The tool's own notes, said again by the recipe: its 'Notes:' block and its inline 'Note:' lines, as plain sentences. The tool's
    command-line options are named as the recipe's own `--set STEP.SETTING=...`, since that is how a person changes them here."""
    found, in_block = [], False
    for line in text.splitlines():
        s = line.strip()
        if s == "Notes:":
            in_block = True
        elif in_block and line.startswith("  - "):
            found.append(line[4:].strip())
        elif s.startswith("Note: "):
            in_block = False
            found.append(s[6:].strip())
        else:
            in_block = False

    def hint(m):
        key = m.group(1).replace("-", "_")
        return f"--set {step.id}.{key}=..." if key in PARAMS else m.group(0)
    out_ = []
    for n in found:
        n = re.sub(r"--([a-z][a-z0-9-]*)", hint, n)
        if n and n not in out_:
            out_.append(n)
    return out_


# ----------------------------------------------------------------------------------------------- the local steps
class Ctx:
    """What a local step may use: the sheet, the song's clock, the input file's rate and length, the seed."""

    def __init__(self, sheet, sheet_path, in_path, seed, take, date, draft):
        self.sheet, self.sheet_path, self.in_path = sheet, sheet_path, in_path
        self.tm = S.timemap(sheet)
        self.seed, self.take, self.date, self.draft = seed, take, date, draft
        self.song_sec = float(self.tm.sec(S.total_beats(sheet)))
        self.in_ref = None
        if in_path is not None:
            n, sr, _ = _file_info(in_path)
            self.sr, self.n = sr, n
        else:
            self.sr = 44100
            self.n = int(round(self.song_sec * self.sr))

    def reference_lufs(self):
        if self.in_path is None:
            return -20.0
        if self.in_ref is None:
            y, sr = audio.load(self.in_path)
            self.in_ref = _lufs(y, sr)
            if self.in_ref is None:
                self.in_ref = -20.0
        return self.in_ref


def _child(ctx, tool, stage_dir, values):
    r = O.Run(tool, values, stage_dir, ctx.seed, 1, [], False, ctx.sheet_path, ctx.draft, ctx.date, io.StringIO())
    r.use_sheet(ctx.sheet)
    return r


def _finish_local(r, res, name, y, sr, **detail):
    """Write a local step's audio through its Run (a .prov.json beside it, a manifest) and fill in the Out."""
    y, db = hold_peak(np.asarray(y, np.float32), sr)
    if db:
        res.notes.append(f"turned down {abs(db):.2f} dB to hold the true peak at {TP_CEIL:g} dBTP")
    path = r.write_wav(name, y, sr, take=1, **detail)
    r.finish()
    res.folder = path.parent
    res.audio = path
    res.files = [f["name"] for f in r.manifest()["takes"][0]["files"]]
    return res


def _fade_len(sr, ms=EDGE_MS):
    return max(2, int(round(sr * ms / 1000.0)))


def _swell_bars(sheet, which):
    secs = sheet.get("sections", [])
    if which == "chorus":
        pick = [s for s in secs if s.get("chorus_like") or str(s.get("name", "")).lower() == "chorus"]
        if not pick and secs:
            top = max(s.get("energy", 0.0) for s in secs)
            pick = [s for s in secs if s.get("energy", 0.0) >= top - 1e-9]
    else:
        pick = secs[1:]
    return [s["bar0"] for s in pick if s["bar0"] > 1]


def do_swell(ctx, step, k, values, stage_dir, prev):
    """For each target section: cut the bars before it, run the reverb tool on them with a freeze, play the result backwards and
    place it so it ends on the section's downbeat."""
    src = prev.audio if prev is not None and prev.audio is not None else ctx.in_path
    y, sr = audio.load(src)
    y = audio.as_stereo(y)
    n_bars = S.n_bars(ctx.sheet)
    starts = _swell_bars(ctx.sheet, values["which"])
    res = Out(step, k, None)
    if not starts:
        raise StepError(f"step {k} ({step.id}): the lead sheet has no {'chorus' if values['which'] == 'chorus' else 'second section'} "
                        f"to swell into (name a section chorus in the sheet, or use which=sections)")
    r = _child(ctx, "swell", stage_dir, values)
    out_buf = np.zeros_like(y, dtype=np.float64)
    edge = _fade_len(sr, values["edge_ms"])
    placed = []
    for B in starts:
        a_bar = max(1, B - values["before_bars"])
        a, z = audio.bars_to_samples(ctx.tm, a_bar, B - 1, sr, n_bars)
        ex = np.asarray(y[a:min(z, len(y))], np.float32)
        if len(ex) < int(0.2 * sr) or float(np.max(np.abs(ex))) < SILENT:
            res.notes.append(f"bar {B}: the bars before it are silent or too short, no swell")
            continue
        ex, _ = hold_peak(ex, sr, -0.5)
        r.write_wav(f"excerpt-bar{B}.wav", ex, sr, take=1)
        bar_sec = float(ctx.tm.sec(ctx.sheet["bars"][B - 1]["beat0"]) - ctx.tm.sec(ctx.sheet["bars"][a_bar - 1]["beat0"])) / (B - a_bar)
        sub = Step({"id": "freeze", "tool": "reverb", "params": {
            "engine": "hall", "size": values["size"], "decay": values["decay"], "freeze": True, "freeze_at": 0.0,
            "freeze_seconds": round(values["hold_bars"] * bar_sec, 3), "freeze_fade": values["freeze_fade"], "mix": 1.0}})
        wdir = r.folder() / f"reverb-bar{B}"
        wdir.mkdir()
        sub_out = run_tool(sub, k, r.folder() / f"excerpt-bar{B}.wav", None, None, wdir, ctx.seed, False)
        wet, _ = audio.load(sub_out.audio)
        wet = audio.as_stereo(wet)[::-1].astype(np.float64)
        if values["build_db"] > 0 and len(wet) > 1:           # the reverse of a held pad is a held pad: a rising gain makes it build
            wet *= (10.0 ** (-values["build_db"] * (1.0 - np.linspace(0.0, 1.0, len(wet))) / 20.0))[:, None]
        res.notes += [f"bar {B}: {n}" for n in sub_out.notes]
        end = int(round(ctx.tm.sec(ctx.sheet["bars"][B - 1]["beat0"]) * sr))
        audio.place(out_buf, wet, end - len(wet), fade_in=edge, fade_out=edge)
        placed.append({"bar": B, "from_bar": a_bar, "seconds": round(len(wet) / float(sr), 3)})
    if not placed:
        raise StepError(f"step {k} ({step.id}): nothing to swell (the bars before every target are silent)")
    res.notes.append("swells into bar " + ", ".join(str(p["bar"]) for p in placed))
    res = _finish_local(r, res, "swell.wav", out_buf.astype(np.float32), sr, swells=len(placed))
    return res


def do_place(ctx, step, k, values, stage_dir, prev):
    """Silence in front of audio that starts at bar `at_bar`, so what follows (an echo keyed to the vocal, a place in a session) keeps the song's clock."""
    if prev is None or prev.audio is None:
        raise StepError(f"step {k} ({step.id}): there is no audio before this step to place")
    y, sr = audio.load(prev.audio)
    y = audio.as_stereo(y)
    res = Out(step, k, None)
    n_bars = S.n_bars(ctx.sheet)
    if values["at_bar"] > n_bars:
        raise StepError(f"step {k} ({step.id}): bar {values['at_bar']} is past the end of the song ({n_bars} bars)")
    lead = int(round(float(ctx.tm.sec(ctx.sheet["bars"][values["at_bar"] - 1]["beat0"])) * sr))
    out_y = np.concatenate([np.zeros((lead, y.shape[1]), np.float32), y.astype(np.float32)])
    res.notes.append(f"{lead / float(sr):.2f} s of silence put in front (the audio starts at bar {values['at_bar']})")
    r = _child(ctx, "place", stage_dir, values)
    return _finish_local(r, res, "placed.wav", out_y, sr, starts_at_bar=values["at_bar"])


def do_match(ctx, step, k, values, stage_dir, prev):
    """Set the loudness of the audio before this step to the loudness of the input file (plus offset_db), within the -1 dBTP ceiling."""
    if prev is None or prev.audio is None:
        raise StepError(f"step {k} ({step.id}): there is no audio before this step to match")
    y, sr = audio.load(prev.audio)
    y = audio.as_stereo(y)
    res = Out(step, k, None)
    have, want = _lufs(y, sr), ctx.reference_lufs() + values["offset_db"]
    if have is None:
        res.notes.append("too short to measure its loudness: left as it was")
        gain = 0.0
    else:
        gain = want - have
        if gain > values["max_gain_db"]:
            res.notes.append(f"it would need {gain:.1f} dB more, over the {values['max_gain_db']:g} dB allowed: raised by {values['max_gain_db']:g} dB only")
            gain = values["max_gain_db"]
        res.notes.append(f"loudness set from {have:.1f} to {have + gain:.1f} LUFS ({gain:+.1f} dB), the input's being {ctx.reference_lufs():.1f}")
    out_y = (y.astype(np.float64) * 10.0 ** (gain / 20.0)).astype(np.float32)
    r = _child(ctx, "match", stage_dir, values)
    res = _finish_local(r, res, "matched.wav", out_y, sr, gain_db=round(float(gain), 2))
    return res


LOCAL_RUN = {"place": do_place, "swell": do_swell, "match": do_match}


# ----------------------------------------------------------------------------------------------- listing and the plan text
def _chain_text(steps):
    """'choir (stack) > hall (reverb)' from a recipe's step dicts or a plan's Steps."""
    parts = []
    for s in steps:
        sid, tool = (s.id, s.tool) if isinstance(s, Step) else (s["id"], s["tool"])
        parts.append(sid if sid == tool else f"{sid} ({tool})")
    return " > ".join(parts)


def list_lines():
    lines = []
    recs = load_recipes()
    w = max(len(k) for k in recs)
    for name, rec in recs.items():
        lines.append(f"  {name:<{w}}  {rec['title']}")
        lines.append(f"  {'':<{w}}  gives it: {rec['input']['text']}")
        lines.append(f"  {'':<{w}}  steps: {_chain_text(rec['steps'])}")
    return lines


def list_json():
    out_ = []
    for name, rec in load_recipes().items():
        out_.append({"name": name, "title": rec["title"], "description": rec["desc"], "input": rec["input"],
                     "steps": [{"id": s["id"], "tool": s["tool"], "preset": s.get("preset", ""), "params": s.get("params", {}),
                                "note": s.get("note", "")} for s in rec["steps"]],
                     "knobs": rec.get("knobs", []), "bars": rec.get("bars", [])})
    return out_


def estimate_seconds(plan, audio_sec):
    return sum(SPEED.get(st.tool, 0.1) * audio_sec for st in plan.steps) + 0.6 * len(plan.steps)


def say_plan(run, plan, in_path, in_info):
    rec = plan.rec
    run.say(rec["title"])
    run.say(rec["desc"])
    inp = rec["input"]
    if in_path is not None and in_info:
        n, sr, ch = in_info
        run.say(f"Input: {Path(in_path).name}, {n / float(sr):.2f} s, {sr} Hz, {'stereo' if ch == 2 else 'mono' if ch == 1 else f'{ch} channels'}")
        run.say(f"This recipe wants: {inp['text']}")
    elif inp.get("required"):
        run.say(f"Input: none given yet. This recipe wants: {inp['text']}")
    else:
        run.say(f"Input: none needed ({inp['text']})")
    run.say("Chain: " + (Path(in_path).name + " > " if in_path else "") + _chain_text(plan.steps))
    for k, st in enumerate(plan.steps, 1):
        head = f"  {k}. {st.id}: " + (f"{st.tool}" if st.tool in REAL_TOOLS else f"{st.tool} (made inside this recipe: {LOCAL_INFO[st.tool]})")
        if st.preset:
            head += f", starting point {st.preset}"
        run.say(head)
        if st.note:
            run.say(f"     {st.note}")
        bits = st.summary()
        if bits:
            run.say("     settings: " + ", ".join(bits))
        if st.resolved is not None:
            for c in st.resolved.clipped:
                run.say(f"     note: {c}")
        if st.input == "input":
            run.say("     reads the input file itself, not the step before")
        elif st.input == "none":
            run.say("     reads no audio: it makes its sound from the lead sheet")
        elif st.input == "optional":
            run.say("     works on the input file if you give one, else makes its own sound from the lead sheet")
        elif st.input != "prev":
            run.say(f"     reads the output of step {st.input}")
        if st.midi:
            run.say(f"     plays the MIDI of step {st.midi}")
        if not st.available:
            run.say(f"     NOT AVAILABLE here: {st.why}. The chain would stop at this step; the steps before it would be kept.")
            run.warn(f"step {k} ({st.id}) needs {st.tool}, which is not available: {st.why}")
    if rec.get("knobs"):
        run.say("Knobs worth trying (--set STEP.SETTING=VALUE):")
        for knob, what in rec["knobs"]:
            run.say(f"  {knob}: {what}")
    if rec.get("bars"):
        run.say("--bars A-B works on part of the song with this recipe.")
    run.say("There is no single right answer for a sound like this: the numbers are a place to start. Listen against your song and change them.")


# ----------------------------------------------------------------------------------------------- the run
def _step_input(st, results, prev, in_path):
    """The audio file a step reads (None for a tool that makes its sound itself)."""
    if st.input == "none":
        return None
    if st.input in ("input", "optional"):
        return in_path
    if st.input == "prev":
        return prev.audio if prev is not None and prev.audio is not None else in_path
    return results[st.input].audio


def run_chain(run, plan, ctx, in_path, take, seed):
    """Run every step of the plan for one take. Returns (outs, error sentence or None)."""
    outs, results, prev = [], {}, None
    for k, st in enumerate(plan.steps, 1):
        stage = run.folder() / f"take{take}-step{k}-{st.id}"
        stage.mkdir()
        try:
            if not st.available:
                raise StepError(f"step {k} ({st.id}) needs {st.tool}, which is not available: {st.why}")
            t0 = time.time()
            if st.tool in LOCAL_RUN:
                values = P.from_dict(st.given, LOCAL_PARAMS[st.tool], None, None)
                try:
                    out_ = LOCAL_RUN[st.tool](ctx, st, k, values, stage, prev)
                except (StepError, CreateError):
                    raise
                except Exception as e:                  # a bug in a local step must not lose the steps already made
                    raise StepError(f"step {k} ({st.id}, {st.tool}) failed: {type(e).__name__}: {e}")
                out_.seconds_taken = time.time() - t0
            else:
                src = _step_input(st, results, prev, in_path)
                if src is None and st.input not in ("none", "optional"):
                    raise StepError(f"step {k} ({st.id}): {st.tool} needs an input file: give INPUT")
                midi = results[st.midi].midi if st.midi else None
                out_ = run_tool(st, k, src, midi, ctx.sheet_path, stage, seed, ctx.draft)
        except StepError as e:
            return outs, str(e)
        except CreateError as e:
            return outs, f"step {k} ({st.id}, {st.tool}): {e.message}"
        if out_.audio is not None:
            y, sr = audio.load(out_.audio)
            out_.measured = measure(y, sr)
            bad = problems_with(out_.measured, f"step {k} ({st.id})")
            out_.notes += bad
        text = (out_.text or "\n".join(out_.notes) + "\n").replace(str(run.folder()) + os.sep, "")       # a report names no folder of this computer
        run.write_text(f"take{take}-step{k}-{st.id}.txt", text, take=take, step=st.id, encoding="utf-8")
        outs.append(out_)
        results[st.id] = out_
        if out_.audio is not None:
            prev = out_
    return outs, None


def _step_line(out_):
    m, st = out_.measured, out_.step
    if m is None:
        return f"  step {out_.k} {st.id} ({st.tool}): " + ("wrote " + out_.midi.name if out_.midi else "done")
    lu = f", {m['lufs']:.1f} LUFS" if m["lufs"] is not None else ""
    return (f"  step {out_.k} {st.id} ({st.tool}): {m['seconds']:.2f} s, true peak {m['true_peak_db']:.1f} dBTP{lu}, "
            f"made in {out_.seconds_taken:.1f} s")


def _fit_to(y, sr, n):
    """Cut y to n samples with a short equal-power fade at the new end (never pads)."""
    if len(y) <= n:
        return y, 0
    cut = len(y) - n
    y = np.array(y[:n], np.float32)
    f = min(n, _fade_len(sr, 30.0))
    y[n - f:] *= audio.fade_curve(f, "out")[:, None].astype(np.float32)
    return y, cut


def main(argv=None):
    ap = O.parser("recipe", __doc__, None, None, takes=1)
    ap.add_argument("items", nargs="*", metavar="list | [show] NAME [INPUT]",
                    help="`list`, or a recipe's name and (for a plan or a run) the audio file to work on")
    ap.add_argument("--set", action="append", default=[], metavar="STEP.SETTING=VALUE",
                    help="change one setting of one step, like hall.decay=5 (repeat it); SETTING may be preset")
    ap.add_argument("--bars", default="", metavar="A-B", help="for the recipes that can work on part of the song: the bars to work on")
    ap.add_argument("--fit", choices=("chain", "source"), default="chain",
                    help="chain: as long as the chain made it, tails included. source: cut at the input's (or the song's) length")
    a = ap.parse_args(argv)
    items = list(a.items)
    if items and items[0] == "show":
        items = items[1:]
        if not items:
            raise CreateError("recipe show: which recipe? `hypnomix recipe list` lists them")
    if not items:
        raise CreateError("recipe: say `list`, `check`, or a recipe's name (`hypnomix recipe list` shows them)")
    if items[0] == "check":
        probs = check_all()
        if a.json:
            print(json.dumps({"recipes": len(load_recipes()), "problems": probs}, indent=1))
        elif not probs:
            print(f"hypnomix recipe: {len(load_recipes())} recipes checked against their tools' own settings: every setting exists and is in range")
        if probs:
            if not a.json:
                for p_ in probs:
                    print("  " + p_)
            raise CreateError(f"{len(probs)} problem{'s' if len(probs) != 1 else ''} in the recipe data")
        return None
    if items[0] == "list":
        if len(items) > 1:
            raise CreateError("recipe list takes nothing after it")
        if a.json:
            print(json.dumps(list_json(), indent=1))
        else:
            print(f"hypnomix recipe: {len(load_recipes())} starting points for whole sounds")
            for l in list_lines():
                print(l)
            print("hypnomix recipe NAME INPUT --sheet SHEET   prints the plan for a file and writes nothing; add --out DIR to run it")
        return None
    name = items[0]
    if len(items) > 2:
        raise CreateError("recipe takes a name and at most one input file: " + " ".join(items[2:]) + " is one too many")
    in_path = Path(items[1]).expanduser() if len(items) > 1 else None
    run = O.Run.from_args("recipe", a)
    # a plan or a run needs the sheet when there is an input, or --out; a bare `recipe NAME` shows the steps without one
    want_sheet = in_path is not None or run.writing or run.sheet_path is not None
    n_bars = None
    sheet = None
    if want_sheet:
        plan0 = make_plan(name, a.set, "", None)                  # the settings only, to know whether chords are needed
        sheet = run.load_sheet(required=True, need_chords=plan0.needs_chords())
        n_bars = S.n_bars(sheet)
    plan = make_plan(name, a.set, a.bars, n_bars)
    rec = plan.rec
    run.params = {"recipe": name, "fit": a.fit, "bars": a.bars,
                  "steps": {st.id: {"tool": st.tool, "preset": st.preset, "settings": dict(st.given)} for st in plan.steps}}
    run.title(f"{name}")
    in_info = None
    if in_path is not None:
        if not in_path.is_file():
            raise CreateError(f"can't read {in_path} as audio: " + ("it is a folder" if in_path.is_dir() else "no such file"))
        try:
            in_info = _file_info(in_path)
        except CreateError as e:                                # one sentence and exit 1, like every Workshop command
            raise CreateError(e.message)
        if loudest_sample(in_path) < SILENT:                  # every tool says so for its own input; say it once here, before any step
            raise CreateError(f"{in_path.name} is silent (its loudest sample is under -80 dBFS): there is nothing in it to work on")
    if run.writing and rec["input"].get("required") and in_path is None:
        raise CreateError(f"{name} needs an input file: {rec['input']['text']}")
    say_plan(run, plan, in_path, in_info)
    ref_sec = (in_info[0] / float(in_info[1])) if in_info else (float(S.timemap(sheet).sec(S.total_beats(sheet))) if sheet else 0.0)
    if ref_sec:
        run.say(f"About {estimate_seconds(plan, ref_sec):.0f} s of work per take for {ref_sec:.0f} s of audio on a recent laptop (an estimate).")
    if plan.tails():
        run.say("The reverb and echo steps add a tail, so the result is longer than the input unless you add --fit source.")
    if rec["input"]["kind"] == "none" and in_path is not None:
        run.warn("this recipe makes its own sound from the lead sheet: the input is used only as the loudness to sit under")
    # report-only: name what would be written
    if run.report_only:
        stem = in_path.stem if in_path else name
        for take in run.take_numbers():
            for k, st in enumerate(plan.steps, 1):
                run.write_text(f"take{take}-step{k}-{st.id}.txt", "", take=take, step=st.id, encoding="utf-8")
            run.write_wav(f"{stem}-{name}-take{take}.wav" if in_path else f"{name}-take{take}.wav", np.zeros((1, 2), np.float32), 44100,
                          take=take, seconds=round(ref_sec, 2))
            run.write_json(f"take{take}-plan.json", {}, take=take)
        return run.finish({"recipe": name, "plan": _plan_json(plan), "run": False})
    # ---- run
    ctx = Ctx(sheet, run.sheet_path, in_path, run.seed, 1, run.date, run.draft)
    stem = in_path.stem if in_path else name
    failed = None
    finals = []
    for take in run.take_numbers():
        seed = run.seed if take == 1 else (R.take_seed(run.seed, take) & 0x7FFFFFFF)
        ctx.seed, ctx.take = seed, take
        run.say(f"Take {take} (seed {seed}):")
        outs, err = run_chain(run, plan, ctx, in_path, take, seed)
        for o in outs:
            run.say(_step_line(o))
            for nt in o.notes:
                run.warn(f"take {take} step {o.k} ({o.step.id}): {nt}")
        if err:
            failed = err
            run.warn(err)
            kept = [o for o in outs if o.audio is not None or o.midi is not None]
            run.say(f"  The chain stopped. Kept from take {take}: " + (", ".join(f"step {o.k} {o.step.id}" for o in kept) or "nothing"))
            _write_plan(run, plan, outs, take, seed, None, err)
            break
        last = [o for o in outs if o.audio is not None][-1]
        y, sr = audio.load(last.audio)
        y = audio.as_stereo(y)
        ref_n = ctx.n if in_path is None else _file_info(in_path)[0]
        if a.fit == "source":
            y, cut = _fit_to(y, sr, int(round(ref_n / float(ctx.sr) * sr)))
            if cut:
                run.say(f"  --fit source: cut {cut / float(sr):.2f} s of tail with a 30 ms fade")
        y, db = hold_peak(y, sr)
        if db:
            run.warn(f"take {take}: the result was turned down {abs(db):.2f} dB to hold the true peak at {TP_CEIL:g} dBTP")
        m = measure(y, sr)
        for p in problems_with(m, f"the result of take {take}"):
            run.warn(p)
        if in_path is not None and rec["input"]["kind"] != "none" and m["lufs"] is not None and m["lufs"] < ctx.reference_lufs() - 12.0:
            run.warn(f"take {take}: the result measures {ctx.reference_lufs() - m['lufs']:.0f} dB quieter than the input ({m['lufs']:.1f} LUFS): "
                     f"a sparse or soft result reads low, so raise it against the song by ear")
        fname = f"{stem}-{name}-take{take}.wav" if in_path else f"{name}-take{take}.wav"
        run.write_wav(fname, y, sr, take=take, seconds=m["seconds"], recipe=name, steps=len(plan.steps))
        run.say(f"  result {fname}: {m['seconds']:.2f} s ({m['samples']} samples), true peak {m['true_peak_db']:.1f} dBTP"
                + (f", {m['lufs']:.1f} LUFS" if m["lufs"] is not None else ""))
        finals.append({"take": take, "file": fname, "measured": m})
        _write_plan(run, plan, outs, take, seed, finals[-1], None)
    run.say("Checked by measurement (lengths, true peak, loudness, silence). Nothing here was judged by ear: listen before you keep any of it.")
    summary = run.finish({"recipe": name, "plan": _plan_json(plan), "run": True, "results": finals, "failed": failed})
    if failed:
        raise CreateError(failed)
    return summary


def _plan_json(plan):
    return [{"id": st.id, "tool": st.tool, "preset": st.preset, "settings": dict(st.given), "available": st.available,
             "why_not": st.why, "note": st.note} for st in plan.steps]


def _write_plan(run, plan, outs, take, seed, final, err):
    steps = []
    for st, o in zip(plan.steps, outs):
        steps.append({"id": st.id, "tool": st.tool, "preset": st.preset, "settings": dict(st.given),
                      "folder": f"take{take}-step{o.k}-{st.id}" + (f"/{o.folder.name}" if o.folder is not None and o.folder.parent.name.startswith("take") else ""),
                      "audio": o.audio.name if o.audio is not None else None, "midi": o.midi.name if o.midi is not None else None,
                      "measured": o.measured, "notes": list(o.notes)})
    run.write_json(f"take{take}-plan.json", {"recipe": plan.name, "take": take, "seed": seed, "steps": steps, "result": final,
                                           "stopped": err}, take=take)


if __name__ == "__main__":
    main()
