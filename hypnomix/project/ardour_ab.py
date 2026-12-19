"""Whole-song A/B inside one HypnoMix Studio snapshot.

`add_ab_twins(original, fixed)` compares the snapshot Review scanned (`original`) with the snapshot Apply All wrote
(`fixed`). For every audio track the fixes changed it adds an "A" twin to `fixed`: a copy of the ORIGINAL track
(same plug-ins, gain, pan, sends, outputs) with its original regions and recordings, named "<track> (A)" and muted.
Unchanged tracks get no twin: they play in both A and B.

Pairing is stored two ways, so the Arrange view can find it whichever is easier: the twin route carries
`hypnomix-ab="A"` and `hypnomix-ab-of="<B route id>"`, and a sidecar `<snapshot stem>.ab-pairs.json` lists
[{b_id, b_name, a_id, a_name}]. The twin is not put into the original's route group: a group that shares mute would
mute the B track together with it.
"""
import copy
import json
import time
import xml.etree.ElementTree as ET
from pathlib import Path

SUFFIX = " (A)"
PAIRS_SUFFIX = ".ab-pairs.json"
_REF_ATTRS = ("orig-track-id", "audio-playlist", "playlist", "target")


def pairs_path(snapshot):
    snapshot = Path(snapshot)
    return snapshot.with_name(snapshot.stem + PAIRS_SUFFIX)


def _is_track(route):
    return bool(route.get("audio-playlist") or route.get("playlist")
                or (route.find("Diskstream") is not None and route.find("Diskstream").get("playlist")))


def _playlist_ref(route):
    ref = route.get("audio-playlist") or route.get("playlist")
    if not ref:
        ds = route.find("Diskstream")
        ref = ds.get("playlist") if ds is not None else None
    return ref


def _find_playlist(root, ref):
    pls = root.find("Playlists")
    if pls is None or not ref:
        return None
    return next((p for p in pls.findall("Playlist") if p.get("id") == ref), None) \
        or next((p for p in pls.findall("Playlist") if p.get("name") == ref), None)


def _canon(el, src_names=None):
    """A comparable string for an element; source ids become source names so a re-wired recording shows as a change."""
    e = copy.deepcopy(el)
    for x in e.iter():
        x.tail = None
        if x.text is not None and not x.text.strip():
            x.text = None
        if src_names:
            for k, v in list(x.attrib.items()):
                if (k.startswith("source-") or k.startswith("master-source-")) and v in src_names:
                    x.set(k, src_names[v])
    return ET.tostring(e, encoding="unicode")


def _src_names(root):
    return {s.get("id"): s.get("name") for s in root.findall("./Sources/Source") if s.get("id")}


def _max_id(root):
    ids = [int(x.get("id")) for x in root.iter() if (x.get("id") or "").isdigit()]
    return max(ids, default=0)


def changed_tracks(orig_root, fixed_root):
    """[(orig route, fixed route)] for audio tracks whose route or playlist differ between the two snapshots."""
    o_names, f_names = _src_names(orig_root), _src_names(fixed_root)
    f_routes = {r.get("id"): r for r in fixed_root.findall("./Routes/Route")}
    out = []
    for r in orig_root.findall("./Routes/Route"):
        fr = f_routes.get(r.get("id"))
        if fr is None or not _is_track(r) or r.get("hypnomix-ab"):
            continue
        r_changed = _canon(r) != _canon(fr)
        po, pf = _find_playlist(orig_root, _playlist_ref(r)), _find_playlist(fixed_root, _playlist_ref(fr))
        p_changed = (po is None) != (pf is None) or (
            po is not None and _canon(po, o_names) != _canon(pf, f_names))
        if r_changed or p_changed:
            out.append((r, fr))
    return out


def _fresh_ids(el, nxt, idmap):
    for x in el.iter():
        old = x.get("id")
        if old is not None and old.isdigit():
            idmap[old] = str(nxt)
            x.set("id", str(nxt))
            nxt += 1
    return nxt


def _remap_refs(el, idmap):
    for x in el.iter():
        for k in _REF_ATTRS:
            v = x.get(k)
            if v in idmap:
                x.set(k, idmap[v])


def _retitle_ports(el, old, new):
    for x in el.iter():
        if x.tag in ("IO", "Port") and x.get("name"):
            n = x.get("name")
            if n == old or n.startswith(old + "/"):
                x.set("name", new + n[len(old):])


def _mute(route):
    for c in route.iter("Controllable"):
        if c.get("name") == "mute":
            c.set("value", "1")
    for m in route.iter("MuteMaster"):
        m.set("muted", "1")
    if route.get("muted") is not None:
        route.set("muted", "1")


