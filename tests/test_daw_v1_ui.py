"""v1.0.0 Studio UI pass (owner feedback 2026-11-30): pins the fixes so they do not drift back.

- the loop brace is not held inside the song (it stopped near bar 21 on a song whose last clip ended near bar 17)
- the ruler's bar numbers thin out when bars are narrow (they were all drawn, on top of each other)
- lit toggles are the v0.4.5 look again: accent text on a quiet fill, never a solid accent fill
- the left column: Library folders on top, AI Chat below; a folder's items open only in the pop-out (sorted by type,
  resizable); no Files / Plugins / Controls buttons above it; Controls is a popup from the bottom bar
- every movable edge has limits (column width, Library/AI split, Devices height, pop-out width)
"""
import re
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw"


def read(rel):
    return (DAW / rel).read_text(encoding="utf-8")


class LoopBrace(unittest.TestCase):
    def test_the_brace_end_and_body_are_not_clamped_to_the_song_length(self):
        js = read("js/arrange.js")
        drag = js[js.index("const lh = loopHit(x, y);\n      if (lh) {"):js.index("if (y < TOP_OVW + TOP_SEC) {\n        const loc")]
        self.assertNotIn("S.session.lengthBeats);", drag.split("const grow")[1].split("const edgeStep")[0])
        self.assertIn("grow(Lp.end)", drag)                       # the timeline grows with the brace
        self.assertIn("edgeStep", drag)                           # held at an edge, the view scrolls
        self.assertIn("clearTimeout(edgeTimer)", drag)            # and stops on release

    def test_ruler_numbers_thin_out_using_the_unfiltered_bar_width(self):
        js = read("js/arrange.js")
        self.assertIn("GL.barPx", js)
        self.assertNotIn("every * RL.barPx", js)


class CalmToggles(unittest.TestCase):
    def test_lit_toggles_are_accent_text_not_a_solid_fill(self):
        for f in ("css/app.css", "css/live.css"):
            css = read(f)
            for m in re.finditer(r"\.ptog\.on \{([^}]*)\}", css):
                self.assertNotRegex(m.group(1), r"background: var\(--acc\);", f)
                self.assertIn("color: var(--acc)", m.group(1), f)
        app = read("css/app.css")
        self.assertNotIn(".br-mode-bar button.on", app)


