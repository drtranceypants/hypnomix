"""als2ardour: a Live set becomes a new Ardour session that the Ardour reader reads back and renders the same."""
import gzip
import math
import os
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from tests import _isolate

SR = 48000
BPM = 120.0
SPB = 60.0 / BPM


def _mixer(base, vol=1.0, pan=0.0, on=True, sends=()):
    s = "".join(f'<TrackSendHolder Id="{i}"><Send><Manual Value="{v}"/><AutomationTarget Id="{base + 10 + i}"/></Send>'
                f'<EnabledByUser Value="true"/></TrackSendHolder>' for i, v in enumerate(sends))
    return (f'<Mixer><Volume><Manual Value="{vol}"/><AutomationTarget Id="{base}"/><ModulationTarget Id="{base + 5}"/>'
            f'</Volume><Pan><Manual Value="{pan}"/><AutomationTarget Id="{base + 1}"/></Pan>'
            f'<Speaker><Manual Value="{"true" if on else "false"}"/><AutomationTarget Id="{base + 2}"/></Speaker>'
            f'<SoloSink Value="false"/><Sends>{s}</Sends></Mixer>')


def _clip(cid, start, end, path, ls=0.0, le=None, loop=False, rel=0.0, warped=False, markers=(), gain=1.0, fi=0.0,
          fo=0.0, disabled=False, env=""):
    le = le if le is not None else ls + (end - start) * (1 if warped else SPB)
    wm = "".join(f'<WarpMarker Id="{i}" SecTime="{s}" BeatTime="{b}"/>' for i, (b, s) in enumerate(markers))
    return (f'<AudioClip Id="{cid}" Time="{start}"><Name Value="c{cid}"/><CurrentStart Value="{start}"/>'
            f'<CurrentEnd Value="{end}"/><Loop><LoopStart Value="{ls}"/><LoopEnd Value="{le}"/>'
            f'<StartRelative Value="{rel}"/><LoopOn Value="{"true" if loop else "false"}"/></Loop>'
            f'<Envelopes><Envelopes>{env}</Envelopes></Envelopes>'
            f'<IsWarped Value="{"true" if warped else "false"}"/><WarpMarkers>{wm}</WarpMarkers>'
            f'<SampleVolume Value="{gain}"/><Disabled Value="{"true" if disabled else "false"}"/>'
            f'<Fades><FadeInLength Value="{fi}"/><FadeOutLength Value="{fo}"/><IsDefaultFadeIn Value="false"/>'
            f'<IsDefaultFadeOut Value="false"/></Fades>'
            f'<SampleRef><FileRef><Path Value="{path}"/><RelativePath Value="{Path(path).name}"/></FileRef></SampleRef></AudioClip>')


def _audio_track(tid, name, clips, base, group=-1, colour=14, vol=1.0, pan=0.0, on=True, sends=(), auto="",
                 devices="", out="AudioOut/GroupTrack"):
    return (f'<AudioTrack Id="{tid}"><Name><EffectiveName Value="{name}"/></Name><Color Value="{colour}"/>'
            f'<TrackGroupId Value="{group}"/><AutomationEnvelopes><Envelopes>{auto}</Envelopes></AutomationEnvelopes>'
            f'<DeviceChain><AudioOutputRouting><Target Value="{out}"/></AudioOutputRouting>'
            f'{_mixer(base, vol, pan, on, sends)}<MainSequencer><Sample><ArrangerAutomation><Events>{clips}'
            f'</Events></ArrangerAutomation></Sample></MainSequencer><DeviceChain><Devices>{devices}</Devices>'
            f'</DeviceChain></DeviceChain></AudioTrack>')


def _env(eid, target, pts):
    ev = "".join(f'<FloatEvent Id="{i}" Time="{t}" Value="{v}"/>' for i, (t, v) in enumerate(pts))
    return (f'<AutomationEnvelope Id="{eid}"><EnvelopeTarget><PointeeId Value="{target}"/></EnvelopeTarget>'
            f'<Automation><Events>{ev}</Events></Automation></AutomationEnvelope>')


def make_set(d, extra=""):
    """A small Live 12 set exercising what als2ardour carries, and what it must only list."""
    d = Path(d)
    t = np.arange(SR * 8) / SR
    mono = (0.3 * np.sin(2 * np.pi * 220 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.7 * t))).astype(np.float32)
    stereo = np.stack([mono, 0.5 * mono], axis=1)
    sf.write(d / "vox.wav", mono, SR, subtype="PCM_24")
    sf.write(d / "gtr.wav", stereo, SR, subtype="FLOAT")
    sf.write(d / "slow.wav", mono[: SR * 4], 44100, subtype="PCM_16")      # another rate: resampled on import
    cenv = ('<ClipEnvelope Id="0"><EnvelopeTarget><PointeeId Value="105"/></EnvelopeTarget><Automation><Events>'
            '<FloatEvent Id="0" Time="0" Value="1"/><FloatEvent Id="1" Time="2" Value="0.5"/></Events></Automation>'
            '</ClipEnvelope>')
    lead = _audio_track(
        10, "Lead", _clip(1, 4, 12, d / "vox.wav", ls=0.5, gain=0.5, fi=0.5, fo=1.0, env=cenv)
        + _clip(2, 14, 15, d / "vox.wav", disabled=True), 100, group=50, colour=14, vol=0.5, pan=0.25, sends=(0.5,),
        devices='<Compressor2 Id="0"><On><Manual Value="true"/></On></Compressor2>')
    gtr = _audio_track(
        11, "Gtr | DI", _clip(3, 0, 8, d / "gtr.wav", ls=0, le=4, loop=True, warped=True, markers=((0, 0), (4, 2.0)))
        + _clip(4, 16, 18, d / "missing.wav"), 120, group=51, colour=3,
        auto=_env(1, 122, [(-63072000, 1), (0, 1), (8, 0), (12, 1)]))
    bent = _audio_track(
        12, "Bent", _clip(5, 0, 8, d / "vox.wav", warped=True, markers=((0, 0), (4, 1.8), (8, 4.0)), le=8), 140,
        out="AudioOut/Main")
    slow = _audio_track(13, "Slow", _clip(6, 2, 4, d / "slow.wav"), 160, out="AudioOut/Main")
    notes = "".join(f'<MidiNoteEvent Time="{b}" Duration="0.5" Velocity="100" OffVelocity="0" NoteId="{i}"/>'
                    for i, b in enumerate((0, 1, 2, 3)))
    midi = (f'<MidiTrack Id="14"><Name><EffectiveName Value="Keys"/></Name><Color Value="20"/>'
            f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
            f'<MidiOutputRouting><Target Value="MidiOut/None"/></MidiOutputRouting>{_mixer(180)}'
            f'<MainSequencer><ClipTimeable><ArrangerAutomation><Events><MidiClip Id="7" Time="8">'
            f'<CurrentStart Value="8"/><CurrentEnd Value="16"/><Loop><LoopStart Value="0"/><LoopEnd Value="4"/>'
            f'<StartRelative Value="0"/><LoopOn Value="true"/></Loop><Name Value="riff"/><Disabled Value="false"/>'
            f'<Notes><KeyTracks><KeyTrack Id="0"><Notes>{notes}</Notes><MidiKey Value="60"/></KeyTrack></KeyTracks>'
            f'</Notes></MidiClip></Events></ArrangerAutomation></ClipTimeable></MainSequencer>'
            f'<DeviceChain><Devices><OriginalSimpler Id="0"/></Devices></DeviceChain></DeviceChain></MidiTrack>')
    group = (f'<GroupTrack Id="50"><Name><EffectiveName Value="Vox"/></Name><Color Value="14"/>'
             f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
             f'<AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>{_mixer(200, vol=0.5)}'
             f'<DeviceChain><Devices><Eq8 Id="0"><On><Manual Value="true"/></On></Eq8></Devices></DeviceChain>'
             f'</DeviceChain></GroupTrack>')
    plain = (f'<GroupTrack Id="51"><Name><EffectiveName Value="Plain"/></Name><Color Value="3"/>'
             f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
             f'<AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>{_mixer(220)}'
             f'<DeviceChain><Devices/></DeviceChain></DeviceChain></GroupTrack>')
    ret = (f'<ReturnTrack Id="60"><Name><EffectiveName Value="Verb"/></Name><Color Value="1"/>'
           f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
           f'<AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>{_mixer(240, vol=0.7)}'
           f'<DeviceChain><Devices><Reverb Id="0"><On><Manual Value="true"/></On></Reverb></Devices></DeviceChain>'
           f'</DeviceChain></ReturnTrack>')
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><Ableton MajorVersion="5" MinorVersion="12.0_12402" '
           f'Creator="Ableton Live 12.4"><LiveSet><Tracks>{group}{lead}{plain}{gtr}{bent}{slow}{extra}{midi}{ret}</Tracks>'
           f'<MainTrack><Name><EffectiveName Value="Main"/></Name><AutomationEnvelopes><Envelopes>'
           f'{_env(2, 300, [(-63072000, BPM), (16, BPM), (16, 90.0)])}</Envelopes></AutomationEnvelopes>'
           f'<DeviceChain><Mixer><Volume><Manual Value="0.9"/><AutomationTarget Id="290"/></Volume>'
           f'<Pan><Manual Value="0"/><AutomationTarget Id="291"/></Pan>'
           f'<Speaker><Manual Value="true"/><AutomationTarget Id="292"/></Speaker><Sends/>'
           f'<Tempo><Manual Value="{BPM}"/><AutomationTarget Id="300"/></Tempo>'
           f'<TimeSignature><Manual Value="201"/></TimeSignature></Mixer>'
           f'<DeviceChain><Devices><Limiter Id="0"/></Devices></DeviceChain></DeviceChain></MainTrack>'
           f'<SendsPre><SendPreBool Id="0" Value="false"/></SendsPre></LiveSet></Ableton>')
    p = d / "Song Project" / "Song.als"
    p.parent.mkdir()
    with gzip.open(p, "wb") as f:
        f.write(xml.encode())
    return p


def smf_notes(path):
    """[(tick, key)] of the note-ons in a type-0 file as write_smf writes it (no running status)."""
    b = Path(path).read_bytes()
    assert b[:4] == b"MThd" and b[14:18] == b"MTrk"
    i, end, tick, out = 22, 22 + int.from_bytes(b[18:22], "big"), 0, []
    while i < end:
        d = 0
        while True:
            d = (d << 7) | (b[i] & 0x7F)
            i += 1
            if not b[i - 1] & 0x80:
                break
        tick += d
        if b[i] == 0xFF:
            i += 3 + b[i + 2]
            continue
        if b[i] & 0xF0 == 0x90:
            out.append((tick, b[i + 1]))
        i += 3
    return out


