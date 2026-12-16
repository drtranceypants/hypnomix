#!/usr/bin/env python3
"""HypnoBoard — hb_render_cli smoke test (LOCKED; see native/README.md). Iteration 6.

Runs the offline renderer the way a user would, on files generated here (Python stdlib only, no deps):
  - --help lists every flag; --list-presets / --list-pickups print the factory presets and 11 pickups
  - 16-bit mono 44.1 kHz, 24-bit stereo 48 kHz and 32-bit float inputs render to 24-bit stereo PCM .wav at the
    input's rate, exactly as long as the input; non-silent, actually processed, and any render that reaches full
    scale prints the CLI's "clipped" warning (factory presets may peak up to 1.20 by design)
  - --preset by index and by name, --pickup, --quality live/hq2/hq4, --bpm, --gain, --normalize (-1 dBFS peak)
  - --nam (synthetic Linear .nam) and --ir (24-bit stereo cab IR) load and change the sound
  - renders are deterministic (byte-identical twice)
  - bad options exit 2, unreadable inputs exit 1, and no failed run leaves an output file
Every temp file lives in a PID-tagged folder (/tmp/hb_cli_<pid>_*), so concurrent runs never collide.

Run (repo root):  python3 native/hypnoboard/tests/test_hb_render_cli.py
                  (builds build/HypnoBoard_artefacts/hb_render_cli with CMake first if it is missing;
                   HB_RENDER_CLI=<path> overrides the binary)
Never loosen a limit or swap a test signal to make a change pass: fix the renderer, or ask Nicholas.
"""
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(ROOT, "build")
CLI = os.environ.get("HB_RENDER_CLI") or os.path.join(BUILD, "HypnoBoard_artefacts", "hb_render_cli")
FLAGS = ["--preset", "--pickup", "--quality", "--bpm", "--nam", "--ir", "--gain", "--normalize",
         "--list-presets", "--list-pickups", "--help"]

passed = failed = 0


def check(ok, msg):
    global passed, failed
    print(("  PASS " if ok else "  FAIL ") + msg)
    if ok:
        passed += 1
    else:
        failed += 1
    return ok


# ---------------- WAV I/O (RIFF/WAVE, PCM 8/16/24/32 + float32) ----------------
def write_wav(path, chans, rate, bits, frames, fmt=1):
    """frames: list of per-frame tuples of floats in [-1, 1]."""
    out = bytearray()
    for fr in frames:
        for c in range(chans):
            v = max(-1.0, min(1.0, fr[c]))
            if fmt == 3:
                out += struct.pack("<f", v)
            elif bits == 8:
                out += struct.pack("<B", 128 + int(round(v * 127)))
            elif bits == 16:
                out += struct.pack("<h", int(round(v * 32767)))
            elif bits == 24:
                x = int(round(v * 8388607)) & 0xFFFFFF
                out += bytes((x & 0xFF, (x >> 8) & 0xFF, (x >> 16) & 0xFF))
            else:
                out += struct.pack("<i", int(round(v * 2147483647)))
    bps = bits // 8
    hdr = b"RIFF" + struct.pack("<I", 36 + len(out)) + b"WAVE"
    hdr += b"fmt " + struct.pack("<IHHIIHH", 16, fmt, chans, rate, rate * chans * bps, chans * bps, bits)
    hdr += b"data" + struct.pack("<I", len(out))
    with open(path, "wb") as f:
        f.write(hdr + out)


