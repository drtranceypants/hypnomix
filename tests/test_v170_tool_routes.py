"""Tune & Align and Chord Track routes mounted in server.py (v1.7.0): token, path guards, real round trips."""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from hypnomix.app import server as S


class V170ToolRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.env = mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": cls.td.name})
        cls.env.start()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        cls.port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(cls.port)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.env.stop()
        cls.td.cleanup()

    def req(self, method, path, body=None, token=True):
        h = {"X-Hypnomix": S.TOKEN} if token else {}
        data = None
        if body is not None:
            h["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_needs_the_token(self):
        self.assertEqual(self.req("GET", "/api/daw/chord-track/genres", token=False)[0], 403)
        self.assertEqual(self.req("POST", "/api/daw/chord-track/starter", {}, token=False)[0], 403)

    def test_genres_and_starter(self):
        code, body = self.req("GET", "/api/daw/chord-track/genres")
        self.assertEqual(code, 200, body)
        self.assertGreaterEqual(len(body["genres"]), 12)
        code, body = self.req("POST", "/api/daw/chord-track/starter", {"genre": "pop-ballad", "key": "G major"})
        self.assertEqual(code, 200, body)
        self.assertTrue(body["chords"])

    def test_transpose_route(self):
        chords = [{"start_beat": 0, "duration_beats": 4, "root": "Bb", "quality": "maj", "bass": "Ab"},
                  {"start_beat": 4, "duration_beats": 4, "root": "G", "quality": "min"}]
        code, body = self.req("POST", "/api/daw/chord-track/transpose", {"chords": chords, "semitones": 2, "key": "Bb major"})
        self.assertEqual(code, 200, body)
        self.assertEqual([c["label"] for c in body["chords"]], ["C/Bb", "Am"])
        self.assertEqual(body["key"], "C major")
        code, body = self.req("POST", "/api/daw/chord-track/transpose", {"chords": chords, "semitones": -2, "key": "Bb major"})
        self.assertEqual(body["key"], "Ab major")
        self.assertEqual([c["label"] for c in body["chords"]], ["Ab/Gb", "Fm"])
        self.assertEqual(self.req("POST", "/api/daw/chord-track/transpose", {"chords": chords, "semitones": 40})[0], 400)
        self.assertEqual(self.req("POST", "/api/daw/chord-track/transpose", {"chords": chords, "semitones": 2}, token=False)[0], 403)

    def test_save_and_get_need_a_session_folder(self):
        self.assertEqual(self.req("POST", "/api/daw/chord-track/save", {"session": "/no/such/dir", "chords": []})[0], 400)
        code, _ = self.req("POST", "/api/daw/chord-track/save", {"session": self.td.name, "chords": [], "key": "C major"})
        self.assertEqual(code, 200)
        code, body = self.req("POST", "/api/daw/chord-track/get", {"session": self.td.name})
        self.assertEqual((code, body["key"]), (200, "C major"))

    def test_output_extension_is_checked(self):
        code, body = self.req("POST", "/api/daw/tune-align/apply", {"path": "/a.wav", "out": "/tmp/x.txt", "edits": []})
        self.assertEqual(code, 400)
        self.assertIn(".wav", body["error"])
        self.assertEqual(self.req("POST", "/api/daw/chord-track/midi", {"chords": [], "bpm": 120, "out": "/tmp/x.wav"})[0], 400)

    def test_chord_midi_options_are_validated(self):
        chords = [{"start_beat": 0, "duration_beats": 4, "root": "C", "quality": "maj"}]
        code, body = self.req("POST", "/api/daw/chord-track/midi", {"chords": chords, "bpm": 120, "pattern": "arp_up", "rate": "1/16", "voicing": "open"})
        self.assertEqual(code, 200)
        self.assertEqual(len(body["notes"]), 16)
        self.assertEqual(self.req("POST", "/api/daw/chord-track/midi", {"chords": chords, "bpm": 1, "out": "/tmp/a.mid"})[0], 400)
        self.assertEqual(self.req("POST", "/api/daw/chord-track/midi", {"chords": chords, "bpm": 1e309})[0], 400)
        for bad in ({"voicing": "x"}, {"pattern": "x"}, {"octave": 99}, {"velocity": 0}, {"rate": "1/4"}):
            self.assertEqual(self.req("POST", "/api/daw/chord-track/midi", dict({"chords": chords, "bpm": 120}, **bad))[0], 400, bad)

    def test_bad_input_is_400_and_wrong_method_405(self):
        self.assertEqual(self.req("POST", "/api/daw/tune-align/analyze", {})[0], 400)
        self.assertEqual(self.req("POST", "/api/daw/chord-track/genres", {})[0], 405)
        self.assertEqual(self.req("POST", "/api/daw/chord-track/nope", {})[0], 404)

    def test_audio_path_is_checked(self):
        for bad in ("/etc/passwd", "relative.wav", "/no/such/file.wav", 7):
            code, body = self.req("POST", "/api/daw/tune-align/preview", {"path": bad, "edits": []})
            self.assertEqual(code, 400, (bad, body))
        junk = os.path.join(self.td.name, "junk.wav")
        with open(junk, "wb") as f:
            f.write(b"not audio at all" * 10)
        code, body = self.req("POST", "/api/daw/tune-align/preview", {"path": junk, "edits": []})
        self.assertEqual(code, 400, body)

    def test_a_clip_named_by_its_file_alone_is_found_in_the_session(self):
        # the engine names a clip's file without its folder; the route finds it in the session's audio folders
        import math, struct, wave
        sess = os.path.join(self.td.name, "Song")
        af = os.path.join(sess, "interchange", "Song", "audiofiles")
        os.makedirs(af, exist_ok=True)
        with wave.open(os.path.join(af, "Lead Vocal.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 220 * i / 44100))) for i in range(44100)))
        code, body = self.req("POST", "/api/daw/tune-align/analyze", {"path": "Lead Vocal.wav", "session_dir": sess})
        self.assertEqual(code, 200, body)
        for bad in ("../Lead Vocal.wav", "Missing.wav"):           # no climbing out, and a name not in the session is refused
            code, body = self.req("POST", "/api/daw/tune-align/analyze", {"path": bad, "session_dir": sess})
            self.assertEqual(code, 400, (bad, body))

    def test_align_guide_path_is_checked_too(self):
        for bad in ("/etc/passwd", "relative.wav", "/no/such/file.wav", 7, None):
            code, body = self.req("POST", "/api/daw/tune-align/align", {"guide": bad, "notes": []})
            self.assertEqual(code, 400, (bad, body))
        code, body = self.req("POST", "/api/daw/tune-align/align", {"guide_onsets": [0.5, 1.0], "notes": []})
        self.assertEqual(code, 200, body)


if __name__ == "__main__":
    unittest.main()
