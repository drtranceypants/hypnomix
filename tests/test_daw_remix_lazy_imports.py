"""GET /api/daw/remix/status runs on every DAW page load: importing daw_remix and answering it must not pull in
scipy / librosa (about 1 s cold, ~3 s while the first page load's other requests compete). The harmony helpers
load on first use instead."""

import subprocess
import sys
import unittest

CHECK = r"""
import sys
from hypnomix.app import daw_remix as DR
DR.get_remix_status()
heavy = sorted(m for m in ("scipy.signal", "librosa", "pyloudnorm") if m in sys.modules)
print("HEAVY=" + ",".join(heavy))
print("DH_OK=" + str(hasattr(DR.DH, "quantize_midi_to_scale")))
"""


class RemixStatusStaysLight(unittest.TestCase):
    def test_status_does_not_import_scipy_and_harmony_still_loads_on_use(self):
        out = subprocess.run([sys.executable, "-c", CHECK], capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        lines = dict(l.split("=", 1) for l in out.stdout.splitlines() if "=" in l)
        self.assertEqual(lines.get("HEAVY"), "", "remix status imported heavy modules: " + lines.get("HEAVY", "?"))
        self.assertEqual(lines.get("DH_OK"), "True", "daw_harmonic should still load on first use")


BUILD_CHECK = r"""
import sys
from hypnomix.app import daw_remix as DR
from hypnomix.app import scale_snap
plan = DR.build_remix({"genre": "dubstep", "harmonic_paths": [], "drum_paths": [], "vocal_paths": [], "bpm": 124,
                       "start_bar": 1, "remix_version": 1, "key": "Bb", "mode": "Minor"})
heavy = sorted(m for m in ("scipy.signal", "librosa", "pyloudnorm") if m in sys.modules)
print("HEAVY=" + ",".join(heavy))
print("TRACKS=" + str(len(plan.get("tracks") or [])))
from hypnomix.app import daw_harmonic as H
print("SAME=" + str(H.quantize_midi_to_scale is scale_snap.quantize_midi_to_scale))
"""


class RemixPlanWithoutAudioStaysLight(unittest.TestCase):
    """1221 ratchet: the first Generate in demo mode (no audio) loaded librosa and scipy.signal just to keep notes in
    key: 0.8-2.2 s here, over 8 s on a busy CI runner (test_remix_mode_browser timed out waiting for Generate)."""

    def test_a_plan_with_no_audio_does_not_import_the_audio_libraries(self):
        out = subprocess.run([sys.executable, "-c", BUILD_CHECK], capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        lines = dict(l.split("=", 1) for l in out.stdout.splitlines() if "=" in l)
        self.assertEqual(lines.get("HEAVY"), "", "a remix plan with no audio imported: " + lines.get("HEAVY", "?"))
        self.assertGreater(int(lines.get("TRACKS", "0")), 0)
        self.assertEqual(lines.get("SAME"), "True", "daw_harmonic and the Remix plan must snap notes the same way")

    def test_notes_still_snap_into_the_key(self):
        from hypnomix.app.scale_snap import quantize_midi_to_scale as q
        minor = (0, 2, 3, 5, 7, 8, 10)
        self.assertEqual(q(71, 10, minor), 72)       # B natural is not in Bb minor: up a half step to C
        self.assertEqual(q(70, 10, minor), 70)
        self.assertEqual(q(61, 0, (0, 2, 4, 5, 7, 9, 11)), 62)   # C# in C major -> D (up first)


if __name__ == "__main__":
    unittest.main()