class ConstantRatio(unittest.TestCase):
    # The import stretches with Rubber Band R3 on computers of more than four cores and R2 on four or fewer (faster,
    # since v2.0.6; GitHub's macOS runners have three). R3 keeps the waveform itself, so the R3 test compares samples. R2
    # keeps the timing but not a tone's phase, so for R2 the test compares the level envelope instead (measured: 2.5 ms
    # and -0.2 dB on this clip).
    @unittest.skipUnless(shutil.which("rubberband"), _isolate.NO_RUBBERBAND)
    def test_constant_ratio_is_a_stretched_copy_in_time(self):
        with mock.patch.dict(os.environ, {"HYPNOMIX_STRETCH_ENGINE": "3"}):
            self._check(engine="3")

    @unittest.skipUnless(shutil.which("rubberband"), _isolate.NO_RUBBERBAND)
    def test_the_faster_r2_stretch_on_four_cores_is_in_time_too(self):
        with mock.patch.dict(os.environ, {"HYPNOMIX_STRETCH_ENGINE": "2"}):
            self._check(engine="2")

    def _check(self, engine):
        from hypnomix.project import als, ardour, als2ardour as X
        td = Path(tempfile.mkdtemp())
        try:
            # 4 beats of the clip hold 2.5 s of the file: it plays 1.25x faster than recorded
            fast = _audio_track(15, "Fast", _clip(8, 0, 8, td / "vox.wav", warped=True, markers=((0, 0), (4, 2.5)),
                                                  le=8), 260, out="AudioOut/Main")
            p = make_set(td, extra=fast)
            f, rep, w = X.convert(p, td / "S", log=lambda *a: None)
            self.assertEqual(len(w.report["warped"]), 1)
            self.assertIn("Plain constant ratio (1)", rep.read_text(encoding="utf-8"))
            s = ardour.read(f)
            c = s.track("Fast").clips[0]
            self.assertIn("(x1.2500)", c.take.path.name)
            self.assertAlmostEqual(c.length, 8 * SPB, places=4)
            live = als.read(p)
            a = live.render(live.track("Fast"), SR, length=5.0)
            b = s.render(s.track("Fast"), SR, length=5.0)
            n = min(len(a), len(b))
            a, b = a[:n], b[:n]
            if engine == "3":
                lag = int(np.argmax(np.correlate(b[SR:2 * SR], a[SR - 200:2 * SR + 200], "valid"))) - 200
                self.assertLessEqual(abs(lag), 2)
            else:
                a1, b1 = (a if a.ndim == 1 else a[:, 0]), (b if b.ndim == 1 else b[:, 0])
                fr = SR // 100
                hop = fr // 4
                env = lambda y: np.sqrt(np.convolve(y ** 2, np.ones(fr) / fr, "same"))[::hop]
                ea, eb = env(a1), env(b1)
                m = min(len(ea), len(eb))
                ea, eb = ea[:m] - ea[:m].mean(), eb[:m] - eb[:m].mean()
                k = 40                                                      # +-40 hops = +-100 ms searched
                lag = (int(np.argmax(np.correlate(eb[k:-k], ea, "valid"))) - k) * hop
                self.assertLessEqual(abs(lag), SR * 5 // 1000, lag)          # within 5 ms
            rms = lambda y: math.sqrt(float(np.mean(y ** 2))) + 1e-12
            self.assertLess(abs(20 * math.log10(rms(b) / rms(a))), 0.5)
        finally:
            shutil.rmtree(td, ignore_errors=True)


class Als2Ardour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from hypnomix.project import als2ardour as X
        cls.X = X
        cls.td = Path(tempfile.mkdtemp())
        cls.als = make_set(cls.td)
        cls.out = cls.td / "Imported"
        cls.f, cls.rep, cls.w = X.convert(cls.als, cls.out, log=lambda *a: None)
        from hypnomix.project import ardour
        cls.p = ardour.read(cls.f)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.td, ignore_errors=True)

    def test_session_folder_and_copies(self):
        self.assertEqual(self.f, (self.out / "Imported.ardour").resolve())
        audio = self.out / "interchange" / "Imported" / "audiofiles"
        names = sorted(x.name for x in audio.iterdir())
        self.assertIn("vox.wav", names)
        self.assertIn("gtr%L.wav", names)
        self.assertIn("gtr%R.wav", names)
        y, sr = sf.read(audio / "vox.wav")
        self.assertEqual(sr, SR)
        np.testing.assert_allclose(y, sf.read(self.td / "vox.wav")[0], atol=1e-6)    # a copy, sample for sample
        self.assertEqual(sf.info(str(audio / "vox.wav")).subtype, "PCM_24")
        self.assertEqual(sf.info(str(audio / "slow.wav")).samplerate, SR)              # resampled
        self.assertFalse(self.p.missing())
        self.assertEqual(sorted(x.name for x in self.als.parent.iterdir()), ["Song.als"])   # nothing next to the set

    def test_tracks_order_kinds_and_routing(self):
        names = [(t.name, t.kind) for t in self.p.tracks]
        self.assertEqual(names, [("Vox", "folder"), ("Lead", "audio"), ("Gtr _ DI", "audio"), ("Bent", "audio"),
                                 ("Slow", "audio"), ("Keys", "midi"), ("Verb", "return"), ("Master", "master")])
        t = {x.name: x for x in self.p.tracks}
        self.assertIs(t["Lead"].parent, t["Vox"])                 # the group with an EQ is a bus its tracks feed
        self.assertIsNone(t["Gtr _ DI"].parent)                   # the plain group: a route group only
        self.assertAlmostEqual(t["Lead"].volume, 0.5)
        self.assertAlmostEqual(t["Lead"].pan, 0.25)
        self.assertAlmostEqual(t["Vox"].volume, 0.5)
        self.assertAlmostEqual(t["Verb"].volume, 0.7)
        self.assertAlmostEqual(t["Master"].volume, 0.9)
        root = ET.parse(self.f).getroot()
        groups = {g.get("name"): g for g in root.iter("RouteGroup")}
        self.assertEqual(set(groups), {"Vox", "Plain"})
        rid = {r.get("name"): r.get("id") for r in root.iter("Route")}
        self.assertEqual(groups["Vox"].get("subgroup-bus"), rid["Vox"])
        self.assertEqual(groups["Plain"].get("routes").split(), [rid["Gtr _ DI"]])
        self.assertIsNone(groups["Plain"].get("subgroup-bus"))
        lead = next(r for r in root.iter("Route") if r.get("name") == "Lead")
        pi = lead.find("PresentationInfo")
        self.assertEqual(int(pi.get("color")), 0xFF3636FF)        # Live colour 14
        send = next(p for p in lead.findall("Processor") if p.get("type") == "intsend")
        self.assertEqual(send.get("target"), rid["Verb"])
        gain = next(c for c in send.findall("Controllable") if c.get("name") == "gaincontrol")
        self.assertAlmostEqual(float(gain.get("value")), 0.5)
        kinds = [p.get("type") for p in lead.findall("Processor")]
        self.assertLess(kinds.index("amp"), kinds.index("intsend"))   # post-fader, as Live's default
        verb = next(r for r in root.iter("Route") if r.get("name") == "Verb")
        self.assertIn("intreturn", [p.get("type") for p in verb.findall("Processor")])

    def test_regions(self):
        t = {x.name: x for x in self.p.tracks}
        lead = sorted(t["Lead"].clips, key=lambda c: c.start)
        self.assertEqual(len(lead), 2)
        c = lead[0]
        self.assertAlmostEqual(c.start, 4 * SPB, places=4)
        self.assertAlmostEqual(c.length, 8 * SPB, places=4)
        self.assertAlmostEqual(c.take.offset, 0.5, places=4)      # unwarped: the start marker is in seconds
        self.assertAlmostEqual(c.level, 0.5, places=6)
        self.assertAlmostEqual(c.fade_in, 0.5 * SPB, places=3)
        self.assertAlmostEqual(c.fade_out, 1.0 * SPB, places=3)
        self.assertEqual(c.take.extra_paths, [c.take.path])       # mono file on both sides of the stereo track
        env = c.envelope
        self.assertAlmostEqual(np.interp(1 * SPB, [p[0] for p in env], [p[1] for p in env]), 0.75, places=3)
        self.assertTrue(lead[1].muted)                            # a switched-off clip
        gtr = sorted(t["Gtr _ DI"].clips, key=lambda c: c.start)
        self.assertEqual(len(gtr), 2)                             # looped clip: one region per pass
        self.assertAlmostEqual(gtr[1].start, 4 * SPB, places=4)
        self.assertAlmostEqual(gtr[1].take.offset, 0.0, places=4)
        self.assertEqual(gtr[0].fade_out, 0.0)                    # no fades at the loop seam
        self.assertEqual(gtr[1].fade_in, 0.0)
        self.assertNotIn("Volume", t["Lead"].envelopes)           # clip envelope is a region envelope, not track
        mute = t["Gtr _ DI"].envelopes.get("Mute")
        self.assertEqual([round(v) for _, v in mute], [0, 0, 1, 0])   # track on/off automation -> mute

    def test_renders_match_live(self):
        from hypnomix.project import als
        live = als.read(self.als)
        # (Lead has a clip envelope, which `hypnomix render` leaves out: compared in test_regions instead)
        for name, here in (("Gtr | DI", "Gtr _ DI"), ("Slow", "Slow")):
            a = live.render(live.track(name), SR, length=10.0)
            b = self.p.render(self.p.track(here), SR, length=10.0)
            n = min(len(a), len(b))
            a, b = a[:n], b[:n]
            rms = lambda y: math.sqrt(float(np.mean(y ** 2))) + 1e-12
            self.assertLess(abs(20 * math.log10(rms(b) / rms(a))), 0.05, name)
            self.assertLess(20 * math.log10(rms(a - b) / rms(a)), -40, name)

    def test_midi_notes(self):
        keys = self.p.track("Keys")
        self.assertEqual(len(keys.clips), 1)
        self.assertAlmostEqual(keys.clips[0].start, 8 * SPB, places=4)
        mid = list((self.out / "interchange" / "Imported" / "midifiles").glob("*.mid"))
        self.assertEqual(len(mid), 1)
        self.assertNotRegex(mid[0].name, r"-\d+\.mid$")              # never Ardour's own capture-file names
        self.assertEqual(smf_notes(mid[0]), [(b * 1920, 60) for b in range(8)])   # the loop played twice

    def test_tempo(self):
        root = ET.parse(self.f).getroot()
        tempos = [(float(t.get("npm")), int(t.get("sclock"))) for t in root.iter("Tempo")]
        self.assertEqual(tempos, [(120.0, 0), (90.0, int(round(16 * SPB * 282240000)))])
        meter = root.find(".//Meter")
        self.assertEqual((meter.get("divisions-per-bar"), meter.get("note-value")), ("4", "4"))
        tp = self.X.Tempo(120, [(0, 120), (16, 120), (16, 90)])
        self.assertAlmostEqual(tp.seconds(20), 8 + 4 * 60 / 90)
        ramp = self.X.Tempo(120, [(0, 120), (4, 60)])
        self.assertAlmostEqual(ramp.seconds(4), 60 / 15 * math.log(2), places=9)   # integral of 60/bpm over a ramp

    def test_report_lists_what_is_not_carried(self):
        r = self.rep.read_text(encoding="utf-8")
        self.assertIn("Compressor", r)                          # the Lead's device, listed
        self.assertIn("EQ Eight", r)
        self.assertIn("Limiter", r)                             # the main track's
        self.assertIn("Simpler", r)
        self.assertIn("Warp maps stored as editable proposals (1)", r)
        self.assertIn("up to 200 ms off", r)
        self.assertIn("Bent / c5", r)
        self.assertIn("missing.wav", r)
        self.assertIn("44100 Hz, resampled", r)
        self.assertIn("Gtr \\| DI (here: Gtr _ DI)", r)
        self.assertIn("COPIED", r)

    def test_refusals(self):
        with self.assertRaises(SystemExit):
            self.X.convert(self.als, self.out)                            # exists, not empty
        with self.assertRaises(SystemExit):
            self.X.convert(self.als, self.als.parent / "Inside")          # inside the Live project
        self.assertFalse((self.als.parent / "Inside").exists())

    def test_constant_ratio_and_bent_warps(self):
        X = self.X
        c = ET.fromstring(_clip(9, 0, 4, "x.wav", warped=True, markers=((0, 0), (4, 2.5)), le=4))
        pieces, info = X.clip_pieces(c, X.Tempo(BPM))
        self.assertEqual(info["kind"], "straight")
        self.assertAlmostEqual(info["rate"], 1.25)
        c = ET.fromstring(_clip(9, 0, 8, "x.wav", warped=True, markers=((0, 0), (4, 1.8), (8, 4.0)), le=8))
        pieces, info = X.clip_pieces(c, X.Tempo(BPM))
        self.assertEqual(info["kind"], "bent")
        self.assertAlmostEqual(info["drift_ms"], 200.0, places=6)


def _midi(tid, name, base):
    return (f'<MidiTrack Id="{tid}"><Name><EffectiveName Value="{name}"/></Name><Color Value="20"/>'
            f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
            f'<MidiOutputRouting><Target Value="MidiOut/None"/></MidiOutputRouting>{_mixer(base)}'
            f'<MainSequencer><ClipTimeable><ArrangerAutomation><Events><MidiClip Id="1" Time="0">'
            f'<CurrentStart Value="0"/><CurrentEnd Value="4"/><Loop><LoopStart Value="0"/><LoopEnd Value="4"/>'
            f'<StartRelative Value="0"/><LoopOn Value="false"/></Loop><Name Value="m"/><Disabled Value="false"/>'
            f'<Notes><KeyTracks><KeyTrack Id="0"><Notes><MidiNoteEvent Time="0" Duration="1" Velocity="100"/>'
            f'</Notes><MidiKey Value="60"/></KeyTrack></KeyTracks></Notes></MidiClip></Events></ArrangerAutomation>'
            f'</ClipTimeable></MainSequencer><DeviceChain><Devices/></DeviceChain></DeviceChain></MidiTrack>')


class NoClobber(unittest.TestCase):
    """Files that would share a name on a case-insensitive disk, or tracks whose names clean to the same text,
    each keep their own file; a grouped track Live sends to the Main track skips the group bus."""

    def test_names_and_direct_out(self):
        from hypnomix.project import als2ardour as X
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        (d / "a").mkdir()
        (d / "b").mkdir()
        sf.write(d / "a" / "Take.wav", np.full(SR, 0.1, np.float32), SR)
        sf.write(d / "b" / "take.wav", np.full(SR, 0.5, np.float32), SR)
        extra = (_audio_track(80, "A", _clip(81, 0, 2, d / "a" / "Take.wav"), 500, out="AudioOut/Main")
                 + _audio_track(82, "B", _clip(83, 0, 2, d / "b" / "take.wav"), 520, out="AudioOut/Main")
                 + _audio_track(84, "Direct", _clip(85, 0, 2, d / "a" / "Take.wav"), 540, group=50,
                                out="AudioOut/Main")
                 + _midi(90, "\u30d9\u30fc\u30b9", 560) + _midi(91, "\u30c9\u30e9\u30e0", 580))
        als = make_set(d, extra)
        out = d / "out" / "S"
        f, _, _ = X.convert(als, out, log=lambda *a: None)
        root = ET.parse(f).getroot()
        names = [s.get("name") for s in root.iter("Source")]
        self.assertEqual(len({n.lower() for n in names}), len(names))
        audio = out / "interchange" / "S" / "audiofiles"
        levels = sorted(round(float(np.abs(sf.read(audio / n)[0]).max()), 3) for n in names
                        if n.lower().startswith("take"))
        self.assertEqual(levels, [0.1, 0.5])
        midi = list((out / "interchange" / "S" / "midifiles").glob("*.mid"))
        self.assertEqual(len(midi), 3)
        rt = [r for r in root.iter("Route") if r.get("name") == "Direct"][0]
        outs = [c.get("other") for io in rt.findall("IO") if io.get("direction") == "Output"
                for c in io.iter("Connection")]
        self.assertEqual(outs, ["Master/audio_in 1", "Master/audio_in 2"])

    def test_bad_inputs_stop_with_a_message(self):
        from hypnomix.project import als2ardour as X
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        (d / "junk.als").write_bytes(b"not a set")
        (d / "afile").write_text("x", encoding="utf-8")
        with self.assertRaises(SystemExit):
            X.convert(d / "junk.als", d / "o" / "S")
        self.assertFalse((d / "o").exists())
        (d / "p").mkdir()
        (d / "p" / "plain.als").write_text('<?xml version="1.0"?><Ableton><LiveSet><Tracks/></LiveSet></Ableton>', encoding="utf-8")
        with self.assertRaises(SystemExit):
            X.convert(d / "p" / "plain.als", d / "afile")
        f, _, _ = X.convert(d / "p" / "plain.als", d / "o" / "S")
        self.assertTrue(f.exists())


# ---------------------------------------------------------------- the review's findings (converters)
def _edit_set(als, fn):
    """Rewrite a set's XML text (gzip) with `fn(text) -> text`."""
    with gzip.open(als, "rb") as f:
        xml = f.read().decode()
    out = fn(xml)
    assert out != xml, "the edit changed nothing"
    with gzip.open(als, "wb") as f:
        f.write(out.encode())


def _convert(als, out, sr=None):
    from hypnomix.project import als2ardour as X
    return X.convert(als, out, sr, log=lambda *a: None)


class DroppedFeaturesAreListed(unittest.TestCase):
    """Every Live setting that changes what you hear, and that the session does not carry, is named in the report."""

    @classmethod
    def setUpClass(cls):
        cls.td = Path(tempfile.mkdtemp())
        d = cls.td
        extra = (_audio_track(30, "Trans", _clip(21, 0, 4, d / "vox.wav").replace(
            "<SampleVolume", '<PitchCoarse Value="7"/><PitchFine Value="25"/><SampleVolume'), 600, out="AudioOut/Main")
            + _audio_track(31, "Repitch", _clip(22, 0, 8, d / "vox.wav", warped=True, markers=((0, 0), (4, 2.5)),
                                                le=8).replace('<IsWarped Value="true"/>',
                                                              '<IsWarped Value="true"/><WarpMode Value="3"/>'),
                           620, out="AudioOut/Main")
            + _audio_track(32, "Shaped", _clip(23, 0, 4, d / "vox.wav").replace(
                '<IsDefaultFadeIn', '<FadeInCurveSkew Value="0.4"/><CrossfadeInState Value="1"/><IsDefaultFadeIn'),
                           640, out="AudioOut/Main"))
        als = make_set(d, extra)
        _edit_set(als, lambda x: x.replace('<TrackGroupId Value="-1"/>', '<TrackGroupId Value="-1"/><TrackDelay>'
                                           '<Value Value="-35"/><IsValueSampleBased Value="false"/></TrackDelay>', 1)
                  .replace("</LiveSet>", '<Locators><Locators><Locator Id="0"><Time Value="16"/><Name Value="Verse"/>'
                           '</Locator><Locator Id="1"><Time Value="32"/><Name Value="Chorus"/></Locator></Locators>'
                           '</Locators></LiveSet>')
                  .replace('<TimeSignature><Manual Value="201"/></TimeSignature>', '<TimeSignature><Manual Value="201"/>'
                           '<AutomationTarget Id="301"/></TimeSignature>')
                  .replace('</Envelopes></AutomationEnvelopes><DeviceChain><Mixer><Volume><Manual Value="0.9"/>',
                           _env(3, 301, [(-63072000, 201), (32, 200)]) +
                           '</Envelopes></AutomationEnvelopes><DeviceChain><Mixer><Volume><Manual Value="0.9"/>')
                  .replace("<Notes><KeyTracks>", '<Envelopes><Envelopes><ClipEnvelope Id="0"><EnvelopeTarget>'
                           '<PointeeId Value="9"/></EnvelopeTarget></ClipEnvelope></Envelopes></Envelopes>'
                           "<Notes><KeyTracks>", 1)
                  .replace('<MidiNoteEvent Time="0" Duration="0.5"', '<MidiNoteEvent Probability="0.5" Time="0" '
                           'Duration="0.5"', 1))
        cls.f, cls.rep, cls.w = _convert(als, d / "Out")
        cls.text = cls.rep.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.td, ignore_errors=True)

    def test_clip_transpose(self):
        self.assertIn("Clip transpose / detune is NOT carried (1)", self.text)
        self.assertIn("Trans / c21", self.text)
        self.assertIn("+7 semitones, detune +25 cents", self.text)

    def test_repitch_clip(self):
        self.assertIn("Re-Pitch warp mode is NOT carried (1)", self.text)
        self.assertIn("Repitch / c22", self.text)
        self.assertIn("pitch moving +3.86 semitones", self.text)          # 12 * log2(1.25)

    def test_track_delay(self):
        self.assertIn("Track delay is NOT carried (1)", self.text)
        self.assertIn("-35 ms (earlier", self.text)

    def test_fade_shapes_and_crossfades(self):
        self.assertIn("Fade curve shapes and crossfades are approximated (2)", self.text)
        self.assertIn("Shaped / c23", self.text)

    def test_time_signature_changes(self):
        self.assertIn("Time-signature changes are NOT carried (1)", self.text)
        self.assertIn("3/4", self.text)
        self.assertIn("beat 32", self.text)

    def test_locators(self):
        self.assertIn("Locators are NOT carried (2)", self.text)
        self.assertIn("Verse (bar 5)", self.text)
        self.assertIn("Chorus (bar 9)", self.text)

    def test_midi_settings(self):
        self.assertIn("MIDI clip settings NOT carried (1)", self.text)
        self.assertIn("note probabilities below 100%", self.text)
        self.assertIn("1 controller envelope(s)", self.text)

    def test_the_command_line_says_so_too(self):
        import contextlib
        import io
        from hypnomix.project import als2ardour as X
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            X.main([str(self.td / "Song Project" / "Song.als"), str(self.td / "Out2")])
        out = buf.getvalue()
        for word in ("transposed clips", "Re-Pitch", "track delay", "time-signature changes", "locators"):
            self.assertIn(word, out)

    def test_what_is_carried_is_still_where_live_has_it(self):
        from hypnomix.project import ardour
        p = ardour.read(self.f)
        for name, start in (("Trans", 0.0), ("Shaped", 0.0)):
            c = p.track(name).clips[0]
            self.assertAlmostEqual(c.start, start, places=4)
            self.assertAlmostEqual(c.length, 4 * SPB, places=4)


