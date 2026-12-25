"""packaging/acestep/fetch_or_build.py: what a finished program goes through on its way into the app (no build, no network)."""
import hashlib
import importlib.util
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "packaging" / "acestep"
SCRIPT = HERE / "fetch_or_build.py"


def load():
    spec = importlib.util.spec_from_file_location("acestep_fetch_or_build", str(SCRIPT))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class FetchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.m = load()

    def zip(self, names):
        z = self.dir / "in.zip"
        with zipfile.ZipFile(str(z), "w") as f:
            for n in names:
                f.writestr(n, b"program " + n.encode())
        return z, hashlib.sha256(z.read_bytes()).hexdigest()

    def run_it(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPT)] + [str(a) for a in args], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=120)

    def test_a_checked_zip_lands_where_the_app_looks(self):
        z, sha = self.zip(["acestep/" + self.m.EXE, "acestep/ggml-base.dll", "acestep/notes.txt", "../../evil.dll"])
        p = self.run_it("--zip", z, "--sha256", sha, "--dest", self.dir / "app")
        self.assertEqual(p.returncode, 0, p.stdout)
        got = sorted(f.name for f in (self.dir / "app" / "acestep").iterdir())
        self.assertEqual(got, sorted([self.m.EXE, "LICENCES.txt", "evil.dll", "ggml-base.dll"]))    # flat, inside the folder
        self.assertFalse((self.dir / "evil.dll").exists())

    def test_a_zip_with_another_hash_or_without_the_program_is_refused(self):
        z, sha = self.zip(["acestep/" + self.m.EXE])
        for args in (["--sha256", "0" * 64], []):
            self.assertNotEqual(self.run_it("--zip", z, "--dest", self.dir / "app", *args).returncode, 0)
        z, sha = self.zip(["readme.txt"])
        self.assertNotEqual(self.run_it("--zip", z, "--sha256", sha, "--dest", self.dir / "app").returncode, 0)
        self.assertFalse((self.dir / "app").exists())

    def test_the_source_is_pinned(self):
        for pin in (self.m.PIN, self.m.GGML_PIN):
            self.assertRegex(pin, r"^[0-9a-f]{40}$")
        self.assertTrue(list(HERE.glob("*.patch")))
        wf = (HERE.parents[1] / ".github" / "workflows" / "acestep-native.yml").read_text(encoding="utf-8")
        self.assertIn("contents: read", wf)
        self.assertNotIn("secrets.", wf)


if __name__ == "__main__":
    unittest.main()
