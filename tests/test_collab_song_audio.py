"""Share & Mobile Collab: the song's sound. The parts, the link that serves them, and the upload to a collab site."""
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw_collab_audio as audio_mod
from hypnomix.app import daw_collab_bridge as bridge_mod

API = "/api/daw/collab"
RATE = 48000
SITE = "https://collab.example.org"
KEY = "a-host-key"
CODE = "studio-99"
KEY_VARS = ("HYPNODAW_COLLAB_ADMIN_KEY", "HYPNODAW_COLLAB_URL", "HYPNOMIX_COLLAB_SITE")


class FakeEngine:
    """Answers like the engine does, and writes a real WAV for each export."""

    def __init__(self, seconds=1.0):
        self.seconds = seconds
        self.session = "Song"
        self.tracks = []
        self.exports = []
        self.edits = 0
        self.refuse = []                 # errors for the next exports, in order
        self.broken = set()              # tracks that can't be rendered
        self.gate = None                 # an Event the export waits for
        self.gone = False

    @property
    def _edits(self):
        return self.edits

    def add(self, name, level=0.1, kind="audio_track", to="Master", stereo=False, **info):
        rid = str(100 + len(self.tracks))
        data = {"mute": False, "solo": False, "sends": [], "plugins": [], "fader": {"db": 0.0}}
        data.update(info)
        self.tracks.append({"id": rid, "name": name, "type": kind, "to": to, "level": level, "stereo": stereo, "info": data,
                            "regions": [] if kind != "audio_track" else [{"endSample": int(self.seconds * RATE)}]})
        return self.tracks[-1]

    def _track(self, rid):
        return next(t for t in self.tracks if t["id"] == rid)

    def _export(self, a):
        if self.refuse:
            raise RuntimeError(self.refuse.pop(0))
        self.exports.append(a)
        t = self._track(a["tracks"][0])
        frames = a["end_samples"]
        path = Path(a["folder"]) / (a["name_pattern"] + ".wav")
        x = np.zeros((frames, 2), dtype="float32")
        n = int(self.seconds * RATE)
        x[:n, 0] = t["level"] * np.sin(2 * np.pi * 220 * np.arange(n) / RATE)
        x[:n, 1] = x[:n, 0] * (0.5 if t["stereo"] else 1.0)
        sf.write(str(path), x, RATE, subtype="FLOAT")
        if t["name"] in self.broken:
            path.unlink()
        return {"jobId": "7", "state": "running", "stems": [{"path": str(path), "state": "done"}]}

    def _answer(self, name, a):
        if name == "session_get_info":
            return {"sampleRate": RATE, "sessionName": self.session}
        if name == "tracks_list":
            return {"tracks": [{"id": "1", "name": "Master", "type": "bus"}]
                    + [{k: t[k] for k in ("id", "name", "type")} for t in self.tracks]}
        if name == "track_get_info":
            return json.loads(json.dumps(self._track(a["id"])["info"]))
        if name == "track_get_io":
            to = self._track(a["track_id"])["to"]
            return {"outputs": [["app:%s/audio_in 1" % to], ["app:%s/audio_in 2" % to]]}
        if name == "track_get_regions":
            return {"regions": self._track(a["id"])["regions"]}
        if name == "stems_export":
            self.last = self._export(a)
            return self.last
        if name == "export_status":
            if self.gate is not None:
                self.gate.wait(20)
            return dict(self.last, state="done", progress=1.0)
        raise RuntimeError("unknown tool " + name)

    def call(self, method, params, timeout=15.0):
        if self.gone:
            raise ConnectionRefusedError("engine")
        return {"structuredContent": self._answer(params["name"], params["arguments"])}


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-collab-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if k not in KEY_VARS}
        for p in (mock.patch.dict(os.environ, env, clear=True), mock.patch.object(audio_mod, "POLL_SEC", 0.01),
                  mock.patch.object(audio_mod, "TAIL_SEC", 0.1), mock.patch.object(bridge_mod, "LAN_GUEST_BIND", "127.0.0.1")):
            p.start()
            self.addCleanup(p.stop)
        self.mgr = self.manager()
        self.engine = FakeEngine()

    def manager(self, url=None):
        m = bridge_mod.CollabBridgeManager(state_dir=self.tmp / "state", exports_root=self.tmp / "exports",
                                           remote_base_url=url or bridge_mod.COLLAB_SITE_URL)
        self.addCleanup(m.audio.close)
        self.addCleanup(m.stop_lan_guest_server)
        return m

    def post(self, path, body=None, host=True, **kw):
        return bridge_mod.handle_post(API + path, body or {}, bridge=self.mgr, engine=self.engine, host_context=host, **kw)

    def get(self, path, host=True, **kw):
        return bridge_mod.handle_get(API + path, {}, bridge=self.mgr, host_context=host, **kw)

    def wait(self, job, want="done"):
        end = time.monotonic() + 30
        while job["state"] == "running":
            self.assertLess(time.monotonic(), end, job)
            time.sleep(0.01)
            code, res = self.get("/audio/" + job["id"])
            self.assertEqual(code, 200, res)
            job = res["audio"]
        self.assertEqual(job["state"], want, job)
        return job

    def begin(self, **body):
        code, res = self.post("/audio", dict({"mode": "lan"}, **body))
        self.assertEqual(code, 200, res)
        return res["audio"]

    def prepare(self, want="done", **body):
        return self.wait(self.begin(**body), want)

    def share(self, code=201, **body):
        got, res = self.post("/share", dict({"title": "Jam", "mode": "lan", "lanHost": "192.168.1.50"}, **body))
        self.assertEqual(got, code, res)
        return res

    def folders(self):
        root = self.tmp / "state" / "collab_audio"
        return sorted(p for d in root.glob("*") for p in d.glob("*")) if root.is_dir() else []

    def names(self, job):
        return [p["name"] for p in job["parts"]]


