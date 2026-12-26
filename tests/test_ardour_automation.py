"""HypnoDAW sessions: tempo ramps read exactly, tempo maps written (file and engine form), level automation
written under the smooth-automation rules (file form), and vocallevel / tempomap --follow / breathe choosing where
their moves go. The same against the real engine: tests/test_ardour_automation_live.py."""
import math
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import soundfile as sf

from hypnomix import project as PJ
from hypnomix.engineer import automation_rules as RULES
from hypnomix.project import ardour as AR
from hypnomix.project import ardour_automation as AA
from hypnomix.project import ardour_edit as AE

SR = 48000
SC = 282240000


def a(sec):
    return f"a{int(round(sec * SC))}"


def session(tempos='<Tempo npm="120" enpm="120" note-type="4" type="Constant" sclock="0" quarters="0:0" bbt="1|1|0" omega="0"/>',
            bus_members=("Lead Vocal", "Harmony"), extra=""):
    """A small session: Lead Vocal, Harmony and Drums; the vocals (and `bus_members`) feed the Vox bus."""
    def route(rid, name, order, pl, to):
        out = (f'<IO name="{name}" direction="Output"><Port name="{name}/audio_out 1"><Connection other="{to}/audio_in 1"/>'
               f'</Port></IO>') if to else ""
        return f"""
    <Route version="7003" id="{rid}" name="{name}" default-type="audio" audio-playlist="{pl}">
      <PresentationInfo order="{order}" flags="AudioTrack,OrderSet"/>
      {out}
      <Controllable name="mute" value="0"/>
      <Processor id="{rid}1" name="Trim" active="1" type="trim"><Automation><AutomationList automation-id="trim" id="{rid}5" state="Off"/></Automation><Controllable name="trimcontrol" value="1"/></Processor>
      <Processor id="{rid}2" name="Amp" active="1" type="amp"><Automation><AutomationList automation-id="gain" id="{rid}6" state="Off"/></Automation><Controllable name="gaincontrol" value="0.5"/></Processor>
    </Route>"""
    routes = "".join(route(rid, n, i + 1, 500 + i, "Vox" if n in bus_members else None)
                     for i, (rid, n) in enumerate(((200, "Lead Vocal"), (210, "Harmony"), (220, "Drums"))))
    regions = "".join(f"""
    <Playlist id="{500 + i}" name="{n}" type="audio">
      <Region name="{n}.1" muted="0" opaque="1" start="{a(0)}" length="{a(20)}@{a(0)}" layering-index="0" scale-amplitude="1"
              fade-in-active="0" fade-out-active="0" type="audio" source-0="{10 + i}"/>
    </Playlist>""" for i, n in enumerate(("Lead Vocal", "Harmony", "Drums")))
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="Demo" sample-rate="{SR}">
  <Sources>
    <Source name="lead.wav" type="audio" flags="" id="10" channel="0" origin=""/>
    <Source name="harm.wav" type="audio" flags="" id="11" channel="0" origin=""/>
    <Source name="drums.wav" type="audio" flags="" id="12" channel="0" origin=""/>
  </Sources>
  <Routes>
    <Route version="7003" id="100" name="Master" default-type="audio">
      <PresentationInfo order="0" flags="MasterOut,OrderSet"/>
      <Processor id="101" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>{routes}
    <Route version="7003" id="300" name="Vox" default-type="audio">
      <PresentationInfo order="4" flags="AudioBus,OrderSet"/>
      <Controllable name="mute" value="0"/>
      <Processor id="3012" name="Amp" active="1" type="amp"><Automation><AutomationList automation-id="gain" id="3016" state="Off"/></Automation><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
  </Routes>
  <Playlists>{regions}{extra}
  </Playlists>
  <TempoMap superclocks-per-second="{SC}">
    <Tempos>{tempos}</Tempos>
    <Meters><Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/></Meters>
    <MusicTimes/>
  </TempoMap>
