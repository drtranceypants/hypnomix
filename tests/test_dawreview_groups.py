"""DAW Review grouping, batch decisions, vocal-ride writes, and amount scaling in HypnoMix Studio (.ardour)."""
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix import project as PJ
from hypnomix.app import dawreview as DR
from hypnomix.app import server as SV
from hypnomix.project import ardour_edit as E
from hypnomix.workflow import fix_ardour as FA

ROOT = Path(__file__).resolve().parents[1]
SR = 48000
SC = 282240000


def a(sec):
    return f"a{int(round(sec * SC))}"


def make_studio_session(root, name="Demo"):
    """Synthetic 4-track .ardour session with real audio files for check() and diff()."""
    d = Path(root) / name
    audio = d / "interchange" / name / "audiofiles"
    audio.mkdir(parents=True, exist_ok=True)
    t = np.arange(SR * 6) / SR
    tone = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    for fn in ("harm.wav", "keys_a.wav", "keys_b.wav", "bass.wav", "drums.wav"):
        sf.write(audio / fn, tone, SR)

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="{name}" sample-rate="{SR}">
  <Sources>
    <Source name="harm.wav" type="audio" flags="" id="10" channel="0" origin=""/>
    <Source name="keys_a.wav" type="audio" flags="" id="11" channel="0" origin=""/>
    <Source name="keys_b.wav" type="audio" flags="" id="12" channel="0" origin=""/>
    <Source name="bass.wav" type="audio" flags="" id="13" channel="0" origin=""/>
    <Source name="drums.wav" type="audio" flags="" id="14" channel="0" origin=""/>
  </Sources>
  <VCAManager/>
  <Routes>
    <Route version="7003" id="100" name="Master" default-type="audio">
      <PresentationInfo order="0" flags="MasterOut,OrderSet"/>
      <Processor id="101" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="200" name="Harm" default-type="audio" audio-playlist="500">
      <PresentationInfo order="1" flags="AudioTrack,OrderSet"/>
      <Processor id="201" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="300" name="Keys" default-type="audio" audio-playlist="501">
      <PresentationInfo order="2" flags="AudioTrack,OrderSet"/>
      <Processor id="301" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="400" name="Bass" default-type="audio" audio-playlist="502">
      <PresentationInfo order="3" flags="AudioTrack,OrderSet"/>
      <Processor id="401" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="450" name="Drums" default-type="audio" audio-playlist="503">
      <PresentationInfo order="4" flags="AudioTrack,OrderSet"/>
      <Processor id="451" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="500" name="Harm" type="audio">
      <Region id="600" name="harm.1" muted="0" opaque="1" start="{a(0)}" length="{a(5.0)}@{a(0)}" layering-index="0"
              scale-amplitude="1" envelope-active="0" fade-in-active="0" fade-out-active="0" type="audio" source-0="10">
        <Envelope default="yes"/><FadeIn default="yes"/><FadeOut default="yes"/>
      </Region>
    </Playlist>
    <Playlist id="501" name="Keys" type="audio">
      <Region id="601" name="keys.1" muted="0" opaque="1" start="{a(0)}" length="{a(2.0)}@{a(0)}" layering-index="0"
              scale-amplitude="1" envelope-active="0" fade-in-active="0" fade-out-active="0" type="audio" source-0="11">
        <Envelope default="yes"/><FadeIn default="yes"/><FadeOut default="yes"/>
      </Region>
      <Region id="602" name="keys.2" muted="0" opaque="1" start="{a(2.0)}" length="{a(2.0)}@{a(0)}" layering-index="0"
              scale-amplitude="1" envelope-active="0" fade-in-active="0" fade-out-active="0" type="audio" source-0="12">
        <Envelope default="yes"/><FadeIn default="yes"/><FadeOut default="yes"/>
      </Region>
    </Playlist>
    <Playlist id="502" name="Bass" type="audio">
      <Region id="603" name="bass.1" muted="0" opaque="1" start="{a(0)}" length="{a(5.0)}@{a(0)}" layering-index="0"
              scale-amplitude="1" envelope-active="0" fade-in-active="0" fade-out-active="0" type="audio" source-0="13">
        <Envelope default="yes"/><FadeIn default="yes"/><FadeOut default="yes"/>
      </Region>
    </Playlist>
    <Playlist id="503" name="Drums" type="audio">
      <Region id="604" name="drums.1" muted="0" opaque="1" start="{a(0)}" length="{a(5.0)}@{a(0)}" layering-index="0"
              scale-amplitude="1" envelope-active="0" fade-in-active="0" fade-out-active="0" type="audio" source-0="14">
        <Envelope default="yes"/><FadeIn default="yes"/><FadeOut default="yes"/>
      </Region>
    </Playlist>
  </Playlists>
  <TempoMap superclocks-per-second="{SC}">
    <Tempos><Tempo npm="120" enpm="120" note-type="4" type="Constant" sclock="0" quarters="0:0" bbt="1|1|0"/></Tempos>
    <Meters><Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/></Meters>
  </TempoMap>
