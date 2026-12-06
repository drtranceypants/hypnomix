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
        stop_call = [c for c in out["calls"] if c["name"] == "cue_record_stop"][0]
        self.assertFalse(stop_call["args"]["wait"])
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


class TestAbletonFollowActionsAndScenes(unittest.TestCase):
    def test_groups_end_at_empty_slots_all_ten_actions_and_engine_translation(self):
        out = _run_node(
            f"""
            global.window = {{ HX: {{ S: {{ session: {{}} }} }} }};
            require({json.dumps(str(LAUNCH_JS))});
            const L = window.HX.launch;
            /* Slots 0, 1 filled; slot 2 EMPTY; slots 3, 4 filled */
            const occ = [true, true, false, true, true];
            const g1 = L.findFollowGroup(occ, 1);
            const g3 = L.findFollowGroup(occ, 3);
            const seq = (vals) => {{ let i = 0; return () => vals[i++]; }};
            const rNextAtEnd = L.resolveFollowAction(1, occ, {{ enabled: true, actionA: 'next', chanceA: 100 }}, () => 0);
            const rPrevAtStart = L.resolveFollowAction(3, occ, {{ enabled: true, actionA: 'prev', chanceA: 100 }}, () => 0);
            const rFirstG2 = L.resolveFollowAction(4, occ, {{ enabled: true, actionA: 'first', chanceA: 100 }}, () => 0);
            const rLastG1 = L.resolveFollowAction(0, occ, {{ enabled: true, actionA: 'last', chanceA: 100 }}, () => 0);
            const rOtherG1 = L.resolveFollowAction(1, occ, {{ enabled: true, actionA: 'other', chanceA: 100 }}, seq([0.1, 0.5]));
            const rAnyG2 = L.resolveFollowAction(3, occ, {{ enabled: true, actionA: 'any', chanceA: 100 }}, seq([0.1, 0.9]));
            const rJump = L.resolveFollowAction(0, occ, {{ enabled: true, actionA: 'jump', jumpTargetsA: [4], chanceA: 100 }}, () => 0);
            const propsAnyOther = L.toEngineProps({{
              mode: 'trigger',
              quantize: 'global',
              follow: {{ enabled: true, linked: true, multiplier: 2, actionA: 'any', actionB: 'other', chanceA: 80 }},
            }}, {{ slot: 1, occupancy: occ }});
            const propsNextEnd = L.toEngineProps({{
              mode: 'trigger',
              quantize: 'global',
              follow: {{ enabled: true, linked: false, bars: 2, beats: 1, sixteenths: 2, actionA: 'next', actionB: 'none', chanceA: 100 }},
            }}, {{ slot: 1, occupancy: occ }});
            console.log(JSON.stringify({{
              actionCount: L.FOLLOW_ACTIONS.length,
              g1, g3,
              rNextAtEnd, rPrevAtStart, rFirstG2, rLastG1, rOtherG1, rAnyG2, rJump,
              propsAnyOther, propsNextEnd,
              linkedBeats: L.followDurationBeats({{ linked: true, multiplier: 2 }}, 8, 4),
              unlinkedBeats: L.followDurationBeats({{ linked: false, bars: 2, beats: 1, sixteenths: 2 }}, 8, 4),
            }}));
            """
        )
        self.assertEqual(out["actionCount"], 10)
        self.assertEqual(out["g1"]["slots"], [0, 1])
        self.assertEqual(out["g3"]["slots"], [3, 4])
        # Slot 1 next MUST NOT jump over empty slot 2 into slot 3 — wraps inside group [0, 1]
        self.assertEqual(out["rNextAtEnd"], {"action": "next", "targetSlot": 0})
        self.assertEqual(out["rPrevAtStart"], {"action": "prev", "targetSlot": 4})
        self.assertEqual(out["rFirstG2"], {"action": "first", "targetSlot": 3})
        self.assertEqual(out["rLastG1"], {"action": "last", "targetSlot": 1})
        self.assertEqual(out["rOtherG1"], {"action": "other", "targetSlot": 0})
        self.assertEqual(out["rAnyG2"], {"action": "any", "targetSlot": 4})
        self.assertEqual(out["rJump"], {"action": "jump", "targetSlot": 4})
        # Engine 0.5.0 translation maps Any/Other to group jump_targets and Chance 80/20 to follow_probability 20
        self.assertEqual(out["propsAnyOther"]["follow_action"], "jump")
        self.assertEqual(out["propsAnyOther"]["jump_targets"], [0, 1])
        self.assertEqual(out["propsAnyOther"]["follow_action2"], "jump")
        self.assertEqual(out["propsAnyOther"]["jump_targets2"], [0])
        self.assertEqual(out["propsAnyOther"]["follow_probability"], 20)
        self.assertEqual(out["propsAnyOther"]["follow_count"], 2)
        self.assertEqual(out["propsAnyOther"]["follow_length_bars"], 0)
        # Slot 1 next translates to jump [0] so engine 0.5.0 never jumps across empty slot 2
        self.assertEqual(out["propsNextEnd"]["follow_action"], "jump")
        self.assertEqual(out["propsNextEnd"]["jump_targets"], [0])
        self.assertEqual(out["propsNextEnd"]["follow_length_bars"], 2)
        self.assertAlmostEqual(out["linkedBeats"], 16.0)
        self.assertAlmostEqual(out["unlinkedBeats"], 9.5)

    def test_global_follow_toggle_shift_enter_and_scene_follow_actions(self):
        out = _run_node(
            f"""
            const calls = [];
            const launchedScenes = [];
            let curBeat = 0;
            const slots = {{
              0: {{ slot: 0, empty: false, followAction: 'next', followAction2: 'none', jumpTargets: [], jumpTargets2: [] }},
              1: {{ slot: 1, empty: false, followAction: 'none', followAction2: 'none', jumpTargets: [], jumpTargets2: [] }},
            }};
            global.window = {{
              HX: {{
                S: {{ session: {{ timeSig: [4, 4] }}, ui: {{ clipId: 'cue:312:1', view: 'session' }} }},
                T: {{ playing: true }},
                pos: () => curBeat,
                launchScene: (n) => launchedScenes.push(n),
                cues: {{
                  rows: 4,
                  available: () => true,
                  tracks: {{ '312': {{ slots }} }},
                  slot: (tid, n) => slots[n],
                  kick() {{}},
                }},
                cueSetProps: (tid, n, p) => calls.push({{ name: 'cueSetProps', tid, n, p }}),
                mcp: {{
                  connected: true,
                  tools: ['cue_set_props'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                }},
              }},
            }};
            require({json.dumps(str(LAUNCH_JS))});
            const L = window.HX.launch;
            (async () => {{
              /* Shift+Enter toggles follow action ON for selected clip cue:312:1 */
              const toggled = L.toggleSelectedClipFollowAction();
              /* Global Follow Actions OFF suspends active follow actions on engine */
              await L.setGlobalFollowEnabled(false);
              const disabledResolve = L.resolveFollowAction(0, 4, {{ enabled: true, actionA: 'next', chanceA: 100 }}, () => 0);
              /* Global Follow Actions ON restores them */
              await L.setGlobalFollowEnabled(true);
              /* Scene Follow Action: Scene 0 -> after 2 bars (8 beats) launches Scene 1 */
              L.setSceneFollowConfig(0, {{ enabled: true, bars: 2, beats: 0, sixteenths: 0, actionA: 'next', chanceA: 100 }});
              curBeat = 4;
              const armed = L.onSceneLaunched(0);
              const tickBefore = L.tickSceneFollow(11.5);
              const tickAt = L.tickSceneFollow(12.0);
              console.log(JSON.stringify({{
                toggled,
                slot1AfterShiftEnter: slots[1].followAction,
                disabledResolve,
                slot0Restored: slots[0].followAction,
                armedTriggerBeat: armed && armed.triggerBeat,
                tickBefore,
                tickAt,
                launchedScenes,
                calls,
              }}));
            }})();
            """
        )
        self.assertTrue(out["toggled"])
        self.assertNotEqual(out["slot1AfterShiftEnter"], "none")
        self.assertEqual(out["disabledResolve"], {"action": "none", "targetSlot": None})
        self.assertEqual(out["slot0Restored"], "next")
        self.assertAlmostEqual(out["armedTriggerBeat"], 12.0)
        self.assertIsNone(out["tickBefore"])
        self.assertEqual(out["tickAt"], {"action": "next", "targetSlot": 1})
        self.assertEqual(out["launchedScenes"], [1])

    def test_global_follow_button_markup_and_wiki(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('id="btnGlobalFollow"', html)
        self.assertLess(html.index('id="btnBackToArr"'), html.index('id="btnGlobalFollow"'))
        wiki = WIKI_18.read_text(encoding="utf-8")
        self.assertIn("Enable Follow Actions", wiki)
        self.assertIn("Scene Follow Actions", wiki)
        self.assertIn("striped launch triangle", wiki)


class TestKeyAndMidiMapSessionTargets(unittest.TestCase):
    def test_resolve_and_dispatch_clip_slots_scenes_and_scene_nav_in_key_and_midi_map(self):
        out = _run_node(
            f"""
            const events = [];
            const launchedScenes = [];
            const stoppedTracks = [];
            let selectedScene = 1;
            const makeEl = (tag, cls, attrs, text) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const attrMap = Object.assign({{}}, attrs || {{}});
              const dataset = {{}};
              for (const k of Object.keys(attrMap)) {{
                if (k.startsWith('data-')) dataset[k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = attrMap[k];
              }}
              const el = {{
                tagName: tag.toUpperCase(),
                className: cls || '',
                classList: {{
                  contains: (c) => set.has(c),
                  add: (c) => set.add(c),
                  remove: (c) => set.delete(c),
                  toggle: (c, on) => (on ? set.add(c) : set.delete(c)),
                }},
                dataset,
                textContent: text || '',
                getAttribute: (k) => (k in attrMap ? attrMap[k] : null),
                setAttribute: (k, v) => {{ attrMap[k] = String(v); }},
                querySelector: (sel) => sel === 'span' || sel === '.scene-name' ? {{ textContent: text || '' }} : null,
                closest(sel) {{
                  const parts = sel.split(',').map((s) => s.trim());
                  for (const p of parts) {{
                    if (p === '.slot.clip' && set.has('slot') && set.has('clip')) return el;
                    if (p === '.slot.empty' && set.has('slot') && set.has('empty')) return el;
                    if (p === '.scene' && set.has('scene')) return el;
                    if (p === '.stoprow' && set.has('stoprow')) return el;
                    if (p === '[data-midi-target]' && 'data-midi-target' in attrMap) return el;
                    if (p === '#btnSceneUp' && attrMap.id === 'btnSceneUp') return el;
                    if (p === '#btnSceneDown' && attrMap.id === 'btnSceneDown') return el;
                  }}
                  return null;
                }},
              }};
              return el;
            }};

            global.window = {{
              HX: {{
                S: {{
                  session: {{ tracks: [{{ id: '312', name: 'Guitar 1' }}] }},
                  ui: {{}},
                }},
                launch: Object.assign(
                  (tid, n) => events.push(['launch', tid, n]),
                  {{
                    triggerSlotDown: (tid, n, opts) => events.push(['down', tid, n, opts && opts.source]),
                    triggerSlotUp: (tid, n, opts) => events.push(['up', tid, n, opts && opts.source]),
                    moveSelectedScene: (d) => {{ selectedScene = Math.max(0, selectedScene + d); events.push(['sceneNav', d, selectedScene]); return selectedScene; }},
                    launchSelectedScene: () => events.push(['launchSel', selectedScene]),
                    onSceneLaunched: (idx) => events.push(['onScene', idx]),
                  }}
                ),
                launchScene: (idx) => launchedScenes.push(idx),
                stopTrackClip: (tid) => stoppedTracks.push(tid),
              }},
            }};
            require({json.dumps(str(MIDI_MAP_JS))});
            const M = window.HX.midiMap;
            const K = window.HX.keyMap;

            const slotEl = makeEl('div', 'slot clip cell-k', {{ 'data-key': '312:2', 'data-tid': '312' }}, 'Guitar Riff');
            const sceneEl = makeEl('div', 'scene cell-k', {{ 'data-key': 'scene:3' }}, 'Chorus');
            const upEl = makeEl('button', '', {{ id: 'btnSceneUp', 'data-midi-target': 'sceneNav:up', 'data-label': 'Scene Up' }}, '▲');
            const downEl = makeEl('button', '', {{ id: 'btnSceneDown', 'data-midi-target': 'sceneNav:down', 'data-label': 'Scene Down' }}, '▼');
            const stopEl = makeEl('div', 'stoprow cell-k', {{ 'data-key': 'stop:312' }}, '');

            const resSlot = M.resolveTargetElement(slotEl);
            const resScene = M.resolveTargetElement(sceneEl);
            const resUp = M.resolveTargetElement(upEl);
            const resDown = M.resolveTargetElement(downEl);
            const resStop = M.resolveTargetElement(stopEl);

            /* 1. Key Map Mode: click slot -> press 'q', click scene -> press 'w', click Scene Up -> press 'u' */
            K.setMode(true);
            K.handleDocumentClick({{ target: slotEl, preventDefault() {{}}, stopPropagation() {{}}, stopImmediatePropagation() {{}} }});
            K.handleKeyDown({{ key: 'q', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
            K.handleDocumentClick({{ target: sceneEl, preventDefault() {{}}, stopPropagation() {{}}, stopImmediatePropagation() {{}} }});
            K.handleKeyDown({{ key: 'w', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
            K.handleDocumentClick({{ target: upEl, preventDefault() {{}}, stopPropagation() {{}}, stopImmediatePropagation() {{}} }});
            K.handleKeyDown({{ key: 'u', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
            K.setMode(false);

            /* Fire mapped keys (including keyup for Gate/Repeat clip release) */
            K.handleKeyDown({{ key: 'q', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
            K.handleKeyUp({{ key: 'q' }});
            K.handleKeyDown({{ key: 'w', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
            K.handleKeyDown({{ key: 'u', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});

            /* 2. MIDI Map Mode: map slot 312:2 to Note 60, Scene Down to Note 61 */
            M.setMapMode(true);
            M.handleDocumentClick({{ target: slotEl, preventDefault() {{}}, stopPropagation() {{}}, stopImmediatePropagation() {{}} }});
            M.handleMidiMessage({{ data: [0x90, 60, 100] }});
            M.handleDocumentClick({{ target: downEl, preventDefault() {{}}, stopPropagation() {{}}, stopImmediatePropagation() {{}} }});
            M.handleMidiMessage({{ data: [0x90, 61, 100] }});
            M.setMapMode(false);

            /* Fire Note On + Note Off on Note 60 -> triggers down AND up for Gate/Repeat! */
            M.handleMidiMessage({{ data: [0x90, 60, 110] }});
            M.handleMidiMessage({{ data: [0x80, 60, 0] }});
            M.handleMidiMessage({{ data: [0x90, 61, 100] }});

            console.log(JSON.stringify({{
              resSlot: {{ targetKind: resSlot.targetKind, trackId: resSlot.trackId, key: resSlot.key, label: resSlot.label }},
              resScene: {{ targetKind: resScene.targetKind, key: resScene.key, label: resScene.label }},
              resUp: {{ targetKind: resUp.targetKind, param: resUp.param }},
              resDown: {{ targetKind: resDown.targetKind, param: resDown.param }},
              resStop: {{ targetKind: resStop.targetKind, trackId: resStop.trackId, param: resStop.param }},
              launchedScenes,
              selectedScene,
              events,
            }}));
            """
        )
        self.assertEqual(out["resSlot"]["targetKind"], "clip")
        self.assertEqual(out["resSlot"]["trackId"], "312")
        self.assertEqual(out["resSlot"]["key"], 2)
        self.assertEqual(out["resScene"], {"targetKind": "scene", "key": 3, "label": "Chorus"})
        self.assertEqual(out["resUp"], {"targetKind": "sceneNav", "param": "up"})
        self.assertEqual(out["resDown"], {"targetKind": "sceneNav", "param": "down"})
        self.assertEqual(out["resStop"], {"targetKind": "track", "trackId": "312", "param": "stopClip"})
        self.assertEqual(out["launchedScenes"], [3])
        # Key 'q' triggered down then up; MIDI Note 60 triggered down then up; Scene Up (-1 -> 0), Scene Down (+1 -> 1)
        self.assertEqual(out["events"][0], ["down", "312", 2, "key:q"])
        self.assertEqual(out["events"][1], ["up", "312", 2, "key:q"])
        self.assertEqual(out["events"][2], ["onScene", 3])
        self.assertEqual(out["events"][3], ["sceneNav", -1, 0])
        self.assertEqual(out["events"][4][0], "down")
        self.assertEqual(out["events"][4][1:3], ["312", 2])
        self.assertEqual(out["events"][5][0], "up")
        self.assertEqual(out["events"][5][1:3], ["312", 2])
        self.assertEqual(out["events"][6], ["sceneNav", 1, 1])

    def test_css_and_wiki_cover_clip_and_scene_mapping(self):
        src = MIDI_MAP_JS.read_text(encoding="utf-8")
        self.assertIn("body.midi-map-mode .slot.clip", src)
        self.assertIn("body.key-map-mode .slot.clip", src)
        self.assertIn("body.midi-map-mode .scene", src)
        self.assertIn("body.key-map-mode .scene", src)
        wiki = WIKI_18.read_text(encoding="utf-8")
        self.assertIn("Scene ▲ / ▼", wiki)


if __name__ == "__main__":
    unittest.main()