class PartsTests(Case):
    def test_one_part_per_track_without_muted_and_empty_ones(self):
        self.engine.add("Kick", 0.4)
        self.engine.add("Bass", 0.2, stereo=True)
        self.engine.add("Old Take", mute=True)
        self.engine.add("Nothing Yet")["regions"] = []
        self.engine.add("Silence", 0.0)
        job = self.prepare(colors={"100": "#112233", "101": "red"})
        self.assertEqual(job["parts"], [{"name": "Kick", "color": "#112233"}, {"name": "Bass", "color": ""}])
        self.assertNotIn(str(self.tmp), json.dumps(job))
        files = sorted(self.folders()[0].iterdir())
        self.assertEqual([f.suffix for f in files], [".flac", ".flac"])      # and the engine's big files are gone
        kick, rate = sf.read(str(files[0]), always_2d=True)
        bass, _ = sf.read(str(files[1]), always_2d=True)
        self.assertEqual((rate, kick.shape, bass.shape), (RATE, (52800, 1), (52800, 2)))   # the same length, so they stay in time
        total = kick + bass
        self.assertAlmostEqual(float(np.abs(total).max()), 10 ** (-1 / 20.0), delta=0.01)
        self.assertAlmostEqual(float(np.abs(kick).max() / np.abs(bass).max()), 2.0, delta=0.01)   # the balance is the song's
        self.assertTrue(all(a["tap"] == "post_fader" for a in self.engine.exports))
        if os.name == "posix":
            self.assertEqual(self.folders()[0].stat().st_mode & 0o777, 0o700)

    def test_a_group_bus_stays_separate_unless_it_has_effects(self):
        self.engine.add("Kick", 0.4, to="Drums")
        self.engine.add("Keys", 0.4)
        bus = self.engine.add("Drums", kind="bus", fader={"db": -6.0206})
        self.assertEqual(self.names(self.prepare()), ["Kick", "Keys"])
        kick, keys = [np.abs(sf.read(str(f))[0]).max() for f in sorted(self.folders()[0].iterdir())]
        self.assertAlmostEqual(kick / keys, 0.5, delta=0.01)
        bus["info"]["plugins"] = [{"name": "Compressor", "enabled": True}]
        job = self.prepare()
        self.assertEqual(self.names(job), ["Keys", "Drums"])
        self.assertIn("“Drums” is one part", job["notes"][0])

    def test_solo(self):
        self.engine.add("Kick")
        self.engine.add("Lead", solo=True)
        job = self.prepare()
        self.assertEqual(self.names(job), ["Lead"])
        self.assertIn("soloed", job["notes"][0])

    def test_many_tracks_share_one_part_and_it_says_so(self):
        for i in range(20):
            self.engine.add("Track %d" % (i + 1), 0.01 * (i + 1))
        job = self.prepare()
        self.assertEqual(self.names(job), ["Track %d" % i for i in range(6, 21)] + [audio_mod.OTHER_PARTS])
        self.assertIn("“Track 1”", job["notes"][0])
        self.assertIn(audio_mod.OTHER_PARTS, job["notes"][0])

    def test_what_fits_a_phone(self):
        parts = [{"name": str(i), "rms": i + 1.0, "mono": False} for i in range(16)]
        kept, rest, mono = audio_mod.choose_parts(parts, 60)
        self.assertEqual((len(kept), rest, mono), (16, [], False))
        kept, rest, mono = audio_mod.choose_parts(parts, 120)
        self.assertEqual((len(kept), rest, mono), (16, [], True))
        kept, rest, mono = audio_mod.choose_parts(parts, 600)
        self.assertTrue(mono and rest and len(kept) + len(rest) == 16)
        self.assertLessEqual((len(kept) + 1) * 600 * audio_mod.PHONE_RATE * 4, audio_mod.MAX_PHONE_BYTES)
        self.assertEqual(kept, parts[-len(kept):])                           # the loudest stay separate

    def test_an_empty_song_still_gets_its_link(self):
        self.engine.add("Kick")["regions"] = []
        job = self.prepare()
        self.assertEqual((job["parts"], job["notes"]), ([], [audio_mod.EMPTY_SONG]))
        res = self.share(audioId=job["id"])
        self.assertTrue(res["warning"].endswith(bridge_mod.EMPTY_LINK), res["warning"])
        self.assertEqual(res["session"]["stems"], [])

    def test_reasons_in_plain_words_and_the_link_without_sound(self):
        self.engine.add("Kick")
        self.engine.gone = True
        self.assertEqual(self.prepare("failed")["error"], audio_mod.LOST_ENGINE)
        self.engine.gone = False
        self.engine.broken = {"Kick"}
        self.assertEqual(self.prepare("failed")["error"], "The audio engine could not render “Kick”.")
        self.assertEqual(self.folders(), [])
        res = self.share(withoutSound=True)
        self.assertTrue(res["warning"].endswith(bridge_mod.SILENT_LINK), res["warning"])
        self.engine = None
        self.assertEqual(self.prepare("failed")["error"], audio_mod.NO_ENGINE)

    def test_a_track_that_fails_does_not_stop_the_others(self):
        self.engine.add("Kick")
        self.engine.add("Bass")
        self.engine.broken = {"Bass"}
        job = self.prepare()
        self.assertEqual(self.names(job), ["Kick"])
        self.assertIn("“Bass”", job["notes"][0])

    def test_it_waits_for_a_song_that_plays_and_never_stops_it(self):
        self.engine.add("Kick")
        self.engine.refuse = ["Stop the transport before exporting stems."]
        job, seen = self.begin(), set()
        while job["state"] == "running":
            seen.add(job["message"])
            time.sleep(0.01)
            job = self.get("/audio/" + job["id"])[1]["audio"]
        self.assertEqual(job["state"], "done", job)
        self.assertIn("Waiting for the song to stop playing", seen)

    def test_cancel_removes_the_files_and_makes_no_link(self):
        self.engine.add("Kick")
        self.engine.gate = threading.Event()
        job = self.begin()
        end = time.monotonic() + 20
        while not self.engine.exports and time.monotonic() < end:
            time.sleep(0.01)
        code, _ = self.post("/audio/" + job["id"] + "/cancel")
        self.assertEqual(code, 200)
        self.engine.gate.set()
        self.wait(job, "cancelled")
        self.assertEqual(self.folders(), [])
        self.assertIn("not ready any more", self.share(409, audioId=job["id"])["error"])

    def test_finished_parts_are_used_again_only_for_the_same_song(self):
        kick = self.engine.add("Kick")
        first = self.prepare()
        self.assertEqual(self.begin()["id"], first["id"])
        kick["info"]["mute"] = True                                          # changed behind the app's back
        second = self.prepare()
        self.assertNotEqual(second["id"], first["id"])
        kick["info"]["mute"] = False
        third = self.prepare()
        self.engine.edits += 1                                               # changed through the app
        self.assertNotEqual(self.prepare()["id"], third["id"])
        self.assertEqual(len(self.folders()), 1)

    def test_files_go_away_on_quit_and_after_a_crash(self):
        self.engine.add("Kick")
        self.share(audioId=self.prepare()["id"])
        self.assertEqual(len(self.folders()), 1)
        dead = self.tmp / "state" / "collab_audio" / "999999-abc" / "job"
        dead.mkdir(parents=True)
        (dead / "part_01.flac").write_bytes(b"x")
        with mock.patch("hypnomix.app.engine_addon._pid_alive", lambda pid: pid == os.getpid()):
            audio_mod.SongAudio(self.tmp / "state")
        self.assertFalse(dead.exists())
        self.assertEqual(len(self.folders()), 1)                             # the living one's are left alone
        self.mgr.audio.close()
        self.assertEqual(self.folders(), [])


