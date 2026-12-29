#!/usr/bin/env python3
"""Propose new colour (timbre) for a song that sounds the same throughout. Proposals only: nothing is added to your
song unless you ask for it by number.

  hypnomix colour PROJECT [--mix MIX.wav] [options]          report + before/after clips, nothing written
  hypnomix colour PROJECT --plan [DIR]                       the proposals as findings in a scan folder (review them,
                                                             then `hypnomix fix DIR --approved`)
  hypnomix colour PROJECT --apply "PROJECT (colour).als|.rpp" --ids colour-1,colour-3
                                                             a NEW project: each chosen proposal on a new track
  hypnomix colour SESSION --apply "Song (colour).ardour" --ids colour-1,colour-3
                                                             a NEW snapshot in the same HypnoDAW session folder

How it decides where colour would help (measured, not heard):
  1. The song is cut into sections on its own bar lines (the same method as `hypnomix sections`; or --block N bars).
  2. Each part (audio track) is measured in every section it plays: its tone (how its energy is spread over six
     bands, in dB), how bright it is, and its texture (notes per bar).
  3. A part "sounds the same" in a section when its tone and texture there are within --static of what it already
     did in an earlier section (the measure is in plain dB: 2.0 means "the six bands are 2 dB apart on average").
     The report lists, for each part, how much it changes from section to section, and which sections repeat it.
  4. A proposal goes where a part repeats itself AND the whole mix repeats too (the section also sounds like an
     earlier one): the first time through is left alone.

Each proposal is a chain of stock effects on a COPY of that part, on a new track right after it, in the same
group or folder, with the same devices and sends, SWITCHED OFF, holding only the clips for those bars. Turn it on and (if you
like) turn the original off for those bars. For Live sets (.als), the chain starts from a preset in Live's own library, then sets a few
values by name. For REAPER projects (.rpp), the chain uses REAPER's own stock JSFX effects. Families of colour (--family, repeatable; default: whichever the part's measurements suggest):

  width     chorus and a Utility width: the part opens out (never proposed for bass)
  grit      Saturator: harmonics, more bite
  space     Reverb: a room for tight parts, a hall for sustained ones
  movement  Auto Filter: a slow filter drift
  octave    Shifter: a quiet copy an octave up (or --octave down), mixed in under the part
  double    (Live sets only) Drift: a new MIDI track doubling a melodic line (transcribed by machine with `hypnomix midi`,
            unquantised, 6-10 dB under the part, switched off; check the notes by ear)

Options:
  --part NAME        only these parts (repeatable; start of the track name)
  --family F         only these families
  --max N            how many proposals in all (default 3)       --per-part N   at most this many per part (default 1)
  --amount 0-1       how strong (default 0.5; per proposal later with --tweak colour-2:amount=0.3;
                      a tweak for a proposal that does not exist, or an amount outside 0-1, is refused)
  --static DB        how close counts as "the same" (default 2.0 dB; larger = more places qualify)
  --block N          sections of N bars instead of the song's own sections
  --mix MIX.wav      measure the mix from this file instead of summing the tracks
  --library DIR      Live's library folder (the folder that holds "Core Library"); found automatically
  --no-clips         skip the before / after files
  --json OUT.json    the proposals as data

Before / after: for each proposal, four bars of the part as it is, and the same bars through a model of the chain
(A and B, level matched). The model is an approximation written for HypnoMix, not the DAW's device: it shows the
direction, and only Live or REAPER plays the real thing.

What is not here yet: it writes Live sets (.als), REAPER projects (.rpp) and HypnoDAW sessions (.ardour /
session folders); the `double` family (a MIDI instrument doubling a line) is written into Live sets only. Installed free
plug-ins from `hypnomix plugins --save` are NAMED as alternatives to try;
HypnoMix does not write a third-party plug-in into a project (their settings are not something it touches), so the chain
itself uses stock effects only.

Close the set in Live before --apply. `hypnomix check` runs on the result, and the set is not opened in Live here.
"""
import argparse, copy, gzip, json, math, os, re, sys, warnings, zlib
from hypnomix.core import atomic as ATOMIC
from hypnomix.core.gz import read_gz
from hypnomix.session.check import is_pointee
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")

SR = 22050
BANDS = [0, 120, 400, 1200, 3000, 6000, 11025]
BAND_NAMES = ["low (under 120 Hz)", "low-mid (120-400)", "mid (400-1.2k)", "upper-mid (1.2-3k)", "presence (3-6k)", "air (over 6k)"]
FAMILIES = ("width", "grit", "space", "movement", "octave", "double")
DRUM_WORDS = ("drum", "kick", "snare", "hat", "perc", "kit", "beat", "clap", "tom", "cymbal")
BASS_WORDS = ("bass", "sub", "808")
LIB_SUB = "Core Library/Devices/Audio Effects"
ACTIVE_DB = -50.0            # a frame counts as playing when it is within this many dB of the part's own loudest


# ---------------------------------------------------------------- measuring
def frames_power(y, n_fft=2048, hop=512):
    import librosa
    S = np.abs(librosa.stft(y.astype(np.float32), n_fft=n_fft, hop_length=hop)) ** 2
    return S, librosa.fft_frequencies(sr=SR, n_fft=n_fft)


def notes_in(y):
    """How many note starts there are: peaks of the spectral flux (in dB of rise, so a steady tone has none) above a
    fixed height, not librosa's normalised detector, which finds a hundred onsets in a held chord."""
    import librosa
    from scipy.signal import find_peaks
    if len(y) < 4096:
        return 0
    env = librosa.onset.onset_strength(y=y.astype(np.float32), sr=SR, hop_length=512)
    pk, _ = find_peaks(env, height=2.0, distance=6)
    return len(pk)


def window_features(S, freqs, a, b, loud_ref, density_bars, y_seg):
    """Tone, brightness and texture of frames a..b of the power spectrogram S (None when the part is not playing)."""
    if b - a < 2:
        return None
    seg = S[:, a:b]
    tot = seg.sum(axis=0)
    db = 10 * np.log10(tot + 1e-12)
    act = db > loud_ref + ACTIVE_DB
    if act.mean() < 0.25:
        return None
    sp = seg[:, act].sum(axis=1) + 1e-12
    shares = []
    for lo, hi in zip(BANDS[:-1], BANDS[1:]):
        m = (freqs >= lo) & (freqs < hi)
        shares.append(float(np.clip(10 * np.log10(sp[m].sum() / sp.sum() + 1e-12), -40, 0)))
    cent = float((freqs * sp).sum() / sp.sum())
    return dict(bands=shares, centroid=round(cent), density=round(notes_in(y_seg) / max(1e-9, density_bars), 2),
                level_db=round(float(10 * np.log10(sp.sum() / max(1, act.sum()) / 2048 + 1e-12)), 1),
                active=round(float(act.mean()), 2))


def change(f1, f2):
    """How different two measurements of the same part are: tone (mean dB apart over the six bands), texture
    (octaves of difference in notes per bar), and the two together as one number of dB-equivalents."""
    tone = float(np.mean(np.abs(np.array(f1["bands"]) - np.array(f2["bands"]))))
    tex = abs(float(np.log2((f1["density"] + 0.25) / (f2["density"] + 0.25))))
    return dict(tone=round(tone, 2), texture=round(tex, 2), total=round(tone + 3.0 * tex, 2))


def sections_of(mix, nbars, spb, block=None):
    """[(first bar, last bar + 1, label)] on the set's own bar lines. Uses the sections method; --block N cuts
    every N bars instead."""
    if block:
        b = list(range(0, nbars, block)) + [nbars]
        if len(b) > 2 and b[-1] - b[-2] < block // 2:
            b.pop(-2)
        return [(x, y, chr(65 + i % 26)) for i, (x, y) in enumerate(zip(b[:-1], b[1:]))], "fixed blocks"
    from hypnomix.ears import sections as S
    bars = np.arange(nbars) * 4 * spb
    if nbars < 8:
        return [(0, nbars, "A")], "too short to cut"
    F = S.bar_features(mix, SR, bars)
    bounds = S.segment(F)
    labels = S.group(F, bounds)
    return [(int(a), int(b), labels[i]) for i, (a, b) in enumerate(zip(bounds[:-1], bounds[1:]))], "the song's own sections"


def measure_parts(parts, mix, secs, spb):
    """{name: [features or None per section]} and the mix's own per section."""
    out = {}
    jobs = list(parts.items()) + [("\0mix", mix)]
    for name, y in jobs:
        S, fr = frames_power(y)
        hop_s = 512 / SR
        db = 10 * np.log10(S.sum(axis=0) + 1e-12)
        ref = float(np.percentile(db, 99)) if len(db) else -100.0
        row = []
        for a, b, _ in secs:
            t0, t1 = a * 4 * spb, b * 4 * spb
            fa, fb = int(t0 / hop_s), min(S.shape[1], int(t1 / hop_s))
            row.append(window_features(S, fr, fa, fb, ref, b - a, y[int(t0 * SR):int(t1 * SR)]))
        out[name] = row
    mixrow = out.pop("\0mix")
    return out, mixrow


