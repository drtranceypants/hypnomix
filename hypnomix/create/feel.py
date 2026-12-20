"""hypnomix feel: measure how your own players sit against the grid.

    hypnomix feel --sheet sheet.json --drums drums.wav            # a drum stem or drum bounce (the best source)
    hypnomix feel --sheet sheet.json --stem kick=k.wav --stem snare=s.wav --stem hat=h.wav
    hypnomix feel --sheet sheet.json --mix song.wav               # a full mix (rougher: the drums are pulled out first)
    hypnomix feel drums.mid --sheet sheet.json                    # notes you played into a MIDI file (exact)
    hypnomix feel --sheet sheet.json --drums drums.wav --out feel # write feel.json and a NEW sheet.json with the feel in it

WHAT IT DOES. It finds the hits in what you give it and sorts them by where their energy is: a low thump is a kick, a mid
crack with some top end is a snare, a high tick with nothing below is a hat, and anything that fits none of these (toms,
cymbals, shakers) is "other". Each hit carries a confidence (how clearly its energy sits in one place). A hit must come up fast
AND stand clear of the tail it sits in, so the ripples of a little room's reverb are not counted as hits. Where a kick and a
hat land together, each is timed in its own frequency band, so one does not drag the other. Then, for each instrument and
for each slot of the beat (sixteenths, or triplets in a bar the sheet marks as triplet), it says how far from the song's
bar grid the player sits: the median offset in milliseconds, its spread and how many hits it comes from. It also gives the
swing (where the off-beat eighth falls: 50 percent is straight, 67 percent is triplet feel), the velocity habit (the accent
pattern, from the loudness of each hit when it comes from audio, from the real velocities when it comes from MIDI), the
share of ghost notes, and the song's overall looseness (the white scatter left after those habits).

WHAT IT DOES NOT BELIEVE. Audio is checked before it is trusted. The hits of one instrument must sit in clusters at its slots;
an instrument whose hits mostly fall between the slots is a room's tail or bleed, not a player, and is left out with a note. The
song's swing is the one the most hits agree on (weighted, not a plain median), an instrument that disagrees with it from a few
hits or scattered ones borrows it, and instruments that disagree are named in the report. A kick or snare spread over many
slots, or with a large share of soft hits, gets a note: that is what extra copies from a room look like. From a full mix, hits
on beats and slots where the instrument never plays (a kick's body read as a snare) are left out, and the hits written for a
mix carry "from_mix": true and never replace a list read from a stem or MIDI.

PITCHED STEMS (--stem bass=bass.wav, keys, pad, voice...). A note is found by its rise in loudness after a dip, and its time is
the foot of that rise, not its half-height point, so a soft attack is not read late. A note that joins the one before with no dip
cannot be seen: the count is a floor (the report says so) and offsets are good to a few milliseconds. Every instrument found is
named in the report, drums or not.

THE GRID IS NOT FITTED TO THE HITS. Offsets are measured against the bar lines and tempo map of the lead sheet (--sheet),
or, for a MIDI file, against the file's own tempo. A grid fitted to the same hits would make every offset come out zero.
The audio you give must start at the same moment as the recording the sheet was read from. If the whole kit sits 12 ms or more
off the grid that is a recording delay, not the players: the default --anchor auto takes it out (the report and the sheet say
how much) so it never becomes a habit that humanise would copy; --anchor grid keeps it, --anchor kick (or all) measures the
others against the kick (or the whole kit) instead.

READS --sheet (needed for audio; a MIDI file brings its own tempo), --drums, --mix, --stem ROLE=PATH, a MIDI file.
Without a source, the drum or mix file named in the sheet's source is used when it can be found.
WRITES (only with --out DIR, as NEW files in DIR/feel-N/): feel.json (the feel block, the hit lists, the report),
sheet.json (a copy of your sheet with that feel and the kick, snare, hat and other hit lists written in), feel.txt (the
report), each with a .prov.json, and manifest.json. Without --out it prints the report and writes nothing. It makes one
measurement: --takes (and --lock) are refused, there is nothing to choose between.
NEVER changes your recordings, your session or your sheet (the new sheet is a new file), never quantises anything, makes
nothing, uses no AI model. What is measured is measured by arithmetic on the audio: nothing here is judged by ear.

Other tools read the result through sheet.feel_role and feel.defaults(role); humanise applies it to a part.
"""
import copy
import math
import re
from pathlib import Path

import numpy as np

from hypnomix.create import lazy_module
ndimage, sps = lazy_module("scipy.ndimage"), lazy_module("scipy.signal")      # imported when first used: -h stays fast

from hypnomix.create import CreateError, audio, out as O, params as P, sheet as S, smf
from hypnomix.create.notes import BarGrid

PARAMS = {
    "anchor": P.Param("auto", kind="choice", choices=("auto", "grid", "kick", "all"),
                      help="what offsets are measured from: auto (the song's bar grid, but a whole-kit shift of 12 ms or more is taken "
                           "out as a recording delay), grid (the bar grid exactly, any shift kept), kick (the kick's own median) or all "
                           "(the whole kit's median: kick and all show how the players sit against each other)"),
    "sensitivity": P.Param(0.5, 0.0, 1.0, 0.05, "float", "how readily faint hits are counted (0 only clear hits, 1 also faint ones)"),
    "min_slot_hits": P.Param(3, 1, 50, 1, "int", "the fewest hits a slot needs before its offset counts as measured"),
    "ghost_below": P.Param(0.45, 0.1, 0.8, 0.05, "float",
                           "a hit softer than this share of the instrument's loud hits counts as a ghost note"),
}
PRESETS = {}

DRUM_ROLES = ("kick", "snare", "hat", "other")
FEEL_STEM_ROLES = ("kick", "snare", "hat", "drums", "bass", "keys", "pad", "lead", "voice")      # the roles a sheet's named stems are measured as
MIN_ROLE_HITS = 8                 # an instrument with fewer hits than this is not given a measured feel
SD_CAP_MS = 8.0                   # the most white scatter a tool may ever add (humanise caps at this too)
LARGE_SHIFT_MS = 12.0             # a whole kit this far from the grid is reported as probably a recording delay
MIX_SENSITIVITY = 0.25            # from a full mix only clear hits are counted
MIX_TRUST = {"scatter_ms": SD_CAP_MS, "conf": 0.45, "off_grid": 0.35}   # a role found in a mix must pass all three to be kept
CORE_MS = 10.0                    # a hit within this (or 4 spreads) of its slot's median belongs to that slot's cluster; the rest is background
CLUSTER_SD_MS = 15.0              # a slot whose hits scatter more than this (spread, ms) is background, not a player's habit: none of it is core
CORE_TRUST = 0.5                  # audio: a role whose hits are mostly NOT in a slot's cluster is a room's tail or bleed, not a player: dropped
CORE_WARN = 0.75                  # ... and under this the report says how many hits sat between the slots
SWING_PURITY = 0.5                # a role's swing is believed only when this share of its off-beat hits sit together
SWING_DISAGREE = 0.04             # roles whose swings differ by more than this are reported as disagreeing
CELL_SUPPORT = 0.2                # mix: a (beat, slot) cell with under this share of the role's busiest cell is not that instrument
GHOST_WARN = 0.35                 # a role with this share of ghosts gets a note (a room or bleed adds soft copies of every hit)
SOURCE_CONF = {"drums": 1.0, "stem": 1.0, "mix": 0.6, "midi": 1.0}

