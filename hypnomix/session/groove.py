#!/usr/bin/env python3
"""Extract a rhythmic groove (timing offsets and velocity accents) and apply it to MIDI clips.

A groove is a 1- or 2-bar template on a 16th-note grid: how far each 16th slot sits ahead of or
behind the straight grid (in beats), and how loudly it is accented relative to the mean velocity.

Sources for extraction:
  - A MIDI clip in a Live set (.als), a REAPER project (.rpp), or a HypnoMix Studio region
    (--region ID, over the open engine)
  - An audio file (.wav, .flac, .aiff, .mp3, .m4a, .ogg): onsets are measured with librosa

Targets for applying a groove:
  - A Live set (.als): writes a NEW .als with moved MIDI notes (original untouched)
  - A REAPER project (.rpp): writes a NEW .rpp with moved MIDI item notes (original untouched)
  - HypnoMix Studio (--region ID): moves notes in the open engine with one midi_note_edit call
    (one undo step)

Defaults are gentle (--timing 0.5, --velocity 0.5, --random 0.0) so the player's own feel stays
and notes are never hard-quantised unless you pass --timing 1.0.

Grooves are saved as small JSON files in <HypnoMix home>/grooves/ (~/.hypnomix/grooves unless
HYPNOMIX_HOME is set).

Usage:
  hypnomix groove extract SOURCE [--name NAME] [--track TRACK] [--bars 1|2] [--bpm BPM]
  hypnomix groove extract --region ID [--engine URL] [--name NAME] [--bars 1|2]
  hypnomix groove apply TARGET --groove NAME [--track TRACK] [--timing 0.5] [--velocity 0.5] [--random 0.0] --out OUT
  hypnomix groove apply --region ID --groove NAME [--engine URL] [--timing 0.5] [--velocity 0.5] [--random 0.0]
  hypnomix groove list
  hypnomix groove show NAME
"""
import argparse
import json
import math
import os
import random as _random
import re
import sys
from pathlib import Path

import numpy as np

BPB = 4
DEFAULT_GRID = 16
MAX_RANDOM_BEATS = 0.04   # ~20 ms at 120 BPM
AUDIO_EXTS = {".wav", ".flac", ".aiff", ".aif", ".mp3", ".m4a", ".ogg", ".opus"}
SR_O = 22050
HOP_O = 64                # ~3 ms onset resolution, matching hypnomix/session/timing.py


# ---------------------------------------------------------------- storage
def grooves_dir():
    """Where saved grooves live: <HypnoMix home>/grooves (HYPNOMIX_HOME read now)."""
    home = Path(os.environ.get("HYPNOMIX_HOME") or "~/.hypnomix").expanduser()
    return home / "grooves"


def _safe_name(name):
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", str(name or "").strip()).strip("-.")
    if not slug:
        raise ValueError("groove name cannot be empty")
    return slug


def save_groove(groove, name=None, path=None):
    """Save a groove dict as JSON in <HypnoMix home>/grooves/<name>.json (or at `path`)."""
    data = dict(groove)
    if name:
        data["name"] = str(name)
    if path is not None:
        dest = Path(path).expanduser()
        if dest.exists() or dest.is_symlink():
            raise ValueError(f"{dest.name} already exists: choose a new name (nothing is ever overwritten)")
        dest.parent.mkdir(parents=True, exist_ok=True)
    else:
        slug = _safe_name(data.get("name") or "groove")
        d = grooves_dir()
        d.mkdir(parents=True, exist_ok=True)
        dest, k = d / f"{slug}.json", 2
        while dest.exists() or dest.is_symlink():          # a saved groove is never replaced: number the new one
            dest, k = d / f"{slug}-{k}.json", k + 1
        if dest.stem != slug:
            data["name"] = dest.stem
    with open(dest, "x", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2) + "\n")
    return dest


def load_groove(name_or_path):
    """Load a groove by file path or by saved name from <HypnoMix home>/grooves/."""
    p = Path(str(name_or_path)).expanduser()
    if not p.is_file():
        slug = _safe_name(name_or_path)
        p = grooves_dir() / (slug if slug.endswith(".json") else f"{slug}.json")
        if not p.is_file():
            raise FileNotFoundError(f"groove not found: {name_or_path}")
    try:
        g = json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError(f"{p.name} is not a groove file (not JSON)") from None
    return _check_groove(g, p.name)


