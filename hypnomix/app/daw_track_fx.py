"""Effects for the tracks a song already has: which of the app's own devices a style puts on a track, and how they are set.

"Transform My Tracks" adds no notes and no new tracks. Every part keeps its own playing and its own level; what changes is
its room, its colour and its attack. Only devices that come with the app are used, so a style sounds the same on every
computer and each control below is one the device really has (tests/test_daw_track_fx.py checks them against the engine's
own list).

What a device does to the level depends on the recording: the same saturation lifts a quiet bass and flattens a loud one. So
every chain has one control that sets its level (`level` on an insert). It starts at an estimate, and the page then plays a
few bars before and after (POST /api/daw/parts/loudness, app/daw_part_levels.py) and corrects it.
"""

from __future__ import annotations

import math
import re
from typing import Any

_ID = "lv2:urn:hypnomix:"
DEVICES = {                                  # what the settings below are for -> (name in the app, plug-in id)
    "reverb": ("Hypnomix Reverb", _ID + "reverb"),
    "delay": ("HypnoMix Delay", _ID + "delay"),
    "saturator": ("Hypnomix Saturator", _ID + "saturator"),
    "drumbuss": ("HypnoMix Drum Buss", _ID + "drumbuss"),
    "chorus": ("Hypnomix Chorus", _ID + "chorus"),
    "phaser": ("Hypnomix Phaser", _ID + "phaser"),
    "eq8": ("HypnoMix EQ8", _ID + "eq8"),
    "filter": ("Hypnomix Filter", _ID + "filter"),
    "redux": ("Hypnomix Redux", _ID + "redux"),
    "utility": ("Hypnomix Utility", _ID + "utility"),
    "autopan": ("HypnoMix AutoPan", _ID + "autopan"),
}
_LEVEL = {"saturator": ("Output", -36.0, 12.0), "drumbuss": ("Output", -24.0, 12.0), "eq8": ("Output Gain", -24.0, 24.0),
          "utility": ("Gain", -70.0, 35.0)}                  # the control that sets a device's level, and how far it goes
_DRY_GOES_DOWN = ("reverb", "delay", "chorus", "phaser")     # their Dry/Wet takes the dry sound down by as much as it adds
_DIVISION = {"1/16": 1, "1/8": 3, "1/8D": 4, "1/4": 6, "1/4D": 7, "1/2": 8}      # HypnoMix Delay's own list


def _room(wet, decay, size=1.0, pre=12, low=220, high=9000, early=35):
    return "reverb", {"Dry/Wet": wet, "Decay Time": decay, "Size": size, "Pre-delay": pre, "Low Cut": low, "High Cut": high,
                      "Early Reflections": early}


def _echo(division, wet, feedback=28, high=6500, duck=45, pingpong=1):
    d = _DIVISION[division]
    return "delay", {"Tempo Sync": 1, "Division L": d, "Division R": d, "Ping-Pong": pingpong, "Feedback": feedback,
                     "Feedback HPF": 250, "Feedback LPF": high, "Duck": duck, "Dry/Wet": wet}


def _warm(drive, mix, curve=0):
    """Saturation, turned down again by about what it adds. Curve 0 soft, 1 analog, 2 hard."""
    return "saturator", {"Drive": drive, "Curve": curve, "Output": round(-0.4 * drive, 1), "Mix": mix}


def _punch(transients, drive=10, compress=1, damp=18000, crunch=0):
    return "drumbuss", {"Transients": transients, "Drive": drive, "Crunch": crunch, "Compress": compress, "Damp": damp,
                        "Output": round(-0.2 * drive - 0.13 * max(0, transients) - 1.5 * compress, 1)}


def _wide(amount, wet, rate=0.6, ensemble=0, warmth=0, width=130):
    return "chorus", {"Mode": ensemble, "Amount": amount, "Rate": rate, "Warmth": warmth, "Width": width, "Dry/Wet": wet}


def _sweep(rate, amount, wet, feedback=25):
    return "phaser", {"LFO Rate": rate, "LFO Amount": amount, "Feedback": feedback, "Dry/Wet": wet}


