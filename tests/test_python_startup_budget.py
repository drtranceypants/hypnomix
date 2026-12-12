"""Python start-up budget: `import hypnomix.cli` and `import hypnomix.app.server` stay cheap.

Every `hypnomix ...` command and every app launch pays these imports first. Measured on an Apple-silicon Mac (v1.7.0):
-X importtime reports about 0.25 s for the CLI and 0.4 s for the server (its own overhead included), and neither pulls in numpy, scipy, librosa, numba or matplotlib.
The limits below are far above that (a loaded CI runner, Windows, Python 3.9) but well under what a careless top-level
`import librosa` would cost (2 s and more with numba). Each case is measured in a fresh interpreter with -X importtime
(the best of three runs), and a failure prints the ten slowest modules so the culprit is named.
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# module -> wall-clock seconds allowed for the import (cumulative, as -X importtime reports it)
BUDGET = {"hypnomix.cli": 1.5, "hypnomix.app.server": 2.5}
# heavy libraries that must load lazily, only when a command needs them
HEAVY = ("numpy", "scipy", "librosa", "numba", "matplotlib", "soundfile", "sounddevice", "torch", "anthropic", "playwright")


def measure(module):
    """(seconds for `module` cumulative, [(seconds, name)] slowest self+children, set of loaded top-level packages)."""
    code = ("import sys, %s; print('MODS=' + ','.join(sorted({m.split('.')[0] for m in sys.modules})))" % module)
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONSTARTUP",)}
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    r = subprocess.run([sys.executable, "-X", "importtime", "-c", code], cwd=str(ROOT), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if r.returncode != 0:
        raise AssertionError(f"import {module} failed:\n{r.stderr[-3000:]}")
    rows = []
    for ln in r.stderr.splitlines():
        if not ln.startswith("import time:") or "cumulative" in ln:
            continue
        parts = ln[len("import time:"):].split("|")     # "   self_us |  cumulative_us |   <indent>name"
        if len(parts) != 3:
            continue
        try:
            cum_us = int(parts[1].strip())
        except ValueError:
            continue
        name = parts[2].rstrip()
        rows.append((cum_us / 1e6, name[1:] if name.startswith(" ") else name, name.strip()))
    total = next((c for c, raw, n in rows if n == module and not raw.startswith(" ")), None)
    if total is None:
        total = max((c for c, _, n in rows if n == module), default=0.0)
    slow = sorted(((c, n) for c, _, n in rows), reverse=True)[:10]
    mods = set()
    for ln in r.stdout.splitlines():
        if ln.startswith("MODS="):
            mods = set(ln[5:].split(","))
    return total, slow, mods


class StartupBudget(unittest.TestCase):
    def check(self, module):
        best, slow, mods = None, [], set()
        for _ in range(3):
            t, s, m = measure(module)
            if best is None or t < best:
                best, slow, mods = t, s, m
        report = "\n".join(f"  {c * 1000:8.1f} ms  {n}" for c, n in slow)
        print(f"\nimport {module}: {best * 1000:.0f} ms (budget {BUDGET[module] * 1000:.0f} ms)")
        self.assertLess(best, BUDGET[module], f"import {module} took {best:.2f}s, over its {BUDGET[module]}s budget. Slowest:\n{report}")
        heavy = sorted(set(HEAVY) & mods)
        self.assertEqual(heavy, [], f"import {module} loads heavy libraries eagerly: {heavy}. Slowest:\n{report}")

    def test_cli_import_is_cheap(self):
        self.check("hypnomix.cli")

    def test_server_import_is_cheap(self):
        self.check("hypnomix.app.server")

    def test_the_measurement_sees_a_slow_import(self):
        """The reader really reads -X importtime: a stdlib module with children reports a positive cumulative time."""
        t, slow, mods = measure("json")
        self.assertGreater(t, 0.0)
        self.assertIn("json", mods)
        self.assertTrue(any(n == "json" for _, n in slow) or t < 0.05)


if __name__ == "__main__":
    unittest.main()
