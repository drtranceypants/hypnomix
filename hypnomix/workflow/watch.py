#!/usr/bin/env python3
"""Watch a Live set, REAPER project or HypnoMix Studio session while you work: on every save, a quick incremental
scan runs in the background and says what is new. Read-only: it never writes to the project.

  hypnomix watch PROJECT [--out DIR] [--every 2] [--full] [--once]

  PROJECT  a Live set (.als), REAPER project (.rpp), or HypnoMix Studio session (.ardour or its session folder)
  --out    scan folder (default hypnomix-out/scan/<song>)
  --every  how often to look at the file, in seconds (default 2)
  --full   run every group on each save, not only the quick ones (slower; incremental all the same)
  --once   scan once now (incremental if the folder has an earlier scan) and stop

Each save (the file's modification time changes and its size holds still for a moment; for a HypnoMix Studio session
folder, its newest .ardour snapshot, ignoring .pending/.bak/.history files) runs
`hypnomix scan PROJECT --quick --since DIR --out DIR`: only the groups the changes can affect run again. New findings
are printed and appended to DIR/WATCH.md; REVIEW.md, findings.json and the review page stay current. Ctrl-C stops.
Polling only (no extra packages).
"""
import argparse, json, os, subprocess, sys, threading, time
from pathlib import Path

from hypnomix.core.paths import out_at

SCAN_TIMEOUT_S = 3600

WATCH_SUFFIXES = (".als", ".rpp", ".ardour")


def watched_file(target):
    """The project file to poll and scan, or None if target is not a supported project.
    For a HypnoMix Studio session folder, returns the newest .ardour snapshot (ignoring .pending/.bak/.history)."""
    p = Path(target)
    if p.is_dir():
        found = [x for x in p.glob("*.ardour") if x.is_file() and not x.name.startswith(".")]
        if not found:
            return None
        return max(found, key=lambda x: (x.stat().st_mtime_ns, x.name))
    if p.is_file() and p.suffix.lower() in WATCH_SUFFIXES:
        return p
    return None


def scan_once(als, od, full=False, log=print):
    """One incremental scan into od. Returns (exit code, [new findings], seconds)."""
    args = [sys.executable, "-m", "hypnomix.cli", "scan", str(als), "--out", str(od)]
    if not full:
        args.append("--quick")
    if (Path(od) / "findings.json").exists():
        args += ["--since", str(od)]
    t0 = time.time()
    try:                                 # a hung scan never freezes the watcher: it gives up and tries on the next save
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=SCAN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        secs = time.time() - t0
        log(f"scan stopped after {SCAN_TIMEOUT_S // 60} minutes without finishing (timed out); it will run again on the next save")
        return 124, [], secs
    secs = time.time() - t0
    new = []
    fj = Path(od) / "findings.json"
    if r.returncode == 0 and fj.exists():
        try:
            new = [f for f in json.loads(fj.read_text(encoding="utf-8")).get("findings", []) if f.get("new")]
        except (OSError, ValueError) as e:
            log(f"the scan's findings could not be read ({e})")
    elif r.returncode != 0:
        log(f"scan failed ({r.returncode}): {(r.stdout + r.stderr).strip()[-400:]}")
    return r.returncode, new, secs


def report(od, new, secs, log=print):
    stamp = time.strftime("%H:%M:%S")
    if new:
        log(f"[{stamp}] {len(new)} new ({secs:.1f} s):")
        for f in new[:20]:
            log(f"  [{f.get('severity')}] {f['id']}: {f.get('track') or '-'} {f.get('where', '')}  "
                f"{str(f.get('problem'))[:90]}")
    else:
        log(f"[{stamp}] nothing new ({secs:.1f} s)")
    with open(Path(od) / "WATCH.md", "a", encoding="utf-8") as fh:
        fh.write(f"\n## {time.strftime('%Y-%m-%d %H:%M:%S')}: {len(new)} new\n\n"
                 + "".join(f"- [{f.get('severity')}] `{f['id']}` {f.get('track') or '-'} {f.get('where', '')}: "
                           f"{f.get('problem')}\n" for f in new))


def settled(p, wait=0.6):
    """True once the file's size and mtime hold still (Live writes a set in one go, but not instantly)."""
    try:
        a = p.stat()
        time.sleep(wait)
        b = p.stat()
    except OSError:
        return False
    return (a.st_size, a.st_mtime) == (b.st_size, b.st_mtime)


def watch(als, od, every=2.0, full=False, stop=None, log=print, max_runs=None):
    """Poll als (a project file or HypnoMix Studio session folder); on each save, run the incremental scan in a
    background thread. stop: a threading.Event."""
    target = Path(als)
    stop = stop or threading.Event()
    last = None
    runs = 0
    busy = threading.Lock()
    pending = [None]

    def job(proj):
        nonlocal runs
        with busy:
            cur = proj
            while True:
                pending[0] = None
                code, new, secs = scan_once(cur, od, full, log)
                if code == 0:
                    report(od, new, secs, log)
                runs += 1
                if pending[0] is None:
                    break
                cur = pending[0]
    threads = []
    while not stop.is_set():
        cur = watched_file(target)
        try:
            if cur is None:
                raise OSError("missing")
            key = (cur, cur.stat().st_mtime_ns)
        except OSError:
            log(f"{target} is not there (moved or being saved?); waiting")
            stop.wait(every)
            continue
        if key != last and settled(cur):
            try:
                last = (cur, cur.stat().st_mtime_ns)
            except OSError:
                stop.wait(every)
                continue
            if busy.locked():
                pending[0] = cur           # one more run when the current one ends
            else:
                th = threading.Thread(target=job, args=(cur,), daemon=True)
                th.start()
                threads.append(th)
        if max_runs is not None and runs >= max_runs and not busy.locked():
            break
        stop.wait(every)
    for th in threads:
        th.join(timeout=600)
    return runs


def main():
    ap = argparse.ArgumentParser(prog="hypnomix watch", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("als", metavar="PROJECT")
    ap.add_argument("--out")
    ap.add_argument("--every", type=float, default=2.0)
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    target = Path(a.als).expanduser().resolve()
    if not target.exists():
        print(f"not found: {target}", file=sys.stderr)
        sys.exit(2)
    cur = watched_file(target)
    if cur is None:
        print(f"{target.name}: not a Live set (.als), REAPER project (.rpp) or HypnoMix Studio session (.ardour)",
              file=sys.stderr)
        sys.exit(2)
    od = out_at(a.out, "scan", target.name if target.is_dir() else target.stem)
    if a.once:
        code, new, secs = scan_once(cur, od, a.full)
        if code == 0:
            report(od, new, secs)
        sys.exit(code)
    print(f"watching {cur.name} (every {a.every:g} s; read-only) → {od}\nCtrl-C to stop")
    stop = threading.Event()
    try:
        watch(target, od, a.every, a.full, stop)
    except KeyboardInterrupt:
        stop.set()
        print("\nstopped")


if __name__ == "__main__":
    main()
