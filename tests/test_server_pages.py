"""Pages that load fast on a repeat visit and fail visibly: ETag/304 on the page's own scripts and the Studio files, no-store kept
on the pages and /api/, gzip on the HTML shells, the Wiki's small index + search + per-article answers, and the page script's
handling of an error answer, a stopped server and a restarted one (run in Node.js, or JavaScriptCore on a Mac)."""
import gzip
import http.client
import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from hypnomix.app import ui, wiki
from tests import _jscheck

APP = Path(__file__).resolve().parent.parent / "hypnomix" / "app"


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        os.environ["HYPNOMIX_APP_HOME"] = cls.td.name
        from hypnomix.app import server as S
        cls.S = S
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        cls.port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(cls.port)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.td.cleanup()
        os.environ.pop("HYPNOMIX_APP_HOME", None)

    def get(self, path, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        c.request("GET", path, headers=headers or {})
        r = c.getresponse()
        body = r.read()
        h = {k.lower(): v for k, v in r.getheaders()}
        c.close()
        return r.status, h, body

    def test_a_page_script_has_an_etag_and_a_second_ask_gets_304(self):
        for path in ("/review.js", "/wiki.js", "/daw/js/app.js"):
            code, h, body = self.get(path)
            self.assertEqual(code, 200, path)
            self.assertEqual(h["cache-control"], "no-cache", path)
            self.assertRegex(h["etag"], r'^"[0-9a-f]{32}"$')
            code, h2, body2 = self.get(path, {"If-None-Match": h["etag"]})
            self.assertEqual((code, body2), (304, b""), path)
            self.assertEqual((h2["etag"], h2["cache-control"]), (h["etag"], "no-cache"))
            code, _, again = self.get(path, {"If-None-Match": '"something-else"'})
            self.assertEqual((code, again), (200, body), path)               # changed content: the new file at once
            self.assertEqual(self.get(path, {"If-None-Match": 'W/' + h["etag"] + ', "x"'})[0], 304)

    def test_the_etag_follows_the_content_and_the_encoding(self):
        a = self.get("/wiki.js", {"Accept-Encoding": "gzip"})
        b = self.get("/wiki.js")
        self.assertEqual(a[1].get("content-encoding"), "gzip")
        self.assertNotEqual(a[1]["etag"], b[1]["etag"])
        self.assertEqual(self.get("/wiki.js", {"Accept-Encoding": "gzip", "If-None-Match": a[1]["etag"]})[0], 304)
        self.assertNotEqual(self.S.static_etag("/x.js", 200, "text/javascript", b"one", None, False),
                            self.S.static_etag("/x.js", 200, "text/javascript", b"two", None, False))

    def test_pages_and_api_answers_stay_no_store_and_have_no_etag(self):
        for path in ("/", "/daw/", "/api/state", "/api/wiki/index", "/api/wiki/article?id=none"):
            code, h, _ = self.get(path)
            self.assertEqual(h["cache-control"], "no-store", path)
            self.assertNotIn("etag", h, path)
        self.assertIsNone(self.S.static_etag("/api/x.js", 200, "text/javascript", b"x", None, False))
        self.assertIsNone(self.S.static_etag("/", 200, "text/javascript", b"x", None, False))
        self.assertIsNone(self.S.static_etag("/a.js", 200, "text/javascript", b"x", {"Set-Cookie": "a=b"}, False))

    def test_the_html_shells_are_gzipped_for_a_browser_that_takes_it(self):
        for path in ("/", "/daw/"):
            code, h, body = self.get(path, {"Accept-Encoding": "gzip"})
            self.assertEqual((code, h.get("content-encoding")), (200, "gzip"), path)
            self.assertEqual(h["vary"], "Accept-Encoding")
            self.assertIn(b"<!doctype html>", gzip.decompress(body).lower())
            self.assertEqual(h["cache-control"], "no-store")
            plain = self.get(path)
            self.assertNotIn("content-encoding", plain[1])
        self.assertIn(self.S.TOKEN.encode(), gzip.decompress(self.get("/", {"Accept-Encoding": "gzip"})[2]))


class WikiSplit(unittest.TestCase):
    def test_the_index_is_small_and_a_search_finds_text_the_index_does_not_carry(self):
        full = json.loads(wiki.handle_get("/api/wiki", {})[1])
        light = json.loads(wiki.handle_get("/api/wiki/index", {})[1])
        self.assertEqual([a["id"] for a in light["articles"]], [a["id"] for a in full["articles"]])
        self.assertTrue(light["articles"])
        for a in light["articles"]:
            self.assertNotIn("text", a)
            self.assertLessEqual(len(a["summary"]), wiki.SUMMARY_LEN)
        self.assertLess(len(wiki.handle_get("/api/wiki/index", {})[1]), len(wiki.handle_get("/api/wiki", {})[1]) // 4)
        a = next(a for a in full["articles"] if len(a["text"]) > 400)
        word = a["text"].split()[len(a["text"].split()) // 2]
        hits = json.loads(wiki.handle_get("/api/wiki/search", {"q": word})[1])["hits"]
        self.assertIn(a["id"], [h["id"] for h in hits])
        self.assertTrue(all(w in " ".join([x["title"], x["sub"], x["text"]]).lower() for x in full["articles"]
                            if x["id"] in {h["id"] for h in hits} for w in [word.lower()]))
        self.assertEqual(json.loads(wiki.handle_get("/api/wiki/search", {"q": "  "})[1])["hits"], [])
        self.assertEqual(json.loads(wiki.handle_get("/api/wiki/search", {"q": "zzqqxxnothing"})[1])["hits"], [])
        self.assertEqual(json.loads(wiki.handle_get("/api/wiki/article", {"id": a["id"]})[1])["id"], a["id"])


NODE_CASES = r"""
const log = [];
let banner = null;
const document = {body: {appendChild: e => { banner = e; }}, addEventListener() {},
  getElementById: id => id === 'conn' ? banner : null,
  createElement: () => ({id: '', setAttribute() {}, set innerHTML(v) { this.html = v; }, get innerHTML() { return this.html; }, remove() { banner = null; }})};
const esc = s => String(s == null ? '' : s);
const TOKEN = 't';
const location = {reload() { log.push('reload'); }};
let nextFetch;
const fetch = () => nextFetch();
const reply = (status, body) => Promise.resolve({ok: status < 400, status, statusText: 'x', json: () => body === undefined ? Promise.reject(new Error('no json')) : Promise.resolve(body)});
__CONN__
(async () => {
  let r;
  nextFetch = () => reply(200, {a: 1});
  r = await get('/x'); log.push('ok:' + r.a);
  nextFetch = () => reply(500, {error: 'it broke'});
  try { await get('/x'); log.push('no throw'); } catch (e) { log.push('err:' + e.message + ':' + e.status + ':' + e.fromServer); }
  nextFetch = () => reply(404, undefined);
  try { await get('/x'); } catch (e) { log.push('bare:' + e.status); }
  log.push('banner none: ' + (banner === null));
  nextFetch = () => reply(403, {error: "open the app's own page to do this"});
  try { await post('/x', {}); } catch (e) { log.push('403:' + e.status); }
  log.push('stale: ' + (banner && banner.html));
  CONN.stale = false; connBanner();
  nextFetch = () => Promise.reject(new TypeError('Failed to fetch'));
  try { await get('/x'); } catch (e) { log.push('net:' + e.message); }
  log.push('early banner: ' + (banner === null));
  CONN.lostAt = Date.now() - 4000; connBanner();
  log.push('down: ' + (banner && banner.html));
  nextFetch = () => reply(200, {ok: 1});
  await get('/x');
  log.push('cleared: ' + (banner === null));
  print(JSON.stringify(log));
  if (typeof process !== 'undefined') process.exit(0);
})();
"""


class PageScript(unittest.TestCase):
    def test_get_checks_ok_and_the_two_banners(self):
        run = _jscheck.need_runner(self)
        src = ui.PAGE[ui.PAGE.index("// BEGIN conn"):ui.PAGE.index("// END conn")]
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "case.js"
            f.write_text(NODE_CASES.replace("__CONN__", src), encoding="utf-8")
            p = subprocess.run(run + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        log = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual(log[0], "ok:1")
        self.assertEqual(log[1], "err:it broke:500:true")
        self.assertEqual(log[2], "bare:404")
        self.assertTrue(log[3].endswith("true"))
        self.assertIn("HypnoMix was restarted. Reload this page.", log[5])
        self.assertIn("Reload</button>", log[5])
        self.assertEqual(log[6], "net:Failed to fetch")
        self.assertEqual(log[7], "early banner: true")                    # not yet 3 s
        self.assertIn("HypnoMix has stopped. Open the app again, then reload this page.", log[8])
        self.assertEqual(log[9], "cleared: true")

    def test_a_failed_tab_shows_an_error_and_the_wiki_asks_for_what_it_needs(self):
        r = ui.PAGE[ui.PAGE.index("async function render()"):ui.PAGE.index("document.addEventListener('click', async e")]
        self.assertIn("} catch (e) {", r)
        self.assertIn("data-retry", r)
        js = (APP / "wiki.js").read_text(encoding="utf-8")
        self.assertIn("get('/api/wiki/index')", js)
        self.assertIn("get('/api/wiki/search?q='", js)
        self.assertNotIn("get('/api/wiki')", js)


if __name__ == "__main__":
    unittest.main()
