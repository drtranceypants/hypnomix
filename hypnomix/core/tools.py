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


def stop_process(proc):
    """End a program now, with everything it started, and wait until it is gone.

    On Windows `terminate` ends that one process only. When the program was started through a wrapper (a .cmd file, the
    python.exe of a venv), the one behind it would run on and keep its files open, so they could not be deleted:
    taskkill /T ends both. It goes first, because it finds the children through the parent.
    """
    if proc.poll() is None and sys.platform == "win32":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5, **no_window_kwargs())
            proc.wait(timeout=2.0)
        except (OSError, subprocess.SubprocessError):
            pass                        # no taskkill, or it did not end: the ordinary way below
    for stop in (proc.terminate, proc.kill):
        if proc.poll() is not None:
            return
        try:
            stop()
            proc.wait(timeout=2.0)
        except (OSError, subprocess.SubprocessError):
            pass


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
    except (OSError, RuntimeError):              # RuntimeError: a loop of links (Python before 3.13)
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


_DUR = r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)"
_SR = r"Stream #\S+.*?Audio:.*?(\d{4,6}) Hz"
_VID = r"Stream #\S+.*?Video:\s*([A-Za-z0-9_]+).*?\b(\d{2,6})x(\d{2,6})\b"


def media_info(path, timeout=60):
    """{duration, sample_rate, video: (codec, width, height)} of a media file; a key is None when it can't be read.

    Uses ffprobe when it is installed, otherwise reads what `ffmpeg -i` prints: the installed app bundles ffmpeg
    only (imageio-ffmpeg has no ffprobe), so a computer without Homebrew's ffmpeg has no ffprobe at all."""
    import json
    import re
    out = dict(duration=None, sample_rate=None, video=None)
    fp = shutil.which("ffprobe")
    if fp:
        try:
            r = subprocess.run([fp, "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,"
                                "sample_rate,width,height", "-of", "json", "-i", str(path)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                               **no_window_kwargs())
            d = json.loads(r.stdout or "{}")
            if not isinstance(d, dict):
                raise ValueError("ffprobe output is not a JSON object")
            try:
                out["duration"] = float((d.get("format") or {}).get("duration"))
            except (TypeError, ValueError):
                pass
            for s in d.get("streams") or []:
                if s.get("codec_type") == "audio" and out["sample_rate"] is None and s.get("sample_rate"):
                    out["sample_rate"] = int(float(s["sample_rate"]))
                if s.get("codec_type") == "video" and out["video"] is None and s.get("width"):
                    out["video"] = (s.get("codec_name"), int(s["width"]), int(s["height"]))
            return out
        except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
            pass                                 # what ffprobe did say is kept; ffmpeg is asked for the rest
    ff = shutil.which("ffmpeg")
    if not ff:
        return out
    try:
        # -nostdin and no stdin: ffmpeg otherwise reads the keyboard, and swallows what was piped to the command
        r = subprocess.run([ff, "-hide_banner", "-nostdin", "-i", str(path)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                           **no_window_kwargs())
    except (OSError, subprocess.SubprocessError):
        return out
    err = r.stderr or ""
    m = re.search(_DUR, err)
    if m:
        out["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(_SR, err)
    if m:
        out["sample_rate"] = int(m.group(1))
    m = re.search(_VID, err)
    if m:
        out["video"] = (m.group(1), int(m.group(2)), int(m.group(3)))
    return out


def need_rubberband(what="this"):
    """The path of the `rubberband` program. Missing: MissingToolError with one sentence that says how to get it."""
    p = rubberband_path()
    if not p:
        raise MissingToolError(f"{what} needs Rubber Band (the `rubberband` program), which is not installed: "
                               f"{rubberband_how()}, then run this again")
    return p
