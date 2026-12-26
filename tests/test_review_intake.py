"""The Review intake and "Train on my taste" (hypnomix/app/dawintake.py, daw/js/review_intake.js, the hooks in dawreview.py
and review.js): answers are checked, remembered (the most common of the last five), mapped onto the tools' own options,
written to the scan folder as intake.json, and the taste traits are plain sentences with keep switches."""
import json
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import dawintake as IN
from hypnomix.app import dawreview as DR
from hypnomix.app import server as SV
from tests import _jscheck
from tests.test_quick_mix_scan import _make_studio_session
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"


class Home(unittest.TestCase):
    """A fresh HYPNOMIX_HOME and app home per test."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.home = Path(self.td.name).resolve()
        self.env = mock.patch.dict("os.environ", {"HYPNOMIX_HOME": str(self.home / "hm"), "HYPNOMIX_APP_HOME": str(self.home / "app")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.td.cleanup()


class Answers(Home):
    def test_unknown_values_are_refused_and_unknown_fields_dropped(self):
        with self.assertRaises(ValueError):
            IN.clean({"pitch": "extreme"})
        with self.assertRaises(ValueError):
            IN.clean({"lufs": 5})
        with self.assertRaises(ValueError):
            IN.clean({"references": ["/nowhere/x.wav"]})
        with self.assertRaises(ValueError):
            IN.clean({"references": ["notes.txt"]})
        self.assertEqual(IN.clean({"genre": "  Pop   ballad ", "bogus": 1}), {"genre": "Pop ballad"})

    def test_remembered_is_the_most_common_of_the_last_five(self):
        self.assertEqual(IN.remembered()["pitch"], "gentle")                      # built-in
        for i in range(3):
            IN.save(f"/p/S{i}.ardour", {"pitch": "firm"})
        IN.save("/p/S3.ardour", {"pitch": "barely"})
        self.assertEqual(IN.remembered()["pitch"], "firm")                        # always changing it makes it the default
        for i in range(4, 9):
            IN.save(f"/p/S{i}.ardour", {"pitch": "barely"})
        self.assertEqual(IN.remembered()["pitch"], "barely")                      # only the last five count

    def test_this_songs_answers_come_back_for_this_song_only(self):
        IN.save("/p/A.ardour", {"genre": "Rock", "loudness": "loud"})
        self.assertEqual(IN.prefilled("/p/A.ardour")["genre"], "Rock")
        self.assertEqual(IN.prefilled("/p/B.ardour")["genre"], "")                # genre is per song...
        self.assertEqual(IN.prefilled("/p/B.ardour")["loudness"], "loud")         # ...the rest is remembered

    def test_simple_mode_uses_the_polish_preset_and_does_not_remember_it(self):
        a = IN.resolve({"polish": "raw"}, simple=True)
        self.assertEqual((a["pitch"], a["timing"], a["scan_type"]), ("barely", "leave", "mastering"))
        a = IN.resolve({"polish": "raw", "pitch": "firm"}, simple=True)
        self.assertEqual(a["pitch"], "firm")                                      # an answer given wins over the preset
        IN.save("/p/S.ardour", {"polish": "raw", "genre": "Pop"}, simple=True)
        r = IN.remembered()
        self.assertEqual((r["polish"], r["pitch"], r["scan_type"]), ("raw", "gentle", "quick_mix"))

    def test_answers_map_onto_existing_options(self):
        d = IN.derive(IN.resolve({"pitch": "barely", "timing": "leave", "loudness": "loud", "vocal": "upfront", "genre": "Pop"}))
        self.assertEqual(d["prefs"]["taste"], {"tuning_amount": 35, "timing": "off"})
        self.assertEqual(d["targets"], {"lufs": -9.0})
        self.assertIn("vocals up front", d["notes"])
        d = IN.derive(IN.resolve({"timing": "gentle", "pitch_amount": 55, "lufs": -12.5}))
        self.assertEqual(d["prefs"]["taste"], {"tuning_amount": 55, "timing_amount": 75})
        self.assertEqual(d["targets"], {"lufs": -12.5})

    def test_the_first_reference_becomes_scan_like_only_with_a_bounce(self):
        ref = self.home / "ref.wav"
        ref.write_bytes(b"RIFF")
        a = IN.resolve({"references": [str(ref)]})
        self.assertEqual(IN.scan_args(a, True), ["--like", str(ref)])
        self.assertEqual(IN.scan_args(a, False), [])


class Taste(Home):
    PROF = {"level_vs_lead": {"harmony": {"median": -3.2}, "drums": {"median": 0.2}, "bass": {"median": 2.4}},
            "pan_width": {"keys/guitar/synth": {"median": 0.7}, "lead": {"median": 0.0}, "drums": {"median": 0.02}},
            "reverb_send_db": {"lead": {"median": -12}}, "harmony_timing_ms": {"median": 30}, "main_chain": [("EQ", 3)]}
    AUDIO = {"integrated_lufs": {"median": -11.4}, "crest_factor_db": {"median": 8}, "spectral_centroid_hz": {"median": 2100},
             "true_peak_dbtp": {"median": -1.2}, "side_to_mid_db": {"median": -9}}

    def test_traits_are_plain_sentences(self):
        t = {x["id"]: x["text"] for x in IN.traits_from(self.PROF, self.AUDIO)}
        self.assertEqual(t["level:harmony"], "Your harmonies sit about 3 dB below your lead vocal.")
        self.assertEqual(t["level:drums"], "Your drums sit level with your lead vocal.")
        self.assertEqual(t["pan:keys/guitar/synth"], "You pan keys and guitars wide.")
        self.assertEqual(t["pan:drums"], "You keep drums in the centre.")
        self.assertNotIn("pan:lead", t)
        self.assertIn("-11 LUFS", t["lufs"])

    def _train(self, files, run=None):
        srv = types.SimpleNamespace(JOB={"id": 1, "log": []})

        def run_job(kind, title, steps, sdir="", watch=()):
            srv.JOB["id"] += 1
            queue = list(steps)
            while queue:
                _label, act, _must = queue.pop(0)
                act()
        srv.run_job = run_job
        return srv, IN.start_training(srv, files)

    def test_training_reads_sets_and_songs_and_stores_traits_with_keep_switches(self):
        als, wav, rpp = self.home / "A.als", self.home / "b.wav", self.home / "C.rpp"
        for p in (als, wav, rpp):
            p.write_bytes(b"x")
        with mock.patch("hypnomix.workflow.library.read_set", return_value={"taste": {"song": "A"}}), \
             mock.patch("hypnomix.workflow.taste.across", return_value=self.PROF), \
             mock.patch("hypnomix.ears.measure.measure", return_value={}), \
             mock.patch("hypnomix.session.profile.audio_metrics", return_value={k: v["median"] for k, v in self.AUDIO.items()}):
            srv, r = self._train([str(als), str(wav), str(rpp)])
        self.assertEqual(r["files"], 3)
        v = IN.taste_view()
        self.assertTrue(v["trained"])
        self.assertEqual(v["sources"], ["A.als", "C.rpp", "b.wav"])                # names only, never folders
        self.assertTrue(any("C.rpp" in s for s in v["skipped"]))                   # only Ableton sets carry levels and pans
        self.assertTrue(all(t["kept"] for t in v["traits"]))

    def test_keep_switch_and_anchors_pull_a_target_part_way(self):
        als = self.home / "A.als"
        als.write_bytes(b"x")
        wav = self.home / "b.wav"
        wav.write_bytes(b"x")
        with mock.patch("hypnomix.workflow.library.read_set", return_value={"taste": {"song": "A"}}), \
             mock.patch("hypnomix.workflow.taste.across", return_value=self.PROF), \
             mock.patch("hypnomix.ears.measure.measure", return_value={}), \
             mock.patch("hypnomix.session.profile.audio_metrics", return_value={k: v["median"] for k, v in self.AUDIO.items()}):
            self._train([str(als), str(wav)])
        a = IN.resolve({"loudness": "streaming"})
        self.assertEqual(IN.derive(a)["targets"]["lufs"], -12.7)                   # -14 moved half-way (1.3 LU) toward -11.4
        IN.set_kept({"lufs": False})
        self.assertEqual(IN.derive(a)["targets"]["lufs"], -14.0)                   # a dropped trait anchors nothing
        with self.assertRaises(ValueError):
            IN.set_kept({"lufs": "no"})
        self.assertEqual(IN.toward(-14, -5), -12.0)                                # never more than 2 LU from the default

    def test_bad_file_lists_are_refused(self):
        with self.assertRaises(ValueError):
            IN.clean_taste_files([])
        with self.assertRaises(ValueError):
            IN.clean_taste_files(["/nowhere/a.als"])
        txt = self.home / "a.txt"
        txt.write_text("x", encoding="utf-8")
        with self.assertRaises(ValueError):
            IN.clean_taste_files([str(txt)])


class Routes(Home):
    def setUp(self):
        super().setUp()
        self.sess = _make_studio_session(self.home / "proj")
        self.captured = {}
        self._job_id = SV.JOB["id"]                  # a fake run_job sets a text id: put the real one back afterwards

        def fake_run_job(kind, title, steps, out_dir):
            self.captured.update(kind=kind, steps=steps, out_dir=out_dir)
            SV.JOB["id"] = "job-1"
        eng = mock.MagicMock()
        eng.dirty = False
        self.patches = [mock.patch.object(DR, "_engine", return_value=eng),
                        mock.patch.object(DR, "open_session", return_value=(self.sess, False)),
                        mock.patch.object(SV, "run_job", side_effect=fake_run_job)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        SV.JOB["id"] = self._job_id
        super().tearDown()

    def test_get_intake_is_prefilled(self):
        for n in range(3):          # a clear habit (3 of the last 5) beats the genre's usual loudness
            IN.save("/p/Old%d.ardour" % n, {"loudness": "loud"})
        code, r = DR.handle_get(SV, "/api/dawreview/intake", {})
        self.assertEqual(code, 200)
        self.assertEqual(r["answers"]["loudness"], "loud")
        self.assertEqual(r["session"], self.sess.name)
        self.assertIn("Pop", r["genres"])

    def test_scan_carries_the_intake_into_the_folder_and_the_command(self):
        ref = self.home / "ref.wav"
        ref.write_bytes(b"RIFF")
        body = {"save": True, "intake": {"simple": False, "answers": {
            "genre": "Rock", "pitch": "firm", "timing": "leave", "loudness": "loud", "references": [str(ref)], "scan_type": "mastering"}}}
        code, res = DR.handle_post(SV, "/api/dawreview/scan", body)
        self.assertEqual(code, 200)
        self.assertEqual(res["scan_mode"], "mastering")
        cmd = self.captured["steps"][-1][1]
        self.assertEqual(cmd[cmd.index("--like") + 1], str(ref))
        d = Path(res["dir"])
        ij = json.loads((d / "intake.json").read_text(encoding="utf-8"))
        self.assertEqual(ij["answers"]["genre"], "Rock")
        self.assertEqual(ij["targets"], {"lufs": -9.0})
        self.assertEqual(ij["prefs"]["taste"], {"tuning_amount": 100, "timing": "off"})
        self.assertEqual(IN.remembered()["loudness"], "loud")                      # remembered for the next song
        self.assertEqual(IN.prefilled(self.sess)["genre"], "Rock")

    def test_simple_scan_is_the_full_scan_with_two_answers(self):
        code, res = DR.handle_post(SV, "/api/dawreview/scan", {"save": True, "intake": {"simple": True, "answers": {"polish": "raw", "genre": "Pop"}}})
        self.assertEqual(code, 200)
        self.assertEqual(res["scan_mode"], "mastering")
        ij = json.loads((Path(res["dir"]) / "intake.json").read_text(encoding="utf-8"))
        self.assertEqual((ij["answers"]["pitch"], ij["answers"]["timing"], ij["strength"]), ("barely", "leave", 50))

    def test_bad_intake_changes_nothing(self):
        with self.assertRaises(ValueError):
            DR.handle_post(SV, "/api/dawreview/scan", {"save": True, "intake": {"answers": {"pitch": "wild"}}})
        self.assertFalse(self.captured)
        self.assertFalse(IN.store_path().exists())

    def test_scan_without_intake_is_unchanged(self):
        code, res = DR.handle_post(SV, "/api/dawreview/scan", {"save": True, "scan_mode": "quick_mix"})
        self.assertEqual(code, 200)
        self.assertNotIn("--like", self.captured["steps"][-1][1])
        self.assertFalse((Path(res["dir"]) / "intake.json").exists())

    def test_scans_amounts_and_loudness_read_the_intake(self):
        from hypnomix.workflow import oversight as O
        from hypnomix.workflow import scan as SC
        code, res = DR.handle_post(SV, "/api/dawreview/scan", {"save": True, "intake": {"answers": {"pitch": "barely", "loudness": "dynamic"}}})
        d = Path(res["dir"])
        f = {"tool": "tune", "kind": "tune", "edit": {"op": "tune"}}
        pr = IN.prefs_for(d)
        if O.scalable(f)[0]:
            self.assertEqual(O.default_amount(f, pr), 35)
        self.assertEqual(IN.read_intake(d)["targets"]["lufs"], -16.0)
        out = SC.target_check("-14.2 LUFS  TP -3.0 dBTP", d)
        self.assertTrue(any("-16" in x["problem"] for x in out), out)               # the intake's target, not the saved -14

    def test_taste_routes(self):
        code, r = DR.handle_post(SV, "/api/dawreview/taste/train", {"files": []})
        self.assertEqual(code, 400)
        code, r = DR.handle_post(SV, "/api/dawreview/taste/keep", {"kept": {"x": True}})
        self.assertEqual(code, 400)
        code, r = DR.handle_get(SV, "/api/dawreview/taste", {})
        self.assertEqual((code, r["trained"]), (200, False))


class Page(unittest.TestCase):
    """review_intake.js run against a small stand-in for the page."""
    STAGE = r"""
