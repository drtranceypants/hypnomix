"""Tests for live DAW import progress, Remote Support import_jobs diagnostics,
faster warped audio stretching (single stereo Rubber Band pass + R2 on <=4-core CPUs, stretched copies made ahead a
few at a time, no stretched copies for outside-loop filler), the Rosetta question asked once per process, and the
style sheets handed ready-made to a browser without color-mix() (Safari 15.6 on macOS 12)."""

import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw as DW
from hypnomix.app import remote_support as RS
from hypnomix.project import als2ardour as A

REPO = Path(__file__).resolve().parents[1]


class TestStretchSpeedup(unittest.TestCase):
    def test_stretch_engine_flag_auto_and_env(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HYPNOMIX_STRETCH_ENGINE", None)
            with mock.patch("os.cpu_count", return_value=4):
                self.assertEqual(A._stretch_engine_flag(), "-2")
            with mock.patch("os.cpu_count", return_value=2):
                self.assertEqual(A._stretch_engine_flag(), "-2")
            with mock.patch("os.cpu_count", return_value=8):
                self.assertEqual(A._stretch_engine_flag(), "-3")
        with mock.patch.dict(os.environ, {"HYPNOMIX_STRETCH_ENGINE": "3"}):
            with mock.patch("os.cpu_count", return_value=2):
                self.assertEqual(A._stretch_engine_flag(), "-3")
        with mock.patch.dict(os.environ, {"HYPNOMIX_STRETCH_ENGINE": "2"}):
            with mock.patch("os.cpu_count", return_value=16):
                self.assertEqual(A._stretch_engine_flag(), "-2")

    def test_stereo_warped_clip_stretches_in_single_call(self):
        calls = []

        def fake_stretch(y, sr, k):
            calls.append((y.shape, sr, round(k, 4)))
            return y

        with tempfile.TemporaryDirectory() as td:
            src_wav = Path(td) / "stereo.wav"
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            audio = np.zeros((4410, 2), dtype=np.float32)
            audio[:, 0] = 0.25
            audio[:, 1] = -0.25
            sf.write(str(src_wav), audio, 44100, subtype="FLOAT")

            seen_progress = []
            srcs = A.Sources(out_dir, 44100, [], progress=lambda **kw: seen_progress.append(kw))
            with mock.patch.object(A, "stretch", side_effect=fake_stretch):
                names, secs = srcs.add(src_wav, rate=0.85)
            self.assertEqual(len(names), 2)
            self.assertAlmostEqual(secs, 0.1, places=2)
            # Single stereo call instead of 2 per-channel calls
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], (4410, 2))
            self.assertTrue(any("Stretching stereo.wav" in p.get("detail", "") for p in seen_progress))


class TestImportProgressAndDiagnostics(unittest.TestCase):
    def setUp(self):
        with DW.IMPORT_LOCK:
            self._saved = dict(DW.IMPORT_JOBS)
            DW.IMPORT_JOBS.clear()

    def tearDown(self):
        with DW.IMPORT_LOCK:
            DW.IMPORT_JOBS.clear()
            DW.IMPORT_JOBS.update(self._saved)

    def test_import_status_idle_and_active_lookup(self):
        self.assertEqual(DW.import_status("")["state"], "idle")
        with DW.IMPORT_LOCK:
            DW.IMPORT_JOBS["abc123"] = dict(
                job="abc123", state="running", project="/tmp/Song.als", name="Song.als",
                out="/tmp/Song (HypnoMix)", mode="full", started=time.time() - 12,
                stage="tracks", step=3, total=10, detail="Track 3/10: Drums",
            )
        st = DW.import_status("")
        self.assertEqual(st["job"], "abc123")
        self.assertEqual(st["state"], "running")
        self.assertEqual(st["pct"], 30)
        self.assertEqual(st["detail"], "Track 3/10: Drums")
        self.assertGreaterEqual(st["elapsed_s"], 11)

        diag = RS.collect_diagnostics(engine=None)
        self.assertIn("import_jobs", diag)
        self.assertEqual(len(diag["import_jobs"]), 1)
        self.assertEqual(diag["import_jobs"][0]["detail"], "Track 3/10: Drums")

    def test_ui_has_persistent_import_progress_bar(self):
        app_js = (REPO / "hypnomix/app/daw/js/app.js").read_text(encoding="utf-8")
        app_css = (REPO / "hypnomix/app/daw/css/app.css").read_text(encoding="utf-8")
        self.assertIn("hxImportBar", app_js)
        self.assertIn("_watchImportJob", app_js)
        self.assertIn(".hx-import-prog", app_css)
        self.assertIn("hxImportSweep", app_css)


class VariableTempoWarpClipTests(unittest.TestCase):
    def test_trimmed_clip_in_variable_tempo_set_uses_exact_piecewise_offset_and_no_stretch(self):
        import xml.etree.ElementTree as ET
        # Multi-tempo project: 117 BPM (0..51), 87 BPM (51..115), 91 BPM (115..179)
        t_pts = [(0.0, 117.0), (51.0, 117.0), (51.0, 87.0), (115.0, 87.0), (115.0, 91.0), (179.0, 91.0)]
        tempo = A.Tempo(117.0, t_pts)
        # Full-song recording whose warp markers match the project's tempo map
        s51 = 51.0 * 60.0 / 117.0
        s115 = s51 + 64.0 * 60.0 / 87.0
        s179 = s115 + 64.0 * 60.0 / 91.0
        clip_xml = (
            '<AudioClip Id="1" Time="64.9942">'
            '<CurrentStart Value="64.9942"/><CurrentEnd Value="83"/>'
            '<Loop><LoopStart Value="96.9942"/><LoopEnd Value="115"/><StartRelative Value="0"/><LoopOn Value="false"/></Loop>'
            '<IsWarped Value="true"/>'
            '<WarpMarkers>'
            f'<WarpMarker Id="0" SecTime="0" BeatTime="0"/>'
            f'<WarpMarker Id="1" SecTime="{s51}" BeatTime="51"/>'
            f'<WarpMarker Id="2" SecTime="{s115}" BeatTime="115"/>'
            f'<WarpMarker Id="3" SecTime="{s179}" BeatTime="179"/>'
            '</WarpMarkers>'
            '</AudioClip>'
        )
        c = ET.fromstring(clip_xml)
        pieces, info = A.clip_pieces(c, tempo)
        self.assertEqual(len(pieces), 1)
        ts, length, src, cpos, cbeat = pieces[0]
        expected_src = s51 + (96.9942 - 51.0) * 60.0 / 87.0
        expected_ts = s51 + (64.9942 - 51.0) * 60.0 / 87.0
        self.assertAlmostEqual(src, expected_src, places=4)
        self.assertAlmostEqual(ts, expected_ts, places=4)
        self.assertEqual(info["kind"], "straight")
        self.assertAlmostEqual(info["rate"], 1.0, places=6)
        self.assertFalse(info["tempo_follow"])


