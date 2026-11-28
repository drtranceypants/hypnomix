"""Browser Places: server security (path escapes, symlinks out, non-audio, missing folders) and page drag/preview tests."""
import os
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from hypnomix.app import daw as DW
from tests.test_daw_keys import TRACKS, run_js


def _write_wav(path, sr=48000, frames=4800):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"\x00\x00" * frames)


def _write_flac_header(path, sr=44100, total_samples=44100):
    # Minimal fLaC magic + STREAMINFO block (type 0, last-block=1, len=34)
    hdr = bytearray(4 + 4 + 34)
    hdr[0:4] = b"fLaC"
    hdr[4] = 0x80  # last metadata block, type 0 (STREAMINFO)
    hdr[5:8] = (34).to_bytes(3, "big")
    # bytes 18..25: 20-bit sample rate, 3-bit channels-1, 5-bit bps-1, 36-bit total samples
    hdr[18] = (sr >> 12) & 0xFF
    hdr[19] = (sr >> 4) & 0xFF
    hdr[20] = ((sr & 0x0F) << 4) | 0x00
    hdr[21] = (15 << 4) | ((total_samples >> 32) & 0x0F)
    hdr[22:26] = (total_samples & 0xFFFFFFFF).to_bytes(4, "big")
    Path(path).write_bytes(bytes(hdr))


def _write_aiff_header(path, sr=48000, frames=24000):
    # Minimal FORM/AIFF + COMM chunk (18 bytes)
    # 80-bit IEEE 754 extended for 48000: exp=16398 (0x400E), mant=0xBB80000000000000
    comm = struct.pack(">hIhHQ", 1, frames, 16, 0x400E, 0xBB80000000000000)
    form = b"FORM" + struct.pack(">I", 4 + 8 + len(comm)) + b"AIFF" + b"COMM" + struct.pack(">I", len(comm)) + comm
    Path(path).write_bytes(form)


