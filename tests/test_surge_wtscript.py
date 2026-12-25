"""Wavetable scripts for Surge XT: the file format, where it goes, who may write it, and what the scripts sound like."""
from __future__ import annotations

import base64
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from hypnomix.app import chat as CH
from hypnomix.app import daw_app_tools as DAT
from hypnomix.app import daw_custom_device as DCD
from hypnomix.app import surge_wtscript as W

ROUTE = DCD.ROOT + "/wtscript"

# What Surge XT 1.4.0 does with a script, in small: init once, generate per frame, with only its own helpers in reach.
# Reads "file frames samples" from the command line and prints one line of measurements per frame.
LUA_STAND_IN = r"""
local floor_ok = {math = math, ipairs = ipairs, surge = {mod = {normalize_peaks = function(t)
  local top, o = 0, {}
  for i = 1, #t do top = math.max(top, math.abs(t[i])) end
  for i = 1, #t do o[i] = top > 0 and t[i] / top or t[i] end
  return o
end}}}
local f = assert(io.open(arg[1])); local text = f:read("*a"); f:close()
local chunk = setfenv and setfenv(assert(loadstring(text)), floor_ok) or assert(load(text, "script", "t", floor_ok))
chunk()
local frames, samples = tonumber(arg[2]), tonumber(arg[3])
local wt = floor_ok.init({frame_count = frames, sample_count = samples, frame = 1})
local before
for n = 1, frames do
  wt.frame = n
  local r = floor_ok.generate(wt)
  local mean, power, top, step, bad, inside = 0, 0, 0, 0, 0, 0
  for i = 1, #r do
    local v = r[i]
    if type(v) ~= "number" or v ~= v or math.abs(v) == math.huge then bad = bad + 1; v = 0 end
    mean, power, top = mean + v / #r, power + v * v / #r, math.max(top, math.abs(v))
    if i > 1 then inside = math.max(inside, math.abs(v - r[i - 1])) end
    if before then step = step + (v - before[i]) ^ 2 / #r end
  end
  print(string.format("%d %d %.9f %.9f %.9f %.9f %.9f", #r, bad, mean, math.sqrt(power), top, before and math.sqrt(step) or 1,
                      math.abs(r[1] - r[#r]) / inside))
  before = r
end
"""


