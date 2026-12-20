"""Every test that drives a real browser must run in the `ui-browser-geometry` CI job.

The regular unittest jobs have no Playwright, so a browser test missing from that job's list only skips there and never
runs anywhere in CI. This reads .github/workflows/tests.yml as text and fails for any tests/test_*.py that drives a
browser but is neither in the job's list nor in KNOWN_NOT_IN_CI (with the reason).
"""
import ast
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TESTS = REPO / "tests"
WORKFLOW = REPO / ".github" / "workflows" / "tests.yml"

# {file name: why it is not in the job}. Keep this empty if you can: add the file to the job instead.
KNOWN_NOT_IN_CI = {
}

DRIVES_BROWSER = ("sync_playwright", "playwright.sync_api", "_chaos.HAVE_PW", "HAVE_PW", "test_browser_chaos_and_perf_v170")


# The engines each system's browser job runs when a group does not narrow them (HX_UI_ENGINES in the job's env).
OS_ENGINES = {"macos-15": ("chromium", "webkit"), "windows-latest": ("chromium",)}


def job_block():
    text = WORKFLOW.read_text(encoding="utf-8")
    start = text.index("\n  ui-browser-geometry:")
    m = re.search(r"\n  [A-Za-z0-9_-]+:\n", text[start + 1:])
    return text[start:start + 1 + m.start()] if m else text[start:]


def job_files():
    return set(re.findall(r"tests/(test_[A-Za-z0-9_]+\.py)", job_block()))


def job_groups():
    """The job's matrix, one dict per group: os, group, engines (a tuple, or None for the system's own) and files: each
    "test_x.py", or "test_x.py::Class::test_y" for one test of a file whose tests are spread over several groups."""
    block = job_block()
    inc = block[block.index("include:"):]
    inc = inc[:re.search(r"\n    [a-z-]+:", inc).start()]                   # up to the job's env:/steps:
    inc = "\n".join(ln for ln in inc.splitlines() if not ln.strip().startswith("#"))
    groups = []
    for entry in re.split(r"\n\s*- os: ", inc)[1:]:
        g = re.search(r"\bgroup: *([A-Za-z0-9_.-]+)", entry)
        e = re.search(r"\bengines: *([A-Za-z,]+)", entry)
        groups.append({"os": entry.split()[0], "group": g.group(1) if g else None,
                       "engines": tuple(x for x in e.group(1).split(",") if x) if e else None,
                       "files": re.findall(r"tests/(test_[A-Za-z0-9_]+\.py(?:::[A-Za-z0-9_]+)*)", entry)})
    return groups


# Files a group may give one engine (engines: chromium / engines: webkit), with another group running the other: every
# test in them runs exactly the engines HX_UI_ENGINES names. Not the other files that read HX_UI_ENGINES: their engine
# loops also assert that Chromium ran, and their Chromium-only tests would run again in a WebKit group.
SPLITS_BY_ENGINE = {"test_ui_matrix_all_devices_browser.py"}


def splits_by_engine(name):
    """A group may narrow this file's engines (see SPLITS_BY_ENGINE)."""
    return name in SPLITS_BY_ENGINE


