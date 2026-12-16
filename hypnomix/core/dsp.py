"""Small, dependency-light DSP toolkit used by the engineer and studio tools.

Everything works on float64 arrays shaped (samples, channels); load and the meters also take float32. No GPL code:
filters are RBJ cookbook biquads, dynamics are feed-forward designs written here, loudness is pyloudnorm (MIT).
"""
from __future__ import annotations

import errno
import math
import os
from pathlib import Path

import numpy as np
import soundfile as sf

AUDIO_EXT = (".wav", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a")

# scipy.signal and pyloudnorm take most of a second to import, and every command (even `-h`) loads this module,
# so they are imported on first use. `dsp.butter`, `dsp.sosfilt` etc. still work for other modules (see __getattr__).
_LAZY = {"sosfilt": "scipy.signal", "butter": "scipy.signal", "resample_poly": "scipy.signal",
         "fftconvolve": "scipy.signal", "iirnotch": "scipy.signal", "tf2sos": "scipy.signal",
         "minimum_filter1d": "scipy.ndimage", "uniform_filter1d": "scipy.ndimage", "pyln": "pyloudnorm"}


def _sig():
    import scipy.signal
    return scipy.signal


def _ndi():
    import scipy.ndimage
    return scipy.ndimage


def _pyln():
    import pyloudnorm
    return pyloudnorm


def __getattr__(name):
    mod = _LAZY.get(name)
    if mod is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib
    m = importlib.import_module(mod)
    return m if name == "pyln" else getattr(m, name)


class AudioReadError(Exception):
    """A file could not be read as audio. The message is plain words fit to print as they are."""


# ---------------------------------------------------------------- I/O
MAX_CHANNELS = 5                       # the loudness meter (ITU-R BS.1770 weights) reads mono up to five channels


def broken_samples(y):
    """(how many samples are NaN or infinite, the frame of the first one or None). Cheap when there are none."""
    y = np.asarray(y)
    if y.dtype.kind == "f" and y.size:
        # one pass and no copy: a NaN or an infinity anywhere makes the sum NaN or infinite. (A sum that only
        # overflows is settled by the full look below.)
        with np.errstate(over="ignore", invalid="ignore"):
            if np.isfinite(y.sum()):
                return 0, None
    if np.isfinite(y).all():
        return 0, None
    bad = ~np.isfinite(y)
    return int(bad.sum()), int(np.flatnonzero(bad.any(axis=1) if bad.ndim > 1 else bad)[0])


FFMPEG_TIMEOUT = 1800                # a decode that takes longer than 30 minutes is stopped


def _float_dtype(dtype):
    dt = np.dtype(dtype)
    if dt not in (np.dtype(np.float64), np.dtype(np.float32)):
        raise ValueError(f"audio is read as float64 or float32, not {dt.name}")
    return dt


def load(path, sr=None, dtype=np.float64):
    """Read audio as float64 (n, ch). Resamples to `sr` if given. Falls back to ffmpeg for mp3/m4a.

    dtype=np.float32 reads (and resamples) in single precision from the start: half the memory, and no float64 copy of
    the whole file on the way (460 MB for a ten-minute stereo song). The default stays float64.

    A file HypnoMix cannot measure ends in an AudioReadError with one plain sentence (the commands print it, exit 2):
    no audio in it, more than five channels, no sample rate, or NaN / infinite samples (a plug-in that blew up while
    exporting). A tool that must REPORT such a file instead of refusing it (scan, preflight) reads it with read() and
    looks itself."""
    dt = _float_dtype(dtype)
    if sr is not None:
        try:
            whole = sr >= 0 and int(sr) == sr
        except (TypeError, ValueError, OverflowError):          # NaN, infinity, not a number at all
            whole = False
        if not whole:
            raise ValueError(f"sample rate must be a whole number of Hz, not {sr!r}")
        sr = int(sr)
    y, file_sr = read(path) if dt == np.float64 else read(path, dtype=dt)
    file_sr = int(file_sr)
    path = Path(path)
    if not len(y) or not y.shape[1]:
        raise AudioReadError(f"can't read '{path}' as audio: it has no audio in it (zero length); export it again")
    if file_sr <= 0:
        raise AudioReadError(f"can't read '{path}' as audio: it does not say what its sample rate is; export it again")
    if y.shape[1] > MAX_CHANNELS:
        raise AudioReadError(f"can't read '{path}' as audio: it has {y.shape[1]} channels and HypnoMix reads up to "
                             f"{MAX_CHANNELS}; export it as stereo or mono")
    n, first = broken_samples(y)
    if n:
        t = first / file_sr
        raise AudioReadError(f"can't read '{path}' as audio: it contains {n} broken sample{'s' if n != 1 else ''} "
                             f"(NaN or infinite, the first at {int(t // 60)}:{t % 60:05.2f}); export it again "
                             "from your DAW")
    if sr and sr != file_sr:
        g = math.gcd(sr, file_sr)
        y = _sig().resample_poly(y, sr // g, file_sr // g, axis=0)
        if y.dtype != dt:
            y = y.astype(dt)
        file_sr = sr
    return y, int(file_sr)


def read(path, dtype=np.float64):
    """The file as it is, float64 (n, ch) (float32 when asked) and its sample rate, with no checks on what is inside
    (see load)."""
    dt = _float_dtype(dtype).name
    path = Path(path)
    if not path.exists():
        raise AudioReadError(f"can't read '{path}' as audio: no such file")
    if path.is_dir():
        raise AudioReadError(f"can't read '{path}' as audio: it is a folder, not a file")
    try:
        with open(path, "rb"):
            pass
    except OSError as e:
        if isinstance(e, PermissionError) or e.errno in (errno.EACCES, errno.EPERM):
            raise AudioReadError(
                f"can't read '{path}' as audio: permission denied (on macOS, allow HypnoMix access to that folder "
                f"in System Settings -> Privacy & Security -> Files & Folders)"
            ) from e
        raise AudioReadError(f"can't read '{path}' as audio: {(e.strerror or str(e)).lower()}") from e
    try:
        y, file_sr = sf.read(str(path), always_2d=True, dtype=dt)
    except MemoryError as e:
        raise AudioReadError(f"can't read '{path}' as audio: it is too long to fit in this computer's memory") from e
    except Exception as first:
        import shutil, subprocess, tempfile
        if shutil.which("ffmpeg") is None:
            raise AudioReadError(f"can't read '{path}' as audio: not a format the built-in reader opens, "
                                 f"and ffmpeg (needed for the rest, such as mp3 and m4a) is not installed") from first
        td_env = os.environ.get("TMPDIR")
        tmp_base = None
        if td_env and not os.path.isdir(td_env):
            for cand in ("/tmp", os.environ.get("TEMP"), os.environ.get("TMP")):
                if cand and os.path.isdir(cand):
                    tmp_base = cand
                    break
        with tempfile.TemporaryDirectory(prefix="hypnomix-work-", dir=tmp_base) as td:
            tmp = Path(td) / "x.wav"
            try:
                from hypnomix.core import tools
                # -nostdin and no stdin at all: ffmpeg otherwise reads the keyboard (and swallows what was piped to
                # the command that called this)
                subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-i", str(path), "-c:a", "pcm_f32le",
                                str(tmp)], check=True, capture_output=True, stdin=subprocess.DEVNULL,
                               timeout=FFMPEG_TIMEOUT, **tools.no_window_kwargs())
                y, file_sr = sf.read(str(tmp), always_2d=True, dtype=dt)
            except subprocess.TimeoutExpired as e:
                raise AudioReadError(f"can't read '{path}' as audio: decoding it took longer than "
                                     f"{FFMPEG_TIMEOUT // 60} minutes, so it was stopped") from e
            except MemoryError as e:
                raise AudioReadError(f"can't read '{path}' as audio: it is too long to fit in this computer's "
                                     "memory") from e
            except Exception as e:
                raise AudioReadError(f"can't read '{path}' as audio: not an audio file HypnoMix can decode") from e
    return y, int(file_sr)


