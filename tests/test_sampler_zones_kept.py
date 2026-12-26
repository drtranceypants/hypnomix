"""The slices of a HypnoMix Sampler after the song is opened again. The engine takes them and never gives them back: the page
started from an empty list, and Mute on one pad wrote a list with only that pad, so the other slices were gone."""
import json
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import daw_slice_sampler as SS
from tests.test_daw_note_chance_engine_scale import ROOT, node

JS = ROOT / "js"
ROW = "/kit/slice_%02d.wav|%d|%d|%d|0|127|0|0|%s|0.000|0.0|0.000000|1.000000|0"
KIT = "\n".join(ROW % (i + 1, 36 + i, 36 + i, 36 + i, "0.00") for i in range(20))

PAGE = r"""
globalThis.window = globalThis;
const calls = [], asked = [], said = [];
let answer = async () => ({ ok: true, known: true, zones_text: KIT });
const HX = window.HX = {
  h: () => ({}), toast: (t) => said.push(t), on: () => {}, emit: () => {}, log: () => {}, clamp: (v, a, b) => Math.min(b, Math.max(a, v)),
  api: { inApp: true, post: async (p, b) => { asked.push([p, b]); return answer(); } },
  mcp: { connected: true, tools: ['plugin_set_property'], has: () => true,
    call: async (n, a) => { calls.push([n, a]); return n === 'plugin_get_files' ? { files: [{ uri: 'urn:hypnomix:sampler:sample', value: '/kit/slice_01.wav' }] } : {}; } },
};
globalThis.document = { createElement: () => ({ style: {} }), head: { appendChild() {} }, getElementById: () => null, addEventListener() {} };
const track = () => ({ id: '7', name: 'Slices', kind: 'midi', real: true, clips: [], devices: [{ name: 'HypnoMix Sampler', real: true, index: 0, params: [] }] });
const written = () => calls.filter((c) => c[0] === 'plugin_set_property').map((c) => c[1].value.split('\n'));
const rest = () => new Promise((r) => setTimeout(r, 20));
"""


def page(body):
    src = ("const KIT = " + json.dumps(KIT) + ";" + PAGE + (JS / "sampler_ui.js").read_text(encoding="utf-8") + "\n"
           + (JS / "drum_rack.js").read_text(encoding="utf-8") + "\n(async () => {" + body + "})().catch((e) => { console.error(e); process.exit(1); });")
    return node(src)


class PageTests(unittest.TestCase):
    def test_one_pad_of_a_reopened_kit_changes_and_the_others_stay(self):
        r = (page("""
          const t = track();
          HX.drumRack.toggleMute(t.id, 38, t); await rest();
          const mute = written().pop();
          const t2 = track(); t2.id = '8';
          HX.drumRack.setPadParam(t2, 40, { gainDb: -6 }); await rest();
          const gain = written().pop();
          const t3 = track(); t3.id = '9';
          await HX.samplerUI.addZone(t3, t3.devices[0], { path: '/x.wav', loKey: 90, hiKey: 90, rootKey: 90 });
          console.log(JSON.stringify({ mute, gain, added: written().pop().length, asked: asked[0] }));
        """))
        self.assertEqual(len(r["mute"]), 20)
        self.assertEqual([i for i, z in enumerate(r["mute"]) if z.split("|")[8] == "-60"], [2])
        self.assertEqual([z.split("|")[8] for z in r["gain"]].count("0"), 19)
        self.assertEqual(r["gain"][4].split("|")[8], "-6")
        self.assertEqual(r["added"], 21)
        self.assertEqual(r["asked"][1], {"track_id": "7", "plugin_index": 0, "only": True, "sample": "/kit/slice_01.wav"})

    def test_nothing_is_written_when_the_kit_cannot_be_read(self):
        r = (page("""
          answer = async () => { throw new Error('gone'); };
          const t = track();
          HX.drumRack.toggleMute(t.id, 38, t); await rest();
          const z = await HX.samplerUI.addZone(t, t.devices[0], {});
          console.log(JSON.stringify({ n: written().length, z, said: said.length }));
        """))
        self.assertEqual((r["n"], r["z"], r["said"]), (0, None, 2))

    def test_every_slice_has_its_name_and_a_muted_one_still_says_so(self):
        r = (page("""
          answer = async () => ({ ok: true, known: true, zones_text: KIT.replace('|37|37|37|0|127|0|0|0.00', '|37|37|37|0|127|0|0|-60.00') });
          const t = track();
          await HX.drumRack.syncSamplerZonesForTrack(t);
          console.log(JSON.stringify({ first: HX.drumRack.getPadConfig('7', 36).name, last: HX.drumRack.getPadConfig('7', 55).name,
            none: HX.drumRack.getPadConfig('7', 60).name, muted: [...HX.drumRack.getState('7').muted] }));
        """))
        self.assertEqual(r, {"first": "Slice 1", "last": "Slice 20", "none": "Pad 61", "muted": [37]})