class TestImportedSoloKeepsItsBusAudible(unittest.TestCase):
    """A REAPER/Logic/DAWproject import with a track soloed into a bus: the bus must carry the solo it is fed, or it
    loads silenced by that solo and the Master plays nothing."""

    def test_soloed_track_counts_on_the_bus_it_feeds(self):
        import xml.etree.ElementTree as ET
        from hypnomix.project import importer as I
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "src").mkdir()
            proj = dict(daw="reaper", source=str(Path(td) / "src" / "S.rpp"), name="S", bpm=120.0, tracks=[
                dict(name="Drums", kind="bus", key="B1"),
                dict(name="Kick", kind="audio", output="B1", solo=True, regions=[]),
                dict(name="Snare", kind="audio", output="B1", regions=[]),
                dict(name="Pad", kind="audio", regions=[]),
            ])
            f, _rep, _w = I.convert(proj, Path(td) / "out", 48000, log=lambda *a: None)
            got = {}
            for rt in ET.parse(f).getroot().iter("Route"):
                c = rt.find("./Controllable[@name='solo']")
                got[rt.get("name")] = (c.get("self-solo"), c.get("soloed-by-upstream"), c.get("soloed-by-downstream"))
        self.assertEqual(got["Kick"][0], "1")
        self.assertEqual(got["Drums"], ("0", "1", "0"))
        self.assertEqual(got["Snare"], ("0", "0", "0"))
        self.assertEqual(got["Pad"], ("0", "0", "0"))


class TestDamagedRecentListAndDroppedImportJob(unittest.TestCase):
    """daw.json with a recent entry whose time is not a number must not take the Start screen down or stop a session
    opening; an import thread whose job was dropped from the list meanwhile ends quietly."""

    def test_recent_sessions_and_remember_survive_a_bad_opened_at(self):
        import json
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            a = td / "A" / "A.ardour"
            b = td / "B" / "B.ardour"
            for f in (a, b):
                f.parent.mkdir()
                f.write_text("<Session/>", encoding="utf-8")
            (td / "home").mkdir()
            (td / "home" / "daw.json").write_text(json.dumps({"recent": [
                {"path": str(a), "opened_at": "yesterday"}, {"path": str(b), "opened_at": [1]}, {"path": ""}]}),
                encoding="utf-8")
            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(td / "home")}), \
                 mock.patch.object(DW, "default_sessions_dir", lambda: td / "none"), \
                 mock.patch.object(DW.ENGINE, "session", None):
                got = DW.recent_sessions(limit=10, budget_sec=0.2)
                self.assertEqual({e["name"] for e in got}, {"A", "B"})
                DW.remember(a)                              # opening a session rewrites the list
                saved = json.loads((td / "home" / "daw.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["last"], str(a))
                self.assertTrue(all(isinstance(e["opened_at"], float) for e in saved["recent"]))
        self.assertEqual(DW._opened_at(float("nan")), 0.0)
        self.assertEqual(DW._opened_at("1700000000.5"), 1700000000.5)

    def test_an_import_thread_whose_job_was_dropped_ends_quietly(self):
        from hypnomix.project import import_project
        started = []
        with tempfile.TemporaryDirectory() as td:
            als = Path(td) / "Song.als"
            als.write_bytes(b"")

            def convert(*a, **kw):
                with DW.IMPORT_LOCK:
                    DW.IMPORT_JOBS.clear()                   # given up on, then pushed out by newer imports
                started.append(True)
                return als, als, {}
            seen = []
            with mock.patch.object(import_project, "kind_of", lambda p: "als"), \
                 mock.patch.object(import_project, "convert", convert), \
                 mock.patch.object(DW.threading, "Thread",
                                   lambda target, **kw: types_ns(start=lambda: _run(target, seen))):
                with DW.IMPORT_LOCK:
                    saved = dict(DW.IMPORT_JOBS)
                    DW.IMPORT_JOBS.clear()
                try:
                    DW.import_start(als, out=Path(td) / "out")
                finally:
                    with DW.IMPORT_LOCK:
                        DW.IMPORT_JOBS.clear()
                        DW.IMPORT_JOBS.update(saved)
        self.assertEqual(started, [True])
        self.assertEqual(seen, [None])                      # the thread's work ended without an exception


def types_ns(**kw):
    import types
    return types.SimpleNamespace(**kw)


def _run(target, seen):
    try:
        target()
        seen.append(None)
    except Exception as e:                                  # what a thread would have printed and lost
        seen.append(e)


class TestRosettaAskedOncePerProcess(unittest.TestCase):
    """platform_key() is asked several times for every /api/daw/state the DAW view polls; on an Intel Mac each one
    started two sysctl processes. The answer cannot change while the app runs: it is asked once."""

    def setUp(self):
        from hypnomix.app import engine_addon as EA
        self.EA = EA
        saved = list(EA._ROSETTA_SEEN)
        EA._ROSETTA_SEEN.clear()
        self.addCleanup(lambda: EA._ROSETTA_SEEN.__setitem__(slice(None), saved))

    def _intel_mac(self, major=14):
        EA = self.EA
        return (mock.patch.object(EA.platform, "system", return_value="Darwin"),
                mock.patch.object(EA.platform, "machine", return_value="x86_64"),
                mock.patch.object(EA, "_macos_major", return_value=major))

    def test_sysctl_runs_for_the_first_question_only(self):
        EA = self.EA
        calls = []

        def fake_run(cmd, **kw):
            calls.append(list(cmd))
            return mock.Mock(returncode=0, stdout="0\n")

        a, b, c = self._intel_mac()
        with a, b, c, mock.patch.object(EA.subprocess, "run", side_effect=fake_run):
            keys = [EA.platform_key() for _ in range(7)]
            self.assertEqual(len(calls), 2)                 # sysctl.proc_translated and hw.optional.arm64, once each
            st = [EA.brief() for _ in range(3)]             # what /api/daw/state asks for on every poll
            self.assertEqual(len(calls), 2)
        self.assertEqual(set(keys), {"darwin-x86_64"})
        self.assertEqual(len(st), 3)
        self.assertEqual({c[1] for c in calls}, {"-in"})

    def test_a_replaced_probe_is_asked_again_and_the_plain_probe_is_never_cached(self):
        EA = self.EA
        a, b, c = self._intel_mac()
        with a, b, c:
            with mock.patch.object(EA.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="0\n")):
                self.assertEqual(EA.platform_key(), "darwin-x86_64")
            with mock.patch.object(EA, "_is_rosetta", return_value=True) as probe:
                self.assertEqual(EA.platform_key(), "darwin-arm64")      # Rosetta on Apple silicon, macOS 13+
                self.assertEqual(EA.platform_key(), "darwin-arm64")
                self.assertEqual(probe.call_count, 1)
            with mock.patch.object(EA.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="1\n")) as run:
                self.assertTrue(EA._is_rosetta())            # asked directly: always a fresh look
                self.assertTrue(EA._is_rosetta())
                self.assertEqual(run.call_count, 2)


def _doubling_stretch(calls=None, active=None, hold=0.0):
    """A stand-in for Rubber Band: every channel twice as long (so a result is told from its source)."""
    lock = threading.Lock()

    def fake(y, sr, k):
        if active is not None:
            with lock:
                active["now"] += 1
                active["most"] = max(active["most"], active["now"])
        try:
            if hold:
                time.sleep(hold)
            if calls is not None:
                with lock:
                    calls.append((tuple(y.shape), int(sr), round(float(k), 6)))
            return np.repeat(np.asarray(y, dtype=np.float32), 2, axis=0) * 0.5
        finally:
            if active is not None:
                with lock:
                    active["now"] -= 1
    return fake


