"""Tests for the opt-in Local Offline Listener Beta (Gemma 4 E4B via llama.cpp) in hypnomix.ears.critique."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.ears import critique


class TestLocalListenerBeta(unittest.TestCase):
    def test_local_provider_registered_and_not_auto_selected(self):
        self.assertIn("local", critique.LISTENERS)
        self.assertTrue(critique.LISTENERS["local"]["local"])
        self.assertEqual(critique.LISTENERS["local"]["model"], "gemma-4-E4B-it-Q4_0")
        with mock.patch.object(critique, "_conf", return_value={}):
            with mock.patch.dict(os.environ, {}, clear=True):
                prov, _, _, _ = critique.listener()
                self.assertEqual(prov, "openrouter")

    def test_explicit_local_provider_uses_local_defaults(self):
        with mock.patch.object(critique, "_conf", return_value={}):
            with mock.patch.dict(os.environ, {"HYPNOMIX_LOCAL_LLM_URL": "http://127.0.0.1:9090/v1"}, clear=True):
                prov, base, model, key = critique.listener(provider="local")
                self.assertEqual(prov, "local")
                self.assertEqual(base, "http://127.0.0.1:9090/v1")
                self.assertEqual(model, "gemma-4-E4B-it-Q4_0")
                self.assertEqual(key, "local-no-key")

    def test_strip_thought_channel(self):
        raw = "<|channel>thought\nInternal reasoning...\n<channel|>**Mix Review**\n1. Boost 2-4 kHz."
        self.assertEqual(critique.strip_thought_channel(raw), "**Mix Review**\n1. Boost 2-4 kHz.")
        plain = "Plain markdown notes."
        self.assertEqual(critique.strip_thought_channel(plain), plain)

    def test_estimate_local_is_zero_cost(self):
        with mock.patch.object(critique, "duration", return_value=240.0):
            est = critique.estimate("song.wav", "local", "gemma-4-E4B-it-Q4_0")
            self.assertEqual(est["cost"], 0.0)
            self.assertIn("locally", est["basis"])

    def test_listen_local_cli_invokes_jinja_and_strips_thought(self):
        with tempfile.TemporaryDirectory() as td:
            song = Path(td) / "song.wav"
            song.write_bytes(b"RIFF0000WAVEfmt ")
            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                if cmd[0].endswith("llama-mtmd-cli"):
                    return mock.Mock(returncode=0, stdout="<|channel>thought\ncheck\n<channel|>Actionable mix notes.", stderr="")
                return mock.Mock(returncode=0, stdout="", stderr="")

            env = {
                "HYPNOMIX_LOCAL_MODEL": "/models/gemma-4-E4B-it-Q4_0.gguf",
                "HYPNOMIX_LOCAL_MMPROJ": "/models/mmproj-gemma-4-E4B-it-Q8_0.gguf",
            }
            with mock.patch.object(critique, "_conf", return_value={}), \
                 mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(critique.shutil, "which", return_value="/opt/homebrew/bin/llama-mtmd-cli"), \
                 mock.patch.object(critique.subprocess, "run", side_effect=fake_run), \
                 mock.patch.object(critique, "remember"):
                text, usage = critique.listen(song, provider="local")

            self.assertEqual(text, "Actionable mix notes.")
            self.assertEqual(usage["provider"], "local")
            self.assertEqual(usage["cost"], 0.0)
            cli_cmd = [c for c in calls if c[0].endswith("llama-mtmd-cli")][0]
            self.assertIn("--jinja", cli_cmd)
            self.assertIn("24576", cli_cmd)
            self.assertIn("4096", cli_cmd)


if __name__ == "__main__":
    unittest.main()
