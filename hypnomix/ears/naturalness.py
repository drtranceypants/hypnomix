#!/usr/bin/env python3
"""Did a pitch correction stay natural? Before/after numbers for one vocal take (the same take, same length, same timing).

For every note a correction moved, the pitch inside the note is split the way a graphical pitch editor splits it:

  centre      where the note settles (tune.note_centre): the only thing a correction should move
  drift       slow wander of the pitch inside the note (under about 3 Hz)
  vibrato     the regular wobble (about 3.5 to 9 Hz): its rate (Hz) and depth (cents, peak to peak)
  jitter      the tiny fast irregularity left over (cents): a voice with none sounds machine-made

and the edges of the note are kept as the slides into and out of it (how fast the pitch travels at each join between notes).

What it reports (as `retained`: after / before, 1.0 = exactly as sung):
  vibrato depth and rate, jitter, drift, transition slope   (all should stay near 1.0)
  in tune     cents from the target note before and after
  formants    how far the formant envelope (linear prediction) moved on the moved notes (dB RMS; under ~1 dB is the same voice
              colour, a shift without formant correction shows as several dB)
  artifacts   the worst level dip (dB) and the worst burst of new high-frequency energy (dB) in any changed stretch: a join
              or a shifter glitch shows as a dip or as a click

    hypnomix naturalness BEFORE.wav AFTER.wav [--json OUT.json]
(targets: the nearest semitone of the take's own tuning; `tune` reports the same numbers with its chosen targets)
"""
import argparse
import json
import sys

import numpy as np

DT = None    # analysis frame (s): tune's grid, filled in on first use


def _dt():
    global DT
    if DT is None:
        from hypnomix.studio import tune as T
        DT = T.HOP / T.SR_A
    return DT


def decompose(body):
    """One note's pitch frames (MIDI, finite) -> dict(centre, drift (frames), vibrato (frames), jitter (frames), sure).
    drift + vibrato + jitter + centre == body (to rounding)."""
    from scipy.ndimage import uniform_filter1d
    from hypnomix.studio import tune as T
    body = np.asarray(body, float)
    dt = _dt()
    centre, sure = T.note_centre(body)
    if not np.isfinite(centre):
        centre = float(np.nanmedian(body)) if np.isfinite(body).any() else 0.0
    L = len(body)
    w_slow = max(1, min(L, int(round(0.30 / dt))) | 1)       # ~300 ms: slower than any vibrato cycle
    w_fast = max(1, min(L, int(round(0.04 / dt))) | 1)       # ~40 ms: faster than vibrato, slower than jitter
    slow = uniform_filter1d(body, w_slow, mode="nearest")
    smooth = uniform_filter1d(body, w_fast, mode="nearest")
    return dict(centre=centre, sure=sure, drift=slow - centre, vibrato=smooth - slow, jitter=body - smooth)


def vibrato_of(vib, min_s=0.35):
    """(rate Hz, depth cents peak to peak) of a vibrato component; (nan, depth) when the note is too short for a rate."""
    vib = np.asarray(vib, float)
    depth = float(2 * np.sqrt(2) * np.std(vib) * 100)
    dt = _dt()
    if len(vib) * dt < min_s:
        return float("nan"), depth
    n = 1 << int(np.ceil(np.log2(max(len(vib) * 4, 64))))
    spec = np.abs(np.fft.rfft((vib - vib.mean()) * np.hanning(len(vib)), n))
    f = np.fft.rfftfreq(n, dt)
    band = (f >= 3.5) & (f <= 9.0)
    if not band.any() or spec[band].max() <= 1e-9:
        return float("nan"), depth
    return float(f[band][np.argmax(spec[band])]), depth


def transition_slopes(midi, notes, win_s=0.06):
    """The fastest pitch travel (semitones a second) within win_s of each join between two notes that follow each other
    with no gap (a slide or scoop from one into the next). One value per join; NaN where the pitch is not tracked."""
    dt = _dt()
    w = max(1, int(win_s / dt))
    out = []
    for a, b in zip(notes[:-1], notes[1:]):
        if b["k0"] - a["k1"] > 5:
            continue
        seg = midi[max(0, a["k1"] - w):b["k0"] + w]
        d = np.abs(np.diff(seg)) / dt
        out.append(float(np.nanmax(d)) if np.isfinite(d).any() else float("nan"))
    return np.array(out)


