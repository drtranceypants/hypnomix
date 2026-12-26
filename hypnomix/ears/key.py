#!/usr/bin/env python3
"""Find a song's key (tonic + major/minor) with a confidence, from up to three independent kinds of evidence:

  midi   notes of every MIDI clip in the Live set (exact; weighted by duration, bass notes count extra)
  audio  pitch-class profile of the harmonic part of the mix (HPSS + CQT chroma), whole song
  tonic  where the music rests: the lowest-sounding note per bar (bass line) and the final chord/bar

Each kind is scored against two published key profiles (Krumhansl-Kessler and Albrecht-Shanahan) for all
24 keys; scores are combined. Relative keys (G major / E minor) share every note, so the tonic evidence
decides between them. Confidence = how clearly the winner beats the runner-up; below --sure it says
UNSURE and lists the top candidates so an agent asks the person instead of guessing.

Usage: hypnomix key [--set SET.als] [--audio MIX.wav] [--sections [--bars 8]] [--json OUT.json]

Tested: 24/24 synthetic keys correct (relative major/minor pairs included); a synthetic G -> A key change is
mapped to the right bars. Real songs that move between closely related scales come out UNSURE with the one
disputed note named (e.g. "F or F#?"): that is the question to ask the person before tuning.
"""
import argparse, gzip, json, platform, sys, threading
from hypnomix.core.gz import read_gz
from hypnomix.core import args as A
import xml.etree.ElementTree as ET
import numpy as np

NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
KK_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KK_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
AS_MAJ = np.array([0.238, 0.006, 0.111, 0.006, 0.137, 0.094, 0.016, 0.214, 0.009, 0.080, 0.008, 0.081])
AS_MIN = np.array([0.220, 0.006, 0.104, 0.123, 0.019, 0.103, 0.012, 0.214, 0.062, 0.022, 0.061, 0.052])


def key_scores(pc):
    """Correlation of a 12-bin pitch-class vector with every key (24), averaged over two profile sets."""
    pc = np.asarray(pc, float)
    if not np.all(np.isfinite(pc)) or pc.sum() <= 0 or np.ptp(pc) <= 1e-12 * pc.sum(): return np.zeros(24)
    out = np.zeros(24)
    for maj, mnr in ((KK_MAJ, KK_MIN), (AS_MAJ, AS_MIN)):
        for t in range(12):
            out[t] += np.corrcoef(pc, np.roll(maj, t))[0, 1]
            out[12 + t] += np.corrcoef(pc, np.roll(mnr, t))[0, 1]
    return out / 2


def kname(i): return f"{NAMES[i % 12]} {'major' if i < 12 else 'minor'}"


def midi_evidence(als):
    """Pitch-class histogram (duration-weighted) and bass histogram from arrangement MIDI clips."""
    r = ET.fromstring(read_gz(als))
    v = lambda n, p: (n.find(p).get("Value") if n.find(p) is not None else None)
    pc, bass, n = np.zeros(12), np.zeros(12), 0
    for t in r.find(".//Tracks"):
        if t.tag != "MidiTrack": continue
        if v(t, "./DeviceChain/Mixer/Speaker/Manual") == "false": continue        # muted track
        devs = " ".join(d.tag for d in t.iter() if d.tag in ("DrumGroupDevice",))
        if devs: continue                                                         # drum racks: pitches are not notes
        for clip in t.findall(".//ArrangerAutomation/Events/MidiClip"):
            if v(clip, "./Disabled") == "true": continue
            for kt in clip.findall(".//KeyTracks/KeyTrack"):
                key = int(v(kt, "./MidiKey"))
                for ev in kt.findall("./Notes/MidiNoteEvent"):
                    if ev.get("IsEnabled") == "false": continue
                    d = float(ev.get("Duration")) * float(ev.get("Velocity", 100)) / 100
                    pc[key % 12] += d; n += 1
                    if key < 52: bass[key % 12] += d                               # below E3
    return pc, bass, n


