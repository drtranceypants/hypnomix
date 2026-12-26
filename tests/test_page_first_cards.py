"""The Welcome card and the tour offer never lie over the Gen AI panel (they did at 1440 x 813, over its buttons), and the
offer waits while Compose or Remix fills the page. The real placing functions, with rectangles instead of a browser."""
import unittest

from tests import _pagejs

APP = _pagejs.REPO / "hypnomix" / "app"

DOM = r"""
const rects = {};      // selector -> [left, top, right, bottom]
const vw = 1440, vh = 813;
const node = (sel, w, h) => ({ id: sel.slice(1), hidden: false, style: {}, getBoundingClientRect() {
  let r = rects[sel];
  if (!r && w) {       // a fixed card: placed by its own right, left and bottom
    const s = this.style, px = (v, d) => (v && v !== 'auto' ? parseFloat(v) : d);
    const width = px(s.width, w), left = px(s.left, null), right = left != null ? left + width : win.innerWidth - px(s.right, 16);
    const bottom = win.innerHeight - px(s.bottom, 42);
    r = [right - width, bottom - h, right, bottom];
  }
  r = r || [0, 0, 0, 0];
  return { left: r[0], top: r[1], right: r[2], bottom: r[3], width: r[2] - r[0], height: r[3] - r[1] };
} });
const nodes = {};
const win = { innerWidth: vw, innerHeight: vh };
const doc = { documentElement: {}, querySelector: (s) => (rects[s] ? (nodes[s] = nodes[s] || node(s)) : null),
  getElementById: (id) => nodes['#' + id] || (rects['#' + id] ? (nodes['#' + id] = node('#' + id)) : null) };
const css = () => ({ display: 'block', visibility: 'visible' });
const clear = () => { for (const k of Object.keys(rects)) delete rects[k]; };
const box = (el) => { const r = el.getBoundingClientRect(); return el.style.visibility === 'hidden' ? 'waits' : [r.left, r.right, r.bottom].map(Math.round); };
"""


def cut(path, start, end):
    js = path.read_text(encoding="utf-8")
    a = js.index(start)
    return js[a:js.index(end, a) + len(end)]


class FirstCards(unittest.TestCase):
    def test_the_welcome_card_goes_beside_the_gen_ai_panel(self):
        place = "".join(cut(APP / "setup.js", f"function {f}() {{", "\n}\n") for f in ("placeByAssistant", "placeDawBanner")) + "return placeDawBanner;"
        r = _pagejs.run(self, DOM + "const placeDawBanner = new Function('window', 'document', 'getComputedStyle', "
                        + _pagejs.json.dumps(place) + ")(win, doc, css);\n" + r"""
run(async () => {
  const b = nodes['#su-banner'] = node('#su-banner', 340, 152);
  const at = (more) => { clear(); Object.assign(rects, more); placeDawBanner(); return box(b); };
  out({ alone: at({}), open: at({ '#assistant': [0, 595, 1119, 775], '#genSidebar': [1120, 84, 1440, 775] }),
        closed: at({ '#assistant': [0, 595, 1440, 775] }), sheet: at({ '#genSidebar': [0, 84, 1440, 775] }), after: at({}) });
});
""")
        self.assertEqual(r["alone"], [1084, 1424, 771])
        self.assertEqual(r["open"], [772, 1112, 587])             # left of the panel, above the Assistant
        self.assertEqual(r["closed"], [1084, 1424, 587])
        self.assertEqual(r["sheet"], "waits")
        self.assertEqual(r["after"], [1084, 1424, 771])
        self.assertIn("mo.observe(app, { attributes: true, attributeFilter: ['class'] })",
                      (APP / "setup.js").read_text(encoding="utf-8"))               # opening the panel moves it at once

    def test_the_tour_offer_goes_beside_the_panel_and_waits_in_compose(self):
        tours = APP / "daw" / "js" / "tours.js"
        src = "".join(cut(tours, f"    const {f} => {{", "\n    };\n") for f in ("visRect = (sel)", "placeOffer = (el)", "clearOfHeaders = (el)", "placeInCorner = (el)"))
        r = _pagejs.run(self, DOM + "win.getComputedStyle = css;\nconst placeOffer = new Function('window', 'document', "
                        + _pagejs.json.dumps(src + "return placeOffer;") + ")(win, doc);\n" + r"""
run(async () => {
  const el = node('#offer', 312, 176);
  const at = (more) => { clear(); Object.assign(rects, { '.status': [0, 775, 1440, 813], '.topbar': [0, 0, 1440, 84] }, more); placeOffer(el); return box(el); };
  const as = [0, 595, 1119, 775], gen = [1120, 84, 1440, 775];
  out({ alone: at({}), open: at({ '#assistant': as, '#genSidebar': gen }), library: at({ '#browser': [0, 84, 260, 775], '#genSidebar': gen }),
        compose: at({ '#viewCreate': [0, 84, 1440, 595] }), remix: at({ '#viewRemix': [0, 84, 1440, 681] }), full: at({ '#genSidebar': [0, 84, 1440, 775] }), after: at({}) });
});
""")
        self.assertEqual(r["alone"], [1112, 1424, 765])
        self.assertEqual(r["open"], [796, 1108, 583])
        self.assertEqual(r["library"][1], 1108)
        self.assertGreater(r["library"][0], 260)
        self.assertEqual((r["compose"], r["remix"], r["full"]), ("waits", "waits", "waits"))
        self.assertEqual(r["after"], [1112, 1424, 765])


class SetupSaysWhereTheEngineIs(unittest.TestCase):
    """Setup called a built-in HypnoDAW "its own download", and showed "Ready" on an engine that is not added."""

    def test_a_built_in_engine_is_not_called_a_download(self):
        page = cut(APP / "setup.js", "function extras() {", "\n}\n") + "return extras;"
        r = _pagejs.run(self, "const page = " + _pagejs.json.dumps(page) + r""";
const html = (bundled) => new Function('U', 'tidyExtras', 'engineMinOs', 'pluginsPanel', '_esc', 'engineAct', 'engineWhat', 'msgHtml', page)(
  { engine: { bundled, size_text: '48 MB', licence: 'L' }, extras: { bundled: true, pip: true, where: '/x', extras: [] } },
  (x) => x, () => '', () => '', String, () => '', () => 'It is fetched once.', () => '')();
run(async () => { out({ built_in: html(true), own: html(false) }); });
""")
        self.assertIn("HypnoDAW is built into this app.", r["built_in"])
        for words in ("its own download", "fetched once", "48 MB"):
            self.assertNotIn(words, r["built_in"])
            self.assertIn(words, r["own"])
        self.assertIn("some from their author's own page", r["own"])         # not every extra comes from PyPI

    def test_the_badge_of_the_engine(self):
        js = (APP / "daw" / "js" / "app.js").read_text(encoding="utf-8")
        a = js.index("HX.h('span.hx-ov-badge', null, eng.installed") + len("HX.h('span.hx-ov-badge', null, ")
        r = _pagejs.run(self, "const badge = new Function('eng', 'HX', " + _pagejs.json.dumps("return " + js[a:js.index(")),\n", a)] + ";") + r""");
const off = { mcp: { connected: false } }, on = { mcp: { connected: true } };
run(async () => { out([badge({ installed: '1.2' }, off), badge({ bundled: true }, off), badge({}, on), badge({}, off), badge({}, {})]); });
""")
        self.assertEqual(r, ["v1.2", "Ready", "Running", "Not added", "Not added"])


if __name__ == "__main__":
    unittest.main()
