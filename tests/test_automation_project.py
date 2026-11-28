"""Tests for hypnomix automation list/show/offset/dip on REAPER (.rpp) and HypnoMix Studio (.ardour) projects."""
import contextlib
import io
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix import project as PJ
from hypnomix.project import ardour_edit as AE
from hypnomix.project import rpp_edit as RE
from hypnomix.session import automation as AUTO

SR = 48000
SC = 282240000


def _a(sec):
    return f"a{int(round(sec * SC))}"


def _run_cli(argv):
    buf, err = io.StringIO(), io.StringIO()
    code = 0
    with mock.patch.object(sys, "argv", ["automation", *argv]), \
            contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        try:
            AUTO.main()
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
            if isinstance(e.code, str):
                err.write(e.code)
    return code, buf.getvalue(), err.getvalue()


def _make_rpp(folder):
    text = """<REAPER_PROJECT 0.1 "7.86/macOS-arm64" 1700000000
  TEMPO 120 4 4
  SAMPLERATE 48000 1 0
  <TRACK {11111111-1111-1111-1111-111111111111}
    NAME "Lead Vocal"
    VOLPAN 1 0 -1 -1 1
    MUTESOLO 0 0 0
    ISBUS 0 0
    <VOLENV2
      EGUID {22222222-2222-2222-2222-222222222222}
      ACT 1 -1
      VIS 1 1 1
      LANEHEIGHT 0 0
      ARM 0
      DEFSHAPE 0 -1 -1
      VOLTYPE 1
      PT 0 1 0
      PT 8 0.5 0
    >
    <FXCHAIN
      SHOW 0
      LASTSEL 0
      DOCKED 0
      BYPASS 0 0 0
      <JS "JS: Demo Filter" ""
        0.5 - - -
      >
      <PARMENV 0:0 0 1 0.5
        EGUID {33333333-3333-3333-3333-333333333333}
        ACT 1 -1
        VIS 1 1 1
        LANEHEIGHT 0 0
        ARM 0
        DEFSHAPE 0 -1 -1
        PT 0 0.25 0
        PT 4 0.75 0
      >
    >
  >
  <TRACK {44444444-4444-4444-4444-444444444444}
    NAME "Music Bus"
    VOLPAN 1 0 -1 -1 1
    MUTESOLO 0 0 0
    ISBUS 1 1
  >
  <TRACK {55555555-5555-5555-5555-555555555555}
    NAME "Drums"
    VOLPAN 1 0 -1 -1 1
    MUTESOLO 0 0 0
    ISBUS 2 -1
  >
>
"""
    p = folder / "Demo.rpp"
    p.write_text(text, encoding="utf-8")
    return p


