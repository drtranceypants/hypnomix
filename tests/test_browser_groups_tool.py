"""tools/browser_groups.py --from-run reads a finished run's job logs with `gh`. Two things stopped it on a dev machine:
importing the tests package gives the process a scratch HOME, so `gh` found no login (exit 4), and newer `gh` refuses
to print a job log holding terminal colour codes unless asked (exit 1)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


class BrowserGroupsGh(unittest.TestCase):
    def test_gh_runs_with_the_home_from_before_the_tests_package_was_imported(self):
        real_home = tempfile.mkdtemp(prefix="hx-real-home-")
        self.addCleanup(shutil.rmtree, real_home, True)
        code = ("import os, tools.browser_groups as B; "
                "print(B._ENV['HOME']); print(os.environ['HOME'])")
        from tests import _isolate

        env = dict(os.environ, HOME=real_home, PYTHONPATH=str(REPO))
        for name in (_isolate.MARK, "HYPNOMIX_USER_HOME"):    # a fresh process, as when the tool is run by hand
            env.pop(name, None)
        out = subprocess.run([sys.executable, "-c", code], cwd=str(REPO), env=env, capture_output=True, text=True,
                             encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        kept, process_home = out.stdout.split()[:2]
        self.assertEqual(kept, real_home, "gh must see the user's own HOME (its login lives there)")
        self.assertNotEqual(process_home, real_home, "importing the tests package should have moved HOME (tests/_isolate.py)")

    def test_a_log_refused_for_colour_codes_is_read_again_with_the_flag_gh_asks_for(self):
        import tools.browser_groups as B

        calls = []

        def fake_run(cmd, **kw):
            calls.append((cmd, kw.get("env")))
            if "--allow-escape-sequences" in cmd:
                return subprocess.CompletedProcess(cmd, 0, "log text", "")
            return subprocess.CompletedProcess(cmd, 1, "", "the response contains terminal escape sequences; pass --allow-escape-sequences to output it anyway")

        with unittest.mock.patch.object(B.subprocess, "run", fake_run):
            self.assertEqual(B._gh("api", "repos/o/r/actions/jobs/1/logs"), "log text")
        self.assertEqual([c[0] for c in calls], [["gh", "api", "repos/o/r/actions/jobs/1/logs"],
                                                 ["gh", "api", "--allow-escape-sequences", "repos/o/r/actions/jobs/1/logs"]])
        self.assertTrue(all(env is B._ENV for _, env in calls))

    def test_any_other_gh_failure_still_raises(self):
        import tools.browser_groups as B

        def fake_run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 4, "", "To get started with GitHub CLI, please run:  gh auth login")

        with unittest.mock.patch.object(B.subprocess, "run", fake_run):
            with self.assertRaises(subprocess.CalledProcessError) as cm:
                B._gh("api", "repos/o/r/actions/runs/1/jobs")
        self.assertEqual(cm.exception.returncode, 4)


if __name__ == "__main__":
    unittest.main()
