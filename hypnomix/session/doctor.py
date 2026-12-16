#!/usr/bin/env python3
"""Automatic first-pass diagnosis of the set that is OPEN in Live (no clicks needed).

1. Session map: groups and their child tracks, devices, faders, automation (from the .als).
2. The bounce vs your profile (bands, loudness, mono low end).
3. The loudest 8 bars of the bounce -> soloed takes of every top-level group there:
   who owns the sub (20-60), bass (60-250), speech band (1-4 k), and who spreads the low end in stereo.
Writes hypnomix-out/doctor/<song>.json and prints a summary.

Usage: hypnomix diagnose SET.als BOUNCE.wav [--bars 8]
"""
import argparse, gzip, json, math, os, subprocess, sys, time
from hypnomix.core.gz import read_gz
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np, soundfile as sf
from scipy.signal import butter, sosfilt

from hypnomix.core.paths import out as out_dir
from hypnomix.live.osc import Live  # noqa


def band_db(x, sr, lo, hi):
    hi = min(hi, 0.49 * sr)                 # a take at a low sample rate: the band stops below half of it
    if hi <= lo or len(x) == 0:
        return -150.0
    s = butter(4, [lo, hi], "bandpass", fs=sr, output="sos") if lo > 0 else butter(4, hi, "lowpass", fs=sr, output="sos")
    y = sosfilt(s, x)
    return 10 * math.log10((y ** 2).mean() + 1e-15)


def low_corr(y, sr):
    """How alike the left and right low end are (1 = mono), or None when it cannot be said: a mono take, a silent low
    end, or one side with nothing in it."""
    if y.ndim < 2 or y.shape[1] < 2 or len(y) < 2 or sr <= 300:
        return None
    s = butter(4, 150, "lowpass", fs=sr, output="sos")
    L, R = sosfilt(s, y[:, 0]), sosfilt(s, y[:, 1])
    if np.abs(L).max() < 1e-5 or np.abs(R).max() < 1e-5:
        return None
    with np.errstate(divide="ignore", invalid="ignore"):
        c = float(np.corrcoef(L, R)[0, 1])
    return c if math.isfinite(c) else None


def loudest_start(m, sr, win_s):
    """The second at which the loudest `win_s` seconds of the mono signal `m` begin (one-second steps)."""
    sr, win_s = int(sr), max(1, int(win_s))
    n = len(m) // sr
    if n < 1:
        return 0
    # the mean power of each whole second. (A sliding one-second average over every sample, read at each second,
    # gives exactly these numbers and takes minutes on a full song.)
    rms = (np.nan_to_num(m[:n * sr], nan=0.0, posinf=0.0, neginf=0.0) ** 2).reshape(n, sr).mean(1)
    if win_s >= n:
        return 0
    return int(np.argmax(np.convolve(rms, np.ones(win_s), "valid")))


def _keyed(d, name):
    """`name`, or `name (2)`, `name (3)`... when `d` already holds it: two tracks with one name both keep their row."""
    key, k = name, 1
    while key in d:
        k += 1
        key = f"{name} ({k})"
    return key


