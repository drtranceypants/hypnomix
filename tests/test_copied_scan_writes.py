"""Tests for copied/moved scan write-path safety, media-path repointing, app Apply, and REAPER/Studio A/B progress."""
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _rpp_files(root):
    from hypnomix.project import rpp as RPP
    out = []

    def walk(chunk):
        for c in chunk.children:
            if isinstance(c, RPP.Chunk):
                walk(c)
            elif isinstance(c, RPP.Line) and c.key == "FILE" and chunk.name == "SOURCE" and len(c.tokens) > 1:
                out.append(str(c.tokens[1]))

    walk(root)
    return out


def _minimal_rpp(audio_rel="audio/vox.wav"):
    return (
        "<REAPER_PROJECT 0.1 \"7.0\" 1700000000\n"
        "  TEMPO 120 4 4\n"
        "  <TRACK {11111111-1111-1111-1111-111111111111}\n"
        "    NAME \"Lead Vox\"\n"
        "    VOLPAN 1 0 -1 -1 1\n"
        "    MUTESOLO 0 0 0\n"
        "    <ITEM\n"
        "      POSITION 0\n"
        "      LENGTH 4\n"
        "      FADEIN 1 0 0 1 0 0 0\n"
        "      FADEOUT 1 0 0 1 0 0 0\n"
        "      IGUID {22222222-2222-2222-2222-222222222222}\n"
        "      NAME \"vox.wav\"\n"
        "      VOLPAN 1 0 1 -1\n"
        "      SOFFS 0\n"
        "      PLAYRATE 1 1 0 -1 0 0.0025\n"
        "      CHANMODE 0\n"
        "      GUID {33333333-3333-3333-3333-333333333333}\n"
        "      <SOURCE WAVE\n"
        f"        FILE \"{audio_rel}\"\n"
        "      >\n"
        "    >\n"
        "  >\n"
        ">\n"
    )


def _minimal_ardour(name="Song"):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Session version="7003" name="{name}" sample-rate="48000" id-counter="100">\n'
        '  <TempoMap>\n'
        '    <Tempos><Tempo sclock="0" npm="120" note-type="4" clamped="0" end-npm="120" active="1" locked-to-meter="0"/></Tempos>\n'
        '    <Meters><Meter sclock="0" bpb="4" note-type="4"/></Meters>\n'
        '  </TempoMap>\n'
        '  <Sources/>\n'
        '  <Regions/>\n'
        '  <Playlists>\n'
        '    <Playlist id="10" name="Lead Vox.1" type="audio" orig-track-id="5"/>\n'
        '  </Playlists>\n'
        '  <Routes>\n'
        '    <Route id="5" name="Lead Vox" default-type="audio" audio-playlist="10">\n'
        '      <PresentationInfo order="0" flags="AudioTrack,OrderSet"/>\n'
        '      <Controllable name="gaincontrol" id="6" flags="GainLike" value="1"/>\n'
        '      <MuteMaster mute-point="PostFader,Listen,Main" muted="0"/>\n'
        '      <Pannable><Controllable name="pan-azimuth" id="7" flags="" value="0.5"/></Pannable>\n'
        '      <Processor id="8" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" id="9" flags="GainLike" value="1"/></Processor>\n'
        '    </Route>\n'
        '  </Routes>\n'
        '</Session>\n'
    )


def _make_rpp_scan(tmp: Path, copied=True):
    proj_dir = tmp / "song_proj"
    (proj_dir / "audio").mkdir(parents=True)
    audio = proj_dir / "audio" / "vox.wav"
    audio.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x80\xbb\x00\x00\x00\x77\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00")
    rpp_file = proj_dir / "Song.rpp"
    rpp_file.write_text(_minimal_rpp("audio/vox.wav"), encoding="utf-8")

    sd = tmp / "scan" / "copied_scan"
    sd.mkdir(parents=True)
    scan_json = {
        "set": str(rpp_file),
        "scan_dir": str((tmp / "original_scan_location").resolve()) if copied else str(sd.resolve()),
    }
    (sd / "scan.json").write_text(json.dumps(scan_json), encoding="utf-8")
    findings = {
        "set": str(rpp_file),
        "findings": [
            {
                "n": 1,
                "id": "F1",
                "tool": "clips",
                "kind": "click",
                "severity": "medium",
                "track": "Lead Vox",
                "where": "bar 1 (0.0 s)",
                "problem": "click at clip start",
                "fix": "add 10 ms fade-in",
                "applies": "set",
                "edit": {"op": "dip", "t0": 0.5, "t1": 0.7, "db": 3.0},
            },
            {
                "n": 2,
                "id": "F2",
                "tool": "clips",
                "kind": "click",
                "severity": "low",
                "track": "Lead Vox",
                "where": "bar 3 (4.0 s)",
                "problem": "click at clip end",
                "fix": "dip spike",
                "applies": "set",
                "edit": {"op": "dip", "t0": 1.5, "t1": 1.7, "db": 3.0},
            },
            {
                "n": 3,
                "id": "M1",
                "tool": "manual",
                "kind": "plosive",
                "severity": "medium",
                "track": "Lead Vox",
                "where": "bar 2 (2.0 s)",
                "problem": "vocal plosive thump",
                "fix": "dip low end",
                "applies": "manual",
            },
        ],
    }
    (sd / "findings.json").write_text(json.dumps(findings), encoding="utf-8")
    (sd / "decisions.json").write_text(json.dumps({"F1": {"decision": "approve"}, "M1": {"decision": "approve"}}), encoding="utf-8")
    return proj_dir, rpp_file, audio, sd


