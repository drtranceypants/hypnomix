"""Auto Scenes (daw_scenes): unique song sections + sample-accurate scene slices.

Every clip of a scene must have the exact same sample length (round(bars * 4 * 60 / tempo * sr)) and start at the
same arrangement beat, silent tracks are left out of a scene, repeated sections collapse into one scene, and the
arrangement order points every section of the song back at its scene. A fake project (tracks + render) stands in
for a HypnoMix Studio session, so no engine and no real audio are needed.
"""
import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

from hypnomix.app import daw_scenes as DS

SR = 8000
TEMPO = 120.0                         # 1 beat = 0.5 s, 1 bar = 2 s = 16000 samples


class FakeClip:
    def __init__(self, start, length):
        self.start, self.length, self.muted, self.kind = start, length, False, "audio"

    @property
    def end(self):
        return self.start + self.length


class FakeTrack:
    def __init__(self, name, route_id, audio, parent=None):
        self.name, self.route_id, self.audio = name, route_id, audio
        self.kind, self.on, self.active, self.volume, self.parent, self.muted = "audio", True, True, 1.0, parent, False
        nz = np.nonzero(np.abs(audio) > 0)[0]
        s = (nz[0] / SR) if nz.size else 0.0
        e = ((nz[-1] + 1) / SR) if nz.size else len(audio) / SR
        self.clips = [FakeClip(s, e - s)]


class FakeProject:
    def __init__(self, tracks, tempo=TEMPO, sr=SR):
        self.tracks, self.tempo, self.sample_rate, self.beats_per_bar = tracks, tempo, sr, 4

    def render(self, track, sr=SR, length=None, warn=None):
        n = int(((length if length is not None else len(track.audio) / sr) + 2.0) * sr)
        out = np.zeros(n)
        L = min(n, len(track.audio))
        out[:L] = track.audio[:L]
        return out


def bars_to_samples(b):
    return int(round(b * 4 * 60.0 / TEMPO * SR))


def tone(n, freq=220.0, amp=0.3, offset=0):
    t = (np.arange(n) + offset) / SR
    return amp * np.sin(2 * np.pi * freq * t)


def song_audio(n_bars, regions, freq=220.0, amp=0.3, rhythm=None):
    """A mono track: tone inside the given [start_bar, end_bar) regions (0-based bars), silence elsewhere.
    rhythm: optional 16-step on/off gate pattern per region index (a 'lyric' syllable rhythm)."""
    y = np.zeros(bars_to_samples(n_bars))
    step = bars_to_samples(1) // 16
    for ri, (a, b) in enumerate(regions):
        s0, s1 = bars_to_samples(a), bars_to_samples(b)
        seg = tone(s1 - s0, freq, amp, offset=s0)
        if rhythm is not None:
            pat = rhythm[ri]
            gate = np.repeat(np.tile(np.asarray(pat, dtype=float), (b - a)), step)
            gate = np.pad(gate, (0, max(0, len(seg) - len(gate))))[:len(seg)]
            seg = seg * gate
        y[s0:s1] = seg
    return y