def save(path, y, sr, bits=24, dither=None):
    """Write audio. dither: None keeps the long-standing behaviour (TPDF on 16-bit, none on 24-bit);
    'tpdf', 'shaped' or 'off' choose it explicitly for any fixed-point export (16 or 24 bit)."""
    path = Path(path)
    if not np.all(np.isfinite(y)):
        bad = int(np.sum(~np.isfinite(y)))
        import sys
        print(f"warning: {bad} invalid samples (NaN/inf) zeroed while saving {path.name}", file=sys.stderr)
        y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
    path.parent.mkdir(parents=True, exist_ok=True)
    sub = {16: "PCM_16", 24: "PCM_24", 32: "FLOAT"}[bits]
    if dither is not None and bits in (16, 24):
        y = quantise(y, bits, dither)
    elif bits == 16:
        y = dither_tpdf(y, 16)
    sf.write(str(path), np.clip(y, -1, 1) if bits != 32 else y, sr, subtype=sub)
    return path


def dither_tpdf(y, bits):
    lsb = 1.0 / (2 ** (bits - 1))
    rng = np.random.default_rng(0)
    return y + (rng.random(y.shape) - rng.random(y.shape)) * lsb


def quantise(y, bits, kind="tpdf", seed=None):
    """Round to `bits` (16 or 24) with dither, so the rounding error becomes a steady, signal-free hiss instead of
    distortion on quiet fades and reverb tails.

    kind: 'tpdf'   triangular dither of ±1 LSB, flat spectrum (the standard choice);
          'shaped' the same dither inside a first-order error-feedback loop: the noise is pushed up toward the top
                   octave, where hearing is least sensitive (about 3 dB less noise below 5 kHz at 44.1 kHz, more above);
          'off'    plain rounding (only for files that will be processed again at higher resolution).
    Returns floats sitting exactly on the target grid; the change is a few LSBs at most."""
    lsb = 1.0 / (2 ** (bits - 1))
    rng = np.random.default_rng(seed)
    x = np.asarray(y, float) / lsb
    if kind == "off":
        q = np.round(x)
    elif kind == "tpdf":
        q = np.round(x + rng.random(x.shape) - rng.random(x.shape))
    elif kind == "shaped":
        # error feedback with E(z) = 1 - z^-1, computed in closed form: the running sum of the output is the
        # dithered rounding of the running sum of the input, so q = diff(round(cumsum(x) + d)).
        dc = np.round(x.mean(axis=0, keepdims=True))          # keep the running sum small (precision)
        d = rng.random(x.shape) - rng.random(x.shape)
        S = np.round(np.cumsum(x - dc, axis=0) + d)
        q = np.diff(S, axis=0, prepend=np.zeros((1,) + x.shape[1:])) + dc
    else:
        raise ValueError(f"unknown dither {kind!r} (tpdf, shaped, off)")
    return np.clip(q, -(2 ** (bits - 1)), 2 ** (bits - 1) - 1) * lsb


def stereo(y):
    return np.repeat(y, 2, axis=1) if y.shape[1] == 1 else y[:, :2]


def db(x):
    return 20 * np.log10(np.maximum(np.abs(x), 1e-12))


def undb(d):
    return 10 ** (np.asarray(d) / 20)


# ---------------------------------------------------------------- metering
def lufs(y, sr):
    if len(y) < int(0.4 * sr):
        return -70.0
    v = _pyln().Meter(sr).integrated_loudness(y)
    return float(v) if np.isfinite(v) else -70.0


_TP_N = 4096                         # frame length of the quick pass (samples)
_TP_PAD = 16                         # frame overlap either side; must cover the 4x filter's reach (ten samples)
_TP_BATCH = 32                       # channel-frames per FFT call: about half a megabyte, so the work stays in the cache
_TP_TOL = 1e-4                       # frames within 0.0009 dB of the quick pass's best are measured exactly
_TP_CAP = 16                         # ... up to this many, loudest first
_TP_KERNEL = []                      # [(spectra of the four phases, phase-0 gain, bound)] or [None], made on first use