class TestPlacesServerSecurity(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._old_home = os.environ.get("HYPNOMIX_HOME")
        os.environ["HYPNOMIX_HOME"] = str(self.root / "hm")
        self._old_session = DW.ENGINE.session
        self._old_new = DW.ENGINE.new

        # Session folder with interchange/<stem>/audiofiles
        self.sess_dir = self.root / "Demo"
        self.sess_audio = self.sess_dir / "interchange" / "Demo" / "audiofiles"
        self.sess_audio.mkdir(parents=True)
        (self.sess_dir / "Demo.ardour").write_text("<Session/>", encoding="utf-8")
        _write_wav(self.sess_audio / "lead.wav", sr=48000, frames=48000)
        DW.ENGINE.session = str(self.sess_dir / "Demo.ardour")
        DW.ENGINE.new = None

        # User Place folder + outside folder for escape tests
        self.place_dir = self.root / "samples"
        self.place_dir.mkdir()
        _write_wav(self.place_dir / "kick.wav", sr=48000, frames=9600)
        _write_flac_header(self.place_dir / "snare.flac", sr=44100, total_samples=44100)
        _write_aiff_header(self.place_dir / "hat.aif", sr=48000, frames=24000)
        (self.place_dir / "loop.mp3").write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00")
        (self.place_dir / "notes.txt").write_text("not audio", encoding="utf-8")

        self.outside = self.root / "outside"
        self.outside.mkdir()
        _write_wav(self.outside / "secret.wav", sr=48000, frames=4800)
        (self.outside / "secret.txt").write_text("secret", encoding="utf-8")

        os.symlink(self.outside / "secret.wav", self.place_dir / "escape_audio.wav")
        os.symlink(self.outside / "secret.txt", self.place_dir / "escape_txt.wav")

        added = DW.place_add(str(self.place_dir), "Drums")
        self.user_id = next(p["id"] for p in added["places"] if p["kind"] == "user")

    def tearDown(self):
        DW.ENGINE.session = self._old_session
        DW.ENGINE.new = self._old_new
        if self._old_home is None:
            os.environ.pop("HYPNOMIX_HOME", None)
        else:
            os.environ["HYPNOMIX_HOME"] = self._old_home
        self._tmp.cleanup()

    def test_places_list_and_persistence(self):
        code, body = DW.handle_get("/api/daw/places", {}, "tok")
        self.assertEqual(code, 200)
        ids = [p["id"] for p in body["places"]]
        self.assertIn("session", ids)
        self.assertIn(self.user_id, ids)
        # Persisted in daw.json
        conf = DW._conf()
        self.assertEqual(len(conf.get("places", [])), 1)
        self.assertEqual(conf["places"][0]["name"], "Drums")

        # Cannot remove session
        with self.assertRaises(ValueError):
            DW.place_remove("session")
        # Remove user place
        code, res = DW.handle_post("/api/daw/places", {"action": "remove", "id": self.user_id})
        self.assertEqual(code, 200)
        self.assertEqual([p["id"] for p in res["places"]], ["session"])

    def test_list_audio_files_with_metadata_and_no_escapes(self):
        code, body = DW.handle_get("/api/daw/places/files", {"place": self.user_id}, "tok")
        self.assertEqual(code, 200)
        by_name = {f["name"]: f for f in body["files"]}
        self.assertEqual(set(by_name.keys()), {"kick.wav", "snare.flac", "hat.aif", "loop.mp3"})
        self.assertNotIn("notes.txt", by_name)
        self.assertNotIn("escape_audio.wav", by_name)
        self.assertNotIn("escape_txt.wav", by_name)
        self.assertEqual(by_name["kick.wav"]["sample_rate"], 48000)
        self.assertAlmostEqual(by_name["kick.wav"]["duration"], 0.2, places=2)
        self.assertEqual(by_name["snare.flac"]["sample_rate"], 44100)
        self.assertAlmostEqual(by_name["snare.flac"]["duration"], 1.0, places=2)
        self.assertEqual(by_name["hat.aif"]["sample_rate"], 48000)
        self.assertAlmostEqual(by_name["hat.aif"]["duration"], 0.5, places=2)

    def test_stream_valid_audio_files(self):
        for fname, ctype in [("kick.wav", "audio/wav"), ("snare.flac", "audio/flac"), ("hat.aif", "audio/aiff"), ("loop.mp3", "audio/mpeg")]:
            res = DW.handle_get("/api/daw/places/audio", {"place": self.user_id, "file": fname}, "tok")
            self.assertEqual(res[0], 200, fname)
            self.assertEqual(res[2], ctype, fname)
            self.assertGreater(len(res[1]), 0, fname)

    def test_security_refuses_dotdot_escapes_symlinks_non_audio_and_missing(self):
        # ../ escape
        res = DW.handle_get("/api/daw/places/audio", {"place": self.user_id, "file": "../outside/secret.wav"}, "tok")
        self.assertEqual(res[0], 403)
        # absolute path
        res = DW.handle_get("/api/daw/places/audio", {"place": self.user_id, "file": str(self.outside / "secret.wav")}, "tok")
        self.assertEqual(res[0], 403)
        # symlink pointing outside Place
        res = DW.handle_get("/api/daw/places/audio", {"place": self.user_id, "file": "escape_audio.wav"}, "tok")
        self.assertEqual(res[0], 403)
        res = DW.handle_get("/api/daw/places/audio", {"place": self.user_id, "file": "escape_txt.wav"}, "tok")
        self.assertEqual(res[0], 403)
        # non-audio file inside Place
        res = DW.handle_get("/api/daw/places/audio", {"place": self.user_id, "file": "notes.txt"}, "tok")
        self.assertEqual(res[0], 403)
        # missing file
        res = DW.handle_get("/api/daw/places/audio", {"place": self.user_id, "file": "does_not_exist.wav"}, "tok")
        self.assertEqual(res[0], 404)
        # unknown place
        res = DW.handle_get("/api/daw/places/files", {"place": "nope"}, "tok")
        self.assertEqual(res[0], 404)
        # missing folder on disk
        import shutil
        shutil.rmtree(self.place_dir)
        res = DW.handle_get("/api/daw/places/files", {"place": self.user_id}, "tok")
        self.assertEqual(res[0], 404)
        res = DW.handle_get("/api/daw/places/audio", {"place": self.user_id, "file": "kick.wav"}, "tok")
        self.assertEqual(res[0], 404)


    def test_preview_over_http_answers_byte_ranges_and_refuses_escapes(self):
        import threading
        import urllib.error
        import urllib.parse
        import urllib.request
        from http.server import ThreadingHTTPServer
        from hypnomix.app import server as SV
        srv = ThreadingHTTPServer(("127.0.0.1", 0), SV.make_handler(0))
        port = srv.server_address[1]
        srv.RequestHandlerClass = SV.make_handler(port)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{port}/api/daw/places/audio?place={self.user_id}&file="

        def get(fname, headers=None):
            req = urllib.request.Request(base + urllib.parse.quote(fname), headers=headers or {})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, r.read(), r.headers
            except urllib.error.HTTPError as e:
                return e.code, e.read(), e.headers

        whole = (self.place_dir / "kick.wav").read_bytes()
        code, data, h = get("kick.wav")
        self.assertEqual((code, data, h.get("Accept-Ranges")), (200, whole, "bytes"))
        code, data, h = get("kick.wav", {"Range": "bytes=0-99"})
        self.assertEqual((code, data), (206, whole[:100]))
        self.assertEqual(h.get("Content-Range"), f"bytes 0-99/{len(whole)}")
        code, data, _ = get("kick.wav", {"Range": "bytes=-10"})
        self.assertEqual((code, data), (206, whole[-10:]))
        self.assertEqual(get("kick.wav", {"Range": f"bytes={len(whole)}-"})[0], 416)
        self.assertEqual(get("../outside/secret.wav")[0], 403)
        self.assertEqual(get("escape_audio.wav", {"Range": "bytes=0-9"})[0], 403)

    def test_listing_a_big_folder_is_bounded_and_says_truncated(self):
        from unittest import mock
        deep = self.place_dir
        for i in range(4):
            deep = deep / f"d{i}"
            deep.mkdir()
            _write_wav(deep / f"deep{i}.wav")
        with mock.patch.object(DW, "MAX_PLACE_DEPTH", 2):
            body = DW.place_files(self.user_id)
        names = {f["name"] for f in body["files"]}
        self.assertTrue(body["truncated"])
        self.assertIn("deep1.wav", names)               # two folders down is still walked
        self.assertNotIn("deep2.wav", names)
        self.assertIn("kick.wav", names)                # the siblings of a cut-off folder are still listed
        with mock.patch.object(DW, "MAX_PLACE_SCAN", 3):
            body = DW.place_files(self.user_id)
        self.assertTrue(body["truncated"])
        self.assertNotIn("deep0.wav", {f["name"] for f in body["files"]})
        body = DW.place_files(self.user_id)
        self.assertFalse(body["truncated"])
        self.assertIn("deep3.wav", {f["name"] for f in body["files"]})


class TestBrowserPage(unittest.TestCase):
    def test_drop_and_enter_import_only_listed_files_in_one_undo_step(self):
        r = run_js(self, TRACKS + r"""
HX.mcp.connected = true;
HX.editBlocked = function () { return null; };
HX.loadFromEngine = function () { return Promise.resolve(); };
HX.arrange = { dirty: false };
HX.S.session.tempo = 120;
HX.S.session.sampleRate = 48000;
HX.S.ui = HX.S.ui || {};
HX.S.ui.trackId = 'a';
HX.pos = function () { return 2; };
HX.BROWSER = { cats: [], places: [], items: {} };
document.createElementNS = function (ns, tag) { return new El(tag); };
El.prototype.appendChild = function (k) { this.append(k); return k; };
El.prototype.pause = function () {};
El.prototype.play = function () { return Promise.resolve(); };
var brRoot = new El('div');
HX.$ = function (s) { return s === '#browser' ? brRoot : null; };
HX.$$ = function () { return []; };
var listed = [{ name: 'kick.wav', rel: 'kits/kick.wav', path: '/listed/kits/kick.wav', ext: 'wav', size: 10, duration: 0.2, sample_rate: 48000 }];
HX.api = { inApp: true, get: function (u) {
  if (u === '/api/daw/places') return Promise.resolve({ places: [{ id: 'u1', name: 'Drums', kind: 'user', path: '/listed', exists: true }] });
  if (u === '/api/daw/places/files?place=u1') return Promise.resolve({ place: 'u1', files: listed, truncated: false });
  return Promise.reject(new Error('unexpected ' + u)); } };
var calls = [];
HX.mcp.call = function (name, args) { calls.push({ name: name, args: args }); return Promise.resolve({ imported: args.paths.slice() }); };
function tick(n) { var p = Promise.resolve(); for (var i = 0; i < n; i++) p = p.then(function () {}); return p; }
function dt(o) { return { types: ['application/x-hypnomix-audio'], getData: function (t) { return t === 'application/x-hypnomix-audio' ? JSON.stringify(o) : ''; } }; }
HX.mountBrowser();
var out = {};
tick(10).then(function () {
  var cat = brRoot.all(function (k) { return k.attrs['data-info'] === 'Drums · /listed'; })[0];
  out.placeShown = !!cat;
  cat.click();
  return tick(10);
}).then(function () {
  out.unlisted = HX.browserDropFile(dt({ path: '/elsewhere/secret.wav', place: 'u1', rel: '../secret.wav' }));
  out.badJson = HX.browserDropFile({ getData: function () { return '{nope'; } });
  var f = HX.browserDropFile(dt({ path: '/elsewhere/forged.wav', place: 'u1', rel: 'kits/kick.wav' }));
  out.dropPath = f && f.path;
  /* what arrange.js does with a drop below the tracks: no target track -> new tracks at the drop beat */
  return HX.importAudio([f.path], { trackId: null, beat: 4 });
}).then(function () {
  out.histAfterDrop = HX.S.history.length;
  var row = brRoot.all(function (k) { return k.attrs.role === 'button' && k.attrs.draggable === 'true'; })[0];
  out.rowTabIndex = row.attrs.tabIndex;
  var ev = row.fire('keydown', { key: 'Enter', target: row });
  out.enterPrevented = !!ev.defaultPrevented;
  return tick(20);
}).then(function () {
  out.calls = calls;
  out.histAfterEnter = HX.S.history.length;
  out.params = HX.S.history.map(function (x) { return x.ops.length + ':' + x.ops[0].param; });
  print(JSON.stringify(out));
});
""", ["store.js", "regions.js", "browser.js"])
        self.assertTrue(r["placeShown"])
        self.assertIsNone(r["unlisted"])
        self.assertIsNone(r["badJson"])
        self.assertEqual(r["dropPath"], "/listed/kits/kick.wav")     # the listed path, never the one the drag data names
        self.assertEqual(r["rowTabIndex"], "0")
        self.assertTrue(r["enterPrevented"])
        self.assertEqual([c["name"] for c in r["calls"]], ["session_import_audio", "session_import_audio"])
        drop, enter = r["calls"][0]["args"], r["calls"][1]["args"]
        self.assertEqual((drop["mode"], drop["paths"], drop["position_samples"]), ("new_tracks", ["/listed/kits/kick.wav"], 96000))
        self.assertNotIn("track_id", drop)
        self.assertEqual((enter["mode"], enter["track_id"], enter["position_samples"]), ("to_track", "a", 48000))
        self.assertEqual((r["histAfterDrop"], r["histAfterEnter"]), (1, 2))
        self.assertEqual(r["params"], ["1:regionImport", "1:regionImport"])

    def test_arrange_drop_imports_the_browser_listed_file(self):
        arr = (Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js" / "arrange.js").read_text(encoding="utf-8")
        i = arr.index("if (isBrowser) {")
        branch = arr[i:arr.index("return;\n      }", i)]
        self.assertIn("HX.browserDropFile(e.dataTransfer)", branch)
        self.assertIn("HX.importAudio([f.path], { trackId: tg.t && tg.t.id, beat: tg.beat })", branch)
        self.assertNotIn("data.path", branch)

    def test_drop_import_calls_session_import_audio_with_one_undo_step(self):
        r = run_js(self, TRACKS + r"""
HX.mcp.connected = true;
HX.editBlocked = function () { return null; };
HX.loadFromEngine = function () { return Promise.resolve(); };
HX.arrange = { dirty: false };
HX.S.session.tempo = 120;
HX.S.session.sampleRate = 48000;
HX.S.session.tracks[0].real = true;
HX.S.session.tracks[0].kind = 'audio';
var calls = [];
HX.mcp.call = function (name, args) {
  calls.push({ name: name, args: args });
  return Promise.resolve({ imported: [args.paths[0]] });
};
HX.importAudio(['/samples/kick.wav'], { trackId: 'a', beat: 4 }).then(function () {
  var h1 = HX.S.history.length;
  return HX.importAudio(['/samples/snare.wav'], { trackId: null, beat: 8 }).then(function () {
    print(JSON.stringify({
      calls: calls,
      histLenAfterFirst: h1,
      histLenAfterSecond: HX.S.history.length,
      firstParam: HX.S.history[0].ops[0].param,
      secondParam: HX.S.history[1].ops[0].param,
    }));
  });
});
""", ["store.js", "regions.js"])
        self.assertEqual(len(r["calls"]), 2)
        self.assertEqual(r["calls"][0]["name"], "session_import_audio")
        self.assertEqual(r["calls"][0]["args"]["mode"], "to_track")
        self.assertEqual(r["calls"][0]["args"]["track_id"], "a")
        self.assertEqual(r["calls"][0]["args"]["position_samples"], 96000)  # 4 beats at 120 BPM = 2s = 96000 samples
        self.assertEqual(r["calls"][1]["name"], "session_import_audio")
        self.assertEqual(r["calls"][1]["args"]["mode"], "new_tracks")
        self.assertEqual(r["calls"][1]["args"]["position_samples"], 192000)
        self.assertEqual(r["histLenAfterFirst"], 1)
        self.assertEqual(r["histLenAfterSecond"], 2)
        self.assertEqual(r["firstParam"], "regionImport")
        self.assertEqual(r["secondParam"], "regionImport")

    def test_browser_source_has_no_fake_waveform_and_wires_preview_and_drop(self):
        root = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js"
        br = (root / "browser.js").read_text(encoding="utf-8")
        arr = (root / "arrange.js").read_text(encoding="utf-8")
        app = (root / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("drawPreview", br)
        self.assertNotIn("prevCv", br)
        self.assertIn("/api/daw/places/audio?place=", br)
        self.assertIn("application/x-hypnomix-audio", br)
        self.assertIn("application/x-hypnomix-audio", arr)
        self.assertIn("stopBrowserPreview", app)
        self.assertIn("HX.T.playing && previewing", br)


if __name__ == "__main__":
    unittest.main()
