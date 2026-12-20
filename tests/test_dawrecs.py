"""Quick Mix & Master: the plug-in checklist (hypnomix/app/dawrecs.py): the recommendations on the scan's findings,
the cleared ticks kept per scan folder, Apply adding only the ticked plug-ins in signal-flow order, and Undo."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import dawrecs as RC
from hypnomix.app import dawreview as DR
from hypnomix.app import server as SV
from tests.test_dawreview_groups import make_studio_session


class FakeStudio:
    """Just enough of the engine's tools for Apply and Undo; every call is kept."""

    def __init__(self, session):
        self.session = str(session)
        self.calls = []
        self.plugins = {"t-harm": [], "t-bass": [], "t-keys": [], "t-drums": [], "t-master": []}
        self.fail = set()

    def connected(self):
        return True

    def call(self, method, params=None, timeout=8.0):
        name, a = params["name"], params.get("arguments", {})
        self.calls.append((name, a))
        if name in self.fail:
            return {"isError": True, "content": [{"text": f"{name} failed"}]}
        out = {}
        if name == "tracks_list":
            out = dict(tracks=[dict(id=k, name=n, isMaster=(k == "t-master")) for k, n in
                               (("t-harm", "Harm"), ("t-keys", "Keys"), ("t-bass", "Bass"), ("t-drums", "Drums"),
                                ("t-master", "Master"))])
        elif name == "track_get_info":
            out = dict(plugins=[dict(index=i, name=n, uniqueId=u) for i, (n, u) in enumerate(self.plugins[a["id"]])])
        elif name == "plugin_add_by_plugin_id":
            pid = a["pluginId"]
            self.plugins[a["id"]].append((pid.split(":", 1)[1], pid.split(":", 1)[1]))
            out = dict(pluginIndex=len(self.plugins[a["id"]]) - 1)
        elif name == "plugin_get_description":
            out = dict(parameters=[dict(index=i, label=l, isInput=True, lower=lo, upper=hi) for i, (l, lo, hi) in enumerate(
                [("Ratio", 1, 20), ("Threshold", -60, 0), ("Attack", 0.1, 100), ("Release", 1, 2000), ("Ceiling", -12, 0),
                 ("True Peak", 0, 1), ("Frequency", 4000, 10000), ("Range", 0, 24), ("High Pass", 0, 1),
                 ("High Pass Frequency", 10, 20000)])])
        elif name == "session_list_snapshots":
            out = dict(snapshots=[dict(file=self.session, current=True)], dirty=False)
        elif name == "plugin_remove":
            self.plugins[a["id"]].pop(a["pluginIndex"])
        elif name == "plugin_reorder":
            self.plugins[a["id"]].insert(a["toIndex"], self.plugins[a["id"]].pop(a["fromIndex"]))
        return {"structuredContent": out}


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.home = Path(self.td.name).resolve()
        self.env = mock.patch.dict("os.environ", {"HYPNOMIX_APP_HOME": str(self.home / "app"),
                                                  "HYPNOMIX_HOME": str(self.home / "hm"), "HOME": str(self.home),
                                                  "USERPROFILE": str(self.home), "LOCALAPPDATA": str(self.home / "AppData" / "Local")})
        self.env.start()
        self.sess = make_studio_session(self.home, "Song")
        self.eng = FakeStudio(self.sess)
        self.p = mock.patch.object(DR, "_engine", lambda: self.eng)
        self.p.start()
        self.d = SV.work() / "scan" / "Song (DAW)"
        self.d.mkdir(parents=True)
        (self.d / "findings.json").write_text(json.dumps({"set": str(self.sess), "notes": [], "findings": []}), encoding="utf-8")
        (self.d / "daw-session.json").write_text(json.dumps(
            dict(session=str(self.sess), when=1, scan_mode="quick_mix", mix="")), encoding="utf-8")

    def tearDown(self):
        self.p.stop(); self.env.stop(); self.td.cleanup()

    def recs(self):
        return DR.handle_get(SV, "/api/dawreview/findings", {"dir": str(self.d)})[1]["recommendations"]

    def post(self, path, **body):
        return DR.handle_post(SV, "/api/dawreview/" + path, dict(body, dir=str(self.d)))[1]


