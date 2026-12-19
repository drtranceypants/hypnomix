"""Audio helpers for the Workshop engines: load and save, placement, loudness, peak safety, stretch, slices, feedback.

Audio is a float array shaped (samples, channels), like the rest of hypnomix. Where a function returns audio it keeps the
dtype it was given (float32 or float64) unless it says otherwise.

FILES
    load(path, sr=None, mono=False, dtype=float32) -> (y, sr)     through hypnomix.core.dsp: a file that cannot be read (missing, a
                                                                  folder, not audio, cut short) raises AudioReadError with one plain
                                                                  sentence. AudioReadError is a CreateError (a SystemExit that carries
                                                                  the sentence), so a command needs no try/except: it just ends with
                                                                  the sentence. It is also a dsp.AudioReadError.
    save(path, y, sr, bits=24, overwrite=False, allow_over=False) -> Path
                                                                  THE writer of every Workshop tool's audio (through out.Run.write_wav):
                                                                  24-bit PCM WAV by default, 32-bit float with --float (default_bits),
                                                                  and a float file has its header's clock (libsndfile's PEAK time stamp)
                                                                  set to zero, so the same input gives the same BYTES either way.
                                                                  a NEW file only; bits is 16, 24 or 32; NaN and inf are zeroed; never
                                                                  writes over a file. Audio whose peak is above 0 dBFS would be clipped
                                                                  by the file format, so save REFUSES it (CreateError telling the author
                                                                  to run peak_guard / finish first) unless allow_over=True
    as_stereo(y) / as_mono(y) / fit(y, n) / db(x) / undb(d)        small shape and level helpers (fit pads with silence or trims)

PLACEMENT
    place(buffer, segment, position_samples, fade_in=0, fade_out=0, gain=1.0) -> buffer
        Mix `segment` into `buffer` IN PLACE at a FRACTIONAL sample position (4-point cubic interpolation, so a slice can
        sit between samples). fade_in / fade_out are lengths in samples of equal-power (sine / cosine) fades on the
        slice's own edges, so a slice never clicks. Parts outside the buffer are cut. Mono and stereo mix freely; the buffer
        may be (samples,) or (samples, channels), and the segment may be either too (a 1-D buffer receives the segment's
        channel average).
    equal_power_xfade(a, b) -> array          two equal-length arrays: a fades out as b fades in at constant power
    crossfade_join(a, b, n) -> array          a then b, overlapping n samples with an equal-power crossfade
    fade_curve(n, "in" | "out") -> array      the equal-power fade shape

LOUDNESS AND SAFETY (every engine ends with these)
    loudness_match(y, ref, sr=44100, max_gain_db=24) -> (y, gain_db)    integrated loudness of y brought to ref's (pyloudnorm); falls back
                                                                  to RMS when either is shorter than 0.4 s; silence stays silence
    true_peak_db(y, sr) -> float                                  dBTP, 8x oversampled (finer than the 4x of BS.1770, so a noisy hot
                                                                  signal cannot hide an inter-sample peak); worked in blocks, so any length
    peak_guard(y, ceiling_db=-1.0, sr=44100) -> y                 true peak (8x) at or under the ceiling with the look-ahead true-peak
                                                                  limiter in core/dsp; untouched if it is already under
    finish(y, sr, ref=None, ceiling_db=-1.0, match=True) -> (y, report)     match to ref (if given) then guard; the report is
                                                                  {gain_db, true_peak_db, limited, lufs}
TIME
    beats_to_samples(timemap, beat0, beat1, sr) -> (a, b)         half-open sample range of a span of beats
    bars_to_samples(timemap, bar0, bar1, sr, n_bars=None) -> (a, b)
                                                                  bars bar0 .. bar1 INCLUSIVE (from 1), on the source clock. Refuses
                                                                  (CreateError) bar0 < 1, bar1 < bar0, and, when the song's length is
                                                                  known (n_bars, or a TimeMap built from bar times), bars past the end
    stretch_to(y, sr, seconds) -> y                               the same audio over exactly round(seconds * sr) samples, pitch kept
    pitch_shift(y, sr, semitones, keep_formant=True) -> y         the same length; with keep_formant the vowel colour is kept
        Both use the Rubber Band command when it is installed (R3 engine); without it they fall back to librosa's phase vocoder,
        which is lower quality and does not keep formants. `engine_note()` says which is in use; reports should print it.
    rubberband_path() -> str or None      (set HYPNOMIX_NO_RUBBERBAND=1 to test the fallback)
    onset_slices(y, sr, min_ms=50, snap_ms=3) -> [(start, end)]   cut points at the audio's onsets (plus 0 and the end). The detector
                                                                  works in frames and reports an onset late, so every cut is then
                                                                  walked BACK to the start of the attack (where the level first rises
                                                                  above a quiet floor, with a hair of margin) and moved earlier, never
                                                                  later, to a zero crossing within snap_ms: a slice never starts after
                                                                  its hit, so the front of the attack is never clipped. The slices tile
                                                                  the audio exactly

FEEDBACK LOOPS (delays, echoes, reverb combs). A loop y[n] = x[n] + g * f(y[n - D]) is solved in BLOCKS no longer than the
shortest delay, so each block only reads what is already known and numpy does the work; the filter's state is carried
from block to block.
    block_size(delays, mod_depth=0.0) -> int          the longest safe block for delays (in samples) with that much modulation
    feedback_loop(x, sr, delay_s, feedback, loop_sos=None, cross=0.0, mod=None, length=None, max_tail_s=30.0) -> (wet, info)
        x          (samples, channels)
        delay_s    seconds: one number, or one per channel
        feedback   loop gain, CAPPED at 0.95 (info["feedback_used"], info["capped"]); the loop also has a soft limiter
        loop_sos   a scipy second-order-sections filter in the loop (a low-pass for darker repeats), state carried
        cross      0..1: how much of each channel feeds the other channel (1 = ping-pong for stereo)
        mod        per-sample delay modulation in SAMPLES, shape (length,) or (length, channels), for chorus-like repeats
        length     exact output samples; default x plus the tail until the repeats fall 60 dB (at most max_tail_s)
        returns    wet: what comes out of the loop (the first repeat is x delayed, then g times that, and so on), float32;
                   the caller mixes it with the dry signal.
    allpass_loop(x, delay_samples, g) -> y          a delay-line all-pass (for reverb diffusion), same block method, same length
    soft_limit(x, thresh=0.8, ceiling=1.0) -> x     transparent below thresh, rounds peaks smoothly toward `ceiling` (inside a feedback
                                                    loop thresh is 2.0 and ceiling 4.0: untouched in normal use, a safety net in extremes)
    frac_read(buf, pos) -> samples                  cubic read of a buffer at float positions (zero outside it)
"""
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from hypnomix.core import dsp
from hypnomix.create import CreateError

