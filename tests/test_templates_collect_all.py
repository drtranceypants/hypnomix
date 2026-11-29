import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.project.collect_all import collect_all_and_save

REPO = Path(__file__).resolve().parent.parent


def _make_session_xml(sources_xml: str, lv2_values_xml: str = "") -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Session version="7003" name="TestSong" sample-rate="48000">\n'
        f'  <Sources>{sources_xml}</Sources>\n'
        '  <Routes>\n'
        '    <Route id="10" name="Drums">\n'
        '      <Processor id="11" type="lv2" unique-id="urn:ardour:a-fluidsynth">\n'
        f'        <lv2><State>{lv2_values_xml}</State></lv2>\n'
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
