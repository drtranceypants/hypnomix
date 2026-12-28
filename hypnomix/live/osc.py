#!/usr/bin/env python3
"""Control a running Ableton Live through AbletonOSC (no mouse needed).

Needs the AbletonOSC remote script (patched copy in vendor/AbletonOSC; `hypnomix install` puts it in Live's Remote Scripts folder)
selected as a Control Surface in Live > Settings > Link, Tempo & MIDI.

Tracks are addressed by name (case-insensitive, unique prefix OK) or index.
"Master" is the master track, return tracks by their name ("A-Reverb") or "A", "B", ...

Python:
    from hypnomix.live.osc import Live
    live = Live()
    live.set_db("Lead", -3.5);  live.get_db("Lead")
    live.set_send("Lead", "A-Reverb", 0.3)
    live.devices("Master");  live.params("Master", "Limiter")
    live.set_param_display("Master", "Glue Compressor", "Threshold", -18.0)   # as Live displays it (dB)
    live.play_range(bar=33, bars=16)            # loop & play bars 33-48

CLI:
    hypnomix live status
    hypnomix live tracks
    hypnomix live db Lead -3.5          (omit value to read)
    hypnomix live send Lead A-Reverb 0.3
    hypnomix live devices Master
    hypnomix live params Master Limiter
    hypnomix live param Master "Glue Compressor" "Threshold" 0.6   (raw value; omit value to read)
    hypnomix live paramd Vox "EQ Eight" "1 Frequency A" 2500   (as Live displays it: Hz, dB, ms)
    hypnomix live mute Drums 1 | solo Lead 1     (track and 0/1 both required)
    hypnomix live play 33 16 | stop
    hypnomix live snapshot [out.json]   (all faders/sends/pans → JSON)
    hypnomix live restore snap.json
    hypnomix live reenable              (Live's "Re-Enable Automation")

  Tracking:
    hypnomix live inputs Guitar                         (list audio inputs)
    hypnomix live input Guitar "Ext. In" "2"            (route interface input 2)
    hypnomix live arm Guitar 1 | monitor Guitar auto
    hypnomix live record 17 8 3                         (punch-record bars 17-24, 3 passes = 3 takes)

WARNING: setting a control that has automation (fader, send, device knob) overrides that
automation until you re-enable it — the fader then stays put instead of following the envelope.
"""
import json, queue, re, sys, threading, time, unicodedata
from pathlib import Path

from pythonosc.udp_client import SimpleUDPClient
from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import ThreadingOSCUDPServer

HOST, SEND_PORT, RECV_PORT = "127.0.0.1", 11000, 11001
MASTER = -1


class LiveError(RuntimeError):
    pass


class _Reply(tuple):
    """What Live answered. Asking it for a value it does not hold (an answer cut short, or one from an older AbletonOSC
    script) is a LiveError that names the address, not an IndexError from deep inside a command."""
    address = ""

    def __getitem__(self, i):
        try:
            return tuple.__getitem__(self, i)
        except IndexError:
            raise LiveError(f"Live's answer to {self.address} is shorter than expected ({tuple(self)!r}): run "
                            "`hypnomix install`, then restart Live") from None


def _whole(v):
    return isinstance(v, int) and not isinstance(v, bool)


# Answers on these addresses start with the track (and the device) that was asked about.
_ECHOED = (("/live/track/", 1), ("/live/device/", 2))


def _answers(address, args, reply):
    """False when `reply` names another track or device than the one asked about: a late answer to an earlier question
    on the same address (Live was busy), which must not be read as the answer to this one."""
    for prefix, n in _ECHOED:
        if address.startswith(prefix):
            return not any(_whole(a) and _whole(b) and a != b for a, b in zip(args[:n], reply[:n]))
    return True


def _is_answer_to(args, reply):
    """Which of several questions on one address `reply` answers: every whole number in the question (the track, the
    send) comes back at the same place in the answer."""
    return all(b == a for a, b in zip(args, reply) if _whole(a) and _whole(b))


# How many questions go to Live at once. Live reads what has arrived about ten times a second, so questions asked one by
# one take a tenth of a second each; AbletonOSC takes at most 200 in one go.
_AT_ONCE = 100


def _fold(s):
    """A name as it is compared: capitals make no difference, and neither do the two ways of storing an accented letter
    (one character, or the letter followed by its accent, which is how a Mac writes file names)."""
    return unicodedata.normalize("NFC", str(s)).casefold()


def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


