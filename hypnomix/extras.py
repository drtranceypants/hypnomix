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
import hashlib, os, platform, re, shutil, site, subprocess, sys, sysconfig, tempfile, threading, time, urllib.request, zipfile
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
    ("htdemucs-42M-v1.0-F16.gguf", "https://huggingface.co/thepatch/htdemucs-GGUF/resolve/2108da44a1102a16b96046977fd4c079435a072c/htdemucs-42M-v1.0-F16.gguf"),
    ("htdemucs_6s-27M-v1.0-F16.gguf", "https://huggingface.co/thepatch/htdemucs-GGUF/resolve/2108da44a1102a16b96046977fd4c079435a072c/htdemucs_6s-27M-v1.0-F16.gguf"),
    ("mel_band_roformer_kim-0.2B-v1.0-F16.gguf", "https://huggingface.co/thepatch/mel-band-roformer-kim-GGUF/resolve/c94578e0fc8b280270cdb47e7e4822d6c76e1331/mel_band_roformer_kim-0.2B-v1.0-F16.gguf"),
)

MRT_CPP_VERSION = "v0.5.0"
MRT_CPP_RUNTIME_ASSETS = {
    ("darwin", "arm64"): (
        (
            f"https://github.com/betweentwomidnights/mrt.cpp/releases/download/{MRT_CPP_VERSION}/darius-{MRT_CPP_VERSION}-macos-arm64.zip",
            "7539866c8aa65ddcc2a4cddf5f1dfa28d8151c65ad6fc00b08e1f36dc4fea6ef",
        ),
    ),
    ("windows", "x86_64"): (
        (
            f"https://github.com/betweentwomidnights/mrt.cpp/releases/download/{MRT_CPP_VERSION}/darius-{MRT_CPP_VERSION}-windows-x64-core.zip",
            "e54d1bcc5e364f791f8591152b5fb1189d94b2042e3846e71db4600c0c86813c",
        ),
        (
            f"https://github.com/betweentwomidnights/mrt.cpp/releases/download/{MRT_CPP_VERSION}/darius-{MRT_CPP_VERSION}-windows-x64-cuda.zip",
            "b83ad95b1ee0a7b28fc0bed2adcd3709d8804be4cfc6830ac3801494f899b22c",
        ),
    ),
    ("linux", "x86_64"): (
        (
            f"https://github.com/betweentwomidnights/mrt.cpp/releases/download/{MRT_CPP_VERSION}/darius-{MRT_CPP_VERSION}-linux-x64-core.zip",
            "56a8494fb0ab562c4e2d563367a162da88179fb362ee2bfb948eb2c43e1d909f",
        ),
        (
            f"https://github.com/betweentwomidnights/mrt.cpp/releases/download/{MRT_CPP_VERSION}/darius-{MRT_CPP_VERSION}-linux-x64-vulkan.zip",
            "b16faf4fd2a17ec1eb4048b02a0f958e7e2d24c18fb79ee58962ca8d90481434",
        ),
    ),
    ("linux", "arm64"): (
        (
            f"https://github.com/betweentwomidnights/mrt.cpp/releases/download/{MRT_CPP_VERSION}/darius-{MRT_CPP_VERSION}-linux-arm64-core.zip",
            "88f3753039ea252c80c0530edbe32044d4b6557b86994ff7289aa36228b6f196",
        ),
        (
            f"https://github.com/betweentwomidnights/mrt.cpp/releases/download/{MRT_CPP_VERSION}/darius-{MRT_CPP_VERSION}-linux-arm64-vulkan.zip",
            "c89ca30e7d8c83db9402778b5b011185fdd3dad237b4884a460a02aaa2893294",
        ),
    ),
}
MRT_CPP_WINDOWS_VULKAN_ASSET = (
    f"https://github.com/betweentwomidnights/mrt.cpp/releases/download/{MRT_CPP_VERSION}/darius-{MRT_CPP_VERSION}-windows-x64-vulkan.zip",
    "57fe21a3d695a672f0e73ea32e261d6699707aa3ebe26e4d9866ebc1af063913",
)
MRT_CPP_MODELS = (
    ("magenta-realtime-3-base-Q4_K_M.gguf", "https://huggingface.co/thepatch/Magenta-RealTime-3-GGUF/resolve/c9924b9df4d30ead750c178499b590736fa69891/magenta-realtime-3-base-Q4_K_M.gguf"),
    ("spectrostream-mrt3-F32.gguf", "https://huggingface.co/thepatch/Magenta-RealTime-3-GGUF/resolve/c9924b9df4d30ead750c178499b590736fa69891/spectrostream-mrt3-F32.gguf"),
)

