"""Space checks in `devices`: delay times against the song's tempo, and reverb low cuts (plus bass/kick notes),
across Live (.als), REAPER (.rpp) and HypnoMix Studio (.ardour). Small synthetic fixtures, no DAW needed.

Also the Modular Rack's own space effects: the reverb's Decay knob (how long the tail takes to fall 60 dB) and the
delay's Ping-Pong switch (repeats bounce left-right, or stay on their side), run against a stand-in sound card."""
import gzip
import json
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

from hypnomix import project as PJ
from hypnomix.engineer import devices as DV
from hypnomix.workflow import devices_project as DP
from tests.test_ardour_devices3 import ctl, eq as ardour_eq
from tests.test_ardour_groups import SR, route
from tests.test_reaper_devices import chain, no_highpass, reaeq, track as rpp_track, write_project
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


def _live_track(tag, name, devices_xml):
    return ET.fromstring(
        f'<{tag}><Name><EffectiveName Value="{name}"/></Name>'
        f'<DeviceChain><Mixer><Speaker><Manual Value="true"/></Speaker></Mixer>'
        f'<DeviceChain><Devices>{devices_xml}</Devices></DeviceChain></DeviceChain></{tag}>'
    )


def _live_delay(synced=False, time_s=0.29, tag="Delay"):
    p = "DelayLine_" if tag == "Delay" else "Delay_"
    return (f'<{tag}><On><Manual Value="true"/></On>'
            f'<{p}SyncL><Manual Value="{"true" if synced else "false"}"/></{p}SyncL>'
            f'<{p}TimeL><Manual Value="{time_s}"/></{p}TimeL></{tag}>')


def _live_reverb(low_cut_on=False, low_cut_hz=250.0):
    # Live stores the input filter as a centre (BandFreq) and a width in octaves (BandWidth): 2 octaves wide puts the
    # low cut at half the centre.
    return (f'<Reverb><On><Manual Value="true"/></On>'
            f'<BandLowOn><Manual Value="{"true" if low_cut_on else "false"}"/></BandLowOn>'
            f'<BandFreq><Manual Value="{low_cut_hz * 2}"/></BandFreq>'
            f'<BandWidth><Manual Value="2"/></BandWidth></Reverb>')


def _reaverbate():
    return ('      BYPASS 0 0 0\n'
            '      <VST "VST: ReaVerbate (Cockos)" reaverbate.vst.dylib 0 "" 1919252066<56535472657662726561766572626174> ""\n'
            '        Z2VyduVe7f4CAAAAAQAAAAAAAAACAAAAAAAAAAIAAAABAAAAAAAAAAIAAAAAAAAACAAAAAAAAAAAABAA\n'
            '        776t3g3wrd4=\n        AAAQAAAA\n      >\n'
            '      FXID {55555555-5555-5555-5555-555555555555}\n')


