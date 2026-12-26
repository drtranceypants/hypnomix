#!/usr/bin/env python3
"""Lower harmonies sitting too low in a REAPER (.rpp) or HypnoDAW (.ardour) project:
propose raising single clips to match the rest of their track.

Runs the same measurement and gentle limits as `hypnomix cliplevel` on a Live set, using the shared
project model's rendered clips (`project/model.py render_clip`). Never touches items under item-volume
or region-gain automation.

Usage:
  hypnomix cliplevel PROJECT.rpp [--names names.json] [--json OUT.json]
  hypnomix cliplevel PROJECT.rpp --apply NEW.rpp --ids cliplevel-1,cliplevel-3
  hypnomix cliplevel SESSION.ardour --apply NEW.ardour --ids cliplevel-1
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

from hypnomix import project as PJ
from hypnomix.project.model import render_clip
from hypnomix.session import cliplevel as CL

MAX_CLIP_GAIN = 15.85        # +24 dB ceiling (same as Live)


def has_item_volume_automation(clip, daw):
    """True when a clip's own item-volume / region-gain envelope is active, so static gain must not touch it."""
    if daw == "ardour":
        return bool(clip.envelope)
    if daw == "reaper" and clip.native is not None:
        for ch in clip.native.chunks("VOLENV"):
            act = ch.line("ACT")
            on = act is None or (len(act.tokens) > 1 and act.tokens[1] != "0")
            if on and ch.lines("PT"):
                return True
    return False


def vocal_roles_project(p, names_json=None):
    """(lead_name, [harmony_names]) from names.json when given, else from the project's track names."""
    if names_json is not None:
        return CL.vocal_roles(names_json)
    from hypnomix.session import names as NM
    lead, harm = None, []
    for t in p.audio_tracks():
        clue = NM.text_clue(t.name)
        if clue == "Lead Vocal" and lead is None:
            lead = t.name
        elif clue in ("Harmony", "Backing Vocal", "Vocal"):
            harm.append(t.name)
    harm = [n for n in harm if n != lead]
    return lead, harm


def _median_pitch(clips_audio, sr):
    """Median F0 (Hz) across a track's rendered clips using librosa.yin, or None when unpitched."""
    import librosa
    segs = [y for y in clips_audio if y is not None and len(y) >= int(0.1 * sr)]
    if not segs:
        return None
    y = np.concatenate(segs).astype(np.float32)
    f0 = librosa.yin(y, fmin=65, fmax=1000, sr=sr)
    ok = f0[np.isfinite(f0) & (f0 > 65) & (f0 < 1000)]
    return float(np.median(ok)) if len(ok) else None


def _fader_db(track):
    return 20 * math.log10(max(1e-6, track.volume))


def _locator(daw, track, clip):
    if daw == "reaper":
        from hypnomix.project import rpp_edit as E
        return E.locator(track, clip)
    from hypnomix.project import ardour_edit as E
    return E.locator(track, clip)


