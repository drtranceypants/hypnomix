"""Parameter tables: one declaration feeds the command line, the app's sliders and the Assistant.

A Workshop tool declares what it can be asked in two plain dicts at the top of its module:

    from hypnomix.create.params import Param

    PARAMS = {
        "density": Param(0.5, 0.0, 1.0, 0.05, "float", "how busy the part is (0 sparse, 1 busy)"),
        "octave":  Param(3, 1, 6, 1, "int", "the octave the part sits in"),
        "style":   Param("steady", kind="choice", choices=("steady", "pushed"), help="how the part moves"),
        "ghosts":  Param(True, kind="bool", help="add quiet ghost notes"),
    }
    PRESETS = {
        "sparse": {"density": 0.2, "ghosts": False, "_desc": "few notes, no ghosts"},
    }

and in main():

    ap = argparse.ArgumentParser(prog="hypnomix drums", description=__doc__, ...)
    out.common_args(ap)
    params.add_args(ap, PARAMS, PRESETS)             # --density, --octave, --style, --ghosts/--no-ghosts, --preset
    a = ap.parse_args(argv)
    values = params.resolve(a, PARAMS, PRESETS)      # a dict of final values; .clipped lists what was out of range

Param(default, min=None, max=None, step=None, kind="float", help="", choices=None, unit="")
    kind     "float", "int", "bool", "choice" or "str" (kind="auto" picks float/int/bool/str from the default)
    min/max  the allowed range (float and int). An out-of-range value is CLIPPED and REPORTED, never ignored.
    step     the slider's step in an interface; the command line accepts any value in range. An int is rounded.
    unit     "ms", "dB", "beats"... shown after the value in help and in an interface

Presets fill ONLY what the person left alone (follows hypnomix/studio/alignopts.py): an option given on the command
line always wins over the preset. A preset dict may carry "_desc": one line saying what it is for (not a parameter).
Preset names and values are checked by `check_tables`, which every tool's tests call.

Functions
    add_args(parser, PARAMS, PRESETS=None, group=None)    build the options (name with "_" -> "--name-with-dashes")
    resolve(args, PARAMS, PRESETS=None, preset=None)      -> Resolved (dict): final values, clipped, reported
    describe(PARAMS, PRESETS=None)                        -> JSON-able list for the app and the Assistant
    describe_presets(PRESETS)                             -> JSON-able list of {name, desc, values}
    check_tables(PARAMS, PRESETS)                         -> list of problems (empty = the tables are sound)
    from_dict(values, PARAMS, PRESETS=None, preset=None)  the same as resolve, for values that arrive as a dict (JSON)

`resolve` returns a `Resolved`: a dict of every parameter's final value, plus
    .clipped   plain sentences, one per value that was out of range ("density 1.7 is above 1, used 1")
    .given     the names the person set themselves
    .preset    the preset used (or "")
    .from_preset  {name: value} of what the preset filled in
    .report()  the lines a command prints under "Settings" (values, what the preset set, what was clipped)
Unknown preset names and values that are not of the right kind end the command with one plain sentence.
"""
import argparse
import re

from hypnomix.create import CreateError

KINDS = ("float", "int", "bool", "choice", "str")
_NO_PRESET = "_desc"
# names presets had before 2.3.0: a saved command that still says one of them gets the same preset
OLD_PRESET_NAMES = {
    "bon-iver-op1": "tape-cuts", "bon-iver-varispeed": "tape-varispeed", "bon-iver-micro-glitch": "micro-glitch",
    "33-god-prism-cloud": "prism-cloud", "april-base-redline": "redline-tape", "22-over-soon-varispeed": "varispeed-reel",
}


class Param:
    """One tunable value. See the module docstring."""

    def __init__(self, default, min=None, max=None, step=None, kind="auto", help="", choices=None, unit=""):
        if kind == "auto":
            kind = ("bool" if isinstance(default, bool) else "int" if isinstance(default, int)
                    else "float" if isinstance(default, float) else "choice" if choices else "str")
        if kind not in KINDS:
            raise ValueError(f"Param kind {kind!r} is not one of {KINDS}")
        if kind == "choice" and not choices:
            raise ValueError("a choice Param needs choices=(...)")
        self.default, self.min, self.max, self.step = default, min, max, step
        self.kind, self.help, self.unit = kind, help, unit
        self.choices = tuple(choices) if choices else None

    def __repr__(self):
        return f"Param({self.default!r}, {self.min!r}, {self.max!r}, {self.step!r}, {self.kind!r})"

    def as_json(self, name):
        return {"name": name, "default": self.default, "min": self.min, "max": self.max, "step": self.step,
                "kind": self.kind, "help": self.help, "unit": self.unit,
                "choices": list(self.choices) if self.choices else None}


