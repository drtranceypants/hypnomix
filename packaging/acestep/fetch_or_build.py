#!/usr/bin/env python3
"""Put the `ace-server` program (acestep.cpp, the native ACE-Step 1.5 engine) where the app looks for it.

  python3 packaging/acestep/fetch_or_build.py                     build it for a source checkout, into bin/acestep/
  python3 packaging/acestep/fetch_or_build.py --dest DIR          build it into DIR/acestep/ (the installers: the app's bin)
  python3 packaging/acestep/fetch_or_build.py --zip FILE_OR_URL --sha256 HEX [--dest DIR]
                                                                  unpack a program the acestep-native workflow built

Building needs git, CMake 3.14 or newer and a C++17 compiler (Xcode's command line tools, Visual Studio 2022, or GCC). It
takes a few minutes. The source is one fixed commit with the small patch in this folder; no model is downloaded.
Options: --arch arm64|x86_64 (Mac), --vulkan (needs the Vulkan SDK), --work DIR (keeps the source and the build), --jobs N.
"""
import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REPO = "https://github.com/ServeurpersoCom/acestep.cpp"
PIN = "dea01b490beb0a58dfd6d4b8d37bfb8392236176"
GGML_PIN = "9b044a1dabb929ba14444fab3fdff5ddebe067ee"
MAC_MIN = "12.0"                    # as MACOSX_DEPLOYMENT_TARGET in packaging/mac/build_dmg.sh
WINDOWS = sys.platform == "win32"
EXE = "ace-server" + (".exe" if WINDOWS else "")
NOTICES = ROOT / "hypnomix" / "app" / "notices" / "ace-step-native.txt"