def propose(proj_path, names_json=None, under=4.0, max_raise=6.0, lead_margin=1.5):
    """Measure harmony clips on a .rpp or .ardour project and propose gentle clip-gain raises."""
    from hypnomix.core import dsp
    p = PJ.load(proj_path)
    if p.daw not in ("reaper", "ardour"):
        raise ValueError(f"{Path(proj_path).name}: expected a REAPER (.rpp) or HypnoDAW (.ardour) project")
    lead, harm = vocal_roles_project(p, names_json)
    if len(harm) < 2:
        return [], dict(note="fewer than two harmony tracks: nothing to compare", daw=p.daw)

    sr = p.sample_rate or 44100
    tracks = {t.name: t for t in p.audio_tracks()}
    warn = []

    # Render each harmony track's clips once for both pitch ranking and level measurement
    rendered = {}
    med = {}
    for n in harm:
        t = tracks.get(n)
        if t is None:
            continue
        segs = []
        for c in t.clips:
            if c.muted or c.kind != "audio":
                continue
            seg = render_clip(c, sr, warn, t.name)
            if seg is not None:
                segs.append((c, seg))
        rendered[n] = segs
        med[n] = _median_pitch([s for _, s in segs], sr)

    ranked = sorted([n for n in med if med[n]], key=lambda n: med[n])
    lower = ranked[: max(1, len(ranked) // 2)]

    lead_track = tracks.get(lead) if lead else None
    lead_audio = p.render(lead_track, sr, warn=warn) if lead_track is not None else None
    lead_fader = _fader_db(lead_track) if lead_track is not None else 0.0

    out = []
    for n in lower:
        t = tracks.get(n)
        if t is None:
            continue
        tf = _fader_db(t)
        clips = []
        for c, seg in rendered.get(n, []):
            if len(seg) < sr:
                continue
            lvl = dsp.active_lufs(seg, sr)
            if lvl <= -60:
                continue
            clips.append(dict(
                clip=c,
                a=p.beats_at(c.start) if getattr(p, "follows_a_map", False) else c.start * p.tempo / 60.0,
                b=p.beats_at(c.end) if getattr(p, "follows_a_map", False) else c.end * p.tempo / 60.0,
                start=c.start,
                end=c.end,
                level=lvl + tf,
                automated=has_item_volume_automation(c, p.daw),
            ))
        if len(clips) < 3:
            continue
        for k, cl in enumerate(clips):
            if cl["automated"]:
                continue                                    # never touch items under item-volume automation
            others = [x["level"] for j, x in enumerate(clips) if j != k]
            typical = float(np.median(others))
            gap = typical - cl["level"]
            if gap <= under:
                continue
            raise_db = min(gap, max_raise)
            note = ""
            if lead_audio is not None:
                i0, i1 = max(0, int(cl["start"] * sr)), min(len(lead_audio), int(cl["end"] * sr))
                ls = lead_audio[i0:i1]
                ll = dsp.active_lufs(ls, sr) if len(ls) >= sr else -70.0
                if ll > -60:
                    ll += lead_fader
                    room = (ll - lead_margin) - cl["level"]
                    if room < raise_db:
                        raise_db, note = max(0.0, room), f" (held to {lead_margin:g} dB under the lead there)"
            if raise_db < 1.0:
                continue
            c = cl["clip"]
            sv = abs(c.level)
            if 20 * math.log10(max(sv, 1e-6)) <= -10:      # turned down this far by hand: probably on purpose
                note += (f"; you set this clip's gain to {20 * math.log10(max(sv, 1e-6)):.0f} dB yourself, which looks "
                         "deliberate: ask before raising it")
            loc = _locator(p.daw, t, c)
            out.append(dict(
                track=n,
                clip=loc.get("guid") or f"{c.start:.6f}",
                locator=loc,
                a=cl["a"],
                b=cl["b"],
                level=round(cl["level"], 1),
                typical=round(typical, 1),
                raise_db=round(raise_db, 1),
                note=note,
                new_gain=min(MAX_CLIP_GAIN, sv * 10 ** (raise_db / 20)),
            ))
    return out, dict(lower=lower, lead=lead, daw=p.daw, warnings=warn)


def findings(props):
    """Same finding format and id scheme (`cliplevel-1`, ...) as `cliplevel.findings`."""
    return CL.findings(props)


def apply(src, out, props, fs, want):
    """Write approved clip-gain raises into a NEW .rpp or .ardour file and verify with the matching check."""
    src = Path(src)
    if src.is_dir():
        resolved = PJ.ardour_session(src)
        if resolved is None:
            sys.exit(2)
        src = resolved
    out = Path(out)
    if out.resolve() == src.resolve():
        print("refusing to overwrite the project; give a new file name", file=sys.stderr)
        sys.exit(2)
    if out.resolve().parent != src.resolve().parent:
        print(f"write the new project in the same folder as the original ({src.resolve().parent})", file=sys.stderr)
        sys.exit(2)
    if not want:
        print("say which clips: --ids cliplevel-1,… (none is raised by default)", file=sys.stderr)
        sys.exit(2)

    p = PJ.load(src)
    if p.daw == "reaper":
        from hypnomix.project import rpp_edit as E
        write_gain = E.item_volume
    elif p.daw == "ardour":
        from hypnomix.project import ardour_edit as E
        write_gain = E.region_gain
    else:
        print(f"{src.name}: unsupported project type for cliplevel_project", file=sys.stderr)
        sys.exit(2)

    done = 0
    for f, prop in zip(fs, props):
        if f["id"] not in want:
            continue
        hit = E.locate(p, prop["locator"])
        if hit is None:
            continue
        _, c = hit
        if has_item_volume_automation(c, p.daw):
            continue
        write_gain(c, prop["raise_db"])
        done += 1

    E.save(p, out)
    errs = E.check(src, out)
    if errs:
        try:
            out.unlink()
        except OSError:
            pass
        print(f"{out.name}: structure check failed: {'; '.join(errs)}", file=sys.stderr)
        sys.exit(2)
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix cliplevel", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("--names")
    ap.add_argument("--json")
    ap.add_argument("--under", type=float, default=4.0)
    ap.add_argument("--max-raise", type=float, default=6.0)
    ap.add_argument("--lead-margin", type=float, default=1.5)
    ap.add_argument("--apply", metavar="NEW")
    ap.add_argument("--ids")
    a = ap.parse_args(argv)

    src = Path(a.project)
    props, meta = propose(src, a.names, a.under, a.max_raise, a.lead_margin)
    fs = findings(props)
    print(f"{src.name}: lower harmonies {', '.join(meta.get('lower', [])) or '-'}; {len(fs)} clip(s) sitting too low")
    for f in fs:
        print(f"  {f['id']:<13} {f['track']:<22} {f['where']:<8} {f['fix'].split('. An option')[0]}")
    if a.json:
        Path(a.json).write_text(json.dumps({"tool": "cliplevel", "project": str(src), "findings": fs}, indent=1),
                                encoding="utf-8")
    if a.apply:
        want = {x.strip() for x in (a.ids or "").split(",") if x.strip()}
        done = apply(src, a.apply, props, fs, want)
        print(f"wrote {a.apply}: {done} clip(s) raised")


if __name__ == "__main__":
    main()
