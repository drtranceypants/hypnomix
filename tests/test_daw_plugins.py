"""HypnoMix Studio's plug-in panels and descriptions (hypnomix/app/daw_plugins.py, the page's live.js and devices.js).

What a plug-in is, in 1 to 3 words, comes from a table for the stock plug-ins, a table for the Store's catalogue,
the plug-in's own category, a word of its name, or its kind, in that order, and never claims more than that. What
its controls are (unit, default, group, presets) is read from the plug-in's own files: an LV2 bundle's Turtle, a Lua
script's tables. The bundles and scripts here are made up for the test; the same readers were run on the engine
0.2.0 add-on's own files when this was written (every control of the 9 ACE LV2 plug-ins matched).

The page's part is checked by RUNNING its functions in Node.js or JavaScriptCore; without either the test skips and
says so."""
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw_plugins as P
from tests import _jscheck


def _bump_mtime(path, delta_ns=2_000_000_000):
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + delta_ns))

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"

MANIFEST = """@prefix lv2: <http://lv2plug.in/ns/lv2core#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix pset: <http://lv2plug.in/ns/ext/presets#> .
<urn:test:comp> a lv2:Plugin ; rdfs:seeAlso <comp.ttl> .
<urn:test:comp#loud> a pset:Preset ; lv2:appliesTo <urn:test:comp> ; rdfs:seeAlso <presets.ttl> .
"""
PLUGIN = """@prefix lv2: <http://lv2plug.in/ns/lv2core#> .
@prefix doap: <http://usefulinc.com/ns/doap#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix unit: <http://lv2plug.in/ns/extensions/units#> .
@prefix pg: <http://lv2plug.in/ns/ext/port-groups#> .
@prefix pprop: <http://lv2plug.in/ns/ext/port-props#> .
<urn:test:comp#detector> a pg:Group ; lv2:symbol "det" ; rdfs:label "Detector" .
<urn:test:comp> a lv2:Plugin , lv2:CompressorPlugin ; doap:name "Test Comp" ;
  lv2:optionalFeature <http://harrisonconsoles.com/lv2/inlinedisplay#queue_draw> ;
  lv2:extensionData <http://harrisonconsoles.com/lv2/inlinedisplay#interface> ;
  lv2:port [ a lv2:InputPort , lv2:ControlPort ; lv2:index 0 ; lv2:symbol "att" ; lv2:name "Attack" ;
      lv2:default 10.0 ; lv2:minimum 0.1 ; lv2:maximum 100.0 ; unit:unit unit:ms ;
      pg:group <urn:test:comp#detector> ; rdfs:comment "How fast it clamps down." ] ,
    [ a lv2:InputPort , lv2:ControlPort ; lv2:index 1 ; lv2:symbol "thr" ; lv2:name "Threshold" ;
      lv2:default -12 ; lv2:minimum -60 ; lv2:maximum 0 ; unit:unit unit:db ] ,
    [ a lv2:InputPort , lv2:ControlPort ; lv2:index 2 ; lv2:symbol "rat" ; lv2:name "Ratio" ;
      lv2:default 4 ; unit:unit [ a unit:Unit ; unit:render "%.1f :1" ] ] ,
    [ a lv2:OutputPort , lv2:ControlPort ; lv2:index 3 ; lv2:symbol "gr" ; lv2:name "Gain Reduction" ; unit:unit unit:db ] ,
    [ a lv2:InputPort , lv2:AudioPort ; lv2:index 4 ; lv2:symbol "in" ; lv2:name "In" ] .
"""
PRESETS = """@prefix lv2: <http://lv2plug.in/ns/lv2core#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix pset: <http://lv2plug.in/ns/ext/presets#> .
<urn:test:comp#loud> a pset:Preset ; lv2:appliesTo <urn:test:comp> ; rdfs:label "Loud" ;
  lv2:port [ lv2:symbol "att" ; pset:value 2.5 ] , [ lv2:symbol "thr" ; pset:value -24 ] , [ lv2:symbol "nope" ; pset:value 1 ] .
"""
LUA = """ardour { ["type"] = "dsp", name = "Test Tone", category = "Instrument" }
function dsp_ioconfig () return { { audio_in = 0, audio_out = 1 } } end
function dsp_params ()
  return {
    { ["type"] = "input", name = "Frequency", min = 20, max = 20000, default = 1000, unit = "Hz", logarithmic = true, doc = "Pitch of the tone" },
    { ["type"] = "input", name = "Level", min = -60, max = 0, default = -18, unit = "dB" },
    { ["type"] = "input", name = "Shape", min = 0, max = 1, default = 0, enum = true, scalepoints = { ["Sine"] = 0, ["Square"] = 1 } },
    { ["type"] = "output", name = "Peak", min = -60, max = 0 },
  }
end
function presets ()
  return {
    { name = "Quiet 440", params = { Frequency = 440, Level = -40, Shape = 0, ["Not There"] = 1 } },
    { name = "Loud square", params = { Shape = 1, Level = -6 } },
  }
end
function render_inline (ctx, w, max_h) return { w, 10 } end
"""


