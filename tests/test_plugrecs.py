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
                           ("Gtr Rhythm", "guitar"), ("Rhodes", "keys"), ("Tambourine fx", "other")]:
            self.assertEqual(R.guess_role(name), role, name)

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

    def test_vocal_denoise_uses_rnnoise(self):
        f = [dict(id="n", tool="t", kind="k", track="Lead Vox", problem="Hiss", fix="")]
        d = plan(proj(tracks=[("Lead Vox", "audio", [])]), findings=f)
        self.assertEqual(recs(d, "Lead Vox")["denoise"]["store"]["id"], "rnnoise-voice")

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


if __name__ == "__main__":
    unittest.main()
