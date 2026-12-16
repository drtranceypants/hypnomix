"""Read a REAPER project (.rpp) into the import model (hypnomix.project.importer), through HypnoMix's own REAPER
reader (hypnomix.project.reaper).

Carried: tracks (name, order, colour, fader, pan, mute, solo), folders as buses their tracks feed (items on a folder
track go on a track of their own feeding it), sends and receives (AUXRECV; a receiving track with no items of its own
becomes a bus), audio items (position, length, start in the file, item and take volume, fades as straight fades, mute,
the active take), MIDI items (notes and velocity in beats through the tempo map), mixer automation (volume, pan, mute
and send volume; square and curved shapes written as close linear runs), the master fader, the tempo, the tempo map
(square points as steps; a ramp, taken as straight in time, as small steps of RAMP_STEP seconds or less, so the beats
agree with the audio), the time signature, markers and regions. Listed in the report: plug-ins (the master's too) and
their parameter envelopes (PARMENV), MIDI CC and pitch-bend events, muted sends, the other takes, items played at
another rate, looped items longer than their source, stretch markers, curved fades, curved/square automation shapes,
time signature changes.
"""
import math
from pathlib import Path

import soundfile as sf

from hypnomix.project import als2ardour as A, reaper, rpp

RAMP_STEP = 0.25                  # seconds: a tempo ramp is written as constant steps this long or shorter


