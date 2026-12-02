"""Regression tests for backend audit fixes:
  - Groove Drummer _engine_call prefers Engine.rpc(payload) over Engine.call(method, params)
  - Entrancer offline API & DSP handle empty buffers, non-finite inputs, and invalid BPM/drift atomically
  - DAW Review /api/dawreview/apply honors optional global strength override on scalable approved findings
  - Fix workflow wires single-source repaired audio into session <Sources> while ignoring multi-file align / unreferenced stems
"""
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np


class GrooveDrummerEngineRpcRegressionTests(unittest.TestCase):
    def test_engine_call_uses_rpc_method_matching_real_daw_engine(self):
        from hypnomix.app import daw_groove_drummer as DGD

        seen = []

        class RealShapedEngine:
            def call(self, method, params=None):
                raise AssertionError("Engine.call(method, params) must not be called with a raw JSON-RPC payload")

            def rpc(self, payload):
                seen.append(payload)
                return 200, json.dumps({"result": {"structuredContent": {"id": "route_77"}}}).encode("utf-8")

        ok, sc = DGD._engine_call(RealShapedEngine(), "tracks_add", {"type": "midi", "count": 1})
        self.assertTrue(ok)
        self.assertEqual(sc, {"id": "route_77"})
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["method"], "tools/call")
        self.assertEqual(seen[0]["params"]["name"], "tracks_add")


class EntrancerEdgeAndFiniteSafetyTests(unittest.TestCase):
    def test_entrancer_post_rejects_bad_bpm_drift_or_nonfinite_samples_atomically(self):
        from hypnomix.app import daw as DW

        saved = dict(DW._ENTRANCER_STATE)
        try:
            for bad_body in (
                {"trance": 0.77, "bpm": 0},
                {"trance": 0.77, "bpm": -120},
                {"trance": 0.77, "drift_bars": 0},
                {"trance": 0.77, "samples": [[float("nan"), 0.0]], "sr": 44100},
                {"trance": 0.77, "samples": [[float("inf"), 0.0]], "sr": 44100},
                {"trance": 0.77, "samples": [[0.1, 0.1]], "sr": 44100, "downbeat_s": float("nan")},
            ):
                with self.assertRaises(ValueError):
                    DW.entrancer_post(bad_body)
                self.assertEqual(DW._ENTRANCER_STATE, saved)

            code, reply = DW.entrancer_post({"samples": [], "sr": 48000, "iso_low": 0.0})
            self.assertEqual(code, 200)
            self.assertEqual(reply["samples"], [])
            self.assertEqual(reply["rms_in"], 0.0)
            self.assertEqual(reply["rms_out"], 0.0)
        finally:
            DW._ENTRANCER_STATE.clear()
            DW._ENTRANCER_STATE.update(saved)

    def test_entrancer_fx_render_handles_empty_zero_bpm_and_nonfinite_audio(self):
        from hypnomix.session import entrancer_fx

        empty_mono = entrancer_fx.render(np.zeros(0), 48000, 120.0, trance=1.0, reverb_mix=0.5, delay_mix=0.5)
        self.assertEqual(empty_mono.shape, (0,))

        empty_st = entrancer_fx.render(np.zeros((0, 2)), 48000, 120.0, trance=1.0, reverb_mix=0.5, delay_mix=0.5)
        self.assertEqual(empty_st.shape, (0, 2))

        dirty = np.zeros((2048, 2), dtype=np.float64)
        dirty[10, 0] = float("nan")
        dirty[20, 1] = float("inf")
        dirty[30, 0] = float("-inf")
        y = entrancer_fx.render(
            dirty, 24000, 0.0, downbeat_s=float("nan"),
            trance=1.0, filter_pos=-0.5, reverb_mix=0.35, delay_mix=0.35, washout=0.25,
        )
        self.assertEqual(y.shape, (2048, 2))
        self.assertTrue(bool(np.all(np.isfinite(y))))


