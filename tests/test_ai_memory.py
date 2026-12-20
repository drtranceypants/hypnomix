"""Tests for cross-session AI memory, non-destructive chat archive, and preloaded skills/guides."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest

from hypnomix.app import ai_memory as AM, chat as CH, server as S


class TestAIMemoryAndSkills(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.work = self.root / "work"
        self.home.mkdir()
        self.work.mkdir()
        self._old_home_env = os.environ.get("HYPNOMIX_HOME")
        os.environ["HYPNOMIX_HOME"] = str(self.home)
        self._old_work = S.work
        S.work = lambda: self.work
        CH.CHAT.update(id="testchat1", items=[], history=[], provider=None, busy=False, pending=None, error="")

    def tearDown(self):
        S.work = self._old_work
        if self._old_home_env is None:
            os.environ.pop("HYPNOMIX_HOME", None)
        else:
            os.environ["HYPNOMIX_HOME"] = self._old_home_env
        self._tmp.cleanup()

    def test_remember_dedup_project_forget_and_scrub(self):
        e1 = AM.remember("Prefer warm analog low end and gentle -11 LUFS masters", category="taste", home=self.home)
        e2 = AM.remember("  prefer warm analog low end and gentle -11 LUFS masters  ", category="taste", home=self.home)
        self.assertEqual(e1["id"], e2["id"])
        self.assertEqual(len(AM.load_memory(self.home)["global"]), 1)

        # Secret scrubbing
        e_sec = AM.remember("Never store sk-ant-1234567890abcdefghij in memory", home=self.home)
        self.assertNotIn("sk-ant-", e_sec["text"])
        self.assertIn("[redacted]", e_sec["text"])

        # Project-scoped memory
        AM.remember("Keep lead vocal dry in verse 1", project="Midnight Train", home=self.home)
        mem = AM.load_memory(self.home)
        self.assertIn("Midnight Train", mem["projects"])

        # Human-readable memory.md mirror exists
        md = AM.memory_md_path(self.home).read_text(encoding="utf-8")
        self.assertIn("warm analog low end", md)
        self.assertIn("Midnight Train", md)

        # Forget by phrase & id
        removed = AM.forget("warm analog", home=self.home)
        self.assertEqual(removed, 1)
        removed_p = AM.forget("dry in verse", project="Midnight Train", home=self.home)
        self.assertEqual(removed_p, 1)
        self.assertNotIn("Midnight Train", AM.load_memory(self.home)["projects"])

    def test_system_prompt_preloads_skills_branding_and_dynamic_memory(self):
        AM.remember("Loves Bon Iver vocal stacks and felt piano", category="taste", home=self.home)
        (self.home / "review-taste.json").write_text(
            json.dumps({"traits": [{"text": "Harmonies sit 3 dB below lead", "keep": True},
                                   {"text": "Dropped trait", "keep": False}]}),
            encoding="utf-8",
        )
        (self.home / "preferences.json").write_text(
            json.dumps({"harmony": {"reference": "lead"}, "taste": {"timing_amount": 0.4}}),
            encoding="utf-8",
        )

        sp = CH.system_prompt()
        self.assertIn("HypnoDAW", sp)
        self.assertIn("Preloaded skills & guides", sp)
        self.assertIn("first-pass", sp)
        self.assertIn("mix-engineer", sp)
        self.assertIn("--- USER MEMORY & TASTE (DYNAMIC) ---", sp)
        self.assertIn("Loves Bon Iver vocal stacks and felt piano", sp)
        self.assertIn("Harmonies sit 3 dB below lead", sp)
        self.assertNotIn("Dropped trait", sp)
        self.assertIn("harmony alignment=lead", sp)
        # Dynamic memory must be placed AFTER the static Reference section for prompt-cache hygiene
        self.assertGreater(sp.index("--- USER MEMORY & TASTE (DYNAMIC) ---"), sp.index("Reference (written for terminal agents"))

    def test_skills_and_guides_loader(self):
        skills = AM.list_skills()
        slugs = {s["slug"] for s in skills}
        self.assertIn("first-pass", slugs)
        self.assertIn("mix-engineer", slugs)
        self.assertIn("mastering-engineer", slugs)

        text = AM.read_skill("first-pass")
        self.assertGreater(len(text), 100)

        guides = AM.list_guides()
        gnames = {g["name"] for g in guides}
        self.assertIn("LESSONS.md", gnames)
        self.assertIn("HUMAN-FIRST.md", gnames)

        gtext = AM.read_guide("HUMAN-FIRST.md")
        self.assertGreater(len(gtext), 100)
        # Path traversal cannot escape bundled guides
        bad = AM.read_guide("../../etc/passwd")
        self.assertIn("Unknown guide", bad)

    def test_non_destructive_reset_archive_switch_and_recall(self):
        CH.CHAT["id"] = "chat_aaa1"
        CH.CHAT["items"] = [
            {"kind": "user", "text": "Make the chorus bass punchier with HypnoBass"},
            {"kind": "assistant", "text": "Boosted 80 Hz gently and added subtle saturation."},
        ]
        CH.CHAT["history"] = [
            {"role": "user", "content": "Make the chorus bass punchier with HypnoBass"},
            {"role": "assistant", "content": "Boosted 80 Hz gently and added subtle saturation."},
        ]
        CH.reset()
        self.assertEqual(CH.CHAT["items"], [])
        self.assertNotEqual(CH.CHAT["id"], "chat_aaa1")

        # Archived chat is listed & searchable
        archived = AM.list_archived_chats(self.work)
        self.assertEqual(len(archived), 1)
        self.assertEqual(archived[0]["id"], "chat_aaa1")
        self.assertIn("HypnoBass", archived[0]["title"])

        hits = AM.search_archived_chats(self.work, "punchier HypnoBass")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], "chat_aaa1")

        # Switch back restores items and history
        st = CH.switch_chat("chat_aaa1")
        self.assertEqual(st["id"], "chat_aaa1")
        self.assertEqual(len(CH.CHAT["items"]), 2)

    def test_tools_and_http_routes(self):
        # Verify strict tool schemas include the new tools
        atools = {t["name"]: t for t in CH.anthropic_tools()}
        for name in ("memory", "knowledge"):
            self.assertIn(name, atools)
            self.assertTrue(atools[name]["strict"])

        # Tool dispatch
        res = CH.tool("memory", {"action": "remember", "arg": json.dumps({"text": "Prefer 24-bit 48kHz WAV exports", "category": "workflow", "project": ""})})
        self.assertIn("Remembered", res)
        sk = CH.tool("knowledge", {"action": "read_skill", "name": "mix-engineer"})
        self.assertGreater(len(sk), 100)
        gd = CH.tool("knowledge", {"action": "read_guide", "name": "LESSONS.md"})
        self.assertGreater(len(gd), 100)

        # HTTP routes
        code, body = CH.handle_get("/api/chat/memory", {})
        self.assertEqual(code, 200)
        self.assertTrue(any("48kHz" in m["text"] for m in body["global"]))

        code, body = CH.handle_post("/api/chat/memory", {"action": "add", "text": "Use subtle plate reverb on snare", "category": "taste", "project": ""})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        mid = body["entry"]["id"]

        code, body = CH.handle_post("/api/chat/memory", {"action": "forget", "id": mid})
        self.assertEqual(code, 200)
        self.assertEqual(body["removed"], 1)

        code, body = CH.handle_get("/api/chat/skills", {})
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(body["skills"]), 7)
        self.assertGreaterEqual(len(body["guides"]), 10)

        code, body = CH.handle_get("/api/chat/history", {})
        self.assertEqual(code, 200)
        self.assertIn("chats", body)


if __name__ == "__main__":
    unittest.main()