def read_wav(path):
    """Returns dict(fmt, ch, sr, bits, frames, L, R) for PCM 24-bit (what the CLI writes) or None."""
    with open(path, "rb") as f:
        d = f.read()
    if len(d) < 12 or d[:4] != b"RIFF" or d[8:12] != b"WAVE":
        return None
    p, info, data = 12, None, None
    while p + 8 <= len(d):
        cid, sz = d[p:p + 4], struct.unpack("<I", d[p + 4:p + 8])[0]
        body = d[p + 8:p + 8 + sz]
        if cid == b"fmt ":
            fmt, ch, sr, _br, _ba, bits = struct.unpack("<HHIIHH", body[:16])
            info = dict(fmt=fmt, ch=ch, sr=sr, bits=bits)
        elif cid == b"data":
            data = body
            break
        p += 8 + sz + (sz & 1)
    if not info or data is None:
        return None
    info["frames"] = len(data) // (info["ch"] * info["bits"] // 8) if info["bits"] else 0
    L, R = [], []
    if info["fmt"] == 1 and info["bits"] == 24 and info["ch"] == 2:
        for i in range(info["frames"]):
            o = i * 6
            for c, dst in ((0, L), (1, R)):
                b = data[o + 3 * c:o + 3 * c + 3]
                x = b[0] | b[1] << 8 | b[2] << 16
                if x & 0x800000:
                    x -= 1 << 24
                dst.append(x / 8388608.0)
    info["L"], info["R"] = L, R
    return info


def rms_db(x):
    if not x:
        return -999.0
    s = sum(v * v for v in x) / len(x)
    return 10 * math.log10(s) if s > 0 else -999.0


def peak(x):
    return max((abs(v) for v in x), default=0.0)


def resid_db(a, b):
    se = sum((x - y) ** 2 for x, y in zip(a, b))
    sa = sum(x * x for x in a)
    if se == 0:
        return -300.0
    return 10 * math.log10(se / sa) if sa else 300.0


def guitar(n, sr, amp=0.5):
    """Same idea as hbt_gen_guitar: decaying plucked E2/A2/D3 harmonics, deterministic."""
    f0 = (82.41, 110.0, 146.83)
    out = []
    for i in range(n):
        t = i / sr
        tn = t % 0.5
        note = int(t / 0.5) % 3
        s = sum(math.sin(2 * math.pi * f0[note] * h * tn) / h for h in range(1, 7))
        out.append(amp * 0.56 * s * math.exp(-tn * 6.0))
    return out


