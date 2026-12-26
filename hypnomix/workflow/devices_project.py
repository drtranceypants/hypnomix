"""The `devices` check on a REAPER project: Live's `hypnomix devices`, on REAPER's own plug-ins in the .rpp.

Every heard audio track's render (items as they play, no FX, no fader: what the first plug-in gets) is played
through its FX chain in order, so each plug-in is judged on the signal it really gets:

  ReaComp   read from the .rpp (the raw floats `sidechain_project` reads; units in docs/REAPER.md) and judged
            with the same model and the same targets as a Live Compressor: how much it turns the part down while
            it plays, whether it barely works or squashes, a release faster than two cycles of the bass notes,
            drum transients clamped. The suggestion (threshold, ratio, attack, release) is `set`: `fix` writes
            those four floats into the ReaComp in the new .rpp and leaves the rest of its state byte for byte.
            A ReaComp listening to channels 3/4 (a sidechain) is left to the effects group's sidechain check.
            Only a fully wet ReaComp is judged (Dry under -30 dB, Wet at -1 dB or more, REAPER's own default):
            the targets describe a compressor on the whole signal. One with Wet at 0 (under -60 dB) does not
            compress at all and is not judged; one that mixes dry and wet (parallel compression) is listed as
            parallel and not judged, and no `set` fix is offered for either, so a deliberate parallel setup is
            never rewritten. The level after a parallel ReaComp is not modelled, so later plug-ins are not judged.
  ReaEQ     read from the .rpp (`rpp_edit.ReaEQ`): a part that is not bass or drums, with real energy under
            80 Hz, a ReaEQ on the track and no high-pass band switched on gets a low-cut suggestion (by hand).
  ReaDelay, space checks (by hand): an unsynced delay more than ~5 % off the nearest musical value at the
  ReaVerbate, song's tempo gets a suggestion; a reverb with no low cut (a ReaEQ high pass on the track), or
  ReaVerb   one under ~150 Hz on a send/return, gets a low-cut suggestion, and a reverb on a bass or kick
            track gets a note. ReaDelay's and ReaVerbate's own saved settings are not read (their state's
            layout has not been measured), so a ReaDelay is not judged and only a ReaEQ high pass counts.
  ReaGate,  their saved settings are not read: the layout of their state in the .rpp has not been measured in
  ReaLimit  REAPER, so they are listed as not judged, never guessed at.

Any other plug-in (JS, third-party) changes the level in a way this check does not model: plug-ins after it are
listed but not judged. ReaComp's output (wet / dry) gain is not modelled either: a second compressor after a
ReaComp is judged on the level after the first one's gain reduction. Folder tracks and MIDI tracks have no render
of their own here, so their plug-ins are not judged. The master track's plug-ins (MASTERFXLIST) are not read by
the project model, so they are not judged and are not listed.

HypnoDAW sessions (.ardour), the plug-ins' saved controls (`project/ardour.py`):

  ACE Compressor  judged like a ReaComp: Threshold, Ratio, Attack, Release, Knee (6 x Knee dB), Makeup; Range caps
                  the reduction and Auto Release runs as the plug-in's two envelopes (`sidechain.gain_reduction`);
                  Mix under 97 % is parallel compression: listed with what is heard, not judged, and the level after
                  it modelled (Mix mixes the dry signal back in phase). One with its Sidechain switch on is the
                  effects group's sidechain check (keyed) or does nothing (nothing keys it). The suggestion is listed
                  with the controls to set (`manual`).
  ACE EQ          its High Pass band switched on counts as a low cut, as does an ACE High/Low Pass Filter with its
                  high pass on; a part with rumble, an EQ and no low cut gets the low-cut suggestion (by hand).
  ACE Delay,      space checks (by hand): an unsynced delay more than ~5 % off the nearest musical value at the
  ACE Reverb      song's tempo gets a suggestion; a reverb with no low cut (or under ~150 Hz on a send/return)
                  gets a low-cut suggestion, and a reverb on a bass or kick track gets a note. ACE Reverb has no
                  low cut of its own: an ACE EQ high pass or ACE High/Low Pass Filter on the track counts.
  Hypnomix Saturator
                  Drive, Curve, Output, Mix: the peak going into the curve (the level reaching it plus Drive) against
                  where the curves saturate (-1.5 dBFS): over it by more than 9 dB into Soft Sine or Analog Clip, or 4
                  dB into Hard Clip, is heavy clipping, and a lower Drive is suggested (by hand). Its level is modelled
                  (the curve without the oversampling), so the plug-ins after it are still judged.
  Hypnomix Probe  measuring only: the audio passes untouched.
  and Main

Any other plug-in (ACE Amplifier, Hypnomix Utility and Limiter, third-party ones) makes the level after it unknown, as
in REAPER. A session saved before ACE Compressor had Range / Auto Release / Mix or ACE EQ its High Pass band is read
with the plug-in's defaults (no Range, no Auto Release, Mix 100 %, the band off).
"""
import math
import re

