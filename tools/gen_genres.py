#!/usr/bin/env python3
"""Validate hypnomix/ardour/genres/genres.json and generate its two consumers.

  * the `local GENRES = {...}` block between `-- BEGIN GENRE DATA` and `-- END GENRE DATA` in
    hypnomix/ardour/lua/hypnomix_genre.lua (enums as ints, divisions as beats);
  * hypnomix/app/daw/js/genre_data.js (`HX.GENRE_DATA`, what the genre panel lists).

Usage:  python tools/gen_genres.py            write both files
        python tools/gen_genres.py --check    exit 1 if either file is stale (or the data is invalid)
Optional --json/--lua/--js paths let a test work on a temporary copy. Pure standard library.
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEF_JSON = os.path.join(ROOT, "hypnomix", "ardour", "genres", "genres.json")
DEF_LUA = os.path.join(ROOT, "hypnomix", "ardour", "lua", "hypnomix_genre.lua")
DEF_JS = os.path.join(ROOT, "hypnomix", "app", "daw", "js", "genre_data.js")
BEGIN = "-- BEGIN GENRE DATA"
END = "-- END GENRE DATA"

DIVS = {"1": 4, "1/2": 2, "1/4": 1, "1/4D": 1.5, "1/4T": 2 / 3, "1/8": 0.5, "1/8D": 0.75, "1/8T": 1 / 3,
        "1/16": 0.25, "1/16T": 1 / 6, "1/32": 0.125}
BUSES = ["master", "bass", "drums", "music"]
CURVES = ["hold", "lin", "exp", "s", "step", "sine", "tri", "walk"]
EVENTS = {"throw": 1, "tapestop": 2, "snap": 3}
PHRASES = [4, 8, 16, 32, 64]

# Module order and key order are the order of the Lua block. Each key: ("enum", [names]) | ("div",)
# | ("pattern",) | ("num", lo, hi). Enum ints are the list positions.
MODULES = [
    ("filter", [("mode", ("enum", ["lp", "hp", "bp", "lphp"])), ("cut", ("num", -1, 1)), ("q", ("num", 0.5, 4)),
                ("lfo_bars", ("num", 0, 64)), ("lfo_oct", ("num", 0, 3))]),
    ("drive", [("type", ("enum", ["tape", "tube", "softclip", "fuzz"])), ("amount", ("num", 0, 1)),
               ("tone", ("num", 500, 20000)), ("mix", ("num", 0, 1))]),
    ("crush", [("bits", ("num", 4, 16)), ("div", ("num", 1, 16)), ("mix", ("num", 0, 1))]),
    ("mod", [("type", ("enum", ["chorus", "flanger", "phaser"])), ("rate_bars", ("num", 0.0625, 64)),
             ("depth", ("num", 0, 1)), ("fb", ("num", 0, 0.9)), ("stages", ("num", 2, 8)), ("mix", ("num", 0, 1))]),
    ("trem", [("type", ("enum", ["trem", "pan"])), ("div", ("div",)), ("depth", ("num", 0, 1)),
              ("shape", ("enum", ["sine", "square"]))]),
    ("gate", [("pattern", ("pattern",)), ("div", ("div",)), ("depth", ("num", 0, 1)), ("swing", ("num", 0.5, 0.75)),
              ("release_ms", ("num", 1, 500))]),
    ("delay", [("type", ("enum", ["pingpong", "tape", "dub", "spring", "slap"])), ("div", ("div",)),
               ("fb", ("num", 0, 0.85)), ("hp", ("num", 20, 2000)), ("lp", ("num", 500, 20000)),
               ("mix", ("num", 0, 1)), ("duck_db", ("num", 0, 24))]),
    ("reverb", [("type", ("enum", ["plate", "hall", "room", "spring", "shimmer", "gated"])),
                ("size", ("num", 0, 1)), ("decay", ("num", 0.2, 20)), ("predelay_ms", ("num", 0, 200)),
                ("hp", ("num", 20, 2000)), ("lp", ("num", 500, 20000)), ("mix", ("num", 0, 1)),
                ("duck_db", ("num", 0, 24)), ("gate_beats", ("num", 0.25, 8))]),
    ("pump", [("rate", ("div",)), ("depth_db", ("num", 0, 18)), ("release", ("num", 0, 1)), ("curve", ("num", 0, 1))]),
    ("glue", [("ratio", ("num", 1, 10)), ("thresh_db", ("num", -40, 0)), ("attack_ms", ("num", 0.1, 200)),
              ("release_ms", ("num", 10, 2000)), ("mix", ("num", 0, 1))]),
    ("width", [("amount", ("num", 0, 2))]),
    ("tape", [("wow", ("num", 0, 1)), ("flutter", ("num", 0, 1)), ("noise", ("num", 0, 1)), ("crackle", ("num", 0, 1))]),
]
SPEC = {m: dict(keys) for m, keys in MODULES}
WET_KEYS = ["delay.mix", "reverb.mix", "mod.mix"]
WET_BUDGET = 0.6


def numeric_target(t):
    """Spec tuple for a lane / A-B target like 'filter.cut', or None."""
    if not isinstance(t, str) or t.count(".") != 1:
        return None
    m, k = t.split(".")
    s = SPEC.get(m, {}).get(k)
    return s if s and s[0] == "num" else None


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate(data):
    """Return a list of problems (empty when the data is good)."""
    errs = []
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("genres"), list):
        return ["top level must be {version: 1, genres: [...]}"]
    seen = set()

    def chk_val(where, spec, v):
        if spec[0] == "enum":
            if v not in spec[1]:
                errs.append("%s: %r is not one of %s" % (where, v, spec[1]))
        elif spec[0] == "div":
            if v not in DIVS:
                errs.append("%s: %r is not a division %s" % (where, v, sorted(DIVS)))
        elif spec[0] == "pattern":
            if not (isinstance(v, str) and len(v) == 16 and set(v) <= {"x", "-"}):
                errs.append("%s: pattern must be 16 characters of x and -" % where)
        elif not _num(v) or not spec[1] <= v <= spec[2]:
            errs.append("%s: %r outside %s..%s" % (where, v, spec[1], spec[2]))

    for g in data["genres"]:
        gid = g.get("id") if isinstance(g, dict) else None
        w = "genre %s" % gid
        g0 = len(errs)
        if not isinstance(g, dict) or not isinstance(gid, str) or not re.fullmatch(r"[a-z0-9_]+", gid):
            errs.append("genre id must be [a-z0-9_]+: %r" % (gid,))
            continue
        if gid in seen:
            errs.append("%s: duplicate id" % w)
        seen.add(gid)
        for f in ("name", "group", "blurb"):
            if not isinstance(g.get(f), str) or not g[f].strip():
                errs.append("%s: %s must be a non-empty string" % (w, f))
        if g.get("bus") not in BUSES:
            errs.append("%s: bus %r not in %s" % (w, g.get("bus"), BUSES))
        bpm = g.get("bpm")
        if not (isinstance(bpm, list) and len(bpm) == 2 and all(_num(x) for x in bpm) and 40 <= bpm[0] < bpm[1] <= 240):
            errs.append("%s: bpm must be [lo, hi] within 40..240" % w)
        if not _num(g.get("split")) or not 60 <= g["split"] <= 200:
            errs.append("%s: split must be 60..200" % w)
        if g.get("phrase") not in PHRASES:
            errs.append("%s: phrase must be one of %s" % (w, PHRASES))
        cap = g.get("wet_cap", 0)
        if not _num(cap) or not 0 <= cap <= 1:
            errs.append("%s: wet_cap must be 0..1" % w)
            cap = 0
        base = g.get("base")
        if not isinstance(base, dict):
            errs.append("%s: base missing" % w)
            continue
        for m, keys in MODULES:
            b = base.get(m)
            if not isinstance(b, dict):
                errs.append("%s: base.%s missing" % (w, m))
                continue
            for k, spec in keys:
                if k not in b:
                    errs.append("%s: base.%s.%s missing" % (w, m, k))
                else:
                    chk_val("%s base.%s.%s" % (w, m, k), spec, b[k])
            for k in b:
                if k not in dict(keys):
                    errs.append("%s: base.%s.%s is not a known key" % (w, m, k))
        for m in base:
            if m not in SPEC:
                errs.append("%s: base.%s is not a known module" % (w, m))
        progs = g.get("programs")
        if not isinstance(progs, list) or not 1 <= len(progs) <= 7:
            errs.append("%s: needs 1..7 programs" % w)
            continue
        def basev(t):
            m, k = t.split(".")
            return base[m][k]

        for p in progs:
            pw = "%s program %s" % (w, p.get("name") if isinstance(p, dict) else p)
            if not isinstance(p, dict):
                errs.append(pw + ": not an object")
                continue
            for f in ("name", "blurb"):
                if not isinstance(p.get(f), str) or not p[f].strip():
                    errs.append("%s: %s must be a non-empty string" % (pw, f))
            bars = p.get("bars")
            if not isinstance(bars, int) or isinstance(bars, bool) or not 1 <= bars <= 128:
                errs.append("%s: bars must be an int 1..128" % pw)
                continue
            lanes = p.get("lanes")
            if not isinstance(lanes, list):
                errs.append(pw + ": lanes must be a list")
                lanes = []
            targets = set()
            peak = {}
            for ln in lanes:
                t = ln.get("target") if isinstance(ln, dict) else None
                spec = numeric_target(t)
                if spec is None:
                    errs.append("%s: lane target %r is not a numeric key of base" % (pw, t))
                    continue
                if t in targets:
                    errs.append("%s: duplicate lane for %s" % (pw, t))
                targets.add(t)
                segs = ln.get("seg")
                if not isinstance(segs, list) or not segs:
                    errs.append("%s lane %s: seg must be a non-empty list" % (pw, t))
                    continue
                last = 0
                for s in segs:
                    if not (isinstance(s, list) and len(s) == 5):
                        errs.append("%s lane %s: seg must be [from, to, v0, v1, curve]" % (pw, t))
                        continue
                    a, b2, v0, v1, c = s
                    if not (_num(a) and _num(b2)) or not 0 <= a < b2 <= bars:
                        errs.append("%s lane %s: seg bars %r..%r outside 0..%d" % (pw, t, a, b2, bars))
                        continue
                    if a < last:
                        errs.append("%s lane %s: segs overlap or are out of order" % (pw, t))
                    last = b2
                    if c not in CURVES:
                        errs.append("%s lane %s: curve %r not in %s" % (pw, t, c, CURVES))
                    for v in (v0, v1):
                        if not _num(v) or not spec[1] <= v <= spec[2]:
                            errs.append("%s lane %s: value %r outside %s..%s" % (pw, t, v, spec[1], spec[2]))
                        elif t in WET_KEYS:
                            peak[t] = max(peak.get(t, 0), v)
            ab = p.get("ab")
            states = {}
            if ab is not None:
                if not isinstance(ab, dict) or not isinstance(ab.get("every"), int) or not 1 <= ab["every"] <= 16:
                    errs.append("%s: ab.every must be an int 1..16" % pw)
                else:
                    for side in ("A", "B"):
                        d = ab.get(side)
                        if not isinstance(d, dict):
                            errs.append("%s: ab.%s must be an object" % (pw, side))
                            continue
                        states[side] = {}
                        for t, v in d.items():
                            spec = numeric_target(t)
                            if spec is None:
                                errs.append("%s: ab.%s target %r is not a numeric key of base" % (pw, side, t))
                            elif not _num(v) or not spec[1] <= v <= spec[2]:
                                errs.append("%s: ab.%s %s=%r outside %s..%s" % (pw, side, t, v, spec[1], spec[2]))
                            else:
                                states[side][t] = v
            for e in p.get("events", []) or []:
                et = e.get("type") if isinstance(e, dict) else None
                if et not in EVENTS:
                    errs.append("%s: event type %r not in %s" % (pw, et, sorted(EVENTS)))
                    continue
                bar = e.get("bar")
                if not isinstance(bar, int) or not 0 <= bar < bars:
                    errs.append("%s: event bar %r outside 0..%d" % (pw, bar, bars - 1))
                if et == "snap":
                    continue
                if not isinstance(e.get("beat"), int) or not 1 <= e["beat"] <= 4:
                    errs.append("%s: event beat must be 1..4" % pw)
                if not _num(e.get("chance")) or not 0 <= e["chance"] <= 1:
                    errs.append("%s: event chance must be 0..1" % pw)
                if et == "throw":
                    if e.get("div") not in DIVS:
                        errs.append("%s: throw div %r invalid" % (pw, e.get("div")))
                    if not _num(e.get("fb")) or not 0 <= e["fb"] <= 0.85:
                        errs.append("%s: throw fb must be 0..0.85" % pw)
                    if not _num(e.get("length")) or not 0.25 <= e["length"] <= 8:
                        errs.append("%s: throw length must be 0.25..8 bars" % pw)
                elif not _num(e.get("beats")) or not 0.25 <= e["beats"] <= 4:
                    errs.append("%s: tapestop beats must be 0.25..4" % pw)
            # Wet budget: base, the lane peaks, and each A/B state laid over the lane peaks.
            if len(errs) == g0:
                lane_state = {k: max(basev(k), peak.get(k, 0)) for k in WET_KEYS}
                cases = [("base", {k: basev(k) for k in WET_KEYS}), ("peak", lane_state)]
                for side, st in states.items():
                    cases.append(("ab " + side, {k: st.get(k, lane_state[k]) for k in WET_KEYS}))
                for label, vals in cases:
                    total = sum(vals.values())
                    limit = cap if cap else WET_BUDGET
                    if (cap and total > cap + 1e-9) or (not cap and total >= WET_BUDGET):
                        errs.append("%s: wet sum %.2f (%s) over the %s of %.2f" %
                                    (pw, total, label, "wet_cap" if cap else "budget", limit))
    return errs


# ---- output ---------------------------------------------------------------------------------------------

def num(v):
    if isinstance(v, float) and not v.is_integer():
        s = format(v, ".6g")
        return s
    return str(int(v))


def lq(s):
    return json.dumps(s, ensure_ascii=True)


def lua_value(spec, v):
    if spec[0] == "enum":
        return str(spec[1].index(v))
    if spec[0] == "div":
        return num(DIVS[v])
    if spec[0] == "pattern":
        return "{" + ",".join("1" if c == "x" else "0" for c in v) + "}"
    return num(v)


def build_lua_block(data):
    out = ["local GENRES = {"]
    for g in data["genres"]:
        out.append("  { id = %s, name = %s, split = %s, phrase = %s, wet_cap = %s," %
                   (lq(g["id"]), lq(g["name"]), num(g["split"]), num(g["phrase"]), "%.2f" % g.get("wet_cap", 0)))
        out.append("    base = {")
        for m, keys in MODULES:
            fields = ", ".join("%s = %s" % (k, lua_value(spec, g["base"][m][k])) for k, spec in keys)
            out.append("      %s = { %s }," % (m, fields))
        out.append("    },")
        out.append("    programs = {")
        for p in g["programs"]:
            out.append("      { name = %s, bars = %s," % (lq(p["name"]), num(p["bars"])))
            lanes = []
            for ln in p["lanes"]:
                m, k = ln["target"].split(".")
                segs = ", ".join("{%s, %s, %s, %s, %d}" % (num(s[0]), num(s[1]), num(s[2]), num(s[3]), CURVES.index(s[4]))
                                 for s in ln["seg"])
                lanes.append("{ mod = %s, key = %s, seg = { %s } }" % (lq(m), lq(k), segs))
            out.append("        lanes = { %s }," % ",\n                  ".join(lanes))
            ab = p.get("ab")
            if ab:
                def side(d):
                    items = []
                    for t in sorted(d):
                        m, k = t.split(".")
                        items.append("{%s, %s, %s}" % (lq(m), lq(k), num(d[t])))
                    return "{ " + ", ".join(items) + " }"
                out.append("        ab = { every = %s, A = %s, B = %s }," % (num(ab["every"]), side(ab["A"]), side(ab["B"])))
            evs = []
            for e in p.get("events") or []:
                if e["type"] == "throw":
                    evs.append("{ type = 1, bar = %s, beat = %s, div = %s, fb = %s, length = %s, chance = %s }" %
                               (num(e["bar"]), num(e["beat"]), num(DIVS[e["div"]]), num(e["fb"]), num(e["length"]), num(e["chance"])))
                elif e["type"] == "tapestop":
                    evs.append("{ type = 2, bar = %s, beat = %s, beats = %s, chance = %s }" %
                               (num(e["bar"]), num(e["beat"]), num(e["beats"]), num(e["chance"])))
                else:
                    evs.append("{ type = 3, bar = %s }" % num(e["bar"]))
            if evs:
                out.append("        events = { %s }," % ",\n                   ".join(evs))
            out.append("      },")
        out.append("    },")
        out.append("  },")
    out.append("}")
    return "\n".join(out)


def build_js(data):
    rows = []
    for g in data["genres"]:
        progs = [{"name": "Static", "blurb": "The genre's base sound only, with no movement.", "bars": g["phrase"]}]
        progs += [{"name": p["name"], "blurb": p["blurb"], "bars": p["bars"]} for p in g["programs"]]
        rows.append({"id": g["id"], "name": g["name"], "group": g["group"], "blurb": g["blurb"], "bus": g["bus"],
                     "bpm": g["bpm"], "programs": progs})
    body = json.dumps(rows, indent=1, ensure_ascii=True)
    return ("// Generated by tools/gen_genres.py from hypnomix/ardour/genres/genres.json. Do not edit by hand.\n"
            "window.HX = window.HX || {};\nHX.GENRE_DATA = %s;\n" % body)


def replace_block(text, block):
    i, j = text.find(BEGIN), text.find(END)
    if i < 0 or j < 0 or j < i:
        raise ValueError("the Lua file needs the marker lines '%s' and '%s' (in that order)" % (BEGIN, END))
    return text[:i] + BEGIN + "\n" + block + "\n" + text[j:]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if a generated file is stale")
    ap.add_argument("--json", default=DEF_JSON)
    ap.add_argument("--lua", default=DEF_LUA)
    ap.add_argument("--js", default=DEF_JS)
    a = ap.parse_args(argv)
    try:
        data = json.loads(read(a.json))
    except (OSError, ValueError) as e:
        print("cannot read %s: %s" % (a.json, e), file=sys.stderr)
        return 1
    errs = validate(data)
    if errs:
        print("genres.json is invalid:", file=sys.stderr)
        for e in errs:
            print("  " + e, file=sys.stderr)
        return 1
    try:
        lua_new = replace_block(read(a.lua), build_lua_block(data))
    except OSError as e:
        print("cannot read %s: %s" % (a.lua, e), file=sys.stderr)
        return 1
    except ValueError as e:
        print("%s: %s" % (a.lua, e), file=sys.stderr)
        return 1
    js_new = build_js(data)
    if a.check:
        stale = []
        if read(a.lua) != lua_new:
            stale.append(a.lua)
        try:
            if read(a.js) != js_new:
                stale.append(a.js)
        except OSError:
            stale.append(a.js)
        if stale:
            print("stale (run tools/gen_genres.py): " + ", ".join(stale), file=sys.stderr)
            return 1
        return 0
    write(a.lua, lua_new)
    os.makedirs(os.path.dirname(os.path.abspath(a.js)), exist_ok=True)
    write(a.js, js_new)
    print("wrote %d genres" % len(data["genres"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
