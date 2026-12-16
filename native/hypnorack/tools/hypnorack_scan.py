#!/usr/bin/env python3
"""
HypnoRack Non-LLM Offline Full-Render Scanner
Analyzes any full WAV bounce/stem using deterministic DSP (FFT + K-weighted LUFS +
crest factor + phase correlation + sibilance ratio) and recommends exact settings for
HypnoMaster, HypnoChannel, HypnoVocal, or HypnoBalance.

Usage:
  .venv/bin/python native/hypnorack/tools/hypnorack_scan.py path/to/mix.wav --plugin hypnomaster --genre edm
"""
import argparse
import json
import math
import numpy as np
from scipy.io import wavfile
from scipy import signal


def load_audio(path: str):
    try:
        import soundfile as sf
        x, sr = sf.read(path, dtype="float64", always_2d=True)
        if x.shape[1] == 1:
            x = np.concatenate([x, x], axis=1)
        elif x.shape[1] > 2:
            x = x[:, :2]
        return int(sr), x
    except ImportError:
        pass
    sr, data = wavfile.read(path)
    if data.dtype == np.int16:
        x = data.astype(np.float64) / 32768.0
    elif data.dtype == np.int32:
        x = data.astype(np.float64) / 2147483648.0
    else:
        x = data.astype(np.float64)
    if x.ndim == 1:
        x = np.stack([x, x], axis=1)
    elif x.shape[1] > 2:
        x = x[:, :2]
    return sr, x


def _rbj_highshelf(sr: int, freq: float, q: float, gain_db: float):
    a = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * freq / sr
    c, s = math.cos(w0), math.sin(w0)
    alpha = s / (2.0 * q)
    sq = 2.0 * math.sqrt(a) * alpha
    a0 = (a + 1.0) - (a - 1.0) * c + sq
    b = np.array([
        a * ((a + 1.0) + (a - 1.0) * c + sq),
        -2.0 * a * ((a - 1.0) + (a + 1.0) * c),
        a * ((a + 1.0) + (a - 1.0) * c - sq),
    ]) / a0
    aa = np.array([
        1.0,
        2.0 * ((a - 1.0) - (a + 1.0) * c) / a0,
        ((a + 1.0) - (a - 1.0) * c - sq) / a0,
    ])
    return b, aa


def k_weighted_lufs(x: np.ndarray, sr: int) -> float:
    # ITU-R BS.1770 K-weighting: +4 dB high-shelf @ 1681 Hz -> 38 Hz 2nd-order HPF + -70 LUFS gate
    b_hs, a_hs = _rbj_highshelf(sr, 1681.0, 0.7071, 4.0)
    y = signal.lfilter(b_hs, a_hs, x, axis=0)
    sos_hp = signal.butter(2, 38.0 / (0.5 * sr), btype="highpass", output="sos")
    y = signal.sosfilt(sos_hp, y, axis=0)
    blk = max(1, int(sr * 0.4))
    step = max(1, int(sr * 0.1))
    powers = []
    for start in range(0, max(1, len(y) - blk + 1), step):
        seg = y[start:start + blk]
        p = float(np.mean(seg[:, 0] ** 2 + seg[:, 1] ** 2))
        if p > 1e-12 and (-0.691 + 10.0 * math.log10(p)) > -70.0:
            powers.append(p)
    mean_sq = float(np.mean(powers)) if powers else float(np.mean(y[:, 0] ** 2 + y[:, 1] ** 2))
    if mean_sq < 1e-12:
        return -70.0
    return -0.691 + 10.0 * math.log10(mean_sq)


def true_peak_4x_lin(x: np.ndarray) -> float:
    # 4x polyphase oversampled true peak per channel
    up_l = signal.resample_poly(x[:, 0], 4, 1)
    up_r = signal.resample_poly(x[:, 1], 4, 1)
    return float(max(np.max(np.abs(up_l)), np.max(np.abs(up_r))))