def option_name(name):
    return "--" + name.replace("_", "-")


def add_args(parser, PARAMS, PRESETS=None, group=None):
    """Add one option per parameter (all default None, so `resolve` knows which the person gave), and `--preset`
    when PRESETS is given. `group` is the title of an argparse group to put them in."""
    tgt = parser.add_argument_group(group) if group else parser
    for name, p in PARAMS.items():
        flag = option_name(name)
        unit = f" {p.unit}" if p.unit else ""
        rng = ""
        if p.kind in ("float", "int") and (p.min is not None or p.max is not None):
            rng = f", {_num(p.min) if p.min is not None else '...'} to {_num(p.max) if p.max is not None else '...'}{unit}"
        text = f"{p.help} (default {_show(p.default)}{unit if p.kind in ('float', 'int') else ''}{rng})"
        text = text.replace("%", "%%")
        if p.kind == "bool":
            tgt.add_argument(flag, dest=name, action=argparse.BooleanOptionalAction, default=None, help=text)
        elif p.kind == "choice":
            tgt.add_argument(flag, dest=name, default=None, choices=list(p.choices), help=text)
        elif p.kind == "int":
            tgt.add_argument(flag, dest=name, type=_to_number, default=None, metavar="N", help=text)
        elif p.kind == "float":
            tgt.add_argument(flag, dest=name, type=_to_number, default=None, metavar="X", help=text)
        else:
            tgt.add_argument(flag, dest=name, default=None, metavar="TEXT", help=text)
    if PRESETS:
        lines = []
        for k, v in PRESETS.items():
            lines.append(f"{k}" + (f" ({v['_desc']})" if v.get(_NO_PRESET) else ""))
        tgt.add_argument("--preset", default=None, metavar="NAME",
                         help=("a starting point; anything you set yourself wins. One of: " + "; ".join(lines)).replace("%", "%%"))
    return parser


