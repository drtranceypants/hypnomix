"""Regression tests for Push 3 backend hardening, SSE/JSON server safety,
Intel/Windows portability, DAW importers, and MCP subprocess flags.
"""

from __future__ import annotations

import ctypes
import gzip
import json
import math
import plistlib
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import push3_bridge as P3B
from hypnomix.app import push3_display as P3D
from hypnomix.app import push3_midi as P3M
from hypnomix.app import push_pedalboard as P3P
from hypnomix.app import server as SRV
from hypnomix.core import tools as TOOLS
from hypnomix.logic import mcp as LMCP
from hypnomix.project import als as ALS
from hypnomix.project import als2ardour as A2A
from hypnomix.project import engine_tools as ETOOLS
from hypnomix.project import import_logic as ILOGIC
from hypnomix.project import import_ptx as IPTX
from hypnomix.project import session_info as SINFO


class _SilentUsbTransport(P3D.UsbBulkTransport):
    backend_name = "mock-usb"

    def probe_devices(self):
        return []

    def open(self):
        return None

    def write_bulk(self, data: bytes, timeout_ms: int = 1000) -> int:
        return len(data)


def _fresh_bridge() -> P3B.Push3Bridge:
    return P3B.Push3Bridge(display_transport=_SilentUsbTransport(), auto_start=False)


def _rec(tag: str, data: bytes, *, cls: int = 0, group: int = 0, index: int = 0, sub: int = 0) -> bytes:
    h = bytearray(36)
    h[0:4] = tag.encode("latin1")[::-1]
    struct.pack_into("<H", h, 6, cls)
    struct.pack_into("<H", h, 0x0A, group)
    struct.pack_into("<I", h, 0x0E, index)
    struct.pack_into("<I", h, 0x12, sub)
    struct.pack_into("<Q", h, 0x1C, len(data))
    return bytes(h) + data


def _make_minimal_logicx(
    root: Path,
    *,
    evsq_data: bytes = b"",
    meta_bytes: bytes | None = None,
    info_bytes: bytes | None = None,
) -> Path:
    bundle = root / "TestSong.logicx"
    alt = bundle / "Alternatives" / "000"
    res = bundle / "Resources"
    alt.mkdir(parents=True, exist_ok=True)
    res.mkdir(parents=True, exist_ok=True)
    body = b"".join([
        _rec("MSeq", b"Song\0" + bytes(40), cls=0x17, group=4),
        _rec("Trak", bytes([1]) + bytes(7) + struct.pack("<I", 0x58) + bytes(45)),
        _rec("EvSq", evsq_data, cls=0x17, group=4),
    ])
    head = bytearray(24)
    head[0:4] = ILOGIC.MAGIC
    struct.pack_into("<I", head, 0x10, len(body))
    (alt / "ProjectData").write_bytes(bytes(head) + body)
    if meta_bytes is None:
        meta_bytes = plistlib.dumps(dict(SampleRate=48000, BeatsPerMinute=120.0))
    (alt / "MetaData.plist").write_bytes(meta_bytes)
    if info_bytes is None:
        info_bytes = plistlib.dumps(dict(LastSavedFrom="10.7"))
    (res / "ProjectInformation.plist").write_bytes(info_bytes)
    return bundle


def _make_minimal_als(path: Path, bpm_str: str) -> Path:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Ableton MajorVersion="5" MinorVersion="11.0_433" Creator="Live 11.3">\n'
        "  <LiveSet>\n"
        "    <Tracks/>\n"
        "    <MasterTrack>\n"
        "      <DeviceChain><Mixer>\n"
        f'        <Tempo><Manual Value="{bpm_str}"/></Tempo>\n'
        "        <TimeSignature><Manual Value=\"201\"/></TimeSignature>\n"
        "      </Mixer></DeviceChain>\n"
        "    </MasterTrack>\n"
        "  </LiveSet>\n"
        "</Ableton>\n"
    ).encode("utf-8")
    path.write_bytes(gzip.compress(xml))
    return path