class Describe(unittest.TestCase):
    def test_a_stock_plug_in_is_what_the_table_says(self):
        self.assertEqual(P.describe({"name": "ACE Reverb", "typeLabel": "LV2", "category": "Plugin"}), ("room reverb", "stock"))
        for name, what in P.STOCK.items():
            self.assertTrue(1 <= len(what.split()) <= 3, (name, what))

    def test_every_store_plug_in_has_a_description(self):
        cat = json.loads((ROOT / "hypnomix" / "store" / "catalogue.json").read_text(encoding="utf-8"))["items"]
        for it in cat:
            if it["kind"] not in ("effect", "synth", "instrument"):
                continue
            self.assertIn(it["id"], P.KNOWN, it["id"])
            what, src = P.describe({"name": it["name"], "typeLabel": "VST3", "category": ""})
            self.assertEqual(src, "store", it["name"])
            self.assertTrue(1 <= len(what.split()) <= 3, (it["name"], what))
        for rows in P.KNOWN.values():
            for start, what in rows:
                self.assertEqual(start, start.lower().strip())
                self.assertTrue(1 <= len(what.split()) <= 3, what)

    def test_a_short_known_name_must_be_the_whole_name(self):
        short = [s for rows in P.KNOWN.values() for s, _ in rows if len(s) < 6]
        for s in short:
            self.assertNotEqual(P.describe({"name": s + "works deluxe", "typeLabel": "VST3"})[1], "store", s)

    def test_an_unknown_plug_in_gets_its_own_category_then_a_name_word_then_its_kind(self):
        self.assertEqual(P.describe({"name": "Zzyx", "typeLabel": "VST3", "category": "Fx|Reverb"}), ("reverb", "category"))
        self.assertEqual(P.describe({"name": "Zzyx", "typeLabel": "LV2", "category": "Plugin"}, "CompressorPlugin")[1], "category")
        self.assertEqual(P.describe({"name": "Zzyx Delay", "typeLabel": "AU", "category": "Effect"})[1], "name")
        self.assertEqual(P.describe({"name": "Zzyx", "typeLabel": "AU", "category": "", "isInstrument": True}), ("instrument", "kind"))
        self.assertEqual(P.describe({"name": "Zzyx", "typeLabel": "Lua", "needsMidiInput": True, "nInputs": {"audio": 0}}), ("MIDI effect", "kind"))
        self.assertEqual(P.describe({"name": "Zzyx", "typeLabel": "VST3", "category": "Fx"}), ("effect", "kind"))

    def test_the_tables_name_no_home_folder(self):
        text = Path(P.__file__).read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"/Users/\w|/home/\w|C:\\\\Users", text))

    def test_mpe_notes_are_only_for_stock_built_in_instruments(self):
        for name, note in P.MPE_NOTES.items():
            self.assertIn(name, P.STOCK, name)
            self.assertLessEqual(len(note), 80, (name, note))
        plugins = [
            {"pluginId": "lv2:fluid", "uniqueId": "urn:ardour:a-fluidsynth", "typeLabel": "LV2", "name": "ACE Fluid Synth", "category": "Plugin"},
            {"pluginId": "lv2:rsynth", "uniqueId": "urn:ardour:reasonablesynth", "typeLabel": "LV2", "name": "ACE Reasonable Synth", "category": "Plugin"},
            {"pluginId": "vst3:fluid", "uniqueId": "vst3:fluid", "typeLabel": "VST3", "name": "ACE Fluid Synth", "category": "Instrument"},
            {"pluginId": "vst3:surge", "uniqueId": "vst3:surge", "typeLabel": "VST3", "name": "Surge XT", "category": "Instrument"},
        ]
        w = P.catalogue(plugins, dirs=[])["what"]
        self.assertEqual(w["lv2:fluid"]["mpe"], P.MPE_NOTES["ACE Fluid Synth"])
        self.assertEqual(w["lv2:rsynth"]["mpe"], P.MPE_NOTES["ACE Reasonable Synth"])
        self.assertNotIn("mpe", w["vst3:fluid"])
        self.assertEqual(w["vst3:surge"]["from"], "store")
        self.assertNotIn("mpe", w["vst3:surge"])


