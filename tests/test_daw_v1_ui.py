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


if __name__ == "__main__":
    unittest.main()
