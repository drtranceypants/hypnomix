"""A test run never starts the developer's own Studio engine.

Three live-engine tests (test_stem_import, test_live_review_and_boot, test_dj_click_and_extremes) used to look for
~/.hypnomix/engine through the password database, which a redirected HOME does not move: a test run started the real
engine, loaded the real plug-ins and competed with a running HypnoMix Studio. They now run only when
HYPNOMIX_TEST_ENGINE names a program. These tests prove where the engine is looked for under the redirected home."""
import os
import unittest
from pathlib import Path
from unittest import mock

from tests import _isolate

ROOT = Path(os.environ["HYPNOMIX_TESTS_ROOT"]).resolve()


def _inside(p):
    """Inside this run's scratch folder, or inside the HYPNOMIX_HOME whoever started the run chose (tools/fasttest.py does)."""
    p = Path(p).expanduser().resolve()
    homes = [ROOT] + ([Path(os.environ["HYPNOMIX_HOME"]).resolve()] if os.environ.get("HYPNOMIX_HOME") else [])
    return any(p == h or h in p.parents for h in homes)


class EngineIsolation(unittest.TestCase):
    def test_engine_folder_is_under_the_redirected_home(self):
        from hypnomix.app import engine_addon
        with mock.patch.dict(os.environ):
            os.environ.pop("HYPNOMIX_HOME", None)           # even with no HYPNOMIX_HOME, HOME is the scratch one
            self.assertTrue(_inside(engine_addon.root()), engine_addon.root())
        self.assertTrue(_inside(engine_addon.root()), engine_addon.root())
        self.assertTrue(_inside(Path.home()), Path.home())
        self.assertTrue(_inside(os.path.expanduser("~/.hypnomix/engine")))

    def test_every_place_the_app_looks_for_the_engine_is_in_the_scratch_home(self):
        from hypnomix.app import daw
        with mock.patch.dict(os.environ, {"HYPNOMIX_ENGINE": "", "HYPNOMIX_ENGINE_SRC": ""}):
            for c in daw.candidates():
                # next to Python (a venv) is the one place outside the scratch folder, and it is never inside a .hypnomix folder
                self.assertTrue(_inside(c) or ".hypnomix" not in c.parts, c)

    def test_live_engine_tests_look_nowhere_without_the_variable(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(_isolate.TEST_ENGINE, None)
            self.assertIsNone(_isolate.real_engine_binary())
            from tests import test_dj_click_and_extremes as dj
            self.assertIsNone(dj._find_engine_kit())

    def test_the_variable_is_the_only_way_in(self):
        with mock.patch.dict(os.environ, {_isolate.TEST_ENGINE: str(ROOT / "no-such-engine")}):
            self.assertIsNone(_isolate.real_engine_binary())
        fake = ROOT / "fake-engine"
        fake.write_text("#!/bin/sh\n", encoding="utf-8")
        fake.chmod(0o755)
        with mock.patch.dict(os.environ, {_isolate.TEST_ENGINE: str(fake)}):
            self.assertEqual(_isolate.real_engine_binary(), fake)

    def test_no_test_file_asks_the_password_database_for_a_home(self):
        here = Path(__file__).resolve().parent
        needle = "pwd." + "getpwuid"
        bad = [p.name for p in sorted(here.glob("test_*.py"))
               if needle in p.read_text(encoding="utf-8", errors="replace")]
        self.assertEqual(bad, [], "a redirected HOME does not move the password database's home folder")


if __name__ == "__main__":
    unittest.main()
