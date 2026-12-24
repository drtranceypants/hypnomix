"""The optional extras, for the installed app too.

The installers ship HypnoMix with the `assistant` and `critique` extras. The other three stay out of the download:
`reference` (matchering) and `plugins` (pedalboard) are GPL-3.0, so HypnoMix itself stays MIT, and `ml` pulls in an
ML runtime of about a gigabyte. The app's Setup (Extras step) installs any of them from PyPI on a click, into
~/.hypnomix/extras/pyXY, never inside the app itself: so the signed app stays untouched, an update to the app keeps
them, and deleting that folder removes them. Packages the app already has are pinned to its own versions, so an extra
can never swap out a library the app depends on (it fails with pip's message instead).

A source install (a venv or any other Python) gets them installed into that same Python instead.

Importing HypnoMix adds the extras folder to sys.path when it exists (hypnomix/__init__.py), so the app, its
`hypnomix` command and the agents all see them."""
import hashlib, os, platform, re, shutil, site, subprocess, sys, sysconfig, tarfile, tempfile, threading, time, urllib.request, zipfile
from importlib import metadata, util
from pathlib import Path

STEMS_CPP_VERSION = "v0.1.10"
STEMS_CPP_BIN_ASSETS = {
    ("darwin", "arm64"): (
        f"https://github.com/betweentwomidnights/stems.cpp/releases/download/{STEMS_CPP_VERSION}/stems-{STEMS_CPP_VERSION}-macos-universal.zip",
        "fc895fb2f770a3a698e5fbae67510a7673d443b44c1ac5580c41e556ada5d47c",
    ),
    ("darwin", "x86_64"): (
        f"https://github.com/betweentwomidnights/stems.cpp/releases/download/{STEMS_CPP_VERSION}/stems-{STEMS_CPP_VERSION}-macos-universal.zip",
        "fc895fb2f770a3a698e5fbae67510a7673d443b44c1ac5580c41e556ada5d47c",
    ),
    ("windows", "x86_64"): (
        f"https://github.com/betweentwomidnights/stems.cpp/releases/download/{STEMS_CPP_VERSION}/stems-{STEMS_CPP_VERSION}-windows-x64-standalone.zip",
        "7c62ca5a6048948aa2dd832d5cef11199ea207f76e14bf6a09f98e5ff1fdfa11",
    ),
    ("linux", "x86_64"): (
        f"https://github.com/betweentwomidnights/stems.cpp/releases/download/{STEMS_CPP_VERSION}/stems-{STEMS_CPP_VERSION}-linux-x64-core.zip",
        "751590eea45de67d81355cda422821c10dd5ccaa02ebbc98e67a18d1146febcd",
    ),
    ("linux", "arm64"): (
        f"https://github.com/betweentwomidnights/stems.cpp/releases/download/{STEMS_CPP_VERSION}/stems-{STEMS_CPP_VERSION}-linux-arm64-core.zip",
        "2ae488343aa050947b39b7b53024f7067d245c8aa633d63fa7528f177818c0bf",
    ),
}

STEMS_CPP_MODELS = (
    ("htdemucs-42M-v1.0-F16.gguf", "https://huggingface.co/thepatch/htdemucs-GGUF/resolve/main/htdemucs-42M-v1.0-F16.gguf"),
    ("htdemucs_6s-27M-v1.0-F16.gguf", "https://huggingface.co/thepatch/htdemucs-GGUF/resolve/main/htdemucs_6s-27M-v1.0-F16.gguf"),
    ("mel_band_roformer_kim-0.2B-v1.0-F16.gguf", "https://huggingface.co/thepatch/mel-band-roformer-kim-GGUF/resolve/main/mel_band_roformer_kim-0.2B-v1.0-F16.gguf"),
)