class RampsAndMidi(unittest.TestCase):
    """A tempo ramp followed by a MIDI clip: the written tempo map is consistent, so beats and seconds agree."""

    def test_the_map_agrees_with_itself_and_with_live(self):
        from hypnomix.project import als2ardour as X
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        als = make_set(td)
        pts = [(-63072000, 100), (16, 100), (16, 140), (32, 140), (48, 70)]
        _edit_set(als, lambda x: x.replace(_env(2, 300, [(-63072000, BPM), (16, BPM), (16, 90.0)]), _env(2, 300, pts)))
        f, rep, w = _convert(als, td / "S")
        root = ET.parse(f).getroot()
        tp = [(float(t.get("npm")), int(t.get("sclock")), t.get("quarters")) for t in root.iter("Tempo")]
        self.assertGreater(len(tp), 40)                                  # the ramp is a run of steps, not one jump
        q = lambda s_: int(s_.split(":")[0]) + int(s_.split(":")[1]) / 1920
        # Ardour recomputes each point's time from its beat position and the tempo before it
        t_ard = 0.0
        for (v0, sc0, q0), (v1, sc1, q1) in zip(tp, tp[1:]):
            t_ard += (q(q1) - q(q0)) * 60.0 / v0
            self.assertAlmostEqual(sc1 / 282240000, t_ard, delta=2e-6)    # what is written is what Ardour computes
        live = X.Tempo(BPM, [(0, 100), (16, 100), (16, 140), (32, 140), (48, 70)])
        self.assertAlmostEqual(t_ard, live.seconds(q(tp[-1][2])), delta=2e-4)    # and Live's own seconds
        text = rep.read_text(encoding="utf-8")
        self.assertIn("Tempo ramps (bar 9 to bar 13 (140 to 70 BPM))", text)     # the bars are named
        err = float(text.split("up to ")[1].split(" ms")[0])
        self.assertLess(err, 1.0)
        # the bound the report states is the real worst case
        segs = live.segments()
        worst = max(abs(live.seconds(b0) + (x - b0) * 60 / v0 - live.seconds(x)) * 1000
                    for (b0, v0), nxt in zip(segs, segs[1:]) for x in (b0 + (nxt[0] - b0) * k / 16 for k in range(17)))
        self.assertLessEqual(worst, err + 0.01)

    def test_steps_stay_steps(self):
        from hypnomix.project import als2ardour as X
        self.assertEqual(X.Tempo(120, [(0, 120), (16, 120), (16, 90)]).segments(), [(0, 120), (16, 90)])
        segs = X.Tempo(100, [(0, 100), (4, 100), (4, 200)]).segments()
        self.assertEqual(segs, [(0, 100), (4, 200)])


class Hostile(unittest.TestCase):
    """Damaged or odd sets and files: a plain message, never a half-made session, never audio that is not audio."""

    def setUp(self):
        self.td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.td, ignore_errors=True)

    def _siblings(self, out):
        return sorted(x.name for x in Path(out).parent.iterdir()) if Path(out).parent.exists() else []   # (folders a failed run made are taken away again)

    def test_a_crash_leaves_nothing_behind_and_the_rerun_works(self):
        from unittest import mock
        from hypnomix.project import als2ardour as X
        als = make_set(self.td)
        out = self.td / "o" / "S"
        with mock.patch.object(X.Writer, "midi_regions", side_effect=TypeError("boom")):
            with self.assertRaises(SystemExit) as cm:
                X.convert(als, out, log=lambda *a: None)
        msg = str(cm.exception)
        self.assertIn("could not be converted", msg)
        self.assertIn("Keys", msg)                                       # it says where (the track being built)
        self.assertIn("run it again", msg)
        self.assertFalse(out.exists())
        self.assertEqual(self._siblings(out), [])                        # no hidden temporary folder either
        f, _, _ = X.convert(als, out, log=lambda *a: None)               # and the same folder can be used now
        self.assertTrue(f.exists())

    def test_ctrl_c_leaves_nothing_behind(self):
        from unittest import mock
        from hypnomix.project import als2ardour as X
        als = make_set(self.td)
        out = self.td / "o" / "S"
        with mock.patch.object(X.Writer, "midi_regions", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                X.convert(als, out, log=lambda *a: None)
        self.assertEqual(self._siblings(out), [])

    def test_a_folder_that_exists_empty_is_filled_in_place(self):
        als = make_set(self.td)
        out = self.td / "o" / "S"
        out.mkdir(parents=True)
        f, _, _ = _convert(als, out)
        self.assertTrue(f.exists())
        self.assertEqual(self._siblings(out), ["S"])

    def test_sample_rate_must_be_positive(self):
        from hypnomix.project import als2ardour as X
        als = make_set(self.td)
        for bad in (0, -48000):
            with self.assertRaises(SystemExit) as cm:
                X.main([str(als), str(self.td / "o" / "S"), "--sr", str(bad)])
            self.assertIn("positive", str(cm.exception))
        self.assertFalse((self.td / "o").exists())

    def test_clip_without_an_end_is_left_out_with_a_note(self):
        als = make_set(self.td)
        import re
        _edit_set(als, lambda x: re.sub(r'<CurrentEnd Value="[^"]*"/>', "", x, count=1))
        f, rep, w = _convert(als, self.td / "S")
        self.assertIn("no readable start or end", rep.read_text(encoding="utf-8"))

    def test_not_a_number_is_never_written(self):
        als = make_set(self.td)
        _edit_set(als, lambda x: x.replace('<SampleVolume Value="0.5"/>', '<SampleVolume Value="nan"/>', 1))
        f, _, _ = _convert(als, self.td / "S")
        txt = f.read_text(encoding="utf-8")
        self.assertNotIn("nan", txt.lower().replace("name", "").replace("nano", ""))
        self.assertNotIn("inf", txt.lower().replace("info", "").replace("inform", ""))

    def test_a_plain_xml_set_over_the_size_cap_is_refused(self):
        from unittest import mock
        from hypnomix.core import gz
        from hypnomix.project import als2ardour as X
        p = self.td / "big.als"
        p.write_text('<?xml version="1.0"?><Ableton><LiveSet><Tracks/></LiveSet></Ableton>' + " " * 5000, encoding="utf-8")
        with mock.patch.object(gz, "CAP", 1000):
            with self.assertRaises(SystemExit) as cm:
                X.load_xml(p)
        self.assertIn("not a readable Live set", str(cm.exception))
        self.assertIn("larger", str(cm.exception))
        self.assertEqual(X.load_xml(p).tag, "Ableton")                    # under the real cap it opens

    def test_a_set_from_a_newer_live_warns_and_converts(self):
        import contextlib
        import io
        from hypnomix.session import liveversion as LV
        als = make_set(self.td)
        _edit_set(als, lambda x: x.replace('Creator="Ableton Live 12.4"', 'Creator="Ableton Live 99.1"')
                  .replace('MinorVersion="12.0_12402"', 'MinorVersion="99.0_1"'))
        LV._warned.clear()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            f, rep, w = _convert(als, self.td / "S")
        self.assertIn("Live 99.1", err.getvalue())
        self.assertTrue(f.exists())
        self.assertIn("saved by Live 99.1", rep.read_text(encoding="utf-8"))

    def test_a_text_file_with_a_raw_audio_name_is_not_copied(self):
        secret = self.td / "secret"
        secret.mkdir()
        (secret / "hist.sw").write_text("password=hunter2 api_key=abc123 ssh-rsa AAAAB3Nza\n" * 400, encoding="utf-8")
        als = make_set(self.td, _audio_track(40, "Sneaky", _clip(41, 0, 2, secret / "hist.sw"), 700,
                                             out="AudioOut/Main"))
        f, rep, w = _convert(als, self.td / "S", 44100)
        audio = self.td / "S" / "interchange" / "S" / "audiofiles"
        self.assertNotIn("hist.wav", [x.name for x in audio.iterdir()])
        self.assertEqual([x for x in audio.iterdir() if b"hunter2" in x.read_bytes()[:200000]
                          or b"password" in x.read_bytes()], [])
        self.assertIn("hist.sw", rep.read_text(encoding="utf-8"))                          # listed as unreadable
        self.assertIn("not an audio file", rep.read_text(encoding="utf-8"))

    def test_container_check_goes_by_the_contents(self):
        from hypnomix.project import als2ardour as X
        p = self.td / "t"
        for name, data, want in (("a.wav", b"RIFF\x00\x00\x00\x00WAVEfmt ", "wav"), ("b.bin", b"fLaC\x00\x00", "flac"),
                                 ("c.mp3", b"ID3\x03\x00", "mp3"), ("d.m4a", b"\x00\x00\x00\x20ftypM4A ", "m4a"),
                                 ("e.mp3", b"\xff\xfb\x90\x00" + b"\x00" * 12, "mp3"),
                                 ("f.mp3", b"\xff\xfe\x00\x00" + b"\x00" * 12, None),       # a UTF-16 text BOM
                                 ("g.sw", b"password=hunter2", None), ("h.wav", b"not really a wav file", None),
                                 ("i.raw", b"\x00" * 64, None), ("j.txt", b"", None)):
            p.write_bytes(data)
            q = self.td / name
            q.write_bytes(data)
            self.assertEqual(X.audio_container(q), want, name)
        self.assertIsNone(X.audio_container(self.td / "missing.wav"))
        self.assertIsNone(X.audio_container("/dev/null"))

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_real_compressed_file_still_comes_across(self):
        import subprocess
        t = np.arange(SR * 2) / SR
        sf.write(self.td / "tone.wav", (0.3 * np.sin(2 * np.pi * 330 * t)).astype(np.float32), SR)
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(self.td / "tone.wav"), "-c:a", "aac",
                            str(self.td / "tone.m4a")], capture_output=True)
        if r.returncode:
            self.skipTest("this ffmpeg has no aac encoder")
        als = make_set(self.td, _audio_track(50, "Comp", _clip(51, 0, 4, self.td / "tone.m4a"), 720, out="AudioOut/Main"))
        f, rep, w = _convert(als, self.td / "S")
        self.assertIn("tone.wav", [x.name for x in (self.td / "S" / "interchange" / "S" / "audiofiles").iterdir()])

    def test_samples_outside_the_project_folder_are_listed(self):
        als = make_set(self.td)                       # make_set keeps its audio next to the project folder, not in it
        f, rep, w = _convert(als, self.td / "S")
        text = rep.read_text(encoding="utf-8")
        self.assertIn("Samples from outside the Live project folder", text)
        self.assertIn("vox.wav", text)
        inside = self.td / "Song Project" / "Samples"
        inside.mkdir(parents=True)
        shutil.copy(self.td / "vox.wav", inside / "inner.wav")
        als2 = self.td / "Song Project" / "Song.als"
        _edit_set(als2, lambda x: x.replace(str(self.td / "vox.wav"), str(inside / "inner.wav")).replace(
            str(self.td / "gtr.wav"), str(inside / "inner.wav")).replace(str(self.td / "slow.wav"), str(inside / "inner.wav")))
        f, rep, w = _convert(als2, self.td / "S2")
        self.assertNotIn("Samples from outside the Live project folder", rep.read_text(encoding="utf-8"))

    def test_long_names_are_cut(self):
        long_ = "a" * 200
        sf.write(self.td / f"{long_}.wav", np.full(SR, 0.2, np.float32), SR)
        names = ["\u30d9" * 150, "B" * 300]
        extra = (_audio_track(60, long_, _clip(61, 0, 2, self.td / f"{long_}.wav"), 740, out="AudioOut/Main")
                 + _midi(62, names[0], 760) + _midi(63, names[1], 780))
        als = make_set(self.td, extra)
        f, rep, w = _convert(als, self.td / "S")
        root = ET.parse(f).getroot()
        for r in root.iter("Route"):
            self.assertLessEqual(len(r.get("name")), 80)
        for sub_ in ("audiofiles", "midifiles"):
            for x in (self.td / "S" / "interchange" / "S" / sub_).iterdir():
                self.assertLessEqual(len(x.name.encode()), 140, x.name)
        self.assertIn("(here: ", rep.read_text(encoding="utf-8"))                              # the full Live name stays in the report

    def test_memory_stays_small_for_a_long_file(self):
        import tracemalloc
        n = SR * 40
        y = np.clip(0.2 * np.random.default_rng(1).standard_normal((n, 2)), -0.99, 0.99).astype(np.float32)
        sf.write(self.td / "long.wav", y, SR, subtype="PCM_16")               # 40 s stereo
        sf.write(self.td / "long44.wav", y[: 44100 * 40], 44100, subtype="PCM_16")
        for fn, ceiling in (("long.wav", 12e6), ("long44.wav", 60e6)):
            als = make_set(self.td, _audio_track(
                70, "Long", _clip(71, 0, 80, self.td / fn), 800, out="AudioOut/Main"))
            tracemalloc.start()
            try:
                _convert(als, self.td / ("o_" + fn))
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            self.assertLess(peak, ceiling, f"{fn}: peak {peak / 1e6:.0f} MB")
            shutil.rmtree(als.parent)
        # the copy is still sample for sample
        got, sr_ = sf.read(self.td / "o_long.wav" / "interchange" / "o_long.wav" / "audiofiles" / "long%L.wav", dtype="float32")
        np.testing.assert_allclose(got, y[:, 0], atol=1.5e-4)


class MoreDroppedFeatures(unittest.TestCase):
    """Split stereo pan, grooves and the crossfader's A / B side change what you hear and are not carried: listed."""

    @staticmethod
    def _make(td, groove_amount=100):
        als = make_set(td)
        _edit_set(als, lambda x: x
                  .replace('<SoloSink Value="false"/><Sends><TrackSendHolder', '<SoloSink Value="false"/><PanMode Value="1"/>'
                           '<SplitStereoPanL><Manual Value="-0.5"/></SplitStereoPanL><SplitStereoPanR><Manual Value="0.75"/>'
                           '</SplitStereoPanR><CrossFadeState><Manual Value="2"/></CrossFadeState><Sends><TrackSendHolder', 1)
                  .replace('<Name Value="c1"/>', '<Name Value="c1"/><GrooveSettings><GrooveId Value="4"/></GrooveSettings>', 1)
                  .replace('<Name Value="riff"/>', '<Name Value="riff"/><GrooveSettings><GrooveId Value="4"/></GrooveSettings>', 1)
                  .replace("<Tracks>", '<GroovePool><Grooves><Groove Id="4"><Name Value="Swing 16ths 66"/>'
                           '<TimingAmount Value="100"/></Groove></Grooves></GroovePool><Tracks>', 1)
                  .replace('<TimeSignature><Manual Value="201"/></TimeSignature></Mixer>', '<TimeSignature><Manual Value="201"/>'
                           f'</TimeSignature><GlobalGrooveAmount><Manual Value="{groove_amount}"/></GlobalGrooveAmount>'
                           '<CrossFade><Manual Value="0.5"/></CrossFade></Mixer>'))
        return als

    def setUp(self):
        self.td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.td, ignore_errors=True)

    def test_all_three_are_in_the_report_and_on_the_command_line(self):
        import contextlib
        import io
        from hypnomix.project import als2ardour as X
        als = self._make(self.td)
        f, rep, w = _convert(als, self.td / "Out")
        text = rep.read_text(encoding="utf-8")
        self.assertIn("Split stereo pan is NOT carried (1)", text)
        self.assertIn("Lead: left channel panned -0.50, right channel +0.75", text)
        self.assertIn("Grooves are NOT carried (2)", text)
        self.assertIn("Lead / c1", text)
        self.assertIn("Keys / MIDI clip 1: groove 'Swing 16ths 66'", text)
        self.assertIn("Crossfader A/B assignments are NOT carried (1)", text)
        self.assertIn("assigned to crossfader side B", text)
        self.assertIn("+0.50", text)                                   # where the crossfader sits in this set
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            X.main([str(als), str(self.td / "Out2")])
        for word in ("split stereo pan", "with a groove", "crossfader"):
            self.assertIn(word, buf.getvalue())

    def test_a_groove_the_set_does_not_play_is_not_listed(self):
        _, rep, _ = _convert(self._make(self.td, groove_amount=0), self.td / "Out")      # the global groove amount is 0
        text = rep.read_text(encoding="utf-8")
        self.assertNotIn("Grooves are NOT carried", text)
        self.assertIn("Split stereo pan is NOT carried", text)


