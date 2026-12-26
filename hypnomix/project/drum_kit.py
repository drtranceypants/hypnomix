"""Default drum kit assignment for imported MIDI drum tracks whose original kit cannot be loaded.

When `hypnomix import` or `hypnomix als2ardour` imports a MIDI drum track without a playable instrument,
this module copies the bundled free SoundFont kit (Clean Kit, synthesised by `hypnomix.app.daw_sounds`,
General MIDI drum notes mapped: kick 35/36, rim 37, snare 38/40, clap 39, hats 42/44/46, toms 41/43/45/47/48/50,
crash 49/57, ride 51/53/59, shaker 69/70/82) into the new session's `externals/` folder and attaches
`urn:ardour:a-fluidsynth` with a short label so the track plays right away and the user can swap it in Devices.

If the default kit cannot be generated or loaded, callers fall back to the silent-with-label behaviour and
record why in the track comment and `IMPORT-REPORT.md`.
"""
import functools
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

from hypnomix.core import netpath

DEFAULT_KIT_ID = "gen:kit:clean"
DEFAULT_KIT_REL = "externals/default-drum-kit.sf2"
DEFAULT_KIT_LABEL = "Default kit (the original kit could not be loaded)"
KIT_PLAYER_URI = "urn:ardour:a-fluidsynth"
SFIZZ_URI = "http://sfztools.github.io/sfizz"
SFIZZ_PROP_URI = "http://sfztools.github.io/sfizz:sfzfile"
DEFAULT_STATE_DIR = "state1"

DRUM_RE = re.compile(
    r"(^|[^a-z])(drums?|kit|kick|snare|hats?|hi-?hat|claps?|perc(ussion)?|toms?|cymbals?|beat|808|909)([^a-z]|$)",
    re.I,
)


def _device_names(tr):
    names = []
    for key in ("plugins", "devices"):
        for item in tr.get(key) or ():
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict):
                for field in ("name", "type", "title"):
                    val = item.get(field)
                    if isinstance(val, str):
                        names.append(val)
    return names


def _uses_drum_channel(tr):
    for m in tr.get("midi") or ():
        if isinstance(m, dict):
            if 9 in (m.get("channels") or ()):
                return True
            for n in m.get("notes") or ():
                if isinstance(n, dict) and n.get("channel") == 9:
                    return True
    return False


def is_drum_track(tr):
    """True when `tr` is an imported MIDI track that represents drums and has no carried instrument."""
    if not isinstance(tr, dict) or tr.get("kind") != "midi":
        return False
    if tr.get("instrument"):
        return False
    if DRUM_RE.search(tr.get("name") or ""):
        return True
    if any(DRUM_RE.search(n) for n in _device_names(tr)):
        return True
    return _uses_drum_channel(tr)


def _el_val(el, path, default=None):
    node = el.find(path) if el is not None else None
    if node is None:
        return default
    man = node.find("./Manual")
    val = man.get("Value") if man is not None and man.get("Value") is not None else node.get("Value")
    return default if val is None else val


def _el_float(el, path, default):
    try:
        v = float(_el_val(el, path, default))
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def _el_int(el, path, default=None):
    try:
        v = int(round(float(_el_val(el, path))))
        return v
    except (TypeError, ValueError):
        return default


def _el_bool(el, path, default=True):
    v = _el_val(el, path, None)
    return default if v is None else str(v).strip().lower() == "true"


def _probe_sr_ffprobe(path):
    from hypnomix.core import tools
    try:
        sr = tools.media_info(path, timeout=10)["sample_rate"]
    except Exception:
        return None
    return sr if sr and 4000 <= sr <= 384000 else None


def _resample_f32(mono, src_sr, dst_sr):
    import numpy as np
    if len(mono) <= 1 or abs(float(src_sr) - float(dst_sr)) < 1e-3:
        return mono.astype(np.float32, copy=False)
    try:
        from scipy.signal import resample_poly
        r = Fraction(int(round(dst_sr)), max(1, int(round(src_sr)))).limit_denominator(2000)
        return resample_poly(mono, r.numerator, r.denominator).astype(np.float32)
    except Exception:
        n_out = max(1, int(round(len(mono) * float(dst_sr) / float(src_sr))))
        xp = np.linspace(0.0, len(mono) - 1, len(mono), dtype=np.float64)
        xq = np.linspace(0.0, len(mono) - 1, n_out, dtype=np.float64)
        return np.interp(xq, xp, mono).astype(np.float32)


def sfizz_available() -> bool:
    """True when the sfizz LV2 sampler bundle is available to the active engine (or forced via env)."""
    override = os.environ.get("HYPNOMIX_SFIZZ_AVAILABLE")
    if override is not None:
        v = override.strip().lower()
        if v in ("1", "true", "yes", "on"):
            return True
        if v in ("0", "false", "no", "off"):
            return False
    cands = []
    # Check the active engine first so stale/hidden backup engine folders never cause a false positive.
    active_engines = []
    for env_key in ("HYPNOMIX_ENGINE", "HYPNOMIX_LIVE_ENGINE"):
        ev = os.environ.get(env_key)
        if ev:
            active_engines.append(Path(ev).expanduser())
    if not active_engines:
        try:
            from hypnomix.app import daw as _daw
            eng = _daw.find_engine()
            if eng is not None:
                active_engines.append(Path(eng))
        except Exception:
            pass
    if active_engines:
        for ep in active_engines:
            cands.append(ep.parent.parent / "lib" / "LV2" / "sfizz.lv2")
            cands.append(ep.parent / "lib" / "LV2" / "sfizz.lv2")
    else:
        hm_home = os.environ.get("HYPNOMIX_HOME")
        home_base = Path(hm_home).expanduser() if hm_home else (Path.home() / ".hypnomix")
        engine_dir = home_base / "engine"
        cands.append(engine_dir / "lib" / "LV2" / "sfizz.lv2")
        try:
            if engine_dir.is_dir():
                for sub in sorted(engine_dir.iterdir()):
                    if sub.is_dir() and not sub.name.startswith("."):
                        cands.append(sub / "lib" / "LV2" / "sfizz.lv2")
        except OSError:
            pass
    for entry in (os.environ.get("LV2_PATH") or "").split(os.pathsep):
        if entry.strip():
            cands.append(Path(entry.strip()).expanduser() / "sfizz.lv2")
    cands.extend([
        Path("/Library/Audio/Plug-Ins/LV2/sfizz.lv2"),
        Path.home() / "Library/Audio/Plug-Ins/LV2/sfizz.lv2",
        Path("/usr/lib/lv2/sfizz.lv2"),
        Path("/usr/local/lib/lv2/sfizz.lv2"),
        Path.home() / ".lv2/sfizz.lv2",
        Path("C:/Program Files/Common Files/LV2/sfizz.lv2"),
    ])
    for cand in cands:
        try:
            if cand.is_dir():
                return True
        except OSError:
            continue
    return False


def _decode_audio_raw(path, target_sr, stereo=False):
    """Decode an audio file into `(data, native_sr)` using soundfile, ffmpeg, or macOS afconvert."""
    import numpy as np
    try:
        import soundfile as sf
        raw, sr = sf.read(str(path), dtype="float32", always_2d=True)
        if len(raw) > 0 and sr:
            data = (raw[:, :2] if raw.shape[1] > 2 else raw) if stereo else raw.mean(axis=1)
            return data, sr
    except Exception:
        pass

    ff = shutil.which("ffmpeg")
    if ff:
        native_sr = _probe_sr_ffprobe(path)
        ch = 2 if stereo else 1
        try:
            cmd = [ff, "-v", "error", "-i", str(path), "-t", "12", "-ac", str(ch)]
            if native_sr is None:
                cmd += ["-ar", str(target_sr)]
                sr = int(target_sr)
            else:
                sr = native_sr
            cmd += ["-f", "f32le", "pipe:1"]
            proc = subprocess.run(cmd, check=True, capture_output=True, timeout=15)
            if proc.stdout:
                arr = np.frombuffer(proc.stdout, dtype="<f4")
                if stereo:
                    n_frames = len(arr) // 2
                    if n_frames > 0:
                        return arr[: n_frames * 2].reshape(n_frames, 2).copy(), sr
                elif len(arr) > 0:
                    return arr.copy(), sr
        except Exception:
            pass

    if sys.platform == "darwin" and Path("/usr/bin/afconvert").is_file() and not _is_encrypted_aifc(path):
        tmp_wav = None
        try:
            import soundfile as sf
            with tempfile.NamedTemporaryFile(mode="wb", prefix="hypnomix-work-", suffix=".wav", delete=False) as tf:
                tmp_wav = Path(tf.name)
            subprocess.run(
                ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEF32", str(path), str(tmp_wav)],
                check=True, capture_output=True, timeout=15,
            )
            raw, sr = sf.read(str(tmp_wav), dtype="float32", always_2d=True)
            if len(raw) > 0 and sr:
                data = (raw[:, :2] if raw.shape[1] > 2 else raw) if stereo else raw.mean(axis=1)
                return data, sr
        except Exception:
            pass
        finally:
            if tmp_wav is not None:
                try:
                    tmp_wav.unlink(missing_ok=True)
                except OSError:
                    pass
    return None, None


def _slice_resample_f32(data, sr, target_sr, sample_start=None, sample_end=None, transpose_semi=0.0):
    """Slice `data` (1D mono or 2D `(frames, ch)`) at native `sr`, apply 3 ms crop fade, pitch-shift & resample."""
    import numpy as np
    max_frames = int(target_sr * 8)
    n_native = len(data)
    s0 = max(0, min(n_native, int(sample_start or 0))) if sample_start is not None else 0
    if sample_end is not None and int(sample_end) > 0:
        s1 = max(s0, min(n_native, int(sample_end)))
        cropped_early = s1 < n_native - 4
    else:
        s1 = n_native
        cropped_early = False
    if s0 > 0 or s1 < n_native:
        data = data[s0:s1].copy()
    if len(data) == 0:
        return None
    if cropped_early:
        fade_n = min(len(data), max(1, int(round(0.003 * float(sr)))))
        if fade_n > 1:
            fade = np.linspace(1.0, 0.0, fade_n, dtype=np.float32)
            if data.ndim == 1:
                data[-fade_n:] *= fade
            else:
                data[-fade_n:, :] *= fade[:, None]

    ratio = 2.0 ** (float(transpose_semi) / 12.0) if abs(float(transpose_semi)) > 1e-4 else 1.0
    eff_src_sr = float(sr) * ratio
    if abs(eff_src_sr - float(target_sr)) > 1e-3:
        if data.ndim == 1:
            data = _resample_f32(data, eff_src_sr, float(target_sr))
        else:
            chans = [_resample_f32(data[:, ch], eff_src_sr, float(target_sr)) for ch in range(data.shape[1])]
            n_out = min(len(c) for c in chans)
            data = np.stack([c[:n_out] for c in chans], axis=1)
    return np.clip(data[:max_frames], -1.0, 1.0).astype(np.float32, copy=False)


def _decode_sample_mono_f32(path, target_sr, sample_start=None, sample_end=None, transpose_semi=0.0):
    """Decode audio file to mono float32 at `target_sr` Hz (max 8 s), slicing at native sample rate and
    applying a smooth 3 ms fade-out when cropped early, then resampling & pitch-shifting."""
    data, sr = _decode_audio_raw(path, target_sr, stereo=False)
    if data is None or sr is None or len(data) == 0:
        return None
    return _slice_resample_f32(data, sr, target_sr, sample_start, sample_end, transpose_semi)


def _decode_sample_stereo_f32(path, target_sr, sample_start=None, sample_end=None, transpose_semi=0.0):
    """Decode audio file to `(frames, channels)` float32 (1 or 2 channels) at `target_sr` Hz (max 8 s),
    slicing at native sample rate with a 3 ms fade-out when cropped early, then resampling & pitch-shifting."""
    data, sr = _decode_audio_raw(path, target_sr, stereo=True)
    if data is None or sr is None or len(data) == 0:
        return None
    return _slice_resample_f32(data, sr, target_sr, sample_start, sample_end, transpose_semi)


