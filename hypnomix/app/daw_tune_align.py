"""HypnoMix Studio: Tune & Align backend (clip pitch and level analysis, gentle surgical apply).

analyze_clip_notes(wav) reads a sung clip into notes, the data the Tune & Align editor draws:

    {"notes": [{id, t0, t1, centre, note, cents_off, abs_cents, suggested_cents, action, decision, kind,
                chord_at_note, suggest, is_breath_or_sibilance, vibrato_depth_cents, vibrato_rate_hz,
                scoop_cents, drift_cents_per_s, rms_db, level_even_db, sure}],
     "pitch_curve": [...MIDI or None every pitch_step s], "pitch_step", "humanity_budget", "decisions_count", ...}

The rules are HypnoMix's gentle-tuning ones (the human feel stays):
  - only a note more than 20 cents off is moved, only 35% of the way ("natural"), never more than 25 cents;
  - only the note's centre moves: the whole note shifts by one amount that glides in and out (a raised-cosine
    ramp), so vibrato, scoops and falls keep their shape;
  - the chord under the note is checked first: when the nearest semitone clashes with the chord and the other
    neighbour is a chord tone, the note is a DECISION for a person ("ask"), never moved automatically;
    a note more than 45 cents off is a decision too ("flag": maybe a different note was meant);
  - breaths and sibilants (unpitched sounds) and short ornaments (< 0.15 s) are left alone;
  - level: each note's RMS over its middle 60%; only notes more than 2 dB from the clip's typical level are
    evened, halfway, at most 4 dB, and at most 20% of the notes.

apply_note_edits(wav, out, edits) renders approved edits into a NEW file (the original is never written), then
measures the result: no clicks at any edit edge, vibrato kept (>= 90% of its depth), shift and gain within the
budget. Rubber Band (formants kept) is used when installed, else a phase-vocoder shift (at <= 25 cents the
formant movement is under 1.5%, too small to hear).
"""
from __future__ import annotations

import math
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path


from hypnomix.app import daw_chord_track as CT


class _LazyNumpy:
    """numpy, imported on first use: server.py mounts this module's routes and its start-up must not pull numpy in
    (tests/test_python_startup_budget.py)."""

    def __getattr__(self, name):
        import numpy
        return getattr(numpy, name)


np = _LazyNumpy()

TUNE_FRACTION = {"gentle": 0.25, "natural": 0.35, "tight": 0.6}
MIN_OFF_C = 20.0          # closer than this: left alone
FLAG_C = 45.0             # further than this: a person decides (a different note may have been meant)
MAX_SHIFT_C = 25.0        # the most any note is moved
ORNAMENT_S = 0.15         # shorter notes keep their pitch (passing notes, runs)
LEVEL_OUTLIER_DB = 2.0
LEVEL_SHARE_MAX = 0.20
LEVEL_MAX_DB = 4.0
VIBRATO_KEEP_MIN = 0.90
VIBRATO_KEEP_MIN_BIG = 0.80  # intentional >25c half-step shifts (allow_bigger=True) have slightly higher pitch-tracker variance on short notes
SLIDE_STD_C = 55.0        # middle-60% pitch std >= this is an expressive vocal slide/scoop, not a sustained out-of-tune note
RAMP_S = 0.08             # every pitch move glides in and out over about this long
GAIN_RAMP_S = 0.03
VOCODER_XFADE_S = 0.015   # the phase-vocoder fallback joins the dry and the shifted audio over this long (short: no two-pitch beating)
SPAN_FADE_S = 0.003       # a rendered span cut out of a longer file gets this fade where it was cut
BIG_SHIFT_C = 100.0       # the most a note is moved when the person explicitly turns on "Allow bigger moves"
MIN_NOTE_S = 0.03         # an edited note is never shorter than this
MAX_NUDGE_MS = 80.0       # the most a note's start is moved in time (gentle: a nudge, never a re-timing)
ALIGN_NEAR_S = 0.06       # "Align to": only onsets within this of a guide onset are pulled
ALIGN_FRACTION = 0.5      # ... halfway (group-average spirit), never fully onto the guide
MIN_NUDGE_MS = 1.0        # a smaller nudge than this is inaudible and is not rendered (a stretch change that small only risks a glitch)
MIN_LEAD_S = 0.01         # a nudged note keeps at least this much of its lead-in (the part stretched with it) after the nudge
TIME_PAD_S = 0.15         # the quiet lead-in in front of a nudged note that is stretched along with it
FLAT_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]


RUBBERBAND_TIMEOUT_S = 600  # one clip through Rubber Band: far past any real render, but a hung run never holds the request


def _real(v, what):
    """`v` as a finite float; ValueError (a plain sentence) for text, True / False, NaN or infinity. A NaN cents or
    level value passed every budget check (NaN > 25 is False) and rendered the whole clip as NaN."""
    if isinstance(v, bool):
        raise ValueError(f"{what} must be a number")
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{what} must be a number") from None
    if not math.isfinite(f):
        raise ValueError(f"{what} must be a real number")
    return f