class TestPush3BridgeValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.bridge = _fresh_bridge()
        self._patcher = mock.patch.object(P3B, "get_bridge", return_value=self.bridge)
        self._patcher.start()

    def tearDown(self) -> None:
        self._patcher.stop()
        self.bridge.stop()

    def test_push_state_rejects_bad_types_without_poisoning_studio_state(self) -> None:
        bad_payloads = [
            {"tempo": "fast"},
            {"tempo": 0},
            {"tempo": -10},
            {"tempo": float("nan")},
            {"tempo": float("inf")},
            {"tempo": True},
            {"device": "not-a-dict"},
            {"device": 123},
            {"device": ["bad"]},
            {"devices": "not-a-list"},
            {"tracks": "not-a-list"},
            {"dj": "not-a-dict"},
            {"selected_device_idx": "abc"},
            {"visualizer_bands": ["bad"]},
            {"visualizer_bands": [float("inf")]},
            {"gr_db": float("nan")},
            {"phase": float("inf")},
            {"transport": "bad"},
        ]
        for body in bad_payloads:
            with self.subTest(body=body):
                code, resp = P3B.handle_post("/api/daw/push/state", body)
                self.assertEqual(code, 400, f"expected 400 for {body}, got {code}: {resp}")
                self.assertFalse(resp.get("ok"))
                json.dumps(resp, allow_nan=False)

        # Studio state must remain intact and healthy after all bad payloads
        sc, st = P3B.handle_get("/api/daw/push/status")
        self.assertEqual(sc, 200)
        self.assertTrue(st["ok"])
        self.assertEqual(self.bridge._studio_state["tempo"], 120.0)
        self.assertIsInstance(self.bridge._studio_state["device"], dict)
        fc, png, ctype = P3B.handle_get("/api/daw/push/frame.png")
        self.assertEqual(fc, 200)
        self.assertEqual(ctype, "image/png")
        self.assertTrue(png.startswith(b"\x89PNG"))

    def test_classify_stompbox_category_handles_non_dict_device(self) -> None:
        for bad in ("string-device", 42, ["x"], None):
            self.assertEqual(P3P.classify_stompbox_category(bad), "eq")
        rgb = P3P.PushPedalboardRenderer().render({"mode": "pedalboard", "device": "string-device"})
        self.assertEqual(rgb.shape, (P3D.DISPLAY_HEIGHT, P3D.DISPLAY_WIDTH, 3))

    def test_push_post_endpoints_return_400_never_500_on_malformed_payloads(self) -> None:
        cases = [
            ("/api/daw/push/frame", {"data_b64": "AAAA", "seq": "bad"}),
            ("/api/daw/push/frame", {"data_b64": 12345}),
            ("/api/daw/push/frame", {"data_b64": "!!!notbase64!!!"}),
            ("/api/daw/push/mode", {"bank": "bad"}),
            ("/api/daw/push/mode", {"bank": float("inf")}),
            ("/api/daw/push/mode", {"selected_device_idx": []}),
            ("/api/daw/push/mode", {"mode": 123}),
            ("/api/daw/push/input", {"kind": "raw_midi", "bytes": 123}),
            ("/api/daw/push/input", {"kind": "raw_midi", "bytes": ["bad"]}),
            ("/api/daw/push/input", {"kind": "external_cc", "cc": "bad"}),
            ("/api/daw/push/input", {"kind": "encoder_touch", "encoder": "bad"}),
            ("/api/daw/push/input", {"kind": "encoder_turn", "encoder": "bad", "steps": 1}),
            ("/api/daw/push/input", {"kind": "encoder_turn", "encoder": 0, "steps": None}),
            ("/api/daw/push/input", {"kind": "jog_wheel", "steps": "bad"}),
            ("/api/daw/push/input", {"kind": "pad", "row": "bad", "col": 0}),
            ("/api/daw/push/input", {"kind": "button", "cc": []}),
            ("/api/daw/push/input", {"kind": "touch_strip", "value": float("nan")}),
            ("/api/daw/push/input", {"kind": "touch_strip", "value": float("inf")}),
            ("/api/daw/push/looper", {"action": "trigger", "slot": "bad"}),
            ("/api/daw/push/looper", {"action": "set_bars", "bars": "bad"}),
            ("/api/daw/push/looper", {"action": "set_input_gain", "input_gain": float("inf")}),
            ("/api/daw/push/looper", {"action": "level", "delta": float("nan")}),
            ("/api/daw/push/looper", {"action": "track_fx", "param": 0, "value": float("inf")}),
            ("/api/daw/push/looper", {"action": "master_fx", "param": 0, "delta": float("nan")}),
            ("/api/daw/push/drum-editor", {"action": "page", "page": "bad"}),
            ("/api/daw/push/drum-editor", {"action": "param", "param": "boom", "value": float("nan")}),
            ("/api/daw/push/drum-editor", {"action": "encoder", "encoder": "bad"}),
            ("/api/daw/push/drum-editor", {"action": "open", "row": "bad", "col": "bad"}),
            ("/api/daw/push/synth", {"action": "octave", "octave": "bad"}),
            ("/api/daw/push/synth", {"action": "patch", "patch_index": "bad"}),
            ("/api/daw/push/synth", {"action": "toggle_editor", "editor_page": "bad"}),
            ("/api/daw/push/visualizer", {"gain": "bad"}),
            ("/api/daw/push/visualizer", {"hue_shift": float("inf")}),
            ("/api/daw/push/visualizer", {"hue_shift": float("nan")}),
            ("/api/daw/push/visualizer", {"decay": float("inf")}),
            ("/api/daw/push/visualizer", {"bands": ["bad"]}),
            ("/api/daw/push/visualizer", {"ripple": {"row": "bad"}}),
            ("/api/daw/push/options", {"index": "bad"}),
            ("/api/daw/push/options", {"preset_index": "bad"}),
            ("/api/daw/push/options", {"dry_wet": float("nan")}),
            ("/api/daw/push/options", {"parallel_mix": float("inf")}),
            ("/api/daw/push/external", {"bind": {"cc": "bad"}}),
            ("/api/daw/push/external", {"simulate_cc": {"value": "bad"}}),
            ("/api/daw/push/external", {"cc_map": "bad"}),
            ("/api/daw/push/touchstrip", {"value": "bad"}),
            ("/api/daw/push/touchstrip", {"value": float("nan")}),
            ("/api/daw/push/touchstrip", {"value": float("inf")}),
            ("/api/daw/push/pedalboard", {"parallel_mix": None}),
            ("/api/daw/push/pedalboard", {"parallel_mix": float("inf")}),
            ("/api/daw/push/pedalboard", {"preset_index": "bad"}),
            ("/api/daw/push/pedalboard", {"dry_wet": float("nan")}),
            ("/api/daw/push/pedalboard", {"options_index": []}),
            ("/api/daw/push/morph", {"x": "bad"}),
            ("/api/daw/push/morph", {"y": float("nan")}),
            ("/api/daw/push/morph", {"z": float("inf")}),
            ("/api/daw/push/review", {"findings": ["not-a-dict"]}),
            ("/api/daw/push/review", {"index": "bad"}),
            ("/api/daw/push/review", {"amount": "bad"}),
            ("/api/daw/push/drummer", {"active_step": "bad"}),
            ("/api/daw/push/drummer", {"swing": float("nan")}),
            ("/api/daw/push/drummer", {"steps": ["bad"] * 16}),
            ("/api/daw/push/mappings", {"mappings": "not-a-dict"}),
            ("/api/daw/push/mappings", {"mappings": [1, 2, 3]}),
            ("/api/daw/push/mappings", {"mpe_pitch_bend_range": "bad"}),
            ("/api/daw/push/live-rig", {"synth": {"octave": "bad"}}),
        ]
        for path, body in cases:
            with self.subTest(path=path, body=body):
                code, resp = P3B.handle_post(path, body)
                self.assertEqual(code, 400, f"{path} with {body} returned {code}: {resp}")
                self.assertFalse(resp.get("ok"))
                json.dumps(resp, allow_nan=False)

    def test_push_visualizer_rejects_non_finite_hue_shift_and_never_emits_nan_json(self) -> None:
        code, resp = P3B.handle_post("/api/daw/push/visualizer", {"hue_shift": float("inf")})
        self.assertEqual(code, 400)
        self.assertFalse(resp["ok"])
        code2, resp2 = P3B.handle_post("/api/daw/push/visualizer", {"hue_shift": float("nan")})
        self.assertEqual(code2, 400)
        self.assertFalse(resp2["ok"])
        # Adding a ripple afterward must succeed and produce strict RFC-8259 JSON
        code3, resp3 = P3B.handle_post("/api/daw/push/visualizer", {"ripple": {"row": 3, "col": 4, "vel": 100}})
        self.assertEqual(code3, 200)
        encoded = json.dumps(resp3, allow_nan=False)
        self.assertNotIn("NaN", encoded)
        self.assertNotIn("Infinity", encoded)

    def test_push_layout_forwards_looper_sublayout_and_returns_status(self) -> None:
        code, resp = P3B.handle_post(
            "/api/daw/push/layout",
            {"layout": "pedalboard", "looper_sublayout": "pure"},
        )
        self.assertEqual(code, 200)
        for key in ("ok", "layout", "mode", "looper_sublayout", "available_layouts", "led_grid", "status"):
            self.assertIn(key, resp)
        self.assertEqual(resp["layout"], "pedalboard")
        self.assertEqual(resp["looper_sublayout"], "pure")
        self.assertEqual(resp["status"]["layout"], "pedalboard")
        self.assertEqual(resp["status"]["looper_sublayout"], "pure")

        code2, resp2 = P3B.handle_post(
            "/api/daw/push/layout",
            {"layout": "looper", "looper_sublayout": "synth"},
        )
        self.assertEqual(code2, 200)
        self.assertEqual(resp2["layout"], "looper_synth")
        self.assertEqual(resp2["looper_sublayout"], "synth")
        self.assertEqual(resp2["status"]["layout"], "looper_synth")

        code3, resp3 = P3B.handle_post(
            "/api/daw/push/layout",
            {"layout": "pedalboard", "looper_sublayout": "bogus"},
        )
        self.assertEqual(code3, 400)
        self.assertFalse(resp3["ok"])