def _make_ardour(folder, with_gain_env=False):
    d = folder / "Demo"
    af = d / "interchange" / "Demo" / "audiofiles"
    af.mkdir(parents=True)
    for f in ("lead.wav", "drums.wav"):
        sf.write(af / f, np.zeros(20 * SR, dtype=np.float32), SR, subtype="FLOAT")
    ev_block = (
        f'<AutomationList automation-id="gain" id="206" state="Play"><events>\n'
        f'{_a(0.0)} 0.5\n{_a(10.0)} 0.5\n</events></AutomationList>'
    ) if with_gain_env else '<AutomationList automation-id="gain" id="206" state="Off"/>'
    text = f"""<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="Demo" sample-rate="{SR}">
  <Sources>
    <Source name="lead.wav" type="audio" flags="" id="10" channel="0" origin=""/>
    <Source name="drums.wav" type="audio" flags="" id="11" channel="0" origin=""/>
  </Sources>
  <Routes>
    <Route version="7003" id="100" name="Master" default-type="audio">
      <PresentationInfo order="0" flags="MasterOut,OrderSet"/>
      <Processor id="101" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="200" name="Lead Vocal" default-type="audio" audio-playlist="500">
      <PresentationInfo order="1" flags="AudioTrack,OrderSet"/>
      <Controllable name="mute" value="0"/>
      <Processor id="201" name="Trim" active="1" type="trim"><Automation><AutomationList automation-id="trim" id="205" state="Off"/></Automation><Controllable name="trimcontrol" value="1"/></Processor>
      <Processor id="202" name="Amp" active="1" type="amp"><Automation>{ev_block}</Automation><Controllable name="gaincontrol" value="0.5"/></Processor>
    </Route>
    <Route version="7003" id="220" name="Drums" default-type="audio" audio-playlist="501">
      <PresentationInfo order="2" flags="AudioTrack,OrderSet"/>
      <IO name="Drums" direction="Output"><Port name="Drums/audio_out 1"><Connection other="Music Bus/audio_in 1"/></Port></IO>
      <Controllable name="mute" value="0"/>
      <Processor id="222" name="Amp" active="1" type="amp"><Automation><AutomationList automation-id="gain" id="226" state="Off"/></Automation><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="300" name="Music Bus" default-type="audio">
      <PresentationInfo order="3" flags="AudioBus,OrderSet"/>
      <Controllable name="mute" value="0"/>
      <Processor id="302" name="Amp" active="1" type="amp"><Automation><AutomationList automation-id="gain" id="306" state="Off"/></Automation><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="500" name="Lead Vocal" type="audio">
      <Region name="Lead.1" muted="0" opaque="1" start="{_a(0)}" length="{_a(20)}@{_a(0)}" layering-index="0" scale-amplitude="1"
              fade-in-active="0" fade-out-active="0" type="audio" source-0="10"/>
    </Playlist>
    <Playlist id="501" name="Drums" type="audio">
      <Region name="Drums.1" muted="0" opaque="1" start="{_a(0)}" length="{_a(20)}@{_a(0)}" layering-index="0" scale-amplitude="1"
              fade-in-active="0" fade-out-active="0" type="audio" source-0="11"/>
    </Playlist>
  </Playlists>
  <TempoMap superclocks-per-second="{SC}">
    <Tempos><Tempo npm="120" enpm="120" note-type="4" type="Constant" sclock="0" quarters="0:0" bbt="1|1|0" omega="0"/></Tempos>
    <Meters><Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/></Meters>
    <MusicTimes/>
  </TempoMap>
</Session>
"""
    p = d / "Demo.ardour"
    p.write_text(text, encoding="utf-8")
    return p


