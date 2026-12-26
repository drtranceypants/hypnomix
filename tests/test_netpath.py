"""Paths out of other people's files that lead to another computer (core/netpath.py): on Windows only looking at one
signs in there, so no reader may touch one. Windows is only pretended here (netpath.WINDOWS), so this runs anywhere."""
import contextlib
import json
import os
import shutil
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.core import netpath

EVIL = "evilhost"
NAMES = [f"\\\\{EVIL}\\share\\x.wav", f"//{EVIL}/share/x.wav", f"\\\\?\\UNC\\{EVIL}\\share\\x.wav", f"//?/unc/{EVIL}/share/x.wav",
         f"\\??\\UNC\\{EVIL}\\share\\x.wav", f"\\\\{EVIL}@80\\share\\x.wav"]


@contextlib.contextmanager
def watched(test):
    """Any look at the disk whose path names the foreign computer is a failure."""
    seen = []

    def spy(cls, name):
        real = getattr(cls, name)

        def f(first, *a, **kw):
            if EVIL in str(first).lower():
                seen.append((name, str(first)))
            return real(first, *a, **kw)
        return mock.patch.object(cls, name, f)
    with contextlib.ExitStack() as st:
        for n in ("exists", "is_file", "is_dir", "is_symlink", "stat", "resolve", "open", "rglob", "glob", "iterdir"):
            st.enter_context(spy(Path, n))
        for n in ("stat", "lstat", "scandir", "listdir"):
            st.enter_context(spy(os, n))
        st.enter_context(spy(sf, "info"))
        st.enter_context(spy(sf, "read"))
        yield
    test.assertEqual(seen, [])


def clip(path, rel=""):
    c = ET.Element("AudioClip")
    fr = ET.SubElement(ET.SubElement(c, "SampleRef"), "FileRef")
    ET.SubElement(fr, "RelativePath").set("Value", rel)
    ET.SubElement(fr, "Path").set("Value", path)
    return c


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="hypnomix-netpath-")).resolve()
        self.addCleanup(shutil.rmtree, self.d, True)
        for p in (mock.patch.object(netpath, "WINDOWS", True), mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(self.d / "home")})):
            p.start()
            self.addCleanup(p.stop)

    def wav(self, p):
        p.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(p), np.zeros((4410, 2), dtype="float32"), 44100)
        return p


class Names(Base):
    def test_host(self):
        for n in NAMES[:5]:
            self.assertEqual(netpath.host(n), EVIL, n)
        for n in (f"file://{EVIL}/share/x.wav", f"file:////{EVIL}/share/x.wav", f"FILE:///%5C%5C{EVIL}/share/x.wav",
                  f"file://localhost//{EVIL}/s/x.wav", f"  \\\\{EVIL.upper()}\\s\\x"):
            self.assertEqual(netpath.host(n), EVIL, n)
        for n in ("", None, "x.wav", "a/b//c.wav", "C:\\Music\\x.wav", "C:/x.wav", "\\\\?\\C:\\x.wav", "/Users/me/x.wav", "..\\x.wav",
                  "file:///C:/x.wav", "file://C:/x.wav", "file:///Users/me/x.wav", "file://localhost/C:/x.wav", "http://a/b"):
            self.assertIsNone(netpath.host(n), n)
        self.assertEqual(netpath.host("\\\\.\\GLOBALROOT\\Device\\Mup\\h\\s"), "?")

    def test_the_songs_own_computer_and_a_chosen_one_go_on(self):
        self.assertTrue(netpath.elsewhere("//nas/music/x.wav", "C:/songs"))
        self.assertFalse(netpath.elsewhere("//nas/music/x.wav", "\\\\NAS\\songs"))
        self.assertFalse(netpath.elsewhere("//nas/music/x.wav", "\\\\?\\UNC\\nas\\songs"))
        netpath.remember("\\\\Nas\\music\\y.wav")
        self.assertFalse(netpath.elsewhere("//nas/music/x.wav", "C:/songs"))
        self.assertTrue(netpath.elsewhere(NAMES[0], "C:/songs"))
        with mock.patch.object(netpath, "WINDOWS", False):       # a plain name on a Mac and on Linux
            self.assertFalse(netpath.elsewhere(NAMES[0]))

    def test_a_file_chosen_in_the_windows_file_window_is_remembered(self):
        from hypnomix.app import picker
        with mock.patch.object(picker.sys, "platform", "win32"), \
                mock.patch.object(picker, "_run_powershell", return_value="\\\\nas\\music\\x.wav"):
            self.assertEqual(picker.open_file(), "\\\\nas\\music\\x.wav")
        self.assertFalse(netpath.elsewhere("\\\\nas\\other\\y.wav", "C:/songs"))