def _rubberband(args):
    """Run the rubberband program (no console window on Windows, never longer than RUBBERBAND_TIMEOUT_S)."""
    from hypnomix.core.tools import no_window_kwargs
    try:
        return subprocess.run(["rubberband", *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=RUBBERBAND_TIMEOUT_S, **no_window_kwargs())
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Rubber Band did not finish in {RUBBERBAND_TIMEOUT_S // 60} minutes") from None


# ------------------------------------------------------------------ reading
def _load(path):
    from hypnomix.core import dsp
    y, sr = dsp.load(str(path))
    return y, int(sr)


def _track(mono, sr):
    """MIDI pitch (NaN unvoiced) on tune.py's 10 ms grid, and that grid's step in seconds."""
    from hypnomix.studio import tune as T
    return np.asarray(T.track_pitch(mono.astype(np.float32), sr), float), T.HOP / T.SR_A


def _segment(midi):
    from hypnomix.studio import tune as T
    return T.segment_notes(midi)


def _rms_db(x):
    return float(20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-12)) if len(x) else -120.0


def vibrato(body_midi, dt):
    """(depth in cents, peak to centre; rate Hz) of a note's pitch frames: the 3-9 Hz part of the pitch after its
    slow movement (a quadratic) is taken out. Depth 0 when there is too little to measure."""
    b = np.asarray(body_midi, float)
    b = b[np.isfinite(b)]
    if len(b) < max(8, int(0.25 / dt)):
        return 0.0, 0.0
    x = np.arange(len(b)) * dt
    resid = b - np.polyval(np.polyfit(x, b, 2), x)
    n = 1 << int(math.ceil(math.log2(len(resid) * 4)))
    spec = np.abs(np.fft.rfft(resid * np.hanning(len(resid)), n))
    f = np.fft.rfftfreq(n, dt)
    band = (f >= 3.0) & (f <= 9.0)
    if not band.any() or spec[band].max() <= 1e-12:
        return 0.0, 0.0
    rate = float(f[band][np.argmax(spec[band])])
    depth = float(np.sqrt(2) * np.std(resid) * 100)
    return round(depth, 1), round(rate, 2)


def _scoop_and_drift(body, centre, dt):
    b = np.asarray(body, float)
    head = b[: max(2, int(0.06 / dt))]
    head = head[np.isfinite(head)]
    scoop = float((np.median(head) - centre) * 100) if len(head) else 0.0
    L = len(b)
    mid = b[int(L * 0.2): max(int(L * 0.2) + 2, int(L * 0.8))]
    ok = np.isfinite(mid)
    drift = 0.0
    if ok.sum() >= 4:
        x = np.arange(len(mid))[ok] * dt
        drift = float(np.polyfit(x, mid[ok], 1)[0] * 100)
    return round(scoop, 1), round(drift, 1)


def _name(m):
    m = int(round(m))
    return f"{FLAT_NAMES[m % 12]}{m // 12 - 1}"


def _chord_at(chords, t):
    """chords: [{t0, t1, name|label}] (seconds) -> (label, pcs) at time t, or (None, [])."""
    for c in chords or ():
        t0, t1 = float(c.get("t0", c.get("start", 0))), float(c.get("t1", c.get("end", 0)))
        if t0 <= t < t1:
            label = c.get("name") or c.get("label")
            try:
                p = CT.parse_chord(label)
            except ValueError:
                return label, []
            return (label, CT.chord_pcs(p["root"], p["quality"])) if p else (None, [])
    return None, []


_PC_NAMES = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")
CONSONANT_INTERVALS = frozenset({0, 3, 4, 5, 7, 8, 9})
CLASH_INTERVALS = frozenset({1, 11})


def _pc_name(pc):
    return _PC_NAMES[int(pc) % 12]


def _resolve_guide_pitch(guide_midi):
    """Return a single finite guide MIDI pitch from a scalar or sequence, or None."""
    if guide_midi is None:
        return None
    if isinstance(guide_midi, (int, float)):
        val = float(guide_midi)
        return val if math.isfinite(val) else None
    arr = np.asarray(guide_midi, dtype=float)
    fin = arr[np.isfinite(arr)]
    if len(fin) == 0:
        return None
    return float(np.median(fin))


def _resolve_half_step_with_guide(cand, guide_pitch):
    """Resolve an ambiguous [lo, hi] pair against a guide vocal pitch, rejecting {1, 11} clashes."""
    g = _resolve_guide_pitch(guide_pitch)
    if g is None:
        return None, None
    if abs(g - round(g)) > 0.30:
        # the guide is itself between notes: rounding it would let a few cents of noise pick the neighbour
        return None, None
    ivs = [int(round(abs(x - g))) % 12 for x in cand]
    no_clash = [x for x, iv in zip(cand, ivs) if iv not in CLASH_INTERVALS]
    good = [x for x, iv in zip(cand, ivs) if iv in CONSONANT_INTERVALS]
    if len(good) == 1:
        return good[0], "fits_guide"
    if len(no_clash) == 1:
        return no_clash[0], "avoids_guide_clash"
    if len(good) == 2:
        exact = [x for x, iv in zip(cand, ivs) if iv == 0]
        if len(exact) == 1:
            return exact[0], "matches_guide_octave"
    return None, None


def choose_harmonic_target(raw_midi, scale_pcs, chord_pcs=None, max_auto_cents=62.0, *, guide_midi=None, return_basis=False):
    """(target_midi, confidence, flag_reason_or_None[, basis]); see _choose_harmonic_target_basis. basis is what decided
    ('guide', 'chord', 'key', 'nearest', 'none'): a move larger than FLAG_C is only made on its own when it is 'guide' or 'chord'."""
    t, c, f, basis = _choose_harmonic_target_basis(raw_midi, scale_pcs, chord_pcs, max_auto_cents, guide_midi=guide_midi)
    return (t, c, f, basis) if return_basis else (t, c, f)


def _choose_harmonic_target_basis(raw_midi, scale_pcs, chord_pcs=None, max_auto_cents=62.0, *, guide_midi=None):
    """Chord- and guide-aware harmonic-gravity pitch target selector with Half-Step Scale-Boundary Guard.

    Returns (target_midi, confidence_0_1, human_flag_reason_or_None, basis) where basis says what decided:
    'guide', 'chord', 'key', 'nearest' (no key known) or 'none' (left as sung).
    Weighted by harmonic consonance with the active chord and guide vocal:
      - Guide vocal consonance (rejecting {1, 11} minor-2nd / major-7th clashes)
      - Chord Root / Fifth: 1.00
      - Chord Third:        0.92
      - Chord Seventh:      0.80
      - Pentatonic tones:   0.74
      - Non-chord tension:  0.22
    Widens the ambiguity zone to 0.30..0.70 fractional semitones:
      - If one neighbor is out of key and the other is in key, snaps cleanly to the in-key tone
        (unless it clashes with an active chord tone).
      - If both neighbors are in scale inside 0.30..0.70, resolves only when guide vocal or
        active chord tones clearly favor one neighbor; otherwise returns (raw_midi, 0.0, reason)
        so callers ask the producer instead of blindly guessing upward.
    """
    raw_pc = raw_midi % 12.0
    chord_list = [int(p) % 12 for p in (chord_pcs or ())]
    root_pc = chord_list[0] if len(chord_list) >= 1 else -1
    # Power chord ("5") has [root, fifth] with no 3rd
    if len(chord_list) == 2 and (chord_list[1] - root_pc) % 12 == 7:
        third_pc, fifth_pc, seventh_pc = -1, chord_list[1], -1
    else:
        third_pc = chord_list[1] if len(chord_list) >= 2 else -1
        fifth_pc = chord_list[2] if len(chord_list) >= 3 else -1
        seventh_pc = chord_list[3] if len(chord_list) >= 4 else -1

    ordered_scale = isinstance(scale_pcs, (list, tuple))
    scale_list = [int(p) % 12 for p in (scale_pcs or ())]
    if not scale_list and chord_list:
        # When no key is supplied, keep all 12 pitch classes reachable so diatonic passing tones
        # are not rejected as outside_scale_window, while chord tones still carry full gravity.
        scale_list = list(range(12))
    if not scale_list:
        g_pick, _ = _resolve_half_step_with_guide([math.floor(raw_midi), math.ceil(raw_midi)], guide_midi)
        if g_pick is not None and abs(g_pick - raw_midi) * 100.0 <= max_auto_cents:
            if abs(g_pick - raw_midi) * 100.0 < MIN_OFF_C:
                return raw_midi, 0.0, None, "none"
            return float(g_pick), 0.95, None, "guide"
        r = float(round(raw_midi))
        return r, 1.0, None, "nearest"

    scale_set = set(scale_list)
    chord_set = set(chord_list)
    lo, hi = math.floor(raw_midi), math.ceil(raw_midi)
    frac = raw_midi - lo
    nearest = int(round(raw_midi))
    in_ambig_zone = (lo != hi) and (0.30 <= frac <= 0.70)
    out_of_key_nearest = (lo != hi) and (nearest % 12 not in scale_set) and ((lo % 12 in scale_set) or (hi % 12 in scale_set))

    if in_ambig_zone or out_of_key_nearest:
        lo_in = (lo % 12) in scale_set
        hi_in = (hi % 12) in scale_set
        if lo_in and hi_in and in_ambig_zone:
            # Both neighbors are in-scale inside the 0.30..0.70 boundary: require guide or chord resolution.
            g_pick, _ = _resolve_half_step_with_guide([lo, hi], guide_midi)
            if g_pick is not None:
                dist_c = abs(g_pick - raw_midi) * 100.0
                if dist_c > max_auto_cents:
                    return raw_midi, 0.0, f"large_deviation_guard ({dist_c:.0f}c from {_pc_name(g_pick)})", "guide"
                if dist_c < MIN_OFF_C:
                    return raw_midi, 0.0, None, "none"
                return float(g_pick), 0.95, None, "guide"
            if chord_set:
                lo_chord = (lo % 12) in chord_set
                hi_chord = (hi % 12) in chord_set
                if lo_chord != hi_chord:
                    c_pick = lo if lo_chord else hi
                    dist_c = abs(c_pick - raw_midi) * 100.0
                    if dist_c <= max_auto_cents:
                        if dist_c < MIN_OFF_C:
                            return raw_midi, 0.0, None, "none"
                        return float(c_pick), 0.91, None, "chord"
                    return raw_midi, 0.0, f"chord_clash_guard ({_pc_name(lo if hi_chord else hi)} vs {_pc_name(c_pick)}[chord_tone])", "chord"
            # Without guide/chord, flag only when both in-scale neighbors sit within max_auto_cents
            # (e.g. 0.38..0.62 at default 62c; avoids flagging clear 30c deviations whose neighbor is >62c away).
            if abs(lo - raw_midi) * 100.0 <= max_auto_cents and abs(hi - raw_midi) * 100.0 <= max_auto_cents:
                return raw_midi, 0.0, f"half_step_ambiguity ({_pc_name(lo)} vs {_pc_name(hi)})", "key"
        if lo_in != hi_in:
            in_pick = lo if lo_in else hi
            other_pick = hi if lo_in else lo
            # Only defer to chord check if the out-of-key neighbor is explicitly in the active chord.
            if not (chord_set and (other_pick % 12) in chord_set and (in_pick % 12) not in chord_set):
                dist_c = abs(in_pick - raw_midi) * 100.0
                if dist_c > max_auto_cents:
                    return raw_midi, 0.0, f"large_deviation_guard ({dist_c:.0f}c from {_pc_name(in_pick)})", "key"
                if dist_c < MIN_OFF_C:
                    return raw_midi, 0.0, None, "none"
                return float(in_pick), 0.85, None, "key"

    pent_set = set()
    if ordered_scale and len(scale_list) >= 5:
        s_root = scale_list[0]
        is_minor = ((s_root + 3) % 12) in scale_list and ((s_root + 4) % 12) not in scale_list
        pent_offsets = (0, 3, 5, 7, 10) if is_minor else (0, 2, 4, 7, 9)
        pent_set = {(s_root + o) % 12 for o in pent_offsets}

    cands = []
    for spc in dict.fromkeys(scale_list + chord_list):
        diff = ((spc - raw_pc + 6.0) % 12.0) - 6.0
        dist = abs(diff)
        if dist > 1.35:
            continue
        if spc == root_pc or spc == fifth_pc:
            grav, role = 1.00, "chord_anchor"
        elif spc == third_pc:
            grav, role = 0.92, "chord_third"
        elif spc == seventh_pc:
            grav, role = 0.80, "chord_seventh"
        elif spc in chord_set:
            grav, role = 0.88, "chord_tone"
        elif chord_set and any((spc - c) % 12 == 1 for c in chord_set):
            # Half-step above a chord tone (e.g. avoid-4th over major 3rd): strong dissonance risk
            grav, role = 0.22, "scale_tension"
        elif spc in pent_set:
            grav, role = 0.74, "pentatonic"
        else:
            grav, role = 0.62 if chord_set else 0.35, "scale_extension" if chord_set else "scale_tension"
        eff_cost = dist - 0.50 * (grav - 0.50)
        cands.append((eff_cost, dist, diff, spc, grav, role))

    if not cands:
        return raw_midi, 0.0, "outside_scale_window", "key"

    cands.sort(key=lambda x: x[0])
    _, best_dist, best_diff, best_pc, best_grav, best_role = cands[0]

    if len(cands) >= 2:
        _, sec_dist, _, sec_pc, sec_grav, sec_role = cands[1]
        if abs(((best_pc - sec_pc + 6) % 12) - 6) == 1:
            if abs(best_grav - sec_grav) < 0.25 and abs(best_dist - sec_dist) < 0.28:
                return raw_midi, 0.0, f"half_step_ambiguity ({_pc_name(best_pc)}[{best_role}] vs {_pc_name(sec_pc)}[{sec_role}])", ("chord" if chord_set else "key")
            if chord_set and best_pc not in chord_set and sec_pc in chord_set and (best_dist + sec_dist) <= 1.05:
                return raw_midi, 0.0, f"chord_clash_guard ({_pc_name(best_pc)} vs {_pc_name(sec_pc)}[{sec_role}])", "chord"
            if best_role == "scale_tension" and best_dist > 0.28:
                return raw_midi, 0.0, f"avoid_tension_guard ({_pc_name(best_pc)})", ("chord" if chord_set else "key")

    if best_dist * 100.0 > max_auto_cents:
        return raw_midi, 0.0, f"large_deviation_guard ({best_dist * 100:.0f}c from {_pc_name(best_pc)})", ("chord" if best_pc in chord_set else "key")
    if best_dist * 100.0 < MIN_OFF_C:
        return raw_midi, 0.0, None, "none"
    conf = max(0.20, min(1.0, (best_grav - 0.15) / 0.85))
    return raw_midi + best_diff, conf, None, ("chord" if best_pc in chord_set else "key")


def _unpitched_runs(mono, sr, midi, dt, floor_db):
    """Breaths and sibilants: runs of >= 40 ms with sound but no pitch."""
    hop = max(1, int(round(dt * sr)))
    n = len(midi)
    frames = [mono[k * hop:(k + 1) * hop] for k in range(n)]
    db = np.array([_rms_db(f) for f in frames])
    noisy = (db > floor_db) & ~np.isfinite(midi)
    out, k = [], 0
    while k < n:
        if not noisy[k]:
            k += 1
            continue
        j = k
        while j < n and noisy[j]:
            j += 1
        if (j - k) * dt >= 0.04:
            seg = mono[k * hop:j * hop]
            spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) if len(seg) > 8 else np.zeros(2)
            f = np.fft.rfftfreq(len(seg), 1 / sr) if len(seg) > 8 else np.zeros(2)
            centroid = float((spec * f).sum() / (spec.sum() + 1e-12))
            out.append(dict(t0=round(k * dt, 4), t1=round(j * dt, 4), what="sibilance" if centroid > 3500 else "breath",
                            rms_db=round(_rms_db(seg), 1)))
        k = j
    return out


