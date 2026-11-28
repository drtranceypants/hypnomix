"""HypnoMix Studio sessions: the reader takes a region's live warp (the "warp" property: follows the tempo or not, its
mode, its anchors) and a warp rendered into files (a WarpMap child); a live warp's anchors become stretch markers the
checks' renders follow, and a region that follows the tempo is marked as bent timing."""
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix import project
from hypnomix import project as PJ
from hypnomix.project import ardour as AR
from tests import test_ardour as TA

SR = TA.SR
a = TA.a


class ParseWarp(unittest.TestCase):
    def test_live_anchors(self):
        w = AR.parse_warp("v=2;mode=crisp;follow=0;a=0:0,48000:52800,96000:96000")
        self.assertEqual(w["engine"], "live")
        self.assertEqual(w["mode"], "crisp")
        self.assertFalse(w["follow"])
        self.assertEqual(w["anchors"], [(0, 0), (48000, 52800), (96000, 96000)])
        self.assertIsNone(w["bpm"])

    def test_follow(self):
        w = AR.parse_warp("v=2;mode=smooth;follow=1;bpm=96;qref=8;sref=4800;b=0:4800,4:124800")
        self.assertTrue(w["follow"])
        self.assertEqual((w["bpm"], w["qref"], w["sref"]), (96.0, 8.0, 4800.0))
        self.assertEqual(w["beats"], [(0, 4800), (4, 124800)])
        self.assertEqual(w["anchors"], [])

    def test_what_the_engine_would_not_read(self):
        for s in ("", None, "v=1;follow=0;a=0:0", "v=2;follow=1;bpm=0", "v=2;follow=0", "v=2;follow=0;a=x:1",
                  "v=2;follow=1;bpm=abc"):
            self.assertIsNone(AR.parse_warp(s), s)
        self.assertEqual(AR.parse_warp("v=2;mode=odd;follow=0;a=0:0,10:12")["mode"], "smooth")


LIVE = 'warp="v=2;mode=mixed;follow=0;a=0:0,24000:36000,96000:96000"'
FOLLOW = 'warp="v=2;mode=smooth;follow=1;bpm=85;qref=0;sref=0"'


