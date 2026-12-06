"""Export a HypnoMix Studio session (.ardour) to a DAWproject file (.dawproject) or a NEW REAPER project (.rpp).

    hypnomix export-project SESSION.ardour OUT.dawproject
    hypnomix export-project SESSION.ardour OUT.rpp

The session is only read; nothing is ever written into the session folder. The output file must not exist yet.
Audio is copied next to the output (inside the zip under audio/ for .dawproject, or in <name>-audio/ beside the
.rpp) with relative paths.

Carried: tracks, buses/folders, fader, pan, mute, solo, colour, audio regions (position, start in the file, length,
gain, fades, mute), MIDI regions with notes, aux sends, markers and ranges, tempo map and time signature, and
volume/pan automation. Plug-ins are named, never translated. EXPORT-REPORT.md next to the output lists every
plug-in and anything else that was not carried.
"""
import argparse
import math
import os
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.project import ardour, rpp

FORMATS = {".dawproject": "dawproject", ".rpp": "rpp"}
_DAWPROJECT_PLUGINS = {
    "VST3": "Vst3Plugin",
    "VST": "Vst2Plugin",
    "AU": "AuPlugin",
    "CLAP": "ClapPlugin",
}


def _safe_filename(name, fallback="audio"):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", str(name or "")).strip(" .")
    return s or fallback


def _inside(path, folder):
    p = Path(path).expanduser().resolve()
    f = Path(folder).expanduser().resolve()
    return p == f or f in p.parents


def _rgba_of(rt):
    pi = rt.find("PresentationInfo") if rt is not None else None
    raw = pi.get("color") if pi is not None else None
    if not raw:
        return None
    try:
        rgba = int(raw) & 0xFFFFFFFF
    except ValueError:
        return None
    return rgba or None          # 0 is "no colour set", not black


def _hex_colour(rgba):
    if rgba is None:
        return None
    r = (rgba >> 24) & 0xFF
    g = (rgba >> 16) & 0xFF
    b = (rgba >> 8) & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}"


def _reaper_colour(rgba):
    if rgba is None:
        return None
    r = (rgba >> 24) & 0xFF
    g = (rgba >> 16) & 0xFF
    b = (rgba >> 8) & 0xFF
    return 0x01000000 | (b << 16) | (g << 8) | r


def _read_vlq(data, pos):
    val = 0
    while pos < len(data):
        b = data[pos]
        pos += 1
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            break
    return val, pos