import numpy as np

from hypnomix.engineer import devices as DV
from hypnomix.engineer import sidechain as SC
from hypnomix.project import rpp_edit as E
from hypnomix.workflow import sidechain_project as SCP

KEYS = ("threshold_db", "ratio", "attack", "release")
DRUM_ROLES = ("kick", "snare", "hats", "toms", "overheads", "drums")
UNREAD = {"reagate": "gate", "realimit": "limiter"}
FULL_DRY = 10 ** (-30 / 20)        # Dry at or under -30 dB counts as no dry signal (REAPER's default is -150 dB)
FULL_WET = 10 ** (-1 / 20)         # Wet at or over -1 dB counts as fully wet (REAPER's default is 0 dB)
NO_WET = 10 ** (-60 / 20)          # Wet under -60 dB: the compressed path is not heard
SAT_CLIP_DB = 20 * math.log10(0.8413951)     # where Hypnomix Saturator's curves saturate (-1.5 dBFS)
SAT_CURVES = {0: "Soft Sine", 1: "Analog Clip", 2: "Hard Clip"}
METERS = ("hypnomix probe", "hypnomix main")  # measuring devices: the audio passes untouched


def ace_eq_low_cut(d):
    """Does this ACE EQ, or ACE High/Low Pass Filter, cut the lows? (ACE EQ's High Pass band on; the filter's High
    Pass Steepness above 0, which is off.) None when it is neither."""
    low = d.name.lower()
    if (d.uid or "").startswith("urn:ardour:a-eq") or low.startswith("ace eq"):
        return float(d.params.get("High Pass", 0.0)) > 0.5
    if "high/low pass" in low:
        return float(d.params.get("High Pass Steepness", 0.0)) > 0.5
    return None


def ace_eq_low_cut_hz(d):
    """High-pass frequency in Hz when an ACE EQ or ACE High/Low Pass Filter cuts the lows, else None."""
    if not ace_eq_low_cut(d):
        return None
    for k in ("High Pass Frequency", "High Pass Cut off frequency"):
        if k in d.params:
            return float(d.params[k])
    return 100.0 if "high/low pass" in d.name.lower() else 30.0     # each plug-in's own default when not saved


def is_ace_reverb(d):
    return (d.uid or "").startswith("urn:ardour:a-reverb") or "ace reverb" in d.name.lower()


def is_ace_delay(d):
    return (d.uid or "").startswith("urn:ardour:a-delay") or "ace delay" in d.name.lower()


def is_return_track(t):
    return t.kind in ("bus", "aux", "return") or bool(
        re.search(r"\b(reverb|verb|return|send|aux|bus|room|hall|plate|space)\b", t.name, re.I))


def is_low_end_track(t, role_name, kind):
    return (kind == "bass" or role_name in ("bass", "kick")
            or bool(re.search(r"\b(bass|kick|808|sub)\b", t.name, re.I)))