def _tone_files(folder, count=4, sr=44100):
    """`count` short files, odd ones stereo, two of them sharing a name in different folders."""
    out = []
    for i in range(count):
        d = Path(folder) / f"take{i % 2}"
        d.mkdir(parents=True, exist_ok=True)
        f = d / ("same.wav" if i < 2 else f"part{i}.wav")
        n = 2205 + 100 * i
        y = (0.1 * (i + 1) * np.sin(2 * np.pi * 220 * np.arange(n) / sr)).astype(np.float32)
        sf.write(str(f), np.stack([y, -y], axis=1) if i % 2 else y, sr, subtype="FLOAT")
        out.append(f)
    return out


def _folder_audio(folder):
    return {f.name: sf.read(str(f), dtype="float32", always_2d=True)[0] for f in sorted(Path(folder).iterdir())}


class TestStretchedCopiesMadeAhead(unittest.TestCase):
    def test_workers_for_the_number_of_cores(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HYPNOMIX_STRETCH_WORKERS", None)
            for cores, want in ((None, 1), (1, 1), (2, 2), (4, 2), (6, 3), (8, 4), (10, 4), (64, 4)):
                with mock.patch("os.cpu_count", return_value=cores):
                    self.assertEqual(A._stretch_workers(), want, cores)
        with mock.patch.dict(os.environ, {"HYPNOMIX_STRETCH_WORKERS": "1"}), mock.patch("os.cpu_count", return_value=8):
            self.assertEqual(A._stretch_workers(), 1)
        with mock.patch.dict(os.environ, {"HYPNOMIX_STRETCH_WORKERS": "3"}), mock.patch("os.cpu_count", return_value=2):
            self.assertEqual(A._stretch_workers(), 3)
        with mock.patch.dict(os.environ, {"HYPNOMIX_STRETCH_WORKERS": "lots"}), mock.patch("os.cpu_count", return_value=2):
            self.assertEqual(A._stretch_workers(), 2)

    def test_made_two_at_a_time_and_the_session_files_come_out_the_same(self):
        with tempfile.TemporaryDirectory() as td:
            files = _tone_files(td)
            wanted = [(f, 0.8 + 0.05 * i) for i, f in enumerate(files)]
            ahead_dir, serial_dir = Path(td) / "ahead", Path(td) / "serial"
            ahead_dir.mkdir()
            serial_dir.mkdir()

            calls, active, seen = [], dict(now=0, most=0), []
            srcs = A.Sources(ahead_dir, 44100, [], progress=lambda **kw: seen.append(kw.get("detail", "")))
            with mock.patch.object(A, "stretch", side_effect=_doubling_stretch(calls, active, hold=0.05)):
                made = srcs.prestretch(wanted + wanted[:1], workers=2)      # a pair named twice is made once
                self.assertEqual(made, 4)
                self.assertEqual(len(calls), 4)
                self.assertEqual(active["most"], 2)                          # two Rubber Bands at once, never more
                parked = srcs._pre_dir
                self.assertEqual(len(list(parked.iterdir())), 4)
                got_ahead = [srcs.add(f, r) for f, r in wanted]
                self.assertEqual(len(calls), 4)                              # add() ran no stretch of its own
            self.assertEqual(list(parked.iterdir()), [])                     # each parked array is taken once
            srcs.close()
            self.assertFalse(parked.exists())
            self.assertEqual([d for d in seen if d.startswith("Stretching audio ")][-1][:21], "Stretching audio 4/4:")
            self.assertEqual(sum(d.startswith("Stretching audio ") for d in seen), 4)

            serial_calls = []
            plain = A.Sources(serial_dir, 44100, [])
            with mock.patch.object(A, "stretch", side_effect=_doubling_stretch(serial_calls)):
                got_serial = [plain.add(f, r) for f, r in wanted]
            self.assertEqual(sorted(calls), sorted(serial_calls))            # the same audio into the same calls
            self.assertEqual(got_ahead, got_serial)                          # the same names, in the same order
            self.assertEqual(got_ahead[0][0], ["same (x0.8000).wav"])
            self.assertEqual(got_ahead[1][0], ["same (x0.8500)%L.wav", "same (x0.8500)%R.wav"])
            a, b = _folder_audio(ahead_dir), _folder_audio(serial_dir)
            self.assertEqual(list(a), list(b))
            for name in a:
                self.assertTrue(np.array_equal(a[name], b[name]), name)

    def test_nothing_is_made_ahead_for_one_copy_or_one_worker(self):
        with tempfile.TemporaryDirectory() as td:
            files = _tone_files(td)
            calls = []
            srcs = A.Sources(Path(td), 44100, [])
            with mock.patch.object(A, "stretch", side_effect=_doubling_stretch(calls)):
                self.assertEqual(srcs.prestretch([(files[0], 0.9)], workers=4), 0)
                self.assertEqual(srcs.prestretch([(f, 0.9) for f in files], workers=1), 0)
                self.assertEqual(srcs.prestretch([(f, 1.0) for f in files], workers=4), 0)    # normal speed: no stretch
                self.assertEqual(srcs.prestretch([(Path(td) / "gone.wav", 0.9), (Path(td) / "gone2.wav", 0.9)],
                                                 workers=4), 0)
            self.assertEqual(calls, [])
            self.assertIsNone(srcs._pre_dir)

    def test_a_stretch_that_fails_ahead_is_told_by_add_without_running_it_again(self):
        with tempfile.TemporaryDirectory() as td:
            files = _tone_files(td, count=2)
            out = Path(td) / "out"
            out.mkdir()
            srcs = A.Sources(out, 44100, [])
            with mock.patch.object(A, "stretch", side_effect=A.StretchError("no room for Rubber Band")) as st:
                srcs.prestretch([(f, 0.9) for f in files], workers=2)
                self.assertEqual(st.call_count, 2)
                for f in files:
                    with self.assertRaises(A.StretchError) as cm:
                        srcs.add(f, 0.9)
                    self.assertIn("no room for Rubber Band", str(cm.exception))
                self.assertEqual(st.call_count, 2)
            self.assertEqual(list(out.iterdir()), [])                        # nothing half-written is left
            srcs.close()


def _warped_set(td, extra_tracks, loop=""):
    """tests/test_als2ardour's small set at one tempo throughout, plus `extra_tracks`."""
    from tests import test_als2ardour as T
    als = T.make_set(td, extra=extra_tracks)
    T._edit_set(als, lambda x: x.replace('Time="16" Value="90.0"', f'Time="16" Value="{T.BPM}"').replace(
        "<LiveSet>", "<LiveSet>" + loop, 1))
    return als


def _audiofiles(session_file):
    folder = Path(session_file).parent / "interchange" / Path(session_file).stem / "audiofiles"
    return _folder_audio(folder)


class TestImportStretchesAheadAndSkipsFiller(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.td, ignore_errors=True)
        t = np.arange(48000 * 6) / 48000
        for i, name in enumerate(("riff_a.wav", "riff_b.wav", "riff_c.wav", "comp_take_2.wav")):
            sf.write(str(self.td / name), (0.2 * np.sin(2 * np.pi * (180 + 40 * i) * t)).astype(np.float32), 48000,
                     subtype="FLOAT")

    def test_a_set_converted_with_four_workers_is_the_set_converted_one_by_one(self):
        from tests import test_als2ardour as T
        td = self.td
        slow, fast = ((0, 0), (8, 3.0)), ((0, 0), (8, 5.0))         # 0.375 and 0.625 s a beat: x0.75 and x1.25
        extra = (T._audio_track(70, "Riff A", T._clip(701, 0, 8, td / "riff_a.wav", warped=True, markers=slow, le=8),
                                700, out="AudioOut/Main")
                 + T._audio_track(71, "Riff B", T._clip(711, 0, 8, td / "riff_b.wav", warped=True, markers=fast, le=8)
                                  + T._clip(712, 8, 16, td / "riff_a.wav", warped=True, markers=slow, le=8),
                                  720, out="AudioOut/Main")
                 + T._audio_track(72, "Riff C", T._clip(721, 0, 8, td / "riff_c.wav", warped=True, markers=slow, le=8),
                                  740, out="AudioOut/Main"))
        als = _warped_set(td, extra)
        got = {}
        for workers in ("1", "4"):
            calls, details = [], []
            with mock.patch.dict(os.environ, {"HYPNOMIX_STRETCH_WORKERS": workers}), \
                 mock.patch.object(A, "stretch", side_effect=_doubling_stretch(calls)):
                f, _rep, w = A.convert(als, td / f"out{workers}", log=lambda *a: None,
                                       progress=lambda **kw: details.append(str(kw.get("detail") or "")))
            got[workers] = (sorted(calls), _audiofiles(f), details, w.report["warped"])
        one, four = got["1"], got["4"]
        self.assertEqual(len(one[0]), 3)                            # riff_a x0.75 (two clips, one copy), b, c
        self.assertEqual(one[0], four[0])
        self.assertEqual(list(one[1]), list(four[1]))
        for name in one[1]:
            self.assertTrue(np.array_equal(one[1][name], four[1][name]), name)
        self.assertIn("riff_a (x0.7500).wav", one[1])
        self.assertIn("riff_b (x1.2500).wav", one[1])
        self.assertEqual(one[3], four[3])
        self.assertFalse(any(d.startswith("Stretching audio ") for d in one[2]))
        self.assertEqual(sum(d.startswith("Stretching audio ") for d in four[2]), 3)
        self.assertTrue(any(d.startswith("Stretching audio 3/3: ") for d in four[2]))

    def test_outside_loop_takes_get_no_stretched_copy_of_their_own(self):
        from hypnomix.project import ardour
        from tests import test_als2ardour as T
        td = self.td
        slow = ((0, 0), (8, 3.0))                                   # x0.75 at 120 BPM
        main_clip = T._clip(801, 4, 12, td / "riff_a.wav", warped=True, markers=slow, le=8)
        take_own = T._clip(802, 4, 8, td / "comp_take_2.wav", warped=True, markers=slow, le=4)      # a file of its own
        take_same = T._clip(803, 4, 8, td / "riff_a.wav", warped=True, markers=slow, ls=2, le=6)    # the song's copy
        track = (f'<AudioTrack Id="88"><Name><EffectiveName Value="Adlibs"/></Name><Color Value="5"/>'
                 f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
                 f'<AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>{T._mixer(880)}'
                 f'<MainSequencer><ClipSlotList/><Sample><ArrangerAutomation><Events>{main_clip}</Events>'
                 f'</ArrangerAutomation></Sample></MainSequencer><DeviceChain><Devices/></DeviceChain></DeviceChain>'
                 f'<TakeLanes><TakeLanes><TakeLane Id="1"><Name Value="Take 2"/><ClipAutomation><Events>{take_own}'
                 f'{take_same}</Events></ClipAutomation></TakeLane></TakeLanes></TakeLanes></AudioTrack>')
        als = _warped_set(td, track)                                # the song loop is off: takes are placed all the same
        calls = []
        with mock.patch.object(A, "stretch", side_effect=_doubling_stretch(calls)):
            f, rep, w = A.convert(als, td / "out", log=lambda *a: None, post_loop_filler=True)
        self.assertEqual(len(calls), 1)                             # the song's riff_a x0.75, and nothing for the takes
        self.assertAlmostEqual(calls[0][2], 1 / 0.75, places=5)
        files = _audiofiles(f)
        self.assertIn("riff_a (x0.7500).wav", files)
        self.assertIn("comp_take_2.wav", files)
        self.assertFalse([n for n in files if n.startswith("comp_take_2 (x")])

        clips = {c.name.split(".")[0]: c for c in ardour.read(f).track("Adlibs").clips}
        self.assertEqual(set(clips), {"c801", "c802", "c803"})
        filler_s = 36 * 0.5                                         # 4 bars after the arrangement's end (beat 20)
        self.assertAlmostEqual(clips["c802"].start, filler_s, places=3)
        self.assertAlmostEqual(clips["c802"].length, 1.5, places=3)  # beats 0..4 of the take = its first 1.5 s
        self.assertGreaterEqual(clips["c803"].start, clips["c802"].start + clips["c802"].length - 1e-3)
        self.assertAlmostEqual(clips["c803"].length, 2.0, places=3)  # still warped: four beats, from the song's copy
        self.assertEqual(Path(clips["c802"].takes[0].path).name, "comp_take_2.wav")
        self.assertEqual(Path(clips["c803"].takes[0].path).name, "riff_a (x0.7500).wav")
        text = rep.read_text(encoding="utf-8")
        self.assertIn("1 warped outside-loop clip(s) play at the speed they were recorded", text)
        self.assertIn("Adlibs: 2 outside-loop clip(s) placed from bar 10", text)

    def test_a_looped_take_with_a_clip_envelope_keeps_its_audio_and_its_envelope_at_recorded_speed(self):
        import xml.etree.ElementTree as ET
        tempo = A.Tempo(120.0, [])
        env = ('<ClipEnvelope Id="0"><EnvelopeTarget><PointeeId Value="1"/></EnvelopeTarget><Automation><Events>'
               '<FloatEvent Id="0" Time="-63072000" Value="1"/><FloatEvent Id="1" Time="4" Value="0.5"/></Events>'
               '</Automation></ClipEnvelope>')
        clip = ET.fromstring(
            '<AudioClip Id="1" Time="40"><CurrentStart Value="40"/><CurrentEnd Value="50"/>'
            '<Loop><LoopStart Value="2"/><LoopEnd Value="6"/><StartRelative Value="1"/><LoopOn Value="true"/></Loop>'
            f'<Envelopes><Envelopes>{env}</Envelopes></Envelopes><IsWarped Value="true"/><WarpMarkers>'
            '<WarpMarker Id="0" SecTime="0" BeatTime="0"/><WarpMarker Id="1" SecTime="3" BeatTime="8"/>'
            '</WarpMarkers><SampleRef><FileRef><Path Value="/nowhere/x.wav"/></FileRef></SampleRef></AudioClip>')
        before, info = A.clip_pieces(clip, tempo)
        self.assertAlmostEqual(info["rate"], 0.75, places=6)
        w = A.Writer.__new__(A.Writer)
        w.tempo = tempo
        played = w._filler_at_recorded_speed(clip, Path("/nowhere"), set())
        # ten beats: 3 to the loop's end, then 4 + 3 of the loop again = 10 beats x 0.375 s
        self.assertAlmostEqual(played, 3.75, places=6)
        self.assertEqual(clip.find("./IsWarped").get("Value"), "false")
        self.assertAlmostEqual(float(clip.find("./Loop/LoopStart").get("Value")), 0.75, places=6)
        self.assertAlmostEqual(float(clip.find("./Loop/LoopEnd").get("Value")), 2.25, places=6)
        self.assertAlmostEqual(float(clip.find("./Loop/StartRelative").get("Value")), 0.375, places=6)
        times = [float(e.get("Time")) for e in clip.iter("FloatEvent")]
        self.assertEqual(times[0], -63072000.0)                     # Live's "before the song" point stays
        self.assertAlmostEqual(times[1], 1.5, places=6)
        clip.find("./CurrentEnd").set("Value", str(40 + played / 0.5))
        after, info2 = A.clip_pieces(clip, tempo)
        self.assertEqual(info2["rate"], 1.0)
        self.assertEqual(len(after), len(before))                   # the same passes of the loop
        for (_, _, src0, _, _), (_, length1, src1, _, _), (_, length0, _, _, _) in zip(before, after, before):
            self.assertAlmostEqual(src1, src0, places=6)            # from the same place in the file
            self.assertAlmostEqual(length1, length0 * 0.75, places=6)

        # the same speed as a clip of the song itself: the copy is made anyway, so the take stays warped
        again = ET.fromstring(ET.tostring(clip, encoding="unicode").replace(
            '<IsWarped Value="false"', '<IsWarped Value="true"'))
        again.find("./Loop/LoopStart").set("Value", "2")
        again.find("./Loop/LoopEnd").set("Value", "6")
        again.find("./Loop/StartRelative").set("Value", "1")
        again.find("./CurrentEnd").set("Value", "50")
        key = A.Sources._key(Path("/nowhere/x.wav"), A.clip_pieces(again, tempo)[1]["rate"])
        self.assertIsNone(w._filler_at_recorded_speed(again, Path("/nowhere"), {key}))
        self.assertEqual(again.find("./IsWarped").get("Value"), "true")


def _reference_strip(css):
    """HX_stripColorMix of hypnomix/app/daw/index.html, line for line (the page's script is the reference)."""
    fn = "color-mix("
    if fn not in css:
        return css
    import re
    css = re.sub(r"/\*[\s\S]*?\*/", "", css)
    out, start, depth, q, i, n = "", 0, 0, "", 0, len(css)
    while i < n:
        c = css[i]
        if q:
            if c == "\\":
                i += 1
            elif c == q:
                q = ""
        elif c in "\"'":
            q = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth = depth - 1 if depth else 0
        elif depth:
            pass
        elif c == "{":
            out += css[start:i + 1]
            start = i + 1
        elif c in ";}":
            d = css[start:i]
            if fn not in d:
                out += d + c
            elif c == "}":
                out += c
            start = i + 1
        i += 1
    return out + css[start:]


SAFARI_15 = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
             "Version/15.6.1 Safari/605.1.15")
