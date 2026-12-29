"""`hypnomix colour` for a HypnoDAW session (.ardour or session folder).

Read through the session reader (`project/ardour.py`), measured the same way as a Live set (`session/colour.py`),
and `--apply` writes a NEW `.ardour` snapshot in the same session folder (never over the original) with each chosen
proposal on a new switched-off track holding only the regions for those bars, using HypnoDAW's own plug-ins:

  grit      Hypnomix Saturator (Analog Clip drive and parallel mix)
  width     Hypnomix Utility (stereo width with bass kept mono under 150 Hz) + ACE EQ (gentle presence lift)
  space     ACE Reverb (a room for tight parts, a hall for sustained ones)
  movement  ACE EQ (shaped mid/high contour) + ACE Compressor (stereo, parallel movement)
  octave    Hypnomix Saturator (Soft Sine harmonic lift) + ACE EQ (high-pass and upper-mid lift)

`--plan` writes the proposals as findings into a scan folder, with before / after clips, the same way as for Live.
The original snapshot is only read and never modified.
"""
import copy
import json
import math
import shutil
import stat
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from hypnomix import project as PJ
from hypnomix.project import als_devices as AD
from hypnomix.project import ardour as AR
from hypnomix.project import ardour_edit as AE

# Additional HypnoDAW LV2 plug-in port tables (beyond als_devices.PLUGINS), as the .ttl files in the
# HypnoDAW source describe them (libs/plugins/hx-utility.lv2, a-reverb.lv2): index, symbol, name, default, range
UTILITY_PORTS = [
    (0, "gain", "Gain", 0.0, -70.0, 35.0, False),
    (1, "width", "Width", 100.0, 0.0, 200.0, False),
    (2, "mono", "Mono", 0, 0, 1, True),
    (3, "bassmono", "Bass Mono", 0, 0, 1, True),
    (4, "bassfreq", "Bass Mono Frequency", 120.0, 20.0, 500.0, False),
    (5, "phase_l", "Phase Invert L", 0, 0, 1, True),
    (6, "phase_r", "Phase Invert R", 0, 0, 1, True),
    (7, "dc", "DC Filter", 0, 0, 1, True),
    (8, "mute", "Mute", 0, 0, 1, True),
    (9, "balance", "Balance", 0.0, -100.0, 100.0, False),
    (10, "enable", "Enable", 1, 0, 1, True),
]
ACE_REVERB_PORTS = [
    (4, "blend", "Blend", 0.3, 0.0, 1.0, False),
    (5, "roomsz", "Room Size", 0.5, 0.5, 1.0, False),
    (6, "enable", "Enable", 1, 0, 1, True),
]
EXTRA_PLUGINS = {
    "Hypnomix Utility": ("urn:hypnomix:utility", UTILITY_PORTS, 2),
    "ACE Reverb": ("urn:ardour:a-reverb", ACE_REVERB_PORTS, 2),
}


def studio_recipe(family, tr, role, amount, octave="auto"):
    """[dict(plugin, label, values, say)] in chain order, using HypnoDAW's own plug-ins."""
    a = float(np.clip(amount, 0.0, 1.0))
    if family == "grit":
        drive = round(4.0 + 10.0 * a, 1)
        out = round(-0.55 * drive, 1)
        mix = round((0.3 + 0.4 * a) * 100.0, 1)
        return [dict(plugin="Hypnomix Saturator", label="Hypnomix Saturator",
                     values={"Drive": drive, "Curve": 1, "Output": out, "Mix": mix, "Enable": 1},
                     say=f"drive {drive:.0f} dB, {int(round(mix))}% wet")]
    if family == "width":
        wd = round((1.0 + 0.8 * a) * 100.0, 1)
        air = round(1.0 + 2.0 * a, 1)
        return [dict(plugin="Hypnomix Utility", label="Hypnomix Utility",
                     values={"Width": wd, "Bass Mono": 1, "Bass Mono Frequency": 150.0, "Enable": 1},
                     say=f"width {int(round(wd))}%, bass kept in the middle under 150 Hz"),
                dict(plugin="ACE EQ", label="ACE EQ",
                     values={"Frequency H": 6000.0, "Gain H": air, "Filter H": 1, "Enable": 1},
                     say=f"+{air:.1f} dB high shelf at 6 kHz")]
    if family == "space":
        blend = round(0.15 + 0.45 * a, 2)
        hall = tr["density"] <= 3.0
        roomsz = 0.8 if hall else 0.55                     # ACE Reverb's Room Size runs from 0.5 to 1
        kind = "a medium hall" if hall else "a medium room"
        return [dict(plugin="ACE Reverb", label="ACE Reverb",
                     values={"Blend": blend, "Room Size": roomsz, "Enable": 1},
                     say=f"{kind}, {int(round(blend * 100))}% wet")]
    if family == "movement":
        cut = round(2.0 + 3.0 * a, 1)
        mix = round((0.35 + 0.4 * a) * 100.0, 1)
        return [dict(plugin="ACE EQ", label="ACE EQ",
                     values={"Frequency 2": 1200.0, "Gain 2": cut, "Bandwidth 2": 1.2, "Filter 2": 1, "Enable": 1},
                     say=f"+{cut:.1f} dB contour at 1.2 kHz"),
                dict(plugin="ACE Compressor (stereo)", label="ACE Compressor (stereo)",
                     values={"Threshold": -18.0, "Ratio": round(3.0 + 3.0 * a, 1), "Attack": 15.0,
                             "Release": 120.0, "Knee": 1.0, "Mix": mix, "Enable": 1},
                     say=f"parallel movement, {int(round(mix))}% wet")]
    if family == "double":
        db_under = round(10.0 - 4.0 * a, 1)
        return [dict(plugin=None, label="MIDI double", kind="instrument", values={}, db_under=db_under,
                     say=f"transcribed MIDI track (load a HypnoDAW instrument), {db_under:g} dB under the part "
                         "(transcribed by machine; check by ear)")]
    # octave: harmonic lift with Saturator + EQ (HypnoDAW has no built-in pitch shifter)
    drive = round(6.0 + 10.0 * a, 1)
    mix = round((0.2 + 0.3 * a) * 100.0, 1)
    lift = round(2.0 + 3.0 * a, 1)
    return [dict(plugin="Hypnomix Saturator", label="Hypnomix Saturator",
                 values={"Drive": drive, "Curve": 0, "Output": round(-0.5 * drive, 1), "Mix": mix, "Enable": 1},
                 say=f"harmonic lift (Soft Sine, drive {drive:.0f} dB, {int(round(mix))}% wet)"),
            dict(plugin="ACE EQ", label="ACE EQ",
                 values={"High Pass": 1, "High Pass Frequency": 250.0, "High Pass Slope": 12,
                         "Frequency 3": 3000.0, "Gain 3": lift, "Bandwidth 3": 1.0, "Filter 3": 1, "Enable": 1},
                 say=f"high-pass 250 Hz, +{lift:.1f} dB upper-mid lift at 3 kHz")]


