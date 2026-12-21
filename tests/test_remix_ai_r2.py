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


if __name__ == "__main__":
    unittest.main()