def analyze_render(path: str):
    sr, x = load_audio(path)
    l, r = x[:, 0], x[:, 1]
    mono = 0.5 * (l + r)

    peak_lin = true_peak_4x_lin(x)
    true_peak_db = 20.0 * math.log10(max(peak_lin, 1e-9))

    rms_lin = float(np.sqrt(0.5 * (np.mean(l ** 2) + np.mean(r ** 2)) + 1e-12))
    rms_db = 20.0 * math.log10(rms_lin)
    crest_db = max(0.0, true_peak_db - rms_db)
    lufs = k_weighted_lufs(x, sr)

    # Stereo correlation & width
    denom = float(np.sqrt(np.sum(l ** 2) * np.sum(r ** 2)) + 1e-12)
    corr = float(np.clip(np.sum(l * r) / denom, -1.0, 1.0))
    mid_e = float(np.mean((0.5 * (l + r)) ** 2))
    side_e = float(np.mean((0.5 * (l - r)) ** 2))
    width = float(np.sqrt(side_e / (mid_e + side_e + 1e-12)))

    # Welch PSD integrated per octave-normalized band (so pink noise 1/f is flat 0 dB across bands)
    spec_sig = 0.5 * (l + r) + 0.35 * (l - r)
    freqs, psd = signal.welch(spec_sig, fs=sr, nperseg=min(8192, len(spec_sig)))
    df = float(freqs[1] - freqs[0]) if len(freqs) > 1 else 1.0

    def band_db(f_lo, f_hi):
        m = (freqs >= f_lo) & (freqs < f_hi)
        if not np.any(m):
            return -90.0
        octaves = max(0.1, math.log2(f_hi / max(f_lo, 1.0)))
        band_power_per_oct = float(np.sum(psd[m]) * df) / octaves
        return 10.0 * math.log10(band_power_per_oct + 1e-15)

    b_low = band_db(30, 140)
    b_lmid = band_db(140, 500)
    b_mid = band_db(500, 2000)
    b_pres = band_db(2000, 6000)
    b_air = band_db(6000, 16000)
    b_sib = band_db(4000, 10000)
    avg_b = (b_low + b_lmid + b_mid + b_pres + b_air) / 5.0
    sib_ratio = float(10.0 ** ((b_sib - b_mid) / 10.0))

    return {
        "sample_rate": sr,
        "duration_sec": round(len(mono) / sr, 2),
        "lufs_integrated": round(lufs, 2),
        "true_peak_dbtp": round(true_peak_db, 2),
        "crest_db": round(crest_db, 2),
        "correlation": round(corr, 3),
        "stereo_width": round(width, 3),
        "bands_db": {
            "low": round(b_low - avg_b, 2),
            "low_mid": round(b_lmid - avg_b, 2),
            "mid": round(b_mid - avg_b, 2),
            "presence": round(b_pres - avg_b, 2),
            "air": round(b_air - avg_b, 2),
        },
        "sibilance_ratio": round(sib_ratio, 3),
    }


def _clamp(v: float, lo: float, hi: float) -> float:
    return round(max(lo, min(hi, v)), 2)


def recommend_hypnomaster(m, genre: str):
    targets = {
        "edm":      (2.2, -1.2, 0.0, 1.0, 1.8, -7.5, -0.5),
        "pop":      (1.0, -0.8, 0.4, 1.5, 2.0, -9.0, -1.0),
        "hiphop":   (2.8, -1.5, -0.2, 0.8, 1.2, -8.5, -0.8),
        "warm":     (1.4,  0.5, 0.2, -0.5, 0.8, -12.0, -1.0),
        "acoustic": (0.2, -0.4, 0.3, 0.6, 1.4, -13.5, -1.0),
        "club":     (2.6, -1.6, 0.2, 1.2, 2.2, -6.5, -0.4),
    }
    t = targets.get(genre, targets["edm"])
    b = m["bands_db"]
    lufs_gap = t[5] - m["lufs_integrated"]
    return {
        "plugin": "HypnoMaster",
        "genre": genre,
        "eq_low_65hz_db": _clamp(t[0] - b["low"] * 0.25, -4.0, 4.5),
        "eq_lmid_250hz_db": _clamp(t[1] - b["low_mid"] * 0.25, -4.0, 3.0),
        "eq_mid_1k2_db": _clamp(t[2] - b["mid"] * 0.20, -3.0, 3.0),
        "eq_pres_4k5_db": _clamp(t[3] - b["presence"] * 0.22, -3.0, 3.5),
        "eq_air_11k_db": _clamp(t[4] - b["air"] * 0.22, -2.5, 4.0),
        "maximizer_threshold_db": _clamp(-lufs_gap * 0.85, -14.0, 0.0),
        "maximizer_ceiling_dbtp": t[6],
        "imager_low_width_pct": 45.0 if m["correlation"] < 0.6 else 75.0,
        "imager_high_width_pct": 128.0 if m["correlation"] > 0.4 else 105.0,
    }


