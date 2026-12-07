"""Auto Scenes marker naming tests (daw_scenes).

Verifies that Auto Scenes reads user location markers from `.ardour` sessions to name detected scenes
and sliced clips, ignores system markers, handles duplicates/repeats and special characters safely,
falls back to heuristic names when no markers are present, and invalidates stale cached scan metadata
via ENGINE_VERSION.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from hypnomix.app import daw_scenes as DS

SR = 8000
TEMPO = 120.0                 # 1 beat = 0.5 s, 1 bar = 2.0 s = 16000 samples
SUPERCLOCK = 282240000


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
    def __init__(self, tracks, tempo=TEMPO, sr=SR, beats_per_bar=4):
        self.tracks = tracks
        self.tempo = tempo
        self.sample_rate = sr
        self.beats_per_bar = beats_per_bar

    def render(self, track, sr=SR, length=None, warn=None):
        n = int(((length if length is not None else len(track.audio) / sr) + 2.0) * sr)
        out = np.zeros(n)
        L = min(n, len(track.audio))
        out[:L] = track.audio[:L]
        return out


def bars_to_samples(b, tempo=TEMPO, sr=SR):
    return int(round(b * 4 * 60.0 / tempo * sr))


def bars_to_sc(b, tempo=TEMPO):
    return int(round(b * 4 * 60.0 / tempo * SUPERCLOCK))


def tone(n, freq=220.0, amp=0.3, offset=0):
    t = (np.arange(n) + offset) / SR
    return amp * np.sin(2 * np.pi * freq * t)


def song_audio(n_bars, regions, freq=220.0, amp=0.3, rhythm=None):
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


def _xml_escape(s: str) -> str:
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def make_session_xml(locations, total_bars=56, tempo=TEMPO, sr=SR, include_system=True):
    """Build a minimal v7+ session XML with TempoMap and Locations."""
    loc_lines = []
    lid = 100
    if include_system:
        end_sc = bars_to_sc(total_bars, tempo)
        loc_lines.append(
            f'    <Location id="{lid}" name="session" start="a0" end="a{end_sc}" '
            f'flags="IsSessionRange" locked="0" timestamp="0" cue="0"/>'
        )
        lid += 1
        loc_lines.append(
            f'    <Location id="{lid}" name="Loop" start="a0" end="a{bars_to_sc(8, tempo)}" '
            f'flags="IsAutoLoop,IsHidden" locked="0" timestamp="0" cue="0"/>'
        )
        lid += 1
        loc_lines.append(
            f'    <Location id="{lid}" name="Punch" start="a{bars_to_sc(8, tempo)}" '
            f'end="a{bars_to_sc(16, tempo)}" flags="IsAutoPunch,IsHidden" locked="0" timestamp="0" cue="0"/>'
        )
        lid += 1
    for item in locations:
        name = item["name"]
        flags = item.get("flags", "IsMark")
        if "start" in item:
            start = item["start"]
        else:
            start = f"a{bars_to_sc(item['bar'], tempo)}"
        if "end" in item:
            end = item["end"]
        elif "end_bar" in item:
            end = f"a{bars_to_sc(item['end_bar'], tempo)}"
        else:
            end = start
        loc_lines.append(
            f'    <Location id="{lid}" name="{_xml_escape(name)}" start="{start}" end="{end}" '
            f'flags="{flags}" locked="0" timestamp="0" cue="0"/>'
        )
        lid += 1
    locs_block = "\n".join(loc_lines)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Session version="7004" name="Song" sample-rate="{sr}">\n'
        f'  <TempoMap superclocks-per-second="{SUPERCLOCK}">\n'
        '    <Tempos>\n'
        f'      <Tempo npm="{tempo:g}" enpm="{tempo:g}" note-type="4" type="Constant" '
        'locked-to-meter="0" continuing="0" active="1" sclock="0" quarters="0:0" bbt="1|1|0" omega="0"/>\n'
        '    </Tempos>\n'
        '    <Meters>\n'
        '      <Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/>\n'
        '    </Meters>\n'
        '  </TempoMap>\n'
        '  <Locations>\n'
        f'{locs_block}\n'
        '  </Locations>\n'
        '</Session>\n'
    )


RNG = np.random.default_rng(7)
VERSE_A = (RNG.random(16) > 0.5).astype(float)
VERSE_B = (RNG.random(16) > 0.5).astype(float)
CHORUS = np.array([1, 1, 1, 0, 1, 1, 1, 0, 1, 1, 0, 1, 1, 1, 1, 0], dtype=float)
BRIDGE = (np.random.default_rng(3).random(16) > 0.4).astype(float)


def build_six_section_tracks():
    """56-bar song:
    0-8: Intro (drums only)
    8-16: Verse A (drums + bass + vox A)
    16-24: Chorus (drums + bass + synth + vox C)
    24-32: Verse B (drums + bass + vox B)
    32-40: Chorus repeat (drums + bass + synth + vox C)
    40-48: Bridge (drums + pad + vox Br)
    48-56: Outro (drums + pad, no vox)
    """
    n = 56
    drums = song_audio(n, [(0, 56)], 90.0, 0.3)
    bass = song_audio(n, [(8, 40)], 55.0, 0.3)
    synth = song_audio(n, [(16, 24), (32, 40)], 660.0, 0.25)
    pad = song_audio(n, [(40, 56)], 330.0, 0.25)
    vox = song_audio(
        n,
        [(8, 16), (16, 24), (24, 32), (32, 40), (40, 48)],
        440.0,
        0.3,
        rhythm=[VERSE_A, CHORUS, VERSE_B, CHORUS, BRIDGE],
    )
    return [
        FakeTrack("Drums", "1", drums),
        FakeTrack("Bass", "2", bass),
        FakeTrack("Synth", "3", synth),
        FakeTrack("Pad", "4", pad),
        FakeTrack("Lead Vocal", "5", vox),
    ]


class MarkerNamingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.tracks = build_six_section_tracks()
        self.orig_load = DS.load_project
        DS.load_project = lambda p: FakeProject(self.tracks)

    def tearDown(self):
        DS.load_project = self.orig_load
        self.tmp.cleanup()

    def test_detect_and_slice_use_standard_and_custom_markers(self):
        session = self.dir / "Song.ardour"
        session.write_text(
            make_session_xml([
                {"name": "Intro", "bar": 0},
                {"name": "Verse 1", "bar": 8},
                {"name": "Chorus", "bar": 16},
                {"name": "Breakdown", "bar": 24},
                {"name": "Chorus", "bar": 32},
                {"name": "Café Groove", "bar": 40},
                {"name": "Outro", "bar": 48},
            ]),
            encoding="utf-8",
        )

        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=False)
        self.assertTrue(det["ok"])
        self.assertTrue(det["analyzed_audio"])
        names = [s["name"] for s in det["scenes"]]
        self.assertEqual(names, ["Intro", "Verse 1", "Chorus", "Breakdown", "Café Groove", "Outro"])
        labels = [s["label"] for s in det["scenes"]]
        self.assertEqual(
            labels,
            ["Intro (8b)", "Verse 1 (8b)", "Chorus (8b)", "Breakdown (8b)", "Café Groove (8b)", "Outro (8b)"],
        )
        # arrangement_order stays aligned with scene names and repeats Chorus cleanly
        order_names = [o["name"] for o in det["arrangement_order"]]
        self.assertEqual(
            order_names,
            ["Intro", "Verse 1", "Chorus", "Breakdown", "Chorus", "Café Groove", "Outro"],
        )

        # slice_session_scenes also carries the marker names to scenes, arrangement_order, and clips
        sliced = DS.slice_session_scenes(session, max_scenes=12, refresh=True)
        self.assertTrue(sliced["ok"], sliced)
        self.assertEqual([s["name"] for s in sliced["scenes"]], names)
        self.assertEqual([o["name"] for o in sliced["arrangement_order"]], order_names)
        cafe_clips = [c for c in sliced["clips"] if c["name"].startswith("Café Groove · ")]
        self.assertTrue(cafe_clips, "expected sliced clips named after the Café Groove marker")
        for c in cafe_clips:
            self.assertTrue(Path(c["file"]).is_file())

    def test_system_markers_are_ignored(self):
        session = self.dir / "Song.ardour"
        session.write_text(
            make_session_xml(
                [
                    {"name": "session", "bar": 0, "flags": "IsSessionRange"},
                    {"name": "Session", "bar": 0, "flags": "IsMark"},
                    {"name": "Loop", "bar": 8, "flags": "IsAutoLoop"},
                    {"name": "Punch", "bar": 16, "flags": "IsAutoPunch"},
                    {"name": "PlayLoopRange", "bar": 24, "flags": "IsMark"},
                    {"name": "start", "bar": 0, "flags": "IsMark"},
                    {"name": "end", "bar": 48, "flags": "IsMark"},
                    {"name": "   ", "bar": 40, "flags": "IsMark"},
                ],
                include_system=True,
            ),
            encoding="utf-8",
        )

        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=False)
        names = [s["name"] for s in det["scenes"]]
        for sys_name in ("session", "Session", "Loop", "Punch", "PlayLoopRange", "start", "end", ""):
            self.assertNotIn(sys_name, names)
        # Falls back cleanly to standard heuristic names
        self.assertEqual(names[0], "Intro")
        self.assertIn("Chorus", names)
        self.assertEqual(names[-1], "Outro")

    def test_duplicate_marker_names_across_distinct_sections_are_deduplicated(self):
        session = self.dir / "Song.ardour"
        session.write_text(
            make_session_xml([
                {"name": "Intro", "bar": 0},
                {"name": "Verse", "bar": 8},
                {"name": "Chorus 1", "bar": 16},
                {"name": "Verse", "bar": 24},
                {"name": "Chorus 2", "bar": 32},
                {"name": "Solo", "bar": 40},
                {"name": "Outro", "bar": 48},
            ]),
            encoding="utf-8",
        )

        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=False)
        names = [s["name"] for s in det["scenes"]]
        # All scene names must be unique
        self.assertEqual(len(set(names)), len(names))
        # Repeated distinct Verses get deduplicated cleanly ("Verse", "Verse 2")
        self.assertIn("Verse", names)
        self.assertIn("Verse 2", names)
        # Clustered identical Choruses marked "Chorus 1" / "Chorus 2" collapse to clean "Chorus"
        self.assertIn("Chorus", names)
        self.assertIn("Solo", names)
        # arrangement_order matches the deduplicated scene names
        by_idx = {s["index"]: s["name"] for s in det["scenes"]}
        for step in det["arrangement_order"]:
            self.assertEqual(step["name"], by_idx[step["scene_index"]])

    def test_zero_markers_falls_back_to_heuristic_names(self):
        session = self.dir / "Song.ardour"
        session.write_text(make_session_xml([], include_system=True), encoding="utf-8")

        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=False)
        names = [s["name"] for s in det["scenes"]]
        self.assertEqual(names, ["Intro", "Verse 1", "Chorus", "Verse 2", "Bridge", "Outro"])

    def test_non_ascii_slash_quote_and_space_markers_slice_safely(self):
        session = self.dir / "Song.ardour"
        session.write_text(
            make_session_xml([
                {"name": "Intro / Warm-Up", "bar": 0},
                {"name": 'Verse "A" — Café', "bar": 8},
                {"name": "Chorus: Peak / Hook", "bar": 16},
                {"name": "Verse\\B   Spaced", "bar": 24},
                {"name": "Chorus: Peak / Hook", "bar": 32},
                {"name": "Über-Bridge (Live)", "bar": 40},
                {"name": "Outro / Tail", "bar": 48},
            ]),
            encoding="utf-8",
        )

        sliced = DS.slice_session_scenes(session, max_scenes=12, refresh=True)
        self.assertTrue(sliced["ok"], sliced)
        names = [s["name"] for s in sliced["scenes"]]
        self.assertIn("Intro / Warm-Up", names)
        self.assertIn('Verse "A" — Café', names)
        self.assertIn("Chorus: Peak / Hook", names)
        self.assertIn("Verse\\B Spaced", names)
        self.assertIn("Über-Bridge (Live)", names)
        self.assertIn("Outro / Tail", names)
        self.assertTrue(sliced["clips"])
        auto_root = (self.dir / "auto_scenes").resolve()
        for c in sliced["clips"]:
            p = Path(c["file"]).resolve()
            self.assertTrue(p.is_file(), c)
            self.assertIn(auto_root, p.parents)

    def test_music_time_and_sample_time_markers_are_parsed(self):
        """Markers stored as music ticks (b<ticks>) or legacy sample positions work too."""
        session = self.dir / "Song.ardour"
        # bar 8 = 32 beats = 32 * 1920 = 61440 ticks; bar 16 = 64 beats = 32 s = 32 * 8000 = 256000 samples
        session.write_text(
            make_session_xml([
                {"name": "Opening", "start": "b0"},
                {"name": "Story", "start": "b61440"},
                {"name": "Anthem", "start": "256000"},
                {"name": "Second Story", "bar": 24},
                {"name": "Anthem", "bar": 32},
                {"name": "Lift", "bar": 40},
                {"name": "Ending", "bar": 48},
            ]),
            encoding="utf-8",
        )
        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=False)
        self.assertEqual(
            [s["name"] for s in det["scenes"]],
            ["Opening", "Story", "Anthem", "Second Story", "Lift", "Ending"],
        )

    def test_slightly_off_grid_markers_still_name_their_section(self):
        """A marker dropped 1 beat early or 1 bar late still names the detected section."""
        session = self.dir / "Song.ardour"
        session.write_text(
            make_session_xml([
                {"name": "Warm Intro", "bar": 0.25},      # 1 beat into bar 0
                {"name": "First Verse", "bar": 7.75},    # 1 beat before bar 8
                {"name": "Big Hook", "bar": 17.0},       # 1 bar into bar 16
                {"name": "Second Verse", "bar": 24.0},
                {"name": "Big Hook", "bar": 32.0},
                {"name": "Breakdown", "bar": 40.5},
                {"name": "Fade Out", "bar": 48.0},
            ]),
            encoding="utf-8",
        )
        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=False)
        self.assertEqual(
            [s["name"] for s in det["scenes"]],
            ["Warm Intro", "First Verse", "Big Hook", "Second Verse", "Breakdown", "Fade Out"],
        )

    def test_arrangement_fallback_also_uses_session_markers(self):
        """When audio analysis fails and falls back to arrangement XML, markers still name scenes."""
        session = self.dir / "Song.ardour"
        end_sc = bars_to_sc(24)
        # 3-section arrangement XML with regions and markers
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<Session version="7004" name="Song" sample-rate="{SR}">\n'
            f'  <TempoMap superclocks-per-second="{SUPERCLOCK}">\n'
            '    <Tempos><Tempo npm="120" enpm="120" note-type="4" type="Constant" '
            'sclock="0" quarters="0:0" bbt="1|1|0" omega="0"/></Tempos>\n'
            '    <Meters><Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/></Meters>\n'
            '  </TempoMap>\n'
            '  <Locations>\n'
            f'    <Location id="1" name="session" start="a0" end="a{end_sc}" flags="IsSessionRange"/>\n'
            '    <Location id="2" name="Cold Open" start="a0" end="a0" flags="IsMark"/>\n'
            f'    <Location id="3" name="Main Drop" start="a{bars_to_sc(8)}" end="a{bars_to_sc(8)}" flags="IsMark"/>\n'
            f'    <Location id="4" name="Cool Down" start="a{bars_to_sc(16)}" end="a{bars_to_sc(16)}" flags="IsMark"/>\n'
            '  </Locations>\n'
            '  <Playlists>\n'
            '    <Playlist name="Drums" orig-track-id="10">\n'
            f'      <Region id="r1" name="Beat" source-0="s1" length="a{end_sc}@a0"/>\n'
            '    </Playlist>\n'
            '    <Playlist name="Lead Vocal" orig-track-id="11">\n'
            f'      <Region id="r2" name="Hook" source-0="s2" length="a{bars_to_sc(8)}@a{bars_to_sc(8)}"/>\n'
            '    </Playlist>\n'
            '  </Playlists>\n'
            '</Session>\n'
        )
        session.write_text(xml, encoding="utf-8")
        DS.load_project = lambda p: (_ for _ in ()).throw(RuntimeError("missing audio"))

        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=False)
        self.assertTrue(det["ok"])
        self.assertFalse(det["analyzed_audio"])
        names = [s["name"] for s in det["scenes"]]
        self.assertEqual(names, ["Cold Open", "Main Drop", "Cool Down"])

    def test_instrumental_song_with_markers_replaces_intro_1_2_3(self):
        """An instrumental song with Intro / Build / Drop markers uses those names instead of Intro 1/2/3."""
        session = self.dir / "Song.ardour"
        n = 16
        kick = song_audio(n, [(0, 16)], 60.0, 0.3)
        snare = song_audio(n, [(4, 8)], 240.0, 0.25)
        lead = song_audio(n, [(8, 16)], 520.0, 0.3)
        sub = song_audio(n, [(8, 16)], 45.0, 0.3)
        tracks = [
            FakeTrack("Kick", "1", kick),
            FakeTrack("Snare Build", "2", snare),
            FakeTrack("Lead", "3", lead),
            FakeTrack("Sub", "4", sub),
        ]
        DS.load_project = lambda p: FakeProject(tracks)
        session.write_text(
            make_session_xml(
                [
                    {"name": "Intro", "bar": 0},
                    {"name": "Build", "bar": 4},
                    {"name": "Drop", "bar": 8},
                ],
                total_bars=16,
            ),
            encoding="utf-8",
        )
        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=False)
        self.assertEqual([s["name"] for s in det["scenes"]], ["Intro", "Build", "Drop"])
        self.assertEqual([s["label"] for s in det["scenes"]], ["Intro (4b)", "Build (4b)", "Drop (8b)"])

    def test_partial_markers_and_range_markers_preserve_fallbacks_without_collisions(self):
        """Marking only some sections uses marker names there and heuristic names elsewhere, with no collisions."""
        session = self.dir / "Song.ardour"
        session.write_text(
            make_session_xml([
                {"name": "Big Hook", "bar": 16, "end_bar": 24, "flags": "IsRangeMarker"},
                {"name": "Guitar Solo", "bar": 40},
            ]),
            encoding="utf-8",
        )
        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=False)
        names = [s["name"] for s in det["scenes"]]
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(names[0], "Intro")
        self.assertIn("Big Hook", names)
        self.assertIn("Guitar Solo", names)
        self.assertEqual(names[-1], "Outro")
        # Both Chorus occurrences (bars 16 and 32) share the Big Hook scene
        hook_steps = [o for o in det["arrangement_order"] if o["name"] == "Big Hook"]
        self.assertEqual(len(hook_steps), 2)

    def test_duplicate_marker_skips_explicit_numbered_collision(self):
        """Markers 'Part', 'Part 2', 'Part' across three distinct sections become 'Part', 'Part 2', 'Part 3'."""
        session = self.dir / "Song.ardour"
        session.write_text(
            make_session_xml([
                {"name": "Intro", "bar": 0},
                {"name": "Part", "bar": 8},
                {"name": "Part 2", "bar": 16},
                {"name": "Part", "bar": 24},
                {"name": "Part 2", "bar": 32},
                {"name": "Bridge", "bar": 40},
                {"name": "Outro", "bar": 48},
            ]),
            encoding="utf-8",
        )
        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=False)
        names = [s["name"] for s in det["scenes"]]
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(names, ["Intro", "Part", "Part 2", "Part 3", "Bridge", "Outro"])

    def test_dawreview_map_song_sections_stores_new_version_and_marker_names(self):
        from hypnomix.app import dawreview as DR

        session = self.dir / "Song.ardour"
        session.write_text(
            make_session_xml([
                {"name": "Intro", "bar": 0},
                {"name": "Verse 1", "bar": 8},
                {"name": "Anthem", "bar": 16},
                {"name": "Verse 2", "bar": 24},
                {"name": "Anthem", "bar": 32},
                {"name": "Breakdown", "bar": 40},
                {"name": "Outro", "bar": 48},
            ]),
            encoding="utf-8",
        )
        meta = DR._map_song_sections(session, {})
        self.assertEqual(meta["song_sections_version"], DS.ENGINE_VERSION)
        self.assertGreaterEqual(meta["song_sections_version"], 5)
        self.assertIn("Anthem", [s["name"] for s in meta["song_sections"]])
        self.assertIn("Breakdown", [s["name"] for s in meta["song_sections"]])



class EngineVersionCacheInvalidationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.tracks = build_six_section_tracks()
        self.orig_load = DS.load_project
        DS.load_project = lambda p: FakeProject(self.tracks)

    def tearDown(self):
        DS.load_project = self.orig_load
        self.tmp.cleanup()

    def test_engine_version_bumped_above_v4(self):
        self.assertGreaterEqual(DS.ENGINE_VERSION, 5)

    def test_manifest_cache_with_old_engine_version_is_invalidated(self):
        session = self.dir / "Song.ardour"
        session.write_text(
            make_session_xml([
                {"name": "Intro", "bar": 0},
                {"name": "Verse 1", "bar": 8},
                {"name": "Big Chorus", "bar": 16},
                {"name": "Verse 2", "bar": 24},
                {"name": "Big Chorus", "bar": 32},
                {"name": "Breakdown", "bar": 40},
                {"name": "Outro", "bar": 48},
            ]),
            encoding="utf-8",
        )
        # Write a stale v4 manifest with generic non-marker names
        stale_key = dict(DS._session_key(session), version=4)
        auto = self.dir / "auto_scenes"
        auto.mkdir(parents=True)
        (auto / "manifest.json").write_text(
            json.dumps({
                "key": stale_key,
                "max_scenes": 12,
                "scenes": [{"index": 0, "name": "Stale Generic", "label": "Stale Generic (8b)", "start": 0.0, "end": 32.0, "bars": 8}],
                "arrangement_order": [],
                "tempo": TEMPO,
                "sample_rate": SR,
                "beats_per_bar": 4,
                "analyzed_audio": True,
            }),
            encoding="utf-8",
        )
        det = DS.detect_unique_scenes(session, max_scenes=12, use_cache=True)
        self.assertEqual(det["source"], "detect")
        self.assertIn("Big Chorus", [s["name"] for s in det["scenes"]])
        self.assertNotIn("Stale Generic", [s["name"] for s in det["scenes"]])

    def test_route_invalidates_stale_daw_session_json_from_v4_scan(self):
        from hypnomix.app import daw as DW
        from hypnomix.app import dawreview as DR

        session = self.dir / "Song.ardour"
        session.write_text(
            make_session_xml([
                {"name": "Intro", "bar": 0},
                {"name": "Verse 1", "bar": 8},
                {"name": "Anthem Chorus", "bar": 16},
                {"name": "Verse 2", "bar": 24},
                {"name": "Anthem Chorus", "bar": 32},
                {"name": "Guitar Solo", "bar": 40},
                {"name": "Outro", "bar": 48},
            ]),
            encoding="utf-8",
        )
        scan_dir = self.dir / "scan"
        scan_dir.mkdir()
        stale_meta = {
            "session": str(session),
            "when": session.stat().st_mtime + 10.0,
            "song_sections_version": 4,
            "song_sections_tempo": TEMPO,
            "song_sections_sample_rate": SR,
            "song_sections": [
                {"index": 0, "name": "Old Intro", "label": "Old Intro (8b)", "start": 0.0, "end": 32.0, "bars": 8},
                {"index": 1, "name": "Old Chorus", "label": "Old Chorus (8b)", "start": 32.0, "end": 64.0, "bars": 8},
            ],
            "arrangement_order": [
                {"step": 0, "scene_index": 0, "name": "Old Intro", "start": 0.0, "end": 32.0, "bars": 8},
                {"step": 1, "scene_index": 1, "name": "Old Chorus", "start": 32.0, "end": 64.0, "bars": 8},
            ],
        }
        (scan_dir / "daw-session.json").write_text(json.dumps(stale_meta), encoding="utf-8")

        with mock.patch.object(DR, "scan_folder", lambda _srv, _sp: scan_dir), \
                mock.patch.object(DW, "last_session", lambda: None), \
                mock.patch.object(DW.ENGINE, "session", None):
            code, res = DW.handle_post("/api/daw/auto-scenes", {"session": str(session), "max_scenes": 12})

        self.assertEqual(code, 200)
        self.assertNotEqual(res.get("source"), "initial_scan")
        names = [s["name"] for s in res["scenes"]]
        self.assertIn("Anthem Chorus", names)
        self.assertIn("Guitar Solo", names)
        self.assertNotIn("Old Chorus", names)


if __name__ == "__main__":
    unittest.main()