def call(name, args, ident=1):
    return {"jsonrpc": "2.0", "id": ident, "method": "tools/call", "params": {"name": name, "arguments": args}}


def write(track, at, text):
    return call("plugin_set_property", {"id": track, "pluginIndex": at, "propertyUri": SS.ZONES_URI, "value": text, "valueType": "string"})


class ServerTests(unittest.TestCase):
    OK = b'{"jsonrpc":"2.0","id":1,"result":{}}'

    def setUp(self):
        SS._WRITTEN.clear()
        SS._GONE.clear()
        self.addCleanup(SS._WRITTEN.clear)
        self.addCleanup(SS._GONE.clear)

    def song(self, folder, zones):
        song = Path(folder) / "My Song"
        state = song / "plugins" / "31" / "state2"
        state.mkdir(parents=True)
        (song / "My Song.ardour").write_text("""<Session><Routes><Route id="7" name="S"><Processor id="29" type="amp"/>
          <Processor id="30" type="lv2" unique-id="urn:x:eq"><lv2 state-dir="state1"/></Processor>
          <Processor id="31" type="lv2" unique-id="urn:hypnomix:sampler"><lv2 state-dir="state2"/></Processor></Route></Routes></Session>""", encoding="utf-8")
        (state / "state.ttl").write_text("<> state:state [\n <urn:hypnomix:sampler:sample> <file:///a.wav> ;\n <urn:hypnomix:sampler:zones> " + zones + "\n] .", encoding="utf-8")
        return song

    def test_the_songs_file_gives_the_slices_back(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as td:
            song = self.song(td, '"""' + KIT.replace("slice_01", 'a \\"b\\" \\u00e9') + '"""')
            got = SS.current_zones("s", "7", 1, True, "", song)
            self.assertTrue(got["known"])
            self.assertEqual(got["zones_text"], KIT.replace("slice_01", 'a "b" \u00e9'))
            self.assertEqual(SS.current_zones("s", "7", 1, False, "", song)["zones_text"], got["zones_text"])
            self.assertFalse(SS.current_zones("s", "7", 0, False, "", song)["known"])        # the EQ is not a sampler
            self.assertFalse(SS.current_zones("s", "8", 0, True, "", song)["known"])
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as td:
            one = KIT.split("\n")[0]
            self.assertEqual(SS.current_zones("s", "7", 1, True, "", self.song(td, '"' + one + '"'))["zones_text"], one)

    def test_what_was_written_since_counts_more_than_the_file(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as td:
            song = self.song(td, '"""' + KIT + '"""')
            two = "\n".join(KIT.split("\n")[:2])
            SS.remember_zones("s", json.dumps(write("7", 0, two)).encode(), self.OK)
            self.assertEqual(SS.current_zones("s", "7", 1, True, "", song)["zones_text"], two)
            SS.remember_zones("s", write("7", 0, "x"), b'{"jsonrpc":"2.0","id":1,"result":{"isError":true}}')
            self.assertEqual(SS.current_zones("s", "7", 0, True, "", song)["zones_text"], two)
            self.assertEqual(SS.current_zones("opened again", "7", 1, True, "", song)["zones_text"], KIT)
            # another sampler in its place starts empty; the old one, brought back by Undo, does not
            SS.remember_zones("s", call("plugin_remove", {"id": "7", "pluginIndex": 0}), self.OK)
            self.assertEqual(SS.current_zones("s", "7", 0, True, "", song), {"ok": True, "known": True, "zones_text": ""})
            self.assertEqual(SS.current_zones("s", "7", 0, True, "/kit/slice_01.wav", song)["zones_text"], two)

    def test_the_engine_calls_are_seen(self):
        from hypnomix.app import daw as DW
        e = DW.Engine()
        e.session = "/songs/My Song"
        e._remember_zones(write("7", 0, KIT), self.OK)
        self.assertEqual(SS.current_zones(e.zones_song()[0], "7", 0)["zones_text"], KIT)


if __name__ == "__main__":
    unittest.main()
