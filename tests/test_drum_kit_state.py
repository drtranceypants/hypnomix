"""Tests for LV2 state restoration (`plugins/<id>/state1/state.ttl`) of the bundled default drum kit on import,
plus opt-in live engine and headless export (`hypnomix9-export`) verification.

To run the opt-in tests, set `HYPNOMIX_EXPORT_RUN=~/hypnomix-daw/hypnomix-daw/session_utils/run` and
`HYPNOMIX_LIVE_ENGINE=~/hypnomix-daw/dist-full/Hypnomix.app/Contents/Resources/engine/bin/hypnomix-engine`.
"""
import gzip
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_als2ardour as TA  # noqa: E402
from hypnomix.project import als2ardour as A  # noqa: E402
from hypnomix.project import drum_kit as DK  # noqa: E402
from hypnomix.project import importer  # noqa: E402

EXPORT_RUN = os.environ.get("HYPNOMIX_EXPORT_RUN", "")
LIVE_ENGINE = os.environ.get("HYPNOMIX_LIVE_ENGINE", "")


def _drum_als(td, track_names=("1-Test Drum Kit",)):
    """Build a minimal Live .als containing only the requested MIDI drum track(s) with GM drum hits."""
    notes = (
        (36, 0.0, 0.25, 110),
        (42, 0.5, 0.25, 100),
        (38, 1.0, 0.25, 110),
        (42, 1.5, 0.25, 100),
        (36, 2.0, 0.25, 110),
        (38, 3.0, 0.25, 110),
    )
    keytracks = "".join(
        f'<KeyTrack Id="{i}"><Notes><MidiNoteEvent Time="{t}" Duration="{d}" Velocity="{v}" OffVelocity="0" '
        f'NoteId="{i + 1}"/></Notes><MidiKey Value="{key}"/></KeyTrack>'
        for i, (key, t, d, v) in enumerate(notes)
    )
    clip = (
        '<MidiClip Id="1" Time="0"><CurrentStart Value="0"/><CurrentEnd Value="4"/><Loop>'
        '<LoopStart Value="0"/><LoopEnd Value="4"/><StartRelative Value="0"/>'
        '<LoopOn Value="false"/></Loop><Name Value="Beat"/><Disabled Value="false"/>'
        f'<Notes><KeyTracks>{keytracks}</KeyTracks></Notes></MidiClip>'
    )
    extras = []
    for idx, name in enumerate(track_names):
        plain = TA._midi(30 + idx, name, 500 + idx * 20)
        a, b = plain.index("<MidiClip"), plain.index("</MidiClip>") + len("</MidiClip>")
        extras.append(plain[:a] + clip + plain[b:])
    als = TA.make_set(td, extra="".join(extras))
    als_root = ET.fromstring(gzip.decompress(als.read_bytes()))
    tracks_el = als_root.find("./LiveSet/Tracks")
    keep = set(track_names)
    for ch in list(tracks_el):
        eff = ch.find("./Name/EffectiveName")
        if ch.tag != "MidiTrack" or eff is None or eff.get("Value") not in keep:
            tracks_el.remove(ch)
    als.write_bytes(gzip.compress(ET.tostring(als_root, encoding="utf-8", xml_declaration=True)))
    return als


def _peak_db(wav_path, start_s=None, end_s=None):
    y, sr = sf.read(str(wav_path), always_2d=True)
    if start_s is not None or end_s is not None:
        i0 = int((start_s or 0.0) * sr)
        i1 = int((end_s if end_s is not None else len(y) / sr) * sr)
        y = y[i0:i1]
    pk = float(np.max(np.abs(y))) if y.size else 0.0
    return 20.0 * float(np.log10(max(pk, 1e-12)))