var window = globalThis;
function El(tag) { this.tag = tag; this.kids = []; this.attrs = {}; this.style = {}; this.listeners = {}; this.id = ''; this.value = ''; this.checked = false;
  this.classList = { _s: [], add: function (c) { this._s.push(c); }, contains: function (c) { return this._s.indexOf(c) >= 0; } }; }
El.prototype.nodeType = 1;
El.prototype.append = function () { for (var i = 0; i < arguments.length; i++) this.kids.push(arguments[i]); };
El.prototype.setAttribute = function (k, v) { this.attrs[k] = v; };
El.prototype.addEventListener = function (t, f) { this.listeners[t] = f; };
El.prototype.text = function () { return (typeof this === 'string' ? this : this.kids.map(function (k) { return typeof k === 'string' ? k : k.text(); }).join('')); };
El.prototype.find = function (pred, acc) { acc = acc || []; if (pred(this)) acc.push(this); this.kids.forEach(function (k) { if (typeof k !== 'string') k.find(pred, acc); }); return acc; };
var document = { createElement: function (t) { return new El(t); }, createTextNode: function (s) { return String(s); }, documentElement: { dataset: { layoutMode: 'simple' } } };
"""
    BODY = r"""
var posts = [];
HX.api = { get: function (u) { return Promise.resolve({ answers: { genre: '', polish: 'light', pitch: 'gentle', timing: 'gentle', loudness: 'streaming', vocal: 'balanced', brightness: 'neutral', scan_type: 'quick_mix', work_with_me: false, references: [] },
  genre_guess: 'house / dance', genre_why: '124 BPM', genres: ['Pop', 'Rock'], taste: { trained: false, traits: [] }, session: 'S.ardour' }); },
  post: function (u, b) { posts.push([u, b]); return Promise.resolve({}); } };
