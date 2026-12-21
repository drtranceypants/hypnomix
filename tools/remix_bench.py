#!/usr/bin/env python3
"""Remix Mode benchmark: songs made in code with known answers, scored on the plan Remix Mode makes.

Every song is built here from a chord chart, a section map and a tempo, so the right answer is known exactly. Each
song goes through `daw_remix.build_remix` in three ways:

* ``midi``:  the song's chord and drum parts as MIDI notes (what Generate sends from MIDI tracks), and
* ``audio``: the same parts rendered to short WAV stems (harmonic, bass, drums) in a temp folder, which Remix Mode
  reads with its audio chord and beat reader (no AI stem separation anywhere), in the Generative AI sidebar's two
  steps (Analyze, then Build from the blueprint), and
* ``audio1``: the same stems in the Remix Mode panel's one step (the paths straight to Build, no chords sent).

Metrics (lower is better unless noted):

* ``chord_acc`` (higher is better): share of half bars where the chord Remix Mode read (root and triad) is the
  song's own chord.
* ``clash``: share of the remix layers' note-time (sub bass, wobble bass, pad) on a wrong note: neither a tone of
  the song's own chord under it nor that chord's 7th or 9th (the pad's intended colour tones).
* ``out_of_key``: share of that note-time on a pitch class in neither the chord under it nor the song's own scale
  there (a wrong note, not a colour tone such as a 9th).
* ``chord_lag``: for each of the song's chord changes where a layer is playing, the distance in beats to the
  nearest place that layer changes pitch (capped at 4 beats), averaged. Bass layers count root changes only, to the
  nearest note on the new root.
* ``section_err``: for each of the song's own section starts, the distance in bars to the nearest section start in
  the plan (capped at 8), averaged.
* ``drop_iou`` (higher is better): overlap of the plan's drop bars with the song's loud (full-drum) bars.
* ``outside_chord`` (reported, not a ratchet target): the strict share of note-time outside the chord's own three
  tones, 7ths and 9ths included. It rises and falls with how many colour notes the pad plays, not with wrong notes.

``plan_sha`` is a hash of the plan's notes and sections, so a change can show which songs' plans it left alone.

Usage:  python tools/remix_bench.py [--mode midi|audio|audio1|both|all] [--json OUT.json] [--song NAME]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PC = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7,
      "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
QUAL = {"": (0, 4, 7), "m": (0, 3, 7), "sus2": (0, 2, 7), "sus4": (0, 5, 7)}
LAYER_ROLES = ("sub_bass", "wobble_bass", "pad")
BASS_ROLES = ("sub_bass", "wobble_bass")
SCALE_IVS = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}


def chord(name: str) -> Tuple[int, Tuple[int, ...]]:
    """'Bb' -> (10, (10, 2, 5)); 'F#m' -> (6, (6, 9, 1))."""
    root = name[:2] if len(name) > 1 and name[1] in "#b" else name[:1]
    q = name[len(root):]
    r = PC[root]
    return r, tuple((r + i) % 12 for i in QUAL[q])


# A song: bpm, a chord chart as (chord, beats) repeated over the length, and sections as (role, bars, drum level).
# Drum level: 0 none, 1 light (kick on 1 and 3), 2 groove (+ snare 2 and 4 + hats), 3 full (four-on-floor + 8th
# hats + snares). The loud sections (level 3) are the "drops" a remix should find.
SONGS: List[Dict[str, Any]] = [
    {
        "name": "diatonic_pop",
        "key": [(0, "C", "major")],
        "about": "C major I-V-vi-IV, one chord a bar (control: nothing borrowed)",
        "bpm": 120.0,
        "chart": [("C", 4), ("G", 4), ("Am", 4), ("F", 4)],
        "sections": [("intro", 4, 0), ("verse", 8, 1), ("buildup", 4, 2), ("drop", 8, 3), ("breakdown", 4, 0),
                     ("outro", 4, 1)],
    },
    {
        "name": "borrowed_chords",
        "key": [(0, "C", "major")],
        "about": "C major with bVI, bVII and iv borrowed from C minor",
        "bpm": 118.0,
        "chart": [("C", 4), ("Ab", 4), ("Bb", 4), ("C", 4), ("F", 4), ("Fm", 4), ("C", 4), ("G", 4)],
        "sections": [("intro", 4, 0), ("verse", 8, 1), ("buildup", 4, 2), ("drop", 8, 3), ("breakdown", 4, 0),
                     ("outro", 4, 1)],
    },
    {
        "name": "minor_major_v",
        "key": [(0, "A", "minor")],
        "about": "A minor with the major V (E, G#) of harmonic minor",
        "bpm": 124.0,
        "chart": [("Am", 4), ("Dm", 4), ("E", 4), ("Am", 4), ("F", 4), ("G", 4), ("E", 4), ("Am", 4)],
        "sections": [("intro", 4, 0), ("verse", 8, 2), ("drop", 8, 3), ("breakdown", 4, 1), ("drop", 4, 3),
                     ("outro", 4, 0)],
    },
    {
        "name": "key_change",
        "key": [(0, "C", "major"), (16, "D", "major")],
        "about": "C major I-vi-IV-V for 16 bars, then up a whole step to D major",
        "bpm": 122.0,
        "chart_by_bar": ["C", "Am", "F", "G"] * 4 + ["D", "Bm", "G", "A"] * 4,
        "sections": [("intro", 4, 0), ("verse", 8, 2), ("buildup", 4, 2), ("drop", 8, 3), ("breakdown", 4, 1),
                     ("outro", 4, 0)],
    },
    {
        "name": "slow_harmony",
        "key": [(0, "D", "minor")],
        "about": "D minor, two bars a chord (slow harmonic rhythm)",
        "bpm": 96.0,
        "chart": [("Dm", 8), ("Bb", 8), ("F", 8), ("C", 8)],
        "sections": [("intro", 8, 0), ("verse", 8, 1), ("drop", 8, 3), ("outro", 8, 1)],
    },
    {
        "name": "half_bar_changes",
        "key": [(0, "E", "minor")],
        "about": "E minor, a chord every 2 beats (Em C | G D)",
        "bpm": 128.0,
        "chart": [("Em", 2), ("C", 2), ("G", 2), ("D", 2)],
        "sections": [("intro", 4, 0), ("verse", 8, 2), ("drop", 8, 3), ("breakdown", 4, 0), ("drop", 4, 3),
                     ("outro", 4, 1)],
    },
]


def song_bars(song: Dict[str, Any]) -> int:
    return sum(int(s[1]) for s in song["sections"])


def chord_segments(song: Dict[str, Any]) -> List[Tuple[float, float, int, Tuple[int, ...], str]]:
    """[(start_beat, end_beat, root_pc, tones, name)] covering the whole song."""
    total = song_bars(song) * 4.0
    segs: List[Tuple[float, float, int, Tuple[int, ...], str]] = []
    if "chart_by_bar" in song:
        for b, name in enumerate(song["chart_by_bar"]):
            r, t = chord(name)
            segs.append((b * 4.0, b * 4.0 + 4.0, r, t, name))
        return segs
    t0 = 0.0
    while t0 < total - 1e-9:
        for name, beats in song["chart"]:
            if t0 >= total - 1e-9:
                break
            r, t = chord(name)
            t1 = min(total, t0 + float(beats))
            segs.append((t0, t1, r, t, name))
            t0 = t1
    return segs


def section_spans(song: Dict[str, Any]) -> List[Tuple[str, int, int, int]]:
    out, cur = [], 0
    for role, n, lvl in song["sections"]:
        out.append((role, cur, cur + int(n), int(lvl)))
        cur += int(n)
    return out


def harmonic_notes(song: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The song's own chord part (close triad around middle C) plus a root bass, as MIDI notes in beats."""
    notes: List[Dict[str, Any]] = []
    for s, e, r, tones, _ in chord_segments(song):
        dur = round(e - s, 4)
        for pc in tones:
            p = 60 + ((pc - 0) % 12)
            if p > 67:
                p -= 12
            notes.append({"pitch": p, "start": round(s, 4), "dur": dur, "vel": 90})
        notes.append({"pitch": 36 + r, "start": round(s, 4), "dur": dur, "vel": 100})
    return notes


