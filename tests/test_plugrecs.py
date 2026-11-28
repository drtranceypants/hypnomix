"""plugrecs: needs from roles and findings, coverage, formats, store fallback, JSON shape, and one command run."""
import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from hypnomix.project.model import Device, Project, Track
from hypnomix.session import plugrecs as R

CAT = [dict(id="zl-equalizer-2", name="ZL Equalizer 2", formats=["VST3", "AU"]),
       dict(id="zl-compressor", name="ZL Compressor", formats=["VST3", "AU"]),
       dict(id="master-me", name="master_me", formats=["VST3", "AU", "CLAP", "LV2"]),
       dict(id="noise-repellent", name="Noise Repellent", formats=["VST3", "AU", "LV2"]),
       dict(id="rnnoise-voice", name="Real-time Noise Suppression", formats=["VST3", "AU", "VST"])]


# Made-up paid products, put in the fingerprint table for these tests only (no real product is named in the repo).
FAKE = {"zeq": dict(jobs=("eq",), rank=1), "zds": dict(jobs=("deess",), rank=1),
        "zcomp": dict(jobs=("compressor",), rank=1), "zmaster": dict(jobs=("eq", "compressor", "limiter", "meter"), rank=2, only="main"),
        "zvox": dict(jobs=("eq", "compressor", "deess"), rank=2, only="vocal"), "zclean": dict(jobs=("denoise",), rank=2),
        "zmix": dict(jobs=("eq", "compressor"), rank=3, only="track"), "zvca": dict(jobs=("compressor",), rank=3),
        "zbus": dict(jobs=("compressor",), rank=4)}
_saved = {}


def setUpModule():
    _saved.update(R.KNOWN)
    R.KNOWN.update({R.fingerprint(k): v for k, v in FAKE.items()})


def tearDownModule():
    R.KNOWN.clear()
    R.KNOWN.update(_saved)


def row(name, fmt="vst3"):
    return dict(name=name, format=fmt, path="/x/" + name, free=False)


def proj(daw="live", tracks=()):
    p = Project(path=Path("song.als"), daw=daw)
    p.tracks = [Track(name=n, index=i, kind=k, devices=[Device(name=d, on=on) for d, on in devs])
                for i, (n, k, devs) in enumerate(tracks)]
    return p


def plan(p, found=(), **kw):
    kw.setdefault("catalogue", CAT)
    return R.plan(p, list(found), **kw)


def recs(doc, track):
    t = next((t for t in doc["tracks"] if t["track"] == track), None)
    return {r["job"]: r for r in t["recs"]} if t else {}


class Roles(unittest.TestCase):
    def test_guess(self):
        for name, role in [("Lead Vox", "lead vocal"), ("Vocal 2", "lead vocal"), ("BV 1", "harmony"),
                           ("Backing vox", "harmony"), ("Bass DI", "bass"), ("Kick In", "drums"), ("OH L", "drums"),
                           ("Gtr Rhythm", "guitar"), ("Rhodes", "keys"), ("Tambourine fx", "other"),
                           # instruments are not harmony vocals
                           ("Harmonica", "other"), ("Harmonium", "other"), ("Gtr Double L", "guitar"),
                           ("Double Bass", "bass"), ("Backing Track", "other"),
                           ("Harmony 2", "harmony"), ("Harm 3", "harmony"), ("Harmonies", "harmony"),
                           ("Vox Double", "harmony"), ("Vocal Stack", "harmony"), ("Backing Vocals", "harmony")]:
            self.assertEqual(R.guess_role(name), role, name)

    def test_names_json_of_another_shape_is_no_roles(self):
        for doc in ({"tracks": [{"old": ["a"], "final": "x"}, {"old": "Vox", "final": "Lead Vocal"}, 3]},
                    {"tracks": "many"}, {"tracks": {"old": "a"}}, ["x"], "x"):
            d = Path(tempfile.mkdtemp())
            (d / "raw" / "names").mkdir(parents=True)
            (d / "raw" / "names" / "names.json").write_text(json.dumps(doc), encoding="utf-8")
            got = R.read_roles(d)
            self.assertEqual(got, {"Vox": "Lead Vocal"} if isinstance(doc, dict) and isinstance(doc["tracks"], list) else {})

    def test_core_needs(self):
        d = plan(proj(tracks=[("Lead Vox", "audio", []), ("Bass", "audio", []), ("Kick", "audio", [])]))
        self.assertEqual(set(recs(d, "Lead Vox")), {"compressor", "deess"})
        self.assertEqual(set(recs(d, "Bass")), {"compressor"})
        self.assertNotIn("Kick", [t["track"] for t in d["tracks"]])
        self.assertEqual(set(recs(d, "Main")), {"limiter"})       # Live has no stock meter: a rec with nothing to name is left out
        d2 = plan(proj(tracks=[("Lead Vox", "audio", [])]), found=[row("Youlean Loudness Meter 2")])
        self.assertEqual(recs(d2, "Main")["meter"]["installed"][0]["name"], "Youlean Loudness Meter 2")
        self.assertEqual(d["tracks"][-1]["track"], "Main")
        self.assertEqual(d["tracks"][-1]["kind"], "master")
        self.assertEqual(recs(d, "Lead Vox")["deess"]["because"], ["role"])

    def test_skips_folders_returns_and_muted(self):
        p = proj(tracks=[("Vox Bus", "folder", []), ("Reverb", "return", []), ("Lead Vox", "audio", [])])
        p.tracks[2].muted = True
        d = plan(p)
        self.assertEqual([t["track"] for t in d["tracks"]], ["Main"])

    def test_names_json_label_wins(self):
        d = plan(proj(tracks=[("Track 4", "audio", [])]), roles={"Track 4": "Lead Vocal"})
        self.assertEqual(recs(d, "Track 4")["deess"]["job"], "deess")


