"""1221 ratchet: a daw.json edited by hand (or by an old build) with the wrong kind of value must not stop HypnoMix from
finding or starting its engine."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw


class DawJsonWrongTypes(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="test_daw_conf_types_")
        self.home = Path(self._td.name)
        env = {k: v for k, v in os.environ.items() if k not in ("HYPNOMIX_ENGINE", "HYPNOMIX_ENGINE_BIN", "HYPNOMIX_ENGINE_ARGS")}
        env["HYPNOMIX_HOME"] = str(self.home)
        self._env = mock.patch.dict(os.environ, env, clear=True)
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._td.cleanup()

    def _conf(self, data):
        (self.home / "daw.json").write_text(json.dumps(data), encoding="utf-8")

    def test_an_engine_that_is_not_text_is_ignored(self):
        for bad in (5, ["/x/engine"], {"path": "/x"}, True, "   "):
            self._conf({"engine": bad})
            cands = daw.candidates()                 # raised TypeError for 5, a list, a dict, True
            self.assertIsInstance(cands, list, repr(bad))
            self.assertFalse(any(str(c).strip() in ("5", "True", "") for c in cands), repr(bad))
            daw.find_engine()

    def test_a_text_engine_is_still_used_first(self):
        self._conf({"engine": "  /opt/my engine/engine-bin  "})
        self.assertEqual(daw.candidates()[0], Path("/opt/my engine/engine-bin"))

    def test_engine_args_that_are_not_text_or_a_list_give_no_arguments(self):
        for bad in (5, {"-b": "Dummy"}, True):
            self._conf({"args": bad})
            self.assertEqual(daw.extra_args(), [], repr(bad))
        self._conf({"args": ["-b", "Dummy"]})
        self.assertEqual(daw.extra_args(), ["-b", "Dummy"])
        self._conf({"args": "-b Dummy"})
        self.assertEqual(daw.extra_args(), ["-b", "Dummy"])


if __name__ == "__main__":
    unittest.main()
