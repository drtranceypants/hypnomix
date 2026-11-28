"""List and edit track and plug-in automation in a REAPER project (.rpp) or HypnoMix Studio session (.ardour).

Always writes to a NEW file in the same folder as the original; never overwrites the source or an existing file.
Respects HypnoMix's smooth-automation rules (engineer/automation_rules.py): level moves stay within 3 dB (trim 4 dB)
with ~1.2 s S-curves, and buses carrying non-vocal tracks are refused.

  list   PROJECT [--track NAME]
  show   PROJECT TRACK TARGET
  offset PROJECT OUT TRACK TARGET dB [--from BAR --to BAR]
  dip    PROJECT OUT TRACK TARGET dB BAR1 BAR2 [--ramp BEATS]
"""
import math
import sys
from pathlib import Path

from hypnomix import project as PJ
from hypnomix.engineer import automation_rules as RULES
from hypnomix.project import ardour as AR
from hypnomix.project import ardour_automation as AA
from hypnomix.project import ardour_edit as AE
from hypnomix.project import rpp_edit as RE

VOL_LABELS = {"volume", "volume (pre-fx)", "trim volume", "send volume"}


def is_project(path):
    p = Path(path)
    return p.suffix.lower() in (".rpp", ".ardour") or p.is_dir()


def _fail(msg):
    print(msg, file=sys.stderr)
    sys.exit(2)


def _db(v):
    return 20 * math.log10(v) if v > 0 else -math.inf


def _is_vol_like(label):
    low = str(label or "").strip().lower()
    return low in VOL_LABELS or low.startswith("send ")


def _bar_to_s(p, bar_num):
    return (float(bar_num) - 1.0) * p.beats_per_bar * 60.0 / p.tempo


def _s_to_bar(p, sec):
    return float(sec) * p.tempo / (60.0 * p.beats_per_bar) + 1.0


def _beats_to_s(p, beats):
    return float(beats) * 60.0 / p.tempo


def _find_track(p, name):
    low = name.lower()
    hits = [t for t in p.tracks if t.name.lower() == low] or \
           [t for t in p.tracks if t.name.lower().startswith(low)]
    if len(hits) != 1:
        _fail(f"track {name!r}: {'ambiguous' if hits else 'not found'}; tracks: {[t.name for t in p.tracks]}")
    return hits[0]


def _check_out(src, out):
    src = Path(src).expanduser().resolve()
    out = Path(out).expanduser().resolve()
    if out == src:
        _fail("refusing to overwrite the source project: give a new file name.")
    if out.parent != src.parent:
        _fail(f"the new file must be in the same folder as the original ({src.parent.name}).")
    if out.suffix.lower() != src.suffix.lower():
        _fail(f"the new file must end in {src.suffix}.")
    if out.exists():
        _fail(f"refusing to overwrite an existing file ({out.name}): give a new file name.")
    return out


def _reaper_facts(p, track):
    kids = []
    if track.kind == "master":
        kids = [{"name": t.name, "routeType": "midi_track" if t.kind == "midi" else "audio_track"}
                for t in p.tracks if t.kind in ("audio", "midi")]
    elif track.kind in ("folder", "return"):
        for t in p.tracks:
            if t is track or t.kind in ("folder", "return", "master"):
                continue
            cur = t.parent
            while cur is not None:
                if cur is track:
                    kids.append({"name": t.name, "routeType": "midi_track" if t.kind == "midi" else "audio_track"})
                    break
                cur = cur.parent
    return {"trackName": track.name, "isBus": track.kind in ("folder", "return"),
            "isMaster": track.kind == "master", "feeders": kids}


def _check_bus(p, track, kind):
    facts = AA.facts_of(p, track) if p.daw == "ardour" else _reaper_facts(p, track)
    others = RULES.non_vocal(facts)
    if others:
        _fail(RULES.sentence([RULES.mixed_bus(facts, others, kind)]))


def _check_level_delta(delta_db, is_trim=False):
    lim = RULES.TRIM_DB if is_trim else RULES.LINE_DB
    if abs(delta_db) > lim + 1e-6:
        who = "a trim" if is_trim else "a line"
        _fail(RULES.sentence([f"a move of {delta_db:+.1f} dB exceeds the {lim:g} dB limit ({who} stays within {lim:g} dB)"]))


