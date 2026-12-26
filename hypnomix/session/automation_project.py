"""List and edit track and plug-in automation in a REAPER project (.rpp) or HypnoDAW session (.ardour).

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


def _grid(p):
    """(tempo, beats per bar) of the project, both usable; else one plain line (a project saved with no tempo, or a
    damaged one, would otherwise divide by zero or put the change at a time that is not a number)."""
    tempo, bpb = getattr(p, "tempo", None), getattr(p, "beats_per_bar", None)
    ok = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0
    if not ok(tempo) or not ok(bpb):
        _fail("this project has no usable tempo or time signature, so bars cannot be placed in it; nothing was written.")
    return tempo, bpb


def _bar_to_s(p, bar_num):
    tempo, bpb = _grid(p)
    if getattr(p, "follows_a_map", False):
        return max(0.0, p.seconds_at((float(bar_num) - 1.0) * bpb))
    return (float(bar_num) - 1.0) * bpb * 60.0 / tempo


def _s_to_bar(p, sec):
    try:
        if getattr(p, "follows_a_map", False):
            return p.bar(float(sec))
        return float(sec) * p.tempo / (60.0 * p.beats_per_bar) + 1.0
    except (TypeError, ValueError, ZeroDivisionError):
        return float("nan")                 # list and show still print the points of a project with no usable grid


def _beats_to_s(p, beats):
    tempo = _grid(p)[0]
    return float(beats) * 60.0 / (p.music_tempo if getattr(p, "follows_a_map", False) else tempo)


def _find_track(p, name):
    low = name.lower()
    hits = [t for t in p.tracks if (t.name or "").lower() == low] or \
           [t for t in p.tracks if (t.name or "").lower().startswith(low)]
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
    """automation_list's route facts for a REAPER track: a folder, or a track that receives sends (AUXRECV), is a
    bus, and it carries every track inside it or sending to it (a bus among them followed in turn)."""
    by_index = {t.index: t for t in p.tracks}

    def sources(x):
        out = [t for t in p.tracks if t.parent is x]
        for ln in (x.native.lines("AUXRECV") if x.native is not None else []):
            try:
                src = by_index.get(int(float(ln.tokens[1])))
            except (IndexError, ValueError, OverflowError):     # OverflowError: "inf" is a float, never a whole number
                src = None
            if src is not None and src is not x:
                out.append(src)
        return out

    kids, seen = [], {id(track)}

    def walk(x):
        for k in sources(x):
            if id(k) in seen:
                continue
            seen.add(id(k))
            if k.clips or not sources(k):
                kids.append({"name": k.name, "routeType": "midi_track" if k.kind == "midi" else "audio_track"})
            walk(k)

    if track.kind == "master":
        kids = [{"name": t.name, "routeType": "midi_track" if t.kind == "midi" else "audio_track"}
                for t in p.tracks if t.kind in ("audio", "midi")]
    else:
        walk(track)
    is_bus = track.kind in ("folder", "return") or bool(kids)
    return {"trackName": track.name, "isBus": is_bus, "isMaster": track.kind == "master", "feeders": kids}


def _check_bus(p, track, kind):
    facts = AA.facts_of(p, track) if p.daw == "ardour" else _reaper_facts(p, track)
    others = RULES.non_vocal(facts)
    if others:
        _fail(RULES.sentence([RULES.mixed_bus(facts, others, kind)]))


def _check_level_delta(delta_db, is_trim=False):
    lim = RULES.TRIM_DB if is_trim else RULES.LINE_DB
    if not math.isfinite(delta_db):         # NaN is "not above the limit" to a plain comparison, and would be written
        _fail(RULES.sentence([f"a move must be a number of dB within {lim:g} dB; nothing was written"]))
    if abs(delta_db) > lim + 1e-6:
        who = "a trim" if is_trim else "a line"
        _fail(RULES.sentence([f"a move of {delta_db:+.1f} dB exceeds the {lim:g} dB limit ({who} stays within {lim:g} dB)"]))


def _shape(ln):
    """A PT line's shape: 0 linear, 1 square, 2 slow start/end, 3 fast start, 4 fast end, 5 bezier."""
    try:
        return int(float(ln.tokens[3])) if len(ln.tokens) > 3 else 0
    except (ValueError, OverflowError):
        return 0


def _curved_in(pts, w0, w1):
    """The time of the first existing point whose segment to the next is not a straight line and overlaps
    [w0, w1], else None: new points there would split the curve and change the ride by more than asked."""
    for (a, va, ln), (b, vb, _) in zip(pts, pts[1:]):
        if _shape(ln) != 0 and abs(vb - va) > 1e-9 and a < w1 and b > w0:
            return a
    return None


def _reaper_range(env):
    """The values an envelope can hold, (low, high), or None when unknown."""
    name = env.name
    if name in ("VOLENV2", "VOLENV", "VOLENV3") or name.startswith("AUXVOLENV"):
        return (0.0, RE.MAX_LIN)
    if name == "PARMENV":
        try:
            lo, hi = float(env.tokens[2]), float(env.tokens[3])
        except (IndexError, ValueError):
            lo, hi = 0.0, 1.0
        return (lo, hi) if hi > lo else (0.0, 1.0)
    if name.startswith("PANENV") or name.startswith("WIDTHENV"):
        return (-1.0, 1.0)
    if name == "MUTEENV":
        return (0.0, 1.0)
    return None