TP_OVERSAMPLE = 8              # true peak is measured at 8x
GAIN_CAP = 0.95
MIN_DELAY = 16


class AudioReadError(CreateError, dsp.AudioReadError):
    """A file could not be read as audio. A CreateError (the command ends with its one plain sentence) and also a
    dsp.AudioReadError, so code that already catches that one still works."""


# ---------------------------------------------------------------- files and shapes
def load(path, sr=None, mono=False, dtype=np.float32):
    try:
        y, file_sr = dsp.load(path, sr)
    except dsp.AudioReadError as e:
        raise AudioReadError(str(e))
    except (OSError, ValueError, RuntimeError) as e:                 # a reader error that dsp did not word itself
        raise AudioReadError(f"can't read '{path}' as audio: {e}")
    if mono:
        y = y.mean(axis=1, keepdims=True)
    return y.astype(dtype), file_sr


def save(path, y, sr, bits=24, overwrite=False, allow_over=False):
    p = Path(path)
    if bits not in (16, 24, 32):
        raise CreateError(f"can't write {bits}-bit audio (use 16, 24 or 32)")
    if p.exists() and not overwrite:
        raise CreateError(f"{p.name} already exists: a Workshop tool never writes over a file (choose a new --out folder)")
    a = np.nan_to_num(np.asarray(y, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    top = float(np.max(np.abs(a))) if a.size else 0.0
    if top > 1.0 + 1e-4 and not allow_over:
        raise CreateError(f"{p.name}: the audio peaks at {20 * math.log10(top):+.1f} dBFS and the file would clip it. "
                          f"Run it through audio.finish or audio.peak_guard (true peak at or under -1 dBTP) before saving")
    try:
        dsp.save(p, a, int(sr), bits)
        if bits == 32:
            _clear_clock(p)
        return p
    except OSError as e:
        raise CreateError(f"can't write {p.name}: {e.strerror or e}")


def default_bits(keep_float=False):
    """The depth Workshop tools write: 24-bit PCM (smaller files), or 32-bit float when the person asked for --float."""
    return 32 if keep_float else 24


def _clear_clock(path):
    """libsndfile puts the time the file was made into the PEAK chunk of a 32-bit float WAV, so two runs of the same command
    would differ by four bytes. Set those four bytes (the chunk's time stamp) to zero: the samples and everything else stay,
    and the same input gives the same bytes. 24-bit PCM files have no such chunk."""
    with open(path, "r+b") as fh:
        head = fh.read(12)
        if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
            return
        size = os.fstat(fh.fileno()).st_size
        pos = 12
        while pos + 8 <= size:
            fh.seek(pos)
            tag, n = fh.read(4), int.from_bytes(fh.read(4), "little")
            if tag == b"PEAK" and n >= 8:
                fh.seek(pos + 12)                       # tag, size, version (4 bytes), then the time stamp
                fh.write(b"\0\0\0\0")
                return
            pos += 8 + n + (n & 1)


def db(x):
    return dsp.db(x)


def undb(d):
    return dsp.undb(d)


def _2d(y):
    y = np.asarray(y)
    return y.reshape(-1, 1) if y.ndim == 1 else y


def as_stereo(y):
    y = _2d(y)
    if y.shape[1] == 1:
        return np.repeat(y, 2, axis=1)
    return y[:, :2]


def as_mono(y):
    return _2d(y).mean(axis=1, keepdims=True)


def fit(y, n):
    """Exactly n samples: trimmed, or padded with silence."""
    y = _2d(y)
    n = max(0, int(n))                                  # a negative length means no samples, never "all but the last few"
    if len(y) >= n:
        return y[:n]
    return np.concatenate([y, np.zeros((n - len(y), y.shape[1]), y.dtype)])


# ---------------------------------------------------------------- fades and placement
def fade_curve(n, kind="in"):
    n = int(n)
    if n <= 0:
        return np.zeros(0)
    x = (np.arange(n) + 0.5) / n
    return np.sin(x * math.pi / 2) if kind == "in" else np.cos(x * math.pi / 2)


def equal_power_xfade(a, b):
    a, b = _2d(a), _2d(b)
    if a.shape != b.shape:
        raise ValueError("equal_power_xfade needs two arrays of the same shape")
    n = len(a)
    return a * fade_curve(n, "out")[:, None] + b * fade_curve(n, "in")[:, None]


def crossfade_join(a, b, n):
    a, b = _2d(a), _2d(b)
    n = int(min(n, len(a), len(b)))
    if n <= 0:
        return np.concatenate([a, b])
    mid = equal_power_xfade(a[len(a) - n:], b[:n])
    return np.concatenate([a[:len(a) - n], mid, b[n:]])


def _cubic(p0, p1, p2, p3, t):
    """Catmull-Rom between p1 and p2 at t in [0, 1)."""
    t2, t3 = t * t, t * t * t
    return 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)


def place(buffer, segment, position_samples, fade_in=0, fade_out=0, gain=1.0):
    if buffer.ndim == 1:                                  # a mono buffer: write through a (n, 1) view of the same memory
        place(buffer.reshape(-1, 1), segment, position_samples, fade_in, fade_out, gain)
        return buffer
    seg = np.asarray(_2d(segment), np.float64)
    if gain != 1.0:
        seg = seg * gain
    if seg.shape[1] != buffer.shape[1]:
        seg = seg.mean(axis=1, keepdims=True) if buffer.shape[1] == 1 else np.repeat(seg[:, :1], buffer.shape[1], axis=1) \
            if seg.shape[1] == 1 else seg[:, :buffer.shape[1]]
    m = len(seg)
    if m == 0:
        return buffer
    fi, fo = min(int(fade_in), m), min(int(fade_out), m)
    if fi or fo:
        seg = seg.copy()
        if fi:
            seg[:fi] *= fade_curve(fi, "in")[:, None]
        if fo:
            seg[m - fo:] *= fade_curve(fo, "out")[:, None]
    i0 = int(math.floor(position_samples))
    f = float(position_samples) - i0
    if f > 1e-9:
        # out[k] = seg(k - f), k = 0..m: between seg[k-1] and seg[k] at t = 1 - f; pad[p] holds seg[p - 2]
        pad = np.concatenate([np.zeros((2, seg.shape[1])), seg, np.zeros((2, seg.shape[1]))])
        k = np.arange(m + 1)
        seg = _cubic(pad[k], pad[k + 1], pad[k + 2], pad[k + 3], 1.0 - f)
    a = max(0, -i0)
    b = min(len(seg), len(buffer) - i0)
    if b > a:
        buffer[i0 + a:i0 + b] += seg[a:b].astype(buffer.dtype)
    return buffer


# ---------------------------------------------------------------- loudness and peak safety
def _rms_gain_db(y, ref):
    ry = float(np.sqrt(np.mean(np.asarray(y, np.float64) ** 2)))
    rr = float(np.sqrt(np.mean(np.asarray(ref, np.float64) ** 2)))
    if not (ry >= 1e-9 and rr >= 1e-9) or not (math.isfinite(ry) and math.isfinite(rr)):   # silent, empty or NaN: leave it
        return 0.0
    return 20 * math.log10(rr / ry)


def loudness_match(y, ref, sr=44100, max_gain_db=24.0):
    y2, r2 = _2d(y), _2d(ref)
    if len(y2) < int(0.4 * sr) or len(r2) < int(0.4 * sr):
        g = _rms_gain_db(y2, r2)
    else:
        ly, lr = dsp.lufs(np.asarray(y2, np.float64), sr), dsp.lufs(np.asarray(r2, np.float64), sr)
        if ly <= -69.0 or lr <= -69.0:
            g = 0.0 if ly <= -69.0 else _rms_gain_db(y2, r2)
        else:
            g = lr - ly
    if not math.isfinite(g):                               # NaN in either signal: no gain rather than a NaN take
        g = 0.0
    g = float(np.clip(g, -max_gain_db, max_gain_db))
    out = (y2 * (10 ** (g / 20.0))).astype(np.asarray(y).dtype if np.asarray(y).dtype.kind == "f" else np.float32)
    return (out.reshape(np.asarray(y).shape) if np.asarray(y).ndim == 1 else out), g


def true_peak_db(y, sr):
    """dBTP with 8x oversampling, worked in blocks (a block carries context on both sides so edges are not invented)."""
    from scipy.signal import resample_poly
    y2 = np.asarray(_2d(y), np.float64)
    if y2.size and not np.all(np.isfinite(y2)):            # NaN/Inf would make the measurement NaN; read what is finite
        y2 = np.nan_to_num(y2, nan=0.0, posinf=0.0, neginf=0.0)
    if not len(y2) or not np.any(y2):
        return -120.0
    top = float(max(y2.max(), -y2.min()))                  # the sample peak, without a whole |y| copy in memory
    if sr >= 176400:                                       # already oversampled
        return float(dsp.db(top))
    # Blocks are measured loudest first, and a block whose samples (with their context) times the filter's largest
    # possible gain stays at or under the peak found so far can't hold the true peak: it is skipped. The answer is
    # exactly the same as measuring every block; quiet passages (stems, vocals, unmastered mixes) cost almost nothing.
    block, ctx = 1 << 16, 512
    gain = _tp_filter_gain(TP_OVERSAMPLE)
    n = len(y2)
    wins = []
    for a in range(0, n, block):
        b = min(n, a + block)
        lo, hi = max(0, a - ctx), min(n, b + ctx)
        seg = y2[lo:hi]
        wins.append((float(max(seg.max(), -seg.min())), a, b, lo, hi))
    wins.sort(key=lambda w: -w[0])
    for wmax, a, b, lo, hi in wins:
        if wmax * gain <= top:
            break                                          # sorted: no later block can reach it either
        up = resample_poly(y2[lo:hi], TP_OVERSAMPLE, 1, axis=0)
        k0, k1 = (a - lo) * TP_OVERSAMPLE, (b - lo) * TP_OVERSAMPLE
        top = max(top, float(np.max(np.abs(up[k0:k1]))))
    return float(dsp.db(top))


_TP_GAIN = {}


def _tp_filter_gain(up):
    """The most resample_poly's upsampling filter can raise a sample: for each output phase, the sum of the absolute
    taps it uses; the largest of those (about 2.24, +7 dB, at 8x). A small margin covers rounding."""
    g = _TP_GAIN.get(up)
    if g is None:
        from scipy.signal import resample_poly
        d = np.zeros(4097)
        d[2048] = 1.0
        h = resample_poly(d, up, 1)
        g = max(float(np.sum(np.abs(h[p::up]))) for p in range(up)) * 1.0001
        _TP_GAIN[up] = g
    return g


def peak_guard(y, ceiling_db=-1.0, sr=44100):
    arr = np.asarray(y)
    y2 = np.nan_to_num(np.asarray(_2d(arr), np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    if true_peak_db(y2, sr) <= ceiling_db:
        out = y2
    else:
        out, _ = dsp.limit(y2, sr, ceiling_db)
        for _ in range(4):
            tp = true_peak_db(out, sr)
            if tp <= ceiling_db:
                break
            out = out * 10 ** ((ceiling_db - tp - 0.02) / 20.0)
    out = out.astype(arr.dtype if arr.dtype.kind == "f" else np.float32)
    return out.reshape(arr.shape) if arr.ndim == 1 else out


def finish(y, sr, ref=None, ceiling_db=-1.0, match=True):
    gain = 0.0
    out = np.asarray(y)
    if ref is not None and match:
        out, gain = loudness_match(out, ref, sr)
    before = true_peak_db(out, sr)
    out = peak_guard(out, ceiling_db, sr)
    after = true_peak_db(out, sr)
    return out, {"gain_db": round(float(gain), 3), "true_peak_db": round(float(after), 3), "limited": bool(before > ceiling_db),
                 "lufs": round(float(dsp.lufs(np.asarray(_2d(out), np.float64), sr)), 2)}


# ---------------------------------------------------------------- time
def beats_to_samples(timemap, beat0, beat1, sr):
    return int(round(float(timemap.sec(beat0)) * sr)), int(round(float(timemap.sec(beat1)) * sr))


def bars_to_samples(timemap, bar0, bar1, sr, n_bars=None):
    bar0, bar1 = int(bar0), int(bar1)
    if bar0 < 1:
        raise CreateError(f"bar {bar0} is before the song: bars count from 1")
    if bar1 < bar0:
        raise CreateError(f"the bars {bar0} to {bar1} run backwards: the first bar must not be after the last")
    known = n_bars if n_bars is not None else getattr(timemap, "n_bars", None)
    if known is not None and bar1 > int(known):
        raise CreateError(f"bar {bar1} is past the end: the song has {int(known)} bars")
    return beats_to_samples(timemap, timemap.bar_beat(bar0), timemap.bar_beat(bar1 + 1), sr)


def rubberband_path():
    if os.environ.get("HYPNOMIX_NO_RUBBERBAND"):
        return None
    return shutil.which("rubberband")


def engine_note():
    if rubberband_path():
        return "stretch and pitch: Rubber Band (R3 engine)"
    if os.environ.get("HYPNOMIX_NO_RUBBERBAND"):
        return ("stretch and pitch: Rubber Band is switched off (HYPNOMIX_NO_RUBBERBAND), so the built-in phase vocoder is used: "
                "lower quality, and it does not keep vowel colour when it shifts pitch")
    return ("stretch and pitch: Rubber Band is not installed, so the built-in phase vocoder is used: lower quality, and it does "
            "not keep vowel colour when it shifts pitch (install it with: brew install rubberband)")


def _rb_run(y, sr, args):
    import soundfile as sf
    rb = rubberband_path()
    with tempfile.TemporaryDirectory(prefix="hypnomix-create-") as td:
        fi, fo = Path(td) / "i.wav", Path(td) / "o.wav"
        sf.write(str(fi), np.asarray(y, np.float32), int(sr), subtype="FLOAT")
        # a stuck Rubber Band must not hang the command: allow generously for a slow machine, then use the built-in fallback
        limit = 120.0 + 20.0 * len(y) / float(max(1, int(sr)))
        try:
            r = subprocess.run([rb, "-3", "-q"] + args + [str(fi), str(fo)], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=limit)
            if r.returncode != 0:                              # an older Rubber Band without -3
                r = subprocess.run([rb, "-q"] + args + [str(fi), str(fo)], capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=limit)
        except (subprocess.TimeoutExpired, OSError):
            return None
        if r.returncode != 0 or not fo.is_file():
            return None
        return sf.read(str(fo), dtype="float32", always_2d=True)[0]


def stretch_to(y, sr, seconds):
    y2 = _2d(y)
    if not math.isfinite(float(seconds)) or not sr or sr <= 0:
        raise CreateError(f"can't stretch audio to {seconds} seconds at {sr} Hz")
    n = max(1, int(round(float(seconds) * sr)))
    dtype = np.asarray(y).dtype if np.asarray(y).dtype.kind == "f" else np.float32
    if len(y2) == n:
        return y2.astype(dtype)
    if len(y2) < 16:
        return fit(y2, n).astype(dtype)
    out = _rb_run(y2, sr, ["-D", f"{n / sr:.6f}"]) if rubberband_path() else None
    if out is None:
        import librosa
        rate = len(y2) / n
        out = np.stack([librosa.effects.time_stretch(np.asarray(y2[:, c], np.float32), rate=rate) for c in range(y2.shape[1])], axis=1)
    return fit(out, n).astype(dtype)


def pitch_shift(y, sr, semitones, keep_formant=True):
    y2 = _2d(y)
    dtype = np.asarray(y).dtype if np.asarray(y).dtype.kind == "f" else np.float32
    if abs(semitones) < 1e-6:
        return y2.astype(dtype)
    out = _rb_run(y2, sr, ["-p", f"{semitones:.5f}"] + (["-F"] if keep_formant else [])) if rubberband_path() else None
    if out is None:
        import librosa
        out = np.stack([librosa.effects.pitch_shift(np.asarray(y2[:, c], np.float32), sr=sr, n_steps=float(semitones))
                        for c in range(y2.shape[1])], axis=1)
    return fit(out, len(y2)).astype(dtype)


def _attack_start(mono, sr, c, floor_idx, snap):
    """Where the attack that the detector placed at sample c really begins. Never earlier than floor_idx (the previous cut plus
    a minimum slice) and never later than c.

    The level is the running peak over the last 12 ms, which looks back far enough not to dip at the zero crossings of a low
    note, and which rises the moment the attack does. The attack starts where that level first climbs above a quiet floor
    (40 dB under the attack's own peak). If a tail is still ringing and the level never gets that low, the attack starts at
    the steepest climb of the level instead. A hair of margin is taken off, then the cut moves earlier (never later) to a
    zero crossing within snap samples."""
    back, fwd, K = int(0.020 * sr), int(0.012 * sr), max(2, int(0.012 * sr))
    lo, hi = max(floor_idx, c - back), min(len(mono), c + fwd)
    if hi - lo < 4:
        return c
    pre = max(0, lo - K + 1)
    a = np.abs(mono[pre:hi]).astype(np.float64)
    padded = np.concatenate([np.zeros(K - 1), a])
    env = np.max(np.lib.stride_tricks.sliding_window_view(padded, K), axis=1)[lo - pre:]      # env[i] for i = lo .. hi-1
    x = a[lo - pre:]
    peak = float(x[max(0, c - lo):max(1, c - lo) + max(1, int(0.010 * sr))].max()) if len(x) > c - lo else float(x.max())
    if peak <= 0.0:
        return c
    rise = np.nonzero(env >= 0.5 * peak)[0]
    m = int(rise[0]) if len(rise) else len(env) - 1
    head = env[:m + 1]
    below = np.nonzero(head < 0.01 * peak)[0]
    if len(below):
        k0 = int(below[-1]) + 1                                    # the first sample after the last quiet one
    else:
        w = max(1, int(0.001 * sr))
        if len(head) > w:
            k0 = int(np.argmax(head[w:] - head[:-w]))
        else:
            k0 = 0
    start = lo + k0 - max(2, int(0.0002 * sr))                      # a hair of margin before the first rise
    start = max(floor_idx, min(start, c))
    lo2 = max(floor_idx, start - snap)                             # a zero crossing at or BEFORE the start, never after it
    seg = mono[lo2:start + 1]
    if len(seg) > 1:
        zc = np.nonzero(np.signbit(seg[:-1]) != np.signbit(seg[1:]))[0]
        if len(zc):
            start = lo2 + int(zc[-1])
    return max(floor_idx, start)


def onset_slices(y, sr, min_ms=50.0, snap_ms=3.0):
    from hypnomix.session import beats
    mono = np.asarray(_2d(y), np.float32).mean(axis=1)
    n = len(mono)
    times, _ = beats.onset_times(mono, sr)
    min_len = max(1, int(min_ms / 1000.0 * sr))
    snap = int(snap_ms / 1000.0 * sr)
    cands = [int(round(float(t) * sr)) for t in times]
    out = [0]
    for s in cands:
        if not (min_len <= s <= n - min_len) or s - out[-1] < min_len:
            continue
        c = _attack_start(mono, sr, s, out[-1] + min_len, snap)
        if c - out[-1] >= min_len and n - c >= min_len:
            out.append(c)
    out.append(n)
    return [(a, b) for a, b in zip(out[:-1], out[1:]) if b > a]


# ---------------------------------------------------------------- feedback loops
def soft_limit(x, thresh=0.8, ceiling=1.0):
    x = np.asarray(x)
    if x.dtype.kind == "f" and x.size and not np.all(np.isfinite(x)):   # NaN/Inf would pass straight through: silence them
        x = np.nan_to_num(x, nan=0.0, posinf=ceiling, neginf=-ceiling)
    a = np.abs(x)
    over = a > thresh
    if not over.any():
        return x
    out = x.copy()
    k = ceiling - thresh
    out[over] = np.sign(x[over]) * (thresh + k * np.tanh((a[over] - thresh) / k))
    return out


def block_size(delays, mod_depth=0.0):
    d = float(min(np.atleast_1d(delays))) - float(mod_depth) - 3.0
    return int(math.floor(d))


def frac_read(buf, pos):
    """Cubic (Catmull-Rom) read of a (samples,) or (samples, ch) buffer at float positions; zero outside the buffer."""
    buf = np.asarray(buf)
    pos = np.asarray(pos, np.float64)
    i = np.floor(pos).astype(np.int64)
    t = pos - i
    n = len(buf)

    def at(k):
        ok = (k >= 0) & (k < n)
        v = buf[np.clip(k, 0, n - 1)]
        return np.where(ok[..., None] if v.ndim > ok.ndim else ok, v, 0.0)

    tt = t[..., None] if buf.ndim > pos.ndim else t
    return _cubic(at(i - 1), at(i), at(i + 1), at(i + 2), tt)


def feedback_loop(x, sr, delay_s, feedback, loop_sos=None, cross=0.0, mod=None, length=None, max_tail_s=30.0):
    from scipy.signal import sosfilt
    x = np.nan_to_num(np.asarray(_2d(x), np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    n, ch = x.shape
    d = np.broadcast_to(np.atleast_1d(np.asarray(delay_s, np.float64)), (ch,)).copy() * sr
    if not np.all(np.isfinite(d)):
        raise CreateError("the delay time is not a number: give it in seconds or as a note value")
    if d.min() < MIN_DELAY:
        raise CreateError(f"a delay of {d.min() / sr * 1000:.2f} ms is too short for a feedback loop here (the shortest is "
                          f"{MIN_DELAY / sr * 1000:.2f} ms)")
    feedback = float(feedback) if math.isfinite(float(feedback)) else 0.0     # NaN feedback would fill the loop with NaN
    g = float(min(max(feedback, 0.0), GAIN_CAP))
    info = {"feedback_used": g, "capped": bool(feedback > GAIN_CAP), "block": 0}
    if length is None:
        if g <= 1e-6:
            tail = int(d.max())
        else:
            reps = min(int(math.ceil(math.log(1e-3) / math.log(g))), 10 ** 6)
            tail = int(min(reps * d.max(), max_tail_s * sr)) + int(d.max())
        length = n + tail
    length = int(length)
    depth = 0.0
    if mod is not None:
        mod = np.nan_to_num(np.asarray(mod, np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        mod = mod.reshape(len(mod), -1)
        mod = np.pad(mod, ((0, max(0, length - len(mod))), (0, 0)))[:length]
        depth = float(np.max(np.abs(mod)))
    B = block_size(d, depth)
    if B < 1:
        raise CreateError("the delay is too short for its modulation depth")
    info["block"] = B
    xin = np.zeros((length, ch))
    xin[:min(n, length)] = x[:length]
    y = np.zeros((length, ch))
    wet = np.zeros((length, ch))
    zi = None
    if loop_sos is not None:
        sos = np.asarray(loop_sos, np.float64)
        zi = np.zeros((sos.shape[0], ch, 2))
    M = None
    if cross > 0 and ch == 2:
        c = float(min(1.0, cross))
        M = np.array([[1 - c, c], [c, 1 - c]])
    for a in range(0, length, B):
        b = min(length, a + B)
        idx = np.arange(a, b, dtype=np.float64)[:, None]
        dd = d[None, :] if mod is None else d[None, :] + mod[a:b]
        pos = idx - dd
        r = np.stack([frac_read(y[:, c], pos[:, c if pos.shape[1] > 1 else 0]) for c in range(ch)], axis=1)
        if M is not None:
            r = r @ M
        if zi is not None:
            r, zi = sosfilt(sos, r, axis=0, zi=zi)
        wet[a:b] = r
        y[a:b] = xin[a:b] + g * soft_limit(r, 2.0, 4.0)
    return wet.astype(np.float32), info


def allpass_loop(x, delay_samples, g):
    x = np.nan_to_num(np.asarray(_2d(x), np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    D = int(delay_samples)
    if D < 2:
        raise CreateError("an all-pass delay needs at least 2 samples")
    g = float(np.clip(g, -0.95, 0.95))
    n = len(x)
    y = np.zeros_like(x)
    wpad = np.zeros((n + D, x.shape[1]))      # w[n] = x[n] + g w[n-D] is stored at wpad[n + D]; y[n] = -g w[n] + w[n-D]
    for a in range(0, n, D):
        b = min(n, a + D)
        prev = wpad[a:b]
        wpad[a + D:b + D] = x[a:b] + g * prev
        y[a:b] = -g * wpad[a + D:b + D] + prev
    return y.astype(np.float32)
