"""A Create tool whose process crashes (a signal, or a Windows exception code) gets a plain reason on the page, not its
last progress line. On CI (Python's fault handler on) the page once showed "Extension modules: numpy._core..." as why a
sampler make failed (run 50622162881, test_create_app)."""
import io
import os
import signal
import threading
import unittest
import unittest.mock

from hypnomix.app import create_api as CA


class _Proc:
    def __init__(self, lines, code):
        self.stdout = io.StringIO("".join(line + "\n" for line in lines))
        self._code = code

    def wait(self):
        return self._code


class _Server:
    LOG_KEEP, LOG_CUT = 5000, 1000

    def __init__(self, proc):
        self.JOB = {"log": [], "stopped": False}
        self.LOG_LOCK = threading.Lock()
        self._proc = proc

    def popen_job(self, argv):
        return self._proc


FAULT_DUMP = ["Reading the song...", "Fatal Python error: Segmentation fault", "", "Current thread 0x1 (most recent call first):",
              '  File "x.py", line 1 in f', "", "Extension modules: numpy._core._multiarray_umath, scipy.signal._sigtools (total: 2)"]
POSIX = os.name != "nt"


class CrashReason(unittest.TestCase):
    def run_sh(self, lines, code):
        sv = _Server(_Proc(lines, code))
        with unittest.mock.patch.object(CA, "_sv", lambda: sv):
            got_code, text = CA.sh(["sampler", "song.wav", "--dry-run"])
        return sv, got_code, text

    @unittest.skipUnless(POSIX, "a signal ends a process only on macOS and Linux")
    def test_a_segfault_reads_as_a_crash_not_as_the_fault_handlers_module_list(self):
        sv, code, text = self.run_sh(FAULT_DUMP, -signal.SIGSEGV)
        self.assertEqual(code, -signal.SIGSEGV)
        reason = CA.plain(CA.last_line(text))
        self.assertEqual(reason, "sampler stopped before it finished: it crashed (SIGSEGV). Try it again.")
        self.assertEqual(sv.JOB["log"][-1], "hypnomix sampler stopped before it finished: it crashed (SIGSEGV). Try it again.")

    @unittest.skipUnless(POSIX, "a signal ends a process only on macOS and Linux")
    def test_a_crash_with_no_output_is_not_shown_as_the_last_progress_line(self):
        _, _, text = self.run_sh(["Reading the song...", "Finding the parts..."], -signal.SIGBUS)
        self.assertIn("it crashed (SIGBUS)", CA.last_line(text))

    @unittest.skipUnless(POSIX, "a signal ends a process only on macOS and Linux")
    def test_a_kill_from_outside_says_it_was_ended(self):
        _, _, text = self.run_sh(["Reading the song..."], -signal.SIGKILL)
        self.assertEqual(CA.last_line(text), "hypnomix sampler stopped before it finished: it was ended (SIGKILL). Try it again.")

    def test_an_ordinary_failure_keeps_the_tools_own_sentence(self):
        sv, code, text = self.run_sh(["Reading the song...", "sampler: the song has no recording to take a sample from"], 1)
        self.assertEqual(CA.last_line(text), "sampler: the song has no recording to take a sample from")
        self.assertEqual(len(sv.JOB["log"]), 3)                  # the command line and the tool's own two lines, nothing added

    def test_success_adds_nothing(self):
        _, _, text = self.run_sh(["Take 1", "done"], 0)
        self.assertEqual(text, "Take 1\ndone")

    def test_windows_exception_codes(self):
        with unittest.mock.patch.object(CA.os, "name", "nt"):
            self.assertEqual(CA.crash_sentence("sampler", 0xC0000005),
                             "hypnomix sampler stopped before it finished: it crashed (access violation). Try it again.")
            self.assertIn("(error 0xC0000135)", CA.crash_sentence("sampler", 0xC0000135))
            self.assertEqual(CA.crash_sentence("sampler", 1), "")
        with unittest.mock.patch.object(CA.os, "name", "posix"):
            self.assertEqual(CA.crash_sentence("sampler", 1), "")
            self.assertEqual(CA.crash_sentence("sampler", 0), "")
            self.assertEqual(CA.crash_sentence("sampler", None), "")


if __name__ == "__main__":
    unittest.main()