MRT_CPP_VERSION = "v0.4.0"
MRT_CPP_RUNTIME_ASSETS = {
    ("windows", "x86_64"): (
        (
            f"https://github.com/betweentwomidnights/mrt.cpp/releases/download/{MRT_CPP_VERSION}/darius-{MRT_CPP_VERSION}-windows-x64-core.zip",
            "27b77fc2bbb97818e274f8a97029710299aaa07448726c3d91938b5659224e5e",
        ),
        (
            f"https://github.com/betweentwomidnights/mrt.cpp/releases/download/{MRT_CPP_VERSION}/darius-{MRT_CPP_VERSION}-windows-x64-cuda.zip",
            "66b25574066f101183d194db8171bff6862366b6172902a154b952d1e3bd8dd0",
        ),
    ),
    ("linux", "x86_64"): (
        (
            f"https://github.com/betweentwomidnights/mrt.cpp/releases/download/{MRT_CPP_VERSION}/darius-{MRT_CPP_VERSION}-linux-x64-core.zip",
            "7cb8b32f91b04800dc1f7412246a0fac459a753d13c0261bf237ff707b3c5e88",
        ),
    ),
}
MRT_CPP_MODELS = (
    ("magenta-realtime-3-base-Q4_K_M.gguf", "https://huggingface.co/thepatch/Magenta-RealTime-3-GGUF/resolve/main/magenta-realtime-3-base-Q4_K_M.gguf"),
    ("spectrostream-mrt3-F32.gguf", "https://huggingface.co/thepatch/Magenta-RealTime-3-GGUF/resolve/main/spectrostream-mrt3-F32.gguf"),
)

ACEMUSIC_CPP_VERSION = "v0.1.11"
ACEMUSIC_CPP_BIN_ASSETS = {
    ("darwin", "arm64"): (
        (
            f"https://github.com/betweentwomidnights/acemusic.cpp/releases/download/{ACEMUSIC_CPP_VERSION}/acemusic-macos-arm64.tar.gz",
            "f5b0059da08c9c9f15a696e50774c6c431b76a3058f058996a59d088a215849b",
        ),
    ),
    ("windows", "x86_64"): (
        (
            f"https://github.com/betweentwomidnights/acemusic.cpp/releases/download/{ACEMUSIC_CPP_VERSION}/acemusic-windows-x64.zip",
            "e97c1cf7da29c5087c180160db8cbaa985d44d1ede095d91bffc1d3bb43e26ae",
        ),
    ),
    ("linux", "x86_64"): (
        (
            f"https://github.com/betweentwomidnights/acemusic.cpp/releases/download/{ACEMUSIC_CPP_VERSION}/acemusic-linux-x64.tar.gz",
            "af334b2069f4d885d162ba00ad3ce4e6aa5f1f645df3c2dfee7d84452980016c",
        ),
    ),
    ("linux", "arm64"): (
        (
            f"https://github.com/betweentwomidnights/acemusic.cpp/releases/download/{ACEMUSIC_CPP_VERSION}/acemusic-linux-arm64.tar.gz",
            "fd7ecb8960e1ef495d8a59503e5aa71b8e2ffbed202b31cf8c4653124ca5c59d",
        ),
    ),
}
ACEMUSIC_WIN_CUDA_OVERLAY = (
    f"https://github.com/betweentwomidnights/acemusic.cpp/releases/download/{ACEMUSIC_CPP_VERSION}/acemusic-{ACEMUSIC_CPP_VERSION}-windows-x64-cuda.zip",
    "643f219dda35629a3bc89234bced7a1af30e192d49c9443f6eda374ac3900ab5",
)
ACEMUSIC_MODEL_REVISION = "65bc2dedd29d98cb30d7158778360ad40d2d3f55"
ACEMUSIC_MODEL_BASE_URL = f"https://huggingface.co/thepatch/ACE-Music-V1-Flash-GGUF/resolve/{ACEMUSIC_MODEL_REVISION}"
ACEMUSIC_MANIFEST_SHA256 = "e4b839b71cd8f5b78bfc80f80f0e3bf682be0b9809c52ded3c5de2c96c4c1678"
ACEMUSIC_MODEL_FILES = (
    "LICENSE",
    "LICENSE-APACHE-2.0.txt",
    "NOTICE",
    "lm-int8.gguf",
    "lm-int8/tokenizer.json",
    "dit.gguf",
    "dit/tokenizer/tokenizer.json",
    "decoder.gguf",
)