def num(x, d=0.0):
    """A number from project text; `d` for none, and for NaN or infinity (int() raises on those, and a position or
    level that is not finite has no place on a timeline)."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return d
    return v if math.isfinite(v) else d


def _tempo(v, d=120.0):
    """A tempo in BPM, or `d` when it is not a usable one (zero, negative, NaN, infinite or past 999: a zero tempo
    would divide by zero in the tempo map)."""
    return v if isinstance(v, (int, float)) and math.isfinite(v) and 1.0 <= v <= 999.0 else d


def markers(root):
    """MARKER lines -> [dict(name, time, end)]: `MARKER idx pos name flags ...`; a region (flags & 1) is two lines
    with one index, its start and its end."""
    out, open_regions = [], {}
    for ln in root.lines("MARKER"):
        tk = ln.tokens
        if len(tk) < 3:
            continue
        idx, pos = tk[1], num(tk[2])
        name = tk[3] if len(tk) > 3 else ""
        flags = int(num(tk[4])) if len(tk) > 4 else 0
        if flags & 1:
            if idx in open_regions:
                m = open_regions.pop(idx)
                m["end"] = pos
                continue
            m = dict(name=name or f"Region {idx}", time=pos, end=None)
            open_regions[idx] = m
            out.append(m)
        else:
            out.append(dict(name=name or f"Marker {idx}", time=pos, end=None))
    return out


def tempo_map(root, bpm):
    """TEMPOENVEX points (`PT seconds bpm shape [time signature] ...`) -> (tempo points over beats, time signature
    changes, ramps). Shape 1 (square) holds to the next point. Any other shape is taken as a straight line in time
    and written as constant steps of RAMP_STEP seconds or less (each at the tempo in its middle), so the session's
    map, which is made of those steps, puts every beat where the ramp puts it."""
    from hypnomix.project.importer import MAX_TEMPO_POINTS
    ch = root.chunk("TEMPOENVEX")
    pts = []
    for ln in (ch.lines("PT") if ch is not None else []):
        tk = ln.tokens
        if len(tk) >= 3:
            pts.append((num(tk[1]), _tempo(num(tk[2], bpm), bpm), int(num(tk[3])) if len(tk) > 3 else 0,
                        len(tk) > 4 and num(tk[4]) > 0))
    pts.sort(key=lambda x: x[0])
    if not pts:
        return [(0.0, bpm)], 0, 0
    out, beat, ramps = [(0.0, pts[0][1] if pts[0][0] <= 0 else bpm)], 0.0, 0
    if pts[0][0] > 0:                                # the project tempo up to the first point
        beat = pts[0][0] * bpm / 60.0
        out += [(beat, bpm), (beat, pts[0][1])]
    for (s0, v0, shape, _), (s1, v1, _, _) in zip(pts, pts[1:]):
        if s1 <= s0:
            out.append((beat, v1))
            continue
        if shape == 1 or abs(v1 - v0) < 1e-9:       # held: one step at the next point
            beat += (s1 - s0) * v0 / 60.0
            out += [(beat, v0), (beat, v1)]
            continue
        ramps += 1
        room = max(1, (MAX_TEMPO_POINTS - len(out)) // 2 - 2)  # never more points than the session keeps: past
        k = max(1, min(math.ceil((s1 - s0) / RAMP_STEP), room))  # that, a ramp gets wider steps
        dt = (s1 - s0) / k
        for i in range(k):
            v = v0 + (v1 - v0) * (i + 0.5) / k       # the tempo in the middle of this step
            out.append((beat, v))                    # a step to v here (two points at one beat) ...
            beat += dt * v / 60.0
            out.append((beat, v))                    # ... held to the end of the step
        out.append((beat, v1))
    return out, sum(1 for p in pts[1:] if p[3]), ramps


def source_seconds(path):
    try:
        return float(sf.info(str(path)).duration)
    except Exception:
        return None


def _secs_to_beats(tempo, t):
    """Convert seconds `t` to beats through an A.Tempo map."""
    if not (isinstance(t, (int, float)) and math.isfinite(t)) or t <= 0:
        return 0.0                                   # NaN or infinity would never end the search below
    lo, hi = 0.0, max(1.0, t * 8.0)
    for _ in range(64):
        if tempo.seconds(hi) >= t:
            break
        hi *= 2.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        lo, hi = (mid, hi) if tempo.seconds(mid) < t else (lo, mid)
    return (lo + hi) / 2.0


def _peakcol_rgba(tr_chunk):
    """REAPER PEAKCOL (0x01BBGGRR, 16576 = default/none) -> 0xRRGGBBAA or None."""
    from hypnomix.project import importer
    ln = tr_chunk.line("PEAKCOL")
    if ln is None or len(ln.tokens) < 2:
        return None
    val = int(num(ln.tokens[1]))
    if val <= 0 or val == 16576:
        return None
    return importer.rgba(val & 0xFF, (val >> 8) & 0xFF, (val >> 16) & 0xFF, 255)


def _parse_midi_source(src_chunk, length_beats, start_beats=0.0):
    """Parse a REAPER <SOURCE MIDI> chunk -> (notes, cc_count, pb_count, source_beats).
    Notes are [(beat_in_region, length_in_beats, key, velocity)]; `start_beats` is the take's start offset in the
    source (SOFFS), so a trimmed item keeps only the notes it shows. REAPER ends every source with an all-notes-off
    (CC 123) at its length: that marks the source's length and is not counted as a controller."""
    if src_chunk is None:
        return [], 0, 0, None
    hd = src_chunk.line("HASDATA")
    tpq = int(num(hd.tokens[2], 960)) if hd is not None and len(hd.tokens) > 2 else 960
    if tpq <= 0:
        tpq = 960
    tick = 0
    active = {}
    notes = []
    cc_count = 0
    pb_count = 0
    end_tick = None
    for ch in src_chunk.children:
        if not isinstance(ch, rpp.Line) or ch.key not in ("E", "e") or len(ch.tokens) < 4:
            continue
        tick += int(num(ch.tokens[1]))
        try:
            status = int(ch.tokens[2], 16)
            d1 = int(ch.tokens[3], 16)
            d2 = int(ch.tokens[4], 16) if len(ch.tokens) > 4 else 0
        except ValueError:
            continue
        msg = status & 0xF0
        chan = status & 0x0F
        if msg == 0x90 and d2 > 0:
            active.setdefault((chan, d1), []).append((tick, d2))
        elif msg == 0x80 or (msg == 0x90 and d2 == 0):
            stack = active.get((chan, d1))
            if stack:
                t0, vel = stack.pop(0)
                b0 = t0 / tpq - start_beats
                dur = max(1e-4, (tick - t0) / tpq)
                if b0 < 0.0 and b0 + dur > 1e-6:           # a note that starts before a trimmed item's start
                    b0, dur = 0.0, b0 + dur
                if 0.0 <= b0 < length_beats:
                    notes.append((b0, min(dur, length_beats - b0), d1 & 0x7F, max(1, min(127, vel))))
        elif msg == 0xB0 and d1 == 0x7B:                   # all notes off: REAPER's end-of-source marker
            end_tick = tick
        elif msg == 0xB0:
            cc_count += 1
        elif msg == 0xE0:
            pb_count += 1
    for (_, key), stack in active.items():
        for t0, vel in stack:
            b0 = max(0.0, t0 / tpq - start_beats)
            if 0.0 <= b0 < length_beats:
                notes.append((b0, max(1e-4, length_beats - b0), key & 0x7F, max(1, min(127, vel))))
    notes.sort(key=lambda x: (x[0], x[2]))
    return notes, cc_count, pb_count, (end_tick / tpq if end_tick else None)


