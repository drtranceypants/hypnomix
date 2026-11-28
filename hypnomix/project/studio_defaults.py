#!/usr/bin/env python3
"""Write a NEW copy of a HypnoMix Studio session (.ardour) with the HypnoMix default plug-ins on every track and Main.

  hypnomix studiodefaults SESSION.ardour    new numbered copy next to the session
  hypnomix studiodefaults SESSION_DIR       the same, from the session folder

On every audio or bus track: ACE EQ and ACE Compressor (stereo), placed before the fader.
On Main: ACE EQ, ACE Compressor (stereo) and Hypnomix Limiter, placed before the fader.
Plug-ins already active on a route are not duplicated. Your original session is only read, and an earlier copy is
never overwritten (a new numbered copy is written instead).

Exit code 0 on success; 2 when the session cannot be read.
"""
import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.project import als_devices as AD
from hypnomix.project import ardour as AR

# Hypnomix Limiter LV2 control inputs (same shape as als_devices.PLUGINS entries), as its .ttl in HypnoMix Studio's
# libs/plugins describes them: the plug-in's own defaults, so the copy starts exactly as one added from the menu.
LIMITER_URI = "urn:hypnomix:limiter"
LIMITER_PORTS = [
    (0, "gain", "Gain", 0.0, -12.0, 24.0, False),
    (1, "ceiling", "Ceiling", -1.0, -12.0, 0.0, False),
    (2, "release", "Release", 100.0, 5.0, 1000.0, False),
    (3, "lookahead", "Lookahead", 1.5, 0.5, 10.0, False),
    (4, "truepeak", "True Peak", 1, 0, 1, True),
    (5, "enable", "Enable", 1, 0, 1, True),
]
EXTRA_PLUGINS = {
    "Hypnomix Limiter": (LIMITER_URI, LIMITER_PORTS, 2),
}

TRACK_PLUGINS = ("ACE EQ", "ACE Compressor (stereo)")
MAIN_PLUGINS = ("ACE EQ", "ACE Compressor (stereo)", "Hypnomix Limiter")


def _resolve_session(path):
    """Return the .ardour file for a file or session folder, or raise ValueError with one plain sentence."""
    p = Path(path).expanduser()
    if not p.exists():
        raise ValueError(f"session not found: {p}")
    if p.is_dir():
        exact = p / f"{p.name}.ardour"
        if exact.is_file():
            return exact
        hits = sorted(x for x in p.glob("*.ardour") if x.is_file() and not x.name.startswith("."))
        if not hits:
            raise ValueError(f"{p.name}: no .ardour session file in this folder")
        own = [x for x in hits if "(hypnomix defaults" not in x.stem]     # a renamed folder: never an earlier copy
        return (own or hits)[0]
    if p.suffix.lower() != ".ardour":
        raise ValueError(f"{p.name}: not a HypnoMix Studio session (.ardour)")
    return p


def _next_copy_path(src):
    """A new numbered copy path next to `src`, never overwriting `src` or an earlier copy."""
    cand = src.with_name(f"{src.stem} (hypnomix defaults){src.suffix}")
    n = 2
    while cand.exists():
        cand = src.with_name(f"{src.stem} (hypnomix defaults {n}){src.suffix}")
        n += 1
    return cand


def _id_counter(root):
    """Return a callable yielding numeric id strings above every numeric id in `root` and above the session's own
    id-counter (where the engine goes on numbering when the copy is opened)."""
    c = root.get("id-counter", "")
    hi = int(c) - 1 if c.isdigit() else 0
    for el in root.iter():
        v = el.get("id")
        if v and v.isdigit():
            hi = max(hi, int(v))
    cur = [hi]

    def nxt():
        cur[0] += 1
        return str(cur[0])

    return nxt


def _write_extra(rt, plan, ids, channels=2):
    """Write a Processor from EXTRA_PLUGINS in the exact same Processor/lv2/Port/Controllable shape as als_devices.write."""
    uri, ports, width = EXTRA_PLUGINS[plan.name]
    p = ET.SubElement(rt, "Processor", {
        "id": str(ids()), "name": plan.name, "active": "1" if plan.active else "0",
        "user-latency": "0", "use-user-latency": "0", "type": "lv2", "unique-id": uri,
        "count": str(max(1, channels // width)), "custom": "0",
    })
    lv2 = ET.SubElement(p, "lv2", {
        "last-preset-uri": "", "last-preset-label": "",
        "parameter-changed-since-last-preset": "1",
    })
    rows = []
    for idx, sym, name, dflt, lo, hi, toggle in ports:
        val = min(hi, max(lo, float(plan.values.get(name, dflt))))
        txt = str(int(round(val))) if toggle or float(val).is_integer() else f"{val:.6g}"
        ET.SubElement(lv2, "Port", {"symbol": sym, "value": txt})
        rows.append((idx, sym, name, txt, toggle))
    for idx, sym, name, txt, toggle in rows:
        ET.SubElement(p, "Controllable", {
            "name": name, "id": str(ids()), "flags": "Toggle" if toggle else "",
            "value": txt, "parameter": str(idx), "symbol": sym,
        })
    return p


def _place_before_fader(rt, proc):
    """Move `proc` directly before the route's fader (Processor type="amp"), if present."""
    children = list(rt)
    idx = next((i for i, el in enumerate(children) if el.tag == "Processor" and el.get("type") == "amp"), None)
    if idx is not None:
        rt.remove(proc)
        rt.insert(idx, proc)


def _active_uids(rt):
    return {
        p.get("unique-id")
        for p in rt.findall("Processor")
        if p.get("type") == "lv2" and AR.yes(p.get("active", "1")) and p.get("unique-id")
    }


def _uri_of(name):
    if name in AD.PLUGINS:
        return AD.PLUGINS[name][0]
    return EXTRA_PLUGINS[name][0]


def insert_defaults(path):
    """Read a HypnoMix Studio session and write a new numbered copy with the default plug-ins inserted.

    Returns (output_path, added_count). Raises ValueError on a broken or unreadable session.
    """
    src = _resolve_session(path)
    try:
        tree = ET.parse(src)
    except (OSError, ET.ParseError) as e:
        raise ValueError(f"{src.name}: could not read the session ({e})") from e
    root = tree.getroot()
    if root.tag != "Session":
        raise ValueError(f"{src.name}: not a HypnoMix Studio session")

    ids = _id_counter(root)
    routes = root.find("Routes")
    added = 0
    for rt in (list(routes) if routes is not None else []):
        kind = AR.route_kind(rt)
        if kind is None or kind == "midi":
            continue
        want = MAIN_PLUGINS if kind == "master" else TRACK_PLUGINS
        present = _active_uids(rt)
        for name in want:
            if _uri_of(name) in present:
                continue
            plan = AD.Plan(name, {})
            if name in AD.PLUGINS:
                proc = AD.write(rt, plan, ids, channels=2)
            else:
                proc = _write_extra(rt, plan, ids, channels=2)
            _place_before_fader(rt, proc)
            added += 1

    root.set("id-counter", ids())                        # the engine numbers new objects from here, past ours
    out = _next_copy_path(src)
    tree.write(out, encoding="utf-8", xml_declaration=True)
    return out, added


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix studiodefaults", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session", help="a HypnoMix Studio .ardour file or session folder")
    a = ap.parse_args(argv)
    try:
        out, added = insert_defaults(a.session)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(2)
    print(f"wrote {out} ({added} plug-in{'s' if added != 1 else ''} added)")


if __name__ == "__main__":
    main()
