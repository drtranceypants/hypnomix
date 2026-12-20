"""Tests for v1.4.0 Radar features: reversible MCP batching, human-first MIDI Co-Pilot ops, and REAPER MCP inspection."""
import json
import subprocess
import unittest
from pathlib import Path

from hypnomix.engineer import chain_reaper
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

REPO = Path(__file__).resolve().parent.parent


def _run_node(js_code):
    r = subprocess.run(["node", "-e", js_code], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
    return json.loads(r.stdout.strip())


class TestReversibleMcpBatch(unittest.TestCase):
    def test_happy_path_and_manual_rollback(self):
        mcp_js = (REPO / "hypnomix/app/daw/js/mcp.js").as_posix()
        res = _run_node(f"""
global.window = {{ HX: {{ S: {{ session: {{ name: 's', sampleRate: 48000 }} }} }} }};
global.location = {{ protocol: 'http:', port: '4820' }};
require({json.dumps(mcp_js)});
(async () => {{
  const log = [];
  const call = async (tool, args) => {{ log.push([tool, args]); return {{ ok: true }}; }};
  const tx = await window.HX.mcp.runReversibleBatch([
    {{ label: 'Trim bass', tool: 'track_set_fader_db', args: {{ id: 't1', db: -3 }}, undoTool: 'track_set_fader_db', undoArgs: {{ id: 't1', db: 0 }} }},
    {{ label: 'Lift vocal', tool: 'track_set_fader_db', args: {{ id: 't2', db: 2 }}, undoTool: 'track_set_fader_db', undoArgs: {{ id: 't2', db: 0 }} }},
  ], {{ call }});
  const rb = await tx.rollback();
  console.log(JSON.stringify({{ ok: tx.ok, count: tx.count, diffLen: tx.diff.length, rb, log }}));
}})();
""")
        self.assertTrue(res["ok"])
        self.assertEqual(res["count"], 2)
        self.assertEqual(res["diffLen"], 2)
        self.assertTrue(res["rb"]["ok"])
        self.assertEqual(res["rb"]["rolledBack"], 2)
        # Applied t1->t2, then rolled back in reverse order t2->t1
        self.assertEqual([x[1]["id"] for x in res["log"]], ["t1", "t2", "t2", "t1"])

    def test_failure_auto_rolls_back_prior_steps(self):
        mcp_js = (REPO / "hypnomix/app/daw/js/mcp.js").as_posix()
        res = _run_node(f"""
global.window = {{ HX: {{ S: {{ session: {{ name: 's', sampleRate: 48000 }} }} }} }};
global.location = {{ protocol: 'http:', port: '4820' }};
require({json.dumps(mcp_js)});
(async () => {{
  const log = [];
  const call = async (tool, args) => {{
    log.push([tool, args]);
    if (tool === 'boom') throw new Error('engine busy');
    return {{ ok: true }};
  }};
  let errMsg = '';
  let rb = null;
  try {{
    await window.HX.mcp.runReversibleBatch([
      {{ label: 'Step 1', tool: 'track_set_fader_db', args: {{ id: 't1', db: -2 }}, undoTool: 'track_set_fader_db', undoArgs: {{ id: 't1', db: 0 }} }},
      {{ label: 'Step 2', tool: 'boom', args: {{}}, undoTool: 'noop', undoArgs: {{}} }},
    ], {{ call }});
  }} catch (e) {{
    errMsg = e.message;
    rb = e.rollback;
  }}
  console.log(JSON.stringify({{ errMsg, rb, log }}));
}})();
""")
        self.assertIn("engine busy", res["errMsg"])
        self.assertTrue(res["rb"]["ok"])
        self.assertEqual(res["rb"]["rolledBack"], 1)
        self.assertEqual(res["log"][-1], ["track_set_fader_db", {"id": "t1", "db": 0}])


class TestMidiCopilotOps(unittest.TestCase):
    def test_humanize_preserves_downbeats_and_is_deterministic(self):
        midi_js = (REPO / "hypnomix/app/daw/js/midi_ops.js").as_posix()
        res = _run_node(f"""
global.window = {{ HX: {{}} }};
require({json.dumps(midi_js)});
const notes = [
  {{ noteId: 'n1', t: 0, len: 0.5, pitch: 60, vel: 100 }},
  {{ noteId: 'n2', t: 0.5, len: 0.5, pitch: 64, vel: 90 }},
  {{ noteId: 'n3', t: 4.0, len: 0.5, pitch: 67, vel: 95 }},
];
const a = window.HX.midiOps.humanize(notes, {{ timingBeats: 0.02, velocitySpread: 8, seed: 42 }});
const b = window.HX.midiOps.humanize(notes, {{ timingBeats: 0.02, velocitySpread: 8, seed: 42 }});
console.log(JSON.stringify({{ a: a.notes, b: b.notes }}));
""")
        self.assertEqual(res["a"], res["b"])
        # Beat 0 and beat 4 downbeats keep exact t
        self.assertEqual(res["a"][0]["t"], 0)
        self.assertEqual(res["a"][2]["t"], 4.0)
        # Offbeat note gets micro-timing nudge
        self.assertNotEqual(res["a"][1]["t"], 0.5)

    def test_repair_overlaps_and_voice_lead(self):
        midi_js = (REPO / "hypnomix/app/daw/js/midi_ops.js").as_posix()
        res = _run_node(f"""
global.window = {{ HX: {{}} }};
require({json.dumps(midi_js)});
const ov = window.HX.midiOps.repairOverlaps([
  {{ noteId: 'a', t: 0, len: 1.5, pitch: 60, vel: 100 }},
  {{ noteId: 'b', t: 1.0, len: 0.5, pitch: 60, vel: 100 }},
  {{ noteId: 'c', t: 0, len: 2.0, pitch: 64, vel: 100 }},
], {{ minGapBeats: 0.01 }});
const vl = window.HX.midiOps.voiceLeadChords([
  {{ noteId: 'v1', t: 0, len: 1, pitch: 84, vel: 90 }},
  {{ noteId: 'v2', t: 0, len: 1, pitch: 40, vel: 90 }},
], {{ centerPitch: 60, maxSpread: 12 }});
console.log(JSON.stringify({{ ov: ov.notes, vl: vl.notes }}));
""")
        by_id = {n["noteId"]: n for n in res["ov"]}
        self.assertAlmostEqual(by_id["a"]["len"], 0.99, places=4)
        self.assertEqual(by_id["c"]["len"], 2.0)  # different pitch untouched
        self.assertTrue(all(54 <= n["pitch"] <= 66 for n in res["vl"]))


class TestReaperMcpInspection(unittest.TestCase):
    def test_inspect_tracks_mcp_schema(self):
        class FakeReaper:
            def tracks(self):
                return [{"index": 0, "name": "01 Kick", "volume_db": -2.5, "pan": 0.0}]

            def track_fx(self, tid):
                return [{"index": 0, "name": "ReaEQ", "enabled": True}]

        snap = chain_reaper.inspect_tracks_mcp(FakeReaper())
        self.assertEqual(snap["daw"], "reaper")
        self.assertEqual(snap["track_count"], 1)
        self.assertEqual(snap["tracks"][0]["fx"][0]["name"], "ReaEQ")


if __name__ == "__main__":
    unittest.main()