def drum_hits(level: int) -> List[Tuple[float, int]]:
    """(beat offset in bar, GM pitch) for one bar at a drum level."""
    if level <= 0:
        return []
    hits = [(0.0, 36), (2.0, 36)]
    if level >= 2:
        hits += [(1.0, 38), (3.0, 38)] + [(i * 1.0, 42) for i in range(4)]
    if level >= 3:
        hits += [(1.0, 36), (3.0, 36)] + [(i * 0.5 + 0.5, 42) for i in range(0, 8, 2)]
    return hits


def drum_notes(song: Dict[str, Any]) -> List[Dict[str, Any]]:
    notes: List[Dict[str, Any]] = []
    for _, b0, b1, lvl in section_spans(song):
        for b in range(b0, b1):
            for off, p in drum_hits(lvl):
                notes.append({"pitch": p, "start": round(b * 4.0 + off, 4), "dur": 0.25, "vel": 100})
    return notes


# ---------------------------------------------------------------------------
# Audio stems (short, mono, 22.05 kHz)
# ---------------------------------------------------------------------------

def synth_stems(song: Dict[str, Any], sr: int = 22050) -> Dict[str, Any]:
    """The song played as audio: {"Keys", "Bass", "Drums"} -> float arrays at `sr` (simple tones, fixed seed)."""
    import numpy as np

    spb = 60.0 / float(song["bpm"])
    n = int(math.ceil(song_bars(song) * 4.0 * spb * sr)) + sr // 2
    harm = np.zeros(n)
    bass = np.zeros(n)
    drums = np.zeros(n)

    def midi_hz(p: float) -> float:
        return 440.0 * 2.0 ** ((p - 69.0) / 12.0)

    for nt in harmonic_notes(song):
        i0 = int(nt["start"] * spb * sr)
        i1 = min(n, int((nt["start"] + nt["dur"]) * spb * sr))
        if i1 <= i0:
            continue
        t = np.arange(i1 - i0) / sr
        f = midi_hz(nt["pitch"])
        env = np.minimum(1.0, t / 0.01) * np.minimum(1.0, (t[::-1]) / 0.03)
        if nt["pitch"] < 52:
            bass[i0:i1] += 0.30 * env * (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t))
        else:
            tone = sum((0.6 / k) * np.sin(2 * np.pi * k * f * t) for k in (1, 2, 3, 4))
            harm[i0:i1] += 0.12 * env * tone
    rng = np.random.default_rng(7)
    for nt in drum_notes(song):
        i0 = int(nt["start"] * spb * sr)
        m = min(n - i0, int(0.18 * sr))
        if m <= 0:
            continue
        t = np.arange(m) / sr
        if nt["pitch"] == 36:
            drums[i0:i0 + m] += 0.8 * np.exp(-t / 0.05) * np.sin(2 * np.pi * (50 + 90 * np.exp(-t / 0.02)) * t)
        elif nt["pitch"] == 38:
            drums[i0:i0 + m] += 0.45 * np.exp(-t / 0.04) * rng.standard_normal(m)
        else:
            mm = min(m, int(0.04 * sr))
            drums[i0:i0 + mm] += 0.15 * np.exp(-t[:mm] / 0.01) * rng.standard_normal(mm)
    return {name: np.clip(sig, -0.98, 0.98).astype("float32")
            for name, sig in (("Keys", harm), ("Bass", bass), ("Drums", drums))}


