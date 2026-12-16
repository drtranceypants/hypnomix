#!/usr/bin/env python3
"""Crash smoke test: run real HypnoMix commands end to end on synthetic audio and fail on any crash.

Why it exists: a new release of a library HypnoMix depends on (librosa, numpy, scipy ...) can break a command in a way
the unit tests do not see, and a broken build then ships. This runs the commands that read pitch and timing (and a
few that analyse a song) on a made-up song, and fails if a command

  * exits with a code other than the one expected,
  * prints a Python traceback, or
  * writes a new crash report (<HypnoMix home>/crashes/*.json).

It also runs `--help` for every command HypnoMix has (must exit 0).

    python tools/smoke_cli.py                      full run (about 3 minutes on a Mac)
    python tools/smoke_cli.py --quick              the fast subset
    python tools/smoke_cli.py --python PATH        use another Python, e.g. the one inside an installed app:
        /Applications/Hypnomix.app/Contents/Resources/python/bin/python3

Everything runs in a temporary folder with its own HOME, HYPNOMIX_HOME, HYPNOMIX_APP_HOME and numba cache, so nothing
of yours is read or changed. It never runs install, device, live or reaper commands (only their --help).
Exit code 0 = every command passed, 1 = at least one failed. Uses only the standard library.
"""
import argparse
import json
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

SR = 44100
SECONDS = 7.0
NOT_RUN = ("install", "device", "live", "reaper")      # never executed, not even for --help of a sub-action: --help only


# ------------------------------------------------------------------ synthetic song (standard library only)
def _write_wav(path, samples):
    peak = max(1e-9, max(abs(s) for s in samples))
    k = 0.6 / peak if peak > 0.6 else 1.0
    data = struct.pack("<%dh" % len(samples), *(int(max(-1.0, min(1.0, s * k)) * 32767) for s in samples))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data)


def _voice(notes, shift=0.0, cents=0.0, seed=1):
    """A voiced, vowel-like tone: harmonics, vibrato and a short breath burst at each word start. `notes` are
    (start s, length s, midi); `shift` moves every word later (s), `cents` detunes the whole part."""
    rnd = random.Random(seed)
    n = int(SR * SECONDS)
    out = [0.0] * n
    for start, length, midi in notes:
        f0 = 440.0 * 2 ** ((midi - 69 + cents / 100.0) / 12.0)
        a = int((start + shift) * SR)
        m = int(length * SR)
        phase = 0.0
        for i in range(m):
            j = a + i
            if not 0 <= j < n:
                continue
            t = i / SR
            env = min(1.0, t / 0.04) * min(1.0, (length - t) / 0.08)
            vib = 1.0 + 0.0175 * math.sin(2 * math.pi * 5.5 * t) * min(1.0, t / 0.3)   # about +-30 cents
            phase += 2 * math.pi * f0 * vib / SR
            s = math.sin(phase) + 0.5 * math.sin(2 * phase) + 0.3 * math.sin(3 * phase) + 0.15 * math.sin(4 * phase)
            if t < 0.03:
                s += 0.5 * (rnd.random() * 2 - 1)
            out[j] += 0.5 * env * s
    return out


def _pad(chords):
    """A simple instrument: a sustained triad per chord (start s, length s, [midi...])."""
    n = int(SR * SECONDS)
    out = [0.0] * n
    for start, length, midis in chords:
        a, m = int(start * SR), int(length * SR)
        for midi in midis:
            w = 2 * math.pi * 440.0 * 2 ** ((midi - 69) / 12.0) / SR
            for i in range(m):
                if a + i < n:
                    env = min(1.0, i / (0.05 * SR)) * min(1.0, (m - i) / (0.1 * SR))
                    out[a + i] += 0.12 * env * math.sin(w * i)
    return out