class Live:
    transport = "abletonosc"

    def __init__(self, timeout=2.0):
        self.timeout = timeout
        self.client = SimpleUDPClient(HOST, SEND_PORT)
        self._waiting: dict[str, queue.Queue] = {}
        self._lock = threading.Lock()
        d = Dispatcher()
        d.set_default_handler(self._on_reply)
        try:
            self.server = ThreadingOSCUDPServer((HOST, RECV_PORT), d)
        except OSError as e:
            self._close_client()
            raise LiveError(f"port {RECV_PORT} busy — another live.py/client running? ({e})") from None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self._tracks = None
        self.restore_skipped = []                    # snapshot entries restore() left alone: their track is gone

    # ---------- transport ----------
    def _on_reply(self, address, *args):
        q = self._waiting.get(address)
        if q:
            q.put(args)

    def send(self, address, *args):
        try:
            self.client.send_message(address, list(args))
        except OSError as e:                             # no network stack, the socket was closed under us
            raise LiveError(f"could not send {address} to Live: {(e.strerror or str(e)).lower()}") from None

    def query(self, address, *args, timeout=None):
        with self._lock:
            q = self._waiting.setdefault(address, queue.Queue())
            while not q.empty():
                q.get_nowait()
            self.send(address, *args)
            deadline = time.monotonic() + (timeout or self.timeout)
            while True:
                try:
                    r = q.get(timeout=max(0.0, deadline - time.monotonic()))
                except queue.Empty:
                    raise LiveError(f"no reply to {address} {args} — is Live open with AbletonOSC enabled?") from None
                if _answers(address, args, r):           # else: a late answer about another track; keep waiting
                    reply = _Reply(r)
                    reply.address = address
                    return reply

    def query_many(self, questions, timeout=None):
        """The answers to many questions, [(address, arg, ...), ...], in the same order. All of them are asked at once
        and Live answers them together, so reading a whole mixer takes a moment and not a tenth of a second per value.
        An answer that got lost is asked for again on its own."""
        questions = [tuple(q) for q in questions]
        answers = [None] * len(questions)
        wait = timeout or self.timeout
        for first in range(0, len(questions), _AT_ONCE):
            part = range(first, min(first + _AT_ONCE, len(questions)))
            with self._lock:
                open_ = {}                               # address -> the questions on it that have no answer yet
                for i in part:
                    open_.setdefault(questions[i][0], []).append(i)
                for address in open_:
                    q = self._waiting.setdefault(address, queue.Queue())
                    while not q.empty():
                        q.get_nowait()
                for i in part:
                    self.send(*questions[i])
                deadline = time.monotonic() + wait       # moved on by every answer: a busy Live is not a dead one
                for address, left in open_.items():
                    while left:
                        try:
                            r = self._waiting[address].get(timeout=max(0.0, deadline - time.monotonic()))
                        except queue.Empty:
                            break
                        hit = next((i for i in left if _is_answer_to(questions[i][1:], r)), None)
                        if hit is None:                  # a late answer to an earlier question
                            continue
                        left.remove(hit)
                        answers[hit] = _Reply(r)
                        answers[hit].address = address
                        deadline = time.monotonic() + wait
            if all(answers[i] is None for i in part):
                address, *args = questions[first]
                raise LiveError(f"no reply to {address} {tuple(args)} — is Live open with AbletonOSC enabled?")
            for i in part:
                if answers[i] is None:
                    answers[i] = self.query(*questions[i], timeout=timeout)
        return answers

    def ping(self):
        try:
            return self.query("/live/test", timeout=1.0)[0] == "ok"
        except LiveError:
            return False

    # ---------- tracks ----------
    def tracks(self, refresh=False):
        """List of (id, name) incl. returns (-2, -3, …) and master (-1)."""
        if self._tracks is None or refresh:
            names = list(self.query("/live/song/get/track_names"))
            rets = list(self.query("/live/song/get/return_track_names"))
            self._tracks = [(i, n) for i, n in enumerate(names)] + \
                           [(-2 - i, n) for i, n in enumerate(rets)] + [(MASTER, "Master")]
        return self._tracks

    def tid(self, track):
        if isinstance(track, int):
            return track
        if re.fullmatch(r"-?\d+", str(track)):
            return int(track)
        t = _fold(track)
        if not t.strip():                                # an empty shell variable: never "the only track that matches"
            raise LiveError("no track name was given")
        tr = self.tracks()
        rets = [x for x in tr if x[0] <= -2]
        if len(t) == 1 and t.isalpha() and 0 <= ord(t) - 97 < len(rets):   # "A", "B" → returns
            return rets[ord(t) - 97][0]
        if t == "master":                                # always the master track, also beside a track named "Master"
            return MASTER
        exact = [i for i, n in tr if _fold(n) == t]
        if len(exact) > 1:                               # two tracks with one name: say so, never pick the first
            raise LiveError(f"{len(exact)} tracks are named {track!r}: use the number instead "
                            f"({', '.join(str(i) for i in exact)}; `hypnomix live tracks` lists them)")
        if exact:
            return exact[0]
        pre = [(i, n) for i, n in tr if _fold(n).startswith(t) or re.sub(r"^\d+-", "", _fold(n)).startswith(t)]
        if len(pre) == 1:
            return pre[0][0]
        sub = [(i, n) for i, n in tr if t in _fold(n)]
        if len(sub) == 1:
            return sub[0][0]
        raise LiveError(f"track {track!r} {'ambiguous: ' + str([n for _, n in pre or sub]) if (pre or sub) else 'not found'}")

    def name(self, tid):
        return dict(self.tracks()).get(tid, str(tid))

    # ---------- mixer ----------
    def get_volume(self, track):
        return self.query("/live/track/get/volume", self.tid(track))[1]

    def set_volume(self, track, value):
        self.send("/live/track/set/volume", self.tid(track), float(value))

    def _vol_str(self, tid, v):
        return self.query("/live/track/get/volume_string", tid, float(v))[2]

    @staticmethod
    def _parse_db(s):
        s = str(s)
        if "inf" in s.lower():
            return float("-inf")
        m = re.search(r"-?\d+(?:\.\d+)?|-?\.\d+", s)
        if not m:
            raise LiveError(f"Live answered with a level that has no number in it: {s!r}")
        return float(m.group())

    def get_db(self, track):
        tid = self.tid(track)
        return self._parse_db(self._vol_str(tid, self.get_volume(tid)))

    def get_dbs(self, tids):
        """[(fader value, dB), ...] of many tracks (by number), read together."""
        vols = [r[1] for r in self.query_many([("/live/track/get/volume", t) for t in tids])]
        shown = self.query_many([("/live/track/get/volume_string", t, float(v)) for t, v in zip(tids, vols)])
        return [(v, self._parse_db(r[2])) for v, r in zip(vols, shown)]

    def set_db(self, track, db):
        """Set fader to an exact dB by bisecting Live's own value→string mapping."""
        tid = self.tid(track)
        if db != db:                                     # not a number: the search below would end at silence
            raise LiveError("the level to set is not a number")
        lo, hi = 0.0, 1.0
        for _ in range(22):
            mid = (lo + hi) / 2
            if self._parse_db(self._vol_str(tid, mid)) < db:
                lo = mid
            else:
                hi = mid
        self.set_volume(tid, hi)
        return self.get_db(tid)

    def nudge_db(self, track, delta):
        return self.set_db(track, self.get_db(track) + delta)

    def get_pan(self, track):
        return self.query("/live/track/get/panning", self.tid(track))[1]

    def set_pan(self, track, value):       # -1 … 1
        self.send("/live/track/set/panning", self.tid(track), float(value))

    def _send_id(self, ret):
        rets = [x for x in self.tracks() if x[0] <= -2]
        if isinstance(ret, int):
            return ret
        rid = self.tid(ret)
        return [i for i, _ in rets].index(rid)

    def get_send(self, track, ret):
        return self.query("/live/track/get/send", self.tid(track), self._send_id(ret))[2]

    def set_send(self, track, ret, value):  # 0 … 1
        self.send("/live/track/set/send", self.tid(track), self._send_id(ret), float(value))

    def mute(self, track, on=True):
        self.send("/live/track/set/mute", self.tid(track), int(bool(on)))

    def solo(self, track, on=True):
        self.send("/live/track/set/solo", self.tid(track), int(bool(on)))

    def meter(self, track):
        tid = self.tid(track)
        return (self.query("/live/track/get/output_meter_left", tid)[1],
                self.query("/live/track/get/output_meter_right", tid)[1])

    # ---------- devices ----------
    def devices(self, track):
        return list(self.query("/live/track/get/devices/name", self.tid(track))[1:])

    def did(self, track, device):
        if isinstance(device, int) or re.fullmatch(r"\d+", str(device)):
            return int(device)
        names = self.devices(track)
        d = _fold(device)                                # the device with exactly this name before one that contains it
        hits = [i for i, n in enumerate(names) if _fold(n) == d] or [i for i, n in enumerate(names) if d in _fold(n)]
        if not hits:
            raise LiveError(f"device {device!r} not on {self.name(self.tid(track))}: {names}")
        return hits[0]

    def params(self, track, device):
        tid, did = self.tid(track), self.did(track, device)
        names, vals, mins, maxs = (r[2:] for r in self.query_many(
            [(f"/live/device/get/parameters/{what}", tid, did) for what in ("name", "value", "min", "max")]))
        return [dict(id=i, name=n, value=v, min=a, max=b) for i, (n, v, a, b) in enumerate(zip(names, vals, mins, maxs))]

    def pid(self, track, device, param):
        if isinstance(param, int) or re.fullmatch(r"\d+", str(param)):
            return int(param)
        ps = self.params(track, device)
        p = _fold(param)
        hits = [x["id"] for x in ps if _fold(x["name"]) == p] or [x["id"] for x in ps if p in _fold(x["name"])]
        if not hits:
            raise LiveError(f"param {param!r} not found; first few: {[x['name'] for x in ps[:20]]}")
        return hits[0]

    def get_param(self, track, device, param):
        tid, did = self.tid(track), self.did(track, device)
        pid = self.pid(tid, did, param)
        v = self.query("/live/device/get/parameter/value", tid, did, pid)[3]
        s = self.query("/live/device/get/parameter/value_string", tid, did, pid)[3]
        return v, s

    def set_param(self, track, device, param, value):
        """Raw parameter value (same units Live reports in params(): often 0…1 for plugins)."""
        tid, did = self.tid(track), self.did(track, device)
        pid = self.pid(tid, did, param)
        self.send("/live/device/set/parameter/value", tid, did, pid, float(value))
        return self.get_param(tid, did, pid)

    @staticmethod
    def _num(s):
        """'1.80 kHz' -> 1800, '-2.5 dB' -> -2.5, '0.71' -> 0.71, '250 ms' -> 250."""
        s = str(s)
        if re.search(r"\binf\b", s.lower()):               # "-inf dB": the bottom of a level control
            return float("-inf") if "-" in s else float("inf")
        m = re.search(r"-?\d+(?:\.\d+)?|-?\.\d+", s)
        if not m:
            raise LiveError(f"no number in {s!r}")
        v = float(m.group())
        if re.search(r"\dk(Hz)?\b|kHz", s):
            return v * 1000                                  # kHz -> Hz
        if re.search(r"[\d.]\s*s\b", s) and "ms" not in s:
            return v * 1000                                  # seconds -> ms (targets for times are in ms)
        return v

    def set_param_display(self, track, device, param, target, lo=None, hi=None, iters=24):
        """Set a parameter so Live *displays* `target` (Hz, dB, ms, …), by bisecting the raw value.
        Assumes the display rises with the raw value (true for EQ freq/gain/Q, times, levels)."""
        tid, did = self.tid(track), self.did(track, device)
        pid = self.pid(tid, did, param)
        if target != target:                             # not a number: the search below would end at the minimum
            raise LiveError("the value to set is not a number")
        ps = self.params(tid, did)
        if not 0 <= pid < len(ps):
            raise LiveError(f"that device has {len(ps)} parameters; there is no number {pid}")
        p = ps[pid]
        lo = p["min"] if lo is None else lo
        hi = p["max"] if hi is None else hi
        try:
            for _ in range(iters):
                mid = (lo + hi) / 2
                self.send("/live/device/set/parameter/value", tid, did, pid, float(mid))
                v = self._num(self.query("/live/device/get/parameter/value_string", tid, did, pid)[3])
                if v < target:
                    lo = mid
                else:
                    hi = mid
        except BaseException:                            # Live stopped answering, or Ctrl-C: the search has left the
            try:                                         # control at a trial value, so put back what it was
                self.send("/live/device/set/parameter/value", tid, did, pid, float(p["value"]))
            except (LiveError, TypeError, ValueError):
                pass
            raise
        self.send("/live/device/set/parameter/value", tid, did, pid, float(hi))
        return self.get_param(tid, did, pid)

    # ---------- song / transport ----------
    def tempo(self):
        return self.query("/live/song/get/tempo")[0]

    def beats_per_bar(self):
        try:
            return self.query("/live/song/get/signature_numerator")[0]
        except LiveError:
            return 4

    def play_range(self, bar, bars, loop=True):
        """Loop bars [bar, bar+bars) in arrangement and start playback from `bar`."""
        """Returns seconds per pass. Use play_from() when you need the exact position."""
        self.play_from(bar, loop_bars=bars if loop else None)
        return bars * self.beats_per_bar() * 60.0 / self.tempo()

    def is_playing(self):
        return bool(self.query("/live/song/get/is_playing")[0])

    def position(self):
        return self.query("/live/song/get/current_song_time")[0]

    def play_from(self, bar, loop_bars=None, tries=3):
        """Start playback at `bar` and return the confirmed position in beats.
        (Live ignores or resets a position sent while stopped — start_playing jumps to the
        start marker and a second Stop rewinds to 0 — so: play, then jump while playing.)"""
        bpb = self.beats_per_bar()
        start = (bar - 1) * bpb
        if loop_bars:
            self.send("/live/song/set/loop", 0)
            self.send("/live/song/set/loop_start", float(start))
            self.send("/live/song/set/loop_length", float(loop_bars * bpb))
            self.send("/live/song/set/loop", 1)
        self.t_started = None                        # wall-clock time playback began (if we began it)
        if not self.is_playing():
            self.t_started = time.time()
            self.send("/live/song/continue_playing")
            time.sleep(0.1)
        for _ in range(tries):
            self.send("/live/song/set/current_song_time", float(start))
            time.sleep(0.12)
            pos, self.t_pos = self.position(), time.time()
            if start - 0.25 <= pos <= start + bpb:
                return pos
        self.stop()
        raise LiveError(f"asked Live to play from beat {start:g} (bar {bar}) but it is at beat {pos:.1f}")

    def play(self):
        self.send("/live/song/continue_playing")

    def stop(self):
        self.send("/live/song/stop_playing")

    def cues(self):
        c = self.query("/live/song/get/cue_points")
        return list(zip(c[::2], c[1::2]))

    # ---------- tracking (recording real instruments) ----------
    def arm(self, track, on=True):
        self.send("/live/track/set/arm", self.tid(track), int(bool(on)))

    def armed(self, track):
        return bool(self.query("/live/track/get/arm", self.tid(track))[1])

    def inputs(self, track):
        tid = self.tid(track)
        return (list(self.query("/live/track/get/available_input_routing_types", tid)[1:]),
                list(self.query("/live/track/get/available_input_routing_channels", tid)[1:]),
                self.query("/live/track/get/input_routing_type", tid)[1],
                self.query("/live/track/get/input_routing_channel", tid)[1])

    def set_input(self, track, kind=None, channel=None):
        tid = self.tid(track)
        if kind:
            self.send("/live/track/set/input_routing_type", tid, kind)
            time.sleep(0.1)
        if channel:
            self.send("/live/track/set/input_routing_channel", tid, channel)
        return self.inputs(tid)[2:]

    def monitor(self, track, mode):
        """mode: in / auto / off (Live's 0 = In, 1 = Auto, 2 = Off)."""
        self.send("/live/track/set/current_monitoring_state", self.tid(track), {"in": 0, "auto": 1, "off": 2}[mode])

    def record(self, bar, bars, passes=1, preroll=1):
        """Punch-record bars [bar, bar+bars) on every armed track, looping `passes` times (Live 12 keeps
        each pass as a take lane). Blocks until done, then stops. Returns seconds recorded."""
        bpb, tempo = self.beats_per_bar(), self.tempo()
        start = (bar - 1) * bpb
        self.send("/live/song/set/loop_start", float(start))
        self.send("/live/song/set/loop_length", float(bars * bpb))
        self.send("/live/song/set/loop", 1 if passes > 1 else 0)
        try:
            self.send("/live/song/set/punch_in", 1)
            self.send("/live/song/set/punch_out", 1)
            self.send("/live/song/set/record_mode", 1)
            self.play_from(max(1, bar - preroll))
            time.sleep((preroll + bars * passes) * bpb * 60 / tempo + 0.2)
        finally:                                         # also after Ctrl-C or a Live that stopped answering: never
            for address, *v in (("/live/song/set/record_mode", 0), ("/live/song/stop_playing",),   # left recording
                                ("/live/song/set/punch_in", 0), ("/live/song/set/punch_out", 0)):
                try:
                    self.send(address, *v)
                except LiveError:
                    pass
        return bars * passes * bpb * 60 / tempo

    # ---------- starting a song (teacher mode) ----------
    def set_tempo(self, bpm):
        self.send("/live/song/set/tempo", float(bpm))

    def metronome(self, on=None):
        """Switch the click on or off (None: just read it)."""
        if on is not None:
            self.send("/live/song/set/metronome", int(bool(on)))
            time.sleep(0.05)
        return bool(self.query("/live/song/get/metronome")[0])

    def new_track(self, kind="audio", name=None):
        """A new audio or MIDI track at the end of the list; returns its index."""
        before = len(self.query("/live/song/get/track_names"))
        self.send(f"/live/song/create_{'midi' if kind == 'midi' else 'audio'}_track", -1)
        t0 = time.time()
        while time.time() - t0 < 3:
            names = self.query("/live/song/get/track_names")
            if len(names) > before:
                break
            time.sleep(0.1)
        else:
            raise LiveError("Live didn't add the track")
        tid = len(names) - 1
        if name:
            self.send("/live/track/set/name", tid, str(name))
        self._tracks = None
        return tid

    def new_clip(self, track, slot, beats, name=None):
        """An empty MIDI clip `beats` long in a Session View slot."""
        tid = self.tid(track)
        self.send("/live/clip_slot/create_clip", tid, int(slot), float(beats))
        time.sleep(0.2)
        if name:
            self.send("/live/clip/set/name", tid, int(slot), str(name))

    def add_notes(self, track, slot, notes):
        """notes: (pitch, start beat, length in beats, velocity) each."""
        tid, flat = self.tid(track), []
        for p, s, d, v in notes:
            flat += [int(p), float(s), float(d), int(v), False]
        for i in range(0, len(flat), 5 * 64):              # small OSC packets
            self.send("/live/clip/add/notes", tid, int(slot), *flat[i:i + 5 * 64])

    def fire_clip(self, track, slot):
        self.send("/live/clip/fire", self.tid(track), int(slot))

    def load_browser_item(self, track, category="drums", name=""):
        """A drum kit (category "drums", empty name: the first kit) or an instrument from Live's browser."""
        try:
            r = self.query("/live/track/load_browser_item", self.tid(track), category, name, timeout=4.0)
        except LiveError:
            raise LiveError("Live's AbletonOSC script is older than this HypnoMix: run Setup → Ableton Live (or "
                            "`hypnomix install`), then restart Live")
        if not r[1]:
            raise LiveError(f"Live's browser has no {category[:-1] if category.endswith('s') else category} called {name or 'Kit'!r}")
        return r[2]

    # ---------- building chains (needs hypnomix's AbletonOSC patch) ----------
    def load_stock_device(self, track, name, timeout=4.0):
        """Load a stock Live device (browser name, e.g. "EQ Eight") at the end of a track's chain.
        Returns the new device's index."""
        tid = self.tid(track)
        before = len(self.devices(tid))
        try:
            r = self.query("/live/track/load_stock_device", tid, name, timeout=3.0)
        except LiveError:
            raise LiveError("Live's AbletonOSC script is missing HypnoMix's device loader: run `hypnomix install`, "
                            "then restart Live")
        if not r[1]:
            raise LiveError(f"Live has no stock device called {name!r} (Live Lite/Intro lack some devices)")
        t0 = time.time()
        while time.time() - t0 < timeout:
            names = self.devices(tid)
            if len(names) > before:
                return len(names) - 1
            time.sleep(0.15)
        raise LiveError(f"{name} didn't appear on {self.name(tid)}")

    def set_send_db(self, track, ret, db):
        """Set a send to an exact dB by bisecting Live's own display (needs HypnoMix's AbletonOSC patch)."""
        tid, sid = self.tid(track), self._send_id(ret)
        if db != db:
            raise LiveError("the level to set is not a number")
        lo, hi = 0.0, 1.0
        for _ in range(20):
            mid = (lo + hi) / 2
            s = self.query("/live/track/get/send_string_for", tid, sid, float(mid))[3]
            if self._parse_db(s) < db:
                lo = mid
            else:
                hi = mid
        self.send("/live/track/set/send", tid, sid, float(hi))
        return self.get_send(tid, sid)

    def find_param(self, track, device, candidates):
        """First parameter whose name matches one of `candidates` (exact, then contains). None if absent."""
        ps = self.params(track, device)
        for c in candidates:
            for p in ps:
                if _fold(p["name"]) == _fold(c):
                    return p
        for c in candidates:
            for p in ps:
                if _fold(c) in _fold(p["name"]):
                    return p
        return None

    # ---------- snapshots ----------
    def _pans_and_sends(self, tids, n_rets):
        """({track: pan}, {(track, send number): level}) of the tracks that have them, read together."""
        pans = [t for t in tids if t != MASTER]
        sends = [(t, k) for t in tids if t >= 0 for k in range(n_rets)]
        got = self.query_many([("/live/track/get/panning", t) for t in pans]
                              + [("/live/track/get/send", t, k) for t, k in sends])
        return ({t: r[1] for t, r in zip(pans, got)}, {tk: r[2] for tk, r in zip(sends, got[len(pans):])})

    def snapshot(self):
        """{track name: {id, db, volume, pan, sends}}. Two tracks with the same name are both kept: the first keeps
        the plain name, each later one is listed as "Name [id]" (restore() goes by "id", so every fader comes back).
        Sends are keyed by return name the same way, in return order (restore() goes by that order)."""
        rets = [x for x in self.tracks(refresh=True) if x[0] <= -2]
        send_keys = []
        for rid, rn in rets:
            send_keys.append(rn if rn not in send_keys else f"{rn} [{rid}]")
        out = {}
        tids = [tid for tid, _ in self.tracks()]
        faders = self.get_dbs(tids)                      # each fader is asked once: its dB is read off that same value
        pans, sends = self._pans_and_sends(tids, len(rets))
        for (tid, n), (vol, db) in zip(self.tracks(), faders):
            d = {"id": tid, "db": db, "volume": vol}
            if tid != MASTER:
                d["pan"] = pans[tid]
            if tid >= 0:
                d["sends"] = {send_keys[k]: sends[tid, k] for k in range(len(rets))}
            out[n if n not in out else f"{n} [{tid}]"] = d
        return out

    def restore(self, snap, eps=1e-4):
        """Put faders/pans/sends back — writing ONLY values that differ. Writing an automated
        control in Live overrides (disables) its automation, so untouched controls must stay untouched."""
        if not isinstance(snap, dict):
            raise LiveError("that is not a mixer snapshot")
        for name, d in snap.items():                     # all of it is checked before the first fader moves
            sends = d.get("sends", {}) if isinstance(d, dict) else None
            if not (isinstance(d, dict) and _whole(d.get("id")) and _finite(d.get("volume"))
                    and ("pan" not in d or _finite(d["pan"]))
                    and isinstance(sends, dict) and all(_finite(v) for v in sends.values())):
                raise LiveError(f"the snapshot's entry for {name!r} is damaged; nothing was changed")
        known = set(dict(self.tracks(refresh=True)))
        n_rets = sum(1 for t in known if t <= -2)
        self.restore_skipped = []                        # tracks deleted since the snapshot: Live never answers for
        n = 0                                            # them, which used to stop the restore half-way
        tids = list(dict.fromkeys(d["id"] for d in snap.values() if d["id"] in known))
        vols = {t: r[1] for t, r in zip(tids, self.query_many([("/live/track/get/volume", t) for t in tids]))}
        pans, sends = self._pans_and_sends(tids, n_rets)
        for name, d in snap.items():
            tid = d["id"]
            if tid not in known:
                self.restore_skipped.append(name)
                continue
            if abs(vols[tid] - d["volume"]) > eps:
                self.set_volume(tid, d["volume"]); n += 1
            if "pan" in d and tid != MASTER and abs(pans[tid] - d["pan"]) > eps:
                self.set_pan(tid, d["pan"]); n += 1
            for k, (rn, v) in enumerate(d.get("sends", {}).items()):
                if k >= n_rets or tid < 0:               # a return that is no longer there
                    break
                if abs(sends[tid, k] - v) > eps:
                    self.send("/live/track/set/send", tid, k, float(v)); n += 1
        return n

    def reenable_automation(self):
        """Same as Live's 'Re-Enable Automation' button: every overridden envelope plays again."""
        self.send("/live/song/re_enable_automation")

    def _close_client(self):
        sock = getattr(self.client, "_sock", None)       # python-osc keeps its sending socket open for good
        try:
            if sock is not None:
                sock.close()
        except OSError:
            pass

    def close(self):
        try:
            self.server.shutdown()
            self.server.server_close()
        finally:
            self._close_client()


