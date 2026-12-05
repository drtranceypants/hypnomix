"""HypnoMix Genre FX (Lua DSP): parses, has the fixed 26-port table, and renders cleanly offline under luajit."""
import math
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from hypnomix.ardour import install as ardour_install

REPO = Path(__file__).resolve().parent.parent
PLUGIN = REPO / "hypnomix" / "ardour" / "lua" / "hypnomix_genre.lua"
HARNESS = REPO / "tools" / "genre_run.lua"
LUAJIT = shutil.which("luajit") or ("/opt/homebrew/bin/luajit" if os.path.exists("/opt/homebrew/bin/luajit") else None)

SR = 48000
BPM = 124
# (name, min, max, default); None = not fixed by the table (Genre's max follows the data, Split Hz allows 0 = genre value)
PORTS = [
    ("Genre", 0, None, 0), ("Program", 0, 7, 1), ("Intensity", 0, 1, 0.6), ("Phrase Bars", 0, 5, 0),
    ("Call & Response", 0, 1, 0.5), ("Throw Chance", 0, 1, 0.5), ("Dry/Wet", 0, 1, 1), ("Keep Lows", 0, 1, 1),
    ("Split Hz", None, 200, 110), ("Host BPM", 40, 240, 120),
    ("Filter", -1, 1, 0), ("Drive", -1, 1, 0), ("Crush", -1, 1, 0), ("Mod", -1, 1, 0), ("Tremolo", -1, 1, 0),
    ("Gate", -1, 1, 0), ("Delay", -1, 1, 0), ("Reverb", -1, 1, 0), ("Pump", -1, 1, 0), ("Width", -1, 1, 0),
    ("Tape", -1, 1, 0), ("Glue", -1, 1, 0), ("Ceiling dB", -6, 0, -1),
    ("Throw Now", 0, 1000, 0), ("Tape Stop Now", 0, 1000, 0), ("Snap Home", 0, 1000, 0),
]
CEIL_DB = -1.0


def _db(v):
    return 20.0 * math.log10(max(float(v), 1e-12))


def _synth(sec=8.0):
    """Noise bed, two tones and a kick on every beat, peaking around -6 dBFS."""
    n = int(sec * SR)
    rng = np.random.default_rng(7)
    t = np.arange(n) / SR
    x = 0.05 * rng.standard_normal((n, 2))
    x[:, 0] += 0.12 * np.sin(2 * np.pi * 440 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.7 * t))
    x[:, 1] += 0.12 * np.sin(2 * np.pi * 660 * t)
    beat = 60.0 / BPM
    for k in range(int(sec / beat) + 1):
        i = int(k * beat * SR)
        ln = min(int(0.25 * SR), n - i)
        if ln <= 0:
            break
        tt = np.arange(ln) / SR
        kick = np.sin(2 * np.pi * (50 * tt + 3 * (1 - np.exp(-tt * 30)))) * np.exp(-tt * 14)
        x[i:i + ln, :] += 0.35 * kick[:, None]
    return (x / np.abs(x).max() * 0.5).astype("<f4")


