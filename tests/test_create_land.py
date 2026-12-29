"""land: put a kept part where you work, as new files and new switched-off tracks, never in place.

What is measured here: the REAPER MIDI source encoding (ticks, the event lines, the end marker, the item length through a
tempo map), that a new project re-reads with the same tracks and notes, that with the new tracks taken out it is the original
line for line, report-first behaviour, never writing over a file, determinism, the Live set structure check, and the errors a
person can fix. Nothing here judges how a part sounds, and nothing here opened a file in REAPER or Live.
"""
import contextlib
import gzip
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix import project                                   # noqa: E402
from hypnomix.create import CreateError, land, out as O, params as P, sheet as S, smf  # noqa: E402
from hypnomix.create.notes import Part                         # noqa: E402
from hypnomix.project import rpp, rpp_midi as M                # noqa: E402
from hypnomix.session import check as live_check               # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
_CACHE = {}

MIDI_TRACK = """<MidiTrack Id="9"><Name><EffectiveName Value="Keys"/><UserName Value="Keys"/></Name>
 <TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes>
 <DeviceChain><Mixer><Volume><Manual Value="1"/><AutomationTarget Id="190"/></Volume>
  <Pan><Manual Value="0"/><AutomationTarget Id="191"/></Pan>
  <Speaker><Manual Value="true"/><AutomationTarget Id="192"/></Speaker><Sends/></Mixer>
  <MainSequencer><ClipTimeable><ArrangerAutomation><Events>
   <MidiClip Id="0" Time="0"><CurrentStart Value="0"/><CurrentEnd Value="4"/>
    <Loop><LoopStart Value="0"/><LoopEnd Value="4"/><StartRelative Value="0"/><LoopOn Value="true"/><OutMarker Value="4"/>
     <HiddenLoopStart Value="0"/><HiddenLoopEnd Value="4"/></Loop>
    <Name Value="old"/><Disabled Value="false"/><Envelopes><Envelopes/></Envelopes>
    <Notes><KeyTracks><KeyTrack Id="0"><Notes><MidiNoteEvent Time="0" Duration="1" Velocity="100" VelocityDeviation="0"
      OffVelocity="64" Probability="1" IsEnabled="true" NoteId="1"/></Notes><MidiKey Value="60"/></KeyTrack></KeyTracks>
     <PerNoteEventStore><EventLists/></PerNoteEventStore><NoteProbabilityGroups/>
     <ProbabilityGroupIdGenerator><NextId Value="1"/></ProbabilityGroupIdGenerator><NoteIdGenerator><NextId Value="2"/></NoteIdGenerator></Notes>
   </MidiClip></Events></ArrangerAutomation></ClipTimeable>
   <ClipSlotList><ClipSlot><ClipSlot><Value/></ClipSlot></ClipSlot></ClipSlotList></MainSequencer>
  <DeviceChain><Devices><InstrumentVector Id="0"><On><Manual Value="true"/><AutomationTarget Id="193"/></On></InstrumentVector></Devices></DeviceChain>
 </DeviceChain></MidiTrack>"""
DRUM_TRACK = MIDI_TRACK.replace('Id="9"', 'Id="10"').replace('"Keys"', '"Kit"').replace("InstrumentVector", "DrumGroupDevice") \
    .replace('Id="190"', 'Id="290"').replace('Id="191"', 'Id="291"').replace('Id="192"', 'Id="292"').replace('Id="193"', 'Id="293"')


def world(name="base", **kw):
    """One small song with a REAPER project, a Live set (with MIDI tracks too), a sheet and run folders of takes, built once."""
    key = (name, tuple(sorted(kw.items())))
    if key in _CACHE:
        return _CACHE[key]
    td = tempfile.TemporaryDirectory()
    d = Path(td.name)
    kw.setdefault("bars", 8)
    s = F.song(**kw)
    song_dir = d / "song"
    song_dir.mkdir()
    s.write_wavs(song_dir)
    s.write_rpp(song_dir)
    als = s.write_als(song_dir)
    plain = song_dir / "plain.als"
    shutil.copy(als, plain)
    text = gzip.open(als).read().decode()
    text = text.replace("</Tracks>", MIDI_TRACK + DRUM_TRACK + "</Tracks>")
    with gzip.open(als, "wb") as fh:
        fh.write(text.encode())
    sh = json.loads(json.dumps(s.sheet))
    sh["source"]["mix"] = "mix.wav"
    sh["source"]["path"] = "fixture.rpp"
    S.save(song_dir / "sheet.json", sh)
    tm = s.timemap
    tk = d / "takes"
    bass = s.grid_parts["Bass"]
    kick = s.grid_parts["Kick"]
    sr = 44100
    rng = np.random.default_rng(3)
    tone = (0.2 * np.sin(2 * np.pi * 220 * np.arange(int(1.5 * sr)) / sr)).astype(np.float32)
    stereo = np.stack([tone, tone], 1)
    runs = {
        "bass": make_run(tk, "part", {1: {"mid": [bass]}, 2: {"mid": [bass.copy([n.moved(dp=12) for n in bass.notes])]}}, sh, tm),
        "drums": make_run(tk, "drums", {1: {"mid": [kick], "wav": {"take-1-sketch.wav": stereo * 0.5}}}, sh, tm),
        "cloud": make_run(tk, "granulate", {1: {"wav": {"take-1.wav": stereo}}, 2: {"wav": {"take-2.wav": stereo * 0.7}}}, sh, tm,
                          params={"bars": "5-8"}),
        "both": make_run(tk, "sampler", {1: {"mid": [bass], "wav": {"take-1.wav": stereo}}}, sh, tm),
    }
    _CACHE[key] = dict(td=td, s=s, dir=d, song=song_dir, sheet=song_dir / "sheet.json", rpp=song_dir / "fixture.rpp", als=als,
                       plain_als=plain, runs=runs, tm=tm, sh=sh, bass=bass, kick=kick, stereo=stereo)
    return _CACHE[key]


def make_run(folder, command, takes, sheet, tm, params=None):
    run = O.Run(command, params or {}, out=folder, takes=len(takes), now="2026-01-31")
    run.use_sheet(sheet)
    for n, spec in takes.items():
        if spec.get("mid"):
            run.write_mid(f"take-{n}.mid", spec["mid"], tm, take=n)
        for nm, y in spec.get("wav", {}).items():
            run.write_wav(nm, y, 44100, take=n)
    with contextlib.redirect_stdout(io.StringIO()):
        run.finish()
    return run._folder


def tearDownModule():
    for v in _CACHE.values():
        v["td"].cleanup()
    _CACHE.clear()


