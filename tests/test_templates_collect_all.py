"""Tests for Collect All and Save (XML sources/Values and LV2 `state.ttl` SoundFonts)
and Studio project template assets.

To run the opt-in headless export test, set
`HYPNOMIX_EXPORT_RUN=~/hypnomix-daw/hypnomix-daw/session_utils/run`.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.project import drum_kit as DK
from hypnomix.project.collect_all import collect_all_and_save

REPO = Path(__file__).resolve().parent.parent
EXPORT_RUN = os.environ.get("HYPNOMIX_EXPORT_RUN", "")


def _make_session_xml(sources_xml: str, lv2_values_xml: str = "", state_dir: str | None = None) -> str:
    state_attr = f' state-dir="{state_dir}"' if state_dir else ""
    lv2_body = f"<State>{lv2_values_xml}</State>" if lv2_values_xml else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Session version="7003" name="TestSong" sample-rate="48000">\n'
        f'  <Sources>{sources_xml}</Sources>\n'
        '  <Routes>\n'
        '    <Route id="10" name="Drums">\n'
        '      <Processor id="11" type="lv2" unique-id="urn:ardour:a-fluidsynth">\n'
        f'        <lv2{state_attr}>{lv2_body}</lv2>\n'
        '      </Processor>\n'
        '    </Route>\n'
        '  </Routes>\n'
        '</Session>\n'
    )


class CollectAllTests(unittest.TestCase):
    def test_copies_external_audio_and_sf2_and_repoints_xml(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ext_dir = base / "external_lib"
            ext_dir.mkdir()
            ext_wav = ext_dir / "snare.wav"
            ext_wav.write_bytes(b"RIFF-snare-audio-data")
            ext_sf2 = ext_dir / "drums.sf2"
            ext_sf2.write_bytes(b"RIFF-sf2-soundfont-data")

            sess = base / "TestSong"
            local_audio_dir = sess / "interchange" / "TestSong" / "audiofiles"
            local_audio_dir.mkdir(parents=True)
            (local_audio_dir / "kick.wav").write_bytes(b"RIFF-local-kick")

            missing_wav = ext_dir / "gone.wav"

            ardour_file = sess / "TestSong.ardour"
            ardour_file.write_text(
                _make_session_xml(
                    sources_xml=(
                        f'<Source name="kick.wav" id="1"/>'
                        f'<Source name="{ext_wav}" id="2"/>'
                        f'<Source name="{missing_wav}" id="3"/>'
                    ),
                    lv2_values_xml=(
                        f'<Value property="urn:ardour:a-fluidsynth:sf2file" '
                        f'type="http://lv2plug.in/ns/ext/atom#Path" value="{ext_sf2}"/>'
                    ),
                ),
                encoding="utf-8",
            )

            summary = collect_all_and_save(sess)

            self.assertEqual(len(summary["copied"]), 2)
            self.assertEqual(len(summary["already_local"]), 1)
            self.assertIn("interchange/TestSong/audiofiles/kick.wav", summary["already_local"])
            self.assertEqual(summary["missing"], [str(missing_wav)])

            self.assertTrue((sess / "externals" / "snare.wav").is_file())
            self.assertTrue((sess / "externals" / "drums.sf2").is_file())

            # Verify XML was repointed to relative paths
            tree = ET.parse(ardour_file)
            root = tree.getroot()
            src_names = [s.get("name") for s in root.findall("./Sources/Source")]
            self.assertIn("externals/snare.wav", src_names)
            self.assertIn("kick.wav", src_names)

            val_el = root.find(".//Value")
            self.assertIsNotNone(val_el)
            self.assertEqual(val_el.get("value"), "externals/drums.sf2")

    def test_does_not_overwrite_existing_file_with_different_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ext_wav = base / "lead.wav"
            ext_wav.write_bytes(b"NEW-CONTENT-VERSION-2")

            sess = base / "Song"
            externals = sess / "externals"
            externals.mkdir(parents=True)
            existing = externals / "lead.wav"
            existing.write_bytes(b"ORIGINAL-CONTENT-VERSION-1")

            ardour_file = sess / "Song.ardour"
            ardour_file.write_text(
                _make_session_xml(f'<Source name="{ext_wav}" id="1"/>'),
                encoding="utf-8",
            )

            summary = collect_all_and_save(sess)
            self.assertEqual(len(summary["copied"]), 1)
            # Existing file must be untouched
            self.assertEqual(existing.read_bytes(), b"ORIGINAL-CONTENT-VERSION-1")
            dest_rel = summary["copied"][0]["dest"]
            self.assertNotEqual(dest_rel, "externals/lead.wav")
            self.assertTrue(dest_rel.startswith("externals/lead-"))
            self.assertEqual((sess / dest_rel).read_bytes(), b"NEW-CONTENT-VERSION-2")

            # XML repointed to the non-colliding file
            root = ET.parse(ardour_file).getroot()
            self.assertEqual(root.find("./Sources/Source").get("name"), dest_rel)

    def test_missing_session_dir_raises(self):
        with self.assertRaises(FileNotFoundError):
            collect_all_and_save("/nonexistent/hypnomix/session/dir")

    def test_lv2_state_ttl_absolute_outside_sf2_is_collected_and_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ext_dir = base / "external_kits"
            ext_dir.mkdir()
            ext_sf2 = ext_dir / "custom_kit.sf2"
            ext_sf2.write_bytes(b"RIFF-custom-sf2-bytes")
            old_sf2 = ext_dir / "old_kit.sf2"
            old_sf2.write_bytes(b"RIFF-old-sf2-bytes")

            sess = base / "StudioSong"
            sess.mkdir()
            (sess / "StudioSong.ardour").write_text(
                _make_session_xml("", state_dir="state2"),
                encoding="utf-8",
            )
            # Older state1 should be ignored because <lv2 state-dir="state2">
            DK.write_lv2_state(sess, "11", str(old_sf2), state_dir="state1")
            sdir2 = DK.write_lv2_state(sess, "11", str(ext_sf2), state_dir="state2")
            self.assertIn(f"<{ext_sf2.as_uri()}>", (sdir2 / "state.ttl").read_text(encoding="utf-8"))

            summary = collect_all_and_save(sess)

            self.assertEqual(len(summary["copied"]), 1)
            self.assertEqual(summary["copied"][0]["source"], str(ext_sf2.resolve()))
            self.assertEqual(summary["copied"][0]["dest"], "externals/custom_kit.sf2")
            self.assertEqual(summary["missing"], [])

            copied_sf2 = sess / "externals" / "custom_kit.sf2"
            self.assertTrue(copied_sf2.is_file())
            self.assertEqual(copied_sf2.read_bytes(), b"RIFF-custom-sf2-bytes")
            self.assertFalse((sess / "externals" / "old_kit.sf2").exists())

            ttl_after = (sdir2 / "state.ttl").read_text(encoding="utf-8")
            self.assertIn(f"<{DK.KIT_PLAYER_URI}:sf2file> <../../../externals/custom_kit.sf2>", ttl_after)
            self.assertTrue((sdir2 / "../../../externals/custom_kit.sf2").resolve().is_file())
            # Old state1 was not touched
            self.assertIn(f"<{old_sf2.as_uri()}>", (sess / "plugins/11/state1/state.ttl").read_text(encoding="utf-8"))

    def test_lv2_state_ttl_session_relative_is_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sess = base / "LocalSong"
            (sess / "externals").mkdir(parents=True)
            (sess / "externals" / "default-drum-kit.sf2").write_bytes(b"RIFF-local-kit")
            (sess / "LocalSong.ardour").write_text(
                _make_session_xml("", state_dir="state1"),
                encoding="utf-8",
            )
            sdir = DK.write_lv2_state(sess, "11", "externals/default-drum-kit.sf2", state_dir="state1")
            ttl_path = sdir / "state.ttl"
            before_text = ttl_path.read_text(encoding="utf-8")
            before_mtime = ttl_path.stat().st_mtime_ns

            summary = collect_all_and_save(sess)

            self.assertEqual(summary["copied"], [])
            self.assertEqual(summary["missing"], [])
            self.assertEqual(summary["already_local"], ["externals/default-drum-kit.sf2"])
            self.assertEqual(ttl_path.read_text(encoding="utf-8"), before_text)
            self.assertEqual(ttl_path.stat().st_mtime_ns, before_mtime)

    def test_lv2_state_ttl_path_with_spaces_round_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ext_dir = base / "My SoundFonts"
            ext_dir.mkdir()
            ext_sf2 = ext_dir / "Big Studio Kit.sf2"
            ext_sf2.write_bytes(b"RIFF-spaced-kit-data")

            sess = base / "SpaceSong"
            sess.mkdir()
            (sess / "SpaceSong.ardour").write_text(
                _make_session_xml("", state_dir="state3"),
                encoding="utf-8",
            )
            sdir = DK.write_lv2_state(sess, "11", str(ext_sf2), state_dir="state3")
            ttl_path = sdir / "state.ttl"

            # First collect copies into externals/ and percent-encodes via drum_kit._ttl_path_uri
            summary1 = collect_all_and_save(sess)
            self.assertEqual(len(summary1["copied"]), 1)
            self.assertEqual(summary1["copied"][0]["dest"], "externals/Big Studio Kit.sf2")
            self.assertEqual(summary1["missing"], [])

            local_sf2 = sess / "externals" / "Big Studio Kit.sf2"
            self.assertTrue(local_sf2.is_file())
            self.assertEqual(local_sf2.read_bytes(), b"RIFF-spaced-kit-data")

            expected_uri = DK._ttl_path_uri(sess, sdir, "externals/Big Studio Kit.sf2")
            self.assertEqual(expected_uri, "../../../externals/Big%20Studio%20Kit.sf2")
            ttl_after_1 = ttl_path.read_text(encoding="utf-8")
            self.assertIn(f"<{DK.KIT_PLAYER_URI}:sf2file> <{expected_uri}>", ttl_after_1)

            # Remove the outside original and re-run Collect All: must round-trip as already_local
            ext_sf2.unlink()
            before_mtime = ttl_path.stat().st_mtime_ns
            summary2 = collect_all_and_save(sess)
            self.assertEqual(summary2["copied"], [])
            self.assertEqual(summary2["missing"], [])
            self.assertEqual(summary2["already_local"], ["externals/Big Studio Kit.sf2"])
            self.assertEqual(ttl_path.read_text(encoding="utf-8"), ttl_after_1)
            self.assertEqual(ttl_path.stat().st_mtime_ns, before_mtime)

    def test_lv2_state_ttl_collision_and_external_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ext_dir = base / "ext"
            ext_dir.mkdir()
            ext_v2 = ext_dir / "kit.sf2"
            ext_v2.write_bytes(b"RIFF-kit-v2")
            ext_linked = ext_dir / "linked kit.sf2"
            ext_linked.write_bytes(b"RIFF-linked-kit")

            sess = base / "CollisionSong"
            (sess / "externals").mkdir(parents=True)
            existing = sess / "externals" / "kit.sf2"
            existing.write_bytes(b"RIFF-kit-v1")
            sym = sess / "externals" / "linked kit.sf2"
            try:
                sym.symlink_to(ext_linked)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks are not permitted in this environment")

            (sess / "CollisionSong.ardour").write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<Session version="7003" name="CollisionSong" sample-rate="48000">\n'
                '  <Sources/>\n'
                '  <Routes>\n'
                '    <Route id="10" name="Drums A">\n'
                '      <Processor id="11" type="lv2" unique-id="urn:ardour:a-fluidsynth">\n'
                '        <lv2 state-dir="state2"/>\n'
                '      </Processor>\n'
                '    </Route>\n'
                '    <Route id="20" name="Drums B">\n'
                '      <Processor id="21" type="lv2" unique-id="urn:ardour:a-fluidsynth">\n'
                '        <lv2 state-dir="state2"/>\n'
                '      </Processor>\n'
                '    </Route>\n'
                '  </Routes>\n'
                '</Session>\n',
                encoding="utf-8",
            )
            sdir11 = DK.write_lv2_state(sess, "11", str(ext_v2), state_dir="state2")
            sdir21 = DK.write_lv2_state(sess, "21", "externals/linked kit.sf2", state_dir="state2")

            summary = collect_all_and_save(sess)

            # Collision preserved v1 and wrote hash-suffixed v2 + rewrote state.ttl
            self.assertEqual(existing.read_bytes(), b"RIFF-kit-v1")
            v2_entry = next(c for c in summary["copied"] if c["source"] == str(ext_v2.resolve()))
            self.assertTrue(v2_entry["dest"].startswith("externals/kit-"))
            self.assertEqual((sess / v2_entry["dest"]).read_bytes(), b"RIFF-kit-v2")
            self.assertIn(f"<../../../{v2_entry['dest']}>", (sdir11 / "state.ttl").read_text(encoding="utf-8"))

            # Symlink pointing outside session was materialized into a real local copy
            self.assertFalse(sym.is_symlink())
            self.assertTrue(sym.is_file())
            ext_linked.unlink()
            self.assertEqual(sym.read_bytes(), b"RIFF-linked-kit")
            self.assertIn("<../../../externals/linked%20kit.sf2>", (sdir21 / "state.ttl").read_text(encoding="utf-8"))

    def test_ttl_uri_to_path_decodes_windows_file_uris_and_drive_paths(self):
        from hypnomix.project.collect_all import _ttl_uri_to_path

        state_dir = Path("/session/plugins/11/state1")
        for uri, expected in (
            ("file:///C:/Users/alice/My%20Kits/Big%20Kit.sf2", "C:/Users/alice/My Kits/Big Kit.sf2"),
            ("file:///C%3A/Users/alice/kit.sf2", "C:/Users/alice/kit.sf2"),
            ("file://localhost/D:/Audio/kit.sf2", "D:/Audio/kit.sf2"),
            ("file://C:/Users/alice/kit.sf2", "C:/Users/alice/kit.sf2"),
            (r"file://C:\Users\alice\kit.sf2", r"C:\Users\alice\kit.sf2"),
            (r"C:\Users\alice\kit.sf2", r"C:\Users\alice\kit.sf2"),
            ("C:/Users/alice/kit.sf2", "C:/Users/alice/kit.sf2"),
        ):
            got = _ttl_uri_to_path(uri, state_dir)
            self.assertIsNotNone(got, uri)
            p, is_abs = got
            self.assertTrue(is_abs, uri)
            self.assertEqual(str(p), str(Path(expected)), uri)
        self.assertIsNone(_ttl_uri_to_path("file://remote-host/share/kit.sf2", state_dir))
        self.assertIsNone(_ttl_uri_to_path("http://example.org/kit.sf2", state_dir))


@unittest.skipUnless(EXPORT_RUN and os.access(EXPORT_RUN, os.X_OK),
                     "SKIPPED: set HYPNOMIX_EXPORT_RUN to session_utils/run to test hypnomix9-export")
class CollectAllLv2ExportLiveTest(unittest.TestCase):
    def test_collected_outside_sf2_exports_audibly_after_move(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import test_drum_kit_state as TDKS
        from hypnomix.project import als2ardour as A

        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            als_dir = td / "als"
            als_dir.mkdir()
            als = TDKS._drum_als(als_dir)
            sess = td / "CollectSong"
            A.convert(als, sess, log=lambda *_: None)

            # Move the SoundFont outside the session into a path with spaces,
            # switch the plugin to state2 pointing to that outside file, and remove XML <State>.
            outside_dir = td / "My External Kits"
            outside_dir.mkdir()
            outside_sf2 = outside_dir / "Studio Kit.sf2"
            orig_sf2 = sess / "externals" / "default-drum-kit.sf2"
            shutil.move(str(orig_sf2), str(outside_sf2))

            ardour_file = sess / "CollectSong.ardour"
            tree = ET.parse(ardour_file)
            root = tree.getroot()
            proc = next(p for p in root.iter("Processor") if p.get("unique-id") == DK.KIT_PLAYER_URI)
            proc_id = proc.get("id")
            lv2 = proc.find("lv2")
            lv2.set("state-dir", "state2")
            old_state = lv2.find("State")
            if old_state is not None:
                lv2.remove(old_state)
            tree.write(ardour_file, encoding="UTF-8", xml_declaration=True)
            shutil.rmtree(sess / "plugins" / proc_id / "state1")
            sdir2 = DK.write_lv2_state(sess, proc_id, str(outside_sf2), state_dir="state2")

            summary = collect_all_and_save(sess)
            self.assertEqual(len(summary["copied"]), 1)
            self.assertEqual(summary["copied"][0]["dest"], "externals/Studio Kit.sf2")
            self.assertIn("<../../../externals/Studio%20Kit.sf2>", (sdir2 / "state.ttl").read_text(encoding="utf-8"))

            # Delete the outside original and move the session to a new folder with spaces
            shutil.rmtree(outside_dir)
            moved = td / "Moved Elsewhere" / "CollectSong"
            shutil.copytree(sess, moved)
            shutil.rmtree(sess)

            wav = td / "collected_export.wav"
            res = subprocess.run(
                [EXPORT_RUN, "hypnomix9-export", "-o", str(wav), str(moved), "CollectSong"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertGreater(TDKS._peak_db(wav), -30.0)
            self.assertGreater(TDKS._peak_db(wav, 0.0, 0.25), -30.0)


class DawCollectAllEndpointTests(unittest.TestCase):
    def test_daw_handle_post_collect_all(self):
        from hypnomix.app import daw

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ext_wav = base / "ext.wav"
            ext_wav.write_bytes(b"ext-bytes")
            sess = base / "MySess"
            sess.mkdir()
            (sess / "MySess.ardour").write_text(
                _make_session_xml(f'<Source name="{ext_wav}" id="1"/>'),
                encoding="utf-8",
            )

            code, payload = daw.handle_post("/api/daw/collect-all", {"session": str(sess), "save": False})
            self.assertEqual(code, 200)
            self.assertTrue(payload["ok"])
            self.assertEqual(len(payload["copied"]), 1)
            self.assertEqual(payload["missing"], [])


class TemplatesAssetsTests(unittest.TestCase):
    def test_index_and_templates_js_wiring(self):
        html = (REPO / "hypnomix" / "app" / "daw" / "index.html").read_text(encoding="utf-8")
        self.assertIn('src="js/templates.js"', html)
        self.assertIn('id="btnTemplates"', html)
        self.assertIn('id="btnCollectAll"', html)

        js = (REPO / "hypnomix" / "app" / "daw" / "js" / "templates.js").read_text(encoding="utf-8")
        self.assertIn("HX.templates", js)
        self.assertIn("hx_default_template", js)
        self.assertIn("/api/daw/collect-all", js)
        for name in ("Empty", "Band", "Vocal + Beat", "Electronic", "Podcast"):
            self.assertIn(name, js)

    def test_docs_updated(self):
        wiki = (REPO / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        self.assertIn("Collect All and Save", wiki)
        self.assertIn("New from Template", wiki)

        app_md = (REPO / "docs" / "APP.md").read_text(encoding="utf-8")
        self.assertIn("/api/daw/collect-all", app_md)
        self.assertIn("hx_default_template", app_md)


if __name__ == "__main__":
    unittest.main()
