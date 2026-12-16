"""Put the live read of the open project beside HypnoMix's own read of its saved file, and flag where they disagree.

The live read (hypnomix/logic/client.py) is what the DAW shows now; the file read (hypnomix/project/import_logic.py)
is what was last saved, decoded from the package by HypnoMix. Where both exist, each track gets both values and a list
of disagreements. A disagreement is not an error by itself: an unsaved change, a fader moved by automation, or a
reading one side got wrong all look the same here, so the report says which side said what and leaves the call to the
person.

    merge(live_tracks, project) -> {"tracks": [...], "only_live": [...], "only_file": [...], "disagreements": n}
"""
import math

DB_TOL = 0.5          # dB: closer than this is the same fader
PAN_TOL = 0.05        # of the -1..+1 range (about 3 steps of the DAW's 64 per side)


def _number(v):
    """v as a finite float, or None (a missing value, text, or a number that is not one)."""
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _db(gain):
    gain = _number(gain)
    if gain is None:
        return None
    return float("-inf") if gain <= 0 else 20 * math.log10(gain)


def _fmt_db(d):
    if d is None:
        return "?"
    return "-inf" if math.isinf(d) else f"{d:+.1f} dB"


# Objects the saved file keeps beside the tracks that have no track header in the live read: the preview player, the
# metronome and the output strips. They are listed apart, never paired.
INTERNAL = {"prelisten", "click", "output"}


def internal(name):
    n = str(name or "").strip().lower()
    return n in INTERNAL or n.startswith("output ") or n.startswith("bus ") or n.startswith("aux ")


def _match(live, filed):
    """Pairs (live, file entry). The live rows are the track headers in order and the file lists the tracks first, in
    the same order. So: a name that appears once on each side pairs by name; the rest pair by position (live row i with
    file entry i) when the names agree there, else with the next unpaired file entry of the same name, in order. Names
    that differ never pair (a renamed track shows as one only-live and one only-in-file entry)."""
    pairs, used = [], set()
    count_f, count_l = {}, {}
    for f in filed:
        count_f[f.get("name")] = count_f.get(f.get("name"), 0) + 1
    for t in live:
        count_l[t.name] = count_l.get(t.name, 0) + 1
    rest = []
    for t in live:
        if count_l[t.name] == 1 and count_f.get(t.name) == 1:
            i = next(i for i, f in enumerate(filed) if f.get("name") == t.name)
            pairs.append((t, filed[i], "name"))
            used.add(i)
        else:
            rest.append(t)
    still = []
    for t in rest:
        i = t.index
        if 0 <= i < len(filed) and i not in used and filed[i].get("name") == t.name:
            pairs.append((t, filed[i], "position"))
            used.add(i)
        else:
            still.append(t)
    only_live = []
    for t in still:
        i = next((i for i, f in enumerate(filed) if i not in used and f.get("name") == t.name), None)
        if i is None:
            only_live.append(t)
        else:
            pairs.append((t, filed[i], "order"))
            used.add(i)
    pairs.sort(key=lambda p: p[0].index)
    left = [f for i, f in enumerate(filed) if i not in used]
    return pairs, only_live, left


def merge(live, project, law="measured"):
    filed = (project or {}).get("tracks") if isinstance(project, dict) else None
    filed = [t for t in (filed if isinstance(filed, list) else [])
             if isinstance(t, dict) and (t.get("kind") != "bus" or t.get("name"))]
    pairs, only_live, left = _match(live, filed)
    rows, n = [], 0
    for t, f, how in pairs:
        fdb = _db(f.get("volume")) if "volume" in f else None
        row = {"index": t.index, "name": t.name, "paired_by": how, "live": t.as_dict(),
               "file": {"name": f.get("name"), "db": None if fdb is None or math.isinf(fdb) else round(fdb, 2),
                        "pan": f.get("pan"), "mute": f.get("muted"), "plugins": list(f.get("plugins") or [])},
               "disagree": []}
        if t.db is not None and fdb is not None:
            both_off = math.isinf(t.db) and math.isinf(fdb)
            if not both_off and (math.isinf(t.db) != math.isinf(fdb) or abs(t.db - fdb) > DB_TOL):
                row["disagree"].append(f"fader: live {_fmt_db(t.db)}, saved {_fmt_db(fdb)}"
                                       + (" (the live dB uses an assumed fader law)" if law != "measured" else ""))
        fpan = _number(f.get("pan"))
        if t.pan is not None and fpan is not None and abs(t.pan - fpan) > PAN_TOL:
            row["disagree"].append(f"pan: live {t.pan:+.2f}, saved {fpan:+.2f}")
        if t.mute is not None and f.get("muted") is not None and bool(f["muted"]) != t.mute:
            row["disagree"].append(f"mute: live {'on' if t.mute else 'off'}, saved {'on' if f['muted'] else 'off'}")
        n += len(row["disagree"])
        rows.append(row)
    return {"tracks": rows, "only_live": [t.name for t in only_live],
            "only_file": [_name(f) for f in left if not internal(f.get("name"))],
            "file_internal": [_name(f) for f in left if internal(f.get("name"))],
            "disagreements": n,
            "note": "the saved file is the last save; a disagreement can be an unsaved change, automation, or a misread. "
                    "Only in the file: channel strips with no track header (aux returns, buses), listed, not compared"}


def _name(f):
    """A file entry's name as text (the report joins these, so an entry with no name must still be a string)."""
    n = f.get("name")
    return "(no name)" if n is None or n == "" else str(n)


def compare_plugins(live_chain, file_names):
    """Disagreement lines between a live insert chain [{name}] and the names the file read listed."""
    live_names = [str(p.get("name")) for p in live_chain or [] if isinstance(p, dict) and p.get("name")]
    if not file_names or not live_names:
        return []
    if [n.lower() for n in live_names] == [str(n).lower() for n in file_names]:
        return []
    return [f"plug-ins: live {', '.join(live_names)}; saved {', '.join(map(str, file_names))} (the saved names are the "
            "first readable text of each insert's record and may be wrong)"]
