"""`hypnomix ab` previews for timing nudges, device changes and masking cuts, and the device models behind them.

Everything is synthetic: audio and sets are built in a temp folder. The fixes themselves are not recomputed here
(`timing`, `devices` and the others are tested elsewhere): a stand-in for the command that would write the fixed
set copies a prepared "after" set into place, so what is tested is the preview: what is rendered, what is
refused and why, how the pair is labelled."""
import gzip, json, shutil, sys, tempfile, unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.session import devmodel, plugrender as PR, render as R
from hypnomix.workflow import ab
from tests import _isolate

SR = 44100
HAVE_RB = bool(shutil.which("rubberband"))


def tone(freq, seconds, amp=0.5):
    t = np.arange(int(SR * seconds)) / SR
    return amp * np.sin(2 * np.pi * freq * t)


def rms_db(x):
    return 10 * np.log10(float(np.mean(np.square(x))) + 1e-20)


def peak_db_at(x, sr, f):
    """Level (dB) of the component at f Hz of a windowed block."""
    w = np.hanning(len(x))
    X = np.abs(np.fft.rfft(x * w)) / (w.sum() / 2)
    return 20 * np.log10(X[int(round(f * len(x) / sr))] + 1e-12)


def clip_xml(wav, markers, end=16.0, rel="x.wav"):    # end in beats: 16 beats = 8 s at 120 BPM
    wm = "".join(f'<WarpMarker Id="{i}" SecTime="{s}" BeatTime="{b}"/>' for i, (s, b) in enumerate(markers))
    return (f'<AudioClip Id="0" Time="0"><Name Value="take"/><CurrentStart Value="0"/><CurrentEnd Value="{end}"/>'
            '<Loop><LoopStart Value="0"/><LoopEnd Value="' + str(end) + '"/><LoopOn Value="false"/><StartRelative Value="0"/></Loop>'
            f'<IsWarped Value="true"/><WarpMarkers>{wm}</WarpMarkers><SampleVolume Value="1"/><Disabled Value="false"/>'
            '<Fades><FadeInLength Value="0"/><FadeOutLength Value="0"/></Fades>'
            f'<SampleRef><FileRef><Path Value="{wav}"/><RelativePath Value="{rel}"/></FileRef></SampleRef></AudioClip>')


def track_xml(tid, name, wav, markers, devices="", end=16.0, base=100, rel="x.wav"):
    mixer = (f'<Mixer><Volume><Manual Value="1"/><AutomationTarget Id="{base}"/></Volume>'
             f'<Pan><Manual Value="0"/><AutomationTarget Id="{base + 1}"/></Pan>'
             f'<Speaker><Manual Value="true"/><AutomationTarget Id="{base + 2}"/></Speaker><Sends/></Mixer>')
    return (f'<AudioTrack Id="{tid}"><Name><EffectiveName Value="{name}"/></Name>'
            '<AutomationEnvelopes><Envelopes/></AutomationEnvelopes>'
            f'<DeviceChain>{mixer}<MainSequencer><Sample><ArrangerAutomation><Events>{clip_xml(wav, markers, end, rel=rel)}</Events>'
            f'</ArrangerAutomation></Sample></MainSequencer><DeviceChain><Devices>{devices}</Devices></DeviceChain></DeviceChain></AudioTrack>')


def write_set(path, tracks):
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Ableton MajorVersion="5" MinorVersion="12.0_12049" Creator="Ableton Live 12.0">'
           f'<LiveSet><NextPointeeId Value="1000"/><Tracks>{"".join(tracks)}</Tracks>'
           '<MainTrack><Name><EffectiveName Value="Main"/></Name><AutomationEnvelopes><Envelopes/></AutomationEnvelopes>'
           '<DeviceChain><Mixer><Volume><Manual Value="1"/><AutomationTarget Id="30"/></Volume>'
           '<Pan><Manual Value="0"/><AutomationTarget Id="31"/></Pan><Speaker><Manual Value="true"/>'
           '<AutomationTarget Id="32"/></Speaker><Sends/></Mixer><Mixer2/><DeviceChain><Devices/></DeviceChain></DeviceChain>'
           '<Tempo><Manual Value="120"/></Tempo></MainTrack></LiveSet></Ableton>')
    with gzip.open(path, "wb") as f:
        f.write(xml.encode())
    return Path(path)


def fake_hx(after_set):
    """Stands in for the command that writes the fixed set: copies the prepared one to the --apply path."""
    def hx(*args, timeout=0):
        args = [str(a) for a in args]
        shutil.copyfile(after_set, args[args.index("--apply") + 1])
        return 0, ""
    return hx


# ---------------------------------------------------------------- the models
def eq8_el(bands, mode=0):
    def band(i, on, m, f, g, q=0.7071):
        p = lambda n, v: f'<{n}><Manual Value="{v}"/></{n}>'
        return f'<Bands.{i}><ParameterA>{p("IsOn", on)}{p("Mode", m)}{p("Freq", f)}{p("Gain", g)}{p("Q", q)}</ParameterA></Bands.{i}>'
    body = "".join(band(i, *b) for i, b in enumerate(bands))
    return ET.fromstring(f'<Eq8 Id="0"><On><Manual Value="true"/></On><Mode Value="{mode}"/>'
                         f'<GlobalGain><Manual Value="0"/></GlobalGain><Scale><Manual Value="1"/></Scale>{body}</Eq8>')