def sameness(rows, static):
    """For each part: how much it changes between sections, and for each section the closest EARLIER section."""
    res = {}
    for name, row in rows.items():
        play = [i for i, f in enumerate(row) if f]
        pairs = [change(row[i], row[j])["total"] for k, i in enumerate(play) for j in play[:k]]
        near = {}
        for k, i in enumerate(play):
            if k == 0:
                continue
            best = min(((change(row[i], row[j]), j) for j in play[:k]), key=lambda x: x[0]["total"])
            near[i] = dict(best[0], like=best[1])
        res[name] = dict(plays=play, mean_change=round(float(np.mean(pairs)), 2) if pairs else None, near=near,
                         static=bool(pairs) and float(np.mean(pairs)) < static)
    return res


# ---------------------------------------------------------------- choosing a family
def role_of(name, tr):
    n = name.lower()
    if any(w in n for w in DRUM_WORDS):
        return "drums"
    if any(w in n for w in BASS_WORDS) or tr["centroid"] < 200:
        return "bass"
    return "tonal" if tr["density"] <= 3.0 else "busy"


FIT = {   # how well each family suits each kind of part (0 = never)
    "bass":  dict(width=0.0, grit=1.0, space=0.1, movement=0.5, octave=0.7, double=0.0),
    "drums": dict(width=0.4, grit=1.0, space=0.8, movement=0.3, octave=0.0, double=0.0),
    "tonal": dict(width=0.9, grit=0.5, space=0.8, movement=1.0, octave=0.7, double=0.8),
    "busy":  dict(width=0.8, grit=0.7, space=0.7, movement=0.5, octave=0.4, double=0.6),
}
WHY = {
    "width": "it plays {d:g} notes a bar and sits narrow in the middle of the mix, so a chorus and some width give it room beside the others",
    "grit": "its top end is dark ({c} Hz brightness): a little saturation adds harmonics so it cuts through where it repeats",
    "space": "it is {kind}: a reverb gives the repeat a different distance from the listener",
    "movement": "it sustains ({d:g} notes a bar), so a slow filter drift keeps it from sounding frozen across the repeat",
    "octave": "it is tonal ({d:g} notes a bar): a quiet copy an octave away changes its weight without changing the notes",
    "double": "it is melodic ({d:g} notes a bar): a quiet stock instrument doubling the line adds a new colour (transcribed by machine; check the notes by ear)",
}


def pick_family(name, tr, allowed, used):
    """The best family for this part that is allowed, preferring ones not used yet in this report."""
    role = role_of(name, tr)
    best, best_s = None, 0.0
    for f in allowed:
        s = FIT[role][f] * (0.55 if f in used else 1.0)
        if f == "grit" and tr["centroid"] < 2500:
            s += 0.15
        if f == "movement" and tr["density"] <= 2.0:
            s += 0.1
        if s > best_s:
            best, best_s = f, s
    return best, role


def why(family, name, tr, role):
    kind = "tight and busy (a room)" if tr["density"] > 3 else "sustained (a hall)"
    return WHY[family].format(d=tr["density"], c=tr["centroid"], kind=kind)


# ---------------------------------------------------------------- the chains (Live's own devices, from its library)
def recipe(family, tr, role, amount, octave="auto"):
    """[dict(tag, preset, label, set={parameter: value}, say)] in order. Parameter names are Live's own element names."""
    a = float(np.clip(amount, 0.0, 1.0))
    if family == "grit":
        drive = 4 + 10 * a
        return [dict(tag="Saturator", preset="Saturator/Basic Soft", label="Saturator",
                     set=dict(PreDrive=round(drive, 1), PostDrive=round(-0.55 * drive, 1), DryWet=round(0.3 + 0.4 * a, 2)),
                     say=f"drive {drive:.0f} dB, {int((0.3 + 0.4 * a) * 100)}% wet")]
    if family == "width":
        wet, wd = 0.25 + 0.4 * a, 1 + 0.8 * a
        return [dict(tag="Chorus2", preset="Chorus-Ensemble/Chorus Classic", label="Chorus-Ensemble",
                     set=dict(DryWet=round(wet, 2), Width=0.9), say=f"{int(wet * 100)}% wet"),
                dict(tag="StereoGain", preset="Utility/Bass Mono", label="Utility",
                     set=dict(StereoWidth=round(wd, 2), BassMono=True, BassMonoFrequency=150.0),
                     say=f"width {int(wd * 100)}%, bass kept in the middle under 150 Hz")]
    if family == "space":
        k = 0.15 + 0.6 * a
        hall = tr["density"] <= 3.0
        base = ("Reverb/Hall/Medium Hall", "a medium hall") if hall else ("Reverb/Room/Ambience Medium", "a medium room")
        return [dict(tag="Reverb", preset=base[0], label="Reverb",
                     set=dict(MixDiffuse=round(1.0 * k, 3), MixReflect=round(1.6 * k, 3), MixDirect=1.0),
                     say=f"{base[1]}, wet level {int(k * 100)}% of the preset's")]
    if family == "movement":
        return [dict(tag="AutoFilter2", preset="Auto Filter/Move & Color", label="Auto Filter",
                     set=dict(DryWet=round(0.35 + 0.4 * a, 2), Lfo_Amount=round(0.2 + 0.4 * a, 2)),
                     say=f"a slow filter drift, {int((0.35 + 0.4 * a) * 100)}% wet")]
    if family == "double":
        db_under = round(10.0 - 4.0 * a, 1)
        return [dict(tag="Drift", preset="Drift/Synth Keys/Gentle Sixty", label="Drift", kind="instrument",
                     set={}, db_under=db_under,
                     say=f"gentle synth keys preset, {db_under:g} dB under the part (transcribed by machine; check by ear)")]
    up = octave == "up" or (octave == "auto" and tr["centroid"] < 2500)
    return [dict(tag="Shifter", preset="Shifter/Stereo Vibrato", label="Shifter",
                 set=dict(Global_ShifterMode=0, Pitch_Coarse=12.0 if up else -12.0, Pitch_Fine=0.0, Lfo_Amount=0.0,
                          Lfo_AmountPitch=0.0, EnvelopeFollower_AmountHz=0.0, EnvelopeFollower_AmountPitch=0.0,
                          Delay_On=False, Delay_Feedback=0.0, Global_Wide=False,
                          Global_DryWet=round(0.15 + 0.3 * a, 2)),
                 say=f"a copy an octave {'up' if up else 'down'}, {int((0.15 + 0.3 * a) * 100)}% wet")]


def reaper_recipe(family, tr, role, amount, octave="auto"):
    """[dict(effect, label, sliders, say)] using REAPER's stock JSFX effects only."""
    a = float(np.clip(amount, 0.0, 1.0))
    if family == "grit":
        pct = round(15 + 45 * a, 1)
        return [dict(effect="loser/Saturation", label="JS: Saturation", sliders=[pct],
                     say=f"amount {pct:.0f}%")]
    if family == "width":
        wet_db = round(-14 + 8 * a, 1)
        wd = round(100 + 80 * a)
        return [dict(effect="guitar/chorus", label="JS: Chorus",
                     sliders=[15, 2, 0.5, 0.7, wet_db, 0],
                     say=f"2 voices, wet {wet_db:+.1f} dB"),
                dict(effect="loser/StereoField", label="JS: Stereo Field Manipulator",
                     sliders=[0, wd, 0, 0],
                     say=f"width {wd}%")]
    if family == "space":
        hall = tr["density"] <= 3.0
        ms, fb = (260, -6) if hall else (80, -12)
        wet_db = round(-18 + 12 * a, 1)
        kind = "a sustained hall-like delay" if hall else "a tight room-like delay"
        return [dict(effect="delay/delay_chorus", label="JS: Delay w/Chorus",
                     sliders=[ms, fb, wet_db, wet_db - 3, 0, 500, 3],
                     say=f"{kind} ({ms} ms), wet {wet_db:+.1f} dB")]
    if family == "movement":
        hi = round(2400 + 3600 * a)
        res = round(0.25 + 0.3 * a, 2)
        return [dict(effect="filters/sweepinglowpass", label="JS: Sweeping Resonant Lowpass Filter",
                     sliders=[600, hi, 4.0, res],
                     say=f"slow 4 s sweep 600-{hi} Hz, resonance {res:g}")]
    if family == "double":
        db_under = round(10.0 - 4.0 * a, 1)
        return [dict(effect=None, label="MIDI double", kind="instrument", sliders=[], db_under=db_under,
                     say=f"transcribed MIDI track (add your favourite synth/keys plug-in), {db_under:g} dB under the part "
                         "(transcribed by machine; check by ear)")]
    up = octave == "up" or (octave == "auto" and tr["centroid"] < 2500)
    wet_db = round(-16 + 10 * a, 1)
    return [dict(effect="pitch/superpitch", label="JS: Pitch Shifter 2",
                 sliders=[0, 0, 1 if up else -1, 50, 20, wet_db, 0, 1],
                 say=f"a copy an octave {'up' if up else 'down'}, wet {wet_db:+.1f} dB")]


def alternatives(family, prefs):
    """Names of installed free plug-ins (from `hypnomix plugins --save`) that suit this family of colour."""
    from hypnomix.session import plugins as P
    use = {"space": "space", "grit": "grit", "movement": "movement", "width": "movement"}.get(family)
    return [n for n, u in P.installed_with_use(prefs, use)] if use else []