class WifiLinkTests(Case):
    def test_phones_get_the_parts_of_their_link_and_nothing_else(self):
        self.engine.add("Kick")
        res = self.share(audioId=self.prepare()["id"], passcode=CODE)
        self.assertEqual([s["name"] for s in res["session"]["stems"]], ["Kick"])
        self.assertNotIn(str(self.tmp), json.dumps(res))
        self.assertNotIn("localPath", json.dumps(res))
        port, stem = self.mgr.lan_guest_port(), res["session"]["stems"][0]

        def phone(path, body=None, **headers):
            req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=body, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as exc:
                with exc:
                    return exc.code, exc.read()
        self.assertEqual(phone(stem["audioUrl"])[0], 403)
        code, data = phone(stem["audioUrl"], **{"X-Session-Passcode": CODE})
        self.assertEqual((code, data[:4]), (200, b"fLaC"))
        code, data = phone("%s/sessions/%s" % (API, res["id"]), **{"X-Session-Passcode": CODE})
        self.assertEqual(code, 200)
        self.assertNotIn(str(self.tmp), data.decode("utf-8"))
        self.assertEqual(phone(API + "/audio/abc")[0], 404)
        self.assertEqual(phone(API + "/audio", b"{}", **{"Content-Type": "application/json"})[0], 404)

    def test_only_the_host_can_prepare_parts(self):
        self.engine.add("Kick")
        self.assertEqual(self.post("/audio", {"mode": "lan"}, host=False)[0], 403)
        self.assertEqual(self.get("/audio/abc", host=False)[0], 403)
        self.assertEqual(self.engine.exports, [])

    def test_older_links_lose_their_sound(self):
        self.engine.add("Kick")
        with mock.patch.object(bridge_mod, "MAX_SESSIONS_WITH_SOUND", 2):
            links = [self.share(audioId=self.prepare()["id"])["id"] for _ in range(3)]
        self.assertEqual(len(self.folders()), 2)
        stems = [self.get("/sessions/" + sid)[1]["session"]["stems"] for sid in links]
        self.assertEqual([len(s) for s in stems], [0, 1, 1])
        self.mgr.stop_lan_guest_server()
        self.assertEqual(self.folders(), [])

    def test_a_short_passcode_is_refused_before_the_wait(self):
        self.assertEqual(self.post("/audio", {"mode": "lan", "passcode": "abc"})[0], 400)