SAFARI_17 = SAFARI_15.replace("Version/15.6.1", "Version/17.6")
APP_WINDOW = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)"
CHROME_NEW = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/126.0.0.0 Safari/537.36")
SHEET = (b"/* color-mix( in a comment */\n"
         b".a{background:#123;background:color-mix(in srgb,var(--x) 40%,transparent);color:red}\n"
         b"@supports (background: color-mix(in srgb, red 50%, blue)){.b{border-color:color-mix(in srgb,red,blue);"
         b"top:0}}\n.c:hover{color:blue}\n")


class TestStyleSheetsForABrowserWithoutColorMix(unittest.TestCase):
    def setUp(self):
        with DW._NO_MIX_LOCK:
            saved = dict(DW._NO_MIX_CACHE), list(DW._NO_MIX_LAST)
            DW._NO_MIX_CACHE.clear()
            DW._NO_MIX_LAST[:] = [None, None]

        def back():
            with DW._NO_MIX_LOCK:
                DW._NO_MIX_CACHE.clear()
                DW._NO_MIX_CACHE.update(saved[0])
                DW._NO_MIX_LAST[:] = saved[1]
        self.addCleanup(back)

    def test_the_same_result_as_the_pages_own_script(self):
        cases = [
            ".a{color:red;background:color-mix(in srgb,red,blue);top:0}",
            ".a{background:#111;background:color-mix(in srgb,var(--a) 20%,transparent)}",        # no last semicolon
            ".a{b:color-mix(in srgb,red,blue)}.b{c:d}",
            "/* x */.a{content:\"};{color-mix(\";top:1px}.b{c:color-mix(in srgb,a,b);d:e}",
            ".a{content:'it\\'s;}';x:color-mix(in srgb,a,b);y:\"\\\\\";z:1}",
            ".a{background:url(data:image/svg+xml;utf8,<svg>{};</svg>);b:color-mix(in srgb,a,b)}",
            "@media (min-width:1px){.a{b:color-mix(in srgb,a,b);c:d}.e{f:g}}",
            "@supports (color: color-mix(in srgb, red, blue)){.a{b:color-mix(in srgb,a,b);c:d}}",
            "@supports not (color: color-mix(in srgb, red, blue)){.a{c:d}}",
            ".a{--x:color-mix(in srgb,a,b);--y:{a;b}}.z{k:color-mix(in oklab,a 10%,b)!important;m:n}",
            ".a{b:c)};d:color-mix(in srgb,a,b);e:f}",                                           # a stray bracket
            ".a{b:\"unclosed;c:color-mix(in srgb,a,b)}",
            "/* open comment .a{b:color-mix(in srgb,a,b)}",
            "é{ü:color-mix(in srgb,a,b);\U0001f3b9:1}",
            SHEET.decode("utf-8"),
        ]
        for css in cases:
            got = DW._strip_color_mix(css)
            self.assertEqual(got, _reference_strip(css), css)
        self.assertEqual(DW._strip_color_mix(cases[0]), ".a{color:red;top:0}")
        self.assertEqual(DW._strip_color_mix(cases[1]), ".a{background:#111;}")
        self.assertEqual(DW._strip_color_mix(cases[7]), "@supports (color: color-mix(in srgb, red, blue)){.a{c:d}}")
        plain = "/* kept as written */ .a{color:red}"
        self.assertIs(DW._strip_color_mix(plain), plain)            # nothing to do: not even the comments go

    def test_the_real_style_sheets_match_the_pages_own_script_and_the_page_keeps_its_script(self):
        index = (REPO / "hypnomix/app/daw/index.html").read_text(encoding="utf-8")
        self.assertIn("window.HX_stripColorMix = strip;", index)    # still there for the <style> tags added later
        self.assertIn("css.indexOf(FN) < 0", index)                 # and it leaves a sheet without color-mix( alone
        seen = 0
        for f in sorted((REPO / "hypnomix/app/daw/css").glob("*.css")):
            css = f.read_text(encoding="utf-8")
            if "color-mix(" not in css:
                continue
            seen += 1
            self.assertEqual(DW._strip_color_mix(css), _reference_strip(css), f.name)
        self.assertGreater(seen, 0)

    def test_made_once_per_content_and_nothing_left_for_the_page_to_redo(self):
        with mock.patch.object(DW, "_strip_color_mix", wraps=DW._strip_color_mix) as strip:
            out = DW._css_without_color_mix(SHEET)
            self.assertIs(DW._css_without_color_mix(SHEET), out)                 # the same bytes object: no work
            self.assertIs(DW._css_without_color_mix(bytes(bytearray(SHEET))), out)   # the same content, by its hash
            self.assertEqual(strip.call_count, 1)
            other = DW._css_without_color_mix(SHEET + b".d{e:color-mix(in srgb,a,b)}")
            self.assertEqual(strip.call_count, 2)
        self.assertNotIn(b"color-mix(", out)                        # the page's script finds nothing and does nothing
        self.assertNotIn(b"color-mix(", other)
        self.assertIn(b".a{background:#123;color:red}", out)        # the solid fallback line is what is left
        self.assertIn(b"@supports (background: color-mi\\78(in srgb, red 50%, blue)){.b{top:0}}", out)
        self.assertIn(b".c:hover{color:blue}", out)
        plain = b".a{color:red}"
        self.assertIs(DW._css_without_color_mix(plain), plain)
        bad = b"\xff\xfe.a{b:color-mix(in srgb,a,b)}"               # not UTF-8: handed on as it is
        self.assertIs(DW._css_without_color_mix(bad), bad)

    def test_which_browsers_lack_color_mix(self):
        lacks = DW._ua_lacks_color_mix
        self.assertTrue(lacks(SAFARI_15))
        self.assertTrue(lacks(SAFARI_15.replace("Version/15.6.1", "Version/16.1")))
        self.assertFalse(lacks(SAFARI_15.replace("Version/15.6.1", "Version/16.2")))
        self.assertFalse(lacks(SAFARI_17))
        self.assertFalse(lacks(CHROME_NEW))
        self.assertTrue(lacks(CHROME_NEW.replace("Chrome/126", "Chrome/110")))
        self.assertFalse(lacks("Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:128.0) Gecko/20100101 Firefox/128.0"))
        self.assertTrue(lacks("Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:102.0) Gecko/20100101 Firefox/102.0"))
        self.assertTrue(lacks("Mozilla/5.0 (iPhone; CPU iPhone OS 15_6 like Mac OS X) AppleWebKit/605.1.15 "
                              "(KHTML, like Gecko) Mobile/15E148"))
        self.assertFalse(lacks("Mozilla/5.0 (iPad; CPU OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
                               "CriOS/126.0 Mobile/15E148 Safari/604.1"))
        self.assertTrue(lacks(APP_WINDOW.replace("10_15_7", "12_7_6")))     # a User-Agent that names macOS 12 itself
        self.assertFalse(lacks(""))
        self.assertFalse(lacks(None))
        self.assertFalse(lacks("curl/8.7.1"))
        # the app's own window: no Version/, and "10_15_7" on every macOS: this computer's macOS decides
        for local, want in (((12, 7), True), ((13, 0), True), ((13, 1), False), ((15, 5), False), (None, False)):
            with mock.patch.object(DW, "_local_macos_version", return_value=local):
                self.assertEqual(lacks(APP_WINDOW), want, local)

    def test_the_bundle_is_handed_ready_made_to_safari_15_only(self):
        with mock.patch.object(DW, "_daw_bundle", return_value=SHEET):
            def body(q=None, headers=None):
                code, data, ctype, _extra = DW.handle_get("/daw/css/bundle.css", q or {}, "tok", headers=headers)
                self.assertEqual((code, ctype), (200, DW.TYPES[".css"]))
                return data
            self.assertIs(body(headers={"User-Agent": CHROME_NEW}), SHEET)
            self.assertIs(body(headers={"User-Agent": SAFARI_17}), SHEET)
            for ua in (CHROME_NEW, SAFARI_15):
                extra = DW.handle_get("/daw/css/bundle.css", {}, "tok", headers={"User-Agent": ua})[3]
                self.assertEqual(extra, {"Cache-Control": "no-cache", "Vary": "User-Agent"}, ua)
            self.assertIs(body(), SHEET)                             # nothing known about the browser: as written
            old = body(headers={"User-Agent": SAFARI_15})
            self.assertNotIn(b"color-mix(", old)
            self.assertIn(b".a{background:#123;color:red}", old)
            self.assertIs(body(headers={"User-Agent": SAFARI_15}), old)
            self.assertIs(body(q={"noColorMix": "1"}, headers={"User-Agent": CHROME_NEW}), old)
            self.assertIs(body(q={"noColorMix": ["1"]}), old)
            self.assertIs(body(headers={"User-Agent": CHROME_NEW,
                                        "Referer": "http://127.0.0.1:8765/daw/?hxNoColorMix=1"}), old)
            with mock.patch.object(DW, "_local_macos_version", return_value=(12, 7)):
                self.assertIs(body(headers={"User-Agent": APP_WINDOW}), old)
            with mock.patch.object(DW, "_local_macos_version", return_value=(14, 6)):
                self.assertIs(body(headers={"User-Agent": APP_WINDOW}), SHEET)

    def test_single_style_sheets_too_and_other_files_never(self):
        raw = (REPO / "hypnomix/app/daw/css/app.css").read_bytes()
        self.assertIn(b"color-mix(", raw)
        got = DW.handle_get("/daw/css/app.css", {}, "tok", headers={"User-Agent": SAFARI_15})
        self.assertEqual(got[0], 200)
        self.assertNotIn(b"color-mix(", got[1])
        self.assertEqual(got[1], DW._strip_color_mix(raw.decode("utf-8")).replace(
            "color-mix(", "color-mi\\78(").encode("utf-8"))
        self.assertEqual(got[2], DW.static("css/app.css")[2])
        self.assertEqual(got[3].get("Vary"), "User-Agent")           # caches keep one copy per browser
        self.assertEqual(got[3].get("Cache-Control"), "no-cache")
        modern = DW.handle_get("/daw/css/app.css", {}, "tok", headers={"User-Agent": CHROME_NEW})
        self.assertEqual(modern[1], raw)
        self.assertEqual(modern[3].get("Vary"), "User-Agent")
        js = DW.handle_get("/daw/js/app.js", {"noColorMix": "1"}, "tok", headers={"User-Agent": SAFARI_15})
        self.assertEqual(js[1], (REPO / "hypnomix/app/daw/js/app.js").read_bytes())
        self.assertEqual(DW.handle_get("/daw/css/none.css", {}, "tok", headers={"User-Agent": SAFARI_15})[0], 404)

    def test_the_server_hands_its_headers_in_and_nothing_is_read_off_the_call_stack(self):
        import http.server
        import re

        class Handler(http.server.BaseHTTPRequestHandler):
            def __init__(self, ua):                                  # no socket: only what handle_get reads
                self.headers = {"User-Agent": ua}

            def without(self):
                return DW.handle_get("/daw/css/bundle.css", {}, "tok")

            def handed_in(self):
                return DW.handle_get("/daw/css/bundle.css", {}, "tok", headers=self.headers)

        with mock.patch.object(DW, "_daw_bundle", return_value=SHEET):
            # no headers handed in: nothing known about the browser, so as written (never looked up from a caller)
            self.assertIs(Handler(SAFARI_15).without()[1], SHEET)
            self.assertNotIn(b"color-mix(", Handler(SAFARI_15).handed_in()[1])
            self.assertIs(Handler(CHROME_NEW).handed_in()[1], SHEET)
            self.assertIs(DW.handle_get("/daw/css/bundle.css", {}, "tok")[1], SHEET)
        self.assertIsNone(DW._request_headers(None))
        self.assertIsNone(DW._request_headers("not headers"))
        h = {"User-Agent": "x"}
        self.assertIs(DW._request_headers(h), h)
        src = (REPO / "hypnomix/app/daw.py").read_text(encoding="utf-8")
        self.assertNotIn("_getframe", src)
        server = (REPO / "hypnomix/app/server.py").read_text(encoding="utf-8")
        calls = re.findall(r"DW\.handle_get\(([^)]*)\)", server)
        self.assertGreaterEqual(len(calls), 2)
        for args in calls:                                           # every DAW GET passes the request's headers
            self.assertIn("headers=self.headers", args, args)

    def _page(self, headers, q=None, bundle=True):
        from hypnomix.app import update as UP
        env = {} if bundle else {"HYPNOMIX_NO_BUNDLE": "1"}
        with mock.patch.dict(os.environ, env), mock.patch.object(UP, "current", return_value="9.9.9"):
            if bundle:
                os.environ.pop("HYPNOMIX_NO_BUNDLE", None)
            r = DW.handle_get("/daw/", q or {}, "tok", headers=headers)
        self.assertEqual(r[0], 200)
        return r[1].decode("utf-8")

    def test_the_page_tells_its_script_to_leave_ready_made_sheets_alone(self):
        import re
        old = self._page({"User-Agent": SAFARI_15})
        new = self._page({"User-Agent": CHROME_NEW})
        self.assertIn('<link data-hx-no-color-mix="1" rel="stylesheet" href="css/bundle.css">', old)
        self.assertIn("link.hasAttribute('data-hx-no-color-mix')", old)      # no second download of the bundle
        self.assertNotIn("data-hx-no-color-mix", new)                         # every other browser: as written
        self.assertIn('<link rel="stylesheet" href="css/bundle.css">', new)
        self.assertIn("data-hx-no-color-mix", self._page({"User-Agent": CHROME_NEW}, q={"hxNoColorMix": "1"}))
        # one link per sheet when the bundle is off: every css/ sheet is marked, and only those
        each = self._page({"User-Agent": SAFARI_15}, bundle=False)
        links = re.findall(r'<link[^>]*rel="stylesheet"[^>]*>', each)
        own = [l for l in links if 'href="css/' in l]
        self.assertGreater(len(own), 1)
        self.assertTrue(all('data-hx-no-color-mix="1"' in l for l in own), own)
        # the script reads as expected: if it ever changes, nothing is marked (it then fetches and finds nothing)
        self.assertIs(DW._mark_sheets_without_color_mix("<html>x</html>"), "<html>x</html>")