class LiveSpaceChecks(unittest.TestCase):
    def test_unsynced_delay_off_tempo_gets_suggestion(self):
        t = _live_track("ReturnTrack", "Delay Return", _live_delay(synced=False, time_s=0.275))
        items, notes = DV.review_track("Delay Return", "other", t, None, 120.0, root_tag="ReturnTrack")
        self.assertEqual(notes, [])
        for it in items:
            it.update(track="Delay Return", role="other")
        fs = DV.findings(items)
        self.assertEqual(len(fs), 1)
        f = fs[0]
        self.assertEqual(f["kind"], "delay-time")
        self.assertEqual(f["applies"], "manual")
        self.assertIn("250 ms", f["problem"])
        self.assertIn("1/8", f["problem"])
        self.assertIn("free", f["fix"].lower())

    def test_synced_delay_and_free_within_5_percent_get_no_finding(self):
        t_sync = _live_track("ReturnTrack", "Delay A", _live_delay(synced=True, time_s=0.29))
        items_s, _ = DV.review_track("Delay A", "other", t_sync, None, 120.0, root_tag="ReturnTrack")
        self.assertEqual(items_s, [])

        t_close = _live_track("ReturnTrack", "Delay B", _live_delay(synced=False, time_s=0.258))  # 3.2% off 250 ms
        items_c, _ = DV.review_track("Delay B", "other", t_close, None, 120.0, root_tag="ReturnTrack")
        self.assertEqual(items_c, [])

        t_short = _live_track("ReturnTrack", "Double", _live_delay(synced=False, time_s=0.022))  # a doubling, not an echo
        items_d, _ = DV.review_track("Double", "other", t_short, None, 120.0, root_tag="ReturnTrack")
        self.assertEqual(items_d, [])

    def test_reverb_low_cut_and_bass_note(self):
        # No low cut -> finding
        t_none = _live_track("ReturnTrack", "Hall", _live_reverb(low_cut_on=False))
        items, _ = DV.review_track("Hall", "other", t_none, None, 120.0, root_tag="ReturnTrack")
        for it in items:
            it.update(track="Hall", role="other")
        fs = DV.findings(items)
        self.assertEqual(len(fs), 1)
        self.assertEqual(fs[0]["kind"], "reverb-lowcut")
        self.assertEqual(fs[0]["applies"], "manual")
        self.assertIn("200-400 Hz", fs[0]["fix"])

        # Return with low cut under 150 Hz -> finding
        t_low = _live_track("ReturnTrack", "Hall", _live_reverb(low_cut_on=True, low_cut_hz=90.0))
        items_l, _ = DV.review_track("Hall", "other", t_low, None, 120.0, root_tag="ReturnTrack")
        for it in items_l:
            it.update(track="Hall", role="other")
        fs_l = DV.findings(items_l)
        self.assertEqual(len(fs_l), 1)
        self.assertIn("90 Hz", fs_l[0]["problem"])
        self.assertIn("200-400 Hz", fs_l[0]["fix"])

        # Return with low cut at 250 Hz -> no finding
        t_ok = _live_track("ReturnTrack", "Hall", _live_reverb(low_cut_on=True, low_cut_hz=250.0))
        items_ok, _ = DV.review_track("Hall", "other", t_ok, None, 120.0, root_tag="ReturnTrack")
        self.assertEqual(items_ok, [])

        # Reverb on a bass track -> gets a note
        t_bass = _live_track("AudioTrack", "Bass", _live_reverb(low_cut_on=True, low_cut_hz=250.0))
        items_b, notes_b = DV.review_track("Bass", "bass", t_bass, None, 120.0, root_tag="AudioTrack")
        self.assertEqual(items_b, [])
        self.assertTrue(any("bass or kick" in n.lower() for n in notes_b), notes_b)


