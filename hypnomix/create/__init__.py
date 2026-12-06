"""hypnomix create: new parts, textures and effects made from your own song.

This package is the shared foundation of the Workshop tools. Every Workshop command is a small module with
`main(argv=None)` whose docstring is its help; they all stand on the modules below, so they all behave the same way.

    params   Param / PARAMS / PRESETS tables: one table feeds the command line, the app's sliders and the Assistant
    notes    Note, Part, the 12-slots-per-beat grid, bar arithmetic, de-overlap, lock bars, JSON
    timemap  TimeMap: beats <-> seconds through a real tempo map (constant, ramps, steps, per-bar times)
    smf      a hand-written Standard MIDI File writer and reader
    sheet    the LEAD SHEET (sheet.json): bars, tempo map, key, chords, sections, feel, hits, vocal phrases
    rng      one random stream per (seed, take, bar, role): one bar can be re-rolled while the others stay
    synth    audition sketches of a Part (drums, bass, pad, keys, pluck, lead, voice), made by hypnomix itself
    audio    load / save, fractional placement, loudness match, true-peak guard, stretch, pitch, slices, feedback
    out      the standard options, the Run object (report first), take folders, manifest and provenance files

The rules every Workshop tool keeps (they are what makes the tools safe to try):

  * REPORT FIRST. With no --out a command prints what it would make and writes nothing. --out DIR writes NEW files
    only, in DIR/<command>-<n>/; it never writes in place and never overwrites a file.
  * MADE BY RULE. Everything is a function of (lead sheet, parameters, seed). Same seed, same bytes. There is no
    neural model, no downloaded loop or sample, nothing leaves the computer; every output says so in its
    NAME.prov.json file ("made by rule, no AI model").
  * HUMAN FEEL IS MEASURED. Timing and velocity habits come only from what was measured in the person's own song
    (the lead sheet's `feel`), plus a little white jitter capped at the song's own looseness. Parts the person
    played are never quantised. Correlated timing drift (1/f, fractional noise, autoregressive) is NEVER generated
    (a patent covers it). Without a measured feel, small stated defaults are used and the report says so.
  * MUSIC IS IN BEATS (quarter notes), never seconds; expressive offsets are in milliseconds and are turned into
    beats with the LOCAL tempo. Bars are numbered from 1, the way the chart prints them and the way --lock is typed.
  * AUDIO SAFETY. Output true peak at or under -1 dBTP, loudness-matched to the source unless loudness is the
    point, feedback loops capped below 1 with a soft limiter, exact output lengths, equal-power fades at slice
    edges, deterministic.

Errors a person can fix (a bad option, a sheet that is not ready, an output that exists) are `CreateError`, a
SystemExit that carries one plain sentence, so a command ends with that sentence and no traceback.

`lazy_module("scipy.signal")` is a stand-in that imports a heavy library the first time it is used, so `hypnomix <command> -h`
(which only reads a docstring and a table of options) stays well under half a second.
"""
import re
from pathlib import Path

SCHEMA_VERSION = 1          # the lead sheet's "version" field
BACKEND = "made by rule, no AI model"


class CreateError(SystemExit):
    """One plain sentence for the person. Raised for anything they can fix; the command ends with that sentence."""

    def __init__(self, message):
        super().__init__(str(message))
        self.message = str(message)

    def __str__(self):
        return self.message


class _Lazy:
    """A module that is imported the first time one of its names is used (see lazy_module)."""

    def __init__(self, name):
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_mod", None)

    def _load(self):
        mod = object.__getattribute__(self, "_mod")
        if mod is None:
            import importlib
            mod = importlib.import_module(object.__getattribute__(self, "_name"))
            object.__setattr__(self, "_mod", mod)
        return mod

    def __getattr__(self, attr):
        return getattr(self._load(), attr)

    def __repr__(self):
        return f"<lazy module {object.__getattribute__(self, '_name')}>"


def lazy_module(name):
    """`sps = lazy_module("scipy.signal")`: a stand-in that imports the module on first use. A command's -h only reads the
    module's docstring and options, so a heavy library (scipy.signal takes 0.4 s to load) is not paid for until the command
    really works. Use it for a module-level `import` of a library that only the work needs."""
    return _Lazy(name)


def version():
    """The hypnomix version (the pyproject.toml beside the package in a checkout, else the installed metadata)."""
    try:
        f = Path(__file__).resolve().parents[2] / "pyproject.toml"
        if f.exists():
            text = f.read_text(encoding="utf-8")
            m = re.search(r'^version = "([^"]+)"', text, re.M)
            if m and re.search(r'^name = "hypnomix"', text, re.M):
                return m.group(1)
    except OSError:
        pass
    try:
        from importlib.metadata import version as _v
        return _v("hypnomix")
    except Exception:
        return "0"
