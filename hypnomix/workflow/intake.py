"""What the Review's intake (`intake.json` in a scan folder) asks of the mixing tools, as small steady nudges.

The Review view writes `intake.json` into the scan folder (answers, loudness target, kept taste anchors). The tools
that choose a target read it here, only when they are pointed at that folder (`--intake DIR`, or the `--plan SCAN_DIR`
they already take): with no intake nothing here changes anything.

  vocal level   Tucked in / Balanced / Upfront   -> the lead vocal's level against the band: -1.5 / 0 / +1.5 dB
  brightness    Warmer / Natural / Brighter      -> a tonal target tilted by -1 / 0 / +1 dB from the lows to the highs
  loudness                                       -> the loudness target (already anchored toward the person's own range)
  kept taste    levels, pan width, reverb sends  -> an anchor: a default OUTSIDE the person's own range moves half-way
                                                    toward the nearest edge of that range; a default inside is left alone

Nothing here goes past the person's own range, and nothing is applied unless the intake asked for it.
"""
import json
from pathlib import Path

VOCAL_DB = {"tucked": -1.5, "balanced": 0.0, "upfront": 1.5}
TILT_DB = {"warm": -1.0, "neutral": 0.0, "bright": 1.0}
# balance / automix role names for the kinds taste.py counts
ROLE_OF_KIND = {"drums": "drums", "bass": "bass", "keys/guitar/synth": "keys", "strings/other": "pad"}


def load(*sources):
    """The intake.json of the first source that has one: a scan folder, an intake.json path, or None. {} when none."""
    for s in sources:
        if not s or s is True:
            continue
        p = Path(str(s)).expanduser()
        p = p / "intake.json" if p.is_dir() else p
        if p.is_file() and p.name == "intake.json":
            try:
                x = json.loads(p.read_text(encoding="utf-8"))
                return dict(x, _dir=str(p.parent)) if isinstance(x, dict) else {}
            except (OSError, ValueError):
                return {}
    return {}


def from_args(a):
    """The intake a tool was pointed at: --intake DIR, else its --plan SCAN_DIR, else the scan folder `fix` runs it in."""
    out = getattr(a, "out", None)
    only = getattr(a, "only", None)
    fix_dir = Path(out).expanduser().resolve().parents[1] if (only and out) else None
    return load(getattr(a, "intake", None), getattr(a, "plan", None), fix_dir)


def toward_range(default, lo, hi, frac=0.5, limit=None):
    """`default`, unless it is outside [lo, hi]: then `frac` of the way to the nearest edge (never past it)."""
    if lo is None or hi is None or lo > hi or lo <= default <= hi:
        return default
    edge = lo if default < lo else hi
    step = (edge - default) * frac
    if limit is not None:
        step = max(-limit, min(limit, step))
    return round(default + step, 2)


def anchor(i, key, sub=None):
    """(median, lo, hi) of a kept trait, or None."""
    a = (i.get("anchors") or {}).get(key)
    if sub is not None and isinstance(a, dict):
        a = a.get(sub)
    return (a["median"], a["lo"], a["hi"]) if isinstance(a, dict) and {"median", "lo", "hi"} <= set(a) else None


def vocal_offset(i):
    """dB added to the lead vocal's level against the band (the intake's Vocal level answer), 0 when none."""
    v = ((i.get("answers") or {}).get("vocal"))
    return VOCAL_DB.get(v, 0.0)


def role_offsets(i, defaults=None):
    """{balance role: dB}: the vocal answer on lead_vocal, plus kept 'level against the lead vocal' habits for the other
    kinds (`defaults`: {role: level against the lead in the tool's own preset}, moved half-way to the person's range)."""
    out = {}
    v = vocal_offset(i)
    if v:
        out["lead_vocal"] = v
    for kind, role in ROLE_OF_KIND.items():
        a = anchor(i, "level_vs_lead", kind)
        if a and defaults and role in defaults:
            d = toward_range(defaults[role], a[1], a[2], limit=3.0)
            if d != defaults[role]:
                out[role] = round(out.get(role, 0.0) + d - defaults[role], 2)
    return out


def lufs_target(i, default):
    """The intake's loudness target when there is one, else `default`."""
    t = (i.get("targets") or {}).get("lufs")
    return float(t) if isinstance(t, (int, float)) else default


def tilt_for(i):
    return TILT_DB.get((i.get("answers") or {}).get("brightness"), 0.0)


def pan_scale(i, kind, default_width):
    """A factor for a kind's pan position so its width moves toward the person's own range (1.0 when no habit)."""
    a = anchor(i, "pan_width", kind)
    if not a or not default_width:
        return 1.0
    want = toward_range(abs(default_width), a[1], a[2], limit=0.3)
    return round(want / abs(default_width), 3)


def upper_under(i, default):
    """How far upper harmony parts sit under the melody (dB, positive): moved toward the person's own habit."""
    a = anchor(i, "level_vs_lead", "harmony")
    if not a:
        return default
    return round(toward_range(default, -a[2], -a[1], limit=1.0), 2)


def tilted_target_file(i, target):
    """`target` (a tonal target name or .json) tilted by the Brightness answer, written into the scan folder; the path of
    the new file, or `target` itself when there is nothing to tilt (neutral, no scan folder)."""
    db = tilt_for(i)
    if not db or not i.get("_dir"):
        return target
    from hypnomix.ears import tonal
    t = tonal.tilt_target(tonal.load_target(target), db)
    out = Path(i["_dir"]) / "raw" / f"tonal-target (tilt {db:+g}).json"
    from hypnomix.core import atomic as AT  # a master run may read it while another writes it
    AT.write_text(out, json.dumps(t, indent=1), backup=False)
    return str(out)