class Recommendations(Base):
    def test_a_quick_mix_scan_carries_the_checklist_with_everything_ticked(self):
        r = self.recs()
        names = {c["track"]: [p["id"] for p in c["plugins"]] for c in r["tracks"]}
        self.assertIn("studio-compressor", names["Harm"])             # a harmony wants a compressor and a de-esser
        self.assertIn("hypnomix-deesser", names["Harm"])
        self.assertEqual(names["Harm"].index("studio-compressor") < names["Harm"].index("hypnomix-deesser"), True)
        self.assertEqual(names["Bass"], ["studio-compressor"])
        self.assertNotIn("Drums", names)
        self.assertEqual([p["id"] for p in r["master"]["plugins"]], ["hypnomix-limiter"])
        self.assertEqual(r["master"]["engine_track"], "Master")
        every = [p for c in r["tracks"] + [r["master"]] for p in c["plugins"]]
        self.assertTrue(every and all(p["checked"] and p["why"] and p["name"] for p in every))
        self.assertEqual(r["count"], len(every))
        for p in every:
            self.assertLessEqual(len(p["why"]), 152)

    def test_a_full_review_carries_the_checklist_too(self):
        for mode in ("mastering", "quick"):
            (self.d / "daw-session.json").write_text(json.dumps(dict(session=str(self.sess), when=1, scan_mode=mode)),
                                                     encoding="utf-8")
            r = DR.handle_get(SV, "/api/dawreview/findings", {"dir": str(self.d)})[1]
            self.assertEqual(r["scan_mode"], mode)
            self.assertGreater(r["recommendations"]["count"], 0)

    def test_a_plug_in_already_on_the_track_is_not_offered(self):
        text = self.sess.read_text(encoding="utf-8")
        proc = ('<Processor id="9001" name="HypnoMix De-esser" active="1" type="lv2" unique-id="urn:hypnomix:deess"'
                ' count="1" custom="0"/>')
        text = text.replace('<Route version="7003" id="200" name="Harm" default-type="audio" audio-playlist="500">',
                            '<Route version="7003" id="200" name="Harm" default-type="audio" audio-playlist="500">' + proc, 1)
        self.sess.write_text(text, encoding="utf-8")
        harm = next(c for c in self.recs()["tracks"] if c["track"] == "Harm")
        self.assertNotIn("hypnomix-deesser", [p["id"] for p in harm["plugins"]])

    def test_thin_and_phase_findings_offer_the_saturator_and_utility(self):
        (self.d / "findings.json").write_text(json.dumps({"set": str(self.sess), "notes": [], "findings": [
            dict(id="1", track="Bass", tool="qc", problem="Sounds thin and dull next to the rest"),
            dict(id="2", track="Main", tool="qc", problem="Bass is out of phase between the sides"),
            dict(id="3", track="Bass", tool="qc", problem="Steady hiss on the track"),
            dict(id="4", track="Ghost", tool="qc", problem="Sounds thin"),
        ]}), encoding="utf-8")
        r = self.recs()
        bass = next(c for c in r["tracks"] if c["track"] == "Bass")
        ids = [p["id"] for p in bass["plugins"]]
        self.assertIn("hypnomix-saturator", ids)
        self.assertLess(ids.index("hypnomix-saturator"), ids.index("studio-compressor"))
        self.assertIn("hypnomix-utility", [p["id"] for p in r["master"]["plugins"]])
        self.assertEqual([p["id"] for p in r["master"]["plugins"]][-1], "hypnomix-limiter")    # the ceiling stays last
        self.assertNotIn("Ghost", [c["track"] for c in r["tracks"]])                         # not in the session
        every = [p["id"] for c in r["tracks"] + [r["master"]] for p in c["plugins"]]
        self.assertFalse([i for i in every if "hiss" in i or "noise" in i])                   # no de-hiss in the engine
        self.assertEqual(RC.gentle_values("saturator", "bass")["Curve"], 0.0)

    def test_every_offered_plug_in_is_a_hypnomix_or_studio_engine_one(self):
        for job, e in RC.CATALOGUE.items():
            self.assertRegex(e["pid"], r"^lv2:urn:(hypnomix|ardour):")
            self.assertIn(job, RC.ORDER)
        for job, e in RC.NATIVE.items():
            self.assertIn(job, RC.ORDER)
            self.assertNotIn("pid", e)                      # a native plug-in's id comes from the engine, not from here

    def test_an_unreadable_session_gives_an_empty_list_not_an_error(self):
        self.sess.write_text("not xml", encoding="utf-8")
        r = RC.recommendations(SV, self.d, str(self.sess))
        self.assertEqual((r["tracks"], r["master"], r["count"]), ([], None, 0))


NATIVE_LIST = [dict(pluginId="vst3:aaa", uniqueId="aaa", type="vst3", name="HypnoChannel"),
               dict(pluginId="clap:com.hypnomix.channel", uniqueId="com.hypnomix.channel", type="clap", name="HypnoChannel"),
               dict(pluginId="clap:com.hypnomix.vocal", uniqueId="com.hypnomix.vocal", type="clap", name="HypnoVocal"),
               dict(pluginId="clap:com.hypnomix.master", uniqueId="com.hypnomix.master", type="clap", name="HypnoMaster")]


EXTRA_LIST = [dict(pluginId="lv2:urn:hypnomix:eq8", uniqueId="urn:hypnomix:eq8", type="lv2", name="HypnoMix EQ Eight"),
              dict(pluginId="lv2:urn:hypnomix:drumbuss", uniqueId="urn:hypnomix:drumbuss", type="lv2", name="HypnoMix Drum Buss"),
              dict(pluginId="lv2:urn:hypnomix:multiband", uniqueId="urn:hypnomix:multiband", type="lv2", name="HypnoMix Multiband"),
              dict(pluginId="clap:com.hypnomix.balance", uniqueId="com.hypnomix.balance", type="clap", name="HypnoBalance"),
              dict(pluginId="clap:com.hypnomix.harmony", uniqueId="com.hypnomix.harmony", type="clap", name="HypnoHarmony"),
              # instruments and creative effects: installed, but never offered
              dict(pluginId="clap:com.hypnomix.bass", uniqueId="com.hypnomix.bass", type="clap", name="HypnoBass"),
              dict(pluginId="clap:com.hypnomix.jam", uniqueId="com.hypnomix.jam", type="clap", name="HypnoJam"),
              dict(pluginId="clap:com.hypnomix.board", uniqueId="com.hypnomix.board", type="clap", name="HypnoBoard"),
              dict(pluginId="clap:com.hypnomix.hypnotizer", uniqueId="com.hypnomix.hypnotizer", type="clap", name="The Hypnotizer"),
              dict(pluginId="lv2:urn:hypnomix:vocoder", uniqueId="urn:hypnomix:vocoder", type="lv2", name="HypnoMix Vocoder"),
              dict(pluginId="lv2:urn:hypnomix:shifter", uniqueId="urn:hypnomix:shifter", type="lv2", name="HypnoMix Shifter")]
CREATIVE = {"hypnobass", "hypnojam", "hypnoboard", "hypnotizer", "hypnomix-vocoder", "hypnomix-shifter"}


def with_natives(eng, plugs=NATIVE_LIST):
    """The fake engine now lists these plug-ins as installed; adding one by id puts its id in the chain."""
    real = eng.call

    def call(method, params=None, timeout=8.0):
        if params["name"] == "plugin_list_available":
            eng.calls.append(("plugin_list_available", params.get("arguments", {})))
            return {"structuredContent": dict(plugins=list(plugs))}
        return real(method, params, timeout)
    eng.call = call


