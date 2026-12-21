"""The DAW view's Review on the engine's session (hypnomix/app/dawreview.py): where findings are, which engine track
they are on, what Apply does with each, decisions, the scan's save + bounce + scan steps, and Apply's new snapshot."""
import json, tempfile, types, unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import dawreview as DR
from hypnomix.app import server as SV


class Where(unittest.TestCase):
    def test_seconds(self):
        s = DR.seconds_of
        self.assertEqual(s({"edit": {"op": "dip", "t0": 162.66, "t1": 163.0}}, 120, 4), 162.66)
        self.assertEqual(s({"where": "82.2.03 (162.79 s)"}, 120, 4), 162.79)
        self.assertEqual(s({"where": "3.2.11"}, 120, 4), 4.5)                 # bar 3 beat 2 at 120 bpm: 9 beats
        self.assertEqual(s({"where": "bars 9-16, 45-52"}, 120, 4), 16.0)
        self.assertEqual(s({"where": "5:42"}, 120, 4), 342.0)                 # a clock time (sections), not bar 5
        self.assertAlmostEqual(s({"where": "1:02:03.5"}, 120, 4), 3723.5)
        self.assertAlmostEqual(s({"where": "whole take", "flagged_notes": [{"time": "0:22.37"}]}, 120, 4), 22.37)
        self.assertIsNone(s({"where": ""}, 120, 4))
        self.assertIsNone(s({"where": "whole take"}, 120, 4))

    def test_engine_track(self):
        names = ["Bass", "Drums", "Other", "Vocals"]
        self.assertEqual(DR.engine_track("Vocals%L.wav", names), "Vocals")
        self.assertEqual(DR.engine_track("other", names), "Other")
        self.assertIsNone(DR.engine_track("mix", names))

    def test_handling(self):
        self.assertEqual(DR.handling({"applies": "set", "edit": {"op": "dip"}})[0], "written")
        self.assertEqual(DR.handling({"applies": "set", "edit": {"op": "timing"}})[0], "written")
        self.assertEqual(DR.handling({"applies": "set", "track_order": ["0"]})[0], "manual")
        self.assertEqual(DR.handling({"applies": "audio", "tool": "tune"})[0], "written")
        self.assertEqual(DR.handling({"applies": "audio", "tool": "deess", "run": ["deess"]})[0], "file")
        self.assertEqual(DR.handling({"applies": "answer"})[0], "question")
        self.assertEqual(DR.handling({"applies": "manual"})[0], "manual")

    def test_out_is_new_and_numbered(self):
        with tempfile.TemporaryDirectory() as td:
            s = Path(td) / "Song.ardour"
            s.write_text("<Session/>", encoding="utf-8")
            self.assertEqual(DR.out_for(s).name, "Song (HypnoMix).ardour")
            # older snapshots named "(hypnomix)" / "(hypnomix N)" are stripped case-insensitively, never doubled
            self.assertEqual(DR.out_for(Path(td) / "Song (hypnomix).ardour").name, "Song (HypnoMix).ardour")
            self.assertEqual(DR.out_for(Path(td) / "Song (hypnomix 3).ardour").name, "Song (HypnoMix).ardour")
            (Path(td) / "Song (HypnoMix).ardour").write_text("x", encoding="utf-8")
            self.assertEqual(DR.out_for(s).name, "Song (HypnoMix 2).ardour")
            self.assertEqual(DR.out_for(Path(td) / "Song (HypnoMix).ardour").name, "Song (HypnoMix 2).ardour")
            self.assertEqual(DR.out_for(Path(td) / "Song (hypnomix).ardour").name, "Song (HypnoMix 2).ardour")

    def test_applied_ids_from_the_fix_log(self):
        log = ("## fix run 2026-11-26 04:08\n\napproved: clips-1, rec-6, tune-GinaVox, order-1, tune-Gvox\n\n- clips-1: Other 1-2 s: gain dip\n"
               "### tune GinaVox, take a.wav: written a (tuned).wav\n\n```\ntune ok\n```\n- tune-GinaVox: GinaVox: tuned a.wav\n"
               "### rec-6 GinaVox 0020.wav: written to /tmp/fixed\n\n```\ndeess: ok\n```\n"
               "- snapshot Song (HypnoMix).ardour: wired 1 repaired audio source(s)\n"
               "### skipped (not applied)\n\n- order-1 (all tracks) : by hand\n"
               "### FAILED (not done)\n\n- tune-Gvox: no sung notes found\n")
        self.assertEqual(DR.applied_ids(log), ["clips-1", "rec-6", "tune-GinaVox"])

    def test_tune_align_separated_from_apply_all(self):
        self.assertTrue(DR.is_tune_align_finding({"tool": "tune", "applies": "audio"}))
        self.assertTrue(DR.is_tune_align_finding({"tool": "vocalign", "kind": "vocal-timing"}))
        self.assertTrue(DR.is_tune_align_finding({"tool": "timing", "kind": "beat"}))
        self.assertTrue(DR.is_tune_align_finding({"tool": "clips", "edit": {"op": "timing"}}))
        self.assertFalse(DR.is_tune_align_finding({"tool": "deess", "applies": "audio"}))
        self.assertFalse(DR.is_tune_align_finding({"tool": "breaths", "applies": "audio"}))
        self.assertFalse(DR.is_tune_align_finding({"tool": "masking", "applies": "set"}))
        self.assertFalse(DR.is_tune_align_finding({"tool": "clips", "edit": {"op": "dip"}}))
        self.assertFalse(DR.is_tune_align_finding({"tool": "vocallevel", "applies": "set"}))


class FakeEngine:
    def __init__(self, session):
        self.session, self.calls, self.polls = str(session), [], 0
        self.reported_dirty = True                 # what session_list_snapshots says
        self._edits = 0                            # as daw.Engine counts the changes that went through
        self.edit_while_bouncing = False

    def connected(self):
        return True

    def call(self, method, params=None, timeout=8.0):
        name, args = params["name"], params.get("arguments", {})
        self.calls.append(name)
        if name == "session_list_snapshots":
            out = dict(dirty=self.reported_dirty, snapshots=[dict(name="Song", file=self.session, current=True)])
        elif name == "session_save":
            out = {}
        elif name == "session_export_mix":
            Path(args["path"]).write_bytes(b"RIFF")
            out = dict(jobId="export-1", state="running", progress=0.2)
        elif name == "export_status":
            self.polls += 1
            if self.edit_while_bouncing:
                self._edits += 1
            out = dict(jobId="export-1", state="done", progress=1, elapsedSeconds=3, analysis={"truePeakDb": -1.0})
        else:
            raise AssertionError(name)
        return {"structuredContent": out}


