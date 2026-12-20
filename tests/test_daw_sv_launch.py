"""Unit tests for Session View parity (sv-launch) — Round 1 + Round 2 fixes (F-01..F-14)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
JS = DAW / "js"
LAUNCH_MODULES = [
    JS / "launch.js",
    JS / "launch_ui.js",
    JS / "launch_scene_pop.js",
    JS / "launch_modes.js",
    JS / "follow_actions.js",
    JS / "session_record.js",
]
MIDI_MAP_JS = JS / "midi_map.js"
INDEX_HTML = DAW / "index.html"
WIKI_18 = ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html"

REQUIRE_LAUNCH_ALL = "\n".join(f"require({json.dumps(str(p))});" for p in LAUNCH_MODULES)


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not installed")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
    return json.loads(res.stdout.strip())


class TestGlobalLaunchQuantizationAndShortcuts(unittest.TestCase):
    def test_global_quant_wires_to_engine_awaits_batch_and_persists_per_slot_across_reload(self):
        out = _run_node(
            f"""
            const calls = [];
            const batches = [];
            let batchFinished = false;
            const storage = new Map();
            global.localStorage = {{
              getItem: (k) => (storage.has(k) ? storage.get(k) : null),
              setItem: (k, v) => storage.set(k, String(v)),
              removeItem: (k) => storage.delete(k),
            }};
            const tq = {{ value: '1 Bar', querySelector: () => null }};
            global.document = {{
              getElementById: (id) => id === 'globalQuant' ? tq : null,
              addEventListener: () => {{}},
            }};
            function makeEnv() {{
              return {{
                HX: {{
                  engineState: {{ session: '/tmp/test-session' }},
                  S: {{ session: {{ name: 'TestSession' }}, ui: {{}} }},
                  cues: {{
                    tracks: {{
                      '312': {{ slots: {{ 0: {{ slot: 0, empty: false, quantize: 'bar' }}, 1: {{ slot: 1, empty: false, quantize: 'bar' }} }} }},
                      '241': {{ slots: {{ 0: {{ slot: 0, empty: false, quantize: 'bar' }} }} }},
                    }},
                    slot(tid, n) {{ return this.tracks[tid] && this.tracks[tid].slots[n]; }},
                    kick() {{}},
                  }},
                  mcp: {{
                    connected: true,
                    serverInfo: {{ version: '0.5.0' }},
                    tools: ['cue_set_props', 'cue_launch'],
                    has(name) {{ return this.tools.includes(name); }},
                    async call(name, args) {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                    async callBatch(list) {{
                      await new Promise((r) => setTimeout(r, 20));
                      batchFinished = true;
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
            }}
            global.window = makeEnv();
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            (async () => {{
              await L.setSlotQuantize('312', 1, 'eighth');
              const syncRes = await L.setGlobalQuantize('none');
              const awaitedProperly = batchFinished === true;

              /* Simulate full page reload: clear module cache & rebuild window.HX */
              for (const k of Object.keys(require.cache)) delete require.cache[k];
              global.window = makeEnv();
              {REQUIRE_LAUNCH_ALL}
              const L2 = window.HX.launch;
              console.log(JSON.stringify({{
                globalQ: L.getGlobalQuantize(),
                tqVal: tq.value,
                awaitedProperly,
                syncRes,
                slot312_0_mode: L.getSlotQuantize('312', 0),
                slot312_1_mode_after_reload: L2.getSlotQuantize('312', 1),
                globalQ_after_reload: L2.getGlobalQuantize(),
                hasDeadFollowQuantFn: typeof L.getEffectiveFollowQuantize,
                supports32ndOn050: L.engineSupports32nd(),
                calls,
                batches,
              }}));
            }})();
            """
        )
        self.assertEqual(out["globalQ"], "none")
        self.assertEqual(out["tqVal"], "None")
        self.assertTrue(out["awaitedProperly"])
        self.assertEqual(out["syncRes"]["synced"], 2)
        self.assertEqual(out["slot312_0_mode"], "global")
        # F-07: per-slot quantization & global quantization persist across reload
        self.assertEqual(out["slot312_1_mode_after_reload"], "eighth")
        self.assertEqual(out["globalQ_after_reload"], "none")
        # F-07: dead getEffectiveFollowQuantize deleted
        self.assertEqual(out["hasDeadFollowQuantFn"], "undefined")
        # F-07: Engine 0.5.0 honestly reports 1/32 unsupported
        self.assertFalse(out["supports32ndOn050"])
        self.assertEqual(len(out["calls"]), 1)
        self.assertEqual(out["calls"][0]["args"], {"track_id": "312", "slot": 1, "quantize": "eighth"})
        synced_slots = sorted((c["args"]["track_id"], c["args"]["slot"], c["args"]["quantize"]) for c in out["batches"][0])
        self.assertEqual(synced_slots, [("241", 0, "none"), ("312", 0, "none")])

    def test_f06_f07_f10_no_cmd_digit_hijack_alt_shift_session_only_honest_32nd_and_space_keyboard_focus(self):
        out = _run_node(
            f"""
            const calls = [];
            const toasts = [];
            let keyHandler = null;
            let opt32Removed = false;
            const fakeOpt32 = {{ remove() {{ opt32Removed = true; }} }};
            const tq = {{
              value: '1 Bar',
              querySelector: (s) => (s.includes('1/32') && !opt32Removed ? fakeOpt32 : null),
            }};
            let kbFocus = false;
            const activeSlot = {{
              tagName: 'DIV',
              classList: {{ contains: (c) => c === 'slot' || c === 'clip' }},
              dataset: {{ key: '312:0' }},
              closest: (sel) => (sel.includes('#viewSession') ? true : null),
            }};
            global.document = {{
              activeElement: activeSlot,
              getElementById: (id) => id === 'globalQuant' ? tq : null,
              addEventListener: (ev, fn, cap) => {{ if (ev === 'keydown' && cap) keyHandler = fn; }},
            }};
            global.window = {{
              HX: {{
                S: {{ session: {{}}, ui: {{ view: 'arrange' }} }},
                keyboardFocus: () => kbFocus,
                toast: (m) => toasts.push(m),
                cues: {{
                  available: () => true,
                  tracks: {{ '312': {{ slots: {{ 0: {{ slot: 0, empty: false, quantize: 'bar', launchStyle: 'retrigger' }} }} }} }},
                  slot(tid, n) {{ return this.tracks[tid] && this.tracks[tid].slots[n]; }},
                }},
                mcp: {{
                  connected: true,
                  serverInfo: {{ version: '0.5.0' }},
                  tools: ['cue_set_props', 'cue_launch'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                }},
                commit(label, ops) {{
                  ops.forEach((op) => window.HX.opHandlers[op.param].apply(op, op.after));
                  return Promise.resolve();
                }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            const fireKey = (ev) => {{
              let prevented = false, stopped = false;
              const handled = keyHandler(Object.assign({{
                target: {{ tagName: 'BODY' }},
                preventDefault() {{ prevented = true; }},
                stopImmediatePropagation() {{ stopped = true; }},
              }}, ev));
              return {{ handled, prevented, stopped, q: L.getGlobalQuantize() }};
            }};
            (async () => {{
              /* 1) Cmd+6/7/0 MUST NEVER be hijacked in Arrange OR Session */
              const cmd6Arrange = fireKey({{ key: '6', code: 'Digit6', metaKey: true }});
              window.HX.S.ui.view = 'session';
              const cmd6Session = fireKey({{ key: '6', code: 'Digit6', metaKey: true }});
              const cmd0Session = fireKey({{ key: '0', code: 'Digit0', metaKey: true }});

              /* 2) Alt+Shift+6..0 works in Session view (using e.code for macOS) and NOT in Arrange */
              const seqSession = [
                fireKey({{ key: '^', code: 'Digit6', altKey: true, shiftKey: true }}),
                fireKey({{ key: '&', code: 'Digit7', altKey: true, shiftKey: true }}),
                fireKey({{ key: '*', code: 'Digit8', altKey: true, shiftKey: true }}),
                fireKey({{ key: '(', code: 'Digit9', altKey: true, shiftKey: true }}),
                fireKey({{ key: ')', code: 'Digit0', altKey: true, shiftKey: true }}),
              ];
              window.HX.S.ui.view = 'arrange';
              const altShiftInArrange = fireKey({{ key: '^', code: 'Digit6', altKey: true, shiftKey: true }});

              /* 3) F-07: 1/32 is removed on Engine 0.5.0 and refused honestly (never silently degraded) */
              const res32 = await L.setGlobalQuantize('1/32');

              /* 4) F-10: Space on mouse-clicked slot (keyboardFocus() === false) MUST NOT hijack Transport */
              window.HX.S.ui.view = 'session';
              kbFocus = false;
              const spaceMouse = fireKey({{ key: ' ', code: 'Space' }});
              kbFocus = true;
              const spaceKeyboard = fireKey({{ key: ' ', code: 'Space' }});
              await new Promise((r) => setTimeout(r, 15));

              console.log(JSON.stringify({{
                cmd6Arrange, cmd6Session, cmd0Session,
                seqSession, altShiftInArrange,
                opt32Removed, res32,
                spaceMouse, spaceKeyboard,
                calls, toasts,
              }}));
            }})();
            """
        )
        # F-06: Cmd+digit never intercepted
        self.assertFalse(out["cmd6Arrange"]["handled"])
        self.assertFalse(out["cmd6Arrange"]["prevented"])
        self.assertFalse(out["cmd6Session"]["handled"])
        self.assertFalse(out["cmd0Session"]["handled"])
        # F-06: Alt+Shift+6..0 works in Session, not in Arrange
        self.assertEqual([r["q"] for r in out["seqSession"]], ["sixteenth", "eighth", "beat", "bar", "none"])
        self.assertTrue(all(r["handled"] and r["prevented"] for r in out["seqSession"]))
        self.assertFalse(out["altShiftInArrange"]["handled"])
        # F-07: 1/32 removed from menu and refused honestly (no cue_set_props sixteenth sent)
        self.assertTrue(out["opt32Removed"])
        self.assertEqual(out["res32"]["supported"], False)
        self.assertFalse(any(c["name"] == "cue_set_props" and c["args"].get("quantize") == "thirtysecond" for c in out["calls"]))
        # F-10: Space does NOT hijack Transport when keyboardFocus() is false; launches when true
        self.assertFalse(out["spaceMouse"]["handled"])
        self.assertFalse(out["spaceMouse"]["prevented"])
        self.assertTrue(out["spaceKeyboard"]["handled"])
        self.assertTrue(any(c["name"] == "cue_launch" for c in out["calls"]))

    def test_control_bar_markup_and_wiki(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('id="globalQuant"', html)
        self.assertIn("⌥⇧6", html)
        self.assertNotIn("⌘6 1/16", html)
        for p in LAUNCH_MODULES:
            self.assertIn(f'src="js/{p.name}"', html)
        wiki = WIKI_18.read_text(encoding="utf-8")
        self.assertIn("⌥⇧6", wiki)
        self.assertIn("1/32", wiki)
        self.assertIn("re-triggers the playing clip", wiki)

    def test_r2_04_rapid_global_quant_never_detaches_global_slots_and_has_noop_send(self):
        out = _run_node(
            f"""
            const storage = new Map();
            global.localStorage = {{
              getItem: (k) => (storage.has(k) ? storage.get(k) : null),
              setItem: (k, v) => storage.set(k, String(v)),
            }};
            const slots = {{
              0: {{ slot: 0, empty: false, quantize: 'bar' }},
              1: {{ slot: 1, empty: false, quantize: 'bar' }},
              2: {{ slot: 2, empty: false, quantize: 'bar' }},
              3: {{ slot: 3, empty: false, quantize: 'bar' }},
            }};
            global.window = {{
              HX: {{
                engineState: {{ session: '/tmp/r204' }},
                S: {{ session: {{ name: 'R204' }}, ui: {{ view: 'session' }} }},
                cues: {{ tracks: {{ '23271': {{ slots }} }}, slot: (tid, n) => slots[n], kick() {{}} }},
                mcp: {{
                  connected: true,
                  serverInfo: {{ version: '0.5.0' }},
                  tools: ['cue_set_props'],
                  has: (name) => name === 'cue_set_props',
                  async call(name, args) {{ return {{ ok: true }}; }},
                  async callBatch(list) {{
                    await new Promise((r) => setTimeout(r, 25));
                    return list.map(() => ({{ ok: true }}));
                  }},
                }},
                commit(label, ops) {{
                  ops.forEach((op) => window.HX.opHandlers[op.param].apply(op, op.after));
                  return Promise.resolve();
                }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            (async () => {{
              /* Only slot 1 gets an explicit per-clip override */
              await L.setSlotQuantize('23271', 1, 'eighth');
              /* Rapidly fire 5 unawaited global quant changes (simulating fast Alt+Shift+6..0) */
              L.setGlobalQuantize('sixteenth');
              L.setGlobalQuantize('eighth');
              L.setGlobalQuantize('beat');
              L.setGlobalQuantize('bar');
              L.setGlobalQuantize('none');
              await new Promise((r) => setTimeout(r, 50));
              /* Now set to 4bars and await */
              await L.setGlobalQuantize('4bars');
              const persisted = JSON.parse(storage.get('hx.launch:/tmp/r204') || '{{}}');
              console.log(JSON.stringify({{
                modes: [0, 1, 2, 3].map((i) => L.getSlotQuantize('23271', i)),
                engineQuants: [0, 1, 2, 3].map((i) => slots[i].quantize),
                persistedModes: persisted.clipQuantModes || {{}},
                hasSend: typeof window.HX.opHandlers.globalLaunchQuant.send === 'function',
              }}));
            }})();
            """
        )
        # Slots 0, 2, 3 MUST stay 'global' and sync to '4bars'; only explicit slot 1 stays 'eighth'
        self.assertEqual(out["modes"], ["global", "eighth", "global", "global"])
        self.assertEqual(out["engineQuants"], ["4bars", "eighth", "4bars", "4bars"])
        self.assertEqual(out["persistedModes"], {"23271:1": "eighth"})
        # R2-14: globalLaunchQuant has send() so store.js never logs "(local) skipped: mock track"
        self.assertTrue(out["hasSend"])

    def test_r2_10_key_map_and_midi_map_mode_never_intercept_enter_or_shortcuts(self):
        out = _run_node(
            f"""
            let keyHandler = null;
            let keyMapOn = true;
            let midiMapOn = false;
            const launches = [];
            const activeSlot = {{
              tagName: 'DIV',
              classList: {{ contains: (c) => c === 'slot' || c === 'clip' }},
              dataset: {{ key: '23271:0' }},
              closest: () => true,
            }};
            global.document = {{
              activeElement: activeSlot,
              getElementById: () => null,
              addEventListener: (ev, fn, cap) => {{ if (ev === 'keydown' && cap) keyHandler = fn; }},
            }};
            global.window = {{
              HX: {{
                S: {{ session: {{}}, ui: {{ view: 'session' }} }},
                keyboardFocus: () => true,
                keyMap: {{ isMode: () => keyMapOn }},
                midiMap: {{ isMapMode: () => midiMapOn }},
                cues: {{ available: () => true, tracks: {{ '23271': {{ slots: {{ 0: {{ slot: 0, empty: false }} }} }} }}, slot: () => ({{ slot: 0, empty: false }}) }},
                mcp: {{ connected: true, has: () => true, async call(n, a) {{ launches.push(n); return {{ ok: true }}; }} }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const fire = (ev) => {{
              let prevented = false, stopped = false;
              const handled = keyHandler(Object.assign({{
                target: activeSlot,
                preventDefault() {{ prevented = true; }},
                stopImmediatePropagation() {{ stopped = true; }},
              }}, ev));
              return {{ handled, prevented, stopped }};
            }};
            const enterInKeyMap = fire({{ key: 'Enter', code: 'Enter' }});
            const quantInKeyMap = fire({{ key: '^', code: 'Digit6', altKey: true, shiftKey: true }});
            keyMapOn = false; midiMapOn = true;
            const enterInMidiMap = fire({{ key: 'Enter', code: 'Enter' }});
            console.log(JSON.stringify({{ enterInKeyMap, quantInKeyMap, enterInMidiMap, launches }}));
            """
        )
        self.assertFalse(out["enterInKeyMap"]["handled"])
        self.assertFalse(out["enterInKeyMap"]["prevented"])
        self.assertFalse(out["quantInKeyMap"]["handled"])
        self.assertFalse(out["enterInMidiMap"]["handled"])
        self.assertEqual(out["launches"], [])


class TestLaunchModesHeldSlotsAndRaces(unittest.TestCase):
    def test_f02_repeat_stays_repeat_across_five_consecutive_presses_on_engine(self):
        out = _run_node(
            f"""
            const calls = [];
            const slots = {{ 0: {{ slot: 0, empty: false, launchStyle: 'repeat', quantize: 'sixteenth', state: 'stopped' }} }};
            global.window = {{
              HX: {{
                S: {{ session: {{ tempo: 240, timeSig: [4, 4] }}, ui: {{ view: 'session' }} }},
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
                  tools: ['cue_set_props', 'cue_launch', 'cue_stop'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            (async () => {{
              await L.setSlotLaunchMode('312', 0, 'repeat');
              const pressResults = [];
              for (let i = 0; i < 5; i++) {{
                const beforeLaunches = calls.filter((c) => c.name === 'cue_launch').length;
                const beforeStops = calls.filter((c) => c.name === 'cue_stop').length;
                await L.triggerSlotDown('312', 0, {{ source: 'mouse' }});
                await new Promise((r) => setTimeout(r, 155));
                await L.triggerSlotUp('312', 0, {{ source: 'mouse' }});
                pressResults.push({{
                  press: i + 1,
                  modeAfter: L.getSlotLaunchMode('312', 0),
                  launches: calls.filter((c) => c.name === 'cue_launch').length - beforeLaunches,
                  stops: calls.filter((c) => c.name === 'cue_stop').length - beforeStops,
                }});
              }}
              console.log(JSON.stringify({{ pressResults }}));
            }})();
            """
        )
        self.assertEqual(len(out["pressResults"]), 5)
        for row in out["pressResults"]:
            self.assertEqual(row["modeAfter"], "repeat")
            self.assertGreaterEqual(row["launches"], 2)
            self.assertEqual(row["stops"], 1)

    def test_f03_f04_f05_blur_visibility_release_all_sources_long_hold_click_suppress_and_fast_release(self):
        out = _run_node(
            f"""
            const calls = [];
            const winListeners = {{}};
            const docListeners = {{}};
            const docState = {{ hidden: false }};
            global.document = {{
              get hidden() {{ return docState.hidden; }},
              addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
              getElementById: () => null,
            }};
            global.window = {{
              addEventListener: (ev, fn) => {{ (winListeners[ev] = winListeners[ev] || []).push(fn); }},
              removeEventListener: (ev, fn) => {{
                if (winListeners[ev]) winListeners[ev] = winListeners[ev].filter((f) => f !== fn);
              }},
              HX: {{
                S: {{ session: {{ tempo: 240, timeSig: [4, 4] }}, ui: {{ view: 'session' }} }},
                T: {{ playing: true }},
                cues: {{
                  rolling: true,
                  available: () => true,
                  tracks: {{
                    '312': {{
                      slots: {{
                        0: {{ slot: 0, empty: false, launchStyle: 'gate', quantize: 'bar', state: 'stopped' }},
                        1: {{ slot: 1, empty: false, launchStyle: 'repeat', quantize: 'sixteenth', state: 'stopped' }},
                      }},
                    }},
                    '241': {{
                      slots: {{
                        0: {{ slot: 0, empty: false, launchStyle: 'gate', quantize: 'bar', state: 'stopped' }},
                      }},
                    }},
                  }},
                  slot(tid, n) {{ return this.tracks[tid] && this.tracks[tid].slots[n]; }},
                  kick() {{}},
                }},
                mcp: {{
                  connected: true,
                  tools: ['cue_set_props', 'cue_launch', 'cue_stop'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{
                    if (name === 'cue_set_props') await new Promise((r) => setTimeout(r, 40));
                    calls.push({{ name, args }});
                    return {{ ok: true }};
                  }},
                }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            (async () => {{
              /* F-03: Hold Key Map Gate + MIDI Repeat, then fire window blur -> both must stop & timers clear */
              await L.setSlotLaunchMode('312', 0, 'gate');
              await L.setSlotLaunchMode('312', 1, 'repeat');
              await L.setSlotLaunchMode('241', 0, 'gate');
              await L.triggerSlotDown('312', 0, {{ source: 'key:a' }});
              await L.triggerSlotDown('312', 1, {{ source: 'midi:n60' }});
              const stopsBeforeBlur = calls.filter((c) => c.name === 'cue_stop').length;
              (winListeners['blur'] || []).forEach((fn) => fn());
              await new Promise((r) => setTimeout(r, 15));
              const launchesRightAfterBlur = calls.filter((c) => c.name === 'cue_launch').length;
              await new Promise((r) => setTimeout(r, 120));
              const launchesLaterAfterBlur = calls.filter((c) => c.name === 'cue_launch').length;
              const stopsAfterBlur = calls.filter((c) => c.name === 'cue_stop').length;

              /* F-03 visibilitychange */
              await L.triggerSlotDown('241', 0, {{ source: 'midi:n61' }});
              docState.hidden = true;
              (docListeners['visibilitychange'] || []).forEach((fn) => fn());
              await new Promise((r) => setTimeout(r, 15));
              const stopsAfterHidden = calls.filter((c) => c.name === 'cue_stop').length;

              /* F-05: Fast release during async beforeSlotLaunch must cancel launch (0 new cue_launch) */
              await L.setGlobalQuantize('none');
              window.HX.cues.tracks['241'].slots[0].quantize = 'bar';
              const launchesBeforeFast = calls.filter((c) => c.name === 'cue_launch').length;
              const pDown = L.triggerSlotDown('241', 0, {{ source: 'mouse' }});
              /* Release synchronously before 40ms cue_set_props resolves! */
              await L.triggerSlotUp('241', 0, {{ source: 'mouse' }});
              const fastRes = await pDown;
              const launchesAfterFast = calls.filter((c) => c.name === 'cue_launch').length;

              /* F-04: Pointer-identity click suppression works even after >1600ms hold */
              const slotEl = {{
                dataset: {{ key: '312:0' }},
                querySelector: () => null,
                closest: (sel) => (sel.includes('.slot.clip') ? slotEl : null),
              }};
              let clickStopped = false;
              (docListeners['pointerdown'] || []).forEach((fn) => fn({{ button: 0, pointerId: 7, target: slotEl }}));
              /* Simulate long hold (no timer expires before pointerup) */
              await new Promise((r) => setTimeout(r, 40));
              (winListeners['pointerup'] || []).slice().forEach((fn) => fn({{ pointerId: 7 }}));
              /* Trailing click fires synchronously in same browser turn after pointerup */
              (docListeners['click'] || []).forEach((fn) => fn({{
                target: slotEl,
                stopPropagation() {{ clickStopped = true; }},
                stopImmediatePropagation() {{ clickStopped = true; }},
              }}));

              console.log(JSON.stringify({{
                stopsBeforeBlur,
                stopsAfterBlur,
                postBlurLaunches: launchesLaterAfterBlur - launchesRightAfterBlur,
                stopsAfterHidden,
                fastRes,
                fastLaunchDelta: launchesAfterFast - launchesBeforeFast,
                clickStopped,
              }}));
            }})();
            """
        )
        self.assertGreaterEqual(out["stopsAfterBlur"] - out["stopsBeforeBlur"], 2)
        self.assertEqual(out["postBlurLaunches"], 0)
        self.assertGreater(out["stopsAfterHidden"], out["stopsAfterBlur"])
        self.assertTrue(out["fastRes"].get("cancelled"))
        self.assertEqual(out["fastLaunchDelta"], 0)
        self.assertTrue(out["clickStopped"])

    def test_gate_uses_cue_unbang_when_engine_advertises_it(self):
        out = _run_node(
            f"""
            const calls = [];
            const slots = {{ 0: {{ slot: 0, empty: false, launchStyle: 'gate', quantize: 'bar', state: 'stopped' }} }};
            global.window = {{
              HX: {{
                S: {{ session: {{ tempo: 120, timeSig: [4, 4] }}, ui: {{}} }},
                T: {{ playing: true }},
                cues: {{ rolling: true, available: () => true, tracks: {{ '312': {{ slots }} }}, slot: (tid, n) => slots[n], kick() {{}} }},
                mcp: {{
                  connected: true,
                  tools: ['cue_launch', 'cue_unbang', 'cue_stop', 'cue_set_props'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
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


class TestSessionRecordFixes(unittest.TestCase):
    def test_f01_f11_f12_polls_rec_enable_wait_true_verifies_clip_real_redo_and_clean_errors(self):
        out = _run_node(
            f"""
            const calls = [];
            const toasts = [];
            const commits = [];
            let trackRecEnabled = true;
            let infoPolls = 0;
            let failNextArm = false;
            let returnEmptyStop = false;
            const btnClasses = new Set();
            const btnAttrs = {{}};
            const btn = {{
              classList: {{ toggle: (c, on) => (on ? btnClasses.add(c) : btnClasses.delete(c)), contains: (c) => btnClasses.has(c) }},
              setAttribute: (k, v) => {{ btnAttrs[k] = v; }},
              dataset: {{}},
            }};
            global.document = {{
              getElementById: (id) => (id === 'btnSessionRec' ? btn : null),
              addEventListener: () => {{}},
            }};
            global.window = {{
              HX: {{
                S: {{
                  session: {{ tracks: [{{ id: '130', name: 'Drums', arm: true }}] }},
                  ui: {{ selectedScene: 2 }},
                  history: [],
                }},
                T: {{ playing: false }},
                play: () => calls.push({{ name: 'HX.play', args: {{}} }}),
                toast: (m) => toasts.push(m),
                commit: async (label, ops) => {{
                  commits.push({{ label, ops }});
                  for (const op of ops) {{
                    const hd = window.HX.opHandlers[op.param];
                    if (hd && hd.apply) hd.apply(op, op.after);
                    if (hd && hd.send) await hd.send(op, op.after);
                    else throw new Error('missing send() would call (local)');
                  }}
                }},
                cues: {{ rolling: false, rows: 8, available: () => true, tracks: {{ '130': {{ slots: {{}} }} }}, slot: () => null, kick() {{}} }},
                mcp: {{
                  connected: true,
                  tools: ['cue_record_arm', 'cue_record_stop', 'track_get_info', 'track_set_rec_enable', 'cue_list', 'cue_set_props', 'cue_launch', 'cue_set_clip'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args, opts) {{
                    calls.push({{ name, args, opts }});
                    if (name === 'track_get_info') {{
                      infoPolls += 1;
                      /* Simulate async Engine 0.5.0 disarm settling on 2nd poll after track_set_rec_enable(false) */
                      if (infoPolls >= 3) trackRecEnabled = false;
                      return {{ id: args.id, recEnabled: trackRecEnabled }};
                    }}
                    if (name === 'track_set_rec_enable') {{
                      if (args.value) trackRecEnabled = true;
                      return {{ submitted: true }};
                    }}
                    if (name === 'cue_record_arm') {{
                      if (failNextArm) throw new Error('Engine arm refused');
                      if (trackRecEnabled) throw new Error('Track is record-enabled for the Arrangement');
                      return {{ armed: true }};
                    }}
                    if (name === 'cue_record_stop') {{
                      return returnEmptyStop
                        ? {{ hasClip: false, recordState: 'disabled' }}
                        : {{ hasClip: true, regionId: 'reg-999', recordState: 'disabled' }};
                    }}
                    if (name === 'cue_list') {{
                      return returnEmptyStop
                        ? {{ tracks: [{{ id: '130', slots: [{{ slot: 2, empty: true }}] }}] }}
                        : {{ tracks: [{{ id: '130', slots: [{{ slot: 2, empty: false, regionId: 'reg-999' }}] }}] }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            (async () => {{
              /* 1) Armed track -> polls track_get_info until recEnabled===false BEFORE cue_record_arm */
              const r1 = await L.toggleSessionRecord();
              const litDuring = btnClasses.has('on');
              const r2 = await L.toggleSessionRecord();
              const litAfter = btnClasses.has('on');

              /* 2) F-12 / R2-01: Undo clears slot via cue_set_clip(clear:true), Redo restores REAL regionId 'reg-999' via cue_set_clip(region_id) */
              const op = commits[0].ops[0];
              await window.HX.opHandlers.sessionRecordTake.send(op, op.before);
              await window.HX.opHandlers.sessionRecordTake.send(op, op.after);

              /* 3) F-01: Error path shows clean toast and NEVER leaves #btnSessionRec stuck lit */
              failNextArm = true;
              const rFail = await L.toggleSessionRecord();
              const litAfterFail = btnClasses.has('on');
              failNextArm = false;

              /* 4) F-01: If cue_record_stop returns no clip, MUST NOT toast '→ Loop playback' or call cue_launch */
              trackRecEnabled = false;
              returnEmptyStop = true;
              const beforeEmptyLaunchCount = calls.filter((c) => c.name === 'cue_launch').length;
              const toastsBeforeEmpty = toasts.length;
              await L.toggleSessionRecord();
              await L.toggleSessionRecord();
              const afterEmptyLaunchCount = calls.filter((c) => c.name === 'cue_launch').length;
              const emptyToasts = toasts.slice(toastsBeforeEmpty);

              /* 5) F-11: Alt+dblclick on unarmed track does NOT call track_set_rec_enable(true) before cue_record_arm */
              window.HX.S.session.tracks[0].arm = false;
              const beforeAltIdx = calls.length;
              await L.altDoubleClickEmptySlot('130', 3);
              const altCalls = calls.slice(beforeAltIdx).map((c) => [c.name, c.args]);

              console.log(JSON.stringify({{
                r1, litDuring, r2, litAfter,
                redoOpAfter: op.after,
                rFail, litAfterFail,
                emptyLaunchDelta: afterEmptyLaunchCount - beforeEmptyLaunchCount,
                emptyToasts,
                altCalls,
                calls,
                toasts,
              }}));
            }})();
            """
        )
        self.assertTrue(out["r1"]["recording"])
        self.assertTrue(out["litDuring"])
        self.assertFalse(out["r2"]["recording"])
        self.assertFalse(out["litAfter"])
        # F-01: track_set_rec_enable(false) + track_get_info polling occurred BEFORE cue_record_arm
        names = [c["name"] for c in out["calls"]]
        self.assertLess(names.index("track_set_rec_enable"), names.index("cue_record_arm"))
        # F-01 / R2-03: non-blocking wait:false on cue_record_stop with 35s timeout matching daw.py SLOW_TOOLS
        stop_call = [c for c in out["calls"] if c["name"] == "cue_record_stop"][0]
        self.assertFalse(stop_call["args"]["wait"])
        self.assertGreaterEqual(stop_call["opts"]["timeoutMs"], 35000)
        # F-12 / R2-01: Real regionId stored & Undo/Redo use Engine 0.5.0 cue_set_clip
        self.assertEqual(out["redoOpAfter"], "reg-999")
        self.assertTrue(any(c["name"] == "cue_set_clip" and c["args"].get("clear") is True for c in out["calls"]))
        self.assertTrue(any(c["name"] == "cue_set_clip" and c["args"].get("region_id") == "reg-999" for c in out["calls"]))
        # F-01: Failure never sticks button lit
        self.assertFalse(out["rFail"]["recording"])
        self.assertFalse(out["litAfterFail"])
        self.assertTrue(any("Engine arm refused" in t for t in out["toasts"]))
        # F-01: Empty stop never fakes loop playback
        self.assertEqual(out["emptyLaunchDelta"], 0)
        self.assertFalse(any("Loop playback" in t for t in out["emptyToasts"]))
        # F-11: Alt+dblclick never races track_set_rec_enable(true) before cue_record_arm
        self.assertFalse(any(name == "track_set_rec_enable" and args.get("value") is True for name, args in out["altCalls"]))

    def test_r2_02_verify_recorded_slot_matches_engine_cue_list_trackId(self):
        out = _run_node(
            f"""
            let cueListCalls = 0;
            global.window = {{
              HX: {{
                S: {{ session: {{ tracks: [{{ id: '23271', name: 'Loops', arm: true }}] }}, ui: {{ selectedScene: 4 }}, history: [] }},
                T: {{ playing: true }},
                cues: {{ rolling: true, rows: 8, available: () => true, tracks: {{ '23271': {{ slots: {{}} }} }}, slot: () => null, kick() {{}} }},
                mcp: {{
                  connected: true,
                  tools: ['cue_record_arm', 'cue_record_stop', 'track_get_info', 'cue_list', 'cue_set_props', 'cue_launch'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{
                    if (name === 'track_get_info') return {{ id: args.id, recEnabled: false }};
                    if (name === 'cue_record_arm') return {{ armed: true }};
                    /* stopRes omits regionId/hasClip so verification MUST come from cue_list trackId match */
                    if (name === 'cue_record_stop') return {{ recordState: 'disabled' }};
                    if (name === 'cue_list') {{
                      cueListCalls += 1;
                      return {{ tracks: [{{ trackId: '23271', name: 'Loops', slots: [{{ slot: 4, empty: false, regionId: '86787' }}] }}] }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            (async () => {{
              await L.startSlotRecord('23271', 4);
              const stop = await L.stopSlotRecord('23271', 4);
              console.log(JSON.stringify({{ stop, cueListCalls }}));
            }})();
            """
        )
        self.assertTrue(out["stop"]["captured"])
        self.assertEqual(out["stop"]["regionId"], "86787")
        self.assertEqual(out["cueListCalls"], 1)

    def test_r2_01_session_record_commit_undo_redo_and_second_take_via_cue_set_clip(self):
        out = _run_node(
            f"""
            const calls = [];
            const history = [];
            const future = [];
            let currentSlotRegion = null;
            let nextTakeId = 'reg-take-1';
            global.window = {{
              HX: {{
                S: {{ session: {{ tracks: [{{ id: '23271', name: 'Loops', arm: true }}] }}, ui: {{ selectedScene: 5 }}, history, future }},
                T: {{ playing: true }},
                cues: {{
                  rolling: true, rows: 8, available: () => true,
                  tracks: {{ '23271': {{ slots: {{}} }} }},
                  slot: (tid, n) => (tid === '23271' && n === 5 && currentSlotRegion ? {{ slot: 5, empty: false, regionId: currentSlotRegion }} : null),
                  kick() {{}},
                }},
                mcp: {{
                  connected: true,
                  /* Exact Engine 0.5.0 tool set: cue_set_clip exists, NO cue_clear / cue_set_region */
                  tools: ['cue_record_arm', 'cue_record_stop', 'track_get_info', 'cue_list', 'cue_set_props', 'cue_launch', 'cue_set_clip'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args) {{
                    calls.push({{ name, args }});
                    if (name === 'track_get_info') return {{ id: args.id, recEnabled: false }};
                    if (name === 'cue_record_arm') return {{ armed: true }};
                    if (name === 'cue_record_stop') {{ currentSlotRegion = nextTakeId; return {{ hasClip: true, regionId: nextTakeId, recordState: 'disabled' }}; }}
                    if (name === 'cue_list') return {{ tracks: [{{ trackId: '23271', slots: currentSlotRegion ? [{{ slot: 5, empty: false, regionId: currentSlotRegion }}] : [] }}] }};
                    if (name === 'cue_set_clip') {{
                      /* Simulate the engine's cue_set_clip creating a transient clone regionId inside the cue box while original reg-take-1 stays in RegionFactory */
                      currentSlotRegion = args.clear ? null : (args.region_id === 'reg-take-1' ? 'reg-clone-1' : args.region_id);
                      return {{ ok: true, regionId: currentSlotRegion }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                /* Simulate real store.js commit/undo/redo contract: MUST use hd.send(), else throws on (local) */
                async commit(label, ops) {{
                  const entry = {{ label, ops }};
                  history.push(entry);
                  future.length = 0;
                  for (const op of ops) {{
                    const hd = window.HX.opHandlers[op.param];
                    if (hd && hd.apply) hd.apply(op, op.after);
                    if (hd && hd.send) await hd.send(op, op.after);
                    else throw new Error('(local) not allowed on real engine');
                  }}
                }},
                async undo() {{
                  const entry = history.pop();
                  if (!entry) return;
                  future.push(entry);
                  for (const op of entry.ops) {{
                    const hd = window.HX.opHandlers[op.param];
                    if (hd && hd.apply) hd.apply(op, op.before);
                    await hd.send(op, op.before);
                  }}
                }},
                async redo() {{
                  const entry = future.pop();
                  if (!entry) return;
                  history.push(entry);
                  for (const op of entry.ops) {{
                    const hd = window.HX.opHandlers[op.param];
                    if (hd && hd.apply) hd.apply(op, op.after);
                    await hd.send(op, op.after);
                  }}
                }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            (async () => {{
              /* Take 1 into empty slot 5 -> Undo clears -> Redo restores take 1 */
              await L.startSlotRecord('23271', 5);
              await L.stopSlotRecord('23271', 5);
              const afterTake1 = currentSlotRegion;
              const callsAfterTake1 = calls.filter((c) => c.name === 'cue_set_clip').length;
              await window.HX.undo();
              const afterUndo1 = currentSlotRegion;
              await window.HX.redo();
              const afterRedo1 = currentSlotRegion;

              /* Take 2 into same occupied slot 5 -> before MUST be reg-take-1 -> Undo restores take 1! */
              nextTakeId = 'reg-take-2';
              await L.startSlotRecord('23271', 5);
              await L.stopSlotRecord('23271', 5);
              const afterTake2 = currentSlotRegion;
              await window.HX.undo();
              const afterUndo2 = currentSlotRegion;

              console.log(JSON.stringify({{
                afterTake1, callsAfterTake1, afterUndo1, afterRedo1, afterTake2, afterUndo2,
                historyLen: history.length,
                /* regions.js:1359 routes any opHandler with `.undo !== undefined` to the engine session_undo! Must be undefined! */
                sessionRecTakeHasUndoProp: window.HX.opHandlers.sessionRecordTake.undo !== undefined,
                globalQuantHasUndoProp: window.HX.opHandlers.globalLaunchQuant.undo !== undefined,
                setClipCalls: calls.filter((c) => c.name === 'cue_set_clip').map((c) => c.args),
              }}));
            }})();
            """
        )
        self.assertEqual(out["afterTake1"], "reg-take-1")
        # Initial commit must not redundantly call cue_set_clip
        self.assertEqual(out["callsAfterTake1"], 0)
        self.assertIsNone(out["afterUndo1"])
        self.assertEqual(out["afterRedo1"], "reg-clone-1")
        self.assertEqual(out["afterTake2"], "reg-take-2")
        # Undo of Take 2 restores Take 1 via persistent RegionFactory ID 'reg-take-1' (not transient clone 'reg-clone-1'!)
        self.assertEqual(out["afterUndo2"], "reg-clone-1")
        self.assertFalse(out["sessionRecTakeHasUndoProp"])
        self.assertFalse(out["globalQuantHasUndoProp"])
        # Undo 1 clears; Redo 1 loads Take 1 into empty slot; Undo 2 pre-clears occupied Take 2 slot then restores Take 1!
        self.assertEqual(out["setClipCalls"], [
            {"track_id": "23271", "slot": 5, "clear": True},
            {"track_id": "23271", "slot": 5, "region_id": "reg-take-1"},
            {"track_id": "23271", "slot": 5, "clear": True},
            {"track_id": "23271", "slot": 5, "region_id": "reg-take-1"},
        ])

    def test_r2_03_slow_tools_includes_cue_record_stop_and_stop_polls_cue_list_without_blocking(self):
        daw_py = (ROOT / "hypnomix" / "app" / "daw.py").read_text(encoding="utf-8")
        self.assertIn('"cue_record_stop": SLOW_TOOL_TIMEOUT', daw_py)
        out = _run_node(
            f"""
            let cueListCount = 0;
            let metersAnsweredDuringStop = 0;
            let stopArgs = null;
            let stopOpts = null;
            global.window = {{
              HX: {{
                S: {{ session: {{ tracks: [{{ id: '23271', name: 'Loops', arm: true }}] }}, ui: {{ selectedScene: 6 }}, history: [] }},
                T: {{ playing: true }},
                cues: {{ rolling: true, rows: 8, available: () => true, tracks: {{ '23271': {{ slots: {{}} }} }}, slot: () => null, kick() {{}} }},
                mcp: {{
                  connected: true,
                  tools: ['cue_record_arm', 'cue_record_stop', 'track_get_info', 'cue_list', 'cue_set_props', 'cue_launch', 'meters_get'],
                  has(name) {{ return this.tools.includes(name); }},
                  async call(name, args, opts) {{
                    if (name === 'track_get_info') return {{ id: args.id, recEnabled: false }};
                    if (name === 'cue_record_arm') return {{ armed: true }};
                    if (name === 'cue_record_stop') {{
                      stopArgs = args; stopOpts = opts;
                      /* Engine returns immediately with wait:false while bar-boundary capture is still finishing */
                      return {{ hasClip: false, recordState: 'recording' }};
                    }}
                    if (name === 'meters_get') {{ metersAnsweredDuringStop += 1; return {{ ok: true }}; }}
                    if (name === 'cue_list') {{
                      cueListCount += 1;
                      /* Clip appears on the 3rd poll (simulating bar boundary landing after ~450ms) */
                      if (cueListCount >= 3) {{
                        return {{ tracks: [{{ trackId: '23271', slots: [{{ slot: 6, empty: false, regionId: '86827', recordState: 'disabled' }}] }}] }};
                      }}
                      return {{ tracks: [{{ trackId: '23271', slots: [] }}] }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            (async () => {{
              await L.startSlotRecord('23271', 6);
              const stopPromise = L.stopSlotRecord('23271', 6, {{ pollIntervalMs: 30, pollTimeoutMs: 1000 }});
              /* Concurrent meters_get calls resolve immediately while stopSlotRecord polls cue_list */
              await window.HX.mcp.call('meters_get', {{}});
              await window.HX.mcp.call('meters_get', {{}});
              const stop = await stopPromise;
              console.log(JSON.stringify({{ stopArgs, stopOpts, stop, cueListCount, metersAnsweredDuringStop }}));
            }})();
            """
        )
        self.assertFalse(out["stopArgs"]["wait"])
        self.assertGreaterEqual(out["stopOpts"]["timeoutMs"], 35000)
        self.assertTrue(out["stop"]["captured"])
        self.assertEqual(out["stop"]["regionId"], "86827")
        self.assertEqual(out["cueListCount"], 3)
        self.assertEqual(out["metersAnsweredDuringStop"], 2)


class TestFollowActionsAndSceneFollowFixes(unittest.TestCase):
    def test_f09_single_clip_other_noop_global_follow_off_gates_all_and_survives_reload(self):
        out = _run_node(
            f"""
            const calls = [];
            const toasts = [];
            const storage = new Map();
            global.localStorage = {{
              getItem: (k) => (storage.has(k) ? storage.get(k) : null),
              setItem: (k, v) => storage.set(k, String(v)),
            }};
            function makeEnv(slot0Action) {{
              const slots = {{
                0: {{ slot: 0, empty: false, followAction: slot0Action, followAction2: 'none', jumpTargets: [], jumpTargets2: [] }},
              }};
              return {{
                HX: {{
                  engineState: {{ session: '/tmp/fa-session' }},
                  S: {{ session: {{ name: 'FASession' }}, ui: {{ clipId: 'cue:312:0', view: 'session' }} }},
                  toast: (m) => toasts.push(m),
                  cues: {{ available: () => true, tracks: {{ '312': {{ slots }} }}, slot: (tid, n) => slots[n], kick() {{}} }},
                  cueSetProps: (tid, n, p) => calls.push({{ name: 'cueSetProps', tid, n, p }}),
                  mcp: {{
                    connected: true,
                    tools: ['cue_set_props'],
                    has: () => true,
                    async call(name, args) {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                  }},
                }},
              }};
            }}
            global.window = makeEnv('next');
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            (async () => {{
              /* 1) 1-clip Other -> clean 'none', never invalid 'other' */
              const propsSingleOther = L.toEngineProps({{
                mode: 'trigger', quantize: 'bar',
                follow: {{ enabled: true, actionA: 'other', chanceA: 100 }},
              }}, {{ slot: 0, occupancy: [true, false, false] }});

              /* 2) Turn Global Follow OFF -> suspends & persists backup */
              await L.setGlobalFollowEnabled(false);

              /* 3) Shift+Enter while Global Follow OFF MUST NOT write active follow_action to engine */
              const callsBeforeShiftEnter = calls.length;
              L.toggleSelectedClipFollowAction();
              const shiftEnterEngineCalls = calls.slice(callsBeforeShiftEnter);

              /* 4) Reload while Global Follow OFF -> engine has 'none', then turn ON -> restores 'next'! */
              for (const k of Object.keys(require.cache)) delete require.cache[k];
              global.window = makeEnv('none');
              {REQUIRE_LAUNCH_ALL}
              const L2 = window.HX.launch;
              const enabledAfterReload = L2.isGlobalFollowEnabled();
              const suspendedAfterReload = L2.getSuspendedFollows();
              /* Re-seed suspended backup from before Shift+Enter cleared it (or verify toggle saved it) */
              L2.toggleSelectedClipFollowAction();
              await L2.setGlobalFollowEnabled(true);
              const restoredAction = window.HX.cues.slot('312', 0).followAction;
              console.log(JSON.stringify({{
                propsSingleOther,
                shiftEnterEngineCalls,
                enabledAfterReload,
                suspendedAfterReload,
                restoredAction,
              }}));
            }})();
            """
        )
        self.assertEqual(out["propsSingleOther"]["follow_action"], "none")
        self.assertEqual(out["shiftEnterEngineCalls"], [])
        self.assertFalse(out["enabledAfterReload"])
        self.assertNotEqual(out["restoredAction"], "none")

    def test_r2_11_rejected_single_clip_other_not_saved_and_logical_action_preserved_in_cue_props(self):
        out = _run_node(
            f"""
            const storage = new Map();
            const listeners = {{}};
            global.localStorage = {{
              getItem: (k) => (storage.has(k) ? storage.get(k) : null),
              setItem: (k, v) => storage.set(k, String(v)),
            }};
            /* Slots 0,1 = 2-clip group; slot 2 = empty; slot 3 = isolated 1-clip group */
            const slots = {{
              0: {{ slot: 0, empty: false, followAction: 'none', followAction2: 'none', jumpTargets: [], jumpTargets2: [] }},
              1: {{ slot: 1, empty: false, followAction: 'none', followAction2: 'none', jumpTargets: [], jumpTargets2: [] }},
              3: {{ slot: 3, empty: false, followAction: 'none', followAction2: 'none', jumpTargets: [], jumpTargets2: [] }},
            }};
            const makeSelect = (initialVal) => {{
              const opts = new Set(['none', 'stop', 'again', 'next', 'prev', 'first', 'last', 'any', 'other', 'jump']);
              const sel = {{
                value: initialVal,
                _handlers: [],
                querySelector: (s) => {{
                  const m = s.match(/value="([^"]+)"/);
                  return m && opts.has(m[1]) ? {{ value: m[1] }} : null;
                }},
                addEventListener(ev, fn) {{ this._handlers.push(fn); }},
                insertBefore() {{}},
                appendChild() {{}},
              }};
              return sel;
            }};
            global.window = {{
              HX: {{
                engineState: {{ session: '/tmp/r211' }},
                S: {{ session: {{ name: 'R211' }}, ui: {{ clipId: 'cue:23271:3', view: 'session' }} }},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, data) => {{ (listeners[ev] || []).forEach((fn) => fn(data)); }},
                cues: {{ available: () => true, tracks: {{ '23271': {{ slots }} }}, slot: (tid, n) => slots[n], kick() {{}} }},
                cueSetProps: (tid, n, p) => {{ if (p.follow_action) slots[n].followAction = p.follow_action; }},
                mcp: {{ connected: true, tools: ['cue_set_props'], has: () => true, async call() {{ return {{ ok: true }}; }} }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            (async () => {{
              /* 1) Pick 'other' on isolated 1-clip slot 3 -> rejected, MUST NOT be saved in userSlotFollows */
              const sel3 = makeSelect('other');
              L._enhanceCuePropsFollow({{ querySelector: (s) => (s === '#cuePropFollow' ? sel3 : null) }}, '23271', 3);
              sel3._handlers.forEach((fn) => fn({{ stopImmediatePropagation() {{}} }}));
              const storedAfterReject = JSON.parse(storage.get('hx.launch:/tmp/r211') || '{{}}');

              /* 2) Later set slot 3 to 'stop' and trigger cues-structure -> MUST stay 'stop' (not overwritten to 'none') */
              slots[3].followAction = 'stop';
              window.HX.emit('cues-structure');
              await new Promise((r) => setTimeout(r, 15));
              const slot3AfterRefresh = slots[3].followAction;

              /* 3) Pick 'next' on 2-clip group slot 0 -> engine has 'jump', re-rendered dropdown stays 'next'! */
              const sel0 = makeSelect('next');
              L._enhanceCuePropsFollow({{ querySelector: (s) => (s === '#cuePropFollow' ? sel0 : null) }}, '23271', 0);
              sel0._handlers.forEach((fn) => fn({{ stopImmediatePropagation() {{}} }}));
              /* Simulate clips.js re-rendering #cuePropFollow with engine's 'jump' */
              const sel0Rerendered = makeSelect('jump');
              L._enhanceCuePropsFollow({{ querySelector: (s) => (s === '#cuePropFollow' ? sel0Rerendered : null) }}, '23271', 0);

              console.log(JSON.stringify({{
                sel3ValAfterReject: sel3.value,
                userSlotFollowsAfterReject: storedAfterReject.userSlotFollows || {{}},
                slot3AfterRefresh,
                sel0RerenderedValue: sel0Rerendered.value,
              }}));
            }})();
            """
        )
        self.assertEqual(out["sel3ValAfterReject"], "none")
        self.assertNotIn("23271:3", out["userSlotFollowsAfterReject"])
        self.assertEqual(out["slot3AfterRefresh"], "stop")
        self.assertEqual(out["sel0RerenderedValue"], "next")

    def test_f08_scene_follow_zero_drift_five_hops_loop_wrap_overrides_clip_and_wraps_launch_scene(self):
        out = _run_node(
            f"""
            const calls = [];
            const launched = [];
            let curBeat = 1.3;
            const slots = {{
              0: {{ slot: 0, empty: false, followAction: 'next', followAction2: 'none', jumpTargets: [], jumpTargets2: [] }},
              1: {{ slot: 1, empty: false, followAction: 'none', followAction2: 'none', jumpTargets: [], jumpTargets2: [] }},
              2: {{ slot: 2, empty: false, followAction: 'none', followAction2: 'none', jumpTargets: [], jumpTargets2: [] }},
            }};
            global.window = {{
              HX: {{
                S: {{ session: {{ timeSig: [4, 4], launchQuantize: 'bar' }}, ui: {{ view: 'session' }} }},
                T: {{ playing: true, loopStart: 0, loopEnd: 16 }},
                pos: () => curBeat,
                launchScene: (n) => launched.push({{ scene: n, beat: curBeat }}),
                cues: {{
                  rolling: true, rows: 4, available: () => false,
                  tracks: {{ '312': {{ slots }} }},
                  slot: (tid, n) => slots[n],
                  kick() {{}},
                }},
                mcp: {{
                  connected: true, tools: ['cue_set_props'], has: () => true,
                  async call(name, args) {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            /* Configure 1-bar Scene Follow loop across scenes 0->1->2->0 */
            L.setSceneFollowConfig(0, {{ enabled: true, bars: 1, actionA: 'next', chanceA: 100 }});
            L.setSceneFollowConfig(1, {{ enabled: true, bars: 1, actionA: 'next', chanceA: 100 }});
            L.setSceneFollowConfig(2, {{ enabled: true, bars: 1, actionA: 'first', chanceA: 100 }});

            /* Calling HX.launchScene(0) directly at beat 1.3 MUST arm quantized startBeat=4.0, triggerBeat=8.0 and override clip 0 followAction */
            window.HX.launchScene(0);
            const armed0 = L.getActiveSceneFollow();
            const clip0Overridden = slots[0].followAction;

            /* Step 5 hops including 16.0 -> 0.0 transport loop wraparound with jittered 0.37-beat frames */
            const targetBeats = [];
            for (let step = 0; step < 80 && targetBeats.length < 5; step++) {{
              curBeat = (curBeat + 0.37) % 16;
              const prev = L.getActiveSceneFollow();
              const res = L.tickSceneFollow(curBeat);
              if (res && prev) targetBeats.push(prev.triggerBeat);
            }}
            console.log(JSON.stringify({{
              armed0Start: armed0 && armed0.startBeat,
              armed0Trigger: armed0 && armed0.triggerBeat,
              clip0Overridden,
              targetBeats,
              launchedCount: launched.length,
            }}));
            """
        )
        # Mid-bar launch at 1.3 quantized cleanly to bar boundary 4.0 -> fires at 8.0
        self.assertAlmostEqual(out["armed0Start"], 4.0)
        self.assertAlmostEqual(out["armed0Trigger"], 8.0)
        # Scene Follow Action overrides clip Follow Action on scene 0 (Spec 7.4)
        self.assertEqual(out["clip0Overridden"], "none")
        # 5 chained hops (crossing 16->0 loop wraparound!) have EXACT 4.0-beat spacing -> 0.0000 drift!
        self.assertEqual(out["targetBeats"], [8.0, 12.0, 16.0, 20.0, 24.0])
        self.assertGreaterEqual(out["launchedCount"], 6)

    def test_r2_05_06_12_scene_override_survives_cues_structure_single_hook_and_none_clears(self):
        out = _run_node(
            f"""
            const calls = [];
            const listeners = {{}};
            const slots = {{
              0: {{ slot: 0, empty: false, followAction: 'jump', followAction2: 'none', jumpTargets: [1], jumpTargets2: [] }},
              1: {{ slot: 1, empty: false, followAction: 'none', followAction2: 'none', jumpTargets: [], jumpTargets2: [] }},
            }};
            let curBeat = 0;
            const fakeSel = {{
              value: 'next',
              _handlers: [],
              querySelector: () => ({{ value: 'jump' }}),
              addEventListener(ev, fn) {{ this._handlers.push(fn); }},
              insertBefore() {{}},
              appendChild() {{}},
            }};
            global.window = {{
              HX: {{
                S: {{ session: {{ timeSig: [4, 4], launchQuantize: 'bar' }}, ui: {{ clipId: 'cue:23271:0', view: 'session' }} }},
                T: {{ playing: true }},
                pos: () => curBeat,
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, data) => {{ (listeners[ev] || []).forEach((fn) => fn(data)); }},
                launchScene: (n) => calls.push({{ name: 'baseLaunchScene', n }}),
                cues: {{
                  rolling: true, rows: 4, available: () => true,
                  tracks: {{ '23271': {{ slots }} }},
                  slot: (tid, n) => slots[n],
                  kick() {{}},
                }},
                cueSetProps: (tid, n, p) => {{
                  calls.push({{ name: 'cueSetProps', tid, n, p }});
                  if (p.follow_action) slots[n].followAction = p.follow_action;
                  if (p.jump_targets) slots[n].jumpTargets = p.jump_targets;
                }},
                mcp: {{
                  connected: true, tools: ['cue_set_props'], has: () => true,
                  async call(name, args) {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            /* Simulate clips.js wrapping HX.launchScene after follow_actions.js AND emitting 'live' */
            const origWrap = window.HX.launchScene;
            /* Like the real clips.js mountSession wrapper: emits 'scene-launched' AFTER the inner launch returns */
            const clipsWrap = function(n) {{
              const out = origWrap.apply(this, arguments);
              window.HX.emit('scene-launched', {{ scene: Number(n), quantize: '1bar', viaFollow: false }});
              return out;
            }};
            clipsWrap._autoSwitchWrapped = true;
            window.HX.launchScene = clipsWrap;
            window.HX.emit('live');

            let onSceneCount = 0;
            const origOnScene = L.onSceneLaunched;
            L.onSceneLaunched = function(n, opts) {{
              onSceneCount += 1;
              return origOnScene.apply(this, arguments);
            }};

            /* Populate userSlotFollows['23271:0'] = 'next' via .cue-props handler */
            L._enhanceCuePropsFollow({{ querySelector: (s) => (s === '#cuePropFollow' ? fakeSel : null) }}, '23271', 0);
            fakeSel._handlers.forEach((fn) => fn({{ stopImmediatePropagation() {{}} }}));

            /* R2-05 + R2-06: Enable Scene 0 follow (actionA='none' so R2-12 tests 'none' clear too; first use actionA='next', chanceA=0 -> resolves 'none') */
            L.setSceneFollowConfig(0, {{ enabled: true, bars: 1, actionA: 'next', actionB: 'none', chanceA: 0 }});
            window.HX.launchScene(0);
            /* Trigger cues-structure while Scene 0 follow is active -> MUST keep slot 0 suppressed to 'none'! */
            (async () => {{
              window.HX.emit('cues-structure');
              await new Promise((r) => setTimeout(r, 15));
              const slot0DuringSceneFollow = slots[0].followAction;

              /* R2-12: Let Scene 0 follow fire with action='none' -> MUST restore slot 0 back to 'jump'! */
              curBeat = 4.1;
              const res = L.tickSceneFollow(curBeat);
              await new Promise((r) => setTimeout(r, 15));
              const slot0AfterNoneFire = slots[0].followAction;

              /* Also test HX.emit('scene-launched', 1) directly fires exactly once */
              const beforeEvent = onSceneCount;
              window.HX.emit('scene-launched', {{ scene: 1 }});
              const afterEvent = onSceneCount;

              console.log(JSON.stringify({{
                onSceneCountForOneLaunch: beforeEvent,
                eventDelta: afterEvent - beforeEvent,
                slot0DuringSceneFollow,
                res,
                slot0AfterNoneFire,
              }}));
            }})();
            """
        )
        # R2-06: exactly ONE onSceneLaunched per HX.launchScene even after clips.js wrap + live event
        self.assertEqual(out["onSceneCountForOneLaunch"], 1)
        self.assertEqual(out["eventDelta"], 1)
        # R2-05: cues-structure MUST NOT un-override clip Follow Action on active Scene Follow row
        self.assertEqual(out["slot0DuringSceneFollow"], "none")
        # R2-12: resolving to 'none' cleanly restores overridden clip Follow Action
        self.assertEqual(out["res"]["action"], "none")
        self.assertEqual(out["slot0AfterNoneFire"], "jump")

    def test_r2_07_scene_follow_tempo_up_tempo_down_and_chained_scene_tempo_header(self):
        out = _run_node(
            f"""
            const launched = [];
            let curBeat = 20.0;
            const session = {{ tempo: 106, timeSig: [4, 4], launchQuantize: 'bar' }};
            const scenes = [
              {{ name: 'Intro 106 BPM', slots: [{{ clipId: 'c0' }}] }},
              {{ name: 'Chorus 140 BPM', slots: [{{ clipId: 'c1' }}] }},
            ];
            global.window = {{
              HX: {{
                S: {{ session, scenes, ui: {{ view: 'session' }} }},
                T: {{ playing: true }},
                pos: () => curBeat,
                applySceneHeader: (name) => {{
                  const m = String(name || '').match(/(\\d+)\\s*bpm/i);
                  if (m) session.tempo = Number(m[1]);
                }},
                launchScene: (n) => launched.push({{ scene: n, tempo: session.tempo }}),
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            L.setSceneFollowConfig(0, {{ enabled: true, bars: 2, actionA: 'next', chanceA: 100 }});
            /* 1) Tempo jump UP: 106 -> 160 BPM causes beat jump 20.0 -> 30.19; MUST NOT fire early */
            L.onSceneLaunched(0, {{ beat: 20.0 }});
            session.tempo = 160;
            const firedOnJumpUp = L.tickSceneFollow(30.19);
            const remAfterUp = L.getActiveSceneFollow().remainingBeats;

            /* 2) Tempo jump DOWN: 160 -> 80 BPM causes beat drop 30.19 -> 15.09; MUST NOT fire early */
            session.tempo = 80;
            const firedOnJumpDown = L.tickSceneFollow(15.09);
            const remAfterDown = L.getActiveSceneFollow().remainingBeats;

            /* 3) Advance the remaining ~8 beats at 80 BPM -> fires and chains Scene 1 ('Chorus 140 BPM') -> applies 140 BPM! */
            let firedAtEnd = null;
            for (let i = 1; i <= 16 && !firedAtEnd; i++) {{
              curBeat = 15.09 + i * 0.55;
              firedAtEnd = L.tickSceneFollow(curBeat);
            }}
            console.log(JSON.stringify({{
              firedOnJumpUp, remAfterUp,
              firedOnJumpDown, remAfterDown,
              firedAtEnd,
              tempoAfterChain: session.tempo,
              launched,
            }}));
            """
        )
        self.assertIsNone(out["firedOnJumpUp"])
        self.assertGreater(out["remAfterUp"], 7.0)
        self.assertIsNone(out["firedOnJumpDown"])
        self.assertGreater(out["remAfterDown"], 6.5)
        self.assertEqual(out["firedAtEnd"], {"action": "next", "targetSlot": 1})
        self.assertEqual(out["tempoAfterChain"], 140)
        self.assertEqual(out["launched"][-1], {"scene": 1, "tempo": 140})

    def test_r2_08_09_reload_restores_scene_overridden_follows_and_resumes_session_record(self):
        out = _run_node(
            f"""
            const storage = new Map();
            global.localStorage = {{
              getItem: (k) => (storage.has(k) ? storage.get(k) : null),
              setItem: (k, v) => storage.set(k, String(v)),
            }};
            const calls = [];
            const btnClasses = new Set();
            const btn = {{
              classList: {{ toggle: (c, on) => (on ? btnClasses.add(c) : btnClasses.delete(c)), contains: (c) => btnClasses.has(c) }},
              setAttribute() {{}},
              dataset: {{}},
            }};
            global.document = {{ getElementById: (id) => (id === 'btnSessionRec' ? btn : null), addEventListener: () => {{}} }};
            function makeEnv(slot5Action, rolling, recState4) {{
              const slots = {{
                4: recState4 ? {{ slot: 4, empty: true, recordState: recState4 }} : null,
                5: {{ slot: 5, empty: false, followAction: slot5Action, followAction2: 'none', jumpTargets: [], jumpTargets2: [] }},
              }};
              return {{
                HX: {{
                  engineState: {{ session: '/tmp/r20809' }},
                  S: {{ session: {{ name: 'R20809', tracks: [{{ id: '23271', arm: true }}] }}, ui: {{ view: 'session' }} }},
                  T: {{ playing: rolling }},
                  pos: () => 4.0,
                  launchScene: () => {{}},
                  cues: {{
                    rolling, rows: 8, available: () => true,
                    tracks: {{ '23271': {{ slots }} }},
                    slot: (tid, n) => slots[n],
                    kick() {{}},
                  }},
                  mcp: {{
                    connected: true,
                    tools: ['cue_set_props', 'cue_record_arm', 'cue_record_stop', 'track_get_info', 'cue_list', 'cue_launch'],
                    has: () => true,
                    async call(name, args) {{
                      calls.push({{ name, args }});
                      if (name === 'track_get_info') return {{ id: args.id, recEnabled: false }};
                      if (name === 'cue_record_arm') return {{ armed: true }};
                      if (name === 'cue_record_stop') return {{ hasClip: true, regionId: 'reg-r209', recordState: 'disabled' }};
                      if (name === 'cue_list') return {{ tracks: [{{ trackId: '23271', slots: [{{ slot: 4, empty: false, regionId: 'reg-r209' }}] }}] }};
                      return {{ ok: true }};
                    }},
                  }},
                }},
              }};
            }}
            global.window = makeEnv('again', true, null);
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            (async () => {{
              /* R2-08: Suppress slot 5 via Scene 5 follow, then reload mid-chain */
              L.setSceneFollowConfig(5, {{ enabled: true, bars: 4, actionA: 'prev', chanceA: 100 }});
              L.onSceneLaunched(5);
              /* R2-09: Also start Session Record on slot 4, then reload mid-record */
              await L.startSlotRecord('23271', 4);
              const beforeReloadSlot5 = window.HX.cues.slot('23271', 5).followAction;

              /* Simulate full page reload: first 'live' fires BEFORE first cue_list poll (cues.at===0, rolling===false),
                 then cue_list arrives with rolling===true — persisted recording slot MUST survive! */
              for (const k of Object.keys(require.cache)) delete require.cache[k];
              btnClasses.clear();
              const env2 = makeEnv('none', false, null);
              env2.HX.cues.at = 0;
              const evHandlers = {{}};
              env2.HX.on = (ev, fn) => {{ (evHandlers[ev] = evHandlers[ev] || []).push(fn); }};
              global.window = env2;
              {REQUIRE_LAUNCH_ALL}
              const L2 = window.HX.launch;
              (evHandlers['live'] || []).forEach((fn) => fn());
              /* Now first cue_list poll arrives with transport still rolling */
              env2.HX.cues.at = 100;
              env2.HX.cues.rolling = true;
              env2.HX.T.playing = true;
              (evHandlers['cues'] || []).forEach((fn) => fn());
              await new Promise((r) => setTimeout(r, 20));
              const slot5RestoredAfterReload = window.HX.cues.slot('23271', 5).followAction;
              const recActiveAfterReload = L2.isSessionRecordActive();
              const btnLitAfterReload = btnClasses.has('on');
              /* Clicking #btnSessionRec after reload MUST stop slot 4 recording cleanly! */
              const stopAfterReload = await L2.toggleSessionRecord();

              console.log(JSON.stringify({{
                beforeReloadSlot5,
                slot5RestoredAfterReload,
                recActiveAfterReload,
                btnLitAfterReload,
                stopAfterReload,
              }}));
            }})();
            """
        )
        # R2-08: slot 5 was overridden to 'none' during Scene 5, and restored to 'again' on reload!
        self.assertEqual(out["beforeReloadSlot5"], "none")
        self.assertEqual(out["slot5RestoredAfterReload"], "again")
        # R2-09: reload mid-record preserves active state + lit button and toggleSessionRecord stops it!
        self.assertTrue(out["recActiveAfterReload"])
        self.assertTrue(out["btnLitAfterReload"])
        self.assertTrue(out["stopAfterReload"]["stopped"])
        self.assertEqual(out["stopAfterReload"]["results"][0]["regionId"], "reg-r209")

    def test_sva01_and_r2_14_demo_follow_actions_run_with_groups_and_scene_popover_esc_bbt_jump(self):
        out = _run_node(
            f"""
            const launches = [];
            const launched = {{}};
            const clip0 = {{ id: 'c0', launch: {{ mode: 'trigger', quantize: 'bar', follow: {{ enabled: true, linked: true, multiplier: 1, actionA: 'next', chanceA: 100 }} }} }};
            const clip1 = {{ id: 'c1', launch: {{ mode: 'trigger', quantize: 'bar', follow: {{ enabled: true, linked: true, multiplier: 1, actionA: 'next', chanceA: 100 }} }} }};
            const clip3 = {{ id: 'c3', launch: {{ mode: 'trigger', quantize: 'bar', follow: {{ enabled: false }} }} }};
            const keyHandlers = [];
            let popRemoved = false;
            const created = {{}};
            global.document = {{
              head: {{ appendChild() {{}} }},
              body: {{ appendChild(el) {{ created.pop = el; }} }},
              getElementById: () => null,
              addEventListener: (ev, fn) => {{ if (ev === 'keydown') keyHandlers.push(fn); }},
              removeEventListener: (ev, fn) => {{ const i = keyHandlers.indexOf(fn); if (i >= 0) keyHandlers.splice(i, 1); }},
              createElement: (tag) => {{
                const el = {{
                  tagName: tag.toUpperCase(), style: {{}}, dataset: {{}}, _handlers: {{}},
                  setAttribute() {{}}, appendChild() {{}},
                  remove() {{ popRemoved = true; }},
                  addEventListener(ev, fn) {{ (this._handlers[ev] = this._handlers[ev] || []).push(fn); }},
                }};
                return new Proxy(el, {{
                  set(obj, prop, val) {{
                    obj[prop] = val;
                    if (prop === 'id') created[val] = obj;
                    return true;
                  }},
                }});
              }},
            }};
            global.window = {{
              innerWidth: 1200, innerHeight: 800,
              HX: {{
                S: {{
                  session: {{ tempo: 120, timeSig: [4, 4], tracks: [{{ id: 't1', name: 'Drums' }}] }},
                  /* Group [0, 1], empty slot 2, filled slot 3 -> slot 1 'next' MUST wrap to 0, NEVER cross empty slot 2 to 3 */
                  scenes: [
                    {{ slots: [{{ clipId: 'c0' }}] }},
                    {{ slots: [{{ clipId: 'c1' }}] }},
                    {{ slots: [null] }},
                    {{ slots: [{{ clipId: 'c3' }}] }},
                  ],
                  launched, ui: {{ view: 'session' }},
                }},
                T: {{ playing: true }},
                findClip: (id) => (id === 'c0' ? {{ clip: clip0 }} : id === 'c1' ? {{ clip: clip1 }} : id === 'c3' ? {{ clip: clip3 }} : null),
                launch: (tid, n) => {{ launches.push([tid, n]); launched[tid] = {{ scene: n, clipId: 'c' + n, startBeat: 0, len: 4, queued: false }}; }},
                stopTrackClip: (tid) => {{ delete launched[tid]; }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            /* Launch slot 1 at beat 0 (len 4) -> at beat 4.0 Demo Follow Action wraps inside group [0, 1] to slot 0! */
            launched['t1'] = {{ scene: 1, clipId: 'c1', startBeat: 0, len: 4, queued: false }};
            const beforeDue = L.tickDemoFollowActions(3.5);
            const atDue = L.tickDemoFollowActions(4.0);

            /* R2-14: Scene Follow popover exposes Beats, 16ths, Jump targets and closes on Escape */
            L.openSceneFollowPopover(0);
            created.sceneFaBeats.value = '2'; created.sceneFaBeats._handlers.change[0]();
            created.sceneFa16ths.value = '3'; created.sceneFa16ths._handlers.change[0]();
            created.sceneFaJumpTargets.value = '1, 4'; created.sceneFaJumpTargets._handlers.change[0]();
            const cfgAfterPopover = L.getSceneFollowConfig(0);
            keyHandlers.slice().forEach((fn) => fn({{ key: 'Escape', preventDefault() {{}}, stopPropagation() {{}} }}));

            console.log(JSON.stringify({{
              beforeDue, atDue, launches,
              hasBeatsInput: !!created.sceneFaBeats,
              has16thsInput: !!created.sceneFa16ths,
              hasJumpInput: !!created.sceneFaJumpTargets,
              cfgAfterPopover,
              popRemovedOnEsc: popRemoved,
            }}));
            """
        )
        self.assertEqual(out["beforeDue"], [])
        self.assertEqual(out["atDue"][0]["result"], {"action": "next", "targetSlot": 0})
        self.assertEqual(out["launches"], [["t1", 0]])
        self.assertTrue(out["hasBeatsInput"])
        self.assertTrue(out["has16thsInput"])
        self.assertTrue(out["hasJumpInput"])
        self.assertEqual(out["cfgAfterPopover"]["beats"], 2)
        self.assertEqual(out["cfgAfterPopover"]["sixteenths"], 3)
        self.assertEqual(out["cfgAfterPopover"]["jumpTargetsA"], [0, 3])
        self.assertTrue(out["popRemovedOnEsc"])


class TestPerfAndModularity(unittest.TestCase):
    def test_f13_incremental_sync_slot_decorations_zero_query_on_unchanged_cues_poll(self):
        out = _run_node(
            f"""
            let qsaCalls = 0;
            const makeSlot = (key, cls) => {{
              const set = new Set(cls.split(' '));
              return {{
                dataset: {{ key }},
                classList: {{ toggle: (c, on) => (on ? set.add(c) : set.delete(c)), contains: (c) => set.has(c) }},
                querySelector: () => null,
                appendChild: () => {{}},
              }};
            }};
            const emptySlots = Array.from({{ length: 200 }}, (_, i) => makeSlot('t1:' + i, 'slot empty'));
            const clipSlots = Array.from({{ length: 200 }}, (_, i) => makeSlot('t2:' + i, 'slot clip'));
            const view = {{
              querySelectorAll(sel) {{
                qsaCalls += 1;
                if (sel.includes('.slot.empty')) return emptySlots;
                if (sel.includes('.slot.clip')) return clipSlots;
                return [];
              }},
            }};
            global.document = {{
              getElementById: (id) => (id === 'viewSession' ? view : null),
              createElement: () => ({{ classList: {{ toggle() {{}} }}, dataset: {{}}, setAttribute() {{}}, addEventListener() {{}} }}),
              addEventListener: () => {{}},
            }};
            global.window = {{
              HX: {{
                S: {{ session: {{ tracks: [{{ id: 't1', arm: false }}, {{ id: 't2', arm: false }}] }}, ui: {{ view: 'session' }} }},
                cues: {{ available: () => true, tracks: {{}}, slot: () => null }},
              }},
            }};
            {REQUIRE_LAUNCH_ALL}
            const L = window.HX.launch;
            const first = L.syncSlotDecorations({{ full: true }});
            const qsaAfterFirst = qsaCalls;
            const second = L.syncSlotDecorations();
            const qsaAfterSecond = qsaCalls;
            /* Flip 1 track's follow action -> only 1 slot touched, still 0 querySelectorAll */
            window.HX.cues.slot = (tid, n) => (tid === 't2' && n === 5 ? {{ empty: false, followAction: 'next' }} : null);
            const third = L.syncSlotDecorations();
            const qsaAfterThird = qsaCalls;
            console.log(JSON.stringify({{ first, second, third, qsaAfterFirst, qsaAfterSecond, qsaAfterThird }}));
            """
        )
        self.assertTrue(out["first"]["scanned"])
        self.assertFalse(out["second"]["scanned"])
        self.assertEqual(out["second"]["touched"], 0)
        self.assertEqual(out["qsaAfterSecond"], out["qsaAfterFirst"])
        self.assertEqual(out["third"]["touched"], 1)
        self.assertEqual(out["qsaAfterThird"], out["qsaAfterFirst"])

    def test_f14_all_launch_modules_under_600_lines(self):
        for p in LAUNCH_MODULES:
            lines = len(p.read_text(encoding="utf-8").splitlines())
            self.assertLess(lines, 600, f"{p.name} has {lines} lines (limit <600)")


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
                  contains: (c) => set.has(c), add: (c) => set.add(c),
                  remove: (c) => set.delete(c), toggle: (c, on) => (on ? set.add(c) : set.delete(c)),
                }},
                dataset, textContent: text || '',
                getAttribute: (k) => (k in attrMap ? attrMap[k] : null),
                setAttribute: (k, v) => {{ attrMap[k] = String(v); }},
                querySelector: (sel) => sel === 'span' || sel === '.scene-name' ? {{ textContent: text || '' }} : null,
                closest(sel) {{
                  for (const p of sel.split(',').map((s) => s.trim())) {{
                    if (p === '.slot.clip' && set.has('slot') && set.has('clip')) return el;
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
                S: {{ session: {{ tracks: [{{ id: '312', name: 'Guitar 1' }}] }}, ui: {{}} }},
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
            const M = window.HX.midiMap, K = window.HX.keyMap;
            const slotEl = makeEl('div', 'slot clip cell-k', {{ 'data-key': '312:2', 'data-tid': '312' }}, 'Guitar Riff');
            const sceneEl = makeEl('div', 'scene cell-k', {{ 'data-key': 'scene:3' }}, 'Chorus');
            const upEl = makeEl('button', '', {{ id: 'btnSceneUp', 'data-midi-target': 'sceneNav:up', 'data-label': 'Scene Up' }}, '▲');
            const downEl = makeEl('button', '', {{ id: 'btnSceneDown', 'data-midi-target': 'sceneNav:down', 'data-label': 'Scene Down' }}, '▼');
            const stopEl = makeEl('div', 'stoprow cell-k', {{ 'data-key': 'stop:312' }}, '');
            K.setMode(true);
            K.handleDocumentClick({{ target: slotEl, preventDefault() {{}}, stopPropagation() {{}}, stopImmediatePropagation() {{}} }});
            K.handleKeyDown({{ key: 'q', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
            K.handleDocumentClick({{ target: sceneEl, preventDefault() {{}}, stopPropagation() {{}}, stopImmediatePropagation() {{}} }});
            K.handleKeyDown({{ key: 'w', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
            K.handleDocumentClick({{ target: upEl, preventDefault() {{}}, stopPropagation() {{}}, stopImmediatePropagation() {{}} }});
            K.handleKeyDown({{ key: 'u', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
            K.setMode(false);
            K.handleKeyDown({{ key: 'q', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
            K.handleKeyUp({{ key: 'q' }});
            K.handleKeyDown({{ key: 'w', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
            K.handleKeyDown({{ key: 'u', target: {{ tagName: 'BODY' }}, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
            M.setMapMode(true);
            M.handleDocumentClick({{ target: slotEl, preventDefault() {{}}, stopPropagation() {{}}, stopImmediatePropagation() {{}} }});
            M.handleMidiMessage({{ data: [0x90, 60, 100] }});
            M.handleDocumentClick({{ target: downEl, preventDefault() {{}}, stopPropagation() {{}}, stopImmediatePropagation() {{}} }});
            M.handleMidiMessage({{ data: [0x90, 61, 100] }});
            M.setMapMode(false);
            M.handleMidiMessage({{ data: [0x90, 60, 110] }});
            M.handleMidiMessage({{ data: [0x80, 60, 0] }});
            M.handleMidiMessage({{ data: [0x90, 61, 100] }});
            console.log(JSON.stringify({{
              resStop: M.resolveTargetElement(stopEl),
              launchedScenes, selectedScene, events,
            }}));
            """
        )
        self.assertEqual(out["resStop"]["param"], "stopClip")
        self.assertEqual(out["launchedScenes"], [3])
        self.assertEqual(out["events"][0], ["down", "312", 2, "key:q"])
        self.assertEqual(out["events"][1], ["up", "312", 2, "key:q"])
        self.assertEqual(out["events"][2], ["sceneNav", -1, 0])

    def test_r2_13_sva09_mapping_toast_positioned_above_panel(self):
        src = MIDI_MAP_JS.read_text(encoding="utf-8")
        self.assertIn("body.midi-map-mode #toast", src)
        self.assertIn("body.key-map-mode #toast", src)
        self.assertIn("bottom: auto !important", src)
        self.assertIn("top: 86px !important", src)


class TestMergedReviewR4Fixes(unittest.TestCase):
    """Round 4 merged-branch adversarial review fixes (M-01, M-02, M-03, M-06, M-07, M-08, M-10, M-11, M-13)."""

    def test_m01_launch_modes_routes_through_cues_launch_and_stop(self):
        out = _run_node(
            f"""
            const calls = [], hxLaunches = [], hxStops = [], playCalls = [];
            const slotObj = {{ slot: 0, empty: false, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
            const window = {{
              HX: {{
                S: {{ session: {{ id: 'm01-s', tempo: 120, meter: [4, 4] }}, ui: {{ view: 'session' }} }},
                T: {{ playing: false, rec: true }},
                play: (pos, opts) => playCalls.push({{ pos, opts }}),
                launch: async (tid, n) => {{
                  hxLaunches.push([tid, n]);
                  calls.push({{ name: 'cue_launch', args: {{ track_id: tid, slot: n }} }});
                  return {{ ok: true, viaCues: true }};
                }},
                stopTrackClip: async (tid) => {{
                  hxStops.push(tid);
                  calls.push({{ name: 'cue_stop', args: {{ track_id: tid }} }});
                  return {{ ok: true, viaCues: true }};
                }},
                cues: {{
                  available: () => true,
                  rolling: false,
                  tracks: {{ '312': {{ slots: {{ 0: slotObj }} }} }},
                  slot: (tid, n) => (tid === '312' && n === 0 ? slotObj : null),
                  kick: () => {{}},
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_launch', 'cue_stop', 'cue_set_props'].includes(t),
                  call: async (name, args) => {{ calls.push({{ name, args, direct: true }}); return {{ ok: true }}; }},
                }},
                on: () => {{}}, emit: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            require({json.dumps(str(JS / "launch.js"))});
            require({json.dumps(str(JS / "launch_modes.js"))});
            (async () => {{
              const L = window.HX.launch;
              await L.triggerSlotDown('312', 0, {{ source: 'mouse' }});
              await L.setSlotLaunchMode('312', 0, 'gate');
              await L.triggerSlotDown('312', 0, {{ source: 'mouse' }});
              await L.triggerSlotUp('312', 0, {{ source: 'mouse' }});
              await L.setSlotLaunchMode('312', 0, 'toggle');
              slotObj.state = 'running';
              slotObj.launchStyle = 'retrigger';
              await L.triggerSlotDown('312', 0, {{ source: 'mouse' }});
              /* Fallback ensureTransportRolling passes {{ fromSession: true }} */
              await L._internal.ensureTransportRolling();
              console.log(JSON.stringify({{
                hxLaunches,
                hxStops,
                directLaunches: calls.filter((c) => c.direct && c.name === 'cue_launch').length,
                directStops: calls.filter((c) => c.direct && c.name === 'cue_stop').length,
                playCalls,
              }}));
            }})();
            """
        )
        self.assertEqual(out["hxLaunches"], [["312", 0], ["312", 0]])
        self.assertEqual(out["hxStops"], ["312", "312"])
        self.assertEqual(out["directLaunches"], 0)
        self.assertEqual(out["directStops"], 0)
        self.assertTrue(out["playCalls"] and out["playCalls"][0]["opts"].get("fromSession") is True)

    def test_m02_back_to_arrangement_cancels_scene_follow_and_restores_clips(self):
        out = _run_node(
            f"""
            const calls = [], listeners = {{}}, launched = [];
            const slot0 = {{ slot: 0, empty: false, beats: 4, followAction: 'next', followAction2: 'none', jumpTargets: [] }};
            const window = {{
              HX: {{
                S: {{ session: {{ id: 'm02-s', tempo: 120, meter: [4, 4] }}, ui: {{ view: 'session' }} }},
                T: {{ playing: true }},
                pos: () => 0,
                launchScene: (n) => launched.push(n),
                backToArrangement: async () => {{ return {{ ok: true }}; }},
                cues: {{
                  available: () => true,
                  rolling: true,
                  tracks: {{ '312': {{ slots: {{ 0: slot0 }} }} }},
                  slot: (tid, n) => (tid === '312' && n === 0 ? slot0 : null),
                  kick: () => {{}},
                }},
                mcp: {{
                  connected: true,
                  has: (t) => t === 'cue_set_props',
                  call: async (name, args) => {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                }},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            require({json.dumps(str(JS / "launch.js"))});
            require({json.dumps(str(JS / "follow_actions.js"))});
            (async () => {{
              const L = window.HX.launch;
              L.setSceneFollowConfig(0, {{ enabled: true, bars: 1, actionA: 'next', chanceA: 100 }});
              /* Path 1: HX.backToArrangement() cancels activeSceneFollow and restores clip follow */
              L.onSceneLaunched(0, {{ beat: 0 }});
              const activeBeforeBta = !!L.getActiveSceneFollow();
              const faSuppressed = slot0.followAction;
              await window.HX.backToArrangement();
              const activeAfterBta = !!L.getActiveSceneFollow();
              const faAfterBta = slot0.followAction;
              /* Ticking past beat 4 MUST NOT launch scene 1 */
              L.tickSceneFollow(6);
              const launchedAfterBta = launched.slice();
              /* Path 2: 'back-to-arrangement' event alone also cancels & restores */
              L.onSceneLaunched(0, {{ beat: 8 }});
              window.HX.emit('back-to-arrangement', {{}});
              const activeAfterEv = !!L.getActiveSceneFollow();
              const faAfterEv = slot0.followAction;
              console.log(JSON.stringify({{
                activeBeforeBta, faSuppressed, activeAfterBta, faAfterBta,
                launchedAfterBta, activeAfterEv, faAfterEv,
              }}));
            }})();
            """
        )
        self.assertTrue(out["activeBeforeBta"])
        self.assertEqual(out["faSuppressed"], "none")
        self.assertFalse(out["activeAfterBta"])
        self.assertEqual(out["faAfterBta"], "next")
        self.assertEqual(out["launchedAfterBta"], [])
        self.assertFalse(out["activeAfterEv"])
        self.assertEqual(out["faAfterEv"], "next")

    def test_m03_has_follow_playing_tri_and_global_follow_btn_contrast(self):
        out = _run_node(
            f"""
            let styleText = '';
            const window = {{
              HX: {{
                S: {{ session: {{ id: 'm03-s' }}, ui: {{ view: 'session' }} }},
                on: () => {{}}, emit: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: (el) => {{ styleText += el.textContent || ''; }} }},
              getElementById: () => null,
              createElement: () => ({{ id: '', textContent: '' }}),
            }};
            require({json.dumps(str(JS / "launch.js"))});
            require({json.dumps(str(JS / "launch_ui.js"))});
            window.HX.launch._internal.ensureLaunchStyles();
            console.log(JSON.stringify({{ styleText }}));
            """
        )
        css = out["styleText"]
        self.assertNotIn(".slot.clip.has-follow .tri", css)
        self.assertNotIn("border: none !important", css)
        self.assertNotRegex(css, r"#btnGlobalFollow\.on\s*\{[^}]*color:\s*var\(--acc")
        self.assertIn(".scene.has-follow.playing .tri", css)
        self.assertIn("var(--sg-play", css)

    def test_m06_deactivated_clip_blocks_launch_mouse_and_keyboard(self):
        out = _run_node(
            f"""
            const launches = [], toasts = [], docListeners = {{}};
            const slotObj = {{ slot: 0, empty: false, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
            const deactClasses = new Set(['slot', 'clip', 'deactivated']);
            const slotEl = {{
              dataset: {{ key: '312:0' }},
              classList: {{ contains: (c) => deactClasses.has(c) }},
              querySelector: (s) => (s === '.slot-launch' ? launchBtn : null),
              closest: (s) => (s.includes('.slot.clip') ? slotEl : null),
            }};
            const launchBtn = {{
              closest: (s) => (s.includes('.slot-launch') ? launchBtn : s.includes('.slot.clip') ? slotEl : null),
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S: {{ session: {{ id: 'm06-s', tempo: 120, meter: [4, 4] }}, ui: {{ view: 'session' }} }},
                T: {{ playing: false }},
                toast: (msg) => toasts.push(msg),
                launch: async (tid, n) => {{ launches.push([tid, n]); return {{ ok: true }}; }},
                keyboardFocus: () => true,
                cues: {{
                  available: () => true,
                  rolling: false,
                  tracks: {{ '312': {{ slots: {{ 0: slotObj }} }} }},
                  slot: (tid, n) => (tid === '312' && n === 0 ? slotObj : null),
                  kick: () => {{}},
                }},
                mcp: {{ connected: true, has: () => true, call: async () => ({{ ok: true }}) }},
                on: () => {{}}, emit: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              activeElement: slotEl,
              body: {{}},
              documentElement: {{}},
              querySelector: (sel) => (sel.includes('312:0') ? slotEl : null),
              addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
            }};
            require({json.dumps(str(JS / "launch.js"))});
            require({json.dumps(str(JS / "launch_modes.js"))});
            (async () => {{
              const L = window.HX.launch;
              /* 1) Pointerdown on .slot-launch of deactivated clip */
              (docListeners.pointerdown || []).forEach((fn) => fn({{ button: 0, pointerId: 1, target: launchBtn }}));
              /* 2) Enter key on focused deactivated clip */
              L.handleGlobalKeyDown({{ key: 'Enter', target: slotEl, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
              /* 3) Space key on focused deactivated clip */
              L.handleGlobalKeyDown({{ key: ' ', target: slotEl, preventDefault() {{}}, stopImmediatePropagation() {{}} }});
              /* 4) Direct triggerSlotDown with cueIsolated flag even without DOM */
              deactClasses.delete('deactivated');
              slotObj.cueIsolated = true;
              const isoRes = await L.triggerSlotDown('312', 0, {{ source: 'midi:n60' }});
              /* 5) Re-activated clip launches normally */
              slotObj.cueIsolated = false;
              await L.triggerSlotDown('312', 0, {{ source: 'mouse' }});
              console.log(JSON.stringify({{ launches, toasts, isoRes }}));
            }})();
            """
        )
        self.assertEqual(out["launches"], [["312", 0]])
        self.assertTrue(out["isoRes"].get("blocked") is True)
        self.assertGreaterEqual(len(out["toasts"]), 4)
        self.assertTrue(all("deactivated" in t.lower() and "press 0" in t.lower() for t in out["toasts"]))

    def test_m07_select_on_launch_setting_and_launch_modes_honor_off(self):
        from hypnomix.app import daw_audio

        defs = daw_audio._build_default_settings()["record_warp_launch"]
        self.assertIs(defs.get("select_on_launch"), True)
        patched = daw_audio._validate_section_record_warp_launch(defs, {"select_on_launch": False})
        self.assertIs(patched.get("select_on_launch"), False)

        settings_src = (JS / "settings.js").read_text(encoding="utf-8")
        self.assertIn("select_on_launch: true", settings_src)
        self.assertIn("stSelectOnLaunch", settings_src)
        wiki_src = WIKI_18.read_text(encoding="utf-8")
        self.assertIn("Select on Launch", wiki_src)

        out = _run_node(
            f"""
            const selects = [], launches = [], docListeners = {{}};
            let selectOnLaunchPref = false;
            const slotObj = {{ slot: 0, empty: false, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
            const launchBtn = {{
              closest: (s) => (s.includes('.slot-launch') ? launchBtn : s.includes('.slot.clip') ? slotEl : null),
            }};
            const slotEl = {{
              dataset: {{ key: '312:0' }},
              classList: {{ contains: () => false }},
              querySelector: (s) => (s === '.slot-launch' ? launchBtn : null),
              closest: (s) => (s.includes('.slot.clip') ? slotEl : null),
            }};
            const boundListeners = {{}};
            const boundEl = {{
              dataset: {{ key: '312:0' }},
              classList: {{ contains: () => false }},
              addEventListener: (ev, fn) => {{ (boundListeners[ev] = boundListeners[ev] || []).push(fn); }},
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S: {{ session: {{ id: 'm07-s', tempo: 120, meter: [4, 4] }}, ui: {{ view: 'session' }} }},
                T: {{ playing: false }},
                settings: {{ get: (sec, k, fb) => (sec === 'record_warp_launch' && k === 'select_on_launch' ? selectOnLaunchPref : fb) }},
                select: (tid, cid) => selects.push([tid, cid]),
                launch: async (tid, n) => {{ launches.push([tid, n]); return {{ ok: true }}; }},
                cues: {{
                  available: () => true,
                  rolling: false,
                  tracks: {{ '312': {{ slots: {{ 0: slotObj }} }} }},
                  slot: (tid, n) => (tid === '312' && n === 0 ? slotObj : null),
                  kick: () => {{}},
                }},
                mcp: {{ connected: true, has: () => true, call: async () => ({{ ok: true }}) }},
                on: () => {{}}, emit: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              querySelector: () => null,
              addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
            }};
            require({json.dumps(str(JS / "launch.js"))});
            require({json.dumps(str(JS / "launch_modes.js"))});
            (async () => {{
              const L = window.HX.launch;
              L.bindSlotPointerEvents(boundEl, '312', 0);
              /* With Select on Launch = OFF: neither delegated nor direct pointerdown calls HX.select */
              (docListeners.pointerdown || []).forEach((fn) => fn({{ button: 0, pointerId: 1, target: launchBtn }}));
              (boundListeners.pointerdown || []).forEach((fn) => fn({{ button: 0, pointerId: 2, target: boundEl }}));
              const selectsWhileOff = selects.slice();
              /* With Select on Launch = ON: calls HX.select */
              selectOnLaunchPref = true;
              (docListeners.pointerdown || []).forEach((fn) => fn({{ button: 0, pointerId: 3, target: launchBtn }}));
              await new Promise((r) => setTimeout(r, 15));
              console.log(JSON.stringify({{ selectsWhileOff, selectsAfterOn: selects, launches }}));
            }})();
            """
        )
        self.assertEqual(out["selectsWhileOff"], [])
        self.assertEqual(out["selectsAfterOn"], [["312", "cue:312:0"]])
        self.assertEqual(len(out["launches"]), 3)

    def test_m08_scene_follow_applies_header_once_and_emits_via_follow(self):
        out = _run_node(
            f"""
            const headerCalls = [], sceneEvents = [], launchCalls = [], listeners = {{}};
            const sceneNames = {{ 0: 'Intro 120 BPM', 1: 'Drop 138 BPM 3/4' }};
            const window = {{
              HX: {{
                S: {{ session: {{ id: 'm08-s', tempo: 120, meter: [4, 4] }}, ui: {{ view: 'session' }} }},
                T: {{ playing: true }},
                pos: () => 0,
                getSceneName: (idx) => sceneNames[idx] || '',
                applySceneHeader: (name) => headerCalls.push(name),
                launchScene: (n) => launchCalls.push(n),
                cues: {{ available: () => false }},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{
                  if (ev === 'scene-launched') sceneEvents.push(p);
                  (listeners[ev] || []).forEach((fn) => fn(p));
                }},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            require({json.dumps(str(JS / "launch.js"))});
            require({json.dumps(str(JS / "follow_actions.js"))});
            /* Simulate clips.js mountSession wrapper sitting outside follow_actions.js */
            const prevLaunch = window.HX.launchScene;
            const clipsWrapped = function (n, opts) {{
              const nm = window.HX.getSceneName(n);
              if (nm) window.HX.applySceneHeader(nm);
              const r = prevLaunch.apply(this, arguments);
              window.HX.emit('scene-launched', {{ scene: n, viaFollow: Boolean(opts && opts.viaFollow) }});
              return r;
            }};
            clipsWrapped._sessionLaunchWrapped = true;
            window.HX.launchScene = clipsWrapped;

            const L = window.HX.launch;
            L.setSceneFollowConfig(0, {{ enabled: true, bars: 1, actionA: 'next', chanceA: 100 }});
            window.HX.launchScene(0);
            headerCalls.length = 0;
            sceneEvents.length = 0;
            L.tickSceneFollow(4);
            console.log(JSON.stringify({{ headerCalls, sceneEvents }}));
            """
        )
        self.assertEqual(out["headerCalls"], ["Drop 138 BPM 3/4"])
        self.assertEqual(len(out["sceneEvents"]), 1)
        self.assertEqual(out["sceneEvents"][0]["scene"], 1)
        self.assertIs(out["sceneEvents"][0]["viaFollow"], True)

    def test_m10_drag_during_scene_follow_and_scene_reorder_remap(self):
        out = _run_node(
            f"""
            const calls = [], listeners = {{}};
            const slots = {{
              0: {{ slot: 0, empty: false, beats: 4, regionId: 'r1', followAction: 'jump', jumpTargets: [3], followAction2: 'none' }},
              2: null,
            }};
            const window = {{
              HX: {{
                S: {{ session: {{ id: 'm10-s', tempo: 120, meter: [4, 4] }}, ui: {{ view: 'session' }} }},
                T: {{ playing: true }},
                pos: () => 0,
                launchScene: () => {{}},
                backToArrangement: async () => ({{ ok: true }}),
                moveOrCopySlot: async (srcTid, srcRow, dstTid, dstRow, copy) => {{
                  const s = slots[srcRow];
                  slots[dstRow] = Object.assign({{}}, s, {{ slot: dstRow }});
                  if (!copy) slots[srcRow] = null;
                  return true;
                }},
                reorderScene: async (f, t) => true,
                cues: {{
                  available: () => true,
                  rolling: true,
                  tracks: {{ '312': {{ slots }} }},
                  slot: (tid, n) => (tid === '312' ? slots[n] || null : null),
                  kick: () => {{}},
                }},
                mcp: {{
                  connected: true,
                  has: (t) => t === 'cue_set_props',
                  call: async (name, args) => {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                }},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            require({json.dumps(str(JS / "launch.js"))});
            require({json.dumps(str(JS / "launch_modes.js"))});
            require({json.dumps(str(JS / "follow_actions.js"))});
            (async () => {{
              const L = window.HX.launch;
              L.setSlotQuantize('312', 0, 'eighth');
              L.setSceneFollowConfig(0, {{ enabled: true, bars: 2, actionA: 'jump', jumpTargetsA: [2], chanceA: 100 }});
              L.setSceneFollowConfig(2, {{ enabled: true, bars: 4, actionA: 'stop', chanceA: 100 }});
              /* Start Scene Follow on row 0 -> suppresses 312:0 */
              L.onSceneLaunched(0, {{ beat: 0 }});
              const suppressedFa = slots[0].followAction;
              /* 1) Drag clip 312:0 -> 312:2 during active Scene Follow */
              await window.HX.moveOrCopySlot('312', 0, '312', 2, false);
              const dstFaAfterMove = slots[2] && slots[2].followAction;
              const callsBeforeCancel = calls.length;
              /* Cancel Scene Follow: MUST NOT write restore back to emptied slot 0 */
              await window.HX.backToArrangement();
              const restoresToEmptySrc = calls.slice(callsBeforeCancel).filter((c) => c.args && c.args.slot === 0);
              /* 2) Start Scene Follow on row 0 again, then reorder scene 0 -> 2 */
              L.onSceneLaunched(0, {{ beat: 0 }});
              await window.HX.reorderScene(0, 2);
              const activeAfterReorder = L.getActiveSceneFollow();
              const cfgAt2 = L.getSceneFollowConfig(2);
              const cfgAt1 = L.getSceneFollowConfig(1);
              const qAt1 = L.getSlotQuantize('312', 1); /* clip moved to row 2 earlier, then row 2 shifted -> row 1 */
              console.log(JSON.stringify({{
                suppressedFa, dstFaAfterMove, restoresToEmptySrc,
                activeSceneIdxAfterReorder: activeAfterReorder && activeAfterReorder.sceneIdx,
                cfgAt2, cfgAt1, qAt1,
              }}));
            }})();
            """
        )
        self.assertEqual(out["suppressedFa"], "none")
        self.assertEqual(out["dstFaAfterMove"], "jump")
        self.assertEqual(out["restoresToEmptySrc"], [])
        self.assertEqual(out["activeSceneIdxAfterReorder"], 2)
        self.assertEqual(out["cfgAt2"]["actionA"], "jump")
        self.assertEqual(out["cfgAt2"]["jumpTargetsA"], [1])
        self.assertEqual(out["cfgAt1"]["actionA"], "stop")
        self.assertEqual(out["qAt1"], "eighth")

    def test_m11_launch_side_selected_scene_sync_and_no_overwrite(self):
        modes_src = (JS / "launch_modes.js").read_text(encoding="utf-8")
        self.assertNotIn("let selectedScene", modes_src)
        out = _run_node(
            f"""
            const emittedSel = [], setCalls = [], listeners = {{}}, docListeners = {{}};
            let gridSelectedScene = 1, selectNextOn = true, selectOnLaunchPref = true;
            const slotObj = {{ slot: 2, empty: false, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
            const launchBtn = {{
              closest: (s) => (s.includes('.slot-launch') ? launchBtn : s.includes('.slot.clip') ? slotEl : null),
            }};
            const slotEl = {{
              dataset: {{ key: '312:2' }},
              classList: {{ contains: () => false }},
              querySelector: (s) => (s === '.slot-launch' ? launchBtn : null),
              closest: (s) => (s.includes('.slot.clip') ? slotEl : null),
            }};
            const mkSceneEl = (idx) => {{
              const cls = new Set(['scene']);
              return {{
                dataset: {{ key: 'scene:' + idx }},
                classList: {{ toggle: (c, f) => (f ? cls.add(c) : cls.delete(c)), contains: (c) => cls.has(c) }},
                querySelector: () => ({{}}),
              }};
            }};
            const sc0 = mkSceneEl(0), sc1 = mkSceneEl(1), sc2 = mkSceneEl(2);
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S: {{ session: {{ id: 'm11-s', tempo: 120, meter: [4, 4] }}, ui: {{ view: 'session' }} }},
                T: {{ playing: true }},
                pos: () => 0,
                settings: {{ get: (sec, k, fb) => (sec === 'record_warp_launch' && k === 'select_on_launch' ? selectOnLaunchPref : fb) }},
                getSelectNextSceneOnLaunch: () => selectNextOn,
                getSelectedScene: () => gridSelectedScene,
                select: () => {{}},
                launch: async () => ({{ ok: true }}),
                launchScene: () => {{}},
                cues: {{
                  available: () => true,
                  rolling: true,
                  tracks: {{ '312': {{ slots: {{ 2: slotObj }} }} }},
                  slot: (tid, n) => (tid === '312' && n === 2 ? slotObj : null),
                  kick: () => {{}},
                }},
                mcp: {{ connected: true, has: () => true, call: async () => ({{ ok: true }}) }},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{
                  if (ev === 'selected-scene') {{ emittedSel.push(p); gridSelectedScene = p; }}
                  (listeners[ev] || []).forEach((fn) => fn(p));
                }},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            const viewEl = {{ querySelectorAll: (sel) => (sel.includes('.scene') ? [sc0, sc1, sc2] : []) }};
            global.document = {{
              getElementById: (id) => (id === 'viewSession' ? viewEl : null),
              querySelector: () => null,
              querySelectorAll: (sel) => viewEl.querySelectorAll(sel),
              addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
            }};
            require({json.dumps(str(JS / "launch.js"))});
            require({json.dumps(str(JS / "launch_ui.js"))});
            require({json.dumps(str(JS / "launch_modes.js"))});
            require({json.dumps(str(JS / "follow_actions.js"))});
            const L = window.HX.launch;
            L.setSelectedScene = (idx) => {{ setCalls.push(idx); window.HX.emit('selected-scene', idx); return idx; }};
            /* 1) onSceneLaunched(0) with Select Next Scene ON + !viaFollow MUST NOT clobber gridSelectedScene (1) back to 0 */
            L.onSceneLaunched(0, {{ beat: 0 }});
            const afterManualLaunch = {{ gridSelectedScene, setCalls: setCalls.slice() }};
            /* 2) onSceneLaunched(2, {{ viaFollow: true }}) DOES update selected scene to 2 */
            L.onSceneLaunched(2, {{ beat: 4, viaFollow: true }});
            const afterFollowLaunch = {{ gridSelectedScene, setCalls: setCalls.slice() }};
            /* 3) launch_modes.js pointerdown with Select on Launch ON emits 'selected-scene' */
            emittedSel.length = 0;
            gridSelectedScene = 0;
            (docListeners.pointerdown || []).forEach((fn) => fn({{ button: 0, pointerId: 1, target: launchBtn }}));
            const emittedOnSelect = emittedSel.slice();
            /* 4) launch_ui syncSlotDecorations highlights ONLY the unified HX.getSelectedScene() row */
            L.syncSlotDecorations({{ full: true }});
            const uiSel = [sc0.classList.contains('sel-scene'), sc1.classList.contains('sel-scene'), sc2.classList.contains('sel-scene')];
            /* 5) With Select on Launch OFF, launch_modes.js does NOT emit 'selected-scene' */
            emittedSel.length = 0;
            selectOnLaunchPref = false;
            (docListeners.pointerdown || []).forEach((fn) => fn({{ button: 0, pointerId: 2, target: launchBtn }}));
            console.log(JSON.stringify({{ afterManualLaunch, afterFollowLaunch, emittedOnSelect, uiSel, emittedWhenOff: emittedSel }}));
            """
        )
        self.assertEqual(out["afterManualLaunch"]["gridSelectedScene"], 1)
        self.assertEqual(out["afterManualLaunch"]["setCalls"], [])
        self.assertEqual(out["afterFollowLaunch"]["gridSelectedScene"], 2)
        self.assertEqual(out["emittedOnSelect"], [2])
        self.assertEqual(out["uiSel"], [False, False, True])
        self.assertEqual(out["emittedWhenOff"], [])

    def test_m13_injected_scene_fa_and_cue_rec_buttons_have_tabindex_minus_one(self):
        out = _run_node(
            f"""
            const created = [];
            const mkBtn = () => {{
              const attrs = {{}};
              const el = {{
                type: '', className: '', tabIndex: 0, dataset: {{}}, textContent: '',
                classList: {{ toggle: () => {{}} }},
                setAttribute: (k, v) => {{ attrs[k] = String(v); }},
                getAttribute: (k) => attrs[k] || null,
                addEventListener: () => {{}},
              }};
              created.push(el);
              return el;
            }};
            const emptySlot = {{
              dataset: {{ key: '312:0' }},
              classList: {{ toggle: () => {{}} }},
              querySelector: () => null,
              appendChild: () => {{}},
            }};
            const sceneCell = {{
              dataset: {{ key: 'scene:0' }},
              classList: {{ toggle: () => {{}} }},
              querySelector: () => null,
              appendChild: () => {{}},
            }};
            const viewEl = {{
              querySelectorAll: (sel) => {{
                if (sel.includes('.slot.empty')) return [emptySlot];
                if (sel.includes('.scene')) return [sceneCell];
                return [];
              }},
            }};
            const window = {{
              HX: {{
                S: {{ session: {{ id: 'm13-s', tracks: [{{ id: '312', arm: true }}] }}, ui: {{ view: 'session' }} }},
                track: (id) => (id === '312' ? {{ id: '312', rec: true }} : null),
                on: () => {{}}, emit: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              getElementById: (id) => (id === 'viewSession' ? viewEl : null),
              createElement: (tag) => (tag === 'button' ? mkBtn() : {{ id: '', textContent: '' }}),
            }};
            require({json.dumps(str(JS / "launch.js"))});
            require({json.dumps(str(JS / "launch_ui.js"))});
            window.HX.launch.syncSlotDecorations({{ full: true }});
            console.log(JSON.stringify(created.map((b) => ({{
              cls: b.className,
              tabIndex: b.tabIndex,
              attr: b.getAttribute('tabindex'),
            }}))));
            """
        )
        by_cls = {item["cls"]: item for item in out}
        self.assertIn("scene-fa-btn", by_cls)
        self.assertIn("cue-rec-btn", by_cls)
        self.assertEqual(by_cls["scene-fa-btn"]["tabIndex"], -1)
        self.assertEqual(by_cls["scene-fa-btn"]["attr"], "-1")
        self.assertEqual(by_cls["cue-rec-btn"]["tabIndex"], -1)
        self.assertEqual(by_cls["cue-rec-btn"]["attr"], "-1")


class TestRound5Fixes(unittest.TestCase):
    """Round 5 fixes for R4-2, R4-3, and R4-5 from neon-review-sv-merged-r2-report.md."""

    def test_r4_2_single_selected_scene_source_of_truth_index_html_order(self):
        out = _run_node(
            f"""
            const listeners = {{}}, docListeners = {{}};
            const mkEl = (tag, cls, attrs) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}};
              const kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(),
                dataset: ds,
                children: kids,
                kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }},
                tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{
                  if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v);
                  if (k === 'tabindex') el.tabIndex = Number(v);
                }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}},
                removeEventListener: () => {{}},
                querySelector: (sel) => {{
                  const all = el.querySelectorAll(sel);
                  return all.length ? all[0] : null;
                }},
                querySelectorAll: (sel) => {{
                  const want = sel.includes('.scene') ? 'scene'
                    : sel.includes('.slot-launch') ? 'slot-launch'
                    : sel.includes('.scene-fa-btn') ? 'scene-fa-btn'
                    : sel.includes('.slot.clip') ? 'clip'
                    : sel.includes('.slot.empty') ? 'empty'
                    : null;
                  if (!want) return [];
                  const res = [];
                  const walk = (node) => {{
                    for (const ch of (node.children || [])) {{
                      if (ch.classList && ch.classList.contains(want)) res.push(ch);
                      walk(ch);
                    }}
                  }};
                  walk(el);
                  return res;
                }},
                closest: (sel) => {{
                  let cur = el;
                  while (cur) {{
                    if (sel.includes('.slot-launch') && cur.classList && cur.classList.contains('slot-launch')) return cur;
                    if (sel.includes('.slot.clip') && cur.classList && cur.classList.contains('slot') && cur.classList.contains('clip')) return cur;
                    cur = cur.parentNode || null;
                  }}
                  return null;
                }},
                contains: () => false,
                focus: () => {{}},
              }};
              for (const [k, v] of Object.entries(attrs || {{}})) el.setAttribute(k, v);
              return el;
            }};
            const viewEl = mkEl('div', '', {{ id: 'viewSession' }});
            const gridEl = mkEl('div', 'sg', {{ id: 'sesGrid' }});
            const stripEl = mkEl('div', '', {{ id: 'sesStrip' }});
            const qbarWrap = mkEl('div', '', {{ id: 'sesBar' }});
            viewEl.append(gridEl, stripEl, qbarWrap);
            const prefsStore = {{}};
            const S = {{
              session: {{
                id: 'r4-2-s', tempo: 120, meter: [4, 4],
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [{{ id: '312', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              }},
              scenes: [
                {{ name: 'Scene 1', slots: [{{ id: 'c0', name: 'A', len: 4 }}] }},
                {{ name: 'Scene 2', slots: [{{ id: 'c1', name: 'B', len: 4 }}] }},
                {{ name: 'Scene 3', slots: [{{ id: 'c2', name: 'C', len: 4 }}] }},
                {{ name: 'Scene 4', slots: [{{ id: 'c3', name: 'D', len: 4 }}] }},
              ],
              launched: {{}},
              ui: {{ view: 'session', selectedTrackId: '312', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const tag = parts[0] || 'div';
              const cls = parts.slice(1).join(' ');
              const el = mkEl(tag, cls, {{}});
              if (attrs && typeof attrs === 'object') {{
                for (const [k, v] of Object.entries(attrs)) {{
                  if (k === 'className' || k === 'class') String(v).split(/\\s+/).filter(Boolean).forEach((c) => el.classList.add(c));
                  else if (k === 'dataset' && v && typeof v === 'object') Object.assign(el.dataset, v);
                  else if (k.startsWith('data-') || k === 'id' || k === 'tabindex' || k === 'role') el.setAttribute(k, v);
                }}
              }}
              const flat = (arr) => arr.forEach((c) => {{
                if (Array.isArray(c)) flat(c);
                else if (c && typeof c === 'object') el.appendChild(c);
              }});
              flat(children);
              return el;
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: false }},
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (k, d) => (k in prefsStore ? prefsStore[k] : d), set: (k, v) => {{ prefsStore[k] = v; }} }},
                cues: {{ available: () => false, tracks: {{}}, slot: () => null, kick: () => {{}} }},
                mcp: {{ connected: false, has: () => false }},
                select: (tid, cid) => {{ S.ui.selectedTrackId = tid; S.ui.clipId = cid; }},
                launch: () => {{}},
                launchScene: () => {{}},
                stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}},
                bindDrag: () => {{}},
                meterDb: () => -60,
                isTrackSelected: (id) => S.ui.selectedTrackId === id,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', '', {{}}),
              documentElement: mkEl('html', '', {{}}),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null,
              querySelectorAll: (sel) => viewEl.querySelectorAll(sel),
              createElement: (tag) => mkEl(tag, '', {{}}),
              addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
            }};
            /* Exact index.html load order: launch* BEFORE clips.js */
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            const L = window.HX.launch;
            L.syncSlotDecorations({{ full: true }});
            const snap = () => {{
              const scenes = viewEl.querySelectorAll('.scene');
              return {{
                gridSel: window.HX.getSelectedScene(),
                launchSel: L.getSelectedScene(),
                domSel: scenes.filter((s) => s.classList.contains('sel')).map((s) => s.dataset.key),
                domSelScene: scenes.filter((s) => s.classList.contains('sel-scene')).map((s) => s.dataset.key),
              }};
            }};
            L.moveSelectedScene(1);
            const afterDown1 = snap();
            L.moveSelectedScene(1);
            const afterDown2 = snap();
            L.moveSelectedScene(-1);
            const afterUp1 = snap();
            /* Click .slot-launch on row 2 */
            const slot2 = viewEl.querySelectorAll('.slot.clip').find((s) => s.dataset.key === '312:2');
            const launchBtn2 = slot2.querySelector('.slot-launch');
            (docListeners.pointerdown || []).forEach((fn) => fn({{ button: 0, pointerId: 1, target: launchBtn2 }}));
            const afterSlotLaunch2 = snap();
            /* Scene Down right after .slot-launch on row 2 MUST advance to row 3 */
            L.moveSelectedScene(1);
            const afterDownFromSlot2 = snap();
            /* Grid selectSceneRow(0) updates both */
            window.HX.selectSceneRow(0);
            const afterGridSelect0 = snap();
            console.log(JSON.stringify({{
              afterDown1, afterDown2, afterUp1, afterSlotLaunch2, afterDownFromSlot2, afterGridSelect0,
            }}));
            """
        )
        for label, expected in [
            ("afterDown1", 1),
            ("afterDown2", 2),
            ("afterUp1", 1),
            ("afterSlotLaunch2", 2),
            ("afterDownFromSlot2", 3),
            ("afterGridSelect0", 0),
        ]:
            s = out[label]
            self.assertEqual(s["gridSel"], expected, f"{label} gridSel")
            self.assertEqual(s["launchSel"], expected, f"{label} launchSel")
            self.assertEqual(s["domSel"], [f"scene:{expected}"], f"{label} domSel")
            self.assertEqual(s["domSelScene"], [f"scene:{expected}"], f"{label} domSelScene")

    def test_r4_3_dom_drag_multiselect_and_dup_move_per_slot_props(self):
        out = _run_node(
            f"""
            const listeners = {{}}, calls = [];
            let lastCtxMenu = null;
            const mkEl = (tag, cls, attrs) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [], evs = {{}};
              const el = {{
                tagName: String(tag || 'div').toUpperCase(),
                dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }},
                tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: (ev, fn) => {{ (evs[ev] = evs[ev] || []).push(fn); }},
                removeEventListener: () => {{}},
                dispatch: async (ev, eObj) => {{
                  for (const fn of (evs[ev] || [])) await fn(eObj);
                }},
                querySelector: (sel) => {{ const all = el.querySelectorAll(sel); return all.length ? all[0] : null; }},
                querySelectorAll: (sel) => {{
                  const want = sel.includes('.slot.empty') ? 'empty' : sel.includes('.slot.clip') ? 'clip' : sel.includes('.slot') ? 'slot' : null;
                  if (!want) return [];
                  const res = [];
                  const walk = (n) => {{ for (const ch of (n.children || [])) {{ if (ch.classList && ch.classList.contains(want)) res.push(ch); walk(ch); }} }};
                  walk(el);
                  return res;
                }},
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              for (const [k, v] of Object.entries(attrs || {{}})) el.setAttribute(k, v);
              return el;
            }};
            const viewEl = mkEl('div', '', {{ id: 'viewSession' }});
            const gridEl = mkEl('div', 'sg', {{ id: 'sesGrid' }});
            const stripEl = mkEl('div', '', {{ id: 'sesStrip' }});
            const qbarWrap = mkEl('div', '', {{ id: 'sesBar' }});
            viewEl.append(gridEl, stripEl, qbarWrap);
            const slots = {{
              0: {{ slot: 0, empty: false, name: 'LoopA', regionId: 'r0', beats: 4, quantize: 'eighth', launchStyle: 'gate', followAction: 'again', followAction2: 'none' }},
              1: {{ slot: 1, empty: false, name: 'LoopB', regionId: 'r1', beats: 4, quantize: 'sixteenth', launchStyle: 'toggle', followAction: 'next', followAction2: 'none' }},
            }};
            const S = {{
              session: {{
                id: 'r4-3-s', tempo: 120, meter: [4, 4],
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [{{ id: '312', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              }},
              scenes: [], launched: {{}}, history: [], future: [], ui: {{ view: 'session', selectedTrackId: '312', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '), {{}});
              if (attrs && typeof attrs === 'object') {{
                for (const [k, v] of Object.entries(attrs)) {{
                  if (k === 'className' || k === 'class') String(v).split(/\\s+/).filter(Boolean).forEach((c) => el.classList.add(c));
                  else if (k === 'dataset' && v) Object.assign(el.dataset, v);
                  else if (k.startsWith('data-') || k === 'id' || k === 'tabindex' || k === 'role') el.setAttribute(k, v);
                }}
              }}
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: false }},
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8,
                  columns: () => S.session.tracks,
                  tracks: {{ '312': {{ trackId: '312', playingSlot: -1, slots }} }},
                  slot: (tid, n) => (tid === '312' ? slots[n] || null : null),
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (src && src.clear) {{ delete slots[n]; return {{ ok: true }}; }}
                  slots[n] = Object.assign({{ slot: n, empty: false, name: 'Moved', regionId: src.regionId || 'r', beats: 4 }}, src.props || {{}});
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name, args) => {{ calls.push({{ name, args }}); return {{ ok: true }}; }},
                }},
                openContextMenu: (x, y, items) => {{ lastCtxMenu = items; }},
                select: (tid, cid) => {{ S.ui.selectedTrackId = tid; S.ui.clipId = cid; }},
                launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: (id) => S.ui.selectedTrackId === id,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', '', {{}}), documentElement: mkEl('html', '', {{}}),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: (sel) => viewEl.querySelectorAll(sel),
              createElement: (tag) => mkEl(tag, '', {{}}), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            window.HX.emit('session');
            (async () => {{
              const L = window.HX.launch;
              await L.setSlotQuantize('312', 0, 'eighth');
              await L.setSlotLaunchMode('312', 0, 'gate');
              await L.setSlotLegato('312', 0, true);
              await L.setSlotQuantize('312', 1, 'sixteenth');
              await L.setSlotLaunchMode('312', 1, 'toggle');
              /* 1) DOM single-slot drag 312:0 -> 312:4 */
              const target4 = viewEl.querySelectorAll('.slot').find((s) => s.dataset.key === '312:4');
              await target4.dispatch('drop', {{
                altKey: false, preventDefault() {{}},
                dataTransfer: {{ getData: (t) => (t === 'application/x-hx-cue-slot' ? JSON.stringify({{ trackId: '312', slot: 0, kind: 'audio', items: [{{ trackId: '312', slot: 0, kind: 'audio' }}] }}) : '') }},
              }});
              const afterSingleDrop = {{
                src0: [L.getSlotQuantize('312', 0), L.getSlotLaunchMode('312', 0), L.getSlotLegato('312', 0)],
                dst4: [L.getSlotQuantize('312', 4), L.getSlotLaunchMode('312', 4), L.getSlotLegato('312', 4)],
              }};
              /* 2) Duplicate to Next Scene via context menu on 312:4 -> 312:5 */
              const slot4El = viewEl.querySelectorAll('.slot.clip').find((s) => s.dataset.key === '312:4');
              await slot4El.dispatch('contextmenu', {{ clientX: 0, clientY: 0, preventDefault() {{}} }});
              const dupItem = (lastCtxMenu || []).find((it) => it && it.label === 'Duplicate to Next Scene');
              if (dupItem) await dupItem.run();
              const afterDup = {{
                src4: [L.getSlotQuantize('312', 4), L.getSlotLaunchMode('312', 4), L.getSlotLegato('312', 4)],
                dst5: [L.getSlotQuantize('312', 5), L.getSlotLaunchMode('312', 5), L.getSlotLegato('312', 5)],
              }};
              /* 3) Multi-select DOM drag [312:4, 312:1] -> anchor 4 to row 5 (4->5, 1->2) */
              await L.setSlotQuantize('312', 5, 'bar');
              await L.setSlotLaunchMode('312', 5, 'repeat');
              const target2 = viewEl.querySelectorAll('.slot').find((s) => s.dataset.key === '312:2');
              await target2.dispatch('drop', {{
                altKey: false, preventDefault() {{}},
                dataTransfer: {{ getData: (t) => (t === 'application/x-hx-cue-slot' ? JSON.stringify({{
                  trackId: '312', slot: 1, kind: 'audio',
                  items: [{{ trackId: '312', slot: 1, kind: 'audio' }}, {{ trackId: '312', slot: 4, kind: 'audio' }}],
                }}) : '') }},
              }});
              const afterMultiDrop = {{
                src1: [L.getSlotQuantize('312', 1), L.getSlotLaunchMode('312', 1)],
                src4: [L.getSlotQuantize('312', 4), L.getSlotLaunchMode('312', 4), L.getSlotLegato('312', 4)],
                dst2: [L.getSlotQuantize('312', 2), L.getSlotLaunchMode('312', 2)],
                dst5: [L.getSlotQuantize('312', 5), L.getSlotLaunchMode('312', 5), L.getSlotLegato('312', 5)],
              }};
              console.log(JSON.stringify({{ afterSingleDrop, afterDup, afterMultiDrop }}));
            }})();
            """
        )
        self.assertEqual(out["afterSingleDrop"]["src0"], ["global", "trigger", False])
        self.assertEqual(out["afterSingleDrop"]["dst4"], ["eighth", "gate", True])
        self.assertEqual(out["afterDup"]["src4"], ["eighth", "gate", True])
        self.assertEqual(out["afterDup"]["dst5"], ["eighth", "gate", True])
        self.assertEqual(out["afterMultiDrop"]["src1"], ["global", "trigger"])
        self.assertEqual(out["afterMultiDrop"]["src4"], ["global", "trigger", False])
        self.assertEqual(out["afterMultiDrop"]["dst2"], ["sixteenth", "toggle"])
        self.assertEqual(out["afterMultiDrop"]["dst5"], ["eighth", "gate", True])

    def test_r4_5_drag_undo_real_follow_and_scene_ops_remap_follow(self):
        out = _run_node(
            f"""
            const listeners = {{}}, undoStack = [];
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(),
                dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }},
                tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const slots = {{
              0: {{ slot: 0, empty: false, name: 'LoopA', regionId: 'r0', beats: 4, quantize: 'bar', launchStyle: 'retrigger', followAction: 'again', followAction2: 'none', state: 'stopped' }},
              1: {{ slot: 1, empty: false, name: 'LoopB', regionId: 'r1', beats: 4, quantize: 'bar', launchStyle: 'retrigger', followAction: 'none', followAction2: 'none', state: 'running' }},
            }};
            const S = {{
              session: {{
                id: 'r4-5-s', tempo: 120, meter: [4, 4],
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [{{ id: '312', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              }},
              scenes: [], launched: {{}}, history: [], future: [], ui: {{ view: 'session', selectedTrackId: '312', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: true }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: true, rows: 8,
                  columns: () => S.session.tracks,
                  tracks: {{ '312': {{ trackId: '312', playingSlot: 1, slots }} }},
                  slot: (tid, n) => (tid === '312' ? slots[n] || null : null),
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (src && src.clear) {{ delete slots[n]; return {{ ok: true }}; }}
                  const p = src.props || {{}};
                  slots[n] = Object.assign({{
                    slot: n, empty: false, name: p.name || 'Clip', regionId: src.regionId || 'r', beats: 4,
                    followAction: p.follow_action || 'none', followAction2: p.follow_action2 || 'none',
                  }}, p);
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async () => ({{ ok: true }}),
                }},
                pushCustomUndo: (label, undo, redo) => undoStack.push({{ label, undo, redo }}),
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              const L = window.HX.launch;
              /* R4-5a: Undo of mid-Scene-Follow move restores REAL followAction ('again'), NOT 'none' */
              L.setSceneFollowConfig(0, {{ enabled: true, bars: 2, actionA: 'next', chanceA: 100 }});
              L.onSceneLaunched(0, {{ beat: 0 }});
              const suppressedFa = slots[0].followAction;
              await window.HX.moveOrCopySlot('312', 0, '312', 5, false);
              await window.HX.backToArrangement();
              const moveUndo = S.history[S.history.length - 1];
              await moveUndo.undo();
              const undoRestoredFa = slots[0] && slots[0].followAction;
              /* R4-5b: insertScene, duplicateScene, captureAndInsertScene, deleteScene remap sceneFollowActions & activeSceneFollow */
              L.setSceneFollowConfig(0, {{ enabled: false }});
              L.setSceneFollowConfig(1, {{ enabled: true, bars: 3, actionA: 'jump', jumpTargetsA: [4], chanceA: 100 }});
              L.onSceneLaunched(1, {{ beat: 0 }});
              /* 1) insertScene(0) inserts empty row at 1, shifts row 1 -> 2 */
              await window.HX.insertScene(0);
              const afterInsert = {{
                row1: L.getSceneFollowConfig(1).enabled,
                row2: L.getSceneFollowConfig(2).enabled,
                row2Jump: L.getSceneFollowConfig(2).jumpTargetsA,
                activeIdx: L.getActiveSceneFollow() && L.getActiveSceneFollow().sceneIdx,
              }};
              /* 2) duplicateScene(2) duplicates row 2 -> 3 */
              await window.HX.duplicateScene(2);
              const afterDup = {{
                row2: L.getSceneFollowConfig(2).enabled,
                row3: L.getSceneFollowConfig(3).enabled,
                activeIdx: L.getActiveSceneFollow() && L.getActiveSceneFollow().sceneIdx,
              }};
              /* 3) captureAndInsertScene(0) inserts captured row at 1, shifting 2->3 and 3->4 */
              slots[2] = {{ slot: 2, empty: false, name: 'Live', regionId: 'r2', beats: 4, state: 'running', followAction: 'none' }};
              window.HX.cues.tracks['312'].playingSlot = 2;
              await window.HX.captureAndInsertScene(0);
              const afterCapture = {{
                row1: L.getSceneFollowConfig(1).enabled,
                row3: L.getSceneFollowConfig(3).enabled,
                row4: L.getSceneFollowConfig(4).enabled,
              }};
              /* 4) deleteScene(1) shifts 3->2 and 4->3; deleting activeSceneFollow row cancels it */
              L.onSceneLaunched(3, {{ beat: 0 }});
              await window.HX.deleteScene(1);
              const activeAfterShiftDel = L.getActiveSceneFollow() && L.getActiveSceneFollow().sceneIdx;
              const afterDelete = {{
                row2: L.getSceneFollowConfig(2).enabled,
                row3: L.getSceneFollowConfig(3).enabled,
                activeAfterShiftDel,
              }};
              await window.HX.deleteScene(2);
              const activeAfterDeletingActiveRow = L.getActiveSceneFollow();
              console.log(JSON.stringify({{
                suppressedFa, undoRestoredFa, afterInsert, afterDup, afterCapture, afterDelete, activeAfterDeletingActiveRow,
              }}));
            }})();
            """
        )
        self.assertEqual(out["suppressedFa"], "none")
        self.assertEqual(out["undoRestoredFa"], "again")
        self.assertEqual(out["afterInsert"], {"row1": False, "row2": True, "row2Jump": [5], "activeIdx": 2})
        self.assertEqual(out["afterDup"], {"row2": True, "row3": True, "activeIdx": 2})
        self.assertEqual(out["afterCapture"], {"row1": False, "row3": True, "row4": True})
        self.assertEqual(out["afterDelete"], {"row2": True, "row3": True, "activeAfterShiftDel": 2})
        self.assertIsNone(out["activeAfterDeletingActiveRow"])


class TestRound6Fixes(unittest.TestCase):
    """Round 6 fixes for R5-1, R5-2, R5-3, and R5-4 from neon-review-sv-merged-r3-report.md."""

    def test_r5_1_toggle_none_quant_stops_immediately_and_records_single_region(self):
        out = _run_node(
            f"""
            const calls = [], listeners = {{}}, addedRegions = [];
            let curBeatPos = 0;
            const slotObj = {{
              slot: 0, empty: false, name: 'ToggleClip', regionId: 'r0',
              quantize: 'none', launchStyle: 'toggle', state: 'stopped', queued: false, beats: 4,
            }};
            const S = {{
              session: {{
                id: 'r5-1-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
                tracks: [{{ id: '312', name: 'Drums', kind: 'audio', clips: [] }}],
              }},
              scenes: [], launched: {{}}, history: [], future: [],
              ui: {{ view: 'session', selectedTrackId: '312' }},
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, T: {{ playing: true, rec: false }},
                pos: () => curBeatPos,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                beatsToSec: (b) => b * 0.5,
                secToBeats: (s) => s * 2,
                play: () => {{}},
                refresh: async () => {{}},
                refreshRegions: async () => {{}},
                toast: () => {{}}, info: () => {{}},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_launch', 'cue_stop', 'cue_set_props', 'cue_list', 'cue_capture_to_arrangement'].includes(t),
                  call: async (name, args) => {{
                    calls.push({{ name, args }});
                    if (name === 'cue_launch') {{ slotObj.state = 'running'; return {{ ok: true }}; }}
                    if (name === 'cue_stop') {{ slotObj.state = 'stopped'; return {{ ok: true }}; }}
                    if (name === 'cue_list') {{
                      return {{
                        rolling: true, sample: Math.round(curBeatPos * 24000), sampleRate: 48000, scenes: 8,
                        tracks: [{{ trackId: '312', name: 'Drums', dataType: 'audio', playingSlot: slotObj.state === 'running' ? 0 : -1, slots: [Object.assign({{}}, slotObj)] }}],
                      }};
                    }}
                    if (name === 'cue_capture_to_arrangement') {{ addedRegions.push(args); return {{ ok: true, regionId: 'new-' + addedRegions.length }}; }}
                    return {{ ok: true }};
                  }},
                }},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}}, removeItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            require({json.dumps(str(JS / "cues.js"))});
            require({json.dumps(str(JS / "launch.js"))});
            require({json.dumps(str(JS / "launch_modes.js"))});
            (async () => {{
              const L = window.HX.launch;
              const pushState = () => window.HX.cues.apply({{
                rolling: true, sample: Math.round(curBeatPos * 24000), sampleRate: 48000, scenes: 8,
                tracks: [{{ trackId: '312', name: 'Drums', dataType: 'audio', playingSlot: slotObj.state === 'running' ? 0 : -1, slots: [Object.assign({{}}, slotObj)] }}],
              }});
              pushState();
              await L.setSlotQuantize('312', 0, 'none');
              await L.setSlotLaunchMode('312', 0, 'toggle');
              slotObj.launchStyle = 'toggle';
              slotObj.quantize = 'none';
              pushState();
              /* Engage Arrangement Record cleanly */
              window.HX.T.rec = true;
              window.HX.cues.onRecChange(true);
              /* Toggle ON at beat 0 */
              curBeatPos = 0;
              await L.triggerSlotDown('312', 0, {{ source: 'mouse' }});
              pushState();
              /* Advance to beat 1.5 and Toggle OFF */
              curBeatPos = 1.5;
              await L.triggerSlotDown('312', 0, {{ source: 'mouse' }});
              pushState();
              /* Advance to beat 3 and stop Arrangement Record */
              curBeatPos = 3.0;
              window.HX.cues.captureStopForArrRec(3.0);
              window.HX.T.playing = false;
              window.HX.T.rec = false;
              await window.HX.cues.flushArrangementRec();
              const launches = calls.filter((c) => c.name === 'cue_launch');
              const stops = calls.filter((c) => c.name === 'cue_stop');
              console.log(JSON.stringify({{
                launchCount: launches.length,
                stops,
                slotState: slotObj.state,
                addedRegionCount: addedRegions.length,
              }}));
              process.exit(0);
            }})();
            """
        )
        self.assertEqual(out["launchCount"], 1)
        self.assertEqual(len(out["stops"]), 1)
        self.assertIs(out["stops"][0]["args"].get("now"), True)
        self.assertEqual(out["slotState"], "stopped")
        self.assertEqual(out["addedRegionCount"], 1)

    def test_r5_2_delete_active_and_above_scene_follow_preserves_shifted_follow_and_remaps_live_cfg(self):
        out = _run_node(
            f"""
            const listeners = {{}}, mcpCalls = [], launchedScenes = [];
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(),
                dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }},
                tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const slots = {{
              0: {{ slot: 0, empty: false, name: 'S0', regionId: 'r0', beats: 4, followAction: 'again', followAction2: 'none', state: 'stopped' }},
              1: {{ slot: 1, empty: false, name: 'S1', regionId: 'r1', beats: 4, followAction: 'none', followAction2: 'none', state: 'stopped' }},
              2: {{ slot: 2, empty: false, name: 'S2', regionId: 'r2', beats: 4, followAction: 'none', followAction2: 'none', state: 'stopped' }},
              3: {{ slot: 3, empty: false, name: 'S3', regionId: 'r3', beats: 4, followAction: 'none', followAction2: 'none', state: 'stopped' }},
            }};
            const S = {{
              session: {{
                id: 'r5-2-s', tempo: 120, meter: [4, 4],
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [{{ id: '312', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              }},
              scenes: [], launched: {{}}, history: [], future: [],
              ui: {{ view: 'session', selectedTrackId: '312', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: true }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: true, rows: 8,
                  columns: () => S.session.tracks,
                  tracks: {{ '312': {{ trackId: '312', playingSlot: -1, slots }} }},
                  slot: (tid, n) => (tid === '312' ? slots[n] || null : null),
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (src && src.clear) {{ delete slots[n]; return {{ ok: true }}; }}
                  const p = src.props || {{}};
                  slots[n] = Object.assign({{
                    slot: n, empty: false, name: p.name || 'Clip', regionId: src.regionId || 'r', beats: 4,
                    followAction: p.follow_action || 'none', followAction2: p.follow_action2 || 'none',
                  }}, p);
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name, args) => {{
                    mcpCalls.push({{ name, args }});
                    if (name === 'cue_set_props' && slots[args.slot]) {{
                      if (args.follow_action !== undefined) slots[args.slot].followAction = args.follow_action;
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}},
                launchScene: (n) => launchedScenes.push(n),
                stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              const L = window.HX.launch;
              /* Case 1: Delete active Scene Follow row 0; shifted Scene 1 at row 0 MUST keep 'none' (NOT deleted Scene 0's 'again') */
              L.setSceneFollowConfig(0, {{ enabled: true, bars: 2, actionA: 'next', chanceA: 100 }});
              L.onSceneLaunched(0, {{ beat: 0 }});
              const callsBeforeDel0 = mcpCalls.length;
              await window.HX.deleteScene(0);
              const badRestoresOnRow0 = mcpCalls.slice(callsBeforeDel0).filter((c) => c.name === 'cue_set_props' && c.args.slot === 0 && c.args.follow_action === 'again');
              const case1 = {{
                activeSf: L.getActiveSceneFollow(),
                row0Region: slots[0] && slots[0].regionId,
                row0Follow: slots[0] && slots[0].followAction,
                badRestoresOnRow0,
              }};
              /* Case 2: Delete row 0 ABOVE active Scene Follow row 1 (jumpTargetsA:[2], jumpTargetsB:[3]) -> live cfg remaps to [1]/[2] */
              L.setSceneFollowConfig(1, {{ enabled: true, bars: 2, actionA: 'jump', jumpTargetsA: [2], actionB: 'jump', jumpTargetsB: [3], chanceA: 100 }});
              L.onSceneLaunched(1, {{ beat: 0 }});
              await window.HX.deleteScene(0);
              const activeAfterDelAbove = L.getActiveSceneFollow();
              launchedScenes.length = 0;
              L.tickSceneFollow(8);
              console.log(JSON.stringify({{
                case1,
                activeSceneIdx: activeAfterDelAbove && activeAfterDelAbove.sceneIdx,
                liveJumpA: activeAfterDelAbove && activeAfterDelAbove.cfg && activeAfterDelAbove.cfg.jumpTargetsA,
                liveJumpB: activeAfterDelAbove && activeAfterDelAbove.cfg && activeAfterDelAbove.cfg.jumpTargetsB,
                launchedScenes,
              }}));
            }})();
            """
        )
        self.assertIsNone(out["case1"]["activeSf"])
        self.assertEqual(out["case1"]["row0Region"], "r1")
        self.assertEqual(out["case1"]["row0Follow"], "none")
        self.assertEqual(out["case1"]["badRestoresOnRow0"], [])
        self.assertEqual(out["activeSceneIdx"], 0)
        self.assertEqual(out["liveJumpA"], [1])
        self.assertEqual(out["liveJumpB"], [2])
        self.assertEqual(out["launchedScenes"], [1])

    def test_r5_3_batch_move_and_copy_undo_redo_and_poll_race_guard(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(),
                dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }},
                tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const slots = {{
              0: {{ slot: 0, empty: false, name: 'S0', regionId: 'r0', beats: 4, quantize: 'eighth', launchStyle: 'gate', followAction: 'again', followAction2: 'none', state: 'stopped' }},
              1: {{ slot: 1, empty: false, name: 'S1', regionId: 'r1', beats: 4, quantize: 'sixteenth', launchStyle: 'toggle', followAction: 'none', followAction2: 'none', state: 'stopped' }},
            }};
            let injectStalePollOnClear = true;
            const S = {{
              session: {{
                id: 'r5-3-s', tempo: 120, meter: [4, 4],
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [{{ id: '312', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              }},
              scenes: [], launched: {{}}, history: [], future: [],
              ui: {{ view: 'session', selectedTrackId: '312', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8,
                  columns: () => S.session.tracks,
                  tracks: {{ '312': {{ trackId: '312', playingSlot: -1, slots }} }},
                  slot: (tid, n) => (tid === '312' ? slots[n] || null : null),
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (src && src.clear) {{
                    delete slots[n];
                    /* Simulate stale 150ms cue_list poll repopulating slot 0 right before afterSnap! */
                    if (injectStalePollOnClear && n === 1) {{
                      injectStalePollOnClear = false;
                      slots[0] = {{ slot: 0, empty: false, name: 'S0', regionId: 'r0', beats: 4, quantize: 'eighth', launchStyle: 'gate', followAction: 'again', followAction2: 'none', state: 'stopped' }};
                    }}
                    return {{ ok: true }};
                  }}
                  const p = src.props || {{}};
                  slots[n] = Object.assign({{
                    slot: n, empty: false, name: p.name || 'Clip', regionId: src.regionId || 'r', beats: 4,
                    followAction: p.follow_action || 'none', followAction2: p.follow_action2 || 'none',
                  }}, p);
                  return {{ ok: true }};
                }},
                mcp: {{ connected: true, has: (t) => ['cue_set_props', 'cue_launch', 'cue_stop'].includes(t), call: async () => ({{ ok: true }}) }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              const L = window.HX.launch;
              await L.setSlotQuantize('312', 0, 'eighth');
              await L.setSlotLaunchMode('312', 0, 'gate');
              await L.setSlotLegato('312', 0, true);
              await L.setSlotQuantize('312', 1, 'sixteenth');
              await L.setSlotLaunchMode('312', 1, 'toggle');
              const snapSlot = (n) => ({{
                filled: !!(slots[n] && !slots[n].empty),
                q: L.getSlotQuantize('312', n),
                m: L.getSlotLaunchMode('312', n),
                l: L.getSlotLegato('312', n),
              }});
              /* 1) Batch move [0, 1] -> [5, 6] with stale cue_list poll race on clear */
              await window.HX.moveOrCopySlotSelection('312', 0, [
                {{ trackId: '312', slot: 0, kind: 'audio' }},
                {{ trackId: '312', slot: 1, kind: 'audio' }},
              ], '312', 5, false);
              const batchUndoEntry = S.history[S.history.length - 1];
              /* Undo batch move */
              await batchUndoEntry.undo();
              const afterBatchUndo = {{ s0: snapSlot(0), s1: snapSlot(1), s5: snapSlot(5), s6: snapSlot(6) }};
              /* Redo batch move: s0 MUST be empty (poll race did NOT pollute afterSnap!) */
              await batchUndoEntry.redo();
              const afterBatchRedo = {{ s0: snapSlot(0), s1: snapSlot(1), s5: snapSlot(5), s6: snapSlot(6) }};
              /* Undo back to [0, 1] for single-slot Copy test */
              await batchUndoEntry.undo();
              /* 2) Single-slot Copy 0 -> 6, then Undo Copy, then Redo Copy */
              await window.HX.moveOrCopySlot('312', 0, '312', 6, true);
              const copyUndoEntry = S.history[S.history.length - 1];
              await copyUndoEntry.undo();
              const afterCopyUndo = {{ s0: snapSlot(0), s6: snapSlot(6) }};
              await copyUndoEntry.redo();
              const afterCopyRedo = {{ s0: snapSlot(0), s6: snapSlot(6) }};
              console.log(JSON.stringify({{ afterBatchUndo, afterBatchRedo, afterCopyUndo, afterCopyRedo }}));
            }})();
            """
        )
        self.assertEqual(out["afterBatchUndo"]["s0"], {"filled": True, "q": "eighth", "m": "gate", "l": True})
        self.assertEqual(out["afterBatchUndo"]["s1"], {"filled": True, "q": "sixteenth", "m": "toggle", "l": False})
        self.assertEqual(out["afterBatchUndo"]["s5"], {"filled": False, "q": "global", "m": "trigger", "l": False})
        self.assertEqual(out["afterBatchUndo"]["s6"], {"filled": False, "q": "global", "m": "trigger", "l": False})
        self.assertEqual(out["afterBatchRedo"]["s0"], {"filled": False, "q": "global", "m": "trigger", "l": False})
        self.assertEqual(out["afterBatchRedo"]["s1"], {"filled": False, "q": "global", "m": "trigger", "l": False})
        self.assertEqual(out["afterBatchRedo"]["s5"], {"filled": True, "q": "eighth", "m": "gate", "l": True})
        self.assertEqual(out["afterBatchRedo"]["s6"], {"filled": True, "q": "sixteenth", "m": "toggle", "l": False})
        self.assertEqual(out["afterCopyUndo"]["s0"], {"filled": True, "q": "eighth", "m": "gate", "l": True})
        self.assertEqual(out["afterCopyUndo"]["s6"], {"filled": False, "q": "global", "m": "trigger", "l": False})
        self.assertEqual(out["afterCopyRedo"]["s6"], {"filled": True, "q": "eighth", "m": "gate", "l": True})

    def test_r5_4_scene_edit_undo_redo_reverts_maps_and_persists_across_reload(self):
        out = _run_node(
            f"""
            const vm = require('vm'), fs = require('fs');
            const store = new Map();
            const ls = {{
              getItem: (k) => (store.has(k) ? store.get(k) : null),
              setItem: (k, v) => store.set(k, String(v)),
              removeItem: (k) => store.delete(k),
            }};
            const listeners = {{}};
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(),
                dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }},
                tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const slots = {{
              1: {{ slot: 1, empty: false, name: 'S1', regionId: 'r1', beats: 4, quantize: 'eighth', launchStyle: 'gate', followAction: 'none', followAction2: 'none', state: 'running' }},
            }};
            const S = {{
              session: {{
                id: 'r5-4-s', tempo: 120, meter: [4, 4],
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [{{ id: '312', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              }},
              scenes: [], launched: {{}}, history: [], future: [],
              ui: {{ view: 'session', selectedTrackId: '312', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8,
                  columns: () => S.session.tracks,
                  tracks: {{ '312': {{ trackId: '312', playingSlot: 1, slots }} }},
                  slot: (tid, n) => (tid === '312' ? slots[n] || null : null),
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (src && src.clear) {{ delete slots[n]; return {{ ok: true }}; }}
                  const p = src.props || {{}};
                  slots[n] = Object.assign({{
                    slot: n, empty: false, name: p.name || 'Clip', regionId: src.regionId || 'r', beats: 4,
                    followAction: p.follow_action || 'none', followAction2: p.follow_action2 || 'none',
                  }}, p);
                  return {{ ok: true }};
                }},
                mcp: {{ connected: true, has: (t) => ['cue_set_props', 'cue_launch', 'cue_stop'].includes(t), call: async () => ({{ ok: true }}) }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }},
              localStorage: ls,
            }};
            global.window = window; global.localStorage = ls;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              const L = window.HX.launch;
              L.setSceneFollowConfig(1, {{ enabled: true, bars: 2, actionA: 'next', chanceA: 100 }});
              await L.setSlotQuantize('312', 1, 'eighth');
              await L.setSlotLaunchMode('312', 1, 'gate');
              await L.setSlotLegato('312', 1, true);
              const snapRow = (r, objL) => ({{
                sf: objL.getSceneFollowConfig(r).enabled,
                q: objL.getSlotQuantize('312', r),
                m: objL.getSlotLaunchMode('312', r),
                l: objL.getSlotLegato('312', r),
              }});
              /* 1) insertScene(0) -> Undo -> Redo -> Undo */
              await window.HX.insertScene(0);
              const insEntry = S.history[S.history.length - 1];
              await insEntry.undo();
              const afterInsertUndo = {{ r1: snapRow(1, L), r2: snapRow(2, L) }};
              await insEntry.redo();
              const afterInsertRedo = {{ r1: snapRow(1, L), r2: snapRow(2, L) }};
              await insEntry.undo();
              /* 2) duplicateScene(1) -> Undo -> Redo -> Undo */
              await window.HX.duplicateScene(1);
              const dupEntry = S.history[S.history.length - 1];
              await dupEntry.undo();
              const afterDupUndo = {{ r1: snapRow(1, L), r2: snapRow(2, L) }};
              /* 3) deleteScene(0) -> Undo */
              await window.HX.deleteScene(0);
              const delEntry = S.history[S.history.length - 1];
              await delEntry.undo();
              const afterDelUndo = {{ r0: snapRow(0, L), r1: snapRow(1, L) }};
              /* 4) reorderScene(1, 3) -> Undo -> Redo -> Undo */
              await window.HX.reorderScene(1, 3);
              const reoEntry = S.history[S.history.length - 1];
              await reoEntry.undo();
              const afterReoUndo = {{ r1: snapRow(1, L), r3: snapRow(3, L) }};
              await reoEntry.redo();
              const afterReoRedo = {{ r1: snapRow(1, L), r3: snapRow(3, L) }};
              await reoEntry.undo();
              /* 5) captureAndInsertScene(0) -> Undo */
              window.HX.cues.tracks['312'].playingSlot = 1;
              await window.HX.captureAndInsertScene(0);
              const capEntry = S.history[S.history.length - 1];
              await capEntry.undo();
              const afterCapUndo = {{ r1: snapRow(1, L), r2: snapRow(2, L) }};
              /* 6) Simulate full page reload: brand-new VM context re-hydrating from same localStorage */
              const reloadWin = {{
                HX: {{
                  S: {{ session: {{ id: 'r5-4-s', tempo: 120, meter: [4, 4] }}, ui: {{ view: 'session' }} }},
                  cues: {{ available: () => false }},
                  on: () => {{}}, emit: () => {{}},
                }},
                localStorage: ls,
              }};
              const ctx = vm.createContext({{ window: reloadWin, localStorage: ls, console }});
              for (const p of {json.dumps([str(p) for p in LAUNCH_MODULES])}) {{
                vm.runInContext(fs.readFileSync(p, 'utf8'), ctx);
              }}
              const RL = reloadWin.HX.launch;
              const afterReload = {{ r1: snapRow(1, RL), r2: snapRow(2, RL), r3: snapRow(3, RL) }};
              console.log(JSON.stringify({{
                afterInsertUndo, afterInsertRedo, afterDupUndo, afterDelUndo,
                afterReoUndo, afterReoRedo, afterCapUndo, afterReload,
              }}));
            }})();
            """
        )
        expected_r1 = {"sf": True, "q": "eighth", "m": "gate", "l": True}
        empty_row = {"sf": False, "q": "global", "m": "trigger", "l": False}
        self.assertEqual(out["afterInsertUndo"], {"r1": expected_r1, "r2": empty_row})
        self.assertEqual(out["afterInsertRedo"], {"r1": empty_row, "r2": expected_r1})
        self.assertEqual(out["afterDupUndo"], {"r1": expected_r1, "r2": empty_row})
        self.assertEqual(out["afterDelUndo"], {"r0": empty_row, "r1": expected_r1})
        self.assertEqual(out["afterReoUndo"], {"r1": expected_r1, "r3": empty_row})
        self.assertEqual(out["afterReoRedo"], {"r1": empty_row, "r3": expected_r1})
        self.assertEqual(out["afterCapUndo"], {"r1": expected_r1, "r2": empty_row})
        self.assertEqual(out["afterReload"], {"r1": expected_r1, "r2": empty_row, "r3": empty_row})


class TestRound7Fixes(unittest.TestCase):
    """Round 7 fixes for R6-3 and R6-4 from neon-review-sv-merged-r4-report.md."""

    def test_r6_3_scene_edit_undo_redo_remaps_or_cancels_active_scene_follow(self):
        out = _run_node(
            f"""
            const listeners = {{}}, launchedScenes = [];
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(),
                dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }},
                tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const slots = {{
              0: {{ slot: 0, empty: false, name: 'S0', regionId: 'r0', beats: 4, followAction: 'none', followAction2: 'none', state: 'stopped' }},
              1: {{ slot: 1, empty: false, name: 'S1', regionId: 'r1', beats: 4, followAction: 'none', followAction2: 'none', state: 'stopped' }},
              2: {{ slot: 2, empty: false, name: 'S2', regionId: 'r2', beats: 4, followAction: 'none', followAction2: 'none', state: 'stopped' }},
            }};
            const S = {{
              session: {{
                id: 'r6-3-s', tempo: 120, meter: [4, 4],
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [{{ id: '312', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              }},
              scenes: [], launched: {{}}, history: [], future: [],
              ui: {{ view: 'session', selectedTrackId: '312', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: true }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: true, rows: 8,
                  columns: () => S.session.tracks,
                  tracks: {{ '312': {{ trackId: '312', playingSlot: -1, slots }} }},
                  slot: (tid, n) => (tid === '312' ? slots[n] || null : null),
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (src && src.clear) {{ delete slots[n]; return {{ ok: true }}; }}
                  const p = src.props || {{}};
                  slots[n] = Object.assign({{
                    slot: n, empty: false, name: p.name || 'Clip', regionId: src.regionId || 'r', beats: 4,
                    followAction: p.follow_action || 'none', followAction2: p.follow_action2 || 'none',
                  }}, p);
                  return {{ ok: true }};
                }},
                mcp: {{ connected: true, has: (t) => ['cue_set_props', 'cue_launch', 'cue_stop'].includes(t), call: async () => ({{ ok: true }}) }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}},
                launchScene: (n) => launchedScenes.push(n),
                stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              const L = window.HX.launch;
              const snapActive = () => {{
                const a = L.getActiveSceneFollow();
                return a ? {{ idx: a.sceneIdx, jumpA: a.cfg && a.cfg.jumpTargetsA }} : null;
              }};
              /* 1) deleteScene(0) while Scene 1 (jumpTargetsA:[2]) is active -> Undo -> Redo -> Undo */
              L.setSceneFollowConfig(1, {{ enabled: true, bars: 2, actionA: 'jump', jumpTargetsA: [2], chanceA: 100 }});
              L.onSceneLaunched(1, {{ beat: 0 }});
              await window.HX.deleteScene(0);
              const delEntry = S.history[S.history.length - 1];
              const afterDel = snapActive();
              await delEntry.undo();
              const afterDelUndo = snapActive();
              await delEntry.redo();
              const afterDelRedo = snapActive();
              await delEntry.undo();
              /* 2) duplicateScene(1) creates row 2; launch active Scene Follow on duplicated row 2; Undo -> MUST cancel cleanly */
              await window.HX.duplicateScene(1);
              const dupEntry = S.history[S.history.length - 1];
              L.onSceneLaunched(2, {{ beat: 0 }});
              const activeOnDupRow = snapActive();
              await dupEntry.undo();
              const afterDupUndo = snapActive();
              /* 3) reorderScene(1, 2) while Scene 1 (jumpTargetsA:[2]) is active -> Undo -> Redo */
              L.onSceneLaunched(1, {{ beat: 0 }});
              await window.HX.reorderScene(1, 2);
              const reoEntry = S.history[S.history.length - 1];
              const afterReo = snapActive();
              await reoEntry.undo();
              const afterReoUndo = snapActive();
              await reoEntry.redo();
              const afterReoRedo = snapActive();
              console.log(JSON.stringify({{
                afterDel, afterDelUndo, afterDelRedo,
                activeOnDupRow, afterDupUndo,
                afterReo, afterReoUndo, afterReoRedo,
              }}));
            }})();
            """
        )
        self.assertEqual(out["afterDel"], {"idx": 0, "jumpA": [1]})
        self.assertEqual(out["afterDelUndo"], {"idx": 1, "jumpA": [2]})
        self.assertEqual(out["afterDelRedo"], {"idx": 0, "jumpA": [1]})
        self.assertIsNotNone(out["activeOnDupRow"])
        self.assertIsNone(out["afterDupUndo"])
        self.assertEqual(out["afterReo"], {"idx": 2, "jumpA": [1]})
        self.assertEqual(out["afterReoUndo"], {"idx": 1, "jumpA": [2]})
        self.assertEqual(out["afterReoRedo"], {"idx": 2, "jumpA": [1]})

    def test_r6_4_30_step_undo_redo_storm_with_interleaved_cue_list_polls_no_drift(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(),
                dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }},
                tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            /* Simulated engine truth vs UI cache (cues.tracks) */
            const engineSlots = {{
              0: {{ slot: 0, empty: false, name: 'S0', regionId: 'r0', beats: 4, quantize: 'bar', launchStyle: 'retrigger', followAction: 'again', followAction2: 'none', state: 'stopped' }},
              1: {{ slot: 1, empty: false, name: 'S1', regionId: 'r1', beats: 4, quantize: 'bar', launchStyle: 'retrigger', followAction: 'none', followAction2: 'none', state: 'stopped' }},
            }};
            const uiSlots = {{
              0: Object.assign({{}}, engineSlots[0]),
              1: Object.assign({{}}, engineSlots[1]),
            }};
            const S = {{
              session: {{
                id: 'r6-4-s', tempo: 120, meter: [4, 4],
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [{{ id: '312', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              }},
              scenes: [], launched: {{}}, history: [], future: [],
              ui: {{ view: 'session', selectedTrackId: '312', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const cloneEngineCueList = (overrideSlots) => ({{
              rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
              tracks: [{{
                trackId: '312', name: 'Drums', dataType: 'audio', playingSlot: -1,
                slots: Object.values(overrideSlots || engineSlots).filter((s) => s && !s.empty).map((s) => Object.assign({{}}, s)),
              }}],
            }});
            const applyCueListToUi = (r, pollStartGen) => {{
              const tr = r && r.tracks && r.tracks[0];
              if (!tr) return;
              const ge = typeof window.HX.gridEditActive === 'function' ? window.HX.gridEditActive() : {{ gen: 0, inFlight: 0 }};
              const preserveStructure = ge.inFlight > 0 || (pollStartGen != null && pollStartGen !== ge.gen);
              window.HX.cues.rolling = !!r.rolling;
              window.HX.cues.sample = r.sample || 0;
              window.HX.cues.tracks['312'].playingSlot = tr.playingSlot;
              if (preserveStructure) {{
                const bySlot = {{}};
                (tr.slots || []).forEach((s) => {{ bySlot[s.slot] = s; }});
                for (const rk of Object.keys(uiSlots)) {{
                  const live = bySlot[+rk];
                  if (live && uiSlots[rk]) {{
                    uiSlots[rk].state = live.state;
                    uiSlots[rk].queued = !!live.queued;
                    if (live.positionFraction != null) uiSlots[rk].positionFraction = live.positionFraction;
                  }}
                }}
                return;
              }}
              for (const k of Object.keys(uiSlots)) delete uiSlots[k];
              (tr.slots || []).forEach((s) => {{ uiSlots[s.slot] = Object.assign({{}}, s); }});
            }};
            let pendingStalePayload = null;
            let kickCount = 0;
            let restoreOrderViolations = 0;
            let inStorm = false;
            const origMcpCall = async (name, args) => {{
              if (name === 'cue_list') {{
                const snap = cloneEngineCueList();
                await new Promise((r) => setTimeout(r, 4));
                return snap;
              }}
              if (name === 'cue_set_props' && engineSlots[args.slot]) {{
                if (args.quantize !== undefined) engineSlots[args.slot].quantize = args.quantize;
                if (args.launch_style !== undefined) engineSlots[args.slot].launchStyle = args.launch_style;
                if (args.follow_action !== undefined) engineSlots[args.slot].followAction = args.follow_action;
              }}
              return {{ ok: true }};
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => S.session.tracks,
                  tracks: {{ '312': {{ trackId: '312', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: uiSlots }} }},
                  slot: (tid, n) => (tid === '312' ? uiSlots[n] || null : null),
                  apply: applyCueListToUi,
                  kick: () => {{ kickCount++; }},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (inStorm && src && !src.clear && src.regionId === 'r0') {{
                    /* launchMaps & cueSources must already be restored BEFORE slotSourceSpec / cueSetClip runs */
                    if (window.HX.launch.getSlotQuantize(tid, n) !== 'eighth') restoreOrderViolations++;
                    const csMeta = window.HX.cueSources && window.HX.cueSources[tid + ':' + n];
                    if (!csMeta || csMeta.sourceRegionId !== 'src_r0') restoreOrderViolations++;
                  }}
                  await new Promise((r) => setTimeout(r, 1));
                  if (src && src.clear) {{ delete engineSlots[n]; return {{ ok: true }}; }}
                  const p = src.props || {{}};
                  engineSlots[n] = {{
                    slot: n, empty: false, name: p.name || 'Clip', regionId: src.regionId || 'r', beats: p.beats || 4,
                    quantize: p.quantize || 'bar', launchStyle: p.launch_style || 'retrigger',
                    followAction: p.follow_action || 'none', followAction2: p.follow_action2 || 'none', state: 'stopped',
                  }};
                  /* Interleave a stale cue_list poll mid-edit / mid-restore */
                  if (pendingStalePayload) {{
                    const stale = pendingStalePayload;
                    pendingStalePayload = null;
                    window.HX.cues.apply(stale.payload, stale.startGen);
                  }}
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_set_props', 'cue_launch', 'cue_stop', 'cue_list'].includes(t),
                  call: origMcpCall,
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              const L = window.HX.launch;
              const hasGridEditActive = typeof window.HX.gridEditActive === 'function';
              const mcpCallUnwrapped = window.HX.mcp.call === origMcpCall;
              const cuesApplyUnwrapped = window.HX.cues.apply === applyCueListToUi;
              const curGen = () => (typeof window.HX.gridEditActive === 'function' ? window.HX.gridEditActive().gen : 0);
              window.HX.cueSources = {{ '312:0': {{ sourceRegionId: 'src_r0', triggerRegionId: 'r0' }} }};
              /* 1) Start an in-flight cue_list poll with stale quantize='bar' while setSlotQuantize('eighth') runs */
              const pollGenBeforeQuant = curGen();
              const stalePollBeforeQuant = window.HX.mcp.call('cue_list', {{}}, {{ quiet: true }});
              await L.setSlotQuantize('312', 0, 'eighth');
              await L.setSlotLaunchMode('312', 0, 'gate');
              await L.setSlotLegato('312', 0, true);
              await L.setSlotQuantize('312', 1, 'sixteenth');
              await L.setSlotLaunchMode('312', 1, 'toggle');
              const kicksAfterPropEdits = kickCount;
              L.setSceneFollowConfig(1, {{ enabled: true, bars: 2, actionA: 'next', chanceA: 100 }});
              /* cues.js honours HX.gridEditActive() so stale poll preserves local quantize='eighth' */
              window.HX.cues.apply(await stalePollBeforeQuant, pollGenBeforeQuant);
              const ui0QAfterStalePoll = uiSlots[0] && uiSlots[0].quantize;
              /* Also simulate a direct stale 'bar' overwrite on uiSlots[0] to test effectiveSlotForSnapshot */
              uiSlots[0].quantize = 'bar';
              const baselineMaps = L._captureLaunchMaps();

              /* 2) Run 10 mixed grid edits with interleaved stale polls */
              const doEdit = async (fn) => {{
                pendingStalePayload = {{ payload: cloneEngineCueList(), startGen: curGen() }};
                await fn();
              }};
              await doEdit(() => window.HX.moveOrCopySlot('312', 0, '312', 4, false));
              await doEdit(() => window.HX.moveOrCopySlot('312', 4, '312', 5, true));
              await doEdit(() => window.HX.insertScene(0));
              await doEdit(() => window.HX.duplicateScene(2));
              await doEdit(() => window.HX.reorderScene(2, 4));
              await doEdit(() => window.HX.deleteScene(0));
              await doEdit(() => window.HX.moveOrCopySlotSelection('312', 5, [
                {{ trackId: '312', slot: 5, kind: 'audio' }},
                {{ trackId: '312', slot: 6, kind: 'audio' }},
              ], '312', 2, false));
              await doEdit(() => window.HX.insertScene(1));
              await doEdit(() => window.HX.reorderScene(1, 3));
              await doEdit(() => window.HX.deleteScene(3));

              /* 3) 30-step Undo/Redo storm (10x Undo -> 10x Redo -> 10x Undo) with interleaved stale cue_list polls */
              inStorm = true;
              const undoOne = async () => {{
                const e = S.history.pop();
                if (!e) return;
                S.future.push(e);
                const startGen = curGen();
                const racingPoll = window.HX.mcp.call('cue_list', {{}}, {{ quiet: true }});
                pendingStalePayload = {{ payload: cloneEngineCueList(), startGen }};
                await e.undo();
                window.HX.cues.apply(await racingPoll, startGen);
              }};
              const redoOne = async () => {{
                const e = S.future.pop();
                if (!e) return;
                S.history.push(e);
                const startGen = curGen();
                const racingPoll = window.HX.mcp.call('cue_list', {{}}, {{ quiet: true }});
                pendingStalePayload = {{ payload: cloneEngineCueList(), startGen }};
                await e.redo();
                window.HX.cues.apply(await racingPoll, startGen);
              }};
              for (let i = 0; i < 10; i++) await undoOne();
              for (let i = 0; i < 10; i++) await redoOne();
              for (let i = 0; i < 10; i++) await undoOne();
              inStorm = false;
              /* Final fresh poll after storm settles */
              const finalGen = curGen();
              const fresh = await window.HX.mcp.call('cue_list', {{}}, {{ quiet: true }});
              window.HX.cues.apply(fresh, finalGen);

              const finalMaps = L._captureLaunchMaps();
              const filledEngineRows = Object.keys(engineSlots).map(Number).sort((a, b) => a - b);
              const filledUiRows = Object.keys(uiSlots).map(Number).sort((a, b) => a - b);
              console.log(JSON.stringify({{
                hasGridEditActive,
                mcpCallUnwrapped,
                cuesApplyUnwrapped,
                gridEditActiveEnd: hasGridEditActive ? window.HX.gridEditActive() : null,
                historyLen: S.history.length,
                futureLen: S.future.length,
                kicksAfterPropEdits,
                ui0QAfterStalePoll,
                restoreOrderViolations,
                filledEngineRows,
                filledUiRows,
                eng0: engineSlots[0] && {{ q: engineSlots[0].quantize, ls: engineSlots[0].launchStyle, fa: engineSlots[0].followAction, r: engineSlots[0].regionId }},
                ui0: uiSlots[0] && {{ q: uiSlots[0].quantize, ls: uiSlots[0].launchStyle, fa: uiSlots[0].followAction, r: uiSlots[0].regionId }},
                eng1: engineSlots[1] && {{ q: engineSlots[1].quantize, ls: engineSlots[1].launchStyle, fa: engineSlots[1].followAction, r: engineSlots[1].regionId }},
                ui1: uiSlots[1] && {{ q: uiSlots[1].quantize, ls: uiSlots[1].launchStyle, fa: uiSlots[1].followAction, r: uiSlots[1].regionId }},
                mapsMatch: JSON.stringify(finalMaps) === JSON.stringify(baselineMaps),
                finalMaps,
                baselineMaps,
              }}));
            }})();
            """
        )
        self.assertTrue(out["hasGridEditActive"])
        self.assertTrue(out["mcpCallUnwrapped"])
        self.assertTrue(out["cuesApplyUnwrapped"])
        self.assertEqual(out["gridEditActiveEnd"]["inFlight"], 0)
        self.assertGreater(out["gridEditActiveEnd"]["gen"], 0)
        self.assertEqual(out["historyLen"], 0)
        self.assertEqual(out["futureLen"], 10)
        self.assertGreaterEqual(out["kicksAfterPropEdits"], 4)
        self.assertEqual(out["ui0QAfterStalePoll"], "eighth")
        self.assertEqual(out["restoreOrderViolations"], 0)
        self.assertEqual(out["filledEngineRows"], [0, 1])
        self.assertEqual(out["filledUiRows"], [0, 1])
        self.assertEqual(out["eng0"], {"q": "eighth", "ls": "gate", "fa": "again", "r": "r0"})
        self.assertEqual(out["ui0"], out["eng0"])
        self.assertEqual(out["eng1"], {"q": "sixteenth", "ls": "toggle", "fa": "none", "r": "r1"})
        self.assertEqual(out["ui1"], out["eng1"])
        self.assertTrue(out["mapsMatch"], f"finalMaps={out['finalMaps']} != baselineMaps={out['baselineMaps']}")


class TestRound8Fixes(unittest.TestCase):
    """Round 8 regressions: replace global cue_list guard with HX.gridEditActive(),
    enqueueCueEdit 10s watchdog (R7-4), and per-track BTA Scene Follow (R7-7)."""

    def test_r7_1_launch_during_grid_edit_keeps_correct_arrangement_record_region(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const S = {{
              session: {{
                id: 'r7-1-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [
                  {{ id: '23271', name: 'Lead', kind: 'audio', color: '#8cbe68', vol: 0, pan: 0, clips: [] }},
                  {{ id: '312', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }},
                ],
              }},
              scenes: [], launched: {{}}, history: [], future: [],
              ui: {{ view: 'session', selectedTrackId: '23271', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            /* Simulated live engine state */
            const engineState = {{
              rolling: true, sample: 48000, sampleRate: 48000, scenes: 8,
              tracks: {{
                '23271': {{
                  trackId: '23271', name: 'Lead', dataType: 'audio', playingSlot: -1,
                  slots: {{
                    0: {{ slot: 0, empty: false, name: 'Lead A', regionId: 'la', beats: 4, quantize: 'none', launchStyle: 'retrigger', state: 'stopped', queued: false, positionFraction: 0 }},
                    1: {{ slot: 1, empty: false, name: 'Lead B', regionId: 'lb', beats: 4, quantize: 'none', launchStyle: 'retrigger', state: 'stopped', queued: false, positionFraction: 0 }},
                  }},
                }},
                '312': {{
                  trackId: '312', name: 'Drums', dataType: 'audio', playingSlot: -1,
                  slots: {{
                    2: {{ slot: 2, empty: false, name: 'Beat', regionId: 'dr2', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped', queued: false, positionFraction: 0 }},
                  }},
                }},
              }},
            }};
            const uiTracks = JSON.parse(JSON.stringify(engineState.tracks));
            const cloneCueList = () => ({{
              rolling: engineState.rolling, sample: engineState.sample, sampleRate: engineState.sampleRate, scenes: 8,
              tracks: Object.keys(engineState.tracks).map((tid) => ({{
                trackId: tid, name: engineState.tracks[tid].name, dataType: 'audio',
                playingSlot: engineState.tracks[tid].playingSlot,
                slots: Object.values(engineState.tracks[tid].slots).map((s) => Object.assign({{}}, s)),
              }})),
            }});
            /* Arrangement Record tracker fed by cues.js-style structural-only poll merge */
            const arrRec = {{ active: null, completed: [] }};
            const trackArrRec = (r, tracks) => {{
              const tr = tracks['23271'];
              const pSlot = tr ? tr.playingSlot : -1;
              if (pSlot >= 0) {{
                if (!arrRec.active) {{
                  arrRec.active = {{ slot: pSlot, startSample: r.sample }};
                }} else if (arrRec.active.slot !== pSlot) {{
                  arrRec.completed.push({{ slot: arrRec.active.slot, startSample: arrRec.active.startSample, endSample: r.sample }});
                  arrRec.active = {{ slot: pSlot, startSample: r.sample }};
                }}
              }} else if (arrRec.active) {{
                arrRec.completed.push({{ slot: arrRec.active.slot, startSample: arrRec.active.startSample, endSample: r.sample }});
                arrRec.active = null;
              }}
            }};
            const applyWithGridEditHook = (r, pollStartGen) => {{
              const ge = typeof window.HX.gridEditActive === 'function' ? window.HX.gridEditActive() : {{ gen: 0, inFlight: 0 }};
              const preserveStructure = ge.inFlight > 0 || (pollStartGen != null && pollStartGen !== ge.gen);
              window.HX.cues.rolling = !!r.rolling;
              window.HX.cues.sample = r.sample || 0;
              for (const rt of (r.tracks || [])) {{
                const curTr = uiTracks[rt.trackId];
                if (!curTr) continue;
                curTr.playingSlot = rt.playingSlot;
                if (preserveStructure) {{
                  const bySlot = {{}};
                  (rt.slots || []).forEach((s) => {{ bySlot[s.slot] = s; }});
                  for (const rk of Object.keys(curTr.slots)) {{
                    const live = bySlot[+rk];
                    if (live && curTr.slots[rk]) {{
                      curTr.slots[rk].state = live.state;
                      curTr.slots[rk].queued = !!live.queued;
                      curTr.slots[rk].positionFraction = live.positionFraction || 0;
                    }}
                  }}
                }} else {{
                  curTr.slots = {{}};
                  (rt.slots || []).forEach((s) => {{ curTr.slots[s.slot] = Object.assign({{}}, s); }});
                }}
              }}
              trackArrRec(r, uiTracks);
            }};
            let releaseEditRpc = null;
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: true, rec: true }}, pos: () => 2,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: true, rows: 8, sr: 48000, sample: 48000,
                  columns: () => S.session.tracks,
                  tracks: uiTracks,
                  slot: (tid, n) => (uiTracks[tid] && uiTracks[tid].slots[n]) || null,
                  apply: applyWithGridEditHook,
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (tid === '312' && n === 3 && !src.clear) {{
                    await new Promise((r) => {{ releaseEditRpc = r; }});
                  }}
                  if (src && src.clear) delete engineState.tracks[tid].slots[n];
                  else engineState.tracks[tid].slots[n] = {{ slot: n, empty: false, name: (src.props && src.props.name) || 'Beat', regionId: src.regionId || 'dr2', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped', queued: false, positionFraction: 0 }};
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_set_props', 'cue_launch', 'cue_stop', 'cue_list'].includes(t),
                  call: async (name) => (name === 'cue_list' ? cloneCueList() : {{ ok: true }}),
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              const pollOnce = async () => {{
                const startGen = typeof window.HX.gridEditActive === 'function' ? window.HX.gridEditActive().gen : 0;
                const r = await window.HX.mcp.call('cue_list', {{}}, {{ quiet: true }});
                applyWithGridEditHook(r, startGen);
                return r;
              }};
              /* Start a grid edit on track 312 that stays in flight while track 23271 launches & hands over */
              const editP = window.HX.moveOrCopySlot('312', 2, '312', 3, false);
              await new Promise((r) => setTimeout(r, 15));
              const activeDuringEdit = typeof window.HX.gridEditActive === 'function' ? window.HX.gridEditActive() : null;
              /* Launch 23271:0 while edit is in flight */
              engineState.sample = 96000;
              engineState.tracks['23271'].playingSlot = 0;
              engineState.tracks['23271'].slots[0].state = 'running';
              engineState.tracks['23271'].slots[0].positionFraction = 0.25;
              const poll1 = await pollOnce();
              /* Advance sample mid-edit */
              engineState.sample = 120000;
              engineState.tracks['23271'].slots[0].positionFraction = 0.50;
              await pollOnce();
              /* Handover 23271:0 -> 23271:1 while edit is STILL in flight */
              engineState.sample = 144000;
              engineState.tracks['23271'].playingSlot = 1;
              engineState.tracks['23271'].slots[0].state = 'stopped';
              engineState.tracks['23271'].slots[1].state = 'running';
              engineState.tracks['23271'].slots[1].positionFraction = 0.10;
              const poll2 = await pollOnce();
              /* Finish edit, stop 23271 */
              releaseEditRpc();
              await editP;
              engineState.sample = 192000;
              engineState.tracks['23271'].playingSlot = -1;
              engineState.tracks['23271'].slots[1].state = 'stopped';
              await pollOnce();
              console.log(JSON.stringify({{
                activeDuringEdit,
                poll1Synthesized: !!(poll1 && poll1._hxStaleCueList),
                poll1Playing23271: poll1.tracks.find((t) => t.trackId === '23271').playingSlot,
                poll2Playing23271: poll2.tracks.find((t) => t.trackId === '23271').playingSlot,
                regions: arrRec.completed,
                movedSlot3Exists: !!(uiTracks['312'].slots[3] && !uiTracks['312'].slots[3].empty),
                oldSlot2Cleared: !uiTracks['312'].slots[2],
              }}));
            }})();
            """
        )
        self.assertIsNotNone(out["activeDuringEdit"])
        self.assertGreater(out["activeDuringEdit"]["inFlight"], 0)
        self.assertFalse(out["poll1Synthesized"])
        self.assertEqual(out["poll1Playing23271"], 0)
        self.assertEqual(out["poll2Playing23271"], 1)
        self.assertEqual(
            out["regions"],
            [
                {"slot": 0, "startSample": 96000, "endSample": 144000},
                {"slot": 1, "startSample": 144000, "endSample": 192000},
            ],
        )
        self.assertTrue(out["movedSlot3Exists"])
        self.assertTrue(out["oldSlot2Cleared"])

    def test_r7_2_session_record_verify_works_during_grid_edit(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const S = {{
              session: {{
                id: 'r7-2-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [
                  {{ id: '23271', name: 'Lead', kind: 'audio', color: '#8cbe68', vol: 0, pan: 0, arm: true, clips: [] }},
                  {{ id: '312', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }},
                ],
              }},
              scenes: [], launched: {{}}, history: [], future: [],
              ui: {{ view: 'session', selectedTrackId: '23271', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            /* Local UI cache for 23271:0 is still empty, while real engine cue_list has the newly recorded take */
            const uiTracks = {{
              '23271': {{ trackId: '23271', name: 'Lead', dataType: 'audio', playingSlot: -1, slots: {{}} }},
              '312': {{ trackId: '312', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: {{ 0: {{ slot: 0, empty: false, name: 'D0', regionId: 'd0', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }} }} }},
            }};
            let releaseEditRpc = null;
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: true }}, pos: () => 4, H: {{}},
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: true, rows: 8, sr: 48000, sample: 96000,
                  columns: () => S.session.tracks,
                  tracks: uiTracks,
                  slot: (tid, n) => (uiTracks[tid] && uiTracks[tid].slots[n]) || null,
                  apply: () => {{}},
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (tid === '312' && n === 2 && !src.clear) {{
                    await new Promise((r) => {{ releaseEditRpc = r; }});
                  }}
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_record_stop', 'cue_record_arm', 'cue_launch', 'cue_stop', 'cue_set_props'].includes(t),
                  call: async (name) => {{
                    if (name === 'cue_record_stop') return {{ ok: true, recordState: 'disabled' }};
                    if (name === 'cue_list') {{
                      return {{
                        rolling: true, sample: 96000, sampleRate: 48000, scenes: 8,
                        tracks: [
                          {{ trackId: '23271', name: 'Lead', dataType: 'audio', playingSlot: -1, slots: [{{ slot: 0, empty: false, name: 'Take 1', regionId: 'rec_r1', recordState: 'disabled', state: 'stopped' }}] }},
                          {{ trackId: '312', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: [Object.assign({{}}, uiTracks['312'].slots[0])] }},
                        ],
                      }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: async () => ({{ ok: true }}), launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              /* Begin a grid edit on 312 so gridEditInFlight > 0 */
              const editP = window.HX.moveOrCopySlot('312', 0, '312', 2, false);
              await new Promise((r) => setTimeout(r, 15));
              /* Trigger stopSlotRecord on 23271:0 while the grid edit is in flight */
              const inFlightDuringStop = typeof window.HX.gridEditActive === 'function' ? window.HX.gridEditActive().inFlight : 0;
              await window.HX.launch.startSlotRecord('23271', 0);
              const stopRes = await window.HX.launch.stopSlotRecord('23271', 0, {{ pollIntervalMs: 10, pollTimeoutMs: 250 }});
              releaseEditRpc();
              await editP;
              console.log(JSON.stringify({{
                inFlightDuringStop,
                captured: !!(stopRes && stopRes.captured),
                regionId: stopRes && stopRes.regionId,
                verified: !!(stopRes && stopRes.captured && stopRes.regionId === 'rec_r1'),
              }}));
            }})();
            """
        )
        self.assertGreater(out["inFlightDuringStop"], 0)
        self.assertTrue(out["captured"], f"session_record verify failed during grid edit: {out}")
        self.assertEqual(out["regionId"], "rec_r1")
        self.assertTrue(out["verified"])

    def test_r7_3_playing_lights_update_during_1400ms_grid_edit(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{
                  if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v);
                }},
                getAttribute: (k) => (k.startsWith('data-') ? ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] || null : null),
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: (sel) => {{
                  const m = /^\\[data-key="([^"]+)"\\]$/.exec(sel);
                  if (!m) return null;
                  const walk = (n) => {{
                    if (n.dataset && n.dataset.key === m[1]) return n;
                    for (const k of (n.kids || [])) {{ const f = walk(k); if (f) return f; }}
                    return null;
                  }};
                  return walk(el);
                }},
                querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', '');
            const S = {{
              session: {{
                id: 'r7-3-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [
                  {{ id: 'A', name: 'Track A', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }},
                  {{ id: 'B', name: 'Track B', kind: 'audio', color: '#8cbe68', vol: 0, pan: 0, clips: [] }},
                  {{ id: 'C', name: 'Track C', kind: 'audio', color: '#5ea1e0', vol: 0, pan: 0, clips: [] }},
                  {{ id: 'D', name: 'Track D', kind: 'audio', color: '#c97ee0', vol: 0, pan: 0, clips: [] }},
                ],
              }},
              scenes: [], launched: {{}}, history: [], future: [],
              ui: {{ view: 'session', selectedTrackId: 'A', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              if (attrs && typeof attrs === 'object' && !Array.isArray(attrs) && !attrs.tagName) {{
                for (const [k, v] of Object.entries(attrs)) {{
                  if (k === 'dataset' && v && typeof v === 'object') Object.assign(el.dataset, v);
                  else if (k.startsWith('data-')) el.setAttribute(k, v);
                }}
              }} else if (attrs !== undefined) {{
                children = [attrs, ...children];
              }}
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const engineTracks = {{
              A: {{ trackId: 'A', name: 'Track A', dataType: 'audio', playingSlot: -1, slots: {{ 0: {{ slot: 0, empty: false, name: 'A0', regionId: 'a0', beats: 4, state: 'stopped', queued: false, positionFraction: 0 }} }} }},
              B: {{ trackId: 'B', name: 'Track B', dataType: 'audio', playingSlot: 0, slots: {{ 0: {{ slot: 0, empty: false, name: 'B0', regionId: 'b0', beats: 4, state: 'running', queued: false, positionFraction: 0.2 }} }} }},
              C: {{ trackId: 'C', name: 'Track C', dataType: 'audio', playingSlot: 0, slots: {{ 0: {{ slot: 0, empty: false, name: 'C0', regionId: 'c0', beats: 4, state: 'running', queued: false, positionFraction: 0.10 }} }} }},
              D: {{ trackId: 'D', name: 'Track D', dataType: 'audio', playingSlot: -1, slots: {{ 0: {{ slot: 0, empty: false, name: 'D0', regionId: 'd0', beats: 4, quantize: 'bar', state: 'stopped', queued: false, positionFraction: 0 }} }} }},
            }};
            const uiTracks = JSON.parse(JSON.stringify(engineTracks));
            const cloneCueList = () => ({{
              rolling: true, sample: 96000, sampleRate: 48000, scenes: 4,
              tracks: Object.keys(engineTracks).map((tid) => ({{
                trackId: tid, name: engineTracks[tid].name, dataType: 'audio',
                playingSlot: engineTracks[tid].playingSlot,
                slots: Object.values(engineTracks[tid].slots).map((s) => Object.assign({{}}, s)),
              }})),
            }});
            const applyWithHook = (r, pollStartGen) => {{
              const ge = typeof window.HX.gridEditActive === 'function' ? window.HX.gridEditActive() : {{ gen: 0, inFlight: 0 }};
              const preserveStructure = ge.inFlight > 0 || (pollStartGen != null && pollStartGen !== ge.gen);
              for (const rt of (r.tracks || [])) {{
                const cur = uiTracks[rt.trackId];
                if (!cur) continue;
                cur.playingSlot = rt.playingSlot;
                if (preserveStructure) {{
                  const bySlot = {{}};
                  (rt.slots || []).forEach((s) => {{ bySlot[s.slot] = s; }});
                  for (const rk of Object.keys(cur.slots)) {{
                    const live = bySlot[+rk];
                    if (live && cur.slots[rk]) {{
                      cur.slots[rk].state = live.state;
                      cur.slots[rk].queued = !!live.queued;
                      cur.slots[rk].positionFraction = live.positionFraction || 0;
                    }}
                  }}
                }} else {{
                  cur.slots = {{}};
                  (rt.slots || []).forEach((s) => {{ cur.slots[s.slot] = Object.assign({{}}, s); }});
                }}
              }}
              window.HX.emit('cues');
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: true }}, pos: () => 4,
                $: (sel) => (sel === '#viewSession' ? viewEl : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: true, rows: 4, sr: 48000, sample: 96000,
                  columns: () => S.session.tracks,
                  tracks: uiTracks,
                  slot: (tid, n) => (uiTracks[tid] && uiTracks[tid].slots[n]) || null,
                  apply: applyWithHook,
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (tid === 'D' && n === 2 && !src.clear) await new Promise((r) => setTimeout(r, 1400));
                  if (src && src.clear) delete engineTracks[tid].slots[n];
                  else engineTracks[tid].slots[n] = {{ slot: n, empty: false, name: 'D0', regionId: 'd0', beats: 4, quantize: 'bar', state: 'stopped', queued: false, positionFraction: 0 }};
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name) => (name === 'cue_list' ? cloneCueList() : {{ ok: true }}),
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              const pollOnce = async () => {{
                const startGen = typeof window.HX.gridEditActive === 'function' ? window.HX.gridEditActive().gen : 0;
                const r = await window.HX.mcp.call('cue_list', {{}}, {{ quiet: true }});
                applyWithHook(r, startGen);
              }};
              const isPlayingDom = (key) => {{
                const el = viewEl.querySelector('[data-key="' + key + '"]');
                return !!(el && el.classList.contains('playing'));
              }};
              const editP = window.HX.moveOrCopySlot('D', 0, 'D', 2, false);
              await new Promise((r) => setTimeout(r, 150));
              const inFlightMid1 = typeof window.HX.gridEditActive === 'function' ? window.HX.gridEditActive().inFlight : 0;
              /* Mid-edit: launch A:0, stop B:0, advance C:0 positionFraction across 3 polls while 1.4s edit is STILL in flight */
              engineTracks.A.playingSlot = 0; engineTracks.A.slots[0].state = 'running';
              engineTracks.B.playingSlot = -1; engineTracks.B.slots[0].state = 'stopped';
              engineTracks.C.slots[0].positionFraction = 0.35;
              await pollOnce();
              const snap1 = {{ aDom: isPlayingDom('A:0'), bDom: isPlayingDom('B:0'), cFrac: uiTracks.C.slots[0].positionFraction }};

              await new Promise((r) => setTimeout(r, 350));
              engineTracks.C.slots[0].positionFraction = 0.60;
              await pollOnce();
              const snap2 = {{ aDom: isPlayingDom('A:0'), bDom: isPlayingDom('B:0'), cFrac: uiTracks.C.slots[0].positionFraction }};

              await new Promise((r) => setTimeout(r, 350));
              const inFlightMid3 = typeof window.HX.gridEditActive === 'function' ? window.HX.gridEditActive().inFlight : 0;
              engineTracks.C.slots[0].positionFraction = 0.85;
              await pollOnce();
              const snap3 = {{ aDom: isPlayingDom('A:0'), bDom: isPlayingDom('B:0'), cFrac: uiTracks.C.slots[0].positionFraction }};

              await editP;
              console.log(JSON.stringify({{ inFlightMid1, inFlightMid3, snap1, snap2, snap3 }}));
            }})();
            """
        )
        self.assertGreater(out["inFlightMid1"], 0)
        self.assertGreater(out["inFlightMid3"], 0)
        self.assertTrue(out["snap1"]["aDom"], "Track A playing light must turn ON during 1.4 s grid edit")
        self.assertFalse(out["snap1"]["bDom"], "Track B playing light must turn OFF during 1.4 s grid edit")
        self.assertAlmostEqual(out["snap1"]["cFrac"], 0.35)
        self.assertAlmostEqual(out["snap2"]["cFrac"], 0.60)
        self.assertAlmostEqual(out["snap3"]["cFrac"], 0.85)

    def test_r7_4_enqueue_cue_edit_watchdog_timeout_resyncs_and_ignores_late_reply(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const toasts = [];
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const S = {{
              session: {{
                id: 'r7-4-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: [{{ id: '312', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              }},
              scenes: [], launched: {{}}, history: [], future: [],
              ui: {{ view: 'session', selectedTrackId: '312', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const engineSlots = {{
              0: {{ slot: 0, empty: false, name: 'S0', regionId: 'r0', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
              1: {{ slot: 1, empty: false, name: 'S1', regionId: 'r1', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
            }};
            const uiSlots = {{
              0: Object.assign({{}}, engineSlots[0]),
              1: Object.assign({{}}, engineSlots[1]),
            }};
            let releaseHang = null;
            let clearedSlot0Calls = 0;
            let resyncCueListCalls = 0;
            let applyCalls = 0;
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => S.session.tracks,
                  tracks: {{ '312': {{ trackId: '312', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: uiSlots }} }},
                  slot: (tid, n) => (tid === '312' ? uiSlots[n] || null : null),
                  apply: (r) => {{
                    applyCalls++;
                    const tr = r && r.tracks && r.tracks[0];
                    if (!tr) return;
                    for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                    (tr.slots || []).forEach((s) => {{ uiSlots[s.slot] = Object.assign({{}}, s); }});
                  }},
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (tid === '312' && n === 3 && !src.clear) {{
                    /* Hanging RPC that resolves late (after watchdog timeout) */
                    await new Promise((r) => {{ releaseHang = r; }});
                    return {{ ok: true }};
                  }}
                  if (tid === '312' && n === 0 && src && src.clear) {{
                    clearedSlot0Calls++;
                    delete engineSlots[0];
                    return {{ ok: true }};
                  }}
                  if (src && src.clear) {{ delete engineSlots[n]; return {{ ok: true }}; }}
                  engineSlots[n] = {{ slot: n, empty: false, name: (src.props && src.props.name) || 'S1', regionId: src.regionId || 'r1', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name) => {{
                    if (name === 'cue_list') {{
                      resyncCueListCalls++;
                      return {{
                        rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
                        tracks: [{{ trackId: '312', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: Object.values(engineSlots).map((s) => Object.assign({{}}, s)) }}],
                      }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: (msg) => {{ toasts.push(String(msg)); }}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              const defaultTimeoutMs = window.HX.CUE_EDIT_TIMEOUT_MS;
              window.HX._cueEditTimeoutMs = 80;
              /* 1) Queue hung edit (0 -> 3) and a follow-up healthy edit (1 -> 4) */
              const hungP = window.HX.moveOrCopySlot('312', 0, '312', 3, false).then(
                (v) => ({{ rejected: false, val: v }}),
                (e) => ({{ rejected: true, timedOut: !!(e && e._hxEditTimedOut) }})
              );
              const nextP = window.HX.moveOrCopySlot('312', 1, '312', 4, false);
              /* Guard against the test itself hanging if watchdog is missing */
              const outcome = await Promise.race([
                Promise.all([hungP, nextP]).then(([r1, r2]) => ({{ completed: true, r1, r2 }})),
                new Promise((r) => setTimeout(() => r({{ completed: false }}), 300)),
              ]);
              const activeAfterQueue = window.HX.gridEditActive();
              const resyncCallsAfterTimeout = resyncCueListCalls;
              const toastsAfterTimeout = toasts.slice();
              /* 2) Now let the hung RPC finally reply LATE and verify it NEVER applies */
              if (releaseHang) releaseHang();
              await new Promise((r) => setTimeout(r, 40));
              console.log(JSON.stringify({{
                defaultTimeoutMs,
                outcome,
                activeAfterQueue,
                activeAfterLateReply: window.HX.gridEditActive(),
                resyncCallsAfterTimeout,
                applyCalls,
                toastsAfterTimeout,
                toastsAfterLateReply: toasts.slice(),
                clearedSlot0Calls,
                slot0StillPresent: !!(uiSlots[0] && uiSlots[0].regionId === 'r0'),
                slot3Empty: !uiSlots[3],
                slot4Moved: !!(uiSlots[4] && uiSlots[4].regionId === 'r1'),
                historyLabels: S.history.map((e) => e.label),
              }}));
            }})();
            """
        )
        self.assertEqual(out["defaultTimeoutMs"], 10000)
        self.assertTrue(out["outcome"]["completed"], "Watchdog must release hung edit and unblock queued edits")
        self.assertEqual(out["outcome"]["r1"], {"rejected": True, "timedOut": True})
        self.assertTrue(out["outcome"]["r2"])
        self.assertEqual(out["activeAfterQueue"]["inFlight"], 0)
        self.assertEqual(out["activeAfterLateReply"]["inFlight"], 0)
        self.assertGreaterEqual(out["resyncCallsAfterTimeout"], 1)
        self.assertGreaterEqual(out["applyCalls"], 1)
        self.assertIn("Couldn't finish that edit — the engine didn't answer", out["toastsAfterTimeout"])
        self.assertEqual(out["toastsAfterLateReply"], out["toastsAfterTimeout"], "Late reply must not emit extra error toasts")
        self.assertEqual(out["clearedSlot0Calls"], 0, "Late reply must NEVER send follow-up RPCs after timeout")
        self.assertTrue(out["slot0StillPresent"], "Late reply must NEVER clobber slot 0 after timeout")
        self.assertTrue(out["slot3Empty"], "Late reply must NEVER write slot 3 after timeout")
        self.assertTrue(out["slot4Moved"], "Queued edit behind timed-out edit must succeed")
        self.assertEqual(len(out["historyLabels"]), 1)
        self.assertIn("slot 5", out["historyLabels"][0])

    def test_r7_7_per_track_bta_keeps_scene_follow_alive_while_other_tracks_play(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const propCalls = [];
            const launchedScenes = [];
            const S = {{
              session: {{
                id: 'r7-7-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
                tracks: [
                  {{ id: '23271', name: 'Lead', kind: 'audio', clips: [] }},
                  {{ id: '130', name: 'Bass', kind: 'midi', clips: [] }},
                  {{ id: '312', name: 'Drums', kind: 'audio', clips: [] }},
                ],
                sceneFollowActions: {{}},
              }},
              scenes: [
                {{ name: 'S1', len: 4, slots: [{{ name: 'A' }}, {{ name: 'B' }}, {{ name: 'C' }}] }},
                {{ name: 'S2', len: 4, slots: [{{ name: 'A2' }}, {{ name: 'B2' }}, {{ name: 'C2' }}] }},
              ],
              launched: {{}},
              ui: {{ view: 'session', selectedTrackId: '23271' }},
            }};
            let engineAvailable = true;
            const tracks = {{
              '23271': {{
                trackId: '23271', playingSlot: 0,
                slots: {{
                  0: {{ slot: 0, empty: false, name: 'L0', beats: 4, state: 'running', followAction: 'again', followAction2: 'none' }},
                  1: {{ slot: 1, empty: false, name: 'L1', beats: 4, state: 'stopped', followAction: 'none', followAction2: 'none' }},
                }},
              }},
              '130': {{
                trackId: '130', playingSlot: 0,
                slots: {{
                  0: {{ slot: 0, empty: false, name: 'B0', beats: 4, state: 'running', followAction: 'next', followAction2: 'none' }},
                  1: {{ slot: 1, empty: false, name: 'B1', beats: 4, state: 'stopped', followAction: 'none', followAction2: 'none' }},
                }},
              }},
              '312': {{
                trackId: '312', playingSlot: 2,
                slots: {{
                  2: {{ slot: 2, empty: false, name: 'D2', beats: 4, state: 'running', followAction: 'none', followAction2: 'none' }},
                }},
              }},
            }};
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, T: {{ playing: true }}, pos: () => 0,
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => engineAvailable, rolling: true, rows: 4, sr: 48000, sample: 0,
                  tracks,
                  slot: (tid, n) => (tracks[tid] && tracks[tid].slots[n]) || null,
                  overridden: new Set(['23271', '130', '312']),
                  kick: () => {{}},
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name, args) => {{
                    if (name === 'cue_set_props') propCalls.push(JSON.parse(JSON.stringify(args)));
                    return {{ ok: true }};
                  }},
                  callBatch: async (calls) => {{
                    calls.forEach((c) => {{ if (c.name === 'cue_set_props') propCalls.push(JSON.parse(JSON.stringify(c.args))); }});
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                launchScene: (idx) => {{ launchedScenes.push(idx); }},
                stopAllClips: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, toast: () => {{}}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              getElementById: () => null, querySelector: () => null, querySelectorAll: () => [],
              addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            (async () => {{
              const L = window.HX.launch;
              L.setSceneFollowConfig(0, {{ enabled: true, bars: 1, actionA: 'next', chanceA: 100 }});

              /* 1) Engine mode: Scene 0 playing on 23271 & 130; per-track BTA on 23271 keeps Scene Follow alive */
              L.onSceneLaunched(0, {{ beat: 0 }});
              propCalls.length = 0;
              tracks['23271'].playingSlot = -1;
              tracks['23271'].slots[0].state = 'stopped';
              window.HX.cues.overridden.delete('23271');
              window.HX.emit('back-to-arrangement', {{ rolling: true, demo: false, trackId: '23271' }});
              await new Promise((r) => setTimeout(r, 10));
              const activeAfterFirstTrackBta = L.getActiveSceneFollow();
              const restored23271 = propCalls.some((c) => c.track_id === '23271' && c.slot === 0 && c.follow_action === 'again');
              const restored130Early = propCalls.some((c) => c.track_id === '130' && c.slot === 0 && c.follow_action === 'next');
              /* Scene Follow still fires onto Scene 1 while track 130 plays Scene 0 */
              L.tickSceneFollow(4.1);
              const firedAfterSingleBta = launchedScenes.slice();

              /* 2) Engine mode: only track 130 playing Scene 0 (track 312 plays Scene 2, a DIFFERENT scene);
                    per-track BTA on 130 leaves NO track playing Scene 0 -> cancels Scene Follow */
              tracks['130'].playingSlot = 0;
              tracks['130'].slots[0].state = 'running';
              tracks['130'].slots[0].followAction = 'next';
              L.onSceneLaunched(0, {{ beat: 4 }});
              propCalls.length = 0;
              tracks['130'].playingSlot = -1;
              tracks['130'].slots[0].state = 'stopped';
              window.HX.cues.overridden.delete('130');
              window.HX.emit('back-to-arrangement', {{ rolling: true, demo: false, trackId: '130' }});
              await new Promise((r) => setTimeout(r, 10));
              const activeAfterLastSceneTrackBta = L.getActiveSceneFollow();
              const restored130OnCancel = propCalls.some((c) => c.track_id === '130' && c.slot === 0 && c.follow_action === 'next');

              /* 3) Global BTA (no trackId) always cancels Scene Follow even while tracks are playing */
              tracks['130'].playingSlot = 0;
              tracks['130'].slots[0].state = 'running';
              L.onSceneLaunched(0, {{ beat: 8 }});
              window.HX.emit('back-to-arrangement', {{ rolling: true, demo: false }});
              const activeAfterGlobalBta = L.getActiveSceneFollow();

              /* 4) Demo mode: 2 tracks launched on Scene 0; BTA emits BEFORE S.launched[tid] is deleted (matching cues.js:1650) */
              engineAvailable = false;
              S.launched = {{ '23271': {{ scene: 0, startBeat: 0, len: 4 }}, '130': {{ scene: 0, startBeat: 0, len: 4 }} }};
              L.onSceneLaunched(0, {{ beat: 0 }});
              window.HX.emit('back-to-arrangement', {{ rolling: true, demo: true, trackId: '23271' }});
              delete S.launched['23271'];
              const demoActiveAfterFirstBta = L.getActiveSceneFollow();
              window.HX.emit('back-to-arrangement', {{ rolling: true, demo: true, trackId: '130' }});
              delete S.launched['130'];
              const demoActiveAfterLastBta = L.getActiveSceneFollow();

              console.log(JSON.stringify({{
                activeAfterFirstTrackBta: activeAfterFirstTrackBta ? activeAfterFirstTrackBta.sceneIdx : null,
                restored23271,
                restored130Early,
                firedAfterSingleBta,
                activeAfterLastSceneTrackBta,
                restored130OnCancel,
                activeAfterGlobalBta,
                demoActiveAfterFirstBta: demoActiveAfterFirstBta ? demoActiveAfterFirstBta.sceneIdx : null,
                demoActiveAfterLastBta,
              }}));
            }})();
            """
        )
        self.assertEqual(out["activeAfterFirstTrackBta"], 0, "Per-track BTA must keep Scene Follow active while track 130 still plays Scene 0")
        self.assertTrue(out["restored23271"], "Per-track BTA must restore suppressed clip follow action for returned track")
        self.assertFalse(out["restored130Early"], "Per-track BTA must NOT restore suppressed clip follow action for still-playing track")
        self.assertEqual(out["firedAfterSingleBta"], [1], "Scene Follow chain must still fire to Scene 1")
        self.assertIsNone(out["activeAfterLastSceneTrackBta"], "Cancelling the last track playing Scene 0 must cancel Scene Follow even if another track plays Scene 2")
        self.assertTrue(out["restored130OnCancel"])
        self.assertIsNone(out["activeAfterGlobalBta"])
        self.assertEqual(out["demoActiveAfterFirstBta"], 0)
        self.assertIsNone(out["demoActiveAfterLastBta"])


class TestRound9Fixes(unittest.TestCase):
    """Round 9 regressions: R8-3 inactivity watchdog, R8-2 timeout rejection in store.js,
    R8-4 abandoned edit authoritative resync, and R8-5 Web Locks cross-tab serialization."""

    def test_r8_3_inactivity_watchdog_allows_16s_healthy_multi_slot_edit(self):
        out = _run_node(
            f"""
            /* Deterministic virtual clock so we test the REAL 10,000 ms timeout and a REAL 16,000 ms
               healthy 4-clip duplicateScene(0) (4 clips x 4,000 ms each) without sleeping 16 wall seconds. */
            let nowMs = 0;
            let nextTimerId = 1;
            const timers = new Map();
            const origSetTimeout = global.setTimeout;
            const origClearTimeout = global.clearTimeout;
            global.setTimeout = (fn, ms, ...args) => {{
              const id = nextTimerId++;
              timers.set(id, {{ id, at: nowMs + Math.max(0, Number(ms) || 0), fn, args }});
              return id;
            }};
            global.clearTimeout = (id) => {{ timers.delete(id); }};
            Date.now = () => nowMs;
            const flushMicrotasks = async () => {{
              for (let i = 0; i < 40; i++) await Promise.resolve();
            }};
            const advanceClockTo = async (targetMs) => {{
              await flushMicrotasks();
              while (true) {{
                let soonest = null;
                for (const t of timers.values()) {{
                  if (t.at <= targetMs && (!soonest || t.at < soonest.at || (t.at === soonest.at && t.id < soonest.id))) soonest = t;
                }}
                if (!soonest) break;
                timers.delete(soonest.id);
                nowMs = soonest.at;
                soonest.fn(...soonest.args);
                await flushMicrotasks();
              }}
              nowMs = Math.max(nowMs, targetMs);
              await flushMicrotasks();
            }};

            const listeners = {{}};
            const toasts = [];
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const tids = ['t1', 't2', 't3', 't4'];
            const S = {{
              session: {{
                id: 'r8-3-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
                master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                tracks: tids.map((id) => ({{ id, name: 'Track ' + id, kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }})),
              }},
              scenes: [], launched: {{}}, history: [], future: [],
              ui: {{ view: 'session', selectedTrackId: 't1', clipId: null }},
            }};
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const engineTracks = {{}};
            const uiTracks = {{}};
            for (const tid of tids) {{
              engineTracks[tid] = {{ trackId: tid, name: 'Track ' + tid, dataType: 'audio', playingSlot: -1, slots: {{ 0: {{ slot: 0, empty: false, name: tid + '_c0', regionId: tid + '_r0', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }} }} }};
              uiTracks[tid] = JSON.parse(JSON.stringify(engineTracks[tid]));
            }}
            let stallRpc = false;
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                S, h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => S.session.tracks,
                  tracks: uiTracks,
                  slot: (tid, n) => (uiTracks[tid] && uiTracks[tid].slots[n]) || null,
                  apply: (r) => {{
                    for (const rt of (r && r.tracks) || []) {{
                      if (!uiTracks[rt.trackId]) continue;
                      uiTracks[rt.trackId].slots = {{}};
                      (rt.slots || []).forEach((s) => {{ uiTracks[rt.trackId].slots[s.slot] = Object.assign({{}}, s); }});
                    }}
                  }},
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (stallRpc) return new Promise(() => {{}});
                  /* Healthy slow audio engine: 4,000 ms per clip (4 clips = 16,000 ms > 10,000 ms) */
                  await new Promise((r) => setTimeout(r, 4000));
                  if (src && src.clear) delete engineTracks[tid].slots[n];
                  else engineTracks[tid].slots[n] = {{ slot: n, empty: false, name: (src.props && src.props.name) || tid + '_dup', regionId: src.regionId || tid + '_r0', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name) => {{
                    if (name === 'cue_list') {{
                      return {{
                        rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
                        tracks: tids.map((tid) => ({{ trackId: tid, name: 'Track ' + tid, dataType: 'audio', playingSlot: -1, slots: Object.values(engineTracks[tid].slots).map((s) => Object.assign({{}}, s)) }})),
                      }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: (msg) => {{ toasts.push(String(msg)); }}, info: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              /* 1) Healthy 16-second 4-clip duplicateScene(0): 4 x 4,000 ms must NOT time out */
              let dupDone = false, dupOk = null, dupErr = null, dupFinishedAt = null;
              const dupP = window.HX.duplicateScene(0).then((ok) => {{ dupDone = true; dupOk = ok; dupFinishedAt = nowMs; }}, (err) => {{ dupDone = true; dupErr = String(err && err.message || err); dupFinishedAt = nowMs; }});
              await advanceClockTo(17000);
              await dupP;
              const allFourDuplicated = tids.every((tid) => !!(engineTracks[tid].slots[1] && !engineTracks[tid].slots[1].empty));
              const historyAfterDup = S.history.length;
              const timeoutToastsAfterDup = toasts.filter((m) => m.includes("Couldn't finish")).length;

              /* 2) Truly hung single RPC (> 10,000 ms inactivity) MUST still time out at +10,000 ms */
              stallRpc = true;
              const hangStart = nowMs;
              let hangSettled = false, hangTimedOut = false, hangFinishedAt = null;
              const hangP = window.HX.moveOrCopySlot('t1', 0, 't1', 5, false).then(
                (ok) => {{ hangSettled = true; hangTimedOut = (ok === false); hangFinishedAt = nowMs; }},
                (err) => {{ hangSettled = true; hangTimedOut = !!(err && err._hxEditTimedOut); hangFinishedAt = nowMs; }}
              );
              await advanceClockTo(hangStart + 9999);
              const stillRunningAt9999 = !hangSettled;
              await advanceClockTo(hangStart + 10050);
              await hangP;

              global.setTimeout = origSetTimeout;
              global.clearTimeout = origClearTimeout;
              console.log(JSON.stringify({{
                dupDone, dupOk, dupErr, dupFinishedAt,
                allFourDuplicated, historyAfterDup, timeoutToastsAfterDup,
                stillRunningAt9999, hangSettled, hangTimedOut,
                hangElapsed: hangFinishedAt != null ? (hangFinishedAt - hangStart) : null,
                timeoutToastsAfterHang: toasts.filter((m) => m.includes("Couldn't finish")).length,
              }}));
            }})();
            """
        )
        self.assertTrue(out["dupDone"])
        self.assertIsNone(out["dupErr"])
        self.assertTrue(out["dupOk"], f"16 s healthy 4-clip duplicate must NOT falsely time out: {out}")
        self.assertEqual(out["dupFinishedAt"], 16000)
        self.assertTrue(out["allFourDuplicated"])
        self.assertEqual(out["historyAfterDup"], 1)
        self.assertEqual(out["timeoutToastsAfterDup"], 0)
        self.assertTrue(out["stillRunningAt9999"], "Must not time out before 10 s of inactivity")
        self.assertTrue(out["hangSettled"])
        self.assertTrue(out["hangTimedOut"])
        self.assertGreaterEqual(out["hangElapsed"], 10000)
        self.assertEqual(out["timeoutToastsAfterHang"], 1)

    def test_r8_2_timed_out_edit_undo_redo_reject_and_preserve_history(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const toasts = [];
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const engineSlots = {{
              0: {{ slot: 0, empty: false, name: 'Drums 1', regionId: 'r0', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
            }};
            const uiSlots = {{ 0: Object.assign({{}}, engineSlots[0]) }};
            let hangCueSetClip = false;
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => window.HX.S.session.tracks,
                  tracks: {{ '130': {{ trackId: '130', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: uiSlots }} }},
                  slot: (tid, n) => (tid === '130' ? uiSlots[n] || null : null),
                  apply: (r) => {{
                    const tr = r && r.tracks && r.tracks[0];
                    if (!tr) return;
                    for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                    (tr.slots || []).forEach((s) => {{ uiSlots[s.slot] = Object.assign({{}}, s); }});
                  }},
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (hangCueSetClip) return new Promise(() => {{}});
                  if (src && src.clear) {{ delete engineSlots[n]; return {{ ok: true }}; }}
                  engineSlots[n] = {{ slot: n, empty: false, name: (src.props && src.props.name) || 'Drums 1', regionId: src.regionId || 'r0', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name) => {{
                    if (name === 'cue_list') {{
                      return {{
                        rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
                        tracks: [{{ trackId: '130', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: Object.values(engineSlots).map((s) => Object.assign({{}}, s)) }}],
                      }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: (msg) => {{ toasts.push(String(msg)); }}, info: () => {{}}, log: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            require({json.dumps(str(JS / "store.js"))});
            window.HX.S.session = {{
              id: 'r8-2-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
              master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
              tracks: [{{ id: '130', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              returns: [],
            }};
            window.HX.S.ui.view = 'session';
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              window.HX._cueEditTimeoutMs = 60;
              let undoneCount = 0, redoneCount = 0;
              window.HX.on('undone', () => {{ undoneCount++; }});
              window.HX.on('redone', () => {{ redoneCount++; }});

              /* 1) Timed-out forward edit MUST reject with _hxEditTimedOut */
              hangCueSetClip = true;
              toasts.length = 0;
              let fwdRejected = false, fwdTimedOutFlag = false;
              try {{
                await window.HX.moveOrCopySlot('130', 0, '130', 3, true);
              }} catch (err) {{
                fwdRejected = true;
                fwdTimedOutFlag = !!(err && err._hxEditTimedOut);
              }}
              const fwdToasts = toasts.slice();

              /* 2) Valid copy pushes 1 history entry */
              hangCueSetClip = false;
              await window.HX.moveOrCopySlot('130', 0, '130', 5, true);
              const histBeforeUndo = window.HX.S.history.length;

              /* 3) Timed-out HX.undo() MUST leave S.history/S.future untouched, skip 'undone' & "Undo:" toast */
              hangCueSetClip = true;
              toasts.length = 0;
              await window.HX.undo();
              const afterTimedOutUndo = {{
                histLen: window.HX.S.history.length,
                futLen: window.HX.S.future.length,
                undoneCount,
                toasts: toasts.slice(),
                slot5StillPresent: !!engineSlots[5],
              }};

              /* 4) Let Undo succeed, then time out HX.redo() */
              hangCueSetClip = false;
              await window.HX.undo();
              hangCueSetClip = true;
              toasts.length = 0;
              await window.HX.redo();
              const afterTimedOutRedo = {{
                histLen: window.HX.S.history.length,
                futLen: window.HX.S.future.length,
                redoneCount,
                toasts: toasts.slice(),
              }};

              console.log(JSON.stringify({{
                fwdRejected, fwdTimedOutFlag, fwdToasts,
                histBeforeUndo, afterTimedOutUndo, afterTimedOutRedo,
              }}));
            }})();
            """
        )
        self.assertTrue(out["fwdRejected"], "Timed-out edit must REJECT, not resolve false")
        self.assertTrue(out["fwdTimedOutFlag"])
        self.assertIn("Couldn't finish that edit — the engine didn't answer", out["fwdToasts"])
        self.assertEqual(out["histBeforeUndo"], 1)
        self.assertEqual(out["afterTimedOutUndo"]["histLen"], 1, "Timed-out undo must leave S.history untouched")
        self.assertEqual(out["afterTimedOutUndo"]["futLen"], 0, "Timed-out undo must leave S.future untouched")
        self.assertEqual(out["afterTimedOutUndo"]["undoneCount"], 0, "Timed-out undo must NOT emit 'undone'")
        self.assertEqual(out["afterTimedOutUndo"]["toasts"], ["Couldn't finish that edit — the engine didn't answer"])
        self.assertTrue(out["afterTimedOutUndo"]["slot5StillPresent"])
        self.assertEqual(out["afterTimedOutRedo"]["histLen"], 0, "Timed-out redo must leave S.history untouched")
        self.assertEqual(out["afterTimedOutRedo"]["futLen"], 1, "Timed-out redo must leave S.future untouched")
        self.assertEqual(out["afterTimedOutRedo"]["redoneCount"], 0, "Timed-out redo must NOT emit 'redone'")
        self.assertEqual(out["afterTimedOutRedo"]["toasts"], ["Couldn't finish that edit — the engine didn't answer"])

    def test_r8_4_abandoned_edit_resyncs_authoritatively_after_late_reply_and_undo(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const toasts = [];
            const storage = {{}};
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: (sel) => {{
                  const m = /^\\[data-key="([^"]+)"\\]$/.exec(sel);
                  if (!m) return null;
                  const walk = (n) => {{
                    if (n.dataset && n.dataset.key === m[1]) return n;
                    for (const k of (n.kids || [])) {{ const f = walk(k); if (f) return f; }}
                    return null;
                  }};
                  return walk(el);
                }},
                querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              if (attrs && typeof attrs === 'object' && !Array.isArray(attrs) && !attrs.tagName) {{
                for (const [k, v] of Object.entries(attrs)) {{
                  if (k === 'dataset' && v && typeof v === 'object') Object.assign(el.dataset, v);
                  else if (k.startsWith('data-')) el.setAttribute(k, v);
                }}
              }} else if (attrs !== undefined) {{
                children = [attrs, ...children];
              }}
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const engineSlots = {{
              0: {{ slot: 0, empty: false, name: 'Drums 1', regionId: 'r0', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
            }};
            const uiSlots = {{ 0: Object.assign({{}}, engineSlots[0]) }};
            let hangSlot6LateMs = 0;
            let hangProps = false;
            let hangNeverResolve = false;
            let cueListCalls = 0;
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => window.HX.S.session.tracks,
                  tracks: {{ '130': {{ trackId: '130', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: uiSlots }} }},
                  slot: (tid, n) => (tid === '130' ? uiSlots[n] || null : null),
                  apply: (r) => {{
                    const tr = r && r.tracks && r.tracks[0];
                    if (!tr) return;
                    for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                    (tr.slots || []).forEach((s) => {{ if (!s.empty) uiSlots[s.slot] = Object.assign({{}}, s); }});
                  }},
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (hangNeverResolve) return new Promise(() => {{}});
                  if (tid === '130' && n === 6 && !src.clear && hangSlot6LateMs > 0) {{
                    await new Promise((r) => setTimeout(r, hangSlot6LateMs));
                    /* Engine finishes LATE (+350 ms after timeout) and actually writes slot 6! */
                    engineSlots[6] = {{ slot: 6, empty: false, name: (src.props && src.props.name) || 'Drums 1', regionId: 'r6_late', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
                    return {{ ok: true, regionId: 'r6_late' }};
                  }}
                  if (src && src.clear) {{ delete engineSlots[n]; return {{ ok: true }}; }}
                  engineSlots[n] = {{ slot: n, empty: false, name: (src.props && src.props.name) || 'Drums 1', regionId: src.regionId || 'r0', beats: 4, quantize: (src.props && src.props.quantize) || 'bar', launchStyle: (src.props && src.props.launch_style) || 'retrigger', state: 'stopped' }};
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name, args) => {{
                    if (name === 'cue_set_props') {{
                      if (hangProps) return new Promise(() => {{}});
                      if (engineSlots[args.slot]) {{
                        if (args.quantize !== undefined) engineSlots[args.slot].quantize = args.quantize;
                        if (args.launch_style !== undefined) engineSlots[args.slot].launchStyle = args.launch_style;
                      }}
                      return {{ ok: true }};
                    }}
                    if (name === 'cue_list') {{
                      cueListCalls++;
                      return {{
                        rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
                        tracks: [{{ trackId: '130', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: Object.values(engineSlots).map((s) => Object.assign({{}}, s)) }}],
                      }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: (msg) => {{ toasts.push(String(msg)); }}, info: () => {{}}, log: () => {{}},
              }},
              localStorage: {{
                getItem: (k) => (Object.prototype.hasOwnProperty.call(storage, k) ? storage[k] : null),
                setItem: (k, v) => {{ storage[k] = String(v); }},
              }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            require({json.dumps(str(JS / "store.js"))});
            window.HX.S.session = {{
              id: 'r8-4-s', name: 'r8-4-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
              master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
              tracks: [{{ id: '130', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              returns: [],
            }};
            window.HX.S.ui.view = 'session';
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              const abandonMaxDefault = window.HX.ABANDON_RESYNC_MAX_MS;
              window.HX._cueEditTimeoutMs = 80;
              window.HX._abandonResyncMaxMs = 120;

              /* 1) Valid Edit 1: Copy 130:0 -> 130:5, set per-slot quantize & launch mode on 130:5 */
              await window.HX.moveOrCopySlot('130', 0, '130', 5, true);
              await window.HX.launch.setSlotQuantize('130', 5, 'eighth');
              await window.HX.launch.setSlotLaunchMode('130', 5, 'gate');
              /* Seed a stale quantize entry on empty slot 6 that no longer matches engine after late write */
              await window.HX.launch.setSlotQuantize('130', 6, 'sixteenth');

              /* 2) Edit 2: Move 130:5 -> 130:6 times out at 80 ms, then engine resolves LATE (+350 ms after timeout = 430 ms) */
              hangSlot6LateMs = 430;
              let edit2TimedOut = false;
              try {{
                await window.HX.moveOrCopySlot('130', 5, '130', 6, false);
              }} catch (err) {{
                edit2TimedOut = !!(err && err._hxEditTimedOut);
              }}
              const histAfterAbandon = window.HX.S.history.length;
              /* Wait past +350 ms late reply so post-abandon resync runs */
              await new Promise((r) => setTimeout(r, 420));
              const engAfterLate = Object.keys(engineSlots).map(Number).sort((a, b) => a - b);
              const uiAfterLate = Object.keys(uiSlots).map(Number).sort((a, b) => a - b);
              const slot6QuantAfterLate = window.HX.launch.getSlotQuantize('130', 6);

              /* 3) Now Undo Edit 1 (Copy 130:0 -> 130:5): Engine & UI must stay in sync with ZERO invisible ghost clips */
              await window.HX.undo();
              const engAfterUndo = Object.keys(engineSlots).map(Number).sort((a, b) => a - b);
              const uiAfterUndo = Object.keys(uiSlots).map(Number).sort((a, b) => a - b);

              /* 4) Timed-out setEmptyStopButton must NOT leave stale noStopSlots in memory, DOM, or localStorage */
              hangProps = true;
              let noStopTimedOut = false;
              try {{
                await window.HX.setEmptyStopButton('130', 4, true);
              }} catch (err) {{
                noStopTimedOut = !!(err && err._hxEditTimedOut);
              }}
              hangProps = false;
              const persistedRaw = storage['hx.sessionGrid.r8-4-s'];
              const persistedNoStop = persistedRaw ? (JSON.parse(persistedRaw).noStop || []) : [];
              const domSlot4 = viewEl.querySelector('[data-key="130:4"]');
              const domSlot4HasNoStop = !!(domSlot4 && domSlot4.classList.contains('no-stop'));

              /* 5) Never-resolving RPC triggers 30 s max fallback resync (120 ms in test) */
              hangNeverResolve = true;
              const callsBeforeNever = cueListCalls;
              try {{
                await window.HX.moveOrCopySlot('130', 0, '130', 2, true);
              }} catch (_) {{}}
              const callsRightAfterTimeout = cueListCalls;
              await new Promise((r) => setTimeout(r, 160));
              const callsAfterFallback = cueListCalls;
              hangNeverResolve = false;

              console.log(JSON.stringify({{
                abandonMaxDefault,
                edit2TimedOut,
                histAfterAbandon,
                engAfterLate,
                uiAfterLate,
                slot6QuantAfterLate,
                engAfterUndo,
                uiAfterUndo,
                noStopTimedOut,
                persistedNoStop,
                domSlot4HasNoStop,
                fallbackResyncFired: callsAfterFallback > callsRightAfterTimeout,
                callsBeforeNever, callsRightAfterTimeout, callsAfterFallback,
              }}));
            }})();
            """
        )
        self.assertEqual(out["abandonMaxDefault"], 30000)
        self.assertTrue(out["edit2TimedOut"])
        self.assertEqual(out["histAfterAbandon"], 1, "Abandoned edit must drop its undo entry")
        self.assertEqual(out["engAfterLate"], [0, 5, 6])
        self.assertEqual(out["uiAfterLate"], [0, 5, 6], "Late-resolved slot 6 MUST appear in UI (no ghost clip)")
        self.assertNotEqual(out["slot6QuantAfterLate"], "sixteenth", "Stale launch map on changed slot 6 must be rebuilt from engine")
        self.assertEqual(out["engAfterUndo"], out["uiAfterUndo"], "Engine and UI must agree after Undo following late reply")
        self.assertEqual(out["engAfterUndo"], [0, 6])
        self.assertTrue(out["noStopTimedOut"])
        self.assertEqual(out["persistedNoStop"], [], "Abandoned setEmptyStopButton must rebuild noStopSlots from engine")
        self.assertFalse(out["domSlot4HasNoStop"], "DOM must not keep stale .no-stop after timeout resync")
        self.assertTrue(out["fallbackResyncFired"], "30 s max fallback resync must fire when late RPC never settles")

    def test_r8_5_two_tabs_serialize_edits_via_web_locks_without_losing_clips(self):
        out = _run_node(
            f"""
            const fs = require('fs');
            const vm = require('vm');
            const clipsSrc = fs.readFileSync({json.dumps(str(JS / "clips.js"))}, 'utf8');

            /* Shared exclusive Web Locks mock across Tab A and Tab B */
            const lockQueues = new Map();
            const lockNamesUsed = [];
            let activeLockHolders = 0;
            let maxLockHolders = 0;
            const sharedLocks = {{
              request: (name, optsOrCb, maybeCb) => {{
                const cb = typeof optsOrCb === 'function' ? optsOrCb : maybeCb;
                lockNamesUsed.push(name);
                const prev = lockQueues.get(name) || Promise.resolve();
                let releaseNext;
                const gate = new Promise((r) => {{ releaseNext = r; }});
                lockQueues.set(name, prev.then(() => gate));
                return prev.then(async () => {{
                  activeLockHolders++;
                  if (activeLockHolders > maxLockHolders) maxLockHolders = activeLockHolders;
                  try {{
                    return await cb({{ name, mode: 'exclusive' }});
                  }} finally {{
                    activeLockHolders--;
                    releaseNext();
                  }}
                }});
              }},
            }};

            /* Shared simulated Engine state */
            const engineSlots = {{}};
            const resetEngine = () => {{
              for (const k of Object.keys(engineSlots)) delete engineSlots[k];
              engineSlots[0] = {{ slot: 0, empty: false, name: 'Guitar A', regionId: 'ga', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
              engineSlots[1] = {{ slot: 1, empty: false, name: 'Guitar B', regionId: 'gb', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
              engineSlots[2] = {{ slot: 2, empty: false, name: 'Guitar C', regionId: 'gc', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
              engineSlots[3] = {{ slot: 3, empty: false, name: 'Guitar D', regionId: 'gd', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
            }};
            let concurrentRpcCount = 0;
            let maxConcurrentRpcs = 0;
            const makeTab = (tabId, withWebLocks) => {{
              const listeners = {{}};
              const mkEl = (tag, cls) => {{
                const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
                const ds = {{}}, kids = [];
                const el = {{
                  tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                  style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                  classList: {{
                    add: (...cs) => cs.forEach((c) => set.add(c)),
                    remove: (...cs) => cs.forEach((c) => set.delete(c)),
                    toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                    contains: (c) => set.has(c),
                  }},
                  setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                  getAttribute: () => null,
                  append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                  appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                  replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                  addEventListener: () => {{}}, removeEventListener: () => {{}},
                  querySelector: () => null, querySelectorAll: () => [],
                  closest: () => null, contains: () => false, focus: () => {{}},
                }};
                return el;
              }};
              const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
              viewEl.append(gridEl, stripEl, qbarWrap);
              const uiSlots = {{}};
              const syncUiFromEngine = () => {{
                for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                for (const k of Object.keys(engineSlots)) uiSlots[k] = Object.assign({{}}, engineSlots[k]);
              }};
              syncUiFromEngine();
              const S = {{
                session: {{
                  id: 'r8-5-s', name: 'r8-5-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
                  master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                  tracks: [{{ id: '23271', name: 'Guitar', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
                  returns: [],
                }},
                scenes: [], launched: {{}}, history: [], future: [],
                ui: {{ view: 'session', selectedTrackId: '23271', clipId: null }},
              }};
              const h = (tagSpec, attrs, ...children) => {{
                const parts = String(tagSpec || 'div').split('.');
                const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
                const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
                flat(children);
                return el;
              }};
              const tabCueListReads = [];
              const HX = {{
                S, h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => S.session.tracks,
                  tracks: {{ '23271': {{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: uiSlots }} }},
                  slot: (tid, n) => (tid === '23271' ? uiSlots[n] || null : null),
                  apply: (r) => {{
                    const tr = r && r.tracks && r.tracks[0];
                    if (!tr) return;
                    for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                    (tr.slots || []).forEach((s) => {{ if (!s.empty) uiSlots[s.slot] = Object.assign({{}}, s); }});
                  }},
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  concurrentRpcCount++;
                  if (concurrentRpcCount > maxConcurrentRpcs) maxConcurrentRpcs = concurrentRpcCount;
                  await new Promise((r) => setTimeout(r, 12));
                  try {{
                    if (src && src.clear) {{ delete engineSlots[n]; return {{ ok: true }}; }}
                    engineSlots[n] = {{ slot: n, empty: false, name: (src.props && src.props.name) || 'Clip', regionId: src.regionId || 'r', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
                    return {{ ok: true }};
                  }} finally {{
                    concurrentRpcCount--;
                  }}
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name) => {{
                    if (name === 'cue_list') {{
                      tabCueListReads.push(tabId);
                      return {{
                        rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
                        tracks: [{{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: Object.values(engineSlots).map((s) => Object.assign({{}}, s)) }}],
                      }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: () => {{}}, info: () => {{}},
              }};
              const win = {{ addEventListener: () => {{}}, removeEventListener: () => {{}}, HX, localStorage: {{ getItem: () => null, setItem: () => {{}} }} }};
              const doc = {{
                head: {{ appendChild: () => {{}} }},
                body: mkEl('body', ''), documentElement: mkEl('html', ''),
                getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
                querySelector: () => null, querySelectorAll: () => [],
                createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
              }};
              const ctx = vm.createContext({{
                window: win, document: doc, localStorage: win.localStorage,
                navigator: withWebLocks ? {{ locks: sharedLocks }} : {{}},
                setTimeout, clearTimeout, setInterval, clearInterval, Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Date, Error, RegExp, console,
              }});
              vm.runInContext(clipsSrc, ctx);
              HX.mountSession();
              return {{ HX, uiSlots, syncUiFromEngine, tabCueListReads }};
            }};

            (async () => {{
              /* Scenario 1 (Exact Hunt D2): Tab A insertScene(0) + Tab B moveOrCopySlot(0->4) concurrently */
              resetEngine();
              const tabA = makeTab('A', true);
              const tabB = makeTab('B', true);
              await Promise.all([
                tabA.HX.insertScene(0),
                tabB.HX.moveOrCopySlot('23271', 0, '23271', 4, false),
              ]);
              const s1Regions = Object.values(engineSlots).map((s) => s.regionId).sort();
              const s1MaxConc = maxConcurrentRpcs;

              /* Scenario 2: Tab A insertScene(0) + Tab B moveOrCopySlot(2->6) concurrently (both apply!) */
              resetEngine();
              tabA.syncUiFromEngine(); tabB.syncUiFromEngine();
              maxConcurrentRpcs = 0;
              await Promise.all([
                tabA.HX.insertScene(0),
                tabB.HX.moveOrCopySlot('23271', 2, '23271', 6, false),
              ]);
              const s2Regions = Object.values(engineSlots).map((s) => s.regionId).sort();
              const s2MaxConc = maxConcurrentRpcs;
              const tabBReadCueListBeforeEdit = tabB.tabCueListReads.length > 0;

              /* Scenario 3: Fallback when navigator.locks is missing (in-tab queue still serializes!) */
              resetEngine();
              maxConcurrentRpcs = 0;
              const tabC = makeTab('C', false);
              await Promise.all([
                tabC.HX.insertScene(0),
                tabC.HX.moveOrCopySlot('23271', 1, '23271', 6, false),
              ]);
              const s3Regions = Object.values(engineSlots).map((s) => s.regionId).sort();
              const s3MaxConc = maxConcurrentRpcs;

              console.log(JSON.stringify({{
                lockNamesUsed: Array.from(new Set(lockNamesUsed)),
                maxLockHolders,
                s1Regions, s1MaxConc,
                s2Regions, s2MaxConc,
                tabBReadCueListBeforeEdit,
                s3Regions, s3MaxConc,
              }}));
            }})();
            """
        )
        self.assertEqual(out["lockNamesUsed"], ["hx-grid-edit"])
        self.assertEqual(out["maxLockHolders"], 1)
        self.assertEqual(out["s1MaxConc"], 1, "Two tabs must never execute cue_set_clip concurrently")
        self.assertEqual(out["s1Regions"], ["ga", "gb", "gc", "gd"], "Hunt D2 concurrent two-tab edit must lose ZERO clips")
        self.assertEqual(out["s2MaxConc"], 1)
        self.assertEqual(out["s2Regions"], ["ga", "gb", "gc", "gd"], "Concurrent two-tab edits that both apply must lose ZERO clips")
        self.assertTrue(out["tabBReadCueListBeforeEdit"], "Tab B must re-read cue_list after acquiring lock")
        self.assertEqual(out["s3MaxConc"], 1, "Fallback in-tab queue must still serialize when navigator.locks is missing")
        self.assertEqual(out["s3Regions"], ["ga", "gb", "gc", "gd"])


class TestRound10Fixes(unittest.TestCase):
    """Round 10 regressions: R9-1 cross-tab clip loss (with bg polls & without Web Locks),
    R9-2 Undo/Redo during in-flight grid edit, R9-5 per-field metadata gen on abandon resync,
    and R9-8 unhandled rejections on fire-and-forget enqueueCueEdit callers."""

    def test_r9_1_cross_tab_guitar_d_no_loss_with_background_polls_and_without_web_locks(self):
        out = _run_node(
            f"""
            const fs = require('fs');
            const vm = require('vm');
            const clipsSrc = fs.readFileSync({json.dumps(str(JS / "clips.js"))}, 'utf8');

            /* Shared exclusive Web Locks mock */
            const lockQueues = new Map();
            const sharedLocks = {{
              request: (name, optsOrCb, maybeCb) => {{
                const cb = typeof optsOrCb === 'function' ? optsOrCb : maybeCb;
                const prev = lockQueues.get(name) || Promise.resolve();
                let releaseNext;
                const gate = new Promise((r) => {{ releaseNext = r; }});
                lockQueues.set(name, prev.then(() => gate));
                return prev.then(async () => {{
                  try {{ return await cb({{ name, mode: 'exclusive' }}); }}
                  finally {{ releaseNext(); }}
                }});
              }},
            }};

            /* Shared localStorage across tabs (simulating LAN HTTP without navigator.locks) */
            const sharedStore = {{}};
            const storageListeners = [];
            const makeSharedStorage = () => ({{
              getItem: (k) => (Object.prototype.hasOwnProperty.call(sharedStore, k) ? sharedStore[k] : null),
              setItem: (k, v) => {{
                sharedStore[k] = String(v);
                storageListeners.forEach((fn) => fn({{ key: k, newValue: String(v) }}));
              }},
              removeItem: (k) => {{
                delete sharedStore[k];
                storageListeners.forEach((fn) => fn({{ key: k, newValue: null }}));
              }},
            }});

            const engineSlots = {{}};
            const resetEngine = () => {{
              for (const k of Object.keys(engineSlots)) delete engineSlots[k];
              engineSlots[0] = {{ slot: 0, empty: false, name: 'Guitar A', regionId: 'ga', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
              engineSlots[1] = {{ slot: 1, empty: false, name: 'Guitar B', regionId: 'gb', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
              engineSlots[2] = {{ slot: 2, empty: false, name: 'Guitar C', regionId: 'gc', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
              engineSlots[3] = {{ slot: 3, empty: false, name: 'Guitar D', regionId: 'gd', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
            }};

            let onEngineWrite = null;
            const makeTab = (tabId, withWebLocks) => {{
              const listeners = {{}};
              const toasts = [];
              const mkEl = (tag, cls) => {{
                const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
                const ds = {{}}, kids = [];
                const el = {{
                  tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                  style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                  classList: {{
                    add: (...cs) => cs.forEach((c) => set.add(c)),
                    remove: (...cs) => cs.forEach((c) => set.delete(c)),
                    toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                    contains: (c) => set.has(c),
                  }},
                  setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                  getAttribute: () => null,
                  append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                  appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                  replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                  addEventListener: () => {{}}, removeEventListener: () => {{}},
                  querySelector: () => null, querySelectorAll: () => [],
                  closest: () => null, contains: () => false, focus: () => {{}},
                }};
                return el;
              }};
              const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
              viewEl.append(gridEl, stripEl, qbarWrap);
              const uiSlots = {{}};
              const syncUiFromEngine = () => {{
                for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                for (const k of Object.keys(engineSlots)) uiSlots[k] = Object.assign({{}}, engineSlots[k]);
              }};
              syncUiFromEngine();
              const S = {{
                session: {{
                  id: 'r9-1-s', name: 'r9-1-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
                  master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                  tracks: [{{ id: '23271', name: 'Guitar', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
                  returns: [],
                }},
                scenes: [], launched: {{}}, history: [], future: [],
                ui: {{ view: 'session', selectedTrackId: '23271', clipId: null }},
              }};
              const h = (tagSpec, attrs, ...children) => {{
                const parts = String(tagSpec || 'div').split('.');
                const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
                const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
                flat(children);
                return el;
              }};
              const HX = {{
                S, h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => S.session.tracks,
                  tracks: {{ '23271': {{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: uiSlots }} }},
                  slot: (tid, n) => (tid === '23271' ? uiSlots[n] || null : null),
                  apply: (r) => {{
                    const tr = r && r.tracks && r.tracks[0];
                    if (!tr) return;
                    for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                    (tr.slots || []).forEach((s) => {{ if (!s.empty) uiSlots[s.slot] = Object.assign({{}}, s); }});
                  }},
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  await new Promise((r) => setTimeout(r, 15));
                  if (src && src.clear) delete engineSlots[n];
                  else engineSlots[n] = {{ slot: n, empty: false, name: (src.props && src.props.name) || 'Clip', regionId: src.regionId || 'r', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
                  if (onEngineWrite) onEngineWrite();
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name) => {{
                    if (name === 'cue_list') {{
                      return {{
                        rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
                        tracks: [{{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: Object.values(engineSlots).map((s) => Object.assign({{}}, s)) }}],
                      }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: (msg) => {{ toasts.push(String(msg)); }}, info: () => {{}},
              }};
              const ls = makeSharedStorage();
              const win = {{
                addEventListener: (ev, fn) => {{ if (ev === 'storage') storageListeners.push(fn); }},
                removeEventListener: (ev, fn) => {{ const idx = storageListeners.indexOf(fn); if (idx >= 0) storageListeners.splice(idx, 1); }},
                HX, localStorage: ls,
              }};
              const doc = {{
                head: {{ appendChild: () => {{}} }},
                body: mkEl('body', ''), documentElement: mkEl('html', ''),
                getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
                querySelector: () => null, querySelectorAll: () => [],
                createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
              }};
              const ctx = vm.createContext({{
                window: win, document: doc, localStorage: ls,
                navigator: withWebLocks ? {{ locks: sharedLocks }} : {{}},
                setTimeout, clearTimeout, setInterval, clearInterval, Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Date, Error, RegExp, console,
              }});
              vm.runInContext(clipsSrc, ctx);
              HX.mountSession();
              return {{ HX, uiSlots, toasts, syncUiFromEngine }};
            }};

            (async () => {{
              /* 1) WITH navigator.locks + aggressive background poll updating Tab B's HX.cues.tracks mid-wait */
              resetEngine();
              const tabA1 = makeTab('A1', true);
              const tabB1 = makeTab('B1', true);
              onEngineWrite = () => {{
                /* Simulates Tab B's 150ms cues.js background poll applying Tab A's shifted slots BEFORE Tab B gets the lock */
                tabB1.syncUiFromEngine();
              }};
              const [rA1, rB1] = await Promise.all([
                tabA1.HX.insertScene(0),
                tabB1.HX.moveOrCopySlot('23271', 0, '23271', 4, false),
              ]);
              const regionsWithLocks = Object.values(engineSlots).map((s) => s.regionId).sort();
              const toastsB1 = tabB1.toasts.slice();

              /* 2) WITHOUT navigator.locks (LAN HTTP fallback) + same Guitar D scenario */
              resetEngine();
              for (const k of Object.keys(sharedStore)) delete sharedStore[k];
              const tabA2 = makeTab('A2', false);
              const tabB2 = makeTab('B2', false);
              onEngineWrite = () => {{ tabB2.syncUiFromEngine(); }};
              const [rA2, rB2] = await Promise.all([
                tabA2.HX.insertScene(0),
                tabB2.HX.moveOrCopySlot('23271', 0, '23271', 4, false),
              ]);
              const regionsNoLocks = Object.values(engineSlots).map((s) => s.regionId).sort();
              const toastsB2 = tabB2.toasts.slice();

              /* 3) Source clip changed in another window (Tab A shifts Guitar B into row 2 while Tab B dragged Guitar C from row 2 -> empty row 6) */
              resetEngine();
              const tabA3 = makeTab('A3', true);
              const tabB3 = makeTab('B3', true);
              onEngineWrite = () => {{ tabB3.syncUiFromEngine(); }};
              const [rA3, rB3] = await Promise.all([
                tabA3.HX.insertScene(0),
                tabB3.HX.moveOrCopySlot('23271', 2, '23271', 6, false),
              ]);
              const regionsSrcMismatch = Object.values(engineSlots).map((s) => s.regionId).sort();
              const slot6AfterSrcMismatch = engineSlots[6] || null;
              const toastsB3 = tabB3.toasts.slice();

              console.log(JSON.stringify({{
                rA1, rB1, regionsWithLocks, toastsB1,
                rA2, rB2, regionsNoLocks, toastsB2,
                rA3, rB3, regionsSrcMismatch, slot6AfterSrcMismatch, toastsB3,
              }}));
            }})();
            """
        )
        self.assertTrue(out["rA1"])
        self.assertFalse(out["rB1"], "Tab B must refuse overwriting slot 4 that became occupied in Tab A even after background polls")
        self.assertEqual(out["regionsWithLocks"], ["ga", "gb", "gc", "gd"], "Guitar D must NOT be lost with Web Locks + bg polls")
        self.assertIn("That slot changed in another window", out["toastsB1"])
        self.assertTrue(out["rA2"])
        self.assertFalse(out["rB2"], "Tab B must refuse overwriting slot 4 even when navigator.locks is missing (LAN HTTP)")
        self.assertEqual(out["regionsNoLocks"], ["ga", "gb", "gc", "gd"], "Guitar D must NOT be lost without navigator.locks")
        self.assertIn("That slot changed in another window", out["toastsB2"])
        self.assertTrue(out["rA3"])
        self.assertFalse(out["rB3"], "Tab B must refuse moving when source slot changed to a different clip")
        self.assertIsNone(out["slot6AfterSrcMismatch"])
        self.assertEqual(out["regionsSrcMismatch"], ["ga", "gb", "gc", "gd"])
        self.assertIn("That slot changed in another window", out["toastsB3"])

    def test_r9_2_undo_and_redo_during_in_flight_edit_wait_before_popping(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const toasts = [];
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const engineSlots = {{
              0: {{ slot: 0, empty: false, name: 'Guitar A', regionId: 'ga', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
              1: {{ slot: 1, empty: false, name: 'Guitar B', regionId: 'gb', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
              2: {{ slot: 2, empty: false, name: 'Guitar C', regionId: 'gc', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
              3: {{ slot: 3, empty: false, name: 'Guitar D', regionId: 'gd', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
            }};
            const uiSlots = JSON.parse(JSON.stringify(engineSlots));
            let slowDelayMs = 0;
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => window.HX.S.session.tracks,
                  tracks: {{ '23271': {{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: uiSlots }} }},
                  slot: (tid, n) => (tid === '23271' ? uiSlots[n] || null : null),
                  apply: (r) => {{
                    const tr = r && r.tracks && r.tracks[0];
                    if (!tr) return;
                    for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                    (tr.slots || []).forEach((s) => {{ if (!s.empty) uiSlots[s.slot] = Object.assign({{}}, s); }});
                  }},
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (slowDelayMs > 0) await new Promise((r) => setTimeout(r, slowDelayMs));
                  if (src && src.clear) {{ delete engineSlots[n]; return {{ ok: true }}; }}
                  engineSlots[n] = {{ slot: n, empty: false, name: (src.props && src.props.name) || 'Guitar A', regionId: src.regionId || 'ga', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name) => {{
                    if (name === 'cue_list') {{
                      return {{
                        rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
                        tracks: [{{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: Object.values(engineSlots).map((s) => Object.assign({{}}, s)) }}],
                      }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: (msg) => {{ toasts.push(String(msg)); }}, info: () => {{}}, log: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            require({json.dumps(str(JS / "store.js"))});
            window.HX.S.session = {{
              id: 'r9-2-s', name: 'r9-2-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
              master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
              tracks: [{{ id: '23271', name: 'Guitar', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              returns: [],
            }};
            window.HX.S.ui.view = 'session';
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              /* 1) Edit 1 lands cleanly on S.history */
              await window.HX.insertScene(3);
              /* 2) Start slow Edit 2 (Copy 0 -> 6, 120 ms RPC) */
              slowDelayMs = 120;
              const edit2P = window.HX.moveOrCopySlot('23271', 0, '23271', 6, true);
              await new Promise((r) => setTimeout(r, 30));
              const inFlightWhenUndoPressed = window.HX.gridEditActive().inFlight;
              /* 3) Press Undo mid-flight: MUST wait for Edit 2 to finish, then undo Edit 2 (NOT Edit 1!) */
              const undoP = window.HX.undo();
              await Promise.all([edit2P, undoP]);
              const afterMidFlightUndo = {{
                engRows: Object.keys(engineSlots).map(Number).sort((a, b) => a - b),
                uiRows: Object.keys(uiSlots).map(Number).sort((a, b) => a - b),
                historyLabels: window.HX.S.history.map((e) => e.label),
                futureLabels: window.HX.S.future.map((e) => e.label),
              }};

              /* 4) Now trigger slow Edit 3 (Copy 0 -> 5), press Redo mid-flight:
                    Edit 3 clears S.future, so Redo after Edit 3 lands must see empty S.future and NOT replay stale Edit 2 */
              const edit3P = window.HX.moveOrCopySlot('23271', 0, '23271', 5, true);
              await new Promise((r) => setTimeout(r, 30));
              const redoP = window.HX.redo();
              await Promise.all([edit3P, redoP]);
              const afterMidFlightRedo = {{
                engRows: Object.keys(engineSlots).map(Number).sort((a, b) => a - b),
                uiRows: Object.keys(uiSlots).map(Number).sort((a, b) => a - b),
                historyLabels: window.HX.S.history.map((e) => e.label),
                futureLabels: window.HX.S.future.map((e) => e.label),
              }};

              console.log(JSON.stringify({{
                hasGridEditIdle: typeof window.HX.gridEditIdle === 'function',
                inFlightWhenUndoPressed,
                afterMidFlightUndo,
                afterMidFlightRedo,
              }}));
            }})();
            """
        )
        self.assertTrue(out["hasGridEditIdle"])
        self.assertGreater(out["inFlightWhenUndoPressed"], 0)
        self.assertEqual(out["afterMidFlightUndo"]["engRows"], [0, 1, 2, 3])
        self.assertEqual(out["afterMidFlightUndo"]["uiRows"], [0, 1, 2, 3])
        self.assertEqual(out["afterMidFlightUndo"]["historyLabels"], ["Insert Scene 5"])
        self.assertEqual(out["afterMidFlightUndo"]["futureLabels"], ["Copy Guitar A to slot 7"])
        self.assertEqual(out["afterMidFlightRedo"]["engRows"], [0, 1, 2, 3, 5])
        self.assertEqual(out["afterMidFlightRedo"]["uiRows"], [0, 1, 2, 3, 5])
        self.assertEqual(out["afterMidFlightRedo"]["historyLabels"], ["Insert Scene 5", "Copy Guitar A to slot 6"])
        self.assertEqual(out["afterMidFlightRedo"]["futureLabels"], [])

    def test_r9_5_abandoned_resync_preserves_newer_scene_rename_beats_and_launch_maps(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const toasts = [];
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const engineSlots = {{
              0: {{ slot: 0, empty: false, name: 'Kick', regionId: 'r0', beats: 4, quantize: 'eighth', launchStyle: 'retrigger', state: 'stopped' }},
              1: {{ slot: 1, empty: false, name: 'Snare', regionId: 'r1', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
            }};
            const uiSlots = JSON.parse(JSON.stringify(engineSlots));
            let slowSlot6Ms = 0;
            let hangDupMs = 0;
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => window.HX.S.session.tracks,
                  tracks: {{ '130': {{ trackId: '130', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: uiSlots }} }},
                  slot: (tid, n) => (tid === '130' ? uiSlots[n] || null : null),
                  apply: (r) => {{
                    const tr = r && r.tracks && r.tracks[0];
                    if (!tr) return;
                    for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                    (tr.slots || []).forEach((s) => {{ if (!s.empty) uiSlots[s.slot] = Object.assign({{}}, s); }});
                  }},
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (n === 6 && slowSlot6Ms > 0) {{
                    await new Promise((r) => setTimeout(r, slowSlot6Ms));
                    engineSlots[6] = {{ slot: 6, empty: false, name: 'Late Kick', regionId: 'r6', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
                    return {{ ok: true }};
                  }}
                  if (hangDupMs > 0) {{
                    await new Promise((r) => setTimeout(r, hangDupMs));
                    return {{ ok: true }};
                  }}
                  if (src && src.clear) {{ delete engineSlots[n]; return {{ ok: true }}; }}
                  engineSlots[n] = {{ slot: n, empty: false, name: (src.props && src.props.name) || 'Clip', regionId: src.regionId || ('r' + n), beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name) => {{
                    if (name === 'cue_list') {{
                      return {{
                        rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
                        tracks: [{{ trackId: '130', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: Object.values(engineSlots).map((s) => Object.assign({{}}, s)) }}],
                      }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: (msg) => {{ toasts.push(String(msg)); }}, info: () => {{}}, log: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            require({json.dumps(str(JS / "store.js"))});
            window.HX.S.session = {{
              id: 'r9-5-s', name: 'r9-5-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
              master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
              tracks: [{{ id: '130', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              returns: [],
            }};
            window.HX.S.ui.view = 'session';
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              const L = window.HX.launch;
              const S = window.HX.S;
              window.HX._cueEditTimeoutMs = 50;
              window.HX._abandonResyncMaxMs = 90;

              /* Part A: Edit 1 times out, user renames scene, changes beats & launch map, then fallback + late resync fire */
              window.HX.renameScene(0, 'Intro');
              window.HX.renameScene(1, 'Verse');
              S.sceneBeats = {{ 0: 4, 1: 8 }};
              L.setSlotQuantize('130', 0, 'eighth');

              slowSlot6Ms = 260;
              let edit1TimedOut = false;
              const ok1 = await window.HX.moveOrCopySlot('130', 0, '130', 6, true).catch(() => false);
              if (ok1 === false) edit1TimedOut = true;

              /* User makes valid metadata edits after timeout */
              window.HX.renameScene(0, 'Drop 128 BPM');
              S.sceneBeats = {{ 0: 16, 1: 8 }};
              L.setSlotQuantize('130', 0, 'sixteenth');

              /* Wait past 90 ms fallback timer */
              await new Promise((r) => setTimeout(r, 130));
              const afterFallback = {{
                scene0Name: window.HX.autoSwitch.sceneName(0),
                sceneBeats: Object.assign({{}}, S.sceneBeats),
                slot0Quant: L.getSlotQuantize('130', 0),
                uiRows: Object.keys(uiSlots).map(Number).sort((a, b) => a - b),
              }};

              /* Update beats again before late RPC arrives at ~260 ms */
              S.sceneBeats = {{ 0: 32, 1: 8 }};
              await new Promise((r) => setTimeout(r, 180));
              const afterLateReply = {{
                scene0Name: window.HX.autoSwitch.sceneName(0),
                sceneBeats: Object.assign({{}}, S.sceneBeats),
                slot0Quant: L.getSlotQuantize('130', 0),
                uiRows: Object.keys(uiSlots).map(Number).sort((a, b) => a - b),
                engRows: Object.keys(engineSlots).map(Number).sort((a, b) => a - b),
              }};

              /* Part B: Abandoned duplicateScene that mutated sceneNames & sceneBeats rolls them back on immediate timeout when untouched */
              slowSlot6Ms = 0;
              delete engineSlots[6];
              delete uiSlots[6];
              window.HX.renameScene(0, 'Intro B');
              window.HX.renameScene(1, 'Verse B');
              S.sceneBeats = {{ 0: 4, 1: 8 }};
              hangDupMs = 200;
              await window.HX.duplicateScene(0).catch(() => false);
              const afterAbandonedDup = {{
                scene0Name: window.HX.autoSwitch.sceneName(0),
                scene1Name: window.HX.autoSwitch.sceneName(1),
                scene2Name: window.HX.autoSwitch.sceneName(2),
                sceneBeats: Object.assign({{}}, S.sceneBeats),
              }};
              await new Promise((r) => setTimeout(r, 240));

              console.log(JSON.stringify({{
                edit1TimedOut,
                afterFallback,
                afterLateReply,
                afterAbandonedDup,
              }}));
            }})();
            """
        )
        self.assertTrue(out["edit1TimedOut"])
        self.assertEqual(out["afterFallback"]["scene0Name"], "Drop 128 BPM")
        self.assertEqual(out["afterFallback"]["sceneBeats"], {"0": 16, "1": 8})
        self.assertEqual(out["afterFallback"]["slot0Quant"], "sixteenth")
        self.assertEqual(out["afterLateReply"]["scene0Name"], "Drop 128 BPM")
        self.assertEqual(out["afterLateReply"]["sceneBeats"], {"0": 32, "1": 8})
        self.assertEqual(out["afterLateReply"]["slot0Quant"], "sixteenth")
        self.assertEqual(out["afterLateReply"]["engRows"], [0, 1, 6])
        self.assertEqual(out["afterLateReply"]["uiRows"], [0, 1, 6])
        self.assertEqual(out["afterAbandonedDup"]["scene0Name"], "Intro B")
        self.assertEqual(out["afterAbandonedDup"]["scene1Name"], "Verse B")
        self.assertEqual(out["afterAbandonedDup"]["scene2Name"], "Scene 3")
        self.assertEqual(out["afterAbandonedDup"]["sceneBeats"], {"0": 4, "1": 8})

    def test_r9_8_slotkey_zero_and_fire_and_forget_callers_catch_timeout_rejections(self):
        out = _run_node(
            f"""
            const unhandled = [];
            process.on('unhandledRejection', (err) => {{
              unhandled.push(String((err && err.message) || err));
            }});
            const listeners = {{}};
            const toasts = [];
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [], evs = {{}};
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{
                  if (k === 'role') el._role = String(v);
                  if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v);
                }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: (ev, fn) => {{ (evs[ev] = evs[ev] || []).push(fn); }},
                removeEventListener: () => {{}},
                _fire: (ev, e) => {{ (evs[ev] || []).forEach((fn) => fn(e)); }},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}}, click: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              if (attrs && typeof attrs === 'object') {{
                for (const [k, v] of Object.entries(attrs)) {{
                  if (k.startsWith('data-')) el.setAttribute(k, v);
                  else if (k === 'class') String(v).split(/\\s+/).filter(Boolean).forEach((c) => el.classList.add(c));
                }}
              }}
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const findNode = (node, pred) => {{
              if (!node || typeof node !== 'object') return null;
              if (pred(node)) return node;
              for (const k of (node.kids || [])) {{
                const hit = findNode(k, pred);
                if (hit) return hit;
              }}
              return null;
            }};
            const uiSlots = {{
              0: {{ slot: 0, empty: false, name: 'Kick', regionId: 'r0', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
            }};
            let cueSetPropsCalled = 0;
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => window.HX.S.session.tracks,
                  tracks: {{ '130': {{ trackId: '130', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: uiSlots }} }},
                  slot: (tid, n) => (tid === '130' ? uiSlots[n] || null : null),
                  apply: () => {{}},
                  kick: () => {{}},
                }},
                cueSetClip: async () => ({{ ok: true }}),
                cueSetProps: (tid, slot, props) => window.HX.mcp.call('cue_set_props', Object.assign({{ track_id: tid, slot }}, props)),
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: (name) => {{
                    if (name === 'cue_set_props') {{
                      cueSetPropsCalled++;
                      return new Promise(() => {{}}); /* hangs past timeout */
                    }}
                    if (name === 'cue_list') {{
                      return Promise.resolve({{
                        rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
                        tracks: [{{ trackId: '130', name: 'Drums', dataType: 'audio', playingSlot: -1, slots: Object.values(uiSlots).map((s) => Object.assign({{}}, s)) }}],
                      }});
                    }}
                    return Promise.resolve({{ ok: true }});
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: (msg) => {{ toasts.push(String(msg)); }}, info: () => {{}}, log: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            require({json.dumps(str(JS / "store.js"))});
            window.HX.S.session = {{
              id: 'r9-8-s', name: 'r9-8-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
              master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
              tracks: [{{ id: '130', name: 'Drums', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
              returns: [],
            }};
            window.HX.S.ui.view = 'session';
            window.HX.S.ui.clipId = 'cue:130:0';
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              window.HX._cueEditTimeoutMs = 40;
              window.HX._abandonResyncMaxMs = 5000;
              const mountedGrid = findNode(viewEl, (n) => n._role === 'grid');
              const slot0 = findNode(viewEl, (n) => n.dataset && n.dataset.key === '130:0');
              if (mountedGrid && slot0) {{
                mountedGrid._fire('keydown', {{
                  target: slot0,
                  key: '0',
                  altKey: false, metaKey: false, ctrlKey: false, shiftKey: false, repeat: false,
                  preventDefault: () => {{}}, stopPropagation: () => {{}},
                }});
              }}
              await new Promise((r) => setTimeout(r, 140));
              console.log(JSON.stringify({{
                foundSlot0: !!(mountedGrid && slot0),
                cueSetPropsCalled,
                unhandled,
                toasts,
              }}));
            }})();
            """
        )
        self.assertTrue(out["foundSlot0"])
        self.assertEqual(out["cueSetPropsCalled"], 1)
        self.assertTrue(any("didn't answer" in t for t in out["toasts"]), f"toasts={out['toasts']}")
        self.assertEqual(out["unhandled"], [], f"Unexpected unhandled rejections: {out['unhandled']}")
        # Audit every fire-and-forget enqueueCueEdit wrapper call site in clips.js
        import re
        clips_src = (JS / "clips.js").read_text(encoding="utf-8")
        wrapper_re = re.compile(
            r"\b(?:HX\.)?(?:setEmptyStopButton|moveOrCopySlot|moveOrCopySlotSelection|insertScene|"
            r"captureAndInsertScene|duplicateScene|deleteScene|reorderScene|cancelSceneLaunch|"
            r"toggleDeactivateSelectedSlots)\s*\("
        )
        uncaught = []
        for lineno, line in enumerate(clips_src.splitlines(), 1):
            stripped = line.strip()
            if not wrapper_re.search(stripped):
                continue
            if stripped.startswith(("async function ", "function ", "//", "/*")):
                continue
            if re.search(r"\b(await|return)\s+", stripped):
                continue
            if ".catch(" in stripped:
                continue
            uncaught.append(f"clips.js:{lineno}: {stripped}")
        self.assertEqual(uncaught, [], f"Uncaught fire-and-forget enqueueCueEdit callers: {uncaught}")


class TestRound11Fixes(unittest.TestCase):
    """Round 11 regressions: R10-1 Lamport fast mutex over two localStorage keys +
    refuse on deadline + whole-grid signature belt-and-braces; R10-3 HX.historyIdle()
    preventing HX.undo/HX.redo from popping a mixer edit before its forward RPC runs."""

    def test_r10_1_lamport_localstorage_mutex_and_grid_signature_no_loss_and_deadline(self):
        out = _run_node(
            f"""
            const fs = require('fs');
            const vm = require('vm');
            const clipsSrc = fs.readFileSync({json.dumps(str(JS / "clips.js"))}, 'utf8');

            /* Realistic multi-process localStorage simulator:
               Each tab sees its own writes synchronously in its local cache,
               while writes propagate to the shared backing store & other tabs after 1-4ms IPC delay. */
            function makeMultiTabStorage(ipcDelayFn) {{
              const backing = Object.create(null);
              const tabs = [];
              return {{
                reset() {{
                  for (const k of Object.keys(backing)) delete backing[k];
                  for (const t of tabs) for (const k of Object.keys(t.cache)) delete t.cache[k];
                }},
                backing,
                forTab(tabName) {{
                  const cache = Object.create(null);
                  const listeners = [];
                  const tabRec = {{ tabName, cache, listeners }};
                  tabs.push(tabRec);
                  const schedulePropagate = (key, val) => {{
                    const d = ipcDelayFn();
                    setTimeout(() => {{
                      const oldVal = Object.prototype.hasOwnProperty.call(backing, key) ? backing[key] : null;
                      if (val === null) delete backing[key];
                      else backing[key] = val;
                      for (const other of tabs) {{
                        if (val === null) delete other.cache[key];
                        else other.cache[key] = val;
                        if (other !== tabRec) {{
                          const ev = {{ key, oldValue: oldVal, newValue: val }};
                          other.listeners.slice().forEach((fn) => {{ try {{ fn(ev); }} catch (_) {{}} }});
                        }}
                      }}
                    }}, d);
                  }};
                  return {{
                    storage: {{
                      getItem: (k) => (Object.prototype.hasOwnProperty.call(cache, k) ? cache[k] : null),
                      setItem: (k, v) => {{
                        const s = String(v);
                        cache[k] = s;
                        schedulePropagate(k, s);
                      }},
                      removeItem: (k) => {{
                        delete cache[k];
                        schedulePropagate(k, null);
                      }},
                    }},
                    addStorageListener: (fn) => listeners.push(fn),
                    removeStorageListener: (fn) => {{
                      const i = listeners.indexOf(fn);
                      if (i >= 0) listeners.splice(i, 1);
                    }},
                  }};
                }},
              }};
            }}

            let seed = 1337;
            const rand = () => {{ seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; }};

            const engineSlots = {{}};
            const resetEngine = () => {{
              for (const k of Object.keys(engineSlots)) delete engineSlots[k];
              engineSlots[0] = {{ slot: 0, empty: false, name: 'Guitar A', regionId: 'ga', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
              engineSlots[1] = {{ slot: 1, empty: false, name: 'Guitar B', regionId: 'gb', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
              engineSlots[2] = {{ slot: 2, empty: false, name: 'Guitar C', regionId: 'gc', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
              engineSlots[3] = {{ slot: 3, empty: false, name: 'Guitar D', regionId: 'gd', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
            }};
            let activeRpcs = 0, maxConcurrentRpcs = 0;
            let totalEngineWrites = 0;

            const makeMkEl = () => (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};

            const multiLs = makeMultiTabStorage(() => 1 + Math.floor(rand() * 3));

            const makeTab = (label) => {{
              const mkEl = makeMkEl();
              const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
              viewEl.append(gridEl, stripEl, qbarWrap);
              const uiSlots = JSON.parse(JSON.stringify(engineSlots));
              const syncUi = () => {{
                for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                for (const [k, v] of Object.entries(engineSlots)) uiSlots[k] = Object.assign({{}}, v);
              }};
              const toasts = [];
              const tabLs = multiLs.forTab(label);
              const S = {{
                session: {{
                  id: 'r10-1-' + label, tempo: 120, meter: [4, 4], sampleRate: 48000,
                  master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
                  tracks: [{{ id: '23271', name: 'Guitar', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, clips: [] }}],
                }},
                scenes: [], launched: {{}}, history: [], future: [],
                ui: {{ view: 'session', selectedTrackId: '23271', clipId: null }},
              }};
              const h = (tagSpec, attrs, ...children) => {{
                const parts = String(tagSpec || 'div').split('.');
                const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
                const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
                flat(children);
                return el;
              }};
              const HX = {{
                S, h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => S.session.tracks,
                  tracks: {{ '23271': {{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: uiSlots }} }},
                  slot: (tid, n) => (tid === '23271' ? uiSlots[n] || null : null),
                  apply: (r) => {{
                    const tr = r && r.tracks && r.tracks[0];
                    if (!tr) return;
                    for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                    (tr.slots || []).forEach((s) => {{ if (!s.empty) uiSlots[s.slot] = Object.assign({{}}, s); }});
                  }},
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  activeRpcs++;
                  totalEngineWrites++;
                  if (activeRpcs > maxConcurrentRpcs) maxConcurrentRpcs = activeRpcs;
                  await new Promise((r) => setTimeout(r, 3 + Math.floor(rand() * 4)));
                  if (src && src.clear) delete engineSlots[n];
                  else engineSlots[n] = {{ slot: n, empty: false, name: (src.props && src.props.name) || 'Clip', regionId: src.regionId || 'unknown', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
                  activeRpcs--;
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
                  call: async (name) => {{
                    if (name === 'cue_list') {{
                      await new Promise((r) => setTimeout(r, 1));
                      return {{
                        rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
                        tracks: [{{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: Object.values(engineSlots).map((s) => Object.assign({{}}, s)) }}],
                      }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: () => {{}}, emit: () => {{}}, onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}},
                meterDb: () => -60, isTrackSelected: () => false,
                track: (id) => S.session.tracks.find((t) => t.id === id) || null,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: (msg) => {{ toasts.push(String(msg)); }}, info: () => {{}},
              }};
              const win = {{
                HX,
                addEventListener: (ev, fn) => {{ if (ev === 'storage') tabLs.addStorageListener(fn); }},
                removeEventListener: (ev, fn) => {{ if (ev === 'storage') tabLs.removeStorageListener(fn); }},
                localStorage: tabLs.storage,
              }};
              const doc = {{
                head: {{ appendChild: () => {{}} }},
                body: mkEl('body', ''), documentElement: mkEl('html', ''),
                getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
                querySelector: () => null, querySelectorAll: () => [],
                createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
              }};
              const ctx = vm.createContext({{
                window: win, document: doc, localStorage: tabLs.storage,
                navigator: {{}}, /* NO navigator.locks! */
                setTimeout, clearTimeout, setInterval, clearInterval, Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Date, Error, RegExp, console,
              }});
              vm.runInContext(clipsSrc, ctx);
              HX.mountSession();
              HX._gridLockSettleMs = 12;
              return {{ HX, uiSlots, toasts, syncUi, storage: tabLs.storage }};
            }};

            (async () => {{
              resetEngine();
              const tabA = makeTab('A');
              const tabB = makeTab('B');
              const TRIALS = 20;
              const stats = {{
                s1: {{ trials: 0, lostClips: 0, concurrent: 0, bothOk: 0 }},
                s2: {{ trials: 0, doubleOverwrite: 0, neitherOk: 0, concurrent: 0 }},
                s3: {{ trials: 0, bothOk: 0, concurrent: 0, corrupted: 0 }},
                s4: {{ trials: 0, lostClips: 0, concurrent: 0, bothOk: 0 }},
                s5: {{ trials: 0, lostClips: 0, concurrent: 0, bothOk: 0 }},
              }};

              const prepTrial = async () => {{
                await new Promise((r) => setTimeout(r, 8));
                multiLs.reset();
                resetEngine();
                tabA.syncUi(); tabB.syncUi();
                tabA.toasts.length = 0; tabB.toasts.length = 0;
                maxConcurrentRpcs = 0;
              }};

              /* Scenario 1: insertScene(0) vs moveOrCopySlot(0 -> 4, move) */
              for (let i = 0; i < TRIALS; i++) {{
                await prepTrial();
                const [rA, rB] = await Promise.all([
                  tabA.HX.insertScene(0),
                  tabB.HX.moveOrCopySlot('23271', 0, '23271', 4, false),
                ]);
                stats.s1.trials++;
                const regs = Object.values(engineSlots).map((s) => s.regionId).sort();
                if (JSON.stringify(regs) !== JSON.stringify(['ga', 'gb', 'gc', 'gd'])) stats.s1.lostClips++;
                if (maxConcurrentRpcs > 1) stats.s1.concurrent++;
                if (rA && rB) stats.s1.bothOk++;
              }}

              /* Scenario 2: two copies targeting the SAME empty slot 4 */
              for (let i = 0; i < TRIALS; i++) {{
                await prepTrial();
                const [rA, rB] = await Promise.all([
                  tabA.HX.moveOrCopySlot('23271', 0, '23271', 4, true),
                  tabB.HX.moveOrCopySlot('23271', 1, '23271', 4, true),
                ]);
                stats.s2.trials++;
                if (rA && rB) stats.s2.doubleOverwrite++;
                if (!rA && !rB) stats.s2.neitherOk++;
                if (maxConcurrentRpcs > 1) stats.s2.concurrent++;
              }}

              /* Scenario 3: deleteScene(1) vs duplicateScene(0) */
              for (let i = 0; i < TRIALS; i++) {{
                await prepTrial();
                const [rA, rB] = await Promise.all([
                  tabA.HX.deleteScene(1),
                  tabB.HX.duplicateScene(0),
                ]);
                stats.s3.trials++;
                if (rA && rB) stats.s3.bothOk++;
                if (maxConcurrentRpcs > 1) stats.s3.concurrent++;
                const regs = Object.values(engineSlots).map((s) => s.regionId).sort();
                const validDel = JSON.stringify(regs) === JSON.stringify(['ga', 'gc', 'gd']);
                const validDup = JSON.stringify(regs) === JSON.stringify(['ga', 'ga', 'gb', 'gc', 'gd']);
                if (!validDel && !validDup) stats.s3.corrupted++;
              }}

              /* Scenario 4: insertScene(0) vs multi-slot move (0,1 -> 4,5) */
              for (let i = 0; i < TRIALS; i++) {{
                await prepTrial();
                const [rA, rB] = await Promise.all([
                  tabA.HX.insertScene(0),
                  tabB.HX.moveOrCopySlotSelection('23271', 0, [{{ trackId: '23271', slot: 0 }}, {{ trackId: '23271', slot: 1 }}], '23271', 4, false),
                ]);
                stats.s4.trials++;
                const regs = Object.values(engineSlots).map((s) => s.regionId).sort();
                if (JSON.stringify(regs) !== JSON.stringify(['ga', 'gb', 'gc', 'gd'])) stats.s4.lostClips++;
                if (maxConcurrentRpcs > 1) stats.s4.concurrent++;
                if (rA && rB) stats.s4.bothOk++;
              }}

              /* Scenario 5: duplicateScene(0) vs reorderScene(0, 2) */
              for (let i = 0; i < TRIALS; i++) {{
                await prepTrial();
                const [rA, rB] = await Promise.all([
                  tabA.HX.duplicateScene(0),
                  tabB.HX.reorderScene(0, 2),
                ]);
                stats.s5.trials++;
                const regs = Object.values(engineSlots).map((s) => s.regionId).sort();
                const validDup = JSON.stringify(regs) === JSON.stringify(['ga', 'ga', 'gb', 'gc', 'gd']);
                const validReo = JSON.stringify(regs) === JSON.stringify(['ga', 'gb', 'gc', 'gd']);
                if (!validDup && !validReo) stats.s5.lostClips++;
                if (maxConcurrentRpcs > 1) stats.s5.concurrent++;
                if (rA && rB) stats.s5.bothOk++;
              }}

              /* Deadline test: active lock held by another tab past waitDeadline MUST refuse, never run unlocked */
              await prepTrial();
              tabB.HX._gridLockWaitMs = 90;
              const liveLease = JSON.stringify({{ owner: 'external-other-tab', expiresAt: Date.now() + 60000 }});
              multiLs.backing['hx.gridEditLock'] = liveLease;
              tabB.storage.setItem('hx.gridEditLock', liveLease);
              await new Promise((r) => setTimeout(r, 8));
              const writesBeforeDeadline = totalEngineWrites;
              const deadlineMoveRes = await tabB.HX.moveOrCopySlot('23271', 0, '23271', 4, true);
              const deadlineInsertRes = await tabB.HX.insertScene(0);
              const writesDuringDeadline = totalEngineWrites - writesBeforeDeadline;
              const deadlineToasts = tabB.toasts.slice();

              console.log(JSON.stringify({{
                stats,
                deadlineMoveRes,
                deadlineInsertRes,
                writesDuringDeadline,
                deadlineToasts,
              }}));
            }})();
            """
        )
        for key in ("s1", "s2", "s3", "s4", "s5"):
            self.assertEqual(out["stats"][key]["trials"], 20, f"{key} trials")
            self.assertEqual(out["stats"][key]["concurrent"], 0, f"{key} overlapped RPCs: {out['stats'][key]}")
        self.assertEqual(out["stats"]["s1"]["lostClips"], 0, f"s1: {out['stats']['s1']}")
        self.assertEqual(out["stats"]["s1"]["bothOk"], 0, f"s1: {out['stats']['s1']}")
        self.assertEqual(out["stats"]["s2"]["doubleOverwrite"], 0, f"s2: {out['stats']['s2']}")
        self.assertEqual(out["stats"]["s2"]["neitherOk"], 0, f"s2: {out['stats']['s2']}")
        self.assertEqual(out["stats"]["s3"]["bothOk"], 0, f"s3: {out['stats']['s3']}")
        self.assertEqual(out["stats"]["s3"]["corrupted"], 0, f"s3: {out['stats']['s3']}")
        self.assertEqual(out["stats"]["s4"]["lostClips"], 0, f"s4: {out['stats']['s4']}")
        self.assertEqual(out["stats"]["s4"]["bothOk"], 0, f"s4: {out['stats']['s4']}")
        self.assertEqual(out["stats"]["s5"]["lostClips"], 0, f"s5: {out['stats']['s5']}")
        self.assertEqual(out["stats"]["s5"]["bothOk"], 0, f"s5: {out['stats']['s5']}")
        self.assertFalse(out["deadlineMoveRes"], "Lock deadline expiry must refuse move, never run unlocked")
        self.assertFalse(out["deadlineInsertRes"], "Lock deadline expiry must refuse insertScene, never run unlocked")
        self.assertEqual(out["writesDuringDeadline"], 0, "Refused edit on lock deadline must send 0 engine writes")
        self.assertTrue(
            any("Another window is editing" in t for t in out["deadlineToasts"]),
            f"Expected refusal toast, got {out['deadlineToasts']}",
        )

    def test_r10_3_undo_and_redo_wait_for_in_flight_mixer_forward_rpc(self):
        out = _run_node(
            f"""
            const listeners = {{}};
            const toasts = [];
            const mkEl = (tag, cls) => {{
              const set = new Set((cls || '').split(/\\s+/).filter(Boolean));
              const ds = {{}}, kids = [];
              const el = {{
                tagName: String(tag || 'div').toUpperCase(), dataset: ds, children: kids, kids,
                style: {{ setProperty: () => {{}}, removeProperty: () => {{}} }}, tabIndex: -1,
                classList: {{
                  add: (...cs) => cs.forEach((c) => set.add(c)),
                  remove: (...cs) => cs.forEach((c) => set.delete(c)),
                  toggle: (c, f) => (f === undefined ? (set.has(c) ? (set.delete(c), false) : (set.add(c), true)) : (f ? (set.add(c), true) : (set.delete(c), false))),
                  contains: (c) => set.has(c),
                }},
                setAttribute: (k, v) => {{ if (k.startsWith('data-')) ds[k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = String(v); }},
                getAttribute: () => null,
                append: (...ns) => ns.forEach((n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} }}),
                appendChild: (n) => {{ if (n && typeof n === 'object') {{ n.parentNode = el; kids.push(n); }} return n; }},
                replaceChildren: (...ns) => {{ kids.length = 0; el.append(...ns); }},
                addEventListener: () => {{}}, removeEventListener: () => {{}},
                querySelector: () => null, querySelectorAll: () => [],
                closest: () => null, contains: () => false, focus: () => {{}},
              }};
              return el;
            }};
            const viewEl = mkEl('div', ''), gridEl = mkEl('div', 'sg'), stripEl = mkEl('div', ''), qbarWrap = mkEl('div', '');
            viewEl.append(gridEl, stripEl, qbarWrap);
            const h = (tagSpec, attrs, ...children) => {{
              const parts = String(tagSpec || 'div').split('.');
              const el = mkEl(parts[0] || 'div', parts.slice(1).join(' '));
              const flat = (arr) => arr.forEach((c) => (Array.isArray(c) ? flat(c) : (c && typeof c === 'object' && el.appendChild(c))));
              flat(children);
              return el;
            }};
            const engineSlots = {{
              0: {{ slot: 0, empty: false, name: 'Guitar A', regionId: 'ga', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
              1: {{ slot: 1, empty: false, name: 'Guitar B', regionId: 'gb', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }},
            }};
            const uiSlots = JSON.parse(JSON.stringify(engineSlots));
            let slowCueDelayMs = 0;
            let muteRpcDelayMs = 20;
            let engineMute = false;
            const muteRpcs = [];
            const window = {{
              addEventListener: () => {{}}, removeEventListener: () => {{}},
              HX: {{
                h, T: {{ playing: false }}, pos: () => 0,
                $: (sel) => (sel === '#viewSession' ? viewEl : sel === '#sesGrid' ? gridEl : sel === '#sesStrip' ? stripEl : sel === '#sesBar' ? qbarWrap : null),
                prefs: {{ get: (_, d) => d, set: () => {{}} }},
                cues: {{
                  available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
                  columns: () => window.HX.S.session.tracks,
                  tracks: {{ '23271': {{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: uiSlots }} }},
                  slot: (tid, n) => (tid === '23271' ? uiSlots[n] || null : null),
                  apply: (r) => {{
                    const tr = r && r.tracks && r.tracks[0];
                    if (!tr) return;
                    for (const k of Object.keys(uiSlots)) delete uiSlots[k];
                    (tr.slots || []).forEach((s) => {{ if (!s.empty) uiSlots[s.slot] = Object.assign({{}}, s); }});
                  }},
                  kick: () => {{}},
                }},
                cueSetClip: async (tid, n, src) => {{
                  if (slowCueDelayMs > 0) await new Promise((r) => setTimeout(r, slowCueDelayMs));
                  if (src && src.clear) {{ delete engineSlots[n]; return {{ ok: true }}; }}
                  engineSlots[n] = {{ slot: n, empty: false, name: (src.props && src.props.name) || 'Clip', regionId: src.regionId || ('r' + n), beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' }};
                  return {{ ok: true }};
                }},
                mcp: {{
                  connected: true,
                  has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop', 'track_set_mute'].includes(t),
                  call: async (name, args) => {{
                    if (name === 'track_set_mute') {{
                      await new Promise((r) => setTimeout(r, muteRpcDelayMs));
                      engineMute = !!(args && args.value);
                      muteRpcs.push(engineMute);
                      return {{ ok: true }};
                    }}
                    if (name === 'cue_list') {{
                      return {{
                        rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
                        tracks: [{{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: Object.values(engineSlots).map((s) => Object.assign({{}}, s)) }}],
                      }};
                    }}
                    return {{ ok: true }};
                  }},
                }},
                backToArrangement: async () => ({{ ok: true }}),
                describeOp: (op) => ({{ tool: 'track_set_' + op.param, args: {{ id: op.trackId, value: op.after }} }}),
                select: () => {{}}, launch: () => {{}}, launchScene: () => {{}}, stopTrackClip: () => {{}},
                on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
                emit: (ev, p) => {{ (listeners[ev] || []).forEach((fn) => fn(p)); }},
                onFrame: () => {{}}, bindDrag: () => {{}}, dragY: () => {{}}, meterDb: () => -60,
                isTrackSelected: () => false,
                fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {{}},
                toast: (msg) => {{ toasts.push(String(msg)); }}, info: () => {{}}, log: () => {{}},
              }},
              localStorage: {{ getItem: () => null, setItem: () => {{}} }},
            }};
            global.window = window; global.localStorage = window.localStorage;
            global.document = {{
              head: {{ appendChild: () => {{}} }},
              body: mkEl('body', ''), documentElement: mkEl('html', ''),
              getElementById: (id) => (id === 'viewSession' ? viewEl : id === 'sesGrid' ? gridEl : null),
              querySelector: () => null, querySelectorAll: () => [],
              createElement: (tag) => mkEl(tag, ''), addEventListener: () => {{}},
            }};
            require({json.dumps(str(JS / "store.js"))});
            window.HX.S.session = {{
              id: 'r10-3-s', name: 'r10-3-s', tempo: 120, meter: [4, 4], sampleRate: 48000,
              master: {{ id: 'master', name: 'Master', color: '#e0895d', vol: 0, pan: 0 }},
              tracks: [{{ id: '23271', name: 'Guitar', kind: 'audio', color: '#e0895d', vol: 0, pan: 0, mute: false, solo: false, real: true, clips: [] }}],
              returns: [],
            }};
            window.HX.S.ui.view = 'session';
            {REQUIRE_LAUNCH_ALL}
            require({json.dumps(str(JS / "clips.js"))});
            window.HX.mountSession();
            (async () => {{
              /* Part 1: Exact reviewer repro (probe_r8_part4 r9_2d_mixer_interleave_mute):
                 Edit 1 on S.history -> Grid Edit 2 hangs past timeout -> HX.undo() during wait ->
                 HX.edit(mute=true) during wait -> forward mute MUST hit engine BEFORE undo unmute */
              window.HX._cueEditTimeoutMs = 140;
              window.HX._abandonResyncMaxMs = 5000;
              await window.HX.insertScene(3);

              slowCueDelayMs = 400; /* hangs past 140ms timeout */
              const gridEdit2P = window.HX.moveOrCopySlot('23271', 1, '23271', 5, true).catch(() => false);
              await new Promise((r) => setTimeout(r, 25));
              const undoP = window.HX.undo();
              await new Promise((r) => setTimeout(r, 25));
              const muteP = window.HX.edit({{ trackId: '23271', param: 'mute' }}, true, 'Mute Guitar');
              await Promise.all([gridEdit2P, undoP, muteP]);

              const part1 = {{
                hasHistoryIdle: typeof window.HX.historyIdle === 'function',
                muteRpcs: muteRpcs.slice(),
                engineMute,
                uiMute: window.HX.track('23271').mute,
                historyLabels: window.HX.S.history.map((e) => e.label),
                futureLabels: window.HX.S.future.map((e) => e.label),
              }};

              /* Part 2: Slow forward mixer RPC (120ms) outlives slow grid edit (60ms) while HX.undo() waits */
              await new Promise((r) => setTimeout(r, 320)); /* let abandoned Part 1 cueSetClip settle */
              delete engineSlots[5]; delete uiSlots[5];
              muteRpcs.length = 0;
              engineMute = false;
              window.HX.track('23271').mute = false;
              window.HX._cueEditTimeoutMs = 5000;
              slowCueDelayMs = 60;
              muteRpcDelayMs = 120;
              const gridEdit3P = window.HX.moveOrCopySlot('23271', 0, '23271', 6, true);
              await new Promise((r) => setTimeout(r, 15));
              const undo2P = window.HX.undo();
              await new Promise((r) => setTimeout(r, 15));
              const mute2P = window.HX.edit({{ trackId: '23271', param: 'mute' }}, true, 'Mute Guitar 2');
              await Promise.all([gridEdit3P, undo2P, mute2P]);
              const part2 = {{
                muteRpcs: muteRpcs.slice(),
                engineMute,
                uiMute: window.HX.track('23271').mute,
                futureLabels: window.HX.S.future.map((e) => e.label),
              }};

              console.log(JSON.stringify({{ part1, part2 }}));
            }})();
            """
        )
        self.assertEqual(out["part1"]["muteRpcs"], [True, False], f"Expected forward mute BEFORE undo unmute, got {out['part1']['muteRpcs']}")
        self.assertTrue(out["part1"]["hasHistoryIdle"], "store.js must expose HX.historyIdle()")
        self.assertFalse(out["part1"]["engineMute"], "Final engine mute must be false after undo")
        self.assertFalse(out["part1"]["uiMute"], "Final UI mute must match engine (false)")
        self.assertEqual(out["part1"]["futureLabels"], ["Mute Guitar"])
        self.assertEqual(out["part1"]["historyLabels"], ["Insert Scene 5"])
        self.assertEqual(out["part2"]["muteRpcs"][0], True, f"Forward mute must hit engine first: {out['part2']['muteRpcs']}")
        if out["part2"]["futureLabels"] == ["Mute Guitar 2"]:
            self.assertEqual(out["part2"]["muteRpcs"], [True, False])
            self.assertFalse(out["part2"]["engineMute"])
            self.assertFalse(out["part2"]["uiMute"])
        else:
            # Grid Edit 3 finished after mute pushed -> undo undid Grid Edit 3, mute stayed applied on both engine and UI
            self.assertEqual(out["part2"]["engineMute"], out["part2"]["uiMute"])


if __name__ == "__main__":
    unittest.main()