def _read_smf(path):
    """Read a standard MIDI file (.mid) -> [(start_beats, duration_beats, key, velocity, channel)]."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return []
    if len(data) < 14 or data[:4] != b"MThd":
        return []
    hdr_len = int.from_bytes(data[4:8], "big")
    division = int.from_bytes(data[12:14], "big")
    if division <= 0 or (division & 0x8000):
        return []
    tpq = float(division)
    pos = 8 + hdr_len
    notes = []
    while pos + 8 <= len(data):
        if data[pos:pos + 4] != b"MTrk":
            break
        trk_len = int.from_bytes(data[pos + 4:pos + 8], "big")
        pos += 8
        end = min(len(data), pos + trk_len)
        tick = 0
        running = 0
        active = {}
        while pos < end:
            delta, pos = _read_vlq(data, pos)
            tick += delta
            if pos >= end:
                break
            status = data[pos]
            if status & 0x80:
                pos += 1
                if status < 0xF0:
                    running = status
            else:
                status = running
            if status == 0xFF:
                if pos >= end:
                    break
                pos += 1
                length, pos = _read_vlq(data, pos)
                pos += length
            elif status in (0xF0, 0xF7):
                length, pos = _read_vlq(data, pos)
                pos += length
            elif 0x80 <= status <= 0xEF:
                kind = status & 0xF0
                ch = status & 0x0F
                if kind in (0xC0, 0xD0):
                    pos += 1
                else:
                    if pos + 1 >= end:
                        break
                    d1, d2 = data[pos], data[pos + 1]
                    pos += 2
                    if kind == 0x90 and d2 > 0:
                        active[(ch, d1)] = (tick, d2)
                    elif kind == 0x80 or (kind == 0x90 and d2 == 0):
                        st = active.pop((ch, d1), None)
                        if st is not None:
                            t0, vel = st
                            dur = max(1, tick - t0)
                            notes.append((t0 / tpq, dur / tpq, d1, vel, ch))
            else:
                break
        pos = end
    notes.sort(key=lambda x: (x[0], x[2]))
    return notes


def _midi_sources(root, session_dir):
    """Map MIDI Source id -> Path in interchange/<session>/midifiles (or session_dir)."""
    inter = session_dir / "interchange"
    dirs = [d / "midifiles" for d in inter.iterdir() if d.is_dir()] if inter.is_dir() else []
    dirs.append(session_dir)
    out = {}
    for s in root.iter("Source"):
        if s.get("type") != "midi":
            continue
        sid = s.get("id")
        name = s.get("name", "")
        if not sid or not name:
            continue
        found = None
        for d in dirs:
            cand = d / name
            if cand.is_file():
                found = cand
                break
        if found is None:
            hits = list(session_dir.rglob(Path(name).name)) if session_dir.exists() else []
            if hits:
                found = hits[0]
        if found is not None:
            out[sid] = found
    return out


def _extract_sends(rt, by_route_id):
    """Extract active internal aux sends from a Route XML element."""
    sends = []
    after_amp = False
    for p in rt.findall("Processor"):
        ptype = p.get("type", "")
        if ptype == "amp":
            after_amp = True
        elif ptype == "intsend":
            target_id = p.get("target", "")
            target = by_route_id.get(target_id)
            if target is None:
                continue
            active = ardour.yes(p.get("active", "1"))
            gc = next((c for c in p.iter("Controllable") if c.get("name") == "gaincontrol"), None)
            gain = ardour.num(gc.get("value"), 1.0) if gc is not None else 1.0
            sends.append(dict(target=target, gain=gain, pre=not after_amp, active=active))
    return sends


def _extract_markers(root, clock):
    """Extract markers and range markers from <Locations>."""
    out = []
    locs = root.find("Locations")
    if locs is None:
        return out
    for loc in locs.findall("Location"):
        flags = set((loc.get("flags") or "").split(","))
        if "IsSessionRange" in flags or "IsAutoLoop" in flags or "IsAutoPunch" in flags:
            continue
        name = loc.get("name") or "Marker"
        start = clock.pos(loc.get("start"))
        end = clock.pos(loc.get("end")) if loc.get("end") else start
        if "IsMark" in flags:
            out.append(dict(name=name, time=start, end=None))
        elif "IsRangeMarker" in flags or end > start + 1e-6:
            out.append(dict(name=name, time=start, end=end))
    out.sort(key=lambda m: (m["time"], 0 if m["end"] is None else 1))
    return out


def _extract_session(session_path):
    """Read a HypnoMix Studio session with hypnomix.project.ardour and gather all exportable data."""
    proj = ardour.read(session_path)
    root = proj.native
    version = ardour.session_version(root)
    clock, bpm, _, _ = ardour.tempo_map(root, proj.sample_rate, version, [])
    session_dir = proj.path.parent
    midi_srcs = _midi_sources(root, session_dir)
    by_route_id = {t.route_id: t for t in proj.tracks if t.route_id}

    master = next((t for t in proj.tracks if t.kind == "master"), None)
    tracks = [t for t in proj.tracks if t.kind != "master"]

    track_info = {}
    for t in tracks:
        rt = t.native
        sends = _extract_sends(rt, by_route_id) if rt is not None else []
        midi_clips = []
        if t.kind == "midi":
            for c in t.clips:
                if ardour.is_holding_region_name(c.name):
                    continue
                rg = c.native
                sid = rg.get("source-0") if rg is not None else None
                mpath = midi_srcs.get(sid) if sid else None
                start_b = clock.s_to_beats(c.start)
                end_b = clock.s_to_beats(c.end)
                len_b = max(0.0, end_b - start_b)
                off_b = clock.s_to_beats(c.take.offset) if c.take and c.take.offset else 0.0
                notes = []
                if mpath is not None:
                    for nt, nd, nk, nv, nch in _read_smf(mpath):
                        rel = nt - off_b
                        if rel + nd <= 0 or rel >= len_b:
                            continue
                        rel_clamped = max(0.0, rel)
                        dur_clamped = min(nd - (rel_clamped - rel), len_b - rel_clamped)
                        if dur_clamped > 1e-6:
                            notes.append((rel_clamped, dur_clamped, nk, nv, nch))
                midi_clips.append(dict(name=c.name or t.name, position=start_b, length=len_b,
                                       muted=c.muted, notes=notes, start_s=c.start, length_s=c.length))
        track_info[id(t)] = dict(
            rgba=_rgba_of(rt),
            sends=sends,
            midi_clips=midi_clips,
        )

    return dict(
        proj=proj,
        session_dir=session_dir,
        clock=clock,
        bpm=bpm,
        meter=proj.meter,
        tempos=clock.tempos,
        markers=_extract_markers(root, clock),
        master=master,
        tracks=tracks,
        info=track_info,
    )


def _prepare_audio_file(tk, dest_dir, cache):
    """Copy or interleave a Take's audio into dest_dir -> (filename, channels, sr, duration_s) or None."""
    paths = [Path(tk.path)] + [Path(p) for p in (tk.extra_paths or [])]
    if any(not p.is_file() for p in paths):
        return None
    key = tuple(str(p.resolve()) for p in paths)
    if key in cache:
        return cache[key]
    dest_dir.mkdir(parents=True, exist_ok=True)
    if len(paths) == 1:
        src = paths[0]
        base = _safe_filename(src.stem)
        ext = src.suffix or ".wav"
        name = f"{base}{ext}"
        k = 2
        while (dest_dir / name).exists():
            name = f"{base}_{k}{ext}"
            k += 1
        shutil.copy2(src, dest_dir / name)
        info = sf.info(str(dest_dir / name))
        res = (name, info.channels, info.samplerate, float(info.duration))
    else:
        chans = []
        sr = None
        subtype = sf.info(str(paths[0])).subtype     # keep the bit depth of the split files
        if not sf.check_format("WAV", subtype):
            subtype = "FLOAT"
        for p in paths:
            y, r = sf.read(str(p), always_2d=True)
            if sr is None:
                sr = r
            chans.append(y[:, 0])
        n = min(len(c) for c in chans)
        interleaved = np.stack([c[:n] for c in chans], axis=1)
        base = _safe_filename(re.sub(r"%[A-Za-z0-9]+$", "", paths[0].stem))   # "name%L" -> "name"
        name = f"{base}.wav"
        k = 2
        while (dest_dir / name).exists():
            name = f"{base}_{k}.wav"
            k += 1
        sf.write(str(dest_dir / name), interleaved, sr, subtype=subtype)
        res = (name, interleaved.shape[1], sr, n / float(sr))
    cache[key] = res
    return res