def render_stems(song: Dict[str, Any], folder: Path, sr: int = 22050) -> Dict[str, Path]:
    import soundfile as sf

    out = {}
    for name, sig in synth_stems(song, sr).items():
        p = folder / f"{song['name']}_{name}.wav"
        sf.write(str(p), sig, sr, subtype="FLOAT")
        out[name] = p
    return out


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def _chord_at(segs, beat: float):
    for s, e, r, t, _ in segs:
        if s - 1e-6 <= beat < e - 1e-6:
            return set(t)
    return None


def key_pcs_at(song: Dict[str, Any], beat: float) -> set:
    """The song's own scale at a beat (its key changes are part of the chart)."""
    cur = song["key"][0]
    for k in song["key"]:
        if beat >= k[0] * 4.0 - 1e-6:
            cur = k
    r = PC[cur[1]]
    return {(r + i) % 12 for i in SCALE_IVS[cur[2]]}


def out_of_key_share(notes: List[Dict[str, Any]], segs, song: Dict[str, Any]) -> Tuple[float, float]:
    """(beats, total beats) of `notes` on a pitch class in neither the chord under it nor the song's scale there."""
    bad = tot = 0.0
    bounds = sorted({s for s, *_ in segs} | {segs[-1][1]} | {k[0] * 4.0 for k in song["key"]})
    for nt in notes:
        s = float(nt["start"])
        e = s + float(nt["dur"])
        pc = int(nt["pitch"]) % 12
        cuts = [s] + [b for b in bounds if s < b < e] + [e]
        for a, b in zip(cuts, cuts[1:]):
            tones = _chord_at(segs, a)
            if tones is None:
                continue
            tot += b - a
            if pc not in tones and pc not in key_pcs_at(song, a):
                bad += b - a
    return bad, tot