class ReaperSpaceChecks(unittest.TestCase):
    def test_reaverbate_without_and_with_reaeq_low_cut(self):
        with tempfile.TemporaryDirectory() as td:
            p = write_project(td, [
                rpp_track("11111111-1111-1111-1111-111111111111", "Reverb", chain(_reaverbate())),
                rpp_track("22222222-2222-2222-2222-222222222222", "Kick", chain(_reaverbate(), reaeq())),
            ])
            no_highpass(p, "Kick", 1)
            proj = PJ.load(p)
            items, notes = DP.review(proj, SimpleNamespace(files={}), {"Kick": "kick"})
            fs = DP.findings(proj, items)
            rev_fs = [f for f in fs if f["kind"] == "reverb-lowcut"]
            self.assertEqual(len(rev_fs), 2)
            self.assertTrue(all(f["applies"] == "manual" for f in rev_fs))
            self.assertTrue(any("200-400 Hz" in f["fix"] for f in rev_fs))
            self.assertTrue(any("Kick" in n and "bass or kick" in n.lower() for n in notes), notes)

    def test_readelay_params_off_tempo_synced_and_close(self):
        mk = lambda name, params: SimpleNamespace(
            daw="reaper", tempo=120.0,
            tracks=[SimpleNamespace(name=name, index=0, kind="audio", native=None,
                                    devices=[SimpleNamespace(name="VST: ReaDelay (Cockos)", on=True,
                                                             kind="VST", uid="", native=None, params=params)])])
        # Off-tempo: 275 ms at 120 BPM (10% off 1/8 = 250 ms)
        p_off = mk("Delay", {"Sync": 0, "Length (time)": 275.0})
        fs_off = DP.findings(p_off, DP.review(p_off, SimpleNamespace(files={}), {})[0])
        self.assertEqual([f["kind"] for f in fs_off], ["delay-time"])
        self.assertIn("250 ms", fs_off[0]["problem"])
        self.assertIn("1/8", fs_off[0]["problem"])

        # Synced -> no finding
        p_sync = mk("Delay", {"Sync": 1, "Length (time)": 290.0})
        self.assertEqual(DP.review(p_sync, SimpleNamespace(files={}), {})[0], [])

        # Within 5 % -> no finding
        p_close = mk("Delay", {"Sync": 0, "Length (time)": 258.0})
        self.assertEqual(DP.review(p_close, SimpleNamespace(files={}), {})[0], [])


class StudioSpaceChecks(unittest.TestCase):
    def _ace_delay(self, pid, sync, time_ms):
        body = ctl("Sync BPM", sync, 4) + ctl("Time", time_ms, 5)       # ACE Delay's own control names
        return (f'<Processor id="{pid}" name="ACE Delay" active="1" type="lv2" '
                f'unique-id="urn:ardour:a-delay"><lv2/>{body}</Processor>')

    def _ace_reverb(self, pid, hp=0, hp_freq=90):
        # ACE Reverb has only Blend and Room Size: its low cut is an ACE High/Low Pass Filter after it on the bus
        rev = (f'<Processor id="{pid}" name="ACE Reverb" active="1" type="lv2" unique-id="urn:ardour:a-reverb"><lv2/>'
               + ctl("Blend", 1.0, 0) + ctl("Room Size", 0.5, 1) + '</Processor>')
        hplp = (f'<Processor id="{pid}0" name="ACE High/Low Pass Filter" active="1" type="luaproc">'
                + ctl("High Pass Steepness", 1, 0) + ctl("High Pass Cut off frequency", hp_freq, 1) + '</Processor>')
        return rev + (hplp if hp else "")

    def _session(self, routes_xml):
        return (f'<?xml version="1.0" encoding="UTF-8"?><Session version="7004" name="Demo" sample-rate="{SR}">'
                f'<Sources/><Routes>{routes_xml}</Routes><Playlists/>'
                f'<TempoMap superclocks-per-second="282240000"><Tempos><Tempo npm="120" enpm="120" note-type="4" '
                f'type="Constant" quarters="0:0" sclock="0"/></Tempos><Meters><Meter divisions-per-bar="4" note-value="4"/>'
                f'</Meters></TempoMap></Session>')

    def test_studio_delay_and_reverb_checks(self):
        routes = (route(10, "Master", 0, "MasterOut", outs=None)
                  + route(100, "Delay Off", 1, "AudioTrack", procs=self._ace_delay(201, 0, 290))
                  + route(101, "Delay Sync", 2, "AudioTrack", procs=self._ace_delay(202, 1, 290))
                  + route(102, "Delay Close", 3, "AudioTrack", procs=self._ace_delay(203, 0, 258))
                  + route(103, "Reverb Bus", 4, "AudioTrack", procs=self._ace_reverb(204, hp=0))
                  + route(104, "Hall Return", 5, "AudioTrack", procs=self._ace_reverb(205, hp=1, hp_freq=80))
                  + route(105, "Room OK", 6, "AudioTrack", procs=self._ace_reverb(206, hp=1, hp_freq=250))
                  + route(106, "Bass", 7, "AudioTrack", procs=self._ace_reverb(207, hp=1, hp_freq=250) + ardour_eq(208, hp=1))
                  + route(107, "Delay Slap", 8, "AudioTrack", procs=self._ace_delay(209, 0, 8)))    # 8 ms, not 8 s
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "Demo.ardour"
            sp.write_text(self._session(routes), encoding="utf-8")
            p = PJ.load(sp)
            items, notes = DP.review(p, SimpleNamespace(files={}), {"Bass": "bass"})
            fs = DP.findings(p, items)
            by_track = {(x["track"], x["kind"]): x for x in fs}
            self.assertIn(("Delay Off", "delay-time"), by_track)
            self.assertNotIn(("Delay Sync", "delay-time"), by_track)
            self.assertNotIn(("Delay Close", "delay-time"), by_track)
            self.assertNotIn(("Delay Slap", "delay-time"), by_track)
            self.assertIn(("Reverb Bus", "reverb-lowcut"), by_track)
            self.assertIn(("Hall Return", "reverb-lowcut"), by_track)
            self.assertNotIn(("Room OK", "reverb-lowcut"), by_track)
            self.assertTrue(any("Bass" in n and "bass or kick" in n.lower() for n in notes), notes)