def _to_number(s):
    try:
        return float(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{s!r} is not a number")


def _num(v):
    return f"{v:g}" if isinstance(v, float) else str(v)


def _show(v):
    if isinstance(v, bool):
        return "on" if v else "off"
    return _num(v) if isinstance(v, (int, float)) else str(v)


class Resolved(dict):
    """The final values of a tool's parameters (see the module docstring). Behaves as a plain dict."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.clipped, self.given, self.preset, self.from_preset = [], set(), "", {}
        self._params = {}

    def report(self, only=None):
        """Plain lines: each value, where it came from, and what had to be clipped."""
        lines = []
        for k, v in self.items():
            if only and k not in only:
                continue
            p = self._params.get(k)
            unit = f" {p.unit}" if p is not None and p.unit and p.kind in ("float", "int") else ""
            how = "you set" if k in self.given else (f"preset {self.preset}" if k in self.from_preset else "default")
            lines.append(f"  {k} = {_show(v)}{unit}  ({how})")
        for c in self.clipped:
            lines.append(f"  note: {c}")
        return lines


def _given(args, name):
    if isinstance(args, dict):
        return args.get(name)
    return getattr(args, name, None)


def _coerce(name, p, v):
    """One value to the Param's kind; raises CreateError with one sentence when it cannot be."""
    flag = option_name(name)
    if p.kind == "bool":
        if isinstance(v, str):
            s = v.strip().lower()
            if s in ("1", "true", "yes", "on"):
                return True
            if s in ("0", "false", "no", "off"):
                return False
            raise CreateError(f"{flag} wants on or off, not {v!r}")
        return bool(v)
    if p.kind == "choice":
        if v not in p.choices:
            raise CreateError(f"{flag} must be one of {', '.join(map(str, p.choices))}, not {v!r}")
        return v
    if p.kind == "str":
        return str(v)
    if isinstance(v, bool):
        v = int(v)
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise CreateError(f"{flag} wants a number, not {v!r}")
    if x != x or x in (float("inf"), float("-inf")):
        raise CreateError(f"{flag} wants a number, not {v!r}")
    return x


def _clip(name, p, x, clipped):
    if p.kind not in ("float", "int"):
        return x
    unit = f" {p.unit}" if p.unit else ""
    if p.min is not None and x < p.min:
        clipped.append(f"{name} {_num(x)}{unit} is below {_num(p.min)}{unit}, used {_num(p.min)}{unit}")
        x = float(p.min)
    elif p.max is not None and x > p.max:
        clipped.append(f"{name} {_num(x)}{unit} is above {_num(p.max)}{unit}, used {_num(p.max)}{unit}")
        x = float(p.max)
    return x


def resolve(args, PARAMS, PRESETS=None, preset=None):
    """Final values: what the person gave (clipped into range and reported), else the preset's, else the default.
    `args` is an argparse Namespace or a dict; `preset` overrides args.preset."""
    PRESETS = PRESETS or {}
    name = preset if preset is not None else _given(args, "preset")
    if name and name not in PRESETS:
        name = OLD_PRESET_NAMES.get(name, name)
    if name and name not in PRESETS:
        raise CreateError(f"unknown preset {name!r}: one of {', '.join(PRESETS) or 'none'}")
    out = Resolved()
    out.preset = name or ""
    out._params = dict(PARAMS)
    chosen = PRESETS.get(name, {}) if name else {}
    for k in chosen:
        if k != _NO_PRESET and k not in PARAMS:
            raise CreateError(f"preset {name!r} sets {k!r}, which is not a parameter of this command")
    for k, p in PARAMS.items():
        v = _given(args, k)
        if v is not None:
            out.given.add(k)
        elif k in chosen:
            v = chosen[k]
            out.from_preset[k] = v
        else:
            v = p.default
        x = _coerce(k, p, v)
        x = _clip(k, p, x, out.clipped)
        if p.kind == "int":
            x = int(round(x))
        elif p.kind == "float":
            x = float(x)
        out[k] = x
    for k in list(out.from_preset):
        out.from_preset[k] = out[k]
    return out


def from_dict(values, PARAMS, PRESETS=None, preset=None):
    """`resolve` for values that arrive as a dict (the app, the Assistant, a JSON file). Unknown names are an error."""
    unknown = [k for k in (values or {}) if k not in PARAMS and k != "preset"]
    if unknown:
        raise CreateError(f"unknown setting{'s' if len(unknown) > 1 else ''}: {', '.join(sorted(unknown))}")
    return resolve(dict(values or {}), PARAMS, PRESETS, preset)


def describe(PARAMS, PRESETS=None):
    """A JSON-able list, one dict per parameter: name, default, min, max, step, kind, help, unit, choices."""
    return [p.as_json(k) for k, p in PARAMS.items()]


def describe_presets(PRESETS):
    return [{"name": k, "desc": v.get(_NO_PRESET, ""), "values": {a: b for a, b in v.items() if a != _NO_PRESET}}
            for k, v in (PRESETS or {}).items()]


def check_tables(PARAMS, PRESETS=None):
    """Problems in a tool's tables (for its tests): a default outside its range, a preset naming a parameter that
    does not exist or holding a value out of range, a missing help line. [] = sound."""
    bad = []
    for k, p in PARAMS.items():
        if not re.match(r"^[a-z][a-z0-9_]*$", k):
            bad.append(f"parameter name {k!r} must be lower case letters, digits and _")
        if not p.help:
            bad.append(f"{k}: no help text")
        if p.kind in ("float", "int"):
            if p.min is not None and p.default < p.min or p.max is not None and p.default > p.max:
                bad.append(f"{k}: the default {p.default} is outside {p.min}..{p.max}")
            if p.min is not None and p.max is not None and p.min >= p.max:
                bad.append(f"{k}: min {p.min} is not below max {p.max}")
        if p.kind == "choice" and p.default not in p.choices:
            bad.append(f"{k}: the default {p.default!r} is not one of the choices")
    for name, pr in (PRESETS or {}).items():
        for k, v in pr.items():
            if k == _NO_PRESET:
                continue
            if k not in PARAMS:
                bad.append(f"preset {name}: {k!r} is not a parameter")
                continue
            try:
                r = Resolved()
                x = _coerce(k, PARAMS[k], v)
                _clip(k, PARAMS[k], x, r.clipped)
                if r.clipped:
                    bad.append(f"preset {name}: " + r.clipped[0])
            except CreateError as e:
                bad.append(f"preset {name}: {e}")
    return bad
