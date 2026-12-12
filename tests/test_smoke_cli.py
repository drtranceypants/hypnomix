"""The crash smoke (tools/smoke_cli.py) passes, and every function HypnoMix swaps into a library takes all of that
library function's arguments.

The second part is the 1.5.1 crash: a newer librosa passed one more argument to `librosa.sequence.viterbi`, and HypnoMix's
faster stand-in did not take it, so every pitch command failed. If a library gains an argument, this test fails here
(with the newest libraries installed) instead of in a person's hands.
"""
import inspect
import os
import subprocess
import sys
import unittest
from pathlib import Path

from tests import _isolate  # noqa: F401  (a scratch HYPNOMIX_HOME)

ROOT = Path(__file__).resolve().parent.parent
P, K, VP, VK = (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD)


def missing_arguments(original, replacement):
    """What `original` takes that `replacement` would refuse: a list of plain sentences, empty when it accepts everything.
    A `*args` or `**kwargs` in the replacement counts as accepting what it cannot name."""
    o = list(inspect.signature(original).parameters.values())
    r = list(inspect.signature(replacement).parameters.values())
    names = {p.name for p in r if p.kind not in (VP, VK)}
    star, kw = any(p.kind == VP for p in r), any(p.kind == VK for p in r)
    out = []
    positional_o = [p for p in o if p.kind in (P, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
    positional_r = [p for p in r if p.kind in (P, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
    if len(positional_o) > len(positional_r) and not star:
        out.append("takes %d positional arguments, the replacement only %d" % (len(positional_o), len(positional_r)))
    for p in o:
        if p.kind in (VP, VK):
            if p.kind == VP and not star:
                out.append("*%s" % p.name)
            if p.kind == VK and not kw:
                out.append("**%s" % p.name)
        elif p.kind == K:
            if p.name not in names and not kw:
                out.append(p.name)
        elif p.kind == inspect.Parameter.POSITIONAL_OR_KEYWORD:
            if p.name not in names and not kw and not star:       # `*extra` takes it when it is passed by position
                out.append(p.name)
    return out


class SmokeCli(unittest.TestCase):
    def test_quick_smoke_passes(self):
        env = dict(os.environ)          # the commands run this checkout's package, whatever the venv was installed from
        env["PYTHONPATH"] = os.pathsep.join([str(ROOT)] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p])
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "smoke_cli.py"), "--quick"], capture_output=True, text=True, encoding="utf-8",
                           cwd=str(ROOT), timeout=600, env=env)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-1500:])


class ReplacementsTakeEveryArgument(unittest.TestCase):
    def test_the_checker_itself(self):
        def orig(a, b, c=None, *, d=1): ...
        def good(a, b, c=None, d=1, **more): ...
        def good2(*args, **kw): ...
        def bad(a, b, c=None): ...
        self.assertEqual(missing_arguments(orig, good), [])
        self.assertEqual(missing_arguments(orig, good2), [])
        self.assertEqual(missing_arguments(orig, bad), ["d"])

    def test_tune_banded_viterbi_takes_what_librosa_viterbi_takes(self):
        import librosa.sequence
        from hypnomix.studio import tune
        original = getattr(librosa.sequence.viterbi, "__wrapped__", librosa.sequence.viterbi)
        if original is tune.banded_viterbi:
            self.skipTest("librosa's own function is already swapped")
        self.assertEqual(missing_arguments(original, tune.banded_viterbi), [],
                         "librosa.sequence.viterbi takes arguments tune.banded_viterbi does not")

    def test_fastviterbi_takes_what_librosa_private_viterbi_takes(self):
        import hypnomix  # noqa: F401  (installs the swap)
        import librosa.sequence as LS
        plain = getattr(LS._viterbi, "_hypnomix_plain", LS._viterbi)
        self.assertEqual(missing_arguments(plain, LS._viterbi), [],
                         "librosa.sequence._viterbi takes arguments the HypnoMix replacement does not")

    def test_no_other_function_is_swapped_into_a_library(self):
        """If this fails, a new swap was added: give it a test like the two above, then list it here."""
        import re
        known = {"hypnomix/studio/tune.py": {"librosa.sequence.viterbi"}, "hypnomix/core/fastviterbi.py": {"module._viterbi"}}
        pat = re.compile(r"^\s*((?:librosa|numpy|np|scipy|numba|soundfile|sf|module)\.[A-Za-z_.]+)\s*=[^=]", re.M)
        found = {}
        for f in (ROOT / "hypnomix").rglob("*.py"):
            for m in pat.finditer(f.read_text(encoding="utf-8", errors="replace")):
                found.setdefault(f.relative_to(ROOT).as_posix(), set()).add(m.group(1))
        self.assertEqual(found, known)

    def test_the_release_can_never_skip_the_smoke(self):
        """publish-release must wait for the smoke job, and nothing skip_checks touches may turn it off."""
        import re
        wf = (ROOT / ".github/workflows/publish-release.yml").read_text(encoding="utf-8")
        jobs = "\n" + re.sub(r"(?m)^\s*#.*\n|\s+#.*$", "", wf.split("\njobs:\n", 1)[1])   # comments out
        smoke = re.search(r"\n  smoke:\n(.*?)(?=\n  [A-Za-z_-]+:\n)", jobs, re.S).group(1)
        publish = "\n" + re.search(r"\n  publish:\n(.*)", jobs, re.S).group(1)
        self.assertIn("tools/smoke_cli.py --require-rubberband", smoke)
        self.assertNotIn("skip_checks", smoke)
        self.assertNotRegex(smoke, r"\n    if:|continue-on-error")
        self.assertRegex(publish, r"\n    needs:\s*\[?[^\n]*\bsmoke\b")
        self.assertNotRegex(publish.split("\n    steps:", 1)[0], r"\n    if:")
        for name in ("tests.yml", "installers.yml"):
            self.assertIn("tools/smoke_cli.py", (ROOT / ".github/workflows" / name).read_text(encoding="utf-8"), name)


if __name__ == "__main__":
    unittest.main()
