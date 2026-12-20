"""Unit tests for Modular Rack Follow Song MIDI Track & Record to Song Track."""
import base64
import json
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import daw
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"


def _run_async_node(load_rack: bool, async_body: str):
    """Run an async JS test block in Node with modular_audio (+ modular_rack if requested)."""
    files = [str(DAW_JS / "modular_audio.js")]
    if load_rack:
        files.append(str(DAW_JS / "modular_cables.js"))
        files.append(str(DAW_JS / "modular_rack.js"))
    harness = f"""
const fs = require('fs');
const vm = require('vm');

function makeClassList() {{
  const set = new Set();
  return {{
    add(...cs) {{ cs.forEach((c) => c && set.add(c)); }},
    remove(...cs) {{ cs.forEach((c) => c && set.delete(c)); }},
    toggle(c, force) {{ const on = force !== undefined ? !!force : !set.has(c); if (on) set.add(c); else set.delete(c); return on; }},
    contains(c) {{ return set.has(c); }},
  }};
}}

function _makeEl(tag) {{
  const el = {{
    nodeType: 1,
    tagName: String(tag || 'div').toUpperCase(),
    className: '',
    classList: makeClassList(),
    style: {{ setProperty() {{}}, removeProperty() {{}} }},
    dataset: {{}},
    attributes: {{}},
    children: [],
    listeners: {{}},
    value: '',
    textContent: '',
    disabled: false,
    checked: false,
    hidden: false,
    isConnected: true,
    get firstChild() {{ return this.children[0] || null; }},
    append(...kids) {{ kids.forEach((k) => {{ if (k != null) this.children.push(k); }}); }},
    appendChild(k) {{ this.children.push(k); return k; }},
    removeChild(k) {{ const i = this.children.indexOf(k); if (i >= 0) this.children.splice(i, 1); return k; }},
    setAttribute(k, v) {{ this.attributes[k] = String(v); }},
    getAttribute(k) {{ return this.attributes[k] ?? null; }},
    removeAttribute(k) {{ delete this.attributes[k]; }},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    removeEventListener(ev, fn) {{ if (this.listeners[ev]) this.listeners[ev] = this.listeners[ev].filter((f) => f !== fn); }},
    querySelector() {{ return null; }},
    querySelectorAll() {{ return []; }},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, width: 200, height: 100, right: 200, bottom: 100 }}; }},
    getContext() {{ return new Proxy({{}}, {{ get: () => () => {{}} }}); }},
    focus() {{}},
  }};
  return el;
}}

const _bus = {{}};
const HX = {{
  on(ev, fn) {{ (_bus[ev] = _bus[ev] || []).push(fn); return () => {{ _bus[ev] = (_bus[ev] || []).filter((f) => f !== fn); }}; }},
  emit(ev, payload) {{ (_bus[ev] || []).forEach((fn) => fn(payload)); }},
}};
const sandbox = {{
  console, setTimeout, clearTimeout, setInterval, clearInterval,
  Float32Array, Uint8Array, ArrayBuffer, DataView, Buffer, btoa,
  performance: {{ now: () => Date.now() }},
  requestAnimationFrame: () => 0,
  cancelAnimationFrame: () => {{}},
  document: {{
    createElement: (t) => _makeEl(t),
    createElementNS: (_, t) => _makeEl(t),
    createTextNode: (t) => ({{ nodeType: 3, textContent: String(t) }}),
    getElementById: () => null,
    addEventListener() {{}},
    removeEventListener() {{}},
  }},
  localStorage: {{ getItem: () => null, setItem() {{}}, removeItem() {{}} }},
  HX,
  _makeEl,
}};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
sandbox.window.addEventListener = () => {{}};
sandbox.window.removeEventListener = () => {{}};
const ctx = vm.createContext(sandbox);
for (const f of {json.dumps(files)}) {{
  vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, {{ filename: f }});
}}
(async () => {{
  const res = await vm.runInContext(`(async () => {{ {async_body} }})()`, ctx);
  process.stdout.write(JSON.stringify(res));
}})().catch((e) => {{
  console.error(e && e.stack ? e.stack : String(e));
  process.exit(1);
}});
"""
    proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(15))
    if proc.returncode != 0:
        raise AssertionError(f"Node VM failed:\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}")
    return json.loads(proc.stdout)


