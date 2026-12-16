"""degrade: make clean audio sound worn, with fine controls and starting points named by what they do.

    hypnomix degrade SRC.wav                                  print what it would do to SRC (the default starting point: worn-cassette)
    hypnomix degrade SRC.wav --preset blown-tape --out DIR    write SRC-degraded-take1.wav in DIR/degrade-1/ (a NEW file)
    hypnomix degrade SRC.wav --preset slowed-print --slow-cents 40 --out DIR
    hypnomix degrade SRC.wav --wow-cents 20 --no-dropouts --hiss-db -48 --amount 0.6 --wet 0.8 --out DIR

WHAT IT DOES
  It takes ONE audio file (a part, a stem, a mix) and makes a worn copy of it, offline, by rule: no model, no sample, no loop,
  nothing downloaded. Each stage is its own switch and its own few numbers, in signal-flow order:
    print        slow the audio by --slow-cents (or --slow-percent), wear it at that slower speed, then bring it back to
                 pitch and to its own length (the old tape trick); with --keep-slow it stays lower and longer (the new
                 length is said); with --keep-length it stays lower but is stretched back to the original length
    pump         compression pumping: the loud parts push the level down and it swells back (--pump-db, --pump-release-ms)
    saturation   soft tape-style saturation, oversampled (4x/8x) so it does not alias (--drive)
    wobble       wow (slow) and flutter (fast) pitch wobble from a modulated fractional delay (--wow-cents, --wow-hz,
                 --flutter-cents, --flutter-hz). The wobble is a few steady sine components with seeded phases: it moves the
                 timing both earlier and later and the report says by how many milliseconds at most. There is no random
                 drift and no filtered noise in the timing.
    tone         high-frequency loss (12 dB per octave, --hf-loss-hz), a head bump (--head-bump-db at --bump-hz) and a low cut
    band-limit   a steep band (--band-low-hz to --band-high-hz) with an optional mid honk: thin radio, telephone
    dropouts     random short level dips with a duller tone inside (--dropout-rate per minute, --dropout-ms, --dropout-db,
                 --dropout-dull-hz); the places are random on purpose, a dropout on the grid sounds programmed
    crush        bit depth (--crush-bits) and sample-rate (--crush-rate-hz) reduction, with deliberate aliasing, or with
                 --crush-smooth: band-limited and dithered, no aliasing; --crush-jitter wobbles the sample clock
    narrow       narrower stereo image (--width 1 is untouched, 0 is mono)
    hiss, hum, crackle   beds made by hypnomix and added after the stages above: white-ish hiss (--hiss-db, an RMS level
                 in dBFS), a steady mains hum with its harmonics (--hum-hz, --hum-db) and random clicks (--crackle-rate a
                 second, --crackle-db the typical click's peak)
  --amount 0..1 scales EVERY stage together (0 changes nothing, 1 is the numbers as written). Every stage has a switch
  (--no-wobble, --no-hiss ...). --wet blends the worn result with the untouched source (a parallel blend). The beds are part
  of the worn result, so --wet lowers them too: --hiss-db -50 with --wet 0.5 puts the hiss at -56 dBFS in the file (the report
  says so).
  A preset only fills the options you left alone: --preset blown-tape --drive 0.4 keeps your 0.4.

STARTING POINTS (--preset): worn-cassette (also the default), blown-tape, dusty-record, thin-radio, crushed-low-bit, slowed-print.

WHAT IT READS
  The audio file SRC (any format hypnomix can read), at most 10 minutes. It keeps the file's sample rate and channels.
  With --protect BARS or --lock BARS it also reads the song's lead sheet (--sheet), only for the bar lines.

WHAT IT WRITES
  Nothing, unless --out DIR is given. With --out: DIR/degrade-<n>/ holds, for each take, SRC-degraded-take<N>.wav (24-bit),
  an .events.json saying where every dropout and how many clicks were placed and what was measured, a .prov.json beside each
  and manifest.json. A file that exists is never written over, and SRC is never touched.
  The result has exactly the length of the source (except --keep-slow, which says the new length), is level-matched to the
  source by integrated loudness (--no-match turns that off), and has a true peak at or under -1 dBTP.
  Silence in gives only the beds (or silence, with the beds off).

SEEDS, TAKES, LOCKS
  The same seed gives the same file, byte for byte. --seed changes the wobble phases, the places of the dropouts and the noise.
  --takes N makes N variants (1 by default). --protect 3,4,9-12 keeps those bars clean (the source, with short equal-power
  fades at the edges); --lock 3,4 keeps those bars from the previous take written in --out. Both read the bars from --sheet
  and need the audio to start at the song's start. The level match and the peak guard see the kept bars, and a dropout that
  fell wholly inside them is not in the audio, so the report and the .events.json leave it out of the list (they say how
  many were left out).

WHAT IT NEVER DOES
  It never writes over a file, never changes the source, never quantises the music or pulls it to a grid (the wobble is
  centred, and the report says how far it moves the timing and warns when that is more than your players' own looseness),
  never generates correlated random timing drift, and never uses a neural model.
  Everything is checked by measurement (levels, rates, counts, lengths); whether the wear SOUNDS good is for your ears.
"""
import math
import re
from fractions import Fraction
from pathlib import Path

import numpy as np

from hypnomix.core import dsp
from hypnomix.create import CreateError, audio, out, params, rng as R
from hypnomix.create.params import Param

MAX_MINUTES = 10.0
RESAMPLE_DENOMINATOR = 4000    # the print's resampling ratio is the nearest fraction with a denominator up to this
SEC_RATIO = 0.35               # the second wobble component, as a fraction of the first
WOW_PARTIAL, FLUTTER_PARTIAL = 1.62, 2.17
HUM_HARMONICS = (1.0, 0.5, 0.33, 0.2)
CRACKLE_CAP = 4.0              # a click is never more than this many times the typical click
STAGES = ("print", "pump", "saturation", "wobble", "tone", "band_limit", "dropouts", "crush", "narrow", "hiss", "hum", "crackle")