def _ardour_control(track, target):
    """Map a target label ('Volume', 'Trim Volume', '<Plugin>/<Param>') to (control, is_level, base_value)."""
    low = str(target or "").strip().lower()
    rt = track.native
    if low in ("volume", "gain", "fader"):
        pr = next((x for x in rt.findall("Processor") if x.get("type") == "amp"), None)
        ctl = AR.controllable(pr, "gaincontrol") if pr is not None else None
        raw = AR.num(ctl.get("value"), None) if ctl is not None else None
        base = _db(raw) if isinstance(raw, (int, float)) and raw > 0 else None
        return "gain", True, base
    if low in ("trim volume", "trim"):
        pr = next((x for x in rt.findall("Processor") if x.get("type") == "trim"), None)
        ctl = AR.controllable(pr, "trimcontrol") if pr is not None else None
        raw = AR.num(ctl.get("value"), None) if ctl is not None else None
        base = _db(raw) if isinstance(raw, (int, float)) and raw > 0 else None
        return "trim", True, base
    for pr in rt.findall("Processor"):
        if pr.get("type") not in AR.PLUGIN_TYPES:
            continue
        pname = pr.get("name", "?")
        for ctl in pr.findall("Controllable"):
            idx = ctl.get("parameter")
            if idx is None:
                continue
            cname = ctl.get("name") or f"param {idx}"
            if f"{pname}/{cname}".lower() == low or f"{pname}/param {idx}".lower() == low:
                return f"plugin:{pr.get('id')}:{idx}", False, AR.num(ctl.get("value"), 0.0)
    _fail(f"no automatable target {target!r} on {track.name}.")


def _s_curve_offset(pts, delta, t0, t1, ramp_s, vol_like=True, fader=False):
    """Return new [(t, v)] with `delta` (dB if vol_like else raw) applied over [t0, t1] (open ends allowed)."""
    if t0 is None and t1 is None:
        if vol_like:
            scale = RE.lin(delta)
            return [(t, v * scale) for t, v in pts]
        return [(t, v + delta) for t, v in pts]

    from hypnomix.project.model import envelope_at
    def val(t):
        return float(envelope_at(pts, t, fader)) if pts else (1.0 if vol_like else 0.0)

    lo = -math.inf if t0 is None else t0
    hi = math.inf if t1 is None else t1
    a0 = (t0 - ramp_s) if t0 is not None else None
    b1 = (t1 + ramp_s) if t1 is not None else None

    def factor(t):
        if t0 is not None and t <= a0:
            return 0.0
        if t1 is not None and t >= b1:
            return 0.0
        if t0 is not None and t < t0:
            f = (t - a0) / max(ramp_s, 1e-6)
            return 0.5 * (1.0 - math.cos(math.pi * f))
        if t1 is not None and t > t1:
            f = (b1 - t) / max(ramp_s, 1e-6)
            return 0.5 * (1.0 - math.cos(math.pi * f))
        return 1.0

    times = sorted({t for t, _ in pts} | {x for x in (a0, t0, t1, b1) if x is not None and x >= 0.0})
    out = []
    for t in times:
        base = val(t)
        w = factor(t)
        if vol_like:
            out.append((t, base * RE.lin(delta * w)))
        else:
            out.append((t, base + delta * w))
    return out


# ---------------------------------------------------------------- commands
def cmd_list(a):
    p = PJ.load(a.set)
    for t in p.tracks:
        if a.track and not t.name.lower().startswith(a.track.lower()):
            continue
        for lab, pts in t.envelopes.items():
            if not pts:
                continue
            vl = _is_vol_like(lab)
            vals = [_db(v) if vl else v for _, v in pts]
            unit = " dB" if vl else ""
            print(f"{t.name[:28]:<29}{lab[:34]:<35}{len(pts):>4} pts  bars {_s_to_bar(p, pts[0][0]):6.1f}–"
                  f"{_s_to_bar(p, pts[-1][0]):6.1f}  {min(vals):7.1f}…{max(vals):6.1f}{unit}")