</Session>
"""


RAMP = ('<Tempo npm="100" enpm="140" note-type="4" type="Ramped" locked-to-meter="0" continuing="0" active="1" sclock="0" '
        'quarters="0:0" bbt="1|1|0" omega="1.4762849584278155e-10"/>'
        '<Tempo npm="140" enpm="140" note-type="4" type="Constant" locked-to-meter="0" continuing="0" active="1" '
        'sclock="2279182178" quarters="16:0" bbt="5|1|0" omega="0"/>')


class Base(unittest.TestCase):
    def make(self, text=None):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        d = Path(self._td.name) / "Demo"
        af = d / "interchange" / "Demo" / "audiofiles"
        af.mkdir(parents=True)
        for f in ("lead.wav", "harm.wav", "drums.wav"):
            sf.write(af / f, np.zeros(20 * SR, dtype=np.float32), SR, subtype="FLOAT")
        (d / "Demo.ardour").write_text(text or session(), encoding="utf-8")
        return d


class TempoRamps(Base):
    def test_a_ramp_is_read_exactly(self):
        midi = '<Playlist id="590" name="Keys" type="midi"><Region name="k" start="b0" length="b1920@b46080" type="midi"/></Playlist>'
        d = self.make(session(RAMP, extra=midi))
        p = PJ.load(d)
        self.assertFalse([w for w in p.warnings if "ramp" in w], p.warnings)          # no "read as a steady" any more
        root = p.native
        clock, bpm, bpb, n = AR.tempo_map(root, SR, 7003, [])
        self.assertEqual((bpm, n), (100.0, 2))
        self.assertAlmostEqual(clock.beats_to_s(16), 2279182178 / SC, places=7)        # the engine's own sclock
        self.assertAlmostEqual(clock.beats_to_s(8), 60 / (100 * 0.025) * math.log1p(0.025 * 8), places=9)
        self.assertAlmostEqual(clock.s_to_beats(clock.beats_to_s(11.3)), 11.3, places=9)
        self.assertAlmostEqual(clock.qpm_at(8), 120.0)
        # a region at quarter 24 (bar 7): the ramp, then 8 quarters at 140
        self.assertAlmostEqual(clock.pos("b46080"), 2279182178 / SC + 8 * 60 / 140, places=6)

    def test_points_from_a_tempo_line_steps_and_glides(self):
        line = [(0, 120), (14, 120), (16, 126), (30, 126), (32, 120), (64, 120)]       # glides of two beats
        pts = AA.from_beats(line)
        self.assertEqual([(x["beat"], x["bpm"], x["bpm_end"]) for x in pts],
                         [(0, 120, 120), (14, 120, 126), (16, 126, 126), (30, 126, 120), (32, 120, 120)])
        step = AA.from_beats([(0, 100), (8, 100), (8, 110), (16, 110), (16, 105), (24, 105)])
        self.assertEqual([(x["beat"], x["bpm"], x["bpm_end"]) for x in step], [(0, 100, 100), (8, 110, 110), (16, 105, 105)])
        self.assertEqual(AA.engine_points(pts)[1], {"bar": 4, "beat": 3, "bpm": 120, "bpm_end": 126})
        ramp = AA.from_beats([(0, 100), (16, 140)])
        self.assertAlmostEqual(AA.seconds(ramp, [16])[0], 2279182178 / SC, places=6)
        with self.assertRaises(ValueError):
            AA.from_beats([(0, 500)])

    def test_a_tempo_map_written_to_a_new_snapshot_reads_back_the_same(self):
        d = self.make()
        p = PJ.load(d)
        pts = AA.from_beats([(0, 100), (16, 140), (32, 140)])
        AA.write_tempo_file(p, pts)
        out = d / "Demo (tempo).ardour"
        AE.save(p, out)
        self.assertEqual(AE.check(d / "Demo.ardour", out, tempo=True), [])
        self.assertTrue(AE.check(d / "Demo.ardour", out))                              # without tempo=True: refused
        root = ET.parse(out).getroot()
        t = root.find("TempoMap/Tempos").findall("Tempo")
        self.assertEqual([(x.get("type"), x.get("sclock"), x.get("bbt")) for x in t],
                         [("Ramped", "0", "1|1|0"), ("Constant", "2279182178", "5|1|0")])
        self.assertAlmostEqual(float(t[0].get("omega")), 1.4762849584278155e-10, delta=1e-21)   # as the engine writes it
        q = PJ.load(out)
        self.assertEqual(q.tempo_changes, 2)
        self.assertEqual([c.start for c in q.tracks[0].clips], [0.0])                   # audio keeps its time

    def test_meter_changes_and_old_sessions_are_refused(self):
        d = self.make(session().replace('<Meters><Meter note-value="4" divisions-per-bar="4"', '<Meters><Meter note-value="4" divisions-per-bar="3"'))
        p = PJ.load(d)
        with self.assertRaises(ValueError) as e:
            AA.write_tempo_file(p, AA.from_beats([(0, 100)]))
        self.assertIn("3/4", str(e.exception))


class LevelAutomation(Base):
    def test_edge_points_are_gentle_s_curves(self):
        segs = [(2.0, 5.0, 0.0), (5.6, 8.0, -2.5), (8.6, 11.0, 0.0)]
        pts = AA.edge_points(segs, -6.0)
        self.assertEqual(pts[0][1], -6.0)
        self.assertEqual(min(v for _, v in pts), -8.5)
        args = {"track_id": "1", "control": "gain", "curve": "s_curve", "points": [{"time": t, "value": v} for t, v in pts],
                "start": pts[0][0], "end": pts[-1][0]}
        self.assertEqual(RULES.check(args, None, RULES.line_from(None, -6.0)), [])
        self.assertLess(RULES.steepest(pts), 7)
        with self.assertRaises(ValueError):                                             # over the 3 dB a line may move
            AA.edge_points([(0, 2, -3.0), (2.4, 4, 3.0)])
        self.assertEqual(AA.edge_points([(0, 2, 0.0)]), [])

    def test_written_into_a_new_snapshot_under_the_rules(self):
        d = self.make()
        p = PJ.load(d)
        lead = p.track("Lead Vocal")
        pts = AA.edge_points([(2.0, 5.0, 0.0), (5.6, 8.0, -2.0), (8.6, 11.0, 0.0)], -6.0206)
        n = AA.write_file(p, lead, "gain", pts)
        self.assertGreater(n, 20)
        out = d / "Demo (levels).ardour"
        AE.save(p, out)
        self.assertEqual(AE.check(d / "Demo.ardour", out, automation=True), [])
        q = PJ.load(out)
        env = q.track("Lead Vocal").envelopes["Volume"]
        self.assertAlmostEqual(min(v for _, v in env), 0.5 * 10 ** (-2 / 20), places=3)
        with self.assertRaises(ValueError) as e:                                        # it plays automation now
            AA.write_file(p, lead, "gain", pts)
        self.assertIn("already has automation", str(e.exception))

    def test_never_a_bus_that_carries_non_vocals(self):
        d = self.make(session(bus_members=("Lead Vocal", "Harmony", "Drums")))
        p = PJ.load(d)
        vox = p.track("Vox")
        self.assertEqual(RULES.non_vocal(AA.facts_of(p, vox)), ["Drums"])
        with self.assertRaises(ValueError) as e:
            AA.write_file(p, vox, "gain", AA.edge_points([(2.0, 5.0, -2.0)], 0.0))
        self.assertIn("Vox carries Drums", str(e.exception))

    def test_a_level_that_is_silence_or_missing_is_never_taken_for_0_db(self):
        pts = AA.edge_points([(2.0, 5.0, 0.0), (5.6, 8.0, -2.0), (8.6, 11.0, 0.0)], 0.0)
        for value in ('value="0"', ""):                                     # a fader at -inf; no value in the file
            p = PJ.load(self.make(session().replace('<Controllable name="gaincontrol" value="0.5"/>',
                                                    f'<Controllable name="gaincontrol" {value}/>', 1)))
            with self.assertRaises(ValueError) as e:
                AA.write_file(p, p.track("Lead Vocal"), "gain", pts)
            self.assertIn("never assumes 0 dB", str(e.exception))

    def test_vocallevel_on_the_engine_never_rides_a_fader_at_minus_infinity(self):
        import contextlib
        import io
        from unittest import mock
        from hypnomix.project import ardour_groups as AG
        from hypnomix.workflow import vocallevel_ardour as VA
        written = []

        class Eng:
            url = "http://127.0.0.1:1/mcp"

            def __init__(self, url=None):
                pass

            def has(self, *tools):
                return True

            def call(self, tool, args=None):
                if tool == "tracks_list":
                    return {"tracks": [{"id": "210", "name": "Harmony"}, {"id": "200", "name": "Lead Vocal"}]}
                if tool == "automation_list":
                    return {"trackId": args["track_id"], "trackName": "Harmony", "isBus": False, "feeders": [],
                            "controls": [{"control": "trim", "name": "Trim", "current": None, "points": 0, "state": "manual"}]}
                if tool == "session_list_snapshots":
                    return {"folder": str(d)}
                if tool == "automation_write":
                    written.append(args)
                    return {"written": len(args["points"])}
                return {}
        d = self.make()
        p = PJ.load(d)
        a = SimpleNamespace(group=None, engine="", apply=None)
        out = io.StringIO()
        with mock.patch.object(AG, "Engine", Eng), mock.patch.object(AG, "require_open", lambda eng, path: False), \
                contextlib.redirect_stdout(out):
            code = VA.run(p, d / "Demo.ardour", a, {"Harmony": [(1, 3, -2.0), (3.5, 6, 0.0)]}, ["Lead Vocal", "Harmony"], "Lead Vocal")
        self.assertEqual(written, [])                                       # nothing sent: -inf is not 0 dB
        self.assertEqual(code, 1)
        self.assertIn("never assumes 0 dB", out.getvalue())

    def test_the_file_writer_keeps_the_lanes_original_line(self):
        import json
        from hypnomix.engineer import automation_original as AO
        d = self.make()
        p = PJ.load(d)
        pts = AA.edge_points([(2.0, 5.0, 0.0), (5.6, 8.0, -2.0), (8.6, 11.0, 0.0)], -6.0206)
        AA.write_file(p, p.track("Lead Vocal"), "gain", pts)
        kept = json.loads((d / AO.FILE).read_text(encoding="utf-8"))["lines"]
        self.assertAlmostEqual(kept["200|gain"]["value"], 20 * math.log10(0.5), places=4)

    def test_a_line_that_starts_near_the_songs_start_keeps_its_s_curve_long_enough(self):
        for start in (0.1, 0.3, 0.5):
            pts = AA.edge_points([(start, 3.0, -3.0)], 0.0)
            self.assertEqual(pts[0], (0.0, 0.0))
            self.assertGreaterEqual(pts[1][0] - pts[0][0], RULES.shortest(3.0), (start, pts))
            args = {"control": "gain", "curve": "s_curve", "points": [list(q) for q in pts], "start": pts[0][0], "end": pts[-1][0]}
            self.assertEqual(RULES.check(args, None, RULES.flat(0.0)), [], (start, pts))

    def test_vocallevel_puts_trims_on_trim_and_the_evening_on_the_vocal_bus(self):
        from hypnomix.workflow import vocallevel_ardour as VA
        gains = {"Harmony": [(1, 3, -2.0), (3.5, 6, 0.0)], "__group__": [(1, 3, 0.0), (3.5, 6, 1.5)]}
        p = PJ.load(self.make())
        todo, notes = VA.plan_controls(p, gains, "Vox", ["Lead Vocal", "Harmony"])
        self.assertEqual([(n, c) for n, c, _ in todo], [("Harmony", "trim"), ("Vox", "gain")])
        p = PJ.load(self.make(session(bus_members=("Lead Vocal", "Harmony", "Drums"))))
        todo, notes = VA.plan_controls(p, gains, "Vox", ["Lead Vocal", "Harmony"])
        self.assertEqual([(n, c) for n, c, _ in todo], [("Harmony", "trim"), ("Lead Vocal", "gain"), ("Harmony", "gain")])
        self.assertIn("also carries Drums", notes[0])


FILTER = ('<Processor id="2209" name="ACE High/Low Pass Filter" active="1" type="luaproc"><Automation>'
          '<AutomationList automation-id="parameter-4" id="2210" interpolation-style="Logarithmic" state="Off"/>'
          '</Automation><Controllable name="Low Pass Cut off frequency" id="2211" flags="" value="16000" parameter="4"/>'
          '</Processor>')


BUS_FILTER = FILTER.replace('id="2209"', 'id="3009"').replace('id="2210"', 'id="3010"').replace('id="2211"', 'id="3011"')


def with_filters(text, bus=True):
    """The Drums filter, and (bus) the same filter on the Vox bus too; 80 s of audio."""
    text = text.replace('<Processor id="2202" name="Amp"', FILTER + '<Processor id="2202" name="Amp"')
    if bus:
        text = text.replace('<Processor id="3012" name="Amp"', BUS_FILTER + '<Processor id="3012" name="Amp"')
    return text.replace(f'length="{a(20)}@{a(0)}"', f'length="{a(80)}@{a(0)}"')


class PlugInsOnBuses(Base):
    def long(self, text):
        d = self.make(text)
        for f in ("lead.wav", "harm.wav", "drums.wav"):
            sf.write(d / "interchange" / "Demo" / "audiofiles" / f, np.zeros(80 * SR, dtype=np.float32), SR, subtype="FLOAT")
        return d

    def test_the_file_writer_never_writes_a_mixed_bus_plug_in(self):
        sweep = [(0.0, 400.0), (8.0, 16000.0)]
        p = PJ.load(self.long(with_filters(session(bus_members=("Lead Vocal", "Harmony", "Drums")))))
        with self.assertRaises(ValueError) as e:
            AA.write_file(p, p.track("Vox"), "plugin:3009:4", sweep)
        self.assertIn("Vox carries Drums, not only vocals: its plug-in automation is never written", str(e.exception))
        self.assertEqual(AA.write_file(p, p.track("Drums"), "plugin:2209:4", sweep), 2)       # a track: written
        p = PJ.load(self.long(with_filters(session())))                                     # Vox: vocals only
        self.assertEqual(AA.write_file(p, p.track("Vox"), "plugin:3009:4", sweep), 2)

    def test_motion_skips_a_mixed_bus_and_says_so(self):
        from hypnomix.session import motion_ardour as MA
        d = self.long(with_filters(session(bus_members=("Lead Vocal", "Harmony", "Drums"))))
        p = PJ.load(d)
        tg = MA.targets_file(p)
        self.assertEqual({t["track"]: t["others"] for t in tg}, {"Drums": [], "Vox": ["Drums"]})
        fs, meta = MA.propose(p, tg)
        self.assertTrue(fs)
        self.assertEqual({f["track"] for f in fs}, {"Drums"})                 # the bus is preferred, but not this one
        self.assertEqual([(s["track"], s["others"]) for s in meta["skipped"]], [("Vox", ["Drums"])])
        self.assertIn("its plug-in automation is never written", meta["skipped"][0]["why"])
        import contextlib
        import io
        out = io.StringIO()
        ns = SimpleNamespace(als=str(d), mix=None, style=str(d / "none.json"), json=None, engine=None, apply=None, ids=None)
        with contextlib.redirect_stdout(out):
            self.assertEqual(MA.main(ns), 0)
        self.assertIn("skipped ACE High/Low Pass Filter: Low Pass Cut off frequency on Vox: Vox carries Drums, not only "
                      "vocals: its plug-in automation is never written", out.getvalue())
        self.assertIn("filters to move: ACE High/Low Pass Filter: Low Pass Cut off frequency on Drums;", out.getvalue())
        p = PJ.load(self.long(with_filters(session())))                     # a bus of vocals only: still preferred
        fs, meta = MA.propose(p, MA.targets_file(p))
        self.assertEqual((fs[0]["track"], meta["skipped"]), ("Vox", []))

    def test_motion_never_writes_its_json_over_a_file(self):
        from hypnomix.session import motion_ardour as MA
        d = self.long(with_filters(session()))
        old = d / "motion.json"
        old.write_text("keep me", encoding="utf-8")
        ns = SimpleNamespace(als=str(d), mix=None, style=str(d / "none.json"), json=str(old), engine=None, apply=None, ids=None)
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as e:
            MA.main(ns)
        self.assertIn("already exists", str(e.exception))
        self.assertEqual(old.read_text(encoding="utf-8"), "keep me")

    def test_motion_on_the_engine_skips_a_mixed_bus_too(self):
        from hypnomix.session import motion_ardour as MA
        ctl = lambda pid: dict(control=f"plugin:{pid}:4", kind="plugin", name="Cut off", parameterName="Low Pass Cut off frequency",
                               pluginName="ACE High/Low Pass Filter", current=16000.0, min=20.0, max=20000.0, points=0)
        routes = {"1": dict(trackId="1", trackName="Drums", isBus=False, feeders=[], controls=[ctl(11)]),
                  "2": dict(trackId="2", trackName="Band", isBus=True, controls=[ctl(22)],
                            feeders=[{"trackId": "1", "name": "Drums", "routeType": "audio_track"},
                                     {"trackId": "4", "name": "Lead Vocal", "routeType": "audio_track"}]),
                  "3": dict(trackId="3", trackName="Vox", isBus=True, controls=[ctl(33)],
                            feeders=[{"trackId": "4", "name": "Lead Vocal", "routeType": "audio_track"},
                                     {"trackId": "5", "name": "Strings Bus", "routeType": "bus"}]),
                  "6": dict(trackId="6", trackName="Choir", isBus=True, controls=[ctl(66)],
                            feeders=[{"trackId": "4", "name": "Lead Vocal", "routeType": "audio_track"}])}

        class Eng:
            def call(self, tool, args):
                if tool == "tracks_list":
                    return {"tracks": [{"id": k, "name": v["trackName"], "type": "bus" if v["isBus"] else "audio"} for k, v in routes.items()]}
                if tool == "automation_list" and args["track_id"] in routes:
                    return routes[args["track_id"]]
                raise RuntimeError("Route not found")                       # the Strings Bus cannot be read
        tg = MA.targets_engine(Eng())
        self.assertEqual({t["track"]: t["others"] for t in tg},
                         {"Drums": [], "Band": ["Drums"], "Vox": ["Strings Bus"], "Choir": []})
        ok, skipped = MA.allowed(tg)
        self.assertEqual(([t["track"] for t in ok], [s["track"] for s in skipped]), (["Drums", "Choir"], ["Band", "Vox"]))
        self.assertEqual(sorted(ok, key=lambda t: (not t["bus"], t["high"]))[0]["track"], "Choir")   # a vocals-only bus first
        with self.assertRaises(ValueError) as e:                             # the writer refuses it as well
            AA.write_engine(Eng(), "2", "plugin:22:4", [(0.0, 400.0), (8.0, 16000.0)])
        self.assertIn("Band carries Drums", str(e.exception))


def with_return(text, senders=("Lead Vocal", "Guitar"), external=(), into_fx=False, active="1"):
    """A Guitar track, a Reverb return (a filter, its fader) fed by aux sends from `senders` and external sends from
    `external`; into_fx: the Reverb's output goes into an FX bus that nothing else feeds."""
    rid = {"Lead Vocal": "200", "Harmony": "210", "Drums": "220", "Guitar": "230"}
    out = ('<IO name="Reverb" direction="Output"><Port name="Reverb/audio_out 1"><Connection other="FX/audio_in 1"/></Port></IO>'
           if into_fx else "")
    routes = f"""
    <Route version="7003" id="230" name="Guitar" default-type="audio" audio-playlist="590">
      <PresentationInfo order="5" flags="AudioTrack,OrderSet"/>
      <Processor id="2301" name="Trim" active="1" type="trim"><Controllable name="trimcontrol" value="1"/></Processor>
      <Processor id="2302" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="400" name="Reverb" default-type="audio">
      <PresentationInfo order="6" flags="AudioBus,OrderSet"/>{out}
      {BUS_FILTER.replace('id="3009"', 'id="4009"').replace('id="3010"', 'id="4010"').replace('id="3011"', 'id="4011"')}
      <Processor id="4012" name="Amp" active="1" type="amp"><Automation><AutomationList automation-id="gain" id="4016" state="Off"/></Automation><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="500" name="FX" default-type="audio">
      <PresentationInfo order="7" flags="AudioBus,OrderSet"/>
      <Processor id="5012" name="Amp" active="1" type="amp"><Automation><AutomationList automation-id="gain" id="5016" state="Off"/></Automation><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
  </Routes>"""
    text = text.replace("\n  </Routes>", routes, 1)
    for n in senders:
        text = text.replace(
            f'<Processor id="{rid[n]}1" name="Trim"', f'<Processor id="{rid[n]}7" name="Reverb" active="{active}" type="intsend" '
            f'target="400"/><Processor id="{rid[n]}1" name="Trim"', 1)
    for n in external:
        text = text.replace(f'<Processor id="{rid[n]}1" name="Trim"', f'<Processor id="{rid[n]}8" name="Out" active="0" type="send">'
                            f'<IO name="Out" direction="Output"><Port name="Out/audio_out 1"><Connection other="Reverb/audio_in 1"/>'
                            f'</Port></IO></Processor><Processor id="{rid[n]}1" name="Trim"', 1)
    return text