class LeftColumn(unittest.TestCase):
    def test_library_and_ai_chat_share_one_column(self):
        html = read("index.html")
        i, j, k = html.index('id="sidecol"'), html.index('id="browser"'), html.index('id="assistant"')
        self.assertTrue(i < j < k < html.index('id="main"'))
        css = read("css/app.css")
        self.assertIn('"side main"', css)
        self.assertNotRegex(css, r'"browser main"|"dock main"|"dock dev"')

    def test_no_mode_buttons_above_the_browser_and_items_only_in_the_popout(self):
        js = read("js/browser.js")
        self.assertNotIn("br-mode-bar", js)
        self.assertNotIn("'Files')", js)
        mount = js[js.index("HX.mountBrowser = function"):js.index("function pick(id, anchorEl)")]
        self.assertIn("pop = h('div.br-popout'", mount)
        self.assertIn("list, prevWrap, popResize", mount)         # the items and the preview live in the pop-out
        self.assertRegex(mount, r"root\.append\(h\('div\.br-search', null, [^)]*\bsearch\b[^)]*\), cats, (?:scanFooter, )?pop\)")

    def test_popout_sorts_by_type_and_resizes_within_limits(self):
        js = read("js/browser.js")
        self.assertIn("function sortRows(", js)
        self.assertIn("'Dynamics'", js)
        self.assertIn("function popBounds()", js)
        self.assertIn("Math.round(HX.clamp(w0 + ev.clientX - x0, popMin, Math.max(popMin, maxAllowed)))", js)

    def test_controls_is_a_popup_from_the_bottom_bar(self):
        self.assertIn('id="togControls"', read("index.html"))
        js = read("js/browser.js")
        self.assertIn("HX.toggleControls = function", js)
        self.assertIn("set('togControls'", read("js/app.js"))

    def test_resize_edges_have_limits(self):
        js = read("js/browser.js")
        self.assertIn("function sidebarBounds()", js)          # column width
        self.assertIn("Math.round(HX.clamp(startW + (ev.clientX - startX), minW, maxW))", js)
        sync_blk = js[js.index("function syncSidebarWidth()"):js.index("function popBounds()")]
        self.assertIn(": minW;", sync_blk)                     # sidebar width defaults to minW
        pop_blk = js[js.index("function popWidth()"):js.index("function placePopout()")]
        self.assertIn(": popMin)", pop_blk)                    # popout width defaults to popMin
        a = read("js/assistant.js")
        self.assertIn("const clampAs = (v) =>", a)             # Library / AI Chat split
        self.assertIn("return Math.round(Math.max(minH, Math.min(maxH, v)));", a)
        ro_blk = a[a.index("const fitDefaultHeight"):a.index("const vResizer =")]
        self.assertIn("isResizingAs", ro_blk)                  # ResizeObserver / reclampDocked guarded during drag
        drag_blk = a[a.index("vResizer.onpointerdown"):a.index("root.append(vResizer)")]
        self.assertIn("isResizingAs", drag_blk)
        app = read("js/app.js")
        self.assertIn("const minH = Math.round(220 *", app)    # Devices height floor
        self.assertIn("const maxH = Math.max(minH, Math.floor(vh - appH - topH - stH -", app)  # Devices height ceiling
        self.assertIn("return Math.round(Math.max(minH, Math.min(maxH, Number(v))));", app)    # Devices height clamp
        self.assertIn("dev-resize", read("css/app.css"))


class HeadersMatchLanes(unittest.TestCase):
    def test_returns_and_master_headers_are_not_pinned_apart_from_their_lanes(self):
        css = read("css/app.css")
        self.assertNotRegex(css, r"\.th\.return, \.th\.master \{[^}]*position: sticky")


class GuiAuditPolish(unittest.TestCase):
    def test_history_and_log_live_in_assistant_menu_not_chat_header_tabs(self):
        html = read("index.html")
        toggles = html[html.index('id="panelToggles"'):html.index('</div>', html.index('id="panelToggles"'))]
        self.assertIn('id="togAssistant"', toggles)
        self.assertNotIn('id="togHistory"', toggles)
        self.assertNotIn('id="togLog"', toggles)
        as_js = read("js/assistant.js")
        mount = as_js[as_js.index("HX.mountAssistant = function"):as_js.index("function svg(")]
        self.assertNotIn("h('div.seg'", mount)
        self.assertIn("asMenuBtn", mount)
        self.assertIn("Undo History", mount)
        self.assertIn("Engine Log", mount)

    def test_live_css_ptog_is_scoped_to_device_params_and_status_bar_has_min_height(self):
        live = read("css/live.css")
        self.assertNotRegex(live, r"(?m)^\.ptog\s*\{")
        self.assertIn(".param .ptog {", live)
        app = read("css/app.css")
        self.assertIn("max(30px, var(--status-h))", app)
        self.assertIn("#panelToggles .ptog {", app)

    def test_topbar_centers_view_tabs_without_cramping_song_title(self):
        app = read("css/app.css")
        self.assertIn(".topbar-row1", app)
        self.assertRegex(app, r"\.topbar-row1 \{[^}]*display:\s*grid;[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s+auto\s+minmax\(0,\s*1fr\);")
        self.assertRegex(app, r"\.transport \{[^}]*justify-content: space-between;")

    def test_v1_polish_additions_exist_and_are_wired(self):
        html = read("index.html")
        for el_id in ("btnUndo", "btnRedo", "btnQuickSave", "btnEmulatorMenu", "emulatorPop", "btnMonMono", "btnMonDim"):
            self.assertIn(f'id="{el_id}"', html)
        self.assertNotIn('id="btnLayoutMenu"', html)
        self.assertIn('data-layout-preset="reset"', html)
        self.assertIn('class="field pos pos-bbt"', html)
        app_js = read("js/app.js")
        for sym in ("syncUndoRedo", "applyLayoutPreset", "resetPeaks", "toggleMonitorDim", "toggleMonitorMono", "setTrackFilter"):
            self.assertIn(sym, app_js)
        arr_js = read("js/arrange.js")
        self.assertIn("tracksFoldBtn", arr_js)
        self.assertIn("trackFilter", arr_js)
        mix_js = read("js/mixer.js")
        self.assertIn("mixTrackFilter", mix_js)
        css = read("css/app.css")
        self.assertIn(".br-resize::after", css)
        self.assertIn(".as-resize::after", css)