class DawReviewApplyStrengthTests(unittest.TestCase):
    def test_apply_persists_global_strength_to_scalable_approved_findings(self):
        from hypnomix.app import dawreview as DR
        from hypnomix.app import server as SV

        with tempfile.TemporaryDirectory(prefix="hypnomix-work-") as td:
            root = Path(td).resolve()
            env = mock.patch.dict(os.environ, {"HYPNOMIX_OUT": str(root / "out"), "HYPNOMIX_HOME": str(root / "home")})
            env.start()
            try:
                sess = root / "Song" / "Song.ardour"
                sess.parent.mkdir(parents=True)
                sess.write_text('<Session version="7003" name="Song" sample-rate="48000"/>', encoding="utf-8")
                sd = SV.work() / "scan" / "Song (DAW)"
                sd.mkdir(parents=True)
                findings = [
                    {
                        "id": "clips-1", "tool": "clips", "kind": "spike", "severity": "low",
                        "track": "Keys", "where": "1.1.01 (0.00 s)", "applies": "set",
                        "edit": {"op": "dip", "t0": 0.0, "t1": 0.2, "db": 6.0},
                        "problem": "burst", "fix": "dip",
                    },
                    {
                        "id": "mixer-1", "tool": "mixer", "kind": "level", "severity": "low",
                        "track": "Bass", "where": "whole track", "applies": "set", "default": "approve",
                        "edit": {"op": "fader", "db": -3.0},
                        "problem": "loud", "fix": "lower",
                    },
                    {
                        "id": "deess-1", "tool": "deess", "kind": "sibilance", "severity": "low",
                        "track": "Vox", "where": "whole track", "applies": "audio",
                        "run": ["deess", "Vox.wav", "--out", "{out}"],
                        "problem": "harsh", "fix": "de-ess",
                    },
                ]
                (sd / "findings.json").write_text(
                    json.dumps({"set": str(sess), "notes": [], "findings": findings}), encoding="utf-8"
                )
                (sd / "decisions.json").write_text(
                    json.dumps({
                        "clips-1": {"decision": "approve", "amount": 100},
                        "deess-1": {"decision": "approve"},
                    }),
                    encoding="utf-8",
                )
                runs = []
                with mock.patch.object(SV, "run_job", side_effect=lambda kind, title, steps, d=None, allow=(): runs.append((kind, steps)) or "j1"):
                    code, _ = DR.handle_post(SV, "/api/dawreview/apply", {"dir": str(sd), "strength": 42})
                self.assertEqual(code, 200)
                self.assertEqual(len(runs), 1)
                dec = json.loads((sd / "decisions.json").read_text(encoding="utf-8"))
                self.assertEqual(dec["clips-1"]["amount"], 42)
                self.assertEqual(dec["mixer-1"]["decision"], "approve")
                self.assertEqual(dec["mixer-1"]["amount"], 42)
                self.assertNotIn("amount", dec["deess-1"])
            finally:
                env.stop()


class FixSessionSourceWiringRegressionTests(unittest.TestCase):
    def test_fix_wires_real_session_source_and_skips_align_or_unreferenced_stems(self):
        import soundfile as sf
        from hypnomix import project as PJ
        from hypnomix.project import ardour_edit as AE
        from hypnomix.workflow import fix as FX

        with tempfile.TemporaryDirectory(prefix="hypnomix-work-") as td:
            root = Path(td).resolve()
            sess_dir = root / "Demo"
            audio_dir = sess_dir / "interchange" / "Demo" / "audiofiles"
            audio_dir.mkdir(parents=True)
            sr = 48000
            n = 4800
            vox_wav = audio_dir / "Vox-1.wav"
            sf.write(str(vox_wav), np.zeros(n, dtype=np.float32), sr, subtype="PCM_16")

            renders_dir = root / "scan" / "raw" / "renders"
            renders_dir.mkdir(parents=True)
            ref_stem = renders_dir / "Lead.wav"
            dbl_stem = renders_dir / "Double.wav"
            sf.write(str(ref_stem), np.zeros(n, dtype=np.float32), sr, subtype="PCM_16")
            sf.write(str(dbl_stem), np.zeros(n, dtype=np.float32), sr, subtype="PCM_16")

            sess_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="Demo" sample-rate="{sr}" id-counter="100">
  <Sources>
    <Source name="Vox-1.wav" type="audio" flags="" id="10" channel="0" origin=""/>
  </Sources>
  <Regions>
    <Region name="Vox" muted="0" opaque="1" locked="0" position="0" length="{n}" start="0"
            sync-position="0"ancestral-start="0" ancestral-length="0" stretch="1" shift="1"
            positional-lock-style="AudioTime" layering-index="0" envelope-active="0" default-fade-in="0"
            default-fade-out="0" fade-in-active="1" fade-out-active="1" scale-amplitude="1"
            id="20" type="audio" first-edit="nothing" source-0="10" master-source-0="10" channels="1"/>
  </Regions>
  <Playlists>
    <Playlist id="30" name="Vox.1" type="audio" orig-track-id="40" pgroup-id="" shared-with-ids="" frozen="0">
      <Region name="Vox.1" muted="0" opaque="1" locked="0" position="0" length="{n}" start="0"
              sync-position="0" ancestral-start="0" ancestral-length="0" stretch="1" shift="1"
              positional-lock-style="AudioTime" layering-index="0" envelope-active="0" default-fade-in="0"
              default-fade-out="0" fade-in-active="1" fade-out-active="1" scale-amplitude="1"
              id="21" type="audio" first-edit="nothing" source-0="10" master-source-0="10" channels="1"/>
    </Playlist>
  </Playlists>
  <Routes>
    <Route id="40" name="Vox" default-type="audio" strict-io="1" active="1" denormal-protection="0"
           meter-point="MeterPostFader" disk-io-point="DiskIOPreFader" mode="Normal">
      <PresentationInfo order="1" flags="AudioTrack,OrderSet" color="123456"/>
      <Controllable name="solo" id="41" flags="Toggle" value="0"/>
      <Controllable name="mute" id="42" flags="Toggle" value="0"/>
      <Processor id="43" name="Amp" active="1" user-latency="0" use-user-latency="0" type="amp">
        <Controllable name="gaincontrol" id="44" flags="GainLike" value="1"/>
      </Processor>
      <Diskstream flags="Recordable" playlist="Vox.1" name="Vox" id="45" speed="1" capture-alignment="Automatic" record-safe="0" channels="1"/>
    </Route>
  </Routes>
  <TempoMap>
    <Tempos><Tempo start="1|1|0" beats-per-minute="120" note-type="4" clamped="0" end-beats-per-minute="120" active="1"/></Tempos>
    <Meters><Meter start="1|1|0" divisions-per-bar="4" note-type="4"/></Meters>
  </TempoMap>