class SendFedReturns(Base):
    SWEEP = [(0.0, 400.0), (8.0, 16000.0)]
    RIDE = [(2.0, 0.0), (3.2, -2.0), (5.0, -2.0), (6.2, 0.0)]

    def load(self, text):
        p = PJ.load(self.make(text))
        return p, p.track("Reverb")

    def test_a_return_fed_by_a_vocal_and_a_guitar_is_never_automated(self):
        p, rev = self.load(with_return(session()))
        self.assertEqual(RULES.non_vocal(AA.facts_of(p, rev)), ["Guitar"])
        for control, pts in (("gain", self.RIDE), ("plugin:4009:4", self.SWEEP)):
            with self.assertRaises(ValueError) as e:
                AA.write_file(p, rev, control, pts)
            self.assertIn("Reverb carries Guitar, not only vocals", str(e.exception))
        p, rev = self.load(with_return(session(), active="0"))           # switched off: it still counts
        self.assertEqual(RULES.non_vocal(AA.facts_of(p, rev)), ["Guitar"])

    def test_a_return_fed_only_by_vocal_sends_may_be(self):
        p, rev = self.load(with_return(session(), senders=("Lead Vocal", "Harmony")))
        self.assertEqual([f["name"] for f in AA.facts_of(p, rev)["feeders"]], ["Lead Vocal", "Harmony"])
        self.assertEqual(AA.write_file(p, rev, "plugin:4009:4", self.SWEEP), 2)
        self.assertGreater(AA.write_file(p, rev, "gain", self.RIDE), 2)

    def test_an_external_send_counts_and_a_chained_bus_carries_it_too(self):
        p, rev = self.load(with_return(session(), senders=("Lead Vocal",), external=("Guitar",), into_fx=True))
        self.assertEqual(RULES.non_vocal(AA.facts_of(p, rev)), ["Guitar"])
        fx = p.track("FX")
        self.assertEqual(RULES.non_vocal(AA.facts_of(p, fx)), ["Guitar"])              # Reverb goes into FX
        with self.assertRaises(ValueError) as e:
            AA.write_file(p, fx, "gain", self.RIDE)
        self.assertIn("FX carries Guitar", str(e.exception))
        p, rev = self.load(with_return(session(), senders=("Lead Vocal", "Harmony"), into_fx=True))
        self.assertEqual(RULES.non_vocal(AA.facts_of(p, p.track("FX"))), [])

    def test_a_sidechain_key_is_not_what_a_route_carries(self):
        text = with_return(session(), senders=("Lead Vocal",), external=("Guitar",)).replace(
            '<Processor id="4012" name="Amp"', '<Processor id="4013" name="SC" type="sidechain"><IO name="Reverb/SC" '
            'direction="Input"><Port name="Reverb/sc_in 1"/></IO></Processor><Processor id="4012" name="Amp"')
        p, rev = self.load(text)
        self.assertEqual(RULES.non_vocal(AA.facts_of(p, rev)), ["Guitar"])            # wired to its input: carried
        p, rev = self.load(text.replace('<Connection other="Reverb/audio_in 1"/>', '<Connection other="Reverb/sc_in 1"/>'))
        self.assertEqual(RULES.non_vocal(AA.facts_of(p, rev)), [])                     # only keying it: not carried

    def test_motion_skips_a_send_fed_return(self):
        from hypnomix.session import motion_ardour as MA
        p, _ = self.load(with_filters(with_return(session()), bus=False))
        tg = MA.targets_file(p)
        self.assertEqual({t["track"]: t["others"] for t in tg}, {"Drums": [], "Reverb": ["Guitar"]})
        fs, meta = MA.propose(p, tg)
        self.assertEqual(({f["track"] for f in fs}, [s["track"] for s in meta["skipped"]]), ({"Drums"}, ["Reverb"]))