class LuaDspSampleRate(unittest.TestCase):
    """The Dubstep throw delay keeps its tempo time at 88.2/96 kHz: its ring was a fixed 48000 samples, so at 96 kHz a
    1-beat delay at 70 BPM (0.857 s) was cut to 0.5 s."""

    def _echo_onset(self, sr):
        import numpy as np
        from tests.test_swarm133_lua_dsp import DUBSTEP_LUA, LUA5, LUAJIT, _run_plugin
        if not (LUAJIT or LUA5):
            self.skipTest("lua is required")
        t = np.arange(int(sr * 1.4)) / sr
        x = np.zeros((len(t), 2))
        burst = t < 0.15
        x[burst, 0] = x[burst, 1] = 0.5 * np.sin(2 * np.pi * 55 * t[burst]) * np.hanning(burst.sum())
        # 0-based ports: 11 Dub Throw Delay, 23 Delay Division (2 = 1 beat), 24 Feedback, 25 Host BPM
        y, _ = _run_plugin(DUBSTEP_LUA, x, sr=sr, bpm=70.0, params="11=1 23=2 24=0 25=70")
        env = np.abs(y).max(axis=1)
        self.assertTrue(np.isfinite(env).all())
        quiet = int(sr * 0.4)              # the dry burst and its tail are gone by 0.4 s
        hits = np.nonzero(env[quiet:] > 10 ** (-60 / 20))[0]
        self.assertTrue(len(hits), f"no echo at {sr} Hz")
        return (quiet + hits[0]) / sr

    def test_dubstep_throw_delay_time_is_the_same_at_48_and_96_khz(self):
        beat = 60.0 / 70.0
        at48 = self._echo_onset(48000)
        at96 = self._echo_onset(96000)
        self.assertAlmostEqual(at48, beat, delta=0.05)
        self.assertAlmostEqual(at96, beat, delta=0.05)

    def test_reaper_entrancer_comb_buffers_grow_with_the_rate(self):
        src = (Path(__file__).resolve().parent.parent / "hypnomix" / "reaper" / "jsfx" / "hypnomix_entrancer.jsfx").read_text(encoding="utf-8")
        self.assertIn("COMB_MAX = max(16384, ceil(srate * 0.08));", src)
        self.assertNotRegex(src, r"(?m)^COMB_MAX = 16384;")


MODULAR_AUDIO_JS = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js" / "modular_audio.js"