class Readers(Base):
    """Each reader, with each spelling: nothing is touched, and what comes back is a missing file of that name here."""

    def each(self, fn):
        for n in NAMES:
            with self.subTest(n), watched(self):
                got = fn(n)
            if got is not None:
                self.assertNotIn(EVIL, str(got).lower())

    def test_live(self):
        from hypnomix.project import als2ardour, drum_kit, live_mpe
        from hypnomix.session import refs, render, sources
        self.each(lambda n: als2ardour.clip_source(clip(n, n), self.d))
        self.each(lambda n: render.clip_source(clip(n, n), self.d / "a.als", None))
        self.each(lambda n: drum_kit._resolve_pad_path(n, n, self.d))
        self.each(lambda n: live_mpe.resolve_sample_path(n, n, self.d)[0])
        for n in NAMES:
            root = ET.fromstring("<Ableton><LiveSet><Tracks><AudioTrack/></Tracks></LiveSet></Ableton>")
            root.find(".//AudioTrack").append(clip(n, n))
            with self.subTest(n), watched(self):
                _, missing, _ = refs.check(self.d / "a.als", root)
                sources.repoint_moved_als(ET.ElementTree(root), self.d, self.d / "new")
            self.assertEqual(missing, {"Main": {n}})
            self.assertEqual(root.find(".//Path").get("Value"), n)      # the set's own text stays

    def test_the_file_beside_the_set_is_still_found(self):
        from hypnomix.project import als2ardour
        w = self.wav(self.d / "x.wav")
        self.assertEqual(als2ardour.clip_source(clip(NAMES[0]), self.d), w)

    def test_nt_object_manager_path_never_gets_drive_prepended_on_windows_join(self):
        """On Windows, WindowsPath('C:/dir') / '/??/UNC/evilhost/share/x.wav' becomes 'C:\\??\\UNC\\evilhost\\...',
        which would bypass a late netpath.elsewhere() check if joined before sanitising."""
        from pathlib import PureWindowsPath
        from hypnomix.project import drum_kit, live_mpe

        seen_win = []

        class FakeWinPath(PureWindowsPath):
            def is_dir(self):
                return False

            def is_file(self):
                seen_win.append(str(self))
                return False

        win_dir = FakeWinPath(r"C:\Users\tester\songs\proj")
        nt_path = f"\\??\\UNC\\{EVIL}\\share\\x.wav"
        cands = drum_kit._local_pad_candidates(self.d, nt_path.replace("\\", "/"), nt_path.replace("\\", "/"))
        for c in cands:
            self.assertNotIn(EVIL, str(c).lower())
        with mock.patch.object(drum_kit, "Path", FakeWinPath), \
                mock.patch.object(drum_kit, "_library_roots", return_value=(FakeWinPath(r"C:\Users\tester\Music\Ableton\User Library"),)):
            for c in drum_kit._local_pad_candidates(win_dir, nt_path.replace("\\", "/"), nt_path.replace("\\", "/")):
                self.assertNotIn(EVIL, str(c).lower())
            drum_kit._resolve_pad_path(nt_path, nt_path, win_dir)
        self.assertEqual([p for p in seen_win if EVIL in p.lower()], [])
        # Both Live sample readers must also find a local copy beside the set without touching evilhost
        w = self.wav(self.d / "x.wav")
        with watched(self):
            self.assertEqual(drum_kit._resolve_pad_path(nt_path, nt_path, self.d), w)
            self.assertEqual(live_mpe.resolve_sample_path(nt_path, nt_path, self.d)[0], w)

    def test_reaper_and_hypnodaw_songs(self):
        from hypnomix.project import ardour, reaper
        self.each(lambda n: reaper.resolve(n, self.d))
        self.each(lambda n: reaper.resolve("y.wav", self.d, record_path=n.rsplit("x.wav")[0]))
        self.each(lambda n: ardour.resolve(n, n, self.d, [self.d]))

    def test_logic_and_band_songs(self):
        from hypnomix.project import import_band, import_logic
        band = types.SimpleNamespace(bundle=self.d, _index=None, warn=[], _refused_names=[], _bundle_resolved=self.d)
        self.each(lambda n: import_band.BandXmlReader._resolve_media(band, n, {})[0])
        self.each(lambda n: import_band.BandBinaryReader.locate(band, n))
        logic = types.SimpleNamespace(bundle=self.d)
        self.each(lambda n: import_logic.Reader.file_rate(logic, n))

    def test_the_writer_names_it_as_missing(self):
        """The last gate of every import (.dawproject, .logicx, .ptx, .aaf ...), also with audio from outside allowed."""
        from hypnomix.project import importer
        for n in NAMES:
            w = types.SimpleNamespace(project={"source": str(self.d / "a.dawproject")}, at="",
                                      made=dict(missing=[], outside=[]), _outside=lambda x: False)
            with self.subTest(n), watched(self):
                importer.Writer._audio(w, {"name": "Gtr", "regions": [{"name": "r", "file": n}]}, None, None, None, None)
                importer.session_rate({"source": str(self.d / "a.dawproject"), "allow_outside": True,
                                    "tracks": [{"regions": [{"file": n}]}]})
            self.assertEqual(w.made["missing"], ["Gtr / r: x.wav (not found on this computer)"])

    def test_collect_all(self):
        from hypnomix.project import collect_all
        s = self.d / "song"
        (s / "plugins" / "1" / "state1").mkdir(parents=True)
        (s / "externals").mkdir()
        (s / "externals" / "k.sfz").write_text(f"<region> sample={NAMES[0]}\n<region> sample=//{EVIL}/share/y.wav\n", encoding="utf-8")
        (s / "song.ardour").write_text(
            f'<Session><Sources><Source name="{NAMES[1]}" origin="{NAMES[0]}" type="audio"/></Sources>'
            '<Processor><Value property="x:sf2file" value="externals/k.sfz"/></Processor></Session>', encoding="utf-8")
        with watched(self):
            collect_all.collect_all_and_save(s)
        self.assertIn(NAMES[1], (s / "song.ardour").read_text(encoding="utf-8"))

    def test_missing_files_of_a_song(self):
        from hypnomix.app import daw, daw_sounds
        for i, n in enumerate(NAMES):
            s = self.d / f"s{i}"
            s.mkdir()
            (s / "a.ardour").write_text(f'<Session><Sources><Source id="1" name="{n}" origin="{n}" type="audio"/></Sources></Session>',
                                        encoding="utf-8")
            with self.subTest(n), watched(self):
                self.assertEqual(len(daw.find_missing_media(s / "a.ardour")), 1)
                self.assertEqual(len(daw_sounds.scan_missing_files(str(s / "a.ardour"))["missing"]), 1)


