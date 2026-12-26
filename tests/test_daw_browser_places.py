"""Browser Places: the folders a person adds, listed, heard and imported through the one sounds list (daw_sounds.py):
server security (path escapes, symlinks out, non-audio, missing folders, the page's token) and the page's gestures."""
import os
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from hypnomix.app import daw as DW
from hypnomix.app import daw_sounds as DS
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
        self._old_other = os.environ.get("HYPNOMIX_SOUNDS_OTHER")
        os.environ["HYPNOMIX_SOUNDS_OTHER"] = ""
        DS._WALKS.clear()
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
        DS._WALKS.clear()
        if self._old_other is None:
            os.environ.pop("HYPNOMIX_SOUNDS_OTHER", None)
        else:
            os.environ["HYPNOMIX_SOUNDS_OTHER"] = self._old_other
        if self._old_home is None:
            os.environ.pop("HYPNOMIX_HOME", None)
        else:
            os.environ["HYPNOMIX_HOME"] = self._old_home
        self._tmp.cleanup()

    def listing(self):
        code, body = DW.handle_post("/api/daw/sounds/list", {})
        self.assertEqual(code, 200)
        return body

    def test_places_list_and_persistence(self):
        body = self.listing()
        key = "place:" + self.user_id
        self.assertEqual([p["id"] for p in body["places"]], ["proj", "user", key, "other"])   # one This Project, no second one
        mine = body["places"][2]
        self.assertEqual((mine["name"], mine["kind"], mine["removable"], mine["missing"]), ("Drums", "user", True, False))
        self.assertEqual([it["name"] for it in body["cats"]["proj"]], ["lead"])              # the session's own audio folder
        conf = DW._conf()
        self.assertEqual(len(conf.get("places", [])), 1)
        self.assertEqual(conf["places"][0]["name"], "Drums")
        code, res = DW.handle_post("/api/daw/places", {"action": "remove", "id": self.user_id})
        self.assertEqual((code, res["places"]), (200, []))
        self.assertNotIn(key, self.listing()["cats"])

    def test_list_audio_files_with_metadata_and_no_escapes(self):
        files = {it["name"]: it for it in self.listing()["cats"]["place:" + self.user_id]}
        self.assertEqual(sorted(files), ["hat", "kick", "loop", "snare"])                    # no text file, no link out
        self.assertEqual((files["kick"]["seconds"], files["kick"]["rate"]), (0.2, 48000))
        self.assertEqual((files["snare"]["seconds"], files["snare"]["rate"]), (1.0, 44100))
        self.assertEqual((files["hat"]["seconds"], files["hat"]["rate"]), (0.5, 48000))
        self.assertNotIn("seconds", files["loop"])
        self.assertEqual(files["kick"]["id"], "file:place:%s|kick.wav" % self.user_id)
        self.assertNotIn("path", files["kick"])                                              # a row carries an id, never a path

    def test_a_preview_is_short_quiet_and_only_of_a_listed_file(self):
        import io
        import numpy as np
        import soundfile as sf
        t = np.arange(48000 * 20) / 48000.0
        sf.write(str(self.place_dir / "long.wav"), (np.sin(2 * np.pi * 220 * t) * 0.99).astype("float32"), 48000)
        code, raw, ctype = DW.handle_post("/api/daw/sounds/preview", {"id": "file:place:%s|long.wav" % self.user_id})
        self.assertEqual((code, ctype), (200, "audio/wav"))
        y, rate = sf.read(io.BytesIO(raw))
        self.assertLessEqual(len(y) / rate, DS.PREVIEW_S + 0.01)
        self.assertLessEqual(float(np.abs(y).max()), DS.PREVIEW_PEAK + 0.001)

    def test_security_refuses_dotdot_escapes_symlinks_non_audio_and_missing(self):
        pre = "file:place:%s|" % self.user_id
        for bad in (pre + "../outside/secret.wav", pre + str(self.outside / "secret.wav"), pre + "escape_audio.wav",
                    pre + "escape_txt.wav", pre + "notes.txt", pre + "does_not_exist.wav", "file:place:nope|kick.wav",
                    "file:proj|../../samples/kick.wav", pre + "kick.wav\x00.txt"):
            for route in ("/api/daw/sounds/preview", "/api/daw/sounds/place"):
                r = DW.handle_post(route, {"id": bad, "bpm": 120})
                self.assertEqual(r[0], 400, (route, bad))
                self.assertNotIn(str(self.outside), r[1]["error"])
        self.assertEqual(DW.handle_post("/api/daw/sounds/place", {"id": pre + "kick.wav", "bpm": 120})[1]["path"], str(self.place_dir.resolve() / "kick.wav"))
        import shutil
        shutil.rmtree(self.place_dir)                         # the folder went away: said, not an error
        DS._WALKS.clear()
        body = self.listing()
        self.assertTrue(body["places"][2]["missing"])
        self.assertEqual(body["cats"]["place:" + self.user_id], [])
        self.assertEqual(DW.handle_post("/api/daw/sounds/preview", {"id": pre + "kick.wav"})[0], 400)

    def test_every_route_that_reads_files_wants_the_pages_token(self):
        import json
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        from hypnomix.app import server as SV
        srv = ThreadingHTTPServer(("127.0.0.1", 0), SV.make_handler(0))
        port = srv.server_address[1]
        srv.RequestHandlerClass = SV.make_handler(port)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f"http://127.0.0.1:{port}"

        def ask(path, body=None, token=None):
            headers = {"Content-Type": "application/json"}
            if token:
                headers["X-Hypnomix"] = token
            req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(), headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()

        kick = {"id": "file:place:%s|kick.wav" % self.user_id}
        for path in ("/api/daw/places", "/api/daw/places/files?place=" + self.user_id, "/api/daw/places/audio?place=%s&file=kick.wav" % self.user_id):
            self.assertNotEqual(ask(path)[0], 200, path)                                     # no file is read by a plain GET any more
        for path, body in (("/api/daw/sounds/list", {}), ("/api/daw/sounds/preview", kick), ("/api/daw/sounds/place", kick),
                           ("/api/daw/sounds/kit", {}), ("/api/daw/places", {"action": "add", "path": str(self.outside)})):
            self.assertEqual(ask(path, body)[0], 403, path)
            self.assertEqual(ask(path, body, "wrong")[0], 403, path)
        code, raw = ask("/api/daw/sounds/preview", kick, SV.TOKEN)
        self.assertEqual((code, raw[:4]), (200, b"RIFF"))
        self.assertEqual(len(DW._conf().get("places", [])), 1)                                # the refused add added nothing

    def test_listing_a_big_folder_is_bounded_and_says_so(self):
        from unittest import mock
        deep = self.place_dir
        for i in range(4):
            deep = deep / f"d{i}"
            deep.mkdir()
            _write_wav(deep / f"deep{i}.wav")
        names = lambda: {Path(f).name for f in DS.walk(self.place_dir, fresh=True)[0]}
        with mock.patch.object(DS, "MAX_DEPTH", 2):
            self.assertIn("deep1.wav", names())               # two folders down is still walked
            self.assertNotIn("deep2.wav", names())
            self.assertIn("kick.wav", names())
        with mock.patch.object(DS, "MAX_SCAN", 3):            # entries looked at, not only files found
            found, cut = DS.walk(self.place_dir, fresh=True)
            self.assertTrue(cut)
            self.assertLessEqual(len(found), 3)
        with mock.patch.object(DS, "MAX_FILES", 2):
            found, cut = DS.walk(self.place_dir, fresh=True)
            self.assertEqual((len(found), cut), (2, True))
        found, cut = DS.walk(self.place_dir, fresh=True)
        self.assertFalse(cut)
        self.assertIn("deep3.wav", {Path(f).name for f in found})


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
var KICK = 'file:place:u1|kits/kick.wav', posts = [];
var listing = { cats: { sounds: [], drums: [{ id: 'gen:loop:clean:four', name: 'Four on the floor', kind: 'loop', src: 'built-in' }], clips: [], samples: [], proj: [], user: [], other: [],
    'place:u1': [{ id: KICK, name: 'kick', kind: 'oneshot', sub: 'wav', seconds: 0.2, rate: 48000 }] },
  places: [{ id: 'proj', name: 'This Project', kind: 'session' }, { id: 'place:u1', name: 'Drums', kind: 'user', path: '/listed', removable: true, missing: false }],
  packs: [], plugins: [], other_apps: { on: false, found: [] }, folders: { user: '/u' } };