def _check_groove(g, what):
    """Refuse (ValueError, one sentence) a groove whose timing and velocity lists are missing, empty or uneven."""
    ok = isinstance(g, dict) and isinstance(g.get("timing"), list) and isinstance(g.get("velocity"), list) \
        and g["timing"] and len(g["timing"]) == len(g["velocity"])
    if ok:
        try:
            ok = all(math.isfinite(float(x)) for x in g["timing"] + g["velocity"]) \
                and int(g.get("grid", DEFAULT_GRID)) > 0 and float(g.get("bpb", BPB)) > 0
        except (TypeError, ValueError):
            ok = False
    if not ok:
        raise ValueError(f"{what} is not a usable groove (timing and velocity lists of the same length are needed)")
    return g


def list_grooves():
    """Return sorted names of saved grooves in <HypnoMix home>/grooves/."""
    d = grooves_dir()
    if not d.is_dir():
        return []
    return sorted(p.stem for p in d.glob("*.json") if p.is_file())


# ---------------------------------------------------------------- pure maths
def _note_beat(item):
    if isinstance(item, dict):
        for k in ("beat", "time", "start_beats", "start"):
            if k in item and item[k] is not None:
                return float(item[k])
        raise ValueError("note dict must have 'beat' (or 'time' / 'start_beats')")
    if isinstance(item, (tuple, list)):
        return float(item[0])
    return float(item)


def _note_vel(item):
    if isinstance(item, dict):
        for k in ("velocity", "strength", "vel"):
            if k in item and item[k] is not None:
                return float(item[k])
        return 100.0
    if isinstance(item, (tuple, list)) and len(item) >= 2:
        return float(item[1])
    return 100.0


def _detect_feel(beats, strengths, bpb=BPB):
    """Run hypnomix.core.grid.detect on hit beats/strengths and summarise straight vs triplet feel."""
    from hypnomix.core import grid as G

    if not len(beats):
        return "straight", False, []
    g = G.detect(beats, strengths, bpb=int(bpb))
    has_triplets = bool(g.has_triplets())
    if not has_triplets:
        return "straight", False, g.summary()
    vals = list(g.per_bar.values())
    n_t16 = sum(1 for p in vals if p == G.TRIPLET16)
    n_t8 = sum(1 for p in vals if p == G.TRIPLET8)
    n_mix = sum(1 for p in vals if (4 in p and 3 in p))
    if n_t16 >= max(n_t8, n_mix) and n_t16 > 0:
        feel = "triplet16"
    elif n_t8 >= n_mix and n_t8 > 0:
        feel = "triplet8"
    else:
        feel = "mixed"
    return feel, True, g.summary()


