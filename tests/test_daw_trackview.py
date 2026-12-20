"""HypnoMix Studio, Arrangement: track heights and zoom in time (hypnomix/app/daw/js/trackview.js, used by arrange.js).

A track header must never hold more than its row: the sums that decide which lines a header shows at a height are
checked here against the CSS they rely on, and the height / zoom / wheel logic is checked by RUNNING trackview.js in
Node.js or macOS's JavaScriptCore against a small stand-in for the page (when neither is here the test skips and says
so). What a real browser draws was looked at in a browser when this was made."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW = ROOT / "hypnomix" / "app" / "daw"
JS = DAW / "js"

STAND_IN = r"""
var print = (typeof print === 'function') ? print : function (s) { console.log(s); };
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var store = {}, subs = {};
var localStorage = { getItem: function (k) { return k in store ? store[k] : null; }, setItem: function (k, v) { store[k] = String(v); } };
function track(id, h) { return { id: id, name: id, height: h == null ? 60 : h }; }
function song(name) { return { name: name, tracks: [track('t1'), track('t2'), track('t3')], returns: [track('r1')], master: track('m') }; }
var HX = window.HX = { S: { session: song('Demo') },
  on: function (ev, f) { (subs[ev] = subs[ev] || []).push(f); }, emit: function (ev) { (subs[ev] || []).forEach(function (f) { f(); }); } };
"""


def run_js(case, body, pre=""):
    cmd = _jscheck.need_runner(case)
    src = STAND_IN + pre + (JS / "trackview.js").read_text(encoding="utf-8") + "\nvar TV = HX.tv, S = HX.S;\n" + body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class Heights(unittest.TestCase):
    def test_limits_tiers_and_clamping(self):
        r = run_js(self, r"""
print(JSON.stringify({ min: TV.MIN, def: TV.DEF, max: TV.MAX, tm: TV.T_M, tl: TV.T_L,
  clamp: [TV.clampH(1), TV.clampH(24), TV.clampH(61.4), TV.clampH(9999), TV.clampH('x'), TV.clampH(-5)],
  tiers: [24, 43, 44, 59, 60, 240].map(TV.tier) }));
""")
        self.assertEqual(r["clamp"], [r["min"], 24, 61, r["max"], r["def"], r["min"]])
        self.assertEqual(r["tiers"], ["s", "s", "m", "m", "l", "l"])
        self.assertLess(r["min"], r["tm"]); self.assertLess(r["tm"], r["tl"])
        self.assertEqual(r["def"], r["tl"], "the default height shows a whole header")
        self.assertGreaterEqual(r["max"], 200)

    def test_one_track_all_tracks_and_the_limits(self):
        r = run_js(self, r"""
var t = S.session.tracks[1], out = {};
out.set = TV.set(t, 93); out.h = t.height; out.same = TV.set(t, 93); out.others = S.session.tracks[0].height;
out.low = (TV.set(t, 3), t.height); out.high = (TV.set(t, 5000), t.height);
TV.set(t, 100); out.up = TV.nudgeAll(1); out.afterUp = TV.tracks().map(function (x) { return x.height; });
TV.setAll(TV.MAX); out.atMax = TV.nudgeAll(1); TV.setAll(TV.MIN); out.atMin = TV.nudgeAll(-1);
out.all = (TV.setAll(48), TV.tracks().map(function (x) { return x.height; }));
out.n = TV.tracks().length; out.reset = (TV.reset(t), t.height);
print(JSON.stringify(out));
""")
        self.assertTrue(r["set"]); self.assertEqual(r["h"], 93); self.assertFalse(r["same"]); self.assertEqual(r["others"], 60)
        self.assertEqual((r["low"], r["high"]), (24, 240))
        self.assertTrue(r["up"]); self.assertEqual(r["afterUp"], [72, 112, 72, 72, 72], "each track keeps its difference; returns and Master move too")
        self.assertFalse(r["atMax"]); self.assertFalse(r["atMin"])
        self.assertEqual(r["all"], [48] * 5); self.assertEqual(r["n"], 5); self.assertEqual(r["reset"], 60)

    def test_resize_handle_keys(self):
        r = run_js(self, r"""
print(JSON.stringify({ down: TV.keyHeight('ArrowDown', 60), up: TV.keyHeight('ArrowUp', 60), fine: TV.keyHeight('ArrowDown', 60, true),
  home: TV.keyHeight('Home', 60), end: TV.keyHeight('End', 60), enter: TV.keyHeight('Enter', 200), floor: TV.keyHeight('ArrowUp', 26),
  other: [TV.keyHeight('a', 60), TV.keyHeight('Tab', 60), TV.keyHeight(' ', 60), TV.keyHeight('ArrowLeft', 60)] }));
