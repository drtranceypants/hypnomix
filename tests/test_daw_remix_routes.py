"""HTTP route tests for /api/daw/remix/* and REAPER gating on /api/daw/generate*."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW

REAPER_ERROR = (
    "Generative AI tools are disabled for REAPER. Switch to HypnoMix Studio or Ableton Live."
)


class DawRemixRoutesTests(unittest.TestCase):
    def test_remix_status_reaper_vs_studio_vs_live(self):
        code, body = DW.handle_get("/api/daw/remix/status", {"daw": "reaper"}, "tok")
        self.assertEqual(code, 200)
        self.assertFalse(body["allowed"])
        self.assertEqual(body["disabled_for_daw"], "reaper")

        for allowed_daw in ("ardour", "live"):
            code, body = DW.handle_get("/api/daw/remix/status", {"daw": allowed_daw}, "tok")
            self.assertEqual(code, 200)
            self.assertTrue(body["allowed"], f"Expected allowed=True for {allowed_daw}")
            self.assertFalse(body.get("disabled_for_daw"))

    def test_remix_status_uses_prefs_daw_when_query_omitted(self):
        with mock.patch("hypnomix.workflow.prefs.daw", return_value="reaper"):
            code, body = DW.handle_get("/api/daw/remix/status", {}, "tok")
            self.assertEqual(code, 200)
            self.assertFalse(body["allowed"])
            self.assertEqual(body["disabled_for_daw"], "reaper")

        with mock.patch("hypnomix.workflow.prefs.daw", return_value="ardour"):
            code, body = DW.handle_get("/api/daw/remix/status", {}, "tok")
            self.assertEqual(code, 200)
            self.assertTrue(body["allowed"])
            self.assertFalse(body.get("disabled_for_daw"))

    def test_generate_status_includes_reaper_gate_fields(self):
        code, body = DW.handle_get("/api/daw/generate/status", {"daw": "reaper"}, "tok")
        self.assertEqual(code, 200)
        self.assertFalse(body["allowed"])
        self.assertEqual(body["disabled_for_daw"], "reaper")

        for allowed_daw in ("ardour", "live"):
            code, body = DW.handle_get("/api/daw/generate/status", {"daw": allowed_daw}, "tok")
            self.assertEqual(code, 200)
            self.assertTrue(body["allowed"])
            self.assertIsNone(body["disabled_for_daw"])
            self.assertIn("engines", body)

    def test_reaper_blocks_all_generative_post_routes_with_403(self):
        routes = (
            "/api/daw/generate",
            "/api/daw/remix/analyze",
            "/api/daw/remix/build",
            "/api/daw/remix/export_als",
            "/api/daw/remix/render_stems",
        )
        for route in routes:
            code, body = DW.handle_post(route, {"daw": "reaper"})
            self.assertEqual(code, 403, f"Expected 403 for {route} with body daw=reaper")
            self.assertEqual(
                body,
                {
                    "ok": False,
                    "error": REAPER_ERROR,
                    "disabled_for_daw": "reaper",
                },
            )

        with mock.patch("hypnomix.workflow.prefs.daw", return_value="reaper"):
            for route in routes:
                code, body = DW.handle_post(route, {})
                self.assertEqual(code, 403, f"Expected 403 for {route} when prefs.daw()==reaper")
                self.assertEqual(body["disabled_for_daw"], "reaper")
                self.assertFalse(body["ok"])
                self.assertEqual(body["error"], REAPER_ERROR)

    def test_remix_analyze_allowed_for_studio_and_live(self):
        for allowed_daw in ("ardour", "live"):
            code, body = DW.handle_post(
                "/api/daw/remix/analyze",
                {"daw": allowed_daw, "bpm": 128, "root": "A", "scale": "Minor", "bars": 32},
            )
            self.assertEqual(code, 200, f"analyze failed for {allowed_daw}: {body}")
            self.assertTrue(body.get("ok", True))
            bp = body.get("blueprint", body)
            self.assertIn("sections", bp)
            self.assertIn("bpm", bp)

    def test_remix_build_allowed_for_studio_and_live(self):
        for allowed_daw in ("ardour", "live"):
            code, body = DW.handle_post(
                "/api/daw/remix/build",
                {
                    "daw": allowed_daw,
                    "genre": "dubstep",
                    "substyle": "melodic_chill",
                    "engine_mode": "daw_native",
                    "root": "A",
                    "scale": "Minor",
                    "target_bpm": 140,
                    "bars": 32,
                    "daw_target": "ableton" if allowed_daw == "live" else "studio",
                },
            )
            self.assertEqual(code, 200, f"build failed for {allowed_daw}: {body}")
            self.assertTrue(body.get("ok", True))
            self.assertTrue(body.get("tracks"), f"Expected tracks for {allowed_daw}")

    def test_remix_export_als_allowed_for_studio_and_live(self):
        with tempfile.TemporaryDirectory() as tmp:
            for allowed_daw in ("ardour", "live"):
                out_file = Path(tmp) / f"remix_{allowed_daw}.als"
                code, body = DW.handle_post(
                    "/api/daw/remix/export_als",
                    {
                        "daw": allowed_daw,
                        "output_path": str(out_file),
                        "out_path": str(out_file),
                        "path": str(out_file),
                        "genre": "dubstep",
                        "substyle": "melodic_chill",
                        "root": "A",
                        "scale": "Minor",
                        "target_bpm": 140,
                        "bars": 16,
                    },
                )
                self.assertEqual(code, 200, f"export_als failed for {allowed_daw}: {body}")
                self.assertTrue(body.get("ok"))
                self.assertTrue(body.get("path"))
                self.assertTrue(Path(body["path"]).is_file())

    def test_remix_render_stems_allowed_for_studio_and_live(self):
        fake_res = {
            "ok": True,
            "stem_dir": "/tmp/fake_stems",
            "host_lufs": -16.0,
            "stems": [
                {"id": "drums", "name": "Dubstep Drums", "role": "drums", "path": "/tmp/fake_stems/drums.wav", "lufs": -22.5, "target_lufs": -22.5, "peak_dbfs": -2.0},
            ],
        }
        with mock.patch("hypnomix.app.daw_remix.render_blended_stems", return_value=fake_res, create=True) as mocked:
            for allowed_daw in ("ardour", "live"):
                payload = {
                    "daw": allowed_daw,
                    "bpm": 140,
                    "host_audio_paths": ["/tmp/song.wav"],
                    "remix": {"tracks": []},
                }
                code, body = DW.handle_post("/api/daw/remix/render_stems", payload)
                self.assertEqual(code, 200, f"render_stems failed for {allowed_daw}: {body}")
                self.assertTrue(body.get("ok"))
                self.assertEqual(body.get("host_lufs"), -16.0)
                self.assertEqual(len(body.get("stems", [])), 1)
            self.assertEqual(mocked.call_count, 2)

    def test_generate_post_allowed_for_studio_and_live(self):
        for allowed_daw in ("ardour", "live"):
            code, body = DW.handle_post(
                "/api/daw/generate",
                {
                    "daw": allowed_daw,
                    "mode": "part",
                    "engine": "midi",
                    "instrument": "bass",
                    "style": "house",
                    "root": "A",
                    "scale": "Minor",
                    "bpm": 124,
                    "bars": 4,
                },
            )
            self.assertEqual(code, 200, f"generate failed for {allowed_daw}: {body}")
            self.assertTrue(body["ok"])
            self.assertEqual(len(body["takes"]), 3)


if __name__ == "__main__":
    unittest.main()
