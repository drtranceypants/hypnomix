"""Unified Push 3 / Push 2 Hardware & Studio Bridge Coordinator (/api/daw/push/*).

Connects:
  - Push3DisplayDriver (960x160 RGB565 USB bulk-transfer + hot-plug reconnect)
  - Push3MidiBridge (encoders, capacitive touch, buttons, 64 MPE pads, LEDs, Looper, mappings)
  - PushPedalboardRenderer (server-side 960x160 stompbox & mode LCD renderer)
  - HypnoMix Studio HTTP API (/api/daw/push/*)
"""

from __future__ import annotations

import atexit
import base64
import threading
import time
from typing import Any, Dict, Optional, Tuple

import numpy as np

from hypnomix.app.push3_display import (
    DISPLAY_HEIGHT,
    DISPLAY_WIDTH,
    Push3DisplayDriver,
    UsbBulkTransport,
)
from hypnomix.app.push3_midi import (
    ENCODER_CCS,
    ENCODER_JOG_CC,
    ENCODER_TOUCH_NOTES,
    PEDALBOARD_VIEWS,
    PUSH_LAYOUTS,
    PUSH_MODES,
    RAINBOW_PALETTE,
    SCALE_INTERVALS,
    SYNTH_PATCH_CATALOG,
    Push3MidiBridge,
    coords_to_pad_note,
)
from hypnomix.app.push_pedalboard import PushPedalboardRenderer