def extract(notes_or_onsets, grid=DEFAULT_GRID, bars=1, bpb=BPB, name="groove", source=None, detect_triplets=True):
    """Extract a 1- or 2-bar groove from MIDI notes or onset times (in beats).

    `notes_or_onsets`: sequence of note dicts (with `beat` and optional `velocity`/`strength`),
    `(beat, velocity)` tuples, or bare beat floats.
    `grid`: slots per bar (default 16 for 16th notes).
    `bars`: 1 or 2 bars (default 1).
    `detect_triplets`: when True (default), runs `hypnomix.core.grid.detect` so triplet / shuffle
    feels are detected and preserved (`feel`, `has_triplets`, `triplet_timing`, `triplet_velocity`)
    instead of being crushed onto straight 16ths.
    Returns a groove dict with `timing` (per-slot beat offsets) and `velocity` (per-slot accent
    multipliers around 1.0).
    """
    bars = int(bars)
    grid = int(grid)
    if bars not in (1, 2):
        raise ValueError("bars must be 1 or 2")
    if grid <= 0:
        raise ValueError("grid must be positive")
    n_slots = bars * grid
    step = float(bpb) / grid

    slot_offsets = [[] for _ in range(n_slots)]
    slot_vels = [[] for _ in range(n_slots)]
    all_beats = []
    all_vels = []

    for item in notes_or_onsets:
        beat = _note_beat(item)
        vel = _note_vel(item)
        all_beats.append(beat)
        all_vels.append(vel)
        slot_abs = int(round(beat / step))
        offset = beat - slot_abs * step
        # Ignore hits further than half a slot away (already bounded by round, guard float edge)
        if abs(offset) <= 0.5 * step + 1e-9:
            idx = slot_abs % n_slots
            slot_offsets[idx].append(offset)
            slot_vels[idx].append(vel)

    mean_vel = float(np.mean(all_vels)) if all_vels and float(np.mean(all_vels)) > 0 else 100.0
    timing = [round(float(np.median(offs)), 6) if offs else 0.0 for offs in slot_offsets]
    velocity = [round(float(np.median(vels)) / mean_vel, 6) if vels else 1.0 for vels in slot_vels]

    # Estimate swing ratio from offbeat 16th slots (odd indices) vs straight 0.5
    odd_offs = [timing[i] for i in range(1, n_slots, 2) if slot_offsets[i]]
    swing_ratio = round(0.5 + (float(np.median(odd_offs)) / (2.0 * step)), 4) if odd_offs else 0.5

    out = {
        "name": str(name),
        "bars": bars,
        "grid": grid,
        "bpb": int(bpb),
        "timing": timing,
        "velocity": velocity,
        "feel": "straight",
        "has_triplets": False,
        "swing_ratio": swing_ratio,
    }
    if detect_triplets and all_beats:
        feel, has_triplets, _summary = _detect_feel(all_beats, all_vels, bpb=bpb)
        out["feel"] = feel
        out["has_triplets"] = has_triplets
        if has_triplets:
            t_grid = 12  # 8th-note triplets: 3 per beat * 4 beats = 12 slots/bar
            n_tslots = bars * t_grid
            t_step = float(bpb) / t_grid
            t_offsets = [[] for _ in range(n_tslots)]
            t_vels = [[] for _ in range(n_tslots)]
            for beat, vel in zip(all_beats, all_vels):
                tslot_abs = int(round(beat / t_step))
                toff = beat - tslot_abs * t_step
                straight_off = beat - int(round(beat / step)) * step
                if abs(toff) <= 0.5 * t_step + 1e-9 and abs(toff) <= abs(straight_off) + 1e-9:
                    tidx = tslot_abs % n_tslots
                    t_offsets[tidx].append(toff)
                    t_vels[tidx].append(vel)
            out["triplet_grid"] = t_grid
            out["triplet_timing"] = [round(float(np.median(o)), 6) if o else 0.0 for o in t_offsets]
            out["triplet_velocity"] = [round(float(np.median(v)) / mean_vel, 6) if v else 1.0 for v in t_vels]
    if source:
        out["source"] = str(source)
    return out


def groove_target_beat(groove, beat):
    """Return `(target_beat, accent_multiplier)` for `beat` under `groove`, preserving triplets when detected."""
    g_timing = groove["timing"]
    g_vel = groove["velocity"]
    n_slots = len(g_timing)
    grid = int(groove.get("grid", DEFAULT_GRID))
    bpb = float(groove.get("bpb", BPB))
    step = bpb / grid

    slot_abs = int(round(beat / step))
    grid_beat = slot_abs * step
    idx = slot_abs % n_slots
    straight_target = grid_beat + float(g_timing[idx])
    straight_vel = float(g_vel[idx])

    if groove.get("has_triplets") and groove.get("triplet_timing"):
        t_timing = groove["triplet_timing"]
        t_vel = groove.get("triplet_velocity") or [1.0] * len(t_timing)
        t_grid = int(groove.get("triplet_grid", 12))
        n_tslots = len(t_timing)
        t_step = bpb / t_grid
        tslot_abs = int(round(beat / t_step))
        t_grid_beat = tslot_abs * t_step
        tidx = tslot_abs % n_tslots
        triplet_target = t_grid_beat + float(t_timing[tidx])
        triplet_vel = float(t_vel[tidx])

        # Preserve triplet hits (closer to 1/3 or 2/3 of a beat than to a straight 16th)
        if abs(beat - t_grid_beat) < abs(beat - grid_beat):
            return triplet_target, triplet_vel

    return straight_target, straight_vel


