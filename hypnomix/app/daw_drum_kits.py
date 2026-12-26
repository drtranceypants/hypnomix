"""The drums a remix adds: which kit a style gets, and the kit played from its notes.

One kit for a dubstep drop and a jazz trio sounds wrong in both. Here every beat has a kit that suits it, the same one
whether the drums arrive as audio (`render`) or as a playable track (`kit_file`, a SoundFont of the same sounds).

There are two families. Machine kits are the sound library's own (`daw_sounds.KITS`) and repeat themselves on purpose.
Played kits (`PLAYED`) are made here and answer like a drummer's: a soft hit is duller as well as quieter, and two hits
in a row are never the same sample. On both, a closed hat stops an open one, a clap is a clap and a tom is a tom.

Everything is computed; nothing is downloaded and no recording is copied. The balance of the played kits (how much
low end, body, snap and air) was set against measurements of recorded drum loops, not by eye.
"""
from __future__ import annotations

import bisect
import math
from functools import lru_cache
from typing import Any, Iterable

import numpy as np

# Played kits. kick: pitch it settles on (Hz), ring (s), beater; snare: pitch, ring of the wires (s), how much wire;
# hats: ring of a closed hat (s); lp: where the top rolls off (Hz); drive: how hard the kit is pushed into tape.
PLAYED: dict[str, dict[str, Any]] = {
    "studio": dict(name="Studio Kit", kick=(58.0, 0.085, 1.0), snare=(192.0, 0.105, 1.0), hat=0.045, lp=14000.0, drive=1.0),
    "tight": dict(name="Tight Dry Kit", kick=(63.0, 0.062, 1.1), snare=(214.0, 0.070, 0.9), hat=0.034, lp=13000.0, drive=1.15),
    "dusty": dict(name="Boom-Bap Kit", kick=(54.0, 0.100, 0.8), snare=(181.0, 0.100, 1.1), hat=0.040, lp=7600.0, drive=1.8),
    "pop": dict(name="Pop Kit", kick=(52.0, 0.100, 1.2), snare=(205.0, 0.095, 1.15), hat=0.032, lp=14500.0, drive=1.35),
    "vintage": dict(name="Seventies Kit", kick=(61.0, 0.080, 0.7), snare=(176.0, 0.110, 0.8), hat=0.050, lp=8200.0, drive=1.25),
}
PLAYED_PREFIX = "played-"               # a played kit's id: "played-studio" (a machine kit's is its own name: "house")
DEFAULT_KIT = "played-studio"

# beat (the plan's `drum_feel`) -> kit
KIT_FOR_FEEL: dict[str, str] = {
    "melodic_halftime": "halftime",
    "heavy_brostep": "halftime",
    "future_bass": "punchy",
    "minimal_deep": "dub",
    "four_on_the_floor": "house",
    "two_step_breakbeat": "dnb",
    "swung_boom_bap": "played-dusty",
    "hiphop_boombap": "played-dusty",
    "lofi_swing": "played-dusty",
    "gated_80s_drive": "electro",
    "half_time_808": "trap",
    "sparse_cinematic": "played-vintage",
    "rock_backbeat": "played-studio",
    "metal_double_kick": "played-studio",
    "country_train": "played-studio",
    "jazz_swing": "played-vintage",
    "indie_alt": "played-tight",
    "rnb_pocket": "played-tight",
    "funk_16th": "played-tight",
    "modern_pop": "played-pop",
}
# where one beat serves two styles
KIT_FOR_GENRE_FEEL: dict[tuple[str, str], str] = {
    ("astral_trance", "four_on_the_floor"): "trance",
    ("organic_indie", "indie_alt"): "played-vintage",
}

# the room around the kit: (length in seconds, level in dB, gated)
_ROOM: dict[str, tuple[float, float, bool]] = {
    "played-studio": (0.45, -11.0, False),
    "played-vintage": (0.50, -12.0, False),
    "played-tight": (0.20, -14.0, False),
    "played-dusty": (0.26, -14.0, False),
    "played-pop": (0.32, -14.0, False),
    "electro": (0.26, -9.0, True),
    "halftime": (0.60, -12.0, False),
    "dub": (0.65, -13.0, False),
    "punchy": (0.35, -14.0, False),
}
_ROOM_DEFAULT = (0.28, -16.0, False)

