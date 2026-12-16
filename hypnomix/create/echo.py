"""echo: a delay whose repeats land on the song's own rhythm, rendered offline into a NEW file.

    hypnomix echo SRC.wav --sheet sheet.json                     print what it would make (the delay time bar by bar) and write nothing
    hypnomix echo SRC.wav --sheet sheet.json --preset dotted-eighth --out DIR        write DIR/echo-1/SRC-echo-take1.wav
    hypnomix echo SRC.wav --sheet sheet.json --time 1/8t --pingpong 1 --feedback 0.5 --out DIR
    hypnomix echo VOCAL.wav --sheet sheet.json --preset vocal-throw --out DIR        repeats only on the last word of each phrase
    hypnomix echo SRC.wav --bpm 92 --time 350ms --out DIR                            no lead sheet: a steady tempo, or plain ms

WHAT IT DOES
  It reads ONE audio file (a part, a stem, a mix) and renders its echoes: the repeats alone ("wet only", the default, to drop on a
  new track or a return) or blended with the untouched source (--mix 0 to 1: 1 is repeats alone; equal power). Everything is made
  by rule from numbers, offline: no model, no sample, no loop, nothing downloaded.
  TIME is a note value: --time 1/4, 1/8, 1/16, 1/8d (dotted), 1/8t (triplet), 3/16 ..., or 350ms for plain milliseconds, or auto
  (dotted eighths in straight bars, triplet eighths in bars the lead sheet marks as triplet). A note value is turned into
  seconds through the lead sheet's TEMPO MAP, bar by bar, so on a song whose tempo wanders the repeats stay on the beat: a repeat
  of a sound at beat 12 lands at beat 12 plus the note value, wherever that falls in seconds. The delay time moves in small steps
  (never more than 0.3 ms from the exact value). A small step is a slow glide of the one delay (a raised cosine over up to 120 ms: a
  few cents of pitch at most, and the level of a held note does not move); a big jump, such as a tempo change in the song, is a
  12 ms crossfade between two readers. Nothing clicks. --swing (or --swing-from-feel: the swing your own drums were measured to play) puts the repeats
  of eighth and sixteenth notes on the swung grid: the delay alternates long and short.
  FEEDBACK (--feedback, at most 0.95: below 1 by design, with a soft limiter as a second guard) sends the repeats round again.
  Every pass goes through a low cut and a high cut (--low-cut, --high-cut), so each repeat is darker than the last, and an optional
  soft saturation (--drive). --pingpong 1 sends the repeats left, right, left ...; 0.5 half way. --wow and --flutter (with --wow-hz,
  --flutter-hz) move the delay time like worn tape: a few steady sines with seeded phases (no random drift: the report says
  how far the timing moves, in ms and cents). --duck pushes the repeats down while the dry source plays and lets them back in the
  gaps (--duck-attack, --duck-release).
  MULTI-TAP: --taps "3/16:1, 1/4:0.7:-0.5" is a first pass of several taps, each time[:level[:pan]] (pan -1 left to 1 right);
  the feedback then recirculates the whole pattern every --loop-time (by default the longest tap).
  THROW: --throw phrase opens the send only on the last --throw-beats of each vocal phrase of the lead sheet (the last word); --throw
  bars with --throw-bars 5,9-12 opens it for those bars. The repeats of what was let in ring on as usual; nothing is repeated
  before the first window opens.

STARTING POINTS (--preset): dotted-eighth, ping-pong-quarters, triplet-bounce, slap-back, worn-tape, vocal-throw, ducked-trail,
  swung-eighths, three-tap-cascade, long-fade. A starting point only fills the options you left alone.

WHAT IT READS
  The audio file SRC (any format hypnomix reads, up to 8 minutes); mono becomes stereo. --sheet SHEET gives the tempo map (and
  the bar lines, the vocal phrases for --throw phrase, the measured feel for --swing-from-feel). Without a sheet, --bpm gives a
  steady tempo, and a time in ms needs neither. It never reads the song's chords.

WHAT IT WRITES
  Nothing, unless --out DIR is given. With --out: DIR/echo-<n>/ holds, for each take, SRC-echo-take<N>.wav (24-bit stereo; --bits
  16 or 32), SRC-echo-take<N>.taps.txt (the delay time of every bar, in ms), an events file (what was measured), a .prov.json beside
  each file and manifest.json. A file that exists is never written over and SRC is never touched. The length is exactly the source
  plus the tail (the tail is said; --tail sets it). The true peak is at or under -1 dBTP (the report says if the limiter acted).
  The repeats keep their natural level (the first repeat is the source, times --level): matching a delay's loudness to its source
  would defeat the point of a delay. --match-level does it anyway, for a blend at a known ratio.
  --takes N makes N variants (1 by default; they differ only in the phases of the tape wobble, so without --wow or --flutter
  they would be identical: then one take is written and the report says so). --lock 3,4 keeps those bars from the
  previous take written in --out (short equal-power fades at the edges); it needs --sheet.

CHECKED BY MEASUREMENT, NOT BY EAR
  The report gives the delay time bar by bar, the tempo it followed, the most the timing was moved (wobble), the level of the
  repeats against the source, the true peak and how far down the tail ends. Silence in gives silence out. The same seed gives the same
  file, byte for byte. Whether it SOUNDS right for the music is for your ears: listen before you keep it.

WHAT IT NEVER DOES
  It never writes over a file or changes SRC, never uses a model, a sample or a loop that hypnomix did not make, never generates
  correlated random timing drift (the wobble is a few steady sines), and never lets a feedback loop reach a gain of 1.
"""
import math
import re
from pathlib import Path

import numpy as np

from hypnomix.create import lazy_module
sg = lazy_module("scipy.signal")                      # imported when first used: -h stays fast

from hypnomix.core import dsp
from hypnomix.create import CreateError, audio, out, params, reverb as RV, rng as R, sheet as S
from hypnomix.create.params import Param