def _load_mono(path, sr):
    """Mono float audio at `sr`; a file that cannot be read stops with the shared plain message (no traceback)."""
    import math
    from scipy.signal import resample_poly
    from hypnomix.core import dsp
    # the checks first, then mono, THEN the rate change: resampling the mono sum (the same filter as dsp.load's) is half
    # the work and memory of resampling every channel and mixing afterwards. The file is read as float32 (no float64
    # copy of every channel: 460 MB for ten minutes of stereo) and summed in float64, so 16/24-bit and float32 audio
    # gives the same mono samples as before
    y, file_sr = dsp.load(path, dtype=np.float32)
    m = y.mean(axis=1, dtype=np.float64)
    del y
    if sr and int(sr) != int(file_sr):
        g = math.gcd(int(sr), int(file_sr))
        m = resample_poly(m, int(sr) // g, int(file_sr) // g)
    return m.astype(np.float32)


def _scipy_reads_outside(n, w=31):
    """True when scipy.ndimage's median_filter(mode="reflect") reads memory outside the array along an axis n long with
    a window of w (scipy 1.17 and 1.18, NI_InitFilterOffsets): left of the array it folds a position cc that is a whole
    number of periods (2n) away, 2 periods or more, to 0 and then mirrors that 0 to -1, the element just BEFORE the
    array. That happens when 2 <= n and 4n <= w // 2: an axis 2 or 3 long for w = 31, which is a clip of 2 or 3 STFT
    frames (512 to 1535 samples at hop 512). The value read is whatever lies in memory there (the row before, or freed
    memory that can hold NaN), so scipy and librosa's hpss give different answers on different runs for those
    shapes. A CI Mac failed test_percussive_whole_is_librosas on a 0.05 s (3-frame) clip that way."""
    return 2 <= n and 4 * n <= w // 2


def _reads_outside(S, kernel_size):
    """True when scipy's median filter in librosa's HPSS of S would read outside the array (_scipy_reads_outside) along
    either axis: S 2-D, an odd whole-number kernel, and an axis 2 or 3 long for a kernel of 31."""
    if isinstance(kernel_size, bool) or not isinstance(kernel_size, (int, np.integer)) or kernel_size % 2 != 1:
        return False
    shape = np.shape(S)
    return len(shape) == 2 and any(_scipy_reads_outside(int(n), int(kernel_size)) for n in shape)


def _median31(S, axis, w=31):
    """scipy.ndimage.median_filter(S, size=w along `axis`, mode="reflect") for a 2-D float array, to the last bit, in
    worker threads: the middle of each window of w by partial sort (numpy lets go of the GIL while it sorts), the edges
    mirrored as scipy's "reflect" does. The median filters are most of the time HPSS takes.

    Anything it is not proven on goes to scipy itself: not 2-D, empty, an even window, a type other than float32/float64,
    or a NaN (a partial sort and scipy order NaN differently). Where scipy reads outside the array (_scipy_reads_outside:
    an axis 2 or 3 long) scipy has no one answer to match; this gives the plain definition there, every time, the
    median of the edge mirrored as "reflect" says (c b a | a b c | c b a ...)."""
    import os
    from concurrent.futures import ThreadPoolExecutor
    from numpy.lib.stride_tricks import sliding_window_view
    S = np.asarray(S)
    if (S.ndim != 2 or S.size == 0 or isinstance(w, bool) or not isinstance(w, (int, np.integer)) or w < 1
            or w % 2 != 1 or S.dtype not in (np.dtype(np.float32), np.dtype(np.float64)) or np.isnan(S).any()):
        from scipy.ndimage import median_filter
        size = [1] * S.ndim
        size[axis] = w
        return median_filter(S, size=size, mode="reflect")
    r = w // 2
    out = np.empty_like(S)
    if axis == 1:
        P = np.pad(S, ((0, 0), (r, r)), mode="symmetric")
        step = max(1, int(8e6 // max(1, S.shape[1] * w * S.itemsize)))      # about 8 MB of windows per job
        jobs = [(a, min(S.shape[0], a + step)) for a in range(0, S.shape[0], step)]

        def run(j):
            a, b = j
            out[a:b] = np.partition(sliding_window_view(P[a:b], w, axis=1), r, axis=-1)[..., r]
    else:
        P = np.pad(S, ((r, r), (0, 0)), mode="symmetric")
        step = max(1, int(8e6 // max(1, S.shape[0] * w * S.itemsize)))
        jobs = [(a, min(S.shape[1], a + step)) for a in range(0, S.shape[1], step)]

        def run(j):
            a, b = j
            out[:, a:b] = np.partition(sliding_window_view(P[:, a:b], w, axis=0), r, axis=-1)[..., r]
    with ThreadPoolExecutor(max_workers=max(1, min(8, os.cpu_count() or 1))) as ex:
        list(ex.map(run, jobs))
    return out


# The threaded HPSS is proven bit-identical to librosa's only on Apple-silicon Macs (CI checks it there). On a Windows
# runner the median filters matched but the split differed in the last bits, so everywhere else hpss() is librosa's own.
FAST_HPSS = False   # 2.1.2: off. A CI Mac once gave a different answer on a 0.05 s clip. 2.1.3 found why: scipy's
                    # median filter reads outside the array on 2- and 3-frame axes (_scipy_reads_outside), so librosa
                    # itself is not one answer there; _median31 had no race (tests/test_exact_hpss.py). hpss() gives
                    # the defined answer on those shapes even with this off (the scan's namer and the chord reader
                    # use it; tests/test_hpss_short_clips.py). Was: darwin and arm64.
# ...and only for a librosa whose hpss and softmask we follow step by step (sha1 of their source, as fastpyin checks).
# 0.10.2 and 0.11 share one hpss; 1.0 makes the percussive mask 1 - the harmonic one when both margins are 1.
_HPSS_STYLES = {"bf7785df0cd8693c14e640b565affb8b8a4e24d1": "0.10", "215b63326eb9aecbfaa7caffe1ecd0d3c31f7e14": "1.0"}
_SOFTMASKS = {"a7f7dbe455a8468e8d5fc9e4aa1904b9d3908c28"}
_hpss_style_cache = []
_hpss_style_lock = threading.Lock()


def _hpss_style(librosa):
    """'0.10' or '1.0' when the installed librosa's HPSS is one we follow exactly, otherwise None (use librosa's).
    Worked out once, under a lock, so threads that ask at the same moment all get the same one answer."""
    with _hpss_style_lock:
        if not _hpss_style_cache:
            from hypnomix.core.fastpyin import fingerprint
            style = _HPSS_STYLES.get(fingerprint(librosa.decompose.hpss))
            _hpss_style_cache.append(style if fingerprint(librosa.util.softmask) in _SOFTMASKS else None)
        return _hpss_style_cache[0]


def hpss(S, margin=1.0, kernel_size=31):
    """librosa.decompose.hpss(S, margin=margin, kernel_size=kernel_size) for a 2-D spectrogram (magnitude or complex),
    to the last bit: the same steps and the same librosa soft masks, with only the two median filters (most of the
    time HPSS takes: about 2.5 s of a 5 s track measurement) done by _median31, an exact partial sort in worker
    threads. Anything unusual (not 2-D, an even kernel, a NaN or infinity) goes to librosa itself. On a spectrogram 2 or
    3 frames long librosa's own answer depends on memory outside the array (_scipy_reads_outside); this one gives the
    defined answer there, the same every run."""
    import librosa
    S0 = S
    style = _hpss_style(librosa) if FAST_HPSS else None
    if style is None and _reads_outside(S0, kernel_size):
        # 2.1.3: a spectrogram 2 or 3 frames long (a clip of 23 to 70 ms) made librosa read memory outside the array,
        # a different answer (or NaN) each run, so a scan could call the same short track drums one run and keys the
        # next. Here it gets the defined answer, the same every run (for a librosa whose steps we follow); every other
        # shape is still librosa's own.
        style = _hpss_style(librosa)
    if style is None or isinstance(kernel_size, bool) or not isinstance(kernel_size, (int, np.integer)):
        return librosa.decompose.hpss(S0, margin=margin, kernel_size=kernel_size)   # a (harmonic, percussive) pair too
    if np.iscomplexobj(S):
        S, phase = librosa.magphase(S)
    else:
        S, phase = np.asarray(S), 1
    mh, mp = (margin if isinstance(margin, (tuple, list)) else (margin, margin))
    if S.ndim != 2 or kernel_size % 2 != 1 or S.size == 0 or not np.isfinite(S).all():
        return librosa.decompose.hpss(S0, margin=margin, kernel_size=kernel_size)
    if mh < 1 or mp < 1:
        return librosa.decompose.hpss(S0, margin=margin, kernel_size=kernel_size)    # librosa says why
    harm, perc = _median31(S, 1, kernel_size), _median31(S, 0, kernel_size)
    split = mh == 1 and mp == 1
    mask_h = librosa.util.softmask(harm, perc * mh, power=2.0, split_zeros=split)
    if style == "1.0" and split:
        mask_p = 1.0 - mask_h
    else:
        mask_p = librosa.util.softmask(perc, harm * mp, power=2.0, split_zeros=split)
    return (S * mask_h) * phase, (S * mask_p) * phase


def percussive_whole(y, margin=1.0, n_fft=2048):
    """librosa.effects.percussive(y, margin=margin) for a 1-D signal, to the last bit: librosa's own STFT and ISTFT
    over the whole signal, and HPSS through hpss() above (threaded exact median filters)."""
    import librosa
    y = np.asarray(y)
    if y.ndim != 1:
        return librosa.effects.percussive(y, margin=margin)
    D = librosa.stft(y, n_fft=n_fft, hop_length=None, win_length=None, center=True, pad_mode="constant")
    P = hpss(D, margin=margin)[1]
    del D
    return librosa.istft(P, dtype=y.dtype, n_fft=n_fft, hop_length=None, win_length=None, center=True,
                         length=y.shape[-1])


def _harmonic_block(y, margin, n_fft):
    import librosa
    D = librosa.stft(y, n_fft=n_fft, hop_length=None, win_length=None, center=True, pad_mode="constant")
    S, phase = librosa.magphase(D)
    del D
    harm, perc = _median31(S, 1), _median31(S, 0)
    mask = librosa.util.softmask(harm, perc * margin, power=2.0, split_zeros=False)
    del harm, perc
    H = (S * mask) * phase
    del S, mask, phase
    return librosa.istft(H, dtype=y.dtype, n_fft=n_fft, hop_length=None, win_length=None, center=True,
                         length=y.shape[-1])


def harmonic_whole(y, margin=3, n_fft=2048):
    """librosa.effects.harmonic(y, margin=margin), to the last bit on any machine: the same librosa STFT and ISTFT
    calls over the whole signal (so the FFTs are batched just as librosa batches them), and only the two median
    filters, most of the time HPSS takes, run in worker threads (_median31, an exact partial sort). It holds as much
    memory as librosa's own; harmonic() below holds a fifth of that on long songs, but its block-by-block FFTs can
    differ from librosa's in the last bit on some machines."""
    return _harmonic_block(y, margin, n_fft)


_BLOCK_MARGIN_FRAMES = 64                                      # frames of the song either side of a block (tests/test_perf_analysis.py shortens it to prove that it matters)


def harmonic(y, margin=3, n_fft=2048, block_s=60.0, sr=22050):
    """librosa.effects.harmonic(y, margin=margin), the same samples (to the last bit with the libraries it was written against, within rounding with others), in two ways that cost less:
    the median filters (most of the time HPSS takes) run in worker threads (_median31), and a long song is done a
    minute at a time. Everything in HPSS looks only a few frames around the one it is working on, so a block with a
    second of the song either side gives the same samples in its own part; one pass over a nine-minute song held
    2 GB, one block at a time holds about a fifth of that."""
    hop = n_fft // 4
    L = max(hop, int(block_s * sr) // hop * hop)               # a block starts on a frame of the whole song
    ctx = _BLOCK_MARGIN_FRAMES * hop                           # 64 frames either side: the median reaches 15, the overlap 3
    n = y.shape[-1]
    if n <= L + 2 * ctx:
        return _harmonic_block(y, margin, n_fft)
    out = np.empty_like(y)
    for a in range(0, n, L):
        b = min(n, a + L)
        lo, hi = max(0, a - ctx), min(n, b + ctx)
        out[a:b] = _harmonic_block(y[lo:hi], margin, n_fft)[a - lo:b - lo]
    return out


def audio_evidence(path, sr=22050):
    import librosa
    y = _load_mono(path, sr)
    h = harmonic(y, margin=3)
    C = np.abs(librosa.cqt(h, sr=sr, hop_length=2048, fmin=librosa.note_to_hz("C1"), n_bins=84, bins_per_octave=12))
    rows = C.sum(axis=1).astype(np.float64).reshape(7, 12)                       # 7 octaves x 12 pitch classes
    pc = rows.sum(axis=0); bass = rows[:2].sum(axis=0)                             # bass: C1..B2
    # final chord: last 8 s that still has sound
    e = C.sum(0); live = np.flatnonzero(e > e.max() * 0.05)
    end = live[-1] if len(live) else C.shape[1] - 1
    w = int(8 * sr / 2048); fin = C[:, max(0, end - w):end + 1].sum(1).astype(np.float64)
    final = fin.reshape(7, 12).sum(axis=0)
    return pc, bass, final


def tonic_vote(bass, final=None):
    """Score per tonic pitch class from the bass line (and final chord): the note music rests on."""
    s = np.zeros(12)
    if bass is not None and bass.sum() > 0: s += bass / bass.sum()
    if final is not None and final.sum() > 0:
        f = final / final.sum(); s += 0.7 * f + 0.3 * np.roll(f, -7) * 0       # root of the final chord
    return s


def main():
    ap = argparse.ArgumentParser(prog="hypnomix key", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument("--set"); ap.add_argument("--audio"); ap.add_argument("--json")
    ap.add_argument("--sure", type=float, default=0.12, help="min winner margin (0-1 scale) to call it sure")
    ap.add_argument("--sections", action="store_true", help="also map the scale section by section (key changes, borrowed chords)")
    ap.add_argument("--bars", type=A.whole(1), default=8); ap.add_argument("--bpm", type=A.number(20, 400))
    ap.add_argument("--bar-times", metavar="BARS.json", help="with --bpm: where each bar starts, in seconds (a JSON list), for a song whose tempo changes")
    a = ap.parse_args()
    if not a.set and not a.audio: sys.exit("give --set and/or --audio")
    if a.sections and not a.set and not a.bpm:
        sys.exit("--sections needs the song's tempo for the bar grid: give --set SET.als (the tempo is read from "
                 "the set) or --bpm N")
    total, parts, tonic = np.zeros(24), {}, np.zeros(12)
    if a.set:
        pc, bass, n = midi_evidence(a.set)
        if n >= 20:
            s = key_scores(pc); total += 1.2 * s; parts["midi"] = (kname(int(np.argmax(s))), n)
            tonic += 1.2 * tonic_vote(bass)
    if a.audio:
        pc, bass, final = audio_evidence(a.audio)
        s = key_scores(pc); total += s; parts["audio"] = (kname(int(np.argmax(s))), None)
        tonic += tonic_vote(bass, final)
    if not parts:                       # nothing to read a key from: say so in one sentence (never a made-up C major)
        sys.exit("no key evidence: the set's arrangement has too few MIDI notes on unmuted, non-drum tracks (under 20) and no "
                 "--audio was given; give --audio MIX.wav (or the instrumental, or the vocals) to read the key from the sound")
    if tonic.sum() > 0:                                                            # tonic evidence shifts each key
        tn = tonic / tonic.sum()
        for i in range(24): total[i] += 1.5 * tn[i % 12]
    order = np.argsort(-total); best, second = int(order[0]), int(order[1])
    span = total[order[0]] - np.median(total) + 1e-9
    margin = float((total[best] - total[second]) / span)
    sure = margin >= a.sure
    res = {"key": kname(best), "confidence": round(min(1.0, margin / (2 * a.sure)), 2), "sure": bool(sure),
           "runner_up": kname(second), "margin": round(margin, 3),
           "top3": [kname(int(i)) for i in order[:3]], "evidence": parts}
    print(json.dumps(res, indent=1))
    if not sure:
        print(f"UNSURE: {kname(best)} vs {kname(second)}: ask the person to confirm the key before tuning.")
    if a.sections:
        bar_times = None
        if a.bar_times:
            with open(a.bar_times, encoding="utf-8") as fh:
                bar_times = json.load(fh)
        secs, tempo = section_map(a.set, a.audio, bars=a.bars, hop_bars=max(1, a.bars // 2), bpm=a.bpm,
                                  bar_times=bar_times)
        res["sections"] = secs; res["tempo"] = tempo; res["questions"] = questions(secs); print_sections(secs)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:     # closed at once (Windows keeps an open file locked)
            json.dump(res, fh, indent=1)



# ---------------------------------------------------------------- section map ----------------------------
MAJOR_STEPS = [0, 2, 4, 5, 7, 9, 11]
HARM_MINOR = [0, 2, 3, 5, 7, 8, 11]
MODES = ["major (Ionian)", "Dorian", "Phrygian", "Lydian", "Mixolydian", "minor (Aeolian)", "Locrian"]


def scale_sets():
    """(name, root, pitch-class set): the 12 diatonic sets (named by their major key) + 12 harmonic minors."""
    out = []
    for r in range(12):
        out.append((f"{NAMES[r]} major / {NAMES[(r + 9) % 12]} minor", r, "diatonic", frozenset((r + s) % 12 for s in MAJOR_STEPS)))
    for r in range(12):
        out.append((f"{NAMES[r]} harmonic minor", r, "harmonic", frozenset((r + s) % 12 for s in HARM_MINOR)))
    return out


def compatible_keys(root, kind):
    if kind == "harmonic": return [f"{NAMES[root]} harmonic minor"]
    return [f"{NAMES[(root + MAJOR_STEPS[i]) % 12]} {MODES[i]}" for i in range(7)]


def midi_notes(als):
    """[(start_beat, end_beat, midi_key, weight)] for arrangement MIDI notes on non-drum, unmuted tracks."""
    r = ET.fromstring(read_gz(als))
    v = lambda n, p: (n.find(p).get("Value") if n.find(p) is not None else None)
    tempo = float(v(r, ".//Tempo/Manual")); out = []
    for t in r.find(".//Tracks"):
        if t.tag != "MidiTrack" or v(t, "./DeviceChain/Mixer/Speaker/Manual") == "false": continue
        if any(d.tag == "DrumGroupDevice" for d in t.iter()): continue
        for clip in t.findall(".//ArrangerAutomation/Events/MidiClip"):
            if v(clip, "./Disabled") == "true": continue
            cs, ce = float(v(clip, "./CurrentStart")), float(v(clip, "./CurrentEnd"))
            ls, le = float(v(clip, "./Loop/LoopStart")), float(v(clip, "./Loop/LoopEnd"))
            loop = v(clip, "./Loop/LoopOn") == "true"; L = max(1e-6, le - ls)
            for kt in clip.findall(".//KeyTracks/KeyTrack"):
                key = int(v(kt, "./MidiKey"))
                for ev in kt.findall("./Notes/MidiNoteEvent"):
                    if ev.get("IsEnabled") == "false": continue
                    nt, d = float(ev.get("Time")), float(ev.get("Duration")); w = float(ev.get("Velocity", 100)) / 100
                    reps = range(int((ce - cs) / L) + 1) if loop else [0]
                    for k in reps:
                        s = cs + (nt - ls) + k * L
                        if cs <= s < ce: out.append((s, min(ce, s + d), key, w))
    return out, tempo


def section_map(als=None, audio=None, bars=8, hop_bars=4, bpm=None, sure_cov=0.85, sure_gap=0.03, bar_times=None):
    import librosa
    notes, tempo = (midi_notes(als) if als else ([], bpm))
    tempo = tempo or bpm
    if not tempo: raise SystemExit("need --set or --bpm for the bar grid")
    bar_s = 4 * 60 / tempo
    # where bar b (from 0) starts: at one tempo, or where the song's own tempo map has it
    at = lambda b: b * bar_s if not bar_times else (float(bar_times[b]) if b < len(bar_times) else bar_times[-1] + (b - len(bar_times) + 1) * bar_s)
    C = None
    if audio:
        sr = 22050; y = _load_mono(audio, sr); h = harmonic(y, margin=3)
        hop = 2048; C = np.abs(librosa.cqt(h, sr=sr, hop_length=hop, fmin=librosa.note_to_hz("C1"), n_bins=84))
        fr_s = hop / sr; dur = len(y) / sr
    elif notes:
        dur = max(e for _, e, _, _ in notes) * 60 / tempo
    else:
        raise SystemExit("no key evidence for the section map: the set's arrangement has no MIDI notes on unmuted, non-drum "
                         "tracks and no --audio was given; give --audio MIX.wav (or the instrumental, or the vocals)")
    sets = scale_sets(); rows = []
    nbars = int(np.ceil(dur / bar_s)) if not bar_times else max(1, sum(1 for t in bar_times if t < dur))
    if notes:                                          # every note once as arrays: the windows below are array sums
        N = np.asarray([(s, e, k, w) for s, e, k, w in notes], dtype=float)
        n_ss, n_ee, n_k, n_w = N[:, 0] * 60 / tempo, N[:, 1] * 60 / tempo, N[:, 2].astype(int), N[:, 3]
        n_pc, n_low = n_k % 12, n_k < 52
    for b0 in range(0, max(1, nbars - bars + hop_bars), hop_bars):
        t0, t1 = at(b0), min(dur, at(b0 + bars))
        pc, bass = np.zeros(12), np.zeros(12)
        if notes:
            ov = np.maximum(0.0, np.minimum(n_ee, t1) - np.maximum(n_ss, t0))
            on = ov > 0
            np.add.at(pc, n_pc[on], 1.2 * ov[on] * n_w[on])
            lb = on & n_low
            np.add.at(bass, n_pc[lb], ov[lb] * n_w[lb])
        if C is not None:
            seg = C[:, int(t0 / fr_s):int(t1 / fr_s)]
            if seg.size:
                rws = seg.sum(axis=1).astype(np.float64).reshape(7, 12)
                pa = rws.sum(axis=0); ba = rws[:2].sum(axis=0)
                if pa.sum() > 0: pc += pa / pa.sum() * max(1.0, pc.sum())
                if ba.sum() > 0: bass += ba / ba.sum() * max(1.0, bass.sum())
        if pc.sum() <= 0: continue
        p = pc / pc.sum()
        ks = key_scores(p)                                     # 24 keys, profile correlation (overtone-robust)
        # a scale (note set) is shared by a major key and its relative minor: score the set by its better key
        setscore = []
        for r in range(12):
            setscore.append((max(ks[r], ks[12 + (r + 9) % 12]), f"{NAMES[r]} major / {NAMES[(r + 9) % 12]} minor", r, "diatonic"))
        setscore.sort(reverse=True)
        bst, snd = setscore[0], setscore[1]
        margin = (bst[0] - snd[0]) / (bst[0] - np.median([x[0] for x in setscore]) + 1e-9)
        stset = frozenset((bst[2] + st) % 12 for st in MAJOR_STEPS)
        fit = float(sum(p[i] for i in stset))
        tonic = NAMES[int(np.argmax(bass))] if bass.sum() > 0 else None
        # which name fits: the bass resting note decides major vs relative minor (or a mode)
        unsure = margin < 0.12
        best = (fit, bst[1], bst[2], bst[3]); second = (float(sum(p[(snd[2] + st) % 12] for st in MAJOR_STEPS)), snd[1], snd[2], snd[3])
        rows.append(dict(bar=b0 + 1, bars=f"{b0 + 1}-{min(nbars, b0 + bars)}", time=f"{int(t0 // 60)}:{t0 % 60:04.1f}",
                         scale=best[1], root=best[2], kind=best[3], coverage=round(best[0], 3),
                         runner_up=second[1], runner_cov=round(second[0], 3), margin=round(float(margin), 3), bass_tonic=tonic, unsure=bool(unsure),
                         compatible=compatible_keys(best[2], best[3])))
    # merge consecutive windows with the same scale into sections
    secs = []
    for r in rows:
        if secs and secs[-1]["scale"] == r["scale"] and secs[-1]["unsure"] == r["unsure"]:
            secs[-1]["bars"] = secs[-1]["bars"].split("-")[0] + "-" + r["bars"].split("-")[1]
            secs[-1]["coverage"] = round(min(secs[-1]["coverage"], r["coverage"]), 3)
        else:
            secs.append(dict(r))
    for i, s_ in enumerate(secs):
        b0 = int(s_["bars"].split("-")[0])
        s_["t0"] = round(at(b0 - 1), 3)
        s_["t1"] = round(at(int(secs[i + 1]["bars"].split("-")[0]) - 1), 3) if i + 1 < len(secs) else round(dur, 3)
        d = disputed(s_)
        s_["disputed"] = list(d) if (d and s_["unsure"]) else None
    return secs, tempo


def disputed(s):
    """(note only in this section's scale, note only in the runner-up's) when they differ by one or two notes."""
    a = frozenset((s["root"] + st) % 12 for st in MAJOR_STEPS)
    rn = s["runner_up"].split()[0]; rr = NAMES.index(rn) if rn in NAMES else None
    if rr is None: return None
    b = frozenset((rr + st) % 12 for st in MAJOR_STEPS)
    x, y = sorted(a - b), sorted(b - a)
    return (", ".join(NAMES[i] for i in x), ", ".join(NAMES[i] for i in y)) if len(x) <= 2 else None


def questions(secs):
    """One question per disputed note pair: [{notes: [a, b], bars: [..]}]."""
    qs = {}
    for s_ in secs:
        if s_["unsure"] and s_.get("disputed"):
            qs.setdefault(tuple(sorted(s_["disputed"])), []).append(s_["bars"])
    return [dict(notes=list(k), bars=v, question=f"in bars {', '.join(v)}, is the note {k[0]} or {k[1]}? "
                 f"('both' if the song uses both there)") for k, v in qs.items()]


def print_sections(secs):
    if not secs:
        print("\nsection map: no bar window held any notes or pitched sound, so there is no scale to map")
        return
    main = max(set(s["scale"] for s in secs), key=lambda k: sum(1 for s in secs if s["scale"] == k))
    print(f"\nsection map (scale = the note set that fits; any key sharing it is compatible). Main scale: {main}")
    for s in secs:
        flag = "  ** UNSURE: ask **" if s["unsure"] else ""
        mod = "" if s["scale"] == main else "  <- differs from the main scale (key change or borrowed chords?)"
        print(f"  bars {s['bars']:<8} {s['time']:>6}  {s['scale']:<22} notes in scale {s['coverage']:.0%}, margin {s.get('margin', 0):.2f} over {s['runner_up']}; bass rests on {s['bass_tonic']}{mod}{flag}")
    uns = [s for s in secs if s["unsure"]]
    # group unsure sections by the note in dispute: that is the one question tuning needs answered
    qs = {}
    for s_ in uns:
        d = disputed(s_)
        if d: qs.setdefault(tuple(sorted(d)), []).append(s_["bars"])
    for (n1, n2), where in qs.items():
        print(f"\nQUESTION: in bars {', '.join(where)}, is the note {n1} or {n2}? (the only difference between the two scales that fit; "
              f"say 'both' if the song uses both, e.g. a borrowed chord, and tuning will accept either there)")
    if uns:
        print(f"\nASK THE PERSON about {len(uns)} section(s) before tuning them: " + "; ".join(f"bars {s['bars']} ({s['scale']} or {s['runner_up']}?)" for s in uns))


if __name__ == "__main__":
    main()