def lpc_envelope(x, sr, order=18, fmax=5000.0, n=64):
    """Spectral envelopes (dB, frames x n frequencies up to fmax) from linear prediction at 16 kHz: the formants, nearly
    independent of the pitch (a cepstrum of a voice still sees its harmonics; an all-pole fit of this order does not).
    Quiet frames are dropped."""
    import librosa
    from scipy.signal import freqz
    z = librosa.resample(np.asarray(x, np.float32), orig_sr=sr, target_sr=16000) if sr != 16000 else np.asarray(x, np.float32)
    fl, hop = 512, 256
    if len(z) < fl:
        return np.zeros((0, n))
    fr = librosa.util.frame(z, frame_length=fl, hop_length=hop).T * np.hanning(fl)
    rms = np.sqrt((fr ** 2).mean(1))
    out = []
    w = np.linspace(0, fmax, n) / 16000 * 2 * np.pi
    dither = 1e-9 * np.random.default_rng(0).standard_normal(fl)   # the same values every frame: made once, not per frame
    for f_, r in zip(fr, rms):
        if r <= 0 or r < rms.max() * 0.1:
            out.append(np.full(n, np.nan))
            continue
        a = librosa.lpc(f_.astype(np.float64) + dither, order=order)
        _, h = freqz([1.0], a, worN=w)
        e = 20 * np.log10(np.abs(h) + 1e-12)
        out.append(e - e.mean())                                  # the shape, not the level
    return np.array(out)


def envelope_shift(x, y, sr):
    """How far the voice colour moved (dB): the RMS difference of the before/after formant envelopes, median over frames.
    Two takes of the same vowel differ by about 1 dB; a 2-semitone shift without formant correction shows several dB."""
    ex, ey = lpc_envelope(x, sr), lpc_envelope(y, sr)
    k = min(len(ex), len(ey))
    if k == 0:
        return float("nan")
    with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
        __import__("warnings").simplefilter("ignore")
        d = np.sqrt(np.nanmean((ex[:k] - ey[:k]) ** 2, axis=1))
    return float(np.nanmedian(d)) if np.isfinite(d).any() else float("nan")


def artifacts(x, y, sr, win_s=0.02, loud_ref=None):
    """(worst level dip dB, worst added high-frequency burst dB) of `y` against `x` over a changed stretch.
    `loud_ref`: the level a window must be within 10 dB of to count for the dip (default: the stretch's loudest;
    give the whole take's so a quiet note edge inside a short stretch is not read as a dip)."""
    from scipy.signal import butter, sosfilt
    n = int(win_s * sr)
    if len(x) < 4 * n:
        return 0.0, 0.0
    m = len(x) // n
    rx = np.sqrt((x[:m * n] ** 2).reshape(m, n).mean(1) + 1e-12)
    ry = np.sqrt((y[:m * n] ** 2).reshape(m, n).mean(1) + 1e-12)
    loud = rx > (rx.max() if loud_ref is None else loud_ref) * 0.3   # within 10 dB of the loudest: a fading tail is not a dip
    dip = float(np.min(20 * np.log10(ry[loud] / rx[loud]))) if loud.any() else 0.0
    sos = butter(4, min(8000, sr * 0.45), "highpass", fs=sr, output="sos")
    hx, hy = sosfilt(sos, x), sosfilt(sos, y)
    ex = np.sqrt((hx[:m * n] ** 2).reshape(m, n).mean(1) + 1e-12)
    ey = np.sqrt((hy[:m * n] ** 2).reshape(m, n).mean(1) + 1e-12)
    floor = max(float(np.percentile(ex, 50)), float(rx.max()) * 1e-3)
    burst = float(np.max(20 * np.log10((ey + floor) / (ex + floor))))
    return min(0.0, dip), max(0.0, burst)


def _ratio(after, before):
    a, b = np.asarray(after, float), np.asarray(before, float)
    ok = np.isfinite(a) & np.isfinite(b) & (np.abs(b) > 1e-9)
    return float(np.median(a[ok] / b[ok])) if ok.any() else float("nan")


