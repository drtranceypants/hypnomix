"""Write a comp track from ranked takes into a NEW Live set (.als).

Clip edits only: every clip on the new comp track is cut from the person's own take clip, pointing at the
original audio file with updated offsets and short crossfades (never rendered copies). The take tracks are
named on the command line; in the new set they stay as they were but switched off, so only the comp plays. The
original set is only read.
"""
import copy
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from scipy.signal import sosfiltfilt

from hypnomix.core import dsp
from hypnomix.session import automation as aa
from hypnomix.session import beats as B
from hypnomix.session.check import is_pointee
from hypnomix.session import edges as E
from hypnomix.session import liveversion as LV
from hypnomix.session import smooth as sm
from hypnomix.studio import takes as T

DEFAULT_XFADE_MS = 10.0


def _die(msg):
    print(msg, file=sys.stderr)
    sys.exit(2)


def _resample_mono(y, sr, target_sr):
    mono = y.mean(axis=1) if y.ndim == 2 else y
    if sr == target_sr or len(mono) == 0:
        return mono.astype(np.float32, copy=False)
    import librosa
    return librosa.resample(mono.astype(np.float32), orig_sr=sr, target_sr=target_sr)


def _consonant_runs(mono_22k):
    """Consonant bursts (s, sh, t) as [(start_s, end_s)] using edges.py's 3.5-10 kHz band detector."""
    if len(mono_22k) < int(0.05 * E.SR):
        return []
    hf = E.env_db(sosfiltfilt(E.HF, mono_22k), int(0.01 * E.SR))[::E.HOP]
    bb = E.env_db(mono_22k, int(0.01 * E.SR))[::E.HOP]
    hf_peak = float(np.percentile(hf, 99.5))
    if hf_peak < -60.0:
        return []
    sib = (hf > hf_peak - 25.0) & (hf - bb > -8.0)
    runs, i = [], 0
    while i < len(sib):
        if sib[i]:
            j = i
            while j < len(sib) and sib[j]:
                j += 1
            if 6 <= j - i <= 60:                       # 30-300 ms, same bounds as edges.consonant_hits
                runs.append((i * E.HOP / E.SR, j * E.HOP / E.SR))
            i = j
        else:
            i += 1
    return runs


def adjust_switch(t_bar, y_out, y_in, sr, xfade_s=0.010, lo_s=0.0, hi_s=None):
    """Choose the switch time (seconds from comp start) near `t_bar`.

    Stays on the bar line unless:
      1. a phrase crosses `t_bar` (energy within 20 dB of peak right across the bar line), in which case it
         looks within ±0.5 s for a quiet dip between words; or
      2. the switch or its crossfade lands on a word's first consonant (detected with edges.py's 3.5-10 kHz
         check), in which case it moves just before the consonant so the crossfade finishes before it hits.

    Returns (t_switch, reason) where reason is '', 'phrase', or 'consonant'.
    """
    m_out = _resample_mono(y_out, sr, E.SR)
    m_in = _resample_mono(y_in, sr, E.SR)
    dur_s = min(len(m_out), len(m_in)) / E.SR
    if hi_s is None:
        hi_s = dur_s
    lo_s = max(0.0, lo_s)
    hi_s = min(dur_s, hi_s)
    t_sw = float(np.clip(t_bar, lo_s, hi_s))
    reason = ""

    # 1. Check whether a phrase crosses the bar line
    bb_out = E.env_db(m_out, int(0.02 * E.SR))[::E.HOP]
    bb_in = E.env_db(m_in, int(0.02 * E.SR))[::E.HOP]
    if len(bb_out) and len(bb_in):
        n_fr = min(len(bb_out), len(bb_in))
        comb = np.maximum(bb_out[:n_fr], bb_in[:n_fr])
        peak = float(np.percentile(comb, 99.0))
        idx = int(np.clip(round(t_sw * E.SR / E.HOP), 0, n_fr - 1))
        w = max(1, int(0.03 * E.SR / E.HOP))
        local = float(np.min(comb[max(0, idx - w): min(n_fr, idx + w + 1)]))
        if peak > -50.0 and local > peak - 20.0:
            i0 = int(np.clip(round(max(lo_s, t_bar - 0.5) * E.SR / E.HOP), 0, n_fr - 1))
            i1 = int(np.clip(round(min(hi_s, t_bar + 0.5) * E.SR / E.HOP), i0 + 1, n_fr))
            best_i = i0 + int(np.argmin(comb[i0:i1]))
            if comb[best_i] <= local - 6.0:
                t_sw = best_i * E.HOP / E.SR
                reason = "phrase"

    # 2. Keep the switch and crossfade off a word's first consonant (edges.py's check)
    margin = xfade_s + 0.005
    for c0, c1 in _consonant_runs(m_in) + _consonant_runs(m_out):
        if c0 - xfade_s <= t_sw <= c1 + xfade_s:
            cand = c0 - margin
            if cand >= lo_s:
                t_sw = cand
                reason = "consonant"
                break
            cand_after = c1 + margin
            if cand_after <= hi_s:
                t_sw = cand_after
                reason = "consonant"
                break

    return float(np.clip(t_sw, lo_s, hi_s)), reason