def _write_plugin(rt, step, ids, channels=2):
    """Build an LV2 Processor element for a HypnoDAW plug-in and insert it before the fader (Amp)."""
    name = step["plugin"]
    if name in AD.PLUGINS:
        uri, ports, width = AD.PLUGINS[name]
    else:
        uri, ports, width = EXTRA_PLUGINS[name]
    p = ET.Element("Processor", {
        "id": str(ids()), "name": name, "active": "1",
        "user-latency": "0", "use-user-latency": "0", "type": "lv2", "unique-id": uri,
        "count": str(max(1, channels // width)), "custom": "0",
    })
    lv2 = ET.SubElement(p, "lv2", {
        "last-preset-uri": "", "last-preset-label": "",
        "parameter-changed-since-last-preset": "1",
    })
    rows = []
    for idx, sym, cname, dflt, lo, hi, toggle in ports:
        if cname in AD.NEW_CONTROLS and cname not in step["values"]:
            continue
        val = step["values"].get(cname, dflt)
        val = min(hi, max(lo, float(val)))
        txt = str(int(round(val))) if toggle or float(val).is_integer() else f"{val:.6g}"
        ET.SubElement(lv2, "Port", {"symbol": sym, "value": txt})
        rows.append((idx, sym, cname, txt, toggle))
    for idx, sym, cname, txt, toggle in rows:
        ET.SubElement(p, "Controllable", {
            "name": cname, "id": str(ids()), "flags": "Toggle" if toggle else "",
            "value": txt, "parameter": str(idx), "symbol": sym,
        })
    # Insert right before the fader (Amp), else append
    children = list(rt)
    amp_idx = next((i for i, el in enumerate(children) if el.tag == "Processor" and el.get("type") == "amp"), None)
    if amp_idx is not None:
        rt.insert(amp_idx, p)
    else:
        rt.append(p)
    return p


def _max_id(root):
    vals = [int(x.get("id")) for x in root.iter() if (x.get("id") or "").isascii() and (x.get("id") or "").isdigit()]
    top = root.get("id-counter") or "0"
    return max(vals + [int(top) if top.isascii() and top.isdigit() else 0])


def _playlist_of(root, route):
    pid = route.get("audio-playlist") or route.get("playlist")
    if not pid:
        ds = route.find("Diskstream")
        pid = ds.get("playlist") if ds is not None else None
    pls = root.find("Playlists")
    if pid is None or pls is None:
        return None
    return next((pl for pl in pls if pl.get("id") == pid or pl.get("name") == pid), None)


def _reassign_ids(el, ids):
    for node in el.iter():
        if (node.get("id") or "").isdigit():
            node.set("id", str(ids()))


def _rename_io(rt, old, new):
    """A copied route's inputs, outputs, and main-outs processor take its new name (port names are unique in the engine)."""
    for proc in rt.findall("Processor"):
        if proc.get("type") == "main-outs" and proc.get("name") == old:
            proc.set("name", new)
    for io in rt.iter("IO"):
        if io.get("name") == old:
            io.set("name", new)
        for port in io.findall("Port"):
            nm = port.get("name") or ""
            if nm.startswith(old + "/"):
                port.set("name", new + nm[len(old):])


def _order_after(routes, src_rt, new_rt):
    """The copy shows right after its part: every later track moves down one place (orders stay unique)."""
    pi_src, pi_new = src_rt.find("PresentationInfo"), new_rt.find("PresentationInfo")
    if pi_src is None or pi_new is None or not (pi_src.get("order") or "").isdigit():
        return
    k = int(pi_src.get("order"))
    for rt in routes.findall("Route"):
        pi = rt.find("PresentationInfo")
        if rt is new_rt or pi is None or not (pi.get("order") or "").isdigit():
            continue
        if "MasterOut" in (pi.get("flags") or "") or "MonitorOut" in (pi.get("flags") or ""):
            continue
        if int(pi.get("order")) > k:
            pi.set("order", str(int(pi.get("order")) + 1))
    pi_new.set("order", str(k + 1))


def _set_muted(rt, on=True):
    mm = rt.find("MuteMaster")
    if mm is not None:
        AE.flag(mm, "muted", on)
    else:
        ET.SubElement(rt, "MuteMaster", {"muted": "1" if on else "0"})
    mc = next((c for c in rt.findall("Controllable") if c.get("name") == "mute"), None)
    if mc is not None:
        mc.set("value", "1" if on else "0")
    else:
        ET.SubElement(rt, "Controllable", {"name": "mute", "value": "1" if on else "0"})


def _trimmed_regions(src_pl, ctx, t0, t1, ids):
    """Deep-copied audio <Region> elements from src_pl trimmed to [t0, t1) seconds."""
    out = []
    for rg in src_pl.findall("Region"):
        if (rg.get("type") or "audio") != "audio":
            continue
        length_raw = rg.get("length") or ""
        if "@" in length_raw:
            r_len, r_pos = ctx.clock.cnt(length_raw)
        else:
            r_pos = ctx.clock.pos(rg.get("position") or "0")
            r_len, _ = ctx.clock.cnt(length_raw or "0", r_pos)
        r_start, _ = ctx.clock.cnt(rg.get("start") or "0", 0.0)
        s, e = max(r_pos, t0), min(r_pos + r_len, t1)
        if e - s < 1e-6:
            continue
        cp = copy.deepcopy(rg)
        _reassign_ids(cp, ids)
        new_start = r_start + (s - r_pos)
        new_len = e - s
        cp.set("start", ctx.fmt(new_start))
        if ctx.version >= 7000:
            cp.set("length", f"{ctx.fmt(new_len)}@{ctx.fmt(s)}")
            cp.attrib.pop("position", None)
        else:
            cp.set("length", ctx.fmt(new_len))
            cp.set("position", ctx.fmt(s))
        out.append(cp)
    return out


def render_parts(p, sr):
    """Render each heard audio track in a HypnoDAW session to mono float32 at `sr`."""
    tempo = _tempo_of(p)
    spb = 60.0 / tempo
    end = p.end()
    N = int((end + 4 * spb) * sr)
    parts, warn = {}, []
    for t in p.audio_tracks():
        if not t.name or t.name in parts:       # two tracks with one name: the first one heard is the part (the
            continue                            # copy is made from the first track of that name, too)
        y = p.render(t, sr=sr, length=end + 4 * spb, warn=warn)
        if y is not None and np.any(np.abs(y) > 1e-5):
            parts[t.name] = y[:N].astype(np.float32)
    return parts, warn, tempo, spb, N


def _tempo_of(p):
    """The session's tempo, or 120 when it holds none that can be used (0, negative, not a number)."""
    try:
        tempo = float(p.tempo)
    except (TypeError, ValueError):
        return 120.0
    return tempo if np.isfinite(tempo) and tempo > 0 else 120.0


def studio_preview_model(y, family, steps, tr, sr=22050):
    """An approximation of the HypnoDAW plug-in chain, mono in, stereo out."""
    from scipy.signal import butter, fftconvolve, sosfilt
    from hypnomix.session import colour as C

    y = np.asarray(y, dtype=np.float32)
    vals = {k: v for st in steps for k, v in st["values"].items()}
    nyq = sr / 2.0

    def _band_boost(sig, fc, gain_db, bw_oct=1.0):
        lo = max(20.0, fc / (2.0 ** (bw_oct / 2.0))) / nyq
        hi = min(0.95, (fc * (2.0 ** (bw_oct / 2.0))) / nyq)
        if lo >= hi:
            return sig
        sos = butter(2, [lo, hi], btype="bandpass", output="sos")
        return sig + sosfilt(sos, sig) * (10.0 ** (gain_db / 20.0) - 1.0)

    if family == "grit":
        drive = float(vals.get("Drive", 9.0))
        out_db = float(vals.get("Output", -5.0))
        w = float(vals.get("Mix", 50.0)) / 100.0
        g = 10.0 ** (drive / 20.0)
        wet = np.tanh(g * y) / np.tanh(g) * (10.0 ** (out_db / 20.0 + (drive / 20.0) * 0.35))
        return C._stereo((1.0 - w) * y + w * wet)

    if family == "width":
        wd = float(vals.get("Width", 140.0)) / 100.0
        bf = min(0.45, float(vals.get("Bass Mono Frequency", 150.0)) / nyq)
        air = float(vals.get("Gain H", 2.0))
        lo = sosfilt(butter(2, bf, btype="lowpass", output="sos"), y)
        hi = y - lo
        L = C._mod_delay(hi, 9.0, 2.5, 0.7, 0.0, sr)
        R = C._mod_delay(hi, 9.0, 2.5, 0.7, np.pi, sr)
        m, side = (L + R) * 0.5, (L - R) * 0.5 * wd
        l_ch, r_ch = lo + m + side, lo + m - side
        hf = min(0.9, float(vals.get("Frequency H", 6000.0)) / nyq)
        sos_h = butter(2, hf, btype="highpass", output="sos")
        gain = 10.0 ** (air / 20.0) - 1.0
        l_ch = l_ch + sosfilt(sos_h, l_ch) * gain
        r_ch = r_ch + sosfilt(sos_h, r_ch) * gain
        return np.stack([l_ch, r_ch], axis=1).astype(np.float32)

    if family == "space":
        blend = float(vals.get("Blend", 0.35))
        roomsz = float(vals.get("Room Size", 0.6))
        rt = max(0.4, 0.5 + (roomsz - 0.5) * 3.0)
        n = int(rt * sr)
        t = np.arange(n) / sr
        out = []
        for seed in (1, 2):
            rng = np.random.default_rng(seed)
            ir = rng.standard_normal(n) * np.exp(-6.9 * t / rt)
            ir[: int(0.012 * sr)] *= 0.1
            wet = fftconvolve(y, ir / np.sqrt(np.sum(ir ** 2) + 1e-9))[: len(y)]
            out.append(y + wet * blend * 2.2)
        return np.stack(out, axis=1).astype(np.float32)

    if family == "movement":
        fc = float(vals.get("Frequency 2", 1200.0))
        cut = float(vals.get("Gain 2", 3.5))
        bw = float(vals.get("Bandwidth 2", 1.2))
        shaped = _band_boost(y, fc, cut, bw)
        thr = 10.0 ** (float(vals.get("Threshold", -18.0)) / 20.0)
        ratio = max(1.0, float(vals.get("Ratio", 4.5)))
        w = float(vals.get("Mix", 55.0)) / 100.0
        # Fast block-level envelope compressor approximating ACE Compressor (stereo)
        blk = 128
        env = np.abs(shaped)
        pad = (-len(env)) % blk
        if pad:
            env = np.pad(env, (0, pad))
        rms = np.sqrt(np.mean(env.reshape(-1, blk) ** 2, axis=1) + 1e-12)
        over = np.maximum(1.0, rms / max(thr, 1e-6))
        gr = over ** (1.0 / ratio - 1.0)
        gr_s = np.repeat(gr, blk)[: len(shaped)]
        comp = shaped * gr_s * (1.0 + 0.35 * (1.0 - np.mean(gr_s)))
        return C._stereo((1.0 - w) * shaped + w * comp)

    if family == "double":
        db_under = float(steps[0].get("db_under", 8.0)) if steps else 8.0
        return C.preview_model(y, "double", [dict(set={}, db_under=db_under)], tr, sr=sr)

    # octave: Hypnomix Saturator (Soft Sine harmonic lift) + ACE EQ (250 Hz high-pass + 3 kHz upper-mid lift)
    drive = float(vals.get("Drive", 11.0))
    out_db = float(vals.get("Output", -5.5))
    w = float(vals.get("Mix", 35.0)) / 100.0
    g = 10.0 ** (drive / 20.0)
    sat = np.sin(np.clip(g * y, -np.pi / 2.0, np.pi / 2.0)) * (10.0 ** (out_db / 20.0 + (drive / 20.0) * 0.35))
    sig = (1.0 - w) * y + w * sat
    hp = min(0.45, float(vals.get("High Pass Frequency", 250.0)) / nyq)
    sig = sosfilt(butter(2, hp, btype="highpass", output="sos"), sig)
    sig = _band_boost(sig, float(vals.get("Frequency 3", 3000.0)), float(vals.get("Gain 3", 3.5)),
                      float(vals.get("Bandwidth 3", 1.0)))
    return C._stereo(sig)


def write_pairs(od, props, fs, parts, spb, a, manifest):
    from hypnomix.session import colour as C
    from hypnomix.workflow import ab as AB
    od = Path(od)
    od.mkdir(parents=True, exist_ok=True)
    for p, f in zip(props, fs):
        y = parts[p["part"]]
        t0, t1 = (p["bar0"] - 1) * 4 * spb, p["bar1"] * 4 * spb
        seg = y[int(t0 * C.SR):int(t1 * C.SR)]
        if len(seg) < C.SR:
            manifest[p["id"]] = dict(note="no preview: too little audio in these bars")
            continue
        win = int(min(len(seg), 4 * 4 * spb * C.SR))
        hop = max(1, int(4 * spb * C.SR))
        starts = range(0, max(1, len(seg) - win + 1), hop)
        s0 = max(starts, key=lambda s: float(np.sum(seg[s:s + win] ** 2)))
        a_ = seg[s0:s0 + win]
        b_ = studio_preview_model(a_, p["family"], f["colour"]["chain"], p["traits"], sr=C.SR)
        manifest[p["id"]] = AB.write_pair(
            od, p["id"], C._stereo(a_), b_, C.SR,
            "the part alone through a model of the HypnoDAW chain (an approximation: only HypnoDAW plays the real plug-ins)",
        )


def finding(p, prefs):
    from hypnomix.session import colour as C
    nr, mn = p["near"], p["mixnear"]
    chain = studio_recipe(p["family"], p["traits"], p["role"], p["amount"], p["octave"])
    alt = C.alternatives(p["family"], prefs)
    mixtxt = (f"; the whole mix there is also within {mn['total']:.1f} dB of bars {p['like_bars'][0]}-{p['like_bars'][1]}"
              if mn and mn["like"] is not None else "")
    track_desc = (f"on a new switched-off MIDI track '{p['part']} (colour: {p['family']})' holding the transcribed notes for those bars "
                  "(transcribed by machine: check by ear)"
                  if p["family"] == "double" else
                  f"on a new switched-off track '{p['part']} (colour: {p['family']})' holding only those bars")
    return dict(
        id=p["id"], tool="colour", kind=f"colour-{p['family']}", severity="info", track=p["part"],
        where=f"bars {p['bar0']}-{p['bar1']}", applies="set",
        problem=(f"{p['part']} in bars {p['bar0']}-{p['bar1']} sounds like it did in bars {p['like_bars'][0]}-{p['like_bars'][1]}: "
                 f"tone {nr['tone']:.1f} dB apart, texture {nr['texture']:.2f} octaves apart (measured){mixtxt}"),
        fix=(f"{p['family']}: " + "; ".join(f"{c['label']} ({c['say']})" for c in chain) +
             f", {track_desc}. "
             f"Why this family: {C.why(p['family'], p['part'], p['traits'], p['role'])}. An option, not a fix: turn it on and "
             f"listen" + (f". Free plug-ins you have that suit this: {', '.join(alt)} (add by hand; HypnoMix does not write a "
                          "third-party plug-in into a session)" if alt else "")),
        colour=dict(id=p["id"], part=p["part"], family=p["family"], bar0=p["bar0"], bar1=p["bar1"],
                    amount=p["amount"], octave=p["octave"], role=p["role"], traits=p["traits"],
                    chain=[{k: c[k] for k in ("plugin", "label", "values", "say") if k in c} for c in chain]),
        writable=True,
    )


def _safe_interchange_name(raw, fallback):
    """Sanitize a session or file name component so it cannot traverse outside interchange/."""
    import re
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(raw or "")).strip(" .")
    if not s or s in (".", "..") or ".." in Path(s).parts:
        s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(fallback or "")).strip(" .")
    return s or "Session"