# The SHA-256 each model file must have. A native program reads these files, so a file that was changed at its source,
# or that arrived cut short, is never kept.
MODEL_SHA256 = {
    "htdemucs-42M-v1.0-F16.gguf": "0531c009533f69d292f71263815d447ce23224062fbf6335db19d3577efb87c7",
    "htdemucs_6s-27M-v1.0-F16.gguf": "37f766646feb272ab022d83f054f0d395f7326915b3edd72535adb7c432aba13",
    "mel_band_roformer_kim-0.2B-v1.0-F16.gguf": "096e097b66367654c9b909979a55cf873a7a4d784f4599d4754ff420492ee139",
    "magenta-realtime-3-base-Q4_K_M.gguf": "9763ff83cb0dc56fe204fa95ffa0cc9207cb6edff71490ac45d664abb52a32c0",
    "spectrostream-mrt3-F32.gguf": "0b50429710294f3340f9e97c4322e1a750d3dc779fc15ecf0154227fe85aa088",
}

EXTRAS = {
    "stems_native": dict(
        title="Fast stem separation",
        modules=[],
        license="MIT (stems.cpp, HTDemucs v4, Kim Mel-Band RoFormer)",
        size="about 615 MB (8 MB binary + 3 MIT F16 models)",
        commands=["separate"],
        what="Splits a finished song into 4 or 6 stems, or into vocals and instrumental. About 3 times faster than the other splitter, with less memory. "
             "Splitting drums or vocals further needs the other one.",
        no_pip=True,
    ),
    "hypnojam_ggml": dict(
        title="HypnoJam AI Bandmate (MRT3 via mrt.cpp)",
        modules=[],
        license="MIT (mrt.cpp v0.5.0) + CC-BY-4.0 (Google DeepMind MRT3 weights)",
        size="about 1.9 GB (mrt.cpp v0.5.0 runtime + quantized MRT3 GGUF models)",
        commands=[],
        what="Magenta RealTime 3 accompaniment on Apple Silicon (Metal), Windows (CUDA/Vulkan), and Linux (Vulkan). "
             "Renders offline bar-aligned accompaniment faster than real time and supports live jamming on Pro/Max Macs and desktop GPUs.",
        no_pip=True,
        requires_mrt_gpu=True,
    ),
    "reference": dict(title="Reference matching", modules=["matchering"], license="GPL-3.0 (matchering)",
                      size="about 150 MB", commands=["reference"],
                      what="Compares your master with a song you want to sound like and says what it would take: level, tone, width."),
    "plugins": dict(title="Your own plug-ins", modules=["pedalboard"], license="GPL-3.0 (pedalboard, from Spotify)",
                    size="about 10 MB", commands=["plugrender", "ab --plugins"],
                    what="Renders tracks through their real VST3 / AU plug-in chains, offline, so a scan and the A/B players hear the plug-ins too."),
    "ml": dict(title="Stem separation and audio to MIDI", modules=["audio_separator", "basic_pitch"],
               license="MIT (audio-separator, basic-pitch); brings PyTorch (BSD) and ONNX Runtime (MIT)",
               size="about 1 GB, plus a model of 70 to 910 MB the first time you use each kind of split", commands=["separate", "midi"],
               what="Splits a finished song into stems, drums into kick, snare, toms and cymbals, and a vocal into lead and backing or without its room. "
                    "Turns a recorded part into MIDI notes."),
    "dettato": dict(title="Multi-instrument audio to MIDI (Dettato)", modules=["dettato"],
                    license="Apache-2.0 (KobiMusic Dettato code & weights); brings PyTorch (BSD)",
                    size="about 120 MB of model weights on first use (plus PyTorch if not already installed)",
                    commands=["midi"],
                    what="Transcribes full mixes or stems locally into separate instrument MIDI tracks and a drum track (Python 3.10+, runs on Apple Silicon MPS, CUDA, or CPU).",
                    requires_py310=True),
    "stem_fission": dict(
        title="Stem Fission (Meta · MIT)",
        modules=["stem_fission"],
        extra_name="stem-fission",
        license="MIT (Meta Stem Fission inference code & model weights); brings PyTorch (BSD)",
        size="weights on first use: v1-Small (~1.8 GB, 4 GB VRAM, ~40x faster), v1-Large (~4.1 GB, 7 GB VRAM), dereverb-v1-Large (~3.6 GB)",
        commands=["separate"],
        what="Meta's MIT-licensed 4-stem separation — v1-Small (~1.8 GB, 4 GB VRAM, ~40x faster) and v1-Large (~4.1 GB, 7 GB VRAM, studio quality) — "
             "plus dedicated vocal de-reverb (dereverb-v1-Large, ~3.6 GB, removes room reverb from isolated vocals). "
             "Requires Python 3.11+; weights never auto-download on startup and are fetched only when you run a Stem Fission split.",
        requires_py311=True,
    ),
    "phaseit": dict(
        title="PhaseIt beat & odd-meter tracking (Apache-2.0)",
        modules=["onnxruntime"],
        license="Apache-2.0 (Alluja LLC PhaseIt v1.0 model & weights); brings ONNX Runtime (MIT)",
        size="about 78.5 MB ONNX model on explicit opt-in download (plus ONNX Runtime)",
        commands=["tempomap"],
        what="Alluja LLC's Apache-2.0 neural beat, downbeat, tempo-ramp, and odd-meter (2/4 through 7/8) tracker via ONNX Runtime "
             "(hypnomix tempomap --backend phaseit, hypnomix.session.phaseit_grid, and /api/daw/phaseit/status). "
             "The ~78.5 MB model never auto-downloads on import or startup and is fetched only when you explicitly download it.",
    ),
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
    pat = re.sub(r"\\?[-_]", "[-_]", re.escape(name))
    for r in reqs:
        spec, _, marker = r.partition(";")
        if re.search(r"""extra\s*==\s*['"]%s['"]""" % pat, marker):
            out.append(spec.strip())
    return out


def _extra_support(name):
    """Return (supported, reason) for hardware-gated or Python-version-gated extras."""
    if EXTRAS[name].get("requires_py311") and sys.version_info < (3, 11):
        return False, "Needs Python 3.11 or newer (included in the HypnoDAW / HypnoMix installers)"
    if EXTRAS[name].get("requires_py310") and sys.version_info < (3, 10):
        return False, "Needs Python 3.10 or newer (included in the HypnoDAW / HypnoMix installers)"
    if EXTRAS[name].get("requires_mrt_gpu") or EXTRAS[name].get("requires_cuda"):
        try:
            from hypnomix.app import daw_hypnojam as DHJ
            pkey = _platform_key()
            if pkey not in MRT_CPP_RUNTIME_ASSETS:
                return False, "Needs an Apple Silicon Mac (Metal) or a Windows/Linux PC with an NVIDIA CUDA or Vulkan GPU"
            if pkey == ("darwin", "arm64"):
                return True, ""
            if DHJ.has_cuda_gpu() or DHJ.has_vulkan_gpu():
                return True, ""
        except Exception:
            pass
        return False, "Needs an Apple Silicon Mac (Metal) or a Windows/Linux PC with an NVIDIA CUDA or Vulkan GPU"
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
    if name == "stem_fission":
        try:
            from hypnomix.ears import separate as ears_separate
            return ears_separate.stem_fission_available()
        except Exception:
            return False
    return all(util.find_spec(m) is not None for m in EXTRAS[name]["modules"])


def hint(name):
    """What to tell someone who runs a command that needs a missing extra."""
    if bundled():
        return f"this needs the optional extra '{name}': open Setup in the app, then Extras, and install \"{EXTRAS[name]['title']}\""
    extra_key = EXTRAS[name].get("extra_name", name)
    return f"this needs the optional extra '{name}': in the HypnoMix folder, run: uv pip install -e \".[{extra_key}]\""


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


def _download_file(url, dest, job, expected_sha256, timeout=120):
    if not str(url).startswith("https://"):
        raise ValueError(f"refusing non-HTTPS download URL: {url}")
    if not expected_sha256:
        raise ValueError(f"refusing a download without a known SHA-256: {url}")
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
        if digest != expected_sha256.lower():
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
            _download_file(url, dest, job, expected_sha256=MODEL_SHA256[fname])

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
    lib_exts = (".dylib", ".dll", ".so", ".metallib")
    exe_names = {"mrt-generate", "mrt-generate.exe", "darius-server", "darius-server.exe"}
    extracted = []
    with zipfile.ZipFile(str(zip_path), "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            parts = Path(info.filename).parts
            if any(p in ("..", "") or p.startswith("/") or ":" in p for p in parts):
                raise ValueError(f"unsafe path in archive: {info.filename}")
            base = Path(info.filename).name
            is_lib = any(base.endswith(ext) or f"{ext}." in base for ext in lib_exts)
            is_exe = base.lower() in exe_names
            if is_lib or is_exe:
                target = bin_dir / base
                with zf.open(info, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if is_exe and os.name != "nt":
                    target.chmod(0o755)
                extracted.append(base)
    _log(job, f"  installed {len(extracted)} runtime files -> {bin_dir}\n")


def _select_mrt_runtime_assets(pkey):
    """Select the prebuilt mrt.cpp v0.5.0 archive list for the host platform & GPU backend."""
    assets = MRT_CPP_RUNTIME_ASSETS.get(pkey)
    if not assets:
        return None
    if pkey == ("windows", "x86_64") and len(assets) >= 2:
        try:
            from hypnomix.app import daw_hypnojam as DHJ
            if not DHJ.has_cuda_gpu() and DHJ.has_vulkan_gpu():
                return (assets[0], MRT_CPP_WINDOWS_VULKAN_ASSET)
        except Exception:
            pass
    return assets


def _run_hypnojam_ggml(name):
    job = _jobs[name]
    ok = True
    try:
        from hypnomix.ears import separate as ears_separate
        bin_dir = ears_separate._hypnomix_home() / "bin"
        models_dir = ears_separate._hypnomix_home() / "models" / "mrt3"
        models_dir.mkdir(parents=True, exist_ok=True)

        pkey = _platform_key()
        assets = _select_mrt_runtime_assets(pkey)
        if not assets:
            raise RuntimeError(f"no prebuilt mrt.cpp runtime for {pkey[0]}/{pkey[1]}")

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
            _download_file(url, dest, job, expected_sha256=MODEL_SHA256[fname])

        ok = installed(name)
        if ok:
            _log(job, "HypnoJam mrt.cpp v0.5.0 runtime and MRT3 GGUF models are ready.\n")
        else:
            _log(job, "Download finished, but the runtime or one of the MRT3 models could not be verified.\n")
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
        _log(_jobs[name], f"Installing HypnoJam runtime (mrt.cpp {MRT_CPP_VERSION})...\n")
        threading.Thread(target=_run_hypnojam_ggml, args=(name,), daemon=True).start()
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
