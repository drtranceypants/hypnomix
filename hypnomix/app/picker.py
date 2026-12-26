"""System file and folder pickers for macOS, Windows and Linux.

One function per kind:
- ``open_file(prompt, filetypes, initial_dir)`` -> path string, or ``None`` on cancel
- ``open_folder(prompt, initial_dir)`` -> path string, or ``None`` on cancel
- ``save_file(prompt, default_name, filetypes, initial_dir)`` -> path string, or ``None`` on cancel

macOS uses ``osascript`` with ``on run argv`` so nothing from the prompt, filter or path is ever pasted into a script
string. Windows uses PowerShell's ``System.Windows.Forms`` dialogs (``OpenFileDialog``, ``FolderBrowserDialog``,
``SaveFileDialog``) in a hidden STA process with arguments passed through the child environment (UTF-16 in Windows,
zero shell-quoting), so it works in the installed Windows app without ``tkinter`` or any extra dependency. Other
platforms fall back to Python's standard-library ``tkinter`` in a subprocess.
"""
import importlib.util
import os
import shutil
import subprocess
import sys

from hypnomix.core import netpath


class PickUnavailable(RuntimeError):
    """The file chooser could not be shown: the caller tells the person to type or paste the path instead."""


_TIMEOUT_S = 900

# The macOS scripts open the chooser at the starting folder when it can, and open it anyway when it cannot (a folder
# that was moved or deleted, a drive that is away): only Cancel (-128) ends them without a path.

_OSA_OPEN_FILE = """\
on run argv
    set p to item 1 of argv
    set d to item 2 of argv
    set exts to {}
    if (count of argv) > 2 then set exts to items 3 thru -1 of argv
    if d is not "" then
        try
            if (count of exts) > 0 then
                return POSIX path of (choose file with prompt p of type exts default location (POSIX file d))
            else
                return POSIX path of (choose file with prompt p default location (POSIX file d))
            end if
        on error errMsg number errNum
            if errNum is -128 then error number -128
        end try
    end if
    if (count of exts) > 0 then
        return POSIX path of (choose file with prompt p of type exts)
    else
        return POSIX path of (choose file with prompt p)
    end if
end run
"""

_OSA_OPEN_FILE_OR_PACKAGE = """\
use framework "AppKit"
use framework "Foundation"
use scripting additions

on run argv
    set p to item 1 of argv
    set d to item 2 of argv
    set panel to current application's NSOpenPanel's openPanel()
    panel's setMessage:p
    panel's setPrompt:"Open"
    panel's setCanChooseFiles:true
    panel's setCanChooseDirectories:true
    panel's setTreatsFilePackagesAsDirectories:false
    panel's setAllowsMultipleSelection:false
    if d is not "" then
        set dirURL to current application's NSURL's fileURLWithPath:d
        panel's setDirectoryURL:dirURL
    end if
    current application's NSApp's activateIgnoringOtherApps:true
    set resp to panel's runModal()
    if resp is (current application's NSModalResponseOK) then
        return ((panel's |URL|()'s |path|()) as text)
    end if
    error number -128
end run
"""

_OSA_OPEN_FOLDER = """\
on run argv
    set p to item 1 of argv
    set d to item 2 of argv
    if d is not "" then
        try
            return POSIX path of (choose folder with prompt p default location (POSIX file d))
        on error errMsg number errNum
            if errNum is -128 then error number -128
        end try
    end if
    return POSIX path of (choose folder with prompt p)
end run
"""

_OSA_SAVE_FILE = """\
on run argv
    set p to item 1 of argv
    set n to item 2 of argv
    set d to item 3 of argv
    if d is not "" then
        try
            if n is not "" then
                return POSIX path of (choose file name with prompt p default name n default location (POSIX file d))
            else
                return POSIX path of (choose file name with prompt p default location (POSIX file d))
            end if
        on error errMsg number errNum
            if errNum is -128 then error number -128
        end try
    end if
    if n is not "" then
        return POSIX path of (choose file name with prompt p default name n)
    else
        return POSIX path of (choose file name with prompt p)
    end if
end run
"""

