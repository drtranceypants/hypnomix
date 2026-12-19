#!/usr/bin/env python3
"""Natural pitch correction for vocal takes (note-by-note, like a graphical pitch editor's natural mode).

Reads a monophonic vocal file, finds every sung note, and moves each note's centre toward the right
pitch while leaving everything inside the note (vibrato, scoops, slides, breath) as it was sung.

  target   the nearest semitone in the SONG's tuning (measured from the notes, not assumed A=440).
           Only notes sung near a quarter-tone (ambiguous) use the key, or with --guide the lead
           vocal (the more consonant choice against what the lead sings at that moment).
           Harmonies come out matched to each other because every part is locked to the same grid.
  amount   how far to pull each note (default 0.35: extremely gentle; 1.0 = fully in tune)
  leave    notes already within --tolerance cents are untouched; a note sung halfway between two
           notes that neither the key nor the guide can settle is flagged, not changed
  sure     a note's pitch is read where it settles (not its scoop in or fall off). A note with too little
           settled pitch to measure (very short, or sliding all the way) is moved less, or left alone (UNSURE)
  drift    optional (--drift 0.5): also flatten slow pitch drift inside long notes; vibrato stays
  chord    every correction is checked against the chord the instruments play under the note (--chords
           INSTRUMENTAL.wav, else the --ref mix). A target that clashes with the chord while the other neighbour
           fits it is NOT moved: it is asked about (ASK in the report). Answer with --note-answer 0:15.32=C.
           Applying corrections without a chord source is refused (--no-chord-check to override).

The shift is done by Rubber Band (R3 engine, formants preserved so the voice keeps its character). Each
correction glides in and out over about 80 ms (an S-curve, not a step), moved notes that follow each other
within 0.2 s stay shifted across the gap, and each shifted stretch is joined to the take where its waveform
lines up with the original, so there is no click, level dip or pitch jump at a join. Only the stretches
with a moved note are replaced (about 0.1 s past each end): every other sample is the original take.

Usage:
  hypnomix tune IN.wav OUT.wav --ref MIX.wav [--chords INSTRUMENTAL.wav] [--key "A minor"] [--amount 0.35] [--guide LEAD.wav]
  hypnomix tune IN.wav OUT.wav --ref MIX.wav --chords INSTRUMENTAL.wav --note-answer 0:15.32=C   (your call on an ASK)
  hypnomix tune IN.wav --report-only --ref MIX.wav     (just measure; the report goes to hypnomix-out/tune, numbered if one is there already)
  hypnomix tune IN.wav OUT.wav --ref MIX.wav --scales KEY.json [--answer F#] [--answer "17-24=both"]
           per-section scales from `hypnomix key --sections --json KEY.json` (songs that change key or borrow
           chords); --answer settles the sections the key map was unsure about (unanswered: notes on the disputed
           pitches are left exactly as sung; notes both scales share are tuned)
Writes OUT.wav plus OUT.notes.txt (every note: time, sung, target, cents before/after) and OUT.png.
The pitch track of a take (the slow part, minutes for a long take) is kept in <HypnoMix home>/cache/pitch, named by the
audio itself, so a changed take is always tracked again and the same take (the scan, the previews, the fix) only once.
Disk care clears it; HYPNOMIX_NO_CACHE=1 tracks every time.
Needs Rubber Band 3+ (`brew install rubberband` on a Mac; without it tune stops at once with one line that says how to get it
on your system).
"""
import argparse, math, subprocess, sys, tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
import librosa

from hypnomix.studio import chords as CH
from hypnomix.studio import harmony as HM

SR_A = 22050          # analysis sample rate
HOP = 220             # ~10 ms analysis hop at 22.05 kHz
FRAME = 1024
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAJOR = [0, 2, 4, 5, 7, 9, 11]
MINOR = [0, 2, 3, 5, 7, 8, 10]
# Krumhansl-Kessler key profiles
KK_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KK_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
CONSONANT = {0, 3, 4, 5, 7, 8, 9}  # semitone intervals that sound settled against the lead


# ---------------------------------------------------------------- analysis
def active_regions(y, sr, floor_db=-50.0, pad=0.3):
    """Stretches where someone is singing (so silence isn't pitch-tracked)."""
    blk = int(sr * 0.05)
    n = len(y) // blk
    rms = np.sqrt((y[: n * blk] ** 2).reshape(n, blk).mean(1) + 1e-12)
    on = 20 * np.log10(rms) > floor_db
    regions, i = [], 0
    while i < n:
        if not on[i]:
            i += 1
            continue
        j = i
        while j < n and on[j]:
            j += 1
        regions.append([max(0.0, i * 0.05 - pad), min(len(y) / sr, j * 0.05 + pad)])
        i = j
    merged = []
    for a, b in regions:
        if merged and a - merged[-1][1] < 0.5:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return merged


PITCH_VERSION = 1          # raise it whenever the tracking below changes: older kept results are then ignored
PITCH_KEEP = 300           # tracks kept (about 30 kB a minute of singing each); the least recently used go first
PITCH_STATS = {"hits": 0, "misses": 0}


def _pitch_file(y, sr):
    """Where this audio's pitch track is kept: <HypnoMix home>/cache/pitch/pyin-<hash>.npy (beside the other pitch cache,
    so Disk care looks after it), the hash taken of the samples, the sample rate, the analysis settings and the versions
    of librosa and numpy. The key is the audio itself, so a changed take can never return an old answer, and a copy of the
    same audio hits too."""
    import hashlib
    from hypnomix.core.atomic import cache_root
    a = np.ascontiguousarray(y)
    h = hashlib.sha1(a)
    h.update(f"|{a.dtype}|{a.shape}|{sr}|{SR_A}|{HOP}|{FRAME}|librosa {librosa.__version__}|numpy {np.__version__}"
             f"|v{PITCH_VERSION}".encode())
    k = h.hexdigest()
    return cache_root() / "pitch" / f"pyin-{k}.npy"


def track_pitch(y, sr):
    """f0 in MIDI (float, NaN where unvoiced) on a 10 ms grid over the whole file.

    pYIN's Viterbi pass is the slow part of a vocal scan (about 80 s for five minutes of singing), and a scan, the
    previews after it and the fix after those all ask for the same take. The answer is kept on disk (see _pitch_file),
    written whole and renamed, at most PITCH_KEEP tracks; HYPNOMIX_NO_CACHE=1 measures every time."""
    import os
    f = None
    if not os.environ.get("HYPNOMIX_NO_CACHE"):
        try:
            f = _pitch_file(y, sr)
            if f.exists():
                midi = np.load(f)
                if midi.ndim == 1 and midi.dtype == np.float64:
                    PITCH_STATS["hits"] += 1
                    os.utime(f)                       # recently used: kept longest when the cache is trimmed
                    return midi
        except Exception:                             # unreadable (an old crash mid-write): measure again below
            pass
    midi = _track_pitch(y, sr)
    if f is not None:
        PITCH_STATS["misses"] += 1
        tmp = None
        try:
            import threading
            from hypnomix.core.atomic import replace as atomic_replace
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_name(f"{f.stem}.{os.getpid()}.{threading.get_ident()}.tmp.npy")
            np.save(tmp, midi)
            atomic_replace(tmp, f)
            files = sorted((p for p in f.parent.glob("pyin-*.npy") if ".tmp." not in p.name), key=lambda p: p.stat().st_mtime)
            for old in files[: max(0, len(files) - PITCH_KEEP)]:
                old.unlink()
        except Exception:                             # a cache that cannot be written is just a cache
            try:
                if tmp is not None:
                    tmp.unlink()                      # (and its half-written file does not stay behind)
            except OSError:
                pass
    return midi


_VITERBI_LOCK = __import__("threading").Lock()


def _banded_viterbi_kernel():
    """The max-product pass of pYIN's Viterbi decoder for a sparse (banded) transition matrix, compiled once."""
    global _BANDED
    if _BANDED is None:
        from numba import njit

        def run(log_prob, col_ptr, col_idx, col_val, log_eps, log_p_init):
            n_steps, n_states = log_prob.shape
            value = np.empty((n_steps, n_states))
            ptr = np.zeros((n_steps, n_states), dtype=np.uint16)
            value[0] = log_prob[0] + log_p_init
            for t in range(1, n_steps):
                prev = value[t - 1]
                g = 0                                    # the first best state anywhere (a zero transition costs log_eps)
                for k in range(1, n_states):
                    if prev[k] > prev[g]:
                        g = k
                gv = prev[g] + log_eps
                for j in range(n_states):
                    best_k = -1
                    best_v = -np.inf
                    for q in range(col_ptr[j], col_ptr[j + 1]):
                        k = col_idx[q]
                        v = prev[k] + col_val[q]
                        if v > best_v:
                            best_v = v
                            best_k = k
                    if gv > best_v or (gv == best_v and g < best_k):
                        best_v = gv
                        best_k = g
                    ptr[t, j] = best_k
                    value[t, j] = log_prob[t, j] + best_v
            state = np.zeros(n_steps, dtype=np.uint16)
            best = 0
            for k in range(1, n_states):
                if value[n_steps - 1, k] > value[n_steps - 1, best]:
                    best = k
            state[n_steps - 1] = best
            for t in range(n_steps - 2, -1, -1):
                state[t] = ptr[t + 1, state[t + 1]]
            return state
        try:
            _BANDED = njit(cache=True)(run)          # compiled once per install (about 10 s), then loaded from the cache
        except Exception:                            # a read-only install: compile in memory each run
            _BANDED = njit(run)
    return _BANDED


_BANDED = None


def _orig_viterbi(prob, transition, p_init=None, return_logp=False, **extra):
    """librosa's own decoder, given only the options it was given (an older librosa knows no `transition_min_prob`)."""
    from hypnomix.studio import tune as _self
    kw = {k: v for k, v in extra.items() if v is not None}
    return _self._ORIG_VITERBI(prob, transition, p_init=p_init, return_logp=return_logp, **kw)