# General MIDI drum key -> voice (congas and bongos are the kit's toms); a key the kit has nothing for is a tambourine
VOICE_KEYS: dict[str, tuple[int, ...]] = {
    "kick": (35, 36), "sidestick": (37,), "snare": (38, 40), "clap": (39,), "closed_hat": (42,), "pedal_hat": (44,),
    "open_hat": (46,), "low_tom": (41, 43), "mid_tom": (45, 47, 61, 64), "high_tom": (48, 50, 60, 62, 63), "crash": (49, 52, 55, 57),
    "ride": (51, 53, 59), "tamb": (54, 56), "shaker": (69, 70, 82),
}
_VOICE_OF = {key: voice for voice, keys in VOICE_KEYS.items() for key in keys}

# the same voice in a machine kit, and the most its top goes up to (noise to 20 kHz is a hiss, not a hat)
_MACHINE_VOICE = {"kick": "kick", "snare": "snare", "clap": "clap", "closed_hat": "hat", "pedal_hat": "hat",
                  "open_hat": "ohat", "sidestick": "rim", "low_tom": "toml", "mid_tom": "toml", "high_tom": "tomh",
                  "crash": "crash", "ride": "ohat", "tamb": "shaker", "shaker": "shaker"}
_MACHINE_TOP_HZ = 11000.0

# how long a machine kick rings here, in seconds to a third of its level: the library's kicks are made to be heard
# alone, under a bass line they have to leave room
_KICK_RING = {"halftime": 0.105, "dub": 0.150, "punchy": 0.100, "house": 0.110, "trance": 0.095, "dnb": 0.075,
              "trap": 0.140, "electro": 0.110}

# how loud each voice stands in the finished kit at full velocity (peak, dB)
_PEAK_DB = {"kick": -2.0, "snare": -1.0, "clap": -4.0, "sidestick": -7.0, "closed_hat": -13.0, "pedal_hat": -16.0,
            "open_hat": -14.0, "low_tom": -3.5, "mid_tom": -4.0, "high_tom": -4.5, "crash": -9.0, "ride": -14.0,
            "tamb": -15.0, "shaker": -16.0}
_PAN = {"closed_hat": 0.22, "pedal_hat": 0.22, "open_hat": 0.22, "low_tom": -0.28, "mid_tom": 0.05, "high_tom": 0.26,
        "crash": -0.24, "ride": 0.28, "sidestick": -0.08, "tamb": -0.2, "shaker": -0.3, "clap": 0.06}
_ROOM_SEND = {"kick": 0.12, "snare": 1.0, "clap": 1.0, "sidestick": 0.9, "low_tom": 0.8, "mid_tom": 0.8, "high_tom": 0.8,
              "closed_hat": 0.5, "pedal_hat": 0.4, "open_hat": 0.5, "crash": 0.5, "ride": 0.5}
_HATS = ("closed_hat", "pedal_hat", "open_hat")
_LONG = ("crash", "ride")
VEL_STEPS = 6                  # shades of soft to hard
TAKES = 4                      # different hits of the same drum before one comes back (2 for the long cymbals)
VEL_RANGE_DB = 26.0            # how much quieter the softest touch is than the hardest


# ---------------------------------------------------------------- which kit
def is_kit(kit_id: Any) -> bool:
    from hypnomix.app import daw_sounds
    return isinstance(kit_id, str) and (kit_id in daw_sounds.KITS or _played(kit_id) is not None)


def _played(kit_id: Any) -> dict[str, Any] | None:
    s = str(kit_id or "")
    return PLAYED.get(s[len(PLAYED_PREFIX):]) if s.startswith(PLAYED_PREFIX) else None


def kit_for(genre: Any = None, feel: Any = None) -> str:
    """The kit for a style's beat."""
    g, f = str(genre or "").strip().lower(), str(feel or "").strip().lower()
    return KIT_FOR_GENRE_FEEL.get((g, f)) or KIT_FOR_FEEL.get(f) or DEFAULT_KIT


def kit_name(kit_id: str) -> str:
    from hypnomix.app import daw_sounds
    kit = _played(kit_id) or daw_sounds.KITS.get(kit_id) or {}
    return str(kit.get("name") or kit_id)


def voice_of(pitch: int) -> str:
    return _VOICE_OF.get(int(pitch), "tamb")