_PS_OPEN_FILE = (
    "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
    "Add-Type -AssemblyName System.Windows.Forms; "
    "$o = New-Object System.Windows.Forms.Form; $o.TopMost = $true; "
    "$d = New-Object System.Windows.Forms.OpenFileDialog; "
    "$d.Title = $env:HYPNOMIX_PICK_PROMPT; "
    "if ($env:HYPNOMIX_PICK_FILTER) { $d.Filter = $env:HYPNOMIX_PICK_FILTER }; "
    "if ($env:HYPNOMIX_PICK_DIR) { $d.InitialDirectory = $env:HYPNOMIX_PICK_DIR }; "
    "try { if ($d.ShowDialog($o) -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($d.FileName) } } "
    "finally { $d.Dispose(); $o.Dispose() }"
)

_PS_OPEN_FOLDER = (
    "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
    "Add-Type -AssemblyName System.Windows.Forms; "
    "$o = New-Object System.Windows.Forms.Form; $o.TopMost = $true; "
    "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
    "$d.Description = $env:HYPNOMIX_PICK_PROMPT; "
    "if ($env:HYPNOMIX_PICK_DIR) { $d.SelectedPath = $env:HYPNOMIX_PICK_DIR }; "
    "try { if ($d.ShowDialog($o) -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($d.SelectedPath) } } "
    "finally { $d.Dispose(); $o.Dispose() }"
)

_PS_SAVE_FILE = (
    "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
    "Add-Type -AssemblyName System.Windows.Forms; "
    "$o = New-Object System.Windows.Forms.Form; $o.TopMost = $true; "
    "$d = New-Object System.Windows.Forms.SaveFileDialog; "
    "$d.Title = $env:HYPNOMIX_PICK_PROMPT; "
    "if ($env:HYPNOMIX_PICK_FILTER) { $d.Filter = $env:HYPNOMIX_PICK_FILTER }; "
    "if ($env:HYPNOMIX_PICK_DIR) { $d.InitialDirectory = $env:HYPNOMIX_PICK_DIR }; "
    "if ($env:HYPNOMIX_PICK_NAME) { $d.FileName = $env:HYPNOMIX_PICK_NAME }; "
    "try { if ($d.ShowDialog($o) -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($d.FileName) } } "
    "finally { $d.Dispose(); $o.Dispose() }"
)

_TK_SCRIPT = r"""
import json, os, sys
try:
    import tkinter
    from tkinter import filedialog
except Exception as e:
    sys.stderr.write("tkinter is not installed (%s)" % e)
    sys.exit(3)
kind = os.environ.get("HYPNOMIX_PICK_KIND", "open_file")
prompt = os.environ.get("HYPNOMIX_PICK_PROMPT", "")
initial_dir = os.environ.get("HYPNOMIX_PICK_DIR", "") or None
default_name = os.environ.get("HYPNOMIX_PICK_NAME", "") or None
raw_types = os.environ.get("HYPNOMIX_PICK_TYPES", "")
filetypes = [tuple(x) for x in json.loads(raw_types)] if raw_types else None
try:
    root = tkinter.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    kw = {"title": prompt}
    if initial_dir:
        kw["initialdir"] = initial_dir
    if kind == "open_folder":
        p = filedialog.askdirectory(**kw)
    elif kind == "save_file":
        if default_name:
            kw["initialfile"] = default_name
        if filetypes:
            kw["filetypes"] = filetypes
        p = filedialog.asksaveasfilename(**kw)
    else:
        if filetypes:
            kw["filetypes"] = filetypes
        p = filedialog.askopenfilename(**kw)
except Exception as e:
    sys.stderr.write("no window could be opened (%s)" % e)
    sys.exit(4)
sys.stdout.write(p or "")
"""


def _clean_ext(ext):
    """Normalise an extension such as '*.wav', '.wav' or 'wav' to 'wav'."""
    e = str(ext).strip()
    if e.startswith("*"):
        e = e[1:]
    if e.startswith("."):
        e = e[1:]
    return e