def compare(x, y, sr, notes, midi_x, midi_y, only=("fix",)):
    """Before/after numbers for the notes whose action is in `only` (None: every note). `x`, `y`: mono audio, same length;
    `midi_x`, `midi_y`: their pitch tracks (tune.track_pitch); `notes`: tune's notes (k0, k1, target)."""
    sel = [n for n in notes if only is None or n.get("action") in only]
    rows = []
    for n in sel:
        bx, by = midi_x[n["k0"]:n["k1"]], midi_y[n["k0"]:n["k1"]]
        if not (np.isfinite(bx).all() and np.isfinite(by).all()) or len(bx) < 8:
            continue
        dx, dy = decompose(bx), decompose(by)
        rx, vx = vibrato_of(dx["vibrato"])
        ry, vy = vibrato_of(dy["vibrato"])
        oct_ = lambda c: (c - 12 * round(c / 12)) * 100
        t = n.get("target", round(dx["centre"]))
        s0, s1 = int(n["t0"] * sr), int(n["t1"] * sr)
        rows.append(dict(t0=n["t0"], before=oct_(dx["centre"] - t), after=oct_(dy["centre"] - t),
                         vib_rate=(rx, ry), vib_depth=(vx, vy),
                         jitter=(float(np.std(np.diff(dx["jitter"])) * 100), float(np.std(np.diff(dy["jitter"])) * 100)),
                         drift=(float(np.std(dx["drift"]) * 100), float(np.std(dy["drift"]) * 100)),
                         env=envelope_shift(x[s0:s1], y[s0:s1], sr)))
    sx, sy = transition_slopes(midi_x, notes), transition_slopes(midi_y, notes)
    changed = np.flatnonzero(x != y)
    dip = burst = 0.0
    if len(changed):
        w = int(0.02 * sr)
        m = len(x) // w
        take_loud = float(np.sqrt((x[:m * w].astype(np.float64) ** 2).reshape(m, w).mean(1)).max()) if m else None
        cuts = np.flatnonzero(np.diff(changed) > int(0.05 * sr))
        for a, b in zip(np.r_[changed[0], changed[cuts + 1]], np.r_[changed[cuts], changed[-1]]):
            a0, b0 = max(0, a - int(0.02 * sr)), min(len(x), b + int(0.02 * sr))
            d_, bu = artifacts(x[a0:b0], y[a0:b0], sr, loud_ref=take_loud)
            dip, burst = min(dip, d_), max(burst, bu)
    vib = [r for r in rows if r["vib_depth"][0] >= 15 and np.isfinite(r["vib_rate"][0])]   # notes with a real vibrato
    col = lambda k, i, rs=rows: np.array([r[k][i] for r in rs])
    res = dict(
        notes=len(rows),
        in_tune_before=float(np.median(np.abs([r["before"] for r in rows]))) if rows else float("nan"),
        in_tune_after=float(np.median(np.abs([r["after"] for r in rows]))) if rows else float("nan"),
        vibrato_notes=len(vib),
        vibrato_depth_retained=_ratio(col("vib_depth", 1, vib), col("vib_depth", 0, vib)) if vib else float("nan"),
        vibrato_rate_change_hz=float(np.median(np.abs(col("vib_rate", 1, vib) - col("vib_rate", 0, vib)))) if vib else float("nan"),
        jitter_retained=_ratio(col("jitter", 1), col("jitter", 0)) if rows else float("nan"),
        drift_retained=_ratio(col("drift", 1), col("drift", 0)) if rows else float("nan"),
        transition_slope_retained=_ratio(sy, sx) if len(sx) else float("nan"),
        formant_shift_db=float(np.nanmedian([r["env"] for r in rows])) if rows and np.isfinite([r["env"] for r in rows]).any() else float("nan"),
        worst_level_dip_db=round(dip, 2), worst_hf_burst_db=round(burst, 2),
        untouched_share=float(np.mean(x == y)))
    return res


def line(res, what="moved notes"):
    """The numbers in one plain line."""
    f = lambda v, fmt: "n/a" if not np.isfinite(v) else format(v, fmt)
    return (f"naturalness: {res['notes']} {what}, in tune {f(res['in_tune_before'], '.0f')} -> {f(res['in_tune_after'], '.0f')} "
            f"cents; vibrato depth kept {f(res['vibrato_depth_retained'], '.0%')} ({res['vibrato_notes']} notes, rate "
            f"{f(res['vibrato_rate_change_hz'], '.2f')} Hz change), jitter kept {f(res['jitter_retained'], '.0%')}, drift kept "
            f"{f(res['drift_retained'], '.0%')}, slides kept {f(res['transition_slope_retained'], '.0%')}; voice colour "
            f"moved {f(res['formant_shift_db'], '.2f')} dB; worst dip {res['worst_level_dip_db']:.1f} dB, worst click "
            f"{res['worst_hf_burst_db']:.1f} dB")


def _json_safe(o):
    """NaN/inf become null: json.dumps would write the bare word NaN, which no JSON reader (or the app) accepts."""
    if isinstance(o, dict):
        return {k: _json_safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_json_safe(v) for v in o]
    if isinstance(o, (float, np.floating)):
        return float(o) if np.isfinite(o) else None
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix naturalness", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    from hypnomix.core import dsp
    from hypnomix.studio import tune as T
    x, sr = dsp.load(a.before)
    y, sr2 = dsp.load(a.after)
    if sr != sr2 or len(x) != len(y):
        sys.exit("the two files must be the same take: same sample rate and length (tune never changes timing)")
    x, y = x.mean(1).astype(np.float32), y.mean(1).astype(np.float32)
    mx = T.track_pitch(x, sr)
    my = T.track_pitch(y, sr)
    notes = T.segment_notes(mx)
    off = T.estimate_tuning(notes) / 100
    for n in notes:
        n["target"] = round(n["centre"] - off) + off
        b, c = mx[n["k0"]:n["k1"]], my[n["k0"]:n["k1"]]
        ok = np.isfinite(b) & np.isfinite(c)
        moved = ok.any() and abs(np.median(c[ok] - b[ok])) * 100 > 3   # the notes the fix moved (>3 cents)
        n["action"] = "fix" if moved else "ok"
    res = compare(x, y, sr, notes, mx, my)
    print(line(res, "moved notes (of %d)" % len(notes)))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(_json_safe(res), indent=1))


if __name__ == "__main__":
    main()