def recommend_hypnochannel(m, genre: str):
    b = m["bands_db"]
    atk_adj = 14.0 if m["crest_db"] < 7.0 else (-10.0 if m["crest_db"] > 15.0 else 0.0)
    return {
        "plugin": "HypnoChannel",
        "genre": genre,
        "sculpt_amount_pct": 45.0,
        "eq_low_100hz_db": _clamp(1.2 - b["low"] * 0.22, -6.0, 6.0),
        "eq_lmid_400hz_db": _clamp(-1.8 - b["low_mid"] * 0.28, -6.0, 4.0),
        "eq_hmid_2k5_db": _clamp(1.2 - b["presence"] * 0.24, -5.0, 6.0),
        "eq_high_8k_db": _clamp(1.5 - b["air"] * 0.22, -5.0, 6.0),
        "transient_attack_pct": _clamp(12.0 + atk_adj, -40.0, 60.0),
        "comp_threshold_db": _clamp(m["lufs_integrated"] - 4.5, -34.0, -8.0),
        "comp_ratio": 3.0,
    }


def recommend_hypnovocal(m, genre: str):
    b = m["bands_db"]
    sib = m["sibilance_ratio"]
    ds_th = -28.0 if sib > 0.75 else (-19.0 if sib < 0.25 else -24.0)
    ds_dep = 70.0 if sib > 0.75 else (35.0 if sib < 0.25 else 55.0)
    return {
        "plugin": "HypnoVocal",
        "genre": genre,
        "hpf_hz": 95.0,
        "deesser_thresh_db": ds_th,
        "deesser_depth_pct": ds_dep,
        "eq_mud_380hz_db": _clamp(-2.5 - b["low_mid"] * 0.25, -7.0, 3.0),
        "eq_pres_3k2_db": _clamp(2.4 - b["presence"] * 0.20, -4.0, 6.0),
        "eq_air_10k_db": _clamp(3.2 - b["air"] * 0.22, -4.0, 6.5),
        "fet_thresh_db": _clamp(m["lufs_integrated"] - 2.5, -32.0, -8.0),
    }


def recommend_hypnobalance(m, genre: str):
    b = m["bands_db"]
    tilt = b["low"] - b["presence"]
    lufs = m["lufs_integrated"]
    if tilt > 6.0 and lufs > -8.5:
        curve, target_lufs = "Bass Heavy Club", -6.5
    elif tilt > 4.5:
        curve, target_lufs = "Hip-Hop / Trap", -8.5
    elif tilt > 2.5 and lufs > -9.5:
        curve, target_lufs = "Modern EDM / Dubstep", -7.5
    elif lufs < -13.0:
        curve, target_lufs = "Acoustic / Master", -14.0
    elif tilt < 0.0:
        curve, target_lufs = "Rock / Metal", -10.0
    else:
        curve, target_lufs = "Modern Pop", -9.0
    return {
        "plugin": "HypnoBalance",
        "genre": genre,
        "recommended_corridor": curve,
        "target_lufs": target_lufs,
        "phase_status": "SAFE" if m["correlation"] >= 0.3 else "CHECK MONO",
    }


def main():
    ap = argparse.ArgumentParser(description="HypnoRack non-LLM full-render audio scanner")
    ap.add_argument("wav", help="Path to WAV file to scan")
    ap.add_argument(
        "--plugin",
        choices=["hypnomaster", "hypnochannel", "hypnovocal", "hypnobalance"],
        default="hypnomaster",
    )
    ap.add_argument("--genre", choices=["edm", "pop", "hiphop", "warm", "acoustic", "club"], default="edm")
    ap.add_argument("--json", action="store_true", help="Output JSON only")
    args = ap.parse_args()

    metrics = analyze_render(args.wav)
    dispatch = {
        "hypnomaster": recommend_hypnomaster,
        "hypnochannel": recommend_hypnochannel,
        "hypnovocal": recommend_hypnovocal,
        "hypnobalance": recommend_hypnobalance,
    }
    rec = dispatch[args.plugin](metrics, args.genre)
    out = {"metrics": metrics, "recommendation": rec}
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print(f"=== HypnoRack Full-Render Scan ({args.wav}) ===")
        print(f"Duration: {metrics['duration_sec']}s @ {metrics['sample_rate']}Hz")
        print(f"LUFS: {metrics['lufs_integrated']} | True Peak: {metrics['true_peak_dbtp']} dBTP | Crest: {metrics['crest_db']} dB")
        print(f"Correlation: {metrics['correlation']} | Width: {metrics['stereo_width']} | Sibilance Ratio: {metrics['sibilance_ratio']}")
        print(f"Bands (rel dB): {metrics['bands_db']}")
        print(f"Recommended {rec['plugin']} ({rec['genre']}): {json.dumps(rec, indent=2)}")


if __name__ == "__main__":
    main()