class Base(unittest.TestCase):
    """A fresh project folder per test: copies of the project, the sets and the sheet (no audio is copied: land never reads it)."""

    def setUp(self):
        self.w = world()
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)
        self.proj = self.tmp / "proj"
        self.proj.mkdir()
        for n in ("fixture.rpp", "fixture.als", "plain.als", "sheet.json"):
            shutil.copy(self.w["song"] / n, self.proj / n)
        self.rpp = self.proj / "fixture.rpp"
        self.als = self.proj / "fixture.als"
        self.sheet = self.proj / "sheet.json"
        self.out = self.tmp / "out"

    def tearDown(self):
        self._td.cleanup()

    def run_land(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            land.main([str(x) for x in argv])
        return buf.getvalue()

    def refused(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(CreateError) as cm:
            land.main([str(x) for x in argv])
        return str(cm.exception)

    def snapshot(self, *roots):
        """{relative path: bytes} of every file under the folders (to prove nothing was written or changed)."""
        out = {}
        for r in roots:
            for p in sorted(Path(r).rglob("*")):
                if p.is_file():
                    out[str(p)] = p.read_bytes()
        return out

    def new_sessions(self, ext):
        return sorted(p for p in self.proj.glob(f"*{ext}") if "hypnomix land" in p.name)


# ================================================================ the REAPER MIDI source
class MidiSourceTest(unittest.TestCase):
    def test_note_events_encoding(self):
        ev, end = M.note_events([(0.0, 1.0, 60, 100, 0), (1.0, 2.0, 62, 90, 0)], 4.0)
        self.assertEqual(end, 4 * M.TICKS)
        self.assertEqual(ev[0], (0, 0x90, 60, 100))
        self.assertEqual(ev[1], (960, 0x80, 60, 0))             # the note-off sorts before the next note-on at one tick
        self.assertEqual(ev[2], (960, 0x90, 62, 90))
        self.assertEqual(ev[3], (1920, 0x80, 62, 0))
        self.assertEqual(ev[-1], (end, 0xB0, 0x7B, 0))           # all notes off marks the end of the source

    def test_ticks_velocity_channel_and_overlap(self):
        ev, end = M.note_events([(0.0, 5.0, 60, 200, 9), (1.0, 2.0, 60, 0, 9), (0.5, 0.0, 61, 80, 1), (9.0, 1.0, 62, 80, 0)], 2.0)
        ons = [e for e in ev if e[1] & 0xF0 == 0x90]
        self.assertTrue(all(1 <= e[3] <= 127 for e in ons))     # velocity clamped to 1..127
        self.assertTrue(all(e[1] & 0x0F in (9, 1) for e in ev[:-1]))
        self.assertEqual(sum(1 for e in ons if e[2] == 62), 0)   # a note starting after the end is dropped
        first = [e for e in ev if e[2] == 60]
        offs = [e for e in first if e[1] & 0xF0 == 0x80]
        self.assertEqual(offs[0][0], 960)                        # the first note is cut where the next of its pitch starts
        self.assertGreaterEqual(min(e[0] for e in ev if e[1] & 0xF0 == 0x80 and e[2] == 61) - 480, 1)  # at least one tick long

    def test_source_chunk_round_trip(self):
        notes = [(0.25, 1.0, 36, 100, 9), (0.5, 0.75, 38, 70, 9), (2.0, 3.5, 64, 55, 0)]
        t = M.Tempo(100.0)
        lines, info = M.midi_item("    ", 1.5, notes, 4.0, t, "x", "k", 3)
        root = rpp.parse("<R\n" + "\n".join(["  <TRACK {A}", *lines, "  >"]) + "\n>")
        src = root.chunk("TRACK").chunk("ITEM").chunk("SOURCE")
        got, end_qn, ppq = M.read_midi_source(src)
        self.assertEqual(ppq, 960)
        self.assertEqual(end_qn, 4.0)
        self.assertEqual([(g[2], g[3], g[4]) for g in got], [(36, 100, 9), (38, 70, 9), (64, 55, 0)])
        for g, n in zip(got, notes):
            self.assertAlmostEqual(g[0], n[0], delta=1 / 960.0)
            self.assertAlmostEqual(g[1], n[1], delta=1 / 960.0)
        self.assertEqual(info["notes"], 3)
        self.assertEqual(src.line("HASDATA").tokens, ["HASDATA", "1", "960", "QN"])
        self.assertEqual(src.line("IGNTEMPO").tokens, ["IGNTEMPO", "0", "100", "4", "4"])

    def test_event_lines_are_deltas_in_hex(self):
        lines, _ = M.midi_item("", 0.0, [(0.0, 0.5, 60, 100, 0)], 1.0, M.Tempo(120.0), "x", "k", 1)
        ev = [l.strip() for l in lines if l.strip().startswith("E ")]
        self.assertEqual(ev, ["E 0 90 3c 64", "E 480 80 3c 00", "E 480 b0 7b 00"])

    def test_item_length_in_seconds_through_the_tempo(self):
        lines, info = M.midi_item("", 2.0, [(0, 1, 60, 80, 0)], 8.0, M.Tempo(100.0), "x", "k", 1)
        self.assertAlmostEqual(info["length"], 8.0 * 60.0 / 100.0, places=6)
        # through a tempo that changes: 4 quarter notes from 0 s at 120 BPM then 60 BPM
        t = M.Tempo(120.0, points=[(0.0, 120.0, 1), (2.0, 60.0, 1)])
        _, info2 = M.midi_item("", 0.0, [(0, 1, 60, 80, 0)], 6.0, t, "x", "k", 1)
        self.assertAlmostEqual(info2["length"], 2.0 + 2.0 * 60.0 / 60.0, places=5)      # 4 QN in 2 s, then 2 QN in 2 s
        self.assertAlmostEqual(t.sec(t.qn(3.7)), 3.7, places=6)

    def test_tempo_round_trips_through_ramps_and_steps(self):
        for pts in ([(0, 90, 0), (30, 110, 0)], [(0, 100, 1), (10, 140, 1), (20, 70, 1)], [(5, 120, 0), (25, 60, 0)]):
            t = M.Tempo(100.0, points=pts)
            for sec in (0.0, 3.3, 12.0, 24.9, 40.0):
                self.assertAlmostEqual(t.sec(t.qn(sec)), sec, places=6)
        self.assertTrue(M.Tempo(100.0, points=[(0, 90, 0), (30, 110, 0)]).ramps)
        self.assertFalse(M.Tempo(100.0, points=[(0, 90, 1), (30, 110, 1)]).ramps)
        self.assertFalse(M.Tempo(100.0).ramps)

    def test_guids_are_the_same_for_the_same_input(self):
        a = M.midi_item("", 0.0, [(0, 1, 60, 80, 0)], 4.0, M.Tempo(100.0), "x", "key", 1)[0]
        b = M.midi_item("", 0.0, [(0, 1, 60, 80, 0)], 4.0, M.Tempo(100.0), "x", "key", 1)[0]
        c = M.midi_item("", 0.0, [(0, 1, 60, 80, 0)], 4.0, M.Tempo(100.0), "x", "other", 1)[0]
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertRegex(M.det_guid("a"), r"^\{[0-9A-F]{8}(-[0-9A-F]{4}){3}-[0-9A-F]{12}\}$")


class InsertTest(Base):
    def test_new_tracks_leave_every_original_line_alone_in_either_line_ending(self):
        for crlf in (False, True):
            raw = self.rpp.read_bytes().decode()
            if crlf:
                raw = raw.replace("\n", "\r\n")
            root = rpp.parse(raw)
            before = rpp.dumps(root)
            tr = M.track_lines("  ", "x (hypnomix)", [M.midi_item("    ", 0.0, [(0, 1, 60, 80, 0)], 4.0, M.Tempo(100.0), "x", "k", 9)[0]], "k")
            M.insert_tracks(root, [tr])
            after = rpp.dumps(root)
            nl = "\r\n" if crlf else "\n"
            a, b = before.split(nl), after.split(nl)
            i = next(k for k in range(len(a)) if a[k] != b[k])
            self.assertEqual(b[:i] + b[i + len(tr):], a)
            self.assertEqual(rpp.dumps(rpp.parse(after)), after)       # the whole file round-trips
            self.assertIn(nl, after)
            if crlf:
                self.assertNotIn("\n", after.replace("\r\n", ""))


# ================================================================ the report
class ReportTest(Base):
    def test_report_first_writes_nothing_and_lists_what_it_would_write(self):
        before = self.snapshot(self.tmp, self.w["dir"] / "takes")
        text = self.run_land(self.w["runs"]["bass"], self.w["runs"]["cloud"], "--sheet", self.sheet, "--song", self.rpp)
        self.assertEqual(before, self.snapshot(self.tmp, self.w["dir"] / "takes"))
        self.assertIn("Report only: nothing was written", text)
        self.assertIn("bass take 1", text)
        self.assertIn("hypnomix land).rpp", text)
        self.assertRegex(text, r"bass \(hypnomix\)")
        self.assertRegex(text, r"cloud|granulate \(hypnomix\)")
        self.assertIn("import-notes.txt", text)
        self.assertEqual(self.new_sessions(".rpp"), [])

    def test_json_report_has_the_parts_and_writes_nothing(self):
        text = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", self.rpp, "--json")
        d = json.loads(text)
        self.assertTrue(d["report_only"])
        self.assertEqual(d["daw"], "reaper")
        self.assertEqual(d["parts"][0]["kind"], "mid")
        self.assertGreaterEqual(d["parts"][0]["bars"][0], 1)
        self.assertEqual(self.new_sessions(".rpp"), [])

    def test_seed_does_nothing_and_help_says_what_land_never_does(self):
        a = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", self.rpp)
        b = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", self.rpp)
        self.assertEqual(a, b)
        msg = self.refused(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", self.rpp, "--seed", "7")      # nothing is random
        self.assertIn("takes no --seed", msg)
        d = land.__doc__
        for w in ("NEW", "Never in place", "HAS NOT BEEN OPENED IN LIVE", "Report first", "byte for byte"):
            self.assertIn(w, d)
        self.assertEqual(P.check_tables(land.PARAMS, land.PRESETS), [])

    def test_the_text_names_no_product_artist_or_path(self):
        src = (ROOT / "hypnomix/create/land.py").read_text(encoding="utf-8") + (ROOT / "hypnomix/project/rpp_midi.py").read_text(encoding="utf-8") \
            + (ROOT / "hypnomix/app/wiki/articles/30-land.html").read_text(encoding="utf-8")
        self.assertNotRegex(src, r"/Users/|/private/|/tmp/")
        self.assertIsNone(F.names_in(src))                       # no paid product, brand, hardware or artist: fingerprints, see create_fixtures


# ================================================================ REAPER
class ReaperTest(Base):
    def land(self, *runs, extra=()):
        return self.run_land(*runs, "--sheet", self.sheet, "--song", self.rpp, "--out", self.out, *extra)

    def test_a_midi_part_and_an_audio_part_become_new_muted_tracks(self):
        orig = self.rpp.read_bytes()
        text = self.land(self.w["runs"]["bass"], self.w["runs"]["cloud"])
        self.assertEqual(self.rpp.read_bytes(), orig)                          # the song is never touched
        (new,) = self.new_sessions(".rpp")
        self.assertEqual(new.name, "fixture (hypnomix land).rpp")
        p = project.load(new)
        base = project.load(self.rpp)
        self.assertEqual(len(p.tracks), len(base.tracks) + 2)
        self.assertEqual([t.name for t in p.tracks[:len(base.tracks)]], [t.name for t in base.tracks])
        mid, aud = p.tracks[-2], p.tracks[-1]
        self.assertEqual((mid.name, aud.name), ("bass (hypnomix)", "granulate (hypnomix)"))
        self.assertTrue(mid.muted and aud.muted)
        self.assertEqual(p.tempo, base.tempo)
        self.assertEqual(mid.kind, "midi")
        self.assertIn("checked", text)

    def test_the_midi_notes_read_back_at_their_seconds_and_pitches(self):
        self.land(self.w["runs"]["bass"])
        (new,) = self.new_sessions(".rpp")
        p = project.load(new)
        t = p.tracks[-1]
        c = t.clips[0]
        notes = self.w["bass"].notes
        tm = self.w["tm"]
        bar0 = int(tm.bar_of(max(0.0, min(n.start_beat for n in notes)) + 1e-9)[0])
        self.assertAlmostEqual(c.start, float(tm.sec(tm.bar_beat(bar0))), places=6)
        got, end_qn, ppq = M.read_midi_source(c.native.chunk("SOURCE"))
        self.assertEqual(ppq, 960)
        want = sorted((n.pitch, n.vel) for n in smf.read_smf(self.w["runs"]["bass"] / "take-1.mid")[0][0].notes)
        self.assertEqual(sorted((g[2], g[3]) for g in got), want)
        tempo = M.Tempo.from_root(rpp.load(new))
        q0 = tempo.qn(c.start)
        one_tick = 60.0 / (tempo.bpm * 960)
        mine = sorted((tempo.sec(q0 + g[0]), g[2]) for g in got)
        exp = sorted((float(tm.sec(n.start_beat)), n.pitch) for n in smf.read_smf(self.w["runs"]["bass"] / "take-1.mid")[0][0].notes)
        self.assertEqual(len(mine), len(exp))
        for (ts, ps), (te, pe) in zip(mine, exp):
            self.assertEqual(ps, pe)
            self.assertLessEqual(abs(ts - te), one_tick + 1e-9)
        self.assertAlmostEqual(c.length, tempo.sec(q0 + end_qn) - c.start, places=6)
        bar1 = int(tm.bar_of(max(n.end for n in notes) - 1e-6)[0])
        self.assertAlmostEqual(c.start + c.length, float(tm.sec(tm.bar_beat(bar1 + 1))), delta=one_tick)

    def test_an_audio_part_goes_at_its_bar_with_its_file_beside_the_project(self):
        self.land(self.w["runs"]["cloud"], extra=("--take", "2"))
        (new,) = self.new_sessions(".rpp")
        p = project.load(new)
        c = p.tracks[-1].clips[0]
        tm = self.w["tm"]
        self.assertAlmostEqual(c.start, float(tm.sec(tm.bar_beat(5))), places=6)          # the granulate run's --bars 5-8
        self.assertAlmostEqual(c.length, 1.5, places=6)
        f = Path(c.takes[0].path)
        self.assertTrue(f.is_file())
        self.assertEqual(f.parent.name, "hypnomix parts")
        y, sr = sf.read(f)
        self.assertEqual(len(y), int(1.5 * 44100))
        self.assertTrue(np.allclose(y, self.w["stereo"] * 0.7, atol=1e-5))                 # take 2's audio

    def test_at_bar_moves_an_audio_part(self):
        self.land(self.w["runs"]["cloud"], extra=("--at-bar", "3"))
        p = project.load(self.new_sessions(".rpp")[0])
        tm = self.w["tm"]
        self.assertAlmostEqual(p.tracks[-1].clips[0].start, float(tm.sec(tm.bar_beat(3))), places=6)

    def test_with_the_new_tracks_taken_out_the_project_is_the_original(self):
        self.land(self.w["runs"]["bass"], self.w["runs"]["cloud"])
        (new,) = self.new_sessions(".rpp")
        a = self.rpp.read_bytes().decode().split("\n")
        b = new.read_bytes().decode().split("\n")
        i = next(k for k in range(len(a)) if a[k] != b[k])
        n = len(b) - len(a)
        self.assertEqual(b[:i] + b[i + n:], a)
        self.assertEqual(rpp.dumps(rpp.load(new)).encode(), new.read_bytes())               # byte for byte through rpp.py
        self.assertEqual([l for l in b if l.strip().startswith("TEMPO")], [l for l in a if l.strip().startswith("TEMPO")])

    def test_a_tempo_map_stays_and_notes_still_land_on_the_songs_seconds(self):
        w = world("ramp", tempo_ramp=(90.0, 110.0))
        d = self.tmp / "ramp"
        d.mkdir()
        for n in ("fixture.rpp", "sheet.json"):
            shutil.copy(w["song"] / n, d / n)
        text = self.run_land(w["runs"]["bass"], "--sheet", d / "sheet.json", "--song", d / "fixture.rpp", "--out", self.tmp / "o2")
        new = next(d.glob("*hypnomix land*.rpp"))
        a, b = rpp.load(d / "fixture.rpp"), rpp.load(new)
        self.assertEqual(list(a.chunk("TEMPOENVEX").text_lines()), list(b.chunk("TEMPOENVEX").text_lines()))
        c = project.load(new).tracks[-1].clips[0]
        tempo = M.Tempo.from_root(b)
        got, _e, _p = M.read_midi_source(c.native.chunk("SOURCE"))
        q0 = tempo.qn(c.start)
        tm = w["tm"]
        exp = sorted(float(tm.sec(n.start_beat)) for n in smf.read_smf(w["runs"]["bass"] / "take-1.mid")[0][0].notes)
        mine = sorted(tempo.sec(q0 + g[0]) for g in got)
        self.assertLess(max(abs(x - y) for x, y in zip(mine, exp)), 0.001)
        self.assertIn("straight-line", text)                                              # the unchecked ramp rule is said

    def test_tempo_points_count_whatever_the_envelopes_act_line_says(self):
        """Read back from REAPER 7.86: a tempo envelope with `ACT 0 -1` plays its points exactly like one without."""
        w = world("ramp", tempo_ramp=(90.0, 110.0))
        d = self.tmp / "byp"
        d.mkdir()
        for n in ("fixture.rpp", "sheet.json"):
            shutil.copy(w["song"] / n, d / n)
        raw = (d / "fixture.rpp").read_text(encoding="utf-8")
        # the two-point envelope REAPER 7.86 was read back with (the shared fixture follows the sheet's ramp in many small points)
        raw = re.sub(r"  <TEMPOENVEX\n.*?\n  >\n", "  <TEMPOENVEX\n    PT 0 90 0\n    PT 19.264 110 0\n  >\n", raw, flags=re.S)
        (d / "fixture.rpp").write_text(raw.replace("  <TEMPOENVEX\n", "  <TEMPOENVEX\n    ACT 0 -1\n"), encoding="utf-8")
        t = M.Tempo.from_root(rpp.load(d / "fixture.rpp"))
        self.assertFalse(t.bypassed)
        self.assertEqual(t.ignored_points, 0)
        self.assertTrue(t.ramps)
        for sec, qn in ((1.5, 2.269466362), (4.8, 7.399335548), (9.6, 15.197342193), (14.4, 23.394019934),
                        (19.2, 31.989368771)):                                        # REAPER's own TimeMap2_timeToQN
            self.assertAlmostEqual(t.qn(sec), qn, places=6)
        (d / "fixture.rpp").write_text(raw.replace("  <TEMPOENVEX\n", "  <TEMPOENVEX\n    ACT 1 -1\n"), encoding="utf-8")
        t = M.Tempo.from_root(rpp.load(d / "fixture.rpp"))                            # switched on: the points count
        self.assertFalse(t.bypassed)
        self.assertGreater(t.qn(10.0), 10.0 * 90.0 / 60.0)
        self.assertTrue(t.ramps)
        (d / "fixture.rpp").write_text(raw.replace("  <TEMPOENVEX\n", "  <TEMPOENVEX\n    ACT 0 -1\n"), encoding="utf-8")
        text = self.run_land(w["runs"]["bass"], "--sheet", d / "sheet.json", "--song", d / "fixture.rpp", "--out", self.tmp / "o3")
        self.assertNotIn("tempo envelope is switched off", text)
        self.assertIn("straight-line", text)                                              # the ramp is used, as REAPER uses it
        new = next(d.glob("*hypnomix land*.rpp"))
        self.assertEqual(rpp.dumps(rpp.load(new)).encode(), new.read_bytes())
        c = project.load(new).tracks[-1].clips[0]
        got, _e, _p = M.read_midi_source(c.native.chunk("SOURCE"))
        t = M.Tempo.from_root(rpp.load(new))
        q0 = t.qn(c.start)
        tm = w["tm"]
        exp = sorted(float(tm.sec(n.start_beat)) for n in smf.read_smf(w["runs"]["bass"] / "take-1.mid")[0][0].notes)
        # the notes follow the song's bars; with the 90 BPM line they are placed by quarter notes of that constant tempo
        mine = sorted(t.sec(q0 + g[0]) for g in got)
        self.assertLess(max(abs(x - y) for x, y in zip(mine, exp)), 0.001)

    def test_a_project_saved_with_windows_line_ends_keeps_them(self):
        raw = self.rpp.read_bytes().replace(b"\n", b"\r\n")
        self.rpp.write_bytes(raw)
        self.land(self.w["runs"]["bass"], self.w["runs"]["cloud"])
        (new,) = self.new_sessions(".rpp")
        data = new.read_bytes()
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))                       # every line end is still CRLF
        self.assertEqual(rpp.dumps(rpp.load(new)).encode(), data)
        a, b = raw.split(b"\r\n"), data.split(b"\r\n")
        i = next(k for k in range(len(a)) if a[k] != b[k])
        self.assertEqual(b[:i] + b[i + len(b) - len(a):], a)

    def test_two_runs_never_write_over_each_other_and_the_text_is_the_same(self):
        self.land(self.w["runs"]["bass"])
        self.land(self.w["runs"]["bass"])
        a, b = sorted(self.new_sessions(".rpp"))
        self.assertEqual(a.name, "fixture (hypnomix land) 2.rpp")
        self.assertEqual(rpp.dumps(rpp.load(a)), rpp.dumps(rpp.load(b)))                  # same input, same bytes
        self.assertEqual(len(list((self.out).glob("land-*"))), 2)

    def test_audio_copies_never_overwrite_an_earlier_copy(self):
        self.land(self.w["runs"]["cloud"])
        parts = self.proj / "hypnomix parts"
        first = {p.name: p.read_bytes() for p in parts.iterdir()}
        self.land(self.w["runs"]["cloud"])
        self.assertEqual(len(list(parts.iterdir())), 2)
        for n, data in first.items():
            self.assertEqual((parts / n).read_bytes(), data)

    def test_without_a_sheet_the_projects_own_tempo_places_the_part(self):
        text = self.run_land(self.w["runs"]["bass"], "--song", self.rpp, "--out", self.out)
        self.assertIn("(hypnomix land).rpp", text)
        p = project.load(self.new_sessions(".rpp")[0])
        self.assertEqual(p.tracks[-1].kind, "midi")
        tm = self.w["tm"]
        first = min(n.start_beat for n in self.w["bass"].notes)
        self.assertAlmostEqual(p.tracks[-1].clips[0].start, float(tm.sec(tm.bar_beat(int(tm.bar_of(first + 1e-9)[0])))), places=6)
        self.assertIn("bars and tempo are read from fixture.rpp", text)
        self.assertNotIn("steady tempo", text)                    # the project's tempo map is followed now, not ignored

    def test_the_song_named_by_the_sheet_is_used_when_song_is_left_out(self):
        text = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet)
        self.assertIn("named by the lead sheet", text)
        self.assertIn("(hypnomix land).rpp", text)

    def test_a_part_with_no_midi_notes_in_its_sketch_is_not_landed_as_audio_unless_asked(self):
        a = self.land(self.w["runs"]["drums"])
        p = project.load(self.new_sessions(".rpp")[0])
        self.assertEqual(len(p.tracks[-1:]), 1)
        self.assertEqual(sum(1 for t in p.tracks if "(hypnomix)" in t.name), 1)
        self.assertIn("sketch audio is not landed", a)
        self.land(self.w["runs"]["drums"], extra=("--sketch",))
        p2 = project.load(self.proj / "fixture (hypnomix land) 2.rpp")
        self.assertEqual(sum(1 for t in p2.tracks if "(hypnomix)" in t.name), 2)

    def test_a_take_with_notes_and_audio_gets_two_tracks_told_apart(self):
        self.land(self.w["runs"]["both"])
        names = [t.name for t in project.load(self.new_sessions(".rpp")[0]).tracks if "(hypnomix)" in t.name]
        self.assertEqual(len(names), 2)
        self.assertEqual(len(set(names)), 2)
        self.assertTrue(any("notes" in n for n in names))

    def test_names_do_not_clash_with_the_songs_own_tracks(self):
        self.land(self.w["runs"]["bass"])
        first = self.new_sessions(".rpp")[0]
        # land again onto the project that already has 'bass (hypnomix)'
        run2 = self.tmp / "o2"
        self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", first, "--out", run2)
        newest = [p for p in self.proj.glob("*.rpp") if p.name.startswith("fixture (hypnomix land) (hypnomix land)")]
        self.assertEqual(len(newest), 1)
        names = [t.name for t in project.load(newest[0]).tracks if "(hypnomix)" in t.name]
        self.assertEqual(len(names), len(set(names)))

    def test_files_only_writes_no_session(self):
        text = self.land(self.w["runs"]["bass"], extra=("--to", "files"))
        self.assertEqual(self.new_sessions(".rpp"), [])
        self.assertIn("not written", text)
        self.assertTrue(list((self.out / "land-1").glob("*.mid")))

    def test_a_clash_with_an_existing_session_name_takes_the_next_free_name(self):
        (self.proj / "fixture (hypnomix land).rpp").write_text("keep me", encoding="utf-8")
        self.land(self.w["runs"]["bass"])
        self.assertEqual((self.proj / "fixture (hypnomix land).rpp").read_text(encoding="utf-8"), "keep me")
        self.assertTrue((self.proj / "fixture (hypnomix land) 2.rpp").is_file())


