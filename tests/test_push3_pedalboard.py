"""Tests for Ableton Push 3 (+ Push 2) USB Display Driver, MIDI/SysEx Bridge,
Guitar Pedalboard 960x160 LCD Renderer, Looper, DJ Touch FX, and Browser Mirror.
"""

from __future__ import annotations

import base64
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import List, Optional

import numpy as np

from hypnomix.app import daw as DAW
from hypnomix.app.push3_bridge import Push3Bridge
from hypnomix.app.push3_display import (
    ABLETON_VENDOR_ID,
    DISPLAY_HEIGHT,
    DISPLAY_WIDTH,
    FRAME_HEADER,
    FRAME_PAYLOAD_BYTES,
    LINE_STRIDE_BYTES,
    PUSH2_PRODUCT_ID,
    PUSH3_PRODUCT_ID,
    SIGNAL_SHAPING_XOR_BYTES,
    Push3DisplayDriver,
    UsbBulkTransport,
    UsbDeviceInfo,
    decode_push_frame_to_rgb,
    encode_bgr565_to_push_frame,
    encode_rgb_to_push_frame,
    pack_bgr565,
    unpack_bgr565,
)
from hypnomix.app.push3_midi import (
    ENCODER_CCS,
    ENCODER_TOUCH_NOTES,
    LED_CH_BLINK_FAST,
    LED_CH_PULSE_QUARTER,
    LED_CH_SOLID,
    PUSH_MODES,
    Push3MidiBridge,
    PushLooperEngine,
    build_pad_led_message,
    build_sysex_reapply_palette,
    build_sysex_set_display_brightness,
    build_sysex_set_led_color_entry,
    build_sysex_set_midi_mode,
    build_sysex_set_mpe_mode,
    build_sysex_touch_strip_config,
    coords_to_pad_note,
    decode_relative_encoder,
    pad_note_to_coords,
)
from hypnomix.app.push_pedalboard import (
    STOMPBOX_THEMES,
    PushPedalboardRenderer,
    classify_stompbox_category,
)
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"
DAW_CSS = ROOT / "hypnomix" / "app" / "daw" / "css"
DAW_HTML = ROOT / "hypnomix" / "app" / "daw" / "index.html"


class FakeUsbTransport(UsbBulkTransport):
    """Deterministic mock Push 3 USB bulk transport for testing display transfers & reconnect."""

    backend_name = "mock-usb"

    def __init__(self, *, present: bool = True, fail_next_write: bool = False) -> None:
        self.present = present
        self.fail_next_write = fail_next_write
        self._open = False
        self.writes: List[bytes] = []

    @property
    def is_open(self) -> bool:
        return self._open

    def probe_devices(self) -> List[UsbDeviceInfo]:
        if not self.present:
            return []
        return [
            UsbDeviceInfo(
                vendor_id=ABLETON_VENDOR_ID,
                product_id=PUSH3_PRODUCT_ID,
                model="Ableton Push 3",
                backend="mock-usb",
            )
        ]

    def open(self) -> Optional[UsbDeviceInfo]:
        if not self.present:
            self._open = False
            return None
        self._open = True
        return self.probe_devices()[0]

    def close(self) -> None:
        self._open = False

    def write_bulk(self, data: bytes, timeout_ms: int = 1000) -> int:
        if not self._open:
            raise OSError("not open")
        if self.fail_next_write:
            self.fail_next_write = False
            raise OSError("simulated USB disconnect")
        self.writes.append(bytes(data))
        return len(data)


# ── 1. Push 3 / Push 2 RGB565 Frame Encoder & USB Display Driver Tests ───────

class TestPush3DisplayEncoder(unittest.TestCase):
    def test_constants_match_push_spec(self) -> None:
        assert ABLETON_VENDOR_ID == 0x2982
        assert PUSH3_PRODUCT_ID == 0x1969
        assert PUSH2_PRODUCT_ID == 0x1967
        assert DISPLAY_WIDTH == 960
        assert DISPLAY_HEIGHT == 160
        assert LINE_STRIDE_BYTES == 2048
        assert FRAME_PAYLOAD_BYTES == 327_680
        assert len(FRAME_HEADER) == 16
        assert FRAME_HEADER[:4] == bytes([0xFF, 0xCC, 0xAA, 0x88])
        assert FRAME_HEADER[4:] == bytes(12)

    def test_black_frame_is_pure_xor_mask_0xFFE7F3E7(self) -> None:
        black = np.zeros((DISPLAY_HEIGHT, DISPLAY_WIDTH, 3), dtype=np.uint8)
        payload = encode_rgb_to_push_frame(black, include_header=False)
        assert len(payload) == FRAME_PAYLOAD_BYTES
        # Every 4-byte LE word of an all-zero frame XOR 0xFFE7F3E7 == [0xE7, 0xF3, 0xE7, 0xFF]
        assert payload[:16] == SIGNAL_SHAPING_XOR_BYTES * 4
        # Padding bytes at end of line 0 (bytes 1920..2048) are also XORed with the mask
        assert payload[1920:1928] == SIGNAL_SHAPING_XOR_BYTES * 2
        assert payload[-4:] == SIGNAL_SHAPING_XOR_BYTES

    def test_bgr565_bit_order_primary_colors_and_roundtrip(self) -> None:
        rgb = np.zeros((DISPLAY_HEIGHT, DISPLAY_WIDTH, 3), dtype=np.uint8)
        rgb[0, 0] = [255, 0, 0]      # Pure Red   -> 0x001F in BGR565
        rgb[0, 1] = [0, 255, 0]      # Pure Green -> 0x07E0 in BGR565
        rgb[0, 2] = [0, 0, 255]      # Pure Blue  -> 0xF800 in BGR565
        rgb[0, 3] = [255, 255, 255]  # White      -> 0xFFFF in BGR565
        packed = pack_bgr565(rgb)
        assert int(packed[0, 0]) == 0x001F
        assert int(packed[0, 1]) == 0x07E0
        assert int(packed[0, 2]) == 0xF800
        assert int(packed[0, 3]) == 0xFFFF

        wire = encode_rgb_to_push_frame(rgb, include_header=True)
        assert len(wire) == 16 + FRAME_PAYLOAD_BYTES
        assert wire[:16] == FRAME_HEADER
        decoded = decode_push_frame_to_rgb(wire)
        assert decoded.shape == (DISPLAY_HEIGHT, DISPLAY_WIDTH, 3)
        assert list(decoded[0, 0]) == [255, 0, 0]
        assert list(decoded[0, 1]) == [0, 255, 0]
        assert list(decoded[0, 2]) == [0, 0, 255]
        assert list(decoded[0, 3]) == [255, 255, 255]
        assert list(decoded[159, 959]) == [0, 0, 0]

    def test_bgr565_direct_matches_rgb_encoder(self) -> None:
        rng = np.random.default_rng(42)
        rgb = rng.integers(0, 256, size=(DISPLAY_HEIGHT, DISPLAY_WIDTH, 3), dtype=np.uint8)
        p1 = encode_rgb_to_push_frame(rgb)
        p2 = encode_bgr565_to_push_frame(pack_bgr565(rgb))
        assert p1 == p2

    def test_dirty_frame_dedup_usb_transfer_and_disconnect_recovery(self) -> None:
        usb = FakeUsbTransport(present=True)
        drv = Push3DisplayDriver(transport=usb, target_fps=60.0)
        assert drv.connect() is True
        assert drv.status()["connected"] is True
        assert drv.status()["model"] == "Ableton Push 3"

        frame_a = np.full((DISPLAY_HEIGHT, DISPLAY_WIDTH, 3), 24, dtype=np.uint8)
        assert drv.submit_rgb(frame_a) is True
        assert drv.push_now() is True
        # Exactly 2 bulk writes: 16-byte header + 327,680-byte payload
        assert len(usb.writes) == 2
        assert usb.writes[0] == FRAME_HEADER
        assert len(usb.writes[1]) == FRAME_PAYLOAD_BYTES

        # Submitting identical frame should be skipped as clean
        assert drv.submit_rgb(frame_a) is False
        assert drv.push_now() is False
        assert len(usb.writes) == 2
        assert drv.status()["frames_skipped_clean"] >= 1

        # Simulated USB error gracefully disconnects without crashing
        frame_b = np.full((DISPLAY_HEIGHT, DISPLAY_WIDTH, 3), 90, dtype=np.uint8)
        usb.fail_next_write = True
        drv.submit_rgb(frame_b)
        assert drv.push_now() is False
        assert drv.status()["connected"] is False
        assert drv.status()["usb_errors"] == 1

        # Hot-plug reconnect succeeds and pushes next dirty frame cleanly
        assert drv.connect() is True
        drv.submit_rgb(frame_b, force=True)
        assert drv.push_now() is True
        assert drv.status()["connected"] is True
        assert drv.status()["frames_sent"] == 2

    def test_graceful_virtual_fallback_when_no_hardware(self) -> None:
        usb = FakeUsbTransport(present=False)
        drv = Push3DisplayDriver(transport=usb)
        assert drv.connect() is False
        assert drv.status()["connected"] is False
        assert "Virtual" in drv.status()["model"]
        frame = np.zeros((DISPLAY_HEIGHT, DISPLAY_WIDTH, 3), dtype=np.uint8)
        drv.submit_rgb(frame)
        assert drv.push_now() is False
        assert drv.get_latest_rgb().shape == (DISPLAY_HEIGHT, DISPLAY_WIDTH, 3)