class Findings(unittest.TestCase):
    def test_findings_add_needs(self):
        f = [dict(id="a1", tool="deess", kind="sibilance", track="Guitar", problem="Harsh S sounds", fix=""),
             dict(id="a2", tool="clean", kind="hiss", track="Guitar", problem="Hiss under the noise floor", fix=""),
             dict(id="a3", tool="x", kind="y", track="Guitar", problem="Rumble under 80 Hz", fix=""),
             dict(id="a4", tool="x", kind="y", track="Main", problem="True peak over -1 dB", fix=""),
             dict(id="a5", tool="x", kind="y", track="Guitar", problem="Compressor barely touches it", fix="")]
        d = plan(proj(tracks=[("Guitar", "audio", [])]), findings=f)
        g = recs(d, "Guitar")
        self.assertEqual(set(g), {"deess", "denoise", "eq", "compressor"})
        self.assertIn("finding:a1", g["deess"]["because"])
        self.assertEqual(recs(d, "Main")["limiter"]["because"], ["role", "finding:a4"])
        self.assertNotIn("%", json.dumps(d))


class Coverage(unittest.TestCase):
    def test_does_job(self):
        self.assertTrue(R.does_job("Zeq Pro 3", "eq"))
        self.assertTrue(R.does_job("EQ Eight", "eq"))
        self.assertTrue(R.does_job("Eq8", "eq"))
        self.assertTrue(R.does_job("ReaEQ (Cockos)", "eq"))
        self.assertFalse(R.does_job("Loudness Meter", "eq"))
        self.assertTrue(R.does_job("Loudness Meter", "meter"))
        self.assertTrue(R.does_job("Zclean 10 De-ess", "deess"))
        self.assertFalse(R.does_job("Zclean 10 Voice", "deess"))
        self.assertFalse(R.does_job("Reverb", "eq"))
        self.assertFalse(R.does_job("Innovation Tool", "eq"))
        self.assertTrue(R.does_job("Glue Compressor", "compressor"))
        self.assertTrue(R.does_job("Limiter", "limiter"))

    def test_covered_dropped_only_when_on(self):
        p = proj(tracks=[("Lead Vox", "audio", [("Zcomp 2", True), ("DeEsser", False)])])
        d = plan(p)
        self.assertEqual(set(recs(d, "Lead Vox")), {"deess"})

    def test_main_only_and_vocal_only(self):
        d = plan(proj(tracks=[("Lead Vox", "audio", [])]), [row("Zmaster 10"), row("Zmaster 10 Imager"), row("Zvox 3")])
        names = lambda t, j: [i["name"] for i in recs(d, t)[j]["installed"]]
        self.assertNotIn("Zmaster 10", names("Lead Vox", "compressor"))
        self.assertIn("Zvox 3", names("Lead Vox", "compressor"))
        self.assertEqual(names("Main", "limiter"), ["Zmaster 10"])           # one product, shown by its shortest name
        self.assertNotIn("Zvox 3", names("Main", "limiter"))

    def test_defaults_on_live_main_cover_everything(self):
        p = proj(tracks=[("Kick", "audio", [])])
        p.tracks.append(Track(name="Main", index=9, kind="master", devices=[Device(name="HypnomixMain")]))
        d = plan(p)
        self.assertTrue(d["with_defaults"])
        self.assertTrue(d["nothing_more"])
        self.assertEqual(d["tracks"], [])

    def test_defaults_reaper_cover_meter_only(self):
        p = proj("reaper", tracks=[("Kick", "audio", [])])
        p.tracks.append(Track(name="Main", index=9, kind="master", devices=[Device(name="HypnoMix Main")]))
        d = plan(p)
        self.assertEqual(set(recs(d, "Main")), {"limiter"})

    def test_forced_defaults(self):
        d = plan(proj(tracks=[("Kick", "audio", [])]), with_defaults=True)
        self.assertTrue(d["nothing_more"])


