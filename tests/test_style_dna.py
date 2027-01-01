"""Producer Style-DNA: the project readers (.als, .rpp, .flp, .hypnomix/.json), their safety limits, MUSIC.md, and the
routes of HypnoDAW that scan a folder and keep a profile. Everything is made in a temporary folder; nothing is played
and nothing reaches the network."""
from __future__ import annotations

import gzip
import json
import os
import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.core import paths
from hypnomix.session import style_dna as SD
from hypnomix.app import daw_style_dna as DSD


# ---------------------------------------------------------------------------------------------------- fixture makers
ALS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Ableton MajorVersion="5" MinorVersion="12.0_12049">
  <LiveSet>
    <Tracks>
      <MidiTrack Id="1"><Name><EffectiveName Value="Bass 1"/></Name>
        <DeviceChain><Devices><PluginDevice><PluginDesc><VstPluginInfo><PlugName Value="Glow Synth"/></VstPluginInfo></PluginDesc></PluginDevice></Devices></DeviceChain>
        <MidiClip><IsInKey Value="true"/><ScaleInformation><RootNote Value="9"/><Name Value="Minor"/></ScaleInformation>
          <TimeSignature><TimeSignatures><RemoteableTimeSignature Id="0"><Numerator Value="4"/><Denominator Value="4"/></RemoteableTimeSignature></TimeSignatures></TimeSignature>
        </MidiClip>
      </MidiTrack>
      <AudioTrack Id="2"><Name><EffectiveName Value="Drums"/></Name>
        <DeviceChain><Devices><PluginDevice><PluginDesc><Vst3PluginInfo><Name Value="Warm Verb"/></Vst3PluginInfo></PluginDesc></PluginDevice></Devices></DeviceChain>
      </AudioTrack>
      <ReturnTrack Id="3"><Name><EffectiveName Value="Reverb"/></Name></ReturnTrack>
    </Tracks>
    <MasterTrack><DeviceChain><Mixer><Tempo><Manual Value="124.5"/></Tempo></Mixer></DeviceChain></MasterTrack>
    <Locators><Locators>
      <Locator Id="0"><Name Value="Intro"/></Locator>
      <Locator Id="1"><Name Value="Build"/></Locator>
      <Locator Id="2"><Name Value="Drop 1"/></Locator>
      <Locator Id="3"><Name Value="Outro"/></Locator>
    </Locators></Locators>
  </LiveSet>
</Ableton>
"""

RPP_TEXT = """<REAPER_PROJECT 0.1 "7.0/macOS-arm64" 1700000000
  TEMPO 140 3 4
  MARKER 1 0 "Intro" 0 0 1
  MARKER 2 16.5 Verse 0 0 1
  MARKER 3 32 "Chorus" 0 0 1
  MARKER 4 48 "" 0 0 1
  <TRACK {AAAA}
    NAME "Lead Vox"
    <FXCHAIN
      <VST "VST3: Glow Synth (Maker One)" glow.vst3 0 "" 0
      >
      <JS utility/volume ""
      >
    >
    <ITEM
      NAME "take-01.wav"
    >
  >
  <TRACK {BBBB}
    NAME Guitar
  >
