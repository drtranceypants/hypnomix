"""What a killed program leaves behind, and what is kept of a damaged settings file."""
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import setup, update
from hypnomix.core import atomic, paths
from hypnomix.store import install


class Leftovers(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="hypnomix-leftovers-")).resolve()
        self.addCleanup(shutil.rmtree, self.d, True)

    def later(self, days):
        now = time.time()
        return mock.patch.object(atomic.time, "time", lambda: now + days * 86400)

    def test_only_our_own_old_temporary_files_go(self):
        ours = atomic._tmp(self.d / "setup.json")
        others = [self.d / n for n in ("setup.json", "a.tmp", ".note.tmp", ".x.12.tmp", ".setup.json.12.34.tmp.txt", "x.1.2.tmp")]
        for f in [ours, *others]:
            f.write_text("{", encoding="utf-8")
        folder = self.d / ".f.1.2.tmp"
        folder.mkdir()
        os.utime(ours, (1, 1))                                   # an old time copied onto it says nothing: it is new here
        self.assertEqual(atomic.tidy(self.d), 0)
        with self.later(2), mock.patch.object(paths, "HOME", self.d):
            paths.tighten_home()
        self.assertFalse(ours.exists())
        self.assertTrue(folder.is_dir() and all(f.exists() for f in others))

    def test_a_half_made_plugin_copy_goes_after_a_day(self):
        half, other = self.d / ".hypnomix-new-X.vst3", self.d / "X.vst3"
        for p in (half, other):
            p.mkdir()
            (p / "a").write_text("x", encoding="utf-8")
        install._sweep(self.d)
        self.assertTrue(half.exists())
        with self.later(2):
            install._sweep(self.d)
        self.assertFalse(half.exists())
        self.assertTrue((other / "a").exists())

    def test_a_damaged_settings_file_is_kept_beside_the_new_one(self):
        for m, name in ((update, "update.json"), (setup, "setup.json")):
            f = self.d / name
            kept = self.d / (name + ".corrupt")
            with self.subTest(name), mock.patch.object(m, "STATE", f):
                m.save({"a": 1})
                m.save({"a": 2})
                self.assertFalse(kept.exists())
                f.write_text('{"a": 2, "cut o', encoding="utf-8")
                self.assertEqual(m.load(), {})
                m.save({"b": 3})
                self.assertEqual(kept.read_text(encoding="utf-8"), '{"a": 2, "cut o')
                self.assertEqual(json.loads(f.read_text(encoding="utf-8")), {"b": 3})
                m.save({"b": 4})
                self.assertEqual(kept.read_text(encoding="utf-8"), '{"a": 2, "cut o')


if __name__ == "__main__":
    unittest.main()