class Candidates(unittest.TestCase):
    def test_format_filter(self):
        p = proj(tracks=[("Bass", "audio", [])])
        found = [row("Some Comp", "clap"), row("TDR Kotelnikov", "clap")]
        d = plan(p, found)
        self.assertEqual(recs(d, "Bass")["compressor"]["installed"], [])
        d = plan(proj("reaper", tracks=[("Bass", "audio", [])]), found)
        self.assertEqual([i["name"] for i in recs(d, "Bass")["compressor"]["installed"]], ["TDR Kotelnikov"])

    def test_one_entry_per_product_and_order(self):
        found = [row("Zcomp 2", "vst3"), row("Zcomp 2", "au"), row("TDR Kotelnikov"), row("Zmix 4"), row("Zvca"),
                 row("Zbus Comp")]
        d = plan(proj(tracks=[("Bass", "audio", [])]), found)
        inst = recs(d, "Bass")["compressor"]["installed"]
        self.assertEqual(len(inst), 3)
        self.assertEqual(inst[0], dict(name="Zcomp 2", formats=["VST3", "AU"], paid=True))

    def test_store_only_when_nothing_installed(self):
        p = proj(tracks=[("Bass", "audio", [])])
        d = plan(p)
        r = recs(d, "Bass")["compressor"]
        self.assertEqual(r["store"], dict(id="zl-compressor", name="ZL Compressor"))
        self.assertEqual(r["stock"], "Compressor")
        d = plan(p, [row("TDR Kotelnikov")])
        self.assertIsNone(recs(d, "Bass")["compressor"]["store"])

    def test_store_dropped_when_not_in_catalogue(self):
        d = plan(proj(tracks=[("Bass", "audio", [])]), catalogue=[])
        self.assertIsNone(recs(d, "Bass")["compressor"]["store"])

    def test_stock_names(self):
        d = plan(proj(tracks=[]))
        self.assertEqual(recs(d, "Main")["limiter"]["stock"], "Limiter")
        self.assertNotIn("meter", recs(d, "Main"))              # no stock meter in Live and none installed: left out
        d = plan(proj("reaper", tracks=[("Lead Vox", "audio", [])]))
        self.assertEqual(recs(d, "Lead Vox")["deess"]["stock"], "ReaXcomp (one high band)")
        self.assertEqual(recs(d, "Main")["meter"]["stock"], "JS: Loudness Meter")

    def test_vocal_denoise_is_never_the_speech_suppressor(self):
        # the Store's speech suppressor says itself that it can damage a sung vocal
        f = [dict(id="n", tool="t", kind="k", track=n, problem="Hiss", fix="") for n in ("Lead Vox", "Harmony 1", "Gtr")]
        d = plan(proj(tracks=[("Lead Vox", "audio", []), ("Harmony 1", "audio", []), ("Gtr", "audio", [])]), findings=f)
        for n in ("Lead Vox", "Harmony 1", "Gtr"):
            self.assertEqual(recs(d, n)["denoise"]["store"]["id"], "noise-repellent", n)
        self.assertNotIn("rnnoise", json.dumps(d))

    def test_store_items_you_installed_are_what_you_have(self):
        found = [row("ZL Equalizer 2"), row("ZL Compressor"), row("master_me"), row("Noise Repellent")]
        p = R.installed_products(found, "live")
        self.assertEqual(sorted(p), ["Noise Repellent", "ZL Compressor", "ZL Equalizer 2", "master_me"])
        self.assertFalse(any(x["paid"] for x in p.values()))
        f = [dict(id="1", tool="t", kind="k", track="Gtr", problem="Rumble under 80 Hz", fix=""),
             dict(id="2", tool="t", kind="k", track="Gtr", problem="Hiss", fix="")]
        d = plan(proj(tracks=[("Gtr", "audio", []), ("Bass", "audio", [])]), found, findings=f)
        eq = recs(d, "Gtr")["eq"]
        self.assertEqual(([i["name"] for i in eq["installed"]], eq["store"]), (["ZL Equalizer 2"], None))
        self.assertEqual([i["name"] for i in recs(d, "Gtr")["denoise"]["installed"]], ["Noise Repellent"])
        self.assertEqual([i["name"] for i in recs(d, "Bass")["compressor"]["installed"]], ["ZL Compressor"])
        lim = recs(d, "Main")["limiter"]
        self.assertEqual(([i["name"] for i in lim["installed"]], lim["store"]), (["master_me"], None))
        self.assertNotIn("master_me", json.dumps(recs(d, "Bass")))               # a mastering chain: Main only

    def test_the_store_limiter_does_the_limiter_job(self):
        for n in ("master_me", "master me", "Master_Me"):
            self.assertTrue(R.does_job(n, "limiter"), n)
        self.assertFalse(R.does_job("Master Meter", "limiter"))
        d = plan(proj(tracks=[("Main", "master", [("master_me", True)])]))
        self.assertNotIn("limiter", recs(d, "Main"))                             # followed the advice: it does not come back
        d = plan(proj(tracks=[("Main", "master", [("master_me", False)])]))
        self.assertIn("limiter", recs(d, "Main"))

    def test_groups_that_name_each_other_end(self):
        p = proj(tracks=[("Lead Vox", "audio", [("Compressor", True)]), ("A", "folder", [("Eq8", True)]),
                         ("B", "folder", [("MultibandDynamics", True)])])
        p.tracks[0].parent = p.tracks[0]                                         # a track that is its own group
        self.assertIn("deess", recs(plan(p), "Lead Vox"))
        p.tracks[0].parent, p.tracks[1].parent, p.tracks[2].parent = p.tracks[1], p.tracks[2], p.tracks[1]
        self.assertEqual(recs(plan(p), "Lead Vox"), {})                           # both groups counted once, then it stops

    def test_a_rough_mix_of_groups_that_name_each_other_ends(self):
        from hypnomix.project import model
        p = proj(tracks=[("Lead Vox", "audio", []), ("A", "folder", []), ("B", "folder", [])])
        p.tracks[0].parent, p.tracks[1].parent, p.tracks[2].parent = p.tracks[1], p.tracks[2], p.tracks[1]
        p.tracks[1].volume, p.tracks[2].volume = 0.5, 0.5
        y = model.mixdown(p, sr=8000, tracks=[p.tracks[0]], length=0.1)          # each group counted once, then it stops
        self.assertEqual(y.shape[1], 2)
        p.tracks[0].parent = p.tracks[0]                                         # a track that is its own group
        self.assertEqual(model.mixdown(p, sr=8000, tracks=[p.tracks[0]], length=0.1).shape[1], 2)

    def test_json_shape(self):
        d = plan(proj(tracks=[("Lead Vox", "audio", [("Reverb", True)])]), [row("Zds")], source="song.als")
        d = json.loads(json.dumps(d))
        self.assertEqual(set(d), {"version", "source", "daw", "installed_count", "with_defaults", "nothing_more", "tracks"})
        t = d["tracks"][0]
        self.assertEqual(set(t), {"track", "role", "kind", "has", "recs"})
        self.assertEqual(t["has"], ["Reverb"])
        self.assertEqual(set(t["recs"][0]), {"job", "label", "why", "because", "installed", "stock", "store"})
        self.assertIn("Zds", R.to_markdown(d))