class TestReaperAutomation(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.folder = Path(self._td.name)
        self.rpp = _make_rpp(self.folder)
        self.orig_bytes = self.rpp.read_bytes()

    def test_list_and_show(self):
        code, out, err = _run_cli(["list", str(self.rpp)])
        self.assertEqual(code, 0, err)
        self.assertIn("Lead Vocal", out)
        self.assertIn("Volume", out)
        self.assertIn("Demo Filter/param 0", out)

        code, out, err = _run_cli(["show", str(self.rpp), "Lead Vocal", "Volume"])
        self.assertEqual(code, 0, err)
        self.assertIn("0.00 dB", out)
        self.assertIn("-6.02 dB", out)

        code, out, err = _run_cli(["show", str(self.rpp), "Lead Vocal", "Demo Filter/param 0"])
        self.assertEqual(code, 0, err)
        self.assertIn("0.25", out)
        self.assertIn("0.75", out)

    def test_offset_volenv_and_parmenv(self):
        out_vol = self.folder / "Demo-vol.rpp"
        code, out, err = _run_cli(["offset", str(self.rpp), str(out_vol), "Lead Vocal", "Volume", "-2"])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.rpp.read_bytes(), self.orig_bytes)
        self.assertEqual(RE.check(self.rpp, out_vol), [])
        proj = PJ.load(out_vol)
        pts = proj.track("Lead Vocal").envelopes["Volume"]
        self.assertAlmostEqual(20 * math.log10(pts[0][1]), -2.0, places=2)
        self.assertAlmostEqual(20 * math.log10(pts[1][1]), -8.02, places=1)

        out_prm = self.folder / "Demo-prm.rpp"
        code, out, err = _run_cli(["offset", str(self.rpp), str(out_prm), "Lead Vocal", "Demo Filter/param 0", "0.1"])
        self.assertEqual(code, 0, err)
        self.assertEqual(RE.check(self.rpp, out_prm), [])
        proj2 = PJ.load(out_prm)
        ppts = proj2.track("Lead Vocal").envelopes["Demo Filter/param 0"]
        self.assertAlmostEqual(ppts[0][1], 0.35, places=4)
        self.assertAlmostEqual(ppts[1][1], 0.85, places=4)

    def test_dip_and_guardrails(self):
        out_dip = self.folder / "Demo-dip.rpp"
        code, out, err = _run_cli(["dip", str(self.rpp), str(out_dip), "Lead Vocal", "Volume", "-2", "3", "5"])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.rpp.read_bytes(), self.orig_bytes)
        self.assertEqual(RE.check(self.rpp, out_dip), [])
        proj = PJ.load(out_dip)
        pts = proj.track("Lead Vocal").envelopes["Volume"]
        self.assertTrue(any(abs(t - 4.0) < 1e-3 for t, _ in pts))

        # Refuse overwriting source
        code, _, err = _run_cli(["dip", str(self.rpp), str(self.rpp), "Lead Vocal", "Volume", "-2", "3", "5"])
        self.assertEqual(code, 2)
        self.assertIn("overwrite", err.lower())

        # Refuse output in another folder
        other = self.folder / "sub"
        other.mkdir()
        code, _, err = _run_cli(["dip", str(self.rpp), str(other / "Demo-2.rpp"), "Lead Vocal", "Volume", "-2", "3", "5"])
        self.assertEqual(code, 2)
        self.assertIn("same folder", err.lower())

        # Refuse > 3 dB move
        code, _, err = _run_cli(["dip", str(self.rpp), str(self.folder / "Demo-big.rpp"), "Lead Vocal", "Volume", "-5", "3", "5"])
        self.assertEqual(code, 2)
        self.assertIn("3 dB", err)

        # Refuse bus carrying non-vocals
        code, _, err = _run_cli(["dip", str(self.rpp), str(self.folder / "Demo-bus.rpp"), "Music Bus", "Volume", "-2", "3", "5"])
        self.assertEqual(code, 2)
        self.assertIn("Drums", err)


