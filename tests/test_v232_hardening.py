"""Targeted security, edge-case, XML/path-safety, and performance regression tests for v2.3.2 hardening."""
from __future__ import annotations

import json
import math
import os
import socket
import stat
import struct
import sys
import tempfile
import threading
import types
import unittest
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse

import numpy as np

from hypnomix import project as PJ
from hypnomix.app import daw as daw_mod
from hypnomix.create import CreateError, land as land_mod, notes as notes_mod
from hypnomix.create.timemap import TimeMap
from hypnomix.ears import midi as ears_midi
from hypnomix.engineer import masking as masking_mod
from hypnomix.live.oscquery import (
    LiveOSCQuery,
    OSCQueryError,
    ResponseTooLargeError,
    detect_live_transport,
    encode_osc_message,
)
from hypnomix.session import colour as colour_mod, colour_ardour as colour_ardour_mod
from hypnomix.studio import audio_to_midi as a2m


def _minimal_smf_bytes() -> bytes:
    trk = b"\x00\xFF\x2F\x00"
    return b"MThd" + struct.pack(">IHHH", 6, 1, 1, 480) + b"MTrk" + struct.pack(">I", len(trk)) + trk


def _write_minimal_ardour(session_dir: Path, snap_name: str, xml_session_name: str, track_name: str) -> Path:
    from tests import test_ardour
    snap = session_dir / f"{snap_name}.ardour"
    root = ET.fromstring(test_ardour.SESSION)
    root.set("name", xml_session_name)
    first_rt = root.find("./Routes/Route")
    if first_rt is not None:
        first_rt.set("name", track_name)
    ET.indent(root, space="  ")
    snap.write_text(ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n", encoding="utf-8")
    return snap


class TestOscQueryHardening(unittest.TestCase):
    def setUp(self):
        class AdversarialHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                return

            def do_GET(self):
                path = urlparse(self.path).path
                query = urlparse(self.path).query
                if path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:1/secret")
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    return
                if path == "/no-cl-huge":
                    body = json.dumps({"VALUE": ["a" * 2048]}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if path == "/bad-utf8":
                    body = b"\xff\xfe\xfd"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if path == "/bad-json":
                    body = b"{not valid json"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if path == "/list-json":
                    body = b"[1, 2, 3]"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if query == "HOST_INFO":
                    body = json.dumps({"NAME": "Test", "OSC_PORT": True}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if path == "/live/tempo" and query == "VALUE":
                    body = json.dumps({"VALUE": [True]}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                body = b'{"error": "nope"}'
                self.send_response(500)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), AdversarialHandler)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def test_ssrf_and_host_port_validation(self):
        for bad_host in ("169.254.169.254", "example.com", "10.0.0.1"):
            with self.assertRaises(OSCQueryError):
                LiveOSCQuery(host=bad_host, http_port=self.port)
        # Explicit opt-in allows a valid remote host
        remote = LiveOSCQuery(host="example.com", http_port=7120, allow_remote=True)
        self.assertEqual(remote.base_url, "http://example.com:7120")

        for injected in ("", "127.0.0.1@evil.com", "127.0.0.1/path", "127.0.0.1\r\nX: 1", "127.0.0.1?q=1"):
            with self.assertRaises(ValueError):
                LiveOSCQuery(host=injected, http_port=self.port, allow_remote=True)

        for bad_port in (0, -1, 70000, True):
            with self.assertRaises(ValueError):
                LiveOSCQuery(host="127.0.0.1", http_port=bad_port)

        with self.assertRaises(ValueError):
            LiveOSCQuery(host="127.0.0.1", http_port=self.port, timeout=float("nan"))
        with self.assertRaises(ValueError):
            LiveOSCQuery(host="127.0.0.1", http_port=self.port, max_bytes=0)

        v6 = LiveOSCQuery(host="::1", http_port=self.port)
        self.assertEqual(v6.base_url, f"http://[::1]:{self.port}")
        self.assertEqual(detect_live_transport(host="169.254.169.254", oscquery_port=self.port), "abletonosc")

    def test_redirect_size_cap_malformed_json_and_socket_cleanup(self):
        c = LiveOSCQuery(host="127.0.0.1", http_port=self.port, max_bytes=256, timeout=2.0)
        with self.assertRaises(OSCQueryError):
            c.get_node("/redirect")
        with self.assertRaises(ResponseTooLargeError):
            c.get_node("/no-cl-huge")
        with self.assertRaises(OSCQueryError):
            c.get_node("/bad-utf8")
        with self.assertRaises(OSCQueryError):
            c.get_node("/bad-json")
        with self.assertRaises(OSCQueryError):
            c.get_node("/list-json")
        # HTTP 500 error closes socket cleanly (important under -W error::ResourceWarning)
        with self.assertRaises(OSCQueryError):
            c.get_node("/server-error")
        # Boolean OSC_PORT and boolean tempo are ignored cleanly
        self.assertEqual(c.osc_port(), 7121)
        self.assertIsNone(c.get_tempo())

    def test_osc_encoding_and_tempo_validation(self):
        with self.assertRaises(ValueError):
            encode_osc_message("/a\x00b", 1)
        with self.assertRaises(ValueError):
            encode_osc_message("/a", float("nan"))
        with self.assertRaises(ValueError):
            encode_osc_message("/a", float("inf"))
        with self.assertRaises(ValueError):
            encode_osc_message("/a", 2**40)
        with self.assertRaises(ValueError):
            encode_osc_message("/a", 1e39)
        with self.assertRaises(ValueError):
            encode_osc_message("/a", -1e39)
        c = LiveOSCQuery(host="127.0.0.1", http_port=self.port)
        for bad_bpm in (0, -120, float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                c.set_tempo(bad_bpm)

    def test_find_track_one_based_digits_and_zero_based_ints(self):
        c = LiveOSCQuery(host="127.0.0.1", http_port=self.port)
        fake_tracks = [
            {"index": 0, "number": 1, "name": "Lead Vocal", "volume_db": -3.0, "mute": 0, "solo": 0},
            {"index": 1, "number": 2, "name": "Bass", "volume_db": -6.0, "mute": 0, "solo": 0},
        ]
        with mock.patch.object(c, "list_tracks", return_value=fake_tracks):
            self.assertEqual(c.find_track("1")["name"], "Lead Vocal")
            self.assertEqual(c.find_track("2")["name"], "Bass")
            self.assertEqual(c.find_track(0)["name"], "Lead Vocal")
            self.assertEqual(c.find_track(1)["name"], "Bass")
            with self.assertRaises(KeyError):
                c.find_track("99")
            with self.assertRaises(KeyError):
                c.find_track("0")
            with self.assertRaises(KeyError):
                c.find_track(2)

    def test_localhost_dns_loopback_verification(self):
        non_loopback = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        mixed = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 0)),
        ]
        loopback_only = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 0, 0, 0)),
        ]
        with mock.patch.object(socket, "getaddrinfo", return_value=non_loopback):
            with self.assertRaises(OSCQueryError):
                LiveOSCQuery(host="localhost", http_port=self.port)
            # Explicit allow_remote=True opts out of loopback restriction
            remote = LiveOSCQuery(host="localhost", http_port=self.port, allow_remote=True)
            self.assertEqual(remote.host, "localhost")
        with mock.patch.object(socket, "getaddrinfo", return_value=mixed):
            with self.assertRaises(OSCQueryError):
                LiveOSCQuery(host="localhost", http_port=self.port)
        with mock.patch.object(socket, "getaddrinfo", return_value=loopback_only):
            ok_client = LiveOSCQuery(host="localhost", http_port=self.port)
            self.assertEqual(ok_client.host, "localhost")


