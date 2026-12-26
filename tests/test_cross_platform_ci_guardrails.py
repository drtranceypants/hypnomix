"""Guardrails for the newest parts of HypnoDAW: they must work on macOS, Windows and an older Python before anybody finds
out the hard way, and the CI must really run their tests.

  modules     text is read and written with a named encoding; the syntax is one the oldest supported Python knows
  suites      no path of somebody's own computer; `unittest` alone finds and runs every one, with no pytest installed
  scripts     every page script, the phone page's included, parses (node --check)
  phone page  the copy in hypnomix/app/daw/mobile is complete, sound, and the collab site's (scripts/sync_mobile_pwa.py)
  workflows   every one parses, pins its actions, says what it may do; the feature suites are run by name

Files are read, nothing is started but Node.js, so it takes seconds and does not depend on the computer. Written for
`unittest`, so both runners take it. In CI (CI=true) a missing tool fails instead of skipping: a skip says OK.
"""
import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests import _timeouts  # how long a Node.js script may run here (longer on CI)
from tests.test_fix_portability import newline_on_write_text, text_calls_without_encoding
from tests.test_repo_rules import home_paths_in

REPO = Path(__file__).resolve().parent.parent
DAW = REPO / "hypnomix" / "app" / "daw"
MOBILE = DAW / "mobile"
WORKFLOWS = REPO / ".github" / "workflows"
PNG = b"\x89PNG\r\n\x1a\n"

MODULES = (
    "hypnomix/app/daw_amp_modeler.py",
    "hypnomix/app/daw_collab_bridge.py",
    "hypnomix/app/daw_custom_device.py",
    "hypnomix/app/daw_generate.py",
    "hypnomix/app/daw_local_tools.py",
    "hypnomix/app/daw_remix_snapshots.py",
    "hypnomix/app/daw_stems.py",
    "hypnomix/app/daw_voice_convert.py",
    "hypnomix/core/cow.py",
    "hypnomix/store/ai_registry.py",
    "hypnomix/store/human_profile.py",
    "scripts/sync_mobile_pwa.py",
)
# the suites the CI must run by name (the feature-suites job of tests.yml)
FEATURE_SUITES = (
    "tests/test_human_first_ai_gen.py",
    "tests/test_deep_stems_and_timetravel.py",
    "tests/test_amp_modeler.py",
    "tests/test_collab_and_mobile.py",
    "tests/test_cross_platform_ci_guardrails.py",
)
SUITES = FEATURE_SUITES + (
    "tests/test_audial_inspired_upgrades.py",
    "tests/test_cow_and_diskcare.py",
    "tests/test_custom_device_and_controllers.py",
)
# every test file 2.3.0 added or changed: each must hold tests that `unittest` finds
RELEASE_SUITES = (
    "tests/test_amp_modeler.py",
    "tests/test_closing.py",
    "tests/test_collab_and_mobile.py",
    "tests/test_cow_and_diskcare.py",
    "tests/test_cross_platform_ci_guardrails.py",
    "tests/test_deep_stems_and_timetravel.py",
    "tests/test_extras.py",
    "tests/test_feat_hypnojam_studio.py",
    "tests/test_feat_stem_separation.py",
    "tests/test_human_first_ai_gen.py",
    "tests/test_human_first_automix_and_mobile_polish.py",
    "tests/test_hypnoamp_installer_packaging.py",
    "tests/test_repo_rules.py",
    "tests/test_review_intake.py",
    "tests/test_wave2_human_first_integration.py",
)
# Loads each suite the way the CI's runner does, with pytest out of reach, and says how many tests each holds
COUNT_TESTS = """
import json, sys, unittest
sys.modules["pytest"] = sys.modules["_pytest"] = None
out = {}
for name in sys.argv[1:]:
    loader = unittest.TestLoader()
    found = loader.loadTestsFromName(name).countTestCases()
    out[name] = [found, [e.strip().splitlines()[-1] for e in loader.errors]]
print(json.dumps(out))
"""


def read(rel):
    return (REPO / rel).read_text(encoding="utf-8")


def missing_tool(case, what):
    if os.environ.get("CI"):
        case.fail(f"CI must have {what}: without it this check is skipped")
    case.skipTest(f"MISSING TOOL: {what}")