class TestArdourAutomation(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.folder = Path(self._td.name)

    def test_list_show_offset_and_dip(self):
        src = _make_ardour(self.folder, with_gain_env=True)
        orig_bytes = src.read_bytes()

        code, out, err = _run_cli(["list", str(src)])
        self.assertEqual(code, 0, err)
        self.assertIn("Lead Vocal", out)
        self.assertIn("Volume", out)

        code, out, err = _run_cli(["show", str(src), "Lead Vocal", "Volume"])
        self.assertEqual(code, 0, err)
        self.assertIn("-6.02 dB", out)

        out_off = src.parent / "Demo-offset.ardour"
        code, out, err = _run_cli(["offset", str(src), str(out_off), "Lead Vocal", "Volume", "-2"])
        self.assertEqual(code, 0, err)
        self.assertEqual(src.read_bytes(), orig_bytes)
        self.assertEqual(AE.check(src, out_off, automation=True), [])
        proj = PJ.load(out_off)
        pts = proj.track("Lead Vocal").envelopes["Volume"]
        self.assertTrue(any(abs(20 * math.log10(v) - (-8.02)) < 0.15 for _, v in pts))

        out_dip = src.parent / "Demo-dip.ardour"
        code, out, err = _run_cli(["dip", str(src), str(out_dip), "Lead Vocal", "Volume", "-2", "3", "5"])
        self.assertEqual(code, 0, err)
        self.assertEqual(src.read_bytes(), orig_bytes)
        self.assertEqual(AE.check(src, out_dip, automation=True), [])

        # Refuse overwriting source
        code, _, err = _run_cli(["dip", str(src), str(src), "Lead Vocal", "Volume", "-2", "3", "5"])
        self.assertEqual(code, 2)

        # Refuse bus carrying non-vocals
        code, _, err = _run_cli(["dip", str(src), str(src.parent / "Demo-bus.ardour"), "Music Bus", "Volume", "-2", "3", "5"])
        self.assertEqual(code, 2)
        self.assertIn("Drums", err)



class TestArdourKeepsLane(unittest.TestCase):
    """An edit of part of a lane, or of a whole lane, keeps the points it did not touch."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.src = _make_ardour(Path(self._td.name), with_gain_env=True)
        text = self.src.read_text(encoding="utf-8")
        text = text.replace(f"{_a(10.0)} 0.5\n", f"{_a(2.0)} 0.5\n{_a(8.0)} 0.4\n{_a(10.0)} 0.5\n", 1)
        self.src.write_text(text, encoding="utf-8")

    def _levels(self, path):
        pts = PJ.load(path).track("Lead Vocal").envelopes["Volume"]
        return pts, lambda t: min(pts, key=lambda q: abs(q[0] - t))[1]

    def test_dip_keeps_points_outside_the_window(self):
        out = self.src.parent / "Demo-dip.ardour"
        code, _, err = _run_cli(["dip", str(self.src), str(out), "Lead Vocal", "Volume", "-2", "3", "4"])
        self.assertEqual(code, 0, err)
        pts, at = self._levels(out)
        self.assertAlmostEqual(20 * math.log10(at(8.0)), 20 * math.log10(0.4), places=1)
        self.assertAlmostEqual(20 * math.log10(at(10.0)), 20 * math.log10(0.5), places=1)

    def test_whole_lane_offset_keeps_its_shape(self):
        out = self.src.parent / "Demo-offset.ardour"
        code, _, err = _run_cli(["offset", str(self.src), str(out), "Lead Vocal", "Volume", "-2"])
        self.assertEqual(code, 0, err)
        pts, at = self._levels(out)
        self.assertAlmostEqual(20 * math.log10(at(8.0)), 20 * math.log10(0.4) - 2, places=1)


class TestReviewFixes(unittest.TestCase):
    """Refusals and the shape of what is written, found in review."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.folder = Path(self._td.name)

    def _rpp(self, extra_track="", vol_pts="PT 0 1 0\n      PT 8 0.5 0\n"):
        src = _make_rpp(self.folder)
        text = src.read_text(encoding="utf-8").replace("PT 0 1 0\n      PT 8 0.5 0\n", vol_pts, 1)
        if extra_track:
            text = text.rstrip()[:-1] + extra_track + ">\n"
        src.write_text(text, encoding="utf-8")
        return src

    @staticmethod
    def _pt_lines(path, env="VOLENV2"):
        lines, inside = [], False
        for ln in path.read_text(encoding="utf-8").splitlines():
            st = ln.strip()
            if st.startswith("<" + env):
                inside = True
            elif inside and st == ">":
                break
            elif inside and st.startswith("PT "):
                lines.append(st)
        return lines

    def test_reaper_track_fed_by_sends_counts_as_a_bus(self):
        src = self._rpp(extra_track="""  <TRACK {66666666-6666-6666-6666-666666666666}
    NAME "Reverb"
    VOLPAN 1 0 -1 -1 1
    ISBUS 0 0
    AUXRECV 2 0 1 0 0 0 0 0 0 -1:U 0 -1 ''
  >
""")
        code, _, err = _run_cli(["dip", str(src), str(self.folder / "Demo-ret.rpp"), "Reverb", "Volume", "-2", "3", "5"])
        self.assertEqual(code, 2)
        self.assertIn("Drums", err)
        self.assertFalse((self.folder / "Demo-ret.rpp").exists())

    def test_reaper_parameter_stays_in_its_range(self):
        src = self._rpp()
        out = self.folder / "Demo-prm.rpp"
        code, _, err = _run_cli(["offset", str(src), str(out), "Lead Vocal", "Demo Filter/param 0", "0.5"])
        self.assertEqual(code, 0, err)
        vals = [v for _, v in PJ.load(out).track("Lead Vocal").envelopes["Demo Filter/param 0"]]
        self.assertAlmostEqual(vals[0], 0.75, places=6)
        self.assertAlmostEqual(vals[1], 1.0, places=6)

    def test_reaper_points_keep_their_shape(self):
        src = self._rpp(vol_pts="PT 0 1 2\n      PT 8 0.5 5 0.3\n")
        out = self.folder / "Demo-off.rpp"
        code, _, err = _run_cli(["offset", str(src), str(out), "Lead Vocal", "Volume", "-1"])
        self.assertEqual(code, 0, err)
        pts = self._pt_lines(out)
        self.assertEqual(len(pts), 2)
        self.assertTrue(pts[0].endswith(" 2"), pts)
        self.assertTrue(pts[1].endswith(" 5 0.3"), pts)

    def test_reaper_refuses_to_split_a_curve(self):
        src = self._rpp(vol_pts="PT 0 1 5 0.3\n      PT 8 0.5 0\n")
        out = self.folder / "Demo-dip.rpp"
        code, _, err = _run_cli(["dip", str(src), str(out), "Lead Vocal", "Volume", "-2", "2", "3"])
        self.assertEqual(code, 2)
        self.assertIn("curved", err)
        self.assertFalse(out.exists())

    def test_reaper_dip_ramps_are_s_curves(self):
        src = self._rpp(vol_pts="PT 0 1 0\n")
        out = self.folder / "Demo-dip.rpp"
        code, _, err = _run_cli(["dip", str(src), str(out), "Lead Vocal", "Volume", "-2", "3", "5"])
        self.assertEqual(code, 0, err)
        self.assertEqual(RE.check(src, out), [])
        pts = PJ.load(out).track("Lead Vocal").envelopes["Volume"]
        ramp = [(t, 20 * math.log10(v)) for t, v in pts if 2.8 - 1e-6 <= t <= 4.0 + 1e-6]
        self.assertGreater(len(ramp), 10)                       # sampled, not one straight line
        mid = min(ramp, key=lambda q: abs(q[0] - 3.4))
        self.assertAlmostEqual(mid[1], -1.0, delta=0.1)          # half way down at the middle of the ramp
        early = min(ramp, key=lambda q: abs(q[0] - 3.1))
        self.assertGreater(early[1], -0.5)                       # slow start: under a straight line's -0.5 dB
        self.assertLessEqual(max(20 * math.log10(v) for _, v in pts), 1e-6)
        self.assertAlmostEqual(min(20 * math.log10(v) for _, v in pts), -2.0, places=3)

    def test_ardour_switched_off_lane_with_points_is_refused(self):
        src = _make_ardour(self.folder, with_gain_env=True)
        src.write_text(src.read_text(encoding="utf-8").replace('id="206" state="Play"', 'id="206" state="Off"'),
                       encoding="utf-8")
        before = src.read_bytes()
        out = src.parent / "Demo-dip.ardour"
        code, _, err = _run_cli(["dip", str(src), str(out), "Lead Vocal", "Volume", "-2", "3", "4"])
        self.assertEqual(code, 2)
        self.assertIn("switched off", err)
        self.assertFalse(out.exists())
        self.assertEqual(src.read_bytes(), before)

    def test_ardour_gain_alias_keeps_the_lane(self):
        src = _make_ardour(self.folder, with_gain_env=True)
        text = src.read_text(encoding="utf-8")
        src.write_text(text.replace(f"{_a(10.0)} 0.5\n", f"{_a(2.0)} 0.5\n{_a(8.0)} 0.4\n{_a(10.0)} 0.5\n", 1),
                       encoding="utf-8")
        out = src.parent / "Demo-dip.ardour"
        code, _, err = _run_cli(["dip", str(src), str(out), "Lead Vocal", "gain", "-2", "3", "4"])
        self.assertEqual(code, 0, err)
        pts = PJ.load(out).track("Lead Vocal").envelopes["Volume"]
        at8 = min(pts, key=lambda q: abs(q[0] - 8.0))[1]
        self.assertAlmostEqual(20 * math.log10(at8), 20 * math.log10(0.4), places=1)

    def test_ardour_whole_offset_without_automation_is_refused(self):
        src = _make_ardour(self.folder)
        out = src.parent / "Demo-off.ardour"
        code, _, err = _run_cli(["offset", str(src), str(out), "Lead Vocal", "Volume", "-2"])
        self.assertEqual(code, 2)
        self.assertIn("--from", err)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