def _shape_curve(shape, u):
    """Approximate REAPER envelope curve shape (2..5) for u in [0, 1]."""
    if shape == 2:                    # slow start/end (smoothstep)
        return u * u * (3.0 - 2.0 * u)
    if shape == 3:                    # fast start
        return 1.0 - (1.0 - u) ** 2
    if shape == 4:                    # fast end
        return u * u
    return u * u * (3.0 - 2.0 * u)   # bezier (5) or other -> smoothstep


def _parse_envelope(ch, kind):
    """Parse a REAPER envelope chunk -> (points, shaped_count).
    `kind`: 'volume' | 'pan' | 'mute' | 'send'."""
    act = ch.line("ACT")
    if act is not None and len(act.tokens) > 1 and act.tokens[1] == "0":
        return [], 0
    raw = []
    for ln in ch.lines("PT"):
        tk = ln.tokens
        if len(tk) >= 3:
            t = num(tk[1])
            v = num(tk[2])
            shape = int(num(tk[3])) if len(tk) > 3 else 0
            raw.append((t, v, shape))
    if not raw:
        return [], 0
    raw.sort(key=lambda x: x[0])

    def conv(v):
        if kind == "mute":
            return v < 0.5
        if kind == "pan":
            return max(-1.0, min(1.0, v))
        return max(0.0, min(2.0, v))

    if kind == "mute":
        return [(t, conv(v)) for t, v, _ in raw], 0

    out = [(raw[0][0], conv(raw[0][1]))]
    shaped = 0
    for (t0, v0, s0), (t1, v1, _) in zip(raw, raw[1:]):
        c0, c1 = conv(v0), conv(v1)
        if t1 <= t0:
            out.append((t1, c1))
            continue
        if s0 == 0:
            out.append((t1, c1))
        elif s0 == 1:                 # square / step -> hold then step
            shaped += 1
            if t1 - t0 > 2e-4:
                out.append((t1 - 1e-4, c0))
            out.append((t1, c1))
        else:                         # curved / bezier -> close linear run
            shaped += 1
            steps = 8
            for i in range(1, steps):
                u = i / steps
                out.append((t0 + (t1 - t0) * u, c0 + (c1 - c0) * _shape_curve(s0, u)))
            out.append((t1, c1))
    return out, shaped


