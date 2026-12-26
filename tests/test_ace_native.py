"""The native ACE-Step engine's own file (hypnomix/app/ace_native.py): memory tiers, the download, finding and starting the
program. A small web server on this computer stands in for the download site; no model and no program is needed."""
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from hypnomix.app import ace_native as N

ROOT = Path(__file__).resolve().parents[1]


class Site:
    """A download site with byte ranges. `cut` ends an answer after that many bytes, once for each entry."""

    def __init__(self, files):
        self.files, self.asked, self.cut, self.ranges, self.code, self.to = dict(files), [], [], True, None, None
        site = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                name = self.path.rsplit("/", 1)[1]
                rng = self.headers.get("Range")
                site.asked.append((name, rng))
                if site.to:
                    self.send_response(302)
                    self.send_header("Location", site.to)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if site.code:
                    self.send_response(site.code)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                data = site.files[name]
                start = int(rng[6:-1]) if rng and site.ranges else 0
                body = data[start:]
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[:site.cut.pop(0)] if site.cut else body)
                self.close_connection = True

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.url = "http://127.0.0.1:%d/" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def ram(gb):
    return mock.patch.object(N, "total_ram_gb", lambda: float(gb))


class TierTests(unittest.TestCase):
    def test_what_each_memory_size_gets(self):
        t = N.tier(4)
        self.assertFalse(t["ok"])
        self.assertIn("4 GB", t["why"])
        self.assertIn("8 GB", t["why"])
        for gb, files, batch in ((7.8, "small", 1), (8, "small", 1), (15.7, "full", 1), (16, "full", 1), (32, "full", 2), (0, "small", 1)):
            t = N.tier(gb)
            self.assertTrue(t["ok"], gb)
            self.assertEqual((t["set"], t["batch"]), (files, batch), gb)
            self.assertIn("--max-seq", t["flags"])
        self.assertLess(N.tier(8)["max_s"], N.tier(16)["max_s"])

    def test_this_computers_memory_is_known(self):
        self.assertGreater(N.total_ram_gb(), 0.5)

    def test_an_intel_mac_without_avx2_is_told_so(self):
        with mock.patch.object(N, "processor_ok", lambda: False):
            t = N.tier(32)
        self.assertFalse(t["ok"])
        self.assertIn("AVX2", t["why"])
        answer = SimpleNamespace(stdout=b"0\n")
        with mock.patch.object(N, "_AVX2", []), mock.patch.object(N.sys, "platform", "darwin"), \
                mock.patch.object(N.platform, "machine", lambda: "x86_64"), mock.patch.object(N.subprocess, "run", lambda *a, **k: answer):
            self.assertFalse(N.processor_ok())

    def test_the_offer_of_a_computer_that_is_too_small(self):
        with ram(4), tempfile.TemporaryDirectory() as d:
            o = N.offer(d)
        self.assertFalse(o["supported"])
        self.assertEqual(o["sizes"], [])
        self.assertTrue(o["why"])