def _param_delay_item(d, label, tempo):
    """Judge a delay whose controls are in `d.params` (ACE Delay, or ReaDelay when controls are present)."""
    pm = {k.lower(): float(v) for k, v in (d.params or {}).items() if isinstance(v, (int, float))}
    synced = False
    for k in ("sync bpm", "sync", "bpm sync", "tempo sync"):     # ACE Delay's toggle is "Sync BPM"
        if k in pm:
            synced = pm[k] > 0.5
            break
    if not synced and pm.get("length (musical)", 0.0) > 0:
        synced = True
    if synced:
        return None
    val = None
    for k in ("delay time", "time", "delay", "length (time)"):
        if k in pm:
            val = pm[k]
            break
    if val is None or val <= 0:
        return None
    return DV.judge_delay(label, False, val, tempo)        # ACE Delay's Time and ReaDelay's length are in ms


def _param_reverb_low_cut(d):
    """Built-in low-cut frequency in Hz from `d.params`, or None when off / absent."""
    pm = {k.lower(): float(v) for k, v in (d.params or {}).items() if isinstance(v, (int, float))}
    for k in ("high pass", "low cut", "highpass", "lowcut"):
        if k in pm:
            v_ = pm[k]
            if v_ <= 0.5:
                return None
            if v_ >= 20.0:
                return v_
            for fk in ("high pass frequency", "low cut frequency", "high pass freq", "low cut freq"):
                if fk in pm and pm[fk] > 0:
                    return pm[fk]
            return 200.0
    for fk in ("high pass frequency", "low cut frequency", "high pass freq", "low cut freq"):
        if fk in pm and pm[fk] >= 20.0:
            return pm[fk]
    return None


def _review_space_devices(p, t, devs, role_name, kind, eq_lo_cut_hz, items, notes):
    """Delay-time and reverb low-cut checks for one track (works with or without a track render)."""
    is_ret = is_return_track(t)
    is_low = is_low_end_track(t, role_name, kind)
    for k, d in enumerate(devs):
        if not d.on:
            continue
        low = d.name.lower()
        label = d.name if p.daw == "ardour" else _label(d)
        base = dict(track=t.name, index=t.index, fx=k, device=label, role=kind)
        if (p.daw == "ardour" and is_ace_delay(d)) or (p.daw == "reaper" and "readelay" in low):
            it = _param_delay_item(d, label, getattr(p, "music_tempo", p.tempo))
            if it is not None:
                items.append(dict(base, **it))
        elif (p.daw == "ardour" and is_ace_reverb(d)) or (p.daw == "reaper" and ("reaverbate" in low or "reaverb" in low)):
            rcut = _param_reverb_low_cut(d)
            eff = max(c for c in (rcut, eq_lo_cut_hz) if c is not None) if (rcut is not None or eq_lo_cut_hz is not None) else None
            it, nt = DV.judge_reverb(label, eff, is_ret, is_low, t.name)
            if it is not None:
                items.append(dict(base, **it))
            if nt is not None:
                notes.append(nt)


def is_saturator(d):
    return (d.uid or "") == "urn:hypnomix:saturator" or d.name.lower().startswith("hypnomix saturator")


def saturate(x, d):
    """Hypnomix Saturator's level on `x` (its curves at the plain rate, without the 4x oversampling): Drive into the
    curve, Mix against the dry signal, then Output. Returns (output, settings)."""
    g = lambda k, dflt: float(d.params.get(k, dflt))
    drive, curve, out_db, mix = g("Drive", 0.0), int(round(g("Curve", 0.0))), g("Output", 0.0), g("Mix", 100.0) / 100
    c = 10 ** (SAT_CLIP_DB / 20)
    u = x * 10 ** (drive / 20)
    if curve == 2:
        wet = np.clip(u, -c, c)
    elif curve == 1:
        wet = c * np.tanh(u / c)
    else:
        wet = np.where(np.abs(u) < c * np.pi / 2, c * np.sin(np.clip(u / c, -np.pi / 2, np.pi / 2)), np.sign(u) * c)
    y = (x * (1 - mix) + wet * mix) * 10 ** (out_db / 20)
    return y, dict(drive=drive, curve=SAT_CURVES.get(curve, f"curve {curve}"), hard=curve == 2, output=out_db,
                   mix=mix * 100)


