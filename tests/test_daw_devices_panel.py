"""HypnoMix Studio's Clip view and device rack (r16 fix-devices-panel): the Clip view follows its clip (waveform after a
split, start, length and fades after an edit, the real source file), a plug-in's own Enable control is not listed beside
the header's Active button, the rack scrolls and keeps names readable, and a plug-in add or remove is one step in the
edit queue so a quick undo waits for it.

The queue and the control list RUN on stand-in pages (test_daw_keys, test_daw_plugins); the drawn parts are held to the
source and the CSS, and were not looked at in a browser."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests.test_daw_keys import TRACKS, run_js
from tests.test_daw_plugins import HARNESS

APP = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw"


def read(rel):
    return (APP / rel).read_text(encoding="utf-8")


class EditQueue(unittest.TestCase):
    def test_an_undo_pressed_during_a_plugin_add_waits_for_the_add(self):
        r = run_js(self, TRACKS + r"""
HX.toast = function () {}; HX.mcp.connected = false;
var order = [], release;
var adding = HX.serial(function () { order.push('add starts'); return new Promise(function (ok) { release = ok; }).then(function () { HX.S.history.push({ label: 'Add', ops: [] }); order.push('add done'); }); });
HX.undo();                                           /* pressed at once: nothing to undo yet unless it waits */
Promise.resolve().then(function () {}).then(function () {}).then(function () { order.push('undo queued'); release(); return adding; }).then(function () { return new Promise(function (ok) { var n = 0; (function w() { if (HX.S.future.length || ++n > 40) ok(); else Promise.resolve().then(w); })(); }); }).then(function () {
  print(JSON.stringify({ order: order, hist: HX.S.history.length, fut: HX.S.future.length })); });
""", ["store.js"])
        self.assertEqual(r["order"], ["add starts", "undo queued", "add done"])
        self.assertEqual((r["hist"], r["fut"]), (0, 1))                      # the undo found the add's entry

    def test_both_plugin_calls_run_inside_it(self):
        live = read("js/live.js")
        self.assertIn("L.addPlugin = (t, p, opts) => (HX.serial ? HX.serial(() => addBody(t, p, opts)) : addBody(t, p, opts));", live)
        self.assertIn("L.removePlugin = (t, d) => (HX.serial ? HX.serial(() => removeBody(t, d)) : removeBody(t, d));", live)
        self.assertIn("HX.serial = serial;", read("js/store.js"))


class OwnEnable(unittest.TestCase):
    def test_a_plugins_own_enable_switch_is_not_listed_but_other_controls_are(self):
        run = _jscheck.need_runner(self)
        src = HARNESS + read("js/devices.js") + r"""
function p(n, min, max) { return { n: n, v: 0, min: min, max: max }; }
var d = { real: true, loaded: true, uid: 'x', params: [p('Enable', 0, 1), p('Enabled', 0, 1), p('Enable Boost', 0, 1), p('Enable', 0, 5), p('Level', 0, 1)] };
print(JSON.stringify(HX.devGroups(d).map(function (g) { return g.items.map(function (x) { return x.p.n + '#' + x.pi; }); })));
"""
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
            f = Path(tmp) / "check.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(run + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), [["Enable Boost#2", "Enable#3", "Level#4"]])   # the index of each stays the engine's

    def test_the_header_says_active_and_bypass_in_its_tooltip(self):
        dev = read("js/devices.js")
        self.assertIn("d.on ? 'Active' : 'Bypassed'", dev)
        self.assertIn("'Active · ' + (d.on ? 'click to bypass '", dev)


class ClipView(unittest.TestCase):
    def test_it_redraws_when_peaks_arrive_and_after_region_edits(self):
        dev = read("js/devices.js")
        self.assertIn("HX.on('peaks', (id) => { if (S.ui.bottom === 'clip' && id === S.ui.clipId) render(); });", dev)
        self.assertIn("HX.on('regions', () => { if (S.ui.bottom === 'clip' && !HX.dragging) render(); });", dev)
        self.assertIn("regionMove|regionTrim|regionFades|regionMute", dev)
        self.assertIn(".test(op.param) && op.key === S.ui.clipId", dev)
        self.assertIn("HX.on('select', render);", dev)                          # a new selection draws the whole body again

    def test_source_is_the_files_name(self):
        dev, rg = read("js/devices.js"), read("js/regions.js")
        self.assertIn("c.source || 'HypnoMix Studio region'", dev)
        self.assertIn("source: baseName(g.sourceName)", rg)
        self.assertIn("info.sourceName", rg)

    def test_the_source_name_drops_its_folder(self):
        run = _jscheck.need_runner(self)
        rg = read("js/regions.js")
        a = rg.index("  const baseName"); b = rg.index("\n", a)
        src = rg[a:b] + "\nconsole.log(JSON.stringify([baseName('/s/audio/Drums_Loop.wav'), baseName('C:\\\\a\\\\Lead.wav'), baseName('Bass.wav'), baseName(undefined)]));"
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
            f = Path(tmp) / "check.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(run + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), ["Drums_Loop.wav", "Lead.wav", "Bass.wav", ""])


class RackLayout(unittest.TestCase):
    def test_the_rack_scrolls_names_wrap_and_the_device_name_stays_in_view(self):
        css = read("css/live.css")
        self.assertIn(".dev-chain { overflow-y: auto; }", css)
        self.assertIn(".dev { min-height: min-content; }", css)
        self.assertIn(".dev-t b { position: static;", css)
        self.assertRegex(read("css/app.css"), r"\.dev-t b \{[^}]*overflow: hidden; text-overflow: ellipsis; flex: 1 1 auto;")
        self.assertIn("-webkit-line-clamp: 2", css)
        self.assertIn("h('span.label', { title: p.n }, name)", read("js/devices.js"))


if __name__ == "__main__":
    unittest.main()
