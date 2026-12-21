#!/usr/bin/env python3
"""The groups of the CI browser job (ui-browser-geometry in .github/workflows/tests.yml): read them, time them, rebalance.

    python tools/browser_groups.py                    each group's estimated minutes, from tests/.browser_durations.json
    python tools/browser_groups.py --from-run RUN     read the per-file seconds a finished run printed (needs `gh`), show
                                                      each group's real minutes, and with --write save them as the new
                                                      tests/.browser_durations.json
    python tools/browser_groups.py --suggest 7 4      deal the files into 7 Mac and 4 Windows groups of about equal time
                                                      and print them as the job's matrix (paste it into tests.yml)

Why: the slowest group decides how long a whole run takes (and GitHub gives this account five Mac runners at a time,
shared by every Mac job of every workflow), so the groups should take about the same time. pytest's quiet output names
no file, so each group prints "HX_FILE_SECONDS {...}" at its end (tests/_browserjob.py, loaded with -p): the seconds of
each file in that group. A file in that test's SPLITS_BY_ENGINE can be split by engine: a group with `engines: webkit`
runs only WebKit for it, and another group must run the rest (tests/test_ci_browser_job_coverage.py checks that every
system runs every file, and every engine of it, exactly once).

The durations file (made by --from-RUN --write; without it every file counts the same): {"macos-15": {"test_x.py": seconds, "test_y.py@webkit": seconds, ...}, "windows-latest": {...}}.
A key with "@engine" is that engine alone; a key without one is the file with the system's own engines.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
# Importing the tests package gives the process a scratch HOME (tests/__init__.py), and `gh` then finds no login
# ("gh auth login", exit 4). Keep the environment from before that import for the `gh` calls.
_ENV = dict(os.environ)
from tests.test_ci_browser_job_coverage import OS_ENGINES, job_groups, splits_by_engine  # noqa: E402  (one parser for both)

TESTS = REPO / "tests"
DURATIONS = TESTS / ".browser_durations.json"
SETUP_S = 45          # a group's own start (checkout, uv, Playwright from the cache) before its first test: v2.1.1 logs


def units(groups):
    """{os: [(unit, group)]}: a unit is "test_x.py", "test_x.py@webkit" (a file that one group runs one engine of) or
    "test_x.py::GROUP" (the tests of a file that one group lists one by one)."""
    out = {}
    for g in groups:
        for f in g["files"]:
            if "::" in f:
                unit = f"{f.split('::')[0]}::{g['group']}"
                if (unit, g["group"]) not in out.get(g["os"], []):
                    out.setdefault(g["os"], []).append((unit, g["group"]))
            elif g["engines"] and splits_by_engine(f) and tuple(g["engines"]) != OS_ENGINES.get(g["os"]):
                out.setdefault(g["os"], []).extend((f"{f}@{e}", g["group"]) for e in g["engines"])
            else:
                out.setdefault(g["os"], []).append((f, g["group"]))
    return out


def seconds(unit, table):
    """A unit's seconds from a durations table: exact, else its file's whole time split by engine, else the median."""
    if unit in table:
        return table[unit]
    f, _, eng = unit.partition("@")
    if eng and f in table:
        return table[f] / 2                                       # a file's engines take about the same time each
    if not eng and "::" not in f:
        parts = [v for k, v in table.items() if k.startswith((f + "@", f + "::"))]
        if parts:
            return sum(parts)
    vals = sorted(v for k, v in table.items() if "@" not in k) or [30.0]
    return vals[len(vals) // 2]


def estimate(groups, durations):
    """[(os, group, minutes, files)] with each group's estimated minutes (its own start included)."""
    rows = []
    per = units(groups)
    for g in groups:
        table = durations.get(g["os"], {})
        s = sum(seconds(u, table) for u, grp in per.get(g["os"], []) if grp == g["group"])
        rows.append((g["os"], g["group"], (s + SETUP_S) / 60, len(g["files"])))
    return rows


def _gh(*args):
    run = lambda a: subprocess.run(["gh", *a], capture_output=True, text=True, encoding="utf-8", errors="replace", env=_ENV)
    r = run(args)
    if r.returncode and "--allow-escape-sequences" in (r.stderr or "") and args[:1] == ("api",):
        # newer gh refuses to print a job log holding terminal colour codes unless asked; the log lines are only parsed
        r = run(("api", "--allow-escape-sequences", *args[1:]))
    if r.returncode:
        raise subprocess.CalledProcessError(r.returncode, ["gh", *args], r.stdout, r.stderr)
    return r.stdout