def mix(vals):
    """'wet', 'dry' (Wet at 0: no compression heard) or 'parallel', from ReaComp's Dry and Wet raw amplitudes."""
    g = lambda k: vals[SCP.P[k]] if SCP.P[k] < len(vals) else None
    dry, wet = g("dry"), g("wet")
    if dry is None or wet is None:
        return "wet", dry, wet
    if wet < NO_WET:
        return "dry", dry, wet
    if dry <= FULL_DRY and wet >= FULL_WET:
        return "wet", dry, wet
    return "parallel", dry, wet


def _db(v):
    return "-inf" if v is None or v <= 1e-9 else f"{20 * math.log10(v):.0f}"


def part(role):
    """scan_project's roles (engineer.roles) -> the devices check's kinds of part."""
    if role == "lead_vocal":
        return "lead"
    if role == "backing_vocal":
        return "harmony"
    if role == "bass":
        return "bass"
    if role in DRUM_ROLES:
        return "drums"
    return "other"


def _label(d):
    """The name the person gave the plug-in in REAPER (the VST line's fifth field), else its own name."""
    tk = getattr(d.native, "tokens", None) or []
    renamed = str(tk[4]).strip() if d.kind.startswith("VST") and len(tk) > 4 else ""
    return renamed or d.name


def ardour_device(p, t, d, k, x, kind, f0, base, items, notes, known, eqs, lo_cut):
    """One plug-in of a HypnoDAW track, in chain order, on the signal `x` it gets. Returns the signal after it and
    the walk's state (known level, EQs seen, low cut seen)."""
    label = d.name
    cut = ace_eq_low_cut(d)
    if cut is not None:
        eqs += 1
        return x, known, eqs, lo_cut or cut             # its own level change is not modelled (as ReaEQ's)
    if any(d.name.lower().startswith(m) for m in METERS):
        return x, known, eqs, lo_cut
    if SCP.is_ace_comp(d):
        c = SCP.ace_settings(d)
        if not c["on"]:
            return x, known, eqs, lo_cut                # its Enable control is off: the audio passes untouched
        if c["switch"]:
            if d.sidechain or d.sidechain_off:
                notes.append(f"devices: '{label}' on {t.name} is keyed from {', '.join(d.sidechain or d.sidechain_off)} "
                             "(a sidechain): the effects group's sidechain check covers it")
                return x, False, eqs, lo_cut            # ducking: the level after it follows the key
            notes.append(f"devices: '{label}' on {t.name} has its Sidechain switch on and nothing keys it, so it "
                         "does not compress")
            return x, known, eqs, lo_cut
        if not known:
            items.append(dict(base, kind="unknown", problem=f"after a plug-in this check does not model: the level "
                              f"reaching '{label}' is unknown, so it isn't judged"))
            return x, known, eqs, lo_cut
        act, _, _ = DV.active(x)
        makeup = 10 ** (c.get("makeup_db", 0.0) / 20)
        if c["dry_wet"] < DV.FULL_WET:
            gr, m = DV.measure_comp(x, act, c)
            items.append(dict(base, kind="unknown", fkind="ace-parallel", problem=DV.parallel_text(label, c, m)))
            return x * (10 ** (gr / 20)) * makeup, known, eqs, lo_cut
        gr, m, new, m2, problems, target = DV.judge_compressor(x, act, dict(c), kind, getattr(p, "music_tempo", p.tempo), f0)
        items.append(dict(base, kind="compressor", cur=c, new=new, m=m, m2=m2, problems=problems, target=target,
                          route_id=t.route_id, plugin_id=d.native.get("id") if d.native is not None else None))
        return x * (10 ** (gr / 20)) * makeup, known, eqs, lo_cut
    if is_saturator(d):
        if float(d.params.get("Enable", 1.0)) <= 0.5:
            return x, known, eqs, lo_cut
        y, st = saturate(x, d)
        if known:
            peak = 20 * math.log10(max(float(np.max(np.abs(x))) if len(x) else 0.0, 1e-9))
            over = peak + st["drive"] - SAT_CLIP_DB
            allow = 4.0 if st["hard"] else 9.0
            if over > allow:
                items.append(dict(base, kind="saturator-drive", sat=st, over=over, allow=allow,
                                  new_drive=round(max(-12.0, st["drive"] - (over - allow + 3.0)) * 2) / 2))
        return y, known, eqs, lo_cut
    return x, False, eqs, lo_cut                        # the level after it is not modelled


