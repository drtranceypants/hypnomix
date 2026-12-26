"""DAW mode: the time signature and track colours read from the saved session file (/api/daw/meta)."""
import tempfile, unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW, daw_meta

SESSION = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7003" name="Song" sample-rate="48000">
  <Routes>
    <Route version="7003" id="23" name="Master">
      <PresentationInfo order="0" flags="MasterOut,OrderSet" color="0"/>
    </Route>
    <Route version="7003" id="149" name="Bass">
      <PresentationInfo order="1" flags="AudioTrack,OrderSet" color="3651572479"/>
    </Route>
  </Routes>
  <TempoMap superclocks-per-second="282240000">
    <Tempos><Tempo npm="92.5" enpm="92.5" note-type="4" type="Constant" sclock="0" quarters="0:0" bbt="1|1|0"/></Tempos>
    <Meters><Meter note-value="8" divisions-per-bar="6" sclock="0" quarters="0:0" bbt="1|1|0"/></Meters>
  </TempoMap>
</Session>
"""


class Meta(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "Song"
        self.dir.mkdir()
        (self.dir / "Song.ardour").write_text(SESSION, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_meter_tempo_and_colours(self):
        m = daw_meta.read(self.dir)                     # a folder works, like --session
        self.assertEqual(m["meter"], [6, 8])
        self.assertEqual(m["tempo"], 92.5)
        self.assertEqual(m["colors"], {"149": "#d9a692"})   # 0xD9A692FF; colour 0 (none chosen) is left out

    def test_route(self):
        with mock.patch.object(DW.ENGINE, "session", str(self.dir / "Song.ardour")), mock.patch.object(DW.ENGINE, "new", None):
            code, body = DW.handle_post("/api/daw/meta", {})
        self.assertEqual(code, 200)
        self.assertEqual(body["meter"], [6, 8])
        with mock.patch.object(DW.ENGINE, "session", None), mock.patch.object(DW.ENGINE, "new", None):
            code, body = DW.handle_post("/api/daw/meta", {})
        self.assertEqual(code, 404)


class ClipColours(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="hypnomix-")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "Song"
        self.dir.mkdir()
        self.song = self.dir / "Song.ardour"
        self.song.write_text('<Session><Region name="A" muted="0" id="70"/><Region name="B" id="71"/></Session>', encoding="utf-8")

    def test_they_are_kept_in_the_songs_folder(self):
        daw_meta.set_clip_colours(self.song, {"70": "#AA0011", "71": "#00ff00", "x/..": "#000000", "72": "red"})
        self.assertEqual(daw_meta.clip_colours(self.dir), {"70": "#aa0011", "71": "#00ff00"})
        self.assertEqual(daw_meta.set_clip_colours(self.song, {"71": None}), {"70": "#aa0011"})
        (self.dir / daw_meta.COLOURS_FILE).write_text("[broken", encoding="utf-8")
        self.assertEqual(daw_meta.clip_colours(self.song), {})

    def test_an_id_that_was_never_saved_gives_its_colour_to_no_later_clip(self):
        daw_meta.set_clip_colours(self.song, {"70": "#aa0011", "99": "#00ff00"})
        daw_meta.forget_unsaved(self.song)
        self.assertEqual(daw_meta.clip_colours(self.song), {"70": "#aa0011"})

    def test_what_a_frozen_track_was_like_is_kept_for_as_long_as_its_rendered_track_is_in_the_song(self):
        self.song.write_text('<Session><Region name="A" id="70"/><Route version="7" id="5" name="M"/><Route id="6" name="M (Frozen)"/></Session>', encoding="utf-8")
        kept = {"5": {"bounceTrackId": "6", "prevMute": False, "prevBypassed": [{"index": 0}]}}
        daw_meta.set_frozen_tracks(self.song, dict(kept, **{"8": {"bounceTrackId": "9"}}))
        daw_meta.forget_unsaved(self.song)
        self.assertEqual(daw_meta.with_own({}, self.song), {"clip_colors": {}, "midiFreeze": kept})
        with self.assertRaises(ValueError):
            daw_meta.set_frozen_tracks(self.song, ["x"])

    def test_the_route_answers_for_the_open_song_only(self):
        old = DW.ENGINE.session
        self.addCleanup(setattr, DW.ENGINE, "session", old)
        DW.ENGINE.session = str(self.song)
        code, r = DW.handle_post("/api/daw/clip-colors", {"session": str(self.song), "colors": {"70": "#aa0011"}})
        self.assertEqual((code, r["clip_colors"]), (200, {"70": "#aa0011"}))
        self.assertEqual(DW.handle_post("/api/daw/meta", {})[1]["clip_colors"], {"70": "#aa0011"})
        self.assertEqual(DW.handle_post("/api/daw/clip-colors", {"session": "/other/Song.ardour", "colors": {"70": None}})[0], 409)
        self.assertEqual(daw_meta.clip_colours(self.song), {"70": "#aa0011"})


if __name__ == "__main__":
    unittest.main()