def _reaper_edit(p, t, a, out, delta, t0, t1, ramp_s):
    """offset and dip on an .rpp: one envelope changed with S-curve ramps, written to `out` and checked."""
    env, vl = RE.find_envelope(t, a.target)
    if env is None and a.target.lower() == "volume":
        env = RE.volume_envelope(t, create=True)
        vl = True
    if env is None:
        _fail(f"no active envelope {a.target!r} on {t.name}.")
    is_trim = a.target.lower() == "trim volume"
    _check_bus(p, t, "trim" if is_trim else ("gain" if vl else "plugin"))
    if vl:
        _check_level_delta(delta, is_trim=is_trim)
    pts3 = RE.points(env)
    if t0 is not None or t1 is not None:
        w0 = -math.inf if t0 is None else t0 - ramp_s
        w1 = math.inf if t1 is None else t1 + ramp_s
        bad = _curved_in(pts3, w0, w1)
        if bad is not None:
            _fail(f"the {a.target} envelope on {t.name} is curved at {bad:.2f} s, inside the change: "
                  "make this change by hand.")
    pts = [(tm, v) for tm, v, _ in pts3]
    new_pts = _s_curve_offset(pts, delta, t0, t1, ramp_s, vol_like=vl, fader=vl and RE.is_fader(env), step=STEP_S)
    RE.write_envelope_points(env, new_pts, clamp=_reaper_range(env))
    RE.save(p, out)
    errs = RE.check(p.path, out)
    if errs:
        out.unlink(missing_ok=True)
        _fail("written project failed structure check: " + "; ".join(errs))
    print(f"wrote {out}")


LANE_LABELS = {"gain": "Volume", "trim": "Trim Volume"}


def _ardour_existing(t, control, label):
    """The lane's points as the model reads them, or None. A lane that holds points but is switched off is
    refused: writing it would throw those points away."""
    al, _ = AA._list_of(t.native, control)
    if al is not None and al.get("state", "Off") == "Off":
        ev = al.find("events")
        if ev is not None and (ev.text or "").strip():
            _fail(f"the {label} automation on {t.name} is switched off but holds points: switch it on, "
                  "or clear it, and try again.")
    low = label.lower()
    return next((v for k, v in t.envelopes.items() if k.lower() == low), None)


def _ardour_control(track, target):
    """Map a target label ('Volume', 'Trim Volume', '<Plugin>/<Param>') to (control, is_level, base_value, the
    lane's label in the model)."""
    low = str(target or "").strip().lower()
    rt = track.native
    if low in ("volume", "gain", "fader"):
        pr = next((x for x in rt.findall("Processor") if x.get("type") == "amp"), None)
        ctl = AR.controllable(pr, "gaincontrol") if pr is not None else None
        raw = AR.num(ctl.get("value"), None) if ctl is not None else None
        base = _db(raw) if isinstance(raw, (int, float)) and raw > 0 else None
        return "gain", True, base, LANE_LABELS["gain"]
    if low in ("trim volume", "trim"):
        pr = next((x for x in rt.findall("Processor") if x.get("type") == "trim"), None)
        ctl = AR.controllable(pr, "trimcontrol") if pr is not None else None
        raw = AR.num(ctl.get("value"), None) if ctl is not None else None
        base = _db(raw) if isinstance(raw, (int, float)) and raw > 0 else None
        return "trim", True, base, LANE_LABELS["trim"]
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
                return f"plugin:{pr.get('id')}:{idx}", False, AR.num(ctl.get("value"), 0.0), f"{pname}/{cname}"
    _fail(f"no automatable target {target!r} on {track.name}.")


STEP_S = 0.05     # a point every this many seconds through a ramp, so the S-curve is in the file


def _s_curve_offset(pts, delta, t0, t1, ramp_s, vol_like=True, fader=False, step=None):
    """Return new [(t, v)] with `delta` (dB if vol_like else raw) applied over [t0, t1] (open ends allowed), with
    cosine S-curve ramps of `ramp_s` outside each closed end. Every existing point is kept where it sits (two at one
    time, a step, stay two), moved by the curve there; points are added at the ramp edges and, with `step`, every
    `step` s through each ramp."""
    if t0 is None and t1 is None:
        if vol_like:
            scale = RE.lin(delta)
            return [(t, v * scale) for t, v in pts]
        return [(t, v + delta) for t, v in pts]

    from hypnomix.project.model import envelope_at
    def val(t):
        return float(envelope_at(pts, t, fader)) if pts else (1.0 if vol_like else 0.0)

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

    def moved(t, v):
        w = factor(t)
        return v * RE.lin(delta * w) if vol_like else v + delta * w

    extra = [x for x in (a0, t0, t1, b1) if x is not None]
    if step:
        for lo, hi in ((a0, t0), (t1, b1)):
            if lo is None or hi is None:
                continue
            n = int(math.ceil((hi - lo) / step - 1e-9))
            extra += [lo + (hi - lo) * k / n for k in range(1, n)]
    have = [t for t, _ in pts]
    extra = sorted({x for x in extra if x >= 0.0 and all(abs(x - h) > 1e-6 for h in have)})
    out = [(t, moved(t, v)) for t, v in pts] + [(t, moved(t, val(t))) for t in extra]
    return sorted(out, key=lambda q: q[0])


