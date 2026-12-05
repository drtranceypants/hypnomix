"""hypnomix drums: a drum part that fits the song's grid, feel and sections, as MIDI takes to choose from.

Usage
  hypnomix drums --style "half-time" --bpm 84 --bars 16                    a drum part from nothing (report only)
  hypnomix drums --sheet sheet.json --style "boom bap" --out takes         a part that follows your song's sections
  hypnomix drums --sheet sheet.json --around --out takes                   only what your own drums leave free
  hypnomix drums --styles                                                  list the styles and what they are

Two modes
  FROM NOTHING (the default). The style is a set of weighted step chances per piece (kick, snare, hats, ...) on the grid
    of twelve steps to the beat, not one fixed pattern: a 9 is always played (the backbone), the lower weights are played
    now and then, so every take differs, and with --vary a section's groove changes every few bars instead of looping. With --sheet it follows the song: the
    bar lengths and tempo map, the energy of each section (a quiet intro drops to hats, a chorus opens up) and the feel
    measured from the song's own players. Without a sheet give --bpm, --bars, --meter and --form.
  AROUND (--around). Reads the drum hits in the sheet and adds only what the song leaves free: a shaker or tambourine
    layer, claps on the backbeat, quiet ghost notes between the song's own snares, and fills into the section changes.
    A note that would land within 30 ms of a hit the song already has is dropped, so nothing is ever doubled.

What it makes (each take is a different draw from the same style)
  take-N.mid          the drum part (General MIDI drum notes, channel 10), editable in any DAW
  take-N-sketch.wav   a plain synthesised sketch of it (made by hypnomix, labelled a sketch), true peak at or under -1 dBTP
  The report shows a bar-by-bar step grid of each take (X hard, x medium, o soft) and counts per piece.

So that a bass (hypnomix part --role bass) can sit on THESE kicks. The lead sheet only knows the song's kicks once they have been
  measured: a sheet made from nothing has none, and the bass then plays rhythm cells instead of locking to a kick. To give the
  sheet the kicks of a take you chose, run  hypnomix feel take-N.mid --sheet SHEET --out DIR  and use the new sheet.json it writes
  (for a recording: hypnomix feel DRUMS.wav --sheet SHEET, or hypnomix leadsheet SONG, which finds them itself). The report of
  a drums run that starts from nothing ends with this line too.
  Without --out nothing is written: it prints what it would make. --out DIR writes NEW files in DIR/drums-<n>/ only.

Controls
  --style         one of the styles (--styles lists them); auto picks the first that fits the song's bar length
  --density       how busy: 0 sparse, 1 busy. The 9s stay; the lower chances rise or fall with it
  --syncopation   0.5 plays the style as written; lower straightens it, higher pushes extras onto the off-beats
  --ghosts        quiet snare notes between the backbeats (0 none)
  --fills         none, sections (the last beats before each section change), every4 or every8 bars; --fill-length in beats
  --swing         auto (the swing your song's players showed, else the style's own), or 0.5 to 0.75 (0.5 straight, 0.667 triplet)
  --kit           which pieces play, e.g. kick,snare,hat,toms,crash (default: the style's own)
  --euclid        an even spread instead of the style for chosen pieces, e.g. "kick=3,8; hat=7,16" (K hits over N steps of the
                  bar, an optional third number turns it)
  --vary N        every Nth bar of a section is drawn again, so the groove breathes (0 loops the groove)
  --follow        how closely the part follows the sheet's section energy (0 ignores it, 1 follows it)
  --layers        for --around: shaker, tambourine, clap, ghosts, fills
  Standard options: --out, --seed, --takes, --lock (bars kept from the previous take in --out), --json, --sheet, --draft.

Feel. Where the sheet measured your players, each piece takes its slot-by-slot timing habit, swing and velocity habit,
plus a little white jitter never larger than the song's own looseness. Where nothing was measured it uses small stated
defaults (every offset 0, 3 ms of jitter) and says so. There is no correlated timing drift and nothing is quantised.

What it never does: write over a file, change your session, use a model or a downloaded sample, or double a hit of
yours (in --around). It reads the sheet, and with --lock the previous take's MIDI in --out. It checks by measurement (note counts, bar lengths, positions); whether
a take sounds good is for your ears.
"""
import json
import math
import re
from pathlib import Path

import numpy as np

from hypnomix.create import CreateError, out as O, params as P, rng as R, sheet as S, synth
from hypnomix.create.notes import Note, Part, deoverlap, sort_notes

# The shared feel layer. Imported defensively: where it is missing, the same rules are applied by the local code below.
try:
    from hypnomix.create import humanise as SHARED
except ImportError:                                              # pragma: no cover - the module ships with the package
    SHARED = None
try:
    from hypnomix.create import feel as _FEEL
    SD_CAP_MS = float(_FEEL.SD_CAP_MS)
except (ImportError, AttributeError):                            # pragma: no cover
    SD_CAP_MS = 8.0                                              # the most white scatter any tool adds (standard deviation, ms)

DATA = Path(__file__).with_name("data") / "drum_styles.json"

PITCH = {"kick": 36, "rim": 37, "snare": 38, "clap": 39, "hat": 42, "pedal_hat": 44, "open_hat": 46, "ride": 51,
         "shaker": 70, "tambourine": 54, "cowbell": 56, "crash": 49, "high_tom": 50, "mid_tom": 47, "low_tom": 45}
PATTERN_ORDER = ("kick", "snare", "rim", "clap", "hat", "open_hat", "pedal_hat", "ride", "shaker", "tambourine", "cowbell")
PIECES = PATTERN_ORDER + ("crash", "toms")
TOMS = ("high_tom", "mid_tom", "low_tom")
LENGTH = {"kick": 0.25, "snare": 0.2, "rim": 0.1, "clap": 0.15, "hat": 0.1, "open_hat": 0.5, "pedal_hat": 0.1, "ride": 0.3,
          "shaker": 0.08, "tambourine": 0.1, "cowbell": 0.2, "crash": 2.0, "high_tom": 0.25, "mid_tom": 0.25, "low_tom": 0.3}
BASE_VEL = {"kick": 100, "snare": 100, "rim": 70, "clap": 92, "hat": 72, "open_hat": 80, "pedal_hat": 60, "ride": 78,
            "shaker": 50, "tambourine": 58, "cowbell": 80, "crash": 100, "high_tom": 92, "mid_tom": 92, "low_tom": 96}
# the lowest section energy each piece plays at (a quiet intro drops to hats); a style can change these
GATES = {"kick": 0.35, "snare": 0.35, "rim": 0.35, "clap": 0.45, "hat": 0.0, "open_hat": 0.55, "pedal_hat": 0.0, "ride": 0.5,
         "shaker": 0.25, "tambourine": 0.4, "cowbell": 0.5}