class CopiedScanWritePathsTests(unittest.TestCase):
    def test_fix_cli_copied_reaper_scan_relative_and_absolute_out(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            proj_dir, rpp_file, audio, sd = _make_rpp_scan(tmp, copied=True)
            before = set(p.name for p in proj_dir.iterdir())

            # 1) Relative --out writes into sd/fixed/ and repoints relative FILE paths
            r = subprocess.run(
                [sys.executable, "-m", "hypnomix.cli", "fix", str(sd), "--approved",
                 "--out", "Song (fixed).rpp", "--stale-ok", "--no-verify"],
                capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
            )
            self.assertEqual(r.returncode, 0, msg=r.stdout + "\n" + r.stderr)
            out_rpp = sd / "fixed" / "Song (fixed).rpp"
            self.assertTrue(out_rpp.exists())
            self.assertEqual(set(p.name for p in proj_dir.iterdir()), before)

            # Verify relative media path in redirected .rpp resolves to original audio
            from hypnomix.project import rpp as RPP
            files = _rpp_files(RPP.load(out_rpp))
            self.assertTrue(files)
            self.assertEqual((out_rpp.parent / files[0]).resolve(), audio.resolve())

            # 2) Absolute --out pointing beside original is refused, nothing lands beside original
            r2 = subprocess.run(
                [sys.executable, "-m", "hypnomix.cli", "fix", str(sd), "--approved",
                 "--out", str(proj_dir / "Song (bad).rpp"), "--stale-ok", "--no-verify"],
                capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
            )
            self.assertNotEqual(r2.returncode, 0)
            self.assertEqual(set(p.name for p in proj_dir.iterdir()), before)

    def test_app_start_fix_on_copied_reaper_scan_succeeds_and_stays_in_scan_folder(self):
        from hypnomix.app import server as S
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            proj_dir, rpp_file, audio, sd = _make_rpp_scan(tmp, copied=True)
            before = set(p.name for p in proj_dir.iterdir())

            old_work = S.work
            try:
                S.work = lambda: tmp
                payload = S.review_payload(sd)
                self.assertEqual(payload["suggested_out"], "Song (fixed).rpp")

                res = S.start_fix({"dir": str(sd), "stale_ok": True})
                expected_out = sd / "fixed" / "Song (fixed).rpp"
                self.assertEqual(Path(res["out"]).resolve(), expected_out.resolve())

                # Wait for background job to finish
                deadline = time.time() + 30
                while S.JOB["status"] == "running" and time.time() < deadline:
                    time.sleep(0.1)
                self.assertEqual(S.JOB["status"], "done", msg="\n".join(S.JOB["log"]))
                self.assertTrue(expected_out.exists())
                self.assertEqual(set(p.name for p in proj_dir.iterdir()), before)
            finally:
                S.work = old_work

    def test_handoff_reaper_copied_scan_redirects_and_repoints_media(self):
        from hypnomix.workflow import handoff as H
        from hypnomix.project import rpp as RPP
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            proj_dir, rpp_file, audio, sd = _make_rpp_scan(tmp, copied=True)
            before = set(p.name for p in proj_dir.iterdir())

            res = H.handoff(sd)
            self.assertEqual(set(p.name for p in proj_dir.iterdir()), before)
            rpp_out = next((Path(p) for p in res["files"] if Path(p).suffix.lower() == ".rpp"), None)
            self.assertIsNotNone(rpp_out)
            self.assertEqual(rpp_out.parent.resolve(), (sd / "handoff").resolve())

            files = _rpp_files(RPP.load(rpp_out))
            self.assertTrue(files)
            self.assertEqual((rpp_out.parent / files[0]).resolve(), audio.resolve())

    def test_abset_reaper_copied_scan_redirects_repoints_and_reports_progress(self):
        from hypnomix.workflow import abset as AB
        from hypnomix.project import rpp as RPP
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            proj_dir, rpp_file, audio, sd = _make_rpp_scan(tmp, copied=True)
            before = set(p.name for p in proj_dir.iterdir())

            buf = io.StringIO()
            with redirect_stdout(buf):
                out, spec = AB.build(sd)
            output = buf.getvalue()
            self.assertEqual(set(p.name for p in proj_dir.iterdir()), before)
            self.assertEqual(out.parent.resolve(), (sd / "ab").resolve())
            self.assertTrue(out.exists())
            self.assertIn("building B 0 of 2", output)
            self.assertIn("building B 2 of 2:", output)

            files = _rpp_files(RPP.load(out))
            self.assertTrue(files)
            self.assertEqual((out.parent / files[0]).resolve(), audio.resolve())

    def test_ardour_copied_scan_refuses_fix_and_abset(self):
        from hypnomix.workflow import abset as AB
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            sess_dir = tmp / "StudioSong"
            sess_dir.mkdir(parents=True)
            ard = sess_dir / "StudioSong.ardour"
            ard.write_text(_minimal_ardour("StudioSong"), encoding="utf-8")
            before = set(p.name for p in sess_dir.iterdir())

            sd = tmp / "copied_ardour_scan"
            sd.mkdir(parents=True)
            (sd / "scan.json").write_text(json.dumps({
                "set": str(ard),
                "scan_dir": str((tmp / "orig_ardour_scan").resolve()),
            }), encoding="utf-8")
            (sd / "findings.json").write_text(json.dumps({
                "set": str(ard),
                "findings": [{
                    "n": 1, "id": "F1", "tool": "mixer", "kind": "fader", "severity": "medium",
                    "track": "Lead Vox", "where": "whole", "problem": "too loud",
                    "fix": "turn down 2 dB", "applies": "set",
                    "edit": {"op": "mixer", "track": "Lead Vox", "fader_db": -2.0},
                }],
            }), encoding="utf-8")
            (sd / "decisions.json").write_text(json.dumps({"F1": "approve"}), encoding="utf-8")

            # abset refuses
            with self.assertRaises(RuntimeError) as ctx:
                AB.build(sd)
            self.assertIn(".ardour snapshot must live in the session's own folder", str(ctx.exception))
            self.assertEqual(set(p.name for p in sess_dir.iterdir()), before)

            # fix CLI refuses
            r = subprocess.run(
                [sys.executable, "-m", "hypnomix.cli", "fix", str(sd), "--approved",
                 "--out", "StudioSong (fixed).ardour", "--stale-ok", "--no-verify"],
                capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
            )
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(".ardour snapshot must live in the session's own folder", r.stderr + r.stdout)
            self.assertEqual(set(p.name for p in sess_dir.iterdir()), before)

    def test_repoint_moved_als_and_fix_leftovers_in_fixed_dir(self):
        from hypnomix.session import sources as SRC
        from hypnomix.app import server as S
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            orig_dir = tmp / "orig_proj"
            (orig_dir / "Samples" / "Recorded").mkdir(parents=True)
            wav = orig_dir / "Samples" / "Recorded" / "vox.wav"
            wav.write_bytes(b"0" * 16)
            new_dir = tmp / "scan_copy" / "fixed"
            new_dir.mkdir(parents=True)

            xml = ET.ElementTree(ET.fromstring(
                '<Ableton><LiveSet><Tracks><AudioTrack><SampleRef><FileRef>'
                '<RelativePath Value="Samples/Recorded/vox.wav"/>'
                '<Path Value=""/>'
                '</FileRef></SampleRef></AudioTrack></Tracks></LiveSet></Ableton>'
            ))
            changed = SRC.repoint_moved_als(xml, orig_dir, new_dir)
            self.assertEqual(changed, 1)
            rel = xml.getroot().find(".//FileRef/RelativePath").get("Value")
            self.assertEqual((new_dir / rel).resolve(), wav.resolve())

            # fix_leftovers removes step files in sd/fixed/
            sd = tmp / "scan_copy"
            (sd / "findings.json").write_text(json.dumps({"set": str(orig_dir / "Song.als")}), encoding="utf-8")
            step = new_dir / "Song (fix step 1).als"
            step.write_bytes(b"x")
            removed = S.fix_leftovers(sd, time.time() - 1)
            self.assertIn("Song (fix step 1).als", removed)
            self.assertFalse(step.exists())



def _two_track_live_scan(tmp: Path, copied):
    """A Live set with Vox and Gtr (each clip plays a real file by absolute and relative path) and a rename of Vox."""
    import gzip
    from tests.test_fix_fixpipe import named_set
    song = tmp / "song"
    (song / "Samples").mkdir(parents=True)
    for n in ("vox", "gtr"):
        (song / "Samples" / f"{n}.wav").write_bytes(b"0" * 16)
    als = named_set(song / "Song.als")
    x = gzip.open(als).read().decode()
    x = x.replace('<Path Value=""/><RelativePath Value="missing.wav"/>',
                  f'<Path Value="{song}/Samples/vox.wav"/><RelativePath Value="Samples/vox.wav"/>')
    s, e = x.index('<AudioTrack Id="1">'), x.index('</AudioTrack>') + len('</AudioTrack>')
    gtr = x[s:e].replace('Id="1"', 'Id="2"', 1).replace('Value="Vox"', 'Value="Gtr"').replace("vox.wav", "gtr.wav")
    for a, b in (("10", "40"), ("11", "41"), ("12", "42"), ("20", "50"), ("21", "51")):
        gtr = gtr.replace(f'AutomationTarget Id="{a}"', f'AutomationTarget Id="{b}"')
    with gzip.open(als, "wb") as f:
        f.write((x[:e] + gtr + x[e:]).encode())
    sd = tmp / "scan"
    sd.mkdir()
    rows = [dict(n=1, id="name-1", tool="name", applies="set", kind="track-name", old="Vox", new="Lead", track="Vox",
                 severity="low", where="1.1.00", problem="p", fix="f")]
    (sd / "findings.json").write_text(json.dumps({"set": str(als), "notes": [], "findings": rows}), encoding="utf-8")
    (sd / "scan.json").write_text(json.dumps({"set": str(als), "mode": "set", "set_mtime": als.stat().st_mtime,
                                              "scan_dir": str(sd.resolve())}), encoding="utf-8")
    if copied:
        import shutil
        shutil.copytree(sd, tmp / "elsewhere" / "scan")
        sd = tmp / "elsewhere" / "scan"
    return song, als, sd


class ABOnlyTheChangedTrackGetsAB(unittest.TestCase):
    """The throwaway B copy keeps the original's media paths, so a fix on one track never makes every other track
    with audio look changed (a 'Gtr · B …' copy for a rename of Vox)."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)
        home = self.tmp / "home"
        self._env = {k: os.environ.get(k) for k in ("HOME", "HYPNOMIX_HOME", "HYPNOMIX_APP_HOME", "HYPNOMIX_DISKCARE")}
        os.environ.update(HOME=str(home), HYPNOMIX_HOME=str(home / "hm"), HYPNOMIX_APP_HOME=str(home / "app"),
                          HYPNOMIX_DISKCARE="off")

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._td.cleanup()

    def b_tracks(self, spec):
        return sorted(b for it in spec["items"].values() for p in it["parts"] for b in p.get("b", []))

    def test_live_fresh_and_copied_scans(self):
        import gzip, re
        from hypnomix.workflow import abset as AB
        for copied in (False, True):
            with self.subTest(copied=copied):
                tmp = self.tmp / ("copied" if copied else "fresh")
                tmp.mkdir()
                song, als, sd = _two_track_live_scan(tmp, copied)
                with redirect_stdout(io.StringIO()):
                    out, spec = AB.build(sd, ids="name-1")
                # a rename changes only the track's name, which Live cannot switch: no B at all, and never a Gtr one
                self.assertEqual(self.b_tracks(spec), [], spec)
                xml = gzip.open(out).read().decode()
                for rel in re.findall(r'<RelativePath Value="([^"]*)"', xml):
                    self.assertTrue((out.parent / rel).resolve().exists(), rel)

    def test_reaper_fresh_and_copied_scans(self):
        from hypnomix.workflow import abset as AB
        from hypnomix.project import rpp as RPP
        for copied in (False, True):
            with self.subTest(copied=copied):
                tmp = self.tmp / ("copied" if copied else "fresh")
                tmp.mkdir()
                proj_dir, rpp_file, audio, sd = _make_rpp_scan(tmp, copied=copied)
                txt = rpp_file.read_text(encoding="utf-8")
                s, e = txt.index("  <TRACK"), txt.rindex(">\n")
                gtr = (txt[s:e].replace("Lead Vox", "Gtr").replace("1111", "4444").replace("2222", "5555")
                       .replace("3333", "6666").replace("vox.wav", "gtr.wav"))
                (proj_dir / "audio" / "gtr.wav").write_bytes(audio.read_bytes())
                rpp_file.write_text(txt[:e] + gtr + txt[e:], encoding="utf-8")
                with redirect_stdout(io.StringIO()):
                    out, spec = AB.build(sd, ids="F1")
                self.assertEqual(self.b_tracks(spec), ["Lead Vox · B F1"], spec)
                for f in _rpp_files(RPP.load(out)):
                    self.assertTrue((out.parent / f).resolve().exists(), f)

    def test_repoint_keeps_the_file_the_clip_plays(self):
        from hypnomix.session import sources as SRC
        orig_dir, new_dir = self.tmp / "orig", self.tmp / "scan" / "fixed"
        (orig_dir / "Samples" / "Tuned").mkdir(parents=True)
        (new_dir / "Samples" / "Tuned").mkdir(parents=True)
        old = orig_dir / "Samples" / "Tuned" / "vox (tuned).wav"       # an earlier run's take, same name
        new = new_dir / "Samples" / "Tuned" / "vox (tuned).wav"        # this run's take, beside the new set
        old.write_bytes(b"0")
        new.write_bytes(b"1")
        xml = ET.ElementTree(ET.fromstring(
            '<Ableton><LiveSet><FileRef><RelativePath Value="Samples/Tuned/vox (tuned).wav"/>'
            f'<Path Value="{new}"/></FileRef></LiveSet></Ableton>'))
        SRC.repoint_moved_als(xml, orig_dir, new_dir)
        rel = xml.getroot().find(".//RelativePath").get("Value")
        self.assertEqual((new_dir / rel).resolve(), new.resolve())


class HistoryUndoCopiedScanTests(unittest.TestCase):
    """hypnomix history --undo and --undo-item on copied scans write into SCAN_DIR/fixed and repoint media."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)
        home = self.tmp / "home"
        self._env = {k: os.environ.get(k) for k in ("HOME", "HYPNOMIX_HOME", "HYPNOMIX_APP_HOME", "HYPNOMIX_USER_HOME", "HYPNOMIX_DISKCARE")}
        os.environ.update(HOME=str(home), HYPNOMIX_HOME=str(home / "hm"), HYPNOMIX_APP_HOME=str(home / "app"),
                          HYPNOMIX_USER_HOME=str(home / "user"), HYPNOMIX_DISKCARE="off")

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._td.cleanup()

    def test_history_undo_and_undo_item_copied_live_scan(self):
        import gzip, re
        song, als, sd = _two_track_live_scan(self.tmp, copied=True)
        # Add a second finding so --undo-item has a remaining item to rebuild with
        fj = json.loads((sd / "findings.json").read_text(encoding="utf-8"))
        fj["findings"].append(dict(n=2, id="name-2", tool="name", applies="set", kind="track-name",
                                   old="Gtr", new="Guitar", track="Gtr", severity="low",
                                   where="1.1.00", problem="p", fix="f"))
        (sd / "findings.json").write_text(json.dumps(fj), encoding="utf-8")
        before = set(p.name for p in song.iterdir())

        r_fix = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "fix", str(sd), "--approve", "name-1,name-2",
             "--out", "Song (fixed).als", "--stale-ok", "--no-verify"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
        )
        self.assertEqual(r_fix.returncode, 0, msg=r_fix.stdout + "\n" + r_fix.stderr)
        self.assertEqual(set(p.name for p in song.iterdir()), before)

        r_undo = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "history", str(sd), "--undo", "1"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
        )
        self.assertEqual(r_undo.returncode, 0, msg=r_undo.stdout + "\n" + r_undo.stderr)
        self.assertIn("writing output into", r_undo.stdout)
        undo_out = sd / "fixed" / "Song (back to v1 input).als"
        self.assertTrue(undo_out.exists(), msg=r_undo.stdout)
        self.assertEqual(set(p.name for p in song.iterdir()), before)
        xml = gzip.open(undo_out).read().decode()
        rels = re.findall(r'<RelativePath Value="([^"]*)"', xml)
        self.assertTrue(rels)
        for rel in rels:
            self.assertTrue((undo_out.parent / rel).resolve().exists(), rel)

        r_item = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "history", str(sd), "--undo-item", "name-1", "--stale-ok"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
        )
        self.assertEqual(r_item.returncode, 0, msg=r_item.stdout + "\n" + r_item.stderr)
        item_out = sd / "fixed" / "Song (v1 without name-1).als"
        self.assertTrue(item_out.exists(), msg=r_item.stdout)
        self.assertEqual(set(p.name for p in song.iterdir()), before)
        xml2 = gzip.open(item_out).read().decode()
        rels2 = re.findall(r'<RelativePath Value="([^"]*)"', xml2)
        self.assertTrue(rels2)
        for rel in rels2:
            self.assertTrue((item_out.parent / rel).resolve().exists(), rel)

    def test_history_undo_and_undo_item_copied_reaper_scan(self):
        from hypnomix.project import rpp as RPP
        proj_dir, rpp_file, audio, sd = _make_rpp_scan(self.tmp, copied=True)
        before = set(p.name for p in proj_dir.iterdir())

        r_fix = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "fix", str(sd), "--approve", "F1,F2",
             "--out", "Song (fixed).rpp", "--stale-ok", "--no-verify"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
        )
        self.assertEqual(r_fix.returncode, 0, msg=r_fix.stdout + "\n" + r_fix.stderr)
        self.assertEqual(set(p.name for p in proj_dir.iterdir()), before)

        r_undo = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "history", str(sd), "--undo", "1"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
        )
        self.assertEqual(r_undo.returncode, 0, msg=r_undo.stdout + "\n" + r_undo.stderr)
        self.assertIn("writing output into", r_undo.stdout)
        undo_out = sd / "fixed" / "Song (back to v1 input).rpp"
        self.assertTrue(undo_out.exists(), msg=r_undo.stdout)
        self.assertEqual(set(p.name for p in proj_dir.iterdir()), before)
        files = _rpp_files(RPP.load(undo_out))
        self.assertTrue(files)
        self.assertEqual((undo_out.parent / files[0]).resolve(), audio.resolve())

        r_item = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "history", str(sd), "--undo-item", "F1", "--stale-ok"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
        )
        self.assertEqual(r_item.returncode, 0, msg=r_item.stdout + "\n" + r_item.stderr)
        item_out = sd / "fixed" / "Song (v1 without F1).rpp"
        self.assertTrue(item_out.exists(), msg=r_item.stdout)
        self.assertEqual(set(p.name for p in proj_dir.iterdir()), before)
        files2 = _rpp_files(RPP.load(item_out))
        self.assertTrue(files2)
        self.assertEqual((item_out.parent / files2[0]).resolve(), audio.resolve())

    def test_app_history_rows_say_where_undo_writes(self):
        from hypnomix.app import server as S
        for copied, where in ((True, "in this scan's fixed folder"), (False, "next to your original")):
            t = self.tmp / ("c" if copied else "p")
            song, als, sd = _two_track_live_scan(t, copied=copied)
            (sd / "history").mkdir(exist_ok=True)
            (sd / "history" / "v1-input.als").write_bytes(als.read_bytes())
            h = {"versions": [dict(n=1, kind="fix", input=str(als), output=str(song / "Song (fixed).als"),
                                   input_snapshot="v1-input.als", approved=[dict(id="name-1")])]}
            row = S.hist_entries(sd, h, "als", str(als))[0]
            self.assertTrue(row["can_undo"])
            self.assertEqual(row["undo_where"], where)
            self.assertEqual(row["undo_name"], "Song (back to v1 input).als")

    def test_app_review_copied_scan_names_scan_folders(self):
        from hypnomix.app import server as S
        _, _, sd = _two_track_live_scan(self.tmp / "c_rev", copied=True)
        payload = S.review_payload(sd)
        self.assertEqual(payload["apply_where"], "in this scan's fixed folder")
        self.assertEqual(payload["ab_where"], "in this scan's ab folder")
        self.assertEqual(payload["handoff_where"], "in this scan's handoff folder")

    def test_app_review_fresh_scan_says_next_to_original(self):
        from hypnomix.app import server as S
        _, _, sd = _two_track_live_scan(self.tmp / "p_rev", copied=False)
        payload = S.review_payload(sd)
        self.assertEqual(payload["apply_where"], "next to your original")
        self.assertEqual(payload["ab_where"], "next to your original")
        self.assertEqual(payload["handoff_where"], "next to your original")

    def test_app_review_copied_ardour_scan_never_names_the_scan_fixed_folder(self):
        from hypnomix.app import server as S
        sess_dir = self.tmp / "RevStudio"
        sess_dir.mkdir(parents=True)
        ard = sess_dir / "RevStudio.ardour"
        ard.write_text(_minimal_ardour("RevStudio"), encoding="utf-8")
        for copied in (True, False):
            sd = self.tmp / ("rev_ard_c" if copied else "rev_ard_p")
            sd.mkdir()
            rec = (self.tmp / "elsewhere_scan") if copied else sd
            (sd / "findings.json").write_text(json.dumps({"set": str(ard), "notes": [], "findings": []}), encoding="utf-8")
            (sd / "scan.json").write_text(json.dumps({"set": str(ard), "mode": "ardour", "scan_dir": str(rec.resolve())}),
                                          encoding="utf-8")
            payload = S.review_payload(sd)
            self.assertEqual(payload["kind"], "ardour")
            self.assertNotIn("this scan's fixed folder", payload["apply_where"])   # fix refuses there: never promise it
            self.assertTrue(payload["apply_where"].startswith("next to your original"))
            self.assertEqual("refuses" in payload["apply_where"], copied)
            self.assertEqual(payload["handoff_where"], "in this scan's handoff folder")   # no marked copy of a session

    def test_history_undo_and_undo_item_copied_ardour_scan_refused(self):
        sess_dir = self.tmp / "StudioSong"
        sess_dir.mkdir(parents=True)
        ard = sess_dir / "StudioSong.ardour"
        ard.write_text(_minimal_ardour("StudioSong"), encoding="utf-8")
        before = set(p.name for p in sess_dir.iterdir())

        sd = self.tmp / "copied_ardour_scan"
        (sd / "history").mkdir(parents=True)
        (sd / "scan.json").write_text(json.dumps({
            "set": str(ard),
            "scan_dir": str((self.tmp / "orig_ardour_scan").resolve()),
        }), encoding="utf-8")
        (sd / "history" / "v1-input.ardour").write_text(ard.read_text(encoding="utf-8"), encoding="utf-8")
        (sd / "history" / "history.json").write_text(json.dumps({
            "versions": [{
                "n": 1, "kind": "fix", "at": "2026-01-01 00:00:00",
                "input": str(ard), "output": str(sess_dir / "StudioSong (fixed).ardour"),
                "input_snapshot": "v1-input.ardour",
                "approved": [{"id": "F1", "amount": 100}, {"id": "F2", "amount": 100}],
            }]
        }), encoding="utf-8")

        r_undo = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "history", str(sd), "--undo", "1"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
        )
        self.assertNotEqual(r_undo.returncode, 0)
        self.assertIn(".ardour snapshot must live in the session's own folder", r_undo.stderr + r_undo.stdout)
        self.assertEqual(set(p.name for p in sess_dir.iterdir()), before)

        r_item = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "history", str(sd), "--undo-item", "F1"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
        )
        self.assertNotEqual(r_item.returncode, 0)
        self.assertIn(".ardour snapshot must live in the session's own folder", r_item.stderr + r_item.stdout)
        self.assertEqual(set(p.name for p in sess_dir.iterdir()), before)


