"""Review says only what is true about who measured a song and who heard it. It used to list ten "AI listeners" that nothing
ran, with reports, chords and a summary nobody wrote. Now: the scan measures, and one optional Listener hears the bounce,
when the person asks for it and has said yes."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import chat as CH, guided_review as GR
from tests import _jscheck, _timeouts
from tests.test_guided_review import GuidedReviewBase, _make_scan_dir

REPO = Path(__file__).resolve().parents[1]
JS = REPO / "hypnomix" / "app" / "daw" / "js"
ARTICLES = REPO / "hypnomix" / "app" / "wiki" / "articles"


class StatusTests(GuidedReviewBase):
    def test_ready_only_with_a_key_or_a_model_on_this_computer(self):
        save = CH.update_settings
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": "", "OPENROUTER_API_KEY": ""}):
            self.assertFalse(GR.listener_status()["configured"])
            save({"listen_provider": "gemini"})
            st = GR.listener_status()
            self.assertEqual((st["configured"], st["provider"]), (False, "gemini"))
            self.assertIn("no key is saved", st["note"])
            view = save({"listen_provider": "gemini", "listen_key": "k" * 20, "listen_model": "gemini-3.5-flash"})
            st = GR.listener_status()
            self.assertEqual((st["configured"], st["model"]), (True, "gemini-3.5-flash"))
            by_id = {o["id"]: o for o in view["listen"]["options"]}
            self.assertEqual([o["local"] for o in (by_id["gemini"], by_id["local"])], [False, True])
            self.assertTrue(by_id["local"]["has_key"], "a model on this computer needs no key")
            self.assertNotIn("k" * 20, json.dumps(view))
            save({"listen_provider": "local"})
            self.assertTrue(GR.listener_status()["configured"])


class AskTests(GuidedReviewBase):
    ON = {"configured": True, "label": "Listener", "note": "Listener ready."}

    def ask(self, body, status=None):
        with mock.patch.object(GR, "ask_listener_soon") as soon, mock.patch.object(GR, "listener_status", return_value=status or self.ON):
            code, r = GR._post("/api/review/guided/listen", body)
        return code, r, soon

    def test_without_a_song_a_listener_or_a_bounce_nothing_is_asked(self):
        sd = _make_scan_dir(self.work_dir)
        code, r, soon = self.ask({})
        self.assertEqual(code, 400, r)
        soon.assert_not_called()
        code, r, soon = self.ask({"dir": str(sd)}, {"configured": False, "note": "No Listener is set up."})
        self.assertEqual((code, r["error"]), (409, "No Listener is set up."))
        soon.assert_not_called()
        code, r, soon = self.ask({"dir": str(sd)})
        self.assertEqual(code, 409, r)
        self.assertIn("no bounce", r["error"])
        soon.assert_not_called()

    def test_with_all_three_the_question_goes_to_the_chat(self):
        import wave
        sd, mix = _make_scan_dir(self.work_dir), self.root / "mix.wav"
        with wave.open(str(mix), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 8000)
        GR.quick_listen(sd, bounce_path=mix)
        code, r, soon = self.ask({"dir": str(sd)})
        self.assertEqual(code, 200, r)
        self.assertIn("until you say yes", r["line"])
        soon.assert_called_once()
        self.assertEqual(Path(soon.call_args[0][0]).resolve(), sd.resolve())


class QuestionTests(GuidedReviewBase):
    def test_what_was_answered_before_the_scan_is_told(self):
        from hypnomix.app import dawintake as IN
        sd = _make_scan_dir(self.work_dir)
        self.assertEqual(GR.listen_question(sd), GR.LISTEN_QUESTION)
        IN.write_intake(sd, dict(IN.DEFAULTS, vocal="upfront", genre="Rock", favorite_artists="loud\n  guitars"))
        q = GR.listen_question(sd)
        self.assertTrue(q.startswith(GR.LISTEN_QUESTION), q)
        for word in ("vocals up front", "Rock", "loud guitars"):
            self.assertIn(word, q[len(GR.LISTEN_QUESTION):])

    def test_that_question_is_the_one_asked(self):
        import wave
        from hypnomix.app import dawintake as IN
        sd, mix = _make_scan_dir(self.work_dir), self.root / "mix.wav"
        with wave.open(str(mix), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 8000)
        GR.quick_listen(sd, bounce_path=mix)
        IN.write_intake(sd, dict(IN.DEFAULTS, vocal="tucked"))
        with mock.patch.object(CH, "listen_tool", return_value="The person chose not to send the audio.") as ask, mock.patch.object(GR, "_cut_excerpt"):
            GR.ask_listener(sd)
        self.assertIn("vocals tucked into the mix", ask.call_args[0][0]["question"])


class SummaryTests(unittest.TestCase):
    def summary(self, findings):
        cmd = _jscheck.need_runner(self)
        src = (JS / "review.js").read_text(encoding="utf-8")
        body = src[src.index("  function scanSummary(findings) {"):src.index("  HX.scanSummary = scanSummary;")]
        with tempfile.TemporaryDirectory(prefix="hypnomix-summary-") as td:
            f = Path(td) / "case.js"
            f.write_text(body + "\nconsole.log(JSON.stringify(scanSummary(" + json.dumps(findings) + ")));", encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_every_line_is_one_of_the_findings(self):
        found = [{"tool": "vocallevel", "track": "Lead", "severity": "high", "problem": "One line is quiet", "fix": "Lift it 2 dB"},
                 {"tool": "mixcheck", "track": "Bass", "severity": "low", "problem": "Boomy at 80 Hz", "fix": ""},
                 {"tool": "measure", "track": "Mix", "severity": "med", "problem": "True peak is over", "fix": "Lower the ceiling to -1 dB"}]
        s = self.summary(found)
        self.assertEqual(s["mix"], ["Lead: One line is quiet", "Bass: Boomy at 80 Hz"])
        self.assertEqual(s["master"], ["True peak is over"])
        self.assertEqual((s["mixCount"], s["masterCount"]), (2, 1))
        self.assertIn("3 findings: 2 about the mix, 1 about loudness and mastering, on Lead, Bass.", s["line"])

    def test_the_same_thing_many_times_is_one_line_and_reports_are_named(self):
        hits = [{"tool": "timing", "kind": "timing", "track": "Bass", "severity": "high", "problem": f"LOW END: beat hit {n} ms early", "fix": "nudge it"} for n in (58, 63, 64)]
        qc = {"tool": "qc", "track": "mix", "severity": "high", "problem": "qc of the mix FAILED release checks", "fix": "FAIL (4 fail)\n  \u2713 Format"}
        info = {"tool": "translate", "track": "mix", "severity": "info", "problem": "translate of the mix", "fix": "# Translation check"}
        for f in hits + [qc, info]:
            f["plain"] = GR._plain_title(f, f["track"])
        s = self.summary(hits + [qc, info])
        self.assertEqual(s["mix"], ["Bass: low end, beat hit 58 ms early (and 2 more like it)"])
        self.assertEqual(s["master"], ["The mix does not pass all release checks yet"])
        self.assertEqual(info["plain"], "How the mix holds up on other speakers")

    def test_nothing_found_gives_no_advice(self):
        self.assertEqual(self.summary([]), {"line": "The scan found nothing to fix.", "mix": [], "master": [], "mixCount": 0, "masterCount": 0})


class WordsTests(unittest.TestCase):
    GHOSTS = re.compile(r"flamingo|tinymu|qwen\d?-?(omni|audio)|mir pipeline|hybrid listener|multi-choice ai listener|consensus notes|listening agent|listening critic pass|listening review", re.I)

    def test_no_listener_is_named_that_nothing_runs(self):
        files = sorted(JS.glob("*.js")) + sorted((JS.parent / "css").glob("*.css")) + [JS.parent / "index.html"] + sorted(ARTICLES.glob("*.html"))
        bad = [f"{f.name}:{i}: {ln.strip()[:120]}" for f in files for i, ln in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if self.GHOSTS.search(ln)]
        self.assertEqual(bad, [])

    def test_the_wiki_names_the_listeners_there_are(self):
        from hypnomix.ears import critique as L
        text = (ARTICLES / "18-assistant.html").read_text(encoding="utf-8")
        part = text[text.index("2 · Set up the Listener"):text.index("3 · Ask it to listen")]
        self.assertEqual(sorted(L.LISTENERS), ["gemini", "local", "openrouter"])
        for word in ("Google Gemini", "OpenRouter", "Gemma 4 E4B"):
            self.assertIn(word, part)
        for m, _note in L.LISTENERS["gemini"]["picks"]:
            self.assertIn(m, part)


if __name__ == "__main__":
    unittest.main()
