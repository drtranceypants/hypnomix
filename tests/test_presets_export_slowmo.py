"""Tests for custom-titled device presets, bottom bar min-height, Export folder picker / .wav path fix,
and DJ Mode Slow-Mo evolution + per-knob On/Off and conditional Auto toggles."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "hypnomix" / "app" / "daw"
JS = APP / "js"


def _node():
    return shutil.which("node")


class TestDevicePresetsBackendAndBottomMinHeight(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="hx-presets-")
        self._old_home = os.environ.get("HOME")
        self._old_hx = os.environ.get("HYPNOMIX_HOME")
        os.environ["HOME"] = self._td.name
        os.environ["HYPNOMIX_HOME"] = str(Path(self._td.name) / ".hypnomix")

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        if self._old_hx is None:
            os.environ.pop("HYPNOMIX_HOME", None)
        else:
            os.environ["HYPNOMIX_HOME"] = self._old_hx
        self._td.cleanup()

    def test_device_presets_save_list_rename_overwrite_and_delete(self):
        code, r0 = DW.device_presets_handle({"action": "list"})
        self.assertEqual(code, 200)
        self.assertEqual(r0["presets"], {})

        # Save custom-titled preset for any device key (built-in or external AU/VST3)
        code, r1 = DW.device_presets_handle({
            "action": "save",
            "device_key": "ACE Compressor (stereo)",
            "title": "Vocal Velvet Glue",
            "params": [
                {"index": 0, "name": "Threshold", "value": -18.5, "norm": 0.42},
                {"index": 1, "name": "Ratio", "value": 3.5, "norm": 0.30},
            ],
        })
        self.assertEqual(code, 200)
        self.assertTrue(r1["ok"])
        pid = r1["preset"]["id"]
        self.assertEqual(r1["preset"]["title"], "Vocal Velvet Glue")
        self.assertEqual(len(r1["items"]), 1)

        # Save a second preset on an external AU device
        code, r2 = DW.device_presets_handle({
            "action": "save",
            "device_key": "AU Synth Lead",
            "title": "Warm Pad",
            "params": [{"index": 0, "name": "Cutoff", "value": 0.64, "norm": 0.64}],
        })
        self.assertEqual(code, 200)
        self.assertEqual(len(r2["items"]), 1)

        # Rename first preset
        code, r3 = DW.device_presets_handle({
            "action": "rename",
            "device_key": "ACE Compressor (stereo)",
            "id": pid,
            "title": "Tight Vocal Bus",
        })
        self.assertEqual(code, 200)
        self.assertEqual(r3["items"][0]["title"], "Tight Vocal Bus")

        # Saving again with same title updates in place rather than duplicating
        code, r4 = DW.device_presets_handle({
            "action": "save",
            "device_key": "ACE Compressor (stereo)",
            "title": "tight vocal bus",
            "params": [{"pi": 0, "realIndex": 0, "n": "Threshold", "v": -14.0}],
        })
        self.assertEqual(code, 200)
        self.assertEqual(len(r4["items"]), 1)
        self.assertEqual(r4["items"][0]["id"], pid)
        self.assertAlmostEqual(r4["items"][0]["params"][0]["v"], -14.0, places=3)

        # Delete preset
        code, r5 = DW.device_presets_handle({
            "action": "delete",
            "device_key": "ACE Compressor (stereo)",
            "id": pid,
        })
        self.assertEqual(code, 200)
        self.assertEqual(r5["items"], [])

    def test_bottom_bar_minimum_height_enforced_in_css_and_js(self):
        app_css = (APP / "css" / "app.css").read_text(encoding="utf-8")
        devices_js = (JS / "devices.js").read_text(encoding="utf-8")
        app_js = (JS / "app.js").read_text(encoding="utf-8")
        self.assertIn('.app:not(.bottom-min):not([data-view="review"]) .devices { min-height: 220px; }', app_css)
        self.assertIn("const MIN_BOTTOM_H = 220;", devices_js)
        self.assertIn("HX.MIN_BOTTOM_H = MIN_BOTTOM_H;", devices_js)
        self.assertIn("Math.round(220 *", app_js)
        self.assertIn("HX.devicePresets =", devices_js)


class TestExportPrepareFinalizeAndFinderPicker(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="hx-export-")
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = self._td.name

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        self._td.cleanup()

    def test_export_prepare_expands_tilde_and_always_returns_absolute_wav_path(self):
        code, prep = DW.export_prepare_handle({
            "folder": "~/Music/HypnoMix Exports",
            "name": "Night Drive",
            "format": "flac",
        })
        self.assertEqual(code, 200)
        self.assertTrue(prep["ok"])
        self.assertTrue(os.path.isabs(prep["wav_path"]))
        self.assertTrue(prep["wav_path"].endswith(".wav"))
        self.assertNotIn("~", prep["wav_path"])
        self.assertTrue(prep["final_path"].endswith("Night Drive.flac"))
        self.assertTrue(prep["needs_transcode"])
        self.assertTrue(Path(prep["folder"]).is_dir())

        # WAV format uses final_path directly as wav_path
        code2, prep_wav = DW.export_prepare_handle({
            "folder": "~/Music/HypnoMix Exports",
            "name": "Night Drive",
            "format": "wav",
        })
        self.assertEqual(code2, 200)
        self.assertEqual(prep_wav["wav_path"], prep_wav["final_path"])
        self.assertTrue(prep_wav["wav_path"].endswith("Night Drive.wav"))
        self.assertFalse(prep_wav["needs_transcode"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_export_finalize_transcodes_temp_wav_to_flac(self):
        _, prep = DW.export_prepare_handle({
            "folder": "~/Music/HypnoMix Exports",
            "name": "Bounce Test",
            "format": "flac",
        })
        with wave.open(prep["wav_path"], "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(48000)
            wf.writeframes(b"\x00\x00\x00\x00" * 4800)

        code, fin = DW.export_finalize_handle({
            "wav_path": prep["wav_path"],
            "final_path": prep["final_path"],
            "format": "flac",
            "bit_depth": 24,
        })
        self.assertEqual(code, 200)
        self.assertTrue(fin["ok"])
        self.assertTrue(Path(prep["final_path"]).is_file())
        self.assertFalse(Path(prep["wav_path"]).exists())

    @unittest.skipUnless(_node(), "node not installed")
    def test_clicking_exp_folder_triggers_finder_picker_and_live_export_sends_abs_wav(self):
        from tests.test_daw_export_dialog import _HARNESS, _run_node

        res = _run_node(
            _HARNESS.replace("__JS_DIR__", json.dumps(str(JS)))
            + r"""
            (async () => {
              let pickCalls = [];
              const mcpCalls = [];
              HX.pickPath = async (kind, initialDir) => {
                pickCalls.push({ kind, initialDir });
                return '/tmp/PickedExports';
              };
              HX.api = {
                inApp: true,
                post: async (url, body) => {
                  if (url === '/api/daw/export-prepare') {
                    const dir = String(body.folder || '').replace(/^~/, '/tmp/hx_user_root');
                    if (body.action === 'default') return { ok: true, folder: dir };
                    const name = body.name || 'Untitled';
                    const fmt = body.format || 'wav';
                    return {
                      ok: true,
                      folder: dir,
                      final_path: dir + '/' + name + '.' + fmt,
                      wav_path: fmt === 'wav' ? (dir + '/' + name + '.wav') : (dir + '/.hx_tmp_' + name + '.wav'),
                      needs_transcode: fmt !== 'wav',
                    };
                  }
                  if (url === '/api/daw/export-finalize') {
                    return { ok: true, path: body.final_path };
                  }
                  return { ok: true };
                },
              };
              HX.mcp.connected = true;
              HX.live.on = true;
              HX.mcp.call = async (tool, args) => {
                mcpCalls.push({ tool, args });
                if (tool === 'session_export_mix') return { jobId: 'j99' };
                if (tool === 'export_status') return { jobs: [{ jobId: 'j99', state: 'done', progress: 1 }] };
                return { ok: true };
              };

              HX.exportDialog.open({ renderedTrack: 'master', format: 'flac', folder: '~/Music/HypnoMix Exports' });
              await new Promise((r) => setTimeout(r, 10));
              const autoExpandedFolder = HX.$('#expFolder').value;

              // Clicking the folder input itself opens Finder folder picker
              HX.$('#expFolder').dispatch('click');
              await new Promise((r) => setTimeout(r, 10));
              const pickedFolder = HX.$('#expFolder').value;

              await HX.exportDialog.run();
              const mixCall = mcpCalls.find((c) => c.tool === 'session_export_mix');
              console.log(JSON.stringify({
                autoExpandedFolder,
                pickCalls,
                pickedFolder,
                mixPath: mixCall && mixCall.args && mixCall.args.path,
              }));
            })();
            """
        )
        self.assertEqual(res["autoExpandedFolder"], "/tmp/hx_user_root/Music/HypnoMix Exports")
        self.assertEqual(len(res["pickCalls"]), 1)
        self.assertEqual(res["pickCalls"][0]["kind"], "folder")
        self.assertEqual(res["pickedFolder"], "/tmp/PickedExports")
        self.assertTrue(res["mixPath"].startswith("/tmp/PickedExports/"))
        self.assertTrue(res["mixPath"].endswith(".wav"))


@unittest.skipUnless(_node(), "node not installed")
class TestDjSlowMoAndKnobOnOffAuto(unittest.TestCase):
    def test_slowmo_presets_tempo_sync_onoff_and_conditional_auto_buttons(self):
        from tests.test_daw_dj_entrancer import TestDjEntrancerEngine

        helper = TestDjEntrancerEngine("test_no_real_master_is_never_linked")
        out = helper.run_js(r"""
          function mkDomNode(tag) {
            const el = {
              tagName: String(tag || 'DIV').toUpperCase(),
              id: '', className: '', hidden: false, value: '', textContent: '',
              dataset: {}, attrs: {}, style: { setProperty() {} }, children: [],
              classList: {
                _s: new Set(),
                add(...xs) { xs.forEach((x) => x && this._s.add(x)); },
                remove(...xs) { xs.forEach((x) => this._s.delete(x)); },
                toggle(x, f) {
                  const on = f === undefined ? !this._s.has(x) : !!f;
                  if (on) this._s.add(x); else this._s.delete(x);
                  return on;
                },
                contains(x) { return this._s.has(x); },
              },
              setAttribute(k, v) {
                this.attrs[k] = String(v);
                if (k === 'id') this.id = String(v);
                if (k === 'class') String(v).split(/\s+/).filter(Boolean).forEach((c) => this.classList.add(c));
                if (k === 'hidden') this.hidden = !!v;
              },
              getAttribute(k) { return this.attrs[k] ?? null; },
              removeAttribute(k) { delete this.attrs[k]; },
              appendChild(c) { if (c) this.children.push(c); return c; },
              replaceChildren(...cs) { this.children = cs.filter(Boolean); },
              addEventListener() {},
              querySelectorAll(sel) {
                const res = [];
                const match = (n) => {
                  if (!n || typeof n !== 'object') return false;
                  if (sel.startsWith('#')) return n.id === sel.slice(1);
                  if (sel.startsWith('.')) return n.classList && n.classList.contains(sel.slice(1));
                  if (sel.startsWith('[') && sel.endsWith(']')) {
                    const inner = sel.slice(1, -1);
                    const [ak, av] = inner.split('=');
                    const dk = ak.startsWith('data-') ? ak.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase()) : null;
                    const got = (dk && n.dataset && n.dataset[dk] !== undefined) ? n.dataset[dk] : (n.attrs && n.attrs[ak]);
                    if (av === undefined) return got !== undefined;
                    return String(got) === av.replace(/^["']|["']$/g, '');
                  }
                  return n.tagName === sel.toUpperCase();
                };
                const walk = (n) => {
                  (n.children || []).forEach((c) => {
                    if (c && typeof c === 'object') {
                      if (match(c)) res.push(c);
                      walk(c);
                    }
                  });
                };
                walk(this);
                return res;
              },
              querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
            };
            return el;
          }

          const root = mkDomNode('div'); root.id = 'viewDj';
          const app = mkDomNode('div'); app.id = 'app';
          globalThis.document.getElementById = (id) => (id === 'viewDj' ? root : id === 'app' ? app : null);
          globalThis.document.createElement = (t) => mkDomNode(t);
          globalThis.document.createElementNS = (_, t) => mkDomNode(t);
          HX.h = (spec, attrs, ...kids) => {
            const parts = String(spec || 'div').split(/(?=[#.])/);
            let tag = 'div';
            const cls = [];
            let id = '';
            parts.forEach((p, idx) => {
              if (idx === 0 && !p.startsWith('.') && !p.startsWith('#')) tag = p;
              else if (p.startsWith('.')) cls.push(p.slice(1));
              else if (p.startsWith('#')) id = p.slice(1);
            });
            const el = mkDomNode(tag);
            if (id) el.id = id;
            cls.forEach((c) => el.classList.add(c));
            if (attrs) {
              Object.entries(attrs).forEach(([k, v]) => {
                if (v == null || v === false) return;
                if (k === 'class') String(v).split(/\s+/).filter(Boolean).forEach((c) => el.classList.add(c));
                else if (k === 'hidden') el.hidden = !!v;
                else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
                else if (k.startsWith('on') && typeof v === 'function') el[k] = v;
                else if (k.startsWith('data-')) {
                  const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
                  el.dataset[dk] = String(v);
                  el.attrs[k] = String(v);
                } else {
                  el.setAttribute(k, v);
                }
              });
            }
            const addKid = (x) => {
              if (x == null || x === false) return;
              if (Array.isArray(x)) x.forEach(addKid);
              else if (typeof x === 'object') el.children.push(x);
              else el.textContent += String(x);
            };
            kids.forEach(addKid);
            return el;
          };

          HX.S.ui.view = 'dj';
          HX.emit('view', 'dj');
          await settle();

          // 1. Before Slow-Mo: every knob has an On/Off button, and EVERY Auto button is hidden
          const onOffBtnsBefore = root.querySelectorAll('.dj-knob-onoff');
          const autoBtnsBefore = root.querySelectorAll('.dj-knob-auto');
          const anyAutoVisibleWhenOff = autoBtnsBefore.some((b) => !b.hidden);

          // 2. Per-knob On/Off bypasses engine value without losing stored knob value
          HX.djState.reverb_mix = 0.48;
          await HX.djSyncEngine(); await settle();
          const revOnEngine = ENGINE.values['m:1'][5];
          HX.djToggleKnobEnabled('reverb_mix', false);
          await HX.djSyncEngine(); await settle();
          const revStoredWhileOff = HX.djState.reverb_mix;
          const revOffEngine = ENGINE.values['m:1'][5];
          HX.djToggleKnobEnabled('reverb_mix', true);
          await HX.djSyncEngine(); await settle();
          const revRestoredEngine = ENGINE.values['m:1'][5];

          // 3. Activate Slow-Mo: Auto buttons appear on every knob, presets & tempo sync work, never maxing out
          HX.djSetSlowMo(true);
          const autoBtnsDuringSlowMo = root.querySelectorAll('.dj-knob-auto');
          const allAutoVisibleWhenOn = autoBtnsDuringSlowMo.length === 30 && autoBtnsDuringSlowMo.every((b) => !b.hidden);
          const slowMoCtlsVisible = !root.querySelector('.dj-slowmo-ctls').hidden;

          // Check across all Slow-Mo presets & 128 beats that no knob ever maxes out
          let maxUnipolarSeen = 0;
          let minFilterSeen = 0;
          let maxFilterSeen = 0;
          for (const pid of Object.keys(HX.DJ_SLOW_MO_PRESETS)) {
            HX.djApplySlowMoPreset(pid);
            for (let b = 0; b <= 128; b += 2) {
              const vals = HX.djSlowMoEvalAtBeats(b, { preset: pid, bars: 8 });
              for (const [k, v] of Object.entries(vals)) {
                if (k === 'filter_pos') {
                  if (v < minFilterSeen) minFilterSeen = v;
                  if (v > maxFilterSeen) maxFilterSeen = v;
                } else if (k !== 'reverb_size') {
                  if (v > maxUnipolarSeen) maxUnipolarSeen = v;
                }
              }
            }
          }

          // Tempo sync verification: 4 bars at beat 8 matches 8 bars at beat 16
          const at4b = HX.djSlowMoEvalAtBeats(8, { preset: 'dream_drift', bars: 4 });
          const at8b = HX.djSlowMoEvalAtBeats(16, { preset: 'dream_drift', bars: 8 });

          // Per-knob Auto toggle excludes/includes a knob cleanly
          HX.djApplySlowMoPreset('dream_drift');
          HX.djToggleKnobAuto('filter_pos', false);
          const withoutFilter = HX.djSlowMoEvalAtBeats(12);
          HX.djToggleKnobAuto('filter_pos', true);
          const withFilter = HX.djSlowMoEvalAtBeats(12);

          HX.djSetSlowMo(false);
          const anyAutoVisibleAfterOff = root.querySelectorAll('.dj-knob-auto').some((b) => !b.hidden);

          console.log(JSON.stringify({
            onOffCount: onOffBtnsBefore.length,
            anyAutoVisibleWhenOff,
            revOnEngine, revStoredWhileOff, revOffEngine, revRestoredEngine,
            allAutoVisibleWhenOn, slowMoCtlsVisible,
            maxUnipolarSeen, minFilterSeen, maxFilterSeen,
            tempoSyncMatch: Math.abs(at4b.filter_pos - at8b.filter_pos) < 1e-6 && Math.abs(at4b.reverb_mix - at8b.reverb_mix) < 1e-6,
            hasFilterWhenAutoOff: 'filter_pos' in withoutFilter,
            hasFilterWhenAutoOn: 'filter_pos' in withFilter,
            anyAutoVisibleAfterOff,
          }));
        """)
        self.assertEqual(out["onOffCount"], 30)
        self.assertTrue(out["anyAutoVisibleWhenOff"])        # since 1.0.2 the Auto toggle is always shown
        self.assertLess(abs(out["revOnEngine"] - 0.336), 0.01)
        self.assertAlmostEqual(out["revStoredWhileOff"], 0.48, places=2)
        self.assertAlmostEqual(out["revOffEngine"], 0.0, places=3)
        self.assertLess(abs(out["revRestoredEngine"] - 0.336), 0.01)
        self.assertTrue(out["allAutoVisibleWhenOn"])
        self.assertTrue(out["slowMoCtlsVisible"])
        self.assertGreaterEqual(out["maxUnipolarSeen"], 0.78)
        self.assertLessEqual(out["maxUnipolarSeen"], 0.91)
        self.assertGreaterEqual(out["minFilterSeen"], -0.88)
        self.assertLessEqual(out["maxFilterSeen"], 0.85)
        self.assertTrue(out["tempoSyncMatch"])
        self.assertFalse(out["hasFilterWhenAutoOff"])
        self.assertTrue(out["hasFilterWhenAutoOn"])
        self.assertTrue(out["anyAutoVisibleAfterOff"])


if __name__ == "__main__":
    unittest.main()
