"""reverb: add space to a recording with a reverb made by hypnomix, rendered offline into a NEW file.

    hypnomix reverb SRC.wav                                    print what it would make (decay, tail, levels, peak) and write nothing
    hypnomix reverb SRC.wav --preset warm-hall --out DIR       write DIR/reverb-1/SRC-reverb-take1.wav (wet only, a NEW file)
    hypnomix reverb SRC.wav --engine plate --decay 1.8 --mix 0.3 --out DIR        wet and dry together
    hypnomix reverb SRC.wav --sheet sheet.json --decay-bars 1 --predelay-beats 0.25 --out DIR   tied to the song's tempo
    hypnomix reverb SRC.wav --sheet sheet.json --freeze --freeze-at 9 --freeze-bars 4 --out DIR  hold the tail at bar 9 as a pad

WHAT IT DOES
  It reads ONE audio file (a part, a stem, a mix) and renders its reverb: the reverb alone ("wet only", the default, to drop on a
  new track or a return) or blended with the untouched source (--mix 0 to 1: 1 is wet only, 0.3 is mostly dry). Everything is made
  by rule from numbers, offline: no model, no sample, no loop, nothing downloaded. Three engines:
    hall   a feedback delay network: 8 or 16 delay lines of prime lengths (--lines) whose outputs are mixed back into each other
           by an energy-keeping matrix (--matrix even: every line hears all the others equally; mirror: each line hears the sum
           of the others), a damping filter in every loop so the highs die sooner than the mids (--damping, --damp-hz), slowly
           moving line lengths (--modulation), a diffuser of up to four stages in front (--diffusion) and early reflections
           (--early). --size 0 to 1 runs from a small room to a large hall. The decay is set per line from the length of the
           line, so the tail falls 60 dB in --decay seconds (checked, below).
    plate  a dense, bright reverb from two linked loops in a figure of eight (built from a published 1997 design), fed from a
           mono sum through four short diffusers; two loops give a stereo image. --decay, --damping, --diffusion, --size.
    ir     an impulse response made by hypnomix itself from shaped noise and a box-room model of early reflections, convolved
           with the audio. --shape natural (a smooth three-band tail), gated (full level for --gate-hold seconds, then cut in
           --gate-fade ms), swell (the tail played backwards: it grows after each sound, then stops) or reverse (the true
           reverse reverb: the build-up arrives right up to each sound; it ends where the sound begins). --write-ir saves it.
  On any engine: --predelay in ms or --predelay-beats of the song's tempo; --decay seconds or --decay-bars of the song's tempo
  (the tail falls 60 dB in that many bars; the tempo used is the song's average); --low-cut and --high-cut on the reverb; --width
  (0 mono, 1 as made, up to 1.5 wider).
  --shimmer feeds the tail back through a pitch shift (an octave up by default, --shimmer-semitones) up to three times, each pass
  quieter (the feedback gain is at most 0.55, so it can never run away); --shimmer-tone is the top of what is fed back.
  --freeze holds a moment of the reverb as a pad for --freeze-bars bars (or --freeze-seconds) from --freeze-at (a bar number, or
  the end of the source): the spectrum of the tail at that moment is held with new random phases each frame, faded in and out.
  --duck pushes the reverb down by that many dB while the dry source is playing and lets it back up in the gaps
  (--duck-attack, --duck-release).

STARTING POINTS (--preset): small-room, warm-hall, big-hall, bright-plate, soft-plate, gated-snare, reverse-swell, vocal-space,
  shimmer-pad, held-pad, ducked-tail. A starting point only fills the options you left alone.

WHAT IT READS
  The audio file SRC (any format hypnomix reads, up to 8 minutes); mono becomes stereo. --sheet SHEET is optional: it gives the
  song's tempo for --decay-bars, --predelay-beats and --freeze-bars, and the bar lines for --freeze-at and --lock. Without a
  sheet, --bpm gives a steady tempo.

WHAT IT WRITES
  Nothing, unless --out DIR is given. With --out: DIR/reverb-<n>/ holds, for each take, SRC-reverb-take<N>.wav (24-bit stereo;
  --bits 16 or 32), an events file (what was measured), a .prov.json beside each file and manifest.json. A file that exists is
  never written over and SRC is never touched. The length is exactly the source plus the tail (the tail is said; --tail
  sets it; the reverse shape adds none, and the gated shape adds only its hold and fade). The reverb is matched to the source by integrated loudness (--level
  moves it up or down in dB), blends use equal power so a mix stays as loud as the source, and the true peak is at or under
  -1 dBTP (the report says if the limiter acted).
  --takes N makes N variants (1 by default): the same settings with different random details of the room. --lock 3,4 keeps those
  bars from the previous take written in --out (short equal-power fades at the edges); it needs --sheet.

CHECKED BY MEASUREMENT, NOT BY EAR
  The report gives the decay measured on the engine's own impulse response (700 Hz to 1.4 kHz) next to the one you asked for, the
  source, reverb and result loudness, the true peak, and how far down the tail ends; it says plainly when the decay missed its control
  by more than 15 percent. The decay is the one in that middle band: with strong damping on a short decay the low end rings up to
  about a third longer than the middle (the report says when the damping had to be made weaker for that). Silence in gives silence out. The same seed
  gives the same file, byte for byte. Whether it SOUNDS right for the music is for your ears: listen before you keep it.

WHAT IT NEVER DOES
  It never writes over a file or changes SRC, never uses a model, a sample or a loop that hypnomix did not make, and never lets a
  feedback loop reach a gain of 1 (the loops are below 1 by construction and have a soft limiter as a second guard).
"""
import math
import re
from pathlib import Path

import numpy as np

from hypnomix.create import lazy_module
sg = lazy_module("scipy.signal")                      # imported when first used: -h stays fast

from hypnomix.core import dsp
from hypnomix.create import CreateError, audio, out, params, rng as R, sheet as S
from hypnomix.create.params import Param

MAX_MINUTES = 8.0
F_MID = 1000.0                       # the decay is set and measured around this frequency
BAND = (700.0, 1400.0)               # the band the report measures the decay in (around F_MID)
CAL_MAX_S = 25.0                     # the longest impulse response rendered to check the decay

PARAMS = {
    "engine": Param("hall", kind="choice", choices=("hall", "plate", "ir"),
                    help="the kind of reverb: hall (a feedback delay network, rooms to halls), plate (dense and bright), "
                         "ir (an impulse response made from shaped noise)"),
    "decay": Param(2.2, 0.1, 60.0, 0.1, "float", "how long the tail takes to fall 60 dB (the reverb time)", unit="s"),
    "decay_bars": Param(0.0, 0.0, 64.0, 0.25, "float",
                        "tie the decay to the song's tempo: the tail falls 60 dB in this many bars (0 = use --decay); needs --sheet or --bpm",
                        unit="bars"),
    "size": Param(0.5, 0.0, 1.0, 0.05, "float", "from a small room (0) to a large hall (1): the lengths of the delay lines or tank"),
    "predelay": Param(20.0, 0.0, 500.0, 1.0, "float", "silence before the reverb starts", unit="ms"),
    "predelay_beats": Param(0.0, 0.0, 8.0, 0.0625, "float",
                            "the pre-delay as beats of the song's tempo instead of ms (0 = use --predelay); needs --sheet or --bpm",
                            unit="beats"),
    "damping": Param(0.5, 0.0, 1.0, 0.05, "float", "how much sooner the highs die than the mids (0 none, 1 the highs die in a tenth of the time)"),
    "damp_hz": Param(5000.0, 1500.0, 12000.0, 100.0, "float", "the high frequency the damping is set at: the highs there die in the shortened time (hall, plate); the ir is fully damped from here up", unit="Hz"),
    "low_cut": Param(120.0, 20.0, 1000.0, 10.0, "float", "high-pass on the reverb (keeps the low end clear)", unit="Hz"),
    "high_cut": Param(16000.0, 2000.0, 20000.0, 500.0, "float", "low-pass on the reverb", unit="Hz"),
    "width": Param(1.0, 0.0, 1.5, 0.05, "float", "stereo width of the reverb (0 mono, 1 as made, above 1 wider)"),
    "modulation": Param(0.5, 0.0, 1.0, 0.05, "float", "how far the delay lengths move slowly (hall and plate; 0 holds them still)"),
    "diffusion": Param(0.75, 0.0, 1.0, 0.05, "float", "how smeared the first echoes are (hall: stages of diffuser in front; plate: the all-pass gains)"),
    "early": Param(0.3, 0.0, 1.0, 0.05, "float", "level of the early reflections (hall and ir)"),
    "lines": Param(8, 8, 16, 8, "int", "hall: the number of delay lines, 8 or 16 (16 is smoother and takes twice as long)"),
    "matrix": Param("even", kind="choice", choices=("even", "mirror"),
                    help="hall: how the lines feed each other (even: all equally; mirror: each hears the sum of the others)"),
    "shape": Param("natural", kind="choice", choices=("natural", "gated", "reverse", "swell"),
                   help="ir: the shape of the tail (natural, gated, reverse = builds up into each sound, swell = builds up after it)"),
    "gate_hold": Param(0.25, 0.05, 1.5, 0.05, "float", "ir gated: how long the tail holds at full level", unit="s"),
    "gate_fade": Param(15.0, 2.0, 200.0, 1.0, "float", "ir gated: how fast the tail is cut after the hold", unit="ms"),
    "shimmer": Param(0.0, 0.0, 1.0, 0.05, "float", "feed the tail back through a pitch shift (0 off); the feedback gain is at most 0.55"),
    "shimmer_semitones": Param(12.0, -24.0, 24.0, 1.0, "float", "the shimmer's pitch change (12 is an octave up)", unit="st"),
    "shimmer_tone": Param(6000.0, 1000.0, 16000.0, 500.0, "float", "the highest frequency fed back through the shimmer", unit="Hz"),
    "freeze": Param(False, kind="bool", help="hold the tail at one moment as a pad (see --freeze-at, --freeze-bars)"),
    "freeze_at": Param(0.0, 0.0, 10000.0, 0.25, "float",
                       "the moment to hold, as a bar number of the song (9 is the start of bar 9; needs --sheet); 0 = the end of the source",
                       unit="bar"),
    "freeze_bars": Param(4.0, 0.0, 256.0, 0.5, "float", "how long the pad is held, in bars of the song's tempo (needs --sheet or --bpm)", unit="bars"),
    "freeze_seconds": Param(0.0, 0.0, 600.0, 0.5, "float", "how long the pad is held, in seconds (0 = use --freeze-bars)", unit="s"),
    "freeze_fade": Param(0.5, 0.05, 8.0, 0.05, "float", "the pad's fade in and out (equal power)", unit="s"),
    "duck": Param(0.0, 0.0, 24.0, 0.5, "float", "push the reverb down by up to this much while the dry source plays (0 off)", unit="dB"),
    "duck_attack": Param(10.0, 1.0, 500.0, 1.0, "float", "how fast the ducking closes", unit="ms"),
    "duck_release": Param(300.0, 10.0, 3000.0, 10.0, "float", "how fast the reverb comes back in the gaps", unit="ms"),
    "mix": Param(1.0, 0.0, 1.0, 0.05, "float", "wet and dry: 1 is the reverb alone, 0.3 is mostly the source (equal power, so the blend stays as loud)"),
    "level": Param(0.0, -30.0, 12.0, 0.5, "float", "move the reverb up or down from the source's loudness", unit="dB"),
    "tail": Param(0.0, 0.0, 120.0, 0.5, "float", "seconds added after the source for the tail to ring out (0 = worked out from the decay)", unit="s"),
    "bpm": Param(0.0, 0.0, 400.0, 1.0, "float", "a steady tempo when there is no --sheet (for --decay-bars and the others in bars or beats)", unit="BPM"),
    "write_ir": Param(False, kind="bool", help="also write the engine's impulse response as a WAV, to load into a convolution reverb of your own"),
    "bits": Param(24, 16, 32, 8, "int", "bit depth of the written file: 16, 24 or 32 (32 is float)"),
}

