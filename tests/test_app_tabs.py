"""App tabs: a tab switch never shows the old view, the Songs link opens Songs, a scan that stopped has no review to open,
the form's pasted paths, the Tools tab. The page's script cannot run here, so it is held to the source; the server's half runs."""
import unittest
from pathlib import Path

from hypnomix.app import chat, server

APP = Path(__file__).resolve().parent.parent / "hypnomix" / "app"
UI = (APP / "ui.py").read_text(encoding="utf-8")
CHAT_JS = (APP / "chat.js").read_text(encoding="utf-8")
TEACHER = (APP / "teacher.js").read_text(encoding="utf-8")


class TabSwitch(unittest.TestCase):
    def test_render_drops_a_view_that_was_slow_to_build(self):
        r = UI[UI.index("async function render()"):UI.index("document.addEventListener('click', async e")]
        self.assertIn("const gen = S.rgen = (S.rgen || 0) + 1", r)
        for view, call in (("prefs", "prefsView()"), ("wiki", "wikiView()"), ("teach", "teachView()"), ("store", "storeView()")):
            self.assertRegex(r, r"const h = await " + call.replace("(", r"\(").replace(")", r"\)") + r"; if \(gen !== S\.rgen\) return; m\.innerHTML = h")
        self.assertIn("await pollProbe(); if (gen !== S.rgen) return;", r)

    def test_a_late_assistant_reply_does_not_draw_over_another_tab(self):
        self.assertIn("function chatDraw() {\n  if (S.view !== 'chat') return;", CHAT_JS)

    def test_list_models_asks_for_the_provider_on_screen(self):
        self.assertIn("post('/api/chat/models', {provider: $('#cprov').value})", CHAT_JS)
        self.assertEqual(chat.active("ollama")[0], "ollama")
        self.assertNotEqual(chat.active("not-a-provider")[0], "not-a-provider")

    def test_the_tools_tab_opens_the_list(self):
        self.assertIn("t.dataset.view === 'tools' && t.classList.contains('tab') ? {tool: null}", UI)


class SongsLink(unittest.TestCase):
    def test_an_address_naming_a_tab_wins_over_the_teacher_auto_open(self):
        self.assertIn("const linked = !!location.hash;", TEACHER)
        self.assertIn("if (!linked && st.teach && st.daw && S.view === 'home') go('teach')", TEACHER)


class FirstPassForm(unittest.TestCase):
    def test_a_click_that_blurs_the_path_box_keeps_its_button(self):
        self.assertIn("if (ptrDown) setTimeout(render, 0); else render();", UI)
        self.assertIn("document.addEventListener('pointerdown'", UI)

    def test_bounce_and_song_you_love_have_a_path_box_and_clear_with_or_without_a_chooser(self):
        self.assertIn('id="mixp" data-form="mix"', UI)
        self.assertIn('id="likep" data-form="like"', UI)
        self.assertNotIn("${ch ? `<span class=\"path\">${esc(f.mix)", UI)
        self.assertIn("${f.mix ? '<button data-clear=\"mix\">Clear</button>' : ''}", UI)
        self.assertIn("${f.like ? '<button data-clear=\"like\">Clear</button>' : ''}", UI)


class ActivityReview(unittest.TestCase):
    def test_has_review_is_only_for_a_folder_with_findings_in_the_scan_area(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            old = server.work
            server.work = lambda: Path(t)
            try:
                d = Path(t) / "scan" / "Demo"
                d.mkdir(parents=True)
                self.assertFalse(server._has_review(str(d)))          # stopped before anything was written
                self.assertFalse(server._has_review(None))
                (d / "findings.json").write_text("{}", encoding="utf-8")
                self.assertTrue(server._has_review(str(d)))
                other = Path(t) / "demo"
                other.mkdir()
                (other / "findings.json").write_text("{}", encoding="utf-8")
                self.assertFalse(server._has_review(str(other)))      # outside the app's scan folder
            finally:
                server.work = old

    def test_the_page_shows_the_button_only_with_a_review(self):
        self.assertIn("const back = !running && j.dir && j.has_review ?", UI)
        self.assertIn("has_review=_has_review(JOB[\"dir\"])", (APP / "server.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
