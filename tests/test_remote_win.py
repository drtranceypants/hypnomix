"""Remote Script hardening and the Windows update path, run against fakes (no Live, no Windows needed)."""
import contextlib, errno, importlib.util, io, logging, os, shutil, sys, tempfile, types, unittest
from pathlib import Path
from unittest import mock

from tests import test_update as TU
from hypnomix.app import update as UP

RS = Path(__file__).resolve().parents[1] / "hypnomix" / "remote_script" / "AbletonOSC"


def fake_live_modules():
    """Just enough of Live's Python modules for the remote script to import."""
    class ControlSurface:
        def __init__(self, c_instance=None):
            self.scheduled = []
        def schedule_message(self, delay, fn):
            self.scheduled.append((delay, fn))
        def show_message(self, m):
            pass
        def component_guard(self):
            return contextlib.nullcontext()
        def disconnect(self):
            pass

    class Component:
        def __init__(self, *a, **k):
            pass

    mods = {n: types.ModuleType(n) for n in ("ableton", "ableton.v2", "ableton.v2.control_surface",
                                             "ableton.v2.control_surface.component", "_Framework",
                                             "_Framework.EncoderElement", "Live")}
    mods["ableton.v2.control_surface"].ControlSurface = ControlSurface
    mods["ableton.v2.control_surface.component"].Component = Component
    mods["_Framework.EncoderElement"].EncoderElement = object
    return mods


def load_script(name="aosc_under_test"):
    mods = fake_live_modules()
    patcher = mock.patch.dict(sys.modules, mods)
    patcher.start()
    spec = importlib.util.spec_from_file_location(name, RS / "__init__.py", submodule_search_locations=[str(RS)])
    pkg = importlib.util.module_from_spec(spec)
    sys.modules[name] = pkg
    spec.loader.exec_module(pkg)
    importlib.import_module(name + ".manager")
    return pkg, patcher


class FakeSocket:
    def __init__(self, datagrams):
        self.queue = list(datagrams)
        self.sent = []

    def recvfrom(self, n):
        if not self.queue:
            raise BlockingIOError(errno.EAGAIN, "no data")
        return self.queue.pop(0)

    def sendto(self, data, addr):
        self.sent.append((data, addr))

    def close(self):
        pass


class RemoteScriptCase(unittest.TestCase):
    def setUp(self):
        self.name = "aosc_%d" % id(self)
        self.pkg, self.patcher = load_script(self.name)
        self.addCleanup(self.patcher.stop)
        for k in [k for k in sys.modules if k == self.name or k.startswith(self.name + ".")]:
            self.addCleanup(sys.modules.pop, k, None)
        self.osc_mod = sys.modules[self.name + ".abletonosc.osc_server"]
        self.builder = sys.modules[self.name + ".pythonosc.osc_message_builder"]

    def dgram(self, address, *args):
        b = self.builder.OscMessageBuilder(address)
        for a in args:
            b.add_arg(a)
        return b.build().dgram

    def server(self, datagrams, clock=None):
        s = self.osc_mod.OSCServer.__new__(self.osc_mod.OSCServer)
        s._local_addr = ("127.0.0.1", 11000)
        s._remote_addr = ("127.0.0.1", 11001)
        s._response_port = 11001
        s._socket = FakeSocket(datagrams)
        s._callbacks = {}
        s._current_reply = None
        s._clock = clock or (lambda: 0.0)
        s.logger = logging.getLogger("abletonosc-test")
        return s


class FloodCap(RemoteScriptCase):
    def test_a_flood_is_cut_at_200_and_the_rest_waits_for_the_next_tick(self):
        seen = []
        s = self.server([(self.dgram("/x", i), ("127.0.0.1", 5000)) for i in range(450)])
        s.add_handler("/x", lambda p: seen.append(p[0]))
        s.process()
        self.assertEqual(len(seen), 200)
        s.process()
        self.assertEqual(len(seen), 400)
        s.process()
        self.assertEqual(len(seen), 450)

    def test_the_time_budget_cuts_a_tick_short(self):
        t = [0.0]
        def clock():
            t[0] += 0.002              # every look at the clock costs 2 ms
            return t[0]
        seen = []
        s = self.server([(self.dgram("/x", i), ("127.0.0.1", 5000)) for i in range(50)], clock)
        s.add_handler("/x", lambda p: seen.append(p[0]))
        s.process()
        self.assertTrue(0 < len(seen) < 10, len(seen))