@unittest.skipUnless(LUAJIT, "luajit not installed")
class TestGenreLua(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory(prefix="hx-test-genre-")
        cls.x = _synth()
        cls.in_path = Path(cls.td.name) / "in.f32"
        cls.x.tofile(cls.in_path)
        import json
        data = json.loads((REPO / "hypnomix" / "ardour" / "genres" / "genres.json").read_text(encoding="utf-8"))["genres"]
        cls.n_genres = len(data)
        cls.n_progs = [len(g["programs"]) for g in data]
        cls.cache = {}

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def render(self, params, sr=SR):
        if params in self.cache:
            return self.cache[params]
        out = Path(self.td.name) / ("out%d.f32" % len(self.cache))
        r = subprocess.run([LUAJIT, str(HARNESS), str(PLUGIN), str(self.in_path), str(out), str(sr), str(BPM), params],
                           capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        rt = float(r.stderr.strip().split("rt_factor=")[1].split()[0])
        y = np.fromfile(out, dtype="<f4").reshape(-1, 2)
        self.cache[params] = (y, rt)
        return y, rt

    def test_file_parses(self):
        r = subprocess.run([LUAJIT, "-bl", str(PLUGIN)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_data_markers_present(self):
        src = PLUGIN.read_text(encoding="utf-8")
        self.assertIn("-- BEGIN GENRE DATA", src)
        self.assertIn("-- END GENRE DATA", src)
        self.assertLess(src.index("-- BEGIN GENRE DATA"), src.index("local GENRES = {"))
        self.assertLess(src.index("local GENRES = {"), src.index("-- END GENRE DATA"))
        self.assertIn("time.tempo", src)

    def test_port_table(self):
        code = ("ardour = function() end; dofile(%r); "
                "for i, p in ipairs(dsp_params()) do print(i - 1 .. '\\t' .. p.name .. '\\t' .. tostring(p.min) .. '\\t' "
                ".. tostring(p.max) .. '\\t' .. tostring(p.default)) end") % str(PLUGIN)
        r = subprocess.run([LUAJIT, "-e", code], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = [ln.split("\t") for ln in r.stdout.strip().splitlines()]
        self.assertEqual(len(rows), 26)
        for (ix, name, lo, hi, de), want in zip(rows, PORTS):
            self.assertEqual(name, want[0], "port %s" % ix)
            if want[1] is not None:
                self.assertEqual(float(lo), want[1], name)
            if want[2] is not None:
                self.assertEqual(float(hi), want[2], name)
            self.assertAlmostEqual(float(de), want[3], places=6, msg=name)
        self.assertEqual(float(rows[0][3]), self.n_genres - 1)

    def test_every_genre_and_program_renders_cleanly(self):
        rms_in = float(np.sqrt((self.x.astype(np.float64) ** 2).mean()))
        for g in range(self.n_genres):
            for p in range(3):
                with self.subTest(genre=g, program=p):
                    y, rt = self.render("0=%d,1=%d" % (g, p))
                    self.assertEqual(y.shape, self.x.shape)
                    self.assertTrue(np.isfinite(y).all())
                    self.assertLessEqual(_db(np.abs(y).max()), CEIL_DB + 0.1)
                    d = _db(np.sqrt((y.astype(np.float64) ** 2).mean())) - _db(rms_in)
                    self.assertLess(abs(d), 6.0, "level moved %.1f dB" % d)
                    self.assertLess(rt, 0.35, "rt_factor %.3f" % rt)

    def test_programs_evolve(self):
        # Every genre has at least one program that audibly departs from Static within 8 s and keeps moving.
        for g in range(self.n_genres):
            static, _ = self.render("0=%d,1=0" % g)
            best = None
            for p in range(1, min(3, self.n_progs[g]) + 1):
                y, _ = self.render("0=%d,1=%d" % (g, p))
                wins = []
                for i in range(8):
                    s = slice(i * SR, (i + 1) * SR)
                    wins.append(_db(np.sqrt(((y[s] - static[s]).astype(np.float64) ** 2).mean())))
                if best is None or max(wins) > max(best):
                    best = wins
            with self.subTest(genre=g):
                self.assertGreater(max(best), -50.0, best)
                self.assertGreater(max(best) - min(best), 3.0, best)

    def test_throw_now_counter_changes_output(self):
        base, _ = self.render("0=0,1=0")
        thrown, _ = self.render("0=0,1=0,23=1@2.0")
        a, b = int(1.9 * SR), int(2.5 * SR)
        self.assertLess(_db(np.abs(thrown[:a] - base[:a]).max()), -90.0)
        self.assertGreater(_db(np.abs(thrown[b:] - base[b:]).max()), -50.0)

    def test_tape_stop_counter_changes_output(self):
        base, _ = self.render("0=0,1=0")
        stopped, _ = self.render("0=0,1=0,24=1@2.0")
        a, b = int(1.9 * SR), int(2.6 * SR)
        self.assertLess(_db(np.abs(stopped[:a] - base[:a]).max()), -90.0)
        self.assertGreater(_db(np.abs(stopped[b:] - base[b:]).max()), -30.0)

    def test_dry_wet_zero_leaves_the_signal_alone(self):
        y, _ = self.render("0=0,1=1,6=0,7=0")
        self.assertTrue(np.allclose(y, self.x, atol=1e-4))

    def test_silence_stays_finite(self):
        sil = Path(self.td.name) / "sil.f32"
        np.zeros((SR * 2, 2), dtype="<f4").tofile(sil)
        out = Path(self.td.name) / "sil_out.f32"
        for g in range(self.n_genres):
            r = subprocess.run([LUAJIT, str(HARNESS), str(PLUGIN), str(sil), str(out), str(SR), str(BPM),
                                "0=%d,1=2,2=1" % g], capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            y = np.fromfile(out, dtype="<f4")
            self.assertTrue(np.isfinite(y).all())
            self.assertLess(_db(np.abs(y).max()), -20.0)

    def test_genre_change_resets_cleanly(self):
        y, _ = self.render("0=0,1=2,0=1@3.0")
        self.assertTrue(np.isfinite(y).all())
        self.assertLessEqual(_db(np.abs(y).max()), CEIL_DB + 0.1)


class TestGenreInstall(unittest.TestCase):
    def test_install_lists_the_plugin(self):
        self.assertIn("hypnomix_genre.lua", ardour_install.LUA_FILES)
        self.assertTrue((ardour_install.LUA_DSP_DIR / "hypnomix_genre.lua").is_file())


if __name__ == "__main__":
    unittest.main()