class DrumKitLv2StateTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_als_drum_track_writes_lv2_state_ttl_and_state_dir(self):
        als_dir = self.tmp / "als"
        als_dir.mkdir()
        als = _drum_als(als_dir)
        out = self.tmp / "DrumSess"
        A.convert(als, out, log=lambda *_: None)

        root = ET.parse(out / "DrumSess.ardour").getroot()
        rt = next(r for r in root.findall("./Routes/Route") if r.get("name") == "1-Test Drum Kit")
        proc = next(p for p in rt.findall("Processor") if p.get("unique-id") == DK.KIT_PLAYER_URI)
        proc_id = proc.get("id")
        lv2 = proc.find("lv2")
        self.assertIsNotNone(lv2)
        self.assertEqual(lv2.get("state-dir"), DK.DEFAULT_STATE_DIR)

        sdir = out / "plugins" / proc_id / DK.DEFAULT_STATE_DIR
        state_ttl = sdir / "state.ttl"
        manifest_ttl = sdir / "manifest.ttl"
        self.assertTrue(state_ttl.is_file())
        self.assertTrue(manifest_ttl.is_file())

        ttl_text = state_ttl.read_text(encoding="utf-8")
        self.assertIn(f"lv2:appliesTo <{DK.KIT_PLAYER_URI}>", ttl_text)
        self.assertIn(f"<{DK.KIT_PLAYER_URI}:sf2file> <../../../externals/default-drum-kit.sf2>", ttl_text)
        self.assertTrue((sdir / "../../../externals/default-drum-kit.sf2").resolve().is_file())

        man_text = manifest_ttl.read_text(encoding="utf-8")
        self.assertIn(f"lv2:appliesTo <{DK.KIT_PLAYER_URI}>", man_text)
        self.assertIn("rdfs:seeAlso <state.ttl>", man_text)

    def test_multiple_drum_tracks_get_distinct_state_dirs(self):
        als_dir = self.tmp / "als"
        als_dir.mkdir()
        als = _drum_als(als_dir, track_names=("Drums A", "Perc Kit B"))
        out = self.tmp / "TwoKits"
        A.convert(als, out, log=lambda *_: None)

        root = ET.parse(out / "TwoKits.ardour").getroot()
        ids = []
        for name in ("Drums A", "Perc Kit B"):
            rt = next(r for r in root.findall("./Routes/Route") if r.get("name") == name)
            proc = next(p for p in rt.findall("Processor") if p.get("unique-id") == DK.KIT_PLAYER_URI)
            self.assertEqual(proc.find("lv2").get("state-dir"), DK.DEFAULT_STATE_DIR)
            pid = proc.get("id")
            ids.append(pid)
            self.assertTrue((out / "plugins" / pid / DK.DEFAULT_STATE_DIR / "state.ttl").is_file())
        self.assertEqual(len(set(ids)), 2)

    def test_generic_importer_writes_lv2_state_ttl(self):
        src = self.tmp / "song.logicx"
        src.mkdir()
        proj = {
            "name": "Beat", "daw": "Test DAW", "source": str(src),
            "bpm": 120.0, "num": 4, "den": 4,
            "tracks": [{
                "name": "Drums", "kind": "midi", "plugins": ["Missing Kit"],
                "midi": [{"name": "Beat", "start": 0.0, "length": 4.0,
                          "notes": [{"start": 0.0, "duration": 0.25, "pitch": 36, "velocity": 100}]}],
            }],
        }
        out = self.tmp / "GenericDrum"
        ard_file, _, _ = importer.convert(proj, out, log=lambda *_: None)
        root = ET.parse(ard_file).getroot()
        rt = next(r for r in root.findall("./Routes/Route") if r.get("name") == "Drums")
        proc = next(p for p in rt.findall("Processor") if p.get("unique-id") == DK.KIT_PLAYER_URI)
        self.assertEqual(proc.find("lv2").get("state-dir"), DK.DEFAULT_STATE_DIR)
        self.assertTrue((out / "plugins" / proc.get("id") / DK.DEFAULT_STATE_DIR / "state.ttl").is_file())

    def test_write_lv2_state_encodes_spaces_and_absolute_paths(self):
        sess = self.tmp / "SpaceSess"
        (sess / "externals").mkdir(parents=True)
        (sess / "externals" / "my kit.sf2").write_bytes(b"RIFF")
        sdir = DK.write_lv2_state(sess, "99", "externals/my kit.sf2")
        ttl = (sdir / "state.ttl").read_text(encoding="utf-8")
        self.assertIn("<../../../externals/my%20kit.sf2>", ttl)

        abs_sf2 = self.tmp / "abs kit.sf2"
        abs_sf2.write_bytes(b"RIFF")
        sdir2 = DK.write_lv2_state(sess, "100", str(abs_sf2))
        ttl2 = (sdir2 / "state.ttl").read_text(encoding="utf-8")
        self.assertIn(f"<{abs_sf2.as_uri()}>", ttl2)

    def test_attach_default_kit_without_session_dir_omits_state_dir(self):
        rt = ET.Element("Route")
        ET.SubElement(rt, "Processor", {"id": "1", "type": "amp"})
        counter = iter(range(10, 20))
        proc = DK.attach_default_kit(rt, lambda: next(counter))
        lv2 = proc.find("lv2")
        self.assertIsNotNone(lv2)
        self.assertIsNone(lv2.get("state-dir"))