class ReplyAddress(RemoteScriptCase):
    def test_a_reply_goes_to_the_sender_of_the_request_not_the_last_sender(self):
        s = self.server([])
        s.add_handler("/q", lambda p: ("answer",))
        s.process_message(self.osc_mod.OscMessage(self.dgram("/q")), ("10.0.0.7", 5000))
        self.assertEqual(s._socket.sent[-1][1], ("10.0.0.7", 11001))

    def test_a_stray_packet_does_not_redirect_listener_replies(self):
        s = self.server([(self.dgram("/live/x/start_listen/y"), ("127.0.0.2", 6000)),
                         (self.dgram("/stray"), ("127.0.0.9", 6000))])
        s.add_handler("/live/x/start_listen/y", lambda p: None)
        s.process()
        self.assertEqual(s._remote_addr, ("127.0.0.2", 11001))      # the one that asked to listen
        s.send("/live/song/get/beat", (1,))                          # a listener firing later
        self.assertEqual(s._socket.sent[-1][1], ("127.0.0.2", 11001))

    def test_what_is_sent_while_answering_goes_to_that_sender(self):
        s = self.server([(self.dgram("/nope"), ("127.0.0.5", 6000))])
        replies = []
        s.add_handler("/nope", lambda p: replies.append(s.send("/live/error", ("x",))))
        s.process()
        self.assertEqual(s._socket.sent[-1][1], ("127.0.0.5", 11001))


class Manager(RemoteScriptCase):
    def make(self):
        mgr_mod = sys.modules[self.name + ".manager"]
        m = mgr_mod.Manager.__new__(mgr_mod.Manager)
        m.scheduled = []
        m.osc_server = mock.Mock()
        return m

    def test_a_failing_process_still_reschedules_the_tick(self):
        m = self.make()
        m.osc_server.process.side_effect = ValueError("boom")
        m.tick()
        self.assertEqual(len(m.scheduled), 1)
        self.assertEqual(m.scheduled[0][1].__name__, "tick")

    def test_a_log_message_without_a_colon_does_not_raise(self):
        m = self.make()
        m.log_level = "info"
        m.show_message = lambda x: None
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)                     # runs after stop_logging: Windows cannot delete a log file that is open
        with mock.patch("os.path.realpath", lambda p: os.path.join(d, "manager.py")):
            m.start_logging()
        self.addCleanup(m.stop_logging)
        log = logging.getLogger("abletonosc")
        log.error("no colon in this one")
        log.error("AbletonOSC: with colon")
        sent = [c.args[1][0] for c in m.osc_server.send.call_args_list]
        self.assertEqual(sent, ["no colon in this one", "with colon"])

    def test_a_listener_error_does_not_escape(self):
        h = types.SimpleNamespace(logger=logging.getLogger("abletonosc-test"), class_identifier="song",
                                  osc_server=mock.Mock(), listener_functions={}, listener_objects={})
        h.osc_server.send.side_effect = RuntimeError("deleted object")
        handler_mod = sys.modules[self.name + ".abletonosc.handler"]
        target = types.SimpleNamespace(tempo=120.0, add_tempo_listener=lambda f: None)
        handler_mod.AbletonOSCHandler._start_listen(h, target, "tempo", (0,))      # sends at once: must not raise


class Installer(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)
        self.addCleanup(self.td.cleanup)

    def run_install(self, src, scripts, backups, argv=()):
        from hypnomix import install
        out = io.StringIO()
        with mock.patch.object(install, "SCRIPT_SRC", src), mock.patch.object(install, "remote_scripts_dir", lambda: scripts), \
                mock.patch.object(install, "backups_dir", lambda: backups), mock.patch.object(install, "live_prefs_dir", lambda: None), \
                contextlib.redirect_stdout(out):
            install.install(list(argv))
        return out.getvalue()

    def src(self):
        s = self.d / "src"; s.mkdir()
        (s / "__init__.py").write_text("1", encoding="utf-8")
        return s

    def test_the_backup_is_made_outside_lives_folder(self):
        src, scripts, backups = self.src(), self.d / "Remote Scripts", self.d / "hm" / "backups"
        (scripts / "AbletonOSC").mkdir(parents=True)
        (scripts / "AbletonOSC" / "__init__.py").write_text("old", encoding="utf-8")
        self.run_install(src, scripts, backups)
        self.assertEqual([p.name for p in scripts.iterdir()], ["AbletonOSC"])
        kept = list(backups.iterdir())
        self.assertEqual(len(kept), 1)
        self.assertEqual((kept[0] / "__init__.py").read_text(encoding="utf-8"), "old")

    def test_old_backups_left_by_an_earlier_version_are_moved_out(self):
        src, scripts, backups = self.src(), self.d / "Remote Scripts", self.d / "hm" / "backups"
        for n in ("AbletonOSC (backup 20261101-101010)", "AbletonOSC (backup 20261102-101010)"):
            (scripts / n).mkdir(parents=True)
            (scripts / n / "__init__.py").write_text(n, encoding="utf-8")
        self.run_install(src, scripts, backups)
        self.assertEqual(sorted(p.name for p in scripts.iterdir()), ["AbletonOSC"])
        self.assertEqual(len(list(backups.iterdir())), 2)

    def test_dry_run_moves_nothing(self):
        src, scripts, backups = self.src(), self.d / "Remote Scripts", self.d / "hm" / "backups"
        (scripts / "AbletonOSC (backup 20261101-101010)").mkdir(parents=True)
        out = self.run_install(src, scripts, backups, ["--dry-run"])
        self.assertIn("would move 1", out)
        self.assertTrue((scripts / "AbletonOSC (backup 20261101-101010)").exists())
        self.assertFalse(backups.exists())


