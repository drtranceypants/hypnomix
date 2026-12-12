"""The Chord Track's key becomes the song key when the song names none, and keys are named the way musicians write them.

Bug from the 1.7.0 videos: with the Chord Track in Db major, the Piano Roll's key box still showed "A Minor (Aeolian)",
the stand-in the top bar keeps when a song has no key of its own, and the top bar named the key "C# Major".

Browser test (Playwright); skipped without it, except in the CI browser job (HX_BROWSER_JOB=1).
"""
from __future__ import annotations

import json
import unittest

import tests.test_browser_chaos_and_perf_v170 as _chaos  # module import, so its test class is not collected here too


@unittest.skipUnless(_chaos.HAVE_PW or _chaos.REQUIRED, "Playwright is not installed (pip install playwright)")
class SongKeyFromChordTrack(unittest.TestCase):
    setUpClass = classmethod(_chaos.BrowserChaosAndPerf.setUpClass.__func__)
    tearDownClass = classmethod(_chaos.BrowserChaosAndPerf.tearDownClass.__func__)
    open_app = _chaos.BrowserChaosAndPerf.open_app

    def _route_chord_track(self, page, key):
        page.route("**/api/daw/chord-track/get", lambda r: r.fulfill(
            status=200, content_type="application/json",
            body=json.dumps({"ok": True, "key": key,
                             "chords": [{"id": "a", "beat": 0, "len": 4, "root": "Db", "quality": "maj"}]})))

    def test_chord_track_key_replaces_the_stand_in_but_not_a_chosen_key(self):
        page, events = self.open_app(1440, 900)
        self._route_chord_track(page, "Db major")
        # a song with no key of its own: the top bar shows a stand-in, marked as such
        self.assertTrue(page.evaluate("!!HX.S.session._keyDefault"))
        page.evaluate("HX.S.session.dir = '/tmp/hx-song-key-test'")
        page.evaluate("HX.chordTrack.reload()")
        page.wait_for_function("HX.getSongKey().root === 1", timeout=5000)
        k = page.evaluate("HX.getSongKey()")
        self.assertEqual((k["root"], k["scaleId"], k["label"]), (1, "major", "Db Major"))
        self.assertEqual(page.evaluate("[HX.S.session.key, !!HX.S.session._keyDefault]"), ["Db", False])

        # a key the user chose stays when the Chord Track reloads
        page.evaluate("HX.setSongKey(7, 'major')")
        page.evaluate("HX.chordTrack.reload()")
        page.wait_for_timeout(500)
        self.assertEqual(page.evaluate("HX.getSongKey().label"), "G Major")

    def test_keys_are_named_with_flats_where_musicians_use_them(self):
        page, _ = self.open_app(1440, 900)
        names = page.evaluate("""[[1,'major'],[10,'minor'],[6,'major'],[1,'minor'],[3,'major'],[9,'minor']]
            .map(([r, s]) => (HX.setSongKey(r, s), HX.getSongKey().label))""")
        self.assertEqual(names, ["Db Major", "Bb Minor", "F# Major", "C# Minor", "Eb Major", "A Minor"])


if __name__ == "__main__":
    unittest.main()
