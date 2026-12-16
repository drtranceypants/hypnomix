"""HypnoMix's own models of Live's stock devices, for offline previews (`hypnomix ab`, `plugrender`): EQ Eight, Gate,
Saturator, Delay and Reverb. They sit beside the models of Compressor, Glue Compressor, Utility and Limiter in
`plugrender.run_stock`.

They are MODELS, not Live: the filter shapes are the standard ones (RBJ bell and shelves, Butterworth cuts), so the
curve lands where the settings say, but Live's own filters differ in small ways near the band edges; Gate's detector
is a simple peak follower; Saturator, Delay and Reverb are simple approximations (shaped drive, filtered feedback
delay, and a filtered noise tail). Good for hearing what a settings change does, not for judging the final sound.
What is not modelled is said so, and the device is then left out of the render instead of guessed:
  EQ Eight   L/R and M/S modes (only plain stereo is modelled), a band with a changing gain curve (an envelope on it
             plays as the saved value)
  Gate       flipped mode, sidechain on, the look-ahead choice
  Saturator  curves other than Analog Clip, Soft Sine and Digital Clip; the Color filter and output Soft Clip
  Delay      ping-pong, modulation and pitch-repitch transitions are not modelled
  Reverb     approximated as a filtered exponential noise tail (decay, pre-delay, input band low/high cut, dry/wet);
             early reflections, diffusion, size, chorus and freeze are not modelled
"""
import numpy as np
from scipy.signal import butter, fftconvolve, lfilter, sosfilt, sosfilt_zi


NO_MODEL = "no model:"


def _man(d, name, default=None):
    e = d.find(f"./{name}/Manual")
    if e is None or e.get("Value") is None:
        return default
    v = e.get("Value")
    if v in ("true", "false"):
        return v == "true"
    try:
        x = float(v)
    except ValueError:
        return default
    # "nan" and "inf" read as numbers but are not settings: one of them in a filter turns the whole preview into
    # silence or a crash, so a damaged value counts as the device's default
    return x if np.isfinite(x) else default


# ---------------------------------------------------------------- EQ Eight
def _biquad(mode, sr, f, gain_db, q):
    """(b, a) for a bell (3), shelves (2, 5) or notch (4); RBJ's cookbook."""
    f = float(np.clip(f, 10.0, 0.49 * sr))
    w0 = 2 * np.pi * f / sr
    cw, sw = np.cos(w0), np.sin(w0)
    q = max(float(q), 0.1)
    A = 10 ** (gain_db / 40)
    al = sw / (2 * q)
    if mode == 3:
        b = [1 + al * A, -2 * cw, 1 - al * A]
        a = [1 + al / A, -2 * cw, 1 - al / A]
    elif mode == 4:
        b = [1, -2 * cw, 1]
        a = [1 + al, -2 * cw, 1 - al]
    else:
        t = 2 * np.sqrt(A) * al
        if mode == 2:
            b = [A * ((A + 1) - (A - 1) * cw + t), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - t)]
            a = [(A + 1) + (A - 1) * cw + t, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - t]
        else:
            b = [A * ((A + 1) + (A - 1) * cw + t), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - t)]
            a = [(A + 1) - (A - 1) * cw + t, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - t]
    return np.array(b) / a[0], np.array(a) / a[0]


def eq8_bands(d):
    """[(on, mode, freq, gain dB, q)] of band A of every one of the 8 bands, gains already scaled by the device's
    own Scale and shifted by nothing else (the global gain is applied after)."""
    scale = _man(d, "Scale", 1.0) or 1.0
    out = []
    for i in range(8):
        b = d.find(f"./Bands.{i}/ParameterA")
        if b is None:
            continue
        out.append((bool(_man(b, "IsOn", False)), int(_man(b, "Mode", 3)), float(_man(b, "Freq", 1000.0)),
                    float(_man(b, "Gain", 0.0)) * scale, float(_man(b, "Q", 0.71))))
    return out


def eq8(y, sr, d):
    """EQ Eight on y (n, 2). Returns (y, note or None); a note starting 'no model:' means nothing was done."""
    mode = d.find("./Mode")
    try:
        plain = mode is None or int(float(mode.get("Value", "0"))) == 0
    except (TypeError, ValueError, OverflowError):
        plain = False                   # a mode that cannot be read is not modelled (nothing is guessed)
    if not plain:
        return y, f"{NO_MODEL} EQ Eight is in L/R or M/S mode (only plain stereo is modelled)"
    out = np.array(y, dtype=float, copy=True)
    for on, m, f, g, q in eq8_bands(d):
        if not on:
            continue
        if m in (0, 1, 6, 7):
            order = 8 if m in (0, 7) else 2
            kind = "high" if m in (0, 1) else "low"
            f_ = float(np.clip(f, 10.0, 0.49 * sr))
            sos = butter(order, f_, btype=kind, fs=sr, output="sos")
            out = sosfilt(sos, out, axis=0)
        elif abs(g) > 1e-3 or m == 4:
            b, a = _biquad(m, sr, f, g, q)
            out = lfilter(b, a, out, axis=0)
    gg = _man(d, "GlobalGain", 0.0) or 0.0
    return out * 10 ** (gg / 20), None


