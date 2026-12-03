"""Studio front-end fixes: Tab decision, event-bus isolation, per-call timeouts, poll guard, Mix A/B emit, text prompt."""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"

PRELUDE = r"""
var window = globalThis; window.HX = { S: {} };
var document = { body: { tagName: 'BODY' }, documentElement: { tagName: 'HTML' }, hidden: false, addEventListener: function () {} };
window.document = document;
var location = { protocol: 'http:', port: '1234' }; window.location = location;
window.HX_TOKEN = 'tok'; window.HX_VERSION = '1';
var performance = { now: function () { return 0; } };
var print = function (s) { console.log(s); };
"""


def run(files, body):
    cmd = _jscheck.runner()
    if not cmd:
        raise unittest.SkipTest(_jscheck.NO_RUNNER)
    src = [PRELUDE] + [(JS / f).read_text(encoding="utf-8") for f in files] + [body]
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write("\n;\n".join(src))
        path = Path(f.name)
    try:
        r = subprocess.run([*cmd, str(path)], capture_output=True, text=True, encoding="utf-8", timeout=20)
        if r.returncode != 0:
            raise AssertionError(f"JS failed ({r.returncode}):\n{r.stdout}\n{r.stderr}")
        return r.stdout
    finally:
        path.unlink(missing_ok=True)


class TestTabDecision(unittest.TestCase):
    def test_tab_toggles_only_on_page_or_canvas(self):
        out = run(["util.js"], r"""
var T = HX.tabTogglesView;
print([T(null, false), T(document.body, false), T({ tagName: 'CANVAS' }, false),
       T({ tagName: 'BUTTON' }, false), T({ tagName: 'INPUT' }, false), T({ tagName: 'DIV', dataset: {} }, false),
       T(document.body, true), T({ tagName: 'CANVAS' }, true)].join(','));
""")
        self.assertEqual(out.strip(), "true,true,true,false,false,false,false,false")

    def test_app_uses_the_helper(self):
        src = (JS / "app.js").read_text(encoding="utf-8")
        self.assertRegex(src, r"e\.key === 'Tab' && HX\.tabTogglesView\(document\.activeElement, !!pop\)")


class TestEmitIsolation(unittest.TestCase):
    def test_throwing_handler_does_not_skip_later_ones(self):
        out = run(["util.js"], r"""
var errs = 0; console.error = function () { errs++; };
var hits = [];
HX.on('x', function bad() { throw new Error('boom'); });
HX.on('x', function (d) { hits.push(d); });
HX.on('*', function (ev, d) { hits.push('star:' + ev); });
HX.emit('x', 1); HX.emit('x', 2);
print(hits.join(',') + '|' + errs);
""")
        self.assertEqual(out.strip(), "1,star:x,2,star:x|1")

    def test_unsubscribe_during_emit_does_not_skip(self):
        out = run(["util.js"], r"""
var hits = []; var off;
off = HX.on('y', function () { hits.push('a'); off(); });
HX.on('y', function () { hits.push('b'); });
HX.emit('y'); print(hits.join(','));
""")
        self.assertEqual(out.strip(), "a,b")

    def test_param_emit_without_argument_is_gone(self):
        self.assertNotIn("emit('param')", (JS / "app.js").read_text(encoding="utf-8"))
        self.assertIn("op && op.param === 'color'", (JS / "live.js").read_text(encoding="utf-8"))


class TestTimeouts(unittest.TestCase):
    def test_api_get_times_out_and_post_has_no_default_limit(self):
        out = run(["util.js", "mcp.js"], r"""
var timers = [];
globalThis.setTimeout = function (f, ms) { timers.push(ms); return 1; };
globalThis.clearTimeout = function () {};
var seen = [];
globalThis.fetch = function (u, init) {
  seen.push(init && init.signal ? 'signal' : 'none');
  if (init && init.signal && init.method !== 'POST') return Promise.reject(Object.assign(new Error('x'), { name: 'AbortError' }));
  return Promise.resolve({ ok: true, json: function () { return Promise.resolve({ a: 1 }); } });
};
HX.api.get('/a').then(function () { print('no'); }, function (e) {
  HX.api.post('/b', {}).then(function () {
    return HX.api.post('/c', {}, { timeoutMs: 5000 });
  }).then(function () { print([e.message, timers.join('/'), seen.join('/')].join('|')); });
});
""")
        self.assertEqual(out.strip(), "the HypnoMix app did not answer within 15 s|15000/5000|signal/none/signal")

    def test_mcp_call_timeout_is_per_call(self):
        out = run(["util.js", "mcp.js"], r"""
var timers = [];
globalThis.setTimeout = function (f, ms) { timers.push(ms); return 1; };
globalThis.clearTimeout = function () {};
globalThis.fetch = function () { return Promise.resolve({ status: 200, ok: true, text: function () { return Promise.resolve('{"result":{"structuredContent":{}}}'); } }); };
HX.mcp.call('tracks_list', {}, { timeoutMs: 600000, quiet: true }).then(function () {
  return HX.mcp.call('tracks_list', {}, { quiet: true });
}).then(function () { HX.mcp.timeoutMs = 90000; return HX.mcp.call('tracks_list', {}, { quiet: true }); })
.then(function () { print(timers.join('/')); });
""")
        self.assertEqual(out.strip(), "600000/4000/90000")

    def test_import_passes_its_timeout_instead_of_swapping_the_global(self):
        src = (JS / "regions.js").read_text(encoding="utf-8")
        self.assertIn("{ timeoutMs: 600000 }", src)
        self.assertNotIn("M.timeoutMs = 600000", src)

    def test_save_has_a_timeout(self):
        self.assertIn("HX.api.post('/api/daw/save', {}, { timeoutMs:", (JS / "app.js").read_text(encoding="utf-8"))


class TestWatchEngine(unittest.TestCase):
    def test_poll_has_in_flight_and_hidden_guard(self):
        src = (JS / "app.js").read_text(encoding="utf-8")
        m = re.search(r"async function watchEngine\(\) \{(.*?)\n  \}\n  setInterval\(watchEngine", src, re.S)
        self.assertTrue(m)
        body = m.group(1)
        self.assertIn("if (watchEngine.inflight || document.hidden) return;", body)
        self.assertIn("finally { watchEngine.inflight = false; }", body)


class TestTextPrompt(unittest.TestCase):
    def test_swift_has_text_input_panel(self):
        src = (ROOT / "macapp" / "Hypnomix.swift").read_text(encoding="utf-8")
        self.assertIn("runJavaScriptTextInputPanelWithPrompt", src)
        self.assertIn("NSTextField", src)


if __name__ == "__main__":
    unittest.main()
