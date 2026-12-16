#!/usr/bin/env python3
"""Loops mode: pick the best sections across stems or long takes to loop, align their edges, make variations,
and put them in Session slots of a new set.

  hypnomix loopset STEMS_DIR [--bpm B] [--downbeat S] [--bars 1 2 4 8] [--top 6] [--rows 8] [--variations 4]
                   [--anchor NAME] [--complexity subtle|normal|complex] [--out DIR] [--seed N] [--json [OUT.json]]
  hypnomix loopset STEMS_DIR --set SET.als --apply NEW.als
  hypnomix loopset --takes SET.als [--tracks "a,b"] [--per-track 6] [--rows 8] [--bars 2,4,8] [--variations 3]
                   [--combos 16] [--seed N] [--out DIR] [--apply NEW.als] [--json [OUT.json]]

STEMS_DIR holds the stems exported from the song (WAV/AIFF/FLAC, "export all individual tracks" in Live), all
starting at the song's bar 1. The tempo and the first bar line come from the drum stem (the stem named drums,
kick, snare ...; else the sum of all stems) unless you give --bpm / --downbeat. The tempo used is printed.

Every window of 1, 2, 4 and 8 bars (--bars) that starts on a bar line is scored:

  seam      how well the end leads back into the start, on every stem (spectrum match of what follows the
            window with the window's first beat, and level match), weighted by how loud the stem is
  section   steady energy, few silent stems, bars that repeat the same pattern
  tune      pitch consistency against the track's own median tuning on pitched stems (drums skipped)
  timing    onset deviation from the track's own groove (never punished for human swing or lay-back)

Sections are labeled Intro / Verse / Chorus / Bridge / Outro from bar-level chroma + MFCC self-similarity and
energy (`hypnomix.session.songparts`). Each pick gets a `part` field and scene headers use names such as
`Chorus 1 · 4b` (no accidental BPM text).

Windows where most stems are silent are skipped. The best --top are kept, not overlapping each other, from
different sections first. For each pick the stems share the same edges (the first downbeat lands on the
clip start, no hit of the next bar sticks to the end: see `hypnomix loopedges`) and every stem is cut.

Variations (--variations, default 4) are made on the anchor stem only (--anchor, default the drums); the other
stems stay as they are. Odd numbers are slice changes on 16 slices a bar (copy a slice to another step, reverse
one, repeat the start of one 2-4 times, dip the volume of one), even numbers are a fill on the loop's last bar.
--complexity sets how many changes a bar gets (subtle 1-2, normal 2-4, complex 4-8) and how big the fills are.
The first downbeat slice is never touched. Same --seed, same variations.

Output: "<rank> <section> <bars>b/<stem>.wav", ".../variations/<stem> v<n> <kind>.wav", LOOPSET.md and
loopset.json. With --set and --apply a NEW set is written: for each stem that matches a track by name, a new
track "<track> loops" right after it whose Session slots hold the picks (ordered by song part then rank, 8
scene rows by default or --rows N; extra scenes are created automatically in the new set) and the anchor's
variations in the rows below, warped to the set's tempo, looping, named. The original set is never changed.
Close the set before --apply.

Takes mode (--takes SET.als): for a Live set with long takes recorded to a click on audio or MIDI tracks (main
lane and Live 12 take lanes; disabled clips and clips under 8 bars are skipped). Audio take clips are rendered
as Live plays them and edge-aligned with `loopedges`; MIDI take clips are windowed on the same bar grid with
human-feel edge fixes (only the first note nudges onto the clip start if within 1/16, interior notes are never
quantised, and any note crossing the loop end is trimmed cleanly). Per track, the best bar-aligned windows
(--bars, default 2,4,8) are scored on seam, section stability, pitch accuracy (pitched audio), and groove
consistency against the track's own pocket, labeled by song part, and placed into 8 Session scene rows by
default (--rows N to add more), ordered by song part then rank (e.g. `Verse 1 · 4b`, `Chorus 1 · 4b`,
`Bridge 1 · 4b`). Extra scenes are written into the NEW set automatically. Pass --json to print a machine-
readable summary for the HypnoMix Studio Arranger panel or assistant.
"""
import argparse, concurrent.futures, contextlib, copy, io, json, math, re, sys, tempfile
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import soundfile as sf

from hypnomix.core import args as A
from hypnomix.session import beats as B
from hypnomix.session import loopedges as LE
from hypnomix.session import turnaround_fx as TX
from hypnomix.session import loops as LP
from hypnomix.session import songparts as SP
from hypnomix.session.variations import DRUM_WORDS

EXTS = (".wav", ".aif", ".aiff", ".flac")
SILENT = 1e-3              # a stem quieter than this (RMS, about -60 dBFS) counts as silent
XFADE_MS = 2.0
CHANGES = {"subtle": (1, 2), "normal": (2, 4), "complex": (4, 8)}      # slice changes per bar
FILL_LEVEL = {"subtle": 1, "normal": 2, "complex": 3}
SLICES = 16
PAD_S = 0.25               # context kept around a window when finding its edges
HEAD_S = 0.08
TAIL_S = 0.05
BANDS = 24
DEFAULT_ROWS = 8
MIDI_NUDGE_BEATS = 0.25    # 1/16 note (quarter-note beats)
MIDI_END_GUARD = 1.0 / 128.0
_POINTEE_TAG_RE = re.compile(r"Targets?(?:\.\d+)?$")


def _is_pointee_tag(tag):
    """True for Live XML elements whose `Id` lives in the set's PointeeId namespace."""
    return tag == "Pointee" or bool(_POINTEE_TAG_RE.search(tag))


def clean(s):
    return re.sub(r'[\\/:*?"<>|]', "-", s).strip()


# ---------------------------------------------------------------- reading
def load_stems(folder):
    files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in EXTS and not p.name.startswith("."))
    if not files:
        sys.exit(f"no audio stems (WAV/AIFF/FLAC) in {folder}")
    stems, sr = {}, None
    for p in files:
        y, r = sf.read(str(p), always_2d=True, dtype="float32")
        if sr is None:
            sr = r
        elif r != sr:
            sys.exit(f"{p.name} is {r} Hz but the others are {sr} Hz: export all stems at one sample rate")
        name = p.stem
        while name in stems:
            name += "_"
        stems[name] = y
    n = max(len(y) for y in stems.values())
    for k, y in stems.items():
        if len(y) < n:
            stems[k] = np.pad(y, ((0, n - len(y)), (0, 0)))
    return stems, sr


def _mono_arr(y):
    """Fast stereo-or-multichannel float32 downmix to 1D mono."""
    a = np.asarray(y, dtype=np.float32)
    if a.ndim == 1:
        return a
    if a.shape[1] == 2:
        return (a[:, 0] + a[:, 1]) * np.float32(0.5)
    if a.shape[1] == 1:
        return a[:, 0]
    return a.mean(axis=1)


def rms(x):
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if len(x) else 0.0


def is_drum(name):
    return any(w in name.lower() for w in DRUM_WORDS)


def pick_drums(stems):
    d = [k for k in stems if is_drum(k)]
    return max(d, key=lambda k: rms(stems[k])) if d else None


def find_stem(stems, name):
    low = name.lower()
    for k in stems:
        if k.lower() == low:
            return k
    hit = [k for k in stems if low in k.lower()]
    return hit[0] if len(hit) == 1 else None


def grid(stems, sr, bpm, downbeat, bpb, drums):
    """(bpm, first bar line in seconds, how it was found)."""
    if bpm is not None and downbeat is not None:
        return float(bpm), float(downbeat), "given"
    with tempfile.TemporaryDirectory(prefix="hypnomix-loopset-") as td:
        f = Path(td) / "grid.wav"
        y = stems[drums] if drums else sum(_mono_arr(y) for y in stems.values()).reshape(-1, 1)
        if not drums:
            y = y / max(1e-9, float(np.abs(y).max()))
        sf.write(str(f), y, sr, subtype="FLOAT")
        try:
            m = B.track(f, bpb=bpb, bpm=bpm, downbeat=downbeat)
        except ValueError as e:
            sys.exit(f"could not follow the beat ({e}): give --bpm and --downbeat")
    how = "from the " + (f"drum stem {drums!r}" if drums else "sum of the stems")
    b = float(bpm) if bpm is not None else float(m["bpm"])
    d = float(downbeat) if downbeat is not None else float(m["bars"][0]) if len(m["bars"]) else 0.0
    return b, d, how


# ---------------------------------------------------------------- scoring
_SPEC_CACHE = {}


def _spec_plan(n, sr):
    key = (int(n), int(sr))
    plan = _SPEC_CACHE.get(key)
    if plan is None:
        win = np.hanning(n)
        f = np.fft.rfftfreq(n, 1.0 / sr)
        edges = np.geomspace(60, min(16000, sr / 2 - 1), BANDS + 1)
        mask = (f >= edges[0]) & (f < edges[-1])
        bin_idx = np.searchsorted(edges[1:], f[mask], side="right")
        ok = bin_idx < BANDS
        mask_idx = np.flatnonzero(mask)[ok]
        bin_idx = bin_idx[ok]
        plan = (win, mask_idx, bin_idx)
        _SPEC_CACHE[key] = plan
    return plan


def _spec(x, sr):
    """24 log-spaced band levels (dB) of a short stretch, centred; None when it is silent."""
    if len(x) < 64 or rms(x) < 1e-5:
        return None
    win, mask_idx, bin_idx = _spec_plan(len(x), sr)
    S = np.abs(np.fft.rfft(x * win))
    v = np.bincount(bin_idx, weights=S[mask_idx], minlength=BANDS).astype(np.float64)
    v = 20 * np.log10(v + 1e-6)
    return v - v.mean()


def _corr(a, b):
    if a is None and b is None:
        return 1.0
    if a is None or b is None:
        return 0.0
    d = np.linalg.norm(a) * np.linalg.norm(b)
    return float(a @ b / d) if d > 1e-9 else 1.0


def _ensure_librosa_ready():
    """Import librosa eagerly before spawning worker threads to avoid lazy-loader import races."""
    import librosa
    _ = librosa.stft
    _ = librosa.onset.onset_strength
    _ = librosa.feature.chroma_stft
    _ = librosa.feature.mfcc


def analyse(stems, sr, bpm, down, bpb, track_name=None, groove_tmpl=None, tune_ref=None, pitch_frames=None):
    """Per bar line and stem: the spectrum of the first 80 ms and the level of the last 50 ms before it;
    per bar: pattern vector, level, song-part labels, onset groove data, and pitch frames."""
    n = len(next(iter(stems.values())))
    spb = 60.0 / float(bpm)
    bar = spb * bpb
    nbars = int((n / sr - down) // bar)
    line = lambda j: int(round((down + j * bar) * sr))
    hs, ts = int(HEAD_S * sr), int(TAIL_S * sr)
    names = list(stems)
    mono = {k: _mono_arr(y) for k, y in stems.items()}
    total = {k: rms(mono[k]) for k in names}
    mix = sum(mono.values())
    beats = down + np.arange(nbars * bpb + 1) * spb

    def _analyse_stem(k):
        mk = mono[k]
        hk = [_spec(mk[line(j): line(j) + hs], sr) if line(j) + hs <= n else None for j in range(nbars + 1)]
        tk = [rms(mk[max(0, line(j) - ts): line(j)]) for j in range(nbars + 1)]
        bk = np.array([rms(mk[line(j): line(j + 1)]) for j in range(nbars)])
        if total[k] < SILENT:
            ob = np.zeros(0, dtype=np.float64)
            gr = SP.groove_template(ob, bpb)
            pf = (np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64))
            tr = 0.0
            return hk, tk, bk, ob, gr, pf, tr
        mf = SP._resample_feat(mk, sr)
        ob = SP.audio_onsets_beats(mf, SP.SR_FEAT, down, spb)
        gr = groove_tmpl if (groove_tmpl is not None and len(names) == 1) else SP.groove_template(ob, bpb)
        eff_name = track_name if (track_name is not None and len(names) == 1) else k
        if is_drum(eff_name):
            pf = (np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64))
            tr = 0.0
        else:
            pf = pitch_frames if (pitch_frames is not None and len(names) == 1) else SP.audio_pitch_frames(mf, SP.SR_FEAT)
            tr = float(tune_ref) if (tune_ref is not None and len(names) == 1) else SP.tune_reference(pf[1])
        return hk, tk, bk, ob, gr, pf, tr

    if len(names) > 1 and n >= sr:
        _ensure_librosa_ready()
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(names) + 2)) as ex:
            fut_pat = ex.submit(LP.bar_patterns, mix, sr, beats, 0, bpb)
            fut_parts = ex.submit(SP.detect_audio, mix, sr, bpm, down, bpb, nbars=nbars)
            stem_futs = {k: ex.submit(_analyse_stem, k) for k in names}
            P, level, _ = fut_pat.result()
            parts_info = fut_parts.result()
            stem_res = {k: stem_futs[k].result() for k in names}
    else:
        P, level, _ = LP.bar_patterns(mix, sr, beats, 0, bpb)
        parts_info = SP.detect_audio(mix, sr, bpm, down, bpb, nbars=nbars)
        stem_res = {k: _analyse_stem(k) for k in names}

    lab = LP.grooves(P) if len(P) else []
    head, tail, bar_rms, onsets, grooves, pitch, tune_refs = {}, {}, {}, {}, {}, {}, {}
    for k in names:
        hk, tk, bk, ob, gr, pf, tr = stem_res[k]
        head[k], tail[k], bar_rms[k] = hk, tk, bk
        onsets[k], grooves[k], pitch[k], tune_refs[k] = ob, gr, pf, tr

    return dict(n=n, sr=sr, bpm=float(bpm), spb=spb, down=float(down), bpb=bpb, bar=bar, nbars=nbars,
                line=line, head=head, tail=tail, bar_rms=bar_rms, total=total, P=P, level=level, lab=lab,
                names=names, parts=parts_info["bars"], sections=parts_info["sections"],
                onsets=onsets, grooves=grooves, pitch=pitch, tune_ref=tune_refs, mix_mono=mix)