def file_tests(name):
    """"Class::test_x" for every test method defined in a test file (its own classes; not ones it imports)."""
    tree = ast.parse((TESTS / name).read_text(encoding="utf-8"))
    return sorted(f"{c.name}::{m.name}" for c in tree.body if isinstance(c, ast.ClassDef)
                  for m in c.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test"))


def engine_plan(groups=None):
    """{os: {file: [engine, ...]}}: what each system runs for each file, one entry per group that lists it. A file not in
    SPLITS_BY_ENGINE counts once, as "own" (all the system's engines, or its own choice), whatever its group says; a
    single test (test_x.py::Class::test_y) counts as its "Class::test_y"."""
    plan = {}
    for g in job_groups() if groups is None else groups:
        per = plan.setdefault(g["os"], {})
        for item in g["files"]:
            f, _, test = item.partition("::")
            if test:
                units = (test,)
            else:
                units = (g["engines"] or OS_ENGINES.get(g["os"], ("chromium",))) if splits_by_engine(f) else ("own",)
            per.setdefault(f, []).extend(units)
    return plan


def expected_units(os_, f, units):
    """What engine_plan should hold for a file: all its tests once when a group lists single tests of it, else each
    engine once (SPLITS_BY_ENGINE) or "own" once."""
    if any("::" in u for u in units):
        return file_tests(f)
    return sorted(OS_ENGINES[os_]) if splits_by_engine(f) else ["own"]


class BrowserJobCoverage(unittest.TestCase):
    def test_every_listed_file_exists(self):
        missing = sorted(f for f in job_files() if not (TESTS / f).is_file())
        self.assertEqual(missing, [], "named in the ui-browser-geometry job but not in tests/")

    def test_every_browser_test_is_in_the_job(self):
        listed = job_files()
        self.assertTrue(listed, "found no test files in the ui-browser-geometry job")
        loose = []
        for p in sorted(TESTS.glob("test_*.py")):
            if p.name == Path(__file__).name or p.name in listed or p.name in KNOWN_NOT_IN_CI:
                continue
            src = p.read_text(encoding="utf-8", errors="replace")
            if any(k in src for k in DRIVES_BROWSER):
                loose.append(p.name)
        self.assertEqual(loose, [], "drive a browser but run in no CI job: add to ui-browser-geometry in "
                                    ".github/workflows/tests.yml, or to KNOWN_NOT_IN_CI with a reason")

    def test_known_exceptions_are_real_and_not_listed(self):
        listed = job_files()
        for name, why in KNOWN_NOT_IN_CI.items():
            self.assertTrue((TESTS / name).is_file(), name)
            self.assertNotIn(name, listed, f"{name} is in the job: drop it from KNOWN_NOT_IN_CI")
            self.assertTrue(why.strip(), name)


class EveryFileOnEverySystemAndEngine(unittest.TestCase):
    """The job's files are split into groups per system, so that no group takes much longer than the others (the
    slowest group decides how long the run takes; the Mac runners are few). A split must not drop or repeat anything:
    each system runs every file, and every engine of a file in SPLITS_BY_ENGINE (both on a Mac), exactly once; a file
    whose tests are listed one by one runs every test of it exactly once."""

    def test_groups_parse_and_have_unique_names(self):
        groups = job_groups()
        self.assertTrue(groups)
        for g in groups:
            self.assertIn(g["os"], OS_ENGINES, g)
            self.assertTrue(g["group"] and g["files"], g)
        names = [(g["os"], g["group"]) for g in groups]
        self.assertEqual(len(names), len(set(names)), "two groups share a name on one system")

    def test_every_file_runs_on_both_systems(self):
        plan = engine_plan()
        self.assertEqual(set(plan), set(OS_ENGINES))
        files = {os_: set(per) for os_, per in plan.items()}
        self.assertEqual(files["macos-15"], files["windows-latest"], "a browser file runs on one system only")

    def test_each_engine_once(self):
        for os_, per in engine_plan().items():
            for f, units in per.items():
                self.assertEqual(sorted(units), expected_units(os_, f, units), f"{os_}: {f} runs {units}")

    def test_a_group_that_narrows_the_engines_lists_only_files_that_read_them(self):
        for g in job_groups():
            if g["engines"] is None:
                continue
            self.assertTrue(set(g["engines"]) <= set(OS_ENGINES[g["os"]]), g)
            ignore = [f for f in g["files"] if not splits_by_engine(f)]
            self.assertEqual(ignore, [], f"{g['os']}/{g['group']} sets engines but these files are not in SPLITS_BY_ENGINE")

    def test_files_split_by_engine_really_read_hx_ui_engines(self):
        for f in sorted(SPLITS_BY_ENGINE):
            self.assertIn("HX_UI_ENGINES", (TESTS / f).read_text(encoding="utf-8"), f)

    def test_the_job_passes_the_group_engines_on(self):
        self.assertRegex(job_block(), r"HX_UI_ENGINES: \$\{\{ matrix\.engines \|\|")

    def test_the_checks_see_a_dropped_or_repeated_engine(self):
        mac = "macos-15"
        f = "test_ui_matrix_all_devices_browser.py"           # in SPLITS_BY_ENGINE
        both = [{"os": mac, "group": "a", "engines": ("chromium",), "files": [f]},
                {"os": mac, "group": "b", "engines": ("webkit",), "files": [f]}]
        self.assertEqual(sorted(engine_plan(both)[mac][f]), ["chromium", "webkit"])
        dropped = both[:1]
        self.assertEqual(engine_plan(dropped)[mac][f], ["chromium"])
        twice = both + [{"os": mac, "group": "c", "engines": None, "files": [f]}]
        self.assertEqual(sorted(engine_plan(twice)[mac][f]), ["chromium", "chromium", "webkit", "webkit"])

    def test_the_checks_see_a_dropped_or_repeated_single_test(self):
        mac = "macos-15"
        f = "test_daw_emulator_geometry_browser.py"
        tests = file_tests(f)
        self.assertGreater(len(tests), 2)
        half = [{"os": mac, "group": "a", "engines": None, "files": [f"{f}::{t}" for t in tests[:2]]},
                {"os": mac, "group": "b", "engines": None, "files": [f"{f}::{t}" for t in tests[2:]]}]
        units = engine_plan(half)[mac][f]
        self.assertEqual(sorted(units), expected_units(mac, f, units))
        dropped = engine_plan([half[0]])[mac][f]
        self.assertNotEqual(sorted(dropped), expected_units(mac, f, dropped))
        whole_too = engine_plan(half + [{"os": mac, "group": "c", "engines": None, "files": [f]}])[mac][f]
        self.assertNotEqual(sorted(whole_too), expected_units(mac, f, whole_too))


class BorrowedBrowserClassesRunOnlyTheirOwnTests(unittest.TestCase):
    """A browser test class that subclasses another file's (for its server, browsers and open_app()) must not collect
    that file's tests again: test_daw_hit_targets_browser and test_daw_view_switch_quiet_and_fast_browser turned off
    three of the chaos file's tests by name, and the four added there later ran three times a run, in both engines."""

    def test_no_inherited_tests(self):
        import importlib
        import inspect
        found = 0
        for p in sorted(TESTS.glob("test_*.py")):
            src = p.read_text(encoding="utf-8", errors="replace")
            if "BrowserChaosAndPerf)" not in src or p.name == "test_browser_chaos_and_perf_v170.py":
                continue
            mod = importlib.import_module(f"tests.{p.stem}")
            for _, cls in inspect.getmembers(mod, inspect.isclass):
                if cls.__module__ != mod.__name__ or not issubclass(cls, unittest.TestCase):
                    continue
                found += 1
                inherited = sorted(n for n in unittest.TestLoader().getTestCaseNames(cls)
                                   if not any(n in k.__dict__ for k in cls.__mro__ if k.__module__ == mod.__name__))
                self.assertEqual(inherited, [], f"{p.name}: {cls.__name__} runs tests of another file again")
        self.assertGreaterEqual(found, 2, "found none of the classes this guards")


class PagesComeFromAThreadedServer(unittest.TestCase):
    """A browser test that serves the DAW folder itself (http.server.SimpleHTTPRequestHandler) does it from a threaded
    server. Chromium opens spare connections next to the ones it uses, and a one-at-a-time socketserver.TCPServer or
    HTTPServer serves one connection at a time: on GitHub's Windows runner some of the page's 130-odd scripts then
    did not load, so HX.layoutMode, HX.setView or HX.emulator never appeared (2.1.1; the Mac happened to cope)."""

    ONE_AT_A_TIME = re.compile(r"\b(?:socketserver\.TCPServer|(?<![A-Za-z_])HTTPServer)\s*\(")

    def test_no_one_at_a_time_static_server(self):
        bad = []
        for p in sorted(TESTS.glob("test_*.py")):
            if p.name == Path(__file__).name:
                continue
            src = p.read_text(encoding="utf-8", errors="replace")
            if "SimpleHTTPRequestHandler" in src and self.ONE_AT_A_TIME.search(src):
                bad.append(p.name)
        self.assertEqual(bad, [], "serve the page with http.server.ThreadingHTTPServer (and protocol_version"
                                  " 'HTTP/1.1' on the handler), as tests/test_daw_ui_geometry_browser.py does")

    def test_the_check_sees_a_one_at_a_time_server(self):
        self.assertTrue(self.ONE_AT_A_TIME.search('srv = socketserver.TCPServer(("127.0.0.1", 0), h)'))
        self.assertTrue(self.ONE_AT_A_TIME.search('srv = http.server.HTTPServer(("127.0.0.1", 0), h)'))
        self.assertFalse(self.ONE_AT_A_TIME.search('srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)'))


class MissingBrowserFailsInTheJob(unittest.TestCase):
    """tests/_browserjob.py: a missing Playwright is a skip on a laptop and a failure in the CI browser job."""

    def run_one(self, required):
        from unittest import mock
        from tests import _browserjob as BJ
        with mock.patch.object(BJ, "REQUIRED", required):
            @BJ.needs_browser(False, "no browser here")
            class T(unittest.TestCase):
                def test_x(self):
                    pass
            r = unittest.TestResult()
            unittest.defaultTestLoader.loadTestsFromTestCase(T).run(r)
        return r

    def test_a_laptop_skips(self):
        r = self.run_one(False)
        self.assertEqual((len(r.skipped), len(r.errors), len(r.failures)), (1, 0, 0))

    def test_the_ci_browser_job_fails(self):
        r = self.run_one(True)
        self.assertEqual(len(r.skipped), 0)
        self.assertTrue(r.errors or r.failures)
        self.assertIn("HX_BROWSER_JOB=1", str(r.errors + r.failures))


if __name__ == "__main__":
    unittest.main()
