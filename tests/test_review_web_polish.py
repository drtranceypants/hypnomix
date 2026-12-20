"""v1.0.3 QA (web Songs / review): the "Choose All" note with an info-only tool, the Amount slider on undecided and
skipped cards, a reload in DAW mode, the hint banner and the bulk-approve plurals."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
REVIEW_JS = (ROOT / "hypnomix" / "app" / "review.js").read_text(encoding="utf-8")


def node(src):
    return subprocess.run(["node", "-e", src], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30), check=True).stdout


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Behaviour(unittest.TestCase):
    def test_bulk_approve_left_out_plurals(self):
        a = REVIEW_JS.index("const LEFT_OUT"); b = REVIEW_JS.index("async function approveAllLow")
        out = json.loads(node(REVIEW_JS[a:b] + "\nconsole.log(JSON.stringify([leftOut('taste', 1), leftOut('tidy', 1), leftOut('tidy', 2), leftOut('name', 1), leftOut('by_hand', 3), leftOut('odd', 2)]));"))
        self.assertTrue(out[0].startswith("1 taste call ("), out[0])
        self.assertTrue(out[1].startswith("1 tidy step ("), out[1])
        self.assertTrue(out[2].startswith("2 tidy steps ("), out[2])
        self.assertEqual(out[3:], ["1 track-name question", "3 by-hand items", "2 odd"])

    def test_amount_slider_on_undecided_and_skipped_cards(self):
        from hypnomix.workflow import review as RV
        esc = "s => String(s).replace(/[&<>\"]/g, c => '&#' + c.charCodeAt(0) + ';')"
        src = RV.OVERSIGHT_JS + f"""
const esc = {esc};
const f = {{id: 'smooth-9', tool: 'smooth', applies: 'auto'}};
const ctx = d => ({{ov: {{extras: {{'smooth-9': {{scalable: true, scale_note: 'x'}}}}}}, dec: d, notes: {{}}, esc, app: true}});
console.log(JSON.stringify([ovItemHTML(f, ctx({{}})), ovItemHTML(f, ctx({{'smooth-9': {{decision: 'skip'}}}})), ovItemHTML(f, ctx({{'smooth-9': {{decision: 'approve', amount: 40}}}}))]));"""
        undecided, skipped, approved = json.loads(node(src))
        self.assertIn("moving it approves this fix", undecided)
        self.assertNotIn(" disabled", undecided)
        self.assertIn(" disabled", skipped)
        self.assertIn("approve it to set an amount", skipped)
        self.assertNotIn("moving it approves", approved)
        self.assertIn('value="40"', approved)
        self.assertIn('class="ov amtnote" role="status" aria-live="polite">Approved at 40%', approved)
        self.assertNotIn("amtnote", undecided)


class Source(unittest.TestCase):
    def test_set_amount_never_records_an_amount_on_a_skipped_card_and_says_an_approve(self):
        body = REVIEW_JS[REVIEW_JS.index("function setAmount"):REVIEW_JS.index("async function addNote")]
        self.assertIn("if (d === 'skip')", body)
        self.assertIn("Approved at ${v}%", body)
        from hypnomix.workflow import review as RV
        self.assertIn("d.decision === 'skip') { render(); return; }", RV.PAGE)      # the offline page too

    def test_the_choose_all_note_counts_the_by_hand_matches(self):
        body = REVIEW_JS[REVIEW_JS.index("function listHTML"):REVIEW_JS.index("function plugrecsHTML")]
        self.assertIn("handShown.length ?", body)
        self.assertIn("F.status === 'all' ?", body)
        self.assertIn("handHTML(handShown, hand.length, F.status !== 'hand' && !shown.length && handShown.length > 0)", body)
        self.assertIn("|| !!onlyHere", REVIEW_JS)

    def test_a_reload_in_daw_mode_keeps_the_page(self):
        from hypnomix.app import ui
        self.assertIn("NAV_TYPE !== 'reload' && NAV_TYPE !== 'back_forward') location.replace('/daw/')", ui.PAGE)

    def test_input_hints_have_no_report_button(self):
        from hypnomix.app import ui
        page = ui.PAGE
        self.assertIn("const err = kind !== 'ok' && kind !== 'hint';", page)
        self.assertIn("showMsg('Choose a song first, or paste the path of one.', 'hint')", page)
        self.assertIn("then apply.', 'hint')", page)
        self.assertIn("showMsg(err.message, errKind(err))", page)
        self.assertIn("err.status >= 400 && err.status < 500 ? 'hint'", page)


if __name__ == "__main__":
    unittest.main()
