"""Programs HypnoMix calls that are not Python packages, and the one plain sentence for when one is missing.

    rubberband_path()       the `rubberband` program on this computer, or None
    add_bundled_bin()       in the installed app, put its own programs folder (ffmpeg, rubberband) first on PATH
    need_rubberband()       its path; raises MissingToolError (cli.main() prints the sentence, exit code 2) when it is missing
"""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def no_window_kwargs():
    """Subprocess keyword args that prevent console window flashes on Windows."""
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform == "win32" else {}


class MissingToolError(RuntimeError):
    """A program HypnoMix needs is not installed: the message says how to get it on this computer."""


def rubberband_how():
    """How to get Rubber Band on this operating system."""
    sysname = platform.system()
    if sysname == "Darwin":
        return "install it with `brew install rubberband`"
    if sysname == "Windows":
        return ("download the free Rubber Band command-line program from breakfastquay.com/rubberband, unzip it and "
                "add its folder to your PATH")
    return "install it with your package manager (for example `sudo apt install rubberband-cli`)"


def bundled_bin(exe=None):
    """The installed app's own programs folder, or None in a source checkout.

    Mac: Hypnomix.app/Contents/Resources/{python/bin/python3, bin/}; Windows: <app>/{python/python.exe, bin/}.
    Only a `bin` folder that sits beside the app's `python` folder and holds ffmpeg or rubberband counts."""
    try:
        exe = Path(exe or sys.executable).resolve()
    except OSError:
        return None
    for d in (exe.parents[2] / "bin" if len(exe.parents) > 2 else None, exe.parent.parent / "bin"):
        if d is None or not (d.parent / "python").is_dir():
            continue
        if any((d / n).is_file() for n in ("ffmpeg", "ffmpeg.exe", "rubberband", "rubberband.exe")):
            return d
    return None


def add_bundled_bin(exe=None, environ=None):
    """Put the installed app's programs folder first on PATH, so every command finds the bundled Rubber Band and ffmpeg
    by name, from the window, a Terminal or a worker. No-op in a source checkout or when it is already there."""
    environ = os.environ if environ is None else environ
    d = bundled_bin(exe)
    if d is None:
        return None
    parts = [x for x in environ.get("PATH", "").split(os.pathsep) if x]
    if str(d) not in parts:
        environ["PATH"] = os.pathsep.join([str(d)] + parts)
    return d


def rubberband_path():
    return shutil.which("rubberband")


def need_rubberband(what="this"):
    """The path of the `rubberband` program. Missing: MissingToolError with one sentence that says how to get it."""
    p = rubberband_path()
    if not p:
        raise MissingToolError(f"{what} needs Rubber Band (the `rubberband` program), which is not installed: "
                               f"{rubberband_how()}, then run this again")
    return p