class TestDettatoAndAudioToMidiHardening(unittest.TestCase):
    def test_transcribe_dettato_handles_malformed_notes_and_cleans_tmpdir(self):
        class WeirdTrack:
            def __init__(self, name, program, is_drum, notes):
                self.name = name
                self.program = program
                self.is_drum = is_drum
                self.notes = notes

        class WeirdResult:
            def __init__(self, tracks, fail_save=False):
                self.tracks = tracks
                self.fail_save = fail_save

            def save_midi(self, path: str) -> None:
                if self.fail_save:
                    raise RuntimeError("disk full")
                Path(path).write_bytes(_minimal_smf_bytes())

        tracks = [
            # 1D single-note array (instead of 2D)
            WeirdTrack("Lead", "bad-prog", False, np.array([-0.1, 0.4, 200.0, 120.0], dtype=np.float32)),
            # Mixed valid and NaN/Inf/malformed rows
            WeirdTrack("Keys", float("nan"), False, [
                [float("nan"), 0.5, 60, 100],
                [0.2, float("inf"), 60, 100],
                [0.2, 0.6, 62, float("nan")],
                "not-a-row",
                [0.1, 0.2],
            ]),
            # 0D / 3D / string notes
            WeirdTrack("ZeroD", 0, False, np.array(1.0)),
            WeirdTrack("ThreeD", 0, False, np.zeros((1, 1, 4))),
            WeirdTrack("StrNotes", 0, False, "bad"),
        ]
        mod = types.ModuleType("dettato")
        mod.transcribe = lambda path: WeirdResult(tracks)
        with mock.patch.dict(sys.modules, {"dettato": mod}):
            midi_bytes, notes = ears_midi.transcribe_dettato("dummy.wav")
            self.assertTrue(midi_bytes.startswith(b"MThd"))
            self.assertEqual(len(notes), 2)
            # Clamped start_s >= 0, pitch <= 127, safe program 0
            self.assertEqual(notes[0][0], 0.0)
            self.assertEqual(notes[0][2], 127)
            self.assertEqual(notes[0][4]["program"], 0)
            self.assertEqual(notes[1][2], 62)

        # Temp directory is cleaned up when save_midi raises
        created_dirs = []
        orig_td = tempfile.TemporaryDirectory

        class SpyTD(orig_td):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                created_dirs.append(Path(self.name))

        mod.transcribe = lambda path: WeirdResult(tracks, fail_save=True)
        with mock.patch.dict(sys.modules, {"dettato": mod}), mock.patch.object(ears_midi.tempfile, "TemporaryDirectory", SpyTD):
            with self.assertRaises(RuntimeError):
                ears_midi.transcribe_dettato("dummy.wav")
        self.assertTrue(created_dirs)
        self.assertFalse(created_dirs[-1].exists())

    def test_audio_to_midi_edge_cases_nan_short_and_unusual_sr(self):
        # Empty & NaN/Inf audio
        self.assertEqual(ears_midi.transcribe_array(np.array([], dtype=np.float32), 44100), [])
        with self.assertRaises(ValueError):
            ears_midi.transcribe_array(np.zeros(100), float("nan"))

        nan_audio = np.array([0.0, float("nan"), float("inf"), -float("inf"), 0.5, -0.5] * 20, dtype=np.float64)
        for mode in ("drums", "melody", "harmony"):
            res = a2m.convert_audio_to_midi_result(nan_audio, 8000, mode=mode, bpm=120.0, use_neural=False)
            self.assertEqual(res["engine"], "builtin")
            self.assertIsInstance(res["notes"], list)

        # Very short clip & low / high non-standard sample rates
        short = 0.5 * np.sin(2 * np.pi * 220.0 * np.arange(32) / 1000.0)
        for sr in (1000, 4000, 8000, 96000):
            hits = a2m.drum_hits(short, sr)
            self.assertEqual(set(hits.keys()), {"kicks", "snares", "hats"})
            sl = a2m.slice_audio_to_midi(short, sr, mode="transients", bpm=120.0)
            self.assertIsInstance(sl["notes"], list)

        # Reject non-finite / bool sr & bpm
        with self.assertRaises(ValueError):
            a2m.convert_audio_to_midi_result(short, float("nan"), mode="melody")
        with self.assertRaises(ValueError):
            a2m.slice_audio_to_midi(short, 44100, bpm=float("inf"))
        with self.assertRaises(ValueError):
            a2m.slice_audio_to_midi(short, True, bpm=120.0)

        # _notes_from_muscriptor skips malformed/non-finite rows cleanly
        ev = a2m._notes_from_muscriptor([
            (0.0, 0.5, 60, 0.8, {"track": "Piano", "is_drum": False}),
            (float("nan"), 0.5, 64, 0.8, {"track": "Piano", "is_drum": False}),
            "bad-item",
        ], bpm=120.0, mode="harmony")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["note"], 60)