PRESETS = {
    "small-room": {"engine": "hall", "size": 0.12, "decay": 0.55, "predelay": 4.0, "damping": 0.6, "early": 0.5, "low_cut": 150.0,
                   "_desc": "a short, close room: the sound gets a little body without a tail"},
    "warm-hall": {"engine": "hall", "size": 0.55, "decay": 2.4, "predelay": 25.0, "damping": 0.65, "damp_hz": 4000.0, "low_cut": 120.0,
                  "_desc": "a smooth hall that gets darker as it fades"},
    "big-hall": {"engine": "hall", "size": 0.9, "decay": 4.0, "predelay": 35.0, "damping": 0.5, "lines": 16, "low_cut": 140.0,
                 "_desc": "a large, long hall with 16 lines for a smoother tail"},
    "bright-plate": {"engine": "plate", "size": 0.5, "decay": 1.8, "predelay": 8.0, "damping": 0.15, "low_cut": 160.0,
                     "_desc": "a dense, bright plate-like reverb"},
    "soft-plate": {"engine": "plate", "size": 0.55, "decay": 2.4, "predelay": 15.0, "damping": 0.55, "damp_hz": 3500.0,
                   "_desc": "a plate with the top rolled off, easier on vocals and cymbals"},
    "gated-snare": {"engine": "ir", "shape": "gated", "gate_hold": 0.22, "gate_fade": 12.0, "predelay": 0.0, "low_cut": 180.0,
                    "_desc": "a full-level burst that is cut off sharply, for drums"},
    "reverse-swell": {"engine": "ir", "shape": "reverse", "decay": 1.2, "low_cut": 150.0,
                      "_desc": "a build-up that arrives right up to each sound"},
    "vocal-space": {"engine": "hall", "size": 0.4, "decay": 1.5, "predelay": 30.0, "damping": 0.6, "low_cut": 220.0, "duck": 6.0,
                    "duck_release": 350.0, "_desc": "room around a voice that stays out of the way while it sings"},
    "shimmer-pad": {"engine": "hall", "size": 0.8, "decay": 5.5, "predelay": 40.0, "shimmer": 0.7, "damping": 0.45, "lines": 16,
                    "low_cut": 200.0, "_desc": "a long tail with an octave-up copy fed back through it"},
    "held-pad": {"engine": "hall", "size": 0.7, "decay": 3.5, "freeze": True, "freeze_bars": 4.0, "freeze_fade": 0.8, "low_cut": 150.0,
                 "_desc": "the end of the source held for four bars as a pad"},
    "ducked-tail": {"engine": "hall", "size": 0.6, "decay": 3.0, "predelay": 20.0, "duck": 9.0, "duck_release": 400.0,
                    "_desc": "a long tail that gets out of the way of the dry sound and blooms in the gaps"},
}


# ================================================================ small tools
def _hz(v):
    return f"{v / 1000.0:.1f} kHz" if v >= 1000 else f"{v:.0f} Hz"


def next_prime(n):
    n = max(2, int(n))
    while True:
        if all(n % q for q in range(2, int(math.sqrt(n)) + 1)):
            return n
        n += 1


def even_mix_matrix(n):
    h = np.array([[1.0]])
    while len(h) < n:
        h = np.block([[h, h], [h, -h]])
    return h


def fit2(x, n):
    """(n, 2) float64: x trimmed or padded with silence."""
    x = np.asarray(x, np.float64)
    if x.ndim == 1:
        x = x[:, None]
    n = max(0, int(n))
    if len(x) >= n:
        return x[:n]
    return np.concatenate([x, np.zeros((n - len(x), x.shape[1]))])


MID_LOSS_SHARE = 0.35                # the damping filter may take at most this share (in dB) of a loop's own loss off the middle band


def _tan_ratio(order, tc, tm, th):
    """|H(th)| / |H(tm)| of a maximally flat low-pass of `order` whose pre-warped corner is tc (tm and th are tan(pi f / sr))."""
    return np.sqrt((1.0 + (tm / tc) ** (2 * order)) / (1.0 + (th / tc) ** (2 * order)))


def damping_design(k, g_mid, f_hi, f_mid, sr):
    """The damping filters of a set of loops. k[i] is how much weaker loop i must pass f_hi than f_mid (<= 1) and g_mid[i] is the
    loop's gain at f_mid. Each loop gets a maximally flat low-pass of order 2, 4 or 6: the lowest order that reaches the ratio while
    taking no more than MID_LOSS_SHARE of the loop's own loss off the middle band, so the middle can still be made up in the loop
    gain without the gain at low frequencies growing past 1. When even order 6 cannot, the damping is made weaker for that loop.
    Returns (sos per loop (None = no filter), the gain of each filter at f_mid, clamped)."""
    k = np.minimum(np.asarray(k, np.float64), 1.0)
    g_mid = np.asarray(g_mid, np.float64)
    N = len(k)
    if f_hi < 1.3 * f_mid:                                       # too close to the middle to tell apart: no damping
        return [None] * N, np.ones(N), True
    tm, th = math.tan(math.pi * f_mid / sr), math.tan(math.pi * min(f_hi, 0.45 * sr) / sr)
    t_top = math.tan(math.pi * 0.47)
    budget = np.minimum(g_mid ** MID_LOSS_SHARE, 0.99999)         # the filter must keep at least this much at f_mid
    tc = np.full(N, np.nan)
    order = np.zeros(N, np.int64)
    mag = np.ones(N)
    for n in (2, 4, 6):
        lo, hi = np.full(N, math.log(tm * 0.2)), np.full(N, math.log(t_top))
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            big = _tan_ratio(n, np.exp(mid), tm, th) > k          # the ratio only rises with the corner
            hi = np.where(big, mid, hi)
            lo = np.where(big, lo, mid)
        t_n = np.exp(0.5 * (lo + hi))
        m_n = (1.0 + (tm / t_n) ** (2 * n)) ** -0.5
        take = np.isnan(tc) & (m_n >= budget)
        tc = np.where(take, t_n, tc)
        order = np.where(take, n, order)
        mag = np.where(take, m_n, mag)
    bad = np.isnan(tc)
    clamped = bool(np.any(bad))
    if clamped:                                                   # the demand does not fit: as much damping as the budget allows
        t6 = tm / np.maximum(budget ** -2.0 - 1.0, 1e-12) ** (1.0 / 12.0)
        tc = np.where(bad, np.minimum(t6, t_top), tc)
        order = np.where(bad, 6, order)
        mag = np.where(bad, (1.0 + (tm / tc) ** 12) ** -0.5, mag)
    sos = []
    for i in range(N):
        fc = sr / math.pi * math.atan(tc[i])
        sos.append(sg.butter(int(order[i]), min(fc, 0.49 * sr) / (sr / 2.0), "lowpass", output="sos"))
    return sos, mag, clamped


def run_filter(sos, x, zi):
    """x through a damping filter (sos, or None for none) keeping its state: (y, new state)."""
    if sos is None:
        return x, zi
    return sg.sosfilt(sos, x, zi=zi)


def filter_state(sos):
    return None if sos is None else np.zeros((sos.shape[0], 2))


def _filter(y, sr, kind, fc, order=2):
    """A maximally flat high-pass or low-pass along the first axis; unchanged when the cut is out of range."""
    if kind == "hp" and fc <= 1.0:
        return y
    if kind == "lp" and fc >= 0.45 * sr:
        return y
    fc = min(fc, 0.45 * sr)
    sos = sg.butter(order, fc / (sr / 2.0), "highpass" if kind == "hp" else "lowpass", output="sos")
    return sg.sosfilt(sos, y, axis=0)


