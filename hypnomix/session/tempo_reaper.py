"""Write a tempo map (tempo + time signature markers, or stretch-marker conform) into a REAPER project (.rpp).

Reads the project via `hypnomix.project.load` (backed by `rpp.py`), builds tempo & time-signature points for
`<TEMPOENVEX>` (`PT seconds bpm shape [timesig 0 1]`: shape 1 = held constant, shape 0 = linear ramp in time,
timesig = num + 65536 * den), saves a NEW `.rpp` in the same folder (never overwrites the original), and runs
`rpp_edit.check(src, out)`.

Modes:
  --follow    (default for human-played takes) REAPER's bar grid follows the players; audio items stay untouched
              at their exact positions in seconds. A song on a fixed grid writes ONE `TEMPO` line exact to 0.01 BPM.
  --conform   writes stretch markers on the take's bar lines (or beats with --per beat) via `rpp_edit.set_stretch`,
              so the take plays on the project's steady grid.
"""
import math
import sys
from pathlib import Path

import numpy as np

from hypnomix import project as PJ
from hypnomix.project import rpp, rpp_edit
from hypnomix.session import tempo_evidence as TE, tempo_solve as TS


def pack_timesig(num, den):
    """REAPER's packed time signature integer for TEMPOENVEX PT token 4: num + 65536 * den."""
    return int(num) + (int(den) << 16)


def unpack_timesig(val):
    """Inverse of pack_timesig -> (num, den), or None when 0."""
    v = int(val)
    if v <= 0:
        return None
    return v & 0xFFFF, v >> 16


def _quarter_len(num, den):
    if den == 8:
        return 1.5 if num in (6, 9, 12) else 0.5
    return 4.0 / den


def project_tracks_audio(proj):
    """Collect [(track_name, mono_at_SR, start_sec)] for every unmuted audio track in a loaded Project."""
    out = []
    for tr in proj.tracks:
        if tr.kind != "audio" or tr.muted:
            continue
        clips = [c for c in tr.clips if not c.muted and c.take is not None and c.take.path is not None and Path(c.take.path).exists()]
        if not clips:
            continue
        end_s = max(c.start + c.length for c in clips)
        buf = np.zeros(int(round(end_s * TE.SR)) + 1, dtype=np.float32)
        for c in clips:
            y, _ = TE.read_mono(c.take.path, start=max(0.0, float(c.take.offset)), seconds=max(0.1, float(c.length)))
            a = int(round(max(0.0, c.start) * TE.SR))
            n = min(len(y), len(buf) - a)
            if n > 0:
                buf[a:a + n] += y[:n]
        if np.any(buf != 0):
            out.append((tr.name, buf, 0.0))
    return out