def run(*cmd, **kw):
    print("$ " + " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def out(*cmd):
    return subprocess.run([str(c) for c in cmd], check=True, stdout=subprocess.PIPE).stdout.decode().strip()


def get_source(src):
    if not (src / ".git").exists():
        src.mkdir(parents=True, exist_ok=True)
        run("git", "init", "-q", src)
        run("git", "-C", src, "remote", "add", "origin", REPO + ".git")
    if subprocess.run(["git", "-C", str(src), "cat-file", "-e", PIN + "^{commit}"], stderr=subprocess.DEVNULL).returncode:
        run("git", "-C", src, "fetch", "-q", "--depth", "1", "origin", PIN)
    run("git", "-C", src, "-c", "core.autocrlf=false", "checkout", "-q", "--force", PIN)
    run("git", "-C", src, "-c", "core.autocrlf=false", "submodule", "update", "--init", "--force", "--depth", "1", "ggml")
    if out("git", "-C", src, "rev-parse", "HEAD") != PIN or out("git", "-C", src / "ggml", "rev-parse", "HEAD") != GGML_PIN:
        sys.exit("the source is not at the pinned commits")
    for p in sorted(HERE.glob("*.patch")):
        run("git", "-C", src, "apply", "--whitespace=nowarn", "--ignore-whitespace", p)


def flags(args):
    f = ["-DCMAKE_BUILD_TYPE=Release", "-DGGML_NATIVE=OFF", "-DGGML_OPENMP=OFF", "-DGGML_BUILD_TESTS=OFF",
         "-DGGML_BUILD_EXAMPLES=OFF", "-DGGML_CCACHE=OFF"]
    if sys.platform == "darwin":
        arch = args.arch or platform.machine()
        f += ["-DBUILD_SHARED_LIBS=OFF", "-DCMAKE_OSX_ARCHITECTURES=" + arch, "-DCMAKE_OSX_DEPLOYMENT_TARGET=" + MAC_MIN]
        if arch == "arm64":
            f += ["-DGGML_METAL=ON", "-DGGML_METAL_EMBED_LIBRARY=ON"]
        else:                       # an Intel Mac runs on its processor (AVX2: every Intel Mac since 2015)
            f += ["-DGGML_METAL=OFF", "-DGGML_AVX=ON", "-DGGML_AVX2=ON", "-DGGML_FMA=ON", "-DGGML_F16C=ON", "-DGGML_BMI2=ON"]
        return f
    if WINDOWS:                     # one download: the fastest matching processor code is picked at start, Vulkan if there is any
        f += ["-DBUILD_SHARED_LIBS=ON", "-DGGML_BACKEND_DL=ON", "-DGGML_CPU_ALL_VARIANTS=ON"]
    else:
        f += ["-DBUILD_SHARED_LIBS=OFF", "-DGGML_AVX2=ON", "-DGGML_FMA=ON", "-DGGML_F16C=ON"] if platform.machine() in (
            "x86_64", "AMD64") else ["-DBUILD_SHARED_LIBS=OFF"]
    return f + (["-DGGML_VULKAN=ON"] if args.vulkan else [])


def runtime_dlls():
    """Microsoft's C++ runtime, copied beside the program: it is not on every Windows computer."""
    base = os.environ.get("VCToolsRedistDir")
    if not base:
        vswhere = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft Visual Studio/Installer/vswhere.exe"
        vs = out(vswhere, "-latest", "-products", "*", "-property", "installationPath")
        found = sorted((Path(vs) / "VC/Redist/MSVC").glob("*/x64/Microsoft.VC*.CRT"))
    else:
        found = sorted(Path(base).glob("x64/Microsoft.VC*.CRT"))
    if not found:
        sys.exit("Microsoft's C++ runtime files were not found in Visual Studio")
    return [found[-1] / n for n in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")]


def build(args, work):
    src, bld = work / "src", work / ("build-" + (args.arch or platform.machine()))
    get_source(src)
    run("cmake", "-S", src, "-B", bld, *flags(args))
    run("cmake", "--build", bld, "--config", "Release", "--target", "ace-server", "--parallel", args.jobs or os.cpu_count() or 2)
    if WINDOWS:                     # the parts loaded at start are not dependencies of the program: build them by name
        names = [p.stem for p in bld.glob("ggml/src/**/ggml-cpu-*.vcxproj") if not p.stem.endswith("-feats")]
        for t in names + (["ggml-vulkan"] if args.vulkan else []):
            run("cmake", "--build", bld, "--config", "Release", "--target", t, "--parallel", args.jobs or os.cpu_count() or 2)
    exe = next((p for p in (bld / EXE, bld / "Release" / EXE) if p.is_file()), None)
    if exe is None:
        sys.exit("the build ended without " + EXE)
    files = [exe]
    if WINDOWS:
        files += sorted(exe.parent.glob("ggml*.dll")) + runtime_dlls()
    return files


def place(files, dest):
    dest.mkdir(parents=True, exist_ok=True)
    for f in files:
        to = dest / Path(f).name
        if to.exists():
            to.unlink()             # a new file, not the old one written over: macOS remembers the old one's signature
        shutil.copy2(str(f), str(to))
        print("  %s (%.1f MB)" % (to, to.stat().st_size / 1e6))
    exe = dest / EXE
    if not WINDOWS:
        exe.chmod(0o755)
    shutil.copyfile(str(NOTICES), str(dest / "LICENCES.txt"))
    return exe


def fetch(where, sha, work):
    if not sha:
        sys.exit("--zip needs --sha256 (it is in the workflow's SHA256SUMS file)")
    z = work / "ace-server.zip"
    if where.startswith("https://"):
        with urllib.request.urlopen(urllib.request.Request(where, headers={"User-Agent": "HypnoDAW"}), timeout=120) as r, open(z, "wb") as f:
            shutil.copyfileobj(r, f)
    else:
        shutil.copyfile(where, str(z))
    got = hashlib.sha256(z.read_bytes()).hexdigest()
    if got != sha.lower():
        sys.exit("SHA-256 mismatch: got %s, expected %s" % (got, sha))
    into = work / "unpacked"
    into.mkdir()
    files = []
    with zipfile.ZipFile(str(z)) as zf:
        for i in zf.infolist():
            name = Path(i.filename.replace("\\", "/")).name
            if i.is_dir() or not (name == EXE or name.lower().endswith(".dll")):
                continue
            with zf.open(i) as a, open(into / name, "wb") as b:      # flat: a path inside the zip cannot lead anywhere
                shutil.copyfileobj(a, b)
            files.append(into / name)
    if not any(f.name == EXE for f in files):
        sys.exit("there is no %s in that zip" % EXE)
    return files


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", default=str(ROOT / "bin"))
    ap.add_argument("--zip")
    ap.add_argument("--sha256")
    ap.add_argument("--arch", choices=("arm64", "x86_64"))
    ap.add_argument("--vulkan", action="store_true")
    ap.add_argument("--work")
    ap.add_argument("--jobs", type=int)
    args = ap.parse_args()
    dest = Path(args.dest).resolve() / "acestep"
    tmp = None if args.work else tempfile.mkdtemp(prefix="ace-build-")
    work = Path(args.work or tmp).resolve()
    work.mkdir(parents=True, exist_ok=True)
    try:
        exe = place(fetch(args.zip, args.sha256, work) if args.zip else build(args, work), dest)
    except FileNotFoundError as e:
        sys.exit("a program this needs is missing: %s" % (e.filename or e))
    except subprocess.CalledProcessError as e:
        sys.exit("stopped: %s ended with code %s" % (Path(str(e.cmd[0])).name, e.returncode))
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    print("ready: %s" % exe)


if __name__ == "__main__":
    main()