CONTROL_MS = 2.5                      # the exact delay time is looked at this often
TOL_MS = 0.3                          # and followed to within this
FADE_MS = 12.0                        # a big jump in the delay time (a tempo change) is a crossfade this long
GLIDE_MS = 120.0                      # a small step in the delay time is a glide of the one reader this long (at most)
GLIDE_MAX_MS = 1.5                    # a step up to this size glides; a bigger one crossfades
WOW_CENTS, FLUTTER_CENTS = 8.0, 6.0   # the pitch wobble at --wow 1 and --flutter 1 (peak)

PARAMS = {
    "time": Param("1/8d", kind="str",
                  help="the delay time as a note value (1/4, 1/8, 1/8d dotted, 1/8t triplet, 1/16, 3/16 ...), 'auto' (dotted eighths in "
                       "straight bars, triplet eighths in triplet bars), or milliseconds like 350ms"),
    "taps": Param("", kind="str",
                  help="a multi-tap first pass, like '3/16:1, 1/4:0.7:-0.5' (time:level:pan, up to 8 taps); empty = one tap at --time"),
    "loop_time": Param("", kind="str", help="the feedback loop's time (a note value or ms) when it should differ from --time or the longest tap"),
    "feedback": Param(0.4, 0.0, 0.95, 0.05, "float", "how much of each repeat goes round again (0 one repeat; capped at 0.95, below 1)"),
    "pingpong": Param(0.0, 0.0, 1.0, 0.05, "float", "send the repeats left, right, left ... (0 off, 1 fully)"),
    "low_cut": Param(150.0, 20.0, 1000.0, 10.0, "float", "high-pass in the loop: the repeats lose their low end", unit="Hz"),
    "high_cut": Param(5000.0, 500.0, 20000.0, 100.0, "float", "low-pass in the loop: each repeat is darker than the last", unit="Hz"),
    "drive": Param(0.0, 0.0, 1.0, 0.05, "float", "soft saturation in the loop (0 off), relative to the source's own level"),
    "wow": Param(0.0, 0.0, 1.0, 0.05, "float", "slow tape wobble of the delay time (1 is about 8 cents of pitch at the wobble rate)"),
    "flutter": Param(0.0, 0.0, 1.0, 0.05, "float", "fast tape flutter of the delay time (1 is about 6 cents)"),
    "wow_hz": Param(0.8, 0.2, 3.0, 0.05, "float", "the rate of the slow wobble", unit="Hz"),
    "flutter_hz": Param(8.5, 4.0, 14.0, 0.5, "float", "the rate of the fast flutter", unit="Hz"),
    "swing": Param(0.5, 0.5, 0.75, 0.01, "float", "put eighth and sixteenth repeats on a swung grid: where the off-beat eighth falls in the beat (0.5 straight, 0.667 triplet feel)"),
    "swing_from_feel": Param(False, kind="bool", help="use the swing measured from your own drums in the lead sheet (an explicit --swing wins)"),
    "duck": Param(0.0, 0.0, 24.0, 0.5, "float", "push the repeats down by up to this much while the dry source plays (0 off)", unit="dB"),
    "duck_attack": Param(10.0, 1.0, 500.0, 1.0, "float", "how fast the ducking closes", unit="ms"),
    "duck_release": Param(300.0, 10.0, 3000.0, 10.0, "float", "how fast the repeats come back in the gaps", unit="ms"),
    "throw": Param("off", kind="choice", choices=("off", "phrase", "bars"),
                   help="open the send only on the last word of each vocal phrase (phrase), or only in the bars of --throw-bars (bars)"),
    "throw_beats": Param(1.0, 0.25, 8.0, 0.25, "float", "how much of the end of each phrase is the 'last word'", unit="beats"),
    "throw_bars": Param("", kind="str", help="the bars the send is open in with --throw bars, like 5,9-12"),
    "mix": Param(1.0, 0.0, 1.0, 0.05, "float", "wet and dry: 1 is the repeats alone, 0.5 is half and half (equal power)"),
    "level": Param(0.0, -30.0, 12.0, 0.5, "float", "move the repeats up or down (0 dB: the first repeat is as loud as the source)", unit="dB"),
    "match_level": Param(False, kind="bool", help="match the repeats to the source's integrated loudness (off: they keep their natural level)"),
    "tail": Param(0.0, 0.0, 120.0, 0.5, "float", "seconds added after the source for the repeats to ring out (0 = until they fall 60 dB, at most 30 s)", unit="s"),
    "bpm": Param(0.0, 0.0, 400.0, 1.0, "float", "a steady tempo when there is no --sheet", unit="BPM"),
    "bits": Param(24, 16, 32, 8, "int", "bit depth of the written file: 16, 24 or 32 (32 is float)"),
}

PRESETS = {
    "dotted-eighth": {"time": "1/8d", "feedback": 0.4, "pingpong": 0.5, "low_cut": 200.0, "high_cut": 4500.0, "duck": 6.0,
                      "_desc": "dotted-eighth repeats that drift from side to side and step back for the dry sound"},
    "ping-pong-quarters": {"time": "1/4", "feedback": 0.45, "pingpong": 1.0, "low_cut": 180.0, "high_cut": 6000.0,
                           "_desc": "quarter-note repeats bouncing hard left and right"},
    "triplet-bounce": {"time": "1/8t", "feedback": 0.45, "pingpong": 0.6, "low_cut": 180.0, "high_cut": 5000.0,
                       "_desc": "triplet-eighth repeats that cross the beat"},
    "slap-back": {"time": "1/16", "feedback": 0.1, "high_cut": 6500.0, "low_cut": 120.0,
                  "_desc": "one short repeat close behind the sound"},
    "worn-tape": {"time": "1/4", "feedback": 0.5, "wow": 0.6, "flutter": 0.5, "drive": 0.5, "high_cut": 2800.0, "low_cut": 220.0,
                  "_desc": "a quarter-note echo that wobbles, saturates and gets darker every repeat"},
    "vocal-throw": {"time": "1/4", "feedback": 0.5, "throw": "phrase", "throw_beats": 1.0, "high_cut": 3800.0, "low_cut": 250.0,
                    "pingpong": 0.4, "_desc": "repeats only on the last word of each phrase"},
    "ducked-trail": {"time": "1/4", "feedback": 0.55, "duck": 9.0, "duck_release": 400.0, "high_cut": 4500.0, "low_cut": 200.0,
                     "_desc": "a long trail that stays out of the way of the dry sound and blooms in the gaps"},
    "swung-eighths": {"time": "1/8", "feedback": 0.4, "swing_from_feel": True, "high_cut": 5000.0, "low_cut": 180.0,
                      "_desc": "eighth-note repeats on the swing your own drums play"},
    "three-tap-cascade": {"taps": "3/16:1, 1/4:0.7:-0.6, 1/2:0.5:0.6", "feedback": 0.35, "pingpong": 0.3, "high_cut": 5500.0,
                          "low_cut": 200.0, "_desc": "three taps (3/16, 1/4 and 1/2) that then circle every half note"},
    "long-fade": {"time": "1/2", "feedback": 0.72, "high_cut": 3500.0, "low_cut": 220.0, "duck": 4.0,
                  "_desc": "half-note repeats that take a long time to die away, darker each time"},
}

