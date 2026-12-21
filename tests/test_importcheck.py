"""hypnomix importcheck: the measuring half (no engine needed), the plug-in switch-off copy and the stem matching."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from tests import _isolate  # noqa: F401
from hypnomix.project import importcheck as IC

SR = 44100


def music(seconds=40, seed=1):
    rng = np.random.default_rng(seed)
    n = seconds * SR
    t = np.arange(n) / SR
    env = 0.3 + 0.25 * np.sin(2 * np.pi * t / 7.0) ** 2             # a slow swell, so loudness changes over time
    y = env * (rng.standard_normal(n) * 0.2 + 0.3 * np.sin(2 * np.pi * 220 * t) + 0.2 * np.sin(2 * np.pi * 1760 * t))
    return np.stack([y, 0.9 * y], axis=1)


class Measuring(unittest.TestCase):
    def test_the_same_audio_scores_zero(self):
        y = music()
        r = IC.compare(y, y.copy(), SR)
        self.assertLess(r["score"], 0.2)
        self.assertEqual(r["lufs_diff"], 0.0)
        self.assertAlmostEqual(r["offset_ms"], 0.0, delta=0.2)

    def test_a_quieter_copy_shows_its_loudness_difference(self):
        y = music()
        r = IC.compare(y, y * 10 ** (-6 / 20), SR)
        self.assertAlmostEqual(r["lufs_diff"], -6.0, delta=0.2)
        self.assertLess(r["score_matched"], 0.5)           # same sound, only quieter
        self.assertGreater(r["score"], 5.5)

    def test_a_late_copy_is_found_and_lined_up(self):
        y = music()
        k = int(0.120 * SR)
        late = np.concatenate([np.zeros((k, 2)), y])[:len(y)]
        r = IC.compare(y, late, SR)
        self.assertAlmostEqual(r["offset_ms"], 120.0, delta=1.0)
        self.assertLess(r["score"], 1.0)                           # lined up first, then the same sound
        self.assertLess(r["offset_spread_ms"], 2.0)                # and the stretches agree, so it is a real delay

    def test_offset_works_on_a_short_window_too(self):
        y = music(30)
        k = int(0.030 * SR)
        late = np.concatenate([np.zeros((k, 2)), y])[:len(y)]
        self.assertAlmostEqual(IC.offset_ms(y, late, SR), 30.0, delta=0.5)

    def test_a_dull_copy_shows_in_the_high_bands(self):
        from scipy.signal import butter, sosfilt
        y = music()
        dull = sosfilt(butter(4, 1000, output="sos", fs=SR), y, axis=0)
        r = IC.compare(y, dull, SR)
        hi = r["band_diff_db"]["4032"]
        self.assertLess(hi, -6.0)
        self.assertGreater(r["band_mean_abs_db_matched"], 2.0)

    def test_track_figures(self):
        y = music()
        r = IC.compare_track(y, y * 10 ** (-3 / 20), SR)
        self.assertAlmostEqual(r["rms_diff_db"], -3.0, delta=0.1)
        self.assertGreater(r["waveform_corr"], 0.99)
        r = IC.compare_track(y, np.zeros_like(y), SR)
        self.assertTrue(r["silent_test"])


class Names(unittest.TestCase):
    def test_stems_are_matched_by_name_ignoring_the_export_prefix(self):
        with tempfile.TemporaryDirectory() as d:
            for n in ("TMBstem 6-5-Audio 1.wav", "TMBstem 16-5-Audio 1.wav", "TMBstem 1-Group.wav"):
                (Path(d) / n).write_bytes(b"")
            tracks = [dict(id="1", name="6-5-Audio 1"), dict(id="2", name="16-5-Audio 1"),
                      dict(id="3", name="1-Group"), dict(id="4", name="9-Nothing")]
            m = IC.match_stems(tracks, d)
        self.assertEqual({k: v.name for k, v in m.items()},
                         {"1": "TMBstem 6-5-Audio 1.wav", "2": "TMBstem 16-5-Audio 1.wav", "3": "TMBstem 1-Group.wav"})


SESSION = ('<Session><Routes>'
           '<Route id="1" name="Master"><Processor name="Amp" active="1" type="amp"/>'
           '<Processor name="Mastering Plug" active="1" type="audiounit"/></Route>'
           '<Route id="2" name="Vocal"><Processor name="ACE Compressor (stereo)" active="1" type="lv2"/>'
           '<Processor name="HypnoMix Reverb" active="1" type="lv2"/></Route>'
           '</Routes></Session>')


class Bypass(unittest.TestCase):
    def snap(self, spec):
        with tempfile.TemporaryDirectory() as d:
            s = Path(d) / "song"
            s.mkdir()
            (s / "song.ardour").write_text(SESSION, encoding="utf-8")
            name = IC.bypass_snapshot(s, spec)
            self.assertEqual((s / "song.ardour").read_text(encoding="utf-8"), SESSION)          # the session itself is untouched
            return (s / (name + ".ardour")).read_text(encoding="utf-8")

    def test_third_party_only(self):
        t = self.snap("third-party")
        self.assertIn('name="Mastering Plug" active="0"', t)
        self.assertIn('name="ACE Compressor (stereo)" active="1"', t)

    def test_by_name_and_route(self):
        t = self.snap(["name:reverb"])
        self.assertIn('name="HypnoMix Reverb" active="0"', t)
        self.assertIn('name="ACE Compressor (stereo)" active="1"', t)
        t = self.snap(["route:vocal"])
        self.assertIn('name="ACE Compressor (stereo)" active="0"', t)
        self.assertIn('name="Mastering Plug" active="1"', t)
        self.assertIn('name="Amp" active="1"', t)                               # not a plug-in: left on

    def test_unknown_is_refused(self):
        with self.assertRaises(SystemExit):
            self.snap("everything")


class AutomatedKnobs(unittest.TestCase):
    """A device parameter that has an automation lane plays the lane in Live, not its knob."""

    def track(self):
        import xml.etree.ElementTree as ET
        return ET.fromstring(
            '<MainTrack><DeviceChain><DeviceChain><Devices><Reverb>'
            '<On><Manual Value="true"/><AutomationTarget Id="1"/></On>'
            '<MixDirect><Manual Value="0.48"/><AutomationTarget Id="7"/></MixDirect>'
            '<DecayTime><Manual Value="6000"/><AutomationTarget Id="8"/></DecayTime>'
            '</Reverb></Devices></DeviceChain></DeviceChain></MainTrack>')

    def test_the_knob_becomes_the_lanes_average(self):
        from hypnomix.project import als2ardour as A
        t = self.track()
        A.settle_automated_parameters(t, {"7": [(0.0, 0.0), (10.0, 0.0), (10.0, 0.4), (20.0, 0.4)],
                                          "1": [(0.0, 0.0), (4.0, 1.0)]})
        d = t.find(".//Reverb")
        self.assertAlmostEqual(float(d.find("./MixDirect/Manual").get("Value")), 0.2, places=6)
        self.assertEqual(d.find("./DecayTime/Manual").get("Value"), "6000")          # no lane: untouched
        self.assertEqual(d.find("./On/Manual").get("Value"), "true")                 # on/off is never averaged

    def test_the_way_back_keeps_the_knob(self):
        import os
        from unittest import mock
        from hypnomix.project import als2ardour as A
        t = self.track()
        with mock.patch.dict(os.environ, {"HYPNOMIX_IMPORT_KNOBS": "1"}):
            A.settle_automated_parameters(t, {"7": [(0.0, 0.0), (10.0, 0.0)]})
        self.assertEqual(t.find(".//MixDirect/Manual").get("Value"), "0.48")

    def test_mean_of_a_lane(self):
        from hypnomix.project import als2ardour as A
        self.assertAlmostEqual(A.mean_of_points([(0, 0.0), (10, 1.0)]), 0.5)
        self.assertEqual(A.mean_of_points([(0, 0.3)]), 0.3)
        self.assertIsNone(A.mean_of_points([]))


class ReverbReturnLevel(unittest.TestCase):
    def dev(self):
        import xml.etree.ElementTree as ET
        return ET.fromstring('<Reverb><On><Manual Value="true"/></On><DecayTime><Manual Value="3000"/></DecayTime>'
                             '<MixDirect><Manual Value="1"/></MixDirect></Reverb>')

    def test_a_return_reverb_gets_the_measured_trim(self):
        from unittest import mock
        from hypnomix.project import als_devices as AD
        self.assertEqual(AD.REVERB_RETURN_TRIM_DB, -7.0)     # measured against Live's own export (+7.3 dB untrimmed, +0.2 after)
        plans, summary, notes = AD.reverb(self.dev(), is_return=True)
        self.assertEqual([p.name for p in plans], ["HypnoMix Reverb", "Hypnomix Utility"])
        self.assertEqual(plans[0].values["Dry/Wet"], 100.0)
        self.assertEqual(plans[1].values["Gain"], -7.0)
        with mock.patch.dict("os.environ", {"HYPNOMIX_IMPORT_REVERB_TRIM": "0"}):
            plans_off, _, _ = AD.reverb(self.dev(), is_return=True)
            self.assertEqual([p.name for p in plans_off], ["HypnoMix Reverb"])

    def test_an_inline_reverb_has_none_and_the_way_back_works(self):
        import os
        from unittest import mock
        from hypnomix.project import als_devices as AD
        self.assertEqual([p.name for p in AD.reverb(self.dev(), is_return=False)[0]], ["HypnoMix Reverb"])
        with mock.patch.dict(os.environ, {"HYPNOMIX_IMPORT_REVERB_TRIM": "0"}):
            self.assertEqual([p.name for p in AD.reverb(self.dev(), is_return=True)[0]], ["HypnoMix Reverb"])


@_isolate.POSIX_ONLY
class EngineStartGivesUp(unittest.TestCase):
    """The private engine start must end on its own: an engine that runs but never says READY used to be waited on
    forever (a plain read of its output), and one that printed ERROR was left running."""

    def setUp(self):
        import os
        from hypnomix.core import tmp as TMP
        self.root = Path(TMP.make("work"))
        self.pidfile = self.root / "engine.pid"
        old_env, old_limit = os.environ.get("HYPNOMIX_ENGINE"), IC.READY_LIMIT_SEC if hasattr(IC, "READY_LIMIT_SEC") else None
        IC.READY_LIMIT_SEC = 1.5
        self.addCleanup(self._restore, old_env, old_limit)

    def _restore(self, old_env, old_limit):
        import os
        import shutil
        import signal
        if old_env is None:
            os.environ.pop("HYPNOMIX_ENGINE", None)
        else:
            os.environ["HYPNOMIX_ENGINE"] = old_env
        if old_limit is None:
            del IC.READY_LIMIT_SEC
        else:
            IC.READY_LIMIT_SEC = old_limit
        if self.pidfile.exists():                       # never leave a fake engine behind, even when a test fails
            try:
                os.kill(int(self.pidfile.read_text(encoding="utf-8").strip()), signal.SIGKILL)
            except (OSError, ValueError):
                pass
        shutil.rmtree(self.root, ignore_errors=True)

    def _fake_engine(self, says):
        import os
        exe = self.root / "fake-engine"
        exe.write_text(f'#!/bin/sh\necho $$ > "{self.pidfile}"\n{says}exec sleep 60\n', encoding="utf-8")
        exe.chmod(0o755)
        os.environ["HYPNOMIX_ENGINE"] = str(exe)

    def _start(self):
        import threading
        out = {}

        def go():
            try:
                out["engine"] = IC.Engine(self.root / "Song", self.root / "home", port=5419)
            except BaseException as e:                  # SystemExit is how importcheck reports it
                out["error"] = e
        t = threading.Thread(target=go, daemon=True)
        t.start()
        t.join(20)
        self.assertFalse(t.is_alive(), "the engine start was still waiting after 20 s (it never gives up)")
        return out

    def _engine_pid_is_gone(self):
        import os
        pid = int(self.pidfile.read_text(encoding="utf-8").strip())
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False

    def test_a_running_but_silent_engine_is_given_up_and_stopped(self):
        self._fake_engine("")
        out = self._start()
        self.assertIsInstance(out.get("error"), SystemExit)
        self.assertIn("still not ready", str(out["error"]))
        self.assertTrue(self._engine_pid_is_gone(), "the silent engine was left running")

    def test_an_engine_that_says_error_is_stopped_and_its_words_kept(self):
        self._fake_engine('echo "HYPNOMIX-ENGINE ERROR the session file is damaged"\n')
        out = self._start()
        self.assertIsInstance(out.get("error"), SystemExit)
        self.assertIn("the session file is damaged", str(out["error"]))
        self.assertTrue(self._engine_pid_is_gone(), "the engine that said ERROR was left running")

    def test_a_byte_that_is_not_utf8_before_ready_does_not_stop_the_start(self):
        # a Latin-1 plug-in name in the engine's log: the reader must keep going and READY must still be seen
        self._fake_engine("printf 'loading caf\\351 plug-in\\n'\necho \"HYPNOMIX-ENGINE READY rate=48000\"\n")
        from unittest import mock
        calls = []

        def fake_rpc(engine, method, params=None):
            calls.append(method)
            return {}
        with mock.patch.object(IC.Engine, "rpc", fake_rpc):
            out = self._start()
        eng = out.get("engine")
        self.assertIsNotNone(eng, f"the engine start failed: {out.get('error')!r}")
        try:
            self.assertEqual(eng.rate, 48000)
            self.assertEqual(calls, ["initialize"])
        finally:
            eng.close()
        eng.close()                                     # closing twice must be quiet

    def test_a_failed_initialize_stops_the_engine_it_started(self):
        self._fake_engine("echo \"HYPNOMIX-ENGINE READY rate=44100\"\n")
        from unittest import mock

        def broken_rpc(engine, method, params=None):
            raise RuntimeError("the engine said no")
        with mock.patch.object(IC.Engine, "rpc", broken_rpc):
            out = self._start()
        self.assertIsInstance(out.get("error"), RuntimeError)
        self.assertTrue(self._engine_pid_is_gone(), "the engine was left running after initialize failed")


if __name__ == "__main__":
    unittest.main()