def banded_viterbi(prob, transition, *, p_init=None, return_logp=False, transition_min_prob=None, **extra):
    """librosa.sequence.viterbi for pYIN, the same path to the last bit, about ten times faster: pYIN's transition matrix only
    lets the pitch move a few bins a frame, so most of it is zero, and a zero entry is only ever chosen when it is the best
    state anywhere (checked once per frame) instead of for every pair of states. Anything else goes to librosa's own.

    librosa 1.0 adds `transition_min_prob` (pYIN passes 1e-4): only moves at least that likely are tried, so the
    "best state anywhere" fallback is never taken and the pass keeps just those moves, exactly as librosa does.
    Any other option a later librosa adds goes straight to librosa's own decoder."""
    lead = prob.shape[:-2]
    if (extra or return_logp or int(np.prod(lead)) != 1 or transition.shape[0] > 65535
            or (transition_min_prob is not None and not transition_min_prob >= 0)):
        return _orig_viterbi(prob, transition, p_init=p_init, return_logp=return_logp,
                             transition_min_prob=transition_min_prob, **extra)
    prob = prob.reshape(prob.shape[-2:])                # pYIN passes (1, states, frames) for one channel
    from librosa.util import tiny
    n_states = prob.shape[0]
    eps = tiny(prob)
    if p_init is None:
        p_init = np.full(n_states, 1.0 / n_states)
    log_trans = np.log(transition + eps)
    log_prob = np.log(prob + eps)
    log_p_init = np.log(p_init + eps)
    pruned = transition_min_prob is not None and transition_min_prob > 0
    if pruned:                                        # librosa: log(A + eps) >= log(min + eps), no fallback
        nz = log_trans.T >= np.log(transition_min_prob + eps)
        log_eps = -np.inf
        if not nz.any(1).all():                       # a state no move reaches: librosa says why
            return _orig_viterbi(prob[None] if lead else prob, transition, p_init=p_init,
                                 transition_min_prob=transition_min_prob)
    else:
        nz = transition.T != 0                        # column j: the states it can be reached from
        log_eps = float(np.log(0.0 + eps))
    col_ptr = np.concatenate(([0], np.cumsum(nz.sum(1)))).astype(np.int64)
    rows, cols = np.nonzero(nz)                       # row-major over transition.T: ascending k for every j
    col_idx = cols.astype(np.int64)
    col_val = log_trans.T[rows, cols].astype(np.float64)
    if not pruned and col_val.size and col_val.min() <= log_eps:
        return _orig_viterbi(prob[None] if lead else prob, transition, p_init=p_init)
    try:
        state = _banded_viterbi_kernel()(np.ascontiguousarray(log_prob.T), col_ptr, col_idx, col_val, log_eps, log_p_init)
    except Exception:                                 # no numba, or it cannot compile here: librosa's own pass
        return _orig_viterbi(prob[None] if lead else prob, transition, p_init=p_init,
                             transition_min_prob=transition_min_prob)
    return state.reshape(lead + state.shape)


_ORIG_VITERBI = None


def _pyin_region(seg):
    """Pitch (MIDI, NaN where unvoiced) of one sounding stretch at SR_A: pYIN (coarse, 10-cent bins) decides voicing and
    octave; YIN gives the exact pitch. pYIN runs with the banded Viterbi pass above (HYPNOMIX_TUNE_FAST_VITERBI=0: librosa's)."""
    import os
    global _ORIG_VITERBI
    fast = os.environ.get("HYPNOMIX_TUNE_FAST_VITERBI", "1") != "0"
    with _VITERBI_LOCK:
        if _ORIG_VITERBI is None:
            _ORIG_VITERBI = librosa.sequence.viterbi
        if fast:
            librosa.sequence.viterbi = banded_viterbi
        try:
            f0, voiced, prob = librosa.pyin(seg, fmin=65, fmax=1100, sr=SR_A, frame_length=FRAME,
                                            hop_length=HOP, center=True)
        finally:
            librosa.sequence.viterbi = _ORIG_VITERBI
    fine = librosa.yin(seg, fmin=65, fmax=1100, sr=SR_A, frame_length=FRAME, hop_length=HOP, center=True)
    coarse_m = librosa.hz_to_midi(np.nan_to_num(f0, nan=1.0))
    fine_m = librosa.hz_to_midi(np.maximum(fine[: len(f0)], 1.0))
    best = np.where(np.abs(fine_m - coarse_m) < 0.5, fine_m, coarse_m)
    return fold_octave_slips(np.where(voiced & (prob > 0.3), best, np.nan))


def _track_pitch(y, sr, regions=None, base=None):
    """The pitch track of `y`. `regions`: only these stretches (seconds; default every sounding one), written over a copy of
    `base` (default all NaN)."""
    ya = librosa.resample(y, orig_sr=sr, target_sr=SR_A) if sr != SR_A else y
    n_frames = 1 + len(ya) // HOP
    midi = np.full(n_frames, np.nan) if base is None else np.array(base, float, copy=True)
    for a, b in (active_regions(y, sr) if regions is None else regions):
        i0, i1 = int(a * SR_A), int(b * SR_A)
        seg = ya[i0:i1]
        if len(seg) < FRAME * 2:
            continue
        m = _pyin_region(seg)
        k0 = i0 // HOP
        k1 = min(n_frames, k0 + len(m))
        midi[k0:k1] = m[: k1 - k0]
    return midi


def fold_octave_slips(m, max_s=0.08):
    """The tracker sometimes reads a few frames an octave off in the middle of a note. A run shorter than max_s
    that sits a whole octave (within 0.6 semitone) from the voiced frames on BOTH sides is folded back."""
    m = np.array(m, float)
    ok = np.isfinite(m)
    n, k, lim = len(m), 1, max(1, int(max_s / (HOP / SR_A)))
    while k < n - 1:
        if ok[k] and ok[k - 1] and abs(abs(m[k] - m[k - 1]) - 12) < 0.6:
            j = k
            while j < n and ok[j] and abs(m[j] - m[k]) < 0.6:
                j += 1
            if j < n and ok[j] and j - k <= lim and abs(m[j] - m[k - 1]) < 0.6:
                m[k:j] += 12 * round((m[k - 1] - m[k]) / 12)
                k = j
                continue
        k += 1
    return m


def note_centre(body):
    """(centre, sure) for one note's pitch frames. The centre is where the note SETTLES: the median of the frames
    where the pitch is not travelling (vibrato averaged out over ~170 ms first), so a scoop in, a fall off or a
    slide to the next note does not pull it. `sure` (0-1) says how much settled pitch there was to measure:
    under ~50 ms the centre can be tens of cents out (measured on synthetic notes), from ~150 ms it is within
    a few cents. A wide spread of the settled part lowers it too."""
    from scipy.ndimage import uniform_filter1d
    body = np.asarray(body, float)
    L = len(body)
    core = body[int(L * 0.2): max(int(L * 0.2) + 1, int(L * 0.85))]     # the old estimate: the middle of the note
    fallback = float(np.nanmedian(core)) if np.isfinite(core).any() else float("nan")
    if L < 8 or not np.isfinite(body).all():
        return fallback, 0.0 if L < 8 else 0.5
    dt = HOP / SR_A
    s = uniform_filter1d(body, min(17, L | 1), mode="nearest")
    still = np.abs(np.gradient(s)) / dt < 1.5                            # semitones per second
    still[:max(1, int(L * 0.1))] = False
    if still.sum() < 5:
        return fallback, 0.0
    centre = float(np.median(s[still]))
    spread = 1.4826 * float(np.median(np.abs(s[still] - centre)))
    sure = np.clip((still.sum() * dt - 0.05) / 0.10, 0, 1) * np.clip(1 - (spread - 0.10) / 0.20, 0, 1)
    return centre, float(sure)


def frame_time(k):
    return k * HOP / SR_A


def segment_notes(midi, min_s=0.12, split=0.7):
    """Split voiced stretches into notes. A new note starts only when the (smoothed) pitch moves more
    than `split` semitones from the current note and stays there for min_s, so vibrato and scoops
    that cross a semitone boundary don't chop a note up."""
    notes = []
    voiced = ~np.isnan(midi)
    k, n = 0, len(midi)
    min_k = max(2, int(min_s / (HOP / SR_A)))
    while k < n:
        if not voiced[k]:
            k += 1
            continue
        j = k
        while j < n and voiced[j]:
            j += 1
        run = midi[k:j]
        if len(run) >= min_k:
            sm = _median(run, 11)
            starts = [0]
            ref = float(np.median(sm[:min_k]))
            i = min_k
            while i < len(sm):
                if abs(sm[i] - ref) > split:
                    win = sm[i:i + min_k]
                    if len(win) == min_k and np.all(np.abs(win - ref) > split * 0.8):
                        starts.append(i)
                        ref = float(np.median(win))
                        i += min_k
                        continue
                # follow slow movement of the current note
                ref = 0.98 * ref + 0.02 * sm[i]
                i += 1
            starts.append(len(sm))
            for a, b in zip(starts[:-1], starts[1:]):
                if b - a >= min_k:
                    notes.append(dict(k0=k + a, k1=k + b))
        k = j
    for nt in notes:
        nt["centre"], nt["sure"] = note_centre(midi[nt["k0"]:nt["k1"]])  # where it settles, and how surely
        nt["t0"], nt["t1"] = frame_time(nt["k0"]), frame_time(nt["k1"])
    return notes


def _median(x, w):
    from scipy.ndimage import median_filter
    return median_filter(x, size=w, mode="nearest")


def estimate_tuning(notes):
    """Song tuning offset in cents from A=440, from where the sung notes cluster."""
    if not notes:
        return 0.0
    dev = np.array([(n["centre"] - round(n["centre"])) for n in notes])
    w = np.array([n["t1"] - n["t0"] for n in notes])
    # circular mean so +0.49 and -0.49 average correctly
    ang = 2 * np.pi * dev
    mean = math.atan2((np.sin(ang) * w).sum(), (np.cos(ang) * w).sum()) / (2 * np.pi)
    return float(mean * 100)


def estimate_key(notes, tuning_c):
    hist = np.zeros(12)
    for n in notes:
        pc = int(round(n["centre"] - tuning_c / 100)) % 12
        hist[pc] += n["t1"] - n["t0"]
    best = None
    for root in range(12):
        for mode, prof in (("major", KK_MAJ), ("minor", KK_MIN)):
            r = np.corrcoef(hist, np.roll(prof, root))[0, 1]
            if best is None or r > best[0]:
                best = (r, root, mode)
    return best[1], best[2], best[0]


