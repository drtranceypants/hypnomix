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
        self.assertIn("re-triggers the playing clip", wiki)


class TestLaunchModesAndLegato(unittest.TestCase):
    def test_trigger_upgrades_oneshot_to_retrigger_and_gate_stops_on_release(self):
        out = _run_node(
            f"""
            const calls = [];
            const slots = {{
              0: {{ slot: 0, empty: false, launchStyle: 'oneshot', quantize: 'bar', state: 'running' }},
              1: {{ slot: 1, empty: false, launchStyle: 'gate', quantize: 'none', state: 'stopped' }},
              2: {{ slot: 2, empty: false, launchStyle: 'toggle', quantize: 'bar', state: 'running' }},
            }};
            global.window = {{
              HX: {{
                S: {{ session: {{ tempo: 120, timeSig: [4, 4] }}, ui: {{ view: 'session' }} }},
                T: {{ playing: true }},
                cues: {{
                  rolling: true,
                  available: () => true,
                  tracks: {{ '312': {{ slots }} }},
                  slot: (tid, n) => tid === '312' ? slots[n] : null,
                  kick() {{}},
                }},
                mcp: {{
                  connected: true,
                  tools: ['cue_set_props', 'cue_launch', 'cue_stop'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{
                    calls.push({{ name, args }});
                    return {{ ok: true }};
                  }},
                }},
              }},
            }};
            require({json.dumps(str(LAUNCH_JS))});
            const L = window.HX.launch;
            (async () => {{
              /* Trigger on oneshot slot upgrades to retrigger then launches; up does nothing */
              await L.triggerSlotDown('312', 0, {{ source: 'mouse' }});
              await L.triggerSlotUp('312', 0, {{ source: 'mouse' }});
              /* Gate on slot 1 with explicit quantize=none launches on down, stops with now:true on up */
              await L.setSlotQuantize('312', 1, 'none');
              await L.triggerSlotDown('312', 1, {{ source: 'key:a' }});
              await L.triggerSlotUp('312', 1, {{ source: 'key:a' }});
              /* Toggle on slot 2 launches (engine toggle handles it); up does nothing */
              await L.triggerSlotDown('312', 2, {{ source: 'midi:m1' }});
              await L.triggerSlotUp('312', 2, {{ source: 'midi:m1' }});
              console.log(JSON.stringify({{ calls, style0: slots[0].launchStyle }}));
            }})();
            """
        )
        self.assertEqual(out["style0"], "retrigger")
        names_args = [(c["name"], c["args"]) for c in out["calls"]]
        self.assertIn(("cue_set_props", {"track_id": "312", "slot": 0, "launch_style": "retrigger"}), names_args)
        self.assertIn(("cue_launch", {"track_id": "312", "slot": 0}), names_args)
        self.assertIn(("cue_launch", {"track_id": "312", "slot": 1}), names_args)
        self.assertIn(("cue_stop", {"track_id": "312", "now": True}), names_args)
        self.assertIn(("cue_launch", {"track_id": "312", "slot": 2}), names_args)

    def test_gate_uses_cue_unbang_when_engine_advertises_it(self):
        out = _run_node(
            f"""
            const calls = [];
            const slots = {{ 0: {{ slot: 0, empty: false, launchStyle: 'gate', quantize: 'bar', state: 'stopped' }} }};
            global.window = {{
              HX: {{
                S: {{ session: {{ tempo: 120, timeSig: [4, 4] }}, ui: {{}} }},
                T: {{ playing: true }},
                cues: {{
                  rolling: true,
                  available: () => true,
                  tracks: {{ '312': {{ slots }} }},
                  slot: (tid, n) => slots[n],
                  kick() {{}},
                }},
                mcp: {{
                  connected: true,
                  tools: ['cue_launch', 'cue_unbang', 'cue_stop', 'cue_set_props'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                }},
              }},
            }};
            require({json.dumps(str(LAUNCH_JS))});
            const L = window.HX.launch;
            (async () => {{
              await L.triggerSlotDown('312', 0, {{ source: 'midi:note60' }});
              await L.triggerSlotUp('312', 0, {{ source: 'midi:note60' }});
              console.log(JSON.stringify({{ calls }}));
            }})();
            """
        )
        self.assertEqual([c["name"] for c in out["calls"]], ["cue_launch", "cue_unbang"])
        self.assertEqual(out["calls"][1]["args"], {"track_id": "312", "slot": 0})

    def test_repeat_retriggers_while_held_and_legato_preserves_phase_in_demo(self):
        out = _run_node(
            f"""
            let beat = 10.5;
            const launched = {{}};
            const launches = [];
            const stops = [];
            global.window = {{
              HX: {{
                S: {{
                  session: {{ tempo: 240, timeSig: [4, 4], tracks: [{{ id: 't1', name: 'Drums' }}] }},
                  scenes: [
                    {{ slots: [{{ clipId: 'c0' }}] }},
                    {{ slots: [{{ clipId: 'c1' }}] }},
                  ],
                  launched,
                  ui: {{}},
                }},
                pos: () => beat,
                findClip: (id) => {{
                  if (id === 'c0') return {{ clip: {{ id: 'c0', launch: {{ mode: 'repeat', quantize: 'sixteenth', legato: false }} }} }};
                  if (id === 'c1') return {{ clip: {{ id: 'c1', launch: {{ mode: 'trigger', quantize: 'none', legato: true }} }} }};
                  return null;
                }},
                launch: (tid, n) => {{
                  launches.push([tid, n]);
                  launched[tid] = {{ scene: n, startBeat: beat, len: 4, queued: false }};
                }},
                stopTrackClip: (tid) => {{
                  stops.push(tid);
                  delete launched[tid];
                }},
              }},
            }};
            require({json.dumps(str(LAUNCH_JS))});
            const L = window.HX.launch;
            (async () => {{
              await L.triggerSlotDown('t1', 0, {{ source: 'mouse' }});
              await new Promise((r) => setTimeout(r, 190));
              await L.triggerSlotUp('t1', 0, {{ source: 'mouse' }});
              const repeatCount = launches.length;

              /* Legato handoff from slot 0 (started at 8.0, now at 10.5 -> phase 2.5) to slot 1 */
              launched['t1'] = {{ scene: 0, startBeat: 8.0, len: 4, queued: false }};
              beat = 10.5;
              await L.triggerSlotDown('t1', 1, {{ source: 'mouse' }});
              console.log(JSON.stringify({{
                repeatCount,
                stops,
                legatoStartBeat: launched['t1'].startBeat,
                legatoFrom: launched['t1'].legatoFrom,
              }}));
            }})();
            """
        )
        self.assertGreaterEqual(out["repeatCount"], 2)
        self.assertEqual(out["stops"], ["t1"])
        # Phase 2.5 preserved at beat 10.5 => startBeat == 8.0
        self.assertAlmostEqual(out["legatoStartBeat"], 8.0)
        self.assertEqual(out["legatoFrom"], 0)