def cmd_show(a):
    p = PJ.load(a.set)
    t = _find_track(p, a.track)
    low = a.target.lower()
    for lab, pts in t.envelopes.items():
        if lab.lower() == low:
            vl = _is_vol_like(lab)
            for tt, v in pts:
                print(f"  bar {_s_to_bar(p, tt):7.2f}   {_db(v):7.2f} dB" if vl else f"  bar {_s_to_bar(p, tt):7.2f}   {v}")
            return
    _fail("no such envelope (use `list`)")


def cmd_offset(a):
    p = PJ.load(a.set)
    out = _check_out(p.path, a.out)
    t = _find_track(p, a.track)
    t0 = _bar_to_s(p, a.frm) if a.frm is not None else None
    t1 = _bar_to_s(p, a.to) if a.to is not None else None
    if t0 is not None and t1 is not None and t1 <= t0:
        _fail("--to must be after --from.")

    if p.daw == "reaper":
        env, vl = RE.find_envelope(t, a.target)
        if env is None and a.target.lower() == "volume":
            env = RE.volume_envelope(t, create=True)
            vl = True
        if env is None:
            _fail(f"no active envelope {a.target!r} on {t.name}.")
        is_trim = a.target.lower() == "trim volume"
        _check_bus(p, t, "trim" if is_trim else ("gain" if vl else "plugin"))
        if vl:
            _check_level_delta(a.db, is_trim=is_trim)
        pts = [(tm, v) for tm, v, _ in RE.points(env)]
        new_pts = _s_curve_offset(pts, a.db, t0, t1, RULES.RAMP_S, vol_like=vl, fader=vl and RE.is_fader(env))
        RE.write_envelope_points(env, new_pts, clamp=(0.0, RE.MAX_LIN) if vl else None)
        RE.save(p, out)
        errs = RE.check(p.path, out)
        if errs:
            out.unlink(missing_ok=True)
            _fail("written project failed structure check: " + "; ".join(errs))
        print(f"wrote {out}")
        return

    if p.daw == "ardour":
        control, level, base = _ardour_control(t, a.target)
        _check_bus(p, t, RULES.kind(control))
        if level:
            _check_level_delta(a.db, is_trim=(control == "trim"))
        existing = t.envelopes.get(a.target) or next(
            (v for k, v in t.envelopes.items() if k.lower() == a.target.lower()), None)
        if existing:
            pts_db = [(tm, _db(v) if level else v) for tm, v in existing]
        elif base is not None:
            pts_db = [(0.0, base), (max(10.0, (t1 or t0 or 0.0) + RULES.RAMP_S + 1.0), base)]
        else:
            _fail(RULES.sentence([RULES.unknown(RULES.kind(control))]))
        if t0 is None and t1 is None:
            # shift the whole curve: for level lanes, start and end on the existing line with S-curves so rules hold
            if level and len(pts_db) >= 2:
                span_t0 = pts_db[0][0]
                span_t1 = pts_db[-1][0]
                ramp = min(RULES.RAMP_S, max(0.0, (span_t1 - span_t0) / 3.0))
                if ramp >= RULES.shortest(a.db) + 0.02 and span_t1 - span_t0 > 2 * ramp:
                    new_pts = [(span_t0, pts_db[0][1]), (span_t0 + ramp, pts_db[0][1] + a.db),
                               (span_t1 - ramp, pts_db[-1][1] + a.db), (span_t1, pts_db[-1][1])]
                else:
                    new_pts = [(tm, v + a.db) for tm, v in pts_db]
            else:
                new_pts = [(tm, v + a.db) for tm, v in pts_db]
        else:
            lo = max(0.0, (t0 - RULES.RAMP_S) if t0 is not None else pts_db[0][0])
            hi = (t1 + RULES.RAMP_S) if t1 is not None else max(pts_db[-1][0], (t0 or 0.0) + RULES.RAMP_S * 2)
            base_at = lambda x: _interp(pts_db, x)
            new_pts = []
            if t0 is not None:
                new_pts.append((lo, base_at(lo)))
                new_pts.append((t0, base_at(t0) + a.db))
            else:
                new_pts.append((lo, base_at(lo) + a.db))
            if t1 is not None:
                new_pts.append((t1, base_at(t1) + a.db))
                new_pts.append((hi, base_at(hi)))
            else:
                new_pts.append((hi, base_at(hi) + a.db))
        try:
            AA.write_file(p, t, control, new_pts, allow_existing=True)
        except ValueError as e:
            _fail(str(e))
        AE.save(p, out)
        errs = AE.check(p.path, out, automation=True)
        if errs:
            out.unlink(missing_ok=True)
            _fail("written session failed structure check: " + "; ".join(errs))
        print(f"wrote {out}")
        return

    _fail(f"unsupported project type: {p.daw}")