class AdtsAndOutdir(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.td, ignore_errors=True)

    def test_a_raw_aac_stream_is_audio_but_the_same_bytes_named_mp3_are_not(self):
        from hypnomix.project import als2ardour as X
        head = b"\xff\xf1\x50\x80\x00\x1f\xfc" + b"\x00" * 9               # ADTS: sync, layer 00, 44.1 kHz
        for name, want in (("a.aac", "aac"), ("b.mp3", None), ("c.txt", None)):
            (self.td / name).write_bytes(head)
            self.assertEqual(X.audio_container(self.td / name), want, name)
        (self.td / "d.aac").write_bytes(b"\xff\xf1\x3c\x80" + b"\x00" * 12)       # sample-rate index 15 does not exist
        self.assertIsNone(X.audio_container(self.td / "d.aac"))

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_an_ffmpeg_made_aac_file_is_recognised(self):
        import subprocess
        t = np.arange(SR * 2) / SR
        sf.write(self.td / "tone.wav", (0.3 * np.sin(2 * np.pi * 330 * t)).astype(np.float32), SR)
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(self.td / "tone.wav"), "-c:a", "aac",
                            "-f", "adts", str(self.td / "tone.aac")], capture_output=True)
        if r.returncode:
            self.skipTest("this ffmpeg has no aac encoder")
        from hypnomix.project import als2ardour as X
        self.assertEqual(X.audio_container(self.td / "tone.aac"), "aac")

    def test_the_current_empty_folder_stays_the_same_folder(self):
        import os
        als = make_set(self.td)
        out = self.td / "Here"
        out.mkdir()
        before = os.stat(out).st_ino
        cwd = os.getcwd()
        os.chdir(out)
        try:
            f, _, _ = _convert(als, ".")
            self.assertEqual(os.getcwd(), str(out.resolve()))            # the shell is not left in a dead folder
            self.assertTrue((Path(".") / "IMPORT-REPORT.md").exists())
        finally:
            os.chdir(cwd)
        self.assertEqual(os.stat(out).st_ino, before)
        self.assertEqual(sorted(x.name for x in out.iterdir() if x.name.startswith(".")), [])   # no temporary folder left

    @_isolate.POSIX_MODES
    def test_an_empty_folder_in_a_read_only_parent_still_works(self):
        import os
        if os.geteuid() == 0:
            self.skipTest("root can write anywhere")
        als = make_set(self.td)
        ro = self.td / "ro"
        (ro / "Sess").mkdir(parents=True)
        os.chmod(ro, 0o555)
        try:
            f, _, _ = _convert(als, ro / "Sess")
            self.assertTrue(f.exists())
        finally:
            os.chmod(ro, 0o755)

    @_isolate.POSIX_MODES
    def test_a_new_folder_in_a_read_only_parent_is_one_sentence(self):
        import os
        if os.geteuid() == 0:
            self.skipTest("root can write anywhere")
        als = make_set(self.td)
        ro = self.td / "ro"
        ro.mkdir()
        os.chmod(ro, 0o555)
        try:
            with self.assertRaises(SystemExit) as cm:
                _convert(als, ro / "Sess")
        finally:
            os.chmod(ro, 0o755)
        self.assertIn("cannot be created here", str(cm.exception))

    def test_a_new_folder_under_a_file_is_one_sentence_too(self):
        """The same sentence where no permission bits exist (Windows) and for root: the parent is a file, not a folder."""
        als = make_set(self.td)
        blocker = self.td / "ro"
        blocker.write_text("x", encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            _convert(als, blocker / "Sess")
        self.assertIn("cannot be created here", str(cm.exception))

    def test_a_failed_run_takes_the_parent_folders_it_made_away_again(self):
        from unittest import mock
        from hypnomix.project import als2ardour as X
        als = make_set(self.td)
        out = self.td / "nope" / "deeper" / "Sess"
        with mock.patch.object(X.Writer, "midi_regions", side_effect=TypeError("boom")):
            with self.assertRaises(SystemExit):
                X.convert(als, out, log=lambda *a: None)
        self.assertFalse((self.td / "nope").exists())
        self.assertFalse(any(x.name in ("nope", ".Sess.tmp") for x in self.td.iterdir()))

    def test_a_failed_run_into_an_empty_folder_leaves_it_empty(self):
        from unittest import mock
        from hypnomix.project import als2ardour as X
        als = make_set(self.td)
        out = self.td / "Sess"
        out.mkdir()
        with mock.patch.object(X.Writer, "midi_regions", side_effect=TypeError("boom")):
            with self.assertRaises(SystemExit) as cm:
                X.convert(als, out, log=lambda *a: None)
        self.assertEqual(list(out.iterdir()), [])
        self.assertIn("is as it was", str(cm.exception))


class Meters(unittest.TestCase):
    def test_six_eight_and_three_four(self):
        for value, num, den, bbt in ((302, "6", "8", "6|3|0"), (200, "3", "4", "6|2|0")):
            td = Path(tempfile.mkdtemp())
            self.addCleanup(shutil.rmtree, td, ignore_errors=True)
            als = make_set(td)
            _edit_set(als, lambda x: x.replace('<TimeSignature><Manual Value="201"/>', f'<TimeSignature><Manual Value="{value}"/>'))
            f, rep, w = _convert(als, td / "S")
            root = ET.parse(f).getroot()
            m = root.find(".//Meter")
            self.assertEqual((m.get("divisions-per-bar"), m.get("note-value")), (num, den))
            self.assertEqual([t.get("bbt") for t in root.iter("Tempo")][1], bbt)         # the step at beat 16
            self.assertIn(f"{num}/{den}", rep.read_text(encoding="utf-8"))


class WarpMaps(unittest.TestCase):
    def test_four_marker_bent_warp_and_guard_anchors(self):
        from hypnomix.project import ardour, als2ardour as X
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        # 4-marker bent warp starting at source 1.0 s (so both before and after guard anchors fit in 8 s vox.wav)
        markers = ((0, 1.0), (2, 1.9), (4, 3.1), (6, 4.0))
        bent4 = _audio_track(16, "Bent4", _clip(9, 0, 6, td / "vox.wav", warped=True, markers=markers, le=6),
                             270, out="AudioOut/Main")
        als = make_set(td, extra=bent4)
        f, rep, w = X.convert(als, td / "S", log=lambda *a: None)
        p = ardour.read(f)
        c = p.track("Bent4").clips[0]
        self.assertIsNotNone(c.take.warp_map)
        self.assertEqual(len(c.take.warp_map), 6)  # 4 markers + 2 guard anchors
        # inner 4 anchors match markers in source frames
        inner = c.take.warp_map[1:-1]
        self.assertEqual([s for _, s in inner], [int(round(sec * SR)) for _, sec in markers])
        # guard anchors outside the clip at speed 1
        self.assertLess(c.take.warp_map[0][1], inner[0][1])
        self.assertGreater(c.take.warp_map[-1][1], inner[-1][1])
        self.assertEqual(inner[0][0] - c.take.warp_map[0][0], inner[0][1] - c.take.warp_map[0][1])
        self.assertEqual(c.take.warp_map[-1][0] - inner[-1][0], c.take.warp_map[-1][1] - inner[-1][1])
        # straight-line warped clip (Gtr) has no WarpMap
        self.assertIsNone(p.track("Gtr _ DI").clips[0].take.warp_map)

    def test_warp_map_points_at_original_sources_not_stretched_copy(self):
        import xml.etree.ElementTree as ET
        from hypnomix.project import als2ardour as X
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        markers = ((0, 1.0), (2, 1.9), (4, 3.1), (6, 4.0))
        bent4 = _audio_track(16, "Bent4", _clip(9, 0, 6, td / "vox.wav", warped=True, markers=markers, le=6),
                             270, out="AudioOut/Main")
        f, rep, w = X.convert(make_set(td, extra=bent4), td / "S", log=lambda *a: None)
        root = ET.parse(f).getroot()
        names = {s.get("id"): s.get("name") for s in root.iter("Source")}
        for wm in root.iter("WarpMap"):
            for sid in wm.get("original-sources").split():
                self.assertNotIn("(x", names[sid])
        self.assertTrue(list(root.iter("WarpMap")))

    @unittest.skipUnless(shutil.which("rubberband"), _isolate.NO_RUBBERBAND)
    def test_stretched_bent_clip_anchors_land_on_the_markers(self):
        """A bent clip whose straight line is not speed 1 plays a stretched copy: its map still points at the
        original file, and each anchor sits where the marker is (timeline = position + natural - start)."""
        import xml.etree.ElementTree as ET
        from hypnomix.project import ardour, als2ardour as X
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        markers = ((0, 1.0), (2, 2.0), (4, 3.5), (6, 4.5))          # 3 s of timeline over 3.5 s of source
        bent = _audio_track(16, "Bent4", _clip(9, 0, 6, td / "vox.wav", warped=True, markers=markers, le=6),
                            270, out="AudioOut/Main")
        f, rep, w = X.convert(make_set(td, extra=bent), td / "S", log=lambda *a: None)
        c = ardour.read(f).track("Bent4").clips[0]
        self.assertIn("(x1.1667)", Path(c.take.path).name)          # plays the straight-line stretched copy
        inner = c.take.warp_map[1:-1]
        self.assertEqual([s for _, s in inner], [int(round(sec * SR)) for _, sec in markers])
        for (nat, _), (beat, _) in zip(inner, markers):
            self.assertAlmostEqual(c.start + nat / SR - c.take.offset, c.start + beat * 0.5, delta=2.0 / SR)
        root = ET.parse(f).getroot()
        names = {s.get("id"): s.get("name") for s in root.iter("Source")}
        wms = list(root.iter("WarpMap"))
        self.assertTrue(wms)
        for wm in wms:
            for sid in wm.get("original-sources").split():
                self.assertNotIn("(x", names[sid])

    def test_out_of_range_and_backwards_fall_back_with_report_line(self):
        from hypnomix.project import ardour, als2ardour as X
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        # 1 beat = 0.5 s at 120 BPM; source advances 2.55 s in 0.5 s -> 5.1x (outside 0.25x..4x)
        fast_seg = _audio_track(17, "TooFast", _clip(10, 0, 4, td / "vox.wav", warped=True,
                                                     markers=((0, 0.0), (1, 2.55), (4, 4.0)), le=4),
                                280, out="AudioOut/Main")
        back_seg = _audio_track(18, "Backwards", _clip(11, 0, 4, td / "vox.wav", warped=True,
                                                       markers=((0, 1.0), (2, 2.0), (4, 1.5)), le=4),
                                290, out="AudioOut/Main")
        als = make_set(td, extra=fast_seg + back_seg)
        f, rep, w = X.convert(als, td / "S", log=lambda *a: None)
        p = ardour.read(f)
        self.assertIsNone(p.track("TooFast").clips[0].take.warp_map)
        self.assertIsNone(p.track("Backwards").clips[0].take.warp_map)
        txt = rep.read_text(encoding="utf-8")
        self.assertIn("warp map not carried: segment at x5.1 is outside 0.25x..4x", txt)
        self.assertIn("warp map not carried: markers run backwards", txt)


class MidiEffectsAndInstrumentRacks(unittest.TestCase):
    def test_midi_pitcher_and_velocity_and_instrument_rack_fx(self):
        from hypnomix import project
        from hypnomix.project import als2ardour as A
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        pitch_xml = (
            '<MidiPitcher Id="10"><On><Manual Value="true"/></On>'
            '<Pitch><Manual Value="13"/></Pitch><Lowest><Manual Value="0"/></Lowest><Range><Manual Value="127"/></Range>'
            '</MidiPitcher>'
        )
        vel_xml = (
            '<MidiVelocity Id="11"><On><Manual Value="true"/></On>'
            '<Drive><Manual Value="0"/></Drive><Compand><Manual Value="0"/></Compand>'
            '<Mode><Manual Value="2"/></Mode><Operation><Manual Value="2"/></Operation>'
            '<MinOut><Manual Value="40"/></MinOut><MaxOut><Manual Value="88"/></MaxOut>'
            '<Lowest><Manual Value="1"/></Lowest><Range><Manual Value="127"/></Range></MidiVelocity>'
        )
        rack_inst = (
            '<InstrumentGroupDevice Id="12"><On><Manual Value="true"/></On><UserName Value="Synth Rack"/>'
            '<ChainSelector><Manual Value="0"/></ChainSelector><Branches><InstrumentBranch>'
            '<MixerDevice><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="1"/></Volume></MixerDevice>'
            '<DeviceChain><MidiToAudioDeviceChain><Devices>'
            '<Drift Id="13"><On><Manual Value="true"/></On></Drift>'
            '<Eq8 Id="14"><On><Manual Value="true"/></On><Mode Value="0"/><GlobalGain><Manual Value="0"/></GlobalGain>'
            '<Scale><Manual Value="1"/></Scale><Bands.0><ParameterA><IsOn><Manual Value="true"/></IsOn>'
            '<Mode><Manual Value="1"/></Mode><Freq><Manual Value="100"/></Freq><Gain><Manual Value="0"/></Gain><Q><Manual Value="0.71"/></Q>'
            '</ParameterA></Bands.0></Eq8>'
            '</Devices></MidiToAudioDeviceChain></DeviceChain></InstrumentBranch></Branches></InstrumentGroupDevice>'
        )
        notes = "".join(f'<MidiNoteEvent Time="{b}" Duration="0.5" Velocity="100" OffVelocity="0" NoteId="{i}"/>'
                        for i, b in enumerate((0, 1)))
        midi = (f'<MidiTrack Id="95"><Name><EffectiveName Value="Synth Lead"/></Name><Color Value="20"/>'
                f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
                f'<MidiOutputRouting><Target Value="MidiOut/None"/></MidiOutputRouting>{_mixer(900)}'
                f'<MainSequencer><ClipTimeable><ArrangerAutomation><Events><MidiClip Id="91" Time="0">'
                f'<CurrentStart Value="0"/><CurrentEnd Value="4"/><Loop><LoopStart Value="0"/><LoopEnd Value="4"/>'
                f'<StartRelative Value="0"/><LoopOn Value="false"/></Loop><Name Value="m"/><Disabled Value="false"/>'
                f'<Notes><KeyTracks><KeyTrack Id="0"><Notes>{notes}</Notes><MidiKey Value="60"/></KeyTrack></KeyTracks>'
                f'</Notes></MidiClip></Events></ArrangerAutomation></ClipTimeable></MainSequencer>'
                f'<DeviceChain><Devices>{pitch_xml}{vel_xml}{rack_inst}</Devices></DeviceChain></DeviceChain></MidiTrack>')
        als = make_set(td, extra=midi)
        f, rep, _ = A.convert(als, td / "S", log=lambda *a: None)
        mid = next((td / "S" / "interchange" / "S" / "midifiles").glob("Synth Lead*.mid"))
        self.assertEqual(smf_notes(mid), [(0, 73), (1920, 73)])
        # Fixed velocity 88 written to MIDI bytes
        raw = mid.read_bytes()
        self.assertIn(bytes([0x90, 73, 88]), raw)
        rep_txt = rep.read_text(encoding="utf-8")
        self.assertIn("Pitch (+13 semitones) -> applied to MIDI notes", rep_txt)
        p = project.load(f)
        t = p.track("Synth Lead")
        self.assertIn("ACE EQ", [d.name for d in t.devices])


def _smf_all_note_events(path):
    """Return `[(tick, kind, ch, pitch, vel)]` (`kind` in `('on', 'off')`) for a type-0 SMF."""
    b = Path(path).read_bytes()
    assert b[:4] == b"MThd" and b[14:18] == b"MTrk"
    i, end, tick, out = 22, 22 + int.from_bytes(b[18:22], "big"), 0, []
    while i < end:
        d = 0
        while True:
            d = (d << 7) | (b[i] & 0x7F)
            i += 1
            if not b[i - 1] & 0x80:
                break
        tick += d
        st = b[i]
        if st == 0xFF:
            ln = 0
            j = i + 2
            while True:
                ln = (ln << 7) | (b[j] & 0x7F)
                j += 1
                if not b[j - 1] & 0x80:
                    break
            i = j + ln
            continue
        hi = st & 0xF0
        ch = st & 0x0F
        if hi == 0x90:
            pitch, vel = b[i + 1], b[i + 2]
            out.append((tick, "on" if vel > 0 else "off", ch, pitch, vel))
            i += 3
        elif hi == 0x80:
            out.append((tick, "off", ch, b[i + 1], b[i + 2]))
            i += 3
        elif hi in (0xC0, 0xD0):
            i += 2
        else:
            i += 3
    return out


class LoopedMidiAndOverlapProtection(unittest.TestCase):
    def test_looped_mpe_bass_note_clamped_before_loop_wrap_without_cutout(self):
        from hypnomix.project import als2ardour as X
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)

        mpe_clip = (
            '<MidiClip Id="5" Time="96"><CurrentStart Value="96"/><CurrentEnd Value="224"/>'
            '<Loop><LoopStart Value="4"/><LoopEnd Value="20"/><StartRelative Value="0"/><LoopOn Value="true"/></Loop>'
            '<Name Value="Bass Loop"/><Disabled Value="false"/>'
            '<Notes><KeyTracks><KeyTrack Id="0"><Notes>'
            '<MidiNoteEvent Time="4.016" Duration="16.046" Velocity="108" OffVelocity="64" NoteId="1"/>'
            '</Notes><MidiKey Value="41"/></KeyTrack></KeyTracks>'
            '<PerNoteEventStore><EventLists>'
            '<PerNoteEventList Id="0" NoteId="1" CC="-2"><Events>'
            '<PerNoteEvent TimeOffset="0" Value="0"/><PerNoteEvent TimeOffset="8" Value="512"/>'
            '</Events></PerNoteEventList>'
            '<PerNoteEventList Id="1" NoteId="1" CC="-1"><Events>'
            '<PerNoteEvent TimeOffset="0" Value="40"/><PerNoteEvent TimeOffset="12" Value="90"/>'
            '</Events></PerNoteEventList>'
            '</EventLists></PerNoteEventStore></Notes></MidiClip>'
        )
        c_el = ET.fromstring(mpe_clip)
        notes = X.midi_notes(c_el, ids=True)
        self.assertEqual(len(notes), 8)  # 128 beats / 16-beat loop = 8 passes
        for pass_idx in range(len(notes)):
            b_start, dur, key, _vel, _nid = notes[pass_idx]
            self.assertEqual(key, 41)
            self.assertAlmostEqual(b_start, pass_idx * 16.0 + 0.016, places=5)
            # Clamped inside loop boundary [4..20] -> 15.9839 beats, never overhanging 16.016!
            self.assertLess(b_start + dur, (pass_idx + 1) * 16.0)
            if pass_idx + 1 < len(notes):
                self.assertLess(b_start + dur, notes[pass_idx + 1][0])

        midi_tr = (
            f'<MidiTrack Id="77"><Name><EffectiveName Value="MPE Sub Bass"/></Name><Color Value="20"/>'
            f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
            f'<MidiOutputRouting><Target Value="MidiOut/None"/></MidiOutputRouting>{_mixer(770)}'
            f'<MainSequencer><ClipTimeable><ArrangerAutomation><Events>{mpe_clip}</Events></ArrangerAutomation>'
            f'</ClipTimeable></MainSequencer><DeviceChain><Devices><Drift Id="1"><On><Manual Value="true"/></On></Drift>'
            f'</Devices></DeviceChain></DeviceChain></MidiTrack>'
        )
        als = make_set(td, extra=midi_tr)
        X.convert(als, td / "S", log=lambda *a: None)
        mpe_mid = next(
            p for p in (td / "S" / "interchange" / "S" / "midifiles").glob("MPE Sub Bass*.mid")
            if "(simple)" not in p.name
        )
        evs = [e for e in _smf_all_note_events(mpe_mid) if e[3] == 41]
        self.assertEqual(len(evs), 16)  # 8 NoteOn + 8 NoteOff
        # Strictly alternating on -> off -> on -> off across all 8 loop passes (zero overlap cutout)
        self.assertEqual([e[1] for e in evs], ["on", "off"] * 8)
        for k in range(7):
            off_tick = evs[2 * k + 1][0]
            next_on_tick = evs[2 * (k + 1)][0]
            self.assertLess(off_tick, next_on_tick)

    def test_early_human_note_clamped_at_pass_zero_not_dropped(self):
        from hypnomix.project import als2ardour as X
        clip_xml = (
            '<MidiClip Id="1" Time="0"><CurrentStart Value="0"/><CurrentEnd Value="32"/>'
            '<Loop><LoopStart Value="4"/><LoopEnd Value="20"/><StartRelative Value="0"/><LoopOn Value="true"/></Loop>'
            '<Notes><KeyTracks><KeyTrack Id="0"><Notes>'
            '<MidiNoteEvent Time="3.95" Duration="2.0" Velocity="100" NoteId="1"/>'
            '<MidiNoteEvent Time="3.50" Duration="1.0" Velocity="90" NoteId="2"/>'
            '</Notes><MidiKey Value="48"/></KeyTrack></KeyTracks></Notes></MidiClip>'
        )
        notes = X.midi_notes(ET.fromstring(clip_xml))
        # Pass 0 clamps the 3.95 note (0.05 beats early) to start=0.0, dur=1.95; 3.50 (0.5 beats early) is ignored
        self.assertEqual(len(notes), 1)
        self.assertAlmostEqual(notes[0][0], 0.0, places=6)
        self.assertAlmostEqual(notes[0][1], 1.95, places=6)
        self.assertEqual(notes[0][2], 48)

    def test_write_smf_tracks_active_notes_and_suppresses_stale_noteoff(self):
        from hypnomix.project import als2ardour as X
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        mid = td / "overlap.mid"
        X.write_smf(
            mid,
            [
                (0.0, 2.0, 41, 100),   # would end at 3840, overlapped by note at 1.0 (tick 1920)
                (1.0, 1.5, 41, 110),   # ends at 2.5 (tick 4800)
                (4.0, 0.5, 60, 80),    # 3 stacked notes at exact same tick 7680
                (4.0, 1.0, 60, 95),
                (4.0, 1.5, 60, 115),
            ],
            length_beats=8.0,
        )
        evs = _smf_all_note_events(mid)
        p41 = [(t, kind) for t, kind, _ch, pitch, _v in evs if pitch == 41]
        self.assertEqual(p41, [(0, "on"), (1919, "off"), (1920, "on"), (4800, "off")])
        # Verify active count per (ch, pitch) is always 0 or 1 across every event
        active = {}
        for _t, kind, ch, pitch, _v in evs:
            cur = active.get((ch, pitch), 0)
            if kind == "on":
                self.assertEqual(cur, 0)
                active[(ch, pitch)] = 1
            else:
                self.assertEqual(cur, 1)
                active[(ch, pitch)] = 0
        self.assertTrue(all(v == 0 for v in active.values()))