class CopiedScanSetModifyingFixTests(unittest.TestCase):
    """fix on a copied scan succeeds for set-modifying sub-tools (tidy, order, etc.), writes ONLY to
    <scan>/fixed/ (including tidy's archive set), leaves the original folder untouched, and repoints media."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)
        home = self.tmp / "home"
        self._env = {k: os.environ.get(k) for k in ("HOME", "HYPNOMIX_HOME", "HYPNOMIX_APP_HOME", "HYPNOMIX_USER_HOME", "HYPNOMIX_DISKCARE")}
        os.environ.update(HOME=str(home), HYPNOMIX_HOME=str(home / "hm"), HYPNOMIX_APP_HOME=str(home / "app"),
                          HYPNOMIX_USER_HOME=str(home / "user"), HYPNOMIX_DISKCARE="off")

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._td.cleanup()

    def _make_copied_tidy_scan(self):
        import gzip
        import shutil
        song, als, sd = _two_track_live_scan(self.tmp, copied=False)
        # Switch Gtr off so tidy proposes retire-1, and clear <Path> so only RelativePath resolves media.
        xml = gzip.open(als).read().decode("utf-8")
        # Turn off Gtr's Speaker
        gtr_idx = xml.index('Value="Gtr"')
        spk_idx = xml.index('<Speaker><Manual Value="true"/>', gtr_idx)
        xml = xml[:spk_idx] + '<Speaker><Manual Value="false"/>' + xml[spk_idx + len('<Speaker><Manual Value="true"/>'):]
        # Clear absolute Path so media resolution depends on RelativePath being repointed
        xml = xml.replace(f'<Path Value="{song}/Samples/vox.wav"/>', '<Path Value=""/>')
        xml = xml.replace(f'<Path Value="{song}/Samples/gtr.wav"/>', '<Path Value=""/>')
        with gzip.open(als, "wb") as fh:
            fh.write(xml.encode("utf-8"))

        # Write names.json required by tidy/order
        (sd / "raw" / "names").mkdir(parents=True, exist_ok=True)
        (sd / "raw" / "names" / "names.json").write_text(json.dumps({
            "tracks": [
                {"old": "Vox", "new": "Lead Vocal", "role": "vocal"},
                {"old": "Gtr", "new": "Rhythm Guitar", "role": "guitar"},
            ]
        }), encoding="utf-8")
        # Run tidy --json to get exact finding shape
        tidy_json = sd / "raw" / "tidy.json"
        r = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "tidy", str(als), "--names", str(sd / "raw" / "names" / "names.json"),
             "--json", str(tidy_json)],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        trows = json.loads(tidy_json.read_text(encoding="utf-8"))["findings"]
        self.assertTrue(any(f["id"] == "retire-1" for f in trows), trows)
        for idx, row in enumerate(trows, 1):
            row["n"] = idx
            row["tool"] = "tidy"
        (sd / "findings.json").write_text(json.dumps({"set": str(als), "notes": [], "findings": trows}), encoding="utf-8")
        (sd / "scan.json").write_text(json.dumps({
            "set": str(als), "mode": "set", "set_mtime": als.stat().st_mtime, "scan_dir": str(sd.resolve()),
        }), encoding="utf-8")
        copied_sd = self.tmp / "copied_location" / "scan"
        shutil.copytree(sd, copied_sd)
        return song, als, copied_sd

    def test_fix_tidy_on_copied_scan_writes_only_to_fixed_and_repoints_media(self):
        import gzip
        import re
        song, als, sd = self._make_copied_tidy_scan()
        before = set(p.name for p in song.iterdir())

        r = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "fix", str(sd), "--approve", "retire-1",
             "--out", "Song (fixed).als", "--stale-ok"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # Original project folder must be completely untouched (no fixed set, no archive set, no step files)
        self.assertEqual(set(p.name for p in song.iterdir()), before)

        fixed_dir = sd / "fixed"
        fixed_als = fixed_dir / "Song (fixed).als"
        arch_als = fixed_dir / "Song (archive, all takes).als"
        self.assertTrue(fixed_als.exists(), list(fixed_dir.iterdir()))
        self.assertTrue(arch_als.exists(), list(fixed_dir.iterdir()))

        # Relative media paths in BOTH the fixed set and the archive set must resolve to the original samples
        for candidate in (fixed_als, arch_als):
            xml = gzip.open(candidate).read().decode("utf-8")
            rels = re.findall(r'<RelativePath Value="([^"]*)"', xml)
            self.assertTrue(rels, f"no RelativePath in {candidate.name}")
            for rel in rels:
                resolved = (candidate.parent / rel).resolve()
                self.assertTrue(resolved.exists(), f"{candidate.name}: {rel} -> {resolved}")
                self.assertEqual(resolved.parent, (song / "Samples").resolve())

    def test_direct_subtool_cli_still_enforces_same_folder_guard_without_env(self):
        song, als, sd = self._make_copied_tidy_scan()
        other_dir = self.tmp / "other_folder"
        other_dir.mkdir()
        env = {k: v for k, v in os.environ.items() if k != "HYPNOMIX_ALLOW_TMP_SET"}
        r = subprocess.run(
            [sys.executable, "-m", "hypnomix.cli", "tidy", str(als),
             "--names", str(sd / "raw" / "names" / "names.json"),
             "--apply", str(other_dir / "Song (tidy).als"), "--ids", "retire-1"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT), env=env,
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("write the new set in the same folder as the original", r.stdout + r.stderr)
        self.assertFalse((other_dir / "Song (tidy).als").exists())


if __name__ == "__main__":
    unittest.main()