# ---------------------------------------------------------------- the model used for the "B" clip
def _stereo(y):
    return np.stack([y, y], axis=1).astype(np.float32)


def _mod_delay(y, centre_ms, depth_ms, rate, phase, sr=SR):
    n = np.arange(len(y))
    d = (centre_ms + depth_ms * np.sin(2 * np.pi * rate * n / sr + phase)) * sr / 1000.0
    pos = np.clip(n - d, 0, len(y) - 1)
    i = pos.astype(int)
    f = pos - i
    j = np.minimum(i + 1, len(y) - 1)
    return y[i] * (1 - f) + y[j] * f


def preview_model(y, family, steps, tr, sr=SR):
    """An approximation of the chain, mono in, stereo out. Not Live's own algorithms."""
    from scipy.signal import fftconvolve, lfilter, butter
    s = {k: v for st in steps for k, v in st["set"].items()}
    if family == "grit":
        g = 10 ** (s["PreDrive"] / 20)
        wet = np.tanh(g * y) / np.tanh(g) * 10 ** (s["PostDrive"] / 20 + (s["PreDrive"] / 20) * 0.35)
        w = s["DryWet"]
        return _stereo((1 - w) * y + w * wet)
    if family == "width":
        w, wd = s["DryWet"], s["StereoWidth"]
        L = _mod_delay(y, 11.0, 3.0, 0.8, 0.0, sr)
        R = _mod_delay(y, 11.0, 3.0, 0.8, np.pi, sr)
        mid = y * (1 - w * 0.5)
        l, r = mid + w * 0.8 * L, mid + w * 0.8 * R
        m, side = (l + r) / 2, (l - r) / 2 * wd
        return np.stack([m + side, m - side], axis=1).astype(np.float32)
    if family == "space":
        rt = 1.8 if tr["density"] <= 3.0 else 0.7
        n = int(rt * sr)
        t = np.arange(n) / sr
        out = []
        for seed in (1, 2):
            rng = np.random.default_rng(seed)
            ir = rng.standard_normal(n) * np.exp(-6.9 * t / rt)
            ir[: int(0.012 * sr)] *= 0.1
            wet = fftconvolve(y, ir / np.sqrt(np.sum(ir ** 2) + 1e-9))[: len(y)]
            out.append(y + wet * s["MixDiffuse"] * 2.2)
        return np.stack(out, axis=1).astype(np.float32)
    if family == "movement":
        w, depth = s["DryWet"], s["Lfo_Amount"]
        out = np.zeros_like(y)
        blk, zi = 256, None
        for i in range(0, len(y), blk):
            c = 900 * 2 ** (depth * 2.5 * np.sin(2 * np.pi * 0.35 * i / sr))
            b, a_ = butter(2, min(0.45, c / (sr / 2)))
            if zi is None:
                zi = np.zeros(max(len(a_), len(b)) - 1)
            out[i:i + blk], zi = lfilter(b, a_, y[i:i + blk], zi=zi)
        return _stereo((1 - w) * y + w * out * 1.2)
    if family == "double":
        b, a_ = butter(2, min(0.45, 1600.0 / (sr / 2)))
        soft = lfilter(b, a_, y)
        dbl = _mod_delay(soft, 9.0, 2.0, 0.4, 0.0, sr)
        db_under = float(steps[0].get("db_under", 8.0)) if steps else 8.0
        g = 10 ** (-db_under / 20.0)
        return np.stack([y + g * dbl, y + g * _mod_delay(soft, 11.0, 2.0, 0.4, np.pi, sr)], axis=1).astype(np.float32)
    import librosa
    sh = librosa.effects.pitch_shift(y.astype(np.float32), sr=sr, n_steps=s["Pitch_Coarse"])
    return _stereo(y + s["Global_DryWet"] * 2.0 * sh)


# ---------------------------------------------------------------- Live's library and the set
def find_library(arg=None):
    """The 'Audio Effects' folder of Live's Core Library, or None."""
    import glob
    for c in ([arg] if arg else [os.environ.get("HYPNOMIX_LIVE_LIBRARY")]):
        if c:
            p = Path(c)
            for q in (p, p / LIB_SUB, p / "Devices/Audio Effects", p / "Audio Effects"):
                if (q / "Saturator").exists() or (q / "Reverb").exists():
                    return q
            return None                      # a folder that was named but holds no library: say so, don't guess
    hits = glob.glob(f"/Applications/Ableton Live*/Contents/App-Resources/{LIB_SUB}") + \
        glob.glob(f"C:/ProgramData/Ableton/Live*/Resources/{LIB_SUB}")
    return Path(_newest_live(hits)) if hits else None


def _newest_live(paths):
    """The path of the newest Live among several installs. By the version NUMBER in the name: sorted as text,
    "Live 9" comes after "Live 12", and the chains were built from a library two versions old."""
    def key(p):
        m = re.search(r"Live\s*(\d+)(?:\.(\d+))?", str(p))
        return (int(m.group(1)) if m else -1, int(m.group(2) or 0) if m else 0, str(p))
    return max(paths, key=key)


def _whole(s):
    """int(s) for a whole number in plain digits, else None (str.isdigit alone also accepts "²")."""
    return int(s) if isinstance(s, str) and s.isascii() and s.isdigit() else None


def _next_pointee(root):
    """The next free id for a device target in the set: past NextPointeeId AND past every id in use (a set whose
    counter is behind its own ids would otherwise be given an id twice, and Live refuses to open it)."""
    npi = root.find(".//NextPointeeId")
    mx = max((int(e.get("Id")) for e in root.iter() if is_pointee(e.tag) and _whole(e.get("Id")) is not None), default=-1)
    return npi, max(_whole(npi.get("Value")) or 0 if npi is not None else 0, mx + 1)


def load_preset(lib, rel, kind="effect"):
    if not lib:
        return None
    base = Path(lib).parent / "Instruments" if kind == "instrument" else Path(lib)
    f = base / (rel + ".adv")
    try:
        if not f.exists():
            return None
        return ET.fromstring(read_gz(f))[0]
    except (OSError, EOFError, ValueError, IndexError, zlib.error, ET.ParseError):
        return None                          # a preset that cannot be read counts as not there (the caller says so)


def template_for(step, lib, root):
    """(device element, where it came from) or (None, why not)."""
    d = load_preset(lib, step["preset"], kind=step.get("kind", "effect"))
    if d is not None and d.tag == step["tag"]:
        return d, f"Live's library preset '{step['preset']}'"
    for e in root.iter(step["tag"]):                 # the set already holds one: copy it as the starting point
        if e.find("./On/Manual") is not None:
            return copy.deepcopy(e), "a device of this kind already in the set"
    return None, (f"Live's library was not found (pass --library)" if lib is None else
                  f"preset '{step['preset']}' is not in Live's library")


def build_device(root, step, tpl, dev_id, label):
    """A new device element from the template: fresh ids, the recipe's values, named so it can be found."""
    d = copy.deepcopy(tpl)
    npi, nid = _next_pointee(root)
    remap = {}
    for e in d.iter():
        if is_pointee(e.tag) and _whole(e.get("Id")) is not None:
            remap[e.get("Id")] = str(nid)
            e.set("Id", str(nid))
            nid += 1
    for e in d.iter("PointeeId"):
        if e.get("Value") in remap:
            e.set("Value", remap[e.get("Value")])
    if npi is not None:
        npi.set("Value", str(nid))
    d.set("Id", str(dev_id))
    missing = []
    for k, val in step["set"].items():
        m = d.find(f"./{k}/Manual")
        if m is None:
            missing.append(k)
            continue
        m.set("Value", ("true" if val else "false") if isinstance(val, bool) else repr(float(val)))
    on = d.find("./On/Manual")
    if on is not None:
        on.set("Value", "true")
    un = d.find("./UserName")
    if un is not None:
        un.set("Value", label)
    pr = d.find("./LastPresetRef/Value")
    if pr is not None:
        for c in list(pr):
            pr.remove(c)
    return d, missing


def add_chain(root, track, steps, lib, label):
    """Append the chain to the track's devices. Returns (ok, notes)."""
    devs = track.find("./DeviceChain/DeviceChain/Devices")
    if devs is None:
        return False, ["the track has no device chain to add to"]
    ids = [int(d.get("Id")) for d in devs if _whole(d.get("Id")) is not None]
    nxt = (max(ids) + 1) if ids else 0
    notes, built = [], []
    for st in steps:
        tpl, src = template_for(st, lib, root)
        if tpl is None:
            return False, [f"{st['label']}: {src}"]
        d, missing = build_device(root, st, tpl, nxt, label)
        if missing:
            return False, [f"{st['label']}: this version of Live's device has no {', '.join(missing)}: not written"]
        built.append(d)
        notes.append(f"{st['label']}: from {src}")
        nxt += 1
    for d in built:
        devs.append(d)
    return True, notes


def bar_window_clips(plays, tempo, a_beat, b_beat):
    """New clips (deep copies, trimmed) for the part's plays inside [a_beat, b_beat)."""
    from hypnomix.session import variations as V
    out = []
    for p in plays:
        s, e = max(p["start"], a_beat), min(p["start"] + p["len"], b_beat)
        if e - s < 1e-6:
            continue
        k = (p["f1"] - p["f0"]) / p["len"]
        g0, g1 = p["f0"] + (s - p["start"]) * k, p["f0"] + (e - p["start"]) * k
        q = dict(p, len=e - s)
        out.append(V.new_clip(q, g0, g1, s, tempo))
    return out