def from_reference(path):
    """Tuning (cents from A=440) and key from the song's mix or instrumental."""
    y, sr = librosa.load(path, sr=SR_A, mono=True)
    tuning_c = float(librosa.estimate_tuning(y=y, sr=sr, resolution=0.01) * 100)
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, tuning=tuning_c / 100, hop_length=2048)
    hist = chroma.sum(1)
    best = None
    for root in range(12):
        for mode, prof in (("major", KK_MAJ), ("minor", KK_MIN)):
            r = np.corrcoef(hist, np.roll(prof, root))[0, 1]
            if best is None or r > best[0]:
                best = (r, root, mode)
    return tuning_c, (best[1], best[2]), best[0]


def parse_key(s):
    parts = str(s or "").replace("♯", "#").replace("♭", "b").split()
    if not parts:
        sys.exit("the key is empty; use e.g. 'A minor' or 'Eb major'")
    name = parts[0].capitalize()
    flats = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}
    name = flats.get(name, name)
    if name not in NOTE_NAMES:
        sys.exit(f"unknown key {s!r}; use e.g. 'A minor' or 'Eb major'")
    mode = parts[1].lower() if len(parts) > 1 else "major"
    if mode not in ("major", "minor"):
        sys.exit("key mode must be major or minor")
    return NOTE_NAMES.index(name), mode


PC = {"C": 0, "C#": 1, "DB": 1, "D": 2, "D#": 3, "EB": 3, "E": 4, "F": 5, "F#": 6, "GB": 6, "G": 7, "G#": 8,
      "AB": 8, "A": 9, "A#": 10, "BB": 10, "B": 11}


def _pc(name):
    k = name.strip().replace("♯", "#").replace("♭", "b").upper()
    if k not in PC:
        sys.exit(f"unknown note {name!r} in --answer (use e.g. F, F#, Bb or 'both')")
    return PC[k]


def load_scales(path, answers=()):
    """Per-section scales from `hypnomix key --sections --json`: [(t0, t1, pitch-class set, label)], open questions.

    A section the key tool was sure about uses its scale. An unsure one (two scales that differ by one note) uses
    the person's answer: `--answer F#` (every section disputing F#), `--answer "17-24=F"` (one section) or
    `=both` (accept either note there). Unanswered unsure sections accept both notes and are listed as open.
    """
    import json
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    secs = d.get("sections")
    if not secs or "t0" not in secs[0]:
        sys.exit(f"{path}: no section times; make it with `hypnomix key --set SET --audio MIX --sections --json`")
    by_bars, every = {}, []
    for ans in answers:
        bars, _, note = ans.rpartition("=")
        (by_bars.__setitem__(bars.strip(), note.strip()) if bars else every.append(note.strip()))
    out, open_q = [], []
    uns = [sec for sec in secs if sec.get("unsure") and sec.get("disputed")]
    for bars, note in by_bars.items():
        sec = next((x for x in uns if x["bars"] == bars), None)
        if sec is None:
            sys.exit(f"--answer {bars}={note}: no key question for bars {bars} "
                     f"(questions: {', '.join(x['bars'] for x in uns) or 'none'})")
    for note in every:
        if note.lower() != "both" and not any(_pc(note) in {_pc(x) for d in sec_["disputed"] for x in d.split(",")}
                                              for sec_ in uns):
            q = sorted({f"{x['disputed'][0]} or {x['disputed'][1]}" for x in uns})
            sys.exit(f"--answer {note}: no key question is about that note (questions: {'; '.join(q) or 'none'})")
    for sec in secs:
        r, hold = sec["root"], ()
        base = {(r + st) % 12 for st in MAJOR}
        label = sec["scale"]
        dis = sec.get("disputed")
        if sec.get("unsure") and dis:
            mine, other = ({_pc(x) for x in dis[0].split(",")}, {_pc(x) for x in dis[1].split(",")})
            union = base | other
            hit = lambda x: x.lower() != "both" and (_pc(x) in mine or _pc(x) in other)
            ans = by_bars.get(sec["bars"])
            if ans is None:
                ans = next((x for x in every if x.lower() == "both" or hit(x)), None)
            if ans is None:   # unsure and unanswered: tune only notes common to both scales, leave the rest as sung
                pcs, hold, label = union - mine - other, mine | other, f"{dis[0]} or {dis[1]} (UNANSWERED: {dis[0]} and {dis[1]} left as sung)"
                open_q.append(f"bars {sec['bars']}: {dis[0]} or {dis[1]}?")
            elif ans.lower() == "both":
                pcs, label = union, f"{label} + {dis[1]} (both, as answered)"
            elif _pc(ans) in other:
                pcs, label = (union - mine), f"{sec['runner_up']} ({dis[1]}, as answered)"
            elif _pc(ans) in mine:
                pcs, label = base, f"{label} ({dis[0]}, as answered)"
            else:
                sys.exit(f"--answer {ans!r} for bars {sec['bars']}: the question there is {dis[0]} or {dis[1]}")
        else:
            pcs = base
        out.append((float(sec["t0"]), float(sec["t1"]), frozenset(pcs), f"bars {sec['bars']}: {label}", frozenset(hold)))
    return out, open_q


def scale_at(scales, t, default):
    for t0, t1, pcs, *_ in scales or ():
        if t0 <= t < t1:
            return pcs
    return default


def hold_at(scales, t):
    """Pitch classes left exactly as sung at time t (the disputed notes of an unanswered section)."""
    for t0, t1, _, _, hold in scales or ():
        if t0 <= t < t1:
            return hold
    return frozenset()


def note_name(m):
    m = int(round(m))
    return f"{NOTE_NAMES[m % 12]}{m // 12 - 1}"


# ---------------------------------------------------------------- targets
def choose_targets(notes, tuning_c, key, guide_midi, a):
    root, mode = key
    whole = {(root + s) % 12 for s in (MAJOR if mode == "major" else MINOR)}
    off = tuning_c / 100
    for n in notes:
        scale = scale_at(getattr(a, "_scales", None), n["t0"], whole)   # the section's scale, if mapped
        c = n["centre"] - off                     # in a 440-based grid
        lo, hi = math.floor(c), math.ceil(c)
        frac = c - lo
        if lo == hi:
            cand = [lo]
        elif 0.4 <= frac <= 0.6:                  # near a quarter-tone: genuinely ambiguous
            cand = [lo, hi]
        else:
            cand = [round(c)]
        pick = cand[0]
        why = "nearest"
        if len(cand) == 2:
            g = None
            if guide_midi is not None:
                seg = guide_midi[n["k0"]:n["k1"]]
                if np.isfinite(seg).sum() > 3:
                    g = float(np.nanmedian(seg)) - off
            if g is not None:
                good = [x for x in cand if int(round(abs(x - g))) % 12 in CONSONANT]
                if len(good) == 1:
                    pick, why = good[0], "fits the lead"
            if why == "nearest":
                inscale = [x for x in cand if x % 12 in scale]
                if len(inscale) == 1:
                    pick, why = inscale[0], "in key"
                else:
                    pick, why = round(c), "nearest"
        H = getattr(a, "_harmony", None) if getattr(a, "targets", "harmony") in ("harmony", "pleasant") else None
        verdict, hsug = None, None
        if H is not None and why != "fits the lead":
            # the harmony timeline decides: a chord tone, then a note of the section's key, then the nearest; a clash with a
            # clearly read chord or key is asked about, and a note where nothing is read clearly is left as sung
            chord_h, cc, kpcs, kc = HM.at(H, n["t0"], n["t1"])
            if a.key or getattr(a, "_scales", None):         # the person's key (or section map) is the key, fully sure
                kpcs, kc = frozenset(scale), 1.0
            if getattr(a, "targets", "harmony") == "pleasant":
                cmax = max(getattr(a, "confirmed_max", 0.0), 65.0)
                pick, why, verdict, hsug = HM.choose_pleasant(c, chord_h, cc, kpcs, kc, max_auto_cents=cmax)
            else:
                pick, why, verdict, hsug = HM.choose(c, chord_h, cc, kpcs, kc)
            n["chord_conf"], n["key_conf"] = round(cc, 2), round(kc, 2)
            n["chord_h"] = sorted(chord_h)
        n["target"] = pick + off
        n["why"] = why
        n["cents"] = (n["centre"] - n["target"]) * 100
        n["out_of_key"] = (pick % 12) not in scale
        if (pick % 12) in hold_at(getattr(a, "_scales", None), n["t0"]):
            n["action"] = "hold"   # the key there is unsure and unanswered, and this is the disputed note
        elif abs(n["cents"]) < a.tolerance:
            n["action"] = "ok"
        elif verdict is None and ((len(cand) == 2 and why == "nearest") or abs(n["cents"]) > a.max):
            n["action"] = "flag"   # halfway between two notes and nothing says which was meant
        elif verdict is not None and abs(n["cents"]) > a.max and not (
                verdict == "fix" and why in ("chord tone", "in key", "in key (tension)") and abs(n["cents"]) <= max(
                    getattr(a, "confirmed_max", 0.0), 65.0 if getattr(a, "targets", "harmony") == "pleasant" else 0.0)):
            n["action"] = "flag"   # further off than --max, and the harmony does not confirm where it belongs
        elif verdict == "unclear":
            n["action"] = "unclear"
        elif verdict == "ask":
            n["action"] = "ask"
        else:
            n["action"] = "fix"
        # the chord under the note: a target that clashes with it while the other neighbour fits is asked about
        ch = getattr(a, "_chords", None)
        n["chord"], n["suggest"] = [], None
        if verdict is not None:
            n["chord"] = n.get("chord_h", [])
            if hsug is not None:
                n["suggest"] = hsug + off
            elif n["action"] == "flag" and n["chord"]:
                fits = [x for x in (math.floor(c), math.ceil(c)) if x % 12 in n["chord"]]
                if len(set(fits)) == 1:
                    n["suggest"] = fits[0] + off
        elif ch is not None and n["action"] in ("fix", "flag"):
            other = pick + (1 if c > pick else -1) if abs(c - pick) > 1e-6 else None
            v, pcs, sug = CH.verdict(pick, other, ch, n["t0"], n["t1"])
            n["chord"] = pcs
            if n["action"] == "fix" and v == "ask":
                n["action"], n["suggest"] = "ask", sug + off
            elif n["action"] == "fix" and v == "colour":
                n["colour"] = True
            elif n["action"] == "flag" and pcs:
                fits = [x for x in (math.floor(c), math.ceil(c)) if x % 12 in pcs]
                if len(set(fits)) == 1:
                    n["suggest"] = fits[0] + off
        # the person's answer for this note wins (it may be further than --max: they decided)
        ans = next((pc for t, pc in getattr(a, "_note_answers", []) if abs(t - n["t0"]) <= 0.06), None)
        if ans is not None:
            best = min((m for m in range(int(c) - 2, int(c) + 3) if m % 12 == ans), key=lambda m: abs(m - c))
            n["target"], n["why"] = best + off, "your answer"
            n["cents"] = (n["centre"] - n["target"]) * 100
            n["action"] = "fix" if abs(n["cents"]) >= 1 else "ok"
        # a note too short or unsteady to measure well is moved less, or not at all (your own answer is trusted)
        sure = 1.0 if ans is not None else float(n.get("sure", 1.0))
        if n["action"] == "fix" and sure < 0.25:
            n["action"] = "unsure"
        # a short note (a passing note, an ornament, a run) is heard less exactly and carries the style: it keeps its pitch,
        # and a note of medium length is pulled part of the way (your own answer is trusted whatever its length)
        lw = 1.0 if ans is not None else length_weight(n["t1"] - n["t0"], getattr(a, "ornament", 0.0), getattr(a, "full_length", 0.0))
        if n["action"] == "fix" and lw <= 0.0:
            n["action"] = "short"
        n["weight"] = sure * lw
        n["shift"] = -n["cents"] / 100 * a.amount * sure * lw if n["action"] == "fix" else 0.0
    return notes