class FakeSite:
    """A collab site with the rules of the real one, in place of the network."""

    def __init__(self):
        self.requests, self.parts = [], []
        self.too_big, self.cut, self.after, self.down = set(), set(), None, False

    def __call__(self, req, timeout):
        path, headers = urllib.parse.urlsplit(req.full_url).path, {k.lower(): v for k, v in req.header_items()}
        self.requests.append((req.get_method(), path))
        if self.down:
            raise urllib.error.URLError("no network")
        if req.get_method() == "GET":
            return self._ok({"adminKeyRequired": True})
        if path == "/api/sessions":
            if headers.get("x-host-admin-key") != KEY:
                self._no(req, 401)
            return self._ok({"id": "abcdef012345abcdef012345", "hostToken": "t" * 32})
        if headers.get("x-host-token") != "t" * 32:
            self._no(req, 403)
        name = urllib.parse.unquote(headers["x-stem-name"])
        if name in self.cut:
            raise urllib.error.URLError(BrokenPipeError())
        body = b""
        while True:
            block = req.data.read(8192)
            if not block:
                break
            body += block
        if len(body) != int(headers["content-length"]):
            raise AssertionError("wrong length")
        if name in self.too_big:
            self._no(req, 413)
        self.parts.append((name, headers["content-type"], urllib.parse.unquote(headers["x-stem-filename"]), body[:4]))
        if self.after:
            self.after()
        return self._ok({"stem": {}})

    @staticmethod
    def _ok(data):
        return io.BytesIO(json.dumps(data).encode("utf-8"))

    @staticmethod
    def _no(req, code):
        raise urllib.error.HTTPError(req.full_url, code, "no", {}, io.BytesIO(b"{}"))


