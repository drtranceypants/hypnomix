"""Remix Mode AI, round 2: the review's blockers on the 2.1.3 chord/drop work.

* MIDI chord roots: a lone note tied across every chord holding it and the lowest root number won, so a bass-only
  MIDI track (E2 G2 A2 B2) read C C D E, power chords read as sus2, Am7/Bm7 read C/D, and Gsus4 read Csus2.
* The 1-step Remix flow (`build_remix(harmonic_paths=...)`) snapped every generated note back into the song's key
  after the analysis had kept a borrowed chord, so an Ab pad played A and E.
* Borrowed chords from audio were confirmed by the bass itself: a stray Ab under C read as an Ab chord.
* Drops from drums: a one-bar snare roll outweighed an 8-bar drop, a count-in became the drop, and a drumless song
  read through the full mix had its quiet verse called a drop.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hypnomix.app import daw_remix as DR  # noqa: E402


def _whole_bar_chords(chords, octave_shift=0):
    """One chord per bar, every note held for the whole bar."""
    notes = []
    for b, pitches in enumerate(chords):
        for p in pitches:
            notes.append({"pitch": p + octave_shift, "start": b * 4.0, "dur": 4.0, "vel": 96})
    return notes


def _read_midi(notes, bars):
    return DR.analyze_song({"bpm": 120, "bars": bars, "cap_bars": True, "harmonic_midi_notes": notes})


class TestMidiChordRoots(unittest.TestCase):
    def test_a_bass_only_track_reads_its_own_notes_as_roots(self):
        res = _read_midi(_whole_bar_chords([[40], [43], [45], [47]]), 4)  # E2 G2 A2 B2
        self.assertEqual([c["root_pc"] for c in res["blueprint"]["bar_chords"]], [4, 7, 9, 11])

    def test_a_single_note_takes_its_quality_from_the_key(self):
        # E minor bass line: E, G, A, B -> Em, G, Am, Bm (the triads the key builds on those notes)
        res = _read_midi(_whole_bar_chords([[40], [43], [45], [47]] * 2), 8)
        self.assertEqual((res["blueprint"]["root"], res["blueprint"]["scale"]), ("E", "Minor"))
        self.assertEqual(res["chords"][:4], ["Em", "G", "Am", "Bm"])

    def test_power_chords_read_their_lowest_note_as_root(self):
        # G5 A5 E5 F#5 voiced root + fifth + octave
        res = _read_midi(_whole_bar_chords([[43, 50, 55], [45, 52, 57], [40, 47, 52], [42, 49, 54]]), 4)
        self.assertEqual([c["root_pc"] for c in res["blueprint"]["bar_chords"]], [7, 9, 4, 6])
        self.assertFalse(any("sus" in c["quality"] for c in res["blueprint"]["bar_chords"]))

    def test_seventh_chords_in_octave_3_and_4_keep_their_roots(self):
        am7, bm7, amaj7 = [57, 60, 64, 67], [59, 62, 66, 69], [57, 61, 64, 68]
        res = _read_midi(_whole_bar_chords([am7, bm7, amaj7, am7]), 4)
        self.assertEqual([c["root_pc"] for c in res["blueprint"]["bar_chords"]], [9, 11, 9, 9])
        self.assertEqual([c["quality"] for c in res["blueprint"]["bar_chords"]][:3], ["min", "min", "maj"])

    def test_gsus4_reads_as_gsus4(self):
        res = _read_midi(_whole_bar_chords([[55, 60, 62], [55, 59, 62], [55, 60, 62], [55, 59, 62]]), 4)
        self.assertEqual(res["chords"], ["Gsus4", "G", "Gsus4", "G"])

    def test_rest_half_bars_carry_the_same_keys_as_the_others(self):
        # bar 0 silent, bar 1 changes chord mid-bar (C then G), so the half-bar list is the MIDI one
        notes = [{"pitch": p, "start": 4.0, "dur": 2.0, "vel": 96} for p in (48, 60, 64, 67)]
        notes += [{"pitch": p, "start": 6.0, "dur": 2.0, "vel": 96} for p in (43, 59, 62, 67)]
        notes += [{"pitch": p, "start": 8.0 + 4.0 * i, "dur": 4.0, "vel": 96} for i in range(2) for p in (48, 64, 67)]
        res = _read_midi(notes, 4)
        hbs = res["half_bar_chords"]
        self.assertEqual([h["label"] for h in hbs[:4]], ["Rest", "Rest", "C", "G"])
        for i, h in enumerate(hbs):
            self.assertEqual((h["half_bar"], h["half"], h["start_beat"], h["dur_beats"]),
                             (i, i % 2, float(i * 2), 2.0))

    def test_a_first_inversion_triad_keeps_its_real_root(self):
        # C/E (E3 G3 C4): three notes of C beat the E bass
        res = _read_midi(_whole_bar_chords([[52, 55, 60]] * 4), 4)
        self.assertEqual(res["chords"], ["C"] * 4)


class TestSidebarSendsChordTracksWithABassTrack(unittest.TestCase):
    """A MIDI track named "Bass" hid the Pad/Strings MIDI tracks, so only the bass line was read for chords."""

    def test_pad_midi_notes_are_sent_with_the_bass_midi_notes(self):
        from tests import test_gen_sidebar_ui as GS

        if not GS.NODE:
            self.skipTest("node is required")
        scenario = """