# the spectral rule: bands in Hz, the smoothing of each band's envelope, the closest two hits may be (ms)
FS_ENV = 4000.0
BANDS = {"low": (None, 150.0, 10.0, 25.0), "mid": (180.0, 3500.0, 4.0, 25.0), "high": (6000.0, None, 1.5, 12.0)}
PRE_MS = {"low": 8.0, "mid": 4.0, "high": 3.0}
SHARP_DB = (12.0, 6.0)            # a hit's envelope must be this far above itself 6 ms before it starts (sensitivity 0 and 1)
RISE_DB = (10.0, 4.0)             # how far a hit must rise above what came before, at sensitivity 0 and at 1
SOFT_RISE_DB = (16.0, 9.0)        # a pitched note must come up this far from the dip before it (the ripple of its own harmonics is under 6 dB)
FAST_EXTRA_DB = 4.0               # ... unless it jumps this much faster than the least a hit must (a quiet hat after a ringing snare)
LIFT_DB = (9.0, 4.0)              # ... and above the MEDIAN level of the 100 ms before it (a ripple in a reverb tail is no hit)
KICK_DOM_DB = 3.0                 # a kick: the low band beats both others by this much
OTHER_LOW_DB = -6.0               # ... a low hit down to this is "other" (a tom), below it is a skirt of something else
HAT_MID_DB = 16.0                 # a hat: the mid band is this far under the high band; a snare is closer than that
KICK_MID_DB = 6.0                 # a mid hit this far under the low band at the same moment is the kick's own click
TOPLESS_DB = 15.0                 # a mid hit with this little top end is no snare (a rim, a wood block, a tom)
LONG_DECAY_S = 0.35               # a mid hit still above a quarter of its peak this long is a cymbal, not a snare
SNARE_NEAR_S = 0.008              # a high tick this close to a snare is the snare's own top end
KICK_CLICK_DB = 25.0              # a high tick this far under a kick on the same beat is the kick's own click

_GM_ROLE = {35: "kick", 36: "kick", 37: "snare", 38: "snare", 39: "snare", 40: "snare", 42: "hat", 44: "hat", 46: "hat"}
_ROLE_WORDS = {"bass": "bass", "pad": "pad", "strings": "pad", "keys": "keys", "piano": "keys", "pluck": "keys", "guitar": "keys",
               "lead": "lead", "melody": "lead", "synth": "lead", "voice": "voice", "vocal": "voice", "choir": "voice"}
SLOT_NAMES = {0: "on the beat", 2: "16th triplet 1", 3: "e", 4: "triplet 1", 6: "and", 8: "triplet 2", 9: "a", 10: "16th triplet 3"}
_KIND_SLOTS = {"16": (0, 3, 6, 9), "8t": (0, 4, 8), "16t": (0, 2, 4, 6, 8, 10), "mixed": (0, 2, 3, 4, 6, 8, 9, 10)}


# ================================================================ small helpers
def defaults(role="other"):
    """The stated defaults used where nothing was measured: every offset 0, straight (swing 50 percent), 3 ms of white scatter,
    no velocity pattern, a velocity spread of 8. A copy: change it freely. `measured` is False and `note` says so in words."""
    d = S.default_feel()["roles"]
    r = copy.deepcopy(d.get(str(role)) or d["other"])
    r["measured"] = False
    r["note"] = (f"nothing was measured for '{role}': using the stated defaults (every offset 0, straight, "
                 f"{S.DEFAULT_JITTER_MS:g} ms of white jitter)")
    return r


def song_swing(feel):
    """The song's swing (where its off-beat eighth falls: 0.5 straight, 0.67 a triplet feel) from a feel block: the one the
    measurement recorded, else the middle (by hits) of what its measured drum roles carry, else 0.5. An instrument that was not
    measured is played with this, so a song that swings is not given straight parts."""
    f = feel or {}
    if f.get("swing") is not None:
        return float(f["swing"])
    meas = [(float(r["swing"]), float(r.get("n", 0))) for k, r in (f.get("roles") or {}).items()
            if k in DRUM_ROLES and r.get("swing") is not None and float(r.get("n", 0)) > 0]
    return float(_wmedian([m[0] for m in meas], [m[1] for m in meas])) if meas else 0.5


def drum_role(pitch):
    """General MIDI drum note -> kick, snare, hat or other."""
    return _GM_ROLE.get(int(pitch), "other")


def role_of_part(part):
    """The feel role of a pitched part: from its role, else its name."""
    r = str(part.role or "").lower()
    if r in _ROLE_WORDS:
        return _ROLE_WORDS[r]
    if r and r not in ("drums", "drum"):
        return re.sub(r"[^a-z0-9]+", "", r) or "other"
    for w, role in _ROLE_WORDS.items():
        if w in str(part.name).lower():
            return role
    return re.sub(r"[^a-z0-9]+", "", str(part.name).lower()) or "other"


def _mad_sd(x):
    x = np.asarray(x, float)
    if len(x) < 2:
        return 0.0
    return float(1.4826 * np.median(np.abs(x - np.median(x))))


def _clip01(x):
    return float(min(1.0, max(0.0, x)))


def _conf(margin, span):
    """0.25 at the edge of a rule up to 1.0 when it is `span` dB inside it."""
    return 0.25 + 0.75 * _clip01(margin / float(span))


def _wrap(p):
    """A position inside the beat (0..1) as a signed distance from the nearest beat line (-0.5..0.5)."""
    return (np.asarray(p, float) + 0.5) % 1.0 - 0.5