# ---------------------------------------------------------------- the played hits
def _band(x: np.ndarray, sr: int, lo: float | None, hi: float | None, order: int = 2) -> np.ndarray:
    from scipy.signal import butter, sosfilt
    top = 0.47 * sr
    if lo and hi:
        return sosfilt(butter(order, [lo, min(hi, top)], btype="bandpass", fs=sr, output="sos"), x)
    if lo:
        return sosfilt(butter(order, lo, btype="highpass", fs=sr, output="sos"), x)
    return sosfilt(butter(order, min(float(hi or top), top), fs=sr, output="sos"), x)


def _modes(t: np.ndarray, modes: Iterable[tuple[float, float, float]], glide: float = 0.0, glide_s: float = 0.02) -> np.ndarray:
    """Ringing pitches (Hz, level, seconds to a third), all bent up by `glide` at the stroke."""
    bend = t + glide * glide_s * (1.0 - np.exp(-t / glide_s))
    y = np.zeros_like(t)
    for f, level, ring in modes:
        y += level * np.sin(2.0 * np.pi * f * bend) * np.exp(-t / ring)
    return y


def _peak1(x: np.ndarray) -> np.ndarray:
    return x / (float(np.max(np.abs(x))) or 1.0)


def _cymbal(t: np.ndarray, sr: int, rng: np.random.Generator, low: float, high: float, tilt: float, ring: float,
            count: int, wash: float) -> np.ndarray:
    """A plate of bronze: many unrelated pitches, the high ones dying first, in a wash of noise."""
    f = np.exp(rng.uniform(math.log(low), math.log(high), count))
    ph = rng.uniform(0.0, 2.0 * np.pi, count)
    centre = math.sqrt(low * high)
    y = np.zeros_like(t)
    for fi, pi in zip(f, ph):
        level = (fi / centre) ** tilt * float(rng.uniform(0.4, 1.0))
        y += level * np.sin(2.0 * np.pi * fi * t + pi) * np.exp(-t / (ring * (centre / fi) ** 0.35))
    y /= math.sqrt(count)
    n = _band(rng.standard_normal(len(t)), sr, low * 1.5, high)
    return y + wash * n / (float(np.std(n)) or 1.0) * np.exp(-t / (ring * 0.8)) * 0.35


