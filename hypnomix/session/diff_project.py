"""What changed between two REAPER projects (.rpp) or two HypnoMix Studio sessions (.ardour).

Reads both through the shared project model (`hypnomix.project.load`), changes neither, and returns the same
`{track, what, before, after, where}` rows as `hypnomix.session.diff` for Live sets.

Compared: tempo and tempo map, time signature, tracks added / removed / renamed / reordered, fader, pan, mute,
plug-ins added / removed / switched on or off and readable parameter values (ReaComp and ReaEQ in REAPER; ACE
and HypnoMix plug-in controls in HypnoMix Studio), clips (start, length, gain, fades, takes, stretch markers,
clip gain envelopes) and track automation envelopes.
"""
import math
from pathlib import Path

from hypnomix import project as PJ
from hypnomix.session.diff import fmt_db, num


def _track_key(t, daw):
    if daw == "reaper" and t.native is not None and len(getattr(t.native, "tokens", ())) > 1:
        return t.native.tokens[1]
    if daw == "ardour" and t.route_id:
        return t.route_id
    return t.name


def _clip_key(c, daw, counts):
    if daw == "reaper" and c.native is not None:
        ln = c.native.line("IGUID")
        if ln is not None and len(ln.tokens) > 1:
            return ("iguid", ln.tokens[1])
    if daw == "ardour" and c.native is not None:
        rid = c.native.get("id")
        if rid:
            return ("id", rid)
    base = c.name or ""
    idx = counts.get(base, 0)
    counts[base] = idx + 1
    return ("name", base, idx)


def _device_key(d, counts):
    base = d.uid or d.name
    idx = counts.get(base, 0)
    counts[base] = idx + 1
    return (base, idx)


def _tempo_points(proj):
    """List of comparable tempo-map tuples from the native tree."""
    if proj.native is None:
        return []
    if proj.daw == "reaper":
        env = proj.native.chunk("TEMPOENVEX")
        if env is None:
            return []
        pts = []
        for ln in env.lines("PT"):
            if len(ln.tokens) >= 3:
                try:
                    pts.append((round(float(ln.tokens[1]), 6), round(float(ln.tokens[2]), 6)))
                except ValueError:
                    pts.append(tuple(ln.tokens[1:3]))
        return pts
    if proj.daw == "ardour":
        tm = proj.native.find("./TempoMap")
        if tm is None:
            return []
        pts = []
        for el in tm.findall("./Tempos/Tempo"):
            pts.append((el.get("beat", ""), el.get("pulse", ""), el.get("bpm", ""),
                        el.get("end-bpm", ""), el.get("type", "")))
        if not pts:
            for el in tm.findall("./Tempo"):
                pts.append((el.get("start", ""), el.get("beats-per-minute", ""), el.get("note-type", "")))
        return pts
    return []


def _reaper_device_params(d):
    """Readable parameter dict for ReaComp and ReaEQ (and any already-populated d.params)."""
    out = dict(d.params or {})
    if d.native is None:
        return out
    low = d.name.lower()
    if "reacomp" in low:
        try:
            from hypnomix.workflow import sidechain_project as SCP
            st = SCP.State(d.native)
            s = SCP.settings(st.vals)
            out["threshold"] = (round(s["threshold_db"], 2), f"{s['threshold_db']:+.1f} dB")
            out["ratio"] = (round(s["ratio"], 2), f"{s['ratio']:.2g}:1")
            out["attack"] = (round(s["attack"], 2), f"{s['attack']:.1f} ms")
            out["release"] = (round(s["release"], 2), f"{s['release']:.1f} ms")
            out["knee"] = (round(s["knee"], 2), f"{s['knee']:.1f} dB")
            out["pre-comp"] = (round(s["lookahead_ms"], 2), f"{s['lookahead_ms']:.1f} ms")
            out["rms"] = (round(s["rms_ms"], 2), f"{s['rms_ms']:.1f} ms")
            out["auto release"] = (bool(s["auto_release"]), str(bool(s["auto_release"])).lower())
            if SCP.P["wet"] < len(st.vals):
                w = st.vals[SCP.P["wet"]]
                out["wet"] = (round(w, 6), fmt_db(w))
            if SCP.P["dry"] < len(st.vals):
                dr = st.vals[SCP.P["dry"]]
                out["dry"] = (round(dr, 6), fmt_db(dr))
        except Exception:
            pass
    elif "reaeq" in low:
        try:
            from hypnomix.project import rpp_edit as RE
            eq = RE.ReaEQ(d.native)
            out["bands"] = (len(eq.bands), str(len(eq.bands)))
            for i, b in enumerate(eq.bands, 1):
                out[f"band {i} on"] = (bool(b["on"]), str(bool(b["on"])).lower())
                out[f"band {i} freq"] = (round(b["freq"], 1), f"{b['freq']:.1f} Hz")
                g_db = eq.gain_db(b)
                out[f"band {i} gain"] = (round(g_db, 2), f"{g_db:+.1f} dB")
                out[f"band {i} bw"] = (round(b["bw"], 3), f"{b['bw']:.3g}")
        except Exception:
            pass
    return out