def plant_surge(home: Path, version: str = "1.4.0") -> Path:
    """A stand-in for an installed Surge XT on a Mac: the bundle and the version it states."""
    b = home / "Library/Audio/Plug-Ins/VST3/Surge XT.vst3"
    (b / "Contents").mkdir(parents=True, exist_ok=True)
    (b / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": version}))
    return b


class Home(unittest.TestCase):
    """A Mac home folder of the test's own, with no plug-ins from the real computer in it."""

    def setUp(self) -> None:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.home = Path(td.name).resolve()
        from hypnomix.session import plugins as PL
        real = PL.system_folders

        def own(platform=None, home=None):
            return {k: [d for d in v if str(d).startswith(str(self.home))] for k, v in real(platform, home).items()}
        for p in (mock.patch.object(Path, "home", return_value=self.home), mock.patch.object(sys, "platform", "darwin"),
                  mock.patch("hypnomix.session.plugins.system_folders", own),
                  mock.patch.dict(os.environ, {"XDG_DATA_HOME": "", "XDG_CONFIG_HOME": "", "LOCALAPPDATA": ""})):
            p.start()
            self.addCleanup(p.stop)

    def files(self) -> list[str]:
        return sorted(p.relative_to(self.home).as_posix() for p in self.home.rglob("*.wtscript"))


class FormatTests(unittest.TestCase):
    def test_the_file_is_what_surge_xt_reads(self) -> None:
        # Surge XT 1.4.0: resolutionForResBase(n) = 32 << (n - 1), n from 1 to 8; frames from 1 to 256
        self.assertEqual(W.RES_BASE_TO_SAMPLES, {1: 32, 2: 64, 3: 128, 4: 256, 5: 512, 6: 1024, 7: 2048, 8: 4096})
        for hq, base, samples in ((False, "5", 512), (True, "7", 2048)):
            made = W.generate_surge_wtscript("bright bell", frames=128, hq=hq)
            self.assertTrue(made["wtscript_xml"].startswith('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?><wtscript><script lua="'))
            s = ET.fromstring(made["wtscript_xml"]).find("script")
            self.assertEqual((s.get("frames"), s.get("samples"), made["sample_count"]), ("128", base, samples))
            self.assertEqual(base64.b64decode(s.get("lua"), validate=True).decode("utf-8"), made["lua"])

    def test_limits(self) -> None:
        self.assertEqual([W.generate_surge_wtscript("x", frames=n)["frames"] for n in (None, 0, 1, 256, 512, 10 ** 9)], [64, 1, 1, 256, 256, 256])
        for bad in ("many", [], {}, float("inf")):
            with self.assertRaisesRegex(ValueError, "1 to 256"):
                W.generate_surge_wtscript("x", frames=bad)
        self.assertLess(len(W.generate_surge_wtscript("bass " * 100000, name="n" * 100000)["wtscript_xml"]), 6000)

    def test_a_name_can_never_become_lua(self) -> None:
        plain = W.generate_surge_wtscript("bell", name="NAME")["lua"]
        for name in ('x"; os.execute("open /") --', "a\nos.exit()", "]] io.open('x')", "\\", "../../etc/passwd", "a\x00b", "{0}{name}", "%s"):
            made = W.generate_surge_wtscript("bell", name=name)
            self.assertRegex(made["name"], r"^[\w -]+$")
            self.assertEqual(made["lua"].replace(f'wt.name = "{made["name"]}"', 'wt.name = "NAME"'), plain, name)
            self.assertNotRegex(made["filename"][:-len(".wtscript")], r"[./\\:\0]")
        self.assertEqual(W.generate_surge_wtscript("bell", name="Glühwürmchen Ночь")["name"], "Glühwürmchen Ночь")
        self.assertEqual(W.clean_name("con"), "con Wavetable")
        self.assertLessEqual(len(W.clean_name("夜" * 500).encode("utf-8")), 160)

    def test_the_description_picks_the_style(self) -> None:
        for text, want in (("heavy dubstep growl wobble", "dubstep_growl"), ("wide supersaw lead", "trance_supersaw"),
                           ("glassy bell", "glassy_bell"), ("dark reese", "reese_morph"), ("squelchy acid", "acid_sync"),
                           ("warm lush pad", "analog_warm_pad"), ("choir vowel", "vocal_formant"), ("evolving drone", "ambient_drone"),
                           ("something nice", W.DEFAULT_STYLE), ("a subtle paddle", W.DEFAULT_STYLE), ("", W.DEFAULT_STYLE)):
            self.assertEqual(W.select_wtscript_style(text)["id"], want, text)
        with self.assertRaisesRegex(ValueError, "ambient_drone"):
            W.select_wtscript_style("x", "nope")


class SoundTests(unittest.TestCase):
    def test_every_style_in_a_real_lua(self) -> None:
        lua = shutil.which("luajit") or shutil.which("lua")
        if not lua:
            self.skipTest("SKIPPED: no Lua program is installed here, so the eight wavetable scripts were NOT run")
        with tempfile.TemporaryDirectory() as td:
            run, script = Path(td, "run.lua"), Path(td, "script.lua")
            run.write_text(LUA_STAND_IN, encoding="utf-8")
            for sid in W.WTSCRIPT_STYLES:
                for words, frames, samples in (("", 64, 512), ("bright heavy", 256, 512), ("dark clean", 16, 2048), ("", 1, 512)):
                    script.write_text(W.generate_surge_wtscript(words, style=sid)["lua"], encoding="utf-8")
                    r = subprocess.run([lua, str(run), str(script), str(frames), str(samples)], capture_output=True, text=True, encoding="utf-8", timeout=120)
                    self.assertEqual(r.returncode, 0, f"{sid}: {r.stderr[:400]}")
                    rows = [[float(x) for x in line.split()] for line in r.stdout.splitlines()]
                    self.assertEqual(len(rows), frames, sid)
                    for n, (count, bad, mean, rms, top, step, seam) in enumerate(rows, 1):
                        with self.subTest(style=sid, words=words, frame=n):
                            self.assertEqual((count, bad), (samples, 0))
                            self.assertLess(abs(mean), 1e-6)                 # no constant offset
                            self.assertGreater(rms, 0.1)                     # not silent
                            self.assertAlmostEqual(top, 1.0, places=6)       # full level, never over
                            self.assertGreater(step, 0.0005)                 # each frame differs from the one before
                            if sid != "acid_sync":                           # a synced oscillator jumps; nothing else clicks
                                self.assertLess(seam, 1.4)               # end to start, against the steepest step inside


class FolderTests(Home):
    def where(self, platform="darwin") -> str:
        return W.user_data_dir(platform, self.home).relative_to(self.home).as_posix()

    def test_mac(self) -> None:
        self.assertEqual(self.where(), "Music/Surge Synth Team/Surge XT")           # a new 1.4.0 install
        (self.home / "Documents/Surge Synth Team/Surge XT").mkdir(parents=True)
        self.assertEqual(self.where(), "Documents/Surge Synth Team/Surge XT")
        (self.home / "Documents/Surge XT").mkdir()                                  # kept from an older version
        self.assertEqual(self.where(), "Documents/Surge XT")
        (self.home / "Music/Surge XT").mkdir(parents=True)
        self.assertEqual(self.where(), "Music/Surge XT")
        note = self.home / "Library/Application Support/Surge Synth Team/Surge XT/surgeUserDirectoryLocation.xml"
        note.parent.mkdir(parents=True)
        note.write_text(f"<surge-user-directory><path>{self.home}/Mine</path></surge-user-directory>", encoding="utf-8")
        self.assertEqual(self.where(), "Music/Surge XT")                            # the chosen folder is gone
        (self.home / "Mine").mkdir()
        self.assertEqual(self.where(), "Mine")
        note.write_text("<broken", encoding="utf-8")
        self.assertEqual(self.where(), "Music/Surge XT")

    def test_linux(self) -> None:
        self.assertEqual(self.where("linux"), ".Surge Synth Team/Surge XT")         # no documents folder at all
        (self.home / "Documents").mkdir()
        self.assertEqual(self.where("linux"), "Documents/Surge Synth Team/Surge XT")
        (self.home / "Documents/Surge XT").mkdir()
        self.assertEqual(self.where("linux"), "Documents/Surge XT")
        (self.home / ".config").mkdir()
        (self.home / ".config/user-dirs.dirs").write_text('# x\nXDG_DOCUMENTS_DIR="$HOME/Papiere"\n', encoding="utf-8")
        self.assertEqual(self.where("linux"), "Papiere/Surge Synth Team/Surge XT")
        (self.home / ".vst3/Surge XT.vst3").mkdir(parents=True)
        (self.home / ".vst3/SurgeXTUserData").mkdir()
        self.assertEqual(self.where("linux"), ".vst3/SurgeXTUserData")              # a portable copy

    def test_windows(self) -> None:
        with mock.patch("hypnomix.install._windows_documents", return_value=self.home / "OneDrive/Documents"):
            self.assertEqual(self.where("win32"), "OneDrive/Documents/Surge Synth Team/Surge XT")
            (self.home / "OneDrive/Documents/Surge XT").mkdir(parents=True)
            self.assertEqual(self.where("win32"), "OneDrive/Documents/Surge XT")


class SaveTests(Home):
    def test_missing_or_old_surge_is_said_plainly_and_nothing_is_written(self) -> None:
        for version, state, words in ((None, "missing", "not installed"), ("1.3.4", "old", "Surge XT 1.3.4 is installed")):
            if version:
                plant_surge(self.home, version)
            status, body = DCD.handle("POST", ROUTE, {"prompt": "bell", "save": True})
            self.assertEqual((status, body["ok"], body["surge"]["state"], body["surge"]["store_id"]), (422, False, state, "surge-xt"))
            self.assertIn(words, body["error"])
            self.assertIn("1.4.0", body["error"])
            res = DAT.execute("custom_device_wtscript", {"prompt": "bell"}, engine=mock.Mock(), srv=mock.Mock())
            self.assertEqual((res["ok"], res["surge"]["state"]), (False, state))
        self.assertEqual(self.files(), [])
        self.assertFalse((self.home / "Music").exists())

    def test_versions(self) -> None:
        for version, state in (("1.4.0", "ready"), ("1.4", "old"), ("1.10.0", "ready"), ("2.0.0", "ready"), ("", "unknown")):
            plant_surge(self.home, version)
            self.assertEqual(W.surge_status()["state"], state, version)
        (self.home / ".vst3/Surge XT.vst3").mkdir(parents=True)
        for sub, state in (("", "unknown"), ("wavetables", "old"), ("wavetables/Scripted/a.wtscript", "ready")):
            (self.home / ".local/share/surge-xt" / sub).mkdir(parents=True, exist_ok=True)
            with mock.patch.object(W, "_is_dir", lambda p: str(p).startswith(str(self.home)) and Path(p).is_dir()):
                self.assertEqual(W.surge_status("linux", self.home)["state"], state, sub)

    def test_a_preview_writes_nothing_and_save_never_overwrites(self) -> None:
        plant_surge(self.home)
        for save in (None, False, "true", 1):                                       # only a real yes writes
            self.assertEqual(DCD.handle("POST", ROUTE, {"prompt": "bell", "save": save})[0], 200)
        self.assertEqual(self.files(), [])
        folder = "Music/Surge Synth Team/Surge XT/Wavetables/HypnoDAW/"
        body = {"prompt": "glassy bell", "name": "My Bell", "save": True}
        status, first = DCD.handle("POST", ROUTE, body)
        self.assertEqual((status, first["filename"]), (200, "My Bell.wtscript"))
        self.assertIn("~", first["summary"])
        before = Path(first["saved_path"]).read_bytes()
        self.assertEqual(before.decode("utf-8"), first["wtscript_xml"])
        second = DCD.handle("POST", ROUTE, dict(body, style="acid_sync"))[1]
        self.assertEqual(self.files(), [folder + "My Bell 2.wtscript", folder + "My Bell.wtscript"])
        self.assertEqual(second["style"], "acid_sync")
        self.assertEqual(Path(first["saved_path"]).read_bytes(), before)

    def test_nobody_can_send_lua_or_name_a_folder(self) -> None:
        plant_surge(self.home)
        extra = {"custom_lua": "os.execute('x')", "lua": "os.execute('x')", "output_dir": str(self.home / "evil"),
                 "wtscript_output_dir": str(self.home / "evil")}
        for made in (DCD.handle("POST", ROUTE, dict(extra, prompt="bell", name="../../up", save=True))[1],
                     DAT.execute("custom_device_wtscript", dict(extra, prompt="bell", name="../../up"), engine=mock.Mock(), srv=mock.Mock())):
            self.assertTrue(made["saved_path"].startswith(str(self.home / "Music/Surge Synth Team/Surge XT/Wavetables/HypnoDAW") + os.sep))
        self.assertFalse((self.home / "evil").exists())
        for f in self.files():
            lua = base64.b64decode(ET.parse(self.home / f).getroot().find("script").get("lua")).decode("utf-8")
            self.assertNotIn("os.", lua)

    @unittest.skipIf(os.name == "nt", "SKIPPED: making a symbolic link needs extra rights on Windows, so it was NOT tested")
    def test_a_folder_that_leads_elsewhere_is_refused(self) -> None:
        plant_surge(self.home)
        (self.home / "other").mkdir()
        tables = self.home / "Music/Surge Synth Team/Surge XT/Wavetables"
        tables.mkdir(parents=True)
        (tables / "HypnoDAW").symlink_to(self.home / "other")
        status, body = DCD.handle("POST", ROUTE, {"prompt": "bell", "save": True})
        self.assertEqual(status, 400)
        self.assertIn("nothing was written", body["error"])
        self.assertEqual(self.files(), [])


class WiringTests(Home):
    def test_the_plan_carries_a_preview_only_where_it_makes_sense(self) -> None:
        plan = lambda prompt, **k: DCD.plan_custom_device(prompt, platform="darwin", **k)
        with mock.patch.object(DCD.AIR, "recommend_for_intent", return_value={
                "recommended": [], "store_install_supported": True, "quality_gate": {}, "store_version": ""}):
            self.assertIsNone(plan("warm analog synth")["surge_wtscript"])          # not here, not asked for
            asked = plan("a Surge XT wavetable bell")["surge_wtscript"]
            self.assertEqual((asked["surge"]["usable"], asked["store_install_supported"]), (False, True))
            plant_surge(self.home)
            here = plan("glassy FM bell keys")
            self.assertEqual((here["surge_wtscript"]["style"], here["surge_wtscript"]["name"]), ("glassy_bell", W.clean_name(here["name"])))
            self.assertEqual(len(here["surge_wtscript"]["styles"]), 8)
            # the window sends the picked sound too: the person's own words decide, and it only fills in when they say nothing
            styled = lambda prompt: plan(prompt, archetype_id="dubstep_growl")["surge_wtscript"]["style"]
            self.assertEqual((styled("dark drone"), styled("something nice")), ("ambient_drone", "dubstep_growl"))
            self.assertIsNone(plan("glassy FM bell keys", quality_priority="fast")["surge_wtscript"])
            self.assertIsNone(plan("dubstep growl", kind="fx_rack")["surge_wtscript"])
        self.assertEqual(self.files(), [])

    def test_the_assistant_writes_only_after_a_yes(self) -> None:
        plant_surge(self.home)
        self.assertFalse(DAT.is_read_only("custom_device_wtscript"))
        call = {"action": "custom_device_wtscript", "params": json.dumps({"prompt": "glassy bell", "name": "Bell"})}
        asked = {}
        with mock.patch.object(CH, "autonomy_mode", return_value="ask_always"), mock.patch.object(CH, "_set_item"):
            with mock.patch.object(CH, "ask_ok", side_effect=lambda *a, **k: asked.update(k) or False):
                self.assertIn("cancelled", CH._tool("studio_control", call))
            self.assertEqual(self.files(), [])
            self.assertIn("never over another file", asked["undo_text"])
            with mock.patch.object(CH, "ask_ok", return_value=True), mock.patch.object(CH, "record_turn_change"):
                self.assertIn("Bell.wtscript", str(CH._tool("studio_control", call)))
        self.assertEqual(len(self.files()), 1)

    def test_no_brand_names_in_what_people_read(self) -> None:
        shown = json.dumps(W.list_wtscript_styles()) + "".join(W.generate_surge_wtscript("", style=s)["lua"] for s in W.WTSCRIPT_STYLES)
        self.assertIsNone(re.search(r"(?i)juno|\b303\b|rhodes|skrillex|vital", shown))


class ServerTests(unittest.TestCase):
    def test_a_foreign_page_cannot_reach_the_route(self) -> None:
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        srv = AppServer()
        try:
            body = json.dumps({"prompt": "bell", "save": True}).encode()
            head = {"Content-Type": "application/json"}
            ok = dict(head, **{"X-Hypnomix": srv.token})
            refused = [srv.request("POST", ROUTE, body, h)[0] for h in (
                head, dict(head, **{"X-Hypnomix": "wrong"}), dict(ok, Origin="https://example.com"),
                dict(ok, **{"Sec-Fetch-Site": "cross-site"}), dict(ok, Host="example.com"))]
            plan = [srv.request("POST", DCD.ROOT + "/plan", body, h)[0] for h in (head, dict(ok, Origin="https://example.com"))]
            self.assertEqual(refused, [403] * 5)
            self.assertEqual(plan, [403] * 2)                                       # the same answer its neighbours give
            self.assertIn(srv.request("POST", ROUTE, body, ok)[0], (200, 422))      # 422: no Surge XT in this empty home
            self.assertEqual(srv.request("GET", ROUTE, None, {"X-Hypnomix": srv.token})[0], 404)
        finally:
            srv.close()


if __name__ == "__main__":
    unittest.main()