def detect_transport(host=HOST, oscquery_port=7120, timeout=0.4):
    """Auto-detect whether LiveOSCQuery (port 7120) is running; otherwise fall back to AbletonOSC."""
    from hypnomix.live.oscquery import detect_live_transport
    return detect_live_transport(host=host, oscquery_port=oscquery_port, timeout=timeout)


def connect_live(transport="auto", timeout=2.0, host=HOST, oscquery_port=7120, probe_timeout=0.4):
    """Connect to Ableton Live via auto-detected LiveOSCQuery (port 7120) or AbletonOSC (11000/11001).

    When ``transport == "auto"``, prefers LiveOSCQuery if port ``oscquery_port`` answers ``?HOST_INFO``,
    falling back seamlessly to ``Live(timeout=timeout)`` (AbletonOSC) when LiveOSCQuery is absent.
    """
    from hypnomix.live.oscquery import LiveOSCQuery

    mode = str(transport or "auto").strip().lower()
    if mode not in ("auto", "oscquery", "abletonosc", "osc"):
        raise ValueError(f"transport must be 'auto', 'oscquery', or 'abletonosc', got {transport!r}")
    if mode == "oscquery":
        return LiveOSCQuery(host=host, http_port=oscquery_port, timeout=timeout)
    if mode == "auto":
        probe = LiveOSCQuery(host=host, http_port=oscquery_port, timeout=probe_timeout)
        if probe.is_available():
            return LiveOSCQuery(host=host, http_port=oscquery_port, timeout=timeout)
    return Live(timeout=timeout)