class RemoteTests(Case):
    def setUp(self):
        super().setUp()
        self.site = FakeSite()
        p = mock.patch.object(bridge_mod, "_open_remote", self.site)
        p.start()
        self.addCleanup(p.stop)
        for name in ("Kick", "Bass", "Lead & Pad"):
            self.engine.add(name)

    def remote(self, code=201, **body):
        args = {"mode": "remote", "remoteUrl": SITE, "adminKey": KEY, "publishRemote": True}
        args.update(body)
        return self.share(code, **args)

    def test_the_parts_are_uploaded_and_only_the_address_is_remembered(self):
        self.assertEqual(self.mgr.site_setup()["defaultMode"], "lan")
        job = self.prepare(mode="remote", remoteUrl=SITE, adminKey=KEY)
        self.assertIn("refused this host key", self.remote(502, audioId=job["id"], adminKey="wrong")["error"])
        self.assertEqual(self.mgr.site_setup()["defaultMode"], "lan")        # it has not worked yet
        res = self.remote(audioId=job["id"])                                  # the same parts, not prepared again
        self.assertNotIn("warning", res)
        self.assertEqual(self.site.parts, [("Kick", "audio/flac", "Kick.flac", b"fLaC"), ("Bass", "audio/flac", "Bass.flac", b"fLaC"),
                                           ("Lead & Pad", "audio/flac", self.site.parts[2][2], b"fLaC")])
        self.assertEqual(self.folders(), [])                                  # what is on the site need not stay here
        setup = self.manager().site_setup()                                   # the next start
        self.assertEqual((setup["defaultMode"], setup["remoteBaseUrl"], setup["hasHostKey"]), ("remote", SITE, False))
        for f in self.tmp.rglob("*"):
            if f.is_file():
                self.assertNotIn(KEY.encode(), f.read_bytes(), f.name)

    def test_parts_that_do_not_arrive_are_named(self):
        self.site.too_big, self.site.cut = {"Kick"}, {"Bass"}
        res = self.remote(audioId=self.prepare(mode="remote", remoteUrl=SITE, adminKey=KEY)["id"])
        self.assertEqual([p[0] for p in self.site.parts], ["Lead & Pad"])
        self.assertIn("Too large for the collab site, so not on the link: “Kick”.", res["warning"])
        self.assertIn("did not take it: “Bass”.", res["warning"])

    def test_a_part_above_the_site_limit_is_not_even_sent(self):
        with mock.patch.object(bridge_mod, "MAX_SITE_PART_BYTES", 10):
            res = self.remote(audioId=self.prepare(mode="remote", remoteUrl=SITE, adminKey=KEY)["id"])
        self.assertEqual(self.site.parts, [])
        self.assertIn("“Kick”, “Bass” and “Lead & Pad”", res["warning"])
        self.assertIn(bridge_mod.SILENT_LINK, res["warning"])

    def test_the_connection_goes_away(self):
        self.site.after = lambda: setattr(self.site, "down", True)
        res = self.remote(audioId=self.prepare(mode="remote", remoteUrl=SITE, adminKey=KEY)["id"])
        self.assertIn("“Bass” could not be uploaded, nor the 1 after it.", res["warning"])

    def test_stop_during_the_upload(self):
        job = self.prepare(mode="remote", remoteUrl=SITE, adminKey=KEY)
        self.site.after = lambda: self.post("/audio/" + job["id"] + "/cancel")
        self.assertIn("the link has 1 of 3 parts", self.remote(audioId=job["id"])["warning"])

    def test_what_is_missing_is_said_before_the_wait(self):
        code, res = self.post("/audio", {"mode": "remote"})
        self.assertEqual((code, res["error"]), (400, bridge_mod.NEEDS_SITE))
        self.assertEqual(self.site.requests, [])                             # the public site is not even asked
        code, res = self.post("/audio", {"mode": "remote", "remoteUrl": SITE})
        self.assertEqual((code, res["error"]), (502, bridge_mod.SITE_NEEDS_KEY))
        self.site.down = True
        code, res = self.post("/audio", {"mode": "remote", "remoteUrl": SITE, "adminKey": KEY})
        self.assertEqual(code, 502)
        self.assertIn("could not be reached", res["error"])
        self.assertEqual(self.engine.exports, [])

    def test_remote_comes_first_for_somebody_who_has_a_site(self):
        self.assertEqual(self.manager(SITE).site_setup()["defaultMode"], "remote")
        with mock.patch.dict(os.environ, {"HYPNODAW_COLLAB_ADMIN_KEY": KEY}):
            setup = self.mgr.site_setup()
        self.assertEqual((setup["defaultMode"], setup["hasHostKey"]), ("remote", True))
        self.assertNotIn(KEY, json.dumps(setup))


class SongStaysSavedTests(Case):
    def test_only_the_render_goes_around_the_count_of_changes(self):
        """The app counts each `stems_export` as a change, so making a link would leave a saved song "unsaved"."""
        from hypnomix.app import daw
        engine, sent = self.engine, []
        engine.add("Kick")
        engine.url = lambda: "http://127.0.0.1:9/mcp"
        counted = []
        plain = engine.call

        def call(method, params, timeout=15.0):
            counted.append(params["name"])
            return plain(method, params, timeout)

        def post_json(url, msg, timeout):
            sent.append(msg["params"]["name"])
            return 200, json.dumps({"result": plain(msg["method"], msg["params"], timeout)}).encode("utf-8")
        engine.call = call
        with mock.patch.object(daw, "post_json", post_json):
            self.assertEqual(self.names(self.prepare()), ["Kick"])
        self.assertEqual(sent, ["stems_export"])
        self.assertNotIn("stems_export", counted)


if __name__ == "__main__":
    unittest.main()
