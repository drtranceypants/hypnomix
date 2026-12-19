"""The Workshop tab (hypnomix/app/create_api.py, create.js): routes, the page's token, path and setting validation, the served script,
and one real run of the tools through the app's own jobs (a new song, drums, keep, a re-roll that keeps bars, land)."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path


def call(base, path, body=None, token=None, headers=None):
    h = dict(headers or {})
    if token:
        h["X-Hypnomix"] = token
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=h,
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
            ct = r.headers.get("Content-Type", "")
            return r.status, (json.loads(raw) if ct.startswith("application/json") else raw), r.headers
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw or b"{}"), e.headers
        except ValueError:
            return e.code, raw, e.headers


class CreateApp(unittest.TestCase):
    @classmethod
    def _stop_cls_job(cls, timeout=10.0):
        S = getattr(cls, "S", None)
        if S is None:
            return
        if S.JOB.get("status") == "running":
            has_live = S.JOB.get("proc") is not None or any(
                t.is_alive() and getattr(getattr(t, "_target", None), "__name__", "") == "guarded"
                for t in threading.enumerate()
            )
            if has_live:
                S.stop_job()
                deadline = time.monotonic() + timeout
                while S.JOB.get("status") == "running" and time.monotonic() < deadline:
                    proc = S.JOB.get("proc")
                    if proc is not None:
                        S.kill_tree(proc)
                    time.sleep(0.05)
        if S.JOB.get("status") == "running":
            S.JOB.update(status="idle", stopped=False)
            S.JOB.pop("proc", None)
        else:
            S.JOB["stopped"] = False

    @classmethod
    def _cleanup_class(cls):
        if getattr(cls, "_cleaned", False):
            return
        cls._cleaned = True
        cls._stop_cls_job()
        srv = getattr(cls, "srv", None)
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
        thr = getattr(cls, "_srv_thread", None)
        if thr is not None:
            thr.join(timeout=5)
        td = getattr(cls, "td", None)
        if td is not None:
            td.cleanup()
        saved = getattr(cls, "saved", {})
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    @classmethod
    def setUpClass(cls):
        cls._cleaned = False
        cls.td = tempfile.TemporaryDirectory()
        cls.saved = {k: os.environ.get(k) for k in ("HYPNOMIX_APP_HOME", "HYPNOMIX_HOME", "HYPNOMIX_USER_HOME", "HYPNOMIX_DISKCARE")}
        cls.addClassCleanup(cls._cleanup_class)
        os.environ["HYPNOMIX_APP_HOME"] = str(Path(cls.td.name) / "work")
        os.environ["HYPNOMIX_HOME"] = str(Path(cls.td.name) / "home")
        os.environ["HYPNOMIX_USER_HOME"] = str(Path(cls.td.name) / "user")
        os.environ["HYPNOMIX_DISKCARE"] = "off"
        from hypnomix.app import server as S, create_api as CA
        cls.S, cls.CA = S, CA
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(port)
        cls.base = f"http://127.0.0.1:{port}"
        cls._srv_thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls._srv_thread.start()
        cls.tok = S.TOKEN

    @classmethod
    def tearDownClass(cls):
        cls._cleanup_class()

    def setUp(self):
        self._stop_job()
        self.addCleanup(self._stop_job)

    def tearDown(self):
        self._stop_job()

    def _stop_job(self, timeout=10.0):
        self._stop_cls_job(timeout=timeout)

    # ---- helpers
    def post(self, path, body, token=True):
        return call(self.base, path, body, self.tok if token else None)

    def new_song(self, name="Test Song", **kw):
        body = dict(op="new", name=name, tempo=100, meter="4/4", key="A minor", chords="Am F C G", form="intro 4, verse 4")
        body.update(kw)
        code, r, _ = self.post("/api/create/sheet", body)
        self.assertEqual(code, 200, r)
        return r["song"]

    def state(self, song=None):
        code, r, _ = call(self.base, "/api/create/state" + ("?song=" + urllib.parse.quote(song) if song else ""))
        self.assertEqual(code, 200, r)
        return r

    def wait_job(self, limit=120):
        t0 = time.time()
        while time.time() - t0 < limit:
            j = self.state()["job"]
            if j["status"] != "running":
                return j
            time.sleep(0.05)
        self._stop_job()
        self.fail("the job did not finish")

    # ---- the page and its script
    def test_the_page_carries_the_tab_and_serves_its_script(self):
        code, page, _ = call(self.base, "/")
        self.assertEqual(code, 200)
        self.assertIn(b'data-view="create"', page)
        self.assertIn(b'<script src="/create.js"></script>', page)
        self.assertIn(b"createView()", page)
        code, js, h = call(self.base, "/create.js")
        self.assertEqual(code, 200)
        self.assertTrue(h["Content-Type"].startswith("text/javascript"))
        self.assertIn("script-src-attr 'none'", h["Content-Security-Policy"])
        self.assertIn("script-src 'self'", h["Content-Security-Policy"])

    def test_the_served_script_has_no_inline_handlers_no_eval_and_no_unescaped_server_text(self):
        src = (Path(self.CA.__file__).with_name("create.js")).read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"\son[a-z]+\s*=\s*[\"']", src), [])         # onclick="..." and friends
        self.assertEqual(re.findall(r"\bjavascript:", src), [])
        for bad in ("eval(", "new Function", "document.write", "setTimeout(\"", "setTimeout('", "insertAdjacentHTML"):
            self.assertNotIn(bad, src)

    def test_every_post_needs_the_pages_token_and_the_pages_own_origin(self):
        for path, body in (("/api/create/sheet", {"op": "new"}), ("/api/create/make", {}), ("/api/create/keep", {}),
                           ("/api/create/reroll", {}), ("/api/create/land", {})):
            self.assertEqual(self.post(path, body, token=False)[0], 403, path)
            code, _, _ = call(self.base, path, body, self.tok, {"Origin": "http://evil.example"})
            self.assertEqual(code, 403, path)
            code, _, _ = call(self.base, path, body, "wrong")
            self.assertEqual(code, 403, path)

    # ---- state, cards, params
    def test_state_lists_the_cards_and_says_which_are_built(self):
        r = self.state()
        ids = [c["id"] for c in r["cards"]]
        for want in ("drums", "bass", "pad", "arp", "counter", "hook", "loop", "texture", "sampler", "chop", "stack", "space", "wear", "pulse", "recipes"):
            self.assertIn(want, ids)
        drums = next(c for c in r["cards"] if c["id"] == "drums")
        self.assertTrue(drums["available"])
        for c in r["cards"]:                                     # an unbuilt tool is disabled with a sentence, never hidden or broken
            self.assertTrue(c["available"] or c["why"] or all(m["why"] for m in c["modes"]))
        self.assertIn("land", r["tools"])
        self.assertEqual(r["job"]["status"] in ("idle", "done", "failed", "running"), True)

    def test_params_are_the_tools_own_table_and_only_create_commands(self):
        code, r, _ = call(self.base, "/api/create/params?cmd=drums")
        self.assertEqual(code, 200)
        names = [p["name"] for p in r["params"]]
        self.assertIn("density", names)
        d = next(p for p in r["params"] if p["name"] == "density")
        self.assertEqual((d["kind"], d["min"], d["max"]), ("float", 0.0, 1.0))
        self.assertTrue(d["help"])
        self.assertIn("busy", [p["name"] for p in r["presets"]])
        for cmd in ("scan", "install", "app", "../x", "", "fix"):
            self.assertEqual(call(self.base, "/api/create/params?cmd=" + urllib.parse.quote(cmd))[0], 400, cmd)
        code, r, _ = call(self.base, "/api/create/params?cmd=loopbox")           # settings that name a file are not offered
        self.assertEqual(code, 200)
        self.assertNotIn("shelf", [p["name"] for p in r["params"]])
        self.assertNotIn("remember", [p["name"] for p in r["params"]])           # the app keeps loops off the shelf itself
        code, r, _ = call(self.base, "/api/create/params?cmd=part")
        self.assertNotIn("role", [p["name"] for p in r["params"]])               # the card is the role

    # ---- songs and the lead sheet
    def test_a_new_song_becomes_a_chart_and_edits_are_new_versions(self):
        slug = self.new_song("Chart Song")
        s = self.state(slug)["song"]
        self.assertEqual(s["kind"], "new")
        self.assertEqual(s["sheet"]["chart"]["n_bars"], 8)
        self.assertEqual(s["sheet"]["chart"]["bars"][0]["chords"][0]["label"], "Am")
        self.assertEqual(s["sheet"]["chart"]["key"], "A minor")
        self.assertEqual([x["id"] for x in s["sheet"]["chart"]["sections"]], ["intro", "verse"])
        self.assertTrue(s["sheet"]["approved"])
        self.assertIn("not been measured", s["sheet"]["feel"])
        code, _, _ = self.post("/api/create/sheet", dict(op="edit", song=slug, bar=2, text="Dm G"))
        self.assertEqual(code, 200)
        s = self.state(slug)["song"]
        self.assertEqual([c["label"] for c in s["sheet"]["chart"]["bars"][1]["chords"]], ["Dm", "G"])
        self.assertEqual(s["sheet"]["version"], 2)
        d = self.CA.song_dir(slug)
        self.assertEqual(sorted(p.name for p in (d / "sheets").iterdir()), ["sheet-1.json", "sheet-2.json"])     # nothing written over
        first = json.loads((d / "sheets" / "sheet-1.json").read_text(encoding="utf-8"))
        self.assertEqual(first["bars"][1]["chords"][0]["label"], "F")
        self.assertEqual(self.post("/api/create/sheet", dict(op="edit", song=slug, bar=99, text="Am"))[0], 400)
        self.assertEqual(self.post("/api/create/sheet", dict(op="edit", song=slug, bar=1, text="Hx9"))[0], 400)
        self.assertEqual(self.post("/api/create/sheet", dict(op="edit", song=slug, bar="one", text="Am"))[0], 400)
        self.assertEqual(self.post("/api/create/sheet", dict(op="nonsense", song=slug))[0], 400)

    def test_new_song_form_is_checked(self):
        for bad in (dict(tempo="fast"), dict(tempo=5), dict(tempo=900), dict(chords=""), dict(meter="4/3"), dict(key="H flat"),
                    dict(form="verse 8 chorus 8"), dict(chords="Am " * 2000)):
            code, r, _ = self.post("/api/create/sheet", dict(dict(op="new", name="Bad", tempo=100, meter="4/4", key="A minor", chords="Am F",
                                                              form=""), **bad))
            self.assertEqual(code, 400, (bad, r))
            self.assertTrue(r["error"])

    def test_a_song_name_is_never_a_path(self):
        for bad in ("../x", "..", "a/b", "/etc", "", ".", "x" * 200, "a\x00b"):
            if bad:
                code, r, _ = call(self.base, "/api/create/state?song=" + urllib.parse.quote(bad))
                self.assertEqual(code, 400, bad)
            self.assertEqual(self.post("/api/create/keep", dict(song=bad, take="m1t1"))[0], 400, bad)
            self.assertEqual(self.post("/api/create/make", dict(song=bad, card="drums"))[0], 400, bad)
        self.assertEqual(call(self.base, "/api/create/audio?song=../x&take=m1t1&kind=part")[0], 400)

    def test_a_recording_needs_to_exist_before_it_is_read(self):
        for body in (dict(op="read", source=""), dict(op="read", source=str(Path(self.td.name) / "nothing.wav")),
                     dict(op="read", source=self.td.name)):                                   # a folder with no audio in it
            self.assertEqual(self.post("/api/create/sheet", body)[0], 400, body)
        self.assertEqual(self.post("/api/create/sheet", dict(op="read", source=self.td.name, mix="/etc/passwd"))[0], 400)

    def test_questions_carry_alternatives_as_buttons(self):
        from hypnomix.create import sheet as S
        sh = S.new_sheet("Q", 100, "4/4", "A minor", "Am F C G", "verse 4")
        c = sh["bars"][1]["chords"][0]
        c["conf"] = 0.4
        c["alts"] = [{"label": "Dm", "conf": 0.35}, {"label": "F", "conf": 0.2}]
        sh["questions"] = ["check the bar lines first", {"text": "chords: bar 2", "label": "F", "bars": [2]}]
        q = self.CA.questions_json(sh)
        self.assertEqual(len(q["chords"]), 1)
        self.assertEqual((q["chords"][0]["bar"], q["chords"][0]["label"]), (2, "F"))
        self.assertEqual([a["label"] for a in q["chords"][0]["alts"]], ["Dm"])            # the chord itself is not its own alternative
        self.assertEqual([w["text"] for w in q["words"]], ["check the bar lines first"])   # the chord question is the buttons, not a second line
        self.assertTrue(q["words"][0]["first"])

    def test_choose_a_chord_and_approve(self):
        slug = self.new_song("Choose Song")
        code, _, _ = self.post("/api/create/sheet", dict(op="choose", song=slug, bar=3, tw=0, label="Em"))
        self.assertEqual(code, 200)
        s = self.state(slug)["song"]
        c = s["sheet"]["chart"]["bars"][2]["chords"][0]
        self.assertEqual((c["label"], c["conf"], c["mine"]), ("Em", 1.0, True))
        self.assertEqual(self.post("/api/create/sheet", dict(op="choose", song=slug, bar=3, tw=7, label="Em"))[0], 400)    # no chord there
        self.assertEqual(self.post("/api/create/sheet", dict(op="approve", song=slug, approved="yes"))[0], 400)
        self.assertEqual(self.post("/api/create/sheet", dict(op="approve", song=slug, approved=False))[0], 200)
        self.assertFalse(self.state(slug)["song"]["sheet"]["approved"])

    # ---- making
    def test_make_checks_every_field_before_anything_runs(self):
        slug = self.new_song("Check Song")
        ok = dict(song=slug, card="drums", values={}, seed=1, takes=2)
        bad = [dict(card="nope"), dict(card=5), dict(values={"nonsense": 1}), dict(values={"density": "lots"}), dict(values=[1]),
               dict(values={"style": "does not exist"}), dict(values={"around": {"x": 1}}), dict(preset="nonsense"), dict(preset=3),
               dict(takes=0), dict(takes=99), dict(takes="x"), dict(seed=0), dict(seed=1.5), dict(hear_bars="all of it"),
               dict(values={"kit": "kick\nsnare"}),
               dict(song=None), dict(values={"out": "/tmp/x"}), dict(values={"sheet": "/etc/passwd"})]
        for b in bad:
            code, r, _ = self.post("/api/create/make", dict(ok, **b))
            self.assertIn(code, (400, 409), (b, r))
            self.assertTrue(r.get("error"), b)
        for src in ({"kind": "file", "path": "/etc/passwd"}, {"kind": "file", "path": str(Path(self.td.name) / "none.wav")}, {"kind": "part", "take": "m1t1"}):
            code, r, _ = self.post("/api/create/make", dict(ok, card="wear", source=src))
            self.assertIn(code, (400, 409), (src, r))
        self.assertNotEqual(self.state()["job"]["status"], "running")
        d = self.CA.song_dir(slug)
        self.assertFalse((d / "runs").exists() and any((d / "runs").iterdir()))          # nothing was started, nothing written

    def test_a_setting_that_names_a_file_is_refused(self):
        slug = self.new_song("Pathy Song")
        for cmd_card, name in (("loop", "shelf"), ("pulse", "drums"), ("pulse", "envelope_file")):
            code, r, _ = self.post("/api/create/make", dict(song=slug, card=cmd_card, values={name: "/etc/passwd"}, takes=1))
            self.assertEqual(code, 400, (cmd_card, name, r))
            self.assertIn("file", r["error"])

    def test_a_draft_sheet_with_doubtful_chords_is_refused_until_checked(self):
        slug = self.new_song("Draft Song")
        d = self.CA.song_dir(slug)
        sh = json.loads((d / "sheets" / "sheet-1.json").read_text(encoding="utf-8"))
        sh["approved"] = False
        sh["bars"][0]["chords"][0]["conf"] = 0.3
        sh["bars"][0]["chords"][0]["alts"] = [{"label": "C", "conf": 0.2}]
        (d / "sheets" / "sheet-2.json").write_text(json.dumps(sh), encoding="utf-8")
        code, r, _ = self.post("/api/create/make", dict(song=slug, card="drums", takes=1))
        self.assertEqual(code, 400)
        self.assertRegex(r["error"], r"^The lead sheet is a draft and the reader was not sure of the chords in bar 1: check them above")
        self.assertIn("go ahead as a draft", r["error"])
        self.assertEqual(r["error"].count("."), 1)                                           # one plain sentence, no list of leftovers
        self.assertNotIn("--", r["error"])

    def test_unbuilt_or_sourceless_cards_say_so(self):
        slug = self.new_song("Source Song")
        code, r, _ = self.post("/api/create/make", dict(song=slug, card="wear", takes=1))        # a new song has no recording
        self.assertEqual(code, 400)
        self.assertIn("no recording", r["error"])
        code, r, _ = self.post("/api/create/make", dict(song=slug, card="wear", takes=1, source={"kind": "part", "take": "m9t9"}))
        self.assertEqual(code, 400)

    def test_unit_helpers(self):
        CA = self.CA
        self.assertEqual(CA.flags({"density": 0.5, "style": "half-time"}, {}), ["--density=0.5", "--style=half-time"])
        from hypnomix.create import params as P
        table = {"a": P.Param(True), "n": P.Param(3, 1, 9, 1, "int"), "x": P.Param(0.5, 0, 1, 0.1, "float")}
        self.assertEqual(CA.flags({"a": False, "n": 4.0, "x": 1.0}, table), ["--no-a", "--n=4", "--x=1.0"])
        self.assertEqual(CA.flags({"a": True}, table), ["--a"])
        text = "head\nTake 1: 5 notes\n  bar 1\nTake 2: 6 notes\n  bar 1\nSettings\n  x = 1\n"
        got = CA.split_takes(text, [1, 2])
        self.assertTrue(got[1].startswith("Take 1") and "Take 2" not in got[1])
        self.assertTrue(got[2].startswith("Take 2") and "Settings" not in got[2])
        self.assertIn("head", CA.split_takes("head only", [1])[1])                              # no take lines: the whole report
        self.assertEqual(CA.slug_of("a/b:c"), "a-b-c")

    def test_the_kept_drums_become_the_kick_the_bass_sits_on(self):
        from hypnomix.create import notes as N, sheet as S, smf
        slug = self.new_song("Seeing Song")
        d = self.CA.song_dir(slug)
        sh = S.load(self.CA.current_sheet_path(d))
        part = N.Part("Drums", "drums", [N.Note(0.0, 0.25, 36, 100), N.Note(1.0, 0.25, 38, 90), N.Note(2.0, 0.25, 42, 60)])
        part.meta["drum"] = True
        run = d / "runs" / "1" / "drums-1"
        run.mkdir(parents=True)
        smf.write_smf(run / "take-1.mid", [part], S.timemap(sh))
        st = {"takes": {"m1t1": {"id": "m1t1", "state": "kept", "card": "drums", "title": "Drums", "mid": "runs/1/drums-1/take-1.mid"}}}
        p, seen = self.CA.sheet_seeing(d, st, sh, [st["takes"]["m1t1"]])
        self.assertEqual(seen, ["Drums"])
        out = S.load(p)
        self.assertEqual([h["beat"] for h in out["hits"]["kick"]], [0.0])
        self.assertEqual([h["beat"] for h in out["hits"]["snare"]], [1.0])
        self.assertEqual(len(out["hits"]["hat"]), 1)
        self.assertEqual(sh["hits"]["kick"], [])                                              # the song's own sheet is not changed
        # a song that has its own kick hits keeps them: the kept part never replaces what was measured
        sh2 = json.loads(json.dumps(sh))
        sh2["hits"]["kick"] = [{"beat": 3.0, "strength": 1.0, "offset_ms": 4.0, "conf": 0.9}]
        p2, _ = self.CA.sheet_seeing(d, st, sh2, [st["takes"]["m1t1"]])
        self.assertEqual([h["beat"] for h in S.load(p2)["hits"]["kick"]], [3.0])

    # ---- one real run through the jobs
    def test_drums_keep_reroll_audio_and_land_for_real(self):
        slug = self.new_song("Real Song")
        code, r, _ = self.post("/api/create/make", dict(song=slug, card="drums", values={"density": 0.6}, preset="busy", seed=3, takes=2))
        self.assertEqual(code, 200, r)
        self.assertEqual(self.post("/api/create/make", dict(song=slug, card="drums", takes=1))[0], 409)      # one job at a time
        j = self.wait_job()
        self.assertEqual(j["status"], "done", j)
        s = self.state(slug)["song"]
        m = s["makes"][0]
        self.assertEqual((m["status"], m["seed"], m["preset"], m["values"]), ("done", 3, "busy", {"density": 0.6}))
        self.assertIn("Take 1", m["report"])                                                      # the report that was printed first
        self.assertEqual(m["takes"], ["m1t1", "m1t2"])
        t = s["takes"]["m1t1"]
        self.assertTrue(t["mid"].endswith("take-1.mid"))
        self.assertTrue(t["preview"].startswith("Take 1"))
        for kind in ("with", "part", "song", "click"):
            self.assertIn(kind if kind != "with" else "with", t["audio"])
        # the audio route: by take and kind, ranges, nothing else
        q = f"/api/create/audio?song={urllib.parse.quote(slug)}&take=m1t1&kind="
        code, data, h = call(self.base, q + "with", headers={"Range": "bytes=0-99"})
        self.assertEqual((code, len(data), h["Content-Type"]), (206, 100, "audio/wav"))
        self.assertEqual(data[:4], b"RIFF")
        code, data, h = call(self.base, q + "part")
        self.assertEqual((code, data[:4]), (200, b"RIFF"))
        self.assertEqual(call(self.base, q.replace("m1t1", "m9t9") + "part")[0], 404)
        self.assertEqual(call(self.base, q.replace("m1t1", "..%2F..%2Fsong.json") + "part")[0], 404)
        self.assertEqual(call(self.base, q + "nonsense")[0], 404)
        # keep: the take is flagged kept in its run folder's own manifest, which is what land reads
        code, r, _ = self.post("/api/create/keep", dict(song=slug, take="m1t2", state="kept"))
        self.assertEqual(code, 200, r)
        s = self.state(slug)["song"]
        self.assertEqual(s["kept"], ["m1t2"])
        man = json.loads((self.CA.song_dir(slug) / "runs" / "1" / "drums-1" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual([x["n"] for x in man["takes"] if x["kept"]], [2])
        self.assertEqual(self.post("/api/create/keep", dict(song=slug, take="m1t2", state="maybe"))[0], 400)
        self.assertEqual(self.post("/api/create/keep", dict(song=slug, take="m8t8", state="kept"))[0], 400)
        # another take that keeps bars 1-2 of this one
        code, r, _ = self.post("/api/create/reroll", dict(song=slug, take="m1t2", lock="1-2"))
        self.assertEqual(code, 200, r)
        self.assertEqual(self.wait_job()["status"], "done")
        s = self.state(slug)["song"]
        m2 = s["makes"][-1]
        self.assertEqual((m2["lock"], m2["n_takes"], m2["seed"] > 3, m2["reroll_of"]), ("1-2", 1, True, "m1t2"))
        t2 = s["takes"][m2["takes"][0]]
        self.assertEqual(t2["lock"], [1, 2])
        self.assertEqual(self.post("/api/create/reroll", dict(song=slug, take="m1t1", lock="two"))[0], 400)
        # land: report first, and nothing is written until the second request
        landed = self.CA.song_dir(slug) / "landed"
        self.assertEqual(self.post("/api/create/land", dict(song=slug, ok=True))[0], 409)                  # no report yet
        self.assertEqual(self.post("/api/create/land", dict(song=slug, to="elsewhere"))[0], 400)
        code, r, _ = self.post("/api/create/land", dict(song=slug))
        self.assertEqual(code, 200, r)
        self.assertEqual(self.wait_job()["status"], "done")
        s = self.state(slug)["song"]
        self.assertTrue(s["land"]["current"])
        self.assertIn("Nothing has been written yet", s["land"]["report"])
        self.assertFalse(landed.exists())
        self.assertEqual(self.post("/api/create/land", dict(song=slug, ok=True, to="auto"))[0], 409)       # a different choice needs its own report
        code, r, _ = self.post("/api/create/land", dict(song=slug, ok=True))
        self.assertEqual(code, 200, r)
        self.assertEqual(self.wait_job()["status"], "done")
        files = sorted(p.name for p in landed.rglob("*") if p.is_file())
        self.assertTrue(any(f.endswith(".mid") for f in files), files)
        self.assertIn("import-notes.txt", files)
        # free space: the sound of what was not kept goes, what was kept stays
        before = self.state(slug)["song"]["mb"]
        code, r, _ = self.post("/api/create/tidy", dict(song=slug))
        self.assertEqual(code, 200, r)
        self.assertGreater(r["takes"], 0)
        self.assertGreater(r["freed_mb"], 0)
        s = self.state(slug)["song"]
        self.assertLess(s["mb"], before)
        self.assertEqual(call(self.base, q + "part")[0], 404)                                     # m1t1 was not kept: its sound is gone
        self.assertEqual(call(self.base, q.replace("m1t1", "m1t2") + "part")[0], 200)              # m1t2 was kept: its sound is not
        self.assertTrue(s["takes"]["m1t1"]["mid"])                                                 # but its notes are
        self.assertEqual(self.post("/api/create/tidy", dict(song=slug))[1]["takes"], 0)           # nothing more to clear
        # taking the part out again clears what was reported for it
        self.post("/api/create/keep", dict(song=slug, take="m1t2", state="new"))
        s = self.state(slug)["song"]
        self.assertEqual(s["kept"], [])
        self.assertFalse(s["land"]["current"])
        self.assertEqual(self.post("/api/create/land", dict(song=slug))[0], 400)                              # nothing kept

    # ---- the repairs
    def song_with_take(self, name, payload=b"RIFF" + bytes(2000)):
        """A song that holds one take whose only sound is a file of known size: for the audio route."""
        slug = self.new_song(name)
        d = self.CA.song_dir(slug)
        (d / "runs" / "1").mkdir(parents=True)
        (d / "runs" / "1" / "x.wav").write_bytes(payload)
        take = dict(id="m1t1", make=1, n=1, card="drums", title="Drums", state="new", folder="runs/1", files=[], mid=None, wav="runs/1/x.wav",
                    audio={}, seed=1, lock=[], preview="", sketch=False)
        self.CA.update_song(slug, lambda st: st["takes"].update({"m1t1": take}))
        return slug, len(payload)

    def test_the_audio_route_answers_range_requests_correctly(self):
        slug, size = self.song_with_take("Range Song")
        q = f"/api/create/audio?song={urllib.parse.quote(slug)}&take=m1t1&kind=raw"
        code, data, h = call(self.base, q, headers={"Range": "bytes=-500"})                     # a suffix range is the LAST 500 bytes
        self.assertEqual((code, len(data), h["Content-Range"]), (206, 500, f"bytes {size - 500}-{size - 1}/{size}"))
        self.assertEqual(data, (b"RIFF" + bytes(2000))[-500:])
        code, data, h = call(self.base, q, headers={"Range": "bytes=-999999"})                  # longer than the file: the whole file
        self.assertEqual((code, len(data), h["Content-Range"]), (206, size, f"bytes 0-{size - 1}/{size}"))
        code, _, h = call(self.base, q, headers={"Range": f"bytes={size + 10}-"})               # starts beyond the end: not satisfiable
        self.assertEqual((code, h["Content-Range"]), (416, f"bytes */{size}"))
        code, _, h = call(self.base, q, headers={"Range": f"bytes={size}-{size + 5}"})
        self.assertEqual(code, 416)
        code, _, _ = call(self.base, q, headers={"Range": "bytes=-0"})
        self.assertEqual(code, 416)
        code, data, h = call(self.base, q, headers={"Range": f"bytes=100-"})                    # open-ended: to the end
        self.assertEqual((code, len(data), h["Content-Range"]), (206, size - 100, f"bytes 100-{size - 1}/{size}"))
        code, data, h = call(self.base, q, headers={"Range": f"bytes=0-99999"})                 # an end past the file is cut to it
        self.assertEqual((code, len(data)), (206, size))
        code, data, _ = call(self.base, q, headers={"Range": "bytes=abc"})                      # not a range: the whole file
        self.assertEqual((code, len(data)), (200, size))
        self.assertEqual(call(self.base, q)[0], 200)

    def test_a_make_refused_because_a_job_is_running_leaves_nothing_behind(self):
        slug = self.new_song("Busy Song")
        d = self.CA.song_dir(slug)
        saved = self.S.JOB["status"]
        self.S.JOB["status"] = "running"
        try:
            code, r, _ = self.post("/api/create/make", dict(song=slug, card="drums", takes=1))
            self.assertEqual(code, 409, r)
            self.assertIn("already running", r["error"])
            code, _, _ = self.post("/api/create/make", dict(song=slug, card="bass", takes=1))
            self.assertEqual(code, 409)
            code, r, _ = self.post("/api/create/sheet", dict(op="read", source=self.fixture_files()["mix"]))
            self.assertEqual(code, 409, r)
        finally:
            self.S.JOB["status"] = saved
        s = self.state(slug)["song"]
        self.assertEqual(s["makes"], [])                                                      # no record of a make that never ran
        self.assertFalse((d / "runs").exists() and any((d / "runs").iterdir()))
        self.assertEqual([x["slug"] for x in self.state()["songs"] if x["slug"] != slug and x["name"].startswith("mix")], [])   # no half-made song

    _fx = None

    @classmethod
    def fixture_files(cls):
        """A 16-bar synthetic song as WAV files and its lead sheet, built once in this test run's own temp folder."""
        if cls._fx is None:
            from tests import create_fixtures as F
            from hypnomix.create import sheet as S
            s = F.song(bars=16, bpm=100)
            folder = Path(cls.td.name) / "fx"
            files = F.write_wavs(s, folder)
            S.save(folder / "sheet.json", s.sheet)
            cls._fx = {k: str(v) for k, v in files.items()}
            cls._fx["sheet"] = str(folder / "sheet.json")
        return cls._fx

    def test_a_tool_that_refuses_a_setting_gives_its_own_one_sentence(self):
        slug = self.new_song("Reason Song")
        code, r, _ = self.post("/api/create/make", dict(song=slug, card="drums", values={"swing": "../../x"}, takes=1))
        self.assertEqual(code, 200, r)
        j = self.wait_job()
        self.assertEqual(j["status"], "failed")
        want = "swing wants auto or a number from 0.5 to 0.75, not '../../x'"          # the tool's sentence, its flag named by the control of the same name
        self.assertEqual(j["reason"], want)
        m = self.state(slug)["song"]["makes"][-1]
        self.assertEqual((m["status"], m["reason"]), ("failed", want))
        self.assertNotIn("Report first", m["reason"])
        # the sentence is not pasted twice and not joined to the job's own step name
        self.assertEqual(m["reason"].count("swing wants"), 1)
        self.assertNotIn("--", m["reason"])

    def test_every_question_comes_with_its_number_and_buttons(self):
        from hypnomix.create import sheet as S
        sh = S.new_sheet("Q2", 100, "4/4", "A minor", "Am F C G", "verse 4")
        sh["questions"] = [{"kind": "key", "text": "bars 1-4: A minor or C major?", "bars": [1, 2, 3, 4], "options": ["A minor", "C major"]},
                           {"kind": "sections", "text": "check the sections", "bars": [], "options": ["ok"]},
                           {"kind": "bars", "text": "CHECK THE BAR LINES FIRST: are they right?", "bars": [], "options": ["ok"]},
                           {"kind": "chord", "text": "bar 2: F?", "label": "F", "bars": [2], "options": ["F"]},
                           "a plain sentence from another tool"]
        q = self.CA.questions_json(sh)["words"]
        self.assertEqual([w["n"] for w in q], [3, 1, 2, 5])                                    # the bar lines first, then in order; the chord question is the chord buttons
        by = {w["n"]: w for w in q}
        self.assertEqual((by[1]["kind"], by[1]["options"]), ("key", ["A minor", "C major"]))
        self.assertEqual((by[2]["kind"], by[2]["options"]), ("sections", []))
        self.assertTrue(by[3]["first"])
        self.assertEqual(by[5]["kind"], "note")

    def test_a_question_is_answered_and_the_key_and_a_section_are_corrected_as_new_sheet_versions(self):
        from hypnomix.create import sheet as S
        slug = self.new_song("Answer Song", form="intro 4, verse 4")
        d = self.CA.song_dir(slug)
        sh = S.load(self.CA.current_sheet_path(d))
        sh["approved"] = False
        sh["questions"] = [{"kind": "key", "text": "bars 1-4: A minor or C major?", "bars": [1, 2, 3, 4], "options": ["A minor", "C major"]},
                           {"kind": "sections", "text": "check the section names", "bars": [], "options": ["ok"]}]
        S.save(d / "sheets" / "sheet-2.json", sh)
        before = sorted(p.name for p in (d / "sheets").iterdir())
        self.assertEqual(self.post("/api/create/sheet", dict(op="answer", song=slug, n=9, answer="ok"))[0], 400)       # no such question
        self.assertEqual(self.post("/api/create/sheet", dict(op="answer", song=slug, n=1, answer="not a key"))[0], 400)
        self.assertEqual(self.post("/api/create/sheet", dict(op="answer", song=slug, n="x", answer="ok"))[0], 400)
        self.assertEqual(self.post("/api/create/sheet", dict(op="answer", song=slug, n=1, answer="x" * 90))[0], 400)
        self.assertEqual(sorted(p.name for p in (d / "sheets").iterdir()), before)                  # a refused answer writes nothing
        code, r, _ = self.post("/api/create/sheet", dict(op="answer", song=slug, n=1, answer="C major"))
        self.assertEqual(code, 200, r)
        s = self.state(slug)["song"]["sheet"]
        self.assertEqual(s["version"], 3)
        self.assertTrue((d / "sheets" / "sheet-2.json").is_file())                                 # the earlier version is untouched
        self.assertEqual(S.load(d / "sheets" / "sheet-2.json")["questions"][0]["kind"], "key")
        self.assertEqual([w["kind"] for w in s["questions"]["words"]], ["sections"])               # the answered question left
        self.assertEqual(s["chart"]["key"], "C major")
        code, r, _ = self.post("/api/create/sheet", dict(op="answer", song=slug, n=1, answer="ok"))
        self.assertEqual(code, 200, r)
        self.assertEqual(self.state(slug)["song"]["sheet"]["questions"]["words"], [])
        # the key of some bars, and the name of a section
        code, r, _ = self.post("/api/create/sheet", dict(op="set", what="key", song=slug, bars="5-8", text="E minor"))
        self.assertEqual(code, 200, r)
        s = self.state(slug)["song"]["sheet"]["chart"]
        self.assertEqual([b["key"] for b in s["bars"][4:8]], ["E minor"] * 4)
        self.assertEqual(s["bars"][0]["key"], "C major")
        code, r, _ = self.post("/api/create/sheet", dict(op="set", what="section", song=slug, bars="5-8", text="chorus"))
        self.assertEqual(code, 200, r)
        names = [x["name"] for x in self.state(slug)["song"]["sheet"]["chart"]["sections"]]
        self.assertIn("chorus", names)
        for bad in (dict(what="key", bars="5-99", text="E minor"), dict(what="key", bars="eight", text="E minor"), dict(what="key", bars="5-8", text="zzz"),
                    dict(what="section", bars="5-8", text="chorus; rm -rf"), dict(what="section", bars="8-5", text="chorus"),
                    dict(what="tempo", bars="5-8", text="fast"), dict(what="key", bars="5-8", text="")):
            code, r, _ = self.post("/api/create/sheet", dict(bad, op="set", song=slug))
            self.assertEqual(code, 400, (bad, r))
            self.assertTrue(r["error"])
        # a song you typed yourself stays checked after a correction
        self.assertTrue(self.state(slug)["song"]["sheet"]["approved"])

    def test_reading_a_song_checks_its_hints_and_uses_the_key_and_the_mix(self):
        fx = self.fixture_files()
        for bad in (dict(key="not a key"), dict(meter="four four"), dict(bpm="fast"), dict(bpm=10), dict(bpm=900)):
            code, r, _ = self.post("/api/create/sheet", dict(dict(op="read", source=fx["mix"]), **bad))
            self.assertEqual(code, 400, (bad, r))
        code, r, _ = self.post("/api/create/sheet", dict(op="read", source=fx["mix"], mix=fx["mix"], name="Hinted Song", bpm=100, key="A minor", meter="4/4"))
        self.assertEqual(code, 200, r)
        j = self.wait_job(180)
        self.assertEqual(j["status"], "done", j)
        song = self.state(r["song"])["song"]
        self.assertEqual(song["sheet"]["chart"]["key"], "A minor")
        self.assertIn("--key=A minor", " ".join(self.S.JOB["log"]))                               # the leadsheet tool was given the hint
        self.assertIn("--mix=", " ".join(self.S.JOB["log"]))
        self.assertIn("--bpm=100", " ".join(self.S.JOB["log"]))

    def test_loops_cut_from_the_song_are_a_take_each_and_a_pack_is_a_card_per_loop(self):
        fx = self.fixture_files()
        code, r, _ = self.post("/api/create/sheet", dict(op="read", source=fx["mix"], name="Loop Song"))
        self.assertEqual(code, 200, r)
        slug = r["song"]
        self.assertEqual(self.wait_job(180)["status"], "done")
        self.post("/api/create/sheet", dict(op="approve", song=slug))
        # cut from the song
        code, r, _ = self.post("/api/create/make", dict(song=slug, card="loop", mode="from", values={}, seed=1, source={"kind": "song"}))
        self.assertEqual(code, 200, r)
        j = self.wait_job(180)
        self.assertEqual(j["status"], "done", j)
        s = self.state(slug)["song"]
        m = s["makes"][-1]
        self.assertEqual(m["status"], "done", m)
        run = self.CA.song_dir(slug) / m["folder"]
        wavs = sorted(p.name for p in run.glob("*.wav"))
        self.assertGreaterEqual(len(wavs), 1)
        self.assertEqual(len(m["takes"]), len(wavs))                                              # one take per loop
        t = s["takes"][m["takes"][0]]
        self.assertTrue(t["each"])
        self.assertTrue(t["name"])
        self.assertTrue(t["wav"].endswith(".wav"))
        self.assertIn(Path(t["wav"]).name, " ".join(f["name"] for f in t["files"]))
        self.assertIn(Path(t["wav"]).name, t["preview"])                                           # its own lines of the report
        q = f"/api/create/audio?song={urllib.parse.quote(slug)}&take={t['id']}&kind=part"
        code, data, _ = call(self.base, q)
        self.assertEqual((code, data[:4]), (200, b"RIFF"))
        self.assertTrue((run / "manifest.tool.json").is_file())                                    # the tool's own manifest is kept beside
        man = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(man["takes"]), len(wavs))
        # keep one loop: only that loop is flagged, and land reports only it
        self.assertEqual(self.post("/api/create/keep", dict(song=slug, take=t["id"], state="kept"))[0], 200)
        man = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual([x["n"] for x in man["takes"] if x["kept"]], [t["n"]])
        self.assertEqual(self.post("/api/create/reroll", dict(song=slug, take=t["id"]))[0], 400)   # a loop is made again as a pack, not alone
        self.assertEqual(self.post("/api/create/land", dict(song=slug))[0], 200)
        self.assertEqual(self.wait_job(120)["status"], "done")
        rep = self.state(slug)["song"]["land"]["report"]
        self.assertIn(Path(t["wav"]).name, rep)
        for other in wavs:
            if other != Path(t["wav"]).name:
                self.assertNotIn(other, rep)
        # a starter pack: every loop is a take with its own sound, and the button's default is one pack, not four
        cards = {c["id"]: c for c in self.state()["cards"]}
        self.assertTrue(all(md["each"] and md["takes"] == 1 for md in cards["loop"]["modes"]))
        code, r, _ = self.post("/api/create/make", dict(song=slug, card="loop", mode="make", values={}, seed=1))
        self.assertEqual(code, 200, r)
        self.assertEqual(self.wait_job(180)["status"], "done")
        s = self.state(slug)["song"]
        m = s["makes"][-1]
        self.assertGreater(len(m["takes"]), 3)                                                     # drums, bass, chords, arp in several styles
        names = [s["takes"][i]["name"] for i in m["takes"]]
        self.assertEqual(len(set(names)), len(names))
        for i in m["takes"]:
            tk = s["takes"][i]
            self.assertTrue(tk["wav"] and tk["each"], tk)
            self.assertTrue(all(Path(f["name"]).stem == Path(tk["wav"]).stem for f in tk["files"]))   # a loop's files are its own
        first = s["takes"][m["takes"][0]]
        code, data, _ = call(self.base, f"/api/create/audio?song={urllib.parse.quote(slug)}&take={first['id']}&kind=part")
        self.assertEqual((code, data[:4]), (200, b"RIFF"))

    def test_the_unused_sketch_files_do_not_pile_up_on_disk(self):
        slug = self.new_song("Disk Song")
        code, r, _ = self.post("/api/create/make", dict(song=slug, card="drums", values={}, seed=2, takes=2))
        self.assertEqual(code, 200, r)
        self.assertEqual(self.wait_job()["status"], "done")
        d = self.CA.song_dir(slug)
        run = d / "runs" / "1" / "drums-1"
        self.assertEqual([p.name for p in run.glob("*sketch*")], [])                               # hear plays the notes itself: the sketch WAVs are gone
        man = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        for t in man["takes"]:
            self.assertTrue(any(f["kind"] == "mid" for f in t["files"]))
            self.assertFalse(any("sketch" in f["name"] for f in t["files"]))
        s = self.state(slug)["song"]
        t = s["takes"]["m1t1"]
        self.assertTrue(t["mid"] and t["audio"].get("part") and t["audio"].get("with"))
        code, data, _ = call(self.base, f"/api/create/audio?song={urllib.parse.quote(slug)}&take=m1t1&kind=part")
        self.assertEqual((code, data[:4]), (200, b"RIFF"))
        # what is left still lands, and a part made from a kept take still works
        self.assertEqual(self.post("/api/create/keep", dict(song=slug, take="m1t1", state="kept"))[0], 200)
        self.assertEqual(self.post("/api/create/land", dict(song=slug))[0], 200)
        j = self.wait_job()
        self.assertEqual(j["status"], "done", j)
        self.assertIn(".mid", self.state(slug)["song"]["land"]["report"])

    # ---- the end-to-end fixes: what a person meets using the tab
    def test_no_command_line_words_reach_a_control_a_question_or_a_failure(self):
        CA = self.CA
        self.assertEqual(CA.plain("the drum style (--styles lists them); auto picks the first"), "the drum style; auto picks the first")
        self.assertEqual(CA.plain("with --vary a section's groove changes; pad or comp with --strike-kick: how many"),
                         "with vary a section's groove changes; pad or comp with strike kick: how many")
        self.assertEqual(CA.plain("needs --sheet or --bpm"), "needs the lead sheet or a tempo")
        self.assertEqual(CA.plain("refused unless you add --draft"), "refused unless you add \"go ahead as a draft\"")
        q = CA.plain('Play the click (--click) to check; answer ok when they are right. (ok, or fix with --set "section 11-16: chorus")')
        self.assertNotIn("--", q)
        self.assertIn("Correct the key or a section", q)
        self.assertEqual(CA.plain(""), "")
        for cmd in CA.create_commands():                                   # every control's hint and every starting point's sentence, of every tool built
            if not CA.tool_built(cmd):
                continue
            try:
                pp = CA.params_payload(cmd)
            except Exception:
                continue
            for text in [pp["help"]] + [p["help"] for p in pp["params"]] + [x["desc"] for x in pp["presets"]]:
                self.assertNotIn("--", text, (cmd, text))

    def test_a_readers_question_never_tells_the_person_to_type_a_command(self):
        from hypnomix.create import sheet as S
        sh = S.new_sheet("Q3", 100, "4/4", "A minor", "Am F C G", "verse 4")
        sh["questions"] = [{"kind": "bars", "text": "CHECK THE BAR LINES FIRST. Play the click (--click) to check; answer ok when they are right.", "bars": [], "options": ["ok"]},
                           {"kind": "sections", "text": 'sections: verse 1-4. Are they right? (ok, or fix with --set "section 1-4: chorus")', "bars": [], "options": ["ok"]}]
        for w in self.CA.questions_json(sh)["words"]:
            self.assertNotIn("--", w["text"])
        self.assertIn("Correct the key or a section", [w for w in self.CA.questions_json(sh)["words"] if w["kind"] == "sections"][0]["text"])

    def test_a_page_opened_before_the_app_was_restarted_is_told_to_reload_in_one_sentence(self):
        code, r, _ = call(self.base, "/api/create/keep", {"song": "x"}, "an-old-key")
        self.assertEqual(code, 403)
        # the server's one sentence for a stale page; the page itself turns it into "HypnoMix was restarted. Reload this page."
        self.assertEqual(r["error"], "open the app's own page to do this")
        self.assertNotIn("--", r["error"])

    def test_a_song_of_stems_is_heard_as_their_sum_never_as_its_first_stem(self):
        import numpy as np
        from hypnomix.create import audio
        CA = self.CA
        d = Path(self.td.name) / "stemsong"
        d.mkdir()
        sr = 44100
        t = np.arange(sr * 2) / sr
        a = (0.4 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        b = (0.4 * np.sin(2 * np.pi * 330 * t)).astype(np.float32)
        files = {}
        for name, y in (("Bass.wav", a), ("Keys.wav", b)):
            audio.save(d / name, np.stack([y, y], 1), sr, 24)
            files[name[:-4].lower()] = str((d / name).resolve())
        sheet = {"source": {"kind": "audio", "path": files["bass"], "mix": "", "stems": files}}
        st = {"mix": "", "source": str(d)}
        self.assertEqual(len(CA.song_stems(sheet)), 2)
        self.assertEqual(CA.song_audio(st, sheet, d), "")                                   # not made yet, and the first stem is not "the song"
        mix = Path(CA.song_audio(st, sheet, d, make=True))
        self.assertEqual(mix.parent, d / "mix")
        y, _ = audio.load(mix)
        self.assertGreater(float(np.corrcoef(y[:, 0], (a + b))[0, 1]), 0.99)               # both stems are in it
        self.assertLessEqual(audio.true_peak_db(y, sr), -0.99)
        self.assertEqual(CA.song_audio(st, sheet, d), str(mix))                             # made once, then found
        self.assertEqual(Path(CA.song_audio(st, sheet, d, make=True)).read_bytes(), mix.read_bytes())
        self.assertEqual(CA.song_audio({"mix": files["keys"], "source": str(d)}, sheet, d), files["keys"])   # a mix the person chose wins
        lone = {"source": {"kind": "audio", "path": files["bass"], "mix": "", "stems": {"bass": files["bass"]}}}
        self.assertEqual(CA.song_audio(st, lone, d), files["bass"])                         # one recording is the song
        # a texture "on the song's own recording" of such a song works on the sum, adding it up as its first step
        slug = self.new_song("Stem Source")
        sd = CA.song_dir(slug)
        sh = json.loads((sd / "sheets" / "sheet-1.json").read_text(encoding="utf-8"))
        sh["source"] = {"kind": "audio", "path": files["bass"], "mix": "", "stems": files}
        (sd / "sheets" / "sheet-2.json").write_text(json.dumps(sh), encoding="utf-8")
        st2, _ = CA.load_song(slug)
        st2["source"] = str(d)
        path, label, prep = CA.check_source(sd, st2, "audio", {"kind": "song"})
        self.assertEqual(Path(path).parent, sd / "mix")
        self.assertIn("added up", label)
        self.assertFalse(Path(path).exists())
        prep[1]()
        self.assertTrue(Path(path).is_file())
        self.assertNotEqual(Path(path).name, "Bass.wav")

    def test_a_stack_take_is_not_labelled_a_sketch_but_a_drum_take_whose_sound_is_one_is(self):
        CA = self.CA
        from hypnomix.create import sheet as S
        sh = S.new_sheet("Sk", 100, "4/4", "A minor", "Am F C G", "verse 4")
        d = Path(self.td.name) / "sketchsong"
        folder = d / "runs" / "1" / "stack-1"
        folder.mkdir(parents=True)
        files = lambda *rows: [{"name": n, "kind": k, "detail": {}} for n, k in rows]
        man = {"tool": "hypnomix stack", "takes": [
            {"n": 1, "files": files(("take-1.mid", "mid"), ("take-1-voices.wav", "wav")), "kept": False, "locked_bars": []},
            {"n": 2, "files": files(("take-2.mid", "mid"), ("take-2-sketch.wav", "wav")), "kept": False, "locked_bars": []}]}
        (folder / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        rec = dict(id=1, card="stack", title="Stack", seed=1, cmd="stack", values={}, preset="")
        rows = CA.collect(d, folder, "", rec, kept=[], reroll=None, sheet=sh, seen=[], heard=None, heard_dir=d / "heard")
        self.assertEqual([r["sketch"] for r in rows], [False, True])

    def test_the_kept_parts_are_heard_together_and_a_song_from_nothing_lands_as_a_project(self):
        slug = self.new_song("Together Song")
        q = urllib.parse.quote(slug)
        code, r, _ = self.post("/api/create/together", dict(song=slug))
        self.assertEqual(code, 400)
        self.assertIn("keep at least two parts", r["error"])
        for card in ("drums", "bass"):
            code, r, _ = self.post("/api/create/make", dict(song=slug, card=card, values={}, seed=2, takes=1))
            self.assertEqual(code, 200, r)
            self.assertEqual(self.wait_job()["status"], "done")
        s = self.state(slug)["song"]
        for tid in ("m1t1", "m2t1"):
            self.assertEqual(self.post("/api/create/keep", dict(song=slug, take=tid, state="kept"))[0], 200)
        self.assertIsNone(self.state(slug)["song"]["together"])
        code, r, _ = self.post("/api/create/together", dict(song=slug))
        self.assertEqual(code, 200, r)
        j = self.wait_job()
        self.assertEqual(j["status"], "done", j)
        tg = self.state(slug)["song"]["together"]
        self.assertTrue(tg["current"])
        self.assertEqual(tg["parts"], ["Drums", "Bass"])
        self.assertEqual(sorted(tg["audio"]), ["click", "part"])                              # no recording: no "song alone" and no "song + part"
        for kind in tg["audio"]:
            code, data, _ = call(self.base, f"/api/create/audio?song={q}&take=together&kind={kind}")
            self.assertEqual((code, data[:4]), (200, b"RIFF"), kind)
        code, _, _ = call(self.base, f"/api/create/audio?song={q}&take=together&kind=song")
        self.assertEqual(code, 404)
        # another kept part: what was heard is no longer all of them, and the page says so
        code, r, _ = self.post("/api/create/make", dict(song=slug, card="pad", values={}, seed=3, takes=1))
        self.assertEqual(self.wait_job()["status"], "done")
        self.post("/api/create/keep", dict(song=slug, take="m3t1", state="kept"))
        self.assertFalse(self.state(slug)["song"]["together"]["current"])
        # the end of a song from nothing: a project in the app's own folder, and the page names its files
        code, r, _ = self.post("/api/create/land", dict(song=slug, to="auto"))
        self.assertEqual(code, 200, r)
        self.assertEqual(self.wait_job()["status"], "done")
        L = self.state(slug)["song"]["land"]
        self.assertIn("A NEW REAPER project is made from the lead sheet alone", L["report"])
        code, r, _ = self.post("/api/create/land", dict(song=slug, to="auto", ok=True))
        self.assertEqual(code, 200, r)
        self.assertEqual(self.wait_job()["status"], "done")
        L = self.state(slug)["song"]["land"]
        self.assertIn("Together Song.rpp", L["made"])
        d = self.CA.song_dir(slug)
        self.assertTrue(Path(L["folder"]).is_dir() and d in Path(L["folder"]).parents)         # all of it inside the song's own folder
        self.assertTrue((Path(L["folder"]) / "Together Song.rpp").is_file())

    def test_the_scripts_keep_their_promises_to_a_person_using_the_keyboard_and_two_clicks(self):
        src = (Path(self.CA.__file__).with_name("create.js")).read_text(encoding="utf-8")
        self.assertIn("return await crMake()", src)                                       # a refused second click is a sentence on the page, not a lost promise
        self.assertIn("crAct(b).catch(err => showMsg(err.message))", src)
        self.assertIn("function crLeave()", src)                                           # another song: the sound stops and the player goes
        for call_ in ("crLeave(); CR.slug = arg", "crLeave(); CR.slug = ''"):
            self.assertIn(call_, src)
        self.assertIn("k === 'Escape'", src)                                               # Escape stops the sound
        self.assertIn("CR.refocus = true", src)                                            # k and r keep the keyboard on the take
        self.assertIn("function hearOptions(", src)                                        # the sections are offered as bars to hear
        self.assertNotIn("function hearHint(", src)                                        # the box no longer promises a section it does not choose
        chat = (Path(self.CA.__file__).with_name("chat.js")).read_text(encoding="utf-8")
        self.assertIn("it.what === 'part'", chat)                                          # the Assistant's plan card is its own words, not "run this command"
        self.assertIn("wants to make a part for your song", chat)

    # ---- the end-to-end checker's findings (the tab)
    def test_a_make_cut_off_by_a_restart_says_so_in_one_sentence(self):
        slug = self.new_song("Cut Off")
        rec = dict(id=1, card="pad", mode="pad", cmd="part", title="Pad", values={}, preset="", seed=1, n_takes=1, run="runs/1",
                   status="running", job=77, source="", seen=[], report="", lock="", started="00:00:00", recipe="", sets=[])
        self.CA.update_song(slug, lambda st: st["makes"].append(rec))
        m = self.state(slug)["song"]["makes"][0]                                               # the app has no job 77 (it was restarted)
        self.assertEqual(m["status"], "failed")
        self.assertEqual(m["reason"], "The app was restarted while this was running. Nothing was kept.")
        src = Path(self.CA.__file__).with_name("create.js").read_text(encoding="utf-8")
        self.assertIn("CR.lost = r.job.status === 'idle'", src)                                # the open page says it once, where the strip was
        self.assertIn("The app was restarted while this was running. Nothing was kept.", src)

    def test_the_keyboard_goes_back_to_the_control_after_the_page_is_drawn_again(self):
        src = Path(self.CA.__file__).with_name("create.js").read_text(encoding="utf-8")
        self.assertIn("function crWhere(", src)
        self.assertIn("function crRefocus()", src)
        self.assertIn("crRefocus();", src)
        for act in ("'card'", "'mode'", "'preset'", "'recipe'"):
            self.assertIn(act, src[src.index("const CR_KEEPS_PLACE"):src.index("async function crAct")])
        self.assertIn("CR.focus = crWhere(t); render();", src)                               # the Work-on select and the land radios
        self.assertNotIn("'play'", src[src.index("const CR_KEEPS_PLACE"):src.index("async function crAct")])   # after Play the space bar plays, it does not press

    def test_the_land_report_is_said_for_a_person_not_for_a_command_line(self):
        raw = ("hypnomix land: 1 part for Hypnomix Demo Song.rpp   seed 1\n"
               "The new REAPER project is written BESIDE the original, not in --out: /x/Hypnomix Demo Song (hypnomix land).rpp. This is the one "
               "place land writes outside --out; it is never written over anything.\n"
               "Parts\n  1  Pad (hypnomix)  take 1 of part  MIDI, 40 notes  bars 1-16, -0.00-40.00 s\n"
               "Song: Hypnomix Demo Song.rpp (a REAPER project, given)\n"
               "Session: not written (--to files)\n"
               "Settings\n  to = auto  (you set)\n  take =   (default)\n  role = Pad  (you set)\n  at_bar = 0  (default)\n"
               "Report only: nothing was written. With --out DIR it would write:\n  Pad take 1 bars 1-16.mid  (from take-1.mid, notes 40)\n")
        s = self.CA.plain_land(raw)
        self.assertNotIn("--", s)
        self.assertNotIn("Settings", s)
        self.assertNotIn("you set", s)
        self.assertNotIn("seed", s)
        self.assertNotIn("-0.00", s)
        self.assertTrue(s.startswith("Landing 1 part for Hypnomix Demo Song.rpp"))
        self.assertIn("Hypnomix Demo Song (hypnomix land).rpp", s)                               # a file's own name is never reworded
        self.assertIn("Nothing has been written yet. The second button would write these files:", s)
        self.assertIn("not in this app's folder", s)
        self.assertIn("Pad take 1 bars 1-16.mid", s)
        self.assertIn("bars 1-16, 0.00-40.00 s", s)
        self.assertIn("~/songs--the-folder/x.rpp", self.CA.plain("written to ~/songs--the-folder/x.rpp with --draft"))   # a folder's own "--" is not a flag

    def test_a_folder_of_stems_is_named_as_the_folder_when_landing(self):
        slug = self.new_song("Stems Song")
        d = self.CA.song_dir(slug)
        stems = Path(self.td.name) / "stems folder"
        stems.mkdir()
        (stems / "Bass.wav").write_bytes(b"RIFF" + bytes(100))
        take = dict(make=1, n=1, folder="runs/1/part-1", title="Pad", label="Pad")
        sheet_p = self.CA.current_sheet_path(d)
        argv = self.CA.land_adapter(d, {"source": str(stems)}, sheet_p, [take], "files")
        self.assertIn(f"--song={stems}", argv)                                                  # not "Bass.wav", the sheet's own first stem
        argv = self.CA.land_adapter(d, {"source": str(stems / "Bass.wav")}, sheet_p, [take], "files")
        self.assertFalse([a for a in argv if a.startswith("--song=")])

    def test_the_readers_click_question_names_what_the_page_can_do(self):
        s = self.CA.plain("bar lines: the first bar line moved 51 ms. Play the click to check; answer ok when they are right.")
        self.assertNotIn("Play the click to check", s)
        self.assertIn("\"With click\"", s)
        self.assertIn("\"The bar lines are right\"", s)

    def test_tool_help_is_read_as_sentences(self):
        for cmd in self.CA.create_commands():
            if not self.CA.tool_built(cmd):
                continue
            try:
                h = self.CA.params_payload(cmd)["help"]
            except Exception:
                continue
            self.assertFalse(re.match(r"^(hypnomix )?[a-z]+: ", h), (cmd, h[:60]))               # no "hypnomix drums:" in front
            self.assertNotIn("hypnomix leadsheet", h, cmd)
            self.assertNotRegex(h, r"(?<!\()\bhypnomix (part|feel|hear|land|drums|chords)\b", cmd)    # a file's own name, "(hypnomix land) 2.rpp", stays
            self.assertEqual(h[:1], h[:1].upper(), (cmd, h[:30]))
        h = self.CA.params_payload("drums")["help"]
        self.assertNotIn("Two modes", h)
        self.assertNotIn("FROM NOTHING", h)                                                       # the heading is a sentence, not capitals glued to the text
        self.assertIn("From nothing (the default).", h)
        self.assertEqual(self.CA.help_heading("WHAT IT DOES\n  It reads one file.", "WHAT IT DOES It reads one file."), "What it does. It reads one file.")

    def make_audio_takes(self, name):
        """A song with a kept stack take and one not kept (each: a sum and a voice), plus the folder of a make that did not finish."""
        slug = self.new_song(name)
        d = self.CA.song_dir(slug)
        run = d / "runs" / "1" / "stack-1"
        run.mkdir(parents=True)
        for n in (1, 2):
            for part in ("voice01", "stack"):
                (run / f"take-{n}-{part}.wav").write_bytes(b"RIFF" + bytes(50000))
        (d / "runs" / "2").mkdir()
        (d / "runs" / "2" / "half.wav").write_bytes(bytes(80000))

        def put(st):
            for n in (1, 2):
                st["takes"][f"m1t{n}"] = dict(id=f"m1t{n}", make=1, n=n, card="stack", title="Stack", state="kept" if n == 1 else "new",
                                              folder="runs/1/stack-1", mid=f"runs/1/stack-1/take-{n}-notes.mid", wav=f"runs/1/stack-1/take-{n}-stack.wav", audio={}, seed=1, lock=[],
                                              preview="", sketch=False, each=False,
                                              files=[dict(name=f"take-{n}-voice01.wav", kind="wav", detail={}), dict(name=f"take-{n}-stack.wav", kind="wav", detail={})])
            st["makes"].append(dict(id=1, card="stack", mode="stack", cmd="stack", title="Stack", status="done", takes=["m1t1", "m1t2"], run="runs/1", job=0))
            st["makes"].append(dict(id=2, card="pad", mode="pad", cmd="part", title="Pad", status="failed", reason="Stopped by you.", takes=[], run="runs/2", job=0))
        self.CA.update_song(slug, put)
        return slug, d

    def test_free_space_clears_audio_takes_and_the_folders_of_stopped_makes(self):
        slug, d = self.make_audio_takes("Disk Audio")
        code, r, _ = self.post("/api/create/tidy", dict(song=slug))
        self.assertEqual(code, 200, r)
        self.assertEqual((r["takes"], r["runs"]), (1, 1))
        run = d / "runs" / "1" / "stack-1"
        self.assertEqual(sorted(p.name for p in run.glob("*.wav")), ["take-1-stack.wav", "take-1-voice01.wav"])   # the kept take is whole
        self.assertFalse((d / "runs" / "2").exists())                                           # what a stopped make left is gone
        self.assertGreater(r["freed_mb"], 0.1)
        s = self.state(slug)["song"]
        self.assertTrue(s["takes"]["m1t2"]["tidied"] and s["takes"]["m1t2"]["wav"] is None)
        self.assertEqual(self.post("/api/create/tidy", dict(song=slug))[1]["runs"], 0)
        # keeping bars of a take whose sound was cleared is a sentence, not a crash
        code, r, _ = self.post("/api/create/reroll", dict(song=slug, take="m1t2", lock="1-2"))
        self.assertEqual(code, 400)
        self.assertIn("cleared to save space", r["error"])

    # ---- the Sampler card
    def sampler_song(self, name):
        """A new song with one kept drum part (a real .mid in its folder) and a short pitched clip to make an instrument from."""
        import numpy as np
        from hypnomix.create import audio, notes as N, sheet as S, smf
        slug = self.new_song(name)
        d = self.CA.song_dir(slug)
        sh = S.load(self.CA.current_sheet_path(d))
        part = N.Part("Bass", "bass", [N.Note(0.0, 1.0, 45, 100), N.Note(2.0, 1.0, 48, 90)])
        run = d / "runs" / "1" / "bass-1"
        run.mkdir(parents=True)
        smf.write_smf(run / "take-1.mid", [part], S.timemap(sh))
        st, _ = self.CA.load_song(slug)
        st["takes"]["m1t1"] = dict(id="m1t1", make=1, n=1, card="bass", title="Bass", state="kept", mid="runs/1/bass-1/take-1.mid",
                                   folder="runs/1/bass-1")
        self.CA.save_song(d, st)
        sr = 44100
        t = np.arange(sr) / sr
        y = (0.4 * np.sin(2 * np.pi * 220.0 * t) * np.minimum(1.0, 20 * t)).astype(np.float32)
        clip = Path(self.td.name) / f"{slug}-clip.wav"
        audio.save(clip, np.stack([y, y], 1), sr, 24)
        return slug, d, clip

    def test_the_sampler_card_is_listed_without_file_settings_and_says_it_takes_a_part(self):
        c = next(c for c in self.state()["cards"] if c["id"] == "sampler")
        self.assertTrue(c["available"])
        self.assertTrue(c["modes"][0]["part"])
        self.assertFalse(next(x for x in self.state()["cards"] if x["id"] == "chop")["modes"][0]["part"])
        code, r, _ = call(self.base, "/api/create/params?cmd=sampler")
        self.assertEqual(code, 200, r)
        names = [p["name"] for p in r["params"]]
        self.assertIn("release_ms", names)
        for k in self.CA.PATHY:
            self.assertNotIn(k, names)

    def test_a_sampler_make_refuses_a_missing_part_and_a_path_the_client_made_up(self):
        slug, d, clip = self.sampler_song("Sampler Refusals")
        src = {"kind": "file", "path": str(clip)}
        base = dict(song=slug, card="sampler", takes=1, draft=True, source=src)
        code, r, _ = self.post("/api/create/make", base)                                            # no part at all
        self.assertEqual(code, 400)
        self.assertIn("Keep a Drums, Bass, Pad", r["error"])
        for part in ({"kind": "file", "path": ""}, {"kind": "file", "path": str(clip)}, {"kind": "file", "path": "/nonexistent/x.mid"},
                     {"kind": "part", "take": "m9t9"}, {"kind": "part", "take": "../../x"}, "/etc/hosts"):
            code, r, _ = self.post("/api/create/make", dict(base, part=part))
            self.assertEqual(code, 400, part)
        code, r, _ = self.post("/api/create/make", dict(base, part={"kind": "part", "take": "m1t1"}, values={"midi": "/etc/hosts"}))   # a file-naming setting
        self.assertEqual(code, 400)
        self.assertIn("names a file", r["error"])
        self.assertEqual(self.state(slug)["song"]["makes"], [])                                     # a refused make leaves no record

    def test_a_sampler_make_plays_the_kept_part_found_by_the_app_itself(self):
        slug, d, clip = self.sampler_song("Sampler Make")
        mid_path, label = self.CA.check_part(d, self.CA.load_song(slug)[0], {"kind": "part", "take": "m1t1"})
        self.assertEqual(Path(mid_path), (d / "runs" / "1" / "bass-1" / "take-1.mid").resolve())
        self.assertEqual(label, "Bass")
        code, r, _ = self.post("/api/create/make", dict(song=slug, card="sampler", takes=1, draft=True, source={"kind": "file", "path": str(clip)},
                                                         part={"kind": "part", "take": "m1t1", "path": "/etc/hosts"}))   # an extra client path is ignored
        self.assertEqual(code, 200, r)
        j = self.wait_job(180)
        self.assertEqual(j["status"], "done", j)
        import shlex
        log = "\n".join(self.S.JOB["log"])
        self.assertIn(shlex.quote(f"--midi={mid_path}"), log)
        self.assertNotIn("/etc/hosts", log)
        m = self.state(slug)["song"]["makes"][-1]
        self.assertEqual(m["status"], "done", m)
        self.assertIn("playing Bass", m["source"])

    def test_the_sampler_card_in_the_page_script(self):
        src = Path(self.CA.__file__).with_name("create.js").read_text(encoding="utf-8")
        self.assertIn("function crPartHTML(", src)
        self.assertIn("Keep a Drums, Bass, Pad... part first, or choose a .mid file", src)
        self.assertIn("pick:midi:partpath", src)

    def test_the_stylesheet_fits_a_phone_and_a_second_take_of_a_part_is_said(self):
        src = Path(self.CA.__file__).with_name("create.js").read_text(encoding="utf-8")
        self.assertIn("@media (max-width:520px){.crbar{flex-wrap:wrap", src)                      # the player bar wraps, its title is one line
        self.assertIn(".cr .legend .ch{white-space:normal}", src)                                  # the chord legend does not run off the side
        self.assertIn("function crTwins(", src)                                                    # a second Pad is kept beside the first, and the page says so
        self.assertIn("is kept too", src)
        card = next(c for c in self.CA.CARDS if c["id"] == "texture")
        self.assertEqual(card["modes"][0]["takes"], 2)                                             # big sound files: two takes, not four, to start with

    def test_lingering_job_cleanup_prevents_cascading_409(self):
        from unittest import mock
        slug = self.new_song("Cleanup Song")

        def slow_popen(_argv):
            kw = dict(text=True, encoding="utf-8", errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if os.name == "nt":
                kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            else:
                kw["start_new_session"] = True
            return subprocess.Popen([sys.executable, "-u", "-c", "import time; time.sleep(30)"], **kw)

        # 1. A timeout in wait_job() must stop the job cleanly so the next request never gets HTTP 409.
        with mock.patch.object(self.S, "popen_job", side_effect=slow_popen):
            code, r, _ = self.post("/api/create/make", dict(song=slug, card="drums", values={}, seed=1, takes=1))
            self.assertEqual(code, 200, r)
            with self.assertRaises(AssertionError):
                self.wait_job(limit=0.15)
        self.assertNotEqual(self.S.JOB["status"], "running")

        # 2. A job abandoned mid-run is also stopped cleanly by addCleanup / tearDown.
        with mock.patch.object(self.S, "popen_job", side_effect=slow_popen):
            code, r, _ = self.post("/api/create/make", dict(song=slug, card="drums", values={}, seed=2, takes=1))
            self.assertEqual(code, 200, r)
            self.assertEqual(self.post("/api/create/make", dict(song=slug, card="drums", takes=1))[0], 409)
            self.doCleanups()
        self.assertNotEqual(self.S.JOB["status"], "running")
        self.addCleanup(self._stop_job)

        # Follow-up make succeeds instead of cascading into 409.
        code, r, _ = self.post("/api/create/make", dict(song=slug, card="drums", values={}, seed=3, takes=1))
        self.assertEqual(code, 200, r)
        self.assertEqual(self.wait_job()["status"], "done")


if __name__ == "__main__":
    unittest.main()