def _track_automation(tr_chunk):
    """Read VOLENV2/VOLENV, PANENV2/PANENV, MUTEENV from a REAPER <TRACK> chunk -> (automation_dict, shaped_count, carried_labels)."""
    auto = {}
    shaped = 0
    carried = set()
    for key, tags in (("volume", ("VOLENV2", "VOLENV")), ("pan", ("PANENV2", "PANENV")), ("mute", ("MUTEENV",))):
        for tag in tags:
            ch = tr_chunk.chunk(tag)
            if ch is not None:
                pts, n = _parse_envelope(ch, key)
                if pts:
                    auto[key] = pts
                    shaped += n
                    carried.add(reaper.ENV_NAMES.get(tag, tag))
                    break
    return auto, shaped, carried


MAX_RPP_BYTES = 16 << 20         # a .rpp's text (a big real one is a few MB)
MAX_RPP_LINES = 2_000_000


def precheck(path):
    """Refuse, before parsing, a .rpp bigger than an import carries: its size, its lines, and its tracks and items
    counted from the text (parsing builds every one, at about 100x the text's size)."""
    from hypnomix.project import importer
    size = path.stat().st_size
    if size > MAX_RPP_BYTES:
        raise SystemExit(f"{path.name}: {size >> 20} MB of project text, more than the {MAX_RPP_BYTES >> 20} MB an "
                         f"import reads; nothing was written")
    raw = path.read_bytes()
    lines = raw.count(b"\n")
    tracks, items = raw.count(b"<TRACK"), raw.count(b"<ITEM")
    for what, have, cap in (("lines", lines, MAX_RPP_LINES), ("tracks", tracks, importer.MAX_TRACKS),
                            ("items", items, importer.MAX_REGIONS)):
        if have > cap:
            raise SystemExit(f"{path.name}: has {have} {what}, more than the {cap} an import carries; nothing was "
                             f"written")


