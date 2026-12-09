"""Tests for Ableton Push 3 (+ Push 2) USB Display Driver, MIDI/SysEx Bridge,
Guitar Pedalboard 960x160 LCD Renderer, Looper, DJ Touch FX, and Browser Mirror.
"""

from __future__ import annotations

import base64
import json
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional

import numpy as np
import pytest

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

class TestPush3DisplayEncoder:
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

class TestPush3MidiBridge:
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
            assert pytest.approx(ev_fine["delta"], rel=1e-4) == ev_turn["delta"] * 0.25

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
            # Clear slot 0 (row 4 col 0)
            m.handle_midi_message(bytes([0x90, coords_to_pad_note(4, 0), 100]))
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

class TestPedalboardRendererAndBridge:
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

class TestBrowserPush3Mirror:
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
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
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
