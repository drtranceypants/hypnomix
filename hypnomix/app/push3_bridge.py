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
    ENCODER_TOUCH_NOTES,
    PUSH_MODES,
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
        self.display = Push3DisplayDriver(transport=display_transport, target_fps=30.0)
        self.midi = Push3MidiBridge()
        self.renderer = PushPedalboardRenderer()
        self._last_browser_frame_ts: float = 0.0
        self._last_browser_client: Optional[str] = None
        self._last_browser_seq: int = 0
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
        st["bank"] = ms["bank"]
        st["selected_device_idx"] = ms["selected_device_idx"]
        st["touched_encoders"] = ms["touched_encoders"]
        st["active_dj_fx"] = ms["active_dj_fx"]
        st["mpe"] = ms["mpe"]
        st["looper"] = ms["looper"]
        st["pedalboard"] = ms["pedalboard"]
        st["morph"] = ms["morph"]
        st["touch_strip"] = ms["touch_strip"]
        st["review"] = ms["review"]
        st["drummer"] = ms["drummer"]
        return st

    def render_and_push(self, *, force: bool = False) -> bool:
        with self._lock:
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
                },
                "hardware_connected": bool(disp["connected"] or ms["midi_in"] or ms["midi_out"]),
                "stream_enabled": self._stream_enabled,
                "mode": ms["mode"],
                "modes": ms["modes"],
                "auto_switch": ms["auto_switch"],
                "bank": ms["bank"],
                "selected_device_idx": ms["selected_device_idx"],
                "selected_track_idx": ms["selected_track_idx"],
                "touched_encoders": ms["touched_encoders"],
                "last_touched_encoder": ms["last_touched_encoder"],
                "active_dj_fx": ms["active_dj_fx"],
                "mpe": ms["mpe"],
                "looper": ms["looper"],
                "pedalboard": ms["pedalboard"],
                "morph": ms["morph"],
                "touch_strip": ms["touch_strip"],
                "review": ms["review"],
                "drummer": ms["drummer"],
                "mappings": ms["mappings"],
                "led_grid": ms["led_grid"],
                "event_seq": ms["event_seq"],
                "events": self.midi.drain_events(since_seq),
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
            dirty = self.render_and_push()
            return {"ok": True, "dirty": dirty, "mode": self.midi.mode, "display": self.display.status()}

    def ingest_browser_frame(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Accept a 960x160 RGB565/RGBA frame from the browser canvas mirror and push to USB."""
        fmt = str(body.get("format") or "bgr565").lower()
        b64 = body.get("data_b64")
        if not isinstance(b64, str) or not b64:
            raise ValueError("missing data_b64 frame payload")
        raw = base64.b64decode(b64)
        client_id = str(body.get("client_id") or "")
        seq = int(body.get("seq") or 0)
        with self._lock:
            # Drop stale out-of-order frames from the same browser tab
            if client_id and client_id == self._last_browser_client and seq > 0 and seq < self._last_browser_seq:
                return {"ok": True, "dirty": False, "dropped_stale": True, "display": self.display.status()}
            if client_id:
                self._last_browser_client = client_id
                self._last_browser_seq = seq
            self._last_browser_frame_ts = time.monotonic()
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
        """Process simulated/browser or bridged Push 3 control events."""
        kind = str(body.get("kind") or "").lower()
        ev = None
        if kind == "raw_midi":
            raw = bytes(int(x) & 0xFF for x in (body.get("bytes") or []))
            ev = self.midi.handle_midi_message(raw)
        elif kind == "encoder_touch":
            enc = max(0, min(7, int(body.get("encoder", 0))))
            vel = 127 if body.get("touched", True) else 0
            ev = self.midi.handle_midi_message(bytes([0x90, ENCODER_TOUCH_NOTES[enc], vel]))
        elif kind == "encoder_turn":
            enc = max(0, min(7, int(body.get("encoder", 0))))
            steps = int(body.get("steps", 1))
            cc_val = (steps & 0x7F) if steps >= 0 else ((128 + max(-63, steps)) & 0x7F)
            ev = self.midi.handle_midi_message(bytes([0xB0, ENCODER_CCS[enc], cc_val]))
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
        action = str(body.get("action") or "trigger").lower()
        slot = int(body.get("slot", self.midi.looper.selected_slot))
        if action == "trigger":
            res = self.midi.looper.trigger(slot)
        elif action == "arm":
            res = self.midi.looper.arm(slot)
        elif action == "mute":
            res = self.midi.looper.toggle_mute(slot)
        elif action == "clear":
            res = self.midi.looper.clear(slot)
        elif action == "undo":
            res = self.midi.looper.undo(slot if "slot" in body else None)
        elif action == "stop_all":
            res = self.midi.looper.stop_all()
        elif action == "set_bars":
            res = self.midi.looper.set_bars(int(body.get("bars", 4)), slot if "slot" in body else None)
        elif action == "set_state":
            res = self.midi.looper.set_state(slot, str(body.get("state", "stopped")))
        elif action == "level":
            res = self.midi.looper.adjust_level(slot, float(body.get("delta", 0.0)))
        else:
            raise ValueError(f"unknown looper action: {action}")
        self.midi.refresh_led_grid()
        self.render_and_push()
        return {"ok": True, "result": res, "looper": self.midi.looper.to_dict(), "led_grid": self.midi.get_led_grid_payload()}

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
        if path == "/api/daw/push/touchstrip":
            ev = bridge.midi.set_touch_strip(float(body.get("value", 0.0)), touched=body.get("touched"))
            bridge.render_and_push()
            return 200, {"ok": True, "event": ev, "touch_strip": dict(bridge.midi.touch_strip)}
        if path == "/api/daw/push/pedalboard":
            if "view" in body and body["view"] in ("single", "board"):
                bridge.midi.pedalboard_state["view"] = body["view"]
            if "parallel_split" in body:
                bridge.midi.pedalboard_state["parallel_split"] = bool(body["parallel_split"])
            if "parallel_mix" in body:
                bridge.midi.pedalboard_state["parallel_mix"] = max(0.0, min(1.0, float(body["parallel_mix"])))
            bridge.render_and_push()
            return 200, {"ok": True, "pedalboard": dict(bridge.midi.pedalboard_state)}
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
            for k in ("swing", "humanize", "groove_lock", "velocity", "kick_punch", "hat_groove", "kit_drive", "repeat_div", "active_step", "last_hit", "last_chord"):
                if k in body:
                    bridge.midi.drummer_state[k] = body[k]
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