EXTRAS = {
    "stems_native": dict(
        title="Fast stem separation (native, zero Python)",
        modules=[],
        license="MIT (stems.cpp, HTDemucs v4, Kim Mel-Band RoFormer)",
        size="about 615 MB (8 MB binary + 3 MIT F16 models)",
        commands=["separate"],
        what="Native GPU/CPU stem separation (4-stem, 6-stem, Vocals/Instrumental) — 3x faster and 6x lighter on RAM than PyTorch.",
        no_pip=True,
    ),
    "hypnojam_ggml": dict(
        title="HypnoJam Live Accompaniment (NVIDIA CUDA)",
        modules=[],
        license="MIT (mrt.cpp) + CC-BY-4.0 (Google DeepMind MRT3 weights)",
        size="about 2.1 GB (CUDA runtime + quantized MRT3 GGUF models)",
        commands=[],
        what="Real-time Magenta RealTime 3 live accompaniment on Windows/Linux PCs with an NVIDIA CUDA GPU (8 GB+ VRAM).",
        no_pip=True,
        requires_cuda=True,
    ),
    "reference": dict(title="Reference matching", modules=["matchering"], license="GPL-3.0 (matchering)",
                      size="about 150 MB", commands=["reference"],
                      what="Compares your master with a song you want to sound like and says what it would take: level, tone, width."),
    "plugins": dict(title="Your own plug-ins", modules=["pedalboard"], license="GPL-3.0 (pedalboard, from Spotify)",
                    size="about 10 MB", commands=["plugrender", "ab --plugins"],
                    what="Renders tracks through their real VST3 / AU plug-in chains, offline, so a scan and the A/B players hear the plug-ins too."),
    "ml": dict(title="Stem separation and audio to MIDI", modules=["audio_separator", "basic_pitch"],
               license="MIT (audio-separator, basic-pitch); brings PyTorch (BSD) and ONNX Runtime (MIT)",
               size="about 1 GB, plus a 320 MB model fetched the first time stem separation runs", commands=["separate", "midi"],
               what="Splits a finished song into stems (vocals, drums, bass, other), and turns a recorded part into MIDI notes."),
    "ace_flash": dict(title="ACE Music V1 Flash (Native Generative AI)", modules=[],
                      license="MIT (acemusic.cpp) + ACE Music Community License (user-downloaded weights)",
                      size="about 8.3 GB (native binary + verified GGUF models; zero Python)",
                      commands=[],
                      what="Optional 100% local open-weight music generator (acemusic.cpp / ACE-Music-V1-Flash) for full-song & stem generation inside HypnoDAW — zero Python, zero cloud.",
                      no_pip=True),
    # Anthropic's library needs Python 3.10 or newer (pyproject.toml): on 3.9 the extra is the OpenAI-compatible providers
    "assistant": dict(title="The Assistant tab", modules=["anthropic", "openai"] if sys.version_info >= (3, 10) else ["openai"],
                      license="MIT", size="included",
                      commands=[], what="Talks to Claude or any OpenAI-compatible AI service.", included=True),
    "critique": dict(title="The Listener", modules=["openai"], license="MIT", size="included", commands=["critique"],
                     what="Gemini or OpenRouter hears a bounce and gives notes by ear.", included=True),
}

# basic-pitch 0.4 asks for TensorFlow < 2.15.1, which has no build for Python 3.12 (the app's), so pip can't install
# it as published. It ships its model for ONNX Runtime too and uses that when TensorFlow is absent, so the app installs
# its other requirements plus onnxruntime first, then basic-pitch itself without dependencies. (The old resampy it
# needs imports pkg_resources, which setuptools 81 removed. audio-separator imports audioread without listing it:
# librosa 1.0 stopped bringing it.)
SPLIT = {
    "ml": [["audio-separator>=0.30", "audioread", "onnxruntime", "librosa>=0.8.0", "mir-eval>=0.6", "pretty-midi>=0.2.9",
            "resampy>=0.2.2,<0.4.3", "setuptools<81", "scikit-learn", "scipy>=1.4.1", "typing-extensions"],
           ["--no-deps", "basic-pitch>=0.4"]],
}

_jobs = {}                      # extra -> dict(running, ok, log, started, ended)
_lock = threading.Lock()


def bundled():
    """Running from an installer (the Mac app, the Windows setup), not a source checkout."""
    exe = Path(sys.executable).resolve()
    return "Hypnomix.app" in exe.parts or (exe.parent.name.lower() == "python" and (exe.parent.parent / "launcher.pyw").exists())


def base_dir():
    return Path.home() / ".hypnomix" / "extras" / f"py{sys.version_info[0]}{sys.version_info[1]}"