class TestMaskingHardeningAndPerf(unittest.TestCase):
    def test_masking_edge_cases_mono_mismatched_silent_nan_single(self):
        sr = 22050
        self.assertFalse(masking_mod.is_return_stem(None))
        self.assertFalse(masking_mod.is_return_stem(""))
        self.assertTrue(masking_mod.is_return_stem("Aux/Return"))
        self.assertTrue(masking_mod.is_return_stem("[FX] Hall"))

        # 1D mono + (N, 1) mono + mismatched lengths + NaN/Inf
        t1 = np.arange(sr * 2) / sr
        t2 = np.arange(int(sr * 1.5)) / sr
        mono_1d = 0.25 * np.sin(2 * np.pi * 1000.0 * t1)
        mono_1d[10] = float("nan")
        mono_1d[11] = float("inf")
        mono_2d = (0.25 * np.sin(2 * np.pi * 1000.0 * t2))[:, None]

        stems = [("Lead Vocal", mono_1d), ("Guitar", mono_2d)]
        col, roles = masking_mod.analyse(stems, sr, role_of={"Lead Vocal": "lead_vocal"})
        self.assertIsInstance(col, list)
        buried = masking_mod.buried_parts(stems, sr, role_of={"Lead Vocal": "lead_vocal"})
        self.assertIsInstance(buried, list)
        deficit = masking_mod.sum_deficit_db(stems, sr)
        self.assertTrue(all(math.isfinite(b["deficit_db"]) for b in deficit["bands"]))

        # All-silent stems, empty stems, single-stem input
        silent = np.zeros((sr, 2), dtype=np.float64)
        self.assertEqual(masking_mod.sum_deficit_db([("A", silent), ("B", silent)], sr)["cancelled"], [])
        self.assertEqual(masking_mod.sum_deficit_db([("A", np.zeros((0, 2))), ("B", silent)], sr)["bands"], [])
        self.assertEqual(masking_mod.analyse([("Solo", silent)], sr)[0], [])
        self.assertEqual(masking_mod.buried_parts([("Solo", silent)], sr), [])

    def test_shared_frames_avoids_redundant_stft_passes(self):
        sr = 22050
        t = np.arange(sr * 3) / sr
        a = np.column_stack([0.3 * np.sin(2 * np.pi * 1500.0 * t)] * 2)
        b = np.column_stack([0.1 * np.sin(2 * np.pi * 1500.0 * t)] * 2)
        stems = [("Lead Vocal", a), ("Guitars", b)]

        # Reference (separate calls)
        ref_col, ref_roles = masking_mod.analyse(stems, sr)
        ref_bur = masking_mod.buried_parts(stems, sr, role_of=ref_roles)
        ref_def = masking_mod.sum_deficit_db(stems, sr)

        orig_bf = masking_mod.band_frames
        calls = []

        def spy_bf(*args, **kwargs):
            calls.append(1)
            return orig_bf(*args, **kwargs)

        with mock.patch.object(masking_mod, "band_frames", side_effect=spy_bf):
            shared = masking_mod.compute_band_frames(stems, sr)
            col, roles = masking_mod.analyse(stems, sr, frames=shared)
            bur = masking_mod.buried_parts(stems, sr, role_of=roles, frames=shared)
            defn = masking_mod.sum_deficit_db(stems, sr, frames=shared)

        # 2 stems computed once + 1 mix computation in sum_deficit_db = 3 calls (instead of 7!)
        self.assertEqual(len(calls), 3)
        self.assertEqual(col, ref_col)
        self.assertEqual(bur, ref_bur)
        self.assertEqual(defn, ref_def)

    def test_return_stem_precision_and_nonpositive_sr_guard(self):
        self.assertFalse(masking_mod.is_return_stem("Guitar FX"))
        self.assertFalse(masking_mod.is_return_stem("Synth FX"))
        self.assertTrue(masking_mod.is_return_stem("Reverberation"))
        self.assertTrue(masking_mod.is_return_stem("Auxiliary"))
        self.assertTrue(masking_mod.is_return_stem("FX Bus"))
        self.assertTrue(masking_mod.is_return_stem("FX Return"))
        self.assertTrue(masking_mod.is_return_stem("FX 1"))
        self.assertTrue(masking_mod.is_return_stem("FX"))

        bf0 = masking_mod.band_frames(np.ones(1024, dtype=np.float64), 0)
        self.assertEqual(bf0.shape, (0, len(masking_mod.BANDS)))
        bf_neg = masking_mod.band_frames(np.ones(1024, dtype=np.float64), -44100)
        self.assertEqual(bf_neg.shape, (0, len(masking_mod.BANDS)))
        stems = [("Lead Vocal", np.ones((1024, 2))), ("Guitar", np.ones((1024, 2)))]
        col, _ = masking_mod.analyse(stems, 0, role_of={"Lead Vocal": "lead_vocal", "Guitar": "guitar"})
        self.assertEqual(col, [])
        self.assertEqual(masking_mod.sum_deficit_db(stems, 0)["bands"], [])


