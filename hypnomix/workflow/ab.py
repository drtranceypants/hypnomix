#!/usr/bin/env python3
"""Hear a proposed fix before you approve it: a short before / after pair for every finding that can be
previewed, at matched loudness (the louder one always sounds better, so the pair is level-matched).

  hypnomix ab SCAN_DIR [--ids ID,ID,...] [--pre 2] [--post 4]

Writes SCAN_DIR/ab/<id> A (now).wav and <id> B (fixed).wav, plus ab.json (which pairs exist, and why the
others don't). Nothing in the project or the source audio is changed: the "fixed" version is built in a
temporary copy of the set inside the scan folder that is deleted afterwards. `hypnomix review` puts play buttons on each pair.

What can be previewed without Live or REAPER:
  clip fixes (smooth)     clicks, cuts, spikes, steps: the track is rendered from the set or REAPER project with and
                          without the fix (clip gain, fades and the track's volume automation; no devices)
  vocal tuning (tune)     the rendered vocal against the tuned one, around the first flagged note. Tuning checks the
                          chord under every note first, as `fix` does: it needs the scan's instrumental (scan
                          --backing INSTRUMENTAL.wav) or mix (--ref); without one the pair says to scan again
  repaired recordings     de-hiss, clean-up, de-ess, breaths, prep steps: the file against the repaired copy
  timing nudges           Live: the clip rendered along its warp markers (the markers the nudge writes, one on every
                          onset it holds and one on the hit it moves), stretched with Rubber Band so the pitch stays,
                          the same way before and after, around the nudge (needs Rubber Band: brew install rubberband).
                          Not Live's own warp engine: the timing is exact, the stretched stretch can sound a little
                          different. REAPER: the item rendered along its stretch markers by HypnoMix's own renderer
                          (varispeed per segment: timing is exact, pitch may shift slightly where stretched). A nudge
                          of a MIDI note is refused (the instrument is not rendered offline).
  clip moves (timing)     Live: the clip's track with the parts it was measured against (the other vocal parts, or the
                          loudest band tracks), the clip where it is (A) and where the fix would put it (B); the hits
                          inside the clip are the same in both
  device changes          Live: a change to a Compressor, Glue Compressor, Gate, EQ Eight, Utility, Limiter, Saturator,
                          Delay or Reverb setting (devices, sidechain, distortion fixes): the track played through
                          HypnoMix's MODEL of the device, in the set as it is and with only that fix applied
                          (Saturator, Delay and Reverb are simple approximations). REAPER: a change to a ReaComp
                          setting (devices or sidechain), played through HypnoMix's model of ReaComp. The pair is
                          labelled as a model of the device, not the DAW itself, in ab.json and on the review page.
  masking cuts            the two parts that fight, summed, with and without the cut (a model of an EQ Eight band in
                          Live, or a ReaEQ band in REAPER)
What cannot (said in ab.json and on the review page, with the reason):
  a device with no model  racks, Max for Live devices, real plug-ins (without --plugins), other Live devices
                          (Overdrive, Chorus-Ensemble, Echo…), EQ Eight in L/R or M/S mode, a Gate listening to a
                          sidechain, or REAPER plug-ins other than ReaComp / ReaEQ masking cuts: apply that one fix
                          into a new file (`hypnomix fix ... --approve ID`) and listen in your DAW.
  return tracks, sends    fixes whose effect is on a return track or a send are not rendered.
  organisation fixes      renaming, reordering or stacking tracks: apply into a new file or use `hypnomix abset`.

  --plugins   also play the REAL plug-ins in the chain (VST3 / Audio Units), when pedalboard is installed (see
              `hypnomix plugrender`; no sends, so return tracks can't be previewed). Without it, plug-ins are left
              out of the chain and the pair says so.

Clip, tuning and timing previews are the track on its own, without effects; device previews are the track
through its chain, without sends. Either way a pair shows what the fix does, not the final sound.
"""
from hypnomix.core import atomic
from hypnomix.extras import hint as extra_hint
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

import numpy as np
import soundfile as sf


from hypnomix.workflow import oversight as O