def _user_scheme():
    """The install scheme pip's --user uses. sysconfig.get_preferred_scheme is Python 3.10+: on 3.9 pick it as site does."""
    if hasattr(sysconfig, "get_preferred_scheme"):
        return sysconfig.get_preferred_scheme("user")
    if os.name == "nt":
        return "nt_user"
    if sys.platform == "darwin" and sysconfig.get_config_var("PYTHONFRAMEWORK"):
        return "osx_framework_user"
    return "posix_user"


def site_dir(base=None):
    scheme = _user_scheme()
    return Path(sysconfig.get_path("purelib", scheme, vars={"userbase": str(base or base_dir())}))


def add_to_path():
    """Called on import: make what Setup installed importable. Cheap when nothing was ever installed."""
    try:
        d = site_dir()
        if d.is_dir() and str(d) not in sys.path:
            site.addsitedir(str(d))
    except Exception:
        pass


def requirements(name):
    """The extra's requirements, as HypnoMix's own metadata lists them (pyproject.toml)."""
    out = []
    try:
        reqs = metadata.requires("hypnomix") or []
    except metadata.PackageNotFoundError:
        reqs = []
    for r in reqs:
        spec, _, marker = r.partition(";")
        if re.search(r"""extra\s*==\s*['"]%s['"]""" % re.escape(name), marker):
            out.append(spec.strip())
    return out


def _extra_support(name):
    """Return (supported, reason) for hardware-gated extras so unsupported machines never install silent plugins."""
    if EXTRAS[name].get("requires_cuda"):
        try:
            from hypnomix.app import daw_hypnojam as DHJ
            if DHJ.has_cuda_gpu() and _platform_key() in MRT_CPP_RUNTIME_ASSETS:
                return True, ""
        except Exception:
            pass
        return False, "Needs a Windows or Linux PC with an NVIDIA CUDA GPU (8 GB+ VRAM)"
    return True, ""


def installed(name):
    if name == "stems_native":
        try:
            from hypnomix.ears import separate as ears_separate
            return (
                ears_separate.find_native_binary() is not None
                and all(ears_separate.find_native_model(m) is not None for m in ("4stem", "6stem", "vocals"))
            )
        except Exception:
            return False
    if name == "hypnojam_ggml":
        try:
            from hypnomix.ears import separate as ears_separate
            mdir = ears_separate._hypnomix_home() / "models" / "mrt3"
            bdir = ears_separate._hypnomix_home() / "bin"
            has_rt = any(bdir.glob("*mrt-runtime*")) if bdir.is_dir() else False
            has_models = all((mdir / fname).is_file() for fname, _ in MRT_CPP_MODELS)
            return has_rt and has_models
        except Exception:
            return False
    if name == "ace_flash":
        try:
            from hypnomix.app import daw_ai_audio as DAA
            return DAA.find_acemusic_binary() is not None and DAA.find_acemusic_models_dir() is not None
        except Exception:
            return False
    return all(util.find_spec(m) is not None for m in EXTRAS[name]["modules"])


def hint(name):
    """What to tell someone who runs a command that needs a missing extra."""
    if bundled():
        return f"this needs the optional extra '{name}': in the HypnoMix app click Setup, then Extras, and install \"{EXTRAS[name]['title']}\""
    return f"this needs the optional extra '{name}': in the HypnoMix folder, run: uv pip install -e \".[{name}]\""


def _python():
    py = Path(sys.executable)
    if sys.platform == "win32" and py.name.lower() == "pythonw.exe":
        py = py.with_name("python.exe")
    return str(py)


def _pins():
    """Every package this Python already has, pinned to its version: an extra may add packages, never replace one."""
    seen, lines = set(), []
    mine = str(base_dir())
    for d in metadata.distributions(path=[p for p in sys.path if not p.startswith(mine)]):   # the app's own, not earlier extras
        n = (d.metadata["Name"] or "").lower()
        if n and n not in seen and n != "hypnomix" and d.version:
            seen.add(n)
            lines.append(f"{n}=={d.version}")
    return "\n".join(sorted(lines)) + "\n"


def commands(name):
    """The pip commands for an extra (one, or two for `ml`), and their environment."""
    reqs = requirements(name)
    if not reqs:
        raise ValueError(f"HypnoMix's metadata lists no packages for the extra '{name}'")
    env, base = _env()
    return [base + part for part in SPLIT.get(name, [reqs])], env


