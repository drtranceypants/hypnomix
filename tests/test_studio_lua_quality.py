#!/usr/bin/env python3
"""Audio quality of HypnoMix Studio's bundled Lua effects: block-size independence and aliasing.

LOCKED LIMITS. Add tests and cases freely. Never loosen a limit or change a test signal to make a change pass:
fix the effect, or ask the owner.

The effects run in tests/lua/dsp_host.lua, a stand-in for Studio's Lua host, so no engine is needed. Needs a `lua`
(5.3 or newer) on the PATH; skipped without one.
"""
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
LUA = shutil.which("lua")
# the stand-in host needs string.unpack (5.3); an older lua on the PATH is skipped like no lua at all
if LUA and subprocess.run([LUA, "-e", "os.exit(string.unpack and 0 or 1)"], capture_output=True).returncode:
    LUA = None
LUA_DIR = REPO / "hypnomix" / "ardour" / "lua"
HOST = REPO / "tests" / "lua" / "dsp_host.lua"
RATE = 48000
BPM = 140
STEADY = "512"
ODD = "1,7,33,257,64"      # nothing here divides evenly into a 32-sample control block
SAME_DB = -120.0           # the most two renders of one signal may differ, below full scale

# Settings that switch each effect's stages on.
BLOCK_CASES = {
    "turnaround": [["Chance=1", "Phrase=1", "Where=8", "Level=3"]],
    "entrancer": [
        ["Trance Amount=0.8", "Filter Drift=0.7", "Reverb Wash=0.4", "Delay Mix=0.4", "Slow Phaser=0.5",
         "Trance Pump=0.6", "Warmth=0.5", "Saturation=0.5", "Distortion=0.3"],
        ["Filter Pos (-LP/+HP)=-0.5", "Filter Resonance=0.7", "Washout=0.5", "Width Breathe=0.8", "Trance Gate=0.8"],
        ["Iso Low (dB)=-12", "Saturation=0.7", "Saturation Mode=1", "Reverb Wash=0.5", "Reverb Mode=2",
         "Delay Mix=0.5", "Delay Mode=5", "Pump Drums Dry=1", "Trance Pump=0.8"],
        ["Trance Pump=0.8", "Pump Auto Beat=1", "Distortion=0.8", "Distortion Mode=3"],
    ],
    "genre": [
        [],
        ["Genre=2", "Program=1", "Intensity=1", "Drive=1", "Gate=1", "Delay=1", "Reverb=1", "Pump=1", "Filter=-0.5"],
        ["Genre=0", "Intensity=1", "Crush=1", "Mod=1", "Tremolo=1", "Tape=1", "Glue=1", "Width=1"],
    ],
    "dubstep": [
        [],
        ["Metallic Comb=0.6", "Phase Disperser=0.7", "Dubstep Chop=0.8", "Cavern Reverb=0.5", "Grit Mode=1",
         "Pre-Grit / Crunch=1"],
    ],
}

# The loudest thing between 40 Hz and 18 kHz that isn't a harmonic of a loud steady tone, relative to the tone, in dB.
# Each limit is about 3 dB above what the effect measured when it was set.
DUB_ONLY = ["Wobble Depth=0", "Formant Growl=0", "OTT Squash=0", "Half-Time Pump=0", "Dub Throw Delay=0",
            "Hyper Width=0", "Apply To=0", "Pattern On=0", "Pre-Grit / Crunch=1"]
ALIAS_CASES = [
    # effect, settings, limit at 3001 Hz, limit at 5001 Hz
    ("entrancer", ["Saturation=1", "Saturation Mode=0"], -80.0, -67.0),
    ("entrancer", ["Saturation=1", "Saturation Mode=1"], -64.0, -44.0),
    ("entrancer", ["Saturation=1", "Saturation Mode=2"], -80.0, -69.0),
    ("entrancer", ["Distortion=1", "Distortion Mode=0"], -83.0, -59.0),
    ("entrancer", ["Distortion=1", "Distortion Mode=1"], -61.0, -42.0),
    ("entrancer", ["Distortion=1", "Distortion Mode=2"], -69.0, -47.0),
    ("entrancer", ["Distortion=1", "Distortion Mode=3"], -59.0, -45.0),
    ("entrancer", ["Distortion=1", "Distortion Mode=4"], -110.0, -86.0),
    ("entrancer", ["Warmth=1"], -100.0, -80.0),
    ("genre", ["Intensity=0", "Drive=1"], -64.0, -43.0),
    ("dubstep", DUB_ONLY + ["Grit Mode=0"], -46.0, -43.0),
    ("dubstep", DUB_ONLY + ["Grit Mode=1"], -48.0, -46.0),
    ("dubstep", DUB_ONLY + ["Grit Mode=2"], -47.0, -44.0),
]  # Dubstep's Grit Mode 3 is a bitcrusher: its aliasing is the effect.