def _simpler_gain_and_pan(sampler_el, msp_el, branch_el):
    """Return (linear_gain, pan) for a DrumBranch or Simpler/Sampler pad."""
    # Branch mixer volume (linear) & pan (-1..1)
    mx = branch_el.find("./MixerDevice") if branch_el is not None else None
    if mx is None and branch_el is not None:
        mx = branch_el.find("./DeviceChain/Mixer")
    br_vol = max(0.0, _el_float(mx, "./Volume", 1.0)) if mx is not None else 1.0
    br_pan = _el_float(mx, "./Panorama", _el_float(mx, "./Pan", 0.0)) if mx is not None else 0.0

    # MultiSamplePart volume (linear) & pan (-1..1)
    msp_vol = max(0.0, _el_float(msp_el, "./Volume", 1.0)) if msp_el is not None else 1.0
    msp_pan = _el_float(msp_el, "./Panorama", _el_float(msp_el, "./Pan", 0.0)) if msp_el is not None else 0.0

    # OriginalSimpler/VolumeAndPan/Volume: in Live 11/12 stored in dB with -12.0 dB unity headroom
    vp = sampler_el.find("./VolumeAndPan") if sampler_el is not None else None
    vol_node = vp.find("./Volume") if vp is not None else (sampler_el.find("./Volume") if sampler_el is not None else None)
    if vol_node is not None:
        vol_val = _el_float(vol_node, ".", -12.0)
        rng_min = _el_float(vol_node, "./MidiControllerRange/Min", None)
        is_db = (rng_min is not None and rng_min < 0.0) or vol_val <= 0.0
        if is_db:
            simp_gain = 0.0 if vol_val <= -69.5 else 10.0 ** ((vol_val + 12.0) / 20.0)
        else:
            simp_gain = max(0.0, vol_val)
    else:
        simp_gain = 1.0
    simp_pan = _el_float(vp, "./Panorama", _el_float(vp, "./Pan", 0.0)) if vp is not None else 0.0

    total_gain = min(4.0, max(0.0, br_vol * msp_vol * simp_gain))
    total_pan = min(1.0, max(-1.0, br_pan + msp_pan + simp_pan))
    return total_gain, total_pan


def _is_branch_muted(branch_el):
    """True when a DrumBranch chain or its instrument device is switched off / muted."""
    mx = branch_el.find("./MixerDevice")
    if mx is not None and not _el_bool(mx, "./Speaker", True):
        return True
    dmx = branch_el.find("./DeviceChain/Mixer")
    if dmx is not None and not _el_bool(dmx, "./Speaker", True):
        return True
    has_sampler = False
    for tag in ("OriginalSimpler", "MultiSampler", "InstrumentImpulse"):
        dev = branch_el.find(f".//{tag}")
        if dev is not None:
            has_sampler = True
            if not _el_bool(dev, "./On", True):
                return True
    if not has_sampler:
        synths = [el for el in branch_el.iter() if el.tag in STOCK_SYNTH_TAGS]
        if synths and all(not _el_bool(s, "./On", True) for s in synths):
            return True
    return False


def _branch_pad_name(br, msp_el=None, fallback_path=""):
    """Resolve Live 11/12 DrumBranch pad name in priority order."""
    for cand in (
        _el_val(br, "./Name/UserName", ""),
        _el_val(br, "./Name/EffectiveName", ""),
        _el_val(br, "./Name", ""),
        _el_val(msp_el, "./Name", "") if msp_el is not None else "",
    ):
        s = str(cand or "").strip()
        if s:
            return s
    return Path(fallback_path).stem if fallback_path else ""


def _file_ref_paths(fr):
    if fr is None:
        return "", ""
    p_el = fr.find("./Path")
    r_el = fr.find("./RelativePath")
    abs_p = (p_el.get("Value") or "").strip() if p_el is not None else ""
    rel_p = (r_el.get("Value") or "").strip() if r_el is not None else ""
    return abs_p, rel_p


def _extract_simpler_settings(sampler_el, msp_el=None):
    """Extract Simpler filter, amplitude envelope, and fade parameters."""
    if sampler_el is None:
        return {}
    filt_el = (
        sampler_el.find("./SimplerFilter")
        or sampler_el.find("./Filter")
        or sampler_el.find("./Globals/Filter")
        or sampler_el.find(".//SimplerFilter")
    )
    if filt_el is not None:
        filter_on = _el_bool(filt_el, "./IsOn", _el_bool(filt_el, "./On", False))
        filter_type = _el_int(filt_el, "./Type", 0) or 0
        filter_freq = _el_float(filt_el, "./Freq", 20000.0)
        filter_res = _el_float(filt_el, "./Res", 0.0)
    else:
        filter_on, filter_type, filter_freq, filter_res = False, 0, 20000.0, 0.0

    env_el = (
        sampler_el.find("./VolumeAndPan/Envelope")
        or sampler_el.find("./AmplitudeEnvelope")
        or sampler_el.find("./SimplerEnvelope")
        or sampler_el.find("./VolumeAndPan/VolumeEnvelope")
    )
    if env_el is not None:
        attack_ms = max(0.0, _el_float(env_el, "./AttackTime", _el_float(env_el, "./Attack", 0.0)))
        decay_ms = max(0.0, _el_float(env_el, "./DecayTime", _el_float(env_el, "./Decay", 0.0)))
        sus_raw = _el_float(env_el, "./SustainLevel", _el_float(env_el, "./Sustain", 1.0))
        sustain_lvl = (0.0 if sus_raw <= -69.5 else 10.0 ** (sus_raw / 20.0)) if sus_raw < 0.0 else min(1.0, max(0.0, sus_raw))
        release_ms = max(0.0, _el_float(env_el, "./ReleaseTime", _el_float(env_el, "./Release", 50.0)))
    else:
        attack_ms, decay_ms, sustain_lvl, release_ms = 0.0, 0.0, 1.0, 50.0

    fade_in = _el_int(msp_el, "./FadeIn", None) if msp_el is not None else None
    if fade_in is None:
        fade_in = _el_int(sampler_el, "./Globals/FadeIn", 0)
    fade_out = _el_int(msp_el, "./FadeOut", None) if msp_el is not None else None
    if fade_out is None:
        fade_out = _el_int(sampler_el, "./Globals/FadeOut", 0)

    return {
        "filter_on": bool(filter_on),
        "filter_type": int(filter_type),
        "filter_freq": float(filter_freq),
        "filter_res": float(filter_res),
        "attack_ms": float(attack_ms),
        "decay_ms": float(decay_ms),
        "sustain_lvl": float(sustain_lvl),
        "release_ms": float(release_ms),
        "fade_in_samples": max(0, int(fade_in or 0)),
        "fade_out_samples": max(0, int(fade_out or 0)),
    }


def _lin_db(val, floor=-24.0):
    if val <= 1e-4:
        return floor
    return max(floor, min(24.0, 20.0 * math.log10(val)))


def _extract_branch_fx(branch_el):
    """Extract active per-pad audio effects from a DrumBranch in chain order."""
    if branch_el is None:
        return []
    skip_tags = {"OriginalSimpler", "MultiSampler", "InstrumentImpulse", *STOCK_SYNTH_TAGS}
    raw_devs = []
    for pth in ("./DeviceChain/MidiToAudioDeviceChain/Devices", "./DeviceChain/AudioToAudioDeviceChain/Devices"):
        c = branch_el.find(pth)
        if c is not None:
            raw_devs.extend(list(c))
    if not raw_devs:
        raw_devs = [d for d in branch_el.findall(".//Devices/*") if d.tag not in skip_tags]

    out = []

    def _visit(devs):
        for d in devs:
            if d.tag in skip_tags or not _el_bool(d, "./On", True):
                continue
            if d.tag == "AudioEffectGroupDevice":
                for sub_br in d.findall("./Branches/AudioEffectBranch"):
                    mx = sub_br.find("./MixerDevice")
                    if mx is not None and not _el_bool(mx, "./Speaker", True):
                        continue
                    sub_devs = sub_br.find("./DeviceChain/AudioToAudioDeviceChain/Devices")
                    if sub_devs is not None:
                        _visit(list(sub_devs))
                continue
            if d.tag == "Reverb":
                dw = _el_float(d, "./DryWet", -1.0)
                if dw < 0.0:
                    dw = _el_float(d, "./MixDirect", 0.35)
                out.append({
                    "kind": "reverb",
                    "decay_ms": max(100.0, _el_float(d, "./DecayTime", 1200.0)),
                    "dry_wet": min(1.0, max(0.0, dw)),
                    "room_size": max(10.0, _el_float(d, "./RoomSize", 100.0)),
                    "predelay_ms": max(0.0, _el_float(d, "./PreDelay", 5.0)),
                })
            elif d.tag == "Hybrid":
                out.append({
                    "kind": "reverb",
                    "decay_ms": max(100.0, _el_float(d, "./Algorithm_Decay", 1.5) * 1000.0),
                    "dry_wet": min(1.0, max(0.0, _el_float(d, "./DryWet", 0.35))),
                    "room_size": max(10.0, _el_float(d, "./Algorithm_Size", 0.5) * 150.0),
                    "predelay_ms": max(0.0, _el_float(d, "./PreDelay_Time", 0.005) * 1000.0),
                })
            elif d.tag in ("Flanger", "PhaserNew", "Chorus2", "Chorus", "Phaser"):
                rate = _el_float(
                    d, "./Modulation_Frequency",
                    _el_float(d, "./Rate", _el_float(d, "./LfoFrequency", _el_float(d, "./ModFreq", 0.6))),
                )
                amt = _el_float(d, "./Modulation_Amount", _el_float(d, "./Amount", _el_float(d, "./LfoAmount", 0.5)))
                if amt > 1.5:
                    amt = amt / 20.0
                fb = _el_float(d, "./Feedback", 0.25)
                dw = _el_float(d, "./DryWet", 0.4)
                dly = _el_float(d, "./FlangerDelayTime", 0.003)
                dly_ms = dly * 1000.0 if dly < 0.2 else dly
                out.append({
                    "kind": "flanger",
                    "dry_wet": min(1.0, max(0.0, dw)),
                    "rate": max(0.05, min(15.0, rate)),
                    "amount": min(1.0, max(0.0, amt)),
                    "feedback": max(-0.85, min(0.85, fb)),
                    "delay_ms": max(0.5, min(15.0, dly_ms)),
                })
            elif d.tag == "FilterEQ3":
                low_on = _el_bool(d, "./LowOn", True)
                mid_on = _el_bool(d, "./MidOn", True)
                hi_on = _el_bool(d, "./HighOn", True)
                out.append({
                    "kind": "eq3",
                    "freq_lo": max(30.0, min(5000.0, _el_float(d, "./FreqLo", 250.0))),
                    "freq_hi": max(200.0, min(18000.0, _el_float(d, "./FreqHi", 2500.0))),
                    "gain_lo": -24.0 if not low_on else _lin_db(_el_float(d, "./GainLo", 1.0)),
                    "gain_mid": -24.0 if not mid_on else _lin_db(_el_float(d, "./GainMid", 1.0)),
                    "gain_hi": -24.0 if not hi_on else _lin_db(_el_float(d, "./GainHi", 1.0)),
                    "low_on": low_on,
                    "mid_on": mid_on,
                    "high_on": hi_on,
                })
            elif d.tag == "Eq8":
                scale = _el_float(d, "./Scale", 1.0)
                bands = []
                for i in range(8):
                    b = d.find(f"./Bands.{i}/ParameterA")
                    if b is not None and _el_bool(b, "./IsOn", False):
                        bands.append({
                            "mode": _el_int(b, "./Mode", 3) or 3,
                            "freq": _el_float(b, "./Freq", 1000.0),
                            "gain": _el_float(b, "./Gain", 0.0) * scale,
                            "q": max(0.1, _el_float(b, "./Q", 0.71)),
                        })
                if bands or abs(_el_float(d, "./GlobalGain", 0.0)) > 0.05:
                    out.append({"kind": "eq8", "bands": bands, "global_gain": _el_float(d, "./GlobalGain", 0.0)})
            elif d.tag == "ChannelEq":
                out.append({
                    "kind": "channel_eq",
                    "hp": _el_bool(d, "./HighpassOn", False),
                    "low_db": _lin_db(_el_float(d, "./LowShelfGain", 1.0)),
                    "mid_db": _lin_db(_el_float(d, "./MidGain", 1.0)),
                    "mid_hz": _el_float(d, "./MidFrequency", 1500.0),
                    "hi_db": _lin_db(_el_float(d, "./HighShelfGain", 1.0)),
                    "gain_db": _lin_db(_el_float(d, "./Gain", 1.0)),
                })
            elif d.tag in ("Delay", "Echo", "FilterDelay"):
                if d.tag == "Delay":
                    sync = _el_bool(d, "./DelayLine_SyncL", True)
                    if sync:
                        s16 = _el_int(d, "./DelayLine_SyncedSixteenthL", 2) or 2
                        beats_map = {0: 0.25, 1: 0.5, 2: 0.75, 3: 1.0, 4: 1.25, 5: 1.5, 6: 2.0, 7: 4.0}
                        time_ms = beats_map.get(s16, 0.75) * 500.0
                    else:
                        time_ms = _el_float(d, "./DelayLine_TimeL", 0.16) * 1000.0
                    lpf = _el_float(d, "./Filter_Frequency", 8000.0) if _el_bool(d, "./Filter_On", False) else 18000.0
                elif d.tag == "Echo":
                    time_ms = _el_float(d, "./Delay_TimeL", 0.125) * 1000.0 if not _el_bool(d, "./Delay_SyncL", True) else 250.0
                    lpf = _el_float(d, "./Filter_LowPassFrequency", 8000.0) if _el_bool(d, "./Filter_On", True) else 18000.0
                else:
                    time_ms = _el_float(d, "./DelayTime2", 160.0)
                    lpf = _el_float(d, "./MidFreq2", 6000.0)
                out.append({
                    "kind": "delay",
                    "dry_wet": min(1.0, max(0.0, _el_float(d, "./DryWet", 0.3))),
                    "feedback": min(0.88, max(0.0, _el_float(d, "./Feedback", _el_float(d, "./Feedback2", 0.25)))),
                    "time_ms": max(10.0, min(1000.0, time_ms)),
                    "lpf": max(150.0, min(18000.0, lpf)),
                })
            elif d.tag in ("Tube", "Saturator", "Overdrive", "DrumBuss"):
                if d.tag == "Overdrive":
                    drive_db = _el_float(d, "./Drive", 30.0) * 0.2
                    dw = _el_float(d, "./DryWet", 50.0) / 100.0
                elif d.tag == "DrumBuss":
                    drive_db = _el_float(d, "./DriveAmount", 0.3) * 16.0
                    dw = _el_float(d, "./DryWet", 1.0)
                else:
                    drive_db = _el_float(d, "./PreDrive", 3.0)
                    dw = _el_float(d, "./DryWet", 1.0)
                out.append({"kind": "saturator", "drive_db": drive_db, "dry_wet": min(1.0, max(0.0, dw))})
            elif d.tag in ("Redux", "Redux2"):
                out.append({
                    "kind": "redux",
                    "bits": max(2.0, min(16.0, _el_float(d, "./BitDepth", 12.0))),
                    "dry_wet": min(1.0, max(0.0, _el_float(d, "./DryWet", 1.0))),
                })

    _visit(raw_devs)
    return out