# ── 2. Push 3 MIDI / SysEx / 7 Modes / Looper / Custom Mappings Tests ────────

class TestPush3MidiBridge(unittest.TestCase):
    def test_relative_encoder_twos_complement(self) -> None:
        assert decode_relative_encoder(1) == 1
        assert decode_relative_encoder(5) == 5
        assert decode_relative_encoder(63) == 63
        assert decode_relative_encoder(127) == -1
        assert decode_relative_encoder(125) == -3
        assert decode_relative_encoder(65) == -63
        assert decode_relative_encoder(0) == 0
        assert decode_relative_encoder(64) == 0

    def test_pad_note_coordinate_roundtrip(self) -> None:
        assert pad_note_to_coords(36) == (0, 0)
        assert pad_note_to_coords(99) == (7, 7)
        assert pad_note_to_coords(35) is None
        assert pad_note_to_coords(100) is None
        for r in range(8):
            for c in range(8):
                n = coords_to_pad_note(r, c)
                assert pad_note_to_coords(n) == (r, c)

    def test_sysex_builders_valid_framing(self) -> None:
        for msg in (
            build_sysex_set_midi_mode(1),
            build_sysex_set_led_color_entry(127, 238, 58, 68),
            build_sysex_reapply_palette(),
            build_sysex_set_display_brightness(240),
            build_sysex_set_mpe_mode(True, 48),
        ):
            assert msg[0] == 0xF0 and msg[-1] == 0xF7
            assert msg[1:6] == bytes([0x00, 0x21, 0x1D, 0x01, 0x01])
        led_msg = build_pad_led_message(7, 0, 127, LED_CH_BLINK_FAST)
        assert led_msg == bytes([0x90 | LED_CH_BLINK_FAST, coords_to_pad_note(7, 0), 127])

    def test_encoder_touch_turn_shift_fine_and_mpe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sent: List[bytes] = []
            m = Push3MidiBridge(mappings_path=Path(td) / "map.json", midi_out_sink=sent.append)

            # Touch encoder 3 (note 2)
            ev_t = m.handle_midi_message(bytes([0x90, ENCODER_TOUCH_NOTES[2], 127]))
            assert ev_t["kind"] == "encoder_touch" and ev_t["encoder"] == 2 and ev_t["touched"] is True
            assert m.touched_encoders[2] is True
            assert m.last_touched_encoder == 2

            # Turn encoder 3 CW (+2 steps)
            ev_turn = m.handle_midi_message(bytes([0xB0, ENCODER_CCS[2], 2]))
            assert ev_turn["kind"] == "encoder_turn" and ev_turn["steps"] == 2 and ev_turn["delta"] > 0

            # Hold Shift (CC 49) -> fine delta is 1/4 of coarse
            m.handle_midi_message(bytes([0xB0, 49, 127]))
            ev_fine = m.handle_midi_message(bytes([0xB0, ENCODER_CCS[2], 2]))
            assert ev_fine["fine"] is True
            self.assertAlmostEqual(ev_fine["delta"], ev_turn["delta"] * 0.25, places=5)

            # Release touch
            m.handle_midi_message(bytes([0x90, ENCODER_TOUCH_NOTES[2], 0]))
            assert m.touched_encoders[2] is False

            # MPE Poly Aftertouch + Slide CC 74 (ch 2) + Pitch Bend
            ev_at = m.handle_midi_message(bytes([0xA1, 60, 100]))
            assert ev_at["kind"] == "mpe_pressure" and ev_at["pressure"] > 0.7
            ev_sl = m.handle_midi_message(bytes([0xB2, 74, 127]))
            assert ev_sl["kind"] == "mpe_slide" and ev_sl["value"] == 1.0
            ev_pb = m.handle_midi_message(bytes([0xE2, 0x7F, 0x7F]))
            assert ev_pb["kind"] == "mpe_pitch_bend" and ev_pb["value"] > 0.99

            # Handshake emits SysEx + 64 pad LEDs
            m.initialize_hardware_handshake()
            assert len(sent) >= 64 + 5

    def test_context_aware_mode_switching_dj_fx_looper_and_custom_mappings(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mpath = Path(td) / "push3_mappings.json"
            m = Push3MidiBridge(mappings_path=mpath)

            # Context-aware auto-mode switching (all views including review & create)
            assert m.sync_view_context("dj") == "dj"
            assert m.sync_view_context("modular") == "modular"
            assert m.sync_view_context("mixer") == "mixer"
            assert m.sync_view_context("session") == "session"
            assert m.sync_view_context("record") == "looper"
            assert m.sync_view_context("review") == "review"
            assert m.sync_view_context("create") == "drummer"
            assert m.sync_view_context("arrange") == "pedalboard"

            # DJ Mode momentary Touch FX pad engage & release
            m.set_mode("dj")
            n_roll4 = coords_to_pad_note(7, 0)
            ev_on = m.handle_midi_message(bytes([0x90, n_roll4, 120]))
            assert ev_on["kind"] == "dj_pad" and ev_on["action"] == "roll_4"
            assert "roll_4" in m.active_dj_fx
            assert m.pad_led_anim[7][0] == LED_CH_BLINK_FAST
            m.handle_midi_message(bytes([0x80, n_roll4, 0]))
            assert "roll_4" not in m.active_dj_fx

            # Looper Mode full lifecycle + RGB LED states
            m.set_mode("looper")
            s0_note = coords_to_pad_note(7, 0)
            m.handle_midi_message(bytes([0x90, s0_note, 110]))  # empty -> recording
            assert m.looper.slots[0].state == "recording"
            assert m.pad_led_grid[7][0] == "red"
            m.handle_midi_message(bytes([0x90, s0_note, 110]))  # recording -> playing
            assert m.looper.slots[0].state == "playing"
            assert m.pad_led_grid[7][0] == "green"
            m.handle_midi_message(bytes([0x90, s0_note, 110]))  # playing -> overdubbing
            assert m.looper.slots[0].state == "overdubbing"
            assert m.pad_led_grid[7][0] == "amber"
            # Mute slot 0 (row 5 col 0)
            m.handle_midi_message(bytes([0x90, coords_to_pad_note(5, 0), 100]))
            assert m.looper.slots[0].state == "muted"
            assert m.pad_led_anim[7][0] == LED_CH_PULSE_QUARTER
            # Undo back to overdubbing
            m.looper.undo(0)
            assert m.looper.slots[0].state == "overdubbing"
            # Clear selected slot 0 (row 4 col 4 = CLEAR SEL; row 4 cols 0..3 = 1B/2B/4B/8B)
            m.handle_midi_message(bytes([0x90, coords_to_pad_note(4, 4), 100]))
            assert m.looper.slots[0].state == "empty"

            # Custom user mappings persist & reload
            m.update_mappings({"encoder_sensitivity": 1.75, "pads": {"pedalboard:0,0": {"action": "bypass"}}})
            m2 = Push3MidiBridge(mappings_path=mpath)
            assert m2.mappings["encoder_sensitivity"] == 1.75
            assert m2.mappings["pads"]["pedalboard:0,0"]["action"] == "bypass"
            m2.reset_mappings()
            assert m2.mappings["encoder_sensitivity"] == 1.0

    def test_five_creative_push3_power_features(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sent: List[bytes] = []
            m = Push3MidiBridge(mappings_path=Path(td) / "map.json", midi_out_sink=sent.append)

            # 1. Pedalboard Board View toggle (Layout CC 31) + Shift+Enc8 device reorder
            m.set_mode("pedalboard")
            ev_lay = m.handle_midi_message(bytes([0xB0, 31, 127]))
            assert ev_lay["kind"] == "pedalboard_view" and ev_lay["view"] == "board"
            m.handle_midi_message(bytes([0xB0, 49, 127]))  # Shift down
            ev_reord = m.handle_midi_message(bytes([0xB0, ENCODER_CCS[7], 1]))
            assert ev_reord["kind"] == "device_reorder" and ev_reord["direction"] == 1
            m.handle_midi_message(bytes([0xB0, 49, 0]))  # Shift up

            # 2. MPE X/Y/Z Touch-FX Morph Pad
            m.set_mode("morph")
            ev_m = m.handle_midi_message(bytes([0x90, coords_to_pad_note(6, 5), 112]))
            assert ev_m["kind"] == "morph_xy" and ev_m["active"] is True
            assert ev_m["x"] > 0.6 and ev_m["y"] > 0.7 and ev_m["z"] > 0.8
            ev_at = m.handle_midi_message(bytes([0xA0, coords_to_pad_note(6, 5), 127]))
            assert m.morph_state["z"] == 1.0

            # 3. Dynamic Push 3 Touch Strip Ribbon (Pitch Bend ch 0 + Note 12 touch + SysEx 0x17)
            ts_sysex = build_sysex_touch_strip_config(True, True)
            assert ts_sysex[0] == 0xF0 and ts_sysex[6] == 0x17 and ts_sysex[-1] == 0xF7
            m.set_mode("looper")
            assert m.touch_strip["role"] == "tape_speed"
            ev_ts = m.handle_midi_message(bytes([0xE0, 0x7F, 0x7F]))  # full +1.0 -> 2.0x speed
            assert ev_ts["kind"] == "touch_strip" and m.looper.slots[0].speed == 2.0
            m.handle_midi_message(bytes([0x90, 12, 0]))  # release touch strip -> spring back to 1.0x
            assert m.looper.slots[0].speed == 1.0

            # 4. Hands-Free AI Mix Review Approval Mode (A/B, Approve, Decline, Amount %)
            m.set_mode("review")
            ev_ab = m.handle_midi_message(bytes([0x90, coords_to_pad_note(6, 0), 100]))
            assert ev_ab["kind"] == "review_ab" and m.review_state["ab_bypass"] is True
            ev_app = m.handle_midi_message(bytes([0x90, coords_to_pad_note(6, 3), 100]))
            assert ev_app["kind"] == "review_decide" and ev_app["decision"] == "approved"
            ev_amt = m.handle_midi_message(bytes([0xB0, ENCODER_CCS[0], 5]))
            assert ev_amt["kind"] == "review_amount" and m.review_state["amount"] == 85

            # 5. Groove Drummer & Smart Chord-Pack Mode
            m.set_mode("drummer")
            ev_st = m.handle_midi_message(bytes([0x90, coords_to_pad_note(7, 1), 110]))
            assert ev_st["kind"] == "drummer_step" and ev_st["step"] == 1 and ev_st["state"] == 1
            ev_dr = m.handle_midi_message(bytes([0x90, coords_to_pad_note(0, 0), 120]))
            assert ev_dr["kind"] == "drummer_hit" and ev_dr["drum"] == "kick"
            ev_ch = m.handle_midi_message(bytes([0x90, coords_to_pad_note(0, 4), 100]))
            assert ev_ch["kind"] == "drummer_chord" and len(ev_ch["notes"]) >= 3


# ── 3. Server-Side 960x160 Pedalboard Renderer & REST Bridge Tests ───────────

class TestPedalboardRendererAndBridge(unittest.TestCase):
    def test_all_stompbox_categories_and_modes_render_cleanly(self) -> None:
        r = PushPedalboardRenderer()
        samples = [
            ("HypnoDrive Tube", "sat", "sat"),
            ("ACE EQ", "eq", "eq"),
            ("ACE Compressor", "comp", "dynamics"),
            ("Tape Delay", "delay", "mod"),
            ("Shimmer Reverb", "reverb", "reverb"),
            ("The Entrancer", "hx", "entrancer"),
            ("VCO-2 Analog", "modular", "modular"),
            ("Clean Kit Sampler", "inst", "inst"),
            ("Arpeggiator", "midifx", "midifx"),
        ]
        rendered_by_cat = {}
        for name, kind, expected in samples:
            assert classify_stompbox_category({"name": name, "kind": kind}) == expected
            rgb = r.render({
                "mode": "pedalboard",
                "track_name": "Lead Vox",
                "device": {
                    "name": name,
                    "kind": kind,
                    "on": True,
                    "params": [{"n": f"P{i+1}", "v": i * 0.12, "min": 0, "max": 1, "unit": "%"} for i in range(8)],
                },
                "touched_encoders": [i == 2 for i in range(8)],
            })
            assert rgb.shape == (DISPLAY_HEIGHT, DISPLAY_WIDTH, 3)
            assert rgb.dtype == np.uint8
            assert int(rgb.std()) > 10
            rendered_by_cat[expected] = rgb

        # Distinct anodized colorways must produce visually distinct frames
        assert not np.array_equal(rendered_by_cat["sat"], rendered_by_cat["eq"])
        assert not np.array_equal(rendered_by_cat["reverb"], rendered_by_cat["entrancer"])

        # All 10 context-aware modes + Pedalboard multi-pedal board view render valid 960x160 PNGs
        for mode in PUSH_MODES:
            png = r.render_png({"mode": mode, "track_name": "Master"})
            assert png[:8] == b"\x89PNG\r\n\x1a\n"
        png_board = r.render_png({"mode": "pedalboard", "pedalboard": {"view": "board", "parallel_split": True, "parallel_mix": 0.65}})
        assert png_board[:8] == b"\x89PNG\r\n\x1a\n"

    def test_bridge_and_daw_http_routes(self) -> None:
        from hypnomix.app import push3_bridge as P3
        usb = FakeUsbTransport(present=True)
        b = Push3Bridge(display_transport=usb, auto_start=False)
        try:
            probe = b.probe_hardware(smoke_test=True)
            assert probe["ok"] is True and probe["usb_connected"] is True and probe["smoke_pushed"] is True

            # Raw BGR565 browser frame ingestion
            rgb = PushPedalboardRenderer().render({"mode": "pedalboard"})
            bgr565_b64 = base64.b64encode(pack_bgr565(rgb).tobytes()).decode("ascii")
            res = b.ingest_browser_frame({"format": "bgr565", "data_b64": bgr565_b64, "force": True})
            assert res["ok"] is True and res["dirty"] is True
        finally:
            b.stop()

        # Verify daw.py HTTP dispatch hooks work cleanly
        try:
            code, payload = DAW.handle_get("/api/daw/push/status", {"since": "0"}, "tok")
            assert code == 200 and payload["ok"] is True and "modes" in payload
            code_png, png_bytes, ctype = DAW.handle_get("/api/daw/push/frame.png", {}, "tok")
            assert code_png == 200 and ctype == "image/png" and png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
            code_m, st_m = DAW.handle_post("/api/daw/push/mode", {"mode": "looper"})
            assert code_m == 200 and st_m["mode"] == "looper"
            code_l, st_l = DAW.handle_post("/api/daw/push/looper", {"action": "trigger", "slot": 1})
            assert code_l == 200 and st_l["looper"]["slots"][1]["state"] in ("recording", "playing", "overdubbing")
        finally:
            P3._shutdown_singleton()


# ── 4. Browser Canvas Renderer & Mirror JS Tests (Node VM) ───────────────────

class TestBrowserPush3Mirror(unittest.TestCase):
    def test_index_html_and_css_wired_cleanly(self) -> None:
        html = DAW_HTML.read_text(encoding="utf-8")
        assert 'href="css/push_lcd.css"' in html
        assert 'src="js/push_pedalboard.js"' in html
        assert 'src="js/push_bridge.js"' in html
        assert 'id="togPush3"' in html
        assert 'id="btnViewTogglePush3"' in html
        css = (DAW_CSS / "push_lcd.css").read_text(encoding="utf-8")
        assert ".p3-dock" in css and ".p3-lcd-canvas" in css and ".p3-pads-grid" in css
        # Strict CSP: zero innerHTML or eval in our new JS files
        for name in ("push_pedalboard.js", "push_bridge.js"):
            src = (DAW_JS / name).read_text(encoding="utf-8")
            assert ".innerHTML" not in src
            assert "eval(" not in src

    def test_js_canvas_renderer_and_bgr565_packer_parity(self) -> None:
        script = f"""
const fs = require('fs');
const vm = require('vm');
const ops = [];
const fakeImageData = new Uint8ClampedArray(960 * 160 * 4);
// Seed known primary pixels at (0,0)=Red, (1,0)=Green, (2,0)=Blue, (3,0)=White
fakeImageData[0] = 255; fakeImageData[3] = 255;
fakeImageData[5] = 255; fakeImageData[7] = 255;
fakeImageData[10] = 255; fakeImageData[11] = 255;
fakeImageData[12] = 255; fakeImageData[13] = 255; fakeImageData[14] = 255; fakeImageData[15] = 255;

function makeCtx() {{
  const noop = () => {{}};
  return new Proxy({{
    ops,
    createLinearGradient: () => ({{ addColorStop: noop }}),
    createRadialGradient: () => ({{ addColorStop: noop }}),
    fillRect: (...a) => ops.push(['fillRect', a]),
    strokeRect: (...a) => ops.push(['strokeRect', a]),
    fillText: (t, x, y) => {{ if (!Number.isFinite(x) || !Number.isFinite(y)) throw new Error('NaN text'); ops.push(['fillText', t]); }},
    arc: (x, y, r) => {{ if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(r)) throw new Error('NaN arc'); ops.push(['arc']); }},
    getImageData: () => ({{ data: fakeImageData }}),
  }}, {{ get: (t, k) => (k in t ? t[k] : noop), set: (t, k, v) => {{ t[k] = v; return true; }} }});
}}
const canvas = {{ width: 960, height: 160, getContext: () => makeCtx() }};
const ctxObj = {{ window: {{}}, console, Math, Number, String, Array, Object, Uint8Array, Uint16Array }};
ctxObj.window = ctxObj;
vm.createContext(ctxObj);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "push_pedalboard.js"))}, 'utf8'), ctxObj);

const PB = ctxObj.HX.pushPedalboard;
const modes = ['pedalboard', 'dj', 'morph', 'looper', 'modular', 'drummer', 'mpe', 'review', 'mixer', 'session'];
for (const m of modes) {{
  const ok = PB.render(canvas, {{
    mode: m,
    track_name: 'Synth Bass',
    device: {{ name: 'ACE EQ', kind: 'eq', on: true, params: [{{ n: 'Low', v: 3, min: -15, max: 15, unit: 'dB' }}] }},
    touched_encoders: [true, false, false, false, false, false, false, false],
  }});
  if (!ok) throw new Error('render failed for ' + m);
}}
if (!PB.render(canvas, {{ mode: 'pedalboard', pedalboard: {{ view: 'board', parallel_split: true, parallel_mix: 0.6 }} }})) {{
  throw new Error('render failed for pedalboard board view');
}}
const bgr = PB.packCanvasToBgr565(canvas);
const u16 = new Uint16Array(bgr.buffer);
const hitBypass = PB.hitTest(40, 48, {{ mode: 'pedalboard' }});
const hitEnc = PB.hitTest(300, 110, {{ mode: 'pedalboard' }});
const hitTopStrip = PB.hitTest(180, 10, {{ mode: 'pedalboard' }});
console.log(JSON.stringify({{
  byteLen: bgr.byteLength,
  px0: u16[0], px1: u16[1], px2: u16[2], px3: u16[3],
  catSat: PB.classifyCategory({{ name: 'Tube Drive', kind: 'sat' }}),
  catComp: PB.classifyCategory({{ name: 'ACE Compressor' }}),
  catEnt: PB.classifyCategory({{ name: 'The Entrancer' }}),
  hitBypass,
  hitEnc,
  opCount: ops.length,
}}));
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
        out = json.loads(proc.stdout.strip())
        assert out["byteLen"] == 960 * 160 * 2
        # Bit-for-bit parity with Python pack_bgr565!
        assert out["px0"] == 0x001F
        assert out["px1"] == 0x07E0
        assert out["px2"] == 0xF800
        assert out["px3"] == 0xFFFF
        assert out["catSat"] == "sat"
        assert out["catComp"] == "dynamics"
        assert out["catEnt"] == "entrancer"
        assert out["hitBypass"] == {"kind": "bypass"}
        assert out["hitEnc"] == {"kind": "encoder", "index": 2}
        assert out["opCount"] > 200


# ── 5. Expanded Push 3 Ecosystem: Buttons, External Knobs, Layouts, Drum Editor,
#       MPE 24-Pad Drums, 20-Patch MPE Synth, Freeform Looper, Companion & Rainbow ──

class TestPush3ExpandedEcosystem(unittest.TestCase):
    def test_full_buttons_external_knobs_and_virtual_exclusion(self) -> None:
        from hypnomix.app.push3_midi import BUTTON_CCS, CoreMidiPortDiscovery
        assert len(BUTTON_CCS) >= 44
        assert BUTTON_CCS[30] == "setup"
        assert BUTTON_CCS[35] == "convert"
        assert BUTTON_CCS[68] == "capture"
        assert BUTTON_CCS[69] == "lock"

        # DAW virtual / IAC virtual ports excluded by default
        assert CoreMidiPortDiscovery.is_virtual_daw_port("DAW Virtual Out") is True
        assert CoreMidiPortDiscovery.is_virtual_daw_port("DAW Virtual In") is True
        assert CoreMidiPortDiscovery.is_virtual_daw_port("IAC Driver Bus 1") is True
        assert CoreMidiPortDiscovery.is_virtual_daw_port("Ableton Push 3 Port 3") is False
        assert CoreMidiPortDiscovery.classify_port_kind("Ableton Push 3 Port 3") == "push3_ext"
        assert CoreMidiPortDiscovery.classify_port_kind("Akai LPD8") == "external_midi"
        assert CoreMidiPortDiscovery.classify_port_kind("DAW Virtual Out") is None

        with tempfile.TemporaryDirectory() as td:
            mpath = Path(td) / "ext_map.json"
            sent: List[bytes] = []
            m = Push3MidiBridge(mappings_path=mpath, midi_out_sink=sent.append)

            # Hardware button LEDs push cleanly
            m.push_button_leds_to_hardware({"playing": True, "recording": True, "metronome": True})
            assert any(len(pkt) == 3 and pkt[0] == 0xB0 and pkt[1] == 85 for pkt in sent)

            # Jog, Tempo, Swing encoders
            ev_jog = m.handle_midi_message(bytes([0xB0, 80, 1]))
            assert ev_jog["kind"] == "jog_wheel" and ev_jog["steps"] == 1
            ev_tmp = m.handle_midi_message(bytes([0xB0, 14, 2]))
            assert ev_tmp["kind"] in ("tempo_encoder", "tempo_turn") and ev_tmp["steps"] == 2
            ev_swg = m.handle_midi_message(bytes([0xB0, 15, 127]))
            assert ev_swg["kind"] in ("swing_encoder", "swing_turn") and ev_swg["steps"] == -1

            # External knob auto-mapping (Port 3 / USB) & MIDI Learn persistence
            ev_ext0 = m.handle_midi_message(bytes([0xB0, 1, 64]), source_name="Akai LPD8", is_external=True)
            assert ev_ext0["kind"] == "external_knob" and ev_ext0["encoder"] == 0
            ev_ext = m.handle_midi_message(bytes([0xB0, 21, 64]), source_name="Akai LPD8", is_external=True)
            assert ev_ext["kind"] == "external_knob" and ev_ext["encoder"] == 5
            m.external_state["learn_active"] = True
            m.external_state["learn_target"] = "encoder_5"
            ev_lrn = m.handle_midi_message(bytes([0xB2, 99, 100]), source_name="Ableton Push 3 Port 3", is_external=True)
            assert ev_lrn["kind"] == "external_learned"
            assert (ev_lrn["target"] == "encoder_5" or (isinstance(ev_lrn["target"], dict) and ev_lrn["target"].get("target") == "encoder_5"))
            assert m.external_state["learn_active"] is False
            m2 = Push3MidiBridge(mappings_path=mpath)
            saved_ext = m2.mappings["external_cc"]["cc:2:99"]
            assert (saved_ext == "encoder_5" or (isinstance(saved_ext, dict) and saved_ext.get("target") == "encoder_5"))
            assert len(m.status()["recent_midi"]) >= 4

    def test_layouts_drum_hold_editor_live_sources_freeform_and_mpe_synth(self) -> None:
        from hypnomix.app.push3_midi import (
            PUSH_LAYOUTS, LOOPER_MPE_DRUM_PADS, DRUM_EDITOR_PAGES, SYNTH_PATCH_CATALOG,
            SCALE_INTERVALS, DRUM_HOLD_EDIT_SEC,
        )
        assert len(PUSH_LAYOUTS) >= 13
        assert len(LOOPER_MPE_DRUM_PADS) == 24
        assert LOOPER_MPE_DRUM_PADS[(0, 0)]["drum"] == "kick_808"
        assert LOOPER_MPE_DRUM_PADS[(1, 0)]["drum"] == "snare_crisp"
        assert LOOPER_MPE_DRUM_PADS[(2, 0)]["drum"] == "hat_closed"
        assert len(DRUM_EDITOR_PAGES) == 3
        assert sum(len(v) for v in SYNTH_PATCH_CATALOG.values()) == 40
        assert len(SCALE_INTERVALS) >= 10

        with tempfile.TemporaryDirectory() as td:
            m = Push3MidiBridge(mappings_path=Path(td) / "lay.json")

            # Layout switching
            m.set_layout("looper_drums")
            assert m.mode == "looper" and m.looper_sublayout == "drums" and m.layout == "looper_drums"

            # Drum hit + 450ms hold -> opens 3-page Drum Sound Editor
            import time as _t
            ev_hit = m.handle_midi_message(bytes([0x90, coords_to_pad_note(0, 0), 115]))
            assert ev_hit["kind"] == "looper_drum" and ev_hit["drum"] == "kick_808"
            m._drum_hold_start[(0, 0)] = _t.monotonic() - DRUM_HOLD_EDIT_SEC - 0.1
            hold_evs = m.check_looper_holds()
            assert any(e["kind"] == "drum_editor_open" and e["pad_id"] == "kick_808" for e in hold_evs)
            assert m.drum_editor_state["active"] is True

            # Page 0 -> encoder 0 adjusts tune; Page 1 -> encoder 0 adjusts boom
            ev_p0 = m.handle_midi_message(bytes([0xB0, ENCODER_CCS[0], 2]))
            assert ev_p0["kind"] == "drum_editor_param" and ev_p0["param"] == "tune"
            m.set_drum_editor_page(1)
            ev_p1 = m.handle_midi_message(bytes([0xB0, ENCODER_CCS[0], 4]))
            assert ev_p1["kind"] == "drum_editor_param" and ev_p1["param"] == "boom"
            m.close_drum_editor()
            assert m.drum_editor_state["active"] is False

            # Row 3 live switcher: BASS switches to looper_synth + re-tap cycles bass patches
            m.handle_midi_message(bytes([0x90, coords_to_pad_note(3, 1), 100]))
            assert m.looper_sublayout == "synth" and m.synth_state["category"] == "bass"
            p_first = m.synth_state["patch_id"]
            m.handle_midi_message(bytes([0x90, coords_to_pad_note(3, 1), 100]))
            assert m.synth_state["patch_id"] != p_first

            # Scale-locked synth note in looper_synth (rows 0..2) & full 64-pad mpe_synth
            ev_sn = m.handle_midi_message(bytes([0x90, coords_to_pad_note(0, 0), 110]))
            assert ev_sn["kind"] == "synth_note" and ev_sn["pressed"] is True and ev_sn["is_root"] is True
            m.set_layout("mpe_synth")
            assert m.mode == "mpe" and m.layout == "mpe_synth"
            ev_sn64 = m.handle_midi_message(bytes([0x90, coords_to_pad_note(7, 7), 100]))
            assert ev_sn64["kind"] == "synth_note" and ev_sn64["note"] > ev_sn["note"]

            # Freeform looper master cycle & integer multiplier snapping + clear_all reset
            m.set_layout("looper_drums")
            m.looper.set_timing_mode("freeform")
            m.looper.trigger(0, now=2000.0)
            m.looper.trigger(0, now=2004.0)  # 4.0s exact master cycle
            self.assertAlmostEqual(m.looper.master_duration_s, 4.0, delta=0.05)
            assert m.looper.freeform_bpm is not None and m.looper.freeform_bpm > 0
            m.looper.trigger(1, now=2010.0)
            m.looper.trigger(1, now=2017.8)  # ~7.8s -> snaps to 2x (8.0s)
            assert m.looper.slots[1].multiplier == 2
            self.assertAlmostEqual(m.looper.slots[1].duration_s, 8.0, delta=0.05)
            m.looper.clear_all()
            assert m.looper.master_duration_s is None

            # Live Rig preset assigns dedicated sources across all 8 slots
            m.looper.apply_live_rig()
            assert m.looper.slots[0].input_source == "drums"
            assert m.looper.slots[2].input_source == "synth"
            assert m.looper.slots[4].input_source == "input_1"
            assert m.looper.slots[5].input_source == "input_2"

    def test_closeup_options_rainbow_drum_editor_renders_and_rest_routes(self) -> None:
        from hypnomix.app import push3_bridge as P3
        r = PushPedalboardRenderer()

        # Close-up renders across all 5 plugin families + Options overlay + 5 Rainbow styles + 3 Drum Editor pages
        for kind in ("eq", "comp", "sat", "reverb", "entrancer"):
            rgb = r.render({
                "mode": "pedalboard",
                "pedalboard": {"view": "closeup", "options_open": False},
                "device": {"name": f"Test {kind}", "kind": kind, "on": True, "params": [{"n": f"P{i}", "v": 0.5} for i in range(8)]},
            })
            assert rgb.shape == (DISPLAY_HEIGHT, DISPLAY_WIDTH, 3) and int(rgb.std()) > 15
        rgb_opt = r.render({"mode": "pedalboard", "pedalboard": {"view": "single", "options_open": True}})
        assert int(rgb_opt.std()) > 15
        for style in ("spectrum", "spiral", "plasma", "vu", "ripple"):
            rgb_v = r.render({"mode": "visualizer", "visualizer": {"style": style, "ripples": [{"row": 3, "col": 4, "vel": 1.0, "age": 0.2}]}})
            assert int(rgb_v.std()) > 15
        for pg in (0, 1, 2):
            rgb_d = r.render({"mode": "looper", "drum_editor": {"active": True, "pad_id": "kick_808", "pad_label": "808 SUB", "page": pg, "params": {"tune": 4, "boom": 70}}})
            assert int(rgb_d.std()) > 15

        # REST routes (both hyphen & underscore aliases)
        try:
            c1, d1 = DAW.handle_post("/api/daw/push/layout", {"layout": "looper_synth"})
            assert c1 == 200 and d1["layout"] == "looper_synth"
            c2, d2 = DAW.handle_post("/api/daw/push/drum-editor", {"action": "open", "pad_id": "kick_808"})
            assert c2 == 200 and d2["drum_editor"]["active"] is True
            c3, d3 = DAW.handle_post("/api/daw/push/drum_editor", {"action": "param", "pad_id": "kick_808", "param": "boom", "value": 75})
            assert c3 == 200 and d3["drum_editor"]["params"]["boom"] == 75
            c4, d4 = DAW.handle_post("/api/daw/push/drum_editor", {"action": "encoder", "encoder": 0, "delta": 0.1})
            assert c4 == 200 and d4["ok"] is True
            c5, d5 = DAW.handle_post("/api/daw/push/synth", {"action": "patch", "patch_id": "nebula_shimmer"})
            assert c5 == 200 and d5["synth"]["patch_id"] == "nebula_shimmer"
            c6, d6 = DAW.handle_post("/api/daw/push/visualizer", {"style": "plasma", "mirror": True})
            assert c6 == 200 and d6["visualizer"]["style"] == "plasma"
            c7, d7 = DAW.handle_post("/api/daw/push/options", {"options_open": True})
            assert c7 == 200 and d7["pedalboard"]["options_open"] is True
            c8, d8 = DAW.handle_post("/api/daw/push/live_rig", {"layout": "looper_drums"})
            assert c8 == 200 and d8["ok"] is True
            c9, d9 = DAW.handle_get("/api/daw/push/controllers", {}, "tok")
            assert c9 == 200 and "controllers" in d9
        finally:
            P3._shutdown_singleton()

    def test_all_new_studio_js_css_syntax_csp_and_e2e_vm_integration(self) -> None:
        js_files = [
            "mpe_drums.js",
            "mpe_synth.js",
            "looper_audio.js",
            "looper_view.js",
            "push_pedalboard.js",
            "push_bridge.js",
            "controller_companion.js",
            "app.js",
        ]
        for name in js_files:
            p = DAW_JS / name
            assert p.exists(), f"missing {name}"
            subprocess.run(["node", "--check", str(p)], check=True, timeout=_timeouts.scaled(120))
            if name != "app.js":
                src = p.read_text(encoding="utf-8")
                assert ".innerHTML" not in src, f"CSP innerHTML in {name}"
                assert ".outerHTML" not in src, f"CSP outerHTML in {name}"
                assert "eval(" not in src, f"CSP eval in {name}"
                assert "new Function" not in src, f"CSP new Function in {name}"

        for css_name in ("push_lcd.css", "looper_view.css", "controller_companion.css"):
            css = (DAW_CSS / css_name).read_text(encoding="utf-8")
            assert "color-mix(" not in css, f"Safari 15 color-mix in {css_name}"

        html = DAW_HTML.read_text(encoding="utf-8")
        for needle in (
            'href="css/looper_view.css"',
            'href="css/controller_companion.css"',
            'src="js/mpe_drums.js"',
            'src="js/mpe_synth.js"',
            'src="js/looper_audio.js"',
            'src="js/looper_view.js"',
            'src="js/controller_companion.js"',
            'id="tabLooper"',
            'id="viewLooper"',
            'id="viewController"',
            'id="btnControllers"',
        ):
            assert needle in html, f"missing {needle} in index.html"

        # Full cross-module Node VM integration: load mpe_drums + mpe_synth + looper_audio + push_pedalboard together
        script = f"""
const fs = require('fs');
const vm = require('vm');
const noop = () => {{}};
const ctx = {{
  window: {{}},
  console, Math, Number, String, Array, Object, Date, JSON, Set, Map,
  Uint8Array, Uint16Array, Float32Array, Int16Array,
  setTimeout: (fn) => {{ const t = setTimeout(fn, 1); if (t && t.unref) t.unref(); return t; }},
  clearTimeout,
  setInterval: () => 0,
  clearInterval: noop,
  requestAnimationFrame: noop,
  cancelAnimationFrame: noop,
  localStorage: {{ _d: {{}}, getItem(k) {{ return this._d[k] || null; }}, setItem(k, v) {{ this._d[k] = String(v); }}, removeItem(k) {{ delete this._d[k]; }} }},
}};
ctx.window = ctx;
ctx.globalThis = ctx;
vm.createContext(ctx);
for (const fp of {[str(DAW_JS / f) for f in ("mpe_drums.js", "mpe_synth.js", "looper_audio.js", "push_pedalboard.js")]}) {{
  vm.runInContext(fs.readFileSync(fp, 'utf8'), ctx);
}}
const HX = ctx.HX;
if (HX.mpeDrums.PADS.length !== 24) throw new Error('expected 24 drum pads');
if (HX.mpeDrums.KITS.length !== 10) throw new Error('expected 10 drum kits');
if (HX.mpeSynth.getPatchList().length !== 40) throw new Error('expected 40 synth patches');
if (HX.mpeSynth.getPadGrid(3, 8).length !== 24) throw new Error('expected 24 looper synth pads');
if (HX.mpeSynth.getPadGrid(8, 8).length !== 64) throw new Error('expected 64 mpe synth pads');
HX.mpeDrums.setPadParam('kick_808', 'boom', 82);
if (HX.mpeDrums.getPadParams('kick_808').boom !== 82) throw new Error('drum editor boom failed');
HX.looperAudio.applyLiveRigPreset();
const slots = HX.looperAudio.getState().slots;
if (slots[0].assignedSource !== 'drums' || slots[2].assignedSource !== 'synth' || slots[4].assignedSource !== 'input_1') {{
  throw new Error('live rig preset mismatch');
}}
console.log(JSON.stringify({{
  ok: true,
  drums: HX.mpeDrums.PADS.length,
  synths: HX.mpeSynth.getPatchList().length,
  boom: HX.mpeDrums.getPadParams('kick_808').boom,
  rigSources: slots.map((s) => s.assignedSource),
}}));
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
        res = json.loads(proc.stdout.strip())
        assert res["ok"] is True and res["drums"] == 24 and res["synths"] == 40 and res["boom"] == 82
        assert res["rigSources"] == ["drums", "drums", "synth", "synth", "input_1", "input_2", "stereo_1_2", "all"]

    def test_low_latency_events_raw_bgr565_and_dj_8_pedal_rack(self):
        # 1. Python low-latency fast events + raw binary BGR565 ingest
        transport = FakeUsbTransport()
        bridge = Push3Bridge(display_transport=transport, auto_start=False)
        assert bridge.display.stats.target_fps == 60.0

        # Emit an encoder turn and verify events_fast returns only the lightweight event delta
        bridge.handle_input({"kind": "encoder_turn", "encoder": 2, "steps": 3})
        ev_res = bridge.events_fast(since_seq=0)
        assert ev_res["ok"] is True
        assert ev_res["event_seq"] >= 1
        assert any(e.get("kind") == "encoder_turn" and e.get("encoder") == 2 for e in ev_res["events"])
        assert bridge.events_fast(since_seq=ev_res["event_seq"])["events"] == []

        # Raw 307,200-byte BGR565 ingest (zero base64/JSON)
        raw_frame = bytes(DISPLAY_WIDTH * DISPLAY_HEIGHT * 2)
        r1 = bridge.ingest_raw_bgr565(raw_frame, client_id="tab-a", seq=5, force=True)
        assert r1["ok"] is True and r1["dirty"] is True
        r_stale = bridge.ingest_raw_bgr565(raw_frame, client_id="tab-a", seq=4, force=True)
        assert r_stale["dropped_stale"] is True
        with self.assertRaises(ValueError):
            bridge.ingest_raw_bgr565(b"\x00" * 100)

        # 2. JS DJ Mode 8 pre-loaded guitar pedals + Detail Screen labels & hitTest
        script = f"""
const fs = require('fs');
const vm = require('vm');
const ctx = {{ window: {{}}, console, Math, Number, String, Array, Object, Date, JSON, Uint8Array, Uint16Array }};
ctx.window = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "push_pedalboard.js"))}, 'utf8'), ctx);
const PB = ctx.HX.pushPedalboard;
if (!Array.isArray(PB.DJ_PEDALS) || PB.DJ_PEDALS.length !== 8) throw new Error('expected 8 DJ pedals');
const names = PB.DJ_PEDALS.map((p) => p.name);
const ent = {{ filter_pos: -0.5, washout: 0.4, reverb_mix: 0.3, reverb_size: 0.8, reverb_mode: 'shimmer', delay_mix: 0.2, pump_depth: 0.5, saturation: 0.25, gate_depth: 0.1, trance: 0.6 }};
const ovLabels = PB.resolveTopEncoderLabels({{ mode: 'dj', djState: ent, dj_detail_idx: -1 }});
const detLabels = PB.resolveTopEncoderLabels({{ mode: 'dj', djState: ent, dj_detail_idx: 2 }});
const hOpen = PB.hitTest(300, 90, {{ mode: 'dj', dj_detail_idx: -1 }});
const hBack = PB.hitTest(50, 36, {{ mode: 'dj', dj_detail_idx: 2 }});
const hTog = PB.hitTest(770, 36, {{ mode: 'dj', dj_detail_idx: 2 }});
const hRst = PB.hitTest(880, 36, {{ mode: 'dj', dj_detail_idx: 2 }});
console.log(JSON.stringify({{
  names,
  ov0: ovLabels[0],
  det2: detLabels[2],
  hOpen, hBack, hTog, hRst,
}}));
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
        out = json.loads(proc.stdout.strip())
        assert out["names"] == ["FILTER", "WASHOUT", "REVERB", "DELAY", "PUMP", "DRIVE", "GATE", "TRANCE"]
        assert out["ov0"]["n"] == "FILTER" and out["ov0"]["v"] == "LP 50%"
        assert out["det2"]["n"] == "MODE" and out["det2"]["v"] == "SHIM"
        assert out["hOpen"] == {"kind": "dj_pedal_open", "index": 2}
        assert out["hBack"] == {"kind": "dj_pedal_back"}
        assert out["hTog"] == {"kind": "dj_pedal_toggle", "index": 2}
        assert out["hRst"] == {"kind": "dj_pedal_reset", "index": 2}

    def test_wait_events_fast_sse_wakeup(self):
        import threading
        import time

        transport = FakeUsbTransport()
        bridge = Push3Bridge(display_transport=transport, auto_start=False)
        # 1. Idle timeout path must never raise AttributeError (regression for _looper_hold_start typo)
        idle = bridge.wait_events_fast(since_seq=bridge.midi._event_seq, timeout=0.06)
        assert idle["ok"] is True
        assert idle["events"] == []

        # 2. Event emitted from another thread wakes wait_events_fast immediately
        start_seq = bridge.midi._event_seq
        t_fire = [0.0]

        def _fire():
            time.sleep(0.03)
            t_fire[0] = time.monotonic()
            bridge.handle_input({"kind": "encoder_turn", "encoder": 0, "steps": 1})

        th = threading.Thread(target=_fire, daemon=True)
        th.start()
        res = bridge.wait_events_fast(since_seq=start_seq, timeout=2.0)
        elapsed_ms = (time.monotonic() - t_fire[0]) * 1000.0
        th.join(timeout=1.0)
        assert res["ok"] is True
        assert len(res["events"]) >= 1
        assert res["events"][-1]["kind"] == "encoder_turn"
        assert elapsed_ms < 250.0

    def test_left_scroll_encoder_presets_bass_octave_arm_overdub_and_clickfree_loop(self):
        with tempfile.TemporaryDirectory() as td:
            m = Push3MidiBridge(mappings_path=Path(td) / "scroll.json")

            # 1. Push 3 real left/browse scroll encoder (CC 70) & CC 15 in looper_drums cycle 10 Drum Kits
            m.set_layout("looper_drums")
            assert m.drum_editor_state["kit"] == "modern_club"
            ev_kit = m.handle_midi_message(bytes([0xB0, 70, 1]))
            assert ev_kit["kind"] == "drum_editor_kit" and ev_kit["kit"] == "trap_808"
            ev_kit2 = m.handle_midi_message(bytes([0xB0, 15, 1]))
            assert ev_kit2["kind"] == "drum_editor_kit" and ev_kit2["kit"] == "organic_lofi"

            # 2. Selecting Bass category auto-tunes octave to 1 (deep bass range); CC 70 cycles Bass presets (MPE + Classic)
            ev_bass = m.select_synth_category("bass")
            assert ev_bass["octave"] == 1 and m.synth_state["octave"] == 1
            m.set_layout("looper_synth")
            ev_p1 = m.handle_midi_message(bytes([0xB0, 70, 1]))
            assert ev_p1["kind"] == "synth_patch" and ev_p1["patch_id"] == "reese_neuro"
            ev_p0 = m.handle_midi_message(bytes([0xB0, 70, 127]))
            assert ev_p0["kind"] == "synth_patch" and ev_p0["patch_id"] == "sub_808_glide"
            # Switch to lead restores melodic octave 3
            ev_lead = m.select_synth_category("lead")
            assert ev_lead["octave"] == 3 and m.synth_state["octave"] == 3

            # 3. ARM on an existing playing loop enters overdubbing (NEVER stops/deletes!)
            m.looper.trigger(0)  # recording
            m.looper.trigger(0)  # playing (has_audio=True, layers=1)
            assert m.looper.slots[0].state == "playing" and m.looper.slots[0].has_audio is True
            sd_ov = m.looper.arm(0)
            assert sd_ov["state"] == "overdubbing" and sd_ov["has_audio"] is True and sd_ov["layers"] == 2
            # Tapping ARM again cleanly returns to playing
            sd_pl = m.looper.arm(0)
            assert sd_pl["state"] == "playing" and sd_pl["has_audio"] is True

        # 4. JS verification: ARM overdub on existing loop + MPE/Classic preset counts + bass octave + click-free loop seam
        script = f"""
const fs = require('fs');
const vm = require('vm');
const ctx = {{ window: {{}}, console, Math, Number, String, Array, Object, Date, JSON, Float32Array, Uint8Array, Uint16Array, Map, Set, setTimeout, clearTimeout, setInterval, clearInterval }};
ctx.window = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
for (const fp of {[str(DAW_JS / f) for f in ("mpe_drums.js", "mpe_synth.js", "looper_audio.js")]}) {{
  vm.runInContext(fs.readFileSync(fp, 'utf8'), ctx);
}}
const HX = ctx.HX;
const patches = HX.mpeSynth.getPatchList();
const mpeCount = patches.filter((p) => p.mpe === true).length;
const classicCount = patches.filter((p) => p.mpe === false).length;
HX.mpeSynth.selectCategory('bass');
const bassOct = HX.mpeSynth.getScaleConfig().octave;
HX.mpeSynth.selectCategory('lead');
const leadOct = HX.mpeSynth.getScaleConfig().octave;

// Record L1 -> playing -> ARM L1 -> must overdub (not wipe/stop!)
HX.looperAudio.clearAll();
HX.looperAudio.tap(0);
HX.looperAudio.tap(0);
const beforeArm = HX.looperAudio.getState().slots[0];
const afterArm = HX.looperAudio.arm(0);
const afterArm2 = HX.looperAudio.arm(0);

console.log(JSON.stringify({{
  totalPatches: patches.length,
  mpeCount,
  classicCount,
  drumKits: HX.mpeDrums.KITS.length,
  bassOct,
  leadOct,
  beforeState: beforeArm.state,
  afterArmState: afterArm.state,
  afterArmLayers: afterArm.layers,
  afterArmHasAudio: afterArm.has_audio,
  afterArm2State: afterArm2.state,
}}));
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
        out = json.loads(proc.stdout.strip())
        assert out["totalPatches"] == 40 and out["mpeCount"] == 20 and out["classicCount"] == 20
        assert out["drumKits"] == 10
        assert out["bassOct"] == 1 and out["leadOct"] == 3
        assert out["beforeState"] == "playing"
        assert out["afterArmState"] == "overdubbing" and out["afterArmHasAudio"] is True and out["afterArmLayers"] >= 2
        assert out["afterArm2State"] == "playing"

    def test_first_loop_manual_stop_never_pads_trailing_silence(self):
        # Verify that stopping L1 manually at 3.2 bars (e.g. 7.25s at 106 BPM when 4B grid = 9.05s)
        # cuts right at captured duration with ZERO trailing silence padded!
        script = f"""
const fs = require('fs');
const vm = require('vm');
let fakeNow = 1000;
const ctx = {{
  window: {{}}, console, Math, Number, String, Array, Object, Date, JSON,
  Float32Array, Uint8Array, Uint16Array, Map, Set,
  performance: {{ now: () => fakeNow }},
  setTimeout, clearTimeout, setInterval, clearInterval,
}};
ctx.window = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "looper_audio.js"))}, 'utf8'), ctx);
const L = ctx.HX.looperAudio;
L.clearAll();
L.setTimingMode('grid');
L.setTempo(106);
L.setBars(4);
L.tap(0); // start recording L1 at t=1000ms
fakeNow += 7250; // user plays 7.25s (~3.2 bars at 106 BPM) and hits stop!
L.tap(0); // finalize manual stop
const s = L.getState().slots[0];
console.log(JSON.stringify({{ state: s.state, durSec: s.durationSec }}));
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
        out = json.loads(proc.stdout.strip())
        assert out["state"] == "playing"
        assert 7.0 <= out["durSec"] <= 7.5, f"Expected ~7.25s (zero silence padding), got {out['durSec']}s"

    def test_looper_page_right_expands_audio_tracks_and_page_left_slides(self):
        midi = Push3MidiBridge()
        midi.set_mode("looper", manual=True)
        assert len(midi.looper.slots) == 8
        assert midi.looper.slot_offset == 0

        # Page Right (CC 63) reveals track 9 pre-routed to IN 1 live audio input
        ev1 = midi.handle_midi_message(bytes([0xB0, 63, 127]))
        assert ev1["kind"] == "looper_page"
        assert ev1["direction"] == "right"
        assert ev1["created"] is True
        assert ev1["slot_count"] == 9
        assert ev1["slot_offset"] == 1
        assert midi.looper.slots[8].input_source == "input_1"
        assert midi.looper.slots[8].source_label == "IN 1"

        # Page Right again reveals track 10 (L3..L10 visible)
        ev2 = midi.handle_midi_message(bytes([0xB0, 63, 127]))
        assert ev2["slot_count"] == 10
        assert ev2["slot_offset"] == 2
        assert midi.looper.visible_slot_index(7) == 9

        # Row 7 col 7 pad (note 99) must target slot 9 (L10), NOT slot 7
        ev_pad = midi.handle_midi_message(bytes([0x90, 99, 100]))
        assert ev_pad["slot"] == 9
        assert midi.looper.slots[9].state == "recording"

        # Page Left (CC 62) slides back without deleting created tracks
        ev_l = midi.handle_midi_message(bytes([0xB0, 62, 127]))
        assert ev_l["kind"] == "looper_page"
        assert ev_l["direction"] == "left"
        assert ev_l["slot_offset"] == 1
        assert ev_l["slot_count"] == 10

        # HTTP /api/daw/push/looper page_right / page_left parity
        bridge = Push3Bridge()
        bridge.midi.set_mode("looper", manual=True)
        r_right = bridge.handle_looper({"action": "page_right", "input_source": "input_2"})
        assert r_right["ok"] is True
        assert r_right["looper"]["slot_count"] == 9
        assert r_right["looper"]["slot_offset"] == 1
        assert r_right["looper"]["slots"][8]["input_source"] == "input_2"
        r_left = bridge.handle_looper({"action": "page_left"})
        assert r_left["looper"]["slot_offset"] == 0
        assert r_left["looper"]["slot_count"] == 9

    def test_push3_scale_button_opens_lcd_scale_selector(self):
        midi = Push3MidiBridge()
        midi.set_mode("looper", manual=True)
        assert midi.synth_state["scale_menu_open"] is False

        # Scale button (CC 58) opens interactive LCD Scale Selector
        ev_open = midi.handle_midi_message(bytes([0xB0, 58, 127]))
        assert ev_open["kind"] == "synth_scale_menu"
        assert ev_open["open"] is True
        assert midi.synth_state["scale_menu_open"] is True

        # Upper display button 0 (CC 20) sets root C, re-tap toggles C#
        ev_r1 = midi.handle_midi_message(bytes([0xB0, 20, 127]))
        assert ev_r1["kind"] == "synth_scale"
        assert ev_r1["root"] == "C"
        ev_r2 = midi.handle_midi_message(bytes([0xB0, 20, 127]))
        assert ev_r2["root"] == "C#"

        # Lower display button 2 (CC 104) selects Dorian; button 6 (CC 108) toggles In-Key/Chromatic
        ev_sc = midi.handle_midi_message(bytes([0xB0, 104, 127]))
        assert ev_sc["scale"] == "dorian"
        ev_ik = midi.handle_midi_message(bytes([0xB0, 108, 127]))
        assert ev_ik["in_key"] is False

        # Scroll wheel (CC 70) cycles scales while Scale Selector is open
        ev_wheel = midi.handle_midi_message(bytes([0xB0, 70, 1]))
        assert ev_wheel["kind"] == "synth_scale"
        assert ev_wheel["scale"] != "dorian"

        # Upper display button 7 (CC 27) closes Scale Selector
        ev_close = midi.handle_midi_message(bytes([0xB0, 27, 127]))
        assert ev_close["kind"] == "synth_scale_menu"
        assert ev_close["open"] is False
        assert midi.synth_state["scale_menu_open"] is False

        # Verify push_pedalboard.js renders encoder labels & hit-tests Scale Selector
        script = f"""
const fs = require('fs');
const vm = require('vm');
const ctx = {{ window: {{}}, console, Math, Number, String, Array, Object, Date, JSON }};
ctx.window = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "push_pedalboard.js"))}, 'utf8'), ctx);
const PB = ctx.HX.pushPedalboard;
const st = {{ mode: 'looper', synth: {{ scale_menu_open: true, root: 'A', scale: 'minor', in_key: true, octave: 3 }} }};
const labels = PB.resolveTopEncoderLabels(st);
const hitRoot = PB.hitTest(30, 62, st);
const hitScale = PB.hitTest(40, 96, st);
const hitInKey = PB.hitTest(780, 148, st);
const hitClose = PB.hitTest(910, 32, st);
console.log(JSON.stringify({{ labels, hitRoot, hitScale, hitInKey, hitClose }}));
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
        out = json.loads(proc.stdout.strip())
        assert out["labels"][0]["n"] == "ROOT"
        assert out["labels"][1]["n"] == "SCALE"
        assert out["labels"][2]["n"] == "LAYOUT"
        assert out["labels"][3]["n"] == "OCTAVE"
        assert out["hitRoot"]["kind"] == "scale_root" and out["hitRoot"]["root"] == "C"
        assert out["hitScale"]["kind"] == "scale_select" and out["hitScale"]["scale"] == "minor"
        assert out["hitInKey"]["kind"] == "scale_in_key_toggle"
        assert out["hitClose"]["kind"] == "scale_close"

    def test_looper_undo_deletions_and_clear_all_and_autosave_exports(self):
        # Python PushLooperEngine undo after delete + slot switch & after clear_all
        eng = PushLooperEngine()
        eng.trigger(0)
        eng.trigger(0)
        eng.trigger(1)
        eng.trigger(1)
        assert eng.slots[0].has_audio and eng.slots[1].has_audio
        eng.clear(0)
        assert eng.slots[0].has_audio is False
        eng.selected_slot = 2  # user clicked an empty slot after accidental delete
        eng.undo()
        assert eng.slots[0].has_audio is True, "Undo must restore last deleted slot even after selecting another slot"
        eng.clear_all()
        assert not any(s.has_audio for s in eng.slots)
        eng.undo()
        assert eng.slots[0].has_audio and eng.slots[1].has_audio, "Undo after clear_all must restore all cleared loops"

        # JS looper_audio.js single-slot deletion undo, Clear-All undo, track expansion, and autosave API
        script = f"""
const fs = require('fs');
const vm = require('vm');
let fakeNow = 2000;
const ctx = {{
  window: {{}}, console, Math, Number, String, Array, Object, Date, JSON,
  Float32Array, Uint8Array, Uint16Array, Map, Set,
  performance: {{ now: () => fakeNow }},
  setTimeout, clearTimeout, setInterval, clearInterval,
}};
ctx.window = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "looper_audio.js"))}, 'utf8'), ctx);
const L = ctx.HX.looperAudio;
L.clearAll();
L.setTimingMode('grid');
L.setTempo(120);
L.setBars(2);
L.tap(0); fakeNow += 2000; L.tap(0);
L.tap(1); fakeNow += 2000; L.tap(1);
const beforeClear0 = L.getState().slots[0].has_audio;
L.clear(0);
const afterClear0 = L.getState().slots[0].has_audio;
L.setSelectedSlot(3); // switch to empty slot before pressing Undo!
const undoSingleOk = L.undo();
const restored0 = L.getState().slots[0].has_audio;

L.clearAll();
const afterClearAll = L.getState().slots.some(s => s.has_audio);
const undoAllOk = L.undo();
const restoredAll = L.getState().slots[0].has_audio && L.getState().slots[1].has_audio;

// Page Right expands tracks with audio input
const pg1 = L.pageRight();
const pgLeft = L.pageLeft();

console.log(JSON.stringify({{
  beforeClear0, afterClear0, undoSingleOk, restored0,
  afterClearAll, undoAllOk, restoredAll,
  pg1Count: pg1.slotCount, pg1Off: pg1.slotOffset, pg1Src: pg1.newSlot && pg1.newSlot.inputSource,
  pgLeftOff: pgLeft.slotOffset,
  hasAutosaveApi: typeof L.writeAutosaveNow === 'function' && typeof L.restoreAutosave === 'function' && typeof L.clearAutosave === 'function',
}}));
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
        out = json.loads(proc.stdout.strip())
        assert out["beforeClear0"] is True and out["afterClear0"] is False
        assert bool(out["undoSingleOk"]) is True and out["restored0"] is True
        assert out["afterClearAll"] is False and bool(out["undoAllOk"]) is True and out["restoredAll"] is True
        assert out["pg1Count"] == 9 and out["pg1Off"] == 1 and out["pg1Src"] == "input_1"
        assert out["pgLeftOff"] == 0
        assert out["hasAutosaveApi"] is True

    def test_controller_companion_looper_lcd_toggle_and_no_open_full_looper_btn(self):
        js_text = (DAW_JS / "controller_companion.js").read_text(encoding="utf-8")
        css_text = (DAW_JS.parent / "css" / "controller_companion.css").read_text(encoding="utf-8")
        assert "Open Full Looper Station" not in js_text
        assert "showLooperLcd: false" in js_text
        assert "data-looper-lcd-toggle" in js_text
        assert "toggleLooperLcd" in js_text
        assert ".cc-hero-deck.cc-lcd-collapsed" in css_text
        # Collapsed LCD must NOT use display: none (keeps 960x160 canvas streaming to Push 3 OLED!)
        idx = css_text.index(".cc-hero-deck.cc-lcd-collapsed")
        block = css_text[idx:css_text.index("}", idx)]
        assert "display: none" not in block

    def test_looper_per_track_smart_fx_and_master_dj_fx(self):
        midi = Push3MidiBridge()
        midi.set_mode("looper", manual=True)
        assert midi.looper.fx_mode == "none"

        # 1. Add Device button (CC 52) opens Per-Track Smart FX on selected slot
        ev_trk = midi.handle_midi_message(bytes([0xB0, 52, 127]))
        assert ev_trk["kind"] == "looper_fx_mode"
        assert ev_trk["fx_mode"] == "track"
        assert midi.looper.fx_mode == "track"

        # Upper display button 2 (CC 22) switches target loop track to L3 (slot 2)
        ev_sel = midi.handle_midi_message(bytes([0xB0, 22, 127]))
        assert ev_sel["kind"] == "looper_fx_mode"
        assert ev_sel["selected_slot"] == 2

        # Encoder 1 (CC 72 -> smart_comp) and Encoder 6 (CC 77 -> smart_reverb) sculpt Track L3 FX
        ev_cmp = midi.handle_midi_message(bytes([0xB0, 72, 10]))
        assert ev_cmp["kind"] == "looper_track_fx"
        assert ev_cmp["slot"] == 2 and ev_cmp["param"] == "smart_comp" and ev_cmp["value"] > 0
        ev_rev = midi.handle_midi_message(bytes([0xB0, 77, 12]))
        assert ev_rev["param"] == "smart_reverb" and ev_rev["value"] > 0

        # Lower display button 0 (CC 102) toggles Track FX bypass; button 1 (CC 103) resets Track FX
        ev_byp = midi.handle_midi_message(bytes([0xB0, 102, 127]))
        assert ev_byp["fx_bypass"] is True
        ev_rst = midi.handle_midi_message(bytes([0xB0, 103, 127]))
        assert ev_rst["fx_bypass"] is False and ev_rst["fx"]["smart_comp"] == 0.0

        # 2. Master button (CC 28) switches directly to Master Session DJ FX
        ev_mst = midi.handle_midi_message(bytes([0xB0, 28, 127]))
        assert ev_mst["kind"] == "looper_fx_mode"
        assert ev_mst["fx_mode"] == "master"

        # Encoder 0 (CC 71 -> filter) and Encoder 4 (CC 75 -> trance) sculpt Master Session DJ FX
        ev_mf = midi.handle_midi_message(bytes([0xB0, 71, 118]))  # CCW (-10) -> LPF
        assert ev_mf["kind"] == "looper_master_fx" and ev_mf["param"] == "filter" and ev_mf["value"] < 0
        ev_tr = midi.handle_midi_message(bytes([0xB0, 75, 16]))
        assert ev_tr["param"] == "trance" and ev_tr["value"] > 0

        # Lower button 3 (CC 105) triggers instant DROP reset (clears filter/reverb/delay/trance)
        ev_drp = midi.handle_midi_message(bytes([0xB0, 105, 127]))
        assert ev_drp["master_fx"]["filter"] == 0.0 and ev_drp["master_fx"]["trance"] == 0.0

        # Master button again closes FX overlay back to normal Looper
        ev_off = midi.handle_midi_message(bytes([0xB0, 28, 127]))
        assert ev_off["fx_mode"] == "none"

        # 3. Verify HTTP bridge + JS looper_audio.js & push_pedalboard.js FX parity
        bridge = Push3Bridge()
        bridge.midi.set_mode("looper", manual=True)
        r1 = bridge.handle_looper({"action": "set_fx_mode", "fx_mode": "track", "slot": 1})
        assert r1["looper"]["fx_mode"] == "track" and r1["looper"]["selected_slot"] == 1
        r2 = bridge.handle_looper({"action": "track_fx", "slot": 1, "param": "smart_eq", "value": 0.65})
        assert abs(r2["looper"]["slots"][1]["fx"]["smart_eq"] - 0.65) < 1e-3
        r3 = bridge.handle_looper({"action": "master_fx", "param": "reverb", "value": 0.45})
        assert abs(r3["looper"]["master_fx"]["reverb"] - 0.45) < 1e-3

        script = f"""