def extract_from_audio(path, bpm, grid=DEFAULT_GRID, bars=1, bpb=BPB, name=None, detect_triplets=True):
    """Extract a groove from an audio file's onsets using librosa (same resolution as timing.py)."""
    import librosa
    import soundfile as sf

    path = Path(path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"audio file not found: {path}")
    if bpm is None or float(bpm) <= 0:
        raise ValueError("a positive --bpm is required to extract a groove from audio")
    y, sr = sf.read(str(path), always_2d=True, dtype="float32")   # exact for ≤24-bit/float files; half the RAM
    mono = y.mean(axis=1, dtype=np.float64).astype(np.float32)
    del y
    if len(mono) == 0:
        raise ValueError(f"audio file is empty: {path.name}")
    if sr != SR_O:
        mono = librosa.resample(mono, orig_sr=sr, target_sr=SR_O)
    env = librosa.onset.onset_strength(y=mono, sr=SR_O, hop_length=HOP_O)
    frames = librosa.onset.onset_detect(onset_envelope=env, sr=SR_O, hop_length=HOP_O,
                                        backtrack=True, units="frames")
    peaks = librosa.onset.onset_detect(onset_envelope=env, sr=SR_O, hop_length=HOP_O,
                                       backtrack=False, units="frames")
    if len(frames) == 0:
        raise ValueError(f"no onsets found in {path.name}")
    secs = frames * HOP_O / SR_O
    beats = secs * (float(bpm) / 60.0)
    strengths = [float(env[p]) for p in peaks[:len(frames)]]
    if len(strengths) < len(beats):
        strengths += [1.0] * (len(beats) - len(strengths))
    onsets = [{"beat": float(b), "velocity": float(s)} for b, s in zip(beats, strengths)]
    return extract(onsets, grid=grid, bars=bars, bpb=bpb, name=name or path.stem, source=path.name,
                   detect_triplets=detect_triplets)


def apply(notes, groove, timing=0.5, velocity=0.5, random=0.0, seed=None):
    """Apply `groove` to a list of note dicts and return a new list of moved notes.

    - `timing` (0..1, default 0.5): how far to pull each note toward `grid + groove_offset`.
      At 0.0, timing is unchanged. At 1.0, each note lands on `grid + groove_offset`.
      At 0.5, each note moves halfway, keeping half of the player's own feel.
      When `groove` has detected triplets (`has_triplets=True`), triplet hits snap to the
      triplet groove grid rather than being crushed onto straight 16ths.
    - `velocity` (0..1, default 0.5): how strongly to scale each note's velocity by the slot's
      accent multiplier. At 0.0, velocity is unchanged.
    - `random` (0..1, default 0.0): small random timing humanisation (up to +/- 0.04 beats).
    """
    timing = max(0.0, min(1.0, float(timing)))
    velocity = max(0.0, min(1.0, float(velocity)))
    random = max(0.0, min(1.0, float(random)))

    rng = _random.Random(seed) if random > 0.0 else None
    out = []
    for note in notes:
        n = dict(note)
        beat = _note_beat(n)
        target_beat, accent = groove_target_beat(groove, beat)
        new_beat = beat + timing * (target_beat - beat)
        if rng is not None:
            new_beat += rng.uniform(-random * MAX_RANDOM_BEATS, random * MAX_RANDOM_BEATS)
        new_beat = max(0.0, new_beat)

        # Preserve whichever timing key the input note used
        for k in ("beat", "time", "start_beats", "start"):
            if k in n:
                n[k] = round(new_beat, 6)
                break
        else:
            n["beat"] = round(new_beat, 6)

        if "velocity" in n and n["velocity"] is not None:
            orig_vel = float(n["velocity"])
            scaled = orig_vel * (1.0 + velocity * (accent - 1.0))
            scaled = max(1.0, min(127.0, scaled))
            n["velocity"] = int(round(scaled)) if isinstance(note["velocity"], int) else round(scaled, 4)

        out.append(n)
    return out