def score_windows(an, sizes, track_name=None):
    names = an["names"]
    w = {k: (an["total"][k] if an["total"][k] >= SILENT else 0.0) for k in names}
    ws = sum(w.values())
    if ws <= 0:
        return []
    w = {k: v / ws for k, v in w.items()}
    ever = [k for k in names if (an["bar_rms"][k] >= SILENT).any()]
    P, level, nb = an["P"], an["level"], an["nbars"]
    loud = level > (np.median(level) - 18) if len(level) else np.zeros(0, bool)
    parts = an.get("parts") or ["Verse"] * nb
    bpb = an["bpb"]
    spb = an["spb"]
    down = an["down"]
    bar_s = an["bar"]
    out = []
    db = lambda v: 20 * math.log10(v + 1e-6)
    for L in sizes:
        for i in range(0, nb - L + 1):
            if not loud[i: i + L].all():
                continue
            act = [k for k in ever if (an["bar_rms"][k][i: i + L] >= SILENT).mean() >= 0.5]
            if not ever or len(act) * 2 < len(ever):
                continue                                  # most stems are silent here
            if i + L < nb:
                seam_c = sum(w[k] * max(0.0, _corr(an["head"][k][i], an["head"][k][i + L])) for k in names)
                seam_l = sum(w[k] * math.exp(-abs(db(an["tail"][k][i + L]) - db(an["tail"][k][i])) / 6.0) for k in names)
            else:
                seam_c = seam_l = 0.5                     # the song ends here: nothing follows to compare
            seam = 0.5 * seam_c + 0.5 * seam_l
            body = P[i: i + L]
            if L == 1:
                nbr = [float(P[i] @ P[j]) for j in (i - 1, i + 1) if 0 <= j < len(P)]
                alike = float(np.mean(nbr)) if nbr else 1.0
            else:
                alike = float(np.mean([body[a] @ body[b] for a in range(L) for b in range(a + 1, L)]))
            stable = math.exp(-float(np.std(level[i: i + L])) / 3.0) if L > 1 else 1.0
            active = len(act) / len(ever)
            quality = 0.35 * max(0.0, alike) + 0.3 * stable + 0.35 * active

            # Groove-referenced timing score & semitone tune score across active stems
            start_b, end_b = i * bpb, (i + L) * bpb
            start_s, end_s = down + i * bar_s, down + (i + L) * bar_s
            t_scores, t_devs, t_ws = [], [], []
            p_scores, p_devs, p_ws = [], [], []
            for k in act:
                ts, td = SP.window_timing_score(an["onsets"][k], an["grooves"][k], spb, start_b, end_b)
                if ts is not None:
                    t_scores.append(ts); t_devs.append(td); t_ws.append(max(w[k], 1e-6))
                eff_name = track_name if (track_name is not None and len(names) == 1) else k
                if not is_drum(eff_name):
                    ps, pd = SP.window_tune_score(
                        an["pitch"][k], start_s, end_s, ref_cents=an.get("tune_ref", {}).get(k)
                    )
                    if ps is not None:
                        p_scores.append(ps); p_devs.append(pd); p_ws.append(max(w[k], 1e-6))

            timing_score = round(float(np.average(t_scores, weights=t_ws)), 3) if t_scores else None
            timing_dev_ms = round(float(np.average(t_devs, weights=t_ws)), 1) if t_devs else None
            tune_score = round(float(np.average(p_scores, weights=p_ws)), 3) if p_scores else None
            tune_dev_cents = round(float(np.average(p_devs, weights=p_ws)), 1) if p_devs else None
            score = SP.fold_performance_score(seam, quality, tune_score, timing_score)

            g = max(set(an["lab"][i: i + L]), key=an["lab"][i: i + L].count)
            part = SP.window_part(parts, i, L)
            out.append(dict(bar=i + 1, bars=L, seam=round(seam, 3), seam_corr=round(seam_c, 3), seam_level=round(seam_l, 3),
                            alike=round(alike, 3), stable=round(stable, 3), active=round(active, 3),
                            quality=round(quality, 3), tune_score=tune_score, tune_dev_cents=tune_dev_cents,
                            timing_score=timing_score, timing_dev_ms=timing_dev_ms,
                            score=score, part=part, section="ABCDEFGHIJKLMNOPQRSTUVWXYZ"[g % 26]))
    return out