window.HX.S.session = {
  name: 'Demo', tempo: 120, lengthBeats: 32,
  tracks: [
    { id: 'tr-bass', name: 'Bass', type: 'midi', clips: [{ id: 'c1', start: 0,
      notes: [{ pitch: 40, start: 0, dur: 4, vel: 96 }, { pitch: 43, start: 4, dur: 4, vel: 96 }] }] },
    { id: 'tr-pad', name: 'Synth Pad', type: 'midi', clips: [{ id: 'c2', start: 0,
      notes: [{ pitch: 64, start: 0, dur: 4, vel: 90 }, { pitch: 67, start: 0, dur: 4, vel: 90 },
              { pitch: 71, start: 0, dur: 4, vel: 90 }] }] },
  ],
  returns: [],
};
window.HX.mcp = { connected: true, tools: [], call: async () => ({}) };
async function fetch(url, opts) {
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  fetchLog.push({ url, body });
  if (url === '/api/daw/remix/status') {
    return { ok: true, status: 200, json: async () => ({ ok: true, allowed: true, active_daw: 'ardour' }) };
  }
  if (url === '/api/daw/remix/analyze') {
    return { ok: true, status: 200, json: async () => ({ ok: true, blueprint: { bpm: 120, root: 'E', scale: 'Minor',
      bars: 8, bar_chords: [], sections: [] } }) };
  }
  return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
}
async function runScenario() {
  await window.HX.genSidebar.init();
  window.HX.genSidebar.open();
  await window.HX.genSidebar.analyzeSong();
  const req = fetchLog.find(f => f.url === '/api/daw/remix/analyze');
  console.log(JSON.stringify({ notes: req && req.body ? (req.body.harmonic_midi_notes || []) : null }));
}
"""
        res = GS._run_node_harness(scenario)
        pitches = sorted(int(n["pitch"]) for n in res["notes"])
        self.assertEqual(pitches, [40, 43, 64, 67, 71])


def _load_bench():
    import importlib.util

    spec = importlib.util.spec_from_file_location("hx_remix_bench_r2", ROOT / "tools" / "remix_bench.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class TestOneStepRemixKeepsBorrowedChords(unittest.TestCase):
    """The Remix Mode panel sends audio paths straight to Build. Its key snap ran after the plan was made and pulled
    the borrowed chords the analysis had kept back into the key (an Ab pad played A and E)."""

    @classmethod
    def setUpClass(cls):
        rb = _load_bench()
        cls.rows = {}
        for name in ("borrowed_chords", "minor_major_v"):
            cls.rows.update(rb.run(["audio1"], only=name)["songs"])

    def test_borrowed_chords_one_step(self):
        row = self.rows["borrowed_chords/audio1"]
        self.assertEqual(row["chord_acc"], 1.0)
        self.assertEqual(row["clash"], 0.0)

    def test_major_v_in_minor_one_step(self):
        row = self.rows["minor_major_v/audio1"]
        self.assertEqual(row["chord_acc"], 1.0)
        self.assertEqual(row["clash"], 0.0)


class TestBorrowedChordsNeedTheUpperHarmony(unittest.TestCase):
    """A stray bass note under a chord of the key, sharing a tone with it, read as a borrowed chord: the bass (and a
    bright bass's overtones) made the chord by itself."""

    SR = 22050
    C_MAJOR = {0, 2, 4, 5, 7, 9, 11}

    @classmethod
    def _bass(cls, song, half_roots, saturated):
        """A bass line: one root per half bar (pitch class), 2 beats each, plain (sine + octave) or saturated."""
        import numpy as np

        spb = 60.0 / song["bpm"]
        n = int(round(len(half_roots) * 2 * spb * cls.SR))
        out = np.zeros(n, dtype=np.float32)
        hl = int(round(2 * spb * cls.SR))
        t = np.arange(hl) / cls.SR
        for h, pc in enumerate(half_roots):
            f = 440.0 * 2.0 ** ((36 + pc - 69) / 12.0)
            if saturated:
                sig = sum(np.sin(2 * np.pi * k * f * t) / k for k in range(1, 7))
                seg = 0.30 * np.tanh(2.5 * sig)
            else:
                seg = 0.30 * (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t))
            fade = np.minimum(1.0, np.minimum(t, t[::-1]) / 0.01)
            out[h * hl:(h + 1) * hl] = (seg * fade).astype(np.float32)
        return out

    @classmethod
    def _read(cls, chart, half_roots, saturated=False):
        from hypnomix.app import daw_harmonic as DH

        rb = _load_bench()
        song = {"name": "t_stray", "key": [(0, "C", "major")], "bpm": 120.0, "chart": chart,
                "sections": [("verse", len(half_roots) // 2, 0)]}
        keys = rb.synth_stems(song, cls.SR)["Keys"]
        bass = cls._bass(song, half_roots, saturated)
        n = min(keys.size, bass.size)
        return DH.analyze_harmony_subbar(keys[:n] + bass[:n], bass[:n], cls.SR, bpm=song["bpm"])

    def _assert_diatonic(self, res, halves):
        for h in halves:
            hb = res["half_bar_chords"][h]
            self.assertTrue(set(hb["tones"]) <= self.C_MAJOR, (h, hb["label"]))
            self.assertIn(hb.get("bass_pc"), self.C_MAJOR, (h, hb["label"]))

    def test_shared_tone_stray_bass_notes_stay_in_the_key(self):
        # C+Ab, Dm+Bb, F+Bb, Am+Ab: each stray shares a tone with the chord above it
        chart = [("C", 4), ("Dm", 4), ("F", 4), ("G", 4)] * 4
        roots = [0, 0, 2, 2, 5, 5, 7, 7] * 2 + [8, 0, 10, 2, 10, 5, 7, 7] + [0, 0, 2, 2, 5, 5, 7, 7]
        res = self._read(chart, roots)
        self.assertEqual((res["root"], res["scale"]), ("C", "Major"))
        self._assert_diatonic(res, [16, 18, 20])
        self.assertTrue(all(n["pitch"] % 12 in self.C_MAJOR for n in res["bass_midi_notes"]))

    def test_a_saturated_stray_bass_stays_in_the_key(self):
        # a bright, distorted bass: its overtones hold its own 5th and major 3rd
        chart = [("C", 4), ("G", 4), ("Am", 4), ("G", 4), ("C", 4), ("G", 4), ("F", 4), ("G", 4)]
        roots = [0, 0, 3, 7, 9, 9, 6, 7, 0, 0, 8, 7, 5, 5, 10, 7]  # Eb, F#, Ab, Bb under G
        res = self._read(chart, roots, saturated=True)
        self.assertEqual((res["root"], res["scale"]), ("C", "Major"))
        self._assert_diatonic(res, [2, 6, 10, 14])

    def test_real_borrowed_chords_still_read_with_a_saturated_bass(self):
        chart = [("C", 4), ("Ab", 4), ("Bb", 4), ("C", 4), ("F", 4), ("Fm", 4), ("C", 4), ("G", 4)]
        roots = [0, 0, 8, 8, 10, 10, 0, 0, 5, 5, 5, 5, 0, 0, 7, 7]
        res = self._read(chart, roots, saturated=True)
        self.assertEqual([c["label"] for c in res["bar_chords"]][:3], ["C", "Ab", "Bb"])

    def test_a_held_bass_note_is_locked_half_bar_by_half_bar(self):
        # bar 1: Dm then Ab, the bass holds Ab through both halves (one merged 4-beat note); C major around it
        chart = [("C", 4), ("Dm", 2), ("Ab", 2), ("C", 4), ("G", 4), ("Am", 4), ("F", 4), ("G", 4), ("C", 4)]
        roots = [0, 0, 8, 8, 0, 0, 7, 7, 9, 9, 5, 5, 7, 7, 0, 0]
        res = self._read(chart, roots)
        self.assertEqual((res["root"], res["scale"]), ("C", "Major"))

        def pcs_at(beat):
            return {n["pitch"] % 12 for n in res["bass_midi_notes"] if n["start"] <= beat < n["start"] + n["dur"]}

        self.assertNotIn(8, pcs_at(5.0))  # under Dm the Ab is snapped into the key
        self.assertEqual(pcs_at(7.0), {8})  # under the Ab chord it stays Ab


def _drum_bar(b, kicks=(), snares=(), hats=()):
    return ([{"pitch": 36, "start": b * 4.0 + o, "dur": 0.25, "vel": 110} for o in kicks]
            + [{"pitch": 38, "start": b * 4.0 + o, "dur": 0.25, "vel": 110} for o in snares]
            + [{"pitch": 42, "start": b * 4.0 + o, "dur": 0.25, "vel": 90} for o in hats])


class TestDropsFromDrums(unittest.TestCase):
    @staticmethod
    def _body(drums, bars=32):
        harm = [{"pitch": p, "start": b * 4.0, "dur": 4.0, "vel": 90} for b in range(bars) for p in (48, 60, 64, 67)]
        body = {"bpm": 120, "bars": bars, "cap_bars": True, "harmonic_midi_notes": harm}
        if drums is not None:
            body["drum_midi_notes"] = drums
        return body

    @staticmethod
    def _roles(res):
        return [(s["role"], s["start_bar"], s["end_bar"]) for s in res["blueprint"]["sections"]]

    def test_a_snare_roll_buildup_is_not_the_drop(self):
        drums = []
        for b in range(4, 12):  # verse: kick on 1 and 3, quarter hats
            drums += _drum_bar(b, kicks=(0, 2), hats=(0, 1, 2, 3))
        for b, n in zip(range(12, 16), (4, 4, 8, 16)):  # snare roll build-up
            drums += _drum_bar(b, snares=[i * 4.0 / n for i in range(n)])
        for b in range(16, 24):  # half-time drop: kick on 1, snare on 3, eighth hats
            drums += _drum_bar(b, kicks=(0,), snares=(2,), hats=[i * 0.5 for i in range(8)])
        for b in range(24, 28):
            drums += _drum_bar(b, hats=(0, 1, 2, 3))
        for b in range(28, 32):
            drums += _drum_bar(b, kicks=(0,))
        roles = self._roles(DR.analyze_song(self._body(drums)))
        drops = [(a, b) for r, a, b in roles if r == "drop"]
        self.assertIn((16, 24), drops)
        self.assertFalse(any(a < 16 for a, _b in drops), roles)

    def test_a_one_bar_count_in_keeps_the_old_sections(self):
        drums = _drum_bar(0, snares=(0, 1, 2, 3))
        with_count_in = DR.analyze_song(self._body(drums))
        without = DR.analyze_song(self._body(None))
        self.assertEqual(with_count_in["blueprint"]["sections"], without["blueprint"]["sections"])

    def test_audio_drum_counts_keep_the_build_up_below_the_drop(self):
        # per-bar onset counts the audio reader gives for the benchmark's diatonic_pop drums (kicks, snares, hats):
        # about twice the hits, so MIDI-sized caps would make the build-up as busy as the drop
        counts = ([(0, 0, 0)] * 4 + [(2, 2, 1)] * 8 + [(4, 4, 4)] * 4 + [(8, 8, 8)] * 8 + [(0, 0, 0)] * 4
                  + [(2, 2, 1)] * 4)
        rows = [{"bar": b, "kicks": [0.0] * k, "snares": [1.0] * sn, "hats": [0.5] * h}
                for b, (k, sn, h) in enumerate(counts)]
        secs = DR._sections_from_drum_groove({"has_user_drums": True, "source": "drum_tracks", "bars": rows}, None, 32)
        roles = [(s["role"], s["start_bar"], s["end_bar"]) for s in secs]
        self.assertIn(("drop", 16, 24), roles)
        self.assertIn(("buildup", 12, 16), roles)

    def test_onsets_from_the_full_mix_are_not_drums(self):
        # a drumless song read through audio_path: its note attacks are counted as kicks and snares
        rows = [{"bar": b, "kicks": [0.0, 1.0] if 4 <= b < 12 else [], "snares": [0.5] if 4 <= b < 12 else [],
                 "hats": []} for b in range(32)]
        groove = {"has_user_drums": True, "source": "full_mix", "bars": rows}
        self.assertIsNone(DR._sections_from_drum_groove(groove, None, 32))
        groove["source"] = "drum_tracks"
        self.assertIsNotNone(DR._sections_from_drum_groove(groove, None, 32))


if __name__ == "__main__":
    unittest.main()