def extract_ableton_drum_pads(track_el, include_synth_pads=False):
    """Extract [(midi_note, abs_path, rel_path, name, meta)] from a MidiTrack's DrumGroupDevice, if any.
    Skips muted DrumBranch chains and records trim, transpose, gain, pan, choke group, filter, envelope,
    velocity layers, and active per-pad audio effects."""
    if track_el is None:
        return []
    dg = track_el.find(".//DrumGroupDevice")
    if dg is None:
        return []
    pads = []
    seen = set()
    for br in dg.findall("./Branches/DrumBranch"):
        if _is_branch_muted(br):
            continue
        rec = br.find("./BranchInfo/ReceivingNote")
        if rec is None or rec.get("Value") is None:
            continue
        try:
            midi_note = 128 - int(rec.get("Value"))
        except (TypeError, ValueError):
            continue
        if not (0 <= midi_note <= 127) or midi_note in seen:
            continue
        choke = _el_int(br, "./BranchInfo/ChokeGroup", 0) or 0
        choke = max(0, min(16, int(choke)))
        pad_fx = _extract_branch_fx(br)

        sampler_el = br.find(".//OriginalSimpler")
        if sampler_el is None:
            sampler_el = br.find(".//MultiSampler")
        if sampler_el is None:
            sampler_el = br.find(".//InstrumentImpulse")

        if sampler_el is None:
            if include_synth_pads:
                synth_tag = next(
                    (el.tag for el in br.iter() if el.tag in STOCK_SYNTH_TAGS and _el_bool(el, "./On", True)),
                    None,
                )
                if synth_tag is not None:
                    nm = _branch_pad_name(br) or f"Pad {midi_note}"
                    gain, pan = _simpler_gain_and_pan(None, None, br)
                    meta = {
                        "synth_pad": True,
                        "synth_tag": synth_tag,
                        "choke_group": choke,
                        "gain": gain,
                        "pan": pan,
                        "transpose_semi": 0.0,
                        "transpose_cents": 0.0,
                        "pad_fx": pad_fx,
                        "bit_12": bool(re.search(r"12[\s-]*bit", nm, re.I)),
                    }
                    seen.add(midi_note)
                    pads.append((midi_note, "", "", nm, meta))
            continue

        parts = []
        first_msp = None
        for msp in sampler_el.findall(".//MultiSamplePart"):
            fr = msp.find(".//SampleRef/FileRef")
            abs_p, rel_p = _file_ref_paths(fr)
            if not abs_p and not rel_p:
                continue
            if first_msp is None:
                first_msp = msp
            vlo = _el_int(msp, "./VelocityRange/Min", 1)
            vhi = _el_int(msp, "./VelocityRange/Max", 127)
            vlo = max(1, min(127, 1 if vlo is None else vlo))
            vhi = max(1, min(127, 127 if vhi is None else vhi))
            if vlo > vhi:
                vlo, vhi = vhi, vlo
            ss = _el_int(msp, "./SampleStart", None)
            se = _el_int(msp, "./SampleEnd", None)
            tf = (int(se) - int(ss or 0)) if (se is not None and int(se) > int(ss or 0)) else None
            p_gain, p_pan = _simpler_gain_and_pan(sampler_el, msp, br)
            parts.append({
                "abs_p": abs_p,
                "rel_p": rel_p,
                "name": str(_el_val(msp, "./Name", "") or "").strip() or Path(abs_p or rel_p).stem,
                "vel_lo": vlo,
                "vel_hi": vhi,
                "sample_start": ss,
                "sample_end": se,
                "target_frames": tf,
                "gain": p_gain,
                "pan": p_pan,
            })

        if not parts:
            fr = sampler_el.find(".//SampleRef/FileRef")
            abs_p, rel_p = _file_ref_paths(fr)
            if not abs_p and not rel_p:
                continue
            p_gain, p_pan = _simpler_gain_and_pan(sampler_el, None, br)
            parts.append({
                "abs_p": abs_p,
                "rel_p": rel_p,
                "name": Path(abs_p or rel_p).stem,
                "vel_lo": 1,
                "vel_hi": 127,
                "sample_start": None,
                "sample_end": None,
                "target_frames": None,
                "gain": p_gain,
                "pan": p_pan,
            })

        p0 = parts[0]
        abs_p, rel_p = p0["abs_p"], p0["rel_p"]
        nm = _branch_pad_name(br, first_msp, abs_p or rel_p)
        semi = _el_float(sampler_el, ".//TransposeKey", 0.0)
        cents = _el_float(sampler_el, ".//TransposeFine", 0.0)
        simp = _extract_simpler_settings(sampler_el, first_msp)
        meta = {
            "sample_start": p0["sample_start"],
            "sample_end": p0["sample_end"],
            "target_frames": p0["target_frames"],
            "transpose_semi": semi,
            "transpose_cents": cents,
            "gain": p0["gain"],
            "pan": p0["pan"],
            "choke_group": choke,
            "parts": parts,
            "pad_fx": pad_fx,
            "bit_12": bool(re.search(r"12[\s-]*bit", f"{nm} {Path(abs_p or rel_p).stem}", re.I)),
            **simp,
        }
        seen.add(midi_note)
        pads.append((midi_note, abs_p, rel_p, nm, meta))
    return pads


@functools.lru_cache(maxsize=8)
def _library_roots(home_str, userprofile_str):
    """Cached list of standard Live User Library, Factory Packs (each pack subfolder), and Core Library roots."""
    roots = []
    home = Path(home_str)
    mac_base = home / "Music" / "Ableton"
    candidates = [mac_base / "User Library"]
    fp_mac = mac_base / "Factory Packs"
    if fp_mac.is_dir():
        try:
            for sub in sorted(fp_mac.iterdir()):
                if sub.is_dir():
                    candidates.append(sub)
        except OSError:
            pass
    if userprofile_str:
        win_base = Path(userprofile_str) / "Documents" / "Ableton"
        candidates.append(win_base / "User Library")
        fp_win = win_base / "Factory Packs"
        if fp_win.is_dir():
            try:
                for sub in sorted(fp_win.iterdir()):
                    if sub.is_dir():
                        candidates.append(sub)
            except OSError:
                pass
    if sys.platform == "darwin":
        try:
            for app in sorted(Path("/Applications").glob("Ableton Live*.app"))[:4]:
                core = app / "Contents" / "App-Resources" / "Core Library"
                if core.is_dir():
                    candidates.append(core)
        except OSError:
            pass
    out = []
    seen = set()
    for p in candidates:
        try:
            if p.is_dir():
                s = str(p)
                if s not in seen:
                    seen.add(s)
                    out.append(p)
        except OSError:
            continue
    return tuple(out)


def _local_pad_candidates(als_dir, norm_abs, norm_rel):
    """Collect project-local sample candidates (Collect All and Save / Imported / Processed / Recorded) first."""
    base = Path(als_dir)
    cands = []
    if norm_rel and not netpath.elsewhere(norm_rel, base) and not norm_rel.startswith("/"):
        cands.append(base / norm_rel)
        if norm_rel.startswith("Samples/"):
            sub_rel = norm_rel[len("Samples/"):]
            cands.append(base / "Samples" / sub_rel)
            cands.append(base / "Samples" / "Imported" / sub_rel)
        else:
            cands.append(base / "Samples" / norm_rel)
    fname = Path(norm_rel or norm_abs).name
    if fname:
        samples_dir = base / "Samples"
        for sub in (
            samples_dir / "Imported",
            samples_dir / "Processed" / "Collect",
            samples_dir / "Processed" / "Consolidate",
            samples_dir / "Processed" / "Crop",
            samples_dir / "Recorded",
            samples_dir,
        ):
            cands.append(sub / fname)
        for parent in (samples_dir / "Imported", samples_dir / "Processed"):
            try:
                if parent.is_dir():
                    for child in sorted(parent.iterdir())[:64]:
                        if child.is_dir():
                            cands.append(child / fname)
            except OSError:
                pass
    return cands


def _resolve_pad_path(abs_p, rel_p, als_dir=None):
    abs_far = netpath.elsewhere(abs_p, als_dir)
    rel_far = netpath.elsewhere(rel_p, als_dir)
    if abs_far:
        abs_p = str(netpath.local(abs_p, als_dir)) if als_dir is not None else ""
    if rel_far:
        rel_p = netpath.local(rel_p, als_dir).name if als_dir is not None else ""
    cands = []
    norm_abs = abs_p.replace("\\", "/") if abs_p else ""
    norm_rel = rel_p.replace("\\", "/") if rel_p else ""
    if als_dir is not None:
        cands.extend(_local_pad_candidates(als_dir, norm_abs, norm_rel))
    if abs_p:
        cands.append(Path(abs_p))
        for marker in ("/Music/Ableton/", "/Documents/Ableton/"):
            if marker in norm_abs:
                tail = norm_abs.split(marker, 1)[1]
                cands.append(Path.home() / "Music" / "Ableton" / tail)
                up = os.environ.get("USERPROFILE")
                if up:
                    cands.append(Path(up) / "Documents" / "Ableton" / tail)
    if norm_rel and not rel_far and not norm_rel.startswith("/"):
        for root in _library_roots(str(Path.home()), os.environ.get("USERPROFILE", "")):
            cands.append(root / norm_rel)
            if norm_rel.startswith("Samples/"):
                cands.append(root / "Samples" / norm_rel[len("Samples/"):])
    encrypted_fallback = None
    for c in cands:
        if netpath.elsewhere(c, als_dir):                        # another computer is never asked
            continue
        try:
            if c.is_file():
                if not _is_encrypted_aifc(c):
                    return c
                if encrypted_fallback is None:
                    encrypted_fallback = c
        except OSError:
            continue
    return encrypted_fallback


def _is_encrypted_aifc(path):
    """True when `path` is a proprietary `able`-compressed AIFC pack sample."""
    try:
        with open(path, "rb") as f:
            head = f.read(128)
        return head[:4] == b"FORM" and head[8:12] == b"AIFC" and b"able" in head[12:]
    except OSError:
        return False