def _safe_interchange_media_dir(sess_dir, rel_parts):
    """Validate every path component from `sess_dir` down through `rel_parts` with `lstat()`,
    refusing symlinks, Windows reparse points, non-directories, and any resolved escape outside `sess_dir`."""
    base = Path(sess_dir)
    try:
        base_resolved = base.resolve()
    except OSError:
        return None
    cur = base
    for part in rel_parts:
        cur = cur / part
        try:
            st = cur.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return None
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) or not stat.S_ISDIR(st.st_mode):
            return None
    try:
        media_resolved = cur.resolve()
    except OSError:
        return None
    if not media_resolved.is_relative_to(base_resolved):
        return None
    return media_resolved


def _write_double_midi_track(p, root, ctx, routes, pls, src_rt, pr, steps, t0, t1, tempo, next_id, parts):
    """Build a switched-off MIDI track in HypnoDAW (.ardour) holding transcribed notes for [t0, t1)."""
    import re
    from hypnomix.ears import midi as M
    from hypnomix.project import als2ardour as A2A
    from hypnomix.session import colour as C

    y = (parts or {}).get(pr["part"])
    if y is None:
        src_tr = next((t for t in p.audio_tracks() if t.name == pr["part"]), None)
        if src_tr is not None:
            y = p.render(src_tr, sr=C.SR, length=t1 + 60.0 / tempo)
    if y is None or len(y) == 0:
        return None, f"{pr['id']}: no audio for {pr['part']} to transcribe: skipped"
    seg = np.asarray(y, dtype=np.float32)[int(t0 * C.SR):int(t1 * C.SR)]
    if len(seg) < int(0.1 * C.SR):
        return None, f"{pr['id']}: too little audio in bars {pr['bar0']}-{pr['bar1']} to transcribe: skipped"
    try:
        midi_notes = M.transcribe_array(seg, C.SR, bpm=tempo)
    except ImportError as e:
        return None, f"{pr['id']}: not written: {e}"
    if not midi_notes:
        return None, f"{pr['id']}: no notes transcribed in bars {pr['bar0']}-{pr['bar1']}: skipped"

    bpb = p.beats_per_bar or 4
    clip_beats = float((pr["bar1"] - pr["bar0"] + 1) * bpb)
    smf_notes = []
    for s_sec, e_sec, pitch, amp, *_ in midi_notes:
        try:
            s_f, e_f, p_f, a_f = float(s_sec), float(e_sec), float(pitch), float(amp)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(s_f) and math.isfinite(e_f) and math.isfinite(p_f) and math.isfinite(a_f)):
            continue
        if e_f <= s_f:
            continue
        sb = s_f * float(tempo) / 60.0
        if not math.isfinite(sb) or sb < 0.0 or sb >= clip_beats:
            continue
        dur_raw = (e_f - s_f) * float(tempo) / 60.0
        if not math.isfinite(dur_raw):
            continue
        db = min(clip_beats - sb, max(1.0 / 32.0, dur_raw))
        p_clamped = int(round(min(127.0, max(0.0, p_f))))
        vel = int(round(min(127.0, max(1.0, a_f * 127.0))))
        smf_notes.append((sb, db, p_clamped, vel))
    if not smf_notes:
        return None, f"{pr['id']}: no notes fell inside bars {pr['bar0']}-{pr['bar1']}: skipped"

    name = C.track_name(pr)
    sess_dir = Path(p.path).parent if p.path else Path.cwd()
    raw_sess = root.get("name") or (Path(p.path).stem if p.path else "Session")
    sess_name = _safe_interchange_name(raw_sess, Path(p.path).stem if p.path else "Session")
    midi_dir = _safe_interchange_media_dir(sess_dir, ("interchange", sess_name, "midifiles"))
    if midi_dir is None:
        return None, f"{pr['id']}: refusing unsafe session interchange path for {raw_sess!r}"
    midi_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w ().-]", "-", name).strip(" .")
    if not safe or safe in (".", ".."):
        safe = "MIDI-double"
    fn, idx_n = f"{safe}.mid", 2
    while (midi_dir / fn).exists() or (midi_dir / fn).is_symlink():
        fn, idx_n = f"{safe} {idx_n}.mid", idx_n + 1
    out_mid = (midi_dir / fn).resolve()
    if not out_mid.is_relative_to(midi_dir) or not out_mid.is_relative_to(sess_dir.resolve()):
        return None, f"{pr['id']}: refusing unsafe MIDI output path {fn!r}"
    A2A.write_smf(out_mid, smf_notes, clip_beats)

    sources = root.find("Sources")
    if sources is None:
        sources = ET.SubElement(root, "Sources")
    sid = str(next_id())
    ET.SubElement(sources, "Source", {
        "name": fn, "take-id": "", "type": "midi", "flags": "Writable,CanRename", "id": sid, "origin": "",
    })

    new_pl_id = str(next_id())
    new_pl = ET.Element("Playlist", {
        "id": new_pl_id, "name": name, "type": "midi", "frozen": "0", "combine-ops": "0",
        "pgroup-id": "", "shared-with-ids": "",
    })
    ticks = A2A.TICKS
    start_b = int(round(((pr["bar0"] - 1) * bpb) * ticks))
    len_b = int(round(clip_beats * ticks))
    rg_attrs = {
        "id": str(next_id()), "name": f"{pr['part']} double", "muted": "0", "opaque": "0",
        "start": "b0", "type": "midi", "source-0": sid, "master-source-0": sid,
        "layering-index": "0", "first-edit": "nothing",
    }
    if ctx.version >= 7000:
        rg_attrs["length"] = f"b{len_b}@b{start_b}"
    else:
        rg_attrs["length"] = ctx.fmt(t1 - t0)
        rg_attrs["position"] = ctx.fmt(t0)
    ET.SubElement(new_pl, "Region", rg_attrs)
    pls.append(new_pl)

    db_under = float(steps[0].get("db_under", 8.0)) if steps else 8.0
    new_rt = copy.deepcopy(src_rt)
    _reassign_ids(new_rt, next_id)
    new_rt.set("name", name)
    new_rt.set("default-type", "midi")
    new_rt.attrib.pop("audio-playlist", None)
    new_rt.set("midi-playlist", new_pl_id)
    ds = new_rt.find("Diskstream")
    if ds is not None:
        ds.set("playlist", new_pl_id)
    pi = new_rt.find("PresentationInfo")
    if pi is not None:
        flags = (pi.get("flags") or "").replace("AudioTrack", "MidiTrack")
        pi.set("flags", flags or "MidiTrack,OrderSet")
    _rename_io(new_rt, pr["part"], name)
    new_pl.set("orig-track-id", new_rt.get("id"))
    _set_muted(new_rt, True)
    for proc in new_rt.findall("Processor"):
        if proc.get("type") == "amp":
            gc = AR.controllable(proc, "gaincontrol")
            if gc is not None:
                try:
                    p_vol = float(gc.get("value") or "1")
                except ValueError:
                    p_vol = 1.0
                gc.set("value", f"{max(1e-4, p_vol * (10.0 ** (-db_under / 20.0))):.6g}")

    idx = list(routes).index(src_rt)
    routes.insert(idx + 1, new_rt)
    _order_after(routes, src_rt, new_rt)
    return name, (f"{pr['id']}: {name!r}: MIDI region ({len(smf_notes)} notes in {fn}, transcribed by machine: check by ear), "
                  f"{db_under:g} dB under {pr['part']}; load a HypnoDAW instrument; switched off")