# ================================================================ the files
class FilesTest(Base):
    def test_files_are_named_for_import_with_provenance_and_an_import_page(self):
        self.run_land(self.w["runs"]["bass"], self.w["runs"]["cloud"], "--sheet", self.sheet, "--out", self.out, "--to", "files")
        f = self.out / "land-1"
        names = sorted(p.name for p in f.iterdir() if not p.name.endswith(".prov.json"))
        self.assertIn("import-notes.txt", names)
        self.assertIn("manifest.json", names)
        mid = [n for n in names if n.endswith(".mid")]
        wav = [n for n in names if n.endswith(".wav")]
        self.assertEqual(len(mid), 1)
        self.assertRegex(mid[0], r"^bass take 1 bars \d+-\d+\.mid$")
        self.assertRegex(wav[0], r"from bar 5\.wav$")
        self.assertEqual(sorted(smf.read_smf(f / mid[0])[0][0].notes, key=lambda n: (n.start_beat, n.pitch)),
                         sorted(smf.read_smf(self.w["runs"]["bass"] / "take-1.mid")[0][0].notes, key=lambda n: (n.start_beat, n.pitch)))
        prov = json.loads((f / (mid[0] + ".prov.json")).read_text(encoding="utf-8"))
        self.assertEqual(prov["landed_from"]["tool"], "part")
        self.assertEqual(prov["landed_from"]["source_provenance"]["command"], "hypnomix part")
        self.assertEqual(prov["made_by"], "made by rule, no AI model")
        page = (f / "import-notes.txt").read_text(encoding="utf-8")
        self.assertIn("bar 5", page)
        self.assertIn("HypnoDAW", page)
        self.assertEqual(sf.read(f / wav[0])[0].shape, self.w["stereo"].shape)

    def test_an_ardour_session_writes_a_new_snapshot_with_midi_and_audio_tracks(self):
        import test_ardour
        from hypnomix import project as PJ
        d = self.tmp / "ard"
        d.mkdir()
        snap = d / "Song.ardour"
        snap.write_text(test_ardour.SESSION, encoding="utf-8")
        orig_bytes = snap.read_bytes()

        # Report-first writes nothing to the session folder
        report_txt = self.run_land(self.w["runs"]["bass"], self.w["runs"]["cloud"], "--sheet", self.sheet, "--song", snap)
        self.assertIn("HypnoDAW", report_txt)
        self.assertEqual(list(d.glob("*hypnomix*")), [])

        # --out writes a new switched-off snapshot beside Song.ardour with MIDI + audio interchange files
        text = self.run_land(self.w["runs"]["bass"], self.w["runs"]["cloud"], "--sheet", self.sheet, "--song", snap, "--out", self.out)
        self.assertIn("HypnoDAW: Song (hypnomix land).ardour", text)
        self.assertIn("read back from the file", text)
        new_snap = d / "Song (hypnomix land).ardour"
        self.assertTrue(new_snap.is_file())
        self.assertEqual(snap.read_bytes(), orig_bytes)
        self.assertTrue((self.out / "land-1" / "import-notes.txt").is_file())

        p = PJ.load(new_snap)
        landed = [t for t in p.tracks if "(hypnomix)" in t.name]
        self.assertEqual(len(landed), 2)
        self.assertTrue(all(t.muted for t in landed))
        self.assertEqual({t.kind for t in landed}, {"midi", "audio"})

        # --to files still opts out of writing a snapshot
        text_files = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--song", snap, "--out", self.out, "--to", "files")
        self.assertIn("Session: not written (--to files).", text_files)

    def test_no_song_and_no_sheet_still_makes_the_files(self):
        text = self.run_land(self.w["runs"]["bass"], "--out", self.out)
        self.assertIn("no lead sheet and no song", text)
        self.assertTrue(list((self.out / "land-1").glob("*.mid")))

    def test_a_loose_file_and_a_folder_with_no_manifest(self):
        mid = self.w["runs"]["bass"] / "take-2.mid"
        self.run_land(mid, "--sheet", self.sheet, "--out", self.out)
        loose = self.tmp / "loose"
        loose.mkdir()
        shutil.copy(mid, loose / "riff.mid")
        text = self.run_land(loose, "--sheet", self.sheet)
        self.assertIn("no manifest.json", text)

    def test_role_names_the_parts_in_order(self):
        text = self.run_land(self.w["runs"]["bass"], self.w["runs"]["cloud"], "--role", "low end,air", "--sheet", self.sheet, "--song", self.rpp)
        self.assertIn("low end (hypnomix)", text)
        self.assertIn("air (hypnomix)", text)

    def test_the_kept_take_is_landed_and_take_picks_others(self):
        O.mark_kept(self.w["runs"]["bass"], [2])
        try:
            text = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet)
            self.assertIn("take 2 of part", text)
            both = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--take", "all")
            self.assertIn("take 1 of part", both)
            self.assertIn("take 2 of part", both)
        finally:
            O.mark_kept(self.w["runs"]["bass"], [2], kept=False)