def _biquad_coeffs(kind, sr, freq, q=0.7071, gain_db=0.0):
    """Return `(b, a)` normalized RBJ biquad coefficients for lowpass/highpass/bandpass/notch/lowshelf/highshelf/peaking."""
    freq = max(20.0, min(sr * 0.45, float(freq)))
    q = max(0.25, min(12.0, float(q)))
    w0 = 2.0 * math.pi * freq / float(sr)
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / (2.0 * q)
    if kind == "lowpass":
        b0, b1, b2 = (1.0 - cw) * 0.5, 1.0 - cw, (1.0 - cw) * 0.5
        a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    elif kind == "highpass":
        b0, b1, b2 = (1.0 + cw) * 0.5, -(1.0 + cw), (1.0 + cw) * 0.5
        a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    elif kind == "bandpass":
        b0, b1, b2 = alpha, 0.0, -alpha
        a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    elif kind == "notch":
        b0, b1, b2 = 1.0, -2.0 * cw, 1.0
        a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    else:
        A = 10.0 ** (float(gain_db) / 40.0)
        if kind == "peaking":
            b0, b1, b2 = 1.0 + alpha * A, -2.0 * cw, 1.0 - alpha * A
            a0, a1, a2 = 1.0 + alpha / A, -2.0 * cw, 1.0 - alpha / A
        elif kind == "lowshelf":
            sq = 2.0 * math.sqrt(A) * sw / (2.0 * max(0.4, q))
            b0 = A * ((A + 1.0) - (A - 1.0) * cw + sq)
            b1 = 2.0 * A * ((A - 1.0) - (A + 1.0) * cw)
            b2 = A * ((A + 1.0) - (A - 1.0) * cw - sq)
            a0 = (A + 1.0) + (A - 1.0) * cw + sq
            a1 = -2.0 * ((A - 1.0) + (A + 1.0) * cw)
            a2 = (A + 1.0) + (A - 1.0) * cw - sq
        else:  # highshelf
            sq = 2.0 * math.sqrt(A) * sw / (2.0 * max(0.4, q))
            b0 = A * ((A + 1.0) + (A - 1.0) * cw + sq)
            b1 = -2.0 * A * ((A - 1.0) + (A + 1.0) * cw)
            b2 = A * ((A + 1.0) + (A - 1.0) * cw - sq)
            a0 = (A + 1.0) - (A - 1.0) * cw + sq
            a1 = 2.0 * ((A - 1.0) - (A + 1.0) * cw)
            a2 = (A + 1.0) - (A - 1.0) * cw - sq
    return [b0 / a0, b1 / a0, b2 / a0], [1.0, a1 / a0, a2 / a0]


def _apply_biquad_stereo(y_st, sr, kind, freq, q=0.7071, gain_db=0.0):
    from scipy.signal import lfilter
    b, a = _biquad_coeffs(kind, sr, freq, q=q, gain_db=gain_db)
    out = lfilter(b, a, y_st, axis=0)
    return out