class TestSessionRecordAndClipRecordButtons(unittest.TestCase):
    def test_session_record_arms_selected_scene_handles_arr_arm_conflict_and_loops_on_second_press(self):
        out = _run_node(
            f"""
            const calls = [];
            let firstArmCall = true;
            global.window = {{
              HX: {{
                S: {{
                  session: {{
                    tracks: [
                      {{ id: '130', name: 'Drums', arm: true, isMaster: false, isReturn: false, isGroup: false }},
                      {{ id: '312', name: 'Guitar 1', arm: false, isMaster: false, isReturn: false, isGroup: false }},
                    ],
                  }},
                  ui: {{ selectedScene: 2 }},
                  history: [],
                  future: [],
                }},
                T: {{ playing: false }},
                play: () => calls.push({{ name: 'HX.play', args: {{}} }}),
                track: (id) => window.HX.S.session.tracks.find((t) => t.id === id),
                cues: {{
                  rolling: false,
                  rows: 8,
                  available: () => true,
                  slot: () => null,
                  kick() {{}},
                }},
                mcp: {{
                  connected: true,
                  tools: ['cue_record_arm', 'cue_record_stop', 'track_set_rec_enable', 'cue_set_props', 'cue_launch'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{
                    calls.push({{ name, args }});
                    if (name === 'cue_record_arm' && firstArmCall) {{
                      firstArmCall = false;
                      throw new Error('Track is record-enabled for the Arrangement; disable track record enable before arming a cue slot');
                    }}
                    if (name === 'cue_record_arm') return {{ trackId: args.track_id, slot: args.slot, armed: true, transportRolling: false }};
                    if (name === 'cue_record_stop') return {{ trackId: args.track_id, slot: args.slot, hasClip: true, recordState: 'disabled' }};
                    return {{ ok: true }};
                  }},
                }},
              }},
            }};
            require({json.dumps(str(LAUNCH_JS))});
            const L = window.HX.launch;
            (async () => {{
              const r1 = await L.toggleSessionRecord();
              const isRecDuring = L.isSessionRecording();
              const slotsDuring = L.getRecordingSlots();
              const r2 = await L.toggleSessionRecord();
              const isRecAfter = L.isSessionRecording();
              console.log(JSON.stringify({{
                r1Recording: r1.recording,
                r1Scene: r1.scene,
                isRecDuring,
                slotsDuring,
                r2Recording: r2.recording,
                isRecAfter,
                historyLen: window.HX.S.history.length,
                calls,
              }}));
            }})();
            """
        )
        self.assertTrue(out["r1Recording"])
        self.assertEqual(out["r1Scene"], 2)
        self.assertTrue(out["isRecDuring"])
        self.assertEqual(out["slotsDuring"], [{"trackId": "130", "slot": 2}])
        self.assertFalse(out["r2Recording"])
        self.assertFalse(out["isRecAfter"])
        self.assertEqual(out["historyLen"], 1)
        names = [c["name"] for c in out["calls"]]
        # Temporarily disarmed arrangement rec_enable, retried cue_record_arm, started transport, then stopped & looped & restored rec_enable
        self.assertEqual(names[:4], ["cue_record_arm", "track_set_rec_enable", "cue_record_arm", "HX.play"])
        self.assertIn("cue_record_stop", names)
        self.assertIn("cue_launch", names)
        # Confirmed loop follow_action set on recorded clip
        self.assertTrue(any(c["name"] == "cue_set_props" and c["args"].get("follow_action") == "again" for c in out["calls"]))

    def test_session_record_refuses_when_no_track_armed_and_alt_dblclick_arms_and_records(self):
        out = _run_node(
            f"""
            const edits = [];
            const toasts = [];
            const tracks = [{{ id: 't1', name: 'Keys', arm: false, clips: [] }}];
            const scenes = [{{ slots: [null] }}, {{ slots: [null] }}];
            global.window = {{
              HX: {{
                S: {{ session: {{ tracks }}, scenes, launched: {{}}, ui: {{}}, history: [], future: [] }},
                T: {{ playing: true }},
                pos: () => 4,
                toast: (m) => toasts.push(m),
                edit: (op, val) => {{ edits.push({{ op, val }}); }},
                track: (id) => tracks.find((t) => t.id === id),
              }},
            }};
            require({json.dumps(str(LAUNCH_JS))});
            const L = window.HX.launch;
            (async () => {{
              const noArm = await L.toggleSessionRecord();
              const altRes = await L.altDoubleClickEmptySlot('t1', 1);
              const recBeforeStop = L.isSessionRecording();
              await L.stopSlotRecord('t1', 1, {{ loopPlayback: true }});
              const clipAfterStop = scenes[1].slots[0];
              /* Undo removes the recorded take */
              const op = window.HX.S.history[0].ops[0];
              window.HX.opHandlers[op.param].apply(op, op.before);
              const clipAfterUndo = scenes[1].slots[0];
              console.log(JSON.stringify({{
                noArm,
                altRes,
                recBeforeStop,
                armedNow: tracks[0].arm,
                clipAfterStop,
                clipAfterUndo,
                edits,
                toasts,
              }}));
            }})();
            """
        )
        self.assertFalse(out["noArm"]["recording"])
        self.assertEqual(out["noArm"]["reason"], "no-armed-tracks")
        self.assertTrue(out["armedNow"])
        self.assertTrue(out["recBeforeStop"])
        self.assertIsNotNone(out["clipAfterStop"])
        self.assertIsNone(out["clipAfterUndo"])
        self.assertEqual(len(out["edits"]), 1)
        self.assertEqual(out["edits"][0]["val"], True)

    def test_wiki_documents_session_record(self):
        wiki = WIKI_18.read_text(encoding="utf-8")
        self.assertIn("Session Record", wiki)
        self.assertIn("Clip Record", wiki)


if __name__ == "__main__":
    unittest.main()
