"""colour for REAPER projects (.rpp): report, --plan, --apply into a new .rpp with stock JSFX, numbered outputs,
and polite refusal of unsupported project types."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.project import reaper as RP
from tests.test_colour import BAR, BARS, SR, TEMPO, bass, drums, lead, pad


def hx(*args):
    r = subprocess.run([sys.executable, "-m", "hypnomix.cli", *map(str, args)],
                       capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


def make_rpp_song(td, names=("Pad", "Bass", "Lead", "Drums"), beats=4, name="Song.rpp"):
    td = Path(td)
    rng = np.random.default_rng(3)
    audio = dict(Pad=pad(rng), Bass=bass(), Lead=lead(rng), Drums=drums(rng))
    length = BARS * BAR
    tracks = []
    for i, n in enumerate(names):
        sf.write(str(td / f"{n}.wav"), audio[n].astype(np.float32), SR)
        tracks.append(f'''  <TRACK {{00000000-0000-0000-0000-00000000000{i + 1}}}
    NAME "{n}"
    VOLPAN 1 0 -1 -1 1
    MUTESOLO 0 0 0
    ISBUS 0 0
    FX 1
    <ITEM
      POSITION 0
      LENGTH {length:.6f}
      LOOP 0
      VOLPAN 1 0 1 -1
      SOFFS 0
      PLAYRATE 1 1 0 -1 0 0.0025
      NAME "{n}"
      IGUID {{10000000-0000-0000-0000-00000000000{i + 1}}}
      GUID {{20000000-0000-0000-0000-00000000000{i + 1}}}
      <SOURCE WAVE
        FILE "{n}.wav"
      >
    >
  >''')
    text = f'''<REAPER_PROJECT 0.1 "7.86" 1700000000
  TEMPO {TEMPO:g} {beats} 4
  SAMPLERATE {SR} 0 0
{chr(10).join(tracks)}
>
'''
    p = td / name
    p.write_text(text, encoding="utf-8")
    return p


class ColourReaper(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.td.name)
        cls.rpp = make_rpp_song(cls.dir)
        cls.orig_bytes = cls.rpp.read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def run_colour(self, *args):
        return hx("colour", self.rpp, "--out", self.dir / "report", *args)

    def test_report_finds_static_part_and_leaves_original_untouched(self):
        code, out = self.run_colour("--block", "8", "--no-clips", "--json", self.dir / "r.json")
        self.assertEqual(code, 0, out)
        doc = json.loads((self.dir / "r.json").read_text(encoding="utf-8"))
        self.assertTrue(doc["parts"]["Pad"]["static"], doc["parts"])
        self.assertLess(doc["parts"]["Pad"]["mean_change"], doc["parts"]["Lead"]["mean_change"])
        self.assertTrue(doc["findings"])
        self.assertTrue(all(f["writable"] for f in doc["findings"]))
        self.assertIn("REAPER", out)
        self.assertEqual(self.rpp.read_bytes(), self.orig_bytes)

    def test_apply_writes_new_rpp_with_muted_track_stock_fx_and_numbered_outputs(self):
        out1 = self.dir / "Song (colour).rpp"
        code, txt = self.run_colour("--block", "8", "--no-clips", "--part", "Pad", "--family", "grit", "--max", "1",
                                    "--apply", out1, "--ids", "colour-1")
        self.assertEqual(code, 0, txt)
        self.assertIn("structure OK", txt)
        self.assertTrue(out1.exists())
        self.assertEqual(self.rpp.read_bytes(), self.orig_bytes)

        proj = RP.read(out1)
        names = [t.name for t in proj.tracks]
        i = names.index("Pad")
        self.assertTrue(names[i + 1].startswith("Pad (colour: grit"), names)
        new_tr = proj.tracks[i + 1]
        self.assertTrue(new_tr.muted)
        self.assertEqual(len(new_tr.clips), 1)
        self.assertAlmostEqual(new_tr.clips[0].length, 8 * BAR, places=3)
        self.assertEqual(len(new_tr.devices), 1)
        self.assertEqual(new_tr.devices[0].kind, "JS")
        self.assertIn("Saturation", new_tr.devices[0].name)

        # Second --apply with the same output path writes a numbered file, never overwriting out1
        out1_bytes = out1.read_bytes()
        code2, txt2 = self.run_colour("--block", "8", "--no-clips", "--part", "Pad", "--family", "width", "--max", "1",
                                      "--apply", out1, "--ids", "colour-1")
        self.assertEqual(code2, 0, txt2)
        out2 = self.dir / "Song (colour) 2.rpp"
        self.assertTrue(out2.exists(), txt2)
        self.assertEqual(out1.read_bytes(), out1_bytes)
        proj2 = RP.read(out2)
        new_tr2 = proj2.tracks[names.index("Pad") + 1]
        self.assertEqual(len(new_tr2.devices), 2)
        self.assertEqual([d.kind for d in new_tr2.devices], ["JS", "JS"])

    def test_plan_and_fix_apply_approved_proposal(self):
        sd = self.dir / "scan-rpp-colour"
        code, txt = self.run_colour("--block", "8", "--no-clips", "--part", "Pad", "--family", "grit", "--max", "2",
                                    "--per-part", "2", "--plan", sd)
        self.assertEqual(code, 0, txt)
        data = json.loads((sd / "findings.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["findings"]), 2)
        self.assertEqual({f["tool"] for f in data["findings"]}, {"colour"})
        self.assertEqual(data["findings"][0]["edit"]["op"], "colour")

        hx("fix", sd, "--decide", "colour-1=skip")
        code, txt = hx("fix", sd, "--decide", "colour-2=approve", "--note", "amount=0.8")
        self.assertEqual(code, 0, txt)
        out = self.dir / "Song (fixed colour).rpp"
        code, txt = hx("fix", sd, "--approved", "--out", out)
        self.assertEqual(code, 0, txt)
        self.assertTrue(out.exists())
        proj = RP.read(out)
        colour_tracks = [t for t in proj.tracks if "colour" in t.name]
        self.assertEqual(len(colour_tracks), 1)
        self.assertTrue(colour_tracks[0].muted)
        self.assertEqual(self.rpp.read_bytes(), self.orig_bytes)

    def test_unsupported_project_refused_in_one_sentence(self):
        p = self.dir / "Song.ptx"
        p.write_text("<Session/>", encoding="utf-8")
        code, txt = hx("colour", p)
        self.assertEqual(code, 2, txt)
        lines = [l for l in txt.strip().splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, txt)

    def test_double_family_writes_muted_midi_track_in_reaper(self):
        from unittest import mock
        from hypnomix.ears import midi as EM
        from hypnomix.project import rpp as RPP, rpp_edit as RE, rpp_midi as RM
        from hypnomix.session import colour as CO

        proj = RP.read(self.rpp)
        parts, _warn, spb, N = CO.render_parts_rpp(proj)
        mix = np.sum([y[:N] for y in parts.values()], axis=0)
        args = type("A", (), dict(block=8, static=2.0, family=["double"], max=1, per_part=1, part=["Pad"],
                                  amount=0.5, octave="auto", daw="reaper"))()
        props, *_ = CO.propose(parts, mix, spb, N, args)
        self.assertEqual(len(props), 1)
        self.assertEqual(props[0]["family"], "double")

        fake_notes = [(0.12, 0.55, 60, 0.8), (0.63, 1.10, 64, 0.75), (1.15, 1.65, 67, 0.85)]
        with mock.patch.object(EM, "transcribe_array", return_value=fake_notes):
            added, notes = CO.apply_to_rpp(proj, props, {props[0]["id"]}, heard=parts.tracks, parts=parts)
        self.assertEqual(len(added), 1, notes)
        self.assertIn("MIDI item", notes[0])
        out = self.dir / "Song (double).rpp"
        RPP.save(proj.native, out)
        self.assertEqual(RE.check(self.rpp, out, added=added), [])
        self.assertEqual(self.rpp.read_bytes(), self.orig_bytes)

        proj2 = RP.read(out)
        tr = next(t for t in proj2.tracks if t.name == added[0])
        self.assertTrue(tr.muted)
        self.assertLess(tr.volume, next(t for t in proj2.tracks if t.name == "Pad").volume)
        midi_src = next(ch for it in tr.native.chunks("ITEM") for ch in it.chunks("SOURCE") if len(ch.tokens) > 1 and ch.tokens[1] == "MIDI")
        read_notes, _end_qn, _ppq = RM.read_midi_source(midi_src)
        self.assertEqual([n[2] for n in read_notes], [60, 64, 67])

    def test_apply_refuses_a_non_rpp_output_name(self):
        out = self.dir / "Song (colour).als"
        code, txt = self.run_colour("--block", "8", "--no-clips", "--part", "Pad", "--family", "grit", "--max", "1",
                                    "--apply", out, "--ids", "colour-1")
        self.assertEqual(code, 2, txt)
        self.assertIn(".rpp", txt)
        self.assertFalse(out.exists())


class ColourReaperFixRun(unittest.TestCase):
    def test_two_colour_copies_and_a_reorder_in_one_fix_run_on_a_project_with_a_send(self):
        """Each approved colour finding inserts its copy on its own; with a send in the project the second insert
        used to crash, and a reorder approved in the same run used to refuse the extra tracks."""
        from hypnomix import project as PJ
        from hypnomix.project import rpp_edit as E
        from hypnomix.workflow import fix_project as FP
        with tempfile.TemporaryDirectory() as td:
            src = make_rpp_song(td, name="Sends.rpp")
            text = src.read_text(encoding="utf-8").rstrip().rstrip(">")
            text += ('  <TRACK {00000000-0000-0000-0000-000000000009}\n    NAME "Verb"\n    ISBUS 0 0\n'
                     "    AUXRECV 0 0 0.5 0 0 0 0 0 0 -1:U 0 -1 ''\n  >\n>\n")
            src.write_text(text, encoding="utf-8")
            sd = Path(td) / "scan"
            code, txt = hx("colour", src, "--out", Path(td) / "report", "--block", "8", "--no-clips", "--part", "Pad",
                           "--family", "grit", "--max", "2", "--per-part", "2", "--plan", sd)
            self.assertEqual(code, 0, txt)
            items = json.loads((sd / "findings.json").read_text(encoding="utf-8"))["findings"]
            self.assertEqual(len(items), 2)
            items.append(dict(id="order-1", tool="order", kind="order", track="", where="",
                              edit=dict(op="order", order=[0, 1, 2, 4, 3])))
            p = PJ.load(src)
            log, failed, skipped = [], [], []
            done = FP.apply_edits(p, items, {}, log, failed, skipped)
            self.assertEqual(sorted(done), ["colour-1", "colour-2", "order-1"], (failed, skipped))
            out = Path(td) / "Sends (fixed).rpp"
            E.save(p, out)
            self.assertEqual(E.check(src, out, added=p.added_tracks), [])
            proj = RP.read(out)
            verb = next(t for t in proj.tracks if t.name == "Verb")
            senders = sorted(proj.tracks[int(l.tokens[1])].name for l in verb.native.lines("AUXRECV"))
            self.assertEqual(senders, ["Pad"] + sorted(p.added_tracks))


class ColourReaperMeter(unittest.TestCase):
    def test_bars_in_three_four_are_the_projects_own_bars(self):
        """In 3/4 a bar is three beats: the copy --apply writes starts on the bar the report names."""
        with tempfile.TemporaryDirectory() as td:
            src = make_rpp_song(td, beats=3, name="Waltz.rpp")
            out = Path(td) / "Waltz (colour).rpp"
            code, txt = hx("colour", src, "--out", Path(td) / "report", "--block", "8", "--no-clips", "--part", "Pad",
                           "--family", "grit", "--max", "1", "--json", Path(td) / "r.json", "--apply", out,
                           "--ids", "colour-1")
            self.assertEqual(code, 0, txt)
            doc = json.loads((Path(td) / "r.json").read_text(encoding="utf-8"))
            f = doc["findings"][0]["colour"]
            bar = 3 * 60.0 / TEMPO
            self.assertGreaterEqual(doc["sections"][-1]["bars"][1], int(BARS * BAR / bar), doc["sections"])
            proj = RP.read(out)
            names = [t.name for t in proj.tracks]
            new_tr = proj.tracks[names.index("Pad") + 1]
            self.assertAlmostEqual(new_tr.clips[0].start, (f["bar0"] - 1) * bar, places=3)
            self.assertAlmostEqual(new_tr.clips[0].length, (f["bar1"] - f["bar0"] + 1) * bar, places=3)


if __name__ == "__main__":
    unittest.main()