class DrumSamplerParityAndDryMidiStems(unittest.TestCase):
    def test_real_drum_samples_faithful_sfz_opcodes_and_unmuted_midi_with_muted_dry_stem(self):
        from unittest import mock
        from hypnomix.project import ardour, drum_kit, als2ardour as X
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)

        t = np.arange(int(SR * 0.25)) / SR
        kick_wav = td / "real_kick.wav"
        hat_c_wav = td / "real_hat_c.wav"
        hat_o_wav = td / "real_hat_o.wav"
        sf.write(kick_wav, np.stack([0.6 * np.sin(2 * np.pi * 65 * t), 0.6 * np.sin(2 * np.pi * 65 * t)], axis=1).astype(np.float32), SR)
        sf.write(hat_c_wav, np.stack([0.3 * np.sin(2 * np.pi * 6000 * t), 0.3 * np.sin(2 * np.pi * 6000 * t)], axis=1).astype(np.float32), SR)
        sf.write(hat_o_wav, np.stack([0.35 * np.sin(2 * np.pi * 5200 * t), 0.35 * np.sin(2 * np.pi * 5200 * t)], axis=1).astype(np.float32), SR)

        drum_xml = (
            f'<MidiTrack Id="81"><Name><EffectiveName Value="Acoustic Kit"/></Name><Color Value="12"/>'
            f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
            f'<MidiOutputRouting><Target Value="MidiOut/None"/></MidiOutputRouting>{_mixer(810)}'
            f'<MainSequencer><ClipTimeable><ArrangerAutomation><Events>'
            f'<MidiClip Id="811" Time="0"><CurrentStart Value="0"/><CurrentEnd Value="4"/>'
            f'<Loop><LoopStart Value="0"/><LoopEnd Value="4"/><StartRelative Value="0"/><LoopOn Value="false"/></Loop>'
            f'<Name Value="Beat"/><Disabled Value="false"/><Notes><KeyTracks>'
            f'<KeyTrack Id="0"><Notes><MidiNoteEvent Time="0" Duration="0.5" Velocity="110" NoteId="1"/></Notes><MidiKey Value="36"/></KeyTrack>'
            f'<KeyTrack Id="1"><Notes><MidiNoteEvent Time="1" Duration="0.5" Velocity="95" NoteId="2"/></Notes><MidiKey Value="42"/></KeyTrack>'
            f'</KeyTracks></Notes></MidiClip></Events></ArrangerAutomation></ClipTimeable></MainSequencer>'
            f'<DeviceChain><Devices><DrumGroupDevice Id="812"><On><Manual Value="true"/></On><Branches>'
            f'<DrumBranch><Name><EffectiveName Value="Kick"/></Name><BranchInfo><ReceivingNote Value="92"/><ChokeGroup Value="0"/></BranchInfo>'
            f'<MixerDevice><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="0.85"/></Volume><Panorama><Manual Value="-0.2"/></Panorama></MixerDevice>'
            f'<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler Id="1"><On><Manual Value="true"/></On>'
            f'<Pitch><TransposeKey><Manual Value="-2"/></TransposeKey><TransposeFine><Manual Value="15"/></TransposeFine></Pitch>'
            f'<SimplerFilter><IsOn><Manual Value="true"/></IsOn><Type><Manual Value="0"/></Type><Freq><Manual Value="4200"/></Freq><Res><Manual Value="0.35"/></Res></SimplerFilter>'
            f'<VolumeAndPan><Volume><Manual Value="-12"/><MidiControllerRange><Min Value="-36"/><Max Value="36"/></MidiControllerRange></Volume>'
            f'<VolumeVelScale><Manual Value="0.65"/></VolumeVelScale>'
            f'<Envelope><Attack><Manual Value="2.5"/></Attack><Hold><Manual Value="10"/></Hold><Decay><Manual Value="450"/></Decay><Sustain><Manual Value="0.5"/></Sustain><Release><Manual Value="85"/></Release></Envelope></VolumeAndPan>'
            f'<Player><MultiSampleMap><SampleParts><MultiSamplePart><Name Value="Kick"/>'
            f'<SampleStart Value="120"/><SampleEnd Value="9600"/>'
            f'<SampleRef><FileRef><Path Value="{kick_wav}"/><RelativePath Value="real_kick.wav"/></FileRef></SampleRef>'
            f'</MultiSamplePart></SampleParts></MultiSampleMap></Player></OriginalSimpler></Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            f'<DrumBranch><Name><EffectiveName Value="Closed Hat"/></Name><BranchInfo><ReceivingNote Value="86"/><ChokeGroup Value="2"/></BranchInfo>'
            f'<MixerDevice><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="1.0"/></Volume><Panorama><Manual Value="0.3"/></Panorama></MixerDevice>'
            f'<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler Id="2"><On><Manual Value="true"/></On>'
            f'<Player><MultiSampleMap><SampleParts><MultiSamplePart><Name Value="Closed Hat"/>'
            f'<SampleRef><FileRef><Path Value="{hat_c_wav}"/><RelativePath Value="real_hat_c.wav"/></FileRef></SampleRef>'
            f'</MultiSamplePart></SampleParts></MultiSampleMap></Player></OriginalSimpler></Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            f'<DrumBranch><Name><EffectiveName Value="Open Hat"/></Name><BranchInfo><ReceivingNote Value="82"/><ChokeGroup Value="2"/></BranchInfo>'
            f'<MixerDevice><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="1.0"/></Volume><Panorama><Manual Value="0.3"/></Panorama></MixerDevice>'
            f'<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler Id="3"><On><Manual Value="true"/></On>'
            f'<Player><MultiSampleMap><SampleParts><MultiSamplePart><Name Value="Open Hat"/>'
            f'<SampleRef><FileRef><Path Value="{hat_o_wav}"/><RelativePath Value="real_hat_o.wav"/></FileRef></SampleRef>'
            f'</MultiSamplePart></SampleParts></MultiSampleMap></Player></OriginalSimpler></Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            f'</Branches></DrumGroupDevice></Devices></DeviceChain></DeviceChain></MidiTrack>'
        )
        als = make_set(td, extra=drum_xml)
        with mock.patch.object(drum_kit, "sfizz_available", return_value=True):
            f, _rep, _w = X.convert(als, td / "OutReal", log=lambda *a: None, dry_midi_stems=True)
        sess = ardour.read(f)
        by_name = {tr.name: tr for tr in sess.tracks}

        # Drum Rack follows 2-track rule: MIDI muted by default + companion Stem unmuted (no 3rd simple copy)
        self.assertTrue(by_name["Acoustic Kit"].muted)
        self.assertIn("Acoustic Kit (Stem)", by_name)
        self.assertFalse(by_name["Acoustic Kit (Stem)"].muted)
        self.assertNotIn("Acoustic Kit (simple)", by_name)
        # Every MIDI track (drums and melodic instruments) follows the universal stem rule:
        # companion Stem ON (unmuted) by default, MIDI track OFF (muted) by default.
        self.assertTrue(by_name["Keys"].muted)
        self.assertIn("Keys (Stem)", by_name)
        self.assertFalse(by_name["Keys (Stem)"].muted)

        sfz_path = td / "OutReal" / "externals" / "acoustic-kit-kit.sfz"
        self.assertTrue(sfz_path.is_file())
        sfz_txt = sfz_path.read_text(encoding="utf-8")
        for opcode in (
            "volume=", "pan=-20.0", "transpose=-2", "tune=15",
            "offset=120", "end=9599", "ampeg_attack=", "ampeg_hold=",
            "ampeg_decay=", "ampeg_sustain=", "ampeg_release=",
            "cutoff=4200", "resonance=", "amp_veltrack=",
            "group=2 off_by=2",
        ):
            self.assertIn(opcode, sfz_txt)

    def test_mono_and_multichannel_drum_samples_render_dry_stem_without_index_error(self):
        from unittest import mock
        from hypnomix.project import ardour, drum_kit, als2ardour as X
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)

        t = np.arange(int(SR * 0.25)) / SR
        mono_kick = td / "mono_kick.wav"
        quad_snare = td / "quad_snare.wav"
        sf.write(mono_kick, (0.6 * np.sin(2 * np.pi * 70 * t)).astype(np.float32), SR)
        snare_sig = (0.5 * np.sin(2 * np.pi * 210 * t)).astype(np.float32)
        sf.write(quad_snare, np.stack([snare_sig, snare_sig, snare_sig * 0.2, snare_sig * 0.2], axis=1), SR)
        self.assertEqual(sf.info(str(mono_kick)).channels, 1)
        self.assertEqual(sf.info(str(quad_snare)).channels, 4)

        drum_xml = (
            f'<MidiTrack Id="83"><Name><EffectiveName Value="Mono Kit"/></Name><Color Value="12"/>'
            f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
            f'<MidiOutputRouting><Target Value="MidiOut/None"/></MidiOutputRouting>{_mixer(830)}'
            f'<MainSequencer><ClipTimeable><ArrangerAutomation><Events>'
            f'<MidiClip Id="831" Time="0"><CurrentStart Value="0"/><CurrentEnd Value="4"/>'
            f'<Loop><LoopStart Value="0"/><LoopEnd Value="4"/><StartRelative Value="0"/><LoopOn Value="false"/></Loop>'
            f'<Name Value="Beat"/><Disabled Value="false"/><Notes><KeyTracks>'
            f'<KeyTrack Id="0"><Notes><MidiNoteEvent Time="0" Duration="0.5" Velocity="110" NoteId="1"/></Notes><MidiKey Value="36"/></KeyTrack>'
            f'<KeyTrack Id="1"><Notes><MidiNoteEvent Time="2" Duration="0.5" Velocity="110" NoteId="2"/></Notes><MidiKey Value="38"/></KeyTrack>'
            f'</KeyTracks></Notes></MidiClip></Events></ArrangerAutomation></ClipTimeable></MainSequencer>'
            f'<DeviceChain><Devices><DrumGroupDevice Id="832"><On><Manual Value="true"/></On><Branches>'
            f'<DrumBranch><Name><EffectiveName Value="Kick"/></Name><BranchInfo><ReceivingNote Value="92"/><ChokeGroup Value="0"/></BranchInfo>'
            f'<MixerDevice><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="1.0"/></Volume><Panorama><Manual Value="-0.5"/></Panorama></MixerDevice>'
            f'<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler Id="1"><On><Manual Value="true"/></On>'
            f'<Player><MultiSampleMap><SampleParts><MultiSamplePart><Name Value="Kick"/>'
            f'<SampleRef><FileRef><Path Value="{mono_kick}"/><RelativePath Value="mono_kick.wav"/></FileRef></SampleRef>'
            f'</MultiSamplePart></SampleParts></MultiSampleMap></Player></OriginalSimpler></Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            f'<DrumBranch><Name><EffectiveName Value="Snare"/></Name><BranchInfo><ReceivingNote Value="90"/><ChokeGroup Value="0"/></BranchInfo>'
            f'<MixerDevice><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="1.0"/></Volume><Panorama><Manual Value="0.0"/></Panorama></MixerDevice>'
            f'<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler Id="2"><On><Manual Value="true"/></On>'
            f'<Player><MultiSampleMap><SampleParts><MultiSamplePart><Name Value="Snare"/>'
            f'<SampleRef><FileRef><Path Value="{quad_snare}"/><RelativePath Value="quad_snare.wav"/></FileRef></SampleRef>'
            f'</MultiSamplePart></SampleParts></MultiSampleMap></Player></OriginalSimpler></Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            f'</Branches></DrumGroupDevice></Devices></DeviceChain></DeviceChain></MidiTrack>'
        )
        als = make_set(td, extra=drum_xml)
        with mock.patch.object(drum_kit, "sfizz_available", return_value=True):
            f, _rep, _w = X.convert(als, td / "OutMono", log=lambda *a: None, dry_midi_stems=True)
        sess = ardour.read(f)
        stem_tr = sess.track("Mono Kit (Stem)")
        self.assertIsNotNone(stem_tr)
        self.assertGreaterEqual(len(stem_tr.clips), 1)
        tk = stem_tr.clips[0].take
        self.assertEqual(len(tk.extra_paths), 1)
        yl, _ = sf.read(str(tk.path), dtype="float32")
        yr, _ = sf.read(str(tk.extra_paths[0]), dtype="float32")
        k0, k1 = int(0.02 * SR), int(0.20 * SR)
        s0, s1 = int(1.02 * SR), int(1.20 * SR)
        rms = lambda arr: math.sqrt(float(np.mean(arr ** 2)))
        self.assertGreater(rms(yl[k0:k1]), 0.05)
        self.assertGreater(rms(yl[k0:k1]), rms(yr[k0:k1]) * 1.5)
        self.assertGreater(rms(yl[s0:s1]), 0.05)
        self.assertGreater(rms(yr[s0:s1]), 0.05)

    def test_encrypted_able_drum_kit_defaults_to_muted_midi_unmuted_stem_and_slices_stem_hits(self):
        from unittest import mock
        from hypnomix.project import ardour, drum_kit, import_project
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)

        # Write proprietary AIFC 'able'-encrypted dummy files that libsndfile/sfizz cannot decode
        able_bytes = b"FORM\x00\x00\x01\x00AIFCCOMM\x00\x00\x00\x16\x00\x02\x00\x00\x10\x00\x00\x10\x40\x0e\xac\x44\x00\x00\x00\x00\x00\x00able" + b"\x00" * 200
        enc_kick = td / "enc_kick.aif"
        enc_snare = td / "enc_snare.aif"
        enc_kick.write_bytes(able_bytes)
        enc_snare.write_bytes(able_bytes)

        drum_xml = (
            f'<MidiTrack Id="82"><Name><EffectiveName Value="1-Pocket Kit"/></Name><Color Value="8"/>'
            f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
            f'<MidiOutputRouting><Target Value="MidiOut/None"/></MidiOutputRouting>{_mixer(820)}'
            f'<MainSequencer><ClipTimeable><ArrangerAutomation><Events>'
            f'<MidiClip Id="821" Time="0"><CurrentStart Value="0"/><CurrentEnd Value="4"/>'
            f'<Loop><LoopStart Value="0"/><LoopEnd Value="4"/><StartRelative Value="0"/><LoopOn Value="false"/></Loop>'
            f'<Name Value="Groove"/><Disabled Value="false"/><Notes><KeyTracks>'
            f'<KeyTrack Id="0"><Notes><MidiNoteEvent Time="0" Duration="0.25" Velocity="115" NoteId="1"/></Notes><MidiKey Value="36"/></KeyTrack>'
            f'<KeyTrack Id="1"><Notes><MidiNoteEvent Time="2" Duration="0.25" Velocity="112" NoteId="2"/></Notes><MidiKey Value="38"/></KeyTrack>'
            f'</KeyTracks>'
            f'<PerNoteEventStore><EventLists><PerNoteEventList Id="0" NoteId="1" CC="-1"><Events>'
            f'<PerNoteEvent TimeOffset="0" Value="80"/></Events></PerNoteEventList></EventLists></PerNoteEventStore>'
            f'</Notes></MidiClip></Events></ArrangerAutomation></ClipTimeable></MainSequencer>'
            f'<DeviceChain><Devices><DrumGroupDevice Id="822"><On><Manual Value="true"/></On><Branches>'
            f'<DrumBranch><Name><EffectiveName Value="Kick"/></Name><BranchInfo><ReceivingNote Value="92"/></BranchInfo>'
            f'<MixerDevice><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="1"/></Volume></MixerDevice>'
            f'<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler Id="1"><On><Manual Value="true"/></On>'
            f'<Player><MultiSampleMap><SampleParts><MultiSamplePart><Name Value="Kick"/>'
            f'<SampleRef><FileRef><Path Value="{enc_kick}"/><RelativePath Value="enc_kick.aif"/></FileRef></SampleRef>'
            f'</MultiSamplePart></SampleParts></MultiSampleMap></Player></OriginalSimpler></Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            f'<DrumBranch><Name><EffectiveName Value="Snare"/></Name><BranchInfo><ReceivingNote Value="90"/></BranchInfo>'
            f'<MixerDevice><Speaker><Manual Value="true"/></Speaker><Volume><Manual Value="1"/></Volume></MixerDevice>'
            f'<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler Id="2"><On><Manual Value="true"/></On>'
            f'<Player><MultiSampleMap><SampleParts><MultiSamplePart><Name Value="Snare"/>'
            f'<SampleRef><FileRef><Path Value="{enc_snare}"/><RelativePath Value="enc_snare.aif"/></FileRef></SampleRef>'
            f'</MultiSamplePart></SampleParts></MultiSampleMap></Player></OriginalSimpler></Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            f'</Branches></DrumGroupDevice></Devices></DeviceChain></DeviceChain></MidiTrack>'
        )
        als = make_set(td, extra=drum_xml)

        # Place a rendered stem WAV inside the Live project's Stems/ folder with isolated hits at 0.0 s (beat 0) and 1.0 s (beat 2)
        stems_dir = als.parent / "Stems"
        stems_dir.mkdir(parents=True)
        stem_buf = np.zeros((SR * 4, 2), dtype=np.float32)
        t_hit = np.arange(int(SR * 0.2)) / SR
        stem_buf[:len(t_hit), 0] = (0.8 * np.sin(2 * np.pi * 80.0 * t_hit)).astype(np.float32)
        stem_buf[:len(t_hit), 1] = stem_buf[:len(t_hit), 0]
        s_off = int(1.0 * SR)
        stem_buf[s_off:s_off + len(t_hit), 0] = (0.7 * np.sin(2 * np.pi * 750.0 * t_hit)).astype(np.float32)
        stem_buf[s_off:s_off + len(t_hit), 1] = stem_buf[s_off:s_off + len(t_hit), 0]
        sf.write(stems_dir / "1-Pocket Kit.wav", stem_buf, SR)

        # 1. Verify sfizz SFZ path slices real drum hits from stem WAV + mutes MIDI + unmutes Stem
        with mock.patch.object(drum_kit, "sfizz_available", return_value=True):
            f, _rep, _summary = import_project.convert(als, td / "FullImported", mode="full", log=lambda *a: None)
        sess = ardour.read(f)
        by_name = {tr.name: tr for tr in sess.tracks}

        self.assertTrue(by_name["1-Pocket Kit"].muted)
        self.assertIn("1-Pocket Kit (Stem)", by_name)
        self.assertFalse(by_name["1-Pocket Kit (Stem)"].muted)
        self.assertEqual(len(by_name["1-Pocket Kit (Stem)"].clips), 1)
        # Every MIDI track in full import defaults to Stem ON (unmuted) + MIDI OFF (muted)
        self.assertTrue(by_name["Keys"].muted)
        self.assertIn("Keys (Stem)", by_name)
        self.assertFalse(by_name["Keys (Stem)"].muted)

        sfz_path = td / "FullImported" / "externals" / "1-pocket-kit-kit.sfz"
        self.assertTrue(sfz_path.is_file())
        sfz_txt = sfz_path.read_text(encoding="utf-8")
        self.assertIn("_stem.wav", sfz_txt)
        kit_wavs = sorted((td / "FullImported" / "externals" / "1-pocket-kit-kit").glob("*_stem.wav"))
        self.assertEqual(len(kit_wavs), 2)
        for kw in kit_wavs:
            data, ksr = sf.read(kw)
            self.assertEqual(ksr, SR)
            self.assertGreater(float(np.max(np.abs(data))), 0.5)

        # 2. Verify non-sfizz (.sf2) fallback path also succeeds cleanly without crashing and keeps MIDI muted + Stem unmuted
        with mock.patch.object(drum_kit, "sfizz_available", return_value=False):
            f2, _, _ = import_project.convert(als, td / "FullImportedSf2", mode="full", log=lambda *a: None)
        sess2 = ardour.read(f2)
        self.assertTrue(sess2.track("1-Pocket Kit").muted)
        self.assertFalse(sess2.track("1-Pocket Kit (Stem)").muted)