def make_song(folder):
    """Writes Lead Vocal / Harmony 1 / Harmony 2 / Piano / Mix wavs plus a REAPER project; returns the project path."""
    folder.mkdir(parents=True, exist_ok=True)
    words = [(0.3, 0.9, 57), (1.5, 0.9, 60), (2.7, 0.9, 64), (3.9, 0.9, 62), (5.1, 0.7, 60), (6.0, 0.7, 57)]
    lead = _voice(words, seed=1)
    h1 = _voice([(s, l, m + 4) for s, l, m in words], shift=0.035, cents=18, seed=2)
    h2 = _voice([(s, l, m + 7) for s, l, m in words], shift=-0.045, cents=-22, seed=3)
    piano = _pad([(0.0, 3.5, [45, 57, 60, 64]), (3.5, 3.5, [41, 53, 57, 60])])
    names = {"Lead Vocal": lead, "Harmony 1": h1, "Harmony 2": h2, "Piano": piano}
    for name, y in names.items():
        _write_wav(folder / f"{name}.wav", y)
    _write_wav(folder / "Mix.wav", [sum(v) for v in zip(*names.values())])
    # a minimal REAPER project (plain text) that plays those files: the same shape the project tests use
    lines = ['<REAPER_PROJECT 0.1 "7.27/macOS-arm64" 1764000000', "  RIPPLE 0", "  TEMPO 100 4 4", "  PLAYRATE 1 0 0.25 4",
             f"  SAMPLERATE {SR} 0 0", '  RECORD_PATH "" ""']
    for i, name in enumerate(names):
        g = lambda n: "{" + f"{n:08x}-0000-4000-8000-{n:012x}" + "}"
        q = f'"{name}"' if " " in name else name
        lines += [f"  <TRACK {g(100 + i)}", f"    NAME {q}", "    VOLPAN 1 0 -1 -1 1", "    MUTESOLO 0 0 0", "    IPHASE 0",
                  "    ISBUS 0 0", "    <ITEM", "      POSITION 0", "      SNAPOFFS 0", f"      LENGTH {SECONDS}", "      LOOP 0",
                  "      ALLTAKES 0", "      FADEIN 1 0 0 1 0 0 0", "      FADEOUT 1 0 0 1 0 0 0", "      MUTE 0 0", "      SEL 0",
                  f"      IGUID {g(i + 1)}", f"      IID {i + 1}", f"      NAME {q}", "      VOLPAN 1 0 1 -1", "      SOFFS 0",
                  "      PLAYRATE 1 1 0 -1 0 0.0025", "      CHANMODE 0", f"      GUID {g(i + 5001)}", "      <SOURCE WAVE",
                  f'        FILE "{name}.wav"', "      >", "    >", "  >"]
    lines.append(">")
    proj = folder / "Song.rpp"
    proj.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return proj


# ------------------------------------------------------------------ the commands
def command_list(song, work, quick):
    """(label, argv after `-m hypnomix`, expected exit codes). {work} files are written under `work`."""
    s = lambda n: str(song / n)
    L, H1, H2, P, M = s("Lead Vocal.wav"), s("Harmony 1.wav"), s("Harmony 2.wav"), s("Piano.wav"), s("Mix.wav")
    w = lambda n: str(work / n)
    cmds = [
        ("version", ["version"], (0,)),
        ("tune (report only, lead)", ["tune", L, "--report-only", "--ref", M, "--chords", P, "--json", w("tune_lead.json")], (0,)),
        ("tune (report only, harmony, guide)", ["tune", H1, "--report-only", "--guide", L, "--ref", M, "--chords", P], (0,)),
        ("vocalign --to-average --pitch", ["vocalign", L, H1, H2, "--to-average", "--pitch", "0.35", "--no-chord-check",
                                           "--out", w("va_pitch")], (0,)),
        ("vocalign --to-lead --pitch", ["vocalign", L, H1, "--to-lead", "--pitch", "0.35", "--no-chord-check",
                                        "--out", w("vl_pitch")], (0,)),
        ("alignset --to-average --pitch", ["alignset", s("Song.rpp"), "--to-average", "--pitch", "0.35", "--no-chord-check",
                                           "--guide", "Lead Vocal", "--parts", "Harmony 1", "Harmony 2",
                                           "--out", w("as_pitch"), "--json", w("as.json")], (0,)),
        ("scan (a folder of recordings)", ["scan", str(song), "--quick", "--out", w("scan")], (0, 1)),
        ("measure", ["measure", M], (0,)),
        ("key", ["key", "--audio", M], (0,)),
        ("harmony", ["harmony", M, "--out", w("harmony")], (0,)),
        ("sections", ["sections", M, "--out", w("sections")], (0,)),
        ("clicks", ["clicks", L], (0, 1)),
        ("deess --report", ["deess", L, "--report"], (0,)),
        ("breaths --report", ["breaths", L, "--report"], (0,)),
        ("dehiss --report", ["dehiss", L, "--report"], (0,)),
        ("harsh", ["harsh", M, "--out", w("harsh")], (0,)),
        ("chords", ["chords", M, "--bpm", "100", "--out", w("chords")], (0,)),
        ("stems", ["stems", str(song), "--out", w("stems")], (0, 1)),
    ]
    if quick:
        keep = {"version", "tune (report only, lead)", "vocalign --to-average --pitch", "alignset --to-average --pitch",
                "measure", "key"}
        cmds = [c for c in cmds if c[0] in keep]
    return cmds


def all_commands(python, env, cwd):
    code = "from hypnomix.cli import COMMANDS; import hypnomix; print(hypnomix.__file__); print(*COMMANDS)"
    r = subprocess.run([python, "-c", code], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, cwd=str(cwd))
    if r.returncode != 0:
        raise SystemExit("cannot import hypnomix with %s:\n%s" % (python, r.stderr[-2000:]))
    first, _, rest = r.stdout.partition("\n")
    return first.strip(), rest.split()