class TestServerSseAndJsonSafety(unittest.TestCase):
    def test_server_json_send_sanitizes_non_finite_floats(self) -> None:
        raw = SRV._json_dumps_safe({"ok": True, "a": 1.5, "b": float("nan"), "c": [float("inf"), float("-inf")]})
        self.assertNotIn("NaN", raw)
        self.assertNotIn("Infinity", raw)
        self.assertEqual(json.loads(raw), {"ok": True, "a": 1.5, "b": None, "c": [None, None]})
        # Also verify circular references still raise ValueError rather than recursing infinitely
        cyc: dict = {}
        cyc["self"] = cyc
        with self.assertRaises(ValueError):
            SRV._json_dumps_safe(cyc)

    def test_push_event_stream_sets_close_connection_and_cleans_up_quickly_on_disconnect(self) -> None:
        bridge = _fresh_bridge()
        handler_done = threading.Event()
        seen_close_flag: list[bool] = []
        base_handler_cls = SRV.make_handler(0)

        class _TrackedHandler(base_handler_cls):
            def push_event_stream(self, q):
                try:
                    return super().push_event_stream(q)
                finally:
                    seen_close_flag.append(bool(self.close_connection))
                    handler_done.set()

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _TrackedHandler)
        srv.daemon_threads = True
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            with mock.patch.object(P3B, "get_bridge", return_value=bridge):
                sock = socket.create_connection(("127.0.0.1", port), timeout=5.0)
                req = (
                    f"GET /api/daw/push/stream?since=latest HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{port}\r\n"
                    f"X-Hypnomix: {SRV.TOKEN}\r\n\r\n"
                ).encode("ascii")
                sock.sendall(req)
                buf = b""
                deadline = time.monotonic() + 3.0
                while b": connected" not in buf and time.monotonic() < deadline:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                self.assertIn(b": connected", buf)
                t0 = time.monotonic()
                sock.close()
                finished = handler_done.wait(timeout=1.5)
                elapsed = time.monotonic() - t0
                self.assertTrue(finished, f"SSE handler did not exit within 1.5s after disconnect")
                self.assertLessEqual(elapsed, 1.5)
                self.assertEqual(seen_close_flag, [True])
        finally:
            srv.shutdown()
            srv.server_close()
            bridge.stop()