class MotionSweeps(Base):
    def test_filter_risers_are_options_written_into_a_new_snapshot(self):
        from hypnomix.session import motion_ardour as MA
        text = session().replace('<Processor id="2202" name="Amp"', FILTER + '<Processor id="2202" name="Amp"')
        text = text.replace(f'length="{a(20)}@{a(0)}"', f'length="{a(80)}@{a(0)}"')
        d = self.make(text)
        for f in ("lead.wav", "harm.wav", "drums.wav"):
            sf.write(d / "interchange" / "Demo" / "audiofiles" / f, np.zeros(80 * SR, dtype=np.float32), SR, subtype="FLOAT")
        p = PJ.load(d)
        tg = MA.targets_file(p)
        self.assertEqual([(t["track"], t["control"], t["base"], t["high"]) for t in tg], [("Drums", "plugin:2209:4", 16000.0, False)])
        fs, meta = MA.propose(p, tg)
        self.assertEqual([f["where"] for f in fs], ["into bar 9", "into bar 17", "into bar 25", "into bar 33"])
        pts = fs[1]["move"]["points"]
        self.assertAlmostEqual(pts[0][0], 16 * 2.0 - 8 * 2.0)            # 8 bars of 2 s before bar 17
        self.assertAlmostEqual(pts[0][1], 16000 * 2 ** -3.2, places=1)    # 3.2 octaves under where it sits
        self.assertEqual(pts[-1], [32.0, 16000.0])                         # open again on the downbeat
        ns = SimpleNamespace(als=str(d), mix=None, style=str(d / "none.json"), json=None, engine=None,
                             apply="Demo (motion).ardour", ids="motion-2,motion-4")
        self.assertEqual(MA.main(ns), 0)
        q = PJ.load(d / "Demo (motion).ardour")
        al = next(x for x in q.native.iter("AutomationList") if x.get("automation-id") == "parameter-4")
        self.assertEqual((al.get("state"), len(al.findtext("events").split())), ("Play", 8))
        with self.assertRaises(SystemExit):                                # nothing by default: --ids
            MA.main(SimpleNamespace(**dict(vars(ns), ids=None, apply="Demo (m2).ardour")))
        from unittest import mock
        earlier = d / "Demo (m3) (BROKEN, do not open).ardour.txt"         # a snapshot that failed its check before
        earlier.write_text("the earlier one", encoding="utf-8")
        with mock.patch.object(AE, "check", lambda *a, **k: ["a check that fails"]):
            self.assertEqual(MA.main(SimpleNamespace(**dict(vars(ns), apply="Demo (m3).ardour"))), 1)
        self.assertEqual(earlier.read_text(encoding="utf-8"), "the earlier one")   # never written over
        self.assertEqual(len(list(d.glob("Demo (m3) (BROKEN, do not open)*"))), 2)       # the new one beside it