PARAMS = {
    "amount": Param(1.0, 0.0, 1.0, 0.05, "float", "how much of everything: scales every stage together (0 changes nothing, 1 is the numbers as written)"),
    "wet": Param(1.0, 0.0, 1.0, 0.05, "float", "parallel blend: how much of the worn result is mixed with the untouched source (1 is all worn); it lowers the hiss, hum and crackle beds with it"),
    "match": Param(True, kind="bool", help="level-match the result to the source by integrated loudness"),
    # print
    "slow_cents": Param(0.0, 0.0, 300.0, 1.0, "float", "print: slow the audio by this many cents, wear it, then bring it back (0 is off)", unit="cents"),
    "slow_percent": Param(0.0, 0.0, 15.0, 0.1, "float", "print: the same, as a percent of speed (use this or --slow-cents, not both)", unit="%"),
    "keep_slow": Param(False, kind="bool", help="leave the print slowed: lower in pitch and longer (the new length is said)"),
    "keep_length": Param(False, kind="bool", help="leave the print lower in pitch but stretch it back to the source's length (Rubber Band if installed)"),
    # pump
    "pump": Param(False, kind="bool", help="stage: compression pumping"),
    "pump_db": Param(4.0, 0.0, 18.0, 0.5, "float", "pump: how far the loudest parts are pushed down", unit="dB"),
    "pump_attack_ms": Param(8.0, 0.5, 60.0, 0.5, "float", "pump: how fast it grabs", unit="ms"),
    "pump_release_ms": Param(180.0, 20.0, 800.0, 10.0, "float", "pump: how slowly the level swells back", unit="ms"),
    # saturation
    "saturation": Param(True, kind="bool", help="stage: tape-style saturation, oversampled"),
    "drive": Param(0.3, 0.0, 1.0, 0.05, "float", "saturation: how hard the loudest parts are pushed into the curve (0 clean, 1 heavy)"),
    # wobble
    "wobble": Param(True, kind="bool", help="stage: wow and flutter pitch wobble"),
    "wow_cents": Param(6.0, 0.0, 60.0, 0.5, "float", "wobble: the biggest pitch swing of the slow wow", unit="cents"),
    "wow_hz": Param(0.8, 0.1, 4.0, 0.05, "float", "wobble: how fast the wow swings (a record at 33 rpm is 0.56)", unit="Hz"),
    "flutter_cents": Param(1.5, 0.0, 30.0, 0.1, "float", "wobble: the biggest pitch swing of the fast flutter", unit="cents"),
    "flutter_hz": Param(9.0, 4.0, 60.0, 0.5, "float", "wobble: how fast the flutter swings", unit="Hz"),
    # tone
    "tone": Param(True, kind="bool", help="stage: high-frequency loss, head bump and low cut"),
    "hf_loss_hz": Param(7500.0, 1500.0, 20000.0, 100.0, "float", "tone: the top end rolls off above this (12 dB per octave, 3 dB down here)", unit="Hz"),
    "head_bump_db": Param(1.5, 0.0, 6.0, 0.25, "float", "tone: a gentle bump in the low end", unit="dB"),
    "bump_hz": Param(80.0, 40.0, 200.0, 5.0, "float", "tone: where the bump sits", unit="Hz"),
    "low_cut_hz": Param(40.0, 0.0, 400.0, 5.0, "float", "tone: a low cut below this (0 is off)", unit="Hz"),
    # band-limit
    "band_limit": Param(False, kind="bool", help="stage: a steep band, thin radio or telephone"),
    "band_low_hz": Param(300.0, 40.0, 2000.0, 10.0, "float", "band-limit: everything below this is cut (24 dB per octave)", unit="Hz"),
    "band_high_hz": Param(3400.0, 800.0, 16000.0, 50.0, "float", "band-limit: everything above this is cut (24 dB per octave)", unit="Hz"),
    "band_honk_db": Param(2.0, 0.0, 9.0, 0.5, "float", "band-limit: a mid honk around 1.2 kHz", unit="dB"),
    # dropouts
    "dropouts": Param(True, kind="bool", help="stage: random short level dips with a duller tone"),
    "dropout_rate": Param(4.0, 0.0, 120.0, 0.5, "float", "dropouts: how many a minute, on average (random places)", unit="per min"),
    "dropout_ms": Param(70.0, 10.0, 600.0, 5.0, "float", "dropouts: how long a typical one lasts (each is 50 to 150 percent of this)", unit="ms"),
    "dropout_db": Param(10.0, 1.0, 40.0, 0.5, "float", "dropouts: how deep a typical one dips (each is 75 to 125 percent of this)", unit="dB"),
    "dropout_dull_hz": Param(2500.0, 300.0, 12000.0, 100.0, "float", "dropouts: the top end inside a dropout rolls off above this", unit="Hz"),
    # crush
    "crush": Param(False, kind="bool", help="stage: bit depth and sample-rate reduction"),
    "crush_bits": Param(12.0, 2.0, 24.0, 1.0, "float", "crush: bits per sample (24 is untouched)", unit="bits"),
    "crush_rate_hz": Param(16000.0, 500.0, 96000.0, 500.0, "float", "crush: reduce the sample rate to this (at or above the file's own is untouched)", unit="Hz"),
    "crush_smooth": Param(False, kind="bool", help="crush: band-limit before reducing the rate and dither the bits, so there is no aliasing"),
    "crush_jitter": Param(0.0, 0.0, 1.0, 0.05, "float", "crush: wobble the sample clock (white jitter, as a fraction of a reduced sample)"),
    # narrow
    "narrow": Param(False, kind="bool", help="stage: a narrower stereo image"),
    "width": Param(0.6, 0.0, 1.0, 0.05, "float", "narrow: 1 leaves the image alone, 0 is mono"),
    # beds
    "hiss": Param(True, kind="bool", help="bed: tape hiss, added after the stages above"),
    "hiss_db": Param(-56.0, -90.0, -20.0, 1.0, "float", "hiss: its RMS level", unit="dBFS"),
    "hiss_top_hz": Param(11000.0, 2000.0, 20000.0, 500.0, "float", "hiss: it rolls off above this", unit="Hz"),
    "hum": Param(False, kind="bool", help="bed: a steady mains hum with its harmonics"),
    "hum_hz": Param(50.0, 40.0, 70.0, 10.0, "float", "hum: the mains frequency (50 or 60)", unit="Hz"),
    "hum_db": Param(-62.0, -90.0, -20.0, 1.0, "float", "hum: its RMS level", unit="dBFS"),
    "crackle": Param(False, kind="bool", help="bed: random clicks, like dust in a groove"),
    "crackle_rate": Param(5.0, 0.0, 200.0, 0.5, "float", "crackle: how many clicks a second, on average", unit="per s"),
    "crackle_db": Param(-42.0, -80.0, -6.0, 1.0, "float", "crackle: the peak of a typical click", unit="dBFS"),
}

_OFF = {"saturation": False, "pump": False, "wobble": False, "tone": False, "band_limit": False, "dropouts": False,
        "crush": False, "narrow": False, "hiss": False, "hum": False, "crackle": False,
        "slow_cents": 0.0, "slow_percent": 0.0}


def _preset(desc, **kw):
    d = dict(_OFF)
    d.update(kw)
    d["_desc"] = desc
    return d


PRESETS = {
    "worn-cassette": _preset("a little saturation, slow wobble, a dull top end, hiss and now and then a short dropout", saturation=True,
                             drive=0.3, wobble=True, wow_cents=6.0, wow_hz=0.8, flutter_cents=1.5, flutter_hz=9.0, tone=True,
                             hf_loss_hz=7500.0, head_bump_db=1.5, bump_hz=80.0, low_cut_hz=40.0, dropouts=True, dropout_rate=4.0,
                             dropout_ms=70.0, dropout_db=10.0, dropout_dull_hz=2500.0, hiss=True, hiss_db=-56.0, hiss_top_hz=11000.0),
    "blown-tape": _preset("hard saturation, pumping, a heavy wobble, a dark top end and many dropouts", saturation=True, drive=0.85,
                          pump=True, pump_db=6.0, pump_attack_ms=6.0, pump_release_ms=150.0, wobble=True, wow_cents=14.0, wow_hz=0.7,
                          flutter_cents=4.0, flutter_hz=8.0, tone=True, hf_loss_hz=6000.0, head_bump_db=3.0, bump_hz=70.0,
                          low_cut_hz=35.0, dropouts=True, dropout_rate=10.0, dropout_ms=90.0, dropout_db=14.0,
                          dropout_dull_hz=2000.0, hiss=True, hiss_db=-48.0, hiss_top_hz=9000.0, narrow=True, width=0.7),
    "dusty-record": _preset("a slow warp, a soft top end, surface hiss and a steady crackle of clicks", saturation=True, drive=0.15,
                            wobble=True, wow_cents=3.0, wow_hz=0.56, flutter_cents=0.6, flutter_hz=6.0, tone=True,
                            hf_loss_hz=9000.0, head_bump_db=1.0, bump_hz=90.0, low_cut_hz=35.0, hiss=True, hiss_db=-58.0,
                            hiss_top_hz=9000.0, crackle=True, crackle_rate=14.0, crackle_db=-38.0),
    "thin-radio": _preset("a narrow band with a honk, some push, a little hiss, in mono", saturation=True, drive=0.5, pump=True,
                          pump_db=5.0, pump_attack_ms=5.0, pump_release_ms=200.0, band_limit=True, band_low_hz=400.0,
                          band_high_hz=3200.0, band_honk_db=3.0, hiss=True, hiss_db=-52.0, hiss_top_hz=8000.0, narrow=True,
                          width=0.0),
    "crushed-low-bit": _preset("8 bits at a low sample rate with the aliasing left in", crush=True, crush_bits=8.0,
                               crush_rate_hz=11025.0, crush_smooth=False, crush_jitter=0.0),
    "slowed-print": _preset("slow the audio by 25 cents, wear it lightly, and return it to pitch", slow_cents=25.0, saturation=True,
                            drive=0.25, wobble=True, wow_cents=3.0, wow_hz=0.7, flutter_cents=0.8, flutter_hz=9.0, tone=True,
                            hf_loss_hz=9500.0, head_bump_db=1.0, bump_hz=80.0, low_cut_hz=35.0, hiss=True, hiss_db=-62.0,
                            hiss_top_hz=11000.0),
    "april-base-redline": _preset("hot-printed broken tape with aggressive saturation, pumping, flutter and dropouts",
                                  saturation=True, drive=0.9, pump=True, pump_db=7.5, pump_attack_ms=4.0, pump_release_ms=110.0,
                                  wobble=True, wow_cents=10.0, wow_hz=0.65, flutter_cents=3.5, flutter_hz=10.5, tone=True,
                                  hf_loss_hz=6200.0, head_bump_db=3.5, bump_hz=72.0, low_cut_hz=38.0, dropouts=True,
                                  dropout_rate=7.0, dropout_ms=65.0, dropout_db=12.0, dropout_dull_hz=2200.0,
                                  hiss=True, hiss_db=-52.0, hiss_top_hz=9500.0),
    "22-over-soon-varispeed": _preset("warm slowed-print varispeed reel with gentle flutter and intimate mid-focused roll-off",
                                      slow_cents=45.0, saturation=True, drive=0.38, wobble=True, wow_cents=5.5, wow_hz=0.55,
                                      flutter_cents=1.4, flutter_hz=8.5, tone=True, hf_loss_hz=7200.0, head_bump_db=2.0,
                                      bump_hz=95.0, low_cut_hz=45.0, hiss=True, hiss_db=-58.0, hiss_top_hz=10000.0,
                                      narrow=True, width=0.82),
}