class TestPush3PlatformPortability(unittest.TestCase):
    def test_coremidi_packet_step_arm64_vs_x86_64(self) -> None:
        self.assertEqual(P3M._midi_packet_step(3, arch="arm64"), 16)
        self.assertEqual(P3M._midi_packet_step(3, arch="aarch64"), 16)
        self.assertEqual(P3M._midi_packet_step(3, arch="x86_64"), 13)
        self.assertEqual(P3M._midi_packet_step(1, arch="arm64"), 12)
        self.assertEqual(P3M._midi_packet_step(1, arch="x86_64"), 11)
        self.assertEqual(P3M._midi_packet_step(2, arch="arm64"), 12)
        self.assertEqual(P3M._midi_packet_step(2, arch="x86_64"), 12)

        # Build real MIDIPacketList memory buffers for both ABIs and decode 2 packets each
        pkt1 = bytes([0x90, 0x3C, 0x64])
        pkt2 = bytes([0xB0, 0x47, 0x01])
        for arch in ("arm64", "x86_64"):
            step1 = P3M._midi_packet_step(len(pkt1), arch=arch)
            step2 = P3M._midi_packet_step(len(pkt2), arch=arch)
            buf = bytearray(4 + step1 + step2)
            struct.pack_into("<I", buf, 0, 2)
            off = 4
            struct.pack_into("<QH", buf, off, 100, len(pkt1))
            buf[off + 10:off + 10 + len(pkt1)] = pkt1
            off += step1
            struct.pack_into("<QH", buf, off, 200, len(pkt2))
            buf[off + 10:off + 10 + len(pkt2)] = pkt2
            cbuf = ctypes.create_string_buffer(bytes(buf))
            ptr = ctypes.addressof(cbuf)
            self.assertEqual(P3M._parse_midi_packet_list(ptr, arch=arch), [pkt1, pkt2])

    def test_push3_display_skips_libusb0_and_catches_attribute_error(self) -> None:
        probed: list[str] = []

        class _LegacyDll:
            # Simulates a legacy DLL missing libusb_init
            pass

        def _fake_cdll(path: str):
            probed.append(path)
            return _LegacyDll()

        with mock.patch.object(P3D.sys, "platform", "win32"), \
                mock.patch.object(P3D.ctypes.util, "find_library", return_value=None), \
                mock.patch.object(P3D.ctypes, "CDLL", side_effect=_fake_cdll):
            lib = P3D._load_libusb()
            self.assertIsNone(lib)
            self.assertNotIn("libusb0.dll", probed)
            self.assertIn("libusb-1.0.dll", probed)
            # Transport initialization must not crash either
            transport = P3D.LibusbDisplayTransport()
            self.assertIsNone(transport._lib)

    def test_push_pedalboard_windows_fonts_and_pil_fallback(self) -> None:
        tried: list[str] = []

        def _fake_truetype(path: str, size: int):
            tried.append(path)
            raise OSError("missing font")

        with mock.patch.object(P3P.ImageFont, "truetype", side_effect=_fake_truetype), \
                mock.patch.object(P3P.ImageFont, "load_default", return_value="default-font"):
            res = P3P._load_font(12)
            self.assertEqual(res, "default-font")
            self.assertIn(r"C:\Windows\Fonts\segoeui.ttf", tried)
            self.assertIn(r"C:\Windows\Fonts\arial.ttf", tried)
            self.assertIn(r"C:\Windows\Fonts\consola.ttf", tried)

        with mock.patch.object(P3P, "_HAS_PIL", False), \
                mock.patch.object(P3P, "Image", None), \
                mock.patch.object(P3P, "ImageDraw", None), \
                mock.patch.object(P3P, "ImageFont", None):
            self.assertIsNone(P3P._load_font(12))
            renderer = P3P.PushPedalboardRenderer()
            rgb = renderer.render({"mode": "pedalboard"})
            self.assertEqual(rgb.shape, (P3D.DISPLAY_HEIGHT, P3D.DISPLAY_WIDTH, 3))
            png = renderer.render_png({"mode": "pedalboard"})
            self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))


