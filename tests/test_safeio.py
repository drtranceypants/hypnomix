"""safeio: a set is written whole or not at all, and an earlier output is kept as .prev."""
import gzip
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path
import xml.etree.ElementTree as ET

from hypnomix.core import safeio as S

XML = b'<?xml version="1.0" encoding="UTF-8"?>\n<Ableton><LiveSet><Tracks/></LiveSet></Ableton>'


def read(p):
    return gzip.open(p).read()


class SafeIO(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    def test_atomic_failure_keeps_old_and_no_temp(self):
        tmp_path = self.tmp_path
        t = tmp_path / "a.als"
        S.write_set(t, XML)
        old = t.read_bytes()

        def boom(*a, **k):
            raise OSError("disk full")
        with mock.patch.object(os, "fsync", boom):
            with self.assertRaises(OSError):
                S.write_set(t, XML.replace(b"Tracks", b"Other"))
        self.assertEqual(t.read_bytes(), old)
        self.assertEqual([p.name for p in tmp_path.iterdir()], ["a.als"])

    def test_prev_kept_one_generation(self):
        tmp_path = self.tmp_path
        t = tmp_path / "a.als"
        S.write_set(t, XML)
        S.write_set(t, XML.replace(b"Tracks", b"Two"))
        S.write_set(t, XML.replace(b"Tracks", b"Three"))
        self.assertIn(b"Three", read(t))
        self.assertIn(b"Two", read(tmp_path / "a.als.prev"))
        self.assertEqual(sorted(p.name for p in tmp_path.iterdir()), ["a.als", "a.als.prev"])

    def test_no_prev_when_asked(self):
        tmp_path = self.tmp_path
        t = tmp_path / "a.als"
        S.write_set(t, XML)
        S.write_set(t, XML, keep_prev=False)
        self.assertFalse((tmp_path / "a.als.prev").exists())

    def test_same_file_refused(self):
        tmp_path = self.tmp_path
        t = tmp_path / "a.als"
        S.write_set(t, XML)
        old = t.read_bytes()
        with self.assertRaises(SystemExit) as e:
            S.write_set(t, XML, source=tmp_path / "." / "a.als")
        self.assertIn("refusing", str(e.exception))
        self.assertEqual(t.read_bytes(), old)

    def test_garbage_rejected(self):
        tmp_path = self.tmp_path
        t = tmp_path / "a.als"
        S.write_set(t, XML)
        old = t.read_bytes()
        with self.assertRaises(ValueError):
            S.write_set(t, b"not xml at all")
        self.assertEqual(t.read_bytes(), old)
        self.assertEqual([p.name for p in tmp_path.iterdir()], ["a.als"])

    def test_copy_set_checks_and_keeps_prev(self):
        tmp_path = self.tmp_path
        src = tmp_path / "s.als"
        S.write_set(src, XML)
        bad = tmp_path / "bad.als"
        bad.write_bytes(b"\x1f\x8b junk")
        dst = tmp_path / "d.als"
        S.copy_set(src, dst)
        S.copy_set(src, dst)
        self.assertTrue((tmp_path / "d.als.prev").exists())
        with self.assertRaises(ValueError):
            S.copy_set(bad, dst)
        self.assertEqual(read(dst), XML)

    def test_abset_and_automation_keep_prev(self):
        tmp_path = self.tmp_path
        from hypnomix.workflow import abset
        from hypnomix.session import automation
        tree = ET.ElementTree(ET.fromstring(XML.split(b"\n", 1)[1]))
        out = tmp_path / "ab.als"
        abset.save(tree, out)
        abset.save(tree, out)
        self.assertTrue((tmp_path / "ab.als.prev").exists())
        src = tmp_path / "src.als"
        S.write_set(src, XML)
        o2 = tmp_path / "au.als"
        automation.save(tree, src, o2)
        automation.save(tree, src, o2)
        self.assertTrue((tmp_path / "au.als.prev").exists())
        with self.assertRaises(SystemExit):
            automation.save(tree, src, src)

    def test_oversight_blend_and_names_keep_prev(self):
        tmp_path = self.tmp_path
        from hypnomix.workflow import oversight
        from hypnomix.session import names
        a, b, o = tmp_path / "a.als", tmp_path / "b.als", tmp_path / "o.als"
        S.write_set(a, XML)
        S.write_set(b, XML)
        oversight.blend(a, b, o, 0.5)
        oversight.blend(a, b, o, 0.5)
        self.assertTrue((tmp_path / "o.als.prev").exists())
        n = tmp_path / "n.als"
        names.rename_set(a, n, {})
        names.rename_set(a, n, {})
        self.assertTrue((tmp_path / "n.als.prev").exists())


class VersionGuard(unittest.TestCase):
    def test_write_set_refuses_a_set_from_a_newer_live_and_leaves_no_file(self):
        import os
        import tempfile
        from unittest import mock
        from hypnomix.core import safeio
        from hypnomix.session import liveversion as LV
        data = (f'<?xml version="1.0" encoding="UTF-8"?>\n<Ableton MajorVersion="5" MinorVersion="{LV.NEWEST_TESTED + 1}.0_1" '
                f'Creator="Ableton Live {LV.NEWEST_TESTED + 1}.0"><LiveSet/></Ableton>').encode()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(LV, "FORCE", False), \
                mock.patch.dict(os.environ, {LV.ENV_FORCE: ""}):
            out = Path(d) / "new.als"
            with self.assertRaises(LV.NewerLive):
                safeio.write_set(out, data)
            self.assertEqual(os.listdir(d), [])