def _find_default_live_set(lib=None):
    """Find Live's Builtin/Templates/DefaultLiveSet.als next to lib, or in standard Live installs."""
    import glob
    if lib:
        p = Path(lib)
        for base in (p, p.parent, p.parents[1] if len(p.parents) > 1 else p, p.parents[2] if len(p.parents) > 2 else p):
            for rel in ("Builtin/Templates/DefaultLiveSet.als", "Templates/DefaultLiveSet.als", "DefaultLiveSet.als"):
                f = base / rel
                if f.exists():
                    return f
        return None
    hits = glob.glob("/Applications/Ableton Live*/Contents/App-Resources/Builtin/Templates/DefaultLiveSet.als") + \
        glob.glob("C:/ProgramData/Ableton/Live*/Resources/Builtin/Templates/DefaultLiveSet.als")
    return Path(_newest_live(hits)) if hits else None


def _midi_track_template(root, lib=None):
    """Return a deep-copied Live-saved MidiTrack from the set itself or from DefaultLiveSet.als, or None."""
    mt = root.find(".//Tracks/MidiTrack")
    if mt is not None:
        return copy.deepcopy(mt)
    dls = _find_default_live_set(lib)
    if dls is None:
        return None
    try:
        tpl_root = ET.fromstring(read_gz(dls))
    except (OSError, EOFError, ValueError, zlib.error, ET.ParseError):
        return None                          # Live's own template cannot be read: the caller says no template was found
    mt = tpl_root.find(".//Tracks/MidiTrack")
    return copy.deepcopy(mt) if mt is not None else None


def _midi_clip_template(root, lib=None):
    """Return a deep-copied Live-saved MidiClip from the set itself or from Core Library MIDI Clips, or None."""
    import glob
    mc = root.find(".//MidiClip")
    if mc is not None:
        return copy.deepcopy(mc)
    roots = []
    if lib:
        p = Path(lib)
        for base in (p, p.parent, p.parents[1] if len(p.parents) > 1 else p):
            d = base / "MIDI Clips"
            if d.is_dir():
                roots.append(d)
                break
    else:
        for h in sorted(glob.glob("/Applications/Ableton Live*/Contents/App-Resources/Core Library/MIDI Clips") +
                        glob.glob("C:/ProgramData/Ableton/Live*/Resources/Core Library/MIDI Clips"), reverse=True):
            roots.append(Path(h))
    for d in roots:
        for alc in sorted(d.rglob("*.alc")):
            try:
                r = ET.fromstring(read_gz(alc))
                c = r.find(".//MidiClip")
                if c is not None:
                    return copy.deepcopy(c)
            except Exception:
                continue
    return None


def _reid_subtree(elem, root):
    """Assign fresh Target/Pointee IDs from root's NextPointeeId and remap internal PointeeId references."""
    npi, nxt = _next_pointee(root)
    remap = {}
    for e in elem.iter():
        if (e.tag.endswith("Target") or e.tag == "Pointee" or is_pointee(e.tag)) and _whole(e.get("Id")) is not None:
            remap[e.get("Id")] = str(nxt)
            e.set("Id", str(nxt))
            nxt += 1
    for e in elem.iter("PointeeId"):
        if e.get("Value") in remap:
            e.set("Value", remap[e.get("Value")])
    if npi is not None:
        npi.set("Value", str(nxt))


def new_midi_track(root, parent, name, db_under, lib=None):
    """A new switched-off MidiTrack cloned from a Live-saved MidiTrack (in the set or DefaultLiveSet.als),
    placed right after parent in the same group, db_under dB quieter than parent, with matching ClipSlots and Sends."""
    mt = _midi_track_template(root, lib)
    if mt is None:
        return None, None
    tracks = root.find(".//Tracks")
    mt.set("Id", str(max((int(t.get("Id")) for t in tracks if _whole(t.get("Id")) is not None), default=-1) + 1))

    # Strip existing clips, take lanes, automation envelopes, and devices from the template track
    for path in (
        "./DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events",
        "./DeviceChain/FreezeSequencer/ClipTimeable/ArrangerAutomation/Events",
        "./AutomationEnvelopes/Envelopes",
        "./DeviceChain/DeviceChain/Devices",
        "./TakeLanes/TakeLanes",
    ):
        el = mt.find(path)
        if el is not None:
            for c in list(el):
                el.remove(c)

    # Match ClipSlotList length to the set's scene count (or parent's ClipSlot count if Scenes is absent)
    csl = mt.find("./DeviceChain/MainSequencer/ClipSlotList")
    if csl is not None:
        for val in csl.findall("./ClipSlot/ClipSlot/Value"):
            for c in list(val):
                val.remove(c)
        scenes = root.findall(".//Scenes/Scene")
        n_scenes = len(scenes) if scenes else len(parent.findall("./DeviceChain/MainSequencer/ClipSlotList/ClipSlot"))
        proto = copy.deepcopy(csl[0]) if len(csl) else None
        if proto is None:
            p_slot = parent.find("./DeviceChain/MainSequencer/ClipSlotList/ClipSlot")
            if p_slot is not None:
                proto = copy.deepcopy(p_slot)
                for val in proto.findall("./ClipSlot/Value"):
                    for c in list(val):
                        val.remove(c)
        while len(csl) > n_scenes:
            csl.remove(csl[-1])
        while len(csl) < n_scenes and proto is not None:
            csl.append(copy.deepcopy(proto))
        for idx, slot in enumerate(csl):
            slot.set("Id", str(idx))

    # Match Mixer/Sends to the set's return tracks (copy parent's send layout, all at -inf)
    mixer = mt.find("./DeviceChain/Mixer")
    if mixer is not None:
        sends = mixer.find("./Sends")
        p_sends = parent.find("./DeviceChain/Mixer/Sends")
        n_returns = len(root.findall(".//Tracks/ReturnTrack"))
        if sends is not None and p_sends is not None and len(p_sends) >= n_returns:
            new_sends = copy.deepcopy(p_sends)
            idx = list(mixer).index(sends)
            mixer.remove(sends)
            mixer.insert(idx, new_sends)
            sends = new_sends
        if sends is not None:
            while len(sends) > n_returns and n_returns > 0:
                sends.remove(sends[-1])
            if n_returns == 0 and (p_sends is None or len(p_sends) == 0):
                for c in list(sends):
                    sends.remove(c)
            for idx, holder in enumerate(sends):
                holder.set("Id", str(idx))
                man = holder.find("./Send/Manual")
                if man is not None:
                    man.set("Value", "0.0003162277571")

    _reid_subtree(mt, root)

    # Set name, group, speaker (off), and volume (db_under below parent)
    for tag in ("EffectiveName", "UserName"):
        el = mt.find(f"./Name/{tag}")
        if el is not None:
            el.set("Value", name)
    grp_el = parent.find("./TrackGroupId")
    mt_grp = mt.find("./TrackGroupId")
    if mt_grp is not None:
        mt_grp.set("Value", grp_el.get("Value") if grp_el is not None else "-1")
    sp = mt.find("./DeviceChain/Mixer/Speaker/Manual")
    if sp is not None:
        sp.set("Value", "false")
    # a track cloned from the set may be armed, frozen, soloed, linked or panned: the new track is none of those,
    # and it sits where the part it doubles sits
    for path, val in (("./DeviceChain/MainSequencer/Recorder/IsArmed", "false"), ("./Freeze", "false"),
                      ("./DeviceChain/Mixer/SoloSink", "false"), ("./LinkedTrackGroupId", "-1"),
                      ("./SavedPlayingSlot", "-1"), ("./Name/Annotation", "")):
        el = mt.find(path)
        if el is not None:
            el.set("Value", val)
    p_pan, pan = parent.find("./DeviceChain/Mixer/Pan/Manual"), mt.find("./DeviceChain/Mixer/Pan/Manual")
    if pan is not None:
        pan.set("Value", p_pan.get("Value") if p_pan is not None else "0")
    p_vol_el = parent.find("./DeviceChain/Mixer/Volume/Manual")
    p_vol = float(p_vol_el.get("Value")) if p_vol_el is not None else 1.0
    vol = max(1e-4, p_vol * (10.0 ** (-float(db_under) / 20.0)))
    vol_el = mt.find("./DeviceChain/Mixer/Volume/Manual")
    if vol_el is not None:
        vol_el.set("Value", repr(float(vol)))

    tracks.insert(list(tracks).index(parent) + 1, mt)
    ev = mt.find("./DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events")
    return mt, ev


