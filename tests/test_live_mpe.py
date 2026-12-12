"""Per-note expression in a Live set's MIDI clip comes across as MPE: one member channel per note, each note's
pressure, slide and bend on that channel, values set to hold, the track's MPE mode on. A made-up set, no song."""
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mpe_testset as T                                   # noqa: E402
import test_als2ardour as TA                              # noqa: E402
from hypnomix import project as PJ                        # noqa: E402
from hypnomix.project import als2ardour as A              # noqa: E402
from hypnomix.project import live_mpe as LM               # noqa: E402
from hypnomix.project import mpe as MP                    # noqa: E402


def _list(i, nid, cc, pts):
    ev = "".join(f'<PerNoteEvent TimeOffset="{t}" Value="{v}"/>' for t, v in pts)
    return f'<PerNoteEventList Id="{i}" NoteId="{nid}" CC="{cc}"><Events>{ev}</Events></PerNoteEventList>'


# three notes that overlap: (key, start beat, length, velocity, note id) and what each carries
NOTES = ((60, 0.0, 2.0, 100, 1), (64, 0.5, 2.0, 90, 2), (67, 1.0, 2.0, 80, 3), (72, 3.5, 0.25, 70, 4))
LISTS = (_list(0, 1, -1, [(0, 0), (1, 100)]) + _list(1, 1, 74, [(0, 30)])
         + _list(2, 2, -2, [(0.25, 1024), (1.0, -2048)])               # +6 semitones, then -12
         + _list(3, 3, 74, [(0, 64), (0.5, 127)]) + _list(4, 3, 1, [(0, 5)]))      # CC 1: not a per-note kind


def clip(loop=False, end=4):
    tracks = "".join(
        f'<KeyTrack Id="{i}"><Notes><MidiNoteEvent Time="{t}" Duration="{d}" Velocity="{v}" OffVelocity="0" '
        f'NoteId="{nid}"/></Notes><MidiKey Value="{key}"/></KeyTrack>' for i, (key, t, d, v, nid) in enumerate(NOTES))
    return (f'<MidiClip Id="1" Time="0"><CurrentStart Value="0"/><CurrentEnd Value="{end}"/><Loop>'
            f'<LoopStart Value="0"/><LoopEnd Value="4"/><StartRelative Value="0"/>'
            f'<LoopOn Value="{"true" if loop else "false"}"/></Loop><Name Value="m"/><Disabled Value="false"/>'
            f'<Notes><KeyTracks>{tracks}</KeyTracks><PerNoteEventStore><EventLists>{LISTS}</EventLists>'
            f'</PerNoteEventStore></Notes></MidiClip>')


def track(tid=30, name="Pads", **kw):
    plain = TA._midi(tid, name, 500)
    a, b = plain.index("<MidiClip"), plain.index("</MidiClip>") + len("</MidiClip>")
    return plain[:a] + clip(**kw) + plain[b:]


def state(ev, beat):
    return T.state_at(ev, int(beat * LM.TICKS))