def review(p, R, role):
    """[item dicts], [notes] for every heard audio track with plug-ins."""
    items, notes, skipped, dup = [], [], [], []
    names = {}
    for t in p.tracks:
        names[t.name] = names.get(t.name, 0) + 1
    for t in p.tracks:
        devs = list(t.devices)
        if not devs:
            continue
        if names[t.name] > 1:                          # renders are keyed by name: a shared name is ambiguous
            if t.name not in dup:
                dup.append(t.name)
            continue
        if t.kind == "folder" or t.name not in R.files:
            if not (p.daw == "reaper" and t.native is not None and t.native.get("FX", cast=int, default=1) == 0):
                eq_hz = None
                for d in devs:
                    if not d.on:
                        continue
                    if p.daw == "ardour":
                        hz = ace_eq_low_cut_hz(d)
                        if hz is not None:
                            eq_hz = max(eq_hz or 0.0, hz)
                    elif "reaeq" in d.name.lower():
                        try:
                            for b in E.ReaEQ(d.native).bands:
                                if b["on"] and b["type"] == 4:
                                    eq_hz = max(eq_hz or 0.0, float(b["freq"]))
                        except Exception:
                            pass
                rname = role.get(t.name)
                _review_space_devices(p, t, devs, rname, part(rname), eq_hz, items, notes)
            skipped.append(t.name)
            continue
        if p.daw == "reaper" and t.native is not None and t.native.get("FX", cast=int, default=1) == 0:
            continue                                   # the effects group says the chain is off
        x = SC.load_mono(str(R.files[t.name]))
        rname = role.get(t.name)
        kind = part(rname)
        f0 = SC.lowest_note(x) if kind in ("bass", "drums") else None
        known, eqs, lo_cut, eq_lo_cut_hz, unread = True, 0, False, None, []
        for k, d in enumerate(devs):
            if not d.on:
                continue
            low = d.name.lower()
            label = _label(d)
            base = dict(track=t.name, index=t.index, fx=k, device=label, role=kind)
            if p.daw == "ardour":
                hz = ace_eq_low_cut_hz(d)
                if hz is not None:
                    eq_lo_cut_hz = max(eq_lo_cut_hz or 0.0, hz)
                x, known, eqs, lo_cut = ardour_device(p, t, d, k, x, kind, f0, base, items, notes, known, eqs, lo_cut)
                continue
            if "reaeq" in low:
                try:
                    st = E.ReaEQ(d.native)
                except Exception:
                    unread.append(label)
                    continue
                eqs += 1                               # only a ReaEQ whose bands were read counts
                for b in st.bands:
                    if b["on"] and b["type"] == 4:     # 4 = high pass
                        lo_cut = True
                        eq_lo_cut_hz = max(eq_lo_cut_hz or 0.0, float(b["freq"]))
                continue
            if "reacomp" in low:
                try:
                    st = SCP.State(d.native)
                except Exception:
                    unread.append(label)
                    known = False
                    continue
                c = SCP.settings(st.vals)
                if c["channel"] >= 1:
                    notes.append(f"devices: '{label}' on {t.name} listens to channels {c['channel'] + 1}/"
                                 f"{c['channel'] + 2} (a sidechain): the effects group's sidechain check covers it")
                    continue
                how, dry, wet = mix(st.vals)
                if how == "dry":
                    items.append(dict(base, kind="unknown", fkind="reacomp-dry", problem=f"ReaComp '{label}' has Wet at {_db(wet)} dB, so "
                                      "none of its compression is heard: it isn't judged"))
                    if dry is None or abs(20 * math.log10(max(dry, 1e-9))) > 0.5:
                        known = False                  # the dry path changes the level (or mutes it)
                    continue
                if how == "parallel":
                    items.append(dict(base, kind="unknown", fkind="reacomp-parallel", problem=f"ReaComp '{label}' mixes dry ({_db(dry)} dB) and "
                                      f"wet ({_db(wet)} dB): parallel compression. Its usual ranges are for a fully "
                                      "wet compressor, so it isn't judged and nothing is changed"))
                    known = False                      # the level after a parallel mix is not modelled
                    continue
                if not known:
                    items.append(dict(base, kind="unknown", problem=f"after a plug-in this check does not model: the "
                                      f"level reaching '{label}' is unknown, so it isn't judged"))
                    continue
                act, _, _ = DV.active(x)
                gr, m, new, m2, problems, target = DV.judge_compressor(x, act, dict(c), kind, getattr(p, "music_tempo", p.tempo), f0)
                items.append(dict(base, kind="compressor", cur=c, new=new, m=m, m2=m2, problems=problems,
                                  target=target, vals=[float(v) for v in st.vals]))
                x = x * (10 ** (gr / 20))
                continue
            what = next((v for w, v in UNREAD.items() if w in low), None)
            if what:
                items.append(dict(base, kind="unread", what=what))
            known = False                              # the level after it is not modelled
        _review_space_devices(p, t, devs, rname, kind, eq_lo_cut_hz, items, notes)
        if kind not in ("bass", "drums") and eqs and not lo_cut:
            spec = np.abs(np.fft.rfft(x[: SC.SR * 60]))
            fr = np.fft.rfftfreq(min(len(x), SC.SR * 60), 1 / SC.SR)
            e_low = 10 * math.log10(max(1e-12, (spec[fr < 80] ** 2).sum() / max(1e-12, (spec ** 2).sum())))
            if e_low > -25:
                items.append(dict(track=t.name, index=t.index, fx=None, role=kind, kind="eq-lowcut",
                                  device="ACE EQ" if p.daw == "ardour" else "ReaEQ",
                                  e_low=e_low))
        if unread:
            notes.append(f"devices: {t.name}: {', '.join(unread)}: saved state not in a layout this check reads")
    if dup:
        notes.append("devices: more than one track is called " + ", ".join(f"'{n}'" for n in dup[:8])
                     + (" ..." if len(dup) > 8 else "") + ": their plug-ins are not judged (rename them and re-scan)")
    if skipped:
        notes.append("devices: plug-ins on folder, MIDI or silent tracks not judged, apart from the delay and reverb "
                     "space checks (no render of their own; the "
                     "master track's plug-ins are not read at all): "
                     + ", ".join(skipped[:8]) + (" ..." if len(skipped) > 8 else ""))
    return items, notes


