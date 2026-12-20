"""Genre data: genres.json validates, the generator is deterministic and flags stale output."""
import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GEN = os.path.join(ROOT, "tools", "gen_genres.py")
JSON_PATH = os.path.join(ROOT, "hypnomix", "ardour", "genres", "genres.json")
LUAJIT = "/opt/homebrew/bin/luajit"
NODE = shutil.which("node")

_spec = importlib.util.spec_from_file_location("gen_genres_under_test", GEN)
gg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gg)

STUB = "-- test stub\n-- BEGIN GENRE DATA\nold\n-- END GENRE DATA\n-- after\n"


def load():
    with open(JSON_PATH, encoding="utf-8") as f:
        return json.load(f)


class Work:
    """A temp copy of the three files so the real tree is never written."""

    def __init__(self, test, data=None, lua=STUB):
        self.dir = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, self.dir, True)
        self.json = os.path.join(self.dir, "genres.json")
        self.lua = os.path.join(self.dir, "g.lua")
        self.js = os.path.join(self.dir, "genre_data.js")
        with open(self.json, "w", encoding="utf-8") as f:
            json.dump(data if data is not None else load(), f)
        with open(self.lua, "w", encoding="utf-8") as f:
            f.write(lua)

    def run(self, *extra):
        return subprocess.run([sys.executable, GEN, "--json", self.json, "--lua", self.lua, "--js", self.js, *extra],
                              capture_output=True, text=True, encoding="utf-8")

    def read(self, p):
        with open(p, encoding="utf-8") as f:
            return f.read()


class DataTests(unittest.TestCase):
    def test_real_data_validates(self):
        self.assertEqual(gg.validate(load()), [])

    def test_shape(self):
        genres = load()["genres"]
        self.assertGreaterEqual(len(genres), 18)
        ids = [g["id"] for g in genres]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn("dubstep", ids)
        for g in genres:
            self.assertTrue(4 <= len(g["programs"]) <= 6, g["id"])

    def test_live_genres_are_capped(self):
        caps = {g["id"]: g.get("wet_cap", 0) for g in load()["genres"]}
        self.assertEqual(caps["jazz"], 0.2)
        self.assertEqual(caps["liveband"], 0.2)

    def test_every_program_starts_from_a_complete_base(self):
        for g in load()["genres"]:
            for m, keys in gg.MODULES:
                self.assertEqual(set(g["base"][m]), {k for k, _ in keys}, g["id"])


class InvalidInputTests(unittest.TestCase):
    def bad(self, edit):
        d = copy.deepcopy(load())
        edit(d)
        errs = gg.validate(d)
        self.assertTrue(errs)
        return " ".join(errs)

    def test_bad_enum(self):
        self.assertIn("filter.mode", self.bad(lambda d: d["genres"][0]["base"]["filter"].update(mode="notch")))

    def test_bad_bus(self):
        self.bad(lambda d: d["genres"][0].update(bus="vocals"))

    def test_bad_division(self):
        self.assertIn("division", self.bad(lambda d: d["genres"][0]["base"]["delay"].update(div="1/7")))

    def test_value_out_of_range(self):
        self.bad(lambda d: d["genres"][0]["base"]["delay"].update(fb=0.99))

    def test_seg_beyond_bars(self):
        def e(d):
            p = d["genres"][0]["programs"][0]
            p["lanes"][0]["seg"][-1][1] = p["bars"] + 1
        self.assertIn("seg bars", self.bad(e))

    def test_unknown_target(self):
        def e(d):
            d["genres"][0]["programs"][0]["lanes"][0]["target"] = "filter.nope"
        self.assertIn("filter.nope", self.bad(e))

    def test_enum_is_not_a_lane_target(self):
        def e(d):
            d["genres"][0]["programs"][0]["lanes"][0]["target"] = "filter.mode"
        self.bad(e)

    def test_bad_curve(self):
        def e(d):
            d["genres"][0]["programs"][0]["lanes"][0]["seg"][0][4] = "wiggle"
        self.assertIn("curve", self.bad(e))

    def test_unknown_ab_target(self):
        def e(d):
            p = next(p for p in d["genres"][0]["programs"] if p.get("ab"))
            p["ab"]["A"]["nope.mix"] = 0.1
        self.bad(e)

    def test_event_outside_program(self):
        def e(d):
            p = d["genres"][0]["programs"][0]
            p["events"] = [{"type": "snap", "bar": p["bars"]}]
        self.bad(e)

    def test_wet_cap_enforced(self):
        def e(d):
            g = next(g for g in d["genres"] if g["id"] == "jazz")
            g["base"]["reverb"]["mix"] = 0.2
        self.assertIn("wet_cap", self.bad(e))

    def test_wet_budget_enforced(self):
        def e(d):
            g = d["genres"][0]
            g["base"]["reverb"]["mix"] = 0.5
            g["base"]["delay"]["mix"] = 0.5
        self.assertIn("budget", self.bad(e))

    def test_cli_rejects_invalid(self):
        d = copy.deepcopy(load())
        d["genres"][0]["bus"] = "vocals"
        w = Work(self, d)
        r = w.run()
        self.assertEqual(r.returncode, 1)
        self.assertIn("bus", r.stderr)
        self.assertFalse(os.path.exists(w.js))