""")
        self.assertEqual((r["down"], r["up"], r["fine"]), (72, 48, 62))
        self.assertEqual((r["home"], r["end"], r["enter"], r["floor"]), (24, 240, 60, 24))
        self.assertEqual(r["other"], [None] * 4, "every other key is left to the page")

    def test_remembered_per_session_and_restored_when_a_session_arrives(self):
        r = run_js(self, r"""
var out = {};
TV.set(S.session.tracks[0], 100); TV.set(S.session.master, 30); TV.save();
out.stored = JSON.parse(store['hx.track.heights']);
S.session = song('Other'); HX.emit('session'); out.other = TV.tracks().map(function (x) { return x.height; });
TV.set(S.session.tracks[2], 44); TV.save();
S.session = song('Demo'); S.session.tracks.push(track('new', 52)); HX.emit('session');
out.back = TV.tracks().map(function (x) { return x.id + ':' + x.height; });
TV.setAll(TV.DEF); TV.save(); out.cleared = JSON.parse(store['hx.track.heights']);
print(JSON.stringify(out));
""")
        self.assertEqual(r["stored"], {"Demo": {"t1": 100, "m": 30}}, "only heights that differ from the default are kept")
        self.assertEqual(r["other"], [60] * 5, "another session does not take this one's heights")
        self.assertEqual(r["back"], ["t1:100", "t2:60", "t3:60", "new:60", "r1:60", "m:30"])
        self.assertEqual(r["cleared"], {"Other": {"t3": 44}})

    def test_a_height_of_zero_is_the_minimum_names_like_constructor_work_and_a_snapshot_keeps_heights(self):
        r = run_js(self, r"""
var out = { zero: TV.clampH(0), nul: TV.clampH(null), nan: TV.clampH('x'), str: TV.clampH(''), names: [] };
['constructor', '__proto__', 'toString'].forEach(function (name) {
  S.session = song(name); S.session.tracks[0].height = 100; TV.save();
  S.session = song(name); TV.restore();
  out.names.push(S.session.tracks[0].height);
});
S.session = song('Plain'); TV.restore(); out.plain = S.session.tracks[0].height;
S.session = song('Demo'); S.session.tracks[1].height = 90; TV.save();
S.session.name = 'Snap'; TV.save(); TV.restore(); out.snap = S.session.tracks[1].height;   /* what snapshots.js does around a rename */
out.saved = Object.keys(JSON.parse(store['hx.track.heights'])).sort();
print(JSON.stringify(out));
""")
        self.assertEqual((r["zero"], r["nul"], r["nan"], r["str"]), (24, 60, 60, 60))
        self.assertEqual((r["names"], r["plain"]), ([100, 100, 100], 60))
        self.assertEqual(r["snap"], 90)
        self.assertIn("__proto__", r["saved"])
        snaps = (JS / "snapshots.js").read_text(encoding="utf-8")
        self.assertRegex(snaps, r"HX\.tv\.save\(\);[^\n]*\n\s*S\.session\.name = snap\.name;\n\s*if \(HX\.tv\) HX\.tv\.save\(\);")

    def test_bad_or_blocked_storage_does_not_stop_the_page(self):
        r = run_js(self, r"""
HX.emit('session'); var a = TV.tracks().map(function (x) { return x.height; });
localStorage.setItem = function () { throw new Error('blocked'); };
TV.set(S.session.tracks[0], 80); TV.save();
print(JSON.stringify({ a: a, h: S.session.tracks[0].height }));
""", pre="store['hx.track.heights'] = '{not json';\n")
        self.assertEqual(r["a"], [60] * 5); self.assertEqual(r["h"], 80)
        r = run_js(self, r"""
HX.emit('session'); print(JSON.stringify(TV.tracks().map(function (x) { return x.height; })));
""", pre="store['hx.track.heights'] = JSON.stringify({ Demo: { t1: 5, t2: 99999, t3: 'tall' } });\n")
        self.assertEqual(r, [24, 240, 60, 60, 60], "a stored height outside the limits is brought inside them")


class Zoom(unittest.TestCase):
    def test_zoom_keeps_the_beat_under_the_pointer_and_stays_in_range(self):
        r = run_js(self, r"""
