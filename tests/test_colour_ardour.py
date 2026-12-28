"""colour for HypnoDAW sessions: report, --plan, and --apply writing a new .ardour snapshot with
switched-off tracks and Studio plug-ins, leaving the original snapshot byte-identical."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix import project as PJ
from hypnomix.session import colour_ardour as CA
from tests import test_colour as TC

SR = 22050
SC = 282240000
TEMPO = TC.TEMPO
BAR = TC.BAR
BARS = TC.BARS


def a(sec):
    return f"a{int(round(sec * SC))}"


def hx(*args):
    r = subprocess.run([sys.executable, "-m", "hypnomix.cli", *map(str, args)],
                       capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


def make_studio_session(td, names=("Pad", "Bass", "Lead", "Drums")):
    """Create a minimal HypnoDAW session folder with synthetic audio (A B A B, 8 bars each)."""
    session_dir = Path(td) / "Demo"
    audio_dir = session_dir / "interchange" / "Demo" / "audiofiles"
    audio_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(3)
    audio = dict(Pad=TC.pad(rng), Bass=TC.bass(), Lead=TC.lead(rng), Drums=TC.drums(rng))
    dur = BARS * BAR

    sources, routes, playlists = [], [], []
    routes.append(
        '    <Route version="7003" id="100" name="Master" default-type="audio">\n'
        '      <PresentationInfo order="0" flags="MasterOut,OrderSet"/>\n'
        '      <Processor id="101" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>\n'
        '    </Route>'
    )
    for i, n in enumerate(names):
        sf.write(str(audio_dir / f"{n}.wav"), audio[n].astype(np.float32), SR)
        sid = 10 + i
        rid = 200 + i * 20
        pid = 500 + i
        sources.append(f'    <Source name="{n}.wav" type="audio" flags="" id="{sid}" captured-for="{n}" channel="0" origin=""/>')
        routes.append(
            f'    <Route version="7003" id="{rid}" name="{n}" default-type="audio" audio-playlist="{pid}">\n'
            f'      <PresentationInfo order="{i + 1}" flags="AudioTrack,OrderSet"/>\n'
            f'      <MuteMaster muted="0"/>\n'
            f'      <Controllable name="mute" value="0"/>\n'
            f'      <Processor id="{rid + 1}" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor>\n'
            f'    </Route>'
        )
        playlists.append(
            f'    <Playlist id="{pid}" name="{n}" type="audio" frozen="0" combine-ops="0" pgroup-id="grp-{i}" shared-with-ids="{rid + 5}">\n'
            f'      <Region id="{600 + i}" name="{n}.1" muted="0" opaque="1" start="{a(0)}" length="{a(dur)}@{a(0)}" '
            f'layering-index="0" scale-amplitude="1" envelope-active="0" fade-in-active="0" fade-out-active="0" '
            f'type="audio" source-0="{sid}"/>\n'
            f'    </Playlist>'
        )

    xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Session version="7003" name="Demo" sample-rate="{SR}" id-counter="1000">\n'
        f'  <TempoMap superclocks-per-second="{SC}">\n'
        f'    <Tempos><Tempo sclock="0" bpm="{TEMPO}" note-type="4" type="Constant"/></Tempos>\n'
        f'    <Meters><Meter sclock="0" note-type="4" divisions-per-bar="4"/></Meters>\n'
        f'  </TempoMap>\n'
        f'  <Sources>\n' + "\n".join(sources) + '\n  </Sources>\n'
        f'  <Routes>\n' + "\n".join(routes) + '\n  </Routes>\n'
        f'  <Playlists>\n' + "\n".join(playlists) + '\n  </Playlists>\n'
        f'</Session>\n'
    )
    snap = session_dir / "Demo.ardour"
    snap.write_text(xml, encoding="utf-8")
    return session_dir, snap


class StudioColourRecipes(unittest.TestCase):
    def test_every_family_has_studio_plugins(self):
        tr = dict(bands=[-12, -10, -8, -12, -18, -24], centroid=900, density=1.5, level_db=-18.0, active=0.9)
        y = np.sin(2 * np.pi * 220 * np.arange(SR) / SR).astype(np.float32) * 0.3
        for fam in ("width", "grit", "space", "movement", "octave", "double"):
            steps = CA.studio_recipe(fam, tr, "tonal", 0.5)
            self.assertTrue(steps, fam)
            for st in steps:
                self.assertIn("plugin", st)
                self.assertIn("values", st)
                self.assertIn("say", st)
            out = CA.studio_preview_model(y, fam, steps, tr, sr=SR)
            self.assertEqual(out.shape, (len(y), 2), fam)
            self.assertTrue(np.all(np.isfinite(out)), fam)
            self.assertGreater(float(np.max(np.abs(out))), 1e-4, fam)


class StudioColourPlugins(unittest.TestCase):
    def test_utility_and_reverb_ports_follow_the_plugin_descriptions(self):
        import xml.etree.ElementTree as ET
        tr = dict(bands=[-12, -10, -8, -12, -18, -24], centroid=900, density=1.5, level_db=-18.0, active=0.9)
        n = [0]

        def ids():
            n[0] += 1
            return n[0]
        rt = ET.Element("Route")
        for fam in ("width", "space"):
            for st in CA.studio_recipe(fam, tr, "tonal", 0.5):
                CA._write_plugin(rt, st, ids)
        procs = {p.get("name"): p for p in rt.findall("Processor")}
        util = {c.get("symbol"): (c.get("parameter"), c.get("value")) for c in procs["Hypnomix Utility"].findall("Controllable")}
        self.assertEqual(util["bassmono"], ("3", "1"))
        self.assertEqual(util["bassfreq"][0], "4")
        self.assertEqual(util["mono"], ("2", "0"), "the copy must stay stereo")
        self.assertEqual(util["enable"][0], "10")
        rev = {c.get("symbol"): (c.get("parameter"), c.get("value")) for c in procs["ACE Reverb"].findall("Controllable")}
        self.assertEqual(rev["blend"][0], "4")
        self.assertEqual(rev["roomsz"][0], "5")
        self.assertGreaterEqual(float(rev["roomsz"][1]), 0.5)
        self.assertEqual(rev["enable"][0], "6")

    def test_copied_route_ports_take_the_new_name(self):
        import xml.etree.ElementTree as ET
        rt = ET.fromstring('<Route name="Pad"><IO name="Pad" direction="Input"><Port name="Pad/audio_in 1"/></IO>'
                           '<IO name="Pad" direction="Output"><Port name="Pad/audio_out 1"><Connection other="Master/audio_in 1"/>'
                           '</Port></IO><Processor id="9" name="Pad" type="main-outs"/></Route>')
        CA._rename_io(rt, "Pad", "Pad (colour: grit)")
        self.assertEqual({io.get("name") for io in rt.findall("IO")}, {"Pad (colour: grit)"})
        self.assertEqual(sorted(p.get("name") for p in rt.iter("Port")),
                         ["Pad (colour: grit)/audio_in 1", "Pad (colour: grit)/audio_out 1"])
        self.assertEqual(rt.find("IO/Port/Connection").get("other"), "Master/audio_in 1")
        self.assertEqual(rt.find("Processor").get("name"), "Pad (colour: grit)")


class StudioColourSession(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.session_dir, self.snap = make_studio_session(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_report_and_plan(self):
        out_dir = Path(self.td.name) / "out"
        plan_dir = Path(self.td.name) / "plan"
        rc, out = hx("colour", self.session_dir, "--block", "8", "--no-clips", "--out", out_dir, "--plan", plan_dir)
        self.assertEqual(rc, 0, out)
        self.assertTrue((out_dir / "COLOUR.md").exists())
        doc = json.loads((out_dir / "colour.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(doc["findings"]), 1)
        self.assertTrue((plan_dir / "findings.json").exists())
        scan = json.loads((plan_dir / "scan.json").read_text(encoding="utf-8"))
        self.assertEqual(scan["mode"], "ardour")

    def test_apply_writes_new_snapshot_and_keeps_original_identical(self):
        orig_bytes = self.snap.read_bytes()
        out_dir = Path(self.td.name) / "out"
        new_snap = self.session_dir / "Demo (colour).ardour"
        rc, out = hx("colour", self.session_dir, "--block", "8", "--no-clips", "--out", out_dir,
                     "--apply", new_snap.name, "--ids", "colour-1")
        self.assertEqual(rc, 0, out)
        self.assertTrue(new_snap.exists())
        # Original snapshot is byte-identical
        self.assertEqual(self.snap.read_bytes(), orig_bytes)
        # New snapshot parses back cleanly with the new switched-off track, its plug-ins and regions
        orig_p = PJ.load(self.snap)
        new_p = PJ.load(new_snap)
        self.assertEqual(len(new_p.tracks), len(orig_p.tracks) + 1)
        added = [t for t in new_p.tracks if "(colour:" in t.name]
        self.assertEqual(len(added), 1)
        tr = added[0]
        self.assertTrue(tr.muted, "new colour track must be switched off (muted) by default")
        self.assertGreaterEqual(len(tr.clips), 1, "new colour track must hold the trimmed regions")
        self.assertGreaterEqual(len(tr.devices), 1, "new colour track must have Studio plug-ins")
        import xml.etree.ElementTree as ET
        orders = {rt.get("name"): int(rt.find("PresentationInfo").get("order"))
                  for rt in ET.parse(new_snap).getroot().find("Routes").findall("Route")}
        self.assertEqual(len(set(orders.values())), len(orders), "track orders stay unique")
        part = tr.name.split(" (colour:")[0]
        self.assertEqual(orders[tr.name], orders[part] + 1, "the copy sits right after its part")
        new_pl = next(pl for pl in ET.parse(new_snap).getroot().find("Playlists").findall("Playlist")
                      if pl.get("name") == tr.name)
        self.assertEqual(new_pl.get("frozen"), "0")
        self.assertEqual(new_pl.get("combine-ops"), "0")
        self.assertEqual(new_pl.get("shared-with-ids"), "", "the copy's playlist is not shared with the part's")
        self.assertEqual(new_pl.get("pgroup-id"), "", "and is in no playlist group")

    def test_plan_approve_and_fix_writes_snapshot(self):
        orig_bytes = self.snap.read_bytes()
        out_dir = Path(self.td.name) / "out"
        plan_dir = Path(self.td.name) / "plan"
        rc, out = hx("colour", self.session_dir, "--block", "8", "--no-clips", "--out", out_dir, "--plan", plan_dir)
        self.assertEqual(rc, 0, out)
        findings = json.loads((plan_dir / "findings.json").read_text(encoding="utf-8"))["findings"]
        self.assertGreaterEqual(len(findings), 1)
        self.assertEqual(findings[0]["applies"], "set")
        self.assertIn("id", findings[0]["colour"])
        self.assertIn("octave", findings[0]["colour"])
        fid = findings[0]["id"]

        rc2, out2 = hx("fix", plan_dir, "--decide", f"{fid}=approve", "--note", "amount=0.3")
        self.assertEqual(rc2, 0, out2)

        new_snap = self.session_dir / "Demo (fixed).ardour"
        rc3, out3 = hx("fix", plan_dir, "--approved", "--out", new_snap)
        self.assertEqual(rc3, 0, out3)
        self.assertEqual(self.snap.read_bytes(), orig_bytes, "original snapshot must remain byte-identical")
        self.assertTrue(new_snap.exists(), out3)
        orig_p = PJ.load(self.snap)
        new_p = PJ.load(new_snap)
        self.assertEqual(len(new_p.tracks), len(orig_p.tracks) + 1)
        added = [t for t in new_p.tracks if "(colour:" in t.name]
        self.assertEqual(len(added), 1)
        self.assertTrue(added[0].muted)
        self.assertGreaterEqual(len(added[0].devices), 1)

    def test_fix_honours_note_amount_and_reports_a_missing_part(self):
        from hypnomix.workflow import fix_ardour as FA
        plan_dir = Path(self.td.name) / "plan"
        rc, out = hx("colour", self.session_dir, "--block", "8", "--no-clips", "--out", Path(self.td.name) / "out",
                     "--plan", plan_dir)
        self.assertEqual(rc, 0, out)
        f = json.loads((plan_dir / "findings.json").read_text(encoding="utf-8"))["findings"][0]
        gone = json.loads(json.dumps(f))
        gone["id"] = gone["colour"]["id"] = "colour-gone"
        gone["colour"]["part"] = "Nowhere"
        c = f["colour"]
        strong = CA.studio_recipe(c["family"], c["traits"], c["role"], 1.0, c["octave"])
        new_snap = self.session_dir / "Demo (fix amount).ardour"
        wrote, log, failed, skipped = FA.run(plan_dir, {}, self.snap, new_snap, [f, gone],
                                             {f["id"]: {"decision": "approve", "note": "amount=1"}}, verify=False)
        self.assertEqual(wrote, new_snap, log)
        self.assertEqual(failed, [])
        self.assertEqual([s[0]["id"] for s in skipped], ["colour-gone"], "a proposal that wrote nothing is reported")
        self.assertTrue(any(st["say"] in "\n".join(log) for st in strong), "amount=1 from the note is used")

    def test_apply_refuses_overwrite_and_other_folder(self):
        out_dir = Path(self.td.name) / "out"
        rc, out = hx("colour", self.snap, "--block", "8", "--no-clips", "--out", out_dir,
                     "--apply", self.snap.name, "--ids", "colour-1")
        self.assertNotEqual(rc, 0)
        self.assertIn("overwrite", out.lower())

        other = Path(self.td.name) / "elsewhere.ardour"
        rc2, out2 = hx("colour", self.snap, "--block", "8", "--no-clips", "--out", out_dir,
                       "--apply", other, "--ids", "colour-1")
        self.assertNotEqual(rc2, 0)
        self.assertIn("session's own folder", out2.lower())

    def test_double_family_writes_midi_track_and_smf_in_session(self):
        from unittest import mock
        from hypnomix.ears import midi as EM
        from hypnomix.project import ardour_edit as AE
        from hypnomix.session import colour as CO

        orig_bytes = self.snap.read_bytes()
        p = PJ.load(self.snap)
        parts, _warn, _tempo, spb, N = CA.render_parts(p, CO.SR)
        mix = np.sum([y[:N] for y in parts.values()], axis=0)
        args = type("A", (), dict(block=8, static=2.0, family=["double"], max=1, per_part=1, part=["Pad"],
                                  amount=0.5, octave="auto", daw="ardour"))()
        props, *_ = CO.propose(parts, mix, spb, N, args)
        self.assertEqual(len(props), 1)
        self.assertEqual(props[0]["family"], "double")

        fake_notes = [(0.12, 0.55, 60, 0.8), (0.63, 1.10, 64, 0.75), (1.15, 1.65, 67, 0.85)]
        with mock.patch.object(EM, "transcribe_array", return_value=fake_notes):
            added, notes = CA.apply_to_session(p, props, {props[0]["id"]}, parts=parts)
        self.assertEqual(len(added), 1, notes)
        self.assertIn("MIDI region", notes[0])

        new_snap = self.session_dir / "Demo (double).ardour"
        AE.save(p, new_snap)
        self.assertEqual(AE.check(self.snap, new_snap, added_tracks=added), [])
        self.assertEqual(self.snap.read_bytes(), orig_bytes)

        midi_files = list((self.session_dir / "interchange" / "Demo" / "midifiles").glob("*.mid"))
        self.assertEqual(len(midi_files), 1)
        parsed = EM._parse_smf_notes(midi_files[0], default_bpm=TEMPO)
        self.assertEqual([n[2] for n in parsed], [60, 64, 67])

        p2 = PJ.load(new_snap)
        tr = next(t for t in p2.tracks if t.name == added[0])
        self.assertTrue(tr.muted)
        self.assertEqual(tr.kind, "midi")

    def test_broken_session_refused_with_exit_2(self):
        bad = Path(self.td.name) / "broken.ardour"
        bad.write_text("not xml at all", encoding="utf-8")
        rc, out = hx("colour", bad, "--no-clips")
        self.assertEqual(rc, 2, out)
        self.assertIn("not a readable", out.lower())


if __name__ == "__main__":
    unittest.main()