def midi_clip_xml(notes, tempo, a_beat, b_beat, name, template):
    """Build an Arrangement MidiClip for [a_beat, b_beat) from a Live-saved MidiClip template and transcribed notes
    (seconds from section start). Note start times are converted to beats on the song's grid without quantisation."""
    clip_len = float(b_beat - a_beat)
    by_pitch = {}
    for s_sec, e_sec, pitch, amp, *_ in notes:
        t_beat = float(s_sec) * float(tempo) / 60.0
        if t_beat < 0.0 or t_beat >= clip_len:
            continue
        dur_beat = max((float(e_sec) - float(s_sec)) * float(tempo) / 60.0, 1.0 / 32.0)
        if t_beat + dur_beat > clip_len:
            dur_beat = max(1.0 / 32.0, clip_len - t_beat)
        vel = int(np.clip(round(float(amp) * 127.0), 1, 127))
        by_pitch.setdefault(int(round(pitch)), []).append((t_beat, dur_beat, vel))

    clip = copy.deepcopy(template)
    clip.set("Id", "0")
    clip.set("Time", repr(float(a_beat)))
    for tag, val in (("CurrentStart", repr(float(a_beat))), ("CurrentEnd", repr(float(b_beat))),
                     ("Name", name), ("Annotation", ""), ("Disabled", "false"),
                     ("GrooveSettings/GrooveId", "-1")):   # no groove: a groove would move the transcribed timing
        el = clip.find(f"./{tag}")
        if el is not None:
            el.set("Value", val)
    loop = clip.find("./Loop")
    if loop is not None:
        for tag, val in (("LoopStart", "0"), ("LoopEnd", repr(clip_len)), ("StartRelative", "0"),
                         ("LoopOn", "false"), ("OutMarker", repr(clip_len)),
                         ("HiddenLoopStart", "0"), ("HiddenLoopEnd", repr(clip_len))):
            el = loop.find(f"./{tag}")
            if el is not None:
                el.set("Value", val)
    envs = clip.find("./Envelopes/Envelopes")
    if envs is not None:
        for c in list(envs):
            envs.remove(c)
    notes_el = clip.find("./Notes")
    if notes_el is None:
        notes_el = ET.SubElement(clip, "Notes")
    kts = notes_el.find("./KeyTracks")
    if kts is None:
        kts = ET.SubElement(notes_el, "KeyTracks")
    for c in list(kts):
        kts.remove(c)
    nid = 1
    for kt_idx, pitch in enumerate(sorted(by_pitch)):
        kt = ET.SubElement(kts, "KeyTrack", Id=str(kt_idx))
        ns = ET.SubElement(kt, "Notes")
        for t_beat, dur_beat, vel in sorted(by_pitch[pitch]):
            ET.SubElement(ns, "MidiNoteEvent", Time=repr(t_beat), Duration=repr(dur_beat),
                          Velocity=str(vel), VelocityDeviation="0", OffVelocity="64",
                          Probability="1", IsEnabled="true", NoteId=str(nid))
            nid += 1
        ET.SubElement(kt, "MidiKey", Value=str(pitch))
    pnes = notes_el.find("./PerNoteEventStore/EventLists")
    if pnes is not None:
        for c in list(pnes):
            pnes.remove(c)
    npg = notes_el.find("./NoteProbabilityGroups")
    if npg is not None:
        for c in list(npg):
            npg.remove(c)
    nxt_id = notes_el.find("./NoteIdGenerator/NextId")
    if nxt_id is not None:
        nxt_id.set("Value", str(nid))
    return clip, nid - 1


