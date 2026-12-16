"""Tighten a track's timing in a REAPER project (.rpp) using stretch markers.

Reuses `workflow/timing_project.py` (`item_onsets`, `fixable`) and `project/rpp_edit.py` (`set_stretch`, `check`)
with the same gentle-quantise plan as `session/tighten.py`: hits further than `--keep-within` from their grid slot
move `--strength` of the way there (never more than `--max-ms`), close hits stay put, and the squeeze guard keeps
the audio between neighbouring hits from stretching too hard.

Projects with a tempo map (`tempo_changes > 0`) are refused. Items that already have stretch markers, loop past the
end of their file, or are not audio are skipped and named. `--preview DIR` renders before/after of the track via
the shared project model; `--apply NEW.rpp` writes a new project file in the same folder (media paths are relative)
and runs `rpp_edit.check` on it.
"""
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix import project
from hypnomix.project import rpp_edit
from hypnomix.session import beats as B, tighten as T, timing as TM
from hypnomix.workflow import timing_project as TP


def _die(msg, code=2):
    print(msg, file=sys.stderr)
    raise SystemExit(code)


def plan_item(clip, tempo, a):
    """Decide the new position of every hit in one REAPER item. Returns (hits, lag_ms)."""
    spb = 60.0 / tempo
    hits = TP.item_onsets(clip)
    if not hits:
        return [], 0.0
    floor = np.percentile([h["strength"] for h in hits], TM.GHOST_PCT)
    hits = [h for h in sorted(hits, key=lambda h: h["t"]) if h["strength"] >= floor]
    clean = []
    for h in hits:                                     # a flam or drag stays as played
        if clean and h["t"] - clean[-1]["t"] < 0.040:
            continue
        h["beat"] = h["t"] / spb
        clean.append(h)
    step = 4.0 / a.grid                                # beats per slot
    for h in clean:
        slot = round(h["beat"] / step) * step
        h["err"] = (h["beat"] - slot) * spb            # seconds late (+) or early (-)
        h["near"] = abs(h["err"]) <= 0.35 * step * spb
    near = [h["err"] for h in clean if h["near"]]
    lag = float(np.median(near)) if near and a.keep_lag else 0.0
    for h in clean:
        off = h["err"] - lag
        h["move"] = 0.0
        if h["near"] and abs(off) * 1000 > a.keep_within:
            h["move"] = float(np.clip(-off * a.strength, -a.max_ms / 1000, a.max_ms / 1000))
    # never squeeze the audio between two hits too hard: back a move off until both sides are gentle
    for _ in range(3):
        for k, h in enumerate(clean):
            if not h["move"]:
                continue
            for o in ([clean[k - 1]] if k else []) + ([clean[k + 1]] if k + 1 < len(clean) else []):
                gap = abs(o["t"] - h["t"])
                rel = abs(h["move"] - o["move"]) / max(gap, 1e-6)
                if rel > T.MAX_STRETCH:
                    h["move"] *= T.MAX_STRETCH / rel * 0.98
    return clean, float(np.median(near)) * 1000 if near else 0.0


def apply_item(clip, hits):
    """Write a REAPER stretch marker on every hit (moved or held). Returns False if markers would cross or leave the item."""
    tk = clip.take
    s0 = tk.section[0] if tk.section else 0.0
    L = clip.length * tk.rate
    marks = []
    for h in hits:
        src_in_sec = h["src"] - s0
        tau = (src_in_sec - tk.offset) + h["move"] * tk.rate
        marks.append((float(tau), float(src_in_sec)))
    marks.sort(key=lambda m: m[1])
    if any(t < 0.0 or t > L for t, _ in marks):
        return False
    if any(b[0] <= a[0] + 1e-4 or b[1] <= a[1] + 1e-5 for a, b in zip(marks, marks[1:])):
        return False
    rpp_edit.set_stretch(clip, marks)
    return True


