#!/usr/bin/env python3
"""Unified C test runner for the native plugins (stdlib only).

Compiles every C test of hypnobass, hypnoboard, hypnoharmony, hypnojam, hypnorack and
the-hypnotizer-daw into a per-run temp folder (plugintest-XXXX) with -std=c11 -Wall -Wextra -Werror and runs it.
A test passes when it compiles with no warnings and exits 0.

    python3 native/tools/plugintest.py              # everything (~2-5 min on an idle Mac)
    python3 native/tools/plugintest.py --fast       # skip the ~70 s HypnoBoard stress suites
    python3 native/tools/plugintest.py --json r.json
    python3 native/tools/plugintest.py -k hypnorack # only tests whose name contains "hypnorack"
    python3 native/tools/plugintest.py --list

Timing-sensitive tests (CPU budgets, instantiation bench) run alone after the parallel batch so
other tests don't skew them. The locked *_quality.c / *_blocks.c limits are run unchanged.
"""
import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

PLUGINS = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(tempfile.gettempdir()) / "plugintest"   # main() swaps in a per-run folder
CFLAGS = ["-std=c11", "-O2", "-Wall", "-Wextra", "-Werror"]
LIBS = ["-lm", "-lpthread"]


def clap_include():
    """CLAP headers: any plugin's fetched clap-src (all pinned to the same 1.2.11)."""
    for d in ("the-hypnotizer-daw", "hypnojam", "hypnobass", "hypnorack", "hypnoharmony", "hypnoboard",
              "ableton-sampler", "hypnodrumgate", "hypnoshimmer"):
        inc = PLUGINS / d / "build" / "_deps" / "clap-src" / "include"
        if (inc / "clap" / "clap.h").exists():
            return inc
    for inc in (pathlib.Path("/opt/homebrew/include"), pathlib.Path("/usr/local/include")):
        if (inc / "clap" / "clap.h").exists():
            return inc
    return None


def T(plugin, src, name=None, defines=(), extra_inc=(), opt=None, slow=False, serial=False, args=()):
    stem = pathlib.Path(src).stem
    return {
        "name": name or f"{plugin}/{stem}", "plugin": plugin, "src": src, "defines": list(defines),
        "extra_inc": list(extra_inc), "opt": opt, "slow": slow, "serial": serial, "args": list(args),
    }