def _body_std_cents(body):
    b = np.asarray(body, float)
    L = len(b)
    mid = b[int(L * 0.2): max(int(L * 0.2) + 2, int(L * 0.8))]
    ok = mid[np.isfinite(mid)]
    if len(ok) < 4:
        return 0.0
    return round(float(np.std(ok) * 100.0), 1)


_MIXED_VOCAL_BUS_RE = __import__("re").compile(
    r"(?:vocal\s*bus|vox[\s_-]*bus|vocals?[\s_&+-]+harmon(?:y|ies)|vox[\s_-]*[+&][\s_-]*harm|vox[\s_-]+harmon(?:y|ies)[\s_-]*(?:bus|mix|stem|full)|(?:all|full)[\s_-]*vox[\s_-]*harm|lead[\s_&+-]+harmon(?:y|ies)|full[\s_-]*vocals?[\s_-]*harmon(?:y|ies))",
    __import__("re").I,
)


def mixed_vocal_bus_warning(name_or_path):
    """Return a plain warning if a track/clip name indicates a mixed vocal + harmony bus."""
    text = Path(str(name_or_path or "")).stem if name_or_path else ""
    if text and _MIXED_VOCAL_BUS_RE.search(text):
        return (
            "Mixed vocal + harmony bus detected: monophonic pitch-shifting this clip will also shift "
            "baked backing harmonies. Tune the isolated lead vocal track instead."
        )
    return None


def flag_harmony_clashes(notes, harmony_wavs, *, min_rms_db=-55.0):
    """Flag pitched notes that clash by a minor 2nd / minor 9th against active backing harmony stems.

    An in-scale lead note (e.g. F#3 in Gb major) can still clash a half-step against a backing
    harmony singing F4; marking it as a human decision ('ask') surfaces it for review.
    """
    if not notes or not harmony_wavs:
        return 0
    harm_tracks = []
    for hp in harmony_wavs:
        try:
            hy, hsr = _load(hp)
            hmono = hy.mean(1)
            hmidi, hdt = _track(hmono, hsr)
            harm_tracks.append((Path(str(hp)).stem, hmono, hsr, hmidi, hdt))
        except Exception:
            continue
    if not harm_tracks:
        return 0
    flagged = 0
    for row in notes:
        if row.get("is_breath_or_sibilance") or row.get("action") == "alone":
            continue
        centre = row.get("centre")
        if centre is None or not np.isfinite(centre):
            continue
        t0, t1 = float(row["t0"]), float(row["t1"])
        if t1 - t0 < ORNAMENT_S:
            continue
        lead_r = int(round(centre))
        lead_pc = lead_r % 12
        for hname, hmono, hsr, hmidi, hdt in harm_tracks:
            a, b = int(t0 * hsr), int(t1 * hsr)
            if b <= a or a >= len(hmono):
                continue
            seg = hmono[a:min(b, len(hmono))]
            if _rms_db(seg) < min_rms_db:
                continue
            k0, k1 = int(t0 / hdt), int(t1 / hdt)
            hseg = hmidi[k0:min(k1, len(hmidi))]
            hok = hseg[np.isfinite(hseg)]
            if len(hok) < 4:
                continue
            h_med = float(np.median(hok))
            harm_r = int(round(h_med))
            harm_pc = harm_r % 12
            semi_diff = ((harm_pc - lead_pc + 6) % 12) - 6
            if abs(semi_diff) == 1:
                tgt_midi = lead_r + semi_diff
                row["action"] = "ask"
                row["decision"] = True
                row["suggested_cents"] = 0.0
                row["raw_cents"] = 0.0
                row["suggest"] = _name(tgt_midi)
                row["human_review_reason"] = f"harmony_clash ({_name(lead_r)} vs {hname} {_name(harm_r)})"
                flagged += 1
                break
    return flagged


def analyze_clip_notes(wav_path, *, key=None, chords=None, mode="natural", harmony_wavs=None, guide_wav=None):
    """Read a sung clip -> the Tune & Align data (see the module docstring). Nothing is written.
    key: 'A minor' etc. (a target that leaves the key is asked, not moved); chords: [{t0, t1, name}] in seconds
    (from the Chord Track) for the chord check; guide_wav: optional lead vocal path for half-step disambiguation."""
    if mode not in TUNE_FRACTION:
        raise ValueError(f"mode must be one of {', '.join(TUNE_FRACTION)}")
    frac = TUNE_FRACTION[mode]
    scale_list = list(CT.scale_pcs(key)) if key else None
    scale = set(scale_list) if scale_list else None
    y, sr = _load(wav_path)
    mono = y.mean(1)
    midi, dt = _track(mono, sr)
    guide_midi, guide_dt = (None, dt)
    if guide_wav is not None:
        gy, gsr = _load(guide_wav)
        guide_midi, guide_dt = _track(gy.mean(1), gsr)
    hop = dt * sr
    notes = []
    for k, nt in enumerate(_segment(midi)):
        k0, k1 = nt["k0"], nt["k1"]
        body = midi[k0:k1]
        centre = float(nt["centre"])
        if not np.isfinite(centre):
            continue
        t0, t1 = float(nt["t0"]), float(nt["t1"])
        g_note = None
        if guide_midi is not None:
            gk0, gk1 = max(0, int(t0 / guide_dt)), min(len(guide_midi), max(1, int(math.ceil(t1 / guide_dt))))
            g_note = _resolve_guide_pitch(guide_midi[gk0:gk1])
        r = int(round(centre))
        cents = (centre - r) * 100
        depth, rate = vibrato(body, dt)
        scoop, drift = _scoop_and_drift(body, centre, dt)
        body_std = _body_std_cents(body)
        L = int((t1 - t0) * sr)
        a0 = int(t0 * sr)
        mid = mono[a0 + int(L * 0.2): a0 + int(L * 0.8)]
        label, pcs = _chord_at(chords, (t0 + t1) / 2)
        row = dict(id=f"n{k + 1}", t0=round(t0, 4), t1=round(t1, 4), centre=round(centre, 4), note=_name(centre),
                   cents_off=round(cents, 1), abs_cents=round(abs(cents), 1), suggested_cents=0.0, action="ok",
                   decision=False, kind="melody", chord_at_note=label, suggest=None, is_breath_or_sibilance=False,
                   vibrato_depth_cents=depth, vibrato_rate_hz=rate, scoop_cents=scoop, drift_cents_per_s=drift,
                   body_std_cents=body_std,
                   rms_db=round(_rms_db(mid), 1), level_even_db=0.0, sure=round(float(nt.get("sure", 1.0)), 2))
        other = r + (1 if centre > r else -1)
        if t1 - t0 < ORNAMENT_S:
            row["action"] = "alone"
        elif body_std >= SLIDE_STD_C:
            row["action"] = "alone"
            row["kind"] = "slide"
        elif abs(cents) > FLAG_C:
            if pcs or scale_list or g_note is not None:
                t_m, h_conf, h_flag, h_basis = choose_harmonic_target(
                    centre, scale_list, pcs, max_auto_cents=62.0, guide_midi=g_note, return_basis=True
                )
                # A move this big is only made on its own when the chord (Chord Track) or the guide vocal decided it;
                # when only the key decided, the producer is asked (chord check before tuning).
                harmonic_backing = h_basis in ("guide", "chord")
                if harmonic_backing and not h_flag and h_conf >= 0.80 and abs(t_m - centre) * 100.0 <= 62.0:
                    delta_c = (t_m - centre) * 100.0
                    row["action"] = "fix"
                    # never more than the 25 c budget the payload states and the page applies; a bigger move is the
                    # person's call ("Allow bigger moves")
                    row["suggested_cents"] = round(float(np.clip(delta_c * frac, -MAX_SHIFT_C, MAX_SHIFT_C)), 1)
                    row["raw_cents"] = round(float(delta_c * frac), 1)      # before the cap: the page rescales this
                    row["harmonic_target"] = _name(t_m)
                    row["harmonic_confidence"] = round(float(h_conf), 2)
                else:
                    row["action"] = "ask" if (h_flag and str(h_flag).startswith("half_step_ambiguity")) else "flag"
                    row["decision"] = True
                    row["suggest"] = _name(t_m if h_conf > 0 else other)
                    if h_flag:
                        row["human_review_reason"] = h_flag
            else:
                row["action"], row["decision"] = "flag", True
                row["suggest"] = _name(other)
        elif abs(cents) >= MIN_OFF_C:
            if pcs or scale_list or g_note is not None:
                t_m, h_conf, h_flag, h_basis = choose_harmonic_target(
                    centre, scale_list, pcs, max_auto_cents=62.0, guide_midi=g_note, return_basis=True
                )
                # Pulling toward a note further than FLAG_C away (not the nearest one) is a different-note decision:
                # only the chord or the guide may make it on their own.
                far_target = abs(t_m - centre) * 100.0 > FLAG_C
                if (not far_target or h_basis in ("guide", "chord")) and not h_flag and h_conf >= 0.65 \
                        and abs(t_m - centre) * 100.0 <= 62.0:
                    delta_c = (t_m - centre) * 100.0
                    row["action"] = "fix"
                    row["suggested_cents"] = round(float(np.clip(delta_c * frac, -MAX_SHIFT_C, MAX_SHIFT_C)), 1)
                    row["raw_cents"] = round(float(delta_c * frac), 1)      # before the cap: the page rescales this
                    row["harmonic_target"] = _name(t_m)
                    row["harmonic_confidence"] = round(float(h_conf), 2)
                else:
                    clash = (pcs and r % 12 not in pcs and other % 12 in pcs) or \
                            (not pcs and scale and r % 12 not in scale and other % 12 in scale)
                    if clash or h_flag:
                        row["action"], row["decision"] = "ask", True
                        row["suggest"] = _name(t_m if h_conf > 0 else other)
                        row["harmonic_target"] = _name(t_m)
                        if h_flag:
                            row["human_review_reason"] = h_flag
                    else:
                        row["action"] = "fix"
                        row["suggested_cents"] = round(float(np.clip(-cents * frac, -MAX_SHIFT_C, MAX_SHIFT_C)), 1)
                        row["raw_cents"] = round(float(-cents * frac), 1)      # before the cap: the page rescales this
            else:
                row["action"] = "fix"
                row["suggested_cents"] = round(float(np.clip(-cents * frac, -MAX_SHIFT_C, MAX_SHIFT_C)), 1)
                row["raw_cents"] = round(float(-cents * frac), 1)      # before the cap: the page rescales this
        notes.append(row)
    # level: even out only the clear outliers, halfway, a few notes at most
    sung = [n for n in notes if n["action"] != "alone"]
    level_share = 0.0
    if len(sung) >= 3:
        ref = float(np.median([n["rms_db"] for n in sung]))
        out = sorted((n for n in sung if abs(n["rms_db"] - ref) > LEVEL_OUTLIER_DB), key=lambda n: -abs(n["rms_db"] - ref))
        cap = int(math.floor(LEVEL_SHARE_MAX * len(notes) + 1e-9))
        for n in out[:cap]:
            n["level_even_db"] = round(float(np.clip((ref - n["rms_db"]) / 2, -LEVEL_MAX_DB, LEVEL_MAX_DB)), 1)
        level_share = min(len(out), cap) / max(1, len(notes))
    for b in _unpitched_runs(mono, sr, midi, dt, floor_db=max(n["rms_db"] for n in notes) - 40 if notes else -60):
        notes.append(dict(id=f"u{len(notes) + 1}", t0=b["t0"], t1=b["t1"], centre=None, note="", cents_off=None,
                          abs_cents=None, suggested_cents=0.0, action="alone", decision=False, kind="",
                          chord_at_note=None, suggest=None, is_breath_or_sibilance=True, unpitched=b["what"],
                          vibrato_depth_cents=0.0, vibrato_rate_hz=0.0, scoop_cents=0.0, drift_cents_per_s=0.0,
                          rms_db=b["rms_db"], level_even_db=0.0, sure=1.0))
    if harmony_wavs:
        flag_harmony_clashes(notes, harmony_wavs)
    notes.sort(key=lambda n: n["t0"])
    step = max(1, int(round(0.02 / dt)))
    counts = {}
    for n in notes:
        counts[n["action"]] = counts.get(n["action"], 0) + 1
    moved = counts.get("fix", 0)
    pitched = sum(1 for n in notes if not n["is_breath_or_sibilance"])
    bus_warn = mixed_vocal_bus_warning(wav_path)
    out_doc = {
        "version": 1, "file": str(wav_path), "sr": sr, "duration": round(len(mono) / sr, 4), "key": key, "mode": mode,
        "pitch_curve": [None if not np.isfinite(v) else round(float(v), 2) for v in midi[::step]],
        "pitch_step": round(step * dt, 5), "notes": notes, "counts": counts,
        "decisions_count": sum(1 for n in notes if n["decision"]),
        "fine_count": sum(1 for n in notes if n["action"] in ("ok", "alone")),
        "humanity_budget": {"tune_fraction": frac, "min_off_cents": MIN_OFF_C, "max_shift_cents": MAX_SHIFT_C,
                            "flag_cents": FLAG_C, "level_outlier_db": LEVEL_OUTLIER_DB, "level_max_db": LEVEL_MAX_DB,
                            "level_share_max": LEVEL_SHARE_MAX, "level_share_used": round(level_share, 3),
                            "notes_moved": moved, "notes_moved_share": round(moved / max(1, pitched), 3),
                            "vibrato_keep_min": VIBRATO_KEEP_MIN},
    }
    if bus_warn:
        out_doc["polyphonic_bus_warning"] = bus_warn
    return out_doc