def _played_hit(voice: str, vel: float, kc: dict[str, Any], take: int, sr: int) -> np.ndarray:
    """One stroke on a played kit, mono."""
    rng = np.random.default_rng([4711, take, sum(map(ord, voice)), int(kc["snare"][0])])
    at = lambda spread: 1.0 + float(rng.uniform(-spread, spread))        # the stick lands somewhere else each time
    noise = lambda n: rng.standard_normal(n)
    time = lambda s: np.arange(int(s * sr)) / sr
    if voice == "kick":
        f, ring, beater = kc["kick"]
        t = time(ring * 7.0)
        y = _modes(t, [(f * at(0.006), 1.0, ring), (f * 1.9, 0.30, ring * 0.45), (f * 3.4, 0.10, ring * 0.25)],
                   glide=1.5 + 0.8 * vel, glide_s=0.014)
        click = _band(noise(len(t)), sr, 1300.0, 3200.0 + 2600.0 * vel) * np.exp(-t / 0.0045)
        knock = _band(noise(len(t)), sr, 280.0, 950.0) * np.exp(-t / 0.012)
        y = _peak1(y) + beater * (0.10 + 0.24 * vel) * _peak1(click) + 0.16 * at(0.2) * _peak1(knock)
    elif voice == "snare":
        f, ring, wires = kc["snare"]
        t = time(ring * 7.0)
        f *= at(0.01)
        shell = _modes(t, [(f, 1.0, ring * 0.55), (f * 1.52 * at(0.01), 0.55, ring * 0.45), (f * 2.23 * at(0.01), 0.42, ring * 0.34),
                           (f * 2.91 * at(0.01), 0.32, ring * 0.26), (f * 4.12 * at(0.02), 0.22, ring * 0.18)],
                       glide=0.28, glide_s=0.012)
        w = noise(len(t))
        body = _band(w, sr, 700.0, 3000.0, 1)
        top = _band(w, sr, 2400.0, 5200.0 + 3400.0 * vel, 1)
        rattle = _peak1(body) * 0.62 + _peak1(top) * (0.35 + 0.35 * vel)
        crack = _band(noise(len(t)), sr, 900.0, 4200.0) * np.exp(-t / 0.0035)
        y = _peak1(shell) * 0.80 + rattle * wires * np.exp(-t / (ring * (0.75 + 0.35 * vel))) * 0.85 + _peak1(crack) * (0.15 + 0.55 * vel)
    elif voice == "sidestick":
        t = time(0.16)
        y = _modes(t, [(455.0 * at(0.01), 0.7, 0.020), (905.0 * at(0.01), 0.8, 0.016), (1660.0 * at(0.02), 0.6, 0.010),
                       (2730.0 * at(0.02), 0.35, 0.006)])
        y += 0.5 * vel * _peak1(_band(noise(len(t)), sr, 1500.0, 6000.0) * np.exp(-t / 0.0025))
    elif voice == "clap":
        t = time(0.42)
        n = _band(noise(len(t)), sr, 850.0, 3600.0) + 0.35 * _band(noise(len(t)), sr, 3000.0, 7000.0, 1)
        starts = [0.0, 0.0095 * at(0.15), 0.0205 * at(0.12), 0.0300 * at(0.10)]
        env = sum((t >= d) * np.exp(-np.maximum(t - d, 0.0) / 0.0055) for d in starts[:3]) * 0.75
        y = n * (env + (t >= starts[3]) * np.exp(-np.maximum(t - starts[3], 0.0) / 0.062))
    elif voice in _HATS:
        ring = {"closed_hat": kc["hat"] * (0.75 + 0.4 * vel), "pedal_hat": kc["hat"] * 0.6, "open_hat": kc["hat"] * 6.5}[voice]
        t = time(ring * 6.5)
        y = _cymbal(t, sr, rng, 2600.0, 14500.0, 0.30, ring, 46, 1.15)
        y += _band(noise(len(t)), sr, 3200.0, 9000.0) * np.exp(-t / 0.004) * (0.4 + 0.8 * vel)     # the stick
        y = _band(y, sr, 2600.0, 6500.0 + 7500.0 * vel, 1)
    elif voice in ("low_tom", "mid_tom", "high_tom"):
        f, ring = {"low_tom": (88.0, 0.21), "mid_tom": (124.0, 0.18), "high_tom": (168.0, 0.15)}[voice]
        t = time(ring * 5.5)
        y = _modes(t, [(f * at(0.006), 1.0, ring), (f * 1.59, 0.38, ring * 0.55), (f * 2.14, 0.24, ring * 0.42), (f * 2.65, 0.16, ring * 0.3)],
                   glide=0.35 + 0.25 * vel, glide_s=0.035)
        y = _peak1(y) + (0.12 + 0.26 * vel) * _peak1(_band(noise(len(t)), sr, 700.0, 3800.0) * np.exp(-t / 0.006))
    elif voice == "crash":
        t = time(2.6)
        y = _cymbal(t, sr, rng, 420.0, 11500.0, 0.15, 0.62, 70, 1.0) * (1.0 - 0.7 * np.exp(-t / 0.010))
        y += 0.5 * _band(noise(len(t)), sr, 2000.0, 8000.0) * np.exp(-t / 0.020)
    elif voice == "ride":
        t = time(1.9)
        y = _cymbal(t, sr, rng, 500.0, 10500.0, 0.10, 0.55, 60, 0.55)
        y += 1.6 * _modes(t, [(2950.0 * at(0.004), 0.5, 0.10), (4180.0 * at(0.004), 0.5, 0.075), (5630.0 * at(0.004), 0.4, 0.05)])
        y += (0.5 + vel) * _band(noise(len(t)), sr, 2500.0, 8000.0) * np.exp(-t / 0.003)
    else:                                                       # tambourine, shaker
        t = time(0.26)
        n = _band(noise(len(t)), sr, 4200.0, 11000.0)
        if voice == "shaker":
            y = n * np.minimum(1.0, t / 0.014) * np.exp(-t / 0.034)
        else:
            jingles = _modes(t, [(f * at(0.02), 0.3, 0.05) for f in (4650.0, 6130.0, 7480.0, 9020.0)])
            y = (n * 0.8 + jingles) * (np.exp(-t / 0.010) + 0.6 * (t >= 0.021) * np.exp(-np.maximum(t - 0.021, 0.0) / 0.045))
    y = _peak1(y)
    if kc["drive"] > 1.0:
        push = 1.0 + (kc["drive"] - 1.0) * (0.4 + 0.6 * vel)
        y = np.tanh(y * push) / math.tanh(push)
    return _band(y, sr, None, float(kc["lp"]) * (0.72 + 0.28 * vel))