>
"""


def flp_event(eid, value):
    if eid < 64:
        return bytes([eid, value & 0xFF])
    if eid < 128:
        return bytes([eid]) + struct.pack("<H", value)
    if eid < 192:
        return bytes([eid]) + struct.pack("<I", value)
    data = value
    size, vlq = len(data), bytearray()
    while True:
        b = size & 0x7F
        size >>= 7
        vlq.append(b | (0x80 if size else 0))
        if not size:
            break
    return bytes([eid]) + bytes(vlq) + data


def u16(s):
    return (s + "\x00").encode("utf-16-le")


def flp_bytes(events, channels=3, declared_len=None):
    body = b"".join(flp_event(e, v) for e, v in events)
    head = b"FLhd" + struct.pack("<I", 6) + struct.pack("<hHH", 0, channels, 96)
    return head + b"FLdt" + struct.pack("<I", len(body) if declared_len is None else declared_len) + body


MODERN_FLP = [
    (SD.FLP_VERSION, b"21.2.3.4000\x00"),
    (SD.FLP_TIMESIG_NUM, 4), (SD.FLP_TIMESIG_DEN, 4),
    (SD.FLP_FINE_TEMPO, 128000),
    (SD.FLP_TITLE, u16("Night Drive")),
    (SD.FLP_NEW_CHANNEL, 0), (SD.FLP_PLUGIN_NAME, u16("Glow Synth")), (SD.FLP_CHANNEL_NAME, u16("Lead")),
    (SD.FLP_NEW_CHANNEL, 1), (SD.FLP_PLUGIN_NAME, b"Drum Box\x00"), (SD.FLP_CHANNEL_NAME, b"Kick 2\x00"),
    (SD.FLP_PATTERN_NAME, u16("Pattern 1")),
    (SD.FLP_MARKER_NAME, u16("Intro")), (SD.FLP_MARKER_NAME, u16("Drop")), (SD.FLP_MARKER_NAME, u16("Outro")),
]


class TempDir(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def put(self, rel, data):
        p = self.dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            p.write_text(data, encoding="utf-8")
        else:
            p.write_bytes(data)
        return p

    def als(self, rel, xml=ALS_XML):
        return self.put(rel, gzip.compress(xml.encode("utf-8")))

    def symlink_or_skip(self, target, link, is_dir=False):
        try:
            os.symlink(str(target), str(link), target_is_directory=is_dir)
        except (OSError, NotImplementedError, AttributeError) as e:
            self.skipTest(f"symbolic links are not available here: {e}")


# ---------------------------------------------------------------------------------------------------- the readers
class AbletonSets(TempDir):
    def test_a_set_is_read(self):
        fp = SD.parse_project(self.als("song.als"))
        self.assertEqual(fp.daw, "ableton")
        self.assertEqual(fp.bpm, 124.5)
        self.assertEqual(fp.meter, "4/4")
        self.assertEqual(fp.key, "A Minor")
        self.assertEqual(fp.track_count, 3)
        self.assertEqual(fp.plugins, ["Glow Synth", "Warm Verb"])
        self.assertEqual(fp.sections, ["Intro", "Build", "Drop 1", "Outro"])
        self.assertEqual(fp.track_names, ["Bass 1", "Drums", "Reverb"])

    def test_an_uncompressed_set_is_read_too(self):
        fp = SD.parse_project(self.put("plain.als", ALS_XML.encode("utf-8")))
        self.assertEqual(fp.bpm, 124.5)

    def test_doctype_and_entity_declarations_are_refused_before_parsing(self):
        bomb = ('<?xml version="1.0"?><!DOCTYPE lol [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>'
                '<Ableton><LiveSet><MasterTrack><Tempo><Manual Value="&lol2;"/></Tempo></MasterTrack></LiveSet></Ableton>')
        for name, xml in (("dtd.als", bomb), ("ent.als", bomb.replace("<!DOCTYPE lol [", "").replace("]>", "")),
                          ("upper.als", ALS_XML.replace("<Ableton ", "<!doctype x><Ableton ", 1))):
            p = self.als(name, xml)
            with mock.patch.object(SD.ET, "fromstring", side_effect=AssertionError("parsed")) as parse:
                with self.assertRaisesRegex(ValueError, "DOCTYPE or ENTITY"):
                    SD._parse_als(p)
                parse.assert_not_called()

    def test_a_gzip_bomb_is_refused(self):
        p = self.als("bomb.als", ALS_XML + "<!--" + "x" * 50000 + "-->")
        self.assertLess(p.stat().st_size, 4096)                   # small on disk, big inside
        with mock.patch.object(SD, "MAX_PROJECT_BYTES", 8192):
            with self.assertRaisesRegex(ValueError, "decompresses to more than"):
                SD._parse_als(p)
            rep = SD.analyze_folder(self.dir)
        self.assertEqual(rep.projects_scanned, 0)
        self.assertEqual(rep.files_skipped, 1)

    def test_a_damaged_set_is_skipped_not_fatal(self):
        self.put("broken.als", b"\x1f\x8b\x08\x00garbage")
        self.als("good.als")
        rep = SD.analyze_folder(self.dir)
        self.assertEqual(rep.projects_scanned, 1)
        self.assertEqual(rep.files_skipped, 1)


class ReaperProjects(TempDir):
    def test_a_project_is_read(self):
        fp = SD.parse_project(self.put("mix.RPP", RPP_TEXT))
        self.assertEqual(fp.daw, "reaper")
        self.assertEqual(fp.bpm, 140.0)
        self.assertEqual(fp.meter, "3/4")
        self.assertEqual(fp.track_count, 2)
        self.assertEqual(fp.plugins, ["Glow Synth", "utility/volume"])
        self.assertEqual(fp.sections, ["Intro", "Verse", "Chorus"])       # the empty region end is left out
        self.assertEqual(fp.track_names, ["Lead Vox", "Guitar"])          # a take's NAME is not a track's


class FlpProjects(TempDir):
    def test_a_modern_project_is_read(self):
        fp = SD.parse_project(self.put("beat.flp", flp_bytes(MODERN_FLP)))
        self.assertEqual(fp.daw, "flp")
        self.assertEqual(fp.bpm, 128.0)
        self.assertEqual(fp.meter, "4/4")
        self.assertEqual(fp.title, "Night Drive")
        self.assertEqual(fp.track_count, 2)
        self.assertEqual(fp.plugins, ["Drum Box", "Glow Synth"])         # UTF-16LE and UTF-8 names both decode
        self.assertEqual(fp.track_names, ["Lead", "Kick 2"])
        self.assertEqual(fp.sections, ["Intro", "Drop", "Outro"])

    def test_an_old_project_uses_the_whole_number_tempo(self):
        fp = SD.parse_project(self.put("old.flp", flp_bytes([(SD.FLP_LEGACY_TEMPO, 95), (SD.FLP_TIMESIG_NUM, 6),
                                                              (SD.FLP_TIMESIG_DEN, 8)], channels=5)))
        self.assertEqual(fp.bpm, 95.0)
        self.assertEqual(fp.meter, "6/8")
        self.assertEqual(fp.track_count, 5)                              # no channel events: the header's count

    def test_the_fine_tempo_wins_and_nonsense_tempos_are_ignored(self):
        fp = SD.parse_project(self.put("both.flp", flp_bytes([(SD.FLP_LEGACY_TEMPO, 90), (SD.FLP_FINE_TEMPO, 174500)])))
        self.assertEqual(fp.bpm, 174.5)
        fp = SD.parse_project(self.put("silly.flp", flp_bytes([(SD.FLP_FINE_TEMPO, 999999), (SD.FLP_LEGACY_TEMPO, 5)])))
        self.assertIsNone(fp.bpm)

    def test_a_long_text_uses_a_multi_byte_size(self):
        name = "Section " + "x" * 300
        events = list(SD.iter_flp_events(flp_bytes([(SD.FLP_MARKER_NAME, u16(name))])))
        self.assertEqual(len(events), 1)
        self.assertEqual(SD._flp_text(events[0][1]), name[:200])

    def test_truncated_and_damaged_files_do_not_crash(self):
        full = flp_bytes(MODERN_FLP)
        for cut in range(14, len(full), 7):                                # every way of cutting the file short
            try:
                SD._parse_flp(self.put("cut.flp", full[:cut]))
            except ValueError:
                pass                                                       # "no FLdt chunk" is a clean refusal
        fp = SD._parse_flp(self.put("lies.flp", flp_bytes(MODERN_FLP, declared_len=10 ** 9)))   # a length past the end
        self.assertEqual(fp.bpm, 128.0)
        half = flp_bytes(MODERN_FLP)[: len(flp_bytes(MODERN_FLP[:4])) + 2]
        self.assertEqual(SD._parse_flp(self.put("half.flp", half)).bpm, 128.0)
        runaway = flp_bytes([], declared_len=7) + bytes([SD.FLP_TITLE]) + b"\xff" * 6   # a size that never ends
        self.assertEqual(SD._parse_flp(self.put("vlq.flp", runaway)).title, "")
        for junk in (b"", b"FLhd", b"RIFF" + b"\x00" * 40, b"FLhd" + struct.pack("<I", 99) + b"\x00" * 6):
            with self.assertRaises(ValueError):
                SD._parse_flp(self.put("junk.flp", junk or b"\x00"))
        self.put("junk.flp", b"not a project at all")
        self.put("cut.flp", full[:20])
        rep = SD.analyze_folder(self.dir)
        self.assertGreaterEqual(rep.files_skipped, 1)


class JsonProjects(TempDir):
    def test_hypnomix_and_json_projects_are_read(self):
        self.put("a.hypnomix", json.dumps({"bpm": 100, "meter": "4/4", "key": "F minor", "title": "A",
                                           "tracks": [{"name": "Pad", "plugins": [{"name": "Glow Synth"}, "Warm Verb"]},
                                                      {"name": "Keys", "fx": ["Warm Verb"]}],
                                           "sections": [{"name": "Intro"}, "Verse 1", {"name": None}, "Chorus"]}))
        fp = SD.parse_project(self.dir / "a.hypnomix")
        self.assertEqual((fp.bpm, fp.meter, fp.key, fp.track_count), (100.0, "4/4", "F minor", 2))
        self.assertEqual(fp.plugins, ["Glow Synth", "Warm Verb"])
        self.assertEqual(fp.sections, ["Intro", "Verse 1", "Chorus"])
        self.assertEqual(fp.track_names, ["Pad", "Keys"])
        self.put("b.json", json.dumps({"tempo": 87.5, "time_signature": [7, 8]}))
        fp = SD.parse_project(self.dir / "b.json")
        self.assertEqual((fp.bpm, fp.meter), (87.5, "7/8"))

    def test_json_that_is_not_a_project_is_not_counted(self):
        self.put("package.json", json.dumps({"name": "x", "version": "1"}))
        self.put("list.json", "[1, 2, 3]")
        self.put("bad.json", "{nope")
        self.put("bool.json", json.dumps({"bpm": True}))
        rep = SD.analyze_folder(self.dir)
        self.assertEqual(rep.projects_scanned, 0)
        self.assertEqual(rep.files_skipped, 4)


# ---------------------------------------------------------------------------------------------------- the walk and the summary
class Walk(TempDir):
    def test_symbolic_links_are_never_followed(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        real = Path(outside.name) / "elsewhere"
        real.mkdir()
        (real / "far.als").write_bytes(gzip.compress(ALS_XML.encode("utf-8")))
        self.als("mine/real.als")
        self.symlink_or_skip(real, self.dir / "linked_dir", is_dir=True)
        self.symlink_or_skip(real / "far.als", self.dir / "mine" / "linked.als")
        rep = SD.analyze_folder(self.dir)
        self.assertEqual([Path(p.path).name for p in rep.projects], ["real.als"])

    def test_backups_hidden_folders_and_the_file_cap(self):
        self.als("Backup/song [2024-01-01].als")
        self.als(".hidden/x.als")
        for i in range(5):
            self.als(f"songs/s{i}.als")
        rep = SD.analyze_folder(self.dir, max_files=3)
        self.assertEqual(rep.projects_scanned, 3)
        self.assertTrue(rep.truncated)
        rep = SD.analyze_folder(self.dir)
        self.assertEqual(rep.projects_scanned, 5)
        self.assertFalse(rep.truncated)

    def test_a_missing_folder_or_a_file_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            SD.analyze_folder(self.dir / "nope")
        with self.assertRaises(NotADirectoryError):
            SD.analyze_folder(self.als("x.als"))

    def test_the_summary(self):
        self.als("a.als")
        self.put("b.rpp", RPP_TEXT)
        self.put("c.flp", flp_bytes(MODERN_FLP))
        self.put("d.flp", flp_bytes([(SD.FLP_FINE_TEMPO, 95000), (SD.FLP_MARKER_NAME, u16("Intro")),
                                     (SD.FLP_MARKER_NAME, u16("Drop 2")), (SD.FLP_MARKER_NAME, u16("Outro"))]))
        rep = SD.analyze_folder(self.dir)
        self.assertEqual(rep.projects_scanned, 4)
        self.assertEqual(rep.daws, {"flp": 2, "ableton": 1, "reaper": 1})
        self.assertEqual(list(rep.bpm_buckets), ["90-99 BPM", "120-129 BPM", "140-149 BPM"])    # in number order
        self.assertEqual((rep.bpm_min, rep.bpm_max), (95.0, 140.0))
        self.assertEqual(rep.top_plugins[0], ("Glow Synth", 3))
        self.assertIn(("Intro", 4), rep.top_sections)
        self.assertEqual(rep.top_openers[0], ("Intro", 4))
        self.assertIn(("Intro > Drop > Outro", 2), rep.top_flows)
        self.assertIsNotNone(rep.bpm_sweet_spot)
        data = SD.report_to_dict(rep)
        self.assertEqual(json.loads(json.dumps(data)), data)


# ---------------------------------------------------------------------------------------------------- MUSIC.md
class MusicMd(TempDir):
    def report(self):
        self.als("a.als")
        self.put("b.flp", flp_bytes(MODERN_FLP))
        self.put("c.rpp", RPP_TEXT)
        return SD.analyze_folder(self.dir)

    def test_the_guide_says_what_the_projects_say(self):
        md = SD.render_music_md(self.report(), producer_name="DJ <Test | Name")
        self.assertTrue(md.startswith("# MUSIC.md - DJ (Test / Name style guide"))
        for part in ("## DAW breakdown", "## Tempo", "## Meter & key", "## Arrangement density",
                     "## Signature plug-ins & synths", "## Song structure", "## Producer notes (for the Assistant / Taste Memory)",
                     "Ableton Live (.als)", "REAPER (.rpp)", "FLP projects (.flp)", "128 BPM", "**Glow Synth**", "A Minor",
                     "Start new ideas at **128 BPM**", "Sweet spot", "120-129 BPM |", "Intro"):
            self.assertIn(part, md)
        self.assertNotIn(str(self.dir), md.split("## Projects analyzed")[1])   # projects are named relative to the folder

    def test_an_empty_folder_says_so(self):
        md = SD.render_music_md(SD.analyze_folder(self.dir))
        self.assertIn("No readable projects", md)

    def test_save_is_atomic_utf8_and_refuses_links(self):
        rep = self.report()
        dest = self.dir / "out" / "MUSIC.md"
        self.assertEqual(SD.save_music_md(rep, dest, producer_name="Zoë"), dest)
        text = dest.read_text(encoding="utf-8")
        self.assertIn("Zoë", text)
        SD.save_music_md("# again\n", dest)
        self.assertEqual(dest.read_text(encoding="utf-8"), "# again\n")
        self.assertEqual([p.name for p in dest.parent.iterdir()], ["MUSIC.md"])     # no temporary file left behind
        with self.assertRaises(IsADirectoryError):
            SD.save_music_md("x", self.dir / "out")
        victim = self.put("victim.txt", "keep me")
        link = self.dir / "out" / "LINK.md"
        self.symlink_or_skip(victim, link)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            SD.save_music_md("overwrite", link)
        self.assertEqual(victim.read_text(encoding="utf-8"), "keep me")

    def test_the_command_line(self):
        self.report()
        out = self.dir / "guide" / "MUSIC.md"
        with mock.patch("sys.stdout") as so, mock.patch("sys.stderr"):
            self.assertEqual(SD.main([str(self.dir), "--json", "--music-md", str(out), "--producer", "Me"]), 0)
        printed = "".join(c.args[0] for c in so.write.call_args_list)
        self.assertEqual(json.loads(printed)["projects_scanned"], 3)
        self.assertIn("# MUSIC.md - Me style guide", out.read_text(encoding="utf-8"))
        with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            self.assertEqual(SD.main([str(self.dir / "missing")]), 2)


# ---------------------------------------------------------------------------------------------------- the routes
class RouteBase(TempDir):
    def setUp(self):
        super().setUp()
        self.home = self.dir / "home"
        self.home.mkdir()
        p = mock.patch.object(paths, "HOME", self.home)
        p.start()
        self.addCleanup(p.stop)
        self.songs = self.dir / "songs"
        self.als("songs/a.als")
        self.put("songs/b.flp", flp_bytes(MODERN_FLP))


class Routes(RouteBase):
    def test_scan(self):
        code, res = DSD.handle_scan({"folder": str(self.songs), "producer_name": "Me"})
        self.assertEqual(code, 200, res)
        self.assertTrue(res["ok"])
        self.assertEqual(res["report"]["projects_scanned"], 2)
        self.assertIn("# MUSIC.md - Me style guide", res["music_md"])
        code, res = DSD.handle_scan({"folder": str(self.songs), "max_files": 1})
        self.assertEqual((code, res["report"]["projects_scanned"], res["report"]["truncated"]), (200, 1, True))

    def test_scan_refuses_bad_folders(self):
        cases = [({}, 400), ({"folder": ""}, 400), ({"folder": 5}, 400), ({"folder": "songs"}, 400),
                 ({"folder": str(self.dir / "nope")}, 404), ({"folder": str(self.songs / "a.als")}, 400),
                 ({"folder": str(self.songs) + "/../songs"}, 400), ({"folder": "/"}, 400),
                 ({"folder": str(self.songs) + "\x00"}, 400), ({"folder": str(self.songs), "max_files": "lots"}, 400)]
        if os.name == "nt":
            cases.append(({"folder": "C:\\"}, 400))
        for body, want in cases:
            code, res = DSD.handle_scan(body)
            self.assertEqual(code, want, (body, res))
            self.assertFalse(res["ok"])
        self.assertEqual(DSD.handle_scan("nope")[0], 400)
        link = self.dir / "songs_link"
        self.symlink_or_skip(self.songs, link, is_dir=True)
        code, res = DSD.handle_scan({"folder": str(link)})
        self.assertEqual(code, 400)
        self.assertIn("symbolic link", res["error"])

    def test_save_profile_from_a_folder_and_from_text(self):
        code, res = DSD.handle_save_profile({"folder": str(self.songs), "producer_name": "DJ Night Owl"})
        self.assertEqual(code, 200, res)
        out = Path(res["path"])
        self.assertEqual(out, self.home / "profiles" / "dj-night-owl_MUSIC.md")
        self.assertIn("# MUSIC.md - DJ Night Owl style guide", out.read_text(encoding="utf-8"))
        self.assertEqual(res["bytes"], len(out.read_bytes()))
        code, res = DSD.handle_save_profile({"music_md": "# mine\n", "producer_name": ""})
        self.assertEqual(code, 200, res)
        self.assertEqual(Path(res["path"]).name, "producer_MUSIC.md")
        self.assertEqual(DSD.handle_save_profile({"music_md": "x" * (DSD.MAX_MUSIC_MD_BYTES + 1)})[0], 413)
        self.assertEqual(DSD.handle_save_profile({"music_md": 7})[0], 400)
        self.assertEqual(DSD.handle_save_profile({})[0], 400)
        self.assertEqual(DSD.handle_save_profile({"folder": str(self.dir / "nope")})[0], 404)

    def test_save_profile_stays_inside_the_profiles_folder(self):
        for name in ("../../etc/passwd", "..", "a/b", "a\\b", "C:evil", "x\x00y", "/abs"):
            code, res = DSD.handle_save_profile({"music_md": "# x\n", "producer_name": name})
            self.assertEqual(code, 400, name)
            self.assertIn("path", res["error"])
        code, res = DSD.handle_save_profile({"music_md": "# x\n", "producer_name": "  ***CON***  "})
        self.assertEqual(code, 200, res)
        self.assertEqual(Path(res["path"]).name, "producer-con_MUSIC.md")
        written = sorted(p.relative_to(self.dir) for p in self.dir.rglob("*_MUSIC.md"))
        self.assertEqual(written, [Path("home/profiles/producer-con_MUSIC.md")])

    def test_save_profile_refuses_a_linked_target(self):
        victim = self.put("victim.md", "keep me")
        (self.home / "profiles").mkdir()
        self.symlink_or_skip(victim, self.home / "profiles" / "me_MUSIC.md")
        code, res = DSD.handle_save_profile({"music_md": "# x\n", "producer_name": "me"})
        self.assertIn(code, (400, 403))
        self.assertEqual(victim.read_text(encoding="utf-8"), "keep me")


class DawDispatch(RouteBase):
    @classmethod
    def setUpClass(cls):
        from hypnomix.app import daw as DW
        cls.DW = DW

    def test_the_post_routes_reach_the_style_dna_module(self):
        code, res = self.DW.handle_post("/api/daw/style-dna/scan", {"folder": str(self.songs)})
        self.assertEqual((code, res["ok"], res["report"]["projects_scanned"]), (200, True, 2))
        code, res = self.DW.handle_post("/api/daw/style-dna/save-profile", {"folder": str(self.songs), "producer_name": "me"})
        self.assertEqual(code, 200, res)
        self.assertTrue(Path(res["path"]).is_file())
        self.assertEqual(self.DW.handle_post("/api/daw/style-dna/scan", None)[0], 400)
        with mock.patch.object(DSD, "handle_scan", return_value=(200, {"ok": True, "spy": 1})) as spy:
            self.assertEqual(self.DW.handle_post("/api/daw/style-dna/scan", {"folder": "x"}), (200, {"ok": True, "spy": 1}))
        spy.assert_called_once_with({"folder": "x"})

    def test_phaseit_status_with_and_without_the_module(self):
        name = "hypnomix.session.phaseit_grid"
        with mock.patch.dict(sys.modules, {name: None}):
            code, res = self.DW.handle_get("/api/daw/phaseit/status", {}, "tok")
        self.assertEqual((code, res["ok"], res["available"]), (200, True, False))
        fake = types.ModuleType(name)
        fake.phaseit_available = lambda: {"available": True, "backend": "stub"}
        with mock.patch.dict(sys.modules, {name: fake}):
            code, res = self.DW.handle_get("/api/daw/phaseit/status", {}, "tok")
        self.assertEqual(res, {"ok": True, "available": True, "backend": "stub"})
        fake.phaseit_available = lambda: False
        with mock.patch.dict(sys.modules, {name: fake}):
            self.assertEqual(self.DW.handle_get("/api/daw/phaseit/status", {}, "tok"), (200, {"ok": True, "available": False}))

        def boom():
            raise RuntimeError("no grid")
        fake.phaseit_available = boom
        with mock.patch.dict(sys.modules, {name: fake}):
            code, res = self.DW.handle_get("/api/daw/phaseit/status", {}, "tok")
        self.assertEqual((code, res["available"]), (200, False))
        self.assertIn("no grid", res["reason"])

    def test_utf16_doctype_refused_inf_max_files_and_md_escaping(self):
        utf16_als = self.songs / "utf16_xxe.als"
        xml = '<?xml version="1.0" encoding="utf-16"?><!DOCTYPE foo [<!ENTITY x "AAAA">]><Ableton>&x;</Ableton>'
        utf16_als.write_bytes(xml.encode("utf-16"))
        with self.assertRaises(ValueError):
            SD._parse_als(utf16_als)
        code, res = DSD.handle_scan({"folder": str(self.songs), "max_files": float("inf")})
        self.assertEqual((code, res["ok"]), (400, False))
        self.assertNotIn("[", SD._md("[click](javascript:alert(1))"))
        self.assertNotIn("]", SD._md("[click](javascript:alert(1))"))


if __name__ == "__main__":
    unittest.main()