def from_run(run, repo):
    """{os: {unit: seconds}} and [(os, group, minutes)] from a finished run's browser job logs."""
    jobs = json.loads(_gh("api", f"repos/{repo}/actions/runs/{run}/jobs?per_page=100"))["jobs"]
    groups = {(g["os"], g["group"]): g for g in job_groups()}
    durations, real = {}, []
    for j in jobs:
        m = re.fullmatch(r"ui-browser-geometry \(([\w.-]+), ([\w.-]+)\)", j["name"])
        if not m or j.get("conclusion") not in ("success", "failure"):
            continue
        os_, group = m.groups()
        log = _gh("api", f"repos/{repo}/actions/jobs/{j['id']}/logs")
        hit = re.findall(r"HX_FILE_SECONDS (\{.*\})", log)
        if not hit:
            print(f"{os_}/{group}: no HX_FILE_SECONDS line (a run from before tests/_browserjob.py printed it)", file=sys.stderr)
            continue
        g = groups.get((os_, group))
        narrowed = g and g["engines"] and tuple(g["engines"]) != OS_ENGINES.get(os_)
        by_test = {x.split("::")[0] for x in (g["files"] if g else []) if "::" in x}
        for path, s in json.loads(hit[-1]).items():
            f = Path(path).name
            if f in by_test:
                key = f"{f}::{group}"
            elif narrowed and len(g["engines"]) == 1 and splits_by_engine(f):
                key = f"{f}@{g['engines'][0]}"
            else:
                key = f
            durations.setdefault(os_, {})[key] = s
        from datetime import datetime
        t0 = datetime.fromisoformat(j["started_at"].replace("Z", "+00:00"))
        t1 = datetime.fromisoformat(j["completed_at"].replace("Z", "+00:00"))
        real.append((os_, group, (t1 - t0).total_seconds() / 60))
    return durations, real


def suggest(n_by_os, durations):
    """Deal each system's units into n groups, longest first into the lightest group (as tools/fasttest.py does). The
    heavy files that read HX_UI_ENGINES are split by engine first, so no single file holds a group up."""
    groups = []
    current = job_groups()
    for os_, n in n_by_os.items():
        table = durations.get(os_, {})
        files = sorted({f.split("::")[0] for g in current if g["os"] == os_ for f in g["files"]})
        engines = OS_ENGINES[os_]
        work = []
        target = sum(seconds(f, table) for f in files) / max(1, n)
        for f in files:
            whole = seconds(f, table)
            if len(engines) > 1 and splits_by_engine(f) and whole > target / 2:
                work += [(seconds(f"{f}@{e}", table), f, (e,)) for e in engines]
            else:
                work.append((whole, f, None))
        bins = [[0.0, []] for _ in range(n)]
        for s, f, eng in sorted(work, key=lambda w: (-w[0], w[1])):
            b = min(bins, key=lambda b: b[0])
            b[0] += s
            b[1].append((f, eng))
        for i, (s, items) in enumerate(bins, 1):
            by_eng = {}
            for f, eng in items:
                by_eng.setdefault(eng, []).append(f)
            for k, (eng, fs) in enumerate(sorted(by_eng.items(), key=lambda kv: str(kv[0]))):
                name = f"{'mac' if os_.startswith('mac') else 'win'}{i}" + (f"{'abc'[k]}" if len(by_eng) > 1 else "")
                groups.append({"os": os_, "group": name, "engines": eng, "files": sorted(fs), "est": s / 60})
    return groups


def as_yaml(groups):
    out = []
    for g in groups:
        out.append(f"          - os: {g['os']}")
        out.append(f"            group: {g['group']}")
        if g["engines"]:
            out.append(f"            engines: {','.join(g['engines'])}")
        out.append("            files: >-")
        out += [f"              tests/{f}" for f in g["files"]]
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--from-run", metavar="RUN_ID", help="read per-file seconds from this tests run's browser jobs")
    ap.add_argument("--repo", default="drtranceypants/hypnomix")
    ap.add_argument("--write", action="store_true", help="with --from-run: save them in tests/.browser_durations.json")
    ap.add_argument("--suggest", nargs=2, type=int, metavar=("MAC", "WINDOWS"), help="deal into this many groups")
    a = ap.parse_args(argv)
    durations = json.loads(DURATIONS.read_text(encoding="utf-8")) if DURATIONS.is_file() else {}
    groups = job_groups()
    if a.from_run:
        fresh, real = from_run(a.from_run, a.repo)
        for os_, group, mins in sorted(real):
            print(f"{os_:15} {group:22} {mins:5.1f} min (the job, start to end)")
        for os_, table in fresh.items():
            durations.setdefault(os_, {}).update(table)
        if a.write and fresh:
            DURATIONS.write_text(json.dumps(durations, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            print(f"wrote {DURATIONS.relative_to(REPO)}")
    if a.suggest:
        if not durations:
            print("--suggest needs per-file seconds: run --from-run RUN_ID --write first", file=sys.stderr)
            return 2
        new = suggest({"macos-15": a.suggest[0], "windows-latest": a.suggest[1]}, durations)
        for g in new:
            print(f"# {g['os']} {g['group']}: about {g['est'] + SETUP_S / 60:.1f} min", file=sys.stderr)
        print(as_yaml(new))
        return 0
    if not durations:
        for g in groups:
            tests = sum("::" in f for f in g["files"])
            print(f"{g['os']:15} {g['group']:22} " + (f"{tests:2d} tests" if tests else f"{len(g['files']):2d} files")
                  + (f"  engines {','.join(g['engines'])}" if g["engines"] else ""))
        print(f"no per-file seconds yet ({DURATIONS.relative_to(REPO)}): after a run whose browser jobs printed HX_FILE_SECONDS, "
              "run `python tools/browser_groups.py --from-run RUN_ID --write`")
        return 0
    rows = estimate(groups, durations)
    for os_, group, mins, n in rows:
        print(f"{os_:15} {group:22} {mins:5.1f} min  {n:2d} files")
    for os_ in OS_ENGINES:
        mine = [r[2] for r in rows if r[0] == os_]
        if mine:
            print(f"{os_}: {len(mine)} groups, slowest {max(mine):.1f} min, {sum(mine):.0f} runner-minutes in all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