COLOR_IVS = (2, 10, 11)  # 9th, minor 7th, major 7th above the chord's root


def clash_share(notes: List[Dict[str, Any]], segs, allow_colors: bool = False) -> Tuple[float, float]:
    """(clashing beats, total beats) of `notes` against the true chords; each note is split at chord changes.

    With `allow_colors`, a 7th or 9th above the chord's root is a colour tone, not a clash (whether that colour is in
    the song's key is the `out_of_key` metric's job)."""
    bad = tot = 0.0
    bounds = sorted({s for s, *_ in segs} | {segs[-1][1]})
    for nt in notes:
        s = float(nt["start"])
        e = s + float(nt["dur"])
        pc = int(nt["pitch"]) % 12
        cuts = [s] + [b for b in bounds if s < b < e] + [e]
        for a, b in zip(cuts, cuts[1:]):
            seg = next((x for x in segs if x[0] - 1e-6 <= a < x[1] - 1e-6), None)
            if seg is None:
                continue
            tot += b - a
            if pc in seg[3]:
                continue
            if allow_colors and (pc - seg[2]) % 12 in COLOR_IVS:
                continue
            bad += b - a
    return bad, tot


def change_points(notes: List[Dict[str, Any]]) -> List[float]:
    """Beats where the layer's sounding pitch classes change: an onset of a different pitch-class set, or the first
    onset after silence (a layer coming in on a chord change follows it)."""
    by_start: Dict[float, set] = {}
    ends: Dict[float, float] = {}
    for nt in notes:
        st = round(float(nt["start"]), 3)
        by_start.setdefault(st, set()).add(int(nt["pitch"]) % 12)
        ends[st] = max(ends.get(st, 0.0), st + float(nt["dur"]))
    pts, prev, reach = [], None, -1.0
    for st in sorted(by_start):
        cur = frozenset(by_start[st])
        if prev is None or cur != prev or st > reach + 0.05:
            pts.append(st)
        prev = cur
        reach = max(reach, ends[st])
    return pts


def chord_lag(notes: List[Dict[str, Any]], segs, roots_only: bool = False) -> Tuple[float, int]:
    """(sum of capped lags in beats, count) over true chord changes that fall where the layer plays.

    Bass layers are judged on root changes only (F to Fm needs no bass move), by the nearest note that strikes the
    new root (the house rule: the bass lands on the root on the downbeat); pads by the nearest change of the pitch
    classes they sound."""
    if not notes:
        return 0.0, 0
    spans = sorted((float(n["start"]), float(n["start"]) + float(n["dur"])) for n in notes)
    pts = change_points(notes)
    root_onsets: Dict[int, List[float]] = {}
    for nt in notes:
        root_onsets.setdefault(int(nt["pitch"]) % 12, []).append(float(nt["start"]))
    total, cnt = 0.0, 0
    prev_tones = None
    for s, e, r, t, _ in segs:
        key = r if roots_only else frozenset(t)
        if prev_tones is not None and key != prev_tones:
            playing = any(a - 1e-6 <= s + 0.01 < b for a, b in spans)
            if playing:
                cands = root_onsets.get(r, []) if roots_only else pts
                lag = min([abs(p - s) for p in cands] + [4.0])
                total += min(4.0, lag)
                cnt += 1
        prev_tones = key
    return total, cnt


def section_scores(plan_sections: List[Dict[str, Any]], song: Dict[str, Any]) -> Tuple[float, float]:
    true = section_spans(song)
    plan_starts = sorted({int(s["start_bar"]) for s in plan_sections})
    errs = [min([abs(b0 - p) for p in plan_starts] + [8]) for _, b0, _, _ in true[1:]]
    sec_err = sum(errs) / max(1, len(errs))
    loud = {b for _, b0, b1, lvl in true if lvl >= 3 for b in range(b0, b1)}
    drops = {b for s in plan_sections if s.get("role") == "drop" for b in range(int(s["start_bar"]), int(s["end_bar"]))}
    iou = len(loud & drops) / max(1, len(loud | drops))
    return sec_err, iou