# ---------------------------------------------------------------- commands
def cmd_list(a):
    p = PJ.load(a.set)
    for t in p.tracks:
        if a.track and not (t.name or "").lower().startswith(a.track.lower()):
            continue
        for lab, pts in t.envelopes.items():
            if not pts:
                continue
            vl = _is_vol_like(lab)
            vals = [_db(v) if vl else v for _, v in pts]
            unit = " dB" if vl else ""
            print(f"{(t.name or '')[:28]:<29}{lab[:34]:<35}{len(pts):>4} pts  bars {_s_to_bar(p, pts[0][0]):6.1f}–"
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
        _reaper_edit(p, t, a, out, a.db, t0, t1, RULES.RAMP_S)
        return

    if p.daw == "ardour":
        control, level, base, label = _ardour_control(t, a.target)
        _check_bus(p, t, RULES.kind(control))
        if level:
            _check_level_delta(a.db, is_trim=(control == "trim"))
        existing = _ardour_existing(t, control, label)
        if existing:
            pts_db = [(tm, _db(v) if level else v) for tm, v in existing]
        elif t0 is None and t1 is None:
            _fail(f"{t.name} has no {label} automation to shift: give --from and --to for a range, or use dip.")
        elif base is not None:
            pts_db = [(0.0, base), (max(10.0, (t1 or t0 or 0.0) + RULES.RAMP_S + 1.0), base)]
        else:
            _fail(RULES.sentence([RULES.unknown(RULES.kind(control))]))
        if t0 is None and t1 is None:
            # shift the whole curve: start and end on the existing line with S-curves, keep the points between
            span_t0 = pts_db[0][0]
            span_t1 = pts_db[-1][0]
            ramp = min(RULES.RAMP_S, max(0.0, (span_t1 - span_t0) / 3.0))
            if level and len(pts_db) >= 2 and ramp >= RULES.shortest(a.db) + 0.02 and span_t1 - span_t0 > 2 * ramp:
                inner = [(tm, v + a.db) for tm, v in pts_db if span_t0 + ramp < tm < span_t1 - ramp]
                new_pts = ([(span_t0, pts_db[0][1]), (span_t0 + ramp, _interp(pts_db, span_t0 + ramp) + a.db)] + inner +
                           [(span_t1 - ramp, _interp(pts_db, span_t1 - ramp) + a.db), (span_t1, pts_db[-1][1])])
            else:
                new_pts = [(tm, v + a.db) for tm, v in pts_db]
        else:
            new_pts = _s_curve_offset(pts_db, a.db, t0, t1, RULES.RAMP_S, vol_like=False)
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
        _reaper_edit(p, t, a, out, a.db, t0, t1, ramp_s)
        return

    if p.daw == "ardour":
        control, level, base, label = _ardour_control(t, a.target)
        _check_bus(p, t, RULES.kind(control))
        if level:
            _check_level_delta(a.db, is_trim=(control == "trim"))
        if base is None:
            _fail(RULES.sentence([RULES.unknown(RULES.kind(control))]))
        existing = _ardour_existing(t, control, label)
        if existing:
            pts_db = [(tm, _db(v) if level else v) for tm, v in existing]
            base_at = lambda x: _interp(pts_db, x)
        else:
            base_at = lambda x: base
        a0 = max(0.0, t0 - ramp_s)
        b1 = t1 + ramp_s
        if t0 - a0 < RULES.shortest(a.db) + 0.02:
            _fail(RULES.sentence([f"BAR1 ({t0:.2f} s) is too close to the start for a smooth {a.db:+.1f} dB dip"]))
        if existing:
            pts = _s_curve_offset(pts_db, a.db, t0, t1, ramp_s, vol_like=False)
        else:
            pts = [(a0, base), (t0, base + a.db), (t1, base + a.db), (b1, base)]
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
    # "nan" and "inf" parse as numbers, pass every "is it within the limit" comparison, and would then be written
    # into the project as a level or a time: refused here, before the project is read
    for attr, word in (("db", "the dB value"), ("frm", "--from"), ("to", "--to"), ("bar1", "BAR1"), ("bar2", "BAR2"),
                       ("ramp", "--ramp")):
        val = getattr(a, attr, None)
        if isinstance(val, float) and not math.isfinite(val):
            _fail(f"{word} must be a number; nothing was written.")
    {"list": cmd_list, "show": cmd_show, "offset": cmd_offset, "dip": cmd_dip}[a.cmd](a)
