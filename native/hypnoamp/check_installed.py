#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Dr. Trance and hypnomix contributors
"""The installer gate: a built app must hold the compiled HypnoAmp library, and really play through it.

  python3 native/hypnoamp/check_installed.py --arch arm64 .../Hypnomix.app      a Mac app
  python native/hypnoamp/check_installed.py C:\\path\\to\\the\\install\\folder       an installed Windows app
  ... --static-only                                                               look at the files, start nothing

Without the library the app still works, on a slower NumPy version of the amp, so nobody would notice that an installer
left it out. .github/workflows/installers.yml runs this on every installer; any problem ends it with exit status 1.

  the files    hypnomix/app/native/libhypnoamp.dylib or hypnoamp.dll is inside the app. Mac: both slices (arm64 and
               x86_64), each for macOS 12.0 or older and each signed. Windows: a 64-bit x86 DLL.
  the sound    the app's OWN Python loads that very file (not a copy in ~/.hypnomix/lib, not $HYPNOMIX_HYPNOAMP_LIB) and
               a preview answers with the engine "hypnoamp-native".

Only the standard library, and Python 3.9 is enough: it runs with whatever Python the build machine has.
"""
import argparse
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

MAC_ARCHS = ("arm64", "x86_64")
MAX_MINOS = "12.0"
PE_AMD64 = 0x8664
LIBRARY = {"mac": "libhypnoamp.dylib", "windows": "hypnoamp.dll"}
CHECK_MINOS = Path(__file__).resolve().parents[2] / "packaging" / "mac" / "check_minos.py"

# Runs in the app's own Python: argv is the library that must be loaded, then the processor it must run on ("" = any)
PROBE = """
import os, platform, sys
from hypnomix.app import daw_amp_modeler as m
want, arch = sys.argv[1:3]
real = lambda p: os.path.normcase(os.path.realpath(p))
here = os.path.join(os.path.dirname(m.__file__), "native", os.path.basename(want))
if real(here) != real(want):
    sys.exit("hypnomix was imported from outside the app: " + m.__file__)
if arch and platform.machine() != arch:
    sys.exit("the app's Python runs as %s, not %s" % (platform.machine(), arch))
lib = m._native_library()
if lib is None:
    sys.exit("_native_library() found no usable library: the app would fall back to the NumPy version")
if real(lib._name) != real(want):
    sys.exit("_native_library() loaded another file: " + str(lib._name))
status, body = m.handle("POST", "/api/daw/amp-modeler/preview",
                        {"rig_id": "clean-twin", "sample_rate": 48000, "samples": [0.1] * 2048})
if status != 200 or body.get("engine") != "hypnoamp-native":
    sys.exit("the preview answered %s with the engine %r (%s)" % (status, body.get("engine"), body.get("error")))
print("engine %s on %s" % (body["engine"], platform.machine()))
"""


class GateError(Exception):
    """The app must not ship. The message says why."""


def platform_of(app):
    return "mac" if (Path(app) / "Contents").is_dir() else "windows"


def find_library(app):
    """The library inside the app, exactly where hypnomix/app/daw_amp_modeler.py looks first."""
    app = Path(app)
    kind = platform_of(app)
    if kind == "mac":
        sites = sorted((app / "Contents" / "Resources" / "python" / "lib").glob("python*/site-packages"))
    else:
        sites = [app / "python" / "Lib" / "site-packages"]
    folders = [s / "hypnomix" / "app" for s in sites if (s / "hypnomix" / "app").is_dir()]
    if len(folders) != 1:
        raise GateError(f"expected one hypnomix/app folder inside {app}, found {len(folders)}")
    lib = folders[0] / "native" / LIBRARY[kind]
    if not lib.is_file():
        raise GateError(f"{LIBRARY[kind]} is missing from the app: {lib}")
    return lib


def app_python(app):
    app = Path(app)
    return app / "Contents/Resources/python/bin/python3" if platform_of(app) == "mac" else app / "python" / "python.exe"


def run(cmd, what, timeout=60, **kw):
    try:
        r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, **kw)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GateError(f"{what}: {e}") from None
    if r.returncode:
        raise GateError(f"{what}: " + ((r.stderr.strip() or r.stdout.strip())[-1500:] or f"exit status {r.returncode}"))
    return r.stdout.strip()


def check_mac_file(lib):
    archs = run(["lipo", "-archs", lib], "lipo").split()
    if sorted(archs) != sorted(MAC_ARCHS):
        raise GateError(f"{lib.name} holds {archs}, expected both {' and '.join(MAC_ARCHS)}")
    for arch in MAC_ARCHS:
        run([sys.executable, CHECK_MINOS, "--max-minos", MAX_MINOS, "--arch", arch, lib], f"check_minos ({arch})")
    # the linker signs the arm64 slice by itself: without --all-architectures an unsigned x86_64 slice goes unnoticed
    run(["codesign", "--verify", "--strict", "--all-architectures", lib], "codesign")
    return f"{' '.join(archs)}, macOS {MAX_MINOS} or older, every slice signed"


def check_windows_file(lib):
    data = lib.read_bytes()
    at = struct.unpack_from("<I", data, 0x3C)[0] if len(data) >= 0x40 and data[:2] == b"MZ" else len(data)
    if data[at:at + 4] != b"PE\0\0" or len(data) < at + 6:
        raise GateError(f"{lib.name} is not a Windows library")
    machine = struct.unpack_from("<H", data, at + 4)[0]
    if machine != PE_AMD64:
        raise GateError(f"{lib.name} is for another processor (machine {machine:#06x}, expected {PE_AMD64:#06x})")
    return "64-bit x86 DLL"


def check_files(app):
    """-> (the library, what was found). Starts nothing of the app, so it works without Rosetta too."""
    lib = find_library(app)
    return lib, (check_mac_file if platform_of(app) == "mac" else check_windows_file)(lib)


def check_sound(python, lib, arch=""):
    """Load the library and render a preview with the app's own Python."""
    env = {k: v for k, v in os.environ.items() if k != "HYPNOMIX_HYPNOAMP_LIB"}
    with tempfile.TemporaryDirectory(prefix="hypnoamp-gate-") as home:
        env["HYPNOMIX_HOME"] = home        # an empty home: a library in ~/.hypnomix/lib cannot stand in for the app's
        # -I: nothing from the current folder or PYTHONPATH; -B: writes no .pyc into the signed app
        return run([python, "-I", "-B", "-X", "utf8", "-c", PROBE, lib, arch], "the app's own Python", timeout=300, env=env)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("app", help="Hypnomix.app, or the folder hypnomix is installed in on Windows")
    ap.add_argument("--arch", choices=MAC_ARCHS, default="", help="Mac: the processor this app is built for")
    ap.add_argument("--python", help="the Python to run (default: the one inside the app)")
    ap.add_argument("--static-only", action="store_true", help="check the files only (this computer can't run the app)")
    args = ap.parse_args(argv)
    try:
        lib, found = check_files(args.app)
        print(f"HypnoAmp gate: {lib} ({found})")
        if not args.static_only:
            print("HypnoAmp gate: " + check_sound(args.python or app_python(args.app), lib, args.arch))
    except GateError as e:
        print(f"HYPNOAMP GATE FAILED: {e}", file=sys.stderr)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print("::error title=HypnoAmp gate::" + str(e).replace("%", "%25").replace("\r", "").replace("\n", "%0A"))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