def _write_dawproject(data, out):
    """Write a DAWproject zip (.dawproject) readable by hypnomix.project.import_dawproject."""
    proj = data["proj"]
    tracks = data["tracks"]
    master = data["master"]
    info = data["info"]
    not_carried = []

    root = ET.Element("Project", version="1.0")
    ET.SubElement(root, "Application", name="HypnoMix", version="0.4")

    tr_el = ET.SubElement(root, "Transport")
    ET.SubElement(tr_el, "Tempo", unit="bpm", value=f"{data['bpm']:.6g}", min="20", max="999")
    ET.SubElement(tr_el, "TimeSignature", numerator=str(int(data["meter"][0])), denominator=str(int(data["meter"][1])))

    st_el = ET.SubElement(root, "Structure")
    master_ch_id = "c_master"

    # Assign stable ids to every track and channel
    tid = {id(t): f"t_{i + 1}" for i, t in enumerate(tracks)}
    cid = {id(t): f"c_{i + 1}" for i, t in enumerate(tracks)}
    vol_pid = {id(t): f"p_vol_{i + 1}" for i, t in enumerate(tracks)}
    pan_pid = {id(t): f"p_pan_{i + 1}" for i, t in enumerate(tracks)}

    def add_devices(ch_el, devs):
        if not devs:
            return
        d_el = ET.SubElement(ch_el, "Devices")
        for d in devs:
            tag = _DAWPROJECT_PLUGINS.get(d.kind, "Device")
            ET.SubElement(d_el, tag, deviceName=d.name, deviceRole="audioFX", enable="true" if d.on else "false")

    def build_track_el(parent_el, t):
        ti = info[id(t)]
        if t.kind in ("folder", "return"):
            ctype = "tracks"
            role = "effect" if t.kind == "return" else "submix"
        elif t.kind == "midi":
            ctype = "notes"
            role = "regular"
        else:
            ctype = "audio"
            role = "regular"
        attrs = dict(contentType=ctype, name=t.name, id=tid[id(t)])
        hx = _hex_colour(ti["rgba"])
        if hx:
            attrs["color"] = hx
        tel = ET.SubElement(parent_el, "Track", **attrs)
        dest = cid[id(t.parent)] if t.parent is not None and id(t.parent) in cid else master_ch_id
        ch = ET.SubElement(tel, "Channel", role=role, id=cid[id(t)], destination=dest,
                           solo="true" if t.solo else "false")
        ET.SubElement(ch, "Volume", id=vol_pid[id(t)], unit="linear", value=f"{t.volume:.8g}", min="0", max="2")
        pan_norm = max(0.0, min(1.0, (t.pan + 1.0) / 2.0))
        ET.SubElement(ch, "Pan", id=pan_pid[id(t)], unit="normalized", value=f"{pan_norm:.8g}", min="0", max="1")
        ET.SubElement(ch, "Mute", value="true" if t.muted else "false")
        active_sends = [s for s in ti["sends"] if s["active"] and id(s["target"]) in cid]
        if active_sends:
            s_el = ET.SubElement(ch, "Sends")
            for s in active_sends:
                send = ET.SubElement(s_el, "Send", destination=cid[id(s["target"])],
                                     type="pre" if s["pre"] else "post")
                ET.SubElement(send, "Volume", unit="linear", value=f"{s['gain']:.8g}", min="0", max="2")
                ET.SubElement(send, "Enable", value="true")
        off_sends = [s for s in ti["sends"] if not s["active"]]
        if off_sends:
            not_carried.append(f"{t.name}: {len(off_sends)} switched-off send(s)")
        add_devices(ch, t.devices)
        if t.polarity:
            not_carried.append(f"{t.name}: polarity flip (not carried in DAWproject)")
        for child in tracks:
            if child.parent is t:
                build_track_el(tel, child)

    for t in tracks:
        if t.parent is None or id(t.parent) not in tid:
            build_track_el(st_el, t)

    m_ch = ET.SubElement(st_el, "Channel", role="master", id=master_ch_id)
    m_vol = master.volume if master is not None else 1.0
    ET.SubElement(m_ch, "Volume", unit="linear", value=f"{m_vol:.8g}", min="0", max="2")
    if master is not None:
        add_devices(m_ch, master.devices)

    arr = ET.SubElement(root, "Arrangement", id="arr")
    ta = ET.SubElement(arr, "TempoAutomation", unit="bpm", timeUnit="beats")
    ET.SubElement(ta, "Target")
    for q, _, qpm, k in data["tempos"]:
        ET.SubElement(ta, "RealPoint", time=f"{q:.8g}", value=f"{qpm:.8g}",
                      interpolation="linear" if abs(k) > 1e-12 else "hold")

    if data["markers"]:
        mk = ET.SubElement(arr, "Markers", timeUnit="seconds")
        for m in data["markers"]:
            ET.SubElement(mk, "Marker", time=f"{m['time']:.8g}", name=m["name"])
            if m["end"] is not None:
                not_carried.append(f"range marker {m['name']!r}: exported as a point marker at {m['time']:.2f} s")

    lanes_root = ET.SubElement(arr, "Lanes", timeUnit="seconds")

    import tempfile
    staging = Path(tempfile.mkdtemp(prefix="hypnomix-export-dp-"))
    audio_dir = staging / "audio"
    cache = {}
    try:
        for t in tracks:
            ti = info[id(t)]
            tl = ET.SubElement(lanes_root, "Lanes", track=tid[id(t)])
            if t.kind == "audio" and t.clips:
                cl = ET.SubElement(tl, "Clips", timeUnit="seconds")
                for c in t.clips:
                    if ardour.is_holding_region_name(c.name):
                        continue
                    tk = c.take
                    if tk is None or tk.kind != "audio" or tk.path is None:
                        continue
                    prepared = _prepare_audio_file(tk, audio_dir, cache)
                    if prepared is None:
                        not_carried.append(f"{t.name} / {c.name or 'region'}: missing audio file {tk.path.name}")
                        continue
                    fname, nch, sr, dur = prepared
                    attrs = dict(
                        name=c.name or Path(fname).stem,
                        time=f"{c.start:.10g}",
                        duration=f"{c.length:.10g}",
                        playStart=f"{max(0.0, tk.offset):.10g}",
                        contentTimeUnit="seconds",
                        enable="false" if c.muted else "true",
                    )
                    if c.fade_in > 0 or c.fade_out > 0:
                        attrs["fadeTimeUnit"] = "seconds"
                        if c.fade_in > 0:
                            attrs["fadeInTime"] = f"{c.fade_in:.10g}"
                        if c.fade_out > 0:
                            attrs["fadeOutTime"] = f"{c.fade_out:.10g}"
                    cel = ET.SubElement(cl, "Clip", **attrs)
                    ael = ET.SubElement(cel, "Audio", channels=str(nch), sampleRate=str(sr), duration=f"{dur:.10g}")
                    ET.SubElement(ael, "File", path=f"audio/{fname}")
                    if abs(c.level - 1.0) > 1e-4:
                        not_carried.append(f"{t.name} / {c.name or 'region'}: clip gain "
                                           f"({20 * math.log10(abs(c.level)):+.2f} dB) is not carried in DAWproject")
                    if c.envelope:
                        not_carried.append(f"{t.name} / {c.name or 'region'}: region gain envelope (not carried in DAWproject)")
            elif t.kind == "midi" and ti["midi_clips"]:
                cl = ET.SubElement(tl, "Clips", timeUnit="beats")
                for mc in ti["midi_clips"]:
                    cel = ET.SubElement(cl, "Clip", name=mc["name"], time=f"{mc['position']:.10g}",
                                        duration=f"{mc['length']:.10g}", playStart="0",
                                        enable="false" if mc["muted"] else "true")
                    nel = ET.SubElement(cel, "Notes", timeUnit="beats")
                    for nt, nd, nk, nv, nch in mc["notes"]:
                        ET.SubElement(nel, "Note", time=f"{nt:.10g}", duration=f"{nd:.10g}",
                                      channel=str(nch), key=str(nk), vel=f"{nv / 127.0:.6f}")

            for env_name, pts in t.envelopes.items():
                if env_name == "Volume" and pts:
                    pel = ET.SubElement(tl, "Points", unit="linear", timeUnit="seconds")
                    ET.SubElement(pel, "Target", parameter=vol_pid[id(t)], expression="volume")
                    for pt_t, pt_v in pts:
                        ET.SubElement(pel, "RealPoint", time=f"{pt_t:.10g}", value=f"{pt_v:.8g}")
                elif env_name == "Pan" and pts:
                    pel = ET.SubElement(tl, "Points", unit="normalized", timeUnit="seconds")
                    ET.SubElement(pel, "Target", parameter=pan_pid[id(t)], expression="pan")
                    for pt_t, pt_v in pts:
                        ET.SubElement(pel, "RealPoint", time=f"{pt_t:.10g}",
                                      value=f"{max(0.0, min(1.0, (pt_v + 1.0) / 2.0)):.8g}")
                elif pts:
                    not_carried.append(f"{t.name}: {env_name} automation (not carried)")

        xml_bytes = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")
        try:
            fh = open(out, "xb")
        except FileExistsError:
            raise SystemExit(f"{out.name} already exists: choose a new name (nothing is ever overwritten)") from None
        try:
            with fh, zipfile.ZipFile(fh, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("project.xml", xml_bytes)
                if audio_dir.is_dir():
                    for af in sorted(audio_dir.iterdir()):
                        if af.is_file():
                            zf.write(af, f"audio/{af.name}")
        except BaseException:
            try:
                os.unlink(out)
            except OSError:
                pass
            raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    return not_carried


def _order_for_rpp(tracks):
    """Order tracks so children immediately follow their parent folder, returning [(track, isbus_a, isbus_b)]."""
    children = {}
    roots = []
    track_ids = {id(t) for t in tracks}
    for t in tracks:
        if t.parent is not None and id(t.parent) in track_ids:
            children.setdefault(id(t.parent), []).append(t)
        else:
            roots.append(t)

    ordered = []

    def emit(t, close_after=0):
        kids = children.get(id(t), [])
        if kids:
            ordered.append([t, 1, 1])
            for idx, k in enumerate(kids):
                emit(k, close_after=(close_after + 1 if idx == len(kids) - 1 else 0))
        else:
            if close_after:
                ordered.append([t, 2, -close_after])
            else:
                ordered.append([t, 0, 0])

    for r in roots:
        emit(r, 0)
    return ordered


def _midi_chunk_for_rpp(mc):
    """Build a REAPER <SOURCE MIDI> chunk for one MIDI clip."""
    tpq = 960
    src = rpp.Chunk(["SOURCE", "MIDI"])
    src.add(rpp.Line(["HASDATA", 1, tpq, "QN"]))
    events = []
    for nt, nd, nk, nv, nch in mc["notes"]:
        t0 = max(0, int(round(nt * tpq)))
        t1 = max(t0 + 1, int(round((nt + nd) * tpq)))
        ch = int(nch) & 0x0F
        key = max(0, min(127, int(nk)))
        vel = max(1, min(127, int(nv)))
        events.append((t0, 1, f"{0x90 | ch:02x}", f"{key:02x}", f"{vel:02x}"))
        events.append((t1, 0, f"{0x80 | ch:02x}", f"{key:02x}", "00"))
    events.sort(key=lambda e: (e[0], e[1]))
    last = 0
    for tick, _, s, d1, d2 in events:
        src.add(rpp.Line(["E", tick - last, s, d1, d2]))
        last = tick
    end_tick = max(last, int(round(mc["length"] * tpq)))
    src.add(rpp.Line(["E", end_tick - last, "b0", "7b", "00"]))
    return src


def _write_rpp(data, out):
    """Build and save a NEW .rpp project using hypnomix.project.rpp."""
    proj = data["proj"]
    tracks = data["tracks"]
    master = data["master"]
    info = data["info"]
    not_carried = []

    root = rpp.Chunk(["REAPER_PROJECT", 0.1, "7.0", 0])
    root.add(rpp.Line(["TEMPO", data["bpm"], int(data["meter"][0]), int(data["meter"][1])]))
    root.add(rpp.Line(["SAMPLERATE", int(proj.sample_rate), 0, 0]))
    if master is not None:
        root.add(rpp.Line(["MASTER_VOLUME", master.volume, master.pan]))

    for idx, m in enumerate(data["markers"], 1):
        if m["end"] is None:
            root.add(rpp.Line(["MARKER", idx, m["time"], m["name"], 0]))
        else:
            root.add(rpp.Line(["MARKER", idx, m["time"], m["name"], 1]))
            root.add(rpp.Line(["MARKER", idx, m["end"], "", 1]))

    if len(data["tempos"]) > 1:
        tenv = rpp.Chunk(["TEMPOENVEX"])
        tenv.add(rpp.Line(["ACT", 1, -1]))
        for _, secs, qpm, k in data["tempos"]:
            shape = 0 if abs(k) > 1e-12 else 1
            tenv.add(rpp.Line(["PT", secs, qpm, shape]))
        root.add(tenv)

    ordered = _order_for_rpp(tracks)
    idx_by_id = {id(t): i for i, (t, _, _) in enumerate(ordered)}

    # Collect AUXRECV lines per target track
    recvs = {id(t): [] for t in tracks}
    for t, _, _ in ordered:
        for s in info[id(t)]["sends"]:
            if not s["active"]:
                not_carried.append(f"{t.name}: switched-off send to {s['target'].name}")
                continue
            if id(s["target"]) in recvs:
                recvs[id(s["target"])].append((idx_by_id[id(t)], 3 if s["pre"] else 0, s["gain"]))

    audio_rel_dir = f"{_safe_filename(out.stem)}-audio"
    audio_dir = out.parent / audio_rel_dir
    cache = {}

    for t, bus_a, bus_b in ordered:
        ti = info[id(t)]
        tr = rpp.Chunk(["TRACK"])
        tr.add(rpp.Line(["NAME", t.name]))
        col = _reaper_colour(ti["rgba"])
        if col is not None:
            tr.add(rpp.Line(["PEAKCOL", col]))
        tr.add(rpp.Line(["VOLPAN", t.volume, t.pan, -1, -1, 1]))
        tr.add(rpp.Line(["MUTESOLO", 1 if t.muted else 0, 1 if t.solo else 0, 0]))
        if t.polarity:
            tr.add(rpp.Line(["IPHASE", 1]))
        if bus_a or bus_b:
            tr.add(rpp.Line(["ISBUS", bus_a, bus_b]))
        for src_idx, mode, gain in recvs.get(id(t), []):
            tr.add(rpp.Line(["AUXRECV", src_idx, mode, gain, 0, 0, 0, 0, 0, 0, "-1:U", 0, -1, ""]))

        for env_name, pts in t.envelopes.items():
            if env_name == "Volume" and pts:
                env = rpp.Chunk(["VOLENV2"])
                env.add(rpp.Line(["ACT", 1, -1]))
                for pt_t, pt_v in pts:
                    env.add(rpp.Line(["PT", pt_t, pt_v, 0]))
                tr.add(env)
            elif env_name == "Pan" and pts:
                env = rpp.Chunk(["PANENV2"])
                env.add(rpp.Line(["ACT", 1, -1]))
                for pt_t, pt_v in pts:
                    env.add(rpp.Line(["PT", pt_t, pt_v, 0]))
                tr.add(env)
            elif pts:
                not_carried.append(f"{t.name}: {env_name} automation (not carried)")

        if t.kind == "audio":
            for c in t.clips:
                if ardour.is_holding_region_name(c.name):
                    continue
                tk = c.take
                if tk is None or tk.kind != "audio" or tk.path is None:
                    continue
                prepared = _prepare_audio_file(tk, audio_dir, cache)
                if prepared is None:
                    not_carried.append(f"{t.name} / {c.name or 'region'}: missing audio file {tk.path.name}")
                    continue
                fname, _, _, _ = prepared
                it = rpp.Chunk(["ITEM"])
                it.add(rpp.Line(["POSITION", c.start]))
                it.add(rpp.Line(["LENGTH", c.length]))
                it.add(rpp.Line(["LOOP", 0]))
                it.add(rpp.Line(["MUTE", 1 if c.muted else 0, 0]))
                it.add(rpp.Line(["FADEIN", 0, c.fade_in, 0, 1, 0, 0, 0]))
                it.add(rpp.Line(["FADEOUT", 0, c.fade_out, 0, 1, 0, 0, 0]))
                it.add(rpp.Line(["VOLPAN", c.gain, 0, tk.gain, 0]))
                it.add(rpp.Line(["SOFFS", max(0.0, tk.offset)]))
                it.add(rpp.Line(["NAME", c.name or Path(fname).stem]))
                ext = Path(fname).suffix.lower()
                src_type = {".flac": "FLAC", ".mp3": "MP3", ".ogg": "VORBIS", ".aif": "AIFF", ".aiff": "AIFF"}.get(ext, "WAVE")
                src = rpp.Chunk(["SOURCE", src_type])
                src.add(rpp.Line(["FILE", f"{audio_rel_dir}/{fname}"]))
                it.add(src)
                if c.envelope:
                    not_carried.append(f"{t.name} / {c.name or 'region'}: region gain envelope (not carried in .rpp)")
                tr.add(it)
        elif t.kind == "midi":
            for mc in ti["midi_clips"]:
                it = rpp.Chunk(["ITEM"])
                it.add(rpp.Line(["POSITION", mc["start_s"]]))
                it.add(rpp.Line(["LENGTH", mc["length_s"]]))
                it.add(rpp.Line(["LOOP", 0]))
                it.add(rpp.Line(["MUTE", 1 if mc["muted"] else 0, 0]))
                it.add(rpp.Line(["NAME", mc["name"]]))
                it.add(_midi_chunk_for_rpp(mc))
                tr.add(it)

        root.add(tr)

    rpp.save(root, out)
    return not_carried


def _write_report(data, out, fmt, not_carried):
    """Write EXPORT-REPORT.md next to the output file."""
    proj = data["proj"]
    master = data["master"]
    rep = out.parent / "EXPORT-REPORT.md"
    k = 2
    while rep.exists():
        rep = out.parent / f"EXPORT-REPORT-{k}.md"
        k += 1
    lines = [
        f"# Export report: {out.name}",
        "",
        f"- Source session: `{proj.path.name}`",
        f"- Format: `{fmt}`",
        f"- Sample rate: {proj.sample_rate} Hz, tempo: {data['bpm']:g} BPM ({proj.meter_text})",
        f"- Tracks exported: {len(data['tracks'])}",
        "",
        "## Plug-ins (named only, not translated)",
        "",
    ]
    any_fx = False
    for t in data["tracks"]:
        if t.devices:
            any_fx = True
            names = ", ".join(f"{d.name} ({d.kind})" if d.kind else d.name for d in t.devices)
            lines.append(f"- **{t.name}**: {names}")
    if master is not None and master.devices:
        any_fx = True
        names = ", ".join(f"{d.name} ({d.kind})" if d.kind else d.name for d in master.devices)
        lines.append(f"- **Master**: {names}")
    if not any_fx:
        lines.append("- None.")

    lines += ["", "## Not carried", ""]
    items = list(not_carried)
    if any_fx:
        items.append("plug-in settings and state (each track's plug-ins are listed above by name)")
    if proj.groups:
        items.append(f"{len(proj.groups)} route group(s) (mix-group linking is not carried)")
    for w in getattr(proj, "warnings", []):
        if not w.startswith("the session has a tempo map"):     # the tempo map is carried
            items.append(w)
    if items:
        for item in items:
            lines.append(f"- {item}")
    else:
        lines.append("- Everything in the session was carried.")
    lines.append("")
    rep.write_text("\n".join(lines), encoding="utf-8")
    return rep


def export_session(session, out):
    """Export SESSION (.ardour or session folder) to OUT (.dawproject or .rpp). -> (out_path, report_path, summary)."""
    out_p = Path(out).expanduser().resolve()
    fmt = FORMATS.get(out_p.suffix.lower())
    if fmt is None:
        raise SystemExit(f"{out_p.name}: unknown export format (use .dawproject or .rpp)")
    rpp.check_new(out_p)
    data = _extract_session(session)
    if _inside(out_p, data["session_dir"]):
        raise SystemExit(f"{out_p.name}: refusing to write inside the session folder; choose a folder outside it")
    if fmt == "dawproject":
        not_carried = _write_dawproject(data, out_p)
    else:
        not_carried = _write_rpp(data, out_p)
    rep = _write_report(data, out_p, fmt, not_carried)
    n_tracks = len(data["tracks"])
    n_audio = sum(len(t.clips) for t in data["tracks"] if t.kind == "audio")
    n_midi = sum(len(data["info"][id(t)]["midi_clips"]) for t in data["tracks"] if t.kind == "midi")
    summary = f"{fmt}: {n_tracks} track(s), {n_audio} audio region(s), {n_midi} MIDI region(s)"
    return out_p, rep, summary


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix export-project", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session", help="the HypnoMix Studio session (.ardour file or session folder; only read)")
    ap.add_argument("out", help="the new output file (.dawproject or .rpp; must not exist yet)")
    a = ap.parse_args(argv)
    out_p, rep, summary = export_session(a.session, a.out)
    print(f"wrote {out_p}")
    print(f"  {summary}; report: {rep}")