class Command(unittest.TestCase):
    def test_missing_song_exits_2(self):
        with self.assertRaises(SystemExit) as cm:
            R.main(["/no/such/song.als"])
        self.assertEqual(cm.exception.code, 2)

    def test_runs_on_a_reaper_project(self):
        rpp = ('<REAPER_PROJECT 0.1 "7.27/macOS-arm64" 1764000000\n  TEMPO 100 4 4\n  SAMPLERATE 44100 0 0\n'
               '  <TRACK\n    NAME "Lead Vox"\n    <FXCHAIN\n    >\n  >\n>\n')
        with tempfile.TemporaryDirectory() as td:
            song = Path(td) / "s.rpp"
            song.write_text(rpp, encoding="utf-8")
            out = Path(td) / "o"
            with mock.patch.object(R, "found_rows", return_value=[row("Zds")]):
                R.main([str(song), "--out", str(out)])
            d = json.loads((out / "plugrecs.json").read_text(encoding="utf-8"))
            self.assertEqual(d["daw"], "reaper")
            self.assertEqual(d["tracks"][-1]["track"], "Main")
            self.assertTrue((out / "PLUGRECS.md").is_file())


class LiveSets(unittest.TestCase):
    def test_live_tags_and_groups(self):
        for tag, job in [("GlueCompressor", "compressor"), ("Compressor2", "compressor"), ("Eq8", "eq"),
                         ("MultibandDynamics", "deess")]:
            self.assertTrue(R.does_job(tag, job), tag)
        self.assertFalse(R.does_job("Loudness", "eq"))
        p = proj(tracks=[("Vocals", "folder", [("Zvox 3", True)]), ("Lead Vox", "audio", []),
                         ("Harmony 1", "audio", [("MultibandDynamics", False)])])
        for t in p.tracks[1:]:
            t.parent = p.tracks[0]
        d = plan(p)
        self.assertNotIn("Lead Vox", [t["track"] for t in d["tracks"]])           # the group's vocal strip covers both jobs
        self.assertNotIn("Harmony 1", [t["track"] for t in d["tracks"]])

    def _set(self, main_tag, devices_xml, tracks_xml=""):
        import xml.etree.ElementTree as ET
        root = ET.fromstring(f"<Ableton><LiveSet><Tracks>{tracks_xml}</Tracks><{main_tag}><DeviceChain><DeviceChain>"
                             f"<Devices>{devices_xml}</Devices></DeviceChain></DeviceChain></{main_tag}></LiveSet></Ableton>")
        p = Project(path=Path("song.als"), daw="live")
        p.native = root
        return p

    def test_main_is_read_from_the_set(self):
        off_limiter = '<Limiter><On><Manual Value="false"/></On></Limiter>'
        for tag in ("MainTrack", "MasterTrack"):                                 # Live 12, and Live 11 and older
            p = self._set(tag, off_limiter + '<Eq8><On><Manual Value="true"/></On></Eq8>')
            self.assertEqual([(d.name, d.on) for d in R._live_main_devices(p)], [("Limiter", False), ("Eq8", True)], tag)
            d = plan(p)
            self.assertFalse(d["with_defaults"])
            self.assertIn("limiter", recs(d, "Main"), tag)                        # the limiter is off: still needed
            p = self._set(tag, '<Limiter><On><Manual Value="true"/></On></Limiter>')
            self.assertNotIn("limiter", recs(plan(p), "Main"), tag)

    def test_hypnomix_main_on_main_turns_the_defaults_on(self):
        dev = ('<MxDeviceAudioEffect><On><Manual Value="true"/></On><SourceContext><Value>'
               '<FileRef><Path Value="/x/Hypnomix Main.amxd"/></FileRef></Value></SourceContext></MxDeviceAudioEffect>')
        p = self._set("MainTrack", dev)
        self.assertEqual([d.name for d in R._live_main_devices(p)], ["HypnoMix Main"])
        d = plan(p)
        self.assertTrue(d["with_defaults"])
        self.assertEqual(recs(d, "Main"), {})
        p = self._set("MainTrack", dev.replace('Value="true"', 'Value="false"'))
        self.assertFalse(plan(p)["with_defaults"])                                # switched off: it covers nothing

    RACK = ('<AudioEffectGroupDevice><On><Manual Value="{rack}"/></On><Branches><AudioEffectBranch>'
            '<DeviceChain><AudioToAudioDeviceChain><Devices>'
            '<Compressor2><On><Manual Value="true"/></On></Compressor2>'
            '<MultibandDynamics><On><Manual Value="{inner}"/></On></MultibandDynamics>'
            '</Devices></AudioToAudioDeviceChain></DeviceChain>'
            '<MixerDevice><Speaker><Manual Value="{chain}"/></Speaker></MixerDevice>'
            '</AudioEffectBranch></Branches></AudioEffectGroupDevice>')

    def test_devices_inside_a_rack_count(self):
        import xml.etree.ElementTree as ET

        def vox(**kw):
            el = ET.fromstring(self.RACK.format(**dict(dict(rack="true", inner="true", chain="true"), **kw)))
            p = proj(tracks=[("Lead Vox", "audio", [])])
            p.tracks[0].devices = [Device(name="AudioEffectGroupDevice", on=kw.get("rack", "true") == "true", native=el)]
            return recs(plan(p), "Lead Vox")
        self.assertEqual(vox(), {})                                              # compressor and de-esser are in the rack
        self.assertEqual(set(vox(inner="false")), {"deess"})
        self.assertEqual(set(vox(chain="false")), {"compressor", "deess"})
        self.assertEqual(set(vox(rack="false")), {"compressor", "deess"})
        p = self._set("MainTrack", self.RACK.format(rack="true", inner="true", chain="true").replace("MultibandDynamics", "Limiter"))
        self.assertNotIn("limiter", recs(plan(p), "Main"))                       # a rack on Main is looked into as well

    def test_a_live_device_is_what_it_is_not_what_you_named_it(self):
        # found on a real set in Live 12: an EQ on Main named after the mastering suite that follows it hid the
        # limiter and the meter Main still needed
        named = '<Eq8><On><Manual Value="true"/></On><UserName Value="Pre-Zmaster 10 dip"/></Eq8>'
        d = plan(self._set("MainTrack", named))
        self.assertEqual([x.name for x in R._live_main_devices(self._set("MainTrack", named))], ["Pre-Zmaster 10 dip"])
        self.assertIn("limiter", recs(d, "Main"))
        named = '<Compressor2><On><Manual Value="true"/></On><UserName Value="Glue the bus"/></Compressor2>'
        self.assertNotIn("compressor", recs(plan(self._set("MainTrack", named)), "Main"))   # renamed: still a compressor
        named = '<Eq8><On><Manual Value="true"/></On><UserName Value="Before the limiter"/></Eq8>'
        self.assertIn("limiter", recs(plan(self._set("MainTrack", named)), "Main"))
        plug = ('<AuPluginDevice><On><Manual Value="true"/></On><UserName Value="Final"/><PluginDesc><AuPluginInfo>'
                '<Name Value="Zmaster 10"/></AuPluginInfo></PluginDesc></AuPluginDevice>')
        self.assertEqual(recs(plan(self._set("MainTrack", plug)), "Main"), {})   # the real plug-in covers Main
        rack = self.RACK.format(rack="true", inner="true", chain="true").replace(
            "<Branches>", '<UserName Value="Zmaster chain"/><Branches>', 1)
        self.assertIn("limiter", recs(plan(self._set("MainTrack", rack)), "Main"))   # your name for a rack is not the product
        rack = rack.replace("Zmaster chain", "My limiter")
        self.assertNotIn("limiter", recs(plan(self._set("MainTrack", rack)), "Main"))   # but your word for its job counts

    def test_plugin_real_name(self):
        import xml.etree.ElementTree as ET
        el = ET.fromstring('<AuPluginDevice><PluginDesc><AuPluginInfo><Name Value="Zmaster 10"/></AuPluginInfo></PluginDesc></AuPluginDevice>')
        self.assertEqual(R.device_name(Device(name="AuPluginDevice", native=el)), "Zmaster 10")