def _audio_corr_dup(a, b, ra, rb, thr=0.99):
    """True when two same-length mono audio windows have Pearson correlation > `thr`
    (allowing up to +/-2 samples of bar-line rounding jitter)."""
    if max(ra, rb) < 1e-9:
        return True
    if min(ra, rb) / max(ra, rb) < 0.90:
        return False
    m = min(len(a), len(b))
    if m < 16:
        return False
    # Fast coarse check on ~4096 strided samples before full correlation
    step = max(1, m // 4096)
    if step > 1:
        ua = a[:m:step] - float(a[:m:step].mean())
        vb = b[:m:step] - float(b[:m:step].mean())
        da = float(np.linalg.norm(ua)) * float(np.linalg.norm(vb))
        if da > 1e-12:
            best_fast = float(ua @ vb / da)
            for lag in (-1, 1):
                if abs(lag) < len(ua):
                    u2 = ua[max(0, lag): len(ua) + min(0, lag)]
                    v2 = vb[max(0, -lag): len(vb) + min(0, -lag)]
                    d2 = float(np.linalg.norm(u2)) * float(np.linalg.norm(v2))
                    if d2 > 1e-12:
                        best_fast = max(best_fast, float(u2 @ v2 / d2))
            if best_fast < thr - 0.05:
                return False
    for lag in (0, -1, 1, -2, 2):
        u = a[max(0, lag): m + min(0, lag)]
        v = b[max(0, -lag): m + min(0, -lag)]
        u = u - float(u.mean())
        v = v - float(v.mean())
        denom = float(np.linalg.norm(u)) * float(np.linalg.norm(v))
        if denom > 1e-12 and float(u @ v / denom) > thr:
            return True
    return False


def _fast_sig(seg):
    m = len(seg)
    step = max(1, m // 4096)
    if step <= 1 or m < 16:
        return m, None, 0.0
    u = seg[::step]
    uc = u - float(u.mean())
    un = float(np.linalg.norm(uc))
    return m, uc, un


def _dedupe_audio_cands(cands, get_seg, thr=0.99):
    """Drop duplicate audio windows (correlation > `thr` against an already-kept higher-ranked
    window of the same bar length) before ranking."""
    ordered = sorted(cands, key=lambda c: (-c["score"], c.get("abs_bar", c["bar"]), c.get("take", 0), -c["bars"]))
    kept = []
    by_bars = {}
    for c in ordered:
        seg = _mono_arr(get_seg(c))
        r = rms(seg)
        m, uc, un = _fast_sig(seg)
        bucket = by_bars.setdefault(c["bars"], [])
        dup = False
        for p_seg, p_r, pm, puc, pun in bucket:
            if max(r, p_r) < 1e-9:
                dup = True
                break
            if min(r, p_r) / max(r, p_r) < 0.90:
                continue
            if uc is not None and puc is not None and m == pm:
                da = un * pun
                if da > 1e-12:
                    best_fast = float(uc @ puc / da)
                    if best_fast < thr - 0.05:
                        for lag in (-1, 1):
                            if abs(lag) < len(uc):
                                u2 = uc[max(0, lag): len(uc) + min(0, lag)]
                                v2 = puc[max(0, -lag): len(puc) + min(0, -lag)]
                                d2 = float(np.linalg.norm(u2)) * float(np.linalg.norm(v2))
                                if d2 > 1e-12:
                                    best_fast = max(best_fast, float(u2 @ v2 / d2))
                    if best_fast < thr - 0.05:
                        continue
            if _audio_corr_dup(seg, p_seg, r, p_r, thr=thr):
                dup = True
                break
        if dup:
            continue
        bucket.append((seg, r, m, uc, un))
        kept.append(c)
    return kept


def _dedupe_midi_cands(cands, midi_an, bpb):
    """Drop duplicate MIDI windows with identical relative note lists before ranking."""
    ordered = sorted(cands, key=lambda c: (-c["score"], c["abs_bar"], c["take"], -c["bars"]))
    kept = []
    seen = set()
    for c in ordered:
        tk, _an, _first, offset = midi_an[c["take"]]
        start_b = offset + (c["local_bar"] - 1) * bpb
        end_b = start_b + c["bars"] * bpb
        ed = fix_midi_edges(tk["notes"], start_b, end_b)
        sig = (c["bars"], tuple((p, round(s, 3), round(d, 3), v) for p, s, d, v in ed["notes"]))
        if sig in seen:
            continue
        seen.add(sig)
        kept.append(c)
    return kept


def choose(cands, top):
    """The best, not overlapping, different sections/parts first. Returns them ranked by score."""
    cands = sorted(cands, key=lambda c: (-c["score"], c["bar"], -c["bars"]))
    picked, per = [], {}
    for cap in (1, 2, 99):
        for c in cands:
            if len(picked) >= top:
                break
            key = (c.get("part", "Verse"), c["section"])
            if c in picked or per.get(key, 0) >= cap:
                continue
            if any(c["bar"] < p["bar"] + p["bars"] and p["bar"] < c["bar"] + c["bars"] for p in picked):
                continue
            picked.append(c)
            per[key] = per.get(key, 0) + 1
    picked.sort(key=lambda c: (-c["score"], c["bar"]))
    for r, c in enumerate(picked, 1):
        c["rank"] = r
    return picked


# ---------------------------------------------------------------- edges and cuts
def cut_pick(stems, sr, an, c, anchor_ref=None):
    """Align the stems of one pick on shared bounds and cut each. Adds new_start/new_end/flags to c."""
    a_s = an["line"](c["bar"] - 1) / sr
    b_s = an["line"](c["bar"] - 1 + c["bars"]) / sr
    o = max(0.0, a_s - PAD_S)
    i0, i1 = int(o * sr), min(an["n"], int((b_s + PAD_S) * sr))
    local = {k: (y[i0:i1], sr) for k, y in stems.items()}
    ref = anchor_ref if anchor_ref in stems and an["total"][anchor_ref] >= SILENT else None
    g = LE.align_group(local, a_s - o, b_s - o, ref=ref)
    flags = list(g["reference"]["flags"])
    cuts = {}
    for k, (y, _) in local.items():
        cuts[k] = LE.cut_audio(y, sr, g["new_start"], g["new_end"])
        if an["total"][k] >= SILENT:
            flags += [f"{k}:{f}" for f in g["stems"][k]["flags"] if f not in g["reference"]["flags"]]
    c.update(start_s=round(g["new_start"] + o, 5), end_s=round(g["new_end"] + o, 5), ref=g["ref"], flags=flags,
             offsets_ms={k: (None if v["offset_ms"] is None else round(v["offset_ms"], 2)) for k, v in g["stems"].items()
                         if an["total"][k] >= SILENT},
             length_ms=round((g["new_end"] - g["new_start"]) * 1000, 2),
             length_off_ms=round(g["reference"]["length_diff_ms"], 2))
    return cuts


def fix_midi_edges(notes, start_beat, end_beat, nudge_window=MIDI_NUDGE_BEATS, end_guard=MIDI_END_GUARD):
    """Human-feel MIDI loop edge fix for takes mode:
    - Choose the onset group nearest to `start_beat` within +/- `nudge_window` (default 1/16 note =
      0.25 beats). If an onset already sits within eps of `start_beat`, nudge nothing. Otherwise
      nudge that onset group (plus simultaneous chord notes within 0.03 beats of it) onto 0.0.
    - Drop other pre-start notes, and NEVER quantise or move any interior note in the loop.
    - Trim/shorten any note whose duration crosses `end_beat` so it ends cleanly before the next pass's
      first note (`end_beat - end_guard`), and drop notes starting inside the end guard.
    Accepts 4-tuples `(pitch, start, dur, vel)` or 5-tuples `(pitch, start, dur, vel, src_note_id)`.
    Returns dict(notes=[(pitch, rel_start, dur, vel)], note_ids=[src_nid], nudged, shortened, removed,
    length_beats, flags).
    """
    eps = 1e-9
    on_grid_eps = 1e-6
    cand = sorted(
        [(int(n[0]), float(n[1]), float(n[2]), float(n[3]), (n[4] if len(n) > 4 else None))
         for n in notes
         if start_beat - nudge_window - eps <= float(n[1]) < end_beat - eps],
        key=lambda n: (n[1], n[0]),
    )
    nudged = shortened = removed = 0
    out = []
    out_nids = []
    if cand:
        near = [n for n in cand if abs(n[1] - start_beat) <= nudge_window + eps]
        t_best = min((n[1] for n in near), key=lambda t: (abs(t - start_beat), t)) if near else None
        should_nudge = t_best is not None and abs(t_best - start_beat) > on_grid_eps
        for p, s, d, v, src_nid in cand:
            is_nudge_group = (
                should_nudge
                and abs(s - t_best) <= 0.03 + eps
                and abs(s - start_beat) <= nudge_window + eps
            )
            if is_nudge_group:
                nudged += 1
                if s < start_beat:
                    d = max(1.0 / 64.0, (s + d) - start_beat)
                s = start_beat
            elif s < start_beat - on_grid_eps:
                continue  # pre-start note not part of the nudged opening onset
            elif s < start_beat:
                s = start_beat  # clamp tiny floating-point noise at 0.0 without nudging
            if s >= end_beat - end_guard - eps:
                removed += 1
                continue
            if s + d > end_beat - end_guard + eps:
                d = max(end_guard, (end_beat - end_guard) - s)
                shortened += 1
            out.append((p, round(s - start_beat, 6), round(max(d, end_guard), 6), int(round(max(1.0, min(127.0, v))))))
            out_nids.append(src_nid)
    flags = []
    if nudged:
        flags.append("first_note_nudged")
    if shortened:
        flags.append("tail_trimmed")
    if removed:
        flags.append("end_note_dropped")
    return {
        "notes": out,
        "note_ids": out_nids,
        "nudged": nudged,
        "shortened": shortened,
        "removed": removed,
        "length_beats": round(float(end_beat - start_beat), 6),
        "flags": flags,
    }


# ---------------------------------------------------------------- variations
def _put(out, orig, a, b, new, sr):
    """Write `new` over out[a:b], crossfading 2 ms with the original at both joins."""
    f = min(int(round(sr * XFADE_MS / 1000.0)), (b - a) // 2)
    m = np.ones(b - a)
    if f > 0:
        m[:f] = np.linspace(0, 1, f)
        m[-f:] = np.minimum(m[-f:], np.linspace(1, 0, f))
    out[a:b] = orig[a:b] * (1 - m)[:, None] + new * m[:, None]


def mutate(y, sr, bars, seed, complexity="normal"):
    """Slice changes on 16 slices a bar. y: (n, ch). Returns (new audio, [ops]). The first slice never changes."""
    lo, hi = CHANGES[complexity]
    rng = np.random.default_rng(seed)
    n = len(y)
    ns = SLICES * bars
    bound = [int(round(i * n / ns)) for i in range(ns + 1)]
    out = np.array(y, dtype=np.float32, copy=True)
    ops = []
    for bar in range(bars):
        free = [s for s in range(bar * SLICES, (bar + 1) * SLICES) if s != 0]
        k = min(int(rng.integers(lo, hi + 1)), len(free))
        for s in sorted(rng.choice(free, size=k, replace=False).tolist()):
            a, b = bound[s], bound[s + 1]
            if b - a < 8:
                continue
            kind = ["rearrange", "reverse", "density", "volume"][int(rng.integers(0, 4))]
            if kind == "rearrange":
                src = int(rng.choice([j for j in range(ns) if j != s]))
                seg = y[bound[src]: bound[src + 1]]
                seg = seg[: b - a] if len(seg) >= b - a else np.pad(seg, ((0, b - a - len(seg)), (0, 0)))
                op = dict(slice=s, kind=kind, source=src)
            elif kind == "reverse":
                seg = y[a:b][::-1]
                op = dict(slice=s, kind=kind)
            elif kind == "density":
                d = int(rng.integers(2, 5))
                part = np.array(y[a: a + max(2, (b - a) // d)], copy=True)
                f = min(len(part) // 2, int(sr * 0.001))
                if f > 0:
                    part[:f] *= np.linspace(0, 1, f)[:, None]
                    part[-f:] *= np.linspace(1, 0, f)[:, None]
                seg = np.tile(part, (d + 1, 1))[: b - a]
                op = dict(slice=s, kind=kind, repeats=d)
            else:
                g = float(rng.uniform(0.2, 0.5))
                seg = y[a:b] * g
                op = dict(slice=s, kind=kind, gain=round(g, 3))
            _put(out, y, a, b, seg, sr)
            ops.append(op)
    return out, ops


def fill(y, sr, bars, bpb, bpm_eff, n, seed, complexity):
    """A fill on the loop's last bar (turnaround_fx), n = the variation number."""
    pad = np.zeros((int(2 * sr), y.shape[1]), dtype=np.float32)
    x = np.concatenate([y, pad]).astype(np.float64)
    r = TX.render_window(x, sr, bpm_eff, n, (bars - 1) * 4 * bpb, 4 * bpb, 0, 0.0,
                         level=FILL_LEVEL[complexity], seed=seed, beats_per_bar=bpb)
    return np.asarray(r[: len(y)], dtype=np.float32)


def make_variations(y, sr, c, bpb, count, seed, complexity):
    """[(n, kind, audio, info)] for one pick's anchor cut."""
    bpm_eff = c["bars"] * bpb * 60.0 / (len(y) / sr)
    out = []
    for v in range(1, count + 1):
        s = seed * 1000 + c["rank"] * 50 + v
        if v % 2:
            a, ops = mutate(y, sr, c["bars"], s, complexity)
            out.append((v, "slices", a, dict(ops=ops)))
        else:
            out.append((v, "fill", fill(y, sr, c["bars"], bpb, bpm_eff, v, s, complexity),
                        dict(level=FILL_LEVEL[complexity], fill_index=v)))
    return out


# ---------------------------------------------------------------- writing a set
def _norm(name):
    return re.sub(r"^\s*\d+\s*[-_. ]\s*", "", name).strip().lower()


def _file_ref(clip, f, sr_frames):
    fr = clip.find("./SampleRef/FileRef")
    B.set_val(fr, "./Path", str(f))
    rel = fr.find("./RelativePath")
    if rel is not None:
        rel.set("Value", str(f))
    B.set_val(fr, "./OriginalFileSize", str(f.stat().st_size))
    B.set_val(fr, "./OriginalCrc", "0")
    B.set_val(clip, "./SampleRef/DefaultDuration", str(sr_frames[0]))
    B.set_val(clip, "./SampleRef/DefaultSampleRate", str(sr_frames[1]))
    B.set_val(clip, "./SampleRef/LastModDate", str(int(f.stat().st_mtime)))


def session_clip(template, f, name, beats, warp_mode):
    """A looping Session AudioClip that plays the whole file `f` over `beats` beats at the set's tempo."""
    info = sf.info(str(f))
    clip = copy.deepcopy(template)
    clip.set("Id", "0"); clip.set("Time", "0")
    _file_ref(clip, f, (info.frames, info.samplerate))
    for par in list(clip.iter()):                           # a template's envelopes point at its own track
        for e in list(par):
            if e.tag == "ClipEnvelope":
                par.remove(e)
    clip.find("./IsWarped").set("Value", "true")
    B.set_val(clip, "./WarpMode", str(warp_mode))
    B.set_markers(clip, [(0.0, 0.0), (info.frames / info.samplerate, float(beats))])
    B.set_region(clip, 0.0, float(beats), loop=True)
    clip.find("./CurrentStart").set("Value", "0")
    clip.find("./CurrentEnd").set("Value", repr(float(beats)))
    B.set_val(clip, "./Name", name)
    B.set_val(clip, "./SampleVolume", 1.0)
    for tag in ("FadeInLength", "FadeOutLength"):
        B.set_val(clip, f"./Fades/{tag}", 0.0)
    return clip


def session_midi_clip(template, notes, name, beats, note_ids=None, mpe_source=None):
    """A looping Session MidiClip holding `notes` [(pitch, rel_beat, dur, vel[, src_nid])] over `beats` beats.
    Carries over MPE PerNoteEventLists for kept notes (re-mapped to fresh NoteIds, keeping note-relative
    TimeOffsets intact), drops stale MPE lists for removed notes, and sets NoteIdGenerator/NextId."""
    src_el = mpe_source if mpe_source is not None else template
    src_mpe = {}
    for pnel in src_el.findall("./Notes/PerNoteEventStore/EventLists/PerNoteEventList"):
        raw_nid = pnel.get("NoteId")
        if (raw_nid or "").isdigit():
            src_mpe.setdefault(int(raw_nid), []).append(pnel)

    clip = copy.deepcopy(template)
    clip.set("Id", "0"); clip.set("Time", "0")
    for par in list(clip.iter()):
        for e in list(par):
            if e.tag == "ClipEnvelope":
                par.remove(e)
    B.set_region(clip, 0.0, float(beats), loop=True)
    if clip.find("./CurrentStart") is not None:
        clip.find("./CurrentStart").set("Value", "0")
    if clip.find("./CurrentEnd") is not None:
        clip.find("./CurrentEnd").set("Value", repr(float(beats)))
    B.set_val(clip, "./Name", name)
    if clip.find("./Disabled") is not None:
        clip.find("./Disabled").set("Value", "false")

    notes_el = clip.find("./Notes")
    if notes_el is None:
        notes_el = ET.SubElement(clip, "Notes")
    kts = notes_el.find("./KeyTracks")
    if kts is None:
        kts = ET.SubElement(notes_el, "KeyTracks")
    for ch in list(kts):
        kts.remove(ch)

    by_key = {}
    for idx, n in enumerate(notes):
        p, s, d, v = n[:4]
        src_nid = n[4] if len(n) > 4 else (note_ids[idx] if note_ids is not None and idx < len(note_ids) else None)
        by_key.setdefault(int(p), []).append((float(s), float(d), int(round(v)), src_nid))

    nid = 1
    remapped_mpe = []
    for kt_idx, pitch in enumerate(sorted(by_key)):
        kt = ET.SubElement(kts, "KeyTrack", {"Id": str(kt_idx)})
        kn = ET.SubElement(kt, "Notes")
        for s, d, v, src_nid in sorted(by_key[pitch], key=lambda x: (x[0], x[1], x[2])):
            ET.SubElement(kn, "MidiNoteEvent", {
                "Time": repr(s),
                "Duration": repr(d),
                "Velocity": str(v),
                "OffVelocity": "64",
                "Probability": "1",
                "IsEnabled": "true",
                "NoteId": str(nid),
            })
            if src_nid is not None and int(src_nid) in src_mpe:
                remapped_mpe.append((nid, int(src_nid)))
            nid += 1
        ET.SubElement(kt, "MidiKey", {"Value": str(pitch)})

    # Rebuild PerNoteEventStore/EventLists: carry kept notes' MPE lists with remapped NoteIds, drop stale ones
    pnes = notes_el.find("./PerNoteEventStore")
    if pnes is None and remapped_mpe:
        pnes = ET.SubElement(notes_el, "PerNoteEventStore")
    if pnes is not None:
        ev_lists = pnes.find("./EventLists")
        if ev_lists is None:
            ev_lists = ET.SubElement(pnes, "EventLists")
        for ch in list(ev_lists):
            ev_lists.remove(ch)
        list_id = 0
        for new_nid, old_nid in remapped_mpe:
            for orig_list in src_mpe[old_nid]:
                cloned = copy.deepcopy(orig_list)
                cloned.set("Id", str(list_id))
                cloned.set("NoteId", str(new_nid))
                ev_lists.append(cloned)
                list_id += 1

    # Clear any stale NoteProbabilityGroups referencing removed NoteIds
    npg = notes_el.find("./NoteProbabilityGroups")
    if npg is not None:
        for ch in list(npg):
            npg.remove(ch)

    # Set NoteIdGenerator/NextId to max NoteId + 1 (1 when empty)
    nig = notes_el.find("./NoteIdGenerator")
    if nig is None:
        nig = ET.SubElement(notes_el, "NoteIdGenerator")
    nxt_id_el = nig.find("./NextId")
    if nxt_id_el is None:
        nxt_id_el = ET.SubElement(nig, "NextId", {"Value": str(nid)})
    else:
        nxt_id_el.set("Value", str(nid))
    return clip


def _clone_track_any(root, track, name):
    """Clone an AudioTrack or MidiTrack (devices, sends, routing, group) with fresh ids, switched ON,
    and empty Arrangement/TakeLane/Session clips. Works for both AudioTrack and MidiTrack."""
    tracks = root.find(".//Tracks")
    new = copy.deepcopy(track)
    new.set("Id", str(max(int(t.get("Id")) for t in tracks) + 1))
    npi = root.find(".//NextPointeeId")
    max_existing = max(
        (int(e.get("Id")) for e in root.iter() if _is_pointee_tag(e.tag) and (e.get("Id") or "").isdigit()),
        default=0,
    )
    nxt = max(int(npi.get("Value")) if npi is not None else 10000, max_existing + 1)
    remap = {}
    for e in new.iter():
        if _is_pointee_tag(e.tag) and (e.get("Id") or "").isdigit():
            remap[e.get("Id")] = str(nxt)
            e.set("Id", str(nxt))
            nxt += 1
    for e in new.iter("PointeeId"):
        if e.get("Value") in remap:
            e.set("Value", remap[e.get("Value")])
    if npi is not None:
        npi.set("Value", str(nxt))
    for path in ("./DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events",
                 "./DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events"):
        ev = new.find(path)
        if ev is not None:
            for c in list(ev):
                ev.remove(c)
    for tl in new.findall(".//TakeLanes/TakeLanes/TakeLane/ClipAutomation/Events"):
        for c in list(tl):
            tl.remove(c)
    for v in new.findall("./DeviceChain/MainSequencer/ClipSlotList/ClipSlot/ClipSlot/Value"):
        for c in list(v):
            v.remove(c)
    env = new.find("./AutomationEnvelopes/Envelopes")
    if env is not None:
        for e in list(env):
            env.remove(e)
    for tag in ("EffectiveName", "UserName"):
        e = new.find(f"./Name/{tag}")
        if e is not None:
            e.set("Value", name)
    sp = new.find("./DeviceChain/Mixer/Speaker/Manual")
    if sp is not None:
        sp.set("Value", "true")
    tracks.insert(list(tracks).index(track) + 1, new)
    return new


def apply_set(src, dst, plan, bpb, notes, scene_names=None, min_rows=0):
    """plan = {stem: [(row, file, name, beats)]}. Automatically grows scenes if the set has fewer rows
    than needed. Returns True when the new set was written."""
    from hypnomix.session import automation as aa
    tree = aa.load(src); root = tree.getroot()
    tempo = B.set_tempo(root)
    tracks = [t for t in root.find(".//Tracks") if t.tag == "AudioTrack"]
    by_name = {}
    for t in tracks:
        by_name.setdefault(t.find("./Name/EffectiveName").get("Value").strip().lower(), t)
        by_name.setdefault(_norm(t.find("./Name/EffectiveName").get("Value")), t)
    need_rows = max(int(min_rows or 0), max((row for items in plan.values() for row, *_ in items), default=-1) + 1)
    added, new_of, tpl_of = [], {}, {}
    for stem, items in plan.items():
        t = by_name.get(stem.strip().lower()) or by_name.get(_norm(stem))
        if t is None:
            notes.append(f"{stem}: no audio track of that name in the set, skipped")
            continue
        tpl = (B.clips_of(t) or t.findall("./DeviceChain/MainSequencer/ClipSlotList/ClipSlot/ClipSlot/Value/AudioClip"))
        if not tpl:
            notes.append(f"{stem}: track {t.find('./Name/EffectiveName').get('Value')!r} has no clip to copy settings from, skipped")
            continue
        tname = t.find("./Name/EffectiveName").get("Value")
        new = _clone_track_any(root, t, f"{tname} loops")
        new_of[stem] = new
        tpl_of[stem] = tpl[0]
        added.append(f"{tname} loops")
    if not added:
        notes.append("no stem matched a track: nothing to write")
        return False
    old_scenes = _grow_scenes(root, need_rows)
    scenes = list(root.find(".//Scenes"))
    if scene_names:
        for row, label in scene_names.items():
            if 0 <= row < len(scenes):
                B.set_val(scenes[row], "./Name", label)
    placed = 0
    for stem, items in plan.items():
        if stem not in new_of:
            continue
        slots = [s.find("./ClipSlot/Value") for s in new_of[stem].findall("./DeviceChain/MainSequencer/ClipSlotList/ClipSlot")]
        wm = 0 if is_drum(stem) else 6
        for row, f, name, beats in items:
            slots[row].append(session_clip(tpl_of[stem], f, name, beats, wm))
            placed += 1
    extra = max(0, len(scenes) - old_scenes)
    extra_msg = f" ({extra} scene(s) added)" if extra else ""
    notes.append(f"{placed} clips placed on {len(added)} new track(s){extra_msg}; they play at the set's tempo ({tempo:g} BPM)")
    _renumber_clip_ids(root)
    return B.finish(tree, src, dst, added=added)


# ---------------------------------------------------------------- takes mode
# `hypnomix loopset --takes SET.als`: long audio or MIDI takes recorded to a click, on many tracks. Every
# take clip is windowed on the set's bar grid, scored with song parts + tune/timing, and placed in Session scenes.
TAKE_MIN_BARS = 8          # shorter clips are not takes
TAKE_SR = 44100
SKIP_SLOT = 0.25           # share of instrument slots left silent in a combo
COMBO_SAMPLES = 300


def _tv(n, p):
    e = n.find(p) if n is not None else None
    return e.get("Value") if e is not None else None


def set_bpb(root):
    """Beats (quarter notes) per bar of the set's first scene; 4 when it can't be read."""
    sc = root.find(".//Scenes/Scene/TimeSignatureId")
    tid = sc.get("Value") if sc is not None else None
    for ts in root.iter("RemoteableTimeSignature"):
        if tid is not None and ts.get("Id") == tid:
            try:
                return max(1, int(round(int(_tv(ts, "./Numerator")) * 4 / int(_tv(ts, "./Denominator")))))
            except (TypeError, ValueError):
                break
    return 4


def extract_midi_notes(clip_el):
    """Extract enabled notes of a Live MidiClip as [(pitch, clip_beat, dur, vel, src_note_id)],
    where clip_beat=0 corresponds to the clip's CurrentStart in the Arrangement and `src_note_id`
    is the source MidiNoteEvent's integer NoteId (or None if absent) for MPE remapping."""
    cs = float(_tv(clip_el, "./CurrentStart") or 0.0)
    ce = float(_tv(clip_el, "./CurrentEnd") or 0.0)
    span = max(0.0, ce - cs)
    ls = float(_tv(clip_el, "./Loop/LoopStart") or 0.0)
    le = float(_tv(clip_el, "./Loop/LoopEnd") or (ls + span))
    rel = float(_tv(clip_el, "./Loop/StartRelative") or 0.0)
    loop_on = _tv(clip_el, "./Loop/LoopOn") == "true"
    L = max(1e-6, le - ls)
    out = []
    for kt in clip_el.findall(".//KeyTracks/KeyTrack"):
        key_val = _tv(kt, "./MidiKey")
        if key_val is None:
            continue
        pitch = int(key_val)
        for ev in kt.findall("./Notes/MidiNoteEvent"):
            if ev.get("IsEnabled") == "false":
                continue
            nt = float(ev.get("Time", "0"))
            dur = float(ev.get("Duration", "0.25"))
            vel = float(ev.get("Velocity", "100"))
            raw_nid = ev.get("NoteId")
            src_nid = int(raw_nid) if (raw_nid or "").isdigit() else None
            if loop_on:
                if nt < ls - 1e-6 or nt >= le - 1e-6:
                    continue
                x = (nt - ls - rel) % L
                while x < span - 1e-6:
                    out.append((pitch, x, dur, vel, src_nid))
                    x += L
            else:
                if nt < ls - MIDI_NUDGE_BEATS - 1e-6 or nt >= le - 1e-6:
                    continue
                x = nt - ls
                if -MIDI_NUDGE_BEATS - 1e-6 <= x < span - 1e-6:
                    out.append((pitch, x, dur, vel, src_nid))
    out.sort(key=lambda n: (n[1], n[0]))
    return out


def _midi_takes_of_track(track_el, bpb):
    """Extract ordered MIDI take dicts [{n, s, e, el, notes, lane}] from a MidiTrack element."""
    found = [(c, "main") for c in track_el.findall("./DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events/MidiClip")]
    for li, lane in enumerate(track_el.findall(".//TakeLanes/TakeLanes/TakeLane"), 1):
        found += [(c, f"lane {li}") for c in lane.findall("./ClipAutomation/Events/MidiClip")]
    takes, seen = [], set()
    for c, lane in found:
        if _tv(c, "./Disabled") == "true":
            continue
        s, e = float(_tv(c, "./CurrentStart")), float(_tv(c, "./CurrentEnd"))
        if (e - s) / bpb < TAKE_MIN_BARS:
            continue
        notes = extract_midi_notes(c)
        if not notes:
            continue
        key = ("midi", round(s, 3), round(e, 3), len(notes), round(notes[0][1], 4))
        if key in seen:
            continue
        seen.add(key)
        takes.append(dict(s=s, e=e, el=c, notes=notes, lane=lane))
    takes.sort(key=lambda x: (x["s"], x["e"]))
    for i, tk in enumerate(takes, 1):
        tk["n"] = i
    return takes


def gather_takes(root, als, bpb, warn, tracks=None):
    """{track Id: dict(name, kind, el, takes)}: every enabled audio or MIDI clip of at least 8 bars on
    the track's main lane and in its take lanes, oldest position first. When `tracks` is given,
    excluded tracks are skipped before resolving files or emitting missing-file warnings."""
    from hypnomix.session import render as R
    want = {x.strip().lower() for x in tracks if x.strip()} if tracks else None
    out = {}
    for t in root.find(".//Tracks"):
        if t.tag not in ("AudioTrack", "MidiTrack"):
            continue
        name = _tv(t, "./Name/EffectiveName") or t.get("Id")
        if want is not None and name.strip().lower() not in want:
            continue
        if t.tag == "AudioTrack":
            found = [(c, "main") for c in t.findall("./DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events/AudioClip")]
            for li, lane in enumerate(t.findall(".//TakeLanes/TakeLanes/TakeLane"), 1):
                found += [(c, f"lane {li}") for c in lane.findall("./ClipAutomation/Events/AudioClip")]
            takes, seen = [], set()
            for c, lane in found:
                if _tv(c, "./Disabled") == "true":
                    continue
                s, e = float(_tv(c, "./CurrentStart")), float(_tv(c, "./CurrentEnd"))
                if (e - s) / bpb < TAKE_MIN_BARS:
                    continue
                src = R.clip_source(c, als, None)
                if not src.exists():
                    warn.append(f"{name}: missing file {src.name}")
                    continue
                key = (str(src), round(s, 3), round(e, 3), _tv(c, "./Loop/StartRelative"))
                if key in seen:
                    continue
                seen.add(key)
                takes.append(dict(s=s, e=e, el=c, src=src, lane=lane))
            takes.sort(key=lambda x: (x["s"], x["e"]))
            for i, tk in enumerate(takes, 1):
                tk["n"] = i
            out[t.get("Id")] = dict(name=name, kind="audio", el=t, takes=takes)
        else:
            takes = _midi_takes_of_track(t, bpb)
            out[t.get("Id")] = dict(name=name, kind="midi", el=t, takes=takes)
    return out


def render_take(tk, spb, warn):
    """One take clip, mono float32 (n, 1), starting at its CurrentStart beat."""
    from hypnomix.session import render as R
    c = tk["el"]
    s, e = tk["s"], tk["e"]
    ls, le = float(_tv(c, "./Loop/LoopStart")), float(_tv(c, "./Loop/LoopEnd"))
    rel = float(_tv(c, "./Loop/StartRelative") or 0)
    loop_on = _tv(c, "./Loop/LoopOn") == "true"
    ck = R.cache_key(c, tk["src"], spb, TAKE_SR, 0, e - s, ls, le, rel, loop_on) if R.cache_enabled(None) else None
    seg = R.cache_get(ck)
    if seg is None:
        seg = R.clip_audio(c, tk["src"], spb, TAKE_SR, 0, warn, s, e, ls, le, rel, loop_on)
        if seg is None:
            return None
        seg = seg.astype(np.float32)
        if ck:
            R.cache_put(ck, seg)
    return np.asarray(seg, dtype=np.float32).reshape(-1, 1)


def chroma(y, sr):
    """12-bin chroma of a loop, mean over time, centred (so correlations are pitch-class profiles)."""
    m = np.asarray(y, dtype=np.float32).mean(1) if np.ndim(y) > 1 else np.asarray(y, dtype=np.float32)
    try:
        import librosa
        v = librosa.feature.chroma_stft(y=m, sr=sr, n_fft=4096, hop_length=2048).mean(1)
    except Exception:                                    # no librosa: fold FFT bins onto 12 pitch classes
        S = np.abs(np.fft.rfft(m[: 1 << 20] * np.hanning(min(len(m), 1 << 20)))) ** 2
        f = np.fft.rfftfreq(min(len(m), 1 << 20), 1.0 / sr)
        ok = (f > 55) & (f < 5000)
        pc = np.round(12 * np.log2(f[ok] / 440.0)).astype(int) % 12
        v = np.bincount(pc, weights=S[ok], minlength=12)
    v = np.asarray(v, dtype=float)
    return v - v.mean()


def midi_chroma(notes):
    """12-bin centred pitch-class profile from MIDI notes [(pitch, start, dur, vel[, src_nid])]."""
    v = np.zeros(12, dtype=float)
    for n in notes:
        p, _, d, vel = n[:4]
        v[int(p) % 12] += max(float(d), 0.05) * (max(float(vel), 1.0) / 127.0)
    return v - v.mean()


def chroma_corr(a, b):
    d = np.linalg.norm(a) * np.linalg.norm(b)
    return float(a @ b / d) if d > 1e-9 else 0.0


def analyse_midi_take(notes, offset_beats, total_beats, bpb):
    """Per-bar 16-step pattern vectors, energy proxy, note counts, and song parts for a MIDI take."""
    nbars = max(0, int(math.floor((total_beats - offset_beats) / float(bpb) + 1e-9)))
    pats = []
    level = []
    counts = []
    for j in range(nbars):
        b0 = offset_beats + j * bpb
        b1 = b0 + bpb
        vec = np.zeros(3 * SLICES, dtype=np.float64)
        vel_sum = 0.0
        cnt = 0
        for n in notes:
            p, s, d, v = n[:4]
            if s < b0 - 1e-6 or s >= b1 - 1e-6:
                continue
            step = min(SLICES - 1, max(0, int(((s - b0) / bpb) * SLICES)))
            band = 0 if p < 48 else (1 if p < 72 else 2)
            vec[band * SLICES + step] += float(v) / 127.0
            vel_sum += float(v) / 127.0
            cnt += 1
        nrm = float(np.linalg.norm(vec))
        pats.append(vec / nrm if nrm > 1e-9 else vec)
        level.append(20.0 * math.log10(vel_sum + 1e-4))
        counts.append(cnt)
    P = np.stack(pats, axis=0) if pats else np.zeros((0, 3 * SLICES), dtype=np.float64)
    level_arr = np.asarray(level, dtype=np.float64)
    lab = LP.grooves(P) if len(P) else []
    parts_info = SP.detect_midi(notes, bpb, nbars, start_beat=offset_beats)
    return dict(nbars=nbars, offset=float(offset_beats), bpb=bpb, P=P, level=level_arr,
                counts=np.asarray(counts, dtype=int), lab=lab, parts=parts_info["bars"],
                sections=parts_info["sections"])


def score_midi_windows(an, notes, sizes, groove_tmpl, spb, track_name):
    """Score bar-aligned windows of a MIDI take on seam, section quality, tune, and groove timing."""
    P, level, counts, nb = an["P"], an["level"], an["counts"], an["nbars"]
    bpb = an["bpb"]
    offset = an["offset"]
    parts = an["parts"]
    note_beats = np.array([n[1] - offset for n in notes], dtype=np.float64)
    drum = is_drum(track_name)
    out = []
    for L in sizes:
        for i in range(0, nb - L + 1):
            w_counts = counts[i: i + L]
            if int(w_counts.sum()) < 2 or float((w_counts > 0).mean()) < 0.5:
                continue
            if i + L < nb:
                seam_p = max(0.0, float(P[i] @ P[i + L]))
            else:
                seam_p = 0.6
            # Penalize heavy sustain spilling across loop end slightly less than clean break
            end_b = offset + (i + L) * bpb
            spills = sum(1 for n in notes if n[1] < end_b - 1e-6 and n[1] + n[2] > end_b + 0.25)
            seam = 0.7 * seam_p + 0.3 * math.exp(-spills / 4.0)

            body = P[i: i + L]
            if L == 1:
                nbr = [float(P[i] @ P[j]) for j in (i - 1, i + 1) if 0 <= j < len(P)]
                alike = float(np.mean(nbr)) if nbr else 1.0
            else:
                alike = float(np.mean([body[a] @ body[b] for a in range(L) for b in range(a + 1, L)]))
            stable = math.exp(-float(np.std(level[i: i + L])) / 6.0) if L > 1 else 1.0
            active = float((w_counts > 0).mean())
            quality = 0.35 * max(0.0, alike) + 0.30 * stable + 0.35 * active

            timing_score, timing_dev_ms = SP.window_timing_score(
                note_beats, groove_tmpl, spb, i * bpb, (i + L) * bpb
            )
            tune_score = None if drum else 1.0
            tune_dev_cents = None if drum else 0.0
            score = SP.fold_performance_score(seam, quality, tune_score, timing_score)
            g = max(set(an["lab"][i: i + L]), key=an["lab"][i: i + L].count) if an["lab"] else 0
            part = SP.window_part(parts, i, L)
            out.append(dict(
                bar=i + 1, bars=L, seam=round(seam, 3), seam_corr=round(seam_p, 3), seam_level=1.0,
                alike=round(alike, 3), stable=round(stable, 3), active=round(active, 3),
                quality=round(quality, 3), tune_score=tune_score, tune_dev_cents=tune_dev_cents,
                timing_score=timing_score, timing_dev_ms=timing_dev_ms,
                score=score, part=part, section="ABCDEFGHIJKLMNOPQRSTUVWXYZ"[g % 26],
                rms=float(w_counts.mean()),
            ))
    return out


def choose_takes(cands, top, sizes):
    """Best windows of one track, pooled over its takes: different song parts, takes, and positions
    first, none overlapping inside a take, window sizes spread. Ranked by score."""
    cands = sorted(cands, key=lambda c: (-c["score"], c["abs_bar"], -c["bars"]))
    size_cap = max(1, math.ceil(top / max(1, len(sizes))))
    picked = []
    for take_cap, pos_excl, scap, part_cap in (
        (1, True, size_cap, 1),
        (1, True, size_cap, 99),
        (2, True, size_cap, 99),
        (2, False, size_cap, 99),
        (99, False, 99, 99),
    ):
        for c in cands:
            if len(picked) >= top:
                break
            if c in picked or sum(p["take"] == c["take"] for p in picked) >= take_cap or \
                    sum(p["bars"] == c["bars"] for p in picked) >= scap or \
                    sum(p.get("part") == c.get("part") for p in picked) >= part_cap:
                continue
            clash = False
            for p in picked:
                if (p["take"] == c["take"] or pos_excl) and c["abs_bar"] < p["abs_bar"] + p["bars"] and p["abs_bar"] < c["abs_bar"] + c["bars"]:
                    clash = True
                    break
            if not clash:
                picked.append(c)
    picked.sort(key=lambda c: (-c["score"], c["abs_bar"]))
    for r, c in enumerate(picked, 1):
        c["rank"] = r
    return picked


def build_combos(tracks, n, seed, log=print):
    """tracks = [{name, loops: [{id, parent, bars, chroma, part}]}]. n combos: one loop per instrument
    (some left out), all the same bar length, harmony (mean pairwise chroma correlation) high, loops and
    song positions not reused while others are free, no two combos the same. Deterministic for a seed."""
    rng = np.random.default_rng(seed)
    cover = {}
    for ti, t in enumerate(tracks):
        for L in {l["bars"] for l in t["loops"]}:
            cover.setdefault(L, []).append(ti)
    need = 2 if len(tracks) >= 2 else 1
    lengths = sorted(L for L, ts in cover.items() if len(ts) >= need)
    if not lengths or n <= 0:
        return []
    usage, seen, combos = {}, set(), []
    for _ in range(n):
        w = np.array([len(cover[L]) for L in lengths], float)
        L = lengths[int(rng.choice(len(lengths), p=w / w.sum()))]
        best = None
        for _ in range(COMBO_SAMPLES):
            slots = []
            for t in tracks:
                pool = [l for l in t["loops"] if l["bars"] == L]
                slots.append(None if (not pool or rng.random() < SKIP_SLOT) else pool[int(rng.integers(len(pool)))])
            have = [i for i, s_ in enumerate(slots) if s_]
            if len(have) < need:
                free = [i for i, t in enumerate(tracks) if i not in have and any(l["bars"] == L for l in t["loops"])]
                rng.shuffle(free)
                for i in free[: need - len(have)]:
                    pool = [l for l in tracks[i]["loops"] if l["bars"] == L]
                    slots[i] = pool[int(rng.integers(len(pool)))]
                have = [i for i, s_ in enumerate(slots) if s_]
            key = tuple(s_["id"] if s_ else None for s_ in slots)
            if key in seen or len(have) < need:
                continue
            ch = [slots[i]["chroma"] for i in have]
            pairs = [chroma_corr(ch[a], ch[b]) for a in range(len(ch)) for b in range(a + 1, len(ch))]
            harm = float(np.mean(pairs)) if pairs else 0.0
            reuse = float(np.mean([usage.get(slots[i]["parent"], 0) for i in have]))
            sc = harm - 0.15 * reuse + 0.02 * len(have)
            if best is None or sc > best[0]:
                best = (sc, slots, key, harm)
        if best is None:
            log(f"only {len(combos)} distinct combos exist with these loops (asked for {n})")
            break
        _, slots, key, harm = best
        seen.add(key)
        for s_ in slots:
            if s_:
                usage[s_["parent"]] = usage.get(s_["parent"], 0) + 1
        active_loops = [s_ for s_ in slots if s_]
        part_counts = {}
        for s_ in active_loops:
            p = s_.get("part", "Verse")
            part_counts[p] = part_counts.get(p, 0) + 1
        dom_part = max(part_counts, key=lambda p: (part_counts[p], -SP.PART_ORDER.get(p, 99))) if part_counts else "Verse"
        combos.append(dict(n=len(combos) + 1, bars=L, part=dom_part, harmony=round(harm, 3),
                           slots={t["name"]: (s_["id"] if s_ else None) for t, s_ in zip(tracks, slots)}))
    return combos


def build_scene_rows(res_tracks, combos, rows=DEFAULT_ROWS):
    """Build up to `rows` Session scene rows ordered by song part (Intro -> Verse -> Chorus -> Bridge -> Outro),
    then rank. Scene names follow `Chorus 1 · 4b` (no accidental BPM text)."""
    rows = max(1, int(rows))
    by_id = {l["id"]: l for t in res_tracks for l in t["loops"]}

    # 1. Group picks per track by song part (each track's picks sorted by rank)
    pick_rows = []
    var_rows = []
    for part in SP.PART_NAMES:
        per_t = {}
        for t in res_tracks:
            pts = [l for l in t["loops"] if l["kind"] == "pick" and l.get("part", "Verse") == part]
            pts.sort(key=lambda l: l["rank"])
            if pts:
                per_t[t["name"]] = pts
        max_k = max((len(v) for v in per_t.values()), default=0)
        for k in range(max_k):
            slots = {t["name"]: (per_t[t["name"]][k]["id"] if t["name"] in per_t and k < len(per_t[t["name"]]) else None)
                     for t in res_tracks}
            chosen = [by_id[v] for v in slots.values() if v]
            if not chosen:
                continue
            bar_counts = {}
            for l in chosen:
                bar_counts[l["bars"]] = bar_counts.get(l["bars"], 0) + 1
            rep_bars = max(bar_counts, key=lambda b: (bar_counts[b], b))
            avg_rank = float(np.mean([l["rank"] for l in chosen]))
            pick_rows.append(dict(
                part=part, part_slot=k + 1, rank=round(avg_rank, 2), kind="pick", variant=None,
                bars=int(rep_bars), slots=slots,
            ))
            # Collect matching variation rows for this pick row
            vtags = sorted({
                l["kind"].split()[0]
                for t in res_tracks
                if slots.get(t["name"])
                for l in t["loops"]
                if l["parent"] == slots[t["name"]] and l["kind"] != "pick"
            }, key=lambda x: int(x[1:]))
            for vt in vtags:
                vslots = {}
                for t in res_tracks:
                    pid = slots.get(t["name"])
                    match = next((l["id"] for l in t["loops"] if l["parent"] == pid and l["kind"].split()[0] == vt), None) if pid else None
                    vslots[t["name"]] = match
                if any(vslots.values()):
                    var_rows.append(dict(
                        part=part, part_slot=k + 1, rank=round(avg_rank, 2), kind="variation",
                        variant=vt, bars=int(rep_bars), slots=vslots,
                    ))

    # 2. Build combo candidate rows
    combo_rows = []
    for c in (combos or []):
        combo_rows.append(dict(
            part=c.get("part", "Verse"), part_slot=100 + c["n"], rank=float(100 + c["n"]),
            kind="combo", variant=None, bars=int(c["bars"]), slots=dict(c["slots"]),
        ))

    # 3. Select up to `rows`: ensure every present part gets a pick row first, then remaining picks,
    #    then combos (multi-track harmonic pairs), then variations
    selected = []
    used_sigs = set()

    def _try_add(r):
        if len(selected) >= rows:
            return False
        sig = tuple((k, r["slots"].get(k)) for k in sorted(r["slots"]))
        if sig in used_sigs:
            return False
        used_sigs.add(sig)
        selected.append(r)
        return True

    # Round-robin pick rows across parts so every song part is represented within `rows`
    max_slot = max((r["part_slot"] for r in pick_rows), default=0)
    for slot_i in range(1, max_slot + 1):
        for part in SP.PART_NAMES:
            for r in pick_rows:
                if r["part"] == part and r["part_slot"] == slot_i:
                    _try_add(r)

    # Fill remaining slots with combos (ordered by part then harmony), then variations
    combo_rows.sort(key=lambda r: (SP.PART_ORDER.get(r["part"], 99), r["part_slot"]))
    for r in combo_rows:
        if len(selected) >= rows:
            break
        _try_add(r)

    var_rows.sort(key=lambda r: (SP.PART_ORDER.get(r["part"], 99), r["part_slot"], int(r["variant"][1:])))
    for r in var_rows:
        if len(selected) >= rows:
            break
        _try_add(r)

    # 4. Sort selected rows strictly by song part, then rank (variations directly after their pick)
    selected.sort(key=lambda r: (
        SP.PART_ORDER.get(r["part"], 99),
        0 if r["kind"] in ("pick", "variation") else 1,
        r["rank"],
        r["part_slot"],
        0 if r["kind"] == "pick" else (1 if r["kind"] == "variation" else 2),
        int(r["variant"][1:]) if r["variant"] else 0,
    ))

    # 5. Assign sequential per-part display numbers and clean scene names (`Chorus 1 · 4b`)
    part_counter = {}
    parent_num = {}
    out = []
    for idx, r in enumerate(selected, 1):
        p = r["part"]
        if r["kind"] == "variation":
            pnum = parent_num.get((p, r["part_slot"]))
            if pnum is None:
                part_counter[p] = part_counter.get(p, 0) + 1
                pnum = part_counter[p]
                parent_num[(p, r["part_slot"])] = pnum
            name = SP.scene_name(p, pnum, r["bars"], variant=r["variant"])
        else:
            part_counter[p] = part_counter.get(p, 0) + 1
            pnum = part_counter[p]
            if r["kind"] == "pick":
                parent_num[(p, r["part_slot"])] = pnum
            name = SP.scene_name(p, pnum, r["bars"])
        out.append({
            "row": idx,
            "name": name,
            "part": p,
            "part_index": pnum,
            "bars": r["bars"],
            "rank": r["rank"],
            "kind": r["kind"],
            "slots": r["slots"],
        })
    return out


def run_takes(als, tracks=None, per_track=6, bars=(2, 4, 8), variations=3, combos=16, seed=1, out=None,
              complexity="normal", rows=DEFAULT_ROWS, log=print):
    """Everything but writing the set. Supports audio and MIDI takes. Returns (result dict, out dir)."""
    from hypnomix.session import automation as aa, render as R
    import time
    t0 = time.time()
    als = Path(als)
    tree = aa.load(als)
    root = tree.getroot()
    warn = []
    tempo = B.set_tempo(root)
    spb = 60.0 / tempo
    bpb = set_bpb(root)
    if B.tempo_points(root):
        warn.append("the set has tempo automation: the loops are cut on a constant-tempo grid and may be off where the tempo moves")
    sizes = sorted(set(int(b) for b in bars))
    rows = max(1, int(rows))
    got = gather_takes(root, als, bpb, warn, tracks=tracks)
    if tracks:
        want = {x.strip().lower() for x in tracks if x.strip()}
        for x in want - {g["name"].strip().lower() for g in got.values()}:
            warn.append(f"--tracks: no audio or MIDI track named {x!r}")
    got = {i: g for i, g in got.items() if g["takes"]}
    if not got:
        sys.exit("no audio or MIDI track with a take of at least 8 bars (enabled clips on the main lane or in take lanes)")
    from hypnomix.core.paths import out_at
    od = out_at(out, "loopset", als.stem)
    log(f"{len(got)} tracks, tempo {tempo:g} BPM, {bpb} beats a bar")
    res_tracks = []
    for ti, (tid, g) in enumerate(got.items()):
        tt = time.time()
        cands = []
        tdir = clean(g["name"])
        (od / tdir).mkdir(parents=True, exist_ok=True)
        loops = []
        track_sections = []

        if g["kind"] == "audio":
            # Render all takes first so we can extract ONE track-wide groove template & tuning
            # reference across all takes (pitch is scored relative to the track's own tuning).
            rendered = {}
            all_onsets = []
            all_pitch_cents = []
            drum_track = is_drum(g["name"])
            for tk in g["takes"]:
                y = render_take(tk, spb, warn)
                if y is None or len(y) < TAKE_SR:
                    continue
                first = int(math.ceil(tk["s"] / bpb - 1e-9))
                down = (first * bpb - tk["s"]) * spb
                mono_y = _mono_arr(y)
                ob = SP.audio_onsets_beats(mono_y, TAKE_SR, down, spb)
                if len(ob):
                    all_onsets.append(ob)
                pf = None
                if not drum_track:
                    pf = SP.audio_pitch_frames(mono_y, TAKE_SR)
                    if len(pf[1]):
                        all_pitch_cents.append(pf[1])
                rendered[tk["n"]] = (y, first, down, pf)
            track_groove = SP.groove_template(
                np.concatenate(all_onsets) if all_onsets else np.zeros(0), bpb
            )
            track_tune_ref = (
                SP.tune_reference(np.concatenate(all_pitch_cents))
                if all_pitch_cents else 0.0
            )
            audio = {}
            for tk in g["takes"]:
                if tk["n"] not in rendered:
                    continue
                y, first, down, pf = rendered[tk["n"]]
                an = analyse(
                    {"x": y}, TAKE_SR, tempo, down, bpb,
                    track_name=g["name"], groove_tmpl=track_groove,
                    tune_ref=track_tune_ref, pitch_frames=pf,
                )
                audio[tk["n"]] = (y, an, first)
                if len(an["sections"]) >= len(track_sections):
                    track_sections = [dict(s, start_bar=first + s["start_bar"], end_bar=first + s["end_bar"])
                                      for s in an["sections"]]
                br = an["bar_rms"]["x"]
                for c in score_windows(an, [L for L in sizes if L <= an["nbars"]], track_name=g["name"]):
                    i = c["bar"] - 1
                    c.update(take=tk["n"], local_bar=c["bar"], abs_bar=first + c["bar"],
                             rms=float(np.sqrt(np.mean(br[i: i + c["bars"]] ** 2))))
                    cands.append(c)
            if cands:
                med = float(np.median([c["rms"] for c in cands]))
                cands = [c for c in cands if c["rms"] >= SILENT and c["rms"] >= 0.2 * med]
            if cands:
                cands = _dedupe_audio_cands(
                    cands,
                    lambda c: audio[c["take"]][0][
                        audio[c["take"]][1]["line"](c["local_bar"] - 1):
                        audio[c["take"]][1]["line"](c["local_bar"] - 1 + c["bars"])
                    ],
                )
            picks = choose_takes(cands, per_track, sizes)
            R._STRETCH.clear()
            for c in picks:
                y, an, first = audio[c["take"]]
                cuts = cut_pick({"x": y}, TAKE_SR, an, c)
                c["bar"] = c["abs_bar"]
                cy = cuts["x"]
                base = f"take{c['take']} bar {c['abs_bar']} x{c['bars']}"
                f = od / tdir / (clean(f"{c['rank']:02d} {c['part']} {base}") + ".wav")
                sf.write(str(f), cy, TAKE_SR, subtype="PCM_24")
                c["file"] = str(f)
                c["id"] = f"{tid}:{c['rank']}"
                ch = chroma(cy, TAKE_SR)
                loops.append(dict(
                    id=c["id"], parent=c["id"], track=g["name"], media="audio", rank=c["rank"],
                    part=c["part"], take=c["take"], bars=c["bars"], bar=c["abs_bar"], kind="pick",
                    name=base, file=str(f), chroma=ch, score=c["score"],
                    tune_score=c["tune_score"], timing_score=c["timing_score"],
                ))
                c["variations"] = []
                if variations > 0:
                    (od / tdir / "variations").mkdir(exist_ok=True)
                    for v, kind, vy, info in make_variations(cy, TAKE_SR, c, bpb, variations, seed * 131 + ti, complexity):
                        vf = od / tdir / "variations" / (clean(f"{c['rank']:02d} {c['part']} {base} v{v} {kind}") + ".wav")
                        sf.write(str(vf), vy, TAKE_SR, subtype="PCM_24")
                        c["variations"].append(dict(n=v, kind=kind, file=str(vf)))
                        loops.append(dict(
                            id=f"{tid}:{c['rank']}v{v}", parent=c["id"], track=g["name"], media="audio",
                            rank=c["rank"], part=c["part"], take=c["take"], bars=c["bars"], bar=c["abs_bar"],
                            kind=f"v{v} {kind}", name=f"{base} v{v} {kind}", file=str(vf),
                            chroma=chroma(vy, TAKE_SR), score=c["score"],
                            tune_score=c["tune_score"], timing_score=c["timing_score"],
                        ))
            del audio, rendered
        else:
            # MIDI track takes: track-wide groove template + bar windowing + human-feel MIDI edge fix
            all_beats = []
            prepared = {}
            for tk in g["takes"]:
                first = int(math.ceil(tk["s"] / bpb - 1e-9))
                offset = first * bpb - tk["s"]
                prepared[tk["n"]] = (tk, first, offset)
                all_beats.extend([n[1] - offset for n in tk["notes"]])
            track_groove = SP.groove_template(all_beats, bpb)
            midi_an = {}
            for tk in g["takes"]:
                _, first, offset = prepared[tk["n"]]
                an = analyse_midi_take(tk["notes"], offset, tk["e"] - tk["s"], bpb)
                midi_an[tk["n"]] = (tk, an, first, offset)
                if len(an["sections"]) >= len(track_sections):
                    track_sections = [dict(s, start_bar=first + s["start_bar"], end_bar=first + s["end_bar"])
                                      for s in an["sections"]]
                for c in score_midi_windows(an, tk["notes"], [L for L in sizes if L <= an["nbars"]],
                                            track_groove, spb, g["name"]):
                    c.update(take=tk["n"], local_bar=c["bar"], abs_bar=first + c["bar"])
                    cands.append(c)
            if cands:
                cands = _dedupe_midi_cands(cands, midi_an, bpb)
            picks = choose_takes(cands, per_track, sizes)
            tempo_us = int(round(60_000_000.0 / tempo))
            for c in picks:
                tk, an, first, offset = midi_an[c["take"]]
                start_b = offset + (c["local_bar"] - 1) * bpb
                end_b = start_b + c["bars"] * bpb
                ed = fix_midi_edges(tk["notes"], start_b, end_b)
                c["bar"] = c["abs_bar"]
                c["flags"] = ed["flags"]
                c["midi_edges"] = dict(nudged=ed["nudged"], shortened=ed["shortened"], removed=ed["removed"])
                c["notes"] = ed["notes"]
                c["note_ids"] = ed["note_ids"]
                base = f"take{c['take']} bar {c['abs_bar']} x{c['bars']}"
                f = od / tdir / (clean(f"{c['rank']:02d} {c['part']} {base}") + ".mid")
                LE.write_midi(f, ed["notes"], tempo=tempo_us)
                c["file"] = str(f)
                c["id"] = f"{tid}:{c['rank']}"
                c["variations"] = []
                ch = midi_chroma(ed["notes"])
                loops.append(dict(
                    id=c["id"], parent=c["id"], track=g["name"], media="midi", rank=c["rank"],
                    part=c["part"], take=c["take"], bars=c["bars"], bar=c["abs_bar"], kind="pick",
                    name=base, file=str(f), notes=ed["notes"], note_ids=ed["note_ids"], chroma=ch,
                    score=c["score"], tune_score=c["tune_score"], timing_score=c["timing_score"],
                ))

        log(f"{g['name']} ({g['kind']}): {len(g['takes'])} takes, {len(cands)} candidate windows, {len(picks)} picks ({time.time() - tt:.0f} s)")
        res_tracks.append(dict(id=tid, name=g["name"], kind=g["kind"], takes=len(g["takes"]),
                               sections=track_sections, picks=picks, loops=loops))

    cb = build_combos([dict(name=t["name"], loops=t["loops"]) for t in res_tracks], combos, seed, log)
    scenes = build_scene_rows(res_tracks, cb, rows=rows)
    for t in res_tracks:
        for l in t["loops"]:
            l["chroma"] = [round(float(x), 4) for x in l["chroma"]]
    present_parts = sorted({c["part"] for t in res_tracks for c in t["picks"]}, key=lambda p: SP.PART_ORDER.get(p, 99))
    res = dict(mode="takes", set=str(als), out_dir=str(od), tempo=tempo, bpb=bpb, sample_rate=TAKE_SR,
               seed=seed, bars=sizes, rows=rows, parts=present_parts, tracks=res_tracks,
               scenes=scenes, combos=cb, warnings=sorted(set(warn)), seconds=round(time.time() - t0, 1))
    write_takes_report(od, res)
    return res, od


def _fmt_tune(c):
    if c.get("tune_score") is None:
        return "-"
    dev = c.get("tune_dev_cents")
    return f"{c['tune_score']:.2f} ({dev:.0f}c)" if dev is not None else f"{c['tune_score']:.2f}"


def _fmt_timing(c):
    if c.get("timing_score") is None:
        return "-"
    dev = c.get("timing_dev_ms")
    return f"{c['timing_score']:.2f} ({dev:.1f}ms)" if dev is not None else f"{c['timing_score']:.2f}"


def write_takes_report(od, res):
    md = [f"# Loop set from takes: {Path(res['set']).name}", "",
          f"{res['tempo']:g} BPM, {res['bpb']} beats a bar, seed {res['seed']}, window sizes {res['bars']} bars, "
          f"{res['rows']} scene rows. Measured, not heard: play each one and trust your ears over the score.", ""]
    for t in res["tracks"]:
        md += [f"## {t['name']} ({t.get('kind', 'audio')}, {t['takes']} takes)", "",
               "| rank | part | take | song bar | bars | score | seam | tune | timing | flags | variations |",
               "|---|---|---|---|---|---|---|---|---|---|---|"]
        for c in t["picks"]:
            v = ", ".join(f"v{x['n']} {x['kind']}" for x in c["variations"]) or "-"
            md.append(f"| {c['rank']} | {c.get('part', 'Verse')} | {c['take']} | {c['abs_bar']} | {c['bars']} | "
                      f"{c['score']:.2f} | {c['seam']:.2f} | {_fmt_tune(c)} | {_fmt_timing(c)} | "
                      f"{', '.join(c['flags']) or '-'} | {v} |")
        md.append("")
    names = {l["id"]: f"{l['track']} {l['name']}" for t in res["tracks"] for l in t["loops"]}
    if res.get("scenes"):
        md += ["## Session Scenes", "",
               "Ordered by song part then rank (default 8 rows; pass `--rows N` for more).", "",
               "| row | scene | part | bars | clips |",
               "|---|---|---|---|---|"]
        for sc in res["scenes"]:
            clips = ", ".join(f"{k}: {names[v]}" for k, v in sc["slots"].items() if v) or "-"
            md.append(f"| {sc['row']} | {sc['name']} | {sc['part']} | {sc['bars']} | {clips} |")
        md.append("")
    if res["combos"]:
        md += ["## Combos", "", "Each combo plays one loop per instrument, all the same length; harmony = how well the loops' pitch "
               "content agrees (1 is best).", ""]
        for c in res["combos"]:
            parts = ", ".join(f"{k}: {names[v]}" for k, v in c["slots"].items() if v)
            md.append(f"- Combo {c['n']} ({c.get('part', 'Verse')}, {c['bars']} bars, harmony {c['harmony']:.2f}): {parts}")
    if res["warnings"]:
        md += ["", "## Warnings", ""] + [f"- {w}" for w in res["warnings"]]
    (od / "LOOPSET.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (od / "loopset.json").write_text(json.dumps(res, indent=1), encoding="utf-8")


def _trailing_empty(root):
    """How many scenes at the end of the set are empty (no name, no clip on any track)."""
    scenes_el = root.find(".//Scenes")
    if scenes_el is None:
        return 0
    scenes = list(scenes_el)
    lists = [l for l in root.iter("ClipSlotList") if len(l)]
    n = 0
    for i in range(len(scenes) - 1, -1, -1):
        if _tv(scenes[i], "./Name") or any(i < len(l) and l[i].find("./ClipSlot/Value/AudioClip") is not None or
                                           i < len(l) and l[i].find("./ClipSlot/Value/MidiClip") is not None for l in lists):
            break
        n += 1
    return n


def _new_scene_el(scene_id, tempo=120.0):
    sc = ET.Element("Scene", {"Id": str(scene_id)})
    ET.SubElement(sc, "Name", {"Value": ""})
    ET.SubElement(sc, "Annotation", {"Value": ""})
    ET.SubElement(sc, "Color", {"Value": "-1"})
    ET.SubElement(sc, "Tempo", {"Value": repr(float(tempo))})
    ET.SubElement(sc, "TimeSignatureId", {"Value": "201"})
    ET.SubElement(sc, "LomId", {"Value": "0"})
    return sc


def _new_clip_slot_el(slot_id):
    slot = ET.Element("ClipSlot", {"Id": str(slot_id)})
    ET.SubElement(slot, "LomId", {"Value": "0"})
    inner = ET.SubElement(slot, "ClipSlot")
    ET.SubElement(inner, "Value")
    ET.SubElement(slot, "HasStop", {"Value": "true"})
    return slot


def _grow_scenes(root, total):
    """Ensure the set has at least `total` scenes and every ClipSlotList / GroupTrack Slots has one
    slot per scene. Creates `<Scenes>` if absent. Returns the previous scene count."""
    total = max(1, int(total))
    scenes = root.find(".//Scenes")
    if scenes is None:
        live_set = root.find(".//LiveSet")
        if live_set is None:
            live_set = root
        scenes = ET.SubElement(live_set, "Scenes")
    old = len(scenes)
    if old == 0:
        tempo = B.set_tempo(root)
        for i in range(total):
            scenes.append(_new_scene_el(i, tempo))
    elif old < total:
        tpl = scenes[0]
        nxt = max(int(s.get("Id")) for s in scenes) + 1
        for _ in range(old, total):
            sc = copy.deepcopy(tpl)
            sc.set("Id", str(nxt)); nxt += 1
            B.set_val(sc, "./Name", "")
            B.set_val(sc, "./Annotation", "")
            scenes.append(sc)
    target = max(len(scenes), total)
    # Only grow lists that already hold slots. Return/Main/PreHear tracks keep an empty
    # FreezeSequencer ClipSlotList; giving them slots makes Live 12 crash (SIGSEGV) seconds after load.
    # With no scenes at all (old == 0) every list is empty, so grow the clip tracks' lists only.
    no_slots = {id(l) for tag in ("ReturnTrack", "MainTrack", "MasterTrack", "PreHearTrack")
                for t in root.iter(tag) for l in t.iter("ClipSlotList")}
    lists = [l for l in root.iter("ClipSlotList") if len(l) or (old == 0 and id(l) not in no_slots)]
    # group tracks keep one GroupTrackSlot per scene too; Live crashes if they fall short
    lists += [g.find("./Slots") for g in root.iter("GroupTrack") if g.find("./Slots") is not None and len(g.find("./Slots"))]
    for lst in lists:
        while len(lst) < target:
            if len(lst):
                slot = copy.deepcopy(lst[-1])
                slot.set("Id", str(len(lst)))
                for val in slot.findall("./ClipSlot/Value"):
                    for ch in list(val):
                        val.remove(ch)
            else:
                slot = _new_clip_slot_el(len(lst))
            lst.append(slot)
    return old


def _renumber_clip_ids(root):
    """Live crashes on load when clips on one track share an Id: give every clip on each track its own."""
    for t in root.find(".//Tracks"):
        for i, c in enumerate(e for e in t.iter() if e.tag in ("AudioClip", "MidiClip")):
            c.set("Id", str(i))


def apply_takes(src, dst, res, notes):
    """New set: a "<track> loops" track per instrument (AudioTrack or MidiTrack) and Session scenes
    ordered by song part then rank (default 8 rows, `--rows N` for more). Extra scenes are created
    automatically in the NEW set. The source set is never touched."""
    from hypnomix.session import automation as aa
    tree = aa.load(src); root = tree.getroot()
    tracks = {t.get("Id"): t for t in root.find(".//Tracks") if t.tag in ("AudioTrack", "MidiTrack")}
    bpb = res["bpb"]
    order = [t for t in res["tracks"] if t["id"] in tracks]
    by_id = {l["id"]: l for t in order for l in t["loops"]}
    scene_rows = res.get("scenes") or build_scene_rows(order, res.get("combos") or [], rows=res.get("rows", DEFAULT_ROWS))
    min_rows = max(int(res.get("rows", DEFAULT_ROWS)), len(scene_rows))

    added, new_of, tpl_of, kind_of, midi_take_clips = [], {}, {}, {}, {}
    for t in order:
        el = tracks[t["id"]]
        is_midi = el.tag == "MidiTrack"
        if is_midi:
            tpl = (el.findall("./DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events/MidiClip")
                   or el.findall(".//TakeLanes//MidiClip")
                   or el.findall("./DeviceChain/MainSequencer/ClipSlotList/ClipSlot/ClipSlot/Value/MidiClip"))
            for tk in _midi_takes_of_track(el, bpb):
                midi_take_clips[(t["name"], tk["n"])] = tk["el"]
        else:
            tpl = (B.clips_of(el) or el.findall(".//TakeLanes//AudioClip")
                   or el.findall("./DeviceChain/MainSequencer/ClipSlotList/ClipSlot/ClipSlot/Value/AudioClip"))
        if not tpl:
            notes.append(f"{t['name']}: no clip to copy settings from, skipped")
            continue
        tpl_of[t["name"]] = tpl[0]
        kind_of[t["name"]] = "midi" if is_midi else "audio"
        new = _clone_track_any(root, el, f"{t['name']} loops")
        new_of[t["name"]] = new
        added.append(f"{t['name']} loops")
    if not added:
        notes.append("no track could be used: nothing to write")
        return False

    scenes_el = root.find(".//Scenes")
    n_sc = len(scenes_el) if scenes_el is not None else 0
    free = _trailing_empty(root)
    old = n_sc - min(free, min_rows)                    # reuse trailing empty scenes, append only the shortfall
    _grow_scenes(root, max(old + min_rows, min_rows))
    scenes = list(root.find(".//Scenes"))
    for r, sc in enumerate(scene_rows):
        B.set_val(scenes[old + r], "./Name", sc["name"])

    placed = 0
    for r, sc in enumerate(scene_rows):
        for tname, lid in sc["slots"].items():
            if not lid or tname not in new_of or lid not in by_id:
                continue
            l = by_id[lid]
            slots = [s.find("./ClipSlot/Value") for s in new_of[tname].findall("./DeviceChain/MainSequencer/ClipSlotList/ClipSlot")]
            if kind_of[tname] == "midi":
                src_clip = midi_take_clips.get((tname, l.get("take")), tpl_of[tname])
                slots[old + r].append(
                    session_midi_clip(src_clip, l["notes"], l["name"], l["bars"] * bpb, note_ids=l.get("note_ids"))
                )
            else:
                wm = 0 if is_drum(tname) else 6
                slots[old + r].append(session_clip(tpl_of[tname], Path(l["file"]), l["name"], l["bars"] * bpb, wm))
            placed += 1

    reused = n_sc - old
    created = max(0, len(scenes) - n_sc)
    notes.append(f"{len(scene_rows)} scene row(s) placed from scene {old + 1} (total {len(scenes)} scenes: "
                 f"{reused} empty reused, {created} added); {placed} clips on {len(added)} new track(s), "
                 f"at the set's tempo ({res['tempo']:g} BPM)")
    _renumber_clip_ids(root)
    return B.finish(tree, src, dst, added=added)


# ---------------------------------------------------------------- main
def build_stems_scenes(picks, anchor, rows=DEFAULT_ROWS):
    """Order stems-mode picks (and anchor variations if needed) by song part then rank into Session scenes."""
    ordered = sorted(picks, key=lambda c: (SP.PART_ORDER.get(c.get("part", "Verse"), 99), c["rank"]))
    part_counter = {}
    scenes = []
    for c in ordered:
        p = c.get("part", "Verse")
        part_counter[p] = part_counter.get(p, 0) + 1
        idx = part_counter[p]
        c["part_index"] = idx
        scenes.append({
            "row": len(scenes) + 1,
            "name": SP.scene_name(p, idx, c["bars"]),
            "part": p,
            "part_index": idx,
            "bars": c["bars"],
            "rank": c["rank"],
            "kind": "pick",
            "pick_rank": c["rank"],
        })
    for c in ordered:
        p = c.get("part", "Verse")
        idx = c["part_index"]
        for v in c.get("variations") or []:
            scenes.append({
                "row": len(scenes) + 1,
                "name": SP.scene_name(p, idx, c["bars"], variant=f"v{v['n']}"),
                "part": p,
                "part_index": idx,
                "bars": c["bars"],
                "rank": c["rank"],
                "kind": "variation",
                "pick_rank": c["rank"],
                "variation": v["n"],
                "anchor": anchor,
            })
    return scenes[: max(len(ordered), int(rows))] if rows else scenes


def run(stems_dir, bpm=None, downbeat=None, bars=(1, 2, 4, 8), top=6, variations=4, anchor=None,
        complexity="normal", out=None, seed=1, bpb=4, rows=DEFAULT_ROWS, log=print):
    """Everything but writing the set. Returns (result dict, out dir)."""
    stems, sr = load_stems(stems_dir)
    drums = pick_drums(stems)
    if anchor:
        k = find_stem(stems, anchor)
        if k is None:
            sys.exit(f"no stem named {anchor!r}: " + ", ".join(stems))
        anchor = k
    else:
        anchor = drums or max(stems, key=lambda k: rms(stems[k]))
    bpm_, down, how = grid(stems, sr, bpm, downbeat, bpb, drums)
    bar = 60.0 / bpm_ * bpb
    if down >= bar:                                       # bar 1 is the first bar line from the start of the stems
        down -= bar * int(down // bar)
    log(f"{len(stems)} stems at {sr} Hz; tempo used: {bpm_:.2f} BPM, first bar line at {down:.3f} s ({how}); anchor: {anchor}")
    an = analyse(stems, sr, bpm_, down, bpb)
    cands = score_windows(an, sorted(set(bars)))
    if cands:
        mix_mono = an.get("mix_mono")
        if mix_mono is None:
            mix_mono = sum(_mono_arr(y) for y in stems.values())
        cands = _dedupe_audio_cands(
            cands,
            lambda c: mix_mono[an["line"](c["bar"] - 1): an["line"](c["bar"] - 1 + c["bars"])],
        )
    picks = choose(cands, top)
    if not picks:
        sys.exit("no loop candidates: too few full bars, or the stems are mostly silent. Check the tempo "
                 "(--bpm, --downbeat) and the window sizes (--bars).")
    from hypnomix.core.paths import out_at
    od = out_at(out, "loopset", Path(stems_dir).name)
    for c in picks:
        cuts = cut_pick(stems, sr, an, c, anchor)
        folder = clean(f"{c['rank']:02d} {c['part']} {c['bars']}b")
        (od / folder).mkdir(parents=True, exist_ok=True)
        c["folder"], c["files"] = folder, {}
        for k, y in cuts.items():
            p = od / folder / (clean(k) + ".wav")
            sf.write(str(p), y, sr, subtype="PCM_24")
            c["files"][k] = str(p)
        c["variations"] = []
        if variations > 0:
            (od / folder / "variations").mkdir(exist_ok=True)
            for v, kind, y, info in make_variations(cuts[anchor], sr, c, bpb, variations, seed, complexity):
                p = od / folder / "variations" / (clean(f"{anchor} v{v} {kind}") + ".wav")
                sf.write(str(p), y, sr, subtype="PCM_24")
                c["variations"].append(dict(n=v, kind=kind, file=str(p), **info))
    scenes = build_stems_scenes(picks, anchor, rows=max(int(rows), len(picks) + sum(len(c["variations"]) for c in picks)))
    present_parts = sorted({c["part"] for c in picks}, key=lambda p: SP.PART_ORDER.get(p, 99))
    res = dict(mode="stems", stems_dir=str(stems_dir), out_dir=str(od), sample_rate=sr, bpm=round(bpm_, 3),
               downbeat=round(down, 4), bpb=bpb, rows=int(rows), grid=how, anchor=anchor, complexity=complexity,
               seed=seed, stems=list(stems), parts=present_parts, sections=an["sections"], picks=picks, scenes=scenes)
    write_report(od, res)
    return res, od


def write_report(od, res):
    md = [f"# Loop set: {Path(res['stems_dir']).name}", "",
          f"Tempo used {res['bpm']:.2f} BPM, first bar line at {res['downbeat']:.3f} s ({res['grid']}). "
          f"Anchor stem: {res['anchor']}; variations {res['complexity']}, seed {res['seed']}.",
          "Measured, not heard: play each one and trust your ears over the score.", "",
          "| rank | part | bars | start bar | section | score | seam | quality | tune | timing | flags | variations |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in res["picks"]:
        v = ", ".join(f"v{x['n']} {x['kind']}" for x in c["variations"]) or "-"
        md.append(f"| {c['rank']} | {c.get('part', 'Verse')} | {c['bars']} | {c['bar']} | {c['section']} | "
                  f"{c['score']:.2f} | {c['seam']:.2f} | {c['quality']:.2f} | {_fmt_tune(c)} | {_fmt_timing(c)} | "
                  f"{', '.join(c['flags']) or '-'} | {v} |")
    md += ["", "Flags: `no_transient` = no attack near a bar line, the bar line is kept; `length_off` = the cut is more than "
           "25 ms off the grid length (Live stretches it); `tail_rings` = the end rings loudly."]
    (od / "LOOPSET.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (od / "loopset.json").write_text(json.dumps(res, indent=1), encoding="utf-8")


def _bars_arg(vals, default):
    out = []
    for x in (vals or default):
        out += [int(p) for p in str(x).split(",") if p.strip()]
    return sorted(set(out))


def _emit_json(res, dest, applied=None, notes=None):
    payload = dict(res)
    payload["applied"] = str(applied) if applied else None
    if notes is not None:
        payload["apply_notes"] = list(notes)
    text = json.dumps(payload, indent=2)
    if dest == "-":
        print(text)
    else:
        Path(dest).write_text(text + "\n", encoding="utf-8")


def main_takes(a):
    if not Path(a.takes).is_file():
        sys.exit(f"no such set: {a.takes}")
    if a.apply and Path(a.apply).exists():
        sys.exit(f"{Path(a.apply).name} already exists: nothing is ever overwritten, give a new name")
    out = a.out or str(Path(a.takes).parent / f"{Path(a.takes).stem} loopset")
    tracks = [x for x in (a.tracks or "").split(",") if x.strip()] or None
    json_stdout = a.json == "-"
    log = (lambda *_: None) if json_stdout else print
    res, od = run_takes(a.takes, tracks, a.per_track, _bars_arg(a.bars, ["2,4,8"]),
                        3 if a.variations is None else a.variations, a.combos, a.seed, out,
                        a.complexity, rows=a.rows, log=log)
    if not json_stdout:
        for t in res["tracks"]:
            print(f"{t['name']:<22} {t['takes']:>3} takes  " + ", ".join(
                f"{c.get('part', 'Verse')} t{c['take']} bar {c['abs_bar']} x{c['bars']}" for c in t["picks"]))
        print(f"{len(res['scenes'])} scene rows ({len(res['combos'])} combos); {res['seconds']:.0f} s")
        for w in res["warnings"]:
            print("  !", w)
        print(f"\n→ {od}")
    notes = []
    if a.apply:
        if json_stdout:
            with contextlib.redirect_stdout(io.StringIO()):
                ok = apply_takes(Path(a.takes), Path(a.apply), res, notes)
        else:
            ok = apply_takes(Path(a.takes), Path(a.apply), res, notes)
            for n in notes:
                print(" ", n)
        if not ok:
            sys.exit(1)
    if a.json:
        _emit_json(res, a.json, applied=a.apply, notes=notes if a.apply else None)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix loopset", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stems", nargs="?", help="folder of exported stems")
    ap.add_argument("--bpm", type=A.number(20, 400)); ap.add_argument("--downbeat", type=float, help="seconds where bar 1 starts")
    ap.add_argument("--bpb", type=int, default=4, help="beats per bar")
    ap.add_argument("--bars", nargs="+", default=None, help="window sizes in bars (stems: 1 2 4 8; takes: 2,4,8)")
    ap.add_argument("--top", type=int, default=6)
    ap.add_argument("--rows", type=int, default=DEFAULT_ROWS, help="Session scene rows (default 8; extra scenes created automatically)")
    ap.add_argument("--variations", type=int, default=None, help="variations per loop (stems: 4, takes: 3)"); ap.add_argument("--anchor")
    ap.add_argument("--complexity", choices=sorted(CHANGES), default="normal")
    ap.add_argument("--seed", type=int, default=1); ap.add_argument("--out")
    ap.add_argument("--set", metavar="SET.als"); ap.add_argument("--apply", metavar="NEW.als")
    ap.add_argument("--takes", metavar="SET.als", help="takes mode: loops from the long take clips of a Live set")
    ap.add_argument("--tracks", help='takes mode: only these tracks, "name,name"')
    ap.add_argument("--per-track", type=int, default=6, help="takes mode: loops per track")
    ap.add_argument("--combos", type=int, default=16, help="takes mode: combinations of instruments")
    ap.add_argument("--json", nargs="?", const="-", metavar="OUT.json",
                    help="print JSON summary to stdout (or write to OUT.json) for Studio panel / agent")
    a = ap.parse_args(argv)
    if a.bpb < 1:
        ap.error("--bpb must be 1 or more")             # 0 made every bar zero seconds long (division by zero)
    if a.takes:
        return main_takes(a)
    if not a.stems:
        ap.error("give a folder of stems, or --takes SET.als")
    a.bars = _bars_arg(a.bars, ["1", "2", "4", "8"])
    a.variations = 4 if a.variations is None else a.variations
    if bool(a.set) != bool(a.apply):
        sys.exit("--set SET.als and --apply NEW.als go together")
    if not Path(a.stems).is_dir():
        sys.exit(f"{a.stems} is not a folder of stems")
    if a.apply:
        if not Path(a.set).is_file():
            sys.exit(f"no such set: {a.set}")
        if Path(a.apply).exists():
            sys.exit(f"{Path(a.apply).name} already exists: nothing is ever overwritten, give a new name")
    json_stdout = a.json == "-"
    log = (lambda *_: None) if json_stdout else print
    res, od = run(a.stems, a.bpm, a.downbeat, a.bars, a.top, a.variations, a.anchor, a.complexity,
                  a.out, a.seed, a.bpb, rows=a.rows, log=log)
    if not json_stdout:
        print(f"\n{'rank':>4} {'part':<7} {'bars':>4} {'start bar':>9} {'section':>7} {'score':>6} {'seam':>5} {'tune':>5} {'time':>5}  flags")
        for c in res["picks"]:
            ts = f"{c['tune_score']:.2f}" if c.get("tune_score") is not None else "  -"
            tm = f"{c['timing_score']:.2f}" if c.get("timing_score") is not None else "  -"
            print(f"{c['rank']:>4} {c.get('part', 'Verse'):<7} {c['bars']:>4} {c['bar']:>9} {c['section']:>7} "
                  f"{c['score']:>6.2f} {c['seam']:>5.2f} {ts:>5} {tm:>5}  {', '.join(c['flags']) or '-'}")
        print(f"\n→ {od}")
    notes = []
    if a.apply:
        ordered = sorted(res["picks"], key=lambda c: (SP.PART_ORDER.get(c.get("part", "Verse"), 99), c["rank"]))
        P = len(ordered)
        plan = {}
        scene_names = {}
        part_counter = {}
        for row_i, c in enumerate(ordered):
            p = c.get("part", "Verse")
            part_counter[p] = part_counter.get(p, 0) + 1
            pnum = part_counter[p]
            scene_names[row_i] = SP.scene_name(p, pnum, c["bars"])
            for k, f in c["files"].items():
                plan.setdefault(k, []).append((row_i, Path(f), f"Loop {c['rank']} {p} {c['bars']} bars",
                                               c["bars"] * res["bpb"]))
            for v in c["variations"]:
                vrow = P + row_i * max(1, len(c["variations"])) + v["n"] - 1
                scene_names[vrow] = SP.scene_name(p, pnum, c["bars"], variant=f"v{v['n']}")
                plan.setdefault(res["anchor"], []).append((vrow, Path(v["file"]),
                                                           f"Loop {c['rank']} v{v['n']} {v['kind']}",
                                                           c["bars"] * res["bpb"]))
        if json_stdout:
            with contextlib.redirect_stdout(io.StringIO()):
                ok = apply_set(Path(a.set), Path(a.apply), plan, res["bpb"], notes, scene_names=scene_names, min_rows=a.rows)
        else:
            ok = apply_set(Path(a.set), Path(a.apply), plan, res["bpb"], notes, scene_names=scene_names, min_rows=a.rows)
            for n in notes:
                print(" ", n)
        if not ok:
            sys.exit(1)
    if a.json:
        _emit_json(res, a.json, applied=a.apply, notes=notes if a.apply else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