def apply_to_session(p, props, ids_want, tweaks=None, parts=None):
    """Add each chosen proposal as a new switched-off track with its colour plug-ins (or transcribed MIDI for
    ``double``) and trimmed regions.
    Mutates `p.native` in place (caller writes to a NEW snapshot). Returns (added_names, notes)."""
    from hypnomix.session import colour as C
    root = p.native
    ctx = AE.Ctx(p)
    bpb = p.beats_per_bar or 4
    tempo = _tempo_of(p)
    spb = 60.0 / tempo
    routes = root.find("Routes")
    pls = root.find("Playlists")
    if routes is None or pls is None:
        return [], ["this session has no Routes or Playlists element"]

    counter = [_max_id(root)]

    def next_id():
        counter[0] += 1
        return counter[0]

    added, notes = [], []
    for pr in props:
        if pr["id"] not in ids_want:
            continue
        src_rt = next((r for r in routes.findall("Route") if r.get("name") == pr["part"]), None)
        if src_rt is None:
            notes.append(f"{pr['id']}: track {pr['part']!r} not found: skipped")
            continue
        t0, t1 = (pr["bar0"] - 1) * bpb * spb, pr["bar1"] * bpb * spb
        amount = (tweaks or {}).get(pr["id"], {}).get("amount", pr["amount"])
        steps = studio_recipe(pr["family"], pr["traits"], pr["role"], amount, pr["octave"])
        if pr["family"] == "double":
            nm, msg = _write_double_midi_track(p, root, ctx, routes, pls, src_rt, pr, steps, t0, t1, tempo, next_id, parts)
            if nm:
                added.append(nm)
            notes.append(msg)
            continue
        src_pl = _playlist_of(root, src_rt)
        if src_pl is None:
            notes.append(f"{pr['id']}: no playlist for {pr['part']!r}: skipped")
            continue
        rgs = _trimmed_regions(src_pl, ctx, t0, t1, next_id)
        if not rgs:
            notes.append(f"{pr['id']}: no region of {pr['part']} plays in bars {pr['bar0']}-{pr['bar1']}: skipped")
            continue
        name = C.track_name(pr)

        new_pl_id = str(next_id())
        pl_attrib = dict(src_pl.attrib)
        pl_attrib.update({"id": new_pl_id, "name": name, "type": pl_attrib.get("type", "audio")})
        for k in ("shared-with-ids", "pgroup-id"):     # the copy's playlist is its own: not shared, in no playlist group
            if k in pl_attrib:
                pl_attrib[k] = ""
        new_pl = ET.Element("Playlist", pl_attrib)
        for rg in rgs:
            new_pl.append(rg)
        pls.append(new_pl)

        new_rt = copy.deepcopy(src_rt)
        _reassign_ids(new_rt, next_id)
        new_rt.set("name", name)
        _rename_io(new_rt, pr["part"], name)
        if "audio-playlist" in new_rt.attrib:
            new_rt.set("audio-playlist", new_pl_id)
        elif "playlist" in new_rt.attrib:
            new_rt.set("playlist", new_pl_id)
        else:
            new_rt.set("audio-playlist", new_pl_id)
        ds = new_rt.find("Diskstream")
        if ds is not None:
            ds.set("playlist", new_pl_id)
        new_pl.set("orig-track-id", new_rt.get("id"))
        _set_muted(new_rt, True)

        for st in steps:
            _write_plugin(new_rt, st, next_id, channels=2)

        idx = list(routes).index(src_rt)
        routes.insert(idx + 1, new_rt)
        _order_after(routes, src_rt, new_rt)
        added.append(name)
        notes.append(f"{pr['id']}: {name!r}: {len(rgs)} region(s), " +
                     "; ".join(f"{st['label']} ({st['say']})" for st in steps) + "; switched off")

    root.set("id-counter", str(counter[0]))
    return added, notes


