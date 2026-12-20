"""Tests for the HypnoMix AI Chat Max for Live device builder and `/m4l-chat` bridge."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import chat as CH
from hypnomix.app import device as D
from hypnomix.app import m4l_chat_device as MCD
from hypnomix.app import m4l_chat_ui as MCU
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)


def _minimal_template(path):
    blank = {
        "patcher": {
            "boxes": [
                {"box": {"id": "obj-1", "maxclass": "newobj", "numinlets": 2, "numoutlets": 2, "outlettype": ["signal", "signal"], "text": "plugin~"}},
                {"box": {"id": "obj-2", "maxclass": "newobj", "numinlets": 2, "numoutlets": 0, "outlettype": [], "text": "plugout~"}},
                {"box": {"id": "obj-9", "maxclass": "comment", "text": "Device vertical limit"}},
            ],
            "lines": [
                {"patchline": {"destination": ["obj-2", 0], "source": ["obj-1", 0]}},
                {"patchline": {"destination": ["obj-2", 1], "source": ["obj-1", 1]}},
            ],
            "openinpresentation": 0,
            "devicewidth": 0.0,
        }
    }
    D.write_amxd(path, b"ampf\x04\x00\x00\x00aaaameta\x04\x00\x00\x00\x00\x00\x00\x00", blank)


class M4LChatDeviceTests(unittest.TestCase):
    def _assert_valid_build(self, out_dir, port=8791):
        amxd = out_dir / MCD.AMXD_NAME
        js_file = out_dir / MCD.JS_NAME
        self.assertTrue(amxd.is_file())
        self.assertTrue(js_file.is_file())

        raw = amxd.read_bytes()
        self.assertTrue(raw.startswith(b"ampf"))
        self.assertTrue(raw.endswith(b"\x00"))
        ptch_idx = raw.index(b"ptch")
        ptch_len = int.from_bytes(raw[ptch_idx + 4 : ptch_idx + 8], "little")
        self.assertEqual(ptch_len, len(raw) - ptch_idx - 8)

        _head, patch = D.read_amxd(amxd)
        p = patch["patcher"]
        self.assertEqual(p["openinpresentation"], 1)
        self.assertEqual(p["devicewidth"], 250.0)
        self.assertEqual(p["autosave"], 0)

        boxes = p["boxes"]
        texts = [b["box"].get("text") or b["box"].get("maxclass") for b in boxes]
        for required in ("plugin~", "plugout~", "live.thisdevice", "jsui", "pcontrol"):
            self.assertIn(required, texts)

        # Bit-transparent stereo audio pass-through preserved
        audio_lines = {(tuple(l["patchline"]["source"]), tuple(l["patchline"]["destination"])) for l in p["lines"]}
        self.assertIn((("obj-1", 0), ("obj-2", 0)), audio_lines)
        self.assertIn((("obj-1", 1), ("obj-2", 1)), audio_lines)

        # In-chain 250x169 jsui strip
        jsui = next(b["box"] for b in boxes if b["box"].get("maxclass") == "jsui")
        self.assertEqual(jsui["filename"], MCD.JS_NAME)
        self.assertEqual(jsui["presentation_rect"], [0.0, 0.0, 250.0, 169.0])

        # Float Chat toggle auto-opens on drop (parameter_initial=[1])
        flt = next(b["box"] for b in boxes if b["box"].get("maxclass") == "live.text")
        self.assertEqual(flt["text"], "Float Chat")
        valof = flt["saved_attribute_attributes"]["valueof"]
        self.assertEqual(valof["parameter_initial_enable"], 1)
        self.assertEqual(valof["parameter_initial"], [1])

        # Floating AI Chat subpatcher with jweb + thispatcher
        sub = next(b["box"]["patcher"] for b in boxes if b["box"].get("text") == "p hypnomix_ai_window")
        self.assertEqual(sub["autosave"], 0)
        self.assertEqual(sub["rect"], [860.0, 140.0, 420.0, 620.0])

        jweb = next(b["box"] for b in sub["boxes"] if b["box"].get("maxclass") == "jweb")
        self.assertEqual(jweb["rendermode"], 0)
        self.assertEqual(jweb["url"], f"http://127.0.0.1:{port}/m4l-chat")
        self.assertEqual(jweb["patching_rect"], [0.0, 0.0, 420.0, 620.0])

        sub_texts = [b["box"].get("text", "") for b in sub["boxes"]]
        self.assertIn("thispatcher", sub_texts)
        self.assertIn(f"js {MCD.JS_NAME} window", sub_texts)
        msg = next(t for t in sub_texts if "window flags float" in t)
        self.assertIn("window flags grow", msg)
        self.assertIn("HypnoMix AI Assistant", msg)
        self.assertIn("window exec", msg)

        js_src = js_file.read_text(encoding="utf-8")
        self.assertIn(f"http://127.0.0.1:{port}", js_src)
        self.assertNotIn("__PORT__", js_src)
        self.assertNotIn("__WIN_W__", js_src)
        for token in (
            "/api/m4l/context",
            "/api/m4l/poll",
            "/api/m4l/ack",
            "set_tempo",
            "set_track_mute",
            "set_track_solo",
            "set_track_volume",
            "set_track_pan",
            "select_track",
            "set_device_on",
            "set_device_param",
            "Pop Out AI Chat",
            "Sync Live Set",
            "Open Full App",
        ):
            self.assertIn(token, js_src)

        if shutil.which("node"):
            r = subprocess.run(
                ["node", "--check", str(js_file)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(15),
            )
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_build_with_synthetic_template(self):
        with tempfile.TemporaryDirectory() as td:
            tpl = Path(td) / "Max Audio Effect.amxd"
            _minimal_template(tpl)
            out = MCD.build(Path(td) / "out", tpl=tpl, port=8912)
            self._assert_valid_build(out, port=8912)

    @unittest.skipUnless(D.template() is not None, "Ableton Live Max Audio Effect template not installed here")
    def test_build_with_real_ableton_template(self):
        with tempfile.TemporaryDirectory() as td:
            out = MCD.build(Path(td) / "out", tpl=D.template())
            self._assert_valid_build(out, port=MCD.app_port())


class M4LChatUITests(unittest.TestCase):
    def setUp(self):
        MCU.reset_state()

    def tearDown(self):
        MCU.reset_state()

    def test_context_poll_action_queue_and_ack(self):
        code, ctx0 = MCU.handle_get("/api/m4l/context", {})
        self.assertEqual(code, 200)
        self.assertFalse(ctx0["connected"])
        self.assertIsNone(ctx0["live_set"])

        snap = {
            "tempo": 124.5,
            "time_signature": "4/4",
            "is_playing": True,
            "current_song_time": 16.0,
            "selected_track": "Lead Vocal",
            "tracks": [
                {
                    "index": 0,
                    "name": "Lead Vocal",
                    "mute": False,
                    "solo": False,
                    "arm": False,
                    "volume": 0.85,
                    "volume_display": "0.0 dB",
                    "panning": 0.0,
                    "panning_display": "C",
                    "devices": [{"index": 0, "name": "EQ Eight", "class_name": "Eq8", "on": True}],
                }
            ],
            "return_tracks": [],
            "master_track": {"index": 0, "name": "Master", "volume": 0.85, "volume_display": "0.0 dB", "devices": []},
        }
        code, res = MCU.handle_post("/api/m4l/context", snap)
        self.assertEqual((code, res["ok"], res["tracks"], res["tempo"]), (200, True, 1, 124.5))

        code, ctx1 = MCU.handle_get("/api/m4l/context", {})
        self.assertEqual(code, 200)
        self.assertTrue(ctx1["connected"])
        self.assertEqual(ctx1["live_set"]["selected_track"], "Lead Vocal")

        # Initial connect poll (since=-1) returns no old commands
        code, p0 = MCU.handle_get("/api/m4l/poll", {"since": "-1"})
        self.assertEqual((code, p0["seq"], p0["cmds"]), (200, 0, []))

        # Queue approved Live actions
        code, q1 = MCU.handle_post(
            "/api/m4l/action",
            {"action": "set_track_volume", "track": "Lead Vocal", "db": -2.5, "card_id": "m1_c0", "approved_by_user": True},
        )
        self.assertEqual((code, q1["ok"], q1["seq"]), (200, True, 1))
        code, q2 = MCU.handle_post("/api/m4l/action", {"action": "set_tempo", "bpm": 128.0, "approved_by_user": True})
        self.assertEqual((code, q2["seq"]), (200, 2))

        # Incremental poll returns both queued commands
        code, p1 = MCU.handle_get("/api/m4l/poll", {"since": "0"})
        self.assertEqual((code, p1["seq"], len(p1["cmds"])), (200, 2, 2))
        self.assertEqual(p1["cmds"][0]["track"], "Lead Vocal")
        self.assertEqual(p1["cmds"][1]["bpm"], 128.0)

        # Skip & Ack state persisted for UI
        code, sk = MCU.handle_post("/api/m4l/skip", {"card_id": "m1_c1"})
        self.assertEqual((code, sk["status"]), (200, "skipped"))
        code, ack = MCU.handle_post("/api/m4l/ack", {"id": 1, "ok": True, "detail": "Lead Vocal vol -2.5 dB"})
        self.assertEqual((code, ack["ok"]), (200, True))

        _, ctx2 = MCU.handle_get("/api/m4l/context", {})
        self.assertEqual(ctx2["decided"]["m1_c0"]["status"], "approved")
        self.assertEqual(ctx2["decided"]["m1_c1"]["status"], "skipped")
        self.assertEqual(ctx2["acks"]["1"]["detail"], "Lead Vocal vol -2.5 dB")

        # Invalid action rejected
        with self.assertRaises(ValueError):
            MCU.handle_post("/api/m4l/action", {"action": "delete_everything"})

    def test_send_with_live_context_injects_session_snapshot(self):
        MCU.handle_post(
            "/api/m4l/context",
            {
                "tempo": 118.0,
                "selected_track": "Bass",
                "tracks": [{"index": 0, "name": "Bass", "volume": 0.8, "volume_display": "-1.5 dB", "devices": []}],
            },
        )
        seen = {}

        def fake_send(prompt, view=None):
            seen["prompt"] = prompt
            with CH.LOCK:
                CH.CHAT["items"].append({"kind": "user", "text": prompt})

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(CH, "CONF", Path(td) / "ai.json"), mock.patch.object(CH, "send", fake_send):
                CH.CHAT["items"].clear()
                code, out = MCU.handle_post("/api/m4l/send", {"text": "Check low-end balance"})
                self.assertEqual((code, out["ok"], out["live_attached"]), (200, True, True))
                self.assertIn("Tempo: 118.0 BPM", seen["prompt"])
                self.assertIn("Bass", seen["prompt"])
                self.assertIn("```live-action", seen["prompt"])
                # Visible bubble stores clean user text
                self.assertEqual(CH.CHAT["items"][-1]["text"], "Check low-end balance")
                CH.CHAT["items"].clear()

    def test_render_m4l_chat_html_and_script_syntax(self):
        html = MCU.render_m4l_chat_html("tok-abc-123", nonce="nonce-xyz")
        self.assertIn('window.HX_TOKEN = "tok-abc-123";', html)
        self.assertIn('<script nonce="nonce-xyz">', html)
        self.assertIn("HypnoMix AI", html)
        self.assertIn("Ableton Live", html)
        self.assertIn("Scan & critique this mix", html)
        self.assertIn("modelPick", html)
        self.assertIn("window.max.outlet('resize', w, h)", html)
        # Strict CSP: no inline event handler attributes
        self.assertIsNone(re.search(r"\son(?:click|change|submit|keydown|load)\s*=", html, re.I))

        m = re.search(r"<script[^>]*>([\s\S]*?)</script>", html)
        self.assertIsNotNone(m)
        if shutil.which("node"):
            with tempfile.TemporaryDirectory() as td:
                js_path = Path(td) / "m4l_chat_inline.js"
                js_path.write_text(m.group(1), encoding="utf-8")
                r = subprocess.run(
                    ["node", "--check", str(js_path)],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=_timeouts.scaled(15),
                )
                self.assertEqual(r.returncode, 0, r.stderr)

        code, body, ctype, _extra, nonce = MCU.handle_get("/m4l-chat", {}, token="tok-http")
        self.assertEqual(code, 200)
        self.assertEqual(ctype, "text/html; charset=utf-8")
        self.assertTrue(nonce)
        self.assertIn(b'"tok-http"', body)


if __name__ == "__main__":
    unittest.main()
