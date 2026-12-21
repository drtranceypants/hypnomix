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
    python tools/fasttest.py --shuffle 1234       files dealt into groups in a random order fixed by the seed (catches order coupling)
    python tools/fasttest.py --file-timeout 120   stop a test file that runs longer than 120 s (default 300; 420 on Windows), and go on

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

WINDOWS. Twice in the 2.0.6 CI a Windows child died with an access violation (exit 3221225477, 0xC0000005) inside numba's
gufunc.py, while test_tempo.py's CLI runs tracked beats (librosa) in three parallel groups at once. On Windows each group
therefore gets its OWN numba cache folder (one per group slot, g1, g2, ..., kept between runs; a group's re-runs and the
serial files run one at a time and use their slot's folder), so two processes never compile into the same cache files, and
numba, OpenMP, OpenBLAS and MKL each use one thread (unless you set NUMBA_NUM_THREADS, OMP_NUM_THREADS, ... yourself), so
three groups do not each start a thread pool per core. Windows runners are also slower: a file may run 420 s there
(300 s elsewhere) before --file-timeout stops it.

CRASH FORENSICS. Every child runs with PYTHONFAULTHANDLER=1 (a segfault or abort prints every thread's Python stack) and
unbuffered output. When a group's child dies before its summary (a native crash, an abort, os._exit, or a file stopped by
--file-timeout), the reader names the file whose test was running ("group g2 DIED (exit 139) while running test_x.py;
re-running 17 remaining files"), fails that one file only, and runs the files the child never reached in a fresh group,
so one crash can never hide the results of the files after it. A crash before any test started (while importing) is
found by halving the unreached files until the one that crashes is alone.

CRASH RETRY. A file whose child died of a NATIVE crash in the middle of its tests (a segfault or bus error on macOS, an
access violation 0xC0000005 on Windows) is run once more, alone, in a fresh child. The CI crashes of this kind were inside
numba's compiled code (librosa's localmax during estimate_tuning, Mac 3.12, twice on 2026-12-20; Windows 3.12 in gufunc
code three times in the nightly shuffle) and the same files passed when run again. When the second run passes, the run
passes, and a CRASH RETRY line says which file crashed and how (a ::warning:: on GitHub Actions, so it shows on the run's
page). When it crashes or fails again, that fails the run as before. Never retried: a test failure, a timeout, an abort,
an exit status a test chose, a crash between files or while importing; and at most MAX_CRASH_RETRIES files per run.

The exit status is 0 only when every test passed.
"""
import argparse
import collections
import json
import os
import re
import random
import shutil
import signal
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
WINDOWS = sys.platform == "win32"
# Thread pools that each parallel group would otherwise size to every core (set only when not set already, on Windows).
ONE_THREAD = ("NUMBA_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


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


def shuffled(files, seed):
    """The files in a random order that the seed fixes (test_00_isolation stays first: it checks the isolation itself)."""
    first = [f for f in files if f.startswith("test_00")]
    rest = sorted(f for f in files if not f.startswith("test_00"))
    random.Random(seed).shuffle(rest)
    return first + rest


def shuffled_deal(files, n, seed):
    """--shuffle: files dealt round-robin into n groups from a seeded random order, kept in that order inside each group,
    so a different seed puts different files side by side in one process, in a different order."""
    order = shuffled(files, seed)
    first = [f for f in order if f.startswith("test_00")]
    rest = [f for f in order if not f.startswith("test_00")]
    bins = [list(first) for _ in range(max(1, min(n, len(rest))))]
    for i, f in enumerate(rest):
        bins[i % len(bins)].append(f)
    return [b for b in bins if b]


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
        self.reruns = []            # the fresh groups that ran this group's files after it died (crash forensics)
        self.died = None            # (exit status, the file it was running or None) when the child died mid-run
        self.file_counts = {}       # file -> passed + skipped results read for it (taken back when the file is retried)
        self.crash_retry = None     # (file, how it crashed) when this group is a CRASH RETRY of one file
        self.retried = []           # (file, how, passed again) for the files this group's crash sent round once more

    def tree(self):
        """This group and every re-run group under it."""
        out = [self]
        for r in self.reruns:
            out += r.tree()
        return out


def group_numba_dir(numba_dir, name, windows=WINDOWS):
    """The numba cache folder a group's children use. Shared by every group except on Windows, where each group slot
    (g1, g2, ..., serial) has its own: a re-run group ("g2r1") runs after its group died, never beside it, so it uses
    that group's folder, and the serial files run one at a time, so they share one."""
    if not windows:
        return numba_dir
    m = re.match(r"(g\d+|serial)", name or "")
    return numba_dir / "groups" / (m.group(1) if m else re.sub(r"[^\w-]", "_", name or "g"))


def child_env(scratch, numba_dir, mpl_dir, windows=WINDOWS):
    env = dict(os.environ)
    for k in ("HYPNOMIX_TESTS_ROOT", "HYPNOMIX_USER_HOME", "HYPNOMIX_OUT"):
        env.pop(k, None)
    home = scratch / "home"
    for d in (home, scratch / "hm", scratch / "app", scratch / "tmp"):
        d.mkdir(parents=True, exist_ok=True)
    env.update(HOME=str(home), USERPROFILE=str(home), HYPNOMIX_HOME=str(scratch / "hm"),
               HYPNOMIX_APP_HOME=str(scratch / "app"), TMPDIR=str(scratch / "tmp"), TEMP=str(scratch / "tmp"),
               TMP=str(scratch / "tmp"), NUMBA_CACHE_DIR=str(numba_dir), MPLCONFIGDIR=str(mpl_dir), HYPNOMIX_DISKCARE="off", CI="true",
               PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONPATH=str(REPO) + os.pathsep + env.get("PYTHONPATH", ""),
               # a native crash (segfault, abort) prints every thread's Python stack instead of nothing, and nothing the
               # child printed before it died is lost in a buffer: the log then names the test that was running
               PYTHONFAULTHANDLER="1", PYTHONUNBUFFERED="1")
    if windows:
        # several groups each compiling and running numba/OpenMP code with a thread per core is where the Windows
        # access violations (0xC0000005 in numba's gufunc.py) came from: one thread each, unless the caller chose
        for k in ONE_THREAD:
            if not env.get(k):
                env[k] = "1"
    return env


def command(runner, files):
    if runner == "pytest":
        return [sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider", "--tb=short", "-rfE", "--color=no",
                *["tests/" + f for f in files]]
    return [sys.executable, "-u", "-m", "unittest", "-v", *["tests." + f[:-3] for f in files]]


# what the runner prints as a test STARTS (before its result): the file a dead or hung child was running
PYTEST_START = re.compile(r"^(tests/test_\w+\.py)::\S")
PYTEST_DONE = re.compile(r"^=+ .*\b(?:passed|failed|error|errors|skipped|deselected|no tests ran)\b.* in [\d.]+s")
# --file-timeout: seconds one test file may run before the child is stopped. Windows runners are slower: test_create_fx.py
# took 295.9 s of the 300 there in the 2.0.6 CI while passing, so Windows gets more room.
FILE_TIMEOUT = 420.0 if WINDOWS else 300.0
# Files that are long by design (thousands of real requests): their own limit, never lower than --file-timeout.
# The API fuzz takes ~85 s on a macOS runner and over 300 s on a Windows one.
FILE_TIMEOUT_AT_LEAST = {"test_api_fuzz_and_auth_v170.py": 900.0}
MAX_RERUN_DEPTH = 12          # crash forensics never re-runs deeper than this (each level removes a file or halves the set)
MAX_CRASH_RETRIES = 2         # files per run that a native crash may send round once more (CRASH RETRY in the docstring)
# exit statuses of a native crash: killed by SIGSEGV / SIGBUS / SIGILL (POSIX gives -signal), or a Windows access violation
NATIVE_CRASH_SIGNALS = tuple(getattr(signal, n) for n in ("SIGSEGV", "SIGBUS", "SIGILL") if hasattr(signal, n))
WINDOWS_ACCESS_VIOLATION = 0xC0000005


def native_crash(rc):
    """How a child exit status reads when it is a native crash ("SIGSEGV", "access violation 0xC0000005"), else None."""
    if rc is None:
        return None
    if rc < 0 and -rc in NATIVE_CRASH_SIGNALS:
        return signal.Signals(-rc).name
    if rc == WINDOWS_ACCESS_VIOLATION or rc == WINDOWS_ACCESS_VIOLATION - (1 << 32):
        return "access violation 0xC0000005"
    return None


def run_group(g, runner, scratch_root, numba_dir, progress, total, done_files, file_timeout=FILE_TIMEOUT, depth=0):
    """run_group_inner, but a crash of this reader is a failure in the summary, never a silent pass."""
    try:
        run_group_inner(g, runner, scratch_root, numba_dir, progress, total, done_files, file_timeout, depth)
    except Exception as e:                                  # noqa: BLE001
        import traceback
        g.failures.append(f"{g.name}::(fasttest itself failed: {e!r}) " + traceback.format_exc().replace("\n", " | "))
        g.counts["failed"] += 1


def _stop(proc):
    """Stop a hung child: SIGABRT first where there is one, so faulthandler prints every thread's stack, then kill."""
    try:
        if hasattr(signal, "SIGABRT") and os.name != "nt":
            proc.send_signal(signal.SIGABRT)
            try:
                proc.wait(timeout=10)
                return
            except subprocess.TimeoutExpired:
                pass
        proc.kill()
    except OSError:
        pass


def _fatal_excerpt(text, limit=14):
    """The faulthandler report in a log, if there is one: the lines from 'Fatal Python error' (or 'Thread 0x') on."""
    i = max(text.rfind("Fatal Python error"), -1)
    if i < 0:
        i = text.find("Thread 0x")
    if i < 0:
        i = text.find("Current thread 0x")
    if i < 0:
        return ""
    lines = text[i:].splitlines()[:limit]
    return " | ".join(l.strip() for l in lines if l.strip())


RETRY_LOCK = threading.Lock()
CRASH_RETRIED = []            # the files this run has sent round once more (at most MAX_CRASH_RETRIES)


def crash_retry_line(group, f, how):
    line = (f"CRASH RETRY: {f} crashed in group {group} ({how}) and passed when run again on its own. It counts as "
            f"passed; a second crash would have failed the run. A crash that comes back is a bug to find.")
    if os.environ.get("GITHUB_ACTIONS") == "true":
        line += f"\n::warning title=Native crash, passed on retry::{f} crashed ({how}) and passed when run again on its own"
    return line


def handle_death(g, runner, scratch_root, numba_dir, progress, total, done_files, file_timeout, depth, state, unseen):
    """The child died before its summary. Name the file it was running, fail ONLY that file, and run the files it never
    reached in a fresh group, so one crash can never hide the results of the files after it. When the child died before
    any test had started (a crash while importing), halve the unreached files until the one that crashes is alone."""
    why = f"TIMED OUT after {file_timeout:.0f}s" if state["timed_out"] else f"DIED (exit {g.rc})"
    dead = state["timed_out"] or (state["started"] if state["open"] else None)
    excerpt = _fatal_excerpt(g.logfile.read_text(encoding="utf-8", errors="replace"))
    tail = (" " + excerpt) if excerpt else ""
    g.died = (g.rc, dead)

    def fail(f, what):
        g.failures.append(f"{f}::(group {g.name} {why} {what}; see {g.logfile}){tail}")
        g.counts["failed"] += 1
        g.per_file.setdefault(f, 0.0)
        if f not in done_files:
            done_files.append(f)

    how = None if state["timed_out"] else native_crash(g.rc)
    retry = None
    if dead and how and g.crash_retry is None:
        with RETRY_LOCK:
            if len(CRASH_RETRIED) < MAX_CRASH_RETRIES and dead not in CRASH_RETRIED:
                CRASH_RETRIED.append(dead)
                retry = dead
    if dead:
        rest = [f for f in unseen if f != dead]
        progress(f"group {g.name} {why} while running {dead}; re-running {len(rest)} remaining files"
                 + (f" and {dead} once more on its own ({how}: CRASH RETRY)" if retry else "")
                 + (f"\n    {excerpt}" if excerpt else ""))
        if retry:
            # its results so far are taken back: the retry counts them again (or fails)
            for k, n in g.file_counts.pop(dead, {}).items():
                g.counts[k] -= n
            g.per_file.setdefault(dead, 0.0)
        else:
            fail(dead, "while running this file")
        subsets = [rest] if rest else []
    elif len(unseen) == 1:
        progress(f"group {g.name} {why} while starting {unseen[0]}" + (f"\n    {excerpt}" if excerpt else ""))
        fail(unseen[0], "while importing or starting this file")
        subsets = []
    elif not unseen:
        last = state["started"] or g.name
        progress(f"group {g.name} {why} after the last test of {last} (in its clean-up)" + (f"\n    {excerpt}" if excerpt else ""))
        fail(last, "after this file's last test, in its clean-up")
        subsets = []
    else:
        progress(f"group {g.name} {why} between files ({len(unseen)} not reached); re-running them in halves to find it"
                 + (f"\n    {excerpt}" if excerpt else ""))
        half = (len(unseen) + 1) // 2
        subsets = [unseen[:half], unseen[half:]]
    if depth >= MAX_RERUN_DEPTH and subsets:
        for f in (x for sub in subsets for x in sub):
            fail(f, "and crash forensics reached its depth limit: not re-run")
        subsets = []
    for i, files in enumerate(subsets):
        r = Group(f"{g.name}r{i + 1}" if len(subsets) > 1 else f"{g.name}r", files)
        g.reruns.append(r)
        run_group(r, runner, scratch_root, numba_dir, progress, total, done_files, file_timeout, depth + 1)
    if retry:
        c = Group(f"{g.name}c", [retry])
        c.crash_retry = (retry, how)
        g.reruns.append(c)
        if retry in done_files:
            done_files.remove(retry)
        run_group(c, runner, scratch_root, numba_dir, progress, total, done_files, file_timeout, depth + 1)
        again = not c.failures and not c.died
        g.retried.append((retry, how, again))
        if again:
            progress(crash_retry_line(g.name, retry, how))
        else:
            progress(f"CRASH RETRY: {retry} crashed in group {g.name} ({how}) and did not pass when run again on its "
                     f"own (group {c.name}): that fails the run")
    if not dead and len(subsets) == 2 and not any(r.died for r in g.reruns):
        # the halves both ran to the end: the crash came from the files together (or from the clean-up after the last test)
        last = state["started"] or g.name
        fail(last, "after this file's last test, and the files it had not reached pass on their own")


def run_group_inner(g, runner, scratch_root, numba_dir, progress, total, done_files, file_timeout=FILE_TIMEOUT, depth=0):
    scratch = scratch_root / g.name
    scratch.mkdir(parents=True, exist_ok=True)
    own_numba = group_numba_dir(numba_dir, g.name)
    own_numba.mkdir(parents=True, exist_ok=True)
    env = child_env(scratch, own_numba, numba_dir.parent / "matplotlib")
    g.logfile = scratch / "output.log"
    t0 = time.time()
    cur, cur_t = None, t0
    seen = set()
    ran = None                     # unittest's own count ("Ran N tests"), to compare with the results this reader found
    summary = False                # the runner printed its closing summary: it was not killed mid-run
    state = {"started": None, "started_t": t0, "timed_out": None, "open": False}

    def finish(f, now):
        nonlocal cur
        if f is None or f in g.per_file:
            return
        g.per_file[f] = now - cur_t
        done_files.append(f)
        bad = [x for x in g.failures if x.startswith(f + "::")]
        progress(f"[{g.name}] {len(done_files):>3}/{total} {f} {g.per_file[f]:.1f}s {'FAILED ' + str(len(bad)) if bad else 'ok'}")

    def note_start(text):
        """A test of a file began (its name printed before its result): the file the child is running now."""
        f = None
        if runner == "pytest":
            m = PYTEST_START.match(text)
            if m:
                f = m.group(1)[6:]
        else:
            mi = UNIT_ID.search(text)
            if mi:
                f = mi.group(1).split(".")[1] + ".py"
        if f:
            state["open"] = True
            if f != state["started"]:
                state["started"], state["started_t"] = f, time.time()

    with open(g.logfile, "w", encoding="utf-8", errors="replace") as out:
        proc = subprocess.Popen(command(runner, g.files), cwd=str(REPO), env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
        done = threading.Event()

        def watchdog():
            while not done.wait(1.0):
                f = state["started"]
                limit = max(file_timeout, FILE_TIMEOUT_AT_LEAST.get(f or "", 0.0)) if file_timeout else 0
                if f and limit and time.time() - state["started_t"] > limit and state["timed_out"] is None:
                    state["timed_out"] = f
                    progress(f"[{g.name}] {f} still running after {limit:.0f}s (--file-timeout): stopping the group")
                    _stop(proc)
                    return

        wd = threading.Thread(target=watchdog, daemon=True)
        wd.start()
        last_id = None
        buf = b""
        fd = proc.stdout.fileno()
        while True:
            chunk = os.read(fd, 65536)
            eof = not chunk
            buf += chunk
            parts = buf.split(b"\n")
            buf = b"" if eof else parts.pop()
            if eof and parts and parts[-1] == b"":
                parts.pop()
            for raw in parts:
                line = raw.decode("utf-8", errors="replace").rstrip("\r") + "\n"
                out.write(line)
                note_start(line)
                f = status = test = None
                if runner == "pytest":
                    if PYTEST_DONE.match(line):
                        summary = True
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
                        summary = True
                    mu = UNIT_RESULT.search(line) if last_id else None
                    if mu and last_id:
                        f, test = last_id.split(".")[1] + ".py", last_id
                        status = {"ok": "PASSED", "FAIL": "FAILED", "ERROR": "ERROR"}.get(mu.group(1), "SKIPPED")
                        if mu.group(1) in ("expected failure",):
                            status = "PASSED"
                        last_id = None
                if f is None:
                    continue
                state["open"] = False
                if f != cur:
                    finish(cur, time.time())
                    cur, cur_t = f, time.time()
                seen.add(f)
                if status in ("PASSED", "XFAIL"):
                    g.counts["passed"] += 1
                    g.file_counts.setdefault(f, collections.Counter())["passed"] += 1
                elif status in ("SKIPPED",):
                    g.counts["skipped"] += 1
                    g.file_counts.setdefault(f, collections.Counter())["skipped"] += 1
                else:
                    g.counts["failed"] += 1
                    g.failures.append(f"{f}::{test}")
            if buf:                                       # a test's name printed, its result not yet: it is running now
                note_start(buf.decode("utf-8", errors="replace"))
            if eof:
                break
        proc.stdout.close()
        g.rc = proc.wait()
        done.set()
    finish(cur, time.time())
    counted = sum(g.counts.values())
    # A result line this reader did not see must never pass quietly. More lines than tests is allowed: Python 3.12
    # prints extra result lines (sub-tests) that 3.9 does not, and every one of them is still read as pass or fail.
    if ran is not None and counted < ran:
        g.failures.append(f"{g.name}::(unittest ran {ran} tests but {counted} results were read; see {g.logfile})")
        g.counts["failed"] += 1
    if runner == "unittest" and ran == 0 and g.counts["skipped"] == 0:
        g.failures.append(f"{g.name}::(unittest ran 0 tests for {', '.join(g.files)}; see {g.logfile})")
        g.counts["failed"] += 1

    unseen = [f for f in g.files if f not in seen]
    # ---- crash forensics: the child died (segfault, abort, os._exit, a hang stopped by --file-timeout) before its summary
    if g.rc not in (0, None) and (not summary or state["timed_out"]):
        handle_death(g, runner, scratch_root, numba_dir, progress, total, done_files, file_timeout, depth, state, unseen)
        return

    for f in unseen:                                       # a file that never reported (it crashed on import or holds no test)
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
    ap.add_argument("--file-timeout", type=float, default=FILE_TIMEOUT, metavar="SECONDS",
                    help=f"stop a group whose current test file has run this long, fail that file, run the rest (default {FILE_TIMEOUT:.0f}; 0 = never)")
    ap.add_argument("--shuffle", type=int, metavar="SEED",
                    help="deal the files into groups in a random order made from SEED (the same SEED gives the same order): finds tests that pass only after another")
    args = ap.parse_args(argv)

    runner = pick_runner(args.runner)
    del CRASH_RETRIED[:]                                   # a new run: none retried yet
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
    if args.shuffle is not None:
        groups = [Group(f"g{i + 1}", fs) for i, fs in enumerate(shuffled_deal(parallel, min(args.jobs, len(parallel)), args.shuffle))] if parallel else []
        serial = shuffled(serial, args.shuffle)
    else:
        groups = [Group(f"g{i + 1}", fs) for i, fs in enumerate(deal(parallel, min(args.jobs, len(parallel)) if parallel else 1, w))] if parallel else []
    if args.list:
        for g in groups:
            log(f"{g.name}: {sum(w[f] for f in g.files):.0f}s  {len(g.files)} files")
        log(f"serial: {len(serial)} files " + " ".join(serial))
        if args.shuffle is not None:
            for g in groups:
                log(f"{g.name} order: " + " ".join(g.files))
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
        f"load {load:.1f} at start, scratch {scratch_root}"
        + (f", shuffle seed {args.shuffle} (rerun the same order: --shuffle {args.shuffle})" if args.shuffle is not None else ""))
    total, done_files, lock = len(files), [], threading.Lock()

    def progress(msg):
        with lock:
            log(msg)

    started = time.time()
    threads = [threading.Thread(target=run_group, args=(g, runner, scratch_root, numba_dir, progress, total, done_files, args.file_timeout))
               for g in groups]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ser = Group("serial", serial)
    all_groups = list(groups)
    for i, f in enumerate(serial):                          # one file at a time, each in a fresh scratch home
        one = Group(f"serial{i + 1}", [f])
        run_group(one, runner, scratch_root, numba_dir, progress, total, done_files, args.file_timeout)
        all_groups.append(one)
    wall = time.time() - started
    del ser
    deaths = [g for g in all_groups for g in g.tree() if g.died]
    all_groups = [x for g in all_groups for x in g.tree()]        # the re-run groups of a group that died count too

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
    if args.shard and per_file:
        # every file's seconds on this machine, one line: the CI shards print it so their real times can be read back
        # (tests/.durations.json holds laptop times, and the five slices are dealt from it)
        log("FASTTEST_FILE_SECONDS " + json.dumps({f: round(s, 1) for f, s in sorted(per_file.items())}))
    try:
        load_end = os.getloadavg()[0]
    except (AttributeError, OSError):
        load_end = float("nan")
    log(f"\nfasttest: {passed} passed, {len(failures)} failed, {skipped} skipped, {len(per_file)} files, "
        f"{len(groups)} parallel groups + {len(serial)} serial files, wall {wall:.0f}s, load {load:.1f} -> {load_end:.1f}"
        + (f", shuffle seed {args.shuffle}" if args.shuffle is not None else ""))
    for g in deaths:
        log(f"group {g.name} died (exit {g.died[0]}) while running {g.died[1] or 'no single test (see its re-runs)'}; "
            f"re-ran: {', '.join(r.name for r in g.reruns) or 'nothing left'}")
    for g in deaths:
        for f, how, again in g.retried:
            log(crash_retry_line(g.name, f, how) if again else
                f"CRASH RETRY: {f} crashed in group {g.name} ({how}) and failed again when run on its own")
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