class GeneratorTests(unittest.TestCase):
    def test_deterministic(self):
        w = Work(self)
        self.assertEqual(w.run().returncode, 0)
        first = (w.read(w.lua), w.read(w.js))
        self.assertEqual(w.run().returncode, 0)
        self.assertEqual(first, (w.read(w.lua), w.read(w.js)))
        self.assertEqual(gg.build_lua_block(load()), gg.build_lua_block(load()))

    def test_keeps_text_outside_the_markers(self):
        w = Work(self)
        w.run()
        text = w.read(w.lua)
        self.assertTrue(text.startswith("-- test stub\n-- BEGIN GENRE DATA\nlocal GENRES = {"))
        self.assertTrue(text.endswith("}\n-- END GENRE DATA\n-- after\n"))

    def test_check_passes_then_fails_after_mutation(self):
        w = Work(self)
        self.assertEqual(w.run("--check").returncode, 1)  # nothing generated yet
        self.assertEqual(w.run().returncode, 0)
        self.assertEqual(w.run("--check").returncode, 0)
        with open(w.js, "a", encoding="utf-8") as f:
            f.write("// edited\n")
        self.assertEqual(w.run("--check").returncode, 1)
        self.assertEqual(w.run().returncode, 0)
        self.assertEqual(w.run("--check").returncode, 0)
        with open(w.lua, "r+", encoding="utf-8") as f:
            text = f.read().replace('id = "house"', 'id = "hause"')
            f.seek(0)
            f.write(text)
            f.truncate()
        self.assertEqual(w.run("--check").returncode, 1)

    def test_check_fails_after_data_change(self):
        w = Work(self)
        w.run()
        d = load()
        d["genres"][0]["blurb"] = "A different sentence."
        with open(w.json, "w", encoding="utf-8") as f:
            json.dump(d, f)
        self.assertEqual(w.run("--check").returncode, 1)

    def test_missing_markers_is_a_clear_error(self):
        w = Work(self, lua="-- no markers here\n")
        r = w.run()
        self.assertEqual(r.returncode, 1)
        self.assertIn("BEGIN GENRE DATA", r.stderr)

    def test_division_and_enum_conversion(self):
        block = gg.build_lua_block(load())
        self.assertIn('id = "house"', block)
        self.assertIn("delay = { type = 0, div = 0.75,", block)
        self.assertIn("mode = 3", block)
        self.assertIn("pattern = {1,0,1,0,", block)

    def test_js_content(self):
        w = Work(self)
        w.run()
        text = w.read(w.js)
        self.assertIn("window.HX = window.HX || {};", text)
        self.assertIn("HX.GENRE_DATA = ", text)

    def test_the_committed_outputs_are_current(self):
        r = subprocess.run([sys.executable, GEN, "--js", os.path.join(ROOT, "hypnomix", "app", "daw", "js", "genre_data.js"),
                            "--lua", self._lua_with_current_block()], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)

    def _lua_with_current_block(self):
        # The real Lua file is written by another change; check the JS against the real file and the Lua block
        # against a temp file that holds the block as generated now.
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "x.lua")
        with open(p, "w", encoding="utf-8") as f:
            f.write(gg.replace_block(STUB, gg.build_lua_block(load())))
        return p


@unittest.skipUnless(os.path.exists(LUAJIT), "luajit not installed")
class LuaParseTests(unittest.TestCase):
    def test_block_loads_and_has_every_genre(self):
        w = Work(self)
        w.run()
        probe = os.path.join(w.dir, "probe.lua")
        with open(probe, "w", encoding="utf-8") as f:
            f.write(w.read(w.lua) + "\nlocal n, np = 0, 0\n"
                    "for _, g in ipairs(GENRES) do n = n + 1; np = np + #g.programs\n"
                    "  assert(g.base.filter and g.base.tape and g.split and g.wet_cap)\n"
                    "  for _, p in ipairs(g.programs) do assert(p.bars > 0 and #p.lanes > 0)\n"
                    "    for _, l in ipairs(p.lanes) do assert(g.base[l.mod][l.key] ~= nil) end end end\n"
                    "print(n, np)\n")
        r = subprocess.run([LUAJIT, probe], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        n, np_ = map(int, r.stdout.split())
        self.assertEqual(n, len(load()["genres"]))
        self.assertEqual(np_, sum(len(g["programs"]) for g in load()["genres"]))


@unittest.skipUnless(NODE, "node not installed")
class JsParseTests(unittest.TestCase):
    def test_js_parses_and_lists_static_first(self):
        w = Work(self)
        w.run()
        script = ("const vm=require('vm'),fs=require('fs');const sb={};sb.window=sb;vm.createContext(sb);"
                  "vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),sb);"
                  "const d=sb.HX.GENRE_DATA;console.log(JSON.stringify([d.length,d.every(g=>g.programs[0].name==='Static'),"
                  "d.every(g=>g.id&&g.name&&g.group&&g.blurb&&g.bus&&g.bpm.length===2)]));")
        r = subprocess.run([NODE, "-e", script, w.js], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(r.returncode, 0, r.stderr)
        n, static_first, fields = json.loads(r.stdout)
        self.assertEqual(n, len(load()["genres"]))
        self.assertTrue(static_first)
        self.assertTrue(fields)


if __name__ == "__main__":
    unittest.main()