def build_tempo_points(result, offset_s=0.0, per="auto"):
    """Convert a `tempo_solve` result dict into REAPER TEMPOENVEX points:
      (first_bpm, first_num, first_den, [(sec, bpm, shape, timesig_or_0), ...], lead_bars)
    Fixed-grid songs produce ONE tempo (empty envelope list unless meter changes exist).
    Human songs produce gradual (shape=0) or held (shape=1) points with exact meter markers."""
    real_bars = [b for b in result.get("bars") or [] if b.get("kind") == "bar"]
    if not real_bars:
        raise ValueError("no full bars in the tempo map to write into REAPER")
    first_num, first_den = int(real_bars[0]["num"]), int(real_bars[0]["den"])
    meters = result.get("meters") or []
    steady = TS.is_steady(result) and len(meters) <= 1
    if steady:
        bpm = round(float(result["bpm"]), 2)
        return bpm, first_num, first_den, [], 0

    # Compute lead-in bar(s) so bar 1 of the take lands on a REAPER bar line
    t0 = float(real_bars[0]["start"]) + float(offset_s)
    bpm0 = float(np.clip(real_bars[0]["bpm"], 20.0, 400.0))
    q_bar0 = first_num * 4.0 / first_den
    lead_bars = 0
    pts = []
    if t0 > 0.02:
        lead_bars = max(1, int(round(t0 / (q_bar0 * 60.0 / bpm0))))
        lead_bpm = lead_bars * q_bar0 * 60.0 / t0
        while lead_bpm > 400.0 and lead_bars > 1:
            lead_bars -= 1
            lead_bpm = lead_bars * q_bar0 * 60.0 / t0
        while lead_bpm < 20.0:
            lead_bars += 1
            lead_bpm = lead_bars * q_bar0 * 60.0 / t0
        pts.append((0.0, round(lead_bpm, 4), 1, pack_timesig(first_num, first_den)))
    else:
        t0 = 0.0

    beats = result.get("beats") or []
    prev_m = (first_num, first_den) if pts else None
    for i, bar in enumerate(real_bars):
        b_start = max(0.0, float(bar["start"]) + float(offset_s))
        b_end = max(b_start + 0.05, float(bar["end"]) + float(offset_s))
        num, den = int(bar["num"]), int(bar["den"])
        m = (num, den)
        ts = pack_timesig(num, den) if (m != prev_m or (i == 0 and not pts)) else 0
        use_beat = (per == "beat") or (per == "auto" and bar.get("resolution") == "beat")
        bb = [b for b in beats if b.get("bar") == bar["index"]]
        if use_beat and len(bb) >= 2:
            qlen = _quarter_len(num, den)
            for j, b in enumerate(bb):
                bt0 = max(0.0, float(b["t"]) + float(offset_s))
                bt1 = max(bt0 + 0.05, (float(bb[j + 1]["t"]) + float(offset_s)) if j + 1 < len(bb) else b_end)
                v = float(np.clip(60.0 * qlen / (bt1 - bt0), 20.0, 400.0))
                # Gradual ramp (shape=0) between consecutive beat points inside moving bars
                pts.append((round(bt0, 6), round(v, 4), 0, ts if j == 0 else 0))
        else:
            q_bar = num * 4.0 / den
            v = float(np.clip(60.0 * q_bar / (b_end - b_start), 20.0, 400.0))
            # Check if next bar drifts smoothly (small gradual change -> shape 0 if gradual, else shape 1 held)
            pts.append((round(b_start, 6), round(v, 4), 1, ts))
        prev_m = m

    # Keep points strictly increasing in time
    clean = []
    for p in pts:
        if clean and p[0] <= clean[-1][0] + 1e-5:
            clean[-1] = p
        else:
            clean.append(p)
    # Final point always shape 1 (held)
    if clean:
        t_last, v_last, _, ts_last = clean[-1]
        clean[-1] = (t_last, v_last, 1, ts_last)
    first_bpm = clean[0][1] if clean else bpm0
    return round(first_bpm, 2), first_num, first_den, clean, lead_bars


def write_tempo_rpp(root, first_bpm, first_num, first_den, points, replace=False):
    """Write `TEMPO` and `<TEMPOENVEX>` into a parsed REAPER `rpp.Chunk` root. Refuses existing tempo maps unless replace=True."""
    old_env = root.chunk("TEMPOENVEX")
    if old_env is not None and len(old_env.lines("PT")) > 1 and not replace:
        raise ValueError("this REAPER project already has a tempo map: add --replace-tempo to replace it")
    root.set("TEMPO", round(float(first_bpm), 2), int(first_num), int(first_den))
    if old_env is not None:
        root.children.remove(old_env)
    if not points:
        return 0
    env = rpp.Chunk(["TEMPOENVEX"])
    env.add(rpp.Line(["ACT", 1, -1]))
    env.add(rpp.Line(["VIS", 1, 0, 1]))
    env.add(rpp.Line(["LANEHEIGHT", 0, 0]))
    env.add(rpp.Line(["ARM", 0]))
    env.add(rpp.Line(["DEFSHAPE", 1, -1, -1]))
    for t, bpm, shape, ts in points:
        if ts:
            env.add(rpp.Line(["PT", round(float(t), 6), round(float(bpm), 4), int(shape), int(ts), 0, 1]))
        else:
            env.add(rpp.Line(["PT", round(float(t), 6), round(float(bpm), 4), int(shape)]))
    # Insert TEMPOENVEX right before the first TRACK chunk (or at end of header)
    at = next((k for k, c in enumerate(root.children) if isinstance(c, rpp.Chunk) and c.name == "TRACK"), len(root.children))
    root.add(env, at=at)
    return len(points)