def _abs_max(y):
    """max(|y|) without building |y| (a second copy of a whole song). NaN anywhere gives NaN, like np.max(np.abs(y))."""
    if y.dtype.kind != "f":
        return np.max(np.abs(y))
    return np.maximum(y.max(), -y.min())


def _tp_kernel():
    """What resample_poly(x, 4, 1) does, measured from the function itself (one impulse through it) so the quick pass
    in true_peak follows whatever filter this scipy uses. None when that filter reaches further than the frame overlap."""
    if not _TP_KERNEL:
        half = 64
        imp = np.zeros(2 * half)
        imp[half] = 1.0
        r = np.asarray(_sig().resample_poly(imp, 4, 1), dtype=np.float64).reshape(2 * half, 4)   # r[half + d, p]
        reach = np.flatnonzero(np.abs(r).max(axis=1) > 0)
        if not len(reach) or max(half - reach[0], reach[-1] - half) > _TP_PAD or not np.isfinite(r).all():
            _TP_KERNEL.append(None)
        else:
            c = np.zeros((4, _TP_N))
            d = np.arange(-_TP_PAD, _TP_PAD + 1)
            c[:, d % _TP_N] = r[half + d].T                   # out[4k + p] = sum over d of x[k - d] * c[p, d]
            import scipy.fft
            _TP_KERNEL.append((scipy.fft.rfft(c, axis=1).astype(np.complex64), float(r[half, 0]),
                               float(np.abs(r).sum(axis=0).max()) * (1 + 1e-9)))
    return _TP_KERNEL[0]


def _tp_exact(y, a, b, pad):
    """The largest 4x-oversampled |value| that belongs to samples a..b of y: resample_poly on that stretch with `pad`
    samples of extra either side, so every sum has the same terms as the whole-file one."""
    lo, hi = max(0, a - pad), min(len(y), b + pad)
    up = _sig().resample_poly(y[lo:hi], 4, 1, axis=0)[(a - lo) * 4:(b - lo) * 4]
    return float(_abs_max(up)) if up.size else 0.0