def edc_db(e):
    c = np.cumsum(e[::-1])[::-1]
    return 10.0 * np.log10(np.maximum(c / max(c[0], 1e-300), 1e-30))


def measure_t60(h, sr, band=BAND):
    """The decay time (60 dB) of an impulse response in a band, read from the backward-integrated energy curve between -5 dB and
    -35 dB (or -25, or -20 when the response is too short to fall further) and extrapolated. None when it cannot be read."""
    h = np.asarray(h, np.float64)
    if not len(h):
        return None
    h = h if h.ndim > 1 else h[:, None]
    hi = min(band[1], 0.45 * sr)
    if hi <= band[0]:                                          # the rate is too low to hold the band: nothing to read
        return None
    sos = sg.butter(2, [band[0] / (sr / 2.0), hi / (sr / 2.0)], "bandpass", output="sos")
    e = np.sum(sg.sosfilt(sos, h, axis=0) ** 2, axis=1)
    if not np.any(e > 1e-30):
        return None
    c = edc_db(e)
    i5 = int(np.argmax(c <= -5.0))
    if c[i5] > -5.0:
        return None
    for d in (35.0, 25.0, 20.0):
        if c[-1] <= -d:
            i2 = int(np.argmax(c <= -d))
            return float((i2 - i5) / sr * 60.0 / (d - 5.0))
    return None


def tail_drop_db(y, sr, ms=50.0):
    """How far the last `ms` of y is below its loudest 50 ms, in dB (a large number: the tail has ended)."""
    y = np.asarray(y, np.float64)
    if not len(y) or not np.any(y):
        return 120.0
    m = max(1, int(sr * ms / 1000.0))
    sq = np.mean(y.reshape(len(y), -1) ** 2, axis=1)
    csum = np.concatenate([[0.0], np.cumsum(sq)])
    k = min(m, len(sq))
    win = (csum[k:] - csum[:-k]) / k
    peak = float(np.max(win))
    last = float(win[-1])
    if peak <= 0:
        return 120.0
    return float(min(120.0, 10.0 * math.log10(peak / max(last, 1e-30))))