def add_ab_twins(original, fixed):
    """Write the A twins into the `fixed` snapshot; returns the list of pairs (also saved as the sidecar)."""
    original, fixed = Path(original), Path(fixed)
    o_tree, f_tree = ET.parse(original), ET.parse(fixed)
    o_root, f_root = o_tree.getroot(), f_tree.getroot()
    todo = changed_tracks(o_root, f_root)
    pairs = []
    if todo:
        routes, pls = f_root.find("Routes"), f_root.find("Playlists")
        srcs = f_root.find("Sources")
        o_names, f_names = _src_names(o_root), _src_names(f_root)
        f_src_by_id = {s.get("id"): s for s in f_root.findall("./Sources/Source")}
        o_src_by_id = {s.get("id"): s for s in o_root.findall("./Sources/Source")}
        existing = {r.get("name") for r in routes.findall("Route")}
        twinned = {r.get("hypnomix-ab-of") for r in routes.findall("Route") if r.get("hypnomix-ab") == "A"}
        nxt = max(_max_id(f_root), _max_id(o_root)) + 1
        order = [int(r.find("PresentationInfo").get("order"))
                 for r in routes.findall("Route")
                 if r.find("PresentationInfo") is not None and (r.find("PresentationInfo").get("order") or "").isdigit()]
        top = max(order, default=0)
        for o_r, f_r in todo:
            name = f_r.get("name")
            a_name = name + SUFFIX
            if f_r.get("id") in twinned or a_name in existing:   # already twinned (a second Apply All, even after a rename)
                continue
            a = copy.deepcopy(o_r)
            idmap = {}
            nxt = _fresh_ids(a, nxt, idmap)
            idmap[o_r.get("id")] = a.get("id")
            a.set("name", a_name)
            _retitle_ports(a, name, a_name)
            _mute(a)
            a.set("hypnomix-ab", "A")
            a.set("hypnomix-ab-of", f_r.get("id"))
            pi = a.find("PresentationInfo")
            if pi is not None:
                top += 1
                pi.set("order", str(top))
            o_pl = _find_playlist(o_root, _playlist_ref(o_r))
            if o_pl is not None and pls is not None:
                a_pl = copy.deepcopy(o_pl)
                pidmap = {}
                nxt = _fresh_ids(a_pl, nxt, pidmap)
                a_pl.set("name", (o_pl.get("name") or name) + SUFFIX)
                for k in ("orig-track-id",):
                    if a_pl.get(k) == o_r.get("id"):
                        a_pl.set(k, a.get("id"))
                # recordings the fixes re-wired: give the A regions their own copy of the original recording
                for rg in a_pl.iter("Region"):
                    for k, v in list(rg.attrib.items()):
                        if not (k.startswith("source-") or k.startswith("master-source-")):
                            continue
                        fs = f_src_by_id.get(v)
                        if fs is not None and fs.get("name") == o_names.get(v):
                            continue
                        os_ = o_src_by_id.get(v)
                        if os_ is None:
                            continue
                        clone_id = idmap.setdefault("src:" + v, None)
                        if clone_id is None:
                            clone = copy.deepcopy(os_)
                            clone_id = str(nxt)
                            nxt += 1
                            clone.set("id", clone_id)
                            srcs.append(clone)
                            idmap["src:" + v] = clone_id
                        rg.set(k, clone_id)
                pls.append(a_pl)
                if a.get("audio-playlist") is not None:
                    a.set("audio-playlist", a_pl.get("id"))
                elif a.get("playlist") is not None:
                    a.set("playlist", a_pl.get("id"))
                ds = a.find("Diskstream")
                if ds is not None:
                    ds.set("playlist", a_pl.get("name"))
            _remap_refs(a, {k: v for k, v in idmap.items() if not k.startswith("src:")})
            routes.append(a)
            existing.add(a_name)
            twinned.add(f_r.get("id"))
            pairs.append(dict(b_id=f_r.get("id"), b_name=name, a_id=a.get("id"), a_name=a_name))
        if "id-counter" in f_root.attrib:
            f_root.set("id-counter", str(nxt + 10))
        tmp = fixed.with_name(f".{fixed.name}.{time.time_ns()}.tmp")
        try:
            f_tree.write(tmp, encoding="UTF-8", xml_declaration=True)
            tmp.replace(fixed)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    # pairs from earlier Apply Alls travel with the snapshot: every "(A)" twin in it, whichever run made it
    by_id = {r.get("id"): r for r in f_root.findall("./Routes/Route")}
    pairs = []
    for r in f_root.findall("./Routes/Route"):
        b = by_id.get(r.get("hypnomix-ab-of")) if r.get("hypnomix-ab") == "A" else None
        if b is not None:
            pairs.append(dict(b_id=b.get("id"), b_name=b.get("name"), a_id=r.get("id"), a_name=r.get("name")))
    sc = pairs_path(fixed)
    if pairs:
        sc.write_text(json.dumps({"pairs": pairs}, indent=1), encoding="utf-8")
    else:
        sc.unlink(missing_ok=True)
    return pairs
