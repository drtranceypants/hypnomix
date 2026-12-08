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


def _db(gain):
    if gain is None:
        return None
    return float("-inf") if gain <= 0 else 20 * math.log10(gain)


def _fmt_db(d):
    if d is None:
        return "?"
    return "-inf" if math.isinf(d) else f"{d:+.1f} dB"


def _match(live, filed):
    """Pairs (live, file) by unique name first, then by order for the rest when the counts agree."""
    pairs, used = [], set()
    names = {}
    for i, f in enumerate(filed):
        names.setdefault(f.get("name"), []).append(i)
    live_names = {}
    for t in live:
        live_names.setdefault(t.name, []).append(t)
    rest = []
    for t in live:
        idx = names.get(t.name, [])
        if len(idx) == 1 and len(live_names[t.name]) == 1:
            pairs.append((t, filed[idx[0]]))
            used.add(idx[0])
        else:
            rest.append(t)
    left = [f for i, f in enumerate(filed) if i not in used]
    if rest and len(rest) == len(left):
        pairs += list(zip(rest, left))
        rest, left = [], []
    return pairs, rest, left


def merge(live, project, law="assumed"):
    filed = [t for t in (project or {}).get("tracks", []) if t.get("kind") != "bus" or t.get("name")]
    pairs, only_live, only_file = _match(live, filed)
    rows, n = [], 0
    for t, f in pairs:
        fdb = _db(f.get("volume")) if "volume" in f else None
        row = {"name": t.name, "live": t.as_dict(),
               "file": {"name": f.get("name"), "db": None if fdb is None or math.isinf(fdb) else round(fdb, 2),
                        "pan": f.get("pan"), "mute": f.get("muted"), "plugins": list(f.get("plugins") or [])},
               "disagree": []}
        if t.db is not None and fdb is not None:
            both_off = math.isinf(t.db) and math.isinf(fdb)
            if not both_off and (math.isinf(t.db) != math.isinf(fdb) or abs(t.db - fdb) > DB_TOL):
                row["disagree"].append(f"fader: live {_fmt_db(t.db)}, saved {_fmt_db(fdb)}"
                                       + (" (the live dB uses an assumed fader law)" if law != "measured" else ""))
        if t.pan is not None and f.get("pan") is not None and abs(t.pan - f["pan"]) > PAN_TOL:
            row["disagree"].append(f"pan: live {t.pan:+.2f}, saved {f['pan']:+.2f}")
        if t.mute is not None and f.get("muted") is not None and bool(f["muted"]) != t.mute:
            row["disagree"].append(f"mute: live {'on' if t.mute else 'off'}, saved {'on' if f['muted'] else 'off'}")
        if f.get("name") != t.name:
            row["disagree"].append(f"name: live {t.name!r}, saved {f.get('name')!r} (paired by order)")
        n += len(row["disagree"])
        rows.append(row)
    return {"tracks": rows, "only_live": [t.name for t in only_live], "only_file": [f.get("name") for f in only_file],
            "disagreements": n,
            "note": "the saved file is the last save; a disagreement can be an unsaved change, automation, or a misread"}


def compare_plugins(live_chain, file_names):
    """Disagreement lines between a live insert chain [{name}] and the names the file read listed."""
    live_names = [p.get("name") for p in live_chain if p.get("name")]
    if not file_names or not live_names:
        return []
    if [n.lower() for n in live_names] == [str(n).lower() for n in file_names]:
        return []
    return [f"plug-ins: live {', '.join(live_names)}; saved {', '.join(map(str, file_names))} (the saved names are the "
            "first readable text of each insert's record and may be wrong)"]
