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

    def test_two_block_prompt_caching_and_live_session_map(self):
        # Block 1 (static) must remain byte-for-byte identical when dynamic memory changes
        blocks_before = CH.anthropic_system_blocks()
        self.assertEqual(len(blocks_before), 2)
        self.assertEqual(blocks_before[0].get("cache_control"), CH.CACHE)
        self.assertNotIn("cache_control", blocks_before[1])

        AM.remember("Prefer -10 LUFS club masters with crisp snare", category="taste", home=self.home)
        blocks_after = CH.anthropic_system_blocks()
        self.assertEqual(blocks_before[0]["text"], blocks_after[0]["text"])
        self.assertIn("-10 LUFS club masters", blocks_after[1]["text"])

        # Live Session Map appears in dynamic tail with SOLO ALERT when engine is alive
        from hypnomix.app import daw as DW

        class _FakeEngine:
            def alive(self):
                return True

        old_engine = getattr(DW, "ENGINE", None)
        old_read = CH._engine_read
        old_daw_tools = CH.CHAT.get("daw_tools")
        try:
            DW.ENGINE = _FakeEngine()
            CH.CHAT["daw_tools"] = {"daw_tracks_list": {"engine": "tracks_list"}}

            def _fake_read(tool_name, args):
                if tool_name == "session_get_info":
                    return {"sessionName": "Night Drive", "tempoBpm": 124, "sampleRate": 48000, "transport": "stopped"}
                if tool_name == "tracks_list":
                    return {"tracks": [
                        {"id": "101", "name": "Lead Vocal", "type": "audio", "mute": False, "solo": True},
                        {"id": "102", "name": "Bass", "type": "audio", "mute": False, "solo": False},
                    ]}
                return {}

            CH._engine_read = _fake_read
            daw_blocks_1 = CH.anthropic_system_blocks()
            dyn = CH._session_map_dynamic_note()
            self.assertIn("--- LIVE SESSION MAP (DYNAMIC) ---", dyn)
            self.assertIn("Night Drive", dyn)
            self.assertIn("BPM: 124", dyn)
            self.assertIn("SOLO ALERT: soloed tracks active (Lead Vocal)", dyn)
            self.assertIn("101:Lead Vocal[S]", dyn)
            self.assertEqual(CH._soloed_track_names(), ["Lead Vocal"])
            # the map rides on the new message, never in the system prompt: a play, mute or solo change must not
            # invalidate the cached conversation that follows the system prompt
            self.assertNotIn("LIVE SESSION MAP", CH.dynamic_system_prompt())
            self.assertTrue(CH.with_session_map("make the vocal louder").startswith("[--- LIVE SESSION MAP (DYNAMIC) ---"))
            self.assertTrue(CH.with_session_map("make the vocal louder").endswith("\n\nmake the vocal louder"))

            # Mutating live session state (BPM/solo) updates Block 2 without busting Block 1's cache
            def _fake_read_2(tool_name, args):
                if tool_name == "session_get_info":
                    return {"sessionName": "Night Drive", "tempoBpm": 128, "sampleRate": 48000, "transport": "stopped"}
                if tool_name == "tracks_list":
                    return {"tracks": [
                        {"id": "101", "name": "Lead Vocal", "type": "audio", "mute": False, "solo": False},
                        {"id": "102", "name": "Bass", "type": "audio", "mute": False, "solo": False},
                    ]}
                return {}

            CH._engine_read = _fake_read_2
            daw_blocks_2 = CH.anthropic_system_blocks()
            self.assertEqual(daw_blocks_1, daw_blocks_2)          # both blocks unchanged by a session change
            self.assertIn("BPM: 128", CH.with_session_map("hi"))
            self.assertNotIn("SOLO ALERT", CH.with_session_map("hi"))
        finally:
            DW.ENGINE = old_engine
            CH._engine_read = old_read
            CH.CHAT["daw_tools"] = old_daw_tools

    def test_on_demand_playbooks_and_opt_in_learn_proposals(self):
        # remix-production has disable-model-invocation: true -> compact slug list by default, full desc on 'all'
        skills = {s["slug"]: s for s in AM.list_skills()}
        self.assertIn("remix-production", skills)
        self.assertFalse(skills["remix-production"]["auto_invoke"])

        compact_idx = AM.skills_and_guides_prompt_index(include_on_demand=False)
        self.assertIn("On-demand playbooks (load with read_skill):", compact_idx)
        self.assertIn("remix-production", compact_idx)
        full_idx = CH.tool("knowledge", {"action": "list", "name": "all"})
        self.assertIn("On-demand specialist playbooks:", full_idx)
        self.assertIn("Non-destructive remixing", full_idx)
        playbook_txt = CH.tool("knowledge", {"action": "read_skill", "name": "remix-production"})
        self.assertIn("Pre-Flight Check Before Full Bounce", playbook_txt)

        # Opt-in /learn proposal lifecycle via tool & HTTP API + schema_version stamp
        res = CH.tool("memory", {
            "action": "propose",
            "arg": json.dumps({
                "text": "Always de-ess vocals gently before plate reverb",
                "category": "workflow",
                "reason": "Repeated user correction",
            }),
        })
        self.assertIn("Proposed learning", res)
        props = AM.list_proposals(home=self.home)
        self.assertEqual(len(props), 1)
        pid = props[0]["id"]
        self.assertIn("Pending /learn proposals", AM.memory_prompt_block(home=self.home))

        # Approve via HTTP promotes into global memory with schema_version stamp
        code, body = CH.handle_post("/api/chat/memory", {"action": "approve_proposal", "id": pid})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["entry"]["schema_version"], AM.MEMORY_SCHEMA_VERSION)
        self.assertEqual(len(AM.list_proposals(home=self.home)), 0)
        self.assertTrue(any("de-ess vocals gently" in m["text"] for m in AM.load_memory(self.home)["global"]))

        # Propose + dismiss removes without saving
        code, body = CH.handle_post("/api/chat/memory", {"action": "propose", "text": "Temp idea", "category": "taste"})
        self.assertEqual(code, 200)
        pid2 = body["proposal"]["id"]
        code, body = CH.handle_post("/api/chat/memory", {"action": "dismiss_proposal", "id": pid2})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertFalse(any("Temp idea" in m["text"] for m in AM.load_memory(self.home)["global"]))


if __name__ == "__main__":
    unittest.main()