class Reader(unittest.TestCase):
    def setUp(self):
        self.c = ET.fromstring(clip())

    def test_reads_the_three_kinds_and_counts_the_rest(self):
        expr, other = LM.clip_expression(self.c)
        self.assertEqual(other, 1)
        self.assertEqual(sorted(expr), ["1", "2", "3"])
        self.assertEqual(expr["2"], {"-2": [(0.25, 1024.0), (1.0, -2048.0)]})

    def test_each_note_has_its_own_channel_and_values(self):
        expr, _ = LM.clip_expression(self.c)
        ev, facts = LM.events(A.midi_notes(self.c, ids=True), expr)
        self.assertEqual(facts, dict(shared=0, pooled=0, with_expression=3, notes=4))
        s = {d["key"]: d for d in state(ev, 1.75)}                   # all three sounding
        self.assertEqual(len({d["ch"] for d in s.values()}), 3)
        self.assertNotIn(0, {d["ch"] for d in s.values()})           # never the manager channel
        self.assertEqual((s[60]["bend"], s[60]["slide"]), (8192, 30))
        self.assertEqual(s[60]["pressure"], 100)                     # the line reached its end at beat 1
        self.assertEqual(s[64]["bend"], 8192 - 2048)                 # note 2's own bend, nobody else's
        self.assertEqual((s[67]["bend"], s[67]["slide"], s[67]["pressure"]), (8192, 127, 0))
        self.assertEqual(T.semitones(s[64]["bend"]), -12.0)

    def test_a_line_between_points_is_sampled_and_a_late_first_point_starts_the_note(self):
        expr, _ = LM.clip_expression(self.c)
        ev, _ = LM.events(A.midi_notes(self.c, ids=True), expr)
        half = next(d for d in state(ev, 0.5) if d["key"] == 60)
        self.assertEqual(half["pressure"], 50)                       # halfway along 0 -> 100
        early = next(d for d in state(ev, 0.6) if d["key"] == 64)    # before its first point at +0.25
        self.assertEqual(early["bend"], 8192 + 1024)
        steps = [t for t, m in ev if m[0] == 0xD0 | half["ch"] and 0 < t < LM.TICKS]
        self.assertTrue(all(b - a == LM.STEP for a, b in zip(steps, steps[1:])), steps[:5])

    def test_values_go_back_to_neutral_with_the_note_off_and_start_before_the_note_on(self):
        expr, _ = LM.clip_expression(self.c)
        ev, _ = LM.events(A.midi_notes(self.c, ids=True), expr)
        ch = next(m[0] & 15 for t, m in ev if m[0] & 0xF0 == 0x90 and m[1] == 64)
        mine = [(t, m) for t, m in ev if m[0] & 15 == ch]
        kinds = [m[0] & 0xF0 for _, m in mine]
        self.assertLess(max(i for i, k in enumerate(kinds[:4]) if k != 0x90), kinds.index(0x90))
        off = kinds.index(0x80)
        self.assertEqual(sorted(kinds[off + 1:off + 4]), [0xB0, 0xD0, 0xE0])
        self.assertEqual(mine[off + 1][0], mine[off][0])

    def test_more_than_fifteen_at_once_share_and_say_so(self):
        notes = [(0.0, 1.0, 40 + k, 100, str(k)) for k in range(17)]
        ev, facts = LM.events(notes, {str(k): {"-1": [(0, 9)]} for k in range(17)})
        self.assertEqual((facts["shared"], facts["pooled"]), (2, 0))
        self.assertEqual(len({m[0] & 15 for _, m in ev if m[0] & 0xF0 == 0x90}), 15)

    def test_plain_notes_in_a_crowd_go_on_one_channel_and_the_expressive_note_keeps_its_own(self):
        notes = [(0.0, 1.0, 40 + k, 100, str(k)) for k in range(17)]
        ev, facts = LM.events(notes, {"0": {"-1": [(0, 9)]}})
        self.assertEqual((facts["shared"], facts["pooled"]), (0, 16))
        s = state(ev, 0.5)
        mine = next(d for d in s if d["key"] == 40)
        self.assertEqual(mine["pressure"], 9)
        self.assertEqual({d["ch"] for d in s if d["key"] != 40}, {15})          # channel 16, and nobody else's values
        self.assertNotEqual(mine["ch"], 15)
        self.assertEqual({(d["bend"], d["pressure"], d["slide"]) for d in s if d["key"] != 40}, {(8192, 0, 64)})

    def test_a_note_on_a_shared_channel_keeps_its_values_when_the_older_note_ends(self):
        notes = [(0.0, 1.0, 40, 100, "0")] + [(0.0, 4.0, 41 + k, 100, str(k + 1)) for k in range(14)] \
            + [(0.5, 3.5, 80, 100, "x")]
        expr = {str(k): {"74": [(0, 64)]} for k in range(15)}
        expr["x"] = {"-2": [(0, 1000)]}
        ev, facts = LM.events(notes, expr)
        self.assertEqual(facts["shared"], 1)
        late = next(d for d in state(ev, 2.0) if d["key"] == 80)                 # the older note ended at beat 1
        self.assertEqual(late["bend"], 8192 + 1000)
        gone = [m for t, m in ev if t == 4 * LM.TICKS and m[0] == 0xE0 | late["ch"]]
        self.assertEqual(gone, [bytes((0xE0 | late["ch"], 0, 64))])              # neutral once its last note ends

    def test_a_step_at_the_note_on_starts_the_note_with_the_later_value(self):
        self.assertEqual(LM._line(LM.PRESSURE, [(0, 0), (0, 100), (1, 100)], 0, 1920), [(0, 100)])
        c = ET.fromstring(clip().replace(_list(1, 1, 74, [(0, 30)]), _list(1, 1, 74, [(0, 90), (0, 30), (1, 30)])))
        expr, _ = LM.clip_expression(c)
        self.assertEqual(expr["1"]["74"][:2], [(0.0, 90.0), (0.0, 30.0)])        # their order in the set is kept
        mid = LM._line(LM.BEND, [(0, 0), (0.5, 0), (0.5, 400), (1, 400)], 0, 1920)
        self.assertEqual(mid, [(0, 8192), (960, 8592)])                          # a step mid-note: one message

    def test_damaged_points_are_left_out_or_held_in_range(self):
        c = ET.fromstring(clip().replace(_list(1, 1, 74, [(0, 30)]),
                                         _list(1, 1, 74, [(0, 30), ("1e305", 5), (1, "1e308"), (2, "-1e308")])))
        expr, _ = LM.clip_expression(c)
        self.assertEqual(expr["1"]["74"], [(0.0, 30.0), (1.0, 127.0), (2.0, 0.0)])
        LM.events(A.midi_notes(c, ids=True), expr)                               # no OverflowError

    def test_a_very_long_line_is_bounded(self):
        import time
        t0 = time.time()
        line = LM._line(LM.BEND, [(0, 0), (1e6, 8000)], 0, int(1e6 * LM.TICKS))
        self.assertLessEqual(len(line), LM.SEG_MAX + 1)
        notes = [(float(k), 900000.0, 60, 100, str(k)) for k in range(600)]
        expr = {str(k): {"-2": [(j * 1000.0, (j % 2) * 8000) for j in range(900)]} for k in range(600)}
        with self.assertRaises(ValueError) as cm:
            LM.events(notes, expr)
        self.assertIn("more than", str(cm.exception))
        self.assertLess(time.time() - t0, 60)

    def test_a_gap_a_midi_file_cannot_hold_is_refused_and_a_big_file_is_quick(self):
        with self.assertRaises(ValueError):
            LM.smf([(0, b"\x90\x3c\x64"), (LM.MAX_DELTA + 1, b"\x80\x3c\x40")], 1)
        with self.assertRaises(ValueError):
            LM.smf([(0, b"\x90\x3c\x64"), (10, b"\x80\x3c\x40")], 200000)
        import time
        ev = [(k, bytes((0xE1, k & 0x7F, 64))) for k in range(300000)]
        t0 = time.time()
        data = LM.smf(ev, 1)
        self.assertLess(time.time() - t0, 20)
        self.assertEqual(len(MP.read_smf(data).events), 300000)

    def test_a_looped_clip_repeats_the_expression_each_pass(self):
        c = ET.fromstring(clip(loop=True, end=8))
        expr, _ = LM.clip_expression(c)
        ev, facts = LM.events(A.midi_notes(c, ids=True), expr)
        self.assertEqual(facts["notes"], 8)
        a = next(d for d in state(ev, 1.75) if d["key"] == 64)
        b = next(d for d in state(ev, 5.75) if d["key"] == 64)
        self.assertEqual((a["bend"], a["pressure"], a["slide"]), (b["bend"], b["pressure"], b["slide"]))

    def test_plain_notes_are_read_as_before(self):
        self.assertEqual(A.midi_notes(self.c), [(0.0, 2.0, 60, 100.0), (0.5, 2.0, 64, 90.0), (1.0, 2.0, 67, 80.0),
                                                (3.5, 0.25, 72, 70.0)])