def findings(p, items):
    out = []
    ace = p.daw == "ardour"
    comp = "ACE Compressor" if ace else "ReaComp"
    for n, it in enumerate(items, 1):
        base = dict(id=f"devices-{n}", tool="devices", track=it["track"], where="", device=it["device"])
        if it["kind"] == "compressor":
            c, w = it["cur"], it["new"]
            m, m2 = ({k: v + 0.0 for k, v in d.items()} for d in (it["m"], it["m2"]))     # no "-0.0 dB"
            lo, hi = it["target"]
            fmt = lambda s: (f"threshold {s['threshold_db']:.1f} dB, ratio "
                             f"{'inf' if s['ratio'] >= 999 else format(s['ratio'], '.1f')}:1, attack {s['attack']:.3g} ms, "
                             f"release {s['release']:.0f} ms")
            ok = not it["problems"] and lo <= m["median"] <= hi * 1.25
            f = dict(base, kind="compressor", severity="info" if ok else ("medium" if len(it["problems"]) > 1 else "low"),
                     problem=(f"{comp} '{it['device']}' ({it['role']}): turns the part down {m['median']:.1f} dB while "
                              f"it plays ({m['loud']:.0f} dB on loud moments, working {m['working']:.0%} of the time); now "
                              f"{fmt(c)}" + ("; " + "; ".join(it["problems"]) if it["problems"] else
                                             ("; within the usual range for this kind of part" if ok else ""))),
                     fix=(f"fine as it is (a suggestion for {lo}-{hi} dB anyway: {fmt(w)})" if ok else
                          f"try {fmt(w)} in the {comp}: about {m2['median']:.1f} dB while it plays ({lo}-{hi} dB is "
                          "usual for this kind of part). An option"),
                     applies="info" if ok else "manual", settings={k: float(w[k]) for k in KEYS})
            if not ok and p.daw == "reaper":
                f.update(applies="set", edit=dict(op="reacomp", track=it["track"], index=it["index"], fx=it["fx"],
                                                  cur=it["vals"], settings=f["settings"]))
            if ace:
                vals = SCP.ace_values(w)
                vals.pop("Sidechain", None)              # its own track: the key switch stays as it is (off)
                f["ace"] = dict(track=it["track"], route_id=it.get("route_id"), plugin_index=it["fx"],
                                plugin_id=it.get("plugin_id"), values=vals)
                if not ok:
                    f.update(applies="set",
                             edit=dict(op="ace-comp", track=it["track"], route_id=it.get("route_id"),
                                       plugin_id=it.get("plugin_id"), fx=it["fx"], cur=c,
                                       settings=f["settings"], values=vals))
                    f["fix"] += (". Set these in the device in HypnoDAW ("
                                 + ", ".join(f"{k} {v:g}" for k, v in vals.items()) + ")")
            out.append(f)
        elif it["kind"] == "eq-lowcut" and ace:
            out.append(dict(base, kind="eq-lowcut", severity="low",
                            problem=f"{it['e_low']:.0f} dB of its energy is under 80 Hz and no ACE EQ on the track has "
                                    "its High Pass band on: rumble under the bass",
                            fix="switch on the High Pass band of the ACE EQ on the track, 24 dB/oct, at about 80-100 Hz, "
                                "by ear: it clears room for the bass", applies="manual"))
        elif it["kind"] == "eq-lowcut":
            out.append(dict(base, kind="eq-lowcut", severity="low",
                            problem=f"{it['e_low']:.0f} dB of its energy is under 80 Hz and no ReaEQ band on the track "
                                    "is a high pass: rumble under the bass",
                            fix="open the ReaEQ on the track and set a free band's type to High Pass at about 80-100 Hz, "
                                "by ear: it clears room for the bass", applies="manual"))
        elif it["kind"] == "delay-time":
            out.append(DV.format_delay_finding(base, it))
        elif it["kind"] == "reverb-lowcut":
            out.append(DV.format_reverb_finding(base, it))
        elif it["kind"] == "saturator-drive":
            st = it["sat"]
            out.append(dict(base, kind="saturator-drive", severity="high" if it["over"] - it["allow"] >= 6 else "medium",
                            applies="manual",
                            problem=f"'{it['device']}' ({st['curve']}, Drive {st['drive']:+.1f} dB, Mix {st['mix']:.0f} %) "
                                    f"is driven {it['over']:.1f} dB past where its curve saturates (-1.5 dBFS) on the "
                                    f"loudest peak: heavy clipping",
                            fix=f"Drive {st['drive']:.1f} dB -> {it['new_drive']:.1f} dB in the device in HypnoDAW "
                                "(then check its Output level), by ear. An option",
                            settings=dict(Drive=it["new_drive"])))
        elif it["kind"] == "unread":
            how = ("a threshold just above the noise and under the quietest words" if it["what"] == "gate" else
                   "about 1-2 dB on the loudest moments catches peaks; more is crushing the part")
            out.append(dict(base, kind=f"{it['what']}-unread", severity="info", applies="info",
                            problem=f"'{it['device']}': its saved settings are not read (their layout in the .rpp has "
                                    "not been measured in REAPER), so it isn't judged",
                            fix=f"check it by ear in REAPER: {how}"))
        elif it["kind"] == "unknown":
            out.append(dict(base, kind=it.get("fkind", "unknown-level"), severity="info", applies="info", problem=it["problem"],
                            fix="check it by ear"))
    return out