class TestImportersAndMcpHardening(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-swarm133-e-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_import_logic_trailing_16byte_event_no_index_error(self) -> None:
        for ev_type in (0x10, 0x11):
            with self.subTest(ev_type=hex(ev_type)):
                sub = self.tmp / f"ev_{ev_type:02x}"
                sub.mkdir()
                # Exact 16-byte trailing event with no 0xF1 end marker -> o + 0x14 is past len(d)
                ev_data = bytes([ev_type]) + bytes(15)
                bundle = _make_minimal_logicx(sub, evsq_data=ev_data)
                res = ILOGIC.read(bundle)
                self.assertEqual(res["bpm"], 120.0)
                self.assertTrue(any("event(s) of a type" in s for s in res["not_carried"]))

    def test_import_logic_array_plists_no_attribute_error(self) -> None:
        arr_plist = b'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><array/></plist>'
        bundle = _make_minimal_logicx(self.tmp / "arr", meta_bytes=arr_plist, info_bytes=arr_plist)
        res = ILOGIC.read(bundle)
        self.assertEqual(res["bpm"], 120.0)
        self.assertEqual(res["rate"], 48000)
        self.assertIn("version unknown", res["daw"])

    def test_import_logic_invalid_bpm_and_sample_rate_fallback(self) -> None:
        cases = [
            (0.0, 0),
            (-20.0, -48000),
            (float("inf"), 100),
            (float("nan"), 9999999),
            (5000.0, "bad"),
        ]
        for idx, (bpm, sr) in enumerate(cases):
            with self.subTest(bpm=bpm, sr=sr):
                sub = self.tmp / f"badmeta_{idx}"
                meta = plistlib.dumps(dict(BeatsPerMinute=bpm, SampleRate=sr))
                bundle = _make_minimal_logicx(sub, meta_bytes=meta)
                res = ILOGIC.read(bundle)
                self.assertEqual(res["bpm"], 120.0)
                self.assertEqual(res["rate"], 48000)

    def test_import_ptx_rate_path_traversal_and_missing_start(self) -> None:
        outside = self.tmp / "secret.wav"
        sf.write(str(outside), np.zeros((100, 1), dtype=np.float32), 48000)
        sess = self.tmp / "Sess"
        (sess / "Audio Files").mkdir(parents=True)
        good_wav = sess / "Audio Files" / "ok.wav"
        sf.write(str(good_wav), np.zeros((100, 1), dtype=np.float32), 48000)
        escape_link = sess / "Audio Files" / "escape_link.wav"
        try:
            escape_link.symlink_to(outside)
            has_symlink = True
        except OSError:
            has_symlink = False
        ptx = sess / "Sess.ptx"
        ptx.write_bytes(b"\x03" + bytes(63))

        fake_tracks = [
            {"name": "TraversalRel", "index": 0, "region": {"name": "r1", "start": 0, "length": 48000, "file": "../../secret.wav"}},
            {"name": "TraversalAbs", "index": 1, "region": {"name": "r2", "start": 0, "length": 48000, "file": str(outside)}},
            {"name": "MissingStart", "index": 2, "region": {"name": "r3", "length": 48000, "file": "ok.wav"}},
            {"name": "Valid", "index": 3, "region": {"name": "r4", "start": 48000, "length": 48000, "file": "ok.wav"}},
        ]
        if has_symlink:
            fake_tracks.append(
                {"name": "TraversalSym", "index": 4, "region": {"name": "r5", "start": 0, "length": 48000, "file": "escape_link.wav"}}
            )
        fake_dump = {
            "format": "ptx",
            "version": 12,
            "rate": 0,
            "tracks": fake_tracks,
            "miditracks": [],
        }
        with mock.patch.object(ETOOLS, "run", return_value=fake_dump):
            res = IPTX.read(ptx)
        self.assertEqual(res["rate"], 48000)
        by_name = {t["name"]: t for t in res["tracks"]}
        self.assertIsNone(by_name["TraversalRel"]["regions"][0]["file"])
        self.assertIsNone(by_name["TraversalAbs"]["regions"][0]["file"])
        if has_symlink:
            self.assertIsNone(by_name["TraversalSym"]["regions"][0]["file"])
        self.assertEqual(by_name["MissingStart"]["regions"], [])
        self.assertEqual(by_name["Valid"]["regions"][0]["file"], good_wav.resolve())
        self.assertAlmostEqual(by_name["Valid"]["regions"][0]["position"], 1.0)

        for bad_rate in (-48000, float("inf"), float("nan"), 9999999, "bad"):
            with self.subTest(bad_rate=bad_rate):
                with mock.patch.object(ETOOLS, "run", return_value={"rate": bad_rate, "tracks": [], "miditracks": []}):
                    self.assertEqual(IPTX.read(ptx)["rate"], 48000)

    def test_als_and_als2ardour_invalid_bpm_no_zero_division_or_negative_tempo(self) -> None:
        for idx, bad_bpm in enumerate(("0", "-10", "nan", "inf", "5000")):
            with self.subTest(bad_bpm=bad_bpm):
                als_path = _make_minimal_als(self.tmp / f"bad_{idx}.als", bad_bpm)
                proj = ALS.read(als_path)
                self.assertEqual(proj.tempo, 120.0)
                song = A2A.read_set(als_path)
                self.assertEqual(song["tempo"].bpm, 120.0)
                self.assertAlmostEqual(song["tempo"].seconds(4.0), 2.0)

        self.assertEqual(A2A.Tempo(0.0).bpm, 120.0)
        self.assertEqual(A2A.Tempo(-10.0).bpm, 120.0)
        self.assertEqual(A2A.Tempo(float("inf")).bpm, 120.0)
        neg_src = self.tmp / "neg_src"
        neg_src.mkdir()
        neg_als = _make_minimal_als(neg_src / "neg.als", "-10")
        out_dir = self.tmp / "neg_out"
        sess_xml_path, _, _ = A2A.convert(neg_als, out_dir, sr=48000)
        xml_text = sess_xml_path.read_text(encoding="utf-8")
        self.assertIn('npm="120"', xml_text)
        self.assertNotIn('npm="-10"', xml_text)

    def test_als2ardour_sources_sanitizes_windows_reserved_names(self) -> None:
        audio_dir = self.tmp / "audio"
        audio_dir.mkdir()
        srcs = A2A.Sources(audio_dir, 48000, [])
        for reserved in ("CON", "con", "PRN", "AUX", "NUL", "COM1", "COM9", "LPT1", "LPT9", "CON.extra"):
            got = srcs._name(reserved)
            self.assertTrue(got.startswith("_"), f"{reserved!r} should be prefixed, got {got!r}")
        self.assertEqual(srcs._name("CONNECT"), "CONNECT")

    def test_subprocess_no_window_kwargs_als2ardour_and_logic_mcp(self) -> None:
        sentinel = {"creationflags": 0x08000000}
        wav = self.tmp / "sample.wav"
        sf.write(str(wav), np.zeros((100, 1), dtype=np.float32), 48000)

        # 1) als2ardour._probe_seconds
        with mock.patch.object(TOOLS, "no_window_kwargs", return_value=sentinel), \
                mock.patch.object(shutil, "which", return_value="/usr/bin/ffprobe"), \
                mock.patch.object(subprocess, "run") as m_run:
            m_run.return_value = mock.Mock(stdout='{"format":{"duration":"2.5"},"streams":[]}', stderr="", returncode=0)
            self.assertAlmostEqual(A2A._probe_seconds(wav), 2.5)
            self.assertEqual(m_run.call_args.kwargs.get("creationflags"), 0x08000000)

        # 2) als2ardour.Sources._ffmpeg
        audio_dir = self.tmp / "aud_ff"
        audio_dir.mkdir()
        srcs = A2A.Sources(audio_dir, 48000, [])
        with mock.patch.object(TOOLS, "no_window_kwargs", return_value=sentinel), \
                mock.patch.object(shutil, "which", return_value="/usr/bin/ffmpeg"), \
                mock.patch.object(subprocess, "run") as m_run:
            m_run.return_value = mock.Mock(returncode=1)
            srcs._ffmpeg(wav, "sample", [], "sample.wav")
            self.assertEqual(m_run.call_args.kwargs.get("creationflags"), 0x08000000)

        # 3) als2ardour.stretch
        y = np.zeros((100, 1), dtype=np.float32)

        def _fake_rb(cmd, **kwargs):
            sf.write(cmd[-1], y, 48000, subtype="FLOAT")
            return mock.Mock(returncode=0)

        with mock.patch.object(TOOLS, "no_window_kwargs", return_value=sentinel), \
                mock.patch.object(shutil, "which", return_value="/usr/bin/rubberband"), \
                mock.patch.object(subprocess, "run", side_effect=_fake_rb) as m_run:
            A2A.stretch(y, 48000, 1.0)
            self.assertEqual(m_run.call_args.kwargs.get("creationflags"), 0x08000000)

        # 4) logic.mcp.Stdio.open & Stdio.close (taskkill on win32)
        fake_proc = mock.Mock()
        fake_proc.pid = 4242
        fake_proc.stdin = mock.Mock()
        fake_proc.stdout = mock.Mock()
        fake_proc.stderr = mock.Mock()
        fake_proc.stdout.readline.return_value = b""
        fake_proc.stderr.readline.return_value = b""
        fake_proc.wait.side_effect = [subprocess.TimeoutExpired("srv", 3), 0]
        fake_proc.poll.return_value = 0

        client = LMCP.Stdio(["fake-mcp"])
        with mock.patch.object(TOOLS, "no_window_kwargs", return_value=sentinel), \
                mock.patch.object(LMCP.subprocess, "Popen", return_value=fake_proc) as m_popen, \
                mock.patch.object(client, "request", return_value={}), \
                mock.patch.object(client, "notify"):
            client.open()
            self.assertEqual(m_popen.call_args.kwargs.get("creationflags"), 0x08000000)

        with mock.patch.object(TOOLS, "no_window_kwargs", return_value=sentinel), \
                mock.patch.object(LMCP.sys, "platform", "win32"), \
                mock.patch.object(LMCP.subprocess, "run") as m_run:
            client.close()
            self.assertEqual(m_run.call_args.kwargs.get("creationflags"), 0x08000000)

    def test_session_info_rejects_non_finite_tempo_and_sample_rate(self) -> None:
        txt = self.tmp / "info.txt"
        txt.write_text(
            "SESSION NAME:\tDemo\n"
            "SAMPLE RATE:\tInfinity\n"
            "BIT DEPTH:\t24-bit\n"
            "SESSION START TIMECODE:\t00:00:00:00\n"
            "TEMPO:\tInfinity\n"
            "\n"
            "T E M P O\n"
            "TEMPO:\tNaN\n",
            encoding="utf-8",
        )
        self.assertFalse(SINFO._positive("Infinity"))
        self.assertFalse(SINFO._positive("NaN"))
        self.assertFalse(SINFO.extras(txt)["tempo_given"])
        proj = SINFO.read(txt)
        self.assertEqual(proj.tempo, 120.0)
        self.assertEqual(proj.sample_rate, 44100)


if __name__ == "__main__":
    unittest.main()