class Whole(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        d = Path(cls._td.name)
        cls.als = als = TA.make_set(d, extra=track())
        cls.out = d / "out"
        TA._convert(als, cls.out)
        cls.session = next(cls.out.glob("*.ardour"))
        cls.root = ET.parse(cls.session).getroot()

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def route(self, name):
        return next(r for r in self.root.iter("Route") if r.get("name") == name)

    def test_the_track_is_set_to_mpe_and_the_plain_one_is_not(self):
        m = self.route("Pads").find("MPE")
        self.assertEqual((m.get("zone"), m.get("members"), m.get("member-bend-range"), m.get("global-bend-range")),
                         ("lower", "15", "48", "2"))
        self.assertIsNone(self.route("Keys").find("MPE"))

    def test_the_file_holds_the_expression_and_the_values_hold(self):
        # the exact file: "Pads*.mid" also matches the plain "Pads (simple)" track, and glob order is the
        # directory's order (APFS happened to list this one first; Linux ext4 hashes names, so it did not)
        f = next((self.out / "interchange").glob("*/midifiles/Pads (Live clip 1).mid"))
        ev = T.events_of(f)
        s = {d["key"]: d for d in state(ev, 1.75)}
        self.assertEqual((s[64]["bend"], s[60]["pressure"], s[67]["slide"]), (6144, 100, 127))
        src = next(x for x in self.root.iter("Source") if x.get("name") == f.name)
        self.assertEqual(len(MP.styles(src)), 48)
        self.assertTrue(all(v == "Discrete" for v in MP.styles(src).values()))
        plain = next(x for x in self.root.iter("Source") if x.get("name", "").startswith("Keys"))
        self.assertEqual(len(plain), 0)

    def test_the_scan_finds_only_the_note_at_the_very_start(self):
        # the made-up clip's first note sits on the clip's first tick, which the scan warns about for any clip;
        # nothing else: not merged, not on the manager channel, no glide, MPE on, values back to neutral
        found, _ = MP.checks(PJ.load(self.session))
        self.assertEqual([x["kind"] for x in found if x["track"] == "Pads"], ["clip-start"])

    def test_a_clip_whose_expression_cannot_be_written_keeps_its_notes(self):
        import unittest.mock as mock
        out = self.out.parent / "second"
        with mock.patch.object(LM, "MAX_SAMPLES", 3):
            TA._convert(self.als, out)
        rep = (out / "IMPORT-REPORT.md").read_text(encoding="utf-8")
        self.assertIn("pressure, slide and bend are not carried", rep)
        self.assertNotIn("Per-note expression carried as MPE", rep)
        mid = next(p for p in sorted(out.rglob("*.mid")) if "Pads" in p.name)
        ev = MP.read_smf(mid.read_bytes()).events
        self.assertEqual(sum(1 for e in ev if e[1] == "on"), 4)
        self.assertFalse([e for e in ev if e[1] in ("bend", "pressure")])

    def test_the_report_says_what_was_carried(self):
        rep = (self.out / "IMPORT-REPORT.md").read_text(encoding="utf-8")
        self.assertIn("Per-note expression carried as MPE (1 clip(s))", rep)
        self.assertIn("3 of 4 note(s)", rep)
        self.assertIn("1 per-note list(s) for another controller left out", rep)


if __name__ == "__main__":
    unittest.main()


class DrumTrack(unittest.TestCase):
    """A drum track played on an expressive controller gets the default kit, which plays one channel and no
    per-note bend: its notes are written plainly, not as MPE (spread over channels 2-16 the kit played them detuned)."""
    def test_drum_notes_are_plain_and_the_report_says_why(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            als = TA.make_set(d, extra=track(name="Drum Kit"))
            out = d / "out"
            TA._convert(als, out)
            root = ET.parse(next(out.glob("*.ardour"))).getroot()
            rt = next(r for r in root.iter("Route") if r.get("name") == "Drum Kit")
            self.assertIsNone(rt.find("MPE"))
            f = next((out / "interchange").glob("*/midifiles/Drum Kit*.mid"))
            chans = {m[0] & 15 for _, m in T.events_of(f) if m[0] & 0xF0 == 0x90}
            self.assertEqual(len(chans), 1)
            self.assertFalse(any(m[0] & 0xF0 == 0xE0 for _, m in T.events_of(f)))
            rep = (out / "IMPORT-REPORT.md").read_text(encoding="utf-8")
            self.assertIn("a drum track, so its per-note", rep)
            self.assertIn("MIDI track (default drum kit)", rep)
            kit_proc = next(p for p in rt.findall("Processor") if p.get("unique-id") == "urn:ardour:a-fluidsynth")
            self.assertEqual(kit_proc.find("lv2").get("state-dir"), "state1")
            ttl = out / "plugins" / kit_proc.get("id") / "state1" / "state.ttl"
            self.assertTrue(ttl.is_file())
            self.assertIn("<../../../externals/default-drum-kit.sf2>", ttl.read_text(encoding="utf-8"))


class DrumRackMpeSfz(unittest.TestCase):
    """A Drum Rack with real sampler pads or stock-synth pads plus per-note MPE expression builds an
    `.sfz` kit on `sfizz` when `sfizz` is available and preserves MPE channels, bend, pressure, and slide."""

    @staticmethod
    def _mpe_drum_clip():
        notes = ((36, 0.0, 1.0, 110, 1), (42, 0.5, 1.0, 95, 2))
        keytracks = "".join(
            f'<KeyTrack Id="{i}"><Notes><MidiNoteEvent Time="{t}" Duration="{d}" Velocity="{v}" OffVelocity="0" '
            f'NoteId="{nid}"/></Notes><MidiKey Value="{key}"/></KeyTrack>'
            for i, (key, t, d, v, nid) in enumerate(notes)
        )
        lists = (
            _list(0, 1, -2, [(0.0, 0), (0.5, -1024)])
            + _list(1, 1, -1, [(0.0, 20), (0.5, 90)])
            + _list(2, 2, 74, [(0.0, 30), (0.5, 110)])
        )
        return (
            '<MidiClip Id="1" Time="0"><CurrentStart Value="0"/><CurrentEnd Value="2"/><Loop>'
            '<LoopStart Value="0"/><LoopEnd Value="2"/><StartRelative Value="0"/>'
            '<LoopOn Value="false"/></Loop><Name Value="beat"/><Disabled Value="false"/>'
            f'<Notes><KeyTracks>{keytracks}</KeyTracks><PerNoteEventStore><EventLists>{lists}</EventLists>'
            '</PerNoteEventStore></Notes></MidiClip>'
        )

    def _drum_rack_track(self, name, branches_xml, tid=30):
        plain = TA._midi(tid, name, 500)
        a, b = plain.index("<MidiClip"), plain.index("</MidiClip>") + len("</MidiClip>")
        tr_xml = plain[:a] + self._mpe_drum_clip() + plain[b:]
        rack = f'<Devices><DrumGroupDevice Id="90"><On><Manual Value="true"/></On><Branches>{branches_xml}</Branches></DrumGroupDevice></Devices>'
        return tr_xml.replace("<Devices/>", rack, 1)

    def test_sampled_mpe_drum_rack_uses_sfizz_and_preserves_mpe(self):
        import os
        from unittest import mock
        import numpy as np
        import soundfile as sf
        from hypnomix.project import drum_kit as DK
        from hypnomix.project import import_project

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            sr = 44100
            t = np.arange(4410) / sr
            st = np.stack([0.4 * np.sin(2 * np.pi * 100 * t), 0.3 * np.sin(2 * np.pi * 100 * t)], axis=1).astype(np.float32)
            kick_p = d / "kick.wav"
            hat_p = d / "hat.wav"
            sf.write(kick_p, st, sr)
            sf.write(hat_p, st * 0.8, sr)

            branches = (
                '<DrumBranch><Name><EffectiveName Value="Kick 1"/></Name>'
                '<BranchInfo><ReceivingNote Value="92"/><ChokeGroup Value="0"/></BranchInfo>'
                '<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler><On><Manual Value="true"/></On>'
                f'<Player><MultiSampleMap><SampleParts><MultiSamplePart><Name Value="Kick"/>'
                f'<SampleRef><FileRef><Path Value="{kick_p}"/><RelativePath Value="kick.wav"/></FileRef></SampleRef>'
                '</MultiSamplePart></SampleParts></MultiSampleMap></Player></OriginalSimpler>'
                '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
                '<DrumBranch><Name><EffectiveName Value="Hihat 1"/></Name>'
                '<BranchInfo><ReceivingNote Value="86"/><ChokeGroup Value="1"/></BranchInfo>'
                '<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler><On><Manual Value="true"/></On>'
                f'<Player><MultiSampleMap><SampleParts><MultiSamplePart><Name Value="Hat"/>'
                f'<SampleRef><FileRef><Path Value="{hat_p}"/><RelativePath Value="hat.wav"/></FileRef></SampleRef>'
                '</MultiSamplePart></SampleParts></MultiSampleMap></Player></OriginalSimpler>'
                '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            )
            als = TA.make_set(d, extra=self._drum_rack_track("Sampled MPE Kit", branches))
            out = d / "out"
            with mock.patch.dict(os.environ, {"HYPNOMIX_SFIZZ_AVAILABLE": "1"}, clear=False):
                f, rep, _ = import_project.convert(als, out, log=lambda *_: None)

            root = ET.parse(f).getroot()
            rt = next(r for r in root.iter("Route") if r.get("name") == "Sampled MPE Kit")
            m = rt.find("MPE")
            self.assertIsNotNone(m)
            self.assertEqual((m.get("zone"), m.get("members"), m.get("member-bend-range"), m.get("global-bend-range")),
                             ("lower", "15", "48", "2"))

            proc = next(p for p in rt.findall("Processor") if p.get("unique-id") == DK.SFIZZ_URI)
            self.assertEqual(proc.find("lv2").get("state-dir"), "state1")
            sfz_rel = proc.find("./lv2/State/Value").get("value")
            self.assertTrue(sfz_rel.endswith(".sfz"))
            self.assertTrue((out / sfz_rel).is_file())
            ttl = (out / "plugins" / proc.get("id") / "state1" / "state.ttl").read_text(encoding="utf-8")
            self.assertIn(f"<{DK.SFIZZ_PROP_URI}> <../../../{sfz_rel}>", ttl)

            mid = next((out / "interchange").glob("*/midifiles/Sampled MPE Kit (Live clip*.mid"))
            ev = T.events_of(mid)
            note_chans = {m[0] & 15 for _, m in ev if m[0] & 0xF0 == 0x90}
            self.assertTrue(all(ch >= 1 for ch in note_chans))
            self.assertEqual(len(note_chans), 2)
            self.assertTrue(any(m[0] & 0xF0 == 0xE0 for _, m in ev))
            self.assertTrue(any(m[0] & 0xF0 == 0xB0 and m[1] == 74 for _, m in ev))

            # 2-track drum rule: no 3rd "(simple)" track; MPE MIDI muted by default, companion stem unmuted
            self.assertIsNone(next((r for r in root.iter("Route") if r.get("name") == "Sampled MPE Kit (simple)"), None))
            self.assertEqual(rt.find("MuteMaster").get("muted"), "1")
            stem_rt = next(r for r in root.iter("Route") if r.get("name") == "Sampled MPE Kit (Stem)")
            self.assertEqual(stem_rt.find("MuteMaster").get("muted"), "0")

            rep_text = rep.read_text(encoding="utf-8")
            self.assertIn("sfizz MPE drum sampler (.sfz)", rep_text)

    def test_synth_mpe_drum_rack_synthesizes_sfz_pads_and_preserves_mpe(self):
        import os
        from unittest import mock
        from hypnomix.project import drum_kit as DK
        from hypnomix.project import import_project

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            branches = (
                '<DrumBranch><Name><EffectiveName Value="Kick 1"/></Name>'
                '<BranchInfo><ReceivingNote Value="92"/><ChokeGroup Value="0"/></BranchInfo>'
                '<DeviceChain><MidiToAudioDeviceChain><Devices>'
                '<Operator><On><Manual Value="true"/></On></Operator>'
                '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
                '<DrumBranch><Name><EffectiveName Value="Hihat 1"/></Name>'
                '<BranchInfo><ReceivingNote Value="86"/><ChokeGroup Value="1"/></BranchInfo>'
                '<DeviceChain><MidiToAudioDeviceChain><Devices>'
                '<InstrumentVector><On><Manual Value="true"/></On></InstrumentVector>'
                '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            )
            als = TA.make_set(d, extra=self._drum_rack_track("Synth Drum Kit", branches, tid=31))
            out = d / "out"
            with mock.patch.dict(os.environ, {"HYPNOMIX_SFIZZ_AVAILABLE": "1"}, clear=False):
                f, rep, _ = import_project.convert(als, out, log=lambda *_: None)

            root = ET.parse(f).getroot()
            rt = next(r for r in root.iter("Route") if r.get("name") == "Synth Drum Kit")
            self.assertIsNotNone(rt.find("MPE"))
            proc = next(p for p in rt.findall("Processor") if p.get("unique-id") == DK.SFIZZ_URI)
            sfz_rel = proc.find("./lv2/State/Value").get("value")
            sfz_text = (out / sfz_rel).read_text(encoding="utf-8")
            self.assertIn("bend_up=4800", sfz_text)
            self.assertIn("group=1 off_by=1 off_mode=fast", sfz_text)

            mid = next((out / "interchange").glob("*/midifiles/Synth Drum Kit (Live clip*.mid"))
            ev = T.events_of(mid)
            self.assertEqual(len({m[0] & 15 for _, m in ev if m[0] & 0xF0 == 0x90}), 2)
            self.assertTrue(any(m[0] & 0xF0 == 0xE0 for _, m in ev))
            self.assertIn("sfizz MPE drum sampler (.sfz)", rep.read_text(encoding="utf-8"))

    def test_sampled_mpe_drum_rack_falls_back_to_plain_sf2_without_sfizz(self):
        import os
        from unittest import mock
        import numpy as np
        import soundfile as sf
        from hypnomix.project import drum_kit as DK

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            kick_p = d / "kick.wav"
            sf.write(kick_p, np.zeros((4410, 2), dtype=np.float32), 44100)
            branches = (
                '<DrumBranch><Name><EffectiveName Value="Kick 1"/></Name>'
                '<BranchInfo><ReceivingNote Value="92"/></BranchInfo>'
                '<DeviceChain><MidiToAudioDeviceChain><Devices><OriginalSimpler><On><Manual Value="true"/></On>'
                f'<Player><MultiSampleMap><SampleParts><MultiSamplePart><Name Value="Kick"/>'
                f'<SampleRef><FileRef><Path Value="{kick_p}"/><RelativePath Value="kick.wav"/></FileRef></SampleRef>'
                '</MultiSamplePart></SampleParts></MultiSampleMap></Player></OriginalSimpler>'
                '</Devices></MidiToAudioDeviceChain></DeviceChain></DrumBranch>'
            )
            als = TA.make_set(d, extra=self._drum_rack_track("Sampled Kit", branches, tid=32))
            out = d / "out"
            with mock.patch.dict(os.environ, {"HYPNOMIX_SFIZZ_AVAILABLE": "0"}, clear=False):
                TA._convert(als, out)

            root = ET.parse(next(out.glob("*.ardour"))).getroot()
            rt = next(r for r in root.iter("Route") if r.get("name") == "Sampled Kit")
            self.assertIsNone(rt.find("MPE"))
            proc = next(p for p in rt.findall("Processor") if p.get("unique-id") == DK.KIT_PLAYER_URI)
            self.assertTrue(proc.find("./lv2/State/Value").get("value").endswith(".sf2"))