class Lv2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="hypnomix-")
        self.addCleanup(self.tmp.cleanup)
        self.bundle = Path(self.tmp.name) / "comp.lv2"
        self.bundle.mkdir()
        for name, text in (("manifest.ttl", MANIFEST), ("comp.ttl", PLUGIN), ("presets.ttl", PRESETS)):
            (self.bundle / name).write_text(text, encoding="utf-8")

    def test_units_defaults_groups_and_words_come_from_the_bundle(self):
        m = P.lv2_bundle(self.bundle)["urn:test:comp"]
        self.assertEqual(m["by"], "port")
        self.assertTrue(m["inline"])
        self.assertIn("Compressor", m["klass"])
        att, thr, rat = m["params"]["0"], m["params"]["1"], m["params"]["2"]
        self.assertEqual((att["def"], att["unit"], att["group"]), (10.0, "ms", "Detector"))
        self.assertIn("clamps", att["doc"])
        self.assertEqual((thr["def"], thr["unit"]), (-12, "dB"))
        self.assertEqual((rat["def"], rat["unit"]), (4, ":1"))
        self.assertEqual(m["params"]["3"]["unit"], "dB")
        self.assertNotIn("4", m["params"])                       # an audio port is not a control

    def test_a_preset_is_values_by_port_and_leaves_out_what_it_cannot_place(self):
        m = P.lv2_bundle(self.bundle)["urn:test:comp"]
        self.assertEqual(m["presets"], [{"name": "Loud", "values": [["0", 2.5], ["1", -24]]}])

    def test_a_broken_bundle_is_no_plug_in_not_an_error(self):
        (self.bundle / "comp.ttl").write_text("@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n<urn:test:comp> lv2:port [ [ [ \"", encoding="utf-8")
        self.assertIsInstance(P.lv2_bundle(self.bundle), dict)
        self.assertEqual(P.lv2_bundle(Path(self.tmp.name) / "none.lv2"), {})

    def test_the_catalogue_joins_the_engines_list_with_the_files(self):
        lua = Path(self.tmp.name) / "tone.lua"
        lua.write_text(LUA, encoding="utf-8")
        plugins = [{"pluginId": "lv2:urn:test:comp", "uniqueId": "urn:test:comp", "typeLabel": "LV2", "name": "Test Comp", "category": "Plugin"},
                   {"pluginId": "lua:tone", "uniqueId": "tone", "typeLabel": "Lua", "name": "Test Tone", "category": "Instrument", "path": str(lua)},
                   {"pluginId": "vst3:x", "uniqueId": "x", "typeLabel": "VST3", "name": "Zzyx", "category": "Fx|Delay"}]
        c = P.catalogue(plugins, dirs=[self.tmp.name])
        self.assertEqual(c["what"]["lv2:urn:test:comp"], {"what": "compressor", "from": "category"})
        self.assertEqual(c["what"]["vst3:x"]["what"], "delay")
        self.assertEqual(sorted(c["meta"]), ["tone", "urn:test:comp"])
        json.dumps(c)                                            # it goes to the page as JSON

    def test_the_answer_is_kept_until_the_engines_list_changes(self):
        calls = []

        def engine(method, params):
            calls.append(params["name"])
            return {"structuredContent": {"plugins": [{"pluginId": "vst3:x", "uniqueId": "x", "typeLabel": "VST3", "name": "Zzyx", "category": "Fx|Reverb"}]}}
        a, b = P.for_engine(engine, "none"), P.for_engine(engine, "none")
        self.assertIs(a, b)
        self.assertEqual(a["what"]["vst3:x"]["what"], "reverb")
        self.assertEqual(calls, ["plugin_list_available"] * 2)

    def test_lv2_bundle_caches_by_mtime_and_invalidates_on_change(self):
        single = Path(self.tmp.name) / "single.lv2"
        single.mkdir()
        single_ttl = single / "comp.ttl"
        single_ttl.write_text(PLUGIN, encoding="utf-8")

        with mock.patch.object(P, "parse_turtle", wraps=P.parse_turtle) as parse_mock:
            m1 = P.lv2_bundle(single)
            m2 = P.lv2_bundle(single)
            self.assertEqual(parse_mock.call_count, 1)
            self.assertEqual(m1, m2)
            self.assertIsNot(m1, m2)
            m2["urn:test:comp"] = {"tampered": True}
            self.assertEqual(P.lv2_bundle(single)["urn:test:comp"]["params"]["0"]["def"], 10.0)
            self.assertEqual(parse_mock.call_count, 1)

        plugins = [{"pluginId": "lv2:urn:test:comp", "uniqueId": "urn:test:comp", "typeLabel": "LV2", "name": "Test Comp", "category": "Plugin"}]
        cat_dir = Path(self.tmp.name) / "cat"
        cat_bundle = cat_dir / "comp.lv2"
        cat_bundle.mkdir(parents=True)
        for name, text in (("manifest.ttl", MANIFEST), ("comp.ttl", PLUGIN), ("presets.ttl", PRESETS)):
            (cat_bundle / name).write_text(text, encoding="utf-8")

        with mock.patch.object(P, "parse_turtle", wraps=P.parse_turtle) as parse_mock:
            c1 = P.catalogue(plugins, dirs=[cat_dir])
            first_calls = parse_mock.call_count
            self.assertEqual(first_calls, 3)
            c2 = P.catalogue(plugins, dirs=[cat_dir])
            self.assertEqual(parse_mock.call_count, first_calls)
            self.assertEqual(c1, c2)

            comp_ttl = cat_bundle / "comp.ttl"
            comp_ttl.write_text(PLUGIN.replace("lv2:default 10.0", "lv2:default 25.0"), encoding="utf-8")
            _bump_mtime(comp_ttl)
            c3 = P.catalogue(plugins, dirs=[cat_dir])
            self.assertEqual(parse_mock.call_count, first_calls + 3)
            self.assertEqual(c3["meta"]["urn:test:comp"]["params"]["0"]["def"], 25.0)

            # Size-only change with original mtime restored also invalidates cache
            st_before = comp_ttl.stat()
            comp_ttl.write_text(PLUGIN.replace("lv2:default 10.0", "lv2:default 125.0"), encoding="utf-8")
            os.utime(comp_ttl, ns=(st_before.st_atime_ns, st_before.st_mtime_ns))
            c4 = P.lv2_bundle(cat_bundle)
            self.assertEqual(parse_mock.call_count, first_calls + 6)
            self.assertEqual(c4["urn:test:comp"]["params"]["0"]["def"], 125.0)

            # Adding and removing a .ttl file in a bundle invalidates cache
            extra_ttl = single / "presets.ttl"
            extra_ttl.write_text(PRESETS, encoding="utf-8")
            with_presets = P.lv2_bundle(single)
            self.assertEqual(len(with_presets["urn:test:comp"]["presets"]), 1)
            extra_ttl.unlink()
            without_presets = P.lv2_bundle(single)
            self.assertEqual(without_presets["urn:test:comp"]["presets"], [])

    def test_lv2_bundle_missing_empty_and_unreadable_do_not_poison_cache(self):
        late = Path(self.tmp.name) / "late.lv2"
        self.assertEqual(P.lv2_bundle(late), {})
        late.mkdir()
        (late / "comp.ttl").write_text(PLUGIN, encoding="utf-8")
        self.assertIn("urn:test:comp", P.lv2_bundle(late))

        empty = Path(self.tmp.name) / "empty.lv2"
        empty.mkdir()
        self.assertEqual(P.lv2_bundle(empty), {})
        (empty / "comp.ttl").write_text(PLUGIN, encoding="utf-8")
        self.assertIn("urn:test:comp", P.lv2_bundle(empty))

        perm = Path(self.tmp.name) / "perm.lv2"
        perm.mkdir()
        (perm / "comp.ttl").write_text(PLUGIN, encoding="utf-8")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("denied")):
            self.assertEqual(P.lv2_bundle(perm), {})
        self.assertIn("urn:test:comp", P.lv2_bundle(perm))

    def test_for_engine_with_lv2_and_lua_reenters_lock_cleanly(self):
        prev = dict(P._cache)
        self.addCleanup(lambda: P._cache.update(prev))
        lua = Path(self.tmp.name) / "tone.lua"
        lua.write_text(LUA, encoding="utf-8")

        def engine(method, params):
            return {"structuredContent": {"plugins": [
                {"pluginId": "lv2:urn:test:comp", "uniqueId": "urn:test:comp", "typeLabel": "LV2", "name": "Test Comp", "category": "Plugin"},
                {"pluginId": "lua:tone", "uniqueId": "tone", "typeLabel": "Lua", "name": "Test Tone", "category": "Instrument", "path": str(lua)},
            ]}}

        with mock.patch.object(P, "lv2_dirs", return_value=[self.tmp.name]):
            res = P.for_engine(engine, "test-reentrant-lock")
        self.assertEqual(sorted(res["meta"]), ["tone", "urn:test:comp"])


