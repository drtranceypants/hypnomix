"""Platform-specific tests for Windows path handling and Studio's Windows/Intel fallback.

These run on macOS (and Windows) by faking os.name / sys.platform where needed.
"""
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path, PureWindowsPath
from unittest import mock

from hypnomix.app import engine_addon as EA
from hypnomix.app import server as SV
from hypnomix.app import ui as UI
from hypnomix.store import install as SI
from hypnomix.workflow import scan as SC
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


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



def _without_archive(key):
    """The shipped manifest with no archive published for `key`, as a manifest() stand-in."""
    import copy
    m = copy.deepcopy(EA.manifest())
    m["platforms"].pop(key, None)                                            # manifest() leaves out a platform with no archive
    return lambda: m

class TestStudioUnavailableFallback(unittest.TestCase):
    INTEL_LINE = "HypnoDAW is coming later for Intel Macs; HypnoMix (Plugin Suite and DAW companion) works with Live, REAPER or another DAW."
    WIN_LINE = "HypnoDAW is coming later for Windows; HypnoMix (Plugin Suite and DAW companion) works with Live, REAPER or another DAW."

    def test_studio_supported_apple_silicon_native_and_rosetta(self):
        with mock.patch("platform.system", return_value="Darwin"), \
                mock.patch("platform.machine", return_value="arm64"):
            self.assertEqual(EA.platform_key(), "darwin-arm64")
            self.assertTrue(EA.studio_supported())

        # x86_64 Python running under Rosetta on Apple silicon still counts as Apple silicon
        fake_rosetta = mock.Mock(returncode=0, stdout="1\n")
        with mock.patch("platform.system", return_value="Darwin"), \
                mock.patch("platform.machine", return_value="x86_64"), \
                mock.patch("subprocess.run", return_value=fake_rosetta):
            self.assertEqual(EA.platform_key(), "darwin-arm64")
            self.assertTrue(EA.studio_supported())

    def test_studio_unsupported_intel_mac_and_windows_never_offer_or_install(self):
        from hypnomix.app import daw as DW, setup as SU
        from hypnomix.store import install as I

        cases = [
            ("Darwin", "x86_64", "darwin-x86_64", self.INTEL_LINE),
            ("Windows", "AMD64", "windows-x64", self.WIN_LINE),
        ]
        fake_no_rosetta = mock.Mock(returncode=0, stdout="0\n")
        for sys_name, mach, expected_key, expected_line in cases:
            with self.subTest(platform=expected_key), tempfile.TemporaryDirectory() as td:
                with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": td}), \
                        mock.patch("platform.system", return_value=sys_name), \
                        mock.patch("platform.machine", return_value=mach), \
                        mock.patch("subprocess.run", return_value=fake_no_rosetta), \
                        mock.patch.object(I, "download", side_effect=AssertionError("must never download")), \
                        mock.patch.object(EA, "manifest", _without_archive(expected_key)):
                    # a platform the shipped manifest publishes no archive for (1.1.0 ships Intel and Windows as beta,
                    # so the "not available" path is tested with that platform's address taken out)
                    self.assertEqual(EA.platform_key(), expected_key)
                    self.assertFalse(EA.studio_supported())
                    self.assertIsNone(EA.entry())
                    self.assertEqual(EA.unavailable_message(), expected_line)

                    st = EA.state()
                    self.assertFalse(st["supported"])
                    self.assertFalse(st["available"])
                    self.assertEqual(st["message"], expected_line)

                    # Direct install & start_install refuse cleanly
                    with self.assertRaises(EA.AddonError) as cm:
                        EA.install()
                    self.assertEqual(str(cm.exception), expected_line)
                    with self.assertRaises(EA.AddonError) as cm2:
                        EA.start_install()
                    self.assertEqual(str(cm2.exception), expected_line)

                    # Setup -> Extras POST /api/setup/engine/install refuses cleanly
                    code, body = SU.engine_post("install", {})
                    self.assertEqual(code, 400)
                    self.assertEqual(body["error"], expected_line)
                    self.assertFalse(body["engine"]["available"])

                    # /api/daw/state reports studio_supported=False and exact plain line
                    code, daw_st = DW.handle_get("/api/daw/state", {}, "tok")
                    self.assertEqual(code, 200)
                    self.assertFalse(daw_st["studio_supported"])
                    self.assertFalse(daw_st["addon"]["supported"])
                    self.assertEqual(daw_st["addon"]["message"], expected_line)

                    # CLI `hypnomix engine install --yes` refuses cleanly
                    with mock.patch.object(sys, "argv", ["hypnomix engine", "install", "--yes"]):
                        with self.assertRaises(SystemExit) as sx:
                            EA.main()
                    self.assertEqual(str(sx.exception), expected_line)

                    # Nothing was downloaded or installed into HYPNOMIX_HOME
                    self.assertEqual(os.listdir(td), [])

    def test_daw_app_js_offers_standalone_when_engine_unavailable(self):
        app_js = (Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("st.studio_supported === false", app_js)
        self.assertIn("Open HypnoMix", app_js)


class TestFileUrlAndStoreLinkSecurity(unittest.TestCase):
    def test_bug_win_02_bare_path_and_ui_barePath_decode_file_urls_consistently(self):
        cases = [
            ("file:///a/B%20C/s.als", "/a/B C/s.als"),
            ("FILE:///a/B%20C/s.als", "/a/B C/s.als"),
            ("file:///C:/Music/s.rpp", "C:/Music/s.rpp"),
            ("FILE:///C:/Music/My%20Song.rpp", "C:/Music/My Song.rpp"),
            ("file:///C%3A/Music/My%20Song.rpp", "C:/Music/My Song.rpp"),
            ("file://localhost/C:/Music/My%20Song.rpp", "C:/Music/My Song.rpp"),
            ("FILE://LOCALHOST/C:/Music/My%20Song.rpp", "C:/Music/My Song.rpp"),
            ("file://localhost/a/B%20C/s.als", "/a/B C/s.als"),
            ("file://C:/Music/My%20Song.rpp", "C:/Music/My Song.rpp"),
            ("file://server/share/My%20Song/s.als", "//server/share/My Song/s.als"),
            ("FILE://server/share/My%20Song/s.als", "//server/share/My Song/s.als"),
            ("file:////server/share/My%20Song/s.als", "//server/share/My Song/s.als"),
            ("file://///server/share/My%20Song/s.als", "//server/share/My Song/s.als"),
            ('"file://localhost/C:/Music/My%20Song.rpp"', "C:/Music/My Song.rpp"),
            ("file:///C:/Music/100%ZZ.rpp", "C:/Music/100%ZZ.rpp"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                got = SV.bare_path(raw)
                self.assertEqual(got, expected)
                if raw.lower().startswith("file://server/") or raw.lower().startswith("file:////"):
                    self.assertEqual(PureWindowsPath(got), PureWindowsPath(r"\\server\share\My Song\s.als"))
                elif "C:" in expected:
                    self.assertEqual(PureWindowsPath(got), PureWindowsPath(expected))

        node = shutil.which("node")
        if node:
            page = UI.PAGE
            start = page.index("const barePath = ")
            end = page.index("// An error or a notice", start)
            bare_js = page[start:end]
            payload = json.dumps([raw for raw, _ in cases])
            script = f"""
{bare_js}
const inputs = {payload};
console.log(JSON.stringify(inputs.map(barePath)));
"""
            proc = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
            js_results = json.loads(proc.stdout.strip())
            self.assertEqual(js_results, [expected for _, expected in cases])

    def test_bug_win_06_store_safe_link_rejects_windows_backslashes_and_drive_letters(self):
        bad_targets = [
            r"\\server\share\evil.dll",
            r"\Windows\System32\evil.dll",
            r"C:\Windows\System32\evil.dll",
            "C:/Windows/System32/evil.dll",
            "C:relative.dll",
            "d:nested\\evil.dll",
            r"..\outside.txt",
            r"sub\..\..\outside.txt",
            "/etc/passwd",
            "../../../etc/passwd",
            "",
        ]
        for tgt in bad_targets:
            with self.subTest(target=tgt):
                self.assertFalse(SI._safe_link("Foo.vst3/Contents/link", tgt))

        self.assertTrue(SI._safe_link("Foo.vst3/Contents/MacOS/Foo", "../Resources/libfoo.dylib"))
        self.assertTrue(SI._safe_link("Foo.vst3/Contents/link", "sibling"))
        self.assertTrue(SI._safe_link("Foo.vst3/Contents/self", "."))

        # End-to-end unpack rejects archives containing backslash or drive-letter symlink targets
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for idx, tgt in enumerate((r"\\server\share\evil.dll", r"C:\Windows\evil.dll", "C:relative.dll")):
                zp = root / f"bad_{idx}.zip"
                with zipfile.ZipFile(zp, "w") as zf:
                    info = zipfile.ZipInfo("Foo.vst3/Contents/evil")
                    info.external_attr = (stat.S_IFLNK | 0o777) << 16
                    zf.writestr(info, tgt)
                with self.assertRaises(SI.StoreError):
                    SI.unpack(zp, root / f"out_zip_{idx}")

                tp = root / f"bad_{idx}.tar.gz"
                with tarfile.open(tp, "w:gz") as tf:
                    ti = tarfile.TarInfo("Foo.vst3/Contents/evil")
                    ti.type = tarfile.SYMTYPE
                    ti.linkname = tgt
                    tf.addfile(ti)
                with self.assertRaises(SI.StoreError):
                    SI.unpack(tp, root / f"out_tar_{idx}")

    def test_r_b3_9_safe_link_treats_backslashes_in_member_name_as_literal_on_posix(self):
        with mock.patch.object(SI, "_is_windows", return_value=False):
            self.assertFalse(SI._safe_link(r"a\b\link", "../../escape"))
            self.assertFalse(SI._safe_link(r"a\b\link", "../escape"))
            self.assertFalse(SI._safe_link(r"sub/a\b", "../../escape"))
            self.assertTrue(SI._safe_link(r"sub/a\b", "../ok"))
            self.assertTrue(SI._safe_link(r"a\b\link", "sibling"))
            for bad_tgt in (r"\Windows\System32\evil.dll", r"C:\Windows\evil.dll", "C:relative.dll", r"..\out"):
                self.assertFalse(SI._safe_link(r"a\b\link", bad_tgt))

            with tempfile.TemporaryDirectory() as td:
                tp = Path(td) / "posix_backslash_link.tar.gz"
                with tarfile.open(tp, "w:gz") as tf:
                    ti = tarfile.TarInfo(r"a\b\link")
                    ti.type = tarfile.SYMTYPE
                    ti.linkname = "../../escape"
                    tf.addfile(ti)
                # Pre-extraction validation must reject before _check_links or extraction runs
                with mock.patch.object(SI, "_check_links", side_effect=AssertionError("escaped past pre-check")):
                    with self.assertRaises(SI.StoreError):
                        SI.unpack(tp, Path(td) / "out")

        with mock.patch.object(SI, "_is_windows", return_value=True):
            self.assertTrue(SI._safe_link(r"a\b\link", "../../inside"))
            self.assertFalse(SI._safe_link(r"a\b\link", "../../../escape"))
            for bad_tgt in (r"\Windows\System32\evil.dll", r"C:\Windows\evil.dll", "C:relative.dll", r"..\out"):
                self.assertFalse(SI._safe_link(r"a\b\link", bad_tgt))


if __name__ == "__main__":
    unittest.main()
