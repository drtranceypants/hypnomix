"""Mute, Solo, Choke, Gain, Pan and Tune of one pad, and the rows of the zone list, are entries of the undo list. They were
none: Undo said "Nothing to undo". A drag of a slider is one entry."""
import json
import unittest

from tests.test_daw_drum_rack import DAW, STANDINS
from tests.test_daw_note_chance_engine_scale import node
from tests.test_sampler_zones_kept import KIT

PAGE = STANDINS + r"""
globalThis.document = { createElement: () => new El('x'), head: { appendChild() {} }, getElementById: () => null, addEventListener() {} };
const HIST = [], SAID = [];
HX.on = () => {}; HX.toast = (m) => SAID.push(m);
HX.mcp.connected = true; HX.mcp.tools = ['plugin_set_property'];
HX.api = { inApp: true, post: async () => ({ ok: true, known: true, zones_text: KIT }) };
HX.commitUndoable = (label, o) => { if (!o.alreadyApplied) throw new Error('would be done twice'); HIST.push(Object.assign({ label }, o)); };
const T = { id: '7', name: 'Slices', kind: 'midi', real: true, clips: [], devices: [{ name: 'HypnoMix Sampler', real: true, index: 0, params: [] }] };
HX.track = (id) => (String(id) === '7' ? T : null);
const rest = () => new Promise((r) => setTimeout(r, 10));
const last = () => { const w = CALLS.filter((c) => c[0] === 'plugin_set_property').pop(); return w ? w[1].value.trim() : null; };
const cls = (root, name) => findAll(root, (x) => x.classList && x.classList.contains(name));
"""


def page(body):
    js = DAW / "js"
    return node("const KIT = " + json.dumps(KIT) + ";" + PAGE + (js / "sampler_ui.js").read_text(encoding="utf-8") + "\n"
                + (js / "drum_rack.js").read_text(encoding="utf-8") + "\n(async () => {" + body
                + "})().catch((e) => { console.error(e); process.exit(1); });")


class PadUndo(unittest.TestCase):
    def test_mute_and_a_drag_of_gain_and_tune(self):
        r = page(r"""
          const el = HX.drumRack.buildGrid(T); await rest();
          await HX.drumRack.syncSamplerZonesForTrack(T);
          const start = last(), out = { steps: [], back: [], again: [] };
          const pad = cls(el, 'dr-pad').find((p) => p.attrs['data-note'] === '36');
          const mute = cls(pad, 'dr-m')[0];
          const act = {
            mute: () => mute.ev.click(),
            solo: () => cls(pad, 'dr-s')[0].ev.click(),
            choke: () => { const s = cls(el, 'dr-insp-choke')[0]; s.value = '3'; s.ev.change(); },
          };
          for (const [k, vals] of [['gain', [-2, -5, -9]], ['pan', [0.2, 0.5]], ['tune', [100, 700]]]) act[k] = () => {
            const inp = cls(el, 'dr-insp-' + k)[0];
            vals.forEach((v) => { inp.value = String(v); inp.ev.input(); });
            inp.ev.change();
          };
          for (const k of Object.keys(act)) {
            HIST.length = 0;
            act[k](); await rest();
            const now = last(), lit = mute.classList.contains('on');
            await HIST[0].undo(); const back = last(), dark = !mute.classList.contains('on');
            await HIST[0].redo(); const again = last();
            await HIST[0].undo();
            out[k] = { n: HIST.length, label: HIST[0].label, changed: k === 'choke' || now !== start, back: back === start, again: again === now, lit, dark,
              choke: HX.drumRack.getPadConfig('7', 36).chokeGroup };
          }
          console.log(JSON.stringify(out));
        """)
        for k in ("mute", "solo", "choke", "gain", "pan", "tune"):
            with self.subTest(k):
                self.assertEqual((r[k]["n"], r[k]["changed"], r[k]["back"], r[k]["again"], r[k]["choke"]), (1, True, True, True, 0))
                self.assertTrue(r[k]["dark"])
        self.assertTrue(r["mute"]["lit"])
        self.assertEqual(r["mute"]["label"], "Slices · Mute Slice 1")
        self.assertEqual(r["gain"]["label"], "Slices · Slice 1 gain")

    def test_undo_of_the_first_pad_change_of_a_sampler_with_one_sound(self):
        """Mute made a list of pads out of one sound over all keys; Undo gives the one sound back."""
        r = page(r"""
          T.devices[0].zones = []; T.devices[0].samplePath = '/one.wav';
          const el = HX.drumRack.buildGrid(T); await rest();
          cls(el, 'dr-m')[0].ev.click(); await rest();
          const made = last();
          await HIST[0].undo(); const back = last();
          await HIST[0].redo();
          console.log(JSON.stringify({ made: made.length > 0, back, again: last() === made }));
        """)
        self.assertEqual(r, {"made": True, "back": "", "again": True})

    def test_an_undo_the_engine_refuses_leaves_the_pad_as_it_is(self):
        r = page(r"""
          const el = HX.drumRack.buildGrid(T); await rest();
          cls(el, 'dr-m')[0].ev.click(); await rest();
          const note = [...HX.drumRack.getState('7').muted];
          HX.mcp.call = async () => { throw new Error('gone'); };
          let why = ''; try { await HIST[0].undo(); } catch (e) { why = e.message; }
          console.log(JSON.stringify({ why, same: String([...HX.drumRack.getState('7').muted]) === String(note), n: note.length }));
        """)
        self.assertEqual(r, {"why": "the sampler did not take it", "same": True, "n": 1})

    def test_the_zone_list(self):
        r = page(r"""
          const el = HX.drumRack.buildGrid(T); await rest();
          const d = T.devices[0], U = HX.samplerUI, start = U.serializeZones(d.zones), out = {};
          for (const [k, f] of [['gain', () => U.updateZone(T, d, 2, { gainDb: -7 })], ['add', () => U.addZone(T, d, { path: '/x.wav' })], ['remove', () => U.removeZone(T, d, 0)]]) {
            HIST.length = 0;
            await f(); const now = last(), cfg = HX.drumRack.getPadConfig('7', 38).gainDb;
            await HIST[0].undo(); const back = last();
            await HIST[0].redo(); const again = last();
            await HIST[0].undo();
            out[k] = [HIST.length, now !== start, back === start, again === now, cfg, HX.drumRack.getPadConfig('7', 38).gainDb];
          }
          console.log(JSON.stringify(out));
        """)
        self.assertEqual(r, {"gain": [1, True, True, True, -7, 0], "add": [1, True, True, True, 0, 0], "remove": [1, True, True, True, 0, 0]})


if __name__ == "__main__":
    unittest.main()
