"""Static checks on the tests themselves: two ways a test can pass on a laptop and flake on a CI runner.

1. mock.patch on several threads. A function that runs as a thread (threading.Thread's target, an executor's submit or
   map) must not patch: each thread's patch saves "the original" when it starts and puts it back when it ends, and
   overlapping patches put things back out of order. In the v2.1.1 CI four threads each patched the HypnoRemix MP3
   encoder; the fake encoder stayed installed after the test, and a later test read a 20-byte stand-in instead of an
   MP3 (fixed in 2630ca91; a stand-alone repro leaked in 194 of 200 trials). Patch once, around all the threads.
   The check follows the target into the helpers it calls (self.method and module functions, a few levels deep),
   because that is where the v2.1.1 patch was.

2. Node.js limits. Every test that starts Node.js gives it a limit through tests/_timeouts.py (`_timeouts.scaled(N)`),
   which is longer on CI and still finite, so a busy runner does not fail a test that a real hang still fails.

Both read the test files with `ast` (no test is run): the whole check takes about a second.
"""
import ast
import re
import unittest
from pathlib import Path

from tests import _timeouts

TESTS = Path(__file__).resolve().parent


_TREES = {}


class _Lazy:
    """A file's syntax tree, parsed the first time a check needs it (most files are passed over on their text)."""

    def __init__(self, name, src):
        self.name, self.src = name, src

    def tree(self):
        if self.name not in _TREES:
            _TREES[self.name] = ast.parse(self.src)
        return _TREES[self.name]


def _sources():
    for p in sorted(TESTS.glob("test_*.py")):
        yield _Lazy(p.name, p.read_text(encoding="utf-8", errors="replace"))


def _problems(check):
    out = []
    for f in _sources():
        try:
            out += check(f.name, f.src, f.tree)
        except SyntaxError:               # another test reports a file that does not parse
            continue
    return out


# ---------------------------------------------------------------- 1. mock.patch inside a thread

def _is_patch_ref(node):
    """`patch`, `mock.patch`, `unittest.mock.patch`, and their .object / .dict / .multiple."""
    if isinstance(node, ast.Name):
        return node.id == "patch"
    if isinstance(node, ast.Attribute):
        if node.attr == "patch":
            return True
        if node.attr in ("object", "dict", "multiple"):
            return _is_patch_ref(node.value)
    return False


def _patches_in(fn):
    """Lines where the function (or lambda) patches: a patch call in its body, or a patch decorator."""
    lines = []
    for d in getattr(fn, "decorator_list", []):
        target = d.func if isinstance(d, ast.Call) else d
        if _is_patch_ref(target):
            lines.append(d.lineno)
    body = fn.body if isinstance(fn.body, list) else [fn.body]
    for stmt in body:
        for n in ast.walk(stmt):
            if isinstance(n, ast.Call) and _is_patch_ref(n.func):
                lines.append(n.lineno)
    return lines


def _calls_in(fn):
    body = fn.body if isinstance(fn.body, list) else [fn.body]
    for stmt in body:
        for n in ast.walk(stmt):
            if isinstance(n, ast.Call):
                yield n


class _Scopes:
    """Which function a name or `self.name` means, inside one module."""

    def __init__(self, tree):
        self.parent = {}
        for n in ast.walk(tree):
            for c in ast.iter_child_nodes(n):
                self.parent[c] = n
        self.defs = {}                                   # name -> [FunctionDef] anywhere in the module
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.defs.setdefault(n.name, []).append(n)

    def cls_of(self, node):
        while node in self.parent:
            node = self.parent[node]
            if isinstance(node, ast.ClassDef):
                return node
        return None

    def resolve(self, expr, where):
        """The function definitions (or lambda) `expr` names, seen from the node `where`."""
        if isinstance(expr, ast.Lambda):
            return [expr]
        if isinstance(expr, ast.Call) and expr.args and (
                (isinstance(expr.func, ast.Name) and expr.func.id == "partial")
                or (isinstance(expr.func, ast.Attribute) and expr.func.attr == "partial")):
            return self.resolve(expr.args[0], where)
        if isinstance(expr, ast.Name):
            return list(self.defs.get(expr.id, []))
        if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name) and expr.value.id in ("self", "cls"):
            cls = self.cls_of(where)
            if cls is None:
                return []
            return [n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == expr.attr]
        return []