# ------------------------------------------------------------------ applying
def nudge_plan(t0, t1, ms, guard=0.0):
    """The short time map for one nudged note, in seconds: (a, d) where the lead-in [a, t0] (never reaching back past
    `guard`: the end of the note before, or the clip's start) and the body [t0, t1] are re-timed so t0 lands at
    t0 + ms and both ends stay put. ValueError (a plain sentence) when that map would not be monotonic: no room in
    front of the note for the move, or a body left under 30 ms."""
    d = ms / 1000.0
    g = max(0.0, float(guard or 0.0))
    lead = t0 - g
    pad = min(max(TIME_PAD_S, 2 * abs(d)), lead)
    if pad < MIN_LEAD_S or pad + d < MIN_LEAD_S - 1e-9:
        raise ValueError(f"edit at {t0:.3f} s: there is no room before this note to move its start {ms:.0f} ms; move it less, or not at all")
    if t1 - t0 - d < MIN_NOTE_S - 1e-9:
        raise ValueError(f"edit at {t0:.3f} s: that nudge would leave the note shorter than {int(MIN_NOTE_S * 1000)} ms")
    return t0 - pad, d


def validate_edits(edits, duration=None):
    """Edited note boundaries must be sound before anything is rendered: each note at least 30 ms long and inside
    the clip (when its length is known), the list sorted by start and not overlapping, a nudge within +-80 ms and
    still leaving the note 30 ms. ValueError with a plain sentence otherwise."""
    prev_end = None
    prev_t0 = None
    for e in edits or ():
        try:
            t0, t1 = _real(e["t0"], "a start"), _real(e["t1"], "an end")
        except (KeyError, TypeError, ValueError):
            raise ValueError("every edit needs a start and an end in seconds") from None
        if t1 <= t0:
            raise ValueError(f"edit at {t0:.3f} s: it ends before it starts")
        if t1 - t0 < MIN_NOTE_S - 1e-9:
            raise ValueError(f"edit at {t0:.3f} s is shorter than {int(MIN_NOTE_S * 1000)} ms: join it to its neighbour")
        if t0 < -1e-9 or (duration is not None and t1 > duration + 0.01):
            raise ValueError(f"edit at {t0:.3f} s reaches outside the clip")
        if prev_t0 is not None and t0 < prev_t0 - 1e-9:
            raise ValueError(f"edit at {t0:.3f} s is out of order: list the notes from first to last")
        if prev_end is not None and t0 < prev_end - 0.001:
            raise ValueError(f"edit at {t0:.3f} s overlaps the note before it")
        ms = _real(e.get("nudge_ms", 0.0) or 0.0, f"the nudge at {t0:.3f} s")
        if abs(ms) > MAX_NUDGE_MS + 1e-9:
            raise ValueError(f"edit at {t0:.3f} s moves the start {ms:.0f} ms; the most is {MAX_NUDGE_MS:.0f} ms")
        if ms:
            if t0 + ms / 1000.0 < -1e-9:
                raise ValueError(f"edit at {t0:.3f} s: that nudge would start the note before the clip does")
            nudge_plan(t0, t1, ms, max(prev_end or 0.0, _guard(e)))
        prev_t0, prev_end = t0, t1
    return True


def merge_touching(edits):
    """Neighbouring edits that touch (a split note) and ask for the same thing become one, so a split never makes
    the pitch glide out and back in at the cut. Returns new dicts: t0, t1, shift_cents, gain_db, nudge_ms."""
    out = []
    for e in edits or ():
        t0, t1, shift, gain = _edit_values(e)
        ms = _real(e.get("nudge_ms", 0.0) or 0.0, "a nudge")
        if abs(ms) < MIN_NUDGE_MS:
            ms = 0.0
        cur = dict(t0=t0, t1=t1, shift_cents=shift, gain_db=gain, nudge_ms=ms,
                   guard=max(out[-1]["t1"] if out else 0.0, _guard(e)))
        if out:
            p = out[-1]
            if abs(p["t1"] - t0) < 0.001 and p["shift_cents"] == shift and p["gain_db"] == gain and p["nudge_ms"] == 0.0 and ms == 0.0:
                p["t1"] = t1
                continue
        out.append(cur)
    return out


def _guard(e):
    """Where a nudged note's lead-in must stop (the end of the note before), 0 when not given or not a real number."""
    try:
        return max(0.0, _real(e.get("guard_t", 0.0) or 0.0, "guard_t"))
    except ValueError:
        return 0.0


def _edit_values(e):
    if not isinstance(e, dict):
        raise ValueError("every edit must be an object with a start and an end in seconds")
    if "t0" not in e or "t1" not in e:
        raise ValueError("every edit needs a start and an end in seconds")
    shift = _real(e.get("shift_cents", e.get("suggested_cents", 0.0)) or 0.0, "a pitch move (cents)")
    gain = _real(e.get("gain_db", e.get("level_even_db", 0.0)) or 0.0, "a level change (dB)")
    return _real(e["t0"], "a start"), _real(e["t1"], "an end"), shift, gain