def db(value):
    return 20.0 * math.log10(max(float(value), 1e-20))


def programme(seconds=3.0):
    """A bass note, a mid tone and noise bursts twice a second; the right channel a little late."""
    t = np.arange(int(RATE * seconds)) / RATE
    noise = np.random.default_rng(1).standard_normal(len(t))
    x = 0.25 * np.sin(2 * np.pi * 55 * t) + 0.2 * np.sin(2 * np.pi * 440 * t) + 0.1 * noise * (np.sin(4 * np.pi * t) > 0)
    return np.stack([x, np.roll(x, 13)], 1)


def tone(hz, seconds=2.0):
    y = 0.5 * np.sin(2 * np.pi * hz * np.arange(int(RATE * seconds)) / RATE)
    return np.stack([y, y], 1)


def alias_db(y, hz):
    """The loudest non-harmonic from 40 Hz to 18 kHz in the last second of y, relative to the tone."""
    y = y[-RATE:]
    window = np.blackman(len(y))
    spectrum = np.abs(np.fft.rfft(y * window))
    per_hz = len(y) / RATE
    centre = int(round(hz * per_hz))
    fundamental = spectrum[centre - 3:centre + 4].max()
    other = np.ones(len(spectrum), bool)
    other[:int(40 * per_hz)] = False
    other[int(18000 * per_hz):] = False
    for k in range(1, int(RATE / 2 / hz) + 1):
        at = int(round(k * hz * per_hz))
        other[max(0, at - 12):at + 13] = False
    return db(spectrum[other].max() / fundamental)


@unittest.skipUnless(LUA, "needs lua 5.3 or newer")
class _Rendered(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="studio-lua-")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def feed(self, signal):
        signal.astype("<f4").tofile(self.dir / "in.f32")

    def render(self, effect, settings, blocks=STEADY, rolling=True):
        out = self.dir / "out.f32"
        done = subprocess.run(
            [LUA, str(HOST), str(LUA_DIR / f"hypnomix_{effect}.lua"), str(self.dir / "in.f32"), str(out), str(RATE),
             str(BPM), "1" if rolling else "0", blocks, *settings],
            capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return np.fromfile(out, "<f4").reshape(-1, 2).astype(float)


class BlockSize(_Rendered):
    """The same audio comes out whatever buffer size the host uses."""

    def check(self, effect):
        self.feed(programme())
        for settings in BLOCK_CASES[effect]:
            for rolling in (True, False):
                steady = self.render(effect, settings, STEADY, rolling)
                self.assertTrue(np.isfinite(steady).all())
                self.assertLess(np.abs(steady).max(), 4.0)
                other = self.render(effect, settings, ODD, rolling)
                difference = db(np.abs(steady - other).max())
                with self.subTest(settings=settings, rolling=rolling):
                    self.assertLess(difference, SAME_DB, f"{effect}: {difference:.1f} dB apart")

    def test_turnaround(self):
        self.check("turnaround")

    def test_entrancer(self):
        self.check("entrancer")

    def test_genre_fx(self):
        self.check("genre")

    def test_dubstep(self):
        self.check("dubstep")


class Aliasing(_Rendered):
    """Drive and saturation stages don't fold more back into the audible band than they did."""

    def check(self, hz, column):
        self.feed(tone(hz))
        for case in ALIAS_CASES:
            effect, settings, limit = case[0], case[1], case[column]
            with self.subTest(effect=effect, settings=settings[-2:]):
                measured = alias_db(self.render(effect, settings, rolling=False)[:, 0], hz)
                self.assertLess(measured, limit, f"{effect} {settings[-2:]}: aliasing {measured:.1f} dB at {hz} Hz")

    def test_at_3_khz(self):
        self.check(3001, 2)

    def test_at_5_khz(self):
        self.check(5001, 3)


class WetDry(_Rendered):
    """The Entrancer's saturator filters its signal, so the dry side has to pass the same filter or the two comb."""

    def test_half_wet_keeps_the_highs(self):
        for hz in (1000, 8000, 12000, 16000):
            quiet = 0.02 * tone(hz)
            self.feed(quiet)
            y = self.render("entrancer", ["Saturation=0.001", "Wet/Dry Mix=0.5"], rolling=False)
            change = db(np.std(y[-RATE:, 0]) / np.std(quiet[-RATE:, 0]))
            with self.subTest(hz=hz):
                self.assertLess(abs(change), 0.1, f"{hz} Hz moved {change:.2f} dB")


if __name__ == "__main__":
    unittest.main()