</Session>
"""
            # Fix minor XML spacing on sync-position attribute above
            sess_xml = sess_xml.replace('sync-position="0"ancestral-start="0"', 'sync-position="0" ancestral-start="0"')
            sess_path = sess_dir / "Demo.ardour"
            sess_path.write_text(sess_xml, encoding="utf-8")

            sd = root / "scan"
            findings = [
                {
                    "id": "smooth-1", "n": 1, "tool": "smooth", "kind": "harsh", "severity": "medium",
                    "track": "Vox", "where": "whole track", "applies": "audio",
                    "run": ["smooth", str(vox_wav), "--out", "{out}"],
                    "problem": "harsh", "fix": "smooth",
                },
                {
                    "id": "align-1", "n": 2, "tool": "align", "kind": "timing", "severity": "medium",
                    "track": "Double", "where": "whole track", "applies": "audio",
                    "run": ["align", str(ref_stem), str(dbl_stem), "--apply", "--out", "{out}"],
                    "problem": "loose", "fix": "align",
                },
            ]
            (sd / "findings.json").write_text(
                json.dumps({"set": str(sess_path), "notes": [], "findings": findings}), encoding="utf-8"
            )
            (sd / "scan.json").write_text(
                json.dumps({"set": str(sess_path), "mode": "set", "set_mtime": sess_path.stat().st_mtime}),
                encoding="utf-8",
            )

            def fake_hx(*args):
                out_idx = list(args).index("--out")
                out_dir = Path(args[out_idx + 1])
                out_dir.mkdir(parents=True, exist_ok=True)
                if args[0] == "smooth":
                    sf.write(str(out_dir / "Vox-1 (smooth).wav"), np.zeros(n, dtype=np.float32), sr, subtype="PCM_16")
                elif args[0] == "align":
                    sf.write(str(out_dir / "Double (aligned).wav"), np.zeros(n, dtype=np.float32), sr, subtype="PCM_16")
                return 0, "ok\n"

            out_snap = sess_dir / "Demo (Fixed).ardour"
            with mock.patch.object(FX, "hx", side_effect=fake_hx), mock.patch(
                "sys.argv", ["hypnomix-fix", str(sd), "--approve", "smooth-1,align-1", "--no-verify", "--out", out_snap.name]
            ):
                rc = FX.main()
            self.assertEqual(rc in (0, None), True)
            self.assertTrue(out_snap.is_file())
            loaded_snap = PJ.load(out_snap)
            self.assertEqual(AE._problems(loaded_snap, loaded_snap.native), [])
            self.assertEqual(AE._source_errors(loaded_snap), [])

            snap_root = ET.parse(out_snap).getroot()
            src_names = [s.get("name") for s in snap_root.findall("./Sources/Source")]
            self.assertEqual(src_names, ["Vox-1 (smooth).wav"])
            # Only original Vox-1.wav + wired Vox-1 (smooth).wav exist in interchange audiofiles (no orphan aligned stem)
            self.assertEqual(sorted(p.name for p in audio_dir.iterdir()), ["Vox-1 (smooth).wav", "Vox-1.wav"])


if __name__ == "__main__":
    unittest.main()