def _interp(pts, t):
    if not pts:
        return 0.0
    if t <= pts[0][0]:
        return pts[0][1]
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        if t0 <= t <= t1:
            return v0 if t1 - t0 <= 1e-9 else v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return pts[-1][1]


def cmd_dip(a):
    p = PJ.load(a.set)
    out = _check_out(p.path, a.out)
    t = _find_track(p, a.track)
    t0, t1 = _bar_to_s(p, a.bar1), _bar_to_s(p, a.bar2)
    if t1 <= t0:
        _fail("BAR2 must be after BAR1.")
    ramp_s = max(_beats_to_s(p, a.ramp), RULES.RAMP_S)

    if p.daw == "reaper":
        env, vl = RE.find_envelope(t, a.target)
        if env is None and a.target.lower() == "volume":
            env = RE.volume_envelope(t, create=True)
            vl = True
        if env is None:
            _fail(f"no active envelope {a.target!r} on {t.name}.")
        is_trim = a.target.lower() == "trim volume"
        _check_bus(p, t, "trim" if is_trim else ("gain" if vl else "plugin"))
        if vl:
            _check_level_delta(a.db, is_trim=is_trim)
        if a.target.lower() == "volume" and a.db <= 0:
            RE.dip(t, t0, t1, abs(a.db), ramp=ramp_s)
        else:
            pts = [(tm, v) for tm, v, _ in RE.points(env)]
            new_pts = _s_curve_offset(pts, a.db, t0, t1, ramp_s, vol_like=vl, fader=vl and RE.is_fader(env))
            RE.write_envelope_points(env, new_pts, clamp=(0.0, RE.MAX_LIN) if vl else None)
        RE.save(p, out)
        errs = RE.check(p.path, out)
        if errs:
            out.unlink(missing_ok=True)
            _fail("written project failed structure check: " + "; ".join(errs))
        print(f"wrote {out}")
        return

    if p.daw == "ardour":
        control, level, base = _ardour_control(t, a.target)
        _check_bus(p, t, RULES.kind(control))
        if level:
            _check_level_delta(a.db, is_trim=(control == "trim"))
        if base is None:
            _fail(RULES.sentence([RULES.unknown(RULES.kind(control))]))
        existing = t.envelopes.get(a.target) or next(
            (v for k, v in t.envelopes.items() if k.lower() == a.target.lower()), None)
        if existing:
            pts_db = [(tm, _db(v) if level else v) for tm, v in existing]
            base_at = lambda x: _interp(pts_db, x)
        else:
            base_at = lambda x: base
        a0 = max(0.0, t0 - ramp_s)
        b1 = t1 + ramp_s
        if t0 - a0 < RULES.shortest(a.db) + 0.02:
            _fail(RULES.sentence([f"BAR1 ({t0:.2f} s) is too close to the start for a smooth {a.db:+.1f} dB dip"]))
        pts = [(a0, base_at(a0)), (t0, base_at(t0) + a.db), (t1, base_at(t1) + a.db), (b1, base_at(b1))]
        try:
            AA.write_file(p, t, control, pts, allow_existing=True)
        except ValueError as e:
            _fail(str(e))
        AE.save(p, out)
        errs = AE.check(p.path, out, automation=True)
        if errs:
            out.unlink(missing_ok=True)
            _fail("written session failed structure check: " + "; ".join(errs))
        print(f"wrote {out}")
        return

    _fail(f"unsupported project type: {p.daw}")


def dispatch(a):
    {"list": cmd_list, "show": cmd_show, "offset": cmd_offset, "dip": cmd_dip}[a.cmd](a)