class PostLoopBraceFillerImport(unittest.TestCase):
    def test_outside_loop_recordings_session_clips_takes_disabled_and_orphans_placed_after_loop_brace(self):
        from hypnomix.project import ardour, import_project
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)

        tone = (0.35 * np.sin(2 * np.pi * 330 * (np.arange(SR * 2) / SR))).astype(np.float32)
        sess_wav = td / "session_riff.wav"
        take_wav = td / "comp_take_2.wav"
        pre_wav = td / "pre_loop_fill.wav"
        sf.write(sess_wav, tone, SR)
        sf.write(take_wav, tone * 0.8, SR)
        sf.write(pre_wav, tone * 0.6, SR)

        # Track with pre-LoopStart clip [0..4], active loop clip [4..12], Session View clip, and TakeLane comping take
        arr_clips = (
            _clip(301, 0, 4, pre_wav)
            + _clip(302, 4, 12, td / "vox.wav")
        )
        sess_clip = _clip(303, 0, 4, sess_wav)
        take_clip = _clip(304, 4, 8, take_wav)
        vox_extra = (
            f'<AudioTrack Id="88"><Name><EffectiveName Value="Adlibs"/></Name><Color Value="5"/>'
            f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
            f'<AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>{_mixer(880)}'
            f'<MainSequencer><ClipSlotList><ClipSlot Id="0"><ClipSlot><Value>{sess_clip}</Value></ClipSlot></ClipSlot>'
            f'</ClipSlotList><Sample><ArrangerAutomation><Events>{arr_clips}</Events></ArrangerAutomation></Sample>'
            f'</MainSequencer><DeviceChain><Devices/></DeviceChain></DeviceChain>'
            f'<TakeLanes><TakeLanes><TakeLane Id="1"><Name Value="Take 2"/><ClipAutomation><Events>{take_clip}'
            f'</Events></ClipAutomation></TakeLane></TakeLanes></TakeLanes></AudioTrack>'
        )
        als = make_set(td, extra=vox_extra)
        # Set Loop Brace to [4..20]; arrangement ends at beat 18 (from Gtr missing / Keys [8..16]), so max(20, 18) = 20.
        # 4 bars (16 beats in 4/4) after beat 20 = beat 36 (18.0 s at 120 BPM, or 16*0.5 + (36-16)*(60/90) with tempo step at 16!)
        _edit_set(
            als,
            lambda x: x.replace(
                "<LiveSet>",
                '<LiveSet><Transport><LoopOn Value="true"/><LoopStart Value="4"/><LoopLength Value="16"/></Transport>',
                1,
            ),
        )
        # Also create an unreferenced orphan recording in Samples/Recorded/
        rec_dir = als.parent / "Samples" / "Recorded"
        rec_dir.mkdir(parents=True)
        sf.write(rec_dir / "orphan_jam.wav", tone * 0.5, SR)

        f, rep, _ = import_project.convert(als, td / "WithFiller", mode="full", log=lambda *a: None)
        root = ET.parse(f).getroot()
        marks = [loc for loc in root.findall("./Locations/Location") if loc.get("name") == "Filler (Outside Loop)"]
        self.assertEqual(len(marks), 1)
        self.assertIn("IsMark", marks[0].get("flags", ""))
        # Beat 36 time with tempo=120 for [0..16] (8.0 s) and tempo=90 for [16..36] (20 * 60/90 = 13.3333 s) -> 21.3333 s
        expected_filler_s = 16 * (60.0 / 120.0) + 20 * (60.0 / 90.0)
        mark_s = int(marks[0].get("start")[1:]) / 282240000.0
        self.assertAlmostEqual(mark_s, expected_filler_s, places=3)

        sess = ardour.read(f)
        adlibs = sess.track("Adlibs")
        filler_clips = [c for c in adlibs.clips if c.start >= expected_filler_s - 0.01]
        # Session clip + TakeLane clip + pre-LoopStart clip placed sequentially after the Filler marker
        self.assertEqual(len(filler_clips), 3)
        for fc0, fc1 in zip(filler_clips, filler_clips[1:]):
            self.assertGreaterEqual(fc1.start, fc0.start + fc0.length - 1e-3)

        # Lead's disabled clip c2 (at beat 14..15) also placed unmuted after the Filler marker
        lead_filler = [c for c in sess.track("Lead").clips if c.start >= expected_filler_s - 0.01]
        self.assertEqual(len(lead_filler), 1)
        self.assertFalse(lead_filler[0].muted)

        # Orphan recording placed on Recorded Filler (Outside Loop) track at the Filler boundary
        rec_tr = sess.track("Recorded Filler (Outside Loop)")
        self.assertEqual(len(rec_tr.clips), 1)
        self.assertAlmostEqual(rec_tr.clips[0].start, expected_filler_s, places=3)
        self.assertIn("Outside-loop filler material placed after loop brace", rep.read_text(encoding="utf-8"))


class SidechainRoutingAndMasterLimiterOrder(unittest.TestCase):
    def test_sidechain_compressor_gate_glue_wired_between_tracks_and_master_limiter_last(self):
        from hypnomix.project import ardour, als2ardour as X
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)

        kick_tr = _audio_track(91, "KickSC", _clip(911, 0, 8, td / "vox.wav"), 910, out="AudioOut/Main")
        sc_comp = (
            '<Compressor2 Id="1"><On><Manual Value="true"/></On>'
            '<Threshold><Manual Value="0.125"/></Threshold><Ratio><Manual Value="4"/></Ratio>'
            '<Attack><Manual Value="5"/></Attack><Release><Manual Value="80"/></Release>'
            '<Model><Manual Value="0"/></Model>'
            '<SideChain><OnOff><Manual Value="true"/></OnOff>'
            '<RoutedInput><Target Value="AudioIn/Track.91/TrackIn"/><UpperDisplayString Value="KickSC"/></RoutedInput>'
            '<Volume><Manual Value="1.0"/></Volume></SideChain></Compressor2>'
        )
        sc_gate = (
            '<Gate Id="2"><On><Manual Value="true"/></On>'
            '<Threshold><Manual Value="0.1"/></Threshold><Attack><Manual Value="2"/></Attack><Release><Manual Value="120"/></Release>'
            '<SideChain><OnOff><Manual Value="true"/></OnOff>'
            '<AudioFrom><UpperDisplayString Value="KickSC"/></AudioFrom></SideChain></Gate>'
        )
        bass_tr = _audio_track(92, "BassSC", _clip(912, 0, 8, td / "vox.wav"), 920, out="AudioOut/Main", devices=sc_comp + sc_gate)
        glue_sc = (
            '<GlueCompressor Id="3"><On><Manual Value="true"/></On>'
            '<Threshold><Manual Value="-15"/></Threshold><Ratio><Manual Value="2"/></Ratio>'
            '<Attack><Manual Value="3"/></Attack><Release><Manual Value="2"/></Release><Makeup><Manual Value="2"/></Makeup>'
            '<SideChain><On><Manual Value="true"/></On><TrackId Value="91"/></SideChain></GlueCompressor>'
        )
        pad_tr = _audio_track(93, "PadSC", _clip(913, 0, 8, td / "vox.wav"), 930, out="AudioOut/Main", devices=glue_sc)

        als = make_set(td, extra=kick_tr + bass_tr + pad_tr)
        # Put Limiter BEFORE Eq8 on MainTrack in the .als to verify Master chain ordering places Limiter at the VERY END
        _edit_set(
            als,
            lambda x: x.replace(
                '<Limiter Id="0"/>',
                '<Limiter Id="0"><On><Manual Value="true"/></On><Ceiling><Manual Value="-0.3"/></Ceiling></Limiter>'
                '<Eq8 Id="1"><On><Manual Value="true"/></On><Bands.0><ParameterA><IsOn><Manual Value="true"/></IsOn>'
                '<Mode><Manual Value="3"/></Mode><Freq><Manual Value="120"/></Freq><Gain><Manual Value="2.0"/></Gain>'
                '<Q><Manual Value="0.71"/></Q></ParameterA></Bands.0></Eq8>',
                1,
            ),
        )

        f, rep, _w = X.convert(als, td / "SidechainOut", log=lambda *a: None)
        root = ET.parse(f).getroot()
        routes_xml = {r.get("name"): r for r in root.findall("./Routes/Route")}

        # KickSC has pre-fader <Processor type="send" role="Send"> placed BEFORE <Processor type="amp">
        kick_procs = list(routes_xml["KickSC"].findall("Processor"))
        proc_types = [p.get("type") for p in kick_procs]
        sc_sends = [i for i, p in enumerate(kick_procs) if p.get("type") == "send" and p.get("role") == "Send"]
        self.assertEqual(len(sc_sends), 3)
        amp_idx = proc_types.index("amp")
        for s_idx in sc_sends:
            self.assertLess(s_idx, amp_idx)

        # BassSC and PadSC have ACE Compressor (stereo) with port 9 (Sidechain) = 1 and child <Processor type="sidechain">
        for host_nm, expected_count in (("BassSC", 2), ("PadSC", 1)):
            acomp = [
                p for p in routes_xml[host_nm].findall("Processor")
                if p.get("type") == "lv2" and p.get("unique-id") == "urn:ardour:a-comp#stereo"
            ]
            self.assertEqual(len(acomp), expected_count)
            for cp in acomp:
                sc_ctrl = next(c for c in cp.findall("Controllable") if c.get("parameter") == "9")
                self.assertAlmostEqual(float(sc_ctrl.get("value")), 1.0)
                sc_child = cp.find("./Processor[@type='sidechain']")
                self.assertIsNotNone(sc_child)
                conns = [c.get("other") for c in sc_child.findall("./IO/Port/Connection")]
                self.assertEqual(len(conns), 2)

        # Reader round-trip confirms sidechain relationship & pre-fader tap on all 3 compressors
        sess = ardour.read(f)
        for host_nm, expected_count in (("BassSC", 2), ("PadSC", 1)):
            devs = [d for d in sess.track(host_nm).devices if d.uid == "urn:ardour:a-comp#stereo"]
            self.assertEqual(len(devs), expected_count)
            for d in devs:
                self.assertEqual(d.sidechain, ["KickSC"])
                self.assertEqual(d.sidechain_tap, "pre_fader")
                self.assertAlmostEqual(float(d.params["Sidechain"]), 1.0)

        # Master chain keeps Hypnomix Limiter at the VERY END after ACE EQ
        master_devs = [d.name for d in sess.track("Master").devices]
        self.assertGreaterEqual(len(master_devs), 2)
        self.assertIn("ACE EQ", master_devs)
        self.assertEqual(master_devs[-1], "Hypnomix Limiter")
        self.assertIn("Sidechain relationships carried", rep.read_text(encoding="utf-8"))