def _macos_extensions(filetypes):
    """Flatten [(label, exts), ...] into unique bare extensions for AppleScript 'of type'."""
    out = []
    for _, exts in (filetypes or ()):
        if isinstance(exts, str):
            exts = exts.split()
        for ext in exts:
            e = _clean_ext(ext)
            if e and e != "*" and e not in out:
                out.append(e)
    return out


def _windows_filter(filetypes):
    """Build a System.Windows.Forms Filter string from [(label, exts), ...], ending with All files."""
    if not filetypes:
        return "All files (*.*)|*.*"
    parts = []
    has_all = False
    for label, exts in filetypes:
        if isinstance(exts, str):
            exts = exts.split()
        globs = []
        for ext in exts:
            e = _clean_ext(ext)
            if e == "*":
                globs.append("*.*")
                has_all = True
            elif e:
                globs.append(f"*.{e}")
        if globs:
            safe_label = str(label).replace("|", "/")
            parts.append(f"{safe_label}|{';'.join(globs)}")
    if not has_all:
        parts.append("All files (*.*)|*.*")
    return "|".join(parts)


def _tk_filetypes(filetypes):
    """Build tkinter filetypes list [(label, '*.a *.b'), ...]."""
    if not filetypes:
        return None
    out = []
    for label, exts in filetypes:
        if isinstance(exts, str):
            exts = exts.split()
        globs = [("*.*" if _clean_ext(e) == "*" else f"*.{_clean_ext(e)}") for e in exts if _clean_ext(e)]
        if globs:
            out.append((str(label), " ".join(globs)))
    return out or None


def _powershell_exe():
    """Path to Windows PowerShell, or None when not found: PATH first, then its fixed place under the Windows folder."""
    found = shutil.which("powershell.exe") or shutil.which("powershell")
    if found:
        return found
    fixed = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return fixed if os.path.isfile(fixed) else None


def available():
    """Whether a system file chooser can open here: osascript on macOS, PowerShell on Windows, tkinter elsewhere."""
    if sys.platform == "darwin":
        return True
    if sys.platform == "win32":
        return _powershell_exe() is not None
    try:
        return importlib.util.find_spec("tkinter") is not None
    except (ImportError, ValueError):
        return False


def _run_osascript(script, args):
    cmd = ["osascript", "-e", script, "--", *[str(a) for a in args]]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_TIMEOUT_S,
                           stdin=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:      # ValueError: a NUL character in the prompt or a path
        raise PickUnavailable(f"the file chooser could not be opened ({e}): type or paste the path in the Path box instead")
    if r.returncode == 0:
        return r.stdout.rstrip("\r\n") or None
    if "-128" in r.stderr:                                                   # the person pressed Cancel
        return None
    raise PickUnavailable(f"macOS did not open its file chooser ({r.stderr.strip()[:160]}): type or paste the path in the Path box instead")


def _run_powershell(script, env_vars):
    ps = _powershell_exe()
    if not ps:
        raise PickUnavailable("Windows PowerShell is not available here: type or paste the path in the Path box instead")
    cmd = [ps, "-NoProfile", "-NonInteractive", "-STA", "-WindowStyle", "Hidden", "-Command", script]
    env = os.environ.copy()
    env.update({k: str(v) for k, v in env_vars.items()})
    kw = dict(capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_TIMEOUT_S, env=env,
              stdin=subprocess.DEVNULL)
    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if no_win:
        kw["creationflags"] = no_win
    try:
        r = subprocess.run(cmd, **kw)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        raise PickUnavailable(f"the file chooser could not be opened ({e}): type or paste the path in the Path box instead")
    if r.returncode != 0:
        raise PickUnavailable(f"Windows did not open its file chooser ({r.stderr.strip()[:160] or 'it did not start'}): "
                              "type or paste the path in the Path box instead")
    return r.stdout.rstrip("\r\n") or None