# ================================================================ Live
class LiveTest(Base):
    def land(self, *runs, extra=(), als=None):
        return self.run_land(*runs, "--sheet", self.sheet, "--song", als or self.als, "--out", self.out, *extra)

    def root_of(self, path):
        return live_check.load_root(path)[0]

    def test_audio_goes_on_a_new_switched_off_plain_track_and_the_set_passes_its_check(self):
        orig = self.als.read_bytes()
        text = self.land(self.w["runs"]["cloud"], extra=("--take", "1"))
        self.assertEqual(self.als.read_bytes(), orig)
        (new,) = self.new_sessions(".als")
        err, warn, facts = live_check.check(new, against=self.als, added=["granulate (hypnomix)"])
        self.assertEqual(err, [])
        err2, _w, _f = live_check.check(new)                                           # what `hypnomix check NEW.als` runs
        self.assertEqual(err2, [])
        r = self.root_of(new)
        tracks = list(r.find(".//Tracks"))
        self.assertEqual(len(tracks), len(list(self.root_of(self.als).find(".//Tracks"))) + 1)
        t = tracks[-1]
        self.assertEqual(t.find("./Name/EffectiveName").get("Value"), "granulate (hypnomix)")
        self.assertEqual(t.find("./DeviceChain/Mixer/Speaker/Manual").get("Value"), "false")
        self.assertEqual(list(t.find("./DeviceChain/DeviceChain/Devices")), [])
        clip = t.find("./DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events/AudioClip")
        tm = self.w["tm"]
        self.assertAlmostEqual(float(clip.find("./CurrentStart").get("Value")), tm.bar_beat(5), places=6)
        self.assertAlmostEqual(float(clip.find("./CurrentEnd").get("Value")) - tm.bar_beat(5), 1.5 * 100.0 / 60.0, places=5)
        rel = clip.find("./SampleRef/FileRef/RelativePath").get("Value")
        self.assertEqual(rel.split("/")[:2], ["Samples", "Imported"])
        self.assertTrue((self.proj / rel).is_file())
        self.assertIn("HAS NOT BEEN OPENED IN LIVE", text)
        self.assertIn("passed", text)

    def test_midi_goes_on_a_clone_of_a_midi_track_with_a_new_clip(self):
        text = self.land(self.w["runs"]["bass"])
        (new,) = self.new_sessions(".als")
        self.assertEqual(live_check.check(new, against=self.als, added=["bass (hypnomix)"])[0], [])
        r = self.root_of(new)
        tracks = list(r.find(".//Tracks"))
        t = tracks[-1]
        self.assertEqual(t.tag, "MidiTrack")
        self.assertEqual(t.find("./Name/EffectiveName").get("Value"), "bass (hypnomix)")
        self.assertEqual(t.find("./DeviceChain/Mixer/Speaker/Manual").get("Value"), "false")
        self.assertEqual(len(list(t.find("./DeviceChain/DeviceChain/Devices"))), 1)          # the instrument came with the clone
        clips = t.findall("./DeviceChain/MainSequencer/ClipTimeable/ArrangerAutomation/Events/MidiClip")
        self.assertEqual(len(clips), 1)
        c = clips[0]
        self.assertEqual(c.find("./Loop/LoopOn").get("Value"), "false")
        got = []
        for kt in c.findall(".//KeyTracks/KeyTrack"):
            for ev in kt.findall("./Notes/MidiNoteEvent"):
                got.append((float(ev.get("Time")), float(ev.get("Duration")), int(kt.find("./MidiKey").get("Value")), int(float(ev.get("Velocity")))))
        want = smf.read_smf(self.w["runs"]["bass"] / "take-1.mid")[0][0].notes
        self.assertEqual(len(got), len(want))
        self.assertEqual(sorted((g[2], g[3]) for g in got), sorted((n.pitch, n.vel) for n in want))
        start = float(c.find("./CurrentStart").get("Value"))
        for g, n in zip(sorted(got), sorted(want, key=lambda n: (n.start_beat, n.pitch))):
            self.assertAlmostEqual(start + g[0], n.start_beat, places=5)
        ids = [ev.get("NoteId") for ev in c.iter("MidiNoteEvent")]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(c.find("./Notes/NoteIdGenerator/NextId").get("Value"), str(len(ids) + 1))
        self.assertIn("a copy of the MIDI track 'Keys'", text)
        # the old track's clip is untouched
        old = [x for x in tracks if x.find("./Name/EffectiveName").get("Value") == "Keys"][0]
        self.assertEqual(len(list(old.iter("MidiNoteEvent"))), 1)

    def test_two_midi_parts_each_copy_the_sets_own_track_not_each_other(self):
        text = self.land(self.w["runs"]["bass"], self.w["runs"]["drums"])
        (new,) = self.new_sessions(".als")
        self.assertEqual(live_check.check(new, against=self.als, added=["bass (hypnomix)", "kick (hypnomix)"])[0], [])
        r = self.root_of(new)
        names = [t.find("./Name/EffectiveName").get("Value") for t in r.find(".//Tracks")]
        self.assertEqual(names[-2:], ["bass (hypnomix)", "kick (hypnomix)"])
        ids = [t.get("Id") for t in r.find(".//Tracks")]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("a copy of the MIDI track 'Keys'", text)
        self.assertIn("a copy of the MIDI track 'Kit'", text)

    def test_a_clip_land_does_not_understand_is_left_out_with_a_sentence_and_the_set_is_untouched(self):
        odd = self.proj / "odd.als"
        text = gzip.open(self.als).read().decode().replace("KeyTracks>", "Odd>")
        with gzip.open(odd, "wb") as fh:
            fh.write(text.encode())
        out = self.land(self.w["runs"]["bass"], self.w["runs"]["cloud"], extra=("--take", "1"), als=odd)
        self.assertIn("structure land does not know", out)
        r = self.root_of(self.new_sessions(".als")[0])
        base = self.root_of(odd)
        self.assertEqual(len(list(r.find(".//Tracks"))), len(list(base.find(".//Tracks"))) + 1)        # only the audio part came in

    def test_a_drum_part_prefers_the_drum_rack_track(self):
        self.land(self.w["runs"]["drums"])
        r = self.root_of(self.new_sessions(".als")[0])
        t = list(r.find(".//Tracks"))[-1]
        self.assertTrue(any(d.tag == "DrumGroupDevice" for d in t.iter()))

    def test_a_set_with_no_midi_track_gets_the_file_and_one_sentence(self):
        text = self.land(self.w["runs"]["bass"], self.w["runs"]["cloud"], als=self.proj / "plain.als", extra=("--take", "1"))
        self.assertIn("the set has no MIDI track", text)
        self.assertIn("drag 'bass take 1", text)
        r = self.root_of(self.new_sessions(".als")[0])
        self.assertEqual([t.tag for t in r.find(".//Tracks")][-1], "AudioTrack")                # only the audio part was placed
        self.assertTrue(list((self.out / "land-1").glob("bass take 1*.mid")))

    def test_nothing_placeable_writes_no_set(self):
        text = self.land(self.w["runs"]["bass"], als=self.proj / "plain.als")
        self.assertEqual(self.new_sessions(".als"), [])
        self.assertIn("nothing could be placed", text)

    def test_a_newer_live_is_refused_before_anything_is_written(self):
        newer = self.proj / "newer.als"
        text = gzip.open(self.als).read().decode().replace('Creator="hypnomix fixture"', 'Creator="Ableton Live 14.0"')
        with gzip.open(newer, "wb") as fh:
            fh.write(text.encode())
        msg = self.refused(self.w["runs"]["cloud"], "--sheet", self.sheet, "--song", newer, "--out", self.out)
        self.assertIn("tested", msg)
        self.assertEqual(self.new_sessions(".als"), [])
        self.assertFalse((self.proj / "Samples").exists())
        self.assertFalse(self.out.exists() and any(self.out.rglob("*.wav")))

    def test_the_report_alone_does_not_write_the_set_or_copy_audio(self):
        before = self.snapshot(self.proj)
        text = self.run_land(self.w["runs"]["cloud"], "--sheet", self.sheet, "--song", self.als)
        self.assertEqual(before, self.snapshot(self.proj))
        self.assertIn("when it is written", text)

    def test_the_set_text_is_the_same_for_the_same_input(self):
        self.land(self.w["runs"]["bass"], self.w["runs"]["cloud"], extra=("--take", "1"))
        self.land(self.w["runs"]["bass"], self.w["runs"]["cloud"], extra=("--take", "1"))
        a, b = self.new_sessions(".als")
        ra, rb = self.root_of(a), self.root_of(b)
        import xml.etree.ElementTree as ET
        sa, sb = ET.tostring(ra), ET.tostring(rb)
        # the copies of the audio are named differently the second time (never over a file): only those names differ
        sa = re.sub(rb"granulate take 1 from bar 5( \d+)?\.wav", b"X.wav", sa)
        sb = re.sub(rb"granulate take 1 from bar 5( \d+)?\.wav", b"X.wav", sb)
        sa = re.sub(rb'LastModDate Value="\d+"', b"", sa)
        sb = re.sub(rb'LastModDate Value="\d+"', b"", sb)
        self.assertEqual(sa, sb)


