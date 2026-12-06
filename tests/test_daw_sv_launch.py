"""Unit tests for Session View parity (sv-launch):
1) Global Launch Quantization wired to engine, Cmd+6/7/8/9/0 shortcuts, per-clip Global/explicit/None, 1/32.
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
LAUNCH_JS = DAW / "js" / "launch.js"
MIDI_MAP_JS = DAW / "js" / "midi_map.js"
INDEX_HTML = DAW / "index.html"
WIKI_18 = ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html"


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not installed")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(res.stdout.strip())


class TestGlobalLaunchQuantization(unittest.TestCase):
    def test_global_quant_wires_to_engine_and_respects_per_clip_overrides(self):
        out = _run_node(
            f"""
            const calls = [];
            const batches = [];
            const tq = {{ value: '1 Bar' }};
            global.document = {{
              getElementById: (id) => id === 'globalQuant' ? tq : null,
              addEventListener: () => {{}},
            }};
            global.window = {{
              HX: {{
                S: {{ session: {{}}, ui: {{}} }},
                cues: {{
                  tracks: {{
                    '312': {{
                      slots: {{
                        0: {{ slot: 0, empty: false, quantize: 'bar' }},
                        1: {{ slot: 1, empty: false, quantize: 'bar' }},
                      }},
                    }},
                    '241': {{
                      slots: {{
                        0: {{ slot: 0, empty: false, quantize: 'bar' }},
                      }},
                    }},
                  }},
                  slot(tid, n) {{ return this.tracks[tid] && this.tracks[tid].slots[n]; }},
                  kick() {{}},
                }},
                mcp: {{
                  connected: true,
                  tools: ['cue_set_props', 'cue_launch'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{
                    calls.push({{ name, args }});
                    return {{ ok: true }};
                  }},
                  async callBatch(list) {{
                    batches.push(list);
                    return list.map(() => ({{ ok: true }}));
                  }},
                }},
                commit(label, ops) {{
                  ops.forEach((op) => window.HX.opHandlers[op.param].apply(op, op.after));
                  return Promise.resolve();
                }},
              }},
            }};
            require({json.dumps(str(LAUNCH_JS))});
            const L = window.HX.launch;
            (async () => {{
              /* Set slot 312:1 to explicit 'eighth'; leave 312:0 and 241:0 on 'global' */
              await L.setSlotQuantize('312', 1, 'eighth');
              await L.setGlobalQuantize('none');
              console.log(JSON.stringify({{
                globalQ: L.getGlobalQuantize(),
                tqVal: tq.value,
                slot312_0_mode: L.getSlotQuantize('312', 0),
                slot312_0_eff: L.getEffectiveQuantize('312', 0),
                slot312_1_mode: L.getSlotQuantize('312', 1),
                slot312_1_eff: L.getEffectiveQuantize('312', 1),
                followGlobal: L.getEffectiveFollowQuantize('312', 0),
                followExplicit: L.getEffectiveFollowQuantize('312', 1),
                beats32: L.quantizeToBeats('thirtysecond', 4),
                calls,
                batches,
              }}));
            }})();
            """
        )
        self.assertEqual(out["globalQ"], "none")
        self.assertEqual(out["tqVal"], "None")
        self.assertEqual(out["slot312_0_mode"], "global")
        self.assertEqual(out["slot312_0_eff"], "none")
        self.assertEqual(out["slot312_1_mode"], "eighth")
        self.assertEqual(out["slot312_1_eff"], "eighth")
        self.assertEqual(out["followGlobal"], "none")
        self.assertEqual(out["followExplicit"], "eighth")
        self.assertAlmostEqual(out["beats32"], 0.125)
        # Slot 312:1 got explicit eighth; batch synced only the two 'global' slots (312:0 and 241:0)
        self.assertEqual(len(out["calls"]), 1)
        self.assertEqual(out["calls"][0]["args"], {"track_id": "312", "slot": 1, "quantize": "eighth"})
        self.assertEqual(len(out["batches"]), 1)
        synced_slots = sorted((c["args"]["track_id"], c["args"]["slot"], c["args"]["quantize"]) for c in out["batches"][0])
        self.assertEqual(synced_slots, [("241", 0, "none"), ("312", 0, "none")])

    def test_cmd_6_7_8_9_0_shortcuts_and_thirtysecond_fallback(self):
        out = _run_node(
            f"""
            const calls = [];
            const toasts = [];
            let keyHandler = null;
            global.document = {{
              getElementById: () => null,
              addEventListener: (ev, fn, cap) => {{ if (ev === 'keydown' && cap) keyHandler = fn; }},
            }};
            global.window = {{
              HX: {{
                S: {{ session: {{}}, ui: {{ view: 'session' }} }},
                toast: (m) => toasts.push(m),
                cues: {{
                  tracks: {{ '312': {{ slots: {{ 0: {{ slot: 0, empty: false, quantize: 'bar' }} }} }} }},
                  slot(tid, n) {{ return this.tracks[tid] && this.tracks[tid].slots[n]; }},
                }},
                mcp: {{
                  connected: true,
                  tools: ['cue_set_props'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{
                    calls.push({{ name, args }});
                    if (args.quantize === 'thirtysecond') throw new Error('quantize must be one of none..sixteenth');
                    return {{ ok: true }};
                  }},
                }},
                commit(label, ops) {{
                  ops.forEach((op) => window.HX.opHandlers[op.param].apply(op, op.after));
                  return Promise.resolve();
                }},
              }},
            }};
            require({json.dumps(str(LAUNCH_JS))});
            const L = window.HX.launch;
            const press = (key) => {{
              let prevented = false, stopped = false;
              const handled = keyHandler({{
                key, metaKey: true, ctrlKey: false, altKey: false, shiftKey: false,
                target: {{ tagName: 'BODY' }},
                preventDefault() {{ prevented = true; }},
                stopImmediatePropagation() {{ stopped = true; }},
              }});
              return {{ handled, prevented, stopped, q: L.getGlobalQuantize() }};
            }};
            (async () => {{
              const seq = ['6', '7', '8', '9', '0'].map(press);
              await L.setGlobalQuantize('1/32');
              await new Promise((r) => setTimeout(r, 10));
              console.log(JSON.stringify({{ seq, after32: L.getGlobalQuantize(), calls, toasts }}));
            }})();
            """
        )
        expected = [
            ("sixteenth", True),
            ("eighth", True),
            ("beat", True),
            ("bar", True),
            ("none", True),
        ]
        for row, (want_q, want_h) in zip(out["seq"], expected):
            self.assertEqual(row["q"], want_q)
            self.assertEqual(row["handled"], want_h)
            self.assertTrue(row["prevented"])
            self.assertTrue(row["stopped"])
        self.assertEqual(out["after32"], "thirtysecond")
        # Engine rejected thirtysecond and fell back cleanly to sixteenth
        quant_sent = [c["args"]["quantize"] for c in out["calls"]]
        self.assertIn("thirtysecond", quant_sent)
        self.assertEqual(quant_sent[-1], "sixteenth")

    def test_control_bar_markup_and_wiki(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('id="globalQuant"', html)
        self.assertIn("⌘6", html)
        self.assertIn('<option value="1/32">1/32</option>', html)
        wiki = WIKI_18.read_text(encoding="utf-8")
        self.assertIn("⌘6", wiki)
        self.assertIn("1/32", wiki)


if __name__ == "__main__":
    unittest.main()