@lru_cache(maxsize=1024)
def mono_hit(kit: str, voice: str, step: int, take: int, sr: int) -> np.ndarray:
    """One hit at peak 1.0: `step` 0 (softest) … VEL_STEPS-1, `take` = which of the drummer's strokes."""
    vel = (step + 1) / VEL_STEPS
    kc = _played(kit)
    if kc is not None:
        y = _played_hit(voice, vel, kc, take, sr)
    else:
        from scipy.signal import resample_poly
        from hypnomix.app import daw_sounds as S
        y = np.asarray(S.hit(kit, _MACHINE_VOICE[voice]), dtype=np.float64)
        if S.SR != sr:
            g = math.gcd(S.SR, sr)
            y = resample_poly(y, sr // g, S.SR // g)
        if voice == "kick":
            rings, here = S.KITS[kit]["kick"][3], _KICK_RING.get(kit, 1.0)
            if here < rings:
                y = y * np.exp(-np.arange(len(y)) / sr * (1.0 / here - 1.0 / rings))
                y = y[: max(8, int(7.0 * here * sr))]
        else:                                                   # softer is a little duller on a machine too
            y = _band(y, sr, None, _MACHINE_TOP_HZ * (0.65 + 0.35 * vel))
        if voice == "pedal_hat":
            y = y[: int(0.05 * sr)]
    fade_in, fade_out = min(len(y) // 4, max(2, int(0.0004 * sr))), min(len(y) // 2, int(0.012 * sr))
    y = np.array(y, dtype=np.float64)
    y[:fade_in] *= np.linspace(0.0, 1.0, fade_in)
    y[-fade_out:] *= np.linspace(1.0, 0.0, fade_out)
    y = _peak1(y)
    y.setflags(write=False)
    return y


def velocity_gain(vel: float) -> float:
    """How loud a hit of MIDI velocity `vel` is beside one of 127."""
    v = max(1.0, min(127.0, float(vel))) / 127.0
    return 10.0 ** (-VEL_RANGE_DB * (1.0 - v) / 20.0)


# ---------------------------------------------------------------- the kit in its room
@lru_cache(maxsize=32)
def _room(seconds: float, gated: bool, sr: int) -> np.ndarray:
    """A small room as an impulse: a few near walls, then a short even tail; no lows, soft highs. Energy 1."""
    n = max(8, int(seconds * 1.15 * sr))
    t = np.arange(n) / sr
    rng = np.random.default_rng(20261)
    if gated:
        env = np.clip((seconds - t) / (seconds * 0.2), 0.0, 1.0)
    else:
        env = 10.0 ** (-3.0 * t / seconds)
    ir = rng.standard_normal((n, 2)) * (env * np.minimum(1.0, t / 0.012))[:, None] * 0.35
    for ch in (0, 1):
        for _ in range(7):
            at = int(rng.uniform(0.004, 0.034) * sr)
            if at < n:
                ir[at, ch] += float(rng.choice((-1.0, 1.0))) * 6.0 * math.exp(-at / sr / 0.02)
    ir = np.stack([_band(ir[:, ch], sr, 220.0, 6000.0) for ch in (0, 1)], axis=1)
    return ir / (math.sqrt(float(np.sum(ir ** 2)) / 2.0) or 1.0)


def render(notes: Iterable[dict[str, Any]], n_samples: int, sr: int, bpm: float, kit: str | None = None) -> np.ndarray:
    """The notes (start in beats, General MIDI keys, velocity) played on `kit`: float stereo, `n_samples` long."""
    from scipy.signal import oaconvolve
    out = np.zeros((max(0, int(n_samples)), 2), dtype=np.float64)
    kit = kit if is_kit(kit) else DEFAULT_KIT
    beat = 60.0 * sr / float(bpm)
    hits = []
    for i, n in enumerate(notes or []):
        at = int(round(float(n.get("start", 0.0)) * beat))
        if 0 <= at < len(out):
            hits.append((at, voice_of(int(n.get("pitch", 36))), max(1.0, min(127.0, float(n.get("vel", 100)))), i))
    if not hits:
        return out
    hits.sort(key=lambda h: (h[0], h[3]))
    # one pair of hats, one bass drum: the next stroke ends the sound of the last one
    stopped_by = {"hats": [at for at, voice, _v, _i in hits if voice in _HATS],
                  "kick": [at for at, voice, _v, _i in hits if voice == "kick"]}
    played = _played(kit) is not None
    send = np.zeros_like(out)
    count: dict[str, int] = {}
    choke = max(8, int(0.010 * sr))
    for at, voice, vel, _i in hits:
        k = count[voice] = count.get(voice, -1) + 1
        step = min(VEL_STEPS - 1, int(math.ceil(vel / 127.0 * VEL_STEPS)) - 1)
        # 0 1 2 3 1 0 3 2 …: never the same stroke twice in a row
        take = 0 if not played else (k % 2 if voice in _LONG else (0, 1, 2, 3, 1, 0, 3, 2)[k % 8] % TAKES)
        y = mono_hit(kit, voice, step, take, sr)
        stop = min(len(out), at + len(y))
        ends = None
        strokes = stopped_by.get("hats" if voice in _HATS else voice)
        if strokes:
            following = bisect.bisect_right(strokes, at)
            if following < len(strokes) and strokes[following] + choke < stop:
                stop = strokes[following] + choke
                ends = np.linspace(1.0, 0.0, choke)
        y = y[: stop - at] * (velocity_gain(vel) * 10.0 ** (_PEAK_DB[voice] / 20.0))
        if ends is not None:
            y[-choke:] *= ends
        ang = (_PAN.get(voice, 0.0) + 1.0) * math.pi * 0.25
        y = y[:, None] * np.array([[math.cos(ang), math.sin(ang)]]) * math.sqrt(2.0)
        out[at:stop] += y
        send[at:stop] += y * _ROOM_SEND.get(voice, 0.4)
    seconds, level_db, gated = _ROOM.get(kit, _ROOM_DEFAULT)
    ir = _room(seconds, gated, sr)
    for ch in (0, 1):
        out[:, ch] += oaconvolve(send[:, ch], ir[:, ch])[: len(out)] * 10.0 ** (level_db / 20.0)
    return out


# ---------------------------------------------------------------- the same kit as an instrument
KIT_ID_PREFIX = "gen:drums:"            # the id of a kit from here in a plan and in POST /api/daw/sounds/kit
KIT_FILE_FORMAT = 2                     # in the file's name: a change to what is written makes a new file
_LAYERS = ((1, 48, 1), (49, 92, 3), (93, 127, 5))      # from velocity, to velocity, which shade


def kit_file(kit: str) -> dict[str, Any]:
    """The kit as a SoundFont the engine's soundfont player loads, room and all: {path, name, kit, instrument}."""
    from scipy.signal import oaconvolve
    from hypnomix.app import daw_sounds as S
    if not is_kit(kit):
        raise ValueError("unknown kit")
    name = kit_name(kit)
    f = S.home() / "kits" / ("%s-remix-%d.sf2" % (kit, KIT_FILE_FORMAT))
    if not f.is_file():
        seconds, level_db, gated = _ROOM.get(kit, _ROOM_DEFAULT)
        ir = _room(seconds, gated, S.SR)[:, 0] * 10.0 ** (level_db / 20.0)
        voices = []
        for i, (voice, keys) in enumerate(VOICE_KEYS.items()):
            for lo, hi, step in _LAYERS:
                y = mono_hit(kit, voice, step, i % 2, S.SR)
                wet = oaconvolve(y, ir) * _ROOM_SEND.get(voice, 0.4)
                if voice in _HATS:                              # the room would ring on after the hat is closed
                    wet = wet[: len(y)]
                    wet[-min(len(wet), 400):] *= np.linspace(1.0, 0.0, min(len(wet), 400))
                wet[: len(y)] += y
                wet *= 0.89 * 10.0 ** (_PEAK_DB[voice] / 20.0)   # room for the room on top
                heard = np.nonzero(np.abs(wet) > 2e-4)[0]
                voices.append((voice, wet[: heard[-1] + 1] if len(heard) else wet, keys, _PAN.get(voice, 0.0),
                               dict(vel=(lo, hi), choke=1 if voice in _HATS else 0)))
        S._write_whole(f, S._sf2(name, voices))
    return dict(path=str(f), name=name, kit=kit, instrument=dict(S.KIT_PLAYER))