def run(args, timeout=120):
    r = subprocess.run([CLI] + args, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def main():
    print("HypnoBoard hb_render_cli smoke test")
    if not os.path.exists(CLI) and not os.environ.get("HB_RENDER_CLI"):
        if not os.path.exists(os.path.join(BUILD, "CMakeCache.txt")):
            subprocess.run(["cmake", "-S", ROOT, "-B", BUILD, "-DCMAKE_BUILD_TYPE=Release"], capture_output=True)
        subprocess.run(["cmake", "--build", BUILD, "--target", "hb_render_cli", "-j8"], capture_output=True)
    if not check(os.access(CLI, os.X_OK), f"renderer binary present: {CLI}"):
        print(f"\nHB_CLI: {passed} passed, {failed} failed")
        return 1

    tmp = tempfile.mkdtemp(prefix=f"hb_cli_{os.getpid()}_", dir="/tmp")
    T = lambda name: os.path.join(tmp, name)
    try:
        # ---- help / listings ----
        rc, out, _ = run(["--help"])
        miss = [f for f in FLAGS if f not in out]
        check(rc == 0 and "usage: hb_render_cli" in out and not miss,
              f"--help exits 0 and lists every flag ({len(FLAGS) - len(miss)}/{len(FLAGS)}{', missing ' + ' '.join(miss) if miss else ''})")
        rc, out, _ = run(["--list-presets"])
        rows = [ln.split(None, 1) for ln in out.splitlines() if ln.strip()]
        idx_ok = all(r[0].isdigit() and int(r[0]) == i for i, r in enumerate(rows))
        check(rc == 0 and len(rows) >= 100 and idx_ok, f"--list-presets lists {len(rows)} factory presets, indexed 0..{len(rows) - 1}")
        first_name = out.splitlines()[1].split("  ")[-1].strip() if len(rows) > 1 else ""
        rc, out, _ = run(["--list-pickups"])
        pk_rows = [ln for ln in out.splitlines() if ln.strip()]
        check(rc == 0 and len(pk_rows) == 11 and "Direct" in pk_rows[0], f"--list-pickups lists {len(pk_rows)} voicings (0 = {pk_rows[0].strip() if pk_rows else '?'})")

        # ---- inputs ----
        g441 = guitar(44100, 44100.0)
        write_wav(T("in16m.wav"), 1, 44100, 16, [(v,) for v in g441])
        g48 = guitar(48000, 48000.0)
        write_wav(T("in24s.wav"), 2, 48000, 24, [(v, v * 0.97) for v in g48])
        write_wav(T("inf32.wav"), 2, 48000, 32, [(v, v) for v in g48], fmt=3)

        def render_ok(label, args, src_frames, src_rate, src_L):
            o = args[-1]
            rc, _, err = run(args)
            w = read_wav(o) if os.path.exists(o) else None
            good = rc == 0 and w and w["fmt"] == 1 and w["bits"] == 24 and w["ch"] == 2 and w["sr"] == src_rate and w["frames"] == src_frames
            lvl = rms_db(w["L"]) if good else -999
            res = resid_db(src_L, w["L"]) if good else -999
            pkv = max(peak(w["L"]), peak(w["R"])) if good else 0
            at_fs = pkv >= 8388607 / 8388608.0  # the 24-bit writer clamps here
            warned = "clipped" in err
            fin = good and lvl > -60 and res > -40 and pkv <= 1.0 and (warned if at_fs else not warned)
            check(bool(good and fin),
                  f"{label}: rc {rc}, " + (f"{w['bits']}-bit {w['ch']} ch {w['sr']} Hz {w['frames']}/{src_frames} frames, rms {lvl:.1f} dBFS, wet-vs-dry {res:.1f} dB, peak {pkv:.4f}{' (full scale, clip warning ' + ('printed' if warned else 'MISSING') + ')' if at_fs else ''}"
                                            if w else f"no readable output ({err.strip().splitlines()[-1] if err.strip() else 'no stderr'})"))
            return w

        w0 = render_ok("16-bit mono 44.1 kHz, preset 0 -> 24-bit stereo", [T("in16m.wav"), T("o0.wav")], 44100, 44100, g441)
        render_ok(f"24-bit stereo 48 kHz, --preset \"{first_name}\" --quality hq4 --pickup 3 --bpm 90",
                  ["--preset", first_name, "--quality", "hq4", "--pickup", "3", "--bpm", "90", T("in24s.wav"), T("o1.wav")], 48000, 48000, g48)
        render_ok("32-bit float stereo, --preset 5 --quality hq2", ["--preset", "5", "--quality", "hq2", T("inf32.wav"), T("o2.wav")], 48000, 48000, g48)

        # determinism
        run([T("in16m.wav"), T("o0b.wav")])
        same = os.path.exists(T("o0b.wav")) and open(T("o0.wav"), "rb").read() == open(T("o0b.wav"), "rb").read()
        check(same, "two identical renders are byte-identical")

        # --gain / --normalize
        rc, _, _ = run(["--gain", "-6", T("in16m.wav"), T("og.wav")])
        wg = read_wav(T("og.wav")) if rc == 0 else None
        d = (rms_db(w0["L"]) - rms_db(wg["L"])) if (wg and w0 and wg["L"]) else 0
        check(rc == 0 and wg is not None and abs(d - 6.0) <= 0.1, f"--gain -6 lowers the render by {d:.2f} dB (6 +- 0.1)")
        rc, _, _ = run(["--normalize", T("in16m.wav"), T("on.wav")])
        wn = read_wav(T("on.wav")) if rc == 0 else None
        pdb = 20 * math.log10(max(peak(wn["L"]), peak(wn["R"]))) if wn and wn["L"] else -999
        check(rc == 0 and abs(pdb + 1.0) <= 0.05, f"--normalize puts the peak at {pdb:.2f} dBFS (-1 +- 0.05)")

        # --nam / --ir (synthetic Linear .nam + 24-bit stereo cab IR)
        w_lin = [(-0.55 if k & 1 else 0.9) * math.exp(-0.18 * k) for k in range(32)] + [0.0]
        with open(T("lin.nam"), "w") as f:
            f.write('{"version": "0.5.4", "architecture": "Linear", "config": {"receptive_field": 32, "bias": true}, "weights": ['
                    + ", ".join(f"{x:.7g}" for x in w_lin) + "]}\n")
        ir = []
        st, lp = 0xCAB1E, 0.0
        for i in range(2048):
            st = (st * 1664525 + 1013904223) & 0xFFFFFFFF
            nz = (st - (1 << 32) if st & 0x80000000 else st) / 2147483648.0
            lp += 0.35 * (nz - lp)
            v = 0.9 if i == 0 else 2.2 * lp * math.exp(-i / (0.0035 * 48000))
            ir.append((v, v * 0.92))
        write_wav(T("cab.wav"), 2, 48000, 24, ir)
        rc_n, _, err_n = run(["--nam", T("lin.nam"), T("in16m.wav"), T("onam.wav")])
        wnam = read_wav(T("onam.wav")) if rc_n == 0 else None
        rn = resid_db(w0["L"], wnam["L"]) if (wnam and w0) else -999
        check(rc_n == 0 and "nam:" in err_n and wnam is not None and rms_db(wnam["L"]) > -60 and rn > -40,
              f"--nam loads a Linear .nam into a NAM Rig block and changes the sound (vs plain render {rn:.1f} dB)")
        amp_idx = None
        for i in range(min(len(rows), 40)):  # first preset that has an amp block
            rc_i, _, err_i = run(["--preset", str(i), "--ir", T("cab.wav"), T("in16m.wav"), T("oir.wav")])
            if rc_i == 0 and "ir:" in err_i:
                amp_idx = i
                break
        if amp_idx is not None:
            run(["--preset", str(amp_idx), T("in16m.wav"), T("oir0.wav")])
            a, b = read_wav(T("oir0.wav")), read_wav(T("oir.wav"))
            ri = resid_db(a["L"], b["L"]) if a and b else -999
            check(a is not None and b is not None and rms_db(b["L"]) > -60 and ri > -40,
                  f"--ir loads a 24-bit stereo cab IR into the amp of preset {amp_idx} and changes the sound ({ri:.1f} dB)")
        else:
            check(False, "--ir: no preset in 0..39 accepted the IR into an amp block")

        # ---- bad input: exit codes, message, no output left behind ----
        write_wav(T("in8.wav"), 1, 48000, 8, [(0.1,)] * 256)
        with open(T("notwav.wav"), "wb") as f:
            f.write(b"RIFX\0\0\0\0WAVEfmt nonsense")
        bad = [("unknown option", ["--frobnicate", T("in16m.wav"), T("x1.wav")], 2),
               ("--pickup 99", ["--pickup", "99", T("in16m.wav"), T("x2.wav")], 2),
               ("--quality ultra", ["--quality", "ultra", T("in16m.wav"), T("x3.wav")], 2),
               ("--preset no-such-preset", ["--preset", "no such preset zz", T("in16m.wav"), T("x4.wav")], 2),
               ("--bpm 5", ["--bpm", "5", T("in16m.wav"), T("x5.wav")], 2),
               ("--gain 40", ["--gain", "40", T("in16m.wav"), T("x6.wav")], 2),
               ("missing input file", [T("nope.wav"), T("x7.wav")], 1),
               ("non-RIFF input", [T("notwav.wav"), T("x8.wav")], 1),
               ("8-bit input", [T("in8.wav"), T("x9.wav")], 1),
               ("missing output argument", [T("in16m.wav")], 2)]
        wrong = []
        for label, args, want in bad:
            rc, _, err = run(args)
            left = args[-1].endswith(".wav") and args[-1].startswith(os.path.join(tmp, "x")) and os.path.exists(args[-1])
            if rc != want or not err.strip() or left:
                wrong.append(f"{label}: rc {rc} (want {want}){', no message' if not err.strip() else ''}{', output left behind' if left else ''}")
        check(not wrong, f"{len(bad)} bad calls fail with the right exit code + a message and leave no output"
              + (" — " + "; ".join(wrong[:4]) if wrong else ""))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\nHB_CLI: {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