TESTS = [
    # HypnoBass (synth core + CLAP state handoff + shared-table instantiation bench)
    T("hypnobass", "tests/test_hypnobass_quality.c"),
    T("hypnobass", "tests/test_hypnobass_dsp.c"),
    T("hypnobass", "tests/test_hypnobass_clap.c"),
    T("hypnobass", "tests/test_hypnobass_robust.c"),
    T("hypnobass", "tests/test_hypnobass_audit.c"),
    T("hypnobass", "tests/bench_hypnobass_instantiate.c", serial=True),
    # HypnoBoard (pedalboard); dsp + blocks are the ~70 s stress suites skipped by --fast
    T("hypnoboard", "tests/test_hb_dsp.c", extra_inc=["tests"], opt="-O3", slow=True),
    T("hypnoboard", "tests/test_hb_blocks.c", extra_inc=["tests"], opt="-O3", slow=True),
    T("hypnoboard", "tests/test_hb_midi_cc.c", extra_inc=["tests"]),
    T("hypnoboard", "tests/test_hb_clap_fuzz.c"),
    T("hypnoboard", "tests/test_hb_latency_perf.c", extra_inc=["tests"], opt="-O3", serial=True),
    # HypnoHarmony
    T("hypnoharmony", "tests/test_hh_dsp.c"),
    T("hypnoharmony", "tests/test_hh_blocks.c"),
    T("hypnoharmony", "tests/test_hh_quality.c"),
    T("hypnoharmony", "tests/test_hh_arranger.c"),
    T("hypnoharmony", "tests/test_hh_clap.c"),
    T("hypnoharmony", "tests/test_hh_midi_mono.c"),
    T("hypnoharmony", "tests/test_hh_robust.c"),
    T("hypnoharmony", "tests/test_hh_clap_fuzz.c"),
    # HypnoJam
    T("hypnojam", "tests/test_hypnojam_shm.c"),
    T("hypnojam", "tests/test_hypnojam_subnormals.c"),
    T("hypnojam", "tests/test_hypnojam_rt.c"),
    T("hypnojam", "tests/test_hypnojam_clap_fuzz.c"),
    # HypnoRack (state/tail + audit tests built once per plugin of the suite)
    T("hypnorack", "tests/test_hypnorack_dsp.c"),
    T("hypnorack", "tests/test_hypnorack_clap_automation.c"),
    T("hypnorack", "tests/test_hypnorack_robust.c"),
] + [
    T("hypnorack", "tests/test_hypnorack_state.c", name=f"hypnorack/test_hypnorack_state[{p.lower()}]",
      defines=[f"HR_PLUGIN_{p}"])
    for p in ("VOCAL", "CHANNEL", "MASTER", "BALANCE")
] + [
    T("hypnorack", "tests/test_hypnorack_audit.c", name=f"hypnorack/test_hypnorack_audit[{p.lower()}]",
      defines=[f"HR_PLUGIN_{p}"])
    for p in ("VOCAL", "CHANNEL", "MASTER", "BALANCE")
] + [
    T("hypnorack", "tests/test_hypnorack_rings.c", name=f"hypnorack/test_hypnorack_rings[{p.lower()}]",
      defines=[f"HR_PLUGIN_{p}"])
    for p in ("VOCAL", "CHANNEL")
] + [
    # The Hypnotizer (its core is also HypnoBass's DJ strip)
    T("the-hypnotizer-daw", "tests/test_hypnotizer_blocks.c"),
    T("the-hypnotizer-daw", "tests/test_hypnotizer_dsp.c"),
    T("the-hypnotizer-daw", "tests/test_hypnotizer_clap.c"),
    T("the-hypnotizer-daw", "tests/test_hypnotizer_robust.c"),
    T("the-hypnotizer-daw", "tests/test_hypnotizer_clap_fuzz.c"),
    # HypnoSampler, HypnoDrumGate, HypnoShimmer
    T("ableton-sampler", "tests/test_hypnosampler_clap.c"),
    T("hypnodrumgate", "tests/test_hypnodrumgate_clap.c"),
    T("hypnoshimmer", "tests/test_hypnoshimmer_clap.c"),
]


def exe_name(t):
    return t["name"].replace("/", "__").replace("[", "_").replace("]", "")


def compile_test(t, clap_inc, cc):
    d = PLUGINS / t["plugin"]
    exe = OUT / exe_name(t)
    cmd = [cc] + CFLAGS
    if t["opt"]:
        cmd = [c for c in cmd if not c.startswith("-O")] + [t["opt"]]
    cmd += ["-I", str(d / "src")] + [x for inc in t["extra_inc"] for x in ("-I", str(d / inc))]
    if clap_inc:
        cmd += ["-I", str(clap_inc)]
    cmd += [f"-D{x}" for x in t["defines"]]
    cmd += [str(d / t["src"]), "-o", str(exe)] + LIBS
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True)
    out = (p.stdout + p.stderr).strip()
    warnings = sum(1 for line in out.splitlines() if "warning:" in line or "error:" in line)
    return p.returncode == 0, out, warnings, time.time() - t0, cmd, exe


def run_test(t, clap_inc, cc, timeout):
    ok, cout, warnings, ctime, cmd, exe = compile_test(t, clap_inc, cc)
    r = {"name": t["name"], "plugin": t["plugin"], "compile_s": round(ctime, 2), "warnings": warnings,
         "compile_cmd": " ".join(cmd)}
    if not ok:
        r.update(status="compile-fail", returncode=None, run_s=0.0, output=cout[-4000:])
        return r
    t0 = time.time()
    try:
        p = subprocess.run([str(exe)] + t["args"], capture_output=True, text=True, timeout=timeout,
                           cwd=str(PLUGINS / t["plugin"]))
        out, rc = (p.stdout + p.stderr), p.returncode
        status = "pass" if rc == 0 else "fail"
    except subprocess.TimeoutExpired as e:
        out = ((e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or ""))
        rc, status = None, "timeout"
    r.update(status=status, returncode=rc, run_s=round(time.time() - t0, 2),
             output=out[-4000:], tail="\n".join(out.strip().splitlines()[-3:]))
    if warnings and status == "pass":
        r["status"] = "fail"  # -Werror should make this impossible, but never report a warning as a pass
    return r