def _run_tk(kind, prompt, initial_dir=None, default_name=None, filetypes=None):
    import json
    env = os.environ.copy()
    env["HYPNOMIX_PICK_KIND"] = kind
    env["HYPNOMIX_PICK_PROMPT"] = str(prompt or "")
    env["HYPNOMIX_PICK_DIR"] = str(initial_dir) if initial_dir else ""
    env["HYPNOMIX_PICK_NAME"] = str(default_name) if default_name else ""
    tk_types = _tk_filetypes(filetypes)
    env["HYPNOMIX_PICK_TYPES"] = json.dumps(tk_types) if tk_types else ""
    try:
        r = subprocess.run([sys.executable, "-c", _TK_SCRIPT], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=_TIMEOUT_S, env=env, stdin=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        raise PickUnavailable(f"the file chooser could not be opened ({e}): type or paste the path in the Path box instead")
    if r.returncode != 0:
        raise PickUnavailable(f"the file chooser is not available here ({r.stderr.strip()[:160] or 'it did not start'}): "
                              "type or paste the path in the Path box instead")
    return r.stdout.rstrip("\r\n") or None


def open_file(prompt="Choose a file", filetypes=None, initial_dir=None, *, allow_directories=False):
    """Open the system's file chooser. Returns the chosen path, or None if the person cancelled.

    When ``allow_directories=True`` on macOS, uses AppKit ``NSOpenPanel`` with ``canChooseFiles=true``,
    ``canChooseDirectories=true``, and ``treatsFilePackagesAsDirectories=false`` so DAW packages
    (``.band``, ``.logicx``), session folders, and project files (``.als``, ``.rpp``, ``.dawproject``,
    ``.ardour``) always keep the Open button enabled regardless of Launch Services UTI registration.
    """
    if sys.platform == "darwin":
        if allow_directories:
            return _run_osascript(_OSA_OPEN_FILE_OR_PACKAGE, [prompt, str(initial_dir) if initial_dir else ""])
        return _run_osascript(_OSA_OPEN_FILE, [prompt, str(initial_dir) if initial_dir else "", *_macos_extensions(filetypes)])
    if sys.platform == "win32":
        return netpath.remember(_run_powershell(_PS_OPEN_FILE, {
            "HYPNOMIX_PICK_PROMPT": prompt,
            "HYPNOMIX_PICK_FILTER": _windows_filter(filetypes),
            "HYPNOMIX_PICK_DIR": str(initial_dir) if initial_dir else "",
        }))
    return _run_tk("open_file", prompt, initial_dir=initial_dir, filetypes=filetypes)


def open_folder(prompt="Choose a folder", initial_dir=None):
    """Open the system's folder chooser. Returns the chosen folder path, or None if the person cancelled."""
    if sys.platform == "darwin":
        return _run_osascript(_OSA_OPEN_FOLDER, [prompt, str(initial_dir) if initial_dir else ""])
    if sys.platform == "win32":
        return netpath.remember(_run_powershell(_PS_OPEN_FOLDER, {
            "HYPNOMIX_PICK_PROMPT": prompt,
            "HYPNOMIX_PICK_DIR": str(initial_dir) if initial_dir else "",
        }))
    return _run_tk("open_folder", prompt, initial_dir=initial_dir)


def _plain_name(name):
    """The suggested file name alone: folder parts ("../x.wav", "C:\\x.wav") never steer where the chooser saves."""
    if not name:
        return None
    n = str(name).replace("\\", "/").rsplit("/", 1)[-1].replace("\0", "").strip()
    return None if n in ("", ".", "..") else n


def save_file(prompt="Save file", default_name=None, filetypes=None, initial_dir=None):
    """Open the system's save-file chooser. Returns the chosen path, or None if the person cancelled."""
    default_name = _plain_name(default_name)
    if sys.platform == "darwin":
        return _run_osascript(_OSA_SAVE_FILE, [prompt, str(default_name) if default_name else "", str(initial_dir) if initial_dir else ""])
    if sys.platform == "win32":
        return _run_powershell(_PS_SAVE_FILE, {
            "HYPNOMIX_PICK_PROMPT": prompt,
            "HYPNOMIX_PICK_FILTER": _windows_filter(filetypes),
            "HYPNOMIX_PICK_DIR": str(initial_dir) if initial_dir else "",
            "HYPNOMIX_PICK_NAME": str(default_name) if default_name else "",
        })
    return _run_tk("save_file", prompt, initial_dir=initial_dir, default_name=default_name, filetypes=filetypes)