</Session>
"""
    sess = d / f"{name}.ardour"
    sess.write_text(xml, encoding="utf-8")
    return sess


def hx(*args, home):
    env = dict(os.environ, HYPNOMIX_HOME=str(home), HYPNOMIX_APP_HOME=str(Path(home) / "app"), HOME=str(home),
               HYPNOMIX_USER_HOME=str(home), HYPNOMIX_DISKCARE="off")
    r = subprocess.run([sys.executable, "-m", "hypnomix.cli", *map(str, args)], capture_output=True, text=True, env=env,
                       cwd=str(ROOT), encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


class GroupMetadataAndBatch(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.home = Path(self.td.name).resolve()
        self.sess = make_studio_session(self.home / "proj")
        self.env = mock.patch.dict("os.environ", {"HYPNOMIX_APP_HOME": str(self.home / "app")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.td.cleanup()

    def _scan_with(self, findings):
        d = SV.work() / "scan" / "Demo (DAW)"
        d.mkdir(parents=True, exist_ok=True)
        for i, f in enumerate(findings, 1):
            f.setdefault("n", i)
        (d / "findings.json").write_text(json.dumps({"set": str(self.sess), "notes": [], "findings": findings}),
                                         encoding="utf-8")
        (d / "scan.json").write_text(json.dumps({"set": str(self.sess), "mode": "set",
                                                 "set_mtime": self.sess.stat().st_mtime}), encoding="utf-8")
        return d

    def test_findings_metadata_grouping_and_scalability(self):
        fs = [
            dict(id="vl-1", tool="vocallevel", kind="upper-over-melody", severity="medium", track="Harm",
                 t0=1.0, t1=2.0, change_db=-4.0, applies="manual", where="1.3.00", problem="p", fix="f"),
            dict(id="vl-jump", tool="vocallevel", kind="vocal-line-jump", severity="medium", track="Vocals",
                 t0=1.0, t1=2.0, change_db=-2.0, applies="manual", where="1.3.00", problem="p", fix="f"),
            dict(id="dev-1", tool="devices", kind="compressor", severity="low", track="Bass",
                 applies="set", edit=dict(op="ace-comp", track="Bass"), where="whole track", problem="p", fix="f"),
            dict(id="sc-1", tool="sidechain", kind="kick-bass", severity="medium", track="Bass",
                 applies="set", edit=dict(op="ace-sidechain", track="Bass"), where="whole track", problem="p", fix="f"),
            dict(id="msk-1", tool="masking", kind="frequency-fight", severity="low", track="Keys",
                 applies="set", edit=dict(op="masking", track="Keys"), where="whole track", problem="p", fix="f"),
            dict(id="mpe-1", tool="mpe", kind="glide", severity="low", track="Keys",
                 applies="set", edit=dict(op="mpe-discrete", source="99"), where="whole track", problem="p", fix="f"),
            dict(id="mpe-2", tool="mpe", kind="clip-start", severity="low", track="Keys",
                 applies="set", edit=dict(op="mpe-discrete", source="99"), where="0.0", problem="p", fix="f"),
            dict(id="tune-1", tool="tune", kind="pitch", severity="medium", track="Harm",
                 applies="audio", where="whole take", problem="p", fix="f"),
            dict(id="clips-1", tool="clips", kind="spike", severity="low", track="Drums",
                 applies="set", edit=dict(op="dip", t0=1.0, t1=1.2, db=4.0), where="1.3.00", problem="p", fix="f"),
            dict(id="misc-1", tool="custom_check", kind="phase_drift", severity="info", track="Bass",
                 applies="info", where="whole track", problem="p", fix="f"),
        ]
        d = self._scan_with(fs)
        payload = DR.findings(SV, d)
        by_id = {f["id"]: f for f in payload["findings"]}

        self.assertEqual(by_id["vl-1"]["handling"], "written")
        self.assertEqual(by_id["vl-1"]["group_title"], "Harmony Over Lead Vocal")
        self.assertTrue(by_id["vl-1"]["scalable"])
        self.assertEqual(by_id["vl-1"]["default_amount"], 100)

        self.assertEqual(by_id["vl-jump"]["handling"], "manual")
        self.assertEqual(by_id["vl-jump"]["group_title"], "Vocal Line Level Jumps")
        self.assertFalse(by_id["vl-jump"]["scalable"])

        self.assertEqual(by_id["dev-1"]["handling"], "written")
        self.assertEqual(by_id["dev-1"]["group_title"], "Compressor Settings")
        self.assertTrue(by_id["dev-1"]["scalable"])

        self.assertEqual(by_id["sc-1"]["handling"], "written")
        self.assertEqual(by_id["sc-1"]["group_title"], "Sidechain Ducking")
        self.assertTrue(by_id["sc-1"]["scalable"])

        self.assertEqual(by_id["msk-1"]["handling"], "written")
        self.assertEqual(by_id["msk-1"]["group_title"], "Frequency Masking Cuts")
        self.assertTrue(by_id["msk-1"]["scalable"])

        self.assertEqual(by_id["mpe-1"]["handling"], "written")
        self.assertEqual(by_id["mpe-1"]["group_title"], "MPE Expression")
        self.assertEqual(by_id["mpe-1"]["group_key"], by_id["mpe-2"]["group_key"])
        self.assertFalse(by_id["mpe-1"]["scalable"])

        self.assertEqual(by_id["tune-1"]["handling"], "written")
        self.assertTrue(by_id["tune-1"]["scalable"])

        self.assertEqual(by_id["clips-1"]["handling"], "written")
        self.assertTrue(by_id["clips-1"]["scalable"])

        self.assertEqual(by_id["misc-1"]["group_key"], "custom_check:phase_drift")
        self.assertEqual(by_id["misc-1"]["group_title"], "Custom_Check · Phase Drift")
        self.assertFalse(by_id["misc-1"]["scalable"])

    def test_decide_and_decide_batch_routes(self):
        fs = [
            dict(id="vl-1", tool="vocallevel", kind="upper-over-melody", severity="medium", track="Harm",
                 t0=1.0, t1=2.0, change_db=-4.0, applies="manual", where="1.3.00", problem="p", fix="f"),
            dict(id="clips-1", tool="clips", kind="spike", severity="low", track="Drums",
                 applies="set", edit=dict(op="dip", t0=1.0, t1=1.2, db=4.0), where="1.3.00", problem="p", fix="f"),
            dict(id="clips-2", tool="clips", kind="spike", severity="low", track="Bass",
                 applies="set", edit=dict(op="dip", t0=2.0, t1=2.2, db=5.0), where="2.1.00", problem="p", fix="f"),
            dict(id="tune-1", tool="tune", kind="pitch", severity="medium", track="Harm",
                 applies="audio", where="whole take", problem="p", fix="f"),
            dict(id="info-1", tool="measure", kind="loudness", severity="info", track="mix",
                 applies="info", where="whole song", problem="p", fix="f"),
        ]
        d = self._scan_with(fs)

        # Single decide approves upper-over-melody on a real audio track
        code, res = DR.handle_post(SV, "/api/dawreview/decide", {
            "dir": str(d), "id": "vl-1", "decision": "approve", "amount": 65, "by": "Pat",
        })
        self.assertEqual(code, 200)
        self.assertEqual(res["decision"], "approve")
        self.assertEqual(res["amount"], 65)

        # Batch approve at Low (35%), Medium (65%), High (100%) and safe skipping of info items (tuning is now approvable!)
        for amt in (35, 65, 100):
            code, batch = DR.handle_post(SV, "/api/dawreview/decide_batch", {
                "dir": str(d),
                "ids": ["clips-1", "clips-2", "tune-1", "info-1"],
                "decision": "approve",
                "amount": amt,
                "by": "Pat",
            })
            self.assertEqual(code, 200)
            self.assertEqual(batch["updated"], ["clips-1", "clips-2", "tune-1"])
            self.assertEqual(batch["skipped_ids"], ["info-1"])
            self.assertEqual(batch["entries"]["clips-1"]["amount"], amt)
            self.assertEqual(batch["entries"]["clips-1"]["via"], "DAW group")

        # Per-item batch form
        code, batch2 = DR.handle_post(SV, "/api/dawreview/decide_batch", {
            "dir": str(d),
            "items": [
                {"id": "clips-1", "decision": "skip"},
                {"id": "clips-2", "decision": "approve", "amount": 35, "note": "gentle"},
            ],
            "by": "Pat",
        })
        self.assertEqual(code, 200)
        self.assertEqual(batch2["updated"], ["clips-1", "clips-2"])
        dec = json.loads((d / "decisions.json").read_text(encoding="utf-8"))
        self.assertEqual(dec["clips-1"]["decision"], "skip")
        self.assertEqual(dec["clips-2"]["amount"], 35)
        self.assertEqual(dec["clips-2"]["note"], "gentle")

        # Clear batch
        code, cleared = DR.handle_post(SV, "/api/dawreview/decide_batch", {
            "dir": str(d), "ids": ["clips-1", "clips-2"], "decision": "clear",
        })
        self.assertEqual(code, 200)
        self.assertEqual(cleared["updated"], ["clips-1", "clips-2"])
        self.assertEqual(cleared["entries"], {})
        dec = json.loads((d / "decisions.json").read_text(encoding="utf-8"))
        self.assertNotIn("clips-1", dec)
        self.assertNotIn("clips-2", dec)

        # Validation checks
        for bad in (
            {"dir": str(d), "ids": [], "decision": "approve"},
            {"dir": str(d), "ids": ["missing-id"], "decision": "approve"},
            {"dir": str(d), "ids": ["clips-1"], "decision": "bogus"},
            {"dir": str(d), "ids": ["clips-1"], "decision": "approve", "amount": 101},
        ):
            with self.assertRaises(ValueError):
                DR.handle_post(SV, "/api/dawreview/decide_batch", bad)


class EndToEndArdourScaling(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = Path(self._td.name)
        self.home = self.td / "home"
        self.home.mkdir()
        self.sess = make_studio_session(self.td / "proj")

    def tearDown(self):
        self._td.cleanup()

    def _findings(self):
        return [
            {
                "id": "vocallevel-1",
                "tool": "vocallevel",
                "kind": "upper-over-melody",
                "severity": "medium",
                "track": "Harm",
                "t0": 1.0,
                "t1": 2.5,
                "change_db": -4.0,
                "applies": "manual",
                "where": "1.3.00",
                "problem": "Harm is 2.5 dB over the lead",
                "fix": "lower Harm by 4.0 dB on this line",
            },
            {
                "id": "clips-dip",
                "tool": "clips",
                "kind": "spike",
                "severity": "low",
                "track": "Drums",
                "applies": "set",
                "where": "1.3.00",
                "problem": "burst",
                "fix": "dip",
                "edit": {"op": "dip", "t0": 1.0, "t1": 1.5, "db": 6.0, "ramp": 0.02},
            },
            {
                "id": "clips-fade",
                "tool": "clips",
                "kind": "click",
                "severity": "low",
                "track": "Bass",
                "applies": "set",
                "where": "1.1.00",
                "problem": "click",
                "fix": "fade",
                "edit": {"op": "fade", "which": "in", "seconds": 0.04,
                         "item": {"track": "Bass", "start": 0.0, "guid": "603"}},
            },
            {
                "id": "clips-cut",
                "tool": "clips",
                "kind": "cut",
                "severity": "medium",
                "track": "Keys",
                "applies": "set",
                "where": "2.1.00",
                "problem": "cut jump",
                "fix": "ease",
                "edit": {"op": "cut", "t": 2.0, "size": 8.0, "amount": 0.5, "fade": 0.01, "ease": 0.3,
                         "prev": {"track": "Keys", "start": 0.0, "guid": "601"},
                         "item": {"track": "Keys", "start": 2.0, "guid": "602"}},
            },
            {
                "id": "mixer-1",
                "tool": "mixer",
                "kind": "balance",
                "severity": "medium",
                "track": "Keys",
                "applies": "set",
                "where": "whole track",
                "problem": "too loud",
                "fix": "lower fader",
                "edit": {"op": "mixer", "fader_db": -6.0},
            },
        ]

    def _run_fix_at(self, amt, out_name):
        sd = self.td / f"scan_{amt}"
        sd.mkdir()
        fs = self._findings()
        for i, f in enumerate(fs, 1):
            f["n"] = i
        (sd / "findings.json").write_text(json.dumps({"set": str(self.sess), "notes": [], "findings": fs}),
                                         encoding="utf-8")
        (sd / "scan.json").write_text(json.dumps({"set": str(self.sess), "mode": "set",
                                                 "set_mtime": self.sess.stat().st_mtime}), encoding="utf-8")
        dec = {f["id"]: {"decision": "approve", "amount": amt} for f in fs}
        (sd / "decisions.json").write_text(json.dumps(dec), encoding="utf-8")

        out_path = self.sess.with_name(out_name)
        code, txt = hx("fix", sd, "--approved", "--no-verify", "--out", out_path.name, home=self.home)
        self.assertEqual(code, 0, txt)
        self.assertTrue(out_path.exists(), txt)
        self.assertEqual(E.check(self.sess, out_path, backups=True), [])   # the fix adds "(Before Fix)" A/B playlists
        return PJ.load(out_path)

    def test_fix_writes_vocal_ride_and_scales_low_vs_high_amounts(self):
        p35 = self._run_fix_at(35, "Demo (35).ardour")
        p100 = self._run_fix_at(100, "Demo (100).ardour")

        # 1. Vocal ride on Harm: -4.0 dB * 0.35 = -1.4 dB vs -4.0 dB
        harm35 = min(v for _, v in p35.track("Harm").clips[0].envelope)
        harm100 = min(v for _, v in p100.track("Harm").clips[0].envelope)
        self.assertAlmostEqual(20 * math.log10(harm35), -4.0 * 0.35, places=2)
        self.assertAlmostEqual(20 * math.log10(harm100), -4.0, places=2)

        # 2. Dip on Drums: capped at SPIKE_MAX_DIP (4.0 dB) -> -4.0 dB * 0.35 = -1.4 dB vs -4.0 dB
        dip35 = min(v for _, v in p35.track("Drums").clips[0].envelope)
        dip100 = min(v for _, v in p100.track("Drums").clips[0].envelope)
        self.assertAlmostEqual(20 * math.log10(dip35), -4.0 * 0.35, places=2)
        self.assertAlmostEqual(20 * math.log10(dip100), -4.0, places=2)

        # 3. Fade on Bass: 0.04 s * 0.35 = 0.014 s vs 0.04 s
        self.assertAlmostEqual(p35.track("Bass").clips[0].fade_in, 0.04 * 0.35, places=4)
        self.assertAlmostEqual(p100.track("Bass").clips[0].fade_in, 0.04, places=4)

        # 4. Cut on Keys: start ease = -8.0 * 0.5 * share; fade = 0.01 * share
        keys35 = p35.track("Keys").clips[1]
        keys100 = p100.track("Keys").clips[1]
        self.assertAlmostEqual(20 * math.log10(min(v for _, v in keys35.envelope)), -4.0 * 0.35, places=2)
        self.assertAlmostEqual(20 * math.log10(min(v for _, v in keys100.envelope)), -4.0, places=2)
        self.assertAlmostEqual(keys35.fade_in, 0.01 * 0.35, places=4)
        self.assertAlmostEqual(keys100.fade_in, 0.01, places=4)

        # 5. Mixer fader on Keys: -6.0 dB * 0.35 = -2.1 dB vs -6.0 dB
        self.assertAlmostEqual(20 * math.log10(p35.track("Keys").volume), -6.0 * 0.35, places=2)
        self.assertAlmostEqual(20 * math.log10(p100.track("Keys").volume), -6.0, places=2)


if __name__ == "__main__":
    unittest.main()
