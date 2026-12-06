#!/usr/bin/env python3
"""Run the test suite in parallel: the same tests as `python -m unittest discover -s tests`, in about a quarter of the time.

    python tools/fasttest.py                      the whole suite, CPU count minus 2 groups (at most 8)
    python tools/fasttest.py --jobs 4             four groups
    python tools/fasttest.py --only render align  files whose path holds "render" or "align" (or a path to a file)
    python tools/fasttest.py --changed            only the tests that the changes against origin/main can touch
    python tools/fasttest.py --changed develop    ... against another base
    python tools/fasttest.py --record             run everything, then rewrite tests/.durations.json
    python tools/fasttest.py --runner unittest    use unittest (the default is pytest when it is installed)
    python tools/fasttest.py --shard 2/3          the second of three fixed slices (CI runs one slice per job)

How it works. The test FILES are dealt into groups so that each group should take about the same time (the times are in
tests/.durations.json; a file without one gets the median). Every group is its own child process with its OWN scratch
HOME, HYPNOMIX_HOME and HYPNOMIX_APP_HOME, so groups never share a settings file, a scan folder or a token. The files in
SERIAL (below, each with its reason) cannot run beside others; they run one at a time in one more group after the
parallel groups. Only the standard library is needed; pytest is used when it is installed, unittest when not.

The numba cache folder IS shared by all groups, and kept between runs (in the system temp folder). hypnomix/core/numbacache.py
makes that safe: a process keeps what it compiled in memory and writes it when it ends, under a file lock, never over an
entry another process wrote first, and numba itself writes each file through a temporary name and a rename, so a reader never
sees half a file. The first run compiles (librosa needs 15 s or more); later runs load the result. Matplotlib's font cache
(MPLCONFIGDIR) is kept there too: with a fresh HOME per group every child process would otherwise rebuild it (10 s or more).

The exit status is 0 only when every test passed.
"""
import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TESTS = REPO / "tests"
DURATIONS = TESTS / ".durations.json"

# Test files that cannot run beside other test files, and why. They run one at a time after the parallel groups.
# Add a file here only when it fails or flakes when run beside others; fix a fixed port or a fixed file name first
# (bind port 0, use a temporary folder) and say here what is left.
SERIAL = {
    "test_m4l_standalone_chat.py": "asserts a send takes under 25 ms of wall-clock time",
    "test_loopset_takes.py": "asserts a groove calculation takes under 2 ms",
    "test_daw_meters.py": "asserts socket reads return within 1.5 s",
    "test_cli_bad_input.py": "starts eight CLI processes at once, each with a 60 s timeout; other groups' load makes them time out",
}

DEFAULT_BASE = "origin/main"


def log(msg):
    print(msg, flush=True)


def all_test_files():
    return sorted(p.name for p in TESTS.glob("test_*.py"))


def load_durations():
    try:
        d = json.loads(DURATIONS.read_text(encoding="utf-8"))
        return {k: float(v) for k, v in d.items()}
    except (OSError, ValueError):
        return {}


def weights(files, durations):
    known = [durations[f] for f in files if f in durations]
    med = statistics.median(known) if known else 1.0
    return {f: durations.get(f, med) for f in files}


def deal(files, n, w):
    """Longest file first into the group that is lightest so far: a stable, balanced split."""
    bins = [[0.0, []] for _ in range(max(1, n))]
    for f in sorted(files, key=lambda f: (-w[f], f)):
        b = min(bins, key=lambda b: b[0])
        b[0] += w[f]
        b[1].append(f)
    return [sorted(b[1]) for b in bins if b[1]]            # sorted inside a group: test_00_isolation first, as `discover` does


def shard_of(files, spec, w):
    """'i/n': the files of slice i (1-based) of n, the same on every machine for the same durations file."""
    try:
        i, n = (int(x) for x in spec.split("/"))
        assert 1 <= i <= n
    except (ValueError, AssertionError):
        sys.exit("--shard wants i/n, e.g. 2/3")
    slices = deal(files, n, w)
    slices += [[]] * (n - len(slices))
    return sorted(slices[i - 1])