def _check_new_out(out_path):
    """Refuse (ValueError, one sentence) an output that already exists or has no folder: nothing is overwritten."""
    if out_path.exists() or out_path.is_symlink():
        raise ValueError(f"{out_path.name} already exists: choose a new name (nothing is ever overwritten)")
    if not out_path.parent.is_dir():
        raise ValueError(f"no such folder: {out_path.parent}; check the name and the folder, then try again")


# ---------------------------------------------------------------- Live (.als)
def _als_midi_tracks(root, track_name=None):
    tracks = []
    for t in root.findall(".//Tracks/MidiTrack"):
        name_el = t.find("./Name/EffectiveName")
        name = name_el.get("Value", "") if name_el is not None else ""
        if track_name and not (name.lower() == track_name.lower() or name.lower().startswith(track_name.lower())):
            continue
        tracks.append((name, t))
    return tracks


def _als_clip_notes(clip_el):
    notes = []
    for kt in clip_el.findall(".//KeyTracks/KeyTrack"):
        for ev in kt.findall("./Notes/MidiNoteEvent"):
            if ev.get("IsEnabled") == "false":
                continue
            notes.append({
                "beat": float(ev.get("Time", "0")),
                "duration": float(ev.get("Duration", "0.25")),
                "velocity": float(ev.get("Velocity", "100")),
                "_el": ev,
            })
    return notes


def extract_from_als(path, track_name=None, bars=1, grid=DEFAULT_GRID, name=None):
    """Extract a groove from the first matching MIDI track/clip in a Live set (.als)."""
    from hypnomix.session import automation as aa

    path = Path(path).expanduser()
    tree = aa.load(path)
    root = tree.getroot()
    tracks = _als_midi_tracks(root, track_name)
    notes = []
    chosen = None
    for tname, t in tracks:
        for c in t.iter("MidiClip"):
            cn = _als_clip_notes(c)
            if cn:
                notes.extend({"beat": n["beat"], "velocity": n["velocity"]} for n in cn)
                chosen = chosen or tname
        if notes:
            break
    if not notes:
        raise ValueError(f"no MIDI notes found in {path.name}" + (f" (track '{track_name}')" if track_name else ""))
    return extract(notes, grid=grid, bars=bars, name=name or chosen or path.stem, source=path.name)


def apply_to_als(src, out_path, groove, track_name=None, timing=0.5, velocity=0.5, random=0.0, seed=None):
    """Apply a groove to MIDI clips in a Live set (.als) and write a NEW .als file."""
    from hypnomix.session import automation as aa

    src = Path(src).expanduser()
    out_path = Path(out_path).expanduser()
    if out_path.resolve() == src.resolve():
        raise ValueError("refusing to overwrite the original .als; pass a new --out path")
    _check_new_out(out_path)
    tree = aa.load(src)
    root = tree.getroot()
    tracks = _als_midi_tracks(root, track_name)
    moved_count = 0
    for _, t in tracks:
        for c in t.iter("MidiClip"):
            raw = _als_clip_notes(c)
            if not raw:
                continue
            plain = [{"beat": n["beat"], "velocity": n["velocity"]} for n in raw]
            updated = apply(plain, groove, timing=timing, velocity=velocity, random=random, seed=seed)
            for orig, upd in zip(raw, updated):
                ev = orig["_el"]
                ev.set("Time", f"{upd['beat']:.6f}".rstrip("0").rstrip(".") or "0")
                ev.set("Velocity", f"{upd['velocity']:.4f}".rstrip("0").rstrip(".") or "1")
                moved_count += 1
    if moved_count == 0:
        raise ValueError(f"no MIDI notes found in {src.name}" + (f" (track '{track_name}')" if track_name else ""))
    aa.save(tree, src, out_path)
    return moved_count


# ---------------------------------------------------------------- REAPER (.rpp)
def _rpp_midi_items(root, track_name=None):
    items = []
    for tr in root.chunks("TRACK"):
        name = tr.get("NAME", default="")
        if track_name and not (name.lower() == track_name.lower() or name.lower().startswith(track_name.lower())):
            continue
        for item in tr.chunks("ITEM"):
            src = item.chunk("SOURCE")
            if src is not None and len(src.tokens) >= 2 and src.tokens[1] == "MIDI":
                items.append((name, item))
    return items


