"""Reading many values from Ableton Live in one go (Live.query_many): the same answers as one by one, much sooner.

Live itself is never opened: a small stand-in for the AbletonOSC script listens on a free port, and like the real one it
only looks at what has arrived ten times a second (hypnomix/remote_script/AbletonOSC/abletonosc/osc_server.py)."""
import contextlib
import io
import socket
import threading
import time
import unittest
from unittest import mock

try:
    from pythonosc.osc_message import OscMessage
    from pythonosc.osc_message_builder import OscMessageBuilder
    from hypnomix.live import osc
except ImportError as e:
    raise unittest.SkipTest(f"python-osc is not installed ({e})")

TICK_S = 0.1


class FakeAbletonOSC:
    """A set with `n` tracks and two returns. `lose` answers are dropped once, `late` is sent before anything else."""

    def __init__(self, n=24, reply_port=0, silent=False):
        self.names = [f"Track {i}" for i in range(n)]
        self.returns = ["A-Reverb", "B-Delay"]
        self.vol = {t: 0.25 + 0.01 * i for i, t in enumerate(self.ids())}
        self.pan = {t: -0.5 + 0.02 * i for i, t in enumerate(self.ids())}
        self.send_ = {(t, k): 0.1 * k + 0.01 * t for t in range(n) for k in range(2)}
        self.lose, self.stale, self.silent, self.writes = set(), [], silent, []
        self.reply_port = reply_port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.setblocking(False)
        self.port = self.sock.getsockname()[1]
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def ids(self):
        return list(range(len(self.names))) + [-2, -3, -1]

    def answer(self, address, a):
        t = a[0] if a else None
        if address == "/live/test":
            return ("ok",)
        if address == "/live/song/get/track_names":
            return tuple(self.names)
        if address == "/live/song/get/return_track_names":
            return tuple(self.returns)
        if address == "/live/track/get/volume":
            return (t, self.vol[t])
        if address == "/live/track/get/volume_string":
            return (t, a[1], f"{(a[1] - 0.85) * 40:.1f} dB")
        if address == "/live/track/get/panning":
            return (t, self.pan[t])
        if address == "/live/track/get/send":
            return (t, a[1], self.send_[t, a[1]])
        if address.startswith("/live/device/get/parameters/"):
            what = address.rsplit("/", 1)[1]
            return (t, a[1]) + {"name": ("Drive", "Tone"), "value": (0.2, 0.4), "min": (0.0, -1.0), "max": (1.0, 2.0)}[what]
        self.writes.append((address, *a))
        return None

    def reply(self, address, values):
        b = OscMessageBuilder(address=address)
        for v in values:
            b.add_arg(v)
        self.sock.sendto(b.build().dgram, ("127.0.0.1", self.reply_port))

    def run(self):
        while not self.stop.wait(TICK_S):
            for _ in range(200):
                try:
                    m = OscMessage(self.sock.recv(65536))
                except OSError:
                    break
                if self.silent:
                    continue
                for late in self.stale:
                    self.reply(*late)
                self.stale = []
                r = self.answer(m.address, m.params)
                key = (m.address, *m.params[:2])
                if key in self.lose:
                    self.lose.remove(key)
                elif r is not None:
                    self.reply(m.address, r)

    def close(self):
        self.stop.set()
        self.thread.join(2)
        self.sock.close()


def one_by_one(live):
    """The mixer as it was read before: one question, one answer, the next question."""
    out = {}
    for tid, name in live.tracks():
        vol = live.get_volume(tid)
        d = {"id": tid, "db": live._parse_db(live._vol_str(tid, vol)), "volume": vol}
        if tid != osc.MASTER:
            d["pan"] = live.get_pan(tid)
        if tid >= 0:
            d["sends"] = {"A-Reverb": live.get_send(tid, 0), "B-Delay": live.get_send(tid, 1)}
        out[name] = d
    return out


