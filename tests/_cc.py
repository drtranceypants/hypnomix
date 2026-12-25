"""The C compiler of this machine, for the tests that build a small C program.

On a Mac it is Apple's own /usr/bin/cc. The first "cc" on the PATH can be something else there: one of our Mac test
runners has a personal script of that name, and every test that built with it failed.
"""
import functools
import os
import shutil
import subprocess
import sys


@functools.lru_cache(maxsize=None)
def compiler():
    """The path of a C compiler that answers, or None."""
    apple = ["/usr/bin/cc", "/usr/bin/clang"] if sys.platform == "darwin" else []
    for path in [p for p in apple if os.access(p, os.X_OK)] + [shutil.which(n) for n in ("cc", "clang", "gcc")]:
        try:
            if path and subprocess.run([path, "--version"], capture_output=True, stdin=subprocess.DEVNULL, timeout=30).returncode == 0:
                return path
        except (OSError, subprocess.SubprocessError):
            pass
    return None