def extract_from_rpp(path, track_name=None, bars=1, grid=DEFAULT_GRID, name=None):
    """Extract a groove from the first matching MIDI item in a REAPER project (.rpp)."""
    from hypnomix.project import rpp, rpp_edit

    path = Path(path).expanduser()
    root = rpp.load(path)
    items = _rpp_midi_items(root, track_name)
    notes = []
    chosen = None
    for tname, item in items:
        nlist = rpp_edit.read_midi_item(item)
        if nlist:
            notes.extend(nlist)
            chosen = chosen or tname
            break
    if not notes:
        raise ValueError(f"no MIDI notes found in {path.name}" + (f" (track '{track_name}')" if track_name else ""))
    return extract(notes, grid=grid, bars=bars, name=name or chosen or path.stem, source=path.name)


def apply_to_rpp(src, out_path, groove, track_name=None, timing=0.5, velocity=0.5, random=0.0, seed=None):
    """Apply a groove to MIDI items in a REAPER project (.rpp) and write a NEW .rpp copy."""
    from hypnomix.project import rpp, rpp_edit

    src = Path(src).expanduser()
    out_path = Path(out_path).expanduser()
    if out_path.resolve() == src.resolve():
        raise ValueError("refusing to overwrite the original .rpp; pass a new --out path")
    _check_new_out(out_path)
    root = rpp.load(src)
    items = _rpp_midi_items(root, track_name)
    moved_count = 0
    for _, item in items:
        nlist = rpp_edit.read_midi_item(item)
        if not nlist:
            continue
        updated = apply(nlist, groove, timing=timing, velocity=velocity, random=random, seed=seed)
        rpp_edit.write_midi_item(item, updated)
        moved_count += len(updated)
    if moved_count == 0:
        raise ValueError(f"no MIDI notes found in {src.name}" + (f" (track '{track_name}')" if track_name else ""))
    rpp.save(root, out_path)
    return moved_count


# ---------------------------------------------------------------- HypnoMix Studio (engine)
def extract_from_studio(engine, region_id, bars=1, grid=DEFAULT_GRID, name=None):
    """Extract a groove from a MIDI region in the open HypnoMix Studio engine."""
    from hypnomix.project import engine_tools

    notes = engine_tools.midi_region_notes(engine, region_id)
    if not notes:
        raise ValueError(f"no MIDI notes found in region {region_id}")
    return extract(notes, grid=grid, bars=bars, name=name or f"region-{region_id}", source=f"studio:{region_id}")


def apply_to_studio(engine, region_id, groove, timing=0.5, velocity=0.5, random=0.0, seed=None):
    """Apply a groove to a MIDI region in the open HypnoMix Studio engine."""
    from hypnomix.project import engine_tools

    notes = engine_tools.midi_region_notes(engine, region_id)
    if not notes:
        raise ValueError(f"no MIDI notes found in region {region_id}")
    updated = apply(notes, groove, timing=timing, velocity=velocity, random=random, seed=seed)
    return engine_tools.apply_midi_notes(engine, region_id, notes, updated)


