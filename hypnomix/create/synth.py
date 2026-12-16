"""Audition sketches: hear a Part before choosing it. Everything is generated here by hypnomix, from nothing.

These are SKETCHES, not instruments: simple synthesised sounds that let a person judge the notes (the timing, the
pitches, how busy a part is) before they put the part on a real instrument. Label them "sketch" wherever they are played.

    render_part(part, timemap, sr=44100, gain=1.0, length_sec=None, tail_sec=0.6, guard=True, ceiling_db=-1.0) -> float32 (samples, 2)
        Each note is played at timemap.sec(start_beat), so the part lands on the song's real bars even when the tempo
        moves. The buffer starts at the SOURCE clock's second 0 (a song with a lead-in has silence first), so it lines up
        sample for sample with the song's own audio. Length: length_sec exactly if given, else the last note's end plus
        tail_sec. With guard=True (the default) a part whose true peak would pass ceiling_db (-1 dBTP) is turned down as a
        whole, by one gain, so a single part is always safe to audition or save (a run of hard snare hits at velocity 127 is
        louder than full scale unguarded). Pass guard=False to get the raw sum (render_parts does, then guards the mix).
        A sketch ends at silence: the last 8 ms fade to exactly zero, drums included (a crash or a held note that runs to
        the end of the buffer does not stop on a click). With guard=False the raw sum is not faded.
        Timbre by Part.role (meta["timbre"] overrides): drums (General MIDI drum map, below), bass, pad, keys,
        pluck, lead, voice; any other role plays as keys. Velocity sets the level.
    render_parts(parts, timemap, sr=44100, gains=None, length_sec=None, tail_sec=0.6, ceiling_db=-1.0) -> float32 (samples, 2)
        Several parts mixed. `gains` {part name: linear gain}. Parts have a default balance by role (ROLE_GAIN). If the
        mix's true peak would pass the ceiling (-1 dBTP) it is turned down as a whole; nothing is limited or clipped.
    click(timemap, bars, sr=44100, length_sec=None, level=0.35) -> float32 (samples, 2)
        A click on every beat, higher on each bar's first beat. `bars` is a count (bars 1..N) or (first, last) inclusive.
    mix_over(song, sketch, sr, sketch_db=-6.0) -> float32
        The sketch under a song's own audio: the sketch is loudness-matched to the song and put `sketch_db` below it.

General MIDI drum map (what the sketch plays): 36 kick, 37 rim, 38 snare, 39 clap, 42 closed hat, 44 pedal hat, 46 open hat,
45 / 47 / 50 low / mid / high tom, 49 crash, 51 ride, 54 tambourine, 56 cowbell, 70 shaker. Other notes play as the nearest.

Fast: 32 bars of four parts renders in a few seconds; each distinct sound is made once and reused. Deterministic: no
global random state. sr may be any rate; sounds are made at 44.1 kHz where they come from teach_audio and resampled.
"""
import math

import numpy as np

from hypnomix.create.notes import Part

SR0 = 44100
CEILING_DB = -1.0
ROLE_GAIN = {"drums": 1.0, "bass": 0.8, "pad": 0.5, "keys": 0.6, "pluck": 0.7, "lead": 0.55, "voice": 0.7}
TIMBRES = ("drums", "bass", "pad", "keys", "pluck", "lead", "voice")
_ROLE_TIMBRE = {"drum": "drums", "drums": "drums", "perc": "drums", "percussion": "drums", "kit": "drums", "bass": "bass",
                "sub": "bass", "pad": "pad", "strings": "pad", "organ": "pad", "keys": "keys", "piano": "keys",
                "chords": "keys", "pluck": "pluck", "guitar": "pluck", "arp": "pluck", "lead": "lead", "melody": "lead",
                "synth": "lead", "voice": "voice", "vocal": "voice", "vocals": "voice", "choir": "voice", "harmony": "voice"}
_CACHE = {}
_CACHE_BYTES = [0]
CACHE_LIMIT = 160 * 1024 * 1024          # bytes of finished sounds kept for reuse
_TA = None