BIG_SHEET = SHEET + b"".join(b".r%d{color:color-mix(in srgb,red %d%%,blue);margin:%dpx}\n" % (i, i % 100, i)
                             for i in range(400))


class TestServerKeepsTheDawsVaryHeader(unittest.TestCase):
    """Caught live on v2.0.6: the DAW's style sheet says Vary: User-Agent (Safari 15 gets a different sheet); gzipping
    it replaced that with Vary: Accept-Encoding, so a cache could hand Safari 15 the modern sheet."""

    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer
        cls.td = tempfile.TemporaryDirectory()
        cls._old_home = os.environ.get("HYPNOMIX_APP_HOME")
        os.environ["HYPNOMIX_APP_HOME"] = cls.td.name
        from hypnomix.app import server as S
        cls.S = S
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        cls.port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(cls.port)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.td.cleanup()
        if cls._old_home is None:
            os.environ.pop("HYPNOMIX_APP_HOME", None)
        else:
            os.environ["HYPNOMIX_APP_HOME"] = cls._old_home

    def setUp(self):
        with DW._NO_MIX_LOCK:
            saved = dict(DW._NO_MIX_CACHE), list(DW._NO_MIX_LAST)
            DW._NO_MIX_CACHE.clear()
            DW._NO_MIX_LAST[:] = [None, None]

        def back():
            with DW._NO_MIX_LOCK:
                DW._NO_MIX_CACHE.clear()
                DW._NO_MIX_CACHE.update(saved[0])
                DW._NO_MIX_LAST[:] = saved[1]
        self.addCleanup(back)

    def get(self, path, headers):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            c.request("GET", path, headers=headers)
            r = c.getresponse()
            body = r.read()
            return r.status, [(k.lower(), v) for k, v in r.getheaders()], body
        finally:
            c.close()

    def test_merge_vary(self):
        mv = self.S.merge_vary
        self.assertEqual(mv("User-Agent", "Accept-Encoding"), "User-Agent, Accept-Encoding")
        self.assertEqual(mv("User-Agent, accept-encoding", "Accept-Encoding"), "User-Agent, accept-encoding")
        self.assertEqual(mv(None, "Accept-Encoding"), "Accept-Encoding")
        self.assertEqual(mv("", None), "")
        self.assertEqual(mv("*", "Accept-Encoding"), "*")
        self.assertEqual(mv(" Origin ,  ,User-Agent", "user-agent", "Accept-Encoding"),
                         "Origin, User-Agent, Accept-Encoding")

    def test_gzipped_style_sheet_keeps_user_agent_in_one_vary_header(self):
        import gzip
        with mock.patch.object(DW, "_daw_bundle", return_value=BIG_SHEET):
            for ua, want_mix in ((SAFARI_15, False), (CHROME_NEW, True)):
                code, headers, body = self.get("/daw/css/bundle.css",
                                               {"User-Agent": ua, "Accept-Encoding": "gzip"})
                self.assertEqual(code, 200, ua)
                h = dict(headers)
                self.assertEqual(h.get("content-encoding"), "gzip", ua)
                varies = [v for k, v in headers if k == "vary"]
                self.assertEqual(varies, ["User-Agent, Accept-Encoding"], ua)     # one header, both names
                self.assertEqual(b"color-mix(" in gzip.decompress(body), want_mix, ua)
                # the browser's copy is still good: the 304 says the same Vary
                code, headers304, _ = self.get("/daw/css/bundle.css", {"User-Agent": ua, "Accept-Encoding": "gzip",
                                                                       "If-None-Match": h["etag"]})
                self.assertEqual(code, 304, ua)
                self.assertEqual([v for k, v in headers304 if k == "vary"], ["User-Agent, Accept-Encoding"], ua)
            # not gzipped (no Accept-Encoding): the handler's User-Agent is still there, merged
            code, headers, body = self.get("/daw/css/bundle.css", {"User-Agent": SAFARI_15})
            self.assertEqual(code, 200)
            self.assertNotIn("content-encoding", dict(headers))
            self.assertEqual([v for k, v in headers if k == "vary"], ["User-Agent, Accept-Encoding"])
            self.assertNotIn(b"color-mix(", body)