class CreativeModesRatchet(unittest.TestCase):
    """Midnight ratchet wave 1 (lane 6): Chord Track, the Library's sound preview and the Looper's audio."""

    def _node(self, script):
        import json
        import shutil
        import subprocess
        import tempfile
        node = shutil.which("node")
        if not node:
            self.skipTest("node required")
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(script, encoding="utf-8")
            r = subprocess.run([node, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_chord_track_dialogs_are_modal_to_the_keyboard(self):
        js = read("js/chord_track.js")
        show = js[js.index("function showDlg(el, first) {"):js.index("let genreOpening")]
        self.assertIn("ev.key === 'Escape'", show)
        self.assertIn("ev.key === 'Tab'", show)                    # Tab stays inside the dialog
        self.assertRegex(show, r"ev\.preventDefault\(\);\s*ev\.stopPropagation\(\);\s*\};")   # no key reaches the page's shortcuts behind it
        self.assertEqual(js.count("    showDlg(el, "), 3)         # Send to MIDI, Start from a genre, Transpose
        self.assertEqual(js.count("document.addEventListener('keydown', el._key, true);"), 2)   # showDlg + the chord picker
        self.assertIn("if (pop || dlg) return;", js)              # Delete / ⌘D do not act on the lane under a dialog
        self.assertIn("if (genreOpening) return;", js)            # two quick opens cannot leave a second backdrop behind

    def test_chord_track_dialog_key_handler_traps_tab_and_stops_every_key(self):
        js = read("js/chord_track.js")
        start = js.index("  const typesText = (n) =>")
        end = js.index("  let genreOpening")
        self.assertLess(start, js.index("  function showDlg(el, first) {"))
        out = self._node(r"""
var closed = 0, dlg = null, docKey = null, active = null;
var closeDlg = function () { if (!dlg) return; closed++; dlg = null; };
function Stop(name) { this.name = name; this.tabIndex = 0; }
Stop.prototype.getClientRects = function () { return [1]; };
Stop.prototype.focus = function () { active = this; };
var a = new Stop('a'), b = new Stop('b'), c = new Stop('c'), hiddenRow = new Stop('h');
hiddenRow.getClientRects = function () { return []; };
var el = {
  addEventListener: function () {},
  querySelectorAll: function () { return [a, hiddenRow, b, c]; },
  contains: function (n) { return n === a || n === b || n === c; },
};
var document = { get activeElement() { return active; }, body: { append: function () {} },
  addEventListener: function (ev, fn) { docKey = fn; }, removeEventListener: function () {} };
""" + js[start:end] + r"""
showDlg(el, a);
var key = function (k, shift, target) { var e = { key: k, shiftKey: !!shift, target: target, stopped: false, prevented: false,
  stopPropagation: function () { e.stopped = true; }, preventDefault: function () { e.prevented = true; } }; docKey(e); return e; };
var del = key('Delete');
active = c; var wrap = key('Tab'); var afterWrap = active.name;
active = a; var back = key('Tab', true); var afterBack = active.name;
active = b; var mid = key('Tab'); var afterMid = active.name;
active = b; var midBack = key('Tab', true); var afterMidBack = active.name;
active = { name: 'page' }; var stray = key('Tab'); var afterStray = active.name;
var bsButton = key('Backspace', false, { tagName: 'BUTTON' });
var bsCheck = key('Backspace', false, { tagName: 'INPUT', type: 'checkbox' });
var bsText = key('Backspace', false, { tagName: 'INPUT', type: 'text' });
var bsNumber = key('Backspace', false, { tagName: 'INPUT', type: 'number' });
var esc = key('Escape');
console.log(JSON.stringify({ first: 'a', delStopped: del.stopped, delPrevented: del.prevented,
  afterWrap: afterWrap, wrapPrevented: wrap.prevented, afterBack: afterBack, afterMid: afterMid, midPrevented: mid.prevented,
  afterMidBack: afterMidBack, afterStray: afterStray, escClosed: closed, escStopped: esc.stopped,
  bsButton: bsButton.prevented, bsCheck: bsCheck.prevented, bsText: bsText.prevented, bsNumber: bsNumber.prevented, bsStopped: bsText.stopped }));
""")
        self.assertTrue(out["delStopped"])                 # Delete never reaches the Arrangement's shortcut
        self.assertFalse(out["delPrevented"])              # the dialog's own controls still get the key
        self.assertEqual(out["afterWrap"], "a")            # Tab on the last control wraps to the first
        self.assertTrue(out["wrapPrevented"])
        self.assertEqual(out["afterBack"], "c")            # Shift+Tab on the first wraps to the last (the hidden row is skipped)
        self.assertEqual(out["afterMid"], "c")             # the dialog moves focus itself: Safari's engine skips buttons on Tab
        self.assertTrue(out["midPrevented"])
        self.assertEqual(out["afterMidBack"], "a")
        self.assertEqual(out["afterStray"], "a")           # focus that escaped is pulled back in
        self.assertTrue(out["bsButton"])                   # Backspace on a button would go back a page in Safari's engine
        self.assertTrue(out["bsCheck"])
        self.assertFalse(out["bsText"])                    # typing in a field still deletes a character
        self.assertFalse(out["bsNumber"])
        self.assertTrue(out["bsStopped"])
        self.assertEqual(out["escClosed"], 1)
        self.assertTrue(out["escStopped"])

    def test_chord_track_load_ignores_a_late_answer_and_can_retry(self):
        js = read("js/chord_track.js")
        load = js[js.index("async function load() {"):js.index("/* ── geometry ── */")]
        self.assertIn("if (CT.lastLoaded !== dir", load)
        self.assertLess(load.index("if (CT.lastLoaded !== dir"), load.index("CT.chords = sorted("))
        self.assertIn("if (CT.lastLoaded === dir) CT.lastLoaded = '';", load)
        self.assertIn("ev.type === 'pointercancel'", js)          # a cancelled drag is dropped, not committed

    def test_preview_audio_is_woken_in_the_click_and_rested_when_idle(self):
        br = read("js/browser.js")
        play = br[br.index("async function playPreview(it) {"):br.index("function updatePreviewUI() {")]
        self.assertLess(play.index("wakePreviewContext();"), play.index("await fetch("))     # inside the user gesture
        self.assertNotIn("await actx.resume()", br)               # never wait on a resume that may not settle
        wake = br[br.index("function wakePreviewContext() {"):br.index("function stopPreview() {")]
        self.assertIn("actx.state !== 'running'", wake)           # Safari's "interrupted" is woken too
        self.assertIn("actx.suspend()", wake)
        self.assertIn("if (playingSrc || previewing ||", wake)    # never put to sleep under a playing sound
        ct = read("js/chord_track.js")
        self.assertIn("audCtx.suspend()", ct)
        self.assertNotIn("audCtx.state === 'suspended'", ct)

    def test_row_play_button_plays_with_auto_preview_on(self):
        """playPreview() toggles. With Auto-Preview on (the default) select() already started the sound, so the row's
        play button stopped it again in the same click, and the stop button restarted it. Runs the real select()."""
        br = read("js/browser.js")
        self.assertIn("select(row, key, true); playPreview(it); },", br)             # the row's play button
        self.assertRegex(br, r"select\(row, key, true\);\s*playPreview\(it\);\s*\}\s*\} : undefined,")   # Space on a row
        self.assertRegex(br, r"select\(row, key, true\);[^\n]*\n\s*openItemTagMenu\(")   # a right-click starts no sound
        sel = br[br.index("  function select(row, key, quiet) {"):br.index("  /* what an empty list says: where its sounds come from */")]
        out = self._node("""
var log = [], previewing = null, auto = true, selItem = null, list = {};
var items = { a: { id: 'a' }, b: { id: 'b' } };
var selected = function () { return items[selItem] || null; };
var updatePreviewUI = function () {};
var HX = { $$: function () { return []; }, isBrowserAutoPreview: function () { return auto; } };
var playPreview = function (it) {                 // the same toggle the app has
  if (previewing && previewing.id === it.id) { previewing = null; log.push('stop ' + it.id); return; }
  previewing = it; log.push('play ' + it.id);
};
var row = { classList: { add: function () {} } };
""" + sel + """
var playButton = function (id) { select(row, id, true); playPreview(items[id]); };
playButton('a'); var afterPlay = previewing && previewing.id;          // play on a row: it plays
playButton('a'); var afterStop = previewing;                           // stop on the same row: it stops
select(row, 'b'); var autoStarts = previewing && previewing.id;        // a plain click auto-previews
select(row, 'b'); var clickAgainKeeps = previewing && previewing.id;   // clicking the playing row does not cut it off
select(row, 'a', true); var quietKeeps = previewing && previewing.id;  // the right-click menu starts nothing
auto = false; previewing = null; select(row, 'a'); var offSilent = previewing;
console.log(JSON.stringify({ afterPlay: afterPlay, afterStop: afterStop, autoStarts: autoStarts, clickAgainKeeps: clickAgainKeeps,
  quietKeeps: quietKeeps, offSilent: offSilent, log: log }));
""")
        self.assertEqual(out["afterPlay"], "a")
        self.assertIsNone(out["afterStop"])
        self.assertEqual(out["autoStarts"], "b")
        self.assertEqual(out["clickAgainKeeps"], "b")
        self.assertEqual(out["quietKeeps"], "b")
        self.assertIsNone(out["offSilent"])
        self.assertEqual(out["log"], ["play a", "stop a", "play b"])

    def test_looper_wakes_an_interrupted_context_without_unhandled_rejections(self):
        js = read("js/looper_audio.js")
        self.assertNotIn("ctx.state === 'suspended'", js)
        self.assertGreaterEqual(js.count("wakeContext()"), 4)
        start = js.index("    function wakeContext() {")
        end = js.index("    function ensureContext() {")
        out = self._node(r"""
var calls = 0, rejected = 0;
process.on('unhandledRejection', function () { rejected++; });
var ctx = null;
""" + js[start:end] + r"""
var states = ['interrupted', 'suspended', 'running', 'closed'], seen = {};
states.forEach(function (st) {
  calls = 0;
  ctx = { state: st, resume: function () { calls++; return Promise.reject(new Error('no user gesture')); } };
  wakeContext();
  seen[st] = calls;
});
ctx = { state: 'suspended', resume: function () { throw new Error('gone'); } }; wakeContext();   // a throw is swallowed
ctx = { resume: function () { calls = 99; } }; calls = 0; wakeContext(); seen.noState = calls;  // a stand-in without a state is left alone
ctx = null; wakeContext();
setTimeout(function () { console.log(JSON.stringify({ seen: seen, rejected: rejected })); }, 20);
""")
        self.assertEqual(out["seen"], {"interrupted": 1, "suspended": 1, "running": 0, "closed": 0, "noState": 0})
        self.assertEqual(out["rejected"], 0)


if __name__ == "__main__":
    unittest.main()