def set_beats_per_bar(root):
    """Quarter-note beats per bar from the set's time signature (6/8 -> 3, 3/4 -> 3, 4/4 -> 4)."""
    main = root.find(".//MainTrack")
    if main is None:
        main = root.find(".//MasterTrack")
    ts = main.find("./DeviceChain/Mixer/TimeSignature/Manual") if main is not None else None
    if ts is not None and (ts.get("Value") or "").isdigit():
        v = int(ts.get("Value"))
        return (v % 99 + 1) * 4.0 / 2 ** (v // 99)
    return float(aa.BPB)


def _collect_als_takes(root, als_dir, tempo, names=()):
    """Find audio tracks in a Live set that hold take clips."""
    tracks = [t for t in root.find(".//Tracks") if t.tag == "AudioTrack"]
    out = []
    for t in tracks:
        name = t.find("./Name/EffectiveName").get("Value")
        if names and not any(n.lower() == name.lower() for n in names):
            continue
        clips = [sm.clip_info(c, als_dir, tempo) for c in B.clips_of(t)]
        clips = [ci for ci in clips if not ci["disabled"] and ci["path"].exists()]
        if not clips:
            continue
        for ci in clips:                             # a looped clip that wraps can't be cut as one region
            k = 1.0 if ci["warped"] else 60.0 / tempo
            if ci["loop_on"] and (ci["end"] - ci["start"]) * k > ci["le"] - (ci["ls"] + ci["rel"]) + 1e-6:
                _die(f"clip {ci['name']!r} on {name!r} is looped past its loop end: turn its loop off in Live "
                     f"(or consolidate it) and try again")
        clips.sort(key=lambda ci: ci["start"])
        out.append(dict(name=name, track=t, clips=clips))
    return out


def _render_take_audio(take, start_beat, end_beat, tempo, sr=None):
    """Load a take's audio over [start_beat, end_beat] from its own clip file(s), in memory only."""
    spb = 60.0 / tempo
    dur_s = (end_beat - start_beat) * spb
    buf = None
    last = None                                  # (file, rate asked for, audio, its rate)
    for ci in take["clips"]:
        if last is not None and last[:2] == (ci["path"], sr):
            y, s = last[2], last[3]              # clips cut from one recording: its file is read once, not once a clip
        else:
            y, s = dsp.load(ci["path"], sr)
        sr = sr or s
        last = (ci["path"], sr, y, s)
        if buf is None:
            buf = np.zeros((max(1, int(round(dur_s * sr))), y.shape[1]), dtype=np.float32)
        b0 = max(start_beat, ci["start"])
        b1 = min(end_beat, ci["end"])
        if b1 <= b0:
            continue
        f0, f1 = sm.file_seconds(ci, np.array([b0, b1]), tempo)
        s0 = max(0, int(round(f0 * sr)))
        s1 = min(len(y), int(round(f1 * sr)))
        d0 = max(0, int(round((b0 - start_beat) * spb * sr)))
        n = min(s1 - s0, len(buf) - d0)
        if n > 0:
            seg = y[s0: s0 + n] * float(ci["gain"] or 1.0)
            if seg.shape[1] == 1 and buf.shape[1] > 1:
                seg = np.repeat(seg, buf.shape[1], axis=1)
            buf[d0: d0 + n] = seg[:, : buf.shape[1]]
    if buf is None:
        sr = sr or 44100
        buf = np.zeros((max(1, int(round(dur_s * sr))), 2), dtype=np.float32)
    return buf, sr


def _parse_picks(picks, sections, take_names):
    """Parse --pick SECTION=TAKE overrides -> {section_idx: take_idx}."""
    overrides = {}
    for raw in picks:
        if "=" not in raw:
            _die(f"invalid --pick {raw!r}: use SECTION=TAKE (for example --pick 2=Take1)")
        sec_key, take_key = raw.split("=", 1)
        sec_key, take_key = sec_key.strip(), take_key.strip()
        # Match section by 1-based index or bar number ("bar5" / "5")
        sec_idx = None
        if sec_key.lower().startswith("bar"):
            try:
                bar_num = int(sec_key[3:].strip())
            except ValueError:
                _die(f"invalid section {sec_key!r} in --pick {raw!r}")
            for i, sec in enumerate(sections):
                if sec["bar_start"] == bar_num:
                    sec_idx = i
                    break
        elif sec_key.isdigit():
            n = int(sec_key)
            if 1 <= n <= len(sections):
                sec_idx = n - 1
        if sec_idx is None:
            _die(f"unknown section {sec_key!r} in --pick {raw!r} (this comp has {len(sections)} sections)")
        # Match take by exact name (case-insensitive) or 1-based take number
        take_idx = None
        for i, nm in enumerate(take_names):
            if nm.lower() == take_key.lower():
                take_idx = i
                break
        if take_idx is None and take_key.isdigit():
            n = int(take_key)
            if 1 <= n <= len(take_names):
                take_idx = n - 1
        if take_idx is None:
            _die(f"unknown take {take_key!r} in --pick {raw!r} (available: {', '.join(take_names)})")
        overrides[sec_idx] = take_idx
    return overrides


def _clips_for_span(take, b0, b1, tempo, fade_in_beats, fade_out_beats):
    """Clone the take's own AudioClip(s) covering [b0, b1] with updated offsets and fades (never a rendered copy).

    Each piece is cut only from inside one of the take's clips, so a comp clip never plays audio from before or
    after the person's own clip. The fade at a switch (b0 or b1) is the crossfade; every other edge is one of the
    take clip's own edges and keeps that clip's own fade."""
    spb = 60.0 / tempo
    out = []
    for ci in take["clips"]:
        p0, p1 = max(b0, ci["start"]), min(b1, ci["end"])
        if p1 - p0 <= 1e-6:
            continue
        c = copy.deepcopy(ci["el"])
        k = 1.0 if ci["warped"] else spb
        B.set_region(c, ci["ls"] + ci["rel"] + (p0 - ci["start"]) * k, ci["ls"] + ci["rel"] + (p1 - ci["start"]) * k,
                     loop=False)
        c.set("Time", repr(float(p0)))
        c.find("./CurrentStart").set("Value", repr(float(p0)))
        c.find("./CurrentEnd").set("Value", repr(float(p1)))
        fades = c.find("./Fades")
        if fades is None:
            fades = ET.SubElement(c, "Fades")
        span = p1 - p0
        if abs(p0 - b0) < 1e-6:
            B.set_val(fades, "./FadeInLength", float(min(fade_in_beats, span / 2)) if fade_in_beats else
                      float(min(ci["fade_in"], span / 2)))
            B.set_val(fades, "./IsDefaultFadeIn", "false")
        if abs(p1 - b1) < 1e-6:
            B.set_val(fades, "./FadeOutLength", float(min(fade_out_beats, span / 2)) if fade_out_beats else
                      float(min(ci["fade_out"], span / 2)))
            B.set_val(fades, "./IsDefaultFadeOut", "false")
        B.set_val(c, "./Disabled", "false")
        out.append(c)
    return out


def _clone_comp_track(root, template_track, name):
    """Clone a take track for the comp, with fresh ids and no clips, enabled so it is ready to hear."""
    tracks = root.find(".//Tracks")
    new = copy.deepcopy(template_track)
    new.set("Id", str(max(int(t.get("Id")) for t in tracks) + 1))
    npi = root.find(".//NextPointeeId")
    if npi is not None and (npi.get("Value") or "").isdigit():
        mx = max((int(e.get("Id")) for e in root.iter() if is_pointee(e.tag) and (e.get("Id") or "").isdigit()), default=-1)
        nxt = max(int(npi.get("Value")), mx + 1)
        remap = {}
        for e in new.iter():
            if is_pointee(e.tag) and (e.get("Id") or "").isdigit():
                remap[e.get("Id")] = str(nxt)
                e.set("Id", str(nxt))
                nxt += 1
        for e in new.iter("PointeeId"):
            if e.get("Value") in remap:
                e.set("Value", remap[e.get("Value")])
        npi.set("Value", str(nxt))
    ev = new.find("./DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events")
    if ev is None:
        ev = new.find("./DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events")
    if ev is not None:
        for c in list(ev):
            ev.remove(c)
    for v in new.findall("./DeviceChain/MainSequencer/ClipSlotList/ClipSlot/ClipSlot/Value"):
        for c in list(v):
            v.remove(c)
    for tag in ("EffectiveName", "UserName"):
        e = new.find(f"./Name/{tag}")
        if e is not None:
            e.set("Value", name)
    sp = new.find("./DeviceChain/Mixer/Speaker/Manual")
    if sp is not None:
        sp.set("Value", "true")
    tracks.insert(list(tracks).index(template_track) + 1, new)
    return new, ev


def build_plan(src, track_names=(), section_bars=4, beats_per_bar=None, do_pitch=True, picks=(), xfade_ms=DEFAULT_XFADE_MS):
    """Analyse takes in a Live set and build the comp plan (read-only)."""
    src = Path(src)
    if not src.exists():
        _die(f"project not found: {src}")
    if src.suffix.lower() != ".als":
        _die(f"--comp-into supports Live sets (.als); got {src.name}")

    tree = aa.load(src)
    root = tree.getroot()
    LV.warn_read(root)
    tempo = B.set_tempo(root)
    spb = 60.0 / tempo
    if not beats_per_bar:                            # bar lines follow the set's own time signature
        beats_per_bar = set_beats_per_bar(root)

    audio_names = [t.find("./Name/EffectiveName").get("Value") for t in root.find(".//Tracks") if t.tag == "AudioTrack"]
    if len(track_names) < 2:
        # Every other audio track (drums, bass, keys) would be ranked as a take too: the takes are always named.
        _die(f"name the take tracks to comp, for example hypnomix takes \"Take 1\" \"Take 2\" --comp-into SET.als "
             f"(audio tracks in {src.name}: {', '.join(audio_names) or 'none'})")
    missing = [n for n in track_names if not any(n.lower() == a.lower() for a in audio_names)]
    if missing:
        _die(f"no audio track named {missing[0]!r} in {src.name} (audio tracks: {', '.join(audio_names) or 'none'})")
    takes = _collect_als_takes(root, src.parent, tempo, names=track_names)
    if len(takes) < 2:
        _die(f"need at least two take tracks with audio clips in {src.name} (found {len(takes)})")

    start_beat = min(ci["start"] for tk in takes for ci in tk["clips"])
    end_beat = max(ci["end"] for tk in takes for ci in tk["clips"])
    if end_beat <= start_beat:
        _die("the take clips have zero length")

    sr = None
    audios = []
    for tk in takes:
        y, s = _render_take_audio(tk, start_beat, end_beat, tempo, sr)
        sr = sr or s
        audios.append(y)

    mets = [T.take_metrics(y, sr, tempo, start_beat, do_pitch) for y in audios]
    sec_beats = section_bars * beats_per_bar
    dur_s = (end_beat - start_beat) * spb

    # Sections sit on the song's bar grid (counted from bar 1), so every switch starts on a bar line even when
    # the takes start mid-bar; only the first and last sections are cut short by where the takes start and end.
    grid0 = np.floor(start_beat / sec_beats + 1e-9) * sec_beats
    bounds = [0.0] + [(b - start_beat) * spb for b in np.arange(grid0 + sec_beats, end_beat - 1e-6, sec_beats)]
    bounds = [x for x in bounds if x < dur_s - 1e-6] + [dur_s]
    sections = []
    for t0, t1 in zip(bounds[:-1], bounds[1:]):
        sc = [T.section_scores(m, t0, t1, sr) for m in mets]
        vals = np.array([s for s, _ in sc])
        best = int(np.argmin(vals))
        b0 = start_beat + t0 / spb
        b1 = start_beat + t1 / spb
        sections.append(dict(
            index=len(sections) + 1,
            t0=t0, t1=t1, b0=b0, b1=b1,
            bar_start=int(np.floor(b0 / beats_per_bar + 1e-6)) + 1,
            bar_end=int(np.ceil(b1 / beats_per_bar - 1e-6)),
            best=best, take=best, picked=False, scores=sc,
        ))

    take_names = [tk["name"] for tk in takes]
    overrides = _parse_picks(picks, sections, take_names)
    for sec_idx, tk_idx in overrides.items():
        sections[sec_idx]["take"] = tk_idx
        sections[sec_idx]["picked"] = True

    # Merge consecutive sections that use the same take
    merged = []
    for sec in sections:
        if merged and merged[-1]["take"] == sec["take"]:
            merged[-1]["t1"] = sec["t1"]
            merged[-1]["b1"] = sec["b1"]
            merged[-1]["bar_end"] = sec["bar_end"]
            merged[-1]["sections"].append(sec["index"])
        else:
            merged.append(dict(
                take=sec["take"], take_name=take_names[sec["take"]],
                t0=sec["t0"], t1=sec["t1"], b0=sec["b0"], b1=sec["b1"],
                bar_start=sec["bar_start"], bar_end=sec["bar_end"],
                sections=[sec["index"]], picked=sec["picked"],
                switch_reason="", switch_shift_ms=0.0,
            ))

    # Adjust each switch point between adjacent merged segments
    xfade_s = max(0.0, float(xfade_ms) / 1000.0)
    for i in range(len(merged) - 1):
        left, right = merged[i], merged[i + 1]
        t_bar = left["t1"]
        lo_s = left["t0"] + max(0.05, 2 * xfade_s)
        hi_s = right["t1"] - max(0.05, 2 * xfade_s)
        t_sw, reason = adjust_switch(t_bar, audios[left["take"]], audios[right["take"]], sr,
                                     xfade_s=xfade_s, lo_s=lo_s, hi_s=hi_s)
        b_sw = start_beat + t_sw / spb
        left["t1"] = t_sw
        left["b1"] = b_sw
        right["t0"] = t_sw
        right["b0"] = b_sw
        right["switch_reason"] = reason
        right["switch_shift_ms"] = (t_sw - t_bar) * 1000.0

    return dict(
        src=src, tree=tree, root=root, tempo=tempo, spb=spb, beats_per_bar=beats_per_bar,
        takes=takes, sections=sections, segments=merged, xfade_ms=float(xfade_ms),
    )


def format_plan(plan):
    """Plain-English summary of the comp plan."""
    lines = [
        f"# Comp plan: {plan['src'].name} ({plan['tempo']:g} BPM, {plan['xfade_ms']:g} ms crossfades)",
        "",
        "| section | bars | take | note |",
        "|---|---|---|---|",
    ]
    names = [tk["name"] for tk in plan["takes"]]
    for sec in plan["sections"]:
        note = "picked (--pick)" if sec["picked"] else f"best score ({sec['scores'][sec['take']][0]:.1f})"
        lines.append(f"| {sec['index']} | {sec['bar_start']}–{sec['bar_end']} | {names[sec['take']]} | {note} |")
    lines += ["", "## Comp clips", "", "| clip | bars | take | switch |", "|---|---|---|---|"]
    for i, seg in enumerate(plan["segments"], 1):
        if i == 1:
            sw = "start"
        elif seg["switch_reason"]:
            sw = f"shifted {seg['switch_shift_ms']:+.0f} ms ({seg['switch_reason']})"
        else:
            sw = "on bar line"
        lines.append(f"| {i} | {seg['bar_start']}–{seg['bar_end']} | {seg['take_name']} | {sw} |")
    return "\n".join(lines) + "\n"


def apply_plan(plan, out_path=None, comp_name="Comp"):
    """Write the comp track into a NEW Live set (.als), leaving the original untouched."""
    src = plan["src"]
    root = plan["root"]
    LV.guard_write(root)
    if out_path:
        out = Path(out_path)
        if not out.is_absolute() and len(out.parts) == 1:
            out = src.parent / out
    else:
        out, k = src.with_name(f"{src.stem} (comp).als"), 1
        while out.exists():                          # earlier comps are never replaced: number the new one
            k += 1
            out = src.with_name(f"{src.stem} (comp {k}).als")
    if out.exists():
        _die(f"{out.name} already exists: nothing is ever overwritten, give a new name with --out")
    if out.suffix.lower() != ".als" or out.resolve().parent != src.resolve().parent:
        _die(f"--out must be a new .als in the same folder as {src.name}, so the set still finds its audio files")

    template = plan["takes"][0]["track"]
    _, ev = _clone_comp_track(root, template, comp_name)
    xfade_beats = (plan["xfade_ms"] / 1000.0) / plan["spb"]
    segs = plan["segments"]
    n = 0
    for i, seg in enumerate(segs):
        fi = xfade_beats if i > 0 else 0.0
        fo = xfade_beats if i < len(segs) - 1 else 0.0
        for clip in _clips_for_span(plan["takes"][seg["take"]], seg["b0"], seg["b1"], plan["tempo"], fi, fo):
            clip.set("Id", str(n))
            ev.append(clip)
            n += 1

    for tk in plan["takes"]:                         # the comp is what plays; the takes stay, switched off
        sp = tk["track"].find("./DeviceChain/Mixer/Speaker/Manual")
        if sp is not None:
            sp.set("Value", "false")

    ok = B.finish(plan["tree"], src, out, added=[comp_name])
    if not ok:
        sys.exit(1)
    return out