def g_devices(p, R, od, a, role):
    items, notes = review(p, R, role)
    fs = findings(p, items)
    if p.daw == "ardour":
        return fs, [f"devices: {sum(1 for f in fs if f['kind'] == 'compressor')} ACE Compressor(s) judged on their "
                    "track's own audio (Range, Auto Release and Mix included); the suggestions are listed to set in the "
                    "device; ACE EQ's High Pass band and the ACE High/Low Pass Filter count as a low cut; Hypnomix "
                    "Saturator's drive is checked against where its curve saturates; plug-ins after one whose level "
                    "is not modelled are listed, not judged"] + notes
    n_set = sum(1 for f in fs if f["applies"] == "set")
    return fs, [f"devices: {sum(1 for f in fs if f['kind'] == 'compressor')} ReaComp(s) judged on their track's own "
                f"audio; {n_set} suggestion(s) `fix` can write into the ReaComp (threshold, ratio, attack, release); "
                "ReaGate and ReaLimit are listed, not judged (their saved settings are not read); a ReaComp with "
                "Wet at 0 or a parallel (dry and wet) mix is not judged; the master track's plug-ins are not read"] + notes


# ---------------------------------------------------------------- writing an approved suggestion
def raw(settings):
    """{parameter index: raw float} for the four settings a suggestion changes (units: docs/REAPER.md)."""
    r = settings["ratio"]
    return {SCP.P["thresh"]: float(10 ** (settings["threshold_db"] / 20)),
            SCP.P["ratio"]: 1.0 if r >= 999 else float(min(1.0, max(0.0, (r - 1) / 99))),
            SCP.P["attack"]: float(min(1.0, max(0.0, settings["attack"] / 500))),
            SCP.P["release"]: float(min(1.0, max(0.0, settings["release"] / 5000)))}


