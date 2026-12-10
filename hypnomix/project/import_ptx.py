"""Read a .ptx / .ptf / .pts session into the import model (hypnomix.project.importer).

The session is read by the engine's reader for these sessions (hypnomix-ptdump, which comes with the HypnoMix Studio
add-on, for Apple-silicon Macs, and a beta for Intel Macs and Windows; without it this cannot run). What it
gives: tracks (by name, in order), audio regions (position, start in the file, length) with their files from the
session's Audio Files folder, and MIDI regions with their notes. What the session file does not give this reader, and
the report says so: fader, pan, mute, solo, sends, plug-ins, clip gain, fades, tempo and meter (the session is made
at 120 BPM, 4/4; audio sits at its exact time either way), markers and playlists other than the active one.

A stereo track is kept there as two mono files (Name.L, Name.R): both are carried, as one stereo region.
"""
import math
import re
from pathlib import Path

from hypnomix.project import engine_tools

PT_TICKS_PER_BEAT = 960000          # MIDI note ticks
# A MIDI region's start is divided by this, which at this reader's 120 BPM is the same as dividing a tick count by
# PT_TICKS_PER_BEAT: a region's start is taken to be ticks on the same clock as its notes, so it sits on a bar and
# not at a number of seconds. Read in the engine's own source on 2026-12-04 (hypnomix-daw, `main` 336ede3 and
# `engine-0.4.0` 7439361, both the same, and the same as upstream b38ef9b):
#   - its .ptx import, libs/ardour/import_pt.cc:492, computes a MIDI region's samples as
#     `startpos * srate / 1920000.`, and the notes inside at `pos / 960000.` into beats;
#   - the value it divides is built in libs/ptformat/ptformat.cc:1302-1305 as `start - ZERO_TICKS` times a
#     sample-rate factor: a tick count, with nothing musical scaled out of it.
# That import is fixed at 120 BPM, where 1,920,000 ticks to the second and 960,000 to the beat are one number, so
# its constant says nothing about which of the two the value is; the tick epoch it subtracts does. This only
# matters once a session-info text gives another tempo, where a region keeps its beats
# (import_project.add_session_info). Not checked against a real session: what this reader is fed is whatever
# hypnomix-ptdump prints as a region `start`, and that tool is not on this computer and has no source here.
PT_TICKS_PER_SEC = 1920000
SEARCH_LIMIT = 20000                # files looked at when an audio file is not in Audio Files


def _index(folder):
    found = {}
    n = 0
    for p in folder.rglob("*"):
        n += 1
        if n > SEARCH_LIMIT:
            break
        if p.is_file():
            found.setdefault(p.name.lower(), p)
    return found


def _valid_rate(raw, default=48000):
    if raw is None or isinstance(raw, bool):
        return default
    try:
        fv = float(raw)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(fv):
        return default
    iv = int(round(fv))
    return iv if 8000 <= iv <= 384000 else default