class CrossfadePreRollAndEqualPowerFades(unittest.TestCase):
    def test_crossfade_in_state_extends_preroll_sets_non_opaque_and_preserves_energy(self):
        from hypnomix.project import als as ALS, ardour, als2ardour as X
        from hypnomix.session import render as R
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)

        # Continuous 220 Hz tone across 10 seconds so any dip or cutoff across the clip join is unmistakable
        t = np.arange(SR * 10) / SR
        phrase = (0.4 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)
        vox_p = td / "phrase.wav"
        sf.write(vox_p, phrase, SR, subtype="FLOAT")

        # Clip A [0..8] fades out over 1.5 beats; Clip B [8..16] has CrossfadeInState="1" starting at 4.0 s (beat 8)
        clip_a = _clip(501, 0, 8, vox_p, ls=0.0, le=8 * SPB, warped=False, fo=1.5)
        clip_b = _clip(502, 8, 16, vox_p, ls=8 * SPB, le=16 * SPB, warped=False, fi=0.0).replace(
            '<IsDefaultFadeIn Value="false"/>',
            '<CrossfadeInState Value="1"/><IsDefaultFadeIn Value="false"/>',
        )
        # Warped pair on a second track to verify warped pre-roll and equal-power crossfades too
        wclip_a = _clip(503, 0, 8, vox_p, ls=0.0, le=8.0, warped=True, markers=((0, 0.0), (16, 8.0)), fo=1.5)
        wclip_b = _clip(504, 8, 16, vox_p, ls=8.0, le=16.0, warped=True, markers=((0, 0.0), (16, 8.0)), fi=0.0).replace(
            '<IsDefaultFadeIn Value="false"/>',
            '<CrossfadeInState Value="1"/><IsDefaultFadeIn Value="false"/>',
        )
        als_path = make_set(
            td,
            extra=(
                _audio_track(96, "XfadeVox", clip_a + clip_b, 960, out="AudioOut/Main")
                + _audio_track(97, "XfadeWarp", wclip_a + wclip_b, 970, out="AudioOut/Main")
            ),
        )
        f, _rep, _w = X.convert(als_path, td / "XfadeOut", log=lambda *a: None)
        root = ET.parse(f).getroot()
        sess = ardour.read(f)

        for tr_name in ("XfadeVox", "XfadeWarp"):
            pl = next(p for p in root.findall("./Playlists/Playlist") if p.get("name") == f"{tr_name}.1")
            rgs = pl.findall("Region")
            self.assertEqual(len(rgs), 2)
            self.assertEqual(rgs[0].get("opaque"), "1")
            self.assertEqual(rgs[1].get("opaque"), "0")

            clips = sorted(sess.track(tr_name).clips, key=lambda c: c.layer)
            c0, c1 = clips[0], clips[1]
            # Second region extended earlier by 1.5 beats (0.75 s at 120 BPM) -> starts at beat 6.5 (3.25 s)
            self.assertAlmostEqual(c0.start, 0.0, places=4)
            self.assertAlmostEqual(c0.length, 8 * SPB, places=4)
            self.assertAlmostEqual(c0.fade_out, 1.5 * SPB, places=4)
            self.assertAlmostEqual(c1.start, 6.5 * SPB, places=4)
            self.assertAlmostEqual(c1.length, 9.5 * SPB, places=4)
            self.assertAlmostEqual(c1.take.offset, 6.5 * SPB, places=4)
            self.assertAlmostEqual(c1.fade_in, 1.5 * SPB, places=4)
            self.assertFalse(c1.opaque)

            # Equal-power sin/cos curves: midpoint gain is ~sqrt(0.5), and g_out^2 + g_in^2 == 1
            mid_out = float(np.interp(0.5, [x for x, _ in c0.fade_out_curve], [g for _, g in c0.fade_out_curve]))
            mid_in = float(np.interp(0.5, [x for x, _ in c1.fade_in_curve], [g for _, g in c1.fade_in_curve]))
            self.assertAlmostEqual(mid_out, math.sqrt(0.5), places=3)
            self.assertAlmostEqual(mid_in, math.sqrt(0.5), places=3)
            self.assertAlmostEqual(mid_out ** 2 + mid_in ** 2, 1.0, places=3)

            # Continuous signal energy across the crossfade [3.25 s .. 4.00 s] in both session and Live renderers
            live_proj = ALS.read(als_path)
            y_live = live_proj.render(live_proj.track(tr_name), SR, length=8.0)
            y_sess = sess.render(sess.track(tr_name), SR, length=8.0)
            n = min(len(y_live), len(y_sess), int(7.5 * SR))
            rms = lambda arr: math.sqrt(float(np.mean(arr ** 2))) + 1e-12
            steady_rms = rms(phrase[int(1.0 * SR):int(2.5 * SR)])
            xf_slice = slice(int(6.5 * SPB * SR), int(8.0 * SPB * SR))
            for rendered in (y_live, y_sess):
                # Coherent sine with sin+cos peaks up to +3 dB at midpoint and NEVER dips below steady RMS
                for win_i in range(6):
                    w0 = xf_slice.start + win_i * (xf_slice.stop - xf_slice.start) // 6
                    w1 = xf_slice.start + (win_i + 1) * (xf_slice.stop - xf_slice.start) // 6
                    self.assertGreater(rms(rendered[w0:w1]), steady_rms * 0.95)
            # Live renderer and imported session renderer agree tightly across the whole track
            self.assertLess(abs(20 * math.log10(rms(y_sess[:n]) / rms(y_live[:n]))), 0.05)
            self.assertLess(20 * math.log10(rms(y_sess[:n] - y_live[:n]) / rms(y_live[:n])), -40.0)

        # Render cache keys distinguish crossfade pre-roll / xfade_out from plain clips
        from unittest import mock
        c_el = ET.fromstring(clip_b)
        with mock.patch.dict("os.environ", {"HYPNOMIX_RENDER_CACHE": str(td / "rcache")}):
            k_plain = R.cache_key(c_el, vox_p, SPB, SR, 0, 8.0, 8 * SPB, 16 * SPB, 0.0, False)
            k_pre = R.cache_key(c_el, vox_p, SPB, SR, 0, 8.0, 8 * SPB, 16 * SPB, 0.0, False, pre_beats=1.5)
            k_out = R.cache_key(c_el, vox_p, SPB, SR, 0, 8.0, 8 * SPB, 16 * SPB, 0.0, False, xfade_out=True)
            self.assertIsNotNone(k_plain)
            self.assertEqual(len({k_plain, k_pre, k_out}), 3)


if __name__ == "__main__":
    unittest.main()


class SoloInsideGroups(unittest.TestCase):
    """A track soloed inside a group: the engine works out solo between routes only when solo is pressed, never on load,
    so the session must carry the counts, or the group bus (and with it the Master) loads silenced by the solo."""

    def _solo_attrs(self, solo_target):
        with tempfile.TemporaryDirectory() as td:
            als = make_set(td)
            _edit_set(als, lambda x: x.replace(f'<AutomationTarget Id="{solo_target + 2}"/></Speaker><SoloSink Value="false"/>',
                                               f'<AutomationTarget Id="{solo_target + 2}"/></Speaker><SoloSink Value="true"/>'))
            sess = _convert(als, Path(td) / "out")[0]
            root = ET.parse(sess).getroot()
            out = {}
            for rt in root.iter("Route"):
                c = rt.find("./Controllable[@name='solo']")
                out[rt.get("name")] = (c.get("self-solo"), c.get("soloed-by-upstream"), c.get("soloed-by-downstream"))
            return out

    def test_a_soloed_track_keeps_its_group_bus_and_its_return_audible(self):
        s = self._solo_attrs(100)                    # Lead, inside the Vox group, with a send to the Verb return
        self.assertEqual(s["Lead"][0], "1")
        self.assertEqual(s["Vox"], ("0", "1", "0"))  # the group bus is fed by the soloed track
        self.assertEqual(s["Verb"], ("0", "1", "0")) # the return its send reaches
        self.assertEqual(s["Bent"], ("0", "0", "0")) # everything else stays silenced by the solo, as in Live
        self.assertEqual(s["Master"][1:], ("0", "0"))

    def test_a_soloed_group_keeps_the_tracks_inside_it_audible(self):
        s = self._solo_attrs(200)                    # the Vox group itself
        self.assertEqual(s["Vox"][0], "1")
        self.assertEqual(s["Lead"], ("0", "0", "1"))
        self.assertEqual(s["Bent"], ("0", "0", "0"))


class WarpEdgeCases(unittest.TestCase):
    def test_markers_that_stand_still_place_the_clip_at_normal_speed_with_a_note(self):
        with tempfile.TemporaryDirectory() as td:
            als = make_set(td)
            flat = _audio_track(70, "Flat", _clip(90, 0, 4, Path(td) / "vox.wav", warped=True,
                                                    markers=((0, 1.0), (4, 1.0)), le=4), 400, out="AudioOut/Main")
            _edit_set(als, lambda x: x.replace("<MidiTrack Id=\"14\">", flat + "<MidiTrack Id=\"14\">", 1))
            f, rep, w = _convert(als, Path(td) / "out")
            self.assertTrue(any("Flat" in n and "do not move forward" in n for n in w.report["notes"]), w.report["notes"])
            self.assertFalse(any("vox.wav" in x and "could not read" in x for x in w.song["warnings"]))
            root = ET.parse(f).getroot()
            pl = next(p for p in root.iter("Playlist") if p.get("name") == "Flat.1")
            self.assertEqual(len(pl.findall("Region")), 1)

    def test_a_tiny_loop_over_a_long_clip_says_what_it_left_out(self):
        import xml.etree.ElementTree as ET2
        from hypnomix.project import als2ardour as X
        c = ET2.fromstring(_clip(1, 0, 4000, "/x.wav", ls=0, le=0.01, loop=True, warped=True, markers=((0, 0), (4, 2))))
        pieces, info = X.clip_pieces(c, X.Tempo(BPM))
        self.assertEqual(len(pieces), 10000)
        self.assertTrue(info["truncated"])
        c = ET2.fromstring(_clip(1, 0, 8, "/x.wav", ls=0, le=4, loop=True, warped=True, markers=((0, 0), (4, 2))))
        self.assertFalse(X.clip_pieces(c, X.Tempo(BPM))[1]["truncated"])


def _take_track(td, takes=0, arranged=True, session_clip=False):
    """An audio track with `takes` clips in a take lane (comping takes nothing plays), and optionally one clip in
    the arrangement and one in a Session-view slot."""
    wav = Path(td) / "vox.wav"
    lane = "".join(_clip(500 + i, 4, 12, wav, ls=0.1 * i, le=0.1 * i + 4.0) for i in range(takes))
    slot = (f'<ClipSlot Id="0"><ClipSlot><Value>{_clip(498, 0, 4, wav)}</Value></ClipSlot></ClipSlot>'
            if session_clip else "")
    return (f'<AudioTrack Id="88"><Name><EffectiveName Value="Adlibs"/></Name><Color Value="5"/>'
            f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
            f'<AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>{_mixer(880)}'
            f'<MainSequencer><ClipSlotList>{slot}</ClipSlotList><Sample><ArrangerAutomation><Events>'
            f'{_clip(499, 4, 12, wav) if arranged else ""}</Events></ArrangerAutomation></Sample></MainSequencer>'
            f'<DeviceChain><Devices/></DeviceChain></DeviceChain><TakeLanes><TakeLanes><TakeLane Id="1">'
            f'<Name Value="Take 2"/><ClipAutomation><Events>{lane}</Events></ClipAutomation></TakeLane></TakeLanes>'
            f'</TakeLanes></AudioTrack>')


def _session_marks(f):
    """Of a written session, in seconds: (the session range's end, the filler marker or None, the end of the last
    audio region, how many audio regions start at or after the marker)."""
    from hypnomix.project import als2ardour as X
    root = ET.parse(f).getroot()
    locs = {loc.get("name"): loc for loc in root.findall("./Locations/Location")}
    sess = int(locs["session"].get("end")[1:]) / X.SCPS
    fill = locs.get("Filler (Outside Loop)")
    fill = int(fill.get("start")[1:]) / X.SCPS if fill is not None else None
    last, after = 0.0, 0
    for pl in root.iter("Playlist"):
        for r in pl.findall("Region"):
            length, at = r.get("length").split("@")
            if not length.startswith("a"):
                continue
            start = int(at[1:]) / X.SCPS
            last = max(last, start + int(length[1:]) / X.SCPS)
            after += fill is not None and start >= fill - 1e-3
    return sess, fill, last, after


class FillerKeepsTheSessionRange(unittest.TestCase):
    """A set with hundreds of comping takes gets them all after the Filler marker. The session range (what the
    transport, the zoom and an export follow) must still end where the song ends, not minutes later."""

    def _both(self, extra, edit=None):
        from hypnomix.project import als2ardour as X
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        als = make_set(td, extra=extra(td))
        if edit:
            _edit_set(als, edit)
        plain = X.convert(als, td / "plain", log=lambda *a: None)[0]
        filled = X.convert(als, td / "filled", log=lambda *a: None, post_loop_filler=True)[0]
        return _session_marks(plain), _session_marks(filled)

    def test_many_takes_do_not_stretch_the_session_range(self):
        plain, filled = self._both(lambda td: _take_track(td, takes=40))
        sess, fill, last, after = filled
        self.assertIsNone(plain[1])
        self.assertAlmostEqual(sess, plain[0], places=3)             # the range the set has without its takes
        self.assertLess(sess, fill)                                  # the song ends before the filler starts
        self.assertGreaterEqual(after, 40)                           # every take is still on the timeline
        self.assertGreater(last, fill + 100)                         # ... minutes of them, none inside the range
        self.assertLess(sess, 30)

    def test_the_range_ends_with_the_song_even_when_the_loop_brace_ends_later(self):
        brace = '<LiveSet><Transport><LoopOn Value="true"/><LoopStart Value="4"/><LoopLength Value="60"/></Transport>'
        plain, filled = self._both(lambda td: _take_track(td, takes=6), lambda x: x.replace("<LiveSet>", brace, 1))
        self.assertAlmostEqual(filled[0], plain[0], places=3)
        self.assertGreater(filled[1], filled[0])
        self.assertGreaterEqual(filled[3], 6)

    def test_a_set_with_nothing_in_its_arrangement_keeps_its_session_clips_inside_the_range(self):
        import re
        empty = lambda x: re.sub(r"<ArrangerAutomation><Events>.*?</Events></ArrangerAutomation>",
                                 "<ArrangerAutomation><Events></Events></ArrangerAutomation>", x, flags=re.S)
        _, filled = self._both(lambda td: _take_track(td, arranged=False, session_clip=True), empty)
        sess, fill, last, after = filled
        self.assertGreaterEqual(after, 1)
        self.assertGreater(last, 0)
        self.assertGreaterEqual(sess, last - 1e-3)                   # nothing else is the song: the clips are