# ================================================================ finding hits in audio
def _band_envelopes(y, sr, names=("low", "mid", "high")):
    """{band: (envelope, rate)}: the zero-phase band-limited signal, rectified and averaged over a few ms, at about 4 kHz."""
    out = {}
    D = max(1, int(sr // FS_ENV))
    for name in names:
        lo, hi, smooth_ms, _ = BANDS[name]
        if hi is not None and hi >= 0.45 * sr or (lo is not None and lo >= 0.45 * sr):
            continue
        if lo is None:
            sos = sps.butter(4, hi, "lowpass", fs=sr, output="sos")
        elif hi is None:
            sos = sps.butter(4, lo, "highpass", fs=sr, output="sos")
        else:
            sos = sps.butter(4, [lo, hi], "bandpass", fs=sr, output="sos")
        x = sps.sosfiltfilt(sos, y)
        w = max(1, int(round(smooth_ms * 1e-3 * sr)))
        out[name] = (ndimage.uniform_filter1d(np.abs(x), size=w, mode="constant")[::D], sr / float(D))
    return out


def _find_events(env, fs, gap_ms, sens, onset="hit"):
    """Hits in one band's envelope: [{t, a, rise, long}]. t is where the envelope crosses half way up to its peak (seconds);
    a the hit's own amplitude with what was still ringing from before taken away; rise how far it came up (dB).
    A hit must come up fast (`sharp`) and stand clear of the median level of the 100 ms before it (`lift`): the bumps in a room's
    tail dip and rise again, but they never stand above the tail around them. onset="soft" is for a pitched instrument whose
    notes rise over some milliseconds: the rise need not be fast and t is the foot of the rise (see _foot)."""
    if len(env) < 8:
        return []
    soft = onset == "soft"
    lead = int(0.05 * fs)                                            # silence in front, so a hit on the very first sample is a peak
    env = np.concatenate([np.zeros(lead), env])
    e = 20.0 * np.log10(env + 1e-9)
    rise = (SOFT_RISE_DB if soft else RISE_DB)
    rise = rise[0] - (rise[0] - rise[1]) * float(sens)
    # a soft note is judged below by its rise from the dip just before it: a peak's prominence also counts the climb of a
    # note's own harmonics' ripple up to its loudest crest, which is no new note
    pk, _ = sps.find_peaks(e, prominence=2.0 if soft else rise, distance=max(1, int(gap_ms * fs / 1000.0)))
    if not len(pk):
        return []
    top = np.percentile(e[pk], 90)
    gate = top - (30.0 + 25.0 * float(sens))
    pk = pk[e[pk] >= gate]
    pre_n, back_n, sharp_n = int(0.100 * fs), int(0.003 * fs), int(0.006 * fs)
    sharp_need = SHARP_DB[0] - (SHARP_DB[0] - SHARP_DB[1]) * float(sens)
    lift_need = LIFT_DB[0] - (LIFT_DB[0] - LIFT_DB[1]) * float(sens)
    ev = []
    prev_ip = 0
    for ip in pk:
        lo = max(0, ip - pre_n)
        if soft:
            lo = max(lo, prev_ip)                                     # the valley is the one just before THIS note, not an older one
        prev_ip = ip
        v = float(env[lo:ip].min()) if ip > lo else 0.0
        pv = float(env[ip])
        if soft and (20.0 * math.log10((pv + 1e-9) / (v + 1e-9)) < rise):
            continue
        idx = _crossing(env, lo, ip, v, pv, 0.5)
        if soft:
            idx = _foot(env, lo, ip, v, pv, idx, fs)
        pre = float(env[max(0, int(idx) - back_n)])
        sharp = 20.0 * math.log10(pv / (float(env[max(0, int(idx) - sharp_n)]) + 1e-9))
        if not soft:
            if sharp < sharp_need:
                continue                                             # a ripple in a tail is not a hit: a hit comes up fast
            pre_i = int(idx)
            w0, w1 = max(0, pre_i - int(0.110 * fs)), max(0, pre_i - int(0.010 * fs))
            base_db = float(np.median(e[w0:w1])) if w1 - w0 >= 2 else -180.0
            if e[ip] - base_db < lift_need and sharp < sharp_need + FAST_EXTRA_DB:
                continue                                             # no louder than the tail it sits in, and no sudden jump: a ripple
        a = math.sqrt(max(pv * pv - pre * pre, 0.0))
        win = env[ip:int(ip + LONG_DECAY_S * fs)]
        long = bool(len(win) >= int(LONG_DECAY_S * fs) - 1 and win.min() > 0.25 * pv)
        ev.append({"t": (idx - lead) / fs, "a": a, "rise": float(e[ip] - e[lo:ip].min()) if ip > lo else 0.0, "long": long})
    return ev


def _crossing(env, lo, ip, v, pv, frac):
    """The (fractional) index where the envelope last crosses `frac` of the way from its valley v up to its peak pv."""
    thr = v + frac * (pv - v)
    below = np.nonzero(env[lo:ip + 1] <= thr)[0]
    j = lo + int(below[-1]) if len(below) else lo
    if j < ip and env[j + 1] > env[j]:
        return j + (thr - env[j]) / (env[j + 1] - env[j])
    return float(j)


FOOT_FRAC = (0.15, 0.5)             # the two points of a rise the foot is drawn through (shares of its height)


def _foot(env, lo, ip, v, pv, half, fs):
    """Where a rise STARTS: the straight line through two points of the rise (15 and 50 percent of its height), followed back
    down to the valley. A soft attack read at half height would read late by half its rise time; this is exact for a straight rise."""
    f1, f2 = FOOT_FRAC
    t1 = _crossing(env, lo, ip, v, pv, f1)
    t2 = _crossing(env, lo, ip, v, pv, f2)
    if t2 - t1 < 0.5:
        return float(t2)                                             # already fast: the half-height point is the onset
    return max(t1 - (t2 - t1) * f1 / (f2 - f1), t1 - 0.03 * fs)


def _level(env, fs, t, band, end=None):
    """The amplitude (dB) this band gained at time t: its peak over the next 30 ms (or up to `end`, seconds) with what was there
    just before removed."""
    i = int(round(t * fs))
    stop = 0.03 if end is None else min(0.03, max(0.004, end - t - 0.5e-3 * BANDS[band][2]))
    a, b = max(0, i - int(0.001 * fs)), min(len(env), i + int(stop * fs))
    if b <= a:
        return -180.0
    pk = float(env[a:b].max())
    pre = float(env[max(0, i - int(PRE_MS[band] * 1e-3 * fs))])
    return 20.0 * math.log10(math.sqrt(max(pk * pk - pre * pre, 0.0)) + 1e-9)


def classify_hits(y, sr, sens=0.5):
    """Hits in a drum recording sorted by where their energy is. Returns {role: [{t, a, conf}]} for kick, snare, hat, other.
    The rule: low band (under 150 Hz) beating the others is a kick; the mid band (180 Hz to 3.5 kHz) present with some top
    end is a snare; the high band (over 6 kHz) with the mid band far under it is a hat; what fits none is other. A tick at the
    same moment as a kick or snare is told apart by its band, so a kick and a hat on one beat are both found and each is
    timed in its own band."""
    envs = _band_envelopes(y, sr)
    found = {}
    for name, (env, fs) in envs.items():
        found[name] = _find_events(env, fs, BANDS[name][3], sens)

    every = np.sort(np.array([e["t"] for evs in found.values() for e in evs] or [0.0]))

    def lev(t):
        """The three bands' levels at a hit, looking only as far as the next hit of another instrument (a hat 12 ms before a
        snare is not judged by the snare's energy)."""
        k = int(np.searchsorted(every, t + 0.005))
        end = float(every[k]) - 0.001 if k < len(every) else None
        return tuple(_level(*envs[b], t, b, end) if b in envs else -180.0 for b in ("low", "mid", "high"))

    out = {r: [] for r in DRUM_ROLES}
    for e in found.get("low", []):                                   # kicks
        ll, lm, lh = lev(e["t"])
        dom = ll - max(lm, lh)
        if dom >= KICK_DOM_DB:
            out["kick"].append({"t": e["t"], "a": e["a"], "conf": _conf(dom - KICK_DOM_DB, 18.0)})
        elif dom >= OTHER_LOW_DB:
            out["other"].append({"t": e["t"], "a": e["a"], "conf": 0.3})
    for e in found.get("mid", []):                                   # snares
        ll, lm, lh = lev(e["t"])
        if lm < lh - HAT_MID_DB:
            continue                                                 # the skirt of a hat
        if ll - lm >= KICK_MID_DB:
            continue                                                 # the click of a kick
        if lh < lm - TOPLESS_DB:
            out["other"].append({"t": e["t"], "a": e["a"], "conf": 0.3})
        elif e["long"]:
            out["other"].append({"t": e["t"], "a": e["a"], "conf": 0.3})   # a cymbal
        else:
            d = lm - lh
            out["snare"].append({"t": e["t"], "a": e["a"], "conf": _conf(min(d + HAT_MID_DB, TOPLESS_DB - d), 10.0)})
    snares = np.array(sorted(h["t"] for h in out["snare"]))
    kicks = np.array(sorted(h["t"] for h in out["kick"]))
    for e in found.get("high", []):                                  # hats
        ll, lm, lh = lev(e["t"])
        t = e["t"]
        if len(snares) and np.min(np.abs(snares - t)) <= SNARE_NEAR_S:
            continue                                                 # the snare's own top end
        if len(kicks) and np.min(np.abs(kicks - t)) <= SNARE_NEAR_S and lh < ll - KICK_CLICK_DB:
            continue                                                 # the kick's own click
        d = -999.0 if ll - lm >= KICK_MID_DB else lm - lh            # mid energy a kick explains does not count against a hat
        if d <= -HAT_MID_DB:
            out["hat"].append({"t": t, "a": e["a"], "conf": _conf(min(-HAT_MID_DB - d, 20.0), 10.0)})
        else:
            out["other"].append({"t": t, "a": e["a"], "conf": 0.3})
    out["other"] = _merge_close(out["other"], 0.015)               # one cymbal is one hit, however many bands it shows up in
    return out


def _merge_close(hits, within):
    """Hits closer than `within` seconds are one hit: the earliest time with the largest amplitude."""
    out = []
    for h in sorted(hits, key=lambda x: x["t"]):
        if out and h["t"] - out[-1]["t"] <= within:
            out[-1]["a"] = max(out[-1]["a"], h["a"])
        else:
            out.append(dict(h))
    return out


SOFT_SMOOTH_MS = {"bass": 3.0}      # how much a pitched instrument's envelope is smoothed (ms); anything else 15
SOFT_LOW_HZ = {"bass": 400.0}       # the band a pitched role is looked at in (bass: under 400 Hz); anything else the whole signal


def _soft_envelope(y, sr, role):
    """The envelope of a pitched instrument (a bass, a pad, keys, a voice): the analytic signal's magnitude, which has no ripple at
    the pitch of a low note, lightly smoothed, at about 4 kHz."""
    x = y
    hi = SOFT_LOW_HZ.get(role)
    if hi is not None and hi < 0.45 * sr:
        x = sps.sosfiltfilt(sps.butter(4, hi, "lowpass", fs=sr, output="sos"), y)
    a = np.abs(sps.hilbert(x))
    D = max(1, int(sr // FS_ENV))
    w = max(1, int(round(SOFT_SMOOTH_MS.get(role, 15.0) * 1e-3 * sr)))
    return ndimage.uniform_filter1d(a, size=w, mode="constant")[::D], sr / float(D)


def stem_hits(y, sr, role, sens=0.5):
    """Hits in a recording of ONE instrument (the role is given, not guessed): [{t, a, conf}].
    A kick, snare or hat stem is looked at in its own band and a hit is where it jumps. Any other instrument is pitched or
    soft: a note is where the envelope RISES again after a dip, and its time is the foot of that rise (a straight line through
    the 15 and 50 percent points followed back down), so a slow attack is not read as late as its half-height point would be.
    A note that joins the one before without any dip in loudness cannot be seen this way: the count is then a floor."""
    band = {"kick": "low", "snare": "mid", "hat": "high"}.get(role)
    if band is not None:
        (env, fs), gap = _band_envelopes(y, sr, (band,))[band], BANDS[band][3]
        evs = _find_events(env, fs, gap, sens)
    else:
        env, fs = _soft_envelope(y, sr, role)
        evs = _find_events(env, fs, 50.0, sens, onset="soft")
        back = 0.5e-3 * SOFT_SMOOTH_MS.get(role, 15.0)            # smoothing spreads a note's start back by half its width
        evs = [dict(e, t=e["t"] + back) for e in evs]
    return [{"t": e["t"], "a": e["a"], "conf": _conf(e["rise"] - RISE_DB[1], 20.0)} for e in evs]


def _percussive(y, sr):
    """The drums out of a full mix (the percussive part of a harmonic/percussive split), at 22.05 kHz."""
    import librosa
    sr2 = 22050
    y2 = librosa.resample(y.astype(np.float32), orig_sr=sr, target_sr=sr2) if sr != sr2 else y.astype(np.float32)
    from hypnomix.ears.key import percussive_whole                  # librosa.effects.percussive to the last bit, median filters threaded
    return percussive_whole(y2, margin=2.0).astype(np.float64), sr2


def audio_roles(path, kind, tm, sens=0.5, role=None):
    """Read a file and return ({role: {"beat", "vel", "conf"}}, seconds) where beats are on the song's grid (the TimeMap).
    kind is "drums", "mix" or "stem" (then `role` names the instrument)."""
    y, sr = audio.load(path, mono=True, dtype=np.float64)
    y = y[:, 0]
    if len(y) < sr * 0.5:
        raise CreateError(f"'{Path(str(path)).name}' is shorter than half a second: there is nothing to measure")
    if not np.any(np.abs(y) > 1e-6):
        raise CreateError(f"'{Path(str(path)).name}' is silent: there is nothing to measure")
    seconds = len(y) / float(sr)
    if kind == "stem":
        found = {role: stem_hits(y, sr, role, sens)}
    else:
        if kind == "mix":
            y, sr = _percussive(y, sr)
            sens = min(sens, MIX_SENSITIVITY)
        found = classify_hits(y, sr, sens)
    scale = SOURCE_CONF[kind]
    out = {}
    for r, lst in found.items():
        if not lst:
            continue
        t = np.array([h["t"] for h in lst], float)
        a = np.array([h["a"] for h in lst], float)
        out[r] = {"beat": np.asarray(tm.beat(t), float), "vel": _amp_to_vel(a), "conf": np.array([h["conf"] for h in lst]) * scale}
    return out, seconds


def _amp_to_vel(a):
    """A velocity estimate from loudness: the instrument's loud hits (its 95th percentile) are 110, others in proportion
    to their level (amplitude), never under 1."""
    a = np.maximum(np.asarray(a, float), 1e-12)
    ref = float(np.percentile(a, 95)) if len(a) >= 8 else float(a.max())
    return np.clip(110.0 * a / ref, 1.0, 127.0)


# ================================================================ notes (MIDI)
def midi_roles(parts):
    """{role: {"beat", "vel", "conf"}} from the notes of parts read from a MIDI file. A drum part is split by the drum note
    (kick, snare, hat, other); another part is one role from its role or name. Notes starting together (a chord) count once."""
    buckets = {}
    for p in parts:
        for n in p.notes:
            r = drum_role(n.pitch) if p.is_drum else role_of_part(p)
            buckets.setdefault(r, {}).setdefault(round(n.start_beat * 480), []).append(n.vel)
    out = {}
    for r, d in buckets.items():
        keys = sorted(d)
        out[r] = {"beat": np.array([k / 480.0 for k in keys]), "vel": np.array([float(max(d[k])) for k in keys]),
                  "conf": np.ones(len(keys))}
    return out


# ================================================================ the measurement
def _slots_for(kind, swing):
    base = _KIND_SLOTS["16"]
    ks = _KIND_SLOTS.get(kind, base) if swing < 0.6 else base
    pos = [S.swung(k / 12.0, swing) for k in ks]
    order = np.argsort(pos)
    return np.array([ks[i] for i in order]), np.array([pos[i] for i in order])


def _role_swing(p, shift):
    """(swing, hits used, purity) from where the off-beat eighths fall: the mode of the positions between 0.42 and 0.72 of the
    beat, with the instrument's own on-beat shift taken away. `purity` is the share of the hits in that window that sit at the
    mode: scattered background (a room's tail) gives a low one. swing is None when there are too few hits, or they do not sit
    together, to say."""
    off = p[(p >= 0.42) & (p <= 0.72)]
    if len(off) < 8:
        return None, len(off), 0.0
    h, edges = np.histogram(off, bins=np.arange(0.42, 0.7201, 0.01))
    h = np.convolve(h, np.ones(3) / 3.0, mode="same")
    c = 0.5 * (edges[:-1] + edges[1:])[int(np.argmax(h))]
    near = off[np.abs(off - c) <= 0.04]
    purity = len(near) / float(len(off))
    if len(near) < 8 or purity < SWING_PURITY:
        return None, len(near), purity
    s = float(np.median(near)) - shift
    s = min(0.75, max(0.45, s))
    return (0.5 if abs(s - 0.5) < 0.005 else s), len(near), purity


def _wmedian(vals, weights):
    """The weighted median: the value where half the weight lies below."""
    order = np.argsort(vals)
    v, w = np.asarray(vals, float)[order], np.asarray(weights, float)[order]
    c = np.cumsum(w)
    return float(v[int(np.searchsorted(c, 0.5 * c[-1]))])


def _fill_circular(vals, known):
    """Unmeasured slots take the straight-line value between the measured ones around the beat (so a look-up between slots
    never pulls toward zero)."""
    vals = np.asarray(vals, float).copy()
    idx = [i for i in range(12) if known[i]]
    if not idx:
        return vals
    if len(idx) == 1:
        vals[:] = vals[idx[0]]
        return vals
    for i in range(12):
        if known[i]:
            continue
        prev = max([k for k in idx if k < i], default=idx[-1] - 12)
        nxt = min([k for k in idx if k > i], default=idx[0] + 12)
        w = (i - prev) / float(nxt - prev)
        vals[i] = vals[prev % 12] * (1 - w) + vals[nxt % 12] * w
    return vals


class _Grid:
    """What the measurement needs of the song: bar starts (beats), each bar's grid kind and energy, and a TimeMap."""

    def __init__(self, tm, grid, kinds, energies):
        self.tm, self.grid = tm, grid
        self.kinds, self.energies = list(kinds), list(energies)
        self.starts = np.array([grid.start(b) for b in range(1, grid.n + 1)], float)
        self.end = float(grid.end)

    @classmethod
    def from_sheet(cls, sheet):
        return cls(S.timemap(sheet), S.grid(sheet), [b.get("grid", "16") for b in sheet["bars"]],
                   [float(b.get("energy", 0.5)) for b in sheet["bars"]])

    @classmethod
    def from_timemap(cls, tm, last_beat):
        bpb = tm.beats_per_bar
        if isinstance(bpb, (list, tuple, np.ndarray)):
            lens = [float(x) for x in bpb]
            n = int(math.ceil(last_beat / max(min(lens), 1.0))) + 2
            g = BarGrid(lens, n_bars=n)
        else:
            n = int(math.ceil(max(last_beat, 1.0) / float(bpb))) + 1
            g = BarGrid(float(bpb), n_bars=n)
        return cls(tm, g.follow_tempo(tm), ["16"] * g.n, [0.5] * g.n)


def _slot_stats(slot, off, vel, min_slot_hits):
    """Per slot of the beat: (known, offset median, spread, count, velocity mean, velocity count)."""
    known = [False] * 12
    so, sd, cnt = np.zeros(12), np.zeros(12), np.zeros(12, int)
    vt, vcount = np.zeros(12), np.zeros(12, int)
    for k in range(12):
        m = slot == k
        cnt[k] = int(np.count_nonzero(m))
        if cnt[k]:
            vt[k] = float(np.mean(vel[m]))
            vcount[k] = cnt[k]
        if cnt[k] >= min_slot_hits:
            known[k] = True
            so[k] = float(np.median(off[m]))
            sd[k] = _mad_sd(off[m])
    if not any(known) and cnt.any():                                 # nothing reached the minimum: use the slot with the most hits
        k = int(np.argmax(cnt))
        m = slot == k
        known[k], so[k], sd[k] = True, float(np.median(off[m])), _mad_sd(off[m])
    return known, so, sd, cnt, vt, vcount


def _core_mask(slot, off, known, so, sd):
    """Hits that sit in their slot's cluster (within CORE_MS or four spreads of the slot's median). A slot with too few hits
    to have a median has no cluster, and neither has one whose hits are scattered all over it (a room's tail lands everywhere)."""
    core = np.zeros(len(slot), bool)
    for k in range(12):
        if known[k] and sd[k] <= CLUSTER_SD_MS:
            m = slot == k
            core[m] = np.abs(off[m] - so[k]) <= max(CORE_MS, 4.0 * max(float(sd[k]), 2.0))
    return core


def _unsupported_cells(v, pl, G, min_slot_hits):
    """Mix only: hits in a (beat of the bar, slot) cell that holds under CELL_SUPPORT of the role's busiest cell. A snare that
    plays the backbeats does not also play beats 1 and 3: those are something else (a kick's body, a bass note)."""
    bpb = max(1, int(round(G.grid.length(1))))
    gib = pl["gbeat"] - G.starts[v["idx"]]
    which = (np.floor(gib + 1e-6) % bpb).astype(int)
    key = which * 12 + pl["slot"]
    cnt = np.bincount(key[pl["fit"]], minlength=bpb * 12)
    if not cnt.any():
        return np.zeros(len(key), bool)
    need = max(float(min_slot_hits), CELL_SUPPORT * float(cnt.max()))
    return pl["fit"] & (cnt[key] < need)


def measure(roles, G, anchor="grid", min_slot_hits=3, ghost_below=0.45, source="drums"):
    """Measure every role in `roles` ({role: {"beat", "vel", "conf"}}) against the grid G. Returns a dict:
    feel (the block that goes into a sheet), hits (kick/snare/hat/other lists), summary (numbers for the report), notes.
    anchor: "grid" (offsets from the bar grid as it is), "auto" (the same, but a whole-kit shift of LARGE_SHIFT_MS or more is
    taken out as a recording delay), "kick" or "all" (offsets from the kick's median, or from the whole kit's).
    Audio is never trusted blindly: a role whose hits mostly fall between the clusters at its slots is a room's tail or bleed
    and is dropped with a note, and the song's swing is weighted by how many hits agree on it."""
    notes = []
    pre = {}
    for role, d in roles.items():
        beat = np.asarray(d["beat"], float)
        keep = (beat >= -0.3) & (beat < G.end)
        n_out = int(np.count_nonzero(~keep))
        beat = beat[keep]
        if len(beat) == 0:
            continue
        idx = np.clip(np.searchsorted(G.starts, beat, side="right") - 1, 0, len(G.starts) - 1)
        bib = beat - G.starts[idx]
        p = bib - np.floor(bib)
        pre[role] = {"beat": beat, "vel": np.asarray(d["vel"], float)[keep], "conf": np.asarray(d["conf"], float)[keep],
                     "idx": idx, "bib": bib, "p": p, "outside": n_out}
    if not pre:
        raise CreateError("no hits were found to measure: check that the file holds the drums and starts with the sheet's recording")
    # the pooled on-beat shift, for an instrument with too few on-beat hits of its own
    on_all = np.concatenate([_wrap(v["p"])[np.abs(_wrap(v["p"])) < 0.12] for v in pre.values()])
    pooled_shift = float(np.median(on_all)) if len(on_all) >= 4 else 0.0
    swings, n_off, purity = {}, {}, {}
    for role, v in pre.items():
        w = _wrap(v["p"])
        on = w[np.abs(w) < 0.12]
        shift = float(np.median(on)) if len(on) >= 4 else pooled_shift
        swings[role], n_off[role], purity[role] = _role_swing(v["p"], shift)
    have = {r: swings[r] for r in swings if swings[r] is not None}
    song_swing = 0.5
    if have:
        song_swing = _wmedian(list(have.values()), [n_off[r] for r in have])
        top = max(n_off[r] for r in have)
        for r in list(have):                                         # a light role against a heavy one: the heavy one is believed
            if abs(have[r] - song_swing) > SWING_DISAGREE and (n_off[r] < 0.34 * top or purity[r] < 0.8):
                notes.append(f"the {r} swing ({100 * have[r]:.0f} percent, from {n_off[r]} hits, {100 * purity[r]:.0f} percent of its "
                             f"off-beat hits together) disagrees with the song's ({100 * song_swing:.0f} percent, from {top} hits): "
                             f"the song's was used for it")
                swings[r] = None
                del have[r]
        song_swing = _wmedian(list(have.values()), [n_off[r] for r in have])
    else:
        notes.append("too few off-beat hits sitting together to measure swing: it is taken as straight (50 percent)")
    # place every hit on its slot, and measure the offset from the swung grid
    placed = {}
    for role, v in pre.items():
        sw = swings[role] if swings[role] is not None else song_swing
        slot = np.zeros(len(v["beat"]), int)
        gbeat = np.zeros(len(v["beat"]))
        fits = np.zeros(len(v["beat"]), bool)
        for kind in set(G.kinds[i] for i in np.unique(v["idx"])):
            sel = np.array([G.kinds[i] == kind for i in v["idx"]])
            ks, pos = _slots_for(kind, sw)
            ext = np.concatenate([pos - 1.0, pos, pos + 1.0])
            ext_k = np.concatenate([ks, ks, ks])
            gaps = np.diff(np.concatenate([pos, [pos[0] + 1.0]]))
            prev_gap = np.concatenate([[gaps[-1]], gaps[:-1]])
            thr = 0.4 * np.minimum(gaps, prev_gap)
            ext_thr = np.concatenate([thr, thr, thr])
            dist = np.abs((v["p"][sel] - pooled_shift)[:, None] - ext[None, :])      # slots are found with the whole kit's shift taken out
            j = np.argmin(dist, axis=1)
            slot[sel] = ext_k[j]
            gbeat[sel] = G.starts[v["idx"][sel]] + np.floor(v["bib"][sel]) + ext[j]
            fits[sel] = dist[np.arange(len(j)), j] <= ext_thr[j]
        off = (np.asarray(G.tm.sec(v["beat"])) - np.asarray(G.tm.sec(gbeat))) * 1000.0
        placed[role] = {"slot": slot, "gbeat": gbeat, "fit": fits, "off": off, "swing": sw,
                        "drop": np.zeros(len(slot), bool)}
    if source == "mix":                                              # from a mix, hits in cells the instrument never plays are dropped
        for role, pl in placed.items():
            pl["drop"] = _unsupported_cells(pre[role], pl, G, min_slot_hits)
            pl["fit"] = pl["fit"] & ~pl["drop"]
    # anchor
    shift_ms = 0.0
    removed = False
    allfit = np.concatenate([placed[r]["off"][placed[r]["fit"] & (placed[r]["slot"] == 0)] for r in placed if r in DRUM_ROLES] or [np.zeros(0)])
    grid_shift = float(np.median(allfit)) if len(allfit) >= 4 else 0.0
    if anchor == "kick" and "kick" in placed and placed["kick"]["fit"].any():
        shift_ms = float(np.median(placed["kick"]["off"][placed["kick"]["fit"]]))
    elif anchor == "all":
        shift_ms = grid_shift
    elif anchor == "auto" and abs(grid_shift) >= LARGE_SHIFT_MS:
        shift_ms = grid_shift
        removed = True
        notes.append(f"the whole kit sits {abs(grid_shift):.0f} ms {'behind' if grid_shift > 0 else 'ahead of'} the grid: that is usually a "
                     f"delay in the recording or bar lines read a little off, not the players, so {abs(grid_shift):.0f} ms was taken out of "
                     f"every offset (the way --anchor all does). To keep it as the players' own feel, give --anchor grid")
    elif anchor == "grid" and abs(grid_shift) >= LARGE_SHIFT_MS:
        notes.append(f"the whole kit sits {abs(grid_shift):.0f} ms {'behind' if grid_shift > 0 else 'ahead of'} the grid: that is usually a "
                     f"delay in the recording or bar lines read a little off, not the players. --anchor kick or --anchor all measures "
                     f"them against each other instead")
    for pl in placed.values():
        pl["off"] = pl["off"] - shift_ms
    mean_e = float(np.mean(G.energies)) if G.energies else 0.5
    feel_roles, hits_out, summary = {}, {r: [] for r in DRUM_ROLES}, {}
    jit_sq, jit_n = 0.0, 0
    for role, v in pre.items():
        pl = placed[role]
        fit, drop = pl["fit"], pl["drop"]
        n_drop = int(np.count_nonzero(drop))
        n_all = len(v["beat"]) - n_drop
        n = int(np.count_nonzero(fit))
        summary[role] = {"found": int(len(v["beat"])), "on_grid": n, "outside_song": int(v["outside"]), "conf": float(np.mean(v["conf"])),
                         "dropped": n_drop}
        slot, off, vel = pl["slot"][fit], pl["off"][fit], v["vel"][fit]
        bar_idx, gbeat_fit = v["idx"][fit], pl["gbeat"][fit]
        # the slots' clusters: what sits in them is the player, what does not is background (a room's tail, bleed)
        core_share = 1.0
        if n >= MIN_ROLE_HITS:
            known, so, sd, cnt, vt, vcount = _slot_stats(slot, off, vel, min_slot_hits)
            core = _core_mask(slot, off, known, so, sd)
            core_share = float(np.count_nonzero(core)) / max(1, n_all)
            if source != "midi" and int(np.count_nonzero(core)) >= MIN_ROLE_HITS:
                slot, off, vel, bar_idx, gbeat_fit = slot[core], off[core], vel[core], bar_idx[core], gbeat_fit[core]
                n = len(slot)
                known, so, sd, cnt, vt, vcount = _slot_stats(slot, off, vel, min_slot_hits)
        else:
            known = None
        summary[role]["core_share"] = round(core_share, 3)
        # every hit goes on the sheet's list; one that fits no slot is put on the nearest twelfth with a lower confidence
        if role in DRUM_ROLES:
            for i in range(len(v["beat"])):
                if drop[i]:
                    continue
                if fit[i]:
                    gb, o, c = float(pl["gbeat"][i]), float(pl["off"][i]), float(v["conf"][i])
                else:
                    gb = round(float(v["beat"][i]) * 12.0) / 12.0
                    o = float((np.asarray(G.tm.sec(v["beat"][i])) - np.asarray(G.tm.sec(gb))) * 1000.0) - shift_ms
                    c = 0.5 * float(v["conf"][i])
                h = {"beat": round(gb, 6), "strength": round(min(1.0, float(v["vel"][i]) / 127.0), 4),
                     "offset_ms": round(o, 2), "conf": round(c, 3)}
                if source == "mix":
                    h["from_mix"] = True                             # a rough list: other tools may weigh it less
                hits_out[role].append(h)
        if n < MIN_ROLE_HITS:
            summary[role]["measured"] = False
            continue
        unsure = float(np.mean(v["conf"])) < 0.4                     # the "other" drawer: it must show more to be believed
        if source != "midi" and core_share < CORE_TRUST + (0.25 if unsure else 0.0):
            summary[role]["measured"] = False
            summary[role]["untrusted"] = True
            if role in hits_out:
                hits_out[role] = []
            notes.append(f"only {100 * core_share:.0f} percent of the {n_all} {role} hits sit in a slot's cluster; the rest fall between the "
                         f"slots. That is a room's tail, bleed or something else, not one player: the {role} is not used")
            continue
        so_full = _fill_circular(so, known)
        overall = _wmedian(off, np.maximum(vel, 1.0))                 # loud hits count more: soft copies (a room's echo) do not move it
        resid = off - so_full[slot]
        jitter = float(min(_mad_sd(resid), 50.0))
        vmean = float(np.mean(vel))
        vt_full = np.where(vcount >= max(1, min_slot_hits), vt, vmean)
        vres = vel - vt_full[slot]
        vspread = float(np.std(vres)) if len(vres) > 1 else 0.0
        p90 = float(np.percentile(vel, 90))
        ghost = float(np.mean(vel < ghost_below * p90)) if p90 > 0 else 0.0
        fr = {"slot_offset_ms": [round(float(x), 2) for x in so_full], "swing": round(float(pl["swing"]), 4),
              "jitter_ms": round(jitter, 2), "vel_template": [round(float(x), 1) for x in vt_full],
              "vel_mean": round(vmean, 1), "vel_spread": round(vspread, 1), "n": n,
              "slot_n": [int(x) for x in cnt], "slot_min": int(max(1, min_slot_hits)),
              "slot_spread_ms": [round(float(x), 2) if known[i] else None for i, x in enumerate(sd)],
              "offset_ms": round(overall, 2), "spread_ms": round(_mad_sd(off), 2), "ghost_share": round(ghost, 3),
              "conf": round(float(np.mean(v["conf"][fit])), 3), "off_grid_share": round(1.0 - n / float(max(1, n_all)), 3),
              "core_share": round(core_share, 3), "swing_measured": bool(swings[role] is not None),
              "swing_n": int(n_off[role]) if swings[role] is not None else 0, "velocity_from": "midi" if source == "midi" else "loudness"}
        # the accent pattern across the beats of the bar
        bpb = int(round(G.grid.length(1)))
        if 1 <= bpb <= 12:
            bv = []
            gib = gbeat_fit - G.starts[bar_idx]
            which = (np.floor(gib + 1e-6) % bpb).astype(int)
            for b in range(bpb):
                m = which == b
                bv.append(round(float(np.mean(vel[m])), 1) if np.count_nonzero(m) >= min_slot_hits else None)
            fr["beat_vel"] = bv
        # how the velocity follows the section's energy
        en = np.array([G.energies[i] for i in bar_idx])
        if n >= 20 and float(en.max() - en.min()) >= 0.2:
            ratio = vel / np.maximum(vt_full[slot], 1.0)
            A = np.vstack([en - en.mean(), np.ones(len(en))]).T
            slope = float(np.linalg.lstsq(A, ratio, rcond=None)[0][0])
            fr["energy_slope"] = round(max(-0.5, min(1.5, slope)), 3)
            fr["energy_ref"] = round(float(en.mean()), 3)
        if source == "mix" and (jitter > MIX_TRUST["scatter_ms"] or fr["conf"] < MIX_TRUST["conf"] or fr["off_grid_share"] > MIX_TRUST["off_grid"]
                                or n_drop > 0.25 * (n + n_drop)):
            summary[role]["measured"] = False
            summary[role]["untrusted"] = True
            if role in hits_out:
                hits_out[role] = []
            notes.append(f"the {role} found in the mix is mixed up with other sounds (scatter {jitter:.1f} ms, confidence {fr['conf']:.2f}, "
                         f"{100 * fr['off_grid_share']:.0f} percent between slots, {n_drop} hits where it never plays): not used. "
                         f"A drum stem measures it reliably")
            continue
        if n_drop:
            notes.append(f"{n_drop} {role} hits in the mix sat on beats and slots where the {role} does not play (something else, "
                         f"like a kick's body or a bass note): left out of the habits and the hit list")
        if source != "midi":
            if core_share < CORE_WARN:
                notes.append(f"{100 * (1 - core_share):.0f} percent of the {role} hits sat between the slots' clusters and were left "
                             f"out of the habits (rolls, flams and fills, or a room's tail or bleed adding extra hits)")
            if role in ("kick", "snare") and cnt.max() < 0.5 * n:
                notes.append(f"the {role} hits are spread over many slots (the busiest holds {100 * cnt.max() / n:.0f} percent): "
                             f"a {role} usually sits on a few. Extra hits from a room's tail or bleed would look like this")
            if ghost >= GHOST_WARN:
                notes.append(f"{100 * ghost:.0f} percent of the {role} hits are soft (ghost notes). If the player does not play that "
                             f"many, a room's tail or bleed is adding soft copies of the hits: check the source")
        jit_sq += jitter * jitter * n
        jit_n += n
        feel_roles[role] = fr
        summary[role].update({"measured": True, "offset_ms": overall, "spread_ms": fr["spread_ms"], "swing": float(pl["swing"]),
                              "swing_measured": fr["swing_measured"], "jitter_ms": jitter, "ghost_share": ghost})
    drum_measured = [r for r in feel_roles if r in DRUM_ROLES]
    if len(drum_measured) >= 2 and source in ("drums", "stem", "midi"):
        quality = "measured"
    elif feel_roles:
        quality = "partial"
    else:
        quality = "default"
    song_jitter = math.sqrt(jit_sq / jit_n) if jit_n else S.DEFAULT_JITTER_MS
    for r in hits_out:
        hits_out[r].sort(key=lambda h: h["beat"])
    meas = [(r, feel_roles[r]["swing"], feel_roles[r]["swing_n"]) for r in feel_roles if feel_roles[r]["swing_measured"]]
    feel_swing = _wmedian([m[1] for m in meas], [m[2] for m in meas]) if meas else 0.5
    if len(meas) >= 2 and max(m[1] for m in meas) - min(m[1] for m in meas) > SWING_DISAGREE:
        notes.append("the instruments do not agree on swing (" + ", ".join(f"{r} {100 * s:.0f} percent from {n} hits" for r, s, n in meas)
                     + f"): the song's swing, {100 * feel_swing:.0f} percent, is the one the most hits agree on")
    feel = {"roles": feel_roles, "source_quality": quality, "swing": round(float(feel_swing), 4),
            "looseness_ms": round(song_jitter, 2), "grid_shift_ms": round(grid_shift, 2), "anchor": "all" if removed else anchor,
            "source": source}
    if removed:
        feel["recording_delay_removed_ms"] = round(grid_shift, 2)
    for r in feel_roles:
        if feel_roles[r]["jitter_ms"] > SD_CAP_MS:
            notes.append(f"the {r} scatter is {feel_roles[r]['jitter_ms']:.1f} ms: a tool will add at most {SD_CAP_MS:g} ms of it")
    unmeasured = [r for r in summary if not summary[r].get("measured") and not summary[r].get("untrusted")]
    if unmeasured:
        notes.append("too few hits for a measured feel (" + ", ".join(f"{r}: {summary[r]['on_grid']}" for r in unmeasured) +
                     f"; at least {MIN_ROLE_HITS} on the grid are needed): the stated defaults apply there")
    return {"feel": feel, "hits": hits_out, "summary": summary, "notes": notes}


# ================================================================ the report
_PLURAL_ROLES = ("hat", "other", "keys", "pad")                      # said with "sit" and "push": the hats sit, the keys push


def _name(role):
    return {"kick": "the kick", "snare": "the snare", "hat": "the hats", "other": "the other drums"}.get(role, f"the {role}")


def _phrase(role, ms):
    plural = role in _PLURAL_ROLES
    if abs(ms) < 1.5:
        return f"{_name(role)} {'sit' if plural else 'sits'} on the grid ({ms:+.1f} ms)"
    if ms > 0:
        return f"{_name(role)} {'sit' if plural else 'sits'} {ms:.0f} ms behind"
    return f"{_name(role)} {'push' if plural else 'pushes'} {-ms:.0f} ms"


def _ordered(roles):
    """Drum roles first (kick, snare, hat, other), then every other instrument in the order given."""
    roles = list(roles)
    return [r for r in DRUM_ROLES if r in roles] + [r for r in roles if r not in DRUM_ROLES]


def swing_words(s):
    pc = 100.0 * s
    if abs(s - 0.5) < 0.01:
        return f"{pc:.0f} percent (straight)"
    if s >= 0.64:
        return f"{pc:.0f} percent (triplet feel)"
    return f"{pc:.0f} percent"


def report_lines(res, label=""):
    """The plain report for a measurement (what `feel` prints). Every instrument that was found is named, drums and others."""
    feel, summ = res["feel"], res["summary"]
    lines = []
    roles = _ordered(summ)
    found = ", ".join(f"{r} {summ[r]['found']}" for r in roles) or "none"
    lines.append(f"Hits found{' in ' + label if label else ''}: {found}")
    lines.append("  (sorted by where each one's energy is; confidence " + ", ".join(f"{r} {summ[r]['conf']:.2f}" for r in roles) + ")")
    sentence = [_phrase(r, summ[r]["offset_ms"]) for r in roles if summ.get(r, {}).get("measured")]
    sw = f"swing {swing_words(feel['swing'])}"
    if sentence:
        lines.append("In words: " + ", ".join(sentence) + "; " + sw + ".")
    else:
        lines.append("In words: no instrument had enough hits to measure; " + sw + ".")
    lines.append(f"Looseness: {feel['looseness_ms']:.1f} ms of white scatter left after the habits are taken out.")
    if feel.get("recording_delay_removed_ms") is not None:
        lines.append(f"A recording delay of {feel['recording_delay_removed_ms']:+.0f} ms (the whole kit's shift from the grid) was taken out of "
                     f"every offset below.")
    elif feel["anchor"] != "grid":
        lines.append(f"Offsets are measured from the {'kick' if feel['anchor'] == 'kick' else 'whole kit'}'s own median, not from the grid.")
    for role in _ordered(feel["roles"]):
        fr = feel["roles"][role]
        sd = fr["slot_spread_ms"]
        cells = []
        for k in range(12):
            if sd[k] is not None:
                cells.append(f"{SLOT_NAMES.get(k, 'slot %d' % k)} {fr['slot_offset_ms'][k]:+.1f} (+/-{sd[k]:.1f}, {fr['slot_n'][k]})")
        lines.append(f"  {role:<6} {fr['n']} hits, {fr['offset_ms']:+.1f} ms overall, swing {100 * fr['swing']:.0f}"
                     + ("" if fr["swing_measured"] else " (borrowed)") + f", scatter {fr['jitter_ms']:.1f} ms, ghosts {100 * fr['ghost_share']:.0f} percent")
        lines.append("         offsets: " + "; ".join(cells))
        lines.append("         velocity by slot: " + ", ".join(f"{SLOT_NAMES.get(k, k)} {fr['vel_template'][k]:.0f}"
                                                              for k in range(12) if fr["slot_n"][k] >= 1 and k in (0, 3, 6, 9, 4, 8, 2, 10)))
        if fr.get("beat_vel") and any(x is not None for x in fr["beat_vel"]):
            lines.append("         velocity by beat: " + ", ".join(f"{i + 1}: {x:.0f}" for i, x in enumerate(fr["beat_vel"]) if x is not None))
    for r, s in summ.items():
        if s.get("outside_song"):
            lines.append(f"  {s['outside_song']} {r} hits fall outside the song's bars and were left out")
        between = s["found"] - s["on_grid"] - s.get("dropped", 0)
        if between > 0 and s.get("measured"):
            lines.append(f"  {between} {r} hits sat between slots (rolls, flams, fills): kept in the hit list, not in the habits")
    return lines


# ================================================================ the whole job
def _sheet_source(sheet, base):
    """Files the sheet names that can be found: ({role: path}, drums path, mix path)."""
    src = sheet.get("source") or {}

    def find(p):
        if not p:
            return None
        q = Path(str(p)).expanduser()
        for c in ([q] if q.is_absolute() else [(base / q) if base else q, q]):
            if c.is_file():
                return c
        return None
    stems = {r: find(p) for r, p in (src.get("stems") or {}).items() if r in FEEL_STEM_ROLES}      # a stem named for its track (hear's) is no role here
    return {r: p for r, p in stems.items() if p}, find((src.get("stems") or {}).get("drums")), find(src.get("mix"))


def analyse(sheet=None, drums=None, mix=None, stems=None, midi=None, anchor="grid", sensitivity=0.5, min_slot_hits=3,
            ghost_below=0.45, base_dir=None):
    """The whole measurement. Give a sheet (needed for audio) and one or more of: `drums` (path), `mix` (path), `stems`
    ({role: path}), `midi` (path). Returns what `measure` returns, plus label, source and bars."""
    roles, labels, seconds, kind_used, extra_notes = {}, [], None, [], []
    tm = G = None
    if sheet is not None:
        G = _Grid.from_sheet(sheet)
        tm = G.tm
    mparts = None
    if midi:
        mparts, mtm, _ = smf.read_smf(midi)
        if tm is None:
            tm = mtm
        extra_notes.extend(getattr(mtm, "notes", []) or [])
    if not (midi or drums or mix or stems):
        if sheet is None:
            raise CreateError("give something to measure: --drums, --stem, --mix or a MIDI file")
        s_stems, s_drums, s_mix = _sheet_source(sheet, base_dir)
        if s_drums:
            drums = s_drums
        elif s_stems:
            stems = s_stems
        elif s_mix:
            mix = s_mix
        else:
            raise CreateError("give something to measure: --drums, --stem, --mix or a MIDI file (the sheet names no file that can be found)")
    if (drums or mix or stems) and G is None:
        raise CreateError("measuring audio needs the song's lead sheet for its bar lines: give --sheet PATH (feel never fits a grid "
                          "to the hits it measures)")
    if drums:
        r, seconds = audio_roles(drums, "drums", tm, sensitivity)
        roles.update(r)
        labels.append(Path(str(drums)).name)
        kind_used.append("drums")
    if mix:
        r, sec2 = audio_roles(mix, "mix", tm, sensitivity)
        for k, v in r.items():
            if k not in roles:
                roles[k] = v
        seconds = seconds or sec2
        labels.append(Path(str(mix)).name)
        kind_used.append("mix")
    for role, path in (stems or {}).items():
        r, sec2 = audio_roles(path, "stem", tm, sensitivity, role=role)
        roles.update(r)
        seconds = seconds or sec2
        labels.append(Path(str(path)).name)
        kind_used.append("stem")
    if mparts is not None:
        r = midi_roles(mparts)
        roles.update(r)
        labels.append(Path(str(midi)).name)
        kind_used.append("midi")
        if G is None:
            last = max([float(v["beat"].max()) for v in r.values()] + [1.0])
            G = _Grid.from_timemap(tm, last)
    source = "midi" if kind_used == ["midi"] else "mix" if kind_used == ["mix"] else "stem" if kind_used and set(kind_used) == {"stem"} else "drums"
    res = measure(roles, G, anchor, min_slot_hits, ghost_below, source)
    res["notes"] = extra_notes + res["notes"]
    res["label"] = ", ".join(dict.fromkeys(labels))
    res["seconds"] = seconds
    res["bars"] = G.grid.n
    res["source"] = source
    if any(r not in DRUM_ROLES for r in (stems or {})):
        res["notes"].append("a pitched or soft instrument's notes are found by their rise in loudness: a note that joins the one before "
                            "without a dip is not seen, so the count is a floor, and a slow attack reads a little late (its start is "
                            "estimated from the foot of the rise)")
    if source == "mix":
        res["notes"].append("measured from a full mix: the drums were pulled out first and the sorting is rougher; confidence is lower. "
                            "A drum stem gives a more reliable answer")
    return res


def apply_to_sheet(sheet, res):
    """A copy of the sheet with the measured feel and hit lists in it. Roles this run did not measure keep what the sheet had."""
    new = copy.deepcopy(sheet)
    old = new.get("feel") or {"roles": {}, "source_quality": "default"}
    roles = dict(old.get("roles") or {})
    roles.update(res["feel"]["roles"])
    f = {k: v for k, v in res["feel"].items() if k != "roles"}
    if not res["feel"]["roles"] and old.get("source_quality"):
        f["source_quality"] = old["source_quality"]                 # nothing new was measured: the sheet keeps what it had
    f["roles"] = roles
    new["feel"] = f
    hits = dict(new.get("hits") or {})
    rough = res["feel"].get("source") == "mix"
    for r, lst in res["hits"].items():
        if lst:
            old = hits.get(r) or []
            if rough and old and not any(h.get("from_mix") for h in old):
                continue                                             # a list read from a stem or MIDI is not replaced by one read from a mix
            hits[r] = lst
    new["hits"] = hits
    return new


def to_json(res, label=""):
    return {"kind": "hypnomix feel", "version": 1, "label": label or res.get("label", ""), "feel": res["feel"], "hits": res["hits"],
            "summary": res["summary"], "notes": res["notes"], "bars": res.get("bars"), "seconds": res.get("seconds")}


# ================================================================ the command
def _parse_stems(items):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise CreateError(f"--stem wants ROLE=PATH (like kick=kick.wav), not {it!r}")
        role, path = it.split("=", 1)
        role = role.strip().lower()
        if not re.match(r"^[a-z][a-z0-9]*$", role):
            raise CreateError(f"--stem role {role!r} must be one word (kick, snare, hat, bass, keys...)")
        out[role] = path.strip()
    return out


def main(argv=None):
    ap = O.parser("feel", __doc__, PARAMS, PRESETS, takes=1)
    ap.add_argument("midi", nargs="?", default=None, help="a MIDI file of notes you played (measured exactly)")
    ap.add_argument("--drums", metavar="PATH", default=None, help="a drum stem or a bounce of the drums (the best source)")
    ap.add_argument("--mix", metavar="PATH", default=None, help="a full mix (the drums are pulled out first: rougher)")
    ap.add_argument("--stem", action="append", metavar="ROLE=PATH", help="one instrument alone, by role (kick, snare, hat, bass...); repeat it")
    a = ap.parse_args(argv)
    values = P.resolve(a, PARAMS, PRESETS)
    run = O.Run.from_args("feel", a, values)
    if run.lock:
        raise CreateError("--lock does nothing for feel: it measures, it makes no part to keep bars of")
    if run.takes != 1:
        raise CreateError("--takes does nothing for feel: it makes one measurement, so there is nothing to choose between")
    sheet = run.load_sheet(required=False, need_chords=False)
    stems = _parse_stems(a.stem)
    base = run.sheet_path.parent if run.sheet_path else None
    res = analyse(sheet, a.drums, a.mix, stems, a.midi, values["anchor"], values["sensitivity"], values["min_slot_hits"],
                  values["ghost_below"], base)
    run.title(res["label"] or "measured")
    run.say(f"Measured against {'the lead sheet' if sheet is not None else 'the MIDI file'}'s bar grid"
            + (f", {res['bars']} bars" if res.get("bars") else "")
            + (f", {res['seconds']:.1f} s of audio" if res.get("seconds") else ""))
    lines = report_lines(res, res["label"])
    for l in lines:
        run.say(l)
    for n in res["notes"]:
        run.warn(n)
    doc = to_json(res)
    run.write_json("feel.json", doc, hits=sum(len(v) for v in res["hits"].values()))
    run.write_text("feel.txt", "\n".join(lines) + "\n", encoding="utf-8")
    if sheet is not None:
        new = apply_to_sheet(sheet, res)
        bad = S.validate(new)
        if bad:
            raise CreateError("the sheet with the new feel is not sound: " + "; ".join(bad[:3]))
        run.write_json("sheet.json", new, roles=len(new["feel"]["roles"]))
    return run.finish({"feel": res["feel"], "summary": res["summary"]})


if __name__ == "__main__":
    main()