# ---------------------------------------------------------------- Gate
def gate(y, sr, d):
    """Gate on y (n, 2): a peak follower with a threshold, a return (hysteresis) and hold, then attack / release
    smoothing down to the floor. Returns (y, note or None)."""
    if _man(d, "FlipMode", False):
        return y, f"{NO_MODEL} Gate is in flip mode"
    sc = d.find("./SideChain/OnOff/Manual")
    if sc is not None and sc.get("Value") == "true":
        return y, f"{NO_MODEL} Gate listens to a sidechain"
    thr = 20 * np.log10(max(_man(d, "Threshold", 0.001), 1e-9))
    ret = max(_man(d, "Return", 0.0), 0.0)
    atk, hold, rel = (max(_man(d, k, v), 0.1) for k, v in (("Attack", 1.0), ("Hold", 10.0), ("Release", 50.0)))
    floor = 10 ** (min(_man(d, "Gain", -40.0), 0.0) / 20)
    hop = max(1, int(sr * 0.001))                               # 1 ms steps
    n = len(y) // hop
    if n < 2:
        return y, None
    e = np.abs(y[: n * hop]).max(axis=1).reshape(n, hop).max(axis=1)
    e_db = 20 * np.log10(e + 1e-9)
    open_, held, state = False, 0, np.empty(n)
    hold_n = int(hold)
    for i in range(n):
        if e_db[i] > thr:
            open_, held = True, hold_n
        elif open_ and e_db[i] < thr - ret:
            if held > 0:
                held -= 1
            else:
                open_ = False
        elif open_:
            held = hold_n
        state[i] = 1.0 if open_ else 0.0
    up, dn = 1 - np.exp(-1.0 / atk), 1 - np.exp(-1.0 / rel)
    g = np.empty(n)
    cur = floor + (1 - floor) * state[0]
    for i in range(n):
        t = floor + (1 - floor) * state[i]
        cur += (up if t > cur else dn) * (t - cur)
        g[i] = cur
    gain = np.interp(np.arange(len(y)), np.arange(n) * hop + hop / 2, g)
    return y * gain[:, None], "its look-ahead is not modelled"


# ---------------------------------------------------------------- Saturator
def saturator(y, sr, d, live_major=None):
    """Saturator on y (n, 2): drive, the three curves HypnoMix Saturator has (Analog Clip, Soft Sine, Digital Clip as
    Hard Clip), output and dry/wet. Type numbers follow the set's Live version (Live 12 added Bass Shaper at 2); any
    other curve is not modelled. Returns (y, note)."""
    from hypnomix.project.als_devices import SAT_TYPES_12, SAT_TYPES_OLD
    typ = int(_man(d, "Type", 0) or 0)
    name = (SAT_TYPES_12 if (live_major or 0) >= 12 else SAT_TYPES_OLD).get(typ)
    if name not in ("Analog Clip", "Soft Sine", "Digital Clip"):
        return y, f"{NO_MODEL} Saturator's curve ({name or f'number {typ}'}) is not modelled"
    drive_db = float(_man(d, "PreDrive", 0.0) or 0.0)
    out_db = float(_man(d, "PostDrive", 0.0) or 0.0)
    wet = float(np.clip(_man(d, "DryWet", 1.0), 0.0, 1.0))
    x = np.asarray(y, dtype=float) * (10.0 ** (drive_db / 20.0))
    if name == "Soft Sine":
        shaped = np.sin(np.clip(x, -np.pi / 2, np.pi / 2))
    elif name == "Digital Clip":
        shaped = np.clip(x, -1.0, 1.0)
    else:
        shaped = np.tanh(x)
    shaped = shaped * (10.0 ** (out_db / 20.0))
    out = (1.0 - wet) * np.asarray(y, dtype=float) + wet * shaped
    left = [w for w, on in (("Color filter", bool(_man(d, "ColorOn", False))),
                            ("output Soft Clip", float(_man(d, "PostClip", 0.0) or 0.0) > 0.5)) if on]
    return out, "approximate Saturator model" + (f" ({' and '.join(left)} not modelled)" if left else "")


# ---------------------------------------------------------------- Delay
_DELAY_SIXTEENTHS = (1, 2, 3, 4, 5, 6, 8, 16)


def _delay_time_s(d, side, spb):
    synced = bool(_man(d, f"DelayLine_Sync{side}", True))
    if synced:
        idx = int(_man(d, f"DelayLine_SyncedSixteenth{side}", 2) or 0)
        idx = min(max(idx, 0), len(_DELAY_SIXTEENTHS) - 1)
        return _DELAY_SIXTEENTHS[idx] * (spb / 4.0)
    t = float(_man(d, f"DelayLine_Time{side}", 0.25) or 0.25)
    return t / 1000.0 if t >= 10.0 else t