class WindowsUpdate(TU.Base):
    def install_windows(self):
        self.download()
        app = self.r / "App"; app.mkdir()
        with mock.patch.object(UP, "kind", lambda: "windows"), mock.patch.object(UP, "app_root", lambda: app), \
                mock.patch.object(UP.subprocess, "run", return_value=mock.Mock(returncode=0, stderr="")) as run:
            UP.install()
        return run

    def test_the_helper_gets_the_release_version_and_the_running_app_must_be_older(self):
        run = self.install_windows()
        cmd = run.call_args[0][0][-1]
        self.assertIn('-Ver "9.9.9"', cmd)
        self.download()
        with mock.patch.object(UP, "kind", lambda: "windows"), mock.patch.object(UP, "current", lambda: "9.9.9"):
            with self.assertRaises(ValueError):
                UP.install()

    def test_a_named_file_never_hands_the_helper_a_lone_dash(self):
        # Windows PowerShell reads -Ver "-" after -File as a parameter name; the helper then stops before its log starts
        self.download()
        f = Path(UP.JOB["file"])
        app = self.r / "App"; app.mkdir()
        with mock.patch.object(UP, "kind", lambda: "windows"), mock.patch.object(UP, "app_root", lambda: app), \
                mock.patch.object(UP.subprocess, "run", return_value=mock.Mock(returncode=0, stderr="")) as run:
            UP.install(str(f))
        cmd = run.call_args[0][0][-1]
        self.assertNotIn("-Ver", cmd)
        self.assertNotIn('"-"', cmd)

    def test_the_helper_does_not_start_the_app_when_setup_fails(self):
        h = UP.WIN_HELPER
        self.assertIn("$p.ExitCode -ne 0", h)
        fail, start = h.index("$p.ExitCode -ne 0"), h.index("Start-Process -FilePath \"$App\\python\\pythonw.exe\"")
        self.assertLess(fail, start)
        block = h[fail:start]
        self.assertIn("exit 1", block)                      # leaves before the launch
        self.assertIn("$Setup", block)                      # and names the installer to run again
        self.assertIn("MessageBox", h)

    def test_the_helper_tries_once_more_when_setup_gives_up_on_a_busy_file(self):
        # CI (2026-12-19): the silent in-place update ended "setup exit 5" (setup gave up on a file the closing app
        # still held). The helper stops the app, waits for nothing to run from the install folder, and tries once more;
        # the setup's own log goes into the update log when it still fails.
        h = UP.WIN_HELPER
        first, retry, check = h.index("$p.ExitCode -eq 5"), h.index("(second try)"), h.index("$p.ExitCode -ne 0")
        self.assertLess(first, retry)
        self.assertLess(retry, check)
        block = h[first:retry]
        self.assertIn('"--stop", "--force"', block)
        self.assertIn("ExecutablePath.StartsWith($Root", block)
        self.assertIn('"/LOG=`"$SetupLog`""', h)
        self.assertIn("Get-Content -LiteralPath $SetupLog -Tail 25", h[check:])

    def test_the_helper_compares_the_version_the_setup_states(self):
        h = UP.WIN_HELPER
        self.assertIn("VersionInfo.ProductVersion", h)
        self.assertIn('[string]$Ver = "-"', h)


class Options(unittest.TestCase):
    def test_windows_paths_survive_and_quotes_group(self):
        from hypnomix.app import server
        with mock.patch.object(server, "_windows", lambda: True):
            self.assertEqual(server.split_options(r'--set "C:\Users\me\My Song\x.als" --apply'),
                             ["--set", r"C:\Users\me\My Song\x.als", "--apply"])
            self.assertEqual(server.split_options(r'--out="C:\My Songs\o" C:\a\b.als'), [r"--out=C:\My Songs\o", r"C:\a\b.als"])
            with self.assertRaises(ValueError):
                server.split_options('--set "C:\\open')

    def test_other_systems_keep_posix_rules(self):
        from hypnomix.app import server
        with mock.patch.object(server, "_windows", lambda: False):
            self.assertEqual(server.split_options("--set 'My Song.als' a\\ b"), ["--set", "My Song.als", "a b"])


if __name__ == "__main__":
    unittest.main()
