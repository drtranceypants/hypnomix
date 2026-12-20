"""Unit tests for Ableton Live 12 Session View Follow Actions & Clip Launch Quantization."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
LAUNCH_JS = DAW / "js" / "launch.js"
INDEX_HTML = DAW / "index.html"
CLIPS_JS = DAW / "js" / "clips.js"
DEVICES_JS = DAW / "js" / "devices.js"
WIKI_18 = ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html"
DOCS_APP = ROOT / "docs" / "APP.md"


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not installed")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
    return json.loads(res.stdout.strip())


class TestDawFollowActionsWiring(unittest.TestCase):
    def test_files_and_hooks(self):
        self.assertTrue(LAUNCH_JS.is_file())
        html = INDEX_HTML.read_text(encoding="utf-8")
        cues_idx = html.index('src="js/cues.js"')
        launch_idx = html.index('src="js/launch.js"')
        clips_idx = html.index('src="js/clips.js"')
        self.assertLess(cues_idx, launch_idx)
        self.assertLess(launch_idx, clips_idx)

        self.assertIn("mountGlobalBar", CLIPS_JS.read_text(encoding="utf-8"))
        self.assertIn("clipRows", DEVICES_JS.read_text(encoding="utf-8"))
        self.assertIn("Follow Actions", WIKI_18.read_text(encoding="utf-8"))
        self.assertIn("HX.launch.resolveFollowAction", DOCS_APP.read_text(encoding="utf-8"))


class TestDawFollowActionsRuntime(unittest.TestCase):
    def test_options_and_callable_preservation(self):
        out = _run_node(
            f"""
            let called = null;
            global.window = {{ HX: {{ S: {{ session: {{}} }}, launch: function(t, n) {{ called = [t, n]; }} }} }};
            require({json.dumps(str(LAUNCH_JS))});
            const L = window.HX.launch;
            L('tr1', 2);
            console.log(JSON.stringify({{
              called,
              defaultQuant: L.getGlobalQuantize(),
              quantLabels: L.QUANT_OPTIONS.map(o => o[1]),
              modes: L.LAUNCH_MODES.map(m => m[1]),
              actions: L.FOLLOW_ACTIONS.map(a => a[1]),
            }}));
            """
        )
        self.assertEqual(out["called"], ["tr1", 2])
        self.assertEqual(out["defaultQuant"], "bar")
        self.assertEqual(
            out["quantLabels"],
            ["None", "8 Bars", "4 Bars", "2 Bars", "1 Bar", "1/2", "1/4", "1/8", "1/16", "1/32"],
        )
        self.assertEqual(out["modes"], ["Trigger", "Gate", "Toggle", "Repeat"])
        self.assertEqual(
            out["actions"],
            ["None", "Stop", "Again", "Previous", "Next", "First", "Last", "Any", "Other", "Jump"],
        )

    def test_resolve_follow_action_all_modes_and_chance(self):
        out = _run_node(
            f"""
            global.window = {{ HX: {{ S: {{ session: {{}} }} }} }};
            require({json.dumps(str(LAUNCH_JS))});
            const R = window.HX.launch.resolveFollowAction;
            const seq = (vals) => {{ let i = 0; return () => vals[i++]; }};
            console.log(JSON.stringify({{
              disabled: R(1, 4, {{ enabled: false, actionA: 'next', chanceA: 100 }}, () => 0),
              stop: R(1, 4, {{ enabled: true, actionA: 'stop', chanceA: 100 }}, () => 0),
              again: R(2, 4, {{ enabled: true, actionA: 'again', chanceA: 100 }}, () => 0),
              prev: R(2, 4, {{ enabled: true, actionA: 'prev', chanceA: 100 }}, () => 0),
              prevClamp: R(0, 4, {{ enabled: true, actionA: 'prev', chanceA: 100 }}, () => 0),
              next: R(1, 4, {{ enabled: true, actionA: 'next', chanceA: 100 }}, () => 0),
              nextClamp: R(3, 4, {{ enabled: true, actionA: 'next', chanceA: 100 }}, () => 0),
              first: R(2, 4, {{ enabled: true, actionA: 'first', chanceA: 100 }}, () => 0),
              last: R(1, 4, {{ enabled: true, actionA: 'last', chanceA: 100 }}, () => 0),
              any: R(1, 4, {{ enabled: true, actionA: 'any', chanceA: 100 }}, seq([0.1, 0.76])),
              otherSkipCur: R(1, 4, {{ enabled: true, actionA: 'other', chanceA: 100 }}, seq([0.1, 0.34])),
              otherSingle: R(0, 1, {{ enabled: true, actionA: 'other', chanceA: 100 }}, seq([0.1, 0.5])),
              chancePickA: R(1, 4, {{ enabled: true, actionA: 'first', actionB: 'last', chanceA: 60 }}, () => 0.59),
              chancePickB: R(1, 4, {{ enabled: true, actionA: 'first', actionB: 'last', chanceA: 60 }}, () => 0.61),
            }}));
            """
        )
        self.assertEqual(out["disabled"], {"action": "none", "targetSlot": None})
        self.assertEqual(out["stop"], {"action": "stop", "targetSlot": None})
        self.assertEqual(out["again"], {"action": "again", "targetSlot": 2})
        self.assertEqual(out["prev"], {"action": "prev", "targetSlot": 1})
        self.assertEqual(out["prevClamp"], {"action": "prev", "targetSlot": 0})
        self.assertEqual(out["next"], {"action": "next", "targetSlot": 2})
        self.assertEqual(out["nextClamp"], {"action": "next", "targetSlot": 3})
        self.assertEqual(out["first"], {"action": "first", "targetSlot": 0})
        self.assertEqual(out["last"], {"action": "last", "targetSlot": 3})
        self.assertEqual(out["any"], {"action": "any", "targetSlot": 3})
        self.assertEqual(out["otherSkipCur"], {"action": "other", "targetSlot": 2})
        self.assertEqual(out["otherSingle"], {"action": "other", "targetSlot": None})
        self.assertEqual(out["chancePickA"], {"action": "first", "targetSlot": 0})
        self.assertEqual(out["chancePickB"], {"action": "last", "targetSlot": 3})

    def test_commit_undo_and_engine_sync(self):
        out = _run_node(
            f"""
            const commits = [];
            const clip = {{ id: 'c1', name: 'Lead', slotIdx: 2 }};
            global.window = {{
              HX: {{
                S: {{ session: {{}} }},
                mcp: {{ connected: false, has: () => true }},
                findClip: (id) => id === 'c1' ? {{ clip }} : null,
                commit: (label, ops) => {{
                  commits.push({{ label, ops }});
                  ops.forEach(o => window.HX.opHandlers[o.param].apply(o, o.after));
                  return Promise.resolve();
                }},
              }},
            }};
            require({json.dumps(str(LAUNCH_JS))});
            const L = window.HX.launch;
            L.setGlobalQuantize('2bars');
            L.setClipConfig({{ id: 't1' }}, clip, {{
              mode: 'toggle',
              quantize: 'eighth',
              legato: true,
              follow: {{ enabled: true, bars: 4, actionA: 'next', actionB: 'stop', chanceA: 70 }},
            }});
            const demoCall = window.HX.opHandlers.clipLaunch.call(commits[1].ops[0], commits[1].ops[0].after);
            window.HX.mcp.connected = true;
            const liveCall = window.HX.opHandlers.clipLaunch.call(commits[1].ops[0], commits[1].ops[0].after);
            console.log(JSON.stringify({{
              commitCount: commits.length,
              globalAfter: L.getGlobalQuantize(),
              clipAfter: L.getClipConfig(clip),
              demoCall,
              liveCall,
            }}));
            """
        )
        self.assertEqual(out["commitCount"], 2)
        self.assertEqual(out["globalAfter"], "2bars")
        self.assertEqual(out["clipAfter"]["mode"], "toggle")
        self.assertEqual(out["clipAfter"]["quantize"], "eighth")
        self.assertTrue(out["clipAfter"]["legato"])
        self.assertEqual(out["clipAfter"]["follow"]["enabled"], True)
        self.assertEqual(out["clipAfter"]["follow"]["bars"], 4)
        self.assertEqual(out["clipAfter"]["follow"]["actionA"], "next")
        self.assertEqual(out["clipAfter"]["follow"]["actionB"], "stop")
        self.assertEqual(out["clipAfter"]["follow"]["chanceA"], 70)
        self.assertIsNone(out["demoCall"])
        self.assertEqual(out["liveCall"]["tool"], "cue_set_props")
        self.assertEqual(out["liveCall"]["args"]["track_id"], "t1")
        self.assertEqual(out["liveCall"]["args"]["slot"], 2)
        self.assertEqual(out["liveCall"]["args"]["launch_style"], "toggle")
        self.assertEqual(out["liveCall"]["args"]["quantize"], "eighth")
        self.assertEqual(out["liveCall"]["args"]["follow_action"], "next")
        self.assertEqual(out["liveCall"]["args"]["follow_action2"], "stop")
        # Ableton 70% Chance A / 30% Chance B => engine follow_probability (chance of action2) == 30
        self.assertEqual(out["liveCall"]["args"]["follow_probability"], 30)
        self.assertEqual(out["liveCall"]["args"]["follow_length_bars"], 4)


if __name__ == "__main__":
    unittest.main()