# The Modular Rack engine against a stand-in sound card: every node records what it is connected to, and the reverb's
# impulse is real numbers that can be measured. Prints one line of JSON.
MODULAR_SPACE_JS = r"""global.window = global; global.HX = { on() {}, off() {}, emit() {} };
/* a sound card stand-in: every node records what it is connected to, every parameter remembers its last value */
const param = () => ({ value: 0, setValueAtTime(v) { this.value = v; }, setTargetAtTime(v) { this.value = v; }, linearRampToValueAtTime(v) { this.value = v; },
  exponentialRampToValueAtTime(v) { this.value = v; }, cancelScheduledValues() {}, cancelAndHoldAtTime() {} });
let seq = 0;
const node = (kind, args) => new Proxy({ kind, args, id: seq++, outs: [], fftSize: 2048, frequencyBinCount: 1024,
  connect(d) { this.outs.push(d); return d; }, disconnect(d) { this.outs = d ? this.outs.filter((x) => x !== d) : []; },
  start() {}, stop() {}, getByteFrequencyData() {}, getByteTimeDomainData() {}, getFloatTimeDomainData() {}, getFloatFrequencyData() {} },
  { get(t, k) { if (k in t || typeof k !== 'string' || k === 'then') return t[k]; t[k] = param(); return t[k]; } });
const made = [];
const buffer = (ch, len, sr) => { const d = []; for (let i = 0; i < ch; i++) d.push(new Float32Array(len)); return { length: len, sampleRate: sr, numberOfChannels: ch, getChannelData: (c) => d[c] }; };
global.AudioContext = function () {
  const base = { sampleRate: 48000, currentTime: 0, state: 'running', destination: node('Destination'), resume: () => Promise.resolve(), suspend: () => Promise.resolve(),
    close: () => Promise.resolve(), createBuffer: buffer, createPeriodicWave: () => ({}), addEventListener() {} };
  return new Proxy(base, { get(t, k) { if (k in t) return t[k]; if (typeof k === 'string' && k.indexOf('create') === 0) return (...a) => { const n = node(k.slice(6), a); made.push(n); return n; }; return undefined; } });
};
require(process.argv[1]);
const a = HX.modularAudio;
a.init(); a.startAudio();
const lines = made.filter((n) => n.kind === 'Delay' && n.args[0] === 2);
const [dl, dr] = lines;
/* the feedback gain of a side: fed by that side's damping filter, and its only output is a delay line */
const fbOf = (line) => line.outs[0].outs.find((n) => n.kind === 'Gain' && n.outs.length === 1 && lines.indexOf(n.outs[0]) >= 0);
const fbL = fbOf(dl), fbR = fbOf(dr);
const where = () => [fbL.outs.map((n) => (n === dl ? 'L' : n === dr ? 'R' : '?')).join(''), fbR.outs.map((n) => (n === dl ? 'L' : n === dr ? 'R' : '?')).join('')];
const out = { nodes: made.length, lines: lines.length, on: where() };
a.setParam('delay', 'pingPong', false); out.off = where();
a.setParam('delay', 'feedback', 0.5); out.offAfterOtherEdit = where();
a.setParam('delay', 'pingPong', true); out.onAgain = where();
const conv = made.find((n) => n.kind === 'Convolver');
a.setParam('reverb', 'decay', 3); out.irLen3 = conv.buffer.length;
a.setParam('reverb', 'decay', 0.84); out.irLen084 = conv.buffer.length;
const fake = { sampleRate: 48000, createBuffer: buffer };
const rms = (d, from, n) => { let s = 0; for (let i = from; i < from + n; i++) s += d[i] * d[i]; return Math.sqrt(s / n); };
const db = (x) => 20 * Math.log10(Math.max(x, 1e-12));
const fall = (decay) => { const d = a.makeReverbIR(fake, 1.8, 6400, 0, decay).getChannelData(0); const w = 2400; return db(rms(d, Math.round(decay * 48000) - w / 2, w)) - db(rms(d, 0, w)); };
out.fallAtDecay = [1, 2, 4].map((x) => Math.round(fall(x) * 10) / 10);
const long = a.makeReverbIR(fake, 1.8, 6400, 0, 12); out.longLen = long.length / 48000; out.longEnd = Math.abs(long.getChannelData(0)[long.length - 1]);
out.longBeforeFade = db(rms(long.getChannelData(0), 48000 * 5, 2400)) - db(rms(long.getChannelData(0), 0, 2400));
const small = a.makeReverbIR(fake, 0.9, 6400, 0, 2), big = a.makeReverbIR(fake, 3.6, 6400, 0, 2);
out.sizeKeepsLength = small.length === big.length;
const old = a.makeReverbIR(fake, 2.0, 6400, 0.2); out.oldLen = old.length / 48000;
out.derive = [a.reverbDecayForSize(2), a.reverbDecayForSize(4.5)];
a.loadState({ modules: { reverb: { size: 2, mix: 0.3 } } }); out.oldPatchDecay = a.getParam('reverb', 'decay');
a.loadState({ modules: { reverb: { size: 2, decay: 5 } } }); out.newPatchDecay = a.getParam('reverb', 'decay');
console.log(JSON.stringify(out));
process.exit(0);
"""