class TestXmlAndPathTraversalHardening(unittest.TestCase):
    def test_land_ardour_escapes_xml_specials_and_blocks_session_name_traversal(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-hardening-") as td:
            root_dir = Path(td)
            sess_dir = root_dir / "session"
            sess_dir.mkdir()
            # Adversarial session name attempting path traversal + XML-special track name
            snap = _write_minimal_ardour(sess_dir, "Song", "../../outside_evil", 'Bass & <Lead> "1"')
            orig_bytes = snap.read_bytes()

            part = notes_mod.Part(
                name='Synth & <Pad> "A"',
                role="synth",
                notes=[notes_mod.Note(0.0, 1.0, 60, 100), notes_mod.Note(1.0, 1.0, 64, 95)],
            )
            mid_src = root_dir / "take1.mid"
            mid_src.write_bytes(_minimal_smf_bytes())
            piece = land_mod.Piece("mid", mid_src, part=part, take=1, tool="chords")
            piece.role = 'synth & <pad>'
            piece.track = 'synth & <pad> "A" (hypnomix)'
            piece.bar0, piece.bar1 = 1, 2
            piece.sec0, piece.sec1 = 0.0, 2.0
            piece.copy_name = "synth bars 1-2.mid"

            tm = TimeMap.constant(120.0, 0.0, 4)
            run = land_mod._LandRun("land", {}, str(root_dir / "out"), 0, 1, [], None, None, False)
            info = land_mod.ardour_plan(snap, [piece], tm, run)
            ok, msg, _ = land_mod.ardour_write(info, run)
            self.assertTrue(ok, msg)

            # Original snapshot must be completely untouched
            self.assertEqual(snap.read_bytes(), orig_bytes)
            # No directory escaped outside sess_dir / "interchange"
            self.assertFalse((root_dir / "outside_evil").exists())
            interchange_root = (sess_dir / "interchange").resolve()
            for _x, dest, _n, _l in info["midi_writes"]:
                dest.resolve().relative_to(interchange_root)
                self.assertTrue(dest.is_file())
            # Written snapshot is valid, parseable XML preserving escaped special chars
            parsed = ET.parse(info["path"]).getroot()
            route_names = [r.get("name") for r in parsed.findall("./Routes/Route")]
            self.assertIn('synth & <pad> "A" (hypnomix)', route_names)

    def test_colour_ardour_sanitizes_interchange_session_name_and_safe_helper(self):
        self.assertEqual(land_mod._safe(".."), "part")
        self.assertEqual(land_mod._safe("."), "part")
        self.assertNotIn("/", land_mod._safe("../evil/path"))
        safe_s = colour_ardour_mod._safe_interchange_name("../../etc/passwd", "Fallback")
        self.assertNotIn("..", Path(safe_s).parts)
        self.assertNotIn("/", safe_s)
        self.assertNotIn("\\", safe_s)

    def test_symlinked_interchange_escape_refused_in_land_and_colour_ardour(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-symlink-hardening-") as td:
            root_dir = Path(td)
            outside = root_dir / "outside_target"
            outside.mkdir()
            sess_dir = root_dir / "session"
            sess_dir.mkdir()
            snap = _write_minimal_ardour(sess_dir, "Song", "Song", "Lead")

            # Symlink sess_dir/interchange -> outside_target
            (sess_dir / "interchange").symlink_to(outside, target_is_directory=True)

            part = notes_mod.Part(
                name="Lead",
                role="synth",
                notes=[notes_mod.Note(0.0, 1.0, 60, 100)],
            )
            mid_src = root_dir / "take1.mid"
            mid_src.write_bytes(_minimal_smf_bytes())
            piece = land_mod.Piece("mid", mid_src, part=part, take=1, tool="chords")
            piece.role = "synth"
            piece.track = "synth (hypnomix)"
            piece.bar0, piece.bar1 = 1, 2
            piece.sec0, piece.sec1 = 0.0, 2.0
            piece.copy_name = "synth bars 1-2.mid"
            tm = TimeMap.constant(120.0, 0.0, 4)
            run = land_mod._LandRun("land", {}, str(root_dir / "out"), 0, 1, [], None, None, False)

            with self.assertRaises(CreateError):
                land_mod.ardour_plan(snap, [piece], tm, run)
            self.assertEqual(list(outside.iterdir()), [])

            # Colour double path also refuses symlinked interchange and writes nothing outside
            proj = PJ.load(snap)
            prop = {
                "id": "colour-1", "part": "Lead", "family": "double",
                "bar0": 1, "bar1": 2, "amount": 0.5, "octave": "auto",
                "role": "lead", "traits": {},
            }
            audio = np.zeros(int(colour_mod.SR * 6), dtype=np.float32)
            with mock.patch.object(ears_midi, "transcribe_array", return_value=[(0.0, 0.5, 60.0, 0.8)]):
                added, notes = colour_ardour_mod.apply_to_session(proj, [prop], {"colour-1"}, parts={"Lead": audio})
            self.assertEqual(added, [])
            self.assertTrue(any("refusing unsafe" in n for n in notes), notes)
            self.assertEqual(list(outside.iterdir()), [])

            # ardour_write re-validates even if interchange becomes a symlink after ardour_plan
            (sess_dir / "interchange").unlink()
            info = land_mod.ardour_plan(snap, [piece], tm, run)
            (sess_dir / "interchange").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(CreateError):
                land_mod.ardour_write(info, run)
            self.assertEqual(list(outside.iterdir()), [])

            # Windows reparse point check via lstat st_reparse_tag
            fake_st = types.SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_reparse_tag=0xA0000003)
            with mock.patch.object(Path, "lstat", return_value=fake_st):
                self.assertIsNone(land_mod._safe_ardour_media_dir(sess_dir, ("interchange", "Song", "midifiles")))
                self.assertIsNone(colour_ardour_mod._safe_interchange_media_dir(sess_dir, ("interchange", "Song", "midifiles")))

    def test_colour_double_skips_nonfinite_notes_and_clamps_bounds(self):
        bad_and_good = [
            (float("nan"), 0.5, 60.0, 0.8),
            (0.0, float("inf"), 60.0, 0.8),
            (0.0, 0.5, float("nan"), 0.8),
            (0.0, 0.5, 60.0, float("-inf")),
            (0.5, 0.5, 60.0, 0.8),
            (0.8, 0.2, 60.0, 0.8),
            (0.0, 0.5, 200.0, 5.0),
            (0.5, 1.0, -5.0, 0.0),
        ]
        audio = np.zeros(int(colour_mod.SR * 6), dtype=np.float32)
        prop = {
            "id": "colour-1", "part": "Lead", "family": "double",
            "bar0": 1, "bar1": 2, "amount": 0.5, "octave": "auto",
            "role": "lead", "traits": {},
        }
        with tempfile.TemporaryDirectory(prefix="hypnomix-colour-nan-") as td:
            root_dir = Path(td)
            # 1) HypnoDAW (.ardour) double path
            sess_dir = root_dir / "session"
            sess_dir.mkdir()
            snap = _write_minimal_ardour(sess_dir, "Song", "Song", "Lead")
            proj_a = PJ.load(snap)
            with mock.patch.object(ears_midi, "transcribe_array", return_value=bad_and_good):
                added_a, notes_a = colour_ardour_mod.apply_to_session(proj_a, [prop], {"colour-1"}, parts={"Lead": audio})
            self.assertEqual(len(added_a), 1, notes_a)
            self.assertTrue(any("2 notes" in n for n in notes_a), notes_a)

            # 2) REAPER (.rpp) double path
            rpp_path = root_dir / "Song.rpp"
            rpp_path.write_text(
                '<REAPER_PROJECT 0.1 "7.86" 1700000000\n'
                '  TEMPO 120 4 4\n'
                '  SAMPLERATE 44100 0 0\n'
                '  <TRACK {00000000-0000-0000-0000-000000000001}\n'
                '    NAME "Lead"\n'
                '    VOLPAN 1 0 -1 -1 1\n'
                '    MUTESOLO 0 0 0\n'
                '    ISBUS 0 0\n'
                '    FX 1\n'
                '  >\n'
                '>\n',
                encoding="utf-8",
            )
            proj_r = PJ.load(rpp_path)
            with mock.patch.object(ears_midi, "transcribe_array", return_value=bad_and_good):
                added_r, notes_r = colour_mod.apply_to_rpp(proj_r, [prop], {"colour-1"}, parts={"Lead": audio})
            self.assertEqual(len(added_r), 1, notes_r)
            self.assertTrue(any("2 notes" in n for n in notes_r), notes_r)


class TestDawAudioToMidiRouteHardening(unittest.TestCase):
    def test_bad_payloads_return_400_never_500(self):
        bad_bodies = [
            [],
            "not-an-object",
            {"action": "convert", "mode": "melody", "samples": [0.0, 0.1], "bpm": "abc"},
            {"action": "convert", "mode": "melody", "samples": [0.0, 0.1], "bpm": float("nan")},
            {"action": "convert", "mode": "melody", "samples": [0.0, 0.1], "bpm": True},
            {"action": "slice", "mode": "transients", "samples": [0.0, 0.1], "max_slices": "xyz"},
            {"action": "slice", "mode": "transients", "samples": [0.0, 0.1], "max_slices": 9999},
            {"action": "convert", "mode": "melody", "samples": "not-a-list", "sr": 44100},
            {"action": "convert", "mode": "melody", "samples": ["bad", "vals"], "sr": 44100},
            {"action": "convert", "mode": "melody", "samples": [0.0, 0.1], "sr": -100},
            {"action": "convert", "mode": "melody", "samples": [0.0, 0.1], "sr": True},
            {"action": "convert", "mode": "melody", "path": 12345},
        ]
        for body in bad_bodies:
            with self.subTest(body=body):
                status, payload = daw_mod.audio_to_midi_post(body)
                self.assertEqual(status, 400, payload)
                self.assertIn("error", payload)


if __name__ == "__main__":
    unittest.main()