FEEL_ROLE = {"kick": "kick", "snare": "snare", "rim": "snare", "clap": "snare", "high_tom": "snare", "mid_tom": "snare",
             "low_tom": "snare", "hat": "hat", "open_hat": "hat", "pedal_hat": "hat", "ride": "hat", "shaker": "hat",
             "tambourine": "hat", "crash": "other", "cowbell": "other"}
HAT_LIKE = ("hat", "open_hat", "pedal_hat", "ride", "shaker", "tambourine")
BACKBEAT_LIKE = ("snare", "clap", "rim", "tambourine", "pedal_hat")
GAIN, SHIFT = 1.6, 1.4            # how steeply a weight turns into a chance, and how far density moves it
MIN_GAP_S = 0.031                 # --around: nothing within 30 ms of a hit of the song (a hair more, for the file's tick)
JITTER_SHARE = 0.6                # the share of the song's own scatter added as jitter (the shared feel layer's default)
MAX_FEEL_MS = 45.0                # a habit larger than this is a measuring slip, not a feel
LAYERS = ("shaker", "tambourine", "clap", "ghosts", "fills")
AROUND_MIN_ENERGY = 0.2


# ---------------------------------------------------------------- the styles
_STYLES = None


def styles():
    """{name: style dict} read from data/drum_styles.json, in file order. Each style's patterns are text (see the file)."""
    global _STYLES
    if _STYLES is None:
        try:
            raw = json.loads(DATA.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise CreateError(f"can't read the drum styles ({DATA.name}): {e}")
        out = {}
        for s in raw["styles"]:
            out[s["id"]] = s
        _STYLES = out
    return _STYLES


def bar_beats(style):
    num, den = style["meter"]
    return num * 4.0 / den


def bar_slots_of(style):
    return int(round(bar_beats(style) * S.TW))


def clean_pattern(text):
    return re.sub(r"[\s|]", "", text or "")


def pattern_digits(text, step, n_slots):
    """The style text -> an array of weights 0-9 at every slot of a bar of n_slots (tiled or cut to fit)."""
    chars = clean_pattern(text)
    if not chars:
        return np.zeros(n_slots)
    arr = np.zeros(len(chars) * step)
    for i, c in enumerate(chars):
        arr[i * step] = 0 if c == "." else int(c)
    reps = int(math.ceil(n_slots / float(len(arr))))
    return np.tile(arr, reps)[:n_slots]


def _style_names():
    try:
        return tuple(styles())
    except CreateError:
        return ()


PARAMS = {
    "style": P.Param("auto", kind="choice", choices=("auto",) + _style_names(),
                     help="the drum style (--styles lists them); auto picks the first that fits the song's bar length"),
    "around": P.Param(False, kind="bool", help="add only what the song's own drums leave free (needs the sheet's drum hits)"),
    "density": P.Param(0.5, 0.0, 1.0, 0.05, "float", "how busy the part is: 0 sparse, 1 busy (the always-played backbone stays)"),
    "syncopation": P.Param(0.5, 0.0, 1.0, 0.05, "float", "0.5 plays the style as written; lower straightens it, higher pushes extras to the off-beats"),
    "ghosts": P.Param(0.3, 0.0, 1.0, 0.05, "float", "quiet snare notes between the backbeats (0 none)"),
    "fills": P.Param("sections", kind="choice", choices=("none", "sections", "every4", "every8"),
                     help="where fills go: before each section change, or every 4 or 8 bars"),
    "fill_length": P.Param(2.0, 0.5, 8.0, 0.5, "float", "how long a fill is", unit="beats"),
    "swing": P.Param("auto", kind="str", help="auto (the song's own swing, else the style's), or 0.5 straight to 0.75 hard"),
    "kit": P.Param("", kind="str", help="the pieces that play, e.g. kick,snare,hat,toms,crash (default: the style's own)"),
    "euclid": P.Param("", kind="str", help='an even spread for some pieces instead of the style, e.g. "kick=3,8; hat=7,16"'),
    "vary": P.Param(4, 0, 32, 1, "int", "every Nth bar of a section is drawn again so the groove breathes (0 never)", unit="bars"),
    "follow": P.Param(1.0, 0.0, 1.0, 0.05, "float", "how closely the part follows the sections' energy (0 ignores it)"),
    "layers": P.Param("shaker,clap,ghosts,fills", kind="str",
                      help="with --around, the layers to add: shaker, tambourine, clap, ghosts, fills"),
    "bpm": P.Param(0.0, 0.0, 400.0, 1.0, "float", "without --sheet: the tempo (0 takes the middle of the style's usual range)"),
    "bars": P.Param(8, 1, 512, 1, "int", "without --sheet: how many bars"),
    "meter": P.Param("", kind="str", help="without --sheet: the meter, like 4/4 or 7/8 (default: the style's own)"),
    "form": P.Param("", kind="str", help='without --sheet: sections like "intro 4, verse 8, chorus 8" (names set the energy; "chorus 8@0.9" sets it)'),
    "show": P.Param(4, 1, 64, 1, "int", "how many bars of each take the report draws", unit="bars"),
}
PRESETS = {
    "sparse": {"density": 0.2, "ghosts": 0.0, "syncopation": 0.35, "_desc": "few notes, no ghosts: room for a busy song"},
    "steady": {"vary": 0, "fills": "none", "ghosts": 0.0, "_desc": "a plain loop with no fills and no change: a click-like bed"},
    "busy": {"density": 0.8, "ghosts": 0.6, "syncopation": 0.65, "vary": 2, "_desc": "many notes, ghost notes and off-beat pushes"},
}


# ---------------------------------------------------------------- reading the choices
def parse_kit(text):
    """'kick, snare hat' -> a list of pieces (validated), or None for the style's own."""
    if not text or not str(text).strip():
        return None
    out = []
    for w in re.split(r"[,\s]+", str(text).strip().lower().replace("-", "_")):
        if not w:
            continue
        w = {"closed_hat": "hat", "hihat": "hat", "hats": "hat", "tom": "toms", "openhat": "open_hat"}.get(w, w)
        if w not in PIECES:
            raise CreateError(f"--kit: {w!r} is not a piece of the kit (one of: {', '.join(PIECES)})")
        if w not in out:
            out.append(w)
    if not out:
        return None
    return out


def parse_euclid(text):
    """'kick=3,8; hat=7,16,2' -> {piece: (hits K, steps N, turn R)}."""
    if not text or not str(text).strip():
        return {}
    out = {}
    for item in str(text).split(";"):
        item = item.strip()
        if not item:
            continue
        m = re.match(r"^([A-Za-z_\-]+)\s*[=:]\s*(\d+)\s*[,/]\s*(\d+)(?:\s*[,/]\s*(-?\d+))?$", item)
        if not m:
            raise CreateError(f"--euclid: can't read {item!r} (write it like kick=3,8 or hat=7,16,2; pieces are separated by ;)")
        piece = m.group(1).lower().replace("-", "_")
        piece = {"closed_hat": "hat", "hats": "hat"}.get(piece, piece)
        if piece not in PATTERN_ORDER:
            raise CreateError(f"--euclid: {piece!r} is not a piece that plays a pattern (one of: {', '.join(PATTERN_ORDER)})")
        k, n, r = int(m.group(2)), int(m.group(3)), int(m.group(4) or 0)
        if not 1 <= n <= 64:
            raise CreateError(f"--euclid {piece}: the number of steps must be from 1 to 64, not {n}")
        if not 0 <= k <= n:
            raise CreateError(f"--euclid {piece}: {k} hits do not fit in {n} steps")
        out[piece] = (k, n, r)
    return out


def euclid_slots(k, n, r, n_slots):
    """The slots of K hits spread as evenly as possible over N equal steps of a bar of n_slots, turned by r steps."""
    if k <= 0:
        return []
    steps = [i for i in range(n) if ((i - r) % n) * k % n < k]
    return sorted({int(round(i * n_slots / float(n))) % n_slots for i in steps})


def parse_layers(text):
    out = []
    for w in re.split(r"[,\s]+", str(text or "").strip().lower()):
        if not w:
            continue
        w = {"ghost": "ghosts", "fill": "fills", "claps": "clap"}.get(w, w)
        if w not in LAYERS:
            raise CreateError(f"--layers: {w!r} is not a layer (one of: {', '.join(LAYERS)})")
        if w not in out:
            out.append(w)
    return out


def parse_meter(text):
    return S._meter_pair(text)


def choose_style(name, sheet_bpb, meter_pair=None):
    """The style to use. name 'auto' picks the first whose bar length (and meter, when given) fits."""
    st = styles()
    if name != "auto":
        return st[name]
    if meter_pair:
        for s in st.values():
            if tuple(s["meter"]) == tuple(meter_pair):
                return s
        bpb = meter_pair[0] * 4.0 / meter_pair[1]
        for s in st.values():
            if abs(bar_beats(s) - bpb) < 1e-9:
                return s
        raise CreateError(f"no drum style is written in {meter_pair[0]}/{meter_pair[1]}: styles come in "
                          + ", ".join(sorted({f"{s['meter'][0]}/{s['meter'][1]}" for s in st.values()})))
    for s in st.values():
        if abs(bar_beats(s) - sheet_bpb) < 1e-9:
            return s
    raise CreateError(f"no drum style fits a bar of {sheet_bpb:g} beats: pick a --style, or change the sheet's meter")


def swing_for(sheet, style, requested):
    """(swing, where it came from). The off-beat eighth's place in the beat: 0.5 straight. Styles whose grid already holds its
    own swing (triplets, six-eight) take none."""
    text = str(requested).strip().lower()
    if not style.get("swingable", False):
        return 0.5, ("not used: this style's triplets already hold the swing" if style.get("step") == 4
                     else "not used: this style keeps its own grid")
    if text in ("auto", "", "feel"):
        if sheet is not None:
            for role in ("hat", "snare", "kick", "other"):
                rf, measured = S.feel_role(sheet, role)
                if measured:
                    sw = float(rf.get("swing", 0.5))
                    return min(max(sw, 0.5), 0.75), f"measured on the song's {role}"
        return float(style.get("swing", 0.5)), "the style's own"
    try:
        x = float(text)
    except ValueError:
        raise CreateError(f"--swing wants auto or a number from 0.5 to 0.75, not {requested!r}")
    if not 0.5 <= x <= 0.75:
        raise CreateError(f"--swing {x:g} is outside 0.5 (straight) to 0.75")
    return x, "you set"


# ---------------------------------------------------------------- the context of one run
class Ctx:
    """Everything a take is made from: the sheet, the style, the choices and the bar-by-bar plan. Built once per run."""

    def __init__(self):
        self.notes = []              # plain sentences for the report

    def say(self, text):
        if text not in self.notes:
            self.notes.append(text)


def _gate(ctx, piece):
    g = ctx.style.get("gates", {}).get(piece)
    if g:
        return float(g[0]), float(g[1])
    return GATES.get(piece, 0.0), 1.01


def derive_digits(ctx, piece, n_slots):
    """The weights of a piece the person put in --kit although the style has no pattern for it."""
    st = ctx.style
    pat = st["patterns"]
    step = st["step"]
    d = lambda p: pattern_digits(pat[p], step, n_slots)
    idx = np.arange(n_slots)
    if piece in BACKBEAT_LIKE:
        if st["backbeat"] in pat:
            return d(st["backbeat"])
    elif piece in ("hat", "ride"):
        for p in ("hat", "ride"):
            if p in pat:
                return d(p)
        return np.where(idx % 6 == 0, 9.0, 0.0)
    elif piece == "open_hat":
        return np.where(idx % 12 == 6, 3.0, 0.0)
    elif piece == "shaker":
        return np.where(idx % 12 == 0, 4.0, np.where(idx % 6 == 0, 7.0, np.where(idx % 3 == 0, 6.0, 0.0)))
    elif piece == "kick":
        out = np.zeros(n_slots)
        out[0] = 9
        mid = (n_slots // 2) // S.TW * S.TW
        if mid:
            out[mid] = 5
        return out
    return np.zeros(n_slots)


def piece_digits(ctx, piece, n_slots):
    pat = ctx.style["patterns"]
    if piece in pat:
        return pattern_digits(pat[piece], ctx.style["step"], n_slots)
    if ctx.kit_given:
        return derive_digits(ctx, piece, n_slots)
    return np.zeros(n_slots)


def build(sheet, values, seed=1, around=None, tm=None, notes=None):
    """Make the context: choose the style, the kit, the swing, and plan every bar (energy, fills, crashes, variation)."""
    v = values
    ctx = Ctx()
    ctx.notes = notes if notes is not None else []
    ctx.sheet, ctx.v, ctx.seed = sheet, v, int(seed)
    ctx.around = bool(v["around"] if around is None else around)
    ctx.tm = tm if tm is not None else S.timemap(sheet)
    ctx.grid = S.grid(sheet)
    n_bars = len(sheet["bars"])
    first_bpb = sheet["bars"][0]["beats"]
    meter_pair = tuple(sheet["meter"]) if sheet.get("meter") else None
    ctx.style = choose_style(v["style"], first_bpb, meter_pair if meter_pair and abs(meter_pair[0] * 4.0 / meter_pair[1] - first_bpb) < 1e-9 else None)
    st = ctx.style
    bpb_style = bar_beats(st)
    lens = sorted({round(b["beats"], 6) for b in sheet["bars"]})
    if not any(abs(x - bpb_style) < 1e-6 for x in lens):
        raise CreateError(f"the style {st['id']!r} is in {st['meter'][0]}/{st['meter'][1]} ({bpb_style:g} beats a bar) but the song's "
                          f"bars are {', '.join(f'{x:g}' for x in lens)} beats: pick a style in the song's meter (--styles)")
    if len(lens) > 1 or abs(lens[0] - bpb_style) > 1e-6:
        ctx.say(f"some bars are not {bpb_style:g} beats long like the style: its pattern is cut or repeated to fit those bars")
    sheet_meter = tuple(sheet.get("meter") or (4, 4))
    if sheet_meter != tuple(st["meter"]) and abs(sheet_meter[0] * 4.0 / sheet_meter[1] - bpb_style) < 1e-9:
        ctx.say(f"the style is written in {st['meter'][0]}/{st['meter'][1]} but the sheet says {sheet_meter[0]}/{sheet_meter[1]}: played as written")
    ctx.meter = sheet_meter
    # the kit
    kit = parse_kit(v["kit"])
    ctx.kit_given = kit is not None
    ctx.euclid = {} if ctx.around else parse_euclid(v["euclid"])
    if ctx.around and str(v["euclid"]).strip():
        ctx.say("--euclid is for a part made from nothing: it was ignored with --around")
    if kit is None:
        kit = list(PIECES) if ctx.around else list(st["kit"])
    for p in ctx.euclid:
        if p not in kit:
            kit.append(p)
    ctx.kit = set(kit)
    if not ctx.kit:
        raise CreateError("--kit left no piece to play")
    # the swing
    ctx.swing, ctx.swing_src = swing_for(sheet, st, v["swing"])
    ctx.layers = parse_layers(v["layers"]) if ctx.around else []
    # which pieces play patterns
    ctx.pieces = [p for p in PATTERN_ORDER if p in ctx.kit and (p in st["patterns"] or p in ctx.euclid or ctx.kit_given)]
    ctx.has_toms = "toms" in ctx.kit
    ctx.jitter_share = JITTER_SHARE
    ctx.profile = None
    if SHARED is not None and hasattr(SHARED, "profile_of"):
        try:
            ctx.profile = SHARED.profile_of(sheet)
            ctx.jitter_share = float(getattr(SHARED, "DEFAULT_AMOUNTS", {}).get("jitter", JITTER_SHARE))
        except (AttributeError, TypeError, ValueError, CreateError):
            ctx.profile = None
    ctx.feel = _FeelBook(sheet, ctx.jitter_share)
    for role, (rf, measured, _) in ctx.feel.roles.items():
        big = max([abs(x) for x in (rf.get("slot_offset_ms") or [0.0])] or [0.0])
        if measured and big > MAX_FEEL_MS:
            ctx.say(f"the song's {role} habit reaches {big:g} ms, which looks like a measuring slip: it is held to {MAX_FEEL_MS:g} ms")
    ctx.plan = make_plan(ctx, n_bars)
    ctx.fill_bars = [bp["bar"] for bp in ctx.plan if bp["fill"] is not None]
    return ctx


def make_plan(ctx, n_bars):
    v, sheet, st = ctx.v, ctx.sheet, ctx.style
    sec_of = {}
    for s in sheet["sections"]:
        for b in range(s["bar0"], s["bar1"] + 1):
            sec_of.setdefault(b, s)
    if v["fills"] == "sections" and not sheet["sections"] and n_bars > 1:
        ctx.say("the sheet has no sections, so there are no section changes to put fills before")
    step = int(st.get("fill_step", 3))
    snare_like, _, toms = _fill_pieces(ctx)
    can_fill = ctx.can_fill = bool(snare_like or toms)
    if v["fills"] != "none" and not can_fill:
        ctx.say("fills were asked for but the kit has no snare, clap, rim or toms to fill with: none are made (add one with --kit)")
    plan, prev_fill = [], False
    follow = v["follow"]
    for b in sheet["bars"]:
        n = b["n"]
        beats = float(b["beats"])
        slots_n = int(round(beats * S.TW))
        sec = sec_of.get(n)
        sec0 = sec["bar0"] if sec else 1
        k = n - sec0
        energy = float(b.get("energy", 0.5))
        e_use = 0.5 + follow * (energy - 0.5)
        variation = v["vary"] > 0 and (k + 1) % v["vary"] == 0
        d_eff = min(1.0, max(0.0, v["density"] + follow * (energy - 0.5) * 0.6 + (0.2 if variation else 0.0)))
        mode = v["fills"] if can_fill else "none"
        is_fill = ((mode == "sections" and sec is not None and n == sec["bar1"] and n < n_bars)
                   or (mode == "every4" and n % 4 == 0 and n < n_bars) or (mode == "every8" and n % 8 == 0 and n < n_bars))
        fill = None
        if is_fill:
            length = min(float(v["fill_length"]), beats)
            steps = max(2, int(round(length * S.TW / step)))
            if steps * step > slots_n:
                steps = slots_n // step
            if steps >= 2:
                fill = {"start": slots_n - steps * step, "steps": steps, "step": step}
        active = set()
        for p in ctx.pieces:
            lo, hi = _gate(ctx, p)
            if lo - 1e-9 <= e_use < hi:
                active.add(p)
        if not active and ctx.pieces:
            low = min(ctx.pieces, key=lambda p: (_gate(ctx, p)[0], PATTERN_ORDER.index(p)))
            active.add(low)
        crash = bool(prev_fill and sec is not None and sec0 == n and n > 1 and energy >= 0.5 and "crash" in ctx.kit)
        plan.append({"bar": n, "beats": beats, "slots": slots_n, "energy": energy, "e_use": e_use, "d_eff": d_eff,
                     "sc": 0.8 + 0.4 * e_use, "variation": variation, "key_bar": n if variation else sec0, "fill": fill,
                     "active": active, "crash": crash, "section": sec["id"] if sec else ""})
        prev_fill = fill is not None
    return plan


# ---------------------------------------------------------------- one bar of a style
def _accent(piece, slot):
    if piece not in HAT_LIKE:
        return 0
    if slot % 12 == 0:
        return 7
    if slot % 6 == 0:
        return 0
    if slot % 4 == 0:
        return -4
    return -9


def _vel(ctx, piece, slot, w, sc):
    base = ctx.style.get("vel", {}).get(piece, BASE_VEL.get(piece, 90))
    return int(round(min(127, max(14, base * (0.84 + 0.16 * w) * sc + _accent(piece, slot)))))


def _chance(w, anchor, d):
    """The chance a weight (0-1) is played at density d. An anchor (9) is always played."""
    p = np.clip((w - 0.5) * GAIN + 0.5 + (d - 0.5) * SHIFT, 0.0, 1.0)
    return np.where(anchor, 1.0, p)


def _syncopate(w, anchor, slots, s):
    delta = s - 0.5
    off = (slots % S.TW) != 0
    factor = np.where(off, 1.0 + 1.2 * delta, 1.0 - 0.8 * delta)
    return np.where(anchor, w, np.clip(w * factor, 0.0, 0.95))


def _rec(slot, piece, vel, tag="", pitch=None):
    return {"slot": int(slot), "piece": piece, "pitch": pitch if pitch is not None else PITCH[piece], "vel": int(vel), "tag": tag}


def gen_bar(ctx, bp, take):
    """The notes of one bar from nothing: [{slot, piece, pitch, vel, tag}]. Everything random comes from rng(seed, take, bar, role)."""
    v, st = ctx.v, ctx.style
    n_slots = bp["slots"]
    idx = np.arange(n_slots)
    recs = []
    for piece in ctx.pieces:
        if piece not in bp["active"]:
            continue
        if piece in ctx.euclid:
            k, n, r = ctx.euclid[piece]
            for s in euclid_slots(k, n, r, n_slots):
                recs.append(_rec(s, piece, _vel(ctx, piece, s, 1.0 if s % S.TW == 0 else 0.8, bp["sc"])))
            continue
        digits = piece_digits(ctx, piece, n_slots)
        if not digits.any():
            continue
        anchor = digits >= 9
        w = _syncopate(digits / 9.0, anchor, idx, v["syncopation"])
        p = _chance(w, anchor, bp["d_eff"])
        u = R.rng(ctx.seed, take, bp["key_bar"], "groove-" + piece).random(n_slots)
        for s in np.nonzero((u < p) & (digits > 0))[0]:
            recs.append(_rec(s, piece, _vel(ctx, piece, int(s), float(w[s]), bp["sc"])))
    open_slots = {r["slot"] for r in recs if r["piece"] == "open_hat"}
    recs = [r for r in recs if not (r["piece"] == "hat" and r["slot"] in open_slots)]
    ghost_piece = "snare" if "snare" in st["patterns"] and "snare" in ctx.kit and "snare" in bp["active"] else None
    if ghost_piece and v["ghosts"] > 0 and clean_pattern(st.get("ghost")):
        gd = pattern_digits(st["ghost"], st["step"], n_slots)
        used = {r["slot"] for r in recs if r["piece"] in ("snare", "rim", "clap")}
        g = R.rng(ctx.seed, take, bp["bar"], "ghost")
        u, uv = g.random(n_slots), g.random(n_slots)
        p = np.clip(gd / 9.0 * 2.0 * v["ghosts"], 0.0, 1.0)
        for s in np.nonzero((u < p) & (gd > 0))[0]:
            if int(s) not in used:
                recs.append(_rec(s, "snare", int(round((22 + 16 * uv[s]) * bp["sc"])), "ghost"))
    if bp["fill"] is not None:
        recs = _apply_fill(ctx, bp, recs, take)
    if bp["crash"]:
        recs.append(_rec(0, "crash", min(127, int(round(100 * bp["sc"]))), "crash"))
    return recs


def _fill_pieces(ctx):
    snare = next((p for p in ("snare", "clap", "rim") if p in ctx.kit), None)
    return snare, ("kick" if "kick" in ctx.kit else None), (TOMS if ctx.has_toms else ())


def _fill_sequence(ctx, bp, take):
    """[(slot, piece, pitch-name, vel)] of a fill, or [] when the kit has nothing to fill with."""
    f = bp["fill"]
    n, step, start = f["steps"], f["step"], f["start"]
    snare, kick, toms = _fill_pieces(ctx)
    kinds = []
    if snare:
        kinds += ["roll", "sparse"]
    if toms:
        kinds += ["toms", "toms", "mixed"]
    if snare and kick:
        kinds += ["snare-kick"]
    if not kinds:
        return []
    g = R.rng(ctx.seed, take, bp["bar"], "fill")
    kind = kinds[int(g.integers(len(kinds)))]
    keep = g.random(n)
    seq = []
    for i in range(n):
        ramp = 0.62 + 0.38 * (i / float(n - 1))
        if kind == "roll":
            piece = snare
        elif kind == "toms":
            piece = toms[min(2, (i * 3) // n)]
        elif kind == "mixed":
            piece = snare if (i < n // 2 and snare) else toms[min(2, ((i - n // 2) * 3) // max(1, n - n // 2))]
        elif kind == "snare-kick":
            piece = snare if i % 2 == 0 else kick
        else:
            if keep[i] > 0.55 and i not in (0, n - 1):
                continue
            piece = snare if snare else toms[min(2, (i * 3) // n)]
        vel = min(127, int(round(100 * bp["sc"] * ramp)))
        seq.append((start + i * step, piece, vel))
    return seq


def _apply_fill(ctx, bp, recs, take):
    seq = _fill_sequence(ctx, bp, take)
    if not seq:
        ctx.say("a fill was planned but the kit has no snare, clap, rim or toms to fill with")
        bp["fill"] = None
        return recs
    start = bp["fill"]["start"]
    recs = [r for r in recs if r["slot"] < start]
    for slot, piece, vel in seq:
        recs.append(_rec(slot, piece, vel, "fill"))
    return recs


# ---------------------------------------------------------------- around a song
def song_hits(ctx):
    """The song's own hits: sorted played times (seconds) of every hit of every role, and the bars that have a snare."""
    sheet, tm = ctx.sheet, ctx.tm
    allh = S.hits(sheet)
    times = np.sort(np.array([float(tm.sec(h["beat"])) + float(h.get("offset_ms", 0.0)) / 1000.0 for h in allh])) \
        if allh else np.zeros(0)
    snare_bars = {ctx.grid.locate(h["beat"])[0] for h in allh if h.get("role") == "snare"}
    return times, snare_bars, len(allh)


def gen_around_bar(ctx, bp, take, snare_bars):
    """What a bar of the song could take without doubling its drums: shaker or tambourine, claps, ghost snares, a fill."""
    v, st = ctx.v, ctx.style
    n_slots = bp["slots"]
    if bp["energy"] < AROUND_MIN_ENERGY and not bp["fill"]:
        return []
    idx = np.arange(n_slots)
    recs = []
    e_ok = bp["e_use"] >= AROUND_MIN_ENERGY
    if e_ok:
        for layer in ("shaker", "tambourine"):
            if layer not in ctx.layers or layer not in ctx.kit:
                continue
            lo, _ = _gate(ctx, layer)
            if bp["e_use"] < lo:
                continue
            if layer == "shaker":
                digits = np.where(idx % 12 == 0, 4.0, np.where(idx % 6 == 0, 7.0, np.where(idx % 3 == 0, 6.0, 0.0)))
                if st["step"] == 4:
                    digits = np.where(idx % 12 == 0, 4.0, np.where(idx % 4 == 0, 6.0, 0.0))
            else:
                digits = np.where(idx % 12 == 6, 8.0, np.where(idx % 12 == 9, 3.0, 0.0))
            w = _syncopate(digits / 9.0, digits >= 9, idx, v["syncopation"])
            p = _chance(w, digits >= 9, bp["d_eff"])
            u = R.rng(ctx.seed, take, bp["key_bar"], "groove-" + layer).random(n_slots)
            for s in np.nonzero((u < p) & (digits > 0))[0]:
                recs.append(_rec(s, layer, _vel(ctx, layer, int(s), float(w[s]), bp["sc"]), layer))
        if "clap" in ctx.layers and "clap" in ctx.kit and bp["e_use"] >= _gate(ctx, "clap")[0] - 0.2:
            back = pattern_digits(st["patterns"][st["backbeat"]], st["step"], n_slots)
            for s in np.nonzero(back >= 9)[0]:
                recs.append(_rec(s, "clap", _vel(ctx, "clap", int(s), 1.0, bp["sc"]), "clap"))
        if "ghosts" in ctx.layers and "snare" in ctx.kit and bp["bar"] in snare_bars and v["ghosts"] > 0 \
                and clean_pattern(st.get("ghost")):
            gd = pattern_digits(st["ghost"], st["step"], n_slots)
            g = R.rng(ctx.seed, take, bp["bar"], "ghost")
            u, uv = g.random(n_slots), g.random(n_slots)
            p = np.clip(gd / 9.0 * 2.0 * v["ghosts"], 0.0, 1.0)
            for s in np.nonzero((u < p) & (gd > 0))[0]:
                recs.append(_rec(s, "snare", int(round((22 + 16 * uv[s]) * bp["sc"])), "ghost"))
    if "fills" in ctx.layers and bp["fill"] is not None:
        recs = recs + _around_fill(ctx, bp, take)
    if bp["crash"] and "fills" in ctx.layers:
        recs.append(_rec(0, "crash", min(127, int(round(100 * bp["sc"]))), "crash"))
    return recs


def _around_fill(ctx, bp, take):
    """A fill that stays off the song's own snares: toms when the kit has them, else a soft snare roll."""
    seq = _fill_sequence(ctx, bp, take)
    if not seq:
        return []
    return [_rec(slot, piece, int(round(vel * 0.9)), "fill") for slot, piece, vel in seq]


# ---------------------------------------------------------------- the feel layer
class _FeelBook:
    """The song's habits per role, read once: the offset table, the jitter cap, the velocity habit, and whether it was measured.
    The jitter cap is the song's own scatter for that role, and never more than the shared ceiling (SD_CAP_MS)."""

    def __init__(self, sheet, share=JITTER_SHARE):
        self.sheet = sheet
        self.share = float(share)
        self.roles = {}
        self.capped = {}
        for role in ("kick", "snare", "hat", "other"):
            rf, measured = S.feel_role(sheet, role)
            own = S.jitter_cap_ms(sheet, role)
            if measured and own > SD_CAP_MS:
                self.capped[role] = own
            self.roles[role] = (rf, measured, min(own, SD_CAP_MS))

    def added_ms(self, role):
        """The standard deviation (ms) of the white jitter added to a role."""
        return self.roles[role][2] * self.share

    def describe(self):
        """Plain sentences: which roles carry the song's own habits and which use the stated defaults."""
        got = [f"{role} ({rf.get('n', 0)} hits, white jitter {self.added_ms(role):.1f} ms)"
               for role, (rf, m, cap) in self.roles.items() if m]
        lack = [role for role, (_, m, _) in self.roles.items() if not m]
        out = []
        if got:
            out.append("measured on the song's own players: " + ", ".join(got))
        if lack:
            out.append("no measurement for " + ", ".join(lack) + f": the stated defaults (every offset 0, {S.DEFAULT_JITTER_MS:g} ms "
                       f"of white jitter, of which {self.share * 100:.0f} percent is added)")
        for role, own in self.capped.items():
            out.append(f"the song's {role} scatter is {own:g} ms: at most {SD_CAP_MS:g} ms of it is ever added (then {self.share * 100:.0f} percent)")
        return out

    def any_measured(self):
        return any(m for _, m, _ in self.roles.values())


def beat_of(ctx, bp, slot):
    """The beat of a slot on the (swung) grid: slot 0 of bar 1 is beat 0."""
    start = ctx.grid.start(bp["bar"])
    if ctx.swing != 0.5:
        b, r = divmod(int(slot), S.TW)
        return start + b + S.swung(r / float(S.TW), ctx.swing)
    return start + slot / float(S.TW)


def _shared_ms(ctx, bp, recs, roles, beats, take):
    """Timing (ms moved, per record) from the shared feel layer, or None when it is not there or does not answer as expected.
    Each feel role is one call: the layer takes the song's habit at that place in the beat plus white jitter (capped there at
    the same ceiling). Swing is already in `beats` (the style's own), so none is added; velocity is left to this tool."""
    prof = getattr(ctx, "profile", None)
    fn = getattr(SHARED, "apply", None)
    if prof is None or fn is None:
        return None
    ms = np.zeros(len(recs))
    try:
        for role in sorted(set(roles)):
            ix = [i for i, x in enumerate(roles) if x == role]
            src = Part("drums", "drums", [Note(beats[i], 0.1, recs[i]["pitch"], 90, 9, "") for i in ix], {})
            amounts = {"feel": 1.0, "swing": 0.0, "jitter": ctx.jitter_share, "velocity": 0.0, "role": role, "take": take,
                       "timemap": ctx.tm, "grid": ctx.grid}
            _, log = fn(src, prof, amounts, ctx.seed)
            ch = sorted(log["changes"], key=lambda c: c["index"])
            if len(ch) != len(ix):
                return None
            for i, c in zip(ix, ch):
                ms[i] = float(c["ms"])
    except (AttributeError, TypeError, KeyError, ValueError):
        return None
    return ms


def _local_ms(ctx, bp, recs, roles, beats, take):
    """The same rules without the shared layer: the song's habit at that place in the beat, plus white jitter whose standard
    deviation is the song's own scatter (never more than SD_CAP_MS) times the share. Independent draws per bar and role."""
    ms = np.zeros(len(recs))
    start = ctx.grid.start(bp["bar"])
    for role in sorted(set(roles)):
        ix = [i for i, x in enumerate(roles) if x == role]
        rf, measured, cap = ctx.feel.roles[role]
        g = R.rng(ctx.seed, take, bp["bar"], role)
        draws = R.jitter_ms(g, len(ix), cap * ctx.jitter_share, cap_ms=cap)
        for i, d in zip(ix, draws):
            habit = S.feel_offset_ms(rf, beats[i] - start) if measured else 0.0
            ms[i] = habit + float(d)
    return ms


def humanise_bar(ctx, bp, recs, take):
    """Notes for one bar with the song's own timing and velocity habits and a little white jitter. [(Note, slot)]
    Timing comes from the shared feel layer when it is there, else from the same rules here; velocity is this tool's own."""
    recs = sorted(recs, key=lambda r: (r["slot"], r["pitch"]))
    if not recs:
        return []
    roles = [FEEL_ROLE.get(r["piece"], "other") for r in recs]
    beats = [beat_of(ctx, bp, r["slot"]) for r in recs]
    ms = _shared_ms(ctx, bp, recs, roles, beats, take)
    if ms is None:
        if SHARED is not None and getattr(ctx, "profile", None) is not None:
            ctx.say("the shared feel layer did not answer: the same rules were applied inside this tool")
        ms = _local_ms(ctx, bp, recs, roles, beats, take)
    gv = R.rng(ctx.seed, take, bp["bar"], "feel-velocity")
    vnoise = gv.normal(0.0, 1.0, len(recs))
    out = []
    for i, r in enumerate(recs):
        rf, measured, cap = ctx.feel.roles[roles[i]]
        pos = r["slot"] / float(S.TW)
        b0 = beats[i]
        beat = max(0.0, b0 + float(ctx.tm.ms_to_beats(max(-MAX_FEEL_MS, min(MAX_FEEL_MS, float(ms[i]))), b0)))
        vel = float(r["vel"])
        tmpl = rf.get("vel_template")
        if tmpl and not r["tag"] == "ghost":
            have = [x for x in tmpl if x and x > 0]
            cur = S.feel_velocity(rf, pos, 0)
            if have and cur > 0:
                vel *= 0.5 + 0.5 * min(1.3, max(0.7, cur / (sum(have) / len(have))))
        sd = min(8.0, float(rf.get("vel_spread", 8.0)) * 0.5)
        vel += sd * float(vnoise[i])
        vel = int(round(min(127.0, max(1.0, vel))))
        length = LENGTH.get(r["piece"], 0.2)
        out.append((Note(beat, length, r["pitch"], vel, 9, r["tag"]), r["slot"]))
    return out


# ---------------------------------------------------------------- a take
class Take:
    pass


def _snap_slot(ctx, note, bar):
    """The pattern slot a kept (read-back) note belongs to, for the report's grid only."""
    pos = note.start_beat - ctx.grid.start(bar)
    b = int(math.floor(pos + 1e-9))
    frac = pos - b
    if ctx.swing != 0.5:
        frac = S.unswung(min(max(frac, 0.0), 1.0), ctx.swing)
    step = ctx.style["step"] if not ctx.euclid else 1
    slot = int(round((b + frac) * S.TW / step)) * step
    return slot


def note_bar(note, grid, tm):
    """The bar a played note belongs to. A note played a few ms early on a downbeat starts inside the bar before, but it is
    that downbeat's note: the bar is found from the start moved on by the biggest feel offset (45 ms)."""
    b = note.start_beat
    return grid.locate(b + float(tm.ms_to_beats(MAX_FEEL_MS, b)))[0]


def make_take(ctx, take, old_notes=None, lock=(), around_info=None):
    """One take: a Take with .part (the notes as played), .grid_part (the same notes on the pattern grid, for the report),
    .counts, .fills (bars), .dropped (notes left out for sitting on a hit of the song). `old_notes` and `lock` keep bars
    of a previous take exactly as they were."""
    locked = set(lock) if old_notes is not None else set()
    notes, grid_notes = [], []
    dropped = {}
    if ctx.around:
        hit_times, snare_bars, _ = around_info
    for bp in ctx.plan:
        if bp["bar"] in locked:
            continue
        recs = gen_around_bar(ctx, bp, take, snare_bars) if ctx.around else gen_bar(ctx, bp, take)
        for note, slot in humanise_bar(ctx, bp, recs, take):
            if ctx.around and len(hit_times):
                t = float(ctx.tm.sec(note.start_beat))
                j = int(np.searchsorted(hit_times, t))
                near = min(abs(t - hit_times[k]) for k in (j - 1, j) if 0 <= k < len(hit_times))
                if near < MIN_GAP_S:
                    name = note.tag if note.tag in ("clap", "shaker", "tambourine", "ghost", "fill", "crash") else "other"
                    dropped[name] = dropped.get(name, 0) + 1
                    continue
            notes.append(note)
            grid_notes.append(Note(ctx.grid.start(bp["bar"]) + slot / float(S.TW), note.length_beat, note.pitch, note.vel, 9, note.tag))
    if locked:
        edges = sorted(ctx.grid.start(b) for b in locked)
        for n in notes:                                        # a note held over into a kept bar stops where the kept bar starts
            for a in edges:
                if n.start_beat < a < n.end:
                    n.length_beat = a - n.start_beat
        for n in old_notes:
            bar = note_bar(n, ctx.grid, ctx.tm)
            if bar in locked:
                notes.append(n.copy(chan=9))
                slot = _snap_slot(ctx, n, bar)
                grid_notes.append(Note(ctx.grid.start(bar) + slot / float(S.TW), n.length_beat, n.pitch, n.vel, 9, n.tag))
    notes = deoverlap(notes, "same_pitch")
    tk = Take()
    tk.n = take
    meta = {"drum": True, "generator": "hypnomix drums", "style": ctx.style["id"], "seed": ctx.seed, "take": take,
            "bars": len(ctx.plan), "mode": "around" if ctx.around else "from nothing"}
    tk.part = Part("Drums (added around the song)" if ctx.around else "Drums", "drums", sort_notes(notes), meta)
    tk.grid_part = Part(tk.part.name, "drums", sort_notes(grid_notes), meta)
    tk.counts = piece_counts(tk.part.notes)
    tk.fills = sorted({note_bar(n, ctx.grid, ctx.tm) for n in notes if n.tag == "fill"} | (locked & set(ctx.fill_bars)))
    tk.dropped_by = dropped
    tk.dropped = sum(dropped.values())
    return tk


def piece_counts(notes):
    from hypnomix.create.notes import DRUM_NAMES
    c = {}
    for n in notes:
        k = DRUM_NAMES.get(n.pitch, str(n.pitch))
        c[k] = c.get(k, 0) + 1
    return dict(sorted(c.items(), key=lambda kv: -kv[1]))


# ---------------------------------------------------------------- a sheet when there is none
def sheet_from_options(v):
    """Without --sheet: a one-purpose lead sheet from --bpm, --bars, --meter and --form (no chords of interest)."""
    st = styles()
    meter = parse_meter(v["meter"]) if str(v["meter"]).strip() else None
    style = choose_style(v["style"], 4.0, meter) if (v["style"] != "auto" or meter) else st[next(iter(st))]
    meter = meter or tuple(style["meter"])
    bpm = float(v["bpm"]) if v["bpm"] else float(round(sum(style["tempo"]) / 2.0))
    form = str(v["form"]).strip() or f"song {int(v['bars'])}"
    return S.new_sheet("drums from nothing", bpm, meter, "C major", "C", form), style, bpm


# ---------------------------------------------------------------- the command
def _style_list():
    lines = []
    for s in styles().values():
        lines.append(f"{s['id']:<24} {s['meter'][0]}/{s['meter'][1]}  {s['tempo'][0]}-{s['tempo'][1]} BPM  {s['desc']}")
    return lines


def _counts_text(counts):
    return ", ".join(f"{k} {n}" for k, n in counts.items()) or "no notes"


def main(argv=None):
    ap = O.parser("drums", __doc__, PARAMS, PRESETS)
    ap.add_argument("--styles", action="store_true", help="list the drum styles (name, meter, usual tempo, what it is) and stop")
    a = ap.parse_args(argv)
    if a.styles:
        print("hypnomix drums styles (patterns are weights per step on a grid of twelve to the beat; see data/drum_styles.json)")
        for l in _style_list():
            print("  " + l)
        return 0
    values = P.resolve(a, PARAMS, PRESETS)
    run = O.Run.from_args("drums", a, values)
    sheet = run.load_sheet(required=False, need_chords=False)
    if sheet is None:
        if values["around"]:
            raise CreateError("--around adds to the song's own drums, so it needs the lead sheet: give --sheet PATH")
        sheet, style, bpm = sheet_from_options(values)
        run.use_sheet(sheet)
        run.check_bars(run.lock)
        if values["style"] == "auto":
            values["style"] = style["id"]
        run.warn("no lead sheet: the part is made for a plain grid with the stated default feel (every offset 0, 3 ms of white "
                 "jitter); give --sheet to follow a song's sections and feel")
    else:
        for k in ("bpm", "bars", "meter", "form"):
            if k in values.given:
                run.warn(f"--{k} was ignored: the lead sheet has the song's own bars, tempo and sections")
    ctx = build(sheet, values, run.seed, tm=run.timemap())
    for n in ctx.notes:
        run.warn(n)
    tm, grid = ctx.tm, ctx.grid
    around_info = None
    if ctx.around:
        times, snare_bars, n_hits = song_hits(ctx)
        around_info = (times, snare_bars, n_hits)
        if n_hits == 0:
            run.warn("the sheet holds no drum hits: nothing to stay clear of, so the layers go on the grid alone")
        elif not snare_bars and "ghosts" in ctx.layers:
            run.warn("the sheet has no snare hits, so there are no snare notes to put ghost notes between")
        if "clap" in ctx.layers and n_hits:
            run.say("claps go only where the song has no hit within 30 ms (on its own snare backbeat they would double it)")
    old_parts = run.need_lock_source()
    old_notes = None
    if old_parts:
        drum = next((p for p in old_parts if p.is_drum), old_parts[0])
        old_notes = drum.notes
    st = ctx.style
    sw_note = "" if ctx.swing == 0.5 else f", swing {ctx.swing:g}"
    run.title(f"{'around the song' if ctx.around else st['id']}, {len(ctx.plan)} bars of {ctx.meter[0]}/{ctx.meter[1]} at {tm.describe()}")
    run.say(f"Style: {st['id']} ({st['desc']})")
    run.say(f"Swing: {ctx.swing:g} ({ctx.swing_src})")
    for line in ctx.feel.describe():
        run.say("Feel: " + line)
    if ctx.fill_bars:
        run.say(f"Fills: the last {values['fill_length']:g} beats (or the whole bar if shorter) of bar"
                + ("s " if len(ctx.fill_bars) > 1 else " ") + ", ".join(str(b) for b in ctx.fill_bars))
    elif values["fills"] != "none":
        run.say("Fills: none made (nothing in the kit to fill with)" if not ctx.can_fill else "Fills: none planned")
    run.say(f"Length: {len(ctx.plan)} bars, {sum(bp['beats'] for bp in ctx.plan):g} beats")
    out_takes = []
    length_sec = float(tm.sec(grid.end))
    for t in run.take_numbers():
        tk = make_take(ctx, t, old_notes, run.lock, around_info)
        run.say("")
        run.say(f"Take {t}: {len(tk.part.notes)} notes ({_counts_text(tk.counts)})"
                + (f"; fills in bars {', '.join(map(str, tk.fills))}" if tk.fills else "")
                + (f"; {tk.dropped} left out for sitting within 30 ms of a hit of the song ("
                   + ", ".join(f"{k} {n}" for k, n in sorted(tk.dropped_by.items())) + ")" if ctx.around and tk.dropped else ""))
        run.say(O.preview([tk.grid_part], grid, 1, None, max_bars=values["show"]))
        # a marker on the song's last beat keeps the file as long as the song when the last bars are empty (the foundation's
        # write_mid has no end_beat option, so the conductor track carries the end)
        run.write_mid(f"take-{t}.mid", [tk.part], tm, take=t, meter=ctx.meter, markers=[(float(grid.end), "end of the song")],
                      notes=len(tk.part.notes))
        if run.writing:
            y = synth.render_part(tk.part, tm, 44100, 1.0, length_sec=length_sec)
        else:
            y = np.zeros(1, np.float32)                  # report only: nothing is rendered or written
        run.write_wav(f"take-{t}-sketch.wav", y, 44100, take=t, seconds=round(length_sec, 3))
        out_takes.append({"take": t, "notes": len(tk.part.notes), "counts": tk.counts, "fills": tk.fills, "dropped": tk.dropped,
                          "dropped_by": tk.dropped_by})
    run.say("")
    run.say("Sketches are plain synthesised drums made by hypnomix, only to hear the notes and the timing; put the MIDI on a real kit.")
    if not ctx.around:
        run.say("So that a bass can sit on these kicks (hypnomix part --role bass): the lead sheet has to hold them. Run  hypnomix feel "
                "take-N.mid --sheet SHEET --out DIR  on the take you chose and use the new sheet.json it writes.")
    run.say("Checked by measurement (note counts, bar lengths, positions); nothing here was judged by ear.")
    extra = {"style": st["id"], "mode": "around" if ctx.around else "from nothing", "bars": len(ctx.plan), "swing": ctx.swing,
             "swing_source": ctx.swing_src, "meter": list(ctx.meter), "feel": ctx.feel.describe(), "fill_bars": ctx.fill_bars,
             "takes_made": out_takes}
    run.finish(extra)
    return 0