CONFIRMED_MAX_C = 45.0  # a note this far off is pulled when the chord or key under it confirms the target (else --max)
ORNAMENT_S = 0.15     # notes shorter than this keep their pitch (passing notes, ornaments, runs)
FULL_LENGTH_S = 0.40  # from this long, a note gets the whole pull; in between, from half of it up


def length_weight(dur, ornament=ORNAMENT_S, full=FULL_LENGTH_S):
    """Share of the pull a note of `dur` seconds gets: 0 under `ornament`, then from 0.5 rising to 1 at `full`.
    ornament=0 and full=0 give every note the whole pull (the behaviour before 2026-12-11)."""
    if dur < ornament:
        return 0.0
    if full <= ornament or dur >= full:
        return 1.0
    return 0.5 + 0.5 * (dur - ornament) / (full - ornament)


def parse_note_answers(items):
    """["0:15.32=C", "75.3=F#"] -> [(seconds, pitch class)]"""
    out = []
    for it in items:
        t, _, nm = it.partition("=")
        nm = nm.strip().replace("Db", "C#").replace("Eb", "D#").replace("Gb", "F#").replace("Ab", "G#").replace("Bb", "A#")
        if nm not in NOTE_NAMES:
            sys.exit(f"--note-answer {it}: the note must be a name like C or F#")
        mm, _, ss = t.strip().rpartition(":")
        try:
            secs = (int(mm) * 60 if mm else 0) + float(ss)
        except ValueError:
            sys.exit(f"--note-answer {it}: the time must be seconds (75.3) or minutes:seconds (1:15.3)")
        out.append((secs, NOTE_NAMES.index(nm)))
    return out


# ---------------------------------------------------------------- shift curve + render
RAMP_S = 0.08         # a correction glides in and out over about this long (an S-curve, never a step)
BRIDGE_S = 0.2        # moved notes closer than this stay in the shifted audio across the gap between them
LEAD_S = 0.08         # the shifter starts reacting ~40 ms before a pitch change: join the original before that
TAIL_S = 0.015        # ...and join back this long after the glide out has ended
XFADE_S = 0.03        # length of each join
MERGE_S = 0.2         # two corrections closer than this share one pass (no room for two clean joins between them)
EPS_ST = 0.002        # inside a shared pass the shifter never returns to exactly zero (it would re-sync with a glitch)


