"""Unit tests for hypnomix.live.oscquery and LiveOSCQuery auto-detect transport."""
from __future__ import annotations

import json
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from hypnomix.live import osc as live_osc
from hypnomix.live.oscquery import (
    LiveOSCQuery,
    ResponseTooLargeError,
    RootTreeGuardError,
    detect_live_transport,
    encode_osc_message,
)


def _make_handler(osc_port: int, oversized: bool = False):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, payload, status: int = 200):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            query = parsed.query

            if query == "HOST_INFO":
                self._send_json(
                    {
                        "NAME": "LiveOSCQuery",
                        "OSC_IP": "127.0.0.1",
                        "OSC_PORT": osc_port,
                        "OSC_TRANSPORT": "UDP",
                        "EXTENSIONS": {"VALUE": True, "RANGE": True},
                    }
                )
                return

            if path == "/huge":
                blob = {"FULL_PATH": "/huge", "VALUE": ["x" * 4096]}
                self._send_json(blob)
                return

            if path == "/":
                self._send_json({"FULL_PATH": "/", "DESCRIPTION": "root", "CONTENTS": {}})
                return

            if path == "/live/tempo" and query == "VALUE":
                self._send_json({"VALUE": [126.5]})
                return

            if path == "/tracks":
                self._send_json(
                    {
                        "FULL_PATH": "/tracks",
                        "CONTENTS": {
                            "1": {
                                "FULL_PATH": "/tracks/1",
                                "CONTENTS": {
                                    "name": {"VALUE": ["Lead Vocal"]},
                                    "volume": {"VALUE": [-3.5]},
                                    "mute": {"VALUE": [0]},
                                    "solo": {"VALUE": [0]},
                                },
                            },
                            "2": {
                                "FULL_PATH": "/tracks/2",
                                "CONTENTS": {
                                    "name": {"VALUE": ["Bass"]},
                                    "volume": {"VALUE": [-6.0]},
                                    "mute": {"VALUE": [1]},
                                    "solo": {"VALUE": [0]},
                                },
                            },
                        },
                    }
                )
                return

            if path == "/live/tracks/0/devices":
                self._send_json(
                    {
                        "FULL_PATH": "/live/tracks/0/devices",
                        "CONTENTS": {
                            "0": {
                                "FULL_PATH": "/live/tracks/0/devices/0",
                                "CONTENTS": {"name": {"VALUE": ["EQ Eight"]}},
                            },
                            "1": {
                                "FULL_PATH": "/live/tracks/0/devices/1",
                                "CONTENTS": {"name": {"VALUE": ["Compressor"]}},
                            },
                        },
                    }
                )
                return

            if path == "/live/tracks/0/devices/0/parameters":
                self._send_json(
                    {
                        "FULL_PATH": "/live/tracks/0/devices/0/parameters",
                        "CONTENTS": {
                            "0": {
                                "FULL_PATH": "/live/tracks/0/devices/0/parameters/0",
                                "CONTENTS": {
                                    "name": {"VALUE": ["1 Frequency A"]},
                                    "value": {"VALUE": [0.5], "RANGE": [{"MIN": 0.0, "MAX": 1.0}]},
                                },
                            }
                        },
                    }
                )
                return

            self._send_json({"error": "not found"}, status=404)

    return Handler


class LiveOSCQueryTests(unittest.TestCase):
    def setUp(self):
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("127.0.0.1", 0))
        self.udp.settimeout(2.0)
        self.osc_port = self.udp.getsockname()[1]

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self.osc_port))
        self.http_port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.client = LiveOSCQuery(host="127.0.0.1", http_port=self.http_port, timeout=2.0)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.udp.close()

    def test_root_tree_is_refused_unless_explicit(self):
        with self.assertRaises(RootTreeGuardError):
            self.client.get_node("/")
        root = self.client.get_node("/", allow_root=True)
        self.assertEqual(root["FULL_PATH"], "/")

    def test_response_size_cap_protects_against_huge_trees(self):
        small = LiveOSCQuery(host="127.0.0.1", http_port=self.http_port, max_bytes=256)
        with self.assertRaises(ResponseTooLargeError):
            small.get_node("/huge")

    def test_host_info_tracks_devices_params_and_snapshot(self):
        self.assertTrue(self.client.is_available())
        self.assertEqual(self.client.osc_port(), self.osc_port)
        self.assertAlmostEqual(self.client.tempo(), 126.5)

        tracks = self.client.list_tracks()
        self.assertEqual(len(tracks), 2)
        self.assertEqual(tracks[0]["name"], "Lead Vocal")
        self.assertEqual(tracks[0]["index"], 0)
        self.assertEqual(tracks[0]["number"], 1)
        self.assertEqual(self.client.tracks(), [(0, "Lead Vocal"), (1, "Bass")])

        found = self.client.find_track("lead")
        self.assertEqual(found["name"], "Lead Vocal")

        devs = self.client.get_track_devices("Lead Vocal")
        self.assertEqual([d["name"] for d in devs], ["EQ Eight", "Compressor"])

        params = self.client.get_device_params("Lead Vocal", 0)
        self.assertEqual(len(params), 1)
        self.assertEqual(params[0]["name"], "1 Frequency A")
        self.assertAlmostEqual(params[0]["value"], 0.5)

        snap = self.client.snapshot()
        self.assertEqual(snap["osc_port"], self.osc_port)
        self.assertEqual(len(snap["tracks"]), 2)

    def test_udp_writes_encode_osc_packets(self):
        self.client.set_tempo(128.0)
        pkt, _ = self.udp.recvfrom(4096)
        self.assertEqual(pkt, encode_osc_message("/live/tempo", 128.0))

        self.client.set_track_volume_db("Bass", -8.0)
        pkt, _ = self.udp.recvfrom(4096)
        self.assertEqual(pkt, encode_osc_message("/tracks/2/volume", -8.0))

        self.client.set_track_mute("Lead Vocal", True)
        pkt, _ = self.udp.recvfrom(4096)
        self.assertEqual(pkt, encode_osc_message("/tracks/1/mute", 1))

        self.client.play()
        pkt, _ = self.udp.recvfrom(4096)
        self.assertEqual(pkt, encode_osc_message("/live/song/start_playing", 1))

    def test_auto_detect_prefers_oscquery_and_falls_back_to_abletonosc(self):
        self.assertEqual(detect_live_transport(oscquery_port=self.http_port, timeout=1.0), "oscquery")
        self.assertEqual(live_osc.detect_transport(oscquery_port=self.http_port, timeout=1.0), "oscquery")

        conn = live_osc.connect_live(transport="auto", oscquery_port=self.http_port, probe_timeout=1.0)
        self.assertIsInstance(conn, LiveOSCQuery)
        self.assertEqual(conn.transport, "oscquery")

        # Unused port: detection falls back to AbletonOSC cleanly
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]
        sock.close()
        self.assertEqual(detect_live_transport(oscquery_port=closed_port, timeout=0.2), "abletonosc")


if __name__ == "__main__":
    unittest.main()