def run(src, a):
    """Run `hypnomix colour` on a HypnoDAW session (.ardour or session folder)."""
    from hypnomix.core.paths import out_at
    from hypnomix.session import colour as C
    from hypnomix.workflow import prefs as PF

    orig = PJ.ardour_session(src) or Path(src)
    p = PJ.load(orig)
    if p.tempo_changes > 1:
        sys.exit("this session has tempo automation: colour needs a constant tempo (bars are measured on the grid)")
    parts, warn, tempo, spb, N = render_parts(p, C.SR)
    if len(parts) < 1:
        sys.exit("no audio track plays in this session")
    if a.mix:
        import librosa
        import soundfile as sf
        try:
            m, msr = sf.read(a.mix, dtype="float32", always_2d=True)
        except Exception as e:
            why = str(e).strip().splitlines()[-1][:120] if str(e).strip() else type(e).__name__
            sys.exit(f"--mix {Path(a.mix).name}: could not be read ({why})")
        if not len(m):
            sys.exit(f"--mix {Path(a.mix).name}: holds no audio")
        m = np.nan_to_num(m, nan=0.0, posinf=0.0, neginf=0.0)
        mix = librosa.resample(m.mean(axis=1), orig_sr=msr, target_sr=C.SR) if msr != C.SR else m.mean(axis=1)
        mix = np.pad(mix, (0, max(0, N - len(mix))))[:N]
    else:
        mix = np.sum([y[:N] for y in parts.values()], axis=0)

    props, secs, rows, same, mixrow, how = C.propose(parts, mix, spb, N, a)
    prefs = PF.load(a.prefs_file)
    tw = C.parse_tweaks(a.tweak, [pr["id"] for pr in props])
    for pr in props:
        pr["amount"] = tw.get(pr["id"], {}).get("amount", pr["amount"])
    fs = [finding(pr, prefs) for pr in props]

    print(f"{orig.name}: {tempo:g} BPM, {len(parts)} parts, {len(secs)} sections ({how})\n")
    print(f"{'part':<24} {'plays':>9} {'changes by':>11}  verdict")
    for name, info in sorted(same.items(), key=lambda kv: (kv[1]["mean_change"] is None, kv[1]["mean_change"] or 0)):
        mc = info["mean_change"]
        print(f"{name[:24]:<24} {len(info['plays']):>3}/{len(secs):<5} {'-' if mc is None else f'{mc:.1f} dB':>11}  "
              + ("one section only" if mc is None else ("sounds the same throughout" if info["static"] else "changes")))
    print()
    if not fs:
        print(f"no proposals: no part repeats an earlier section within {a.static:g} dB (try --static {a.static + 1.5:g} or --block 8)")
    for f in fs:
        print(f"  {f['id']:<9} {f['track'][:22]:<22} {f['where']:<14} {f['kind'].split('-', 1)[1]:<9} {f['fix'].split(', on a new')[0].split(': ', 1)[1]}")

    od = out_at(a.out, "colour", orig.stem)
    manifest = {}
    if not a.no_clips and fs:
        write_pairs(od / "clips", props, fs, parts, spb, a, manifest)
        print(f"\nbefore / after clips: {od / 'clips'}")
    from hypnomix.core import atomic
    atomic.write_text(od / "COLOUR.md",
                      C.md_report(orig, how, secs, rows, same, props, fs, a,
                                  [f"Not heard: {len(warn)} problem(s) rendering the tracks" if warn else ""]),
                      backup=False)
    doc = dict(tool="colour", set=str(orig), tempo=tempo, sections=[dict(bars=[x + 1, y], label=lab) for x, y, lab in secs],
               parts={n: dict(mean_change=i["mean_change"], static=i["static"], plays=i["plays"]) for n, i in same.items()},
               findings=fs, ab=manifest)
    atomic.write_text(od / "colour.json", json.dumps(doc, indent=1, default=str), backup=False)
    if a.json:
        atomic.write_text(a.json, json.dumps(doc, indent=1, default=str), backup=False)
    print(f"\n{len(fs)} proposal(s) → {od}")

    if a.plan:
        from hypnomix.workflow import plan as PL
        sd = PL.scan_dir(a.plan if isinstance(a.plan, str) else None, orig, " (colour)")
        PL.write(sd, "colour", orig, fs, ["colour: every proposal is an OPTION on a new switched-off track",
                                          f"colour: sections from {how}"])
        sj = Path(sd) / "scan.json"
        try:                             # a scan.json cut short (a crash, a full disk) is written again, not a crash here
            info = json.loads(sj.read_text(encoding="utf-8")) if sj.exists() else {}
        except (OSError, ValueError):
            info = {}
        if not isinstance(info, dict):
            info = {}
        info.update(mode="ardour", mix=a.mix, colour_args=C.colour_args(a))
        atomic.write_text(sj, json.dumps(info, indent=1), backup=False)
        if manifest:
            (Path(sd) / "ab").mkdir(exist_ok=True)
            for f in (od / "clips").glob("*.wav"):
                shutil.copyfile(f, Path(sd) / "ab" / f.name)
            atomic.write_text(Path(sd) / "ab" / "ab.json", json.dumps(manifest, indent=1), backup=False)

    if a.apply:
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in str(a.apply)):
            sys.exit("invalid characters in --apply output path")
        out = Path(a.apply)
        if not out.is_absolute():
            out = orig.parent / out
        if out.suffix.lower() != ".ardour":
            out = out.with_name(out.name + ".ardour")
        if out.parent.resolve() != orig.parent.resolve():
            sys.exit("the new snapshot goes in the session's own folder (it shares its sound files)")
        if out.exists() or out.resolve() == orig.resolve():
            sys.exit("refusing to overwrite an existing snapshot; give a new file name")
        want = {x.strip() for x in (a.ids or "").split(",") if x.strip()}
        if not want:
            sys.exit("say which proposals: --ids colour-1,colour-3 (none is added by default)")
        unknown = want - {pr["id"] for pr in props}
        if unknown:
            sys.exit(f"no such proposal: {', '.join(sorted(unknown))} (this run's are {', '.join(pr['id'] for pr in props) or 'none'})")
        added, notes = apply_to_session(p, props, want, tw, parts=parts)
        for n in notes:
            print("  " + n)
        if not added:
            sys.exit("nothing was added")
        AE.save(p, out)
        errs = AE.check(orig, out, added_tracks=added)
        if errs:
            broken = out.with_name(f"{out.stem} (BROKEN, do not open).ardour")
            out.replace(broken)
            sys.exit(f"the new snapshot failed structure check ({'; '.join(errs)}); renamed to {broken.name}")
        print(f"wrote {out.name}: {len(added)} new switched-off track(s)")
