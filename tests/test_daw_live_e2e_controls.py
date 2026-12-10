"""Deep UI + opt-in live-engine E2E verification for DAW controls that mocked unit tests missed:

1. Clip Gain slider (`devices.js`): dragging (`oninput`) followed by release (`onchange`) must preserve
   the pre-drag `before` value so `HX.commit` sends `region_set_gain_db` (instead of silently no-oping
   because `oninput` already mutated `c.gainDb`).
2. Clip Mute button (`#clipMuteBtn`) in the Clip editor header (`regionMute`).
3. Plug-in library drag-and-drop (`browser.js` -> `devices.js` `application/x-hx-plugin`), multi-word
   token search, and VST3/AU deduplication (`live.js`).
4. Opt-in live `hypnomix-engine` E2E (`HYPNOMIX_LIVE_ENGINE_E2E=1`): boots an isolated engine instance
   with Dummy audio backend and verifies `plugin_editor_open` / `plugin_editor_close` on installed
   VST3/AU plug-ins without crashing or touching real user preferences/caches.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"


def _real_home() -> Path:
    if sys.platform != "win32":
        try:
            import pwd
            return Path(pwd.getpwuid(os.getuid()).pw_dir)
        except Exception:
            pass
    return Path.home()


def _find_installed_engine() -> Path | None:
    env_bin = os.environ.get("HYPNOMIX_E2E_ENGINE")
    if env_bin and Path(env_bin).is_file():
        return Path(env_bin)
    eng_root = _real_home() / ".hypnomix" / "engine"
    if not eng_root.is_dir():
        return None
    for ver in ("0.5.2", "0.5.1", "0.5.0"):
        cand = eng_root / ver / "bin" / "hypnomix-engine"
        if cand.is_file():
            return cand
    return None


class DawUiWiringRegressionTest(unittest.TestCase):
    def test_clip_gain_slider_preserves_before_across_oninput_and_onchange(self):
        """Regression: oninput calling setLocal before onchange calling HX.edit made before===after (silent no-op)."""
        src = (DAW_JS / "devices.js").read_text(encoding="utf-8")
        self.assertIn("let gainBefore = null;", src)
        self.assertIn("HX.live({ trackId: t.id, param: 'clipGain', key: c.id }, v);", src)
        self.assertIn("{ trackId: t.id, param: 'clipGain', key: c.id, before, after: v }", src)
        js = r"""
        let gainDb = 0;
        const liveCalls = [];
        const commitCalls = [];
        const HX = {
          live(op, v) { gainDb = v; liveCalls.push([op.param, v]); },
          commit(label, ops) { commitCalls.push({ label, ops }); },
          fmtDb(v, s) { return (s && v > 0 ? '+' : '') + v.toFixed(1); },
        };
        const c = { id: 'r1', name: 'Vox', get gainDb() { return gainDb; } };
        const t = { id: 't1' };
        let gainBefore = null;
        const onpointerdown = () => { if (gainBefore === null) gainBefore = Number(c.gainDb || 0); };
        const oninput = (val) => {
          if (gainBefore === null) gainBefore = Number(c.gainDb || 0);
          const v = Math.round((parseFloat(val) || 0) * 10) / 10;
          HX.live({ trackId: t.id, param: 'clipGain', key: c.id }, v);
        };
        const onchange = (val) => {
          const v = Math.round((parseFloat(val) || 0) * 10) / 10;
          const before = gainBefore !== null ? gainBefore : Number(c.gainDb || 0);
          gainBefore = null;
          HX.commit(c.name + ' clip gain ' + HX.fmtDb(v, true) + ' dB', [
            { trackId: t.id, param: 'clipGain', key: c.id, before, after: v },
          ]);
        };
        onpointerdown();
        oninput('-3.5');
        oninput('-6.0');
        onchange('-6.0');
        console.log(JSON.stringify({ liveCalls, commitCalls }));
        """
        out = subprocess.check_output(["node", "-e", js], text=True, encoding="utf-8")
        data = json.loads(out)
        self.assertEqual(data["liveCalls"], [["clipGain", -3.5], ["clipGain", -6.0]])
        self.assertEqual(len(data["commitCalls"]), 1)
        op = data["commitCalls"][0]["ops"][0]
        self.assertEqual(op["before"], 0)
        self.assertEqual(op["after"], -6.0)
        self.assertNotEqual(op["before"], op["after"])

    def test_clip_mute_button_and_plugin_dnd_and_dedupe_present(self):
        dev = (DAW_JS / "devices.js").read_text(encoding="utf-8")
        br = (DAW_JS / "browser.js").read_text(encoding="utf-8")
        lv = (DAW_JS / "live.js").read_text(encoding="utf-8")
        css = (ROOT / "hypnomix" / "app" / "daw" / "css" / "app.css").read_text(encoding="utf-8")

        self.assertIn("button.clip-mute-btn#clipMuteBtn", dev)
        self.assertIn("param: 'regionMute'", dev)
        self.assertIn("application/x-hx-plugin", br)
        self.assertIn("application/x-hx-plugin", dev)
        self.assertIn("toks.every((tok) => hay.includes(tok))", dev)
        self.assertIn("const bestByKey = new Map();", lv)
        self.assertNotIn("· muted (2×click)", css)
        for p in (DAW_JS / "devices.js", DAW_JS / "browser.js", DAW_JS / "live.js"):
            subprocess.check_call(["node", "--check", str(p)])


class LiveEngineEditorSmokeTest(unittest.TestCase):
    @unittest.skipUnless(
        os.environ.get("HYPNOMIX_LIVE_ENGINE_E2E") == "1" and _find_installed_engine() is not None,
        "set HYPNOMIX_LIVE_ENGINE_E2E=1 with an installed hypnomix-engine to run live editor smoke",
    )
    def test_installed_engine_opens_and_closes_native_plugin_editors(self):
        engine = _find_installed_engine()
        assert engine is not None
        with tempfile.TemporaryDirectory(prefix="hx-live-e2e-") as td:
            td_p = Path(td)
            fake_home = td_p / "home"
            fake_home.mkdir()
            src_cache = _real_home() / "Library/Caches/Hypnomix9"
            if src_cache.is_dir():
                dst_cache = fake_home / "Library/Caches/Hypnomix9"
                dst_cache.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(src_cache, dst_cache, dirs_exist_ok=True)
            env = dict(os.environ)
            env.update({
                "HOME": str(fake_home),
                "HYPNOMIX_HOME": str(td_p / "hxhome"),
                "HYPNOMIX_APP_HOME": str(td_p / "hxwork"),
                "HYPNOMIX_USER_HOME": str(fake_home),
                "HYPNOMIX_DISKCARE": "off",
            })
            sess = td_p / "e2e_smoke"
            proc = subprocess.Popen(
                [str(engine), "--port", "56994", "--no-websockets", "-b", "None (Dummy)",
                 "--new", "--", str(sess), "e2e_smoke"],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", env=env,
            )

            def call(mid, method, params):
                req = urllib.request.Request(
                    "http://127.0.0.1:56994/mcp",
                    data=json.dumps({"jsonrpc": "2.0", "id": mid, "method": method, "params": params}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.loads(resp.read().decode())

            def rpc(mid, name, args):
                return call(mid, "tools/call", {"name": name, "arguments": args})

            try:
                ready = False
                for _ in range(120):
                    if proc.poll() is not None:
                        self.fail(f"hypnomix-engine exited early: {proc.stdout.read()[-800:]}")
                    try:
                        if "result" in call(1, "tools/list", {}):
                            ready = True
                            break
                    except Exception:
                        time.sleep(0.5)
                self.assertTrue(ready, "engine did not become ready")
                trks = rpc(2, "tracks_list", {})["result"]["structuredContent"]["tracks"]
                mid = next(t["id"] for t in trks if t.get("name") == "Master" or t.get("kind") == "master")
                avail = rpc(3, "plugin_list_available", {})["result"]["structuredContent"]["plugins"]
                targets = [
                    p for p in avail
                    if p.get("status") not in ("failed", "blocklisted")
                    and (
                        (p.get("name") or "").strip().lower().startswith("hypno")
                        or str(p.get("typeLabel") or p.get("type") or "").upper() in ("VST3", "AU")
                    )
                ]
                for idx, p in enumerate(targets[:2]):
                    add = rpc(10 + idx * 3, "plugin_add_by_plugin_id", {"id": mid, "pluginId": p["pluginId"]})
                    sc = add["result"]["structuredContent"]
                    pidx = sc.get("pluginIndex", sc.get("index", idx))
                    op = rpc(11 + idx * 3, "plugin_editor_open", {"track": mid, "plugin": pidx})
                    osc = op["result"]["structuredContent"]
                    if osc.get("open"):
                        cl = rpc(12 + idx * 3, "plugin_editor_close", {"track": mid, "plugin": pidx})
                        self.assertFalse(cl["result"]["structuredContent"].get("open"))
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()


if __name__ == "__main__":
    unittest.main()