class Models(unittest.TestCase):
    def test_eq_eight_bell_lands_its_gain_at_the_centre_and_leaves_far_tones(self):
        d = eq8_el([("true", 3, 1000, -6.0, 1.4)])
        for f, want in ((1000, -6.0), (100, 0.0), (8000, 0.0)):
            x = tone(f, 1.0)
            y, note = devmodel.eq8(np.stack([x, x], 1), SR, d)
            self.assertIsNone(note)
            got = peak_db_at(y[SR // 4:SR // 4 + 8192, 0], SR, f) - peak_db_at(x[SR // 4:SR // 4 + 8192], SR, f)
            self.assertAlmostEqual(got, want, delta=0.4, msg=f"{f} Hz")

    def test_eq_eight_cuts_shelves_and_off_bands(self):
        x = tone(60, 1.0) + tone(5000, 1.0)
        st = np.stack([x, x], 1)
        y, _ = devmodel.eq8(st, SR, eq8_el([("true", 0, 200, 0.0)]))                   # low cut 48 dB/oct at 200 Hz
        self.assertLess(peak_db_at(y[SR // 4:SR // 4 + 8192, 0], SR, 60), peak_db_at(x[SR // 4:SR // 4 + 8192], SR, 60) - 30)
        y, _ = devmodel.eq8(st, SR, eq8_el([("false", 0, 200, 0.0)]))                  # switched off: nothing happens
        np.testing.assert_allclose(y, st)
        y, _ = devmodel.eq8(st, SR, eq8_el([("true", 5, 3000, -9.0)]))                 # high shelf down
        self.assertLess(peak_db_at(y[SR // 4:SR // 4 + 8192, 0], SR, 5000), peak_db_at(x[SR // 4:SR // 4 + 8192], SR, 5000) - 6)

    def test_eq_eight_in_ms_mode_is_not_modelled(self):
        st = np.ones((100, 2)) * 0.1
        y, note = devmodel.eq8(st, SR, eq8_el([("true", 3, 1000, -6.0)], mode=2))
        self.assertTrue(note.startswith("no model:"))
        np.testing.assert_allclose(y, st)

    def test_gate_closes_under_the_threshold_and_opens_over_it(self):
        loud, quiet = tone(220, 1.0, 0.5), tone(220, 1.0, 0.002)
        x = np.concatenate([loud, quiet, loud])
        d = ET.fromstring('<Gate Id="0"><On><Manual Value="true"/></On><Threshold><Manual Value="0.05"/></Threshold>'
                          '<Return><Manual Value="4"/></Return><Attack><Manual Value="1"/></Attack><Hold><Manual Value="50"/></Hold>'
                          '<Release><Manual Value="30"/></Release><Gain><Manual Value="-40"/></Gain><FlipMode><Manual Value="false"/></FlipMode></Gate>')
        y, _ = devmodel.gate(np.stack([x, x], 1), SR, d)
        self.assertGreater(rms_db(y[: SR // 2, 0]), rms_db(x[: SR // 2]) - 1)            # the loud part passes
        self.assertLess(rms_db(y[int(1.3 * SR): int(1.9 * SR), 0]), rms_db(x[int(1.3 * SR): int(1.9 * SR)]) - 25)   # the quiet one is shut
        self.assertGreater(rms_db(y[int(2.3 * SR): int(2.9 * SR), 0]), rms_db(x[int(2.3 * SR): int(2.9 * SR)]) - 1)

    def test_saturator_harmonics_grow_with_drive_and_curves_differ(self):
        x = tone(440, 1.0, 0.25)
        st = np.stack([x, x], 1)
        mk = lambda drv, typ=0, out=0.0, wet=1.0: ET.fromstring(
            f'<Saturator Id="0"><On><Manual Value="true"/></On><PreDrive><Manual Value="{drv}"/></PreDrive>'
            f'<Type><Manual Value="{typ}"/></Type><PostDrive><Manual Value="{out}"/></PostDrive>'
            f'<DryWet><Manual Value="{wet}"/></DryWet></Saturator>')
        y_lo, note = devmodel.saturator(st, SR, mk(0.0, 0))
        y_hi, _ = devmodel.saturator(st, SR, mk(18.0, 0))
        self.assertIn("approximate", note)
        h3 = lambda z: peak_db_at(z[SR // 4:SR // 4 + 8192, 0], SR, 1320)
        self.assertGreater(h3(y_hi), h3(y_lo) + 20.0)                                   # 3rd harmonic rises with drive
        y_sin, _ = devmodel.saturator(st, SR, mk(12.0, 1))
        y_dig, note = devmodel.saturator(st, SR, mk(12.0, 6), live_major=12)
        self.assertNotIn("no model", note)
        self.assertGreater(float(np.max(np.abs(y_sin - y_dig))), 0.05)                  # Soft Sine vs Digital Clip differ
        for typ, major in ((5, 12), (2, 12), (6, None)):                               # Sinoid Fold, Bass Shaper, old set
            _, note = devmodel.saturator(st, SR, mk(12.0, typ), live_major=major)
            self.assertTrue(note.startswith("no model"), (typ, major, note))
        y_dry, _ = devmodel.saturator(st, SR, mk(18.0, 0, wet=0.0))
        np.testing.assert_allclose(y_dry, st)
        y_out, _ = devmodel.saturator(st, SR, mk(0.0, 0, out=-6.0))
        self.assertAlmostEqual(rms_db(y_out[:, 0]) - rms_db(y_lo[:, 0]), -6.0, delta=0.2)

    def test_delay_echo_times_feedback_and_filter(self):
        n = int(SR * 2.5)
        st = np.zeros((n, 2), dtype=float)
        st[100, :] = 1.0                                                                # impulse at sample 100
        # synced to 120 BPM (spb=0.5): index 3 = 4 sixteenths = 1/4 note = 0.5 s = 22050 samples
        d_sync = ET.fromstring(
            '<Delay Id="0"><On><Manual Value="true"/></On><DelayLine_Link><Manual Value="true"/></DelayLine_Link>'
            '<DelayLine_SyncL><Manual Value="true"/></DelayLine_SyncL>'
            '<DelayLine_SyncedSixteenthL><Manual Value="3"/></DelayLine_SyncedSixteenthL>'
            '<Feedback><Manual Value="0.5"/></Feedback><DryWet><Manual Value="0.5"/></DryWet>'
            '<Filter_On><Manual Value="false"/></Filter_On></Delay>')
        y, note = devmodel.delay(st, SR, d_sync, spb=0.5)
        self.assertIn("approximate", note)
        ds = int(round(0.5 * SR))
        self.assertAlmostEqual(y[100, 0], 0.5, delta=1e-4)                              # dry impulse
        self.assertAlmostEqual(y[100 + ds, 0], 0.5, delta=1e-4)                         # 1st echo at 0.5 s
        self.assertAlmostEqual(y[100 + 2 * ds, 0], 0.25, delta=1e-4)                    # 2nd echo attenuated by feedback 0.5
        self.assertAlmostEqual(y[100 + 3 * ds, 0], 0.125, delta=1e-4)                   # 3rd echo
        # free ms mode + bandpass filter attenuates out-of-band energy
        d_free = ET.fromstring(
            '<Delay Id="0"><On><Manual Value="true"/></On><DelayLine_Link><Manual Value="true"/></DelayLine_Link>'
            '<DelayLine_SyncL><Manual Value="false"/></DelayLine_SyncL>'
            '<DelayLine_TimeL><Manual Value="0.2"/></DelayLine_TimeL>'
            '<Feedback><Manual Value="0.0"/></Feedback><DryWet><Manual Value="1.0"/></DryWet>'
            '<Filter_On><Manual Value="true"/></Filter_On><Filter_Frequency><Manual Value="1000"/></Filter_Frequency>'
            '<Filter_Bandwidth><Manual Value="1.0"/></Filter_Bandwidth></Delay>')
        lo = tone(100, 1.0, 0.5)
        y_lo, _ = devmodel.delay(np.stack([lo, lo], 1), SR, d_free, spb=0.5)
        self.assertLess(rms_db(y_lo[int(0.3 * SR):, 0]), rms_db(lo[int(0.3 * SR):]) - 15.0)

    def test_reverb_decay_time_predelay_and_cuts(self):
        n = int(SR * 3.0)
        st = np.zeros((n, 2), dtype=float)
        st[0, :] = 1.0                                                                  # unit impulse
        decay_ms = 1000.0
        d = ET.fromstring(
            f'<Reverb Id="0"><On><Manual Value="true"/></On><DecayTime><Manual Value="{decay_ms}"/></DecayTime>'
            '<PreDelay><Manual Value="40"/></PreDelay><MixDirect><Manual Value="1.0"/></MixDirect>'
            '<BandLowOn><Manual Value="false"/></BandLowOn><BandHighOn><Manual Value="false"/></BandHighOn></Reverb>')
        y, note = devmodel.reverb(st, SR, d)
        self.assertIn("approximate", note)
        pre_n = int(round(0.040 * SR))
        self.assertLess(float(np.max(np.abs(y[:pre_n - 2]))), 1e-9)                     # pre-delay is silent
        # measure RT60 from the decay slope of the tail (energy in 50 ms blocks)
        tail = y[pre_n:, 0]
        blk = int(0.05 * SR)
        m = len(tail) // blk
        e_db = 10 * np.log10((tail[:m * blk] ** 2).reshape(m, blk).mean(1) + 1e-20)
        # compare energy near t=0.05s and t=0.55s (0.5 s apart -> should drop ~30 dB for 1.0 s RT60)
        slope_db_per_s = (e_db[11] - e_db[1]) / 0.5
        rt60_s = -60.0 / slope_db_per_s
        self.assertAlmostEqual(rt60_s, decay_ms / 1000.0, delta=0.20 * (decay_ms / 1000.0))
        cut = ET.fromstring(ET.tostring(d, encoding="unicode").replace("</Reverb>",
                            '<BandHighOn><Manual Value="true"/></BandHighOn><BandFreq><Manual Value="500"/></BandFreq>'
                            '<BandWidth><Manual Value="2"/></BandWidth></Reverb>'))
        cut.remove(cut.find("BandHighOn"))                                              # drop the "false" one
        y_cut, _ = devmodel.reverb(st, SR, cut)                                         # high cut at 1 kHz
        def hi(z):                                                                      # share of energy above 4 kHz, dB
            X = np.abs(np.fft.rfft(z[pre_n:pre_n + SR // 2, 0])) ** 2
            return 10 * np.log10(X[int(4000 * (SR // 2) / SR):].sum() / X.sum())
        self.assertLess(hi(y_cut), hi(y) - 12.0)


# ---------------------------------------------------------------- previews of device changes
LIMITER = lambda gain: (f'<Limiter Id="0"><On><Manual Value="true"/></On><Gain><Manual Value="{gain}"/></Gain>'
                        '<Ceiling><Manual Value="-0.3"/></Ceiling></Limiter>')


class DevicePairs(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp())
        self.wav = self.td / "keys.wav"
        sf.write(self.wav, tone(220, 8.0, 0.3), SR, subtype="PCM_24")
        self.mk = lambda name, dev: write_set(self.td / f"{name}.als", [track_xml(1, "Keys", self.wav, [(0.0, 0.0), (1.0, 2.0)], dev)])
        self.f = dict(id="devices-1", tool="devices", track="Keys", kind="limiter", applies="set")

    def preview(self, before_dev, after_dev, f=None):
        orig, after = self.mk("before", before_dev), self.mk("after", after_dev)
        return PR.device_preview(f or self.f, orig, {}, self.td, SR, fake_hx(after), {}, plugins=False)

    def test_a_modelled_device_gets_a_pair_labelled_as_a_model(self):
        r = self.preview(LIMITER(6.0), LIMITER(0.0))
        self.assertIsNotNone(r.get("before"), r)
        self.assertTrue(r["model"])
        self.assertIn("MODEL", r["note"])
        self.assertIn("not Live itself", r["note"])
        self.assertIn("Limiter", r["note"])
        self.assertGreater(rms_db(r["before"]), rms_db(r["after"]) + 3)         # 6 dB of gain, less the limiter's catch

    def test_an_unmodelled_device_is_refused_with_its_name(self):
        od = lambda d: f'<Overdrive Id="0"><On><Manual Value="true"/></On><Drive><Manual Value="{d}"/></Drive></Overdrive>'
        r = self.preview(od(0.8), od(0.3))
        self.assertNotIn("before", r)
        self.assertIn("Overdrive", r["note"])
        self.assertIn("no model", r["note"])

    def test_a_saturator_curve_with_no_model_is_refused_before_or_after(self):
        sat = lambda typ, drv: (f'<Saturator Id="0"><On><Manual Value="true"/></On><PreDrive><Manual Value="{drv}"/>'
                                f'</PreDrive><Type><Manual Value="{typ}"/></Type></Saturator>')
        for before, after in ((sat(3, 12), sat(3, 6)), (sat(3, 12), sat(0, 12)), (sat(0, 12), sat(3, 12))):
            with self.subTest(before=before, after=after):
                r = self.preview(before, after)
                self.assertNotIn("before", r)
                self.assertIn("Saturator", r["note"])
                self.assertIn("no offline preview", r["note"])

    def test_ab_previews_saturator_delay_and_reverb_as_approximate_models(self):
        cases = [
            ("Saturator",
             '<Saturator Id="0"><On><Manual Value="true"/></On><PreDrive><Manual Value="18"/></PreDrive><Type><Manual Value="0"/></Type><PostDrive><Manual Value="0"/></PostDrive><DryWet><Manual Value="1"/></DryWet></Saturator>',
             '<Saturator Id="0"><On><Manual Value="true"/></On><PreDrive><Manual Value="2"/></PreDrive><Type><Manual Value="0"/></Type><PostDrive><Manual Value="0"/></PostDrive><DryWet><Manual Value="1"/></DryWet></Saturator>'),
            ("Delay",
             '<Delay Id="0"><On><Manual Value="true"/></On><DelayLine_SyncL><Manual Value="true"/></DelayLine_SyncL><DelayLine_SyncedSixteenthL><Manual Value="3"/></DelayLine_SyncedSixteenthL><Feedback><Manual Value="0.6"/></Feedback><DryWet><Manual Value="0.5"/></DryWet></Delay>',
             '<Delay Id="0"><On><Manual Value="true"/></On><DelayLine_SyncL><Manual Value="true"/></DelayLine_SyncL><DelayLine_SyncedSixteenthL><Manual Value="1"/></DelayLine_SyncedSixteenthL><Feedback><Manual Value="0.2"/></Feedback><DryWet><Manual Value="0.2"/></DryWet></Delay>'),
            ("Reverb",
             '<Reverb Id="0"><On><Manual Value="true"/></On><DecayTime><Manual Value="2400"/></DecayTime><PreDelay><Manual Value="10"/></PreDelay><MixDirect><Manual Value="0.6"/></MixDirect></Reverb>',
             '<Reverb Id="0"><On><Manual Value="true"/></On><DecayTime><Manual Value="800"/></DecayTime><PreDelay><Manual Value="30"/></PreDelay><MixDirect><Manual Value="0.25"/></MixDirect></Reverb>'),
        ]
        for label, before_dev, after_dev in cases:
            with self.subTest(device=label):
                orig = self.mk(f"before_{label}", before_dev)
                after = self.mk(f"after_{label}", after_dev)
                sd = self.td / f"scan_{label}"
                sd.mkdir()
                fid = f"devices-{label.lower()}"
                f = dict(id=fid, tool="devices", track="Keys", kind=label.lower(), applies="set")
                (sd / "findings.json").write_text(json.dumps(dict(set=str(orig), findings=[f])), encoding="utf-8")
                (sd / "scan.json").write_text(json.dumps(dict(mode="set", set_mtime=orig.stat().st_mtime)), encoding="utf-8")
                with mock.patch.object(ab, "hx", fake_hx(after)), mock.patch.object(sys, "argv", ["ab", str(sd)]):
                    ab.main()
                m = json.loads((sd / "ab" / "ab.json").read_text(encoding="utf-8"))
                row = m[fid]
                self.assertIn("a", row, row)
                self.assertTrue(row["model"])
                self.assertIn("approximate", row["note"])
                self.assertIn("not Live itself", row["note"])
                self.assertIn(label, row["note"])
                self.assertTrue((sd / "ab" / row["a"]).exists() and (sd / "ab" / row["b"]).exists())

    def test_eq_eight_in_ms_mode_is_refused(self):
        eq = lambda g: ET.tostring(eq8_el([("true", 3, 1000, g)], mode=2), encoding="unicode")
        r = self.preview(eq(-3.0), eq(-6.0))
        self.assertNotIn("before", r)
        self.assertIn("EQ Eight", r["note"])

    def test_a_fix_outside_the_tracks_own_chain_is_refused(self):
        r = self.preview(LIMITER(6.0), LIMITER(6.0))
        self.assertNotIn("before", r)
        self.assertIn("outside the track's own device chain", r["note"])

    def test_ab_writes_the_pair_and_marks_it_as_a_model_in_ab_json(self):
        orig, after = self.mk("before", LIMITER(6.0)), self.mk("after", LIMITER(0.0))
        sd = self.td / "scan"
        sd.mkdir()
        fs = [self.f, dict(id="devices-2", tool="devices", track="Return A", kind="gate", applies="set")]
        (sd / "findings.json").write_text(json.dumps(dict(set=str(orig), findings=fs)), encoding="utf-8")
        (sd / "scan.json").write_text(json.dumps(dict(mode="set", set_mtime=orig.stat().st_mtime)), encoding="utf-8")
        with mock.patch.object(ab, "hx", fake_hx(after)), mock.patch.object(sys, "argv", ["ab", str(sd)]):
            ab.main()
        m = json.loads((sd / "ab" / "ab.json").read_text(encoding="utf-8"))
        row = m["devices-1"]
        self.assertTrue(row["model"])
        self.assertIn("not Live itself", row["note"])
        self.assertTrue((sd / "ab" / row["a"]).exists() and (sd / "ab" / row["b"]).exists())
        self.assertNotIn("a", m["devices-2"])                                          # a track that is not an audio track: refused
        self.assertIn("Return A", m["devices-2"]["note"])


# ---------------------------------------------------------------- previews of timing nudges
def hits_wav(path, times, freq=440.0, length=0.25, seconds=8.0):
    y = np.zeros(int(SR * seconds))
    for t in times:
        n = int(SR * length)
        y[int(t * SR):int(t * SR) + n] += tone(freq, length, 0.5) * np.hanning(n) ** 0.25
    sf.write(path, y, SR, subtype="PCM_24")


def onset(y, after, thr=0.05):
    i = int(after * SR)
    return (i + int(np.argmax(np.abs(y[i:]) > thr))) / SR


class TimingBase(unittest.TestCase):
    # the hit at source 4.0 s (beat 8 at 120 BPM) plays 40 ms late in the "after" set; the onsets next to it hold
    BEFORE = [(0.0, 0.0), (1.0, 2.0)]
    AFTER = [(0.0, 0.0), (3.9, 7.8), (4.0, 8.08), (4.1, 8.2), (8.0, 16.0)]

    def setUp(self):
        self.td = Path(tempfile.mkdtemp())
        self.wav = self.td / "drums.wav"
        hits_wav(self.wav, [2.0, 4.0, 6.0])
        self.orig = write_set(self.td / "before.als", [track_xml(1, "Keys", self.wav, self.BEFORE)])
        self.after = write_set(self.td / "after.als", [track_xml(1, "Keys", self.wav, self.AFTER)])
        self.f = dict(id="timing-1", tool="timing", track="Keys", kind="beat", where="3.1.00", applies="set",
                      problem="beat hit 40 ms early against the band")

    def run_preview(self, findings=None, hx=None):
        sd = self.td / "scan"
        sd.mkdir(exist_ok=True)
        (sd / "ab").mkdir(exist_ok=True)
        manifest = {}
        with mock.patch.object(ab, "hx", hx or fake_hx(self.after)):
            ab.preview_timing(findings or [self.f], self.orig, {}, sd, 2.0, 3.0, manifest, SR)
        return manifest, sd


class TimingWithoutRubberBand(TimingBase):
    # needs no Rubber Band (the lookup is mocked to find none), so it runs on every system, Windows runners included
    def test_without_rubber_band_the_case_is_refused_and_says_why(self):
        with mock.patch.object(ab.shutil, "which", return_value=None):
            m, _ = self.run_preview()
        self.assertNotIn("a", m["timing-1"])
        self.assertIn("Rubber Band", m["timing-1"]["note"])


class VocoderFallbackTradeOff(unittest.TestCase):
    # Pins the cost of the no-Rubber-Band fallback: pitch is kept, hits move by about 12 ms (bound: 25 ms)
    def test_pitch_kept_and_hits_move_less_than_25_ms(self):
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, True)
        wav = td / "d.wav"
        hits_wav(wav, [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0], length=0.15, seconds=8.0)
        mk = [(0.0, 0.0), (1.0, 2.0), (2.0, 3.2), (3.0, 5.8), (4.0, 7.0), (5.0, 9.8), (6.0, 12.0), (7.0, 14.0), (8.0, 16.0)]
        als = write_set(td / "m.als", [track_xml(1, "Keys", wav, mk)])
        with mock.patch.object(R, "_HAVE_RB", [False]):
            y, _, _ = ab.render_tracks(als, ["Keys"], SR)
        for exp in (1.0, 1.6, 2.9, 3.5, 4.9, 6.0, 7.0):
            self.assertAlmostEqual(onset(y["Keys"], exp - 0.15), exp, delta=0.025)
        seg = y["Keys"][int(1.62 * SR):int(1.62 * SR) + 2048]
        f = np.fft.rfftfreq(len(seg), 1 / SR)
        peak = f[int(np.argmax(np.abs(np.fft.rfft(seg * np.hanning(len(seg))))))]
        self.assertAlmostEqual(peak, 440.0, delta=440 * 0.04)


@unittest.skipUnless(HAVE_RB, _isolate.NO_RUBBERBAND)
class TimingPairs(TimingBase):
    def test_the_pair_plays_the_nudged_hit_late_and_everything_else_where_it_was(self):
        m, sd = self.run_preview()
        row = m["timing-1"]
        self.assertIn("a", row, row)
        a, _ = sf.read(sd / "ab" / row["a"])
        b, _ = sf.read(sd / "ab" / row["b"])
        # the window starts at 4.0 - 2.0 s: the hit sits 2.0 s into both files
        self.assertAlmostEqual(onset(b, 1.8) - onset(a, 1.8), 0.040, delta=0.010)
        self.assertEqual(row["matched_db"], row["matched_db"])
        self.assertIn("Rubber Band", row["note"])
        self.assertNotIn("model", row)

    def test_the_stretched_stretch_keeps_its_pitch(self):
        R.WARP_TIMEMAP[0] = True
        try:
            y, spb, _ = ab.render_tracks(self.after, ["Keys"], SR)
        finally:
            R.WARP_TIMEMAP[0] = False
        seg = y["Keys"][int(4.045 * SR):int(4.045 * SR) + 2048]                      # inside the squeezed stretch (4.04 - 4.10 s)
        f = np.fft.rfftfreq(len(seg), 1 / SR)
        peak = f[int(np.argmax(np.abs(np.fft.rfft(seg * np.hanning(len(seg))))))]
        self.assertAlmostEqual(peak, 440.0, delta=440 * 0.04)                        # read at varying speed this would sit near 730 Hz

    def test_a_plain_render_keeps_the_pitch_of_a_clip_with_many_markers(self):
        # no preview switch: scan, tune and every other tool that listens to a render hear what Live plays
        self.assertFalse(R.WARP_TIMEMAP[0])
        y, spb, _ = ab.render_tracks(self.after, ["Keys"], SR)
        seg = y["Keys"][int(4.045 * SR):int(4.045 * SR) + 2048]
        f = np.fft.rfftfreq(len(seg), 1 / SR)
        peak = f[int(np.argmax(np.abs(np.fft.rfft(seg * np.hanning(len(seg))))))]
        self.assertAlmostEqual(peak, 440.0, delta=440 * 0.04)

    def test_many_marker_render_lands_hits_on_their_markers(self):
        # default path (no WARP_TIMEMAP): every hit lands within 3 ms of its marker and of the varying-speed read
        self.assertFalse(R.WARP_TIMEMAP[0])
        y_tm, _, _ = ab.render_tracks(self.after, ["Keys"], SR)
        with mock.patch.object(R, "_HAVE_RB", [False]), \
                mock.patch.object(R, "_ALLOW_VOCODER", [False]):  # true varying-speed reference, not the phase vocoder
            y_vs, _, _ = ab.render_tracks(self.after, ["Keys"], SR)
        for exp in (2.0, 4.04, 6.0):
            o_tm = onset(y_tm["Keys"], exp - 0.15)
            o_vs = onset(y_vs["Keys"], exp - 0.15)
            self.assertAlmostEqual(o_tm, exp, delta=0.003)
            self.assertAlmostEqual(o_tm, o_vs, delta=0.003)

        # second map: more markers with 40% squeezes and stretches
        wav2 = self.td / "drums2.wav"
        hits_wav(wav2, [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0], length=0.15, seconds=8.0)
        map2 = [(0.0, 0.0), (1.0, 2.0), (2.0, 3.2), (3.0, 5.8), (4.0, 7.0),
                (5.0, 9.8), (6.0, 12.0), (7.0, 14.0), (8.0, 16.0)]
        als2 = write_set(self.td / "map2.als", [track_xml(1, "Keys", wav2, map2)])
        y2_tm, _, _ = ab.render_tracks(als2, ["Keys"], SR)
        with mock.patch.object(R, "_HAVE_RB", [False]), \
                mock.patch.object(R, "_ALLOW_VOCODER", [False]):  # true varying-speed reference, not the phase vocoder
            y2_vs, _, _ = ab.render_tracks(als2, ["Keys"], SR)
        for exp in (1.0, 1.6, 2.9, 3.5, 4.9, 6.0, 7.0):
            o_tm = onset(y2_tm["Keys"], exp - 0.15)
            o_vs = onset(y2_vs["Keys"], exp - 0.15)
            self.assertAlmostEqual(o_tm, exp, delta=0.003)
            self.assertAlmostEqual(o_tm, o_vs, delta=0.003)

    def test_markers_on_hits_land_within_3_ms(self):
        # 180 Hz decaying hit every 0.5 s, a marker on every hit, alternating +-20% stretches:
        # every hit lands within 3 ms of its marker and of the varying-speed read (onset threshold 0.05)
        self.assertFalse(R.WARP_TIMEMAP[0])
        hit_times = [0.5 * i for i in range(1, 16)]
        sig = np.zeros(int(8.5 * SR), dtype=np.float32)
        ht = np.arange(int(0.15 * SR)) / SR
        hit = (0.8 * np.exp(-ht / 0.035) * np.sin(2 * np.pi * 180.0 * ht)).astype(np.float32)
        for s_t in hit_times:
            i0 = int(round(s_t * SR))
            sig[i0:i0 + len(hit)] += hit
        wav = self.td / "drums_on_markers.wav"
        sf.write(wav, sig, SR, subtype="PCM_24")
        ratios = [1.2 if i % 2 == 0 else 0.8 for i in range(16)]
        mk, cur_b = [(0.0, 0.0)], 0.0
        for i, r in enumerate(ratios):
            cur_b += (0.5 * r) * 2.0
            mk.append((0.5 * (i + 1), cur_b))
        als = write_set(self.td / "drums_on_markers.als", [track_xml(1, "Keys", wav, mk, end=cur_b)])
        y_tm, _, _ = ab.render_tracks(als, ["Keys"], SR)
        with mock.patch.object(R, "_HAVE_RB", [False]), \
                mock.patch.object(R, "_ALLOW_VOCODER", [False]):  # true varying-speed reference, not the phase vocoder
            y_vs, _, _ = ab.render_tracks(als, ["Keys"], SR)
        for exp in (b / 2.0 for _, b in mk[1:-1]):
            o_tm = onset(y_tm["Keys"], exp - 0.15)
            o_vs = onset(y_vs["Keys"], exp - 0.15)
            self.assertAlmostEqual(o_tm, exp, delta=0.003)
            self.assertAlmostEqual(o_tm, o_vs, delta=0.003)

    def test_a_one_core_computer_renders_every_stretch(self):
        # the stretches run in parallel; with one core they run one after another, and none is left silent
        with mock.patch.dict("os.environ", {"HYPNOMIX_NO_CACHE": "1"}):
            y_many, _, _ = ab.render_tracks(self.after, ["Keys"], SR)
            with mock.patch.object(R.os, "cpu_count", return_value=1):
                y_one, _, _ = ab.render_tracks(self.after, ["Keys"], SR)
        self.assertGreater(np.max(np.abs(y_one["Keys"][int(5.9 * SR):int(6.2 * SR)])), 0.1)   # the last hit
        np.testing.assert_allclose(y_one["Keys"], y_many["Keys"], atol=1e-4)

    def test_held_note_does_not_dip_at_warp_markers(self):
        # 8 s held notes (196 Hz and 55 Hz bass, 6 harmonics, 0.3% vibrato) through 16 markers 0.5 s apart:
        # the one-period rolling RMS across each join (the marker and the crossfade after it) never drops more
        # than 1.5 dB below the varying-speed read, nor more than 2 dB below the level around it
        t = np.arange(int(10.0 * SR)) / SR
        vib = 0.003 * np.sin(2 * np.pi * 5.0 * t)

        def marker_dips(y, times, win):
            sq = y.astype(np.float64) ** 2
            cs = np.concatenate([[0.0], np.cumsum(sq)])
            rms = np.sqrt(np.maximum(1e-12, (cs[win:] - cs[:-win]) / win))
            dips = []
            for m in times:
                c = int(round(m * SR)) - win // 2
                base = np.median(np.concatenate([rms[c - 4000:c - 600], rms[c + 1700:c + 5000]]))
                dips.append(float(20 * np.log10(np.min(rms[c - 300:c + 1400]) / base)))
            return dips

        rng = np.random.default_rng(7)
        patterns = {f"+-{p:.0%}": [(1.0 + p) if i % 2 == 0 else (1.0 - p) for i in range(16)]
                    for p in (0.04, 0.10, 0.12, 0.25)}
        patterns["random within +-15%"] = list(1.0 + rng.uniform(-0.15, 0.15, 16))
        patterns["rising 1% a stretch"] = [1.0 + 0.01 * i for i in range(16)]

        for freq, win in ((196.0, 225), (55.0, 802)):
            phase = 2 * np.pi * freq * (t + np.cumsum(vib) / SR)
            held = sum((0.5 ** (h - 1)) * np.sin(h * phase) for h in range(1, 7)).astype(np.float32)
            held /= np.max(np.abs(held)) * 1.2
            wav = self.td / f"held_{int(freq)}.wav"
            sf.write(wav, held, SR, subtype="PCM_24")
            for n, (pct, ratios) in enumerate(patterns.items()):
                mk, cur_s = [(0.0, 0.0)], 0.0
                for i, r in enumerate(ratios):
                    cur_s += 0.5 / r
                    mk.append((cur_s, (i + 1) * 1.0))
                als = write_set(self.td / f"held_{int(freq)}_{n}.als", [track_xml(1, "Keys", wav, mk)])
                y_tm, _, _ = ab.render_tracks(als, ["Keys"], SR)
                with mock.patch.object(R, "_HAVE_RB", [False]), \
                        mock.patch.object(R, "_ALLOW_VOCODER", [False]):  # true varying-speed reference, not the phase vocoder
                    y_vs, _, _ = ab.render_tracks(als, ["Keys"], SR)
                times = [0.5 * i for i in range(1, 16)]
                d_tm = marker_dips(y_tm["Keys"], times, win)
                d_vs = marker_dips(y_vs["Keys"], times, win)
                for t_m, tm_db, vs_db in zip(times, d_tm, d_vs):
                    msg = f"{int(freq)}Hz {pct} at {t_m:.1f}s: tm={tm_db:.2f} dB vs={vs_db:.2f} dB"
                    self.assertGreaterEqual(tm_db - vs_db, -1.5, msg)
                    self.assertGreaterEqual(tm_db, -2.0, msg)

    def test_hits_between_markers_over_sustained_bed_land_within_3_ms(self):
        # Hits halfway between markers over sustained beds (55 Hz sine, triad pad, 55 Hz sawtooth with kick,
        # and 55 Hz sine + 0.02-rms noise floor with click): every hit must land within 3 ms of the varying-speed read.
        t = np.arange(int(10.0 * SR)) / SR
        bed_55 = 0.25 * np.sin(2 * np.pi * 55.0 * t)
        bed_pad = 0.12 * (np.sin(2 * np.pi * 220.0 * t) + np.sin(2 * np.pi * 277.18 * t) + np.sin(2 * np.pi * 329.63 * t))
        bed_saw55 = 0.16 * sum(np.sin(2 * np.pi * 55.0 * h * t) / h for h in range(1, 21))
        rng_n = np.random.default_rng(23)
        bed_55_noise = bed_55 + rng_n.normal(0.0, 0.02, len(t))

        click_len = int(0.008 * SR)
        ct = np.arange(click_len) / SR
        click = 0.7 * np.sin(2 * np.pi * 3000.0 * ct) * np.exp(-ct / 0.0015)

        kick_len = int(0.15 * SR)
        kt = np.arange(kick_len) / SR
        kick = (0.8 * np.exp(-kt / 0.035) * np.sin(2 * np.pi * (50.0 + 130.0 * np.exp(-kt / 0.02)) * kt)
                + 0.4 * np.exp(-kt / 0.002) * np.sin(2 * np.pi * 2500.0 * kt))

        rng = np.random.default_rng(11)
        patterns_all = {
            "+-20%": [1.20 if i % 2 == 0 else 0.80 for i in range(16)],
            "+-10%": [1.10 if i % 2 == 0 else 0.90 for i in range(16)],
            "+-5%":  [1.05 if i % 2 == 0 else 0.95 for i in range(16)],
            "rand4": list(1.0 + rng.uniform(-0.04, 0.04, 16)),
        }
        patterns_3 = {k: patterns_all[k] for k in ("+-20%", "+-5%", "rand4")}
        cases = (
            ("55hz", bed_55, click, patterns_all),
            ("pad", bed_pad, click, patterns_all),
            ("saw55_kick", bed_saw55, kick, patterns_3),
            ("55hz_noise_click", bed_55_noise, click, patterns_3),
        )
        for bed_name, bed, hit, patterns in cases:
            for p_idx, (pname, ratios) in enumerate(patterns.items()):
                mk, cur_s = [(0.0, 0.0)], 0.0
                hit_src_times = []
                for i, r in enumerate(ratios):
                    seg_src = 0.5 / r
                    hit_src_times.append(cur_s + 0.5 * seg_src)
                    cur_s += seg_src
                    mk.append((cur_s, (i + 1) * 1.0))
                sig = bed.copy()
                for hs in hit_src_times:
                    idx = int(round(hs * SR))
                    if idx + len(hit) < len(sig):
                        sig[idx:idx + len(hit)] += hit
                wav = self.td / f"mix_{bed_name}_{p_idx}.wav"
                sf.write(wav, sig.astype(np.float32), SR, subtype="PCM_24")
                als = write_set(self.td / f"mix_{bed_name}_{p_idx}.als", [track_xml(1, "Keys", wav, mk)])
                y_tm, _, _ = ab.render_tracks(als, ["Keys"], SR)
                with mock.patch.object(R, "_HAVE_RB", [False]), \
                        mock.patch.object(R, "_ALLOW_VOCODER", [False]):  # true varying-speed reference, not the phase vocoder
                    y_vs, _, _ = ab.render_tracks(als, ["Keys"], SR)
                # High-pass both renders (1st difference) and cross-correlate their 3 ms energy envelopes around each hit
                k_env = np.ones(int(0.003 * SR)) / int(0.003 * SR)
                s_tm = np.convolve(np.diff(y_tm["Keys"].astype(np.float64), n=1) ** 2, k_env, mode="same")
                s_vs = np.convolve(np.diff(y_vs["Keys"].astype(np.float64), n=1) ** 2, k_env, mode="same")
                win = int(0.030 * SR)
                search = int(0.020 * SR)
                for i in range(1, 16):
                    c = int(round((0.5 * i + 0.25) * SR))
                    ref = s_vs[c - win:c + win]
                    cand = s_tm[c - win - search:c + win + search]
                    if len(ref) == 2 * win and len(cand) >= len(ref):
                        cc = np.correlate(cand - np.mean(cand), ref - np.mean(ref), mode="valid")
                        lag_samples = int(np.argmax(cc)) - search
                        lag_ms = 1000.0 * lag_samples / SR
                        self.assertLessEqual(abs(lag_ms), 3.0,
                                             f"{bed_name} {pname} hit {i}: shifted {lag_ms:+.2f} ms")

    def test_a_midi_note_nudge_is_refused_with_the_reason(self):
        f = dict(self.f, problem="beat hit 40 ms early against the band (MIDI note)")
        m, _ = self.run_preview([f])
        self.assertNotIn("a", m["timing-1"])
        self.assertIn("MIDI", m["timing-1"]["note"])

    def test_a_set_saved_after_the_scan_is_refused(self):
        sd = self.td / "scan"
        sd.mkdir(exist_ok=True)
        (sd / "ab").mkdir(exist_ok=True)
        manifest = {}
        with mock.patch.object(ab, "hx", fake_hx(self.after)):
            ab.preview_timing([self.f], self.orig, {"set_mtime": self.orig.stat().st_mtime - 100}, sd, 2.0, 3.0, manifest, SR)
        self.assertIn("re-scan", manifest["timing-1"]["note"])

    def test_a_second_nudge_in_the_window_is_named(self):
        g = dict(self.f, id="timing-2", where="3.2.00")
        m, _ = self.run_preview([self.f, g])
        self.assertIn("timing-2", m["timing-1"]["note"])

    def test_the_render_is_off_again_afterwards(self):
        self.run_preview()
        self.assertFalse(R.WARP_TIMEMAP[0])


# ---------------------------------------------------------------- masking cuts
class MaskingPairs(unittest.TestCase):
    def test_the_cut_takes_the_giving_part_down_where_they_fight(self):
        td = Path(tempfile.mkdtemp())
        a, b = td / "keys.wav", td / "pad.wav"
        sf.write(a, tone(250, 8.0, 0.3), SR, subtype="PCM_24")
        sf.write(b, tone(1000, 8.0, 0.3), SR, subtype="PCM_24")
        orig = write_set(td / "Song.als", [track_xml(1, "Keys", a, [(0.0, 0.0), (1.0, 2.0)]),
                                          track_xml(2, "Pad", b, [(0.0, 0.0), (1.0, 2.0)], base=200)])
        sd = td / "scan"
        (sd / "ab").mkdir(parents=True)
        f = dict(id="mask-1", tool="masking", track="Keys", applies="set",
                 eq=dict(freq=250.0, gain_db=-6.0, q=1.4, keep="Pad"))
        manifest = {}
        ab.preview_masking([f], orig, {}, 2.0, 4.0, manifest, sd, SR)
        row = manifest["mask-1"]
        self.assertTrue(row["model"])
        self.assertIn("not Live itself", row["note"])
        x, _ = sf.read(sd / "ab" / row["a"])
        y, _ = sf.read(sd / "ab" / row["b"])
        n = 8192
        mid = len(x) // 2
        # the pair is level-matched, so judge the cut against the other part: 250 Hz falls about 6 dB relative to 1 kHz
        rel = lambda z: peak_db_at(z[mid:mid + n], SR, 250) - peak_db_at(z[mid:mid + n], SR, 1000)
        self.assertAlmostEqual(rel(y) - rel(x), -6.0, delta=1.0)


# ---------------------------------------------------------------- temporary sets stay out of the song's folder
class AbTempSets(unittest.TestCase):
    def test_song_folder_unchanged_and_relative_samples_resolve(self):
        td = Path(tempfile.mkdtemp())
        song_dir = td / "song"
        scan_dir = td / "scan"
        prep_dir = td / "prepared"
        (song_dir / "Samples").mkdir(parents=True)
        scan_dir.mkdir()
        prep_dir.mkdir()
        sf.write(song_dir / "Samples" / "keys.wav", tone(220, 8.0, 0.3), SR, subtype="PCM_24")

        # Only RelativePath is valid: absolute Path points nowhere, proving sample resolution against orig.parent
        missing = "/nonexistent/moved/keys.wav"
        orig = write_set(song_dir / "Song.als",
                         [track_xml(1, "Keys", missing, [(0.0, 0.0), (1.0, 2.0)], LIMITER(6.0), rel="Samples/keys.wav")])
        after_dev = write_set(prep_dir / "after-dev.als",
                              [track_xml(1, "Keys", missing, [(0.0, 0.0), (1.0, 2.0)], LIMITER(0.0), rel="Samples/keys.wav")])
        after_sm = write_set(prep_dir / "after-sm.als",
                             [track_xml(1, "Keys", missing, [(0.0, 0.0), (1.0, 2.0)], LIMITER(6.0), rel="Samples/keys.wav").replace(
                                 '<SampleVolume Value="1"/>', '<SampleVolume Value="0.5"/>')])
        (scan_dir / "scan.json").write_text(json.dumps({"set": str(orig)}), encoding="utf-8")
        (scan_dir / "findings.json").write_text(json.dumps({
            "set": str(orig),
            "findings": [
                {"id": "smooth-1", "tool": "smooth", "track": "Keys", "where": "2.1.00", "applies": "set"},
                {"id": "devices-1", "tool": "devices", "track": "Keys", "kind": "limiter", "applies": "set"},
            ],
        }), encoding="utf-8")

        before_tree = sorted(str(p.relative_to(song_dir)) for p in song_dir.rglob("*"))
        apply_paths = []

        def recording_hx(*args, timeout=0):
            sargs = [str(x) for x in args]
            dest = Path(sargs[sargs.index("--apply") + 1])
            apply_paths.append(dest)
            src = after_sm if sargs[0] == "smooth" else after_dev
            shutil.copyfile(src, dest)
            return 0, ""

        with mock.patch.object(ab, "hx", recording_hx), mock.patch.object(sys, "argv", ["ab", str(scan_dir)]):
            ab.main()

        self.assertEqual(sorted(str(p.relative_to(song_dir)) for p in song_dir.rglob("*")), before_tree)
        self.assertEqual(len(apply_paths), 2)
        for p in apply_paths:
            self.assertNotEqual(p.resolve().parent, song_dir.resolve())
            self.assertIn(scan_dir.resolve(), p.resolve().parents)
        self.assertEqual(list((scan_dir / "ab").rglob("*.als")), [])
        self.assertEqual(list((scan_dir / "ab").glob("hypnomix-ab-tmp-*")), [])

        manifest = json.loads((scan_dir / "ab" / "ab.json").read_text(encoding="utf-8"))
        for fid in ("smooth-1", "devices-1"):
            row = manifest[fid]
            self.assertIn("a", row, row)
            ya, _ = sf.read(scan_dir / "ab" / row["a"])
            yb, _ = sf.read(scan_dir / "ab" / row["b"])
            self.assertGreater(rms_db(ya), -30.0)
            self.assertGreater(rms_db(yb), -30.0)

    def test_real_subprocess_ab_leaves_song_folder_unchanged(self):
        td = Path(tempfile.mkdtemp())
        song_dir = td / "song"
        scan_dir = td / "scan"
        (song_dir / "Samples").mkdir(parents=True)
        scan_dir.mkdir()
        # Steady tone with a +20 dB, 60 ms spike at 2.0 s (bar 2.1.00 at 120 BPM)
        sig = tone(220, 6.0, 0.08)
        sig[int(2.0 * SR):int(2.06 * SR)] *= 10.0
        sf.write(song_dir / "Samples" / "lead.wav", sig, SR, subtype="PCM_24")

        missing = "/nonexistent/moved/lead.wav"
        orig = write_set(song_dir / "Song.als",
                         [track_xml(1, "Lead", missing, [(0.0, 0.0), (1.0, 2.0)], end=12.0, rel="Samples/lead.wav")])
        sm_json = scan_dir / "smooth.json"
        import subprocess
        r = subprocess.run([sys.executable, "-m", "hypnomix.cli", "smooth", str(orig), "--json", str(sm_json)],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        issues = json.loads(sm_json.read_text(encoding="utf-8"))["findings"]
        self.assertTrue(issues, "expected smooth to detect the synthetic click")
        f = dict(issues[0], tool="smooth", applies="set")
        (scan_dir / "scan.json").write_text(json.dumps({"set": str(orig)}), encoding="utf-8")
        (scan_dir / "findings.json").write_text(json.dumps({"set": str(orig), "findings": [f]}), encoding="utf-8")

        before_tree = sorted(str(p.relative_to(song_dir)) for p in song_dir.rglob("*"))
        with mock.patch.object(sys, "argv", ["ab", str(scan_dir)]):
            ab.main()

        self.assertEqual(sorted(str(p.relative_to(song_dir)) for p in song_dir.rglob("*")), before_tree)
        self.assertEqual(list((scan_dir / "ab").rglob("*.als")), [])
        manifest = json.loads((scan_dir / "ab" / "ab.json").read_text(encoding="utf-8"))
        row = manifest[f["id"]]
        self.assertIn("a", row, row)
        ya, _ = sf.read(scan_dir / "ab" / row["a"])
        self.assertGreater(rms_db(ya), -40.0)

        # Direct user CLI call to smooth --apply outside orig.parent still refuses
        outside = scan_dir / "moved.als"
        r2 = subprocess.run([sys.executable, "-m", "hypnomix.cli", "smooth", str(orig), "--apply", str(outside),
                             "--ids", f["id"]], capture_output=True, text=True, encoding="utf-8")
        self.assertNotEqual(r2.returncode, 0)
        self.assertFalse(outside.exists())


# ---------------------------------------------------------------- timing and sidechain previews build temporary sets too
def comp_xml(source_track, thr=0.5):
    """A Compressor with its sidechain on, listening to a track's output (post FX); every field the tool reads."""
    m = lambda n, v: f'<{n}><Manual Value="{v}"/></{n}>'
    return ('<Compressor2 Id="1"><On><Manual Value="true"/></On>'
            + m("Threshold", thr) + m("Ratio", 4.0) + m("Attack", 20.0) + m("Release", 400.0) + m("Knee", 6.0)
            + m("Model", 0) + m("LookAhead", 0) + m("DryWet", 1.0)
            + '<SideChain><OnOff><Manual Value="true"/></OnOff><Volume><Manual Value="1"/></Volume><RoutedInput>'
              f'<Target Value="AudioIn/Track.{source_track}/PostFxOut"/><UpperDisplayString Value="Kick"/>'
              '<LowerDisplayString Value="Post FX"/></RoutedInput></SideChain></Compressor2>')


def pulse_wav(path, times, freq, secs, decay=0.006):
    y = np.zeros(int(secs * SR))
    m = int(0.03 * SR)
    for t in times:
        k = int(t * SR)
        y[k:k + m] += 0.9 * np.sin(2 * np.pi * freq * np.arange(m) / SR) * np.exp(-np.arange(m) / (decay * SR))
    sf.write(path, y, SR, subtype="PCM_24")


def cli(*args, allow=False):
    """The command line as a person runs it: the temporary-set variable is only set when asked for."""
    import os, subprocess
    env = {k: v for k, v in os.environ.items() if k != "HYPNOMIX_ALLOW_TMP_SET"}
    if allow:
        env["HYPNOMIX_ALLOW_TMP_SET"] = "1"
    return subprocess.run([sys.executable, "-m", "hypnomix.cli", *map(str, args)], capture_output=True, text=True, encoding="utf-8", env=env)


class AbTimingSidechainTempSets(unittest.TestCase):
    def folders(self):
        td = Path(tempfile.mkdtemp())
        song_dir, scan_dir = td / "song", td / "scan"
        (song_dir / "Samples").mkdir(parents=True)
        (scan_dir / "raw").mkdir(parents=True)
        return song_dir, scan_dir

    def check_pair(self, song_dir, scan_dir, before_tree, fid):
        self.assertEqual(sorted(str(p.relative_to(song_dir)) for p in song_dir.rglob("*")), before_tree)
        self.assertEqual(list((scan_dir / "ab").glob("hypnomix-ab-tmp-*")), [])
        self.assertEqual(list((scan_dir / "ab").rglob("*.als")), [])
        row = json.loads((scan_dir / "ab" / "ab.json").read_text(encoding="utf-8"))[fid]
        self.assertNotIn("preview failed", row.get("note", ""), row)
        self.assertIn("a", row, row)
        for k in ("a", "b"):
            self.assertTrue((scan_dir / "ab" / row[k]).is_file(), row)
            self.assertTrue(row[k].endswith(".wav"), row)

    @unittest.skipUnless(HAVE_RB, _isolate.NO_RUBBERBAND)
    def test_timing_preview_end_to_end(self):
        song_dir, scan_dir = self.folders()
        # a beat every half second (120 BPM), a few of them 40 ms late; samples only by relative path
        pulse_wav(song_dir / "Samples" / "drums.wav", [i * 0.5 + (0.04 if i in (9, 13, 21) else 0) for i in range(32)], 80, 16.0)
        orig = write_set(song_dir / "Song.als", [track_xml(1, "Drums", "/nonexistent/drums.wav", [(0.0, 0.0), (1.0, 2.0)],
                                                           end=32.0, rel="Samples/drums.wav")])
        tj = scan_dir / "raw" / "timing.json"
        r = cli("timing", orig, "--json", tj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        fs = [f for f in json.loads(tj.read_text(encoding="utf-8"))["findings"] if f["applies"] == "set"]
        self.assertTrue(fs, "expected timing to find the late hit")
        (scan_dir / "scan.json").write_text(json.dumps({"set": str(orig)}), encoding="utf-8")
        (scan_dir / "findings.json").write_text(json.dumps({"set": str(orig), "findings": fs}), encoding="utf-8")
        before_tree = sorted(str(p.relative_to(song_dir)) for p in song_dir.rglob("*"))
        with mock.patch.object(sys, "argv", ["ab", str(scan_dir)]):
            ab.main()
        self.check_pair(song_dir, scan_dir, before_tree, fs[0]["id"])

        outside = scan_dir / "moved.als"                  # a person's own command line still refuses
        r2 = cli("timing", orig, "--apply", outside, "--ids", fs[0]["id"])
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("same folder", r2.stdout + r2.stderr)
        self.assertFalse(outside.exists())

    def test_sidechain_preview_end_to_end(self):
        song_dir, scan_dir = self.folders()
        pulse_wav(song_dir / "Samples" / "kick.wav", [i * 0.5 for i in range(32)], 60, 16.0, decay=0.05)
        sf.write(song_dir / "Samples" / "bass.wav", tone(55, 16.0, 0.5), SR, subtype="PCM_24")
        mk = [(0.0, 0.0), (1.0, 2.0)]
        orig = write_set(song_dir / "Song.als", [
            track_xml(1, "Kick", "/nonexistent/kick.wav", mk, end=32.0, rel="Samples/kick.wav"),
            track_xml(2, "Bass", "/nonexistent/bass.wav", mk, comp_xml(1), end=32.0, base=200, rel="Samples/bass.wav")])
        (scan_dir / "scan.json").write_text(json.dumps({"set": str(orig)}), encoding="utf-8")
        (scan_dir / "findings.json").write_text(json.dumps({"set": str(orig), "findings": [
            {"id": "sidechain-1", "tool": "sidechain", "host": "Bass", "track": "Bass", "applies": "set"}]}), encoding="utf-8")
        before_tree = sorted(str(p.relative_to(song_dir)) for p in song_dir.rglob("*"))
        with mock.patch.object(sys, "argv", ["ab", str(scan_dir)]):
            ab.main()
        self.check_pair(song_dir, scan_dir, before_tree, "sidechain-1")

        outside = scan_dir / "moved.als"
        r2 = cli("sidechain", orig, "--host", "Bass", "--apply", outside)
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("same folder", r2.stdout + r2.stderr)
        self.assertFalse(outside.exists())


if __name__ == "__main__":
    unittest.main()