class Songs(Base):
    """The engine opens every sound a song names, so a song that leads to another computer is not given to it unasked."""

    def song(self, body="", **files):
        s = self.d / "Song"
        s.mkdir(exist_ok=True)
        (s / "Song.ardour").write_text(f"<Session><Sources>{body}</Sources></Session>", encoding="utf-8")
        for name, text in files.items():
            f = s / "plugins" / "7" / name.replace("_", ".")
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")
        return s / "Song.ardour"

    def test_found_in_the_song_and_in_what_its_plugins_read(self):
        for n in NAMES[:5]:
            self.assertEqual(netpath.song_hosts(self.song(f'<Source name="{n}"/>')), [EVIL], n)
        self.assertEqual(netpath.song_hosts(self.song(f'<Source name="&#92;&#x5c;{EVIL}&#92;s&#92;x.wav"/>')), [EVIL])
        self.assertEqual(netpath.song_hosts(self.song('<Source name="take.wav" origin="C:\\a.wav" note="a // b" url="http://x/y"/>')), [])
        for kw in ({"state_ttl": f"<x> <file://{EVIL}/s/x.sf2> ."}, {"state_ttl": f'"0|60|//{EVIL}/s/x.wav|1"'},
                   {"kit_sfz": f"<region> sample=\\\\{EVIL}\\s\\x.wav key=60"},
                   {"kit_json": json.dumps({"zones": [{"file": NAMES[0]}]})}):
            self.assertEqual(netpath.song_hosts(self.song(**kw)), [EVIL], kw)

    def test_asked_once_then_opened(self):
        from hypnomix.app import daw
        p = str(self.song(f'<Source name="{NAMES[0]}"/>'))
        with mock.patch.object(daw.ENGINE, "unsaved", return_value=False), mock.patch.object(daw.ENGINE, "binary", return_value=None):
            for go in (daw.ENGINE.open, lambda x: daw.ENGINE.start(session=x)):
                with self.assertRaises(ValueError) as e:
                    go(p)
                self.assertIn(EVIL, str(e.exception))
        with mock.patch.object(daw.ENGINE, "unsaved", return_value=False), \
                mock.patch.object(daw.ENGINE, "open", return_value={"state": "running"}) as opened:
            code, body = daw.handle_post("/api/daw/open", {"path": p})
            self.assertEqual((code, body["other_computers"]), (409, [EVIL]))
            opened.assert_not_called()
            code, _ = daw.handle_post("/api/daw/open", {"path": p, "known_computers": [EVIL]})
            self.assertEqual(code, 200)
            self.assertEqual(daw.handle_post("/api/daw/open", {"path": p})[0], 200)       # not asked again

    def test_a_device_path_is_never_opened(self):
        from hypnomix.app import daw
        p = str(self.song('<Source name="\\\\.\\GLOBALROOT\\Device\\Mup\\h\\s\\x.wav"/>'))
        with self.assertRaises(ValueError):
            daw.handle_post("/api/daw/open", {"path": p, "known_computers": ["?"]})


if __name__ == "__main__":
    unittest.main()