class ReadTogether(unittest.TestCase):
    def rig(self, **kw):
        fake = FakeAbletonOSC(**kw)
        self.addCleanup(fake.close)
        with mock.patch.multiple(osc, SEND_PORT=fake.port, RECV_PORT=0):      # never the ports of a real Live
            live = osc.Live()
        self.addCleanup(live.close)
        fake.reply_port = live.server.server_address[1]
        return fake, live

    def test_a_snapshot_is_the_same_as_one_by_one_and_much_sooner(self):
        fake, live = self.rig(n=12)
        live.tracks()
        t0 = time.monotonic()
        slow = one_by_one(live)
        t1 = time.monotonic()
        fast = live.snapshot()
        t2 = time.monotonic()
        self.assertEqual(fast, slow)
        self.assertEqual(len(fast), 15)
        self.assertLess((t2 - t1) * 4, t1 - t0, f"one by one {t1 - t0:.1f} s, together {t2 - t1:.1f} s")

    def test_a_set_bigger_than_one_round_is_read_whole(self):
        fake, live = self.rig(n=90)                       # 180 sends and 92 pans: several rounds
        snap = live.snapshot()
        self.assertEqual(len(snap), 93)
        for t in (0, 41, 89):
            self.assertAlmostEqual(snap[f"Track {t}"]["sends"]["B-Delay"], fake.send_[t, 1], places=5)
            self.assertAlmostEqual(snap[f"Track {t}"]["volume"], fake.vol[t], places=5)

    def test_a_lost_answer_is_asked_for_again(self):
        fake, live = self.rig(n=6)
        live.timeout = 0.6
        fake.lose = {("/live/track/get/send", 3, 1), ("/live/track/get/panning", 2)}
        snap = live.snapshot()
        self.assertFalse(fake.lose)                       # both really were lost once
        self.assertAlmostEqual(snap["Track 3"]["sends"]["B-Delay"], fake.send_[3, 1], places=5)
        self.assertAlmostEqual(snap["Track 2"]["pan"], fake.pan[2], places=5)

    def test_a_late_answer_about_another_track_is_not_taken(self):
        fake, live = self.rig(n=3)
        fake.stale = [("/live/track/get/volume", (77, 0.99))]
        got = live.query_many([("/live/track/get/volume", t) for t in (2, 0, 1)])
        self.assertEqual([r[0] for r in got], [2, 0, 1])
        self.assertNotIn(0.99, [round(r[1], 2) for r in got])

    def test_a_live_that_does_not_answer_is_said_after_one_wait(self):
        fake, live = self.rig(n=3, silent=True)
        live.timeout = 0.4
        t0 = time.monotonic()
        with self.assertRaisesRegex(osc.LiveError, "no reply to /live/track/get/volume"):
            live.query_many([("/live/track/get/volume", t) for t in range(3)])
        self.assertLess(time.monotonic() - t0, 1.5)

    def test_restore_still_writes_only_what_differs(self):
        fake, live = self.rig(n=8)
        snap = live.snapshot()
        self.assertEqual(live.restore(snap), 0)
        self.assertEqual(fake.writes, [])
        fake.vol[2], fake.send_[5, 1], fake.pan[-2] = 0.9, 0.7, 0.33
        self.assertEqual(live.restore(snap), 3)
        time.sleep(3 * TICK_S)
        self.assertEqual({w[:2] for w in fake.writes}, {("/live/track/set/volume", 2), ("/live/track/set/send", 5),
                                                        ("/live/track/set/panning", -2)})

    def test_restore_leaves_a_deleted_track_alone(self):
        fake, live = self.rig(n=4)
        snap = live.snapshot()
        snap["Gone"] = {"id": 40, "volume": 0.5, "pan": 0.0, "sends": {"A-Reverb": 0.1}}
        self.assertEqual(live.restore(snap), 0)
        self.assertEqual(live.restore_skipped, ["Gone"])

    def test_the_controls_of_a_device_come_together(self):
        fake, live = self.rig(n=2)
        self.assertEqual([(p["name"], round(p["value"], 3), p["min"], p["max"]) for p in live.params(1, 0)],
                         [("Drive", 0.2, 0.0, 1.0), ("Tone", 0.4, -1.0, 2.0)])

    def test_the_track_list_prints_every_level(self):
        fake, live = self.rig(n=3)
        out = io.StringIO()
        with mock.patch.object(osc, "Live", return_value=live), contextlib.redirect_stdout(out):
            osc._cli(["tracks"])
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 6)
        self.assertRegex(lines[0], r"^\s+0  Track 0\s+-24\.0 dB$")


if __name__ == "__main__":
    unittest.main()