def read(path):
    path = Path(path).expanduser().resolve()
    precheck(path)
    token = reaper.TOUCH_OUTSIDE.set(False)        # absolute paths elsewhere are not touched while reading
    try:
        p = reaper.read(path)
    finally:
        reaper.TOUCH_OUTSIDE.reset(token)
    root = p.native
    # the generic reader's warnings, but not its tempo-map note: the import carries the tempo map
    not_carried = [w for w in getattr(p, "warnings", []) if not w.startswith("the project has a tempo map")]
    from hypnomix.project.importer import Budget
    budget = Budget(path.name)
    bpm = _tempo(p.tempo, 120.0)                     # a 0 or NaN project tempo would divide by zero
    if bpm != p.tempo:
        not_carried.append(f"the project's tempo ({p.tempo!r}) is not a usable tempo: {bpm:g} BPM is used")
    pts, sig_changes, ramps = tempo_map(root, bpm)
    tempo = A.Tempo(bpm, pts)
    tracks, by, by_index = [], {}, {}
    curved, other_takes, cc_total, pb_total, shaped_env = 0, 0, 0, 0, 0
    for t in p.tracks:
        kind = {"folder": "bus", "midi": "midi"}.get(t.kind, "audio")
        auto, n_shaped, carried_envs = _track_automation(t.native)
        shaped_env += n_shaped
        tr = dict(name=t.name, kind=kind, volume=t.volume, pan=t.pan, muted=t.muted, solo=t.solo,
                  rgba=_peakcol_rgba(t.native), regions=[], midi=[], sends=[], notes=[],
                  plugins=[d.name for d in t.devices], key=f"r{t.index}")
        if auto:
            tr["automation"] = auto
        if t.polarity:
            tr["notes"].append("polarity flipped in the project (not carried)")
        for env in t.envelopes:
            if env in carried_envs or env == "Send volume":
                continue
            tr["notes"].append(f"{env} envelope (not carried)")
        if t.parent is not None and id(t.parent) in by:
            tr["output"] = by[id(t.parent)]["key"]
        by[id(t)] = tr
        by_index[t.index] = tr
        for c in t.clips:
            tk = c.take
            where = f"{t.name} / {c.name or 'item'}"
            if tk is None or c.kind == "empty":
                continue
            if c.kind == "midi":
                src_chunk = next((x for x in (tk.native or []) if isinstance(x, rpp.Chunk) and x.name == "SOURCE"), None)
                if src_chunk is not None and len(src_chunk.tokens) > 1 and src_chunk.tokens[1] == "SECTION":
                    src_chunk = src_chunk.chunk("SOURCE")
                pos_b = _secs_to_beats(tempo, c.start)
                len_b = max(0.0, _secs_to_beats(tempo, c.start + c.length) - pos_b)
                off_b = max(0.0, _secs_to_beats(tempo, c.start + tk.offset) - pos_b) if tk.offset > 0 else 0.0
                m_notes, n_cc, n_pb, src_b = _parse_midi_source(src_chunk, len_b, off_b)
                cc_total += n_cc
                pb_total += n_pb
                budget.add(regions=1, notes=len(m_notes))
                tr["midi"].append(dict(name=c.name or tk.name or "MIDI", position=pos_b, length=len_b,
                                       muted=c.muted, notes=m_notes))
                if c.loop and src_b and off_b + len_b > src_b + 1e-3:
                    tr["notes"].append(f"MIDI item {c.name or 'item'!r}: looped, longer than its notes: only its "
                                       f"first pass is placed")
                continue
            if len(c.takes) > 1:
                other_takes += len(c.takes) - 1
            if abs(tk.rate - 1.0) > 1e-6:
                not_carried.append(f"{where}: plays at x{tk.rate:.4f} in the project: placed at its own speed")
            warp = None
            sec_start = tk.section[0] if tk.section else 0.0
            rate = tk.rate if abs(tk.rate) > 1e-9 else 1.0
            if tk.stretch and len(tk.stretch) >= 2:
                warp = [(sec_start + src_s, c.start + take_t / rate) for take_t, src_s in tk.stretch]
                not_carried.append(f"{where}: stretch markers (plays unstretched; a warp map proposal is stored only if its segments are valid, a line below says when not)")
            elif c.stretch_markers or tk.stretch:
                not_carried.append(f"{where}: stretch markers (placed unstretched)")
            start = tk.offset
            if tk.section:
                start += tk.section[0]
            loop_note = None
            if c.loop and tk.path and reaper._under(tk.path, path.parent):    # never touch a path elsewhere
                dur = source_seconds(tk.path)
                if dur is not None and start + c.length > dur + 1e-3:
                    loop_note = f"item {c.name or 'item'!r}: looped, longer than its file: only its first pass is placed"
            for L, shape in ((c.fade_in, c.fade_in_shape), (c.fade_out, c.fade_out_shape)):
                curved += L > 0 and shape != 0
            reg = dict(name=c.name or tk.name or (Path(tk.path).stem if tk.path else "item"),
                       file=tk.path, position=c.start, start=max(0.0, start), length=c.length,
                       gain=abs(c.level), muted=c.muted, fade_in=c.fade_in, fade_out=c.fade_out,
                       envelope=c.envelope)
            if warp:
                reg["warp"] = warp
            if tk.extra_paths:
                reg["files"] = [tk.path] + list(tk.extra_paths)
            if loop_note:
                reg["notes"] = [loop_note]                    # said only if the region is placed
            budget.add(regions=1)
            if c.level < 0:
                not_carried.append(f"{where}: polarity flipped on the take (not carried)")
            tr["regions"].append(reg)
        tracks.append(tr)
        if kind == "bus" and tr["regions"]:          # items on a folder track: a track of their own, feeding it
            tracks.append(dict(name=f"{t.name} (items)", kind="audio", regions=tr["regions"], midi=[], notes=[
                f"the items of the folder track {t.name!r}, which is a bus here"], output=tr["key"]))
            tr["regions"] = []
    for t in p.tracks:
        rx_tr = by_index.get(t.index)
        if rx_tr is None:
            continue
        aux_recvs, aux_envs, last = [], {}, None          # a receive's envelopes follow its AUXRECV line
        for x in t.native.children:
            if isinstance(x, rpp.Line) and x.key == "AUXRECV":
                aux_recvs.append(x)
                last = len(aux_recvs) - 1
            elif isinstance(x, rpp.Chunk) and x.name.startswith("AUXVOLENV") and last is not None:
                aux_envs.setdefault(last, x)
        for idx, ln in enumerate(aux_recvs):
            tk = ln.tokens
            if len(tk) < 4:
                continue
            src_idx = int(num(tk[1], -1))
            mode = int(num(tk[2], 0))
            vol = num(tk[3], 1.0)
            muted = len(tk) > 5 and int(num(tk[5], 0)) != 0
            src_tr = by_index.get(src_idx)
            if src_tr is None or src_tr is rx_tr:
                continue
            if muted:
                src_tr["notes"].append(f"a muted send to {rx_tr['name']!r} (not carried)")
                continue
            if not rx_tr["regions"] and not rx_tr["midi"]:
                rx_tr["kind"] = "bus"
            send_dict = dict(bus=rx_tr["key"], gain=vol, pre=(mode in (1, 3)))
            if idx in aux_envs:
                s_pts, n_sh = _parse_envelope(aux_envs[idx], "send")
                if s_pts:
                    send_dict["automation"] = s_pts
                shaped_env += n_sh
            src_tr.setdefault("sends", []).append(send_dict)
    if other_takes:
        not_carried.append(f"{other_takes} other take(s) of items (only each item's active take is carried)")
    if curved:
        not_carried.append(f"{curved} fade(s) with a curved shape: written as straight fades of the same length")
    if cc_total or pb_total:
        parts = []
        if cc_total:
            parts.append(f"{cc_total} MIDI CC event(s)")
        if pb_total:
            parts.append(f"{pb_total} pitch-bend event(s)")
        not_carried.append(" and ".join(parts) + " (not carried)")
    if shaped_env:
        not_carried.append(f"{shaped_env} curved or square automation segment(s): written as close linear runs")
    if ramps:
        not_carried.append(f"{ramps} tempo ramp(s): taken as straight in time and written as steps of {RAMP_STEP:g} s or "
                           f"less (each at the tempo in its middle)")
    if sig_changes:
        not_carried.append(f"{sig_changes} time signature change(s) in the tempo map (the first one is used)")
    den = int(num(p.meter[1], 4))                    # the reader keeps the real meter (beats_per_bar is quarters)
    den = den if den in (1, 2, 4, 8, 16, 32, 64) else 4
    nume = int(num(p.meter[0], 4))
    nume = nume if 1 <= nume <= 99 else 4
    mv = root.line("MASTER_VOLUME")
    head = root.tokens[1:3] if len(root.tokens) > 2 else []
    saved = f" (saved by version {head[1]})" if len(head) > 1 and head[1] else ""
    master_fx = []
    mfx = root.chunk("MASTERFXLIST")
    for c in (mfx.chunks() if mfx is not None else []):
        if c.name in reaper.FX_TAGS:
            label = c.tokens[1] if len(c.tokens) > 1 else c.name
            master_fx.append(label.split(":", 1)[1].strip() if ":" in label else Path(label).stem)
    if master_fx:
        not_carried.append("the master's plug-ins: " + ", ".join(master_fx))
    rate = p.sample_rate if isinstance(p.sample_rate, (int, float)) and math.isfinite(p.sample_rate) else None
    model = dict(name=path.stem, source=path, daw=f".rpp project{saved}", rate=rate, bpm=bpm, tempo=[],
                 tempo_points=pts, num=nume, den=den, markers=markers(root), tracks=tracks,
                 not_carried=not_carried, warnings=[])
    if mv is not None and len(mv.tokens) > 1:
        model["master_volume"] = num(mv.tokens[1], 1.0)
        if len(mv.tokens) > 2 and abs(num(mv.tokens[2])) > 1e-6:
            not_carried.append("the master's pan (the master is centred)")
    not_carried.append("plug-ins and their settings (each track's are listed)")
    return model
