"""HypnoDAW's browser sounds (hypnomix/app/daw_sounds.py): the built-in sounds, the folder lists and their caps,
previews, placing at the session's tempo, the other-apps switch and the plug-in names. No engine, no network."""
import io
import os
import shutil
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw as DW
from hypnomix.app import daw_sounds as DS

ROOT = Path(DW.ROOT)


def tone(path, seconds=1.0, rate=44100, level=0.95, channels=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    t = np.arange(int(seconds * rate)) / rate
    y = (np.sin(2 * np.pi * 220 * t) * level).astype("float32")
    sf.write(str(path), np.stack([y] * channels, axis=1) if channels > 1 else y, rate)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hypnomix-sounds-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = {"HYPNOMIX_HOME": str(self.tmp / "hx"), "HYPNOMIX_APP_HOME": str(self.tmp / "app"),
               "HYPNOMIX_SOUNDS_OTHER": "", "HYPNOMIX_PLUGIN_FOLDERS": "", "HYPNOMIX_DAW_UPLOADS": str(self.tmp / "up")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        DS._WALKS.clear()
        self.addCleanup(DS._WALKS.clear)


class BuiltIn(Base):
    def test_a_new_computer_lists_sounds_drums_clips_and_samples(self):
        c = DS.catalogue()["cats"]
        self.assertEqual(len(c["sounds"]), len(DS.SYNTHS))
        self.assertEqual(len([i for i in c["drums"] if i["id"].startswith("gen:")]), len(DS.KITS) * (1 + len(DS.PATTERNS)))
        self.assertEqual(len(c["clips"]), len(DS.CLIPS))
        self.assertEqual(len(c["samples"]), len(DS.KITS) * len(DS.VOICES))
        self.assertEqual((c["proj"], c["user"], c["other"]), ([], [], []))
        ids = [it["id"] for k in ("sounds", "drums", "clips", "samples") for it in c[k]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(it["src"] == "built-in" and it["note"] == DS.BUILT_IN for k in ("sounds", "drums") for it in c[k] if it["id"].startswith("gen:")))

    def test_every_built_in_sound_renders_finite_audible_and_under_the_peak(self):
        c = DS.catalogue()["cats"]
        for k in ("sounds", "drums", "clips", "samples"):
            for it in c[k]:
                if not it["id"].startswith("gen:"):
                    continue                                  # the pack that comes with the app has its own tests
                y, name, _ = DS.render(it["id"], 97)
                self.assertEqual(y.shape[1], 2, it["id"])
                self.assertTrue(np.isfinite(y).all(), it["id"])
                top = float(np.abs(y).max())
                self.assertLessEqual(top, DS.RENDER_PEAK + 1e-4, it["id"])
                self.assertGreater(top, 0.05, it["id"])
                self.assertRegex(name, r"^[\w .()+-]+$")

    def test_a_loop_is_exactly_its_bars_long_at_the_tempo_asked_for(self):
        for bpm in (60, 97.5, 120, 174):
            y, _, loop = DS.render("gen:loop:clean:backbeat", bpm, 2)
            self.assertTrue(loop)
            self.assertAlmostEqual(len(y) / DS.SR, 2 * 4 * 60.0 / bpm, delta=2 / DS.SR)
            y, _, _ = DS.render("gen:synth:pad-chords", bpm)
            self.assertAlmostEqual(len(y) / DS.SR, 4 * 4 * 60.0 / bpm, delta=2 / DS.SR)
        y, _, _ = DS.render("gen:loop:dusty:shuffle", 100, 1)          # twelve steps a bar
        self.assertAlmostEqual(len(y) / DS.SR, 2.4, delta=2 / DS.SR)

    def test_the_same_request_makes_the_same_audio(self):
        a, _, _ = DS.render("gen:loop:punchy:break", 110)
        b, _, _ = DS.render("gen:loop:punchy:break", 110)
        self.assertTrue(np.array_equal(a, b))

    def test_tempo_bars_and_ids_are_checked(self):
        for bad in (0, 20, 500, "fast", float("nan"), None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                DS.render("gen:loop:clean:four", bad)
        for bad in (0, 99, "many"):
            with self.assertRaises(ValueError):
                DS.render("gen:loop:clean:four", 120, bad)
        for bad in ("", "gen:loop:nokit:four", "gen:loop:clean:nopattern", "gen:hit:clean:gong", "gen:synth:x", "gen:clip:x", "gen:kit:x", "gen"):
            with self.assertRaises(ValueError, msg=bad):
                DS.render(bad, 120)

    def test_a_render_is_never_longer_than_its_cap(self):
        y, _, _ = DS.render("gen:synth:pad-chords", 40, 16)             # 16 bars at 40 bpm would be 96 s
        self.assertLessEqual(len(y) / DS.SR, DS.MAX_RENDER_S)


class Folders(Base):
    def test_the_user_library_and_a_pack_are_listed_with_the_packs_licence(self):
        tone(DS.user_dir() / "My riff 90 bpm.wav")
        tone(DS.user_dir() / "Kicks" / "kick deep.wav")
        pack = DS.packs_dir() / "Starter"
        tone(pack / "Drums" / "Loose groove 100bpm.flac")
        tone(pack / "pluck.wav")
        (pack / "pack.json").write_text('{"name": "Starter pack", "licence": "CC0 1.0", "credit": "by its makers"}', encoding="utf-8")
        (pack / "notes.txt").write_text("not audio", encoding="utf-8")
        d = DS.catalogue()
        c = d["cats"]
        self.assertEqual(sorted(it["name"] for it in c["user"]), ["My riff 90 bpm", "kick deep"])
        riff = next(it for it in c["sounds"] if it["name"] == "My riff 90 bpm")
        self.assertEqual((riff["kind"], riff["bpm"], riff["src"]), ("loop", 90.0, "user"))
        self.assertIn("kick deep", [it["name"] for it in c["drums"]])
        groove = next(it for it in c["drums"] if it["name"] == "Loose groove 100bpm")
        self.assertEqual(groove["note"], "CC0 1.0 · by its makers")
        self.assertIn("pluck", [it["name"] for it in c["samples"]])
        self.assertEqual([p for p in d["packs"] if p["name"] != "Starter Hip Hop Drums"], [dict(name="Starter pack", licence="CC0 1.0", credit="by its makers", url="", files=2)])
        self.assertEqual(d["folders"]["user"], str(DS.user_dir()))

    def test_classify(self):
        self.assertEqual(DS.classify("Kicks/boom.wav"), ("drums", False))
        self.assertEqual(DS.classify("Bass/line_120bpm.wav"), ("sounds", True))
        self.assertEqual(DS.classify("fx/whoosh.wav"), ("samples", False))
        self.assertEqual(DS.classify("Drums/anything.wav"), ("drums", False))
        self.assertEqual(DS.classify("keys/chord.caf", loops_root=True), ("sounds", True))
        self.assertEqual(DS.classify("chattering.wav"), ("samples", False))        # "hat" inside a word is not a hi-hat
        self.assertEqual(DS.file_bpm("groove 128 BPM"), 128.0)
        self.assertIsNone(DS.file_bpm("take 2024"))
        self.assertIsNone(DS.file_bpm("999bpm"))

    def test_a_walk_stops_at_its_caps_and_follows_no_link(self):
        root = self.tmp / "many"
        for i in range(12):
            tone(root / ("s%02d.wav" % i), seconds=0.01)
        deep = root
        for i in range(DS.MAX_DEPTH + 2):
            deep = deep / "d"
        tone(deep / "too deep.wav", seconds=0.01)
        tone(root / ".hidden" / "x.wav", seconds=0.01)
        outside = tone(self.tmp / "outside" / "secret.wav", seconds=0.01)
        try:
            os.symlink(outside.parent, root / "link")
            os.symlink(outside, root / "link.wav")
        except OSError:
            pass
        files, cut = DS.walk(root)
        self.assertEqual(len(files), 12)
        self.assertFalse(cut)
        self.assertFalse([f for f in files if "deep" in f or "hidden" in f or "link" in f or "secret" in f])
        with mock.patch.object(DS, "MAX_FILES", 5):
            files, cut = DS.walk(root, fresh=True)
        self.assertEqual((len(files), cut), (5, True))

    def test_a_file_id_only_reaches_inside_the_listed_folders(self):
        f = tone(DS.user_dir() / "a.wav")
        secret = tone(self.tmp / "secret.wav")
        (DS.user_dir() / "notes.txt").write_text("x", encoding="utf-8")
        self.assertEqual(DS.resolve("file:user|a.wav"), f)
        try:
            os.symlink(secret, DS.user_dir() / "out.wav")
        except OSError:
            pass
        for bad in ("file:user|../../secret.wav", "file:user|" + str(secret), "file:user|notes.txt", "file:user|missing.wav",
                    "file:user|out.wav", "file:nowhere|a.wav", "file:proj|a.wav", "file:user|a\x00.wav", "a.wav", ""):
            with self.assertRaises(ValueError, msg=bad):
                DS.resolve(bad)

    def test_the_open_sessions_folder_is_this_project(self):
        sess = self.tmp / "Song"
        tone(sess / "interchange" / "Song" / "audiofiles" / "Take 1.wav")
        tone(sess / "peaks" / "not a sound.wav")
        (sess / "Song.ardour").write_text("<Session/>", encoding="utf-8")
        for given in (sess / "Song.ardour", sess):
            c = DS.catalogue(str(given))["cats"]
            self.assertEqual([it["name"] for it in c["proj"]], ["Take 1"])
            self.assertNotIn("Take 1", [it["name"] for it in c["samples"]])
        self.assertEqual(DS.catalogue(str(self.tmp / "gone" / "x.ardour"))["cats"]["proj"], [])


class OtherApps(Base):
    def test_other_programs_sounds_are_listed_only_after_the_person_says_so(self):
        other = self.tmp / "other"
        tone(other / "Drum Loops" / "Beat 100bpm.wav")
        os.environ["HYPNOMIX_SOUNDS_OTHER"] = str(other) + os.pathsep + str(self.tmp / "not there")
        d = DS.catalogue()
        self.assertEqual(d["other_apps"], {"on": False, "found": ["Other folder 1"]})
        self.assertEqual(d["cats"]["other"], [])
        with self.assertRaises(ValueError):
            DS.resolve("file:ext0|Drum Loops/Beat 100bpm.wav")
        with self.assertRaises(ValueError):
            DS.set_setting("anything_else", True)
        DS.set_setting("other_apps", True)
        d = DS.catalogue()
        self.assertTrue(d["other_apps"]["on"])
        self.assertEqual([it["name"] for it in d["cats"]["other"]], ["Beat 100bpm"])
        self.assertIn("Beat 100bpm", [it["name"] for it in d["cats"]["drums"]])
        self.assertTrue(DS.resolve("file:ext0|Drum Loops/Beat 100bpm.wav").is_file())
        DS.set_setting("other_apps", False)
        self.assertEqual(DS.catalogue()["cats"]["other"], [])

    def test_plug_ins_on_the_disk_are_named_and_nothing_else(self):
        plugs = self.tmp / "plugs"
        for rel in ("VST3/Maker/Wide.vst3", "VST3/Tight.vst3", "Components/Tight.component", "Components/readme.txt", "VST3/Maker/Deeper/Lost.vst3"):
            (plugs / rel).mkdir(parents=True)
        os.environ["HYPNOMIX_PLUGIN_FOLDERS"] = os.pathsep.join([str(plugs / "VST3"), str(plugs / "Components"), str(plugs / "none")])
        got = sorted((p["name"], p["type"]) for p in DS.plugins_on_disk())
        self.assertEqual(got, [("Tight", "AU"), ("Tight", "VST3"), ("Wide", "VST3")])


class HearAndPlace(Base):
    def read(self, raw):
        with wave.open(io.BytesIO(raw)) as w:
            y = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32767.0
            return y, w.getframerate(), w.getnchannels(), w.getnframes()

    def test_a_preview_is_short_and_turned_down(self):
        loud = tone(DS.user_dir() / "long loud.wav", seconds=20, level=1.0, channels=2)
        y, rate, ch, n = self.read(DS.preview("file:user|long loud.wav"))
        self.assertEqual((rate, ch), (44100, 2))
        self.assertLessEqual(n / rate, DS.PREVIEW_S + 0.01)
        self.assertLessEqual(np.abs(y).max(), DS.PREVIEW_PEAK + 1e-3)
        tone(DS.user_dir() / "hi rate.wav", seconds=1, rate=192000)
        y, rate, ch, n = self.read(DS.preview("file:user|hi rate.wav"))
        self.assertLessEqual(rate, DS.PREVIEW_RATE_MAX)
        y, rate, ch, n = self.read(DS.preview("gen:loop:clean:four", 120))
        self.assertLessEqual(np.abs(y).max(), DS.PREVIEW_PEAK + 1e-3)
        self.assertLessEqual(n / rate, DS.PREVIEW_S + 0.01)
        self.assertGreater(len(DS.preview("gen:kit:dusty")), 1000)
        (DS.user_dir() / "broken.wav").write_bytes(b"not a wav at all")
        with self.assertRaises(ValueError):
            DS.preview("file:user|broken.wav")
        self.assertTrue(loud.is_file())

    def test_a_built_in_loop_is_placed_at_the_sessions_tempo_and_rate(self):
        r = DS.place("gen:loop:clean:four", 100, None, None, 48000)
        f = Path(r["path"])
        self.assertEqual(f.parent.parent, self.tmp / "up")
        self.assertRegex(f.parent.name, DW.UPLOAD_SUB)                  # the app's own waiting folder: tidied like dropped files
        info = sf.info(str(f))
        self.assertEqual((info.samplerate, info.channels, info.subtype), (48000, 2, "PCM_24"))
        self.assertEqual(info.frames, round(2 * 4 * 60 / 100 * 48000))
        self.assertEqual(r["name"], "Clean Kit Four on the floor 100bpm")
        self.assertEqual(sf.info(DS.place("gen:hit:clean:kick", 100, None, None, 12345)["path"]).samplerate, DS.SR)

    def test_a_file_is_handed_over_as_it_is_or_stretched_when_its_name_says_its_tempo(self):
        plain = tone(DS.user_dir() / "chord.wav")
        self.assertEqual(DS.place("file:user|chord.wav", 120)["path"], str(plain))
        loop = tone(DS.user_dir() / "riff 90bpm.wav", seconds=2)
        self.assertEqual(DS.place("file:user|riff 90bpm.wav", 90), dict(path=str(loop), name="riff 90bpm", note=""))
        from hypnomix.core import tools
        with mock.patch.object(tools, "rubberband_path", return_value=None):
            r = DS.place("file:user|riff 90bpm.wav", 120)
        self.assertEqual(r["path"], str(loop))
        self.assertIn("not stretched", r["note"])
        if tools.rubberband_path():
            r = DS.place("file:user|riff 90bpm.wav", 120)
            self.assertNotEqual(r["path"], str(loop))
            self.assertAlmostEqual(sf.info(r["path"]).duration, 1.5, delta=0.02)
            self.assertEqual(sf.info(str(loop)).duration, 2.0)          # the person's file is not touched
        r = DS.place("file:user|riff 90bpm.wav", 240 if False else 40)  # more than twice as slow: left alone
        self.assertEqual(r["path"], str(loop))

    def test_the_routes(self):
        code, d = DW.handle_post("/api/daw/sounds/list", {})
        self.assertEqual(code, 200)
        self.assertEqual(sorted(d["cats"]), ["clips", "drums", "other", "proj", "samples", "sounds", "user"])
        self.assertEqual([p["id"] for p in d["places"]], ["proj", "user", "other"])
        self.assertEqual(d["plugins"], [])
        code, raw, ctype = DW.handle_post("/api/daw/sounds/preview", {"id": "gen:hit:clean:snare"})
        self.assertEqual((code, ctype, raw[:4]), (200, "audio/wav", b"RIFF"))
        for path, body in (("/api/daw/sounds/preview", {"id": "file:user|../x.wav"}), ("/api/daw/sounds/preview", {}),
                           ("/api/daw/sounds/place", {"id": "gen:loop:clean:four", "bpm": "x"}),
                           ("/api/daw/sounds/place", {"id": ["gen"]}), ("/api/daw/sounds/settings", {"key": "x", "value": True})):
            r = DW.handle_post(path, body)
            self.assertEqual(r[0], 400, (path, body))
            self.assertIn("error", r[1])
        self.assertIsNone(DW.handle_post("/api/daw/sounds/nothing", {}))


class ThePage(unittest.TestCase):
    def test_the_browser_asks_the_app_and_never_shows_the_practice_lists_beside_an_engine(self):
        br = (ROOT / "js" / "browser.js").read_text(encoding="utf-8")
        live = (ROOT / "js" / "live.js").read_text(encoding="utf-8")
        for route in ("/api/daw/sounds/list", "/api/daw/sounds/preview", "/api/daw/sounds/place", "/api/daw/sounds/settings"):
            self.assertIn(route, br)
        self.assertIn("HX.sounds.fill()", live)
        self.assertIn("'other'", live.split("MOCK_ONLY = ")[1].split(";")[0])
        self.assertIn("X-Hypnomix", br)
        self.assertRegex(br, r"PREVIEW_GAIN = 0\.\d")                    # the page turns a preview down further, never up
        for word in ("instrument_set", "sf2_load", "track_add_midi", "/api/daw/sounds/kit"):
            self.assertIn(word, br)                                      # a kit as an instrument: only beside an engine that has the tools
        self.assertIn("names.every((n) => HX.mcp.tools.includes(n))", br)


class AKitOnATrack(unittest.TestCase):
    """a kit in the Library, double-clicked, with the names engine 0.6.2 really uses: it answers { trackId,
    instrument: { processorId } } and takes the player's name as text (given { uri, name } it makes a silent track)"""
    def test_a_new_drum_track_plays_the_kit_and_is_one_undo(self):
        from tests import _pagejs
        src = (ROOT / "js" / "browser.js").read_text(encoding="utf-8")
        part = "const DK = (HX.drumKit" + src.split("const DK = (HX.drumKit", 1)[1].split("/* after another program's project", 1)[0]
        r = _pagejs.run(self, """
P.load(['util.js', 'store.js', 'engine_job.js']);
const toasts = []; HX.toast = (m) => toasts.push(m); HX.select = () => {}; HX.log = () => {};
HX.reloadKeepingHistory = async () => {};
HX.S.session = { tempo: 120, sampleRate: 48000, tracks: [], returns: [], master: { id: 'master' }, sig: [4, 4] };
HX.S.history = [{ label: 'before', ops: [] }]; HX.S.future = [];
HX.api = { post: async () => ({ path: '/kits/clean.sf2', name: 'Clean Kit', instrument: { uri: 'urn:test:player', name: 'player' } }) };
const S = HX.S;
""" + part + """
const seen = () => ({ tracks: E.tracks.map((t) => [t.name, t.instrument]), labels: HX.S.history.map((h) => h.label) });
run(async () => {
  await DK.newTrack({ id: 'gen:kit:clean' });
  const made = seen(), sf2 = E.callsOf('sf2_load').map((c) => c.args), pid = E.tracks[0].plugins[0].processorId, tid = E.tracks[0].id;
  const entry = HX.S.history[HX.S.history.length - 1];
  await entry.undo(); const undone = E.tracks.length;
  await entry.redo(); const redone = seen().tracks;
  let silent = '';
  try { procId({ trackId: '9', instrument: null }); } catch (e) { silent = e.message; }
  out({ made, sf2, pid: String(pid), tid: String(tid), undone, redone, silent, toasts });
});
""")
        self.assertEqual(r["made"], {"tracks": [["Clean Kit", "urn:test:player"]], "labels": ["before", "New drum track: Clean Kit"]})
        self.assertEqual(r["sf2"], [{"track_id": r["tid"], "processor_id": r["pid"], "path": "/kits/clean.sf2"}])
        self.assertEqual((r["undone"], r["redone"]), (0, [["Clean Kit", "urn:test:player"]]))
        self.assertIn("could not put the drum kit player", r["silent"])
        self.assertTrue(r["toasts"][0].startswith("New drum track: Clean Kit"))
        self.assertIn("{ track_id: t.id, instrument: playerOf(k) }", src)       # and on a silent track that is there already


class AKitAsAnInstrument(Base):
    def test_a_built_in_kit_is_written_once_as_a_soundfont_on_the_drum_keys(self):
        import struct
        code, r = DW.handle_post("/api/daw/sounds/kit", {})
        self.assertEqual((code, r["kit"], r["name"]), (200, "clean", DS.KITS["clean"]["name"]))
        self.assertEqual(r["instrument"], DS.KIT_PLAYER)
        f = Path(r["path"])
        self.assertEqual(f.parent, self.tmp / "hx" / "sounds" / "kits")
        raw = f.read_bytes()
        self.assertLess(len(raw), 2 << 20)
        self.assertEqual((raw[:4], raw[8:12], struct.unpack("<I", raw[4:8])[0]), (b"RIFF", b"sfbk", len(raw) - 8))
        chunks, at = {}, 12
        while at < len(raw):                                             # the three lists and what is in them
            n = struct.unpack("<I", raw[at + 4:at + 8])[0]
            body, sub = raw[at + 12:at + 8 + n], 0
            while sub < len(body):
                m = struct.unpack("<I", body[sub + 4:sub + 8])[0]
                chunks[body[sub:sub + 4].decode()] = body[sub + 8:sub + 8 + m]
                sub += 8 + m + (m & 1)
            at += 8 + n + (n & 1)
        self.assertEqual(len(chunks["shdr"]) // 46, len(DS.KIT_KEYS) + 1)
        self.assertEqual((len(chunks["phdr"]) % 38, len(chunks["inst"]) % 22, len(chunks["igen"]) % 4, len(chunks["ibag"]) % 4), (0, 0, 0, 0))
        banks = sorted(struct.unpack("<H", chunks["phdr"][i * 38 + 22:i * 38 + 24])[0] for i in range(2))
        self.assertEqual(banks, [0, 128])                                # the drum channel, and any other channel
        gens = [struct.unpack("<HH", chunks["igen"][i:i + 4]) for i in range(0, len(chunks["igen"]) - 4, 4)]
        keys = sorted(v & 0xFF for g, v in gens if g == 43)
        self.assertEqual(keys, sorted(k for ks in DS.KIT_KEYS.values() for k in ks))
        self.assertTrue({36, 38, 42, 46} <= set(keys))
        stamp = f.stat().st_mtime_ns
        self.assertEqual(DS.kit_file("gen:kit:clean")["path"], str(f))
        self.assertEqual(f.stat().st_mtime_ns, stamp)                    # written once
        self.assertNotEqual(DS.kit_file("gen:kit:dusty")["path"], str(f))
        for bad in ("gen:kit:nope", "gen:kit:../x", "file:user|a.sf2", "gen:loop:clean:four"):
            self.assertEqual(DW.handle_post("/api/daw/sounds/kit", {"id": bad})[0], 400, bad)

    @unittest.skipUnless(shutil.which("fluidsynth"), "the fluidsynth program is not here")
    def test_a_soundfont_player_plays_the_kit_from_notes(self):
        import struct
        import subprocess
        kit = DS.kit_file("gen:kit:punchy")["path"]
        for channel in (9, 0):
            ev = b"".join(b"\x00" + bytes([0x90 | channel, k, 110]) + b"\x81\x70" + bytes([0x80 | channel, k, 0]) for k in (36, 42, 38, 46))
            trk = ev + b"\x00\xff\x2f\x00"
            mid, out = self.tmp / "t.mid", self.tmp / "o.wav"
            mid.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480) + b"MTrk" + struct.pack(">I", len(trk)) + trk)
            subprocess.run(["fluidsynth", "-ni", "-g", "1", "-F", str(out), "-r", "44100", kit, str(mid)], check=True, capture_output=True, timeout=60)
            y, _ = sf.read(str(out))
            self.assertGreater(float(np.abs(y).max()), 0.1, channel)


class TheStarterPack(unittest.TestCase):
    """The drum pack that comes with the app: listed under Drums, files as the manifest says, neutral names."""

    def setUp(self):
        from hypnomix.app import daw_sounds
        self.S = daw_sounds
        self.pack = daw_sounds.included_dir() / "starter-hip-hop-drums"

    def test_files_match_the_manifest(self):
        import hashlib, json
        man = json.loads((self.pack / "MANIFEST.json").read_text(encoding="utf-8"))
        self.assertRegex(man["source_commit"], r"^[0-9a-f]{40}$")
        files = sorted(p.name for p in (self.pack / "drums").iterdir())
        self.assertEqual(files, sorted(f["file"].split("/")[-1] for f in man["files"]))
        self.assertEqual(len(files), 52)
        total = 0
        for f in man["files"]:
            data = (self.pack / f["file"]).read_bytes()
            self.assertEqual(len(data), f["bytes"], f["file"])
            self.assertEqual(hashlib.sha256(data).hexdigest(), f["sha256"], f["file"])
            total += len(data)
        self.assertEqual(total, man["total_bytes"])
        self.assertLess(total, 2_000_000)
        self.assertIn("Creative Commons 0", (self.pack / "NOTES.txt").read_text(encoding="utf-8"))

    def test_names_are_neutral(self):
        import re
        for p in (self.pack / "drums").iterdir():
            self.assertRegex(p.name, r"^[A-Z][a-z]+( [A-Za-z0-9]+)*\.flac$")
            self.assertIsNone(re.search(r"808|909|707|606|amen|linn|mpc|sp12", p.name, re.I), p.name)

    def test_listed_under_drums_with_its_licence(self):
        cat = self.S.catalogue(None)
        rows = [i for i in cat["cats"]["drums"] if i["id"].startswith("file:inc:starter-hip-hop-drums|")]
        self.assertEqual(len(rows), 52)
        self.assertTrue(all("CC0" in (i.get("note") or "") for i in rows))
        self.assertTrue(any(p.get("name") == "Starter Hip Hop Drums" for p in cat["packs"]))
        wav = self.S.preview(rows[0]["id"])
        self.assertEqual(wav[:4], b"RIFF")


if __name__ == "__main__":
    unittest.main()