def _env():
    env = dict(os.environ)
    env.pop("PYTHONNOUSERSITE", None)
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    if not has_pip() and not bundled():                     # a uv venv has no pip: uv installs into it instead
        uv = shutil.which("uv")
        if not uv:
            raise ValueError("No pip or uv to install with. In a terminal, in the HypnoMix folder: uv pip install -e \".[extra]\"")
        return env, [uv, "pip", "install", "--python", sys.executable]
    cmd = [_python(), "-m", "pip", "install", "--prefer-binary", "--progress-bar", "off", "--no-warn-script-location"]
    if bundled():
        base = base_dir()
        base.mkdir(parents=True, exist_ok=True)
        pins = base / "app-packages.txt"
        pins.write_text(_pins(), encoding="utf-8")
        env["PYTHONUSERBASE"] = str(base)
        cmd += ["--user", "--constraint", str(pins)]
    return env, cmd


def has_pip():
    return util.find_spec("pip") is not None


def can_install():
    return has_pip() or (not bundled() and shutil.which("uv") is not None)


def status():
    rows = []
    for k, e in EXTRAS.items():
        with _lock:
            j = dict(_jobs.get(k, {}))
        supported, unsup_reason = _extra_support(k)
        rows.append(dict(id=k, **{x: e[x] for x in ("title", "license", "size", "commands", "what")},
                         included=bool(e.get("included")), no_pip=bool(e.get("no_pip")),
                         supported=supported, unsupported_reason=unsup_reason, installed=installed(k),
                         running=bool(j.get("running")), ok=j.get("ok"), log=j.get("log", "")[-6000:]))
    return dict(extras=rows, bundled=bundled(), pip=can_install(), where=_tilde(base_dir() if bundled() else sys.prefix))   # home-relative: a screenshot of Setup does not show the account name


def _tilde(p):
    h = str(Path.home())
    return "~" + str(p)[len(h):] if str(p).startswith(h + os.sep) else str(p)


def _show(cmd):
    return "$ " + " ".join(c if " " not in c else f'"{c}"' for c in cmd) + "\n"


INSTALL_TIMEOUT = 90 * 60      # seconds one pip step may take (`ml` downloads about 1 GB); a stuck one is stopped
LOG_KEEP = 200_000             # characters of pip's output kept per extra (the page shows the last 6000)


def _log(job, text):
    with _lock:
        job["log"] = (job["log"] + text)[-LOG_KEEP:]


def _run(name, cmds, env):
    job = _jobs[name]
    kw = dict(creationflags=0x08000000) if sys.platform == "win32" else {}       # CREATE_NO_WINDOW
    ok = True
    try:
        for i, cmd in enumerate(cmds):
            if i:
                _log(job, _show(cmd))
            p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1, **kw)
            timed_out = threading.Event()

            def _stop(p=p, timed_out=timed_out):
                timed_out.set()
                p.kill()
            watchdog = threading.Timer(INSTALL_TIMEOUT, _stop)
            watchdog.daemon = True
            watchdog.start()
            try:
                for line in p.stdout:
                    _log(job, line)
                p.wait()
            finally:
                watchdog.cancel()
                if p.poll() is None:                # an error while reading: never leave pip running on its own
                    p.kill()
                    p.wait()
                p.stdout.close()
            if timed_out.is_set():
                _log(job, f"\nStopped: this step took longer than {INSTALL_TIMEOUT // 60} minutes. Check the internet connection, then try again.\n")
            if p.returncode != 0:
                ok = False
                break
    except Exception as e:
        ok = False
        _log(job, f"\n{e}\n")
    if ok:
        add_to_path()
        import importlib
        importlib.invalidate_caches()
        ok = installed(name)
        if not ok:
            _log(job, "\npip finished, but the extra still can't be imported. Quit and reopen the app, then check again.\n")
    with _lock:
        job.update(running=False, ok=ok, ended=time.time())


def _platform_key():
    sysname = platform.system().lower()
    mach = platform.machine().lower()
    if mach in ("amd64", "x86_64"):
        arch = "x86_64"
    elif mach in ("arm64", "aarch64"):
        arch = "arm64"
    else:
        arch = mach
    return (sysname, arch)