# ================================================================ the hall: a feedback delay network
class Hall:
    """8 or 16 delay lines of prime lengths, an energy-keeping mixing matrix, a damping filter in each loop, slowly moving
    line lengths, a diffuser in front, early reflections. A loop of delays is run in blocks no longer than the shortest line, so
    every block only reads what has already been computed."""

    def __init__(self, sr, T60, size, damping, damp_hz, modulation, lines, matrix, diffusion, early, rng):
        N = int(lines)
        self.sr, self.N, self.size, self.early = sr, N, float(size), float(early)
        lo = (25.0 + 75.0 * size) / 1000.0 * sr
        span = 2.6 if N == 8 else 3.2
        base = lo * span ** (np.arange(N) / (N - 1.0)) * (1.0 + rng.uniform(-0.05, 0.05, N))
        M = []
        for v in base:
            p = next_prime(int(round(v)))
            while p in M:
                p = next_prime(p + 1)
            M.append(p)
        self.M = np.array(M, np.float64)
        scale = sr / 44100.0
        self.depth = float(modulation) * (2.5 + 3.5 * rng.random(N)) * scale
        self.rate = (0.35 + 0.65 * rng.random(N)) * 2.0 * math.pi / sr
        self.phase = rng.random(N) * 2.0 * math.pi
        Hn = even_mix_matrix(N) / math.sqrt(N)
        self.Hn = Hn
        self.A = Hn.copy() if matrix == "even" else np.eye(N) - (2.0 / N) * np.ones((N, N))
        # input and output patterns: random signs, with the second channel exactly uncorrelated with the first
        self.Cin = self._patterns(rng, N).T / math.sqrt(N)                       # (2, N)
        self.Cout = self._patterns(rng, N) / math.sqrt(N)                        # (N, 2)
        # the diffuser
        stages = int(round(4 * diffusion))
        self.diff = []
        for k in range(stages):
            mx = 5.0 * (0.4 + 1.6 * size) * (2 ** k) / 1000.0 * sr
            d = np.maximum(1, np.round(mx * (np.arange(N) + rng.random(N)) / N)).astype(np.int64)
            self.diff.append((d, rng.choice([-1.0, 1.0], N)))
        # the early reflections
        K = 10
        tk = (4.0 + (10.0 + 70.0 * size) * ((np.arange(K) + rng.random(K)) / K) ** 1.2) / 1000.0 * sr
        gk = np.exp(-tk / sr * 1000.0 / (20.0 + 40.0 * size)) * rng.choice([-1.0, 1.0], K)
        gk = gk / math.sqrt(np.sum(gk ** 2)) * math.sqrt(0.5 * early)
        self.er = [(int(round(t)), int(round(t * 1.07 + 3)), float(g)) for t, g in zip(tk, gk)]
        self.diff_tail = int(sum(int(d.max()) for d, _ in self.diff))
        self.mod_max = float(np.max(self.depth))
        self.T60, self.damping = float(T60), float(damping)
        self.damp_hz = min(float(damp_hz), 0.45 * sr)
        self._decay()

    @staticmethod
    def _patterns(rng, N):
        """(N, 2): two sign patterns that add up to something (not zero), uncorrelated with each other."""
        while True:
            a = rng.choice([-1.0, 1.0], N)
            s = np.ones(N)
            s[rng.permutation(N)[:N // 2]] = -1.0
            b = a * s
            if abs(a.sum()) >= 2 and abs(b.sum()) >= 2:
                return np.stack([a, b], axis=1)

    def _decay(self):
        sr, M, T60 = self.sr, self.M, self.T60
        g_mid = 10.0 ** (-3.0 * M / (T60 * sr))
        self.clamped = False
        if self.damping <= 0.0:
            self.sos, mag = [None] * self.N, np.ones_like(M)
        else:
            T_hf = T60 * (1.0 - 0.9 * self.damping)
            k = 10.0 ** (-3.0 * M * (1.0 / T_hf - 1.0 / T60) / sr)
            self.sos, mag, self.clamped = damping_design(k, g_mid, self.damp_hz, F_MID, sr)
        self.g0 = np.minimum(g_mid / mag, 0.9999)                # the loop's gain at low frequencies: always below 1

    def lines_ms(self):
        return float(self.M.min() / self.sr * 1000.0), float(self.M.max() / self.sr * 1000.0)

    def _diffuse(self, feed):
        n = len(feed)
        for d, sgn in self.diff:
            sh = np.zeros_like(feed)
            for i in range(self.N):
                di = int(d[i])
                if di < n:
                    sh[di:, i] = feed[:n - di, i]
            feed = (sh * sgn) @ self.Hn
        return feed

    def _feed(self, x, c0, c1):
        """The input of the lines for samples c0 to c1, through the diffuser (made in pieces, so a long file needs little memory)."""
        s0 = max(0, c0 - self.diff_tail)
        return self._diffuse(x[s0:c1] @ self.Cin)[c0 - s0:]

    def _early(self, x):
        n = len(x)
        er = np.zeros((n, 2))
        xl, xr = 0.75 * x[:, 0] + 0.25 * x[:, 1], 0.75 * x[:, 1] + 0.25 * x[:, 0]
        for dl, dr, g in self.er:
            if dl < n:
                er[dl:, 0] += g * xl[:n - dl]
            if dr < n:
                er[dr:, 1] += g * xr[:n - dr]
        return er

    def render(self, x, length):
        N, sr = self.N, self.sr
        x = fit2(x, length)
        B = int(self.M.min() - self.mod_max - 5)
        if B < 8:
            raise CreateError("the delay lines are too short for their modulation: use a larger --size or less --modulation")
        H = 1
        while H < self.M.max() + self.mod_max + B + 16:
            H *= 2
        mask = H - 1
        ring = np.zeros((H, N))
        cols = np.arange(N)[None, :]
        zi = [filter_state(s_) for s_ in self.sos]
        out_ = np.zeros((length, 2))
        modulated = self.mod_max > 0
        chunk = max(1 << 17, 4 * B)
        c0 = c1 = 0
        feed = None
        for a in range(0, length, B):
            b = min(length, a + B)
            if b > c1:
                c0, c1 = a, min(length, a + chunk)
                feed = self._feed(x, c0, c1)
            n = np.arange(a, b, dtype=np.float64)[:, None]
            pos = n - self.M[None, :]
            if modulated:
                pos = pos - self.depth[None, :] * np.sin(self.rate[None, :] * n + self.phase[None, :])
            i0 = np.floor(pos).astype(np.int64)
            if modulated:
                t = pos - i0
                s0, s1 = ring[(i0 - 1) & mask, cols], ring[i0 & mask, cols]
                s2, s3 = ring[(i0 + 1) & mask, cols], ring[(i0 + 2) & mask, cols]
                r = audio._cubic(s0, s1, s2, s3, t)
            else:
                r = ring[i0 & mask, cols]
            v = np.empty_like(r)
            for i in range(N):
                v[:, i], zi[i] = run_filter(self.sos[i], r[:, i], zi[i])
            v *= self.g0[None, :]
            u = audio.soft_limit(feed[a - c0:b - c0] + v @ self.A.T, 2.0, 4.0)
            ring[np.arange(a, b) & mask] = u
            out_[a:b] = v @ self.Cout
        return out_ + (self._early(x) if self.early > 0 else 0.0)

    def impulse(self, length):
        x = np.zeros((length, 2))
        x[0, 0] = 1.0
        return self.render(x, length)

    def describe(self):
        lo, hi = self.lines_ms()
        return (f"{self.N} delay lines of {lo:.0f} to {hi:.0f} ms (prime lengths), "
                f"{'an even' if np.allclose(self.A, self.Hn) else 'a mirror'} mixing matrix, {len(self.diff)} diffuser stage"
                f"{'s' if len(self.diff) != 1 else ''}, lengths moving by up to {self.mod_max:.1f} samples")


# ================================================================ the plate: two linked loops in a figure of eight
PLATE_FS = 29761.0
PLATE_FLOOR_S = 0.8                  # the shortest decay the loops of the default size allow (seconds)
PLATE_IN = ((142, 0.75), (107, 0.75), (379, 0.625), (277, 0.625))
PLATE_TANK = (  # (modulated all-pass, delay, all-pass, delay) for the left and the right loop
    (672, 4453, 1800, 3720),
    (908, 4217, 2656, 3163),
)
PLATE_TAPS_L = (("R1", 266, 1.0), ("R1", 2974, 1.0), ("R3", 1913, -1.0), ("R4", 1996, 1.0),
                ("L1", 1990, -1.0), ("L2", 187, -1.0), ("L3", 1066, -1.0))
PLATE_TAPS_R = (("L1", 353, 1.0), ("L1", 3627, 1.0), ("L2", 1228, -1.0), ("L3", 2673, 1.0),
                ("R1", 2111, -1.0), ("R3", 335, -1.0), ("R4", 121, -1.0))


def _ring(size):
    H = 1
    while H < size:
        H *= 2
    return np.zeros(H), H - 1


class Plate:
    """Two loops, each an all-pass, a delay, a damping filter, an all-pass and a delay, each feeding the other, fed from a mono
    sum through four diffusers; the stereo comes from taps along the loops. Lengths follow a published 1997 design, scaled to
    the sample rate and to --size."""

    def __init__(self, sr, T60, size, damping, damp_hz, modulation, diffusion, high_cut, rng, T_ask=None):
        self.sr = sr
        want = 0.5 + float(size)
        cap = float(T_ask or T60) / PLATE_FLOOR_S            # the loops cannot let a tail fall faster than they are long
        self.size_limited = want > cap
        f = sr / PLATE_FS * max(0.2, min(want, cap))
        self.f = f
        sc = float(diffusion) / 0.75
        self.in_ap = [(max(2, int(round(d * f))), min(0.9, g * sc)) for d, g in PLATE_IN]
        self.tank = [tuple(max(2, int(round(d * f))) for d in t) for t in PLATE_TANK]
        self.dd1 = min(0.9, 0.7 * sc)
        self.exc = float(modulation) * 8.0 * sr / PLATE_FS
        self.mod_rate = 2.0 * math.pi * (0.8 + 0.4 * rng.random()) / sr
        self.mod_phase = rng.random() * 2.0 * math.pi
        self.bw = 1.0 - math.exp(-2.0 * math.pi * min(2.0 * float(high_cut), 0.45 * sr) / sr)
        self.T60, self.damping = float(T60), float(damping)
        self.damp_hz = min(float(damp_hz), 0.45 * sr)
        self.taps = (self._scale(PLATE_TAPS_L), self._scale(PLATE_TAPS_R))
        self._decay()

    def _scale(self, taps):
        lim = {"L1": self.tank[0][1], "L2": self.tank[0][2], "L3": self.tank[0][3],
               "R1": self.tank[1][1], "R3": self.tank[1][2], "R4": self.tank[1][3]}
        return [(name, max(1, min(int(round(lag * self.f)), lim[name] - 1)), s) for name, lag, s in taps]

    def _decay(self):
        sr = self.sr
        tau = float(np.mean([t[0] + t[1] + t[2] + t[3] for t in self.tank]))      # average time round one loop
        T60 = self.T60
        g_mid = 10.0 ** (-3.0 * tau / (T60 * sr))
        self.clamped = False
        if self.damping <= 0.0:
            sos, mag = [None], np.ones(1)
        else:
            T_hf = T60 * (1.0 - 0.9 * self.damping)
            k = 10.0 ** (-3.0 * tau * (1.0 / T_hf - 1.0 / T60) / sr)
            sos, mag, self.clamped = damping_design(np.array([k]), np.array([g_mid]), self.damp_hz, F_MID, sr)
        self.sos = sos[0]
        self.dec = float(min(g_mid / float(mag[0]), 0.9999))
        self.dd2 = float(min(max(self.dec + 0.15, 0.25), 0.5))

    def describe(self):
        return (f"two linked loops (figure of eight) of {self.tank[0][1] / self.sr * 1000:.0f} and "
                f"{self.tank[1][1] / self.sr * 1000:.0f} ms plus all-passes, four input diffusers, taps along the loops for the stereo")

    def render(self, x, length):
        sr = self.sr
        x = fit2(x, length)
        m = 0.5 * (x[:, 0] + x[:, 1])
        m = sg.lfilter([self.bw], [1.0, -(1.0 - self.bw)], m)
        for D, g in self.in_ap:
            m = audio.allpass_loop(m, D, g)[:, 0].astype(np.float64)
        (a1L, d1L, a2L, d2L), (a1R, d1R, a2R, d2R) = self.tank
        exc = self.exc
        B = int(min(a1L, a1R) - exc - 5)
        B = min(B, a2L, a2R, d1L, d1R, d2L, d2R)
        if B < 8:
            raise CreateError("the plate's loops are too short for this --modulation: use a larger --size or less --modulation")
        big = max(d1L, d1R, d2L, d2R, a1L, a1R, a2L, a2R) + int(exc) + B + 16
        rings = {}
        for k in ("w1L", "y1L", "w2L", "s2L", "w1R", "y1R", "w2R", "s2R"):
            rings[k] = _ring(big)
        zi = [filter_state(self.sos), filter_state(self.sos)]
        out_ = np.zeros((length, 2))
        g1, g2 = -self.dd1, self.dd2
        dec = self.dec

        def rd(key, idx):
            buf, mask = rings[key]
            return buf[idx & mask]

        def wr(key, a, b, vals):
            buf, mask = rings[key]
            buf[np.arange(a, b) & mask] = vals

        for a in range(0, length, B):
            b = min(length, a + B)
            n = np.arange(a, b)
            nf = n.astype(np.float64)
            eL, eR = rd("s2L", n - d2L), rd("s2R", n - d2R)
            uL = audio.soft_limit(m[a:b] + dec * eR, 2.0, 4.0)        # a second guard: the loop gain is below 1 already
            uR = audio.soft_limit(m[a:b] + dec * eL, 2.0, 4.0)
            ys = {}
            for side, (u, a1, d1, a2, d2) in (("L", (uL, a1L, d1L, a2L, d2L)), ("R", (uR, a1R, d1R, a2R, d2R))):
                k = 0 if side == "L" else 1
                if exc > 0:
                    ph = self.mod_phase + (0.0 if k == 0 else math.pi / 2)
                    pos = nf - (a1 + exc * np.sin(self.mod_rate * nf + ph))
                    i0 = np.floor(pos).astype(np.int64)
                    t = pos - i0
                    buf, mask = rings["w1" + side]
                    wread = audio._cubic(buf[(i0 - 1) & mask], buf[i0 & mask], buf[(i0 + 1) & mask], buf[(i0 + 2) & mask], t)
                else:
                    wread = rd("w1" + side, n - a1)
                w1 = u + g1 * wread
                y1 = -g1 * w1 + wread
                wr("w1" + side, a, b, w1)
                wr("y1" + side, a, b, y1)
                dl = rd("y1" + side, n - d1)
                v, zi[k] = run_filter(self.sos, dl, zi[k])
                wread2 = rd("w2" + side, n - a2)
                w2 = v + g2 * wread2
                s2 = -g2 * w2 + wread2
                wr("w2" + side, a, b, w2)
                wr("s2" + side, a, b, s2)
            keymap = {"L1": "y1L", "L2": "w2L", "L3": "s2L", "R1": "y1R", "R3": "w2R", "R4": "s2R"}
            for c in (0, 1):
                acc = np.zeros(b - a)
                for name, lag, sign in self.taps[c]:
                    acc += sign * rd(keymap[name], n - lag)
                out_[a:b, c] = 0.6 * acc
        return out_

    def impulse(self, length):
        x = np.zeros((length, 2))
        x[0, 0] = 1.0
        return self.render(x, length)


# ================================================================ the impulse-response engine
def _smooth_step(f, fc):
    x = np.clip(np.log2(np.maximum(f, 1e-3) / fc) + 0.5, 0.0, 1.0)
    return 0.5 - 0.5 * np.cos(math.pi * x)


def shoebox_paths(sr, size, T60, rng, max_ms=140.0):
    """Early reflections of a box-shaped room (mirror-image method to the 3rd image): a list of four sparse impulse responses,
    [left in to left out, left in to right out, right in to left out, right in to right out], each (length,)."""
    L, W, Hh = (4.0 + 20.0 * size) * (1 + 0.06 * rng.uniform(-1, 1)), (3.0 + 14.0 * size) * (1 + 0.06 * rng.uniform(-1, 1)), 2.5 + 5.0 * size
    V, Sx = L * W * Hh, 2.0 * (L * W + L * Hh + W * Hh)
    alpha = float(np.clip(0.161 * V / (max(T60, 0.1) * Sx), 0.03, 0.9))
    beta = math.sqrt(1.0 - alpha)
    srcs = [(0.3 * L, 0.35 * W, 1.6), (0.3 * L, 0.65 * W, 1.6)]
    mics = [(0.7 * L, 0.5 * W - 0.09, 1.5), (0.7 * L, 0.5 * W + 0.09, 1.5)]
    n_max = int(sr * max_ms / 1000.0) + 4
    paths = []
    rng_range = range(-3, 4)
    for s in srcs:
        for m in mics:
            h = np.zeros(n_max + 4)
            for nx in rng_range:
                for qx in (0, 1):
                    x = (1 - 2 * qx) * s[0] + 2 * nx * L
                    rx = abs(nx - qx) + abs(nx)
                    for ny in rng_range:
                        for qy in (0, 1):
                            y = (1 - 2 * qy) * s[1] + 2 * ny * W
                            ry = abs(ny - qy) + abs(ny)
                            for nz in range(-2, 3):
                                for qz in (0, 1):
                                    z = (1 - 2 * qz) * s[2] + 2 * nz * Hh
                                    rz = abs(nz - qz) + abs(nz)
                                    d = math.sqrt((x - m[0]) ** 2 + (y - m[1]) ** 2 + (z - m[2]) ** 2)
                                    pos = d / 343.0 * sr
                                    if pos >= n_max - 1:
                                        continue
                                    i = int(pos)
                                    fr = pos - i
                                    g = beta ** (rx + ry + rz) / max(d, 0.3)
                                    h[i] += g * (1 - fr)
                                    h[i + 1] += g * fr
            paths.append(h)
    return paths


def _noise_bands(rng, n, sr, T_low, T_mid, T_hi, damp_hz, count=4):
    """`count` independent noise tails, each with a different decay in three bands (below 250 Hz, middle, above the damping
    frequency): amplitude 10^(-3 t / T) in every band."""
    nfft = int(2 ** math.ceil(math.log2(max(n, 16))))
    f = np.fft.rfftfreq(nfft, 1.0 / sr)
    f2 = max(0.57 * float(damp_hz), 700.0)                    # the highs are fully damped from damp_hz upward (the change is spread over the octave below)
    lo = 1.0 - _smooth_step(f, 250.0)
    hi = _smooth_step(f, f2)
    mid = np.clip(1.0 - lo - hi, 0.0, 1.0)
    t = np.arange(n) / sr
    envs = [np.exp(-6.907755 * t / T_) for T_ in (T_low, T_mid, T_hi)]
    out_ = np.zeros((count, n))
    for c in range(count):
        W = np.fft.rfft(rng.standard_normal(nfft))
        for mask, env in zip((lo, mid, hi), envs):
            out_[c] += np.fft.irfft(W * mask, nfft)[:n] * env
    return out_


class IR:
    """A reverb made by convolving the audio with an impulse response hypnomix builds from shaped noise."""

    def __init__(self, sr, T60, size, damping, damp_hz, early, shape, gate_hold, gate_fade, rng):
        self.sr, self.shape = sr, shape
        self.T60 = float(T60)
        n_nat = int(sr * min(T60 * 1.1 + 0.05, 40.0))
        if shape == "gated":
            hold, fade = float(gate_hold), float(gate_fade) / 1000.0
            n = int(sr * (hold + fade)) + 8
            t = np.arange(n) / sr
            env = 10.0 ** (-6.0 * np.minimum(t, hold) / hold / 20.0)
            tt = np.clip((t - hold) / fade, 0.0, 1.0)
            env = env * np.cos(0.5 * math.pi * tt) ** 2 * np.minimum(1.0, t / 0.002 + 0.0)
            noise = rng.standard_normal((4, n))
            lp = sg.butter(2, min(float(damp_hz) * 1.6, 0.45 * sr) / (sr / 2.0), "lowpass", output="sos")
            self.h = sg.sosfilt(lp, noise, axis=1) * env[None, :]
        else:
            n = n_nat
            if shape == "swell":
                n = int(sr * min(T60 * 0.8 + 0.05, 30.0))
            T_hi = T60 * (1.0 - 0.9 * damping)
            tails = _noise_bands(rng, n, sr, T60 * 1.2, T60, T_hi, damp_hz)
            onset = (2.0 + 18.0 * size) / 1000.0
            tt = np.clip(np.arange(n) / sr / onset, 0.0, 1.0)
            tails *= (np.sin(0.5 * math.pi * tt) ** 2)[None, :]
            if shape in ("natural",) and early > 0:
                er = shoebox_paths(sr, size, T60, rng)
                E_late = float(np.sum(tails[0] ** 2))
                E_er = float(sum(np.sum(e ** 2) for e in er)) / 4.0
                gain = math.sqrt(0.25 * early * E_late / max(E_er, 1e-30))
                m = max(n, len(er[0]))
                h = np.zeros((4, m))
                h[:, :n] = tails
                for i, e in enumerate(er):
                    h[i, :len(e)] += gain * e
                tails = h
            if shape == "swell":
                tails = tails[:, ::-1].copy()
                k = max(2, int(sr * 0.02))
                tails[:, :k] *= (np.sin(0.5 * math.pi * np.arange(k) / k) ** 2)[None, :]
                k2 = max(2, int(sr * 0.004))
                tails[:, -k2:] *= (np.cos(0.5 * math.pi * np.arange(k2) / k2) ** 2)[None, :]
            self.h = tails
        self.reverse = shape == "reverse"

    def tail_seconds(self):
        return 0.0 if self.reverse else self.h.shape[1] / float(self.sr)

    def describe(self):
        return {"natural": "a smooth three-band tail of shaped noise with box-room early reflections",
                "gated": "a gated tail: full level, then cut", "swell": "the tail played backwards: it grows after each sound",
                "reverse": "a reverse reverb: the build-up arrives right up to each sound"}[self.shape]

    def render(self, x, length):
        x = fit2(x, length)
        h = self.h
        if self.reverse:
            xr = x[::-1]
            o = np.zeros((length, 2))
            for o_i in (0, 1):
                acc = np.zeros(length + h.shape[1] - 1)
                for i_i in (0, 1):
                    if np.any(xr[:, i_i]):
                        acc += sg.oaconvolve(xr[:, i_i], h[i_i * 2 + o_i])
                o[:, o_i] = acc[:length][::-1]
            return o
        o = np.zeros((length, 2))
        for o_i in (0, 1):
            for i_i in (0, 1):
                if np.any(x[:, i_i]):
                    o[:, o_i] += sg.oaconvolve(x[:, i_i], h[i_i * 2 + o_i])[:length]
        return o

    def impulse(self, length):
        n = min(length, self.h.shape[1])
        o = np.zeros((length, 2))
        o[:n, 0] = self.h[0][:n]
        o[:n, 1] = self.h[1][:n]
        return o


# ================================================================ shimmer, freeze, ducking
def pitch_shift_grains(y, ratio, sr, grain_ms=90.0, overlap=4):
    """The same length, pitch moved by `ratio`: overlapping raised-cosine grains, each read at `ratio` times the speed around its own
    centre (so the timing stays put). The grains are not phase-matched, which is fine for a reverb tail (noise-like) and not meant
    for a solo instrument. y is (n, ch)."""
    y = np.asarray(y, np.float64)
    n, ch = y.shape
    G = int(sr * grain_ms / 1000.0) // overlap * overlap
    if n < 2 or G < overlap:                                  # too short to read between two samples: leave it as it is
        return y.copy()
    hop = G // overlap
    win = np.hanning(G + 1)[:-1]
    first = -(G - hop)
    n_gr = int(math.ceil((n - first) / float(hop))) + 1
    n_gr += (-n_gr) % overlap
    starts = first + np.arange(n_gr) * hop
    centres = starts + G / 2.0
    out_ = np.zeros((int(starts[-1]) - first + G + 2 * hop, ch))
    off = -first
    rel = np.arange(G)[None, :] - G / 2.0
    piece = overlap * 64                                       # grains made at a time, so a long file needs little memory
    for g0 in range(0, n_gr, piece):
        g1 = min(n_gr, g0 + piece)
        pos = centres[g0:g1, None] + ratio * rel
        i0 = np.floor(pos).astype(np.int64)
        fr = pos - i0
        ok = (i0 >= 0) & (i0 < n - 1)
        i0c = np.clip(i0, 0, n - 2)
        for c in range(ch):
            g = (y[i0c, c] * (1 - fr) + y[i0c + 1, c] * fr) * ok * win[None, :]
            for q in range(overlap):
                seg = g[q::overlap].reshape(-1)
                a = off + int(starts[g0 + q])
                out_[a:a + len(seg), c] += seg
    return out_[off:off + n] / (overlap / 2.0)


def shimmer_gain(amount):
    return 0.55 * float(amount)


def shimmer_stages(a):
    return int(np.clip(math.ceil(math.log(0.02) / math.log(max(a, 1e-6))), 1, 3)) if a > 0 else 0


def with_shimmer(engine, x, length, amount, semitones, tone_hz, sr):
    """The reverb with its tail fed back through a pitch shift: wet = R(x) + R(a S(R(x))) + R(a S(R(a S(R(x))))) ..., a <= 0.55."""
    w = engine.render(x, length)
    a = shimmer_gain(amount)
    K = shimmer_stages(a)
    if K == 0:
        return w, 0
    ratio = 2.0 ** (float(semitones) / 12.0)
    total, cur = w.copy(), w
    for _ in range(K):
        s = _filter(pitch_shift_grains(cur, ratio, sr), sr, "lp", float(tone_hz), 4) * a
        cur = engine.render(s, length)
        total += cur
    return total, K


def freeze_pad(wet, sr, t0, hold, fade, rng):
    """A pad that holds the spectrum of `wet` just before sample t0 for `hold` samples (plus the fades): the same magnitudes with
    new random phases in every frame, overlapped 75 percent (a steady level), a different set of phases for each channel."""
    n = len(wet)
    N = int(2 ** math.ceil(math.log2(0.7 * sr)))
    a = max(0, t0 - N)
    seg = np.zeros((N, 2))
    piece = wet[a:t0]
    seg[N - len(piece):] = piece
    ref_rms = float(np.sqrt(np.mean(piece ** 2))) if len(piece) else 0.0
    total = int(hold + fade + sr * 0.05)
    if ref_rms < 1e-9:
        return np.zeros((total, 2))
    win = np.hanning(N + 1)[:-1]
    mag = np.abs(np.fft.rfft(seg * win[:, None], axis=0))
    hop = N // 4
    nfr = int(math.ceil(total / float(hop))) + 4
    pad = np.zeros((nfr * hop + N, 2))
    for k in range(nfr):
        ph = np.exp(1j * rng.uniform(0.0, 2.0 * math.pi, mag.shape))
        ph[0], ph[-1] = 1.0, 1.0
        fr = np.fft.irfft(mag * ph, N, axis=0) * win[:, None]
        pad[k * hop:k * hop + N] += fr
    pad = pad[N:N + total]
    cur = float(np.sqrt(np.mean(pad[:max(1, total)] ** 2)))
    return pad * (ref_rms / max(cur, 1e-12))


def apply_freeze(wet, sr, t0, hold, fade, rng):
    """Replace the reverb from t0 for `hold` samples with the held pad, with equal-power fades of `fade` samples in and out.
    Returns (wet, end sample of the pad)."""
    fade = max(1, int(fade))
    end = int(t0 + hold + fade)
    pad = freeze_pad(wet, sr, t0, hold, fade, rng)
    if len(wet) < end:
        wet = np.concatenate([wet, np.zeros((end - len(wet), 2))])
    wet = wet.copy()
    m = np.zeros(end - t0)
    up = min(fade, len(m))
    m[:up] = np.sin(0.5 * math.pi * (np.arange(up) + 0.5) / fade)
    m[up:] = 1.0
    down = min(fade, len(m))
    m[len(m) - down:] = np.minimum(m[len(m) - down:], np.cos(0.5 * math.pi * (np.arange(down) + 0.5) / fade))
    seg = wet[t0:end]
    pad = pad[:len(seg)]
    if len(pad) < len(seg):
        pad = np.concatenate([pad, np.zeros((len(seg) - len(pad), 2))])
    wet[t0:end] = seg * np.cos(0.5 * math.pi * m)[:, None] + pad * np.sin(0.5 * math.pi * m)[:, None]
    return wet, end


def duck_gain(key, sr, depth_db, attack_ms, release_ms, n_total):
    """A gain curve (n_total,) that is 1 where the key is quiet and falls by up to depth_db where it is loud. The level is
    judged against the key's own loud passages (its 90th percentile), over a 30 dB range, with the given attack and release."""
    key = np.abs(np.asarray(key, np.float64))
    if key.ndim > 1:
        key = key.max(axis=1)
    n = len(key)
    hop = max(1, int(round(sr * 0.001)))
    extra = int(5 * release_ms) + 2
    nfr = -(-n // hop) + extra
    pk = np.zeros(nfr * hop)
    pk[:n] = key
    pk = pk.reshape(nfr, hop).max(axis=1)
    ca, cr = math.exp(-1.0 / max(attack_ms, 0.5)), math.exp(-1.0 / max(release_ms, 0.5))
    env = np.empty(nfr)
    e = 0.0
    for i in range(nfr):
        v = pk[i]
        c = ca if v > e else cr
        e = c * e + (1.0 - c) * v
        env[i] = e
    live = env[env > 1e-6]
    ref = float(np.percentile(live, 90)) if len(live) else 1.0
    lvl = 20.0 * np.log10(np.maximum(env, 1e-9) / max(ref, 1e-9))
    red = float(depth_db) * np.clip((lvl + 30.0) / 30.0, 0.0, 1.0)
    g = 10.0 ** (-red / 20.0)
    return np.interp(np.arange(n_total), (np.arange(nfr) + 0.5) * hop, g, left=g[0], right=1.0)


# ================================================================ the source, the tempo, the previous take
def _safe_stem(path):
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(path).stem).strip("._") or "audio"
    return s[:60]


def load_source(path):
    """(y (n, 2) float32, sr) or a plain sentence."""
    y, sr = audio.load(path, dtype=np.float32)
    if len(y) == 0:
        raise CreateError(f"{Path(path).name} holds no audio")
    if len(y) / float(sr) > MAX_MINUTES * 60.0:
        raise CreateError(f"{Path(path).name} is {len(y) / sr / 60.0:.1f} minutes long: this works on up to {MAX_MINUTES:.0f} minutes, "
                          f"cut it into parts first")
    return audio.as_stereo(y), int(sr)


class Tempo:
    """What a tool needs of the song's tempo: the time map (or None), and the average length of a beat and of a bar."""

    def __init__(self, tm, sheet, bpm):
        self.tm, self.sheet = tm, sheet
        self.available = tm is not None
        total = S.total_beats(sheet) if tm is not None and sheet is not None and sheet["bars"] else 0.0
        if total > 0 and float(tm.sec(total) - tm.sec(0.0)) > 0:      # a sheet of bars with no beats would divide by zero
            self.sec_per_beat = float((tm.sec(total) - tm.sec(0.0)) / total)
            self.beats_per_bar = float(total / len(sheet["bars"]))
            self.what = tm.describe() + f" (average {60.0 / self.sec_per_beat:.1f} BPM)"
        elif tm is not None:
            self.sec_per_beat = 60.0 / float(tm.bpm_at(0.0))
            self.beats_per_bar = float(tm.beats_per_bar) if not hasattr(tm.beats_per_bar, "__len__") else float(np.mean(tm.beats_per_bar))
            self.what = f"a steady {60.0 / self.sec_per_beat:.1f} BPM"
        else:
            self.sec_per_beat, self.beats_per_bar, self.what = None, 4.0, "no tempo given"

    def need(self, why):
        if not self.available:
            raise CreateError(f"{why} needs the song's tempo: give --sheet PATH, or a steady tempo with --bpm")


def warn_if_longer_than_sheet(run, tempo, n_src, sr):
    """A warning when the audio runs well past the end of the lead sheet (the song's bars and tempo map stop there)."""
    if tempo.sheet is None or tempo.tm is None or not tempo.sheet["bars"]:
        return
    end = float(tempo.tm.sec(S.total_beats(tempo.sheet)))
    if n_src / float(sr) > end + 1.0:
        run.warn(f"the audio is {n_src / float(sr):.1f} s long but the lead sheet ends at {end:.1f} s (bar {len(tempo.sheet['bars'])}): "
                 f"past that point the tempo is carried on at the last tempo, and nothing of the sheet (bars, phrases, feel) applies")


def make_tempo(run, sheet, values):
    from hypnomix.create.timemap import TimeMap
    if sheet is not None:
        return Tempo(run.timemap(), sheet, 0.0)
    bpm = float(values.get("bpm", 0.0) or 0.0)
    if bpm > 0:
        return Tempo(TimeMap.constant(bpm), None, bpm)
    return Tempo(None, None, 0.0)


def previous_wav(run):
    p = run.previous()
    if p is None:
        return None
    for t in p["manifest"].get("takes", []):
        if t["n"] == p["take"]:
            for f in t["files"]:
                if f["kind"] == "wav" and (p["folder"] / f["name"]).is_file() and not f["name"].endswith("-ir.wav"):
                    return p["folder"] / f["name"], p["take"]
    return None


def lock_setup(run, sr, n_out):
    """With --lock: the earlier take's audio (checked) and the bars to keep, or (None, None) without it."""
    if not run.lock:
        return None
    if run.sheet is None:
        raise CreateError("--lock names bars of the song, so it needs its lead sheet: give --sheet PATH")
    try:
        run.need_lock_source()
    except CreateError:
        pass                                                   # this tool keeps audio, not notes; the checks are below
    if not run.writing:
        raise CreateError("--lock keeps bars from the previous take written in --out: give --out DIR (the same folder as before)")
    prev = previous_wav(run)
    if prev is None:
        raise CreateError(f"--lock found no earlier hypnomix {run.command} run with a take in {run.out.name}: make one first with "
                          f"--out, then lock the bars you like")
    base = audio.as_stereo(audio.load(prev[0], sr=sr, dtype=np.float32)[0])
    if len(base) != n_out:
        raise CreateError(f"--lock needs the earlier take to have the same length as this one ({len(base)} and {n_out} samples): "
                          f"keep the same settings that change the length")
    return base, prev[1]


def keep_locked_bars(new, base, timemap, sr, bars, n_bars, fade_ms=10.0):
    """`base` put back over the bars of `new`; inside the bars it is exactly base, with short equal-power fades outside."""
    res = np.array(new, copy=True)
    runs, cur = [], []
    for b in sorted(set(bars)):
        if cur and b == cur[-1] + 1:
            cur.append(b)
        else:
            if cur:
                runs.append((cur[0], cur[-1]))
            cur = [b]
    if cur:
        runs.append((cur[0], cur[-1]))
    f = max(1, int(round(fade_ms / 1000.0 * sr)))
    last = len(res)
    for b0, b1 in runs:
        a, z = audio.bars_to_samples(timemap, b0, b1, sr, n_bars)
        a, z = max(0, min(a, last)), max(0, min(z, last))
        if z <= a:
            continue
        res[a:z] = base[a:z]
        fa = min(f, a)
        if fa > 0:
            res[a - fa:a] = base[a - fa:a] * audio.fade_curve(fa, "in")[:, None] + new[a - fa:a] * audio.fade_curve(fa, "out")[:, None]
        fz = min(f, last - z)
        if fz > 0:
            res[z:z + fz] = base[z:z + fz] * audio.fade_curve(fz, "out")[:, None] + new[z:z + fz] * audio.fade_curve(fz, "in")[:, None]
    return res


def limit_report(values, keys):
    """Make the 'Settings' block of the report list only what the person (or the preset) set, plus `keys`; the rest are defaults."""
    shown = set(values.given) | set(values.from_preset) | set(keys)
    full = values.report

    def report(only=None):
        return full(only=shown) + ([] if values.preset else ["  (every other option is at its default)"])
    values.report = report


def finish_audio(dry, wet, sr, mix, level_db, match=True, match_to=None, ceiling=-1.0, wet_gain=None):
    """Wet matched to the source's loudness (+ level), blended with the dry by equal power, the true peak under the ceiling.
    Returns (result float32, info)."""
    info = {}
    ref = dry if match_to is None else match_to
    if match:
        wet2, g = audio.loudness_match(wet.astype(np.float32), ref, sr)
        info["match_gain_db"] = float(g)
    else:
        wet2, info["match_gain_db"] = wet.astype(np.float32), 0.0
    wet2 = wet2 * np.float32(10.0 ** (level_db / 20.0))
    if wet_gain is not None:                                       # ducking comes after the level is set
        wet2 = wet2 * wet_gain[:len(wet2), None].astype(np.float32)
    n = len(wet2)
    if mix >= 1.0:
        mixed = wet2
    else:
        d = np.zeros((n, 2), np.float32)
        d[:min(n, len(dry))] = dry[:n]
        mixed = d * np.float32(math.cos(0.5 * math.pi * mix)) + wet2 * np.float32(math.sin(0.5 * math.pi * mix))
    mixed = mixed.astype(np.float32)
    info["peak_before_db"] = float(audio.true_peak_db(mixed, sr))
    info["limited"] = info["peak_before_db"] > ceiling
    if info["limited"]:
        res = audio.peak_guard(mixed, ceiling, sr)
        info["true_peak_db"] = float(audio.true_peak_db(res, sr))
    else:
        res, info["true_peak_db"] = mixed, info["peak_before_db"]
    info["lufs"] = float(dsp.lufs(np.asarray(res, np.float64), sr))
    info["lufs_wet"] = float(dsp.lufs(np.asarray(wet2, np.float64), sr))
    return res, info


def end_fade(y, sr, ms=30.0):
    """A short equal-power fade on the last samples, so a tail that was cut cannot click."""
    k = min(len(y), max(2, int(sr * ms / 1000.0)))
    y = np.array(y, copy=True)
    y[len(y) - k:] *= audio.fade_curve(k, "out")[:, None]
    return y


# ================================================================ the engines, built and checked
def build_engine(v, sr, T60, seed, take, T_ask=None):
    """A fresh engine for decay T60 with the same random details every time it is built for this (seed, take)."""
    rg = lambda: R.rng(seed, take, 0, "reverb-" + v["engine"])
    if v["engine"] == "hall":
        return Hall(sr, T60, v["size"], v["damping"], v["damp_hz"], v["modulation"], v["lines"], v["matrix"], v["diffusion"],
                    v["early"], rg())
    if v["engine"] == "plate":
        return Plate(sr, T60, v["size"], v["damping"], v["damp_hz"], v["modulation"], v["diffusion"], v["high_cut"], rg(), T_ask)
    return IR(sr, T60, v["size"], v["damping"], v["damp_hz"], v["early"], v["shape"], v["gate_hold"], v["gate_fade"], rg())


DECAY_OK = 0.03                      # the tuner stops when the measured decay is this close to the asked one
DECAY_WARN = 0.15                    # and the report says so plainly when it ends further off than this
CAL_STEPS = 7                        # at most this many impulse responses are rendered to tune one decay


def calibrated(v, sr, T60, seed, take):
    """(engine, info): the engine tuned so the decay measured on its own impulse response (700 Hz to 1.4 kHz) is the one asked for,
    plus the gain that makes its impulse response carry unit energy. The internal decay is searched in log steps: a first guess,
    secant steps (the measured decay is nearly proportional to it), and bisection inside the bracket once the asked value lies
    between two tries, so the search converges whatever the damping; the best try is kept."""
    info = {"asked": float(T60), "measured": None, "internal": float(T60), "passes": 0, "error": None}
    natural = not (v["engine"] == "ir" and v["shape"] != "natural")
    cal_n = int(sr * min(T60 * 1.2 + 0.25, CAL_MAX_S))

    def make(T_in):
        eng = build_engine(v, sr, T_in, seed, take, T60)
        h = eng.impulse(max(cal_n, eng.h.shape[1]) if v["engine"] == "ir" else cal_n)
        return eng, h, (measure_t60(h, sr) if natural and T60 <= CAL_MAX_S * 0.7 else None)

    T_in = float(T60)
    eng, h, m = make(T_in)
    best = (eng, h, m, T_in)
    info["measured"] = m
    if m is not None:
        tried = [(math.log(T_in), math.log(m / T60))]                     # (log internal decay, log of measured over asked)
        for k in range(CAL_STEPS - 1):
            if abs(math.exp(tried[-1][1]) - 1.0) <= DECAY_OK:
                break
            below = [t for t in tried if t[1] < 0.0]
            above = [t for t in tried if t[1] > 0.0]
            x, y = tried[-1]
            slope = 1.0
            if len(tried) >= 2 and abs(tried[-1][0] - tried[-2][0]) > 1e-6:
                slope = (tried[-1][1] - tried[-2][1]) / (tried[-1][0] - tried[-2][0])
                slope = min(max(slope, 0.25), 3.0)
            x_new = x - y / slope
            if below and above:                                            # the answer is between two tries: stay inside them
                lo = max(below, key=lambda t: t[0])[0]
                hi = min(above, key=lambda t: t[0])[0]
                if not (min(lo, hi) < x_new < max(lo, hi)):
                    x_new = 0.5 * (lo + hi)
            if x_new - math.log(T60) > math.log(400.0) or x_new - math.log(T60) < -math.log(400.0):
                break
            if any(abs(x_new - t[0]) < 1e-3 for t in tried):               # nothing new to try: the control has run out of reach
                break
            T_in = math.exp(x_new)
            eng, h, m = make(T_in)
            info["passes"] += 1
            if m is None:
                break
            tried.append((x_new, math.log(m / T60)))
            if abs(math.log(m / T60)) < abs(math.log(best[2] / T60)):
                best = (eng, h, m, T_in)
    eng, h, m, T_in = best
    info["measured"] = m
    if m is not None:
        info["error"] = abs(m / T60 - 1.0)
    energy = float(np.sum(h ** 2))
    info["internal"] = T_in
    info["gain"] = 1.0 / math.sqrt(energy) if energy > 1e-30 else 1.0
    info["ir"] = h
    return eng, info


# ================================================================ one take
def resolve_times(v, tempo, sr):
    """(T60 seconds, predelay seconds, text) from the options, using the song's tempo for bars and beats."""
    notes = []
    T60 = float(v["decay"])
    if v["decay_bars"] > 0:
        tempo.need("--decay-bars")
        T60 = float(v["decay_bars"]) * tempo.beats_per_bar * tempo.sec_per_beat
        notes.append(f"decay {v['decay_bars']:g} bar(s) at {tempo.what} is {T60:.2f} s")
        if T60 < 0.1 or T60 > 60.0:
            raise CreateError(f"{v['decay_bars']:g} bars of this song is {T60:.1f} s: the decay must be between 0.1 and 60 s")
    pre = float(v["predelay"]) / 1000.0
    if v["predelay_beats"] > 0:
        tempo.need("--predelay-beats")
        pre = float(v["predelay_beats"]) * tempo.sec_per_beat
        notes.append(f"pre-delay {v['predelay_beats']:g} beat(s) at {tempo.what} is {pre * 1000:.0f} ms")
    return T60, pre, notes


def render_take(x, sr, v, tempo, seed, take, T60, pre):
    """The reverb of the source for one take: (result float32 (n, 2), info). `x` is (n, 2) float32. Pure: nothing is written."""
    n_src = len(x)
    info = {"notes": []}
    if v["engine"] == "ir" and v["shape"] == "reverse":
        pre_n, tail_n = 0, 0
        pass                                                       # the build-up arrives right up to each sound: no pre-delay
    else:
        pre_n = int(round(pre * sr))
        if v["tail"] > 0:
            tail_n = int(round(v["tail"] * sr))
        else:
            tail_s = T60 + 0.1
            if v["engine"] == "ir":
                if v["shape"] == "gated":
                    tail_s = v["gate_hold"] + v["gate_fade"] / 1000.0 + 0.05
                elif v["shape"] == "swell":
                    tail_s = T60 * 0.8 + 0.1
            if v["shimmer"] > 0:
                tail_s *= 1.0 + 0.35 * shimmer_stages(shimmer_gain(v["shimmer"]))
            tail_n = int(round(tail_s * sr))
    n_out = n_src + pre_n + tail_n if not (v["engine"] == "ir" and v["shape"] == "reverse") else n_src
    # freeze: where and how long
    fz = None
    if v["freeze"]:
        t0 = n_src
        if v["freeze_at"] > 0:
            if tempo.sheet is None:
                raise CreateError("--freeze-at is a bar number of the song, so it needs its lead sheet: give --sheet PATH")
            nb = len(tempo.sheet["bars"])
            bar_i = int(math.floor(v["freeze_at"]))
            if bar_i < 1 or v["freeze_at"] > nb + 1:
                raise CreateError(f"--freeze-at {v['freeze_at']:g} is not in the song, which has {nb} bars (the end is {nb + 1})")
            beat = S.beat_of(tempo.sheet, min(bar_i, nb), 0.0) + (v["freeze_at"] - bar_i) * tempo.beats_per_bar if bar_i <= nb \
                else S.total_beats(tempo.sheet)
            t0 = int(round(float(tempo.tm.sec(beat)) * sr))
        t0 = max(1, min(t0, n_src))
        if v["freeze_seconds"] > 0:
            hold_s = float(v["freeze_seconds"])
        else:
            tempo.need("--freeze-bars")
            if v["freeze_at"] > 0 and tempo.sheet is not None:
                b0 = float(tempo.tm.beat(t0 / float(sr)))
                hold_s = float(tempo.tm.sec(b0 + v["freeze_bars"] * tempo.beats_per_bar) - tempo.tm.sec(b0))
            else:
                hold_s = v["freeze_bars"] * tempo.beats_per_bar * tempo.sec_per_beat
        if hold_s <= 0:
            raise CreateError("--freeze needs a hold of more than zero: set --freeze-bars or --freeze-seconds")
        fz = (t0, int(round(hold_s * sr)), int(round(v["freeze_fade"] * sr)), hold_s)
        n_out = max(n_out, fz[0] + fz[1] + fz[2] + int(0.05 * sr))
        info["freeze"] = {"at_sec": fz[0] / float(sr), "hold_sec": fz[3], "fade_sec": float(v["freeze_fade"])}
    xin = np.zeros((n_out, 2))
    xin[pre_n:pre_n + n_src] = x[:max(0, n_out - pre_n)][:n_src]
    eng, cal = calibrated(v, sr, T60, seed, take)
    info["calibration"] = {k: cal[k] for k in ("asked", "measured", "internal", "passes", "error")}
    info["engine_text"] = eng.describe()
    info["plate_size_limited"] = bool(getattr(eng, "size_limited", False))
    info["damping_clamped"] = bool(getattr(eng, "clamped", False))
    wet = eng.render(xin, n_out) * cal["gain"]
    K = 0
    if v["shimmer"] > 0:
        wet, K = with_shimmer(eng, xin, n_out, v["shimmer"], v["shimmer_semitones"], v["shimmer_tone"], sr)
        wet = wet * cal["gain"]
    info["shimmer_passes"] = K
    wet = _filter(wet, sr, "hp", float(v["low_cut"]))
    wet = _filter(wet, sr, "lp", float(v["high_cut"]))
    if abs(v["width"] - 1.0) > 1e-9:
        mid, side = 0.5 * (wet[:, 0] + wet[:, 1]), 0.5 * (wet[:, 0] - wet[:, 1]) * v["width"]
        wet = np.stack([mid + side, mid - side], axis=1)
    if fz is not None:
        wet, end = apply_freeze(wet, sr, fz[0], fz[1], fz[2], R.rng(seed, take, 0, "reverb-freeze"))
        if len(wet) > n_out:
            wet = wet[:n_out]
    if v["duck"] > 0:
        g = duck_gain(x.mean(axis=1), sr, v["duck"], v["duck_attack"], v["duck_release"], n_out)
        info["duck_gain"] = g
        info["duck_min_db"] = float(20 * math.log10(max(float(g.min()), 1e-6)))
    if len(wet) != n_out:
        wet = fit2(wet, n_out)
    if n_out > n_src:
        wet = end_fade(wet, sr)
    info["tail_samples"] = n_out - n_src
    info["n_out"] = n_out
    info["pre_n"] = pre_n
    info["ir"], info["ir_gain"] = cal["ir"], cal["gain"]
    return wet, info


def main(argv=None):
    ap = out.parser("reverb", __doc__, PARAMS, PRESETS, takes=1)
    ap.add_argument("src", metavar="SRC", help="the audio file to add reverb to (any format hypnomix reads, up to 8 minutes)")
    a = ap.parse_args(argv)
    values = params.resolve(a, PARAMS, PRESETS)
    if values["lines"] not in (8, 16):
        raise CreateError("--lines must be 8 or 16")
    if values["bits"] not in (16, 24, 32):
        raise CreateError("--bits must be 16, 24 or 32")
    limit_report(values, ("engine", "decay", "mix"))
    run = out.Run.from_args("reverb", a, values)
    sheet = run.load_sheet(required=False, need_chords=False) if a.sheet else None
    tempo = make_tempo(run, sheet, values)
    y, sr = load_source(a.src)
    n_src = len(y)
    T60, pre, tnotes = resolve_times(values, tempo, sr)
    warn_if_longer_than_sheet(run, tempo, n_src, sr)
    stem = _safe_stem(a.src)
    run.title(f"{values['engine']} reverb" + (f", {values.preset}" if values.preset else ""))
    lufs_in = float(dsp.lufs(y.astype(np.float64), sr))
    tp_in = float(audio.true_peak_db(y, sr))
    run.say(f"Source: {Path(a.src).name}, {n_src / sr:.2f} s, {sr} Hz, {lufs_in:.1f} LUFS, true peak {tp_in:.1f} dBTP")
    for t in tnotes:
        run.say(f"  {t}")
    if tp_in > -1.0:
        run.warn(f"the source's true peak is {tp_in:.1f} dBTP: in a blend the result is limited to -1 dBTP")
    if np.max(np.abs(y)) < 1e-9:
        run.warn("the source is silent: the reverb is silent too")
    base = prev = None
    results = []
    for take in run.take_numbers():
        wet, info = render_take(y, sr, values, tempo, run.seed, take, T60, pre)
        n_out = len(wet)
        if run.lock and base is None:
            base, prev = lock_setup(run, sr, n_out)
        res, fin = finish_audio(y, wet, sr, values["mix"], values["level"], wet_gain=info.get("duck_gain"))
        if base is not None:
            res = keep_locked_bars(res, base, run.timemap(), sr, run.lock, len(sheet["bars"]))
            res = audio.peak_guard(res, -1.0, sr)
            fin["true_peak_db"] = float(audio.true_peak_db(res, sr))
        drop = tail_drop_db(res, sr)
        cal = info["calibration"]
        if take == 1:
            run.say(f"Engine: {values['engine']}: {info['engine_text']}")
            if cal["measured"]:
                run.say(f"Decay: asked {cal['asked']:.2f} s, measured {cal['measured']:.2f} s ({(cal['measured'] / cal['asked'] - 1) * 100:+.0f} percent) "
                        f"on the engine's own impulse response ({_hz(BAND[0])} to {_hz(BAND[1])})"
                        + (f" (tuned in {cal['passes']} step{'s' if cal['passes'] != 1 else ''})" if cal["passes"] else ""))
                if cal["error"] is not None and cal["error"] > DECAY_WARN:
                    run.warn(f"the decay MISSED its control: asked {cal['asked']:.2f} s, measured {cal['measured']:.2f} s "
                             f"({cal['error'] * 100:.0f} percent off, more than the {DECAY_WARN * 100:.0f} percent this tool aims for); "
                             f"try less --damping, a larger --size or a decay inside what this engine can hold")
            elif values["engine"] == "ir" and values["shape"] != "natural":
                pass                                       # the engine line above says the shape
            else:
                run.say(f"Decay: asked {cal['asked']:.2f} s (too long to measure here, set by the loop gains)")
            if values["shimmer"] > 0:
                run.say(f"Shimmer: the tail is fed back through a {values['shimmer_semitones']:+g} semitone shift, {info['shimmer_passes']} "
                        f"pass(es), feedback gain {shimmer_gain(values['shimmer']):.2f} (below 1 by design), top {_hz(values['shimmer_tone'])}")
            if "freeze" in info:
                fz = info["freeze"]
                run.say(f"Freeze: the tail at {fz['at_sec']:.2f} s is held for {fz['hold_sec']:.2f} s as a pad, faded over {fz['fade_sec']:g} s")
            if "duck_min_db" in info:
                run.say(f"Ducking: the reverb goes down by up to {-info['duck_min_db']:.1f} dB under the source "
                        f"(asked {values['duck']:g} dB), attack {values['duck_attack']:g} ms, release {values['duck_release']:g} ms")
            if info["plate_size_limited"]:
                run.warn("the plate's loops cannot let a tail fall faster than they are long, so --size was made smaller for this short decay")
            if info["damping_clamped"]:
                run.warn("this much damping is more than the damping filters can do at this decay without the low end ringing much longer: "
                         "the damping was made weaker (the decay still holds in the middle band)")
            for t in info["notes"]:
                run.warn(t)
        name = f"{stem}-reverb-take{take}.wav"
        run.say(f"Take {take} -> {name}: {len(res) / sr:.3f} s = the source {n_src / sr:.3f} s + a tail of {info['tail_samples'] / sr:.3f} s; "
                f"reverb {fin['lufs_wet']:.1f} LUFS (source {lufs_in:.1f}, gain {fin['match_gain_db']:+.1f} dB), result {fin['lufs']:.1f} LUFS, "
                f"true peak {fin['true_peak_db']:.1f} dBTP" + (" (the limiter acted)" if fin["limited"] else "")
                + f", the tail ends {drop:.0f} dB down")
        irs = []
        if values["write_ir"]:
            h = end_fade((info["ir"][:, :2] * info["ir_gain"]), sr, 20.0)
            pk = float(np.max(np.abs(h))) or 1.0
            irs.append((h * (0.89 / pk)).astype(np.float32))
        run.write_wav(name, res, sr, take=take, bits=values["bits"], seconds=round(len(res) / float(sr), 3))
        if irs:
            run.write_wav(f"{stem}-reverb-take{take}-ir.wav", irs[0], sr, take=take, bits=24, seconds=round(len(irs[0]) / float(sr), 3))
        ev = {"source": Path(a.src).name, "take": take, "seed": run.seed, "engine": values["engine"], "preset": values.preset,
              "decay_asked": cal["asked"], "decay_measured": cal["measured"], "decay_error": cal["error"], "seconds": len(res) / float(sr),
              "samples": len(res), "source_samples": n_src, "tail_seconds": info["tail_samples"] / float(sr),
              "lufs_source": lufs_in, "lufs_wet": fin["lufs_wet"], "lufs_result": fin["lufs"], "true_peak_db": fin["true_peak_db"],
              "limited": fin["limited"], "tail_end_db_down": drop, "shimmer_passes": info["shimmer_passes"],
              "freeze": info.get("freeze"), "duck_min_db": info.get("duck_min_db"), "pre_delay_seconds": info["pre_n"] / float(sr),
              "tempo_used": tempo.what,
              "locked_bars": run.lock}
        run.write_json(f"{stem}-reverb-take{take}.events.json", ev, take=take)
        results.append(ev)
    if run.lock:
        run.say(f"Bars kept from take {prev} of the previous run (--lock): {out._ranges(run.lock)}")
    run.say("Checked by measurement (decay, levels, true peak, lengths). Nothing here was judged by ear: listen before you keep it.")
    run.finish({"source": Path(a.src).name, "source_seconds": n_src / float(sr), "source_lufs": lufs_in, "results": results})
    return 0


if __name__ == "__main__":
    main()
