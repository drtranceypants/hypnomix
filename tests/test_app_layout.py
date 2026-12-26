"""App layout and feedback: the Teacher sidebar under the header, link colours, the disk care box, the setup footer, the
Preferences saved message, Record with the receiver down, the Light / Dark choice. The page cannot run here, so it is held to the source."""
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "hypnomix" / "app"
UI = (APP / "ui.py").read_text(encoding="utf-8")
TEACHER = (APP / "teacher.js").read_text(encoding="utf-8")
DISK = (APP / "diskcare.js").read_text(encoding="utf-8")
SETUP = (APP / "setup.js").read_text(encoding="utf-8")


class Layout(unittest.TestCase):
    def test_teacher_sidebar_sits_below_the_measured_header(self):
        self.assertIn("top:calc(var(--hh,49px) + 12px);max-height:calc(100vh - var(--hh,49px) - 24px)", TEACHER)
        self.assertNotIn("top:64px", TEACHER)

    def test_the_header_does_not_wrap_the_free_space(self):
        self.assertIn("header .live{margin-left:auto;font-size:.82rem;color:var(--mute);white-space:nowrap;flex-shrink:0}", UI)
        self.assertIn("#dc{background:none;border:0;color:var(--mute);font:inherit;font-size:.8rem;cursor:pointer;padding:4px 8px;white-space:nowrap}", DISK)
        self.assertIn("header nav{display:flex;gap:4px;flex-wrap:wrap;row-gap:4px;min-width:0;flex:1 0 auto;max-width:100%}", UI)          # tabs wrap to a 2nd row; never a hidden sideways scroll
        self.assertNotIn("header nav{display:flex;gap:4px;flex-wrap:nowrap;overflow-x:auto", UI)

    def test_links_use_the_accent_not_browser_blue(self):
        self.assertIn("\na{color:var(--accent)}\n", UI)

    def test_disk_care_box_fits_the_window_and_keeps_its_button(self):
        self.assertIn("#dcpop{position:fixed;right:12px;top:calc(var(--hh,49px) + 8px)", DISK)
        self.assertIn("max-height:calc(100vh - var(--hh,49px) - 24px);overflow:auto}", DISK)
        self.assertIn("#dcpop .row:has(#dcoldgo){position:sticky;bottom:-12px", DISK)

    def test_setup_cards_stop_above_the_footer(self):
        self.assertIn("padding:4vh 12px;scroll-padding-bottom:84px}", SETUP)

    def test_setup_dialog_has_a_readable_width(self):
        # QA v1.0.3: at 1440 px the dialog ran 1380 px wide with ~170-character lines; it is capped (only the
        # cards of "How you work" and of "What it can do" stay wide) and the heading's programmatic focus shows no gold ring.
        self.assertIn("width:min(calc(1080px * var(--ui-scale, 1)), 96vw, 56rem);", SETUP)
        self.assertIn("#su .su-body p,#su .su-body .sub{max-width:76ch}", SETUP)
        self.assertIn("#su .box:has(.modes),#su .box:has(.can){width:min(calc(1080px * var(--ui-scale, 1)), 96vw)}", SETUP)
        self.assertIn("#su h2:focus{outline:none}", SETUP)

    def test_tools_table_fits_a_phone(self):
        # QA v1.0.3: /#tools at 390 px scrolled the page sideways (table 500 px wide, long paths in the about text)
        self.assertIn('<div class="tblwrap"><table class="cmds">${rows}</table></div>', UI)
        self.assertIn(".tblwrap{max-width:100%;overflow-x:auto}table.cmds td{overflow-wrap:anywhere}", UI)


class Feedback(unittest.TestCase):
    def test_saving_preferences_shows_the_standard_message(self):
        self.assertIn("if (sv) sv.textContent = 'Saved.'; showMsg('Preferences saved.', 'ok');", UI)

    def test_record_is_off_while_the_receiver_is_down(self):
        self.assertIn("""id="probestart"${P.error ? ' disabled title=""", UI)

    def test_theme_choice_is_shared_with_the_studio_page(self):
        self.assertIn("localStorage.getItem('hx.theme')", UI)
        self.assertIn("document.documentElement.dataset.theme = t", UI)
        self.assertIn(":root[data-theme=light]{", UI)
        self.assertIn(":root[data-theme=dark]{", UI)
        self.assertIn('id="pf-theme"', UI)
        self.assertIn("if (t.id === 'pf-theme') { setTheme(t.value); return; }", UI)
        self.assertIn("localStorage.setItem('hx.theme', t)", (APP / "daw" / "js" / "app.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