def soften_curve(raw, still=None, ramp_s=RAMP_S, bridge_s=BRIDGE_S):
    """Turn per-frame shifts (semitones; NaN where nothing moves) into the curve the shifter follows.

    Each moved stretch keeps its values and is held a little past its edges, then everything is smoothed
    with a raised-cosine window, so a correction glides in and out over `ramp_s` (up to twice that for a move
    of 50 cents) and two neighbouring corrections glide into each other. A gap shorter than `bridge_s` between two moved stretches is bridged
    (the audio stays shifted through it, instead of dropping back to the original pitch for a moment).
    `still`: frames that belong to notes that must stay as sung. The curve is exactly zero there: next to
    such a note the glide happens inside the moved note instead."""
    raw = np.asarray(raw, float)
    n = len(raw)
    if still is None:
        still = np.zeros(n, bool)
    have = np.isfinite(raw) & ~still
    if not have.any():
        return np.zeros(n)
    dt = HOP / SR_A
    h = max(1, int(round(ramp_s / dt / 2)))
    edges = np.flatnonzero(np.diff(np.concatenate(([0], have.astype(np.int8), [0]))))
    runs = [[int(a), int(b)] for a, b in zip(edges[::2], edges[1::2])]
    plateau = np.where(have, raw, 0.0)
    groups = [[runs[0]]]
    for r in runs[1:]:                                   # bridge short gaps that hold no note to keep
        g0 = groups[-1][-1][1]
        if r[0] - g0 <= int(bridge_s / dt) and not still[g0:r[0]].any():
            plateau[g0:r[0]] = np.interp(np.arange(g0, r[0]), [g0 - 1, r[0]], [raw[g0 - 1], raw[r[0]]])
            groups[-1].append(r)
        else:
            groups.append([r])
    spans = [(g[0][0], g[-1][1]) for g in groups]
    out = np.zeros(n)
    for i, (a, b) in enumerate(spans):
        # a bigger move glides for longer (80 ms up to 25 cents, 160 ms from 50): never faster than ~5 cents per 10 ms
        step = max(abs(plateau[a]), abs(plateau[b - 1]), float(np.abs(np.diff(plateau[a:b])).max(initial=0.0)))
        hh = int(np.clip(round(h * step / 0.25), h, 2 * h))
        hh = max(1, min(hh, max(2, (b - a) // 3)))        # ...but a short note keeps a short glide
        lo = spans[i - 1][1] if i else 0                 # room on each side: up to the nearest still frame,
        hi = spans[i + 1][0] if i + 1 < len(spans) else n   # or half-way to the next correction
        st = np.flatnonzero(still[lo:a])
        free_l = a - (lo + st[-1] + 1) if len(st) else ((a - lo) // 2 if i else a + 2 * hh)
        st = np.flatnonzero(still[b:hi])
        free_r = int(st[0]) if len(st) else ((hi - b) // 2 if i + 1 < len(spans) else n - b + 2 * hh)
        cap = min(hh, max(0, (b - a) // 3))
        el, er = int(np.clip(free_l - hh, -cap, hh)), int(np.clip(free_r - hh, -cap, hh))
        p0, p1 = max(0, a - max(el, 0)), min(n, b + max(er, 0))
        seg = np.zeros(n)
        seg[a:b] = plateau[a:b]
        seg[p0:a], seg[b:p1] = plateau[a], plateau[b - 1]
        if el < 0:
            seg[a:a - el] = 0.0
        if er < 0:
            seg[b + er:b] = 0.0
        k = np.hanning(2 * hh + 3)[1:-1]
        w0, w1 = max(0, p0 - hh), min(n, p1 + hh)        # smooth just this correction (no glide at a file edge)
        out[w0:w1] += np.convolve(np.pad(seg[w0:w1], (hh, hh), mode="edge"), k / k.sum(), mode="valid")
    out[np.abs(out) < 1e-7] = 0.0
    out[still] = 0.0
    return out


def shift_curve(midi, notes, a, ramp_s=RAMP_S):
    """Semitone shift per analysis frame: each moved note's own shift, gliding in and out (see soften_curve)."""
    n = len(midi)
    raw = np.full(n, np.nan)
    still = np.zeros(n, bool)
    for nt in notes:
        if nt["action"] != "fix" or abs(nt["shift"]) <= 1e-4:
            still[nt["k0"]:nt["k1"]] = True
            continue
        raw[nt["k0"]:nt["k1"]] = nt["shift"]
        if a.drift > 0 and nt["t1"] - nt["t0"] > 0.4:
            body = midi[nt["k0"]:nt["k1"]]
            slow = _median(np.nan_to_num(body, nan=nt["centre"]), int(0.3 / (HOP / SR_A)) | 1)
            raw[nt["k0"]:nt["k1"]] += -(slow - nt["centre"]) * a.drift
    return soften_curve(raw, still, ramp_s)


def merge_spans(spans):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def crossfade_in(out, new, i0, i1, sr, fade_s=0.01):
    """Replace out[i0:i1] with new[i0:i1], with `fade_s` crossfades at both ends."""
    n = i1 - i0
    if n <= 0:
        return
    fade = min(int(fade_s * sr), n // 4)
    w = np.ones(n, np.float32)
    if fade:
        w[:fade] = np.linspace(0, 1, fade)
        w[n - fade:] = np.linspace(1, 0, fade)
    out[i0:i1] = out[i0:i1] * (1 - w[:, None]) + new[i0:i1] * w[:, None]


def _lag_corr(ref, y, w0, w1, max_lag):
    """Correlation of y[w0+lag:w1+lag] with ref[w0:w1] for lag in -max_lag..max_lag (None if it does not fit)."""
    L = int(min(max_lag, w0, len(y) - w1))
    if w1 - w0 < 16 or L < 1:
        return None, 0
    r, seg = ref[w0:w1].astype(np.float64), y[w0 - L:w1 + L].astype(np.float64)
    cc = np.correlate(seg, r, "valid")
    en = np.sqrt(np.maximum(np.convolve(seg * seg, np.ones(w1 - w0), "valid") * float(r @ r), 1e-20))
    return cc / en, L


def _join_lag(ref, y, w0, w1, sr, near, level, max_s):
    """Where the shifted audio lines up, waveform on waveform, with the original inside a join window.
    Returns (lag in samples, correlation there, sounding). Of the lags that fit about as well as the best one
    (a held note fits at every whole period), the one nearest `near` is taken."""
    seg = ref[w0:w1]
    if w1 - w0 < 16 or float(np.sqrt(np.mean(seg * seg) + 1e-20)) < max(1e-4, level * 0.03):
        return near, 0.0, False                          # quiet there: nothing to line up, nothing to cancel
    r, L = _lag_corr(ref, y, w0, w1, int(max_s * sr))
    if r is None:
        return near, 0.0, True
    peaks = [i for i in range(len(r)) if r[i] >= r.max() - 0.04
             and (i == 0 or r[i] >= r[i - 1]) and (i == len(r) - 1 or r[i] >= r[i + 1])]
    i = min(peaks, key=lambda i: abs(i - L - near))
    return int(i - L), float(r[i]), True


def curve_spans(curve, sr, merge_s=MERGE_S):
    """Sample ranges [s0, s1) where the curve moves anything; ranges closer than merge_s become one."""
    nz = np.abs(curve) > 0
    if not nz.any():
        return []
    edges = np.flatnonzero(np.diff(np.concatenate(([0], nz.astype(np.int8), [0]))))
    f2s = HOP / SR_A * sr
    spans = [[int((a - 1) * f2s), int(b * f2s)] for a, b in zip(edges[::2], edges[1::2])]
    out = [spans[0]]
    for a, b in spans[1:]:
        if a - out[-1][1] < merge_s * sr:
            out[-1][1] = b
        else:
            out.append([a, b])
    return out


def rb_timeout(seconds):
    """How long one Rubber Band run may take before it is stopped: twenty times the audio's own length plus two
    minutes, never under five minutes. R3 runs faster than real time on every computer HypnoMix supports, so only a
    run that has hung gets this far (tune runs six at once: one stuck run used to hold the whole tune for ever)."""
    return max(300.0, 20.0 * float(seconds) + 120.0)


def _rubberband_const(x, sr, shift_st):
    """x through offline two-pass Rubber Band (R3, formants kept) at a constant `shift_st` semitones.
    Offline two-pass R3 has ~2x lower HF distortion and vowel sheen than realtime --pitchmap mode."""
    from hypnomix.core.tools import need_rubberband, no_window_kwargs
    rb = need_rubberband("tune")
    limit = rb_timeout(len(x) / sr)
    with tempfile.TemporaryDirectory(prefix="hypnomix-work-") as td:
        seg_in, seg_out = Path(td) / "in.wav", Path(td) / "out.wav"
        sf.write(str(seg_in), x, sr, subtype="FLOAT")
        try:
            cmd = [rb, "-3", "-F", "-q", "-p", f"{float(shift_st):.5f}"]
            if x.ndim == 2 and x.shape[1] == 2:
                cmd.append("--centre-focus")
            cmd += [str(seg_in), str(seg_out)]
            r = subprocess.run(cmd,
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL, timeout=limit, **no_window_kwargs())
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(f"Rubber Band did not finish {len(x) / sr:.1f} s of audio in {limit / 60:.0f} minutes, "
                               "so it was stopped; try again") from e
        if r.returncode != 0:
            raise RuntimeError(r.stderr[-300:])
        y, _ = sf.read(str(seg_out), dtype="float32", always_2d=True)
    return y


def _rubberband(x, sr, times, shifts):
    """x through Rubber Band (R3, formants kept) following a pitch map: `shifts` semitones at sample `times`."""
    from hypnomix.core.tools import need_rubberband, no_window_kwargs
    rb = need_rubberband("tune")                              # the program's whole path
    limit = rb_timeout(len(x) / sr)
    with tempfile.TemporaryDirectory(prefix="hypnomix-work-") as td:
        seg_in, seg_out, pm = Path(td) / "in.wav", Path(td) / "out.wav", Path(td) / "pm.txt"
        sf.write(str(seg_in), x, sr, subtype="FLOAT")
        with open(pm, "w", encoding="utf-8") as f:
            for fr, sh in zip(times, shifts):
                f.write(f"{int(fr)} {sh:.5f}\n")
        try:
            cmd = [rb, "-3", "-F", "--pitch-hq", "-q"]
            if x.ndim == 2 and x.shape[1] == 2:
                cmd.append("--centre-focus")
            cmd += ["--pitchmap", str(pm), str(seg_in), str(seg_out)]
            r = subprocess.run(cmd,
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL, timeout=limit, **no_window_kwargs())
        except subprocess.TimeoutExpired as e:                # run() has already stopped the program
            raise RuntimeError(f"Rubber Band did not finish {len(x) / sr:.1f} s of audio in {limit / 60:.0f} minutes, "
                               "so it was stopped; try again") from e
        if r.returncode != 0:
            raise RuntimeError(r.stderr[-300:])
        y, _ = sf.read(str(seg_out), dtype="float32", always_2d=True)
    return y


def join_in(out, y, i0, sa, sb, sr, move_c, whole=False):
    """Put the shifted audio `y` (which starts at sample i0 of `out`) into `out` around the correction [sa, sb).

    The two joins sit where the shifted audio is at the original pitch again: one before the glide in, one
    after the glide out. At each join the shifted audio is slid until its waveform lies on the original's
    (found by correlation), so the 30 ms crossfade adds two copies of the same wave and the level does not
    dip. Lining up both ends usually needs the shifted note a fraction of a period longer or shorter: that is
    spread evenly over the whole correction, which changes its pitch by a cent or so (never more than half
    the move or 8 cents; a join that would need more keeps its timing and is crossfaded at constant
    loudness instead). The shifted audio also gets the original's loudness shape back, so attacks stay as
    sharp as they were played. `whole`: the joins are the ends of `y` (a whole phrase, in the quiet around it).
    Returns (first sample changed, last + 1, pitch change from lining up in cents, joins not lined up)."""
    N = len(out)
    xf = int(XFADE_S * sr)
    if whole:
        a0, b1 = i0, min(N, i0 + len(y))
        a1, b0 = min(a0 + xf, b1), max(b1 - xf, a0)
    else:
        a1 = max(0, sa - int(LEAD_S * sr))
        a0 = max(0, a1 - xf)
        b0 = min(N, sb + int(TAIL_S * sr))
        b1 = min(N, b0 + xf)
    if a0 < i0:
        a0 = a1 = i0
    if b1 > i0 + len(y):
        b0 = b1 = min(N, i0 + len(y))
    if b1 - a0 < 8:
        return a0, a0, 0.0, 0
    ref, ym = out[i0:i0 + len(y)].mean(1), y.mean(1)
    level = float(np.sqrt(np.mean(ref[max(0, sa - i0):max(1, sb - i0)] ** 2) + 1e-20))
    d1, r1, _ = _join_lag(ref, ym, a0 - i0, a1 - i0, sr, 0, level, 0.012)
    d2, r2, sounding = _join_lag(ref, ym, b0 - i0, b1 - i0, sr, d1, level, 0.014)
    span = max(1, sb - sa)
    bias = 1200 * np.log2(1 + (d2 - d1) / span) if abs(d2 - d1) < span else 99.0
    missed = 0
    if abs(bias) > float(np.clip(0.5 * move_c, 2.0, 8.0)):
        missed, d2, bias = int(sounding), d1, 0.0        # too far to absorb: keep the timing
        r, L = _lag_corr(ref, ym, b0 - i0, b1 - i0, abs(d1) + 1)
        r2 = float(r[L + d1]) if r is not None and sounding else 0.0
    idx = np.arange(a0, b1, dtype=np.float64)
    delay = d1 + (d2 - d1) * np.clip((idx - sa) / span, 0.0, 1.0)
    pos = idx - i0 + delay
    if d1 == d2:
        seg = y[np.clip(pos.astype(np.int64), 0, len(y) - 1)]
    else:
        from scipy.ndimage import map_coordinates
        seg = np.stack([map_coordinates(y[:, c], [pos], order=3, mode="nearest") for c in range(y.shape[1])], 1)
    seg = seg.astype(np.float32)
    orig = out[a0:b1]
    # the shifter blurs fast level changes: restore the original's loudness envelope (5 ms smoothing,
    # bounded so slight lag differences never pump noise floors), and never leak pre-ringing into pure silence.
    from scipy.ndimage import gaussian_filter1d, maximum_filter1d
    eo = gaussian_filter1d(orig.mean(1).astype(np.float64) ** 2, 0.005 * sr, mode="nearest")
    es = gaussian_filter1d(seg.mean(1).astype(np.float64) ** 2, 0.005 * sr, mode="nearest")
    floor_e = max(1e-9, (level * 0.04) ** 2)
    raw_shape = np.sqrt((eo + floor_e) / (es + floor_e))
    shape = np.clip(raw_shape, 0.5, 2.0)
    orig_env = maximum_filter1d(np.abs(orig).max(axis=1), size=max(1, int(0.005 * sr)))
    shape = np.where(orig_env < 1e-4, 0.0, shape)
    seg = seg * shape.astype(np.float32)[:, None]
    w = np.ones(b1 - a0)
    g = np.ones(b1 - a0)
    for lo, hi, rho, up in ((0, a1 - a0, r1, True), (b0 - a0, b1 - a0, r2, False)):
        if hi > lo:
            x = (np.arange(hi - lo) + 0.5) / (hi - lo)
            ww = 0.5 - 0.5 * np.cos(np.pi * (x if up else 1 - x))
            w[lo:hi] = ww                                # constant loudness for however alike the two are
            g[lo:hi] = 1 / np.sqrt(ww ** 2 + (1 - ww) ** 2 + 2 * float(np.clip(rho, -0.5, 1.0)) * ww * (1 - ww))
    w, g = w.astype(np.float32)[:, None], g.astype(np.float32)[:, None]
    out[a0:b1] = np.where(w > 0, (orig * (1 - w) + seg * w) * g, orig)
    return a0, b1, float(bias), missed


def render(in_path, out_path, curve, sr, n_samples, channels, keep=(), moved=None, pad_s=0.02):
    """Shift every correction on its own (a short stretch of audio around it through Rubber Band, so the
    shifter starts fresh each time and cannot drift) and join it into the take with join_in(): everything
    outside the corrections, notes left alone included, stays the original audio bit for bit.
    `moved` None: every phrase with a correction in it goes through the shifter whole (--whole-phrases).
    `keep` and `pad_s` are no longer needed (the curve itself is zero on notes that stay as sung).
    Returns ((corrections, largest pitch change from lining up in cents, joins not lined up), output)."""
    from concurrent.futures import ThreadPoolExecutor
    from hypnomix.core.tools import need_rubberband
    need_rubberband("tune")
    from hypnomix.core import dsp
    src = dsp.load(in_path, dtype=np.float32)[0]           # the checked loader: a broken file ends in one sentence
    peak = float(max(src.max(), -src.min())) or 1.0        # the same number as abs().max(), without a copy of the take
    scale = 0.9 / peak                      # Rubber Band writes fixed-point: keep float overs intact
    out = src.copy()
    N = len(src)
    f2s = HOP / SR_A * sr
    work = []                               # (context start, context end, correction start, end, whole phrase)
    if moved is None:
        for a, b in active_regions(src.mean(1), sr, pad=0.4):
            i0, i1 = int(a * sr), min(N, int(b * sr))
            if np.abs(curve[int(i0 / f2s):int(i1 / f2s) + 1]).max(initial=0.0) > 1e-4:
                work.append((i0, i1, i0, i1, True))
    else:
        for sa, sb in curve_spans(curve, sr):
            sa, sb = max(0, sa), min(N, sb)
            work.append((max(0, sa - int(0.5 * sr)), min(N, sb + int(0.35 * sr)), sa, sb, False))

    def one(job):
        i0, i1, sa, sb, whole = job
        step = max(1, int(0.0025 * sr))     # the pitch map in 2.5 ms steps: a glide, not a staircase
        t = np.arange(0, i1 - i0, step)
        c = np.interp((t + i0) / f2s, np.arange(len(curve)), curve)
        # Check if this span is a single isolated constant-plateau note (<= 55c) with quiet/low-energy boundaries:
        # offline two-pass R3 (-3 -F -p) has ~2x lower HF/vowel grain than realtime --pitchmap, while legato
        # sounding boundaries use --pitchmap --pitch-hq + join_in() so same-pitch crossfades never beat.
        const_st = None
        if not whole and (sb - sa) >= int(0.10 * sr):
            pad_in = min(int(0.09 * sr), (sb - sa) // 4)
            core_mask = (t + i0 >= sa + pad_in) & (t + i0 <= sb - pad_in)
            c_core = c[core_mask]
            if len(c_core) >= 4:
                med = float(np.median(c_core))
                if 0.05 <= abs(med) <= 0.55 and float(np.ptp(c_core)) < 0.025:
                    in_c = c[(t + i0 >= sa) & (t + i0 < sb)]
                    if len(in_c) and ((med > 0 and in_c.min() >= -0.01) or (med < 0 and in_c.max() <= 0.01)):
                        # Verify boundaries aren't high-energy legato sustains (where blending 0c + shifted would beat)
                        m_src = src[sa:sb].mean(axis=1)
                        body_rms = float(np.sqrt(np.mean(m_src ** 2) + 1e-20))
                        ew = min(int(0.025 * sr), (sb - sa) // 6)
                        l_rms = float(np.sqrt(np.mean(m_src[:ew] ** 2) + 1e-20))
                        r_rms = float(np.sqrt(np.mean(m_src[-ew:] ** 2) + 1e-20))
                        if l_rms < 0.45 * body_rms and r_rms < 0.45 * body_rms:
                            const_st = med
        x = src[i0:i1] * scale
        pre = min(int(0.25 * sr), len(x) - 1) if i0 == 0 else 0     # a take that starts or ends mid-note: give the
        post = min(int(0.25 * sr), len(x) - 1) if i1 == N else 0    # shifter a mirrored run-up, then drop it
        if const_st is not None:
            if pre or post:
                x = np.concatenate([x[pre:0:-1], x, x[-2:-post - 2:-1]])
            y = _rubberband_const(x, sr, const_st) / scale
            return y[pre:pre + i1 - i0], const_st
        if not whole:                       # between two corrections sharing a pass: never exactly zero (avoid sign-flip step)
            inside = (t + i0 >= sa) & (t + i0 < sb)
            nz = np.abs(c) >= EPS_ST
            if inside.any() and nz.any():
                # carry the sign of the nearest non-zero shift so c never hard-flips across 0
                signs = np.sign(np.interp(np.arange(len(c)), np.flatnonzero(nz), c[nz]))
                signs = np.where(signs == 0, 1.0, signs)
                c = np.where(inside & ~nz, EPS_ST * signs, c)
        if pre or post:
            x = np.concatenate([x[pre:0:-1], x, x[-2:-post - 2:-1]])
            t = np.concatenate([[0], t + pre]) if pre else t
            c = np.concatenate([[c[0]], c]) if pre else c
        y = _rubberband(x, sr, t, c) / scale
        return y[pre:pre + i1 - i0], None

    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(one, work))
    worst, missed = 0.0, 0
    for (i0, i1, sa, sb, whole), (y, const_st) in zip(work, results):
        move_c = float(np.abs(curve[int(sa / f2s):int(sb / f2s) + 1]).max(initial=0.0)) * 100
        if const_st is not None:
            # Phase-lock entry and exit joins for the offline constant-shift note, then blend via S-curve
            off_a = sa - i0
            seg_len = sb - sa
            f_xf = min(int(XFADE_S * sr), max(16, seg_len // 4))
            ref_m = out[i0:i1].mean(axis=1)
            w_m = y.mean(axis=1)
            lvl = float(np.sqrt(np.mean(ref_m[off_a:off_a + seg_len] ** 2) + 1e-20))
            lag_in, r_in, s_in = _join_lag(ref_m, w_m, off_a, min(len(w_m), off_a + max(f_xf, 32)),
                                           sr, 0, lvl, 0.012)
            lag_out, r_out, s_out = _join_lag(ref_m, w_m, max(0, off_a + seg_len - max(f_xf, 32)),
                                              min(len(w_m), off_a + seg_len), sr, 0, lvl, 0.012)
            if not s_in or r_in < 0.50:
                lag_in = 0
            if not s_out or r_out < 0.50:
                lag_out = 0
            # Cap phase-alignment stretch so it never shifts pitch by more than 4 cents
            max_diff = int(0.0023 * seg_len)
            if abs(lag_out - lag_in) > max_diff:
                lag_out = lag_in
            if lag_in != 0 or lag_out != 0:
                from scipy.ndimage import map_coordinates
                idx = np.linspace(off_a + lag_in, off_a + seg_len - 1 + lag_out, seg_len)
                idx = np.clip(idx, 0, len(y) - 1)
                w_part = np.stack([map_coordinates(y[:, ch], [idx], order=3, mode="nearest")
                                   for ch in range(y.shape[1])], axis=1).astype(np.float32)
            else:
                w_part = y[off_a:off_a + seg_len]
            # Smooth S-curve weight following the softened shift curve; never leak pre-echo into pure silence
            s_idx = (np.arange(sa, sb) / f2s)
            w_env = np.clip(np.interp(s_idx, np.arange(len(curve)), curve) / const_st, 0.0, 1.0).astype(np.float32)
            from scipy.ndimage import maximum_filter1d
            src_env = maximum_filter1d(np.abs(out[sa:sb]).max(axis=1), size=max(1, int(0.004 * sr)))
            w_env = np.where(src_env < 1e-4, 0.0, w_env).astype(np.float32)
            out[sa:sb] = out[sa:sb] * (1.0 - w_env[:, None]) + w_part * w_env[:, None]
        else:
            _, _, bias, miss = join_in(out, y, i0, sa, sb, sr, move_c, whole)
            worst, missed = max(worst, abs(bias)), missed + miss
    try:
        subtype = sf.info(str(in_path)).subtype
    except Exception:                       # an mp3 or m4a take: read through ffmpeg, so it has no WAV format to copy
        subtype = "PCM_24"
    if not sf.check_format(_container(out_path), subtype):   # a format the output file cannot hold (MPEG, Vorbis)
        subtype = "PCM_24"
    sf.write(str(out_path), out if channels > 1 else out[:, 0], sr, subtype=subtype)
    return (len(work), worst, missed), out


def _container(path):
    """soundfile's name for the kind of file `path` is, by its ending (WAV when it says nothing soundfile knows)."""
    ext = Path(path).suffix.lower().lstrip(".")
    return {"aif": "AIFF", "aiff": "AIFF", "flac": "FLAC", "ogg": "OGG", "w64": "W64", "caf": "CAF", "rf64": "RF64"}.get(ext, "WAV")


def envelope(x, sr, smooth_s=0.002):
    """Loudness shape over time: unchanged by pitch shifting, so safe to align on."""
    from scipy.ndimage import uniform_filter1d
    e = uniform_filter1d(np.abs(x), max(1, int(smooth_s * sr)))
    return e - uniform_filter1d(e, int(0.05 * sr))     # keep the syllable shapes, drop slow level


def lag_env(ref, y, sr, max_s=0.25):
    """Samples by which y is late against ref, from envelope cross-correlation."""
    from scipy.signal import correlate
    er, ey = envelope(ref, sr), envelope(y, sr)
    m = int(max_s * sr)
    ey = np.pad(ey, (m, m))
    if len(er) < 256 or np.abs(er).max() < 1e-6:
        return 0.0
    cc = correlate(ey, er, mode="valid", method="fft")
    return float(int(np.argmax(cc)) - m)


# ---------------------------------------------------------------- report
def verify(out_mono, sr, notes, midi=None, orig_mono=None):
    """The pitch of every note after correction. With the take's own pitch track and audio, only the sounding stretches
    that hold a changed sample are tracked again (everything else is the original audio bit for bit, so its pitch is too)."""
    if midi is not None and orig_mono is not None and len(orig_mono) == len(out_mono):
        diff = np.flatnonzero(out_mono != orig_mono)
        regs = []
        if len(diff):
            for a, b in active_regions(orig_mono, sr):
                i0, i1 = int(a * sr), int(b * sr)
                k = np.searchsorted(diff, i0)
                if k < len(diff) and diff[k] < i1:
                    regs.append((a, b))
        midi2 = _track_pitch(out_mono, sr, regions=regs, base=midi)
        if len(midi2) != len(midi):
            midi2 = track_pitch(out_mono, sr)
    else:
        midi2 = track_pitch(out_mono, sr)
    for nt in notes:
        c = note_centre(midi2[nt["k0"]:nt["k1"]])[0] - nt["target"]
        nt["after"] = float((c - 12 * round(c / 12)) * 100)          # a whole octave off is the tracker, not the singer
    return midi2


def summarise(notes, key="cents"):
    v = np.array([abs(n[key]) for n in notes if np.isfinite(n.get(key, np.nan))])
    if not len(v):
        return "no notes"
    return f"median {np.median(v):.0f} cents off, {100 * (v <= 15).mean():.0f}% within ±15 cents"


def write_report(path, notes, tuning_c, key, keysrc, a, lag=None):
    lines = [f"tuning: A4 = {440 * 2 ** (tuning_c / 1200):.1f} Hz ({tuning_c:+.0f} cents)",
             f"key: {NOTE_NAMES[key[0]]} {key[1]} ({keysrc})"
             + ("".join(f"\n  {lab}" for _, _, _, lab, _ in a._scales) if getattr(a, "_scales", None) else "")
             + (f"\n  OPEN QUESTIONS (the disputed notes are left as sung there until answered): {'; '.join(a._open)}"
                if getattr(a, "_open", None) else ""),
             f"amount {a.amount:g}, tolerance {a.tolerance:g} cents, max {a.max:g} cents ({getattr(a, 'confirmed_max', 0):g} when the "
             f"harmony confirms the target), drift {a.drift:g}, "
             f"short notes under {getattr(a, 'ornament', 0):g} s kept (full pull from {getattr(a, 'full_length', 0):g} s), "
             f"targets: {'harmony (chord tone > key > nearest)' if getattr(a, '_harmony', None) is not None and getattr(a, 'targets', '') == 'harmony' else 'nearest + chord check'}",
             f"before: {summarise(notes)}"]
    if any("after" in n for n in notes):
        lines.append(f"after:  {summarise(notes, 'after')}")
    if lag is not None:
        lines.append(f"timing: {lag}")
    if getattr(a, "_nat", None):
        lines.append(a._nat)
    lines.append("")
    lines.append(f"{'time':>8}  {'len':>5}  {'sung':>5} -> {'target':<6} {'cents':>6}  {'after':>6}  action")
    for n in notes:
        aft = f"{n['after']:+6.0f}" if np.isfinite(n.get("after", np.nan)) else "     -"
        why = "" if n["why"] == "nearest" else f" ({n['why']})"
        act = {"ok": "ok", "fix": f"moved {n['shift'] * 100:+.0f}",
               "flag": "FLAG: between two notes, left alone",
               "unsure": "UNSURE: too short or unsteady to measure, left alone",
               "hold": "HOLD: disputed note, key unsure here, left as sung",
               "ask": "ASK: target clashes with the chord, left as sung",
               "unclear": "UNCLEAR: no chord or key read clearly here, left as sung",
               "short": "SHORT: passing note or ornament, left as sung"}[n["action"]]
        if n["action"] == "fix" and n.get("weight", n.get("sure", 1.0)) < 0.999 and n["why"] != "your answer":
            act += f" (short or less steady: {n.get('weight', n.get('sure', 1.0)):.0%} of the move)"
        if n.get("out_of_key") and n["action"] != "hold":
            act += " [out of key]"
        if n.get("chord"):
            act += f" [chord {CH.name(n['chord'])}]"
        if n.get("colour"):
            act += " [not a chord tone: passing note?]"
        if n.get("suggest") is not None:
            act += f" -> chord suggests {NOTE_NAMES[int(round(n['suggest'])) % 12]}: --note-answer {_mmss(n['t0'])}=" \
                   f"{NOTE_NAMES[int(round(n['suggest'])) % 12]}"
        lines.append(f"{_mmss(n['t0']):>8}  {n['t1'] - n['t0']:5.2f}  {note_name(n['centre']):>5} -> "
                     f"{note_name(n['target']):<6} {n['cents']:+6.0f}  {aft}  {act}{why}")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lines[:6]


def write_json(path, a, notes, tuning_c, key, keysrc):
    import json
    cents = np.array([abs(n["cents"]) for n in notes])
    med = float(np.median(cents)) if len(cents) else 0.0
    within = float((cents <= 15).mean() * 100) if len(cents) else 100.0
    nfix = sum(n["action"] == "fix" for n in notes)
    flags = [n for n in notes if n["action"] == "flag"]
    asks = [n for n in notes if n["action"] == "ask"]
    sev = "high" if med >= 25 else "medium" if med >= 15 else "low"
    summary = dict(
        id="tune-" + Path(a.input).stem, tool="tune", kind="pitch", severity=sev, track=Path(a.input).stem,
        where="whole take", problem=f"median {med:.0f} cents off, {within:.0f}% of notes within ±15 cents",
        fix=f"tune {nfix} notes ({a.amount:.0%} of the way), {len(flags)} ambiguous notes flagged for your ear"
            + (f", {sum(n['action'] == 'hold' for n in notes)} left as sung where the key is unsure (answer the key "
               "question to tune them)" if any(n["action"] == "hold" for n in notes) else "")
            + (f", {len(asks)} notes ASKED: the nearest note clashes with the chord underneath (your call)" if asks else "")
            + (f", {sum(n['action'] == 'unclear' for n in notes)} left as sung where the harmony is unclear"
               if any(n["action"] == "unclear" for n in notes) else ""),
        applies="audio", input=str(a.input))
    Path(path).write_text(json.dumps({
        "tool": "tune", "input": str(a.input), "tuning_cents": round(tuning_c, 1),
        "key": f"{NOTE_NAMES[key[0]]} {key[1]}", "key_source": keysrc, "findings": [summary],
        "scales": [lab for _, _, _, lab, _ in (getattr(a, "_scales", None) or [])], "open_questions": getattr(a, "_open", []),
        "flagged": [dict(time=_mmss(n["t0"]), sung=note_name(n["centre"]), cents=round(n["cents"]),
                         chord=CH.name(n.get("chord")), suggest=NOTE_NAMES[int(round(n["suggest"])) % 12] if n.get("suggest") is not None else None)
                    for n in flags],
        "asked": [dict(time=_mmss(n["t0"]), sung=note_name(n["centre"]), cents=round(n["cents"]),
                       nearest=note_name(n["target"]), chord=CH.name(n["chord"]),
                       suggest=NOTE_NAMES[int(round(n["suggest"])) % 12]) for n in asks],
        "chord_check": getattr(a, "_chord_src", "off"),
    }, indent=1), encoding="utf-8")


def _mmss(t):
    return f"{int(t // 60)}:{t % 60:05.2f}"


def plot(path, midi, midi2, notes, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    voiced = [n for n in notes]
    if not voiced:
        return
    # show the stretch with the most corrected notes, up to 30 s
    fixes = [n for n in notes if n["action"] == "fix"] or notes
    t_mid = np.median([n["t0"] for n in fixes])
    t0, t1 = max(0, t_mid - 15), t_mid + 15
    t = np.arange(len(midi)) * HOP / SR_A
    sel = (t >= t0) & (t <= t1)
    fig, ax = plt.subplots(figsize=(14, 5))
    ax.plot(t[sel], midi[sel], color="#b0b0b0", lw=1.2, label="sung")
    if midi2 is not None:
        t2 = np.arange(len(midi2)) * HOP / SR_A
        s2 = (t2 >= t0) & (t2 <= t1)
        ax.plot(t2[s2], midi2[s2], color="#d0602a", lw=1.2, label="corrected")
    for n in notes:
        if n["t1"] < t0 or n["t0"] > t1:
            continue
        ax.hlines(n["target"], n["t0"], n["t1"], color="#2a6fd0", lw=2, alpha=0.6)
        if n["action"] == "flag":
            ax.text(n["t0"], n["centre"] + 0.4, "flag", color="red", fontsize=8)
    lo = np.nanmin(midi[sel]) if np.isfinite(midi[sel]).any() else 50
    hi = np.nanmax(midi[sel]) if np.isfinite(midi[sel]).any() else 80
    ticks = range(int(lo) - 1, int(hi) + 2)
    ax.set_yticks(list(ticks))
    ax.set_yticklabels([note_name(m) for m in ticks], fontsize=7)
    ax.grid(axis="y", alpha=0.25)
    ax.set_xlabel("seconds")
    ax.set_title(f"{title}: blue = target note, grey = sung, orange = corrected")
    ax.legend(loc="upper right")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(prog="hypnomix tune", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("output", nargs="?")
    ap.add_argument("--report-only", action="store_true", help="measure and report; write no audio")
    ap.add_argument("--key", help='song key, e.g. "A minor" (default: estimated from the notes)')
    ap.add_argument("--scales", metavar="KEY.json", help="per-section scales from `hypnomix key --sections --json` "
                    "(songs that change key or borrow chords); --key is then only the fallback")
    ap.add_argument("--answer", action="append", default=[], metavar="NOTE|BARS=NOTE|both",
                    help="the person's answer to a key QUESTION, e.g. F#, \"17-24=F\" or both (repeatable)")
    ap.add_argument("--guide", help="lead vocal file: settles ambiguous harmony notes toward a consonant interval")
    ap.add_argument("--amount", type=float, default=0.35,
                    help="how far to pull each note, 0-1 (default 0.35: extremely gentle, a nudge not a fix)")
    ap.add_argument("--tolerance", type=float, default=20.0, help="leave notes within this many cents (20)")
    ap.add_argument("--whole-phrases", action="store_true",
                    help="send whole phrases through the shifter (old behaviour); default replaces only moved notes")
    ap.add_argument("--max", type=float, default=25.0, help="never move a note more than this many cents (25: no note becomes another)")
    ap.add_argument("--drift", type=float, default=0.0, help="also flatten slow drift inside notes, 0-1 (0)")
    ap.add_argument("--ornament", type=float, default=ORNAMENT_S, metavar="SECONDS",
                    help=f"notes shorter than this keep their pitch: passing notes, ornaments, runs ({ORNAMENT_S:g}; 0 = move them too)")
    ap.add_argument("--full-length", type=float, default=FULL_LENGTH_S, metavar="SECONDS",
                    help=f"notes this long get the whole pull, shorter ones from half of it up ({FULL_LENGTH_S:g}; 0 = every note the "
                         "whole pull, as before 2026-12-11)")
    ap.add_argument("--confirmed-max", type=float, default=CONFIRMED_MAX_C, metavar="CENTS",
                    help=f"with the harmony timeline: a note up to this far off is still pulled (by --amount) when a clearly read "
                         f"chord or key confirms its target ({CONFIRMED_MAX_C:g}; 0 = such notes are flagged past --max, as before "
                         "2026-12-11)")
    ap.add_argument("--targets", choices=("harmony", "pleasant", "nearest"), default="harmony",
                    help="harmony (default when --chords gives an instrumental or a harmony .npz): chord tone, then the key of the "
                         "section, then the nearest, asking on a clash and leaving notes where the harmony is unclear; pleasant: "
                         "chord-context harmonic gravity that gently nudges toward the most pleasant chord/scale tone instead of "
                         "snapping to the closest semitone; nearest: the nearest semitone with the plain chord check")
    ap.add_argument("--bpm", type=float, help="the song's tempo, for the half-bar harmony grid of --chords INSTRUMENTAL.wav "
                    "(none: a grid of half a second)")
    ap.add_argument("--tuning", type=float, help="song tuning in cents from A=440 (default: measured)")
    ap.add_argument("--ref", help="the song's mix or instrumental: measure tuning and key from it (recommended)")
    ap.add_argument("--json", metavar="OUT.json", help="also write a summary + the notes as JSON")
    ap.add_argument("--chords", metavar="INSTRUMENTAL.wav", help="the song without vocals, sample-aligned with the input "
                    "(or a .npz from `fix`): every correction is checked against the chord under the note (default: the --ref mix)")
    ap.add_argument("--no-chord-check", action="store_true", help="skip the chord check (not recommended)")
    ap.add_argument("--note-answer", action="append", default=[], metavar="TIME=NOTE",
                    help='your call on an ASK or FLAG note, e.g. "0:15.32=C" (repeatable)')
    a = ap.parse_args()
    if not a.report_only and not a.output:
        sys.exit("give an OUT.wav, or --report-only")
    if a.output and Path(a.output).resolve() == Path(a.input).resolve():
        sys.exit("refusing to overwrite the input; give a new file name")
    if not 0 < a.amount <= 1:
        sys.exit("--amount must be between 0 and 1")
    if not a.report_only:
        from hypnomix.core.tools import need_rubberband
        need_rubberband("tune")                 # before the slow part: one plain sentence, not a traceback
    from hypnomix.core import dsp
    y2, sr = dsp.load(a.input, dtype=np.float32)        # single precision from the start: no double-size copy
    y = y2.mean(1)
    print(f"{Path(a.input).name}: {len(y) / sr:.1f} s, tracking pitch…")
    midi = track_pitch(y, sr)
    notes = segment_notes(midi)
    if not notes:
        sys.exit("no sung notes found (is this a monophonic vocal?)")
    ref_tuning = ref_key = None
    if a.ref:
        print("measuring tuning and key from the reference…")
        ref_tuning, ref_key, ref_fit = from_reference(a.ref)
    if a.tuning is not None:
        tuning_c = a.tuning
    elif ref_tuning is not None:
        tuning_c = ref_tuning
    else:
        tuning_c = estimate_tuning(notes)
        print("note: tuning measured from the singer; --ref MIX.wav is more reliable")
    a._scales, a._open = None, []
    if a.scales:
        a._scales, a._open = load_scales(a.scales, a.answer)
        import json as _j
        kj = _j.loads(Path(a.scales).read_text(encoding="utf-8", errors="replace"))
    if a.key:
        key, keysrc = parse_key(a.key), "given"
    elif a.scales and kj.get("key"):
        key, keysrc = parse_key(kj["key"]), "whole-song key from the section map (used outside mapped sections)"
    elif ref_key is not None:
        key, keysrc = ref_key, f"from the reference, fit {ref_fit:.2f}; confirm with --key"
    else:
        r, m, conf = estimate_key(notes, tuning_c)
        key, keysrc = (r, m), f"estimated from the vocal, fit {conf:.2f}; confirm with --key"
    guide = None
    if a.guide:
        g, gsr = dsp.load(a.guide, dtype=np.float32)
        if gsr != sr:
            sys.exit("the guide must have the same sample rate as the input")
        print("tracking the guide…")
        guide = track_pitch(g.mean(1), gsr)
    a._note_answers = parse_note_answers(a.note_answer)
    a._chords, a._chord_src = None, "off"
    if not a.no_chord_check:
        if a.chords:
            a._chords, a._chord_src = CH.load(a.chords), f"instrumental {Path(a.chords).name}"
        elif a.ref:
            a._chords, a._chord_src = CH.chroma(a.ref), "the --ref mix (vocals included; --chords INSTRUMENTAL.wav is surer)"
        elif a.output:
            sys.exit("refusing to correct notes without checking the chord under them: pass --chords INSTRUMENTAL.wav "
                     "(the song without vocals) or --ref MIX.wav, or --no-chord-check")
        else:
            print("note: no --chords or --ref, so the chord under each note is not checked")
    a._harmony = None
    if a.chords and a.targets == "harmony":
        a._harmony = HM.load(a.chords)
        if a._harmony is None and not str(a.chords).endswith(".npz"):
            print("reading the harmony (chord and key for every half bar)…")
            a._harmony = HM.frames(HM.read(a.chords, bpm=a.bpm))
        if a._harmony is not None:
            a._chord_src += ", harmony timeline (chord tone > key > nearest)"
    if a._chords is not None:
        print(f"chord check: {a._chord_src}")
    choose_targets(notes, tuning_c, key, guide, a)

    if a.output:
        out_path = Path(a.output)
        report_path = Path(str(out_path.with_suffix("")) + ".notes.txt")
    elif a.json:  # report-only with --json: the note report goes next to the JSON
        out_path = Path(a.json).with_suffix("")
        report_path = Path(str(out_path) + ".notes.txt")
    else:  # report-only: never write next to the source take
        from hypnomix.core.paths import out as out_dir          # hypnomix-out/tune, or where HYPNOMIX_OUT says
        out_path = out_dir("tune") / Path(a.input).stem
        k = 2                                                   # a second run never replaces the first one's report
        while Path(str(out_path) + ".notes.txt").exists():
            out_path = out_dir("tune") / f"{Path(a.input).stem} {k}"
            k += 1
        report_path = Path(str(out_path) + ".notes.txt")
    if a.json:
        write_json(a.json, a, notes, tuning_c, key, keysrc)
    if a.report_only:
        head = write_report(report_path, notes, tuning_c, key, keysrc, a)
        print("\n".join(head))
        nfix = sum(n["action"] == "fix" for n in notes)
        nflag = sum(n["action"] == "flag" for n in notes)
        nhold = sum(n["action"] == "hold" for n in notes)
        nask = sum(n["action"] == "ask" for n in notes)
        print(f"{len(notes)} notes: {nfix} would move, {nflag} flagged" + (f", {nhold} held (disputed note, key unsure)" if nhold else "")
              + (f", {nask} ASKED (nearest note clashes with the chord)" if nask else "")
              + f". Report: {report_path}")
        return

    curve = shift_curve(midi, notes, a)
    print("shifting with Rubber Band…")
    moved = [(nt["t0"], nt["t1"]) for nt in notes if nt["action"] == "fix" and abs(nt["shift"]) > 1e-4]
    lags, out = render(a.input, out_path, curve, sr, len(y), y2.shape[1],
                       moved=None if a.whole_phrases else moved)
    untouched = float(np.mean(np.all(out == y2, axis=1))) if out.shape == y2.shape else float("nan")
    lag = f"{lags[0]} stretch{'es' if lags[0] != 1 else ''} shifted, each joined to the take where its waveform lines up with the original" \
          + (f" (lining up changed a correction's pitch by at most {lags[1]:.1f} cents)" if lags[1] >= 0.05 else "") \
          + (f"; {lags[2]} joins could not be lined up and are plain crossfades" if lags[2] else "")
    print("checking the result…")
    midi2 = verify(out.mean(1), sr, notes, midi, y)
    try:                                       # did it stay natural: vibrato, jitter, slides, voice colour, joins
        from hypnomix.ears import naturalness as NAT
        a._nat = NAT.line(NAT.compare(y, out.mean(1), sr, notes, midi, midi2))
    except Exception as e:                     # a measurement, never a reason to fail the correction
        a._nat = f"naturalness: not measured ({type(e).__name__})"
    head = write_report(report_path, notes, tuning_c, key, keysrc, a, lag)
    plot(str(out_path.with_suffix(".png")), midi, midi2, notes, out_path.stem)
    print("\n".join(head))
    if getattr(a, "_nat", None):
        print(a._nat)
    nfix = sum(n["action"] == "fix" for n in notes)
    nflag = sum(n["action"] == "flag" for n in notes)
    nhold = sum(n["action"] == "hold" for n in notes)
    nask = sum(n["action"] == "ask" for n in notes)
    nuns = sum(n["action"] == "unsure" for n in notes)
    nunc = sum(n["action"] == "unclear" for n in notes)
    nshort = sum(n["action"] == "short" for n in notes)
    print(f"{len(notes)} notes: {nfix} moved, {nflag} flagged (left alone)"
          + (f", {nhold} held as sung (disputed note where the key is unsure)" if nhold else "")
          + (f", {nask} ASKED and left as sung (the nearest note clashes with the chord; answer with --note-answer)" if nask else "")
          + (f", {nuns} too short or unsteady to measure (left alone)" if nuns else "")
          + (f", {nshort} short passing notes or ornaments kept as sung" if nshort else "")
          + (f", {nunc} left as sung where the harmony is unclear" if nunc else "") + ".")
    print(f"{untouched:.0%} of the take is the original audio, bit for bit"
          + (" (--whole-phrases: every phrase with a moved note went through the shifter)" if a.whole_phrases
             else " (only moved notes are replaced)"))
    print(f"wrote {out_path}, {report_path.name}, {out_path.with_suffix('.png').name}")


if __name__ == "__main__":
    main()