# ================================================================ effective values
def _lerp_log(a, b, t):
    """Geometric blend: a at t = 0, b at t = 1."""
    return float(a * (b / a) ** t)


def slow_cents_of(v):
    """The slowing asked for, in cents (from --slow-cents or --slow-percent); refuses both at once."""
    c, p = float(v["slow_cents"]), float(v["slow_percent"])
    if c > 0 and p > 0:
        raise CreateError("give --slow-cents or --slow-percent, not both")
    if p > 0:
        return -1200.0 * math.log2(1.0 - p / 100.0)
    return c


def reconcile(values):
    """A preset's slowing never fights what the person typed: --slow-percent given by hand drops a preset's cents, and the
    other way round."""
    g = values.given if hasattr(values, "given") else set()
    fp = values.from_preset if hasattr(values, "from_preset") else {}
    if "slow_percent" in g and "slow_cents" not in g and "slow_cents" in fp:
        values["slow_cents"] = 0.0
        fp.pop("slow_cents", None)
    if "slow_cents" in g and "slow_percent" not in g and "slow_percent" in fp:
        values["slow_percent"] = 0.0
        fp.pop("slow_percent", None)
    return values


def looseness_ms(sheet):
    """The biggest white-jitter looseness measured in the song's own players (ms), or None when none was measured."""
    roles = ((sheet or {}).get("feel") or {}).get("roles") or {}
    v = [float(r.get("jitter_ms") or 0.0) for r in roles.values() if isinstance(r, dict)]
    v = [x for x in v if x > 0]
    return max(v) if v else None


def effective(v, sr):
    """What the engine uses after --amount has scaled every stage: a dict of numbers, and `on` (the stages that do anything)."""
    a = float(v["amount"])
    top = min(20000.0, 0.45 * sr)
    nyq = 0.45 * sr
    e = {"amount": a, "on": {}}
    slow = slow_cents_of(v) * a
    e["slow_cents"] = slow
    e["keep_slow"], e["keep_length"] = bool(v["keep_slow"]), bool(v["keep_length"])
    if e["keep_slow"] and e["keep_length"]:
        raise CreateError("give --keep-slow or --keep-length, not both")
    e["pump_db"] = float(v["pump_db"]) * a if v["pump"] else 0.0
    e["pump_attack_ms"], e["pump_release_ms"] = float(v["pump_attack_ms"]), float(v["pump_release_ms"])
    e["drive"] = float(v["drive"]) * a if v["saturation"] else 0.0
    w = bool(v["wobble"])
    e["wow_cents"] = float(v["wow_cents"]) * a if w else 0.0
    e["flutter_cents"] = float(v["flutter_cents"]) * a if w else 0.0
    e["wow_hz"], e["flutter_hz"] = float(v["wow_hz"]), min(float(v["flutter_hz"]), nyq / 4.0)
    t = bool(v["tone"])
    hf = min(float(v["hf_loss_hz"]), top)
    e["hf_loss_hz"] = _lerp_log(top, hf, a) if t else top
    e["head_bump_db"] = float(v["head_bump_db"]) * a if t else 0.0
    e["bump_hz"] = float(v["bump_hz"])
    e["low_cut_hz"] = float(v["low_cut_hz"]) * a if t else 0.0
    b = bool(v["band_limit"])
    lo, hi = float(v["band_low_hz"]), min(float(v["band_high_hz"]), nyq)
    e["band_low_hz"] = _lerp_log(20.0, lo, a) if b else 0.0
    e["band_high_hz"] = _lerp_log(top, max(hi, e["band_low_hz"] * 1.5 if b else hi), a) if b else 0.0
    e["band_honk_db"] = float(v["band_honk_db"]) * a if b else 0.0
    d = bool(v["dropouts"])
    e["dropout_rate"] = float(v["dropout_rate"]) * a if d else 0.0
    e["dropout_ms"] = float(v["dropout_ms"])
    e["dropout_db"] = float(v["dropout_db"]) * a
    e["dropout_dull_hz"] = _lerp_log(top, min(float(v["dropout_dull_hz"]), top), a)
    c = bool(v["crush"])
    e["crush_bits"] = 24.0 - (24.0 - float(v["crush_bits"])) * a if c else 24.0
    rate = float(v["crush_rate_hz"])
    e["crush_rate_hz"] = _lerp_log(float(sr), rate, a) if c and rate < sr else float(sr)
    e["crush_smooth"], e["crush_jitter"] = bool(v["crush_smooth"]), float(v["crush_jitter"]) * a
    e["width"] = 1.0 + (float(v["width"]) - 1.0) * a if v["narrow"] else 1.0
    gain_db = 20.0 * math.log10(a) if a > 0 else -999.0
    e["hiss_db"] = float(v["hiss_db"]) + gain_db if v["hiss"] and a > 0 else None
    e["hiss_top_hz"] = min(float(v["hiss_top_hz"]), top)
    e["hum_db"] = float(v["hum_db"]) + gain_db if v["hum"] and a > 0 else None
    e["hum_hz"] = float(v["hum_hz"])
    e["crackle_rate"] = float(v["crackle_rate"]) * a if v["crackle"] else 0.0
    e["crackle_db"] = float(v["crackle_db"]) + gain_db if v["crackle"] and a > 0 else None
    e["wet"] = float(v["wet"])
    on = e["on"]
    on["print"] = slow > 0.01
    on["pump"] = e["pump_db"] > 0.05
    on["saturation"] = e["drive"] > 0.005
    on["wobble"] = e["wow_cents"] > 0.005 or e["flutter_cents"] > 0.005
    on["tone"] = bool(t) and (e["hf_loss_hz"] < top * 0.999 or e["head_bump_db"] > 0.01 or e["low_cut_hz"] >= 5.0)
    on["band_limit"] = b and a > 0
    on["dropouts"] = e["dropout_rate"] > 0
    on["crush"] = c and (e["crush_bits"] < 23.99 or e["crush_rate_hz"] < sr * 0.999)
    on["narrow"] = e["width"] < 0.999
    on["hiss"] = e["hiss_db"] is not None
    on["hum"] = e["hum_db"] is not None
    on["crackle"] = e["crackle_rate"] > 0 and e["crackle_db"] is not None
    return e


# ================================================================ small DSP helpers
def _sosfilt(sos, x):
    return dsp.filt(x, sos)