def chord_accuracy(half_bar_chords: Optional[List[Dict[str, Any]]], song: Dict[str, Any]) -> float:
    """Share of half bars whose read chord (root + triad tones) is the song's own chord there (higher is better)."""
    segs = chord_segments(song)
    n = song_bars(song) * 2
    hits = 0
    for h in range(n):
        truth = None
        for s0, e0, r, t, _ in segs:
            if s0 - 1e-6 <= h * 2.0 < e0 - 1e-6:
                truth = (r, frozenset(t))
        got = (half_bar_chords or [])[h] if h < len(half_bar_chords or []) else None
        if truth and isinstance(got, dict) and str(got.get("quality") or "").lower() != "rest":
            if int(got.get("root_pc", -1)) % 12 == truth[0] and frozenset(int(x) % 12 for x in got.get("tones") or []) == truth[1]:
                hits += 1
    return hits / max(1, n)


def plan_sha(plan: Dict[str, Any]) -> str:
    keep = {
        "sections": [(s.get("role"), s.get("start_bar"), s.get("end_bar")) for s in plan.get("sections") or []],
        "tracks": [(t.get("id"), t.get("muted_by_default", False),
                    [(n.get("pitch"), n.get("start"), n.get("dur"), n.get("vel")) for n in t.get("notes") or []])
                   for t in plan.get("tracks") or []],
        "key": [(plan.get("analyzed") or {}).get(k) for k in ("root", "scale")],
    }
    return hashlib.sha256(json.dumps(keep, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def analyze_request(song: Dict[str, Any], mode: str, stems: Optional[Dict[str, Path]] = None) -> Dict[str, Any]:
    """What the Remix panel's Analyze step sends (gen_sidebar.js analyzeSong) for this song."""
    body: Dict[str, Any] = {"bpm": song["bpm"], "target_bpm": 140, "conform_tempo": False, "root": "A",
                            "scale": "Minor", "bars": song_bars(song), "auto_sections": True}
    if mode == "midi":
        body["harmonic_midi_notes"] = harmonic_notes(song)
        body["drum_midi_notes"] = drum_notes(song)
    else:
        assert stems is not None
        body["harmonic_paths"] = [{"path": str(stems["Keys"]), "name": "Keys"},
                                  {"path": str(stems["Bass"]), "name": "Bass"}]
        body["drum_paths"] = [{"path": str(stems["Drums"]), "name": "Drums"}]
    return body


def build_request(bp: Dict[str, Any]) -> Dict[str, Any]:
    """What the panel's Build step sends (gen_sidebar.js buildPayload) from the Analyze blueprint."""
    body: Dict[str, Any] = {"genre": "dubstep", "target_bpm": float(bp.get("bpm") or 140), "conform_tempo": False,
                            "drum_groove_mode": "ai_sets_groove", "auto_sections": True, "mpe_enabled": False}
    for k in ("bpm", "root", "scale", "bars", "sections", "chords", "bar_chords", "half_bar_chords",
              "downbeat_offset_sec", "bass_midi_notes", "drum_groove"):
        if bp.get(k) not in (None, [], {}):
            body[k] = bp[k]
    return body


def one_step_request(song: Dict[str, Any], stems: Dict[str, Path]) -> Dict[str, Any]:
    """What the Remix Mode panel sends (remix_mode.js buildRequestPayload): the audio paths straight to Build, with
    no chords, so build_remix runs the analysis itself."""
    body = analyze_request(song, "audio", stems)
    body.update({"genre": "dubstep", "drum_groove_mode": "ai_sets_groove", "mpe_enabled": False})
    return body


def make_plan(song: Dict[str, Any], mode: str, stems: Optional[Dict[str, Path]] = None) -> Dict[str, Any]:
    from hypnomix.app import daw_remix as DR

    if mode == "audio1":
        assert stems is not None
        plan = DR.build_remix(one_step_request(song, stems))
        bp = plan.get("blueprint") or {}
        plan["analyzed"] = {"root": bp.get("root"), "scale": bp.get("scale"), "sections": bp.get("sections"),
                            "chords": bp.get("chords"), "half_bar_chords": plan.get("half_bar_chords")}
        return plan
    bp = DR.analyze_song(analyze_request(song, mode, stems))["blueprint"]
    plan = DR.build_remix(build_request(bp))
    plan["analyzed"] = {"root": bp.get("root"), "scale": bp.get("scale"), "sections": bp.get("sections"),
                        "chords": bp.get("chords"), "half_bar_chords": bp.get("half_bar_chords")}
    return plan


def score_plan(plan: Dict[str, Any], song: Dict[str, Any]) -> Dict[str, Any]:
    segs = chord_segments(song)
    res: Dict[str, Any] = {"per_role": {}}
    bad_all = tot_all = lag_all = ook_all = out_all = 0.0
    lag_n = 0
    for tr in plan.get("tracks") or []:
        role = tr.get("role")
        if role not in LAYER_ROLES:
            continue
        notes = [n for n in tr.get("notes") or [] if isinstance(n, dict) and "pitch" in n]
        bad, tot = clash_share(notes, segs, allow_colors=True)
        outside, _ = clash_share(notes, segs)
        lag, cnt = chord_lag(notes, segs, roots_only=role in BASS_ROLES)
        ook, _ = out_of_key_share(notes, segs, song)
        res["per_role"][role] = {
            "clash": round(bad / tot, 4) if tot else 0.0,
            "out_of_key": round(ook / tot, 4) if tot else 0.0,
            "outside_chord": round(outside / tot, 4) if tot else 0.0,
            "chord_lag": round(lag / cnt, 3) if cnt else 0.0,
        }
        bad_all += bad
        ook_all += ook
        out_all += outside
        tot_all += tot
        lag_all += lag
        lag_n += cnt
    res["clash"] = round(bad_all / tot_all, 4) if tot_all else 0.0
    res["out_of_key"] = round(ook_all / tot_all, 4) if tot_all else 0.0
    res["outside_chord"] = round(out_all / tot_all, 4) if tot_all else 0.0
    res["chord_lag"] = round(lag_all / lag_n, 3) if lag_n else 0.0
    sec_err, iou = section_scores(plan.get("sections") or [], song)
    res["chord_acc"] = round(chord_accuracy((plan.get("analyzed") or {}).get("half_bar_chords"), song), 4)
    res["section_err"] = round(sec_err, 3)
    res["drop_iou"] = round(iou, 3)
    res["plan_sha"] = plan_sha(plan)
    an = plan.get("analyzed") or {}
    res["key"] = f"{an.get('root')} {an.get('scale')}"
    return res


METRICS = ("chord_acc", "clash", "out_of_key", "chord_lag", "section_err", "drop_iou", "outside_chord")


def run(modes: List[str], only: Optional[str] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"songs": {}, "summary": {}}
    tmp = None
    try:
        if "audio" in modes or "audio1" in modes:
            tmp = Path(tempfile.mkdtemp(prefix="hypnomix-remixbench-"))
        for song in SONGS:
            if only and song["name"] != only:
                continue
            for mode in modes:
                stems = render_stems(song, tmp) if mode in ("audio", "audio1") else None
                plan = make_plan(song, mode, stems)
                out["songs"][f"{song['name']}/{mode}"] = score_plan(plan, song)
                if stems:
                    for p in stems.values():
                        try:
                            p.unlink()
                        except OSError:
                            pass
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)
    for mode in modes:
        rows = [v for k, v in out["songs"].items() if k.endswith("/" + mode)]
        if not rows:
            continue
        out["summary"][mode] = {
            m: round(sum(r[m] for r in rows) / len(rows), 4) for m in METRICS
        }
    return out


def _print_table(res: Dict[str, Any]) -> None:
    print(f"{'song/mode':26} {'read key':10} {'chdAcc':>7} {'clash':>7} {'outKey':>7} {'lag':>6} {'secErr':>7} {'dropIoU':>8}"
          f" {'outChd':>7}  plan_sha")
    for k, v in res["songs"].items():
        print(f"{k:26} {v['key']:10} {v['chord_acc']:7.4f} {v['clash']:7.4f} {v['out_of_key']:7.4f} {v['chord_lag']:6.3f} "
              f"{v['section_err']:7.3f} {v['drop_iou']:8.3f} {v['outside_chord']:7.4f}  {v['plan_sha']}")
    for mode, s in res["summary"].items():
        print(f"MEAN {mode:21} {'':10} {s['chord_acc']:7.4f} {s['clash']:7.4f} {s['out_of_key']:7.4f} {s['chord_lag']:6.3f} "
              f"{s['section_err']:7.3f} {s['drop_iou']:8.3f} {s['outside_chord']:7.4f}")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mode", choices=("midi", "audio", "audio1", "both", "all"), default="both",
                    help="audio1 = the Remix Mode panel's one step (paths straight to Build); all = midi+audio+audio1")
    ap.add_argument("--json", help="write the full result here")
    ap.add_argument("--song", help="only this song")
    a = ap.parse_args(argv)
    modes = {"both": ["midi", "audio"], "all": ["midi", "audio", "audio1"]}.get(a.mode, [a.mode])
    res = run(modes, a.song)
    _print_table(res)
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2, sort_keys=True), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