class TimingTest(unittest.TestCase):
    def test_scene_sample_len_is_exact(self):
        self.assertEqual(DS.scene_sample_len(8, 106.0, 48000), round(8 * 4 * 60 / 106.0 * 48000))
        self.assertEqual(DS.scene_sample_len(8, TEMPO, SR), 8 * 16000)
        self.assertEqual(DS.beats_to_samples(96, 106.0, 48000), round(96 * 60 / 106.0 * 48000))

    def test_cut_exact_pads_before_zero_and_past_end(self):
        y = np.arange(10, dtype=np.float32) + 1
        self.assertEqual(DS.cut_exact(y, -3, 6).tolist(), [0, 0, 0, 1, 2, 3])
        self.assertEqual(DS.cut_exact(y, 8, 5).tolist(), [9, 10, 0, 0, 0])

    def test_edge_fades_and_silence(self):
        seg = np.ones(SR, dtype=np.float32) * 0.5
        f = DS.apply_edge_fades(seg, SR, 5.0)
        n = int(round(SR * 0.005))
        self.assertEqual(len(f), len(seg))
        self.assertEqual(float(f[0]), 0.0)
        self.assertLess(float(f[-1]), 0.5 / n + 1e-6)
        self.assertAlmostEqual(float(f[SR // 2]), 0.5)
        self.assertTrue(DS.is_silent(np.zeros(100)))
        self.assertTrue(DS.is_silent(np.full(100, 10 ** (-70 / 20))))
        self.assertFalse(DS.is_silent(np.full(100, 0.1)))

    def test_vocal_names(self):
        self.assertTrue(DS.is_vocal_name("Lead Vocal CLEAN"))
        self.assertTrue(DS.is_vocal_name("Harmony 3", ["Vocals"]))
        self.assertFalse(DS.is_vocal_name("Strings", ["Vocals 2"]))
        self.assertFalse(DS.is_vocal_name("Guitar 1", ["Guitars"]))
        self.assertTrue(DS.is_vocal_name("Audio 7", ["Vocals"]))


class SliceTest(unittest.TestCase):
    """slice_session_scenes with given scenes: equal lengths, aligned content, silent tracks skipped."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.session = self.dir / "Song.ardour"
        self.session.write_text("<Session/>", encoding="utf-8")
        n_bars = 24
        # drums: a full-song stem from bar 0; vocal: only bars 8-16; pad: bars 0-8 only (silent in scene 2)
        drums = song_audio(n_bars, [(0, 24)], 110.0)
        vocal = song_audio(n_bars, [(8, 16)], 440.0)
        pad = song_audio(n_bars, [(0, 8)], 330.0)
        # a click exactly on the downbeat of bar 8 in the drums: it must land on sample 0 of scene 2's slice
        drums[bars_to_samples(8)] = 0.99
        self.tracks = [FakeTrack("Drums (stem)", "101", drums), FakeTrack("Lead Vocal", "102", vocal),
                       FakeTrack("Pad", "103", pad)]
        self.orig = DS.load_project
        DS.load_project = lambda p: FakeProject(self.tracks)

    def tearDown(self):
        DS.load_project = self.orig
        self.tmp.cleanup()

    def scenes(self):
        return [{"name": "Intro", "start": 0.0, "end": 32.0, "bars": 8},
                {"name": "Verse", "start": 32.0, "end": 64.0, "bars": 8},
                {"name": "Outro", "start": 64.0, "end": 80.0, "bars": 4}]

    def test_every_clip_in_a_scene_has_the_exact_same_length(self):
        import soundfile as sf
        res = DS.slice_session_scenes(self.session, scenes=self.scenes())
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["out_dir"], str(self.dir / "auto_scenes"))
        for sc in res["scenes"]:
            want = DS.scene_sample_len(sc["bars"], TEMPO, SR)
            clips = [c for c in res["clips"] if c["scene_index"] == sc["index"]]
            self.assertTrue(clips, sc)
            for c in clips:
                info = sf.info(c["file"])
                self.assertEqual(info.frames, want, c)
                self.assertEqual(c["samples"], want)
                self.assertEqual(c["beats"], sc["bars"] * 4)
                self.assertEqual(c["slot"], sc["index"])
                self.assertEqual(info.samplerate, SR)
                self.assertTrue(Path(c["file"]).parent.name.startswith("scene_"))
            self.assertEqual(len({sf.info(c["file"]).frames for c in clips}), 1)

    def test_a_crafted_manifest_cannot_delete_files_outside_auto_scenes(self):
        victim = self.dir / "victim.wav"
        victim.write_bytes(b"keep me")
        auto = self.dir / "auto_scenes"
        (auto / "scene_01").mkdir(parents=True)
        (auto / "manifest.json").write_text(json.dumps(
            {"clips": [{"file": str(auto / "scene_01" / ".." / ".." / "victim.wav")}]}), encoding="utf-8")
        res = DS.slice_session_scenes(self.session, scenes=self.scenes(), refresh=True)
        self.assertTrue(res["ok"], res)
        self.assertEqual(victim.read_bytes(), b"keep me")

    def test_slices_start_on_the_scene_beat(self):
        import soundfile as sf
        res = DS.slice_session_scenes(self.session, scenes=self.scenes())
        verse_drums = next(c for c in res["clips"] if c["scene_index"] == 1 and c["track_name"] == "Drums (stem)")
        y, _ = sf.read(verse_drums["file"])
        # the click at bar 8 sits at sample 0 (scaled by the 5 ms fade-in -> 0) and the tone is in phase with
        # the arrangement: sample 100 of the slice equals sample bar8 + 100 of the source
        src = self.tracks[0].audio
        k = bars_to_samples(8)
        np.testing.assert_allclose(y[200:400], src[k + 200:k + 400], atol=1e-6)
        vox = next(c for c in res["clips"] if c["scene_index"] == 1 and c["track_name"] == "Lead Vocal")
        yv, _ = sf.read(vox["file"])
        np.testing.assert_allclose(yv[200:400], self.tracks[1].audio[k + 200:k + 400], atol=1e-6)
        self.assertEqual(float(yv[0]), 0.0)                       # 5 ms fade-in
        self.assertLess(abs(float(yv[-1])), 1e-3)                  # 5 ms fade-out

    def test_silent_tracks_are_skipped(self):
        res = DS.slice_session_scenes(self.session, scenes=self.scenes())
        by_scene = {}
        for c in res["clips"]:
            by_scene.setdefault(c["scene_index"], set()).add(c["track_name"])
        self.assertEqual(by_scene[0], {"Drums (stem)", "Pad"})         # no vocal in the intro
        self.assertEqual(by_scene[1], {"Drums (stem)", "Lead Vocal"})  # pad silent in the verse
        self.assertEqual(by_scene[2], {"Drums (stem)"})
        skipped = {(s["scene_index"], s["track_name"]) for s in res["skipped"]}
        self.assertIn((1, "Pad"), skipped)
        self.assertIn((0, "Lead Vocal"), skipped)
        self.assertEqual(res["scenes"][1]["clip_count"], 2)

    def test_manifest_and_rerun_replaces_old_slices(self):
        res = DS.slice_session_scenes(self.session, scenes=self.scenes())
        mf = json.loads((self.dir / "auto_scenes" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(mf["clips"]), len(res["clips"]))
        res2 = DS.slice_session_scenes(self.session, scenes=self.scenes()[:1])
        files = sorted(p.name for p in (self.dir / "auto_scenes").rglob("*.wav"))
        self.assertEqual(len(files), len(res2["clips"]))
        self.assertEqual(self.session.read_text(encoding="utf-8"), "<Session/>")      # the session itself is never touched
        # the engine refuses a session whose interchange/ holds any folder besides <session>/ ("tainted")
        self.assertFalse((self.dir / "interchange" / "auto_scenes").exists())


def synthetic_features(plan, n_tracks=6):
    """Per-bar features for a song plan [(name, bars, tracks_on, vocal_pattern or None, chroma_root)]."""
    act, chroma, vocal, env, truth = [], [], [], [], []
    for name, bars, on, pat, root in plan:
        for b in range(bars):
            row = np.zeros(n_tracks)
            row[list(on)] = 0.8
            act.append(row)
            ch = np.zeros(12)
            ch[root % 12] = 1.0
            ch[(root + 7) % 12] = 0.5
            chroma.append(ch)
            vocal.append(1.0 if pat is not None else 0.0)
            env.append(np.log(np.asarray(pat, dtype=float) * 0.3 + 1e-4) if pat is not None else np.full(16, np.log(1e-4)))
            truth.append(name)
    return {"act": np.array(act), "chroma": np.array(chroma), "vocal": np.array(vocal), "vox_env": np.array(env)}, truth


RNG = np.random.default_rng(7)
VERSE_A = (RNG.random(16) > 0.5).astype(float)
VERSE_B = (RNG.random(16) > 0.5).astype(float)
CHORUS = np.array([1, 1, 1, 0, 1, 1, 1, 0, 1, 1, 0, 1, 1, 1, 1, 0], dtype=float)
PRE = np.array([1, 0, 1, 0, 1, 0, 1, 0, 1, 1, 1, 1, 0, 0, 0, 0], dtype=float)
BRIDGE = (np.random.default_rng(3).random(16) > 0.4).astype(float)


class DetectionTest(unittest.TestCase):
    def detect(self, plan, **kw):
        feats, truth = synthetic_features(plan)
        return DS.detect_from_features(feats, max_scenes=kw.get("max_scenes", 12)), truth

    def test_repeated_sections_collapse_and_arrangement_order_is_rebuilt(self):
        plan = [
            ("Intro", 4, (0, 5), None, 0),
            ("Verse 1", 8, (0, 1, 5), VERSE_A, 0),
            ("Pre-Chorus", 8, (0, 1, 2, 5), PRE, 5),
            ("Chorus", 8, (0, 1, 2, 3, 4, 5), CHORUS, 7),
            ("Verse 2", 8, (0, 1, 5), VERSE_B, 0),
            ("Pre-Chorus", 8, (0, 1, 2, 5), PRE, 5),
            ("Chorus", 8, (0, 1, 2, 3, 4, 5), CHORUS, 7),
            ("Bridge", 8, (0, 2, 4), BRIDGE, 3),
            ("Chorus", 8, (0, 1, 2, 3, 4, 5), CHORUS, 7),
            ("Outro", 8, (0, 3), None, 0),
        ]
        res, _ = self.detect(plan)
        names = [s["name"] for s in res["scenes"]]
        self.assertEqual(names, ["Intro", "Verse 1", "Pre-Chorus", "Chorus", "Verse 2", "Bridge", "Outro"])
        # no duplicate scenes: every unique section once
        self.assertEqual(len(set(names)), len(names))
        chorus = next(s for s in res["scenes"] if s["name"] == "Chorus")
        self.assertEqual(chorus["repeats"], 3)
        self.assertEqual(chorus["bars"], 8)
        self.assertEqual(len({(o["start"], o["end"]) for o in chorus["occurrences"]}), 3)
        # arrangement order: every section, in order, back to its scene
        order = res["arrangement_order"]
        self.assertEqual([o["name"] for o in order],
                         ["Intro", "Verse 1", "Pre-Chorus", "Chorus", "Verse 2", "Pre-Chorus", "Chorus", "Bridge", "Chorus",
                          "Outro"])
        self.assertEqual([o["scene_index"] for o in order], [0, 1, 2, 3, 4, 2, 3, 5, 3, 6])
        self.assertEqual(order[0]["start"], 0.0)
        for a, b in zip(order, order[1:]):
            self.assertEqual(a["end"], b["start"])                  # contiguous, no gaps / overlaps
        self.assertEqual(sum(o["bars"] for o in order), sum(p[1] for p in plan))
        for o in order:
            self.assertEqual(o["end"] - o["start"], o["bars"] * 4)
        for s in res["scenes"]:
            self.assertEqual(s["end"] - s["start"], s["bars"] * 4)
            self.assertTrue(s["label"].endswith(f"({s['bars']}b)"))

    def test_post_chorus_and_bridge(self):
        POST = np.array([1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1, 1, 1], dtype=float)
        plan = [
            ("Verse 1", 8, (0, 1), VERSE_A, 0),
            ("Chorus", 8, (0, 1, 2, 3, 4, 5), CHORUS, 7),
            ("Post-Chorus", 8, (0, 1, 2, 3, 4, 5), POST, 9),
            ("Verse 2", 8, (0, 1), VERSE_B, 0),
            ("Chorus", 8, (0, 1, 2, 3, 4, 5), CHORUS, 7),
            ("Post-Chorus", 8, (0, 1, 2, 3, 4, 5), POST, 9),
            ("Bridge", 8, (0, 2, 4), BRIDGE, 3),
            ("Chorus", 8, (0, 1, 2, 3, 4, 5), CHORUS, 7),
        ]
        res, _ = self.detect(plan)
        names = [s["name"] for s in res["scenes"]]
        self.assertEqual(names, ["Verse 1", "Chorus", "Post-Chorus", "Verse 2", "Bridge"])
        self.assertEqual([o["scene_index"] for o in res["arrangement_order"]], [0, 1, 2, 3, 1, 2, 4, 1])

    def test_max_scenes_caps_unique_scenes(self):
        plan = [(f"S{i}", 8, (i % 6,), None, i) for i in range(8)]
        res, _ = self.detect(plan, max_scenes=4)
        self.assertLessEqual(len(res["scenes"]), 4)
        self.assertEqual(len(res["arrangement_order"]), 8)
        self.assertTrue(all(0 <= o["scene_index"] < len(res["scenes"]) for o in res["arrangement_order"]))


class ArrangementFallbackTest(unittest.TestCase):
    def test_tracks_payload_without_a_session(self):
        tracks = [
            {"id": "1", "name": "Drums", "clips": [{"id": "a", "name": "Beat", "start": 0, "len": 96}]},
            {"id": "2", "name": "Bass", "clips": [{"id": "b", "name": "Bass", "start": 16, "len": 80}]},
            {"id": "3", "name": "Lead Vocal", "clips": [{"id": "v1", "name": "Hook", "start": 32, "len": 32},
                                                        {"id": "v2", "name": "Hook", "start": 64, "len": 32}]},
        ]
        res = DS.detect_unique_scenes(None, tracks_payload=tracks, tempo=120)
        self.assertFalse(res["analyzed_audio"])
        self.assertTrue(res["scenes"])
        order = res["arrangement_order"]
        self.assertEqual(sum(o["bars"] for o in order), 24)
        self.assertTrue(all(0 <= o["scene_index"] < len(res["scenes"]) for o in order))


class VariantAndTailTest(unittest.TestCase):
    def test_section_that_ends_without_its_lead_in_becomes_an_end_variant(self):
        POST = np.array([1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 1, 1, 1], dtype=float)
        plan = [
            ("Chorus", 8, (0, 1, 2, 3, 4, 5), CHORUS, 7),
            ("Post-Chorus", 8, (0, 1, 2, 3, 4, 5), POST, 9),
            ("Chorus", 8, (0, 1, 2, 3, 4, 5), CHORUS, 7),
            ("Post-Chorus", 8, (0, 1, 2, 3, 4, 5), POST, 9),
            ("Chorus", 8, (0, 1, 2, 3, 4, 5), CHORUS, 7),
            ("Post-Chorus", 8, (0, 1, 2, 3, 4, 5), POST, 9),
            ("Outro", 8, (0, 3), None, 0),
        ]
        feats, _ = synthetic_features(plan)
        # the last post-chorus rings out: no sung lead-in in its last beat (bar 47, steps 12-15)
        feats["vox_env"][47, 12:16] = np.log(1e-4)
        res = DS.detect_from_features(feats)
        names = [s["name"] for s in res["scenes"]]
        self.assertIn("Post-Chorus (End)", names)
        order = [o["name"] for o in res["arrangement_order"]]
        self.assertEqual(order, ["Chorus", "Post-Chorus", "Chorus", "Post-Chorus", "Chorus", "Post-Chorus (End)", "Outro"])
        end = next(s for s in res["scenes"] if s["name"] == "Post-Chorus (End)")
        self.assertEqual(end["start"], 40 * 4.0)

    def test_last_scene_keeps_the_audible_tail(self):
        plan = [("Verse", 8, (0, 1), VERSE_A, 0), ("Outro", 8, (0,), None, 0)]
        feats, _ = synthetic_features(plan)
        feats["act"] = np.vstack([feats["act"], np.zeros((3, feats["act"].shape[1]))])     # 3 quiet bars of tail
        for k in ("chroma", "vox_env"):
            feats[k] = np.vstack([feats[k], np.repeat(feats[k][-1:], 3, axis=0)])
        feats["vocal"] = np.concatenate([feats["vocal"], np.zeros(3)])
        feats["content_end"] = 17                                                      # tail rings to bar 17
        res = DS.detect_from_features(feats)
        self.assertEqual(res["arrangement_order"][-1]["end"], 17 * 4.0)
        self.assertEqual(res["scenes"][-1]["bars"], 9)


class StereoTest(unittest.TestCase):
    """A stereo Studio region (one mono file per channel) slices to a 2-channel WAV that keeps L and R apart."""

    def test_stereo_region_renders_two_channels(self):
        import soundfile as sf
        from hypnomix.project.model import Clip, Project, Take, Track
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        n = bars_to_samples(4)
        left, right = tone(n, 220.0, 0.4), tone(n, 330.0, 0.2)
        sf.write(str(d / "pad%L.wav"), left, SR)
        sf.write(str(d / "pad%R.wav"), right, SR)
        sf.write(str(d / "mono.wav"), left, SR)
        st = Track(name="Pad", index=0, route_id="7", clips=[Clip(name="pad", start=0.0, length=n / SR, opaque=True,
                   takes=[Take(name="pad", path=d / "pad%L.wav", extra_paths=[d / "pad%R.wav"])])])
        mo = Track(name="Bass", index=1, route_id="8", clips=[Clip(name="b", start=0.0, length=n / SR, opaque=True,
                   takes=[Take(name="b", path=d / "mono.wav")])])
        proj = Project(path=d / "Song.ardour", daw="ardour", tempo=TEMPO, sample_rate=SR, tracks=[st, mo])
        y = DS.render_track_channels(proj, st, SR, n / SR, [])
        self.assertEqual(y.ndim, 2)
        np.testing.assert_allclose(y[100:200, 0], left[100:200], atol=1e-4)
        np.testing.assert_allclose(y[100:200, 1], right[100:200], atol=1e-4)
        self.assertEqual(DS.render_track_channels(proj, mo, SR, n / SR, []).ndim, 1)
        session = d / "Song.ardour"
        session.write_text("<Session/>", encoding="utf-8")
        orig = DS.load_project
        DS.load_project = lambda p: proj
        self.addCleanup(lambda: setattr(DS, "load_project", orig))
        res = DS.slice_session_scenes(session, scenes=[{"name": "A", "start": 0.0, "end": 16.0, "bars": 4}])
        by = {c["track_name"]: c for c in res["clips"]}
        self.assertEqual(sf.info(by["Pad"]["file"]).channels, 2)
        self.assertEqual(sf.info(by["Bass"]["file"]).channels, 1)
        self.assertEqual(sf.info(by["Pad"]["file"]).frames, sf.info(by["Bass"]["file"]).frames)


class EndToEndTest(unittest.TestCase):
    """Detection from rendered (fake) session audio, then slicing those scenes: one pass through the public API."""

    def test_detect_and_slice_fake_session(self):
        import soundfile as sf
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        session = Path(tmp.name) / "Song.ardour"
        session.write_text("<Session/>", encoding="utf-8")
        n = 40
        # Intro 0-8 | Verse 8-16 | Chorus 16-24 | Verse2 24-32 | Chorus 32-40
        drums = song_audio(n, [(0, 40)], 90.0, 0.3)
        bass = song_audio(n, [(8, 40)], 55.0, 0.3)
        synth = song_audio(n, [(16, 24), (32, 40)], 660.0, 0.2)
        vox = song_audio(n, [(8, 16), (16, 24), (24, 32), (32, 40)], 440.0, 0.3,
                         rhythm=[VERSE_A, CHORUS, VERSE_B, CHORUS])
        tracks = [FakeTrack("Drums", "1", drums), FakeTrack("Bass", "2", bass), FakeTrack("Synth", "3", synth),
                  FakeTrack("Lead Vocal", "4", vox)]
        orig = DS.load_project
        DS.load_project = lambda p: FakeProject(tracks)
        self.addCleanup(lambda: setattr(DS, "load_project", orig))
        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=False)
        self.assertTrue(det["analyzed_audio"])
        names = [s["name"] for s in det["scenes"]]
        self.assertEqual(names, ["Intro", "Verse 1", "Chorus", "Verse 2"])
        self.assertEqual([o["scene_index"] for o in det["arrangement_order"]], [0, 1, 2, 3, 2])
        res = DS.slice_session_scenes(session, max_scenes=12)
        self.assertTrue(res["ok"])
        self.assertEqual([s["name"] for s in res["scenes"]], names)
        for sc in res["scenes"]:
            frames = {sf.info(c["file"]).frames for c in res["clips"] if c["scene_index"] == sc["index"]}
            self.assertEqual(frames, {DS.scene_sample_len(sc["bars"], TEMPO, SR)})
        intro_tracks = {c["track_name"] for c in res["clips"] if c["scene_index"] == 0}
        self.assertEqual(intro_tracks, {"Drums"})
        # cached second call returns the same clips without re-rendering
        DS.load_project = lambda p: (_ for _ in ()).throw(AssertionError("should come from the cache"))
        again = DS.slice_session_scenes(session, max_scenes=12)
        self.assertEqual(again["source"], "cache")
        self.assertEqual(len(again["clips"]), len(res["clips"]))


class RouteTest(unittest.TestCase):
    """POST /api/daw/auto-scenes(-slice) in the app: plain errors, the arrangement fallback, the saved-file note."""

    def setUp(self):
        from unittest import mock
        from hypnomix.app import daw as DW
        self.DW = DW
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(DW, "last_session", lambda: None)
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(DW.ENGINE, "session", None)
        q.start()
        self.addCleanup(q.stop)

    def test_slice_without_a_saved_session_says_save_first(self):
        code, res = self.DW.handle_post("/api/daw/auto-scenes-slice", {"max_scenes": 12})
        self.assertEqual(code, 404)
        self.assertFalse(res["ok"])
        self.assertIn("save the session first", res["error"])

    def test_detect_uses_the_page_arrangement_when_there_is_no_session(self):
        tracks = [
            {"id": "1", "name": "Drums", "clips": [{"id": "a", "name": "Beat", "start": 0, "len": 96}]},
            {"id": "3", "name": "Lead Vocal", "clips": [{"id": "v1", "name": "Hook", "start": 32, "len": 32},
                                                        {"id": "v2", "name": "Hook", "start": 64, "len": 32}]},
        ]
        code, res = self.DW.handle_post("/api/daw/auto-scenes", {"tracks": tracks, "tempo": 120, "max_scenes": 99})
        self.assertEqual(code, 200)
        self.assertTrue(res["scenes"])
        self.assertFalse(res["analyzed_audio"])
        self.assertLessEqual(len(res["scenes"]), 16)

    def test_detect_returns_404_when_explicit_session_missing(self):
        code, res = self.DW.handle_post("/api/daw/auto-scenes", {"session": "/nonexistent/x.ardour"})
        self.assertEqual(code, 404)
        self.assertFalse(res["ok"])
        self.assertIn("session not found", res["error"])

        # Explicit tracks payload still allows arrangement fallback even if session is not saved on disk
        tracks = [
            {"id": "1", "name": "Drums", "clips": [{"id": "a", "name": "Beat", "start": 0, "len": 96}]},
            {"id": "3", "name": "Bass", "clips": [{"id": "b1", "name": "Drop", "start": 32, "len": 32}]},
        ]
        code2, res2 = self.DW.handle_post("/api/daw/auto-scenes", {
            "session": "/nonexistent/x.ardour",
            "tracks": tracks,
            "tempo": 120,
        })
        self.assertEqual(code2, 200)
        self.assertFalse(res2["analyzed_audio"])

    def test_slice_says_when_the_session_has_unsaved_edits(self):
        from unittest import mock
        session = Path(self.tmp.name) / "Song.ardour"
        session.write_text("<Session/>", encoding="utf-8")
        fake = {"ok": True, "scenes": [{"index": 0}], "clips": [{"file": "x.wav"}]}
        with mock.patch.object(DS, "slice_session_scenes", lambda *a, **k: dict(fake)), \
                mock.patch.object(self.DW.ENGINE, "session", str(session)), \
                mock.patch.object(self.DW.ENGINE, "unsaved", lambda: True):
            code, res = self.DW.handle_post("/api/daw/auto-scenes-slice", {"session": str(session)})
        self.assertEqual(code, 200)
        self.assertTrue(res["unsaved"])

    def test_slicing_error_is_a_plain_answer(self):
        from unittest import mock
        session = Path(self.tmp.name) / "Song.ardour"
        session.write_text("<Session/>", encoding="utf-8")

        def boom(*a, **k):
            raise RuntimeError("disk full")
        with mock.patch.object(DS, "slice_session_scenes", boom):
            code, res = self.DW.handle_post("/api/daw/auto-scenes-slice", {"session": str(session)})
        self.assertEqual(code, 500)
        self.assertIn("disk full", res["error"])


class WarningDedupeTest(unittest.TestCase):
    """Duplicate missing-file warnings from chopped regions or multi-channel renders are deduplicated in order."""

    def test_missing_file_warnings_are_deduplicated_preserving_order(self):
        class MissingProj:
            def __init__(self, tracks):
                self.tracks, self.tempo, self.sample_rate, self.beats_per_bar = tracks, TEMPO, SR, 4

            def render(self, track, sr=SR, length=None, warn=None):
                if warn is not None:
                    if track.name == "Lead Vocal":
                        for _ in range(15):
                            warn.append("Lead Vocal: missing file vox.wav")
                    elif track.name == "Guitar":
                        for _ in range(10):
                            warn.append("Guitar: missing file gtr.wav")
                        warn.append("Lead Vocal: missing file vox.wav")
                n = int(((length if length is not None else 4.0) + 1.0) * sr)
                return np.zeros(n)

        t1 = FakeTrack("Drums", "1", song_audio(8, [(0, 8)], 110.0))
        t2 = FakeTrack("Lead Vocal", "2", song_audio(8, [(0, 8)], 440.0))
        t3 = FakeTrack("Guitar", "3", song_audio(8, [(0, 8)], 330.0))
        proj = MissingProj([t1, t2, t3])

        feats = DS.session_bar_features(proj)
        self.assertEqual(
            feats["warnings"],
            ["Lead Vocal: missing file vox.wav", "Guitar: missing file gtr.wav"],
        )

        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "Song.ardour"
            sess.write_text("<Session/>", encoding="utf-8")
            orig = DS.load_project
            DS.load_project = lambda p: proj
            self.addCleanup(lambda: setattr(DS, "load_project", orig))
            res = DS.slice_session_scenes(
                sess,
                scenes=[{"name": "Intro", "start": 0.0, "end": 16.0, "bars": 4}],
            )
        self.assertEqual(
            res["warnings"],
            ["Lead Vocal: missing file vox.wav", "Guitar: missing file gtr.wav"],
        )


if __name__ == "__main__":
    unittest.main()