class ModularRackSpace(unittest.TestCase):
    """Decay and Ping-Pong held a value on the panel and changed nothing: the tail's length came from Size alone, and
    the repeats always bounced."""

    @classmethod
    def setUpClass(cls):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node is required")
        r = subprocess.run([node, "-e", MODULAR_SPACE_JS, str(MODULAR_AUDIO_JS)],
                           capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        if r.returncode != 0:
            raise AssertionError(r.stdout + r.stderr)
        cls.out = json.loads(r.stdout.strip().splitlines()[-1])

    def test_ping_pong_switches_where_each_side_sends_its_repeats(self):
        o = self.out
        self.assertEqual(o["lines"], 2)
        self.assertEqual(o["on"], ["R", "L"])                    # on (as before): left's repeats go right, right's go left
        self.assertEqual(o["off"], ["L", "R"])                   # off: each side feeds itself, one connection each
        self.assertEqual(o["offAfterOtherEdit"], ["L", "R"])     # another delay knob does not flip it back
        self.assertEqual(o["onAgain"], ["R", "L"])

    def test_reverb_decay_is_the_time_the_tail_takes_to_fall_60_db(self):
        o = self.out
        for fall in o["fallAtDecay"]:                            # Decay 1 s, 2 s and 4 s: measured at exactly that time
            self.assertTrue(-64 <= fall <= -56, o["fallAtDecay"])
        # the knob reaches the running reverb: a new impulse, as long as the tail needs (Decay / 0.84)
        self.assertEqual(o["irLen3"], round(48000 * 3 / 0.84))
        self.assertEqual(o["irLen084"], 48000)
        # Size is the room (how far apart the first echoes are), no longer the tail's length
        self.assertTrue(o["sizeKeepsLength"])

    def test_a_very_long_decay_is_capped_and_faded_not_cut(self):
        o = self.out
        self.assertEqual(o["longLen"], 6)                        # never more than 6 s of impulse to run
        self.assertLess(o["longEnd"], 1e-6)                      # and it ends in silence, not in a click
        self.assertGreater(o["longBeforeFade"], -30)             # while still clearly sounding 5 s in

    def test_patches_saved_before_decay_existed_keep_their_tail(self):
        o = self.out
        self.assertEqual(o["oldLen"], 2)                         # no Decay given: the impulse is Size long, as it was
        self.assertEqual(o["derive"], [1.68, 3.78])
        self.assertEqual(o["oldPatchDecay"], 1.68)               # an old patch with Size 2 s loads with that same tail
        self.assertEqual(o["newPatchDecay"], 5)                  # a patch that has a Decay keeps it


if __name__ == "__main__":
    unittest.main()