def all_plugins(r):
    return {c["track"]: {p["id"]: p for p in c["plugins"]} for c in r["tracks"] + ([r["master"]] if r["master"] else [])}


class ReadsTheSessionOnce(Base):
    def test_the_checklist_reads_the_session_file_once(self):
        from hypnomix import project as PJ
        real = PJ.load
        with mock.patch.object(PJ, "load", side_effect=real) as load, \
             mock.patch.object(RC, "native_installed", return_value={"hypnochannel": "x"}):
            self.recs()
            first = load.call_count
            self.recs()
        self.assertLessEqual(first, 2)                                          # the checklist once, the grid once (cached)
        self.assertEqual(load.call_count - first, 1)                            # a later build reads it once


class NativePlugins(Base):
    def test_nothing_native_is_offered_when_the_engine_does_not_list_it(self):
        with_natives(self.eng, [])
        every = {i for c in all_plugins(self.recs()).values() for i in c}
        self.assertFalse({"hypnochannel", "hypnovocal", "hypnomaster"} & every)

    def test_only_the_installed_ones_are_offered(self):
        with_natives(self.eng, [NATIVE_LIST[2]])               # just HypnoVocal
        r = all_plugins(self.recs())
        self.assertIn("hypnovocal", r["Harm"])
        self.assertNotIn("hypnochannel", r["Keys"] if "Keys" in r else {})
        self.assertNotIn("hypnomaster", r["Main"])

    def test_strip_on_instruments_vocal_on_vocals_and_the_stock_ones_it_replaces_are_left_out(self):
        with_natives(self.eng)
        r = all_plugins(self.recs())
        self.assertEqual(set(r["Bass"]), {"hypnochannel", "hypnomix-saturator"})     # the stock compressor is not stacked on top
        self.assertEqual(set(r["Drums"]), {"hypnochannel", "hypnomix-saturator"})    # a track with no other need still gets the strip
        self.assertFalse(r["Drums"]["hypnomix-saturator"]["checked"])                # the drum saturator starts unticked
        self.assertEqual(set(r["Harm"]), {"hypnovocal"})       # no stock compressor / de-esser either
        self.assertTrue(r["Bass"]["hypnochannel"]["checked"] and r["Harm"]["hypnovocal"]["checked"])
        self.assertIn("hypnomaster", r["Main"])
        order = [p["job"] for p in self.recs()["master"]["plugins"]]
        self.assertEqual(order[-1], "limiter")                  # the ceiling stays last
        self.assertLess(order.index("master"), order.index("limiter"))

    def test_hypnomaster_is_unticked_by_default_and_a_tick_is_kept(self):
        with_natives(self.eng)
        hm = all_plugins(self.recs())["Main"]["hypnomaster"]
        self.assertFalse(hm["checked"])
        self.assertIs(hm["default"], False)
        self.assertIn("Optional", hm["why"])
        self.post("recs_save", unchecked=[], ticked=[dict(track="Main", id="hypnomaster")])
        self.assertTrue(all_plugins(self.recs())["Main"]["hypnomaster"]["checked"])
        self.post("recs_save", unchecked=[dict(track="Bass", id="hypnochannel")])     # no `ticked`: the kept tick stays
        self.assertTrue(all_plugins(self.recs())["Main"]["hypnomaster"]["checked"])
        self.post("recs_save", unchecked=[], ticked=[])
        self.assertFalse(all_plugins(self.recs())["Main"]["hypnomaster"]["checked"])

    def test_apply_adds_the_engines_id_and_leaves_an_unticked_hypnomaster_out(self):
        with_natives(self.eng)
        out = self.post("recs_apply")
        ids = {(a["track"], a["id"]) for a in out["added"]}
        self.assertIn(("Bass", "hypnochannel"), ids)
        self.assertIn(("Harm", "hypnovocal"), ids)
        self.assertNotIn(("Main", "hypnomaster"), ids)
        self.assertEqual(self.eng.plugins["t-bass"], [("com.hypnomix.channel",) * 2, ("urn:hypnomix:saturator",) * 2])   # the CLAP, not the VST3
        self.assertEqual(self.eng.plugins["t-harm"], [("com.hypnomix.vocal",) * 2])
        self.assertEqual([n for n, _ in self.eng.plugins["t-master"]], ["urn:hypnomix:limiter"])

    def test_a_ticked_hypnomaster_goes_in_instead_of_the_stock_limiter(self):
        with_natives(self.eng)
        self.post("recs_apply", unchecked=[], ticked=[dict(track="Main", id="hypnomaster")])
        self.assertEqual([n for n, _ in self.eng.plugins["t-master"]], ["com.hypnomix.master"])      # one limiter stage only

    def plant_native_clap(self):
        from hypnomix.app import native_plugins as NPG
        d = NPG.target_dirs()["CLAP"]                          # where this OS's per-user CLAP folder is
        d.mkdir(parents=True)
        (d / "HypnoChannel.clap").mkdir()

    def test_with_no_engine_the_installed_bundles_decide(self):
        self.eng.connected = lambda: False
        r = RC.native_installed(self.eng)
        self.assertEqual(r, {})
        self.plant_native_clap()
        self.assertEqual(RC.native_installed(self.eng), {"HypnoChannel": ""})
        self.assertIn("hypnochannel", all_plugins(self.recs())["Bass"])           # offered, id found at Apply time
        self.assertNotIn("hypnovocal", all_plugins(self.recs())["Harm"])

    def test_a_native_with_no_engine_id_is_left_out_by_apply_not_guessed(self):
        self.plant_native_clap()
        out = self.post("recs_apply")                          # the engine lists nothing, the bundle is on disk
        self.assertTrue(any(s["id"] == "hypnochannel" and "not installed in the engine" in s["reason"] for s in out["skipped"]))
        self.assertFalse([n for n, _ in self.eng.plugins["t-bass"] if "channel" in n.lower()])

    def test_undo_takes_the_native_ones_away_too(self):
        with_natives(self.eng)
        self.post("recs_apply")
        self.post("recs_undo")
        self.assertEqual(sum(len(v) for v in self.eng.plugins.values()), 0)