def _make_minimal_wav(frames: int = 16, sample_rate: int = 48000) -> bytes:
    data = b"\x00\x00\x00\x00" * frames
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(data),
        b"WAVE",
        b"fmt ",
        16,
        1,
        2,
        sample_rate,
        sample_rate * 4,
        4,
        16,
        b"data",
        len(data),
    )
    return header + data


class TestModularSongIO(unittest.TestCase):
    def test_audio_wav_encoder_and_record_lifecycle(self):
        out = _run_async_node(False, """
        const ma = HX.modularAudio;
        ma.init();
        const l = new Float32Array([0, 0.5, -0.5, 1.0]);
        const r = new Float32Array([0, -0.5, 0.5, -1.0]);
        const wav = ma.encodeWavPCM16([l], [r], 48000);
        const header = String.fromCharCode(wav[0], wav[1], wav[2], wav[3]) + String.fromCharCode(wav[8], wav[9], wav[10], wav[11]);

        const recEvents = [];
        ma.on('record-state', (ev) => recEvents.push(ev));

        const sr = await ma.startRecording({ startBeat: 8 });
        const wasRecording = ma.isRecording();
        const stopRes = ma.stopRecording();
        return {
          wavLen: wav.length,
          header,
          startOk: sr.ok,
          wasRecording,
          isRecordingAfter: ma.isRecording(),
          stopOk: stopRes.ok,
          startBeat: stopRes.startBeat,
          hasBase64: typeof stopRes.base64 === 'string' && stopRes.base64.length > 40,
          stopHeader: String.fromCharCode(stopRes.wavBytes[0], stopRes.wavBytes[1], stopRes.wavBytes[2], stopRes.wavBytes[3]),
          recEventCount: recEvents.length,
        };
        """)
        self.assertEqual(out["wavLen"], 44 + 4 * 4)
        self.assertEqual(out["header"], "RIFFWAVE")
        self.assertTrue(out["startOk"])
        self.assertTrue(out["wasRecording"])
        self.assertFalse(out["isRecordingAfter"])
        self.assertTrue(out["stopOk"])
        self.assertEqual(out["startBeat"], 8)
        self.assertTrue(out["hasBase64"])
        self.assertEqual(out["stopHeader"], "RIFF")
        self.assertGreaterEqual(out["recEventCount"], 2)

    def test_backend_modular_recording_save(self):
        wav = _make_minimal_wav(frames=32)
        b64 = base64.b64encode(wav).decode("ascii")

        # Reject invalid payloads
        code, err = daw.modular_recording_save({})
        self.assertEqual(code, 400)
        self.assertIn("error", err)

        code, err = daw.modular_recording_save({"wav_base64": "not-valid-base64!!!"})
        self.assertEqual(code, 400)

        code, err = daw.modular_recording_save({"wav_base64": base64.b64encode(b"not a wav file at all" * 4).decode()})
        self.assertEqual(code, 400)

        # Valid save inside a session folder
        with tempfile.TemporaryDirectory() as tmp:
            sess_dir = Path(tmp) / "MySong"
            sess_dir.mkdir()
            code, res = daw.modular_recording_save({
                "wav_base64": b64,
                "name": "../../Weird Take! #1",
                "start_beat": 16.5,
                "session": str(sess_dir),
            })
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            saved = Path(res["path"])
            self.assertTrue(saved.exists())
            self.assertEqual(saved.parent, sess_dir / "modular_recordings")
            self.assertEqual(saved.read_bytes(), wav)
            self.assertEqual(res["start_beat"], 16.5)
            self.assertNotIn("..", saved.name)

    def test_ui_follow_song_midi_and_record_to_song(self):
        out = _run_async_node(True, """
        const noteEvents = [];
        const audio = HX.modularAudio;
        const origOn = audio.noteOn;
        const origOff = audio.noteOff;
        audio.noteOn = (n, v) => { noteEvents.push({ type: 'on', n, v }); return origOn(n, v); };
        audio.noteOff = (n) => { noteEvents.push({ type: 'off', n }); return origOff(n); };

        HX.S = {
          session: {
            tempo: 120,
            tracks: [
              { id: 't-audio', name: 'Vocals', kind: 'audio', clips: [] },
              {
                id: 't-bass',
                name: 'Bass MIDI',
                kind: 'midi',
                clips: [{
                  id: 'c-1',
                  start: 4,
                  notes: [
                    { pitch: 48, start: 0, dur: 1.0, vel: 100 },
                    { pitch: 55, start: 2.0, dur: 0.5, vel: 90 },
                  ],
                }],
              },
            ],
          },
        };
        HX.T = { playing: true, anchorBeat: 4, anchorT: 0, stopBeat: 4 };
        HX.pos = () => 4;

        let posted = null;
        let importedArgs = null;
        HX.api = {
          post: async (url, body) => {
            posted = { url, body };
            return { ok: true, path: '/tmp/Modular_Take_Bar2.wav', start_beat: body.start_beat };
          },
        };
        HX.mcp = { connected: true, tools: ['session_import_audio'] };
        HX.importAudio = async (paths, opts) => {
          importedArgs = { paths, opts };
          return { imported: paths };
        };

        const container = _makeEl('section');
        HX.modularRack.mount(container);

        return HX.modularRack.setFollowMidiTrack('t-bass').then(async (followRes) => {
          const notesLoaded = HX.modularRack.getFollowedNotes();
          // Advance playhead across beat 4.0 -> 4.1 -> 5.1 -> 6.1 -> loop wrap back to 3.9
          HX.modularRack.stepFollowMidi(3.9);
          HX.modularRack.stepFollowMidi(4.1);
          HX.modularRack.stepFollowMidi(5.1);
          HX.modularRack.stepFollowMidi(6.1);
          HX.modularRack.stepFollowMidi(3.9);

          // Test Record to Song Track (engine-connected path)
          const rStart = await HX.modularRack.toggleRecordToSong();
          const recActiveMid = HX.modularRack.isRecordingToSong();
          const rStop = await HX.modularRack.toggleRecordToSong();

          // Test Record to Song Track (offline fallback path -> appends local audio track)
          HX.mcp.connected = false;
          const tracksBefore = HX.S.session.tracks.length;
          await HX.modularRack.toggleRecordToSong();
          const rStopLocal = await HX.modularRack.toggleRecordToSong();
          const tracksAfter = HX.S.session.tracks.length;

          HX.modularRack.unmount();
          return {
            followOk: followRes.ok,
            noteCount: notesLoaded.length,
            noteEvents,
            rStartOk: rStart.ok,
            recActiveMid,
            rStopImported: rStop.imported,
            postedUrl: posted && posted.url,
            importedArgs,
            rStopLocalImported: rStopLocal.imported,
            tracksAdded: tracksAfter - tracksBefore,
          };
        });
        """)
        self.assertTrue(out["followOk"])
        self.assertEqual(out["noteCount"], 2)
        # Expect: on 48 at 4.1, off 48 at 5.1, on 55 at 6.1, off 55 on loop wrap to 3.9
        self.assertEqual(
            [(e["type"], e["n"]) for e in out["noteEvents"]],
            [("on", 48), ("off", 48), ("on", 55), ("off", 55)],
        )
        self.assertTrue(out["rStartOk"])
        self.assertTrue(out["recActiveMid"])
        self.assertEqual(out["rStopImported"], "engine")
        self.assertEqual(out["postedUrl"], "/api/daw/modular-recording")
        self.assertEqual(out["importedArgs"]["paths"], ["/tmp/Modular_Take_Bar2.wav"])
        self.assertEqual(out["importedArgs"]["opts"]["beat"], 4)
        self.assertEqual(out["rStopLocalImported"], "local")
        self.assertEqual(out["tracksAdded"], 1)


if __name__ == "__main__":
    unittest.main()