def _tp_fast(y, pad):
    """The 4x-oversampled peak (linear) of a long finite float buffer without oversampling all of it, or None when the
    buffer is not one this can do (NaN or infinite samples, an unusual scale): the caller then oversamples everything.

    1. The sample peak of every stretch (one pass, no copy). The filter cannot lift a stretch above its own peak
       times a fixed factor (the sum of the filter's absolute taps, about 2.24), so a stretch that far below the
       loudest sample is never looked at: the quiet parts of a song cost nothing.
    2. The rest gets a quick 4x pass in single precision (FFT, a frame at a time, loudest first), good to about
       0.000001 dB. It only has to say WHERE the peak is.
    3. The few frames within 0.0009 dB of the quick pass's best are oversampled exactly as before (resample_poly,
       double precision), and that is the number returned: the same bits as oversampling the whole file. If more than
       sixteen frames tie that closely (a steady test tone) the loudest sixteen are measured, and the answer is then
       within the quick pass's 0.000001 dB of the whole-file one."""
    kern = _tp_kernel()
    if kern is None:
        return None
    K, c0, bound = kern
    import scipy.fft
    N, ov = _TP_N, _TP_PAD
    hop = N - 2 * ov
    y2 = y[:, None] if y.ndim == 1 else y
    n, ch = y2.shape
    F = (n - N) // hop + 1                                  # frame f reads samples f*hop .. f*hop+N and answers for
    bp = np.empty(F + 1)                                    # f*hop+ov .. f*hop+N-ov; bp[f] is the peak of block f
    slab = max(1, (1 << 18) // (hop * ch))
    for f in range(0, F, slab):
        g = min(F, f + slab)
        r = y2[f * hop:g * hop].reshape(g - f, hop * ch)
        bp[f:g] = np.maximum(r.max(axis=1), -r.min(axis=1))
    bp[F] = _abs_max(y2[F * hop:])
    pk = float(bp.max())
    if pk == 0.0:
        return 0.0
    if not 1e-200 < pk < 1e200:                             # NaN, infinite, or a scale single precision cannot hold
        return None
    inv = 1.0 / pk
    nb = np.maximum(bp[:-1], bp[1:]) * inv                  # the loudest sample frame f can see (peak = 1.0)
    # the two ends, which no frame answers for, exactly
    best = max(_tp_exact(y, 0, ov, pad), _tp_exact(y, (F - 1) * hop + N - ov, n, pad))
    top = best * inv
    floor = c0 * (1 - 1e-9)                                 # the loudest sample itself comes out at c0 (about 1.0006)
    order = np.argsort(-nb, kind="stable")
    win = np.lib.stride_tricks.sliding_window_view(y2, N, axis=0)[::hop]         # (F, ch, N), no copy
    B = max(1, _TP_BATCH // ch)
    buf = np.empty((B, ch, N), dtype=np.float32)
    approx = np.zeros(F)
    i = 0
    while i < F:
        idx = order[i:i + B]
        if bound * nb[idx[0]] < max(floor, top * (1 - _TP_TOL)):
            break                                           # nothing left can reach the best so far
        idx = np.sort(idx)
        m = len(idx)
        np.multiply(win[idx], inv, out=buf[:m], casting="unsafe")
        v = buf[:m, :, ov:N - ov]
        a = c0 * np.maximum(v.max(axis=(1, 2)), -v.min(axis=(1, 2))).astype(np.float64)
        X = scipy.fft.rfft(buf[:m], axis=-1)
        for p in (1, 2, 3):
            u = scipy.fft.irfft(X * K[p], n=N, axis=-1)[:, :, ov:N - ov]
            np.maximum(a, u.max(axis=(1, 2)), out=a)
            np.maximum(a, -u.min(axis=(1, 2)), out=a)
        approx[idx] = a
        top = max(top, float(a.max()))
        i += m
    cand = np.flatnonzero(approx >= top * (1 - _TP_TOL))
    if len(cand) > _TP_CAP:
        cand = cand[np.argsort(-approx[cand], kind="stable")[:_TP_CAP]]
    for f in cand.tolist():
        best = max(best, _tp_exact(y, f * hop + ov, f * hop + N - ov, pad))
    return best


def true_peak(y, sr, chunk_s=None, pad=2048):
    """dBTP via 4x oversampling (ITU-R BS.1770 style). The answer is the whole-file one (resample_poly over all of it)
    without the cost: a ten-minute song used to need a 4x copy of itself (3.3 GB) or, in 20 s stretches, five to
    eight seconds.

    Up to 20 s the buffer is oversampled in one pass, as before. A longer one is screened first and only the frames
    that can hold the peak are oversampled (see _tp_fast), each with `pad` samples of extra either side so the filter's
    edges never make a peak (the 4x filter reaches ten samples). `chunk_s` given by hand asks for the plain pass
    instead: everything oversampled, that many seconds at a time; a buffer the screen cannot take (NaN or infinite
    samples in it) gets the same, 20 s at a time.

    Silence and an empty buffer give the floor, -240.0; a NaN or infinite sample anywhere gives NaN (in a long buffer
    the stretch that held it used to be left out without a word)."""
    y = np.asarray(y)
    if not y.size:
        return float(db(0.0))
    if sr >= 176400:
        return float(db(_abs_max(y)))
    n, c = len(y), max(1, int((20.0 if chunk_s is None else chunk_s) * sr))
    if n <= c + 2 * pad:
        return float(db(_abs_max(_sig().resample_poly(y, 4, 1, axis=0))))
    if chunk_s is None and y.ndim in (1, 2) and y.dtype in (np.float64, np.float32) and n >= 4 * _TP_N:
        lin = _tp_fast(y, max(int(pad), 4 * _TP_PAD))
        if lin is not None:
            return float(db(lin))
    best = 0.0
    for a in range(0, n, c):
        lo, hi = max(0, a - pad), min(n, a + c + pad)
        up = _sig().resample_poly(y[lo:hi], 4, 1, axis=0)
        v = float(_abs_max(up[(a - lo) * 4:(min(n, a + c) - lo) * 4]))
        if v != v:
            return float("nan")                             # max() would drop a NaN
        best = max(best, v)
    return float(db(best))


def sample_peak(y):
    return float(db(_abs_max(np.asarray(y))))


def rms_db(y):
    return float(10 * np.log10(np.mean(y ** 2) + 1e-20))


def block_rms_db(y, sr, block_s=0.05):
    n = max(1, int(block_s * sr))
    m = np.mean(y ** 2, axis=1) if y.ndim == 2 else y ** 2
    k = len(m) // n
    if k == 0:
        return np.array([10 * np.log10(m.mean() + 1e-20)])
    return 10 * np.log10(m[: k * n].reshape(k, n).mean(axis=1) + 1e-20)


def active_lufs(y, sr, rel_db=35, floor_db=-90):
    """Loudness only where the part is playing (skips the silence between phrases). Gated relative to
    the part's own loudest moments, so a quietly recorded clip is measured as well as a hot one.
    Returns -70.0 for silence."""
    n = int(0.4 * sr)
    if len(y) < n:
        y = np.pad(y, ((0, n - len(y)), (0, 0)))
    b = block_rms_db(y, sr, 0.4)
    if b.max() < floor_db:
        return -70.0
    keep = np.flatnonzero(b > b.max() - rel_db)
    seg = np.concatenate([y[i * n:(i + 1) * n] for i in keep])
    if len(seg) < n:
        seg = np.tile(seg, (int(np.ceil(n / max(1, len(seg)))) + 1, 1))[:n]
    v = _pyln().Meter(sr).integrated_loudness(seg)
    if not np.isfinite(v) or v < -70:                     # below the BS.1770 absolute gate: fall back to RMS
        v = rms_db(seg) - 0.7
    return float(v)


def noise_floor_db(y, sr):
    """10th percentile of 50 ms block RMS: what's left between the notes."""
    return float(np.percentile(block_rms_db(y, sr, 0.05), 10))


def band_energy(y, sr, edges, n=8192):
    m = y.mean(axis=1) if y.ndim == 2 else y
    if len(m) < n:
        m = np.pad(m, (0, n - len(m)))
    fr = np.lib.stride_tricks.sliding_window_view(m, n)[:: n // 2] * np.hanning(n)
    P = (np.abs(np.fft.rfft(fr, axis=1)) ** 2).mean(axis=0)
    f = np.fft.rfftfreq(n, 1 / sr)
    return np.array([P[(f >= lo) & (f < hi)].sum() for lo, hi in edges]), (f, P)


THIRD_OCT = [(c / 2 ** (1 / 6), c * 2 ** (1 / 6)) for c in 1000 * 2 ** (np.arange(-17, 14) / 3)]   # 20 Hz … 20 kHz


# ---------------------------------------------------------------- filters (RBJ cookbook)
def _biquad(b, a):
    b, a = np.asarray(b, float), np.asarray(a, float)
    return np.concatenate([b / a[0], a / a[0]])[None, :]


def peaking(f0, gain_db, q, sr):
    A, w = 10 ** (gain_db / 40), 2 * math.pi * f0 / sr
    al = math.sin(w) / (2 * q)
    return _biquad([1 + al * A, -2 * math.cos(w), 1 - al * A], [1 + al / A, -2 * math.cos(w), 1 - al / A])


def shelf(f0, gain_db, sr, high=False, s=1.0):
    A, w = 10 ** (gain_db / 40), 2 * math.pi * f0 / sr
    al = math.sin(w) / 2 * math.sqrt((A + 1 / A) * (1 / s - 1) + 2)
    c, sq = math.cos(w), 2 * math.sqrt(A) * al
    if high:
        b = [A * ((A + 1) + (A - 1) * c + sq), -2 * A * ((A - 1) + (A + 1) * c), A * ((A + 1) + (A - 1) * c - sq)]
        a = [(A + 1) - (A - 1) * c + sq, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - sq]
    else:
        b = [A * ((A + 1) - (A - 1) * c + sq), 2 * A * ((A - 1) - (A + 1) * c), A * ((A + 1) - (A - 1) * c - sq)]
        a = [(A + 1) + (A - 1) * c + sq, -2 * ((A - 1) + (A + 1) * c), (A + 1) + (A - 1) * c - sq]
    return _biquad(b, a)


def highpass(f0, sr, order=2):
    return _sig().butter(order, f0, "highpass", fs=sr, output="sos")


def lowpass(f0, sr, order=2):
    return _sig().butter(order, min(f0, sr * 0.45), "lowpass", fs=sr, output="sos")


def notch(f0, q, sr):
    b, a = _sig().iirnotch(f0, q, fs=sr)
    return _sig().tf2sos(b, a)


def filt(y, sos):
    return _sig().sosfilt(sos, y, axis=0)


class EQ:
    """A list of bands, written so it reads like an EQ Eight in your notes and can be rebuilt in Live."""
    def __init__(self):
        self.bands = []

    def add(self, kind, freq, gain=0.0, q=0.71, why=""):
        self.bands.append(dict(kind=kind, freq=round(float(freq), 1), gain=round(float(gain), 2), q=round(float(q), 2), why=why))
        return self

    def sos(self, sr):
        out = []
        for b in self.bands:
            k = b["kind"]
            if k == "highpass":
                out.append(highpass(b["freq"], sr, 2 if b["q"] <= 0.75 else 4))
            elif k == "lowpass":
                out.append(lowpass(b["freq"], sr))
            elif k == "bell":
                out.append(peaking(b["freq"], b["gain"], b["q"], sr))
            elif k == "lowshelf":
                out.append(shelf(b["freq"], b["gain"], sr, high=False))
            elif k == "highshelf":
                out.append(shelf(b["freq"], b["gain"], sr, high=True))
            elif k == "notch":
                out.append(notch(b["freq"], b["q"], sr))
        return np.vstack(out) if out else None

    def apply(self, y, sr):
        s = self.sos(sr)
        return filt(y, s) if s is not None else y


def bez_eq4(
    y,
    sr,
    high=0.5,
    hmid=0.5,
    lmid=0.5,
    bass=0.5,
    high_f=0.5,
    hmid_f=0.5,
    lmid_f=0.5,
    bass_f=0.5,
):
    """Zero-latency 4-band Bezier-spline tone-shaping EQ (MIT port of Airwindows BezEQ4).

    Copyright (c) Airwindows (Chris Johnson), MIT license.
    Complements surgical biquad `EQ` with broad, phase-gentle Bezier crossover curves.
    All band gains (`high`, `hmid`, `lmid`, `bass`) and crossover positions (`*_f`) are
    normalized to [0.0, 1.0], with 0.5 as unity / neutral center.
    """
    arr = np.asarray(y, dtype=np.float64)
    if arr.size == 0:
        return arr.copy()
    a = min(1.0, max(0.0, float(high)))
    b = min(1.0, max(0.0, float(hmid)))
    c = min(1.0, max(0.0, float(lmid)))
    d = min(1.0, max(0.0, float(bass)))
    e = min(1.0, max(0.0, float(high_f)))
    f = min(1.0, max(0.0, float(hmid_f)))
    g = min(1.0, max(0.0, float(lmid_f)))
    h = min(1.0, max(0.0, float(bass_f)))

    # Unity fast-path: neutral gains pass signal cleanly without unnecessary work.
    if abs(a - 0.5) < 1e-6 and abs(b - 0.5) < 1e-6 and abs(c - 0.5) < 1e-6 and abs(d - 0.5) < 1e-6:
        return arr.copy()

    mono = arr.ndim == 1
    if mono:
        L = arr.tolist()
        R = None
    elif arr.ndim == 2 and arr.shape[1] >= 2:
        L = arr[:, 0].tolist()
        R = arr[:, 1].tolist()
    elif arr.ndim == 2 and arr.shape[1] == 1:
        L = arr[:, 0].tolist()
        R = None
    else:
        raise ValueError(f"bez_eq4 expects 1D or 2D audio, got shape {arr.shape}")

    overallscale = max(1e-6, float(sr) / 44100.0)
    high_gain = ((a + 0.5) ** 3 + 2.0) * 0.3333333
    hmid_gain = ((b + 0.5) ** 3 + 2.0) * 0.3333333
    lmid_gain = ((c + 0.5) ** 3 + 2.0) * 0.3333333
    bass_gain = ((d + 0.5) ** 3 + 2.0) * 0.3333333

    treble_ref = e - 0.3
    highmid_ref = f - 0.5
    lowmid_ref = g - 0.7
    bass_ref = h - 0.9

    hm_derez = (0.75 + treble_ref * 0.25) / overallscale
    lm_derez = (0.25 + bass_ref * 0.25) / overallscale
    m_derez = ((0.75 + treble_ref * 0.25) + (0.25 + bass_ref * 0.25) + highmid_ref + lowmid_ref) * 0.25 / overallscale
    if hm_derez > 1.0:
        hm_derez = 1.0
    if m_derez > 1.0:
        m_derez = 1.0
    if lm_derez > 1.0:
        lm_derez = 1.0

    def _quant(dr):
        stepped = 999999 if dr <= 0.000001 else max(1, int(1.0 / dr))
        qdr = 0.99999999 / stepped
        trim = 1.0 - (qdr * (stepped / (stepped + 1.0)))
        return qdr, trim

    hm_derez, hm_trim = _quant(hm_derez)
    m_derez, m_trim = _quant(m_derez)
    lm_derez, lm_trim = _quant(lm_derez)

    high_q = 0.84 + (highmid_ref - treble_ref) * 0.1666666
    mid_q = 0.84 + (lowmid_ref - highmid_ref) * 0.1666666
    low_q = 0.84 + (bass_ref - lowmid_ref) * 0.1666666

    hm_scale = 0.5 - (hm_derez * 0.082)
    m_scale = 0.5 - (m_derez * 0.082)
    lm_scale = 0.5 - (lm_derez * 0.082)

    def _run_channel(samples):
        n = len(samples)
        out = [0.0] * n
        # 3 cascaded poles per channel
        hm_a = [0.0, 0.0, 0.0]
        hm_b = [0.0, 0.0, 0.0]
        hm_c = [0.0, 0.0, 0.0]
        hm_d = [0.0, 0.0, 0.0]
        hm_cy = [0.0, 0.0, 0.0]
        m_a = [0.0, 0.0, 0.0]
        m_b = [0.0, 0.0, 0.0]
        m_c = [0.0, 0.0, 0.0]
        m_d = [0.0, 0.0, 0.0]
        m_cy = [0.0, 0.0, 0.0]
        lm_a = [0.0, 0.0, 0.0]
        lm_b = [0.0, 0.0, 0.0]
        lm_c = [0.0, 0.0, 0.0]
        lm_d = [0.0, 0.0, 0.0]
        lm_cy = [0.0, 0.0, 0.0]

        for i in range(n):
            s = samples[i]
            for p in range(3):
                high_s = s
                cy = hm_cy[p] + hm_derez
                ha = hm_a[p] + high_s * hm_derez
                if cy > hm_trim:
                    hm_d[p] = hm_c[p]
                    hm_c[p] = hm_b[p]
                    hm_b[p] = ha * hm_scale
                    ha = 0.0
                    cy = 0.0
                hm_a[p] = ha
                hm_cy[p] = cy
                omx = 1.0 - cy
                hmid_s = (hm_c[p] + hm_d[p] * omx * omx + hm_c[p] * 2.0 * omx * cy + hm_b[p] * cy * cy) * high_q
                high_s -= hmid_s

                cy = m_cy[p] + m_derez
                ma = m_a[p] + hmid_s * m_derez
                if cy > m_trim:
                    m_d[p] = m_c[p]
                    m_c[p] = m_b[p]
                    m_b[p] = ma * m_scale
                    ma = 0.0
                    cy = 0.0
                m_a[p] = ma
                m_cy[p] = cy
                omx = 1.0 - cy
                lmid_s = (m_c[p] + m_d[p] * omx * omx + m_c[p] * 2.0 * omx * cy + m_b[p] * cy * cy) * mid_q
                hmid_s -= lmid_s

                cy = lm_cy[p] + lm_derez
                la = lm_a[p] + lmid_s * lm_derez
                if cy > lm_trim:
                    lm_d[p] = lm_c[p]
                    lm_c[p] = lm_b[p]
                    lm_b[p] = la * lm_scale
                    la = 0.0
                    cy = 0.0
                lm_a[p] = la
                lm_cy[p] = cy
                omx = 1.0 - cy
                bass_s = (lm_c[p] + lm_d[p] * omx * omx + lm_c[p] * 2.0 * omx * cy + lm_b[p] * cy * cy) * low_q
                lmid_s -= bass_s

                s = high_s * high_gain + hmid_s * hmid_gain + lmid_s * lmid_gain + bass_s * bass_gain
            out[i] = s
        return out

    out_l = _run_channel(L)
    if R is None:
        res = np.asarray(out_l, dtype=np.float64)
        return res if mono else res[:, None]
    out_r = _run_channel(R)
    res = np.column_stack((out_l, out_r))
    if arr.shape[1] > 2:
        res = np.concatenate((res, arr[:, 2:]), axis=1)
    return res


# ---------------------------------------------------------------- dynamics
def _smooth_db(target_db, sr, attack_ms, release_ms, block):
    """Attack/release smoothing of a gain-reduction curve (dB, <= 0) at block rate, then back to samples."""
    n = len(target_db)
    k = max(1, n // block)
    t = target_db[: k * block].reshape(k, block).min(axis=1)
    if k * block < n:
        t = np.append(t, target_db[k * block:].min())
    fs_b = sr / block
    a_att = math.exp(-1 / max(1e-6, attack_ms / 1000 * fs_b))
    a_rel = math.exp(-1 / max(1e-6, release_ms / 1000 * fs_b))
    g = np.empty_like(t)
    s = 0.0
    if t.dtype == np.float64:
        # the same arithmetic on plain Python floats (IEEE doubles, the same operations in the same order, so the
        # same bits), without numpy's per-element cost: several times faster. Other dtypes keep the loop below
        # (numpy scalars of a narrower type round at every step, so they must not be widened).
        out = []
        add = out.append
        pa, pr = ((1 - a_att) * t).tolist(), ((1 - a_rel) * t).tolist()        # the products that do not depend on s
        for x, ya, yr in zip(t.tolist(), pa, pr):
            s = a_att * s + ya if x < s else a_rel * s + yr
            add(s)
        g[:] = out
    else:
        for i, x in enumerate(t):                   # block-rate loop: ~1k iterations per second of audio
            s = a_att * s + (1 - a_att) * x if x < s else a_rel * s + (1 - a_rel) * x
            g[i] = s
    xs = (np.arange(len(g)) + 0.5) * block
    return np.interp(np.arange(n), xs, g)


def compress(y, sr, threshold_db=-18, ratio=3.0, attack_ms=10, release_ms=120, knee_db=6, makeup_db=0.0,
             sidechain=None, detector="peak", block=32):
    """Feed-forward compressor, stereo-linked. Returns (out, gain_reduction_db_curve)."""
    if not np.all(np.isfinite(y)):
        y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
    if sidechain is not None and not np.all(np.isfinite(sidechain)):
        sidechain = np.nan_to_num(sidechain, nan=0.0, posinf=0.0, neginf=0.0)
    sc = y if sidechain is None else sidechain
    if detector == "rms":
        # running averages drift slightly negative over millions of samples of silence: clamp before the log
        lvl = 10 * np.log10(np.maximum(_ndi().uniform_filter1d(np.max(sc ** 2, axis=1), int(0.01 * sr) or 1), 0) + 1e-20)
    else:
        lvl = db(np.max(np.abs(sc), axis=1))
    over = lvl - threshold_db
    gr = np.where(over <= -knee_db / 2, 0.0,
                  np.where(over >= knee_db / 2, -(over) * (1 - 1 / ratio),
                           -((over + knee_db / 2) ** 2) / (2 * max(knee_db, 1e-6)) * (1 - 1 / ratio)))
    g = _smooth_db(gr, sr, attack_ms, release_ms, block)
    return y * undb(g + makeup_db)[:, None], g


def threshold_for_gr(y, sr, target_gr_db, ratio, attack_ms=10, release_ms=120, knee_db=6, detector="peak", block=32):
    """Find the threshold that gives about `target_gr_db` of average gain reduction while the stem plays."""
    if not np.all(np.isfinite(y)):
        y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
    lvl = db(np.max(np.abs(y), axis=1))
    active = lvl > lvl.max() - 40
    lo, hi = lvl.max() - 40, lvl.max()
    for _ in range(14):
        mid = (lo + hi) / 2
        _, g = compress(y, sr, mid, ratio, attack_ms, release_ms, knee_db, detector=detector, block=block)
        avg = -np.mean(g[active]) if active.any() else 0
        if avg > target_gr_db:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def limit(y, sr, ceiling_dbtp=-1.0, lookahead_ms=5.0, release_ms=80.0):
    """Look-ahead brickwall limiter on true peaks (4x oversampled detection). Returns (out, gr_db)."""
    y = np.asarray(y, dtype=np.float64)
    n = len(y)
    if n == 0:
        return y.copy(), np.zeros(0, dtype=np.float64)
    if not np.all(np.isfinite(y)):
        y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
    L = max(1, int(lookahead_ms / 1000 * sr))
    ceil = undb(ceiling_dbtp - 0.15)                               # small margin for inter-sample peaks
    chunk_n, pad = int(20.0 * sr), 2048
    if sr >= 176400:
        pk = np.max(np.abs(y), axis=1)
    elif n <= chunk_n + 2 * pad:
        up = np.max(np.abs(_sig().resample_poly(y, 4, 1, axis=0)), axis=1)
        pk = up[: (len(up) // 4) * 4].reshape(-1, 4).max(axis=1)
        pk = np.pad(pk, (0, n - len(pk)), mode="edge") if len(pk) < n else pk[:n]
        pk = np.maximum(pk, np.max(np.abs(y), axis=1))
    else:
        # Chunked 4x true-peak detection (matches true_peak()): keeps peak RAM small on full songs.
        pk = np.empty(n, dtype=np.float64)
        for a in range(0, n, chunk_n):
            b = min(n, a + chunk_n)
            lo, hi = max(0, a - pad), min(n, b + pad)
            up = np.max(np.abs(_sig().resample_poly(y[lo:hi], 4, 1, axis=0)), axis=1)
            seg = up[(a - lo) * 4:(b - lo) * 4]
            m = len(seg) // 4
            p_seg = seg[: m * 4].reshape(m, 4).max(axis=1)
            if m < (b - a):
                p_seg = np.pad(p_seg, (0, (b - a) - m), mode="edge")
            pk[a:b] = np.maximum(p_seg, np.max(np.abs(y[a:b]), axis=1))
    req = db(np.minimum(1.0, ceil / np.maximum(pk, 1e-12)))      # dB gain needed per sample (<= 0)
    # h[k] = min(req[k … k+L]): forward-looking hold, so the gain is already down when the peak arrives
    h = _ndi().minimum_filter1d(req, size=L + 1, origin=-(L // 2) if L > 1 else 0, mode="nearest")
    # release: gain may rise by at most r dB per sample  ->  g[n] = min_k (h[k] + r (n-k))
    r = 20 * math.log10(math.e) / max(1, release_ms / 1000 * sr) * 1.0
    idx = np.arange(len(h))
    g = r * idx + np.minimum.accumulate(h - r * idx)
    g = np.minimum(g, 0.0)
    # trailing average over L+1 samples keeps g <= req (every window value is <= req at its end)
    c = np.cumsum(np.concatenate([[0.0], g]))
    lo = np.maximum(0, idx - L)
    g = (c[idx + 1] - c[lo]) / (idx + 1 - lo)
    out = y * undb(g)[:, None]
    # safety: anything still over the ceiling (rare inter-sample case) is trimmed by a final gain step
    tp = true_peak(out, sr)
    if tp > ceiling_dbtp:
        out *= undb(ceiling_dbtp - tp - 0.02)
    return out, g


def deess(y, sr, freq=6500, threshold_db=-30, ratio=4, max_gr_db=8):
    """Split-band de-esser: compresses only the band above `freq`, triggered by 5–10 kHz energy.

    The high band is split off with a zero-phase filter, so `y - hp` really is the rest of the sound and turning
    `hp` down can only turn the S band down. (With an ordinary filter the two halves are out of phase around the
    crossover and the "de-essed" band came out up to 3-4 dB LOUDER.)"""
    if not np.all(np.isfinite(y)):
        y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
    from scipy.signal import sosfiltfilt
    hp = sosfiltfilt(highpass(freq * 0.75, sr, 4), y, axis=0)
    sc = filt(y, _sig().butter(4, [freq * 0.8, min(freq * 1.6, sr * 0.45)], "bandpass", fs=sr, output="sos"))
    _, g = compress(hp, sr, threshold_db, ratio, 1, 60, 4, sidechain=sc, block=16)
    g = np.maximum(g, -max_gr_db)
    return (y - hp) + hp * undb(g)[:, None], g


_SAT_OS_FILT: dict[int, np.ndarray] = {}


def _sat_os_filter(factor: int) -> np.ndarray:
    h = _SAT_OS_FILT.get(factor)
    if h is None:
        ntaps = 120 * factor + 1
        h = _sig().firwin(ntaps, 0.95 / factor, window=("kaiser", 10.0))[:, None]
        _SAT_OS_FILT[factor] = h
    return h


def saturate(y, drive_db=3.0, mix=1.0, oversample=4, block=1 << 18, context=512):
    """tanh soft saturation, level-compensated and oversampled to suppress aliasing."""
    y = np.asarray(y, dtype=np.float64)
    if not y.size:
        return y.copy()
    if not np.all(np.isfinite(y)):
        y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
    mix = float(mix)
    if mix <= 0.0:
        return y.copy()
    d = float(undb(drive_db))
    inv = 1.0 / math.tanh(d) if abs(d) > 1e-9 else 1.0
    if oversample is True:
        osf = 4
    elif oversample:
        osf = int(oversample)
    else:
        osf = 1
    if osf > 1 and len(y) >= 16:
        was_1d = y.ndim == 1
        y2 = y[:, None] if was_1d else y
        h = _sat_os_filter(osf)
        oaconvolve = _sig().oaconvolve
        n = len(y2)
        blk = max(1, min(int(block), (1 << 20) // osf))
        ctx = max(int(context), (len(h) // (2 * osf)) + 64)
        wet = np.empty_like(y2)
        for a in range(0, n, blk):
            b = min(n, a + blk)
            lo, hi = max(0, a - ctx), min(n, b + ctx)
            seg = np.ascontiguousarray(y2[lo:hi], dtype=np.float64)
            up = np.zeros((osf * len(seg), seg.shape[1]), dtype=np.float64)
            up[::osf] = float(osf) * seg
            up = oaconvolve(up, h, axes=0, mode="same")
            np.multiply(up, d, out=up)
            np.tanh(up, out=up)
            np.multiply(up, inv, out=up)
            dn = oaconvolve(up, h, axes=0, mode="same")[::osf]
            wet[a:b] = dn[a - lo:a - lo + (b - a)]
        if was_1d:
            wet = wet[:, 0]
    else:
        wet = np.tanh(y * d) * inv
    if mix >= 1.0:
        return wet
    return y * (1.0 - mix) + wet * mix


# ---------------------------------------------------------------- space
def reverb_ir(sr, decay_s=1.8, predelay_ms=20, damp_hz=6000, seed=1):
    """Stereo algorithmic-style IR: decorrelated noise, exponential decay, darker as it decays."""
    n = int(sr * decay_s * 1.2)
    rng = np.random.default_rng(seed)
    t = np.arange(n) / sr
    env = np.exp(-6.9 * t / decay_s)                                # -60 dB at decay_s
    ir = rng.standard_normal((n, 2)) * env[:, None]
    ir = filt(ir, lowpass(damp_hz, sr, 1))
    ir = filt(ir, highpass(180, sr, 2))
    ir[: int(0.004 * sr)] *= np.linspace(0, 1, int(0.004 * sr))[:, None]
    ir = np.concatenate([np.zeros((int(predelay_ms / 1000 * sr), 2)), ir])
    return ir / np.sqrt((ir ** 2).sum(axis=0, keepdims=True))


def convolve(y, ir):
    y = stereo(y)
    out = np.stack([_sig().fftconvolve(y[:, c], ir[:, c])[: len(y)] for c in range(2)], axis=1)
    return out


# ---------------------------------------------------------------- stereo
def pan(y, p):
    """Equal-power pan of mono (or balance of stereo), p in -1 … 1."""
    th = (p + 1) * math.pi / 4
    if y.shape[1] == 1:
        return np.hstack([y * math.cos(th), y * math.sin(th)])
    gl, gr = math.cos(th) * math.sqrt(2), math.sin(th) * math.sqrt(2)
    return np.hstack([y[:, :1] * min(1, gl), y[:, 1:2] * min(1, gr)])


def mono_below(y, sr, freq=120):
    """Make everything below `freq` mono (tight, centred low end that survives vinyl, clubs and phones)."""
    if y.shape[1] < 2:
        return y
    from scipy.signal import sosfiltfilt
    lp = sosfiltfilt(lowpass(freq, sr, 2), y, axis=0)          # zero-phase, so the cancellation is exact
    side_lo = (lp[:, 0] - lp[:, 1]) / 2
    out = y.copy()
    out[:, 0] -= side_lo
    out[:, 1] += side_lo
    return out


def width(y, amount=1.0):
    if y.shape[1] < 2:
        return y
    m, s = (y[:, 0] + y[:, 1]) / 2, (y[:, 0] - y[:, 1]) / 2 * amount
    return np.stack([m + s, m - s], axis=1)


def correlation(y, sr=None, below=None):
    if y.shape[1] < 2:
        return 1.0
    if below and sr:
        y = filt(y, lowpass(below, sr, 4))
    a, b = y[:, 0], y[:, 1]
    if np.std(a) < 1e-9 or np.std(b) < 1e-9:
        return 1.0
    return float(np.corrcoef(a, b)[0, 1])


# ---------------------------------------------------------------- matching EQ
def matching_fir(src, ref, sr, max_db=3.0, smooth_oct=1 / 2, ntaps=4097):
    """Linear-phase FIR that nudges src's tonal balance toward ref's (loudness removed, moves capped)."""
    from scipy.signal import firwin2
    _, (f, Ps) = band_energy(src, sr, [(20, 20000)])
    _, (_, Pr) = band_energy(ref, sr, [(20, 20000)])
    band = (f > 20) & (f < 20000)
    Ps, Pr = Ps / Ps[band].sum(), Pr / Pr[band].sum()
    diff = 10 * np.log10((Pr + 1e-20) / (Ps + 1e-20))
    # smooth on a log-frequency axis
    lf = np.log2(np.maximum(f, 1))
    sm = np.zeros_like(diff)
    for i in np.flatnonzero(band):
        w = np.abs(lf - lf[i]) <= smooth_oct / 2
        sm[i] = np.mean(diff[w & band])
    sm = np.clip(sm - np.median(sm[(f > 200) & (f < 5000)]), -max_db, max_db)
    sm[~band] = sm[band][0] * (f[~band] < 20) + sm[band][-1] * (f[~band] >= 20000)
    pts = np.unique(np.concatenate([[0], np.geomspace(20, sr / 2 * 0.999, 200), [sr / 2]]))
    gains = undb(np.interp(pts, f, sm))
    return firwin2(ntaps, pts, gains, fs=sr), (f, sm)


def apply_fir(y, h):
    d = (len(h) - 1) // 2
    return np.stack([_sig().fftconvolve(y[:, c], h)[d:d + len(y)] for c in range(y.shape[1])], axis=1)