def delay(y, sr, d, spb=0.5):
    """Delay on y (n, 2): time in synced 16ths or ms/s, feedback, optional bandpass filter, and dry/wet.
    Returns (y, note)."""
    x = np.asarray(y, dtype=float)
    n = len(x)
    if n < 2:
        return x, "approximate Delay model"
    link = bool(_man(d, "DelayLine_Link", True))
    t_l = _delay_time_s(d, "L", spb)
    t_r = t_l if link else _delay_time_s(d, "R", spb)
    fb = float(np.clip(_man(d, "Feedback", 0.5), 0.0, 0.95))
    wet = float(np.clip(_man(d, "DryWet", 0.5), 0.0, 1.0))
    filt_sos = None
    if bool(_man(d, "Filter_On", False)):
        fc = float(np.clip(_man(d, "Filter_Frequency", 1000.0), 40.0, 0.45 * sr))
        bw = max(float(_man(d, "Filter_Bandwidth", 4.0) or 4.0), 0.25)
        lo = float(np.clip(fc / (2.0 ** (bw / 2.0)), 20.0, 0.44 * sr))
        hi = float(np.clip(fc * (2.0 ** (bw / 2.0)), lo * 1.1, 0.48 * sr))
        filt_sos = butter(2, [lo, hi], btype="bandpass", fs=sr, output="sos")
    out = np.empty_like(x)
    for ch, t_s in ((0, t_l), (1, t_r)):
        ds = max(1, int(round(t_s * sr)))
        wet_ch = np.zeros(n, dtype=float)
        zi = sosfilt_zi(filt_sos) * 0.0 if filt_sos is not None else None
        for start in range(ds, n, ds):
            end = min(start + ds, n)
            src = x[start - ds:end - ds, ch] + fb * wet_ch[start - ds:end - ds]
            if filt_sos is not None:
                src, zi = sosfilt(filt_sos, src, zi=zi)
            wet_ch[start:end] = src
        out[:, ch] = (1.0 - wet) * x[:, ch] + wet * wet_ch
    return out, "approximate Delay model"


# ---------------------------------------------------------------- Reverb
def reverb(y, sr, d):
    """Reverb on y (n, 2): simple approximation using a filtered exponential stereo noise tail (decay, pre-delay,
    low/high cut, dry/wet). Returns (y, note)."""
    x = np.asarray(y, dtype=float)
    n = len(x)
    if n < 2:
        return x, "approximate Reverb model (filtered noise tail)"
    decay_ms = float(_man(d, "DecayTime", 1200.0) or 1200.0)
    decay_s = float(np.clip(decay_ms / 1000.0, 0.05, 10.0))
    pre_ms = float(np.clip(_man(d, "PreDelay", 2.5) or 0.0, 0.0, 500.0))
    wet = float(np.clip(_man(d, "MixDirect", 1.0), 0.0, 1.0))         # Live's Reverb saves Dry/Wet as MixDirect
    pre_n = int(round(pre_ms * sr / 1000.0))
    tail_n = max(16, int(round(min(decay_s * 1.25, 10.0) * sr)))
    t = np.arange(tail_n, dtype=float) / sr
    env = np.exp(-6.907755278982137 * t / decay_s)              # -60 dB at t == decay_s
    rng = np.random.default_rng(0)
    ir = rng.standard_normal((tail_n, 2)) * env[:, None]
    fc = float(np.clip(_man(d, "BandFreq", 1000.0), 40.0, 0.45 * sr))  # the input band: Low Cut and High Cut
    half = 2.0 ** (max(float(_man(d, "BandWidth", 6.0) or 6.0), 0.25) / 2.0)
    if bool(_man(d, "BandLowOn", False)):
        ir = sosfilt(butter(2, float(np.clip(fc / half, 20.0, 0.45 * sr)), btype="highpass", fs=sr, output="sos"),
                     ir, axis=0)
    if bool(_man(d, "BandHighOn", False)):
        ir = sosfilt(butter(2, float(np.clip(fc * half, 200.0, 0.48 * sr)), btype="lowpass", fs=sr, output="sos"),
                     ir, axis=0)
    norm = np.sqrt(np.sum(ir ** 2, axis=0)) + 1e-12
    ir = ir / norm[None, :]
    if pre_n > 0:
        ir = np.vstack([np.zeros((pre_n, 2), dtype=float), ir])
    wet_sig = np.empty_like(x)
    for ch in (0, 1):
        wet_sig[:, ch] = fftconvolve(x[:, ch], ir[:, ch], mode="full")[:n]
    out = (1.0 - wet) * x + wet * wet_sig
    return out, "approximate Reverb model (filtered noise tail)"