var out = { keep: [] };
[[7, 0, 1.4, 300], [7, 12.5, 1 / 1.4, 0], [2, 40, 3, 811], [0.5, 0, 0.9, 120]].forEach(function (c) {
  var b0 = c[3] / c[0] + c[1], z = TV.zoomAt(c[0], c[1], c[2], c[3]);
  out.keep.push(Math.abs(c[3] / z.zoom + z.scrollX - b0) < 1e-9 && Math.abs(z.zoom - c[0] * c[2]) < 1e-9); });
out.max = TV.zoomAt(90, 0, 4, 100).zoom; out.min = TV.zoomAt(0.3, 0, 0.1, 100).zoom;
out.fit = [TV.fit(808, 400), TV.fit(808, 4), TV.fit(100, 100000), TV.fit(808, 0)];
out.anchor = [TV.anchor(200, 800), TV.anchor(-5, 800), TV.anchor(900, 800)];
out.lim = [TV.ZOOM_MIN, TV.ZOOM_MAX, TV.ZOOM_STEP];
print(JSON.stringify(out));
""")
        self.assertEqual(r["keep"], [True] * 4)
        self.assertEqual((r["min"], r["max"]), (r["lim"][0], r["lim"][1]))
        self.assertEqual(r["fit"], [2, r["lim"][1], r["lim"][0], r["lim"][1]])
        self.assertEqual(r["anchor"], [200, 400, 400], "the playhead when it is in view, else the middle")
        self.assertGreater(r["lim"][2], 1)

    def test_what_a_wheel_turn_means(self):
        r = run_js(self, r"""
function w(o) { return TV.wheel(o); }
print(JSON.stringify({
  pinchIn: w({ deltaY: -10, ctrlKey: true }), pinchOut: w({ deltaY: 10, ctrlKey: true }), cmd: w({ deltaY: -10, metaKey: true }),
  huge: w({ deltaY: -100000, ctrlKey: true }), lines: w({ deltaY: -1, deltaMode: 1, ctrlKey: true }),
  taller: w({ deltaY: -30, altKey: true }), shorter: w({ deltaY: 30, altKey: true }), altSide: w({ deltaX: -30, deltaY: 0, altKey: true }),
  shift: w({ deltaY: 40, shiftKey: true }), side: w({ deltaX: -12, deltaY: 3 }),
  plain: w({ deltaY: 40, deltaX: 0 }), still: w({ deltaY: 0, ctrlKey: true }) }));