class Reader(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = Path(self._td.name) / "Demo"
        af = self.dir / "interchange" / "Demo" / "audiofiles"
        af.mkdir(parents=True)
        ramp = np.linspace(0, 1, 3 * SR, endpoint=False)
        sf.write(af / "lead.wav", ramp, SR, subtype="FLOAT")
        sf.write(af / "comp.wav", np.full(3 * SR, 0.1), SR, subtype="FLOAT")
        sf.write(af / "gtr-L.wav", np.full(SR, 0.2), SR, subtype="FLOAT")
        sf.write(af / "gtr-R.wav", np.full(SR, 0.6), SR, subtype="FLOAT")
        s = TA.SESSION.replace('name="Song"', 'name="Demo"', 1)
        lead = f'<Region name="lead.1" muted="0" opaque="1" start="{a(0)}" length="{a(2)}@{a(1)}"'
        comp = f'<Region name="comp.1" muted="0" opaque="1" start="{a(0.5)}" length="{a(0.5)}@{a(2)}"'
        gtr = f'<Region name="gtr.1" muted="0" opaque="1" start="{a(0)}" length="{a(1)}@{a(0)}"'
        for old in (lead, comp, gtr):
            self.assertIn(old, s)
        s = s.replace(lead, lead + " " + LIVE).replace(comp, comp + " " + FOLLOW)
        i = s.index(gtr)
        j = s.index("/>", i)              # the guitar region is self-closing: give it a WarpMap child
        s = s[:j] + '><WarpMap original-sources="12 13"><Anchor natural="0" source="0"/></WarpMap></Region>' + s[j + 2:]
        (self.dir / "Demo.ardour").write_text(s, encoding="utf-8")

    def tearDown(self):
        self._td.cleanup()

    def clip(self, p, name):
        return next(c for t in p.tracks for c in t.clips if c.name == name)

    def test_regions_carry_their_warp(self):
        p = project.load(self.dir)
        lead, comp, gtr = self.clip(p, "lead.1"), self.clip(p, "comp.1"), self.clip(p, "gtr.1")
        self.assertEqual((lead.warp["engine"], lead.warp["mode"], lead.warp["follow"]), ("live", "mixed", False))
        self.assertEqual(lead.take.stretch, [(0.0, 0.0), (0.5, 0.75), (2.0, 2.0)])
        self.assertEqual(lead.stretch_markers, 3)
        self.assertTrue(comp.warp["follow"])
        self.assertEqual(comp.warp["bpm"], 85.0)
        self.assertIsNone(comp.take.stretch)
        self.assertEqual(comp.stretch_markers, 1)
        self.assertEqual(gtr.warp["engine"], "render")
        self.assertIsNone(gtr.take.stretch)
        self.assertEqual(gtr.stretch_markers, 0)

    def test_an_unwarped_session_reads_as_before(self):
        plain = Path(self._td.name) / "Plain"
        (plain / "interchange" / "Plain").mkdir(parents=True)
        (plain / "interchange" / "Plain" / "audiofiles").symlink_to(self.dir / "interchange" / "Demo" / "audiofiles",
                                                                     target_is_directory=True)
        (plain / "Plain.ardour").write_text(TA.SESSION.replace('name="Song"', 'name="Plain"', 1), encoding="utf-8")
        p = project.load(plain)
        for t in p.tracks:
            for c in t.clips:
                self.assertIsNone(c.warp)
                self.assertEqual(c.stretch_markers, 0)

    def test_the_live_warp_is_heard_in_the_render(self):
        p = project.load(self.dir)
        lead = self.clip(p, "lead.1")
        from hypnomix.project import model
        # 0.5 s into the clip plays 0.75 s of the source (the ramp's value there is 0.25)
        x = model._read_take(lead.take, lead.take.path, SR, SR, False)
        self.assertAlmostEqual(float(x[SR // 2]), 0.25, places=3)
        self.assertAlmostEqual(float(x[SR // 4]), 0.125, places=3)

    def test_the_scan_names_a_region_that_follows_the_tempo(self):
        from types import SimpleNamespace
        from hypnomix.workflow import scan_project as SP
        out, _ = SP.g_intent(project.load(self.dir), None, self.dir, SimpleNamespace())
        text = " ".join(str(getattr(f, "msg", None) or getattr(f, "text", None) or f) for f in out)
        self.assertIn("'comp.1' follows the tempo map (warp, smooth)", text)
        self.assertIn("'lead.1' has 3 stretch marker(s)", text)


# ---------------------------------------------------------------- the writers (tempomap, breathe) and live warp
from types import SimpleNamespace          # noqa: E402

from tests import test_ardour_automation as TAA     # noqa: E402

LIVE_SCHEMAS = {"region_set_warp": {"properties": {"region_id": {}, "anchors": {}, "engine": {}, "mode": {}}},
                "region_set_follow_tempo": {"properties": {}}, "tempo_get_map": {}, "tempo_set_points": {}}
OLD_SCHEMAS = {"region_set_warp": {"properties": {"region_id": {}, "anchors": {}}}, "tempo_get_map": {},
               "tempo_set_points": {}}


def fake_engine(session_file, schemas, calls, dirty=False, follow_back=()):
    class Eng:
        url = "http://127.0.0.1:1/mcp"

        def __init__(self, url=None):
            pass

        def tool_schemas(self):
            return dict(schemas)

        def has(self, *tools):
            return all(t in schemas for t in tools)

        def call(self, tool, args=None):
            calls.append((tool, args))
            if tool == "session_list_snapshots":
                return {"snapshots": [{"file": str(session_file), "current": True}], "dirty": dirty}
            if tool == "tempo_get_map":
                return {"meters": [{"divisionsPerBar": 4, "noteValue": 4}], "tempos": [{"bpm": 120}]}
            if tool == "tempo_set_points":
                return {"followRegions": [{"regionId": r, "outOfRange": False} for r in follow_back]}
            if tool == "region_set_warp":
                return {"regionId": args["region_id"], "engine": args.get("engine", "render")}
            return {}
    return Eng


class Writers(TAA.Base):
    FOLLOW = 'warp="v=2;mode=smooth;follow=1;bpm=120;qref=0;sref=0"'

    def session_with(self, follow=(), ids=True):
        s = TAA.session()
        for i, n in enumerate(("Lead Vocal", "Harmony", "Drums")):
            tag = f'<Region name="{n}.1"'
            extra = (f' id="{900 + i}"' if ids else "") + (" " + self.FOLLOW if n in follow else "")
            s = s.replace(tag, tag + extra)
        d = self.make(s)
        return d, d / "Demo.ardour"

    def patch_engine(self, Eng):
        from hypnomix.project import ardour_groups as AG
        old = AG.Engine
        AG.Engine = Eng
        self.addCleanup(setattr, AG, "Engine", old)

    @staticmethod
    def take_beats(start=0.9, period=0.505, bars=8):
        return [start + k * period for k in range(4 * bars)]

    def args(self, **kw):
        base = dict(conform=True, follow=False, anyway=False, replace_tempo=False, bpb=4, per="bar", engine="",
                    apply=None, warp_mode="crisp")
        base.update(kw)
        return SimpleNamespace(**base)

    def test_conform_anchors_put_the_bar_lines_on_the_grid(self):
        from hypnomix.session import tempo_ardour as TA
        beats = self.take_beats()
        anchors, bar0, shift, played = TA.conform_anchors(beats, 0, 4, "bar", 0.0, 20.0, 0.0, 120.0)
        self.assertEqual((bar0, round(shift, 6)), (0, -0.9))           # the first full bar moves to the nearest bar line
        self.assertEqual(anchors[0], (0.9, 0.0))
        self.assertEqual([round(g, 6) for _, g in anchors], [2.0 * k for k in range(len(anchors))])
        self.assertEqual([s for s, _ in anchors], [beats[4 * k] for k in range(len(anchors))])
        self.assertAlmostEqual(played, 60 / 0.505, places=6)
        per_beat, *_ = TA.conform_anchors(beats, 0, 4, "beat", 0.0, 20.0, 0.0, 120.0)
        self.assertEqual(len(per_beat), 4 * (len(anchors) - 1) + 1)

    def test_conform_writes_a_live_warp_into_the_open_engine(self):
        from hypnomix.session import tempo_ardour as TA
        d, f = self.session_with()
        calls = []
        self.patch_engine(fake_engine(f, LIVE_SCHEMAS, calls))
        p = PJ.load(d)
        t = p.track("Drums")
        m = dict(beats=self.take_beats(start=1.9), down=0, snapped=0.9)
        self.assertEqual(TA.follow(self.args(), p, t, t.clips[0], m), 0)
        warp = [a for n, a in calls if n == "region_set_warp"]
        self.assertEqual(len(warp), 1)
        self.assertEqual((warp[0]["region_id"], warp[0]["engine"], warp[0]["mode"]), ("902", "live", "crisp"))
        self.assertEqual(warp[0]["anchors"][0], {"source_time": 1.9, "timeline_time": 2.0})
        self.assertFalse(any(n == "tempo_set_points" for n, _ in calls))

    def test_conform_is_refused_where_it_cannot_be_heard_live(self):
        from hypnomix.session import tempo_ardour as TA
        d, f = self.session_with(follow=("Drums",))
        p = PJ.load(d)
        t = p.track("Drums")
        m = dict(beats=self.take_beats(start=1.9), down=0, snapped=0.9)
        for a, words in ((self.args(engine=None, apply="x.ardour"), "--engine"),
                         (self.args(), "warped already")):
            with self.assertRaises(SystemExit) as e:
                TA.follow(a, p, t, t.clips[0], m)
            self.assertIn(words, str(e.exception))
        d, f = self.session_with()
        p = PJ.load(d)
        t = p.track("Drums")
        for schemas, dirty, words in ((OLD_SCHEMAS, False, "no live warp"), (LIVE_SCHEMAS, True, "unsaved")):
            calls = []
            self.patch_engine(fake_engine(f, schemas, calls, dirty=dirty))
            with self.assertRaises(SystemExit) as e:
                TA.follow(self.args(), p, t, t.clips[0], m)
            self.assertIn(words, str(e.exception))
            self.assertFalse(any(n == "region_set_warp" for n, _ in calls))

    def test_follow_refuses_a_take_that_follows_the_tempo(self):
        from hypnomix.session import tempo_ardour as TA
        d, f = self.session_with(follow=("Drums",))
        p = PJ.load(d)
        t = p.track("Drums")
        m = dict(beats=self.take_beats(), down=0, snapped=0.9)
        with self.assertRaises(SystemExit) as e:
            TA.follow(self.args(conform=False, follow=True), p, t, t.clips[0], m)
        self.assertIn("Follow tempo off", str(e.exception))

    def breathe_args(self, **kw):
        base = dict(sections="3-4:+2", mix=None, amount=1.0, glide=2.0, ritard=0.0, preview=None, replace_tempo=False,
                    engine=None, apply=None, grid_only=False)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_breathe_when_every_audio_region_follows_the_tempo(self):
        import contextlib
        import io
        from hypnomix.session import tempo_ardour as TA
        d, f = self.session_with(follow=("Lead Vocal", "Harmony", "Drums"))
        calls = []
        self.patch_engine(fake_engine(f, LIVE_SCHEMAS, calls, follow_back=("900", "901", "902")))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(TA.breathe(self.breathe_args(engine=""), d), 0)
        self.assertTrue(any(n == "tempo_set_points" for n, _ in calls))
        self.assertIn("3 region(s) that follow the tempo were re-placed and re-stretched", out.getvalue())
        with self.assertRaises(SystemExit) as e:                      # a snapshot cannot re-place them
            TA.breathe(self.breathe_args(apply="Demo (breathing).ardour", grid_only=True), d)
        self.assertIn("--engine", str(e.exception))
        self.assertFalse((d / "Demo (breathing).ardour").exists())

    def test_breathe_names_the_regions_that_keep_their_time(self):
        from hypnomix.session import tempo_ardour as TA
        d, f = self.session_with(follow=("Drums",))
        calls = []
        self.patch_engine(fake_engine(f, LIVE_SCHEMAS, calls))
        with self.assertRaises(SystemExit) as e:
            TA.breathe(self.breathe_args(engine=""), d)
        self.assertIn("2 of the 3 audio region(s) keep their time", str(e.exception))
        self.assertIn("1 region(s) that follow the tempo", str(e.exception))
        self.assertIn("--grid-only", str(e.exception))
        self.assertFalse(any(n == "tempo_set_points" for n, _ in calls))


class Helper(unittest.TestCase):
    def test_live_is_read_from_the_tool_list(self):
        from hypnomix.project import ardour_warp as AW
        self.assertTrue(AW.live(None, LIVE_SCHEMAS))
        self.assertFalse(AW.live(None, OLD_SCHEMAS))
        self.assertFalse(AW.live(None, {}))

    def test_set_anchors_live_or_the_old_render(self):
        from hypnomix.project import ardour_warp as AW
        calls = []

        class Eng:
            def call(self, tool, args):
                calls.append(args)
                return {"regionId": "77", "previousRegionId": args["region_id"]} if "engine" not in args else {}
        self.assertEqual(AW.set_anchors(Eng(), "5", [(1, 2)], mode="mixed", is_live=True)[:2], ("5", "live"))
        self.assertEqual(calls[-1], {"region_id": "5", "anchors": [{"source_time": 1.0, "timeline_time": 2.0}],
                                     "engine": "live", "mode": "mixed"})
        self.assertEqual(AW.set_anchors(Eng(), "5", [(1, 2)], mode="mixed", is_live=False)[:2], ("77", "render"))
        self.assertNotIn("engine", calls[-1])
        self.assertNotIn("mode", calls[-1])


if __name__ == "__main__":
    unittest.main()
