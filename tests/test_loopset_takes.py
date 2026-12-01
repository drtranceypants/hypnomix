import contextlib, gzip, io, json, os, re, tempfile, unittest
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import soundfile as sf

from hypnomix.session import loopset as LS
from hypnomix.session import songparts as SP

SR = 44100
BPM = 120.0
BEAT = 60.0 / BPM
START = 1.0                        # clips start one beat after bar 1: not on a bar line
BARS = 16


def kick(rng, bars=BARS, tone=110.0):
    """A clip of `bars` bars whose first sample is beat START of the song: a hit on every bar line and beat 3."""
    n = int(SR * (bars * 4 * BEAT))
    y = np.zeros(n)
    for beat in range(0, bars * 4 + 4):
        t = (beat - START) * BEAT
        if t < 0 or t * SR >= n - 4000 or beat % 2:
            continue
        i = int(t * SR)
        k = np.arange(4000) / SR
        y[i: i + 4000] += 0.8 * np.sin(2 * np.pi * tone * k) * np.exp(-k * 30) * (1 if beat % 4 == 0 else 0.6)
    return y + 0.001 * rng.standard_normal(n)


def pad(rng, bars=BARS):
    n = int(SR * (bars * 4 * BEAT))
    t = np.arange(n) / SR
    y = np.zeros(n)
    for b in range(bars // 4):
        a, z = int(b * 16 * BEAT * SR), min(n, int((b + 1) * 16 * BEAT * SR))
        f = [220.0, 261.63, 220.0, 196.0][b % 4]
        y[a:z] = 0.2 * (np.sin(2 * np.pi * f * t[a:z]) + 0.5 * np.sin(2 * np.pi * f * 1.5 * t[a:z]))
    return y


def structured_song_audio(bpm=BPM, sr=SR):
    """32-bar synthetic pitched track with clear Intro (4b), Verse (4b), Chorus (4b), Verse (4b),
    Chorus (4b), Bridge (4b), Chorus (4b), Outro (4b) separated by chord harmony + energy + timbre."""
    bar_s = 4.0 * 60.0 / bpm
    sections = [
        ("Intro",  [220.0],                0.08, False),   # A3 quiet, pure sine
        ("Verse",  [196.0, 246.94],        0.22, False),   # G3+B3 mid energy
        ("Chorus", [261.63, 329.63, 392.0], 0.65, True),   # C4+E4+G4 loud, bright harmonics
        ("Verse",  [196.0, 246.94],        0.22, False),   # G3+B3 repeated
        ("Chorus", [261.63, 329.63, 392.0], 0.65, True),   # C4+E4+G4 repeated
        ("Bridge", [174.61, 220.0, 293.66], 0.35, False),  # F3+A3+D4 one-off between choruses
        ("Chorus", [261.63, 329.63, 392.0], 0.65, True),   # C4+E4+G4 repeated
        ("Outro",  [220.0],                0.07, False),   # A3 quiet closing
    ]
    n_bars = len(sections) * 4
    n = int(round(n_bars * bar_s * sr))
    y = np.zeros(n, dtype=np.float32)
    t = np.arange(n) / sr
    for idx, (_lbl, freqs, amp, bright) in enumerate(sections):
        a = int(round(idx * 4 * bar_s * sr))
        b = min(n, int(round((idx + 1) * 4 * bar_s * sr)))
        seg_t = t[a:b]
        # Pulsed on beats so there are clean transients/onsets for groove scoring too
        beat_phase = ((seg_t * bpm / 60.0) % 1.0)
        env = 0.35 + 0.65 * np.exp(-beat_phase * 6.0)
        s = np.zeros(b - a, dtype=np.float64)
        for f in freqs:
            s += np.sin(2 * np.pi * f * seg_t)
            if bright:
                s += 0.45 * np.sin(2 * np.pi * (2 * f) * seg_t) + 0.25 * np.sin(2 * np.pi * (3 * f) * seg_t)
        s /= max(1.0, len(freqs))
        y[a:b] = (amp * env * s).astype(np.float32)
    return y, sections


def clip_xml(wav, cid, start, nbeats, name):
    secs = nbeats * BEAT
    return (f'<AudioClip Id="{cid}" Time="{start}"><LomId Value="0"/><CurrentStart Value="{start}"/>'
            f'<CurrentEnd Value="{start + nbeats}"/><Loop><LoopStart Value="0"/><LoopEnd Value="{secs}"/>'
            f'<StartRelative Value="0"/><LoopOn Value="false"/><OutMarker Value="{secs}"/><HiddenLoopStart Value="0"/>'
            f'<HiddenLoopEnd Value="{secs}"/></Loop><Name Value="{name}"/><Disabled Value="false"/><IsWarped Value="false"/>'
            '<WarpMode Value="0"/><SampleVolume Value="1"/><WarpMarkers><WarpMarker Id="0" SecTime="0" BeatTime="0"/></WarpMarkers>'
            '<Fades><FadeInLength Value="0"/><FadeOutLength Value="0"/></Fades>'
            f'<SampleRef><FileRef><Path Value="{wav}"/><RelativePath Value="{Path(wav).name}"/><OriginalFileSize Value="1"/>'
            '<OriginalCrc Value="0"/></FileRef><LastModDate Value="0"/><DefaultDuration Value="1"/>'
            '<DefaultSampleRate Value="44100"/></SampleRef></AudioClip>')


def midi_clip_xml(notes, cid, start, nbeats, name):
    """notes = [(pitch, clip_beat, dur, vel)]."""
    by_key = {}
    for p, s, d, v in notes:
        by_key.setdefault(int(p), []).append((float(s), float(d), int(v)))
    kts = []
    nid = 1
    for ki, pitch in enumerate(sorted(by_key)):
        evs = []
        for s, d, v in sorted(by_key[pitch]):
            evs.append(f'<MidiNoteEvent Time="{s}" Duration="{d}" Velocity="{v}" OffVelocity="64" '
                       f'Probability="1" IsEnabled="true" NoteId="{nid}"/>')
            nid += 1
        kts.append(f'<KeyTrack Id="{ki}"><Notes>{"".join(evs)}</Notes><MidiKey Value="{pitch}"/></KeyTrack>')
    return (f'<MidiClip Id="{cid}" Time="{start}"><LomId Value="0"/><CurrentStart Value="{start}"/>'
            f'<CurrentEnd Value="{start + nbeats}"/><Loop><LoopStart Value="0"/><LoopEnd Value="{nbeats}"/>'
            f'<StartRelative Value="0"/><LoopOn Value="false"/><OutMarker Value="{nbeats}"/><HiddenLoopStart Value="0"/>'
            f'<HiddenLoopEnd Value="{nbeats}"/></Loop><Name Value="{name}"/><Disabled Value="false"/>'
            f'<Notes><KeyTracks>{"".join(kts)}</KeyTracks></Notes></MidiClip>')


NSCENE = 3


def make_set(path, wavs, midi_tracks=None, nbeats=BARS * 4, nscene=NSCENE, clip_start=START):
    """wavs: {track: ([main clip wavs], [lane clip wavs])}.
    midi_tracks: {track: ([main clip notes_list], [lane clip notes_list])}."""
    slots = "".join(f'<ClipSlot Id="{i}"><LomId Value="0"/><ClipSlot><Value/></ClipSlot><HasStop Value="true"/></ClipSlot>'
                    for i in range(nscene))

    def audio_track(tid, name, base, main, lane):
        ev = "".join(clip_xml(w, i + 1, clip_start + i * (nbeats + 8), nbeats, "Audio") for i, w in enumerate(main))
        tl = "".join(f'<TakeLane Id="{i}"><LomId Value="0"/><ClipAutomation><Events>{clip_xml(w, 1, clip_start, nbeats, "take")}'
                     '</Events></ClipAutomation></TakeLane>' for i, w in enumerate(lane))
        return (f'<AudioTrack Id="{tid}"><Name><EffectiveName Value="{name}"/><UserName Value="{name}"/></Name>'
                f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><TakeLanes><TakeLanes>{tl}'
                f'</TakeLanes></TakeLanes><DeviceChain><AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>'
                f'<Mixer><Volume><Manual Value="1"/><AutomationTarget Id="{base}"/></Volume>'
                f'<Pan><Manual Value="0"/><AutomationTarget Id="{base + 1}"/></Pan>'
                f'<Speaker><Manual Value="true"/><AutomationTarget Id="{base + 2}"/></Speaker><Sends/></Mixer>'
                f'<MainSequencer><Sample><ArrangerAutomation><Events>{ev}</Events></ArrangerAutomation></Sample>'
                f'<ClipSlotList>{slots}</ClipSlotList></MainSequencer><DeviceChain><Devices/></DeviceChain></DeviceChain></AudioTrack>')

    def midi_track(tid, name, base, main, lane):
        ev = "".join(midi_clip_xml(ns, i + 1, clip_start + i * (nbeats + 8), nbeats, "MidiTake") for i, ns in enumerate(main))
        tl = "".join(f'<TakeLane Id="{i}"><LomId Value="0"/><ClipAutomation><Events>{midi_clip_xml(ns, 1, clip_start, nbeats, "take")}'
                     '</Events></ClipAutomation></TakeLane>' for i, ns in enumerate(lane))
        return (f'<MidiTrack Id="{tid}"><Name><EffectiveName Value="{name}"/><UserName Value="{name}"/></Name>'
                f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><TakeLanes><TakeLanes>{tl}'
                f'</TakeLanes></TakeLanes><DeviceChain><AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>'
                f'<Mixer><Volume><Manual Value="1"/><AutomationTarget Id="{base}"/></Volume>'
                f'<Pan><Manual Value="0"/><AutomationTarget Id="{base + 1}"/></Pan>'
                f'<Speaker><Manual Value="true"/><AutomationTarget Id="{base + 2}"/></Speaker><Sends/></Mixer>'
                f'<MainSequencer><ClipTimeable><ArrangerAutomation><Events>{ev}</Events></ArrangerAutomation></ClipTimeable>'
                f'<ClipSlotList>{slots}</ClipSlotList></MainSequencer><DeviceChain><Devices/></DeviceChain></DeviceChain></MidiTrack>')

    scenes = "".join(f'<Scene Id="{i}"><Name Value=""/><Annotation Value=""/><Color Value="-1"/><Tempo Value="120"/>'
                     '<TimeSignatureId Value="201"/><LomId Value="0"/></Scene>' for i in range(nscene))
    t_parts = []
    idx = 0
    for n, (m, l) in (wavs or {}).items():
        t_parts.append(audio_track(10 + idx, n, 100 + 20 * idx, m, l))
        idx += 1
    for n, (m, l) in (midi_tracks or {}).items():
        t_parts.append(midi_track(10 + idx, n, 100 + 20 * idx, m, l))
        idx += 1
    xml = ('<?xml version="1.0" encoding="UTF-8"?><Ableton MajorVersion="5" MinorVersion="12.0_12000" Creator="Ableton Live 12.0">'
           f'<LiveSet><NextPointeeId Value="1000"/><Tracks>{"".join(t_parts)}</Tracks>'
           f'<MainTrack><Name><EffectiveName Value="Main"/></Name><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
           f'<Mixer><Volume><Manual Value="1"/><AutomationTarget Id="900"/></Volume><Pan><Manual Value="0"/><AutomationTarget Id="901"/></Pan>'
           f'<Speaker><Manual Value="true"/><AutomationTarget Id="902"/></Speaker><Sends/>'
           f'<Tempo><Manual Value="{BPM}"/><AutomationTarget Id="903"/></Tempo></Mixer>'
           f'<MainSequencer><ClipSlotList>{slots}</ClipSlotList></MainSequencer><DeviceChain><Devices/></DeviceChain></DeviceChain></MainTrack>'
           f'<Scenes>{scenes}</Scenes></LiveSet></Ableton>')
    with gzip.open(path, "wb") as f:
        f.write(xml.encode())


class LoopSetTakes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = os.environ.get("HYPNOMIX_NO_CACHE")
        os.environ["HYPNOMIX_NO_CACHE"] = "1"
        cls.td = tempfile.TemporaryDirectory()
        d = cls.d = Path(cls.td.name)
        rng = np.random.default_rng(3)
        w = {}
        for name, fn in (("k1", lambda: kick(rng)), ("k2", lambda: kick(rng, tone=90.0)), ("p1", lambda: pad(rng)),
                         ("p2", lambda: pad(rng))):
            w[name] = d / f"{name}.wav"
            sf.write(str(w[name]), fn(), SR, subtype="PCM_16")
        cls.src = d / "Song.als"
        make_set(cls.src, {"Kick": ([w["k1"]], [w["k2"]]), "Pad": ([w["p1"]], [w["p2"]])})
        cls.before = cls.src.read_bytes()
        cls.run_kw = dict(per_track=3, bars=(2, 4), variations=2, combos=6, seed=5, log=lambda *a: None)
        with contextlib.redirect_stdout(io.StringIO()):
            cls.res, cls.out = LS.run_takes(cls.src, out=d / "out", **cls.run_kw)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()
        if cls._env is None:
            os.environ.pop("HYPNOMIX_NO_CACHE", None)
        else:
            os.environ["HYPNOMIX_NO_CACHE"] = cls._env

    def test_takes_from_main_lane_and_take_lanes(self):
        self.assertEqual([t["name"] for t in self.res["tracks"]], ["Kick", "Pad"])
        self.assertTrue(all(t["takes"] == 2 for t in self.res["tracks"]))

    def test_picks_on_bar_lines_and_have_parts_and_scores(self):
        for t in self.res["tracks"]:
            self.assertEqual(len(t["picks"]), 3)
            for c in t["picks"]:
                self.assertIn(c["bars"], (2, 4))
                self.assertGreaterEqual(c["abs_bar"], 1)
                self.assertIn(c["part"], SP.PART_NAMES)
                y, sr = sf.read(c["file"])
                self.assertAlmostEqual(len(y) / sr, c["bars"] * 4 * BEAT, delta=0.06)
            for a in t["picks"]:                          # none overlapping inside a take
                for b in t["picks"]:
                    if a is not b and a["take"] == b["take"]:
                        self.assertTrue(a["abs_bar"] + a["bars"] <= b["abs_bar"] or b["abs_bar"] + b["bars"] <= a["abs_bar"])
        kick_pick = self.res["tracks"][0]["picks"][0]
        self.assertIsNone(kick_pick["tune_score"])        # drums skip pitch score
        self.assertIsNotNone(kick_pick["timing_score"])
        pad_pick = self.res["tracks"][1]["picks"][0]
        self.assertIsNotNone(pad_pick["tune_score"])      # pitched pad has tune score
        y, sr = sf.read(kick_pick["file"])
        self.assertGreater(float(np.abs(y[: int(0.02 * sr)]).max()), 0.3)       # the first downbeat hit starts the loop
        md = (self.out / "LOOPSET.md").read_text(encoding="utf-8")
        self.assertIn("| tune | timing |", md)
        self.assertIn("## Session Scenes", md)

    def test_combos_same_length_distinct(self):
        loops = {l["id"]: l for t in self.res["tracks"] for l in t["loops"]}
        self.assertEqual(len(self.res["combos"]), 6)
        keys = set()
        for c in self.res["combos"]:
            used = [loops[v] for v in c["slots"].values() if v]
            self.assertGreaterEqual(len(used), 2)
            self.assertEqual({l["bars"] for l in used}, {c["bars"]})
            keys.add(tuple(sorted(c["slots"].items(), key=lambda kv: kv[0])))
        self.assertEqual(len(keys), 6)

    def test_deterministic_per_seed(self):
        with contextlib.redirect_stdout(io.StringIO()):
            again, _ = LS.run_takes(self.src, out=self.d / "out2", **self.run_kw)
            other, _ = LS.run_takes(self.src, out=self.d / "out3", **dict(self.run_kw, seed=6))
        self.assertEqual(again["combos"], self.res["combos"])
        self.assertEqual(again["scenes"], self.res["scenes"])
        self.assertNotEqual(other["combos"], self.res["combos"])

    def test_tracks_filter(self):
        with contextlib.redirect_stdout(io.StringIO()):
            r, _ = LS.run_takes(self.src, tracks=["pad"], out=self.d / "out4", **self.run_kw)
        self.assertEqual([t["name"] for t in r["tracks"]], ["Pad"])

    def test_apply_default_8_rows_and_custom_rows_n(self):
        dst8 = self.d / "Song (loops 8).als"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            LS.main(["--takes", str(self.src), "--tracks", "Kick,Pad", "--per-track", "3", "--bars", "2,4", "--variations", "2",
                     "--combos", "6", "--seed", "5", "--out", str(self.d / "out5"), "--apply", str(dst8)])
        self.assertEqual(self.src.read_bytes(), self.before)
        root = ET.fromstring(gzip.open(dst8).read())
        names = [t.find("./Name/EffectiveName").get("Value") for t in root.find(".//Tracks")]
        self.assertEqual(names, ["Kick", "Kick loops", "Pad", "Pad loops"])
        scenes = root.find(".//Scenes")
        self.assertEqual(len(scenes), 8)                  # 8 rows by default (grew automatically from 3)
        sn = [s.find("./Name").get("Value") for s in scenes]
        # Scene names look like "Chorus 1 · 4b" and never contain accidental BPM text
        for name in sn:
            self.assertRegex(name, r"^(Intro|Verse|Chorus|Bridge|Outro) \d+(?: v\d+)? · \d+b$")
            self.assertNotIn("BPM", name.upper())
        # Rows are ordered by song part
        order_vals = [SP.PART_ORDER[name.split()[0]] for name in sn]
        self.assertEqual(order_vals, sorted(order_vals))
        self.assertEqual(len({s.get("Id") for s in scenes}), len(scenes))
        for lst in root.iter("ClipSlotList"):
            self.assertEqual(len(lst), 8)

        # Custom --rows 12 adds more scene rows automatically
        dst12 = self.d / "Song (loops 12).als"
        with contextlib.redirect_stdout(io.StringIO()):
            LS.main(["--takes", str(self.src), "--tracks", "Kick,Pad", "--per-track", "3", "--bars", "2,4", "--variations", "2",
                     "--combos", "6", "--rows", "12", "--seed", "5", "--out", str(self.d / "out12"), "--apply", str(dst12)])
        root12 = ET.fromstring(gzip.open(dst12).read())
        self.assertEqual(len(root12.find(".//Scenes")), 12)
        for lst in root12.iter("ClipSlotList"):
            self.assertEqual(len(lst), 12)

        with self.assertRaises(SystemExit):                 # never overwrites
            LS.main(["--takes", str(self.src), "--out", str(self.d / "out6"), "--apply", str(dst8)])

    def test_json_summary_stdout(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            LS.main(["--takes", str(self.src), "--per-track", "3", "--bars", "2,4", "--variations", "1",
                     "--combos", "4", "--rows", "8", "--seed", "5", "--out", str(self.d / "out_json"), "--json"])
        j = json.loads(buf.getvalue())
        self.assertEqual(j["mode"], "takes")
        self.assertEqual(j["rows"], 8)
        self.assertEqual(len(j["scenes"]), 8)
        self.assertEqual([t["name"] for t in j["tracks"]], ["Kick", "Pad"])
        self.assertTrue(all("part" in sc and "name" in sc and "slots" in sc for sc in j["scenes"]))
        self.assertIsNone(j["applied"])


class SongPartsAndScoring(unittest.TestCase):
    def test_detect_intro_verse_chorus_bridge_outro(self):
        y, expected = structured_song_audio()
        res = SP.detect_audio(y, SR, BPM, 0.0, 4, nbars=32)
        bars = res["bars"]
        self.assertEqual(len(bars), 32)
        for idx, (part, *_rest) in enumerate(expected):
            self.assertEqual(SP.window_part(bars, idx * 4, 4), part, f"block {idx} expected {part}, got {bars[idx*4:idx*4+4]}")
        # Scene name formatting has no BPM text
        nm = SP.scene_name("Chorus", 1, 4)
        self.assertEqual(nm, "Chorus 1 · 4b")
        self.assertNotIn("BPM", nm.upper())

    def test_tune_score_prefers_in_tune_over_sharp_window(self):
        bar_s = 4.0 * BEAT
        n_bars = 8
        n = int(round(n_bars * bar_s * SR))
        t = np.arange(n) / SR
        y = np.zeros(n, dtype=np.float32)
        split = int(round(6 * bar_s * SR))
        # Bars 1-6: steady A3 (220 Hz); Bars 7-8: 38 cents sharp (~224.88 Hz)
        y[:split] = 0.4 * np.sin(2 * np.pi * 220.0 * t[:split])
        y[split:] = 0.4 * np.sin(2 * np.pi * (220.0 * (2 ** (38.0 / 1200.0))) * t[split:])
        pf = SP.audio_pitch_frames(y, SR)
        sc_good, cents_good = SP.window_tune_score(pf, 0.0, 4 * bar_s)
        sc_bad, cents_bad = SP.window_tune_score(pf, 6 * bar_s, 8 * bar_s)
        self.assertIsNotNone(sc_good)
        self.assertIsNotNone(sc_bad)
        self.assertLess(cents_good, 5.0)
        self.assertGreater(cents_bad, 25.0)
        self.assertGreater(sc_good, sc_bad + 0.35)

    def test_tune_score_relative_to_tracks_own_tuning_off_a440(self):
        # Track tuned flat to A=432 Hz (~-31.8 cents off A440) for 6 bars, drifting +38 cents in bars 7-8.
        # Against the track's own median tuning, the -31.8c bars should score near 1.0, not be penalized.
        bar_s = 4.0 * BEAT
        n_bars = 8
        n = int(round(n_bars * bar_s * SR))
        t = np.arange(n) / SR
        y = np.zeros(n, dtype=np.float32)
        split = int(round(6 * bar_s * SR))
        f_base = 216.0                                     # A3 at A4=432 Hz (~-31.8c from A440)
        f_drift = f_base * (2 ** (38.0 / 1200.0))          # +38c away from track's own tuning
        y[:split] = 0.4 * np.sin(2 * np.pi * f_base * t[:split])
        y[split:] = 0.4 * np.sin(2 * np.pi * f_drift * t[split:])
        pf = SP.audio_pitch_frames(y, SR)
        ref = SP.tune_reference(pf[1])
        self.assertLess(abs(ref - (-31.8)), 4.0)
        sc_steady, cents_steady = SP.window_tune_score(pf, 0.0, 4 * bar_s, ref_cents=ref)
        sc_drift, cents_drift = SP.window_tune_score(pf, 6 * bar_s, 8 * bar_s, ref_cents=ref)
        self.assertGreater(sc_steady, 0.90)
        self.assertLess(cents_steady, 3.0)
        self.assertGreater(cents_drift, 28.0)
        self.assertGreater(sc_steady, sc_drift + 0.45)

    def test_periodic_looped_material_collapses_to_one_section(self):
        # 32-bar strictly periodic 8-bar loop: 4 bars chord A + 4 bars chord B repeated 4 times (ABABABAB).
        # Should regroup with block=8 and treat as one section, not alternating Chorus/Verse every 4 bars.
        notes = []
        for rep in range(4):
            base_bar = rep * 8
            for b in range(4):
                t0 = (base_bar + b) * 4.0
                for p in (48, 52, 55):
                    notes.append((p, t0, 3.5, 110))
            for b in range(4, 8):
                t0 = (base_bar + b) * 4.0
                for p in (41, 45, 50):
                    notes.append((p, t0, 3.5, 70))
        res = SP.detect_midi(notes, bpb=4, nbars=32, start_beat=0.0)
        self.assertEqual(len(res["sections"]), 1)
        self.assertEqual(len(set(res["bars"])), 1)

    def test_timing_score_measures_own_groove_not_rigid_grid(self):
        # Consistent swung / laid-back groove (+0.04 beats = +20 ms on every off-beat 8th) in bars 0..3,
        # vs erratic jitter in bars 4..7
        spb = 60.0 / BPM
        rng = np.random.default_rng(11)
        beats = []
        for bar in range(8):
            for step in range(0, 8):
                base = bar * 4.0 + step * 0.5
                swing = 0.04 if (step % 2 == 1) else 0.0
                if bar < 6:
                    beats.append(base + swing)
                else:
                    beats.append(base + swing + float(rng.choice([-0.08, 0.08])))
        tmpl = SP.groove_template(beats, bpb=4)
        sc_groove, ms_groove = SP.window_timing_score(beats, tmpl, spb, 0.0, 16.0)
        sc_jitter, ms_jitter = SP.window_timing_score(beats, tmpl, spb, 24.0, 32.0)
        self.assertGreater(sc_groove, 0.95)
        self.assertLess(ms_groove, 2.0)
        self.assertLess(sc_jitter, 0.4)
        self.assertGreater(ms_jitter, 25.0)


class MidiTakesMode(unittest.TestCase):
    def test_fix_midi_edges_first_note_nudge_human_feel_and_tail_trim(self):
        # 2-bar loop: beats 8.0..16.0 (length 8.0 beats)
        # - First note at 8.12 (0.12 beats late, within 1/16 = 0.25) -> nudged to 0.0!
        # - Interior notes at 9.07, 10.43, 12.19 (human micro-timing) -> NEVER quantised!
        # - Final note at 15.50 with dur 1.25 (crosses 16.0) -> trimmed cleanly below 8.0!
        notes = [
            (48, 8.12, 0.50, 100),
            (55, 9.07, 0.45, 92),
            (52, 10.43, 0.60, 88),
            (50, 12.19, 0.50, 95),
            (48, 15.50, 1.25, 104),
        ]
        ed = LS.fix_midi_edges(notes, 8.0, 16.0)
        self.assertEqual(ed["nudged"], 1)
        self.assertEqual(ed["shortened"], 1)
        self.assertIn("first_note_nudged", ed["flags"])
        self.assertIn("tail_trimmed", ed["flags"])
        out = ed["notes"]
        self.assertEqual(len(out), 5)
        # First note landed on 0.0
        self.assertEqual(out[0][1], 0.0)
        # Interior notes kept their EXACT unquantised offsets
        self.assertAlmostEqual(out[1][1], 1.07, places=5)
        self.assertAlmostEqual(out[2][1], 2.43, places=5)
        self.assertAlmostEqual(out[3][1], 4.19, places=5)
        # Crossing tail trimmed strictly before 8.0
        self.assertAlmostEqual(out[4][1], 7.50, places=5)
        self.assertLess(out[4][1] + out[4][2], 8.0)

        # First note FURTHER than 1/16 (> 0.25 beats, e.g. rest on beat 1 -> starts at +0.50): NOT nudged!
        syncopated = [(60, 8.50, 0.5, 90), (64, 9.50, 0.5, 90)]
        ed2 = LS.fix_midi_edges(syncopated, 8.0, 16.0)
        self.assertEqual(ed2["nudged"], 0)
        self.assertAlmostEqual(ed2["notes"][0][1], 0.50, places=5)

    def test_midi_takes_end_to_end_with_parts_and_apply(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        d = Path(td.name)

        # 24-bar MIDI take: Verse (4b) -> Chorus (4b) -> Verse (4b) -> Chorus (4b) -> Bridge (4b) -> Chorus (4b)
        # Includes a slightly late first note (+0.10 beats) on bar starts and a sustaining note crossing bar ends
        midi_notes = []
        blocks = [
            ([43, 47], 65),       # Verse: G2+B2 softer
            ([48, 52, 55], 115),  # Chorus: C3+E3+G3 louder, denser
            ([43, 47], 65),       # Verse
            ([48, 52, 55], 115),  # Chorus
            ([41, 45, 50], 85),   # Bridge: F2+A2+D3
            ([48, 52, 55], 115),  # Chorus
        ]
        for b_idx, (pitches, vel) in enumerate(blocks):
            for bar_off in range(4):
                bar = b_idx * 4 + bar_off
                b0 = bar * 4.0
                # Slightly late downbeat (within 1/16 = 0.25) on bar 0 of each 4-bar block
                midi_notes.append((pitches[0], b0 + (0.10 if bar_off == 0 else 0.0), 0.75, vel))
                # Unquantised interior groove hit (+0.07 beats lay-back)
                midi_notes.append((pitches[-1], b0 + 1.07, 0.50, vel))
                midi_notes.append((pitches[0], b0 + 2.02, 0.75, vel))
                if len(pitches) >= 3:
                    midi_notes.append((pitches[1], b0 + 2.57, 0.40, vel))
                # Sustaining note on beat 4 crossing the bar end (+0.85 dur -> crosses +4.0!)
                midi_notes.append((pitches[-1], b0 + 3.50, 0.85, vel))

        src = d / "MidiSong.als"
        make_set(src, {}, midi_tracks={"SynthBass": ([midi_notes], [])}, nbeats=24 * 4, nscene=2, clip_start=0.0)
        dst = d / "MidiSong (loopset).als"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            LS.main(["--takes", str(src), "--per-track", "6", "--bars", "4", "--rows", "8",
                     "--out", str(d / "out_midi"), "--apply", str(dst), "--json"])
        j = json.loads(buf.getvalue())
        self.assertEqual(len(j["tracks"]), 1)
        tr = j["tracks"][0]
        self.assertEqual(tr["name"], "SynthBass")
        self.assertEqual(tr["kind"], "midi")
        parts_found = {p["part"] for p in tr["picks"]}
        self.assertIn("Chorus", parts_found)
        self.assertIn("Verse", parts_found)
        self.assertIn("Bridge", parts_found)
        # Verify edge fixes actually happened on picks
        for p in tr["picks"]:
            self.assertTrue(Path(p["file"]).is_file())
            self.assertTrue(p["file"].endswith(".mid"))
            self.assertEqual(p["notes"][0][1], 0.0)          # first note nudged onto clip start
            # Interior note kept its human +0.07 beat offset (never quantised)
            interior_starts = [n[1] for n in p["notes"] if 1.0 < n[1] < 1.2]
            self.assertTrue(any(abs(x - 1.07) < 1e-4 for x in interior_starts))
            # No note crosses the 16-beat loop end
            self.assertTrue(all(n[1] + n[2] < p["bars"] * 4.0 for n in p["notes"]))

        # Verify written Live set has cloned MidiTrack, 8 scenes, and looping MidiClips
        root = ET.fromstring(gzip.open(dst).read())
        self.assertEqual(len(root.find(".//Scenes")), 8)
        mtracks = [t for t in root.find(".//Tracks") if t.tag == "MidiTrack"]
        self.assertEqual([t.find("./Name/EffectiveName").get("Value") for t in mtracks], ["SynthBass", "SynthBass loops"])
        loop_tr = mtracks[1]
        mclips = loop_tr.findall("./DeviceChain/MainSequencer/ClipSlotList/ClipSlot/ClipSlot/Value/MidiClip")
        self.assertGreaterEqual(len(mclips), 3)
        for mc in mclips:
            self.assertEqual(mc.find("./Loop/LoopOn").get("Value"), "true")
            self.assertGreater(len(mc.findall(".//MidiNoteEvent")), 0)
        # Scene names ordered by song part (Verse -> Chorus -> Bridge)
        sc_names = [s.find("./Name").get("Value") for s in root.find(".//Scenes") if s.find("./Name").get("Value")]
        sc_orders = [SP.PART_ORDER[nm.split()[0]] for nm in sc_names]
        self.assertEqual(sc_orders, sorted(sc_orders))

    def test_fix_midi_edges_nearest_onset_and_pickup_protection(self):
        # Pickup at 7.80 (-0.20) when a note ALREADY sits on 8.00 (0.0): nudge NOTHING, drop pickup!
        notes = [
            (48, 7.80, 0.15, 80, 10),
            (52, 8.00, 0.50, 100, 11),
            (55, 9.10, 0.50, 95, 12),
        ]
        ed = LS.fix_midi_edges(notes, 8.0, 16.0)
        self.assertEqual(ed["nudged"], 0)
        self.assertNotIn("first_note_nudged", ed["flags"])
        self.assertEqual([(p, s) for p, s, _, _ in ed["notes"]], [(52, 0.0), (55, 1.1)])
        self.assertEqual(ed["note_ids"], [11, 12])

        # Pickup at 7.80 (-0.20) vs slightly late downbeat at 8.05 (+0.05): nudge +0.05, drop -0.20!
        notes2 = [
            (48, 7.80, 0.15, 80, 20),
            (52, 8.05, 0.50, 100, 21),
            (55, 9.10, 0.50, 95, 22),
        ]
        ed2 = LS.fix_midi_edges(notes2, 8.0, 16.0)
        self.assertEqual(ed2["nudged"], 1)
        self.assertEqual([(p, s) for p, s, _, _ in ed2["notes"]], [(52, 0.0), (55, 1.1)])
        self.assertEqual(ed2["note_ids"], [21, 22])

        # Early downbeat chord at -0.05 and -0.04 with no note at 0.0: both nudged to 0.0
        notes3 = [(48, 7.95, 0.50, 90, 30), (52, 7.96, 0.50, 92, 31), (55, 9.0, 0.50, 95, 32)]
        ed3 = LS.fix_midi_edges(notes3, 8.0, 16.0)
        self.assertEqual(ed3["nudged"], 2)
        self.assertEqual([(p, s) for p, s, _, _ in ed3["notes"]], [(48, 0.0), (52, 0.0), (55, 1.0)])
        self.assertEqual(ed3["note_ids"], [30, 31, 32])

    def test_clone_midi_track_renumbers_controller_targets_unique_below_next_pointee(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        d = Path(td.name)
        src = d / "Controllers.als"
        # Build a MidiTrack with ControllerTargets.0..5, AutomationTarget, ModulationTarget, Pointee,
        # and an internal PointeeId reference.
        notes = [(60, b * 1.0, 0.5, 100) for b in range(32)]
        mc = midi_clip_xml(notes, 1, 0.0, 32.0, "Pad")
        slots = "".join(f'<ClipSlot Id="{i}"><LomId Value="0"/><ClipSlot><Value/></ClipSlot><HasStop Value="true"/></ClipSlot>' for i in range(4))
        ctrls = "".join(f'<ControllerTargets.{i} Id="{200 + i}"/>' for i in range(6))
        scenes = "".join(f'<Scene Id="{i}"><Name Value=""/><Annotation Value=""/><Color Value="-1"/><Tempo Value="120"/>'
                         '<TimeSignatureId Value="201"/><LomId Value="0"/></Scene>' for i in range(4))
        xml = ('<?xml version="1.0" encoding="UTF-8"?><Ableton MajorVersion="5" MinorVersion="12.0_12000" Creator="Ableton Live 12.0">'
               f'<LiveSet><NextPointeeId Value="500"/><Tracks>'
               f'<MidiTrack Id="10"><Name><EffectiveName Value="MPE Pad"/><UserName Value="MPE Pad"/></Name>'
               f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><TakeLanes><TakeLanes/></TakeLanes>'
               f'<DeviceChain><AudioOutputRouting><Target Value="AudioOut/Main"/></AudioOutputRouting>'
               f'<Mixer><Volume><Manual Value="1"/><AutomationTarget Id="100"/><ModulationTarget Id="101"/></Volume>'
               f'<Pan><Manual Value="0"/><AutomationTarget Id="102"/></Pan>'
               f'<Speaker><Manual Value="true"/><AutomationTarget Id="103"/></Speaker><Sends/></Mixer>'
               f'<MainSequencer><Pointee Id="104"/><MidiControllers>{ctrls}</MidiControllers>'
               f'<ClipTimeable><ArrangerAutomation><Events>{mc}</Events></ArrangerAutomation></ClipTimeable>'
               f'<ClipSlotList>{slots}</ClipSlotList></MainSequencer>'
               f'<DeviceChain><Devices><Instrument><Ref><PointeeId Value="203"/></Ref></Instrument></Devices></DeviceChain>'
               f'</DeviceChain></MidiTrack></Tracks>'
               f'<MainTrack><Name><EffectiveName Value="Main"/></Name><AutomationEnvelopes><Envelopes/></AutomationEnvelopes>'
               f'<DeviceChain><Mixer><Volume><Manual Value="1"/><AutomationTarget Id="400"/></Volume>'
               f'<Pan><Manual Value="0"/><AutomationTarget Id="401"/></Pan><Speaker><Manual Value="true"/><AutomationTarget Id="402"/></Speaker>'
               f'<Sends/><Tempo><Manual Value="120"/><AutomationTarget Id="403"/></Tempo></Mixer>'
               f'<MainSequencer><ClipSlotList>{slots}</ClipSlotList></MainSequencer><DeviceChain><Devices/></DeviceChain></DeviceChain></MainTrack>'
               f'<Scenes>{scenes}</Scenes></LiveSet></Ableton>')
        with gzip.open(src, "wb") as f:
            f.write(xml.encode())
        dst = d / "Controllers (loopset).als"
        with contextlib.redirect_stdout(io.StringIO()):
            LS.main(["--takes", str(src), "--per-track", "3", "--bars", "4", "--rows", "4",
                     "--out", str(d / "out_ctrl"), "--apply", str(dst)])
        root = ET.fromstring(gzip.open(dst).read())
        npi = int(root.find(".//NextPointeeId").get("Value"))
        seen = []
        for e in root.iter():
            if (re.search(r"Targets?(\.\d+)?$", e.tag) or e.tag == "Pointee") and (e.get("Id") or "").isdigit():
                seen.append(int(e.get("Id")))
        self.assertEqual(len(seen), len(set(seen)), f"duplicate pointee IDs: {seen}")
        self.assertTrue(all(pid < npi for pid in seen), f"pointee ID >= NextPointeeId ({npi}): {seen}")
        # Verify cloned MidiTrack's ControllerTargets.3 was renumbered and internal PointeeId remapped
        mtracks = [t for t in root.find(".//Tracks") if t.tag == "MidiTrack"]
        self.assertEqual(len(mtracks), 2)
        orig_ct3 = mtracks[0].find(".//ControllerTargets.3").get("Id")
        clone_ct3 = mtracks[1].find(".//ControllerTargets.3").get("Id")
        self.assertNotEqual(orig_ct3, clone_ct3)
        self.assertEqual(mtracks[1].find(".//Instrument/Ref/PointeeId").get("Value"), clone_ct3)

    def test_session_midi_clip_carries_mpe_for_kept_notes_and_updates_note_id_generator(self):
        # Source clip with 4 notes (NoteId 1..4) and MPE PerNoteEventLists on NoteIds 1, 2, 3, 4.
        # Only notes at beats 16..32 (NoteIds 3 and 4) survive a 4-bar cut at bars 5..8!
        clip_xml_s = (
            '<MidiClip Id="1" Time="0"><LomId Value="0"/><CurrentStart Value="0"/><CurrentEnd Value="32"/>'
            '<Loop><LoopStart Value="0"/><LoopEnd Value="32"/><StartRelative Value="0"/><LoopOn Value="false"/>'
            '<OutMarker Value="32"/><HiddenLoopStart Value="0"/><HiddenLoopEnd Value="32"/></Loop>'
            '<Name Value="MPE Pad"/><Disabled Value="false"/>'
            '<Notes><KeyTracks>'
            '<KeyTrack Id="0"><Notes>'
            '<MidiNoteEvent Time="0.0" Duration="4.0" Velocity="80" OffVelocity="0" IsEnabled="true" NoteId="1"/>'
            '<MidiNoteEvent Time="16.0" Duration="4.0" Velocity="90" OffVelocity="0" IsEnabled="true" NoteId="3"/>'
            '</Notes><MidiKey Value="60"/></KeyTrack>'
            '<KeyTrack Id="1"><Notes>'
            '<MidiNoteEvent Time="4.0" Duration="4.0" Velocity="85" OffVelocity="0" IsEnabled="true" NoteId="2"/>'
            '<MidiNoteEvent Time="20.0" Duration="4.0" Velocity="95" OffVelocity="0" IsEnabled="true" NoteId="4"/>'
            '</Notes><MidiKey Value="64"/></KeyTrack>'
            '</KeyTracks>'
            '<PerNoteEventStore><EventLists>'
            '<PerNoteEventList Id="10" NoteId="1" CC="74"><Events><PerNoteEvent TimeOffset="0" Value="10"/></Events></PerNoteEventList>'
            '<PerNoteEventList Id="11" NoteId="2" CC="-2"><Events><PerNoteEvent TimeOffset="0.5" Value="20"/></Events></PerNoteEventList>'
            '<PerNoteEventList Id="12" NoteId="3" CC="74"><Events>'
            '<PerNoteEvent TimeOffset="0" Value="46"/>'
            '<PerNoteEvent TimeOffset="0.25" Value="88" CurveControl1X="0" CurveControl1Y="0.8"/>'
            '</Events></PerNoteEventList>'
            '<PerNoteEventList Id="13" NoteId="4" CC="-2"><Events><PerNoteEvent TimeOffset="0.1" Value="120"/></Events></PerNoteEventList>'
            '</EventLists></PerNoteEventStore>'
            '<NoteIdGenerator><NextId Value="5"/></NoteIdGenerator></Notes></MidiClip>'
        )
        tpl = ET.fromstring(clip_xml_s)
        extracted = LS.extract_midi_notes(tpl)
        self.assertEqual([n[4] for n in extracted], [1, 2, 3, 4])
        ed = LS.fix_midi_edges(extracted, 16.0, 32.0)
        self.assertEqual(ed["note_ids"], [3, 4])

        out_clip = LS.session_midi_clip(tpl, ed["notes"], "Cut", 16.0, note_ids=ed["note_ids"])
        out_nids = {int(e.get("NoteId")) for e in out_clip.findall(".//MidiNoteEvent")}
        self.assertEqual(out_nids, {1, 2})
        # NoteIdGenerator/NextId == max(NoteId) + 1 == 3
        self.assertEqual(out_clip.find("./Notes/NoteIdGenerator/NextId").get("Value"), "3")
        # PerNoteEventStore carries ONLY the 2 kept notes' MPE lists with remapped NoteIds 1 and 2
        ev_lists = out_clip.findall("./Notes/PerNoteEventStore/EventLists/PerNoteEventList")
        self.assertEqual(len(ev_lists), 2)
        self.assertEqual({int(el.get("NoteId")) for el in ev_lists}, {1, 2})
        self.assertEqual({el.get("CC") for el in ev_lists}, {"74", "-2"})
        # TimeOffset & curve attributes preserved verbatim
        cc74 = [el for el in ev_lists if el.get("CC") == "74"][0]
        pnes = cc74.findall("./Events/PerNoteEvent")
        self.assertEqual([p.get("TimeOffset") for p in pnes], ["0", "0.25"])
        self.assertEqual(pnes[1].get("CurveControl1Y"), "0.8")

        # Fallback: 4-tuple notes without source NoteIds -> EventLists emptied (zero stale entries), NextId updated
        out_plain = LS.session_midi_clip(tpl, [(60, 0.0, 2.0, 100)], "Plain", 16.0)
        self.assertEqual(len(out_plain.findall("./Notes/PerNoteEventStore/EventLists/PerNoteEventList")), 0)
        self.assertEqual(out_plain.find("./Notes/NoteIdGenerator/NextId").get("Value"), "2")

    def test_dedupe_identical_looped_midi_and_audio_windows_and_tracks_warning_filter(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        d = Path(td.name)

        # 32-bar MIDI clip repeating an identical 8-bar pattern 4 times (e.g. a looped pad take).
        # With bars=(8,), all 4 copies at bars 1, 9, 17, 25 are identical -> must collapse to 1 pick!
        notes = []
        for rep in range(4):
            b0 = rep * 32.0
            notes.append((60, b0 + 0.0, 15.5, 90))
            notes.append((64, b0 + 16.0, 15.5, 85))
        # Also include an excluded AudioTrack whose clip points to a MISSING file:
        # --tracks "LoopPad" must NOT warn about the excluded track's missing file!
        missing_wav = d / "missing_excluded.wav"
        src = d / "Looped.als"
        make_set(src, {"ExcludedAudio": ([missing_wav], [])}, midi_tracks={"LoopPad": ([notes], [])},
                 nbeats=32 * 4, nscene=2, clip_start=0.0)
        with contextlib.redirect_stdout(io.StringIO()):
            res, _ = LS.run_takes(src, tracks=["LoopPad"], per_track=6, bars=(8,), variations=0,
                                  combos=4, seed=1, out=d / "out_looped", log=lambda *a: None)
        self.assertEqual([t["name"] for t in res["tracks"]], ["LoopPad"])
        self.assertFalse(any("missing_excluded.wav" in w for w in res["warnings"]), res["warnings"])
        # No two 8-bar picks may hold the same relative note list
        picks = res["tracks"][0]["picks"]
        sigs = [tuple((p, round(s, 3), round(d, 3), v) for p, s, d, v in pk["notes"]) for pk in picks]
        self.assertEqual(len(sigs), len(set(sigs)))
        # Bars 1, 9, 17, 25 collapse to 1 (at most 2 unique 8-bar rotations: C->E or E->C)
        self.assertLessEqual(len(picks), 2)

        # Audio dedupe: 24-bar audio clip repeating the exact same 4-bar waveform 6 times -> 1 pick for bars=(4,)
        bar_n = int(round(4 * BEAT * SR))
        t4 = np.arange(4 * bar_n) / SR
        loop4 = (0.3 * np.sin(2 * np.pi * 220.0 * t4) * (0.4 + 0.6 * np.exp(-((t4 * 2) % 1.0) * 6.0))).astype(np.float32)
        loop24 = np.tile(loop4, 6)
        awav = d / "rep_audio.wav"
        sf.write(str(awav), loop24, SR, subtype="PCM_16")
        src_a = d / "LoopedAudio.als"
        make_set(src_a, {"RepSynth": ([awav], [])}, nbeats=24 * 4, nscene=2, clip_start=0.0)
        with contextlib.redirect_stdout(io.StringIO()):
            res_a, _ = LS.run_takes(src_a, per_track=6, bars=(4,), variations=0, combos=4,
                                    seed=1, out=d / "out_looped_a", log=lambda *a: None)
        # All identical 4-bar repeats (bars 1, 5, 9, 13, 17, 21) collapse; only distinct bar rotations remain (<= 4)
        a_picks = res_a["tracks"][0]["picks"]
        self.assertLessEqual(len(a_picks), 4)
        # Specifically, no two picks are exact 4-bar-apart repeats (bars mod 4 must all be distinct)
        self.assertEqual(len({(p["abs_bar"] - 1) % 4 for p in a_picks}), len(a_picks))


class GrowScenes(unittest.TestCase):
    """Live 12 crashes seconds after load when a Return track's (empty) FreezeSequencer
    ClipSlotList is given slots; only lists that already hold slots may grow."""

    XML = """<Ableton><LiveSet><Tracks>
      <MidiTrack Id="1"><DeviceChain>
        <MainSequencer><ClipSlotList>{s}</ClipSlotList></MainSequencer>
        <FreezeSequencer><ClipSlotList>{s}</ClipSlotList></FreezeSequencer>
      </DeviceChain></MidiTrack>
      <ReturnTrack Id="2"><DeviceChain>
        <FreezeSequencer><ClipSlotList /></FreezeSequencer>
      </DeviceChain></ReturnTrack>
    </Tracks><MainTrack><DeviceChain><Mixer><Tempo><Manual Value="120"/></Tempo></Mixer>
      <FreezeSequencer><ClipSlotList /></FreezeSequencer></DeviceChain></MainTrack>
    <Scenes>{sc}</Scenes></LiveSet></Ableton>"""

    def _root(self, n):
        s = "".join(f'<ClipSlot Id="{i}"><LomId Value="0"/><ClipSlot><Value/></ClipSlot><HasStop Value="true"/></ClipSlot>'
                    for i in range(n))
        sc = "".join(f'<Scene Id="{i}"><Name Value=""/><Annotation Value=""/></Scene>' for i in range(n))
        return ET.fromstring(self.XML.format(s=s, sc=sc))

    def test_return_track_freeze_slots_stay_empty(self):
        root = self._root(8)
        self.assertEqual(LS._grow_scenes(root, 12), 8)
        self.assertEqual(len(root.find(".//Scenes")), 12)
        midi = root.find(".//MidiTrack")
        for path in ("./DeviceChain/MainSequencer/ClipSlotList", "./DeviceChain/FreezeSequencer/ClipSlotList"):
            self.assertEqual(len(midi.find(path)), 12)
        self.assertEqual(len(root.find(".//ReturnTrack//ClipSlotList")), 0)

    def test_no_scenes_grows_clip_tracks_only(self):
        root = self._root(0)
        LS._grow_scenes(root, 4)
        self.assertEqual(len(root.find(".//MidiTrack/DeviceChain/MainSequencer/ClipSlotList")), 4)
        self.assertEqual(len(root.find(".//ReturnTrack//ClipSlotList")), 0)


if __name__ == "__main__":
    unittest.main()
