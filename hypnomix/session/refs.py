#!/usr/bin/env python3
"""Check that every audio file a Live set uses can be found (how Live resolves it: the absolute
Path first, then RelativePath against the set's folder). Reports missing files per track.

Usage: hypnomix refs SET.als [...]   (exit code 1 if anything is missing)
"""
import gzip, sys, os, xml.etree.ElementTree as ET
from hypnomix.core import netpath
from hypnomix.core.gz import read_gz
from pathlib import Path


def _inside(path, folder):
    """True when `path` lies in `folder` (both already resolved). By path parts, not by text: "/Music/Song 2" is
    not inside "/Music/Song"."""
    try:
        path.relative_to(folder)
        return True
    except ValueError:
        return False


def check(als, root=None):
    """(sample refs seen, {track: missing files}, folders outside the set's own). `root`: the set already parsed (a
    caller that has it saves a second read of the whole file)."""
    als = Path(als)
    r = ET.fromstring(read_gz(als)) if root is None else root
    seen, missing, outside = 0, {}, set()
    try:
        home = als.parent.resolve()
    except (OSError, RuntimeError):
        home = als.parent.absolute()
    found = {}                              # (path, rel) -> (found, outside folder or None): one look per file, not per clip
    tracks = r.find(".//Tracks")
    for t in list(tracks if tracks is not None else []) + [x for x in (r.find(".//MainTrack"), r.find(".//MasterTrack")) if x is not None]:
        name = t.find("./Name/EffectiveName").get("Value") if t.find("./Name/EffectiveName") is not None else "Main"
        for sr in t.iter("SampleRef"):
            fr = sr.find("./FileRef")
            if fr is None:
                continue
            p = fr.find("./Path"); rp = fr.find("./RelativePath")
            path = (p.get("Value") if p is not None else "") or ""
            rel = (rp.get("Value") if rp is not None else "") or ""
            if not path and not rel:
                continue
            seen += 1
            if (path, rel) not in found:
                was = path, rel
                path, rel = str(netpath.local(path, home)), str(netpath.local(rel, home))   # another computer is never asked
                try:
                    ok = bool((path and Path(path).exists()) or (rel and (als.parent / rel).exists()))
                    away = None
                    if ok and path and not _inside(Path(path).resolve(), home):
                        away = str(Path(path).parent)
                except (OSError, RuntimeError, ValueError):      # a name the system refuses, a link that loops
                    ok, away = False, None
                path, rel = was
                found[(path, rel)] = (ok, away)
            ok, away = found[(path, rel)]
            if not ok:
                missing.setdefault(name, set()).add(path or rel)
            elif away:
                outside.add(away)
    return seen, missing, outside


if __name__ == "__main__":
    bad = 0
    for a in sys.argv[1:]:
        seen, missing, outside = check(a)
        n = sum(len(v) for v in missing.values())
        bad += n
        print(f"{'OK ' if not n else 'MISSING'} {a}: {seen} sample refs, {n} missing" + (f", uses files outside its folder: {sorted(outside)[:3]}" if outside else ""))
        for t, s in missing.items():
            print(f"   {t}: {sorted(s)[:3]}")
    sys.exit(1 if bad else 0)