def _envelope(n, sr, i0, i1, ramp_s):
    """0..1 over [i0, i1): raised-cosine ramps in and out (each at most a quarter of the span), 1 between."""
    w = np.zeros(n)
    i0, i1 = max(0, i0), min(n, i1)
    if i1 <= i0:
        return w
    r = max(1, min(int(ramp_s * sr), (i1 - i0) // 4))
    w[i0:i1] = 1.0
    up = 0.5 - 0.5 * np.cos(np.pi * np.arange(r) / r)
    w[i0:i0 + r] = up
    w[i1 - r:i1] = up[::-1]
    return w


def _rubberband_ok():
    return shutil.which("rubberband") is not None


def _shift_rubberband(y, sr, curve_c):
    """Pitch-shift `y` through Rubber Band R3 with formants kept and --pitch-hq, following a pitch map (cents per sample)."""
    import soundfile as sf
    peak = float(np.abs(y).max()) if len(y) else 1.0
    scale = (0.9 / peak) if peak > 1e-6 else 1.0
    with tempfile.TemporaryDirectory(prefix="hypnomix-tunealign-") as td:
        fi, fo, pm = Path(td) / "in.wav", Path(td) / "out.wav", Path(td) / "pm.txt"
        sf.write(str(fi), (y * scale).astype(np.float32), sr, subtype="FLOAT")
        step = max(1, int(0.0025 * sr))
        idx = list(range(0, len(curve_c), step))
        with open(pm, "w", encoding="utf-8") as f:
            for i in idx:
                f.write(f"{i} {curve_c[i] / 100.0:.5f}\n")
        cmd = ["-3", "-F", "--pitch-hq", "-q"]
        if y.ndim == 2 and y.shape[1] == 2:
            cmd.append("--centre-focus")
        cmd += ["--pitchmap", str(pm), str(fi), str(fo)]
        r = _rubberband(cmd)
        if r.returncode != 0:
            raise RuntimeError(r.stderr[-300:])
        out, _ = sf.read(str(fo), dtype="float64", always_2d=True)
    out = out / scale
    if len(out) < len(y):
        out = np.vstack([out, np.zeros((len(y) - len(out), out.shape[1]))])
    return out[:len(y)]


def _shift_vocoder(seg, sr, cents):
    import librosa
    return np.stack([librosa.effects.pitch_shift(seg[:, c].astype(np.float32), sr=sr, n_steps=cents / 100.0)
                     for c in range(seg.shape[1])], 1).astype(np.float64)


def _fade_end(o, f):
    if f > 1 and len(o) > f:
        o = o.copy()
        o[-f:] *= np.linspace(1, 0, f)[:, None]
    return o


def _shift_crossfaded(seg, sr, k, d):
    """No stretching, so the pitch is untouched: the note (seg[k:]) is moved d samples (later when d > 0), the lead-in
    is cut short or topped up with its own last bit, and every join is a crossfade (5 ms at the start, 20 ms where the
    shifted note gives way to the original again at the end)."""
    n = len(seg)
    f_in, f_out = min(int(0.005 * sr), max(2, k // 2)), min(int(0.02 * sr), max(2, (n - k - abs(d)) // 3))
    tail = seg[max(0, k - int(0.02 * sr)):k]                       # the quiet lead-in's last bit: it fills any gap
    lead = seg.copy()
    if len(tail):
        reps = int(np.ceil((n - k) / len(tail))) + 1             # back and forth: the join of two copies is continuous
        lead[k:] = np.concatenate([tail[::-1] if i % 2 == 0 else tail for i in range(reps)])[:n - k]
    else:
        lead[k:] = 0.0
    note = np.zeros_like(seg)                                       # the note, moved d samples
    if d >= 0:
        note[k + d:] = seg[k:n - d]
    else:
        src = np.vstack([seg[k:], np.zeros((-d, seg.shape[1]))])
        note[k + d:] = src[:n - (k + d)]
    s0 = max(0, k + d)
    wi = np.zeros(n)
    wi[s0:] = 1.0
    r = min(f_in, n - s0)
    if r > 1:
        wi[s0:s0 + r] = np.linspace(0, 1, r)
    moved = lead * (1 - wi[:, None]) + note * wi[:, None]
    wo = np.ones(n)                                                 # (a note moved earlier has no audio of its own for its last |d| samples: the original is back before then)
    e = n + min(d, 0)
    f_out = min(f_out, e - s0)
    if f_out > 1:
        wo[e - f_out:e] = np.linspace(1, 0, f_out)
        wo[e:] = 0.0
    return moved * wo[:, None] + seg * (1 - wo[:, None])


def _shift_rubberband_const(y, sr, cents):
    """Offline two-pass Rubber Band R3 (-3 -F -p <st>) for a constant pitch shift: ~2x cleaner HF/vowel clarity
    than realtime --pitchmap mode."""
    import soundfile as sf
    peak = float(np.abs(y).max()) if len(y) else 1.0
    scale = (0.9 / peak) if peak > 1e-6 else 1.0
    with tempfile.TemporaryDirectory(prefix="hypnomix-tunealign-") as td:
        fi, fo = Path(td) / "in.wav", Path(td) / "out.wav"
        sf.write(str(fi), (y * scale).astype(np.float32), sr, subtype="FLOAT")
        cmd = ["-3", "-F", "-q", "-p", f"{cents / 100.0:.5f}"]
        if y.ndim == 2 and y.shape[1] == 2:
            cmd.append("--centre-focus")
        cmd += [str(fi), str(fo)]
        r = _rubberband(cmd)
        if r.returncode != 0:
            raise RuntimeError(r.stderr[-300:])
        out, _ = sf.read(str(fo), dtype="float64", always_2d=True)
    out = out / scale
    if len(out) < len(y):
        out = np.vstack([out, np.zeros((len(y) - len(out), out.shape[1]))])
    return out[:len(y)]


def _warp_segment(y, sr, a, b, onset, d, shift_cents=0.0):
    """Samples [a, b) of y with the point `onset` moved d samples later (earlier when d < 0) and both ends fixed.
    Protects the consonant + attack window around `onset` (copied at 1.0x speed, not stretched) so consonants stay
    crisp; stretches only the lead-in and sustained vowel body via Rubber Band R3 (or crossfaded fallback).
    When `shift_cents` is non-zero, applies pitch shift in the SAME single offline Rubber Band pass to avoid
    double phase-vocoder processing."""
    seg = y[a:b]
    n = len(seg)
    k = onset - a
    # Protect [k - pre, k + post] as a rigid 1:1 block when there is room for the nudge, so consonant
    # attacks stay crisp without forcing extreme stretch ratios on very short notes.
    pre_atk = min(int(0.025 * sr), max(0, (k - abs(d)) // 3), max(0, k - int(0.015 * sr)), max(0, k + d - int(0.015 * sr)))
    post_atk = min(int(0.040 * sr), max(0, (n - k - abs(d)) // 3), max(0, (n - (k + d)) // 3))
    k0 = k - pre_atk
    k1 = k + post_atk
    # Avoid "0 0" first line (Rubber Band ignores timemaps that start with 0 0)
    margin = max(64, min(int(0.008 * sr), max(1, k0 // 2), max(1, (n - k1) // 2)))
    ref = []
    if margin < k0 and margin < k0 + d:
        ref.append((margin, margin))
    if k0 > 0 and k0 + d > 0:
        ref.append((k0, k0 + d))
    if k1 > k0 and k1 + d < n - margin:
        ref.append((k1, k1 + d))
    elif k > 0 and k + d > 0 and not ref:
        ref.append((k, k + d))
    if n - margin > (ref[-1][0] if ref else 0) and n - margin > (ref[-1][1] if ref else 0):
        ref.append((n - margin, n - margin))
    if _rubberband_ok() and n > 2048 and len(ref) >= 2 and k + d > 0:
        try:
            import soundfile as sf
            peak = float(np.abs(seg).max()) if len(seg) else 1.0
            scale = (0.9 / peak) if peak > 1e-6 else 1.0
            with tempfile.TemporaryDirectory(prefix="hypnomix-tunealign-") as td:
                fi, fo, tm = Path(td) / "in.wav", Path(td) / "out.wav", Path(td) / "tm.txt"
                sf.write(str(fi), (seg * scale).astype(np.float32), sr, subtype="FLOAT")
                with open(tm, "w", encoding="utf-8") as f:
                    for x, yv in ref:
                        f.write(f"{int(x)} {int(yv)}\n")
                cmd = ["-3", "-F", "-q", "-M", str(tm), "-D", f"{n / sr:.6f}"]
                if abs(shift_cents) >= 1.0:
                    cmd += ["-p", f"{shift_cents / 100.0:.5f}"]
                if seg.ndim == 2 and seg.shape[1] == 2:
                    cmd.append("--centre-focus")
                cmd += [str(fi), str(fo)]
                r = _rubberband(cmd)
                if r.returncode == 0:
                    o, _ = sf.read(str(fo), dtype="float64", always_2d=True)
                    o = o / scale
                    if len(o) < n:
                        o = np.vstack([_fade_end(o, int(0.005 * sr)), np.zeros((n - len(o), o.shape[1]))])
                    return o[:n], abs(shift_cents) >= 1.0
        except Exception:
            pass
    return _shift_crossfaded(seg, sr, k, d), False


def _apply_timing(y, sr, nudges):
    """nudges: [(t0, t1, ms, guard[, shift_cents])] -> (y with each note's start moved by its nudge,
    the nudges that were applied, the sample positions of every join). When shift_cents is provided and
    Rubber Band is available, pitch + timing are rendered in a SINGLE offline pass (no double processing)."""
    from hypnomix.studio import tune as _tune
    out = y.copy()
    n = len(y)
    done, edges = [], []
    pad_n = int(0.016 * sr)
    for item in nudges:
        if len(item) >= 5:
            t0, t1, ms, guard, sh_c = item[:5]
        else:
            t0, t1, ms, guard = item[:4]
            sh_c = 0.0
        try:
            a_s, d_s = nudge_plan(t0, t1, ms, guard)
        except ValueError:
            continue
        d = int(round(d_s * sr))
        a = max(0, int(round(a_s * sr)))
        b = min(n, int(t1 * sr))
        on = int(round(t0 * sr))
        if not d or b - a < 64 or on - a < 16 or on - a + d < 8 or b - on - d < 16:
            continue
        # Pad the Rubber Band segment on both sides so we can waveform-align both crossfade joins
        pa = max(0, a - pad_n)
        pb = min(n, b + pad_n)
        w_full, pitch_applied = _warp_segment(out, sr, pa, pb, on, d, shift_cents=sh_c)
        off_a = a - pa
        seg_len = b - a
        f = min(int(0.018 * sr), seg_len // 4)
        # Find waveform-locked lag at entry and exit (only when Rubber Band is active, and capped so
        # phase-lock resampling never shifts a short note's pitch by more than ~5 cents).
        lag_in = lag_out = 0
        if _rubberband_ok():
            ref_m = out.mean(axis=1)
            w_m = w_full.mean(axis=1)
            lvl = float(np.sqrt(np.mean(ref_m[a:b] ** 2) + 1e-20))
            lag_in, r_in, s_in = _tune._join_lag(ref_m[pa:pb], w_m, off_a, min(len(w_m), off_a + max(f, 32)),
                                                 sr, 0, lvl, 0.010)
            lag_out, r_out, s_out = _tune._join_lag(ref_m[pa:pb], w_m, max(0, off_a + seg_len - max(f, 32)),
                                                    min(len(w_m), off_a + seg_len), sr, 0, lvl, 0.010)
            if not s_in or r_in < 0.55:
                lag_in = 0
            if not s_out or r_out < 0.55:
                lag_out = 0
            max_diff = int(0.003 * seg_len)
            if abs(lag_out - lag_in) > max_diff:
                lag_out = lag_in
        # Spread any small phase difference linearly across the segment with cubic interpolation (zero HF rolloff)
        if lag_in != 0 or lag_out != 0:
            from scipy.ndimage import map_coordinates
            idx = np.linspace(off_a + lag_in, off_a + seg_len - 1 + lag_out, seg_len)
            idx = np.clip(idx, 0, len(w_full) - 1)
            w = np.stack([map_coordinates(w_full[:, ch], [idx], order=3, mode="nearest")
                          for ch in range(w_full.shape[1])], axis=1)
        else:
            w = w_full[off_a:off_a + seg_len]
        env = np.ones(seg_len)
        if f > 1:
            up = 0.5 - 0.5 * np.cos(np.pi * (np.arange(f) + 0.5) / f)
            env[:f] = up
            env[-f:] = up[::-1]
        out[a:b] = out[a:b] * (1 - env[:, None]) + w * env[:, None]
        done.append((t0, t1, ms, pitch_applied))
        edges += [(a + f, abs(d)), (b - f, abs(d))]       # (position, how far the audio there was moved in time)
    return out, done, edges


def _clicks(orig, out, sr, edges):
    """Edges where the rendered audio jumps more than the original did there (max sample-to-sample step). An edge is
    a sample position, or (position, moved): audio re-timed by `moved` samples (a nudged note's join), whose sound
    there came from up to `moved` samples away in the original, so the original is read over that wider window
    (a note's decaying tail slid 40 ms over a silent gap is not a click)."""
    bad = 0
    w = int(0.01 * sr)
    for e in edges:
        i, moved = (e if isinstance(e, tuple) else (e, 0))
        a, b = max(1, i - w - moved), min(len(out), i + w + moved)
        if b - a < 2:
            continue
        a2, b2 = max(1, i - w), min(len(out), i + w)
        if b2 - a2 < 2:
            continue
        jump_out = np.abs(np.diff(out[a2 - 1:b2], axis=0)).max()
        jump_in = np.abs(np.diff(orig[a - 1:b], axis=0)).max()
        if jump_out > 1.5 * jump_in + 0.01:
            bad += 1
    return bad


def unique_out_path(out_path):
    """out_path, or the first free "(tuned 2)", "(tuned 3)" ... sibling when it already exists: never overwrites."""
    import re
    p = Path(out_path)
    if not p.exists():
        return p
    stem = p.stem
    for k in range(2, 1000):
        if re.search(r"\(tuned(?: \d+)?\)$", stem):
            cand = p.with_name(re.sub(r"\(tuned(?: \d+)?\)$", f"(tuned {k})", stem) + p.suffix)
        else:
            cand = p.with_name(f"{stem} {k}{p.suffix}")
        if not cand.exists():
            return cand
    raise ValueError("too many copies with this name: rename or remove some")


def apply_note_edits(wav_path, out_path, edits, *, keep_formants=True, preserve_vibrato=True, engine="auto",
                     verify=True, span=None, allow_bigger=False):
    """Render approved edits [{t0, t1, shift_cents|suggested_cents, gain_db|level_even_db}] into out_path.

    The original file is never written (out_path must be a different file). Edits over the humanity budget are
    refused (ValueError): 25 cents of pitch unless allow_bigger (the person turned on "Allow bigger moves": 100 cents),
    4 dB of level, +-80 ms of start time ("nudge_ms"; a short stretch of just that note's lead-in and body). The
    edited note boundaries are validated first (validate_edits). span=(a, b) seconds: render only that part of the file (edits outside it are skipped
    before any pitch shifting, so a one-note listen costs about one note); the cut edges get a 3 ms fade. Returns a report: engine, edits applied, clicks found, vibrato kept, measured shifts, ok."""
    src, dst = Path(wav_path).resolve(), Path(out_path).resolve()
    if src == dst:
        raise ValueError("Tune & Align never writes over the original: choose another output file")
    cap = BIG_SHIFT_C if allow_bigger else MAX_SHIFT_C
    vals = []
    edits = list(edits or ())
    for e in edits:
        t0, t1, shift, gain = _edit_values(e)
        # the cap comes only from allow_bigger: a field in the request (such as harmonic_confidence) never raises it
        if abs(shift) > cap + 1e-9:
            raise ValueError(f"edit at {t0:.3f} s moves {shift:.1f} cents; the most a note is moved is {cap:.0f}")
        if abs(gain) > LEVEL_MAX_DB + 1e-9:
            raise ValueError(f"edit at {t0:.3f} s changes the level {gain:.1f} dB; the most is {LEVEL_MAX_DB:.0f} dB")
    y, sr = _load(src)
    validate_edits(edits, len(y) / sr)
    for e in merge_touching(edits):
        if e["shift_cents"] or e["gain_db"] or e["nudge_ms"]:
            vals.append((e["t0"], e["t1"], e["shift_cents"], e["gain_db"], e["nudge_ms"], e["guard"]))
    cut_l = cut_r = False
    if span is not None:
        s0, s1 = _real(span[0], "the start of the part to render"), _real(span[1], "the end of the part to render")
        a, b = max(0, int(max(0.0, s0) * sr)), min(len(y), int(min(s1, len(y) / sr + 1.0) * sr))
        if b - a < 1:
            raise ValueError("the part to render is empty")
        cut_l, cut_r = a > 0, b < len(y)
        y = y[a:b]
        dur = (b - a) / sr
        vals = [(t0 - a / sr, t1 - a / sr, sh, g, ms, max(0.0, gd - a / sr)) for t0, t1, sh, g, ms, gd in vals
                if t1 - a / sr > 0 and t0 - a / sr < dur]
    y_orig = y
    use_rb = engine == "rubberband" or (engine == "auto" and keep_formants and _rubberband_ok())
    if engine not in ("auto", "rubberband", "vocoder"):
        raise ValueError("engine must be auto, rubberband or vocoder")
    timing, timing_edges, dropped = [], [], 0
    if any(v[4] for v in vals):
        # When Rubber Band is active, pass each nudged note's pitch shift into the SAME offline pass
        # so notes with both pitch + timing edits are never double-processed through Rubber Band.
        combine_pitch = use_rb and _rubberband_ok()
        y, timing, timing_edges = _apply_timing(
            y, sr, [(v[0], v[1], v[4], v[5], v[2] if combine_pitch else 0.0) for v in vals if v[4]]
        )
        applied = {d_item[:2] for d_item in timing}
        pitch_applied_set = {d_item[:2] for d_item in timing if len(d_item) >= 4 and d_item[3]}
        dropped = sum(1 for v in vals if v[4] and (v[0], v[1]) not in applied)
        # a note that was nudged now starts where it was moved to; one whose nudge could not be rendered stays put
        vals = [(t0 + (ms / 1000.0 if (t0, t1) in applied else 0.0), t1,
                 (0.0 if (combine_pitch and (t0, t1) in pitch_applied_set) else sh), g, 0.0, gd)
                for t0, t1, sh, g, ms, gd in vals]
    n = len(y)
    out = y.copy()
    pitch_edits = [v[:4] for v in vals if v[2]]
    edges = list(timing_edges)
    if pitch_edits:
        if use_rb:
            from hypnomix.studio import tune as T
            curve = np.zeros(n)
            for t0, t1, shift, _ in pitch_edits:
                curve += shift * _envelope(n, sr, int(t0 * sr), int(t1 * sr), RAMP_S)
            curve = np.clip(curve, -cap, cap)             # envelopes never add past the budget, even where two meet
            # Render each contiguous edited span independently with context padding and phase-locked join_in()
            nz = np.abs(curve) > 1e-4
            if nz.any():
                ed = np.flatnonzero(np.diff(np.concatenate(([0], nz.astype(np.int8), [0]))))
                spans = [[int(a), int(b)] for a, b in zip(ed[::2], ed[1::2])]
                merged = [spans[0]]
                merge_gap = int(T.MERGE_S * sr)
                for sa, sb in spans[1:]:
                    if sa - merged[-1][1] < merge_gap:
                        merged[-1][1] = sb
                    else:
                        merged.append([sa, sb])
                out_f32 = out.astype(np.float32)
                for sa, sb in merged:
                    i0 = max(0, sa - int(0.45 * sr))
                    i1 = min(n, sb + int(0.30 * sr))
                    sub_c = curve[i0:i1].copy()
                    # Check if this span is a single isolated constant-shift note (<= 50c):
                    # offline two-pass R3 (-3 -F -p) has ~2x lower HF grain than realtime --pitchmap.
                    span_pe = [pe for pe in pitch_edits if int(pe[1] * sr) > sa and int(pe[0] * sr) < sb]
                    use_const = len(span_pe) == 1 and abs(span_pe[0][2]) <= 50.0 and (sb - sa) >= int(0.08 * sr)
                    seg_in = y[i0:i1]
                    pre = min(int(0.20 * sr), len(seg_in) - 1) if i0 == 0 else 0
                    post = min(int(0.20 * sr), len(seg_in) - 1) if i1 == n else 0
                    if use_const:
                        sh_c = float(span_pe[0][2])
                        if pre or post:
                            seg_pad = np.concatenate([seg_in[pre:0:-1], seg_in, seg_in[-2:-post - 2:-1]])
                        else:
                            seg_pad = seg_in
                        sh_seg = _shift_rubberband_const(seg_pad, sr, sh_c)[pre:pre + (i1 - i0)].astype(np.float32)
                        # Phase-lock entry and exit joins over a gentle raised-cosine ramp
                        off_a = sa - i0
                        seg_len = sb - sa
                        f_xf = min(int(0.030 * sr), seg_len // 4)
                        ref_m = out_f32[i0:i1].mean(axis=1)
                        w_m = sh_seg.mean(axis=1)
                        lvl = float(np.sqrt(np.mean(ref_m[off_a:off_a + seg_len] ** 2) + 1e-20))
                        lag_in, r_in, s_in = T._join_lag(ref_m, w_m, off_a, min(len(w_m), off_a + max(f_xf, 32)),
                                                         sr, 0, lvl, 0.012)
                        lag_out, r_out, s_out = T._join_lag(ref_m, w_m, max(0, off_a + seg_len - max(f_xf, 32)),
                                                            min(len(w_m), off_a + seg_len), sr, 0, lvl, 0.012)
                        if not s_in or r_in < 0.50:
                            lag_in = 0
                        if not s_out or r_out < 0.50:
                            lag_out = 0
                        if lag_in != 0 or lag_out != 0:
                            from scipy.ndimage import map_coordinates
                            idx = np.linspace(off_a + lag_in, off_a + seg_len - 1 + lag_out, seg_len)
                            idx = np.clip(idx, 0, len(sh_seg) - 1)
                            w_part = np.stack([map_coordinates(sh_seg[:, ch], [idx], order=3, mode="nearest")
                                               for ch in range(sh_seg.shape[1])], axis=1).astype(np.float32)
                        else:
                            w_part = sh_seg[off_a:off_a + seg_len]
                        env = np.ones(seg_len, dtype=np.float32)
                        if f_xf > 1:
                            up = (0.5 - 0.5 * np.cos(np.pi * (np.arange(f_xf) + 0.5) / f_xf)).astype(np.float32)
                            env[:f_xf] = up
                            env[-f_xf:] = up[::-1]
                        out_f32[sa:sb] = out_f32[sa:sb] * (1.0 - env[:, None]) + w_part * env[:, None]
                        edges += [sa, sb]
                    else:
                        # Inside a merged span, avoid hitting exact 0.0 (prevents Rubber Band RT re-sync glitch)
                        inside = (np.arange(i0, i1) >= sa) & (np.arange(i0, i1) < sb)
                        eps_c = T.EPS_ST * 100.0
                        nz_s = np.abs(sub_c) >= eps_c
                        if inside.any() and nz_s.any():
                            signs = np.sign(np.interp(np.arange(len(sub_c)), np.flatnonzero(nz_s), sub_c[nz_s]))
                            signs = np.where(signs == 0, 1.0, signs)
                            sub_c = np.where(inside & ~nz_s, eps_c * signs, sub_c)
                        if pre or post:
                            seg_pad = np.concatenate([seg_in[pre:0:-1], seg_in, seg_in[-2:-post - 2:-1]])
                            c_pad = np.concatenate([np.full(pre, sub_c[0]), sub_c, np.full(post, sub_c[-1])])
                        else:
                            seg_pad, c_pad = seg_in, sub_c
                        sh_seg = _shift_rubberband(seg_pad, sr, c_pad)[pre:pre + (i1 - i0)].astype(np.float32)
                        move_c = float(np.abs(curve[sa:sb]).max(initial=0.0))
                        a0, b1, _, _ = T.join_in(out_f32, sh_seg, i0, sa, sb, sr, move_c, whole=False)
                        edges += [a0, b1]
                out = out_f32.astype(np.float64)
        else:
            for t0, t1, shift, _ in pitch_edits:
                m = int(0.05 * sr)
                a, b = max(0, int(t0 * sr) - m), min(n, int(t1 * sr) + m)
                shifted = _shift_vocoder(y[a:b], sr, shift)
                w = _envelope(n, sr, int(t0 * sr), int(t1 * sr), VOCODER_XFADE_S)[a:b, None]
                out[a:b] = out[a:b] * (1 - w) + shifted[:b - a] * w
                edges += [int(t0 * sr), int(t1 * sr)]
    for t0, t1, _, gain, _ms, _gd in vals:
        if gain:
            g = _envelope(n, sr, int(t0 * sr), int(t1 * sr), GAIN_RAMP_S)
            out *= (1 + (10 ** (gain / 20) - 1) * g)[:, None]
            edges += [int(t0 * sr), int(t1 * sr)]
    f = min(int(SPAN_FADE_S * sr), n // 2)
    if f > 1:
        if cut_l:
            out[:f] *= np.linspace(0, 1, f)[:, None]
        if cut_r:
            out[n - f:] *= np.linspace(1, 0, f)[:, None]
    peak = float(np.abs(out).max()) if n else 0.0
    if peak > 0.999:                                         # never clip the file: lower the whole edit result
        out *= 0.999 / peak
    import soundfile as sf
    from hypnomix.core.atomic import replace as atomic_replace
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.stem}.{os.getpid()}.{threading.get_ident()}.tmp.wav")
    try:                                                     # a write that fails (disk full) leaves no stray .tmp.wav
        sf.write(str(tmp), out, sr, subtype="FLOAT")
        atomic_replace(tmp, dst)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    vib_min_req = VIBRATO_KEEP_MIN_BIG if (allow_bigger and any(abs(s) > MAX_SHIFT_C for _, _, s, _ in pitch_edits)) else VIBRATO_KEEP_MIN
    report = {"out": str(dst), "engine": ("rubberband" if use_rb else "vocoder") if pitch_edits else ("timing" if timing else "gain"),
              "formants_kept": bool(use_rb) if pitch_edits else True, "edits_applied": len(vals), "nudged": len(timing), "nudge_dropped": dropped,
              "span": None if span is None else [s0, s1],
              "clicks": _clicks(y_orig, out, sr, edges), "notes": [], "vibrato_kept_min": None,
              "budget": {"max_shift_cents": cap, "max_nudge_ms": MAX_NUDGE_MS, "level_max_db": LEVEL_MAX_DB,
                         "vibrato_keep_min": vib_min_req}}
    if verify and pitch_edits:
        m0, dt = _track(y.mean(1), sr)
        m1, _ = _track(out.mean(1), sr)
        kept = []
        for t0, t1, shift, _ in pitch_edits:
            k0, k1 = int((t0 + 0.1 * (t1 - t0)) / dt), int((t1 - 0.1 * (t1 - t0)) / dt)
            a, b = m0[k0:k1], m1[k0:k1]
            ok = np.isfinite(a) & np.isfinite(b)
            moved = float(np.median((b - a)[ok]) * 100) if ok.sum() >= 5 else None
            d0, _ = vibrato(a, dt)
            d1, _ = vibrato(b, dt)
            ratio = (d1 / d0) if d0 >= 10 else None
            if ratio is not None:
                kept.append(min(ratio, 1 / ratio if ratio > 0 else 0))
            report["notes"].append({"t0": t0, "t1": t1, "asked_cents": shift,
                                    "moved_cents": None if moved is None else round(moved, 1),
                                    "vibrato_before": d0, "vibrato_after": d1,
                                    "vibrato_kept": None if ratio is None else round(ratio, 3)})
        report["vibrato_kept_min"] = round(min(kept), 3) if kept else None
    report["ok"] = report["clicks"] == 0 and (not preserve_vibrato or report["vibrato_kept_min"] is None
                                              or report["vibrato_kept_min"] >= vib_min_req)
    return report


def apply_cosine_fades(audio, sr, fade_in_ms=10.0, fade_out_ms=10.0):
    """Apply smooth raised-cosine edge fades so consonant pickups and phrase tails never click."""
    arr = np.array(audio, dtype=np.float64, copy=True)
    n = len(arr)
    if n < 4:
        return arr
    fi = min(n // 2, max(0, int(round(sr * fade_in_ms / 1000.0))))
    fo = min(n // 2, max(0, int(round(sr * fade_out_ms / 1000.0))))
    if fi > 1:
        w_in = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, fi)))
        arr[:fi] *= w_in[:, None] if arr.ndim == 2 else w_in
    if fo > 1:
        w_out = 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, fo)))
        arr[-fo:] *= w_out[:, None] if arr.ndim == 2 else w_out
    return arr


def _as_stereo_f64(audio):
    arr = np.asarray(audio, dtype=np.float64)
    if arr.ndim == 1:
        return np.stack([arr, arr], axis=1)
    if arr.shape[1] == 1:
        return np.repeat(arr, 2, axis=1)
    return arr[:, :2]


def _soft_tanh_ceiling(audio, ceiling=10.0 ** (-1.0 / 20.0), knee_ratio=0.65):
    arr = np.asarray(audio, dtype=np.float64)
    if len(arr) == 0:
        return arr
    knee = ceiling * knee_ratio
    head = ceiling - knee
    mag = np.abs(arr)
    over = mag > knee
    if not np.any(over):
        return arr
    out = arr.copy()
    excess = (mag[over] - knee) / max(head, 1e-9)
    out[over] = np.sign(arr[over]) * (knee + head * np.tanh(excess))
    return out


def render_overlap_safe_vocal_comp(clips, *, out_path=None, target_sr=48000, fade_ms=11.0, min_overlap_ms=20.0):
    """Render overlapping vocal comp clips/segments while preserving > 20 ms cross-phrase overlaps.

    Applies smooth 10-12 ms raised-cosine edge fades/crossfades so consonant pickups and phrase tails
    never click or chop. Writes atomically via a temporary sibling when `out_path` is provided.
    """
    if not clips:
        raise ValueError("No vocal clips provided for overlap-safe comp rendering")
    import soundfile as sf
    from scipy.signal import resample_poly

    fade_ms = max(10.0, min(12.0, float(fade_ms)))
    loaded = []
    max_end_s = 0.0

    for idx, clip in enumerate(clips):
        start_s = max(0.0, float(clip.get("start_s", 0.0)))
        gain_db = float(clip.get("gain_db", 0.0))
        gain_lin = 10.0 ** (gain_db / 20.0)
        if "audio" in clip and clip["audio"] is not None:
            raw = _as_stereo_f64(np.asarray(clip["audio"], dtype=np.float64))
            sr_in = int(clip.get("sr", target_sr))
        else:
            d, sr_in = sf.read(str(clip["path"]), dtype="float64", always_2d=True)
            raw = _as_stereo_f64(d)
        if sr_in != target_sr and len(raw) > 0:
            g = math.gcd(int(sr_in), int(target_sr))
            raw = resample_poly(raw, int(target_sr) // g, int(sr_in) // g, axis=0)
        off_s = max(0.0, float(clip.get("offset_s", 0.0)))
        if off_s > 0.0:
            raw = raw[int(round(off_s * target_sr)):]
        if clip.get("duration_s") is not None:
            dur_n = max(1, int(round(float(clip["duration_s"]) * target_sr)))
            raw = raw[:dur_n]
        raw = raw * gain_lin
        end_s = start_s + len(raw) / float(target_sr)
        max_end_s = max(max_end_s, end_s)
        loaded.append({"index": idx, "start_s": start_s, "end_s": end_s, "audio": raw})

    loaded.sort(key=lambda c: c["start_s"])
    total_n = max(1, int(math.ceil(max_end_s * target_sr)))
    comp = np.zeros((total_n, 2), dtype=np.float64)
    overlaps_preserved = []
    crossfades_applied = []

    for i, item in enumerate(loaded):
        seg = apply_cosine_fades(item["audio"], target_sr, fade_in_ms=fade_ms, fade_out_ms=fade_ms)
        i0 = int(round(item["start_s"] * target_sr))
        i1 = min(total_n, i0 + len(seg))
        n_seg = i1 - i0
        if n_seg > 0:
            comp[i0:i1] += seg[:n_seg]
        if i + 1 < len(loaded):
            nxt = loaded[i + 1]
            ov_ms = (item["end_s"] - nxt["start_s"]) * 1000.0
            if ov_ms > min_overlap_ms:
                overlaps_preserved.append({"clip_a": item["index"], "clip_b": nxt["index"], "overlap_ms": round(ov_ms, 2)})
            elif ov_ms > 0.0:
                crossfades_applied.append({"clip_a": item["index"], "clip_b": nxt["index"], "crossfade_ms": round(fade_ms, 2)})

    # Transparent unless the summed comp would actually pass -1 dBFS: never colour a normal-level vocal.
    if len(comp) and float(np.max(np.abs(comp))) > 10.0 ** (-1.0 / 20.0):
        comp = _soft_tanh_ceiling(comp)
    written_path = None
    if out_path is not None:
        from hypnomix.core.atomic import replace as atomic_replace
        dst = Path(out_path).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(f".{dst.stem}.{os.getpid()}.{threading.get_ident()}.tmp.wav")
        try:
            sf.write(str(tmp), comp.astype(np.float32), target_sr, subtype="PCM_24")
            atomic_replace(tmp, dst)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
        written_path = str(dst)

    return {
        "ok": True,
        "wav_path": written_path,
        "sr": target_sr,
        "duration_s": round(total_n / float(target_sr), 4),
        "clip_count": len(loaded),
        "fade_ms": fade_ms,
        "overlaps_preserved": overlaps_preserved,
        "crossfades_applied": crossfades_applied,
        "audio": comp.astype(np.float32) if out_path is None else None,
    }


def _sweep_previews(max_age_s=3600.0):
    """Delete preview folders older than an hour (each listen makes one; nothing else ever removes them)."""
    import shutil
    import time
    cut = time.time() - max_age_s
    for d in Path(tempfile.gettempdir()).glob("hypnomix-tunealign-preview-*"):
        try:
            if d.is_dir() and d.stat().st_mtime < cut:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


PREVIEW_PAD_S = 0.3


PREVIEW_CACHE_N = 48
_preview_cache = {}            # key -> report; insertion order = least recently used first
_preview_lock = threading.Lock()


def _preview_key(wav_path, edits, t0, t1, kw):
    """The same file (unchanged on disk), edits, span and options: the same preview."""
    import json
    st = os.stat(wav_path)
    return (str(Path(wav_path).resolve()), st.st_mtime_ns, st.st_size,
            json.dumps(edits, sort_keys=True, default=str), t0, t1, json.dumps(kw, sort_keys=True, default=str))


def preview(wav_path, edits, t0=None, t1=None, **kw):
    """Render edits to a temporary file (optionally only [t0, t1] seconds of it) for listening -> report with 'out'.
    With t0/t1 only [t0 - 0.3, t1 + 0.3] is rendered (and only the edits touching it), then trimmed to [t0, t1].
    The same request again (A/B, replaying a note) answers from the last render while its file is still there;
    HYPNOMIX_NO_CACHE=1 renders every time."""
    import copy
    key = None
    if not os.environ.get("HYPNOMIX_NO_CACHE"):
        try:
            key = _preview_key(wav_path, edits, t0, t1, kw)
        except (OSError, TypeError, ValueError):
            key = None
    if key is not None:
        with _preview_lock:
            hit = _preview_cache.pop(key, None)
            if hit is not None and Path(hit["out"]).is_file():
                _preview_cache[key] = hit
                try:
                    os.utime(Path(hit["out"]).parent)       # recently used: the hourly sweep keeps it
                except OSError:
                    pass
                rep = copy.deepcopy(hit)
                rep["cached"] = True
                return rep
    rep = _render_preview(wav_path, edits, t0, t1, **kw)
    if key is not None and isinstance(rep, dict) and rep.get("out"):
        with _preview_lock:
            _preview_cache[key] = copy.deepcopy(rep)
            while len(_preview_cache) > PREVIEW_CACHE_N:
                _preview_cache.pop(next(iter(_preview_cache)))
    return rep


def _render_preview(wav_path, edits, t0=None, t1=None, **kw):
    a0 = max(0.0, _real(t0 or 0.0, "t0"))
    b0 = _real(t1, "t1") if t1 is not None else 1e9
    _sweep_previews()
    td = Path(tempfile.mkdtemp(prefix="hypnomix-tunealign-preview-"))
    out = td / "preview.wav"
    try:
        if t0 is None and t1 is None:
            return apply_note_edits(wav_path, out, edits, verify=False, **kw)
        pa = max(0.0, a0 - PREVIEW_PAD_S)
        rep = apply_note_edits(wav_path, out, edits, verify=False, span=(pa, b0 + PREVIEW_PAD_S), **kw)
        import soundfile as sf
        y, sr = sf.read(str(out), always_2d=True)
        a = int(round((a0 - pa) * sr))
        b = min(len(y), int(round((b0 - pa) * sr))) if t1 is not None else len(y)
        sf.write(str(out), y[a:b], sr, subtype="FLOAT")
        return rep
    except BaseException:                    # a failed listen leaves no folder behind (the sweep only runs hourly)
        shutil.rmtree(td, ignore_errors=True)
        raise


# ------------------------------------------------------------------ align to a guide
def guide_onsets(wav_path):
    """Times (seconds) where the guide recording's sounds start (a spoken or sung track, drums, a lead)."""
    import librosa
    y, sr = _load(wav_path)
    mono = y.mean(1).astype(np.float32)
    on = librosa.onset.onset_detect(y=mono, sr=sr, units="time", backtrack=False)
    return [round(float(t), 4) for t in on]


def _finite_or_none(v):
    try:
        return _real(v, "a time")
    except ValueError:
        return None


def align_suggestions(notes, guide, offset_s=0.0, near_s=ALIGN_NEAR_S, fraction=ALIGN_FRACTION):
    """Pull each note's start part of the way toward the nearest guide onset. notes: [{id, t0}] (seconds in the
    clip's file); guide: onset times in the guide's file; offset_s: add to a guide time to get clip-file time.
    Only onsets within 60 ms are pulled, halfway (never snapped onto the guide), at most 80 ms: nothing is
    quantised and a guide far away is ignored. -> [{id, nudge_ms, guide_t, diff_ms}]"""
    off = _real(offset_s or 0.0, "offset_s")
    g = np.asarray(sorted(t + off for t in (_finite_or_none(x) for x in guide or ()) if t is not None), float)
    out = []
    if not len(g):
        return out
    for nt in notes or ():
        t0 = _finite_or_none(nt.get("t0")) if isinstance(nt, dict) else None
        if t0 is None:                       # a note with no usable start is left alone, never an error
            continue
        i = int(np.argmin(np.abs(g - t0)))
        diff = float(g[i] - t0)
        if abs(diff) > near_s or abs(diff) < 0.004:
            continue
        ms = float(np.clip(diff * fraction * 1000.0, -MAX_NUDGE_MS, MAX_NUDGE_MS))
        out.append({"id": nt.get("id"), "nudge_ms": round(ms, 1), "guide_t": round(float(g[i]), 4), "diff_ms": round(diff * 1000.0, 1)})
    return out


# ------------------------------------------------------------------ routes (mounted by server.py)
def _route_analyze(body):
    return analyze_clip_notes(body["path"], key=body.get("key"), chords=body.get("chords"),
                              mode=body.get("mode", "natural"))


def _route_apply(body):
    span = body.get("span_s")
    if span is not None and not (isinstance(span, (list, tuple)) and len(span) == 2):
        raise ValueError("span_s must be [start, end] in seconds")
    out = unique_out_path(body["out"]) if body.get("unique", True) else body["out"]
    return apply_note_edits(body["path"], out, body.get("edits") or [],
                            keep_formants=bool(body.get("keep_formants", True)),
                            preserve_vibrato=bool(body.get("preserve_vibrato", True)), span=span,
                            allow_bigger=bool(body.get("allow_bigger", False)))


def _route_preview(body):
    return preview(body["path"], body.get("edits") or [], body.get("t0"), body.get("t1"),
                   keep_formants=bool(body.get("keep_formants", True)), allow_bigger=bool(body.get("allow_bigger", False)))


def _route_align(body):
    guide = body.get("guide_onsets")
    if guide is None:
        guide = guide_onsets(body["guide"])
    if not isinstance(guide, (list, tuple)):
        raise ValueError("guide_onsets must be a list of times in seconds")
    sug = align_suggestions(body.get("notes") or [], guide, body.get("offset_s", 0.0) or 0.0)
    return {"suggestions": sug, "guide_onsets": len(guide), "near_ms": ALIGN_NEAR_S * 1000, "fraction": ALIGN_FRACTION}


def get_routes():
    """{(method, path): handler(body dict) -> dict} for server.py to mount (Wave 3)."""
    return {
        ("POST", "/api/daw/tune-align/analyze"): _route_analyze,
        ("POST", "/api/daw/tune-align/apply"): _route_apply,
        ("POST", "/api/daw/tune-align/preview"): _route_preview,
        ("POST", "/api/daw/tune-align/align"): _route_align,
    }