var redraws = 0;
function settle() { var p = Promise.resolve(); for (var i = 0; i < 20; i++) p = p.then(function () {}); return p; }
var out = {};
(async function () {
  var opts = { redraw: function () { redraws++; }, start: function () {}, cancel: function () {}, picker: function () { return document.createElement('div'); } };
  var first = HX.reviewIntake.panel(opts);
  out.loadingText = first.el.text();
  await settle();
  var simple = HX.reviewIntake.panel(opts);
  out.simple = simple.simple;
  out.simpleQuestions = simple.el.find(function (e) { return e.classList.contains('rvi-q'); }).map(function (e) { return e.text(); });
  out.simpleButtons = simple.el.find(function (e) { return e.tag === 'button'; }).map(function (e) { return e.text(); });
  out.genreGuessed = simple.el.find(function (e) { return e.id === 'rviGenre'; })[0].kids.some(function (o) { return typeof o !== 'string' && o.text() === 'house / dance (my guess)'; });
  var raw = simple.el.find(function (e) { return e.attrs['data-v'] === 'raw'; })[0];
  raw.listeners.click();
  out.sp = HX.reviewIntake.payload(function () { return 'quick'; });
  /* opening the taste section takes its invitation away: a page writes an appended null as the word "null" */
  var gone = function (p) { return p.el.kids.filter(function (k) { return k == null; }).length; };
  simple.el.find(function (e) { return e.id === 'rviStartTaste'; })[0].listeners.click();
  await settle(); HX.reviewIntake.panel(opts); await settle();
  out.nulls = [gone(HX.reviewIntake.panel(opts))];
  /* Advanced */
  await settle(); document.documentElement.dataset.layoutMode = 'advanced';
  HX.reviewIntake.reset(); HX.reviewIntake.panel(opts); await settle();
  var adv = HX.reviewIntake.panel(opts);
  out.advQuestions = adv.el.find(function (e) { return e.classList.contains('rvi-q'); }).map(function (e) { return e.text(); });
  out.nulls.push(gone(adv));
  out.advHasWork = adv.el.find(function (e) { return e.id === 'rviWork'; }).length === 1;
  var firm = adv.el.find(function (e) { return e.attrs['data-v'] === 'firm'; })[0]; firm.listeners.click();
  var work = adv.el.find(function (e) { return e.id === 'rviWork'; })[0]; work.checked = true; work.listeners.change();
  out.ap = HX.reviewIntake.payload(function () { return 'mastering'; });
  print(JSON.stringify(out));
})().catch(function (e) { print(JSON.stringify({ error: String(e && e.stack || e) })); });
"""

    def test_simple_has_two_questions_and_advanced_has_the_rest(self):
        cmd = _jscheck.need_runner(self)
        util = (JS / "util.js").read_text(encoding="utf-8")
        h_src = util[util.index("  HX.h = function"):util.index("  HX.$ = ")]
        src = self.STAGE + "var HX = window.HX = {};\n" + h_src + "\n" + (JS / "review_intake.js").read_text(encoding="utf-8") + "\n" + self.BODY
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertNotIn("error", o, o.get("error"))
        self.assertIn("Looking at your song", o["loadingText"])
        self.assertTrue(o["simple"])
        self.assertEqual(o["nulls"], [0, 0], "the word null on the page")
        self.assertEqual(o["simpleQuestions"], ["What kind of music is it?", "How polished?"])
        self.assertIn("Improve the mix (measured checks)", o["simpleButtons"])
        self.assertTrue(o["genreGuessed"])
        self.assertEqual(o["sp"]["intake"], {"simple": True, "answers": {"genre": "house / dance", "polish": "raw", "critic_rounds": 3}})
        self.assertEqual(o["sp"]["mode"], "mastering")
        for q in ("Pitch correction", "Timing", "Loudness", "Vocal level", "Brightness", "Listening critic passes"):
            self.assertIn(q, o["advQuestions"])
        self.assertTrue(o["advHasWork"])
        a = o["ap"]["intake"]["answers"]
        self.assertEqual((a["pitch"], a["scan_type"], o["ap"]["askFirst"]), ("firm", "mastering", True))

    def test_hooks_are_small_and_in_place(self):
        rv = (JS / "review.js").read_text(encoding="utf-8")
        self.assertEqual(rv.count("HX.reviewIntake.panel("), 2)                 # the two places that ask which scan to run
        self.assertIn("payload.intake = IKP.intake", rv)
        html = (ROOT / "hypnomix" / "app" / "daw" / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index("js/review_intake.js"), html.index("js/review.js"))


if __name__ == "__main__":
    unittest.main()