# ------------------------------------------------------------------ --changed
def git(*args):
    r = subprocess.run(["git", *args], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
    return r.stdout if r.returncode == 0 else ""


def changed_tests(base, files):
    """Test files that changed against `base`, plus the tests that name or import a changed module."""
    if not git("rev-parse", "--verify", "--quiet", base).strip():
        sys.exit(f"--changed: no such base {base!r}")
    names = set(git("diff", "--name-only", f"{base}...HEAD").split())
    names |= set(git("diff", "--name-only", "HEAD").split())
    names |= set(git("ls-files", "--others", "--exclude-standard").split())
    texts = {f: (TESTS / f).read_text(encoding="utf-8", errors="replace") for f in files}
    pick = set()
    for n in sorted(names):
        p = Path(n)
        if p.parts[:1] == ("tests",):
            if p.name in files:
                pick.add(p.name)
            elif p.name.startswith("_") or p.name == "__init__.py":
                return list(files)                       # the shared test helpers: everything may be affected
            continue
        stem = p.stem
        if p.suffix == ".py" and p.parts[:1] == ("hypnomix",):
            dotted = ".".join(p.with_suffix("").parts)
            pkg = ".".join(p.with_suffix("").parts[:-1])
            by_name = re.compile(r"^test_%s" % re.escape(stem))
            imp = [re.compile(r"\b%s\b" % re.escape(dotted)),
                   re.compile(r"from\s+%s\s+import\s+(?:\(\s*)?[^\n]*\b%s\b" % (re.escape(pkg), re.escape(stem)))]
            for f in files:
                if by_name.match(f) or any(rx.search(texts[f]) for rx in imp):
                    pick.add(f)
        else:                                            # a script, page, article, workflow: tests that name the file
            for f in files:
                if p.name in texts[f]:
                    pick.add(f)
    return sorted(pick)


# ------------------------------------------------------------------ running a group
PYTEST_LINE = re.compile(r"^(tests/test_\w+\.py)::(\S.*?)\s+(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b")
# The result of one test (unittest -v). Usually it ends the line that names the test ("name (tests.test_x.C.name) ... ok"), but a test that
# prints puts its own text between the two ("name (id) ... " / "sections: [...]" / "ok"), so the result may also stand alone on a line.
UNIT_RESULT = re.compile(r"(?:\.\.\. |^)(ok|FAIL|ERROR|skipped\b.*|expected failure|unexpected success)\s*$")
UNIT_RAN = re.compile(r"^Ran (\d+) tests? in ")
UNIT_ID = re.compile(r"\((tests\.test_\w+[\w.]*)\)")


class Group:
    def __init__(self, name, files):
        self.name, self.files = name, files
        self.counts = dict(passed=0, failed=0, skipped=0)
        self.failures = []
        self.per_file = {}          # file -> seconds
        self.rc = None
        self.logfile = None
        self.todo = list(files)


def child_env(scratch, numba_dir, mpl_dir):
    env = dict(os.environ)
    for k in ("HYPNOMIX_TESTS_ROOT", "HYPNOMIX_USER_HOME", "HYPNOMIX_OUT"):
        env.pop(k, None)
    home = scratch / "home"
    for d in (home, scratch / "hm", scratch / "app", scratch / "tmp"):
        d.mkdir(parents=True, exist_ok=True)
    env.update(HOME=str(home), USERPROFILE=str(home), HYPNOMIX_HOME=str(scratch / "hm"),
               HYPNOMIX_APP_HOME=str(scratch / "app"), TMPDIR=str(scratch / "tmp"), TEMP=str(scratch / "tmp"),
               TMP=str(scratch / "tmp"), NUMBA_CACHE_DIR=str(numba_dir), MPLCONFIGDIR=str(mpl_dir), HYPNOMIX_DISKCARE="off", CI="true",
               PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONPATH=str(REPO) + os.pathsep + env.get("PYTHONPATH", ""))
    return env


def command(runner, files):
    if runner == "pytest":
        return [sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider", "--tb=short", "-rfE", "--color=no",
                *["tests/" + f for f in files]]
    return [sys.executable, "-u", "-m", "unittest", "-v", *["tests." + f[:-3] for f in files]]


def run_group(g, runner, scratch_root, numba_dir, progress, total, done_files):
    """run_group_inner, but a crash of this reader is a failure in the summary, never a silent pass."""
    try:
        run_group_inner(g, runner, scratch_root, numba_dir, progress, total, done_files)
    except Exception as e:                                  # noqa: BLE001
        import traceback
        g.failures.append(f"{g.name}::(fasttest itself failed: {e!r}) " + traceback.format_exc().replace("\n", " | "))
        g.counts["failed"] += 1


def run_group_inner(g, runner, scratch_root, numba_dir, progress, total, done_files):
    scratch = scratch_root / g.name
    scratch.mkdir(parents=True, exist_ok=True)
    env = child_env(scratch, numba_dir, numba_dir.parent / "matplotlib")
    g.logfile = scratch / "output.log"
    t0 = time.time()
    cur, cur_t = None, t0
    seen = set()
    ran = None                     # unittest's own count ("Ran N tests"), to compare with the results this reader found

    def finish(f, now):
        nonlocal cur
        if f is None or f in g.per_file:
            return
        g.per_file[f] = now - cur_t
        done_files.append(f)
        bad = [x for x in g.failures if x.startswith(f + "::")]
        progress(f"[{g.name}] {len(done_files):>3}/{total} {f} {g.per_file[f]:.1f}s {'FAILED ' + str(len(bad)) if bad else 'ok'}")

    with open(g.logfile, "w", encoding="utf-8", errors="replace") as out:
        proc = subprocess.Popen(command(runner, g.files), cwd=str(REPO), env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        last_id = None
        for line in proc.stdout:
            out.write(line)
            f = status = test = None
            if runner == "pytest":
                m = PYTEST_LINE.match(line)
                if m:
                    f, test, status = m.group(1)[6:], m.group(2), m.group(3)
            else:
                mi = UNIT_ID.search(line)
                if mi:
                    last_id = mi.group(1)
                mr = UNIT_RAN.match(line)
                if mr:
                    ran = int(mr.group(1))
                mu = UNIT_RESULT.search(line) if last_id else None
                if mu and last_id:
                    f, test = last_id.split(".")[1] + ".py", last_id
                    status = {"ok": "PASSED", "FAIL": "FAILED", "ERROR": "ERROR"}.get(mu.group(1), "SKIPPED")
                    if mu.group(1) in ("expected failure",):
                        status = "PASSED"
                    last_id = None
            if f is None:
                continue
            if f != cur:
                finish(cur, time.time())
                cur, cur_t = f, time.time()
            seen.add(f)
            if status in ("PASSED", "XFAIL"):
                g.counts["passed"] += 1
            elif status in ("SKIPPED",):
                g.counts["skipped"] += 1
            else:
                g.counts["failed"] += 1
                g.failures.append(f"{f}::{test}")
        proc.stdout.close()
        g.rc = proc.wait()
    finish(cur, time.time())
    counted = sum(g.counts.values())
    # A result line this reader did not see must never pass quietly. More lines than tests is allowed: Python 3.12
    # prints extra result lines (sub-tests) that 3.9 does not, and every one of them is still read as pass or fail.
    if ran is not None and counted < ran:
        g.failures.append(f"{g.name}::(unittest ran {ran} tests but {counted} results were read; see {g.logfile})")
        g.counts["failed"] += 1
    for f in g.files:                                      # a file that never reported (it crashed on import or the child died)
        if f not in seen:
            g.failures.append(f"{f}::(no test of this file reported; see {g.logfile})")
            g.counts["failed"] += 1
            g.per_file.setdefault(f, 0.0)
            done_files.append(f)
            progress(f"[{g.name}] {len(done_files):>3}/{total} {f} NO RESULT")
    if g.rc not in (0, None) and not g.failures:
        g.failures.append(f"{g.name}::(exit status {g.rc} with no failing test; see {g.logfile})")
        g.counts["failed"] += 1


# ------------------------------------------------------------------ main
def pick_runner(want):
    if want:
        return want
    try:
        import pytest  # noqa: F401
        return "pytest"
    except ImportError:
        return "unittest"


def select(args, files):
    if args.only:
        out = []
        for f in files:
            if any(o in f or o in ("tests/" + f) or Path(o).name == f for o in args.only):
                out.append(f)
        return out
    if args.changed is not None:
        return changed_tests(args.changed, files)
    return list(files)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run the HypnoMix tests in parallel.", formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("How it works.")[0].split("\n", 1)[1])
    ap.add_argument("--jobs", type=int, default=max(1, min(8, (os.cpu_count() or 4) - 2)), help="parallel groups")
    ap.add_argument("--only", nargs="+", metavar="SUBSTRING|PATH", help="only the test files whose name holds one of these")
    ap.add_argument("--changed", nargs="?", const=DEFAULT_BASE, metavar="BASE",
                    help=f"only the tests the changes against BASE can touch (default {DEFAULT_BASE})")
    ap.add_argument("--serial", nargs="+", default=[], metavar="FILE", help="more test files to run one at a time, this run only")
    ap.add_argument("--record", action="store_true", help="write tests/.durations.json from this run")
    ap.add_argument("--runner", choices=("unittest", "pytest"), help="default: pytest when installed, else unittest")
    ap.add_argument("--shard", metavar="i/n", help="run slice i of n of the files (for CI)")
    ap.add_argument("--list", action="store_true", help="print the groups and stop")
    args = ap.parse_args(argv)

    runner = pick_runner(args.runner)
    files = all_test_files()
    durations = load_durations()
    w = weights(files, durations)
    files = select(args, files)
    if args.shard:
        files = shard_of(files, args.shard, w)
    if not files:
        # --changed and --shard can legitimately select nothing (no test touched the change; an empty
        # shard). An explicit --only that matched nothing is a typo, and exiting 0 on it lets a mistyped
        # pattern pass as a green run, so that one case is an error.
        if args.only and not args.shard:
            log(f"fasttest: --only matched no test files: {' '.join(args.only)}")
            return 1
        log("fasttest: no test files selected")
        return 0
    extra_serial = {Path(s).name for s in args.serial}
    serial = [f for f in files if f in SERIAL or f in extra_serial]
    parallel = [f for f in files if f not in serial]
    groups = [Group(f"g{i + 1}", fs) for i, fs in enumerate(deal(parallel, min(args.jobs, len(parallel)) if parallel else 1, w))] if parallel else []
    if args.list:
        for g in groups:
            log(f"{g.name}: {sum(w[f] for f in g.files):.0f}s  {len(g.files)} files")
        log(f"serial: {len(serial)} files " + " ".join(serial))
        return 0

    scratch_root = Path(tempfile.mkdtemp(prefix="hypnomix-fasttest-"))
    try:
        import hypnomix.core.numbacache as NC
        tag = NC.tag()
    except Exception:
        tag = "py%d%d" % sys.version_info[:2]
    numba_dir = Path(tempfile.gettempdir()) / "hypnomix-fasttest-numba" / tag
    numba_dir.mkdir(parents=True, exist_ok=True)
    (numba_dir.parent / "matplotlib").mkdir(exist_ok=True)       # matplotlib's font cache: built once, not once per scratch home

    try:
        load = os.getloadavg()[0]
    except (AttributeError, OSError):
        load = float("nan")
    log(f"fasttest: {len(files)} files, {len(groups)} parallel groups + {len(serial)} serial, runner {runner}, "
        f"load {load:.1f} at start, scratch {scratch_root}")
    total, done_files, lock = len(files), [], threading.Lock()

    def progress(msg):
        with lock:
            log(msg)

    started = time.time()
    threads = [threading.Thread(target=run_group, args=(g, runner, scratch_root, numba_dir, progress, total, done_files)) for g in groups]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ser = Group("serial", serial)
    all_groups = list(groups)
    for i, f in enumerate(serial):                          # one file at a time, each in a fresh scratch home
        one = Group(f"serial{i + 1}", [f])
        run_group(one, runner, scratch_root, numba_dir, progress, total, done_files)
        all_groups.append(one)
    wall = time.time() - started
    del ser

    # ---- summary
    passed = sum(g.counts["passed"] for g in all_groups)
    skipped = sum(g.counts["skipped"] for g in all_groups)
    failures = [x for g in all_groups for x in g.failures]
    per_file = {f: s for g in all_groups for f, s in g.per_file.items()}
    log("")
    log("=" * 70)
    for g in all_groups:
        if g.failures and g.logfile and g.logfile.exists():
            log(f"--- failure output of {g.name} ({g.logfile}) ---")
            text = g.logfile.read_text(encoding="utf-8", errors="replace")
            i = text.find("= FAILURES =")
            if i < 0:
                i = text.find("ERROR: ")
            log(text[i:][:20000] if i >= 0 else text[-6000:])
    log("slowest files:")
    for f, s in sorted(per_file.items(), key=lambda kv: -kv[1])[:15]:
        log(f"  {s:7.1f}s  {f}")
    try:
        load_end = os.getloadavg()[0]
    except (AttributeError, OSError):
        load_end = float("nan")
    log(f"\nfasttest: {passed} passed, {len(failures)} failed, {skipped} skipped, {len(per_file)} files, "
        f"{len(groups)} parallel groups + {len(serial)} serial files, wall {wall:.0f}s, load {load:.1f} -> {load_end:.1f}")
    if failures:
        log("FAILED:")
        for x in failures:
            log("  " + x)
    if args.record and not failures:
        merged = dict(durations)
        merged.update({f: round(s, 1) for f, s in per_file.items()})
        merged = {k: v for k, v in merged.items() if (TESTS / k).exists()}
        DURATIONS.write_text(json.dumps(dict(sorted(merged.items())), indent=0) + "\n", encoding="utf-8")
        log(f"recorded {len(per_file)} durations in {DURATIONS.relative_to(REPO)}")
    elif args.record:
        log("not recording: a test failed")
    if not failures:
        shutil.rmtree(scratch_root, ignore_errors=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