def read(path):
    path = Path(path).expanduser().resolve()
    data = engine_tools.run("hypnomix-ptdump", path)
    if not isinstance(data, dict):
        raise ValueError("session dump did not return a JSON object")
    rate = _valid_rate(data.get("rate"), 48000)
    folder = path.parent
    audio_dir = folder / "Audio Files"
    audio_root = audio_dir.resolve()
    files = {}
    index = None

    def locate(name):
        nonlocal index
        if not name or not isinstance(name, str):
            return None
        if name in files:
            return files[name]
        norm = name.replace("\\", "/")
        raw_p = Path(norm)
        if raw_p.is_absolute() or re.match(r"^[A-Za-z]:", norm) or ".." in raw_p.parts:
            files[name] = None
            return None
        cand = (audio_dir / raw_p).resolve()
        try:
            cand.relative_to(audio_root)
        except ValueError:
            files[name] = None
            return None
        if cand.is_file():
            files[name] = cand
            return cand
        if index is None:
            index = _index(folder)
        base = raw_p.name
        if not base or base in (".", ".."):
            files[name] = None
            return None
        p = index.get(base.lower()) or (audio_dir / base)    # not found: named in the report
        files[name] = p
        return p

    from hypnomix.project.importer import Budget
    budget = Budget(path.name)
    tracks, order, empty, malformed = {}, [], 0, 0
    for t in data.get("tracks", []):
        if not isinstance(t, dict):
            malformed += 1
            continue
        name = t.get("name") or f"Audio {t.get('index', 0) + 1}"
        key = re.sub(r"\.(L|R)$", "", name)              # a stereo track's two mono halves are one track
        tr = tracks.get(key)
        if tr is None:
            budget.add(tracks=1)
            tr = tracks[key] = dict(name=key, kind="audio", regions=[], midi=[], notes=[])
            order.append(key)
        r = t.get("region")
        if not isinstance(r, dict):
            empty += 1
            continue
        if not r.get("length"):
            empty += 1
            continue
        if "start" not in r or r.get("start") is None:
            malformed += 1
            continue
        try:
            start_val = float(r["start"])
            off_val = float(r.get("offset", 0) or 0)
            len_val = float(r["length"])
        except (TypeError, ValueError, OverflowError):
            malformed += 1
            continue
        if not (math.isfinite(start_val) and math.isfinite(off_val) and math.isfinite(len_val)) or len_val <= 0:
            malformed += 1
            continue
        budget.add(regions=1)
        f = locate(r.get("file"))
        reg = dict(name=r.get("name") or "", file=f, position=start_val / rate, start=off_val / rate,
                   length=len_val / rate)
        # the other half of a stereo pair at the same place: one stereo region, both files' channels
        twin = next((x for x in tr["regions"] if abs(x["position"] - reg["position"]) < 1 / rate and
                     abs(x["length"] - reg["length"]) < 1 / rate and x.get("pair") is None and x["file"] != f), None)
        if twin is not None and re.search(r"\.(L|R)$", name):
            twin["pair"] = reg
            continue
        tr["regions"].append(reg)
    for t in data.get("miditracks", []):
        name = t.get("name") or f"MIDI {t.get('index', 0) + 1}"
        key = f"midi:{name}"
        tr = tracks.get(key)
        if tr is None:
            budget.add(tracks=1)
            tr = tracks[key] = dict(name=name, kind="midi", regions=[], midi=[], notes=[])
            order.append(key)
        r = t.get("region") or {}
        budget.add(regions=1, notes=len(r.get("notes", [])))
        notes = [(pos / PT_TICKS_PER_BEAT, ln / PT_TICKS_PER_BEAT, key_, vel) for pos, ln, key_, vel in r.get("notes", [])]
        length = max([r.get("length", 0) / PT_TICKS_PER_BEAT] + [n[0] + n[1] for n in notes])
        tr["midi"].append(dict(name=r.get("name") or name, position=r.get("start", 0) / PT_TICKS_PER_SEC * 2,
                               length=length, notes=notes))

    out = []
    for key in order:
        tr = tracks[key]
        for r in tr["regions"]:
            pair = r.pop("pair", None)
            if pair is not None:                  # the two mono halves of a stereo region: one region, L then R
                left_first = not re.search(r"[._ -]R(\.\w+)?$", r["file"].name if r["file"] else "")
                r["files"] = [r["file"], pair["file"]] if left_first else [pair["file"], r["file"]]
        out.append(tr)
    mixer = ("fader, pan, mute and solo, sends and buses, plug-ins and instruments: a .ptx session file keeps these "
             "where this reader cannot read them; set them in the new session")
    markers = "markers (a session-info text export beside the session brings them in)"
    tempo = ("tempo and meter (the session is at 120 BPM 4/4; audio is placed at its exact time either way, MIDI in "
             "the session's own ticks at 120 BPM)")
    midi_basis = ("where a MIDI region sits if another tempo comes in: it keeps the bar it is on, so it moves in "
                  "seconds with the tempo, and audio does not. That is read from how a .ptx session counts a MIDI "
                  "region's start (in ticks, like its notes) and has not been checked against a real session: "
                  "check your MIDI regions sit where you left them")
    not_carried = ["MIDI controllers and per-note expression are not read from .ptx sessions", mixer,
                   "clip gain and fades", markers, tempo, "inactive playlists and hidden tracks"] + \
        ([f"{empty} region(s) of zero length: not carried"] if empty else [])
    # the lines a session-info text beside the session can fill (import_project.add_session_info): line -> in its place
    gaps = dict(mixer=(mixer, "fader, pan, sends and buses, plug-in and instrument settings: a .ptx session file keeps "
                              "these where this reader cannot read them; set them in the new session (mute and solo "
                              "come from the session-info text, the plug-ins are listed by name)"),
                markers=(markers, None),
                tempo=(tempo, "tempo and time signature changes: the session-info text gives one of each (the "
                              "first), used for the whole session. " + midi_basis))
    warnings = [f"{malformed} malformed region(s) skipped"] if malformed else []
    return dict(name=path.stem, source=path, daw=f".ptx session (version {data.get('version', '?')})", rate=rate,
                bpm=120.0, tempo=[], num=4, den=4, markers=[], tracks=out, not_carried=not_carried, warnings=warnings,
                tempo_assumed=True, gaps=gaps)