""")
        self.assertEqual(r["pinchIn"]["kind"], "zoom"); self.assertGreater(r["pinchIn"]["factor"], 1)
        self.assertLess(r["pinchOut"]["factor"], 1); self.assertEqual(r["cmd"], r["pinchIn"])
        self.assertLess(r["huge"]["factor"], 4, "one turn never jumps the whole range")
        self.assertGreater(r["lines"]["factor"], r["pinchIn"]["factor"], "a wheel that reports lines is scaled to pixels")
        self.assertEqual(r["taller"], {"kind": "height", "dir": 1}); self.assertEqual(r["shorter"], {"kind": "height", "dir": -1})
        self.assertEqual(r["altSide"], {"kind": "height", "dir": 1})
        self.assertEqual(r["shift"], {"kind": "scroll", "dx": 40}); self.assertEqual(r["side"], {"kind": "scroll", "dx": -12})
        self.assertIsNone(r["plain"], "up and down alone scrolls the tracks: left to the page"); self.assertIsNone(r["still"])

    def test_a_pinch_gesture_is_the_change_since_the_last_one(self):
        r = run_js(self, "print(JSON.stringify([TV.pinch(1, 1.5), TV.pinch(1.5, 1.5), TV.pinch(2, 1), TV.pinch(0, 2), TV.pinch(1, 100), TV.pinch(1, undefined)]));")
        self.assertEqual(r, [1.5, 1, 0.5, 1, 2, 1])


class PageWiring(unittest.TestCase):
    """What the logic above relies on in the page: the CSS sums, the load order, the labelled controls and the keys."""

    def setUp(self):
        self.css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        self.arr = (JS / "arrange.js").read_text(encoding="utf-8")
        self.app = (JS / "app.js").read_text(encoding="utf-8")
        self.tv = (JS / "trackview.js").read_text(encoding="utf-8")

    def num(self, name):
        return float(re.search(r"\b" + name + r": ([\d.]+)", self.tv).group(1))

    def px(self, var):
        return float(re.search(r"--" + var + r": ([\d.]+)px", self.css).group(1))

    def test_a_header_fits_its_row_at_every_tier(self):
        css = self.css
        m_name = re.search(r"\.th \.th-name b \{ line-height: ([\d.]+)(px)?", css)
        m_sub = re.search(r"\.th \.th-name small \{ line-height: ([\d.]+)(px)?", css)
        self.assertIsNotNone(m_name); self.assertIsNotNone(m_sub)
        name_lh = float(m_name.group(1)) if m_name.group(2) else round(float(m_name.group(1)) * 12)
        sub_lh = float(m_sub.group(1)) if m_sub.group(2) else round(float(m_sub.group(1)) * 10.5)
        self.assertRegex(css, r"\.th \.th-name \{[^}]*gap: var\(--s1\); padding: var\(--s2\) 0;")
        self.assertRegex(css, r"\.th \.th-ctl2 \{[^}]*padding-bottom: var\(--s2\);")
        m_val = re.search(r"\.val \{\s*font:[^;]*; font-variant-numeric: tabular-nums; (?:height: (\d+)px|height: auto; min-height: clamp\((\d+)px)", css)
        self.assertIsNotNone(m_val)
        val_h = float(m_val.group(1) or m_val.group(2))
        self.assertRegex(css, r"\* \{ box-sizing: border-box; \}")
        border = 1
        name = 2 * self.px("s2") + name_lh
        ctl2 = val_h + self.px("s2")
        small = name + border
        medium = name + ctl2 + border
        large = name + self.px("s1") + sub_lh + ctl2 + border
        self.assertLessEqual(small, self.num("MIN"), "the smallest row holds the name and its buttons")
        self.assertLessEqual(medium, self.num("T_M"), "from T_M the volume / pan row fits too")
        self.assertLessEqual(large, self.num("T_L"), "from T_L the whole header fits")
        self.assertLessEqual(large, self.num("DEF"), "the default row holds the whole header (the 0.4.2 bug: it did not)")
        self.assertIn(".th.th-s .th-name small, .th.th-m .th-name small, .th.th-s .th-ctl2 { display: none; }", css)
        self.assertRegex(css, r"\.th \{[^}]*overflow: hidden;")
        self.assertRegex(css, r"\.th \.meter-v \{[^}]*position: absolute;[^}]*height: calc\(100% - 6px\) !important;",
                         "the meter canvas must never be what makes a short row's content too tall")
        tog = float(re.search(r"\.tog \{\s*width: \d+px; height: (\d+)px", css).group(1))
        self.assertLessEqual(tog + border, self.num("MIN"))

    def test_lane_headers_fit_their_fixed_rows(self):
        two_lines = 2 * self.px("s2") + 14 + self.px("s1") + 12 + 1
        takes = float(re.search(r"const LANE_H = (\d+)", (JS / "takes.js").read_text(encoding="utf-8")).group(1))
        m = re.search(r"const LANE_H = (\d+), TEMPO_H = (\d+)", (JS / "automation.js").read_text(encoding="utf-8"))
        self.assertLessEqual(two_lines, takes); self.assertLessEqual(two_lines, float(m.group(1)))
        self.assertIn(".th.tempo .th-name { padding: var(--s1) 0; gap: 0; }", self.css)
        self.assertLessEqual(2 * self.px("s1") + 14 + 12 + 1, float(m.group(2)), "the tempo header's two lines fit its row")

    def test_new_tracks_start_at_the_default_height(self):
        d = int(self.num("DEF"))
        for f in ("store.js", "mock.js"):
            hs = re.findall(r"\bheight: (\d+)", (JS / f).read_text(encoding="utf-8"))
            self.assertTrue(hs, f); self.assertEqual(set(hs), {str(d)}, f)

    def test_loaded_before_the_arrangement(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('src="js/trackview.js"'), html.index('src="js/arrange.js"'))
        self.assertLess(html.index('src="js/store.js"'), html.index('src="js/trackview.js"'))

    def test_every_tool_is_labelled_and_has_a_tooltip(self):
        arr = self.arr
        self.assertIn("title: info, 'data-info': info", arr, "each tool's words are a tooltip and the status line")
        for bid, label in (("zoomOutBtn", "Zoom out"), ("zoomInBtn", "Zoom in"), ("zoomFitBtn", "Zoom to fit the whole song"),
                           ("tracksShorterBtn", "All tracks shorter"), ("tracksTallerBtn", "All tracks taller")):
            self.assertRegex(arr, r"tool\('[.\w]*#" + bid + r"',[^\n]*'aria-label': '" + label + "'")
        for keep in ("#followBtn", "#tempoBtn", "#importBtn"):
            self.assertRegex(arr, r"tool\('" + keep + "'")
        self.assertIn("h('span.label', { 'aria-hidden': 'true' }, 'Zoom')", arr)
        self.assertIn("h('span.label', { 'aria-hidden': 'true' }, 'Height')", arr)
        self.assertIn("h('button.btn.ghost#groupBtn', { title: ", (JS / "groups.js").read_text(encoding="utf-8"))

    def test_a_resize_drag_listens_on_the_window_so_a_redraw_of_the_headers_does_not_end_it(self):
        arr = self.arr
        self.assertIn("window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);", arr)
        self.assertNotIn("el.addEventListener('pointermove', mv)", arr)
        self.assertIn("window.removeEventListener('pointerup', up)", arr)

    def test_the_resize_handle_is_a_keyboard_separator(self):
        arr = self.arr
        self.assertIn("h('div.th-size', { role: 'separator', 'aria-orientation': 'horizontal', tabindex: '0'", arr)
        for a in ("'aria-valuemin': String(TV.MIN)", "'aria-valuemax': String(TV.MAX)", "'aria-valuenow': String(t.height)", "'aria-label': 'Height of ' + t.name"):
            self.assertIn(a, arr)
        self.assertIn("TV.keyHeight(e.key, t.height, e.shiftKey)", arr)
        self.assertIn("'th-size'", re.search(r"const CTL_KINDS = \[[^\]]*\]", arr).group(0), "the handle keeps the focus when the headers are drawn again")
        self.assertRegex(self.css, r"\.th \.th-size:focus-visible \{[^}]*background: var\(--acc\)")
        self.assertRegex(self.css, r"\.th \.th-size \{[^}]*cursor: ns-resize")

    def test_wheel_and_pinch_reach_the_lanes_the_ruler_and_the_headers(self):
        arr = self.arr
        self.assertIn("bindZoom(lanesWrap);", arr); self.assertIn("bindZoom(topCv); bindZoom(headers, true);", arr)
        for ev in ("'wheel'", "'gesturestart'", "'gesturechange'"):
            self.assertIn("el.addEventListener(" + ev, arr)
        self.assertIn("zoomBy(a.factor, ax(e))", arr, "a wheel zoom is centred on the pointer")

    def test_keys_and_the_help_list(self):
        app = self.app
        self.assertIn("case e.altKey && (e.code === 'Equal' || e.code === 'NumpadAdd'): e.preventDefault(); HX.setView('arrange'); HX.trackHeights(1); break;", app)
        self.assertIn("case e.altKey && (e.code === 'Minus' || e.code === 'NumpadSubtract'): e.preventDefault(); HX.setView('arrange'); HX.trackHeights(-1); break;", app)
        self.assertLess(app.index("case e.altKey && (e.code === 'Equal'"), app.index("case k === '+' || k === '=':"), "⌥+ is the height key before + is the zoom key")
        for old in ("case k === 'z' || k === 'Z': HX.setView('arrange'); HX.zoomFit({ vertical: true }); break;", "case k === '+' || k === '=': HX.zoomBy(", "case k === '-' || k === '_': HX.zoomBy(", "case k === 'f' || k === 'F':"):
            self.assertIn(old, app, "an existing key keeps its meaning")
        keys = (ROOT / "hypnomix" / "app" / "daw" / "js" / "shortcuts.js").read_text(encoding="utf-8")   # the '?' overlay's list lives in shortcuts.js
        for row in ("label: 'Zoom in / out in time', keys: '+ −  (pinch, ⌘-scroll)'", "label: 'Zoom to selection / fit the song', keys: 'Z'", "label: 'All tracks taller / shorter', keys: '⌥+ ⌥−  (⌥-scroll)'", "label: 'One track taller / shorter',"):
            self.assertIn(row, keys)

    def test_the_wiki_and_the_docs_say_it(self):
        wiki = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        for w in ("<b>Zoom and track height.</b>", "<b>Zoom − +</b>", "<b>Height − +</b>", "<code>⌥+</code>", "lower edge of its header", "24 to 240"):
            self.assertIn(w, wiki)
        self.assertIn("**Zoom and track heights** (`daw/js/trackview.js`", (ROOT / "docs" / "APP.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