const fs = require('fs');
const vm = require('vm');
const ctx = {{
  window: {{}}, console, Math, Number, String, Array, Object, Date, JSON,
  Float32Array, Uint8Array, Uint16Array, Map, Set,
  performance: {{ now: () => 1000 }},
  setTimeout, clearTimeout, setInterval, clearInterval,
}};
ctx.window = ctx; ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "looper_audio.js"))}, 'utf8'), ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(DAW_JS / "push_pedalboard.js"))}, 'utf8'), ctx);
const L = ctx.HX.looperAudio;
const PB = ctx.HX.pushPedalboard;
L.setFxMode('track');
L.setTrackFx(0, 'smart_comp', 0.72, false);
L.setTrackFx(0, 'smart_reverb', 0.48, false);
const trkFx = L.getTrackFx(0);
L.setFxMode('master');
L.setMasterFx('pump', 0.65, false);
L.setMasterFx('trance', 0.5, false);
const mstFx = L.getMasterFx();
L.resetMasterFx(true); // DROP!
const afterDrop = L.getMasterFx();

const trkLabels = PB.resolveTopEncoderLabels({{ mode: 'looper', looper: {{ fx_mode: 'track', selected_slot: 0, slots: [{{ fx: trkFx.fx }}] }} }});
const mstLabels = PB.resolveTopEncoderLabels({{ mode: 'looper', looper: {{ fx_mode: 'master', master_fx: mstFx.masterFx }} }});
const hitDrop = PB.hitTest(800, 32, {{ mode: 'looper', looper: {{ fx_mode: 'master' }} }});
const hitClose = PB.hitTest(900, 32, {{ mode: 'looper', looper: {{ fx_mode: 'track' }} }});
console.log(JSON.stringify({{ trkFx, mstFx, afterDrop, trkLabels, mstLabels, hitDrop, hitClose }}));
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
        out = json.loads(proc.stdout.strip())
        assert abs(out["trkFx"]["fx"]["smart_comp"] - 0.72) < 1e-3
        assert abs(out["trkFx"]["fx"]["smart_reverb"] - 0.48) < 1e-3
        assert abs(out["mstFx"]["masterFx"]["pump"] - 0.65) < 1e-3
        assert out["afterDrop"]["masterFx"]["trance"] == 0
        assert abs(out["afterDrop"]["masterFx"]["pump"] - 0.65) < 1e-3  # DROP keeps pump intact!
        assert out["trkLabels"][0]["n"] == "SMART EQ" and out["trkLabels"][1]["n"] == "SMART CMP"
        assert out["mstLabels"][0]["n"] == "FILTER" and out["mstLabels"][4]["n"] == "TRANCE"
        assert out["hitDrop"]["kind"] == "looper_fx_drop"
        assert out["hitClose"]["kind"] == "looper_fx_close"