# ---------------------------------------------------------------- proposals
class Parts(dict):
    """{part name: its audio}, plus `.tracks` {part name: the very track that was heard}. Two tracks may carry one
    name (an old take switched off beside the new one): the proposal is written onto the track in `.tracks`, not
    onto the first track that happens to have the name."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.tracks = {}


def render_parts(root, src, tempo, only=()):
    from hypnomix.session import render as R, beats as B
    spb = 60.0 / tempo
    end, _ = R.song_end(root)
    N = int((end + 4) * spb * SR)
    parts, warn = Parts(), []
    tracks = root.find(".//Tracks")
    for t in (tracks if tracks is not None else []):
        if t.tag != "AudioTrack" or R.v(t, "./DeviceChain/Mixer/Speaker/Manual") == "false":
            continue
        name = R.v(t, "./Name/EffectiveName")
        if not name or name in parts or not B.clips_of(t):   # a second track of the same name: the first one heard stands
            continue
        y = R.render_track(t, str(src), spb, N, SR, None, 0, warn)
        if y is not None and np.any(np.abs(y) > 1e-5):
            parts[name] = y.astype(np.float32)
            parts.tracks[name] = t
    return parts, warn, spb, N


def render_parts_rpp(proj):
    """Render each heard audio track of a REAPER project into mono audio at SR. The `spb` returned is a quarter of one
    of the project's bars (colour counts a bar as 4 * spb), so in 3/4 or 6/8 the bar numbers match REAPER's ruler and
    the bars --apply copies are the bars that were measured."""
    spb = 60.0 / proj.tempo * proj.beats_per_bar / 4
    end = proj.end()
    length = end + 4 * spb
    N = int(length * SR)
    parts, warn = Parts(), []
    for t in proj.audio_tracks():
        if not t.name or t.name in parts:               # a second track of the same name: the first one heard stands
            continue
        y = proj.render(t, sr=SR, length=length, warn=warn)
        if y is not None and len(y):
            y = np.pad(y, (0, max(0, N - len(y))))[:N]
            if np.any(np.abs(y) > 1e-5):
                parts[t.name] = y.astype(np.float32)
                parts.tracks[t.name] = t
    return parts, warn, spb, N


def propose(parts, mix, spb, N, a):
    nbars = int(N / SR / (4 * spb))
    secs, how = sections_of(mix, nbars, spb, a.block)
    rows, mixrow = measure_parts(parts, mix, secs, spb)
    same = sameness(rows, a.static)
    mixnear = {}
    for i, f in enumerate(mixrow):
        if f and i:
            prior = [(change(f, mixrow[j]), j) for j in range(i) if mixrow[j]]
            if prior:
                c, j = min(prior, key=lambda x: x[0]["total"])
                mixnear[i] = dict(c, like=j)
    cands = []
    for name, info in same.items():
        for i, nr in info["near"].items():
            if nr["total"] < a.static and secs[i][1] - secs[i][0] >= 2:
                mr = mixnear.get(i)
                score = nr["total"] + 0.5 * (mr["total"] if mr else a.static)
                cands.append(dict(part=name, section=i, near=nr, mixnear=mr, score=score))
    cands.sort(key=lambda c: (c["score"], c["part"], c["section"]))
    props, used_parts, used_fam = [], {}, set()
    allowed = [f for f in (a.family or FAMILIES)]
    for c in cands:
        if len(props) >= a.max:
            break
        if used_parts.get(c["part"], 0) >= a.per_part:
            continue
        if a.part and not any(c["part"].lower().startswith(x.lower()) for x in a.part):
            continue
        tr = rows[c["part"]][c["section"]]
        fam, role = pick_family(c["part"], tr, allowed, used_fam)
        if not fam:
            continue
        used_parts[c["part"]] = used_parts.get(c["part"], 0) + 1
        used_fam.add(fam)
        s0, s1, lab = secs[c["section"]]
        like = secs[c["near"]["like"]]
        props.append(dict(c, family=fam, role=role, bar0=s0 + 1, bar1=s1, label=lab, traits=tr,
                          like_bars=(like[0] + 1, like[1]), amount=a.amount, octave=a.octave))
    for n, p in enumerate(props, 1):
        p["id"] = f"colour-{n}"
    return props, secs, rows, same, mixrow, how


def finding(p, prefs, lib_ok, daw="live"):
    nr, mn = p["near"], p["mixnear"]
    chain = recipe(p["family"], p["traits"], p["role"], p["amount"], p["octave"])
    rchain = reaper_recipe(p["family"], p["traits"], p["role"], p["amount"], p["octave"]) if daw == "reaper" else None
    shown = rchain if daw == "reaper" else chain
    alt = alternatives(p["family"], prefs)
    mixtxt = (f"; the whole mix there is also within {mn['total']:.1f} dB of bars {p['like_bars'][0]}-{p['like_bars'][1]}"
              if mn and mn["like"] is not None else "")
    track_desc = (f"on a new switched-off MIDI track '{p['part']} (colour: {p['family']})' holding the transcribed notes for those bars "
                  f"(transcribed by machine: check by ear)"
                  if p["family"] == "double" else
                  f"on a new switched-off track '{p['part']} (colour: {p['family']})' holding only those bars")
    col = dict(part=p["part"], family=p["family"], bar0=p["bar0"], bar1=p["bar1"], amount=p["amount"],
               role=p["role"], traits=p["traits"], octave=p["octave"], daw=daw,
               chain=[{k: c[k] for k in ("tag", "preset", "label", "set", "say")} for c in chain])
    if rchain is not None:
        col["reaper_chain"] = [{k: c[k] for k in ("effect", "label", "sliders", "say")} for c in rchain]
    out = dict(
        id=p["id"], tool="colour", kind=f"colour-{p['family']}", severity="info", track=p["part"],
        where=f"bars {p['bar0']}-{p['bar1']}", applies="set",
        problem=(f"{p['part']} in bars {p['bar0']}-{p['bar1']} sounds like it did in bars {p['like_bars'][0]}-{p['like_bars'][1]}: "
                 f"tone {nr['tone']:.1f} dB apart, texture {nr['texture']:.2f} octaves apart (measured){mixtxt}"),
        fix=(f"{p['family']}: " + "; ".join(f"{c['label']} ({c['say']})" for c in shown) +
             f", {track_desc}. "
             f"Why this family: {why(p['family'], p['part'], p['traits'], p['role'])}. An option, not a fix: turn it on and "
             f"listen" + (f". Free plug-ins you have that suit this: {', '.join(alt)} (add by hand; HypnoMix does not write a "
                          "plug-in into a project)" if alt else "")),
        colour=col,
        writable=True if daw == "reaper" else lib_ok)
    if daw == "reaper":
        out["edit"] = dict(op="colour", part=p["part"], family=p["family"], bar0=p["bar0"], bar1=p["bar1"],
                           amount=p["amount"], role=p["role"], traits=p["traits"], octave=p["octave"])
    return out


# ---------------------------------------------------------------- output
def md_report(src, how, secs, rows, same, props, fs, a, lines_warn):
    md = [f"# Colour: {src.name}", "",
          "Where a part repeats itself and the mix repeats with it, and what colour could be tried there. Measured, not heard:",
          f"'same' means within {a.static:g} dB-equivalents of the part's own earlier section (tone: mean dB apart over six bands; "
          "texture: octaves of difference in notes per bar, counted three-fold).", "",
          f"Sections ({how}): " + ", ".join(f"{lab} bars {x + 1}-{y}" for x, y, lab in secs), "",
          "## How much each part changes from section to section", "",
          "| part | plays in | mean change | verdict |", "|---|---|---|---|"]
    for name, info in sorted(same.items(), key=lambda kv: (kv[1]["mean_change"] is None, kv[1]["mean_change"] or 0)):
        mc = info["mean_change"]
        md.append(f"| {name} | {len(info['plays'])} of {len(secs)} sections | {'-' if mc is None else f'{mc:.1f} dB'} | "
                  + ("plays one section: nothing to compare" if mc is None else
                     ("sounds the same throughout" if info["static"] else "changes")) + " |")
    md += ["", "## Proposals", ""]
    if not fs:
        md.append("none: no part repeats itself closely enough (try a larger --static, or --block 8).")
    for f, p in zip(fs, props):
        md += [f"### {f['id']}: {p['part']}, bars {p['bar0']}-{p['bar1']}: {p['family']}", "", f"- Why here: {f['problem']}",
               f"- The chain: {f['fix']}"]
        if not f["writable"]:
            md.append("- Cannot be written into a set from here: Live's library was not found (pass --library). The report and clips still work.")
        md.append("")
    md += lines_warn
    return "\n".join(md) + "\n"


def write_pairs(od, props, fs, parts, spb, a, manifest):
    from hypnomix.workflow import ab as AB
    import soundfile as sf
    od = Path(od)
    od.mkdir(parents=True, exist_ok=True)
    for p, f in zip(props, fs):
        y = parts[p["part"]]
        t0, t1 = (p["bar0"] - 1) * 4 * spb, p["bar1"] * 4 * spb
        seg = y[int(t0 * SR):int(t1 * SR)]
        if len(seg) < SR:
            manifest[p["id"]] = dict(note="no preview: too little audio in these bars")
            continue
        win = int(min(len(seg), 4 * 4 * spb * SR))                      # the loudest four bars of the section
        hop = max(1, int(4 * spb * SR))
        starts = range(0, max(1, len(seg) - win + 1), hop)
        s0 = max(starts, key=lambda s: float(np.sum(seg[s:s + win] ** 2)))
        a_ = seg[s0:s0 + win]
        chain = [dict(set=c["set"]) for c in f["colour"]["chain"]]
        b_ = preview_model(a_, p["family"], chain, p["traits"])
        manifest[p["id"]] = AB.write_pair(od, p["id"], _stereo(a_), b_, SR,
                                          "the part alone through a model of the chain (an approximation: only Live plays the real devices)")


def track_name(c):
    """The new track's name, from a finding's `colour` dict."""
    return f"{c['part']} (colour: {c['family']} {c['bar0']}-{c['bar1']})"


def apply_to_set(root, src, props, fs, ids, tempo, lib, tweaks=None, parts=None, spb=None):
    from hypnomix.session import variations as V, beats as B
    from hypnomix.session import automation as aa
    bpb = aa.BPB
    spb = spb or (60.0 / tempo)
    added, notes = [], []
    for p, f in zip(props, fs):
        if p["id"] not in ids:
            continue
        t = getattr(parts, "tracks", {}).get(p["part"])
        if t is None:                        # no record of the track that was heard: the first audio track of that name
            t = next((x for x in root.find(".//Tracks") if x.tag == "AudioTrack"
                      and x.find("./Name/EffectiveName") is not None
                      and x.find("./Name/EffectiveName").get("Value") == p["part"]), None)
        if t is None:
            notes.append(f"{p['id']}: no audio track called {p['part']!r}: skipped")
            continue
        amount = (tweaks or {}).get(p["id"], {}).get("amount", p["amount"])
        steps = recipe(p["family"], p["traits"], p["role"], amount, p["octave"])
        name = track_name(p)
        if p["family"] == "double":
            from hypnomix.session import liveversion as LV
            ver = LV.version_of(root)
            if ver is not None and (ver[0], ver[1]) < (11, 3):
                notes.append(f"{p['id']}: not written: Drift requires Live 11.3 or later (this set was saved by Live {ver[3]})")
                continue
            y = (parts or {}).get(p["part"])
            if y is None:
                notes.append(f"{p['id']}: no audio for {p['part']} to transcribe: skipped")
                continue
            a_beat, b_beat = (p["bar0"] - 1) * bpb, p["bar1"] * bpb
            seg = y[int(a_beat * spb * SR):int(b_beat * spb * SR)]
            if len(seg) < int(0.1 * SR):
                notes.append(f"{p['id']}: too little audio in bars {p['bar0']}-{p['bar1']} to transcribe: skipped")
                continue
            from hypnomix.ears import midi as M
            try:
                midi_notes = M.transcribe_array(seg, SR, bpm=tempo)
            except ImportError as e:
                notes.append(f"{p['id']}: not written: {e}")
                continue
            if not midi_notes:
                notes.append(f"{p['id']}: no notes transcribed in bars {p['bar0']}-{p['bar1']}: skipped")
                continue
            clip_tpl = _midi_clip_template(root, lib)
            if clip_tpl is None:
                notes.append(f"{p['id']}: not written: no Live MidiClip template found (neither in this set nor in Live's library)")
                continue
            db_under = steps[0].get("db_under", 8.0)
            new, ev = new_midi_track(root, t, name, db_under, lib=lib)
            if new is None:
                notes.append(f"{p['id']}: not written: no Live MidiTrack template found (neither in this set nor in Live's DefaultLiveSet.als)")
                continue
            ok, n = add_chain(root, new, steps, lib, f"colour: {p['family']}")
            if not ok:
                root.find(".//Tracks").remove(new)
                notes.append(f"{p['id']}: not written: " + "; ".join(n))
                continue
            clip, n_notes = midi_clip_xml(midi_notes, tempo, a_beat, b_beat, f"{p['part']} double", template=clip_tpl)
            if n_notes == 0:
                root.find(".//Tracks").remove(new)
                notes.append(f"{p['id']}: no notes fell inside bars {p['bar0']}-{p['bar1']}: skipped")
                continue
            ev.append(clip)
            added.append(name)
            notes.append(f"{p['id']}: {name!r}: MIDI clip ({n_notes} notes, transcribed by machine: check by ear), "
                         + "; ".join(n) + f", {db_under:g} dB under {p['part']}; switched off")
            continue
        clips = bar_window_clips(V.plays(t, Path(src).parent, tempo, bpb), tempo, (p["bar0"] - 1) * bpb, p["bar1"] * bpb)
        if not clips:
            notes.append(f"{p['id']}: no clip of {p['part']} plays in bars {p['bar0']}-{p['bar1']}: skipped")
            continue
        new, ev = V.clone_track(root, t, name)
        ok, n = add_chain(root, new, steps, lib, f"colour: {p['family']}")
        if not ok:
            root.find(".//Tracks").remove(new)
            notes.append(f"{p['id']}: not written: " + "; ".join(n))
            continue
        for i, c in enumerate(sorted(clips, key=lambda c: float(c.get("Time")))):
            c.set("Id", str(i))
            ev.append(c)
        added.append(name)
        notes.append(f"{p['id']}: {name!r}: {len(clips)} clip(s), " + "; ".join(n) + "; switched off")
    return added, notes


def rpp_window_items(orig_chunk, t0, t1):
    """Deep-copied, trimmed ITEM chunks from orig_chunk that overlap [t0, t1) seconds."""
    from hypnomix.project import rpp_edit as E
    out = []
    for it in orig_chunk.chunks("ITEM"):
        pos = float(it.get("POSITION", default=0) or 0)
        length = float(it.get("LENGTH", default=0) or 0)
        s, e = max(pos, t0), min(pos + length, t1)
        if e - s < 1e-6:
            continue
        it2 = copy.deepcopy(it)
        E.fresh_ids(it2)
        it2.set("POSITION", s)
        it2.set("LENGTH", e - s)
        shift = s - pos
        if shift > 1e-9:
            # advance each take's SOFFS by shift * playrate so the audio stays locked to the timeline
            rate = 1.0
            for c in it2.children:
                if hasattr(c, "key") and c.key == "PLAYRATE" and len(c.tokens) > 1:
                    try:
                        rate = float(c.tokens[1]) or 1.0
                    except ValueError:
                        rate = 1.0
            offs = [ln for ln in it2.lines("SOFFS") if len(ln.tokens) > 1]
            for ln in offs:
                ln.set(float(ln.tokens[1]) + shift * rate, *ln.tokens[2:])
            if not offs:
                it2.set("SOFFS", shift * rate, after="LENGTH")
        out.append(it2)
    return out


def apply_to_rpp(proj, props, ids, tweaks=None, heard=None, parts=None):
    """Add each chosen colour proposal as a new muted track with REAPER stock JSFX (or transcribed MIDI for
    ``double``) right after its parent.
    `heard`: {part name: the track that was measured} (render_parts_rpp's `.tracks`), for projects where two tracks
    share a name."""
    from hypnomix.project import rpp, rpp_edit as E, rpp_midi as RM
    spb = 60.0 / proj.tempo
    bpb = proj.beats_per_bar
    tempo_map = RM.Tempo.from_root(proj.native)
    iid = RM.next_iid(proj.native)
    lvl_item = RM.track_level(proj.native) + RM.INDENT
    added, notes, copies = [], [], []
    for p in props:
        if p["id"] not in ids:
            continue
        orig = (heard or {}).get(p["part"]) or next((t for t in proj.tracks if t.name == p["part"]), None)
        if orig is None:
            notes.append(f"{p['id']}: no track called {p['part']!r}: skipped")
            continue
        t0, t1 = (p["bar0"] - 1) * bpb * spb, p["bar1"] * bpb * spb
        amount = (tweaks or {}).get(p["id"], {}).get("amount", p["amount"])
        steps = reaper_recipe(p["family"], p["traits"], p["role"], amount, p.get("octave", "auto"))
        name = track_name(p)
        if p["family"] == "double":
            y = (parts or {}).get(p["part"])
            if y is None:
                y = proj.render(orig, sr=SR, length=t1 + spb)
            if y is None or len(y) == 0:
                notes.append(f"{p['id']}: no audio for {p['part']} to transcribe: skipped")
                continue
            seg = np.asarray(y, dtype=np.float32)[int(t0 * SR):int(t1 * SR)]
            if len(seg) < int(0.1 * SR):
                notes.append(f"{p['id']}: too little audio in bars {p['bar0']}-{p['bar1']} to transcribe: skipped")
                continue
            from hypnomix.ears import midi as M
            try:
                midi_notes = M.transcribe_array(seg, SR, bpm=proj.tempo)
            except ImportError as e:
                notes.append(f"{p['id']}: not written: {e}")
                continue
            if not midi_notes:
                notes.append(f"{p['id']}: no notes transcribed in bars {p['bar0']}-{p['bar1']}: skipped")
                continue
            q0 = tempo_map.qn(t0)
            end_qn = max(0.25, tempo_map.qn(t1) - q0)
            notes_q = []
            for s_sec, e_sec, pitch, amp, *_ in midi_notes:
                try:
                    s_f, e_f, p_f, a_f = float(s_sec), float(e_sec), float(pitch), float(amp)
                except (TypeError, ValueError):
                    continue
                if not (math.isfinite(s_f) and math.isfinite(e_f) and math.isfinite(p_f) and math.isfinite(a_f)):
                    continue
                if e_f <= s_f:
                    continue
                sq = s_f * float(proj.tempo) / 60.0
                if not math.isfinite(sq) or sq < 0.0 or sq >= end_qn:
                    continue
                eq_raw = e_f * float(proj.tempo) / 60.0
                if not math.isfinite(eq_raw):
                    continue
                eq = min(end_qn, max(sq + 1.0 / 32.0, eq_raw))
                p_clamped = int(round(min(127.0, max(0.0, p_f))))
                vel = int(round(min(127.0, max(1.0, a_f * 127.0))))
                notes_q.append((sq, eq, p_clamped, vel, 0))
            if not notes_q:
                notes.append(f"{p['id']}: no notes fell inside bars {p['bar0']}-{p['bar1']}: skipped")
                continue
            key = f"colour-double|{orig.name}|{p['bar0']}-{p['bar1']}|{len(notes_q)}"
            item_lines, info = RM.midi_item(lvl_item, t0, notes_q, end_qn, tempo_map, f"{p['part']} double", key, iid, q0)
            iid += 1
            item_chunk = rpp.parse("<X\n" + "\n".join(item_lines) + "\n>").children[0]
            db_under = float(steps[0].get("db_under", 8.0)) if steps else 8.0
            chunk = copy.deepcopy(orig.native)
            E.fresh_ids(chunk)
            chunk.set("MUTESOLO", 1, 0, 0)                      # switched off by default
            chunk.children = [c for c in chunk.children if not (isinstance(c, rpp.Chunk) and c.name in ("ITEM", "FXCHAIN"))]
            vp = chunk.line("VOLPAN")
            if vp is not None and len(vp.tokens) >= 2:
                try:
                    p_vol = float(vp.tokens[1])
                except ValueError:
                    p_vol = 1.0
                new_vol = max(1e-4, p_vol * (10.0 ** (-db_under / 20.0)))
                vp.set(new_vol, *vp.tokens[2:])
            chunk.add(item_chunk)
            copies.append((orig, chunk, name))
            added.append(name)
            notes.append(f"{p['id']}: {name!r}: MIDI item ({info['notes']} notes, transcribed by machine: check by ear), "
                         f"{db_under:g} dB under {p['part']}; add your favourite synth/keys plug-in; switched off")
            continue
        items = rpp_window_items(orig.native, t0, t1)
        if not items:
            notes.append(f"{p['id']}: no item of {p['part']} plays in bars {p['bar0']}-{p['bar1']}: skipped")
            continue
        chunk = copy.deepcopy(orig.native)
        E.fresh_ids(chunk)
        chunk.set("MUTESOLO", 1, 0, 0)                      # switched off by default
        chunk.children = [c for c in chunk.children if not (isinstance(c, rpp.Chunk) and c.name == "ITEM")]
        for st in steps:
            E.add_jsfx(chunk, st["effect"], st["sliders"], f"colour: {p['family']}")
        for it in items:
            chunk.add(it)
        copies.append((orig, chunk, name))
        added.append(name)
        notes.append(f"{p['id']}: {name!r}: {len(items)} item(s), " +
                     "; ".join(f"{st['label']} ({st['say']})" for st in steps) + "; switched off")
    if copies:
        E.insert_copies(proj, copies)
    return added, notes


def parse_tweaks(items, ids):
    """--tweak "colour-2:amount=0.3" -> {"colour-2": {"amount": 0.3}}. A tweak that names no proposal of this run, or
    gives an amount that is not a number from 0 to 1, ends the run with one sentence (it used to be ignored, or clamped,
    while the run said it had written the set). Other words after the colon are the person's own note and are left alone."""
    out = {}
    for it in items or []:
        fid, _, kv = it.partition(":")
        fid = fid.strip()
        if fid not in ids:
            sys.exit(f"--tweak {it!r}: no proposal called {fid!r} in this run (write it like colour-2:amount=0.3; "
                     f"this run's are {', '.join(ids) or 'none'})")
        for pair in kv.replace(" ", ",").split(","):
            k, _, x = pair.partition("=")
            if k.strip() == "amount":
                try:
                    v = float(x)
                except ValueError:
                    v = float("nan")
                if not 0 <= v <= 1:
                    sys.exit(f"--tweak {it!r}: the amount must be a number from 0 to 1")
                out[fid] = {"amount": v}
    return out


def _usable_tempo(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


def main():
    ap = argparse.ArgumentParser(prog="hypnomix colour", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("als")
    ap.add_argument("--part", action="append", default=[])
    ap.add_argument("--family", action="append", choices=FAMILIES, default=[])
    ap.add_argument("--max", type=int, default=3)
    ap.add_argument("--per-part", type=int, default=1, dest="per_part")
    ap.add_argument("--amount", type=float, default=0.5)
    ap.add_argument("--static", type=float, default=2.0)
    ap.add_argument("--block", type=int)
    ap.add_argument("--octave", choices=("auto", "up", "down"), default="auto")
    ap.add_argument("--mix")
    ap.add_argument("--library")
    ap.add_argument("--no-clips", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--json")
    ap.add_argument("--plan", nargs="?", const=True)
    ap.add_argument("--apply", metavar="NEW.als")
    ap.add_argument("--ids")
    ap.add_argument("--tweak", action="append", default=[], help='"colour-2:amount=0.3" (repeatable)')
    ap.add_argument("--prefs-file", help=argparse.SUPPRESS)
    from hypnomix.session import liveversion as LV; LV.add_force_flag(ap)
    a = ap.parse_args()
    if not 0 <= a.amount <= 1:
        sys.exit("--amount is between 0 and 1")
    if a.block is not None and a.block < 0:
        sys.exit("--block is a number of bars, 1 or more")      # a negative step cut the song into no sections at all
    if a.static != a.static:
        sys.exit("--static is a number of dB")
    from hypnomix.session import automation as aa, beats as B
    from hypnomix.core.paths import out_at
    from hypnomix.workflow import prefs as PF
    src = Path(a.als)
    from hypnomix import project as PJ
    if src.suffix.lower() == ".ardour" or PJ.ardour_session(src) is not None:
        from hypnomix.session import colour_ardour as CA
        a.daw = "ardour"
        return CA.run(src, a)
    ext = src.suffix.lower()
    if ext not in (".als", ".rpp"):
        print("colour supports Live sets (.als), REAPER projects (.rpp) and HypnoDAW sessions (.ardour) only; other project types are not supported yet.",
              file=sys.stderr)
        sys.exit(2)
    daw = "reaper" if ext == ".rpp" else "live"
    a.daw = daw
    if daw == "reaper":
        from hypnomix.project import reaper as RP, rpp as RPP, rpp_edit as RE
        try:
            proj = RP.read(src)
        except Exception as e:
            print(f"could not read REAPER project {src.name}: {e}", file=sys.stderr)
            sys.exit(2)
        tempo = proj.tempo
        if not _usable_tempo(tempo) or not _usable_tempo(proj.beats_per_bar):
            sys.exit(f"{src.name}: this project has no readable tempo or time signature, so its bars cannot be measured")
        if proj.tempo_changes:
            print("this project has tempo automation: colour needs a constant tempo (bars are measured on the grid)",
                  file=sys.stderr)
            sys.exit(2)
        parts, warn, spb, N = render_parts_rpp(proj)
    else:
        tree = aa.load(src)
        root = tree.getroot()
        try:
            tempo = B.set_tempo(root)
        except (AttributeError, TypeError, ValueError):
            tempo = None
        if not _usable_tempo(tempo):
            sys.exit(f"{src.name}: this set has no readable tempo, so its bars cannot be measured")
        if B.tempo_points(root):
            sys.exit("this set has tempo automation: colour needs a constant tempo (bars are measured on the grid)")
        parts, warn, spb, N = render_parts(root, src, tempo)
    if len(parts) < 1:
        sys.exit("no audio track plays in this project" if daw == "reaper" else "no audio track plays in this set")
    if a.mix:
        import soundfile as sf
        import librosa
        try:
            m, msr = sf.read(a.mix, dtype="float32", always_2d=True)
        except Exception as e:
            why = str(e).strip().splitlines()[-1][:120] if str(e).strip() else type(e).__name__
            sys.exit(f"--mix {Path(a.mix).name}: could not be read ({why})")
        if not len(m):
            sys.exit(f"--mix {Path(a.mix).name}: holds no audio")
        m = np.nan_to_num(m, nan=0.0, posinf=0.0, neginf=0.0)
        mix = librosa.resample(m.mean(axis=1), orig_sr=msr, target_sr=SR) if msr != SR else m.mean(axis=1)
        mix = np.pad(mix, (0, max(0, N - len(mix))))[:N]
    else:
        mix = np.sum([y[:N] for y in parts.values()], axis=0)
    props, secs, rows, same, mixrow, how = propose(parts, mix, spb, N, a)
    prefs = PF.load(a.prefs_file)
    lib = None if daw == "reaper" else find_library(a.library)
    tw = parse_tweaks(a.tweak, [p["id"] for p in props])
    for p in props:
        p["amount"] = tw.get(p["id"], {}).get("amount", p["amount"])
    fs = [finding(p, prefs, lib is not None, daw=daw) for p in props]

    print(f"{src.name}: {tempo:g} BPM, {len(parts)} parts, {len(secs)} sections ({how})\n")
    print(f"{'part':<24} {'plays':>9} {'changes by':>11}  verdict")
    for name, info in sorted(same.items(), key=lambda kv: (kv[1]["mean_change"] is None, kv[1]["mean_change"] or 0)):
        mc = info["mean_change"]
        print(f"{name[:24]:<24} {len(info['plays']):>3}/{len(secs):<5} {'-' if mc is None else f'{mc:.1f} dB':>11}  "
              + ("one section only" if mc is None else ("sounds the same throughout" if info["static"] else "changes")))
    print()
    if not fs:
        print(f"no proposals: no part repeats an earlier section within {a.static:g} dB (try --static {a.static + 1.5:g} or --block 8)")
    for f in fs:
        print(f"  {f['id']:<9} {f['track'][:22]:<22} {f['where']:<14} {f['kind'].split('-', 1)[1]:<9} {f['fix'].split(', on a new')[0].split(': ', 1)[1]}")
    if daw == "live":
        if fs and lib is None:
            print("\nLive's library was not found: the proposals cannot be written into a set (pass --library DIR).")
        if lib is not None and fs:
            print(f"\nchains start from Live's own library presets ({lib})")
    elif fs:
        print("\nchains use REAPER's stock JSFX effects")

    od = out_at(a.out, "colour", src.stem)
    manifest = {}
    if not a.no_clips and fs:
        write_pairs(od / "clips", props, fs, parts, spb, a, manifest)
        print(f"\nbefore / after clips: {od / 'clips'}")
    ATOMIC.write_text(od / "COLOUR.md", md_report(src, how, secs, rows, same, props, fs, a, [f"Not heard: {len(warn)} problem(s) rendering the tracks" if warn else ""]), backup=False)
    doc = dict(tool="colour", set=str(src), tempo=tempo, sections=[dict(bars=[x + 1, y], label=lab) for x, y, lab in secs],
               parts={n: dict(mean_change=i["mean_change"], static=i["static"], plays=i["plays"]) for n, i in same.items()},
               findings=fs, ab=manifest)
    ATOMIC.write_text(od / "colour.json", json.dumps(doc, indent=1, default=str), backup=False)
    if a.json:
        ATOMIC.write_text(a.json, json.dumps(doc, indent=1, default=str), backup=False)
    print(f"\n{len(fs)} proposal(s) → {od}")

    if a.plan:
        from hypnomix.workflow import plan as PL
        sd = PL.scan_dir(a.plan if isinstance(a.plan, str) else None, src, " (colour)")
        PL.write(sd, "colour", src, fs, ["colour: every proposal is an OPTION on a new switched-off track",
                                         f"colour: sections from {how}"])
        sj = Path(sd) / "scan.json"
        try:                             # a scan.json cut short (a crash, a full disk) is written again, not a crash here
            info = json.loads(sj.read_text(encoding="utf-8")) if sj.exists() else {}
        except (OSError, ValueError):
            info = {}
        if not isinstance(info, dict):
            info = {}
        info.update(mode="set", mix=a.mix, colour_args=colour_args(a))
        ATOMIC.write_text(sj, json.dumps(info, indent=1), backup=False)   # whole or not at all: the fix step reads it
        if manifest:
            (Path(sd) / "ab").mkdir(exist_ok=True)
            import shutil
            for f in (od / "clips").glob("*.wav"):
                shutil.copyfile(f, Path(sd) / "ab" / f.name)
            ATOMIC.write_text(Path(sd) / "ab" / "ab.json", json.dumps(manifest, indent=1), backup=False)

    if a.apply:
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in str(a.apply)):
            sys.exit("invalid characters in --apply output path")
        out = Path(a.apply)
        want = {x.strip() for x in (a.ids or "").split(",") if x.strip()}
        if not want:
            sys.exit("say which proposals: --ids colour-1,colour-3 (none is added by default)")
        unknown = want - {p["id"] for p in props}
        if unknown:
            sys.exit(f"no such proposal: {', '.join(sorted(unknown))} (this run's are {', '.join(p['id'] for p in props) or 'none'})")
        if daw == "reaper":
            if out.suffix.lower() != ".rpp":
                print("a REAPER project is written as a new .rpp: give --apply a name ending in .rpp", file=sys.stderr)
                sys.exit(2)
            if RPP.same_file(out, src):
                sys.exit("refusing to overwrite the original project; give a new file name")
            out = RPP.free_name(out)
            added, notes = apply_to_rpp(proj, props, want, tw, heard=getattr(parts, "tracks", None), parts=parts)
            for n in notes:
                print("  " + n)
            if not added:
                sys.exit("nothing was added")
            RPP.save(proj.native, out)
            errs = RE.check(src, out, added=added)
            if errs:
                bad = RPP.free_name(out.with_name(out.stem + " (BROKEN, do not open).rpp"))
                out.rename(bad)
                sys.exit("structure check failed: " + "; ".join(errs))
            print(f"structure OK; wrote {out.name}: {len(added)} new switched-off track(s)")
        else:
            if out.resolve() == src.resolve():
                sys.exit("refusing to overwrite the set; give a new file name")
            if lib is None and not any(True for _ in root.iter("Saturator")):
                print("note: Live's library was not found; only devices already in the set can be copied", file=sys.stderr)
            added, notes = apply_to_set(root, src, props, fs, want, tempo, lib, tw, parts=parts, spb=spb)
            for n in notes:
                print("  " + n)
            if not added:
                sys.exit("nothing was added")
            ok = B.finish(tree, src, out, added=added)
            print(f"wrote {out.name}: {len(added)} new switched-off track(s)" if ok else "")
            if not ok:
                sys.exit(1)


def colour_args(a):
    """The options a later run must repeat to find the same proposals again (fix re-finds them by position)."""
    out = []
    for x in a.part:
        out += ["--part", x]
    for x in a.family:
        out += ["--family", x]
    out += ["--max", str(a.max), "--per-part", str(a.per_part), "--amount", str(a.amount), "--static", str(a.static),
            "--octave", a.octave]
    if a.block:
        out += ["--block", str(a.block)]
    if a.library:
        out += ["--library", a.library]
    return out


if __name__ == "__main__":
    main()