def load_sync():
    spec = importlib.util.spec_from_file_location("sync_mobile_pwa", REPO / "scripts" / "sync_mobile_pwa.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def exact(base, url):
    """Is the file there under exactly this name? A Mac and Windows would also open Mixer.js for mixer.js; Linux and a
    website do not."""
    p = base
    for part in re.split(r"[?#]", url, maxsplit=1)[0].split("/"):
        if part in ("", "."):
            continue
        if not p.is_dir() or part not in os.listdir(p):
            return False
        p = p / part
    return p.is_file()


def pytest_only(text):
    """Does the file hold tests that `unittest` does not see (functions, or classes that are no TestCase)?"""
    for n in ast.parse(text).body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_"):
            return True
        if isinstance(n, ast.ClassDef) and n.name.startswith("Test") and not n.bases \
                and any(isinstance(m, ast.FunctionDef) and m.name.startswith("test_") for m in n.body):
            return True
    return False


def needs_pytest(text):
    """The lines that import pytest whenever the file is loaded. An import inside a function, or in a `try` that catches
    the ImportError, is fine."""
    lines = []

    def look(nodes):
        for n in nodes:
            if isinstance(n, ast.Import) and any(a.name.split(".")[0] == "pytest" for a in n.names):
                lines.append(n.lineno)
            elif isinstance(n, ast.ImportFrom) and not n.level and (n.module or "").split(".")[0] == "pytest":
                lines.append(n.lineno)
            elif isinstance(n, ast.Try):
                caught = {x.id for h in n.handlers for x in ast.walk(h.type or ast.Name("ImportError")) if isinstance(x, ast.Name)}
                if not caught & {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}:
                    look(n.body)
                look([x for h in n.handlers for x in h.body] + n.orelse + n.finalbody)
            elif isinstance(n, (ast.If, ast.With, ast.For, ast.While, ast.ClassDef)):
                look(n.body + getattr(n, "orelse", []))
    look(ast.parse(text).body)
    return sorted(lines)


class NewModules(unittest.TestCase):
    def test_every_text_read_and_write_names_its_encoding(self):
        bad = [f"{rel}:{line} {what}" for rel in MODULES for line, what in text_calls_without_encoding(REPO / rel)]
        self.assertEqual(bad, [], "say encoding='utf-8': Windows uses its own code page otherwise")

    def test_the_oldest_supported_python_reads_them(self):
        major, minor = re.search(r'requires-python\s*=\s*">=(\d+)\.(\d+)"', read("pyproject.toml")).groups()
        for rel in MODULES + SUITES:
            with self.subTest(rel):
                ast.parse(read(rel), filename=rel, feature_version=(int(major), int(minor)))
        bad = [f"{rel}:{x}" for rel in MODULES for x in newline_on_write_text(REPO / rel)]
        self.assertEqual(bad, [], "write_text(newline=...) needs Python 3.10")

    def test_the_encoding_check_sees_a_bad_file(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.py"
            p.write_text("from pathlib import Path\nopen('a')\nPath('b').read_text()\nopen('c', 'rb')\n", encoding="utf-8")
            self.assertEqual([line for line, _ in text_calls_without_encoding(p)], [2, 3])


class NewSuites(unittest.TestCase):
    def test_no_path_of_somebodys_own_computer(self):
        # a one-letter name (a home folder called "a") is an example, not an account
        bad = [(rel, name) for rel in SUITES for name in home_paths_in(read(rel)) if len(name) > 1]
        self.assertEqual(bad, [], "a test that needs this folder fails on every other computer: use a temporary folder")

    def test_the_path_check_sees_a_real_looking_account(self):
        real = "qa" + "tester7"                    # joined here, so this file does not hold such a path itself
        for path in (f"/Users/{real}/x", f"C:\\Users\\{real}\\x", f"C:/Users/{real}/x", f"/home/{real}/x"):
            self.assertEqual(home_paths_in(path), [real], path)
        self.assertEqual(home_paths_in("/Users/you/x C:\\Users\\name\\x"), [])

    def test_no_test_file_needs_pytest(self):
        """The CI runs every file with `unittest`: it fails on a file whose tests only pytest can see."""
        found = sorted((REPO / "tests").glob("test_*.py"))
        self.assertGreater(len(found), 100, "the tests have moved")
        bad = []
        for p in found:
            text = p.read_text(encoding="utf-8")
            bad += [f"{p.name}:{line} imports pytest" for line in needs_pytest(text)]
            if pytest_only(text) and not p.name.endswith("_browser.py"):
                bad.append(f"{p.name} has tests outside a unittest.TestCase")
        self.assertEqual(bad, [], "use a TestCase; tests/_fixtures.py has a folder, undoable changes and one test per row")

    def test_unittest_finds_tests_in_every_suite_of_the_release(self):
        names = [rel[:-len(".py")].replace("/", ".") for rel in RELEASE_SUITES]
        r = subprocess.run([sys.executable, "-c", COUNT_TESTS, *names], cwd=str(REPO), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=_timeouts.scaled(180))
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        counts = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(sorted(counts), sorted(names))
        self.assertEqual({n: errors for n, (_, errors) in counts.items() if errors}, {}, "these do not load without pytest")
        self.assertEqual([n for n, (found, _) in counts.items() if found < 1], [], "`unittest` finds no test in these")

    def test_the_pytest_checks_see_a_bad_file(self):
        for text, want in (("import pytest\n", [1]), ("import os\nfrom pytest import raises\n", [2]),
                           ("if True:\n    import pytest\n", [2]), ("try:\n    import pytest\nfinally:\n    pass\n", [2]),
                           ("try:\n    import pytest\nexcept ImportError:\n    pytest = None\n", []),
                           ("def f():\n    import pytest\n", []), ("import pytest_like\n", [])):
            self.assertEqual(needs_pytest(text), want, text)
        self.assertTrue(pytest_only("def test_x():\n    pass\n"))
        self.assertTrue(pytest_only("class TestX:\n    def test_x(self):\n        pass\n"))
        self.assertFalse(pytest_only("class X(unittest.TestCase):\n    def test_x(self):\n        pass\n"))


class Scripts(unittest.TestCase):
    def test_every_script_parses(self):
        node = shutil.which("node")
        if not node:
            missing_tool(self, "Node.js (node)")
        found = sorted((DAW / "js").rglob("*.js")) + sorted(MOBILE.rglob("*.js"))
        self.assertGreater(len(found), 50, "the scripts have moved")

        def check(path):
            # The phone page's scripts are modules. `node --check FILE.js` of Node 20 and 22 says OK to a broken module, so a
            # module goes in through its input, where it can be told what it is.
            data = path.read_bytes()
            module = re.search(rb"(?m)^(?:import|export)\b", data)
            cmd = [node, "--input-type=module", "--check", "-"] if module else [node, "--check", str(path)]
            r = subprocess.run(cmd, input=data if module else b"", capture_output=True, timeout=_timeouts.scaled(120))
            if r.returncode == 0:
                return None
            err = r.stderr.decode("utf-8", "replace")
            return f"{path.name}: " + next((l for l in err.splitlines() if "Error" in l), err[:300])

        with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
            bad = [b for b in pool.map(check, found) if b]
        self.assertEqual(bad, [])
        with tempfile.TemporaryDirectory() as td:            # the check itself finds a broken script
            for name, text in (("script.js", "const a = ;\n"), ("module.js", "import a from './a.js';\nconst b = ;\n")):
                p = Path(td) / name
                p.write_text(text, encoding="utf-8")
                self.assertIn("SyntaxError", check(p) or "", name)


class PhonePage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sync = load_sync()

    def test_the_bundle_is_complete_and_sound(self):
        self.assertEqual(self.sync.problems_in(MOBILE), [], "run: python scripts/sync_mobile_pwa.py")

    def test_every_file_it_asks_for_is_there_under_exactly_that_name(self):
        html = (MOBILE / "mobile.html").read_text(encoding="utf-8")
        refs = self.sync.html_refs(html)
        self.assertEqual(len([r for r in refs if r.endswith(".js")]), len(re.findall(r"<script\b[^>]*\bsrc=", html)))
        self.assertIn("./mobile.css", refs)
        self.assertIn("./mobile.js", refs)
        self.assertIn("./manifest.json", refs)
        wants = [("mobile.html", MOBILE, r) for r in refs]
        for js in MOBILE.rglob("*.js"):
            text = js.read_text(encoding="utf-8")
            wants += [(js.name, js.parent, r) for r in self.sync.js_refs(text)]
        shell = self.sync.shell_assets((MOBILE / "sw.js").read_text(encoding="utf-8"))
        self.assertIn("./mobile.html", shell, "the page must open without a connection")
        wants += [("sw.js", MOBILE, r) for r in shell]
        self.assertEqual([f"{who}: {ref}" for who, base, ref in wants if not exact(base, ref)], [])

    def test_the_manifest_and_the_icons(self):
        m = json.loads((MOBILE / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(m["display"], "standalone")
        self.assertTrue(exact(MOBILE, m["start_url"]), m["start_url"])
        sizes = set()
        for icon in m["icons"]:
            self.assertTrue(exact(MOBILE, icon["src"]), icon["src"])
            data = (MOBILE / icon["src"]).read_bytes()
            self.assertEqual(data[:8], PNG, icon["src"])
            size = "%dx%d" % tuple(int.from_bytes(data[i:i + 4], "big") for i in (16, 20))
            self.assertEqual(size, icon["sizes"], icon["src"])
            sizes.add(size)
        self.assertLessEqual({"192x192", "512x512"}, sizes, "Android offers to install the page only with both")

    def test_it_is_the_collab_sites_page(self):
        source = self.sync.find_source()
        if source is None:                            # another repository: not on the CI runners or in an ordinary clone
            self.skipTest("the collab site is not checked out beside this repository, so the copy was not compared with it")
        self.assertEqual(self.sync.differences(source, MOBILE), [], "run: python scripts/sync_mobile_pwa.py")

    def test_check_mode_passes_and_changes_nothing(self):
        before = {p: p.stat().st_mtime_ns for p in MOBILE.rglob("*")}
        r = subprocess.run([sys.executable, str(REPO / "scripts" / "sync_mobile_pwa.py"), "--check"],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual({p: p.stat().st_mtime_ns for p in MOBILE.rglob("*")}, before)

    def test_a_damaged_copy_is_found_and_put_right(self):
        with tempfile.TemporaryDirectory() as td:
            copy = Path(td) / "mobile"
            shutil.copytree(MOBILE, copy)
            (copy / "js" / "wav-encoder.js").unlink()
            (copy / "icons" / "icon-192.png").write_bytes(b"not a picture")
            (copy / "manifest.json").write_text("{", encoding="utf-8")
            (copy / "old").mkdir()
            (copy / "old" / "app.js").write_text("// left behind", encoding="utf-8")
            bad = "\n".join(self.sync.problems_in(copy))
            for want in ("js/wav-encoder.js is missing", "mobile.js asks for ./js/wav-encoder.js", "icon-192.png is not a PNG",
                         "manifest.json is not JSON", "old/app.js does not belong here"):
                self.assertIn(want, bad)
            changed, removed = self.sync.sync(MOBILE, copy)
            self.assertEqual(sorted(changed), ["icons/icon-192.png", "js/wav-encoder.js", "manifest.json"])
            self.assertEqual(removed, ["old/app.js"])
            self.assertEqual(self.sync.problems_in(copy), [])
            self.assertFalse((copy / "old").exists())

    def test_a_site_with_a_file_missing_changes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            site, copy = Path(td) / "site", Path(td) / "copy"
            shutil.copytree(MOBILE, site)
            (site / "sw.js").unlink()
            (site / "mobile.css").write_text("/* new */", encoding="utf-8")
            shutil.copytree(MOBILE, copy)
            with self.assertRaises(self.sync.SyncError):
                self.sync.sync(site, copy)
            self.assertEqual((copy / "mobile.css").read_bytes(), (MOBILE / "mobile.css").read_bytes())


class StudioPage(unittest.TestCase):
    def test_every_script_and_style_it_asks_for_is_there_under_exactly_that_name(self):
        refs = load_sync().html_refs((DAW / "index.html").read_text(encoding="utf-8"))
        self.assertGreater(len(refs), 50)
        self.assertEqual([r for r in refs if not r.startswith("/") and not exact(DAW, r)], [])


def parse_workflows(case):
    """{name: document} of every workflow, read by a real YAML parser: PyYAML, else the one in Ruby (every Mac has it)."""
    paths = sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))
    case.assertGreaterEqual(len(paths), 5)
    try:
        import yaml
    except ImportError:
        yaml = None
    out, bad = {}, []
    if yaml:
        for p in paths:
            try:
                out[p.name] = yaml.safe_load(p.read_text(encoding="utf-8"))
            except yaml.YAMLError as e:
                bad.append(f"{p.name}: {e}")
        case.assertEqual(bad, [])
        return out
    ruby = shutil.which("ruby")
    code = "require 'yaml'; require 'json'; puts JSON.generate(YAML.load(File.read(ARGV[0], encoding: 'UTF-8')))"
    if not ruby or subprocess.run([ruby, "-e", "require 'yaml'; require 'json'"], capture_output=True, timeout=60).returncode:
        missing_tool(case, "a YAML parser (pip install pyyaml)")
    for p in paths:
        r = subprocess.run([ruby, "-e", code, str(p)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if r.returncode:
            bad.append(f"{p.name}: {r.stderr.strip()[:300]}")
        else:
            out[p.name] = json.loads(r.stdout)
    case.assertEqual(bad, [])
    return out


class Workflows(unittest.TestCase):
    def test_every_workflow_parses_and_has_jobs_with_steps(self):
        for name, doc in parse_workflows(self).items():
            with self.subTest(name):
                self.assertIsInstance(doc, dict)
                self.assertTrue(doc.get("name"))
                # YAML 1.1 reads the word `on` as true; Ruby's JSON then writes it as "true"
                self.assertTrue(any(k in doc for k in ("on", True, "true")), "nothing starts this workflow")
                self.assertIn("permissions", doc, "say what the workflow's token may do")
                self.assertTrue(doc.get("jobs"))
                for job, spec in doc["jobs"].items():
                    if "uses" in spec:
                        # the whole job is another workflow of this repository, checked under its own name
                        called = re.fullmatch(r"\./\.github/workflows/([\w-]+\.yml)", spec["uses"])
                        self.assertTrue(called and (WORKFLOWS / called.group(1)).is_file(), f"{job}: {spec['uses']}")
                        self.assertNotIn("steps", spec, job)
                        continue
                    self.assertTrue(spec.get("runs-on"), job)
                    self.assertTrue(spec.get("steps"), job)
                    for step in spec["steps"]:
                        self.assertTrue(("run" in step) != ("uses" in step), f"{job}: a step runs a script or uses an action")

    def test_every_action_is_pinned_to_a_commit(self):
        bad = []
        for p in sorted(WORKFLOWS.glob("*.y*ml")):
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                m = re.match(r"\s*(?:- )?uses:\s*(\S+)", line)
                if m and not m.group(1).startswith("./") and not re.search(r"@[0-9a-f]{40}$", m.group(1)):
                    bad.append(f"{p.name}:{i} {m.group(1)}")
        self.assertEqual(bad, [], "a tag can be moved to other code: name the commit")

    def test_the_feature_suites_are_run_by_name(self):
        steps = parse_workflows(self)["tests.yml"]["jobs"]["feature-suites"]["steps"]
        run = "\n".join(s.get("run", "") for s in steps)
        self.assertIn("pytest", run)
        self.assertEqual([s for s in FEATURE_SUITES if s not in run], [])
        named = re.findall(r"tests/test_\w+\.py", run)
        self.assertEqual([s for s in named if not (REPO / s).is_file()], [], "the job names a file that is not there")

    def test_the_portability_job_runs_on_all_three_systems(self):
        job = parse_workflows(self)["cross-platform.yml"]["jobs"]["portability"]
        systems = " ".join(job["strategy"]["matrix"]["os"])
        for name in ("macos", "windows", "ubuntu"):
            self.assertIn(name, systems)
        run = "\n".join(s.get("run", "") for s in job["steps"])
        for want in ("node --check", "sync_mobile_pwa.py --check", "tests/test_cross_platform_ci_guardrails.py"):
            self.assertIn(want, run)


if __name__ == "__main__":
    unittest.main()
