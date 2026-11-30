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
        mid = int(round(4 * bar_s * SR))
        # Bars 1-4: dead in-tune A3 (220 Hz); Bars 5-8: 38 cents sharp (~224.88 Hz)
        y[:mid] = 0.4 * np.sin(2 * np.pi * 220.0 * t[:mid])
        y[mid:] = 0.4 * np.sin(2 * np.pi * (220.0 * (2 ** (38.0 / 1200.0))) * t[mid:])
        pf = SP.audio_pitch_frames(y, SR)
        sc_good, cents_good = SP.window_tune_score(pf, 0.0, 4 * bar_s)
        sc_bad, cents_bad = SP.window_tune_score(pf, 4 * bar_s, 8 * bar_s)
        self.assertIsNotNone(sc_good)
        self.assertIsNotNone(sc_bad)
        self.assertLess(cents_good, 5.0)
        self.assertGreater(cents_bad, 25.0)
        self.assertGreater(sc_good, sc_bad + 0.35)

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


if __name__ == "__main__":
    unittest.main()