def _tone(low_cut=0, low=0.0, mid=0.0, mid_hz=1000, presence=0.0, presence_hz=3200, air=0.0, air_hz=8000):
    p: dict[str, float] = {}
    if low_cut:
        p.update({"Band 1 On": 1, "Band 1 Freq": low_cut})
    if low:
        p["Band 2 Gain"] = low
    if mid:
        p.update({"Band 4 Freq": mid_hz, "Band 4 Gain": mid})
    if presence:
        p.update({"Band 5 Freq": presence_hz, "Band 5 Gain": presence})
    if air:
        p.update({"Band 6 Freq": air_hz, "Band 6 Gain": air})
    return "eq8", p


def _dark(freq, mix=100):
    return "filter", {"Mode": 0, "Slope": 0, "Frequency": freq, "Mix": mix}


def _dust(bits, downsample, wet, high=9000):
    return "redux", {"Bit Depth": bits, "Downsample": downsample, "Mode": 1, "Post Filter": high, "Dry/Wet": wet}


def _firm(freq=120):
    return "utility", {"Bass Mono": 1, "Bass Mono Frequency": freq}


def _drift(amount, rate=0.12):
    return "autopan", {"Amount": amount, "Rate": rate, "Stereo Phase": 180}


# style -> part -> the devices, in order. At most two on a track (and a Utility where neither can set its level); a voice only
# ever gets a little room or echo.
STYLES: dict[str, dict[str, list[tuple[str, dict[str, float]]]]] = {
    "dubstep": {
        "bass": [_warm(9, 55, 1), _firm()], "drums": [_punch(30, 18)],
        "guitar": [_room(22, 3.4), _echo("1/8D", 14)], "keys_pad": [_wide(45, 30), _room(26, 3.8)],
        "strings": [_room(28, 4.2)], "vocals": [_room(12, 2.4, pre=35)]},
    "house": {
        "bass": [_warm(6, 45), _firm(130)], "drums": [_punch(18, 14)],
        "guitar": [_tone(low_cut=120, presence=1.5), _echo("1/8", 14)], "keys_pad": [_wide(35, 28), _room(16, 1.6)],
        "strings": [_wide(40, 30, ensemble=1), _room(18, 2.0)], "vocals": [_echo("1/4", 9), _room(10, 1.6, pre=25)]},
    "dnb": {
        "bass": [_warm(8, 50, 1), _firm(130)], "drums": [_punch(35, 16)],
        "guitar": [_echo("1/8D", 16), _room(20, 2.8)], "keys_pad": [_wide(40, 28), _room(26, 3.4)],
        "strings": [_room(26, 3.6)], "vocals": [_echo("1/4", 9), _room(12, 2.4, pre=30)]},
    "lofi": {
        "bass": [_warm(5, 50), _dark(2400)], "drums": [_dust(12, 2, 40, 12000), _punch(-8, 10, damp=12500)],
        "guitar": [_wide(30, 35, rate=0.4, warmth=40), _dark(5200)], "keys_pad": [_wide(35, 40, rate=0.35, warmth=50), _dark(4800)],
        "strings": [_dark(5200), _room(14, 1.4)], "vocals": [_tone(low_cut=130, air=-2.0), _room(9, 1.1)]},
    "synthwave": {
        "bass": [_warm(7, 50, 1), _wide(25, 18)], "drums": [_punch(22, 16), _room(12, 0.9, size=0.7, early=80, high=7500)],
        "guitar": [_wide(50, 38, ensemble=1), _echo("1/8D", 16)], "keys_pad": [_wide(55, 42, ensemble=1), _room(20, 2.6)],
        "strings": [_wide(50, 40, ensemble=1), _room(22, 2.8)], "vocals": [_echo("1/4", 10), _room(14, 2.2, pre=30)]},
    "trap": {
        "bass": [_warm(8, 45), _firm(110)], "drums": [_punch(32, 14)],
        "guitar": [_dark(6500), _room(24, 3.0)], "keys_pad": [_dark(7000), _room(24, 3.0)],
        "strings": [_room(24, 3.2)], "vocals": [_echo("1/4", 9), _room(11, 1.9, pre=25)]},
    "ambient": {
        "bass": [_warm(3, 40), _room(14, 4.0, low=180)], "drums": [_punch(-20, 8), _room(24, 3.2)],
        "guitar": [_echo("1/4D", 26, feedback=45), _room(42, 7.5, size=1.6)], "keys_pad": [_wide(45, 35), _room(42, 8.0, size=1.7)],
        "strings": [_room(40, 7.0, size=1.6)], "vocals": [_room(20, 4.0, pre=40)]},
    "rock": {
        "bass": [_warm(8, 45, 1)], "drums": [_punch(22, 16), _room(12, 0.9, size=0.8, early=70)],
        "guitar": [_warm(7, 45, 1), _room(10, 1.0, size=0.8, early=60)], "keys_pad": [_warm(5, 40), _room(12, 1.3)],
        "strings": [_room(16, 1.9)], "vocals": [_room(9, 1.3, pre=20)]},
    "alternative": {
        "bass": [_warm(7, 40, 1)], "drums": [_punch(15, 14), _room(12, 1.0, early=65)],
        "guitar": [_wide(45, 32), _room(22, 2.6)], "keys_pad": [_wide(35, 28), _room(18, 2.2)],
        "strings": [_room(20, 2.4)], "vocals": [_room(11, 1.8, pre=25)]},
    "country": {
        "bass": [_warm(3, 40)], "drums": [_punch(10, 8), _room(9, 0.8, size=0.7, early=70)],
        "guitar": [_tone(low_cut=80, air=1.5), _echo("1/8", 9, feedback=8, pingpong=0)], "keys_pad": [_room(13, 1.4)],
        "strings": [_room(15, 1.7)], "vocals": [_room(9, 1.4, pre=25)]},
    "jazz": {
        "bass": [_warm(2, 35), _room(7, 0.9, size=0.7, early=70)], "drums": [_room(13, 1.0, size=0.8, early=70)],
        "guitar": [_dark(7500), _room(13, 1.1, size=0.8, early=60)], "keys_pad": [_room(14, 1.2, size=0.8, early=60)],
        "strings": [_room(15, 1.5)], "vocals": [_room(9, 1.2, pre=18)]},
    "pop": {
        "bass": [_warm(5, 45), _firm()], "drums": [_punch(22, 12)],
        "guitar": [_tone(low_cut=110, air=1.5), _wide(35, 25)], "keys_pad": [_wide(35, 25), _room(15, 1.8)],
        "strings": [_room(18, 2.0)], "vocals": [_echo("1/8", 7, feedback=15), _room(10, 1.6, pre=25)]},
    "rnb": {
        "bass": [_warm(4, 45), _firm()], "drums": [_punch(10, 12, damp=14000)],
        "guitar": [_wide(40, 32, warmth=20), _room(14, 1.5)], "keys_pad": [_wide(45, 36, warmth=25), _room(16, 1.7)],
        "strings": [_room(18, 2.0)], "vocals": [_room(10, 1.6, pre=28)]},
    "funk": {
        "bass": [_warm(5, 45), _tone(presence=1.5, presence_hz=2200)], "drums": [_punch(25, 14)],
        "guitar": [_sweep(0.35, 45, 38), _tone(low_cut=140, presence=1.5)], "keys_pad": [_sweep(0.25, 40, 32)],
        "strings": [_wide(35, 25, ensemble=1), _room(12, 1.3)], "vocals": [_room(8, 1.0, pre=18)]},
    "metal": {
        "bass": [_warm(12, 45, 2), _firm(140)], "drums": [_punch(40, 20, crunch=10)],
        "guitar": [_warm(10, 45, 2), _tone(low_cut=80, mid=-1.5, mid_hz=600, presence=1.5)], "keys_pad": [_room(16, 2.0)],
        "strings": [_room(18, 2.4)], "vocals": [_room(9, 1.4, pre=20)]},
    "hiphop": {
        "bass": [_warm(6, 50), _firm(110)], "drums": [_dust(12, 1.6, 40, 12000), _punch(18, 18)],
        "guitar": [_dust(12, 2, 35), _dark(6000)], "keys_pad": [_dust(12, 2, 35), _dark(6000)],
        "strings": [_dark(6500), _room(12, 1.3)], "vocals": [_room(8, 1.1, pre=18)]},
    "sample_flip": {
        "bass": [_warm(6, 50), _firm(110)], "drums": [_dust(12, 1.8, 45, 11000), _punch(20, 18)],
        "guitar": [_dust(12, 2, 40), _echo("1/8", 12)], "keys_pad": [_dust(12, 2, 40), _dark(5600)],
        "strings": [_dust(12, 2, 35), _dark(6000)], "vocals": [_echo("1/8", 8), _room(9, 1.2)]},
    "organic_indie": {
        "bass": [_warm(3, 40)], "drums": [_punch(5, 8), _room(12, 1.0, early=70)],
        "guitar": [_room(15, 1.7)], "keys_pad": [_wide(25, 20), _room(16, 1.9)],
        "strings": [_room(18, 2.2)], "vocals": [_room(10, 1.6, pre=22)]},
    "astral_trance": {
        "bass": [_warm(6, 45, 1), _firm(130)], "drums": [_punch(22, 14)],
        "guitar": [_echo("1/8D", 20, feedback=38), _room(26, 3.6)], "keys_pad": [_wide(45, 34, ensemble=1), _room(28, 4.0)],
        "strings": [_drift(35), _room(28, 4.2)], "vocals": [_echo("1/8D", 10), _room(14, 2.8, pre=35)]},
}
_WORDS = {
    "reverb": "a room", "delay": "echoes in time", "saturator": "warmth", "drumbuss": "a firmer attack", "chorus": "width",
    "phaser": "a slow sweep", "eq8": "a clearer tone", "filter": "a darker tone", "redux": "sampler dust",
    "utility": "a steady low end", "autopan": "a slow drift from side to side",
}