def crash_files(home):
    d = Path(home) / "crashes"
    return set(p.name for p in d.glob("*.json")) if d.is_dir() else set()


def run_one(python, env, label, argv, ok_codes, home, timeout, cwd):
    before = crash_files(home)
    t0 = time.time()
    try:
        r = subprocess.run([python, "-m", "hypnomix", *argv], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           stdin=subprocess.DEVNULL, cwd=str(cwd))      # cwd: commands write ./hypnomix-out
        code, out = r.returncode, (r.stdout or "") + "\n" + (r.stderr or "")
    except subprocess.TimeoutExpired as e:
        # on a timeout the output caught so far comes back as bytes even with text=True: decode it, so the tail and the
        # traceback check read lines, not a b'...' repr
        txt = lambda v: v.decode("utf-8", "replace") if isinstance(v, bytes) else (v or "")
        code, out = "timeout", "%s\n%s" % (txt(e.stdout), txt(e.stderr))
    dt = time.time() - t0
    why = None
    if "Traceback (most recent call last)" in out:
        why = "Python traceback"
    new = crash_files(home) - before
    if new:
        why = "crash report written (%s)" % ", ".join(sorted(new))
    if code not in ok_codes:
        why = why or "exit code %s (expected %s)" % (code, "/".join(map(str, ok_codes)))
    return why, dt, out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Crash smoke test for HypnoMix commands on synthetic audio.")
    ap.add_argument("--python", default=sys.executable, help="the Python to test (default: this one)")
    ap.add_argument("--quick", action="store_true", help="a faster subset of the commands")
    ap.add_argument("--keep", action="store_true", help="keep the temporary folder (printed at the end)")
    ap.add_argument("--require-rubberband", action="store_true",
                    help="fail (instead of skip) a command that stops because Rubber Band is not installed")
    a = ap.parse_args(argv)
    # the commands run in a temp folder: a path (with \\ or, on Windows, /) is made absolute; a bare name stays on PATH
    python = os.path.abspath(a.python) if (os.sep in a.python or (os.altsep and os.altsep in a.python)) else a.python
    tmp = Path(tempfile.mkdtemp(prefix="hypnomix-smoke-"))
    home = tmp / "hm"
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("HYPNOMIX_") or k in ("PYTHONPATH_HYPNOMIX",):
            del env[k]
    env.update(HOME=str(tmp / "home"), USERPROFILE=str(tmp / "home"), HYPNOMIX_HOME=str(home),
               HYPNOMIX_APP_HOME=str(tmp / "app"), HYPNOMIX_DISKCARE="off", HYPNOMIX_OUT=str(tmp / "out"), NUMBA_CACHE_DIR=str(tmp / "numba"),
               PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    (tmp / "home").mkdir()
    fails = []
    try:
        work = tmp / "work"
        work.mkdir()
        pkg_file, names = all_commands(python, env, work)
        print("python   :", python)
        print("hypnomix :", pkg_file)
        song = tmp / "song"
        t0 = time.time()
        make_song(song)
        print("synthetic song made in %.1f s" % (time.time() - t0))
        jobs = command_list(song, work, a.quick)
        helps = [] if a.quick else [(f"{n} --help", [n, "--help"], (0,)) for n in names]
        if a.quick:
            helps = [(f"{n} --help", [n, "--help"], (0,)) for n in ("tune", "vocalign", "alignset")]
        total = skipped = 0
        for label, args, ok in jobs + helps:
            why, dt, out = run_one(python, env, label, args, ok, home, 600 if not label.endswith("--help") else 120, work)
            total += 1
            if (why and why.startswith("exit code") and "needs Rubber Band" in out and "not installed" in out
                    and not a.require_rubberband):      # a clean, explained refusal, not a crash
                skipped += 1
                print("skip  %-40s %5.1f s  Rubber Band is not installed here" % (label, dt))
                continue
            if why:
                fails.append((label, why))
                print("FAIL  %-40s %5.1f s  %s" % (label, dt, why))
                tail = [x for x in out.strip().splitlines() if x.strip()][-6:]
                for line in tail:
                    print("        | " + line[:200])
            else:
                print("ok    %-40s %5.1f s" % (label, dt))
        print()
        print("%d commands run, %d failed%s" % (total, len(fails), ", %d skipped (no Rubber Band)" % skipped if skipped else ""))
        for label, why in fails:
            print("  FAILED: %s: %s" % (label, why))
        if a.keep:
            print("kept:", tmp)
    finally:
        if not a.keep:
            shutil.rmtree(tmp, ignore_errors=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