HX.api = { inApp: true, get: function (u) { return Promise.reject(new Error('unexpected GET ' + u)); }, post: function (u, body) {
  posts.push({ u: u, body: body });
  if (u === '/api/daw/sounds/list') return Promise.resolve(listing);
  if (u === '/api/daw/sounds/place') return Promise.resolve({ path: body.id === KICK ? '/listed/kits/kick.wav' : '/made/four.wav', name: 'x', note: '' });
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
  out.unlisted = HX.browserDropFile(dt({ path: '/elsewhere/secret.wav', id: 'file:place:u1|../secret.wav' }));
  out.badJson = HX.browserDropFile({ getData: function () { return '{nope'; } });
  var f = HX.browserDropFile(dt({ path: '/elsewhere/forged.wav', id: KICK }));
  out.dropId = f && f.id; out.dropHasPath = !!(f && f.path);
  out.builtIn = HX.browserDropFile(dt({ id: 'gen:loop:clean:four' })).name;          /* a built-in sound is the same kind of row */
  /* what arrange.js does with a drop below the tracks: no target track -> new tracks at the drop beat */
  return HX.browserPlace(f, { trackId: null, beat: 4 });
}).then(function () {
  out.histAfterDrop = HX.S.history.length;
  var row = brRoot.all(function (k) { return k.attrs.role === 'button' && k.attrs.draggable === 'true'; })[0];
  out.rowTabIndex = row.attrs.tabIndex;
  var ev = row.fire('keydown', { key: 'Enter', target: row });
  out.enterPrevented = !!ev.defaultPrevented;
  return tick(20);
}).then(function () {
  var row = brRoot.all(function (k) { return k.attrs.role === 'button' && k.attrs.draggable === 'true'; })[0];
  row.fire('dblclick', {});                                  /* double-click: a new track at the playhead */
  return tick(20);
}).then(function () {
  out.calls = calls;
  out.placed = posts.filter(function (p) { return p.u === '/api/daw/sounds/place'; }).map(function (p) { return p.body.id + '@' + p.body.bpm + '/' + p.body.rate; });
  out.histAfterEnter = HX.S.history.length;
  out.params = HX.S.history.map(function (x) { return x.ops.length + ':' + x.ops[0].param; });
  print(JSON.stringify(out));
});
""", ["store.js", "regions.js", "browser.js"])
        self.assertTrue(r["placeShown"])
        self.assertIsNone(r["unlisted"])
        self.assertIsNone(r["badJson"])
        self.assertEqual((r["dropId"], r["dropHasPath"]), ("file:place:u1|kits/kick.wav", False))   # the listed row; the app works out its path
        self.assertEqual(r["builtIn"], "Four on the floor")
        self.assertEqual(r["rowTabIndex"], "0")
        self.assertTrue(r["enterPrevented"])
        self.assertEqual(r["placed"], ["file:place:u1|kits/kick.wav@120/48000"] * 3)
        calls = [c for c in r["calls"] if c["name"] != "plugin_list_available"]   # the Plug-ins section reads the engine list when mounted
        self.assertEqual([c["name"] for c in calls], ["session_import_audio"] * 3)
        drop, enter, dbl = (c["args"] for c in calls)
        self.assertEqual((dbl["mode"], dbl["position_samples"]), ("new_tracks", 48000))
        self.assertNotIn("track_id", dbl)
        self.assertEqual((drop["mode"], drop["paths"], drop["position_samples"]), ("new_tracks", ["/listed/kits/kick.wav"], 96000))
        self.assertNotIn("track_id", drop)
        self.assertEqual((enter["mode"], enter["track_id"], enter["position_samples"]), ("to_track", "a", 48000))
        self.assertEqual((r["histAfterDrop"], r["histAfterEnter"]), (1, 3))        # drop, Enter, double-click: one undo step each
        self.assertEqual(r["params"], ["1:regionImport"] * 3)

    def test_arrange_drop_imports_the_browser_listed_file(self):
        arr = (Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js" / "arrange.js").read_text(encoding="utf-8")
        i = arr.index("if (isBrowser) {")
        branch = arr[i:arr.index("return;\n      }", i)]
        self.assertIn("HX.browserDropFile(e.dataTransfer)", branch)
        self.assertIn("HX.browserPlace(f, dropOpts)", branch)
        opts = arr[arr.rindex("const dropOpts = {", 0, i):i]          # the row and the beat it was dropped on go with it
        self.assertIn("trackId: tg.t && tg.t.id", opts)
        self.assertIn("beat: tg.beat", opts)
        self.assertNotIn(".path", branch)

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
        self.assertNotIn("/api/daw/places/", br)                      # no plain GET reads a file: the one list, the one preview
        self.assertNotIn("<audio", br)
        self.assertNotIn("h('audio'", br)
        self.assertEqual(br.count("/api/daw/sounds/preview"), 1)
        self.assertEqual(br.count("createBufferSource"), 1)
        self.assertIn("application/x-hypnomix-audio", br)
        self.assertIn("application/x-hypnomix-audio", arr)
        self.assertIn("stopBrowserPreview", app)
        self.assertIn("HX.T.playing && previewing", br)


if __name__ == "__main__":
    unittest.main()