class Routes(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.home = Path(self.td.name).resolve()
        self.sess = self.home / "Song" / "Song.ardour"
        self.sess.parent.mkdir()
        self.sess.write_text('<Session version="7003"/>', encoding="utf-8")
        self.env = mock.patch.dict("os.environ", {"HYPNOMIX_APP_HOME": str(self.home / "app")})
        self.env.start()
        self.eng = FakeEngine(self.sess)
        self.p = mock.patch.object(DR, "_engine", lambda: self.eng)
        self.p.start()
        self.runs = []
        self.rj = mock.patch.object(SV, "run_job", lambda kind, title, steps, d="", watch=(): self.runs.append((kind, steps, d)))
        self.rj.start()

    def tearDown(self):
        self.rj.stop(); self.p.stop(); self.env.stop(); self.td.cleanup()

    def test_scan_saves_bounces_then_scans_with_the_mix(self):
        st = DR.handle_get(SV, "/api/dawreview/state", {})[1]
        self.assertTrue(st["connected"] and st["dirty"] and not st["scanned"])
        self.assertEqual(st["out"], "Song (HypnoMix).ardour")
        code, body = DR.handle_post(SV, "/api/dawreview/scan", {})            # unsaved changes: nothing is saved for them
        self.assertEqual((code, body), (409, {"error": "unsaved", "dirty": True}))
        self.assertEqual((self.runs, self.eng.calls.count("session_save")), ([], 0))
        code, body = DR.handle_post(SV, "/api/dawreview/scan", {"save": "yes"})   # only a real true is the person's click
        self.assertEqual(code, 409)
        r = DR.handle_post(SV, "/api/dawreview/scan", {"save": True})[1]
        kind, steps, d = self.runs[-1]
        self.assertEqual(kind, "scan")
        SV.JOB["log"] = log = []                  # the steps write into the job's own log (main's job runner calls them bare)
        with mock.patch.object(DR.time, "sleep", lambda s: None):
            steps[0][1]()                         # save
            steps[1][1]()                         # bounce, polled until done
        self.assertTrue(any("saved Song.ardour" in x for x in log))
        # the plug-in check after the bounce only reads (plugin_blocklist, plugin_scan_status, tracks_list)
        asked = [c for c in self.eng.calls if c not in ("plugin_blocklist", "plugin_scan_status", "tracks_list")]
        self.assertEqual(asked[-3:], ["session_save", "session_export_mix", "export_status"])
        self.assertEqual(self.eng.polls, 1)
        mix = Path(r["dir"]) / DR.MIX_NAME
        self.assertTrue(mix.exists())
        self.assertEqual(steps[2][1], ["scan", str(self.sess), "--out", r["dir"], "--mix", str(mix)])
        self.assertEqual(json.loads((Path(r["dir"]) / "daw-session.json").read_text(encoding="utf-8"))["session"], str(self.sess))

    def test_a_scan_of_a_saved_session_saves_nothing(self):
        self.eng.reported_dirty = False
        r = DR.handle_post(SV, "/api/dawreview/scan", {})[1]                 # nothing unsaved: no save, no question
        steps = self.runs[-1][1]
        self.assertEqual([x[0] for x in steps], ["Bouncing the mix", "Scanning (changes nothing)"])
        SV.JOB["log"] = []
        with mock.patch.object(DR.time, "sleep", lambda s: None):
            steps[0][1]()
        self.assertNotIn("session_save", self.eng.calls)
        self.assertTrue((Path(r["dir"]) / DR.MIX_NAME).exists())

    def test_a_scan_stops_when_the_session_changes_while_it_bounces(self):
        self.eng.edit_while_bouncing = True
        DR.handle_post(SV, "/api/dawreview/scan", {"save": True})
        steps = self.runs[-1][1]
        SV.JOB["log"] = []
        with mock.patch.object(DR.time, "sleep", lambda s: None):
            steps[0][1]()
            with self.assertRaises(RuntimeError) as cm:
                steps[1][1]()
        self.assertIn("changed while the mix was bounced", str(cm.exception))
        self.assertFalse(any((SV.work() / "scan").glob("*/daw-session.json")))   # nothing says this bounce belongs to the scan

    def _scan(self):
        d = SV.work() / "scan" / "Song (DAW)"
        d.mkdir(parents=True)
        fs = [dict(id="clips-1", tool="clips", kind="spike", severity="low", track="Other", where="2.1.01 (2.00 s)",
                   applies="set", edit=dict(op="dip", t0=2.0, t1=2.3, db=6.0), problem="a burst", fix="a dip"),
              dict(id="tune-Vocals", tool="tune", severity="medium", track="Vocals", where="whole take", applies="audio",
                   problem="off", fix="tune")]
        (d / "findings.json").write_text(json.dumps(dict(set=str(self.sess), notes=[], findings=fs)), encoding="utf-8")
        return d

    def test_decide_apply_and_refusals(self):
        d = self._scan()
        post = lambda path, body: DR.handle_post(SV, path, dict(body, dir=str(d)))[1]
        post("/api/dawreview/decide", dict(id="clips-1", decision="approve"))
        post("/api/dawreview/decide", dict(id="tune-Vocals", decision="change", note="gentler"))
        dec = json.loads((d / "decisions.json").read_text(encoding="utf-8"))
        self.assertEqual(dec["clips-1"]["decision"], "approve")
        self.assertEqual(dec["tune-Vocals"]["note"], "gentler")
        post("/api/dawreview/decide", dict(id="tune-Vocals", decision="approve"))
        self.assertEqual(json.loads((d / "decisions.json").read_text(encoding="utf-8"))["tune-Vocals"]["decision"], "approve")
        post("/api/dawreview/decide", dict(id="tune-Vocals", decision="clear"))
        self.assertNotIn("tune-Vocals", json.loads((d / "decisions.json").read_text(encoding="utf-8")))
        r = post("/api/dawreview/apply", {})
        kind, steps, _ = self.runs[-1]
        self.assertEqual(kind, "fix")
        self.assertEqual(steps[0][1], ["fix", str(d), "--approved", "--out", str(self.sess.parent / "Song (HypnoMix).ardour")])
        self.assertTrue(r["out"].endswith("Song (HypnoMix).ardour"))
        post("/api/dawreview/ab", dict(id="clips-1"))
        self.assertEqual(self.runs[-1][1][0][1], ["ab", str(d), "--ids", "clips-1"])

    def test_a_key_question_is_approved_only_with_its_answer(self):
        d = self._scan()
        fj = json.loads((d / "findings.json").read_text(encoding="utf-8"))
        fj["findings"].append(dict(id="key-1", tool="key", kind="key-question", severity="low", track="",
                                   where="bars 17-24", applies="answer", problem="F or F#?", fix="choose"))
        (d / "findings.json").write_text(json.dumps(fj), encoding="utf-8")
        post = lambda path, body: DR.handle_post(SV, path, dict(body, dir=str(d)))[1]
        with self.assertRaises(ValueError):           # no answer given: nothing to approve
            post("/api/dawreview/decide", dict(id="key-1", decision="approve"))
        with self.assertRaises(ValueError):
            post("/api/dawreview/decide", dict(id="key-1", decision="approve", note="   "))
        post("/api/dawreview/decide", dict(id="key-1", decision="approve", note="F#"))
        dec = json.loads((d / "decisions.json").read_text(encoding="utf-8"))
        self.assertEqual((dec["key-1"]["decision"], dec["key-1"]["note"]), ("approve", "F#"))
        r = post("/api/dawreview/decide_batch", dict(items=[dict(id="key-1", decision="approve")]))
        self.assertIn("key-1", json.dumps(r))      # skipped without an answer in the batch
        post("/api/dawreview/decide", dict(id="tune-Vocals", decision="approve", note="F#"))
        self.assertEqual(json.loads((d / "decisions.json").read_text(encoding="utf-8"))["tune-Vocals"]["decision"], "approve")

    def test_live_fixes_follow_the_new_snapshot(self):
        d = self._scan()
        out = self.sess.parent / "Song (HypnoMix).ardour"
        (d / "decisions.json").write_text(json.dumps({"clips-1": {"decision": "approve"}}), encoding="utf-8")
        (d / "daw-session.json").write_text(json.dumps(dict(session=str(self.sess), when=1)), encoding="utf-8")
        DR._carry_live_review_to_snapshot(SV, d, out)                 # nothing applied live: nothing carried
        dst = DR.scan_folder(SV, out)
        self.assertFalse(dst.exists())
        DR.save_live_applied(d, {"clips-1": {"strength": 60, "summary": "dip"}})
        DR._carry_live_review_to_snapshot(SV, d, out)
        self.assertEqual(DR.load_live_applied(dst)["clips-1"]["strength"], 60)
        self.assertEqual(json.loads((dst / "decisions.json").read_text(encoding="utf-8"))["clips-1"]["decision"], "approve")
        self.assertEqual(json.loads((dst / "findings.json").read_text(encoding="utf-8"))["set"], str(out))
        self.assertEqual(json.loads((dst / "daw-session.json").read_text(encoding="utf-8"))["session"], str(out))
        self.assertEqual(json.loads((d / "findings.json").read_text(encoding="utf-8"))["set"], str(self.sess))
        DR._carry_live_review_to_snapshot(SV, d, self.sess)          # same scan folder: left alone, no error


class SnapshotWrite(unittest.TestCase):
    """Apply writes its new snapshot whole or not at all (a cut-off .ardour in the session folder would be listed by the
    engine as a snapshot)."""
    def test_a_failed_write_leaves_no_snapshot_and_no_leftover(self):
        import xml.etree.ElementTree as ET
        from hypnomix.project import ardour_edit as AE
        p = types.SimpleNamespace(native=ET.Element("Session"))
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "Song (HypnoMix).ardour"
            real = ET.ElementTree.write

            def half(self, path, *a, **k):
                Path(path).write_text("<?xml version='1.0'?><Session", encoding="utf-8")      # cut off, then the disk is full
                raise OSError(28, "No space left on device")
            with mock.patch.object(ET.ElementTree, "write", half):
                with self.assertRaises(OSError):
                    AE.save(p, out)
            self.assertEqual(list(Path(td).iterdir()), [])
            AE.save(p, out)
            self.assertEqual([f.name for f in Path(td).iterdir()], [out.name])
            self.assertEqual(ET.parse(out).getroot().get("name"), "Song (HypnoMix)")


class JobSteps(unittest.TestCase):
    def test_a_step_can_be_a_function(self):
        done = []
        SV.JOB.update(status="idle")
        SV.run_job("t", "t", [("first", lambda: done.append(1) or SV.JOB["log"].append("one"), True),
                              ("broken", lambda: 1 / 0, True),
                              ("never", lambda: done.append(2), True)])
        for _ in range(200):
            if SV.JOB["status"] != "running":
                break
            import time
            time.sleep(0.01)
        self.assertEqual(SV.JOB["status"], "failed")
        self.assertEqual(done, [1])
        self.assertIn("one", SV.JOB["log"])
        self.assertTrue(any("division by zero" in x for x in SV.JOB["log"]))


class BounceNumbers(unittest.TestCase):
    def test_the_log_line_gives_the_figures_the_findings_quote_to_one_decimal(self):
        from hypnomix.workflow import scan
        with mock.patch("hypnomix.ears.measure.ffmpeg_ebur128", return_value=dict(integrated_lufs=-8.1, lra_lu=3.0, true_peak_dbtp=0.3)):
            line = DR.bounce_levels("mix.wav", dict(truePeakDb=0.4501, integratedLufs=-8.0912))
        self.assertEqual(line, "true peak +0.3 dBTP, -8.1 LUFS")
        out = "mix.wav: -8.1 LUFS (pyln -8.1), TP 0.3 dBTP, LRA 3.0 LU"
        with mock.patch("hypnomix.workflow.prefs.load", return_value={"targets": {"lufs": -14, "true_peak": -1.0}}):
            found = scan.target_check(out)
        self.assertIn("true peak +0.3 dBTP", found[0]["problem"])           # the finding and the log say the same
        self.assertIn("-8.1 LUFS", found[1]["problem"])

    def test_without_ffmpeg_the_engines_figures_are_rounded_the_same_way(self):
        with mock.patch("hypnomix.ears.measure.ffmpeg_ebur128", return_value=dict(integrated_lufs=None, lra_lu=None, true_peak_dbtp=None)):
            self.assertEqual(DR.bounce_levels("mix.wav", dict(truePeakDb=0.4501, integratedLufs=-8.0912)),
                             "true peak +0.5 dBTP, -8.1 LUFS")
            self.assertEqual(DR.bounce_levels("mix.wav", {}), "true peak ? dBTP, ? LUFS")


class SpectrumEvidence(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.home = Path(self.td.name).resolve()
        self.env = mock.patch.dict("os.environ", {"HYPNOMIX_APP_HOME": str(self.home / "app")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.td.cleanup()

    def _write_wav(self, path, y, sr=48000):
        import soundfile as sf
        path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(path), y, sr, subtype="PCM_16")

    def test_1khz_tone_peaks_in_1khz_band(self):
        import numpy as np
        sr = 48000
        t = np.arange(sr * 2, dtype=np.float32) / sr
        y = 0.5 * np.sin(2.0 * np.pi * 1000.0 * t)
        p = self.home / "tone.wav"
        self._write_wav(p, y, sr)
        vals = DR._spectrum(p, 0.0, 2.0)
        self.assertEqual(len(vals), len(DR._SPEC_FREQS))
        peak_hz = DR._SPEC_FREQS[int(np.argmax(vals))]
        self.assertAlmostEqual(peak_hz, 1000.0, delta=1.0)
        self.assertGreater(max(vals) - float(np.median(vals)), 30.0)

    def test_pink_noise_is_flat_within_3db(self):
        import numpy as np
        sr = 48000
        rng = np.random.default_rng(42)
        n = sr * 4
        white = rng.standard_normal(n)
        X = np.fft.rfft(white)
        f = np.fft.rfftfreq(n, 1.0 / sr)
        scale = np.where(f > 0, 1.0 / np.sqrt(np.maximum(f, 1.0)), 0.0)
        pink = np.fft.irfft(X * scale, n=n).astype(np.float32)
        pink = 0.25 * pink / (np.max(np.abs(pink)) + 1e-9)
        p = self.home / "pink.wav"
        self._write_wav(p, pink, sr)
        vals = DR._spectrum(p, 0.0, 4.0)
        mid = [v for fc, v in zip(DR._SPEC_FREQS, vals) if 80.0 <= fc <= 12000.0]
        self.assertLessEqual(max(mid) - min(mid), 3.0)

    def test_finding_band_for_masking_and_others(self):
        m = dict(tool="masking", kind="masking", track="Keys", where="220 Hz",
                 problem="fights with 'Lead' in 160–315 Hz (warmth/mud): similar level there 60% of the time",
                 eq=dict(freq=224.0, q=1.4, gain_db=-2.0))
        self.assertEqual(DR.finding_band(m), [160.0, 315.0])
        m2 = dict(tool="masking", kind="masking", track="Keys", where="3500 Hz",
                  problem="fights with 'Lead' in 2.5–5k (bite/intelligibility)")
        self.assertEqual(DR.finding_band(m2), [2500.0, 5000.0])
        named = dict(tool="masking", kind="masking", track="Keys", where="",
                     problem="fights with 'Vox 2-3' in 315–630 Hz (boxiness): similar level there 55% of the time")
        self.assertEqual(DR.finding_band(named), [315.0, 630.0])     # a number range in a track name is no band
        sib = dict(tool="deess", kind="sibilance", track="Lead", problem="harsh 's' sounds")
        self.assertEqual(DR.finding_band(sib), [4000.0, 10000.0])
        mud = dict(tool="eq", kind="mud", track="Keys", problem="muddy low mids")
        self.assertEqual(DR.finding_band(mud), [160.0, 500.0])
        low = dict(tool="devices", kind="eq-lowcut", track="Lead", problem="low end rumble")
        self.assertEqual(DR.finding_band(low), [20.0, 120.0])
        plain = dict(tool="clips", kind="spike", track="Keys", where="2.1.01 (2.00 s)", problem="a burst")
        self.assertIsNone(DR.finding_band(plain))
        words = dict(tool="level", kind="level", track="Keys", problem="compress it less, excess sustain")
        self.assertIsNone(DR.finding_band(words))

    def test_route_and_cache(self):
        import numpy as np
        d = SV.work() / "scan" / "Demo (DAW)"
        d.mkdir(parents=True)
        sess = self.home / "Demo" / "Demo.ardour"
        sess.parent.mkdir(parents=True)
        sess.write_text('<Session version="7003"/>', encoding="utf-8")
        sr = 48000
        t = np.arange(sr * 2, dtype=np.float32) / sr
        trk = d / "raw" / "renders" / "Keys.wav"
        mix = d / DR.MIX_NAME
        self._write_wav(trk, 0.5 * np.sin(2.0 * np.pi * 1000.0 * t), sr)
        self._write_wav(mix, 0.2 * np.sin(2.0 * np.pi * 440.0 * t), sr)
        (d / "daw-session.json").write_text(json.dumps(dict(session=str(sess), mix=str(mix))), encoding="utf-8")
        fs = [dict(id="mask-1", tool="masking", kind="masking", severity="medium", track="Keys",
                   where="1000 Hz", problem="fights with 'Lead' in 630–1.25k (honk)", applies="manual")]
        (d / "findings.json").write_text(json.dumps(dict(set=str(sess), notes=[], findings=fs)), encoding="utf-8")
        code, ev = DR.handle_get(SV, "/api/dawreview/evidence", {"dir": str(d), "id": "mask-1"})
        self.assertEqual(code, 200)
        self.assertEqual(ev["band"], [630.0, 1250.0])
        self.assertIsNotNone(ev["spectrum"])
        self.assertEqual(len(ev["spectrum"]["curves"]), 2)
        self.assertEqual(ev["spectrum"]["curves"][0]["label"], "Keys")
        self.assertEqual(ev["spectrum"]["curves"][1]["label"], "mix")
        self.assertTrue((d / "evidence-spectrum.json").exists())
        # second call uses the cache without recomputing _spectrum
        with mock.patch.object(DR, "_spectrum", side_effect=AssertionError("should use cache")):
            code2, ev2 = DR.handle_get(SV, "/api/dawreview/evidence", {"dir": str(d), "id": "mask-1"})
        self.assertEqual(code2, 200)
        self.assertEqual(ev2["spectrum"]["curves"], ev["spectrum"]["curves"])


class BounceHeadroomAndLog(unittest.TestCase):
    """M10 (32-bit bounce + clipping warning) and c16 (mix length vs render time in the bounce log)."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.home = Path(self.td.name).resolve()
        self.sess = self.home / "Song" / "Song.ardour"
        self.sess.parent.mkdir()
        self.sess.write_text('<Session version="7003"/>', encoding="utf-8")
        self.env = mock.patch.dict("os.environ", {"HYPNOMIX_APP_HOME": str(self.home / "app")})
        self.env.start()
        self.runs = []
        self.rj = mock.patch.object(SV, "run_job", lambda kind, title, steps, d="", watch=(): self.runs.append((kind, steps, d)))
        self.rj.start()

    def tearDown(self):
        self.rj.stop()
        self.env.stop()
        self.td.cleanup()

    def _make_engine(self, tools=None, analysis=None, elapsed=41, wav_samples=None, subtype="PCM_24"):
        sess = str(self.sess)
        eng = types.SimpleNamespace(
            session=sess,
            _edits=0,
            export_args=[],
            connected=lambda: True,
            tools=lambda ttl=30.0: list(tools or []),
        )

        def call(method, params=None, timeout=8.0):
            name, args = params["name"], params.get("arguments", {})
            if name == "session_list_snapshots":
                return {"structuredContent": dict(dirty=False, snapshots=[dict(name="Song", file=sess, current=True)])}
            if name == "session_export_mix":
                eng.export_args.append(dict(args))
                p = Path(args["path"])
                if wav_samples is not None:
                    import soundfile as sf
                    sf.write(str(p), wav_samples, 48000, subtype=subtype)
                else:
                    p.write_bytes(b"RIFF")
                return {"structuredContent": dict(jobId="exp-1", state="done", progress=1,
                                                  elapsedSeconds=elapsed, analysis=dict(analysis or {}))}
            raise AssertionError(name)

        eng.call = call
        return eng

    def test_bounce_requests_32bit_when_schema_offers_bit_depth(self):
        schema_tool = {
            "name": "session_export_mix",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "format": {"type": "string", "enum": ["wav"]},
                    "bit_depth": {"type": "integer", "enum": [16, 24, 32]},
                },
            },
        }
        eng = self._make_engine(tools=[schema_tool], analysis={"truePeakDb": -1.0, "integratedLufs": -14.0})
        with mock.patch.object(DR, "_engine", lambda: eng):
            DR.handle_post(SV, "/api/dawreview/scan", {})
            SV.JOB["log"] = []
            self.runs[-1][1][0][1]()
        self.assertEqual(len(eng.export_args), 1)
        self.assertEqual(eng.export_args[0].get("bit_depth"), 32)

    def test_clipped_bounce_warns_in_log_and_marks_true_peak_findings(self):
        eng = self._make_engine(analysis={"truePeakDb": 4.44, "integratedLufs": -6.0}, elapsed=12)
        with mock.patch.object(DR, "_engine", lambda: eng), \
             mock.patch("hypnomix.ears.measure.ffmpeg_ebur128", return_value=dict(integrated_lufs=-6.0, lra_lu=2.0, true_peak_dbtp=0.0)):
            r = DR.handle_post(SV, "/api/dawreview/scan", {})[1]
            SV.JOB["log"] = log = []
            self.runs[-1][1][0][1]()
        warn_lines = [l for l in log if "the mix clips by about 4.4 dB" in l]
        self.assertTrue(warn_lines, f"expected clip warning in log, got: {log}")
        self.assertIn("levels and true-peak findings were measured on a clipped copy", warn_lines[0])
        self.assertIn("lower the master or a bus and scan again", warn_lines[0])

        d = Path(r["dir"])
        fs = [
            dict(id="measure-tp", tool="measure", kind="true_peak", severity="high", track="mix",
                 where="whole mix", applies="manual", problem="true peak +0.0 dBTP is over target of -1.0 dBTP", fix="lower ceiling"),
            dict(id="clips-1", tool="clips", kind="spike", severity="low", track="Other",
                 where="2.1.01 (2.00 s)", applies="set", edit=dict(op="dip", t0=2.0, t1=2.3, db=6.0), problem="a burst", fix="a dip"),
        ]
        (d / "findings.json").write_text(json.dumps(dict(set=str(self.sess), notes=[], findings=fs)), encoding="utf-8")
        payload = DR.findings(SV, d)
        self.assertIn("the mix clips by about 4.4 dB", payload.get("clip_warning", ""))
        by_id = {f["id"]: f for f in payload["findings"]}
        self.assertTrue(by_id["measure-tp"].get("clipped_bounce"))
        self.assertIn("measured on a clipped file", by_id["measure-tp"]["handling_text"])
        self.assertFalse(by_id["clips-1"].get("clipped_bounce"))

    def test_full_scale_sample_run_triggers_clip_warning(self):
        import numpy as np
        y = np.zeros((4800, 2), dtype=np.float32)
        y[100:112, 0] = 1.0
        eng = self._make_engine(analysis={"truePeakDb": -0.1, "integratedLufs": -10.0}, elapsed=5, wav_samples=y)
        with mock.patch.object(DR, "_engine", lambda: eng), \
             mock.patch("hypnomix.ears.measure.ffmpeg_ebur128", return_value=dict(integrated_lufs=-10.0, lra_lu=2.0, true_peak_dbtp=-0.1)):
            DR.handle_post(SV, "/api/dawreview/scan", {})
            SV.JOB["log"] = log = []
            self.runs[-1][1][0][1]()
        self.assertTrue(any("levels and true-peak findings were measured on a clipped copy" in l for l in log), log)

    def test_float_bounce_over_zero_warns_but_is_not_marked_clipped(self):
        import numpy as np
        y = np.zeros((4800, 2), dtype=np.float32)
        y[100:104, 0] = 1.6
        eng = self._make_engine(analysis={"truePeakDb": 4.44, "integratedLufs": -6.0}, elapsed=5, wav_samples=y,
                                subtype="FLOAT")
        with mock.patch.object(DR, "_engine", lambda: eng), \
             mock.patch("hypnomix.ears.measure.ffmpeg_ebur128", return_value=dict(integrated_lufs=-6.0, lra_lu=2.0, true_peak_dbtp=4.4)):
            r = DR.handle_post(SV, "/api/dawreview/scan", {})[1]
            SV.JOB["log"] = log = []
            self.runs[-1][1][0][1]()
        warn = [l for l in log if l.startswith("warning:")]
        self.assertEqual(len(warn), 1, log)
        self.assertIn("about 4.4 dB over 0 dBTP", warn[0])
        self.assertIn("measured it unclipped", warn[0])
        self.assertNotIn("clipped copy", warn[0])
        d = Path(r["dir"])
        fs = [dict(id="mix-peak", tool="measure", kind="true-peak", severity="high", track="mix", where="",
                   applies="manual", problem="true peak +4.4 dBTP is over target of -1.0 dBTP", fix="lower ceiling")]
        (d / "findings.json").write_text(json.dumps(dict(set=str(self.sess), notes=[], findings=fs)), encoding="utf-8")
        payload = DR.findings(SV, d)
        self.assertIn("measured it unclipped", payload["clip_warning"])
        self.assertFalse(payload["findings"][0].get("clipped_bounce"))
        self.assertNotIn("measured on a clipped file", payload["findings"][0]["handling_text"])

    def test_bounce_log_shows_mix_length_and_render_time(self):
        eng = self._make_engine(analysis={"truePeakDb": -1.2, "integratedLufs": -14.0}, elapsed=41)
        fake_info = types.SimpleNamespace(duration=238.0, frames=238 * 48000, samplerate=48000)
        with mock.patch.object(DR, "_engine", lambda: eng), \
             mock.patch("soundfile.info", return_value=fake_info), \
             mock.patch("hypnomix.ears.measure.ffmpeg_ebur128", return_value=dict(integrated_lufs=-14.0, lra_lu=4.0, true_peak_dbtp=-1.2)):
            DR.handle_post(SV, "/api/dawreview/scan", {})
            SV.JOB["log"] = log = []
            self.runs[-1][1][0][1]()
        bounce_lines = [l for l in log if l.startswith("bounced the mix")]
        self.assertEqual(len(bounce_lines), 1)
        self.assertIn("mix 3:58, rendered in 41 s", bounce_lines[0])


class BounceSilenceStopAndStale(unittest.TestCase):
    """A silent bounce warns (and says why it may be silent), a stopped job cancels the engine's export, and a mix left
    from an earlier scan is never taken for a bounce the engine did not write."""
    setUp, tearDown = BounceHeadroomAndLog.setUp, BounceHeadroomAndLog.tearDown
    _make_engine = BounceHeadroomAndLog._make_engine

    def test_silent_bounce_warns_in_log_meta_and_payload(self):
        import numpy as np
        eng = self._make_engine(analysis={"truePeakDb": -200.0, "integratedLufs": -200.0}, elapsed=5,
                                wav_samples=np.zeros((4800, 2), dtype=np.float32))
        with mock.patch.object(DR, "_engine", lambda: eng), \
             mock.patch("hypnomix.ears.measure.ffmpeg_ebur128", return_value={}):
            r = DR.handle_post(SV, "/api/dawreview/scan", {})[1]
            SV.JOB["log"] = log = []
            self.runs[-1][1][0][1]()
        warn = [l for l in log if "the bounce is silent" in l]
        self.assertEqual(len(warn), 1, log)
        self.assertIn("soloed", warn[0])
        d = Path(r["dir"])
        meta = json.loads((d / "daw-session.json").read_text(encoding="utf-8"))
        self.assertTrue(meta["bounce_silent"])
        fs = [dict(id="mix-peak", tool="measure", kind="true-peak", severity="high", track="mix", where="",
                   applies="manual", problem="true peak", fix="lower ceiling")]
        (d / "findings.json").write_text(json.dumps(dict(set=str(self.sess), notes=[], findings=fs)), encoding="utf-8")
        payload = DR.findings(SV, d)
        self.assertIn("the bounce is silent", payload["clip_warning"])
        self.assertIn("the bounce is silent", payload["silent_warning"])
        self.assertFalse(payload["findings"][0].get("clipped_bounce"))      # silence is not clipping

    def test_quiet_but_real_audio_is_not_called_silent(self):
        import numpy as np
        y = np.zeros((4800, 2), dtype=np.float32)
        y[::50, 0] = 0.001                                                   # -60 dBFS
        self.assertEqual(DR.bounce_silence_warning(self._wav(y), {"truePeakDb": -60.0}), "")

    def test_unreadable_bounce_falls_back_to_the_engines_figure(self):
        bogus = self.home / "bogus.wav"
        bogus.write_bytes(b"RIFF")
        self.assertEqual(DR.bounce_silence_warning(bogus, {"truePeakDb": -1.0}), "")
        self.assertEqual(DR.bounce_silence_warning(bogus, {}), "")
        self.assertIn("silent", DR.bounce_silence_warning(bogus, {"truePeakDb": float("-inf")}))

    def _wav(self, y):
        import soundfile as sf
        p = self.home / "q.wav"
        sf.write(str(p), y, 48000, subtype="FLOAT")
        return p

    def _running_engine(self, write=True):
        sess = str(self.sess)
        eng = types.SimpleNamespace(session=sess, _edits=0, calls=[], connected=lambda: True, tools=lambda ttl=30.0: [])

        def call(method, params=None, timeout=8.0):
            name, args = params["name"], params.get("arguments", {})
            eng.calls.append(name)
            if name == "session_list_snapshots":
                return {"structuredContent": dict(dirty=False, snapshots=[dict(name="Song", file=sess, current=True)])}
            if name == "session_export_mix":
                if write:
                    Path(args["path"]).write_bytes(b"RIFF")
                return {"structuredContent": dict(jobId="exp-1", state="running", progress=0.1)}
            if name == "export_status":
                return {"structuredContent": dict(jobId="exp-1", state="running", progress=0.5)}
            if name == "export_cancel":
                return {"structuredContent": {}}
            raise AssertionError(name)

        eng.call = call
        return eng

    def test_stop_cancels_the_engines_export(self):
        eng = self._running_engine()
        with mock.patch.object(DR, "_engine", lambda: eng):
            DR.handle_post(SV, "/api/dawreview/scan", {})
            SV.JOB["log"] = []
            SV.JOB["stopped"] = False

            def sleep(_s):
                SV.JOB["stopped"] = True                 # the person presses Stop while the engine bounces
            try:
                with mock.patch.object(DR.time, "sleep", sleep):
                    with self.assertRaises(RuntimeError) as cm:
                        self.runs[-1][1][0][1]()
            finally:
                SV.JOB["stopped"] = False
        self.assertIn("stopped", str(cm.exception))
        self.assertIn("export_cancel", eng.calls)
        self.assertLess(eng.calls.count("export_status"), 3)

    def test_a_mix_from_an_earlier_scan_is_not_taken_for_this_bounce(self):
        import os
        eng = self._make_engine(analysis={"truePeakDb": -1.0})
        real_call = eng.call

        def call(method, params=None, timeout=8.0):              # the engine says done but writes nothing
            if params["name"] == "session_export_mix":
                return {"structuredContent": dict(jobId="exp-1", state="done", progress=1, elapsedSeconds=1, analysis={})}
            return real_call(method, params, timeout)
        eng.call = call
        with mock.patch.object(DR, "_engine", lambda: eng):
            r = DR.handle_post(SV, "/api/dawreview/scan", {})[1]
            old = Path(r["dir"]) / DR.MIX_NAME
            old.parent.mkdir(parents=True, exist_ok=True)
            old.write_bytes(b"RIFF")
            os.utime(old, (1_000_000, 1_000_000))
            SV.JOB["log"] = []
            with self.assertRaises(RuntimeError) as cm:
                self.runs[-1][1][0][1]()
        self.assertIn("wrote no new mix file", str(cm.exception))
        self.assertTrue(old.exists())                            # never deleted: only not trusted


class MediaIndexStaysSmall(unittest.TestCase):
    def test_each_save_replaces_the_sessions_entry_instead_of_adding_one(self):
        import os
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "Song.ardour"
            sess.write_text("<Session/>", encoding="utf-8")
            saved = dict(DR._MEDIA_IDX)
            DR._MEDIA_IDX.clear()
            try:
                for i in range(5):                          # five saves of one session
                    os.utime(sess, (1_000_000 + i, 1_000_000 + i))
                    DR._session_media_index(str(sess))
                self.assertEqual(len(DR._MEDIA_IDX), 1)
                for i in range(12):                         # many sessions: bounded
                    DR._session_media_index(str(Path(td) / f"gone {i}.ardour"))
                self.assertLessEqual(len(DR._MEDIA_IDX), 8)
                self.assertEqual(DR._lookup_media(str(sess), "Vocals"), (None, None, None))   # unreadable: no crash
            finally:
                DR._MEDIA_IDX.clear()
                DR._MEDIA_IDX.update(saved)


class BounceRangeAndUnreadableSessions(unittest.TestCase):
    """The bounce stops at the post-loop filler marker where the engine puts it (through the session's tempo map), and
    a session the reader refuses (it stops with SystemExit) never takes a scan step or a page request down."""

    def _session(self, td, filler):
        sc = 282240000
        sess = Path(td) / "Song.ardour"
        sess.write_text(
            f'<Session version="7003" sample-rate="48000"><TempoMap superclocks-per-second="{sc}"><Tempos>'
            f'<Tempo npm="60" note-type="4" quarters="0:0" sclock="0"/>'
            f'<Tempo npm="120" note-type="4" quarters="4:0" sclock="{4 * sc}"/></Tempos></TempoMap>'
            f'<Locations><Location name="Filler (Outside Loop)" start="{filler}" end="{filler}" flags="IsMark"/>'
            f'</Locations></Session>', encoding="utf-8")
        return sess

    def test_a_beat_time_filler_marker_follows_the_tempo_map(self):
        eng = types.SimpleNamespace(tools=lambda: [])
        with tempfile.TemporaryDirectory() as td:
            sess = self._session(td, "b11520")                # 6 quarters: 4 at 60 BPM, then 2 at 120 BPM = 5 s
            args = DR._export_mix_args(eng, Path(td) / "mix.wav", session=sess)
        self.assertEqual(args["end_samples"], 5 * 48000)
        self.assertEqual(args["start_samples"], 0)

    def test_an_audio_time_filler_marker_is_exact(self):
        eng = types.SimpleNamespace(tools=lambda: [])
        with tempfile.TemporaryDirectory() as td:
            sess = self._session(td, f"a{3 * 282240000}")
            args = DR._export_mix_args(eng, Path(td) / "mix.wav", session=sess)
        self.assertEqual(args["end_samples"], 3 * 48000)

    def test_a_session_the_reader_refuses_never_escapes_as_systemexit(self):
        def refuse(*a, **k):
            raise SystemExit("Song.ardour: not a HypnoMix Studio session")
        eng = types.SimpleNamespace(tools=lambda: [])
        with tempfile.TemporaryDirectory() as td:
            sess = self._session(td, "b11520")
            saved = dict(DR._GRID)
            DR._GRID.clear()
            try:
                with mock.patch("hypnomix.project.ardour.tempo_map", refuse), \
                     mock.patch("hypnomix.project.load", refuse, create=True):
                    self.assertEqual(DR._export_mix_args(eng, Path(td) / "m.wav", session=sess), {"path": str(Path(td) / "m.wav")})
                    self.assertEqual(DR._grid(str(sess)), (120.0, 4, []))
                    self.assertEqual(DR._xml_envelope_points(str(sess), "1", 48000), [])
            finally:
                DR._GRID.clear()
                DR._GRID.update(saved)


class ApplyStaleAndLiveSnapshot(unittest.TestCase):
    """Snapshot saving with --stale-ok, live-applied deduplication, one-click Apply All, and global strength override."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.home = Path(self.td.name).resolve()
        self.sess = self.home / "Song" / "Song.ardour"
        self.sess.parent.mkdir()
        self.sess.write_text('<Session version="7003" name="Song"/>', encoding="utf-8")
        self.env = mock.patch.dict("os.environ", {"HYPNOMIX_APP_HOME": str(self.home / "app")})
        self.env.start()
        self.eng = FakeEngine(self.sess)
        self.eng.reported_dirty = False
        self.p = mock.patch.object(DR, "_engine", lambda: self.eng)
        self.p.start()
        self.runs = []
        self.rj = mock.patch.object(SV, "run_job", lambda kind, title, steps, d="", watch=(): self.runs.append((kind, steps, d)))
        self.rj.start()

    def tearDown(self):
        self.rj.stop()
        self.p.stop()
        self.env.stop()
        self.td.cleanup()

    def _make_scan(self):
        d = SV.work() / "scan" / "Song (DAW)"
        d.mkdir(parents=True, exist_ok=True)
        fs = [
            dict(id="clips-1", tool="clips", kind="spike", severity="low", track="Other", where="2.1.01 (2.00 s)",
                 applies="set", edit=dict(op="dip", t0=2.0, t1=2.3, db=6.0), problem="burst 1", fix="dip 1"),
            dict(id="clips-2", tool="clips", kind="spike", severity="low", track="Other", where="4.1.01 (6.00 s)",
                 applies="set", edit=dict(op="dip", t0=6.0, t1=6.3, db=4.0), problem="burst 2", fix="dip 2"),
        ]
        (d / "findings.json").write_text(json.dumps(dict(set=str(self.sess), notes=[], findings=fs)), encoding="utf-8")
        (d / "decisions.json").write_text(json.dumps({
            "clips-1": {"decision": "approve", "amount": 100},
            "clips-2": {"decision": "approve", "amount": 65},
        }), encoding="utf-8")
        return d

    def test_apply_explicit_and_autodetected_stale_ok(self):
        import os
        d = self._make_scan()
        want_out = str(self.sess.parent / "Song (HypnoMix).ardour")

        # 1. Explicit stale_ok=True appends --stale-ok
        DR.handle_post(SV, "/api/dawreview/apply", {"dir": str(d), "stale_ok": True})
        self.assertEqual(self.runs[-1][1][0][1], ["fix", str(d), "--approved", "--out", want_out, "--stale-ok"])

        # 2. Auto-detect when session mtime is newer than findings.json
        fj_mtime = (d / "findings.json").stat().st_mtime
        os.utime(self.sess, (fj_mtime + 5.0, fj_mtime + 5.0))
        DR.handle_post(SV, "/api/dawreview/apply", {"dir": str(d)})
        self.assertEqual(self.runs[-1][1][0][1], ["fix", str(d), "--approved", "--out", want_out, "--stale-ok"])

    def test_apply_skips_already_live_applied_and_writes_clean_snapshot_when_all_live(self):
        import xml.etree.ElementTree as ET
        d = self._make_scan()
        want_out = self.sess.parent / "Song (HypnoMix).ardour"

        # Partial live_applied: only clips-2 should be passed via --approve
        (d / "live-applied.json").write_text(json.dumps({"clips-1": {"strength": 100, "summary": "applied"}}), encoding="utf-8")
        DR.handle_post(SV, "/api/dawreview/apply", {"dir": str(d), "stale_ok": True})
        self.assertEqual(self.runs[-1][1][0][1], ["fix", str(d), "--approve", "clips-2", "--out", str(want_out), "--stale-ok"])

        # All approved items already in live_applied: writes clean snapshot copy with structure OK logged
        (d / "live-applied.json").write_text(json.dumps({
            "clips-1": {"strength": 100, "summary": "applied"},
            "clips-2": {"strength": 65, "summary": "applied"},
        }), encoding="utf-8")
        SV.JOB["log"] = log = []
        DR.handle_post(SV, "/api/dawreview/apply", {"dir": str(d), "stale_ok": True})
        step_fn = self.runs[-1][1][0][1]
        self.assertTrue(callable(step_fn))
        step_fn()
        self.assertTrue(want_out.is_file())
        self.assertEqual(ET.parse(want_out).getroot().get("name"), "Song (HypnoMix)")
        self.assertTrue(any(l.startswith("check      structure OK") for l in log), log)
        self.assertEqual(DR.applied_ids((d / "fix-log.md").read_text(encoding="utf-8")), ["clips-1", "clips-2"])

    def test_apply_skips_already_applied_offline_ids_from_fix_log(self):
        import os
        d = self._make_scan()
        want_out = self.sess.parent / "Song (HypnoMix).ardour"
        fl = d / "fix-log.md"
        fl.write_text("## fix run 2026-12-16 14:00\n\n- clips-1: wrote fade\n", encoding="utf-8")
        fj_mtime = (d / "findings.json").stat().st_mtime
        os.utime(fl, (fj_mtime + 2.0, fj_mtime + 2.0))

        # 1. Without live-applied: only unapplied clips-2 is passed to fix, never re-running clips-1
        DR.handle_post(SV, "/api/dawreview/apply", {"dir": str(d), "stale_ok": True})
        self.assertEqual(self.runs[-1][1][0][1], ["fix", str(d), "--approve", "clips-2", "--out", str(want_out), "--stale-ok"])

        # 2. With clips-2 live-applied and clips-1 already in fix-log: takes fast live-snapshot callable (no CLI re-run)
        (d / "live-applied.json").write_text(json.dumps({"clips-2": {"strength": 65, "summary": "applied"}}), encoding="utf-8")
        DR.handle_post(SV, "/api/dawreview/apply", {"dir": str(d), "stale_ok": True})
        self.assertTrue(callable(self.runs[-1][1][0][1]))

        # 3. When all approved fixes are already in fix-log and no live-applied: raises clear message
        (d / "live-applied.json").unlink()
        fl.write_text("## fix run 2026-12-16 14:00\n\n- clips-1: wrote fade\n- clips-2: wrote fade\n", encoding="utf-8")
        os.utime(fl, (fj_mtime + 3.0, fj_mtime + 3.0))
        with self.assertRaisesRegex(ValueError, "already applied"):
            DR.handle_post(SV, "/api/dawreview/apply", {"dir": str(d), "stale_ok": True})

    def test_review_and_groove_drummer_ui_wiring(self):
        root = Path(__file__).resolve().parent.parent
        rev_js = (root / "hypnomix" / "app" / "daw" / "js" / "review.js").read_text(encoding="utf-8")
        for needle in (
            "#rvApplyAll",
            "Apply All (",
            "#rvGlobalStrengthSlider",
            "#rvGlobalStrengthVal",
            "hxReviewCardPolish",
            "rv-grp-one-pill",
            "stale_ok: staleOk",
        ):
            self.assertIn(needle, rev_js)

        gd_js = (root / "hypnomix" / "app" / "daw" / "js" / "groove_drummer.js").read_text(encoding="utf-8")
        for needle in (
            ".arr-tools",
            ".sg-bar",
            "gdSessionClipSelect",
            "Selected MIDI Clip",
            "Selected Audio Clip",
        ):
            self.assertIn(needle, gd_js)
        self.assertNotIn("transport.appendChild(btn)", gd_js)

    def test_ardour_audio_repairs_chain_and_wire_into_snapshot(self):
        import contextlib
        import io
        import sys
        import xml.etree.ElementTree as ET
        import numpy as np
        import soundfile as sf
        from hypnomix.workflow import fix as FIX

        audio_dir = self.sess.parent / "interchange" / "Song" / "audiofiles"
        audio_dir.mkdir(parents=True, exist_ok=True)
        lead_wav = audio_dir / "lead.wav"
        sr = 48000
        sc = 282240000
        sf.write(str(lead_wav), np.full(sr, 0.8, dtype=np.float32), sr)
        self.sess.write_text(
            f"""<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="Song" sample-rate="{sr}">
  <Sources>
    <Source name="lead.wav" type="audio" flags="" id="10" channel="0" origin="" gain="1"/>
  </Sources>
  <Routes>
    <Route version="7003" id="100" name="Master" default-type="audio">
      <PresentationInfo order="0" flags="MasterOut,OrderSet"/>
      <Processor id="101" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
    <Route version="7003" id="200" name="Lead" default-type="audio" audio-playlist="500">
      <PresentationInfo order="1" flags="AudioTrack,OrderSet"/>
      <Controllable name="mute" value="0"/>
      <Processor id="201" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="500" name="Lead" type="audio">
      <Region name="lead" muted="0" opaque="1" start="a0" length="a{sc}@a0" layering-index="0"
              scale-amplitude="1" fade-in-active="0" fade-out-active="0" type="audio" source-0="10"/>
    </Playlist>
  </Playlists>
  <TempoMap superclocks-per-second="{sc}">
    <Tempos><Tempo npm="120" enpm="120" note-type="4" type="Constant" sclock="0" quarters="0:0" bbt="1|1|0"/></Tempos>
    <Meters><Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/></Meters>
  </TempoMap>
</Session>
""",
            encoding="utf-8",
        )
        d = SV.work() / "scan" / "SongAudio (DAW)"
        d.mkdir(parents=True, exist_ok=True)
        fs = [
            dict(
                id="rec-1", n=1, tool="deess", kind="sibilance", severity="medium", track="lead.wav",
                where="", applies="audio", problem="harsh s", fix="deess",
                run=["deess", str(lead_wav), "{out}/lead (deess).wav"],
            ),
            dict(
                id="rec-2", n=2, tool="breaths", kind="breath", severity="low", track="lead.wav",
                where="", applies="audio", problem="loud breaths", fix="breaths",
                run=["breaths", str(lead_wav), "{out}/lead (breaths).wav"],
            ),
        ]
        (d / "findings.json").write_text(json.dumps(dict(set=str(self.sess), notes=[], findings=fs)), encoding="utf-8")
        (d / "scan.json").write_text(json.dumps(dict(mode="ardour", set_mtime=self.sess.stat().st_mtime)), encoding="utf-8")

        def fake_hx(*args, **kwargs):
            in_p, out_p = Path(str(args[1])), Path(str(args[2]))
            samples, rate = sf.read(str(in_p), dtype="float32")
            sf.write(str(out_p), samples * 0.5, rate)
            return 0, f"wrote {out_p.name}"

        want_out = self.sess.parent / "Song (HypnoMix).ardour"
        buf = io.StringIO()
        with mock.patch.object(FIX, "hx", side_effect=fake_hx), \
             mock.patch.object(sys, "argv", ["hypnomix fix", str(d), "--approve", "rec-1,rec-2", "--out", str(want_out), "--stale-ok"]), \
             contextlib.redirect_stdout(buf):
            FIX.main()

        stdout = buf.getvalue()
        self.assertIn("check      structure OK; wired 1 repaired audio source(s) into Song (HypnoMix).ardour", stdout)
        self.assertNotIn("no new project was written", stdout)
        self.assertTrue(want_out.is_file())

        # Original recording is untouched (0.8), while wired copy chained both 0.5x passes -> 0.2.
        orig_samples, _ = sf.read(str(lead_wav), dtype="float32")
        self.assertAlmostEqual(float(orig_samples[0]), 0.8, places=4)
        wired_src = ET.parse(want_out).getroot().find("./Sources/Source[@id='10']")
        self.assertIsNotNone(wired_src)
        self.assertEqual(wired_src.get("name"), "lead (deess, breaths).wav")
        repaired_wav = audio_dir / wired_src.get("name")
        self.assertTrue(repaired_wav.is_file())
        rep_samples, _ = sf.read(str(repaired_wav), dtype="float32")
        self.assertAlmostEqual(float(rep_samples[0]), 0.2, places=4)


if __name__ == "__main__":
    unittest.main()