class ReaperMain(unittest.TestCase):
    def test_reaper_master_chain(self):
        rpp = Path(tempfile.mkdtemp()) / "s.rpp"
        rpp.write_text('<REAPER_PROJECT 0.1\n  <MASTERFXLIST\n    SHOW 0\n    BYPASS 1 0 0\n'
                       '    <VST "VST: ReaLimit (Cockos)" realimit.vst.dylib 0 "" 1<56>\n      abc\n    >\n'
                       '    BYPASS 0 0 0\n    <JS hypnomix/hypnomix_main.jsfx ""\n      1 2\n    >\n  >\n>\n', encoding="utf-8")
        devs = R._reaper_main_devices(rpp)
        self.assertEqual([(R.does_job(d.name, "limiter"), d.on) for d in devs], [(True, False), (False, True)])
        self.assertTrue(R.is_hm_main(devs[1].name))

    def _main(self, body, head=""):
        rpp = Path(tempfile.mkdtemp()) / "s.rpp"
        rpp.write_text(f'<REAPER_PROJECT 0.1\n{head}  <MASTERFXLIST\n    SHOW 0\n{body}  >\n>\n', encoding="utf-8")
        return [(R.does_job(d.name, "limiter"), d.on) for d in R._reaper_main_devices(rpp)]

    LIMIT = '    <VST "VST: ReaLimit (Cockos)" realimit.vst.dylib 0 "" 1<56>\n      abc\n    >\n'

    def test_offline_and_a_chain_switched_off_do_not_count(self):
        self.assertEqual(self._main("    BYPASS 0 0 0\n" + self.LIMIT), [(True, True)])
        self.assertEqual(self._main("    BYPASS 0 1 0\n" + self.LIMIT), [(True, False)])          # offline
        self.assertEqual(self._main("    BYPASS 0 0 0\n" + self.LIMIT, head="  MASTER_FX 0\n"), [(True, False)])
        self.assertEqual(self._main("    BYPASS 0 0 0\n" + self.LIMIT, head="  MASTER_FX 1\n"), [(True, True)])

    def test_plugins_in_a_container_are_seen(self):
        inner = self.LIMIT.replace("    ", "      ")

        def box(outer, own):
            return (f'    BYPASS {outer} 0 0\n    <CONTAINER Container ""\n      CONTAINER_CFG 2 2 2 0\n      SHOW 0\n'
                    f'      BYPASS {own} 0 0\n{inner}    >\n    BYPASS 0 0 0\n    <JS utility/volume ""\n      0\n    >\n')
        self.assertEqual(self._main(box(0, 0)), [(True, True), (False, True)])
        self.assertEqual(self._main(box(1, 0)), [(True, False), (False, True)])                    # the container is bypassed
        self.assertEqual(self._main(box(0, 1)), [(True, False), (False, True)])