def _thread_targets(tree, src):
    """(call node, target expression) for every function handed to a thread."""
    pool_file = bool(re.search(r"ThreadPoolExecutor|ThreadPool\b|multiprocessing\.pool", src))
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
        if name in ("Thread", "Timer"):
            for k in n.keywords:
                if k.arg == "target":
                    yield n, k.value
            if name == "Timer" and len(n.args) >= 2:
                yield n, n.args[1]
            elif name == "Thread" and len(n.args) >= 2:          # Thread(group, target, ...)
                yield n, n.args[1]
        elif isinstance(f, ast.Attribute) and n.args and (
                name == "submit" or (pool_file and name in ("map", "imap", "imap_unordered", "apply_async"))):
            yield n, n.args[0]


def thread_patch_problems(name, src, tree, depth=4):
    """['file:line: ...'] for each thread target that reaches a mock.patch."""
    if not re.search(r"Thread\b|Timer\b|\.submit\(|ThreadPool", src):
        return []
    tree = tree() if callable(tree) else tree
    scopes = _Scopes(tree)
    out = []
    for call, target in _thread_targets(tree, src):
        seen, todo = set(), [(fn, 0, ast.get_source_segment(src, target) or "?") for fn in scopes.resolve(target, call)]
        while todo:
            fn, d, path = todo.pop()
            if id(fn) in seen:
                continue
            seen.add(id(fn))
            for line in _patches_in(fn):
                out.append(f"{name}:{call.lineno}: the thread target {path} patches (mock.patch at line {line})")
            if d < depth:
                for c in _calls_in(fn):
                    for g in scopes.resolve(c.func, c):
                        todo.append((g, d + 1, f"{path} -> {getattr(g, 'name', 'lambda')}"))
    return sorted(set(out))


# ---------------------------------------------------------------- 2. Node.js limits

NODE_WORDS = re.compile(r'(\bnode\b|\bNODE\b|_node\(\)|\brunner\b|\brt\b|\bcmd\[0\]|\bexe\b|"node")')
NOT_NODE = re.compile(r'sys\.executable|BASH|\bbash\b|swiftc|openssl|hdiutil|chrome|CHROME|luac|LUAJIT|\bcc\b|engine|'
                      r'\beng\b|codesign|\bgit\b|xattr|\btar\b|\bosa\b|"sh"')
RUNS = ("run", "check_output", "check_call", "call")


def node_limit_problems(name, src, tree):
    """['file:line: ...'] for each subprocess call that starts Node.js without a _timeouts.scaled limit."""
    if "subprocess" not in src or not re.search(r"node|NODE|runner|_jscheck", src):
        return []
    tree = tree() if callable(tree) else tree
    scopes = _Scopes(tree)
    out = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in RUNS
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "subprocess" and n.args):
            continue
        first = ast.get_source_segment(src, n.args[0]) or ""
        if NOT_NODE.search(first):
            continue
        node = bool(NODE_WORDS.search(first))
        if not node and re.fullmatch(r"(cmd|argv)( \+ \[.*\])?", " ".join(first.split()), re.S):
            fn = n
            while fn in scopes.parent and not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn = scopes.parent[fn]
            body = ast.get_source_segment(src, fn) or ""
            node = bool(re.search(r"node|runner|_jscheck", body)) and not NOT_NODE.search(body)
        if not node:
            continue
        limit = next((k.value for k in n.keywords if k.arg == "timeout"), None)
        text = ast.get_source_segment(src, limit) if limit is not None else ""
        if "_timeouts.scaled(" not in (text or ""):
            what = f"timeout={text}" if limit is not None else "no timeout"
            out.append(f"{name}:{n.lineno}: Node.js started with {what}; use timeout=_timeouts.scaled(N)")
    return out


