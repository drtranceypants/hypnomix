"""Read an Ableton Live set (.als) into the shared model (`model.Project`).

Positions are converted from beats to seconds at the set's tempo (a constant tempo, as the rest of HypnoMix
assumes for Live). Rendering is delegated to `hypnomix.session.render.render_track`, the renderer every Live
tool already uses, so a track renders identically through the model and through `hypnomix render`.
"""
import gzip
import math
from hypnomix.core.gz import read_gz
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.project.model import Clip, Device, Project, Take, TakeLane, Track, quarters_per_bar

KIND = {"AudioTrack": "audio", "MidiTrack": "midi", "GroupTrack": "folder", "ReturnTrack": "return"}
NOT_DEVICES = {"On", "LomId", "LomIdView", "IsExpanded", "ParametersListWrapper", "Pointee", "UserName"}


def _v(el, path, cast=str, default=None):
    e = el.find(path) if el is not None else None
    if e is None or e.get("Value") is None:
        return default
    try:
        x = cast(e.get("Value"))
    except ValueError:
        return default
    if isinstance(x, float) and not math.isfinite(x):          # "nan" / "inf" in a damaged set: as if it were not there
        return default
    return x


def _bool(x):
    return x == "true"


def read(path):
    from hypnomix.session import automation as aa
    from hypnomix.session import smooth as S
    from hypnomix.session.render import render_track

    path = Path(path).expanduser().resolve()
    root = ET.fromstring(read_gz(path))
    from hypnomix.session import liveversion as LV
    LV.warn_read(root)                           # a set from a newer Live: one warning line, never a refusal
    raw_tempo = _v(root, ".//Tempo/Manual", float, 120.0)
    tempo = raw_tempo if (raw_tempo is not None and math.isfinite(raw_tempo) and 1.0 <= raw_tempo <= 999.0) else 120.0
    sig = (_v(root, ".//TimeSignatures/RemoteableTimeSignature/Numerator", int, 4),
           _v(root, ".//TimeSignatures/RemoteableTimeSignature/Denominator", int, 4))
    bpb = quarters_per_bar(*sig)                     # quarter notes per bar: 6/8 is 3
    spb = 60.0 / tempo
    proj = Project(path=path, daw="live", tempo=tempo, beats_per_bar=bpb, native=root, meter=(sig[0] or 4, sig[1] or 4))
    proj.warnings = []
    by_id = {}
    tracks_el = root.find(".//Tracks")              # a set with no track list (damaged, or cut short) has no tracks
    for i, t in enumerate(tracks_el if tracks_el is not None else ()):
        name = _v(t, "./Name/EffectiveName", str, f"Track {i + 1}")
        clips = []
        unread = [0]

        def audio_clip(c):
            """The clip, or None for one the set does not describe (no number where its start, end, fade or a warp
            marker should be, a file path the system will not look at): left out and counted, the rest is read."""
            try:
                for wm in c.findall("./WarpMarkers/WarpMarker"):
                    b_raw, s_raw = wm.get("BeatTime"), wm.get("SecTime")
                    if b_raw is None or s_raw is None:
                        raise ValueError("unreadable warp marker")
                    if not (math.isfinite(float(b_raw)) and math.isfinite(float(s_raw))):
                        raise ValueError("unreadable warp marker")
                ci = S.clip_info(c, path.parent, tempo)
                nums = (ci["start"], ci["end"], ci["fade_in"], ci["fade_out"], ci["gain"])
                if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in nums):
                    raise ValueError("not a number")
                take = Take(name=ci["name"], path=ci["path"], gain=ci["gain"], kind="audio", native=c)
                return Clip(name=ci["name"], start=ci["start"] * spb, length=(ci["end"] - ci["start"]) * spb,
                            takes=[take], gain=1.0, loop=ci["loop_on"], fade_in=ci["fade_in"] * spb,
                            fade_out=ci["fade_out"] * spb, muted=ci["disabled"],
                            stretch_markers=max(0, len(ci["markers"]) - 2) if ci["warped"] else 0, native=c)
            except (OSError, TypeError, ValueError, AttributeError):
                unread[0] += 1
                return None
        # take lanes: the takes the comp was made from (not heard); their clips are not the track's clips
        lanes, in_lanes = [], set()
        for k, tl in enumerate(t.findall("./TakeLanes/TakeLanes/TakeLane"), 1):
            lc = [c for c in tl.iter("AudioClip") if c.find("./CurrentStart") is not None]
            in_lanes.update(id(c) for c in tl.iter("AudioClip"))
            in_lanes.update(id(c) for c in tl.iter("MidiClip"))
            lanes.append(TakeLane(name=_v(tl, "./Name", str, "") or f"Take {k}", number=k,
                                  clips=sorted((x for x in map(audio_clip, lc) if x is not None),
                                               key=lambda c: c.start), native=tl))
        for c in t.iter("AudioClip"):
            if c.find("./CurrentStart") is None or id(c) in in_lanes:
                continue
            made = audio_clip(c)
            if made is not None:
                clips.append(made)
        for c in t.iter("MidiClip"):
            if id(c) in in_lanes:
                continue
            s, e = _v(c, "./CurrentStart", float), _v(c, "./CurrentEnd", float)
            if s is None or e is None:
                continue
            clips.append(Clip(name=_v(c, "./Name", str, ""), start=s * spb, length=(e - s) * spb,
                              takes=[Take(name="", kind="midi", native=c)],
                              muted=_v(c, "./Disabled", _bool, False), native=c))
        devs = []
        chain = t.find("./DeviceChain/DeviceChain/Devices")
        for d in (list(chain) if chain is not None else []):
            label = _v(d, "./UserName", str, "") or _v(d, "./PluginDesc//PlugName", str, "") or d.tag
            devs.append(Device(name=label, kind="Live" if d.tag not in ("PluginDevice", "AuPluginDevice") else "Plug-in",
                               on=_v(d, "./On/Manual", _bool, True), native=d))
        envs = {}
        if t.find("./DeviceChain/Mixer") is not None:
            env_parent = t.find("./AutomationEnvelopes/Envelopes")
            missing_target = env_parent is not None and any(
                (pe := env.find("./EnvelopeTarget/PointeeId")) is None or pe.get("Value") is None
                for env in env_parent
            )
            try:
                found = aa.envelopes(t)[0]
            except (AttributeError, TypeError, ValueError):     # an envelope that names no parameter: none are read
                found = []
                missing_target = True
            if missing_target:
                proj.warnings.append(f"{name}: its automation could not be read (the set is damaged there)")
            for lab, env, _ in found:
                ev = env.find("./Automation/Events")
                pts = []
                for e in (ev if ev is not None else []):
                    try:                                        # on/off automation is "true" / "false"
                        raw = e.get("Value")
                        tm, v = float(e.get("Time")), (float(raw == "true") if raw in ("true", "false") else float(raw))
                    except (TypeError, ValueError):
                        continue                                # a point with no time or no value: left out
                    if math.isfinite(tm) and math.isfinite(v) and tm > -1e6:
                        pts.append((tm * spb, v))
                if pts:
                    envs[lab] = pts
        if unread[0]:
            proj.warnings.append(f"{name}: {unread[0]} clip(s) the set does not describe readably were left out")
        tr = Track(name=name, index=i, kind=KIND.get(t.tag, "audio"), clips=clips, devices=devs, envelopes=envs,
                   volume=_v(t, "./DeviceChain/Mixer/Volume/Manual", float, 1.0),
                   pan=_v(t, "./DeviceChain/Mixer/Pan/Manual", float, 0.0),
                   muted=not S.track_on(t), solo=_v(t, "./DeviceChain/Mixer/Solo/Manual", _bool, False) or False,
                   take_lanes=lanes, native=t)
        tr.group_id = _v(t, "./TrackGroupId", str, "-1")
        by_id[t.get("Id")] = tr
        proj.tracks.append(tr)
    for tr in proj.tracks:
        tr.parent = by_id.get(tr.group_id)

    def renderer(track, N, sr, warn):
        if track.kind != "audio":
            import numpy as np
            return np.zeros(N)
        return render_track(track.native, str(path), spb, N, sr, None, 0, warn)

    proj.renderer = renderer
    return proj