_CLI_COMMANDS = {"status", "tracks", "db", "nudge", "send", "pan", "mute", "solo", "devices", "params", "param",
                 "paramd", "play", "stop", "cues", "snapshot", "restore", "arm", "inputs", "input", "monitor",
                 "record", "reenable"}
# command -> (fewest arguments, how to call it, positions that must be numbers): checked before Live is asked anything,
# so a forgotten argument or a typed word where a number goes is one plain line, not a crash record
_CLI_ARGS = {
    "db": (1, "db TRACK [DB]", (1,)), "nudge": (2, "nudge TRACK DB", (1,)), "send": (2, "send TRACK RETURN [0..1]", (2,)),
    "pan": (1, "pan TRACK [-1..1]", (1,)), "devices": (1, "devices TRACK", ()), "params": (2, "params TRACK DEVICE", ()),
    "param": (3, "param TRACK DEVICE PARAM [VALUE]", (3,)), "paramd": (4, "paramd TRACK DEVICE PARAM VALUE", (3,)),
    "play": (1, "play BAR [BARS]", (0, 1)), "restore": (1, "restore SNAPSHOT.json", ()), "inputs": (1, "inputs TRACK", ()),
    "input": (1, "input TRACK [TYPE] [CHANNEL]", ()), "monitor": (2, "monitor TRACK in|auto|off", ()),
    "record": (2, "record BAR BARS [PASSES]", (0, 1, 2)),
}
_CLI_WHOLE = {"play", "record"}          # their numbers are whole bars and passes