class Review1(unittest.TestCase):
    """Review round 1: hostile input always returns, and one bad bundle never empties the answer."""
    def test_lua_reader_returns_on_unterminated_and_level_long_strings(self):
        for body in ('{ { name = "A", doc = [[ never closed, default = 1 },\n }',
                     '{ { name = "A", doc = [==[ has ]] inside, default = 1 },\n }',
                     '{ x = f([[ open', '{ ' + '{ ' * 5000, '{ --[==[ open comment', '{ "a' + "\\" * 10):
            P._lua_table("function dsp_params ()\n return " + body + "\nend\n", "dsp_params")     # must return, whatever it gives
        ok = P._lua_table('function dsp_params ()\n return { { name = "A", doc = [==[ has [[ and ]] inside ]==], default = 1 },\n }\nend\n', "dsp_params")
        self.assertEqual(ok[0]["doc"], " has [[ and ]] inside ")
        self.assertEqual(ok[0]["default"], 1)

    def test_lua_reader_stops_at_its_step_cap(self):
        r = P._Lua("x", 0)
        r.cap = 3
        with self.assertRaises(ValueError):
            for _ in range(10):
                r.tick()

    def test_a_broken_bundle_beside_a_good_one_keeps_the_good_one(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
            root = Path(tmp)
            for name, ttl in (("a-bad.lv2", "<a> <b> " + "[ <c> " * 3000 + "1" + " ]" * 3000 + " ."), ("b-good.lv2", PLUGIN)):
                (root / name).mkdir()
                (root / name / "m.ttl").write_text(ttl, encoding="utf-8")
            r = P.catalogue([{"type": "lv2", "uniqueId": "urn:test:comp", "pluginId": "c", "name": "C"}], dirs=[root])
            self.assertIn("urn:test:comp", r["meta"])
            rel = P.catalogue([{"type": "lv2", "uniqueId": "urn:test:comp", "pluginId": "c", "name": "C"}], dirs=[Path(tmp).relative_to(Path(tmp).anchor)])
            self.assertIn("c", rel["what"])                                  # a relative folder does not raise

    def test_deep_nesting_does_not_raise(self):
        P.parse_turtle("<a> <b> " + "[ <c> " * 3000 + "1" + " ]" * 3000 + " .", P.Graph(), "file:///x/")

    def test_a_custom_units_escaped_percent_reads_as_one(self):
        g = P.Graph()
        P.parse_turtle('@prefix unit: <http://lv2plug.in/ns/extensions/units#> .\n<u> unit:render "%f %%" .', g, "file:///x/")
        self.assertEqual(P._unit(g, ("iri", "file:///x/u"))[0], "%")


class Lua(unittest.TestCase):
    def test_a_scripts_tables_give_units_defaults_and_presets_by_place(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
            f = Path(tmp) / "tone.lua"
            f.write_text(LUA, encoding="utf-8")
            m = P.lua_script(f)
        self.assertEqual(m["by"], "index")
        self.assertTrue(m["inline"])
        self.assertEqual(m["names"][:3], ["Frequency", "Level", "Shape"])
        fr = m["params"]["0"]
        self.assertEqual((fr["name"], fr["def"], fr["unit"], fr["doc"]), ("Frequency", 1000, "Hz", "Pitch of the tone"))
        self.assertEqual(m["params"]["1"]["unit"], "dB")
        self.assertEqual([p["name"] for p in m["presets"]], ["Quiet 440", "Loud square"])
        self.assertEqual(m["presets"][0]["values"], [["0", 440], ["1", -40], ["2", 0]])

    def test_a_script_that_builds_its_controls_in_code_gives_nothing_rather_than_a_guess(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
            f = Path(tmp) / "made.lua"
            f.write_text('ardour { ["type"] = "dsp", name = "Made" }\nfunction dsp_params ()\n  local t = {}\n'
                         '  for i = 1, 4 do t[i] = { ["type"] = "input", name = "P" .. i, min = 0, max = 1, default = 0 } end\n  return t\nend\n', encoding="utf-8")
            m = P.lua_script(f)
        self.assertFalse((m or {}).get("params"))

    def test_lua_script_caches_by_mtime_and_invalidates_on_change(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
            f = Path(tmp) / "tone.lua"
            f.write_text(LUA, encoding="utf-8")
            with mock.patch.object(P, "_lua_table", wraps=P._lua_table) as table_mock:
                m1 = P.lua_script(f)
                first_calls = table_mock.call_count
                self.assertEqual(first_calls, 2)
                m2 = P.lua_script(f)
                self.assertEqual(table_mock.call_count, first_calls)
                self.assertEqual(m1, m2)
                self.assertIsNot(m1, m2)
                m2["klass"] = "tampered"
                self.assertEqual(P.lua_script(f)["klass"], "")
                self.assertEqual(table_mock.call_count, first_calls)

                updated = LUA.replace("default = 1000", "default = 880").replace("Frequency = 440", "Frequency = 220")
                f.write_text(updated, encoding="utf-8")
                _bump_mtime(f)
                m3 = P.lua_script(f)
                self.assertEqual(table_mock.call_count, first_calls + 2)
                self.assertEqual(m3["params"]["0"]["def"], 880)
                self.assertEqual(m3["presets"][0]["values"][0], ["0", 220])

    def test_lua_script_missing_unreadable_and_cache_bounds_and_threads(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
            root = Path(tmp)
            f = root / "late.lua"
            self.assertIsNone(P.lua_script(f))
            f.write_text("function dsp_params () return nil end\n", encoding="utf-8")
            with mock.patch.object(P, "_lua_table", wraps=P._lua_table) as table_mock:
                self.assertIsNone(P.lua_script(f))
                self.assertEqual(table_mock.call_count, 1)
                self.assertIsNone(P.lua_script(f))
                self.assertEqual(table_mock.call_count, 1)

            f.write_text(LUA, encoding="utf-8")
            _bump_mtime(f)
            self.assertEqual(P.lua_script(f)["params"]["0"]["def"], 1000)

            perm = root / "perm.lua"
            perm.write_text(LUA, encoding="utf-8")
            with mock.patch.object(Path, "read_text", side_effect=PermissionError("denied")):
                self.assertIsNone(P.lua_script(perm))
            self.assertEqual(P.lua_script(perm)["params"]["0"]["def"], 1000)

            # Cache bounds & concurrent access
            saved_lv2, saved_lua = dict(P._lv2_cache), dict(P._lua_cache)

            def _restore():
                with P._lock:
                    P._lv2_cache.clear()
                    P._lv2_cache.update(saved_lv2)
                    P._lua_cache.clear()
                    P._lua_cache.update(saved_lua)

            self.addCleanup(_restore)
            for i in range(P._CACHE_MAX + 10):
                b = root / f"b{i}.lv2"
                b.mkdir()
                P.lv2_bundle(b)
                lf = root / f"s{i}.lua"
                lf.write_text(f"function dsp_params () return {{ {{ name = 'P{i}', default = {i} }} }} end\n", encoding="utf-8")
                P.lua_script(lf)
            self.assertEqual(len(P._lv2_cache), P._CACHE_MAX)
            self.assertEqual(len(P._lua_cache), P._CACHE_MAX)

            errors = []
            bundle = root / "threads.lv2"
            bundle.mkdir()
            (bundle / "comp.ttl").write_text(PLUGIN, encoding="utf-8")

            def worker():
                try:
                    for _ in range(10):
                        assert "urn:test:comp" in P.lv2_bundle(bundle)
                        assert P.lua_script(perm)["params"]["0"]["def"] == 1000
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])


class Route(unittest.TestCase):
    def test_the_route_answers_empty_without_an_engine(self):
        from hypnomix.app import daw as DW
        code, r = DW.handle_post("/api/daw/plugins", {})
        self.assertEqual(code, 200)
        self.assertEqual((r["what"], r["meta"]), ({}, {}))


HARNESS = r"""
var print = (typeof print === 'function') ? print : function (s) { console.log(s); };
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
window.addEventListener = function () {};
var document = window.document = { addEventListener: function () {} };
var HX = window.HX = { S: { ui: {} }, h: function () { return {}; }, on: function () {}, clamp: function (v, a, b) { return Math.max(a, Math.min(b, v)); } };
"""
CHECKS = r"""
var out = {};
/* live.js: one control of the engine's description, with and without what the plug-in's files declare */
var portMeta = { by: 'port', params: { '7': { unit: 'ms', def: 10, doc: 'fast', group: 'Detector' }, '8': { def: 999 } } };
out.withMeta = paramFrom({ label: 'Attack', index: 0, controlId: 7, lower: 0.1, upper: 100, flags: 4, currentValue: 3 }, portMeta);
out.defOutside = paramFrom({ label: 'Thing', index: 1, controlId: 8, lower: 0, upper: 1, flags: 0, currentValue: 0 }, portMeta).def;
out.guess = paramFrom({ label: 'Threshold', index: 0, controlId: 0, lower: -60, upper: 0, flags: 0, currentValue: 0 }, null).unit;
out.noGuess = paramFrom({ label: 'Threshold', index: 0, controlId: 0, lower: -60, upper: 0, flags: 0, currentValue: 0 }, { by: 'port', params: {} }).unit;
out.fmtUnit = paramFrom({ label: 'X', index: 0, controlId: 0, lower: 0, upper: 1, flags: 0, currentValue: 0, printFmt: '%.1f Hz' }, null).unit;
out.pcUnit = paramFrom({ label: 'X', index: 0, controlId: 0, lower: 0, upper: 100, flags: 0, currentValue: 0, printFmt: '%.1f%%' }, null).unit;
out.ratio = paramFrom({ label: 'Ratio', index: 0, controlId: 0, lower: 1, upper: 20, flags: 0, currentValue: 4 }, { by: 'port', params: {} }).unit;
var en = paramFrom({ label: 'Slope', index: 0, controlId: 0, lower: 0, upper: 2, flags: 3, currentValue: 0, scalePoints: [{ label: '24', value: 1 }, { label: '12', value: 0 }, { label: '48', value: 2 }] }, null);
out.menu = [!!en.menu, en.points.map(function (p) { return p.label; }).join()];
var rng = paramFrom({ label: 'Range', index: 0, controlId: 0, lower: 0, upper: 60, flags: 0, currentValue: 60, scalePoints: [{ label: 'Off', value: 60 }] }, null);
out.marks = [!!rng.menu, !!rng.points, rng.marks.length];
out.toggle = paramFrom({ label: 'Enable', index: 0, controlId: 0, lower: 0, upper: 1, flags: 66, currentValue: 1 }, null).toggle;
var lua = { by: 'index', params: { '0': { name: 'Level', unit: 'dB', def: -18 } } };
out.luaMatch = paramFrom({ label: 'Level', index: 0, controlId: 0, lower: -60, upper: 0, flags: 0 }, lua).def;
out.luaOther = paramFrom({ label: 'Other', index: 0, controlId: 0, lower: -60, upper: 0, flags: 0 }, lua).def;

/* devices.js: groups, the EQ's curve, the compressor's curve */
function dev(names, uid) { return { real: true, loaded: true, uid: uid, params: names.map(function (n) { return typeof n === 'string' ? { n: n, v: 0, min: 0, max: 1 } : n; }) }; }
function shape(d) { return HX.devGroups(d).map(function (g) { return g.name + ':' + g.items.map(function (x) { return x.short || x.p.n; }).join('|'); }); }
out.small = shape(dev(['Blend', 'Room Size', 'Enable']));
out.bands = shape(dev(['Frequency L', 'Gain L', 'Frequency 1', 'Gain 1', 'Bandwidth 1', 'Frequency 2', 'Gain 2', 'Bandwidth 2', 'Master Gain', 'Enable',
  'High Pass', 'High Pass Frequency', 'High Pass Slope']));
out.named = shape(dev([{ n: 'a', group: 'Gate' }, { n: 'b', group: 'Gate' }, { n: 'c' }, { n: 'd', group: 'Limiter' }]));
var all = 0; HX.devGroups(dev(Array.apply(null, Array(61)).map(function (_, i) { return 'P' + i; }))).forEach(function (g) { all += g.items.length; });
out.every = all;
function eq(set) { var base = { 'Enable': 1, 'Master Gain': 0, 'Filter 2': 1, 'Frequency 2': 1000, 'Gain 2': 0, 'Bandwidth 2': 1, 'High Pass': 0, 'High Pass Frequency': 100, 'High Pass Slope': 12 };
  for (var k in set) base[k] = set[k]; return { params: Object.keys(base).map(function (n) { return { n: n, v: base[n] }; }) }; }
var r2 = function (x) { return Math.round(x * 100) / 100; };
out.eqFlat = r2(HX.eqResponseDb(eq({}), 1000));
out.eqBell = [r2(HX.eqResponseDb(eq({ 'Gain 2': -6 }), 1000)), Math.abs(HX.eqResponseDb(eq({ 'Gain 2': -6 }), 60)) < 0.3];
out.eqOff = r2(HX.eqResponseDb(eq({ 'Gain 2': -6, 'Enable': 0 }), 1000));
out.eqHp = [r2(HX.eqResponseDb(eq({ 'High Pass': 1 }), 100)), HX.eqResponseDb(eq({ 'High Pass': 1 }), 25) < -20, HX.eqResponseDb(eq({ 'High Pass': 1, 'High Pass Slope': 48 }), 50) < -40];
out.eqMaster = r2(HX.eqResponseDb(eq({ 'Master Gain': 3 }), 1000));
var comp = { uid: 'urn:ardour:a-comp', params: [{ n: 'Threshold', v: -20 }, { n: 'Ratio', v: 4 }, { n: 'Knee', v: 0 }, { n: 'Makeup', v: 2 }] };
out.comp = [HX.dynOutDb(comp, -40), HX.dynOutDb(comp, -20), HX.dynOutDb(comp, 0)];
var exp = { uid: 'urn:ardour:a-exp', params: [{ n: 'Threshold', v: -20 }, { n: 'Ratio', v: 2 }, { n: 'Knee', v: 0 }, { n: 'Makeup', v: 0 }] };
out.exp = [HX.dynOutDb(exp, -10), HX.dynOutDb(exp, -30)];
print(JSON.stringify(out));
"""


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = None

    def run_js(self):
        if Page.out is None:
            run = _jscheck.need_runner(self)
            live = (JS / "live.js").read_text(encoding="utf-8")
            a, b = live.index("  const F_ENUM = 1"), live.index("  function outFrom(")
            src = HARNESS + live[a:b] + (JS / "devices.js").read_text(encoding="utf-8") + CHECKS
            with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
                f = Path(tmp) / "check.js"
                f.write_text(src, encoding="utf-8")
                r = subprocess.run(run + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            Page.out = json.loads(r.stdout.strip().splitlines()[-1])
        return Page.out

    def test_a_percent_unit_from_a_printf_format_reads_percent_not_two(self):
        self.assertEqual(self.run_js()["pcUnit"], "%")

    def test_a_group_header_still_works_after_all_and_the_open_rule_says_so(self):
        dev = (JS / "devices.js").read_text(encoding="utf-8")
        self.assertIn("const open = !fold || gi === 0 || (og === undefined ? !!d.expanded : !!og);", dev)
        self.assertNotIn("(d.openGroups && d.openGroups[g.name]) || d.expanded", dev)

    def test_a_control_takes_its_unit_default_group_and_words_from_the_plug_in(self):
        o = self.run_js()
        m = o["withMeta"]
        self.assertEqual((m["unit"], m["def"], m["doc"], m["group"], m["log"]), ("ms", 10, "fast", "Detector", True))
        self.assertIsNone(o.get("defOutside"))                   # a default outside the range is not a reset target
        self.assertEqual(o["luaMatch"], -18)
        self.assertIsNone(o.get("luaOther"))                     # by place only when the name there is the script's

    def test_a_unit_is_guessed_from_the_label_only_when_the_plug_in_declares_nothing(self):
        o = self.run_js()
        self.assertEqual((o["guess"], o["noGuess"], o["fmtUnit"], o["ratio"]), ("dB", "", "Hz", ":1"))

    def test_a_choice_is_a_menu_and_a_range_with_one_named_value_stays_a_knob(self):
        o = self.run_js()
        self.assertEqual(o["menu"], [True, "12,24,48"])
        self.assertEqual(o["marks"], [False, False, 1])
        self.assertTrue(o["toggle"])

    def test_controls_are_grouped_and_none_is_left_out(self):
        o = self.run_js()
        self.assertEqual(o["small"], [":Blend|Room Size"])             # its own Enable is the header's Active button
        self.assertEqual(o["bands"], [":Master Gain", "Band L:Frequency|Gain", "Band 1:Frequency|Gain|Bandwidth",
                                      "Band 2:Frequency|Gain|Bandwidth", "High Pass:High Pass|Frequency|Slope"])
        self.assertEqual(o["named"], [":c", "Gate:a|b", "Limiter:d"])
        self.assertEqual(o["every"], 61)

    def test_the_eq_picture_is_the_curve_of_its_settings(self):
        o = self.run_js()
        self.assertEqual((o["eqFlat"], o["eqOff"], o["eqMaster"]), (0, 0, 3))
        self.assertEqual(o["eqBell"], [-6, True])
        self.assertEqual(o["eqHp"], [-3.01, True, True])

    def test_the_compressor_picture_is_its_threshold_ratio_and_makeup(self):
        o = self.run_js()
        self.assertEqual(o["comp"], [-38, -18, -13])              # under the threshold 1:1, above it 4:1, plus 2 dB makeup
        self.assertEqual(o["exp"], [-10, -40])                    # the expander pushes what is under the threshold down 2:1

    def test_the_page_shows_and_searches_the_description(self):
        br = (JS / "browser.js").read_text(encoding="utf-8")
        self.assertIn("+ ' ' + what(it.name) +", br)
        self.assertIn("matchesTokens(hay, toks)", br)
        self.assertIn("h('span.what', null, w)", br)
        dv = (JS / "devices.js").read_text(encoding="utf-8")
        for word in ("span.dev-what", "button.dev-pre", "'Default settings'", "reset: p.def"):
            self.assertIn(word, dv, word)
        live = (JS / "live.js").read_text(encoding="utf-8")
        self.assertNotIn(".slice(0, 8)", live[live.index("const F_ENUM"):])      # no panel stops at eight controls
        self.assertIn("p.mpe = w.mpe || ''", live)
        self.assertIn("L.mpeFor =", live)
        self.assertIn("p.mpe ? p.mpe + ' · ' : ''", dv)
        self.assertIn("mpe ? ' · ' + mpe : ''", dv)


if __name__ == "__main__":
    unittest.main()