def main():
    ap = argparse.ArgumentParser(description="Compile and run every native plugin C test.")
    ap.add_argument("--fast", action="store_true", help="skip the ~70 s HypnoBoard stress suites")
    ap.add_argument("--json", metavar="FILE", help="write a JSON report")
    ap.add_argument("-k", metavar="TEXT", help="only tests whose name contains TEXT")
    ap.add_argument("-j", type=int, default=max(2, (os.cpu_count() or 4) // 2), help="parallel jobs")
    ap.add_argument("--timeout", type=float, default=1200.0, help="seconds per test run")
    ap.add_argument("--cc", default=os.environ.get("CC", "cc"))
    ap.add_argument("--list", action="store_true", help="list the tests and exit")
    ap.add_argument("--keep", action="store_true", help="keep compiled test binaries in the run folder")
    ap.add_argument("--out", metavar="DIR", help="build folder (default: a fresh per-run temp folder; an explicit one is never deleted)")
    ap.add_argument("-v", "--verbose", action="store_true", help="print each test's full output")
    a = ap.parse_args()

    tests = [t for t in TESTS if not (a.fast and t["slow"]) and (not a.k or a.k in t["name"])]
    skipped = [t["name"] for t in TESTS if a.fast and t["slow"]]
    if a.list:
        for t in tests:
            print(t["name"] + ("  (serial)" if t["serial"] else ""))
        return 0
    global OUT
    own_out = not a.out
    if a.out:
        OUT = pathlib.Path(a.out)
    else:
        OUT = pathlib.Path(tempfile.mkdtemp(prefix="plugintest-"))
    OUT.mkdir(parents=True, exist_ok=True)
    clap_inc = clap_include()
    if clap_inc is None:
        print("warning: CLAP headers not found (configure any plugin once so build/_deps/clap-src exists)")

    t_start = time.time()
    results = []

    def report(r):
        mark = {"pass": "PASS", "fail": "FAIL", "timeout": "TIME", "compile-fail": "COMP"}[r["status"]]
        print(f"[{mark}] {r['name']:<52} {r['compile_s'] + r['run_s']:7.1f} s", flush=True)
        if r["status"] != "pass" or a.verbose:
            body = r["output"] if (a.verbose or r["status"] != "pass") else ""
            for line in body.strip().splitlines()[-40:]:
                print("       " + line)
        results.append(r)

    parallel = [t for t in tests if not t["serial"]]
    serial = [t for t in tests if t["serial"]]
    with ThreadPoolExecutor(max_workers=a.j) as ex:
        for r in ex.map(lambda t: run_test(t, clap_inc, a.cc, a.timeout), parallel):
            report(r)
    for t in serial:  # timing-sensitive: alone
        report(run_test(t, clap_inc, a.cc, a.timeout))

    n_pass = sum(r["status"] == "pass" for r in results)
    n_warn = sum(r["warnings"] for r in results)
    total = time.time() - t_start
    print(f"\n{n_pass}/{len(results)} passed, {n_warn} compiler warnings, "
          f"{len(skipped)} skipped{' (--fast)' if skipped else ''}, {total:.1f} s")
    for r in results:
        if r["status"] != "pass":
            print(f"  {r['status']}: {r['name']}")
    if a.json:
        rep = {"passed": n_pass, "total": len(results), "warnings": n_warn, "skipped": skipped,
               "seconds": round(total, 1), "cflags": CFLAGS, "clap_include": str(clap_inc) if clap_inc else None,
               "results": results}
        pathlib.Path(a.json).write_text(json.dumps(rep, indent=2))
        print(f"report: {a.json}")
    if own_out and not a.keep:
        shutil.rmtree(OUT, ignore_errors=True)
    return 0 if n_pass == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