def _cli_check(cmd, a):
    """Exit with one plain usage line when `cmd` was given too few arguments or a word where a number goes."""
    if cmd not in _CLI_ARGS:
        return
    need, how, numbers = _CLI_ARGS[cmd]
    if len(a) < need:
        sys.exit(f"usage: hypnomix live {how}   (got {a!r})")
    for i in numbers:
        if i < len(a):
            try:
                v = int(a[i]) if cmd in _CLI_WHOLE else float(a[i])
            except ValueError:
                sys.exit(f"usage: hypnomix live {how}   ({a[i]!r} is not a {'whole ' if cmd in _CLI_WHOLE else ''}number)")
            if v != v or v in (float("inf"), float("-inf")):
                sys.exit(f"usage: hypnomix live {how}   ({a[i]!r} is not a number Live can take)")
            if cmd in _CLI_WHOLE and v < 1:
                sys.exit(f"usage: hypnomix live {how}   (bars and passes start at 1; got {a[i]!r})")
    if cmd == "monitor" and a[1] not in ("in", "auto", "off"):
        sys.exit(f"usage: hypnomix live {how}   (got {a[1]!r})")


def _cli(argv):
    if not argv or argv[0] == "help" or any(x in ("-h", "--help") for x in argv):   # asking for help ("live -h", "live status -h") does nothing else: it does not even ask Live to answer
        print(__doc__); return
    if argv[0] not in _CLI_COMMANDS:   # a typo or a flag: say so before asking Live anything (it used to print help and exit 0)
        what = "option" if argv[0].startswith("-") else "command"
        sys.exit(f"Unknown {what}: {argv[0]} (run `hypnomix live --help` to see commands).")
    cmd, a = argv[0], argv[1:]
    _cli_check(cmd, a)
    snap = None
    if cmd == "restore":                 # read before Live is asked: a file that is not a snapshot is said plainly
        try:
            snap = json.loads(Path(a[0]).read_text(encoding="utf-8-sig"))   # also one saved by Notepad (a BOM first)
        except OSError as e:
            sys.exit(f"can't read {a[0]}: {(e.strerror or str(e)).lower()}")
        except ValueError:
            snap = None
        if isinstance(snap, dict) and isinstance(snap.get("mix"), dict) and "metrics" in snap:
            snap = snap["mix"]           # a take's .json from `hypnomix loop`: its mixer snapshot is under "mix"
        if not isinstance(snap, dict) or not all(isinstance(d, dict) and "id" in d and "volume" in d for d in snap.values()):
            sys.exit(f"{a[0]} is not a mixer snapshot (make one with `hypnomix live snapshot`).")
    live = Live()
    if not live.ping():
        if cmd == "status":
            from hypnomix.live.oscquery import LiveOSCQuery
            oq = LiveOSCQuery(timeout=0.5)
            if oq.is_available():
                bpm = oq.get_tempo()
                bpm_s = f"{bpm:.1f} BPM" if bpm is not None else "? BPM"
                print(f"connected via LiveOSCQuery (port {oq.http_port}) · {bpm_s} · {len(oq.list_tracks())} tracks")
                return
        sys.exit("Live isn't answering on port 11000 (AbletonOSC) or port 7120 (LiveOSCQuery). Open Live, then Settings > Link, Tempo & MIDI > "
                 "Control Surface: AbletonOSC or LiveOSCQuery (restart Live once after installing the script).")
    num = lambda s: float(s)
    if cmd == "status":
        print(f"connected · {live.tempo():.1f} BPM · {len(live.tracks())} tracks (incl. returns + master)")
    elif cmd == "tracks":
        for (tid, n), (_, db) in zip(live.tracks(), live.get_dbs([tid for tid, _ in live.tracks()])):
            print(f"{tid:>4}  {n:<28} {db:>7.1f} dB")
    elif cmd == "db":
        print(f"{live.name(live.tid(a[0]))}: {live.set_db(a[0], num(a[1])) if len(a) > 1 else live.get_db(a[0]):.2f} dB")
    elif cmd == "nudge":
        print(f"{live.name(live.tid(a[0]))}: {live.nudge_db(a[0], num(a[1])):.2f} dB")
    elif cmd == "send":
        if len(a) > 2:
            live.set_send(a[0], a[1], num(a[2]))
        print(f"{a[0]} → {a[1]}: {live.get_send(a[0], a[1]):.3f}")
    elif cmd == "pan":
        if len(a) > 1:
            live.set_pan(a[0], num(a[1]))
        print(f"{a[0]} pan {live.get_pan(a[0]):+.2f}")
    elif cmd in ("mute", "solo"):
        # strict: TRACK and 0/1 are both required, so a missing shell variable can't turn
        # "solo $T 0" into "solo 0" (which would solo track 0)
        if len(a) != 2 or a[1] not in ("0", "1"):
            sys.exit(f"usage: {cmd} TRACK 0|1   (got {a!r})")
        getattr(live, cmd)(a[0], int(a[1]))
    elif cmd == "devices":
        for i, n in enumerate(live.devices(a[0])):
            print(f"{i:>3}  {n}")
    elif cmd == "params":
        for p in live.params(a[0], a[1]):
            print(f"{p['id']:>4}  {p['name']:<40} {p['value']:.4g}  [{p['min']:.4g} … {p['max']:.4g}]")
    elif cmd == "param":
        v = live.set_param(*a[:3], num(a[3])) if len(a) > 3 else live.get_param(*a[:3])
        print(f"{a[2]} = {v[0]:.4g}  ({v[1]})")
    elif cmd == "paramd":
        v = live.set_param_display(*a[:3], num(a[3]))
        print(f"{a[2]} = {v[0]:.4g}  ({v[1]})")
    elif cmd == "play":
        secs = live.play_range(int(a[0]), int(a[1]) if len(a) > 1 else 8)
        print(f"looping bars {a[0]}–{int(a[0]) + (int(a[1]) if len(a) > 1 else 8) - 1} ({secs:.1f} s per pass)")
    elif cmd == "stop":
        live.stop()
    elif cmd == "cues":
        for n, t in live.cues():
            print(f"bar {t / live.beats_per_bar() + 1:>6.1f}  {n}")
    elif cmd == "snapshot":
        out = Path(a[0]) if a else __import__("hypnomix.core.paths", fromlist=["out"]).out("snapshots") / f"mix-{time.strftime('%Y%m%d-%H%M%S')}.json"
        from hypnomix.core import atomic
        text = json.dumps(live.snapshot(), indent=1)     # all of it first: Live going quiet half-way writes nothing
        try:
            atomic.write_text(out, text, backup=False)   # whole or not at all: `restore` reads this back
        except OSError as e:
            sys.exit(f"can't save {out}: {(e.strerror or str(e)).lower()}")
        print(f"saved {out}")
    elif cmd == "restore":
        print(f"restored ({live.restore(snap)} controls changed)")
        if live.restore_skipped:
            print(f"  left alone, not in this set any more: {', '.join(live.restore_skipped)}")
    elif cmd == "arm":
        if len(a) != 2 or a[1] not in ("0", "1"):
            sys.exit(f"usage: arm TRACK 0|1   (got {a!r})")
        on = int(a[1])
        live.arm(a[0], on); print(f"{a[0]} {'armed' if on else 'disarmed'}")
    elif cmd == "inputs":
        types, chans, cur_t, cur_c = live.inputs(a[0])
        print(f"current: {cur_t} / {cur_c}\ntypes: {types}\nchannels: {chans}")
    elif cmd == "input":
        print(live.set_input(a[0], a[1] if len(a) > 1 else None, a[2] if len(a) > 2 else None))
    elif cmd == "monitor":
        live.monitor(a[0], a[1]); print(f"{a[0]} monitoring {a[1]}")
    elif cmd == "record":
        passes = int(a[2]) if len(a) > 2 else 1
        print(f"recording bars {a[0]}-{int(a[0]) + int(a[1]) - 1} on armed tracks, {passes} pass(es) ...")
        live.record(int(a[0]), int(a[1]), passes)
        print("done. Each pass is in the track's take lanes (Live 12) or the arrangement.")
    elif cmd == "reenable":
        live.reenable_automation(); print("automation re-enabled")
    else:
        print(__doc__)


if __name__ == "__main__":
    try:
        _cli(sys.argv[1:])
    except LiveError as e:
        sys.exit(str(e))
