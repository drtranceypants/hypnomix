"""Tests that `hypnomix.project.importer` writes `<Option name="native-file-data-format" value="FormatFloat"/>`
in `<Config>` (matching `als2ardour`) so non-`.als` imported sessions export headlessly via `hypnomix9-export`.

To run the opt-in export test, set `HYPNOMIX_EXPORT_RUN` to an **absolute** path
(e.g. `/Users/<user>/hypnomix-daw/hypnomix-daw/session_utils/run`; do not use `~`
or `$HOME/...` when `HOME` is overridden to a scratch dir in the same command, or
the test will quietly skip).
"""
import os
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.project import import_project, importer

EXPORT_RUN = os.environ.get("HYPNOMIX_EXPORT_RUN", "")

_DP_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<Project version="1.0"><Application name="Test Host" version="1.0"/>
<Transport><Tempo unit="bpm" value="120" min="20" max="999"/><TimeSignature numerator="4" denominator="4"/></Transport>
<Structure>
 <Track contentType="audio" name="Tone" id="t1"><Channel role="regular" id="c1" destination="c_m">
   <Volume unit="decibel" value="0" min="-60" max="6"/></Channel></Track>
 <Channel role="master" id="c_m"><Volume unit="linear" value="1.0" min="0" max="2"/></Channel>
</Structure>
<Arrangement id="a1">
 <Lanes timeUnit="beats">
  <Lanes track="t1"><Clips>
    <Clip time="0" duration="4" playStart="0"><Audio channels="2" sampleRate="48000" duration="2"><File path="audio/tone.wav"/></Audio></Clip>
  </Clips></Lanes>
 </Lanes>
</Arrangement></Project>'''


def _make_dawproject(td, seconds=2.0, sr=48000):
    td = Path(td)
    wav = td / "tone.wav"
    t = np.arange(int(seconds * sr)) / sr
    y = 0.4 * np.sin(2.0 * np.pi * 440.0 * t)
    sf.write(str(wav), np.stack([y, y], axis=1), sr)
    dp = td / "tiny.dawproject"
    with zipfile.ZipFile(dp, "w") as zf:
        zf.writestr("project.xml", _DP_XML)
        zf.write(wav, "audio/tone.wav")
    return dp


def _peak_db(wav_path):
    y, _ = sf.read(str(wav_path), always_2d=True)
    pk = float(np.max(np.abs(y))) if y.size else 0.0
    return 20.0 * float(np.log10(max(pk, 1e-12)))


class ImporterNativeFormatConfigTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_importer_config_writes_native_file_data_format_in_order(self):
        src = self.tmp / "song.logicx"
        src.mkdir()
        proj = {
            "name": "Config Check",
            "daw": "Test DAW",
            "source": str(src),
            "bpm": 120.0,
            "num": 4,
            "den": 4,
            "tracks": [],
        }
        ard_file, _, _ = importer.convert(proj, self.tmp / "out-cfg", log=lambda *_: None)
        root = ET.parse(ard_file).getroot()
        opts = [(o.get("name"), o.get("value")) for o in root.findall("./Config/Option")]
        self.assertIn(("native-file-data-format", "FormatFloat"), opts)
        self.assertEqual(
            opts[:3],
            [
                ("use-region-fades", "1"),
                ("native-file-data-format", "FormatFloat"),
                ("native-file-header-format", "WAVE"),
            ],
        )

    def test_dawproject_import_writes_native_file_data_format(self):
        dp = _make_dawproject(self.tmp)
        ard_file, _, _ = import_project.convert(dp, self.tmp / "out-dp", log=lambda *_: None)
        root = ET.parse(ard_file).getroot()
        opts = [(o.get("name"), o.get("value")) for o in root.findall("./Config/Option")]
        self.assertEqual(
            opts[:3],
            [
                ("use-region-fades", "1"),
                ("native-file-data-format", "FormatFloat"),
                ("native-file-header-format", "WAVE"),
            ],
        )


@unittest.skipUnless(
    EXPORT_RUN and os.access(EXPORT_RUN, os.X_OK),
    "SKIPPED: set HYPNOMIX_EXPORT_RUN to session_utils/run to test hypnomix9-export",
)
class ImporterHeadlessExportLiveTest(unittest.TestCase):
    def test_dawproject_headless_export_exits_zero_and_is_audible(self):
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            dp = _make_dawproject(td)
            sess = td / "TinyExport"
            ard_file, _, _ = import_project.convert(dp, sess, log=lambda *_: None)
            wav = td / "out.wav"
            res = subprocess.run(
                [EXPORT_RUN, "hypnomix9-export", "-o", str(wav), str(sess), ard_file.stem],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            self.assertEqual(res.returncode, 0, f"stderr:\n{res.stderr}\nstdout:\n{res.stdout}")
            self.assertTrue(wav.is_file())
            self.assertGreater(_peak_db(wav), -20.0)


if __name__ == "__main__":
    unittest.main()