class StudioDefaultsCoverage(unittest.TestCase):
    def test_ardour_with_defaults_covers_only_main_limiter_and_rewords_neutral_devices(self):
        p = proj(daw="ardour", tracks=[("Lead Vox", "audio", []), ("Bass", "audio", [])])
        f = [dict(id="f1", tool="clean", kind="hiss", track="Lead Vox", problem="Hiss under the noise floor", fix=""),
             dict(id="f2", tool="x", kind="y", track="Lead Vox", problem="Rumble under 80 Hz", fix="")]
        d_off = plan(p, found=[row("Youlean Loudness Meter 2", "lv2")], findings=f, with_defaults=False)
        self.assertEqual(set(recs(d_off, "Lead Vox")), {"compressor", "eq", "denoise"})
        self.assertEqual(set(recs(d_off, "Bass")), {"compressor"})
        self.assertEqual(set(recs(d_off, "Main")), {"limiter", "meter"})
        self.assertNotIn("neutral setting", recs(d_off, "Lead Vox")["compressor"]["why"])

        d_on = plan(p, found=[row("Youlean Loudness Meter 2", "lv2")], findings=f, with_defaults=True)
        self.assertEqual(set(recs(d_on, "Lead Vox")), {"compressor", "eq", "denoise"})
        self.assertIn("ACE Compressor at its neutral setting", recs(d_on, "Lead Vox")["compressor"]["why"])
        self.assertIn("ACE EQ at its neutral setting", recs(d_on, "Lead Vox")["eq"]["why"])
        self.assertNotIn("neutral setting", recs(d_on, "Lead Vox")["denoise"]["why"])
        self.assertEqual(set(recs(d_on, "Bass")), {"compressor"})
        self.assertIn("ACE Compressor at its neutral setting", recs(d_on, "Bass")["compressor"]["why"])
        self.assertEqual(set(recs(d_on, "Main")), {"meter"})

    def test_ardour_with_defaults_leaves_midi_tracks_uncovered(self):
        p = proj(daw="ardour", tracks=[("Bass Synth", "midi", [])])
        d_on = plan(p, found=[], with_defaults=True)
        self.assertIn("compressor", recs(d_on, "Bass Synth"))     # studiodefaults puts nothing on a MIDI track
        self.assertNotIn("neutral setting", recs(d_on, "Bass Synth")["compressor"]["why"])


if __name__ == "__main__":
    unittest.main()