def resample_to(x, sr, n_out):
    """x (n, ch) played back at a different speed: the same audio over exactly n_out samples (band-limited resampling).
    The pitch changes by the ratio n_out : n, and the audio stays aligned at the start."""
    n_in = len(x)
    n_out = max(1, int(n_out))
    if n_out == n_in:
        return x
    if n_in == 0:                                          # nothing to play back: silence of the asked length
        return np.zeros((n_out, x.shape[1] if np.ndim(x) > 1 else 1))
    if n_in < 64:
        pos = np.linspace(0.0, n_in - 1, n_out)
        return np.stack([np.interp(pos, np.arange(n_in), x[:, c]) for c in range(x.shape[1])], axis=1)
    from scipy.signal import resample_poly
    fr = Fraction(n_out, n_in).limit_denominator(RESAMPLE_DENOMINATOR)        # the speed ratio to better than a ten-thousandth of a cent
    y = resample_poly(np.ascontiguousarray(x, dtype=np.float64), fr.numerator, fr.denominator, axis=0, window=("kaiser", 9.0))
    return audio.fit(y, n_out).astype(np.float64)


_KAISER_BETA = 7.0
_I0_BETA = float(np.i0(_KAISER_BETA))


def frac_read(x, pos, chunk=1 << 16):
    """x (n, ch) read at the float sample positions `pos`: an 8-tap Kaiser-windowed sinc, so a fractional delay keeps the
    top end. Positions outside the audio repeat its first or last sample. Whole-number positions return x exactly."""
    n, ch = x.shape
    pos = np.asarray(pos, np.float64)
    out_ = np.empty((len(pos), ch))
    taps = np.arange(-3, 5)
    for a in range(0, len(pos), chunk):
        p = pos[a:a + chunk]
        i0 = np.floor(p).astype(np.int64)
        f = p - i0
        t = f[:, None] - taps[None, :]
        w = np.sinc(t) * (np.i0(_KAISER_BETA * np.sqrt(np.maximum(0.0, 1.0 - (t / 4.0) ** 2))) / _I0_BETA)
        w /= w.sum(axis=1, keepdims=True)
        idx = np.clip(i0[:, None] + taps[None, :], 0, n - 1)
        out_[a:a + chunk] = np.einsum("mk,mkc->mc", w, x[idx])
    return out_


_OS_FILT = {}


def _os_filter(factor):
    """Linear-phase Kaiser FIR filter for `factor`x oversampling (~95 dB stopband, passing 95% of Nyquist)."""
    h = _OS_FILT.get(factor)
    if h is None:
        from scipy.signal import firwin
        ntaps = 481 if factor <= 4 else (120 * factor + 1)
        h = firwin(ntaps, 0.95 / factor, window=("kaiser", 10.0))
        _OS_FILT[factor] = h
    return h


def _half_band():
    return _os_filter(2)


