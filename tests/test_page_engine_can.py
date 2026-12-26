"""With the engine 0.6.2 no menu offers what the engine has no command for, and a colour picked for a clip stays when the
engine's clips are read again (the engine keeps no colour for a clip; this page remembers it)."""
import json
import unittest

from tests import _pagejs

TOOLS = json.loads(_pagejs.FIXTURE.read_text(encoding="utf-8"))
NAMES = json.dumps(sorted(TOOLS.get("tools", TOOLS)))


class EngineCan(unittest.TestCase):
    def test_the_clip_envelope_offers_only_what_is_heard(self):
        r = _pagejs.run(self, r"""
const tools = """ + NAMES + r""";
P.load(['util.js', 'store.js', 'clip_envelopes.js']);
run(async () => {
  const clip = { id: '9', len: 8, real: true }, track = { id: '1', devices: [{ name: 'Echo', index: 0, params: [{ n: 'Mix', min: 0, max: 1, v: 0 }] }] };
  const ids = () => HX.clipEnv.uiTargetsFor(track, clip).map((x) => x.id);
  HX.mcp.tools = tools; HX.mcp.has = (n) => tools.includes(n);
  HX.mcp.connected = false; const practice = ids();
  HX.mcp.connected = true; const engine = ids();
  clip.envelopes = { filter: { points: [{ beat: 0, value: 400 }] } }; const drawn = ids();
  out({ practice, engine, drawn });
});
""")
        self.assertEqual(r["practice"], ["gain", "pan", "transpose", "filter", "modulation", "dev:0:0"])
        self.assertEqual(r["engine"], ["gain"])                  # one pitch per clip; pan and effects belong to the track's lanes
        self.assertIn("filter", r["drawn"])                      # one drawn earlier can still be seen and cleared

    def test_the_routing_menus_show_only_what_the_engine_can_do(self):
        r = _pagejs.run(self, r"""
const tools = """ + NAMES + r""";
P.load(['util.js', 'store.js']);
HX.h = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids: kids.flat().filter((k) => k != null), append(...x) { this.kids.push(...x.filter((k) => k != null)); }, addEventListener() {} });
P.load(['io_routing.js']);
run(async () => {
  const IO = HX.ioRouting, midi = { id: '2', name: 'Keys', kind: 'midi', real: true }, vox = { id: '1', name: 'Vox', kind: 'audio', real: true };
  HX.S.session = { tempo: 120, tracks: [vox, midi], returns: [], master: { id: 'master' } };
  const labels = (n, l = []) => { for (const k of n.kids || []) { if (k.tag === 'span.io-lbl') l.push(k.kids[0]); else if (k.kids) labels(k, l); } return l; };
  const show = () => [midi, vox].map((t) => labels(IO.renderSection(t)));
  if (!IO.isVisible()) IO.toggle();
  vox.ioRouting = { audioFrom: 'track:2', audioFromTap: 'post_fx', midiTo: 'none', midiChannel: 'all' };
  HX.mcp.tools = tools; HX.mcp.has = (n) => tools.includes(n); HX.mcp.call = async () => ({});
  HX.mcp.connected = false; const practice = show();
  HX.mcp.connected = true; const engine = show();
  midi.ioRouting = { midiTo: 'track:3', midiChannel: '4' }; const set = show()[0];
  out({ practice, engine, set });
});
""")
        self.assertEqual(r["practice"], [["M-In", "M-To", "Ch", "To"], ["From", "Tap", "To"]])
        self.assertEqual(r["engine"], [["M-In", "To"], ["From", "To"]])
        self.assertEqual(r["set"], ["M-In", "M-To", "Ch", "To"])

    def test_a_clip_keeps_its_colour_when_the_clips_are_read_again(self):
        live = (_pagejs.DAW_JS / "live.js").read_text(encoding="utf-8")
        a = live.index("  L.send = function (op, value) {")
        send = live[a:live.index("    if (op.param === 'color') {", a)] + "    return undefined;\n  };\n"
        b = live.index("  const colourKey = () =>")
        keep = live[b:live.index("  function applyColours() {", b)]
        r = _pagejs.run(self, r"""
const L = HX.liveEngine = {}, S = HX.S = { session: { name: 'Song' } }, kept = {};
globalThis.localStorage = { getItem: (k) => kept[k] || null, setItem: (k, v) => { kept[k] = String(v); } };
""" + send + keep + r"""
run(async () => {
  HX.mcp.connected = true;
  const pick = (id, c) => L.send({ param: 'clipColor', key: id }, c);
  const read = () => { const c = [{ id: '7' }, { id: '8' }]; L.colourClips(c); return c.map((x) => x.color || null); };
  const first = pick('7', '#e05a47'); const after = read();
  pick('7', null); const undone = read();
  pick('8', '#52c97a'); S.session.name = 'Another'; const other = read();
  out({ sent: first === undefined, after, undone, other });
});
""")
        self.assertEqual(r, {"sent": True, "after": ["#e05a47", None], "undone": [None, None], "other": [None, None]})
        regions = (_pagejs.DAW_JS / "regions.js").read_text(encoding="utf-8")
        self.assertIn("HX.liveEngine.colourClips(t.clips);", regions)
        apply = live[live.index("  function applyColours() {"):]
        self.assertIn("L.colourClips(t.clips);", apply[:apply.index("\n  }\n")])      # the page may read the clips before it knows the song's file


if __name__ == "__main__":
    unittest.main()