class FactsTests(unittest.TestCase):
    def test_files_are_pinned_and_complete(self):
        self.assertTrue(N.BASE_URL.startswith("https://huggingface.co/"))
        self.assertIn(N.HF_PIN, N.BASE_URL)
        self.assertRegex(N.HF_PIN, r"^[0-9a-f]{40}$")
        for name, (size, sha) in N.FILES.items():
            self.assertGreater(size, 10 ** 8, name)
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
        used = set(N.files_of("small")) | set(N.files_of("full"))
        self.assertEqual(used, set(N.FILES))
        self.assertFalse(any("-base-" in f for f in used))      # Remix and Redo a section use the fast model only
        self.assertEqual([round(N.bytes_of(s) / 1e9, 1) for s in ("small", "full")], [2.6, 3.7])      # as the wiki says

    def test_the_program_is_built_from_the_same_commit(self):
        src = (ROOT / "packaging" / "acestep" / "fetch_or_build.py").read_text(encoding="utf-8")
        self.assertIn('PIN = "%s"' % N.CPP_PIN, src)
        self.assertTrue((ROOT / N.BUILD_COMMAND.split()[1]).is_file())

    def test_the_licence_texts_ship_and_name_everybody(self):
        t = N.NOTICES.read_text(encoding="utf-8")
        for word in ("ACE-Step", "acestep.cpp", "ggml", "Qwen3", "Apache License", "MIT License"):
            self.assertIn(word, t)
        self.assertEqual({x["licence"] for x in N.LICENCES}, {"MIT", "Apache 2.0"})
        self.assertNotIn("royalty-free music", t.lower())


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "models"
        self.data = {n: hashlib.sha256(n.encode()).digest() * (40000 + 1000 * i) for i, n in enumerate(N.FILES)}
        self.site = Site(self.data)
        self.addCleanup(self.site.close)
        table = {n: (len(d), hashlib.sha256(d).hexdigest()) for n, d in self.data.items()}
        for p in (mock.patch.object(N, "FILES", table), mock.patch.object(N, "BASE_URL", self.site.url), ram(32),
                  mock.patch.object(N.time, "sleep", lambda s: None), mock.patch.object(N, "RETRIES", 3)):
            p.start()
            self.addCleanup(p.stop)
        # a wait between two tries is measured with time.time(): let it pass at once
        clock = iter(range(0, 10 ** 9, 60))
        p = mock.patch.object(N.time, "time", lambda: float(next(clock)))
        p.start()
        self.addCleanup(p.stop)
        self.spec = SimpleNamespace(install_dir=lambda: self.dir)
        self.said, self.marks = [], []

    def get(self, choice="full", cancelled=lambda: False):
        N.download(self.spec, choice, self.said.append, lambda a, b: self.marks.append((a, b)), cancelled)

    def test_every_file_is_fetched_checked_and_written_down(self):
        self.assertIsNone(N.installed_set(self.dir))
        self.get()
        self.assertEqual(N.installed_set(self.dir), "full")
        self.assertEqual(N.bytes_left(self.dir, "full"), 0)
        self.assertEqual([a for a, _ in self.site.asked], N.files_of("full"))
        self.assertEqual(self.marks[-1], (N.bytes_of("full"),) * 2)
        self.assertEqual([m[0] for m in self.marks], sorted(m[0] for m in self.marks))
        self.assertIn("Apache License", (self.dir / "LICENCES.txt").read_text(encoding="utf-8"))
        self.assertEqual(json.loads((self.dir / N.MANIFEST).read_text(encoding="utf-8"))["revision"], N.HF_PIN)
        self.assertFalse(list(self.dir.glob("*.part")))
        n = len(self.site.asked)
        self.get()
        self.assertEqual(len(self.site.asked), n)       # nothing is fetched twice

    def test_a_small_computer_uses_only_the_small_files(self):
        self.get("full")
        with ram(8):
            self.assertIsNone(N.installed_set(self.dir))
            self.get("small")
            self.assertEqual(N.installed_set(self.dir), "small")

    def test_cancel_keeps_the_part_and_the_next_download_continues(self):
        stop = {"n": 0}

        def cancelled():
            stop["n"] += 1
            return stop["n"] > 3                        # after the first block of the first file
        big = self.data[N.files_of("full")[0]] * 3
        name = N.files_of("full")[0]
        self.site.files[name] = big
        N.FILES[name] = (len(big), hashlib.sha256(big).hexdigest())
        with self.assertRaises(N.Cancelled):
            self.get(cancelled=cancelled)
        part = self.dir / (name + ".part")
        have = part.stat().st_size
        self.assertTrue(0 < have < len(big))
        self.assertIsNone(N.installed_set(self.dir))
        self.assertEqual(N.bytes_left(self.dir, "full"), N.bytes_of("full") - have)
        self.site.asked.clear()
        self.get()
        self.assertEqual(self.site.asked[0], (name, "bytes=%d-" % have))
        self.assertEqual((self.dir / name).read_bytes(), big)

    def test_a_lost_connection_is_taken_up_where_it_broke(self):
        self.site.cut = [5000]
        self.get()
        self.assertEqual(self.site.asked[1], (N.files_of("full")[0], "bytes=5000-"))
        self.assertEqual(N.installed_set(self.dir), "full")

    def test_a_server_without_ranges_starts_the_file_again(self):
        self.site.cut, self.site.ranges = [5000], False
        self.get()
        self.assertEqual(N.installed_set(self.dir), "full")

    def test_a_dead_connection_ends_in_plain_words(self):
        self.site.cut = [0] * 99
        with self.assertRaisesRegex(RuntimeError, "continues where it stopped"):
            self.get()

    def test_a_file_with_another_hash_is_never_used(self):
        name = N.files_of("full")[1]
        self.site.files[name] = b"x" * len(self.data[name])
        with self.assertRaisesRegex(RuntimeError, "arrived damaged twice"):
            self.get()
        self.assertFalse((self.dir / name).exists())
        self.assertFalse((self.dir / (name + ".part")).exists())
        self.assertIsNone(N.installed_set(self.dir))

    def test_a_file_that_is_gone_from_the_site(self):
        self.site.code = 404
        with self.assertRaisesRegex(RuntimeError, "does not have"):
            self.get()
        self.assertEqual(len(self.site.asked), 1)

    def test_a_changed_file_counts_as_missing_and_a_good_one_is_not_fetched_again(self):
        self.get()
        name = N.files_of("full")[2]
        os.utime(str(self.dir / name), ns=(1, 1))       # touched: right content, unknown state
        self.assertIsNone(N.installed_set(self.dir))
        self.site.asked.clear()
        self.get()
        self.assertEqual(self.site.asked, [])
        self.assertEqual(N.installed_set(self.dir), "full")
        (self.dir / name).write_bytes(b"y" * len(self.data[name]))
        self.assertIsNone(N.installed_set(self.dir))
        self.get()
        self.assertEqual([a for a, _ in self.site.asked], [name])
        self.assertEqual((self.dir / name).read_bytes(), self.data[name])

    def test_only_https_also_after_a_redirect(self):
        with self.assertRaises(ValueError):
            N._open_url("http://example.invalid/x", 0)
        self.site.to = "http://example.invalid/x"
        with self.assertRaisesRegex(RuntimeError, "not https"):
            self.get()

    def test_room_on_the_disk(self):
        self.assertIsNone(N.check_room(self.dir, "full", 10 ** 12))
        self.assertIn("Not enough free disk space", N.check_room(self.dir, "full", 10 ** 9))
        self.get()
        self.assertIsNone(N.check_room(self.dir, "full", 0))

    def test_remove(self):
        self.get()
        N.remove(self.spec)
        self.assertFalse(self.dir.exists())
        N.remove(self.spec)


class ProgramTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def program(self, *folder):
        p = self.dir.joinpath(*folder) / N._program_name()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"")
        return p

    def test_the_installed_app_and_the_setting(self):
        from hypnomix.core import tools
        inside = self.program("app", "acestep")
        with mock.patch.object(tools, "bundled_bin", lambda: self.dir / "app"), mock.patch.dict(os.environ):
            os.environ.pop(N.BIN_ENV, None)
            self.assertEqual(N.find_program(), str(inside))
            mine = self.program("mine")
            os.environ[N.BIN_ENV] = str(mine)
            self.assertEqual(N.find_program(), str(mine))

    def test_without_the_program_the_words_say_how_to_build_it(self):
        with mock.patch.object(N, "_candidates", lambda: iter(())), tempfile.TemporaryDirectory() as d:
            self.assertIsNone(N.find_program())
            o = N.offer(d)
            self.assertFalse(o["program"])
            self.assertIn(N.BUILD_COMMAND, o["program_help"])
            with self.assertRaisesRegex(RuntimeError, "fetch_or_build"):
                N.launch(SimpleNamespace(install_dir=lambda: d), 1234, None)

    def test_start_is_local_and_takes_no_proxy_or_key_along(self):
        env = {"HTTPS_PROXY": "http://p", "http_proxy": "http://p", "HF_TOKEN": "x", "HUGGING_FACE_HUB_TOKEN": "x"}
        with mock.patch.object(N, "find_program", lambda: "/x/ace-server"), ram(16), mock.patch.dict(os.environ, env):
            argv, cwd, got = N.launch(SimpleNamespace(install_dir=lambda: self.dir), 4321, None)
        self.assertEqual(argv[:7], ["/x/ace-server", "--models", ".", "--host", "127.0.0.1", "--port", "4321"])
        self.assertEqual(argv[7:], N.tier(16)["flags"])
        self.assertEqual(cwd, str(self.dir))
        self.assertFalse([k for k in got if re.search("proxy|^HF_|^HUGGING", k, re.I)])


class ProtocolTests(unittest.TestCase):
    def test_only_the_audio_parts_come_back(self):
        w1, w2 = b"RIFF1\r\n\r\n--ace-batch\r\n1", b"RIFF2"
        body = (b"--b1\r\nContent-Type: audio/wav\r\n\r\n" + w1 + b"\r\n--b1\r\nContent-Type: application/octet-stream\r\n\r\nRIFF"
                b"\r\n--b1\r\nContent-Type: audio/wav\r\n\r\n" + w2 + b"\r\n--b1--\r\n")
        self.assertEqual(N.split_mixed(body, "multipart/mixed; boundary=b1"), [w1, w2])
        self.assertEqual(N.split_mixed(b"RIFFx", "audio/wav"), [b"RIFFx"])
        self.assertEqual(N.split_mixed(b"{}", "application/json"), [])

    def test_progress_and_errors_from_the_log(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "log"
            p.write_text("[DiT] Step 8/8\n", encoding="utf-8")      # an earlier job
            t = N.LogTail(p)
            self.assertEqual(t.read(), 0.0)
            with open(p, "a", encoding="utf-8") as f:
                f.write("[DiT] Step 4/8 t=0.5\n[DiT] Step 5")
            self.assertAlmostEqual(t.read(), 0.05 + 0.85 / 2)
            with open(p, "a", encoding="utf-8") as f:
                f.write("/8\n[Load] ERROR: no room\n")
            self.assertAlmostEqual(t.read(), 0.05 + 0.85 * 5 / 8)
            self.assertIn("no room", t.last_error)


if __name__ == "__main__":
    unittest.main()
