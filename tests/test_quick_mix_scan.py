"""Tests for Quick Mix & Master scan mode (skips slow review/repair work)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import dawreview as DR
from hypnomix.app import server as SV
from hypnomix.workflow import scan as SC
from hypnomix.workflow import scan_project as SP

ROOT = Path(__file__).resolve().parents[1]
SR = 48000
SC_UNIT = 282240000


def _a(sec):
    return f"a{int(round(sec * SC_UNIT))}"


def _make_studio_session(root, name="QuickMixDemo"):
    d = Path(root) / name
    audio = d / "interchange" / name / "audiofiles"
    audio.mkdir(parents=True, exist_ok=True)
    t = np.arange(SR * 2) / SR
    tone = (0.25 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    sf.write(audio / "vox.wav", tone, SR)
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="{name}" sample-rate="{SR}">
  <Sources>
    <Source name="vox.wav" type="audio" flags="" id="10" channel="0" origin=""/>
  </Sources>
  <VCAManager/>
  <Routes>
    <Route version="7003" id="100" name="Master" default-type="audio">
      <PresentationInfo order="0" flags="MasterOut,OrderSet"/>
      <Processor id="101" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="200" name="Lead Vocal" default-type="audio" audio-playlist="500">
      <PresentationInfo order="1" flags="AudioTrack,OrderSet"/>
      <Processor id="201" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="500" name="Lead Vocal" type="audio">
      <Region id="600" name="vox.1" muted="0" opaque="1" start="{_a(0)}" length="{_a(2.0)}@{_a(0)}" layering-index="0"
              scale-amplitude="1" envelope-active="0" fade-in-active="0" fade-out-active="0" type="audio" source-0="10">
        <Envelope default="yes"/><FadeIn default="yes"/><FadeOut default="yes"/>
      </Region>
    </Playlist>
  </Playlists>
  <TempoMap superclocks-per-second="{SC_UNIT}">
    <Tempos><Tempo npm="120" enpm="120" note-type="4" type="Constant" sclock="0" quarters="0:0" bbt="1|1|0"/></Tempos>
    <Meters><Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/></Meters>
  </TempoMap>
</Session>
"""
    sess = d / f"{name}.ardour"
    sess.write_text(xml, encoding="utf-8")
    return sess


class QuickMixScanTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.home = Path(self.td.name).resolve()
        self.sess = _make_studio_session(self.home / "proj")
        self.env = mock.patch.dict("os.environ", {"HYPNOMIX_APP_HOME": str(self.home / "app")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.td.cleanup()

    def test_quick_mix_groups_skip_repair(self):
        expected = ["mix", "devices", "effects", "stems"]
        self.assertEqual(SP.QUICK_MIX_GROUPS, expected)
        self.assertEqual(SC.QUICK_MIX_GROUPS, expected)
        for skipped in ("vocals", "timing", "clips", "recordings", "noise", "names", "files", "intent", "structure", "mpe"):
            self.assertNotIn(skipped, SP.QUICK_MIX_GROUPS)

    def test_dawreview_start_scan_quick_mix_mode(self):
        captured = {}

        def fake_run_job(kind, title, steps, out_dir):
            captured["kind"] = kind
            captured["title"] = title
            captured["steps"] = steps
            captured["out_dir"] = out_dir
            SV.JOB["id"] = "job-qm-1"

        fake_engine = mock.MagicMock()
        fake_engine.dirty = False
        job_id = SV.JOB["id"]                        # the fake run_job sets a text id: put the real one back afterwards
        self.addCleanup(SV.JOB.__setitem__, "id", job_id)
        with mock.patch.object(DR, "_engine", return_value=fake_engine), \
             mock.patch.object(DR, "open_session", return_value=(self.sess, False)), \
             mock.patch.object(SV, "run_job", side_effect=fake_run_job):
            code, res = DR.handle_post(SV, "/api/dawreview/scan", {"save": True, "scan_mode": "quick_mix"})

        self.assertEqual(code, 200)
        self.assertEqual(res["scan_mode"], "quick_mix")
        self.assertEqual(res["only"], ["mix", "devices", "effects", "stems"])
        step_names = [s[0] for s in captured["steps"]]
        self.assertIn("Bouncing the mix", step_names)
        scan_cmd = captured["steps"][-1][1]
        self.assertIn("--mix", scan_cmd)
        for g in ("mix", "devices", "effects", "stems"):
            self.assertIn(g, scan_cmd)
        for skipped in ("vocals", "timing", "clips", "recordings", "noise"):
            self.assertNotIn(skipped, scan_cmd)

    def test_dawreview_infers_quick_mix_from_only_groups(self):
        fake_engine = mock.MagicMock()
        fake_engine.dirty = False
        with mock.patch.object(DR, "_engine", return_value=fake_engine), \
             mock.patch.object(DR, "open_session", return_value=(self.sess, False)), \
             mock.patch.object(SV, "run_job", side_effect=lambda *a, **kw: None):
            code, res = DR.handle_post(SV, "/api/dawreview/scan", {"save": True, "only": ["mix", "devices"]})
        self.assertEqual(code, 200)
        self.assertEqual(res["scan_mode"], "quick_mix")
        self.assertEqual(res["only"], ["mix", "devices"])

    def test_server_scan_steps_passes_quick_mix_flag(self):
        out_dir = self.home / "scan-out"
        steps = SV.scan_steps(self.sess, out_dir, {"quick_mix": True}, reused=False)
        scan_step = [s for s in steps if isinstance(s[1], list) and s[1][0] == "scan"][0]
        self.assertIn("--quick-mix", scan_step[1])

    def test_cli_scan_quick_mix_runs_only_mix_groups(self):
        out_dir = self.home / "cli-quick-mix"
        env = dict(os.environ, HYPNOMIX_HOME=str(self.home), HYPNOMIX_APP_HOME=str(self.home / "app"),
                   HOME=str(self.home), HYPNOMIX_USER_HOME=str(self.home), HYPNOMIX_DISKCARE="off",
                   PYTHONPATH=str(ROOT))
        r = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "scan", str(self.sess), "--quick-mix", "--out", str(out_dir)],
            capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8",
        )
        self.assertEqual(r.returncode, 0, msg=r.stdout + r.stderr)
        for g in ("mix", "devices", "effects", "stems"):
            self.assertTrue((out_dir / f"{g}.json").exists(), msg=f"missing {g}.json")
        for skipped in ("vocals", "timing", "clips", "recordings", "noise", "names", "files", "intent", "structure", "mpe"):
            self.assertFalse((out_dir / f"{skipped}.json").exists(), msg=f"unexpected {skipped}.json")

    def test_review_js_has_quick_mix_mode(self):
        js = (ROOT / "hypnomix" / "app" / "daw" / "js" / "review.js").read_text(encoding="utf-8")
        self.assertIn("Quick Mix & Master", js)
        self.assertIn("mode === 'quick_mix'", js)
        self.assertIn("scan_mode: currentScanMode()", js)


if __name__ == "__main__":
    unittest.main()
