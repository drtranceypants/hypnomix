"""The Release Gate runs its ten checks side by side in a few threads (hypnomix.ears.release_gate.GATE_THREADS). The
checks only read the track (and its cached analyses), so the report must be the same, bit for bit, as running them one
by one; an error must surface as it did one by one (the first check's, in check order); and each cached analysis is
worked out once even when several checks ask for it at the same moment."""
from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

import hypnomix.ears.release_gate as rg
from tests.test_audio_release_gate import synthesize_clean_musical_stems


def _report(path: Path, threads: int, **kw) -> str:
    with mock.patch.object(rg, "GATE_THREADS", threads):
        return json.dumps(rg.evaluate_audio_release_gate(str(path), **kw), sort_keys=True, default=repr)


class GateThreadsGiveTheSameReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._td = tempfile.TemporaryDirectory(prefix="test_release_gate_threads_")
        d = cls.d = Path(cls._td.name)
        sr = 44100
        mix, vocal, backing = synthesize_clean_musical_stems(sr=sr, duration_s=12.0, target_lufs=-13.0)
        rng = np.random.default_rng(5)
        bad = mix.copy()
        bad[int(3.0 * sr):int(4.6 * sr)] = 0.0                          # a mute (check 2)
        bad[int(5.0 * sr)] = 0.99                                       # a click (check 3)
        bad[int(8.0 * sr):] *= 2.2                                      # a jump into clipping (checks 3, 4, 5)
        t = np.arange(len(mix)) / sr
        warble = mix * (1.0 + 0.3 * np.sin(2 * np.pi * 28.0 * t))[:, None]  # compressor warble (check 7)
        flipped = mix.copy()
        flipped[:, 1] *= -1.0                                           # out of phase (check 8)
        cls.files = {}
        for name, data in (("mix", mix), ("vocal", vocal), ("backing", backing), ("bad", np.clip(bad, -1, 1)),
                           ("warble", warble), ("flipped", flipped), ("mono", mix[:, :1]),
                           ("short", mix[: int(0.3 * sr)]), ("six", np.tile(mix[: 3 * sr], (1, 3))),
                           ("noise", rng.standard_normal((5 * sr, 2)) * 0.1)):
            p = d / f"{name}.wav"
            sf.write(str(p), data, sr, subtype="FLOAT")
            cls.files[name] = p

    @classmethod
    def tearDownClass(cls) -> None:
        cls._td.cleanup()

    def test_threaded_and_one_by_one_reports_are_identical(self):
        f = self.files
        cases = [("mix", {}),
                 ("mix", dict(reference_path=f["mix"], vocal_stem_path=f["vocal"], backing_stem_path=f["backing"],
                              expected_duration_s=12.0)),
                 ("bad", dict(reference_path=f["mix"], profile="remix")),
                 ("warble", dict(reference_path=f["mix"])),
                 ("flipped", dict(profile="premaster")),
                 ("mono", {}), ("short", dict(profile="remix")), ("six", {}), ("noise", dict(profile="import")),
                 ("mix", dict(stubbed_plugins=["ACE EQ on Vocal Bus"]))]
        for name, kw in cases:
            with self.subTest(file=name, **{k: str(v) for k, v in kw.items()}):
                one = _report(f[name], 1, **kw)
                self.assertEqual(_report(f[name], 4, **kw), one)
                self.assertEqual(_report(f[name], 3, **kw), one)

    def test_the_checks_run_side_by_side(self):
        """Fails on the gate before 2.1.3's threads: every check ran on the caller's thread."""
        seen: set[int] = set()
        lock = threading.Lock()
        real = {n: getattr(rg, n) for n in dir(rg) if n.startswith("_check_")}

        def spy(fn):
            def run(*a, **k):
                with lock:
                    seen.add(threading.get_ident())
                time.sleep(0.05)                          # long enough that one thread can't take every check
                return fn(*a, **k)
            return run

        with mock.patch.object(rg, "GATE_THREADS", 4, create=True), \
                mock.patch.multiple(rg, **{n: spy(fn) for n, fn in real.items()}):
            report = rg.evaluate_audio_release_gate(str(self.files["mix"]))
        self.assertEqual([c["id"] for c in report["checks"]], list(range(1, 11)))
        self.assertGreater(len(seen), 1)
        self.assertNotIn(threading.get_ident(), seen)

    def test_an_error_is_the_first_checks_in_check_order(self):
        boom = {n: mock.Mock(side_effect=RuntimeError(n)) for n in
                ("_check_9_vocal_snr_and_anti_acapella", "_check_2_silence_and_automation_mutes")}
        for threads in (1, 4):
            with self.subTest(threads=threads), mock.patch.multiple(rg, GATE_THREADS=threads, **boom):
                with self.assertRaisesRegex(RuntimeError, "_check_2_"):
                    rg.evaluate_audio_release_gate(str(self.files["mix"]))

    def test_each_cached_analysis_is_worked_out_once_when_checks_ask_together(self):
        """Fails without the track's locks: threads that ask at the same moment each worked the analysis out."""
        data, sr = sf.read(str(self.files["mix"]), dtype="float32", always_2d=True)
        counts = {"mono": 0, "frames": 0, "kw": 0, "bands": 0}
        real = {"mono": rg._mono_of, "frames": rg._frame_ms, "kw": rg._Track._kweighted_subblocks,
                "bands": rg._band_frames_of}

        def counted(key):
            def run(*a, **k):
                counts[key] += 1
                time.sleep(0.05)                          # every thread arrives while the first is still working
                return real[key](*a, **k)
            return run

        track = rg._Track(data, sr)
        go = threading.Barrier(6)

        def ask():
            go.wait()
            track.mono
            track.frames_ms(0.4)
            track.kweighted_subblocks()
            rg._band_frames(track)

        with mock.patch.multiple(rg, _mono_of=counted("mono"), _frame_ms=counted("frames"),
                                 _band_frames_of=counted("bands")), \
                mock.patch.object(rg._Track, "_kweighted_subblocks",
                                  lambda self: counted("kw")(self)):
            threads = [threading.Thread(target=ask) for _ in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(counts, {"mono": 1, "frames": 1, "kw": 1, "bands": 1})


if __name__ == "__main__":
    unittest.main()