# ---------------------------------------------------------------- CLI
def _format_groove(g):
    feel = g.get("feel", "straight")
    extra = f", feel: {feel}" if feel and feel != "straight" else ""
    lines = [f"{g.get('name', 'groove')} ({g.get('bars', 1)} bar(s), {g.get('grid', 16)}th grid{extra})"]
    for i, (t, v) in enumerate(zip(g["timing"], g["velocity"])):
        bar = i // g.get("grid", 16) + 1
        step = i % g.get("grid", 16) + 1
        lines.append(f"  {bar}.{step:02d}  timing {t:+.4f} beats  velocity x{v:.2f}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix groove", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ext = sub.add_parser("extract", help="extract a groove from a MIDI clip, audio file, or Studio region")
    p_ext.add_argument("source", nargs="?", help="source .als, .rpp, or audio file")
    p_ext.add_argument("--name", help="name to save the groove under")
    p_ext.add_argument("--track", help="track name filter (for .als / .rpp)")
    p_ext.add_argument("--bars", type=int, default=1, choices=[1, 2], help="groove length in bars (1 or 2, default 1)")
    p_ext.add_argument("--bpm", type=float, help="tempo in BPM (required for audio files)")
    p_ext.add_argument("--region", help="HypnoMix Studio MIDI region id (reads from the open engine)")
    p_ext.add_argument("--engine", help="HypnoMix Studio engine MCP URL")
    p_ext.add_argument("--out", help="write groove JSON to this path instead of <HypnoMix home>/grooves/")

    p_app = sub.add_parser("apply", help="apply a saved groove to a .als, .rpp, or Studio region")
    p_app.add_argument("target", nargs="?", help="target .als or .rpp file")
    p_app.add_argument("--groove", required=True, help="groove name or JSON path")
    p_app.add_argument("--track", help="track name filter (for .als / .rpp)")
    p_app.add_argument("--timing", type=float, default=0.5, help="timing strength 0..1 (default 0.5)")
    p_app.add_argument("--velocity", type=float, default=0.5, help="velocity accent strength 0..1 (default 0.5)")
    p_app.add_argument("--random", type=float, default=0.0, help="random timing humanisation 0..1 (default 0.0)")
    p_app.add_argument("--region", help="HypnoMix Studio MIDI region id (writes to the open engine)")
    p_app.add_argument("--engine", help="HypnoMix Studio engine MCP URL")
    p_app.add_argument("--out", help="output .als or .rpp path (new file; original is never overwritten)")

    sub.add_parser("list", help="list saved grooves")

    p_show = sub.add_parser("show", help="show a groove's timing offsets and velocity accents")
    p_show.add_argument("groove", help="groove name or JSON path")

    a = ap.parse_args(argv)
    try:
        if a.cmd == "list":
            names = list_grooves()
            if not names:
                print(f"No saved grooves in {grooves_dir()}.")
            else:
                for n in names:
                    print(n)
            return

        if a.cmd == "show":
            print(_format_groove(load_groove(a.groove)))
            return

        if a.cmd == "extract":
            if a.region:
                from hypnomix.project.ardour_groups import Engine
                g = extract_from_studio(Engine(a.engine), a.region, bars=a.bars, name=a.name)
            elif a.source:
                src = Path(a.source)
                ext = src.suffix.lower()
                if ext == ".als":
                    g = extract_from_als(src, track_name=a.track, bars=a.bars, name=a.name)
                elif ext == ".rpp":
                    g = extract_from_rpp(src, track_name=a.track, bars=a.bars, name=a.name)
                elif ext in AUDIO_EXTS:
                    g = extract_from_audio(src, bpm=a.bpm, bars=a.bars, name=a.name)
                else:
                    raise ValueError(f"unsupported source format: {src.name} (expected .als, .rpp, or audio)")
            else:
                raise ValueError("pass a source file (.als, .rpp, audio) or --region ID")
            dest = save_groove(g, name=a.name, path=a.out)
            print(f"Saved groove '{dest.stem if a.out is None else g['name']}' to {dest}")
            return

        if a.cmd == "apply":
            g = load_groove(a.groove)
            if a.region:
                from hypnomix.project.ardour_groups import Engine
                n = apply_to_studio(Engine(a.engine), a.region, g,
                                    timing=a.timing, velocity=a.velocity, random=a.random)
                print(f"Applied groove '{g.get('name', a.groove)}' to region {a.region} ({n} notes).")
            elif a.target:
                src = Path(a.target)
                ext = src.suffix.lower()
                if not a.out:
                    raise ValueError("pass --out PATH for the new project file (originals are never overwritten)")
                if ext == ".als":
                    n = apply_to_als(src, a.out, g, track_name=a.track,
                                     timing=a.timing, velocity=a.velocity, random=a.random)
                elif ext == ".rpp":
                    n = apply_to_rpp(src, a.out, g, track_name=a.track,
                                     timing=a.timing, velocity=a.velocity, random=a.random)
                else:
                    raise ValueError(f"unsupported target format: {src.name} (expected .als or .rpp)")
                print(f"Applied groove '{g.get('name', a.groove)}' to {n} notes -> {a.out}")
            else:
                raise ValueError("pass a target file (.als, .rpp) or --region ID")
            return
    except (ValueError, FileNotFoundError, OSError, RuntimeError) as e:   # RuntimeError: EngineError
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