def blend(cur, new, share):
    """The settings `share` (0-1) of the way from the ReaComp's current ones to the suggestion."""
    if share >= 1:
        return dict(new)
    out = {}
    for k in KEYS:
        a_, b_ = cur[k], new[k]
        if k == "ratio":                                 # in REAPER's raw space (inf = 1.0, r = (r-1)/99), so a
            ra = 1.0 if a_ >= 999 else (a_ - 1) / 99     # partial approval from "inf" stays partial: inf -> 4:1
            rb = 1.0 if b_ >= 999 else (b_ - 1) / 99     # at 10% gives about 90:1
            rr = ra + (rb - ra) * share
            out[k] = 1000.0 if rr >= 0.9999 else 1 + rr * 99
        else:
            out[k] = a_ + (b_ - a_) * share
    return out


def apply(p, f, ed, share=1.0):
    """Write one approved ReaComp suggestion into the loaded project. Returns a log line; ValueError if the
    ReaComp is not as the scan found it."""
    t = next((x for x in p.tracks if x.index == ed.get("index") and x.name == ed["track"]), None)
    if t is None:
        same = [x for x in p.tracks if x.name == ed["track"]]
        if len(same) > 1:
            raise ValueError(f"two tracks are called '{ed['track']}': re-scan")
        t = same[0] if same else None
    if t is None or ed["fx"] >= len(t.devices) or "reacomp" not in t.devices[ed["fx"]].name.lower():
        raise ValueError(f"the ReaComp on '{ed['track']}' is no longer where the scan found it")
    st = SCP.State(t.devices[ed["fx"]].native)
    if len(st.vals) != len(ed["cur"]) or any(abs(a - b) > 1e-6 for a, b in zip(st.vals, ed["cur"])):
        raise ValueError(f"the ReaComp on '{ed['track']}' was changed since the scan: re-scan")
    c = SCP.settings(st.vals)
    want = blend(c, ed["settings"], share)
    for i, v in raw(want).items():
        st.vals[i] = v
    st.write()
    back = SCP.settings(st.vals)
    return (f"- {f['id']}: ReaComp on {t.name}: threshold {back['threshold_db']:.1f} dB, ratio "
            f"{'inf' if back['ratio'] >= 999 else format(back['ratio'], '.1f')}:1, attack {back['attack']:.3g} ms, "
            f"release {back['release']:.0f} ms" + (f" ({share * 100:.0f}% of the way)" if share < 1 else ""))