class RoleChains(Base):
    """The in-house chain of each role (ROLE_CHAINS), installed ones only, stock ones as the fallback."""

    def chain(self, track):
        return [p["id"] for p in all_plugins(self.recs()).get(track, {}).values()]

    def test_the_chain_per_role_in_signal_order(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        r = all_plugins(self.recs())
        self.assertEqual(list(r["Harm"]), ["hypnovocal"])                                 # harmony part: no HypnoHarmony (lead only)
        self.assertEqual(list(r["Drums"]), ["hypnochannel", "hypnomix-saturator", "hypnomix-drumbuss"])   # kick/snare/drum bus get the buss
        self.assertEqual(list(r["Bass"]), ["hypnochannel", "hypnomix-saturator"])       # multiband only with a low-end finding
        self.assertEqual(list(r["Keys"]), ["hypnochannel", "hypnomix-saturator"])                              # HypnoChannel present: no EQ Eight
        self.assertEqual(list(r["Main"])[0], "hypnobalance")                             # the meter first, the ceiling last
        self.assertEqual(list(r["Main"])[-1], "hypnomix-limiter")
        self.assertLess(list(r["Main"]).index("hypnomix-multiband"), list(r["Main"]).index("hypnomaster"))
        for tr in r.values():
            for p in tr.values():
                self.assertTrue(p["why"].strip())                                         # every one says why

    def test_a_low_end_finding_adds_the_multiband_on_bass_and_a_tonal_one_ticks_it_on_main(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        self.assertFalse(all_plugins(self.recs())["Main"]["hypnomix-multiband"]["checked"])
        (self.d / "findings.json").write_text(json.dumps({"set": str(self.sess), "notes": [], "findings": [
            dict(id="1", track="Bass", tool="qc", problem="Muddy low end builds up"),
            dict(id="2", track="Main", tool="qc", problem="The tonal balance tilts bright")]}), encoding="utf-8")
        r = all_plugins(self.recs())
        self.assertIn("hypnomix-multiband", r["Bass"])
        self.assertTrue(r["Bass"]["hypnomix-multiband"]["checked"])
        self.assertTrue(r["Main"]["hypnomix-multiband"]["checked"])

    def test_hypnoharmony_is_for_a_lead_vocal_and_never_ticked(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        text = self.sess.read_text(encoding="utf-8").replace('name="Keys"', 'name="Lead Vox"', 1)
        self.sess.write_text(text, encoding="utf-8")
        r = all_plugins(self.recs())
        self.assertEqual(list(r["Lead Vox"]), ["hypnovocal", "hypnoharmony"])
        self.assertFalse(r["Lead Vox"]["hypnoharmony"]["checked"])
        self.assertNotIn("hypnoharmony", r["Harm"])
        step = next(x for x in RC.ROLE_CHAINS["vocal"] if x["job"] == "harmony")
        self.assertEqual((step["only"], step["on"]), ("lead vocal", False))

    def test_no_double_limiter_on_main(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        m = all_plugins(self.recs())["Main"]
        self.assertTrue(m["hypnomix-limiter"]["checked"] and not m["hypnomaster"]["checked"])
        self.post("recs_save", unchecked=[], ticked=[dict(track="Main", id="hypnomaster")])
        m = all_plugins(self.recs())["Main"]
        self.assertTrue(m["hypnomaster"]["checked"])
        self.assertFalse(m["hypnomix-limiter"]["checked"])
        self.assertIn("only one limiter", m["hypnomix-limiter"]["why"])
        self.assertEqual(sum(1 for p in m.values() if p["checked"] and p["job"] in ("limiter", "master")), 1)

    def test_creative_plug_ins_and_instruments_are_never_offered(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        every = {i for c in all_plugins(self.recs()).values() for i in c}
        self.assertFalse(CREATIVE & every)
        offered = [p for c in all_plugins(self.recs()).values() for p in c.values()]
        creative_jobs = [p for p in offered if p["job"] == "harmony"]
        self.assertTrue(all(not p["checked"] for p in creative_jobs))

    def test_stock_eq_and_compressor_are_the_fallback_when_nothing_in_house_is_installed(self):
        with_natives(self.eng, [])
        r = all_plugins(self.recs())
        self.assertIn("studio-compressor", r["Bass"])
        self.assertIn("studio-compressor", r["Harm"])
        self.assertIn("hypnomix-deesser", r["Harm"])
        self.assertNotIn("hypnochannel", r["Bass"])

    def test_the_in_house_eq_replaces_the_stock_one_when_there_is_no_strip(self):
        with_natives(self.eng, [EXTRA_LIST[0]])                     # only EQ Eight installed
        (self.d / "findings.json").write_text(json.dumps({"set": str(self.sess), "notes": [], "findings": [
            dict(id="x-2", tool="devices", kind="rumble", track="Keys", severity="medium", problem="rumble below 40 Hz",
                 fix="", applies="info")]}), encoding="utf-8")
        r = all_plugins(self.recs())
        self.assertIn("hypnomix-eq8", r["Keys"])
        self.assertNotIn("studio-eq", r["Keys"])

    def test_apply_adds_the_in_house_lv2_by_the_engines_own_id(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        self.post("recs_apply")
        self.assertIn(("urn:hypnomix:drumbuss",) * 2, self.eng.plugins["t-drums"])
        self.assertEqual([n for n, _ in self.eng.plugins["t-drums"]][0], "com.hypnomix.channel")


class ABTwins(Base):
    """A track marked as the original (A) copy of an A/B pair never gets a recommendation or a plug-in."""

    def mark_bass_as_twin(self):
        text = self.sess.read_text(encoding="utf-8")
        text = text.replace('<Route version="7003" id="400" name="Bass"', '<Route version="7003" id="400" name="Bass" hypnomix-ab="A" hypnomix-ab-of="999"', 1)
        self.sess.write_text(text, encoding="utf-8")

    def test_twins_get_no_card(self):
        with_natives(self.eng)
        self.assertIn("Bass", all_plugins(self.recs()))
        self.mark_bass_as_twin()
        r = all_plugins(self.recs())
        self.assertNotIn("Bass", r)
        self.assertIn("Harm", r)

    def test_apply_never_adds_to_a_twin_even_if_the_page_sends_a_stale_list(self):
        with_natives(self.eng)
        self.mark_bass_as_twin()
        out = self.post("recs_apply")
        self.assertEqual(self.eng.plugins["t-bass"], [])
        self.assertTrue(self.eng.plugins["t-harm"])
        self.assertFalse([a for a in out["added"] if a["track"] == "Bass"])

    def test_the_pairs_file_marks_twins_too(self):
        from hypnomix.project import ardour_ab as AB
        AB.pairs_path(self.sess).write_text(json.dumps({"pairs": [dict(b_id="1", b_name="Keys", a_id="2", a_name="Bass")]}), encoding="utf-8")
        self.assertEqual(RC.ab_twins(self.sess), {"bass"})
        self.assertNotIn("Bass", all_plugins(self.recs()))

    def test_a_stale_card_for_an_a_copy_is_skipped_by_name_in_the_engine(self):
        """Even with no marker file: "<track> (A)" next to "<track>" in the engine is a twin."""
        with_natives(self.eng)
        real = self.eng.call

        def call(method, params=None, timeout=8.0):
            r = real(method, params, timeout)
            if params["name"] == "tracks_list":
                r["structuredContent"]["tracks"].append(dict(id="t-bass-a", name="Bass (A)"))
                self.eng.plugins["t-bass-a"] = []
            return r
        self.eng.call = call
        self.post("recs_apply")
        self.assertEqual(self.eng.plugins["t-bass-a"], [])


class ApplyAllJoinsRecs(Base):
    def test_the_review_page_runs_the_recs_from_apply_all(self):
        js = (Path(DR.__file__).parent / "daw" / "js" / "review.js").read_text(encoding="utf-8")
        i = js.index("async function applyAll()")
        body = js[i:js.index("async function openSnap", i)]
        self.assertIn("HX.reviewRecs.applyQuiet(R.data)", body)
        self.assertLess(body.index("apply_live"), body.index("applyQuiet"))      # after the fixes, before the snapshot is saved
        self.assertLess(body.index("applyQuiet"), body.index("quickSnapshot"))

    def test_the_server_side_of_it_is_the_same_apply_with_a_backup_snapshot_and_undo(self):
        with_natives(self.eng)
        out = self.post("recs_apply", unchecked=[], ticked=[])
        self.assertTrue(out["snapshot"] and out["applied"])
        self.assertEqual([n for n, _ in self.eng.calls if n == "session_quick_snapshot"], ["session_quick_snapshot"])
        self.assertGreater(self.post("recs_undo")["undone"], 0)


class Persistence(Base):
    def test_cleared_ticks_are_kept_per_scan_folder_and_come_back_unchecked(self):
        out = self.post("recs_save", unchecked=[dict(track="Harm", id="hypnomix-deesser"), dict(track="Harm", id="hypnomix-deesser"),
                                                 "junk", dict(track=3, id="x")])
        self.assertEqual(out["unchecked"], [dict(track="Harm", id="hypnomix-deesser")])
        saved = json.loads((self.d / "recs-state.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["unchecked"], [dict(track="Harm", id="hypnomix-deesser")])
        harm = next(c for c in self.recs()["tracks"] if c["track"] == "Harm")
        state = {p["id"]: p["checked"] for p in harm["plugins"]}
        self.assertEqual((state["hypnomix-deesser"], state["studio-compressor"]), (False, True))

    def test_save_refuses_a_list_that_is_not_a_list(self):
        with self.assertRaises(ValueError):
            self.post("recs_save", unchecked="Harm")


class ApplyAndUndo(Base):
    def test_apply_adds_only_the_ticked_ones_in_signal_order_after_a_snapshot(self):
        self.post("recs_save", unchecked=[dict(track="Harm", id="hypnomix-deesser")])
        out = self.post("recs_apply")
        calls = [c for c in self.eng.calls if c[0] != "plugin_list_available"]      # a read of what is installed comes first
        self.assertEqual(calls[0][0], "session_quick_snapshot")
        self.assertIs(out["snapshot"], True)
        self.assertEqual(calls[0][1].get("switchToSnapshot"), False)
        added = {(a["track"], a["id"]) for a in out["added"]}
        self.assertIn(("Harm", "studio-compressor"), added)
        self.assertNotIn(("Harm", "hypnomix-deesser"), added)
        self.assertEqual([n for n, _ in self.eng.plugins["t-master"]], ["urn:hypnomix:limiter"])
        self.assertEqual(self.eng.plugins["t-harm"], [("urn:ardour:a-comp#stereo",) * 2])
        self.assertEqual(self.eng.plugins["t-drums"], [])
        placed = [a for n, a in self.eng.calls if n == "plugin_set_position"]
        self.assertTrue(placed and all(a["postFader"] is False for a in placed))   # before the fader
        sets = {(a["parameterIndex"], a["value"]) for n, a in self.eng.calls if n == "plugin_set_parameter_by_index_value"}
        self.assertIn((4, -1.0), sets)                                               # the limiter ceiling, gently
        self.assertTrue((self.d / "recs-applied.json").exists())

    def test_the_whole_chain_goes_in_eq_then_compressor_then_deesser(self):
        (self.d / "findings.json").write_text(json.dumps({"set": str(self.sess), "notes": [], "findings": [
            dict(id="x-1", tool="deess", kind="sibilance", track="Harm", severity="medium", problem="harsh S sounds",
                 fix="", applies="info"),
            dict(id="x-2", tool="devices", kind="rumble", track="Harm", severity="medium", problem="rumble below 40 Hz",
                 fix="", applies="info")]}), encoding="utf-8")
        harm = next(c for c in self.recs()["tracks"] if c["track"] == "Harm")
        order = [p["job"] for p in harm["plugins"]]
        self.assertEqual(order, sorted(order, key=RC.ORDER.index))
        self.post("recs_apply")
        names = [n for n, _ in self.eng.plugins["t-harm"]]
        self.assertEqual(names, [{"eq": "ardour:a-eq", "compressor": "ardour:a-comp#stereo", "deess": "hypnomix:deess"}
                                 .get(j, "?").join(["urn:", ""]) for j in order])

    def test_apply_twice_is_refused_and_undo_takes_them_all_away(self):
        self.post("recs_apply")
        with self.assertRaises(ValueError):
            self.post("recs_apply")
        out = self.post("recs_undo")
        self.assertEqual(out["errors"], [])
        self.assertGreater(out["undone"], 0)
        self.assertEqual(sum(len(v) for v in self.eng.plugins.values()), 0)
        self.assertFalse((self.d / "recs-applied.json").exists())
        self.assertEqual(self.post("recs_undo")["undone"], 0)
        self.post("recs_apply")                                       # and it can be applied again

    def test_a_plug_in_that_fails_is_reported_and_the_others_still_go_in(self):
        real = self.eng.call

        def call(method, params=None, timeout=8.0):
            a = params.get("arguments", {})
            if params["name"] == "plugin_add_by_plugin_id" and a.get("pluginId", "").endswith("deess"):
                return {"isError": True, "content": [{"text": "no such plug-in"}]}
            return real(method, params, timeout)
        self.eng.call = call
        out = self.post("recs_apply")
        self.assertTrue(any(s["id"] == "hypnomix-deesser" and "no such" in s["reason"] for s in out["skipped"]))
        self.assertTrue(any(a["id"] == "studio-compressor" for a in out["added"]))

    def test_nothing_ticked_changes_nothing(self):
        every = [dict(track=c["track"], id=p["id"]) for c in self.recs()["tracks"] + [self.recs()["master"]] for p in c["plugins"]]
        out = self.post("recs_apply", unchecked=every)
        self.assertEqual(out["added"], [])
        self.assertEqual([n for n, _ in self.eng.calls if n.startswith("plugin_") and n != "plugin_list_available"], [])
        self.assertFalse((self.d / "recs-applied.json").exists())

    def test_an_engine_that_is_off_is_a_plain_error(self):
        self.eng.connected = lambda: False
        with self.assertRaises(RuntimeError):
            self.post("recs_apply")


class OneLimiterOnMain(Base):
    """Main gets one limiter stage: a limiter or HypnoMaster already there counts, however the scan was made."""

    def put_on_main(self, name, uid):
        text = self.sess.read_text(encoding="utf-8")
        proc = '<Processor id="9101" name="%s" active="1" type="lv2" unique-id="%s" count="1" custom="0"/>' % (name, uid)
        key = '<Route version="7003" id="100" name="Master" default-type="audio">'
        self.assertIn(key, text)
        self.sess.write_text(text.replace(key, key + proc, 1), encoding="utf-8")

    def main_ids(self):
        return set(all_plugins(self.recs()).get("Main", {}))

    def test_a_rescan_with_hypnomaster_on_main_offers_no_limiter_and_no_second_hypnomaster(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        self.assertIn("hypnomix-limiter", self.main_ids())               # before: the usual offer
        self.put_on_main("HypnoMaster", "com.hypnomix.master")
        ids = self.main_ids()
        self.assertFalse({"hypnomix-limiter", "hypnomaster"} & ids)

    def test_a_limiter_already_on_main_means_no_second_one_and_no_hypnomaster(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        self.put_on_main("Pro Limiter", "vendor:pro-limiter")
        ids = self.main_ids()
        self.assertFalse({"hypnomix-limiter", "hypnomaster"} & ids)
        self.post("recs_save", unchecked=[], ticked=[dict(track="Main", id="hypnomaster")])
        self.assertNotIn("hypnomaster", self.main_ids())                 # even a saved tick cannot bring it back

    def test_apply_never_adds_a_limiter_when_the_engine_already_has_one_on_main(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)                 # a stale card: the session file shows no limiter
        self.eng.plugins["t-master"].append(("HypnoMaster", "com.hypnomix.master"))
        self.post("recs_save", unchecked=[], ticked=[dict(track="Main", id="hypnomaster")])
        out = self.post("recs_apply")
        self.assertFalse([n for n, u in self.eng.plugins["t-master"] if "limiter" in n.lower() + u.lower()])
        self.assertEqual([n for n, _ in self.eng.plugins["t-master"]].count("HypnoMaster"), 1)
        self.assertTrue(any(sk["track"] == "Main" and "already" in sk["reason"] for sk in out["skipped"]))

    def test_main_keeps_the_limiter_last_when_something_is_added_behind_it(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        self.put_on_main("Pro Limiter", "vendor:pro-limiter")
        self.eng.plugins["t-master"].append(("Pro Limiter", "vendor:pro-limiter"))
        out = self.post("recs_apply")
        self.assertEqual(out["warnings"], [])
        names = [n for n, _ in self.eng.plugins["t-master"]]
        self.assertEqual(names, ["com.hypnomix.balance", "Pro Limiter"])    # the meter went in front of the limiter
        self.assertTrue(any(n == "plugin_reorder" for n, _ in self.eng.calls))
        undo_ix = json.loads((self.d / "recs-applied.json").read_text(encoding="utf-8"))["undo_ops"][0]["arguments"]["pluginIndex"]
        self.assertEqual(undo_ix, 0)                                        # the number after the move

    def test_a_new_limiter_on_main_goes_in_last(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        out = self.post("recs_apply")
        self.assertEqual(out["warnings"], [])
        names = [n for n, _ in self.eng.plugins["t-master"]]
        self.assertEqual(names[-1], "urn:hypnomix:limiter")
        self.assertEqual(sum("limiter" in n for n in names), 1)

    def test_an_order_that_cannot_be_confirmed_is_said_not_claimed(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        self.put_on_main("Pro Limiter", "vendor:pro-limiter")
        self.eng.plugins["t-master"].append(("Pro Limiter", "vendor:pro-limiter"))
        real = self.eng.call

        def call(method, params=None, timeout=8.0):
            if params["name"] == "plugin_reorder":
                return {"isError": True, "content": [{"text": "no reorder here"}]}
            return real(method, params, timeout)
        self.eng.call = call
        out = self.post("recs_apply")
        self.assertTrue(out["warnings"] and "limiter is last" in out["warnings"][0]["reason"])
        self.assertTrue(out["added"])                                       # still added, and still undoable


class UndoChecksWhatItRemoves(Base):
    def apply_with_a_user_plug_in(self):
        with_natives(self.eng, NATIVE_LIST + EXTRA_LIST)
        self.eng.plugins["t-bass"].append(("My Own EQ", "vendor:my-eq"))
        out = self.post("recs_apply")
        self.assertTrue(len(self.eng.plugins["t-bass"]) > 1 and out["added"])

    def test_undo_after_a_reorder_removes_the_right_plug_ins(self):
        self.apply_with_a_user_plug_in()
        self.eng.plugins["t-bass"].append(self.eng.plugins["t-bass"].pop(0))     # the person moved their own one to the end
        self.eng.plugins["t-bass"].insert(0, self.eng.plugins["t-bass"].pop())   # ... then back to the front
        out = self.post("recs_undo")
        self.assertEqual(out["errors"], [])
        self.assertEqual(self.eng.plugins["t-bass"], [("My Own EQ", "vendor:my-eq")])
        self.assertEqual(self.eng.plugins["t-master"], [])
        self.assertFalse((self.d / "recs-applied.json").exists())

    def test_undo_refuses_when_more_than_one_plug_in_has_the_name(self):
        self.apply_with_a_user_plug_in()
        added = self.eng.plugins["t-bass"][1:]
        self.eng.plugins["t-bass"] = [("Front One", "vendor:front")] * len(added) + added[:1] * 2   # that name is there twice, off its number
        before = list(self.eng.plugins["t-bass"])
        out = self.post("recs_undo")
        self.assertEqual(self.eng.plugins["t-bass"], before)                    # nothing of theirs was removed
        self.assertTrue(any("nothing was removed" in e for e in out["errors"]))
        self.assertTrue((self.d / "recs-applied.json").exists())                # the steps that did not run are kept

    def test_undo_treats_a_plug_in_taken_away_by_hand_as_done(self):
        self.apply_with_a_user_plug_in()
        self.eng.plugins["t-bass"] = [("Another Of Mine", "vendor:other")] * 3   # nothing HypnoMix added is left there
        before = list(self.eng.plugins["t-bass"])
        out = self.post("recs_undo")
        self.assertEqual(self.eng.plugins["t-bass"], before)                    # nothing of theirs was removed
        self.assertTrue(any("already gone" in n for n in out["notes"]))
        self.assertFalse((self.d / "recs-applied.json").exists())               # the record is cleared
        self.assertEqual(self.post("recs_apply")["ok"], True)                   # so Apply works again

    def test_undo_keeps_the_record_when_the_engine_does_not_list_the_plug_ins(self):
        self.post("recs_apply")
        real = self.eng.call

        def no_list(method, params=None, timeout=8.0):
            if params["name"] == "track_get_info":
                return {"structuredContent": {}}                                # a reply without a plug-in list
            return real(method, params, timeout)
        before = {k: list(v) for k, v in self.eng.plugins.items()}
        with mock.patch.object(self.eng, "call", side_effect=no_list):
            out = self.post("recs_undo")
        self.assertEqual(self.eng.plugins, before)                              # nothing removed
        self.assertFalse(any("already gone" in n for n in out["notes"]))        # and not mistaken for "taken away by hand"
        self.assertTrue(out["errors"])
        self.assertTrue((self.d / "recs-applied.json").exists())                # Undo can run again later

    def test_a_legacy_step_without_a_name_is_recovered_from_the_saved_items(self):
        self.post("recs_apply")
        f = self.d / "recs-applied.json"
        a = json.loads(f.read_text(encoding="utf-8"))
        for op in a["undo_ops"]:
            op.pop("name", None)
        f.write_text(json.dumps(a), encoding="utf-8")
        out = self.post("recs_undo")
        self.assertEqual(out["errors"], [])
        self.assertEqual(sum(len(v) for v in self.eng.plugins.values()), 0)
        self.assertFalse(f.exists())

    def test_undo_finds_a_moved_plug_in_by_name_when_only_one_has_it(self):
        self.apply_with_a_user_plug_in()
        added = self.eng.plugins["t-bass"][:]
        self.eng.plugins["t-bass"] = [("Front One", "vendor:front")] + added      # everything shifted by one
        out = self.post("recs_undo")
        self.assertEqual(out["errors"], [])
        self.assertEqual(self.eng.plugins["t-bass"], [("Front One", "vendor:front"), ("My Own EQ", "vendor:my-eq")])

    def test_a_saved_step_without_a_recoverable_name_removes_nothing_and_clears_the_record(self):
        self.post("recs_apply")
        f = self.d / "recs-applied.json"
        a = json.loads(f.read_text(encoding="utf-8"))
        for op in a["undo_ops"]:
            op.pop("name", None)
        for it in a["items"]:
            it.pop("engine_name", None)
        f.write_text(json.dumps(a), encoding="utf-8")
        have = sum(len(v) for v in self.eng.plugins.values())
        out = self.post("recs_undo")
        self.assertEqual(sum(len(v) for v in self.eng.plugins.values()), have)
        self.assertEqual(out["undone"], 0)
        self.assertTrue(any("could not confirm" in n and "left it alone" in n for n in out["notes"]))
        self.assertFalse(f.exists())
        self.post("recs_apply")                                                 # Apply is not blocked any more

    def _undo_with_the_bass_track_deleted(self, error="Route not found: t-bass", listed=False):
        self.apply_with_a_user_plug_in()
        real = self.eng.call

        def bass_gone(method, params=None, timeout=8.0):
            if params["name"] == "track_get_info" and params["arguments"].get("id") == "t-bass":
                return {"isError": True, "content": [{"text": error}]}
            r = real(method, params, timeout)
            if params["name"] == "tracks_list" and not listed:
                r["structuredContent"]["tracks"] = [t for t in r["structuredContent"]["tracks"] if t["id"] != "t-bass"]
            return r
        with mock.patch.object(self.eng, "call", side_effect=bass_gone):
            return self.post("recs_undo")

    def _kept(self, out):
        self.assertTrue(out["errors"])
        self.assertFalse(any("no longer in the session" in n for n in out["notes"]))
        self.assertTrue((self.d / "recs-applied.json").exists())

    def test_an_engine_without_the_tool_is_not_a_deleted_track(self):
        self._kept(self._undo_with_the_bass_track_deleted(error="Method not found"))

    def test_when_the_engine_does_not_say_which_snapshot_is_open_the_record_is_kept(self):
        apply_ = self.apply_with_a_user_plug_in

        def apply_then_break():
            apply_()
            self.eng.fail.add("session_list_snapshots")
        self.apply_with_a_user_plug_in = apply_then_break
        try:
            self._kept(self._undo_with_the_bass_track_deleted())
        finally:
            self.eng.fail.discard("session_list_snapshots")

    def test_a_track_the_engine_still_lists_is_not_deleted(self):
        self._kept(self._undo_with_the_bass_track_deleted(listed=True))

    def test_undo_after_the_whole_track_was_deleted_is_done_not_stuck(self):
        out = self._undo_with_the_bass_track_deleted()
        self.assertEqual(out["errors"], [])
        self.assertTrue(any("track is no longer in the session" in n for n in out["notes"]))
        self.assertFalse((self.d / "recs-applied.json").exists())               # the record is cleared, Apply works again

    def test_a_missing_track_in_another_snapshot_keeps_the_error_and_the_record(self):
        real = self.eng.session
        apply_ = self.apply_with_a_user_plug_in

        def apply_then_switch():                                                # Apply in the scanned snapshot, then
            apply_()                                                            # open another one in the same folder
            rec = json.loads((self.d / "recs-applied.json").read_text(encoding="utf-8"))
            self.assertEqual(rec["session"], real)
            self.eng.session = str(Path(real).with_name("Other Snapshot.ardour"))
        self.apply_with_a_user_plug_in = apply_then_switch
        try:
            self._kept(self._undo_with_the_bass_track_deleted())
        finally:
            self.eng.session = real


if __name__ == "__main__":
    unittest.main()


class QuickMixScanSpeed(unittest.TestCase):
    """The mix group runs its tools side by side, and a Quick Mix & Master scan leaves the translation check out."""

    def _run(self, quick):
        import argparse
        import threading
        import time
        from hypnomix.workflow import scan as SC
        seen, lock = [], threading.Lock()

        def hx(tool, *args, **kw):
            with lock:
                seen.append(tool)
            time.sleep(0.3)
            return 0, f"{tool} ok -14.0 LUFS, TP -1.5 dBTP"
        a = argparse.Namespace(mix="m.wav", like=None, quick_mix=quick, no_profile=True)
        with tempfile.TemporaryDirectory() as td, mock.patch.object(SC, "hx", hx), \
                mock.patch.object(SC, "_prepare_scan_audio", lambda p, od, sub="": Path(p)), \
                mock.patch("hypnomix.ears.sections.analyse", lambda *x, **k: {"findings": []}):
            t0 = time.time()
            f, notes = SC.g_mix("x.ardour", Path(td), a, tempo=120.0)
            return time.time() - t0, seen, f, notes

    def test_tools_overlap_and_order_of_findings_is_unchanged(self):
        secs, seen, f, _ = self._run(False)
        self.assertEqual(sorted(seen), ["measure", "qc", "translate"])
        self.assertLess(secs, 0.8)                                   # three 0.3 s tools: side by side, not 0.9 s in a row
        self.assertEqual([x["id"] for x in f if x["id"].startswith("mix-") and x["id"][4:].isdigit()],
                         ["mix-1", "mix-2", "mix-3"])

    def test_quick_mix_leaves_out_the_translation_check_and_says_so(self):
        _, seen, f, notes = self._run(True)
        self.assertEqual(sorted(seen), ["measure", "qc"])
        self.assertFalse(any(x.get("tool") == "translate" for x in f))
        self.assertTrue(any("translation check" in n for n in notes))

    def test_the_review_passes_quick_mix_to_the_scan_command(self):
        src = Path(DR.__file__).read_text(encoding="utf-8")
        self.assertIn('scan_cmd.append("--quick-mix")', src)