def _ta():
    global _TA
    if _TA is None:
        from hypnomix.app import teach_audio
        _TA = teach_audio
    return _TA


def timbre_of(part):
    t = part.meta.get("timbre") if isinstance(part.meta, dict) else None
    if t in TIMBRES:
        return t
    if part.is_drum:
        return "drums"
    return _ROLE_TIMBRE.get(str(part.role).lower(), "keys")


def clear_cache():
    _CACHE.clear()
    _CACHE_BYTES[0] = 0


def _cached(key, make):
    v = _CACHE.get(key)
    if v is None:
        v = make()
        v.setflags(write=False)
        if _CACHE_BYTES[0] + v.nbytes > CACHE_LIMIT:
            clear_cache()
        _CACHE[key] = v
        _CACHE_BYTES[0] += v.nbytes
    return v


def _resample(x, sr):
    """x was made at 44.1 kHz (mono or stereo, float): bring it to sr."""
    sr = int(round(sr))                                    # 48000.0 from a file header must resample like 48000
    if sr == SR0:
        return np.asarray(x, np.float32)
    from scipy.signal import resample_poly
    g = math.gcd(sr, SR0)
    return resample_poly(np.asarray(x, np.float64), sr // g, SR0 // g, axis=0).astype(np.float32)


def _env(n, attack, release, sr):
    n = int(n)
    if n <= 0:                                             # nothing to shape (a zero-length note at a very low rate)
        return np.zeros(0)
    a, r = max(1, int(attack * sr)), max(1, int(release * sr))
    e = np.ones(n)
    a, r = min(a, n // 2 or 1), min(r, n // 2 or 1)
    e[:a] = np.linspace(0, 1, a)
    e[n - r:] *= np.linspace(1, 0, r)
    return e


def _stereo(x, pan=0.0):
    th = (pan + 1.0) * math.pi / 4.0
    return np.stack([x * math.cos(th), x * math.sin(th)], axis=1).astype(np.float32)


def _freq(p):
    return 440.0 * 2.0 ** ((p - 69) / 12.0)


# ---------------------------------------------------------------- drums
_DRUM_ALIAS = {35: 36, 40: 38, 41: 45, 43: 45, 48: 47, 53: 51, 55: 49, 57: 49, 52: 49, 59: 51, 69: 70, 82: 70, 75: 37,
               76: 56, 77: 56, 80: 54, 81: 54}
_DRUM_PAN = {36: 0.0, 38: 0.05, 37: -0.2, 39: 0.1, 42: 0.25, 44: 0.25, 46: 0.3, 45: -0.3, 47: 0.0, 50: 0.3, 49: -0.35,
             51: 0.35, 54: 0.3, 56: -0.2, 70: 0.35}
_DRUM_GAIN = {36: 0.9, 38: 0.7, 37: 0.5, 39: 0.55, 42: 0.28, 44: 0.22, 46: 0.3, 45: 0.65, 47: 0.65, 50: 0.65, 49: 0.35,
              51: 0.25, 54: 0.25, 56: 0.3, 70: 0.22}


def _noise(n, seed):
    return np.random.default_rng(seed).standard_normal(n)


def _drum_sample(pitch):
    """A drum hit as stereo float32 at 44.1 kHz, at unit level."""
    from hypnomix.core import dsp
    TA = _ta()
    p = _DRUM_ALIAS.get(pitch, pitch)
    sr = SR0

    def hp(x, f):
        return dsp.filt(x.reshape(-1, 1), dsp.highpass(f, sr, 2))[:, 0]

    def build():
        if p == 36:
            x = TA.kick()
        elif p == 38:
            x = TA.snare()
        elif p in (42, 44):
            x = TA.hat(0.06 if p == 42 else 0.1, 3 if p == 42 else 5)
        elif p == 46:
            x = TA.hat(open_=True)
        elif p == 37:
            n = int(0.05 * sr)
            t = np.arange(n) / sr
            x = (np.sin(2 * np.pi * 1700 * t) * np.exp(-t * 140) + 0.4 * hp(_noise(n, 11), 2500) * np.exp(-t * 200)) * _env(n, 0.0003, 0.005, sr)
        elif p == 39:
            n = int(0.22 * sr)
            t = np.arange(n) / sr
            nz = hp(_noise(n, 12), 1200)
            burst = sum(np.exp(-np.clip(t - k * 0.011, 0, None) * 160) * (t >= k * 0.011) for k in range(3))
            x = nz * (burst * 0.4 + np.exp(-t * 18) * 0.5) * _env(n, 0.0005, 0.02, sr)
        elif p in (45, 47, 50):
            f0, f1 = {45: (130, 80), 47: (170, 105), 50: (220, 140)}[p]
            n = int(0.35 * sr)
            t = np.arange(n) / sr
            f = f1 + (f0 - f1) * np.exp(-t * 18)
            x = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t * 9) * _env(n, 0.001, 0.02, sr)
        elif p == 49:
            n = int(1.3 * sr)
            t = np.arange(n) / sr
            x = hp(_noise(n, 13), 4500) * np.exp(-t * 3.2) * _env(n, 0.0005, 0.05, sr) * 0.9
        elif p == 51:
            n = int(0.9 * sr)
            t = np.arange(n) / sr
            x = (hp(_noise(n, 14), 6000) * np.exp(-t * 7) * 0.5 + (np.sin(2 * np.pi * 3100 * t) + np.sin(2 * np.pi * 4750 * t)) * np.exp(-t * 11) * 0.25) \
                * _env(n, 0.0005, 0.04, sr)
        elif p == 56:
            n = int(0.25 * sr)
            t = np.arange(n) / sr
            x = (np.sin(2 * np.pi * 587 * t) + np.sin(2 * np.pi * 845 * t)) * 0.5 * np.exp(-t * 16) * _env(n, 0.0005, 0.02, sr)
        else:                                                   # 70, 54: shaker / tambourine
            n = int(0.09 * sr)
            t = np.arange(n) / sr
            x = hp(_noise(n, 15), 5000) * np.sin(np.clip(t / 0.02, 0, 1) * math.pi / 2) * np.exp(-t * 40) * _env(n, 0.002, 0.01, sr)
        return _stereo(np.asarray(x, np.float64), _DRUM_PAN.get(p, 0.0)) * _DRUM_GAIN.get(p, 0.5)

    return _cached(("drum", p), build)


# ---------------------------------------------------------------- pitched notes
def _note_wave(timbre, pitch, n, sr):
    """One note, `n` samples long before its release tail, as stereo float32 at unit level."""
    TA = _ta()
    f = _freq(pitch)
    rel = {"bass": 0.04, "pad": 0.15, "keys": 0.12, "pluck": 0.06, "lead": 0.06, "voice": 0.1}[timbre]
    nr = int(rel * sr)
    total = n + nr

    def build():
        t = np.arange(total) / sr
        if timbre == "bass":
            x = np.sin(2 * np.pi * f * t) + 0.35 * np.sin(4 * np.pi * f * t) + 0.12 * np.sin(6 * np.pi * f * t)
            x = x * _env(total, 0.005, rel, sr) * 0.45
            return _stereo(x)
        if timbre == "pad":
            segs = []
            for det in (0.997, 1.003):
                w = sum(np.sin(2 * np.pi * f * det * h * t) / h for h in range(1, 6 if f < 600 else 3))
                segs.append(w * 0.12)
            e = _env(total, 0.05, rel, sr)
            return np.stack([segs[0] * e, segs[1] * e], axis=1).astype(np.float32)
        if timbre == "keys":
            e = np.exp(-t * 1.6)
            x = (np.sin(2 * np.pi * f * t) + 0.5 * np.sin(4 * np.pi * f * t) * np.exp(-t * 4) + 0.2 * np.sin(6 * np.pi * f * t) * np.exp(-t * 7))
            x = x * e * _env(total, 0.003, rel, sr) * 0.4
            return _stereo(x, 0.1)
        if timbre == "pluck":
            seg = np.asarray(TA.pluck(round(f, 3), 1.0, 5))
            x = np.zeros(total)
            m = min(total, len(seg) if sr == SR0 else int(len(seg) * sr / SR0))
            base = seg if sr == SR0 else _resample(seg, sr)
            x[:m] = base[:m]
            x = x * _env(total, 0.001, rel, sr) * 0.9
            return _stereo(x, -0.1)
        if timbre == "lead":
            vib = 1.0 + 0.004 * np.sin(2 * np.pi * 5.5 * t) * np.clip((t - 0.2) / 0.4, 0, 1)
            ph = 2 * np.pi * f * np.cumsum(vib) / sr
            x = sum(np.sin(h * ph) / h for h in range(1, 9 if f < 900 else 4))
            return _stereo(x * _env(total, 0.01, rel, sr) * 0.25, 0.0)
        # voice
        dur = max(0.1, math.ceil(total / sr / 0.05) * 0.05)
        v = np.asarray(TA.vowel(f, dur, seed=9, release=rel))
        v = v if sr == SR0 else _resample(v, sr)
        x = np.zeros(total)
        m = min(total, len(v))
        x[:m] = v[:m]
        return _stereo(x * _env(total, 0.02, rel, sr) * 0.8, 0.0)

    return _cached((timbre, pitch, n, sr), build)


def _length_samples(part, timemap, sr, length_sec, tail_sec):
    if length_sec is not None:
        return max(1, int(round(float(length_sec) * sr)))
    if not part.notes:
        return max(1, int(round(tail_sec * sr)))
    last = max(n.end for n in part.notes)
    return max(1, int(math.ceil((float(timemap.sec(last)) + tail_sec) * sr)))


def _add(out, x, i0, g):
    if i0 >= len(out) or i0 + len(x) <= 0:
        return
    a = max(0, -i0)
    b = min(len(x), len(out) - i0)
    out[i0 + a:i0 + b] += x[a:b] * g


def _guard_whole(mix, sr, ceiling_db):
    """Turn the whole buffer down (one gain; nothing limited or clipped) if its true peak passes the ceiling."""
    from hypnomix.create import audio
    if len(mix) and not np.all(np.isfinite(mix)):          # a NaN gain or level must never reach the file as NaN samples
        np.nan_to_num(mix, copy=False, nan=0.0, posinf=0.0, neginf=0.0)
    top = float(np.max(np.abs(mix))) if len(mix) else 0.0
    if top > 0.5:
        for _ in range(3):
            tp = audio.true_peak_db(mix, sr)
            if tp <= ceiling_db:
                break
            mix *= np.float32(10 ** ((ceiling_db - tp - 0.02) / 20.0))
    return mix


END_FADE_MS = 8.0


def _end_fade(out, sr):
    """A sketch ends at silence: its last 8 ms fade to exactly zero (a long drum sound or a held note that runs to the end of
    the buffer would otherwise stop on a click)."""
    m = min(len(out), max(2, int(round(END_FADE_MS / 1000.0 * sr))))
    if len(out) >= 2:
        out[len(out) - m:] *= np.cos(np.linspace(0.0, np.pi / 2.0, m)).astype(out.dtype)[:, None]
    return out


def render_part(part, timemap, sr=SR0, gain=1.0, length_sec=None, tail_sec=0.6, guard=True, ceiling_db=CEILING_DB):
    n_out = _length_samples(part, timemap, sr, length_sec, tail_sec)
    out = np.zeros((n_out, 2), np.float32)
    if not part.notes:
        return out
    timbre = timbre_of(part)
    notes = sorted(part.notes, key=lambda n: (n.start_beat, n.pitch))
    starts = timemap.sec(np.array([n.start_beat for n in notes]))
    ends = timemap.sec(np.array([n.end for n in notes]))
    for n, s, e in zip(notes, starts, ends):
        i0 = int(round(float(s) * sr))
        v = (min(127, max(1, n.vel)) / 127.0) ** 1.15
        if timbre == "drums":
            x = _drum_sample(n.pitch)
            x = x if sr == SR0 else _cached(("drum_sr", _DRUM_ALIAS.get(n.pitch, n.pitch), sr), lambda: _resample(x, sr))
        else:
            ln = max(int(round((float(e) - float(s)) * sr)), int(0.02 * sr))
            x = _note_wave(timbre, n.pitch, ln, sr)
        _add(out, x, i0, v * gain)
    return _guard_whole(_end_fade(out, sr), sr, ceiling_db) if guard else out


def render_parts(parts, timemap, sr=SR0, gains=None, length_sec=None, tail_sec=0.6, ceiling_db=CEILING_DB):
    parts = list(parts)
    if length_sec is None:
        n = max([_length_samples(p, timemap, sr, None, tail_sec) for p in parts] + [1])
        length_sec = n / sr
    mix = np.zeros((max(1, int(round(length_sec * sr))), 2), np.float32)
    for p in parts:
        g = ROLE_GAIN.get(timbre_of(p), 0.6)
        if gains and p.name in gains:
            g *= gains[p.name]
        mix += render_part(p, timemap, sr, g, length_sec, tail_sec, guard=False)
    return _guard_whole(_end_fade(mix, sr), sr, ceiling_db)


def click(timemap, bars, sr=SR0, length_sec=None, level=0.35):
    b0, b1 = (1, int(bars)) if isinstance(bars, (int, np.integer)) else (int(bars[0]), int(bars[1]))
    last_sec = float(timemap.sec(timemap.bar_beat(b1 + 1)))
    n_out = max(1, int(round(length_sec * sr))) if length_sec is not None else int(math.ceil((last_sec + 0.1) * sr))
    out = np.zeros((n_out, 2), np.float32)
    L = max(8, int(0.03 * sr))
    t = np.arange(L) / sr
    # Smooth 1.2 ms linear attack + exponential decay + 4 ms cosine tail to exact zero (no click pop or DC step)
    att_n = min(L // 4, max(2, int(round(0.0012 * sr))))
    rel_n = min(L // 3, max(2, int(round(0.004 * sr))))
    env = np.exp(-t * 165.0)
    env[:att_n] *= np.linspace(0.0, 1.0, att_n)
    env[L - rel_n:] *= 0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, rel_n))
    # Distinct downbeat accent (1760 Hz, 1.0x) vs inner beats (880 Hz, 0.72x ≈ -2.85 dB)
    ticks = {
        1760.0: (np.sin(2 * np.pi * 1760.0 * t) * env * level).astype(np.float32),
        880.0: (np.sin(2 * np.pi * 880.0 * t) * env * (level * 0.72)).astype(np.float32),
    }
    # a click on the bar's start and on every whole beat after it (a bar of 3.5 beats gets four clicks)
    for bar in range(b0, b1 + 1):
        s = timemap.bar_beat(bar)
        length = timemap.bar_beat(bar + 1) - s
        k = 0
        while k < length - 1e-9:
            i0 = int(round(float(timemap.sec(s + k)) * sr))
            tick = ticks[1760.0 if k == 0 else 880.0]
            m = min(L, n_out - i0)
            if 0 <= i0 and m > 0:
                out[i0:i0 + m, 0] += tick[:m]
                out[i0:i0 + m, 1] += tick[:m]
            k += 1
    return out


def mix_over(song, sketch, sr, sketch_db=-6.0):
    """The sketch under the song's own audio, loudness-matched to it and `sketch_db` below. Both (samples, channels) or
    mono; the result has the song's length and channel layout (stereo)."""
    from hypnomix.core import dsp
    from hypnomix.create import audio
    if len(song) == 0:                                     # no song audio: nothing to play the sketch under
        return np.zeros((0, 2), np.float32)
    s = dsp.stereo(np.asarray(song, np.float64).reshape(len(song), -1))
    k = audio.fit(audio.as_stereo(np.asarray(sketch, np.float64)), len(s))
    k, _ = audio.loudness_match(k, s, sr)
    out = s + k * 10 ** (sketch_db / 20.0)
    return out.astype(np.float32)