def _param_val(v):
    """Split a param entry into (comparable value, display text)."""
    if isinstance(v, tuple) and len(v) == 2:
        return v[0], v[1]
    return v, num(v)


def _same_val(a, b, tol=1e-6):
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return a == b


def _round_pts(pts):
    # a value that is not a finite number is kept as text: nan is never equal to itself, so a project compared with
    # its own copy would list that automation as changed (a time that is not finite counts as the start)
    r = lambda x, n: round(float(x), n) if math.isfinite(float(x)) else str(float(x))
    return [(round(float(t), 4) if math.isfinite(float(t)) else 0.0, r(v, 6)) for t, v in pts]


def diff(old, new, show_all=False):
    """List of {track, what, before, after, where} dicts, in track order, for two .rpp or two .ardour projects."""
    ka, kb = PJ.daw_of(old), PJ.daw_of(new)
    if ka is None:
        raise SystemExit(f"{Path(old).name}: not a project HypnoMix can read (use a .als, .rpp or .ardour)")
    if kb is None:
        raise SystemExit(f"{Path(new).name}: not a project HypnoMix can read (use a .als, .rpp or .ardour)")
    if ka != kb:
        raise SystemExit(f"cannot compare a {PJ.NAMES[ka]} project with a {PJ.NAMES[kb]} project: give two of the same kind")
    a, b = PJ.load(old), PJ.load(new)
    out = []
    add = lambda track, what, before="", after="", where_="": out.append(
        dict(track=track, what=what, before=before, after=after, where=where_))

    # tempo & meter
    if abs(a.tempo - b.tempo) > 1e-6:
        add("(song)", "tempo", num(a.tempo), num(b.tempo))
    if a.meter != b.meter:
        add("(song)", "time signature", a.meter_text, b.meter_text)
    tp0, tp1 = _tempo_points(a), _tempo_points(b)
    if tp0 != tp1:
        add("(song)", "tempo map", f"{len(tp0)} points", f"{len(tp1)} points")

    # tracks
    A = {_track_key(t, a.daw): t for t in a.tracks}
    B = {_track_key(t, b.daw): t for t in b.tracks}
    oa = [k for k in A if k in B]
    ob = [k for k in B if k in A]
    if oa != ob:
        moved = [B[k].name for i, k in enumerate(ob) if oa.index(k) != i]
        add("(song)", "track order changed", f"{len(moved)} tracks in a new place",
            ", ".join(B[k].name for k in ob)[:600])
    for k in A:
        if k not in B:
            add(A[k].name, "track removed")
    for k, t1 in B.items():
        name = t1.name
        if k not in A:
            add(name, "track added")
            continue
        t0 = A[k]
        if t0.name != name:
            add(name, "renamed", t0.name, name)

        # mixer
        if abs(t0.volume - t1.volume) > 1e-6:
            add(name, "fader", fmt_db(t0.volume), fmt_db(t1.volume))
        if abs(t0.pan - t1.pan) > 1e-6:
            add(name, "pan", num(t0.pan), num(t1.pan))
        if t0.muted != t1.muted:
            add(name, "track " + ("muted" if t1.muted else "unmuted"))
        if t0.active != t1.active:
            add(name, "track switched " + ("on" if t1.active else "off"))

        # devices / plug-ins
        dc0, dc1 = {}, {}
        d0 = {_device_key(d, dc0): d for d in t0.devices}
        d1 = {_device_key(d, dc1): d for d in t1.devices}
        order0, order1 = [d.name for d in t0.devices], [d.name for d in t1.devices]
        for dk, dv in d0.items():
            if dk not in d1:
                add(name, f"device removed: {dv.name}")
        for dk, dv in d1.items():
            if dk not in d0:
                add(name, f"device added: {dv.name}")
                continue
            prev = d0[dk]
            if prev.on != dv.on:
                add(name, f"{dv.name} switched " + ("on" if dv.on else "off"))
            pa = _reaper_device_params(prev) if a.daw == "reaper" else dict(prev.params or {})
            pb = _reaper_device_params(dv) if b.daw == "reaper" else dict(dv.params or {})
            for prm, raw_b in pb.items():
                if prm not in pa:
                    _, tb = _param_val(raw_b)
                    add(name, f"{dv.name}: {prm}", "", tb)
                    continue
                va, ta = _param_val(pa[prm])
                vb, tb = _param_val(raw_b)
                if not _same_val(va, vb):
                    add(name, f"{dv.name}: {prm}", ta, tb)
        if order0 != order1 and sorted(order0) == sorted(order1):
            add(name, "device order", " → ".join(order0), " → ".join(order1))

        # clips
        cc0, cc1 = {}, {}
        c0 = {_clip_key(c, a.daw, cc0): c for c in t0.clips}
        c1 = {_clip_key(c, b.daw, cc1): c for c in t1.clips}
        for ck, cl in c0.items():
            if ck not in c1:
                add(name, f"clip removed: {cl.name or 'clip'}", where_=b.where(cl.start))
        for ck, cl in c1.items():
            w = b.where(cl.start)
            label = cl.name or "clip"
            if ck not in c0:
                add(name, f"clip added: {label}", where_=w)
                continue
            o = c0[ck]
            if abs(o.start - cl.start) > 1e-6:
                add(name, f"clip start ({label})", f"{o.start:.3f} s", f"{cl.start:.3f} s", w)
            if abs(o.length - cl.length) > 1e-6:
                add(name, f"clip length ({label})", f"{o.length:.3f} s", f"{cl.length:.3f} s", w)
            if abs(o.level - cl.level) > 1e-6:
                add(name, f"clip gain ({label})", fmt_db(o.level), fmt_db(cl.level), w)
            if abs(o.fade_in - cl.fade_in) > 1e-6 or o.fade_in_shape != cl.fade_in_shape or o.fade_in_curve != cl.fade_in_curve:
                add(name, f"fade in ({label})", f"{o.fade_in * 1000:.0f} ms", f"{cl.fade_in * 1000:.0f} ms", w)
            if abs(o.fade_out - cl.fade_out) > 1e-6 or o.fade_out_shape != cl.fade_out_shape or o.fade_out_curve != cl.fade_out_curve:
                add(name, f"fade out ({label})", f"{o.fade_out * 1000:.0f} ms", f"{cl.fade_out * 1000:.0f} ms", w)
            if o.muted != cl.muted:
                add(name, f"clip muted ({label})", str(o.muted).lower(), str(cl.muted).lower(), w)
            if len(cl.takes) > len(o.takes):
                add(name, f"takes added ({label})", f"{len(o.takes)} takes", f"{len(cl.takes)} takes", w)
            elif len(cl.takes) < len(o.takes):
                add(name, f"takes removed ({label})", f"{len(o.takes)} takes", f"{len(cl.takes)} takes", w)
            elif o.active != cl.active:
                add(name, f"active take ({label})", str(o.active + 1), str(cl.active + 1), w)
            st0 = o.take.stretch if o.take else None
            st1 = cl.take.stretch if cl.take else None
            if o.stretch_markers != cl.stretch_markers or st0 != st1:
                add(name, f"stretch markers ({label})", f"{o.stretch_markers} markers", f"{cl.stretch_markers} markers", w)
            if o.envelope != cl.envelope:
                add(name, f"clip envelope ({label})", f"{len(o.envelope or [])} points", f"{len(cl.envelope or [])} points", w)

        # automation envelopes
        e0, e1 = t0.envelopes, t1.envelopes
        for lab in e0:
            if lab not in e1:
                add(name, f"automation removed: {lab}")
        for lab, pts in e1.items():
            p1 = _round_pts(pts)
            if lab not in e0:
                add(name, f"automation added: {lab}", "", f"{len(p1)} points",
                    b.where(p1[0][0]) if p1 else "")
                continue
            p0 = _round_pts(e0[lab])
            if p0 == p1:
                continue
            changed = sorted(p[0] for p in set(p1) ^ set(p0))
            span = f"{b.where(changed[0])}–{b.where(changed[-1])}" if changed else ""
            add(name, f"automation changed: {lab}", f"{len(p0)} points", f"{len(p1)} points", span)

    # Ardour style/marker changes (reused from ardour_edit.diff)
    if a.daw == "ardour" and a.native is not None and b.native is not None:
        from hypnomix.project import ardour_edit as AE
        for line in AE.MP.style_changes(a.native, b.native):
            add("(song)", line)

    return out