# ================================================================ errors
class ErrorsTest(Base):
    def test_one_plain_sentence_for_what_a_person_can_fix(self):
        runs = self.w["runs"]
        self.assertIn("can't find", self.refused(self.tmp / "nope"))
        self.assertIn("no take 9", self.refused(runs["bass"], "--take", "9"))
        self.assertIn("write take numbers", self.refused(runs["bass"], "--take", "x"))
        self.assertIn("--to live needs --song", self.refused(runs["bass"], "--to", "live"))
        self.assertIn("--to reaper needs --song", self.refused(runs["bass"], "--to", "reaper", "--song", self.als))
        self.assertIn("takes no --lock", self.refused(runs["bass"], "--lock", "2"))
        self.assertIn("names 3 parts", self.refused(runs["bass"], "--role", "a,b,c"))
        self.assertIn("can't find the song", self.refused(runs["bass"], "--song", self.tmp / "nosong.rpp"))

    def test_hear_and_land_run_folders_are_not_parts(self):
        self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--out", self.out)
        self.assertIn("not by a tool that makes parts", self.refused(self.out / "land-1"))
        self.assertIn("only hear's and land's", self.refused(self.out))

    def test_a_folder_of_several_tools_asks_which(self):
        self.assertIn("more than one tool", self.refused(self.w["dir"] / "takes"))

    def test_a_song_that_cannot_be_read(self):
        bad = self.tmp / "bad.als"
        bad.write_bytes(b"not a set")
        self.assertIn("can't read 'bad.als' as a Live set", self.refused(self.w["runs"]["bass"], "--song", bad, "--sheet", self.sheet))
        badr = self.tmp / "bad.rpp"
        badr.write_text("nothing here", encoding="utf-8")
        self.assertIn("can't read 'bad.rpp'", self.refused(self.w["runs"]["bass"], "--song", badr, "--sheet", self.sheet))

    def test_an_empty_midi_file_and_a_broken_one(self):
        smf.write_smf(self.tmp / "empty.mid", [Part("x", "bass", [])], self.w["tm"])
        self.assertIn("holds no notes", self.refused(self.tmp / "empty.mid"))
        (self.tmp / "broken.mid").write_bytes(b"MThd\x00\x00\x00\x06\x00\x01")
        self.assertIn("not a MIDI file", self.refused(self.tmp / "broken.mid"))

    def test_at_bar_without_bars_needs_a_song_or_a_sheet(self):
        self.assertIn("needs the song's bars", self.refused(self.w["runs"]["cloud"], "--at-bar", "3"))

    def test_at_bar_past_the_end_of_the_song_is_refused(self):
        msg = self.refused(self.w["runs"]["cloud"], "--sheet", self.sheet, "--at-bar", "99")
        self.assertIn("bar 99 is past the end of the song, which has 8 bars", msg)
        self.assertIn("past the end", self.refused(self.w["runs"]["cloud"], "--sheet", self.sheet, "--song", self.rpp, "--at-bar", "9"))
        text = self.run_land(self.w["runs"]["cloud"], "--sheet", self.sheet, "--at-bar", "8")        # the last bar is fine
        self.assertIn("bar 8", text)

    def test_a_run_made_for_bars_past_the_song_is_refused_with_its_own_words(self):
        w = world("short", bars=4)
        msg = self.refused(w["runs"]["cloud"], "--sheet", w["sheet"])
        self.assertIn("past the end of the song, which has 4 bars", msg)
        self.assertIn("--bars of that granulate run", msg)

    def test_at_bar_with_only_midi_parts_says_it_did_nothing(self):
        text = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--at-bar", "3")
        self.assertIn("--at-bar 3 was not used", text)
        text = self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet)
        self.assertNotIn("--at-bar", text)

    def test_a_silent_audio_file_is_landed_with_a_note(self):
        quiet = self.tmp / "silence.wav"
        sf.write(str(quiet), np.zeros((44100 * 2, 2), dtype="float32"), 44100, subtype="PCM_24")
        text = self.run_land(quiet, "--sheet", self.sheet)
        self.assertIn("silence.wav is silent", text)
        self.assertIn("zero", text)
        faint = self.tmp / "faint.wav"
        sf.write(str(faint), np.full((44100, 1), 1e-6, dtype="float32"), 44100, subtype="FLOAT")
        self.assertIn("faint.wav is silent", self.run_land(faint, "--sheet", self.sheet))
        loud = self.tmp / "tone.wav"
        sf.write(str(loud), self.w["stereo"], 44100, subtype="PCM_24")
        self.assertNotIn("is silent", self.run_land(loud, "--sheet", self.sheet))
        landed = self.run_land(quiet, "--sheet", self.sheet, "--out", self.out)
        self.assertTrue(list((self.out / "land-1").glob("silence*.wav")))                      # it is still copied, as it is

    def test_the_song_must_be_something_hypnomix_knows(self):
        (self.tmp / "x.txt").write_text("hi", encoding="utf-8")
        self.assertIn("not a Live set", self.refused(self.w["runs"]["bass"], "--song", self.tmp / "x.txt"))

    def test_an_existing_output_is_never_replaced(self):
        self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--out", self.out)
        first = {p: p.read_bytes() for p in (self.out / "land-1").iterdir()}
        self.run_land(self.w["runs"]["bass"], "--sheet", self.sheet, "--out", self.out)
        self.assertTrue((self.out / "land-2").is_dir())
        for p, b in first.items():
            self.assertEqual(p.read_bytes(), b)


# ================================================================ the wiki and the command
class DocsTest(unittest.TestCase):
    def test_the_command_is_registered_and_has_an_article(self):
        from hypnomix import cli
        names = [c[0] for g in cli.GROUPS for c in g[1]]
        self.assertIn("land", names)
        art = (ROOT / "hypnomix/app/wiki/articles/30-land.html").read_text(encoding="utf-8")
        self.assertIn("<code>land</code>", art)
        self.assertRegex(art, r"group: Workshop")
        self.assertIn("has not been opened in Live", art)

    def test_the_help_and_the_article_say_not_to_check_against_the_original(self):
        art = (ROOT / "hypnomix/app/wiki/articles/30-land.html").read_text(encoding="utf-8")
        self.assertIn("leave out <code>--against</code>", art)
        self.assertIn("do NOT add --against ORIGINAL.als", land.__doc__)
        self.assertIn("tempo points always count", land.__doc__)


if __name__ == "__main__":
    unittest.main()