class NoPatchInsideThreads(unittest.TestCase):
    def test_no_thread_target_patches(self):
        bad = _problems(thread_patch_problems)
        self.assertEqual(bad, [], "patch once, around all the threads (start them inside one `with mock.patch...`), "
                                  "never inside the function each thread runs")

    def test_the_check_sees_the_v211_pattern(self):
        # the shape of tests/test_hypnoremix_m4l.py before 2630ca91: the target calls a helper that patches
        src = '''
import threading
from unittest import mock
class T:
    def master(self):
        with mock.patch.object(srv, "_encode_mp3", self.fake):
            return 1
    def test_x(self):
        def go():
            self.master()
        ts = [threading.Thread(target=go) for _ in range(4)]
'''
        probs = thread_patch_problems("t.py", src, ast.parse(src))
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("go -> master", probs[0])

    def test_the_check_sees_direct_executor_and_decorator_patches(self):
        src = '''
import concurrent.futures as cf
from unittest.mock import patch
@patch("os.getcwd")
def work(m):
    return 1
def direct():
    with patch.dict("os.environ", {"A": "1"}):
        pass
def test():
    with cf.ThreadPoolExecutor(2) as ex:
        ex.submit(direct)
        list(ex.map(work, [1, 2]))
'''
        probs = thread_patch_problems("t.py", src, ast.parse(src))
        self.assertEqual(len(probs), 2, probs)

    def test_patching_around_the_threads_is_fine(self):
        src = '''
import threading
from unittest import mock
def test():
    def go():
        srv.export()
    ts = [threading.Thread(target=go) for _ in range(4)]
    with mock.patch.object(srv, "_encode_mp3", fake):
        for t in ts: t.start()
'''
        self.assertEqual(thread_patch_problems("t.py", src, ast.parse(src)), [])


class NodeLimitsScaleOnCI(unittest.TestCase):
    def test_every_node_run_uses_the_shared_limit(self):
        bad = _problems(node_limit_problems)
        self.assertEqual(bad, [], "a fixed limit fails on a busy CI runner and no limit waits for the per-file "
                                  "limit: see tests/_timeouts.py")

    def test_the_check_sees_fixed_and_missing_limits(self):
        src = '''
import subprocess
def a(p):
    return subprocess.run(["node", p], capture_output=True, timeout=20)
def b(script):
    node = "node"
    return subprocess.run([node, "-e", script], capture_output=True)
def c(p):
    return subprocess.run(["node", p], timeout=_timeouts.scaled(20))
def d(p):
    return subprocess.run([sys.executable, p], timeout=20)
'''
        probs = node_limit_problems("t.py", src, ast.parse(src))
        self.assertEqual([p.split(":")[1] for p in probs], ["4", "7"], probs)

    def test_laptop_limit_is_as_written(self):
        self.assertEqual(_timeouts.scaled(20, {}), 20)
        self.assertEqual(_timeouts.scaled(20, {"CI": "false"}), 20)

    def test_ci_limit_is_longer_and_still_finite(self):
        self.assertEqual(_timeouts.scaled(20, {"CI": "true"}), 60)
        self.assertEqual(_timeouts.scaled(120, {"CI": "true"}), _timeouts.CEILING)       # 360 s would pass the per-file limit
        self.assertEqual(_timeouts.scaled(300, {"CI": "true"}), 300)                    # never shorter than written
        self.assertEqual(_timeouts.scaled(20, {"CI": "true", "HX_TEST_TIMEOUT_SCALE": "5"}), 100)
        self.assertEqual(_timeouts.scaled(20, {"HX_TEST_TIMEOUT_SCALE": "0.1"}), 20)    # never below 1x
        self.assertEqual(_timeouts.scaled(20, {"CI": "true", "HX_TEST_TIMEOUT_SCALE": "x"}), 60)

    def test_ceiling_is_under_the_per_file_limit(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("fasttest", TESTS.parent / "tools" / "fasttest.py")
        ft = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ft)
        self.assertLess(_timeouts.CEILING, ft.FILE_TIMEOUT)


if __name__ == "__main__":
    unittest.main()