class Push3Bridge:
    """Singleton coordinator backing /api/daw/push/* routes in HypnoMix Studio."""

    def __init__(
        self,
        *,
        display_transport: Optional[UsbBulkTransport] = None,
        auto_start: bool = False,
    ) -> None:
        self._lock = threading.RLock()
        self.display = Push3DisplayDriver(transport=display_transport, target_fps=60.0)
        self.midi = Push3MidiBridge()
        self.renderer = PushPedalboardRenderer()
        self._last_browser_frame_ts: float = 0.0
        self._last_browser_client: Optional[str] = None
        self._last_browser_seq: int = 0
        self._display_owner_client: Optional[str] = None
        self._display_owner_ts: float = 0.0
        self._display_owner_focused: bool = False
        self._studio_state: Dict[str, Any] = {
            "view": "arrange",
            "track_name": "Lead Vocal",
            "tempo": 120.0,
            "device": {
                "name": "ACE EQ",
                "kind": "eq",
                "on": True,
                "params": [
                    {"n": "Low", "v": 1.5, "min": -15, "max": 15, "unit": "dB"},
                    {"n": "Mid", "v": -1.0, "min": -15, "max": 15, "unit": "dB"},
                    {"n": "High", "v": 2.5, "min": -15, "max": 15, "unit": "dB"},
                    {"n": "Out", "v": 0.0, "min": -12, "max": 12, "unit": "dB"},
                ],
            },
            "devices": [],
            "tracks": [],
            "dj": {},
        }
        self._stream_enabled: bool = True
        self._last_render_ts: float = 0.0
        if auto_start:
            self.start()

    def start(self) -> None:
        usb_ok = self.display.connect()
        self.display.start()
        midi_res = self.midi.connect_hardware()
        if usb_ok or midi_res.get("connected"):
            self.midi.initialize_hardware_handshake()
            self.render_and_push(force=True)

    def stop(self) -> None:
        self.display.stop()
        self.midi.close_hardware()

    def __del__(self) -> None:
        try:
            self.stop()
        except Exception:
            pass

    def _merged_render_state(self) -> Dict[str, Any]:
        ms = self.midi.status()
        st = dict(self._studio_state)
        st["mode"] = ms["mode"]
        st["layout"] = ms["layout"]
        st["available_layouts"] = ms["available_layouts"]
        st["looper_sublayout"] = ms["looper_sublayout"]
        st["bank"] = ms["bank"]
        st["selected_device_idx"] = ms["selected_device_idx"]
        st["touched_encoders"] = ms["touched_encoders"]
        st["active_dj_fx"] = ms["active_dj_fx"]
        st["mpe"] = ms["mpe"]
        st["synth"] = ms["synth"]
        st["drum_editor"] = ms["drum_editor"]
        st["looper"] = ms["looper"]
        st["pedalboard"] = ms["pedalboard"]
        st["options"] = ms["options"]
        st["morph"] = ms["morph"]
        st["touch_strip"] = ms["touch_strip"]
        st["review"] = ms["review"]
        st["drummer"] = ms["drummer"]
        st["visualizer"] = ms["visualizer"]
        st["external"] = ms["external"]
        st["controllers"] = ms["controllers"]
        st["recent_midi"] = ms["recent_midi"]
        st["transport"] = ms["transport"]
        return st

    def set_layout(self, layout_name: str) -> Dict[str, Any]:
        with self._lock:
            layout = self.midi.set_layout(layout_name)
            self.render_and_push()
            return {
                "ok": True,
                "layout": layout,
                "mode": self.midi.mode,
                "looper_sublayout": self.midi.looper_sublayout,
                "available_layouts": list(PUSH_LAYOUTS),
                "led_grid": self.midi.get_led_grid_payload(),
            }

    def render_and_push(self, *, force: bool = False) -> bool:
        with self._lock:
            self.midi.check_looper_holds()
            self.midi.looper.tick_phase(tempo=float(self._studio_state.get("tempo") or 120.0))
            # If the live browser Canvas mirror streamed a frame recently, let it own the LCD
            # so Pillow and Browser Canvas never alternate/flicker against each other!
            if not force and (time.monotonic() - self._last_browser_frame_ts) < 1.5:
                return False
            rgb = self.renderer.render(self._merged_render_state())
            self._last_render_ts = time.monotonic()
            if self._stream_enabled:
                return self.display.submit_rgb(rgb, force=force)
            return False

    def status(self, since_seq: int = 0) -> Dict[str, Any]:
        with self._lock:
            self.midi.check_looper_holds()
            self.midi.looper.tick_phase(tempo=float(self._studio_state.get("tempo") or 120.0))
            disp = self.display.status()
            ms = self.midi.status()
            return {
                "ok": True,
                "display": disp,
                "midi": {
                    "connected": bool(ms["midi_in"] or ms["midi_out"]),
                    "input": ms["midi_in"],
                    "output": ms["midi_out"],
                    "external_inputs": ms["external_midi_inputs"],
                },
                "hardware_connected": bool(disp["connected"] or ms["midi_in"] or ms["midi_out"]),
                "controllers": ms["controllers"],
                "stream_enabled": self._stream_enabled,
                "mode": ms["mode"],
                "modes": ms["modes"],
                "layout": ms["layout"],
                "available_layouts": ms["available_layouts"],
                "looper_sublayout": ms["looper_sublayout"],
                "auto_switch": ms["auto_switch"],
                "bank": ms["bank"],
                "selected_device_idx": ms["selected_device_idx"],
                "selected_track_idx": ms["selected_track_idx"],
                "touched_encoders": ms["touched_encoders"],
                "last_touched_encoder": ms["last_touched_encoder"],
                "active_dj_fx": ms["active_dj_fx"],
                "mpe": ms["mpe"],
                "synth": ms["synth"],
                "drum_editor": ms["drum_editor"],
                "looper": ms["looper"],
                "pedalboard": ms["pedalboard"],
                "options": ms["options"],
                "morph": ms["morph"],
                "touch_strip": ms["touch_strip"],
                "review": ms["review"],
                "drummer": ms["drummer"],
                "visualizer": ms["visualizer"],
                "external": ms["external"],
                "transport": ms["transport"],
                "recent_midi": ms["recent_midi"],
                "mappings": ms["mappings"],
                "led_grid": ms["led_grid"],
                "event_seq": ms["event_seq"],
                "events": self.midi.drain_events(since_seq),
                "display_owner_client": self._display_owner_client,
            }

    def update_state(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            if not isinstance(body, dict):
                raise ValueError("state payload must be a JSON object")
            for k in ("view", "track_name", "tempo", "device", "devices", "tracks", "dj", "gr_db", "scope", "phase"):
                if k in body:
                    self._studio_state[k] = body[k]
            if "view" in body:
                self.midi.sync_view_context(str(body["view"]))
            if "stream_enabled" in body:
                self._stream_enabled = bool(body["stream_enabled"])
            if "selected_device_idx" in body and body["selected_device_idx"] is not None:
                self.midi.selected_device_idx = max(0, int(body["selected_device_idx"]))
            # Sync DAW transport LEDs to Push 3 physical buttons when provided
            t_patch: Dict[str, Any] = {}
            if isinstance(body.get("transport"), dict):
                t_patch.update(body["transport"])
            for tk in ("playing", "recording", "metronome", "mute", "solo", "automation", "lock", "fixed_length"):
                if tk in body:
                    t_patch[tk] = bool(body[tk])
            if t_patch:
                self.midi.push_button_leds_to_hardware(t_patch)
            # Live FFT band feed for Rainbow Visualizer mode
            raw_bands = body.get("visualizer_bands") if "visualizer_bands" in body else body.get("bands")
            if isinstance(raw_bands, list) and len(raw_bands) >= 1:
                clean_b = [round(max(0.0, min(1.0, float(raw_bands[i]))), 4) if i < len(raw_bands) else 0.0 for i in range(8)]
                self.midi.visualizer_state["bands"] = clean_b
                if self.midi.mode == "visualizer":
                    self.midi.refresh_led_grid()
            dirty = self.render_and_push()
            return {"ok": True, "dirty": dirty, "mode": self.midi.mode, "display": self.display.status()}

    def events_fast(self, since_seq: int = 0) -> Dict[str, Any]:
        """Lightweight high-rate MIDI event drain (~100 bytes) for 60Hz knob/pad responsiveness."""
        with self._lock:
            self.midi.check_looper_holds()
            evs = self.midi.drain_events(since_seq)
            return {
                "ok": True,
                "event_seq": self.midi._event_seq,
                "events": evs,
                "touched_encoders": list(self.midi.touched_encoders),
                "hardware_connected": bool(
                    self.display.stats.connected or self.midi._connected_in or self.midi._connected_out
                ),
                "display_owner_client": self._display_owner_client,
            }

    def wait_events_fast(self, since_seq: int = 0, timeout: float = 15.0) -> Dict[str, Any]:
        """Event-driven low-latency wait for SSE push stream (wakes <1ms on CoreMIDI input)."""
        evs = self.midi.wait_for_events(since_seq=since_seq, timeout=timeout)
        with self._lock:
            return {
                "ok": True,
                "event_seq": self.midi._event_seq,
                "events": evs,
                "touched_encoders": list(self.midi.touched_encoders),
                "hardware_connected": bool(
                    self.display.stats.connected or self.midi._connected_in or self.midi._connected_out
                ),
                "display_owner_client": self._display_owner_client,
            }

    def _claim_or_check_display_owner(
        self, client_id: str, focused: bool, now: float
    ) -> bool:
        """Arbitrate multi-tab LCD ownership so two open windows never fight/flicker the Push 3 screen."""
        if not client_id:
            return True
        owner = self._display_owner_client
        age = now - self._display_owner_ts
        if not owner or owner == client_id or age > 1.5:
            self._display_owner_client = client_id
            self._display_owner_ts = now
            self._display_owner_focused = bool(focused)
            return True
        # A different tab owns the display and streamed recently:
        # only yield if the incoming tab is actively focused and the old owner is unfocused (or quiet > 0.4s)
        if focused and (not self._display_owner_focused or age > 0.4):
            self._display_owner_client = client_id
            self._display_owner_ts = now
            self._display_owner_focused = True
            return True
        return False

    def ingest_raw_bgr565(
        self,
        raw: bytes,
        *,
        client_id: str = "",
        seq: int = 0,
        force: bool = False,
        focused: bool = False,
    ) -> Dict[str, Any]:
        """Accept raw 307,200-byte BGR565 bytes directly (zero base64/JSON overhead) and push to USB."""
        expected = DISPLAY_WIDTH * DISPLAY_HEIGHT * 2
        if len(raw) != expected:
            raise ValueError(f"bgr565 frame must be {expected} bytes, got {len(raw)}")
        now = time.monotonic()
        with self._lock:
            if not self._claim_or_check_display_owner(client_id, focused, now):
                return {"ok": True, "dirty": False, "dropped_other_owner": True}
            if client_id and client_id == self._last_browser_client and seq > 0 and seq < self._last_browser_seq:
                return {"ok": True, "dirty": False, "dropped_stale": True}
            if client_id:
                self._last_browser_client = client_id
                self._last_browser_seq = seq
            self._last_browser_frame_ts = now
            arr = np.frombuffer(raw, dtype="<u2").reshape((DISPLAY_HEIGHT, DISPLAY_WIDTH))
            dirty = self.display.submit_bgr565(arr, force=force)
            return {"ok": True, "dirty": dirty}

    def ingest_browser_frame(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Accept a 960x160 RGB565/RGBA frame from the browser canvas mirror and push to USB."""
        fmt = str(body.get("format") or "bgr565").lower()
        b64 = body.get("data_b64")
        if not isinstance(b64, str) or not b64:
            raise ValueError("missing data_b64 frame payload")
        raw = base64.b64decode(b64)
        client_id = str(body.get("client_id") or "")
        seq = int(body.get("seq") or 0)
        focused = bool(body.get("focused", False))
        now = time.monotonic()
        with self._lock:
            if not self._claim_or_check_display_owner(client_id, focused, now):
                return {"ok": True, "dirty": False, "dropped_other_owner": True, "display": self.display.status()}
            # Drop stale out-of-order frames from the same browser tab
            if client_id and client_id == self._last_browser_client and seq > 0 and seq < self._last_browser_seq:
                return {"ok": True, "dirty": False, "dropped_stale": True, "display": self.display.status()}
            if client_id:
                self._last_browser_client = client_id
                self._last_browser_seq = seq
            self._last_browser_frame_ts = now
            if fmt == "bgr565":
                expected = DISPLAY_WIDTH * DISPLAY_HEIGHT * 2
                if len(raw) != expected:
                    raise ValueError(f"bgr565 frame must be {expected} bytes, got {len(raw)}")
                arr = np.frombuffer(raw, dtype="<u2").reshape((DISPLAY_HEIGHT, DISPLAY_WIDTH))
                dirty = self.display.submit_bgr565(arr, force=bool(body.get("force")))
            elif fmt in ("rgb", "rgba"):
                ch = 4 if fmt == "rgba" else 3
                expected = DISPLAY_WIDTH * DISPLAY_HEIGHT * ch
                if len(raw) != expected:
                    raise ValueError(f"{fmt} frame must be {expected} bytes, got {len(raw)}")
                arr = np.frombuffer(raw, dtype=np.uint8).reshape((DISPLAY_HEIGHT, DISPLAY_WIDTH, ch))
                dirty = self.display.submit_rgb(arr, force=bool(body.get("force")))
            else:
                raise ValueError(f"unsupported frame format: {fmt}")
            return {"ok": True, "dirty": dirty, "display": self.display.status()}

    def handle_input(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Process simulated/browser or bridged Push 3 & external MIDI control events."""
        kind = str(body.get("kind") or "").lower()
        ev = None
        if kind == "raw_midi":
            raw = bytes(int(x) & 0xFF for x in (body.get("bytes") or []))
            src_name = body.get("source_name") or body.get("source")
            is_ext = body.get("is_external")
            ev = self.midi.handle_midi_message(
                raw,
                source_name=str(src_name) if src_name else None,
                is_external=(bool(is_ext) if is_ext is not None else None),
            )
        elif kind == "external_cc":
            ch = max(0, min(15, int(body.get("channel", 0))))
            cc = int(body.get("cc", 1)) & 0x7F
            val = max(0, min(127, int(body.get("value", 0))))
            src_name = str(body.get("source_name") or body.get("source") or "External MIDI")
            ev = self.midi.handle_midi_message(
                bytes([0xB0 | ch, cc, val]),
                source_name=src_name,
                is_external=True,
            )
        elif kind == "encoder_touch":
            enc = max(0, min(7, int(body.get("encoder", 0))))
            vel = 127 if body.get("touched", True) else 0
            ev = self.midi.handle_midi_message(bytes([0x90, ENCODER_TOUCH_NOTES[enc], vel]))
        elif kind == "encoder_turn":
            enc = max(0, min(7, int(body.get("encoder", 0))))
            steps = int(body.get("steps", 1))
            cc_val = (steps & 0x7F) if steps >= 0 else ((128 + max(-63, steps)) & 0x7F)
            ev = self.midi.handle_midi_message(bytes([0xB0, ENCODER_CCS[enc], cc_val]))
        elif kind == "jog_wheel":
            steps = int(body.get("steps", 1))
            cc_val = (steps & 0x7F) if steps >= 0 else ((128 + max(-63, steps)) & 0x7F)
            ev = self.midi.handle_midi_message(bytes([0xB0, ENCODER_JOG_CC, cc_val]))
        elif kind == "pad":
            row = max(0, min(7, int(body.get("row", 0))))
            col = max(0, min(7, int(body.get("col", 0))))
            pressed = bool(body.get("pressed", True))
            vel = max(0, min(127, int(body.get("velocity", 100 if pressed else 0))))
            note = coords_to_pad_note(row, col)
            status_b = 0x90 if pressed else 0x80
            ev = self.midi.handle_midi_message(bytes([status_b, note, vel]))
        elif kind == "button":
            cc = int(body.get("cc", 0)) & 0x7F
            val = 127 if body.get("pressed", True) else 0
            ev = self.midi.handle_midi_message(bytes([0xB0, cc, val]))
        elif kind == "touch_strip":
            ev = self.midi.set_touch_strip(float(body.get("value", 0.0)), touched=body.get("touched"))
        else:
            raise ValueError(f"unknown Push input kind: {kind}")

        self.render_and_push()
        return {"ok": True, "event": ev, "status": self.status()}

    def handle_looper(self, body: Dict[str, Any]) -> Dict[str, Any]:
        config_keys = ("timing_mode", "input_source", "cycle_order", "input_gain", "monitor_input", "default_bars", "multiplier", "quantize")
        if "action" not in body and any(k in body for k in config_keys):
            action = "config"
        else:
            action = str(body.get("action") or "trigger").lower()
        slot = int(body.get("slot", self.midi.looper.selected_slot))
        if action == "trigger":
            res = self.midi.looper.trigger(slot)
        elif action == "stop":
            res = self.midi.looper.stop_slot(slot)
        elif action == "arm":
            res = self.midi.looper.arm(slot)
        elif action == "mute":
            res = self.midi.looper.toggle_mute(slot)
        elif action == "clear":
            res = self.midi.looper.clear(slot)
        elif action == "hold_clear":
            res = self.midi.looper.hold_clear(slot)
        elif action == "clear_all":
            res = self.midi.looper.clear_all()
        elif action == "undo":
            res = self.midi.looper.undo(slot if "slot" in body else None)
        elif action == "stop_all":
            res = self.midi.looper.stop_all()
        elif action == "set_bars":
            res = self.midi.looper.set_bars(int(body.get("bars", 4)), slot if "slot" in body else None)
        elif action in ("set_multiplier", "multiplier"):
            res = self.midi.looper.set_multiplier(int(body.get("multiplier", 1)), slot if "slot" in body else None)
        elif action in ("set_timing_mode", "timing_mode"):
            tm = str(body.get("timing_mode") or body.get("mode") or "grid")
            res = self.midi.looper.set_timing_mode(tm)
        elif action in ("set_input", "set_input_source", "input_source"):
            src = str(body.get("input_source") or body.get("source") or "input_1")
            lbl = body.get("source_label")
            res = self.midi.looper.set_input_source(
                src,
                slot if "slot" in body else None,
                source_label=(str(lbl) if lbl is not None else None),
            )
        elif action == "apply_live_rig":
            res = self.midi.looper.apply_live_rig()
        elif action in ("set_cycle_order", "cycle_order"):
            order = str(body.get("cycle_order") or body.get("order") or "rec_play_overdub")
            res = self.midi.looper.set_cycle_order(order)
        elif action in ("set_input_gain", "input_gain"):
            res = self.midi.looper.set_input_gain(float(body.get("input_gain", body.get("gain", 1.0))))
        elif action in ("set_monitor", "set_monitor_input", "monitor_input"):
            res = self.midi.looper.set_monitor_input(bool(body.get("monitor_input", body.get("monitor", True))))
        elif action == "reverse":
            res = self.midi.looper.toggle_reverse(slot if "slot" in body else None)
        elif action == "set_state":
            res = self.midi.looper.set_state(slot, str(body.get("state", "stopped")))
        elif action == "level":
            res = self.midi.looper.adjust_level(slot, float(body.get("delta", 0.0)))
        elif action == "page_right":
            src = str(body.get("input_source") or "input_1")
            lbl = str(body.get("source_label") or ("ST 1+2" if src == "stereo_1_2" else ("IN 2" if src == "input_2" else "IN 1")))
            res = self.midi.looper.page_right(input_source=src, source_label=lbl)
        elif action == "page_left":
            res = self.midi.looper.page_left()
        elif action in ("set_fx_mode", "fx_mode"):
            res = self.midi.looper.set_fx_mode(
                str(body.get("fx_mode") or body.get("mode") or "none"),
                toggle=bool(body.get("toggle", False)),
            )
            if "slot" in body and body.get("slot") is not None:
                self.midi.looper.selected_slot = self.midi.looper._slot(int(body["slot"])).slot
                res["selected_slot"] = self.midi.looper.selected_slot
        elif action == "track_fx":
            param = body.get("param") if body.get("param") is not None else body.get("encoder")
            val = float(body["value"]) if "value" in body and body["value"] is not None else None
            delta = float(body["delta"]) if "delta" in body and body["delta"] is not None else None
            res = self.midi.looper.adjust_track_fx(slot, param, delta=delta, value=val)
        elif action == "track_fx_bypass":
            res = self.midi.looper.toggle_track_fx_bypass(slot if "slot" in body else None)
        elif action == "track_fx_reset":
            res = self.midi.looper.reset_track_fx(slot if "slot" in body else None)
        elif action == "master_fx":
            param = body.get("param") if body.get("param") is not None else body.get("encoder")
            val = float(body["value"]) if "value" in body and body["value"] is not None else None
            delta = float(body["delta"]) if "delta" in body and body["delta"] is not None else None
            res = self.midi.looper.adjust_master_fx(param, delta=delta, value=val)
        elif action == "master_fx_bypass":
            res = self.midi.looper.toggle_master_fx_bypass()
        elif action == "master_fx_reset":
            res = self.midi.looper.reset_master_fx(drop_only=bool(body.get("drop_only", False)))
        elif action == "config":
            if "timing_mode" in body:
                self.midi.looper.set_timing_mode(str(body["timing_mode"]))
            if "input_source" in body:
                self.midi.looper.set_input_source(str(body["input_source"]), slot if "slot" in body else None)
            if "cycle_order" in body:
                self.midi.looper.set_cycle_order(str(body["cycle_order"]))
            if "input_gain" in body:
                self.midi.looper.set_input_gain(float(body["input_gain"]))
            if "monitor_input" in body:
                self.midi.looper.set_monitor_input(bool(body["monitor_input"]))
            if "default_bars" in body or "bars" in body:
                self.midi.looper.set_bars(int(body.get("default_bars", body.get("bars", 4))))
            if "multiplier" in body:
                self.midi.looper.set_multiplier(int(body["multiplier"]))
            if "quantize" in body:
                self.midi.looper.quantize = str(body["quantize"])
            res = self.midi.looper.to_dict()
        else:
            raise ValueError(f"unknown looper action: {action}")
        self.midi.refresh_led_grid()
        self.midi.push_button_leds_to_hardware()
        self.render_and_push()
        return {"ok": True, "result": res, "looper": self.midi.looper.to_dict(), "led_grid": self.midi.get_led_grid_payload()}

    def handle_drum_editor(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            action = str(body.get("action") or "").strip().lower()
            ev = None
            if action == "open" or (not action and ("pad_id" in body or ("row" in body and "col" in body))):
                ev = self.midi.open_drum_editor(
                    pad_id=body.get("pad_id"),
                    row=body.get("row"),
                    col=body.get("col"),
                    page=body.get("page"),
                )
            elif action == "close":
                ev = self.midi.close_drum_editor()
            elif action in ("set_page", "page"):
                ev = self.midi.set_drum_editor_page(int(body.get("page", 0)))
            elif action in ("set_param", "param"):
                param_id = str(body.get("param") or body.get("param_id") or "")
                ev = self.midi.set_drum_editor_param(param_id, body.get("value", 0.0), pad_id=body.get("pad_id"))
            elif action in ("encoder", "encoder_delta", "encoder_abs"):
                if body.get("page") is not None:
                    self.midi.set_drum_editor_page(int(body.get("page", 0)))
                enc_idx = max(0, min(7, int(body.get("encoder", 0))))
                if "delta" in body and body.get("delta") is not None:
                    d_norm = float(body.get("delta", 0.0))
                    steps = 1 if d_norm >= 0 else -1
                    ev = self.midi.apply_drum_editor_encoder(enc_idx, steps, d_norm)
                else:
                    # Normalized 0..1 absolute value from touch/external knob
                    from .push3_midi import DRUM_EDITOR_PAGES
                    page = max(0, min(len(DRUM_EDITOR_PAGES) - 1, int(self.midi.drum_editor_state.get("page", 0))))
                    p_spec = DRUM_EDITOR_PAGES[page]["params"][enc_idx]
                    u = max(0.0, min(1.0, float(body.get("value", 0.5))))
                    lo, hi = float(p_spec["min"]), float(p_spec["max"])
                    val = (lo * ((hi / max(lo, 1.0)) ** u)) if p_spec["id"] == "filter_freq" else (lo + u * (hi - lo))
                    ev = self.midi.set_drum_editor_param(p_spec["id"], val, pad_id=body.get("pad_id"))
            elif action in ("reset_pad", "reset"):
                ev = self.midi.reset_drum_pad(body.get("pad_id"))
            elif action in ("set_kit", "kit"):
                kit = str(body.get("kit") or "modern_club").strip()
                self.midi.drum_editor_state["kit"] = kit
                ev = self.midi._emit_event("drum_editor_kit", kit=kit)
            else:
                raise ValueError(f"unknown drum-editor action: {action or '(missing)'}")
            self.midi.refresh_led_grid()
            self.render_and_push()
            return {
                "ok": True,
                "event": ev,
                "drum_editor": self.midi.status()["drum_editor"],
                "overrides": self.midi.get_drum_pad_overrides(),
                "led_grid": self.midi.get_led_grid_payload(),
            }

    def handle_synth(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            action = str(body.get("action") or "").strip().lower()
            ev = None
            if action in ("select_patch", "patch") or (not action and "patch_id" in body):
                ev = self.midi.select_synth_patch(
                    patch_id=body.get("patch_id"),
                    category=body.get("category"),
                    patch_index=body.get("patch_index"),
                )
            elif action in ("select_category", "category") or (not action and "category" in body):
                ev = self.midi.select_synth_category(
                    str(body.get("category") or "bass"),
                    patch_index=body.get("patch_index"),
                )
            elif action in ("next_patch", "next"):
                ev = self.midi.cycle_synth_patch(1)
            elif action in ("prev_patch", "prev"):
                ev = self.midi.cycle_synth_patch(-1)
            elif action in ("set_scale", "scale") or (not action and any(k in body for k in ("root", "scale", "in_key"))):
                ev = self.midi.set_synth_scale(
                    root=body.get("root"),
                    scale=body.get("scale"),
                    in_key=body.get("in_key"),
                )
            elif action in ("set_octave", "octave") or (not action and "octave" in body):
                ev = self.midi.set_synth_octave(int(body.get("octave", 3)))
            elif action in ("toggle_editor", "editor"):
                ev = self.midi.toggle_synth_editor(
                    editor_open=body.get("editor_open"),
                    editor_page=body.get("editor_page"),
                )
            elif action in ("scale_menu", "toggle_scale_menu"):
                want_open = body.get("open")
                nxt = (not bool(self.midi.synth_state.get("scale_menu_open", False))) if want_open is None else bool(want_open)
                self.midi.synth_state["scale_menu_open"] = nxt
                self.midi.push_button_leds_to_hardware()
                ev = self.midi._emit_event(
                    "synth_scale_menu",
                    open=nxt,
                    root=self.midi.synth_state["root"],
                    scale=self.midi.synth_state["scale"],
                    in_key=self.midi.synth_state["in_key"],
                    octave=self.midi.synth_state["octave"],
                )
            else:
                raise ValueError(f"unknown synth action: {action or '(missing)'}")
            self.render_and_push()
            return {
                "ok": True,
                "event": ev,
                "synth": self.midi.status()["synth"],
                "led_grid": self.midi.get_led_grid_payload(),
            }

    def handle_live_rig(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            res = self.midi.looper.apply_live_rig()
            if body.get("layout"):
                self.midi.set_layout(str(body["layout"]))
            if body.get("kit"):
                self.midi.drum_editor_state["kit"] = str(body["kit"])
            if isinstance(body.get("synth"), dict):
                s = body["synth"]
                if s.get("patch_id"):
                    self.midi.select_synth_patch(patch_id=s["patch_id"], category=s.get("category"))
                if any(k in s for k in ("root", "scale", "in_key")):
                    self.midi.set_synth_scale(root=s.get("root"), scale=s.get("scale"), in_key=s.get("in_key"))
                if s.get("octave") is not None:
                    self.midi.set_synth_octave(int(s["octave"]))
            if body.get("looper_input"):
                self.midi.looper.set_input_source(str(body["looper_input"]))
            self.midi.refresh_led_grid()
            self.render_and_push()
            return {"ok": True, "result": res, "status": self.status()}

    def handle_visualizer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            viz = self.midi.visualizer_state
            if "style" in body and body["style"] is not None:
                st = str(body["style"]).strip().lower()
                if st not in viz["styles"]:
                    raise ValueError(f"invalid visualizer style: {st}")
                viz["style"] = st
            if "gain" in body and body["gain"] is not None:
                viz["gain"] = round(max(0.1, min(2.0, float(body["gain"]))), 3)
            if "decay" in body and body["decay"] is not None:
                viz["decay"] = round(max(0.05, min(0.99, float(body["decay"]))), 3)
            if "hue_shift" in body and body["hue_shift"] is not None:
                viz["hue_shift"] = round(float(body["hue_shift"]) % 1.0, 4)
            if "saturation" in body and body["saturation"] is not None:
                viz["saturation"] = round(max(0.0, min(1.0, float(body["saturation"]))), 3)
            if "speed" in body and body["speed"] is not None:
                viz["speed"] = round(max(0.0, min(1.0, float(body["speed"]))), 3)
            if "pad_bright" in body and body["pad_bright"] is not None:
                viz["pad_bright"] = round(max(0.1, min(1.0, float(body["pad_bright"]))), 3)
            if "mirror" in body:
                viz["mirror"] = bool(body["mirror"])
            if isinstance(body.get("bands"), list) and len(body["bands"]) >= 1:
                viz["bands"] = [
                    round(max(0.0, min(1.0, float(body["bands"][i]))), 4) if i < len(body["bands"]) else 0.0
                    for i in range(8)
                ]
            if body.get("clear_ripples"):
                viz["ripples"] = []
            if isinstance(body.get("ripple"), dict):
                rp = body["ripple"]
                row = max(0, min(7, int(rp.get("row", 3))))
                col = max(0, min(7, int(rp.get("col", 3))))
                vel = max(1, min(127, int(rp.get("vel", rp.get("velocity", 110)))))
                hue_off = int(round(float(viz.get("hue_shift", 0.0)) * 8)) % 8
                ripples = list(viz.get("ripples") or [])
                ripples.append({
                    "row": row,
                    "col": col,
                    "vel": vel,
                    "ts": round(time.monotonic(), 4),
                    "color": RAINBOW_PALETTE[(col + hue_off) % 8],
                })
                viz["ripples"] = ripples[-12:]
            self.midi.refresh_led_grid()
            if self.midi.mode == "visualizer":
                self.midi.push_led_grid_to_hardware()
            self.render_and_push()
            return {
                "ok": True,
                "visualizer": self.midi.status()["visualizer"],
                "led_grid": self.midi.get_led_grid_payload(),
            }

    def handle_options(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            pb = self.midi.pedalboard_state
            if body.get("toggle") is True:
                pb["options_open"] = not bool(pb.get("options_open", False))
            if "options_open" in body:
                pb["options_open"] = bool(body["options_open"])
            elif "open" in body:
                pb["options_open"] = bool(body["open"])
            if "options_index" in body or "index" in body:
                raw_idx = body.get("options_index", body.get("index", 0))
                pb["options_index"] = max(0, min(7, int(raw_idx)))
            if "view" in body and body["view"] is not None:
                vw = str(body["view"]).strip().lower()
                if vw not in PEDALBOARD_VIEWS:
                    raise ValueError(f"invalid pedalboard view: {vw}")
                pb["view"] = vw
            if "bypass" in body:
                byp = bool(body["bypass"])
                pb["device_enabled"] = not byp
                self.midi._emit_event("options_change", encoder=1, option="bypass", bypass=byp, device_enabled=not byp, device_idx=self.midi.selected_device_idx)
            if "preset_index" in body and body["preset_index"] is not None:
                pb["preset_index"] = max(0, min(63, int(body["preset_index"])))
            if "parallel_split" in body:
                pb["parallel_split"] = bool(body["parallel_split"])
            if "parallel_mix" in body and body["parallel_mix"] is not None:
                pb["parallel_mix"] = round(max(0.0, min(1.0, float(body["parallel_mix"]))), 3)
            if "dry_wet" in body and body["dry_wet"] is not None:
                pb["dry_wet"] = round(max(0.0, min(1.0, float(body["dry_wet"]))), 3)
            if "touch_strip_override" in body or "touch_strip" in body:
                ov = str(body.get("touch_strip_override") or body.get("touch_strip") or "auto")
                self.midi.set_touch_strip_override(ov)
            if "looper_input" in body or "input_source" in body:
                src = str(body.get("looper_input") or body.get("input_source") or "input_1")
                self.midi.looper.set_input_source(src)
            if "external_knobs" in body or "external_mode" in body:
                em = str(body.get("external_knobs") or body.get("external_mode") or "auto")
                self.midi.set_external_mode(em)
            self.midi.refresh_led_grid()
            self.midi.push_button_leds_to_hardware()
            self.render_and_push()
            ms = self.midi.status()
            return {
                "ok": True,
                "options": ms["options"],
                "pedalboard": ms["pedalboard"],
                "looper": ms["looper"],
                "external": ms["external"],
                "touch_strip": ms["touch_strip"],
            }

    def handle_external(self, body: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            ext = self.midi.external_state
            ev = None
            if body.get("rescan") is True:
                self.midi.connect_hardware(include_virtual=bool(body.get("include_virtual", False)))
            if "mode" in body and body["mode"] is not None:
                self.midi.set_external_mode(str(body["mode"]))
            if "enabled" in body:
                ext["enabled"] = bool(body["enabled"])
                if not ext["enabled"]:
                    ext["learn_active"] = False
                    ext["mode"] = "off"
                elif ext.get("mode") == "off":
                    ext["mode"] = "learn" if ext.get("learn_active") else "auto"
            if "learn_active" in body or "learn" in body:
                la = bool(body.get("learn_active", body.get("learn", False)))
                ext["learn_active"] = la
                if la:
                    ext["enabled"] = True
                    ext["mode"] = "learn"
                elif ext.get("mode") == "learn":
                    ext["mode"] = "auto" if ext.get("enabled", True) else "off"
            if "learn_target" in body:
                ext["learn_target"] = body["learn_target"]
            if "relative_mode" in body:
                ext["relative_mode"] = bool(body["relative_mode"])
            if body.get("clear_map") is True:
                self.midi.set_external_cc_map({})
            if isinstance(body.get("cc_map"), dict):
                self.midi.set_external_cc_map(body["cc_map"])
            if isinstance(body.get("bind"), dict):
                bd = body["bind"]
                key = bd.get("key")
                if not key and "cc" in bd:
                    ch = max(0, min(15, int(bd.get("channel", 0))))
                    cc = int(bd["cc"]) & 0x7F
                    key = f"cc:{ch}:{cc}"
                if key:
                    target = bd.get("target") if "target" in bd else {k: v for k, v in bd.items() if k not in ("key", "channel", "cc")}
                    cc_map = dict(ext.get("cc_map") or {})
                    cc_map[str(key)] = self.midi._normalize_learn_target(target)
                    self.midi.set_external_cc_map(cc_map)
            if "unbind" in body and body["unbind"]:
                cc_map = dict(ext.get("cc_map") or {})
                cc_map.pop(str(body["unbind"]), None)
                self.midi.set_external_cc_map(cc_map)
            if isinstance(body.get("simulate_cc"), dict):
                sc = body["simulate_cc"]
                ch = max(0, min(15, int(sc.get("channel", 0))))
                cc = int(sc.get("cc", 1)) & 0x7F
                val = max(0, min(127, int(sc.get("value", 64))))
                src = str(sc.get("source") or sc.get("source_name") or "Ableton Push 3 Port 3")
                ev = self.midi.handle_midi_message(bytes([0xB0 | ch, cc, val]), source_name=src, is_external=True)
            self.render_and_push()
            ms = self.midi.status()
            return {
                "ok": True,
                "event": ev,
                "external": ms["external"],
                "controllers": ms["controllers"],
                "recent_midi": ms["recent_midi"],
            }

    def probe_hardware(self, *, smoke_test: bool = False) -> Dict[str, Any]:
        usb_devices = self.display.probe()
        connected_usb = self.display.connect()
        midi_ports = self.midi.probe_midi_ports()
        if midi_ports.get("connected"):
            self.midi.connect_hardware()
        smoke_pushed = False
        if (connected_usb or midi_ports.get("connected")) and smoke_test:
            self.midi.initialize_hardware_handshake()
            self.render_and_push(force=True)
            smoke_pushed = self.display.push_now(force=True)
        return {
            "ok": True,
            "usb_devices": usb_devices,
            "usb_connected": connected_usb,
            "midi": midi_ports,
            "smoke_pushed": smoke_pushed,
            "display": self.display.status(),
        }


# ── Module Singleton & HTTP Route Handlers for hypnomix/app/daw.py ───────────

_BRIDGE: Optional[Push3Bridge] = None
_BRIDGE_LOCK = threading.Lock()


def get_bridge() -> Push3Bridge:
    global _BRIDGE
    with _BRIDGE_LOCK:
        if _BRIDGE is None:
            _BRIDGE = Push3Bridge(auto_start=True)
            atexit.register(_shutdown_singleton)
        return _BRIDGE


def _shutdown_singleton() -> None:
    global _BRIDGE
    with _BRIDGE_LOCK:
        if _BRIDGE is not None:
            try:
                _BRIDGE.stop()
            except Exception:
                pass
            _BRIDGE = None


def handle_get(path: str, q: Optional[dict] = None) -> Optional[Tuple]:
    if not path.startswith("/api/daw/push"):
        return None
    bridge = get_bridge()
    if path == "/api/daw/push/events":
        raw_seq = (q or {}).get("since")
        if isinstance(raw_seq, (list, tuple)):
            raw_seq = raw_seq[0] if raw_seq else 0
        try:
            since = int(raw_seq or 0)
        except (TypeError, ValueError):
            since = 0
        return 200, bridge.events_fast(since_seq=since)
    if path == "/api/daw/push/status":
        raw_seq = (q or {}).get("since")
        if isinstance(raw_seq, (list, tuple)):
            raw_seq = raw_seq[0] if raw_seq else 0
        try:
            since = int(raw_seq or 0)
        except (TypeError, ValueError):
            since = 0
        return 200, bridge.status(since_seq=since)
    if path == "/api/daw/push/frame.png":
        png = bridge.renderer.render_png(bridge._merged_render_state())
        return 200, png, "image/png"
    if path == "/api/daw/push/mappings":
        return 200, {"ok": True, "mappings": dict(bridge.midi.mappings)}
    if path == "/api/daw/push/looper":
        return 200, {"ok": True, "looper": bridge.midi.looper.to_dict()}
    if path == "/api/daw/push/layout":
        return 200, {
            "ok": True,
            "layout": bridge.midi.layout,
            "mode": bridge.midi.mode,
            "looper_sublayout": bridge.midi.looper_sublayout,
            "available_layouts": list(PUSH_LAYOUTS),
        }
    if path in ("/api/daw/push/drum-editor", "/api/daw/push/drum_editor"):
        return 200, {
            "ok": True,
            "drum_editor": bridge.midi.status()["drum_editor"],
            "overrides": bridge.midi.get_drum_pad_overrides(),
        }
    if path == "/api/daw/push/synth":
        return 200, {
            "ok": True,
            "synth": bridge.midi.status()["synth"],
            "catalog": {k: list(v) for k, v in SYNTH_PATCH_CATALOG.items()},
            "scales": list(SCALE_INTERVALS.keys()),
            "led_grid": bridge.midi.get_led_grid_payload(),
        }
    if path == "/api/daw/push/visualizer":
        return 200, {
            "ok": True,
            "visualizer": bridge.midi.status()["visualizer"],
            "led_grid": bridge.midi.get_led_grid_payload(),
        }
    if path == "/api/daw/push/options":
        ms = bridge.midi.status()
        return 200, {"ok": True, "options": ms["options"], "pedalboard": ms["pedalboard"]}
    if path == "/api/daw/push/external":
        ms = bridge.midi.status()
        return 200, {
            "ok": True,
            "external": ms["external"],
            "controllers": ms["controllers"],
            "recent_midi": ms["recent_midi"],
        }
    if path == "/api/daw/push/controllers":
        ms = bridge.midi.status()
        return 200, {"ok": True, "controllers": ms["controllers"], "recent_midi": ms["recent_midi"]}
    return 404, {"error": "unknown push endpoint"}


def handle_post(path: str, body: Dict[str, Any]) -> Optional[Tuple]:
    if not path.startswith("/api/daw/push"):
        return None
    bridge = get_bridge()
    body = body if isinstance(body, dict) else {}
    try:
        if path == "/api/daw/push/state":
            return 200, bridge.update_state(body)
        if path == "/api/daw/push/frame":
            return 200, bridge.ingest_browser_frame(body)
        if path == "/api/daw/push/mode":
            if "auto_switch" in body:
                bridge.midi.auto_switch = bool(body["auto_switch"])
            if "mode" in body and body["mode"]:
                bridge.midi.set_mode(str(body["mode"]), manual=True)
            if "bank" in body and body["bank"] is not None:
                bridge.midi.bank = max(0, min(7, int(body["bank"])))
            if "selected_device_idx" in body and body["selected_device_idx"] is not None:
                bridge.midi.selected_device_idx = max(0, int(body["selected_device_idx"]))
            bridge.render_and_push()
            return 200, bridge.status()
        if path == "/api/daw/push/input":
            return 200, bridge.handle_input(body)
        if path == "/api/daw/push/looper":
            return 200, bridge.handle_looper(body)
        if path == "/api/daw/push/layout":
            return 200, bridge.set_layout(str(body.get("layout") or ""))
        if path in ("/api/daw/push/drum-editor", "/api/daw/push/drum_editor"):
            return 200, bridge.handle_drum_editor(body)
        if path in ("/api/daw/push/live-rig", "/api/daw/push/live_rig"):
            return 200, bridge.handle_live_rig(body)
        if path == "/api/daw/push/synth":
            return 200, bridge.handle_synth(body)
        if path == "/api/daw/push/visualizer":
            return 200, bridge.handle_visualizer(body)
        if path == "/api/daw/push/options":
            return 200, bridge.handle_options(body)
        if path == "/api/daw/push/external":
            return 200, bridge.handle_external(body)
        if path == "/api/daw/push/touchstrip":
            if "override" in body and body["override"] is not None:
                bridge.midi.set_touch_strip_override(str(body["override"]))
            ev = bridge.midi.set_touch_strip(float(body.get("value", 0.0)), touched=body.get("touched"))
            bridge.render_and_push()
            return 200, {"ok": True, "event": ev, "touch_strip": dict(bridge.midi.touch_strip)}
        if path == "/api/daw/push/pedalboard":
            if "view" in body and body["view"] in PEDALBOARD_VIEWS:
                bridge.midi.pedalboard_state["view"] = body["view"]
            if "parallel_split" in body:
                bridge.midi.pedalboard_state["parallel_split"] = bool(body["parallel_split"])
            if "parallel_mix" in body:
                bridge.midi.pedalboard_state["parallel_mix"] = max(0.0, min(1.0, float(body["parallel_mix"])))
            if "preset_index" in body and body["preset_index"] is not None:
                bridge.midi.pedalboard_state["preset_index"] = max(0, min(63, int(body["preset_index"])))
            if "dry_wet" in body and body["dry_wet"] is not None:
                bridge.midi.pedalboard_state["dry_wet"] = round(max(0.0, min(1.0, float(body["dry_wet"]))), 3)
            if "options_open" in body:
                bridge.midi.pedalboard_state["options_open"] = bool(body["options_open"])
            if "options_index" in body and body["options_index"] is not None:
                bridge.midi.pedalboard_state["options_index"] = max(0, min(7, int(body["options_index"])))
            if "device_enabled" in body:
                bridge.midi.pedalboard_state["device_enabled"] = bool(body["device_enabled"])
            bridge.midi.push_button_leds_to_hardware()
            bridge.render_and_push()
            return 200, {"ok": True, "pedalboard": dict(bridge.midi.pedalboard_state), "options": bridge.midi.get_options_summary()}
        if path == "/api/daw/push/morph":
            for k in ("x", "y", "z"):
                if k in body:
                    bridge.midi.morph_state[k] = round(max(0.0, min(1.0, float(body[k]))), 4)
            if "active" in body:
                bridge.midi.morph_state["active"] = bool(body["active"])
            if "latch" in body:
                bridge.midi.morph_state["latch"] = bool(body["latch"])
            bridge.midi.refresh_led_grid()
            bridge.render_and_push()
            return 200, {"ok": True, "morph": dict(bridge.midi.morph_state), "led_grid": bridge.midi.get_led_grid_payload()}
        if path == "/api/daw/push/review":
            if isinstance(body.get("findings"), list):
                bridge.midi.review_state["findings"] = body["findings"]
            if "index" in body:
                n = max(1, len(bridge.midi.review_state["findings"]))
                bridge.midi.review_state["index"] = max(0, min(n - 1, int(body["index"])))
            if "amount" in body:
                amt = max(0, min(100, int(body["amount"])))
                bridge.midi.review_state["amount"] = amt
                if bridge.midi.review_state["findings"]:
                    bridge.midi.review_state["findings"][bridge.midi.review_state["index"]]["amount"] = amt
            if "ab_bypass" in body:
                bridge.midi.review_state["ab_bypass"] = bool(body["ab_bypass"])
            if "decision" in body and bridge.midi.review_state["findings"]:
                dec = str(body["decision"])
                cur = bridge.midi.review_state["findings"][bridge.midi.review_state["index"]]
                cur["decision"] = dec
                bridge.midi.review_state["decisions"][cur["id"]] = dec
            bridge.midi.refresh_led_grid()
            bridge.render_and_push()
            return 200, {"ok": True, "review": bridge.midi.status()["review"], "led_grid": bridge.midi.get_led_grid_payload()}
        if path == "/api/daw/push/drummer":
            for k in ("swing", "humanize", "groove_lock", "velocity", "kick_punch", "hat_groove", "kit_drive", "repeat_div", "active_step", "last_hit", "last_chord", "kit"):
                if k in body:
                    bridge.midi.drummer_state[k] = body[k]
            if "kit" in body and body["kit"]:
                bridge.midi.drum_editor_state["kit"] = str(body["kit"])
            if isinstance(body.get("steps"), list) and len(body["steps"]) == 16:
                bridge.midi.drummer_state["steps"] = [int(x) % 3 for x in body["steps"]]
            bridge.midi.refresh_led_grid()
            bridge.render_and_push()
            return 200, {"ok": True, "drummer": bridge.midi.status()["drummer"], "led_grid": bridge.midi.get_led_grid_payload()}
        if path == "/api/daw/push/mappings":
            if body.get("reset") is True:
                return 200, {"ok": True, "mappings": bridge.midi.reset_mappings()}
            return 200, {"ok": True, "mappings": bridge.midi.update_mappings(body.get("mappings") or body)}
        if path == "/api/daw/push/probe":
            return 200, bridge.probe_hardware(smoke_test=bool(body.get("smoke_test")))
        return 404, {"error": "unknown push endpoint"}
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}