class TestStemSeparationCancelAndTimeout(unittest.TestCase):
    """A hung stem split (Demucs on an older Intel Mac) never blocks the user: POST .../cancel stops it at once, and a
    safety time limit finishes it on its own. A late result never brings a stopped job back, and leaves no files."""

    def setUp(self):
        from hypnomix.app import daw_stems as DS
        self.DS = DS
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.src = Path(self.td.name) / "song.wav"
        sf.write(str(self.src), np.zeros((4410, 2), dtype=np.float32), 44100)
        self.release = threading.Event()
        self.started = threading.Event()
        self.addCleanup(self.release.set)

        def hung_model(src, dest, model="4stem"):
            self.started.set()
            self.release.wait(10.0)                                  # a model that hangs until told otherwise
            out = {}
            for name in ("Drums", "Bass", "Vocals", "Other"):
                p = Path(dest) / f"{name}.wav"
                sf.write(str(p), np.zeros((441, 2), dtype=np.float32), 44100)
                out[name] = p
            return out

        import types
        fake = types.ModuleType("hypnomix.ears.separate")
        fake.separate_to = hung_model
        import sys
        patcher = mock.patch.dict(sys.modules, {"hypnomix.ears.separate": fake})
        patcher.start()
        self.addCleanup(patcher.stop)
        import hypnomix.ears as ears_pkg
        had = hasattr(ears_pkg, "separate")
        old = getattr(ears_pkg, "separate", None)
        ears_pkg.separate = fake

        def restore():
            if had:
                ears_pkg.separate = old
            else:
                delattr(ears_pkg, "separate")
        self.addCleanup(restore)

    def _wait_finished(self, job_id, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            st = self.DS.get_job_status(job_id)
            if st and st["status"] not in ("queued", "running"):
                return st
            time.sleep(0.02)
        self.fail("job never finished")

    def _stems_dirs(self):
        root = Path(self.td.name) / "stems"
        return [p for p in root.iterdir()] if root.is_dir() else []

    def _wait_no_dirs(self, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end and self._stems_dirs():
            time.sleep(0.02)
        return self._stems_dirs()

    def test_cancel_route_stops_a_hung_job_at_once_and_a_late_result_leaves_nothing(self):
        code, job = self.DS.handle_post("/api/daw/separate-stems", {"path": str(self.src), "mode": "4stem"})
        self.assertEqual(code, 200)
        jid = job["job_id"]
        self.assertTrue(self.started.wait(5.0))
        self.assertEqual(self.DS.get_job_status(jid)["status"], "running")
        # routed through the DAW's POST handler, by both names
        code, snap = DW.handle_post("/api/daw/separate-stems/cancel", {"job_id": jid})
        self.assertEqual(code, 200)
        self.assertTrue(snap["cancel_applied"])
        self.assertEqual((snap["status"], snap["ok"], snap["cancelled"]), ("error", False, True))
        self.assertEqual(snap["error"], self.DS.CANCELLED_MESSAGE)
        self.assertEqual(snap["stems"], [])
        code, again = DW.handle_post("/api/daw/stems/cancel", {"job_id": jid})       # idempotent alias
        self.assertEqual(code, 200)
        self.assertFalse(again["cancel_applied"])
        self.release.set()                                           # the model finally returns
        end = time.time() + 5.0
        while time.time() < end and jid in self.DS._CANCEL_EVENTS:
            time.sleep(0.02)
        st = self.DS.get_job_status(jid)
        self.assertEqual((st["status"], st["cancelled"], st["stems"]), ("error", True, []))
        self.assertEqual(self._wait_no_dirs(), [])                  # its stems were removed, not left behind

    def test_cancel_route_errors(self):
        self.assertEqual(self.DS.handle_post("/api/daw/separate-stems/cancel", {})[0], 400)
        self.assertEqual(self.DS.handle_post("/api/daw/separate-stems/cancel", {"job_id": "nope"})[0], 404)
        self.assertEqual(self.DS.handle_post("/api/daw/stems/cancel", ["x"])[0], 400)
        self.assertIsNone(self.DS.cancel_job("nope"))

    def test_a_job_past_its_time_limit_ends_on_its_own(self):
        job = self.DS.start_separation_job(self.src, mode="4stem", timeout_s=1.0)
        self.assertEqual(job["timeout_s"], 1.0)
        st = self._wait_finished(job["job_id"], timeout=5.0)
        self.assertEqual((st["status"], st["ok"], st["timed_out"], st["cancelled"]), ("error", False, True, False))
        self.assertIn("longer than 1 seconds", st["error"])
        self.release.set()
        self.assertEqual(self._wait_no_dirs(), [])
        self.assertEqual(self.DS.get_job_status(job["job_id"])["timed_out"], True)   # never flipped back to done

    def test_a_finished_job_is_not_changed_by_cancel(self):
        self.release.set()
        job = self.DS.start_separation_job(self.src, mode="4stem", sync=True)
        self.assertEqual(job["status"], "done")
        snap = self.DS.cancel_job(job["job_id"])
        self.assertFalse(snap["cancel_applied"])
        self.assertEqual((snap["status"], len(snap["stems"])), ("done", 4))
        self.assertNotIn(job["job_id"], self.DS._CANCEL_EVENTS)

    def test_time_limit_setting(self):
        t = self.DS.separation_timeout_s
        with mock.patch.dict(os.environ, {"HYPNOMIX_STEMS_TIMEOUT_S": ""}):
            self.assertEqual(t(), self.DS.DEFAULT_TIMEOUT_S)
        with mock.patch.dict(os.environ, {"HYPNOMIX_STEMS_TIMEOUT_S": "120"}):
            self.assertEqual(t(), 120.0)
        with mock.patch.dict(os.environ, {"HYPNOMIX_STEMS_TIMEOUT_S": "junk"}):
            self.assertEqual(t(), self.DS.DEFAULT_TIMEOUT_S)
        self.assertEqual(t(0.01), self.DS.MIN_TIMEOUT_S)
        self.assertEqual(t(10 ** 9), self.DS.MAX_TIMEOUT_S)
        self.assertEqual(t(float("nan")), self.DS.DEFAULT_TIMEOUT_S)
        self.assertEqual(t(-5), self.DS.DEFAULT_TIMEOUT_S)

    def test_cancel_before_the_model_starts_makes_no_folder(self):
        ev = threading.Event()
        ev.set()
        res = self.DS.run_separation(self.src, mode="4stem", cancel_event=ev)
        self.assertEqual((res["status"], res["cancelled"]), ("error", True))
        self.assertFalse(self.started.is_set())
        self.assertEqual(self._stems_dirs(), [])


if __name__ == "__main__":
    unittest.main()