class DamagedLiveSets(unittest.TestCase):
    """Numbers and paths no Live writes, as a damaged or hand-edited set holds them: each one is one thing left out
    or set to its default, never the whole import refused."""

    def _set(self, edit, extra=""):
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        als = make_set(td, extra=extra)
        _edit_set(als, edit)
        return td, als

    def test_a_time_signature_code_that_is_not_one_reads_as_four_four(self):
        from hypnomix.project import als2ardour as X
        self.assertEqual(X._live_meter(201), (4, 4))
        self.assertEqual(X._live_meter(302), (6, 8))
        for bad in (250000, -500, 693, float("inf"), float("nan"), 1e300, None, "x"):
            self.assertIsNone(X._live_meter(bad), bad)
        self.assertEqual(X._valid_meter(0, 4), (4, 4))
        self.assertEqual(X._valid_meter(4, 0), (4, 4))
        self.assertEqual(X._valid_meter(7, 8), (7, 8))
        for code in (250000, -500):
            td, als = self._set(lambda x: x.replace('<TimeSignature><Manual Value="201"/>',
                                                    f'<TimeSignature><Manual Value="{code}"/>'))
            f, rep, w = _convert(als, td / "S")
            m = ET.parse(f).getroot().find(".//Meter")
            self.assertEqual((m.get("divisions-per-bar"), m.get("note-value")), ("4", "4"), code)

    def test_a_meter_change_that_is_not_a_meter_is_left_out(self):
        from hypnomix.project import als2ardour as X
        main = ET.fromstring(
            '<MainTrack><AutomationEnvelopes><Envelopes>'
            + _env(5, 700, [(0, 201), (8, 1e300), (12, -5), (14, 250000), (16, 302)])
            + '</Envelopes></AutomationEnvelopes><DeviceChain><Mixer><TimeSignature><AutomationTarget Id="700"/>'
              '</TimeSignature></Mixer></DeviceChain></MainTrack>')
        self.assertEqual(X.meter_changes(main, 4, 4), [(16.0, 6, 8)])

    def test_a_warp_marker_that_is_not_a_number_is_left_out(self):
        td, als = self._set(lambda x: x.replace('SecTime="1.8"', 'SecTime="nan"'))
        f, rep, w = _convert(als, td / "S")
        pl = next(p for p in ET.parse(f).getroot().iter("Playlist") if p.get("name") == "Bent.1")
        self.assertGreaterEqual(len(pl.findall("Region")), 1)

    def test_a_sample_path_too_long_to_look_up_is_listed_as_missing(self):
        td, als = self._set(lambda x: x.replace("missing.wav", "k" * 5000 + ".wav"))
        f, rep, w = _convert(als, td / "S")
        r = rep.read_text(encoding="utf-8")
        self.assertIn("k" * 80, r)                                   # named, shortened
        self.assertNotIn("k" * 200, r)
        self.assertTrue(next(p for p in ET.parse(f).getroot().iter("Playlist")
                             if p.get("name") == "Lead.1").findall("Region"))          # the rest of the set is carried

    def test_a_clip_end_or_loop_brace_no_song_reaches_does_not_move_the_filler(self):
        from hypnomix.project import als2ardour as X
        brace = '<LiveSet><Transport><LoopOn Value="true"/><LoopStart Value="1e300"/><LoopLength Value="1e300"/></Transport>'
        td, als = self._set(lambda x: x.replace('<CurrentEnd Value="18"/>', '<CurrentEnd Value="1e308"/>')
                            .replace("<LiveSet>", brace, 1), extra="")
        f = X.convert(als, td / "S", log=lambda *a: None, post_loop_filler=True)[0]
        sess, fill, last, after = _session_marks(f)
        self.assertIsNotNone(fill)
        self.assertLess(fill, 60)                                    # after the song that is there, not at 1e308
        self.assertLess(sess, 60)

    @unittest.skipIf(__import__("os").sep == "\\", "the backslash is the folder separator there already")
    def test_a_set_saved_on_windows_finds_its_samples_on_a_mac(self):
        from hypnomix.project import als2ardour as X
        with tempfile.TemporaryDirectory() as td:
            d = Path(td).resolve()
            (d / "Samples" / "Imported").mkdir(parents=True)
            wav = d / "Samples" / "Imported" / "a.wav"
            wav.write_bytes(b"RIFF")

            def clip(path, rel):
                return ET.fromstring(f'<AudioClip><SampleRef><FileRef><Path Value="{path}"/>'
                                     f'<RelativePath Value="{rel}"/></FileRef></SampleRef></AudioClip>')
            self.assertEqual(X.clip_source(clip("C:\\Users\\x\\Song Project\\Samples\\Imported\\a.wav",
                                                "Samples\\Imported\\a.wav"), d), wav)
            self.assertEqual(X.clip_source(clip(str(wav).replace("/", "\\"), ""), d), wav)
            self.assertEqual(X.clip_source(clip("C:\\gone\\b.wav", ""), d).name, "b.wav")     # the report's name
            self.assertIsNone(X.clip_source(clip("", ""), d))
            self.assertFalse(X._is_file(d / ("k" * 5000)))
            self.assertFalse(X._is_file("a\x00b"))
            self.assertFalse(X._is_file(None))


class DamagedSetsStillRead(unittest.TestCase):
    """`als.read` (what scan, review and the app open a Live set with): one damaged part is a warning."""

    def _read(self, edit):
        from hypnomix.project import als
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        p = make_set(td)
        _edit_set(p, edit)
        return als.read(p)

    def test_a_set_without_its_track_list_reads_as_an_empty_set(self):
        import re
        pr = self._read(lambda x: re.sub(r"<Tracks>.*</Tracks>", "", x, flags=re.S))
        self.assertEqual(pr.tracks, [])

    def test_device_on_off_automation_is_read(self):
        env = ('<AutomationEnvelope Id="9"><EnvelopeTarget><PointeeId Value="900"/></EnvelopeTarget><Automation>'
               '<Events><BoolEvent Id="0" Time="-63072000" Value="true"/><BoolEvent Id="1" Time="4" Value="false"/>'
               '<BoolEvent Id="2" Time="8" Value="true"/></Events></Automation></AutomationEnvelope>')
        head = '<TrackGroupId Value="50"/><AutomationEnvelopes><Envelopes>'
        pr = self._read(lambda x: x.replace('<Compressor2 Id="0"><On><Manual Value="true"/></On>',
                                            '<Compressor2 Id="0"><On><Manual Value="true"/>'
                                            '<AutomationTarget Id="900"/></On>').replace(head, head + env, 1))
        pts = next(v for k, v in pr.track("Lead").envelopes.items() if k.endswith("/On"))
        self.assertEqual([v for _, v in pts][-2:], [0.0, 1.0])       # off at beat 4, on again at 8
        self.assertFalse(any("automation could not be read" in w for w in pr.warnings), pr.warnings)

    def test_a_clip_the_set_does_not_describe_readably_is_left_out_with_a_warning(self):
        pr = self._read(lambda x: x.replace('SecTime="1.8" BeatTime="4"', 'SecTime="1.8"'))
        self.assertEqual(pr.track("Bent").clips, [])
        self.assertTrue(any(w.startswith("Bent: 1 clip(s)") and "left out" in w for w in pr.warnings), pr.warnings)
        self.assertEqual(len(pr.track("Slow").clips), 1)             # the rest of the set is read

    def test_an_envelope_that_names_no_parameter_is_a_warning(self):
        pr = self._read(lambda x: x.replace('<EnvelopeTarget><PointeeId Value="122"/></EnvelopeTarget>',
                                            '<EnvelopeTarget/>'))
        self.assertTrue(any("Gtr" in w and "automation could not be read" in w for w in pr.warnings), pr.warnings)
        self.assertEqual(len(pr.track("Gtr | DI").clips), 2)         # its clips are still read
        self.assertEqual(len(pr.track("Lead").clips), 2)


RPP = '''<REAPER_PROJECT 0.1 "7.0/macOS-arm64" 1700000000
  RECORD_PATH "Audio" ""
  SAMPLERATE 48000 0 0
  TEMPO 120 4 4
  <TRACK
    NAME "Drums"
    VOLPAN 1 0 -1 -1 1
    MUTESOLO 0 0 0
    ISBUS 1 1
  >
  <TRACK
    NAME "Kick"
    VOLPAN 0.5 -0.2 -1 -1 1
    MUTESOLO 0 0 0
    ISBUS 2 -1
    <VOLENV2
      ACT 1 -1
      PT 0 1 0
      PT 2 0.5 0
    >
    <ITEM
      POSITION 1.5
      LENGTH 2
      FADEIN 1 0.01 0 1 0 0 0
      FADEOUT 1 0.01 0 1 0 0 0
      MUTE 0 0
      NAME "kick"
      VOLPAN 1 0 1 -1
      SOFFS 0.25
      PLAYRATE 1 1 0 -1 0 0.0025
      <SOURCE WAVE
        FILE "Audio/kick.wav"
      >
    >
  >
  <TRACK
    NAME "After"
    VOLPAN 1 0 -1 -1 1
    MUTESOLO 0 0 0
    ISBUS 0 0
  >
>
'''


class DamagedReaperProjects(unittest.TestCase):
    """`reaper.read`: a number that is not one (a hand-edited or cut-off .rpp) falls back to its default."""

    def _read(self, old=None, new=None):
        from hypnomix.project import reaper
        td = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        (td / "Audio").mkdir()
        sf.write(td / "Audio" / "kick.wav", np.zeros(SR, dtype=np.float32), SR)
        text = RPP
        if old is not None:
            self.assertIn(old, text)
            text = text.replace(old, new)
        (td / "Song.rpp").write_text(text, encoding="utf-8")
        return reaper.read(td / "Song.rpp")

    def test_the_project_reads_as_written(self):
        pr = self._read()
        self.assertEqual((pr.tempo, pr.sample_rate, pr.beats_per_bar), (120.0, 48000, 4))
        self.assertEqual([t.name for t in pr.tracks], ["Drums", "Kick", "After"])
        c = pr.track("Kick").clips[0]
        self.assertEqual((c.start, c.length, Path(c.takes[c.active].path).name), (1.5, 2.0, "kick.wav"))

    def test_a_tempo_no_song_has_falls_back_to_120(self):
        for line in ("TEMPO 0 4 4", "TEMPO nan 0 0", "TEMPO -90 4 4", "TEMPO 1e300 4 4", "TEMPO"):
            pr = self._read("TEMPO 120 4 4", line)
            self.assertEqual(pr.tempo, 120.0, line)
            self.assertEqual(pr.beats_per_bar, 4, line)
        pr = self._read("TEMPO 120 4 4", "TEMPO 0 4 4")
        self.assertTrue(any("no usable tempo" in w for w in pr.warnings), pr.warnings)
        self.assertFalse(any("no usable tempo" in w for w in self._read().warnings))

    def test_a_sample_rate_no_file_has_is_named_by_the_import_and_not_used(self):
        from hypnomix.project import import_project
        for line in ("SAMPLERATE 0", "SAMPLERATE nan", "SAMPLERATE fast"):
            self.assertEqual(self._read("SAMPLERATE 48000", line).sample_rate, 44100, line)
        pr = self._read("SAMPLERATE 48000", "SAMPLERATE -48000")
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out, ignore_errors=True)
        f, rep, _ = import_project.convert(pr.path, out / "S", log=lambda *a: None)
        self.assertIn("not a real one", rep.read_text(encoding="utf-8"))
        self.assertIn('sample-rate="48000"', f.read_text(encoding="utf-8"))          # what the audio uses

    def test_a_folder_depth_that_is_not_a_number_ends_quickly(self):
        import signal
        for line in ("ISBUS 2 nan", "ISBUS 2 -inf", "ISBUS 2 inf", "ISBUS 2 -99999999999"):
            alarm = hasattr(signal, "SIGALRM")
            if alarm:                                # the last one used to loop a hundred billion times
                def late(*a):
                    raise AssertionError(f"{line}: still reading after 20 s")
                was = signal.signal(signal.SIGALRM, late)
                signal.alarm(20)
            try:
                pr = self._read("ISBUS 2 -1", line)
            finally:
                if alarm:
                    signal.alarm(0)
                    signal.signal(signal.SIGALRM, was)
            self.assertEqual([t.name for t in pr.tracks], ["Drums", "Kick", "After"], line)

    def test_item_numbers_that_are_not_numbers(self):
        for old, new in (("FADEIN 1 0.01", "FADEIN nan nan"), ("FADEIN 1 0.01", "FADEIN inf 0.01"),
                         ("SOFFS 0.25", "SOFFS"), ("PT 2 0.5 0", "PT nan nan 0"), ("VOLPAN 0.5 -0.2", "VOLPAN nan inf")):
            pr = self._read(old, new)
            self.assertEqual(len(pr.track("Kick").clips), 1, new)
        c = self._read("POSITION 1.5", "POSITION nan").track("Kick").clips[0]
        self.assertTrue(math.isfinite(c.start))
        c = self._read("LENGTH 2", "LENGTH inf").track("Kick").clips[0]
        self.assertTrue(math.isfinite(c.length) and c.length >= 0)
        c = self._read("LENGTH 2", "LENGTH -3").track("Kick").clips[0]
        self.assertEqual(c.length, 0.0)

    def test_a_file_path_too_long_to_look_up_is_a_missing_file(self):
        for name in ("k" * 5000 + ".wav", "/" + "k" * 5000 + ".wav"):
            pr = self._read('FILE "Audio/kick.wav"', f'FILE "{name}"')
            c = pr.track("Kick").clips[0]
            p = Path(c.takes[c.active].path)
            self.assertLessEqual(len(p.name), 80)
            self.assertFalse(p.exists())

    def test_a_full_path_from_the_other_kind_of_system(self):
        from hypnomix.project import reaper
        self.assertTrue(reaper._foreign("C:/Users/x/Audio/kick.wav", sep="/"))          # a Windows project on a Mac
        self.assertFalse(reaper._foreign("/Users/x/Audio/kick.wav", sep="/"))
        self.assertFalse(reaper._foreign("Audio/kick.wav", sep="/"))
        self.assertTrue(reaper._foreign("/Users/x/Audio/kick.wav", sep="\\"))           # a Mac project on Windows
        self.assertFalse(reaper._foreign("//server/share/kick.wav", sep="\\"))          # a network path is its own
        self.assertFalse(reaper._foreign("C:/Users/x/Audio/kick.wav", sep="\\"))
        self.assertFalse(reaper._foreign("Audio/kick.wav", sep="\\"))
        for full in ("C:\\\\Users\\\\x\\\\Proj\\\\Audio\\\\kick.wav", "/Volumes/Gone/Proj/Audio/kick.wav"):
            pr = self._read('FILE "Audio/kick.wav"', f'FILE "{full}"')
            c = pr.track("Kick").clips[0]
            self.assertTrue(Path(c.takes[c.active].path).is_file(), full)               # found beside the project


class SharedImportWriterGuards(unittest.TestCase):
    """The shared writer: every import but the Live set's own goes through it."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="hx-imp-guard-")).resolve()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        (self.d / "in").mkdir()
        self.wav = self.d / "in" / "a.wav"
        sf.write(self.wav, (0.2 * np.sin(2 * np.pi * 220 * np.arange(SR * 2) / SR)).astype(np.float32), SR)

    def _convert(self, tracks):
        from hypnomix.project import importer
        src = self.d / "in" / "song.src"
        src.write_text("x", encoding="utf-8")
        model = dict(name="Guard", source=src, daw="test", rate=SR, bpm=120.0, tempo=[], num=4, den=4, markers=[],
                     not_carried=[], warnings=[], roots=[self.d / "in"], tracks=tracks)
        return importer.convert(model, self.d / "out", log=lambda *a: None)

    def _region(self, **kw):
        return dict(dict(name="r", file=self.wav, position=0.0, start=0.0, length=1.0, gain=1.0), **kw)

    def test_buses_that_feed_each_other_feed_the_master_instead(self):
        f, rep, w = self._convert([
            dict(name="A", kind="bus", key="a", output="b", regions=[], midi=[]),
            dict(name="B", kind="bus", key="b", output="a", regions=[], midi=[]),
            dict(name="Vox", kind="audio", output="a", regions=[self._region()], midi=[]),
            dict(name="Self", kind="bus", key="s", output="s", regions=[], midi=[])])
        r = rep.read_text(encoding="utf-8")
        self.assertEqual(r.count("back to itself"), 2, r)            # A and B; a bus set to itself was fine before
        routes = {x.get("name"): x for x in ET.parse(f).getroot().iter("Route")}
        into = lambda name: {c.get("other") for io in routes[name].findall("IO") if io.get("direction") == "Input"
                             for c in io.iter("Connection")}
        self.assertTrue({"A/audio_out 1", "B/audio_out 1", "Self/audio_out 1"} <= into("Master"), into("Master"))
        self.assertIn("Vox/audio_out 1", into("A"))                  # what was no loop is kept
        self.assertFalse(any(x.startswith(("A/", "B/")) for x in into("A") | into("B")))

    def test_a_chain_of_buses_that_ends_at_the_master_is_no_loop(self):
        from hypnomix.project import importer
        a, b, c = dict(output="b"), dict(output="c"), dict(output=None)
        buses = dict(a=a, b=b, c=c)
        self.assertFalse(any(importer.Writer._output_loops(t, buses) for t in (a, b, c)))
        c["output"] = "b"                                            # b and c loop; a only feeds the loop
        self.assertEqual([importer.Writer._output_loops(t, buses) for t in (a, b, c)], [False, True, True])

    def test_a_region_whose_file_name_the_system_refuses_is_listed_as_missing(self):
        f, rep, w = self._convert([dict(name="Vox", kind="audio", midi=[], regions=[
            self._region(name="long", file=self.d / "in" / ("k" * 5000 + ".wav")),
            self._region(name="nul", file=self.d / "in" / "a\x00b.wav"),
            self._region(name="good")])])
        self.assertEqual(w.made["regions"], 1)
        self.assertTrue(any("long" in x for x in w.made["missing"]), w.made)
        self.assertTrue(any("nul" in x for x in w.made["missing"] + w.made["outside"]), w.made)

    def test_a_warp_map_with_a_value_that_is_not_a_number_is_placed_at_normal_speed(self):
        f, rep, w = self._convert([dict(name="Vox", kind="audio", midi=[], regions=[
            self._region(name="bent", warp=[(0.0, 0.0), (float("nan"), 1.0)]),
            self._region(name="text", position=2.0, warp=[(0.0, 0.0), ("x", 1.0)])])])
        self.assertEqual(w.made["regions"], 2)
        self.assertEqual(rep.read_text(encoding="utf-8").count("its warp map holds a value that is not a number"), 2)