NOTE_RE = re.compile(r"^(\d+)\s*/\s*(\d+)\s*(d|dot|dotted|t|trip|triplet)?$")
MS_RE = re.compile(r"^([0-9]*\.?[0-9]+)\s*ms$")


# ================================================================ time values
def parse_time(text, what="--time"):
    """('beats', beats) for a note value, ('ms', ms), or ('auto', None). A note value is in quarter-note beats."""
    t = str(text).strip().lower()
    if t == "auto":
        return ("auto", None)
    m = MS_RE.match(t)
    if m:
        ms = float(m.group(1))
        if not 1.0 <= ms <= 5000.0:
            raise CreateError(f"{what} {text!r}: a delay of {ms:g} ms is out of range (1 to 5000 ms)")
        return ("ms", ms)
    m = NOTE_RE.match(t)
    if m:
        num, den, mod = int(m.group(1)), int(m.group(2)), m.group(3)
        if den not in (1, 2, 4, 8, 16, 32, 64) or not 1 <= num <= 16:
            raise CreateError(f"{what} {text!r}: write a note value like 1/4, 1/8, 1/16, 3/16, 1/8d (dotted) or 1/8t (triplet)")
        beats = 4.0 * num / den * (1.5 if mod and mod[0] == "d" else 2.0 / 3.0 if mod else 1.0)
        if not 0.0625 <= beats <= 16.0:
            raise CreateError(f"{what} {text!r} is {beats:g} beats: use something between 1/64 and four whole notes")
        return ("beats", beats)
    raise CreateError(f"can't read {what} {text!r}: write a note value like 1/4, 1/8, 1/8d (dotted), 1/8t (triplet) or 3/16, "
                      f"milliseconds like 350ms, or auto")


def parse_taps(text):
    """[(spec, level, pan)] from '3/16:1, 1/4:0.7:-0.5'."""
    taps = []
    for item in [p for p in re.split(r"[,;]", str(text)) if p.strip()]:
        bits = [b.strip() for b in item.strip().split(":")]
        if len(bits) > 3:
            raise CreateError(f"--taps {item.strip()!r}: write each tap as time, time:level or time:level:pan")
        spec = parse_time(bits[0], "--taps")
        if spec[0] == "auto":
            raise CreateError("--taps cannot use auto: name each tap's time")
        try:
            level = float(bits[1]) if len(bits) > 1 and bits[1] else 1.0
            pan = float(bits[2]) if len(bits) > 2 and bits[2] else 0.0
        except ValueError:
            raise CreateError(f"--taps {item.strip()!r}: the level and the pan are numbers")
        if not 0.0 <= level <= 2.0 or not -1.0 <= pan <= 1.0:
            raise CreateError(f"--taps {item.strip()!r}: the level is 0 to 2 and the pan -1 (left) to 1 (right)")
        taps.append((spec, level, pan))
    if len(taps) > 8:
        raise CreateError("--taps takes at most 8 taps")
    return taps


def swung_vec(frac, s):
    """The vectorised version of sheet.swung: a position inside a beat (0 to 1) onto the swung grid."""
    return np.where(frac < 0.5, frac * 2.0 * s, s + (frac - 0.5) * 2.0 * (1.0 - s))


def feel_swing(sheet):
    """(swing, text): the swing of the drums as measured in the lead sheet, weighted by how many hits each role was measured from."""
    num = den = 0.0
    used = []
    for role in ("hat", "snare", "kick", "other"):
        rf, measured = S.feel_role(sheet, role)
        if measured and rf.get("n", 0) > 0:
            num += float(rf.get("swing", 0.5)) * rf["n"]
            den += rf["n"]
            used.append(role)
    if den <= 0:
        return 0.5, "the lead sheet has no measured swing for the drums, so the repeats are straight"
    s = float(np.clip(num / den, 0.5, 0.75))
    return s, f"the swing measured from your {'/'.join(used)} is {s:.3f} (0.5 is straight)"


def delay_curve(spec, tm, sheet, t, swing):
    """The exact delay time (seconds) a repeat landing at each second of `t` needs, so that its source lies the note value back
    on the beat grid: D(t) = t - sec(beat(t) - d). Also returns the note value in beats at each point (None for ms)."""
    kind, v = spec
    t = np.asarray(t, np.float64)
    if kind == "ms":
        return np.full_like(t, v / 1000.0), None
    beta = np.asarray(tm.beat(t), np.float64)
    if kind == "auto":
        d = np.full_like(t, 0.75)
        if sheet is not None:
            starts = np.array([b["beat0"] for b in sheet["bars"]])
            trip = np.array([b.get("grid") in ("8t", "16t") for b in sheet["bars"]])
            i = np.clip(np.searchsorted(starts, beta, "right") - 1, 0, len(starts) - 1)
            d = np.where(trip[i], 2.0 / 3.0, 0.75)
    else:
        d = np.full_like(t, v)
    D_beats = d
    if swing > 0.5 + 1e-9:
        quarter = np.abs(d * 4.0 - np.round(d * 4.0)) < 1e-9
        P = np.array([0.0, swing / 2.0, swing, 0.5 + swing / 2.0, 1.0])
        fl = np.floor(beta)
        p = beta - fl
        j = np.argmin(np.abs(p[:, None] - P[None, :]), axis=1)
        land_u = fl + j / 4.0
        land_b = fl + P[j]
        org_u = land_u - d
        org_b = np.floor(org_u) + swung_vec(org_u - np.floor(org_u), swing)
        D_beats = np.where(quarter, land_b - org_b, d)
    D_sec = t - np.asarray(tm.sec(beta - D_beats), np.float64)
    return D_sec, D_beats