class TempoCommands(Base):
    def args(self, **kw):
        base = dict(conform=False, follow=True, anyway=False, replace_tempo=False, bpb=4, per="bar", engine=None,
                    apply=None)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_follow_makes_the_grid_follow_the_take(self):
        from hypnomix.session import tempo_ardour as TA
        d = self.make()
        p = PJ.load(d)
        t = p.track("Drums")
        clip = t.clips[0]
        # a take that speeds up a little: beats from 1.0 s, 0.5 s apart, getting 1% shorter each bar
        beats, x, period = [], 1.0, 0.5
        for bar in range(8):
            for _ in range(4):
                beats.append(x)
                x += period
            period *= 0.99
        m = dict(beats=beats, down=0, snapped=0.9)
        a = self.args(apply="Demo (tempo map).ardour")
        self.assertEqual(TA.follow(a, p, t, clip, m), 0)
        out = d / "Demo (tempo map).ardour"
        q = PJ.load(out)
        clock, *_ = AR.tempo_map(q.native, SR, 7003, [])
        for k in range(8):                                                           # bar lines land on the take's
            self.assertAlmostEqual(clock.beats_to_s(4 + 4 * k), beats[4 * k], delta=0.002)
        self.assertEqual(q.tracks[2].clips[0].start, 0.0)                             # the take stays as played
        with self.assertRaises(SystemExit):
            TA.follow(self.args(conform=True, follow=False, apply="x.ardour"), p, t, clip, m)

    def follow(self, m, start=0.0, **kw):
        """tempomap --follow on the drums, written into a new snapshot: (the grid's clock, its meters)."""
        from hypnomix.session import tempo_ardour as TA
        d = self.make()
        p = PJ.load(d)
        t = p.track("Drums")
        self.assertEqual(TA.follow(self.args(apply="Demo (map).ardour", **kw), p, t, t.clips[0], m), 0)
        q = PJ.load(d / "Demo (map).ardour")
        clock, *_ = AR.tempo_map(q.native, SR, 7003, [])
        return clock, [(int(x.get("divisions-per-bar")), int(x.get("note-value")), x.get("bbt"))
                       for x in q.native.iter("Meter")]

    def test_a_take_that_starts_almost_at_once_gets_a_short_first_bar(self):
        for start, short in ((0.45, (1, 4)), (0.1, (1, 8)), (0.03, (1, 32))):
            with self.subTest(start=start):           # a whole bar before it would be faster than the engine can go
                beats = [start + 0.5 * k for k in range(24)]
                clock, meters = self.follow(dict(beats=beats, down=0, snapped=0.9))
                self.assertEqual(meters, [(*short, "1|1|0"), (4, 4, "2|1|0")])
                q0 = short[0] * 4.0 / short[1]
                for k in range(5):
                    self.assertAlmostEqual(clock.beats_to_s(q0 + 4 * k), beats[4 * k], delta=0.002)

    @staticmethod
    def steady(first, bars=8):
        rows = [dict(kind="bar", num=4, den=4, bpm=120.0, start=first + 2 * k, end=first + 2 * k + 2) for k in range(bars)]
        return dict(beats=[], down=0, snapped=0.9, map=dict(steady=True, bpm=120.0, meters=[{}], bars=rows))

    def test_a_steady_song_whose_music_starts_later_has_its_bars_on_the_music(self):
        clock, meters = self.follow(self.steady(2.7))
        self.assertEqual(meters, [(4, 4, "1|1|0")])
        for k in range(4):                            # one bar of lead-in; the grid used to start at 0, 0.7 s beside the music
            self.assertAlmostEqual(clock.beats_to_s(4 + 4 * k), 2.7 + 2 * k, delta=0.002)
        clock, meters = self.follow(self.steady(4.0))  # two empty bars at the tempo of the song: still one tempo
        self.assertAlmostEqual(clock.beats_to_s(8), 4.0, delta=0.002)
        self.assertEqual(len(clock.tempos), 1)

    def test_the_open_engine_gets_the_meters_and_the_tempos_that_go_with_them(self):
        bars = [dict(beat=0.0, bar=1, num=1, den=4), dict(beat=1.0, bar=2, num=4, den=4), dict(beat=9.0, bar=4, num=6, den=8)]
        pts = [dict(beat=b, bpm=v, bpm_end=v) for b, v in ((0, 133.0), (1.0, 120.0), (5.0, 118.0), (12.0, 121.0))]
        calls = []

        class Eng:
            meters = [{"bbt": {"bar": 1}, "divisionsPerBar": 4, "noteValue": 4}]

            def call(self, tool, args):
                calls.append((tool, args))
                return {"meters": self.meters}
        AA.write_tempo_engine(Eng(), pts, 4, bars)
        self.assertEqual([(a["bar"], a["divisions_per_bar"], a["note_value"]) for n, a in calls if n == "tempo_set_meter"],
                         [(1, 1, 4), (2, 4, 4), (4, 6, 8)])
        self.assertEqual([(p["bar"], p["beat"], p["bpm"]) for p in calls[-1][1]["points"]],
                         [(1, 1, 133.0), (2, 1, 120.0), (3, 1, 118.0), (5, 1, 121.0)])
        calls.clear()                                  # a song with a meter change the map does not have: nothing is written
        Eng.meters = Eng.meters + [{"bbt": {"bar": 7}, "divisionsPerBar": 3, "noteValue": 4}]
        with self.assertRaises(ValueError):
            AA.write_tempo_engine(Eng(), pts, 4, bars)
        self.assertEqual([n for n, _ in calls], ["tempo_get_map"])

    def test_new_meters_are_counted_as_undo_steps_and_go_again_when_the_tempos_are_refused(self):
        bars = [dict(beat=0.0, bar=1, num=4, den=4), dict(beat=8.0, bar=3, num=7, den=8)]
        pts = [dict(beat=0, bpm=120.0, bpm_end=120.0)]
        calls = []

        class Eng:
            bad = False

            def call(self, tool, args):
                calls.append((tool, args))
                if tool == "tempo_set_points" and self.bad:
                    raise RuntimeError("refused")
                return {"meters": [{"bbt": {"bar": 1}, "divisionsPerBar": 4, "noteValue": 4}]} if tool == "tempo_get_map" else {}
        self.assertEqual(AA.write_tempo_engine(Eng(), pts, 4, bars)["undoSteps"], 2)
        Eng.bad = True
        with self.assertRaises(RuntimeError):
            AA.write_tempo_engine(Eng(), pts, 4, bars)
        self.assertEqual(calls[-1], ("session_undo", {"count": 1}))

    def test_breathe_needs_grid_only_when_the_session_has_audio(self):
        from hypnomix.session import tempo_ardour as TA
        d = self.make()
        a = SimpleNamespace(sections="3-4:+2", mix=None, amount=1.0, glide=2.0, ritard=0.0, preview=None,
                            replace_tempo=False, engine=None, apply="Demo (breathing).ardour", grid_only=False)
        with self.assertRaises(SystemExit) as e:
            TA.breathe(a, d)
        self.assertIn("--grid-only", str(e.exception))
        a.grid_only = True
        self.assertEqual(TA.breathe(a, d), 0)
        q = PJ.load(d / "Demo (breathing).ardour")
        tempos = q.native.find("TempoMap/Tempos").findall("Tempo")
        self.assertEqual([(x.get("bbt"), x.get("type")) for x in tempos][:3],
                         [("1|1|0", "Constant"), ("2|3|0", "Ramped"), ("3|1|0", "Constant")])
        self.assertAlmostEqual(float(tempos[2].get("npm")), 122.4)

    def test_breathe_never_writes_its_preview_over_a_file(self):
        from hypnomix.session import tempo_ardour as TA
        d = self.make()
        mix, old = d / "mix.wav", d / "old preview.wav"
        sf.write(mix, np.zeros(SR, dtype=np.float32), SR, subtype="FLOAT")
        old.write_bytes(b"keep me")
        a = SimpleNamespace(sections="3-4:+2", mix=str(mix), amount=1.0, glide=2.0, ritard=0.0, preview=str(old),
                            replace_tempo=False, engine=None, apply=None, grid_only=True)
        with self.assertRaises(SystemExit) as e:
            TA.breathe(a, d)
        self.assertIn("already exists", str(e.exception))
        self.assertEqual(old.read_bytes(), b"keep me")
        from hypnomix.session import breathe as BR                       # a Live set too, before anything is read
        with self.assertRaises(SystemExit) as e:
            BR.main([str(d / "Song.als"), "--mix", str(mix), "--sections", "3-4:+2", "--preview", str(old)])
        self.assertIn("already exists", str(e.exception))
        self.assertEqual(old.read_bytes(), b"keep me")


if __name__ == "__main__":
    unittest.main()