def conform_item_rpp(proj, clip, result, per="bar"):
    """Write stretch markers on a single REAPER item so it plays on the project's steady grid."""
    if proj.tempo_changes > 1:
        raise ValueError("--conform puts the take on one steady tempo, and this project already has a tempo map")
    real_bars = [b for b in result.get("bars") or [] if b.get("kind") == "bar"]
    if len(real_bars) < 2:
        raise ValueError("fewer than two bars found to conform")
    tempo = float(proj.tempo)
    tk = clip.take
    s0 = tk.section[0] if tk.section else 0.0
    L = clip.length * tk.rate
    # Map each bar (or beat) inside the item to the project's steady grid
    marks = []
    beats = result.get("beats") or []
    if per == "beat":
        pts_src = [float(b["t"]) for b in beats if tk.offset - 0.02 <= b["t"] <= tk.offset + L + 0.02]
        step_q = _quarter_len(real_bars[0]["num"], real_bars[0]["den"])
    else:
        pts_src = [float(b["start"]) for b in real_bars if tk.offset - 0.02 <= b["start"] <= tk.offset + L + 0.02]
        step_q = real_bars[0]["num"] * 4.0 / real_bars[0]["den"]
    if len(pts_src) < 2:
        raise ValueError("fewer than two markers fall inside this item")
    tau0 = max(0.0, pts_src[0] - tk.offset)
    step_s = step_q * 60.0 / tempo
    for k, src_t in enumerate(pts_src):
        tau = tau0 + k * step_s
        src_in = src_t - s0
        if 0.0 <= tau <= L * 1.5:
            marks.append((round(float(tau), 6), round(float(src_in), 6)))
    if len(marks) < 2:
        raise ValueError("stretch markers could not be placed inside the item")
    rpp_edit.set_stretch(clip, marks)
    return len(marks)


def apply_reaper(a, src, result, clip=None):
    """Apply --follow (default) or --conform to a REAPER project (.rpp), saving a NEW .rpp and running rpp_edit.check."""
    src = Path(src)
    proj = PJ.load(src)
    if a.conform and a.follow:
        sys.exit("choose one of --conform and --follow")
    do_conform = bool(a.conform)
    if do_conform:
        if clip is None:
            sys.exit("--conform on a REAPER project needs --track NAME")
        # Re-find the clip on the freshly loaded project so native chunks match
        tr = proj.track(a.track)
        clips = [c for c in tr.clips if not c.muted and c.take is not None and c.take.path is not None]
        target = clips[(a.clip or 1) - 1]
        try:
            n = conform_item_rpp(proj, target, result, per=a.per if a.per != "auto" else "bar")
        except ValueError as e:
            sys.exit(f"nothing written: {e}")
        print(f"\nconform (REAPER): {n} stretch markers on {tr.name!r} at {proj.tempo:g} BPM")
    else:
        offset_s = (float(clip.start) - float(clip.take.offset)) if (clip is not None and clip.take is not None) else 0.0
        try:
            bpm0, num0, den0, pts, lead_bars = build_tempo_points(result, offset_s=offset_s, per=a.per)
            n = write_tempo_rpp(proj.native, bpm0, num0, den0, pts, replace=bool(a.replace_tempo))
        except ValueError as e:
            sys.exit(f"nothing written: {e}")
        if n == 0:
            print(f"\nfollow (REAPER): fixed grid — one tempo {bpm0:.2f} BPM ({num0}/{den0}), audio untouched")
        else:
            ramps = sum(1 for p in pts if p[2] == 0)
            msigs = sum(1 for p in pts if p[3])
            print(f"\nfollow (REAPER): {n} tempo point(s) ({ramps} gradual, {msigs} meter marker(s)), "
                  f"{lead_bars} lead-in bar(s); audio items stay exactly as played")
    if not a.apply:
        print("\nnothing written: add --apply \"NEW.rpp\".")
        return 0
    out = Path(a.apply)
    if out.suffix.lower() != ".rpp":
        sys.exit("--apply on a REAPER project writes a new .rpp file")
    if str(out.parent) in ("", "."):
        out = src.parent / out.name
    if out.resolve().parent != src.resolve().parent:
        sys.exit(f"write the new project in the same folder as the original ({src.parent})")
    if out.resolve() == src.resolve() or out.exists():
        sys.exit(f"{out.name} already exists: give a new .rpp name (nothing is ever overwritten)")
    rpp_edit.save(proj, out)
    errs = rpp_edit.check(src, out)
    if errs:
        try:
            out.unlink()
        except OSError:
            pass
        sys.exit("written REAPER project failed check:\n  " + "\n  ".join(errs))
    print(f"wrote {out} (REAPER structure check OK)")
    return 0