def _download_file(url, dest, job, expected_sha256=None, timeout=120):
    if not str(url).startswith("https://"):
        raise ValueError(f"refusing non-HTTPS download URL: {url}")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    req = urllib.request.Request(url, headers={"User-Agent": "HypnoDAW-Setup/1.0"})
    written = 0
    last_mb = -1
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(part, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            while True:
                chunk = resp.read(131072)
                if not chunk:
                    break
                fh.write(chunk)
                h.update(chunk)
                written += len(chunk)
                mb = written // (10 * 1024 * 1024)
                if mb != last_mb and mb > 0:
                    last_mb = mb
                    pct = f" ({100 * written // total}%)" if total > 0 else ""
                    _log(job, f"  {dest.name}: {written / (1024 * 1024):.1f} MB{pct}\n")
        digest = h.hexdigest().lower()
        if expected_sha256 and digest != expected_sha256.lower():
            raise ValueError(f"SHA-256 mismatch for {dest.name}: got {digest}, expected {expected_sha256}")
        part.replace(dest)
        _log(job, f"  saved {dest.name} ({written / (1024 * 1024):.1f} MB)\n")
        return dest
    except BaseException:
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass
        raise


def _extract_stems_zip(zip_path, bin_dir, job):
    bin_dir = Path(bin_dir)
    bin_dir.mkdir(parents=True, exist_ok=True)
    want_names = {"stems-split", "stems-split.exe"}
    lib_exts = (".dylib", ".dll", ".so")
    extracted = []
    with zipfile.ZipFile(str(zip_path), "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            parts = Path(info.filename).parts
            if any(p in ("..", "") or p.startswith("/") or ":" in p for p in parts):
                raise ValueError(f"unsafe path in archive: {info.filename}")
            base = Path(info.filename).name
            if base in want_names or any(base.endswith(ext) or f"{ext}." in base for ext in lib_exts):
                target = bin_dir / base
                with zf.open(info, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if base in want_names and os.name != "nt":
                    target.chmod(0o755)
                extracted.append(base)
    if not any(n in want_names for n in extracted):
        raise RuntimeError(f"archive {zip_path.name} did not contain stems-split")
    _log(job, f"  installed {', '.join(sorted(extracted))} -> {bin_dir}\n")


def _run_stems_native(name):
    job = _jobs[name]
    ok = True
    try:
        from hypnomix.ears import separate as ears_separate
        bin_dir = ears_separate._hypnomix_home() / "bin"
        models_dir = ears_separate.native_models_dir()
        models_dir.mkdir(parents=True, exist_ok=True)

        if ears_separate.find_native_binary() is not None:
            _log(job, f"stems-split binary already installed at {ears_separate.find_native_binary()}\n")
        else:
            pkey = _platform_key()
            asset = STEMS_CPP_BIN_ASSETS.get(pkey)
            if not asset:
                raise RuntimeError(f"no prebuilt stems.cpp binary for {pkey[0]}/{pkey[1]}")
            url, sha = asset
            _log(job, f"Downloading stems.cpp {STEMS_CPP_VERSION} ({pkey[0]}/{pkey[1]})...\n")
            with tempfile.TemporaryDirectory(prefix="hypnomix-stems-dl-") as td:
                zpath = _download_file(url, Path(td) / Path(url).name, job, expected_sha256=sha)
                _extract_stems_zip(zpath, bin_dir, job)

        for fname, url in STEMS_CPP_MODELS:
            dest = models_dir / fname
            if dest.is_file() and dest.stat().st_size > 0:
                _log(job, f"Model already present: {fname}\n")
                continue
            _log(job, f"Downloading {fname}...\n")
            _download_file(url, dest, job)

        ok = installed(name)
        if ok:
            _log(job, "Native stem separation is ready.\n")
        else:
            _log(job, "Download finished, but stems-split or one of the models could not be verified.\n")
    except Exception as e:
        ok = False
        _log(job, f"\n{e}\n")
    with _lock:
        job.update(running=False, ok=ok, ended=time.time())


def _extract_runtime_libs(zip_path, bin_dir, job):
    bin_dir = Path(bin_dir)
    bin_dir.mkdir(parents=True, exist_ok=True)
    lib_exts = (".dylib", ".dll", ".so")
    extracted = []
    with zipfile.ZipFile(str(zip_path), "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            parts = Path(info.filename).parts
            if any(p in ("..", "") or p.startswith("/") or ":" in p for p in parts):
                raise ValueError(f"unsafe path in archive: {info.filename}")
            base = Path(info.filename).name
            if any(base.endswith(ext) or f"{ext}." in base for ext in lib_exts):
                target = bin_dir / base
                with zf.open(info, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted.append(base)
    _log(job, f"  installed {len(extracted)} runtime libraries -> {bin_dir}\n")


def _run_hypnojam_ggml(name):
    job = _jobs[name]
    ok = True
    try:
        from hypnomix.ears import separate as ears_separate
        bin_dir = ears_separate._hypnomix_home() / "bin"
        models_dir = ears_separate._hypnomix_home() / "models" / "mrt3"
        models_dir.mkdir(parents=True, exist_ok=True)

        pkey = _platform_key()
        assets = MRT_CPP_RUNTIME_ASSETS.get(pkey)
        if not assets:
            raise RuntimeError(f"no prebuilt mrt.cpp CUDA runtime for {pkey[0]}/{pkey[1]}")

        with tempfile.TemporaryDirectory(prefix="hypnomix-mrt3-dl-") as td:
            for url, sha in assets:
                _log(job, f"Downloading {Path(url).name}...\n")
                zpath = _download_file(url, Path(td) / Path(url).name, job, expected_sha256=sha)
                _extract_runtime_libs(zpath, bin_dir, job)

        for fname, url in MRT_CPP_MODELS:
            dest = models_dir / fname
            if dest.is_file() and dest.stat().st_size > 0:
                _log(job, f"Model already present: {fname}\n")
                continue
            _log(job, f"Downloading {fname}...\n")
            _download_file(url, dest, job)

        ok = installed(name)
        if ok:
            _log(job, "HypnoJam NVIDIA CUDA runtime and MRT3 GGUF models are ready.\n")
        else:
            _log(job, "Download finished, but the runtime or one of the MRT3 models could not be verified.\n")
    except Exception as e:
        ok = False
        _log(job, f"\n{e}\n")
    with _lock:
        job.update(running=False, ok=ok, ended=time.time())


def _extract_acemusic_archive(archive_path, dest_dir, job):
    archive_path = Path(archive_path)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    extracted = []
    if archive_path.name.endswith(".zip"):
        with zipfile.ZipFile(str(archive_path), "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                parts = Path(info.filename).parts
                if any(p in ("..", "") or p.startswith("/") or ":" in p for p in parts):
                    raise ValueError(f"unsafe path in archive: {info.filename}")
                base = Path(info.filename).name
                target = dest_dir / base
                with zf.open(info, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if os.name != "nt" and base.startswith("acemusic"):
                    target.chmod(0o755)
                extracted.append(base)
    elif archive_path.name.endswith(".tar.gz") or archive_path.name.endswith(".tgz"):
        with tarfile.open(str(archive_path), "r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                parts = Path(member.name).parts
                if any(p in ("..", "") or p.startswith("/") or ":" in p for p in parts):
                    raise ValueError(f"unsafe path in archive: {member.name}")
                base = Path(member.name).name
                target = dest_dir / base
                src = tf.extractfile(member)
                if src is None:
                    continue
                with src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if os.name != "nt" and (member.mode & 0o111 or base.startswith("acemusic")):
                    target.chmod(0o755)
                extracted.append(base)
    else:
        raise ValueError(f"unsupported archive format: {archive_path.name}")
    _log(job, f"  installed {len(extracted)} files -> {dest_dir}\n")


def _run_ace_flash(name):
    job = _jobs[name]
    ok = True
    try:
        from hypnomix.ears import separate as ears_separate
        from hypnomix.app import daw_hypnojam as DHJ
        bin_dir = ears_separate._hypnomix_home() / "bin" / "acemusic"
        models_root = ears_separate._hypnomix_home() / "models" / "ace-music-v1-flash" / "models"
        models_root.mkdir(parents=True, exist_ok=True)

        pkey = _platform_key()
        assets = list(ACEMUSIC_CPP_BIN_ASSETS.get(pkey) or ())
        if not assets:
            raise RuntimeError(f"no prebuilt acemusic.cpp binary for {pkey[0]}/{pkey[1]}")
        if pkey == ("windows", "x86_64") and DHJ.has_cuda_gpu():
            assets.append(ACEMUSIC_WIN_CUDA_OVERLAY)

        with tempfile.TemporaryDirectory(prefix="hypnomix-acemusic-dl-") as td:
            for url, sha in assets:
                _log(job, f"Downloading {Path(url).name}...\n")
                apath = _download_file(url, Path(td) / Path(url).name, job, expected_sha256=sha)
                _extract_acemusic_archive(apath, bin_dir, job)

            _log(job, "Downloading and verifying ACE Music V1 Flash checksum manifest...\n")
            manifest_path = _download_file(
                f"{ACEMUSIC_MODEL_BASE_URL}/SHA256SUMS",
                Path(td) / "SHA256SUMS",
                job,
                expected_sha256=ACEMUSIC_MANIFEST_SHA256,
            )
            checksums = {}
            for line in manifest_path.read_text(encoding="utf-8", errors="replace").splitlines():
                parts = line.strip().split()
                if len(parts) >= 2:
                    checksums[parts[1].lstrip("*")] = parts[0].lower()

            for rel in ACEMUSIC_MODEL_FILES:
                expected_sha = checksums.get(rel)
                if not expected_sha:
                    raise ValueError(f"missing checksum for {rel} in SHA256SUMS manifest")
                dest = models_root / rel
                if dest.is_file() and dest.stat().st_size > 0:
                    _log(job, f"Model file already present: {rel}\n")
                    continue
                _log(job, f"Downloading {rel}...\n")
                _download_file(f"{ACEMUSIC_MODEL_BASE_URL}/{rel}", dest, job, expected_sha256=expected_sha, timeout=300)

        ok = installed(name)
        if ok:
            _log(job, "ACE Music V1 Flash (acemusic.cpp) is ready.\n")
        else:
            _log(job, "Download finished, but acemusic-generate or model files could not be verified.\n")
    except Exception as e:
        ok = False
        _log(job, f"\n{e}\n")
    with _lock:
        job.update(running=False, ok=ok, ended=time.time())


def install(name):
    if name not in EXTRAS or EXTRAS[name].get("included"):
        raise ValueError(f"no extra to install called '{name}'")
    supported, unsup_reason = _extra_support(name)
    if not supported:
        raise ValueError(unsup_reason or f"'{name}' is not supported on this computer")
    is_native = bool(EXTRAS[name].get("no_pip"))
    if not is_native:
        if not can_install() and not bundled():
            raise ValueError(f"No pip or uv to install with. In a terminal, in the HypnoMix folder: uv pip install -e \".[{name}]\"")
        if not can_install():
            raise ValueError("This copy of the app has no pip to install extras with. Download the newest installer from "
                             "hypnomix.bradfieldenterprises.org/download/ and install it over this one.")
    with _lock:                                  # check and claim in one step: two quick clicks start one install, not two
        if _jobs.get(name, {}).get("running"):
            busy = True
        else:
            busy = False
            _jobs[name] = dict(running=True, ok=None, started=time.time(), log="")
    if busy:
        return status()
    if is_native and name == "stems_native":
        _log(_jobs[name], f"Installing native stem separation (stems.cpp {STEMS_CPP_VERSION})...\n")
        threading.Thread(target=_run_stems_native, args=(name,), daemon=True).start()
        return status()
    if is_native and name == "hypnojam_ggml":
        _log(_jobs[name], f"Installing HypnoJam NVIDIA CUDA runtime (mrt.cpp {MRT_CPP_VERSION})...\n")
        threading.Thread(target=_run_hypnojam_ggml, args=(name,), daemon=True).start()
        return status()
    if is_native and name == "ace_flash":
        _log(_jobs[name], f"Installing ACE Music V1 Flash (acemusic.cpp {ACEMUSIC_CPP_VERSION})...\n")
        threading.Thread(target=_run_ace_flash, args=(name,), daemon=True).start()
        return status()
    try:
        cmds, env = commands(name)
    except BaseException:
        with _lock:
            _jobs.pop(name, None)
        raise
    with _lock:
        _jobs[name]["log"] = _show(cmds[0])
    threading.Thread(target=_run, args=(name, cmds, env), daemon=True).start()
    return status()