def _apply_pad_fx_stereo(y_st, sr, meta):
    """Apply Simpler fades/envelope/filter and per-pad audio FX to `(frames, 2)` float32 audio."""
    import numpy as np
    from scipy.signal import lfilter

    if y_st is None or len(y_st) == 0:
        return y_st
    y = np.asarray(y_st, dtype=np.float64)
    if y.ndim == 1:
        y = np.stack([y, y], axis=1)
    elif y.shape[1] == 1:
        y = np.repeat(y, 2, axis=1)
    else:
        y = y[:, :2].copy()
    if not meta:
        return np.clip(y, -1.0, 1.0).astype(np.float32)

    n = len(y)
    # 1. Fades & Simpler amplitude envelope
    fi = max(0, int(meta.get("fade_in_samples") or 0))
    att_n = int(round(max(0.0, float(meta.get("attack_ms") or 0.0)) * 0.001 * sr))
    in_n = min(n // 2, max(fi, att_n if att_n > int(0.0015 * sr) else 0))
    if in_n > 1:
        y[:in_n, :] *= np.linspace(0.0, 1.0, in_n)[:, None]

    sus = float(meta.get("sustain_lvl", 1.0) if meta.get("sustain_lvl") is not None else 1.0)
    dec_ms = float(meta.get("decay_ms") or 0.0)
    if sus < 0.95 and dec_ms > 2.0 and n > 32:
        t_arr = np.arange(n, dtype=np.float64) / float(sr)
        tau = max(0.005, dec_ms * 0.001)
        env = sus + (1.0 - sus) * np.exp(-t_arr / tau)
        y *= env[:, None]

    fo = max(0, int(meta.get("fade_out_samples") or 0))
    fo_n = min(n // 2, fo)
    if fo_n > 1:
        y[-fo_n:, :] *= np.linspace(1.0, 0.0, fo_n)[:, None]

    # 2. Simpler Filter
    if meta.get("filter_on"):
        f_hz = float(meta.get("filter_freq", 20000.0))
        if 20.0 <= f_hz < sr * 0.45:
            ftype_map = {0: "lowpass", 1: "highpass", 2: "bandpass", 3: "notch"}
            fkind = ftype_map.get(int(meta.get("filter_type", 0)), "lowpass")
            res = min(1.0, max(0.0, float(meta.get("filter_res", 0.0))))
            q = 0.7071 * (8.5 ** res)
            y = _apply_biquad_stereo(y, sr, fkind, f_hz, q=q)

    # 3. Per-pad FX chain
    pad_fx = list(meta.get("pad_fx") or ())
    has_redux = any(fx.get("kind") == "redux" for fx in pad_fx)
    if meta.get("bit_12") and not has_redux:
        pad_fx.append({"kind": "redux", "bits": 12.0, "dry_wet": 0.4, "warm": True})

    for fx in pad_fx:
        kind = fx.get("kind")
        if kind == "eq3":
            flo, fhi = float(fx.get("freq_lo", 250.0)), float(fx.get("freq_hi", 2500.0))
            if not fx.get("low_on", True):
                y = _apply_biquad_stereo(y, sr, "highpass", flo, q=0.7071)
            elif abs(float(fx.get("gain_lo", 0.0))) > 0.1:
                y = _apply_biquad_stereo(y, sr, "lowshelf", flo, q=0.7071, gain_db=float(fx["gain_lo"]))
            if not fx.get("mid_on", True):
                mid_fc = math.sqrt(max(30.0, flo) * max(flo * 1.2, fhi))
                y = _apply_biquad_stereo(y, sr, "peaking", mid_fc, q=1.0, gain_db=-18.0)
            elif abs(float(fx.get("gain_mid", 0.0))) > 0.1:
                mid_fc = math.sqrt(max(30.0, flo) * max(flo * 1.2, fhi))
                y = _apply_biquad_stereo(y, sr, "peaking", mid_fc, q=0.9, gain_db=float(fx["gain_mid"]))
            if not fx.get("high_on", True):
                y = _apply_biquad_stereo(y, sr, "lowpass", fhi, q=0.7071)
            elif abs(float(fx.get("gain_hi", 0.0))) > 0.1:
                y = _apply_biquad_stereo(y, sr, "highshelf", fhi, q=0.7071, gain_db=float(fx["gain_hi"]))

        elif kind == "eq8":
            for b in fx.get("bands", ()):
                m = int(b.get("mode", 3))
                hz, gn, q = float(b.get("freq", 1000.0)), float(b.get("gain", 0.0)), float(b.get("q", 0.71))
                if m in (0, 1):
                    y = _apply_biquad_stereo(y, sr, "highpass", hz, q=q)
                elif m == 6 or m == 7:
                    y = _apply_biquad_stereo(y, sr, "lowpass", hz, q=q)
                elif m == 2 and abs(gn) > 0.05:
                    y = _apply_biquad_stereo(y, sr, "lowshelf", hz, q=q, gain_db=gn)
                elif m == 5 and abs(gn) > 0.05:
                    y = _apply_biquad_stereo(y, sr, "highshelf", hz, q=q, gain_db=gn)
                elif m == 3 and abs(gn) > 0.05:
                    y = _apply_biquad_stereo(y, sr, "peaking", hz, q=q, gain_db=gn)
                elif m == 4:
                    y = _apply_biquad_stereo(y, sr, "notch", hz, q=q)
            gg = float(fx.get("global_gain", 0.0))
            if abs(gg) > 0.05:
                y *= 10.0 ** (gg / 20.0)

        elif kind == "channel_eq":
            if fx.get("hp"):
                y = _apply_biquad_stereo(y, sr, "highpass", 80.0, q=0.7071)
            if abs(float(fx.get("low_db", 0.0))) > 0.05:
                y = _apply_biquad_stereo(y, sr, "lowshelf", 100.0, q=0.7071, gain_db=float(fx["low_db"]))
            if abs(float(fx.get("mid_db", 0.0))) > 0.05:
                y = _apply_biquad_stereo(y, sr, "peaking", float(fx.get("mid_hz", 1500.0)), q=1.0, gain_db=float(fx["mid_db"]))
            if abs(float(fx.get("hi_db", 0.0))) > 0.05:
                y = _apply_biquad_stereo(y, sr, "highshelf", 4000.0, q=0.7071, gain_db=float(fx["hi_db"]))
            if abs(float(fx.get("gain_db", 0.0))) > 0.05:
                y *= 10.0 ** (float(fx["gain_db"]) / 20.0)

        elif kind == "saturator":
            dw = min(1.0, max(0.0, float(fx.get("dry_wet", 1.0))))
            drv = 10.0 ** (max(-12.0, min(24.0, float(fx.get("drive_db", 3.0)))) / 20.0)
            if dw > 0.01 and abs(drv - 1.0) > 0.02:
                wet = np.tanh(y * drv) / max(1e-4, math.tanh(drv))
                y = (1.0 - dw) * y + dw * wet

        elif kind == "redux":
            dw = min(1.0, max(0.0, float(fx.get("dry_wet", 1.0))))
            bits = max(2.0, min(16.0, float(fx.get("bits", 12.0))))
            if dw > 0.01 and bits < 15.5:
                levels = float(2 ** max(1, int(round(bits)) - 1))
                wet = np.round(y * levels) / levels
                if fx.get("warm"):
                    wet = _apply_biquad_stereo(np.tanh(wet * 1.15) / math.tanh(1.15), sr, "lowpass", 11500.0, q=0.7)
                y = (1.0 - dw) * y + dw * wet

        elif kind == "flanger":
            dw = min(1.0, max(0.0, float(fx.get("dry_wet", 0.4))))
            if dw > 0.01:
                nn = len(y)
                rate = float(fx.get("rate", 0.6))
                amt = float(fx.get("amount", 0.5))
                base_ms = max(1.0, min(6.0, float(fx.get("delay_ms", 2.5))))
                fb = max(-0.75, min(0.75, float(fx.get("feedback", 0.25))))
                t_arr = np.arange(nn, dtype=np.float64) / float(sr)
                idx = np.arange(nn, dtype=np.float64)
                wet = np.zeros_like(y)
                for ch, phase in ((0, 0.0), (1, math.pi * 0.5)):
                    mod_ms = base_ms + (1.5 * amt) * (0.5 + 0.5 * np.sin(2.0 * math.pi * rate * t_arr + phase))
                    d_idx = np.clip(idx - mod_ms * 0.001 * float(sr), 0.0, max(0, nn - 1))
                    tap1 = np.interp(d_idx, idx, y[:, ch])
                    tap2 = np.interp(np.clip(d_idx - base_ms * 0.001 * float(sr), 0.0, max(0, nn - 1)), idx, y[:, ch])
                    wet[:, ch] = tap1 + fb * 0.5 * tap2
                y = (1.0 - dw) * y + dw * wet

        elif kind == "delay":
            dw = min(1.0, max(0.0, float(fx.get("dry_wet", 0.3))))
            if dw > 0.01:
                fb = max(0.0, min(0.85, float(fx.get("feedback", 0.25))))
                d_samp = max(1, int(round(float(fx.get("time_ms", 180.0)) * 0.001 * float(sr))))
                tail = min(int(1.6 * sr), max(d_samp * 2, int(round(d_samp * (1.0 + 3.5 * fb)))))
                x_ext = np.vstack([y, np.zeros((tail, 2), dtype=np.float64)])
                lpf = float(fx.get("lpf", 8000.0))
                if lpf < sr * 0.44:
                    x_wet_in = _apply_biquad_stereo(x_ext, sr, "lowpass", lpf, q=0.7071)
                else:
                    x_wet_in = x_ext
                a_dly = np.zeros(d_samp + 1, dtype=np.float64)
                a_dly[0] = 1.0
                a_dly[d_samp] = -fb
                b_dly = np.zeros(d_samp + 1, dtype=np.float64)
                b_dly[d_samp] = 1.0
                wet = lfilter(b_dly, a_dly, x_wet_in, axis=0)
                wet[:, 1] = np.roll(wet[:, 1], min(len(wet) - 1, max(1, int(0.006 * sr))))
                y = (1.0 - dw) * x_ext + dw * wet

        elif kind == "reverb":
            dw = min(1.0, max(0.0, float(fx.get("dry_wet", 0.35))))
            if dw > 0.01:
                decay_s = max(0.15, min(3.5, float(fx.get("decay_ms", 1200.0)) * 0.001))
                room = max(0.3, min(2.0, float(fx.get("room_size", 100.0)) / 100.0))
                pre_s = max(0.0, min(0.15, float(fx.get("predelay_ms", 5.0)) * 0.001))
                tail = min(int(2.4 * sr), max(int(0.25 * sr), int(round(decay_s * 1.15 * sr))))
                x_ext = np.vstack([y, np.zeros((tail, 2), dtype=np.float64)])
                pre_n = int(round(pre_s * sr))
                if pre_n > 0 and pre_n < len(x_ext):
                    x_pre = np.vstack([np.zeros((pre_n, 2)), x_ext[:-pre_n]])
                else:
                    x_pre = x_ext
                comb_ms_l = (29.7, 37.1, 41.1, 43.7)
                comb_ms_r = (31.1, 35.9, 42.3, 45.1)
                damp = 0.35
                wet = np.zeros_like(x_ext)
                for ch, comb_list in ((0, comb_ms_l), (1, comb_ms_r)):
                    acc = np.zeros(len(x_ext), dtype=np.float64)
                    for ms in comb_list:
                        d_len = max(16, int(round(ms * room * 0.001 * sr)))
                        g = min(0.92, 10.0 ** (-3.0 * (d_len / float(sr)) / decay_s))
                        a_c = np.zeros(d_len + 1, dtype=np.float64)
                        a_c[0] = 1.0
                        a_c[1] = -damp
                        a_c[d_len] = -g * (1.0 - damp)
                        acc += lfilter([1.0, -damp], a_c, x_pre[:, ch])
                    sig = acc * (0.25 / math.sqrt(len(comb_list)))
                    for ap_ms in (5.0, 1.7):
                        ap_d = max(8, int(round(ap_ms * 0.001 * sr)))
                        g_ap = 0.5
                        b_ap = np.zeros(ap_d + 1, dtype=np.float64)
                        b_ap[0], b_ap[ap_d] = -g_ap, 1.0
                        a_ap = np.zeros(ap_d + 1, dtype=np.float64)
                        a_ap[0], a_ap[ap_d] = 1.0, -g_ap
                        sig = lfilter(b_ap, a_ap, sig)
                    wet[:, ch] = sig
                fade_tail = min(len(wet), max(32, int(round(0.04 * sr))))
                wet[-fade_tail:, :] *= np.linspace(1.0, 0.0, fade_tail)[:, None]
                y = (1.0 - dw) * x_ext + dw * wet

    # Smooth micro fade at very end to prevent clicks
    if len(y) > 16:
        fn = min(len(y), max(8, int(round(0.003 * sr))))
        y[-fn:, :] *= np.linspace(1.0, 0.0, fn)[:, None]
    y = np.nan_to_num(y, nan=0.0, posinf=1.0, neginf=-1.0)
    return np.clip(y, -1.0, 1.0).astype(np.float32)


_NOTE_PC = {
    "c": 0, "c#": 1, "db": 1, "d": 2, "d#": 3, "eb": 3, "e": 4, "f": 5,
    "f#": 6, "gb": 6, "g": 7, "g#": 8, "ab": 8, "a": 9, "a#": 10, "bb": 10, "b": 11,
}


def _parse_chord_notes(label, default_oct=4):
    """Parse chord or root pitch from a pad label (e.g. 'Jazz Guitar Chord CMaj9', 'CMaj69', 'FMin7', 'Bass F')."""
    txt = str(label or "")
    m = re.search(
        r"(?<![A-Za-z])([A-G])(#|b)?\s*(maj69|maj9|maj7|min9|min7|min|m9|m7|m6|m|69|9|7|6|sus4|sus2|dim|aug)?(?![A-Za-z0-9])",
        txt, re.I,
    )
    if not m:
        return None, None
    key = (m.group(1) + (m.group(2) or "")).lower()
    pc = _NOTE_PC.get(key)
    if pc is None:
        return None, None
    root = 12 * (default_oct + 1) + pc
    qual = (m.group(3) or "").lower()
    if not qual:
        return root, None
    intervals = {
        "maj9": (0, 4, 7, 11, 14),
        "maj69": (0, 4, 7, 9, 14),
        "69": (0, 4, 7, 9, 14),
        "maj7": (0, 4, 7, 11),
        "min9": (0, 3, 7, 10, 14),
        "m9": (0, 3, 7, 10, 14),
        "min7": (0, 3, 7, 10),
        "m7": (0, 3, 7, 10),
        "min": (0, 3, 7),
        "m": (0, 3, 7),
        "m6": (0, 3, 7, 9),
        "9": (0, 4, 7, 10, 14),
        "7": (0, 4, 7, 10),
        "6": (0, 4, 7, 9),
        "sus4": (0, 5, 7, 10),
        "sus2": (0, 2, 7, 10),
        "dim": (0, 3, 6, 9),
        "aug": (0, 4, 8),
    }.get(qual, (0, 4, 7))
    return root, [root + iv for iv in intervals]


def _synth_pad_for_label(daw_sounds, label, midi_note, semi=0.0, kit_style="dusty", meta=None):
    """Synthesize a clean studio hit/note/chord matched to a Drum Rack pad's label & Simpler slice length."""
    st = _synth_pad_stereo_f32(daw_sounds, label, midi_note, semi=semi, kit_style=kit_style, meta=meta)
    return st.mean(axis=1).astype(np.float32) if st is not None and st.ndim == 2 else st


def _synth_pad_stereo_f32(daw_sounds, label, midi_note, semi=0.0, kit_style="clean", meta=None):
    """Synthesize warm, musical stereo `(frames, 2)` float32 pad audio matched to `label` and `meta`."""
    import numpy as np
    sr = float(getattr(daw_sounds, "SR", 44100))
    low = (label or "").lower()
    m = meta or {}
    tf = m.get("target_frames")
    dur_hint = max(0.08, min(2.5, float(tf) / sr)) if (tf is not None and int(tf) > 0) else None
    shift = lambda p: max(24, min(96, int(round(p + float(semi)))))

    def _finish_st(arr, fade_s=0.008):
        a = np.asarray(arr, dtype=np.float32)
        if a.ndim == 1:
            a = np.stack([a, a], axis=1)
        fn = min(len(a), max(4, int(round(fade_s * sr))))
        if fn > 1:
            a[-fn:, :] *= np.linspace(1.0, 0.0, fn, dtype=np.float32)[:, None]
        pk = float(np.max(np.abs(a))) if a.size else 0.0
        if pk > 0.92:
            a = a * (0.92 / pk)
        return np.clip(a, -1.0, 1.0).astype(np.float32)

    # 1. Bass / Boom / Sub
    if re.search(r"\b(bass|sub|boom|808\s*bass)\b", low):
        root, _ = _parse_chord_notes(label, default_oct=2)
        pitch = shift(root if root is not None else 41)
        dur = dur_hint or 0.55
        t = np.arange(max(64, int(round(dur * sr))), dtype=np.float64) / sr
        f = 440.0 * (2.0 ** ((pitch - 69) / 12.0))
        y = (
            0.78 * np.sin(2.0 * math.pi * f * t)
            + 0.28 * np.sin(2.0 * math.pi * 2.0 * f * t) * np.exp(-t / 0.14)
            + 0.10 * np.sin(2.0 * math.pi * 3.0 * f * t) * np.exp(-t / 0.07)
        )
        y *= np.minimum(t / 0.005, 1.0) * np.exp(-t / max(0.08, dur * 0.65))
        y = np.tanh(y * 1.35) / math.tanh(1.35)
        return _finish_st(np.stack([y, y], axis=1))

    # 2. Guitar / Strummed Chord
    if re.search(r"(guitar|strum|rasgador|harp)", low):
        root, chord = _parse_chord_notes(label, default_oct=3)
        notes = [shift(n) for n in (chord if chord else [root or 55])]
        dur = max(0.35, dur_hint or 0.95)
        n_samp = max(128, int(round(dur * sr)))
        buf = np.zeros((n_samp, 2), dtype=np.float64)
        strum_step = int(round(0.015 * sr))
        for idx, midi_n in enumerate(notes):
            offset = min(n_samp - 32, idx * strum_step)
            t = np.arange(n_samp - offset, dtype=np.float64) / sr
            f = 440.0 * (2.0 ** ((midi_n - 69) / 12.0))
            tone = np.zeros_like(t)
            for h, w in ((1, 1.0), (2, 0.55), (3, 0.28), (4, 0.15), (5, 0.07)):
                if f * h < sr * 0.42:
                    tone += w * np.sin(2.0 * math.pi * f * h * t) * np.exp(-t * (1.2 + h * 1.4))
            tone *= np.minimum(t / 0.004, 1.0) * np.exp(-t / max(0.18, dur * 0.72))
            pan = -0.25 + 0.5 * (idx / max(1, len(notes) - 1))
            buf[offset:, 0] += tone * (1.0 - max(0.0, pan))
            buf[offset:, 1] += tone * (1.0 + min(0.0, pan))
        buf = _apply_biquad_stereo(buf, sr, "lowpass", 3400.0, q=0.7071)
        return _finish_st(buf * (0.65 / math.sqrt(max(1, len(notes)))))

    # 3. E-Piano / Rhodes / Keys / Chord
    if re.search(r"(piano|e-?piano|rhodes|keys|organ|chord)", low):
        root, chord = _parse_chord_notes(label, default_oct=4)
        notes = [shift(n) for n in (chord if chord else [root or 60])]
        dur = max(0.30, dur_hint or 0.85)
        n_samp = max(128, int(round(dur * sr)))
        t = np.arange(n_samp, dtype=np.float64) / sr
        buf = np.zeros((n_samp, 2), dtype=np.float64)
        for idx, midi_n in enumerate(notes):
            f = 440.0 * (2.0 ** ((midi_n - 69) / 12.0))
            # Warm Rhodes-style fundamental + tine bell attack
            tine = 0.22 * np.sin(2.0 * math.pi * f * 7.0 * t) * np.exp(-t / 0.035)
            body = (
                np.sin(2.0 * math.pi * f * t + 0.15 * np.sin(2.0 * math.pi * f * t) * np.exp(-t / 0.12))
                + 0.30 * np.sin(2.0 * math.pi * 2.0 * f * t) * np.exp(-t / 0.35)
                + tine
            ) * np.minimum(t / 0.004, 1.0) * np.exp(-t / max(0.18, dur * 0.7))
            pan = -0.2 + 0.4 * (idx / max(1, len(notes) - 1)) if len(notes) > 1 else 0.0
            buf[:, 0] += body * (1.0 - max(0.0, pan))
            buf[:, 1] += body * (1.0 + min(0.0, pan))
        trem_l = 0.92 + 0.08 * np.sin(2.0 * math.pi * 3.8 * t)
        trem_r = 0.92 - 0.08 * np.sin(2.0 * math.pi * 3.8 * t)
        buf[:, 0] *= trem_l
        buf[:, 1] *= trem_r
        return _finish_st(buf * (0.65 / math.sqrt(max(1, len(notes)))))

    # 4. Flute / Stab
    if re.search(r"(flute|stab|pluck)", low):
        root, chord = _parse_chord_notes(label, default_oct=5 if "flute" in low else 4)
        notes = [shift(n) for n in (chord if chord else [root or (72 if "flute" in low else 60)])]
        dur = dur_hint or (0.55 if "flute" in low else 0.42)
        n_samp = max(128, int(round(dur * sr)))
        t = np.arange(n_samp, dtype=np.float64) / sr
        rng = np.random.default_rng(sum(map(ord, low)) + int(midi_note))
        breath = _apply_biquad_stereo(
            np.stack([rng.uniform(-1, 1, n_samp), rng.uniform(-1, 1, n_samp)], axis=1),
            sr, "bandpass", 2400.0, q=1.8,
        ) * (np.exp(-t / 0.045)[:, None] * 0.22 + 0.04)
        vib = 1.0 + 0.005 * np.sin(2.0 * math.pi * 5.2 * t) * np.minimum(t / 0.12, 1.0)
        buf = np.zeros((n_samp, 2), dtype=np.float64)
        for idx, midi_n in enumerate(notes):
            f = 440.0 * (2.0 ** ((midi_n - 69) / 12.0))
            ph = 2.0 * math.pi * np.cumsum(f * vib) / sr
            sig = (np.sin(ph) + 0.25 * np.sin(2.0 * ph) + 0.08 * np.sin(3.0 * ph))
            sig *= np.minimum(t / 0.022, 1.0) * np.exp(-t / max(0.12, dur * 0.72))
            pan = -0.18 + 0.36 * (idx / max(1, len(notes) - 1)) if len(notes) > 1 else 0.08
            buf[:, 0] += sig * (1.0 - max(0.0, pan))
            buf[:, 1] += sig * (1.0 + min(0.0, pan))
        return _finish_st(buf * (0.65 / math.sqrt(max(1, len(notes)))) + breath)

    # 5. Kick
    if re.search(r"\b(kick|bd|bass\s*drum)\b", low):
        dur = max(0.10, min(0.65, dur_hint)) if dur_hint else (0.34 if kit_style == "dusty" else 0.26)
        n_samp = max(128, int(round(dur * sr)))
        t = np.arange(n_samp, dtype=np.float64) / sr
        f0 = 155.0 if kit_style == "clean" else 132.0
        f1 = 48.0 * (2.0 ** (float(semi) / 12.0))
        f1 = max(32.0, min(90.0, f1))
        f = f1 + (f0 - f1) * np.exp(-t / 0.026)
        body = np.sin(2.0 * math.pi * np.cumsum(f) / sr) * np.exp(-t / max(0.06, dur * 0.52))
        rng = np.random.default_rng(101 + int(midi_note))
        click = rng.uniform(-1.0, 1.0, n_samp) * np.exp(-t / 0.0025) * 0.28
        y = np.tanh((body + click) * (1.7 if kit_style == "dusty" else 1.3))
        return _finish_st(np.stack([y, y], axis=1))

    # 6. Stick / Rim
    if re.search(r"(stick|rim|wood|clave|click)", low):
        dur = max(0.08, min(0.28, dur_hint)) if dur_hint else 0.14
        n_samp = max(64, int(round(dur * sr)))
        t = np.arange(n_samp, dtype=np.float64) / sr
        y = (
            0.55 * np.sin(2.0 * math.pi * 425.0 * t) * np.exp(-t / 0.022)
            + 0.65 * np.sin(2.0 * math.pi * 1650.0 * t) * np.exp(-t / 0.011)
            + 0.35 * np.sin(2.0 * math.pi * 3100.0 * t) * np.exp(-t / 0.006)
        )
        rng = np.random.default_rng(202 + int(midi_note))
        y += rng.uniform(-1.0, 1.0, n_samp) * np.exp(-t / 0.002) * 0.35
        st = np.stack([y, np.roll(y, 3) * 0.94], axis=1)
        return _finish_st(st)

    # 7. Snap (double-transient finger snap)
    if re.search(r"snap", low):
        dur = max(0.10, min(0.32, dur_hint)) if dur_hint else 0.18
        n_samp = max(64, int(round(dur * sr)))
        t = np.arange(n_samp, dtype=np.float64) / sr
        rng = np.random.default_rng(303 + int(midi_note))
        env1 = np.exp(-t / 0.004)
        env2 = (t >= 0.018) * np.exp(-np.maximum(t - 0.018, 0.0) / 0.010)
        tone = (
            0.65 * np.sin(2.0 * math.pi * 2100.0 * t) * (env1 * 0.5 + env2)
            + 0.40 * np.sin(2.0 * math.pi * 3800.0 * t) * env2
        )
        air = _apply_biquad_stereo(
            np.stack([rng.uniform(-1, 1, n_samp), rng.uniform(-1, 1, n_samp)], axis=1),
            sr, "bandpass", 2900.0, q=1.5,
        ) * (env1 * 0.4 + env2 * 0.95)[:, None]
        return _finish_st(np.stack([tone, tone], axis=1) * 0.55 + air * 0.75)

    # 8. Snare (shell resonance + stereo snare wire rattle)
    if re.search(r"(snare|snr)", low):
        dur = max(0.14, min(0.55, dur_hint)) if dur_hint else 0.28
        n_samp = max(128, int(round(dur * sr)))
        t = np.arange(n_samp, dtype=np.float64) / sr
        shell = (
            0.65 * np.sin(2.0 * math.pi * 185.0 * t)
            + 0.35 * np.sin(2.0 * math.pi * 330.0 * t)
        ) * np.exp(-t / 0.055)
        rng = np.random.default_rng(404 + int(midi_note))
        wires = _apply_biquad_stereo(
            np.stack([rng.uniform(-1, 1, n_samp), rng.uniform(-1, 1, n_samp)], axis=1),
            sr, "highpass", 1500.0, q=0.7071,
        ) * np.exp(-t / max(0.06, dur * 0.45))[:, None] * 0.75
        st = np.stack([shell, shell], axis=1) * 0.55 + wires
        if kit_style == "dusty" or re.search(r"(12[\s-]*bit|pop)", low):
            st = np.tanh(st * 1.45) / math.tanh(1.45)
        return _finish_st(st)

    # 9. Remaining percussion voices via daw_sounds
    if re.search(r"(shaker|tamb|maraca|cabasa)", low):
        mono = daw_sounds.hit(kit_style, "shaker")
    elif re.search(r"clap", low):
        mono = daw_sounds.hit(kit_style, "clap")
    elif re.search(r"open.*hat|ohat|\boh\b", low):
        mono = daw_sounds.hit(kit_style, "ohat")
    elif re.search(r"(hat|hh|hihat)", low):
        mono = daw_sounds.hit(kit_style, "hat")
    elif re.search(r"(crash|ride|cym)", low):
        mono = daw_sounds.hit(kit_style, "crash")
    elif re.search(r"tom", low):
        mono = daw_sounds.hit(kit_style, "toml" if semi <= 0 else "tomh")
    else:
        mono = daw_sounds.hit(kit_style, "rim")
    mono = np.asarray(mono, dtype=np.float32).copy()
    if dur_hint and len(mono) > int(dur_hint * sr):
        mono = mono[: max(64, int(round(dur_hint * sr)))].copy()
    r = np.empty_like(mono)
    if len(mono) >= 4:
        r[:3] = mono[:3] * 0.85
        r[3:] = 0.82 * mono[3:] + 0.18 * mono[:-3]
    else:
        r[:] = mono
    return _finish_st(np.stack([mono, r], axis=1))


def build_ableton_drum_kit(out_dir, track_name, drum_pads, als_dir=None):
    """Pack real Drum Rack pad samples found on disk into `externals/<slug>-kit.sf2`.
    Accepts 4-tuples `(midi_note, abs_p, rel_p, label)` or 5-tuples `(midi_note, abs_p, rel_p, label, meta)`.
    Returns `(kit_rel, loaded_count, total_count)` or `None` if no pad samples could be decoded."""
    if not drum_pads:
        return None
    import numpy as np
    from hypnomix.app import daw_sounds
    voices = []
    kit_style = "dusty" if re.search(r"(fly|allee|swing|chop|lofi|vinyl|dust|vintage|soul|neo)", str(track_name or ""), re.I) else "clean"
    for item in sorted(drum_pads, key=lambda x: x[0]):
        if len(item) >= 5 and isinstance(item[4], dict):
            midi_note, abs_p, rel_p, label, meta = item[0], item[1], item[2], item[3], item[4]
        else:
            midi_note, abs_p, rel_p, label = item[:4]
            meta = {}
        resolved = _resolve_pad_path(abs_p, rel_p, als_dir)
        if resolved is None:
            continue
        semi = float(meta.get("transpose_semi", 0.0)) + float(meta.get("transpose_cents", 0.0)) / 100.0
        y = _decode_sample_mono_f32(
            resolved,
            daw_sounds.SR,
            sample_start=meta.get("sample_start"),
            sample_end=meta.get("sample_end"),
            transpose_semi=semi,
        )
        if (y is None or len(y) < 32) and _is_encrypted_aifc(resolved):
            y = _synth_pad_for_label(daw_sounds, label + " " + resolved.stem, midi_note, semi=semi, kit_style=kit_style, meta=meta)
        if y is None or len(y) < 32:
            continue
        if meta.get("filter_on") or meta.get("pad_fx") or meta.get("bit_12") or meta.get("fade_in_samples") or meta.get("fade_out_samples"):
            y = _apply_pad_fx_stereo(y, daw_sounds.SR, meta).mean(axis=1)
        gain = float(meta.get("gain", 1.0))
        if abs(gain - 1.0) > 1e-4:
            y = np.clip(y * gain, -1.0, 1.0)
        pan = min(1.0, max(-1.0, float(meta.get("pan", 0.0))))
        # Mark closed/open hi-hat pads so _sf2 puts them in exclusive choke group 1
        low = (label + " " + resolved.stem).lower()
        is_hat = bool(re.search(r"hi-?hat|\bhat\b|\bhh\b", low)) or midi_note in (42, 44, 46)
        sf_label = ("ohat" if ("open" in low or midi_note == 46) else "hat") if is_hat else re.sub(r"[^A-Za-z0-9 _-]", "", label)[:18] or f"pad{midi_note}"
        voices.append((sf_label, y, (midi_note,), pan))
    if not voices:
        return None
    slug = re.sub(r"[^a-z0-9]+", "-", str(track_name or "drum-rack").lower()).strip("-") or "drum-rack"
    kit_rel = f"externals/{slug}-kit.sf2"
    dest = Path(out_dir) / kit_rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    sf2_bytes = daw_sounds._sf2(str(track_name or "Drum Rack")[:30], voices)
    dest.write_bytes(sf2_bytes)
    return kit_rel, len(voices), len(drum_pads)


def _sfz_volume_db(gain):
    g = float(gain)
    if g <= 0.0:
        return -144.0
    db = 20.0 * math.log10(max(g, 1e-4))
    return max(-60.0, min(12.0, db))


def build_ableton_sfz_drum_kit(out_dir, track_name, drum_pads, als_dir=None, mpe=True):
    """Build an SFZ drum kit (`externals/<slug>-kit.sfz` + stereo WAVs in `externals/<slug>-kit/`)
    for `sfizz` LV2 playback. Supports sample pads, multi-velocity layers, choke groups,
    encrypted AIFC pack fallback, Simpler filter/envelope, per-pad FX, and synthesized stock-synth drum pads.
    Returns `(kit_rel, loaded_pads_count, total_pads_count, synth_pads_count)` or `None`."""
    if not drum_pads:
        return None
    import numpy as np
    import soundfile as sf
    from hypnomix.app import daw_sounds

    slug = re.sub(r"[^a-z0-9]+", "-", str(track_name or "drum-rack").lower()).strip("-") or "drum-rack"
    kit_dir_name = f"{slug}-kit"
    kit_rel = f"externals/{kit_dir_name}.sfz"
    wav_dir = Path(out_dir) / "externals" / kit_dir_name
    wav_dir.mkdir(parents=True, exist_ok=True)
    kit_style = "dusty" if re.search(r"(fly|allee|swing|chop|lofi|vinyl|dust|vintage|soul|neo)", str(track_name or ""), re.I) else "clean"

    regions = []
    loaded_pads = 0
    synth_pads = 0
    used_wavs = set()

    def _unique_wav(midi_note, part_idx, stem_text):
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem_text or f"pad{midi_note}").strip("_") or f"pad{midi_note}"
        base = f"{midi_note:03d}-{part_idx}-{safe[:32]}" if part_idx > 0 else f"{midi_note:03d}-{safe[:36]}"
        cand = f"{base}.wav"
        i = 2
        while cand.lower() in used_wavs:
            cand = f"{base}-{i}.wav"
            i += 1
        used_wavs.add(cand.lower())
        return cand

    for item in sorted(drum_pads, key=lambda x: x[0]):
        if len(item) >= 5 and isinstance(item[4], dict):
            midi_note, abs_p, rel_p, label, meta = item[0], item[1], item[2], item[3], item[4]
        else:
            midi_note, abs_p, rel_p, label = item[:4]
            meta = {}
        semi = float(meta.get("transpose_semi", 0.0)) + float(meta.get("transpose_cents", 0.0)) / 100.0
        choke = max(0, min(16, int(meta.get("choke_group", 0) or 0)))

        if meta.get("synth_pad"):
            y_st = _synth_pad_stereo_f32(daw_sounds, label, midi_note, semi=semi, kit_style=kit_style, meta=meta)
            if y_st is None or len(y_st) < 32:
                continue
            y_st = _apply_pad_fx_stereo(y_st, daw_sounds.SR, meta)
            wav_name = _unique_wav(midi_note, 0, label or f"pad{midi_note}")
            sf.write(str(wav_dir / wav_name), y_st, daw_sounds.SR, subtype="PCM_24")
            vol_db = _sfz_volume_db(meta.get("gain", 1.0))
            pan_pct = min(1.0, max(-1.0, float(meta.get("pan", 0.0)))) * 100.0
            low = str(label or "").lower()
            grp = choke if choke > 0 else (17 if (midi_note in (42, 44, 46) or re.search(r"hi-?hat|\bhat\b|\bhh\b", low)) else 0)
            line = (
                f"<region> sample={kit_dir_name}/{wav_name} key={midi_note} lovel=1 hivel=127 "
                f"pan={pan_pct:.1f} volume={vol_db:.2f}"
            )
            if grp > 0:
                line += f" group={grp} off_by={grp} off_mode=fast"
            regions.append(line)
            loaded_pads += 1
            synth_pads += 1
            continue

        parts = meta.get("parts")
        if not parts:
            parts = [{
                "abs_p": abs_p,
                "rel_p": rel_p,
                "name": label,
                "vel_lo": 1,
                "vel_hi": 127,
                "sample_start": meta.get("sample_start"),
                "sample_end": meta.get("sample_end"),
                "target_frames": meta.get("target_frames"),
                "gain": meta.get("gain", 1.0),
                "pan": meta.get("pan", 0.0),
            }]

        pad_loaded = False
        pad_synth = False
        for p_idx, part in enumerate(parts):
            p_abs = part.get("abs_p", "")
            p_rel = part.get("rel_p", "")
            resolved = _resolve_pad_path(p_abs, p_rel, als_dir)
            if resolved is None:
                continue
            y_st = _decode_sample_stereo_f32(
                resolved,
                daw_sounds.SR,
                sample_start=part.get("sample_start"),
                sample_end=part.get("sample_end"),
                transpose_semi=semi,
            )
            if (y_st is None or len(y_st) < 32) and _is_encrypted_aifc(resolved):
                p_lbl = str(part.get("name") or label or resolved.stem)
                part_meta = dict(meta)
                if part.get("target_frames") is not None:
                    part_meta["target_frames"] = part.get("target_frames")
                y_st = _synth_pad_stereo_f32(
                    daw_sounds, p_lbl + " " + resolved.stem, midi_note, semi=semi, kit_style=kit_style, meta=part_meta
                )
                pad_synth = True
            if y_st is None or len(y_st) < 32:
                continue
            if y_st.ndim == 1:
                y_st = np.stack([y_st, y_st], axis=1)
            y_st = _apply_pad_fx_stereo(y_st, daw_sounds.SR, meta)
            wav_name = _unique_wav(midi_note, p_idx, str(part.get("name") or label or resolved.stem))
            sf.write(str(wav_dir / wav_name), y_st, daw_sounds.SR, subtype="PCM_24")
            vlo = max(1, min(127, int(part.get("vel_lo", 1) or 1)))
            vhi = max(1, min(127, int(part.get("vel_hi", 127) or 127)))
            if vlo > vhi:
                vlo, vhi = vhi, vlo
            vol_db = _sfz_volume_db(part.get("gain", 1.0))
            pan_pct = min(1.0, max(-1.0, float(part.get("pan", 0.0)))) * 100.0
            low = (str(label or "") + " " + str(part.get("name") or "") + " " + resolved.stem).lower()
            grp = choke if choke > 0 else (17 if (midi_note in (42, 44, 46) or re.search(r"hi-?hat|\bhat\b|\bhh\b", low)) else 0)
            line = (
                f"<region> sample={kit_dir_name}/{wav_name} key={midi_note} lovel={vlo} hivel={vhi} "
                f"pan={pan_pct:.1f} volume={vol_db:.2f}"
            )
            if grp > 0:
                line += f" group={grp} off_by={grp} off_mode=fast"
            regions.append(line)
            pad_loaded = True
        if pad_loaded:
            loaded_pads += 1
        if pad_synth:
            synth_pads += 1

    if loaded_pads == 0:
        shutil.rmtree(wav_dir, ignore_errors=True)
        return None

    lines = [
        "// Generated by HypnoDAW Drum Sampler Importer",
        "<global>",
        "loop_mode=one_shot",
        f"bend_up={4800 if mpe else 200}",
        f"bend_down={-4800 if mpe else -200}",
        "amp_veltrack=100",
    ]
    if mpe:
        lines.extend([
            "fil_type=lpf_2p",
            "cutoff=16000",
            "cutoff_cc74=9600",
            "cutoff_chanaft=2400",
            "amplitude_oncc11=100",
        ])
    lines.append("")
    lines.extend(regions)
    lines.append("")

    sfz_dest = Path(out_dir) / kit_rel
    sfz_dest.parent.mkdir(parents=True, exist_ok=True)
    sfz_dest.write_text("\n".join(lines), encoding="utf-8")
    return kit_rel, loaded_pads, len(drum_pads), synth_pads


def _chromatic_sf2(name, zones, sr):
    """Build SoundFont 2.01 bytes for a melodic instrument (bank 0 program 0).
    zones: [(label, mono_f32, key_lo, key_hi, root_key, pan, coarse_tune, fine_tune)]."""
    import numpy as np
    pad = lambda b: b + b"\0" * (len(b) & 1)
    ck = lambda tag, data: tag + struct.pack("<I", len(data)) + pad(data)
    lst = lambda kind, *chunks: ck(b"LIST", kind + b"".join(chunks))
    zs = lambda text, n: text.encode("ascii", "replace")[:n - 1].ljust(n, b"\0")
    smpl, shdr, ibag, igen = b"", b"", b"", b""
    gens = 0
    for idx, (label, y, key_lo, key_hi, root_key, pan, coarse, fine) in enumerate(zones):
        pcm = (np.clip(y, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        start = len(smpl) // 2
        smpl += pcm + b"\0" * 92
        end = start + len(pcm) // 2
        rk = min(127, max(0, int(root_key)))
        shdr += zs(label, 20) + struct.pack("<IIIIIBbHH", start, end, start, end, int(sr), rk, 0, 0, 1)
        ibag += struct.pack("<HH", gens, 0)
        lo, hi = min(127, max(0, int(key_lo))), min(127, max(0, int(key_hi)))
        if lo > hi:
            lo, hi = hi, lo
        zone = [
            (43, lo | (hi << 8)),                              # keyRange
            (17, int(min(1.0, max(-1.0, pan)) * 500) & 0xFFFF),
            (38, -1200 & 0xFFFF),                              # ~0.5 s release
            (51, int(coarse) & 0xFFFF),                        # coarseTune (semitones)
            (52, int(fine) & 0xFFFF),                          # fineTune (cents)
            (54, 0),                                           # one-shot / non-looping
            (58, rk),                                          # overridingRootKey
            (53, idx),                                         # sampleID (must be last)
        ]
        igen += b"".join(struct.pack("<HH", g, v) for g, v in zone)
        gens += len(zone)
    shdr += zs("EOS", 20) + b"\0" * 26
    ibag += struct.pack("<HH", gens, 0)
    igen += struct.pack("<HH", 0, 0)
    mod = b"\0" * 10
    pdta = lst(
        b"pdta",
        ck(b"phdr", zs(name, 20) + struct.pack("<HHHIII", 0, 0, 0, 0, 0, 0)
           + zs("EOP", 20) + struct.pack("<HHHIII", 0, 0, 1, 0, 0, 0)),
        ck(b"pbag", struct.pack("<HHHH", 0, 0, 1, 0)),
        ck(b"pmod", mod),
        ck(b"pgen", struct.pack("<HHHH", 41, 0, 0, 0)),
        ck(b"inst", zs(name, 20) + struct.pack("<H", 0) + zs("EOI", 20) + struct.pack("<H", len(ibag) // 4 - 1)),
        ck(b"ibag", ibag), ck(b"imod", mod), ck(b"igen", igen), ck(b"shdr", shdr),
    )
    info = lst(b"INFO", ck(b"ifil", struct.pack("<HH", 2, 1)), ck(b"isng", zs("EMU8000", 8)),
               ck(b"INAM", zs(name, 32)), ck(b"ISFT", zs("HypnoMix", 10)))
    body = b"sfbk" + info + lst(b"sdta", ck(b"smpl", smpl)) + pdta
    return b"RIFF" + struct.pack("<I", len(body)) + body


def extract_ableton_sampler_parts(track_el):
    """Extract melodic MultiSamplePart entries from OriginalSimpler or MultiSampler (non-DrumGroupDevice)."""
    if track_el is None or track_el.find(".//DrumGroupDevice") is not None:
        return []
    sampler_el = None
    for d in track_el.findall(".//OriginalSimpler") + track_el.findall(".//MultiSampler"):
        if d.find(".//MultiSamplePart/SampleRef/FileRef") is not None:
            sampler_el = d
            break
    if sampler_el is None:
        return []
    semi = int(round(_el_float(sampler_el, ".//TransposeKey", 0.0)))
    cents = int(round(_el_float(sampler_el, ".//TransposeFine", 0.0)))
    parts = []
    for msp in sampler_el.findall(".//MultiSamplePart"):
        fr = msp.find("./SampleRef/FileRef")
        if fr is None:
            continue
        p_el = fr.find("./Path")
        r_el = fr.find("./RelativePath")
        abs_p = (p_el.get("Value") or "").strip() if p_el is not None else ""
        rel_p = (r_el.get("Value") or "").strip() if r_el is not None else ""
        if not abs_p and not rel_p:
            continue
        nm = str(_el_val(msp, "./Name", "") or Path(abs_p or rel_p).stem)
        rk = _el_int(msp, "./RootKey", 60)
        klo = _el_int(msp, "./KeyRange/Min", 0)
        khi = _el_int(msp, "./KeyRange/Max", 127)
        ss = _el_int(msp, "./SampleStart", None)
        se = _el_int(msp, "./SampleEnd", None)
        gain, pan = _simpler_gain_and_pan(sampler_el, msp, None)
        parts.append({
            "name": nm,
            "abs_p": abs_p,
            "rel_p": rel_p,
            "root_key": rk if rk is not None else 60,
            "key_lo": klo if klo is not None else 0,
            "key_hi": khi if khi is not None else 127,
            "sample_start": ss,
            "sample_end": se,
            "gain": gain,
            "pan": pan,
            "coarse": semi,
            "fine": cents,
        })
    return parts


def build_ableton_sampler_kit(out_dir, track_name, sampler_parts, als_dir=None):
    """Pack melodic OriginalSimpler/MultiSampler parts into `externals/<slug>-sampler.sf2`."""
    if not sampler_parts:
        return None
    import numpy as np
    from hypnomix.app import daw_sounds
    zones = []
    for p in sampler_parts:
        resolved = _resolve_pad_path(p["abs_p"], p["rel_p"], als_dir)
        if resolved is None:
            continue
        y = _decode_sample_mono_f32(
            resolved, daw_sounds.SR,
            sample_start=p.get("sample_start"), sample_end=p.get("sample_end"), transpose_semi=0.0,
        )
        if y is None or len(y) < 32:
            continue
        gain = float(p.get("gain", 1.0))
        if abs(gain - 1.0) > 1e-4:
            y = np.clip(y * gain, -1.0, 1.0)
        lbl = re.sub(r"[^A-Za-z0-9 _-]", "", p.get("name") or resolved.stem)[:18] or "sample"
        zones.append((lbl, y, p["key_lo"], p["key_hi"], p["root_key"], p.get("pan", 0.0), p.get("coarse", 0), p.get("fine", 0)))
    if not zones:
        return None
    slug = re.sub(r"[^a-z0-9]+", "-", str(track_name or "sampler").lower()).strip("-") or "sampler"
    kit_rel = f"externals/{slug}-sampler.sf2"
    dest = Path(out_dir) / kit_rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(_chromatic_sf2(str(track_name or "Sampler")[:30], zones, daw_sounds.SR))
    return kit_rel, len(zones), len(sampler_parts)


STOCK_SYNTH_TAGS = (
    "Drift", "InstrumentVector", "Operator", "UltraAnalog", "Collision",
    "StringStudio", "LoungeLizard", "InstrumentMeld",
)


def _synth_voice_for(track_name, synth_tag):
    low = (track_name or "").lower()
    if any(w in low for w in ("sub", "808")):
        return "sub"
    if any(w in low for w in ("bass", "reese")):
        return "bass"
    if any(w in low for w in ("pad", "atmo", "swell", "wash", "ambient")):
        return "pad"
    if any(w in low for w in ("string", "violin", "cello", "orch")):
        return "strings"
    if "organ" in low:
        return "organ"
    if any(w in low for w in ("bell", "mallet", "marimba", "chime")):
        return "bell"
    if any(w in low for w in ("pluck", "arp", "guitar", "harp")):
        return "pluck"
    if any(w in low for w in ("key", "piano", "ep", "chord")):
        return "keys"
    if synth_tag == "LoungeLizard":
        return "keys"
    if synth_tag == "Collision":
        return "bell"
    if synth_tag == "StringStudio":
        return "pluck"
    if synth_tag in ("InstrumentVector", "InstrumentMeld"):
        return "pad"
    return "lead"


def build_stock_synth_kit(out_dir, track_name, synth_tag):
    """Synthesize a clean multi-zone chromatic SoundFont fallback for a Live stock synth."""
    import numpy as np
    from hypnomix.app import daw_sounds
    voice = _synth_voice_for(track_name, synth_tag)
    bands = ((0, 41, 36), (42, 53, 48), (54, 65, 60), (66, 77, 72), (78, 127, 84))
    zones = []
    for klo, khi, rk in bands:
        st = daw_sounds._note(voice, rk, 1.8)
        mono = np.clip(st.mean(axis=1) * 0.55, -1.0, 1.0).astype(np.float32)
        zones.append((f"{voice}{rk}", mono, klo, khi, rk, 0.0, 0, 0))
    slug = re.sub(r"[^a-z0-9]+", "-", str(track_name or "synth").lower()).strip("-") or "synth"
    kit_rel = f"externals/{slug}-synth.sf2"
    dest = Path(out_dir) / kit_rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(_chromatic_sf2(str(track_name or "Synth")[:30], zones, daw_sounds.SR))
    return kit_rel, voice


def ensure_session_kit(out_dir, kit_id=DEFAULT_KIT_ID):
    """Ensure the bundled default kit SoundFont exists in `out_dir/externals/default-drum-kit.sf2`.
    Returns `(dest_path, info_dict)` or raises `RuntimeError` with a short reason."""
    try:
        from hypnomix.app import daw_sounds
        info = daw_sounds.kit_file(kit_id)
        src = Path(info["path"])
        if not src.is_file():
            raise RuntimeError("the bundled default kit file could not be created")
        dest = Path(out_dir) / DEFAULT_KIT_REL
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.is_file():
            shutil.copyfile(src, dest)
        return dest, info
    except Exception as e:
        raise RuntimeError(str(e) or type(e).__name__) from e


def _ttl_path_uri(session_dir, state_dir_path, kit_rel):
    """Turtle URI reference for `kit_rel` resolved relative to `state_dir_path` (portable across moves)."""
    kp = Path(kit_rel)
    if kp.is_absolute():
        return kp.as_uri()
    target = Path(session_dir) / kp
    rel = os.path.relpath(target, state_dir_path).replace(os.sep, "/")
    return urllib.parse.quote(rel, safe="/:@!$&'()*+,;=-._~")


def _existing_kit_rel(session_dir, kit_rel):
    """`kit_rel`, or its `.sfz`/`.sf2` sibling when only that one exists in the session (a kit built as SFZ
    must not be loaded as a SoundFont whose file was never written, which plays silence)."""
    if session_dir is None or Path(kit_rel).is_absolute():
        return kit_rel
    base = Path(session_dir)
    if (base / kit_rel).exists():
        return kit_rel
    suf = Path(kit_rel).suffix.lower()
    other = {".sf2": ".sfz", ".sfz": ".sf2"}.get(suf)
    if other and (base / Path(kit_rel).with_suffix(other)).exists():
        return str(Path(kit_rel).with_suffix(other).as_posix())
    return kit_rel


def repair_missing_kits(session_path, apply=True):
    """Sessions imported before v1.1.0 could load an SFZ drum kit into `a-fluidsynth` as a `.sf2` file that was
    never written, so the drum track played silence. Switch every such kit player to `sfizz` with the `.sfz`
    that is really there (and rewrite its saved state). Backs the session file up as
    `<name>.ardour.pre-kit-repair.bak` before changing it. Returns `[(processor name, old path, new path)]`."""
    sp = Path(session_path)
    try:
        tree = ET.parse(sp)
    except (OSError, ET.ParseError):
        return []
    sdir = sp.parent
    fixed = []
    for proc in tree.getroot().iter("Processor"):
        if proc.get("type") != "lv2" or proc.get("unique-id") != KIT_PLAYER_URI:
            continue
        lv2 = proc.find("lv2")
        val = None if lv2 is None else next(
            (v for v in lv2.iter("Value") if str(v.get("property", "")).endswith(":sf2file")), None)
        if val is None:
            continue
        old = str(val.get("value") or "")
        if not old or Path(old).is_absolute() or netpath.elsewhere(old, sdir) or (sdir / old).exists():
            continue
        new = _existing_kit_rel(sdir, old)
        if new == old or not new.lower().endswith(".sfz"):
            continue
        fixed.append((proc.get("name") or "", old, new))
        if not apply:
            continue
        proc.set("unique-id", SFIZZ_URI)
        st = lv2.find("State")
        if st is not None:
            for v in list(st):
                st.remove(v)
        else:
            st = ET.SubElement(lv2, "State")
        ET.SubElement(st, "Value", {"property": SFIZZ_PROP_URI, "type": "http://lv2plug.in/ns/ext/atom#Path",
                                    "value": new})
        state_dir = lv2.get("state-dir")
        if state_dir:
            write_lv2_state(sdir, proc.get("id"), new, state_dir=state_dir)
    if fixed and apply:
        shutil.copy2(sp, sp.with_name(sp.name + ".pre-kit-repair.bak"))
        tmp = sp.with_name(sp.name + ".kit-repair.tmp")
        tree.write(tmp, encoding="UTF-8", xml_declaration=True)
        os.replace(tmp, sp)
    return fixed


def write_lv2_state(
    session_dir,
    proc_id,
    kit_rel=DEFAULT_KIT_REL,
    state_dir=DEFAULT_STATE_DIR,
    plugin_uri=None,
    prop_uri=None,
):
    """Write Lilv LV2 state files (`plugins/<proc_id>/<state_dir>/state.ttl` + `manifest.ttl`)
    so the engine restores `kit_rel` on load in both HypnoDAW and headless export
    (`hypnomix9-export`). Auto-selects `sfizz` or `a-fluidsynth` URIs when omitted."""
    kit_rel = _existing_kit_rel(session_dir, kit_rel)
    if plugin_uri is None:
        plugin_uri = SFIZZ_URI if str(kit_rel).lower().endswith(".sfz") else KIT_PLAYER_URI
    if prop_uri is None:
        prop_uri = SFIZZ_PROP_URI if plugin_uri == SFIZZ_URI else f"{plugin_uri}:sf2file"
    sdir = Path(session_dir) / "plugins" / str(proc_id) / state_dir
    sdir.mkdir(parents=True, exist_ok=True)
    kit_uri = _ttl_path_uri(session_dir, sdir, kit_rel)
    manifest = (
        "@prefix atom: <http://lv2plug.in/ns/ext/atom#> .\n"
        "@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n"
        "@prefix pset: <http://lv2plug.in/ns/ext/presets#> .\n"
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n"
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
        "@prefix state: <http://lv2plug.in/ns/ext/state#> .\n"
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n\n"
        "<state.ttl>\n"
        f"\tlv2:appliesTo <{plugin_uri}> ;\n"
        "\ta pset:Preset ;\n"
        "\trdfs:seeAlso <state.ttl> .\n"
    )
    ttl = (
        "@prefix atom: <http://lv2plug.in/ns/ext/atom#> .\n"
        "@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n"
        "@prefix pset: <http://lv2plug.in/ns/ext/presets#> .\n"
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n"
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
        "@prefix state: <http://lv2plug.in/ns/ext/state#> .\n"
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n\n"
        "<>\n"
        "\ta pset:Preset ;\n"
        f"\tlv2:appliesTo <{plugin_uri}> ;\n"
        "\tstate:state [\n"
        f"\t\t<{prop_uri}> <{kit_uri}>\n"
        "\t] .\n"
    )
    (sdir / "manifest.ttl").write_text(manifest, encoding="utf-8")
    (sdir / "state.ttl").write_text(ttl, encoding="utf-8")
    return sdir


def attach_default_kit(
    rt,
    ids,
    kit_rel=DEFAULT_KIT_REL,
    label=DEFAULT_KIT_LABEL,
    session_dir=None,
    plugin_uri=None,
):
    """Insert an LV2 instrument Processor (`sfizz` for `.sfz`, `a-fluidsynth` for `.sf2`) loaded with
    `kit_rel` before `amp` on route `rt`, write its Lilv `state.ttl` under `session_dir/plugins/<id>/state1/`
    when `session_dir` is given, and set the route's Comment to `label`."""
    kit_rel = _existing_kit_rel(session_dir, kit_rel)
    if plugin_uri is None:
        plugin_uri = SFIZZ_URI if str(kit_rel).lower().endswith(".sfz") else KIT_PLAYER_URI
    prop_uri = SFIZZ_PROP_URI if plugin_uri == SFIZZ_URI else f"{plugin_uri}:sf2file"
    at = len(rt)
    for i, child in enumerate(rt):
        if child.tag == "Processor" and child.get("type") in ("lv2", "vst3", "audiounit", "intsend", "send", "amp"):
            at = i
            break
    proc_id = str(ids())
    p = ET.Element("Processor", {
        "id": proc_id,
        "name": label,
        "active": "1",
        "user-latency": "0",
        "use-user-latency": "0",
        "type": "lv2",
        "unique-id": plugin_uri,
        "count": "1",
        "custom": "0",
    })
    lv2_attrs = {
        "last-preset-uri": "",
        "last-preset-label": "",
        "parameter-changed-since-last-preset": "1",
    }
    if session_dir is not None:
        write_lv2_state(session_dir, proc_id, kit_rel, plugin_uri=plugin_uri, prop_uri=prop_uri)
        lv2_attrs["state-dir"] = DEFAULT_STATE_DIR
    lv2 = ET.SubElement(p, "lv2", lv2_attrs)
    state = ET.SubElement(lv2, "State")
    ET.SubElement(state, "Value", {
        "property": prop_uri,
        "type": "http://lv2plug.in/ns/ext/atom#Path",
        "value": str(kit_rel),
    })
    rt.insert(at, p)
    _set_comment(rt, label)
    return p


def attach_silent_label(rt, reason):
    """Fallback when no default kit can be loaded: leave the MIDI track silent with a clear label saying why."""
    _set_comment(rt, f"Silent: original kit could not be loaded ({reason})")


def _set_comment(rt, text):
    el = rt.find("Comment")
    if el is None:
        el = ET.SubElement(rt, "Comment")
    el.text = text


def report_section(assigned, fallback):
    """Markdown lines for `IMPORT-REPORT.md` describing default drum kit assignments and fallbacks."""
    if not assigned and not fallback:
        return []
    L = ["## Default drum kit", ""]
    if assigned:
        L.append(
            "These imported MIDI drum track(s) had no kit that HypnoMix could load, so each was given the "
            "bundled **Clean Kit** (`a-fluidsynth`, General MIDI drum notes mapped: kick 36, snare 38, "
            "hats 42/44/46, toms, crash, ride) labelled *Default kit (the original kit could not be loaded)*. "
            "Swap or remove it in Devices at any time:"
        )
        L.append("")
        for name in assigned:
            L.append(f"- {name}: {DEFAULT_KIT_LABEL}")
        L.append("")
    if fallback:
        L.append(
            "These imported MIDI drum track(s) were left silent because no default kit could be loaded:"
        )
        L.append("")
        for name, why in fallback:
            L.append(f"- {name}: silent ({why})")
        L.append("")
    return L