class Schedule:
    """The delay time as steps: sample positions where a step begins, and the delay (in samples) of each. A small step is made
    by moving ONE reader's delay along a raised cosine (the repeat is the same sound, so its level and phase stay put: two readers
    a fraction of a millisecond apart are not in phase, and crossfading them would dip the level of a held note). A big jump
    reads the two neighbouring delays at once and crossfades them over a short time. `block(a, b)` gives for each sample of a block
    the two delays and their weights."""

    def __init__(self, starts, vals, sr, fade_ms=FADE_MS):
        self.starts = np.asarray(starts, np.int64)
        self.vals = np.asarray(vals, np.float64)
        n = len(self.starts)
        gap = np.diff(np.append(self.starts, [self.starts[-1] + 10 ** 9]))
        fade = int(round(fade_ms / 1000.0 * sr))
        self.fl = np.maximum(1, np.minimum(fade, gap // 2))
        self.fl[0] = 1
        prev = np.concatenate([[self.vals[0]], self.vals[:-1]])
        self.eq = np.abs(self.vals - prev) > 2.0 / 1000.0 * sr              # unrelated material: equal power; the same: linear
        self.glide = (np.abs(self.vals - prev) <= GLIDE_MAX_MS / 1000.0 * sr)
        self.glide[0] = False
        gap_prev = np.concatenate([[10 ** 9], gap[:-1]])
        self.gl = np.maximum(2, np.minimum(int(round(GLIDE_MS / 1000.0 * sr)), np.minimum(gap, gap_prev)))
        self.hw = self.gl // 2                                              # a glide is centred on the step: it crosses the exact curve there
        self.prev = prev
        self.steps = n - 1
        self.sr = float(sr)

    def glide_cents(self):
        """The largest pitch change (cents) any glide makes: a raised cosine's steepest slope is pi/2 times its average."""
        gl = self.glide
        if not gl.any():
            return 0.0
        slope = (np.pi / 2.0) * np.abs(self.vals[gl] - self.prev[gl]) / self.gl[gl]
        return float(1200.0 * np.log2(1.0 + slope.max()))

    def shift(self, samples):
        s = Schedule.__new__(Schedule)
        s.__dict__.update(self.__dict__)
        s.vals = self.vals - samples
        return s

    def min_delay(self):
        return float(self.vals.min())

    def max_delay(self):
        return float(self.vals.max())

    def block(self, a, b):
        idx = np.arange(a, b)
        j = np.searchsorted(self.starts, idx, "right") - 1
        j = np.maximum(j, 0)
        db = self.vals[j]
        rel = idx - self.starts[j]
        zone = (j > 0) & (rel < self.fl[j])
        da = np.where(zone, self.vals[np.maximum(j - 1, 0)], db)
        c = np.where(zone, (rel + 0.5) / self.fl[j], 1.0)
        eq = self.eq[j]
        wb = np.where(eq, np.sin(0.5 * math.pi * c), 0.5 - 0.5 * np.cos(math.pi * c))
        wb = np.where(zone, wb, 1.0)
        wa = np.where(zone, np.where(eq, np.cos(0.5 * math.pi * c), 1.0 - wb), 0.0)
        jn = np.minimum(j + 1, len(self.starts) - 1)                        # a small step: ONE reader moving, centred on the step
        ahead = (jn > j) & self.glide[jn] & (idx >= self.starts[jn] - self.hw[jn])
        k = np.where(ahead, jn, j)
        gz = ahead | ((j > 0) & self.glide[j] & (rel < self.hw[j]))
        if gz.any():
            cg = (idx - (self.starts[k] - self.hw[k]) + 0.5) / self.gl[k]
            s = 0.5 - 0.5 * np.cos(math.pi * np.clip(cg, 0.0, 1.0))
            moving = self.prev[k] + (self.vals[k] - self.prev[k]) * s
            db = np.where(gz, moving, db)
            da = np.where(gz, moving, da)
            wa = np.where(gz, 0.0, wa)
            wb = np.where(gz, 1.0, wb)
        return da, db, wa, wb


def build_schedule(spec, tm, sheet, length, sr, swing, comp_samples):
    """The Schedule of one delay time over `length` samples, followed to within TOL_MS of the exact value."""
    step = max(1, int(round(CONTROL_MS / 1000.0 * sr)))
    idx = np.arange(0, length + step, step)
    t = idx / float(sr)
    D_sec, _ = delay_curve(spec, tm, sheet, t, swing)
    D = D_sec * sr
    tol = TOL_MS / 1000.0 * sr
    starts, vals = [0], []
    lo = hi = D[0]
    for i in range(1, len(D)):
        l2, h2 = min(lo, D[i]), max(hi, D[i])
        if h2 - l2 > 2.0 * tol:
            vals.append(0.5 * (lo + hi))
            starts.append(int(idx[i]))
            lo = hi = D[i]
        else:
            lo, hi = l2, h2
    vals.append(0.5 * (lo + hi))
    sch = Schedule(starts, vals, sr)
    return sch.shift(comp_samples)


def group_delay_samples(sos, f, sr):
    """The group delay of a filter at f Hz, in samples (the first-repeat timing is corrected by it)."""
    w0 = 2.0 * math.pi * f / sr
    d = 0.02
    _, h = sg.sosfreqz(sos, worN=[w0 - d, w0 + d])
    ph = np.unwrap(np.angle(h))
    return float(-(ph[1] - ph[0]) / (2.0 * d))


def tape_wobble(n_idx, sr, wow, flutter, wow_hz, flutter_hz, ph):
    """The delay-time change (samples) at sample positions n_idx: sums of two steady sines for wow and for flutter."""
    t = n_idx / float(sr)
    out_ = np.zeros(len(n_idx))
    if wow > 0:
        eps = 2.0 ** (WOW_CENTS * wow / 1200.0) - 1.0
        A = eps / (2.0 * math.pi * wow_hz) * sr
        out_ += A * (np.sin(2 * math.pi * wow_hz * t + ph[0]) + 0.45 * np.sin(2 * math.pi * 1.37 * wow_hz * t + ph[1])) / 1.45
    if flutter > 0:
        eps = 2.0 ** (FLUTTER_CENTS * flutter / 1200.0) - 1.0
        A = eps / (2.0 * math.pi * flutter_hz) * sr
        out_ += A * (np.sin(2 * math.pi * flutter_hz * t + ph[2]) + 0.4 * np.sin(2 * math.pi * 1.61 * flutter_hz * t + ph[3])) / 1.4
    return out_


def wobble_bounds(sr, wow, flutter, wow_hz, flutter_hz):
    """(largest delay change in samples, largest pitch deviation in cents) of the wobble."""
    A = 0.0
    cents = 0.0
    if wow > 0:
        eps = 2.0 ** (WOW_CENTS * wow / 1200.0) - 1.0
        A += eps / (2.0 * math.pi * wow_hz) * sr
        cents += WOW_CENTS * wow
    if flutter > 0:
        eps = 2.0 ** (FLUTTER_CENTS * flutter / 1200.0) - 1.0
        A += eps / (2.0 * math.pi * flutter_hz) * sr
        cents += FLUTTER_CENTS * flutter
    return A, cents


def send_gate(n, sr, windows, fade_in_ms=10.0, fade_out_ms=30.0):
    """A gain (n,) that is 1 inside the windows (sample pairs) and 0 outside, with a short fade in and a longer fade out."""
    g = np.zeros(n)
    fi, fo = max(1, int(sr * fade_in_ms / 1000.0)), max(1, int(sr * fade_out_ms / 1000.0))
    for s, e in windows:
        s, e = max(0, int(s)), min(n, int(e))
        if e <= s:
            continue
        w = np.ones(e - s + fo)
        k = min(fi, e - s)
        w[:k] = np.sin(0.5 * math.pi * (np.arange(k) + 0.5) / k) ** 2
        w[e - s:] = np.cos(0.5 * math.pi * (np.arange(fo) + 0.5) / fo) ** 2
        z = min(n, s + len(w))
        g[s:z] = np.maximum(g[s:z], w[:z - s])
    return g


def saturate(x, ref, drive):
    """Soft saturation relative to `ref` (the source's own loud level): unity for small signals, about -8 dB at ref and drive 1."""
    c = 0.3 + 2.2 * drive
    ref = ref if ref > 1e-9 else 1.0                      # a silent source has no loud level: saturate against full scale
    return ref * np.tanh(c * x / ref) / c


# ================================================================ the delay engine
def run_echo(xs, sr, taps, loop, feedback, sos, drive, ref, cross, wob, length):
    """The wet signal (length, 2): w[n] = F(P[n] + g * w[n - D(n)]) in blocks no longer than the shortest delay, where P is the
    sum of the taps read from the send xs, F is the saturation then the loop filters, and the loop's reads are crossed left/right by
    `cross`. Returns (wet float64, info)."""
    g = float(min(max(feedback, 0.0), 0.95))
    A_wob = wob["depth"]
    dmin = min([t[0].min_delay() for t in taps] + ([loop.min_delay()] if g > 0 else []))
    B = int(math.floor(dmin - A_wob - 4.0))
    if B < 8:
        raise CreateError("the delay time is too short (with this wobble) for a feedback loop here: use a longer time or less wobble")
    w = np.zeros((length, 2))
    zi = np.zeros((sos.shape[0], 2, 2))
    M = np.array([[1.0 - cross, cross], [cross, 1.0 - cross]])
    info = {"block": B, "feedback_used": g}
    for a in range(0, length, B):
        b = min(length, a + B)
        n = np.arange(a, b)
        nf = n.astype(np.float64)
        wb_ = tape_wobble(nf, sr, wob["wow"], wob["flutter"], wob["wow_hz"], wob["flutter_hz"], wob["phases"]) if A_wob > 0 else 0.0
        u = np.zeros((b - a, 2))
        for sched, level, pan in taps:
            da, db, wa, wbw = sched.block(a, b)
            r = wbw[:, None] * audio.frac_read(xs, nf - db - wb_)
            if (wa > 0).any():
                r = r + wa[:, None] * audio.frac_read(xs, nf - da - wb_)
            gl = math.cos((pan + 1.0) * math.pi / 4.0) * math.sqrt(2.0)
            gr = math.sin((pan + 1.0) * math.pi / 4.0) * math.sqrt(2.0)
            u += level * r * np.array([gl, gr])[None, :]
        if g > 0:
            da, db, wa, wbw = loop.block(a, b)
            r = wbw[:, None] * audio.frac_read(w, nf - db - wb_)
            if (wa > 0).any():
                r = r + wa[:, None] * audio.frac_read(w, nf - da - wb_)
            if cross > 0:
                r = r @ M
            u = u + g * r
        u = audio.soft_limit(u, 2.0, 4.0)
        if drive > 0:
            u = saturate(u, ref, drive)
        y, zi = sg.sosfilt(sos, u, axis=0, zi=zi)
        w[a:b] = y
    return w, info


# ================================================================ the plan: windows, tail, per-bar list
def throw_windows(run, tempo, values, sr, n_src):
    """[(start sample, end sample)] where the send is open, and the sentences that say where."""
    mode = values["throw"]
    wins, lines = [], []
    if mode == "off":
        return None, lines
    sheet, tm = tempo.sheet, tempo.tm
    if sheet is None:
        raise CreateError("--throw needs the lead sheet (the vocal phrases and the bars): give --sheet PATH")
    if mode == "phrase":
        ph = (sheet.get("vocal") or {}).get("phrases") or []
        if not ph:
            raise CreateError("this lead sheet has no vocal phrases to throw on (its vocal is unknown): use --throw bars --throw-bars 5,9-12 "
                              "instead, or read the vocal into the sheet")
        for p in ph:
            b1 = float(p["beat1"])
            b0 = max(float(p["beat0"]), b1 - float(values["throw_beats"]))
            s, e = float(tm.sec(b0)) * sr, float(tm.sec(b1)) * sr
            wins.append((s, e))
            bar, pos = S.bar_of(sheet, b1)
            lines.append(f"  phrase ending bar {bar} beat {pos + 1:.1f}: open from {s / sr:.2f} s to {e / sr:.2f} s")
    else:
        bars = out.parse_lock(values["throw_bars"])
        if not bars:
            raise CreateError("--throw bars needs --throw-bars, like 5,9-12")
        run.check_bars(bars, what="--throw-bars")
        runs, cur = [], []
        for b in bars:
            if cur and b == cur[-1] + 1:
                cur.append(b)
            else:
                if cur:
                    runs.append((cur[0], cur[-1]))
                cur = [b]
        runs.append((cur[0], cur[-1]))
        for b0, b1 in runs:
            s = float(tm.sec(S.beat_of(sheet, b0, 0.0))) * sr
            e = float(tm.sec(S.beat_of(sheet, b1 + 1, 0.0) if b1 + 1 <= len(sheet["bars"]) else S.total_beats(sheet))) * sr
            wins.append((s, e))
            lines.append(f"  bars {b0}" + (f"-{b1}" if b1 != b0 else "") + f": open from {s / sr:.2f} s to {e / sr:.2f} s")
    wins = [(s, e) for s, e in wins if e > 0 and s < n_src]
    return wins, lines


def per_bar_lines(spec, tm, sheet, swing, max_bars=8):
    """(summary lines, full text for the taps file): the delay time of each bar in ms, and the tempo."""
    kind, v = spec
    full = []
    nb = len(sheet["bars"]) if sheet is not None else 0
    rows = []
    if kind == "ms" or sheet is None:
        return [], ""
    for b in sheet["bars"]:
        b0 = b["beat0"]
        if kind == "auto":
            d = 2.0 / 3.0 if b.get("grid") in ("8t", "16t") else 0.75
        else:
            d = v
        ms = float(tm.span_sec(b0, b0 + d)) * 1000.0
        bpm = float(tm.bpm_at(b0))
        rows.append((b["n"], bpm, d, ms))
        full.append(f"bar {b['n']:>3}  {bpm:7.2f} BPM  {d:g} beat  {ms:8.2f} ms")
    return rows, "\n".join(full) + "\n"


def main(argv=None):
    ap = out.parser("echo", __doc__, PARAMS, PRESETS, takes=1)
    ap.add_argument("src", metavar="SRC", help="the audio file to add echoes to (any format hypnomix reads, up to 8 minutes)")
    a = ap.parse_args(argv)
    values = params.resolve(a, PARAMS, PRESETS)
    if values["bits"] not in (16, 24, 32):
        raise CreateError("--bits must be 16, 24 or 32")
    spec = parse_time(values["time"])
    taps_spec = parse_taps(values["taps"]) if values["taps"].strip() else []
    loop_spec = parse_time(values["loop_time"], "--loop-time") if values["loop_time"].strip() else None
    if values["throw_bars"].strip() and values["throw"] == "off":
        values["throw"] = "bars"
    RV.limit_report(values, ("time", "feedback", "mix"))
    run = out.Run.from_args("echo", a, values)
    sheet = run.load_sheet(required=False, need_chords=False) if a.sheet else None
    tempo = RV.make_tempo(run, sheet, values)
    needs_tempo = [s for s in ([spec] + [t[0] for t in taps_spec] + ([loop_spec] if loop_spec else [])) if s[0] != "ms"]
    if needs_tempo:
        tempo.need("a delay time given as a note value")
    if any(s[0] == "auto" for s in needs_tempo) and sheet is None:
        run.warn("--time auto needs the lead sheet to know which bars are triplet: without one it is dotted eighths throughout")
    y, sr = RV.load_source(a.src)
    n_src = len(y)
    RV.warn_if_longer_than_sheet(run, tempo, n_src, sr)
    stem = RV._safe_stem(a.src)
    tm = tempo.tm
    # swing
    swing, swing_text = 0.5, ""
    if values["swing"] > 0.5 + 1e-9:
        swing, swing_text = float(values["swing"]), f"swing {values['swing']:.3f} (given)"
    elif values["swing_from_feel"]:
        if sheet is None:
            raise CreateError("--swing-from-feel reads the feel of your drums from the lead sheet: give --sheet PATH")
        swing, swing_text = feel_swing(sheet)
        swing_text = "swing: " + swing_text
    if swing > 0.5 + 1e-9 and spec[0] == "ms":
        run.warn("swing needs a note value as the time: with milliseconds the repeats stay straight")
        swing = 0.5
    # the send
    throw, throw_lines = throw_windows(run, tempo, values, sr, n_src)
    # the loop filters
    sos = np.vstack([sg.butter(2, values["low_cut"] / (sr / 2.0), "highpass", output="sos"),
                     sg.butter(2, min(values["high_cut"], 0.45 * sr) / (sr / 2.0), "lowpass", output="sos")])
    comp = group_delay_samples(sos, 1000.0, sr)
    A_wob, cents = wobble_bounds(sr, values["wow"], values["flutter"], values["wow_hz"], values["flutter_hz"])
    if run.takes > 1 and A_wob <= 0:
        run.warn(f"--takes {run.takes} would make {run.takes} identical files: the takes of an echo differ only in the phases of the "
                 f"tape wobble, and --wow and --flutter are both 0. One take is written; add --wow or --flutter for variants")
        run.takes = 1
    # lengths: the tail
    taps_use = taps_spec if taps_spec else [(spec, 1.0, 0.0)]
    g = min(values["feedback"], 0.95)

    def longest_sec(s):
        """The longest this delay time gets anywhere in the song, in seconds."""
        kind, v = s
        if kind == "ms":
            return v / 1000.0
        if kind == "auto":
            v = 0.75
        beats_total = S.total_beats(sheet) if sheet is not None else 64.0
        bs = np.linspace(0.0, max(beats_total, 1.0), 200)
        return float(np.max(tm.sec(bs + v) - tm.sec(bs)))

    loop_use = loop_spec or max((t[0] for t in taps_use), key=longest_sec)
    if values["tail"] > 0:
        tail_s = float(values["tail"])
    elif g <= 1e-6:
        tail_s = max(longest_sec(t[0]) for t in taps_use) + 0.05
    else:
        reps = int(math.ceil(math.log(1e-3) / math.log(g)))
        tail_s = min(reps * longest_sec(loop_use) + max(longest_sec(t[0]) for t in taps_use), 30.0) + 0.05
    n_out = n_src + int(round(tail_s * sr))
    run.title(f"{Path(a.src).name}")
    lufs_in = float(dsp.lufs(y.astype(np.float64), sr))
    tp_in = float(audio.true_peak_db(y, sr))
    run.say(f"Source: {Path(a.src).name}, {n_src / sr:.2f} s, {sr} Hz, {lufs_in:.1f} LUFS, true peak {tp_in:.1f} dBTP")
    if tempo.available:
        run.say(f"Tempo: {tempo.what}" + (" (from --bpm)" if sheet is None else " (from the lead sheet's tempo map, followed bar by bar)"))
    if np.max(np.abs(y)) < 1e-9:
        run.warn("the source is silent: the echo is silent too")
    if tp_in > -1.0:
        run.warn(f"the source's true peak is {tp_in:.1f} dBTP: in a blend the result is limited to -1 dBTP")
    if swing_text:
        run.say(swing_text)
    base = prev = None
    results = []
    xs_ref = float(np.percentile(np.abs(y[np.abs(y) > 1e-6]), 99)) if np.any(np.abs(y) > 1e-6) else 1.0
    for take in run.take_numbers():
        rg = R.rng(run.seed, take, 0, "echo")
        ph = rg.uniform(0.0, 2.0 * math.pi, 4)
        gate = send_gate(n_src, sr, throw) if throw is not None else None
        xs = np.zeros((n_out, 2))
        xs[:n_src] = y * (gate[:, None] if gate is not None else 1.0)
        pp = float(values["pingpong"])
        if pp > 0:                                           # the send leans to the left so the first repeat starts the bounce
            mono = 0.5 * (xs[:, 0] + xs[:, 1])
            xs = np.stack([(1.0 - pp) * xs[:, 0] + pp * mono, (1.0 - pp) * xs[:, 1]], axis=1)
        sched_taps = [(build_schedule(t[0], tm, sheet, n_out, sr, swing, comp), t[1], t[2])
                      for t in taps_use]
        loop_sched = build_schedule(loop_use, tm, sheet, n_out, sr, swing, comp)
        wob = {"wow": values["wow"], "flutter": values["flutter"], "wow_hz": values["wow_hz"], "flutter_hz": values["flutter_hz"],
               "phases": ph, "depth": A_wob}
        wet, info = run_echo(xs, sr, sched_taps, loop_sched, values["feedback"], sos, values["drive"], xs_ref, pp, wob, n_out)
        gd, duck_db = None, 0.0
        if values["duck"] > 0:
            gd = RV.duck_gain(y.mean(axis=1), sr, values["duck"], values["duck_attack"], values["duck_release"], n_out)
            duck_db = float(20 * math.log10(max(float(gd.min()), 1e-6)))
        wet = RV.end_fade(wet, sr)
        if run.lock and base is None:
            base, prev = RV.lock_setup(run, sr, n_out)
        res, fin = RV.finish_audio(y, wet, sr, values["mix"], values["level"], match=values["match_level"], wet_gain=gd)
        if base is not None:
            res = RV.keep_locked_bars(res, base, run.timemap(), sr, run.lock, len(sheet["bars"]))
            res = audio.peak_guard(res, -1.0, sr)
            fin["true_peak_db"] = float(audio.true_peak_db(res, sr))
        drop = RV.tail_drop_db(res, sr)
        rows, taps_text = per_bar_lines(loop_use, tm, sheet, swing) if sheet is not None and tm is not None else ([], "")
        if rows and len(taps_use) > 1:
            taps_text = "loop time\n" + taps_text
            for ti, (tspec, tlev, tpan) in enumerate(taps_use, 1):
                taps_text += f"\ntap {ti}: {_spec_text(tspec)}, level {tlev:g}, pan {tpan:+g}\n" + per_bar_lines(tspec, tm, sheet, swing)[1]
        if take == 1:
            _describe(run, values, spec, taps_use, loop_use, tempo, sched_taps, loop_sched, rows, sr, swing, A_wob, cents, comp,
                      info, throw, throw_lines, duck_db)
        name = f"{stem}-echo-take{take}.wav"
        peak_in = float(np.max(np.abs(y))) or 1.0
        run.say(f"Take {take} -> {name}: {len(res) / sr:.3f} s = the source {n_src / sr:.3f} s + a tail of {(n_out - n_src) / sr:.3f} s; "
                f"repeats {fin['lufs_wet']:.1f} LUFS (source {lufs_in:.1f}), result {fin['lufs']:.1f} LUFS, true peak "
                f"{fin['true_peak_db']:.1f} dBTP" + (" (the limiter acted)" if fin["limited"] else "") + f", the tail ends {drop:.0f} dB down")
        run.write_wav(name, res, sr, take=take, bits=values["bits"], seconds=round(len(res) / float(sr), 3))
        if taps_text:
            run.write_text(f"{stem}-echo-take{take}.taps.txt", taps_text, take=take, encoding="utf-8")
        ev = {"source": Path(a.src).name, "take": take, "seed": run.seed, "preset": values.preset, "time": values["time"],
              "feedback_used": info["feedback_used"], "seconds": len(res) / float(sr), "samples": len(res), "source_samples": n_src,
              "tail_seconds": (n_out - n_src) / float(sr), "lufs_source": lufs_in, "lufs_repeats": fin["lufs_wet"],
              "lufs_result": fin["lufs"], "true_peak_db": fin["true_peak_db"], "limited": fin["limited"], "tail_end_db_down": drop,
              "delay_steps": int(loop_sched.steps), "delay_glides": int(loop_sched.glide.sum()),
              "delay_glide_cents": loop_sched.glide_cents(), "delay_ms_min": loop_sched.min_delay() / sr * 1000.0 + comp / sr * 1000.0,
              "delay_ms_max": loop_sched.max_delay() / sr * 1000.0 + comp / sr * 1000.0, "swing": swing,
              "wobble_max_ms": A_wob / sr * 1000.0, "wobble_max_cents": cents, "throw_windows": [(s / sr, e / sr) for s, e in (throw or [])],
              "locked_bars": run.lock}
        run.write_json(f"{stem}-echo-take{take}.events.json", ev, take=take)
        results.append(ev)
    if run.lock:
        run.say(f"Bars kept from take {prev} of the previous run (--lock): {out._ranges(run.lock)}")
    run.say("Checked by measurement (delay times, levels, true peak, lengths). Nothing here was judged by ear: listen before you keep it.")
    run.finish({"source": Path(a.src).name, "source_seconds": n_src / float(sr), "source_lufs": lufs_in, "results": results})
    return 0


def _spec_text(spec):
    kind, v = spec
    if kind == "ms":
        return f"{v:g} ms"
    if kind == "auto":
        return "auto (dotted eighths, triplet eighths in triplet bars)"
    names = {0.25: "1/16", 0.5: "1/8", 1.0: "1/4", 2.0: "1/2", 4.0: "1/1", 0.75: "1/8 dotted", 1.5: "1/4 dotted", 3.0: "1/2 dotted",
             1.0 / 3.0: "1/8 triplet", 2.0 / 3.0: "1/4 triplet", 0.375: "1/16 dotted", 1.0 / 6.0: "1/16 triplet", 4.0 / 3.0: "1/2 triplet"}
    for k, nme in names.items():
        if abs(k - v) < 1e-9:
            return f"{nme} ({v:g} beat{'s' if v != 1 else ''})"
    return f"{v:g} beats"


def _describe(run, values, spec, taps_use, loop_use, tempo, sched_taps, loop_sched, rows, sr, swing, A_wob, cents, comp, info,
              throw, throw_lines, duck_db):
    if values["taps"].strip():
        run.say("Taps (first pass): " + "; ".join(f"{_spec_text(s)} level {l:g} pan {p:+g}" for s, l, p in taps_use))
        run.say(f"Loop: every {_spec_text(loop_use)}, feedback {info['feedback_used']:.2f}")
    else:
        run.say(f"Time: {_spec_text(spec)}, feedback {info['feedback_used']:.2f}"
                + (" (capped at 0.95: below 1 by design)" if values["feedback"] > 0.95 else ""))
    if rows:
        ms = [r[3] for r in rows]
        bp = [r[1] for r in rows]
        head = "; ".join(f"bar {r[0]} {r[3]:.1f} ms" for r in rows[:8])
        run.say(f"{'Loop time' if values['taps'].strip() else 'Delay time'}, bar by bar: {head}" + (f" ... bar {rows[-1][0]} {rows[-1][3]:.1f} ms" if len(rows) > 8 else ""))
        run.say(f"  {min(ms):.1f} to {max(ms):.1f} ms across the song at {min(bp):.1f} to {max(bp):.1f} BPM; "
                f"the full list goes in the .taps.txt file")
    elif spec[0] != "ms" and tempo.available:
        ms = tempo.sec_per_beat * (spec[1] if spec[1] else 0.75) * 1000.0
        run.say(f"Delay time: {ms:.1f} ms at {60.0 / tempo.sec_per_beat:.1f} BPM")
    if loop_sched.steps == 0:
        run.say("  the delay time is steady through the song")
    else:
        n_gl = int(loop_sched.glide.sum())
        how = []
        if n_gl:
            how.append(f"{n_gl} small one(s) glide the one delay (the pitch of the repeats moves by at most "
                       f"{loop_sched.glide_cents():.1f} cents while it does; the level of a held note stays put)")
        if loop_sched.steps - n_gl:
            how.append(f"{loop_sched.steps - n_gl} big jump(s) (a tempo change, or the swing's long and short repeats) crossfade two "
                       f"readers over {FADE_MS:g} ms")
        run.say(f"  the delay time follows the exact beat-locked time to within {TOL_MS:g} ms in {loop_sched.steps} step(s): "
                + "; ".join(how))
    run.say(f"  the loop filters' own delay ({comp / sr * 1000.0:.2f} ms at 1 kHz) is taken off the read time, so every repeat lands on time")
    run.say(f"Loop filters: low cut {RV._hz(values['low_cut'])}, high cut {RV._hz(values['high_cut'])} on every pass"
            + (f", saturation {values['drive']:g}" if values["drive"] > 0 else "") + f"; ping-pong {values['pingpong']:g}")
    if A_wob > 0:
        run.say(f"Tape wobble: wow {values['wow']:g} at {values['wow_hz']:g} Hz, flutter {values['flutter']:g} at {values['flutter_hz']:g} Hz "
                f"(steady sines, no random drift): the repeats' timing moves by at most {A_wob / sr * 1000.0:.2f} ms either way, "
                f"the pitch by at most {cents:.1f} cents")
    if duck_db < 0:
        run.say(f"Ducking: the repeats go down by up to {-duck_db:.1f} dB under the source (asked {values['duck']:g} dB)")
    if throw is not None:
        run.say(f"Throw ({values['throw']}): the send is open in {len(throw)} place(s); nothing is repeated outside them")
        for l in throw_lines[:12]:
            run.say(l)
        if len(throw_lines) > 12:
            run.say(f"  ... {len(throw_lines) - 12} more")
        if not throw:
            run.warn("no throw window falls inside the source: the echo is silent")
    if values["swing"] > 0.5 or values["swing_from_feel"]:
        if swing > 0.5 + 1e-9:
            run.say(f"Swing {swing:.3f}: repeats of eighths and sixteenths land on the swung grid (the delay alternates long and short)")
        else:
            run.say("Swing: none applied (straight)")


if __name__ == "__main__":
    main()
