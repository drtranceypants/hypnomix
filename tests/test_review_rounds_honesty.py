"""Honesty fixes for measured Review rounds and the local audio tools."""
from __future__ import annotations

import math
import sys
import tempfile
import tracemalloc
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hypnomix.app import daw_local_tools as DLT
from hypnomix.app import dawreview as DR
from hypnomix.app import dawreview_rounds as DRR


def _write_wav(path, data, sr):
    pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def _click_track(sr, secs, times):
    x = np.zeros(int(sr * secs), dtype=np.float32)
    rng = np.random.default_rng(1)
    for t in times:
        i = int(t * sr)
        x[i:i + 400] += (rng.standard_normal(400) * np.hanning(400) * 0.8).astype(np.float32)
    return x


def _old_onsets(path):
    """Reference copy of the previous whole-file implementation."""
    data, sr = DLT._read_wav_float(path)
    mono = np.mean(data, axis=1, dtype=np.float32)
    win_size, hop = 1024, 256
    win = np.hanning(win_size).astype(np.float32)
    n = 1 + (mono.size - win_size) // hop
    mags = np.empty((n, win_size // 2 + 1), dtype=np.float32)
    for i in range(n):
        spec = np.fft.rfft(mono[i * hop:i * hop + win_size] * win)
        mags[i] = np.log1p(np.float32(10.0) * np.abs(spec).astype(np.float32))
    flux = np.zeros(n, dtype=np.float32)
    flux[1:] = np.sum(np.maximum(np.float32(0.0), np.diff(mags, axis=0)), axis=1)
    mx = float(np.max(flux))
    thresh = max(float(np.median(flux)) + 1.4 * float(np.std(flux)), 0.12 * mx)
    gap = max(1, int(round(0.035 * sr / hop)))
    out, last = [], -gap
    for i in range(1, n - 1):
        if flux[i] >= thresh and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1] and i - last >= gap:
            ws = i * hop
            seg = np.abs(mono[ws:ws + win_size])
            pk = float(np.max(seg))
            hits = np.flatnonzero(seg >= 0.2 * pk)
            out.append(round(max(0.0, (ws + int(hits[0])) / float(sr)), 5))
            last = i
    return out


class ParseFlagsTests(unittest.TestCase):
    def test_negation_in_other_clause_does_not_hide_mud(self):
        flags = DRR.parse_listener_flags("The vocal is not buried anymore and the low end is muddy")
        self.assertIn("muddy_lowmid", flags)

    def test_near_negation_still_cancels(self):
        self.assertEqual(DRR.parse_listener_flags("not at all muddy"), [])
        self.assertEqual(DRR.parse_listener_flags("it is not muddy; fine"), [])

    def test_wider_negation_window_cancels(self):
        for txt in ("no longer sounding overly harsh",
                    "I don't think the vocals are harsh",
                    "I would not call this mix muddy"):
            self.assertEqual(DRR.parse_listener_flags(txt), [], txt)
        self.assertIn("muddy_lowmid", DRR.parse_listener_flags("the vocal is fine and the low end is muddy"))

    def test_far_negation_does_not_cancel(self):
        self.assertIn("harsh_presence", DRR.parse_listener_flags("no complaints about the drums really, harsh"))


class LocalToolsTests(unittest.TestCase):
    def test_iter_wav_blocks_readable_and_fallback_not_double_counted(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.wav"
            _write_wav(p, np.full(44100, 0.25, dtype=np.float32), 44100)
            sr, ch, n, gen = DLT._iter_wav_blocks(p, blocksize=1000)
            total = sum(b.shape[0] for b in gen)
            self.assertEqual((sr, ch, n, total), (44100, 1, 44100, 44100))
            clean = DLT.run_mix_check(p)
            # Force a mid-stream failure so the fallback runs after partial accumulation.
            import soundfile as sf
            real = sf.SoundFile.blocks
            def boom(self, *a, **k):
                it = real(self, *a, **k)
                yield next(it)
                raise RuntimeError("mid-stream failure")
            with mock.patch.object(sf.SoundFile, "blocks", boom):
                fb = DLT.run_mix_check(p)
            self.assertEqual(fb["rms_dbfs"], clean["rms_dbfs"])
            self.assertEqual(fb["peak_dbfs"], clean["peak_dbfs"])
            self.assertEqual(fb["duration_sec"], clean["duration_sec"])

    def test_streaming_onsets_match_old_implementation(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "clicks.wav"
            times = [0.5, 1.2, 2.0, 3.1, 4.4]
            _write_wav(p, _click_track(44100, 6.0, times), 44100)
            new = DLT.detect_audio_onsets(p)
            old = _old_onsets(p)
            self.assertEqual(len(new), len(old))
            self.assertGreaterEqual(len(new), 4)
            for a, b in zip(new, old):
                self.assertLessEqual(abs(a - b), 256 / 44100.0)

    def test_onsets_memory_bounded_for_ten_minutes(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "long.wav"
            sr = 44100
            with wave.open(str(p), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                chunk = _click_track(sr, 10.0, [1.0, 5.0])
                pcm = (chunk * 32767).astype("<i2").tobytes()
                for _ in range(60):
                    w.writeframes(pcm)
            tracemalloc.start()
            try:
                onsets = DLT.detect_audio_onsets(p)
                _cur, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            self.assertGreater(len(onsets), 100)
            self.assertLess(peak, 50 * 1024 * 1024)


class _Env:
    """Fake engine + review hooks around apply_all_iterative."""

    def __init__(self, scan_dir, fader_info, measures):
        self.fader = {"db": 0.0}
        self.fader_info = fader_info
        self.measures = list(measures)
        self.undone = []
        self.scan_dir = scan_dir
        self.i = 0

    def measure(self, *_a):
        m = self.measures[min(self.i, len(self.measures) - 1)]
        self.i += 1
        return m

    def tool(self, _eng, name, args=None, **_kw):
        if name == "tracks_list":
            return {"tracks": [{"id": "1", "name": "Master"}]}
        if name == "track_get_info":
            return self.fader_info(self.fader)
        if name == "track_set_fader_db":
            self.fader["db"] = float(args["db"])
        return {}

    def apply(self, _srv, body):
        return {"ok": True, "applied": [{"id": f, "strength": body.get("strength", 80)} for f in body["ids"]],
                "skipped": [], "errors": []}

    def undo(self, _srv, body):
        self.undone.extend(body.get("ids", []))
        return {"ok": True}

    def run(self, max_rounds=3):
        eng = mock.MagicMock()
        eng.connected.return_value = True
        findings = [{"id": "eq-1", "track": "Guitar", "fix": {"action": "cut", "hz": 280, "db": -4.0}, "handling": "written"}]
        with (
            mock.patch("hypnomix.app.dawreview._resolve_scan_dir", return_value=self.scan_dir),
            mock.patch("hypnomix.app.dawreview._engine", return_value=eng),
            mock.patch("hypnomix.app.dawreview._tool", side_effect=self.tool),
            mock.patch("hypnomix.app.dawreview.apply_live", side_effect=self.apply),
            mock.patch("hypnomix.app.dawreview.undo_live", side_effect=self.undo),
            mock.patch("hypnomix.workflow.review.load", return_value=({"findings": findings}, {}, None)),
        ):
            return DRR.apply_all_iterative(None, {"dir": str(self.scan_dir), "max_rounds": max_rounds}, measure_fn=self.measure)


_GOOD = {"ok": True, "metrics": {"integrated_lufs": -14.0, "true_peak_dbtp": -1.5, "crest_factor_db": 10.0, "stereo_correlation": 0.75}}
_HOT = {"ok": True, "metrics": {**_GOOD["metrics"], "true_peak_dbtp": -0.4}}
_BAD = {"ok": False, "error": "render failed"}


class UnmeasuredTests(unittest.TestCase):
    def test_unmeasured_round_reverts_and_is_not_ok(self):
        with tempfile.TemporaryDirectory() as td:
            env = _Env(Path(td), lambda f: {"fader": dict(f)}, [_GOOD, _BAD])
            res = env.run()
            self.assertFalse(res["ok"])
            self.assertEqual(env.undone, ["eq-1"])
            self.assertIn("put your mix back", res["error"])
            self.assertNotIn("measured round", res.get("summary", "").replace("Couldn't measure", ""))

    def test_unmeasured_round_three_also_undoes_master_trim(self):
        with tempfile.TemporaryDirectory() as td:
            env = _Env(Path(td), lambda f: {"fader": dict(f)}, [_GOOD, _HOT, _BAD])
            res = env.run()
            self.assertFalse(res["ok"])
            self.assertAlmostEqual(env.fader["db"], 0.0, places=2)
            self.assertNotIn("__master_trim__", DR.load_live_applied(Path(td)))


class MasterTrimLedgerTests(unittest.TestCase):
    def test_unreadable_fader_skips_trim(self):
        with tempfile.TemporaryDirectory() as td:
            env = _Env(Path(td), lambda f: {"id": "1"}, [_GOOD, _HOT, _GOOD])
            env.fader["db"] = -3.0
            res = env.run()
            self.assertTrue(res["ok"])
            self.assertEqual(env.fader["db"], -3.0)
            self.assertEqual(res["master_trim_db"], 0.0)
            self.assertIn("couldn't read the master fader", res["summary"])
            self.assertNotIn("__master_trim__", DR.load_live_applied(Path(td)))

    def test_rerun_undoes_delta_not_absolute_and_keeps_user_move(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            env = _Env(d, lambda f: {"fader": dict(f)}, [_GOOD, _HOT, _GOOD])
            res = env.run()
            trim = res["master_trim_db"]
            self.assertLess(trim, 0.0)
            led = DR.load_live_applied(d)["__master_trim__"]
            self.assertAlmostEqual(led["master_trim_delta_db"], trim, places=2)
            self.assertFalse(led.get("undo_ops"))
            # The user nudges the master after the run, then a rerun starts: their move must survive.
            env.fader["db"] = round(env.fader["db"] - 2.0, 2)
            moved = env.fader["db"]
            env.i = 0
            env.measures = [_GOOD, _GOOD, _GOOD]
            env.run()
            self.assertAlmostEqual(env.fader["db"], round(moved - trim, 2), places=2)

    def test_undo_all_moves_master_back_by_the_trim(self):
        import threading
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            env = _Env(d, lambda f: {"fader": dict(f)}, [_GOOD, _HOT, _GOOD])
            res = env.run()
            trim = res["master_trim_db"]
            self.assertLess(trim, 0.0)
            env.fader["db"] = round(env.fader["db"] + 1.0, 2)   # the user nudges the master afterwards
            before = env.fader["db"]
            eng = mock.MagicMock()
            eng.connected.return_value = True
            srv = mock.MagicMock()
            srv.DEC_LOCK = threading.Lock()
            with (
                mock.patch("hypnomix.app.dawreview._resolve_scan_dir", return_value=d),
                mock.patch("hypnomix.app.dawreview._engine", return_value=eng),
                mock.patch("hypnomix.app.dawreview._tool", side_effect=env.tool),
            ):
                out = DR.undo_live(srv, {"all": True})
            self.assertEqual(out["errors"], [])
            self.assertIn("__master_trim__", out["undone"])
            self.assertAlmostEqual(env.fader["db"], round(before - trim, 2), places=2)
            self.assertNotIn("__master_trim__", DR.load_live_applied(d))


def _raising_measure(env, n):
    """Measure function that raises on its n-th call (0-based)."""
    def fn(*_a):
        i = env.i
        env.i += 1
        if i == n:
            raise RuntimeError("render timed out")
        return env.measures[min(i, len(env.measures) - 1)]
    return fn


class _EnvRaise(_Env):
    def __init__(self, *a, raise_on=1, **k):
        super().__init__(*a, **k)
        self.measure = _raising_measure(self, raise_on)


class _EnvUndoErrors(_Env):
    def undo(self, _srv, body):
        self.undone.extend(body.get("ids", []))
        return {"ok": True, "undone": [], "errors": [{"id": i, "reason": "engine busy"} for i in body.get("ids", [])]}


class AbortHonestyTests(unittest.TestCase):
    def test_measure_raising_after_apply_reverts_and_reports(self):
        with tempfile.TemporaryDirectory() as td:
            env = _EnvRaise(Path(td), lambda f: {"fader": dict(f)}, [_GOOD, _GOOD], raise_on=1)
            res = env.run()
            self.assertFalse(res["ok"])
            self.assertEqual(res["verdict"], "unmeasured")
            self.assertEqual(env.undone, ["eq-1"])
            self.assertIn("put your mix back", res["error"])
            self.assertIn("render timed out", res["error"])

    def test_listener_raising_after_apply_reverts(self):
        with tempfile.TemporaryDirectory() as td:
            env = _Env(Path(td), lambda f: {"fader": dict(f)}, [_GOOD, _GOOD])

            def boom(*_a):
                raise RuntimeError("listener fell over")
            eng = mock.MagicMock()
            eng.connected.return_value = True
            findings = [{"id": "eq-1", "track": "Guitar", "fix": {"action": "cut", "hz": 280, "db": -4.0}, "handling": "written"}]
            with (
                mock.patch("hypnomix.app.dawreview._resolve_scan_dir", return_value=Path(td)),
                mock.patch("hypnomix.app.dawreview._engine", return_value=eng),
                mock.patch("hypnomix.app.dawreview._tool", side_effect=env.tool),
                mock.patch("hypnomix.app.dawreview.apply_live", side_effect=env.apply),
                mock.patch("hypnomix.app.dawreview.undo_live", side_effect=env.undo),
                mock.patch("hypnomix.workflow.review.load", return_value=({"findings": findings}, {}, None)),
            ):
                res = DRR.apply_all_iterative(None, {"dir": td, "max_rounds": 3}, measure_fn=env.measure, listener_fn=boom)
            self.assertFalse(res["ok"])
            self.assertEqual(env.undone, ["eq-1"])

    def test_first_measurement_failure_returns_error_without_reverting(self):
        with tempfile.TemporaryDirectory() as td:
            env = _EnvRaise(Path(td), lambda f: {"fader": dict(f)}, [_GOOD], raise_on=0)
            res = env.run()
            self.assertFalse(res["ok"])
            self.assertEqual(env.undone, [])
            self.assertIn("before changing anything", res["error"])

    def test_undo_errors_surface_and_are_not_called_a_full_revert(self):
        with tempfile.TemporaryDirectory() as td:
            env = _EnvUndoErrors(Path(td), lambda f: {"fader": dict(f)}, [_GOOD, _BAD])
            res = env.run()
            self.assertFalse(res["ok"])
            self.assertIn("may remain", res["error"])
            self.assertNotIn("put your mix back the way it was.", res["error"].replace("to put your mix back the way it was,", ""))
            self.assertEqual(res["reverted_ids"], [])

    def test_previous_trim_is_restored_on_abort(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            env = _Env(d, lambda f: {"fader": dict(f)}, [_GOOD, _HOT, _GOOD])
            env.run()
            trim_level = env.fader["db"]
            led_before = DR.load_live_applied(d)["__master_trim__"]
            self.assertLess(trim_level, 0.0)
            env.i = 0
            env.measures = [_GOOD, _BAD]
            res = env.run()
            self.assertFalse(res["ok"])
            self.assertAlmostEqual(env.fader["db"], trim_level, places=2)
            led_after = DR.load_live_applied(d)["__master_trim__"]
            self.assertEqual(led_after["master_trim_delta_db"], led_before["master_trim_delta_db"])

    def test_ledger_kept_when_previous_trim_undo_fails(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            env = _Env(d, lambda f: {"fader": dict(f)}, [_GOOD, _HOT, _GOOD])
            env.run()
            before = env.fader["db"]
            env.i = 0
            env.measures = [_GOOD, _GOOD, _GOOD]
            env.fader_info = lambda f: {"id": "1"}        # fader can't be read, so the undo returns False
            env.run()
            self.assertIn("__master_trim__", DR.load_live_applied(d))
            self.assertEqual(env.fader["db"], before)


class RoundsFrontEndStaticTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw" / "js"

    def test_assistant_does_not_say_nothing_changed_when_changes_remain(self):
        src = (self.ROOT / "assistant.js").read_text(encoding="utf-8")
        self.assertIn("/may (or may not|remain)/", src)

    def test_review_never_falls_back_on_message_text(self):
        src = (self.ROOT / "review.js").read_text(encoding="utf-8")
        self.assertNotIn("not found|unsupported", src)
        self.assertIn("noFallback", src)


if __name__ == "__main__":
    unittest.main()