def hx(*args, timeout=3600):
    env = {**os.environ, "HYPNOMIX_ALLOW_TMP_SET": "1"}
    try:
        r = subprocess.run([sys.executable, "-m", "hypnomix.cli", *map(str, args)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:       # a hung step: that one pair is left out and said, the other pairs still go
        return 124, f"hypnomix {args[0] if args else ''} was stopped after {timeout // 60} minutes without finishing (timed out)"
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def safe(s):
    return re.sub(r'[\\/:*?"<>|]', "-", str(s))


NEEDS_BACKING = ("tuning checks the chord under every note first, and this scan has no instrumental to read the chords "
                 "from: scan again with --backing INSTRUMENTAL.wav (the song without the vocals)")


def why_failed(txt, limit=160):
    """The last line a failed command said, as one plain phrase (never the tail of a path cut mid-word). The tune
    command's own advice is about flags `ab` does not have, so that one is turned into what to do here."""
    from hypnomix.workflow.fix import last_line
    if "without checking the chord" in (txt or ""):
        return NEEDS_BACKING
    return last_line(txt, limit) or "the command gave no reason"


def beats_of(where, bpb):
    """'33.3.00' (bar.beat.hundredths) -> beats from the start. None if it is not a bar position."""
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)$", where or "")
    if not m:
        return None
    return (int(m.group(1)) - 1) * bpb + (int(m.group(2)) - 1) + int(m.group(3)) / 100.0


def secs_of(text):
    m = re.match(r"^(\d+):(\d+(?:\.\d+)?)$", str(text or "").strip())
    return int(m.group(1)) * 60 + float(m.group(2)) if m else None


def render_tracks(als, names, sr=44100, sample_als=None):
    """{track name: mono float array} from the set: clip gain, fades, straight warps and the track's VOLUME
    AUTOMATION (relative to its first point), no devices. Returns (audio, seconds per beat, beats per bar)."""
    from hypnomix.session import automation as aa
    from hypnomix.session import render as R
    tree = aa.load(als)
    root, bpb = tree.getroot(), aa.BPB
    spb = 60.0 / float(R.v(root, ".//Tempo/Manual"))
    want = {n for n in names}
    pick = [t for t in root.find(".//Tracks") if t.tag == "AudioTrack" and R.v(t, "./Name/EffectiveName") in want]
    ends = [float(R.v(c, "./CurrentEnd")) for t in pick for c in t.iter("AudioClip")]
    if not ends:
        return {}, spb, bpb
    n = int((max(ends) + 4) * spb * sr)
    out, warn = {}, []
    for t in pick:
        name = R.v(t, "./Name/EffectiveName")
        y = R.render_track(t, str(sample_als or als), spb, n, sr, None, 0, warn)
        envs, _ = aa.envelopes(t)
        vol = next((env for lab, env, _ in envs if lab == "Volume"), None)
        if vol is not None:
            try:
                _, pts = aa.events(vol)
            except ValueError:
                pts = []
            if len(pts) > 1:
                step = int(sr * 0.005)
                tb = np.arange(0, n, step) / sr / spb
                g = np.array([aa.value_at(pts, b) for b in tb])
                base = pts[0][1] or 1.0
                y = y * np.interp(np.arange(n), np.arange(0, n, step), g / base)
        out[name] = y
    return out, spb, bpb


def cut(y, sr, centre_s, pre, post):
    a, b = max(0, int((centre_s - pre) * sr)), min(len(y), int((centre_s + post) * sr))
    seg = np.array(y[a:b], dtype=np.float32)
    k = min(len(seg) // 2, int(0.01 * sr))
    if k:
        ramp = np.linspace(0, 1, k, dtype=np.float32)
        if seg.ndim > 1:
            ramp = ramp[:, None]
        seg[:k] *= ramp
        seg[-k:] *= ramp[::-1]
    return seg


def rms_db(x):
    return 10 * np.log10(float(np.mean(np.square(x))) + 1e-12)


def write_pair(od, fid, a, b, sr, note="", model=False):
    """Level-match B to A (at most 3 dB, so a fix that IS a level change still sounds like one)."""
    from hypnomix.core import dsp
    g = float(np.clip(rms_db(a) - rms_db(b), -3, 3)) if len(a) and len(b) else 0.0
    b = b * 10 ** (g / 20)
    a64 = np.asarray(a, dtype=np.float64)
    b64 = np.asarray(b, dtype=np.float64)
    tp_a = dsp.true_peak(a64[:, None] if a64.ndim == 1 else a64, sr) if a64.size and np.any(a64) else -120.0
    tp_b = dsp.true_peak(b64[:, None] if b64.ndim == 1 else b64, sr) if b64.size and np.any(b64) else -120.0
    tp = max(tp_a, tp_b)
    if tp > -1.02:  # both down together to <= -1 dBTP, so the comparison stays fair and never clips
        scale = float(10.0 ** ((-1.02 - tp) / 20.0))
        a, b = a * scale, b * scale
    fa, fb = od / f"{safe(fid)} A (now).wav", od / f"{safe(fid)} B (fixed).wav"
    sf.write(str(fa), a, sr, subtype="PCM_24")
    sf.write(str(fb), b, sr, subtype="PCM_24")
    changed = float(np.max(np.abs(a[: len(b)] - b[: len(a)]))) if len(a) and len(b) else 0.0
    row = dict(a=fa.name, b=fb.name, matched_db=round(g, 1), seconds=round(len(a) / sr, 1), note=note)
    if model:
        row["model"] = True                  # played through hypnomix's model of the device: the review page says so
    if changed < 1e-4:
        row["note"] = (note + " " if note else "") + "the two files measure the same here: the fix may fall outside this window"
    return row


def loud_start(y, sr):
    """Seconds where the performance starts (first block within 30 dB of the loudest)."""
    m = y.mean(1) if y.ndim > 1 else y
    blk = int(sr * 0.05)
    n = len(m) // blk
    if not n:
        return 0.0
    db = 10 * np.log10((m[: n * blk] ** 2).reshape(n, blk).mean(1) + 1e-12)
    on = np.flatnonzero(db > db.max() - 30)
    return float(on[0] * 0.05) if len(on) else 0.0


def loud_start_file(path, block_s=0.05):
    """loud_start() of a file, read a few seconds at a time: a long stem is never held in memory whole."""
    with sf.SoundFile(str(path)) as fh:
        sr = fh.samplerate
        blk = int(sr * block_s)
        if blk <= 0:
            return 0.0
        e, rest = [], np.zeros(0, np.float32)
        for y in fh.blocks(blocksize=blk * 200, dtype="float32", always_2d=True):
            m = np.concatenate([rest, y.mean(1)])
            n = len(m) // blk
            if n:
                e.append((m[: n * blk].astype(np.float64) ** 2).reshape(n, blk).mean(1))
            rest = m[n * blk:]
    if not e:
        return 0.0
    db = 10 * np.log10(np.concatenate(e) + 1e-12)
    on = np.flatnonzero(db > db.max() - 30)
    return float(on[0] * block_s) if len(on) else 0.0


def cut_file(path, centre_s, pre, post):
    """cut() of a file: only the frames around the spot are read. Returns (samples [frames, channels], rate)."""
    with sf.SoundFile(str(path)) as fh:
        sr = fh.samplerate
        a = max(0, int((centre_s - pre) * sr))
        b = min(fh.frames, int((centre_s + post) * sr))
        fh.seek(min(a, fh.frames))
        y = fh.read(max(0, b - a), dtype="float32", always_2d=True)
    return cut(y, sr, centre_s - a / sr, centre_s - a / sr, post), sr


def stale(scan, orig):
    """True when the set was saved again after the scan: ids from the scan may point at something else now."""
    was = scan.get("set_mtime")
    return bool(was and orig is not None and orig.exists() and abs(orig.stat().st_mtime - was) > 1)


def amount_for(sd, f):
    """The amount (1-100) a preview is made at: the one recorded with the finding's decision, else where its slider
    starts (the saved preference for timing and tuning). 0 would be no fix at all, so a preview is never made at 0."""
    dec = O.load_decisions(sd)            # a list or a cut-off file: no decisions, never a crash
    return max(1, O.effective_amount(f, dec.get(f["id"])))


def timing_args(sd, orig, tmp, ids, unroll, amount=100):
    """The `timing` command that writes only these nudges into tmp, with the options the scan used."""
    tj = sd / "raw" / "timing.json"
    d = atomic.load_json(tj, {}) or {}
    args = ["timing", orig, "--apply", tmp, "--ids", ",".join(ids), "--list", "0"] + O.amount_flags("timing", amount)
    for t in d.get("tracks", []):
        args += ["--track", t]
    for flag, key in (("--melodic", "melodic"), ("--bass", "bass"), ("--drums", "drums")):
        for t in d.get(key, []):
            args += [flag, t]
    if unroll:
        args += ["--unroll-loops"]
    if d.get("clips"):                              # the scan also looked at whole clips: same options, so the ids match
        args += ["--clips"] + [x for t in d.get("vocals", []) for x in ("--vocal", t)]
    return args


def preview_timing(tm, orig, scan, sd, pre, post, manifest, sr):
    """Pairs for timing nudges: the clip rendered along its warp markers with and without the nudges. Every nudge
    is applied in ONE temporary set (they sit far apart; when two fall into one window the note says so)."""
    from hypnomix.session import render as R
    todo = []
    for f in tm:
        if "MIDI note" in (f.get("problem") or ""):
            manifest[f["id"]] = dict(note="no offline preview: this moves a MIDI note, and the instrument that plays it "
                                          "is not rendered offline. Apply this one fix into a new set (fix --approve) "
                                          "and listen in Live.")
        else:
            todo.append(f)
    if not todo:
        return
    why = None
    if not shutil.which("rubberband"):
        why = ("no offline preview: nudges are heard by stretching the clip along its warp markers with Rubber Band, "
               "which is not installed (brew install rubberband)")
    elif stale(scan, orig):
        why = "no preview: the set was saved again after the scan, so its ids may point at something else: re-scan"
    if why:
        for f in todo:
            manifest[f["id"]] = dict(note=why)
        return
    groups = {}
    for f in todo:                                  # one pass per amount: most findings share one
        groups.setdefault(amount_for(sd, f), []).append(f)
    for amt, part in sorted(groups.items()):
        _preview_timing_at(part, amt, orig, sd, pre, post, manifest, sr)


def _preview_timing_at(todo, amt, orig, sd, pre, post, manifest, sr):
    """One temporary set, in the scan's own folder, with these nudges at this amount (it removes itself)."""
    from hypnomix.session import render as R
    od = od_of(sd)
    od.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=od, prefix="hypnomix-ab-tmp-") as td:
        tmp = Path(td) / f"{orig.stem} (ab preview timing).als"
        code, txt = hx(*timing_args(sd, orig, tmp, [f["id"] for f in todo], any(f.get("unroll") for f in todo), amt))
        if code != 0 or not tmp.exists():
            for f in todo:
                manifest[f["id"]] = dict(note="preview failed: the nudges could not be built (" + why_failed(txt, 120) + ")")
            return
        names = sorted({f["track"] for f in todo})
        print(f"rendering {len(names)} track(s) along their warp markers with and without {len(todo)} nudge(s) …")
        R.WARP_TIMEMAP[0] = True
        try:
            before, spb, bpb = render_tracks(orig, names, sr)
            after, _, _ = render_tracks(tmp, names, sr, sample_als=orig)
        finally:
            R.WARP_TIMEMAP[0] = False
    for f in todo:
        b = beats_of(f.get("where"), bpb)
        y0, y1 = before.get(f["track"]), after.get(f["track"])
        if b is None or y0 is None or y1 is None:
            manifest[f["id"]] = dict(note="no preview: the spot or the track could not be rendered")
            continue
        if not np.any(y0):
            manifest[f["id"]] = dict(note="no preview: the track's audio file could not be read (moved or missing?)")
            continue
        t = b * spb
        near = [g["id"] for g in todo if g is not f and g["track"] == f["track"]
                and abs((beats_of(g.get("where"), bpb) or -1e9) * spb - t) < pre + post]
        note = ("the track alone, no effects; the clip is stretched along its warp markers with Rubber Band (pitch kept), "
                "the same way in A and B: the timing is exact, Live's own warp engine may sound a little different")
        if amt < 100:
            note += f"; made at your amount, {amt}% of the proposed nudge"
        if near:
            note += f"; the nudge(s) {', '.join(near)} on this track also fall in this window and are in B too"
        manifest[f["id"]] = write_pair(od_of(sd), f["id"], cut(y0, sr, t, pre, post), cut(y1, sr, t, pre, post), sr, note)


def preview_clips(cm, orig, scan, sd, pre, post, manifest, sr):
    """Pairs for clip placement: the clip's track together with the tracks it is measured against, with the clip where it
    is (A) and where the fix would put it (B), at the person's amount. The hits inside the clip are the same in both."""
    if stale(scan, orig):
        for f in cm:
            manifest[f["id"]] = dict(note="no preview: the set was saved again after the scan, so its ids may point at "
                                          "something else: re-scan")
        return
    groups = {}
    for f in cm:
        groups.setdefault(amount_for(sd, f), []).append(f)
    od = od_of(sd)
    od.mkdir(parents=True, exist_ok=True)
    for amt, todo in sorted(groups.items()):
        with tempfile.TemporaryDirectory(dir=od, prefix="hypnomix-ab-tmp-") as td:
            tmp = Path(td) / f"{orig.stem} (ab preview clips).als"
            code, txt = hx(*timing_args(sd, orig, tmp, [f["id"] for f in todo], False, amt))
            if code != 0 or not tmp.exists():
                for f in todo:
                    manifest[f["id"]] = dict(note="preview failed: the clip move could not be built (" + why_failed(txt, 120) + ")")
                continue
            names = sorted({n for f in todo for n in [f["track"]] + list(f.get("ref_tracks") or [])})
            print(f"rendering {len(names)} track(s) with and without {len(todo)} clip move(s) …")
            before, spb, bpb = render_tracks(orig, names, sr)
            after, _, _ = render_tracks(tmp, names, sr, sample_als=orig)
        for f in todo:
            b = beats_of(f.get("where"), bpb)
            keep = [n for n in [f["track"]] + list(f.get("ref_tracks") or []) if n in before and n in after]
            if b is None or f["track"] not in keep:
                manifest[f["id"]] = dict(note="no preview: the spot or the track could not be rendered")
                continue
            n_ = min(min(len(before[k]), len(after[k])) for k in keep)
            y0 = sum(before[k][:n_] for k in keep)
            y1 = sum(after[k][:n_] for k in keep)
            t = (b + 4.0) * spb                      # a bar into the clip, where there is something to hear
            note = (f"{f['track']} together with {', '.join(f.get('ref_tracks') or []) or 'nothing else'}, no effects: the "
                    "clip where it is now (A) and moved part of the way (B); the hits inside it are the same in both")
            if amt < 100:
                note += f"; made at your amount, {amt}% of the proposed move"
            manifest[f["id"]] = write_pair(od, f["id"], cut(y0, sr, t, pre, post), cut(y1, sr, t, pre, post), sr, note)


def od_of(sd):
    return Path(sd) / "ab"


def preview_masking(mk, orig, scan, pre, post, manifest, sd, sr):
    """Pairs for masking cuts: the part that gives way and the part that keeps the band, summed, with and without
    the cut (a bell on the giving part, from HypnoMix's model of an EQ Eight band)."""
    from scipy.signal import lfilter
    from hypnomix.session import devmodel, plugrender as PR
    if stale(scan, orig):
        for f in mk:
            manifest[f["id"]] = dict(note="no preview: the set was saved again after the scan: re-scan")
        return
    names = sorted({n for f in mk for n in (f["track"], f["eq"].get("keep")) if n})
    print(f"rendering {len(names)} track(s) with and without {len(mk)} cut(s) …")
    y, spb, bpb = render_tracks(orig, names, sr)
    for f in mk:
        e = f["eq"]
        g, k = y.get(f["track"]), y.get(e.get("keep"))
        if g is None or k is None:
            manifest[f["id"]] = dict(note="no preview: one of the two parts could not be rendered")
            continue
        n = min(len(g), len(k))
        b_, a_ = devmodel._biquad(3, sr, e["freq"], e["gain_db"], e["q"])
        before = g[:n] + k[:n]
        after = lfilter(b_, a_, g[:n]) + k[:n]
        t = PR.loudest_at(np.minimum(np.abs(g[:n]), np.abs(k[:n])), sr, pre + post)   # where both play
        manifest[f["id"]] = write_pair(od_of(sd), f["id"], cut(before, sr, t, pre, post), cut(after, sr, t, pre, post), sr,
                                       f"'{f['track']}' and '{e.get('keep')}' together, without effects: a model of an EQ "
                                       f"Eight band ({e['gain_db']:+.1f} dB at {e['freq']:.0f} Hz, Q {e['q']:g}) on "
                                       f"'{f['track']}', not Live itself; centred where both play", model=True)


def render_reaper_tracks(rpp_path, names, sr=44100, media_dir=None):
    """{track name: mono float array} from a REAPER .rpp: clip/take gain, fades, stretch markers and the track's
    VOLUME AUTOMATION, no devices. Returns (audio, project)."""
    from hypnomix.project import reaper as RP
    from hypnomix.project.model import envelope_at
    p = RP.read(rpp_path, media_dir=media_dir)
    want = set(names)
    out, warn = {}, []
    length = p.end()
    for tr in p.tracks:
        if tr.name not in want or tr.kind != "audio":
            continue
        y = p.render(tr, sr=sr, length=length, warn=warn)
        env = tr.envelopes.get("Volume")
        if env:
            y = y * envelope_at(env, np.arange(len(y)) / sr, "Volume" in getattr(tr, "fader_envelopes", ()))
        out[tr.name] = y
    return out, p


def reaper_time_s(f, p):
    """Timestamp in seconds for a REAPER finding, from its edit payload or 'where' text."""
    ed = f.get("edit") or {}
    if "t" in ed:
        return float(ed["t"])
    if "t0" in ed:
        return float(ed["t0"])
    # the spot itself before the item's start: a fade-out or a timing nudge sits well after where its item starts
    where = str(f.get("where") or "")
    m = re.search(r"\((\d+(?:\.\d+)?)\s*s\)", where)
    if m:
        return float(m.group(1))
    tg = (ed.get("targets") or [None])[0]
    if isinstance(tg, (list, tuple)) and tg and isinstance(tg[0], dict):   # edges: [item locator, "in" / "out", ...]
        from hypnomix.project.rpp_edit import locate
        try:
            hit = locate(p, tg[0])
        except Exception:
            hit = None
        if hit is not None:
            return float(hit[1].end if len(tg) > 1 and tg[1] == "out" else hit[1].start)
        if "start" in tg[0]:
            return float(tg[0]["start"])
    if ed.get("op") == "timing":            # a nudge's bar.beat counts four quarter notes a bar, whatever the meter
        from hypnomix.session.timing import BPB as bpb
    else:
        bpb = p.beats_per_bar
    b = beats_of(where.split()[0] if where else "", bpb)
    if b is not None and p.tempo:
        return b * 60.0 / float(p.tempo)
    if "item" in ed and isinstance(ed["item"], dict) and "start" in ed["item"]:
        return float(ed["item"]["start"])
    if ed.get("targets") and isinstance(ed["targets"][0], dict) and "start" in ed["targets"][0]:
        return float(ed["targets"][0]["start"])
    return None


def preview_reaper(findings, orig, scan, sd, pre, post, manifest, sr):
    """Build level-matched before/after pairs for supported findings from a REAPER .rpp scan, using HypnoMix's
    own renderer in temporary copies inside the scan folder. Returns the set of finding ids handled."""
    from scipy.signal import lfilter
    from hypnomix.project import reaper as RP, rpp_edit as RE
    from hypnomix.session import devmodel, plugrender as PR
    from hypnomix.workflow import fix_project as FP, sidechain_project as SCP, timing_project as TP

    od = od_of(sd)
    od.mkdir(parents=True, exist_ok=True)
    dec = O.load_decisions(sd)            # a list or a cut-off file: no decisions, never a crash
    done = set()

    # ---- clip fixes (fade, cut, dip, edges): one temporary .rpp with all clip fixes applied
    clips = [f for f in findings if f.get("applies") == "set"
             and (f.get("edit") or {}).get("op") in ("fade", "cut", "dip", "edges")]
    if clips:
        if stale(scan, orig):
            for f in clips:
                manifest[f["id"]] = dict(note="no preview: the project was saved again after the scan, so its ids may "
                                              "point at something else: re-scan")
                done.add(f["id"])
        else:
            with tempfile.TemporaryDirectory(dir=od, prefix="hypnomix-ab-tmp-") as td:
                tmp = Path(td) / f"{orig.stem} (ab preview).rpp"
                p = RP.read(orig)
                log, failed, skipped = [], [], []
                applied = set(FP.apply_edits(p, clips, dec, log, failed, skipped))
                skip_why = {f["id"]: why for f, why in skipped}
                fail_why = {x.split(":", 1)[0].strip(): x.split(":", 1)[1].strip() for x in failed if ":" in x}
                if applied:
                    RE.save(p, tmp)
                    names = sorted({f["track"] for f in clips if f["id"] in applied and f.get("track")})
                    print(f"rendering {len(names)} track(s) with and without {len(applied)} clip fix(es) …")
                    before, pb = render_reaper_tracks(orig, names, sr)
                    after, _ = render_reaper_tracks(tmp, names, sr, media_dir=orig.parent)
                else:
                    before, after, pb = {}, {}, p
                for f in clips:
                    fid = f["id"]
                    done.add(fid)
                    if fid in skip_why:
                        manifest[fid] = dict(note="no preview: " + skip_why[fid])
                        continue
                    if fid in fail_why:
                        manifest[fid] = dict(note="preview failed: " + fail_why[fid])
                        continue
                    if fid not in applied:
                        manifest[fid] = dict(note="preview failed: the fix could not be built")
                        continue
                    t = reaper_time_s(f, pb)
                    y0, y1 = before.get(f.get("track")), after.get(f.get("track"))
                    if t is None or y0 is None or y1 is None:
                        manifest[fid] = dict(note="no preview: the spot or the track could not be rendered")
                        continue
                    manifest[fid] = write_pair(od, fid, cut(y0, sr, t, pre, post), cut(y1, sr, t, pre, post), sr,
                                               "the track alone, no effects")

    # ---- timing nudges: stretch markers rendered by HypnoMix's own renderer
    tm = [f for f in findings if f.get("applies") == "set" and (f.get("edit") or {}).get("op") == "timing"]
    if tm:
        if stale(scan, orig):
            for f in tm:
                manifest[f["id"]] = dict(note="no preview: the project was saved again after the scan, so its ids may "
                                              "point at something else: re-scan")
                done.add(f["id"])
        else:
            groups = {}
            for f in tm:
                groups.setdefault(amount_for(sd, f), []).append(f)
            for amt, part in sorted(groups.items()):
                with tempfile.TemporaryDirectory(dir=od, prefix="hypnomix-ab-tmp-") as td:
                    tmp = Path(td) / f"{orig.stem} (ab preview timing).rpp"
                    p = RP.read(orig)
                    scaled = [(f, {**f["edit"], "move": float(f["edit"]["move"]) * amt / 100.0}) for f in part]
                    ok_ids, skip = TP.apply(p, scaled)
                    applied = set(ok_ids)
                    skip_why = {f["id"]: why for f, why in skip}
                    if applied:
                        RE.save(p, tmp)
                        names = sorted({f["track"] for f in part if f["id"] in applied and f.get("track")})
                        print(f"rendering {len(names)} track(s) along their stretch markers with and without "
                              f"{len(applied)} nudge(s) …")
                        before, pb = render_reaper_tracks(orig, names, sr)
                        after, _ = render_reaper_tracks(tmp, names, sr, media_dir=orig.parent)
                    else:
                        before, after, pb = {}, {}, p
                    for f in part:
                        fid = f["id"]
                        done.add(fid)
                        if fid in skip_why:
                            manifest[fid] = dict(note="no preview: " + skip_why[fid])
                            continue
                        if fid not in applied:
                            manifest[fid] = dict(note="preview failed: the nudge could not be built")
                            continue
                        t = reaper_time_s(f, pb)
                        y0, y1 = before.get(f.get("track")), after.get(f.get("track"))
                        if t is None or y0 is None or y1 is None:
                            manifest[fid] = dict(note="no preview: the spot or the track could not be rendered")
                            continue
                        if not np.any(y0):
                            manifest[fid] = dict(note="no preview: the track's audio file could not be read (moved or missing?)")
                            continue
                        near = [g["id"] for g in part if g is not f and g["id"] in applied
                                and g.get("track") == f.get("track")
                                and abs((reaper_time_s(g, pb) or -1e9) - t) < pre + post]
                        note = ("the track alone, no effects; stretched along its stretch markers (varispeed per "
                                "segment: timing is exact, pitch may shift slightly where stretched)")
                        if amt < 100:
                            note += f"; made at your amount, {amt}% of the proposed nudge"
                        if near:
                            note += f"; the nudge(s) {', '.join(near)} on this track also fall in this window and are in B too"
                        manifest[fid] = write_pair(od, fid, cut(y0, sr, t, pre, post), cut(y1, sr, t, pre, post), sr, note)

    # ---- device changes with a model: ReaComp (devices and sidechain)
    devs = [f for f in findings if f.get("applies") == "set"
            and (f.get("edit") or {}).get("op") in ("reacomp", "sidechain")]
    if devs:
        if stale(scan, orig):
            for f in devs:
                manifest[f["id"]] = dict(note="no preview: the project was saved again after the scan, so its ids may "
                                              "point at something else: re-scan")
                done.add(f["id"])
        else:
            for f in devs:
                fid = f["id"]
                done.add(fid)
                ed = f["edit"]
                with tempfile.TemporaryDirectory(dir=od, prefix="hypnomix-ab-tmp-") as td:
                    tmp = Path(td) / f"{orig.stem} (ab preview {safe(fid)}).rpp"
                    p_before = RP.read(orig)
                    p_after = RP.read(orig)
                    log, failed, skipped = [], [], []
                    applied = FP.apply_edits(p_after, [f], dec, log, failed, skipped)
                    if skipped:
                        manifest[fid] = dict(note="no preview: " + skipped[0][1])
                        continue
                    if failed or fid not in applied:
                        manifest[fid] = dict(note="preview failed: " + (failed[0] if failed else "the fix could not be built"))
                        continue
                    RE.save(p_after, tmp)
                    p_after = RP.read(tmp, media_dir=orig.parent)
                    tname = ed.get("track") or f.get("track")
                    tr0 = next((t for t in p_before.tracks if t.name == tname), None)
                    tr1 = next((t for t in p_after.tracks if t.name == tname), None)
                    fx_idx = ed.get("fx")
                    if tr0 is None or tr1 is None or fx_idx is None or fx_idx >= len(tr0.devices) or fx_idx >= len(tr1.devices):
                        manifest[fid] = dict(note="no preview: the track or ReaComp could not be found in the project")
                        continue
                    try:
                        c0 = SCP.settings(SCP.State(tr0.devices[fx_idx].native).vals)
                        c1 = SCP.settings(SCP.State(tr1.devices[fx_idx].native).vals)
                    except Exception as e:
                        manifest[fid] = dict(note=f"no preview: could not read ReaComp settings ({e})")
                        continue
                    tracks_audio, _ = render_reaper_tracks(orig, [tname], sr)
                    x = tracks_audio.get(tname)
                    if x is None or not np.any(x):
                        manifest[fid] = dict(note="no preview: the track's audio could not be rendered")
                        continue
                    if ed["op"] == "sidechain":
                        sc_hit = next((s for s in SCP.find(p_before)
                                       if s["track"].name == tname and s["fx"] == fx_idx), None)
                        if sc_hit is None or not sc_hit.get("sources"):
                            manifest[fid] = dict(note="no preview: the sidechain key track could not be found")
                            continue
                        det = np.zeros(len(x), dtype=float)
                        length = p_before.end()
                        for src_tr, vol, post_fader in sc_hit["sources"]:
                            sy = SCP.source_audio(p_before, src_tr, length)
                            if sy is None:
                                continue
                            g = vol * (src_tr.volume if post_fader else 1.0)
                            n = min(len(det), len(sy))
                            det[:n] += sy[:n] * g
                        if not np.any(det):
                            manifest[fid] = dict(note="no preview: the sidechain key track is silent")
                            continue
                    else:
                        det = x
                    print(f"rendering {tname} through HypnoMix's model of ReaComp for {fid} …")
                    before = x * PR._comp_gain(det, sr, c0)
                    after = x * PR._comp_gain(det, sr, c1)
                    t = PR.loudest_at(before, sr, pre + post)
                    note = (f"'{tname}' through HypnoMix's model of ReaComp, not REAPER itself; "
                            f"other plug-ins and sends are left out")
                    manifest[fid] = write_pair(od, fid, cut(before, sr, t, pre, post), cut(after, sr, t, pre, post),
                                               sr, note, model=True)

    # ---- masking cuts: the two parts summed, with and without a model of the ReaEQ band
    mk = [f for f in findings if f["tool"] == "masking" and f.get("eq") and f.get("applies") == "set"]
    if mk:
        if stale(scan, orig):
            for f in mk:
                manifest[f["id"]] = dict(note="no preview: the project was saved again after the scan: re-scan")
                done.add(f["id"])
        else:
            names = sorted({n for f in mk for n in (f["track"], f["eq"].get("keep")) if n})
            print(f"rendering {len(names)} track(s) with and without {len(mk)} cut(s) …")
            y, _ = render_reaper_tracks(orig, names, sr)
            for f in mk:
                fid = f["id"]
                done.add(fid)
                e = f["eq"]
                g, k = y.get(f["track"]), y.get(e.get("keep"))
                if g is None or k is None:
                    manifest[fid] = dict(note="no preview: one of the two parts could not be rendered")
                    continue
                share = max(O.amount_of(dec.get(fid)), 1) / 100.0
                n = min(len(g), len(k))
                b_, a_ = devmodel._biquad(3, sr, e["freq"], e["gain_db"] * share, e["q"])
                before = g[:n] + k[:n]
                after = lfilter(b_, a_, g[:n]) + k[:n]
                t = PR.loudest_at(np.minimum(np.abs(g[:n]), np.abs(k[:n])), sr, pre + post)
                manifest[fid] = write_pair(od, fid, cut(before, sr, t, pre, post), cut(after, sr, t, pre, post), sr,
                                           f"'{f['track']}' and '{e.get('keep')}' together, without effects: a model of "
                                           f"a ReaEQ band ({e['gain_db'] * share:+.1f} dB at {e['freq']:.0f} Hz, "
                                           f"Q {e['q']:g}) on '{f['track']}', not REAPER itself; centred where both play",
                                           model=True)

    return done


def main():
    ap = argparse.ArgumentParser(prog="hypnomix ab", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scan_dir")
    ap.add_argument("--ids", default="", help="only these finding ids (default: every finding that changes something)")
    ap.add_argument("--pre", type=float, default=2.0, help="seconds before the spot (default 2)")
    ap.add_argument("--post", type=float, default=4.0, help="seconds after the spot (default 4)")
    ap.add_argument("--plugins", action="store_true",
                    help="also preview device changes through the track's plug-in chain (needs pedalboard)")
    a = ap.parse_args()
    sd = Path(a.scan_dir)
    if not sd.exists():
        sys.exit(f"{sd}: no such folder (looked in {Path.cwd()}): give the scan folder `hypnomix scan` wrote")
    data = atomic.load_json(sd / "findings.json", None)            # a cut-off file falls back to findings.json.bak
    if not isinstance(data, dict) or "findings" not in data:
        sys.exit(f"{sd / 'findings.json'} could not be read: scan again (or `hypnomix scan --merge {sd}`)")
    scan = atomic.load_json(sd / "scan.json", {}) or {}
    want = {x.strip() for x in a.ids.split(",") if x.strip()}
    unknown = sorted(want - {f.get("id") for f in data["findings"]})
    if unknown:                                    # the same wording as `fix --approve`
        sys.exit(f"unknown ids: {', '.join(unknown)}")
    findings = [f for f in data["findings"] if f.get("applies") in ("set", "audio") and (not want or f["id"] in want)]
    od = sd / "ab"
    od.mkdir(exist_ok=True)
    mp = od / "ab.json"
    from hypnomix.session import plugrender as PR
    manifest = atomic.load_json(mp, {}) or {}
    if not isinstance(manifest, dict):      # not a manifest (replaced by hand): started again
        manifest = {}
    folder = scan.get("mode") == "folder"
    orig = Path(data["set"]) if data.get("set") and not folder else None
    sr = 44100

    # ---- clip fixes: one temporary set with every smooth fix, rendered once
    live_set = bool(orig and orig.exists() and orig.suffix.lower() == ".als")
    reaper_proj = bool(orig and orig.exists() and orig.suffix.lower() == ".rpp")
    sm = [f for f in findings if f["tool"] == "smooth" and f.get("applies") == "set"]
    if sm and live_set:
        with tempfile.TemporaryDirectory(dir=od, prefix="hypnomix-ab-tmp-") as td:
            tmp = Path(td) / f"{orig.stem} (ab preview).als"
            ids = sorted({i for f in sm for i in (f.get("ids") or [f["id"]])})
            code, txt = hx("smooth", orig, "--apply", tmp, "--ids", ",".join(ids))
            if code != 0 or not tmp.exists():
                for f in sm:
                    manifest[f["id"]] = dict(note="preview failed: the fix could not be built (" + why_failed(txt, 120) + ")")
            else:
                names = sorted({f["track"] for f in sm})
                print(f"rendering {len(names)} track(s) with and without {len(sm)} clip fix(es) …")
                before, spb, bpb = render_tracks(orig, names, sr)
                after, _, _ = render_tracks(tmp, names, sr, sample_als=orig)
                for f in sm:
                    b = beats_of(f.get("where"), bpb)
                    if b is None or f["track"] not in before or f["track"] not in after:
                        manifest[f["id"]] = dict(note="no preview: the spot or the track could not be rendered")
                        continue
                    t = b * spb
                    manifest[f["id"]] = write_pair(od, f["id"], cut(before[f["track"]], sr, t, a.pre, a.post),
                                                   cut(after[f["track"]], sr, t, a.pre, a.post), sr,
                                                   "the track alone, no effects")

    # ---- REAPER projects: clip fixes, timing nudges, ReaComp device/sidechain changes, masking cuts
    done = set()
    if reaper_proj:
        done |= preview_reaper(findings, orig, scan, sd, a.pre, a.post, manifest, sr)

    # ---- device changes: the track through hypnomix's MODELS of Live's devices (and, with --plugins, real plug-ins)
    dev = [f for f in findings if f["tool"] in PR.DEVICE_TOOLS and f.get("applies") == "set"]
    if dev and live_set and a.plugins and not PR.have_pedalboard():
        print(f"--plugins: pedalboard is not installed ({extra_hint('plugins')}): real plug-ins are left out of the chain")
    if dev and live_set:
        cache = {}
        for f in dev:
            if stale(scan, orig):
                manifest[f["id"]] = dict(note="no preview: the set was saved again after the scan, so its ids may point "
                                              "at something else: re-scan")
                done.add(f["id"])
                continue
            print(f"rendering {f.get('host') or f.get('track')} through its chain for {f['id']} …")
            r = PR.device_preview(f, orig, scan, sd, sr, hx, cache, plugins=a.plugins)
            if r.get("before") is None:
                manifest[f["id"]] = dict(note=r["note"])
            else:
                t = PR.loudest_at(r["before"], sr, a.pre + a.post)
                manifest[f["id"]] = write_pair(od, f["id"], cut(r["before"], sr, t, a.pre, a.post),
                                               cut(r["after"], sr, t, a.pre, a.post), sr, r["note"], model=r["model"])
            done.add(f["id"])

    # ---- timing nudges: the clip rendered along its warp markers, with and without the nudges
    tm = [f for f in findings if f["tool"] == "timing" and f.get("applies") == "set"
          and not str(f.get("kind", "")).startswith("clip-")]
    if tm and live_set:
        preview_timing(tm, orig, scan, sd, a.pre, a.post, manifest, sr)
        done |= {f["id"] for f in tm}
    cm = [f for f in findings if f["tool"] == "timing" and f.get("applies") == "set"
          and str(f.get("kind", "")).startswith("clip-")]
    if cm and live_set:
        preview_clips(cm, orig, scan, sd, a.pre, a.post, manifest, sr)
        done |= {f["id"] for f in cm}

    # ---- masking cuts: the two parts together, with and without the cut
    mk = [f for f in findings if f["tool"] == "masking" and f.get("eq") and f.get("applies") == "set"]
    if mk and live_set:
        preview_masking(mk, orig, scan, a.pre, a.post, manifest, sd, sr)
        done |= {f["id"] for f in mk}

    # ---- everything else
    for f in findings:
        fid = f["id"]
        try:
            if (f["tool"] == "smooth" and fid in manifest) or fid in done:
                continue
            if f.get("plan"):
                manifest[fid] = dict(note="no single preview: approve the moves you want, apply, then compare the result "
                                          "file with the original")
                continue
            if f.get("run"):
                with tempfile.TemporaryDirectory(prefix="hypnomix-work-") as td:
                    code, txt = hx(*[str(x).replace("{out}", td) for x in f["run"]])
                    made = sorted(Path(td).glob("*.wav"), key=lambda p: p.stat().st_mtime)
                    src = next((Path(x) for x in f["run"][1:] if Path(str(x)).is_file()), None)
                    if code != 0 or not made or src is None:
                        manifest[fid] = dict(note="preview failed: " + (why_failed(txt) if code != 0 else
                                             "the recording is gone (moved?)" if src is None else "the tool wrote no file"))
                        continue
                    t = loud_start_file(src)          # only the seconds that are played are read, never two whole stems
                    ya, sra = cut_file(src, t, min(a.pre + 2, 4), a.post + 4)
                    yb, srb = cut_file(made[-1], t, min(a.pre + 2, 4), a.post + 4)
                    if srb != sra:
                        manifest[fid] = dict(note=f"no preview: the repaired file is {srb} Hz and the recording {sra} Hz")
                        continue
                    if yb.shape[1] != ya.shape[1]:
                        ya, yb = ya.mean(1, keepdims=True), yb.mean(1, keepdims=True)
                    manifest[fid] = write_pair(od, fid, ya, yb, sra)
                continue
            if f["tool"] == "tune" and orig:
                rendered = sd / "raw" / "renders" / f"{safe(f['track'])}.wav"
                key = scan.get("key") or f.get("key")
                if not rendered.exists() or not key:
                    manifest[fid] = dict(note="no preview: the rendered vocal or the key is missing")
                    continue
                backing = scan.get("backing")             # the chord check `fix` makes: the instrumental, else the mix
                if not backing and not scan.get("ref"):
                    manifest[fid] = dict(note="no preview: " + NEEDS_BACKING)
                    continue
                with tempfile.TemporaryDirectory(prefix="hypnomix-work-") as td:
                    dest = Path(td) / "tuned.wav"
                    amt = amount_for(sd, f)
                    args = ["tune", rendered, dest, "--key", key] + O.amount_flags("tune", amt)
                    if backing:
                        args += ["--chords", backing]
                    if scan.get("ref"):
                        args += ["--ref", scan["ref"]]
                    code, txt = hx(*args)
                    if code != 0 or not dest.exists():
                        manifest[fid] = dict(note="preview failed: " + why_failed(txt))
                        continue
                    first = (f.get("flagged_notes") or [{}])[0].get("time")
                    t = secs_of(first)
                    t = loud_start_file(rendered) + 2 if t is None else t
                    ya, sra = cut_file(rendered, t, 3, 7)        # the window only: a whole vocal render is never read twice
                    yb, srb = cut_file(dest, t, 3, 7)
                    note = "" if scan.get("key") else f"uses the estimated key ({key}): confirm it before approving"
                    if amt < 100:
                        note = (note + "; " if note else "") + f"made at your amount, {amt}% of the proposed move"
                    manifest[fid] = write_pair(od, fid, ya.mean(1), yb.mean(1), sra, note)
                continue
            if orig is not None and orig.suffix.lower() == ".rpp":
                manifest[fid] = dict(note="no offline preview: this kind of fix has no model here. Apply this one fix into "
                                          "a new project (fix --approve) and listen in REAPER, or "
                                          "build the A/B project with `hypnomix abset`.")
            elif fid not in manifest:
                manifest[fid] = dict(note="no offline preview: this kind of fix has no model here. Apply this one fix into "
                                          "a new set (fix --approve) and listen there.")
        except Exception as e:      # one finding whose preview breaks (an empty or damaged file): said for that one,
            manifest[fid] = dict(note=f"preview failed: {e.__class__.__name__}: {str(e)[:160]}")   # the rest still go
    atomic.write_json(mp, manifest)
    pairs = sum(1 for v in manifest.values() if isinstance(v, dict) and v.get("a"))
    print(f"{pairs} before/after pair(s) in {od}; {len(manifest) - pairs} finding(s) without a preview (see ab.json)")
    print(f"next: hypnomix review \"{sd}\"   (a page with play buttons and approve / skip)")


if __name__ == "__main__":
    main()