def saturate(x, drive, oversample=True, block=1 << 20, context=4096):
    """Soft tape-style saturation. `drive` 0..1 sets how far the loudest parts (the 99.9th percentile) are pushed into a tanh
    curve (0 to 24 dB of gain ahead of it); small signals keep unity gain. With oversample the curve runs at 4x (or 8x
    above drive 0.45), so even heavy-drive harmonics do not fold back. Long audio is worked in blocks (with context on
    both sides) to keep the memory small."""
    if not x.size:
        return x
    if not np.all(np.isfinite(x)):
        x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
    if drive <= 0:
        return x
    step = max(1, len(x) // 2_000_000)
    ref = float(np.percentile(np.abs(x[::step]), 99.9))
    if ref < 1e-6:
        return x
    g = 10.0 ** (24.0 * float(drive) / 20.0)
    scale_in = g / ref
    scale_out = ref / g

    def shape(v):
        return np.tanh(v * scale_in) * scale_out

    if not oversample:
        return shape(x)
    from scipy.signal import oaconvolve
    if isinstance(oversample, bool):
        osf = 8 if float(drive) > 0.45 else 4
    else:
        osf = max(2, int(oversample))
    h = _os_filter(osf)[:, None]
    out_ = np.empty(x.shape, np.float64)
    n = len(x)
    blk = max(1, min(int(block), (1 << 20) // osf))
    ctx = max(int(context), (len(h) // (2 * osf)) + 64)
    for a in range(0, n, blk):
        b = min(n, a + blk)
        lo, hi = max(0, a - ctx), min(n, b + ctx)
        seg = np.ascontiguousarray(x[lo:hi], dtype=np.float64)
        up = np.zeros((osf * len(seg), seg.shape[1]), dtype=np.float64)
        up[::osf] = float(osf) * seg
        up = oaconvolve(up, h, axes=0, mode="same")
        np.multiply(up, scale_in, out=up)
        np.tanh(up, out=up)
        np.multiply(up, scale_out, out=up)
        dn = oaconvolve(up, h, axes=0, mode="same")[::osf]
        out_[a:b] = dn[a - lo:a - lo + (b - a)]
    return out_


def wobble_positions(n, sr, wow_cents, wow_hz, flutter_cents, flutter_hz, seed=1, take=1):
    """The read positions of the wobble: i + offset(i), and what the offset does. The offset is a sum of four steady sine
    components (a wow and a flutter, each with a weaker second partner) with seeded phases, in samples. The speed it makes is
    1 + d(offset)/di, so the pitch swings by the cents asked for. Returns (positions, info)."""
    g = R.rng(seed, take, 0, "wobble")
    ph = g.uniform(0.0, 2.0 * math.pi, 4)
    t = np.arange(n) / float(sr)
    off = np.zeros(n)
    peak_cents = 0.0
    comps = []
    for (cents, hz, partial), p0 in zip(((wow_cents, wow_hz, WOW_PARTIAL), (flutter_cents, flutter_hz, FLUTTER_PARTIAL)), (ph[0:2], ph[2:4])):
        if cents <= 0:
            continue
        a1 = cents / (1.0 + SEC_RATIO)
        for k, (c, f) in enumerate(((a1, hz), (a1 * SEC_RATIO, hz * partial))):
            s = c * math.log(2.0) / 1200.0                                   # peak speed deviation as a fraction
            amp = s / (2.0 * math.pi * f) * sr                               # peak offset in samples
            off += amp * np.sin(2.0 * math.pi * f * t + p0[k])
            comps.append({"hz": round(f, 4), "cents": round(c, 4), "peak_ms": round(amp / sr * 1000.0, 4)})
        peak_cents += cents
    info = {"components": comps, "peak_cents": peak_cents, "peak_timing_ms": float(np.max(np.abs(off)) / sr * 1000.0) if n else 0.0}
    return np.arange(n) + off, info


def _tone_sos(e, sr):
    parts = []
    if e["low_cut_hz"] >= 5.0:
        parts.append(dsp.highpass(e["low_cut_hz"], sr, 2))
    if e["head_bump_db"] > 0.01:
        parts.append(dsp.peaking(e["bump_hz"], e["head_bump_db"], 0.8, sr))
    top = min(20000.0, 0.45 * sr)
    if e["hf_loss_hz"] < top * 0.999:
        parts.append(dsp.lowpass(e["hf_loss_hz"], sr, 2))
    return np.vstack(parts) if parts else None


def _band_sos(e, sr):
    sig = dsp._sig()
    parts = []
    lo, hi = e["band_low_hz"], e["band_high_hz"]
    if lo >= 20.0:
        parts.append(sig.butter(4, lo, "highpass", fs=sr, output="sos"))
    if hi < 0.45 * sr * 0.999:
        parts.append(sig.butter(4, hi, "lowpass", fs=sr, output="sos"))
    if e["band_honk_db"] > 0.01:
        parts.append(dsp.peaking(min(1200.0, 0.4 * sr), e["band_honk_db"], 1.0, sr))
    return np.vstack(parts) if parts else None


def plan_dropouts(n, sr, rate_per_min, len_ms, depth_db, g):
    """Random dropout events: how many is Poisson (the average is rate x duration), where is uniform, and each one's length
    (50 to 150 percent of len_ms) and depth (75 to 125 percent of depth_db) is its own white draw. They never overlap: a
    dropout that would land on another is moved or left out. Returns [{start, length, depth_db}] in samples."""
    dur = n / float(sr)
    k = int(g.poisson(max(0.0, rate_per_min) * dur / 60.0))
    ev = []
    gap = int(0.05 * sr)
    for _ in range(k):
        length = int(max(8, len_ms * float(g.uniform(0.5, 1.5)) * sr / 1000.0))
        depth = float(depth_db * g.uniform(0.75, 1.25))
        if n <= length + 2 * gap:
            continue
        for _try in range(40):
            start = int(g.integers(0, n - length))
            if all(start + length + gap <= e["start"] or start >= e["start"] + e["length"] + gap for e in ev):
                ev.append({"start": start, "length": length, "depth_db": depth})
                break
    return sorted(ev, key=lambda d: d["start"])


def _dropout_shape(length, sr):
    """0..1: a fast raised-cosine in, a hold, a slower raised-cosine out."""
    att = max(2, min(int(0.006 * sr), length // 5))
    rel = max(2, min(int(0.025 * sr), length * 2 // 5))
    s = np.ones(length)
    s[:att] = 0.5 - 0.5 * np.cos(np.pi * (np.arange(att) + 0.5) / att)
    s[length - rel:] = np.minimum(s[length - rel:], 0.5 + 0.5 * np.cos(np.pi * (np.arange(rel) + 0.5) / rel))
    return s


def apply_dropouts(x, sr, events, dull_hz):
    """Inside each event the level dips by its depth and the top end is rolled off (a duller tone)."""
    if not events:
        return x
    n = len(x)
    mix = np.zeros(n)
    gdb = np.zeros(n)
    for ev in events:
        a, L = ev["start"], ev["length"]
        s = _dropout_shape(L, sr)
        seg = slice(a, a + L)
        mix[seg] = np.maximum(mix[seg], s)
        gdb[seg] = np.maximum(gdb[seg], s * ev["depth_db"])
    dull = _sosfilt(dsp.lowpass(dull_hz, sr, 2), x)
    y = (1.0 - mix)[:, None] * x + mix[:, None] * dull
    return y * (10.0 ** (-gdb / 20.0))[:, None]


def crush(x, sr, bits, rate_hz, smooth, jitter, g):
    """Sample-rate reduction (sample and hold, so the aliasing stays) then bit-depth reduction (rounding). With smooth the
    audio is band-limited before the rate is reduced and the held steps are smoothed after, and the bits are dithered
    (triangular, 1 LSB), so the damage becomes a plain softness and a steady noise instead of aliasing and distortion."""
    if not np.all(np.isfinite(x)):
        x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
    n, ch = x.shape
    if n == 0 or not rate_hz or rate_hz <= 0:              # nothing to crush, or a rate of 0 Hz (that would divide by zero)
        return x
    y = x
    sig = dsp._sig()
    if rate_hz < sr * 0.999:
        r = sr / float(rate_hz)
        sos_lp = sig.butter(8, 0.45 * rate_hz, "lowpass", fs=sr, output="sos") if smooth else None
        if smooth:
            y = sig.sosfiltfilt(sos_lp, y, axis=0) if n > 27 else _sosfilt(sos_lp, y)
        k = np.arange(int(math.ceil(n / r)) + 1)
        jit = (g.uniform(-0.5, 0.5, len(k)) * jitter) if jitter > 0 else 0.0
        src = np.clip(np.round((k + jit) * r), 0, n - 1).astype(np.int64)
        held = y[src[np.minimum(np.floor(np.arange(n) / r).astype(np.int64), len(k) - 1)]]
        y = held
        if smooth:
            y = sig.sosfiltfilt(sos_lp, y, axis=0) if n > 27 else _sosfilt(sos_lp, y)
    if bits < 23.99:
        q = 2.0 ** (float(bits) - 1.0)
        v = y * q
        if smooth:
            v = v + (g.random(v.shape) - g.random(v.shape))
        y = np.clip(np.round(v), -q, q - 1.0) / q
    return y


def narrow(x, width):
    if x.shape[1] < 2:
        return x
    m, s = (x[:, 0] + x[:, 1]) / 2.0, (x[:, 0] - x[:, 1]) / 2.0 * width
    y = x.copy()
    y[:, 0], y[:, 1] = m + s, m - s
    return y


def pump(x, sr, depth_db, attack_ms, release_ms):
    """Compression pumping: a 4:1 compressor whose threshold is set so the loudest parts (the 99th percentile of the level)
    are pushed down by about depth_db, with a slow release so the level swells back between hits. Returns (audio, gain curve dB)."""
    if not np.all(np.isfinite(x)):
        x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
    lvl = dsp.db(np.max(np.abs(x), axis=1))
    live = lvl[lvl > -70.0]
    if len(live) < 16:
        return x, np.zeros(len(x))
    ratio = 4.0
    p99 = float(np.percentile(live, 99.0))
    thr = p99 - depth_db / (1.0 - 1.0 / ratio)
    return dsp.compress(x, sr, thr, ratio, attack_ms, release_ms, knee_db=6.0, detector="peak", block=16)


# ---------------------------------------------------------------- the beds
def _set_rms(a, level_db):
    r = float(np.sqrt(np.mean(a ** 2))) if a.size else 0.0
    return a * (10.0 ** (level_db / 20.0) / r) if r > 0 else a


def make_hiss(n, ch, sr, level_db, top_hz, g):
    """White noise a little lighter in the lows, rolled off at the top, at exactly level_db RMS (dBFS)."""
    w = g.standard_normal((n, ch))
    sos = np.vstack([dsp.shelf(1200.0, -5.0, sr, high=False), dsp.lowpass(top_hz, sr, 2)])
    return _set_rms(_sosfilt(sos, w), level_db)


def make_hum(n, ch, sr, level_db, hz, g):
    """A steady mains hum: the fundamental and three harmonics, the same in every channel, at level_db RMS."""
    t = np.arange(n) / float(sr)
    ph = g.uniform(0.0, 2.0 * math.pi, len(HUM_HARMONICS))
    h = np.zeros(n)
    for k, (amp, p) in enumerate(zip(HUM_HARMONICS, ph)):
        f = hz * (k + 1)
        if f < 0.45 * sr:
            h += amp * np.sin(2.0 * math.pi * f * t + p)
    return np.repeat(_set_rms(h, level_db)[:, None], ch, axis=1)


def make_crackle(n, ch, sr, rate, level_db, g):
    """Random clicks: how many is Poisson, where is uniform, how loud is exponential (many small, a few big, none over
    4x the typical one), and about one in five is a longer pop. Each click is a one-sample spike with a short, zero-area
    tail. The typical click's peak is level_db. Returns (audio, clicks per channel)."""
    sig = dsp._sig()
    out_ = np.zeros((n, ch))
    counts = []
    typical = 10.0 ** (level_db / 20.0)
    for c in range(ch):
        k = int(g.poisson(max(0.0, rate) * n / float(sr)))
        counts.append(k)
        if k == 0:
            continue
        pos = g.integers(0, n, k)
        amp = np.minimum(g.exponential(1.0, k), CRACKLE_CAP) * np.where(g.random(k) < 0.5, -1.0, 1.0) * typical
        pop = g.random(k) < 0.2
        for sel, tau_ms in ((~pop, 0.15), (pop, 0.8)):
            if not sel.any():
                continue
            imp = np.zeros(n)
            np.add.at(imp, pos[sel], amp[sel])
            a = math.exp(-1.0 / (tau_ms / 1000.0 * sr))
            out_[:, c] += sig.lfilter([1.0, -1.0], [1.0, -a], imp)
    return out_, counts


def make_beds(n, ch, sr, e, seed, take, info):
    """The hiss, hum and crackle beds, summed (n, ch), with what each one measured recorded in `info`."""
    bed = np.zeros((n, ch))
    if e["on"]["hiss"]:
        h = make_hiss(n, ch, sr, e["hiss_db"], e["hiss_top_hz"], R.rng(seed, take, 0, "hiss"))
        bed += h
        info["hiss_db"] = rms_db(h)
    if e["on"]["hum"]:
        h = make_hum(n, ch, sr, e["hum_db"], e["hum_hz"], R.rng(seed, take, 0, "hum"))
        bed += h
        info["hum_db"] = rms_db(h)
    if e["on"]["crackle"]:
        c, counts = make_crackle(n, ch, sr, e["crackle_rate"], e["crackle_db"], R.rng(seed, take, 0, "crackle"))
        bed += c
        info["crackle_clicks"] = int(sum(counts))
        info["crackle_per_second"] = float(sum(counts)) / max(1e-9, ch * n / float(sr))
    return bed


def rms_db(a):
    r = float(np.sqrt(np.mean(np.asarray(a, np.float64) ** 2))) if np.size(a) else 0.0
    return float(20.0 * math.log10(r)) if r > 1e-12 else -120.0


# ================================================================ the chain
def wear(x, sr, e, seed=1, take=1, info=None):
    """The wear stages on x (n, ch) float64, in signal-flow order (no print, no beds). Returns the worn audio, same length."""
    info = {} if info is None else info
    on = e["on"]
    y = x
    if on["pump"]:
        y, gr = pump(y, sr, e["pump_db"], e["pump_attack_ms"], e["pump_release_ms"])
        info["pump_max_gain_reduction_db"] = float(-np.min(gr)) if len(gr) else 0.0
    if on["saturation"]:
        y = saturate(y, e["drive"])
    if on["wobble"]:
        pos, w = wobble_positions(len(y), sr, e["wow_cents"], e["wow_hz"], e["flutter_cents"], e["flutter_hz"], seed, take)
        y = frac_read(y, pos)
        info["wobble"] = w
    if on["tone"]:
        sos = _tone_sos(e, sr)
        if sos is not None:
            y = _sosfilt(sos, y)
    if on["band_limit"]:
        sos = _band_sos(e, sr)
        if sos is not None:
            y = _sosfilt(sos, y)
    if on["dropouts"]:
        ev = plan_dropouts(len(y), sr, e["dropout_rate"], e["dropout_ms"], e["dropout_db"], R.rng(seed, take, 0, "dropouts"))
        y = apply_dropouts(y, sr, ev, e["dropout_dull_hz"])
        info["dropouts"] = [{"start_sec": round(d["start"] / sr, 4), "length_ms": round(d["length"] / sr * 1000.0, 2),
                             "depth_db": round(d["depth_db"], 2)} for d in ev]
    if on["crush"]:
        y = crush(y, sr, e["crush_bits"], e["crush_rate_hz"], e["crush_smooth"], e["crush_jitter"], R.rng(seed, take, 0, "crush"))
    if on["narrow"]:
        y = narrow(y, e["width"])
    return y


def process(x, sr, v, seed=1, take=1, keep=None):
    """The whole job on x (n, ch): the print, the wear, the beds, the blend, the level match and the peak guard.
    `v` is the resolved settings (PARAMS). `keep`, if given, is a function keep(audio, zero=False) that puts the kept-clean bars back
    (see main): it is applied before the level is matched, so the match and the peak guard see what is really in the file
    (zero=True gives the same bars of a bed, which are silent there). Returns (audio float32, info). Same inputs, same bytes."""
    ref = np.nan_to_num(np.asarray(x, np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    if ref.ndim == 1:
        ref = ref[:, None]
    n, ch = ref.shape
    e = effective(v, sr)
    info = {"effective": {k: val for k, val in e.items() if k != "on"}, "stages_on": [s for s in STAGES if e["on"].get(s)]}
    on = e["on"]
    wet = e["wet"]
    if (e["keep_slow"] or e["keep_length"]) and not on["print"]:
        raise CreateError("--keep-slow and --keep-length need a print: give --slow-cents or --slow-percent (and an --amount above 0)")
    if e["keep_slow"] and wet < 0.999:
        raise CreateError("--wet blends with the source, which is a different length with --keep-slow: use --wet 1")
    if on["print"]:
        ratio = 2.0 ** (-e["slow_cents"] / 1200.0)                       # the speed of the slowed playback
        n_slow = int(round(n / ratio))
        info["print"] = {"cents": e["slow_cents"], "speed": ratio, "slowed_samples": n_slow, "slowed_seconds": n_slow / float(sr)}
        s = wear(resample_to(ref.astype(np.float64), sr, n_slow), sr, e, seed, take, info)
        if e["keep_slow"]:
            bed = make_beds(n_slow, ch, sr, e, seed, take, info)
            info["print"]["kept"] = "slow"
        elif e["keep_length"]:
            s = audio.stretch_to(s, sr, n / float(sr)).astype(np.float64)
            bed = make_beds(n, ch, sr, e, seed, take, info)
            info["print"]["kept"] = "length"
        else:
            bed = make_beds(n_slow, ch, sr, e, seed, take, info)
            s = resample_to(s, sr, n)
            bed = resample_to(bed, sr, n)
            info["print"]["kept"] = "pitch"
        if info["print"]["kept"] != "slow" and n_slow != n:
            k = n / float(n_slow)                  # the dropouts were placed on the slow clock: say where they are in the file
            for d in info.get("dropouts", []):
                d["start_sec"], d["length_ms"] = round(d["start_sec"] * k, 4), round(d["length_ms"] * k, 2)
    else:
        s = wear(ref.astype(np.float64), sr, e, seed, take, info)
        bed = make_beds(n, ch, sr, e, seed, take, info)
    # The level match moves the worn SIGNAL only: the beds stay at the level they were asked for (a heavy drive makes the
    # signal quieter, and matching the sum would turn the hiss up with it). The signal's gain is found by measuring the sum.
    dry = ref.astype(np.float64) * (1.0 - wet) if wet < 0.999 else None
    sig, bed = s * wet, bed * wet
    del s
    gain = 0.0
    if v["match"]:
        slope, last = 1.0, None                  # how much of the gain reaches the loudness (less than 1 when bars are kept clean)
        for _ in range(12):
            total = sig * 10.0 ** (gain / 20.0) + bed
            if dry is not None:
                total += dry
            if keep is not None:
                total = keep(total)
            g = audio.loudness_match(total, ref, sr)[1]
            del total
            if abs(g) < 0.02 or gain + g < -40.0:
                break
            if last is not None and abs(gain - last[0]) > 1e-6:
                slope = min(1.2, max(0.05, (last[1] - g) / (gain - last[0])))
            last = (gain, g)
            gain = min(60.0, gain + g / slope)
    s = sig * 10.0 ** (gain / 20.0) + bed
    # Clean 5 ms half-cosine end fade-out when continuous/ringing/bed stages are active
    # so degraded takes end cleanly at 0.0 without breaking dry bypass, wet linearity, or in-place stages.
    if len(s) >= 8 and any(
        on.get(st) for st in ("print", "pump", "saturation", "wobble", "tone", "band_limit", "hiss", "hum", "crackle")
    ):
        fade_n = min(len(s) // 4, max(2, int(round(0.005 * sr))))
        ramp = 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, fade_n, dtype=np.float64)))
        s[-fade_n:] *= ramp[:, None]
    if dry is not None:
        s += dry
    del sig, dry
    if keep is not None:
        s = keep(s)
        bed = keep(bed, zero=True)
    bed_g = bed
    del bed
    out_ = audio.peak_guard(s.astype(np.float32), -1.0, sr)
    del s
    info["level_gain_db"] = float(gain)
    info["samples"], info["seconds"] = len(out_), len(out_) / float(sr)
    info["bed_rms_db"] = rms_db(bed_g)
    info["true_peak_db"] = float(audio.true_peak_db(out_, sr))
    info["lufs"] = float(dsp.lufs(np.asarray(out_, np.float64), sr))
    return out_, info


# ================================================================ bars: protect and lock
def bar_spans(timemap, sr, bars, n, n_bars=None):
    """The sample ranges (a, z) of the bars in `bars`, one per run of neighbouring bars, clipped to n samples."""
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
    spans = []
    for b0, b1 in runs:
        a, z = audio.bars_to_samples(timemap, b0, b1, sr, n_bars)
        a, z = max(0, min(a, n)), max(0, min(z, n))
        if z > a:
            spans.append((a, z))
    return spans


def keep_locked_bars(new, base, timemap, sr, bars, fade_ms=10.0, n_bars=None):
    """Put `base` back over the bars in `bars` (a list of bar numbers) of `new`, in place on a copy: inside the bars the
    result is base exactly, with short equal-power fades just outside each run of bars. base None means silence."""
    out_ = np.array(new, copy=True)
    f = max(1, int(round(fade_ms / 1000.0 * sr)))
    last = len(out_)

    def b(lo, hi):
        return np.zeros_like(new[lo:hi]) if base is None else base[lo:hi]
    for a, z in bar_spans(timemap, sr, bars, last, n_bars):
        out_[a:z] = b(a, z)
        fa = min(f, a)
        if fa > 0:
            fin, fout = audio.fade_curve(fa, "in")[:, None], audio.fade_curve(fa, "out")[:, None]
            out_[a - fa:a] = b(a - fa, a) * fin + new[a - fa:a] * fout
        fz = min(f, last - z)
        if fz > 0:
            fin, fout = audio.fade_curve(fz, "in")[:, None], audio.fade_curve(fz, "out")[:, None]
            out_[z:z + fz] = b(z, z + fz) * fout + new[z:z + fz] * fin
    return out_


def split_dropouts(drops, spans, sr):
    """Sort the dropouts into those still in the audio and those that fell wholly inside the kept bars (and so are not in the
    file: the source was put back over them). One that is only partly inside stays, marked partly_in_kept_bars. spans are
    sample ranges. Returns (in_the_audio, removed)."""
    kept, gone = [], []
    for d in drops:
        a = d["start_sec"] * sr
        z = a + d["length_ms"] / 1000.0 * sr
        if any(lo <= a and z <= hi for lo, hi in spans):
            gone.append(d)
        else:
            if any(a < hi and z > lo for lo, hi in spans):
                d = dict(d, partly_in_kept_bars=True)
            kept.append(d)
    return kept, gone


# ================================================================ the report
def _hz(v):
    return f"{v / 1000.0:.1f} kHz" if v >= 1000 else f"{v:.0f} Hz"


def _in_blend(e, level_db):
    """With --wet below 1 the beds are part of the worn result, so the blend lowers them too: say the level that is in the file."""
    if e["wet"] >= 0.999:
        return ""
    return f" ({level_db + 20.0 * math.log10(max(e['wet'], 1e-6)):.1f} in the result, because --wet {e['wet']:.2f} lowers the beds with the worn sound)"


def stage_lines(e, info, sr, seconds):
    """Plain sentences, one per stage that is on, in signal-flow order, with what was measured where there is something."""
    L = []
    on = e["on"]
    if on["print"]:
        p = info.get("print", {})
        pct = (1.0 - 2.0 ** (-e["slow_cents"] / 1200.0)) * 100.0
        kept = {"pitch": "then brought back to pitch and to the source's length",
                "length": "then stretched back to the source's length, so it stays lower in pitch",
                "slow": f"and left slowed: lower in pitch and {p.get('slowed_seconds', 0):.3f} s long instead of {seconds:.3f} s"}.get(p.get("kept"), "")
        L.append(f"print        slowed by {e['slow_cents']:.1f} cents ({pct:.2f} percent of speed), worn at the slower speed, {kept}")
    if on["pump"]:
        m = info.get("pump_max_gain_reduction_db")
        L.append(f"pump         the loudest parts pushed down about {e['pump_db']:.1f} dB, grabbing in {e['pump_attack_ms']:.1f} ms and "
                 f"swelling back over {e['pump_release_ms']:.0f} ms" + (f"; the deepest push was {m:.1f} dB" if m is not None else ""))
    if on["saturation"]:
        osf = 8 if e["drive"] > 0.45 else 4
        L.append(f"saturation   drive {e['drive']:.2f}: the loudest parts are pushed up to {24.0 * e['drive']:.1f} dB into a soft curve, "
                 f"run at {osf}x the sample rate")
    if on["wobble"]:
        w = info.get("wobble", {})
        L.append(f"wobble       wow up to {e['wow_cents']:.1f} cents at {e['wow_hz']:.2f} Hz, flutter up to {e['flutter_cents']:.1f} cents at "
                 f"{e['flutter_hz']:.1f} Hz; the timing moves at most {w.get('peak_timing_ms', 0.0):.2f} ms either way (centred)")
    if on["tone"]:
        bits = []
        if e["hf_loss_hz"] < min(20000.0, 0.45 * sr) * 0.999:
            bits.append(f"the top rolls off above {_hz(e['hf_loss_hz'])} (12 dB per octave)")
        if e["head_bump_db"] > 0.01:
            bits.append(f"a {e['head_bump_db']:.1f} dB bump at {_hz(e['bump_hz'])}")
        if e["low_cut_hz"] >= 5.0:
            bits.append(f"a low cut at {_hz(e['low_cut_hz'])}")
        L.append("tone         " + ", ".join(bits))
    if on["band_limit"]:
        L.append(f"band-limit   {_hz(e['band_low_hz'])} to {_hz(e['band_high_hz'])} (24 dB per octave)"
                 + (f", a {e['band_honk_db']:.1f} dB honk near 1.2 kHz" if e["band_honk_db"] > 0.01 else ""))
    if on["dropouts"]:
        d = info.get("dropouts", [])
        r = info.get("dropouts_removed")
        s = (f"dropouts     {len(d)} in {seconds:.1f} s (about {e['dropout_rate']:.1f} a minute was asked"
             + (f"; {len(r)} more fell in the bars kept clean and are not in the audio" if r else "") + "), each about "
             f"{e['dropout_ms']:.0f} ms and {e['dropout_db']:.0f} dB deep, duller above {_hz(e['dropout_dull_hz'])} inside")
        if d:
            s += "; at " + ", ".join(f"{x['start_sec']:.2f} s" for x in d[:10]) + (" ..." if len(d) > 10 else "")
        L.append(s)
    if on["crush"]:
        bits = []
        if e["crush_bits"] < 23.99:
            bits.append(f"{e['crush_bits']:.1f} bits")
        if e["crush_rate_hz"] < sr * 0.999:
            bits.append(f"sample rate down to {_hz(e['crush_rate_hz'])}")
        L.append("crush        " + " and ".join(bits) + (", band-limited and dithered (no aliasing)" if e["crush_smooth"]
                                                        else ", aliasing left in on purpose")
                 + (f", clock jitter {e['crush_jitter']:.2f}" if e["crush_jitter"] > 0 else ""))
    if on["narrow"]:
        L.append(f"narrow       stereo width {e['width']:.2f}" + (" (mono)" if e["width"] < 0.005 else ""))
    if on["hiss"]:
        L.append(f"hiss         {e['hiss_db']:.1f} dBFS RMS{_in_blend(e, e['hiss_db'])}, rolling off above {_hz(e['hiss_top_hz'])}")
    if on["hum"]:
        L.append(f"hum          {e['hum_db']:.1f} dBFS RMS{_in_blend(e, e['hum_db'])} at {e['hum_hz']:.0f} Hz with three harmonics")
    if on["crackle"]:
        c = info.get("crackle_clicks")
        L.append(f"crackle      about {e['crackle_rate']:.1f} clicks a second, a typical click peaking at {e['crackle_db']:.1f} dBFS"
                 + (f"; {c} placed over the whole file" if c is not None else "")
                 + ("" if e["wet"] >= 0.999 else f"; --wet {e['wet']:.2f} lowers the clicks with the worn sound")
                 + ("; some may fall in the bars kept clean, where the source was put back" if info.get("kept_bars") else ""))
    if not L:
        L.append("(no stage is doing anything: the result is the source, level-matched)")
    return L


def parse_bars(text, flag):
    """Bar numbers like 3,4,9-12 from the shared parser, with errors that name the option the person typed."""
    try:
        return out.parse_lock(text)
    except CreateError as ex:
        raise CreateError(str(ex).replace("--lock", flag)) from None


def _safe_stem(path):
    s = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(path).stem).strip("._-")[:60]
    return s or "audio"


def _previous_wav(run):
    p = run.previous()
    if p is None:
        return None
    for t in p["manifest"].get("takes", []):
        if t["n"] == p["take"]:
            for f in t["files"]:
                if f["kind"] == "wav" and (p["folder"] / f["name"]).is_file():
                    return p["folder"] / f["name"], p["take"]
    return None


def main(argv=None):
    ap = out.parser("degrade", __doc__, PARAMS, PRESETS, takes=1)
    ap.add_argument("src", metavar="SRC", help="the audio file to wear (any format hypnomix reads, up to 10 minutes)")
    ap.add_argument("--protect", default="", metavar="BARS",
                    help="bars to leave clean, as 3,4,9-12 (the source, with short equal-power fades); needs --sheet")
    a = ap.parse_args(argv)
    values = reconcile(params.resolve(a, PARAMS, PRESETS))
    shown_keys = set(values.given) | set(values.from_preset) | {"amount", "wet", "match"}
    full_report = values.report
    values.report = lambda only=None: full_report(only=shown_keys) + (
        ["  (every other option is at its default: the worn-cassette numbers)"] if not values.preset else [])
    run = out.Run.from_args("degrade", a, values)
    slow_cents_of(values)                                               # refuses --slow-cents with --slow-percent
    y, sr = audio.load(a.src, dtype=np.float32)
    n = len(y)
    if n == 0:
        raise CreateError(f"{Path(a.src).name} holds no audio")
    if n / float(sr) > MAX_MINUTES * 60.0:
        raise CreateError(f"{Path(a.src).name} is {n / sr / 60.0:.1f} minutes long: degrade works on up to {MAX_MINUTES:.0f} minutes, "
                          f"cut it into parts first")
    if values["keep_slow"] and values["keep_length"]:
        raise CreateError("give --keep-slow or --keep-length, not both")
    protect = parse_bars(a.protect, "--protect")
    needs_bars = bool(protect or run.lock)
    sheet = run.load_sheet(required=False, need_chords=False) if (a.sheet or needs_bars) else None
    if needs_bars and sheet is None:
        raise CreateError("--protect and --lock name bars of the song, so they need its lead sheet: give --sheet PATH")
    tm = run.timemap() if sheet is not None else None
    if protect:
        run.check_bars(protect, what="--protect")
    prev = None
    if run.lock:
        try:
            run.need_lock_source()                                       # marks --lock as read; this tool keeps audio, not notes
        except CreateError:
            pass
        if not run.writing:
            raise CreateError("--lock keeps bars from the previous take written in --out: give --out DIR (the same folder as before)")
        prev = _previous_wav(run)
        if prev is None:
            raise CreateError(f"--lock found no earlier hypnomix degrade run with a take in {run.out.name}: make one first with --out, "
                              f"then lock the bars you like")
        if values["keep_slow"]:
            raise CreateError("--lock cannot be used with --keep-slow: the audio is a different length")
    if protect and values["keep_slow"]:
        raise CreateError("--protect cannot be used with --keep-slow: the audio is a different length")
    stem = _safe_stem(a.src)
    seconds = n / float(sr)
    e0 = effective(values, sr)
    run.title(f"{Path(a.src).name}")
    lufs_in = float(dsp.lufs(y.astype(np.float64), sr))
    tp_in = float(audio.true_peak_db(y, sr))
    run.say(f"Source: {Path(a.src).name}, {seconds:.2f} s, {sr} Hz, {'mono' if y.shape[1] == 1 else 'stereo' if y.shape[1] == 2 else str(y.shape[1]) + ' channels'}, "
            f"{lufs_in:.1f} LUFS, true peak {tp_in:.1f} dBTP")
    start = values.preset or "worn-cassette (the default)"
    run.say(f"Starting point: {start}; amount {values['amount']:.2f}, wet {values['wet']:.2f}"
            + (", level-matched to the source" if values["match"] else ", NOT level-matched"))
    if values["amount"] <= 0.0:
        run.warn("--amount 0 changes nothing: the result is the source")
    if tp_in > -1.0:
        run.warn(f"the source's true peak is {tp_in:.1f} dBTP, above the -1 dBTP ceiling: the result is limited to -1 dBTP")
    if (values["keep_length"] and e0["on"]["print"]):
        run.warn(audio.engine_note())
    measured = []
    base_prev = audio.fit(audio.load(prev[0], sr=sr, dtype=np.float32)[0], n) if prev else None
    shown = False
    n_bars = len(sheet["bars"]) if sheet is not None else None
    spans = bar_spans(tm, sr, sorted(set(protect) | set(run.lock)), n, n_bars) if (protect or prev is not None) else []

    def keep(new, zero=False):
        r = new
        if protect:
            r = keep_locked_bars(r, None if zero else y, tm, sr, protect, n_bars=n_bars)
        if prev is not None:
            r = keep_locked_bars(r, None if zero else base_prev, tm, sr, run.lock, n_bars=n_bars)
        return r
    for take in run.take_numbers():
        res, info = process(y, sr, values, run.seed, take, keep=keep if (protect or prev is not None) else None)
        if spans:
            info["kept_bars"] = True
            if "dropouts" in info:
                info["dropouts"], info["dropouts_removed"] = split_dropouts(info["dropouts"], spans, sr)
        e = effective(values, sr)
        loose = looseness_ms(sheet)
        w = info.get("wobble")
        if loose is not None and w and w["peak_timing_ms"] > 3.0 * loose:
            run.warn(f"the wobble moves the timing by up to {w['peak_timing_ms']:.2f} ms, more than three times your players' own measured "
                     f"looseness ({loose:.2f} ms): lower --wow-cents and --flutter-cents if the part should stay tight")
        if not shown:
            for l in stage_lines(e, info, sr, seconds):
                run.say("  " + l)
            shown = True
        elif len(run.take_numbers()) > 1:
            if info.get("dropouts") is not None:
                run.say(f"  take {take}: {len(info['dropouts'])} dropout(s)" + (" at " + ", ".join(f"{d['start_sec']:.2f} s" for d in info["dropouts"][:10]) if info["dropouts"] else ""))
        name = f"{stem}-degraded-take{take}.wav"
        exact = len(res) == n
        run.say(f"Take {take} -> {name}: {len(res) / sr:.3f} s ({len(res)} samples)"
                + (", exactly the source's length" if exact else f", NEW length (the source is {n} samples)")
                + f"; {info['lufs']:.1f} LUFS (source {lufs_in:.1f}), true peak {info['true_peak_db']:.1f} dBTP"
                + (f", level gain {info['level_gain_db']:+.1f} dB" if values["match"] else ""))
        if e["on"]["hiss"] or e["on"]["hum"] or e["on"]["crackle"]:
            run.say(f"  added beds: {info['bed_rms_db']:.1f} dBFS RMS in all (hiss, hum and crackle together)")
        events = {"source": Path(a.src).name, "take": take, "seed": run.seed, "seconds": info["seconds"], "samples": info["samples"],
                  "exact_length": exact, "lufs": info["lufs"], "lufs_source": lufs_in, "true_peak_db": info["true_peak_db"],
                  "level_gain_db": info["level_gain_db"], "bed_rms_db": info["bed_rms_db"], "stages_on": info["stages_on"],
                  "dropouts": info.get("dropouts", []), "dropouts_removed_by_kept_bars": info.get("dropouts_removed", []),
                  "crackle_clicks": info.get("crackle_clicks"),
                  "wobble": info.get("wobble"), "print": info.get("print"), "pump_max_gain_reduction_db": info.get("pump_max_gain_reduction_db"),
                  "protected_bars": protect, "locked_bars": run.lock, "effective": info["effective"]}
        run.write_wav(name, res, sr, take=take, bits=24, seconds=round(len(res) / float(sr), 3))
        run.write_json(f"{stem}-degraded-take{take}.events.json", events, take=take)
        measured.append(events)
    if protect:
        run.say(f"Bars kept clean (--protect): {out._ranges(protect)}")
    if run.lock:
        run.say(f"Bars kept from take {prev[1]} of the previous run (--lock): {out._ranges(run.lock)}")
    run.say("Checked by measurement (levels, rates, counts, lengths, the peak). Nothing here was judged by ear: listen before you keep it.")
    run.finish({"source": Path(a.src).name, "source_seconds": seconds, "source_lufs": lufs_in, "results": measured})
    return 0