def run(a):
    """Run `hypnomix tighten` on a REAPER project (.rpp) with parsed CLI args `a`."""
    if not 0.1 <= a.strength <= 0.9:
        _die("--strength must be between 0.1 and 0.9: a full snap to the grid takes the life out of a take")
    src = Path(a.als)
    if not src.is_file():
        _die(f"{src.name}: no such project file; check the name and the folder, then try again")
    out = Path(a.apply) if a.apply else None
    if out is not None:
        if out.suffix.lower() != ".rpp":
            _die(f"{out.name}: give --apply a new .rpp name")
        if out.resolve().parent != src.resolve().parent:
            _die(f"write the new project in the same folder as the original ({src.resolve().parent}): its media paths are relative")
        if out.resolve() == src.resolve():
            _die("refusing to overwrite the original project: give a new .rpp name for --apply")
        if out.exists():
            _die(f"{out.name} already exists: give a new .rpp name so an earlier file is never replaced")
    try:
        p = project.load(src)
    except project.ProjectReadError as e:
        _die(f"{e.name}: {e}")
    if p.tempo_changes > 0:
        _die("this project has a tempo map: tighten needs a constant tempo")
    track = p.track(a.track)
    if track is None:
        _die(f"no track named {a.track!r} in {src.name}")
    clips = [c for c in track.clips if not c.muted]
    if not clips:
        _die(f"no active items on {track.name!r}")

    sr = 44100
    before_y = p.render(track, sr=sr) if a.preview else None

    tot = dict(hits=0, moved=0, kept=0)
    b_err, a_err, moves = [], [], []
    skipped = []
    for c in clips:
        if c.path is None or not Path(c.path).exists():
            skipped.append((c.name or f"item at {c.start:.2f} s", "its audio file is missing"))
            continue
        why = TP.fixable(c, where="REAPER")
        if why is not None:
            skipped.append((c.name or f"item at {c.start:.2f} s", why))
            continue
        hits, _ = plan_item(c, p.tempo, a)
        if len(hits) < 2:
            continue
        if not apply_item(c, hits):
            skipped.append((c.name or f"item at {c.start:.2f} s", "stretch markers could not be kept in order"))
            continue
        tot["hits"] += len(hits)
        for h in hits:
            if h["near"]:
                b_err.append(abs(h["err"]) * 1000)
                a_err.append(abs(h["err"] + h["move"]) * 1000)
            if h["move"]:
                tot["moved"] += 1
                moves.append(abs(h["move"]) * 1000)
            else:
                tot["kept"] += 1

    if not tot["hits"]:
        if skipped:
            for name, why in skipped:
                print(f"  skipped {name}: {why}")
        _die("no hits found to tighten")

    print(f"{src.name} / {track.name}: {tot['hits']} hits at {p.tempo:g} BPM, compared with the {a.grid}th-note grid")
    if b_err:
        print(f"  distance from the grid: median {np.median(b_err):.0f} ms → {np.median(a_err):.0f} ms; "
              f"worst tenth {np.percentile(b_err, 90):.0f} ms → {np.percentile(a_err, 90):.0f} ms")
    print(f"  {tot['moved']} hits moved {a.strength * 100:.0f}% of the way (median {np.median(moves) if moves else 0:.0f} ms, "
          f"largest {max(moves) if moves else 0:.0f} ms); {tot['kept']} left exactly as played")
    for name, why in skipped:
        print(f"  skipped {name}: {why}")

    if a.preview:
        od = Path(a.preview)
        od.mkdir(parents=True, exist_ok=True)
        after_y = p.render(track, sr=sr)
        n = max(len(before_y), len(after_y))
        click = B.click_track(n, sr, np.arange(0, n / sr, 60.0 / p.tempo), 0, 4, level=0.2)
        for label, yy in (("A (as played)", before_y), ("B (tighter)", after_y)):
            yy = np.pad(yy, (0, n - len(yy)))
            sf.write(str(od / f"{track.safe_name} {label}.wav"), yy, sr, subtype="PCM_24")
            sf.write(str(od / f"{track.safe_name} {label} + click.wav"), yy + click, sr, subtype="PCM_24")
        print(f"  preview (with and without a click) → {od}")

    if not a.apply:
        print("\nnothing written: add --apply \"NEW.rpp\".")
        return

    rpp_edit.save(p, out)
    errs = rpp_edit.check(src, out)
    if errs:
        try:                               # a project that failed its check is not left behind to be opened by mistake
            out.unlink()                   # (and no longer blocks its own name on the next try)
        except OSError:
            pass
        _die("written project failed check (nothing kept):\n  " + "\n  ".join(errs), code=1)
    print(f"  wrote {out} (check passed)")