_ROLE = [(role, re.compile(r"(?<![a-z])(?:" + words + r")s?(?![a-z])")) for role, words in (
    ("drums", "bass drum|kick"),
    ("bass", "bass|808|sub"),
    ("drums", "drum|snare|hi-?hat|hat|kit|perc|percussion|beat|break|tom|cymbal|overhead|clap|shaker|tambourine"),
    ("vocals", "vox|vocal|voice|bgv|bv|harm|harmony|harmonie|sing|singer|choir|adlib"),
    ("guitar", "guitar|gtr|acoustic|electric|riff|strum|pluck|banjo|mandolin|ukulele"),
    ("strings", "string|violin|cello|viola|orchestra|orch|fiddle"),
    ("keys_pad", "key|keyboard|piano|rhodes|synth|pad|organ|equator|ep|wurl|wurli|wurlitzer|arp|bell|lead"),
)]


def role_of(name: str) -> str:
    """Which part of the band a track's name says it is; "other" when it does not say."""
    low = str(name or "").lower()
    return next((role for role, words in _ROLE if words.search(low)), "other")


def inserts(genre: str, role: str, existing: list[str], available: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The devices a style puts on this part, each with its settings. A device the track already has is left as it is.
    One of them carries `level`: {"match": the control that sets how loud the track is after them, "min", "max"}."""
    have = {str(d).strip().lower() for d in existing}
    ids = {str(p.get("pluginId") or "") for p in available}
    chain = []
    for device, settings in STYLES[genre if genre in STYLES else "pop"]["keys_pad" if role == "other" else role]:
        name, plugin_id = DEVICES[device]
        if plugin_id in ids and name.lower() not in have:
            chain.append((device, dict(settings)))
    if not chain:
        return []
    lost = -20.0 * sum(math.log10(1.0 - s["Dry/Wet"] / 100.0) for d, s in chain if d in _DRY_GOES_DOWN)
    at = max((i for i, (d, _) in enumerate(chain) if d in _LEVEL), default=None)
    if at is None and DEVICES["utility"][1] in ids:
        chain.append(("utility", {}))
        at = len(chain) - 1
    if at is not None:
        control = _LEVEL[chain[at][0]][0]
        chain[at][1][control] = round(chain[at][1].get(control, 0.0) + lost, 1)
    out = []
    for i, (device, settings) in enumerate(chain):
        name, plugin_id = DEVICES[device]
        row = {"plugin_name": name, "pluginId": plugin_id, "uniqueId": "", "type": "lv2", "why": _WORDS[device],
               "params": [{"match": k, "value": float(v)} for k, v in settings.items()]}
        if i == at:
            control, low, high = _LEVEL[device]
            row["level"] = {"match": control, "min": low, "max": high}
            if set(settings) == {control}:
                row["why"] = "the same level as before"
        out.append(row)
    return out
