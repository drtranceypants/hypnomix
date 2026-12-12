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


if __name__ == "__main__":
    unittest.main()