@unittest.skipUnless(EXPORT_RUN and os.access(EXPORT_RUN, os.X_OK),
                     "SKIPPED: set HYPNOMIX_EXPORT_RUN to session_utils/run to test hypnomix9-export")
class DrumKitHeadlessExportLiveTest(unittest.TestCase):
    def test_headless_export_renders_audible_drums_and_survives_move(self):
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            als_dir = td / "als"
            als_dir.mkdir()
            als = _drum_als(als_dir)
            sess = td / "DrumExport"
            A.convert(als, sess, log=lambda *_: None)

            wav1 = td / "out.wav"
            r1 = subprocess.run(
                [EXPORT_RUN, "hypnomix9-export", "-o", str(wav1), str(sess), "DrumExport"],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertGreater(_peak_db(wav1), -30.0)
            self.assertGreater(_peak_db(wav1, 0.0, 0.25), -30.0)

            moved = td / "Moved" / "Elsewhere"
            shutil.copytree(sess, moved)
            wav2 = td / "moved.wav"
            r2 = subprocess.run(
                [EXPORT_RUN, "hypnomix9-export", "-o", str(wav2), str(moved), "DrumExport"],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertGreater(_peak_db(wav2), -30.0)


@unittest.skipUnless(LIVE_ENGINE and os.access(LIVE_ENGINE, os.X_OK),
                     "SKIPPED: set HYPNOMIX_LIVE_ENGINE to hypnomix-engine to test live Studio engine")
class DrumKitLiveEngineTest(unittest.TestCase):
    def test_live_engine_plays_and_exports_imported_drum_kit(self):
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            als_dir = td / "als"
            als_dir.mkdir()
            als = _drum_als(als_dir)
            sess = td / "DrumEngine"
            A.convert(als, sess, log=lambda *_: None)

            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            log = open(td / "engine.log", "wb")
            proc = subprocess.Popen(
                [LIVE_ENGINE, "--backend", "None (Dummy)", "--port", str(port), "--no-websockets",
                 str(sess), "DrumEngine"],
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
            url = f"http://127.0.0.1:{port}/mcp"
            try:
                t0 = time.time()
                while time.time() - t0 < 60:
                    if proc.poll() is not None:
                        raise RuntimeError(f"engine exited {proc.returncode}")
                    try:
                        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
                        with urllib.request.urlopen(urllib.request.Request(url, body, {"Content-Type": "application/json"}), timeout=2) as r:
                            if json.loads(r.read()).get("result", {}).get("tools"):
                                break
                    except OSError:
                        time.sleep(0.3)

                def mcp(name, args=None):
                    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                       "params": {"name": name, "arguments": args or {}}}).encode()
                    with urllib.request.urlopen(urllib.request.Request(url, body, {"Content-Type": "application/json"}), timeout=30) as r:
                        res = json.loads(r.read())
                    return json.loads(res["result"]["content"][0]["text"])

                mix_wav = td / "mix.wav"
                mcp("session_export_mix", {"path": str(mix_wav), "wait_ms": 30000})
                self.assertGreater(_peak_db(mix_wav), -30.0)

                mcp("transport_locate_sample", {"sample": 0})
                mcp("transport_play", {})
                max_drum, max_master = -200.0, -200.0
                for _ in range(15):
                    time.sleep(0.1)
                    m = mcp("meters_get", {})
                    for rt in m.get("routes") or []:
                        if rt.get("name") == "1-Test Drum Kit" and rt.get("peakDb") is not None:
                            max_drum = max(max_drum, float(rt["peakDb"]))
                    mst = m.get("master") or {}
                    if mst.get("peakDb") is not None:
                        max_master = max(max_master, float(mst["peakDb"]))
                mcp("transport_stop", {})
                self.assertGreater(max_drum, -30.0)
                self.assertGreater(max_master, -30.0)
                self.assertTrue(mcp("session_save", {}).get("saved"))
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                log.close()


if __name__ == "__main__":
    unittest.main()