def _finite(o):
    """`o` with every number that is not finite replaced by None, so the report is JSON any program can read."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite(v) for v in o]
    return o


def _unsolo(t):
    """Take the solo off track `t` again. Never raises: says so when Live did not take it."""
    try:
        l2 = Live()
        try:
            l2.solo(t, 0)
        finally:
            l2.close()
    except Exception as e:
        print(f"could not take the solo off track {t + 1} again ({e}): un-solo it in Live", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(prog="hypnomix diagnose", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("set", help="Live set (.als) that is open in Live")
    ap.add_argument("bounce", help="bounced audio file (.wav) of the set")
    ap.add_argument("--bars", type=int, default=8, help="bars in the loudest section to solo (default: 8)")
    a = ap.parse_args()
    if a.bars < 1:
        ap.error("--bars must be 1 or more")
    song = Path(a.set).stem
    out = {"song": song}
    # --- session map from the .als
    r = ET.fromstring(read_gz(a.set))
    tm = r.find(".//Tempo/Manual")
    try:
        tempo = float(tm.get("Value")) if tm is not None else float("nan")
    except (TypeError, ValueError):
        tempo = float("nan")
    if not math.isfinite(tempo) or tempo <= 0:
        sys.exit(f"{a.set}: no usable tempo in this set (it is missing or not a positive number), so bars cannot be "
                 "placed in the bounce. Open it in Live, save it again, then run this once more.")
    out["tempo"] = tempo
    # --- live session
    l = Live()
    try:
        if not l.ping():
            sys.exit("Live did not answer the OSC ping (checked AbletonOSC on localhost). "
                     "Open the set in Live and check that the AbletonOSC remote script is enabled in Live's Preferences.")
        tr = [(t, n) for t, n in l.tracks() if t >= 0]
        grouped = {t for t, n in tr if l.query("/live/track/get/is_grouped", t)[1]}
        top = [(t, n) for t, n in tr if t not in grouped]
        out["top_level"] = [n for t, n in top]
        out["devices"], out["faders"] = {}, {}
        for t, n in tr:
            key = _keyed(out["devices"], n)
            out["devices"][key] = l.devices(t)
            db = l.get_db(t)
            out["faders"][key] = round(db, 1) if isinstance(db, (int, float)) and math.isfinite(db) else None
        out["devices"][_keyed(out["devices"], "Master")] = l.devices(-1)
        muted = {t for t, n in top if l.query("/live/track/get/mute", t)[1]}
    finally:
        l.close()                                    # frees the reply port for loop.py, whatever happened above
    try:
        auto = subprocess.run([sys.executable, "-m", "hypnomix.cli", "automation", "list", a.set], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=300).stdout
    except (OSError, subprocess.SubprocessError):
        auto = ""                                    # the map goes without its automation list rather than hang
    out["automation"] = auto.strip().splitlines()
    # --- loudest section of the bounce
    y, sr = sf.read(a.bounce, always_2d=True)
    sr = int(sr)
    num = r.find(".//TimeSignatures/RemoteableTimeSignature/Numerator")
    try:
        bpb = int(num.get("Value")) if num is not None else 4
    except (TypeError, ValueError):
        bpb = 4
    if bpb < 1:
        bpb = 4
    bar_s = bpb * 60 / tempo
    if len(y) < sr or sr < 1:
        sys.exit(f"{a.bounce}: the bounce is shorter than one second, so there is no loudest section to find in it.")
    best = loudest_start(y.mean(1), sr, a.bars * bar_s)
    bar0 = int(best / bar_s) + 1
    out["loud_bar"] = bar0
    print(f"{song}: {tempo:.1f} BPM, loudest {a.bars} bars start at bar {bar0}")
    # --- solo takes of each top-level track/group at that spot
    res = {}
    time.sleep(0.3)
    take_s = a.bars * bar_s
    for t, n in top:
        if t in muted:
            continue
        key = _keyed(res, n)
        p = None
        try:
            p = subprocess.run([sys.executable, "-m", "hypnomix.cli", "loop", "--bar", str(bar0), "--bars", str(a.bars),
                                "--label", f"doctor-{t}", "--set", f"solo {t} 1"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=max(180.0, 4 * take_s + 120.0))
        except (OSError, subprocess.SubprocessError) as e:
            res[key] = {"silent": True, "error": f"the take did not finish ({type(e).__name__})"}
        finally:
            _unsolo(t)                               # also when the run is stopped: never leave a track soloed
            time.sleep(0.2)
        if p is None:
            continue
        wav = next((ln.split("TAKE ", 1)[1].split("   ")[0].strip() for ln in p.stdout.splitlines() if "TAKE " in ln), None)
        if not wav:
            res[key] = {"silent": True}; continue
        try:
            z, zr = sf.read(wav, always_2d=True)
        except Exception as e:                       # one take that cannot be read must not throw the others away
            res[key] = {"silent": True, "error": f"the take could not be read ({type(e).__name__})"}; continue
        zm = np.nan_to_num(z.mean(1), nan=0.0, posinf=0.0, neginf=0.0) if len(z) else np.zeros(0)
        if len(zm) == 0 or np.abs(zm).max() < 1e-4:
            res[key] = {"silent": True}; continue
        res[key] = {"rms": round(10 * math.log10((zm ** 2).mean() + 1e-15), 1),
                    "sub": round(band_db(zm, zr, 20, 60), 1), "bass": round(band_db(zm, zr, 60, 250), 1),
                    "speech": round(band_db(zm, zr, 1000, 4000), 1), "low_corr": low_corr(z, zr), "wav": wav}
    out["groups"] = res
    # ownership: share of each band across groups
    for band in ("sub", "bass", "speech"):
        tot = sum(10 ** (v[band] / 10) for v in res.values() if not v.get("silent"))
        for n, v in res.items():
            if not v.get("silent"):
                v[band + "_share"] = round(100 * 10 ** (v[band] / 10) / tot) if tot > 0 else 0
    from hypnomix.core import atomic
    atomic.write_text(out_dir("doctor") / f"{song}.json", json.dumps(_finite(out), indent=1), backup=False)
    print(f"{'group':<30}{'level':>7}{'sub%':>6}{'bass%':>7}{'speech%':>9}{'lowcorr':>9}")
    for n, v in sorted(res.items(), key=lambda kv: -kv[1].get("rms", -999)):
        if v.get("silent"):
            print(f"{n[:29]:<30}  ({v.get('error') or 'silent here'})"); continue
        lc = f"{v['low_corr']:.2f}" if v["low_corr"] is not None else "  -"
        print(f"{n[:29]:<30}{v['rms']:>7}{v['sub_share']:>6}{v['bass_share']:>7}{v['speech_share']:>9}{lc:>9}")


if __name__ == "__main__":
    main()
