"""Platform-specific tests for Windows path handling and Studio's Windows/Intel fallback.

These run on macOS (and Windows) by faking os.name / sys.platform where needed.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import engine_addon as EA
from hypnomix.workflow import scan as SC


class TestWindowsSafeOutputDir(unittest.TestCase):
    def test_norm_scan_path_windows_case_and_slashes(self):
        a = SC._norm_scan_path(r"C:\Music\Song_scan", is_win=True)
        b = SC._norm_scan_path("c:/music/song_scan/", is_win=True)
        self.assertEqual(a, b)

    def test_norm_scan_path_windows_extended_length_prefix(self):
        a = SC._norm_scan_path(r"\\?\C:\Music\Song_scan", is_win=True)
        b = SC._norm_scan_path(r"C:\Music\Song_scan", is_win=True)
        self.assertEqual(a, b)

    def test_norm_scan_path_windows_unc_extended_prefix(self):
        a = SC._norm_scan_path(r"\\?\UNC\server\share\Song_scan", is_win=True)
        b = SC._norm_scan_path(r"\\server\share\Song_scan", is_win=True)
        self.assertEqual(a, b)

    def test_norm_scan_path_windows_different_drive_differs(self):
        a = SC._norm_scan_path(r"C:\Music\Song_scan", is_win=True)
        b = SC._norm_scan_path(r"D:\Music\Song_scan", is_win=True)
        self.assertNotEqual(a, b)

    def test_has_win_reserved_names(self):
        self.assertTrue(SC._has_win_reserved(r"C:\Music\CON\Song"))
        self.assertTrue(SC._has_win_reserved(r"C:\Music\nul.txt"))
        self.assertTrue(SC._has_win_reserved(r"C:\Music\COM1"))
        self.assertTrue(SC._has_win_reserved(r"C:\Music\lpt9.wav"))
        self.assertFalse(SC._has_win_reserved(r"C:\Music\Console\Song"))
        self.assertFalse(SC._has_win_reserved(r"C:\Music\MySong"))

    def test_safe_output_dir_windows_same_path_case_insensitive(self):
        with tempfile.TemporaryDirectory() as td:
            sd = Path(td) / "ScanDir"
            orig = Path(td) / "OrigDir"
            sd.mkdir()
            orig.mkdir()
            # Record scan_dir with different case and backslashes as Windows would
            recorded = str(sd).upper().replace("/", "\\")
            (sd / "scan.json").write_text(json.dumps({"scan_dir": recorded}), encoding="utf-8")
            with mock.patch.object(sys, "platform", "win32"):
                out, reason = SC.safe_output_dir(sd, orig, "fixed")
            self.assertEqual(out, orig)
            self.assertIsNone(reason)

    def test_safe_output_dir_windows_copied_scan_redirects(self):
        with tempfile.TemporaryDirectory() as td:
            sd = Path(td) / "ScanDir"
            orig = Path(td) / "OrigDir"
            sd.mkdir()
            orig.mkdir()
            (sd / "scan.json").write_text(json.dumps({"scan_dir": r"D:\Other\ScanDir"}), encoding="utf-8")
            with mock.patch.object(sys, "platform", "win32"):
                out, reason = SC.safe_output_dir(sd, orig, "fixed")
            self.assertEqual(out, sd / "fixed")
            self.assertIn("copied or moved", reason)

    def test_safe_output_dir_windows_reserved_orig_parent_redirects(self):
        with tempfile.TemporaryDirectory() as td:
            sd = Path(td) / "ScanDir"
            sd.mkdir()
            with mock.patch.object(sys, "platform", "win32"):
                out, reason = SC.safe_output_dir(sd, Path("C:/Music/CON"), "fixed")
            self.assertEqual(out, sd / "fixed")
            self.assertIn("not writable", reason)


class TestStudioUnavailableFallback(unittest.TestCase):
    def test_engine_addon_unavailable_on_windows_and_intel_mac(self):
        with mock.patch.object(EA, "platform_key", return_value="windows-x64"):
            self.assertIsNone(EA.entry())
            msg = EA.unavailable_message()
            self.assertIn("Windows", msg)
        with mock.patch.object(EA, "platform_key", return_value="mac-intel"):
            self.assertIsNone(EA.entry())
            msg = EA.unavailable_message()
            self.assertIn("Intel Macs", msg)

    def test_daw_app_js_offers_standalone_when_engine_unavailable(self):
        app_js = (Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("HypnoMix Studio is for Apple-silicon Macs only", app_js)
        self.assertIn("Open Standalone", app_js)


if __name__ == "__main__":
    unittest.main()
