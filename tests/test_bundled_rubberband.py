"""The installers bundle the official Rubber Band program (GPL, run as a separate program) and the app finds it.

Covers hypnomix/core/tools.py bundled_bin()/add_bundled_bin() with made-up app layouts, and guards the packaging scripts
and the installer workflow so the pinned download, its checksum, the GPL text, the source offer and the CI checks stay."""
import os
import re
import tempfile
import unittest
from pathlib import Path

from hypnomix.core import tools

ROOT = Path(__file__).resolve().parents[1]


def _touch(p, mode=0o755):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"")
    p.chmod(mode)
    return p


class BundledBin(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_mac_app_layout(self):
        res = self.tmp / "Hypnomix.app" / "Contents" / "Resources"
        exe = _touch(res / "python" / "bin" / "python3")
        _touch(res / "bin" / "rubberband")
        self.assertEqual(tools.bundled_bin(exe), (res / "bin").resolve())

    def test_windows_app_layout(self):
        app = self.tmp / "Hypnomix"
        exe = _touch(app / "python" / "python.exe")
        _touch(app / "bin" / "rubberband.exe")
        self.assertEqual(tools.bundled_bin(exe), (app / "bin").resolve())

    def test_source_checkout_is_left_alone(self):
        exe = _touch(self.tmp / "repo" / ".venv" / "bin" / "python")
        _touch(self.tmp / "repo" / "bin" / "rubberband")       # a bin folder with no `python` folder beside it
        self.assertIsNone(tools.bundled_bin(exe))
        env = {"PATH": "/usr/bin"}
        self.assertIsNone(tools.add_bundled_bin(exe, env))
        self.assertEqual(env["PATH"], "/usr/bin")

    def test_empty_bin_folder_does_not_count(self):
        res = self.tmp / "Hypnomix.app" / "Contents" / "Resources"
        exe = _touch(res / "python" / "bin" / "python3")
        (res / "bin").mkdir(parents=True)
        self.assertIsNone(tools.bundled_bin(exe))

    def test_goes_first_on_path_once(self):
        res = self.tmp / "Hypnomix.app" / "Contents" / "Resources"
        exe = _touch(res / "python" / "bin" / "python3")
        _touch(res / "bin" / "rubberband")
        env = {"PATH": os.pathsep.join(["/opt/homebrew/bin", "/usr/bin"])}
        d = tools.add_bundled_bin(exe, env)
        tools.add_bundled_bin(exe, env)
        parts = env["PATH"].split(os.pathsep)
        self.assertEqual(parts[0], str(d))
        self.assertEqual(parts.count(str(d)), 1)
        self.assertEqual(parts[1:], ["/opt/homebrew/bin", "/usr/bin"])


class PackagingKeepsRubberBand(unittest.TestCase):
    def test_mac_build_pins_checks_and_carries_the_licence(self):
        s = (ROOT / "packaging/mac/build_dmg.sh").read_text(encoding="utf-8")
        ver = re.search(r'^RB_VER="([0-9.]+)"', s, re.M)
        self.assertTrue(ver)
        self.assertRegex(s, r'RB_MAC_SHA256="[0-9a-f]{64}"')
        self.assertIn("shasum -a 256 -c", s)
        self.assertIn('"$res/bin/rubberband"', s)
        self.assertIn('licenses/rubberband/COPYING', s)
        self.assertIn('rubberband-SOURCE.txt', s)
        w = (ROOT / "packaging/windows/build.ps1").read_text(encoding="utf-8")
        self.assertIn(f'$RbVer = "{ver.group(1)}"', w)
        self.assertRegex(w, r'\$RbWinSha256 = "[0-9a-f]{64}"')
        self.assertIn("Get-FileHash", w)
        for need in ("rubberband.exe", "sndfile.dll", "licenses\\rubberband\\COPYING.txt", "rubberband-SOURCE.txt"):
            self.assertIn(need, w)
        y = (ROOT / ".github/workflows/installers.yml").read_text(encoding="utf-8")
        self.assertIn(f"rubberband-{ver.group(1)}.tar.bz2", y)       # the source rides along with every release
        self.assertIn("dist/rubberband-*.tar.bz2", y)
        self.assertIn("--require-rubberband", y)                       # the bundled app may not skip the pitch smoke
        self.assertIn("doesn't find its own Rubber Band", y)

    def test_source_offer_and_notice(self):
        src = (ROOT / "packaging/rubberband-SOURCE.txt").read_text(encoding="utf-8")
        for need in ("GNU General Public License", "COPYING", "rubberband-@RB_VER@.tar.bz2", "three years"):
            self.assertIn(need, src)
        tp = (ROOT / "THIRD_PARTY.md").read_text(encoding="utf-8")
        self.assertIn("Rubber Band", tp)
        self.assertIn("GPL-2.0-or-later", tp)

    def test_importing_hypnomix_runs_the_path_hook(self):
        init = (ROOT / "hypnomix/__init__.py").read_text(encoding="utf-8")
        self.assertIn("_add_bundled_bin()", init)


if __name__ == "__main__":
    unittest.main()
